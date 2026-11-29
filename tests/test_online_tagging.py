"""Look up tags' steps (src/musikata_core/online/tagging.py; R16.5, R16.5.1, R16.9, A7.4): a
MusicBrainz release's fields mapped onto an album's songs as Picard maps them, each song paired with
its track, and the preview's plan under each option, on 10.1's recorded releases
(tests/data/online/musicbrainz/: Nevermind, Mobile Fidelity's CD of 1996, and Hound Dog's sparse
Japanese two-disc LUCKY and HAPPY Live Best Hit, recorded from musicbrainz.org with MusiKata's
User-Agent on 2026-11-29; test_online_musicbrainz.py says each request) and the shapes made from
them (`varied`).

Why: what is written into the user's files comes from here, so each field mapped, each left, and
what each option keeps must be what R16.5.1 and A7.4 say; a song the release doesn't hold must
be left alone, never written over with another track's tags."""

from fakes import recorded, varied

from musikata_core.online import covers, http, musicbrainz, tagging
from musikata_core.settings import Online
from musikata_core.tags import MusicBrainzIds, Tags

NIRVANA = "5b11f4ce-a62d-471e-81fc-a69a8278c7da"
NEVERMIND = "9dce399d-3ec7-34a4-97d0-b4bac54e5f08"
GROUP = "1b022e01-4da6-387b-8658-8678046e4cef"
SPARSE = "c90d42c7-a19b-4908-9f8f-ac27e1d62929"
HOUND_DOG = "bd21b7a2-c6b5-45d6-bdb7-18e5de8bfa75"


def release(name="release", change=None):
    answer = varied(f"musicbrainz/{name}", change) if change else recorded(f"musicbrainz/{name}")
    return musicbrainz.parse_release(answer.body)


def songs_of(r, **odd):
    """The release's own songs as an album's, tagged as the release says, its ids included: `odd`
    changes song i's tags (`odd[f"t{i}"]`, a dict) or leaves it out (None)."""
    out = []
    for i, t in enumerate(r.tracks):
        tags = Tags(title=t.title, artist=t.artist, album=r.title, albumartist=r.artist,
                    track=t.position, tracktotal=r.on_disc(t.disc), disc=t.disc,
                    disctotal=r.media, year=r.year, mbids=tagging.ids_of(r, i))  # fmt: skip
        change = odd.get(f"t{i}", {})
        if change is None:
            continue
        out.append(tagging.Song(f"/music/{i:02d}.flac", Tags(**{**tags.__dict__, **change}),
                                t.length))  # fmt: skip
    return out


def test_nevermind_maps_each_field_as_picard_maps_it():
    r = release()
    assert tagging.mapped(r, 0) == {
        "track": 1, "title": "Smells Like Teen Spirit", "artist": "Nirvana", "album": "Nevermind",
        "albumartist": "Nirvana", "tracktotal": 12, "disc": 1, "disctotal": 1,
        "year": (1996, "1996-03-12"),  # the release's own date, not its group's 1991
        "genres": ("Grunge",),  # its group's most given, Picard's 90 %, in Title Case
    }  # fmt: skip
    last = tagging.mapped(r, 11)
    assert (last["track"], last["title"]) == (12, "Something in the Way / Endless, Nameless")
    assert tagging.ids_of(r, 0) == MusicBrainzIds(
        NEVERMIND, GROUP, (NIRVANA,), (NIRVANA,), "5fb524f1-8cc8-4c04-a921-e34c0a911ea7",
        "e18075e4-fb74-3896-8967-d4b1e683702f",
    )  # fmt: skip


def test_the_sparse_two_disc_release_maps_what_it_has_and_leaves_the_rest():
    r = release("release-sparse")
    first = tagging.mapped(r, 1)
    assert first == {
        "track": 2, "title": "俺はラッキースター", "artist": "Hound Dog",
        "album": "LUCKY and HAPPY Live Best Hit", "albumartist": "Hound Dog", "tracktotal": 15,
        "disc": 1, "disctotal": 2, "year": (2000, None),  # a year alone; no genres at all
    }  # fmt: skip
    second = tagging.mapped(r, 15)
    assert (second["track"], second["tracktotal"], second["disc"], second["disctotal"]) == (
        1, 16, 2, 2)  # fmt: skip
    ids = tagging.ids_of(r, 15)
    assert (ids.album, ids.albumartist, ids.artist) == (SPARSE, (HOUND_DOG,), (HOUND_DOG,))
    assert ids.recording == "ce2b5567-d154-404a-8871-8000d96d1d42"
    assert ids.releasetrack == "21e8692b-3887-32bb-a8d5-59a5032bc519"


