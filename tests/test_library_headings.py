"""Needs attention's page as headings (src/musikata_core/headings.py; R2.8, L09-needs-attention,
#152): each problem a heading with the songs it is about, the first few and "…and N more", one
example song per spelling of a name, the chips and their counts, the count of problems and of the
songs they are about, and the dismissed entries under Ignored.

Why: the page is where every problem is fixed in bulk (filter, select all, act), so its headings
must list exactly the songs a fix would act on, its count must say what is left to look at, and a
name spelled two ways on thousands of songs must still read at a glance."""

import time
from dataclasses import replace

import pytest

from musikata_core import attention, db, headings, problems, rootfiles, scanner
from musikata_core.attention import Entry
from musikata_core.headings import Heading
from musikata_core.tags import AudioInfo, Tags

T1 = "2026-12-04T16:00:00Z"
H1 = "1" * 64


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
    ("LD/TT/01.flac", tags("Neap Tide"), None, None),
    ("LD/TT/02.flac", tags("Spring Tide"), None, None),
    ("LD/TT/03.flac", tags("Slack Water"), None, None),
    ("LD/TT/04.flac", tags("Moonpull", artist="Lumen drift", year=2021), None, None),
    ("MO/K/01.flac", tags("Kindling", "Mara Okafor", "Kindling", 2015, albumartist=None,
                          genres=("Soul",)), H1, None),
    ("Old/K/01.flac", tags("Kindling", "Mara Okafor", "Kindling", 2015, albumartist=None,
                           genres=("soul",)), H1, None),
    ("MO/broken.mp3", None, None, "[Errno 13] Permission denied"),
]  # fmt: skip


@pytest.fixture
def library(index):
    put(index, LIBRARY)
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


def page_of(index, dismissals=()):
    c = index.read()
    return headings.page(c, problems.survey(c, dismissals))


def entry(kind, about="a", **kw):
    return Entry(kind, about, **kw)


# ---------- plain functions ----------


def test_a_heading_lists_its_first_few_then_and_n_more_never_and_one_more():
    """Decision 7: the first few, then "…and N more"; a single song more is listed instead."""
    assert headings.cut(2) == 2 and headings.cut(3) == 3 and headings.cut(4) == 4
    assert headings.cut(5) == 3 and headings.cut(415) == 3
    assert headings.cut(415, examples=2) == 2 and headings.cut(3, examples=2) == 3
    assert headings.cut(0) == 0 and headings.cut(9, shown=5) == 5


def test_a_name_shows_one_example_song_per_spelling_the_most_used_first():
    """Decision 7: for names, one example song per spelling, then the rest in their order."""
    songs = [(1, "Lumen Drift"), (2, "lumen drift"), (3, "Lumen Drift"), (4, "LumenDrift"),
             (5, "lumen drift")]  # fmt: skip
    assert headings.one_each(songs, ("Lumen Drift", "lumen drift", "LumenDrift")) == (
        (1, 2, 4, 3, 5), 3)  # fmt: skip
    # a spelling no song has now is passed by; a song with two spellings leads once
    assert headings.one_each([(7, "A"), (7, "a"), (8, "a")], ("a", "A", "gone")) == ((7, 8), 1)
    assert headings.one_each([], ("A",)) == ((), 0)


def heads(*specs):
    """Headings of the given (kind, songs, ignored)."""
    return [Heading(entry(k, str(i)), tuple(s), 0, ig) for i, (k, s, ig) in enumerate(specs)]


def test_each_kind_is_under_one_chip_and_suggestions_and_missing_entries_are_apart():
    """Decision 7: All, Copies, Names, Paths, Encoding, Unreadable, Unnamed, Albums; then
    Suggestions (no cover, a small one, an album in one file); a playlist's missing entry is on
    its playlist's page (decision 1)."""
    assert [headings.chip_of(k) for k in (
        attention.COPIES, attention.NAMES_ARTIST, attention.NAMES_ALBUM, attention.NAMES_GENRE,
        attention.PATH, attention.ENCODING, attention.UNREADABLE, attention.UNNAMED,
        attention.ALBUM_DIFFERS)] == ["copies", "names", "names", "names", "paths", "encoding",
                                      "unreadable", "unnamed", "albums"]  # fmt: skip
    for kind in problems.SUGGESTIONS:
        assert headings.chip_of(kind) == headings.SUGGESTIONS
    assert headings.chip_of(attention.MISSING) == ""
    assert set(headings.CHIP_OF) == set(problems.PROBLEMS) | set(problems.SUGGESTIONS)


def test_all_shows_problems_only_suggestions_their_own_chip_and_ignored_the_dismissed():
    hs = heads((attention.COPIES, [1, 2], False), (attention.NAMES_ARTIST, [1, 3], False),
               (attention.COVER_NONE, [4], False), (attention.PATH, [5], True))  # fmt: skip
    assert headings.shown(hs, "all") == hs[:2]
    assert headings.shown(hs, "names") == [hs[1]]
    assert headings.shown(hs, "suggestions") == [hs[2]]
    assert headings.shown(hs, "ignored") == [hs[3]]
    assert headings.shown(hs, "paths") == []  # the folder's problem is dismissed
    assert headings.counts(hs) == {"all": 2, "copies": 1, "names": 1, "paths": 0, "encoding": 0,
                                   "unreadable": 0, "extensions": 0, "unnamed": 0, "albums": 0,
                                   "suggestions": 1, "ignored": 1}  # fmt: skip


