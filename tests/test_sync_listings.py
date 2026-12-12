"""The listings as data (src/musikata_core/sync/listings.py, store's listings.json; A8.11, R20.21,
R20.23): the listings from sets of entries (the same set in any order: the same listings), each
kind (a field, a rating, a place, a trash, files at one path, a playlist's list, a setting, a clock
ahead); three and four computers in one, two of them agreeing; the same two saves over an album
(one listing, each value its songs) and a song only one touched; ids the same on every copy and a
third value making a new one; what is kept when entries are dropped; `listings.json` written and
read back, missing, broken, newer, unreadable, its listings and rows in every wrong shape, and the
fields this version doesn't know kept at every level.

Why: a listing is the only place a value that lost is kept (R20.21: never only in the history,
which may be off). One dropped, merged with another, or named differently on two copies is a choice
a person can't make, or makes twice (testing.md, "Shapes": `sync.listings`)."""

import itertools
import json
import os

import pytest
from syncsim import computer_id, log_id, song_file
from test_sync_merge import BASE, F1, F2, ONE, TWO, T, add, entry, move, song, tags, trash

from musikata_core.sync import listings, merge, store
from musikata_core.sync import log as logs
from musikata_core.sync.listings import Listing, Row, combine, from_file, to_file, worked_out
from musikata_core.sync.merge import land

A, B, C, D = log_id(1), log_id(2), log_id(3), log_id(4)
PA, PB, PC = computer_id(1), computer_id(2), computer_id(3)


def listed(entries, ahead=(), base=BASE):
    """The listings of `entries`, the same in every order."""
    out = worked_out(land(base, entries, ahead).conflicts)
    for order in itertools.permutations(entries):
        assert worked_out(land(base, order, ahead).conflicts) == out
    return out


def test_one_field_set_two_ways_is_one_listing_a_row_per_value_the_latest_first():
    (x,) = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    assert (x.field, x.songs, x.key, x.ahead) == ("year", ((ONE, F1.hash),), None, False)
    assert [(r.value, r.computers, r.entries, r.landed) for r in x.rows] == [
        (2020, (PA,), ((A, 1),), True),
        (2021, (PB,), ((B, 1),), False),
    ]
    assert x.rows[0].time > x.rows[1].time and x.rows[0].songs == ((ONE, F1.hash),)


def test_four_computers_two_agreeing_are_one_listing_of_three_rows():
    entries = [tags(A, 1, 1, year=1), tags(B, 1, 2, year=2), tags(C, 1, 3, year=2)]
    change = song() | {"fields": {"year": 4}}
    entries.append(logs.make(D, 1, logs.NONE, computer_id(4), T + 4, {}, "tags", "", [change]))
    (x,) = listed(entries)
    assert [(r.value, r.computers) for r in x.rows] == [
        (4, (computer_id(4),)),
        (2, (PB, PC)),
        (1, (PA,)),
    ]
    assert x.entries == {(A, 1), (B, 1), (C, 1), (D, 1)}


def test_the_same_two_saves_over_an_album_are_one_listing_each_value_its_songs():
    both = lambda year: [song(ONE, F1) | {"fields": {"year": year}},  # noqa: E731
                         song(TWO, F2) | {"fields": {"year": year}}]  # fmt: skip
    a = entry(A, 1, 0, "tags", *both(2019))
    b = entry(B, 1, 9, "tags", *both(2020))
    (x,) = listed([a, b])
    assert x.songs == ((ONE, F1.hash), (TWO, F2.hash))
    assert [(r.value, r.songs) for r in x.rows] == [(2020, x.songs), (2019, x.songs)]


def test_a_song_only_one_save_touched_takes_its_value_unlisted():
    a = entry(
        A,
        1,
        0,
        "tags",
        song(ONE) | {"fields": {"year": 1}},
        song(TWO, F2) | {"fields": {"year": 1}},
    )
    (x,) = listed([a, tags(B, 1, 9, year=2)])
    assert x.songs == ((ONE, F1.hash),)


