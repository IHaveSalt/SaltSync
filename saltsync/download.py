"""Download one song or video, tag it, and put it in its folder."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp

from . import names, paths, tags
from .youtube import Entry, base_options, classify

_IMAGE_HOSTS = ("ytimg.com", "googleusercontent.com", "ggpht.com")
_AUDIO = {
    "m4a": ("bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best", "m4a", "192"),
    "opus": ("bestaudio[acodec=opus]/bestaudio/best", "opus", "160"),
    "mp3": ("bestaudio/best", "mp3", "320"),
}
# Rough bytes per second of playing time, for size estimates.
RATES = {"m4a": 16_300, "opus": 16_800, "mp3": 40_200,
         "720": 200_000, "1080": 390_000, "1440": 900_000, "2160": 1_900_000, "best": 1_900_000}


class Cancelled(Exception):
    pass


def get_image(url: str | None, limit=10_000_000) -> bytes | None:
    """Fetch a cover. Only from YouTube's image servers, and never a huge file."""
    parts = urlsplit(url or "")
    host = parts.hostname or ""
    if parts.scheme != "https" or not host.endswith(tuple("." + h for h in _IMAGE_HOSTS)):
        return None
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(limit + 1)
        return data if 0 < len(data) <= limit else None
    except (OSError, ValueError):
        return None


def _no_window() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def make_cover(data: bytes, square: bool) -> bytes | None:
    """Any image to JPEG. Songs get a square cover with YouTube's side bars cut off."""
    # Old 4:3 thumbnails have black bars above and below: remove those first.
    steps = ["crop=iw:'if(lt(abs(iw/ih-4/3),0.01),iw*9/16,ih)'"]
    if square:
        steps.append("crop='min(iw,ih)':'min(iw,ih)'")
    steps.append("scale='min(iw,1200)':-2")
    try:
        done = subprocess.run(
            [paths.ffmpeg_path() or "ffmpeg", "-v", "error", "-i", "pipe:0", "-vf",
             ",".join(steps), "-frames:v", "1", "-q:v", "3", "-f", "mjpeg", "pipe:1"],
            input=data, capture_output=True, timeout=60, **_no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 and done.stdout else None


def cover_for(entry: Entry, square: bool) -> bytes | None:
    choices = [entry.cover, f"https://i.ytimg.com/vi/{entry.play_id}/maxresdefault.jpg",
               f"https://i.ytimg.com/vi/{entry.play_id}/hqdefault.jpg"]
    for url in dict.fromkeys(c for c in choices if c):
        data = get_image(url)
        if data and (jpeg := make_cover(data, square)):
            return jpeg
    return None


def options_for(mode: str, audio_format: str, quality: str) -> dict:
    if mode == "audio":
        wanted, codec, bitrate = _AUDIO[audio_format]
        return {"format": wanted, "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": codec, "preferredquality": bitrate}]}
    if quality in ("720", "1080"):
        # H.264 with AAC plays on everything.
        order = [f"res:{quality}", "vcodec:h264", "acodec:aac"]
    else:
        order = ([] if quality == "best" else [f"res:{quality}"]) + ["acodec:aac"]
    return {"format": "bv*+ba/b", "format_sort": order, "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]}


def _final_path(folder: Path, entry: Entry, ext: str) -> Path:
    # Windows still has programs that fail past 260 characters in a full path.
    room = 250 - len(str(folder)) - len(ext) - 15
    reserve = max(0, 170 - room) if sys.platform == "win32" else 0
    base = names.song_name(entry.title or entry.id, entry.artist, reserve)
    path = folder / f"{base}{ext}"
    if path.exists() and tags.read_id(path) not in (entry.id, entry.play_id):
        path = folder / f"{base} [{entry.id}]{ext}"
    return path


def fetch(entry: Entry, play_id: str, folder: Path, mode: str, settings: dict,
          on_progress, stopped, details=None) -> Path:
    """Download `play_id` as `entry`. Returns the finished file.

    Work happens in a hidden folder beside the music, so a half-finished file never
    looks like a song. Partial downloads stay there and resume after a pause.
    """
    folder.mkdir(parents=True, exist_ok=True)
    kind = settings["audio_format"] if mode == "audio" else settings["video_quality"]
    work = folder / ".saltsync" / f"{play_id}-{mode}-{kind}"
    work.mkdir(parents=True, exist_ok=True)

    def hook(status):
        if stopped():
            raise Cancelled
        total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
        got = status.get("downloaded_bytes") or 0
        on_progress(status["status"], got / total if total else 0, status.get("speed") or 0)

    def finishing(status):
        if status.get("status") == "started":
            on_progress("finishing", 1, 0)

    options = {
        **base_options(settings.get("cookies") or ""),
        **options_for(mode, settings["audio_format"], settings["video_quality"]),
        "outtmpl": {"default": "media.%(ext)s"}, "paths": {"home": str(work)},
        "noplaylist": True, "progress_hooks": [hook], "postprocessor_hooks": [finishing],
        "match_filter": _refuse_live,
    }
    try:
        info = _run(options, f"https://www.youtube.com/watch?v={play_id}")
    except Cancelled:
        raise
    except Exception as error:
        if stopped():
            raise Cancelled from error
        raise classify(error) from error

    wanted = ".mp4" if mode == "video" else "." + _AUDIO[settings["audio_format"]][1]
    media = work / f"media{wanted}"
    if not media.is_file():
        raise classify("Requested format is not available")

    on_progress("finishing", 1, 0)
    entry.year = entry.year or str(info.get("release_year") or "") or None
    entry.album = entry.album or info.get("album")
    if entry.kind == "video" and not entry.year:
        entry.year = (info.get("upload_date") or "")[:4] or None
    entry.duration = entry.duration or int(info.get("duration") or 0) or None
    entry.title = entry.title or info.get("track") or info.get("title")
    entry.artist = entry.artist or info.get("artist") or info.get("channel")
    if details:
        details(entry)
    try:
        tags.write(media, entry, cover_for(entry, square=mode == "audio"))
    except Exception:
        tags.write(media, entry, None)   # an odd cover must not cost us the song
    target = _final_path(folder, entry, wanted)
    try:
        os.replace(media, target)
    except OSError as error:
        raise classify(error) from error
    shutil.rmtree(work, ignore_errors=True)
    return target


def _run(options, url):
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=True)


def _refuse_live(info, *, incomplete=False):
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise yt_dlp.utils.DownloadError("live event will begin later")
    return None


def tidy(folder: Path):
    """Remove the hidden work folder once nothing is left in it."""
    try:
        (folder / ".saltsync").rmdir()
    except OSError:
        pass
