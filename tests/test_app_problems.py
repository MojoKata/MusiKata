"""The marks and the Problems panel in the running app (src/musikata/problems.py; R2.8.1, R2.8.2,
R2.9.5; L29, L31, L33, L34): a mark's and a folder's dot's tooltips, the panel's cards and rows (the
song's own file first), the searches a group's values open, the marks on every list's rows, and the
panel following the selection, its fixes and Ignore, its copies' links, and its place beside Edit
tags.

Why: a mark is where a problem meets the user in the library; what it and the panel say must be
what Needs attention says, and every fix the page offers must be reachable from the song."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import tree
from fakes import FakeClock
from PySide6.QtCore import Property, QObject, QPointF, Qt, Signal, Slot
from PySide6.QtTest import QTest

from musikata import app, bridges, layout, tour
from musikata.problems import (
    IGNORED_TIP,
    MINE,
    NO_SONG,
    NOTHING,
    Marks,
    ProblemsPanel,
    cards_of,
    copies_line,
    copy_rows,
    dot_tip,
    group_rows,
    ignore_tip,
    kind_words,
    mark_tip,
    path_text,
    search_of,
    value_text,
)
from musikata_core import attention, db, patterns, problems, scanner, search
from musikata_core.attention import Entry
from musikata_core.duplicates import Copy
from musikata_core.problems import Hit, Spread, Survey
from musikata_core.tags import AudioInfo, Tags

WAIT = 10_000
H1 = "1" * 64

# ---------- what a mark and a dot say (L33) ----------


def test_a_marks_tooltip_lists_the_songs_problems_in_words_suggestions_left_out():
    """R2.8.2, L33: "2 copies · tags differ from the path"."""
    entries = (
        Entry(attention.COPIES, "a", copies=(Copy(1, "a"), Copy(2, "b"))),
        Entry(attention.PATH, "A"),
        Entry(attention.COVER_SMALL, "A"),
    )
    s = Survey(entries, {1: (Hit(0), Hit(1), Hit(2)), 2: (Hit(2),)})
    assert mark_tip(s, 1) == "2 copies · tags differ from the path"
    assert mark_tip(s, 2) == "" and mark_tip(s, 3) == ""
    s = Survey((Entry(attention.PATH, "A"),), {1: (Hit(0),)})
    assert mark_tip(s, 1) == "Tags differ from the path"


def test_each_kind_has_its_words():
    names = Entry(attention.NAMES_ARTIST, "x", names=("a", "A"))
    assert kind_words(attention.NAMES_ARTIST, names) == "artist spelled 2 ways"
    assert kind_words(attention.NAMES_GENRE) == "genre spelled 2 ways"
    differs = Entry(attention.ALBUM_DIFFERS, "A", fields=("year", "albumartist"))
    assert kind_words(attention.ALBUM_DIFFERS, differs) == (
        "album's songs differ in year and album artist"
    )
    assert kind_words(attention.ALBUM_DIFFERS) == "album's songs differ"
    for kind in (attention.ENCODING, attention.UNNAMED, attention.UNREADABLE):
        assert kind_words(kind) != kind


def test_a_folders_dot_counts_the_songs_beneath_it_by_kind():
    """R2.9.5, L33: "3 songs with copies · 2 whose tags differ from the path · 1 file couldn't be
    read"."""
    assert dot_tip({attention.COPIES: 3, attention.PATH: 2, attention.UNREADABLE: 1}) == (
        "3 songs with copies · 2 whose tags differ from the path · 1 file couldn't be read"
    )
    assert dot_tip({attention.PATH: 1}) == "1 song whose tags differ from the path"
    assert dot_tip({attention.UNREADABLE: 2}) == "2 files couldn't be read"
    assert dot_tip({}) == ""


def test_an_albums_dot_counts_its_songs_and_says_what_its_songs_differ_in():
    """R2.8.2: "2 songs with copies · the album's songs differ in year"; an album with none, no
    dot."""
    from musikata.problems import album_tip

    assert album_tip({attention.COPIES: 2, attention.ALBUM_DIFFERS: 3}, ("year",)) == (
        "2 songs with copies · the album's songs differ in year"
    )
    assert album_tip({attention.ALBUM_DIFFERS: 1}) == "the album's songs differ"
    assert album_tip({}) == ""
    entries = (Entry(attention.ALBUM_DIFFERS, "LD", album=4, fields=("year",)),
               Entry(attention.UNREADABLE, "x", song=6))  # fmt: skip
    marks = Marks()
    marks.take(Survey(entries, {5: (Hit(0),), 6: (Hit(1),)}, albums={5: 4, 6: 4}))
    assert (marks.album_dot(4), marks.album_tip(4)) == (
        "err", "1 file couldn't be read · the album's songs differ in year"
    )  # fmt: skip
    assert marks.album_dot(9) == "" and marks.album_tip(9) == ""


