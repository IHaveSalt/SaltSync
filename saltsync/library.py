"""Decide what needs downloading, by comparing a playlist with what is already here."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from . import download, names, tags
from .store import Store
from .youtube import Entry, Overview, same_song

RETRY_AFTER = 3 * 24 * 3600   # give a removed song another chance every few days


def memory_id(overview_id: str | None, mode: str) -> str:
    """Music and video versions of a playlist are remembered separately."""
    return (overview_id or Store.SINGLES) + ("#video" if mode == "video" else "")


@dataclass
class Plan:
    pid: str
    folder: Path
    new: list[Entry] = field(default_factory=list)
    have: list[Entry] = field(default_factory=list)
    deleted: list[Entry] = field(default_factory=list)    # you removed the file
    waiting: list[Entry] = field(default_factory=list)    # failed for good last time
    skipped: list[Entry] = field(default_factory=list)    # videos, when you skip those
    same: list[tuple[str, Entry]] = field(default_factory=list)
    folder_missing: bool = False

    @property
    def replaced(self) -> int:
        return sum(e.swapped for e in self.new + self.have)


def mode_of(entry: Entry, mode: str, playlist_videos: str) -> str:
    """'audio', 'video' or 'skip' for one entry of a playlist."""
    if mode == "video" or entry.kind != "video":
        return mode
    return playlist_videos


def suggested_folder(store: Store, overview: Overview, mode: str) -> Path:
    base = Path((mode == "video" and store.get("video_folder")) or store.get("folder"))
    if not overview.is_playlist:
        return base
    pid = memory_id(overview.link.id, mode)
    known = store.playlist(pid)
    if known:
        return Path(known["folder"])
    folder = base / names.clean(overview.title, "Playlist")
    taken = {p["folder"] for p in store.playlists()
             if p["id"].split("#")[0] != overview.link.id}
    number = 2
    while str(folder) in taken:
        folder = base / f"{names.clean(overview.title, 'Playlist', 170)} ({number})"
        number += 1
    return folder


def make_plan(store: Store, overview: Overview, mode: str, folder: Path,
              playlist_videos: str = "audio") -> Plan:
    pid = memory_id(overview.link.id if overview.is_playlist else None, mode)
    plan = Plan(pid, folder)
    if overview.is_playlist:
        records = store.items(pid)
    else:
        records = [r for r in [store.item(pid, overview.link.id)] if r]
    by_id = {r["video"]: r for r in records}
    done = [r for r in records if r["status"] == "done"]
    listed = {e.id for e in overview.entries}
    # A song whose old listing has gone from the playlist may be back under a new ID.
    orphans = [r for r in done if r["video"] not in listed]
    known_ids = {i: r for r in done for i in (r["video"], r["play"]) if i}
    plan.folder_missing = overview.is_playlist and bool(done) and not folder.is_dir()
    now = time.time()

    for entry in overview.entries:
        record = by_id.get(entry.id)
        if record:   # YouTube may have dropped these since we last looked
            entry.title = entry.title or record["title"]
            entry.artist = entry.artist or record["artist"]
            entry.album = entry.album or record["album"]
            entry.duration = entry.duration or record["duration"]
        if mode_of(entry, mode, playlist_videos) == "skip" and \
                not (record and record["status"] == "done"):
            plan.skipped.append(entry)
            continue
        if not record or record["status"] != "done":
            twin = known_ids.get(entry.id) or known_ids.get(entry.play_id) or next(
                (r for r in orphans if same_song(
                    entry.title, entry.artist, entry.duration,
                    r["title"], r["artist"], r["duration"], tolerance=2)), None)
            if twin:
                plan.same.append((twin["video"], entry))
                record = twin
        if record and record["status"] == "done":
            places = [folder] if overview.is_playlist else [folder, Path(record["folder"] or folder)]
            present = bool(record["file"]) and any((p / record["file"]).is_file() for p in places)
            (plan.have if present else plan.deleted).append(entry)
        elif record and record["status"] == "failed" and record["play"] == entry.play_id \
                and now - (record["tried"] or 0) < RETRY_AFTER:
            plan.waiting.append(entry)
        else:
            plan.new.append(entry)
    return plan


def adopt(store: Store, overview: Overview, pid: str, folder: Path) -> int:
    """Recognise songs already in the folder, for when SaltSync's memory was lost."""
    if store.items(pid) or not folder.is_dir():
        return 0
    wanted = {i: e for e in overview.entries for i in (e.id, e.play_id)}
    found = {}
    for path in folder.iterdir():
        if path.suffix.lower() in tags.MEDIA and path.is_file():
            if (pid.endswith("#video")) != (path.suffix.lower() == ".mp4"):
                continue
            entry = wanted.get(tags.read_id(path) or "")
            if entry:
                found[entry.id] = (entry, path.name)
    if found:
        store.note_items(pid, overview.entries)
        for entry, name in found.values():
            store.done(pid, entry, folder, name)
    return len(found)


def commit(store: Store, overview: Overview, plan: Plan, options: dict):
    """Save the playlist and everything the plan learned, just before downloading."""
    if not overview.is_playlist:
        return
    store.save_playlist(plan.pid, overview.title, overview.owner, plan.folder, options,
                        overview.cover, len(overview.entries))
    store.note_items(plan.pid, overview.entries)
    for old, entry in plan.same:
        if old != entry.id:
            store.same_song(plan.pid, old, entry)
    store.queue_again(plan.pid, [e.id for e in plan.new])
    store.mark_synced(plan.pid)


def estimate(entries: list[Entry], mode: str, settings: dict, playlist_videos="audio") -> int:
    """A rough size in bytes, from length and typical bitrate."""
    total = 0
    for entry in entries:
        kind = mode_of(entry, mode, playlist_videos)
        if kind == "skip":
            continue
        key = settings["audio_format"] if kind == "audio" else settings["video_quality"]
        total += (entry.duration or 210) * download.RATES[key]
    return total


def write_m3u(store: Store, pid: str):
    """A playlist file that keeps YouTube's order, for music players."""
    playlist = store.playlist(pid)
    if not playlist:
        return
    folder = Path(playlist["folder"])
    lines = ["#EXTM3U"]
    for item in store.items(pid):
        if item["listed"] and item["status"] == "done" and item["file"] \
                and (folder / item["file"]).is_file():
            label = " - ".join(p for p in (item["artist"], item["title"]) if p)
            lines += [f"#EXTINF:{item['duration'] or -1},{label}", item["file"]]
    if len(lines) > 1:
        suffix = " (video)" if pid.endswith("#video") else ""
        name = names.clean(playlist["title"], "Playlist", 160) + suffix + ".m3u8"
        try:
            (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass
