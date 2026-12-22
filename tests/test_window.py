"""Drives the real window, with YouTube's answers and the downloads replaced."""
import os, time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication, QLabel

from saltsync import download, jobs, links
from saltsync.ui import theme
from saltsync.ui.core import Core
from saltsync.ui.window import Window
from saltsync.youtube import Entry, Overview, YouTubeError

PLAYLIST = "https://music.youtube.com/playlist?list=PLabc"


class World:
    """What YouTube would say. Tests change it as they go."""
    def __init__(self):
        self.songs = [Entry(f"song{i:07d}", f"song{i:07d}", f"Song {i}", "A", duration=100 + i * 10) for i in range(5)]
        self.title, self.delay, self.error, self.slow, self.broken = "Mix: one", 0, None, False, set()
        self.reads, self.glance = 0, None

    def reader(self, cookies=""):
        world = self

        class R:
            def overview(self, link):
                world.reads += 1
                time.sleep(world.delay)
                if world.error:
                    raise YouTubeError("other", world.error)
                import copy
                entries = copy.deepcopy(world.songs)
                if link.kind == "single":
                    entries = [Entry(link.id, link.id, "One", "B", duration=60, kind="video")]
                return Overview(link, world.title if link.kind != "single" else "One", "Salt", None, entries)
            def warm_up(self): pass
            def add_album_details(self, e): pass
            def find_replacement(self, e, tried): return None
        return R()

    def fetch(self, entry, play_id, folder, mode, settings, progress, stopped, details):
        if entry.id in self.broken:
            raise YouTubeError("gone", "Removed from YouTube, or blocked in your country.")
        while self.slow:
            progress("downloading", .4, 1e6)
            if stopped():
                raise download.Cancelled
            time.sleep(.01)
        path = folder / f"{entry.id}.{'mp4' if mode == 'video' else 'm4a'}"
        path.write_text("x")
        return path


@pytest.fixture
def ui(db, monkeypatch):
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.setattr(jobs.Pacer, "take", lambda self: 0)
    app = QApplication.instance() or QApplication([])
    Path(db.get("folder")).mkdir()
    world = World()
    core = Core(db, world.reader, world.fetch, lambda link: world.glance)
    window = Window(core)
    window.world = world
    window.show()

    def until(check, seconds=6):
        end = time.time() + seconds
        while not check():
            assert time.time() < end, "timed out"
            app.processEvents()
            time.sleep(.003)
    window.until = until
    window.idle = lambda: until(lambda: not core.queue.counts()["waiting"] + core.queue.counts()["active"] and window.go.isEnabled() is not None)
    yield window
    core.close()
    window.close()


def paste(w, text):
    w.link.setText(text)
    w.until(lambda: w.overview is not None)


def test_paste_download_and_come_back(ui):
    paste(ui, PLAYLIST)
    assert ui.go.text() == "Download 5 songs" and "Mix：one" in ui.folder_text.full()
    ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date")
    assert len(list(ui.plan.folder.glob("*.m4a"))) == 5 and list(ui.plan.folder.glob("*.m3u8"))
    ui.world.songs.append(Entry("newsong0000", "newsong0000", "New", "A", duration=77))
    ui.read_link()
    ui.until(lambda: ui.overview is not None)
    assert ui.go.text() == "Download 1 new song"


@pytest.fixture
def prompt(monkeypatch):
    """Answers the 'new songs' prompt. Set .answer, and read .seen."""
    from saltsync.ui import window as module

    class Prompt(module.SyncDialog):
        answer, seen, untick = True, [], 0

        def exec(self):
            Prompt.seen.append(self)
            for _, _, row in self._rows[:Prompt.untick]:
                from PySide6.QtCore import Qt
                row.setCheckState(0, Qt.CheckState.Unchecked)
            return self.DialogCode.Accepted if Prompt.answer else self.DialogCode.Rejected
    Prompt.seen = []
    monkeypatch.setattr(module, "SyncDialog", Prompt)
    return Prompt


