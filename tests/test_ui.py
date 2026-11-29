# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen UI tests: edits made through the widgets reach the save."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, QPointF, QRectF, QSettings, Qt, QThreadPool  # noqa: E402
from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from bwes_editor.model import Save, SaveKind  # noqa: E402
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


def test_unit_panel_shows_the_side(qapp, three_sides):
    from bwes_editor.ui.images import ImageCache
    from bwes_editor.ui.unitpanel import UnitPanel

    panel = UnitPanel(ImageCache())
    shown = {}
    for side in three_sides.sides:
        panel.set_unit(side.units[0])
        shown[side.number] = (panel.side_badge.text(), panel.relation.text())
    assert shown == {
        1: ("Side 1 · Hero", "Your side"),
        2: ("Side 2 · Side2", "Enemy · AI"),
        3: ("Side 3 · Side3", "Ally · AI"),
    }
    assert "#00ff00" in panel.side_badge.styleSheet()  # side 3 is green
    assert "color: black" in panel.side_badge.styleSheet()  # readable on bright green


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
    hbar, vbar = pane.scroll.horizontalScrollBar(), pane.scroll.verticalScrollBar()
    anchor = QPoint(vp.width() // 2 + 30, vp.height() // 2 - 20)

    def under_cursor():
        p = QPointF(view.mapFrom(vp, anchor))
        return p.x() / view.scale, p.y() / view.scale

    before = under_cursor()
    _wheel(qapp, pane, anchor, 120)
    assert pane.scale == pytest.approx(1.5 * 1.25)
    after = under_cursor()
    assert abs(after[0] - before[0]) <= 1 and abs(after[1] - before[1]) <= 1
    _wheel(qapp, pane, anchor, -120)
    assert pane.scale == pytest.approx(1.5)

    # wheels that report pixel deltas or scroll phases (some mouse drivers do) zoom too
    _wheel(qapp, pane, anchor, 120, touchpad=True)
    assert pane.scale == pytest.approx(1.5 * 1.25)
    _wheel(qapp, pane, anchor, -120, Qt.KeyboardModifier.ControlModifier)
    assert pane.scale == pytest.approx(1.5)

    # Shift+wheel scrolls sideways instead
    hbar.setValue(0)
    _wheel(qapp, pane, anchor, -120, Qt.KeyboardModifier.ShiftModifier)
    assert pane.scale == pytest.approx(1.5) and hbar.value() > 0

    # a real wheel event arrives at the map first; it must zoom once, not also scroll
    pos = view.mapFrom(vp, anchor)
    hbar_before = hbar.value()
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
    vbar_before = vbar.value()
    QtWidgets.QApplication.sendEvent(view, ev)
    assert pane.scale == pytest.approx(1.5 * 1.25)
    assert hbar.value() > hbar_before and vbar.value() > vbar_before  # anchored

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


def _hex_global(view, x, y) -> QPoint:
    return view.mapToGlobal(view._poly(x, y).boundingRect().center().toPoint())


def _drag(view, start: QPoint, end: QPoint, steps=5, release=True):
    """Press at ``start`` and move to ``end`` (global positions), like a user would."""
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(start))
    for i in range(1, steps + 1):
        QTest.mouseMove(view, view.mapFromGlobal(start + (end - start) * (i / steps)))
    if release:
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(end))


def _release(view, at: QPoint) -> None:
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(at))


def test_drag_on_empty_ground_pans(qapp, save):
    pane = _pane(qapp, save)
    pane.zoom_to(2.0)
    view = pane.view
    moved = []
    view.moveRequested.connect(lambda *a: moved.append(a))
    hbar, vbar = pane.scroll.horizontalScrollBar(), pane.scroll.verticalScrollBar()
    hbar.setValue(0)
    vbar.setValue(0)
    start = _hex_global(view, 2, 1)  # an empty hex
    _drag(view, start, start - QPoint(40, 32))
    assert (hbar.value(), vbar.value()) == (40, 32)
    assert moved == []
    pane.close()


@pytest.fixture
def map_editor(qapp, save):
    from bwes_editor.ui.editor import SaveEditor
    from bwes_editor.ui.images import ImageCache

    ed = SaveEditor(ImageCache())
    ed.set_save(save)
    ed.resize(1100, 800)
    ed.show()
    ed.tabs.setCurrentIndex(ed.map_index)
    qapp.processEvents()
    messages = []
    ed.status.connect(messages.append)
    yield ed, ed.mapview, messages
    ed.close()


