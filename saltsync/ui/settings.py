"""Settings. Every change is saved straight away."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                               QPushButton, QVBoxLayout, QWidget)

from .. import __version__, updater
from ..desktop import pick_folder
from . import theme
from .motion import motion
from .widgets import Elided, label

CHOICES = {
    "audio_format": ("Music format", (
        ("m4a", "M4A, the original sound. Plays everywhere"),
        ("opus", "Opus, the original sound. Best for VLC and Android"),
        ("mp3", "MP3, converted. For old players")),
        ""),
    "video_quality": ("Video quality", (
        ("720", "Up to 720p"), ("1080", "Up to 1080p. Plays everywhere"), ("1440", "Up to 1440p"),
        ("2160", "Up to 4K"), ("best", "The best there is")), ""),
    "playlist_videos": ("Videos in a music playlist", (
        ("audio", "Save the sound only"), ("video", "Keep as video"), ("skip", "Skip them")), ""),
    "parallel": ("Downloads at once", ((1, "1. Safest"), (2, "2"), (3, "3")),
                 "More at once is faster, but YouTube is likelier to block you for a while."),
    "cookies": ("Browser cookies", (
        ("", "Off"), ("firefox", "Firefox"), ("chrome", "Chrome"), ("chromium", "Chromium"),
        ("brave", "Brave"), ("edge", "Edge"), ("vivaldi", "Vivaldi"), ("opera", "Opera")),
        "Only for private or age-restricted videos, or if YouTube keeps blocking you. It uses the "
        "account you're signed in to there, and YouTube can suspend accounts for heavy downloading."),
}
CHECKS = (
    ("album_details", "Look up track numbers and release years"),
    ("write_m3u", "Save a playlist file (.m3u8) in each playlist folder"),
    ("notify", "Show progress in system notifications"),
    ("motion", "Animations"),
    ("check_updates", "Check for yt-dlp updates each day"),
)


class SettingsDialog(QDialog):
    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core, self.store = core, core.store
        self.setWindowTitle("Settings")
        self.setMinimumWidth(640)
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(8)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)

        self._hints = []
        self.folders = {}
        for row, (key, name) in enumerate((("folder", "Save music in"), ("video_folder", "Save videos in"))):
            grid.addWidget(label(name), row, 0)
            holder = QWidget()
            holder.setMinimumHeight(38)
            h = QHBoxLayout(holder)
            h.setContentsMargins(0, 0, 0, 0)
            self.folders[key] = Elided("soft")
            self.folders[key].setText(self.store.get(key) or self.store.get("folder"))
            change = QPushButton("Change")
            change.clicked.connect(lambda _=False, k=key: self._folder(k))
            h.addWidget(self.folders[key], 1)
            h.addWidget(change)
            grid.addWidget(holder, row, 1)
        text = label("For new playlists. Ones you already sync stay in their own folders.", "small", wrap=True)
        text.setFixedWidth(400)
        self._hints.append(text)
        grid.addWidget(text, 2, 1)

        self._combo(grid, 3, "Theme", [(k, t.name) for k, t in theme.THEMES.items()],
                    theme.current.key, self._theme)
        row = 4
        for key, (name, options, hint) in CHOICES.items():
            self._combo(grid, row, name, options, self.store.get(key),
                        lambda value, k=key: self.store.set(k, value))
            row += 1
            if hint:
                text = label(hint, "small", wrap=True)
                text.setFixedWidth(400)
                grid.addWidget(text, row, 1)
                self._hints.append(text)
                row += 1

        v.addSpacing(8)
        for key, text in CHECKS:
            box = QCheckBox(text)
            box.setChecked(bool(self.store.get(key)))
            box.toggled.connect(lambda on, k=key: self.store.set(k, on))
            if key == "motion":
                box.toggled.connect(self._motion)
            v.addWidget(box)

        v.addSpacing(8)
        foot = QHBoxLayout()
        self.version = label(f"SaltSync {__version__}, yt-dlp {updater.current_version()}", "soft", wrap=True)
        self.update_button = QPushButton("Update yt-dlp")
        self.update_button.setToolTip("If downloads start failing, try this first")
        self.update_button.clicked.connect(self._update)
        close = QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        foot.addWidget(self.version, 1)
        foot.addWidget(self.update_button)
        foot.addWidget(close)
        v.addLayout(foot)
        core.update_status.connect(self._status)
        for text in self._hints:
            text.ensurePolished()
            text.setFixedHeight(text.heightForWidth(400) + 6)

    def _combo(self, grid, row, name, options, value, changed):
        box = QComboBox()
        box.setMinimumHeight(40)
        box.setAccessibleName(name)
        for key, text in options:
            box.addItem(text, key)
        box.setCurrentIndex(max(0, box.findData(value)))
        box.currentIndexChanged.connect(lambda _: changed(box.currentData()))
        grid.addWidget(label(name), row, 0)
        grid.addWidget(box, row, 1)

    def _theme(self, key):
        self.store.set("theme", key)
        theme.current.use(key)

    def _folder(self, key):
        chosen = pick_folder(self, "Choose where to save music" if key == "folder" else
                             "Choose where to save videos", self.folders[key].full())
        if chosen:
            self.store.set(key, str(Path(chosen)))
            self.folders[key].setText(chosen)

    def _motion(self, on):
        motion.on = on

    def _update(self):
        self.update_button.setEnabled(False)
        self.version.setText("Checking for a new version of yt-dlp")
        self.core.check_update(install=True)

    def _status(self, state, detail):
        self.version.setText({
            "current": f"yt-dlp {detail} is the latest version.",
            "available": f"yt-dlp {detail} is available.",
            "installing": f"Downloading yt-dlp {detail}",
            "installed": f"yt-dlp {detail} is ready. Restart SaltSync to use it.",
            "error": f"The update didn't work. {detail}"}[state])
        self.update_button.setEnabled(state in ("available", "error"))
