# SPDX-License-Identifier: GPL-2.0-or-later
"""Parse and rewrite every real save on this machine; output must be identical.

Looks in ``~/.config/wesnoth-*/saves`` plus any directories listed in the
``BWES_SAVE_DIRS`` environment variable (``os.pathsep``-separated). Skips
when no saves are found.
"""

import os
from pathlib import Path

import pytest

from bwes_editor.wml import parse, read_text, write


def _save_files() -> list[Path]:
    dirs = list(Path.home().glob(".config/wesnoth-*/saves"))
    dirs += [Path(d) for d in os.environ.get("BWES_SAVE_DIRS", "").split(os.pathsep) if d]
    files = []
    for d in dirs:
        files += sorted(p for p in d.iterdir() if p.is_file() and not p.name.startswith("."))
    return files


SAVES = _save_files()


@pytest.mark.skipif(not SAVES, reason="no Wesnoth saves found on this machine")
@pytest.mark.parametrize("path", SAVES, ids=lambda p: f"{p.parent.parent.name}/{p.name}")
def test_save_round_trips_byte_for_byte(path: Path):
    try:
        text, _ = read_text(path)
    except FileNotFoundError:
        pytest.skip("the game removed this save (autosave rotation) during the run")
    out = write(parse(text))
    if out != text:
        i = next((i for i, (a, b) in enumerate(zip(out, text, strict=False)) if a != b), None)
        i = min(len(out), len(text)) if i is None else i
        line = text.count("\n", 0, i) + 1
        pytest.fail(
            f"first difference at line {line}:\n"
            f"  original: {text[max(0, i - 40) : i + 40]!r}\n"
            f"  written:  {out[max(0, i - 40) : i + 40]!r}"
        )
