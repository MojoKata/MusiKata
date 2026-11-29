"""MusicBrainz ids in a song's tags (src/musikata_core/tags/: parse.py, compose.py, write.py;
R16.9, R4.1.1, A7.4): written by Look up tags in the frames MusicBrainz Picard writes, for every
kind MusiKata writes, and read back; Picard's own frames read in the shapes it and others leave
them; removed whole, and kept by a write of other fields.

Why: R16.9 promises that Picard and later lookups go straight to the same release, so the frames
must be Picard's to the letter (ID3's TXXX descriptions and UFID owner, Vorbis keys, MP4 freeform
names), and a write of the panel's fields must never lose them (R4.1.1)."""

import importlib
import os
import shutil
import sys

import mutagen
import mutagen.id3 as id3
import mutagen.mp4
import pytest

from musikata_core import history, scanner, tags
from musikata_core.tags import MusicBrainzIds, compose, parse

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

importlib.import_module("musikata_core.tags.write")

RELEASE = "9dce399d-3ec7-34a4-97d0-b4bac54e5f08"
GROUP = "1b022e01-4da6-387b-8658-8678046e4cef"
NIRVANA = "5b11f4ce-a62d-471e-81fc-a69a8278c7da"
ANA = "0b11f4ce-a62d-471e-81fc-a69a8278c7da"
RECORDING = "5fb524f1-8cc8-4c04-a921-e34c0a911ea7"
TRACK = "e18075e4-fb74-3896-8967-d4b1e683702f"
IDS = MusicBrainzIds(RELEASE, GROUP, (NIRVANA,), (NIRVANA, ANA), RECORDING, TRACK)
ID3_KINDS = ("mp3", "wav", "aiff")
MP4_KINDS = ("aac", "alac")
TXXX = {  # Picard's descriptions, and the ids it writes in each
    "MusicBrainz Album Id": [RELEASE], "MusicBrainz Release Group Id": [GROUP],
    "MusicBrainz Album Artist Id": [NIRVANA], "MusicBrainz Artist Id": [NIRVANA, ANA],
    "MusicBrainz Release Track Id": [TRACK],
}  # fmt: skip
VORBIS = {
    "MUSICBRAINZ_ALBUMID": [RELEASE], "MUSICBRAINZ_RELEASEGROUPID": [GROUP],
    "MUSICBRAINZ_ALBUMARTISTID": [NIRVANA], "MUSICBRAINZ_ARTISTID": [NIRVANA, ANA],
    "MUSICBRAINZ_TRACKID": [RECORDING], "MUSICBRAINZ_RELEASETRACKID": [TRACK],
}  # fmt: skip
MP4 = {
    "MusicBrainz Album Id": [RELEASE], "MusicBrainz Release Group Id": [GROUP],
    "MusicBrainz Album Artist Id": [NIRVANA], "MusicBrainz Artist Id": [NIRVANA, ANA],
    "MusicBrainz Track Id": [RECORDING], "MusicBrainz Release Track Id": [TRACK],
}  # fmt: skip


@pytest.fixture(scope="module")
def audio(tmp_path_factory):
    """One untagged file of each kind, made once: {kind: path}."""
    d = tmp_path_factory.mktemp("audio")
    out = {}
    for kind, (ext, *_rest) in demo.KINDS.items():
        out[kind] = str(d / f"{kind}.{ext}")
        demo.encode(out[kind], kind, 0.2, 440)
    return out


def _copy(audio, kind, tmp_path):
    path = str(tmp_path / os.path.basename(audio[kind]))
    shutil.copyfile(audio[kind], path)
    return path


def save(path, version="2.4", **changes):
    return tags.save(path, changes, audio_hash=scanner.audio_hash, id3_version=version)


def frames(path, kind):
    """The ids as the file holds them, by Picard's names: {name: [values]}."""
    if kind in ID3_KINDS:
        f = mutagen.File(path)
        out = {str(fr.desc): [str(t) for t in fr.text] for fr in f.tags.getall("TXXX")}
        for fr in f.tags.getall("UFID"):
            out[f"UFID:{fr.owner}"] = [fr.data.decode()]
        return out
    if kind in MP4_KINDS:
        f = mutagen.mp4.MP4(path)
        prefix = "----:com.apple.iTunes:"
        return {k[len(prefix) :]: [bytes(v).decode() for v in vs] for k, vs in f.tags.items()
                if k.startswith(prefix)}  # fmt: skip
    f = mutagen.File(path)
    out = {}
    for k, v in f.tags:
        if k.upper().startswith("MUSICBRAINZ_"):
            out.setdefault(k.upper(), []).append(v)
    return out


@pytest.mark.slow
@pytest.mark.parametrize(
    "kind, version",
    [(k, v) for k in demo.KINDS for v in (("2.4", "2.3") if k in ID3_KINDS else ("2.4",))],
)
def test_each_kind_holds_the_ids_in_picards_frames_reads_them_back_and_loses_them_once_removed(
    audio, tmp_path, kind, version
):
    path = _copy(audio, kind, tmp_path)
    written = save(path, version, title="Smells Like Teen Spirit", mbids=IDS)
    assert "mbids" in written.changed
    t, _ = tags.read(path)
    assert t.mbids == IDS and written.tags.mbids == IDS
    if kind in ID3_KINDS:
        assert frames(path, kind) == {**TXXX, "UFID:http://musicbrainz.org": [RECORDING]}
    elif kind in MP4_KINDS:
        assert frames(path, kind) == MP4
    else:
        assert frames(path, kind) == VORBIS
    save(path, version, title="In Bloom")  # R4.1.1: a write of another field keeps them
    assert tags.read(path)[0].mbids == IDS
    again = save(path, version, mbids=IDS)  # as they are: nothing written
    assert again.changed == ()
    save(path, version, mbids=MusicBrainzIds(album=RELEASE))  # whole: the others go
    assert tags.read(path)[0].mbids == MusicBrainzIds(album=RELEASE)
    save(path, version, mbids=None)
    assert tags.read(path)[0].mbids == MusicBrainzIds() and frames(path, kind) == {}


