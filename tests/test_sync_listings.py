"""The listings as data (src/musikata_core/sync/listings.py, store's listings.json; A8.11, R20.21,
R20.23): the listings from sets of entries (the same set in any order: the same listings), each
kind (a field, a rating, a place, a trash, files at one path, a playlist's list, a setting, a clock
ahead); three and four computers in one, two of them agreeing; the same two saves over an album
(one listing, each value its songs) and a song only one touched; ids the same on every copy and a
third value making a new one; what is kept when entries are dropped; `listings.json` written and
read back, missing, broken, newer, unreadable, its listings and rows in every wrong shape, and the
fields this version doesn't know kept at every level. Choices (#180): a table of every kind of
listing by every row chosen (closed, its value landed; listed again by a value set apart; settled
two ways apart, the latest, files at one path all kept; undone, listed again as it was), the one
shape (the many-deletes hold's too), the listings a choice closes when its entries are gone,
Hypothesis over any order of entries holding choices and Undos, and the simulation's copies
choosing apart.

Why: a listing is the only place a value that lost is kept (R20.21: never only in the history,
which may be off). One dropped, merged with another, or named differently on two copies is a choice
a person can't make, or makes twice; a choice that closes what its copy hadn't seen loses a value
no one chose against (testing.md, "Shapes": `sync.listings`)."""

import itertools
import json
import os
import random

import pytest
from fakes import root_json
from hypothesis import given, settings
from hypothesis import strategies as st
from syncsim import computer_id, log_id, song_file
from test_sync_merge import (
    BASE,
    F1,
    F2,
    ONE,
    SONGS,
    TWO,
    T,
    add,
    entry,
    move,
    origins,
    song,
    tags,
    trash,
)
from test_sync_merge import KINDS as KINDS_OF_CHANGE
from test_sync_merge import change as change_of

from musikata_core.sync import listings, merge, store
from musikata_core.sync import log as logs
from musikata_core.sync.listings import Listing, Row, combine, from_file, to_file, worked_out
from musikata_core.sync.merge import land

A, B, C, D = log_id(1), log_id(2), log_id(3), log_id(4)
PA, PB, PC = computer_id(1), computer_id(2), computer_id(3)
KINDS_OF_CHANGE = KINDS_OF_CHANGE[:16]  # those of one copy's library: no join, settle, missing


@pytest.fixture(autouse=True)
def rooted(tmp_path):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    root_json(tmp_path)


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


# ---------- a choice (settle) and its Undo (unsettle)


def settle(log, n, time, x, value, seen, songs=None):
    """A `settle` of listing `x` choosing `value`, made after seeing `seen`."""
    return entry(log, n, time, "settle", listings.settle_change(x, value, songs), seen=seen)


def unsettle(log, n, time, ref, x, seen):
    return entry(log, n, time, "unsettle", listings.unsettle_change(ref, x), seen=seen)


def seen_of(entries):
    out = {}
    for e in entries:
        out[e.log] = max(out.get(e.log, 0), e.n)
    return out


def at(out, h=F1.hash):
    """Where the song of audio `h` is (None: in the trash)."""
    return next((p for p, f in out.library.files.items() if f.hash == h), None)


def value_of(scope, key):
    return lambda out: out.library.values.get((scope, key))


