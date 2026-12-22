"""Read songs, videos and playlists from YouTube, and find replaced uploads.

The replaced-song problem: when a label renews a licence, YouTube takes the old
upload down and puts the same recording up under a new ID. A playlist keeps the
old ID. YouTube Music quietly plays the new one, but the ordinary YouTube list
that yt-dlp reads only has the dead one, so the download fails.

YouTube Music's own playlist data contains both IDs, so SaltSync reads the list
from both places and pairs them up. If that ever comes up empty, it searches
YouTube Music for the same title, artist and length.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import unquote, urlencode

os.environ.setdefault("YTDLP_NO_PLUGINS", "1")   # never load code from plugin folders

import yt_dlp
from ytmusicapi import YTMusic

from . import paths
from .links import Link

SONG_TYPES = {"MUSIC_VIDEO_TYPE_ATV", "MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC"}


# ---------------------------------------------------------------- errors

class YouTubeError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_ERRORS = [
    ("limit", r"not a bot|http error 429|too many requests|rate.?limited|try again later",
     "YouTube has asked us to slow down."),
    ("age", r"confirm your age|age.restricted|inappropriate for some users",
     "Age-restricted. Turn on browser cookies in Settings to download it."),
    ("members", r"members.only|join this channel|premium members|requires payment|music premium",
     "Only available to paying members."),
    ("live", r"live event will begin|premieres in|is (?:currently )?live|will begin in|live stream",
     "Live or not out yet. Try again once it has finished."),
    ("private", r"private video|video is private|playlist is private",
     "Private."),
    ("offline", r"getaddrinfo|failed to resolve|name or service|network is unreachable|"
                r"timed? ?out|connection (?:refused|reset|aborted)|remote end closed|"
                r"proxy|certificate|ssl|max retries|newconnectionerror|transporterror|no route to host",
     "Can't reach YouTube. Check your internet connection."),
    ("disk", r"no space left|disk full|errno 28|not enough space",
     "The disk is full."),
    ("folder", r"permission denied|read-only file system|access is denied",
     "Can't write to that folder."),
    ("engine", r"requested format|only images",
     "YouTube didn't offer a usable file. Update yt-dlp in Settings, then retry."),
    ("gone", r"unavailable|not available|isn.t available|been removed|removed by|terminated|"
             r"copyright|does not exist|no longer|deleted",
     "Removed from YouTube, or blocked in your country."),
    ("engine", r"nsig|signature|challenge|unable to extract|"
               r"page needs to be reloaded|failed to extract|http error 403",
     "YouTube changed something. Update yt-dlp in Settings, then retry."),
]


def classify(error: BaseException | str) -> YouTubeError:
    if isinstance(error, YouTubeError):
        return error
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error)).replace("\u2019", "'")
    low = text.lower()
    if isinstance(error, PermissionError):
        return YouTubeError("folder", "Can't write to that folder.")
    for code, pattern, message in _ERRORS:
        if re.search(pattern, low):
            return YouTubeError(code, message)
    text = re.sub(r"^ERROR:\s*", "", text).strip().splitlines()
    return YouTubeError("other", (text[0] if text else "Unknown error")[:200])


# ---------------------------------------------------------------- data

@dataclass
class Entry:
    id: str                       # the ID the playlist holds
    play_id: str                  # the ID that actually plays (the same, unless replaced)
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    album_id: str | None = None
    duration: int | None = None
    kind: str = "song"            # "song" or "video"
    cover: str | None = None
    track: int | None = None
    year: str | None = None

    @property
    def swapped(self) -> bool:
        return self.id != self.play_id


@dataclass
class Overview:
    link: Link
    title: str
    owner: str = ""
    cover: str | None = None
    entries: list[Entry] = field(default_factory=list)
    note: str = ""

    @property
    def is_playlist(self) -> bool:
        return self.link.kind != "single"

    @property
    def duration(self) -> int:
        return sum(e.duration or 0 for e in self.entries)


# ---------------------------------------------------------------- YouTube Music

def _walk(node, key):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v, key)


def _original_id(row: dict) -> tuple[str | None, str | None]:
    """(old ID, playing ID) for one playlist row in YouTube Music's raw data."""
    playing = (row.get("playlistItemData") or {}).get("videoId")
    old = None
    for like in _walk(row, "likeButtonRenderer"):
        old = (like.get("target") or {}).get("videoId") or old
    if not old:
        # The same ID is also tucked inside the play link, as a small encoded field.
        for watch in _walk(row.get("flexColumns") or [], "watchEndpoint"):
            try:
                raw = base64.urlsafe_b64decode(unquote(watch.get("params") or "") + "==")
            except ValueError:
                continue
            if raw[:3] == b"\xa2\x03\x0b" and len(raw) >= 14:
                old = raw[3:14].decode("ascii", "ignore")
    return old, playing


