# SPDX-License-Identifier: GPL-2.0-or-later
"""Team color ranges and palettes (``data/core/team-colors.cfg``)."""

from __future__ import annotations

from dataclasses import dataclass

from ..wml import Tag

RGB = tuple[int, int, int]

# Fallback when a [side] has no color= (engine default order).
DEFAULT_SIDE_COLORS = [
    "red",
    "blue",
    "green",
    "purple",
    "black",
    "brown",
    "orange",
    "white",
    "teal",
]

# Representative colors of the standard team colors (rep=, the 4th rgb= value in
# team-colors.cfg), for when game data isn't loaded.
STANDARD_REPS: dict[str, RGB] = {
    "red": (255, 0, 0),
    "blue": (0, 0, 255),
    "green": (0, 255, 0),
    "purple": (255, 0, 255),
    "black": (0, 0, 0),
    "brown": (170, 70, 0),
    "orange": (255, 170, 0),
    "white": (255, 255, 255),
    "teal": (0, 240, 200),
}


def _hex(s: str) -> RGB:
    s = s.strip().lstrip("#")
    v = int(s, 16)
    return (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF


@dataclass(frozen=True, slots=True)
class ColorRange:
    mid: RGB
    max: RGB
    min: RGB
    rep: RGB  # representative color (minimap, UI)


def recolor_range(new: ColorRange, old_rgb: list[RGB]) -> dict[RGB, RGB]:
    """Port of ``recolor_range`` (1.18 ``src/color_range.cpp``)."""
    out: dict[RGB, RGB] = {}
    if not old_rgb:
        return out
    ref = old_rgb[0]
    reference_avg = (ref[0] + ref[1] + ref[2]) // 3
    for old in old_rgb:
        old_avg = (old[0] + old[1] + old[2]) // 3
        if reference_avg and old_avg <= reference_avg:
            ratio = old_avg / reference_avg
            lo = new.min
        elif reference_avg != 255:
            ratio = (255.0 - old_avg) / (255.0 - reference_avg)
            lo = new.max
        else:
            continue
        c = tuple(
            min(int(ratio * m + (1 - ratio) * x), 255) for m, x in zip(new.mid, lo, strict=True)
        )
        out[old] = c  # type: ignore[assignment]
    return out


class TeamColors:
    def __init__(self) -> None:
        self.ranges: dict[str, ColorRange] = {}
        self.palettes: dict[str, list[RGB]] = {}
        self._maps: dict[tuple[str, str], dict[RGB, RGB]] = {}

    def add_config(self, root: Tag) -> None:
        for cr in root.tags("color_range"):
            cid, rgb = cr.get("id"), cr.get("rgb", "")
            parts = [p for p in (rgb or "").split(",") if p.strip()]
            if cid and len(parts) >= 3:
                mid, mx, mn = (_hex(p) for p in parts[:3])
                rep = _hex(parts[3]) if len(parts) > 3 else mid
                self.ranges[cid] = ColorRange(mid, mx, mn, rep)
        for pal in root.tags("color_palette"):
            for a in pal.attrs():
                self.palettes[a.name] = [_hex(p) for p in a.value.split(",") if p.strip()]

    def side_color_id(self, side_number: int, color: str | None = None) -> str:
        if color and (color in self.ranges or not self.ranges):
            return color
        if color and color.isdigit():  # color=<n> refers to the n-th default color
            side_number = int(color)
        return DEFAULT_SIDE_COLORS[(max(side_number, 1) - 1) % len(DEFAULT_SIDE_COLORS)]

    def rep(self, color_id: str) -> RGB | None:
        r = self.ranges.get(color_id)
        return r.rep if r else None

    def recolor_map(self, palette: str, color_id: str) -> dict[RGB, RGB]:
        """Color substitutions for ``~RC(palette>color_id)``."""
        key = (palette, color_id)
        if key not in self._maps:
            rng = self.ranges.get(color_id)
            pal = self.palettes.get(palette)
            if rng is None and pal is not None and color_id in self.palettes:
                # palette-to-palette swap: map index for index
                dst = self.palettes[color_id]
                self._maps[key] = dict(zip(pal, dst, strict=False))
            elif rng is None or pal is None:
                self._maps[key] = {}
            else:
                self._maps[key] = recolor_range(rng, pal)
        return self._maps[key]
