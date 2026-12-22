"""python -m saltsync --check LINK

Reads a link and downloads from it into a temporary folder, printing each step.
For finding out what is wrong when downloads fail. Nothing is saved or remembered.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from . import __version__, paths, updater


def _find_console():
    """The packaged Windows app has no console of its own, so borrow the one it was typed in."""
    if sys.platform == "win32" and sys.stdout is None:
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):
            sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            print()


def main() -> int:
    _find_console()
    updater.activate()
    from . import download, links
    from .store import DEFAULTS
    from .youtube import Reader, YouTubeError

    args = [a for a in sys.argv[1:] if a != "--check"]
    if not args:
        print(__doc__)
        return 2
    print(f"SaltSync {__version__}, yt-dlp {updater.current_version()}, Python {sys.version.split()[0]}")
    print(f"ffmpeg: {paths.ffmpeg_path()}\nJavaScript: {paths.js_runtimes()}\n")
    try:
        reader = Reader()
        reader.warm_up()
        begin = time.time()
        view = reader.overview(links.parse(args[0]))
        print(f"Read in {time.time() - begin:.1f} seconds")
    except (links.LinkError, YouTubeError) as error:
        print(f"Couldn't read the link: {error}\n{error.__cause__ or ''}")
        return 1
    print(f"{view.title!r} by {view.owner!r}: {len(view.entries)} item(s) {view.note}")
    for e in view.entries[:50]:
        swap = f"  replaced by {e.play_id}" if e.swapped else ""
        print(f"  {e.id}  {e.kind:5}  {e.artist} - {e.title} [{e.album}] {e.duration}s{swap}")

    # Any replaced songs first, as they are the hard case, then up to two ordinary ones.
    swapped = [e for e in view.entries if e.swapped][:3]
    tests = swapped + [e for e in view.entries if not e.swapped][:2]
    bad = 0
    with tempfile.TemporaryDirectory(prefix="saltsync-check-") as folder:
        for number, entry in enumerate(tests):
            if number:
                time.sleep(3)
            try:
                path = download.fetch(entry, entry.play_id, Path(folder), "audio", DEFAULTS,
                                      lambda *_: None, lambda: False, reader.add_album_details)
                print(f"\nOK      {path.name}  {path.stat().st_size / 1e6:.1f} MB  "
                      f"album={entry.album!r} track={entry.track} year={entry.year}")
            except Exception as error:
                bad += 1
                print(f"\nFAILED  {entry.title}: {error}\n        {error.__cause__}")
    print(f"\n{len(tests) - bad} of {len(tests)} test downloads worked.")
    return 1 if bad else 0
