"""Write song details into files, and read back which video a file came from."""

from __future__ import annotations

import base64
import re
from pathlib import Path

from mutagen import File
from mutagen.flac import Picture
from mutagen.id3 import APIC, COMM, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TRCK, TYER
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus

MEDIA = {".m4a", ".mp4", ".mp3", ".opus"}
_SOURCE = re.compile(r"youtube\.com/watch\?v=([\w-]{11})")


def write(path: Path, entry, cover: bytes | None):
    source = f"https://www.youtube.com/watch?v={entry.id}"
    album_artist = (entry.artist or "").split(", ")[0]
    ext = path.suffix.lower()
    if ext in (".m4a", ".mp4"):
        audio = MP4(path)
        if audio.tags is None:
            audio.add_tags()
        fields = {"\xa9nam": entry.title, "\xa9ART": entry.artist, "\xa9alb": entry.album,
                  "aART": album_artist if entry.album else None, "\xa9day": entry.year,
                  "\xa9cmt": source}
        for key, value in fields.items():
            audio.tags.pop(key, None)
            if value:
                audio.tags[key] = [str(value)]
        if entry.track:
            audio.tags["trkn"] = [(int(entry.track), 0)]
        if cover:
            audio.tags["covr"] = [MP4Cover(cover, MP4Cover.FORMAT_JPEG)]
        audio.save()
    elif ext == ".mp3":
        tags = ID3()
        tags.add(TIT2(encoding=1, text=entry.title or ""))
        if entry.artist:
            tags.add(TPE1(encoding=1, text=entry.artist))
        if entry.album:
            tags.add(TALB(encoding=1, text=entry.album))
            tags.add(TPE2(encoding=1, text=album_artist))
        if entry.year:
            tags.add(TDRC(encoding=0, text=str(entry.year)))
            tags.add(TYER(encoding=0, text=str(entry.year)))
        if entry.track:
            tags.add(TRCK(encoding=0, text=str(entry.track)))
        tags.add(COMM(encoding=1, lang="eng", desc="", text=source))
        if cover:
            tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="Cover", data=cover))
        tags.save(path, v2_version=3)   # the version Windows and older players read best
    elif ext == ".opus":
        audio = OggOpus(path)
        audio.delete()
        fields = {"title": entry.title, "artist": entry.artist, "album": entry.album,
                  "albumartist": album_artist if entry.album else None, "date": entry.year,
                  "tracknumber": entry.track, "comment": source}
        for key, value in fields.items():
            if value:
                audio[key] = [str(value)]
        if cover:
            picture = Picture()
            picture.type, picture.mime, picture.data = 3, "image/jpeg", cover
            audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
        audio.save()


def read_id(path: Path) -> str | None:
    """The YouTube ID SaltSync stored in a file, if it was SaltSync that made it."""
    try:
        audio = File(path)
        if audio is None or not audio.tags:
            return None
        if path.suffix.lower() == ".mp3":
            texts = [str(t) for frame in audio.tags.getall("COMM") for t in frame.text]
        elif path.suffix.lower() == ".opus":
            texts = audio.tags.get("comment") or []
        else:
            texts = audio.tags.get("\xa9cmt") or []
        for text in texts:
            match = _SOURCE.search(text)
            if match:
                return match.group(1)
    except Exception:
        pass   # a damaged or foreign file is simply not ours
    return None
