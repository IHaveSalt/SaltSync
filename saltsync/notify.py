"""Progress in the system's own notifications.

KDE Plasma: the same progress entry Discover and Dolphin use.
Other Linux desktops: a normal notification when finished.
Windows: a toast with a progress bar.
All of it is optional. If the desktop says no, the app carries on without.
"""

from __future__ import annotations

import os
import sys
import threading
import time

from . import APP_ID, APP_NAME, WINDOWS_ID
from .paths import ASSETS


class _Silent:
    def start(self, title): pass
    def update(self, done, total, text, speed=0): pass
    def finish(self, title, text, error=False): pass
    def end(self): pass


class _Linux(_Silent):
    """Talks D-Bus from its own thread, so a slow desktop can't freeze the window."""

    KDE = "org.kde.kuiserver"

    def __init__(self, on_cancel, on_pause, on_resume):
        from jeepney.io.blocking import open_dbus_connection

        self._conn = open_dbus_connection(bus="SESSION")
        self._handlers = {"cancelRequested": on_cancel, "suspendRequested": on_pause,
                          "resumeRequested": on_resume}
        self._job = None
        self._sent = 0.0
        self._lock = threading.Lock()
        threading.Thread(target=self._listen, name="notify", daemon=True).start()

    # The connection is read by the listening thread, so calls here are send-only,
    # except requestView, which waits for its reply through `_replies`.
    _replies: dict = {}

    def _listen(self):
        from jeepney import HeaderFields, MessageType

        while True:
            try:
                message = self._conn.receive()
            except Exception:
                return
            header = message.header
            if header.message_type in (MessageType.method_return, MessageType.error):
                waiting = self._replies.pop(header.fields.get(HeaderFields.reply_serial), None)
                if waiting:
                    waiting[1].append(message)
                    waiting[0].set()
            elif header.message_type == MessageType.signal:
                if header.fields.get(HeaderFields.path) == self._job:
                    handler = self._handlers.get(header.fields.get(HeaderFields.member))
                    if handler:
                        handler()

    def _send(self, message, wait=0):
        with self._lock:
            serial = next(self._conn.outgoing_serial)
            if wait:
                event, box = threading.Event(), []
                self._replies[serial] = (event, box)
            self._conn.send(message, serial=serial)
        if wait and event.wait(wait):
            from jeepney import MessageType

            if box[0].header.message_type == MessageType.method_return:
                return box[0].body
        return None

    def _call(self, name, path, interface, method, signature, body, wait=0):
        from jeepney import DBusAddress, new_method_call

        address = DBusAddress(path, bus_name=name, interface=interface)
        return self._send(new_method_call(address, method, signature, body), wait)

    def _match(self, path):
        from jeepney import MatchRule, message_bus

        rule = MatchRule(type="signal", interface="org.kde.JobViewV3", path=path)
        self._send(message_bus.AddMatch(rule))

    def start(self, title):
        if self._job:
            return
        try:
            reply = self._call(
                self.KDE, "/JobViewServer", "org.kde.JobViewServerV2", "requestView", "sia{sv}",
                (APP_ID, 3, {"application-display-name": ("s", APP_NAME),
                             "application-icon-name": ("s", APP_ID),
                             "title": ("s", title), "immediate": ("b", True)}), wait=3)
            if reply:
                self._job = reply[0]
                self._sent = 0
                self._match(self._job)
        except Exception:
            self._job = None

    def update(self, done, total, text, speed=0):
        if not self._job or time.monotonic() - self._sent < 0.5:
            return
        self._sent = time.monotonic()
        self._view("update", "a{sv}", ({
            "infoMessage": ("s", text), "percent": ("u", int(100 * done / total) if total else 0),
            "processedFiles": ("t", int(done)), "totalFiles": ("t", int(total)),
            "speed": ("t", int(speed))},))

    def suspended(self, paused):
        if self._job:
            self._view("update", "a{sv}", ({"suspended": ("b", paused)},))

    def _view(self, method, signature, body):
        try:
            self._call(self.KDE, self._job, "org.kde.JobViewV3", method, signature, body)
        except Exception:
            self._job = None

    def end(self):
        """Take the progress away without announcing anything."""
        if self._job:
            self._view("terminate", "usa{sv}", (0, "", {"transient": ("b", True)}))
            self._job = None

    def finish(self, title, text, error=False):
        self.end()
        try:
            self._call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                       "org.freedesktop.Notifications", "Notify", "susssasa{sv}i",
                       (APP_NAME, 0, APP_ID, title, text, [],
                        {"desktop-entry": ("s", APP_ID)}, -1))
        except Exception:
            pass


class _Windows(_Silent):
    def __init__(self):
        import winreg

        from windows_toasts import WindowsToaster

        # Windows shows notifications only for apps it knows. This gives it our name and icon.
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                rf"Software\Classes\AppUserModelId\{WINDOWS_ID}") as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(ASSETS / "icon.png"))
        self._toaster = WindowsToaster(WINDOWS_ID)
        self._toast = None
        self._sent = 0.0

    def start(self, title):
        from windows_toasts import Toast, ToastProgressBar

        if self._toast:
            return
        bar = ToastProgressBar("Downloading", "", progress=0)
        self._toast = Toast([title], progress_bar=bar, suppress_popup=True)
        self._toaster.show_toast(self._toast)

    def update(self, done, total, text, speed=0):
        if not self._toast or not total or time.monotonic() - self._sent < 1:
            return
        self._sent = time.monotonic()
        self._toast.progress_bar.progress = done / total
        self._toast.progress_bar.caption = text
        self._toast.progress_bar.progress_override = f"{int(done)} of {total}"
        self._toaster.update_toast(self._toast)

    def end(self):
        if self._toast:
            self._toaster.remove_toast(self._toast)
            self._toast = None

    def finish(self, title, text, error=False):
        from windows_toasts import Toast

        self.end()
        self._toaster.show_toast(Toast([title, text]))


class Notifier:
    """Picks the right kind, and swallows anything the desktop objects to."""

    def __init__(self, on_cancel=lambda: None, on_pause=lambda: None, on_resume=lambda: None):
        self._inner = _Silent()
        try:
            if sys.platform == "win32":
                self._inner = _Windows()
            elif sys.platform.startswith("linux") and os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
                self._inner = _Linux(on_cancel, on_pause, on_resume)
        except Exception:
            pass

    def __getattr__(self, name):
        method = getattr(self._inner, name, None)

        def safe(*args, **kwargs):
            try:
                if method:
                    method(*args, **kwargs)
            except Exception:
                pass
        return safe
