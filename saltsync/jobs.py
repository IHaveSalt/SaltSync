"""The download queue: pacing, pausing, retries and backing off when YouTube asks."""

from __future__ import annotations

import itertools
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from . import download, library
from .store import Store
from .youtube import Entry, Reader, YouTubeError, classify

# yt-dlp's documentation puts YouTube's limit for guests at about 300 videos an hour.
HOURLY_LIMIT = 240
COOLDOWNS = (10 * 60, 30 * 60, 60 * 60)
OFFLINE_WAIT, OFFLINE_TRIES = 30, 20

WAITING, STARTING, DOWNLOADING, FINISHING = "waiting", "starting", "downloading", "finishing"
DONE, FAILED, CANCELLED = "done", "failed", "cancelled"
ACTIVE = (STARTING, DOWNLOADING, FINISHING)
FINAL = ("gone", "private", "members", "age")   # trying again at once won't help
_ids = itertools.count(1)


@dataclass
class Job:
    pid: str
    entry: Entry
    mode: str
    folder: Path
    state: str = WAITING
    percent: float = 0
    speed: float = 0
    error: str = ""
    code: str = ""
    replaced: bool = False
    path: Path | None = None
    uid: int = field(default_factory=lambda: next(_ids))
    tries: int = 0          # times it has already been put back after an odd failure
    old: bool = False       # finished before the current batch began
    stop: str = ""          # "pause" or "cancel" while running


class Pacer:
    """Spaces downloads out. Small batches go quickly, big ones slow down."""

    def __init__(self, store: Store, clock=time.time, rand=random.uniform):
        self._store, self._clock, self._rand = store, clock, rand
        self._lock = threading.Lock()
        self._starts = deque(t for t in store.get("recent_starts") or []
                             if clock() - t < 3600)
        self._next = 0.0

    def take(self) -> float:
        """Seconds to wait before the next download. 0 means go now (and counts it)."""
        with self._lock:
            now = self._clock()
            while self._starts and now - self._starts[0] >= 3600:
                self._starts.popleft()
            if len(self._starts) >= HOURLY_LIMIT:
                return self._starts[0] + 3600 - now
            if now < self._next:
                return self._next - now
            count = len(self._starts)
            low, high = (1, 2) if count < 10 else (3, 6) if count < 50 else (6, 10)
            self._starts.append(now)
            self._next = now + self._rand(low, high)
            self._store.set("recent_starts", list(self._starts))
            return 0


