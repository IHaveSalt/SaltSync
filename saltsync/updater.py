"""Keep yt-dlp current. YouTube changes often, and an old yt-dlp stops working.

New versions come from PyPI, yt-dlp's official package index, over HTTPS, and are
checked against the SHA-256 PyPI publishes. They go in SaltSync's own data folder,
so this works the same for the Windows .exe and for a run from source.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import sys
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path

from . import paths

_NAME = re.compile(r"\d+(?:\.\d+)+")


def _root() -> Path:
    return paths.data_dir() / "engine"


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def bundled_version() -> str:
    from importlib import metadata

    try:
        return metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return "0"


def activate():
    """Use a downloaded yt-dlp if it is newer than the one SaltSync came with.

    Must run before yt_dlp is imported.
    """
    root = _root()
    if not root.is_dir():
        return
    versions = sorted((p for p in root.iterdir() if _NAME.fullmatch(p.name)
                       and (p / "yt_dlp" / "version.py").is_file()), key=lambda p: _key(p.name))
    if versions and _key(versions[-1].name) > _key(bundled_version()):
        sys.path.insert(0, str(versions[-1]))
        versions.pop()
    for old in versions:
        shutil.rmtree(old, ignore_errors=True)


def current_version() -> str:
    from yt_dlp.version import __version__

    return __version__


def _open(url: str, limit: int) -> bytes:
    if not url.startswith(("https://pypi.org/", "https://files.pythonhosted.org/")):
        raise ValueError("Unexpected download address")
    with urllib.request.urlopen(url, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Unexpectedly large download")
    return data


def latest_version() -> str:
    return json.loads(_open("https://pypi.org/pypi/yt-dlp/json", 50_000_000))["info"]["version"]


def is_newer(candidate: str, than: str) -> bool:
    return _key(candidate) > _key(than)


def _wheel(package: str, version: str) -> bytes:
    info = json.loads(_open(f"https://pypi.org/pypi/{package}/{version}/json", 50_000_000))
    for file in info["urls"]:
        if file["packagetype"] == "bdist_wheel" and file["filename"].endswith("-none-any.whl"):
            data = _open(file["url"], 60_000_000)
            if hashlib.sha256(data).hexdigest() != file["digests"]["sha256"]:
                raise ValueError("The download was damaged. Try again.")
            return data
    raise ValueError(f"No download found for {package} {version}")


def install(version: str):
    """Download `version` and the YouTube helper it asks for. Used from the next start."""
    if not _NAME.fullmatch(version):
        raise ValueError("Unexpected version number")
    target = _root() / version
    fresh = _root() / f"new-{version}"
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    try:
        with zipfile.ZipFile(io.BytesIO(_wheel("yt-dlp", version))) as wheel:
            wheel.extractall(fresh)
            meta = next(n for n in wheel.namelist() if n.endswith(".dist-info/METADATA"))
            needs = Parser().parsestr(wheel.read(meta).decode()).get_all("Requires-Dist") or []
        helper = next((m[1] for n in needs
                       if (m := re.match(r"yt-dlp-ejs==([\d.]+)", n))), None)
        if helper:
            with zipfile.ZipFile(io.BytesIO(_wheel("yt-dlp-ejs", helper))) as wheel:
                wheel.extractall(fresh)
        shutil.rmtree(target, ignore_errors=True)
        fresh.rename(target)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
