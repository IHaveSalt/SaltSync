"""Connects the window to the parts that do the work, without ever blocking it."""

from __future__ import annotations

import html
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from .. import download, jobs, library, links, updater
from ..notify import Notifier
from ..youtube import Overview, Reader, classify, glance


class Core(QObject):
    scanned = Signal(int, object)            # request number, Overview
    scan_failed = Signal(int, str)
    glanced = Signal(int, str, str, str)     # request number, title, owner, cover
    sync_changed = Signal(str, str)          # playlist id, a problem or ""
    checked = Signal(list)                   # [(overview, plan)] with something new
    queue_changed = Signal()                 # rows added, removed or reordered
    job_changed = Signal(object)
    state_changed = Signal()
    finished = Signal(dict)
    library_changed = Signal()
    image_ready = Signal(str)
    update_status = Signal(str, str)         # state, detail
    _event = Signal(str, object)

    def __init__(self, store, reader_factory=Reader, fetch=download.fetch, look=glance):
        super().__init__()
        self.store = store
        self._reader_factory, self._glance = reader_factory, look
        self._scans = ThreadPoolExecutor(3, "scan")   # a new link needn't wait for the last
        self._checks = ThreadPoolExecutor(1, "check")
        self._readers = {}
        self._reader_lock = threading.Lock()
        self._found = []
        self._images = ThreadPoolExecutor(4, "image")
        self._misc = ThreadPoolExecutor(1, "misc")
        self._request = 0
        self._cache: OrderedDict[str, QPixmap | None] = OrderedDict()
        self._loading: set[str] = set()
        self.closing = False
        self.syncing: set[str] = set()
        self._event.connect(self._on_event, Qt.ConnectionType.QueuedConnection)
        self._raw_image.connect(self._store_image, Qt.ConnectionType.QueuedConnection)
        self.queue = jobs.Queue(store, self._event.emit, reader_factory, fetch)
        self.notifier = Notifier(self.queue.cancel, self.queue.pause, self.queue.resume)

    _raw_image = Signal(str, object)

    def close(self):
        self.closing = True
        for pool in (self._scans, self._checks, self._images, self._misc):
            pool.shutdown(wait=False, cancel_futures=True)
        self.notifier.end()     # or Plasma would report a download that broke off
        self.queue.close()

    def reader(self):
        """One reader for all lookups, so introductions to YouTube Music happen once."""
        cookies = self.store.get("cookies") or ""
        with self._reader_lock:
            if cookies not in self._readers:
                self._readers = {cookies: self._reader_factory(cookies)}
            return self._readers[cookies]

    def warm_up(self):
        self._misc.submit(lambda: self.reader().warm_up())

    # ---- looking at a link
    def scan(self, link: links.Link) -> int:
        self._request += 1
        number = self._request

        def work():
            if number != self._request or self.closing:
                return      # a newer link has been pasted since
            try:
                overview = self.reader().overview(link)
                self._adopt(overview)
                self.scanned.emit(number, overview)
            except Exception as error:
                self.scan_failed.emit(number, str(classify(error)))
        def peek():
            seen = self._glance(link)
            if seen and number == self._request and not self.closing:
                self.glanced.emit(number, seen[0], seen[1], seen[2] or "")
        self._images.submit(peek)
        self._scans.submit(work)
        return number

    def drop_scan(self):
        self._request += 1

    def _adopt(self, overview: Overview):
        if overview.is_playlist:
            for mode in ("audio", "video"):
                pid = library.memory_id(overview.link.id, mode)
                library.adopt(self.store, overview, pid,
                              library.suggested_folder(self.store, overview, mode))

    # ---- downloading
    def start(self, overview, plan, mode, playlist_videos, entries=None):
        library.commit(self.store, overview, plan, {"videos": playlist_videos})
        entries = plan.new if entries is None else entries
        self.store.reset(plan.pid, [e.id for e in entries])
        new = [jobs.Job(plan.pid, e, library.mode_of(e, mode, playlist_videos), plan.folder)
               for e in entries]
        if new:
            if self.queue.paused and self.queue.hold_reason in ("disk", "folder"):
                self.queue.resume()
            self.queue.add(new)
        self.library_changed.emit()

    # ---- syncing saved playlists
    def sync(self, pids: list[str]):
        """Check saved playlists. `checked` then offers everything that is new, once."""
        for pid in pids:
            if pid not in self.syncing:
                self.syncing.add(pid)
                self.sync_changed.emit(pid, "")
                self._checks.submit(self._check, pid)

    def _check(self, pid):
        problem = ""
        try:
            saved = self.store.playlist(pid)
            if self.closing or not saved:
                return
            base, _, video = pid.partition("#")
            videos = saved["options"].get("videos", "audio")
            overview = self.reader().overview(links.Link("playlist", base))
            plan = library.make_plan(self.store, overview, "video" if video else "audio",
                                     Path(saved["folder"]), videos)
            if plan.folder_missing:
                problem = "Folder not found. Is the drive connected?"
                return
            library.commit(self.store, overview, plan, saved["options"])
            busy = {j.entry.id for j in list(self.queue.jobs) if j.pid == pid
                    and j.state in (jobs.WAITING, *jobs.ACTIVE)}
            plan.new = [e for e in plan.new if e.id not in busy]
            if plan.new:
                self._found.append((overview, plan))
        except Exception as error:
            problem = str(classify(error))
        finally:
            self.syncing.discard(pid)
            if not self.closing:
                self.sync_changed.emit(pid, problem)
                self.library_changed.emit()
                if not self.syncing:
                    found, self._found = self._found, []
                    self.checked.emit(found)

    # ---- queue events, now on the window's thread
    def _on_event(self, kind, payload):
        if self.closing:
            return
        if kind == "job":
            self.job_changed.emit(payload)
            self._notify_progress()
            if payload.state == jobs.DONE:
                self.library_changed.emit()
        elif kind == "jobs":
            self.queue_changed.emit()
        elif kind == "state":
            self.notifier.suspended(self.queue.paused)
            self.state_changed.emit()
        elif kind == "finished":
            self._notify_finished(payload)
            self.library_changed.emit()
            self.finished.emit(payload)

    def _notify_progress(self):
        if not self.store.get("notify"):
            self.notifier.end()
            return
        counts = self.queue.counts()
        total = sum(counts[k] for k in ("waiting", "active", "done", "failed"))
        active = [j for j in list(self.queue.jobs) if j.state in jobs.ACTIVE]
        if not active:
            return
        self.notifier.start("Downloading from YouTube")
        self.notifier.update(counts["done"] + counts["failed"] + sum(j.percent for j in active),
                             total, html.escape(active[0].entry.title or ""),
                             sum(j.speed for j in active))

    def _notify_finished(self, counts):
        done, failed = counts["done"], counts["failed"]
        text = f"{done} downloaded" + (f", {failed} failed" if failed else "")
        if self.store.get("notify") and (done or failed):
            self.notifier.finish("Downloads finished", text, bool(failed))
        else:
            self.notifier.end()

    # ---- covers
    def image(self, url: str | None) -> QPixmap | None:
        """The picture if it is ready. Otherwise fetches it and signals later."""
        if not url:
            return None
        small = url.replace("w1000-h1000", "w360-h360")
        if small in self._cache:
            self._cache.move_to_end(small)
            return self._cache[small]
        if small not in self._loading and not self.closing:
            self._loading.add(small)
            self._images.submit(self._load_image, small)
        return None

    def _load_image(self, url):
        data = download.get_image(url)
        image = QImage.fromData(data) if data else QImage()
        if not image.isNull():
            # Covers are always shown square, so keep only that part.
            side = min(image.width(), image.height())
            image = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
            if side > 360:
                image = image.scaled(QSize(360, 360), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
        if not self.closing:
            self._raw_image.emit(url, image)

    def _store_image(self, url, image):
        self._loading.discard(url)
        self._cache[url] = None if image.isNull() else QPixmap.fromImage(image)
        while len(self._cache) > 160:
            self._cache.popitem(last=False)
        self.image_ready.emit(url)

    # ---- yt-dlp updates
    def check_update(self, install=False):
        def work():
            try:
                here, latest = updater.current_version(), updater.latest_version()
                if not updater.is_newer(latest, here):
                    self.update_status.emit("current", here)
                elif install:
                    self.update_status.emit("installing", latest)
                    updater.install(latest)
                    self.update_status.emit("installed", latest)
                else:
                    self.update_status.emit("available", latest)
            except Exception as error:
                found = classify(error)
                self.update_status.emit("error", str(found))
        self._misc.submit(work)
