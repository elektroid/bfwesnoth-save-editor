# SPDX-License-Identifier: GPL-2.0-or-later
"""Dialogs: picking a unit type, adding a unit."""

from __future__ import annotations

import random

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..gamedata import GameData, UnitType
from ..model import Save, Side
from .images import ImageCache


class UnitTypeList(QWidget):
    """Searchable list of unit types, recruitable / suggested ones first."""

    def __init__(
        self,
        gd: GameData,
        images: ImageCache,
        team_color: str,
        first: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.gd = gd
        self.search = QLineEdit(
            placeholderText="Search unit types (name, race, level)…", clearButtonEnabled=True
        )
        self.show_hidden = QCheckBox("Include hidden/special types")
        self.list = QListWidget()
        self.list.setIconSize(QSize(36, 36))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.show_hidden)
        first = [t for t in (first or []) if gd.units.get(t)]
        rest = sorted(
            (t for t in gd.units.types.values() if t.id not in first),
            key=lambda t: (t.level, t.name.lower()),
        )
        for i, ut in enumerate([gd.units.get(t) for t in first] + rest):
            assert ut is not None
            race = gd.units.races.get(ut.race)
            label = f"{ut.name}   ·   L{ut.level} {race.name if race else ut.race}   ·   {ut.cost}g"
            it = QListWidgetItem(images.pixmap(gd, ut.image, 36, team_color), label)
            it.setData(Qt.ItemDataRole.UserRole, ut.id)
            it.setData(
                Qt.ItemDataRole.UserRole + 1, ut.do_not_list or ut.id.startswith(("Fake", "fake"))
            )
            it.setData(Qt.ItemDataRole.UserRole + 2, i < len(first))
            it.setToolTip(ut.id)
            self.list.addItem(it)
        self.search.textChanged.connect(self._filter)
        self.show_hidden.toggled.connect(self._filter)
        self._filter()

    def _filter(self) -> None:
        words = self.search.text().lower().split()
        hidden_ok = self.show_hidden.isChecked()
        for i in range(self.list.count()):
            it = self.list.item(i)
            hay = (it.text() + " " + it.toolTip()).lower()
            hide = (bool(it.data(Qt.ItemDataRole.UserRole + 1)) and not hidden_ok) or not all(
                w in hay for w in words
            )
            it.setHidden(hide)
        for i in range(self.list.count()):
            if not self.list.item(i).isHidden():
                self.list.setCurrentRow(i)
                break

    def current(self) -> UnitType | None:
        it = self.list.currentItem()
        if it is None or it.isHidden():
            return None
        return self.gd.units.get(it.data(Qt.ItemDataRole.UserRole))


class ChangeTypeDialog(QDialog):
    def __init__(
        self, gd: GameData, images: ImageCache, unit, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Change unit type — {unit.display_name}")
        self.resize(460, 560)
        suggestions = list(unit.type.advances_to) if unit.type else []
        self.types = UnitTypeList(gd, images, unit.side.color, suggestions)
        note = QLabel(
            "The unit keeps its name, traits and XP history; HP and moves are reset to the "
            "new type's maximum, and XP to 0. Suggested advancements are listed first."
        )
        note.setWordWrap(True)
        self.heal = QCheckBox("Restore full HP")
        self.heal.setChecked(True)
        self.keep_xp = QCheckBox("Keep current XP")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.types.list.itemDoubleClicked.connect(lambda _: self.accept())
        lay = QVBoxLayout(self)
        lay.addWidget(note)
        lay.addWidget(self.types, 1)
        lay.addWidget(self.heal)
        lay.addWidget(self.keep_xp)
        lay.addWidget(buttons)


class AddUnitDialog(QDialog):
    def __init__(
        self, save: Save, side: Side, images: ImageCache, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        gd = save.gamedata
        assert gd is not None
        self.save, self.side, self.gd = save, side, gd
        self.rng = random.Random()
        self.setWindowTitle(f"Add unit to {side.name}")
        self.resize(520, 640)
        first = side.recruits or sorted({u.type_id for u in side.units})
        self.types = UnitTypeList(gd, images, side.color, first)
        self.name = QLineEdit()
        reroll = QPushButton("🎲")
        reroll.setToolTip("Random name")
        reroll.setFixedWidth(36)
        self.gender = QComboBox()
        self.random_traits = QCheckBox("Random traits (as when recruiting)")
        self.random_traits.setChecked(True)
        self.where = QComboBox()
        self.where.addItem("Recall list", "recall")
        if save.map() is not None and side.leader is not None and side.leader.on_map:
            self.where.addItem("On the map, next to the leader", "map")
        name_row = QHBoxLayout()
        name_row.addWidget(self.name, 1)
        name_row.addWidget(reroll)
        form = QFormLayout()
        form.addRow("Name", name_row)
        form.addRow("Gender", self.gender)
        form.addRow("Traits", self.random_traits)
        form.addRow("Place", self.where)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add unit")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.types, 1)
        lay.addLayout(form)
        lay.addWidget(buttons)
        reroll.clicked.connect(self._random_name)
        self.types.list.currentItemChanged.connect(lambda *_: self._type_changed())
        self.gender.currentIndexChanged.connect(lambda *_: self._random_name())
        self._type_changed()

    def _type_changed(self) -> None:
        ut = self.types.current()
        self.gender.blockSignals(True)
        self.gender.clear()
        for g in ut.genders if ut else ["male"]:
            self.gender.addItem(g.capitalize(), g)
        self.gender.blockSignals(False)
        self._random_name()

    def _random_name(self) -> None:
        ut = self.types.current()
        race = self.gd.units.race_of(ut) if ut else None
        g = self.gender.currentData() or "male"
        self.name.setText(race.random_name(g, self.rng) if race else "")

    def create(self):
        ut = self.types.current()
        if ut is None:
            return None
        location = None
        if self.where.currentData() == "map" and self.side.leader and self.side.leader.location:
            location = self.save.free_hex_near(*self.side.leader.location)
        gender = self.gender.currentData() or "male"
        traits = None  # None: roll them like the game does
        if not self.random_traits.isChecked():  # still give the traits the type must have
            pool = self.gd.units.available_traits(ut.for_unit(gender))
            traits = [t for t in pool if t.get("availability") == "musthave"]
        return self.side.add_unit(
            ut.id,
            name=self.name.text().strip(),
            gender=gender,
            traits=traits,
            location=location,
            rng=self.rng,
        )