def _kinds():
    """Every kind of listing: the entries that make it (A's and B's apart), its field, a third
    value set apart from a choice (by what was chosen), what the library holds of it, and what it
    holds once a row is chosen."""

    def valued(kind, a, b, third, scope, key, field_=None):
        es = [entry(A, 1, 0, kind, a), entry(B, 1, 9, kind, b)]
        return dict(entries=es, field=field_ or scope, third=lambda v: entry(B, 2, 40, kind, third),
                    get=value_of(scope, key), want=lambda v: v)  # fmt: skip

    year = lambda out: out.library.files[at(out)].fields.get("year")  # noqa: E731
    rated = lambda log, n, t, s: entry(log, n, t, "rating", song() | {"stars": s})  # noqa: E731
    out_of = lambda k: entry(  # noqa: E731
        B if k else A, 2 if k == 2 else 1, (0, 9, 40)[k], "outside",
        {**song(), "sha256": f"{k}" * 64, "nonsound": f"n{k}"})  # fmt: skip
    files = lambda out: sorted(f.sha256 for p, f in out.library.files.items()  # noqa: E731
                               if p.startswith("N/"))  # fmt: skip
    trashed = [tags(A, 1, 0, year=1), tags(B, 1, 1, year=2),
               entry(D, 1, 5, "trash", song(), seen={A: 1, B: 1})]  # fmt: skip
    return {
        "year": dict(entries=[tags(A, 1, 0, year=2020), tags(B, 1, 9, year=2021)], field="year",
                     third=lambda v: tags(B, 2, 40, year=1999), get=year, want=lambda v: v),
        "rating": dict(entries=[rated(A, 1, 0, 5), rated(B, 1, 9, 1)], field="rating",
                       third=lambda v: rated(B, 2, 40, 2),
                       get=lambda out: out.library.files[ONE].fields.get("rating"),
                       want=lambda v: v),
        "outside": dict(entries=[out_of(0), out_of(1)], field="outside",
                        third=lambda v: out_of(2),
                        get=lambda out: [out.library.files[ONE].sha256,
                                         out.library.files[ONE].nonsound],
                        want=list),
        "place": dict(entries=[move(A, 1, 0, "X/a.flac"), move(B, 1, 9, "Y/b.flac")],
                      field="place", third=lambda v: move(B, 2, 40, "Z/c.flac", "Y/b.flac"),
                      get=at, want=lambda v: v),
        "trash": dict(entries=[trash(A, 1, 0), tags(B, 1, 9, year=1)], field="trash",
                      third=lambda v: tags(B, 2, 40, year=7) if v == "trash" else trash(B, 2, 40),
                      get=lambda out: at(out) is None, want=lambda v: v == "trash"),
        "files": dict(entries=[add(A, 1, 0, "N/x.flac", "a"), add(B, 1, 9, "N/x.flac", "b")],
                      field="files", third=lambda v: add(B, 2, 40, "N/x.flac", "c"),
                      get=files, want=lambda v: [f["sha256"] for f in v]),
        "setting": valued("settings", {"setting": "k", "value": 30}, {"setting": "k", "value": 9},
                          {"setting": "k", "value": 1}, "setting", "k"),
        "excluded": valued("exclude", {"path": "Old"}, {"path": "Old"}, {"path": "Old"},
                           "excluded", "Old") | dict(entries=[
                               entry(A, 1, 0, "exclude", {"path": "Old"}),
                               entry(B, 1, 9, "include", {"path": "Old"})],
                               third=lambda v: entry(B, 2, 40, ("exclude", "include")[v],
                                                     {"path": "Old"})),
        "dismissed": valued("restore", {"key": "k"}, {"key": "k"}, {"key": "k"}, "dismissed",
                            "k") | dict(entries=[entry(A, 1, 0, "dismiss", {"key": "k"}),
                                                 entry(B, 1, 9, "restore", {"key": "k"})],
                                        third=lambda v: entry(B, 2, 40, ("dismiss", "restore")[v],
                                                              {"key": "k"})),
        "rule": valued("rule", {"path": "S.m3u8", "rule": {"rating": 4}},
                       {"path": "S.m3u8", "rule": {"rating": 2}},
                       {"path": "S.m3u8", "rule": {"rating": 1}}, "rule", "S.m3u8"),
        "colour": valued("colour", {"computer": PA, "colour": "#111111"},
                         {"computer": PA, "colour": "#222222"},
                         {"computer": PA, "colour": "#333333"}, "colour", PA),
        "list": valued("playlist", {"path": "R.m3u8", "lines": [[ONE, F1.hash]]},
                       {"path": "R.m3u8", "lines": []},
                       {"path": "R.m3u8", "lines": [[TWO, F2.hash]]}, "list", "R.m3u8"),
        "ahead": dict(entries=[tags(A, 1, 10 * 60_000, year=2030)], ahead={(A, 1)}, field="year",
                      third=lambda v: tags(B, 1, 40, year=1999), get=year, want=lambda v: v),
        "trashed": dict(entries=trashed, field="year", third=lambda v: tags(B, 2, 40, year=7),
                        get=lambda out: None, want=lambda v: None),
    }  # fmt: skip