def test_sync_button_gets_only_new(ui, prompt):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date")
    ui.until(lambda: ui._cards)
    ui.world.songs.append(Entry("newsong0000", "newsong0000", "New", "A", duration=77))
    ui.show_tab("saved")
    folder = ui.plan.folder
    ui._cards["PLabc"].sync.click()
    ui.until(lambda: (folder / "newsong0000.m4a").exists())
    ui.until(lambda: ui._cards["PLabc"].state.full() == "Up to date")


def test_sync_asks_first(ui, prompt):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date" and ui._cards)
    folder = ui.plan.folder
    ui.sync_all()
    ui.until(lambda: not ui.core.syncing)
    for _ in range(20): QApplication.processEvents()
    assert not prompt.seen                     # nothing new, nothing asked
    ui.world.songs += [Entry(f"newsong000{i}", f"newsong000{i}", f"New {i}", "A", duration=77) for i in range(3)]
    prompt.answer = False
    ui.sync_all()
    ui.until(lambda: len(prompt.seen) == 1)
    ui.until(lambda: "3 not downloaded" in ui._cards["PLabc"].state.full())
    assert not list(folder.glob("newsong*"))
    prompt.answer, prompt.untick = True, 1
    ui.sync_all()
    ui.until(lambda: len(list(folder.glob("newsong*"))) == 2)
    assert "2 songs" in prompt.seen[-1].get.text()
    ui.until(lambda: "1 not downloaded" in ui._cards["PLabc"].state.full())


def test_name_and_cover_come_first(ui):
    ui.world.delay, ui.world.glance = .4, ("Quick name", "Salt", None)
    ui.link.setText(PLAYLIST); ui.read_link()
    assert ui.loader.active
    ui.until(lambda: ui.wait_title.full() == "Quick name")
    assert ui.overview is None
    ui.until(lambda: ui.overview is not None)
    assert not ui.loader.active and ui.title.full() == "Mix: one"


def test_stage_then_finale(ui):
    ui.world.slow = True
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.stage.isVisibleTo(ui) and "of 5" in ui.stage._head and "40%" in ui.stage._left)
    ui.world.slow = False
    ui.until(lambda: ui.finale_box.isVisibleTo(ui))
    assert ui.finale_title.text() == "5 songs downloaded" and not ui.stage.isVisibleTo(ui)
    ui.clear_finished()
    assert not ui.finale_box.isVisibleTo(ui) and not ui.core.queue.jobs


def test_spinner_while_starting(ui):
    gate = []
    real = ui.core.queue._fetch

    def slow_start(*args):
        while not gate:
            time.sleep(.01)
        return real(*args)
    ui.core.queue._fetch = slow_start
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.stage._left == "Starting")
    assert ui.stage._busy and ui.stage._timer.isActive()
    ui.show_tab("history")
    assert not ui.stage._timer.isActive()
    ui.show_tab("queue")
    assert ui.stage._timer.isActive()
    turn = ui.stage._turn
    ui.until(lambda: ui.stage._turn != turn)
    ui.toggle_pause()
    ui.until(lambda: not ui.stage._busy)
    ui.toggle_pause()
    ui.world.slow = True
    gate.append(1)
    ui.until(lambda: "40%" in ui.stage._left)
    assert not ui.stage._busy
    ui.world.slow = False
    ui.until(lambda: ui.finale_box.isVisibleTo(ui))


def test_second_playlist_counts_only_its_own(ui):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.finale_box.isVisibleTo(ui))
    ui.world.songs = [Entry(f"other{i:06d}", f"other{i:06d}", f"Other {i}", "B", duration=50) for i in range(2)]
    ui.read(links.Link("playlist", "PLother"))
    ui.until(lambda: ui.overview is not None)
    ui.go.click()
    ui.until(lambda: ui.finale_title.text() == "2 songs downloaded")
    assert ui.core.queue.counts()["done"] == 2 and len(ui.core.queue.jobs) == 7


