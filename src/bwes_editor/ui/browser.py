# SPDX-License-Identifier: GPL-2.0-or-later
"""The save browser: every save grouped by campaign, newest first."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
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

        self.search = QLineEdit(placeholderText="Filter saves…", clearButtonEnabled=True)
        self.kind = QComboBox()
        self.kind.addItem("All kinds", None)
        for k in (SaveKind.MID, SaveKind.START, SaveKind.REPLAY):
            self.kind.addItem(k.label, k.value)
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
        self.reload()

    def reload(self) -> None:
        self.model.removeRows(0, self.model.rowCount())
        self._groups.clear()
        self._rows.clear()
        files = [(d, p) for d in self.dirs for p in list_save_files(d.path)]
        self._loading += 1
        if not files:
            self.status.setText("No saves found. Use File ▸ Open… or Settings ▸ Save folders…")
            return
        self.status.setText(f"Reading {len(files)} saves…")
        token = self._loading

        def work(report):
            for d, p in files:
                report((d, self.cache.get(p)))
            self.cache.flush()
            return len(files)

        run_async(
            work,
            on_done=lambda n: token == self._loading and self._finished(n),
            on_progress=lambda item: token == self._loading and self._add(*item),
            on_error=lambda msg: self.status.setText("Error reading saves: " + msg.splitlines()[0]),
        )

    def _finished(self, n: int) -> None:
        self.status.setText(f"{n} saves in {len(self.dirs)} folder(s)")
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
        g = self._group(d, s)
        items = self._items(s)
        g.appendRow(items)
        self._rows[s.path] = items

    def refresh_file(self, path: Path) -> None:
        """Re-read one save after it was written (or newly created)."""
        s = self.cache.get(path)
        self.cache.flush()
        old = self._rows.pop(str(path), None)
        if old is not None:
            parent = old[0].parent()
            if parent is not None:
                parent.removeRow(old[0].row())
        d = next((d for d in self.dirs if Path(path).parent == d.path), None)
        if d is not None:
            self._add(d, s)
            self.view.expandAll()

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
