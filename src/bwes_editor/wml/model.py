# SPDX-License-Identifier: GPL-2.0-or-later
"""In-memory WML tree.

The tree keeps everything needed to write an engine-produced file back
byte-for-byte: attributes and child tags stay interleaved in their original
order, duplicate keys are kept, and each value remembers how it was spelled
(bare, quoted, ``<<raw>>``, translatable + textdomain).
"""

from __future__ import annotations

import copy
import enum
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

DEFAULT_TEXTDOMAIN = "wesnoth"  # PACKAGE in the engine; initial state of reader and writer


class PartKind(enum.Enum):
    BARE = "bare"  # key=value
    QUOTED = "quoted"  # key="value"
    RAW = "raw"  # key=<<value>>


@dataclass(slots=True)
class Part:
    """One piece of a value. Multi-part values are joined with ``+`` in WML."""

    text: str
    kind: PartKind = PartKind.QUOTED
    translatable: bool = False
    textdomain: str | None = None  # only meaningful when translatable
    # The source repeated its ``#textdomain`` line although the domain was already in
    # effect. The engine's writer does that after each top-level chunk, where it
    # resets to "wesnoth" while readers carry on; kept so files round-trip exactly.
    repeat_domain: bool = False


@dataclass(slots=True)
class Attribute:
    name: str
    parts: list[Part] = field(default_factory=list)

    @property
    def value(self) -> str:
        """The value as the engine sees it (parts concatenated, untranslated)."""
        return "".join(p.text for p in self.parts)

    @property
    def translatable(self) -> bool:
        return any(p.translatable for p in self.parts)


class Tag:
    """A WML tag (or the document root, whose name is ``""``)."""

    __slots__ = ("name", "items")

    def __init__(self, name: str, items: list[Attribute | Tag] | None = None) -> None:
        self.name = name
        self.items: list[Attribute | Tag] = items if items is not None else []

    def __repr__(self) -> str:
        n_attrs = sum(isinstance(i, Attribute) for i in self.items)
        return f"<Tag [{self.name}] {n_attrs} attrs, {len(self.items) - n_attrs} tags>"

    # ---- children -------------------------------------------------------

    def tags(self, name: str | None = None) -> list[Tag]:
        """Child tags in order, optionally only those called ``name``."""
        return [i for i in self.items if isinstance(i, Tag) and (name is None or i.name == name)]

    def first(self, name: str) -> Tag | None:
        """First child tag called ``name``, or None."""
        for i in self.items:
            if isinstance(i, Tag) and i.name == name:
                return i
        return None

    def find(self, path: str) -> Tag | None:
        """Follow a ``/``-separated path of first children, e.g. ``"snapshot/side"``."""
        node: Tag | None = self
        for part in path.split("/"):
            if node is None:
                return None
            node = node.first(part)
        return node

    def walk(self, predicate: Callable[[Tag], bool] | None = None) -> Iterator[Tag]:
        """Depth-first iteration over all descendant tags (not including self)."""
        for i in self.items:
            if isinstance(i, Tag):
                if predicate is None or predicate(i):
                    yield i
                yield from i.walk(predicate)

    def append(self, item: Attribute | Tag) -> None:
        self.items.append(item)

    def remove(self, item: Attribute | Tag) -> None:
        """Remove ``item`` (by identity)."""
        for idx, i in enumerate(self.items):
            if i is item:
                del self.items[idx]
                return
        raise ValueError(f"{item!r} is not a child of {self!r}")

    def deepcopy(self) -> Tag:
        return copy.deepcopy(self)

    # ---- attributes -----------------------------------------------------

    def attrs(self) -> Iterator[Attribute]:
        return (i for i in self.items if isinstance(i, Attribute))

    def attr(self, key: str) -> Attribute | None:
        """The attribute ``key`` (last occurrence wins, as in the engine)."""
        found = None
        for i in self.items:
            if isinstance(i, Attribute) and i.name == key:
                found = i
        return found

    def __contains__(self, key: str) -> bool:
        return self.attr(key) is not None

    def get(self, key: str, default: str | None = None) -> str | None:
        a = self.attr(key)
        return a.value if a is not None else default

    def get_int(self, key: str, default: int | None = None) -> int | None:
        v = self.get(key)
        if v is None or v == "":
            return default
        try:
            return int(v)
        except ValueError:
            try:
                return int(float(v))
            except ValueError:
                return default

    def get_bool(self, key: str, default: bool | None = None) -> bool | None:
        v = self.get(key)
        if v in ("yes", "true"):
            return True
        if v in ("no", "false"):
            return False
        return default

    def set(self, key: str, value: str | int | float | bool | None) -> None:
        """Set ``key``, spelling the value the way the engine would write it.

        ``None`` removes the attribute. Every existing occurrence of a
        duplicated key is updated. A new key is inserted in alphabetical
        position among the tag's leading attributes, as the engine sorts them.
        """
        if value is None:
            self.remove_attr(key)
            return
        from .values import parts_for  # local import: values depends on model

        parts = parts_for(value)
        existing = [i for i in self.items if isinstance(i, Attribute) and i.name == key]
        if existing:
            for a in existing:
                a.parts = [copy.copy(p) for p in parts]
            return
        idx = len(self.items)
        for n, i in enumerate(self.items):
            if isinstance(i, Tag) or i.name > key:
                idx = n
                break
        self.items.insert(idx, Attribute(key, parts))

    def remove_attr(self, key: str) -> None:
        self.items = [i for i in self.items if not (isinstance(i, Attribute) and i.name == key)]


@dataclass(slots=True)
class Document:
    root: Tag = field(default_factory=lambda: Tag(""))
    trailing_newlines: int = 0  # blank lines after the last item (compressed saves have 1)
