"""Start SaltSync."""

from __future__ import annotations

import os
import signal
import sys
import time

from . import APP_ID, APP_NAME, WINDOWS_ID, paths, updater


def only_copy(path):
    """Claim the one place there is. The system frees it when SaltSync ends, even in a crash."""
    file = open(path, "a+b")    # stays open for as long as SaltSync runs
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        return None
    return file


def main() -> int:
    updater.activate()     # before anything imports yt_dlp

    from PySide6.QtCore import QStandardPaths, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .store import Store
    from .ui import theme
    from .ui.core import Core
    from .ui.window import Window

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_ID)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setStyle("Fusion")
    theme.load_fonts()

    lock = only_copy(paths.data_dir() / "running.lock")
    if not lock:
        QMessageBox.information(None, APP_NAME, "SaltSync is already open.")
        return 0

    store = Store(paths.data_dir() / "saltsync.db")
    places = QStandardPaths.StandardLocation
    for key, place in (("folder", places.MusicLocation), ("video_folder", places.MoviesLocation)):
        if not store.get(key):
            store.set(key, QStandardPaths.writableLocation(place))
    theme.current.use(store.get("theme"))
    core = Core(store)
    window = Window(core)
    size = store.get("window")
    if isinstance(size, list) and len(size) == 2:
        window.resize(*size)
    window.show()
    core.warm_up()

    def offer(state, version):
        if state == "available":
            window.offer_update(version)
    core.update_status.connect(offer)
    if store.get("check_updates") and time.time() - store.get("last_update_check") > 86400:
        store.set("last_update_check", time.time())
        QTimer.singleShot(3000, core.check_update)

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    code = app.exec()
    window.hide()
    core.close()
    store.close()
    sys.stdout and sys.stdout.flush()
    os._exit(code)   # don't sit waiting for a slow network request to give up