KINDS = _kinds()


def of_field(xs, name):
    return [x for x in xs if x.field == name]


def values(x):
    return sorted(merge.canonical(r.value) for r in x.rows)


def choice(k, row):
    """The value a choice of `row` names: for files at one path the files kept, that one."""
    return [row.value] if k["field"] == "files" else row.value


@pytest.mark.parametrize("kind", list(KINDS))
def test_each_listing_closed_by_a_choice_of_each_row_its_value_landed(kind):
    """A8.11, R20.23: a `settle` made after seeing the listing closes it, whichever row it
    chooses, and the library holds the value chosen (files at one path: the files kept)."""
    k = KINDS[kind]
    es, ahead = k["entries"], k.get("ahead", ())
    (x,) = of_field(listed(es, ahead), k["field"])
    for row in x.rows:
        s = settle(C, 1, 20, x, choice(k, row), seen_of(es))
        assert of_field(listed([*es, s], ahead), k["field"]) == []
        assert k["get"](land(BASE, [*es, s], ahead)) == k["want"](choice(k, row))


@pytest.mark.parametrize("kind", list(KINDS))
def test_each_listing_with_a_value_set_apart_from_its_choice_is_listed_again(kind):
    """A choice closes only what its copy had seen: a value set apart from it (by a copy that
    hadn't seen the choice) lists it again on every copy, the value chosen one of its rows and
    the values the choice had seen gone; files at one path, a third file added apart."""
    k = KINDS[kind]
    es, ahead = k["entries"], k.get("ahead", ())
    (x,) = of_field(listed(es, ahead), k["field"])
    for row in x.rows:
        s = settle(C, 1, 20, x, choice(k, row), seen_of(es))
        third = k["third"](row.value)
        (y,) = of_field(listed([*es, s, third], ahead), k["field"])
        assert y.id != x.id
        if kind == "files":  # the file kept and the third, the other in the trash
            kept = {f["sha256"] for f in (r.value for r in y.rows)}
            assert row.value["sha256"] in kept and third.obj["changes"][0]["sha256"] in kept
            assert len(kept) == 2
            continue
        chosen = [r for r in y.rows if (C, 1) in r.entries]
        assert [merge.canonical(r.value) for r in chosen] == [merge.canonical(row.value)]
        assert PC in chosen[0].computers and any((B, third.n) in r.entries for r in y.rows)


@pytest.mark.parametrize("kind", list(KINDS))
def test_each_listing_settled_two_ways_apart_is_listed_again_between_the_two_choices(kind):
    """Two choices made apart: the latest stands and the listing comes back between them; files
    at one path keep every file either kept, on every copy; a trash and a keep, the keep (nothing
    goes to the trash that one choice kept)."""
    k = KINDS[kind]
    es, ahead = k["entries"], k.get("ahead", ())
    (x,) = of_field(listed(es, ahead), k["field"])
    first, second = x.rows[0], x.rows[-1]
    s1 = settle(C, 1, 20, x, choice(k, first), seen_of(es))
    s2 = settle(A, 2, 30, x, choice(k, second), seen_of(es))
    out = land(BASE, [*es, s1, s2], ahead)
    (y,) = of_field(listed([*es, s1, s2], ahead), k["field"])
    if kind == "files":
        assert len(y.rows) == 2 and k["get"](out) == sorted(r.value["sha256"] for r in x.rows)
        return
    assert {r.entries for r in y.rows} == {((C, 1),), ((A, 2),)}
    assert values(y) == sorted(merge.canonical(r.value) for r in (first, second))
    if kind == "trash":
        assert at(out) is not None  # kept
    elif kind != "trashed":
        assert k["get"](out) == k["want"](second.value)  # the latest, A's


