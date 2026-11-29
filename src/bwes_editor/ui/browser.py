# SPDX-License-Identifier: GPL-2.0-or-later
"""The save browser: every save grouped by campaign, newest first.

The list keeps itself current: it watches the save folders, and re-reads only the
files whose modification time or size changed (also when asked to, with F5 or the
refresh button, and when the window is activated).
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QFileSystemWatcher,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QIcon, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..model import SaveKind
from ..saves import SaveDir, SaveSummary, SummaryCache, list_save_files
from .tasks import run_async

PATH_ROLE = Qt.ItemDataRole.UserRole + 1
SORT_ROLE = Qt.ItemDataRole.UserRole + 2
KIND_ROLE = Qt.ItemDataRole.UserRole + 3

COLUMNS = ["Save", "Kind", "Turn", "Leader", "Gold", "Difficulty", "Modified", "Version"]
MODIFIED = COLUMNS.index("Modified")
_KIND_SHORT = {
    SaveKind.START: "Start",
    SaveKind.MID: "Mid",
    SaveKind.REPLAY: "Replay",
    SaveKind.UNKNOWN: "?",
}


class _Filter(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self.text = ""
        self.kind: str | None = None
        self.setRecursiveFilteringEnabled(True)
        self.setSortRole(SORT_ROLE)

    def set_filter(self, text: str, kind: str | None) -> None:
        self.text, self.kind = text.lower().strip(), kind
        self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:  # noqa: N802
        src = self.sourceModel()
        idx = src.index(row, 0, parent)
        if src.hasChildren(idx):  # groups: shown when any child matches
            return False
        if self.kind and idx.data(KIND_ROLE) != self.kind:
            return False
        if not self.text:
            return True
        cols = range(src.columnCount())
        hay = " ".join(str(src.index(row, c, parent).data() or "") for c in cols)
        hay += " " + str(parent.data() or "") + " " + Path(str(idx.data(PATH_ROLE) or "")).name
        return all(word in hay.lower() for word in self.text.split())


class SaveBrowser(QWidget):
    saveActivated = Signal(Path)  # noqa: N815 - Qt naming

    def __init__(self, cache: SummaryCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cache = cache
        self.dirs: list[SaveDir] = []
        self._loading = 0
        self._groups: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._rows: dict[str, list[QStandardItem]] = {}
        self._stamps: dict[str, tuple[float, int]] = {}  # (mtime, size) as listed
        self._unreadable: set[str] = set()
        self._busy = False  # a (re)load is reading files
        self._again = False  # a refresh was asked for meanwhile

        # file events come in bursts (Wesnoth writes a save, then deletes an old
        # autosave): wait for the burst to end
        self._debounce = QTimer(self, singleShot=True, interval=700)
        self._debounce.timeout.connect(self.refresh)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _path: self.schedule_refresh())

        self.search = QLineEdit(placeholderText="Filter saves…", clearButtonEnabled=True)
        self.kind = QComboBox()
        self.kind.addItem("All kinds", None)
        for k in (SaveKind.MID, SaveKind.START, SaveKind.REPLAY):
            self.kind.addItem(k.label, k.value)
        self.refresh_btn = QToolButton()
        icon = QIcon.fromTheme("view-refresh")
        if icon.isNull():
            self.refresh_btn.setText("⟳")
        else:
            self.refresh_btn.setIcon(icon)
        self.refresh_btn.setAutoRaise(True)
        self.refresh_btn.setToolTip(
            "Refresh the list (F5)\nIt also refreshes by itself when saves appear or change."
        )
        self.refresh_btn.clicked.connect(self.refresh)
        self.status = QLabel()
        self.status.setStyleSheet("color: palette(placeholder-text);")

        self.model = QStandardItemModel(0, len(COLUMNS))
        self.model.setHorizontalHeaderLabels(COLUMNS)
        self.proxy = _Filter()
        self.proxy.setSourceModel(self.model)

        self.view = QTreeView()
        self.view.setModel(self.proxy)
        self.view.setUniformRowHeights(True)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.view.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        self.view.activated.connect(self._activated)
        self.view.clicked.connect(self._activated)
        self.proxy.layoutChanged.connect(self._span_groups)
        self.proxy.rowsInserted.connect(lambda *_: self._span_groups())

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.kind)
        top.addWidget(self.refresh_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.status)

        self.search.textChanged.connect(self._refilter)
        self.kind.currentIndexChanged.connect(self._refilter)

    # ---- loading -------------------------------------------------------------

    def set_dirs(self, dirs: list[SaveDir]) -> None:
        self.dirs = dirs
        old = self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        existing = [str(d.path) for d in dirs if d.path.is_dir()]
        if existing:
            self.watcher.addPaths(existing)
        self.reload()

    def _list_files(self) -> dict[str, tuple[SaveDir, Path]]:
        return {str(p): (d, p) for d in self.dirs for p in list_save_files(d.path)}

    def reload(self) -> None:
        """Rebuild the whole list (after the folders changed)."""
        self.model.removeRows(0, self.model.rowCount())
        self._groups.clear()
        self._rows.clear()
        self._stamps.clear()
        self._unreadable.clear()
        files = list(self._list_files().values())
        self._loading += 1
        if not files:
            self.status.setText("No saves found. Use File ▸ Open… or Settings ▸ Save folders…")
            return
        self.status.setText(f"Reading {len(files)} saves…")
        self._read(files, full=True)

    def schedule_refresh(self) -> None:
        """Refresh soon (coalesces bursts of file events)."""
        self._debounce.start()

    def refresh(self) -> None:
        """Bring the list up to date: drop deleted saves, (re)read new and changed ones.

        Keeps the selection, sort order, filter and collapsed campaigns.
        """
        self._debounce.stop()
        if self._busy:
            self._again = True
            return
        files = self._list_files()
        for path in [p for p in self._rows if p not in files]:
            self._remove(path)
        changed = []
        for key, (d, p) in files.items():
            try:
                st = p.stat()
            except OSError:
                continue
            if self._stamps.get(key) != (st.st_mtime, st.st_size):
                changed.append((d, p))
        if changed:
            self.status.setText(f"Reading {len(changed)} new or changed saves…")
            self._read(changed, full=False)
        else:
            self._show_count()

    def _read(self, files: list[tuple[SaveDir, Path]], full: bool) -> None:
        """Summarize ``files`` off the GUI thread, adding rows as they come."""
        self._busy = True
        token = self._loading
        selected = self.current_path()

        def work(report):
            for d, p in files:
                report((d, self.cache.get(p)))
            self.cache.flush()
            return len(files)

        def done(_n: int) -> None:
            self._busy = False
            if token != self._loading:
                return
            if full:
                self._finished()
            else:
                self._show_count()
                if selected and self.current_path() != selected:
                    self.select_path(Path(selected))
            if self._again:
                self._again = False
                self.refresh()

        def failed(msg: str) -> None:
            self._busy = False
            self.status.setText("Error reading saves: " + msg.splitlines()[0])

        run_async(
            work,
            on_done=done,
            on_progress=lambda item: token == self._loading and self._add(*item),
            on_error=failed,
        )

    def _show_count(self) -> None:
        n = len(self._rows)
        self.status.setText(f"{n} saves in {len(self.dirs)} folder(s)")
        # an unreadable save that was just written may have been caught half-written
        # by the game (writes that don't touch the folder aren't watched): look again
        now = time.time()
        if any(now - self._stamps[p][0] < 30 for p in self._unreadable if p in self._stamps):
            QTimer.singleShot(2000, self.refresh)

    def _finished(self) -> None:
        self._show_count()
        self.view.sortByColumn(MODIFIED, Qt.SortOrder.DescendingOrder)
        self.view.expandAll()
        for c in range(1, len(COLUMNS)):
            self.view.resizeColumnToContents(c)
        self.view.setColumnWidth(0, max(200, min(320, self.view.sizeHintForColumn(0) + 20)))
        self._span_groups()

    def _span_groups(self) -> None:
        """Let campaign rows use the full width (their names are long)."""
        for r in range(self.proxy.rowCount()):
            self.view.setFirstColumnSpanned(r, QModelIndex(), True)

    def _group(self, d: SaveDir, s: SaveSummary) -> QStandardItem:
        name = s.campaign_name or ("Unreadable files" if s.error else "Other")
        if s.campaign_type == "multiplayer" and not s.campaign_name:
            name = "Multiplayer"
        key = f"{name}\0{d.series}"
        entry = self._groups.get(key)
        created = entry is None
        if entry is None:
            label = f"{name}  ({d.label})" if len(self.dirs) > 1 else name
            g = QStandardItem(label)
            font = g.font()
            font.setBold(True)
            g.setFont(font)
            g.setData(label.lower(), SORT_ROLE)
            filler = [QStandardItem("") for _ in COLUMNS[1:]]
            for f in filler:
                f.setData("", SORT_ROLE)
            newest = filler[MODIFIED - 1]
            newest.setData(0.0, SORT_ROLE)
            self.model.appendRow([g, *filler])
            entry = self._groups[key] = (g, newest)
        g, newest = entry
        # campaigns sort by their most recent save, like the game's Load dialog
        if s.mtime > (newest.data(SORT_ROLE) or 0.0):
            newest.setData(s.mtime, SORT_ROLE)
        if created:
            self.view.expand(self.proxy.mapFromSource(g.index()))
        return g

    def _items(self, s: SaveSummary) -> list[QStandardItem]:
        kind = s.save_kind
        name = Path(s.path).name
        title = name if s.error else (s.scenario_name or s.label or name)
        if kind is SaveKind.MID and "Auto-Save" in name:
            title += "  (autosave)"
        leader = s.leader_name or s.leader_type or ""
        cells = [
            (title, title.lower()),
            ("Error" if s.error else _KIND_SHORT[kind], kind.value),
            (s.turn_text, s.turn or 0),
            (leader, leader.lower()),
            ("" if s.gold is None else str(s.gold), s.gold or 0),
            ((s.difficulty or "").capitalize(), s.difficulty or ""),
            (datetime.fromtimestamp(s.mtime).strftime("%Y-%m-%d %H:%M"), s.mtime),
            (s.version, s.version),
        ]
        items = []
        for text, sort in cells:
            it = QStandardItem(text)
            it.setData(sort, SORT_ROLE)
            it.setData(s.path, PATH_ROLE)
            it.setData(kind.value, KIND_ROLE)
            items.append(it)
        tip = s.error or (
            f"{name}\n{kind.label} · {s.difficulty} · "
            f"leader {s.leader_name} ({s.leader_type}) · {s.units} units"
        )
        items[0].setToolTip(tip)
        if s.error:
            for it in items:
                it.setForeground(Qt.GlobalColor.red)
        return items

    def _add(self, d: SaveDir, s: SaveSummary) -> None:
        if s.path in self._rows:  # changed on disk: replace its row
            self._remove(s.path)
        g = self._group(d, s)
        items = self._items(s)
        g.appendRow(items)
        self._rows[s.path] = items
        self._stamps[s.path] = (s.mtime, s.size)
        if s.error:
            self._unreadable.add(s.path)

    def _remove(self, path: str) -> None:
        items = self._rows.pop(path, None)
        self._stamps.pop(path, None)
        self._unreadable.discard(path)
        if items is None:
            return
        g = items[0].parent()
        if g is None:
            return
        g.removeRow(items[0].row())
        key = next((k for k, (grp, _) in self._groups.items() if grp is g), None)
        if g.rowCount() == 0:  # the campaign's last save is gone
            self.model.removeRow(g.row())
            if key is not None:
                del self._groups[key]
        elif key is not None:
            newest = self._groups[key][1]
            times = [g.child(r, MODIFIED).data(SORT_ROLE) or 0.0 for r in range(g.rowCount())]
            newest.setData(max(times), SORT_ROLE)

    def refresh_file(self, path: Path) -> None:
        """Re-read one save right away (after the editor wrote it)."""
        s = self.cache.get(path)
        self.cache.flush()
        d = next((d for d in self.dirs if Path(path).parent == d.path), None)
        if d is not None:
            self._add(d, s)
        else:
            self._remove(str(path))

    def current_path(self) -> str | None:
        idx = self.view.currentIndex()
        return idx.data(PATH_ROLE) if idx.isValid() else None

    def select_path(self, path: Path) -> None:
        items = self._rows.get(str(path))
        if items:
            idx = self.proxy.mapFromSource(items[0].index())
            self.view.setCurrentIndex(idx)
            self.view.scrollTo(idx)

    # ---- interaction ---------------------------------------------------------

    def _activated(self, idx: QModelIndex) -> None:
        path = idx.data(PATH_ROLE)
        if path:
            self.saveActivated.emit(Path(path))

    def _refilter(self) -> None:
        self.proxy.set_filter(self.search.text(), self.kind.currentData())
        self.view.expandAll()
        self._span_groups()
