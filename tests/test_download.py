import os, threading, time
from pathlib import Path

import pytest
import yt_dlp
from mutagen import File
from mutagen.id3 import ID3

from saltsync import download, tags
from saltsync.youtube import Entry, YouTubeError

SETTINGS = {"audio_format": "m4a", "video_quality": "1080", "cookies": ""}


@pytest.fixture
def local(media, monkeypatch):
    """Real yt-dlp downloads and conversions, with only YouTube's answer replaced."""
    base, root = media

    def run(options, url):
        info = {"id": url[-11:], "title": "t", "extractor": "youtube", "extractor_key": "Youtube",
                "webpage_url": url, "duration": 4, "release_year": 1991, "channel": "Bob", "formats": [
                    {"format_id": "140", "url": f"{base}/a.m4a", "ext": "m4a", "acodec": "mp4a.40.2", "vcodec": "none", "abr": 128, "container": "m4a_dash"},
                    {"format_id": "251", "url": f"{base}/a.webm", "ext": "webm", "acodec": "opus", "vcodec": "none", "abr": 140, "container": "webm_dash"},
                    {"format_id": "137", "url": f"{base}/v.mp4", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "none", "height": 360, "width": 640, "container": "mp4_dash"}]}
        with yt_dlp.YoutubeDL(options) as ydl:
            return ydl.process_ie_result(info, download=True)
    monkeypatch.setattr(download, "_run", run)
    png = (root / "cover.png").read_bytes()
    monkeypatch.setattr(download, "get_image", lambda url, limit=0: png)


def entry(**k):
    return Entry(**{**dict(id="oQ2R05kChas", play_id="S03DZ462wOA", title="Фаина", artist="НА-НА, Гость",
                           album="Фаина", duration=4, track=3, cover="x"), **k})


def get(e, folder, mode="audio", stopped=lambda: False, progress=lambda *a: None, **s):
    return download.fetch(e, e.play_id, folder, mode, {**SETTINGS, **s}, progress, stopped)


@pytest.mark.parametrize("fmt,codec", [("m4a", "mp4a"), ("opus", None), ("mp3", None)])
def test_audio_formats(local, tmp_path, fmt, codec):
    folder = tmp_path / "🏠 Salt's Special：lofi house"
    path = get(entry(), folder, audio_format=fmt)
    assert path.name == f"НА-НА, Гость - Фаина.{fmt}"
    audio = File(path)
    assert 3.8 < audio.info.length < 4.3
    if codec:
        assert audio.info.codec.startswith(codec)
        assert audio.tags["trkn"] == [(3, 0)] and audio.tags["\xa9day"] == ["1991"]
        assert audio.tags["\xa9ART"] == ["НА-НА, Гость"] and audio.tags["aART"] == ["НА-НА"]
        assert bytes(audio.tags["covr"][0])[:2] == b"\xff\xd8"
    if fmt == "mp3":
        assert ID3(path).getall("APIC") and str(ID3(path)["TIT2"]) == "Фаина"
    if fmt == "opus":
        assert audio["metadata_block_picture"] and audio["title"] == ["Фаина"]
    assert tags.read_id(path) == "oQ2R05kChas"
    download.tidy(folder)
    assert [p.name for p in folder.iterdir()] == [path.name]


def test_video(local, tmp_path):
    path = get(entry(title="Clip", artist="Bob", kind="video"), tmp_path, "video")
    assert path.suffix == ".mp4" and tags.read_id(path) == "oQ2R05kChas"
    from saltsync import paths
    import subprocess
    log = subprocess.run([paths.ffmpeg_path(), "-i", str(path)], capture_output=True, text=True).stderr
    assert "h264" in log and "aac" in log


def test_cover_is_square(media):
    png = (media[1] / "cover.png").read_bytes()
    from PIL import Image
    import io
    assert Image.open(io.BytesIO(download.make_cover(png, True))).size == (360, 360)
    assert Image.open(io.BytesIO(download.make_cover(png, False))).size == (640, 360)
    assert download.make_cover(b"not an image", True) is None


def test_same_name_different_song_keeps_both(local, tmp_path):
    a = get(entry(), tmp_path)
    b = get(entry(id="bbbbbbbbbbb", play_id="bbbbbbbbbbb"), tmp_path)
    again = get(entry(), tmp_path)
    assert a != b and again == a and a.exists() and b.exists()


def test_bad_cover_keeps_song(local, tmp_path, monkeypatch):
    monkeypatch.setattr(download, "cover_for", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    assert get(entry(), tmp_path).exists()


def test_stop(local, tmp_path):
    with pytest.raises(download.Cancelled):
        get(entry(), tmp_path, stopped=lambda: True)
    assert not [p for p in tmp_path.iterdir() if p.suffix]


def test_unwritable_folder(local, tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("x")
    with pytest.raises(OSError):
        get(entry(), blocked / "sub")


@pytest.mark.parametrize("url", ["http://i.ytimg.com/a.jpg", "https://evil.com/a.jpg",
                                 "https://ytimg.com.evil.com/a", "file:///etc/passwd", None, ""])
def test_covers_only_from_youtube(url):
    assert download.get_image(url) is None