def test_one_save_with_values_per_song_against_another_rows_say_each_value_its_songs():
    a = entry(
        A,
        1,
        0,
        "tags",
        song(ONE) | {"fields": {"track": 1}},
        song(TWO, F2) | {"fields": {"track": 2}},
    )
    b = entry(
        B,
        1,
        9,
        "tags",
        song(ONE) | {"fields": {"track": 7}},
        song(TWO, F2) | {"fields": {"track": 7}},
    )
    (x,) = listed([a, b])
    assert [(r.value, [s[0] for s in r.songs], r.landed) for r in x.rows] == [
        (7, [ONE, TWO], True), (1, [ONE], False), (2, [TWO], False),
    ]  # fmt: skip


def test_each_kind_of_listing():
    rating = [entry(A, 1, 0, "rating", song() | {"stars": 5}),
              entry(B, 1, 9, "rating", song() | {"stars": 1})]  # fmt: skip
    place = [move(A, 1, 0, "X/a.flac"), move(B, 1, 9, "Y/b.flac")]
    trashed = [trash(A, 1, 0), tags(B, 1, 9, year=1)]
    files = [add(A, 1, 0, "N/x.flac", "a"), add(B, 1, 9, "N/x.flac", "b")]
    lines = lambda log, x: entry(log, 1, 9 if log == B else 0, "playlist",  # noqa: E731
                                 {"path": "R.m3u8", "lines": x})  # fmt: skip
    plist = [lines(A, [[ONE, F1.hash]]), lines(B, [])]
    setting = [entry(log, 1, t, "settings", {"setting": "tags.history_days", "value": v})
               for log, t, v in ((A, 0, 30), (B, 9, 180))]  # fmt: skip
    got = {}
    for name, es in [("rating", rating), ("place", place), ("trash", trashed), ("files", files),
                     ("list", plist), ("setting", setting)]:  # fmt: skip
        (x,) = listed(es)
        got[name] = (x.field, x.key, [r.value for r in x.rows], [r.landed for r in x.rows])
    assert got == {
        "rating": ("rating", None, [1, 5], [True, False]),
        "place": ("place", None, ["Y/b.flac", "X/a.flac"], [True, False]),
        "trash": ("trash", None, ["tags", "trash"], [True, False]),
        "files": ("files", None,
                  [{"path": "N/x (Laptop).flac", "sha256": song_file("b").sha256, "size": 1,
                    "hash": song_file("b").hash},
                   {"path": "N/x.flac", "sha256": song_file("a").sha256, "size": 1,
                    "hash": song_file("a").hash}],
                  [False, False]),
        "list": ("list", "R.m3u8", [[], [[ONE, F1.hash]]], [True, False]),
        "setting": ("setting", "tags.history_days", [180, 30], [True, False]),
    }  # fmt: skip


def test_two_files_at_one_path_and_a_file_from_before_the_log_has_a_row_with_no_entry():
    (x,) = listed([move(A, 1, 0, TWO)])
    assert x.field == "files" and x.songs == ((TWO, None),)
    assert [(r.computers, r.entries) for r in x.rows] == [((PA,), ((A, 1),)), ((), ())]
    assert x.rows[1].time is None


def test_a_clock_ahead_is_its_own_listing_with_the_value_it_replaced():
    a = tags(A, 1, 10 * 60_000, year=2030)
    (x,) = listed([a], ahead={(A, 1)})
    assert x.ahead and [(r.value, r.entries, r.landed) for r in x.rows] == [
        (2030, ((A, 1),), True), (2019, (), False),
    ]  # fmt: skip
    plain = worked_out(land(BASE, [a, tags(B, 1, 0, year=2000)], {(A, 1)}).conflicts)
    assert sorted(x.ahead for x in plain) == [False, True]


def test_ids_name_the_field_key_and_entries_and_a_third_value_makes_a_new_one():
    a, b = tags(A, 1, 1, year=1), tags(B, 1, 2, year=2)
    (x,) = listed([a, b])
    assert x.id == listings.listing_id("year", None, [(B, 1), (A, 1)])
    (y,) = listed([a, b, tags(C, 1, 3, year=3)])
    assert y.id != x.id
    assert listed([a, b, tags(C, 1, 3, year=3, seen={A: 1, B: 1})]) == []  # fixed by hand