def test_without_animations(ui):
    from saltsync.ui.motion import motion
    motion.on = False
    try:
        paste(ui, PLAYLIST); ui.go.click()
        ui.until(lambda: ui.finale_box.isVisibleTo(ui))
        ui.grab()
        assert not any(t.isActive() for t in (ui.stage._timer, ui.ring._timer, ui.loader._timer))
    finally:
        motion.on = True


def test_nothing_animates_when_idle(ui):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.finale_box.isVisibleTo(ui))
    assert not any(t.isActive() for t in (ui.stage._timer, ui.ring._timer, ui.wait_ring._timer, ui.loader._timer))


def test_sync_reports_problems(ui):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date" and ui._cards)
    ui.world.error = "Broken"
    ui.sync_all()
    ui.until(lambda: ui._cards["PLabc"].state.full() == "Broken")
    ui.world.error = None
    ui.plan.folder.rename(ui.plan.folder.parent / "elsewhere")
    ui.sync_all()
    ui.until(lambda: "Folder not found" in ui._cards["PLabc"].state.full())
    assert not ui.plan.folder.exists()


def test_failed_song_is_shown(ui):
    ui.world.broken = {"song0000002"}
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.core.queue.counts()["done"] == 4 and ui.core.queue.counts()["failed"] == 1)
    ui.until(lambda: ui.go.text() == "Up to date")
    ui.until(lambda: "1 couldn't" in ui.keys["bad"][1].text() and ui.keys["bad"][2].text() == "Try again")
    ui.world.broken = set()
    ui.keys["bad"][2].click()
    ui.until(lambda: len(ui.core.queue.jobs) == 5 and all(j.state == "done" for j in ui.core.queue.jobs))
    assert ui.core.queue.counts()["done"] == 1      # only this batch


def test_removed_song_not_offered_while_busy(ui):
    paste(ui, PLAYLIST)
    ui.world.broken = {"song0000000"}
    ui.core.queue.pacer.take = lambda: 0 if not ui.core.queue.counts()["failed"] else 30
    ui.go.click()
    ui.until(lambda: ui.core.queue.counts()["failed"] == 1)
    ui.refresh_queue()
    assert ui.go.text() == "Downloading, 4 left"


def test_deleted_song_offer(ui):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date")
    ui.core.queue.clear_finished()
    (ui.plan.folder / "song0000001.m4a").unlink()
    ui.replan()
    assert ui.keys["deleted"][1].text() == "1 you deleted" and ui.go.text() == "Up to date"
    ui.keys["deleted"][2].click()
    ui.until(lambda: (ui.plan.folder / "song0000001.m4a").exists())


def test_latest_link_wins(ui):
    ui.world.delay = .2
    ui.link.setText(PLAYLIST); ui.read_link()
    ui.link.setText("https://youtu.be/abcdefghijk"); ui.read_link()
    ui.until(lambda: ui.overview is not None)
    assert not ui.overview.is_playlist
    ui.until(lambda: ui.world.reads == 2)
    time.sleep(.3); QApplication.processEvents()
    assert ui.title.full() == "One"


def test_bad_links_and_errors(ui):
    ui.link.setText("hello")
    ui.read_link_quietly()
    assert ui.message_title.text() == "Paste a link to start"
    ui.read_link()
    assert "isn't a YouTube link" in ui.message_text.text()
    ui.world.error = "Private."
    ui.link.setText(PLAYLIST); ui.read_link()
    ui.until(lambda: ui.message_text.text() == "Private.")
    assert ui.message_retry.isVisibleTo(ui)
    ui.world.error = None
    ui.message_retry.click()
    ui.until(lambda: ui.overview is not None)
    ui.link.clear(); ui.read_link_quietly()
    assert ui.overview is None


