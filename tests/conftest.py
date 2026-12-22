import functools, http.server, os, subprocess, sys, tempfile, threading
from pathlib import Path

import pytest

os.environ["SALTSYNC_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from saltsync import paths, store


@pytest.fixture
def db(tmp_path):
    s = store.Store(tmp_path / "memory.db")
    s.set("folder", str(tmp_path / "Music"))
    yield s
    s.close()


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_): pass


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Real audio and video in the forms YouTube serves, on a local web server."""
    root = tmp_path_factory.mktemp("media")
    ff = [paths.ffmpeg_path(), "-v", "error", "-y"]
    tone = ["-f", "lavfi", "-i", "sine=440:duration=4"]
    pic = ["-f", "lavfi", "-i", "testsrc=size=640x360:rate=24:duration=4"]
    dash = ["-movflags", "+dash+frag_keyframe+empty_moov"]
    subprocess.run([*ff, *tone, "-c:a", "aac", *dash, str(root / "a.m4a")], check=True)
    subprocess.run([*ff, *tone, "-c:a", "libopus", str(root / "a.webm")], check=True)
    subprocess.run([*ff, *pic, "-c:v", "libx264", "-pix_fmt", "yuv420p", *dash,
                    str(root / "v.mp4")], check=True)
    subprocess.run([*ff, *pic, "-frames:v", "1", str(root / "cover.png")], check=True)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_Handler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", root
    server.shutdown()
