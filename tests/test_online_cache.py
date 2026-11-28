"""The lookup cache (src/musikata_core/online/cache.py; A7.7, R16.8, R13.10): answers kept in the
index's `lookup` table by their request for 30 days, images in files of the root's cache folder,
their size, and Clear lookup cache; through the index's writer thread as the app keeps it, and
through the client, where an answer kept is given again without asking.

Why: R16.8 promises that reopening a dialog doesn't ask again, and R13.10 that Settings shows the
cache's real size and empties it; an answer kept past 30 days, or an image file left behind by a
clear, would break each."""

import os

from fakes import FakeClock, FakeSleep, Recorded

from musikata_core import db
from musikata_core.online import http
from musikata_core.online.cache import Cache

URL = "https://musicbrainz.org/ws/2/release/?query=x"
IMAGE = "https://coverartarchive.org/release/6f1c2a3e-8b4d-4e5f-9a1b-2c3d4e5f6a7b/1-500.jpg"


def plain(tmp_path, clock):
    c = db.connect(str(tmp_path / "musikata.db"))
    db.migrate(c)
    return Cache(lambda: c, lambda fn: fn(c), str(tmp_path / "cache" / "lookup"), clock), c


def test_an_answer_is_kept_by_its_request_and_given_again_for_30_days(tmp_path):
    clock = FakeClock()
    cache, c = plain(tmp_path, clock)
    assert cache.get(URL) is None
    cache.put(URL, b'{"releases": []}', image=False)
    assert cache.get(URL) == b'{"releases": []}'
    assert c.execute("SELECT request, fetched, file, size FROM lookup").fetchall() == [
        (URL, "2026-11-25T12:00:00Z", None, 16)]  # fmt: skip
    clock.advance(days=29, hours=23)
    assert cache.get(URL) == b'{"releases": []}'
    clock.advance(hours=1)
    assert cache.get(URL) is None  # 30 days old: asked again
    cache.put(URL, b"{}", image=False)  # asked again, kept anew
    assert cache.get(URL) == b"{}" and cache.size() == 2


def test_an_image_is_a_file_in_the_cache_folder_beside_the_thumbnails(tmp_path):
    clock = FakeClock()
    cache, c = plain(tmp_path, clock)
    cache.put(IMAGE, b"\xff\xd8 a jpeg", image=True)
    (name,) = os.listdir(tmp_path / "cache" / "lookup")
    assert c.execute("SELECT body, file, size FROM lookup").fetchall() == [(None, name, 9)]
    assert cache.get(IMAGE) == b"\xff\xd8 a jpeg" and IMAGE not in name


def test_an_image_whose_file_is_gone_is_asked_again(tmp_path, caplog):
    cache, _c = plain(tmp_path, FakeClock())
    cache.put(IMAGE, b"jpeg", image=True)
    for name in os.listdir(cache.folder):
        os.remove(os.path.join(cache.folder, name))
    assert cache.get(IMAGE) is None and "can't be read" in caplog.text


def test_answers_past_30_days_are_let_go_of_with_their_files_as_another_is_kept(tmp_path):
    clock = FakeClock()
    cache, c = plain(tmp_path, clock)
    cache.put(IMAGE, b"old jpeg", image=True)
    cache.put(URL, b"old", image=False)
    clock.advance(days=31)
    cache.put("https://lrclib.net/api/get?x", b"new", image=False)
    assert c.execute("SELECT request FROM lookup").fetchall() == [("https://lrclib.net/api/get?x",)]
    assert os.listdir(cache.folder) == []


def test_its_size_is_every_answer_and_image_and_clear_empties_it(tmp_path):
    cache, c = plain(tmp_path, FakeClock())
    assert cache.size() == 0 and cache.clear() == 0  # no folder yet: nothing to clear
    cache.put(URL, b"x" * 1000, image=False)
    cache.put(IMAGE, b"y" * 250_000, image=True)
    open(os.path.join(cache.folder, "left.part"), "wb").close()  # a write a crash left
    assert cache.size() == 251_000
    assert cache.clear() == 251_000
    assert cache.size() == 0 and cache.get(URL) is None and cache.get(IMAGE) is None
    assert os.listdir(cache.folder) == []
    assert c.execute("SELECT count(*) FROM lookup").fetchone() == (0,)


def test_a_file_that_cant_be_removed_is_left_and_logged(tmp_path, caplog, monkeypatch):
    cache, _c = plain(tmp_path, FakeClock())
    cache.put(IMAGE, b"jpeg", image=True)

    def refuse(path):
        raise PermissionError(13, "in use", path)

    monkeypatch.setattr(os, "remove", refuse)
    assert cache.clear() == 4 and "can't be removed" in caplog.text


def test_the_client_asks_once_and_then_reads_the_cache_on_the_indexs_threads(tmp_path):
    """The cache as the app keeps it: read on the asking thread, written by the index's writer."""
    clock = FakeClock()
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        cache = Cache(index.read, lambda fn: index.write(fn).result(), str(tmp_path / "l"), clock)
        net = Recorded(("lrclib", http.Answer(200, b'{"id": 1}')), ("", http.Answer(200, b"img")))
        c = http.Client(lambda s: True, net, cache, clock, FakeSleep(clock))
        lyrics = http.Request("lrclib", "/api/get", (("track_name", "Signal Fires"),))
        cover = http.Request("coverartarchive", "/release/x/1-500.jpg", image=True)
        for _ in range(2):
            assert c.get(lyrics).value == b'{"id": 1}' and c.get(cover).value == b"img"
        assert net.urls == [lyrics.url, cover.url]
        clock.advance(days=30)
        assert c.get(lyrics).ok and len(net.calls) == 3  # R16.8: kept 30 days, then asked again
        assert cache.size() == len(b'{"id": 1}')  # the cover, as old, let go of as it was kept
    finally:
        index.close()