def test_the_marks_look_a_song_and_a_folder_up_in_the_survey():
    entries = (Entry(attention.UNREADABLE, "MO/x.mp3", song=5, error="e"),
               Entry(attention.COVER_NONE, "K"))  # fmt: skip
    marks = Marks()
    assert marks.mark(5) == "" and marks.dot("MO") == "" and not marks.has(5)
    marks.take(Survey(entries, {5: (Hit(0),), 6: (Hit(1),)}, {5: "MO/x.mp3", 6: "K/y.flac"},
                      ignored=frozenset({7})))  # fmt: skip
    assert marks.revision == 1
    assert (marks.mark(5), marks.tip(5)) == ("err", "File couldn't be read")
    assert marks.mark(6) == "" and marks.has(6) and not marks.has(8)  # a suggestion: no mark
    assert marks.dimmed(7) and not marks.dimmed(5) and not marks.dimmed(None)
    assert marks.mark(None) == "" and marks.tip(None) == "" and not marks.has(None)
    assert (marks.dot("MO"), marks.dot_tip("MO")) == ("err", "1 file couldn't be read")
    assert marks.dot("K") == "" and marks.dot("") == "err"
    assert IGNORED_TIP == "File cannot be read; its problem is ignored"


# ---------- the panel's cards (L29, L31, L34) ----------


def copies_entry():
    kept = Copy(1, "Lumen Drift/Tide Tables/04.flac", "flac", hash=H1)
    exact = Copy(2, "_Incoming/Tide Tables (2019 rip)/04.mp3", "mp3", hash=H1)
    likely = Copy(3, "Old rips/Lumen Drift/Signal Fires.mp3", "mp3", hash="2" * 64)
    return Entry(attention.COPIES, kept.path, "Signal Fires", copies=(kept, exact, likely),
                 likely=True)  # fmt: skip


def test_the_selected_songs_copy_comes_first_then_the_copy_kept_then_the_rest():
    """L29, the owner's order (Dec 4): the song's own copy first, highlighted only, no link; then
    the copy kept; then the others in R2.12's ranking. Keep, Exact or Likely; the folder a link to
    the file, its path in the tooltip."""
    e = copies_entry()
    rows = copy_rows(e, 3)
    assert [(r["song"], r["pill"], r["mine"]) for r in rows] == [
        (3, "Likely", True), (1, "Keep", False), (2, "Exact", False)
    ]  # fmt: skip
    assert rows[0]["tip"] == MINE and rows[0]["text"] == "Old rips/Lumen Drift"
    assert rows[1]["tip"] == "Go to this file · Lumen Drift/Tide Tables/04.flac"
    assert [r["song"] for r in copy_rows(e, 2)] == [2, 1, 3]
    assert [r["song"] for r in copy_rows(e, 1)] == [1, 2, 3]
    assert copies_line(e) == "3 files · 1 exact, 1 likely"


def test_the_selected_songs_value_comes_first_then_the_rest_by_their_songs():
    """L31, the owner's order: the song's own spelling first, highlighted; then the rest by how
    many songs have each, each a link to its songs in Songs."""
    e = Entry(attention.NAMES_ARTIST, "Lumen Drift", "Lumen Drift", names=("Lumen Drift",
              "Lumen drift", "LumenDrift"), counts=(412, 3, 2), key="lumendrift")  # fmt: skip
    spreads = (Spread("artist", (("Lumen Drift", 412), ("Lumen drift", 3), ("LumenDrift", 2))),)
    rows = group_rows(e, Hit(0, (("artist", "LumenDrift"),)), spreads)
    assert [(r["text"], r["count"], r["mine"]) for r in rows] == [
        ("LumenDrift", "2 songs", True), ("Lumen Drift", "412 songs", False),
        ("Lumen drift", "3 songs", False),
    ]  # fmt: skip
    assert rows[0]["search"] == "" and rows[0]["tip"] == MINE
    assert rows[1]["search"] == 'artist=="Lumen Drift"' and rows[1]["tip"]
    assert ignore_tip(e, spreads) == "Ignore for all 417 songs with these spellings"


def test_an_album_spread_over_two_fields_has_a_caption_each():
    e = Entry(attention.ALBUM_DIFFERS, "LD/TT", "Tide Tables", album=1, fields=("year", "cover"))
    spreads = (Spread("year", (("2012", 7), ("2021", 2))), Spread("cover", (("", 5), (H1, 4))))
    rows = group_rows(e, Hit(0, (("year", "2021"), ("cover", H1))), spreads)
    assert [(r["type"], r["text"], r["mine"]) for r in rows] == [
        ("caption", "Year", False), ("value", "2021", True), ("value", "2012", False),
        ("caption", "Cover", False), ("value", "Cover 1", True), ("value", "No cover", False),
    ]  # fmt: skip
    assert rows[2]["search"] == 'album="Tide Tables" year=2012' and rows[5]["search"] == ""
    assert ignore_tip(e, spreads) == "Ignore for all 9 songs of this album until one changes"


def test_a_groups_value_opens_the_search_that_lists_its_songs():
    """L31: what R2.7's search can say: a spelling exactly as written (`==`), an album's value
    whole beside its title (`=`); a value holding a quote as a phrase; none for no value or a
    cover."""
    names = Entry(attention.NAMES_ALBUM, "K", "Kindling", names=("Kindling", "kindling"))
    assert search_of(names, "album", "kindling") == 'album=="kindling"'
    assert search_of(names, "artist", "Lumen  drift") == 'artist=="Lumen  drift"'
    assert search_of(names, "album", 'Say "hi"') == 'album:"Say hi"'
    differs = Entry(attention.ALBUM_DIFFERS, "LD/TT", "Tide Tables")
    assert search_of(differs, "year", "2021") == 'album="Tide Tables" year=2021'
    assert search_of(differs, "genre", "Ambient; Dub") == 'album="Tide Tables" genre="Ambient"'
    assert search_of(differs, "albumartist", "Lumen Drift") == (
        'album="Tide Tables" albumartist="Lumen Drift"'
    )
    assert search_of(differs, "album", "tide tables") == 'album="tide tables"'
    assert search_of(differs, "year", "") == search_of(differs, "cover", H1) == ""
    assert search_of(differs, "mood", "x") == "" and search_of(differs, "year", "x") == ""
    q = search.parse('album="Tide Tables" year=2021')
    assert q.equals == (search.Equals("album", "Tide Tables"),)
    assert q.compares == (search.Compare("year", "=", 2021),)
    assert value_text("year", "") == "No year" and value_text("albumartist", "") == (
        "No album artist"
    )
    assert value_text("cover", "x", ["a"]) == "Cover"


