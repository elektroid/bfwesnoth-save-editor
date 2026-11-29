# SPDX-License-Identifier: GPL-2.0-or-later
"""Detail panel for one unit: everything that can be edited about it."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..gamedata import trait_display_name, ui_text
from ..model import EDITABLE_STATUSES, Unit
from .dialogs import ChangeTypeDialog
from .images import ImageCache

_CONTROLLERS = {"human": "human", "ai": "AI", "null": "empty", "network": "network player"}

_READONLY_STATUSES = {
    "not_living": "Not living",
    "undrainable": "Undrainable",
    "unplagueable": "Unplagueable",
    "unpoisonable": "Unpoisonable",
    "uncovered": "Uncovered",
}


class _StatRow(QWidget):
    """``value / max`` with an override for the max and a reset button."""

    valueEdited = Signal(int)  # noqa: N815
    maxEdited = Signal(object)  # noqa: N815 - int or None (clear override)

    def __init__(self, minimum: int) -> None:
        super().__init__()
        self.value = QSpinBox(minimum=minimum, maximum=99999)
        self.max = QSpinBox(minimum=max(minimum, 0), maximum=99999)
        self.max.setToolTip(
            "Maximum. Changing it stores an override in the save, which the game keeps "
            "until the unit's next level-up."
        )
        self.reset = QToolButton(text="↺")
        self.reset.setToolTip("Remove the override and use the computed maximum")
        self.fill = QToolButton(text="Max")
        self.fill.setToolTip("Set to the maximum")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.value)
        lay.addWidget(QLabel("/"))
        lay.addWidget(self.max)
        lay.addWidget(self.fill)
        lay.addWidget(self.reset)
        lay.addStretch(1)
        self._shown = (None, None)
        self.value.editingFinished.connect(self._value_done)
        self.max.editingFinished.connect(self._max_done)
        self.reset.clicked.connect(lambda: self.maxEdited.emit(None))
        self.fill.clicked.connect(lambda: self.valueEdited.emit(self.max.value()))

    def _value_done(self) -> None:  # editingFinished also fires on plain focus loss
        if self.value.value() != self._shown[0]:
            self.valueEdited.emit(self.value.value())

    def _max_done(self) -> None:
        if self.max.value() != self._shown[1]:
            self.maxEdited.emit(self.max.value())

    def show_values(
        self, value: int, maximum: int, overridden: bool, value_cap: int | None = None
    ) -> None:
        self._shown = (value, maximum)
        for w in (self.value, self.max):
            w.blockSignals(True)
        self.max.setValue(maximum)
        self.value.setMaximum(value_cap if value_cap is not None else 99999)
        self.value.setValue(value)
        self.reset.setEnabled(overridden)
        f = self.max.font()
        f.setItalic(overridden)
        self.max.setFont(f)
        for w in (self.value, self.max):
            w.blockSignals(False)


class UnitPanel(QScrollArea):
    unitChanged = Signal(object)  # noqa: N815 - Unit: stats/fields changed
    structureChanged = Signal(object)  # noqa: N815 - Unit or None: added/removed/moved/type
    status = Signal(str)

    def __init__(self, images: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.images = images
        self.unit: Unit | None = None
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.setWidget(body)
        self.setMinimumWidth(400)

        self.empty = QLabel("Select a unit to see and edit it.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet("color: palette(placeholder-text); padding: 40px;")

        # header: portrait + identity
        self.portrait = QLabel()
        self.portrait.setFixedSize(150, 150)
        self.portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sprite = QLabel()
        self.sprite.setFixedSize(72, 72)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 15pt; font-weight: 600;")
        self.title.setWordWrap(True)
        self.subtitle = QLabel()
        self.subtitle.setWordWrap(True)
        self.subtitle.setStyleSheet("color: palette(placeholder-text);")
        # the unit's side, in its team color: which army is this?
        self.side_badge = QLabel()
        self.side_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.relation = QLabel()
        side_row = QHBoxLayout()
        side_row.addWidget(self.side_badge)
        side_row.addWidget(self.relation)
        side_row.addStretch(1)
        ident = QVBoxLayout()
        ident.addWidget(self.sprite)
        ident.addWidget(self.title)
        ident.addLayout(side_row)
        ident.addWidget(self.subtitle)
        ident.addStretch(1)
        self.side_stripe = QFrame()  # a bar in the team color down the header's edge
        self.side_stripe.setFixedWidth(6)
        self.header = QWidget()
        head = QHBoxLayout(self.header)
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.side_stripe)
        head.addWidget(self.portrait)
        head.addLayout(ident, 1)

        # basics
        self.name = QLineEdit()
        self.type_label = QLabel()
        self.change_type = QPushButton("Change type…")
        self.level_up = QPushButton("Level up")
        self.type_label.setWordWrap(True)
        type_buttons = QHBoxLayout()
        type_buttons.addWidget(self.level_up)
        type_buttons.addWidget(self.change_type)
        type_buttons.addStretch(1)
        self.hp = _StatRow(1)
        self.xp = _StatRow(0)
        self.mp = _StatRow(0)
        self.where = QLabel()
        self.move_btn = QPushButton()
        self.where.setWordWrap(True)
        where_row = QHBoxLayout()
        where_row.addWidget(self.where, 1)
        where_row.addWidget(self.move_btn)
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Type", self.type_label)
        form.addRow("", type_buttons)
        form.addRow("HP", self.hp)
        form.addRow("XP", self.xp)
        form.addRow("Moves", self.mp)
        form.addRow("Location", where_row)

        # statuses
        self.status_box = QGroupBox("Status")
        grid = QGridLayout(self.status_box)
        self.status_checks: dict[str, QCheckBox] = {}
        for i, (key, label) in enumerate(EDITABLE_STATUSES.items()):
            cb = QCheckBox(label)
            cb.toggled.connect(lambda on, k=key: self._set_status(k, on))
            grid.addWidget(cb, i // 2, i % 2)
            self.status_checks[key] = cb
        self.fixed_status = QLabel()
        self.fixed_status.setStyleSheet("color: palette(placeholder-text);")
        grid.addWidget(self.fixed_status, 3, 0, 1, 2)

        # traits
        self.traits_box = QGroupBox("Traits")
        self.trait_list = QListWidget()
        self.trait_list.setMaximumHeight(110)
        self.trait_add = QComboBox()
        self.trait_add.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.trait_add_btn = QPushButton("Add")
        self.trait_remove_btn = QPushButton("Remove")
        tr = QHBoxLayout()
        tr.addWidget(self.trait_add, 1)
        tr.addWidget(self.trait_add_btn)
        tr.addWidget(self.trait_remove_btn)
        tl = QVBoxLayout(self.traits_box)
        tl.addWidget(self.trait_list)
        tl.addLayout(tr)

        # read-only info
        self.info_box = QGroupBox("Attacks && abilities")
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.RichText)
        QVBoxLayout(self.info_box).addWidget(self.info)

        self.delete_btn = QPushButton("Delete unit…")
        self.uid = QLabel()
        self.uid.setStyleSheet("color: palette(placeholder-text); font-size: 8pt;")
        self.uid.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bottom = QHBoxLayout()
        bottom.addWidget(self.uid, 1)
        bottom.addWidget(self.delete_btn)

        self.content = QWidget()
        cl = QVBoxLayout(self.content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.header)
        cl.addLayout(form)
        cl.addWidget(self.status_box)
        cl.addWidget(self.traits_box)
        cl.addWidget(self.info_box)
        cl.addLayout(bottom)
        cl.addStretch(1)
        outer = QVBoxLayout(body)
        outer.addWidget(self.empty)
        outer.addWidget(self.content)

        self.name.editingFinished.connect(self._set_name)
        self.hp.valueEdited.connect(lambda v: self._edit(lambda u: setattr(u, "hp", v)))
        self.xp.valueEdited.connect(lambda v: self._edit(lambda u: setattr(u, "xp", v)))
        self.mp.valueEdited.connect(lambda v: self._edit(lambda u: setattr(u, "moves", v)))
        self.hp.maxEdited.connect(
            lambda v: self._edit(lambda u: u.set_max_override("max_hitpoints", v))
        )
        self.xp.maxEdited.connect(
            lambda v: self._edit(lambda u: u.set_max_override("max_experience", v))
        )
        self.mp.maxEdited.connect(
            lambda v: self._edit(lambda u: u.set_max_override("max_moves", v))
        )
        self.trait_add_btn.clicked.connect(self._add_trait)
        self.trait_remove_btn.clicked.connect(self._remove_trait)
        self.trait_list.currentItemChanged.connect(lambda *_: self._update_trait_buttons())
        self.change_type.clicked.connect(self._change_type)
        self.level_up.clicked.connect(self._level_up)
        self.move_btn.clicked.connect(self._toggle_location)
        self.delete_btn.clicked.connect(self._delete)
        self.set_unit(None)

    # ---- display -------------------------------------------------------------

    def _show_side(self, u: Unit) -> None:
        side = u.side
        r, g, b = side.rgb
        color = f"#{r:02x}{g:02x}{b:02x}"
        # text that stays readable on any team color (WCAG relative luminance)
        lum = sum(
            w * ((c / 255) / 12.92 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4)
            for w, c in zip((0.2126, 0.7152, 0.0722), (r, g, b), strict=True)
        )
        text = "black" if lum > 0.4 else "white"
        border = f"#{r * 3 // 4:02x}{g * 3 // 4:02x}{b * 3 // 4:02x}"
        self.side_badge.setText(f"Side {side.number} · {side.name}")
        self.side_badge.setStyleSheet(
            f"background: {color}; color: {text}; border: 1px solid {border};"
            " border-radius: 10px; padding: 2px 10px; font-weight: 600;"
        )
        self.side_badge.setToolTip(f"Team color: {side.color}")
        controller = _CONTROLLERS.get(side.controller, side.controller)
        relation = side.relation
        if relation == "player":
            players = sum(1 for s in u.save.sides if s.is_human)
            label, tone = ("Your side" if players == 1 else "Human player"), "#2a6fdb"
        elif relation == "ally":
            label, tone = f"Ally · {controller}", "#2e9d3a"
        elif relation == "enemy":
            label, tone = f"Enemy · {controller}", "#d23a2a"
        else:
            label, tone = controller.capitalize(), "palette(placeholder-text)"
        self.relation.setText(label)
        self.relation.setStyleSheet(f"color: {tone}; font-weight: 600;")
        team = side.team_name
        self.relation.setToolTip(f"Team: {team}" if team else "")
        self.side_stripe.setStyleSheet(f"background: {color}; border-radius: 3px;")

    def set_unit(self, unit: Unit | None) -> None:
        self.unit = unit
        self.empty.setVisible(unit is None)
        self.content.setVisible(unit is not None)
        if unit is not None:
            self.refresh()

    def refresh(self) -> None:
        u = self.unit
        if u is None:
            return
        save, gd = u.save, u.save.gamedata
        editable = save.editable
        st = u.stats
        has_db = gd is not None and st.type is not None

        self.portrait.setPixmap(
            self.images.pixmap(gd, u.profile, 150)
            if u.profile
            else self.images.pixmap(gd, u.image, 150, u.side.color)
        )
        self.sprite.setPixmap(self.images.pixmap(gd, u.image, 72, u.side.color))
        self.title.setText(u.display_name + ("  👑" if u.is_leader else ""))
        bits = [f"Level {st.level} {u.type_name}"]
        if st.type is not None:
            race = gd.units.races.get(st.type.race) if gd else None
            bits.append(
                ", ".join(x for x in (race.name if race else st.type.race, st.type.alignment) if x)
            )
        self.subtitle.setText(" · ".join(bits))
        self._show_side(u)

        self.name.blockSignals(True)
        self.name.setText(u.name)
        self.name.blockSignals(False)
        same = u.type_id == u.type_name
        self.type_label.setText(
            u.type_name if same else f"{u.type_name}  <span style='color:gray'>({u.type_id})</span>"
        )

        ov = st.overrides
        self.hp.show_values(u.hp, st.max_hp, "max_hitpoints" in ov, value_cap=st.max_hp)
        self.xp.show_values(u.xp, st.max_xp, "max_experience" in ov, value_cap=st.max_xp)
        self.mp.show_values(u.moves, st.max_moves, "max_moves" in ov, value_cap=st.max_moves)

        loc = u.location
        self.where.setText(f"On the map at {loc}" if loc else "Recall list")
        self.move_btn.setText("Send to recall" if loc else "Place on map")
        can_place = save.map() is not None and save.kind.value == "mid"
        self.move_btn.setVisible(can_place)

        flags = u.statuses()
        for key, cb in self.status_checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(flags.get(key)))
            cb.blockSignals(False)
        fixed = [label for k, label in _READONLY_STATUSES.items() if flags.get(k)]
        self.fixed_status.setText(("Also: " + ", ".join(fixed)) if fixed else "")
        self.fixed_status.setVisible(bool(fixed))

        self.trait_list.clear()
        musthave = set()
        if gd is not None:
            for t in u.trait_tags():
                if t.get("availability") == "musthave":
                    musthave.add(t.get("id"))
        for t in u.trait_tags():
            tid = t.get("id", "") or ""
            name = trait_display_name(t, u.gender)
            desc = ui_text((t.get("description") or "").strip())
            it = QListWidgetItem(name + ("  (built-in)" if tid in musthave else ""))
            it.setData(Qt.ItemDataRole.UserRole, tid)
            it.setToolTip(desc or tid)
            self.trait_list.addItem(it)
        self.trait_add.clear()
        if has_db:
            have = set(u.trait_ids())
            natural = {t.get("id") for t in gd.units.available_traits(st.type)}
            for t in u.available_traits():
                tid = t.get("id")
                if not tid or tid in have or t.get("availability") == "musthave":
                    continue
                label = trait_display_name(t, u.gender) + (
                    "" if tid in natural else "  (not normal for this unit)"
                )
                self.trait_add.addItem(label, tid)
        need = gd.units.num_traits(st.type) if has_db else 0
        self.traits_box.setTitle(
            f"Traits ({len(u.trait_tags())}/{need} usual)" if has_db else "Traits"
        )

        atk = (
            "<br>".join(
                f"<b>{a.description or a.name}</b> {a.damage}–{a.number} {a.range} {a.type}"
                + (f" <i>({', '.join(a.specials)})</i>" if a.specials else "")
                for a in st.attacks
            )
            or "<i>no attacks</i>"
        )
        abil = ", ".join(st.abilities)
        self.info.setText(atk + (f"<br><br><b>Abilities:</b> {abil}" if abil else ""))
        self.uid.setText(f"id {u.id} · underlying_id {u.underlying_id}")

        for w in (
            self.name,
            self.hp,
            self.xp,
            self.mp,
            self.status_box,
            self.move_btn,
            self.delete_btn,
        ):
            w.setEnabled(editable)
        self.change_type.setEnabled(editable and gd is not None)
        self.level_up.setEnabled(editable and has_db and u.can_level_up())
        self.trait_add.setEnabled(editable and self.trait_add.count() > 0)
        self.trait_add_btn.setEnabled(editable and self.trait_add.count() > 0)
        self._update_trait_buttons()

    def _update_trait_buttons(self) -> None:
        u = self.unit
        it = self.trait_list.currentItem()
        self.trait_remove_btn.setEnabled(bool(u and u.save.editable and it is not None))

    # ---- edits ---------------------------------------------------------------

    def _edit(self, fn, structural: bool = False) -> None:
        u = self.unit
        if u is None or not u.save.editable:
            return
        try:
            fn(u)
        except (ValueError, RuntimeError) as e:
            QMessageBox.warning(self, "Can't do that", str(e))
        self.refresh()
        (self.structureChanged if structural else self.unitChanged).emit(u)

    def _set_name(self) -> None:
        u = self.unit
        if u is not None and self.name.text() != u.name:
            self._edit(lambda u: setattr(u, "name", self.name.text()))

    def _set_status(self, key: str, on: bool) -> None:
        self._edit(lambda u: u.set_status(key, on))

    def _add_trait(self) -> None:
        u = self.unit
        tid = self.trait_add.currentData()
        if u is None or not tid or u.save.gamedata is None:
            return
        trait = next((t for t in u.available_traits() if t.get("id") == tid), None)
        if trait is not None:
            self._edit(lambda u: u.add_trait(trait))
            self.status.emit(f"Added trait {trait.get('name') or tid} to {u.display_name}")

    def _remove_trait(self) -> None:
        it = self.trait_list.currentItem()
        if it is not None:
            tid = it.data(Qt.ItemDataRole.UserRole)
            self._edit(lambda u: u.remove_trait(tid))

    def _change_type(self) -> None:
        u = self.unit
        gd = u.save.gamedata if u else None
        if u is None or gd is None:
            return
        dlg = ChangeTypeDialog(gd, self.images, u, self)
        if dlg.exec():
            ut = dlg.types.current()
            if ut is not None:
                self._edit(
                    lambda u: u.change_type(
                        ut.id, heal=dlg.heal.isChecked(), keep_xp=dlg.keep_xp.isChecked()
                    ),
                    structural=True,
                )
                self.status.emit(f"{u.display_name} is now a {u.type_name}")

    def _level_up(self) -> None:
        u = self.unit
        if u is None or u.type is None:
            return
        targets = u.type.advances_to
        if len(targets) > 1:
            menu = QMenu(self)
            for t in targets:
                ut = u.save.units_db.get(t) if u.save.units_db else None
                act = QAction(ut.name if ut else t, menu)
                act.triggered.connect(lambda _=False, t=t: self._do_level_up(t))
                menu.addAction(act)
            menu.exec(self.level_up.mapToGlobal(self.level_up.rect().bottomLeft()))
        else:
            self._do_level_up(None)

    def _do_level_up(self, target: str | None) -> None:
        msg: list[str] = []
        self._edit(lambda u: msg.append(u.level_up(target)), structural=True)
        if msg and self.unit:
            self.status.emit(f"{self.unit.display_name} {msg[0]}")

    def _toggle_location(self) -> None:
        u = self.unit
        if u is None:
            return
        if u.on_map:
            self._edit(lambda u: u.move_to_recall(), structural=True)
            return
        save = u.save
        anchor = u.side.leader.location if u.side.leader and u.side.leader.location else None
        if anchor is None:
            m = save.map()
            anchor = (m.width // 2, m.height // 2) if m else (1, 1)
        spot = save.free_hex_near(*anchor)
        if spot is None:
            QMessageBox.warning(self, "No room", "There is no free hex on the map.")
            return
        self._edit(lambda u: u.move_to(*spot), structural=True)
        self.status.emit(
            f"Placed {u.display_name} at {spot}. "
            "Right-click a hex on the Map tab to move it elsewhere."
        )

    def _delete(self) -> None:
        u = self.unit
        if u is None:
            return
        extra = (
            "\n\nThis is the side's leader: the scenario may be lost without it."
            if u.is_leader
            else ""
        )
        if (
            QMessageBox.question(
                self, "Delete unit", f"Delete {u.display_name} ({u.type_name})?{extra}"
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        u.side.remove_unit(u)
        self.set_unit(None)
        self.structureChanged.emit(None)