def test_a_release_with_no_date_takes_its_groups_first_and_one_with_neither_has_no_year():
    def undated(value):
        value["date"] = ""

    def none(value):
        value["date"] = None
        value["release-group"]["first-release-date"] = ""
        value["title"] = ""
        value["media"][0]["tracks"][0]["title"] = ""
        value["media"][0]["tracks"][0]["recording"]["title"] = ""

    assert tagging.mapped(release(change=undated), 0)["year"] == (1991, "1991-09-24")
    bare = tagging.mapped(release(change=none), 0)
    assert "year" not in bare and "album" not in bare and "title" not in bare  # nothing to say


def test_a_release_by_various_artists_is_a_compilation_and_genres_keep_picards_few():
    def various(value):
        value["artist-credit"][0]["artist"]["id"] = tagging.VARIOUS
        value["genres"] = [{"name": n, "count": c} for n, c in
                           (("hip hop", 10), ("r&b", 9), ("pop", 8), ("jazz", 10), ("soul", 10),
                            ("funk", 10), ("rock", 10), ("dub", 10))]  # fmt: skip

    mapped = tagging.mapped(release(change=various), 0)
    assert mapped["compilation"] is True
    assert mapped["genres"] == ("Dub", "Funk", "Hip Hop", "Jazz", "Rock")  # five, 90 % or more
    assert "compilation" not in tagging.mapped(release(), 0)  # never set to no


def test_songs_pair_by_title_and_length_then_a_retitled_one_by_its_place():
    r = release()
    songs = songs_of(
        r,
        t2={"title": "come as you are!"},  # punctuation and case set aside (A7.4)
        t5={"title": "Poly"},  # a typo: track 6, its length: paired by its place
        t6={"title": "Territorial", "track": 9},  # at another's place: not that track
        t7={"title": "Bonus Demo"},  # its place's track's length, but no number
    )
    songs[7] = tagging.Song(songs[7].path, Tags(title="Bonus Demo"), songs[7].length)
    got = tagging.paired(songs, r)
    assert got[2] == 2 and got[5] == 5
    assert got[6] is None and got[7] is None
    assert got[:2] == [0, 1] and got[8:] == [8, 9, 10, 11]
    # a song with no length is paired only by its title
    no_length = [tagging.Song(s.path, s.tags, None) for s in songs]
    assert tagging.paired(no_length, r)[5] is None and tagging.paired(no_length, r)[0] == 0


def test_the_preview_changes_what_differs_lists_the_songs_it_hasnt_apart_and_writes_ids_beside():
    r = release()
    songs = songs_of(r, t0={"artist": "nirvana"}, t3={"year": None}, t4={"title": "Lithum"},
                     t6={"title": "Bonus Demo", "track": 13})  # fmt: skip
    looked = tagging.plan(songs, r, tagging.Options())
    p = looked.planned
    assert p.columns == ("track", "title", "artist", "year")  # T05's; no other field changes
    assert [s.path for s in p.songs][-1] == "/music/06.flac"  # the one it hasn't, last
    assert p.note(len(songs) - 1) == tagging.NOT_ON and looked.tracks[-1] is None
    changed = [p.changed(i) for i in range(len(songs))]
    assert changed[0] == ("artist",) and changed[3] == ("year",) and changed[4] == ("title",)
    assert changed[1] == () and changed[-1] == ()  # unchanged: unchecked; apart: left alone
    assert p.new[3].year == 1996 and p.new[3].date == "1996-03-12"
    jobs = p.jobs(range(len(songs)))
    assert [j.path for j in jobs] == ["/music/00.flac", "/music/03.flac", "/music/04.flac"]
    assert jobs[0].changes == {"artist": "Nirvana"}  # its ids are the release's already
    assert looked.lengths[0] == "5:01 · 5:01" and looked.lengths[-1] == "2:23 · —"


def test_only_fill_empty_tags_keeps_values_a_song_has_and_keep_my_genres_keeps_its_genres():
    r = release()
    songs = songs_of(r, t0={"artist": "nirvana", "year": None, "genres": ("Rock",)},
                     t1={"genres": ()})  # fmt: skip
    fill = tagging.plan(songs, r, tagging.Options(fill_only=True)).planned
    assert fill.changed(0) == ("year",) and fill.new[0].artist == "nirvana"
    assert fill.new[0].genres == ("Rock",) and fill.new[1].genres == ()  # Keep my genres (on)
    theirs = tagging.plan(songs, r, tagging.Options(keep_genres=False)).planned
    assert "genres" in theirs.columns
    assert theirs.new[0].genres == ("Grunge",) and theirs.changed(0) == ("artist", "year", "genres")
    filled = tagging.plan(songs, r, tagging.Options(fill_only=True, keep_genres=False)).planned
    assert filled.new[0].genres == ("Rock",) and filled.new[1].genres == ("Grunge",)