class Music(YTMusic):
    """ytmusicapi, also noting which dead IDs YouTube Music has replaced."""

    def __init__(self):
        super().__init__()
        self.swaps: dict[str, str] = {}

    def _send_request(self, endpoint, body, additionalParams=""):
        response = super()._send_request(endpoint, body, additionalParams)
        self.note_swaps(response)
        return response

    def note_swaps(self, response):
        try:
            for row in _walk(response, "musicResponsiveListItemRenderer"):
                old, playing = _original_id(row)
                if old and playing and old != playing:
                    self.swaps[old] = playing
        except (AttributeError, TypeError):
            pass   # layout changed: the search fallback still works


def big_cover(thumbnails, size=1000) -> str | None:
    if isinstance(thumbnails, dict):
        thumbnails = thumbnails.get("thumbnails")
    if not thumbnails:
        return None
    url = max(thumbnails, key=lambda t: t.get("width") or 0).get("url")
    if url and "googleusercontent.com" in url:
        url = re.sub(r"=(?:w|s)\d+[^/]*$", f"=w{size}-h{size}-l90-rj", url)
    return url


def _artists(track) -> str | None:
    names = [a.get("name") for a in track.get("artists") or [] if a.get("name")]
    return ", ".join(names) or None


def _seconds(track) -> int | None:
    if track.get("duration_seconds"):
        return int(track["duration_seconds"])
    text = track.get("duration") or track.get("length")
    if not text or not re.fullmatch(r"\d+(:\d+)*", text):
        return None
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def _from_music(track, video, play) -> Entry:
    album = track.get("album")
    if isinstance(album, str):
        album = {"name": album}
    kind = track.get("videoType")
    return Entry(
        id=video, play_id=play, title=track.get("title"), artist=_artists(track),
        album=(album or {}).get("name"), album_id=(album or {}).get("id"),
        duration=_seconds(track), kind="video" if kind and kind not in SONG_TYPES else "song",
        cover=big_cover(track.get("thumbnails") or track.get("thumbnail")),
        track=track.get("trackNumber"))


# ---------------------------------------------------------------- yt-dlp

class _Quiet:
    def debug(self, _): pass
    info = warning = error = debug


def base_options(cookies: str = "") -> dict:
    """yt-dlp options shared by every call. No config files, no plugins, no shell."""
    options = {
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(),
        "color": {"stdout": "never", "stderr": "never"},
        "js_runtimes": paths.js_runtimes(),
        "ffmpeg_location": paths.ffmpeg_path(),
        "cachedir": str(paths.data_dir() / "cache"),
        "socket_timeout": 30, "retries": 5, "fragment_retries": 10, "extractor_retries": 2,
        "sleep_interval_requests": 0.75,
    }
    if cookies:
        options["cookiesfrombrowser"] = (cookies, None, None, None)
    return options


_DEAD_TITLES = {"[deleted video]", "[private video]", "[unavailable video]"}


def _strip_topic(name: str | None) -> str | None:
    return re.sub(r" - Topic$", "", name) if name else None


def _from_flat(raw) -> Entry:
    title = raw.get("title")
    if not title or title.lower() in _DEAD_TITLES:
        title = None
    channel = raw.get("channel") or raw.get("uploader") or ""
    duration = raw.get("duration")
    return Entry(
        id=raw["id"], play_id=raw["id"], title=title, artist=_strip_topic(channel) or None,
        duration=int(duration) if duration else None,
        kind="song" if channel.endswith(" - Topic") else "video",
        cover=f"https://i.ytimg.com/vi/{raw['id']}/hq720.jpg")


