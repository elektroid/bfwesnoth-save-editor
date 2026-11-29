# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen UI tests: edits made through the widgets reach the save."""

from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QSettings, QThreadPool  # noqa: E402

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