def test_how_a_songs_tags_differ_from_its_path_in_a_sentence_a_field():
    """L29: "The path says the year is 2021; the tag says 2012.\""""
    d = patterns.Difference
    assert path_text([d("year", "differs", "2021", "2012")]) == (
        "The path says the year is 2021; the tag says 2012."
    )
    assert path_text([d("genres", "missing", "Ambient"), d("albumartist", "case", "Lumen Drift",
                                                           "lumen drift")]) == (
        "The path says the genre is Ambient; the tag has none. The path spells the album artist"
        " Lumen Drift; the tag spells it lumen drift."
    )  # fmt: skip
    assert path_text([d("title", "differs", "Ebb")]).endswith("the tag says something else.")
    assert path_text([d("title", "case", "Ebb")]).endswith("the tag spells it another way.")


def test_each_card_has_its_heading_its_fixes_and_what_ignore_covers():
    """R2.8.1, decision 1, L35: each fix opens its dialog; Ignore's tooltip says what it covers;
    the suggestions drawn quieter, after the problems, with no Ignore, the covers' with Album art…
    and Find covers…, an album in one file with no fix; an album that differs with Edit tags and
    Look up…; a file that couldn't be read red, with its error, Show in folder and Move to trash
    (L34)."""
    entries = (
        copies_entry(),
        Entry(attention.PATH, "Lumen Drift/Tide Tables"),
        Entry(attention.ENCODING, "a.mp3", "Северный", song=3, key="cp1251"),
        Entry(attention.UNNAMED, "a.mp3", song=3),
        Entry(
            attention.UNREADABLE,
            "a.mp3",
            song=3,
            error="[Errno 13] Permission denied",
            cause="permission",
        ),
        Entry(attention.COVER_SMALL, "LD", album=4, width=300, height=300),
        Entry(attention.COVER_NONE, "LD", album=4),
        Entry(attention.ONE_FILE, "a.mp3", song=3, cue="Live.cue", length=3600.0),
        Entry(attention.ALBUM_DIFFERS, "LD", "Tide Tables", album=4, fields=("cover",)),
    )
    s = Survey(entries, {3: tuple(Hit(i) for i in range(len(entries)))},
               spreads={8: (Spread("cover", (("", 3), (H1, 1))),)})  # fmt: skip
    cards = cards_of(s, 3, '[["year", "differs", "2021", "2012"]]', "Ñåâåðíûé")
    by = {c["kind"]: c for c in cards}
    assert [c["index"] for c in cards] == list(range(9))
    assert [a["label"] for a in by[attention.COPIES]["actions"]] == ["Review…"]
    assert by[attention.PATH]["line"] == "The path says the year is 2021; the tag says 2012."
    assert [a["label"] for a in by[attention.PATH]["actions"]] == ["Infer…"]
    assert by[attention.PATH]["actions"][0]["tip"] == "Choose the tags to take from the file's path"
    assert by[attention.COPIES]["actions"][0]["tip"] == "Choose which of the 3 copies to keep"
    assert by[attention.ENCODING]["actions"][0]["tip"] == "Choose the encoding of the tag's text"
    assert by[attention.ENCODING]["heading"] == "Wrong encoding"
    assert by[attention.ENCODING]["line"] == (
        'The tags read "Ñåâåðíûé"; as Cyrillic (Windows-1251), "Северный"'
    )
    assert by[attention.UNNAMED]["actions"][0]["label"] == "Identify…"
    broken = by[attention.UNREADABLE]
    assert (broken["tone"], broken["error"]) == ("err", "[Errno 13] Permission denied")
    assert [a["label"] for a in broken["actions"]] == ["Retry", "Show in folder", "Move to trash"]
    assert [a["tip"] for a in broken["actions"]] == [
        "Read the file again", "Show the file in its folder",
        "Move the file to the trash"]  # fmt: skip
    assert broken["line"] == "File cannot be read. Check its permissions."  # slice 1's sentence
    assert broken["ignoreTip"] == "Ignore this problem until the file changes"
    small = by[attention.COVER_SMALL]
    assert (small["heading"], small["line"], small["level"], small["tone"]) == (
        "Cover under 500 × 500", "300 × 300", "suggestion", ""
    )  # fmt: skip
    assert [a["label"] for a in small["actions"]] == ["Album art…", "Find covers…"]
    covers = by[attention.COVER_NONE]["actions"]
    assert [a["label"] for a in covers] == ["Album art…", "Find covers…"]
    one = by[attention.ONE_FILE]
    assert (
        one["actions"] == [] and one["line"] == "a.mp3 and its Live.cue play as one song, 1:00:00."
    )
    assert [c["ignorable"] for c in cards] == [True] * 5 + [False] * 3 + [True]
    differs = by[attention.ALBUM_DIFFERS]
    assert [a["label"] for a in differs["actions"]] == ["Edit tags", "Look up…"]
    assert differs["actions"][0]["tip"] == "Edit the tags of 4 songs"  # the album's, its spread
    assert (
        by[attention.COPIES]["ignoreTip"] == "Ignore for these 3 copies until one of them changes"
    )
    assert by[attention.PATH]["ignoreTip"].startswith("Ignore for this folder")
    for c in cards:  # labels a word or two (R6.12), "…" only where choices follow
        assert all(len(a["label"].split()) <= 3 for a in c["actions"])


