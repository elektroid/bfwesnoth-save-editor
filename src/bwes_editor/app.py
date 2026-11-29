# SPDX-License-Identifier: GPL-2.0-or-later
"""Entry point: ``bwes-editor [SAVE]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bwes-editor", description="Battle for Wesnoth save editor"
    )
    parser.add_argument("save", nargs="?", type=Path, help="a save file to open")
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from . import __version__
    from .ui.mainwindow import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("bwes-editor")
    app.setApplicationDisplayName("Wesnoth Save Editor")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("bwes-editor")
    win = MainWindow()
    win.show()
    if args.save is not None:
        win.open_path(args.save.expanduser().resolve())
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