def test_drag_a_unit_to_move_it(qapp, save, map_editor):
    from PySide6.QtGui import QImage, QPainter

    ed, view, messages = map_editor
    hero = _by_id(save)["Hero"]
    start, target = _hex_global(view, 1, 1), _hex_global(view, 3, 1)

    _drag(view, start, target, release=False)
    assert ed.panel.unit is hero  # grabbing a unit selects it
    assert view.dragged is hero and view.drop_hex == (3, 1) and view.drop_problem is None
    img = QImage(view.size(), QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:  # the drag overlay paints without errors
        view._paint(painter, QRectF(img.rect()))
    finally:
        painter.end()
    _release(view, target)
    assert hero.location == (3, 1) and save.dirty
    assert messages[-1] == "Moved Hero from (1, 1) to (3, 1)"
    assert ed.panel.unit is hero and view.dragged is None

    # impassable terrain: refused, with the reason
    _drag(view, target, _hex_global(view, 2, 2), release=False)
    assert view.drop_problem == "(2, 2) is impassable terrain"
    QTest.mouseRelease(
        view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(_hex_global(view, 2, 2))
    )
    assert hero.location == (3, 1)
    assert messages[-1] == "Can't move Hero: (2, 2) is impassable terrain"

    # Esc cancels a drag
    _drag(view, target, _hex_global(view, 1, 3), release=False)
    QTest.keyClick(view, Qt.Key.Key_Escape)
    QTest.mouseRelease(
        view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(_hex_global(view, 1, 3))
    )
    assert hero.location == (3, 1)

    # a click without moving only selects
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=view.mapFromGlobal(target))
    assert hero.location == (3, 1) and ed.panel.unit is hero