# ---------- in the library ----------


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
    return Tags(title=title, artist=artist, album=album, year=year, has_cover=True, **kw)


LIBRARY = [
    ("LD/TT/01.flac", tags("Neap Tide"), None, None),
    ("LD/TT/02.flac", tags("Spring Tide"), None, None),
    ("LD/TT/03.flac", tags("Slack Water"), None, None),
    ("LD/TT/04.flac", tags("Moonpull", artist="Lumen drift", year=2021), None, None),
    ("MO/K/01.flac", tags("Kindling", "Mara Okafor", "Kindling", albumartist="Mara Okafor"), H1,
     None),
    ("Old/K/01.flac", tags("Kindling", "Mara Okafor", "Kindling", albumartist="Mara Okafor"), H1,
     None),
    ("MO/broken.mp3", None, None, "[Errno 13] Permission denied"),
    ("MO/Solo/01.flac", tags("Alone", "Mara Okafor", "Solo", albumartist="Mara Okafor"), None,
     None),  # nothing to look at
]  # fmt: skip


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    put(i, LIBRARY)
    i.write(lambda c: c.execute("UPDATE song SET path_diff = NULL")).result()
    yield i
    i.close()


@pytest.fixture
def lib(index, tmp_path, qapp, qtbot):
    library = bridges.Library(str(tmp_path / "Music"), index, str(tmp_path), ThreadPoolExecutor)
    yield library
    library.close()


def ids(index):
    return dict(index.read().execute("SELECT path, id FROM song"))


def role(model, row, name):
    names = {bytes(v).decode(): k for k, v in model.roleNames().items()}
    return model.data(model.index(row, 0), names[name])


def test_every_list_marks_its_songs_and_folders_dot_what_is_beneath(lib, index):
    """R2.8.2, R2.9.5, L33: Songs' rows, Folders' files and folders, an album's page's rows: a
    mark, amber, red for a file that couldn't be read, its problems in its tooltip; a folder's
    dot with its counts; marks found again after a dismissal."""
    songs = lib.property("songs")
    marks = {role(songs, r, "path"): (role(songs, r, "mark"), role(songs, r, "problem"))
             for r in range(songs.rowCount())}  # fmt: skip
    assert marks["LD/TT/04.flac"] == (
        "warn",
        "Artist spelled 2 ways · album's songs differ in year",
    )
    assert marks["LD/TT/01.flac"] == ("", "")
    assert marks["MO/K/01.flac"] == marks["Old/K/01.flac"] == ("warn", "2 copies")
    folders_view = lib.property("folders")
    model = folders_view.property("model")
    dots = {model._value(model.row(r), "path"): (model._value(model.row(r), "dot"),
                                                  model._value(model.row(r), "dotTip"))
            for r in range(model.rowCount())}  # fmt: skip
    assert dots["MO"] == ("err", "1 song with copies · 1 file couldn't be read")
    assert dots["LD"] == ("warn", "1 song whose artist is spelled another way · 1 that differ"
                                  " from their album")  # fmt: skip
    folders_view.open("MO")
    broken = next(r for r in range(model.rowCount()) if model.row(r)["path"] == "MO/broken.mp3")
    assert model._value(model.row(broken), "mark") == "err"
    assert model._value(model.row(broken), "dimmed") is False
    assert model.problemsAt(broken) and not model.problemsAt(99)
    # Albums' tiles: their songs' problems (R2.8.2)
    albums = lib.property("albums")
    dots = {role(albums, r, "title"): (role(albums, r, "dot"), role(albums, r, "dotTip"))
            for r in range(albums.rowCount())}  # fmt: skip
    assert dots["Tide Tables"] == ("warn", "1 song whose artist is spelled another way · the"
                                           " album's songs differ in year")  # fmt: skip
    assert dots["Kindling"] == ("warn", "2 songs with copies")
    # the album's page
    album = lib.property("album")
    lib.openAlbum(index.read().execute("SELECT album_id FROM song WHERE path = 'LD/TT/04.flac'")
                  .fetchone()[0])  # fmt: skip
    tracks = album.property("songs")
    assert [role(tracks, r, "mark") for r in range(tracks.rowCount())] == ["", "", "", "warn"]


