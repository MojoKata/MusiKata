"""A song's problems and suggestions (src/musikata_core/problems.py; R2.8.1, R2.8.2, R2.9.5,
#152): the level of each kind, a song's mark, the songs each entry is about (a group problem's,
those off its most used value, with the value each has), the survey of every song with something
to look at, the songs whose file couldn't be read and was ignored, and each folder's problems
beneath it.

Why: a mark is how a library view says a song needs attention, and a folder's dot what lies
beneath it; both must say what Needs attention says, an Ignore included, and cost the views
nothing per row on a library of thousands of songs."""

import time
from collections import Counter

import pytest

from musikata_core import attention, db, problems, rootfiles, scanner
from musikata_core.problems import Hit, Spread, Survey
from musikata_core.tags import AudioInfo, Tags

T1 = "2026-12-04T16:00:00Z"
H1, H2 = "1" * 64, "2" * 64


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    yield i
    i.close()


def put(index, songs):
    """Rows as a scan writes them: each (path, tags, audio hash, error)."""
    batch = []
    for path, tags, hash_, error in songs:
        seen = scanner.Seen(path, 10, 2_000_000_000)
        if error is None:
            info = AudioInfo("flac", 200.0, 900, 44100, 2)
            batch.append(scanner.Read(seen, tags, info, hash_ or path))
        else:
            batch.append(scanner.Read(seen, error=error))
    index.write(lambda c: scanner.write_batch(c, batch, {})).result()


def tags(title, artist="Lumen Drift", album="Tide Tables", year=2012, **kw):
    kw.setdefault("albumartist", "Lumen Drift")
    kw.setdefault("genres", ("Electronic",))
    return Tags(title=title, artist=artist, album=album, year=year, **kw)


LIBRARY = [
    # Tide Tables: Moonpull spells the artist in lower case and has another year
    ("LD/TT/01.flac", tags("Neap Tide"), None, None),
    ("LD/TT/02.flac", tags("Spring Tide"), None, None),
    ("LD/TT/03.flac", tags("Slack Water"), None, None),
    ("LD/TT/04.flac", tags("Moonpull", artist="Lumen drift", year=2021), None, None),
    # the same song twice, exact copies (one audio)
    ("MO/K/01.flac", tags("Kindling", "Mara Okafor", "Kindling", 2015, albumartist=None,
                          genres=("Soul",)), H1, None),
    ("Old/K/01.flac", tags("Kindling", "Mara Okafor", "Kindling", 2015, albumartist=None,
                           genres=("Soul",)), H1, None),
    # a file that couldn't be read, beside them
    ("MO/broken.mp3", None, None, "[Errno 13] Permission denied"),
]  # fmt: skip


@pytest.fixture
def library(index):
    put(index, LIBRARY)
    # the scan's own path match aside: one song of Tide Tables differs from its path
    index.write(lambda c: c.execute("UPDATE song SET path_diff = NULL")).result()
    index.write(
        lambda c: c.execute(
            "UPDATE song SET path_diff = ? WHERE path = 'LD/TT/04.flac'",
            ('[["year", "differs", "2012", "2021"]]',),
        )
    ).result()
    return index


def ids(index):
    return dict(index.read().execute("SELECT path, id FROM song"))


def kinds_of(s, song):
    return [s.entries[h.entry].kind for h in s.hits(song)]


# ---------- plain functions ----------


def test_each_kind_is_a_problem_a_suggestion_or_neither():
    """Decision 3: problems mark a song; no cover, a small one and an album in one file are
    suggestions, shown in the panel only; a playlist's missing entry is about no song."""
    for kind in (attention.UNREADABLE, attention.COPIES, attention.ENCODING, attention.PATH,
                 attention.UNNAMED, attention.ALBUM_DIFFERS, *attention.NAMES):  # fmt: skip
        assert problems.level_of(kind) == problems.PROBLEM
    for kind in (attention.COVER_NONE, attention.COVER_SMALL, attention.ONE_FILE):
        assert problems.level_of(kind) == problems.SUGGESTION
    assert problems.level_of(attention.MISSING) == ""
    assert set(problems.PROBLEMS) | set(problems.SUGGESTIONS) | {attention.MISSING} == set(
        attention.KINDS
    )


