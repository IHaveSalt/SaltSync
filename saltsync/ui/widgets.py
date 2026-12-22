"""Hand-drawn parts: the playlist ring, list rows, the link box and the window backdrop."""

from __future__ import annotations

import html

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QStyle, QStyledItemDelegate, QWidget

from . import theme
from .motion import animate, blurred, comet, mix, motion, square, tint, wide


def label(text="", name="", wrap=False) -> QLabel:
    """A label that never treats a song title as HTML."""
    out = QLabel()
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setText(text)
    out.setObjectName(name)
    out.setWordWrap(wrap)
    return out


class Elided(QLabel):
    """One line that shortens with an ellipsis instead of widening the window."""

    def __init__(self, name="", mode=Qt.TextElideMode.ElideRight):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setObjectName(name)
        self._full, self._mode = "", mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text):
        self._full = text
        self._fit()

    def full(self):
        return self._full

    def resizeEvent(self, event):
        self._fit()
        super().resizeEvent(event)

    def _fit(self):
        shown = self.fontMetrics().elidedText(self._full, self._mode, max(20, self.width() - 2))
        super().setText(shown)
        self.setToolTip("" if shown == self._full else plain_tip(self._full))
        self.setAccessibleName(self._full)


def plain_tip(text: str) -> str:
    return f"<span>{html.escape(text)}</span>"


class Backdrop(QWidget):
    """The window's background. Its glow drifts to the colour of the current cover."""

    def __init__(self):
        super().__init__()
        self._from = self._to = None
        self._t = 1.0
        self._drawn = None     # painting gradients is slow, so the result is kept

    def shine(self, pixmap):
        new = tint(pixmap)
        if new == self._to:
            return
        self._from, self._to, self._t = self._now(), new, 0.0
        animate(self, 0.0, 1.0, self._step, 900)

    def _step(self, t):
        self._t = t
        self.update()

    def _now(self):
        plain = theme.color("glow")
        return mix(self._from or plain, self._to or plain, self._t)

    def paintEvent(self, event):
        glow = mix(theme.color("glow"), self._now(), .55)
        key = (self.size(), glow.rgba(), theme.current.key)
        if self._drawn is None or self._drawn[0] != key:
            picture = QPixmap(self.size())      # soft light needs no extra screen pixels
            self._draw(QPainter(picture), glow)
            self._drawn = key, picture
        QPainter(self).drawPixmap(event.rect(), self._drawn[1], event.rect())

    def _draw(self, p, glow):
        p.fillRect(self.rect(), theme.color("base"))
        w, h = self.width(), self.height()
        for x, y, r, a in ((w * .16, 0, w * .55, 190), (w * .98, h * .85, w * .45, 135)):
            g = QRadialGradient(QPointF(x, y), r)
            c = QColor(glow)
            c.setAlpha(a)
            g.setColorAt(0, c)
            c.setAlpha(0)
            g.setColorAt(1, c)
            p.fillRect(self.rect(), g)
        p.end()


class Hero(QFrame):
    """The left panel: a blurred cover that melts into the panel behind the ring."""

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self._cover = None
        self._t = 1.0
        self._drawn = None

    def set_cover(self, pixmap):
        new = pixmap.cacheKey() if pixmap else None
        old = self._cover.cacheKey() if self._cover else None
        if new == old:
            return
        self._cover, self._t = pixmap, 0.0
        animate(self, 0.0, 1.0, self._step, 600)

    def _step(self, t):
        self._t = t
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._cover:
            return
        key = (self.size(), self._cover.cacheKey(), self._t, theme.current.key)
        if self._drawn is None or self._drawn[0] != key:
            ratio = self.devicePixelRatioF()
            picture = QPixmap(self.size() * ratio)
            picture.setDevicePixelRatio(ratio)
            picture.fill(Qt.GlobalColor.transparent)
            self._draw(QPainter(picture))
            self._drawn = key, picture
        QPainter(self).drawPixmap(0, 0, self._drawn[1])

    def _draw(self, p):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(box, 11, 11)
        p.setClipPath(path)
        top = QRectF(box.left(), box.top(), box.width(), 330)
        p.setOpacity(.62 * self._t)
        wide(p, blurred(self._cover), top)
        p.setOpacity(1)
        fade = QLinearGradient(0, top.top(), 0, top.bottom() + 1)
        fade.setColorAt(0, theme.color("panel", 70))
        fade.setColorAt(.6, theme.color("panel", 175))
        fade.setColorAt(1, theme.color("panel"))
        p.fillRect(top.adjusted(0, 0, 0, 2), fade)
        p.end()