def test_an_ignored_unreadable_file_is_dimmed_with_no_mark(lib, index, qtbot):
    """Decision 4, L34: once ignored, it stays listed, dimmed."""
    entry = next(
        e for e in lib.property("attention")._survey.entries if e.kind == attention.UNREADABLE
    )
    from musikata_core import rootfiles

    index.write(lambda c: rootfiles.load_ignored(c, [attention.dismissal_of(entry, "t")])).result()
    with qtbot.waitSignal(lib.marksChanged, timeout=WAIT):
        lib.property("attention").refresh()
    model = lib.property("folders").property("model")
    lib.property("folders").open("MO")
    broken = next(r for r in range(model.rowCount()) if model.row(r)["path"] == "MO/broken.mp3")
    assert model._value(model.row(broken), "dimmed") is True
    assert model._value(model.row(broken), "mark") == ""
    # its row's tooltip says why it is dimmed, in Folders' List and every list of songs (L34)
    assert model._value(model.row(broken), "problem") == IGNORED_TIP
    songs = lib.property("songs")
    song = next(r for r in range(songs.rowCount()) if songs.row(r)["path"] == "MO/broken.mp3")
    role = {bytes(v).decode(): k for k, v in songs.roleNames().items()}
    assert songs.data(songs.index(song), role["dimmed"]) is True
    assert songs.data(songs.index(song), role["problem"]) == IGNORED_TIP
    assert lib.marks.dot("MO") == "warn"
    for row in ("SongRow.qml", "TrackRow.qml", "FolderListRow.qml"):
        qml = tree.qml(row)
        assert "ToolTip.visible: hover.hovered && row.dimmed" in qml, row
        assert "ToolTip.text: row.problem" in qml, row


class Edit(QObject):
    """The Edit tags panel's opening and closing, as the Problems panel sees it."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self._opened = False
        self.asked = 0

    def open_(self):
        self._opened = True
        self.changed.emit()

    @Slot()
    def hide(self):
        self.asked += 1  # it asks first: still open until answered
        self.changed.emit()

    opened = Property(bool, lambda self: self._opened, notify=changed)


class Needs(QObject):
    def __init__(self):
        super().__init__()
        self.acted = []

    def act_on(self, e, action):
        self.acted.append((e.kind, action))


class Removing(QObject):
    def __init__(self):
        super().__init__()
        self.asked = []

    @Slot(str)
    def askFile(self, path):  # noqa: N802
        self.asked.append(path)


class Player(QObject):
    def __init__(self):
        super().__init__()
        self.played = []

    def play_songs(self, songs, source):
        self.played.append((songs, source))


@pytest.fixture
def panel(lib, index):
    edit, needs, removing, player = Edit(), Needs(), Removing(), Player()
    p = ProblemsPanel(lib, index.read, edit=edit, needs=needs, removing=removing, player=player)
    p.edit_, p.needs_, p.removing_, p.player_ = edit, needs, removing, player
    yield p
    p.close()


def row_of(model, path):
    return next(r for r in range(model.rowCount()) if role(model, r, "path") == path)


def test_the_panel_opens_on_a_rows_song_and_follows_the_selection_clicked_last(lib, panel):
    """R2.8.1, L09: a mark's or the menu's Problems opens it on the row's song; it then follows
    the list's selection, showing the song clicked last and how many are selected."""
    songs = lib.property("songs")
    lib.show("songs")
    assert not panel.property("opened")
    panel.openRow(songs, row_of(songs, "LD/TT/04.flac"))
    assert panel.property("opened") and panel.property("title") == "Moonpull"
    assert panel.property("line") == "Lumen drift · 04.flac"
    assert [c["kind"] for c in panel.property("problems")] == [attention.NAMES_ARTIST,
                                                              attention.ALBUM_DIFFERS]  # fmt: skip
    assert panel.property("suggestions") == [] and panel.property("emptyText") == ""
    songs.click(row_of(songs, "MO/K/01.flac"), False, False)
    assert panel.property("title") == "Kindling" and panel.property("selectedText") == ""
    songs.click(row_of(songs, "LD/TT/04.flac"), True, False)  # Ctrl: added, clicked last
    assert panel.property("title") == "Moonpull"
    assert panel.property("selectedText") == "1 of 2 selected"
    songs.click(row_of(songs, "MO/Solo/01.flac"), False, False)
    assert panel.property("emptyText") == NOTHING and panel.property("problems") == []
    songs.clearSelection()  # nothing selected: the song shown stays
    assert panel.property("title") == "Alone"
    panel.hide()
    assert not panel.property("opened")


def test_the_panel_follows_the_view_opened_and_says_to_select_a_song(lib, panel):
    """R2.8.1: Folders, Songs, an album's and an artist's page; a view with no songs listed has
    none to show."""
    lib.show("albums")
    panel.openCurrent()
    assert panel.property("opened") and panel.property("emptyText") == NO_SONG
    lib.show("folders")
    model = lib.property("folders").property("model")
    lib.property("folders").open("MO")
    model.click(next(r for r in range(model.rowCount())
                     if model.row(r)["path"] == "MO/broken.mp3"), False, False)  # fmt: skip
    assert panel.property("title") == "broken.mp3" and panel.property("line") == "MO"
    (card,) = panel.property("problems")
    assert card["kind"] == attention.UNREADABLE and card["tone"] == "err"
    lib.show("songs")  # a view with nothing selected: the song shown stays
    assert panel.property("title") == "broken.mp3"
    assert panel.source_of_view() is lib.property("songs")
    # Needs attention's page (decision 7): its selection followed as the library views' are
    lib.show("attention")
    page = lib.property("attention")
    assert panel.source_of_view() is page
    page.choose("names")
    marked = next(r for r in range(page.rowCount())
                  if page.song_at(r) is not None and lib.marks.mark(page.song_at(r)))  # fmt: skip
    page.click(marked, False, False)  # a song spelling the name another way
    assert panel.property("song") == page.last_song() and panel.property("problems")


