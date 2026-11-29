# SPDX-License-Identifier: GPL-2.0-or-later
"""Finding installed copies of Wesnoth."""

from __future__ import annotations

import functools
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

_VERSION_RE = re.compile(r"Battle for Wesnoth v?(\d+\.\d+(?:\.\d+)?)")


@dataclass(frozen=True, slots=True)
class GameInstall:
    version: str  # e.g. "1.18.7"
    binary: Path
    data_dir: Path  # holds data/, images/ ... (e.g. /usr/share/games/wesnoth/1.18)
    userdata_dir: Path  # e.g. ~/.config/wesnoth-1.18 (saves/, data/add-ons/)

    @property
    def series(self) -> str:
        """Major.minor, e.g. ``"1.18"``."""
        return version_series(self.version)

    @property
    def addons_dir(self) -> Path:
        return self.userdata_dir / "data" / "add-ons"


def version_series(version: str) -> str:
    return ".".join(version.split(".")[:2])


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", version)[:3])


def _run(binary: str, *args: str) -> str:
    try:
        r = subprocess.run([binary, *args], capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip()


def probe(binary: str | Path) -> GameInstall | None:
    """Ask a ``wesnoth`` binary for its version and directories."""
    binary = str(binary)
    m = _VERSION_RE.search(_run(binary, "--version"))
    if not m:
        return None
    data = _run(binary, "--data-path").splitlines()
    user = _run(binary, "--userdata-path").splitlines()
    if not data or not user:
        return None
    data_dir, userdata_dir = Path(data[-1].strip()), Path(user[-1].strip())
    if not (data_dir / "data" / "core").is_dir():
        return None
    return GameInstall(m.group(1), Path(binary).resolve(), data_dir, userdata_dir)


def _candidate_binaries() -> list[str]:
    names = ["wesnoth"] + [f"wesnoth-1.{minor}" for minor in range(14, 40)]
    found = [p for n in names if (p := shutil.which(n))]
    return found


@functools.cache
def find_installs() -> tuple[GameInstall, ...]:
    """All distinct installs found on PATH, newest first."""
    by_binary: dict[Path, GameInstall] = {}
    for b in _candidate_binaries():
        inst = probe(b)
        if inst is not None:
            by_binary.setdefault(inst.binary, inst)
    return tuple(sorted(by_binary.values(), key=lambda i: version_key(i.version), reverse=True))


def best_install(
    save_version: str, installs: tuple[GameInstall, ...] | None = None
) -> tuple[GameInstall | None, bool]:
    """Install to use for a save, and whether its series matches the save's.

    Prefers the same major.minor series; otherwise the newest install.
    """
    installs = find_installs() if installs is None else installs
    if not installs:
        return None, False
    series = version_series(save_version)
    for inst in installs:
        if inst.series == series:
            return inst, True
    return installs[0], False
