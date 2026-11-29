# SPDX-License-Identifier: GPL-2.0-or-later
"""The hex map: terrain colors, villages and units; zoom, pan, click to select or move."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, QSizeF, Qt, Signal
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
        self._press: QPointF | None = None  # global position of a left/middle press
        self._press_scroll = (0, 0)
        self._panning = False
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
        for side in save.sides:
            # a color id the game doesn't know (e.g. from an add-on) gets a plain red
            rgb = (gd.colors.rep(side.color) if gd else None) or (200, 40, 40)
            for u in side.units:
                loc = u.location
                if loc is None or not m.in_bounds(*loc):
                    continue
                poly = self._poly(*loc)
                box = poly.boundingRect()
                if not box.intersects(clip):
                    continue
                c, r = box.center(), TILE * self.scale
                if u is self.selected:
                    p.setPen(QPen(QColor("white"), max(2.0, r / 14)))
                    p.setBrush(QColor(255, 255, 255, 60))
                    p.drawPolygon(self._shrunk(poly, 0.95))
                drew = False
                if sprites and gd is not None:
                    px = next((n for n in _SPRITE_SIZES if n >= r), _SPRITE_SIZES[-1])
                    pm = self.images.pixmap(gd, u.image, px, u.side.color)
                    if not pm.isNull():
                        p.drawPixmap(QRectF(box.x(), box.y(), r, r), pm, QRectF(pm.rect()))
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

    @staticmethod
    def _shrunk(poly: QPolygonF, f: float) -> QPolygonF:
        c = poly.boundingRect().center()
        return QPolygonF(
            [QPointF(c.x() + (pt.x() - c.x()) * f, c.y() + (pt.y() - c.y()) * f) for pt in poly]
        )

    # ---- interaction ---------------------------------------------------------

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._press is not None:
            delta = e.globalPosition() - self._press
            if not self._panning and delta.manhattanLength() >= QApplication.startDragDistance():
                self._panning = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                QToolTip.hideText()
            if self._panning and self.pan_area is not None:
                sx, sy = self._press_scroll
                self.pan_area.horizontalScrollBar().setValue(sx - round(delta.x()))
                self.pan_area.verticalScrollBar().setValue(sy - round(delta.y()))
            return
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
        if e.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            # a left click acts on release, unless the mouse moved: then it's a drag (pan)
            self._press = e.globalPosition()
            area = self.pan_area
            if area is not None:
                self._press_scroll = (
                    area.horizontalScrollBar().value(),
                    area.verticalScrollBar().value(),
                )
            self._panning = e.button() == Qt.MouseButton.MiddleButton
            if self._panning:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        h = self._hex_at(e.position())
        if h is not None and self.save is not None and e.button() == Qt.MouseButton.RightButton:
            self._context_menu(e.globalPosition().toPoint(), h, self.save.unit_at(*h))

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if self._press is None:
            return
        panned = self._panning
        self._press, self._panning = None, False
        self.unsetCursor()
        if panned or e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._hex_at(e.position())
        if h is None or self.save is None:
            return
        u = self.save.unit_at(*h)
        if u is not None:
            self.unitClicked.emit(u)
        elif self.selected is not None and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.moveRequested.emit(self.selected, *h)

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


def _is_mouse_wheel(e: QWheelEvent) -> bool:
    """A notched mouse wheel, as opposed to touchpad scrolling (which pans)."""
    return e.phase() == Qt.ScrollPhase.NoScrollPhase and e.pixelDelta().isNull()


class MapPane(QWidget):
    """The map in a scroll area, with a zoom bar.

    The mouse wheel zooms around the cursor (Ctrl+wheel too, for touchpads), a pinch
    zooms, dragging pans and touchpad scrolling pans. In *fit* mode, the default, the
    whole map stays fitted to the pane as it resizes; any other zoom leaves fit mode.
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
            "Wheel or pinch zooms, drag pans · click a unit to select it · "
            "right-click a hex to move or place units"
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
        mods = e.modifiers()
        dy = e.angleDelta().y()
        if not dy:
            return False  # horizontal scrolling, handled by the scroll area
        if mods & Qt.KeyboardModifier.ShiftModifier:  # Shift+wheel scrolls sideways
            bar = self.scroll.horizontalScrollBar()
            bar.setValue(bar.value() - dy)
            return True
        if not (mods & Qt.KeyboardModifier.ControlModifier or _is_mouse_wheel(e)):
            return False  # touchpad scrolling pans
        anchor = self.scroll.viewport().mapFromGlobal(e.globalPosition())
        self.zoom_to(self.scale * ZOOM_STEP ** (dy / 120), anchor)
        return True
