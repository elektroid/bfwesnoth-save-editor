# SPDX-License-Identifier: GPL-2.0-or-later
"""The hex map: terrain colors, villages and units; zoom, pan, select and move units."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QNativeGestureEvent,
    QPainter,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..gamedata.terrain import split_code
from ..model import Save, Unit
from ..model.hexgrid import is_lowered
from .images import ImageCache

# Wesnoth tile geometry: 72px hexes, columns 54px apart, lowered columns +36px.
TILE, STEP_X, HALF = 72.0, 54.0, 36.0
_HEX = [(18, 0), (54, 0), (72, 36), (54, 72), (18, 72), (0, 36)]

MIN_SCALE, MAX_SCALE = 0.1, 3.0
ZOOM_STEP = 1.25  # one wheel notch / button press
SPRITE_SCALE = 0.4  # below this, units are drawn as dots
# sprites are cached at these sizes and scaled while painting, so smooth zooming
# doesn't fill the cache with one pixmap per pixel size
_SPRITE_SIZES = (24, 36, 54, 72, 108, 144, 216)


def clamp_scale(scale: float) -> float:
    return min(MAX_SCALE, max(MIN_SCALE, scale))


class HexMapView(QWidget):
    """Paints the map and handles the mouse.

    Left button: click a unit to select it; drag a unit (editable saves) to move it,
    or drag anywhere else to pan. Middle button: drag to pan. Right button: menu.
    """

    unitClicked = Signal(object)  # noqa: N815 - Unit
    moveRequested = Signal(object, int, int)  # noqa: N815 - Unit, x, y

    def __init__(self, images: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.images = images
        self.save: Save | None = None
        self.selected: Unit | None = None
        self.recall_side_index: int = 0
        self.scale = 0.5
        self.pan_area: QScrollArea | None = None  # set by MapPane; dragging scrolls it
        # mouse drag state; positions are global, so they survive scrolling
        self._mode: str | None = None  # "press" (not yet a drag), "pan" or "unit"
        self._button = Qt.MouseButton.NoButton
        self._press = QPointF()
        self._press_scroll = (0, 0)
        self._mouse = QPointF()  # latest global mouse position during a drag
        self.dragged: Unit | None = None  # unit being dragged (or about to be)
        self.drop_hex: tuple[int, int] | None = None
        self.drop_problem: str | None = None
        self._drop_at = QPointF()  # where the drop hex was last computed (local)
        self._autoscroll = QTimer(self)
        self._autoscroll.setInterval(30)
        self._autoscroll.timeout.connect(self._autoscroll_tick)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    # ---- data ----------------------------------------------------------------

    def set_save(self, save: Save | None) -> None:
        self.save = save
        self.selected = None
        self._map = save.map() if save is not None else None
        self._resize_to_map()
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

    def natural_size(self) -> QSizeF | None:
        """The map's size in pixels at 100 % (None without a map)."""
        m = self._map if self.save else None
        if m is None:
            return None
        return QSizeF((m.width - 1) * STEP_X + TILE, m.height * TILE + HALF)

    def sizeHint(self) -> QSize:  # noqa: N802
        nat = self.natural_size()
        if nat is None:
            return QSize(400, 300)
        w, h = nat.width() * self.scale, nat.height() * self.scale
        return QSize(math.ceil(w) + 2, math.ceil(h) + 2)

    def _resize_to_map(self) -> None:
        size = self.sizeHint()
        self.setMinimumSize(size)
        self.setMaximumSize(size)
        self.resize(size)

    def set_scale(self, scale: float) -> None:
        self.scale = clamp_scale(scale)
        self._resize_to_map()
        self.update()

    # ---- painting ------------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        try:
            self._paint(p, QRectF(event.rect()))
        finally:
            p.end()  # an active painter left behind by an exception crashes Qt

    def _paint(self, p: QPainter, clip: QRectF) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m, save = self._map, self.save
        if save is None or m is None:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No map in this save")
            return
        gd = save.gamedata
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
                if not poly.boundingRect().intersects(clip):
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

        sprites = self.scale >= SPRITE_SCALE
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = TILE * self.scale
        dragging = self._mode == "unit" and self.dragged is not None
        for side in save.sides:
            rgb = self._side_rgb(side)
            for u in side.units:
                loc = u.location
                if loc is None or not m.in_bounds(*loc):
                    continue
                poly = self._poly(*loc)
                box = poly.boundingRect()
                if not box.intersects(clip):
                    continue
                if u is self.selected:
                    p.setPen(QPen(QColor("white"), max(2.0, r / 14)))
                    p.setBrush(QColor(255, 255, 255, 60))
                    p.drawPolygon(self._shrunk(poly, 0.95))
                p.setOpacity(0.35 if dragging and u is self.dragged else 1.0)
                self._draw_unit(p, u, box, rgb, sprites)
        p.setOpacity(1.0)

        if dragging:
            u = self.dragged
            if self.drop_hex is not None and self.drop_hex != u.location:
                ok = self.drop_problem is None
                color = QColor(60, 220, 60) if ok else QColor(235, 50, 40)
                fill = QColor(color)
                fill.setAlpha(80)
                p.setPen(QPen(color, max(2.0, r / 14)))
                p.setBrush(fill)
                p.drawPolygon(self._shrunk(self._poly(*self.drop_hex), 0.95))
            c = self.mapFromGlobal(self._mouse)
            p.setOpacity(0.85)
            self._draw_unit(
                p, u, QRectF(c.x() - r / 2, c.y() - r / 2, r, r), self._side_rgb(u.side), sprites
            )
            p.setOpacity(1.0)

    def _side_rgb(self, side) -> tuple[int, int, int]:
        gd = self.save.gamedata if self.save else None
        # a color id the game doesn't know (e.g. from an add-on) gets a plain red
        return (gd.colors.rep(side.color) if gd else None) or (200, 40, 40)

    def _draw_unit(self, p: QPainter, u: Unit, box: QRectF, rgb, sprites: bool) -> None:
        """Sprite (or a dot when zoomed far out), team dot and HP bar inside ``box``."""
        gd = self.save.gamedata if self.save else None
        c, r = box.center(), box.width()
        drew = False
        if sprites and gd is not None:
            px = next((n for n in _SPRITE_SIZES if n >= r), _SPRITE_SIZES[-1])
            pm = self.images.pixmap(gd, u.image, px, u.side.color)
            if not pm.isNull():
                p.drawPixmap(box, pm, QRectF(pm.rect()))
                drew = True
        if not drew:
            p.setPen(QPen(QColor(0, 0, 0), max(1.0, r / 30)))
            p.setBrush(QColor(*rgb))
            p.drawEllipse(c, r * 0.28, r * 0.28)
        # team dot (and crown ring for leaders)
        ring = QColor(255, 215, 0) if u.is_leader else QColor(0, 0, 0)
        p.setPen(QPen(ring, max(1.0, r / 24)))
        p.setBrush(QColor(*rgb))
        p.drawEllipse(QPointF(box.x() + r * 0.2, box.y() + r * 0.2), r * 0.09, r * 0.09)
        # HP bar
        frac = max(0.0, min(1.0, u.hp / max(1, u.stats.max_hp)))
        bar = QRectF(box.right() - r * 0.22, box.y() + r * 0.2, r * 0.06, r * 0.6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 160))
        p.drawRect(bar)
        if frac > 0.66:
            p.setBrush(QColor(40, 200, 40))
        elif frac > 0.33:
            p.setBrush(QColor(230, 200, 30))
        else:
            p.setBrush(QColor(220, 40, 30))
        h = bar.height() * frac
        p.drawRect(QRectF(bar.x(), bar.bottom() - h, bar.width(), h))

    @staticmethod
    def _shrunk(poly: QPolygonF, f: float) -> QPolygonF:
        c = poly.boundingRect().center()
        return QPolygonF(
            [QPointF(c.x() + (pt.x() - c.x()) * f, c.y() + (pt.y() - c.y()) * f) for pt in poly]
        )

    # ---- interaction ---------------------------------------------------------

    def _movable(self, u: Unit | None) -> bool:
        return u is not None and u.on_map and self.save is not None and self.save.editable

    def mousePressEvent(self, e) -> None:  # noqa: N802
        button = e.button()
        if button == Qt.MouseButton.RightButton:
            self.cancel_drag()
            h = self._hex_at(e.position())
            if h is not None and self.save is not None:
                self._context_menu(e.globalPosition().toPoint(), h, self.save.unit_at(*h))
            return
        if self._mode is not None or button not in (
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
        ):
            return
        self._button = button
        self._press = self._mouse = e.globalPosition()
        area = self.pan_area
        if area is not None:
            self._press_scroll = (
                area.horizontalScrollBar().value(),
                area.verticalScrollBar().value(),
            )
        self.dragged = None
        if button == Qt.MouseButton.MiddleButton:
            self._mode = "pan"
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        # left button: what it does depends on whether the mouse moves before release
        self._mode = "press"
        h = self._hex_at(e.position())
        u = self.save.unit_at(*h) if h is not None and self.save is not None else None
        if u is not None:
            self.unitClicked.emit(u)
            if self._movable(u):
                self.dragged = u

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._mode is None:
            self._hover(e)
            return
        self._mouse = e.globalPosition()
        if self._mode == "press":
            if (self._mouse - self._press).manhattanLength() < QApplication.startDragDistance():
                return
            QToolTip.hideText()
            self._mode = "unit" if self.dragged is not None else "pan"
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._mode == "unit":
                self._autoscroll.start()
        if self._mode == "pan" and self.pan_area is not None:
            delta = self._mouse - self._press
            sx, sy = self._press_scroll
            self.pan_area.horizontalScrollBar().setValue(sx - round(delta.x()))
            self.pan_area.verticalScrollBar().setValue(sy - round(delta.y()))
        elif self._mode == "unit":
            self._update_drop()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if self._mode is None or e.button() != self._button:
            return
        mode, unit, target = self._mode, self.dragged, self.drop_hex
        self.cancel_drag()
        if mode == "unit":
            if unit is not None and target is not None and target != unit.location:
                # the editor reports why, if the unit can't go there
                self.moveRequested.emit(unit, *target)
        elif mode == "press" and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            h = self._hex_at(e.position())
            sel, save = self.selected, self.save
            if h is not None and save is not None and sel is not None and not save.unit_at(*h):
                self.moveRequested.emit(sel, *h)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self._mode is not None:
            self.cancel_drag()
            e.accept()
            return
        super().keyPressEvent(e)

    def cancel_drag(self) -> None:
        dragging = self._mode == "unit"
        self._mode, self.dragged = None, None
        self.drop_hex = self.drop_problem = None
        self._button = Qt.MouseButton.NoButton
        self._autoscroll.stop()
        self.unsetCursor()
        if dragging:
            QToolTip.hideText()
            self.update()

    def _update_drop(self) -> None:
        """Recompute the hex under the dragged unit (after a mouse move or a scroll)."""
        u, save = self.dragged, self.save
        if u is None or save is None:
            return
        pos = self._drop_at = self.mapFromGlobal(self._mouse)
        h = self._hex_at(pos)
        problem = None
        if h is not None and h != u.location:
            problem = save.placement_problem(*h, ignore=u)
        self.drop_hex, self.drop_problem = h, problem
        if problem:
            QToolTip.showText(self._mouse.toPoint(), problem, self)
        else:
            QToolTip.hideText()
        self.update()

    def _autoscroll_tick(self) -> None:
        """While a unit is dragged near the pane's edge, scroll towards it.

        Also notices when the map moved under a still mouse (wheel scrolling mid-drag).
        """
        area = self.pan_area
        if self._mode != "unit" or area is None:
            self._autoscroll.stop()
            return
        vp = area.viewport()
        pos = vp.mapFromGlobal(self._mouse)
        margin = 40.0

        def speed(v: float, size: int) -> int:
            if v < margin:
                return -min(40, int((margin - v) / 2) + 2)
            if v > size - margin:
                return min(40, int((v - size + margin) / 2) + 2)
            return 0

        dx, dy = speed(pos.x(), vp.width()), speed(pos.y(), vp.height())
        h, v = area.horizontalScrollBar(), area.verticalScrollBar()
        h.setValue(h.value() + dx)
        v.setValue(v.value() + dy)
        if self.mapFromGlobal(self._mouse) != self._drop_at:
            self._update_drop()

    def _hover(self, e) -> None:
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
            if self._movable(u):
                text += "\nDrag to move"
        QToolTip.showText(e.globalPosition().toPoint(), text, self)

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


