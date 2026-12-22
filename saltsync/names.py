"""File and folder names that are safe on Linux, Windows and phones."""

from __future__ import annotations

import unicodedata

# Windows forbids these. Full-width twins look the same and are allowed everywhere.
_SWAP = {
    ":": "\uff1a", "?": "\uff1f", '"': "\uff02", "/": "\u29f8", "\\": "\u29f9",
    "|": "\uff5c", "*": "\uff0a", "<": "\uff1c", ">": "\uff1e",
}
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{n}{i}" for n in ("COM", "LPT") for i in "0123456789\u00b9\u00b2\u00b3"
}
# Joiners and tag letters that some emoji are built from. Other invisible characters go.
_KEEP = {"\u200d", "\u200c"}


def _cut(text: str, limit: int) -> str:
    """Shorten to `limit` UTF-8 bytes without splitting a character or an emoji."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    text = raw[:limit].decode("utf-8", "ignore")
    while text and (text[-1] in "\u200d\ufe0f" or unicodedata.combining(text[-1])):
        text = text[:-1]
    return text


def clean(name: str | None, fallback: str = "Untitled", limit: int = 180) -> str:
    """Turn any title into one safe file or folder name. Emoji are kept."""
    out = []
    for ch in unicodedata.normalize("NFC", name or ""):
        if ch in _SWAP:
            out.append(_SWAP[ch])
        elif ch in _KEEP or 0xE0020 <= ord(ch) <= 0xE007F or unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Zl", "Zp"):
            out.append(ch)
        elif ch in "\t\n\r":
            out.append(" ")
    # The full-width colon already carries its own space.
    text = " ".join("".join(out).split()).replace("\uff1a ", "\uff1a")
    text = _cut(text, limit).strip(" ").rstrip(". ")
    text = text.lstrip(".") if text.strip(".") else ""
    text = text.strip()
    if not text:
        return fallback
    if text.split(".")[0].strip().upper() in _RESERVED:
        text = "_" + text
    return text


def song_name(title: str, artist: str | None, reserve: int = 0) -> str:
    """'Artist - Title', without repeating an artist the title already starts with."""
    title = title or "Untitled"
    if artist and not title.casefold().startswith(artist.casefold() + " - "):
        title = f"{artist} - {title}"
    return clean(title, limit=max(60, 170 - reserve))