def test_every_song_of_a_group_has_its_card_its_own_value_highlighted(lib, panel):
    """R2.8.1, the owner (Dec 4): Neap Tide spells its artist the most used way and has the
    album's most used year, so it bears no mark, but the panel shows both groups' cards, its own
    spelling and year first and highlighted, their fixes and Ignore covering the whole group; as
    it does for a spelling's example song selected on Needs attention's page."""
    songs = lib.property("songs")
    lib.show("songs")
    row = row_of(songs, "LD/TT/01.flac")
    assert lib.marks.mark(songs.song_at(row)) == ""
    panel.openRow(songs, row)
    names, differs = panel.property("problems")
    assert (names["kind"], differs["kind"]) == (attention.NAMES_ARTIST, attention.ALBUM_DIFFERS)
    assert [(r["text"], r["mine"]) for r in names["rows"]] == [("Lumen Drift", True),
                                                              ("Lumen drift", False)]  # fmt: skip
    assert names["rows"][0]["tip"] == MINE and names["rows"][1]["search"]
    assert (differs["rows"][0]["text"], differs["rows"][0]["mine"]) == ("2012", True)
    assert names["ignoreTip"].startswith("Ignore for all ")  # the whole group's
    panel.act(names["index"], "merge")
    assert panel.needs_.acted[-1] == (attention.NAMES_ARTIST, "merge")
    # Needs attention's page: the most used spelling's example song, selected
    lib.show("attention")
    page = lib.property("attention")
    page.choose("names")
    listed = [r for r in range(page.rowCount()) if page.song_at(r) is not None]
    example = next(r for r in listed if not lib.marks.mark(page.song_at(r)))
    page.click(example, False, False)
    assert panel.property("song") == page.song_at(example)
    assert [c["kind"] for c in panel.property("problems")][:1] == [attention.NAMES_ARTIST]
    assert panel.property("emptyText") == ""


def test_a_cards_fix_opens_its_dialog_and_ignore_dismisses_it(lib, panel):
    """Decision 1: each fix opens Needs attention's dialog; only Ignore acts at once; Move to
    trash asks first; ▶ plays a copy."""
    songs = lib.property("songs")
    panel.openRow(songs, row_of(songs, "LD/TT/04.flac"))
    names, differs = panel.property("problems")
    panel.act(names["index"], "merge")
    panel.act(differs["index"], "edit")
    panel.act(differs["index"], "lookup")
    panel.act(names["index"], "ignore")
    panel.act(99, "merge")  # no such card: nothing
    assert panel.needs_.acted == [(attention.NAMES_ARTIST, "merge"),
                                  (attention.ALBUM_DIFFERS, "edit"),
                                  (attention.ALBUM_DIFFERS, "lookup"),
                                  (attention.NAMES_ARTIST, "ignore")]  # fmt: skip
    lib.property("folders").open("MO")
    model = lib.property("folders").property("model")
    panel.openRow(model, next(r for r in range(model.rowCount())
                              if model.row(r)["path"] == "MO/broken.mp3"))  # fmt: skip
    panel.act(panel.property("problems")[0]["index"], "trash")
    panel.act(panel.property("problems")[0]["index"], "retry")
    assert panel.removing_.asked == ["MO/broken.mp3"]
    assert panel.needs_.acted[-1] == (attention.UNREADABLE, "retry")
    panel.playCopy(7)
    assert panel.player_.played == [([7], "Copies")]


def test_one_of_the_panel_and_edit_tags_at_a_time(lib, panel):
    """R2.8.1: opening it asks Edit tags to close (its ask-to-save rule); Edit tags opening closes
    it."""
    songs = lib.property("songs")
    panel.edit_.open_()
    panel.openRow(songs, 0)
    assert panel.edit_.asked == 1 and panel.property("opened")
    panel.edit_._opened = False
    panel.edit_.changed.emit()
    assert panel.property("opened")
    panel.edit_.open_()  # Edit tags opened again: it gives it the place
    assert not panel.property("opened")


def test_a_copys_folder_opens_folders_at_the_file_and_a_value_lists_its_songs(lib, panel, index):
    """L29: the folder a link to the file in Folders, selected; L31: a value's songs in Songs."""
    leaving = []
    lib.leaving.connect(lambda: leaving.append(lib.property("view")))
    lib.show("songs")
    panel.goToFile("Old/K/01.flac")
    assert lib.property("view") == "folders" and leaving[-1] == "songs"
    folders_view = lib.property("folders")
    assert folders_view.property("path") == "Old/K"
    model = folders_view.property("model")
    assert model.selected_songs() == [ids(index)["Old/K/01.flac"]]
    assert model.last_song() == ids(index)["Old/K/01.flac"]
    panel.goToFile("Nowhere/x.flac")  # gone: nothing
    assert folders_view.property("path") == "Old/K"
    panel.showSongs('artist:"Lumen drift"')
    assert lib.property("view") == "songs" and lib.property("search") == 'artist:"Lumen drift"'
    panel.showSongs("")
    assert lib.property("search") == 'artist:"Lumen drift"'


