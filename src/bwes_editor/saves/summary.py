# SPDX-License-Identifier: GPL-2.0-or-later
"""One-line summaries of save files for the browser, with an on-disk cache."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from ..gamedata.preprocess import cache_root
from ..model.save import Save, SaveKind

_CACHE_VERSION = 1


@dataclass(slots=True)
class SaveSummary:
    path: str
    mtime: float
    size: int
    label: str = ""
    campaign_id: str = ""
    campaign_name: str = ""
    campaign_type: str = ""
    scenario_name: str = ""
    kind: str = SaveKind.UNKNOWN.value
    turn: int | None = None
    turn_limit: int | None = None
    difficulty: str = ""
    version: str = ""
    leader_name: str = ""
    leader_type: str = ""
    leader_image: str = ""
    leader_color: str = ""
    gold: int | None = None
    units: int = 0
    error: str | None = None

    @property
    def save_kind(self) -> SaveKind:
        try:
            return SaveKind(self.kind)
        except ValueError:
            return SaveKind.UNKNOWN

    @property
    def turn_text(self) -> str:
        if self.turn is None:
            return ""
        return f"{self.turn}/{self.turn_limit}" if self.turn_limit else str(self.turn)


def summarize(path: Path) -> SaveSummary:
    st = path.stat()
    s = SaveSummary(str(path), st.st_mtime, st.st_size)
    try:
        save = Save.load(path)
    except Exception as e:  # noqa: BLE001 - any unreadable file is reported, not raised
        s.error = f"{type(e).__name__}: {e}"
        return s
    s.label = save.label
    s.campaign_id = save.campaign_id
    s.campaign_name = save.campaign_name
    s.campaign_type = save.campaign_type
    s.scenario_name = save.scenario_name
    s.kind = save.kind.value
    s.turn = save.turn
    s.turn_limit = save.turn_limit
    s.difficulty = save.difficulty
    s.version = save.version
    # The game's Load dialog shows the first human side's leader and gold.
    side = next((sd for sd in save.sides if sd.is_human), save.sides[0] if save.sides else None)
    if side is not None:
        s.gold = side.gold
        s.units = len(side.units)
        s.leader_color = side.tag.get("color", "") or ""
        leader = side.leader
        if leader is not None:
            s.leader_name = leader.display_name
            s.leader_type = leader.tag.get("language_name") or leader.type_id
            s.leader_image = leader.image
    return s


class SummaryCache:
    """Summaries keyed by path, invalidated by mtime and size."""

    def __init__(self, file: Path | None = None) -> None:
        self.file = file or cache_root() / "summaries.json"
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        self._dirty = False
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8"))
            if raw.get("version") == _CACHE_VERSION:
                self._data = raw.get("summaries", {})
        except (OSError, ValueError):
            pass

    def get(self, path: Path) -> SaveSummary:
        key = str(path)
        try:
            st = path.stat()
        except OSError as e:
            return SaveSummary(key, 0, 0, error=str(e))
        with self._lock:
            cached = self._data.get(key)
        if cached and cached.get("mtime") == st.st_mtime and cached.get("size") == st.st_size:
            names = {f.name for f in fields(SaveSummary)}
            return SaveSummary(**{k: v for k, v in cached.items() if k in names})
        s = summarize(path)
        with self._lock:
            self._data[key] = asdict(s)
            self._dirty = True
        return s

    def forget(self, path: Path) -> None:
        with self._lock:
            self._data.pop(str(path), None)
            self._dirty = True

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            # drop entries for files that no longer exist
            self._data = {k: v for k, v in self._data.items() if os.path.exists(k)}
            payload = json.dumps({"version": _CACHE_VERSION, "summaries": self._data})
            self._dirty = False
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.file)
        except OSError:
            pass
