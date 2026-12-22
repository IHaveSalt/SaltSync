import threading, time
from pathlib import Path

import pytest

from saltsync import jobs, library
from saltsync.download import Cancelled
from saltsync.youtube import Entry, YouTubeError


class FakeReader:
    replacement = None
    def __init__(self, cookies=""): pass
    def add_album_details(self, entry): pass
    def find_replacement(self, entry, tried): return self.replacement


class Fetch:
    """Stands in for one download. `bad` maps a play ID to the errors it gives, in order."""
    def __init__(self, bad=None, hold=None):
        self.bad, self.hold, self.calls, self.running, self.peak = bad or {}, hold, [], 0, 0
        self.lock = threading.Lock()

    def __call__(self, entry, play_id, folder, mode, settings, progress, stopped, details):
        with self.lock:
            self.calls.append(play_id)
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            progress("downloading", 0.5, 1000)
            end = time.time() + (self.hold or 0.01)
            while time.time() < end:
                if stopped():
                    raise Cancelled
                time.sleep(0.005)
            errors = self.bad.get(play_id)
            if errors:
                raise YouTubeError(errors.pop(0), "bad")
            return folder / f"{play_id}.m4a"
        finally:
            with self.lock:
                self.running -= 1


@pytest.fixture
def make(db, monkeypatch):
    monkeypatch.setattr(jobs.Pacer, "take", lambda self: 0)
    made = []

    def build(fetch, reader=FakeReader):
        q = jobs.Queue(db, lambda k, p: q.log.append((k, p)), reader, fetch)
        q.log = []
        made.append(q)
        return q
    yield build
    for q in made:
        q.close()


def job(vid, play=None, mode="audio"):
    return jobs.Job("PLx", Entry(vid, play or vid, vid, "A", duration=10), mode, Path("/tmp/x"))


def until(check, seconds=5):
    end = time.time() + seconds
    while not check():
        assert time.time() < end, "timed out"
        time.sleep(0.01)


def finished(q):
    until(lambda: any(k == "finished" for k, _ in q.log))


def states(q):
    return [j.state for j in q.jobs]


def test_all_done_and_one_finish_message(make):
    q = make(Fetch())
    q.add([job(str(i)) for i in range(20)])
    finished(q)
    time.sleep(0.1)
    assert states(q) == ["done"] * 20
    assert sum(k == "finished" for k, _ in q.log) == 1


def test_replacement_used_first(make):
    f = Fetch()
    q = make(f)
    q.add([job("old", "new")])
    finished(q)
    assert f.calls == ["new"] and q.jobs[0].replaced


def test_video_prefers_listed_upload(make):
    f = Fetch()
    q = make(f)
    q.add([job("old", "new", "video")])
    finished(q)
    assert f.calls == ["old"] and not q.jobs[0].replaced


def test_search_when_both_dead(make):
    class R(FakeReader):
        replacement = Entry("old", "found", "old", "A")
    f = Fetch({"old": ["gone"], "new": ["gone"]})
    q = make(f, R)
    q.add([job("old", "new")])
    finished(q)
    assert f.calls == ["new", "old", "found"] and q.jobs[0].replaced and q.jobs[0].state == "done"


def test_dead_song_does_not_stop_the_rest(make):
    q = make(Fetch({"b": ["gone"]}))
    q.add([job("a"), job("b"), job("c")])
    finished(q)
    assert states(q) == ["done", "failed", "done"]


def test_unexpected_crash_is_contained(make):
    def boom(*a):
        raise ZeroDivisionError("odd")
    q = make(boom)
    q.add([job("a"), job("b")])
    finished(q)
    assert states(q) == ["failed", "failed"]


def test_limit_waits_and_continues(make, monkeypatch):
    monkeypatch.setattr(jobs, "COOLDOWNS", (0.3, 0.3, 0.3))
    f = Fetch({"a": ["limit"]})
    q = make(f)
    q.add([job("a"), job("b")])
    until(lambda: q.hold_reason == "limit")
    assert f.calls == ["a"]
    finished(q)
    assert states(q) == ["done", "done"]


