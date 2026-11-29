# SPDX-License-Identifier: GPL-2.0-or-later
"""Running the game's own WML preprocessor, with an on-disk cache."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .install import GameInstall


class PreprocessError(RuntimeError):
    pass


def cache_root() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "bwes-editor"


def _source_stamp(source: Path) -> str:
    """Changes whenever the source tree changes (file count + newest mtime)."""
    if source.is_file():
        st = source.stat()
        return f"{st.st_size}:{st.st_mtime_ns}"
    newest, count = 0, 0
    for p in source.rglob("*.cfg"):
        count += 1
        newest = max(newest, p.stat().st_mtime_ns)
    return f"{count}:{newest}"


def preprocess(
    install: GameInstall,
    source: Path,
    defines: list[str] | tuple[str, ...] = (),
    *,
    cache_dir: Path | None = None,
) -> Path:
    """Preprocessed WML for ``source`` (a .cfg file or directory).

    Uses ``wesnoth --preprocess``, which also loads all ``data/core`` macros.
    The result is cached per install, source, defines and source stamp.
    """
    source = Path(source)
    key = hashlib.sha256(
        "\0".join(
            [
                install.version,
                str(install.binary),
                str(source),
                ",".join(sorted(defines)),
                _source_stamp(source),
            ]
        ).encode()
    ).hexdigest()[:20]
    out_dir = (cache_dir or cache_root()) / install.version / "preprocessed" / key
    name = source.name if source.is_file() else "_main.cfg"
    out = out_dir / name
    if out.is_file():
        return out

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=out_dir.parent, prefix=".work-"))
    try:
        cmd = [str(install.binary)]
        if defines:
            cmd.append("--preprocess-defines=" + ",".join(defines))
        cmd += ["--preprocess", str(source), str(work)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        produced = work / name
        if r.returncode != 0 or not produced.is_file():
            tail = (r.stderr or r.stdout).strip().splitlines()[-5:]
            raise PreprocessError(f"wesnoth --preprocess failed for {source}: " + " | ".join(tail))
        (work / (name + ".plain")).unlink(missing_ok=True)  # large, unneeded
        shutil.rmtree(out_dir, ignore_errors=True)
        work.rename(out_dir)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out
