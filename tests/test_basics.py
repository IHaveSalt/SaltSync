import pytest

from saltsync import links, names
from saltsync.youtube import classify, same_song

PL = "PLexample0123456789abcdefghijklmnop"


@pytest.mark.parametrize("text,kind,ident", [
    (f"https://music.youtube.com/playlist?list={PL}", "playlist", PL),
    (f"https://www.youtube.com/playlist?list={PL}&si=abc", "playlist", PL),
    ("https://music.youtube.com/watch?v=UF7YyN81EUI", "single", "UF7YyN81EUI"),
    ("https://youtu.be/UF7YyN81EUI?si=x", "single", "UF7YyN81EUI"),
    ("youtube.com/shorts/UF7YyN81EUI", "single", "UF7YyN81EUI"),
    ("  <https://m.youtube.com/watch?v=UF7YyN81EUI&t=3s> ", "single", "UF7YyN81EUI"),
    ("https://music.youtube.com/browse/MPREb_nXJfhqcCzIs", "album", "MPREb_nXJfhqcCzIs"),
    ("https://www.youtube.com/watch?v=UF7YyN81EUI&list=RDUF7YyN81EUI", "single", "UF7YyN81EUI"),
])
def test_links(text, kind, ident):
    link = links.parse(text)
    assert (link.kind, link.id) == (kind, ident)


def test_song_inside_playlist_offers_playlist():
    link = links.parse(f"https://www.youtube.com/watch?v=UF7YyN81EUI&list={PL}")
    assert link.kind == "single" and link.playlist_id == PL


@pytest.mark.parametrize("text", [
    "", "hello", "https://evil.com/watch?v=UF7YyN81EUI", "https://youtube.com.evil.com/watch?v=UF7YyN81EUI",
    "file:///etc/passwd", "https://www.youtube.com/@someone", "https://www.youtube.com/",
    "https://www.youtube.com/playlist?list=RDabc", "http://[bad", "https://www.youtube.com/watch?v=short",
    "--exec rm", "https://youtu.be/UF7YyN81EUIx", "https://user@evil.com/youtube.com",
])
def test_bad_links(text):
    with pytest.raises(links.LinkError):
        links.parse(text)


@pytest.mark.parametrize("raw,want", [
    ("🏠 Salt's Special: lofi house", "🏠 Salt's Special\uff1alofi house"),
    ("🇷🇺 ruski yes?", "🇷🇺 ruski yes\uff1f"), ("👨‍👩‍👧 mix", "👨‍👩‍👧 mix"),
    ("../../etc", "\u29f8..\u29f8etc"), ("CON", "_CON"), ("nul.txt", "_nul.txt"),
    ("...", "Untitled"), ("", "Untitled"), (None, "Untitled"), ("end. ", "end"),
    ("a\nb\x00c\u202egpj", "a bcgpj"), ("AC/DC", "AC\u29f8DC"),
])
def test_names(raw, want):
    assert names.clean(raw) == want


def test_long_names_fit_and_stay_whole():
    for text in ("Ж" * 400, "🏠" * 200, "x" * 400, "👨‍👩‍👧" * 50):
        out = names.clean(text)
        assert 0 < len(out.encode()) <= 180 and "\ufffd" not in out


def test_song_name():
    assert names.song_name("Фаина", "На-На") == "На-На - Фаина"
    assert names.song_name("На-На - Фаина", "На-На") == "На-На - Фаина"


@pytest.mark.parametrize("other,ok", [
    (("Фаина", "НА-НА", 211), True), (("Фаина", "Группа На-На", 210), True),
    (("На-На - Фаина", "НА-НА", 211), True), (("Фаина (Official Audio)", "На-На", 211), True),
    (("Фаина (Phonk Remix)", "На-На", 211), False), (("Фаина", "На-На", 280), False),
    (("Моя Фаина", "GAYAZOV$ BROTHER$", 211), False), (("Фаина", "Кто-то Другой", 211), False),
    (("Фаина (Live)", "На-На", 211), False), (("Шляпа", "На-На", 211), False),
    ((None, "На-На", 211), False),
])
def test_same_song(other, ok):
    assert same_song("Фаина", "На-На", 211, *other) is ok


def test_same_song_remaster_and_accents():
    assert same_song("Café del Mar", "Energy 52", 200, "Cafe Del Mar (Remastered)", "Energy 52", 201)
    assert not same_song("Song", None, None, "Song", None, None)


@pytest.mark.parametrize("text,code", [
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "limit"),
    ("Video unavailable. This content isn't available, try again later. The current session has been rate-limited", "limit"),
    ("HTTP Error 429: Too Many Requests", "limit"),
    ("[youtube] oQ2R05kChas: Video unavailable. This video is not available", "gone"),
    ("Sign in to confirm your age. This video may be inappropriate for some users.", "age"),
    ("Private video. Sign in if you've been granted access", "private"),
    ("Failed to resolve 'www.youtube.com' ([Errno -2] Name or service not known)", "offline"),
    ("Unable to connect to proxy: Tunnel connection failed: 403 Forbidden", "offline"),
    ("Requested format is not available", "engine"), ("[Errno 28] No space left on device", "disk"),
    ("This live event will begin in 3 hours.", "live"),
    ("Join this channel to get access to members-only content", "members"), ("weird", "other"),
])
def test_errors(text, code):
    assert classify(text).code == code


def test_only_one_copy_even_after_a_crash(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    from saltsync.app import only_copy
    lock = tmp_path / "running.lock"
    hold = ("import sys, time; sys.path.insert(0, sys.argv[1]); from pathlib import Path; "
            "from saltsync.app import only_copy; keep = only_copy(Path(sys.argv[2])); "
            "print(bool(keep), flush=True); time.sleep(60)")
    root = str(Path(__file__).resolve().parent.parent)
    other = subprocess.Popen([sys.executable, "-c", hold, root, str(lock)], stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline().strip() == "True"
    assert only_copy(lock) is None
    other.kill()
    other.wait()
    mine = only_copy(lock)
    assert mine
    mine.close()
