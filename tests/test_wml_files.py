# SPDX-License-Identifier: GPL-2.0-or-later
import bz2
import gzip

import pytest

from bwes_editor.wml import Compression, read_document, write_document

TEXT = 'version="1.18.7"\nname="Lythyn é"\n[snapshot]\n\tturn_at=3\n[/snapshot]\n\n'


@pytest.mark.parametrize(
    ("kind", "pack"),
    [
        (Compression.GZIP, gzip.compress),
        (Compression.BZIP2, bz2.compress),
        (Compression.NONE, lambda b: b),
    ],
)
def test_read_detects_compression_and_write_preserves_it(tmp_path, kind, pack):
    path = tmp_path / "save.gz"  # extension deliberately ignored: detection is by content
    path.write_bytes(pack(TEXT.encode()))
    doc, detected = read_document(path)
    assert detected is kind

    doc.root.find("snapshot").set("turn_at", 4)
    write_document(path, doc, detected)

    reread, again = read_document(path)
    assert again is kind
    assert reread.root.find("snapshot").get_int("turn_at") == 4
    assert reread.root.get("name") == "Lythyn é"
    assert list(tmp_path.iterdir()) == [path]  # no temp file left behind


def test_invalid_utf8_bytes_survive_a_round_trip(tmp_path):
    raw = b'name="bad \xff byte"\n'
    path = tmp_path / "x.cfg"
    path.write_bytes(raw)
    doc, kind = read_document(path)
    write_document(path, doc, kind)
    assert path.read_bytes() == raw
