"""Matching a release against an album (src/musikata_core/online/match.py; A7.4, R16.4, R16.4.1):
each song matched to a track by its title, case, accents and punctuation set aside, and a length
within 3 seconds; the score's quality in a word (Exact, Close, Doubtful) and its detail ("10 of 10
songs · lengths within 2 s"), and the releases ranked best first. Against the recorded release of
Nevermind (tests/data/online/musicbrainz/release.json, MusicBrainz's own; see
test_online_musicbrainz.py), and albums made from it as a library holds them (testing.md,
"Shapes": titles in another case, with accents or punctuation, lengths a little off or unknown,
songs missing, extra, renamed or in another order, two songs of one title).

Why: a cover found online is saved into every song of the album; a doubtful match checked by
default would put another album's cover on it, and a clear one left unchecked would make the
many-albums lookup pointless."""

from dataclasses import replace

import pytest
from fakes import recorded
from hypothesis import given
from hypothesis import strategies as st

from musikata_core.online import match, musicbrainz

RELEASE = musicbrainz.parse_release(recorded("musicbrainz/release").body)
SONGS = tuple(match.Song(t.title, t.length) for t in RELEASE.tracks)  # 12, as the release has


def test_the_album_the_release_is_is_an_exact_match_with_its_lengths_said():
    score = match.score(SONGS, RELEASE.tracks)
    assert (score.songs, score.tracks, score.matched, score.ordered) == (12, 12, 12, True)
    assert score.quality == match.EXACT and score.clear
    assert score.text == "12 of 12 songs · lengths within 1 s"


def test_titles_match_with_case_accents_and_punctuation_set_aside():
    assert match.plain("Smells Like Teen Spirit") == match.plain("smells like teen-spirit!")
    assert match.plain("Café  Noir (Live)") == "cafe noir live"
    assert match.plain("Ｃａｆé") == "cafe"  # full width, as NFKD reads it
    assert match.plain("Тихая гавань") == "тихая гавань"  # letters of any script kept
    assert match.plain("…!?") == ""
    songs = [match.Song(s.title.upper().replace(" ", "  ") + "!", s.length) for s in SONGS]
    songs[1] = match.Song("Ín Blôom", SONGS[1].length)
    assert match.score(songs, RELEASE.tracks).quality == match.EXACT


def test_a_length_within_3_seconds_matches_and_one_further_off_doesnt():
    near = [replace(s, length=s.length + 2.9) for s in SONGS]
    score = match.score(near, RELEASE.tracks)
    assert score.quality == match.EXACT and score.text.endswith("lengths within 3 s")
    far = list(SONGS)
    far[0] = replace(far[0], length=far[0].length + 3.5)
    score = match.score(far, RELEASE.tracks)
    assert score.matched == 11 and score.quality == match.DOUBTFUL and not score.clear
    assert score.text == "11 of 12 songs · lengths within 1 s"


def test_a_length_unknown_on_either_side_is_not_held_against_a_song():
    unknown = [replace(s, length=None) for s in SONGS]
    score = match.score(unknown, RELEASE.tracks)
    assert score.quality == match.EXACT and score.within is None
    assert score.text == "12 of 12 songs"
    tracks = [replace(t, length=None) for t in RELEASE.tracks]
    assert match.score(SONGS, tracks).quality == match.EXACT


def test_a_release_with_more_tracks_or_in_another_order_is_close():
    some = SONGS[:10]  # the album without its last two
    score = match.score(some, RELEASE.tracks)
    assert score.quality == match.CLOSE and score.clear
    assert score.text == "10 of 10 songs · 12 tracks · lengths within 1 s"
    turned = (SONGS[1], SONGS[0], *SONGS[2:])
    score = match.score(turned, RELEASE.tracks)
    assert score.quality == match.CLOSE and not score.ordered
    assert "in another order" in score.text


def test_a_song_the_release_hasnt_makes_it_doubtful():
    extra = (*SONGS, match.Song("Bonus Demo", 200.0))
    score = match.score(extra, RELEASE.tracks)
    assert score.quality == match.DOUBTFUL and score.text.startswith("12 of 13 songs")
    assert match.score((), RELEASE.tracks).quality == match.DOUBTFUL  # no songs: nothing found
    assert match.score([match.Song("", 1.0)], RELEASE.tracks).matched == 0  # a title of nothing
    assert match.score([match.Song("One", 1.0)], []).text == "0 of 1 song · 0 tracks"


def test_two_songs_of_one_title_take_a_track_each_the_nearest_first():
    tracks = [replace(RELEASE.tracks[0], title="Intro", length=60.0, position=1),
              replace(RELEASE.tracks[1], title="Song", length=100.0, position=2),
              replace(RELEASE.tracks[2], title="Intro", length=61.0, position=3)]  # fmt: skip
    songs = [match.Song("Intro", 60.5), match.Song("Song", 100.0), match.Song("Intro", 60.5)]
    score = match.score(songs, tracks)
    assert score.matched == 3 and score.ordered and score.quality == match.EXACT
    assert match.score(songs + [match.Song("Intro", 60.0)], tracks).matched == 3


def test_releases_are_ranked_best_first_and_equals_keep_the_searchs_order():
    exact = RELEASE
    deluxe = replace(RELEASE, id="deluxe", tracks=(*RELEASE.tracks, RELEASE.tracks[0]))
    other = replace(RELEASE, id="other", tracks=RELEASE.tracks[:6])
    exact_too = replace(RELEASE, id="again")
    ranked = match.ranked(SONGS, [other, deluxe, exact, exact_too])
    assert [r.id for r, _ in ranked] == [exact.id, "again", "deluxe", "other"]
    assert [s.quality for _, s in ranked] == [match.EXACT, match.EXACT, match.CLOSE, match.DOUBTFUL]


@pytest.mark.parametrize(
    ("songs", "tracks", "matched"),
    [
        ([("A", 100.0), ("B", 200.0)], [("a", 101.0), ("b", 199.0)], 2),
        ([("A", 100.0), ("B", 200.0)], [("b", 199.0), ("a", 101.0)], 2),
        ([("A", 100.0)], [("A", 104.0)], 0),
    ],
)
def test_small_albums_match_as_expected(songs, tracks, matched):
    made = [musicbrainz.Track(1, i, t, length, "", "", "") for i, (t, length) in enumerate(tracks)]
    got = match.score([match.Song(t, length) for t, length in songs], made)
    assert got.matched == matched


@pytest.mark.slow
@given(st.lists(st.tuples(st.text(max_size=12), st.one_of(st.none(), st.floats(0, 3600))),
                max_size=8))  # fmt: skip
def test_any_album_scores_against_itself_as_exact_or_has_titles_of_nothing(given_songs):
    songs = [match.Song(t, length) for t, length in given_songs]
    tracks = [musicbrainz.Track(1, i, s.title, s.length, "", "", "") for i, s in enumerate(songs)]
    score = match.score(songs, tracks)
    named = [s for s in songs if match.plain(s.title)]
    assert score.matched == len(named) <= score.songs == score.tracks
    assert score.quality == (match.EXACT if named and len(named) == len(songs) else match.DOUBTFUL)
