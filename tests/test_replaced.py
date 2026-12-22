"""The replaced-song problem, using the shape of a real playlist's data (December 2026)."""

import pytest

from saltsync import links, youtube
from saltsync.youtube import Entry, Music, Overview, Reader

OLD, NEW = "oQ2R05kChas", "S03DZ462wOA"
PL = "PLexample0123456789abcdefghijklmnop"


def row(title, artist, album, length, new, old=None, params=None, like=True):
    watch = {"videoId": new, "playlistId": PL, "watchEndpointMusicSupportedConfigs": {
        "watchEndpointMusicConfig": {"musicVideoType": "MUSIC_VIDEO_TYPE_ATV"}}}
    if params:
        watch["params"] = params

    def column(text, endpoint):
        return {"musicResponsiveListItemFlexColumnRenderer": {
            "text": {"runs": [{"text": text, "navigationEndpoint": endpoint}]}}}

    def page(browse, kind):
        return {"browseEndpoint": {"browseId": browse, "browseEndpointContextSupportedConfigs": {
            "browseEndpointContextMusicConfig": {"pageType": kind}}}}
    menu = {"menuRenderer": {"items": [{"menuNavigationItemRenderer": {
        "text": {"runs": [{"text": "Start radio"}]}, "icon": {"iconType": "MIX"},
        "navigationEndpoint": {"watchEndpoint": watch}}}]}}
    if like:
        menu["menuRenderer"]["topLevelButtons"] = [{"likeButtonRenderer": {
            "target": {"videoId": old or new}, "likeStatus": "INDIFFERENT"}}]
    return {"musicResponsiveListItemRenderer": {
        "playlistItemData": {"videoId": new}, "menu": menu,
        "overlay": {"musicItemThumbnailOverlayRenderer": {"content": {"musicPlayButtonRenderer": {
            "playNavigationEndpoint": {"watchEndpoint": watch}}}}},
        "flexColumns": [column(title, {"watchEndpoint": watch}),
                        column(artist, page("UCa", "MUSIC_PAGE_TYPE_ARTIST")),
                        column(album, page("MPREb_x", "MUSIC_PAGE_TYPE_ALBUM"))],
        "fixedColumns": [{"musicResponsiveListItemFixedColumnRenderer": {
            "text": {"runs": [{"text": length}]}}}]}}


ROWS = [row("Седая ночь", "Ласковый Май", "Седая ночь", "5:34", "UF7YyN81EUI"),
        row("Фаина", "НА-НА", "Фаина", "3:32", NEW, OLD, "ogMLb1EyUjA1a0NoYXM%3D")]


@pytest.mark.parametrize("rows", [ROWS, [ROWS[0], row(
    "Фаина", "НА-НА", "Фаина", "3:32", NEW, params="ogMLb1EyUjA1a0NoYXM%3D", like=False)]])
def test_old_id_is_paired_with_new(rows):
    """Works from the like button, and from the encoded play link if that goes."""
    music = Music.__new__(Music)
    music.swaps = {}
    music.note_swaps({"contents": rows})
    assert music.swaps == {OLD: NEW}


def test_odd_data_never_crashes():
    music = Music.__new__(Music)
    music.swaps = {}
    for junk in ({}, None, {"musicResponsiveListItemRenderer": None},
                 {"musicResponsiveListItemRenderer": {"playlistItemData": None}},
                 {"musicResponsiveListItemRenderer": {"flexColumns": [
                     {"watchEndpoint": {"params": "%%%"}}]}}):
        music.note_swaps(junk)
    assert music.swaps == {}


class FakeMusic:
    def __init__(self, listing=None, swaps=None, search=()):
        self.listing, self.swaps, self.results = listing, swaps or {}, list(search)

    def get_playlist(self, *_, **__):
        if self.listing is None:
            raise RuntimeError("down")
        return self.listing

    def search(self, *_, **__):
        return self.results


def reader(monkeypatch, flat, music):
    r = Reader()
    r._music = music
    monkeypatch.setattr(r, "_flat", lambda link: ({"title": "Flat"}, [youtube._from_flat(f) for f in flat]))
    return r