@pytest.mark.parametrize("kind", list(KINDS))
def test_each_choice_undone_lists_its_listing_again_as_it_was(kind):
    """An `unsettle` (Undo of a choice, after it) carrying the listing's values lists it again on
    every copy as it was, each value with its computers and entries, the library as before."""
    k = KINDS[kind]
    es, ahead = k["entries"], k.get("ahead", ())
    before = listed(es, ahead)
    (x,) = of_field(before, k["field"])
    for row in x.rows:
        s = settle(C, 1, 20, x, choice(k, row), seen_of(es))
        u = unsettle(C, 2, 30, (C, 1), x, seen_of(es))
        assert listed([*es, s, u], ahead) == before
        assert k["get"](land(BASE, [*es, s, u], ahead)) == k["get"](land(BASE, es, ahead))


def random_choices(seed, count):
    """`count` entries of three copies, each made after a random part of what the others made:
    changes of every kind, and now and then a choice of a listing its copy had (a random row,
    for some of its songs or all) or the Undo of a choice it had seen."""
    rng = random.Random(seed)
    made = {A: [], B: [], C: []}
    chosen = []  # each settle: its entry and listing
    out = []
    for _ in range(count):
        log = rng.choice((A, B, C))
        seen = {k: rng.randint(0, len(v)) for k, v in made.items() if k != log and v}
        n, time = len(made[log]) + 1, rng.randint(0, 600_000)
        while True:  # what it had seen, and all they had seen: a copy applies in order
            view = [e for e in out if e.log == log or e.n <= seen.get(e.log, 0)]
            more = {k: n for e in view for k, n in (e.seen or {}).items()
                    if k != log and n > seen.get(k, 0)}  # fmt: skip
            if not more:
                break
            seen |= more
        known = [(e, x) for e, x in chosen if e in view]
        roll = rng.random()
        found = worked_out(land(BASE, view).conflicts) if roll < 0.45 else []
        if found:
            x = rng.choice(found)
            row = rng.choice(x.rows)
            songs = rng.choice((None, row.songs or None))
            value = [row.value] if x.field == "files" else row.value
            e = entry(log, n, time, "settle", listings.settle_change(x, value, songs), seen=seen)
            chosen.append((e, x))
        elif known and roll < 0.6:
            s, x = rng.choice(known)
            change = listings.unsettle_change((s.log, s.n), x)
            e = entry(log, n, time, "unsettle", change, seen=seen)
        else:
            kind = rng.choice(KINDS_OF_CHANGE)
            path, f = SONGS[rng.randrange(2)]
            c = change_of(kind, rng.randrange(3), path, f, rng.randrange(2))
            e = entry(log, n, time, {"rename": "move"}.get(kind, kind), c, seen=seen)
        made[log].append(e)
        out.append(e)
    return out


@settings(deadline=None)
@given(st.integers(0, 2**32), st.integers(1, 12), st.randoms(use_true_random=False))
def test_any_order_of_entries_with_choices_and_undos_lands_the_same_library_and_listings(
    seed, count, rnd
):
    """Hypothesis: any set of entries holding settles and unsettles, delivered in any order and
    any of them twice, lands one library and one set of listings, and loses no file."""
    entries = random_choices(seed, count)
    first = land(BASE, entries)
    shuffled = entries * 2
    rnd.shuffle(shuffled)
    again = land(BASE, shuffled)
    assert again == first
    assert worked_out(again.conflicts) == worked_out(first.conflicts)
    assert listings.closed(shuffled) == listings.closed(entries)
    kept = {f.origin for f in first.library.files.values()} | {f.origin for f in first.trashed}
    assert origins(BASE, entries) <= kept


# ---------- the simulation: copies choosing apart


def listings_of(c):
    return worked_out(c.outcome.conflicts) if c.outcome is not None else []