def test_kept_listings_whose_entries_are_held_are_worked_out_again_the_others_stay():
    a, b = tags(A, 1, 1, year=1), tags(B, 1, 2, year=2)
    (x,) = listed([a, b])
    settled = tags(C, 1, 3, year=2, seen={A: 1, B: 1})
    assert combine([x], listed([a, b, settled]), {(A, 1), (B, 1), (C, 1)}) == []
    assert combine([x], [], {(B, 1)}) == [x]  # A's entry dropped: kept as it was
    other = Listing("0" * 64, "genre", x.rows)
    assert combine([x], [other], {(A, 1), (B, 1)}) == [other]


# ---------- listings.json


def doc(*items, **extra):
    return {"format": 1, **extra, "listings": list(items)}


def a_listing(**over):
    x = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])[0]
    return to_file([x])["listings"][0] | over


def test_listings_are_written_and_read_back_the_same():
    xs = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    xs += listed([entry(A, 1, 0, "settings", {"setting": "k", "value": 1}),
                  entry(B, 1, 9, "settings", {"setting": "k", "value": 2})])  # fmt: skip
    xs += listed([tags(A, 1, 10 * 60_000, year=2030)], ahead={(A, 1)})
    kept = from_file(json.loads(json.dumps(to_file(xs))))
    assert kept.listings == tuple(xs) and kept.problems == ()


def test_fields_this_version_doesnt_know_are_kept_at_every_level():
    item = a_listing(later={"x": 1})
    item["rows"][0]["note"] = "kept"
    data = doc(item, newer=[1, 2])
    kept = from_file(data)
    assert kept.extra == {"newer": [1, 2]}
    assert to_file(kept.listings, kept.extra) == data


def test_no_file_holds_no_listings():
    assert from_file(None) == listings.Kept((), {}, ())


@pytest.mark.parametrize(
    "item, problem",
    [
        ("x", "a listing isn't an object"),
        ({"field": "year", "rows": []}, "a listing without its id or field"),
        ({"id": "", "field": "year"}, "a listing without its id or field"),
        ({"id": "i", "field": 3}, "a listing without its id or field"),
        ({"id": "i", "field": "year", "key": 3, "rows": []}, "listing i: its key isn't text"),
        ({"id": "i", "field": "year"}, "listing i: rows isn't a list"),
        ({"id": "i", "field": "year", "songs": "x", "rows": []}, "listing i: songs isn't a list"),
        ({"id": "i", "field": "year", "songs": [{"hash": "h"}], "rows": []},
         "listing i: a song without its path"),
        ({"id": "i", "field": "year", "songs": [{"path": "p", "hash": 1}], "rows": []},
         "listing i: a song's hash isn't text"),
        ({"id": "i", "field": "year", "rows": [{"value": 1}]}, "listing i: fewer than two rows"),
        ({"id": "i", "field": "year", "rows": [{"computers": []}, {"value": 1}]},
         "listing i: a row without its value"),
        ({"id": "i", "field": "year", "rows": ["x", {"value": 1}]},
         "listing i: a row without its value"),
    ],
)  # fmt: skip
def test_a_listing_not_of_its_shape_is_dropped_and_said(item, problem):
    kept = from_file(doc(item, a_listing()))
    assert len(kept.listings) == 1 and kept.problems == (problem,)


@pytest.mark.parametrize(
    "row, problem",
    [
        ({"computers": "x"}, "computers isn't a list"),
        ({"computers": [1]}, "a row's computers aren't ids"),
        ({"entries": {}}, "entries isn't a list"),
        ({"entries": [["a"]]}, "a row's entry isn't a log and a number"),
        ({"entries": [["a", 0]]}, "a row's entry isn't a log and a number"),
        ({"entries": [["a", "1"]]}, "a row's entry isn't a log and a number"),
        ({"entries": [[1, 1]]}, "a row's entry isn't a log and a number"),
        ({"time": "Tuesday"}, "a row's time isn't a time"),
        ({"songs": [3]}, "a song without its path"),
        ({"landed": "yes"}, "a row's landed isn't true or false"),
    ],
)
def test_a_row_not_of_its_shape_drops_its_listing_and_is_said(row, problem):
    item = a_listing()
    item["rows"][0] |= row
    kept = from_file(doc(item))
    assert kept.listings == () and kept.problems == (f"listing {item['id']}: {problem}",)


