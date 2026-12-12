# A3. Tags

A3.1. **Mutagen.** Mutagen reads and writes ID3v1/v2.2–2.4, FLAC, Ogg Vorbis, Opus, MP4, AIFF
and WAV, in pure Python, and leaves frames it doesn't understand as they are (R4.1.1).
Alternatives weighed: TagLib through `pytaglib` (fast, but a native build per platform and
weaker handling of unknown frames) and writing our own (no).

A3.2. **The field mapping.** One table in `musikata_core/tags.py` maps each R4.1 field to each
kind; everything else reads and writes through it.

| Field | ID3v2 | Vorbis comment (FLAC, Ogg, Opus) | MP4 |
|---|---|---|---|
| Title | `TIT2` | `TITLE` | `©nam` |
| Artist | `TPE1` | `ARTIST` | `©ART` |
| Album | `TALB` | `ALBUM` | `©alb` |
| Album artist | `TPE2` | `ALBUMARTIST` | `aART` |
| Track / total | `TRCK` (`4/10`) | `TRACKNUMBER`, `TRACKTOTAL` | `trkn` |
| Disc / total | `TPOS` | `DISCNUMBER`, `DISCTOTAL` | `disk` |
| Year | `TDRC` (2.4), `TYER` (2.3) | `DATE` | `©day` |
| Genre | `TCON` | `GENRE` (one per value) | `©gen` |
| Composer | `TCOM` | `COMPOSER` | `©wrt` |
| Comment | `COMM` (lang `eng`, no description) | `COMMENT` | `©cmt` |
| Compilation | `TCMP` | `COMPILATION` | `cpil` |
| Artist sort | `TSOP` | `ARTISTSORT` | `soar` |
| Album artist sort | `TSO2` | `ALBUMARTISTSORT` | `soaa` |
| Album sort | `TSOA` | `ALBUMSORT` | `soal` |
| Rating | `POPM` (R10.4) | `RATING`, `FMPS_RATING` | `----:com.apple.iTunes:RATING` |
| Lyrics (R17.1, A7.6) | `USLT` (lang `eng`, no description; LRC text when timed), with `SYLT` for timed lyrics | `LYRICS` | `©lyr` |
| Cover | `APIC` type 3 | `METADATA_BLOCK_PICTURE` (Ogg), picture block (FLAC) | `covr` |
| ReplayGain | `TXXX:REPLAYGAIN_*` | `REPLAYGAIN_*` | `----:com.apple.iTunes:replaygain_*` |

A3.3. **The pattern engine** (R3) compiles a pattern into a regular expression over the path
relative to the root, with `/` separators and the extension removed: each token becomes a lazy
named group (`(?P<title>.+?)`, digits for `{track}`, `{disc}` and `{year}`), literal text is
escaped with the equivalences of R3.2.1, and the whole is anchored at both ends of as many of the
path's last parts as the pattern has, so a preset fits an album's folder however deep it lies
under the root; a token never takes a `/`. Detection (R3.4) runs every
pattern over every file of the selection, which for a few thousand files is milliseconds. The
same parsed pattern, run the other way, formats paths for R12.

A3.4. **Safe writes.** Mutagen writes in place, so a crash or a full disk mid-write could damage a
file. MusiKata instead:

1. copies the file to `.<name>.musikata-tmp` in the same folder;
2. writes the tags to the copy and flushes it to disk;
3. checks the copy reads back with the new tags and the same audio hash (A2.3);
4. replaces the original with it in one rename (`os.replace`), keeping the original's
   permissions, and its modification time when R4.7.1 says so.

On Windows a file open in another program can't be replaced; that is reported (R4.7) and the copy
removed. Leftover `.musikata-tmp` files from a crash are removed at the next scan, once untouched
for ten minutes: a rescan a watched change starts mid-save, or another computer sharing the root,
mustn't take the copy of a write still going on.

A3.5. **The change history** keeps, for each file written, its path and the old value of each field
that changed, and with them the file's audio hash, which finds it once moved (A2.8), and the value
written, which Undo checks the file against so a file changed since is never overwritten unasked
(R4.9.1). Each entry is one JSON file in `<root>/.musikata/history/`, named by its time and the
computer that saved it, so entries from several computers never collide; old covers are kept beside
them in `history/images/`, by hash, until the last entry naming them expires. The entry is written
first: each file read as it is, its path, audio hash, old values and the values to be written, and
its old covers kept; then the files are changed. An entry that can't be written stops the save
before any file is touched (R4.9). There is no "done" step: a save that stops partway leaves its
entry naming files it never reached, which Undo passes by, finding them still holding their old
values, and an entry whose save wrote no file at all is deleted, but a sync choice's (below). The
index (A2.1) lists the entries for the Change history view. Undo is another write of those values,
through A3.4, and is itself an entry, so it can be redone. Entries past their age (R4.9) are removed
by whichever computer starts first.

In a paired library the history is apart from the sync log (A8.10): the history's setting and age
decide only what Change history lists, and the log is kept whatever they say (R13.3). A batch
received from another copy is one entry on the copy that received it (`received`), written first as
a save's is (A8.13), naming the computers it came from (`from`, their ids) and each file it placed
that wasn't there (`added`), its words "From Laptop: tags of 12 songs"; what a scan finds in a
paired library is one too (`found`, "Found on Desktop: 3 songs added", R20.13), its fields' old
values the record's, so it is undoable where an old value is known; none of them is written while
the history is off, and none is ever sent, as only the log travels (`sync.journal` makes them from a
batch's steps and a scan's difference). Ctrl+Z undoes this computer's own latest save: the newest
entry this computer saved, never another computer's (a folder shared, A2.8), a received batch, what
a scan found, nor an undo; a received batch is undone from Change history, and undoing one that
added songs asks first (R20.16, X12), then moves them to the trash. An Undo, like any save, is
logged through the batch's recorder, and so syncs: a song it moves to the trash goes to the trash
on every copy. A choice made on a sync listing (R20.23) is an entry too, named by its listing
(`settle`): it keeps the listing's values, each with its computers, and the files the choice wrote,
which may be none, as when the value every computer holds is chosen; such an entry is kept whole.
Its Undo writes back the files' old values, if any, and logs an `unsettle` carrying the listing's
values, so the problem is listed again on every copy (A8.11). In a folder two computers share, the
one syncing it logs the other's saves from their entries (A8.18).

A3.6. **Text encodings.** Tags are read as Mutagen decodes them. An ID3v2.3 frame marked Latin-1
is checked as it is read: its bytes are decoded under each candidate of R4.10 and scored by how
much of the result is letters of one script, in the pairs that script uses; when another
encoding reads far better than Latin-1 (accented Latin letters in runs, which real French or
German doesn't make), the song is flagged for Needs attention. **Fix encoding…** shows the
candidates in that order, and saving writes the chosen text as Unicode, in the ID3 version set in
Settings (R13.3).