def choose(sim, i, rng, made):
    """Copy `i` settles one of its listings (a random row), as its panel's Apply does."""
    found = [x for x in listings_of(sim.copies[i]) if not x.ahead]
    fields = [x for x in found if x.field != "files"]  # most are files: the others first
    if not found:
        return
    x = rng.choice(fields if fields and rng.random() < 0.8 else found)
    row = rng.choice(x.rows)
    value = [row.value] if x.field == "files" else row.value
    e = sim.change(i, logs.SETTLE, [listings.settle_change(x, value)])
    made.append((e, x))


def unclosed(sim, i, made):
    """The choices copy `i` holds of a field or a value whose listing came back though every
    value in it was one the choice had seen: a choice must close all it saw. (A trash's or files
    at one path's come back by a change that keeps a file made apart, which the listing of its
    trash holds; and any by an Undo made apart, which puts back what it had.)"""
    c = sim.copies[i]
    applied = sim.applied(i)
    undos = [e for e in applied if e.kind == logs.UNSETTLE]
    undone = {merge.canonical(ch.get("settle")) for e in undos for ch in e.obj["changes"]}
    causal = merge.Causal(applied)
    held = {(e.log, e.n) for e in applied}
    out = []
    for e, x in made:
        ref = (e.log, e.n)
        if ref not in held or merge.canonical(list(ref)) in undone or x.field in ("trash", "files"):
            continue
        if any(causal.apart((u.log, u.n), ref) for u in undos):
            continue
        for y in listings_of(c):
            if (y.ahead or y.field != x.field or y.key != x.key
                    or not set(y.songs) & set(x.songs)):  # fmt: skip
                continue  # (a choice marked ahead here is listed with what it replaced)
            if y.entries and all(causal.before(r, ref) for r in y.entries if r != ref):
                out.append((ref, y.id))
    return out


@pytest.mark.slow  # whole scenarios over the simulated network: a second or two each
@pytest.mark.parametrize("copies", [2, 3])
@settings(deadline=None)
@given(seed=st.integers(0, 2**32 - 1))
def test_copies_choosing_apart_end_alike_each_choice_closing_only_what_it_had_seen(copies, seed):
    """The simulation (A8.20): changes of every kind on every copy, copies cut off and joined,
    and random choices of random listings on random copies made apart, now and then undone; then
    every copy joined: every copy's library, trash and listings the same, no file lost, and no
    listing back that holds only values a choice of it had seen."""
    from test_sync_merge import a_sim, agreed

    sim = a_sim(copies, seed, skew_ms=299_000)
    rng, made = random.Random(seed), []
    for _ in range(3):
        for i in range(copies):
            if rng.random() < 0.6:
                sim.cut(i)
        sim.random_changes(4)
        for i in range(copies):
            if rng.random() < 0.7:
                choose(sim, i, rng, made)
        mine = [(e, x) for e, x in made if rng.random() < 0.2]
        for e, x in mine[:1]:
            i = next(c.n for c in sim.copies if log_id(c.n) == e.log)
            sim.change(i, logs.UNSETTLE, [listings.unsettle_change((e.log, e.n), x)])
        for i in range(copies):
            sim.join(i)
        sim.connect_all()
    sim.heal()
    outs = [agreed(c.outcome) for c in sim.copies]
    assert all(o == outs[0] for o in outs), sim.log
    for i, c in enumerate(sim.copies):
        assert c.lost == [] and c.impossible == [], sim.log
        assert unclosed(sim, i, made) == [], sim.log


def apart_sim(copies=3, seed=4):
    from test_sync_merge import a_sim

    sim = a_sim(copies, seed, skew_ms=0)
    for i in range(copies):
        sim.cut(i)
    return sim


def rejoin(sim):
    for i in range(len(sim.copies)):
        sim.join(i)
    sim.heal()