def test_editing_the_link(ui):
    good = "https://youtu.be/BUAoiq7-MXo?si=UNINC3BY4TnKEKNr"
    paste(ui, good)
    reads = ui.world.reads
    for same in ("https://youtu.be/BUAoiq7-MXo?si=asdgdf", "https://youtu.be/BUAoiq7-MXo"):
        ui.link.setText(same); ui.read_link_quietly()
        assert ui.overview is not None and ui.world.reads == reads      # same video, not read again
    for broken in ("https://youtu.be/BUAoiq7-MX", "https://youtu.be/BUAoiq7-MXoo", "https://youtu.be/", "x"):
        paste(ui, good)
        ui.link.setText(broken); ui.read_link_quietly()
        assert ui.overview is None and ui.pages.currentIndex() == ui._page["message"], broken
        ui.download()
        assert not ui.core.queue.jobs
    paste(ui, good)                                                     # and back again


@pytest.mark.parametrize("change", [PLAYLIST[:-6], ""])
def test_breaking_the_link_while_it_loads(ui, change):
    ui.world.delay = .2
    ui.link.setText(PLAYLIST); ui.read_link()
    ui.until(lambda: ui.world.reads == 1)
    ui.link.setText(change); ui.read_link_quietly()
    time.sleep(.3)
    for _ in range(20): QApplication.processEvents()
    assert ui.overview is None and not ui.loader.active


def test_video_choice(ui):
    paste(ui, "https://www.youtube.com/watch?v=abcdefghijk")
    assert ui.mode == "video" and ui.go.text() == "Download"
    ui.go.click()
    ui.until(lambda: ui.go.text() == "Download again")
    assert (Path(ui.store.get("folder")) / "abcdefghijk.mp4").exists()
    ui.set_mode("audio")
    assert ui.go.text() == "Download"       # sound and video are remembered apart


def test_mixed_playlist(ui):
    ui.world.songs[1].kind = "video"
    paste(ui, PLAYLIST)
    assert ui.videos_row.isVisibleTo(ui) and "4 songs and 1 video" in ui.facts.text()
    ui.videos_choice.setCurrentIndex(ui.videos_choice.findData("skip"))
    assert ui.go.text() == "Download 4 songs" or ui.go.text() == "Download 4 new songs"
    ui.videos_choice.setCurrentIndex(ui.videos_choice.findData("video"))
    ui.go.click()
    ui.until(lambda: ui.core.queue.counts()["done"] == 5)
    assert (ui.plan.folder / "song0000001.mp4").exists() and (ui.plan.folder / "song0000000.m4a").exists()


def test_pause_resume_close(ui):
    ui.world.slow = True
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: any(j.state == "downloading" for j in ui.core.queue.jobs))
    ui.toggle_pause()
    ui.until(lambda: ui.pause_button.text() == "Resume" and ui.banner.isVisibleTo(ui))
    ui.world.slow = False
    ui.toggle_pause()
    ui.until(lambda: ui.go.text() == "Up to date")
    assert not ui.banner.isVisibleTo(ui)


def test_titles_are_never_html(ui):
    ui.world.title = "<img src='file:///etc/passwd'><b>x</b>"
    paste(ui, PLAYLIST)
    assert ui.title.full().startswith("<img")
    from PySide6.QtCore import Qt
    for w in ui.findChildren(QLabel):
        assert w.textFormat() == Qt.TextFormat.PlainText or not w.text(), w.text()


def test_themes(ui):
    paste(ui, PLAYLIST)
    for key in theme.THEMES:
        ui.set_theme(key)
        QApplication.processEvents()
        assert ui.store.get("theme") == key and not ui.grab().isNull()


@pytest.mark.parametrize("key", list(theme.THEMES))
def test_text_is_readable(key):
    from PySide6.QtGui import QColor
    def lum(c):
        v = [(x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4) for x in QColor(c).getRgbF()[:3]]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    def contrast(a, b):
        a, b = sorted((lum(a), lum(b)), reverse=True)
        return (a + .05) / (b + .05)
    t = theme.THEMES[key]
    for back in (t.panel, t.raised, t.base):
        for text in (t.text, t.soft, t.good, t.warn):
            assert contrast(text, back) >= 4.5, (text, back)
    assert contrast(t.accent, t.on_accent) >= 4.5