def test_playlist_with_real_parser(monkeypatch):
    from ytmusicapi.parsers.playlists import parse_playlist_items
    listing = {"title": "🇷🇺 ruski yes?", "author": {"name": "Someone"},
               "tracks": parse_playlist_items(ROWS)}
    flat = [{"id": "UF7YyN81EUI", "title": "Седая ночь", "duration": 334, "channel": "Ласковый Май"},
            {"id": OLD, "title": "Фаина", "duration": 211, "channel": "Группа На-На"},
            {"id": "aaaaaaaaaaa", "title": "Holiday vlog", "duration": 600, "channel": "Bob"},
            {"id": "bbbbbbbbbbb", "title": "[Deleted video]"},
            {"id": "UF7YyN81EUI", "title": "Седая ночь", "duration": 334}]
    view = reader(monkeypatch, flat, FakeMusic(listing, {OLD: NEW})).overview(
        links.Link("playlist", PL, True))
    assert view.title == "🇷🇺 ruski yes?" and view.owner == "Someone"
    assert [e.id for e in view.entries] == ["UF7YyN81EUI", OLD, "aaaaaaaaaaa", "bbbbbbbbbbb"]
    faina = view.entries[1]
    assert (faina.play_id, faina.artist, faina.album, faina.duration) == (NEW, "НА-НА", "Фаина", 212)
    assert [e.kind for e in view.entries] == ["song", "song", "video", "video"]
    assert view.entries[3].title is None


def test_music_down_still_lists(monkeypatch):
    flat = [{"id": OLD, "title": "Фаина", "duration": 211, "channel": "Группа На-На"}]
    view = reader(monkeypatch, flat, FakeMusic()).overview(links.Link("playlist", PL))
    assert view.entries[0].kind == "song" and view.note


def test_search_fallback():
    r = Reader()
    r._music = FakeMusic(search=[
        {"videoId": "xxxxxxxxxxx", "title": "Фаина (Phonk Remix)", "artists": [{"name": "НА-НА"}], "duration_seconds": 211},
        {"videoId": NEW, "title": "Фаина", "artists": [{"name": "НА-НА"}], "duration_seconds": 212}])
    dead = Entry(OLD, OLD, "Фаина", "На-На", duration=211)
    assert r.find_replacement(dead, {OLD}).play_id == NEW
    assert r.find_replacement(dead, {OLD, NEW}) is None
    assert r.find_replacement(Entry(OLD, OLD), {OLD}) is None


class Watch(FakeMusic):
    def __init__(self, track, **k):
        super().__init__(**k)
        self.track = track

    def get_watch_playlist(self, **_):
        return {"tracks": [self.track]}


def test_single_needs_only_one_question(monkeypatch):
    r = Reader()
    r._music = Watch({"videoId": NEW, "title": "Фаина", "artists": [{"name": "НА-НА"}], "length": "3:32",
                      "year": "1992", "videoType": "MUSIC_VIDEO_TYPE_ATV", "thumbnail": []})
    monkeypatch.setattr(r, "_extract", lambda *a, **k: pytest.fail("slow route used"))
    e = r.overview(links.Link("single", NEW)).entries[0]
    assert (e.title, e.duration, e.year, e.kind) == ("Фаина", 212, "1992", "song")


def test_dead_single_never_becomes_another_song(monkeypatch):
    """YouTube Music answers a dead link with an unrelated song (seen for real, December 2026)."""
    other = {"videoId": "oCU0Td7YplM", "title": "Korin", "artists": [{"name": "Seyi Vibez"}], "length": "2:27"}
    good = {"videoId": NEW, "title": "Фаина", "artists": [{"name": "НА-НА"}], "duration_seconds": 212}

    def dead(*a, **k):
        raise RuntimeError("Video unavailable. This video is not available")
    for search, title, want in (([good], "Фаина", NEW), ([], "Фаина", None), ([good], "", None)):
        r = Reader()
        r._music = Watch(other, search=search)
        monkeypatch.setattr(r, "_extract", dead)
        monkeypatch.setattr(youtube, "glance", lambda link: (title, "Группа На-На", None))
        if want:
            assert r.overview(links.Link("single", OLD)).entries[0].play_id == want
        else:
            with pytest.raises(youtube.YouTubeError):
                r.overview(links.Link("single", OLD))


def test_list_falls_back_to_the_full_page(monkeypatch):
    calls = []

    class YDL:
        def __init__(self, options): self.options = options
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def extract_info(self, *a, **k):
            calls.append("extractor_args" in self.options)
            if calls[-1]:
                raise RuntimeError("odd layout")
            return {"entries": [{"id": OLD, "title": "x"}]}
    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", YDL)
    assert len(Reader()._flat(links.Link("playlist", PL))[1]) == 1 and calls == [True, False]