def test_files_at_one_path_settled_two_ways_apart_are_all_kept_and_listed_on_every_copy():
    """Dec 11, 8-A: two copies settle the same two files at one path apart, each keeping the
    other's: both files stay on every copy, and the listing comes back on every copy."""
    from syncsim import PATHS

    sim = apart_sim()
    sim.add(0, PATHS[2], "mine")
    sim.add(1, PATHS[2], "theirs")
    rejoin(sim)
    (x,) = listings_of(sim.copies[0])
    assert x.field == "files" and all(listings_of(c) == [x] for c in sim.copies)
    sim.cut(0)
    sim.cut(1)
    for i, row in enumerate(x.rows):
        sim.change(i, logs.SETTLE, [listings.settle_change(x, [row.value])])
    for i in (0, 1):  # each copy apart: its own choice made, the other file in its trash
        assert len([p for p in sim.copies[i].folder.files if p.startswith(PATHS[2][:-5])]) == 1
    rejoin(sim)
    shas = sorted(r.value["sha256"] for r in x.rows)
    for c in sim.copies:
        assert sorted(f.sha256 for f in c.folder.files.values() if f.sha256 in shas) == shas
        (y,) = listings_of(c)
        assert y.field == "files" and len(y.rows) == 2 and c.lost == []


def test_a_choice_undone_lists_its_listing_again_on_every_copy():
    """Undo of a choice logs an `unsettle`: the listing comes back on every copy as it was, the
    value it had landed back in every folder."""
    from syncsim import PATHS

    sim = apart_sim()
    sim.edit(0, PATHS[0], year=2020)
    sim.edit(1, PATHS[0], year=2021)
    rejoin(sim)
    (x,) = listings_of(sim.copies[2])
    lost = next(r for r in x.rows if not r.landed)
    s = sim.change(2, logs.SETTLE, [listings.settle_change(x, lost.value)])
    sim.heal()
    for c in sim.copies:
        assert listings_of(c) == [] and c.folder.files[PATHS[0]].fields["year"] == lost.value
    sim.change(0, logs.UNSETTLE, [listings.unsettle_change((s.log, s.n), x)])
    sim.heal()
    won = next(r for r in x.rows if r.landed)
    for c in sim.copies:
        assert listings_of(c) == [x] and c.folder.files[PATHS[0]].fields["year"] == won.value


def test_a_choice_made_apart_from_a_third_value_lists_it_again_on_every_copy():
    """A choice settles only the values its copy had seen: a year typed on a copy cut off from it
    lists the field again on every copy, the value chosen among its rows."""
    from syncsim import PATHS

    sim = apart_sim()
    sim.edit(0, PATHS[0], year=2020)
    sim.edit(1, PATHS[0], year=2021)
    sim.join(0)
    sim.join(1)
    sim.heal(without=(2,))
    (x,) = listings_of(sim.copies[0])
    sim.change(0, logs.SETTLE, [listings.settle_change(x, 2020)])
    sim.edit(2, PATHS[0], year=1999)  # cut off: it saw neither
    rejoin(sim)
    for c in sim.copies:
        (y,) = listings_of(c)
        assert sorted(r.value for r in y.rows) == [1999, 2020]


def test_a_choice_is_one_shape_for_every_listing_the_many_deletes_too():
    """Dec 12, 1-A: `{field, key, listing, entries, songs, value}`, the songs the listing's unless
    given; the many-deletes hold's choice the same shape, as `apply.settled` reads it."""
    from musikata_core.sync import apply

    (x,) = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    change = listings.settle_change(x, 2021)
    assert change == {"field": "year", "key": None, "listing": x.id,
                      "entries": [[A, 1], [B, 1]], "songs": [song()], "value": 2021}  # fmt: skip
    assert listings.settle_change(x, 2021, [(TWO, None)])["songs"] == [{"path": TWO}]
    hold = apply.Hold(PB, ((ONE, F1.hash),), (), ((B, 1),), T)
    keep = apply.settle_change(hold, apply.KEEP)
    assert keep == listings.settle_change(hold.listing, "keep")
    assert keep["field"] == "deletes" and keep["key"] == PB and keep["entries"] == [[B, 1]]
    chosen = apply.settled([entry(C, 1, 0, "settle", keep, seen={B: 1})])
    assert chosen.entries[(B, 1)][1] == "keep"