def test_the_count_is_of_problems_and_the_songs_they_are_about_each_once():
    """Decision 7: "14 problems across 427 songs"; suggestions and dismissed ones aren't counted."""
    hs = heads((attention.COPIES, [1, 2], False), (attention.NAMES_ARTIST, [1, 3], False),
               (attention.PATH, [4, 5], False), (attention.COVER_NONE, [6, 7], False),
               (attention.UNREADABLE, [8], True))  # fmt: skip
    assert headings.problem_count(hs) == (3, 5)
    assert headings.problem_count([]) == (0, 0)
    assert headings.kind_counts(hs) == [("copies", 1), ("names", 1), ("paths", 1)]
    assert hs[0].key == (attention.COPIES, "0") and hs[0].problem and not hs[3].problem


def test_a_songs_own_problems_are_one_heading_a_kind_dismissed_or_not():
    """R2.8, the owner (Dec 4): every file that couldn't be read, every song in the wrong encoding
    and every file whose tags and path say nothing is one heading of its kind, at the place of the
    first; those dismissed one more under Ignored; every other entry its own heading."""
    broken = [entry(attention.UNREADABLE, f"b{i}", song=i) for i in range(3)]
    wrong = [entry(attention.ENCODING, f"e{i}", song=10 + i) for i in range(2)]
    copies = [entry(attention.COPIES, f"c{i}") for i in range(2)]
    picked = [(copies[0], False), (broken[0], False), (wrong[0], False), (copies[1], False),
              (broken[1], False), (wrong[1], False), (broken[2], True)]  # fmt: skip
    assert headings.gathered(picked) == [
        ((copies[0],), False), ((broken[0], broken[1]), False), ((wrong[0], wrong[1]), False),
        ((copies[1],), False), ((broken[2],), True),
    ]  # fmt: skip
    assert headings.gathered([]) == []
    assert headings.SINGLES == (attention.UNREADABLE, attention.MISNAMED, attention.ENCODING,
                                attention.UNNAMED)  # fmt: skip


def test_a_kinds_heading_is_one_problem_keyed_by_its_kind_whatever_its_first_file():
    """R2.8: the badge and the header count a kind's heading as one problem across its songs; its
    key (what the selection and "…and N more" keep) holds while its first file is fixed."""
    many = Heading(entry(attention.UNREADABLE, "b0", song=1), (1, 2, 3), 0, False,
                   (entry(attention.UNREADABLE, "b0", song=1),
                    entry(attention.UNREADABLE, "b1", song=2),
                    entry(attention.UNREADABLE, "b2", song=3)))  # fmt: skip
    fewer = Heading(entry(attention.UNREADABLE, "b1", song=2), (2, 3), 0, False,
                    many.entries[1:])  # fmt: skip
    gone = Heading(entry(attention.UNREADABLE, "b9", song=9), (9,), 0, True)
    assert many.key == fewer.key == (attention.UNREADABLE, "") != gone.key
    assert len(many.every) == 3 and gone.every == (gone.entry,)
    copies = Heading(entry(attention.COPIES, "c"), (4, 5))
    assert copies.key == (attention.COPIES, "c") and copies.every == (copies.entry,)
    assert headings.problem_count([many, copies, gone]) == (2, 5)
    assert headings.counts([many, copies, gone])["unreadable"] == 1


# ---------- over an index ----------


def test_each_problem_is_a_heading_with_every_song_it_is_about_in_the_pages_order(library):
    """Decision 7, L09: copies, names, paths, unreadable, albums; then the suggestions; a name's
    songs one a spelling first, then the rest; an album's every song in its order."""
    at = ids(library)
    p = page_of(library)
    kinds = [h.entry.kind for h in p.headings]
    assert kinds == [attention.COPIES, attention.NAMES_ARTIST, attention.NAMES_GENRE,
                     attention.PATH, attention.UNREADABLE, attention.ALBUM_DIFFERS,
                     attention.ALBUM_DIFFERS, attention.COVER_NONE,
                     attention.COVER_NONE]  # fmt: skip
    by = {h.entry.kind: h for h in p.headings}
    assert by[attention.COPIES].songs == (at["MO/K/01.flac"], at["Old/K/01.flac"])
    names = by[attention.NAMES_ARTIST]
    assert names.songs[:2] == (at["LD/TT/01.flac"], at["LD/TT/04.flac"]) and names.examples == 2
    assert sorted(names.songs) == sorted(at[f"LD/TT/0{i}.flac"] for i in range(1, 5))
    genre = by[attention.NAMES_GENRE]
    assert genre.examples == 2 and set(genre.songs) == {at["MO/K/01.flac"], at["Old/K/01.flac"]}
    assert by[attention.PATH].songs == (at["LD/TT/04.flac"],)
    assert by[attention.UNREADABLE].songs == (at["MO/broken.mp3"],)
    tide = next(h for h in p.headings if h.entry.kind == attention.ALBUM_DIFFERS
                and h.entry.title == "Tide Tables")  # fmt: skip
    assert tide.songs == tuple(at[f"LD/TT/0{i}.flac"] for i in range(1, 5))
    assert not any(h.ignored for h in p.headings)
    # the facts the selection bar asks of a selection
    assert p.unreadable == frozenset({at["MO/broken.mp3"]})
    assert p.albums[at["LD/TT/01.flac"]] == p.albums[at["LD/TT/04.flac"]]
    assert at["MO/broken.mp3"] not in p.albums
    assert headings.problem_count(p.headings) == (7, 7)