def test_big_queue_is_smooth(ui):
    ui.world.songs = [Entry(f"b{i:010d}", f"b{i:010d}", f"Song {i}", "A", duration=100) for i in range(600)]
    paste(ui, PLAYLIST)
    start = time.time()
    for _ in range(20):
        ui.refresh_queue()
    ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date", 60)
    assert time.time() - start < 40


def test_settings_open_and_save(ui):
    from saltsync.ui.settings import SettingsDialog
    from PySide6.QtWidgets import QComboBox
    d = SettingsDialog(ui.core, ui)
    for box in d.findChildren(QComboBox):
        box.setCurrentIndex(box.count() - 1)
    assert ui.store.get("audio_format") == "mp3" and ui.store.get("video_quality") == "best"
    assert ui.store.get("parallel") == 3 and ui.store.get("cookies") == "opera"
    d._status("installed", "2027.1.1")
    d.close()


def test_closing_warns_only_when_something_is_lost(ui, monkeypatch):
    asked, answer = [], [False]
    monkeypatch.setattr(Window, "_confirm_close", lambda self, n: asked.append(n) or answer[0])
    ui.world.slow = True
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.core.queue.counts()["active"] == 1)
    assert ui.close() and not asked             # a playlist carries on next time
    ui.show()
    ui.read(links.Link("single", "abcdefghijk"))
    ui.until(lambda: ui.overview is not None)
    ui.go.click()
    assert not ui.close() and asked == [1]
    answer[0] = True
    assert ui.close()


def test_get_again_while_running_keeps_done(ui):
    ui.world.songs = ui.world.songs[:4]
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date"); ui.clear_finished()
    (ui.plan.folder / "song0000000.m4a").unlink()
    ui.world.songs += [Entry(f"new{i:08d}", f"new{i:08d}", f"N{i}", "A", duration=9+i*9) for i in range(3)]
    ui.read_link(); ui.until(lambda: ui.overview is not None)
    real = ui.core.queue._fetch
    def f(entry, *a):
        while entry.id.endswith("2") and entry.id.startswith("new") and not go: time.sleep(.01)
        return real(entry, *a)
    go = []; ui.core.queue._fetch = f
    ui.go.click()
    ui.until(lambda: ui.core.queue.counts()["done"] == 2)
    ui.keys["deleted"][2].click()
    st = {i["video"]: i["status"] for i in ui.store.items("PLabc")}
    go.append(1)
    assert st["new00000000"] == "done" and st["new00000001"] == "done", st

def test_covers_stay_small(ui):
    from PySide6.QtGui import QImage
    import io
    from PIL import Image
    data = io.BytesIO(); Image.new("RGB", (1280, 720), "red").save(data, "PNG")
    seen = []
    ui.core._raw_image.connect(lambda url, image: seen.append(image))
    import saltsync.ui.core as core
    old, core.download.get_image = core.download.get_image, lambda url: data.getvalue()
    try:
        ui.core._load_image("x")
    finally:
        core.download.get_image = old
    ui.until(lambda: seen)
    assert (seen[0].width(), seen[0].height()) == (360, 360)


class Note:
    def __init__(s): s.log = []
    def __getattr__(s, n): return lambda *a, **k: s.log.append(n)

@pytest.mark.parametrize("how", ["cancel", "switch off", "close"])
def test_progress_notification_goes_away(ui, how):
    n = ui.core.notifier = Note()
    ui.world.slow = True
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: "update" in n.log)
    if how == "cancel": ui.core.queue.cancel()
    elif how == "close": ui.core.close()
    else: ui.store.set("notify", False); ui.world.slow = False
    if how != "close": ui.until(lambda: not ui.core.queue._busy)
    for _ in range(50): QApplication.processEvents(); time.sleep(.002)
    assert {"finish", "end"} & set(n.log), set(n.log)

def test_forgotten_playlist_leaves_nothing(ui):
    paste(ui, PLAYLIST); ui.go.click()
    ui.until(lambda: ui.go.text() == "Up to date")
    ui.store.forget_playlist("PLabc"); ui.refresh_library()
    assert ui.store.items("PLabc") == []
