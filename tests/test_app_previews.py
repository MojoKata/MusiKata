"""The preview players (src/musikata/previews.py, the Player's side of them in bridges.py,
PreviewButton.qml; R7.11): a song heard by itself from a Needs attention row, a copy in the
Problems panel and in Review…, and a row of the tools' preview table, on an engine of its own; the
queue's song paused as a preview starts and the preview paused as the queue's plays again; one
preview at a time, each button its own, paused ones kept until their place closes, ended ones
forgotten; the queue's volume, device, ReplayGain and equalizer; and what a button shows.

Both engines are stand-ins that play nothing (`FakeEngine`, tests/fakes.py), each on a playback
thread of its own as the real ones are: what they say comes back queued, so a test waits for it.

Why: a preview that touched the queue would lose what the user was listening to for the sake of
checking one file, and one that played over the queue's song, or never let go, would be noise a
user can't find the source of."""

import os
import random

import pytest
import tree
from fakes import FakeEngine, fill
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtQml import QQmlComponent, QQmlEngine
from waits import WAIT

from musikata import bridges, preview, previews
from musikata.player import gain_of
from musikata.previews import PAUSE, PREVIEW, RESUME, Found, Held
from musikata_core import db, settings
from musikata_core.tags import Tags
from musikata_core.tags.tools import Planned, Song

SONGS = [
    {"path": f"LD/GH/0{n}.flac", "title": t, "artist": "Lumen Drift", "album": "Glass Harbor",
     "track": n, "rg_track_gain": g, "rg_track_peak": 0.5, "rg_album_gain": -6.0,
     "rg_album_peak": 0.6, "genres": ("Rock",)}
    for n, t, g in ((1, "Tidewater", -7.0), (2, "Glass Harbor", -5.0), (3, "Breakers", -9.0))
]  # fmt: skip
TRACK = {"01.flac": 0.4467, "02.flac": 0.5623, "03.flac": 0.3548}  # -7, -5, -9 dB, alone


# ---------- what a button shows (plain functions) ----------


def test_the_ring_is_how_far_through_its_song_and_none_while_its_length_isnt_known():
    assert previews.fraction(30.0, 120.0) == 0.25
    assert previews.fraction(0.0, 120.0) == 0.0  # at the start: no border
    assert previews.fraction(130.0, 120.0) == 1.0 and previews.fraction(-1.0, 120.0) == 0.0
    assert previews.fraction(30.0, 0.0) == 0.0 and previews.fraction(30.0, -1.0) == 0.0


def test_the_tooltip_says_what_a_click_does_preview_pause_or_resume():
    assert previews.tip_of(playing=True, seconds=0.0) == PAUSE == "Pause this song"
    assert previews.tip_of(playing=False, seconds=12.5) == RESUME == "Resume this song"
    assert previews.tip_of(playing=False, seconds=0.0) == PREVIEW == "Preview this song"
    assert previews.state_of(Held("/m/a.flac", 30.0, 120.0), True) == {
        "playing": True, "progress": 0.25, "tip": PAUSE}  # fmt: skip


def test_a_button_is_its_places_by_the_word_before_its_first_colon():
    assert previews.in_place("attention:3:LD/GH/01.flac", "attention")
    assert previews.in_place("table:0:/m/C:/x.flac", "table")
    assert not previews.in_place("attention:3:x", "table")
    assert not previews.in_place("attentions:3:x", "attention")


# ---------- the previews' engine (a fake one) ----------


class Made:
    """The preview engine, made when asked for, counted; `found` what `find` answers, by path;
    `quieted` each time the queue's song was paused."""

    def __init__(self):
        self.engines, self.quieted, self.asked = [], 0, []

    def make(self):
        engine = FakeEngine()
        self.engines.append(engine)
        return engine

    @property
    def engine(self):
        return self.engines[-1]

    def find(self, song, path):
        self.asked.append((song, path))
        if "gone" in path:
            return "That song is no longer in the library"
        return Found(path if os.path.isabs(path) else "/m/" + path, 0.5, None)

    def quiet(self):
        self.quieted += 1


@pytest.fixture
def made(qapp):
    m = Made()
    p = previews.Previews(m.make, m.find, m.quiet)
    yield p, m
    p.close()


def states(p):
    return p.property("states")


def began(qtbot, m, n):
    """Until the preview engine was asked for its nth song."""
    qtbot.waitUntil(lambda: m.engines and len(m.engine.played()) >= n, timeout=WAIT)