def test_a_dismissed_entry_is_listed_under_ignored_with_its_songs(library):
    """Decision 7: the Ignored chip lists the dismissed problems in the same layout."""
    c = library.read()
    broken = next(e for e in attention.found(c) if e.kind == attention.UNREADABLE)
    gone = attention.dismissal_of(broken, T1)
    p = page_of(library, [gone])
    ignored = headings.shown(p.headings, "ignored")
    assert [(h.entry.kind, h.songs, h.ignored) for h in ignored] == [
        (attention.UNREADABLE, (ids(library)["MO/broken.mp3"],), True)
    ]
    assert headings.problem_count(p.headings) == (6, 6)
    assert p.headings[-1] is ignored[0]  # after every heading not dismissed


def test_every_file_that_couldnt_be_read_is_under_one_heading_and_one_dismissed_under_ignored(
    library,
):
    """R2.8, the owner (Dec 4): "Couldn't be read · 2 files", one problem; a file of it dismissed
    goes to Ignored's own heading of the kind, the rest staying under the first."""
    put(library, [("MO/broken2.mp3", None, None, "[Errno 13] Permission denied")])
    at = ids(library)
    p = page_of(library)
    broken = [h for h in p.headings if h.entry.kind == attention.UNREADABLE]
    assert len(broken) == 1
    assert broken[0].songs == (at["MO/broken.mp3"], at["MO/broken2.mp3"])
    assert [e.about for e in broken[0].every] == ["MO/broken.mp3", "MO/broken2.mp3"]
    assert headings.problem_count(p.headings) == (7, 8)
    first = broken[0].every[0]
    p = page_of(library, [attention.dismissal_of(first, T1)])
    kept = [h for h in p.headings if h.entry.kind == attention.UNREADABLE]
    assert [(h.songs, h.ignored) for h in kept] == [
        ((at["MO/broken2.mp3"],), False), ((at["MO/broken.mp3"],), True)]  # fmt: skip
    assert kept[0].key == broken[0].key


def test_restore_brings_a_dismissed_entry_back_on_every_computer(library):
    """Decision 7's Restore: a newer dismissal whose file time no file has, so merged anywhere it
    wins and dismisses nothing; of a name's two dismissals, the newest counts."""
    c = library.read()
    found = attention.found(c)
    broken = next(e for e in found if e.kind == attention.UNREADABLE)
    name = next(e for e in found if e.kind == attention.NAMES_ARTIST)
    gone = [attention.dismissal_of(broken, T1), attention.dismissal_of(name, T1)]
    assert broken not in attention.dismissed(found, gone) and name not in attention.dismissed(
        found, gone
    )
    later = "2026-12-04T17:00:00Z"
    back = [attention.restoral_of(broken, later), attention.restoral_of(name, later)]
    assert back[0].modified == attention.RESTORED and back[0].changed == later
    merged = rootfiles.merge_ignored(gone, back)
    assert broken in attention.dismissed(found, merged)
    assert name in attention.dismissed(found, merged)
    # a name dismissed by another spelling: the restoral, about its first, still wins
    other = rootfiles.Dismissal(attention.NAMES_ARTIST, "lumen drift", None, None, T1)
    assert name in attention.dismissed(found, [other, back[1]])
    again = replace(other, changed="2026-12-04T18:00:00Z")  # dismissed again since
    assert name not in attention.dismissed(found, [back[1], again])


@pytest.mark.slow
def test_a_name_on_thousands_of_songs_is_listed_in_well_under_a_second(index):
    """The page with a name spelled two ways on 12,000 songs: its songs found through the index's
    indexes, one query a kind, never one a song."""
    songs = [(f"A/{i:05}.flac", tags(f"Song {i}", artist="Lumen drift" if i % 3 else
                                     "Lumen Drift", album=f"Album {i // 12}"), None, None)
             for i in range(12_000)]  # fmt: skip
    put(index, songs)
    c = index.read()
    survey = problems.survey(c)
    start = time.perf_counter()
    p = headings.page(c, survey)
    took = time.perf_counter() - start
    name = next(h for h in p.headings if h.entry.kind == attention.NAMES_ARTIST)
    assert len(name.songs) == 12_000 and name.examples == 2
    assert headings.cut(len(name.songs), name.examples) == 2
    assert took < 1.0, took
