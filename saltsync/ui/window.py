"""The main window."""

from __future__ import annotations

import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFrame,
                               QHBoxLayout, QLineEdit, QListView, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QScrollArea, QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

from .. import APP_NAME, FULL_NAME, jobs, library, links
from ..desktop import pick_folder
from ..youtube import Overview
from . import theme
from .cards import Card, Grid, SyncDialog
from .motion import motion
from .settings import SettingsDialog
from .stage import Finale, Stage
from .widgets import (BAD, HAVE, NEW, NOW, OFF, OK, Backdrop, Elided, Hero, Key, Loader, Ring,
                      RowPainter, Rows, Salt, label)


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def length_text(seconds: int | None) -> str:
    if not seconds:
        return ""
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{sec:02}" if hours else f"{minutes}:{sec:02}"


def long_length(seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    hours, minutes = divmod(minutes, 60)
    return " ".join(p for p in (f"{hours} hr" if hours else "", f"{minutes} min" if minutes else "") if p)


def size_text(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB"


def ago(when: float | None) -> str:
    if not when:
        return "never synced"
    days = int((time.time() - when) // 86400)
    minutes = int((time.time() - when) // 60)
    if minutes < 2:
        return "synced just now"
    if minutes < 60:
        return f"synced {minutes} min ago"
    if days < 1:
        return f"synced {plural(minutes // 60, 'hour')} ago"
    return "synced yesterday" if days == 1 else f"synced {plural(days, 'day')} ago"


def button(text, slot, name="", tip="") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setToolTip(tip)
    b.clicked.connect(lambda: slot())
    return b


def open_folder(path):
    path = Path(path)
    while not path.is_dir() and path != path.parent:
        path = path.parent
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class Segments(QFrame):
    """Two or more choices, one of them on."""

    def __init__(self, choices, changed):
        super().__init__()
        self.setObjectName("panel")
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self._group = QButtonGroup(self)
        self._buttons = {}
        for key, text in choices:
            b = QPushButton(text)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: changed(k))
            self._group.addButton(b)
            self._buttons[key] = b
            row.addWidget(b)

    def choose(self, key):
        self._buttons[key].setChecked(True)


class Window(QMainWindow):
    def __init__(self, core):
        super().__init__()
        self.core, self.store = core, core.store
        self.mode = "audio"
        self.overview: Overview | None = None
        self.plan = None
        self.folder: Path | None = None
        self._scan_number = 0
        self._link: links.Link | None = None     # what the box points to
        self._playlist_link = None
        self._glance_cover = None
        self._problems: dict[str, str] = {}
        self._cards: dict[str, Card] = {}
        self._staged: jobs.Job | None = None
        self._finishes = deque(maxlen=9)      # when recent songs finished, for the time left
        self._recent: list[jobs.Job] = []     # finished since the last time the queue was empty
        motion.on = bool(self.store.get("motion"))

        self.setWindowTitle(FULL_NAME)
        self.setWindowIcon(theme.app_icon())
        self.setMinimumSize(1080, 660)
        self.resize(1240, 820)
        self._build()
        self._connect()
        self.apply_theme()
        self.show_page("empty")
        self.refresh_queue()
        self.refresh_library()
        self.show_tab("saved" if self._cards else "queue")
        self.link.setFocus()

    # ---------------------------------------------------------- building
    def _build(self):
        root = self.backdrop = Backdrop()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 16, 24, 22)
        outer.setSpacing(16)

        head = QHBoxLayout()
        head.setSpacing(12)
        logo = label()
        logo.setPixmap(theme.app_icon().pixmap(QSize(44, 44), self.devicePixelRatioF()))
        head.addWidget(logo)
        head.addWidget(label(APP_NAME, "brand"))
        head.addWidget(label("IHaveSalt's YT Downloader", "soft"))
        head.addStretch()
        self.theme_button = QToolButton()
        self.theme_button.setToolTip("Change theme")
        self.theme_button.setAccessibleName("Change theme")
        self.theme_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu, group = QMenu(self), QActionGroup(self)
        for key, t in theme.THEMES.items():
            action = QAction(t.name, menu, checkable=True)
            action.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            action.setData(key)
            group.addAction(action)
            menu.addAction(action)
        self.theme_menu = menu
        self.theme_button.setMenu(menu)
        self.settings_button = QToolButton()
        self.settings_button.setToolTip("Settings")
        self.settings_button.setAccessibleName("Settings")
        self.settings_button.clicked.connect(self.open_settings)
        head.addWidget(self.theme_button)
        head.addWidget(self.settings_button)
        outer.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.link = QLineEdit()
        self.link.setObjectName("link")
        self.link.setPlaceholderText("Paste a YouTube link: a song, a video or a playlist")
        self.link.setAccessibleName("YouTube link")
        self.link.setClearButtonEnabled(True)
        self.link.setFixedHeight(48)
        self.segments = Segments((("audio", "Music"), ("video", "Video")), self.set_mode)
        self.segments.choose("audio")
        row.addWidget(self.link, 1)
        row.addWidget(self.segments)
        outer.addLayout(row)
        self.loader = Loader()
        outer.addSpacing(-10)
        outer.addWidget(self.loader)
        outer.addSpacing(-9)

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._build_overview())
        body.addWidget(self._build_right(), 1)
        outer.addLayout(body, 1)

    def _build_overview(self):
        panel = self.hero = Hero()
        panel.setFixedWidth(372)
        self.pages = QStackedWidget(panel)
        box = QVBoxLayout(panel)
        box.setContentsMargins(1, 1, 1, 1)
        box.addWidget(self.pages)
        self._page = {}

        # nothing pasted yet, or a problem: one page, two texts
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(34, 20, 34, 20)
        v.addStretch()
        self.message_salt = Salt(190)
        v.addWidget(self.message_salt, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(14)
        self.message_title = label("", "title", wrap=True)
        self.message_text = label("", "soft", wrap=True)
        for w in (self.message_title, self.message_text):
            w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            v.addWidget(w)
        v.addSpacing(8)
        self.message_retry = button("Try again", self.read_link)
        v.addWidget(self.message_retry, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addStretch()
        self._page["message"] = self.pages.addWidget(page)

        page = QWidget()                     # a link is being read
        v = QVBoxLayout(page)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(5)
        self.wait_ring = Ring(248)
        v.addWidget(self.wait_ring, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(6)
        self.wait_title, self.wait_owner = Elided("title"), Elided("soft")
        v.addWidget(self.wait_title)
        v.addWidget(self.wait_owner)
        v.addStretch()
        self._page["reading"] = self.pages.addWidget(page)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(22, 18, 22, 18)
        v.setSpacing(5)
        self.ring = Ring(248)
        v.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(6)
        self.title = Elided("title")
        self.owner = Elided("soft")
        self.facts = label("", "soft", wrap=True)
        self.note = label("", "warn", wrap=True)
        for w in (self.title, self.owner, self.facts, self.note):
            v.addWidget(w)
        self.other_link = button("Open the whole playlist instead", self.open_playlist_link, "text")
        v.addWidget(self.other_link)
        v.addSpacing(6)
        self.keys = {}
        for key, state in (("new", NEW), ("have", HAVE), ("done", OK), ("bad", BAD),
                           ("deleted", OFF), ("skipped", OFF)):
            holder = QWidget()
            h = QHBoxLayout(holder)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(8)
            text = label("")
            link = button("", lambda k=key: self.key_action(k), "text")
            h.addWidget(Key(state))
            h.addWidget(text)
            h.addStretch()
            h.addWidget(link)
            self.keys[key] = (holder, text, link)
            v.addWidget(holder)
        v.addSpacing(6)

        self.videos_row = QWidget()
        h = QHBoxLayout(self.videos_row)
        h.setContentsMargins(0, 0, 0, 0)
        self.videos_label = label("", "soft")
        h.addWidget(self.videos_label, 1)
        self.videos_choice = QComboBox()
        self.videos_choice.setAccessibleName("What to do with videos in this playlist")
        for key, text in (("audio", "Sound only"), ("video", "Keep as video"), ("skip", "Skip")):
            self.videos_choice.addItem(text, key)
        self.videos_choice.currentIndexChanged.connect(lambda _: self.replan())
        h.addWidget(self.videos_choice)
        v.addWidget(self.videos_row)

        row = QHBoxLayout()
        self.folder_text = Elided("soft", Qt.TextElideMode.ElideMiddle)
        self.folder_button = button("Change", self.choose_folder, tip="Choose where to save")
        row.addWidget(self.folder_text, 1)
        row.addWidget(self.folder_button)
        v.addLayout(row)
        v.addStretch()
        scroll.setWidget(page)

        ready = QWidget()
        rv = QVBoxLayout(ready)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        rv.addWidget(scroll, 1)
        foot = QVBoxLayout()
        foot.setContentsMargins(22, 8, 22, 20)
        self.go = button("Download", self.download, "primary")
        foot.addWidget(self.go)
        rv.addLayout(foot)
        self._page["ready"] = self.pages.addWidget(ready)
        return panel

    def _build_right(self):
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(1, 1, 1, 8)
        box.setSpacing(0)

        tabs = QHBoxLayout()
        tabs.setContentsMargins(20, 0, 14, 0)
        tabs.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.tabs = {}
        self.right = QStackedWidget()
        for i, (key, text) in enumerate((("queue", "Queue"), ("saved", "Synced playlists"),
                                         ("history", "History"))):
            b = QPushButton(text)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.show_tab(k))
            self.tab_group.addButton(b, i)
            self.tabs[key] = b
            tabs.addWidget(b)
        tabs.addStretch()
        self.pause_button = button("Pause", self.toggle_pause)
        self.retry_button = button("Retry failed", self.core_retry)
        self.queue_menu_button = QToolButton()
        self.queue_menu_button.setAccessibleName("More queue actions")
        self.queue_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        queue_menu = QMenu(self)
        self.cancel_all = queue_menu.addAction("Cancel everything", self.core.queue.cancel)
        self.clear_done = queue_menu.addAction("Clear finished", self.clear_finished)
        self.queue_menu_button.setMenu(queue_menu)
        self.sync_all_button = button("Sync all", self.sync_all)
        for w in (self.retry_button, self.pause_button, self.queue_menu_button, self.sync_all_button):
            tabs.addWidget(w)
        box.addLayout(tabs)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        box.addWidget(rule)

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        h = QHBoxLayout(self.banner)
        h.setContentsMargins(20, 10, 14, 10)
        self.banner_text = label("", wrap=True)
        self.banner_button = button("Continue now", self.core.queue.resume)
        h.addWidget(self.banner_text, 1)
        h.addWidget(self.banner_button)
        self.banner.hide()
        box.addWidget(self.banner)
        box.addWidget(self.right, 1)

        self.queue_rows = Rows(self.describe_job)
        self.queue_view = self._list(self.queue_rows, self.job_menu)
        self.queue_view.doubleClicked.connect(
            lambda i: open_folder(i.data(Qt.ItemDataRole.UserRole).folder))
        self.queue_empty, *_ = self._empty(
            "Nothing in the queue", "Songs show up here while they download.")
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.stage = Stage()
        self.stage.hide()
        v.addWidget(self.stage)
        v.addWidget(self._build_finale())
        v.addWidget(self.queue_view, 1)
        self.right.addWidget(self._pair(self.queue_empty, page))

        self.grid = Grid()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.grid)
        self.saved_empty, *_ = self._empty(
            "No synced playlists yet", "Download a playlist once and it's saved here. "
            "After that, one click gets the songs you've added since.")
        self.right.addWidget(self._pair(self.saved_empty, scroll))

        self.history_rows = Rows(self.describe_history)
        self.history_view = self._list(self.history_rows, self.history_menu)
        self.history_view.doubleClicked.connect(
            lambda i: open_folder(i.data(Qt.ItemDataRole.UserRole)["folder"]))
        self.history_empty, *_ = self._empty("No downloads yet", "Everything you download is listed here.")
        self.right.addWidget(self._pair(self.history_empty, self.history_view))
        return panel

    def _build_finale(self):
        box = self.finale_box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(20, 14, 20, 12)
        v.setSpacing(4)
        self.finale = Finale()
        self.finale_title, self.finale_text = label("", "title"), label("", "soft", wrap=True)
        v.addWidget(self.finale)
        v.addSpacing(6)
        for w in (self.finale_title, self.finale_text):
            w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            v.addWidget(w)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        row.addWidget(button("Open folder", lambda: self._recent and open_folder(self._recent[-1].folder)))
        row.addWidget(button("Clear list", self.clear_finished))
        row.addStretch()
        v.addSpacing(6)
        v.addLayout(row)
        box.hide()
        return box

    def clear_finished(self):
        self.finale_box.hide()
        self._recent = []
        self.core.queue.clear_finished()

    def _list(self, model, menu):
        view = QListView()
        view.setModel(model)
        view.setItemDelegate(RowPainter(self.core.image, view))
        view.setUniformItemSizes(True)
        view.setMouseTracking(True)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        view.customContextMenuRequested.connect(lambda at: menu(view, at))
        return view

    def _empty(self, title, text):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addStretch()
        heading, line = label(title, "heading"), label(text, "soft", wrap=True)
        line.setMaximumWidth(380)
        line.setMinimumWidth(320)
        for w in (heading, line):
            w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            v.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addStretch()
        return page, heading, line

    @staticmethod
    def _pair(empty, full):
        stack = QStackedWidget()
        stack.addWidget(empty)
        stack.addWidget(full)
        return stack

    def _connect(self):
        self._typing = QTimer(self, singleShot=True, interval=350)
        self._typing.timeout.connect(self.read_link_quietly)
        self.link.textChanged.connect(lambda _: self._typing.start())
        self.link.returnPressed.connect(self.read_link)
        self._tick = QTimer(self, interval=1000)
        self._tick.timeout.connect(self.refresh_banner)
        self._tick.start()
        # Many songs can finish close together, so these refresh in batches.
        self._library_timer = QTimer(self, singleShot=True, interval=250)
        self._library_timer.timeout.connect(self.refresh_library)
        c = self.core
        c.scanned.connect(self.on_scanned)
        c.scan_failed.connect(self.on_scan_failed)
        c.queue_changed.connect(self.refresh_queue)
        c.job_changed.connect(self.on_job)
        c.state_changed.connect(self.refresh_queue)
        c.finished.connect(self.on_finished)
        c.library_changed.connect(self._library_timer.start)
        c.sync_changed.connect(self.on_sync)
        c.checked.connect(self.on_checked)
        c.glanced.connect(self.on_glance)
        c.image_ready.connect(self.on_image)
        theme.current.changed.connect(self.apply_theme)
        QShortcut(QKeySequence("Ctrl+L"), self, lambda: (self.link.setFocus(), self.link.selectAll()))
        QShortcut(QKeySequence("Ctrl+,"), self, self.open_settings)

    # ---------------------------------------------------------- theme
    def set_theme(self, key):
        self.store.set("theme", key)
        theme.current.use(key)

    def apply_theme(self):
        from PySide6.QtWidgets import QApplication

        QApplication.instance().setStyleSheet(theme.style())
        self.theme_button.setIcon(theme.icon("theme"))
        self.settings_button.setIcon(theme.icon("settings"))
        self.queue_menu_button.setIcon(theme.icon("more"))
        for b in (self.theme_button, self.settings_button, self.queue_menu_button):
            b.setIconSize(QSize(20, 20))
        for card in self._cards.values():
            card.restyle()
        for action in self.theme_menu.actions():
            action.setChecked(action.data() == theme.current.key)
        for w in self.findChildren(QWidget):
            w.update()

    def open_settings(self):
        SettingsDialog(self.core, self).exec()
        self.replan()

    # ---------------------------------------------------------- the link
    def show_page(self, state, title="", text=""):
        self.loader.run(state == "reading")
        self.wait_ring.load(state == "reading")
        if state in ("ready", "reading"):
            self.pages.setCurrentIndex(self._page[state])
            return
        self.hero.set_cover(None)
        if state == "empty":
            title, text = "Paste a link to start", \
                "Songs, videos, albums and whole playlists all work. " \
                "You'll see what's in it before anything downloads."
        self.message_title.setText(title)
        self.message_text.setText(text)
        self.message_retry.setVisible(state == "error")
        self.message_salt.setVisible(state == "empty")     # no thumbs up for bad news
        self.pages.setCurrentIndex(self._page["message"])

    def read_link_quietly(self):
        """While typing or pasting. What is shown must always belong to the link in the box."""
        text = self.link.text().strip()
        if not text:
            self._forget_link()
            self.show_page("empty")
            return
        try:
            link = links.parse(text)
        except links.LinkError as error:
            # Half-typed is no reason to complain, but an old video must not stay on show.
            if self._link is not None:
                self._forget_link()
                self.show_page("changed", "Not a full link yet", str(error))
            return
        if link != self._link:      # tracking tags such as ?si= don't make it a different link
            self.read_link()

    def _forget_link(self):
        self._link = self._playlist_link = self.overview = self.plan = None
        self._scan_number = -1      # an answer already on its way is no longer wanted
        self.core.drop_scan()

    def read_link(self):
        self._typing.stop()
        text = self.link.text().strip()
        try:
            link = self._link = links.parse(text)
        except links.LinkError as error:
            self._forget_link()
            self.show_page("error", "Can't use that link", str(error))
            self.message_retry.hide()
            return
        self._playlist_link = links.Link("playlist", link.playlist_id, link.music) \
            if link.kind == "single" and link.playlist_id else None
        self.read(link)

    def read(self, link):
        self.overview = None
        many = link.kind != "single"
        self._glance_cover = None
        self.hero.set_cover(None)
        self.wait_ring.set_cover(None)
        self.wait_title.setText("Reading the playlist" if many else "Reading the link")
        self.wait_owner.setText("Getting the list of songs" if many else "")
        self.show_page("reading")
        self._scan_number = self.core.scan(link)

    def on_glance(self, number, title, owner, cover):
        """The name and cover arrive well before the full list does."""
        if number == self._scan_number and self.overview is None and title and self.loader.active:
            self.wait_title.setText(title)
            self.wait_owner.setText("Getting the list of songs" if "list=" in self.link.text()
                                    and not self._playlist_link else owner)
            self._glance_cover = cover
            self._show_glance_cover()

    def _show_glance_cover(self):
        pixmap = self.core.image(self._glance_cover)
        if pixmap:
            self.wait_ring.set_cover(pixmap)
            self.hero.set_cover(pixmap)
            self.backdrop.shine(pixmap)

    def open_playlist_link(self):
        if self._playlist_link:
            link, self._playlist_link = self._playlist_link, None
            self.read(link)

    def on_scan_failed(self, number, message):
        if number == self._scan_number:
            self.show_page("error", "Couldn't read that link", message)

    def on_scanned(self, number, overview):
        if number != self._scan_number:
            return
        self.overview, self.folder = overview, None
        # Pick the likely choice. It can be changed before downloading.
        known = {m: self.store.playlist(library.memory_id(overview.link.id, m))
                 for m in ("audio", "video")}
        if known["audio"] or known["video"]:
            self.mode = "audio" if known["audio"] else "video"
        elif overview.link.music:
            self.mode = "audio"
        else:
            songs = sum(e.kind == "song" for e in overview.entries)
            self.mode = "audio" if songs * 2 >= len(overview.entries) else "video"
        self.segments.choose(self.mode)
        saved = known[self.mode]
        videos = (saved or {}).get("options", {}).get("videos") or self.store.get("playlist_videos")
        self.videos_choice.blockSignals(True)
        self.videos_choice.setCurrentIndex(max(0, self.videos_choice.findData(videos)))
        self.videos_choice.blockSignals(False)
        self.show_page("ready")
        self.replan()
        self.ring.load(True)       # then let the finished ring sweep in
        self.ring.load(False)
        self.refresh_ring()

    def set_mode(self, mode):
        self.mode = mode
        self.segments.choose(mode)
        self.folder = None
        self.replan()

    def videos_setting(self):
        return self.videos_choice.currentData() or "audio"

    def replan(self):
        """Work out what is new, and redraw the overview."""
        view = self.overview
        if not view:
            return
        folder = self.folder or library.suggested_folder(self.store, view, self.mode)
        plan = self.plan = library.make_plan(self.store, view, self.mode, folder, self.videos_setting())
        settings = self.core.queue.settings()
        many = view.is_playlist

        self.title.setText(view.title)
        self.owner.setText(view.owner)
        self.owner.setVisible(bool(view.owner))
        only = view.entries[0]
        size = size_text(library.estimate(plan.new or view.entries, self.mode, settings,
                                          self.videos_setting()))
        if many:
            clips = sum(e.kind == "video" for e in view.entries)
            songs = len(view.entries) - clips
            facts = " and ".join(plural(n, word) for n, word in ((songs, "song"), (clips, "video")) if n)
            if view.duration:
                facts += f", {long_length(view.duration)}"
            if plan.new:
                facts += f". About {size} to download"
        else:
            facts = ", ".join(p for p in (only.album if only.album != only.title else "",
                                          length_text(only.duration), f"about {size}") if p)
        self.facts.setText(facts + ("." if many else ""))
        note = view.note
        if plan.folder_missing:
            note = "The folder for this playlist is gone. Reconnect the drive, or use Change to " \
                   "show where it is now."
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.other_link.setVisible(not many and self._playlist_link is not None)

        videos = sum(e.kind == "video" for e in view.entries)
        self.videos_row.setVisible(many and self.mode == "audio" and 0 < videos)
        self.videos_label.setText(f"{plural(videos, 'video')} in this playlist")
        self.folder_text.setText(str(folder).replace(str(Path.home()), "~", 1))
        self._show_cover()
        self.refresh_ring()

    def _show_cover(self):
        # Until the sharp cover arrives, keep the one shown while reading.
        pixmap = self.core.image(self.overview.cover) or self.core.image(self._glance_cover)
        if pixmap:
            self.ring.set_cover(pixmap)
            self.hero.set_cover(pixmap)
            if not self.stage.isVisibleTo(self):
                self.backdrop.shine(pixmap)
        else:
            self.ring.set_cover(None)

    def refresh_ring(self):
        """Ticks, the key under them, and the main button."""
        view, plan = self.overview, self.plan
        if not view or not plan:
            return
        state = {}
        for group, tick in ((plan.new, NEW), (plan.have, HAVE), (plan.deleted, OFF),
                            (plan.skipped, OFF), (plan.waiting, BAD)):
            state.update((e.id, tick) for e in group)
        live = {j.entry.id: j for j in self.core.queue.jobs if j.pid == plan.pid}
        waiting = 0
        for vid, job in live.items():
            if vid not in state:
                continue
            if job.state == jobs.DONE:
                state[vid] = OK
            elif job.state == jobs.FAILED:
                state[vid] = BAD
            elif job.state in jobs.ACTIVE:
                state[vid] = NOW
            waiting += job.state in (jobs.WAITING, *jobs.ACTIVE)
        ticks = [state.get(e.id, NEW) for e in view.entries]
        count = {k: ticks.count(k) for k in range(6)}
        new = [e for e in plan.new if state.get(e.id) == NEW and
               (e.id not in live or live[e.id].state == jobs.CANCELLED)]
        # Failures that aren't final (a dropped connection, say) can simply be downloaded again.
        if not waiting:
            new += [e for e in plan.new if e.id in live and live[e.id].state == jobs.FAILED
                    and live[e.id].code not in jobs.FINAL]
        replaced = sum(e.swapped for e in new)
        swap = f", {replaced} from a replacement upload" if replaced else ""
        lines = {
            "new": (count[NEW] + count[NOW], f"{count[NEW] + count[NOW]:,} to download{swap}", ""),
            "have": (count[HAVE], f"{count[HAVE]:,} already here", ""),
            "done": (count[OK], f"{count[OK]:,} downloaded", ""),
            "bad": (count[BAD], f"{count[BAD]:,} couldn't be downloaded",
                    "Try again" if plan.waiting else ""),
            "deleted": (len(plan.deleted), f"{len(plan.deleted):,} you deleted", "Get them again"),
            "skipped": (len(plan.skipped), f"{plural(len(plan.skipped), 'video')} skipped", ""),
        }
        if not view.is_playlist:
            lines["new"] = (0, "", "")
            lines["have"] = (len(plan.have), "Already downloaded", "")
            lines["deleted"] = (len(plan.deleted), "Downloaded before, then deleted", "")
            lines["done"] = (count[OK], "Downloaded", "")
            lines["bad"] = (count[BAD], "Couldn't be downloaded", "")
        for key, (n, text, action) in lines.items():
            holder, words, link = self.keys[key]
            holder.setVisible(bool(n))
            words.setText(text)
            link.setText(action)
            link.setVisible(bool(action))
        self.ring.set_ticks(ticks, ", ".join(t for n, t, _ in lines.values() if n))

        noun = "song" if self.mode == "audio" else "video"
        self._todo = [] if plan.folder_missing else new
        if plan.folder_missing:
            text, on = "Folder not found", False
        elif not view.is_playlist:
            again = plan.have + plan.deleted
            text = "Downloading" if waiting else "Download" if not again and not count[OK] \
                else "Download again"
            on = not waiting
            self._todo = view.entries
        elif new:
            if any(library.mode_of(e, self.mode, self.videos_setting()) != self.mode for e in new):
                noun = "item"
            word = "Download" if len(new) == len(view.entries) else "Download new"
            text = f"Download {plural(len(new), noun)}" if word == "Download" \
                else f"Download {len(new):,} new {noun}{'' if len(new) == 1 else 's'}"
            on = True
        elif waiting:
            text, on = f"{'Paused' if self.core.queue.paused else 'Downloading'}, {waiting:,} left", False
        else:
            text, on = "Up to date", False
        self.go.setText(text)
        self.go.setEnabled(on)

    def key_action(self, key):
        plan = self.plan
        entries = {"deleted": plan.deleted, "bad": plan.waiting}.get(key)
        if entries:
            self._start(entries)

    def choose_folder(self):
        view = self.overview
        start = self.folder or library.suggested_folder(self.store, view, self.mode)
        missing = self.plan.folder_missing
        title = "Where is this playlist's folder now?" if missing else "Choose where to save"
        chosen = pick_folder(self, title, str(start))
        if not chosen or self.overview is not view:
            return
        chosen = Path(chosen)
        pid = self.plan.pid
        if not view.is_playlist:
            self.folder = chosen
        elif self.store.playlist(pid):
            if not missing and not self._confirm_move(chosen):
                return
            self.store.set_folder(pid, chosen)
            self.folder = None
        else:
            # A new playlist gets its own folder inside the chosen one.
            name = Path(start).name
            self.folder = chosen if chosen.name == name else chosen / name
        self.replan()
        self.refresh_library()

    def _confirm_close(self, count):
        box = QMessageBox(self)
        box.setWindowTitle("Close SaltSync")
        box.setText(f"{plural(count, 'download')} not finished")
        box.setInformativeText("If you close now, you'll need to paste "
                               f"{'its link' if count == 1 else 'their links'} again.")
        leave = box.addButton("Close anyway", QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton("Keep downloading", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.setEscapeButton(stay)
        box.exec()
        return box.clickedButton() is leave

    def _confirm_move(self, chosen):
        box = QMessageBox(self)
        box.setWindowTitle("Use a different folder")
        box.setText("Use this folder from now on?")
        box.setInformativeText(
            f"{chosen}\n\nSaltSync won't move your files. If you've already moved them there, "
            "carry on. If not, songs left in the old folder will count as deleted.")
        use = box.addButton("Use this folder", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is use

    def download(self):
        if self.overview and self._todo:
            self._start(self._todo)

    def _start(self, entries):
        free = _free_space(self.plan.folder)
        need = library.estimate(entries, self.mode, self.core.queue.settings(), self.videos_setting())
        if free is not None and need > free:
            QMessageBox.warning(self, "Not enough space",
                                f"This needs about {size_text(need)}, and the drive has "
                                f"{size_text(free)} free. Choose another folder or free some space.")
            return
        try:
            self.plan.folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            QMessageBox.warning(self, "Can't use that folder",
                                f"SaltSync can't write to {self.plan.folder}. Choose another folder.")
            return
        self.core.start(self.overview, self.plan, self.mode, self.videos_setting(), entries)
        self.show_tab("queue")

    # ---------------------------------------------------------- queue
    def show_tab(self, key):
        self.tabs[key].setChecked(True)
        self.right.setCurrentIndex(list(self.tabs).index(key))
        self._tab_buttons()

    def _tab_buttons(self):
        c = self.core.queue.counts()
        busy, tab = c["waiting"] + c["active"], self.right.currentIndex()
        self.pause_button.setVisible(tab == 0 and busy > 0)
        self.pause_button.setText("Resume" if self.core.queue.paused else "Pause")
        ended = {j.state for j in self.core.queue.jobs}
        self.retry_button.setVisible(tab == 0 and jobs.FAILED in ended)
        self.queue_menu_button.setVisible(tab == 0 and bool(self.core.queue.jobs))
        self.cancel_all.setEnabled(busy > 0)
        self.clear_done.setEnabled(bool(ended & {jobs.DONE, jobs.FAILED, jobs.CANCELLED}))
        self.sync_all_button.setVisible(tab == 1 and bool(self._cards))
        self.sync_all_button.setEnabled(not self.core.syncing)
        left = f"Queue ({busy:,})" if busy else "Queue"
        self.tabs["queue"].setText(left)

    def refresh_queue(self):
        self.refresh_stage()
        order = {jobs.FAILED: 2, jobs.WAITING: 1, jobs.DONE: 3, jobs.CANCELLED: 4}
        everything = list(self.core.queue.jobs)
        hidden = self._staged if self.stage.isVisibleTo(self) else None
        rows = sorted((j for j in everything if j is not hidden), key=lambda j: order.get(j.state, 0))
        self._set_rows(self.queue_view, rows)
        self.right.widget(0).setCurrentIndex(1 if everything else 0)
        if not self.tab_group.checkedButton():
            self.tabs["queue"].setChecked(True)
        self._tab_buttons()
        self.refresh_banner()
        self.refresh_ring()

    @staticmethod
    def _set_rows(view, items):
        """Replace a list's rows without losing the scroll position or selection."""
        at = view.verticalScrollBar().value()
        picked = [i.data(Qt.ItemDataRole.UserRole) for i in view.selectedIndexes()]
        view.model().set(items)
        for item in picked:
            index = view.model().find(item)
            if index is not None:
                view.selectionModel().select(index, QItemSelectionModel.SelectionFlag.Select)
        view.verticalScrollBar().setValue(at)

    def refresh_stage(self):
        """Keep the big display on one song, and don't blink in the pause between two."""
        q = self.core.queue
        active = [j for j in list(q.jobs) if j.state in jobs.ACTIVE]
        waiting = [j for j in list(q.jobs) if j.state == jobs.WAITING]
        if not active and not waiting:
            self.stage.hide()
            self._staged = None
            return
        if self._staged not in active:
            done = self._staged is not None and self._staged.state == jobs.DONE
            self._staged = active[0] if active else self._staged if done else waiting[0]
        self.finale_box.hide()
        job, e = self._staged, self._staged.entry
        between = job.state not in jobs.ACTIVE
        percent = 1.0 if job.state in (jobs.DONE, jobs.FINISHING) else job.percent
        self.stage.show()
        self.stage.show_song(f"{e.id}", e.title or "Unavailable video",
                             ", ".join(p for p in (e.artist, e.album if e.album != e.title else "") if p),
                             percent, q.paused or (between and job.state != jobs.DONE))
        self.stage.set_cover(self.core.image(e.cover))
        pixmap = self.core.image(e.cover)
        if pixmap:
            self.backdrop.shine(pixmap)
        counts = q.counts()
        finished = counts["done"] + counts["failed"]
        total = finished + counts["waiting"] + counts["active"]
        place = min(total, finished + 1)
        head = "Paused" if q.paused else f"Downloading {place:,} of {total:,}" if total > 1 else "Downloading"
        now = {jobs.STARTING: "Starting", jobs.FINISHING: "Adding cover and details",
               jobs.DONE: "Next song in a moment", jobs.WAITING: "Waiting"}.get(job.state)
        speed = sum(j.speed for j in active)
        if not now:
            now = f"{job.percent:.0%}" + (f" at {speed / 1e6:.1f} MB/s" if speed else "")
        if q.paused:
            now = f"Stopped at {job.percent:.0%}" if job.percent else ""
        self.stage.set_lines(head, now, "" if q.paused else self._time_left(total - finished),
                             busy=not q.paused and job.state in (jobs.STARTING, jobs.FINISHING))

    def _time_left(self, left):
        times = self._finishes
        if len(times) < 4 or left < 2 or self.core.queue.hold_reason:
            return ""
        return f"About {long_length(left * (times[-1] - times[0]) / (len(times) - 1))} left"

    def on_job(self, job):
        if job is self._staged and job.state == jobs.DOWNLOADING:
            self.ring.progress(job.percent)
        if job.state != getattr(job, "_shown", None):
            job._shown = job.state
            if job.state == jobs.DONE:
                self._finishes.append(time.time())
                self._recent = [j for j in self._recent if not j.old] + [job]
            self.refresh_queue()
        elif job is self._staged:
            self.refresh_stage()
        else:
            self.queue_rows.touch(job)

    def describe_job(self, job):
        e = job.entry
        role, status, sign, note = "soft", "Waiting", "waiting", ""
        if job.state in jobs.ACTIVE:
            speed = f", {job.speed / 1e6:.1f} MB/s" if job.speed else ""
            status = {jobs.STARTING: "Starting", jobs.FINISHING: "Adding details"}.get(
                job.state, f"{job.percent:.0%}{speed}")
            role, sign, note = "text", None, status
        elif job.state == jobs.DONE:
            status, sign = "Done, replacement used" if job.replaced else "Done", "done"
            note = "Replacement used" if job.replaced else ""
        elif job.state == jobs.FAILED:
            status, sign = "Failed", "failed"
        elif job.state == jobs.CANCELLED:
            status, sign, note = "Cancelled", "cancelled", "Cancelled"
        sub = ", ".join(p for p in (e.artist or "Unknown artist", length_text(e.duration)) if p)
        if job.mode == "video":
            sub += ", video"
        if job.state == jobs.FAILED:
            sub = job.error
        return {"title": e.title or "Unavailable video", "sub": sub, "status": status, "role": role,
                "mark": sign, "note": note,
                "cover": e.cover, "progress": job.percent if job.state in jobs.ACTIVE else None,
                "tip": f"{e.title}: {job.error}" if job.error else None}

    def _picked(self, view, at):
        index = view.indexAt(at)
        picked = [i.data(Qt.ItemDataRole.UserRole) for i in view.selectedIndexes()]
        here = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        return (picked if here is None or any(x is here for x in picked) else [here]) or []

    def job_menu(self, view, at):
        picked = self._picked(view, at)
        if not picked:
            return
        uids, menu = {j.uid for j in picked}, QMenu(self)
        queue = self.core.queue
        if any(j.state in (jobs.WAITING, *jobs.ACTIVE) for j in picked):
            menu.addAction("Cancel", lambda: queue.cancel(uids))
        if any(j.state in (jobs.FAILED, jobs.CANCELLED) for j in picked):
            menu.addAction("Try again", lambda: queue.retry(uids))
        if len(picked) == 1:
            menu.addAction("Open folder", lambda: open_folder(picked[0].folder))
            menu.addAction("Open on YouTube", lambda: _open_video(picked[0].entry.play_id))
        menu.exec(view.viewport().mapToGlobal(at))

    def core_retry(self):
        if self.core.queue.hold_reason in ("disk", "folder"):
            self.core.queue.resume()
        self.core.queue.retry()

    def toggle_pause(self):
        q = self.core.queue
        q.resume() if q.paused else q.pause()

    def refresh_banner(self):
        q = self.core.queue
        left = q.hold_until - time.time()
        busy = any(j.state in (jobs.WAITING, *jobs.ACTIVE) for j in q.jobs)
        clock = time.strftime("%H:%M", time.localtime(q.hold_until))
        action, text = "Continue now", ""
        if q.hold_reason == "blocked":
            text = "YouTube is still refusing downloads. Wait a few hours, or turn on browser " \
                   "cookies in Settings, then continue."
        elif q.hold_reason == "disk":
            text = "The disk is full. Free some space, then continue."
        elif q.hold_reason == "folder":
            text = "SaltSync can't write to that folder. Check the drive, then continue."
        elif q.paused and busy:
            text, action = "Paused. Half-finished songs carry on from where they stopped.", "Resume"
        elif busy and left > 0:
            text = {"limit": f"YouTube asked us to slow down. Carrying on by itself at {clock}.",
                    "pace": f"Taking a break to stay under YouTube's limit. Carrying on at {clock}.",
                    "offline": f"No connection to YouTube. Trying again in {int(left) + 1} seconds."
                    }.get(q.hold_reason, "")
        self.banner.setVisible(bool(text))
        if text:
            self.banner_text.setText(text)
            self.banner_button.setText(action)
            self.banner_button.setVisible(action != "Resume")     # the toolbar has that one

    def on_finished(self, counts):
        self._finishes.clear()
        self.replan()
        self.refresh_queue()
        self._recent = [j for j in self._recent if not j.old]
        done, failed = len(self._recent), counts["failed"]
        if not done:
            return
        noun = "video" if all(j.mode == "video" for j in self._recent) else "song"
        self.finale_title.setText(f"{plural(done, noun)} downloaded")
        swapped = sum(j.replaced for j in self._recent)
        parts = [f"{failed:,} couldn't be downloaded. The list says why." if failed else "",
                 f"{plural(swapped, 'replaced upload')} found." if swapped else ""]
        text = " ".join(p for p in parts if p)
        self.finale_text.setText(text)
        self.finale_text.setVisible(bool(text))
        urls = list(dict.fromkeys(j.entry.cover for j in self._recent if j.entry.cover))[-5:]
        self._finale_urls = urls
        self.finale.set_covers([self.core.image(u) for u in urls])
        self.finale_box.show()
        self.finale.play()

    # ---------------------------------------------------------- synced playlists
    def refresh_library(self):
        if self.core.closing:
            return
        saved = self.store.playlists()
        if [p["id"] for p in saved] != list(self._cards):
            for card in self._cards.values():
                card.setParent(None)
                card.deleteLater()
            self._cards = {p["id"]: self._card(p["id"]) for p in saved}
            self.grid.set(list(self._cards.values()))
        for p in saved:
            pid, card = p["id"], self._cards[p["id"]]
            items = [i for i in self.store.items(pid) if i["listed"]]
            left = sum(i["status"] == "new" for i in items)
            failed = sum(i["status"] == "failed" for i in items)
            busy = pid in self.core.syncing
            card.title.setText(p["title"] or "Playlist")
            when = ago(p["synced"])
            card.sub.setText(f"{plural(p['total'] or 0, 'video' if pid.endswith('#video') else 'song')}, {when}")
            running = any(j.pid == pid and j.state in (jobs.WAITING, *jobs.ACTIVE)
                          for j in self.core.queue.jobs)
            card.state.setText(
                "Checking for new songs" if busy else self._problems.get(pid) or
                (f"Downloading, {left:,} left" if running else f"{left:,} not downloaded yet" if left else
                 f"Up to date, {failed} unavailable" if failed else "Up to date"))
            card.cover.set([f"https://i.ytimg.com/vi/{i['play'] or i['video']}/mqdefault.jpg"
                            for i in items[:4]], f"{left:,} new" if left and not running else "", busy)
            card.sync.setEnabled(not busy)
        self.right.widget(1).setCurrentIndex(1 if saved else 0)
        history = self.store.history()
        stamp = [(h["playlist"], h["video"], h["done"]) for h in history]
        if stamp != getattr(self, "_history_stamp", None):
            self._history_stamp = stamp
            self._set_rows(self.history_view, history)
        self.right.widget(2).setCurrentIndex(1 if history else 0)
        self._tab_buttons()

    def _card(self, pid):
        menu = QMenu(self)
        menu.addAction("Show details", lambda: self.show_saved(pid))
        menu.addAction("Open folder", lambda: open_folder(self.store.playlist(pid)["folder"]))
        menu.addAction("Open on YouTube", lambda: QDesktopServices.openUrl(
            QUrl(links.Link("playlist", pid.split("#")[0]).url)))
        menu.addSeparator()
        menu.addAction("Stop syncing this playlist", lambda: self.forget(pid))
        card = Card(self.core.image, lambda: self.show_saved(pid), lambda: self.core.sync([pid]), menu)
        card.restyle()
        return card

    def show_saved(self, pid):
        self.link.setText(links.Link("playlist", pid.split("#")[0]).url)
        self.read_link()

    def sync_all(self):
        self.core.sync(list(self._cards))

    def on_sync(self, pid, problem):
        self._problems.pop(pid, None)
        if problem:
            self._problems[pid] = problem
        self.refresh_library()
        if pid not in self.core.syncing and self.overview and self.plan and self.plan.pid == pid:
            self.replan()

    def on_checked(self, found):
        """Everything has been checked: offer what is new."""
        if not found:
            return

        def size(chosen):
            need = sum(library.estimate(entries, *self._how(plan)) for _, plan, entries in chosen)
            return f"About {size_text(need)}"
        dialog = SyncDialog(found, length_text, size, self)
        if dialog.exec() == SyncDialog.DialogCode.Accepted:
            for overview, plan, entries in dialog.chosen():
                mode, _, videos = self._how(plan)
                self.core.start(overview, plan, mode, videos, entries)
            self.show_tab("queue")

    def _how(self, plan):
        saved = self.store.playlist(plan.pid) or {}
        mode = "video" if plan.pid.endswith("#video") else "audio"
        return mode, self.core.queue.settings(), saved.get("options", {}).get("videos", "audio")

    def forget(self, pid):
        box = QMessageBox(self)
        box.setWindowTitle("Stop syncing")
        box.setText("Stop syncing this playlist?")
        box.setInformativeText("Your downloaded files stay where they are.")
        yes = box.addButton("Stop syncing", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.core.queue.cancel({j.uid for j in self.core.queue.jobs if j.pid == pid})
            self.store.forget_playlist(pid)
            self._problems.pop(pid, None)
            self.refresh_library()
            self.replan()

    def offer_update(self, version):
        box = QMessageBox(self)
        box.setWindowTitle("Update available")
        box.setText(f"yt-dlp {version} is available.")
        box.setInformativeText("yt-dlp does the downloading. Keeping it current stops downloads "
                               "breaking when YouTube changes.")
        yes = box.addButton("Update", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.core.update_status.connect(self._update_done)
            self.core.check_update(install=True)

    def _update_done(self, state, detail):
        if state in ("installed", "error"):
            self.core.update_status.disconnect(self._update_done)
            text = f"yt-dlp {detail} is ready. Restart SaltSync to use it." if state == "installed" \
                else f"The update didn't work. {detail}"
            QMessageBox.information(self, "yt-dlp update", text)

    # ---------------------------------------------------------- history
    def describe_history(self, item):
        day = time.strftime("%d %b %Y", time.localtime(item["done"])).lstrip("0")
        where = item["playlist_title"] or "Single"
        return {"title": item["title"] or "Untitled", "status": day,
                "sub": ", ".join(p for p in (item["artist"], where) if p),
                "cover": f"https://i.ytimg.com/vi/{item['play'] or item['video']}/mqdefault.jpg"}

    def history_menu(self, view, at):
        picked = self._picked(view, at)
        if picked:
            menu = QMenu(self)
            menu.addAction("Open folder", lambda: open_folder(picked[0]["folder"]))
            menu.addAction("Open on YouTube",
                           lambda: _open_video(picked[0]["play"] or picked[0]["video"]))
            menu.exec(view.viewport().mapToGlobal(at))

    def on_image(self, url):
        if self.overview:
            self._show_cover()
        elif self.loader.active and self._glance_cover:
            self._show_glance_cover()
        if self._staged:
            self.stage.set_cover(self.core.image(self._staged.entry.cover))
        if self.finale_box.isVisibleTo(self):
            self.finale.set_covers([self.core.image(u) for u in self._finale_urls])
        for view in (self.queue_view, self.history_view):
            view.viewport().update()
        for card in self._cards.values():
            card.cover.update()

    def closeEvent(self, event):
        # Playlists carry on at the next sync. Songs downloaded on their own would be forgotten.
        lost = [j for j in self.core.queue.jobs if j.state in (jobs.WAITING, *jobs.ACTIVE)
                and not self.store.playlist(j.pid)]
        if lost and not self.core.closing and not self._confirm_close(len(lost)):
            event.ignore()
            return
        self.store.set("window", [self.width(), self.height()])
        super().closeEvent(event)


def _open_video(vid):
    QDesktopServices.openUrl(QUrl(f"https://www.youtube.com/watch?v={vid}"))


def _free_space(folder: Path):
    import shutil

    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None
