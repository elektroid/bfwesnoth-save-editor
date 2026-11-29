# SPDX-License-Identifier: GPL-2.0-or-later
"""Hex geometry in save coordinates (1-based x/y, as in ``[unit] x= y=``).

Wesnoth's internal coordinates are 0-based and odd internal columns sit
half a hex lower. Save coordinate ``x`` is internal ``x - 1``, so *even*
save columns are the lowered ones.
"""

from __future__ import annotations


def is_lowered(x: int) -> bool:
    """Whether column ``x`` (save coordinates) is drawn half a hex down."""
    return (x - 1) % 2 == 1


def distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    """Port of ``distance_between`` (``src/map/location.cpp``)."""
    ax, ay, bx, by = a[0] - 1, a[1] - 1, b[0] - 1, b[1] - 1
    hdist = abs(ax - bx)
    vpenalty = (
        1
        if ((ax % 2 == 0 and bx % 2 == 1 and ay < by) or (bx % 2 == 0 and ax % 2 == 1 and by < ay))
        else 0
    )
    return max(hdist, abs(ay - by) + vpenalty + hdist // 2)


def neighbors(x: int, y: int) -> list[tuple[int, int]]:
    """The six adjacent hexes (may be off-map)."""
    if is_lowered(x):
        side = [(x - 1, y), (x - 1, y + 1), (x + 1, y), (x + 1, y + 1)]
    else:
        side = [(x - 1, y - 1), (x - 1, y), (x + 1, y - 1), (x + 1, y)]
    return [(x, y - 1), (x, y + 1), *side]