class Queue:
    """Runs jobs on worker threads and reports through `emit(event, payload)`."""

    def __init__(self, store: Store, emit, reader_factory=Reader, fetch=download.fetch):
        self.store, self._emit = store, emit
        self._make_reader, self._fetch = reader_factory, fetch
        self._reader = None
        self._reader_cookies = None
        self._cond = threading.Condition()
        self.jobs: list[Job] = []
        self.paused = False
        self.pacer = Pacer(store)
        self.hold_until = 0.0
        self.hold_reason = ""     # "limit", "offline" or "pace"
        self._limits = self._offline = 0
        self._closing = False
        self._busy = False
        self._threads: list[threading.Thread] = []

    # control
    def settings(self) -> dict:
        return {k: self.store.get(k) for k in
                ("audio_format", "video_quality", "cookies", "album_details", "write_m3u")}

    def add(self, jobs: list[Job]):
        with self._cond:
            waiting = {(j.pid, j.entry.id) for j in self.jobs if j.state in (WAITING, *ACTIVE)}
            fresh = [j for j in jobs if (j.pid, j.entry.id) not in waiting]
            again = {(j.pid, j.entry.id) for j in fresh}
            self.jobs = [j for j in self.jobs if (j.pid, j.entry.id) not in again] + fresh
            if fresh and not self._busy:
                for job in self.jobs:
                    job.old = job.state in (DONE, FAILED, CANCELLED)
            self._busy = self._busy or bool(fresh)
            self._start_threads()
            self._cond.notify_all()
        self._emit("jobs", None)

    def _start_threads(self):
        self._threads = [t for t in self._threads if t.is_alive()]
        for number in range(len(self._threads), max(1, min(3, self.store.get("parallel")))):
            thread = threading.Thread(target=self._work, name=f"download-{number}", daemon=True)
            self._threads.append(thread)
            thread.start()

    def pause(self):
        with self._cond:
            self.paused = True
            for job in self.jobs:
                if job.state in (STARTING, DOWNLOADING):
                    job.stop = "pause"
            self._cond.notify_all()
        self._emit("state", None)

    def resume(self):
        """Carry on, and skip any wait that is counting down."""
        with self._cond:
            self.paused = False
            self.hold_until, self.hold_reason = 0, ""
            self._start_threads()
            self._cond.notify_all()
        self._emit("state", None)

    def cancel(self, uids=None):
        with self._cond:
            for job in self.jobs:
                if uids is not None and job.uid not in uids:
                    continue
                if job.state == WAITING:
                    job.state = CANCELLED
                elif job.state in ACTIVE:
                    job.stop = "cancel"
            if uids is None:
                self.paused = False
                self.hold_until, self.hold_reason = 0, ""
            self._cond.notify_all()
        self._emit("jobs", None)
        self._check_finished()

    def retry(self, uids=None):
        with self._cond:
            for job in self.jobs:
                if job.state in (FAILED, CANCELLED) and (uids is None or job.uid in uids):
                    if uids is None and job.state != FAILED:
                        continue
                    job.state, job.error, job.code = WAITING, "", ""
                    job.percent, job.stop, job.old, job.tries = 0, "", False, 0
                    self._busy = True
            self._start_threads()
            self._cond.notify_all()
        self._emit("jobs", None)

    def clear_finished(self):
        with self._cond:
            self.jobs = [j for j in self.jobs if j.state in (WAITING, *ACTIVE)]
        self._emit("jobs", None)

    def close(self, wait=8):
        with self._cond:
            self._closing = True
            for job in self.jobs:
                if job.state in ACTIVE:
                    job.stop = "pause"
            self._cond.notify_all()
        end = time.time() + wait
        for thread in self._threads:
            thread.join(max(0, end - time.time()))

    def counts(self) -> dict:
        """How the current batch is going."""
        with self._cond:
            out = dict.fromkeys(("waiting", "active", DONE, FAILED, CANCELLED, "replaced"), 0)
            for job in self.jobs:
                if job.old:
                    continue
                out["active" if job.state in ACTIVE else job.state] += 1
                out["replaced"] += job.state == DONE and job.replaced
            return out

    # workers
    def reader(self):
        cookies = self.store.get("cookies") or ""
        with self._cond:
            if self._reader is None or cookies != self._reader_cookies:
                self._reader, self._reader_cookies = self._make_reader(cookies), cookies
            return self._reader

    def _next_job(self) -> Job | None:
        with self._cond:
            while not self._closing:
                now = time.time()
                job = next((j for j in self.jobs if j.state == WAITING), None)
                running = sum(j.state in ACTIVE for j in self.jobs)
                if job and not self.paused and running < max(1, self.store.get("parallel")):
                    if self.hold_until > now:
                        self._cond.wait(min(self.hold_until - now, 5))
                        continue
                    if self.hold_reason:
                        self.hold_reason = ""
                        self._emit("state", None)
                    wait = self.pacer.take()
                    if wait <= 0:
                        job.state, job.stop = STARTING, ""
                        return job
                    if wait > 60:
                        self.hold_until, self.hold_reason = now + wait, "pace"
                        self._emit("state", None)
                        continue
                    self._cond.wait(wait)
                else:
                    self._cond.wait()
            return None

    def _work(self):
        while (job := self._next_job()) is not None:
            self._emit("job", job)
            try:
                self._run(job)
            except download.Cancelled:
                with self._cond:
                    job.state = CANCELLED if job.stop == "cancel" else WAITING
                    job.stop, job.speed = "", 0
            except Exception as error:
                self._failed(job, classify(error))
            with self._cond:
                self._cond.notify_all()
            self._emit("job", job)
            self._check_finished()

    def _run(self, job: Job):
        settings = self.settings()
        reader = self.reader()
        entry = job.entry
        last = [0.0, ""]

        def progress(state, fraction, speed):
            state = FINISHING if state == "finishing" else DOWNLOADING
            now = time.monotonic()
            job.state, job.percent, job.speed = state, fraction, speed
            if state != last[1] or now - last[0] > 0.2:
                last[:] = [now, state]
                self._emit("job", job)

        def attempt(play_id):
            details = reader.add_album_details if settings["album_details"] and \
                job.mode == "audio" else None
            return self._fetch(entry, play_id, job.folder, job.mode, settings, progress,
                               lambda: bool(job.stop) or self._closing, details)

        # For video, the listed upload is the one wanted. For audio, what Music plays.
        order = [entry.play_id, entry.id] if job.mode == "audio" else [entry.id, entry.play_id]
        order = list(dict.fromkeys(order))
        problem, path = None, None
        for play_id in order:
            try:
                path = attempt(play_id)
                entry.play_id = play_id
                break
            except YouTubeError as error:
                problem = problem or error
                if error.code not in ("gone", "private"):
                    raise
        if path is None:
            found = reader.find_replacement(entry, set(order))
            if found is None:
                raise problem
            entry.play_id = found.play_id
            entry.cover = entry.cover or found.cover
            entry.album, entry.album_id = found.album, found.album_id or entry.album_id
            path = attempt(found.play_id)
        with self._cond:
            job.path, job.state, job.percent, job.speed = path, DONE, 1, 0
            job.replaced = entry.swapped
            self._limits = self._offline = 0
        self.store.done(job.pid, entry, job.folder, path.name)

    def _failed(self, job: Job, error: YouTubeError):
        with self._cond:
            job.speed = 0
            if job.stop == "cancel":
                job.state = CANCELLED
                return
            if error.code == "limit":
                if self._limits < len(COOLDOWNS):
                    if self.hold_reason != "limit":   # parallel jobs count as one refusal
                        self.hold_until = time.time() + COOLDOWNS[self._limits]
                        self.hold_reason = "limit"
                        self._limits += 1
                else:
                    self.paused, self._limits = True, 0
                    self.hold_reason = "blocked"
                job.state = WAITING
            elif error.code == "offline" and self._offline < OFFLINE_TRIES:
                self._offline += 1
                self.hold_until, self.hold_reason = time.time() + OFFLINE_WAIT, "offline"
                job.state = WAITING
            elif error.code in ("disk", "folder"):
                self.paused, self.hold_reason = True, error.code
                job.state, job.error, job.code = FAILED, str(error), error.code
            elif error.code in ("engine", "other") and not job.tries and job in self.jobs:
                # Often YouTube refuses once for no lasting reason. Try again after the rest.
                job.tries, job.state, job.percent = 1, WAITING, 0
                self.jobs.remove(job)
                self.jobs.append(job)
            else:
                job.state, job.error, job.code = FAILED, str(error), error.code
        if job.state == FAILED:
            final = error.code in FINAL
            self.store.failed(job.pid, job.entry, str(error), final)
        self._emit("state", None)

    def _check_finished(self):
        with self._cond:
            if not self._busy or any(j.state in (WAITING, *ACTIVE) for j in self.jobs):
                return
            self._busy = False
            jobs = list(self.jobs)
        for pid, folder in {(j.pid, j.folder) for j in jobs}:
            if self.store.playlist(pid) and self.settings()["write_m3u"]:
                library.write_m3u(self.store, pid)
            download.tidy(folder)
        self._emit("finished", self.counts())
