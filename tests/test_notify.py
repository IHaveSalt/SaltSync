"""KDE progress, against a stand-in for Plasma on a private message bus."""
import shutil, subprocess, sys, threading, time

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("dbus-daemon"),
                                reason="needs dbus-daemon")


@pytest.fixture
def bus(monkeypatch):
    p = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"], stdout=subprocess.PIPE, text=True)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", p.stdout.readline().strip())
    yield
    p.terminate()


def test_kde_job(bus):
    from jeepney import DBusAddress, HeaderFields, MessageType, new_method_return, new_signal, message_bus
    from jeepney.io.blocking import open_dbus_connection
    from saltsync.notify import Notifier
    server, calls = open_dbus_connection(bus="SESSION"), []
    for name in ("org.kde.kuiserver", "org.freedesktop.Notifications"):
        server.send_and_get_reply(message_bus.RequestName(name))

    def serve():
        while True:
            try:
                m = server.receive()
            except Exception:
                return
            if m.header.message_type != MessageType.method_call:
                continue
            member = m.header.fields[HeaderFields.member]
            calls.append((member, m.header.fields.get(HeaderFields.signature), m.body))
            if member == "requestView":
                server.send(new_method_return(m, "o", ("/job/1",)))
            elif member == "update":
                server.send(new_signal(DBusAddress("/job/1", interface="org.kde.JobViewV3"), "cancelRequested"))
    threading.Thread(target=serve, daemon=True).start()

    cancelled = threading.Event()
    n = Notifier(on_cancel=cancelled.set)
    n.start("Downloading 24 songs")
    n.update(6, 24, "Фаина", 5000)
    assert cancelled.wait(3)
    n.end()
    n.end()
    time.sleep(0.2)
    assert [c[0] for c in calls].count("terminate") == 1
    n.start("Again")
    n.finish("Finished", "24 songs downloaded")
    time.sleep(0.3)
    assert [c[0] for c in calls].count("terminate") == 2
    by = {c[0]: c for c in calls}
    assert by["requestView"][1] == "sia{sv}" and by["terminate"][1] == "usa{sv}"
    assert by["update"][2][0]["percent"] == ("u", 25)
    assert by["Notify"][2][3] == "Finished"


def test_no_desktop_is_fine(monkeypatch):
    from saltsync.notify import Notifier
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nope")
    n = Notifier()
    n.start("x"); n.update(1, 2, "x"); n.suspended(True); n.finish("x", "y")


@pytest.fixture
def portal(bus):
    """A stand-in for Plasma's folder window. Set .answer to (code, folder), read .asked."""
    from jeepney import DBusAddress, HeaderFields, MessageType, new_error, new_method_return, new_signal, message_bus
    from jeepney.io.blocking import open_dbus_connection

    class Portal:
        answer, asked, version, delay, early = (1, None), [], 4, 0, False
    Portal.asked = []
    server = open_dbus_connection(bus="SESSION")
    server.send_and_get_reply(message_bus.RequestName("org.freedesktop.portal.Desktop"))

    def respond(path):
        code, folder = Portal.answer
        found = {"uris": ("as", [folder.as_uri()])} if folder else {}
        server.send(new_signal(DBusAddress(path, interface="org.freedesktop.portal.Request"),
                               "Response", "ua{sv}", (code, found)))

    def serve():
        while True:
            try:
                m = server.receive()
            except Exception:
                return
            if m.header.message_type != MessageType.method_call:
                continue
            member = m.header.fields[HeaderFields.member]
            if member == "Get":
                server.send(new_method_return(m, "v", (("u", Portal.version),)))
            elif member == "OpenFile":
                Portal.asked.append(m.body)
                sender = m.header.fields[HeaderFields.sender][1:].replace(".", "_")
                path = f"/org/freedesktop/portal/desktop/request/{sender}/{m.body[2]['handle_token'][1]}"
                respond("/org/freedesktop/portal/desktop/request/other/app")     # not for us
                if Portal.early:
                    respond(path)
                server.send(new_method_return(m, "o", (path,)))
                if not Portal.early:
                    time.sleep(Portal.delay)
                    respond(path)
            else:
                server.send(new_error(m, "org.freedesktop.DBus.Error.UnknownMethod"))
    threading.Thread(target=serve, daemon=True).start()
    return Portal


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QWidget
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: "plain")
    w = QWidget()
    w.app = app
    w.show()
    return w


@pytest.mark.parametrize("early", [False, True])
def test_desktops_own_folder_window(portal, window, tmp_path, early):
    from saltsync.desktop import pick_folder
    folder = tmp_path / "🏠 Мой mix #1 100%"
    folder.mkdir()
    portal.answer, portal.early, portal.delay = (0, folder), early, .2
    assert pick_folder(window, "Choose", str(tmp_path / "gone" / "deeper")) == str(folder)
    _, title, options = portal.asked[0]
    assert title == "Choose" and options["directory"] == ("b", True)
    assert bytes(options["current_folder"][1]) == str(tmp_path).encode() + b"\0"
    assert window.isEnabled()


def test_folder_window_cancelled(portal, window, tmp_path):
    from saltsync.desktop import pick_folder
    assert pick_folder(window, "Choose", str(tmp_path)) == "" and window.isEnabled()


def test_plain_window_only_without_a_desktop_one(portal, window, tmp_path, monkeypatch):
    from saltsync.desktop import pick_folder
    portal.version = 1
    assert pick_folder(window, "Choose", str(tmp_path)) == "plain"
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nope")
    assert pick_folder(window, "Choose", str(tmp_path)) == "plain" and window.isEnabled()