def test_an_undo_names_its_choice_and_carries_the_listings_rows():
    (x,) = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    undo = listings.unsettle_change((C, 1), x)
    assert undo == {"field": "year", "key": None, "listing": x.id,
                    "entries": [[A, 1], [B, 1]], "songs": [song()], "settle": [C, 1],
                    "rows": to_file([x])["listings"][0]["rows"]}  # fmt: skip


def test_the_listings_closed_by_the_choices_held_but_for_those_undone():
    (x,) = listed([tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    (y,) = listed([entry(A, 1, 0, "settings", {"setting": "k", "value": 1}),
                   entry(B, 1, 9, "settings", {"setting": "k", "value": 2})])  # fmt: skip
    both = entry(C, 1, 0, "settle", listings.settle_change(x, 2020), listings.settle_change(y, 2),
                 "not a change", {"field": "year"})  # fmt: skip
    again = settle(C, 2, 5, x, 2021, {})
    undo = unsettle(C, 3, 9, (C, 1), x, {})
    noise = [tags(A, 2, 0, year=1), entry(C, 4, 9, "unsettle", "not a change")]
    assert listings.closed([both, *noise]) == {x.id, y.id}
    assert listings.closed([both, undo, *noise]) == set()
    assert listings.closed([both, again, undo]) == {x.id}  # chosen again, not undone


def test_a_kept_listing_closes_when_a_choice_of_it_lands():
    """A kept listing whose entries were dropped (stable), and one of no entry (this copy's
    own), stay until a choice naming them lands; one found from the entries held is the
    merge's (closed there, never by id alone)."""
    (x,) = listed([tags(A, 1, 1, year=1), tags(B, 1, 2, year=2)])
    own = Listing(
        "1" * 64, "only", (Row(1, (), (), None, (), False), Row(2, (), (), None, (), False))
    )
    assert combine([x, own], [], {(B, 1)}) == sorted([x, own], key=lambda z: z.id)
    assert combine([x, own], [], {(B, 1)}, closed={x.id, own.id}) == []
    assert combine([], [x], {(A, 1), (B, 1)}, closed={x.id}) == [x]


# ---------- the listings that aren't conflicts


def test_the_missing_songs_of_entries_not_of_their_shape_are_passed_by():
    """`missing` and `file` entries are another computer's data: a change not a change, a path or
    hash missing, an entry of a newer format."""
    good = entry(A, 1, 5, "missing", song())
    noise = [entry(A, 2, 5, "missing", {"path": 3}, "x", {"path": "p"}, {"hash": "h"}),
             entry(B, 1, 5, "missing", "not a change"),
             entry(A, 3, 5, "file", {"hash": F1.hash})]  # fmt: skip
    names = {ONE: {(ONE, F1.hash)}}
    (x,) = listings.missing([good, *noise], (), names)
    assert x.songs == ((ONE, F1.hash),) and x.key == PA and x.rows[0].time == good.time
    assert listings.missing([good], (), {}) == []  # the library's no longer


def test_a_missing_listing_kept_is_read_back_and_one_row_is_enough_only_for_its_kind():
    (x,) = listings.missing([entry(A, 1, 5, "missing", song())], (), {ONE: {(ONE, F1.hash)}})
    (only,) = listings.alone([("a.flac", "h")], PB)
    kept = listings.from_file(listings.to_file([x, only]))
    assert kept.listings == (x, only) and kept.problems == ()
    year = listings.Listing("e" * 64, "year", x.rows, x.songs)
    assert listings.from_file(listings.to_file([year])).listings == ()


def test_changes_that_cant_be_applied_are_a_listing_each_with_why():
    from musikata_core.sync.aside import Change

    found = listings.failing([Change("a.flac", "h", "in use", "it is playing", 7),
                              Change("b.flac", "", "name")])  # fmt: skip
    assert {x.songs[0] for x in found} == {("a.flac", "h"), ("b.flac", None)}
    (a,) = [x for x in found if x.songs[0][0] == "a.flac"]
    assert a.field == listings.APPLY and a.rows[0].time == 7
    assert a.rows[0].value == {"reason": "in use", "detail": "it is playing"}
