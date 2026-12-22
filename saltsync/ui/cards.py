"""Synced playlists as cover cards, and the prompt that offers their new songs."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QPushButton, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import theme
from .motion import comet, motion, square
from .widgets import Elided, label


class Cover(QWidget):
    """Four covers from the playlist, or one. Turns while the playlist is being checked."""

    clicked = Signal()

    def __init__(self, image):
        super().__init__()
        self._image, self._urls = image, []
        self._badge, self._busy, self._phase = "", False, 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._move)

    def set(self, urls, badge, busy):
        self._urls, self._badge = urls, badge
        if busy != self._busy:
            self._busy = busy
            self._timer.start() if busy and motion.on else self._timer.stop()
        self.update()

    def _move(self):
        self._phase = (self._phase + .024) % 1
        self.update()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return width

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(box, 9, 9)
        p.setClipPath(path)
        p.fillRect(box, theme.color("raised"))
        half = box.width() / 2
        spots = [QRectF(x * half, y * half, half + .5, half + .5) for y in (0, 1) for x in (0, 1)] \
            if len(self._urls) >= 4 else [box]
        if not self._urls:
            theme.salt(p, box.adjusted(half * .5, half * .5, -half * .5, -half * .5), theme.color("soft"))
        for spot, url in zip(spots, self._urls):
            pm = self._image(url)
            if pm and not pm.isNull():
                square(p, pm, spot)
        if self._busy:
            p.fillRect(box, theme.color("base", 165))
            c = box.center()
            comet(p, QRectF(c.x() - 24, c.y() - 24, 48, 48), self._phase, 5, 160)
        elif self._badge:
            f = theme.font(13, QFont.Weight.DemiBold)
            w = QFontMetrics(f).horizontalAdvance(self._badge) + 20
            pill = QRectF(box.right() - w - 9, 9, w, 26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("accent"))
            p.drawRoundedRect(pill, 13, 13)
            p.setPen(theme.color("on_accent"))
            p.setFont(f)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, self._badge)


class Card(QWidget):
    def __init__(self, image, open_, sync, menu):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        self.cover = Cover(image)
        self.cover.clicked.connect(open_)
        self.title, self.sub, self.state = Elided("heading"), Elided("small"), Elided("small")
        v.addWidget(self.cover)
        v.addSpacing(7)
        for w in (self.title, self.sub, self.state):
            v.addWidget(w)
        v.addSpacing(5)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.sync = QPushButton("Sync")
        self.sync.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync.clicked.connect(lambda: sync())
        self.more = QToolButton()
        self.more.setIconSize(QSize(20, 20))
        self.more.setAccessibleName("More actions for this playlist")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setMenu(menu)
        row.addWidget(self.sync, 1)
        row.addWidget(self.more)
        v.addLayout(row)

    def restyle(self):
        self.more.setIcon(theme.icon("more"))


class Grid(QWidget):
    """Cards in as many columns as fit."""

    BEST, GAP = 208, 20

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self._cards: list[Card] = []

    def set(self, cards):
        self._cards = cards
        for card in cards:
            card.setParent(self)
            card.show()
        self.arrange()

    def resizeEvent(self, event):
        self.arrange()
        super().resizeEvent(event)

    def arrange(self):
        room = self.width() - 40
        columns = max(2, (room + self.GAP) // (self.BEST + self.GAP))
        width = (room - (columns - 1) * self.GAP) // columns
        y, tallest = 20, 0
        for i, card in enumerate(self._cards):
            if i and i % columns == 0:
                y += tallest + 26
                tallest = 0
            card.cover.setFixedHeight(width)
            height = card.sizeHint().height()
            card.setGeometry(20 + (i % columns) * (width + self.GAP), y, width, height)
            tallest = max(tallest, height)
        self.setMinimumHeight(y + tallest + 20)


class SyncDialog(QDialog):
    """New songs, grouped by playlist, each with a tick box."""

    def __init__(self, found, length_text, size_of, parent=None):
        """`found` is a list of (overview, plan). `size_of(chosen)` gives a size in words."""
        super().__init__(parent)
        self._found, self._size_of = found, size_of
        self.setWindowTitle("New songs")
        self.resize(560, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(12)
        total = sum(len(plan.new) for _, plan in found)
        where = f"in {found[0][0].title}" if len(found) == 1 else f"in {len(found)} playlists"
        v.addWidget(label(f"{total:,} new {'song' if total == 1 else 'songs'}", "title"))
        v.addWidget(label(where, "soft", wrap=True))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setRootIsDecorated(len(found) > 1)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, self.tree.header().ResizeMode.ResizeToContents)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
        self._rows = []
        for number, (overview, plan) in enumerate(found):
            parent_item = self.tree
            if len(found) > 1:
                parent_item = QTreeWidgetItem(self.tree, [overview.title, f"{len(plan.new):,} new"])
                parent_item.setFlags(flags | Qt.ItemFlag.ItemIsAutoTristate)
                f = theme.font(14, QFont.Weight.DemiBold)
                parent_item.setFont(0, f)
            for entry in plan.new:
                name = " - ".join(x for x in (entry.artist, entry.title or "Unavailable video") if x)
                row = QTreeWidgetItem(parent_item, [name, length_text(entry.duration)])
                row.setFlags(flags)
                row.setCheckState(0, Qt.CheckState.Checked)
                self._rows.append((number, entry, row))
        self.tree.expandAll()
        self.tree.itemChanged.connect(lambda *_: self._count())
        v.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        self.size = label("", "soft")
        later = QPushButton("Not now")
        later.clicked.connect(self.reject)
        self.get = QPushButton()
        self.get.setObjectName("primary")
        self.get.setDefault(True)
        self.get.clicked.connect(self.accept)
        foot.addWidget(self.size, 1)
        foot.addWidget(later)
        foot.addWidget(self.get)
        v.addLayout(foot)
        self._count()

    def chosen(self):
        """[(overview, plan, entries)] for what is ticked."""
        out = []
        for number, (overview, plan) in enumerate(self._found):
            picked = [e for n, e, row in self._rows
                      if n == number and row.checkState(0) == Qt.CheckState.Checked]
            if picked:
                out.append((overview, plan, picked))
        return out

    def _count(self):
        chosen = self.chosen()
        n = sum(len(e) for *_, e in chosen)
        self.get.setText(f"Download {n:,} {'song' if n == 1 else 'songs'}")
        self.get.setEnabled(n > 0)
        self.size.setText(self._size_of(chosen) if n else "")
