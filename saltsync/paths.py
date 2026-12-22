"""Where SaltSync keeps its own files, and where it finds its helper programs."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"


def data_dir() -> Path:
    override = os.environ.get("SALTSYNC_DATA")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "SaltSync"
    elif sys.platform == "darwin":
        path = Path.home() / "Library/Application Support/SaltSync"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "saltsync"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ffmpeg_path() -> str | None:
    """The bundled ffmpeg, or the system one if the bundle is missing."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def js_runtimes() -> dict[str, dict]:
    """JavaScript runtimes yt-dlp may use. YouTube needs one to unlock its formats.

    Apps started from a desktop menu often lack ~/.deno/bin and similar in PATH,
    so the usual places are checked by hand.
    """
    exe = ".exe" if sys.platform == "win32" else ""
    found: dict[str, dict] = {}
    bundled = Path(getattr(sys, "_MEIPASS", "")) / f"deno{exe}"   # inside the packaged app
    if getattr(sys, "frozen", False) and bundled.is_file():
        return {"deno": {"path": os.fspath(bundled)}}
    try:
        import deno

        found["deno"] = {"path": os.fspath(deno.find_deno_bin())}
    except Exception:
        for candidate in (shutil.which("deno"), Path.home() / ".deno/bin" / f"deno{exe}"):
            if candidate and Path(candidate).is_file():
                found["deno"] = {"path": os.fspath(candidate)}
                break
    node = shutil.which("node")
    if node:
        found["node"] = {"path": node}
    return found or {"deno": {}}