def test_a_button_plays_its_song_pausing_the_queues_then_pauses_and_resumes_it(made, qtbot):
    p, m = made
    assert m.engines == [] and states(p) == {}  # no engine until a preview plays
    p.toggle("review:/m/a.flac", 7, "/m/a.flac")
    began(qtbot, m, 1)
    assert m.asked == [(7, "/m/a.flac")] and m.quieted == 1
    assert m.engine.played() == ["a.flac"] and m.engine.at == 0.0
    assert states(p) == {"review:/m/a.flac": {"playing": True, "progress": 0.0, "tip": PAUSE}}
    qtbot.waitUntil(lambda: p._held["review:/m/a.flac"].length == 42.0, timeout=WAIT)
    m.engine.moved.emit(21.0)
    assert states(p)["review:/m/a.flac"]["progress"] == 0.5  # its ring, half way round
    p.toggle("review:/m/a.flac", 7, "/m/a.flac")  # ⏸
    qtbot.waitUntil(lambda: ("pause",) in m.engine.asked, timeout=WAIT)
    assert states(p) == {"review:/m/a.flac": {"playing": False, "progress": 0.5, "tip": RESUME}}
    p.toggle("review:/m/a.flac", 7, "/m/a.flac")  # ▶ again: on from where it paused
    qtbot.waitUntil(lambda: ("resume",) in m.engine.asked, timeout=WAIT)
    assert m.quieted == 2 and m.engine.played() == ["a.flac"] and len(m.engines) == 1
    assert states(p)["review:/m/a.flac"]["playing"] is True


def test_another_button_pauses_the_one_playing_which_later_goes_on_from_its_place(made, qtbot):
    p, m = made
    p.toggle("table:0:/m/a.flac", -1, "/m/a.flac")
    began(qtbot, m, 1)
    qtbot.waitUntil(lambda: p._held["table:0:/m/a.flac"].length == 42.0, timeout=WAIT)
    m.engine.moved.emit(10.5)
    p.toggle("table:1:/m/b.flac", -1, "/m/b.flac")
    began(qtbot, m, 2)
    assert states(p) == {
        "table:0:/m/a.flac": {"playing": False, "progress": 0.25, "tip": RESUME},
        "table:1:/m/b.flac": {"playing": True, "progress": 0.0, "tip": PAUSE},
    }
    assert m.engine.at == 0.0
    qtbot.waitUntil(lambda: p._held["table:1:/m/b.flac"].length == 42.0, timeout=WAIT)
    m.engine.moved.emit(4.2)
    p.toggle("table:0:/m/a.flac", -1, "/m/a.flac")  # the first again: from where it was
    began(qtbot, m, 3)
    assert m.engine.played() == ["a.flac", "b.flac", "a.flac"] and m.engine.at == 10.5
    assert [s["playing"] for s in states(p).values()] == [True, False]
    assert states(p)["table:1:/m/b.flac"]["progress"] == 0.1


def test_the_same_file_shown_twice_is_two_previews(made, qtbot):
    p, m = made
    p.toggle("attention:4:LD/GH/01.flac", 1, "")
    began(qtbot, m, 1)
    qtbot.waitUntil(lambda: p._held["attention:4:LD/GH/01.flac"].length == 42.0, timeout=WAIT)
    m.engine.moved.emit(21.0)
    p.toggle("problems:0:LD/GH/01.flac", 1, "LD/GH/01.flac")
    began(qtbot, m, 2)
    assert m.engine.at == 0.0  # its own, from the start
    assert states(p)["attention:4:LD/GH/01.flac"] == {
        "playing": False, "progress": 0.5, "tip": RESUME}  # fmt: skip


def test_a_move_of_the_song_before_isnt_taken_for_the_new_ones(made, qtbot):
    p, m = made
    p.toggle("table:0:/m/a.flac", -1, "/m/a.flac")
    began(qtbot, m, 1)
    qtbot.waitUntil(lambda: p._held["table:0:/m/a.flac"].length == 42.0, timeout=WAIT)
    p.toggle("table:1:/m/b.flac", -1, "/m/b.flac")
    m.engine.moved.emit(30.0)  # the first's, still on its way as the second is asked for
    assert states(p)["table:1:/m/b.flac"]["progress"] == 0.0
    assert p._held["table:0:/m/a.flac"].seconds == 0.0


def test_at_its_end_a_preview_is_forgotten_and_its_button_at_rest(made, qtbot):
    p, m = made
    p.toggle("review:/m/a.flac", 3, "/m/a.flac")
    began(qtbot, m, 1)
    m.engine.ended.emit(m.engine.ticket - 1)  # an older song's end: nothing
    assert "review:/m/a.flac" in states(p)
    m.engine.ended.emit(m.engine.ticket)
    assert states(p) == {}
    p.toggle("review:/m/a.flac", 3, "/m/a.flac")  # ▶ again: from the start
    began(qtbot, m, 2)
    assert m.engine.at == 0.0


