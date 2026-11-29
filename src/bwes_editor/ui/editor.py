# SPDX-License-Identifier: GPL-2.0-or-later
"""The save editor: scenario and side settings, unit list, map, unit details."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..model import Save, SaveKind, Side, Unit
from .dialogs import AddUnitDialog
from .images import ImageCache, color_swatch
from .mapview import HexMapView
from .unitpanel import UnitPanel

UNIT_ROLE = Qt.ItemDataRole.UserRole + 10
SORT_ROLE = Qt.ItemDataRole.UserRole + 11
_ROOT = QModelIndex()
COLS = ["", "Name", "Type", "Lvl", "HP", "XP", "MP", "Traits", "Where"]


class UnitsModel(QAbstractTableModel):
    def __init__(self, images: ImageCache) -> None:
        super().__init__()
        self.images = images
        self.units: list[Unit] = []

    def set_units(self, units: list[Unit]) -> None:
        self.beginResetModel()
        self.units = list(units)
        self.endResetModel()

    def unit_changed(self, unit: Unit) -> None:
        if unit in self.units:
            r = self.units.index(unit)
            self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLS) - 1))

    def rowCount(self, parent=_ROOT) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.units)

    def columnCount(self, parent=_ROOT) -> int:  # noqa: N802
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        u = self.units[index.row()]
        c = index.column()
        if role == UNIT_ROLE:
            return u
        st = u.stats
        if role == Qt.ItemDataRole.DecorationRole and c == 0:
            return QIcon(self.images.pixmap(u.save.gamedata, u.image, 36, u.side.color))
        if role in (Qt.ItemDataRole.DisplayRole, SORT_ROLE):
            sort = role == SORT_ROLE
            if c == 0:
                return (0 if u.is_leader else 1) if sort else ""
            if c == 1:
                return u.display_name.lower() if sort else (u.name or "—")
            if c == 2:
                return u.type_name
            if c == 3:
                return st.level if sort else str(st.level)
            if c == 4:
                return u.hp if sort else f"{u.hp}/{st.max_hp}"
            if c == 5:
                return (u.xp / max(1, st.max_xp)) if sort else f"{u.xp}/{st.max_xp}"
            if c == 6:
                return u.moves if sort else f"{u.moves}/{st.max_moves}"
            if c == 7:
                return ", ".join(name for _, name in st.traits)
            if c == 8:
                loc = u.location
                return (
                    (0, loc)
                    if sort and loc
                    else (1, (0, 0))
                    if sort
                    else (f"{loc[0]},{loc[1]}" if loc else "recall")
                )
        if role == Qt.ItemDataRole.FontRole and u.is_leader and c == 1:
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ItemDataRole.ForegroundRole:
            if c == 4 and u.hp < st.max_hp:
                return QColor(200, 60, 40)
            if c == 5 and u.xp >= st.max_xp:
                return QColor(40, 130, 220)
            if u.statuses().get("poisoned") and c == 1:
                return QColor(80, 160, 60)
        if role == Qt.ItemDataRole.ToolTipRole:
            atk = ", ".join(f"{a.name} {a.damage}-{a.number}" for a in st.attacks)
            return f"{u.display_name} — {u.type_name} (L{st.level})\n{atk}\nid: {u.id}"
        if role == Qt.ItemDataRole.TextAlignmentRole and c in (3, 4, 5, 6):
            return int(Qt.AlignmentFlag.AlignCenter)
        return None


class _UnitFilter(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self.where = "all"
        self.setSortRole(SORT_ROLE)

    def set_where(self, where: str) -> None:
        self.where = where
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent) -> bool:  # noqa: N802
        u: Unit = self.sourceModel().units[row]
        if self.where == "map":
            return u.on_map
        if self.where == "recall":
            return not u.on_map
        return True


def _banner(text: str, kind: str) -> QLabel:
    colors = {"info": "#2d6cdf", "warn": "#c77c02", "lock": "#7a7a7a", "error": "#c0392b"}
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet(
        f"background: {colors[kind]}22; border: 1px solid {colors[kind]};"
        " border-radius: 4px; padding: 6px;"
    )
    return lab


class SaveEditor(QWidget):
    dirtyChanged = Signal(bool)  # noqa: N815
    status = Signal(str)

    def __init__(self, images: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.images = images
        self.save: Save | None = None
        self._loading = False

        self.title = QLabel("No save open")
        self.title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        self.details = QLabel()
        self.details.setStyleSheet("color: palette(placeholder-text);")
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.banners = QVBoxLayout()

        # scenario
        self.turn = QSpinBox(minimum=1, maximum=9999)
        self.limit = QSpinBox(minimum=1, maximum=9999)
        self.no_limit = QCheckBox("no limit")
        turn_row = QHBoxLayout()
        turn_row.addWidget(QLabel("Turn"))
        turn_row.addWidget(self.turn)
        turn_row.addWidget(QLabel("of"))
        turn_row.addWidget(self.limit)
        turn_row.addWidget(self.no_limit)
        turn_row.addStretch(1)
        self.turn_box = QWidget()
        self.turn_box.setLayout(turn_row)

        # sides
        self.side_combo = QComboBox()
        self.gold = QSpinBox(minimum=-99999, maximum=9999999)
        self.gold.setSuffix(" gold")
        self.income = QSpinBox(minimum=-9999, maximum=99999)
        self.income.setToolTip("Bonus added to the side's income every turn (income= in the save)")
        self.side_info = QLabel()
        self.side_info.setWordWrap(True)
        self.side_info.setStyleSheet("color: palette(placeholder-text);")
        side_form = QFormLayout()
        side_form.addRow("Side", self.side_combo)
        side_form.addRow("Gold", self.gold)
        side_form.addRow("Income bonus", self.income)
        side_form.addRow("", self.side_info)
        self.side_box = QGroupBox("Side")
        self.side_box.setLayout(side_form)

        # units
        self.units_model = UnitsModel(images)
        self.units_proxy = _UnitFilter()
        self.units_proxy.setSourceModel(self.units_model)
        self.table = QTableView()
        self.table.setModel(self.units_proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setIconSize(
            self.table.iconSize().expandedTo(self.table.iconSize().__class__(36, 36))
        )
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.where = QComboBox()
        self.where.addItem("All units", "all")
        self.where.addItem("On the map", "map")
        self.where.addItem("Recall list", "recall")
        self.add_btn = QPushButton("Add unit…")
        unit_bar = QHBoxLayout()
        unit_bar.addWidget(self.where)
        unit_bar.addStretch(1)
        unit_bar.addWidget(self.add_btn)
        units_tab = QWidget()
        ul = QVBoxLayout(units_tab)
        ul.addLayout(unit_bar)
        ul.addWidget(self.table, 1)

        # map
        self.mapview = HexMapView(images)
        self.map_scroll = QScrollArea()
        self.map_scroll.setWidget(self.mapview)
        self.map_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zoom_in, zoom_out = QPushButton("+"), QPushButton("−")
        for b in (zoom_in, zoom_out):
            b.setFixedWidth(32)
        hint = QLabel(
            "Click a unit to select it · right-click a hex to move or place units · "
            "Shift+click moves the selected unit · Ctrl+wheel zooms"
        )
        hint.setStyleSheet("color: palette(placeholder-text);")
        hint.setWordWrap(True)
        map_bar = QHBoxLayout()
        map_bar.addWidget(hint, 1)
        map_bar.addWidget(zoom_out)
        map_bar.addWidget(zoom_in)
        map_tab = QWidget()
        ml = QVBoxLayout(map_tab)
        ml.addLayout(map_bar)
        ml.addWidget(self.map_scroll, 1)

        self.tabs = QTabWidget()
        self.tabs.addTab(units_tab, "Units")
        self.map_index = self.tabs.addTab(map_tab, "Map")

        self.panel = UnitPanel(images)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(self.side_box, 1)
        ll.addLayout(top)
        ll.addWidget(self.turn_box)
        ll.addWidget(self.tabs, 1)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(left)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setSizes([640, 440])

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.split, 1)
        self.placeholder = QLabel("Pick a save on the left to open it.")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setStyleSheet("color: palette(placeholder-text); font-size: 13pt;")

        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.details)
        lay.addLayout(self.banners)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(sep)
        lay.addWidget(self.placeholder, 1)
        lay.addWidget(self.body, 1)
        self.body.hide()

        # wiring
        self.turn.valueChanged.connect(self._turn_edited)
        self.limit.valueChanged.connect(self._limit_edited)
        self.no_limit.toggled.connect(self._limit_edited)
        self.side_combo.currentIndexChanged.connect(self._side_selected)
        self.gold.valueChanged.connect(self._gold_edited)
        self.income.valueChanged.connect(self._income_edited)
        self.where.currentIndexChanged.connect(
            lambda: self.units_proxy.set_where(self.where.currentData())
        )
        self.table.selectionModel().currentRowChanged.connect(self._row_selected)
        self.add_btn.clicked.connect(self._add_unit)
        self.panel.unitChanged.connect(self._unit_changed)
        self.panel.structureChanged.connect(self._structure_changed)
        self.panel.status.connect(self.status)
        self.mapview.unitClicked.connect(self.select_unit)
        self.mapview.moveRequested.connect(self._move_requested)
        zoom_in.clicked.connect(lambda: self.mapview.zoom(1.25))
        zoom_out.clicked.connect(lambda: self.mapview.zoom(0.8))
        self.tabs.currentChanged.connect(lambda _: self._scroll_map_to(self.panel.unit))

    # ---- loading -------------------------------------------------------------

    @property
    def side(self) -> Side | None:
        if self.save is None or not self.save.sides:
            return None
        i = self.side_combo.currentIndex()
        return self.save.sides[i] if 0 <= i < len(self.save.sides) else None

    def set_save(self, save: Save | None, notes: list[tuple[str, str]] | None = None) -> None:
        """Show ``save``. ``notes`` are (kind, text) banners, e.g. version warnings."""
        self.save = save
        self._loading = True
        try:
            self._clear_banners()
            self.placeholder.setVisible(save is None)
            self.body.setVisible(save is not None)
            if save is None:
                self.title.setText("No save open")
                self.details.setText("")
                return
            self.title.setText(f"{save.campaign_name or 'Save'} — {save.scenario_name}")
            self.update_details()
            if save.kind is SaveKind.REPLAY:
                self._add_banner(
                    "Replays can be viewed but not edited: changing one would make it play back "
                    "differently (out of sync).",
                    "lock",
                )
            elif save.kind is SaveKind.UNKNOWN:
                self._add_banner(
                    "This file doesn't look like a campaign or multiplayer save, "
                    "so editing is disabled.",
                    "lock",
                )
            elif save.kind is SaveKind.START:
                self._add_banner(
                    "Start-of-scenario save: you can edit the gold you carry over and your units "
                    "(they are all on the recall list until the scenario places them).",
                    "info",
                )
            for kind, text in notes or []:
                self._add_banner(text, kind)

            self.turn_box.setVisible(save.has_turns)
            if save.has_turns:
                self.turn.setValue(save.turn or 1)
                limit = save.turn_limit
                self.no_limit.setChecked(limit is None)
                self.limit.setValue(limit or max(save.turn or 1, 1))
                self.limit.setEnabled(limit is not None)
            self.turn_box.setEnabled(save.editable)

            self.side_combo.clear()
            for s in save.sides:
                rgb = save.gamedata.colors.rep(s.color) if save.gamedata else None
                label = f"{s.number}: {s.name}" + ("" if s.is_human else f"  ({s.controller})")
                self.side_combo.addItem(QIcon(color_swatch(rgb)), label)
            human = next((i for i, s in enumerate(save.sides) if s.is_human), 0)
            self.side_combo.setCurrentIndex(human)
            self.tabs.setTabEnabled(self.map_index, save.map() is not None)
            self.mapview.set_save(save)
            if save.map() is None:
                self.tabs.setCurrentIndex(0)
        finally:
            self._loading = False
        self._side_selected()

    def update_details(self) -> None:
        """The line under the title (also after Save As changes the file name)."""
        save = self.save
        if save is None:
            return
        parts = [
            save.kind.label,
            save.difficulty.capitalize() if save.difficulty else "",
            f"Wesnoth {save.version}",
            save.path.name if save.path else "",
        ]
        self.details.setText("   ·   ".join(p for p in parts if p))

    def refresh_gamedata(self, notes: list[tuple[str, str]] | None = None) -> None:
        """Re-render after game data arrived for the current save."""
        if self.save is None:
            return
        current = self.panel.unit
        side_index = self.side_combo.currentIndex()
        self.set_save(self.save, notes)
        if 0 <= side_index < self.side_combo.count():
            self.side_combo.setCurrentIndex(side_index)
        if current is not None:
            self.select_unit(current)

    def _clear_banners(self) -> None:
        while self.banners.count():
            w = self.banners.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    def _add_banner(self, text: str, kind: str) -> None:
        self.banners.addWidget(_banner(text, kind))

    # ---- side / units --------------------------------------------------------

    def _side_selected(self) -> None:
        side = self.side
        if self._loading:
            return
        self._loading = True
        try:
            if side is None:
                self.units_model.set_units([])
                self.side_box.setEnabled(False)
                return
            self.gold.setValue(side.gold)
            self.income.setValue(side.income)
            self.income.setEnabled(side.has_income and self.save.editable)
            self.gold.setEnabled(self.save.editable)
            self.side_box.setEnabled(True)
            info = []
            if side.team_name:
                info.append(f"team {side.team_name}")
            if self.save.kind is SaveKind.MID:
                info.append(f"{side.villages} villages")
            if side.recruits:
                db = self.save.units_db
                names = [(db.get(r).name if db and db.get(r) else r) for r in side.recruits]
                info.append("recruits: " + ", ".join(names))
            self.side_info.setText(" · ".join(info))
            self.add_btn.setEnabled(self.save.editable and self.save.gamedata is not None)
            self.units_model.set_units(side.units)
            self.units_proxy.sort(0, Qt.SortOrder.AscendingOrder)
            self.table.resizeColumnsToContents()
        finally:
            self._loading = False
        self.panel.set_unit(None)
        if self.units_proxy.rowCount():
            self.table.selectRow(0)

    def _row_selected(self, current: QModelIndex, _previous: QModelIndex) -> None:
        unit = current.data(UNIT_ROLE) if current.isValid() else None
        self.panel.set_unit(unit)
        self.mapview.set_selected(unit)
        self._scroll_map_to(unit)

    def _scroll_map_to(self, unit: Unit | None) -> None:
        if unit is None or self.tabs.currentIndex() != self.map_index:
            return
        c = self.mapview.unit_center(unit)
        if c is not None:
            self.map_scroll.ensureVisible(int(c.x()), int(c.y()), 160, 160)

    def select_unit(self, unit: Unit) -> None:
        if self.save is None:
            return
        if unit.side is not self.side:
            self.side_combo.setCurrentIndex(self.save.sides.index(unit.side))
        if unit not in self.units_model.units:
            return
        if not self.units_proxy.filterAcceptsRow(self.units_model.units.index(unit), QModelIndex()):
            self.where.setCurrentIndex(0)
        src = self.units_model.index(self.units_model.units.index(unit), 0)
        idx = self.units_proxy.mapFromSource(src)
        self.table.selectRow(idx.row())
        self.table.scrollTo(idx)

    def _unit_changed(self, unit: Unit) -> None:
        self.units_model.unit_changed(unit)
        self.mapview.update()
        self._mark_dirty()

    def _structure_changed(self, unit: Unit | None) -> None:
        side = self.side
        if side is not None:
            self.units_model.set_units(side.units)
        self.mapview.refresh()
        self._mark_dirty()
        if unit is not None and unit in side.units:
            self.select_unit(unit)

    def _add_unit(self) -> None:
        save, side = self.save, self.side
        if save is None or side is None or save.gamedata is None:
            return
        dlg = AddUnitDialog(save, side, self.images, self)
        if dlg.exec():
            try:
                unit = dlg.create()
            except ValueError as e:
                self.status.emit(str(e))
                return
            if unit is not None:
                where = f"at {unit.location}" if unit.on_map else "to the recall list"
                self.status.emit(f"Added {unit.display_name} ({unit.type_name}) {where}")
                self._structure_changed(unit)

    def _move_requested(self, unit: Unit, x: int, y: int) -> None:
        if self.save is None or not self.save.editable:
            return
        try:
            unit.move_to(x, y)
        except ValueError as e:
            self.status.emit(str(e))
            return
        self.status.emit(f"Moved {unit.display_name} to ({x}, {y})")
        self._structure_changed(unit)
        self.panel.refresh()

    # ---- scenario / side edits -------------------------------------------------

    def _mark_dirty(self) -> None:
        self.dirtyChanged.emit(bool(self.save and self.save.dirty))

    def _turn_edited(self) -> None:
        if self._loading or self.save is None or not self.save.editable:
            return
        self.save.turn = self.turn.value()
        self._mark_dirty()

    def _limit_edited(self) -> None:
        if self._loading or self.save is None or not self.save.editable:
            return
        self.limit.setEnabled(not self.no_limit.isChecked())
        self.save.turn_limit = None if self.no_limit.isChecked() else self.limit.value()
        self._mark_dirty()

    def _gold_edited(self) -> None:
        side = self.side
        if self._loading or side is None or not self.save.editable:
            return
        side.gold = self.gold.value()
        self._mark_dirty()

    def _income_edited(self) -> None:
        side = self.side
        if self._loading or side is None or not self.save.editable:
            return
        side.income = self.income.value()
        self._mark_dirty()