def test_the_tours_step_opens_the_panel_on_the_selection_and_the_next_closes_it(lib, panel):
    """A1.6: L29's and L31's screens open it as its key does."""
    songs = lib.property("songs")
    lib.show("songs")
    songs.click(row_of(songs, "LD/TT/04.flac"), False, False)
    panel.go({"view": "songs", "problems": True})
    assert panel.property("opened") and panel.property("title") == "Moonpull"
    panel.go({"view": "songs"})
    assert not panel.property("opened")


def test_its_keys_open_the_panel_and_close_it_again_and_tooltips_name_them(lib, panel):
    """R2.8.1, R6.9: Ctrl+I (Cmd+I) and F4 open it on the selection and close it again; the
    mark's and the menu entry's tooltips name the key."""
    from musikata import shortcuts

    songs = lib.property("songs")
    lib.show("songs")
    songs.click(row_of(songs, "LD/TT/04.flac"), False, False)
    panel.toggleCurrent()
    assert panel.property("opened") and panel.property("title") == "Moonpull"
    panel.toggleCurrent()
    assert not panel.property("opened")
    main = tree.qml("Main.qml")
    key = tree.qml_item(main, "problemsKey")
    assert 'sequences: ["Ctrl+I", "F4"]' in key and "win.problems.toggleCurrent()" in key
    assert shortcuts.tip_keys(False)["problems"] == "Ctrl+I"
    assert shortcuts.tip_keys(True)["problems"] == "Cmd+I"
    assert 'Theme.keyed(mark.tip, "problems")' in tree.qml("ProblemMark.qml")
    assert 'Theme.keyed(qsTr("What needs attention in the song"), "problems")' in tree.qml_item(
        tree.qml("SongMenu.qml"), "problemsRow"
    )


def test_needs_attentions_rows_open_the_panel_on_a_double_click_and_its_keys_too(lib, panel):
    """R2.8, R2.8.1, #155 item 7: selecting a song on Needs attention doesn't open the panel; a
    double click on its row does (openRow, as the QML calls it), and it then follows the page's
    selection; Ctrl+I and F4 (toggleCurrent) close it and open it on the page's selection. The
    page's rows carry no marks."""
    lib.show("attention")
    page = lib.property("attention")
    rows = [r for r in range(page.rowCount()) if page.song_at(r) is not None]
    page.click(rows[0], False, False)
    assert not panel.property("opened")
    panel.openRow(page, rows[1])
    assert panel.property("opened") and panel.property("song") == page.song_at(rows[1])
    page.click(rows[0], False, False)
    assert panel.property("song") == page.song_at(rows[0])
    panel.toggleCurrent()
    assert not panel.property("opened")
    panel.toggleCurrent()
    assert panel.property("opened") and panel.property("song") == page.song_at(rows[0])
    view = tree.qml("AttentionView.qml")
    assert "ProblemMark" not in view and "openRow(view.model, row.index)" in view
    assert "onDoubleTapped" in view[view.index('objectName: "attentionSong"') :]


def test_a_rows_song_has_problems_for_the_menu_only_when_it_has_any(lib):
    songs = lib.property("songs")
    assert songs.problemsAt(row_of(songs, "LD/TT/04.flac"))
    assert not songs.problemsAt(row_of(songs, "MO/Solo/01.flac"))
    assert songs.problemsAt(row_of(songs, "LD/TT/01.flac"))  # on the groups' most used values
    assert not songs.problemsAt(-1)
    assert songs.last_song() is None and songs.selected_count() == 0


# ---------- in the window ----------


@pytest.fixture
def shell(tmp_path, qapp, qtbot):
    """MusiKata over LIBRARY's rows and a root holding them, not scanned again."""
    music = tmp_path / "Music"
    (music / ".musikata").mkdir(parents=True)
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(music), env, FakeClock(datetime.now(UTC) - timedelta(minutes=1)),
                 lambda: ThreadPoolExecutor(1))  # fmt: skip
    put(s.index, LIBRARY)
    for sql in (
        "UPDATE song SET has_cover = 0",
        "UPDATE album SET thumb = NULL",
        "UPDATE folder SET thumb = NULL, mosaic = NULL",
    ):  # no cover files: none to serve
        s.index.write(lambda c, sql=sql: c.execute(sql)).result()
    s.library.reload()
    s.window.show()
    yield s
    s.close()


def find(shell, name):
    return tree.named(shell.window.contentItem(), name, visible=True)


def settled(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)
    shell.window.grabWindow()