def test_a_preview_that_fails_is_forgotten_and_said_in_the_app_log(made, qtbot, caplog):
    p, m = made
    p.toggle("review:/m/a.flac", 3, "/m/a.flac")
    began(qtbot, m, 1)
    m.engine.failed.emit(m.engine.ticket, "couldn't open it")
    assert states(p) == {}
    assert "couldn't preview review:/m/a.flac: couldn't open it" in caplog.text


def test_a_song_that_cant_play_plays_nothing_and_leaves_the_queue_alone(made, qtbot, caplog):
    p, m = made
    p.toggle("review:gone.flac", 3, "gone.flac")
    assert m.engines == [] and m.quieted == 0 and states(p) == {}
    assert "couldn't preview gone.flac: That song is no longer in the library" in caplog.text


def test_a_place_closing_lets_go_of_its_previews_and_stops_the_one_playing(made, qtbot):
    p, m = made
    p.toggle("attention:1:a.flac", 1, "")
    began(qtbot, m, 1)
    p.toggle("review:/m/b.flac", 2, "/m/b.flac")
    began(qtbot, m, 2)
    p.release("attention")  # paused there: let go, the one playing goes on
    assert list(states(p)) == ["review:/m/b.flac"] and ("stop",) not in m.engine.asked
    p.release("table")  # none there: nothing
    p.release("review")
    qtbot.waitUntil(lambda: ("stop",) in m.engine.asked, timeout=WAIT)
    assert states(p) == {}
    p.toggle("review:/m/b.flac", 2, "/m/b.flac")  # its button again: from the start
    began(qtbot, m, 3)
    assert m.engine.at == 0.0


def test_the_queue_playing_again_pauses_the_preview_playing_and_only_that(made, qtbot):
    p, m = made
    p.hush()  # none: nothing
    assert m.engines == []
    p.toggle("review:/m/a.flac", 3, "/m/a.flac")
    began(qtbot, m, 1)
    p.hush()
    qtbot.waitUntil(lambda: ("pause",) in m.engine.asked, timeout=WAIT)
    assert states(p)["review:/m/a.flac"]["playing"] is False
    p.hush()  # already paused: no second pause
    qtbot.wait(50)
    assert m.engine.asked.count(("pause",)) == 1


def test_the_volume_and_device_reach_the_engine_as_it_is_made_and_after(made, qtbot):
    p, m = made
    p.set_gain(0.25)
    p.choose_device("usb-dac")
    p.toggle("review:/m/a.flac", 3, "/m/a.flac")
    began(qtbot, m, 1)
    qtbot.waitUntil(lambda: ("volume", 0.25) in m.engine.asked, timeout=WAIT)
    assert m.engine.device == "usb-dac"
    p.set_gain(0.5)
    p.choose_device("")
    qtbot.waitUntil(lambda: ("volume", 0.5) in m.engine.asked and m.engine.device == "",
                    timeout=WAIT)  # fmt: skip


def test_closed_it_lets_go_of_the_players_methods_and_plays_nothing(made, qtbot):
    """A1.3: what it was given is the Player's own methods; kept after close, they would hold the
    Player in a cycle past its window's close."""
    p, m = made
    p.toggle("review:/m/a.flac", 3, "/m/a.flac")
    began(qtbot, m, 1)
    p.close()
    assert states(p) == {} and p._find(3, "/m/a.flac") == "MusiKata is closing"
    p.toggle("review:/m/b.flac", 4, "/m/b.flac")
    assert m.quieted == 1 and states(p) == {}


# ---------- with the Player: the queue and a preview hand over ----------


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    fill(i, SONGS)
    yield i
    i.close()


@pytest.fixture
def player(tmp_path, index, qapp):
    """A player over the index, both engines fakes: (player, its engine, the previews' engines
    as made, the songs' ids by file name)."""
    engine, made_ = FakeEngine(), []

    def make():
        made_.append(FakeEngine())
        return made_[-1]

    p = bridges.Player(
        str(tmp_path), engine, read=index.read, rng=random.Random(5), preview=make,
        equalizer=settings.Equalizer(on=True, preset="Rock"),
        refuse=lambda path: "The music folder isn't there" if path.endswith("03.flac") else "",
    )  # fmt: skip
    ids = {
        os.path.basename(path): i for path, i in index.read().execute("SELECT path, id FROM song")
    }
    yield p, engine, made_, ids
    p.close()


