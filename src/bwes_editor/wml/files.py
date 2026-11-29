# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading and writing (optionally compressed) WML files."""

from __future__ import annotations

import bz2
import enum
import gzip
import os
import tempfile
from pathlib import Path

from .model import Document
from .parser import parse
from .writer import write

# WML is UTF-8. surrogateescape keeps any invalid byte intact through a round trip.
_ENCODING = "utf-8"
_ERRORS = "surrogateescape"


class Compression(enum.Enum):
    NONE = "none"
    GZIP = "gzip"
    BZIP2 = "bzip2"


def detect_compression(data: bytes) -> Compression:
    if data[:2] == b"\x1f\x8b":
        return Compression.GZIP
    if data[:3] == b"BZh":
        return Compression.BZIP2
    return Compression.NONE


def decompress(data: bytes) -> tuple[bytes, Compression]:
    kind = detect_compression(data)
    if kind is Compression.GZIP:
        return gzip.decompress(data), kind
    if kind is Compression.BZIP2:
        return bz2.decompress(data), kind
    return data, kind


def compress(data: bytes, kind: Compression) -> bytes:
    if kind is Compression.GZIP:
        return gzip.compress(data, compresslevel=9, mtime=0)
    if kind is Compression.BZIP2:
        return bz2.compress(data, compresslevel=9)
    return data


def read_text(path: str | os.PathLike[str]) -> tuple[str, Compression]:
    """The decompressed WML text of a file, and how it was compressed."""
    raw, kind = decompress(Path(path).read_bytes())
    return raw.decode(_ENCODING, _ERRORS), kind


def read_document(path: str | os.PathLike[str]) -> tuple[Document, Compression]:
    text, kind = read_text(path)
    return parse(text), kind


def encode(doc: Document) -> bytes:
    return write(doc).encode(_ENCODING, _ERRORS)


def write_document(path: str | os.PathLike[str], doc: Document, compression: Compression) -> None:
    """Write atomically: a crash mid-write never leaves a truncated file behind."""
    path = Path(path)
    data = compress(encode(doc), compression)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