def merge(flat: list[Entry], tracks: list[Entry], music_ok: bool) -> list[Entry]:
    """Combine YouTube's list with YouTube Music's.

    `flat` decides the order and is complete. `tracks` has better details and the
    IDs that really play. Repeats are dropped.
    """
    by_id = {t.id: t for t in tracks}
    out, seen = [], set()
    for entry in flat:
        if entry.id in seen:
            continue
        seen.add(entry.id)
        track = by_id.get(entry.id)
        if track:
            track.title = track.title or entry.title
            track.artist = track.artist or entry.artist
            track.duration = track.duration or entry.duration
            track.cover = track.cover or entry.cover
            out.append(track)
        else:
            if not music_ok:
                entry.kind = "song"    # can't tell, so don't risk skipping a song
            out.append(entry)
    for track in tracks:
        if track.id not in seen:
            seen.add(track.id)
            out.append(track)
    return out


# ---------------------------------------------------------------- matching

_VERSIONS = {
    "live", "remix", "cover", "karaoke", "instrumental", "acoustic", "slowed", "sped", "speed",
    "reverb", "nightcore", "8d", "demo", "edit", "extended", "radio", "remaster", "remastered",
    "phonk", "mashup", "tribute", "rework", "bootleg", "acapella",
    "кавер", "ремикс", "караоке", "минус", "концерт", "live-версия",
}
# These change nothing a listener would mind when the length matches too.
_HARMLESS = {"remaster", "remastered", "radio", "edit"}


def _words(text: str | None) -> list[str]:
    text = unicodedata.normalize("NFKD", text or "").casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.findall(r"\w+", text)


def _plain(title: str | None) -> list[str]:
    """Title words without '(feat. X)', '[Official Video]' and the like."""
    bare = re.sub(r"[(\[][^)\]]*[)\]]", " ", title or "")
    bare = re.sub(r"\b(?:feat|ft)\b\.?.*$", " ", bare, flags=re.I)
    return _words(bare) or _words(title)


def same_song(title, artist, duration, other_title, other_artist, other_duration,
              tolerance=3) -> bool:
    """True only if title, artist and length all agree and neither is a remix, live cut etc."""
    a, b = _plain(title), _plain(other_title)
    if not a or not b:
        return False
    if a != b:
        # Uploads often read "Artist - Title".
        who = set(_words(artist)) | set(_words(other_artist))
        if [w for w in a if w not in who] != [w for w in b if w not in who] or \
                not [w for w in a if w not in who]:
            return False
    versions = (set(_words(title)) ^ set(_words(other_title))) & _VERSIONS
    if versions - _HARMLESS:
        return False
    who_a, who_b = _words(artist), _words(other_artist)
    if who_a and who_b:
        joined_a, joined_b = "".join(who_a), "".join(who_b)
        small, large = sorted((set(who_a), set(who_b)), key=len)
        if not (small <= large or joined_a in joined_b or joined_b in joined_a or
                _lead(artist) & _lead(other_artist)):
            return False
    if duration and other_duration:
        return abs(duration - other_duration) <= tolerance
    return bool(who_a and who_b)


def _lead(artist: str | None) -> set[str]:
    return {" ".join(_words(p)) for p in re.split(r",|&| x | feat\.? | и ", artist or "")
            if _words(p)}


# ---------------------------------------------------------------- reader

def glance(link: Link) -> tuple[str, str, str | None] | None:
    """Title, owner and cover from YouTube's small public lookup, in a fraction of a second.

    Shown while the full list is still being read.
    """
    if link.kind == "album":
        return None
    query = urlencode({"format": "json", "url": link.url})
    try:
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?{query}", timeout=8) as reply:
            data = json.loads(reply.read(100_000))
        return str(data.get("title") or ""), str(data.get("author_name") or ""), \
            data.get("thumbnail_url")
    except (OSError, ValueError, AttributeError):
        return None