def test_a_mark_is_red_for_a_file_that_couldnt_be_read_amber_for_a_problem_none_for_suggestions():
    """Decision 3: amber; red for a file that couldn't be read; suggestions mark nothing."""
    assert problems.mark_of([attention.UNREADABLE, attention.COPIES]) == problems.ERR
    assert problems.mark_of([attention.PATH]) == problems.WARN
    assert problems.mark_of([attention.COVER_SMALL, attention.ONE_FILE]) == ""
    assert problems.mark_of([]) == ""
    assert problems.folder_mark(Counter({attention.PATH: 2, attention.UNREADABLE: 1})) == "err"
    assert problems.folder_mark(Counter({attention.PATH: 0})) == ""


def test_a_spread_puts_the_most_used_value_first_and_a_tie_to_the_one_met_first():
    assert problems.spread_of(["2012", "2021", "2012"]) == (("2012", 2), ("2021", 1))
    assert problems.spread_of(["b", "a"]) == (("b", 1), ("a", 1))
    assert Spread("year", (("2012", 7), ("2021", 2))).top == "2012"
    assert Spread("year", ()).top == ""


def test_a_songs_cover_differs_as_its_hash_none_or_one_not_known():
    assert problems.cover_value(False, H1) == ""
    assert problems.cover_value(True, H1) == H1
    assert problems.cover_value(1, None) == "?"


def test_a_surveys_hits_put_problems_first_and_its_kinds_each_once():
    entries = (
        attention.Entry(attention.COVER_SMALL, "A"),
        attention.Entry(attention.PATH, "A"),
        attention.Entry(attention.COPIES, "a.flac"),
    )
    s = Survey(entries, {7: problems._order([Hit(0), Hit(1), Hit(2)], entries)})
    assert [entries[h.entry].kind for h in s.hits(7)] == [
        attention.COPIES, attention.PATH, attention.COVER_SMALL
    ]  # fmt: skip
    assert s.kinds(7) == (attention.COPIES, attention.PATH)
    assert s.mark(7) == "warn" and s.mark(8) == "" and s.hits(8) == ()
    assert s.shown(7) == s.hits(7) and s.shown(8) == ()


def test_a_group_problems_songs_on_its_most_used_value_are_shown_it_with_no_mark():
    """R2.8.1, the owner (Dec 4): a song on a group's most used value (`Survey.members`) is shown
    the group's card, in PROBLEMS' order among its own, but marks nothing."""
    entries = (attention.Entry(attention.COVER_NONE, "A"),
               attention.Entry(attention.NAMES_ARTIST, "lumen drift"))  # fmt: skip
    top = Hit(1, (("artist", "Lumen Drift"),))
    s = Survey(entries, {7: (Hit(0),)}, members={7: (top,), 8: (top,)})
    assert s.shown(7) == (top, Hit(0)) and s.shown(8) == (top,)
    assert s.kinds(7) == s.kinds(8) == () and s.mark(8) == ""


# ---------- the survey ----------


def test_each_entry_is_about_its_songs_a_group_problems_those_off_its_most_used_value(library):
    """R2.8.1, R2.8.2, L31: a song's own entry is about it, a group of copies about each copy,
    a folder whose tags differ from their paths about those that differ; names and an album's
    values about the songs off the most used one, each with the value it has."""
    s = problems.survey(library.read())
    song = ids(library)
    moonpull = song["LD/TT/04.flac"]
    assert kinds_of(s, moonpull) == [
        attention.PATH, attention.NAMES_ARTIST, attention.ALBUM_DIFFERS, attention.COVER_NONE
    ]  # fmt: skip
    assert s.kinds(moonpull) == (attention.PATH, attention.NAMES_ARTIST, attention.ALBUM_DIFFERS)
    names, album = (h for h in s.hits(moonpull) if h.has)
    assert names.has == (("artist", "Lumen drift"),)
    assert album.has == (("year", "2021"),)
    assert s.spreads[names.entry] == (
        Spread("artist", (("Lumen Drift", 4), ("Lumen drift", 1))),
    )  # fmt: skip
    assert s.spreads[album.entry] == (Spread("year", (("2012", 3), ("2021", 1))),)
    for path in ("LD/TT/01.flac", "LD/TT/02.flac", "LD/TT/03.flac"):
        assert s.kinds(song[path]) == ()  # on the most used values: no problem
        # but the groups' cards in the Problems panel, each with the song's own values
        assert [(s.entries[h.entry].kind, h.has) for h in s.shown(song[path])] == [
            (attention.NAMES_ARTIST, (("artist", "Lumen Drift"),)),
            (attention.ALBUM_DIFFERS, (("year", "2012"),)),
            (attention.COVER_NONE, ()),
        ]  # fmt: skip
    assert s.shown(moonpull) == s.hits(moonpull)
    assert s.kinds(song["MO/K/01.flac"]) == s.kinds(song["Old/K/01.flac"]) == (attention.COPIES,)
    broken = song["MO/broken.mp3"]
    assert kinds_of(s, broken) == [attention.UNREADABLE] and s.mark(broken) == "err"
    assert s.mark(moonpull) == "warn"
    assert s.paths[moonpull] == "LD/TT/04.flac"
    assert s.ignored == frozenset()
    assert [e.kind for e in s.entries] == [e.kind for e in attention.find(library.read())]


