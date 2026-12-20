"""Another copy's dismissals taken here (src/musikata_core/sync/dismissals.py; R20.24, A8.11): what
a key names, and which of the entries found here it dismisses or brings back; and the copies of a
library passing them on, each taken once (`replica`).

Why: a key matched too widely hides a problem nobody looked at; one taken twice hides again what a
change of the songs had brought back."""

import pytest
import replicas
from test_sync_replica import A as SONG_A
from test_sync_replica import two

from musikata_core import attention
from musikata_core.attention import Entry
from musikata_core.rootfiles import Dismissal
from musikata_core.sync import dismissals, journal, merge
from musikata_core.sync import log as logs
from musikata_core.sync.dismissals import Named, read_key, take

H, H2, NOW = "a" * 64, "b" * 64, "2026-12-19T20:00:00Z"
ENC, NAME, ALBUM, BAD = (
    attention.ENCODING, attention.NAMES_ARTIST, attention.ALBUM_DIFFERS, attention.UNREADABLE
)  # fmt: skip


def entry(kind, about, hash_=None, modified=7.0):
    return Entry(kind, about, hash=hash_, modified=modified)


@pytest.mark.parametrize(
    "key, named",
    [
        (journal.dismissal_key(ENC, hash=H, fields={"title": "x"}), Named(ENC, hash=H)),
        (journal.dismissal_key(BAD, size=12, sha256=H), Named(BAD, size=12)),
        (journal.dismissal_key(ALBUM, about="LD/A: B"), Named(ALBUM, about="LD/A: B")),
        (journal.dismissal_key(NAME, about="Lumen Drift"), Named(NAME, about="Lumen Drift")),
        (journal.dismissal_key(BAD, about="gone.flac"), Named(BAD, about="gone.flac")),
        ("a-later-kind:x", None), (f"{ENC}:", None), ("", None), ("nothing", None),
    ],
)  # fmt: skip
def test_a_key_says_its_kind_and_its_song_file_folder_or_name(key, named):
    assert read_key(key) == named


def made(pending, entries=(), gone=(), keys=None):
    keys = keys or {}
    return take(pending, entries, gone, lambda e: keys.get(e.about, "none"), NOW)


def test_a_songs_dismissal_is_kept_for_the_entry_of_its_sound_and_tags_with_its_own_time():
    key = f"{ENC}:{H}:t:c"
    mine, retagged = entry(ENC, "here.flac", H, 9.0), entry(ENC, "copy.flac", H)
    out = made({key: True}, [mine, retagged, entry(BAD, "here.flac", H)], keys={"here.flac": key})
    assert out.kept == (Dismissal(ENC, "here.flac", H, 9.0, NOW),) and out.taken == {key: True}


def test_a_dismissal_whose_song_isnt_here_yet_waits_and_one_dismissed_already_is_taken():
    key = f"{ENC}:{H}:t:c"
    assert made({key: True}) == dismissals.Made()
    assert made({key: True}, [entry(ENC, "x", H2)], keys={"x": key}) == dismissals.Made()
    done = made({key: True}, gone=[entry(ENC, "x", H)], keys={"x": key})
    assert done.kept == () and done.taken == {key: True}


def test_a_restoral_brings_back_what_is_dismissed_here_and_else_is_taken_with_nothing_to_do():
    key = f"{ALBUM}:LD/TT"
    out = made({key: False}, gone=[entry(ALBUM, "LD/TT", modified=3.0)])
    (d,) = out.kept
    assert (d.about, d.modified, d.changed) == ("LD/TT", attention.RESTORED, NOW)
    assert made({key: False}, [entry(ALBUM, "LD/TT")]) == dismissals.Made((), {key: False})


def test_a_name_is_matched_whatever_its_spelling_and_a_file_by_its_bytes():
    name = f"{NAME}:Lumen drift"
    out = made({name: True}, [entry(NAME, "Lumen Drift"), entry(NAME, "Mara Okafor")])
    assert [d.about for d in out.kept] == ["Lumen Drift"]
    file = f"{BAD}:12:{H}"
    out = made({file: True, "later:x": True}, [entry(BAD, "a.flac"), entry(BAD, "b.flac")],
               keys={"b.flac": file})  # fmt: skip
    assert [d.about for d in out.kept] == ["b.flac"] and out.taken == {file: True}


# ---------- between copies ----------


def waiting(w, i):
    return dict(w.copy(i).replica.shown().dismissals)


def test_a_dismissal_reaches_the_other_copy_and_is_taken_once_even_after_a_restart():
    w = two(101)
    key = f"{ALBUM}:LD/TT"
    w.value(0, logs.DISMISS, {"key": key})
    w.settle()
    assert waiting(w, 1) == {key: True} and waiting(w, 0) == {}  # its own is in its own store
    w.copy(1).replica.dismissals_taken({key: True})
    assert waiting(w, 1) == {}
    w.edit(0, SONG_A, year=1977)  # another batch
    w.scan(0)
    w.settle()
    assert waiting(w, 1) == {}
    w.restart(1)
    w.connect_all()
    w.scan(1)
    w.settle()
    assert waiting(w, 1) == {}
    w.value(0, logs.RESTORE, {"key": key})
    w.settle()
    assert waiting(w, 1) == {key: False}


def test_one_taken_while_a_batch_runs_stays_taken():
    """Why: the batch's record, worked out before, was written over the mark."""
    w = two(102)
    key = f"{ALBUM}:LD/TT"
    w.value(0, logs.DISMISS, {"key": key})
    w.settle()
    r = w.copy(1).replica
    r.busy = True
    r.dismissals_taken({key: True})
    assert r.taken_since == {(merge.DISMISSED, key): True}
    r.record = replicas.replica.with_values(r.record, {})  # as a batch begun before has it
    r.busy = False
    w.edit(0, SONG_A, year=1978)
    w.scan(0)
    w.settle()
    assert waiting(w, 1) == {} and r.taken_since == {}
