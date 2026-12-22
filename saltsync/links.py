"""Work out what a pasted link points to."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
          "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"}
_VIDEO = re.compile(r"[\w-]{11}")
_LIST = re.compile(r"[\w-]{2,80}")


class LinkError(ValueError):
    """The text is not a link SaltSync can use. The message is shown to the user."""


@dataclass(frozen=True)
class Link:
    kind: str                    # "single", "playlist" or "album"
    id: str
    music: bool = False          # came from YouTube Music
    playlist_id: str | None = None  # a single that was opened from inside a playlist

    @property
    def url(self) -> str:
        if self.kind == "single":
            return f"https://www.youtube.com/watch?v={self.id}"
        return f"https://www.youtube.com/playlist?list={self.id}"


def _endless(list_id: str) -> bool:
    """Mixes and radios are generated on the fly and never end."""
    return list_id.startswith("RD") and not list_id.startswith("RDCLAK")


def parse(text: str) -> Link:
    text = (text or "").strip().strip("<>\"'")
    if not text:
        raise LinkError("Paste a YouTube link first.")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        query = parse_qs(parts.query)
    except ValueError:
        raise LinkError("That isn't a valid link.") from None
    if parts.scheme not in ("http", "https") or host not in _HOSTS:
        raise LinkError("That isn't a YouTube link. SaltSync works with youtube.com, "
                        "youtu.be and music.youtube.com.")

    music = host == "music.youtube.com"
    path = [p for p in parts.path.split("/") if p]
    first = path[0] if path else ""
    video = (query.get("v") or [""])[0]
    if host.endswith("youtu.be") and path:
        video = path[0]
    elif first in ("shorts", "live", "embed", "v") and len(path) > 1:
        video = path[1]
    video = video if _VIDEO.fullmatch(video) else ""

    list_id = (query.get("list") or [""])[0]
    if not _LIST.fullmatch(list_id):
        list_id = ""
    if list_id.startswith("VL"):
        list_id = list_id[2:]

    if video:
        return Link("single", video, music, list_id if list_id and not _endless(list_id) else None)
    if list_id:
        if _endless(list_id):
            raise LinkError("That link is a YouTube mix. Mixes never end, so they can't be "
                            "downloaded. Save it as a playlist and use that link.")
        return Link("playlist", list_id, music)
    if first == "browse" and len(path) > 1:
        if path[1].startswith("MPREb_") and re.fullmatch(r"[\w-]+", path[1]):
            return Link("album", path[1], True)
        if path[1].startswith("VL") and _LIST.fullmatch(path[1][2:]):
            return Link("playlist", path[1][2:], True)
    if first in ("channel", "c", "user") or first.startswith("@"):
        raise LinkError("That link is a channel. Open one of its playlists or videos "
                        "and use that link.")
    raise LinkError("That YouTube link doesn't point to a song, video or playlist.")