def test_a_release_of_one_disc_numbers_the_disc_only_of_a_song_numbered_already():
    r = release()
    songs = songs_of(r, t0={"disc": None, "disctotal": None}, t1={"disc": 2, "disctotal": None})
    p = tagging.plan(songs, r, tagging.Options()).planned
    assert p.changed(0) == () and (p.new[0].disc, p.new[0].disctotal) == (None, None)
    assert "disc" in p.changed(1) and (p.new[1].disc, p.new[1].disctotal) == (1, 1)


def test_ids_missing_or_others_are_a_change_of_their_own_and_none_with_save_ids_off():
    """R16.9: with Save MusicBrainz ids, a song whose ids are missing or another release's is
    changed by them alone, so an album tagged right already can be given them; off, ids never
    count and are never written."""
    r = release()
    other = MusicBrainzIds(album="00000000-0000-4000-8000-000000000001")
    songs = songs_of(r, t0={"mbids": MusicBrainzIds()}, t1={"mbids": other},
                     t2={"mbids": MusicBrainzIds(), "artist": "nirvana"})  # fmt: skip
    p = tagging.plan(songs, r, tagging.Options()).planned
    assert p.lines == ("mbids",) and p.columns == ("track", "title", "artist", "year")
    assert [p.changed(i) for i in range(4)] == [("mbids",), ("mbids",), ("artist", "mbids"), ()]
    assert p.new[0].mbids == tagging.ids_of(r, 0) and p.new[1].mbids.album == NEVERMIND
    jobs = p.jobs(range(len(songs)))
    assert [j.changes for j in jobs] == [
        {"mbids": tagging.ids_of(r, 0)}, {"mbids": tagging.ids_of(r, 1)},
        {"artist": "Nirvana", "mbids": tagging.ids_of(r, 2)},
    ]  # fmt: skip
    off = tagging.plan(songs, r, tagging.Options(save_ids=False)).planned
    assert off.lines == () and [off.changed(i) for i in range(4)] == [(), (), ("artist",), ()]
    assert off.new[1].mbids == other and off.jobs(range(4))[0].changes == {"artist": "Nirvana"}


def test_save_ids_off_writes_none_and_a_year_the_song_has_keeps_its_form():
    r = release()
    songs = songs_of(r, t0={"artist": "nirvana"}, t1={"year": 1996, "date": None})
    p = tagging.plan(songs, r, tagging.Options(save_ids=False)).planned
    assert p.jobs([0])[0].changes == {"artist": "Nirvana"}
    assert p.changed(1) == () and p.new[1].date is None  # 1996 is 1996-03-12's year


def test_the_sparse_release_pairs_its_two_discs_and_says_lengths_it_hasnt():
    r = release("release-sparse")
    songs = songs_of(r, t15={"tracktotal": None, "disctotal": None})
    looked = tagging.plan(songs, r, tagging.Options())
    p = looked.planned
    assert looked.tracks == tuple(range(31))
    assert p.columns == ("track", "title", "artist", "year", "tracktotal", "disctotal")
    assert p.changed(15) == ("tracktotal", "disctotal")
    assert looked.lengths[0] == "— · —" and looked.lengths[15] == "4:03 · 4:03"


def test_what_the_dialog_says_of_a_release_and_its_lengths():
    assert tagging.release_line(release()) == (
        "Nirvana · 1996 · US · CD · Mobile Fidelity Sound Lab · 12 tracks"
    )
    assert tagging.release_line(release("release-sparse")) == (
        "Hound Dog · 2000 · JP · 2×(unknown) · 31 tracks"
    )
    assert [tagging.length_text(s) for s in (None, 0, 59.6, 271, 3725)] == [
        "—", "0:00", "1:00", "4:31", "1:02:05"]  # fmt: skip
    assert tagging.lengths_text(271, 270.6) == "4:31 · 4:31"


def test_r16_2s_question_names_musicbrainz_and_what_looking_up_tags_sends():
    off = tagging.question(Online())
    assert off is not None and off.allow
    assert off.text == f"Online lookups are off. {tagging.SENDS}."
    assert "musicbrainz.org" in tagging.SENT and "album artist and title" in tagging.SENT
    switched = tagging.question(Online(allowed=True, services={"musicbrainz": False}))
    assert switched is not None and not switched.allow and "musicbrainz.org" in switched.text
    # the Cover Art Archive's switch is Find online's, never Look up tags'
    assert tagging.question(Online(allowed=True, services={"coverartarchive": False})) is None
    assert covers.question(Online()).text == f"Online lookups are off. {covers.SENDS}."
    assert http.HOSTS[tagging.SERVICES[0]] == "musicbrainz.org"