@pytest.mark.slow
def test_picards_id3_frames_are_read_in_any_case_and_v23s_joined_ids_and_replaced_in_place(
    audio, tmp_path
):
    path = _copy(audio, "mp3", tmp_path)
    f = mutagen.File(path)
    f.tags.add(id3.TXXX(encoding=3, desc="MUSICBRAINZ ALBUM ID", text=[RELEASE]))
    f.tags.add(id3.TXXX(encoding=3, desc="MusicBrainz Artist Id", text=[f"{NIRVANA}/{ANA}"]))
    f.tags.add(id3.UFID(owner="http://musicbrainz.org", data=RECORDING.encode()))
    f.tags.add(id3.UFID(owner="http://www.cddb.com/id3/taginfo1.html", data=b"3CD3N48Q"))
    f.tags.add(id3.TXXX(encoding=3, desc="Acoustid Id", text=["kept"]))
    f.save(v2_version=3)
    t, _ = tags.read(path)
    assert t.mbids == MusicBrainzIds(album=RELEASE, artist=(NIRVANA, ANA), recording=RECORDING)
    save(path, "2.3", mbids=IDS)
    held = frames(path, "mp3")
    assert "MUSICBRAINZ ALBUM ID" not in held and held["MusicBrainz Album Id"] == [RELEASE]
    assert held["Acoustid Id"] == ["kept"]  # another program's own (R4.1.1)
    assert held["UFID:http://www.cddb.com/id3/taginfo1.html"] == ["3CD3N48Q"]
    assert tags.read(path)[0].mbids == IDS


@pytest.mark.slow
def test_vorbis_keys_in_lower_case_and_mp4_names_in_another_case_are_read_and_replaced(
    audio, tmp_path
):
    flac = _copy(audio, "flac", tmp_path)
    f = mutagen.File(flac)
    f.tags["musicbrainz_albumid"] = [RELEASE]
    f.tags["MusicBrainz_ArtistId"] = [NIRVANA, ANA]
    f.save()
    assert tags.read(flac)[0].mbids == MusicBrainzIds(album=RELEASE, artist=(NIRVANA, ANA))
    save(flac, mbids=IDS)
    assert frames(flac, "flac") == VORBIS
    m4a = _copy(audio, "aac", tmp_path)
    f = mutagen.mp4.MP4(m4a)
    f["----:com.apple.iTunes:MUSICBRAINZ TRACK ID"] = [mutagen.mp4.MP4FreeForm(RECORDING.encode())]
    f.save()
    assert tags.read(m4a)[0].mbids == MusicBrainzIds(recording=RECORDING)
    save(m4a, mbids=IDS)
    assert frames(m4a, "aac") == MP4


def test_ids_are_read_however_several_are_joined_and_each_once():
    assert parse.ids([f"{NIRVANA}/{ANA}", f" {ANA} ; {NIRVANA}", "", f"{NIRVANA}\x00{ANA},x"]) == (
        NIRVANA, ANA, "x")  # fmt: skip
    found = {"MUSICBRAINZ_ALBUMID": [f"{RELEASE}/{GROUP}"], "MUSICBRAINZ_ARTISTID": []}
    got = parse.mbids(lambda k: found.get(k, ()), parse.MBID_VORBIS)
    assert got == MusicBrainzIds(album=RELEASE) and bool(got) and not MusicBrainzIds()


def test_a_change_takes_the_ids_or_the_historys_dict_of_them_and_refuses_what_isnt():
    assert compose.normalize({"mbids": IDS}) == {"mbids": IDS}
    assert compose.normalize({"mbids": IDS.as_dict()}) == {"mbids": IDS}
    assert compose.normalize({"mbids": {"album": f" {RELEASE} ", "artist": [ANA, ANA]}}) == {
        "mbids": MusicBrainzIds(album=RELEASE, artist=(ANA,))}  # fmt: skip
    assert compose.normalize({"mbids": None}) == {"mbids": MusicBrainzIds()}
    assert compose.normalize({"mbids": {}}) == {"mbids": MusicBrainzIds()}
    for wrong in ("x", 3, {"isrc": "x"}, {"artist": "x"}, {"artist": [3]}, {"album": 3}):
        with pytest.raises(ValueError):
            compose.normalize({"mbids": wrong})
    assert history.value_of(tags.Tags(mbids=IDS), "mbids") == {
        "album": RELEASE, "releasegroup": GROUP, "albumartist": [NIRVANA],
        "artist": [NIRVANA, ANA], "recording": RECORDING, "releasetrack": TRACK,
    }  # fmt: skip
    assert history.same("mbids", IDS.as_dict(), IDS) and not history.same("mbids", {}, IDS)


def test_the_frames_a_change_writes_are_picards_and_none_when_it_doesnt_name_them():
    change = compose.normalize({"mbids": IDS})
    before = tags.Tags()
    assert compose.id3_mbids(change) == (TXXX, RECORDING)
    assert compose.id3_mbids({}) == ({}, None)
    assert compose.vorbis(change, before) == VORBIS
    mp4 = compose.mp4(change, before)
    assert mp4["----:com.apple.iTunes:MusicBrainz Artist Id"] == [NIRVANA.encode(), ANA.encode()]
    none = compose.normalize({"mbids": None})
    assert compose.id3_mbids(none) == (dict.fromkeys(TXXX, []), None)
    assert compose.mp4(none, before)["----:com.apple.iTunes:MusicBrainz Track Id"] is None