class MapPane(QWidget):
    """The map in a scroll area, with a zoom bar.

    The wheel and a touchpad pinch zoom around the cursor; Shift+wheel scrolls
    sideways. In *fit* mode, the default, the whole map stays fitted to the pane as it
    resizes; any other zoom leaves fit mode.
    """

    zoomChanged = Signal(float)  # noqa: N815 - scale

    def __init__(self, images: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view = HexMapView(images)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.view)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.pan_area = self.scroll
        self.fit_mode = True

        def button(icon: str, text: str, tip: str, slot) -> QToolButton:
            b = QToolButton()
            ic = QIcon.fromTheme(icon)
            if ic.isNull():
                b.setText(text)
            else:
                b.setIcon(ic)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(slot)
            return b

        self.zoom_out_btn = button("zoom-out", "−", "Zoom out (−, Ctrl+−)", self.zoom_out)
        self.zoom_in_btn = button("zoom-in", "+", "Zoom in (+, Ctrl++)", self.zoom_in)
        self.fit_btn = button("zoom-fit-best", "Fit", "Show the whole map (0, Ctrl+0)", self.fit)
        self.fit_btn.setCheckable(True)
        self.actual_btn = button(
            "zoom-original", "1:1", "Actual size, as in the game (1, Ctrl+1)", self.actual_size
        )
        self.level = QLabel()
        self.level.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.level.setMinimumWidth(self.level.fontMetrics().horizontalAdvance("8888 %"))
        self.level.setToolTip("Zoom level (100 % is the game's own size)")
        hint = QLabel(
            "Wheel or pinch zooms · drag a unit to move it, drag the map to pan · "
            "right-click a hex for more"
        )
        hint.setStyleSheet("color: palette(placeholder-text);")
        hint.setWordWrap(True)

        bar = QHBoxLayout()
        bar.setSpacing(2)
        bar.addWidget(hint, 1)
        for w in (self.zoom_out_btn, self.level, self.zoom_in_btn, self.fit_btn, self.actual_btn):
            bar.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(bar)
        lay.addWidget(self.scroll, 1)

        shortcuts = [
            ((QKeySequence.StandardKey.ZoomIn, "Ctrl+=", "+", "="), self.zoom_in),
            ((QKeySequence.StandardKey.ZoomOut, "-"), self.zoom_out),
            (("Ctrl+0", "0"), self.fit),
            (("Ctrl+1", "1"), self.actual_size),
        ]
        for keys, slot in shortcuts:
            act = QAction(self)
            act.setShortcuts([QKeySequence(k) for k in keys])
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            act.triggered.connect(slot)
            self.addAction(act)

        self.scroll.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        self._show_level()

    # ---- data ----------------------------------------------------------------

    def set_save(self, save: Save | None) -> None:
        new = save is not self.view.save
        self.view.set_save(save)
        if new:  # a different save opens fitted; a re-render keeps the zoom
            self.fit_mode = True
        if self.fit_mode:
            self._apply_fit()
        self._show_level()

    # ---- zooming -------------------------------------------------------------

    @property
    def scale(self) -> float:
        return self.view.scale

    def zoom_in(self) -> None:
        self.zoom_to(self.scale * ZOOM_STEP)

    def zoom_out(self) -> None:
        self.zoom_to(self.scale / ZOOM_STEP)

    def actual_size(self) -> None:
        self.zoom_to(1.0)

    def fit(self) -> None:
        self.fit_mode = True
        self._apply_fit()
        self._show_level()

    def fit_scale(self) -> float:
        """The scale that shows the whole map in the pane (at most 100 %)."""
        nat = self.view.natural_size()
        if nat is None:
            return self.scale
        avail = self.scroll.maximumViewportSize()
        s = min((avail.width() - 4) / nat.width(), (avail.height() - 4) / nat.height())
        return clamp_scale(min(1.0, s))

    def _apply_fit(self) -> None:
        self.view.set_scale(self.fit_scale())

    def zoom_to(self, scale: float, anchor: QPointF | None = None) -> None:
        """Zoom, keeping the map point under ``anchor`` (viewport coordinates) in place."""
        self.fit_mode = False
        old, new = self.scale, clamp_scale(scale)
        if not math.isclose(old, new):
            vp = self.scroll.viewport()
            if anchor is None:
                anchor = QPointF(vp.width() / 2, vp.height() / 2)
            on_view = QPointF(self.view.mapFrom(vp, anchor.toPoint()))
            self.view.set_scale(new)
            f = new / old
            self.scroll.horizontalScrollBar().setValue(round(on_view.x() * f - anchor.x()))
            self.scroll.verticalScrollBar().setValue(round(on_view.y() * f - anchor.y()))
        self._show_level()

    def _show_level(self) -> None:
        self.level.setText(f"{round(self.scale * 100)} %")
        self.fit_btn.setChecked(self.fit_mode)
        self.zoom_in_btn.setEnabled(self.scale < MAX_SCALE - 1e-6)
        self.zoom_out_btn.setEnabled(self.scale > MIN_SCALE + 1e-6)
        self.zoomChanged.emit(self.scale)

    def ensure_visible(self, unit: Unit | None) -> None:
        c = self.view.unit_center(unit) if unit is not None else None
        if c is not None:
            margin = max(40, int(TILE * self.scale * 1.5))
            self.scroll.ensureVisible(int(c.x()), int(c.y()), margin, margin)

    # ---- input ---------------------------------------------------------------

    def eventFilter(self, obj: QObject, ev: QEvent) -> bool:  # noqa: N802
        # Handled input events must also be accepted: Qt propagates wheel and gesture
        # events to the parent widget (here, the viewport) unless they are.
        t = ev.type()
        if t == QEvent.Type.Resize and obj is self.scroll:
            if self.fit_mode:
                self._apply_fit()
                self._show_level()
            return False
        if t == QEvent.Type.Wheel and (obj is self.view or obj is self.scroll.viewport()):
            # the map itself, and the margin around it when it's smaller than the pane
            handled = self._wheel(ev)
        elif t == QEvent.Type.NativeGesture and obj is not self.scroll:
            handled = self._gesture(ev)
        else:
            return False
        if handled:
            ev.accept()
        return handled

    def _gesture(self, ev: QNativeGestureEvent) -> bool:
        kind = ev.gestureType()
        if kind == Qt.NativeGestureType.ZoomNativeGesture:  # touchpad pinch
            anchor = self.scroll.viewport().mapFromGlobal(ev.globalPosition())
            self.zoom_to(self.scale * (1.0 + ev.value()), anchor)
            return True
        if kind == Qt.NativeGestureType.SmartZoomNativeGesture:  # two-finger double tap
            self.fit()
            return True
        return False

    def _wheel(self, e: QWheelEvent) -> bool:
        # Every vertical wheel event zooms, whatever the device: telling mice from
        # touchpads by pixelDelta()/phase() is unreliable (some X11 mouse drivers
        # report pixel deltas too).
        dy = e.angleDelta().y()
        if not dy:
            return False  # sideways (tilt wheel, touchpad): the scroll area scrolls
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:  # Shift+wheel: sideways
            bar = self.scroll.horizontalScrollBar()
            bar.setValue(bar.value() - dy)
            return True
        anchor = self.scroll.viewport().mapFromGlobal(e.globalPosition())
        self.zoom_to(self.scale * ZOOM_STEP ** (dy / 120), anchor)
        return True
