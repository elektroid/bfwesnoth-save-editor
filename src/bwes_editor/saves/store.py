# SPDX-License-Identifier: GPL-2.0-or-later
"""Writing edited saves, always after backing up what's on disk."""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path

from ..model.save import Save
from ..wml import write_document


def backup_root() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "bwes-editor" / "backups"


def backup(path: Path, root: Path | None = None) -> Path:
    """Copy ``path`` into ``<root>/<timestamp>/`` and return the copy's path."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = (root or backup_root()) / stamp
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / path.name
    n = 1
    while dest.exists():  # several backups of the same file in one second
        dest = folder / f"{path.stem}.{n}{path.suffix}"
        n += 1
    shutil.copy2(path, dest)
    return dest


def write_save(
    save: Save, path: Path | None = None, *, backup_dir: Path | None = None
) -> Path | None:
    """Write ``save`` to ``path`` (default: where it was loaded from).

    If the target already exists it is backed up first; the backup's path is
    returned (None when nothing was overwritten). The write itself is atomic.
    """
    target = Path(path or save.path or "")
    if not target.name:
        raise ValueError("no path to save to")
    made = backup(target, backup_dir) if target.exists() else None
    write_document(target, save.doc, save.compression)
    save.path = target
    save.dirty = False
    return made
