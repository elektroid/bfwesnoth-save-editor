# SPDX-License-Identifier: GPL-2.0-or-later
"""Running slow work (parsing, preprocessing) off the GUI thread."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Emitter(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(object)


class _Task(QRunnable):
    def __init__(self, fn: Callable[..., Any], emitter: _Emitter, with_progress: bool) -> None:
        super().__init__()
        self.fn, self.emitter, self.with_progress = fn, emitter, with_progress
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            result = self.fn(self.emitter.progress.emit) if self.with_progress else self.fn()
        except Exception as e:  # noqa: BLE001 - reported to the GUI
            self.emitter.failed.emit(f"{e}\n\n{traceback.format_exc()}")
        else:
            self.emitter.done.emit(result)


_alive: set[_Emitter] = set()  # keep emitters alive until their task reports back


def run_async(
    fn: Callable[..., Any],
    on_done: Callable[[Any], None],
    on_error: Callable[[str], None] | None = None,
    on_progress: Callable[[Any], None] | None = None,
) -> None:
    """Run ``fn`` in the thread pool; callbacks run on the GUI thread.

    With ``on_progress``, ``fn`` receives a ``report(value)`` callable.
    """
    em = _Emitter()
    _alive.add(em)

    def finish(cb, value):
        _alive.discard(em)
        if cb is not None:
            cb(value)

    em.done.connect(lambda r: finish(on_done, r))
    em.failed.connect(lambda msg: finish(on_error, msg))
    if on_progress is not None:
        em.progress.connect(on_progress)
    QThreadPool.globalInstance().start(_Task(fn, em, on_progress is not None))
