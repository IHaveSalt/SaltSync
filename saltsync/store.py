"""SaltSync's memory: playlists, the songs in them, and settings."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS playlists(
  id TEXT PRIMARY KEY, title TEXT, owner TEXT, folder TEXT NOT NULL, options TEXT,
  cover TEXT, total INTEGER DEFAULT 0, added REAL, synced REAL);
CREATE TABLE IF NOT EXISTS items(
  playlist TEXT NOT NULL, video TEXT NOT NULL, play TEXT, title TEXT, artist TEXT,
  album TEXT, duration INTEGER, position INTEGER, listed INTEGER DEFAULT 1,
  status TEXT DEFAULT 'new', error TEXT, tried REAL, file TEXT, folder TEXT, done REAL,
  PRIMARY KEY(playlist, video));
CREATE INDEX IF NOT EXISTS items_done ON items(done);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""

DEFAULTS = {
    "theme": "salt",
    "folder": "",                 # music
    "video_folder": "",
    "motion": True,
    "audio_format": "m4a",        # m4a, opus, mp3
    "video_quality": "1080",      # 720, 1080, 1440, 2160, best
    "playlist_videos": "audio",   # audio, video, skip
    "parallel": 1,
    "cookies": "",                # "" or a browser name
    "album_details": True,
    "write_m3u": True,
    "notify": True,
    "check_updates": True,
    "last_update_check": 0,
}


class Store:
    """One SQLite file behind a lock, so worker threads can share it."""

    SINGLES = ""   # playlist id used for songs downloaded on their own

    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=15)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self):
        with self._lock:
            self._db.close()

    def _run(self, sql, args=()):
        with self._lock, self._db:
            return self._db.execute(sql, args).fetchall()

    # settings
    def get(self, key):
        rows = self._run("SELECT value FROM settings WHERE key=?", (key,))
        if rows:
            try:
                return json.loads(rows[0]["value"])
            except ValueError:
                pass
        return DEFAULTS.get(key)

    def set(self, key, value):
        self._run("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))

    # playlists
    def playlists(self):
        return [self._playlist(r) for r in self._run(
            "SELECT * FROM playlists ORDER BY added DESC")]

    def playlist(self, pid):
        rows = self._run("SELECT * FROM playlists WHERE id=?", (pid,))
        return self._playlist(rows[0]) if rows else None

    @staticmethod
    def _playlist(row):
        out = dict(row)
        try:
            out["options"] = json.loads(out["options"] or "{}")
        except ValueError:
            out["options"] = {}
        return out

    def save_playlist(self, pid, title, owner, folder, options, cover, total):
        self._run(
            "INSERT INTO playlists(id,title,owner,folder,options,cover,total,added) "
            "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,"
            "owner=excluded.owner,folder=excluded.folder,options=excluded.options,"
            "cover=excluded.cover,total=excluded.total",
            (pid, title, owner, str(folder), json.dumps(options), cover, total, time.time()))

    def set_folder(self, pid, folder):
        self._run("UPDATE playlists SET folder=? WHERE id=?", (str(folder), pid))

    def mark_synced(self, pid):
        self._run("UPDATE playlists SET synced=? WHERE id=?", (time.time(), pid))

    def forget_playlist(self, pid):
        with self._lock, self._db:
            self._db.execute("DELETE FROM items WHERE playlist=?", (pid,))
            self._db.execute("DELETE FROM playlists WHERE id=?", (pid,))

    # items
    def items(self, pid):
        return [dict(r) for r in self._run(
            "SELECT * FROM items WHERE playlist=? ORDER BY listed DESC, position", (pid,))]

    def item(self, pid, video):
        rows = self._run("SELECT * FROM items WHERE playlist=? AND video=?", (pid, video))
        return dict(rows[0]) if rows else None

    def note_items(self, pid, entries):
        """Remember everything a playlist lists right now, downloaded or not.

        Titles are only ever filled in, never blanked: when YouTube later shows
        '[Deleted video]', the saved title is what makes a replacement findable.
        """
        with self._lock, self._db:
            self._db.execute("UPDATE items SET listed=0 WHERE playlist=?", (pid,))
            self._db.executemany(
                "INSERT INTO items(playlist,video,play,title,artist,album,duration,position) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(playlist,video) DO UPDATE SET listed=1,"
                "play=COALESCE(excluded.play,play), title=COALESCE(excluded.title,title),"
                "artist=COALESCE(excluded.artist,artist), album=COALESCE(excluded.album,album),"
                "duration=COALESCE(excluded.duration,duration), position=excluded.position",
                [(pid, e.id, e.play_id, e.title, e.artist, e.album, e.duration, i)
                 for i, e in enumerate(entries)])

    def done(self, pid, entry, folder, file):
        now = time.time()
        self._run(
            "INSERT INTO items(playlist,video,play,title,artist,album,duration,status,tried,file,"
            "folder,done) VALUES(?,?,?,?,?,?,?,'done',?,?,?,?) ON CONFLICT(playlist,video) "
            "DO UPDATE SET play=excluded.play,title=excluded.title,artist=excluded.artist,"
            "album=excluded.album,duration=excluded.duration,status='done',error=NULL,"
            "tried=excluded.tried,file=excluded.file,folder=excluded.folder,done=excluded.done",
            (pid, entry.id, entry.play_id, entry.title, entry.artist, entry.album,
             entry.duration, now, file, str(folder), now))

    def failed(self, pid, entry, error, final):
        """`final` failures wait for a retry; the rest are tried again on the next sync."""
        self._run("UPDATE items SET status=?, error=?, tried=?, play=? "
                  "WHERE playlist=? AND video=? AND status!='done'",
                  ("failed" if final else "new", error, time.time(), entry.play_id, pid, entry.id))

    def same_song(self, pid, old_video, entry):
        """Record that `entry` is a song we already have under an older ID."""
        self._run("UPDATE items SET status='done', file=o.file, folder=o.folder, done=o.done "
                  "FROM (SELECT file,folder,done FROM items WHERE playlist=? AND video=?) AS o "
                  "WHERE playlist=? AND video=?", (pid, old_video, pid, entry.id))

    def reset(self, pid, videos):
        with self._lock, self._db:
            self._db.executemany(
                "UPDATE items SET status='new', error=NULL, file=NULL, done=NULL, tried=NULL "
                "WHERE playlist=? AND video=?", [(pid, v) for v in videos])

    def queue_again(self, pid, videos):
        """Clear old failures. Never touches a song that has finished in the meantime."""
        with self._lock, self._db:
            self._db.executemany(
                "UPDATE items SET status='new', error=NULL, tried=NULL "
                "WHERE playlist=? AND video=? AND status!='done'", [(pid, v) for v in videos])

    def history(self, limit=300):
        return [dict(r) for r in self._run(
            "SELECT i.*, p.title AS playlist_title FROM items i LEFT JOIN playlists p "
            "ON p.id=i.playlist WHERE i.done IS NOT NULL ORDER BY i.done DESC LIMIT ?", (limit,))]
