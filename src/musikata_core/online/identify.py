"""Identify by sound (R16.6, A7.3): what a file whose tags and path say nothing is, found by its
sound, as plain functions over plain data and the client.

One file after another (`identified`), never in parallel (A7.2):

1. its fingerprint and length, made by Chromaprint's fpcalc on this computer (fingerprint.made);
2. AcoustID's lookup of them (acoustid.lookup, at AcoustID's pace of three a second, A7.2), and the
   recording chosen (`chosen`): the first recording with a release of the surest result, a result
   under MIN_SCORE never taken, so a file AcoustID can't name surely is "Not recognised" and left
   alone: it doesn't guess;
3. the release the tags come from (`ranked`): of the releases AcoustID names for the recording, an
   album's before an EP's or a single's, one with no secondary type (a compilation's, a live
   album's) first, then the earliest; fetched from MusicBrainz by its id (musicbrainz.release), up
   to TRIED of them until one holds the recording.

What the release makes of the file is Look up tags' mapping (online.tagging: `mapped`, `applied`,
`ids_of`, as Picard maps them, R16.9), under the same options (R16.5.1), and the preview is its
(`plan`): a row per file, the files identified first, each with how sure AcoustID is (`sureness`:
a word, with the detail in `detail`), those under LIKELY unchecked; the files not recognised, not
fingerprinted, or not reached listed after them with why, and left alone.

All it sends is R16.1's: each file's fingerprint and length to AcoustID, then the id of the release
chosen to MusicBrainz (`SENDS`, `SENT`, R16.3). A lookup that fails (no network, a service that
doesn't answer) stops the run with R16.7's words, what was found before it kept; one with no key
for AcoustID (acoustid.APPLICATION_KEY emptied, A7.3) sends nothing (`unavailable`)."""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from musikata_core.online import acoustid, covers, fingerprint, http, musicbrainz, tagging
from musikata_core.settings import Online
from musikata_core.tags import Tags
from musikata_core.tags.tools import Planned, value_of
from musikata_core.tags.tools import Song as ToolSong

SERVICES = (acoustid.SERVICE, musicbrainz.SERVICE)  # what identifying by sound asks (R16.1)
SENDS = ("Identifying by sound sends each file's audio fingerprint and length to api.acoustid.org,"
         " then the id of the release it is on to musicbrainz.org; nothing else")  # fmt: skip
SENT = ("Sent: each file's fingerprint and length to api.acoustid.org; release ids to"
        " musicbrainz.org")  # fmt: skip
NO_KEY = "Identify by sound needs MusiKata's AcoustID key"  # a build whose constant is emptied
NOT_RECOGNISED = "Not recognised"  # R16.6: left alone, never guessed
NOT_LOOKED_UP = "Not looked up"  # cancelled, or a failure stopped the run, before it was reached
NO_RELEASE = "Recognised, but no release of it could be had"
NO_FPCALC = "no fpcalc"  # Failure.kind: fpcalc isn't there (fingerprint.MISSING)
MIN_SCORE = 0.5  # AcoustID's score under which a result isn't taken: not recognised
LIKELY = 0.7  # under this, a match is Doubtful, and unchecked
SURE = 0.9  # from this, Sure
TRIED = 3  # releases fetched at most, until one holds the recording
SHOWN = ("title", "artist", "album")  # always shown; the rest of tagging.FIELDS when one changes
TYPES = {"album": 0, "ep": 1, "single": 2}  # a release group's type, the most wanted first


def unavailable(key: str | None = None) -> str:
    """Why Identify by sound can't be used ("" when it can): no AcoustID key (`key`, else
    acoustid.APPLICATION_KEY as it is now, A7.3)."""
    return "" if acoustid.key_of(key) else NO_KEY


def question(online: Online) -> covers.Question | None:
    """R16.2's question before identifying while lookups, AcoustID or MusicBrainz are off; None
    when it may ask."""
    return covers.question(online, SERVICES, SENDS)


@dataclass(frozen=True)
class Heard:
    """What was found of one file: AcoustID's score and the recording chosen, the release fetched
    and the place of the recording's track on it; or why there is none (`why`: the preview's
    note)."""

    score: float = 0.0
    recording: acoustid.Recording | None = None
    release: musicbrainz.Release | None = None
    track: int | None = None
    why: str = ""

    @property
    def found(self) -> bool:
        return self.release is not None and self.track is not None