def test_a_preview_pauses_the_queues_song_where_it_is_and_play_resumes_it(player, qtbot):
    p, engine, made_, ids = player
    p.play_songs([ids["01.flac"], ids["02.flac"]], "Glass Harbor")
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    queue = [e.song for e in p.queue._order]
    previewing = p.previews
    previewing.toggle("attention:0:LD/GH/02.flac", ids["02.flac"], "")
    qtbot.waitUntil(
        lambda: p.property("paused") and bool(made_ and made_[0].played()), timeout=WAIT
    )
    assert engine.played() == ["01.flac"] and ("stop",) not in engine.asked  # paused, not stopped
    assert [e.song for e in p.queue._order] == queue  # the queue as it was
    assert made_[0].played() == ["02.flac"]
    assert p.property("path") == "LD/GH/01.flac"  # the bar still shows the queue's song
    p.toggle()  # Play (Space): the queue's song resumes, the preview pauses
    qtbot.waitUntil(lambda: p.property("playing") and ("pause",) in made_[0].asked, timeout=WAIT)
    assert previewing.property("states")["attention:0:LD/GH/02.flac"]["playing"] is False
    previewing.toggle("attention:0:LD/GH/02.flac", ids["02.flac"], "")  # on again
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    p.resume()  # a media key's play
    qtbot.waitUntil(lambda: made_[0].asked.count(("pause",)) == 2, timeout=WAIT)
    previewing.toggle("attention:0:LD/GH/02.flac", ids["02.flac"], "")
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    p.play_songs([ids["02.flac"]], "x")  # a song played: the preview pauses too
    qtbot.waitUntil(lambda: made_[0].asked.count(("pause",)) == 3, timeout=WAIT)
    assert len(made_) == 1


def test_a_preview_with_nothing_playing_pauses_nothing(player, qtbot):
    p, engine, made_, ids = player
    p.previews.toggle("review:LD/GH/01.flac", ids["01.flac"], "LD/GH/01.flac")
    qtbot.waitUntil(lambda: bool(made_ and made_[0].played()), timeout=WAIT)
    assert engine.asked == []


def test_a_preview_plays_at_the_songs_own_replaygain_and_its_equalizer_and_isnt_counted(
    player, qtbot
):
    p, engine, made_, ids = player
    plays = []
    p._listening.begin = lambda *a: plays.append(a)  # what the queue's play counting is told
    p.previews.toggle("table:1:x", -1, os.path.join(p._root, "LD", "GH", "02.flac"))  # whole
    qtbot.waitUntil(lambda: bool(made_ and made_[0].played()), timeout=WAIT)
    p.previews.toggle("problems:0:x", -1, "LD/GH/01.flac")  # under the root
    qtbot.waitUntil(lambda: len(made_[0].played()) == 2, timeout=WAIT)
    assert made_[0].levels == [("02.flac", TRACK["02.flac"]), ("01.flac", TRACK["01.flac"])]
    rock = p.equalizer.tone(["Rock"], 0)
    assert rock is not None and [t for _, t in made_[0].tones] == [rock, rock]
    assert plays == [] and engine.asked == []  # never a play of the queue's (R7.9)


def test_a_song_that_cant_play_now_or_is_gone_isnt_previewed(player, qtbot):
    p, engine, made_, ids = player
    assert p._preview_of(ids["03.flac"], "") == "The music folder isn't there"  # R2.10
    assert p._preview_of(9999, "") == "That song is no longer in the library"
    assert p._preview_of(-1, "") == "That song is no longer in the library"
    found = p._preview_of(-1, "elsewhere/x.flac")  # not in the index: as a song without tags
    assert isinstance(found, Found) and found.path == os.path.join(p._root, "elsewhere", "x.flac")
    p.previews.toggle("review:x", ids["03.flac"], "")
    qtbot.wait(50)
    assert made_ == []


def test_the_players_volume_and_device_reach_the_previews(player, qtbot):
    p, engine, made_, ids = player
    p.setVolume(0.5)
    p.set_playback(device="usb-dac")
    p.previews.toggle("review:x", ids["01.flac"], "")
    qtbot.waitUntil(lambda: bool(made_ and made_[0].played()), timeout=WAIT)
    qtbot.waitUntil(lambda: ("volume", round(gain_of(0.5), 3)) in made_[0].asked, timeout=WAIT)
    assert made_[0].device == "usb-dac"
    assert p.property("previewPlayers") is p.previews


# ---------- the shared preview table's rows ----------


def test_a_preview_tables_row_carries_its_songs_whole_path_for_its_button(tmp_path):
    whole = str(tmp_path / "LD" / "GH" / "01.flac")
    planned = Planned(("title",), (Song(whole, Tags(title="a")),), (Tags(title="b"),))
    row = preview.row_of(planned, 0, True, str(tmp_path))
    assert row["path"] == whole and row["file"] == "01.flac" and "path" in preview.ROLES