def test_limit_gives_up_in_the_end(make, monkeypatch):
    monkeypatch.setattr(jobs, "COOLDOWNS", (0.05, 0.05, 0.05))
    q = make(Fetch({"a": ["limit"] * 4}))
    q.add([job("a")])
    until(lambda: q.hold_reason == "blocked")
    assert q.paused and states(q) == ["waiting"]
    q.resume()
    finished(q)
    assert states(q) == ["done"]


def test_offline_keeps_queue(make, monkeypatch):
    monkeypatch.setattr(jobs, "OFFLINE_WAIT", 0.05)
    q = make(Fetch({"a": ["offline", "offline"]}))
    q.add([job("a")])
    finished(q)
    assert states(q) == ["done"]


def test_full_disk_stops_everything(make):
    f = Fetch({"a": ["disk"]})
    q = make(f)
    q.add([job("a"), job("b")])
    until(lambda: q.paused)
    time.sleep(0.05)
    assert states(q) == ["failed", "waiting"] and f.calls == ["a"]


def test_pause_and_resume(make):
    q = make(Fetch(hold=0.2))
    q.add([job("a"), job("b")])
    until(lambda: q.jobs[0].state == "downloading")
    q.pause()
    until(lambda: states(q) == ["waiting", "waiting"])
    time.sleep(0.1)
    assert states(q) == ["waiting", "waiting"]
    q.resume()
    finished(q)
    assert states(q) == ["done", "done"]


def test_cancel_one_and_all(make):
    q = make(Fetch(hold=0.3))
    q.add([job("a"), job("b"), job("c")])
    until(lambda: q.jobs[0].state == "downloading")
    q.cancel({q.jobs[1].uid})
    assert q.jobs[1].state == "cancelled"
    q.cancel()
    finished(q)
    assert states(q) == ["cancelled"] * 3
    q.add([job("a")])
    until(lambda: q.jobs[-1].state == "done")


def test_parallel_and_no_duplicates(make, db):
    db.set("parallel", 3)
    f = Fetch(hold=0.05)
    q = make(f)
    q.add([job(str(i)) for i in range(9)])
    q.add([job(str(i)) for i in range(9)])
    finished(q)
    assert f.peak == 3 and len(f.calls) == 9
    db.set("parallel", 1)
    f.peak = 0
    q.log.clear()
    q.add([job(f"x{i}") for i in range(5)])
    finished(q)
    assert f.peak == 1


def test_retry_failed(make):
    q = make(Fetch({"a": ["engine", "engine"]}))
    q.add([job("a")])
    finished(q)
    assert states(q) == ["failed"]
    q.log.clear()
    q.retry()
    finished(q)
    assert states(q) == ["done"]


def test_odd_failure_gets_one_more_go_at_the_end(make):
    f = Fetch({"a": ["engine"], "b": ["gone"]})
    q = make(f)
    q.add([job("a"), job("b"), job("c")])
    finished(q)
    assert f.calls == ["a", "b", "c", "a"]
    assert sorted(states(q)) == ["done", "done", "failed"]


def test_close_is_quick(make):
    q = make(Fetch(hold=30))
    q.add([job("a")])
    until(lambda: q.jobs[0].state == "downloading")
    start = time.time()
    q.close()
    assert time.time() - start < 2


def test_pacer(db):
    clock = [1000.0]
    p = jobs.Pacer(db, lambda: clock[0], lambda a, b: (a + b) / 2)
    started, begin = 0, clock[0]
    while started < 240:
        wait = p.take()
        if wait:
            clock[0] += wait
        else:
            started += 1
    assert 20 * 60 < clock[0] - begin < 40 * 60
    assert p.take() > 60                                 # hourly ceiling reached
    assert jobs.Pacer(db, lambda: clock[0]).take() > 60  # and remembered after a restart
