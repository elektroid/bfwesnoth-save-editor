# SPDX-License-Identifier: GPL-2.0-or-later
"""A splitter pane that folds into a thin strip, and unfolds again from it."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

_NO_MAX = 16777215  # QWIDGETSIZE_MAX
_MIN_UNFOLDED = 280  # never unfold to a uselessly narrow pane


def _tool_button(icons: tuple[str, ...], text: str, tip: str) -> QToolButton:
    b = QToolButton()
    icon = next((QIcon.fromTheme(n) for n in icons if QIcon.hasThemeIcon(n)), None)
    if icon is None:
        b.setText(text)
    else:
        b.setIcon(icon)
    b.setToolTip(tip)
    b.setAutoRaise(True)
    return b


class _VerticalLabel(QWidget):
    """Text written top to bottom, like a book spine."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.text = text
        font = self.font()
        font.setBold(True)
        self.setFont(font)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        return QSize(fm.height() + 6, fm.horizontalAdvance(self.text) + 16)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        try:
            p.translate(self.width(), 0)
            p.rotate(90)
            area = QRectF(8, 0, self.height() - 8, self.width())
            p.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)
        finally:
            p.end()


class _Strip(QFrame):
    """What a folded panel shows: an unfold button and the panel's title."""

    clicked = Signal()

    def __init__(self, title: str, tip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.button = _tool_button(("sidebar-expand-left", "go-next"), "»", tip)
        self.button.clicked.connect(self.clicked)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 4, 2, 4)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(_VerticalLabel(title), 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        else:
            super().mousePressEvent(e)


class FoldablePanel(QWidget):
    """Wraps ``content`` with a title bar whose button folds the pane to a strip.

    Put it straight into a QSplitter: folding shrinks its splitter slot to the strip
    and gives the space to the other pane; unfolding restores the previous width.
    Dragging the splitter handle all the way closed folds it too.
    """

    foldedChanged = Signal(bool)  # noqa: N815

    def __init__(
        self, title: str, content: QWidget, shortcut: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.folded = False
        self.expanded_width = 540
        hint = f" ({shortcut})" if shortcut else ""

        heading = QLabel(title)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        self.fold_btn = _tool_button(
            ("sidebar-collapse-left", "go-previous"), "«", f"Hide the {title.lower()}{hint}"
        )
        self.fold_btn.clicked.connect(lambda: self.set_folded(True))
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(heading)
        bar.addStretch(1)
        bar.addWidget(self.fold_btn)
        self.body = QWidget()
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.addLayout(bar)
        body_lay.addWidget(content, 1)

        self.strip = _Strip(title, f"Show the {title.lower()}{hint}")
        self.strip.clicked.connect(lambda: self.set_folded(False))
        self.strip.hide()

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.body)
        lay.addWidget(self.strip)

    def splitter(self) -> QSplitter | None:
        parent = self.parentWidget()
        return parent if isinstance(parent, QSplitter) else None

    def attach(self) -> None:
        """Call once the panel is in its splitter: dragging it closed folds it."""
        split = self.splitter()
        if split is not None:
            split.splitterMoved.connect(self._splitter_moved)

    def strip_width(self) -> int:
        return self.strip.sizeHint().width()

    def set_folded(self, folded: bool) -> None:
        if folded == self.folded:
            return
        split = self.splitter()
        index = split.indexOf(self) if split is not None else -1
        if folded and index >= 0:
            width = split.sizes()[index]
            if width >= _MIN_UNFOLDED:
                self.expanded_width = width
        self.folded = folded
        self.body.setVisible(not folded)
        self.strip.setVisible(folded)
        if folded:
            self.setFixedWidth(self.strip_width())
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(_NO_MAX)
        if index >= 0:
            sizes = split.sizes()
            total = sum(sizes)
            width = self.strip_width() if folded else max(self.expanded_width, _MIN_UNFOLDED)
            others = [i for i in range(len(sizes)) if i != index]
            rest = max(0, total - width)
            old_rest = sum(sizes[i] for i in others) or 1
            for i in others:  # share the change in proportion to the other panes' sizes
                sizes[i] = round(rest * sizes[i] / old_rest) if len(others) > 1 else rest
            sizes[index] = width
            split.setSizes(sizes)
        self.foldedChanged.emit(folded)

    def _splitter_moved(self, _pos: int, _handle: int) -> None:
        split = self.splitter()
        if split is None or self.folded:
            return
        width = split.sizes()[split.indexOf(self)]
        if width == 0:  # dragged closed: fold to the strip instead of vanishing
            self.set_folded(True)
        elif width >= _MIN_UNFOLDED:
            self.expanded_width = width