class Loader(QWidget):
    """A light running along under the link box while a link is being read."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(3)
        self._x = 0.0
        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._move)
        self.active = False

    def run(self, on):
        self.active = on
        if on and motion.on:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _move(self):
        self._x = (self._x + .014) % 1.0
        self.update()

    def paintEvent(self, _):
        if not self.active:
            return
        p = QPainter(self)
        w = self.width()
        p.fillRect(self.rect(), theme.color("faint", 110))
        if not motion.on:
            p.fillRect(self.rect(), theme.color("accent"))
            return
        length = w * .34
        x = -length + (w + length) * self._x
        g = QLinearGradient(x, 0, x + length, 0)
        g.setColorAt(0, theme.color("accent", 0))
        g.setColorAt(.75, theme.color("accent"))
        g.setColorAt(1, theme.color("accent", 0))
        p.fillRect(QRectF(x, 0, length, 3), g)


class Salt(QWidget):
    """The thumbs-up man."""

    def __init__(self, size, role="text"):
        super().__init__()
        self._role = role
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme.salt(p, QRectF(self.rect()), theme.color(self._role))


# Segment states, weakest to strongest: when songs share a slot the strongest shows.
NEW, HAVE, OK, OFF, BAD, NOW = range(6)
LOOKS = {NEW: ("faint", 5), HAVE: ("soft", 7), OK: ("accent", 9),
         OFF: ("faint", 2), BAD: ("warn", 9), NOW: ("text", 12)}


class Ring(QWidget):
    """A segment for every song in the playlist, around its cover."""

    SLOTS = 150

    def __init__(self, size=250):
        super().__init__()
        self.setFixedSize(size, size)
        self._cover: QPixmap | None = None
        self._ticks: list[int] = []
        self._summary = ""
        self._loading = False
        self._phase = 0.0
        self._progress = 0.0
        self._grow = 1.0
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._move)

    def set_cover(self, pixmap):
        self._cover = pixmap
        self.update()

    def load(self, on):
        """Show a turning arc while the playlist is being read."""
        if on:
            self._ticks, self._loading = [], True
        elif self._loading:
            self._loading, self._grow = False, 0.0
            animate(self, 0.0, 1.0, self._grown, 700)
        self._run()

    def _grown(self, t):
        self._grow = t
        self.update()

    def progress(self, fraction):
        """How far along the song being downloaded is."""
        self._progress = fraction

    def _run(self):
        if motion.on and (self._loading or NOW in self._ticks):
            self._timer.start(33 if self._loading else 110)
        else:
            self._timer.stop()
        self.update()

    def _move(self):
        self._phase = (self._phase + (.024 if self._loading else .04)) % 1.0
        self.update()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        self._run()
        super().showEvent(event)

    def set_ticks(self, ticks, summary=""):
        if ticks != self._ticks:
            self._ticks = list(ticks)
            self._run()
        if summary != self._summary:
            self._summary = summary
            self.setAccessibleName(summary)
            self.setToolTip(summary)

    def _slots(self):
        n = len(self._ticks)
        if n <= self.SLOTS:
            return self._ticks
        # Several songs per segment, which counts as downloaded only when all of them are.
        out = []
        for i in range(self.SLOTS):
            part = self._ticks[i * n // self.SLOTS:(i + 1) * n // self.SLOTS]
            strong = max(part)
            out.append(strong if strong in (BAD, NOW) else min(part))
        return out

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        centre = self.width() / 2
        radius = centre - 24
        disc = QRectF(centre - radius, centre - radius, radius * 2, radius * 2)
        path = QPainterPath()
        path.addEllipse(disc)
        p.save()
        p.setClipPath(path)
        p.fillRect(disc, theme.color("raised"))
        if self._cover and not self._cover.isNull():
            square(p, self._cover, disc)
        else:
            inset = radius * .42
            theme.salt(p, disc.adjusted(inset, inset, -inset, -inset), theme.color("soft"))
        p.restore()
        p.setPen(QPen(theme.color("line"), 1))
        p.drawEllipse(disc)

        inner = radius + 6

        def arc(role, thick, start, span, alpha=255):
            pen = QPen(theme.color(role, alpha), thick)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            r = inner + thick / 2
            p.drawArc(QRectF(centre - r, centre - r, r * 2, r * 2),
                      round((90 - start) * 16), -round(span * 16))

        if self._loading:
            arc("faint", 5, 0, 360, 130)
            r = inner + 2.5
            comet(p, QRectF(centre - r, centre - r, r * 2, r * 2), self._phase, 5)
            return
        slots = self._slots()
        span = 360 / max(1, len(slots))
        gap = 0 if len(slots) == 1 else min(2.2, span * .38)
        limit = 360 * self._grow
        for i, state in enumerate(slots):
            start = i * span + gap / 2
            if start > limit:
                break
            role, thick = LOOKS[state]
            if state == NOW:
                arc("faint", 5, start, span - gap)
                wide_enough = span > 6
                part = (span - gap) * (self._progress if wide_enough else 1)
                glow = 1 if not motion.on else .72 + .28 * abs(1 - 2 * ((self._phase * 2) % 1))
                arc(role, thick, start, max(part, .8), round(255 * glow))
            else:
                arc(role, thick, start, span - gap)


class Key(QWidget):
    """A segment drawn as it appears on the ring, for the line that explains it."""

    def __init__(self, state):
        super().__init__()
        self._state = state
        self.setFixedSize(16, 18)

    def paintEvent(self, _):
        role, thick = LOOKS[self._state]
        QPainter(self).fillRect(QRectF(0, 10 - thick / 2, 13, thick), theme.color(role))


# ---------------------------------------------------------------- lists

class Rows(QAbstractListModel):
    """Rows made by a function that turns one object into a dict for drawing."""

    def __init__(self, describe):
        super().__init__()
        self._items, self._describe, self._index = [], describe, {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._items)

    def data(self, index, role):
        if not index.isValid() or index.row() >= len(self._items):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self._items[index.row()]
        if role == Qt.ItemDataRole.UserRole + 1:
            return self._describe(self._items[index.row()])
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            d = self._describe(self._items[index.row()])
            return f"{d['title']}, {d['sub']}, {d['status']}"
        if role == Qt.ItemDataRole.ToolTipRole:
            d = self._describe(self._items[index.row()])
            return plain_tip(d.get("tip") or d["title"])
        return None

    def set(self, items):
        self.beginResetModel()
        self._items = list(items)
        self._index = {id(x): i for i, x in enumerate(self._items)}
        self.endResetModel()

    def find(self, item):
        row = self._index.get(id(item))
        return None if row is None else self.index(row)

    def touch(self, item):
        at = self.find(item)
        if at is not None:
            self.dataChanged.emit(at, at)


def mark(p: QPainter, kind: str, centre: QPointF):
    """The small sign at the end of a row."""
    role = {"done": "good", "failed": "warn"}.get(kind, "soft")
    box = QRectF(centre.x() - 9, centre.y() - 9, 18, 18)
    if kind in ("done", "failed"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.color(role))
        p.drawEllipse(box)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(theme.color("panel"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = centre.x(), centre.y()
        if kind == "done":
            p.drawPolyline([QPointF(x - 3.8, y + .2), QPointF(x - 1, y + 3), QPointF(x + 4, y - 2.8)])
        else:
            p.drawLine(QPointF(x, y - 4), QPointF(x, y + 1))
            p.drawPoint(QPointF(x, y + 4.4))
    elif kind == "waiting":
        p.setPen(QPen(theme.color("faint"), 1.6))
        p.drawEllipse(box.adjusted(2, 2, -2, -2))
    elif kind == "cancelled":
        p.setPen(QPen(theme.color("faint"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(centre.x() - 5, centre.y()), QPointF(centre.x() + 5, centre.y()))


class RowPainter(QStyledItemDelegate):
    def __init__(self, image, parent=None):
        super().__init__(parent)
        self._image = image

    def sizeHint(self, *_):
        return QSize(200, 64)

    def paint(self, p, option, index):
        d = index.data(Qt.ItemDataRole.UserRole + 1)
        if not d:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(option.rect).adjusted(10, 2, -10, -2)
        picked = bool(option.state & QStyle.StateFlag.State_Selected)
        if picked or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("raised", 255 if picked else 150))
            p.drawRoundedRect(r, 8, 8)
            p.setBrush(Qt.BrushStyle.NoBrush)
        dim = d.get("mark") in ("waiting", "cancelled")

        box = QRectF(r.left() + 8, r.top() + 6, 48, 48)
        path = QPainterPath()
        path.addRoundedRect(box, 5, 5)
        p.save()
        p.setClipPath(path)
        p.fillRect(box, theme.color("raised"))
        pm = self._image(d.get("cover"))
        if pm and not pm.isNull():
            p.setOpacity(.55 if dim else 1)
            square(p, pm, box)
        p.restore()

        right = r.right() - 14
        if d.get("mark"):
            mark(p, d["mark"], QPointF(right - 9, r.center().y()))
            right -= 30
        text = d.get("note", d["status"])
        status_font = theme.font(13, QFont.Weight.Medium)
        width = min(QFontMetrics(status_font).horizontalAdvance(text) + 4, int(r.width() // 2)) if text else 0
        p.setFont(status_font)
        p.setPen(theme.color(d.get("role", "soft")))
        p.drawText(QRectF(right - width, r.top(), width, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   QFontMetrics(status_font).elidedText(text, Qt.TextElideMode.ElideRight, width))

        left = int(box.right()) + 14
        room = int(right - width - 16 - left)
        for words, f, role, y in (
                (d["title"], theme.font(14.5, QFont.Weight.Medium), "soft" if dim else "text", 10),
                (d["sub"], theme.font(13), "soft", 31)):
            p.setFont(f)
            p.setPen(theme.color(role))
            p.drawText(QRect(left, int(r.top()) + y, room, 20), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f).elidedText(words, Qt.TextElideMode.ElideRight, room))
        if d.get("progress") is not None:
            track = QRectF(left, r.bottom() - 6, room, 3)
            p.fillRect(track, theme.color("faint", 140))
            track.setWidth(room * max(0, min(1, d["progress"])))
            p.fillRect(track, theme.color("accent"))
        p.restore()
