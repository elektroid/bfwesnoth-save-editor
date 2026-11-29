# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen UI tests: edits made through the widgets reach the save."""

from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt, QThreadPool  # noqa: E402
from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from bwes_editor.model import Save  # noqa: E402
from bwes_editor.saves import write_save  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def pump(app, cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(10)
        app.processEvents()
        if cond():
            return
    raise TimeoutError


def _by_id(save):
    return {u.id: u for u in save.sides[0].units}


def test_editor_widgets_edit_the_save(qapp, save):
    from bwes_editor.ui.editor import SaveEditor
    from bwes_editor.ui.images import ImageCache

    ed = SaveEditor(ImageCache())
    ed.set_save(save)
    assert ed.units_model.rowCount() == 2
    assert (ed.turn.value(), ed.limit.value()) == (3, 12)
    assert not save.dirty  # just showing a save changes nothing

    ed.gold.setValue(250)
    ed.no_limit.setChecked(True)
    assert save.sides[0].gold == 250 and save.turn_limit is None and save.dirty

    hero = _by_id(save)["Hero"]
    ed.select_unit(hero)
    panel = ed.panel
    assert panel.unit is hero
    panel.hp.value.setValue(5)
    panel.hp._value_done()
    panel.status_checks["slowed"].setChecked(True)
    assert hero.hp == 5 and hero.statuses() == {"slowed": True}

    # leaving a spin box without changing it must not touch the save
    before = hero.tag.deepcopy()
    panel.xp._value_done()
    panel.xp._max_done()
    assert [(a.name, a.value) for a in hero.tag.attrs()] == [
        (a.name, a.value) for a in before.attrs()
    ]


def test_map_hit_testing_round_trips(qapp, save):
    from bwes_editor.ui.images import ImageCache
    from bwes_editor.ui.mapview import HexMapView

    view = HexMapView(ImageCache())
    view.set_save(save)
    m = save.map()
    for scale in (0.3, 0.5, 1.0):
        view.scale = scale
        for y in range(1, m.height + 1):
            for x in range(1, m.width + 1):
                center = view._poly(x, y).boundingRect().center()
                assert view._hex_at(center) == (x, y)


def _pane(qapp, save, size=(260, 240)):
    from bwes_editor.ui.images import ImageCache
    from bwes_editor.ui.mapview import MapPane

    pane = MapPane(ImageCache())
    pane.resize(*size)
    pane.show()
    pane.set_save(save)
    qapp.processEvents()
    return pane


def _wheel(qapp, pane, pos: QPoint, dy: int, mods=Qt.KeyboardModifier.NoModifier, touchpad=False):
    vp = pane.scroll.viewport()
    ev = QWheelEvent(
        QPointF(pos),
        QPointF(vp.mapToGlobal(pos)),
        QPoint(0, dy // 4) if touchpad else QPoint(),
        QPoint(0, dy),
        Qt.MouseButton.NoButton,
        mods,
        Qt.ScrollPhase.ScrollUpdate if touchpad else Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(vp, ev)
    qapp.processEvents()


def test_map_opens_fitted_and_refits(qapp, save, tmp_path):
    pane = _pane(qapp, save)
    view, vp = pane.view, pane.scroll.viewport()
    assert pane.fit_mode and pane.fit_btn.isChecked()
    assert view.width() <= vp.width() and view.height() <= vp.height()
    small = pane.scale
    pane.resize(520, 480)
    qapp.processEvents()
    assert pane.scale > small  # follows the pane while fitted
    pane.zoom_in()
    assert not pane.fit_mode and pane.level.text() == f"{round(pane.scale * 100)} %"
    zoomed = pane.scale
    pane.resize(300, 300)
    qapp.processEvents()
    assert pane.scale == zoomed  # a chosen zoom stays
    pane.set_save(save)  # re-render of the same save (e.g. game data arrived)
    assert pane.scale == zoomed
    other = tmp_path / "other.gz"
    write_save(save, other, backup_dir=tmp_path / "unused")
    pane.set_save(Save.load(other))  # another save opens fitted
    assert pane.fit_mode
    pane.actual_size()
    assert pane.scale == 1.0
    pane.close()


def test_wheel_zooms_around_the_cursor(qapp, save):
    from bwes_editor.ui.mapview import MAX_SCALE

    pane = _pane(qapp, save)
    pane.zoom_to(1.5)
    view, vp = pane.view, pane.scroll.viewport()
    anchor = QPoint(vp.width() // 2 + 30, vp.height() // 2 - 20)

    def under_cursor():
        p = QPointF(view.mapFrom(vp, anchor))
        return p.x() / view.scale, p.y() / view.scale

    before = under_cursor()
    _wheel(qapp, pane, anchor, 120)
    assert pane.scale == pytest.approx(1.5 * 1.25)
    after = under_cursor()
    assert abs(after[0] - before[0]) <= 1 and abs(after[1] - before[1]) <= 1

    scale = pane.scale
    _wheel(qapp, pane, anchor, 40, touchpad=True)  # two-finger scrolling pans
    assert pane.scale == scale
    _wheel(qapp, pane, anchor, -120, Qt.KeyboardModifier.ControlModifier, touchpad=True)
    assert pane.scale == pytest.approx(1.5)
    # a real wheel event arrives at the map first; it must zoom once, not also scroll
    pos = view.mapFrom(vp, anchor)
    hbar_before = pane.scroll.horizontalScrollBar().value()
    ev = QWheelEvent(
        QPointF(pos),
        QPointF(view.mapToGlobal(pos)),
        QPoint(),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(view, ev)
    assert pane.scale == pytest.approx(1.5 * 1.25)
    assert pane.scroll.horizontalScrollBar().value() > hbar_before  # anchored, not reset

    # a touchpad pinch zooms by its own factor, once
    pane.zoom_to(1.0)
    gpos = QPointF(view.mapToGlobal(QPoint(20, 20)))
    pinch = QNativeGestureEvent(
        Qt.NativeGestureType.ZoomNativeGesture,
        QPointingDevice.primaryPointingDevice(),
        2,
        QPointF(20, 20),
        QPointF(20, 20),
        gpos,
        0.2,
        QPointF(),
        0,
    )
    QtWidgets.QApplication.sendEvent(view, pinch)
    assert pane.scale == pytest.approx(1.2)

    for _ in range(20):
        _wheel(qapp, pane, anchor, 120)
    assert pane.scale == MAX_SCALE and not pane.zoom_in_btn.isEnabled()
    pane.close()


def test_zoom_keys(qapp, save):
    pane = _pane(qapp, save)
    pane.activateWindow()
    pane.view.setFocus()
    qapp.processEvents()
    fitted = pane.scale
    QTest.keyClick(pane.view, Qt.Key.Key_Plus)
    assert pane.scale == pytest.approx(fitted * 1.25)
    QTest.keyClick(pane.view, Qt.Key.Key_Minus)
    assert pane.scale == pytest.approx(fitted)
    QTest.keyClick(pane.view, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    assert pane.scale == pytest.approx(fitted * 1.25)
    QTest.keyClick(pane.view, Qt.Key.Key_1)
    assert pane.scale == 1.0
    QTest.keyClick(pane.view, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
    assert pane.fit_mode and pane.scale == pytest.approx(fitted)
    pane.close()


def test_drag_pans_and_click_selects(qapp, save):
    pane = _pane(qapp, save)
    pane.zoom_to(2.0)
    view = pane.view
    clicked = []
    view.unitClicked.connect(clicked.append)
    hbar, vbar = pane.scroll.horizontalScrollBar(), pane.scroll.verticalScrollBar()
    hbar.setValue(0)
    vbar.setValue(0)

    hero = _by_id(save)["Hero"]
    start = view.mapToGlobal(view.unit_center(hero).toPoint())
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(start))
    for i in range(1, 5):
        QTest.mouseMove(view, view.mapFromGlobal(start - QPoint(10 * i, 8 * i)))
    end = start - QPoint(40, 32)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(end))
    assert (hbar.value(), vbar.value()) == (40, 32)
    assert clicked == []  # a drag that starts on a unit doesn't select it

    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=view.unit_center(hero).toPoint())
    assert clicked == [hero]
    pane.close()


def test_main_window_open_edit_save(qapp, save, tmp_path, monkeypatch):
    from bwes_editor.ui import mainwindow

    for var in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(var, str(tmp_path / var.lower()))
    monkeypatch.setattr(mainwindow, "best_install", lambda version: (None, False))
    saves = tmp_path / "saves"
    saves.mkdir()
    path = saves / "TC-Field.gz"
    write_save(save, path, backup_dir=tmp_path / "unused")

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("saves/extra_dirs", [str(saves)])
    win = mainwindow.MainWindow(settings)
    pump(qapp, lambda: "saves in" in win.browser.status.text())
    win.open_path(path)
    pump(qapp, lambda: win.save is not None)
    assert not win.save_act.isEnabled()

    win.editor.gold.setValue(999)
    assert win.save_act.isEnabled() and win.windowTitle().startswith("*")
    assert win.save_current()
    assert Save.load(path).sides[0].gold == 999
    backups = list((tmp_path / "xdg_data_home" / "bwes-editor" / "backups").rglob("TC-Field.gz"))
    assert len(backups) == 1 and Save.load(backups[0]).sides[0].gold == 100
    assert not win.windowTitle().startswith("*")
    win.close()
