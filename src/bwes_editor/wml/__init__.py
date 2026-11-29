# SPDX-License-Identifier: GPL-2.0-or-later
"""Lossless WML (Wesnoth Markup Language) parsing and writing."""

from .files import Compression, read_document, read_text, write_document
from .model import (
    DEFAULT_TEXTDOMAIN,
    Attribute,
    Document,
    Part,
    PartKind,
    Tag,
)
from .parser import WMLParseError, parse
from .values import parts_for, translatable
from .writer import write

__all__ = [
    "DEFAULT_TEXTDOMAIN",
    "Attribute",
    "Compression",
    "Document",
    "Part",
    "PartKind",
    "Tag",
    "WMLParseError",
    "parse",
    "parts_for",
    "read_document",
    "read_text",
    "translatable",
    "write",
    "write_document",
]