def test_a_listing_twice_keeps_the_first_and_listings_not_a_list_hold_none():
    one = a_listing()
    kept = from_file(doc(one, one | {"field": "genre"}))
    assert [x.field for x in kept.listings] == ["year"]
    assert kept.problems == (f"listing {one['id']} twice: the first kept",)
    assert from_file({"format": 1, "listings": {}}).problems == ("listings isn't a list",)


def test_a_row_with_neither_time_nor_songs_reads_as_the_value_from_before():
    item = a_listing()
    item["rows"][1] = {"value": 2019, "computers": [], "entries": [], "songs": [], "landed": False}
    (x,) = from_file(doc(item)).listings
    assert x.rows[1] == Row(2019, (), (), None, (), False)


# ---------- the file, through store


def test_store_writes_listings_json_whole_and_reads_it_back(tmp_path):
    root = str(tmp_path)
    found = store.load_listings(root)
    assert (found.state, found.kept.listings, found.writable) == (store.MISSING, (), True)
    xs = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    assert store.save_listings(root, found, xs) == ""
    again = store.load_listings(root)
    assert again.state == store.OK and list(again.kept.listings) == xs


def test_store_keeps_the_files_unknown_fields_and_logs_what_it_drops(tmp_path, caplog):
    root = str(tmp_path)
    os.makedirs(store.sync_dir(root))
    path = store.listings_path(root)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc("bad", a_listing(), later=True), f)
    found = store.load_listings(root)
    assert len(found.kept.listings) == 1 and "a listing isn't an object" in caplog.text
    assert store.save_listings(root, found, list(found.kept.listings)) == ""
    with open(path, encoding="utf-8") as f:
        assert json.load(f)["later"] is True


def test_a_newer_listings_json_is_never_written_over(tmp_path):
    root = str(tmp_path)
    os.makedirs(store.sync_dir(root))
    path, content = store.listings_path(root), b'{"format": 2, "listings": []}'
    with open(path, "wb") as f:
        f.write(content)
    found = store.load_listings(root)
    assert found.state == store.NEWER and not found.writable
    assert store.save_listings(root, found, []) == "listings.json is newer: it isn't written over"
    with open(path, "rb") as f:
        assert f.read() == content


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"",
        b'{"format": 1, "listings": {"a": 1}}',
        b'{"format": 1, "listings": [], "x": NaN}',
        b'{"format": 1, "listings": [], "x": "\\ud800"}',
    ],
    ids=["not json", "empty", "listings an object", "NaN", "a lone surrogate"],
)
def test_a_broken_listings_json_is_set_aside_and_a_fresh_one_written(tmp_path, content):
    """Finding 10: one cut short, not JSON, its listings not a list, or holding what JSON can't
    write back (NaN, a lone surrogate) is set aside as `listings.json.broken`, never lost, and the
    listings worked out now are written fresh."""
    root = str(tmp_path)
    os.makedirs(store.sync_dir(root))
    path = store.listings_path(root)
    with open(path, "wb") as f:
        f.write(content)
    found = store.load_listings(root)
    assert found.state == store.BROKEN and found.writable
    xs = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    assert store.save_listings(root, found, xs) == ""
    with open(path + store.BROKEN_SUFFIX, "rb") as f:
        assert f.read() == content
    assert list(store.load_listings(root).kept.listings) == xs


