"""The top of the queue: the song downloading now, and the moment it is all finished."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import theme
from .motion import animate, blurred, comet, motion, square, wave, wide


def _clip(rect, radius):
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


class Stage(QWidget):
    """Large cover, title, and a waveform that fills as the song comes down."""

    BARS = 84

    def __init__(self):
        super().__init__()
        self.setFixedHeight(196)
        self._cover = self._old_cover = None
        self._swap = 1.0
        self._song = None
        self._title = self._sub = self._head = self._left = self._right = ""
        self._target = self._shown = 0.0
        self._paused = False
        self._beat = self._turn = 0.0
        self._busy = False     # working, with no percentage to show yet
        self._wave = wave("", self.BARS)
        self._timer = QTimer(self, interval=40)
        self._still = None      # everything but the waveform, kept between frames
        self._timer.timeout.connect(self._move)

    def show_song(self, key, title, sub, fraction, paused):
        if key != self._song:
            self._song, self._shown = key, 0.0
            self._wave = wave(key, self.BARS)
        self._title, self._sub = title, sub
        self._target, self._paused = fraction, paused
        self.setAccessibleName(f"{title}, {sub}, {fraction:.0%}")
        if not motion.on or paused:
            self._shown = fraction
            self._timer.stop()
        elif self.isVisible():
            self._timer.start()
        self.update()

    def set_cover(self, pixmap):
        if (pixmap.cacheKey() if pixmap else None) == (self._cover.cacheKey() if self._cover else None):
            return
        self._old_cover, self._cover, self._swap = self._cover, pixmap, 0.0
        animate(self, 0.0, 1.0, self._swapped, 450)

    def _swapped(self, t):
        self._swap = t
        self.update()

    def set_lines(self, head, left, right, busy=False):
        self._head, self._left, self._right = head, left, right
        self._busy = busy and motion.on
        self.update()

    def _move(self):
        self._shown += (self._target - self._shown) * .28     # glide between updates
        self._beat += .12
        self.update(self._wave_box().toAlignedRect())
        if self._busy:
            self._turn = (self._turn + .04) % 1
            self.update(self._spinner_box().adjusted(-3, -3, 3, 3).toAlignedRect())

    def showEvent(self, event):
        # A song may have begun while another tab was open.
        if motion.on and self._song and not self._paused:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _wave_box(self):
        left = 28 + (self.height() - 48) + 20
        return QRectF(left, 104, self.width() - 32 - left, self.height() - 48 - 102)

    def _spinner_box(self):
        return QRectF(self._wave_box().left() + 2, self.height() - 35.5, 13, 13)

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        key = (self.size(), self._swap, theme.current.key, self._head, self._title, self._sub,
               self._left, self._right, self._busy, self._cover.cacheKey() if self._cover else 0)
        if self._still is None or self._still[0] != key:
            picture = QPixmap(self.size() * ratio)
            picture.setDevicePixelRatio(ratio)
            picture.fill(Qt.GlobalColor.transparent)
            self._draw(QPainter(picture))
            self._still = key, picture
        p = QPainter(self)
        p.setClipRect(event.rect())
        p.drawPixmap(0, 0, self._still[1])
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._busy:
            spin = self._spinner_box()
            p.setPen(QPen(theme.color("text", 60), 2.2))
            p.drawEllipse(spin)
            comet(p, spin, self._turn, 2.2, 200)
        box = self._wave_box()
        step = box.width() / self.BARS
        filled = self._shown * self.BARS
        for i, value in enumerate(self._wave):
            lively = 1.0
            if motion.on and not self._paused and i < filled:
                lively = .82 + .18 * abs(((self._beat + i * .21) % 2) - 1)
            h = max(3.0, value * box.height() * lively)
            p.fillRect(QRectF(box.left() + i * step, box.top() + (box.height() - h) / 2, step * .58, h),
                       theme.color("accent") if i + .5 <= filled else theme.color("text", 62))

    def _draw(self, p):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(self.rect()).adjusted(12, 12, -12, -4)
        p.save()
        p.setClipPath(_clip(box, 10))
        p.fillRect(box, theme.color("raised"))
        for pm, strength in ((self._old_cover, 1 - self._swap), (self._cover, self._swap)):
            if pm and strength > 0:
                p.setOpacity(strength * .8)
                wide(p, blurred(pm), box)
        p.setOpacity(1)
        veil = QLinearGradient(box.topLeft(), box.topRight())
        veil.setColorAt(0, theme.color("panel", 150))
        veil.setColorAt(.35, theme.color("panel", 205))
        veil.setColorAt(1, theme.color("panel", 215))
        p.fillRect(box, veil)
        p.restore()

        art = QRectF(box.left() + 16, box.top() + 16, box.height() - 32, box.height() - 32)
        p.save()
        p.setClipPath(_clip(art, 8))
        p.fillRect(art, theme.color("raised"))
        for pm, strength in ((self._old_cover, 1.0 if self._swap < 1 else 0), (self._cover, self._swap)):
            if pm and strength > 0:
                p.setOpacity(strength)
                square(p, pm, art)
        p.restore()

        left, room = art.right() + 20, box.right() - 20 - (art.right() + 20)

        def line(text, size, weight, role, y, h, align=Qt.AlignmentFlag.AlignLeft, indent=0):
            f = theme.font(size, weight)
            p.setFont(f)
            p.setPen(theme.color(role))
            p.drawText(QRectF(left + indent, y, room - indent, h), Qt.AlignmentFlag.AlignVCenter | align,
                       QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, int(room - indent)))
        normal, bold = QFont.Weight.Normal, QFont.Weight.DemiBold
        line(self._head, 13, normal, "text", art.top() - 3, 18)
        line(self._title, 23, bold, "text", art.top() + 19, 30)
        line(self._sub, 14, normal, "text", art.top() + 49, 20)

        line(self._left, 13, normal, "text", art.bottom() - 19, 20, indent=24 if self._busy else 0)
        line(self._right, 13, normal, "text", art.bottom() - 19, 20, Qt.AlignmentFlag.AlignRight)
        p.end()


class Finale(QWidget):
    """Covers fan out behind the thumbs-up man."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(186)
        self.setMinimumWidth(330)
        self._covers = []
        self._t = 1.0
        self._spark = 1.0

    def play(self):
        self._t = self._spark = 0.0
        animate(self, 0.0, 1.0, self._fan, 800, QEasingCurve.Type.OutBack)
        animate(self, 0.0, 1.0, self._sparks, 1300)

    def set_covers(self, covers):
        self._covers = covers[:5]
        self.update()

    def _fan(self, t):
        self._t = t
        self.update()

    def _sparks(self, t):
        self._spark = t
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        n, size = len(self._covers), 92
        base = QPointF(self.width() / 2, 252)
        for i, pm in enumerate(self._covers):
            angle = (i - (n - 1) / 2) * 17 * self._t
            p.save()
            p.translate(base)
            p.rotate(angle)
            card = QRectF(-size / 2, -238, size, size)
            p.setClipPath(_clip(card, 7))
            p.fillRect(card, theme.color("raised"))
            if pm:
                square(p, pm, card)
            p.setClipping(False)
            p.setPen(QPen(theme.color("panel"), 2))
            p.drawRoundedRect(card, 7, 7)
            p.restore()
        # A disc of panel colour keeps the line drawing readable in front of the covers.
        spot = QRectF(self.width() / 2 - 58, 62, 116, 116)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.color("panel"))
        p.drawEllipse(spot.adjusted(-5, -5, 5, 5))
        p.setBrush(theme.color("accent"))
        p.drawEllipse(spot)
        clip = QPainterPath()
        clip.addEllipse(spot)
        p.save()
        p.setClipPath(clip)
        theme.salt(p, spot.adjusted(10, 13, -10, -7), theme.color("on_accent"))
        p.restore()
        if 0 < self._spark < 1:      # a short burst around him
            p.setPen(QPen(theme.color("accent", round(255 * (1 - self._spark))), 3,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.translate(spot.center())
            for k in range(14):
                p.save()
                p.rotate(k * 360 / 14)
                r = 68 + 34 * self._spark
                p.drawLine(QPointF(0, -r), QPointF(0, -r - 11 * (1 - self._spark)))
                p.restore()