def chosen(matches: Sequence[acoustid.Match]) -> tuple[float, acoustid.Recording] | None:
    """The recording a file is (R16.6), with its score: the first with a release of the surest
    result at MIN_SCORE or above; None when there is none."""
    for m in sorted(matches, key=lambda m: -m.score):
        if m.score < MIN_SCORE:
            return None
        for r in m.recordings:
            if r.releases:
                return m.score, r
    return None


def ranked(recording: acoustid.Recording) -> list[acoustid.Release]:
    """The recording's releases, the one to take its tags from first: an album's, then an EP's,
    a single's and the rest; one with no secondary type (a compilation, a live album) first; then
    the earliest, a date naming only its year or month after the fuller dates within it (the
    sparsest entries of MusicBrainz are dated so), a release with no date last."""
    return sorted(recording.releases, key=lambda r: (
        TYPES.get(r.group_type.lower(), len(TYPES)), bool(r.secondary), dated(r.date), r.id,
    ))  # fmt: skip


def dated(date: str) -> str:
    """`date` ("2012", "2012-05" or "2012-05-28") as it sorts in `ranked`: its missing month or
    day after every one there is ("2012" as "2012-99-99"), no date after every date."""
    if not date:
        return "9999"
    parts = date.split("-")
    return "-".join(parts + ["99"] * (3 - len(parts)))


def track_of(release: musicbrainz.Release, recording_id: str) -> int | None:
    """The place on `release` of the track that is `recording_id`; None when it holds none."""
    return next((j for j, t in enumerate(release.tracks) if t.recording_id == recording_id), None)


def heard(
    client: http.Client,
    path: str,
    fpcalc: str | None,
    cancel: http.Cancel,
    run: fingerprint.Runner = fingerprint.run_process,
    key: str | None = None,
    told: Callable[[str], object] = lambda _: None,
) -> http.Result[Heard]:
    """What the file at `path` is (R16.6): fingerprinted by `fpcalc` (`run`), looked up on AcoustID
    with `key`, its release fetched from MusicBrainz; a Heard with why when it isn't recognised,
    can't be fingerprinted or no release of it can be had; or the lookup's failure (R16.7).
    `told` hears each step's words: "fingerprinting", then "asking"."""
    told("fingerprinting")
    made = fingerprint.made(path, fpcalc, run, cancel)
    if made.cancelled:
        return http.failed(http.CANCELLED, acoustid.HOST)
    if made.value is None:
        if fpcalc is None:
            return http.failed(NO_FPCALC, acoustid.HOST, made.why)
        return http.Result(Heard(why=f"Couldn't be fingerprinted: {made.why}"))
    told("asking")
    got = acoustid.lookup(client, made.value.fingerprint, made.value.length, cancel, key)
    if got.failure is not None:
        if got.failure.kind == http.NOT_FOUND:
            return http.Result(Heard(why=NOT_RECOGNISED))
        return http.Result(failure=got.failure)
    pick = chosen(got.value or [])
    if pick is None:
        return http.Result(Heard(why=NOT_RECOGNISED))
    score, recording = pick
    for candidate in ranked(recording)[:TRIED]:
        fetched = musicbrainz.release(client, candidate.id, cancel)
        if fetched.failure is not None:
            if fetched.failure.kind == http.NOT_FOUND:
                continue
            return http.Result(failure=fetched.failure)
        assert fetched.value is not None
        j = track_of(fetched.value, recording.id)
        if j is not None:
            return http.Result(Heard(score, recording, fetched.value, j))
    return http.Result(Heard(score, recording, why=NO_RELEASE))