def test_dragging_a_unit_to_the_edge_scrolls(qapp, save, map_editor):
    ed, view, _messages = map_editor
    pane = ed.map_pane
    pane.zoom_to(3.0)
    vp = pane.scroll.viewport()
    pane.scroll.horizontalScrollBar().setValue(0)
    pane.scroll.verticalScrollBar().setValue(0)
    vbar = pane.scroll.verticalScrollBar()
    hero = _by_id(save)["Hero"]
    edge = vp.mapToGlobal(QPoint(vp.width() // 2, vp.height() - 5))
    _drag(view, _hex_global(view, 1, 1), edge, release=False)
    pump(qapp, lambda: vbar.value() >= 60, timeout=3)
    assert view.drop_hex is not None and view.drop_hex[1] > 1  # follows the scrolling
    QTest.keyClick(view, Qt.Key.Key_Escape)
    _release(view, edge)
    assert hero.location == (1, 1)


def test_read_only_saves_pan_instead_of_moving(qapp, save):
    pane = _pane(qapp, save)
    pane.zoom_to(2.0)
    view = pane.view
    save.kind = SaveKind.REPLAY
    hbar = pane.scroll.horizontalScrollBar()
    hbar.setValue(0)
    start = _hex_global(view, 1, 1)
    _drag(view, start, start - QPoint(30, 0))
    assert hbar.value() == 30 and _by_id(save)["Hero"].location == (1, 1)
    pane.close()


def _write_copy(save, path, gold=None, campaign=None):
    if gold is not None:
        save.sides[0].gold = gold
    if campaign is not None:
        save.root.set("campaign_name", campaign)
    write_save(save, path, backup_dir=path.parent.parent / "unused")


@pytest.fixture
def browser(qapp, save, tmp_path):
    from bwes_editor.saves import SaveDir, SummaryCache
    from bwes_editor.ui.browser import SaveBrowser

    folder = tmp_path / "saves"
    folder.mkdir()
    for name, gold in (("TC-One.gz", 100), ("TC-Two.gz", 200)):
        _write_copy(save, folder / name, gold=gold)
    b = SaveBrowser(SummaryCache(tmp_path / "summaries.json"))
    b.resize(900, 500)
    b.show()
    b.set_dirs([SaveDir(folder, "1.18")])
    pump(qapp, lambda: "saves in" in b.status.text())
    yield b, folder
    b.close()


def _listed(b):
    """{file name: gold column} for every save row in the list."""
    from bwes_editor.ui.browser import PATH_ROLE

    out = {}
    for g in range(b.model.rowCount()):
        group = b.model.item(g, 0)
        for r in range(group.rowCount()):
            out[Path(group.child(r, 0).data(PATH_ROLE)).name] = group.child(r, 4).text()
    return out


def test_refresh_picks_up_new_changed_and_deleted_saves(qapp, save, browser):
    import os

    b, folder = browser
    assert _listed(b) == {"TC-One.gz": "100", "TC-Two.gz": "200"}
    b.select_path(folder / "TC-One.gz")
    group = b.proxy.mapFromSource(b.model.item(0, 0).index())

    _write_copy(save, folder / "TC-Three.gz", gold=300)
    _write_copy(save, folder / "TC-Two.gz", gold=222)
    st = (folder / "TC-Two.gz").stat()  # make sure the change is visible to the stat check
    os.utime(folder / "TC-Two.gz", (st.st_atime, st.st_mtime + 5))
    (folder / "TC-One.gz").unlink()
    b.refresh()
    pump(qapp, lambda: _listed(b) == {"TC-Two.gz": "222", "TC-Three.gz": "300"})
    assert b.status.text().startswith("2 saves in")

    # a campaign whose last save is deleted disappears; a new one appears, expanded
    b.view.collapse(group)
    _write_copy(save, folder / "OC-New.gz", campaign="Other Campaign")
    b.refresh()
    pump(qapp, lambda: "OC-New.gz" in _listed(b))
    groups = {b.model.item(g, 0).text(): b.model.item(g, 0) for g in range(b.model.rowCount())}
    assert set(groups) == {"Test Campaign", "Other Campaign"}

    def expanded(name):
        return b.view.isExpanded(b.proxy.mapFromSource(groups[name].index()))

    assert expanded("Other Campaign") and not expanded("Test Campaign")  # collapsed stays so
    (folder / "OC-New.gz").unlink()
    b.refresh()
    pump(qapp, lambda: b.model.rowCount() == 1)


def test_save_list_follows_the_folder_by_itself(qapp, save, browser):
    b, folder = browser
    b.select_path(folder / "TC-Two.gz")
    _write_copy(save, folder / "TC-Autosave.gz", gold=5)  # e.g. the game autosaving
    pump(qapp, lambda: "TC-Autosave.gz" in _listed(b), timeout=10)
    assert b.current_path() == str(folder / "TC-Two.gz")  # the selection stays
    (folder / "TC-Autosave.gz").unlink()  # autosave rotation
    pump(qapp, lambda: "TC-Autosave.gz" not in _listed(b), timeout=10)


def _main_window(tmp_path, monkeypatch, settings=None):
    from bwes_editor.ui import mainwindow

    for var in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(var, str(tmp_path / var.lower()))
    monkeypatch.setattr(mainwindow, "best_install", lambda version: (None, False))
    settings = settings or QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    win = mainwindow.MainWindow(settings)
    win.resize(1400, 800)
    win.show()
    return win, settings


def test_save_list_folds_and_remembers(qapp, tmp_path, monkeypatch):
    win, settings = _main_window(tmp_path, monkeypatch)
    qapp.processEvents()
    panel, split = win.saves_panel, win.split
    split.setSizes([450, 950])
    before = split.sizes()[0]  # (Qt fits the sizes to the window)
    win.show_list_act.trigger()  # F9 / View ▸ Show save list
    qapp.processEvents()
    assert panel.folded and not win.browser.isVisible() and panel.strip.isVisible()
    assert split.sizes()[0] == panel.strip_width() < 50
    assert not win.show_list_act.isChecked()

    panel.strip.clicked.emit()  # clicking the strip unfolds to the old width
    qapp.processEvents()
    assert not panel.folded and win.browser.isVisible() and win.show_list_act.isChecked()
    assert split.sizes()[0] == before

    panel.fold_btn.click()
    win.close()
    win2, _ = _main_window(tmp_path, monkeypatch, settings)
    qapp.processEvents()
    assert win2.saves_panel.folded
    win2.saves_panel.set_folded(False)
    qapp.processEvents()
    assert win2.split.sizes()[0] == before
    win2.close()


def test_dragging_the_save_list_closed_folds_it(qapp, tmp_path, monkeypatch):
    win, _ = _main_window(tmp_path, monkeypatch)
    qapp.processEvents()
    split = win.split
    split.setSizes([400, 1000])
    before = split.sizes()[0]
    split.splitterMoved.emit(before, 1)
    split.setSizes([0, 1400])  # what dragging the handle to the left edge does
    split.splitterMoved.emit(0, 1)
    qapp.processEvents()
    assert win.saves_panel.folded and split.sizes()[0] == win.saves_panel.strip_width()
    win.saves_panel.set_folded(False)
    assert split.sizes()[0] == before
    win.close()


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