def test_an_album_whose_songs_differ_in_two_fields_holds_each_songs_values_of_both(index):
    """R2.8.1: a song off the most used value of either field is about it, with its values of
    both; one on the most used of each is not."""
    put(index, [
        ("A/01.flac", tags("One", genres=("Ambient",)), None, None),
        ("A/02.flac", tags("Two", genres=("Ambient",)), None, None),
        ("A/03.flac", tags("Three", year=2021, genres=("Ambient",)), None, None),
        ("A/04.flac", tags("Four", genres=("Dub",)), None, None),
    ])  # fmt: skip
    s = problems.survey(index.read())
    song = ids(index)
    e = next(i for i, e in enumerate(s.entries) if e.kind == attention.ALBUM_DIFFERS)
    assert s.spreads[e] == (
        Spread("year", (("2012", 3), ("2021", 1))),
        Spread("genre", (("Ambient", 3), ("Dub", 1))),
    )  # fmt: skip
    assert [h.has for h in s.hits(song["A/03.flac"]) if h.has] == [
        (("year", "2021"), ("genre", "Ambient"))
    ]  # fmt: skip
    assert [h.has for h in s.hits(song["A/04.flac"]) if h.has] == [
        (("year", "2012"), ("genre", "Dub"))
    ]  # fmt: skip
    assert s.kinds(song["A/01.flac"]) == ()


def test_an_album_and_a_genre_spelled_two_ways_are_about_the_songs_off_the_most_used(index):
    """R2.8.1, R9.5: an album's title (of one album artist) and a genre, spelled another way in
    case or spacing."""
    put(index, [
        ("K/01.flac", tags("One", "Mara Okafor", "Kindling", albumartist="Mara Okafor",
                           genres=("Soul",)), None, None),
        ("K/02.flac", tags("Two", "Mara Okafor", "Kindling", albumartist="Mara Okafor",
                           genres=("Soul",)), None, None),
        ("K/03.flac", tags("Three", "Mara Okafor", "kindling", albumartist="Mara Okafor",
                           genres=("soul",)), None, None),
    ])  # fmt: skip
    s = problems.survey(index.read())
    three = ids(index)["K/03.flac"]
    by = {s.entries[h.entry].kind: h for h in s.hits(three)}
    assert by[attention.NAMES_ALBUM].has == (("album", "kindling"),)
    assert by[attention.NAMES_GENRE].has == (("genre", "soul"),)
    for k in (ids(index)["K/01.flac"], ids(index)["K/02.flac"]):
        kinds = {s.entries[h.entry].kind for h in s.hits(k)}
        assert attention.NAMES_ALBUM not in kinds and attention.NAMES_GENRE not in kinds
        # on the most used spellings: the groups' cards, no mark (R2.8.1)
        by = {s.entries[h.entry].kind: h.has for h in s.shown(k)}
        assert by[attention.NAMES_ALBUM] == (("album", "Kindling"),)
        assert by[attention.NAMES_GENRE] == (("genre", "Soul"),)
        assert s.mark(k) == ""
    assert s.members.get(three) is None  # off them: its own hits alone


def test_an_artist_spelled_another_way_as_album_artist_is_about_that_song(index):
    """R2.5.4: an artist is anyone named as artist or album artist."""
    put(index, [
        ("A/01.flac", tags("One"), None, None),
        ("A/02.flac", tags("Two"), None, None),
        ("A/03.flac", tags("Three", albumartist="LUMEN DRIFT"), None, None),
    ])  # fmt: skip
    s = problems.survey(index.read())
    three = ids(index)["A/03.flac"]
    hit = next(h for h in s.hits(three) if s.entries[h.entry].kind == attention.NAMES_ARTIST)
    assert hit.has == (("artist", "LUMEN DRIFT"),)
    assert three not in s.members  # its artist on the most used: still off it, once
    one = ids(index)["A/01.flac"]
    assert [h.has for h in s.shown(one) if s.entries[h.entry].kind == attention.NAMES_ARTIST] == [
        (("artist", "Lumen Drift"),)
    ]