def identified(
    client: http.Client,
    paths: Sequence[str],
    fpcalc: str | None,
    cancel: http.Cancel,
    each: Callable[[int, Heard], object],
    run: fingerprint.Runner = fingerprint.run_process,
    key: str | None = None,
    told: Callable[[int, str], object] = lambda _i, _what: None,
) -> http.Failure | None:
    """Each file of `paths` identified in turn (`heard`), one after another, its Heard handed to
    `each` with its place, `told` hearing each step; the failure that stopped the run (R16.7:
    cancelled, no fpcalc, a service that failed), or None when every file was looked at. Without
    an AcoustID key, or without fpcalc, nothing is sent."""
    if unavailable(key):
        return http.Failure(http.NO_KEY, acoustid.HOST, NO_KEY)
    if fpcalc is None:
        return http.Failure(NO_FPCALC, acoustid.HOST, fingerprint.MISSING)
    for i, path in enumerate(paths):
        if cancel.is_set():
            return http.Failure(http.CANCELLED, acoustid.HOST)
        got = heard(client, path, fpcalc, cancel, run, key, functools.partial(told, i))
        if got.failure is not None:
            return got.failure
        assert got.value is not None
        each(i, got.value)
    return None


def sureness(score: float) -> str:
    """How sure a match is, in a word (R16.6's pill): Sure, Likely or Doubtful."""
    return "Sure" if score >= SURE else "Likely" if score >= LIKELY else "Doubtful"


def detail(h: Heard) -> str:
    """A match's detail, its pill's tooltip: AcoustID is 98 % sure: Signal Fires by Lumen Drift,
    on Tide Tables (2022 · GB)."""
    sure = f"AcoustID is {round(h.score * 100)} % sure"
    if not h.found or h.release is None or h.track is None:
        return sure
    t, r = h.release.tracks[h.track], h.release
    what = (t.title or "an untitled song") + (f" by {t.artist}" if t.artist else "")
    where = " · ".join(p for p in (str(r.year) if r.year else "", r.country) if p)
    on = f", on {r.title}" + (f" ({where})" if where else "") if r.title else ""
    return f"{sure}: {what}{on}"


@dataclass(frozen=True)
class Identified:
    """The preview of what was found (R16.5.1's, R16.6): its Planned (the files identified first,
    in the order given, then the rest, noted); for each row, its match's word and detail ("" for
    none), and whether it is checked at first (a match under LIKELY isn't)."""

    planned: Planned
    words: tuple[str, ...]
    details: tuple[str, ...]
    checked: tuple[bool, ...]


def plan(
    songs: Sequence[tagging.Song], found: Mapping[int, Heard], options: tagging.Options
) -> Identified:
    """R16.6's preview over `songs` of what was `found` (by their places; a song not in it wasn't
    looked up): each file identified with its tags as its release gives them (tagging.mapped and
    applied, under `options`) and, with Save MusicBrainz ids, its release's ids (tagging.ids_of), a
    line under its file (Planned.lines), as Look up tags shows them; then the rest, unchanged, each
    noted with why (Not recognised, …). The columns are SHOWN's, and each other field the matches
    change."""
    order = [i for i in range(len(songs)) if i in found and found[i].found]
    order += [i for i in range(len(songs)) if i not in order]
    rows: list[ToolSong] = []
    new: list[Tags] = []
    notes: list[str] = []
    words: list[str] = []
    details: list[str] = []
    checked: list[bool] = []
    for i in order:
        song, h = songs[i], found.get(i)
        rows.append(ToolSong(song.path, song.tags))
        if h is None or not h.found or h.release is None or h.track is None:
            new.append(song.tags)
            notes.append(h.why if h is not None else NOT_LOOKED_UP)
            words.append("")
            details.append("")
            checked.append(False)
            continue
        now = tagging.applied(song.tags, tagging.mapped(h.release, h.track), options)
        ids = tagging.ids_of(h.release, h.track)
        new.append(replace(now, mbids=ids) if options.save_ids else now)
        notes.append("")
        words.append(sureness(h.score))
        details.append(detail(h))
        checked.append(h.score >= LIKELY)
    changed = {
        name
        for old, now in zip(rows, new, strict=True)
        for name in tagging.FIELDS
        if value_of(name, old.tags) != value_of(name, now)
    }
    columns = tuple(n for n in tagging.FIELDS if n in SHOWN or n in changed)
    lines = ("mbids",) if options.save_ids else ()
    planned = Planned(columns, tuple(rows), tuple(new), notes=tuple(notes), lines=lines)
    return Identified(planned, tuple(words), tuple(details), tuple(checked))


def name_of(path: str) -> str:
    """A file's name, as the progress says it."""
    return os.path.basename(path.replace("\\", "/"))
