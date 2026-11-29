# SPDX-License-Identifier: GPL-2.0-or-later
"""Resolving image paths (with image path functions) against binary paths."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_RC_RE = re.compile(r"^RC\(\s*([\w-]+)\s*>\s*([\w-]+)\s*\)$")
_TC_RE = re.compile(r"^TC\(\s*(\d+)\s*,\s*([\w-]+)\s*\)$")


@dataclass(frozen=True, slots=True)
class ImageSpec:
    """An image path split into file part and the recolors we apply."""

    path: str
    recolors: tuple[tuple[str, str], ...] = ()  # (palette, color id or side number)


def parse_image_path(spec: str) -> ImageSpec:
    """``units/x.png~RC(magenta>red)~CROP(…)`` -> path + recolor steps.

    Only ``~RC`` and ``~TC`` are honoured; other functions are dropped.
    """
    parts = spec.split("~")
    path, recolors = parts[0].strip(), []
    for fn in parts[1:]:
        fn = fn.strip()
        if m := _RC_RE.match(fn):
            recolors.append((m.group(1), m.group(2)))
        elif m := _TC_RE.match(fn):
            recolors.append((m.group(2), f"#side{m.group(1)}"))
    return ImageSpec(path, tuple(recolors))


@dataclass(slots=True)
class ImagePaths:
    """Ordered list of directories that contain an ``images/`` folder."""

    roots: list[Path] = field(default_factory=list)

    def add(self, root: Path) -> None:
        if root not in self.roots and (root / "images").is_dir():
            self.roots.append(root)

    def resolve(self, path: str) -> Path | None:
        path = path.split("~", 1)[0].strip().lstrip("/")
        if not path:
            return None
        for root in self.roots:
            p = root / "images" / path
            if p.is_file():
                return p
        return None