def test_suggestions_are_about_every_song_of_their_album_and_mark_none(index):
    """R2.8.2, decision 3: no cover, a small one, an album in one file: in the panel only."""
    put(index, [("K/01.flac", tags("One", "Mara Okafor", "Kindling"), None, None),
                ("K/02.flac", tags("Two", "Mara Okafor", "Kindling"), None, None)])  # fmt: skip
    s = problems.survey(index.read())
    for song in ids(index).values():
        assert kinds_of(s, song) == [attention.COVER_NONE]
        assert s.kinds(song) == () and s.mark(song) == ""
    assert problems.rollup(s) == {}


def test_a_dismissed_entry_marks_no_song_and_an_ignored_unreadable_file_is_kept_aside(library):
    """R2.8: Ignore applies as on the page, for every song of a group; decision 4: an
    unreadable file ignored stays listed, dimmed (its id kept), with no mark."""
    c = library.read()
    s = problems.survey(c)
    song = ids(library)
    names = next(e for e in s.entries if e.kind == attention.NAMES_ARTIST)
    broken = next(e for e in s.entries if e.kind == attention.UNREADABLE)
    kept = [attention.dismissal_of(e, T1) for e in (names, broken)]
    library.write(lambda c: rootfiles.load_ignored(c, kept)).result()
    after = problems.survey(c, rootfiles.dismissals(c))
    assert after.ignored == frozenset({song["MO/broken.mp3"]})
    assert after.hits(song["MO/broken.mp3"]) == () and after.mark(song["MO/broken.mp3"]) == ""
    assert attention.NAMES_ARTIST not in kinds_of(after, song["LD/TT/04.flac"])
    assert names not in after.entries


def test_each_folder_counts_the_songs_beneath_it_of_each_kind_and_is_red_for_one_unreadable(
    library,
):
    """R2.9.5, L33: a folder's dot covers every song beneath it, with counts by kind; red where
    a file couldn't be read."""
    s = problems.survey(library.read())
    up = problems.rollup(s)
    assert up["LD/TT"] == Counter({attention.PATH: 1, attention.NAMES_ARTIST: 1,
                                   attention.ALBUM_DIFFERS: 1})  # fmt: skip
    assert up["LD"] == up["LD/TT"]
    assert up["MO"] == Counter({attention.COPIES: 1, attention.UNREADABLE: 1})
    assert up["Old/K"] == Counter({attention.COPIES: 1})
    assert up[""][attention.COPIES] == 2 and up[""][attention.UNREADABLE] == 1
    assert problems.folder_mark(up["MO"]) == "err" and problems.folder_mark(up["LD"]) == "warn"
    assert "MO/K/x" not in up


def test_each_album_counts_its_songs_problems(library):
    """R2.8.2: an album's tile's dot rolls its songs' problems up, as a folder's (R2.9.5)."""
    s = problems.survey(library.read())
    song = ids(library)
    albums = problems.album_rollup(s)
    tide = s.albums[song["LD/TT/04.flac"]]
    assert albums[tide] == Counter({attention.PATH: 1, attention.NAMES_ARTIST: 1,
                                    attention.ALBUM_DIFFERS: 1})  # fmt: skip
    kindling = s.albums[song["MO/K/01.flac"]]
    assert albums[kindling] == Counter({attention.COPIES: 2})
    assert song["MO/broken.mp3"] not in s.albums  # on no album


@pytest.mark.speed
@pytest.mark.slow
def test_twelve_thousand_songs_are_surveyed_in_under_a_second(index):
    """R2.8.2: the marks of a library of 12,000 songs, 600 of them with something to look at,
    come from one survey after a scan, never a query per row."""
    songs = []
    for a in range(300):
        for t in range(40):
            artist = "Lumen drift" if (a == 0 and t < 3) else f"Artist {a}"
            year = 2021 if t == 0 else 2012
            songs.append((f"A{a:03}/{t:02}.flac", tags(f"Song {a} {t}", artist, f"Album {a}",
                                                       year, albumartist=f"Artist {a}"),
                          None, None))  # fmt: skip
    put(index, songs)
    c = index.read()
    start = time.perf_counter()
    s = problems.survey(c)
    took = time.perf_counter() - start
    marked = sum(1 for song in s.songs if s.mark(song))
    assert marked == 300 and len(problems.rollup(s)) == 301
    assert took < 1.0, took