@pytest.mark.slow
def test_the_panel_and_the_marks_load_in_the_window_with_no_qml_warning(shell, qtbot, qtlog):
    """L29, L31, L33, L34 in the window: the marks on Folders' tiles and Songs' rows, Ctrl+I
    opening the panel on the selection, its cards in their boxes, its × closing it."""
    lib, problems_panel = shell.library, shell.engine.rootObjects()[0].property("problems")
    qtbot.waitUntil(lambda: lib.marks.revision > 0, timeout=WAIT)
    lib.show("folders")
    settled(shell, qtbot)
    assert find(shell, "stateDot")
    lib.property("folders").open("LD/TT")
    settled(shell, qtbot)
    assert find(shell, "problemMark")
    lib.show("songs")
    songs = lib.property("songs")
    songs.click(row_of(songs, "LD/TT/04.flac"), False, False)
    settled(shell, qtbot)
    assert find(shell, "rowMark") and find(shell, "markHead")
    QTest.keyClick(shell.window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: bool(find(shell, "problemsPanel")), timeout=WAIT)
    settled(shell, qtbot)
    assert problems_panel.property("title") == "Moonpull"
    assert find(shell, "problemCard-" + attention.NAMES_ARTIST)
    assert find(shell, "problemCard-" + attention.ALBUM_DIFFERS)
    assert find(shell, "problemIgnore") and find(shell, "problemAction-merge")
    # each card's buttons at its right edge, as a dialog's, Ignore rightmost (the owner's, Dec 4)
    cards = [i for i in tree.walk(shell.window.contentItem())
             if i.objectName().startswith("problemCard-") and i.isVisible()]  # fmt: skip
    assert len(cards) == 2
    for card in cards:
        (row,) = [i for i in tree.walk(card) if i.objectName() == "problemActions"]
        right = row.mapToItem(card, QPointF(row.width(), 0)).x()
        assert right == pytest.approx(card.width() - 16)
        buttons = [i for i in row.childItems() if i.isVisible() and i.objectName()]
        assert max(buttons, key=lambda i: i.x()).objectName() == "problemIgnore"
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []
    songs.click(row_of(songs, "MO/K/01.flac"), False, False)
    settled(shell, qtbot)
    assert find(shell, "playCopy") and len(find(shell, "problemRow")) == 2
    lib.show("folders")
    lib.property("folders").open("MO")
    model = lib.property("folders").property("model")
    model.click(next(r for r in range(model.rowCount())
                     if model.row(r)["path"] == "MO/broken.mp3"), False, False)  # fmt: skip
    settled(shell, qtbot)
    assert find(shell, "problemError") and find(shell, "copyError")
    assert layout.faults(shell.window) == []
    close = find(shell, "closeProblems")[0]
    at = close.mapToScene(QPointF(close.width() / 2, close.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    assert not problems_panel.property("opened")
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    # a folder shown is a link (#155 item 1): a click opens Folders at the file, not selecting
    # its row; Back returns
    lib.show("attention")
    page = lib.property("attention")
    page.choose("unreadable")
    settled(shell, qtbot)
    (link,) = find(shell, "attentionFolder")
    at = link.mapToScene(QPointF(link.width() / 2, link.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: lib.property("view") == "folders", timeout=WAIT)
    folders_model = lib.property("folders").property("model")
    assert folders_model.selected_songs() == [ids(shell.index)["MO/broken.mp3"]]
    assert page.selected_songs() == []
    shell.navigation.back()
    qtbot.waitUntil(lambda: lib.property("view") == "attention", timeout=WAIT)
    # an album whose songs differ: its heading's album a link to its page (#155 item 8)
    page.choose("albums")
    settled(shell, qtbot)
    (album,) = find(shell, "headingAlbum")
    assert album.property("text") == "Tide Tables"
    at = album.mapToScene(QPointF(album.width() / 2, album.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
    shell.navigation.back()
    qtbot.waitUntil(lambda: lib.property("view") == "attention", timeout=WAIT)
    assert find(shell, "attentionValues")  # its songs' own years in the album's place
    settled(shell, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []
    # Needs attention (#155 item 7): a double click on a song's row opens the panel on it, the
    # current row with its ▶; F4 and Ctrl+I close and open it on the page's selection
    page.choose("all")
    settled(shell, qtbot)
    row = find(shell, "attentionSong")[0]
    at = row.mapToScene(QPointF(80, row.height() / 2)).toPoint()
    QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: problems_panel.property("opened"), timeout=WAIT)
    assert page.last_song() is not None and problems_panel.property("song") == page.last_song()
    settled(shell, qtbot)
    assert len(find(shell, "playAttentionSong")) == 1  # the current row's, the pointer on it
    QTest.keyClick(shell.window, Qt.Key.Key_F4)
    qtbot.waitUntil(lambda: not problems_panel.property("opened"), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: problems_panel.property("opened"), timeout=WAIT)
    assert problems_panel.property("song") == page.last_song()
    settled(shell, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []


def test_a_spellings_link_lists_only_its_own_songs_and_a_values_its_albums(index):
    """L31's links through R2.7's search: a spelling's (`==`) lists only the songs spelled so,
    not those differing in case alone; an album's value's (`=`) the album's songs with it."""
    c = index.read()

    def found(text):
        condition, params = search.condition(search.parse(text))
        return {p for (p,) in c.execute(f"SELECT path FROM song WHERE {condition}", params)}

    e = Entry(attention.NAMES_ARTIST, "Lumen Drift", "Lumen Drift")
    assert found(search_of(e, "artist", "Lumen drift")) == {"LD/TT/04.flac"}
    assert found('artist:"Lumen drift"') >= {"LD/TT/01.flac", "LD/TT/04.flac"}  # contains
    differs = Entry(attention.ALBUM_DIFFERS, "LD/TT", "Tide Tables")
    assert found(search_of(differs, "year", "2021")) == {"LD/TT/04.flac"}
    assert found(search_of(differs, "year", "2012")) == {
        "LD/TT/01.flac", "LD/TT/02.flac", "LD/TT/03.flac"
    }  # fmt: skip
    assert problems.level_of(attention.NAMES_ARTIST) == problems.PROBLEM
