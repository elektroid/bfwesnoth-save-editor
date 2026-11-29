# SPDX-License-Identifier: GPL-2.0-or-later
"""WML writer producing the engine's output format.

Follows ``write_key_val_visitor`` and ``write_internal`` in the 1.18
``src/serialization/parser.cpp``: tab indentation, ``""`` quote escaping,
multi-part values joined with ``" +\\n"`` plus one extra tab, and a
``#textdomain`` line (at column 0) whenever a translatable part's domain
differs from the writer's current one.
"""

from __future__ import annotations

from .model import DEFAULT_TEXTDOMAIN, Attribute, Document, PartKind, Tag


def _quote(text: str, kind: PartKind) -> str:
    if kind is PartKind.BARE:
        return text
    if kind is PartKind.RAW:
        return f"<<{text}>>"
    return '"' + text.replace('"', '""') + '"'


class _Writer:
    def __init__(self) -> None:
        self.out: list[str] = []
        self.domain = DEFAULT_TEXTDOMAIN

    def attribute(self, a: Attribute, level: int) -> None:
        out = self.out
        indent = "\t" * level
        if not a.parts:
            out.append(f"{indent}{a.name}=\n")
            return
        first = True
        for p in a.parts:
            if not first:
                out.append(" +\n")
            if p.translatable and (p.textdomain != self.domain or p.repeat_domain):
                self.domain = p.textdomain or DEFAULT_TEXTDOMAIN
                out.append(f"#textdomain {self.domain}\n")
            out.append(indent)
            out.append(f"{a.name}=" if first else "\t")
            if p.translatable:
                out.append("_")
            out.append(_quote(p.text, p.kind))
            first = False
        out.append("\n")

    def tag(self, tag: Tag, level: int) -> None:
        for item in tag.items:
            if isinstance(item, Attribute):
                self.attribute(item, level)
            else:
                indent = "\t" * level
                self.out.append(f"{indent}[{item.name}]\n")
                self.tag(item, level + 1)
                self.out.append(f"{indent}[/{item.name}]\n")


def write(doc: Document) -> str:
    """Serialize a document to WML text."""
    w = _Writer()
    w.tag(doc.root, 0)
    w.out.append("\n" * doc.trailing_newlines)
    return "".join(w.out)
