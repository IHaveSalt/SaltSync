"""Ask for a folder with the desktop's own window instead of Qt's plain one.

The Qt that pip installs has no KDE plugin, so on Linux its folder window is a bare
stand-in. Plasma, GNOME and others will show their real one for any app that asks
through the desktop portal. Windows needs none of this: Qt uses the real one there.
"""

from __future__ import annotations

import os
import secrets
import sys
import threading
from pathlib import Path
from urllib.parse import unquote, urlsplit

_NAME = "org.freedesktop.portal.Desktop"
_PATH = "/org/freedesktop/portal/desktop"
_CHOOSER = "org.freedesktop.portal.FileChooser"
_REQUEST = "org.freedesktop.portal.Request"


class Unavailable(Exception):
    """The desktop can't show its own window."""


def ask_portal(title: str, start: str, parent: str = "") -> str:
    """Show the desktop's folder window and wait. Returns "" if it is cancelled."""
    from jeepney import (DBusAddress, HeaderFields, MatchRule, MessageType, Properties, message_bus,
                         new_method_call)
    from jeepney.io.blocking import open_dbus_connection

    chooser = DBusAddress(_PATH, bus_name=_NAME, interface=_CHOOSER)
    try:
        bus = open_dbus_connection(bus="SESSION")
    except Exception as error:
        raise Unavailable from error
    with bus:
        try:
            reply = bus.send_and_get_reply(Properties(chooser).get("version"), timeout=5)
            if reply.header.message_type != MessageType.method_return or reply.body[0][1] < 3:
                raise Unavailable       # older ones can only pick files
            # Listen before asking, so a quick answer can't be missed.
            bus.send_and_get_reply(message_bus.AddMatch(
                MatchRule(type="signal", interface=_REQUEST, member="Response")), timeout=5)
            serial = next(bus.outgoing_serial)
            bus.send(new_method_call(chooser, "OpenFile", "ssa{sv}", (parent, title, {
                "handle_token": ("s", "saltsync" + secrets.token_hex(6)),
                "directory": ("b", True), "modal": ("b", True),
                "accept_label": ("s", "Use this folder"),
                "current_folder": ("ay", os.fsencode(start) + b"\0"),
            })), serial=serial)
            request, early = None, {}
            while True:                 # the window may stay open as long as you like
                message = bus.receive()
                fields = message.header.fields
                if fields.get(HeaderFields.reply_serial) == serial:
                    if message.header.message_type == MessageType.error:
                        raise Unavailable
                    request = message.body[0]
                elif fields.get(HeaderFields.member) == "Response":
                    early[fields.get(HeaderFields.path)] = message.body
                if request in early:
                    code, results = early[request]
                    if code != 0:
                        return ""
                    uris = results.get("uris", ("as", []))[1]
                    return unquote(urlsplit(uris[0]).path) if uris else ""
        except Unavailable:
            raise
        except Exception as error:
            raise Unavailable from error


def pick_folder(window, title: str, start: str) -> str:
    """The folder the user chose, or "" if they cancelled."""
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QFileDialog

    start = Path(start)
    while not start.is_dir() and start != start.parent:
        start = start.parent
    if sys.platform.startswith("linux"):
        parent = f"x11:{int(window.winId()):x}" if QGuiApplication.platformName() == "xcb" else ""
        answer = {}

        def work():
            try:
                answer["folder"] = ask_portal(title, str(start), parent)
            except Unavailable:
                answer["folder"] = None
        thread = threading.Thread(target=work, name="folder", daemon=True)
        loop, timer = QEventLoop(), QTimer()
        timer.timeout.connect(lambda: None if thread.is_alive() else loop.quit())
        # The rest of SaltSync keeps drawing and downloading, but takes no clicks meanwhile.
        window.setEnabled(False)
        try:
            thread.start()
            timer.start(40)
            loop.exec()
        finally:
            timer.stop()
            window.setEnabled(True)
            window.activateWindow()
        if answer.get("folder") is not None:
            return answer["folder"]
    return QFileDialog.getExistingDirectory(window, title, str(start))
