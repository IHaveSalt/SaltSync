"""What gets downloaded on a second, third and tenth run."""
import time
from pathlib import Path

from saltsync import library, links
from saltsync.youtube import Entry, Overview


def view(*entries, title="🏠 Salt's Special: lofi house", pid="PLx"):
    return Overview(links.Link("playlist", pid), title, "Salt", None, list(entries))


def e(vid, title=None, play=None, artist="A", duration=100, kind="song"):
    vid = vid.ljust(11, "_")
    return Entry(vid, (play or vid).ljust(11, "_"), title or f"T {vid}", artist, duration=duration, kind=kind)


def sync(db, overview, mode="audio", videos="audio", download=True, fail=()):
    folder = library.suggested_folder(db, overview, mode)
    library.adopt(db, overview, library.memory_id(overview.link.id, mode), folder)
    plan = library.make_plan(db, overview, mode, folder, videos)
    library.commit(db, overview, plan, {})
    if download:
        folder.mkdir(parents=True, exist_ok=True)
        for x in plan.new:
            if x.id in fail:
                db.failed(plan.pid, x, "Removed", True)
            else:
                (folder / f"{x.id}.m4a").write_text("x")
                db.done(plan.pid, x, folder, f"{x.id}.m4a")
    return plan


def ids(entries):
    return [x.id.strip("_") for x in entries]


def test_only_new_songs(db):
    assert ids(sync(db, view(e("a"), e("b"))).new) == ["a", "b"]
    assert ids(sync(db, view(e("a"), e("b"), e("c"))).new) == ["c"]
    assert not sync(db, view(e("a"), e("b"), e("c"))).new


def test_folder_name_and_rename(db):
    plan = sync(db, view(e("a")))
    assert plan.folder.name == "🏠 Salt's Special：lofi house"
    again = sync(db, view(e("a"), title="New name"))
    assert again.folder == plan.folder and not again.new


def test_two_playlists_same_title(db):
    a, b = sync(db, view(e("a"))), sync(db, view(e("a"), pid="PLy"))
    assert a.folder != b.folder and ids(b.new) == ["a"]


def test_deleted_file_stays_deleted_until_asked(db):
    plan = sync(db, view(e("a"), e("b")))
    next(plan.folder.glob("a*")).unlink()
    again = sync(db, view(e("a"), e("b")))
    assert ids(again.deleted) == ["a"] and not again.new
    db.reset(plan.pid, [again.deleted[0].id])
    assert ids(sync(db, view(e("a"), e("b"))).new) == ["a"]


def test_removed_from_playlist_keeps_file(db):
    plan = sync(db, view(e("a"), e("b")))
    sync(db, view(e("b")))
    assert next(plan.folder.glob("a*")).exists()
    assert not sync(db, view(e("a"), e("b"))).new


def test_replaced_after_download_not_fetched_twice(db):
    sync(db, view(e("old", "Фаина", artist="На-На", duration=211)))
    assert not sync(db, view(e("old", "Фаина", play="new", artist="НА-НА", duration=212))).new
    # the playlist itself now lists only the new ID
    plan = sync(db, view(e("new", "Фаина", artist="НА-НА", duration=212)))
    assert not plan.new and ids(plan.have) == ["new"]
    assert not sync(db, view(e("new", "Фаина", artist="НА-НА", duration=212))).new


def test_similar_songs_both_kept(db):
    """Same title and length, both still listed: two different entries, so both are wanted."""
    assert len(sync(db, view(e("a", "Intro"), e("b", "Intro"))).new) == 2


def test_failed_song_waits_then_retries_when_replaced(db):
    sync(db, view(e("a")), fail={e("a").id})
    assert ids(sync(db, view(e("a")), download=False).waiting) == ["a"]
    assert ids(sync(db, view(e("a", play="z")), download=False).new) == ["a"]
    db._run("UPDATE items SET status='failed', tried=?", (time.time() - 4 * 86400,))
    assert ids(sync(db, view(e("a", play="z")), download=False).new) == ["a"]


def test_deleted_title_is_remembered(db):
    sync(db, view(e("a", "Lost Song")), download=False)
    gone = Entry("a".ljust(11, "_"), "a".ljust(11, "_"))
    plan = sync(db, view(gone), download=False)
    assert plan.new[0].title == "Lost Song" and plan.new[0].duration == 100


def test_videos_inside_playlist(db):
    mixed = view(e("a"), e("v", kind="video"))
    assert ids(sync(db, mixed, videos="skip").skipped) == ["v"]
    assert ids(sync(db, mixed, videos="audio").new) == ["v"]
    assert library.mode_of(mixed.entries[1], "audio", "video") == "video"
    assert len(sync(db, mixed, mode="video").new) == 2     # video copy has its own memory


def test_missing_drive_is_noticed(db, tmp_path):
    plan = sync(db, view(e("a")))
    plan.folder.rename(tmp_path / "moved")
    again = library.make_plan(db, view(e("a"), e("b")), "audio", plan.folder)
    assert again.folder_missing
    db.set_folder(plan.pid, tmp_path / "moved")
    fixed = library.make_plan(db, view(e("a"), e("b")), "audio", tmp_path / "moved")
    assert ids(fixed.have) == ["a"] and ids(fixed.new) == ["b"]


def test_memory_rebuilt_from_files(db, media, tmp_path):
    from saltsync import tags
    import shutil
    folder = Path(db.get("folder")) / "Mix"
    folder.mkdir(parents=True)
    shutil.copy(media[1] / "a.m4a", folder / "whatever.m4a")
    tags.write(folder / "whatever.m4a", e("a"), None)
    (folder / "notes.txt").write_text("x")
    (folder / "broken.mp3").write_text("x")
    plan = sync(db, view(e("a"), e("b"), title="Mix"), download=False)
    assert ids(plan.have) == ["a"] and ids(plan.new) == ["b"]


def test_m3u(db):
    plan = sync(db, view(e("b", "Two"), e("a", "One")))
    library.write_m3u(db, plan.pid)
    text = next(plan.folder.glob("*.m3u8")).read_text(encoding="utf-8")
    assert text.index("Two") < text.index("One") and "#EXTINF:100,A - Two" in text


def test_large_playlist_is_quick(db):
    big = view(*[e(f"s{i}", f"Song {i}") for i in range(3000)])
    sync(db, big, download=False)
    start = time.time()
    for x in big.entries[:2500]:
        db.done("PLx", x, "/nowhere", "f")
    start = time.time()
    library.make_plan(db, view(*[e(f"n{i}", f"Song {i}") for i in range(500)]), "audio", Path("/nowhere"))
    assert time.time() - start < 20


def test_estimate(db):
    s = {"audio_format": "m4a", "video_quality": "1080"}
    size = library.estimate([e("a", duration=200)] * 200, "audio", s)
    assert 500e6 < size < 800e6


def test_music_and_video_have_their_own_folders(db, tmp_path):
    db.set("video_folder", str(tmp_path / "Videos"))
    x = view(e("a"))
    assert library.suggested_folder(db, x, "audio").parent == tmp_path / "Music"
    assert library.suggested_folder(db, x, "video").parent == tmp_path / "Videos"
