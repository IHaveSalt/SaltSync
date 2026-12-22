"""Small helpers for movement and for taking colour from cover art."""

from __future__ import annotations

import random

from PySide6.QtCore import QEasingCurve, QObject, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPen, QPixmap

from . import theme


class _Motion(QObject):
    """Whether things move. Off in Settings means everything jumps to its end state."""

    on = True


motion = _Motion()


def animate(owner, start, end, step, ms=400, curve=QEasingCurve.Type.OutCubic, done=None):
    if not motion.on:
        step(end)
        if done:
            done()
        return None
    a = QVariantAnimation(owner)
    a.setStartValue(start)
    a.setEndValue(end)
    a.setDuration(ms)
    a.setEasingCurve(curve)
    a.valueChanged.connect(step)
    if done:
        a.finished.connect(done)
    a.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)
    return a


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(*(x + (y - x) * t for x, y in zip(a.getRgbF(), b.getRgbF())))


_tints: dict[int, QColor] = {}
_blurs: dict[int, QPixmap] = {}


def tint(pixmap: QPixmap | None) -> QColor | None:
    """The strongest colour in a cover, for the light it throws on the window."""
    if pixmap is None or pixmap.isNull():
        return None
    key = pixmap.cacheKey()
    if key not in _tints:
        image = pixmap.scaled(12, 12, Qt.AspectRatioMode.IgnoreAspectRatio,
                              Qt.TransformationMode.SmoothTransformation).toImage()
        best, score = QColor("#888888"), -1.0
        for x in range(12):
            for y in range(12):
                c = image.pixelColor(x, y)
                s = c.hsvSaturationF() * (0.3 + c.valueF())
                if s > score:
                    best, score = c, s
        h, s, v, _ = best.getHsvF()
        _keep(_tints, key, QColor.fromHsvF(max(0, h), min(s, .62), min(max(v, .42), .7)))
    return _tints[key]


def blurred(pixmap: QPixmap) -> QPixmap:
    """A soft, out-of-focus copy. Shrinking and growing again is a cheap wide blur."""
    key = pixmap.cacheKey()
    if key not in _blurs:
        mode, ratio = Qt.TransformationMode.SmoothTransformation, Qt.AspectRatioMode.IgnoreAspectRatio
        _keep(_blurs, key, pixmap.scaled(9, 9, ratio, mode).scaled(48, 48, ratio, mode)
              .scaled(300, 300, ratio, mode))
    return _blurs[key]


def _keep(cache, key, value):
    if len(cache) > 40:
        cache.clear()
    cache[key] = value


def square(p: QPainter, pm: QPixmap, box: QRectF):
    """Draw the middle of a picture so that it fills a square."""
    side = min(pm.width(), pm.height())
    p.drawPixmap(box, pm, QRectF((pm.width() - side) / 2, (pm.height() - side) / 2, side, side))


def wide(p: QPainter, pm: QPixmap, box: QRectF):
    """Draw the middle band of a picture so that it fills a wide box."""
    height = pm.width() * box.height() / max(1, box.width())
    height = min(height, pm.height())
    p.drawPixmap(box, pm, QRectF(0, (pm.height() - height) / 2, pm.width(), height))


def wave(seed: str, count: int) -> list[float]:
    """Bar heights for a song. Made up from its ID, so each song always looks the same."""
    rng = random.Random(seed)
    out, level = [], .5
    for i in range(count):
        level += (rng.uniform(.18, 1) - level) * .55
        edge = min(1.0, (i + 1) / 6, (count - i) / 6)
        out.append(max(.1, level * edge))
    return out


def comet(p: QPainter, box: QRectF, phase: float, thick: float, length=110):
    """A turning arc that fades towards its tail."""
    head = 90 - phase * 360
    fade = QConicalGradient(box.center(), head)
    fade.setColorAt(0, theme.color("accent"))
    fade.setColorAt(length / 360, theme.color("accent", 0))
    fade.setColorAt(1, theme.color("accent", 0))
    pen = QPen(QBrush(fade), thick)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.drawArc(box, round(head * 16), round(length * 16))
