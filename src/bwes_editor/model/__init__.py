# SPDX-License-Identifier: GPL-2.0-or-later
"""Domain model over savegame WML: saves, sides, units and their stats."""

from .save import (
    EDITABLE_STATUSES,
    MapInfo,
    ReadOnlyError,
    Save,
    SaveKind,
    Side,
    Unit,
    detect_kind,
)
from .stats import UnitStats, apply_modifier, compute_stats

__all__ = [
    "EDITABLE_STATUSES",
    "MapInfo",
    "ReadOnlyError",
    "Save",
    "SaveKind",
    "Side",
    "Unit",
    "UnitStats",
    "apply_modifier",
    "compute_stats",
    "detect_kind",
]