# ---------- the button (PreviewButton.qml) ----------


class Shown(QObject):
    """The previews as a button binds them: `states` set by the test, `toggle` remembered."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self._states, self.toggled = {}, []

    def _get(self):
        return self._states

    def set(self, states):
        self._states = states
        self.changed.emit()

    states = Property(dict, _get, notify=changed)

    @Slot(str, int, str)
    def toggle(self, key, song, path):
        self.toggled.append((key, song, path))


@pytest.fixture
def button(qapp):
    engine = QQmlEngine()
    component = QQmlComponent(
        engine, QUrl.fromLocalFile(os.path.join(tree.QML, "PreviewButton.qml"))
    )
    item = component.create()
    assert item is not None, [e.toString() for e in component.errors()]
    shown = Shown()
    item.setProperty("previews", shown)
    item.setProperty("key", "review:/m/a.flac")
    item.setProperty("song", 7)
    item.setProperty("path", "/m/a.flac")
    yield item, shown
    item.deleteLater()
    engine.deleteLater()


def icon_of(item):
    (icon,) = [c for c in item.childItems() if c.property("name") in ("play", "pause")]
    return icon.property("name")


def ring_of(item):
    (ring,) = [c for c in item.childItems() if c.objectName() == "previewRing"]
    return ring


def test_a_button_at_rest_shows_play_and_no_ring(button):
    item, shown = button
    assert icon_of(item) == "play" and not ring_of(item).isVisible()
    assert not item.property("held") and item.property("progress") == 0


def test_a_button_playing_shows_pause_and_its_ring_and_paused_play_with_its_ring(button):
    item, shown = button
    shown.set({"review:/m/a.flac": {"playing": True, "progress": 0.0, "tip": PAUSE}})
    assert icon_of(item) == "pause" and not ring_of(item).isVisible()  # at the start: none
    assert item.property("held")
    shown.set({"review:/m/a.flac": {"playing": True, "progress": 0.4, "tip": PAUSE}})
    assert ring_of(item).isVisible() and item.property("progress") == pytest.approx(0.4)
    shown.set({"review:/m/a.flac": {"playing": False, "progress": 0.4, "tip": RESUME}})
    assert icon_of(item) == "play" and ring_of(item).isVisible()
    shown.set({"other:x": {"playing": True, "progress": 0.9, "tip": PAUSE}})  # another's
    assert icon_of(item) == "play" and not ring_of(item).isVisible()


def test_a_buttons_click_asks_for_its_key_song_and_path_and_one_that_cant_play_doesnt(button):
    item, shown = button
    item.toggle()
    assert shown.toggled == [("review:/m/a.flac", 7, "/m/a.flac")]
    item.setProperty("playable", False)
    item.toggle()
    assert len(shown.toggled) == 1 and item.property("opacity") == pytest.approx(0.45)


def test_the_buttons_tooltip_is_its_previews_else_preview_this_song_else_why_it_cant():
    qml = tree.qml("PreviewButton.qml")
    assert (
        "ToolTip.text: !button.playable ? button.note : button.held ? button.told.tip : "
        'qsTr("Preview this song")' in qml
    )
    assert "sweepAngle: 360 * button.progress" in qml and "startAngle: -90" in qml  # from the top
    assert "strokeWidth: 2" in qml and "strokeColor: Theme.accentHi" in qml


def test_every_place_gives_its_button_a_key_of_its_own_place_and_lets_go_when_it_closes():
    for file, place in (
        ("AttentionView.qml", "attention"),
        ("ProblemsPanel.qml", "problems"),
        ("SyncPanel.qml", "sync"),
        ("ReviewRow.qml", "review"),
        ("PreviewTable.qml", "table"),
    ):
        assert f'key: "{place}:" +' in tree.qml(file), file
    for file, place in (
        ("AttentionView.qml", "attention"),
        ("ProblemsPanel.qml", "problems"),
        ("SyncPanel.qml", "sync"),
        ("ReviewDialog.qml", "review"),
        ("PreviewTable.qml", "table"),
    ):
        assert f'.release("{place}")' in tree.qml(file), file
    for file in ("ToolDialog.qml", "InferDialog.qml", "IdentifyDialog.qml",
                 "LookUpTagsDialog.qml", "FixEncodingDialog.qml"):  # fmt: skip
        assert "previews: dialog.previews" in tree.qml(file), file
    main = tree.qml("Main.qml")
    assert main.count("previews: win.player.previewPlayers") == 8
