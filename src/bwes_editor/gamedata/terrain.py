# SPDX-License-Identifier: GPL-2.0-or-later
"""Terrain codes and mini-map colors.

The engine colors a hex with the ``[color_range]`` whose id matches the
terrain's id, blending in the colors of its underlying (alias) terrains
(``src/minimap.cpp``). We approximate that with an average over the base
and overlay terrains and their ``aliasof`` codes.
"""

from __future__ import annotations

from ..wml import Tag
from .colors import RGB, TeamColors

_UNKNOWN: RGB = (60, 60, 60)
_ALIAS_TOKENS = {"+", "-", "_bas"}


def split_code(code: str) -> tuple[str, str, str]:
    """``"1 Ke^Xo"`` -> (start position ``"1"``, base ``"Ke"``, overlay ``"^Xo"``)."""
    code = code.strip()
    start = ""
    if " " in code:
        start, code = code.split(" ", 1)
    base, sep, overlay = code.partition("^")
    return start, base, (sep + overlay) if sep else ""


class TerrainDB:
    def __init__(self) -> None:
        self.types: dict[str, Tag] = {}  # terrain string -> [terrain_type]
        self._colors: dict[str, RGB] = {}

    def add_config(self, root: Tag) -> None:
        for t in root.walk(lambda tag: tag.name == "terrain_type"):
            s = t.get("string")
            if s:
                self.types[s] = t
        self._colors.clear()

    def name(self, code: str) -> str:
        _, base, overlay = split_code(code)
        names = []
        for c in (base, overlay):
            t = self.types.get(c)
            if t is not None:
                label = t.get("editor_name") or t.get("name") or t.get("id") or c
                names.append(label)
        return " / ".join(names) or code

    def _aliases(self, code: str) -> list[str]:
        t = self.types.get(code)
        if t is None:
            return [code]
        alias = t.get("aliasof") or t.get("mvt_alias") or ""
        parts = [
            p.strip() for p in alias.split(",") if p.strip() and p.strip() not in _ALIAS_TOKENS
        ]
        return parts or [code]

    def color(self, code: str, colors: TeamColors) -> RGB:
        if code in self._colors:
            return self._colors[code]
        _, base, overlay = split_code(code)
        found: list[RGB] = []
        for c in [base, overlay] if overlay else [base]:
            direct = self.types.get(c)
            candidates = [c, *self._aliases(c)]
            for cand in candidates:
                tt = self.types.get(cand) if cand != c else direct
                if tt is None:
                    continue
                rgb = colors.rep(tt.get("id", "") or "")
                if rgb is not None:
                    found.append(rgb)
                    break
        col = tuple(sum(ch) // len(found) for ch in zip(*found, strict=True)) if found else _UNKNOWN
        self._colors[code] = col  # type: ignore[assignment]
        return col  # type: ignore[return-value]


def parse_map_data(map_data: str) -> list[list[str]]:
    """Rows of terrain codes (including the 1-hex border)."""
    rows = []
    for line in map_data.splitlines():
        line = line.strip()
        if not line or "=" in line:  # skip legacy "border_size=1" style headers
            continue
        rows.append([c.strip() for c in line.split(",")])
    return rows
