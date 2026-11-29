# SPDX-License-Identifier: GPL-2.0-or-later
"""A simple hex mini-map: terrain colors, villages, units; click to select or move."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QMenu, QToolTip, QWidget

from ..gamedata.terrain import split_code
from ..model import Save, Unit
from ..model.hexgrid import is_lowered
from .images import ImageCache

# Wesnoth tile geometry: 72px hexes, columns 54px apart, lowered columns +36px.
TILE, STEP_X, HALF = 72.0, 54.0, 36.0
_HEX = [(18, 0), (54, 0), (72, 36), (54, 72), (18, 72), (0, 36)]


class HexMapView(QWidget):
    unitClicked = Signal(object)  # noqa: N815 - Unit
    moveRequested = Signal(object, int, int)  # noqa: N815 - Unit, x, y

    def __init__(self, images: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.images = images
        self.save: Save | None = None
        self.selected: Unit | None = None
        self.recall_side_index: int = 0
        self.scale = 0.5
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    # ---- data ----------------------------------------------------------------

    def set_save(self, save: Save | None) -> None:
        self.save = save
        self.selected = None
        self._map = save.map() if save is not None else None
        self._fit()
        self.update()

    def set_selected(self, unit: Unit | None) -> None:
        self.selected = unit
        self.update()

    def refresh(self) -> None:
        self._map = self.save.map() if self.save is not None else None
        self.update()

    # ---- geometry ------------------------------------------------------------

    def _origin(self, x: int, y: int) -> QPointF:
        # save coordinates (1-based); column 1 at the left edge
        ox = (x - 1) * STEP_X
        oy = (y - 1) * TILE + (HALF if is_lowered(x) else 0.0)
        return QPointF(ox * self.scale, oy * self.scale)

    def _poly(self, x: int, y: int) -> QPolygonF:
        o = self._origin(x, y)
        return QPolygonF(
            [QPointF(o.x() + px * self.scale, o.y() + py * self.scale) for px, py in _HEX]
        )

    def _hex_at(self, pos: QPointF) -> tuple[int, int] | None:
        m = self._map
        if m is None:
            return None
        guess_x = int(pos.x() / (STEP_X * self.scale)) + 1
        for x in (guess_x - 1, guess_x, guess_x + 1):
            if not 1 <= x <= m.width:
                continue
            off = HALF if is_lowered(x) else 0.0
            y = int((pos.y() / self.scale - off) // TILE) + 1
            for yy in (y - 1, y, y + 1):
                if 1 <= yy <= m.height and self._poly(x, yy).containsPoint(
                    pos, Qt.FillRule.OddEvenFill
                ):
                    return x, yy
        return None

    def unit_center(self, unit: Unit) -> QPointF | None:
        loc = unit.location
        if loc is None or self._map is None or not self._map.in_bounds(*loc):
            return None
        return self._poly(*loc).boundingRect().center()

    def sizeHint(self) -> QSize:  # noqa: N802
        m = self._map if self.save else None
        if m is None:
            return QSize(400, 300)
        w = ((m.width - 1) * STEP_X + TILE) * self.scale
        h = (m.height * TILE + HALF) * self.scale
        return QSize(int(w) + 2, int(h) + 2)

    def _fit(self) -> None:
        self.resize(self.sizeHint())
        self.setMinimumSize(self.sizeHint())

    def zoom(self, factor: float) -> None:
        self.scale = min(1.5, max(0.15, self.scale * factor))
        self._fit()
        self.update()

    # ---- painting ------------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m, save = self._map, self.save
        if save is None or m is None:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No map in this save")
            return
        gd = save.gamedata
        clip = event.rect()
        grid = QPen(QColor(0, 0, 0, 60), 1)
        villages = {}
        for side in save.sides:
            rgb = gd.colors.rep(side.color) if gd else None
            for v in side.tag.tags("village"):
                vx, vy = v.get_int("x"), v.get_int("y")
                if vx and vy:
                    villages[(vx, vy)] = QColor(*rgb) if rgb else QColor("white")
        for y in range(1, m.height + 1):
            for x in range(1, m.width + 1):
                poly = self._poly(x, y)
                if not poly.boundingRect().intersects(QRectF(clip)):
                    continue
                code = m.terrain(x, y) or ""
                rgb = gd.terrain.color(code, gd.colors) if gd else (90, 110, 70)
                p.setPen(grid)
                p.setBrush(QColor(*rgb))
                p.drawPolygon(poly)
                _, base, overlay = split_code(code)
                c = poly.boundingRect().center()
                r = TILE * self.scale
                if overlay.startswith("^V"):  # village
                    owner = villages.get((x, y))
                    p.setPen(QPen(QColor(40, 30, 20), max(1.0, r / 40)))
                    p.setBrush(owner or QColor(200, 190, 160))
                    p.drawRect(QRectF(c.x() - r * 0.14, c.y() - r * 0.14, r * 0.28, r * 0.28))
                elif base.startswith(("K", "C")):  # keep / castle
                    p.setPen(QPen(QColor(255, 255, 255, 110), max(1.0, r / 30)))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPolygon(self._shrunk(poly, 0.7))

        sprites = self.scale >= 0.45
        for side in save.sides:
            rgb = gd.colors.rep(side.color) if gd else (200, 40, 40)
            for u in side.units:
                loc = u.location
                if loc is None or not m.in_bounds(*loc):
                    continue
                poly = self._poly(*loc)
                box = poly.boundingRect()
                if not box.intersects(QRectF(clip)):
                    continue
                c, r = box.center(), TILE * self.scale
                if u is self.selected:
                    p.setPen(QPen(QColor("white"), max(2.0, r / 14)))
                    p.setBrush(QColor(255, 255, 255, 60))
                    p.drawPolygon(self._shrunk(poly, 0.95))
                drew = False
                if sprites and gd is not None:
                    pm = self.images.pixmap(gd, u.image, int(r), u.side.color)
                    if not pm.isNull():
                        p.drawPixmap(int(box.x()), int(box.y()), pm)
                        drew = True
                if not drew:
                    p.setPen(QPen(QColor(0, 0, 0), max(1.0, r / 30)))
                    p.setBrush(QColor(*rgb))
                    p.drawEllipse(c, r * 0.28, r * 0.28)
                # team dot (and crown ring for leaders)
                p.setPen(
                    QPen(QColor(255, 215, 0) if u.is_leader else QColor(0, 0, 0), max(1.0, r / 24))
                )
                p.setBrush(QColor(*rgb))
                p.drawEllipse(QPointF(box.x() + r * 0.2, box.y() + r * 0.2), r * 0.09, r * 0.09)
                # HP bar
                mx = max(1, u.stats.max_hp)
                frac = max(0.0, min(1.0, u.hp / mx))
                bar = QRectF(box.right() - r * 0.22, box.y() + r * 0.2, r * 0.06, r * 0.6)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 160))
                p.drawRect(bar)
                hpc = (
                    QColor(40, 200, 40)
                    if frac > 0.66
                    else QColor(230, 200, 30)
                    if frac > 0.33
                    else QColor(220, 40, 30)
                )
                p.setBrush(hpc)
                p.drawRect(
                    QRectF(
                        bar.x(),
                        bar.bottom() - bar.height() * frac,
                        bar.width(),
                        bar.height() * frac,
                    )
                )
        p.end()

    @staticmethod
    def _shrunk(poly: QPolygonF, f: float) -> QPolygonF:
        c = poly.boundingRect().center()
        return QPolygonF(
            [QPointF(c.x() + (pt.x() - c.x()) * f, c.y() + (pt.y() - c.y()) * f) for pt in poly]
        )

    # ---- interaction ---------------------------------------------------------

    def wheelEvent(self, e) -> None:  # noqa: N802
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)
            e.accept()
        else:
            e.ignore()  # let the scroll area scroll

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        h = self._hex_at(e.position())
        if h is None or self.save is None:
            QToolTip.hideText()
            return
        code = self._map.terrain(*h) or ""
        gd = self.save.gamedata
        terrain = gd.terrain.name(code) if gd else code
        u = self.save.unit_at(*h)
        text = f"({h[0]}, {h[1]})  {terrain}"
        if u is not None:
            text += (
                f"\n{u.display_name} — {u.type_name}, "
                f"HP {u.hp}/{u.stats.max_hp} (side {u.side.number})"
            )
        QToolTip.showText(e.globalPosition().toPoint(), text, self)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        h = self._hex_at(e.position())
        if h is None or self.save is None:
            return
        u = self.save.unit_at(*h)
        if e.button() == Qt.MouseButton.LeftButton:
            if u is not None:
                self.unitClicked.emit(u)
            elif self.selected is not None and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.moveRequested.emit(self.selected, *h)
        elif e.button() == Qt.MouseButton.RightButton:
            self._context_menu(e.globalPosition().toPoint(), h, u)

    def _context_menu(self, global_pos, h: tuple[int, int], occupant: Unit | None) -> None:
        save = self.save
        if save is None:
            return
        menu = QMenu(self)
        x, y = h
        if occupant is not None:
            act = QAction(f"Select {occupant.display_name}", menu)
            act.triggered.connect(lambda: self.unitClicked.emit(occupant))
            menu.addAction(act)
        elif save.editable:
            problem = save.placement_problem(x, y)
            sel = self.selected
            if sel is not None:
                act = QAction(f"Move {sel.display_name} here", menu)
                act.setEnabled(problem is None)
                act.triggered.connect(lambda: self.moveRequested.emit(sel, x, y))
                menu.addAction(act)
            recall = [u for s in save.sides for u in s.units if not u.on_map and s.is_human]
            if recall:
                sub = menu.addMenu("Place from recall list")
                sub.setEnabled(problem is None)
                for u in sorted(recall, key=lambda u: (-u.stats.level, u.display_name)):
                    a = QAction(f"{u.display_name} — {u.type_name} (L{u.stats.level})", sub)
                    a.triggered.connect(lambda _=False, u=u: self.moveRequested.emit(u, x, y))
                    sub.addAction(a)
            if problem:
                info = QAction(problem, menu)
                info.setEnabled(False)
                menu.addAction(info)
        if not menu.isEmpty():
            menu.exec(global_pos)
