# SPDX-License-Identifier: GPL-2.0-or-later
"""Game data from an installed Wesnoth: unit types, traits, colors, terrain, images."""

from .colors import ColorRange, TeamColors, recolor_range
from .database import GameData, find_campaign_dir, load_game_data
from .images import ImagePaths, ImageSpec, parse_image_path
from .install import GameInstall, best_install, find_installs, version_series
from .preprocess import PreprocessError, cache_root, preprocess
from .terrain import TerrainDB, parse_map_data, split_code
from .units import (
    Attack,
    Race,
    UnitDatabase,
    UnitType,
    inherit_from,
    merge_with,
    trait_display_name,
    ui_text,
)

__all__ = [
    "Attack",
    "ColorRange",
    "GameData",
    "GameInstall",
    "ImagePaths",
    "ImageSpec",
    "PreprocessError",
    "Race",
    "TeamColors",
    "TerrainDB",
    "UnitDatabase",
    "UnitType",
    "best_install",
    "cache_root",
    "find_campaign_dir",
    "find_installs",
    "inherit_from",
    "load_game_data",
    "merge_with",
    "parse_image_path",
    "parse_map_data",
    "preprocess",
    "recolor_range",
    "split_code",
    "trait_display_name",
    "ui_text",
    "version_series",
]