def test_a_listing_that_cant_be_read_is_carried_through_a_save_untouched(tmp_path):
    """Finding 10: a listing of a shape this version can't read (a bad time in a row, one row)
    is dropped from what it works with but written back as it was, never lost to a save."""
    root = str(tmp_path)
    os.makedirs(store.sync_dir(root))
    odd = a_listing(id="f" * 64)
    odd["rows"][0]["time"] = "2026-13-45T00:00:00Z"
    row = {"value": 1999, "computers": [], "entries": [], "songs": [], "landed": False}
    single = {"id": "e" * 64, "field": "year", "rows": [row]}
    with open(store.listings_path(root), "w", encoding="utf-8") as f:
        json.dump(doc(a_listing(), odd, single), f)
    found = store.load_listings(root)
    assert len(found.kept.listings) == 1 and found.kept.unread == (odd, single)
    assert store.save_listings(root, found, list(found.kept.listings)) == ""
    with open(store.listings_path(root), encoding="utf-8") as f:
        assert json.load(f)["listings"][1:] == [odd, single]


def test_combine_keeps_a_kept_listings_unknown_fields_and_the_listings_of_no_entry():
    """Finding 10: a listing worked out again keeps the fields a later version added to it and
    its rows; and a listing of no entry (one copy's own, "Only on this computer") stays."""
    a, b = tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)
    (x,) = listed([a, b])
    item = to_file([x])["listings"][0]
    item["later"] = "kept"
    item["rows"][0]["note"] = "also"
    (kept,) = from_file(doc(item)).listings
    (again,) = combine([kept], [x], {(A, 1), (B, 1)})
    assert again == x and to_file([again])["listings"][0] == item
    alone = Listing(
        "d" * 64, "only", (Row(1, (), (), None, (), False), Row(2, (), (), None, (), False))
    )
    assert combine([alone], [], {(A, 1)}) == [alone]


def test_a_listings_json_that_cant_be_written_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "write_json", lambda *a: False)
    root = str(tmp_path)
    why = store.save_listings(root, store.load_listings(root), [])
    assert why == f"{store.listings_path(root)} couldn't be written"


def test_an_entrys_time_in_a_row_is_written_as_entries_write_it():
    xs = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    row = to_file(xs)["listings"][0]["rows"][0]
    assert row["time"] == logs.iso(xs[0].rows[0].time)


def test_values_beside_the_files_set_by_the_same_entries_are_a_listing_each():
    items = (merge.Item((A, 1), PA, 1, 1), merge.Item((B, 1), PB, 2, 2))
    found = worked_out([merge.Conflict("setting", None, k, items) for k in ("a", "b")])
    assert sorted(x.key for x in found) == ["a", "b"]


def test_one_saves_values_crossing_over_songs_keep_each_songs_landed_and_lost_value_apart():
    """Finding 9: Desktop numbered two songs 2 and 1, Laptop apart 3 and 2: value 2 landed on one
    song and lost on the other, set by a different computer on each. A row holds a value as it
    stands on its songs (landed or not, and set by which entries), so each song's landed and lost
    values read straight from the rows."""
    one, two = song(ONE, F1), song(TWO, F2)
    a = entry(A, 1, 10, "tags", one | {"fields": {"track": 2}}, two | {"fields": {"track": 1}})
    b = entry(B, 1, 20, "tags", one | {"fields": {"track": 3}}, two | {"fields": {"track": 2}})
    (x,) = listed([a, b])
    rows = {(r.value, r.landed, r.songs, r.entries) for r in x.rows}
    assert rows == {
        (3, True, ((ONE, F1.hash),), ((B, 1),)),
        (2, False, ((ONE, F1.hash),), ((A, 1),)),
        (2, True, ((TWO, F2.hash),), ((B, 1),)),
        (1, False, ((TWO, F2.hash),), ((A, 1),)),
    }


def test_a_trashed_songs_listing_says_so_and_reads_back():
    """Finding 11: a field set two ways on a song trashed since by a copy that saw both: its
    listing says its song was trashed, written and read back so."""
    c3 = entry(C, 1, 5, "trash", song(), seen={A: 1, B: 1})
    (x,) = listed([tags(A, 1, 0, year=1), tags(B, 1, 1, year=2), c3])
    assert x.trashed and x.songs == ((ONE, F1.hash),)
    assert to_file([x])["listings"][0]["trashed"] is True
    assert from_file(json.loads(json.dumps(to_file([x])))).listings == (x,)
