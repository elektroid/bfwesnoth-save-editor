# SPDX-License-Identifier: GPL-2.0-or-later
"""Where Wesnoth keeps saves."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..gamedata.install import version_key

_DIR_RE = re.compile(r"^wesnoth-(\d+\.\d+)$")


@dataclass(frozen=True, slots=True)
class SaveDir:
    path: Path
    series: str  # "1.18", or "" for a custom folder

    @property
    def label(self) -> str:
        return f"Wesnoth {self.series}" if self.series else str(self.path)


def default_save_dirs(home: Path | None = None) -> list[SaveDir]:
    """``~/.config/wesnoth-<series>/saves`` folders, newest series first."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (home or Path.home()) / ".config")
    found = []
    if base.is_dir():
        for d in base.iterdir():
            m = _DIR_RE.match(d.name)
            if m and (d / "saves").is_dir():
                found.append(SaveDir(d / "saves", m.group(1)))
    return sorted(found, key=lambda s: version_key(s.series), reverse=True)


def list_save_files(directory: Path) -> list[Path]:
    """Save files in a folder (compressed or not), skipping hidden and temp files."""
    try:
        entries = list(directory.iterdir())
    except OSError:
        return []
    return sorted(
        (
            p
            for p in entries
            if p.is_file() and not p.name.startswith(".") and not p.name.endswith((".tmp", "~"))
        ),
        key=lambda p: p.name.lower(),
    )
