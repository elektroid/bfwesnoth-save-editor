# SPDX-License-Identifier: GPL-2.0-or-later
"""Main window: save browser on the left, editor on the right."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..gamedata import GameData, best_install, load_game_data, version_series
from ..model import Save
from ..saves import SaveDir, SummaryCache, backup_root, default_save_dirs, write_save
from .browser import SaveBrowser
from .editor import SaveEditor
from .foldpanel import FoldablePanel
from .images import ImageCache
from .tasks import run_async

SAVE_FILTER = "Wesnoth saves (*.gz *.bz2);;All files (*)"


class SaveDirsDialog(QDialog):
    """Lets the user add extra save folders (the defaults are always shown)."""

    def __init__(self, custom: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Save folders")
        self.resize(560, 360)
        defaults = QLabel(
            "Found automatically:\n"
            + ("\n".join(f"  • {d.path}" for d in default_save_dirs()) or "  (none)")
        )
        self.list = QListWidget()
        self.list.addItems(custom)
        add, remove = QPushButton("Add folder…"), QPushButton("Remove")
        add.clicked.connect(self._add)
        remove.clicked.connect(
            lambda: [self.list.takeItem(self.list.row(i)) for i in self.list.selectedItems()]
        )
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(defaults)
        lay.addWidget(QLabel("Extra folders:"))
        lay.addWidget(self.list, 1)
        lay.addLayout(row)
        lay.addWidget(buttons)

    def _add(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Add save folder", str(Path.home()))
        if d and not self.list.findItems(d, Qt.MatchFlag.MatchExactly):
            self.list.addItem(d)

    def folders(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.settings = settings or QSettings("bwes-editor", "bwes-editor")
        self.images = ImageCache()
        self.cache = SummaryCache()
        self.save: Save | None = None
        self._gd_cache: dict[tuple, GameData] = {}
        self._open_token = 0

        self.browser = SaveBrowser(self.cache)
        self.saves_panel = FoldablePanel("Saves", self.browser, "F9")
        self.editor = SaveEditor(self.images)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.saves_panel)
        split.addWidget(self.editor)
        split.setCollapsible(1, False)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 5)
        split.setSizes([540, 1060])
        self.split = split
        self.saves_panel.attach()
        self.setCentralWidget(split)
        self.resize(1500, 900)

        self.browser.saveActivated.connect(self.open_path)
        self.editor.dirtyChanged.connect(lambda _: self._update_title())
        self.editor.status.connect(lambda m: self.statusBar().showMessage(m, 8000))

        self._build_menus()
        self._restore()
        self._update_title()
        self.browser.set_dirs(self.save_dirs())

    # ---- setup ---------------------------------------------------------------

    def _build_menus(self) -> None:
        def action(text, slot, shortcut=None, menu=None):
            a = QAction(text, self)
            if shortcut is not None:
                a.setShortcut(shortcut)
            a.triggered.connect(slot)
            (menu or file_menu).addAction(a)
            return a

        file_menu = self.menuBar().addMenu("&File")
        action("&Open…", self.open_dialog, QKeySequence.StandardKey.Open)
        file_menu.addSeparator()
        self.save_act = action("&Save", self.save_current, QKeySequence.StandardKey.Save)
        self.save_as_act = action("Save &As…", self.save_as, QKeySequence.StandardKey.SaveAs)
        self.revert_act = action("&Revert", self.revert)
        file_menu.addSeparator()
        action("Open &backups folder", self.open_backups)
        file_menu.addSeparator()
        action("&Quit", self.close, QKeySequence.StandardKey.Quit)

        view = self.menuBar().addMenu("&View")
        action(
            "&Refresh save list",
            lambda: self.browser.refresh(),
            QKeySequence.StandardKey.Refresh,
            view,
        )
        toggle = action(
            "Show save &list", lambda on: self.saves_panel.set_folded(not on), "F9", view
        )
        toggle.setCheckable(True)
        toggle.setChecked(True)
        self.saves_panel.foldedChanged.connect(lambda folded: toggle.setChecked(not folded))
        self.show_list_act = toggle

        settings = self.menuBar().addMenu("&Settings")
        action("Save &folders…", self.edit_save_dirs, None, settings)

        help_menu = self.menuBar().addMenu("&Help")
        action("&About", self.about, None, help_menu)

    def _restore(self) -> None:
        geo = self.settings.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("window/split")
        if state is not None:
            self.split.restoreState(state)
        width = self.settings.value("window/saves_width", 0, type=int)
        if width:
            self.saves_panel.expanded_width = width
        folded = self.settings.value("window/saves_folded", False, type=bool)
        if folded or self.split.sizes()[0] == 0:  # (0: closed by dragging, before folding)
            self.saves_panel.set_folded(True)

    def save_dirs(self) -> list[SaveDir]:
        dirs = default_save_dirs()
        known = {d.path.resolve() for d in dirs}
        for p in self.custom_dirs():
            path = Path(p).expanduser()
            if path.is_dir() and path.resolve() not in known:
                dirs.append(SaveDir(path, ""))
                known.add(path.resolve())
        return dirs

    def custom_dirs(self) -> list[str]:
        value = self.settings.value("saves/extra_dirs", [])
        if isinstance(value, str):  # QSettings returns a bare string for 1-item lists
            value = [value]
        return [str(v) for v in value or [] if str(v).strip()]

    # ---- opening ---------------------------------------------------------------

    def maybe_discard(self) -> bool:
        """Ask about unsaved changes. True if it's OK to continue."""
        if self.save is None or not self.save.dirty:
            return True
        r = QMessageBox.question(
            self,
            "Unsaved changes",
            f"Save changes to {self.save.path.name if self.save.path else 'this save'}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if r == QMessageBox.StandardButton.Save:
            return self.save_current()
        return r == QMessageBox.StandardButton.Discard

    def open_dialog(self) -> None:
        start = str(self.save.path.parent) if self.save and self.save.path else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Open save", start, SAVE_FILTER)
        if path:
            self.open_path(Path(path))

    def open_path(self, path: Path, *, force: bool = False) -> None:
        if not force and self.save is not None and self.save.path == path:
            return
        if not self.maybe_discard():
            if self.save is not None and self.save.path:
                self.browser.select_path(self.save.path)
            return
        self._open_token += 1
        token = self._open_token
        self.statusBar().showMessage(f"Opening {path.name}…")
        run_async(
            lambda: Save.load(path),
            on_done=lambda s: token == self._open_token and self._loaded(s),
            on_error=lambda msg: token == self._open_token and self._open_failed(path, msg),
        )

    def _open_failed(self, path: Path, msg: str) -> None:
        self.statusBar().clearMessage()
        first = msg.split("\n\n", 1)[0]
        QMessageBox.warning(self, "Can't open save", f"{path.name} could not be read:\n\n{first}")

    def _loaded(self, save: Save) -> None:
        self.save = save
        self.editor.set_save(save, self._notes(save, None, loading=True))
        self._update_title()
        self.statusBar().showMessage(f"Opened {save.path.name}", 4000)
        self._load_gamedata(save)

    def _load_gamedata(self, save: Save) -> None:
        install, exact = best_install(save.version)
        if install is None:
            self.editor.refresh_gamedata(self._notes(save, None))
            return
        key = (str(install.binary), install.version, save.campaign_define, save.difficulty)
        gd = self._gd_cache.get(key)
        if gd is not None:
            self._gamedata_ready(save, gd)
            return
        token = self._open_token
        run_async(
            lambda: load_game_data(
                install,
                campaign_define=save.campaign_define,
                difficulty=save.difficulty,
                exact_version=exact,
            ),
            on_done=lambda g: (
                self._gd_cache.__setitem__(key, g),
                token == self._open_token and self._gamedata_ready(save, g),
            ),
            on_error=lambda msg: token == self._open_token and self._gamedata_failed(save, msg),
        )

    def _gamedata_ready(self, save: Save, gd: GameData) -> None:
        save.attach_gamedata(gd)
        self.editor.refresh_gamedata(self._notes(save, gd))

    def _gamedata_failed(self, save: Save, msg: str) -> None:
        self.editor.refresh_gamedata(
            self._notes(save, None)
            + [("error", "Loading game data failed: " + msg.split("\n\n", 1)[0])]
        )

    def _notes(
        self, save: Save, gd: GameData | None, *, loading: bool = False
    ) -> list[tuple[str, str]]:
        notes: list[tuple[str, str]] = []
        if loading:
            notes.append(("info", "Loading game data (unit types, images)…"))
            return notes
        install, _exact = best_install(save.version)
        if install is None:
            notes.append(
                (
                    "error",
                    "No Wesnoth installation was found, so unit types and images are unavailable. "
                    "You can still edit gold, turns, HP/XP/moves and statuses; "
                    "stats are shown as stored in the save.",
                )
            )
        elif gd is not None and not gd.exact_version:
            notes.append(
                (
                    "warn",
                    f"This save is from Wesnoth {save.version}, "
                    f"but only {install.version} is installed. "
                    f"Unit stats are computed with {version_series(install.version)} data "
                    "and may differ slightly from what the game shows. "
                    "Values stored in the save are kept as they are.",
                )
            )
        if gd is not None:
            notes.extend(("warn", w) for w in gd.warnings)
        return notes

    # ---- saving ----------------------------------------------------------------

    def save_current(self) -> bool:
        save = self.save
        if save is None or not save.editable:
            return False
        if save.path is None:
            return self.save_as()
        return self._write(save, save.path)

    def save_as(self) -> bool:
        save = self.save
        if save is None or not save.editable:
            return False
        start = str(save.path) if save.path else str(Path.home())
        path, _ = QFileDialog.getSaveFileName(self, "Save as", start, SAVE_FILTER)
        if not path:
            return False
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".gz")
        return self._write(save, target)

    def _write(self, save: Save, path: Path) -> bool:
        try:
            bk = write_save(save, path)
        except Exception as e:  # noqa: BLE001 - shown to the user; the original is untouched
            QMessageBox.critical(
                self,
                "Save failed",
                f"Could not write {path}:\n\n{e}\n\nThe original file was not changed.",
            )
            return False
        msg = f"Saved {path.name}"
        if bk is not None:
            msg += f" (backup: {bk})"
        self.statusBar().showMessage(msg, 10000)
        self.cache.forget(path)
        self.browser.refresh_file(path)
        self.browser.select_path(path)
        self.editor.update_details()
        self._update_title()
        return True

    def revert(self) -> None:
        save = self.save
        if save is None or save.path is None or not save.dirty:
            return
        if (
            QMessageBox.question(self, "Revert", f"Discard all changes to {save.path.name}?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        save.dirty = False
        self.open_path(save.path, force=True)

    def open_backups(self) -> None:
        root = backup_root()
        root.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(root)))

    # ---- misc ------------------------------------------------------------------

    def edit_save_dirs(self) -> None:
        dlg = SaveDirsDialog(self.custom_dirs(), self)
        if dlg.exec():
            self.settings.setValue("saves/extra_dirs", dlg.folders())
            self.browser.set_dirs(self.save_dirs())

    def about(self) -> None:
        QMessageBox.about(
            self,
            "About bwes-editor",
            f"<b>bwes-editor {__version__}</b><br>"
            "A save-game editor for Battle for Wesnoth.<br><br>"
            "Licensed under the GNU GPL, version 2 or later.<br>"
            "Every save is backed up before it is overwritten:<br>"
            f"<code>{backup_root()}</code>",
        )

    def _update_title(self) -> None:
        save = self.save
        editable = bool(save and save.editable)
        dirty = bool(save and save.dirty)
        self.save_act.setEnabled(editable and dirty)
        self.save_as_act.setEnabled(editable)
        self.revert_act.setEnabled(dirty)
        name = save.path.name if save and save.path else ""
        self.setWindowTitle(f"{'*' if dirty else ''}{name}{' — ' if name else ''}bwes-editor")

    def changeEvent(self, e: QEvent) -> None:  # noqa: N802
        # coming back from the game: pick up saves written meanwhile
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.browser.schedule_refresh()
        super().changeEvent(e)

    def closeEvent(self, e: QCloseEvent) -> None:  # noqa: N802
        if not self.maybe_discard():
            e.ignore()
            return
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/split", self.split.saveState())
        self.settings.setValue("window/saves_folded", self.saves_panel.folded)
        if not self.saves_panel.folded:
            self.saves_panel.expanded_width = self.split.sizes()[0]
        self.settings.setValue("window/saves_width", self.saves_panel.expanded_width)
        self.cache.flush()
        e.accept()
