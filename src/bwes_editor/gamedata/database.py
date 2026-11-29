# SPDX-License-Identifier: GPL-2.0-or-later
"""Everything the editor needs from an installed game, for one save."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..wml import Tag, parse
from .colors import TeamColors
from .images import ImagePaths
from .install import GameInstall
from .preprocess import cache_root, preprocess
from .terrain import TerrainDB
from .units import UnitDatabase

_TRAIT_MACRO_RE = re.compile(r"^#define\s+(TRAIT_\w+)\s*$", re.MULTILINE)


@dataclass
class GameData:
    install: GameInstall
    exact_version: bool = True  # False when the save's series isn't installed
    units: UnitDatabase = field(default_factory=UnitDatabase)
    colors: TeamColors = field(default_factory=TeamColors)
    terrain: TerrainDB = field(default_factory=TerrainDB)
    images: ImagePaths = field(default_factory=ImagePaths)
    campaign_dir: Path | None = None
    warnings: list[str] = field(default_factory=list)


def _read(path: Path) -> Tag:
    return parse(path.read_text(encoding="utf-8", errors="surrogateescape")).root


def find_campaign_dir(install: GameInstall, campaign_define: str) -> Path | None:
    """The mainline or add-on campaign folder whose _main.cfg defines it."""
    if not campaign_define:
        return None
    pattern = re.compile(r"^\s*define\s*=\s*\"?" + re.escape(campaign_define) + r"\"?\s*$", re.M)
    for base in (install.data_dir / "data" / "campaigns", install.addons_dir):
        if not base.is_dir():
            continue
        for main in sorted(base.glob("*/_main.cfg")):
            try:
                if pattern.search(main.read_text(encoding="utf-8", errors="replace")):
                    return main.parent
            except OSError:
                continue
    return None


def _binary_path_root(install: GameInstall, path: str) -> Path | None:
    path = path.strip().rstrip("/")
    if path.startswith("data/add-ons/") or path.startswith("~add-ons/"):
        rel = path.split("add-ons/", 1)[1]
        return install.addons_dir / rel
    return install.data_dir / path


def _trait_macros_file(install: GameInstall, cache_dir: Path) -> Path | None:
    src = install.data_dir / "data" / "core" / "macros" / "traits.cfg"
    if not src.is_file():
        return None
    names = _TRAIT_MACRO_RE.findall(src.read_text(encoding="utf-8", errors="replace"))
    if not names:
        return None
    out = cache_dir / install.version / "all_traits.cfg"
    text = "[traits]\n" + "".join(f"{{{n}}}\n" for n in names) + "[/traits]\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.is_file() or out.read_text(encoding="utf-8") != text:
        out.write_text(text, encoding="utf-8")
    return out


_core_cache: dict[str, GameData] = {}
_lock = threading.Lock()


def _load_core(install: GameInstall, cache_dir: Path) -> GameData:
    gd = GameData(install)
    core = install.data_dir / "data" / "core"
    units = _read(preprocess(install, core / "units.cfg", cache_dir=cache_dir)).first("units")
    if units is not None:
        gd.units.add_units_tag(units)
    traits_src = _trait_macros_file(install, cache_dir)
    if traits_src is not None:
        try:
            traits = _read(preprocess(install, traits_src, cache_dir=cache_dir)).first("traits")
            if traits is not None:
                gd.units.add_trait_definitions(traits.tags("trait"))
        except Exception as e:  # noqa: BLE001 - optional extras
            gd.warnings.append(f"Could not load trait macros: {e}")
    gd.colors.add_config(_read(preprocess(install, core / "team-colors.cfg", cache_dir=cache_dir)))
    gd.terrain.add_config(_read(preprocess(install, core / "terrain.cfg", cache_dir=cache_dir)))
    gd.images.add(core)
    gd.images.add(install.data_dir)
    return gd


def load_game_data(
    install: GameInstall,
    *,
    campaign_define: str = "",
    difficulty: str = "",
    exact_version: bool = True,
    cache_dir: Path | None = None,
) -> GameData:
    """Load core data (cached per install) plus the campaign's units and images."""
    cache_dir = cache_dir or cache_root()
    with _lock:
        key = f"{install.binary}:{install.version}"
        core = _core_cache.get(key)
        if core is None:
            core = _core_cache[key] = _load_core(install, cache_dir)

    gd = GameData(
        install,
        exact_version=exact_version,
        units=UnitDatabase(),
        colors=core.colors,
        terrain=TerrainDB(),
        images=ImagePaths(),
        warnings=list(core.warnings),
    )
    # Share core data; campaign data is layered on top in fresh containers.
    gd.units.types.update(core.units.types)
    gd.units.races.update(core.units.races)
    gd.units.global_traits = list(core.units.global_traits)
    gd.units.known_traits.update(core.units.known_traits)
    gd.terrain.types.update(core.terrain.types)

    campaign_dir = find_campaign_dir(install, campaign_define) if campaign_define else None
    gd.campaign_dir = campaign_dir
    if campaign_dir is not None:
        defines = [d for d in (campaign_define, difficulty) if d]
        try:
            root = _read(
                preprocess(install, campaign_dir / "_main.cfg", defines, cache_dir=cache_dir)
            )
        except Exception as e:  # noqa: BLE001 - campaign extras are optional
            gd.warnings.append(f"Could not load campaign data: {e}")
        else:
            for units in root.tags("units"):
                gd.units.add_units_tag(units)
            for bp in root.tags("binary_path"):
                r = _binary_path_root(install, bp.get("path", "") or "")
                if r is not None:
                    gd.images.add(r)
            gd.terrain.add_config(root)
    elif campaign_define:
        gd.warnings.append(f"Campaign files for {campaign_define} were not found.")
    for r in core.images.roots:
        gd.images.add(r)
    return gd
