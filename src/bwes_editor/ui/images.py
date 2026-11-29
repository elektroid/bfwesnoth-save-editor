# SPDX-License-Identifier: GPL-2.0-or-later
"""Loading game images as Qt pixmaps, with team-color recoloring."""

from __future__ import annotations

from array import array

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from ..gamedata import GameData, parse_image_path


def _rgb_int(c: tuple[int, int, int]) -> int:
    return (c[0] << 16) | (c[1] << 8) | c[2]


class ImageCache:
    def __init__(self) -> None:
        self._images: dict[tuple, QImage | None] = {}
        self._pixmaps: dict[tuple, QPixmap] = {}

    def clear(self) -> None:
        self._images.clear()
        self._pixmaps.clear()

    def image(self, gd: GameData | None, spec: str, team_color: str | None = None) -> QImage | None:
        """The image for ``spec`` (an image path, possibly with ``~RC``/``~TC``).

        ``team_color`` recolors the ``magenta`` palette, as the game does for units.
        """
        if gd is None or not spec:
            return None
        key = (id(gd.images), spec, team_color)
        if key in self._images:
            return self._images[key]
        parsed = parse_image_path(spec)
        path = gd.images.resolve(parsed.path)
        img: QImage | None = None
        if path is not None:
            loaded = QImage(str(path))
            if not loaded.isNull():
                img = loaded.convertToFormat(QImage.Format.Format_ARGB32)
                steps = list(parsed.recolors)
                if team_color and not any(p == "magenta" for p, _ in steps):
                    steps.insert(0, ("magenta", team_color))
                for palette, target in steps:
                    if target.startswith("#side"):
                        target = gd.colors.side_color_id(int(target[5:] or 1))
                    img = recolor(img, gd.colors.recolor_map(palette, target))
        self._images[key] = img
        return img

    def pixmap(
        self, gd: GameData | None, spec: str, size: int, team_color: str | None = None
    ) -> QPixmap:
        """A ``size``×``size`` pixmap (transparent placeholder when missing)."""
        key = (id(gd.images) if gd else 0, spec, team_color, size)
        pm = self._pixmaps.get(key)
        if pm is not None:
            return pm
        img = self.image(gd, spec, team_color)
        pm = QPixmap(QSize(size, size))
        pm.fill(Qt.GlobalColor.transparent)
        if img is not None:
            scaled = img.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            p = QPainter(pm)
            p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
            p.end()
        self._pixmaps[key] = pm
        return pm


def recolor(img: QImage, mapping: dict[tuple[int, int, int], tuple[int, int, int]]) -> QImage:
    """Replace exact RGB colors (alpha kept). ``img`` must be ARGB32."""
    if not mapping:
        return img
    lut = {_rgb_int(k): _rgb_int(v) for k, v in mapping.items()}
    w, h = img.width(), img.height()
    px = array("I")
    px.frombytes(bytes(img.constBits())[: w * h * 4])
    for i, v in enumerate(px):
        new = lut.get(v & 0xFFFFFF)
        if new is not None and v >> 24:
            px[i] = (v & 0xFF000000) | new
    out = QImage(px.tobytes(), w, h, w * 4, QImage.Format.Format_ARGB32)
    return out.copy()  # detach from the temporary buffer


def color_swatch(rgb: tuple[int, int, int] | None, size: int = 12) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(QColor(*rgb) if rgb else Qt.GlobalColor.gray)
    return pm