class Reader:
    """Everything that asks YouTube a question."""

    def __init__(self, cookies: str = ""):
        self.cookies = cookies
        self._music: Music | None = None
        self._albums: dict[str, dict | None] = {}
        self._lock = threading.Lock()

    @property
    def music(self) -> Music:
        with self._lock:
            if self._music is None:
                self._music = Music()
            return self._music

    def warm_up(self):
        """Introduce ourselves to YouTube Music now, so the first link is quicker."""
        try:
            self.music.base_headers
        except Exception:
            pass   # offline: it will be tried again when needed

    def _extract(self, url, **extra):
        with yt_dlp.YoutubeDL({**base_options(self.cookies), **extra}) as ydl:
            return ydl.extract_info(url, download=False, process=False)

    # overview
    def overview(self, link: Link) -> Overview:
        if link.kind == "album":
            try:
                album = self.music.get_album(link.id)
                link = Link("playlist", album["audioPlaylistId"], True)
            except Exception as error:
                raise self._explain(error, "That album couldn't be opened.") from error
        if link.kind == "single":
            return self._single(link)
        return self._playlist(link)

    @staticmethod
    def _explain(error, fallback) -> YouTubeError:
        found = classify(error)
        return found if found.code != "other" else YouTubeError("other", fallback)

    def _flat(self, link):
        options = {**base_options(self.cookies), "extract_flat": "in_playlist",
                   "sleep_interval_requests": 0}
        # The web page is large and the list doesn't need it. Private lists do.
        tries = [{}] if self.cookies else [
            {"extractor_args": {"youtubetab": {"skip": ["webpage"]}}}, {}]
        for number, extra in enumerate(tries, 1):
            try:
                with yt_dlp.YoutubeDL({**options, **extra}) as ydl:
                    info = ydl.extract_info(link.url, download=False)
                entries = [_from_flat(e) for e in info.get("entries") or [] if e and e.get("id")]
                if entries or number == len(tries):
                    return info, entries
            except Exception as error:
                if number == len(tries) or classify(error).code in ("offline", "limit"):
                    raise

    def _playlist(self, link: Link) -> Overview:
        info, flat, tracks, listing = {}, [], [], {}
        flat_error = music_error = None
        # Read both lists at the same time.
        with ThreadPoolExecutor(1) as side:
            plain = side.submit(self._flat, link)
            try:
                listing = self.music.get_playlist(link.id, limit=None)
                tracks = self._tracks(listing)
            except Exception as error:   # ytmusicapi raises many kinds; the plain list still works
                music_error = classify(error)
            try:
                info, flat = plain.result()
            except Exception as error:
                flat_error = classify(error)
                if flat_error.code in ("offline", "limit"):
                    raise flat_error from error
        if not flat and not tracks:
            if flat_error or music_error:
                bad = flat_error or music_error
                if bad.code in ("private", "gone"):
                    raise YouTubeError(bad.code, "That playlist is private, or doesn't exist. "
                                       "Set it to Unlisted or Public on YouTube, then try again.")
                raise bad
            raise YouTubeError("empty", "That playlist is empty.")

        title = listing.get("title") or info.get("title") or "Playlist"
        author = listing.get("author")
        owner = (author.get("name") if isinstance(author, dict) else None) \
            or _artists(listing) or info.get("channel") or info.get("uploader") or ""
        if link.id.startswith("OLAK5uy_"):
            title = re.sub(r"^Album - ", "", title)
            owner = owner or (tracks[0].artist if tracks else "") or ""
            if owner and owner.casefold() not in title.casefold():
                title = f"{owner} - {title}"
        entries = merge(flat, tracks, music_error is None)
        note = "" if not music_error else \
            "YouTube Music didn't answer, so replaced songs may take longer to find."
        cover = big_cover(listing.get("thumbnails")) or next(
            (e.cover for e in entries if e.cover), None)
        return Overview(link, title, _strip_topic(owner) or "", cover, entries, note)

    def _tracks(self, listing) -> list[Entry]:
        originals: dict[str, list[str]] = {}
        for old, new in list(self.music.swaps.items()):
            originals.setdefault(new, []).append(old)
        out = []
        for track in listing.get("tracks") or []:
            play = track.get("videoId")
            if not play:
                continue
            for video in originals.get(play) or [play]:
                out.append(_from_music(track, video, play))
        return out

    def _single(self, link: Link) -> Overview:
        # One quick question to YouTube Music answers nearly every link.
        try:
            found = self.music.get_watch_playlist(videoId=link.id, limit=1).get("tracks") or []
        except Exception:
            found = []
        # For a dead video YouTube Music suggests some other song, so the ID must match.
        # Live streams have no length, and need the full check below.
        if found and found[0].get("videoId") == link.id and _seconds(found[0]):
            entry = _from_music(found[0], link.id, link.id)
            entry.year = found[0].get("year")
            entry.cover = entry.cover or f"https://i.ytimg.com/vi/{link.id}/hq720.jpg"
            return Overview(link, entry.title or "Untitled", entry.artist or "", entry.cover, [entry])

        try:
            info = self._extract(link.url, noplaylist=True)
        except Exception as problem:
            error = classify(problem)
            if error.code not in ("gone", "private"):
                raise error from problem
            return self._dead_single(link, error)
        if info.get("live_status") in ("is_live", "is_upcoming"):
            raise YouTubeError("live", "That is a live stream. Try again once it has finished.")
        channel = info.get("channel") or info.get("uploader") or ""
        entry = Entry(
            link.id, link.id, info.get("track") or info.get("title") or "Untitled",
            info.get("artist") or _strip_topic(channel) or None, info.get("album"),
            duration=int(info.get("duration") or 0) or None,
            kind="song" if channel.endswith(" - Topic") else "video",
            cover=info.get("thumbnail") or f"https://i.ytimg.com/vi/{link.id}/hq720.jpg",
            year=str(info.get("release_year") or "") or None)
        return Overview(link, entry.title, entry.artist or "", entry.cover, [entry])

    def _dead_single(self, link: Link, error: YouTubeError) -> Overview:
        """A link to an upload that is gone: find the one that took its place."""
        title, owner, _ = glance(link) or ("", "", None)
        dead = Entry(link.id, link.id, title or None, _strip_topic(owner) or None)
        found = self.find_replacement(dead, {link.id})
        if not found:
            raise error
        return Overview(link, found.title, found.artist or "", found.cover, [found],
                        "This upload was taken down. SaltSync found its replacement.")

    # replacement
    def find_replacement(self, entry: Entry, tried: set[str]) -> Entry | None:
        """Look for the same recording under another ID."""
        if not entry.title:
            return None
        query = f"{entry.artist or ''} {entry.title}".strip()
        for kind in ("songs", "videos"):
            try:
                results = self.music.search(query, filter=kind, limit=20)
            except Exception as error:
                if classify(error).code in ("offline", "limit"):
                    raise classify(error) from error
                continue
            matches = [r for r in results if r.get("videoId") and r["videoId"] not in tried
                       and same_song(entry.title, entry.artist, entry.duration,
                                     r.get("title"), _artists(r), _seconds(r))]
            if matches:
                best = min(matches, key=lambda r: abs(
                    (_seconds(r) or 0) - (entry.duration or 0)) if entry.duration else 0)
                found = _from_music(best, entry.id, best["videoId"])
                found.title = entry.title
                found.artist = entry.artist or found.artist
                found.album = entry.album or found.album
                found.cover = found.cover or entry.cover
                return found
        return None

    # album details
    def add_album_details(self, entry: Entry):
        """Fill in year, track number and the album's own cover. One request per album."""
        if not entry.album_id or (entry.track and entry.year):
            return
        if entry.album_id not in self._albums:
            try:
                self._albums[entry.album_id] = self.music.get_album(entry.album_id)
            except Exception:
                self._albums[entry.album_id] = None
        album = self._albums[entry.album_id]
        if not album:
            return
        entry.year = str(album.get("year") or entry.year or "") or None
        for number, track in enumerate(album.get("tracks") or [], 1):
            if track.get("videoId") in (entry.play_id, entry.id) or \
                    _plain(track.get("title")) == _plain(entry.title):
                entry.track = track.get("trackNumber") or number
                break
