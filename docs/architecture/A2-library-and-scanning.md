# A2. Library and scanning

A2.1. **The database** is `musikata.db` (R1.5), one per root on the computer's own disk (A2.9),
SQLite in WAL mode. It is an index: everything in it is rebuilt from the root's files and its
`.musikata` folder (A2.8). Its tables, in outline:

| Table | Holds |
|---|---|
| `song` | One row per file: path under the root (unique), size, modification time, kind, length, bit rate, sample rate, every R4.1 field, an `audio_hash` (R12.5), the path-match state (R3.9), when it was added (R8.9: the scan's time for a song it finds new; its file's modification time on a library's first scan, and for a song indexed before the index kept it) |
| `song_genre` | Song and genre, one row per genre (R9.2) |
| `album` | Album artist and title (R2.5.2), its cover's source and thumbnail, cached counts |
| `artist` | Each artist, names that differ only in case as one (R2.5.4): the name shown, its sort key (R2.13), cached counts |
| `folder` | One row per folder under the root that has audio beneath it: path, parent, counts of subfolders and songs (direct and beneath), its own cover's source, the mosaic's sources, the worst path-match state beneath it and whether it groups albums (R3.9) (A2.7) |
| `playlist` | One row per playlist file: path, modification time, smart rule (R8.9) |
| `playlist_entry` | Playlist, position, the path as written, the path under the root it resolves to (none: outside the root), and its `#EXTINF`; its song is the one at that path, found by the index on `song.path` as it is read, so a scan that adds, moves or removes songs needs no pass over the entries (none: missing, R8.7) |
| `play` | Play counts and last played (R7.9), loaded from and saved to `.musikata/<computer id>/plays.json`, a file per computer (A2.8) |
| `rating` | The ratings kept beside the files (R10.3), from `.musikata/ratings.json` (A2.8), each linked to its song; the song's own row holds its file's rating apart from the one it shows, which is its entry here when ratings.json keeps its rating (`ratings`) |
| `change` / `change_file` | The change history (R4.9), indexed from `.musikata/history/` (A3.5) |
| `waveform` | The audio's hash and the peaks as a blob (A5.1): a song's by its hash, so a copy, a retag or a move finds it |
| `ignored` | Needs attention entries the user dismissed, with the file's modification time (R2.8), from `.musikata/ignored.json` |
| `lookup` | Answers from the online services, by request, with when they were fetched (A7.7) |
| `song_fts` | FTS5 over title, artist, album, album artist, genre, year and file name (R2.7) |

The schema has a version number; migrations are numbered Python functions run in order at start,
in one transaction.

A2.2. **The scan.**

1. Walk the root with `os.scandir`, skipping what R2.3.1 skips.
2. Compare each audio file's size and modification time with its row; unchanged files cost one
   `stat`.
3. Read changed and new files with Mutagen on the worker processes (A1.3), in batches of 200, and
   write each batch in one transaction.
4. Rows whose file wasn't seen are removed at the end, unless the file reappears elsewhere with
   the same `audio_hash`, which is a move: the row's path changes and its play counts stay. None
   is removed when the root itself isn't there (R2.10); the rows beneath a link to a folder that
   can't be reached stay (R2.3.2, R2.10); and when more than a quarter of the library's songs, and
   more than 20, are gone, their removal waits on the user's answer (R2.10.1).

A2.3. **The audio hash** is a hash of the first and last 64 KB of the audio frames, skipping the
tag blocks, so retagging a file doesn't change it and two copies of a song match.

A2.4. **Watching.** A watch on every folder under the root, with changes gathered for a second
before a partial rescan of the folders named. On Linux it is inotify's own, one watch per folder,
through `ctypes` on the C library and read with a `QSocketNotifier`: it asks for what Qt's
`QFileSystemWatcher` asks of a folder and `IN_CLOSE_WRITE` too, since Qt's leaves out the events
of a file rewritten in place, as a tag editor (Picard, kid3, puddletag) rewrites one. Elsewhere it
is `QFileSystemWatcher`, whose watch on a folder reports a rewrite. On Linux the inotify watch limit
(`fs.inotify.max_user_watches`) can be smaller than the number of folders; when adding a watch
fails, MusiKata stops watching, logs it, and rescans on focus instead (R2.4). Writes MusiKata
makes itself are recognised by path and time and not rescanned twice.

A2.5. **Search** is an FTS5 query with the `unicode61` tokenizer and `remove_diacritics 2`, so
"beyonce" finds "Beyoncé"; prefix matching on the last word as the user types; `field:` terms
become column filters (R2.7). A field's whole value (`field="value"`, `field=="value"`) is
narrowed by its words through FTS5, then compared with the song table's column: as written, or
folded by `musikata_fold`, the same folding in Python every index connection is given.

A2.6. **Needs attention** (R2.8) is a set of SQL views over `song` and `album`, recomputed for the
folders a scan touched, so the count in the sidebar is always current without a full pass.

- Exact copies (R2.12) share an `audio_hash`; likely ones share the artist and title once case,
  accents and punctuation are set aside, with lengths within 2 seconds, and are found through an
  index on that normalised pair.
- An album in one file is a single audio file of 20 minutes or more with a `.cue` beside it that
  names it (by its name, else without its extension); the walk notes each folder's `.cue` sheets,
  and the songs they name are set for the folders it walked.
- Names that differ only in case or spacing are found the same way: each song keeps its artist's,
  album artist's and album's names with case and spacing set aside (the album's as the normalised
  pair of album artist and album), each indexed with the name, and a name with more than one
  spelling under one key is an entry. Genres are grouped as R9.5 groups them.
- An album's row keeps the fields its songs differ in and the size of its cover, read from the
  image's header once: an embedded one's as its song is read, a folder's image's as the walk finds
  it (by its path, size and modification time).
- Text in the wrong encoding is flagged when it is read (A3.6).
- A file with the wrong extension (R2.8) is caught as it is read: its first bytes are looked at
  before the reader its name says, and the kind they say is kept on its row (`head_kind`). The
  songs an index had before it kept that kind are looked at once, a thousand at a time between
  scans, their first bytes alone, through a partial index of those not looked at yet.

The groups are queries in `attention.py` over those columns rather than `CREATE VIEW`s, as a view
made by a migration is fixed in time (A2.1) and the groups grow with the slices. A dismissed entry
(`ignored`) is matched by its kind and what it is about, while the file's modification time is the
one dismissed.

A2.7. **Folders.** The `folder` table is what the Folders view (R2.9) lists, so opening a folder
of a large library is one indexed query on `parent`, not a walk of the disk.

- **Kept current with the scan.** When a scan or a watched change touches a folder, that folder's
  row and each of its ancestors' rows are recomputed, bottom up, in the batch's transaction:
  counts, the worst state (R2.9.5), its own cover (R5.8 step 1) and, when it has none, the
  mosaic's sources (step 2), chosen from its children's rows without reading any file. Whether it
  groups albums (R3.9) is worked out from the songs beneath it; when a write turns it, the songs
  of every folder beneath it are matched to their paths again.
- **Mosaic images.** A mosaic is drawn on the thread pool with `QImage` and `QPainter` from its
  sources' thumbnails, at the two sizes the views use, and kept in the cache folder (R1.5) under
  a hash of its sources' identities and modification times. A changed cover changes the hash of
  every mosaic it is in, and they are redrawn when next shown; stale ones are removed with the
  thumbnail cache's trimming. That trimming runs after each scan that finds the root, on the
  scan's thread: each thumbnail and mosaic in the cache that no album or folder row points at any
  more, as its cover, a piece of its mosaic or the mosaic itself, is removed; a file of any other
  name is left.
- **The models.** Folders binds to one `FolderModel` for every mode, folders then files (R2.9.2);
  the mode is the QML delegate, not a different model, so switching modes keeps the selection
  and the scroll position.

A2.8. **The root's own files** (R1.5) are small JSON files in `<root>/.musikata/`, each written to
a temporary file beside it and moved over the old one (`os.replace`), the one step that is safe on
every filesystem and share. No file is locked; two computers sharing a root keep their changes
apart instead:

- Each computer has an id, made on its first start and kept in the shared settings, with its name
  for display. What belongs to one computer is in a folder named by its id, `<computer id>/`, each
  file with a plain name inside.
- Play counts are a file per computer, `<computer id>/plays.json`, written whole by that computer
  alone from the counts it keeps in the index, at most once a minute while playing and at quit; the
  count shown is the sum of the files. No two computers ever write the same file, so plays are never
  lost or counted twice, and a root kept in sync by Dropbox, OneDrive or Syncthing gets no
  "conflicted copy" files from them, nor a new upload each time a song ends. A crash loses nothing:
  the counts are in the index, and the file is written at the next start.
- What's playing (R1.8, R7.2) is a file per computer too, `<computer id>/now-playing.json`: the
  queue's songs in the order they play, whether the user added each (R7.2) and its place in the
  order shuffle off returns to (R7.3), which is current and the place in it. It is written when
  the queue changes (its songs, their orders or where it comes from), on pause and at quit, and
  at most once a minute while playing, so a crash loses at most a minute of the place; never on
  the GUI thread. At start the queue is rebuilt from it, paused on the current song at its place;
  a song found by neither path nor hash is dropped, and when that is the current one, the queue
  starts at the next one still there, from its start. A shuffled queue comes back in the same
  order; only a next lap's (repeat All) is drawn anew. Shuffle and repeat themselves are the
  shared settings' (R7.3, R13.9).
- Each entry of `plays.json`, `now-playing.json`, `ratings.json` and `ignored.json` names its song
  by its path under the root and its audio hash (A2.3), as in
  `{"path": "…", "hash": "…", "count": 12, "last": "…"}`. A reader matches an entry by path, and
  by hash when no song has that path, so a song moved by any means, by MusiKata (R12) or in a file
  manager, keeps its plays, rating, dismissal and place in the queue on every computer. Two exact
  copies (R2.12) are told apart by path while both exist. Each computer rewrites the paths in its
  own files when its scan finds a move.
- `ignored.json` and `ratings.json` change seldom and are merged entry by entry: before writing,
  MusiKata reads the file again, and the newest entry wins.
- A smart playlist's file (R8.9), under the root with the other playlists, is written again by
  whichever computer finds its songs no longer its rule's, never when they are, and at most once
  a minute after a scan, a save or a rating, and once every ten minutes for plays alone; so a
  root kept in sync uploads it seldom, and two computers working out the same songs from the same
  files write the same file.
- The change history is one file per entry (A3.5), never rewritten, so there is nothing to merge.
- **Sync's files** (A8), while the library is paired, are in `.musikata/sync/`: the log, a file per
  entry written once and never changed, as the history's are (A8.10); the pictures entries name, by
  hash in `blobs/` (A8.14); and the song record, the cluster, the listings, the changes set aside,
  the batch being applied and the claim (A8.9 to A8.18), each written whole by the computer that
  syncs the folder. In a folder two computers share, that is the one holding its claim (A8.18), so
  no two computers write them. In a paired library `ratings.json`, `ignored.json` and the root's
  `settings.json` are never sent as files: a change to one is logged (A8.10), and each copy writes
  it into its own file as the merge says (A8.11).
- When `.musikata` can't be written (R1.5.2), the same data is kept in the index only, and the
  root's settings are read and never written; `now-playing.json` is kept as a file beside the
  index (A2.9), and at start the root's copy is read instead when it is there and the newer (its
  `saved` time).

A2.9. **Finding a root's index.** Each root has an id, made when it is first opened and kept in
`<root>/.musikata/root.json`, apart from the root's settings, which a new root copies (R13.9). Its
index and caches (R1.5) are kept under that id, with the path the root was last opened at, so a
drive given another letter or mount point keeps its index; a paired root's index also keeps the log
identity its folder had when this computer last synced it (A8.12):

- Opened at its last path, the root uses its index.
- Opened at another path, while the last path no longer holds a root with its id, the root has
  moved: the index is used and its path updated.
- Opened at another path while the last path still holds a root with its id, the root is a second
  copy of that library on this computer: it keeps its id, gets an index of its own, kept under the
  id with its path, and is scanned. A library's id changes only by pairing (R20.11, R20.22), never
  because a copy was found, so two copies of one library sync as one once paired, and unpaired
  neither touches the other.
- A root whose `.musikata` can't be written (R1.5.2), so that it has no id of its own, is kept under
  a hash of its path instead.

At start, the index and caches of every root not opened for 180 days are removed, and the App log
names each. A root that comes back after that is scanned again, which loses only time (R1.5.1).

A2.10. **The formats.** The files another computer, or another version of MusiKata, reads: the
root's own files (A2.8), the shared settings (R13.9), a smart playlist's rule (R8.9), and sync's
files and messages (A8). Each is JSON in UTF-8, and each has a JSON Schema in
`src/musikata_core/schemas/`, which the tests hold every example below to.

- **A version in each file.** Each carries `"format": 1`. Within a version a change only adds
  fields, and every MusiKata keeps the fields it doesn't know when it rewrites a file, so an older
  computer never erases what a newer one added. A change that can't be made by adding raises
  `format`: a newer MusiKata reads every older format and writes its own; an older one that meets a
  newer format reads what it can and never writes that file, and says so ("Changed by a newer
  MusiKata on Studio-PC; update to change these"), as for a `.musikata` it can't write (R1.5.2).
- **Values it can't use** are reported in the App log and replaced by their defaults (R13.9); the
  rest of the file is kept. A new value of a field a version knows is added the same way, within
  the same `format`: an older MusiKata reads it as a value it can't use and takes the default
  (`appearance.visualization`'s radial analyzers, R11.5, and Cymatic, R11.6, read as Waveform by
  a version before them, and `mini_player.layout`'s radial layouts and Radial cymatic, R15.3, read
  as Card, their places left in the file unread). A new field is added the same way: an older
  MusiKata doesn't read it, and keeps it (`appearance.cymatic_sand`, `appearance.cymatic_cycle`
  and `appearance.cymatic_cycle_seconds`).
- **Paths** are under the root, with `/` between folders, on every platform. **Times** are UTC, in
  ISO 8601. **Hashes** are the audio hash of A2.3, as 64 hexadecimal digits.
- **Who writes it:** `<id>/plays.json` and `<id>/now-playing.json` only its computer; `ratings.json` and `ignored.json` any
  computer, merged entry by entry with the newest `changed` winning (A2.8); a history entry is
  written once and never changed (A3.5); `root.json` once, when the root is first opened (A2.9),
  and again only when pairing gives the root the library id it is to share, its index moving with
  it (R20.11, R20.22); a smart playlist's rule any computer, when Edit rule saves it, and its songs
  any computer that finds them changed (A2.8); a sync log entry the computer that made it, once,
  every other copy keeping its bytes as they came (A8.10); a sharer's log file the computer sharing
  the folder (A8.18); the folder's other sync files the computer that syncs it (A2.8, A8.18); a sync
  message, each side its own.
- **Sync's formats** (A8), each with its schema, written with the code that writes its file: a log
  entry (`sync-entry.v1.schema.json`, A8.10's example and every kind's changes), and in it the
  cluster's records (`sync-cluster-record.v1.schema.json`, A8.9); the song record
  (`sync-record.v1.schema.json`), the cluster (`sync-cluster.v1.schema.json`), the listings
  (`sync-listings.v1.schema.json`), the changes set aside (`sync-aside.v1.schema.json`), the batch
  being applied (`sync-batch.v1.schema.json`), the claim (`sync-claim.v1.schema.json`) and a
  sharer's log file (`sync-shared.v1.schema.json`), in `.musikata/sync/` (A8.11 to A8.18), its
  `blobs/` raw bytes named by their hash, no schema; beside the key in the shared settings folder,
  the folder this computer pairs each cluster in (`sync-folders.v1.schema.json`, A8.9); and the
  messages between copies (`sync-message.v1.schema.json`, A8.6, A8.8, A8.10, A8.12). The shared
  `settings.json` gains a `sync` group (R13.12: on or off, the port, the addresses added, paused,
  the speed limit, whether this computer has been reached; and the two switches of R20.8, which
  Settings shows under General, R13.2); `ignored.json` entries gain `tags`, and `size` and `sha256`
  for a file with neither audio hash nor tags (R20.24, below); and a history entry gains `from`, the
  computer a received batch came from, and a choice's entry the listing's values (A3.5). Each is
  added within `format` 1, as above. The cluster's entries never change form, so every version reads
  them (A8.9).

`root.json` (`root.v1.schema.json`):

```json
{"format": 1, "id": "6f1c0a5e-2b7d-4c1e-9a43-0f2d8e5b7c11"}
```

The root's `settings.json` (`root-settings.v1.schema.json`), each group as R13 lists it; a group or
setting left out takes its default. Beside the Genre list (`genres`, R9.6; the built-in one until
set) are the genres the user has said are the same (`same_genres`, R9.5), each group offered for a
merge whatever its spellings, as names that differ only in case are; both are edited in Settings
(R13.3):

```json
{
  "format": 1,
  "tags": {"id3_version": "2.4", "write_ratings": true, "rating_scale": "windows-media",
           "history": true, "history_days": 90, "articles": ["The", "A", "An"],
           "same_genres": [["Electronic", "Electronica"]], "keep_modified_times": false},
  "patterns": {"user": ["{albumartist}/{album}/{track} - {title}"],
               "organize": "{albumartist}/{year} - {album}/{disc-}{track:02} - {title}"},
  "album_art": {"file_name": "cover.jpg", "embed_max": 1200, "jpeg_quality": 90,
                "attention_min": 500},
  "playlists": {"folder": "Playlists", "relative": true, "encoding": "m3u8"},
  "lyrics": {"save": "lrc"},
  "skip": ["_Incoming/Unsorted"]
}
```

The shared `settings.json` (`shared-settings.v1.schema.json`). A custom preset is parametric, with
its bands, or graphic, with its ten gains (R19.1); a graphic one fitted from parametric bands keeps
them as `from_bands` until a slider changes (R19.6). `appearance` keeps Now Playing's visualization
(R11.4.5: `waveform`, `analyzer`, `radial_breath`, `radial_wave`, `radial_scope`, `radial_ripple`,
`cymatic`, or `none` for the picker cleared, which an older version wrote for No visualization and
shows as it did, R11.4.3), its Lyrics switch (`lyrics`, R17.3), the 3D analyzer's bands, which the
radial analyzers draw too, and the seconds its landscape holds, set from its gear (R11.3.1): the
gear offers 6, 3 and 1.5 seconds as speeds 0.5×, 1× and 2×, and a hand-edited file may give any
from 1 to 12; Cymatic's sand (`cymatic_sand`: `fine`, `medium` or `coarse`, R11.6.3); and its
Cycle pattern (`cymatic_cycle`, true or false, off by default) and the seconds each figure holds
while it cycles (`cymatic_cycle_seconds`: 10, 15, 30 or 60, 15 by default, R11.6.5).
`mini_player` keeps the mini player's layout, its own pin, Stay on top and All spaces (`all_spaces`:
on every space on macOS, every desktop on Linux; both on by default), and each layout's place and
size as last left, in the screen's pixels, its rounded card without its shadow (R15.2, R15.3).
`window` keeps the mode MusiKata closed in, `full` or `mini`, which it opens in again, the full-size
window's place and size as last left unmaximized, whether it was maximized, and full size's own pin
(`stay_on_top` and `all_spaces`, both off by default) (R15.1, R15.2). An older version kept one Stay
on top for both modes, in `mini_player`: it is read as the mini player's, unchanged, and full size's
starts off. An older version had no All spaces: a mini player that was on top is on all spaces too,
as a new one starts, one that wasn't stays off, and full size's starts off. An older version's
`appearance.minimize_for_mini` (Minimize MusiKata when the mini player opens, gone with the second
window) is a field this version doesn't know: it is no longer read, and kept.
`sync` keeps the two switches of R20.8 that Settings shows under General (R13.2): `keep_running`
and `start_at_login`, both off by default; Start at login's is what the system has registered, read
at each start (A8.19). The rest is the Sync page's (R20.6, A8.19): `on` (off by default), `port`
(22718), `addresses`, those added with Add by address… (a host as typed and a port each, in the
order added), and `never_reached` (true until the first connection accepted, A8.7). This
computer's display name is `computer.name`; each computer's colour is the cluster's (A8.9), not
kept here.
`online.updates_checked` is when GitHub last answered a check for updates, asked or weekly, which
Check for updates weekly goes by (R1.9, R13.10):

```json
{
  "format": 1,
  "computer": {"id": "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "name": "Studio-PC"},
  "library": {"root": "/home/ana/Music", "watch": true},
  "playback": {"device": null, "replaygain": "album", "replaygain_default": -6.0, "resume": true,
               "shuffle": false, "repeat": "off"},
  "equalizer": {
    "on": true, "preset": "Car", "by_genre": true,
    "presets": [
      {"name": "Car", "kind": "graphic", "preamp": -2.0,
       "gains": [4.0, 3.5, 1.5, 0.0, -1.0, 0.0, 1.0, 2.0, 2.5, 2.0]},
      {"name": "Late night", "kind": "parametric", "preamp": -3.0,
       "bands": [{"type": "low-shelf", "freq": 100, "gain": 3.0, "q": 0.7},
                 {"type": "high-cut", "freq": 12000, "q": 0.7}]}
    ],
    "genres": {"Classical": "Classical", "Jazz": "Jazz", "Electronic": "Late night"}
  },
  "appearance": {"theme": "system", "visualization": "waveform", "lyrics": false,
                 "analyzer_bands": 96, "analyzer_seconds": 3, "tint": true,
                 "text_size": 100, "reduce_motion": "system"},
  "online": {"allowed": false, "services": {"musicbrainz": true, "coverartarchive": true,
             "lrclib": true}, "save_mbids": true, "check_updates": false,
             "updates_checked": "2026-11-23T08:15:00Z"},
  "mini_player": {"layout": "card", "stay_on_top": true, "all_spaces": true,
                  "places": {"card": {"x": 1600, "y": 80, "w": 300, "h": 582}}},
  "window": {"mode": "full", "x": 120, "y": 80, "w": 1280, "h": 800, "maximized": false,
             "stay_on_top": false, "all_spaces": false},
  "sync": {"keep_running": true, "start_at_login": false, "on": true, "port": 22718,
           "addresses": [{"host": "10.8.0.6", "port": 22718}], "never_reached": false}
}
```

`<computer id>/plays.json` (`plays.v1.schema.json`), only the songs this computer has played:

```json
{
  "format": 1,
  "computer": {"id": "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "name": "Studio-PC"},
  "songs": [
    {"path": "Lumen Drift/Glass Harbor/04 Signal Fires.flac",
     "hash": "3f6a9c1e5b7d2f8a0c4e6b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b8d1f3a",
     "count": 12, "last": "2026-11-25T20:41:00Z"}
  ]
}
```

`<computer id>/now-playing.json` (`now-playing.v1.schema.json`), what this computer was playing
(R1.8, A2.8): the songs in the order they play, `unshuffled` each one's place in the order shuffle
off returns to (R7.3), `added` whether the user added it (R7.2); `current` the place of the song
playing or cued among them, `null` when the queue has played out, and `position` the seconds into
it; `source` where the queue comes from (Up next's "Playing from"); `saved` when it was written. A
song whose hash isn't known has none. The fields it doesn't know, the file's and each song's, are
kept when it is written again; a newer format is read for what it can and never written (above):

```json
{
  "format": 1,
  "saved": "2026-11-26T17:30:00Z",
  "source": "Glass Harbor",
  "current": 1,
  "position": 83.4,
  "songs": [
    {"path": "Lumen Drift/Glass Harbor/03 Undertow.flac",
     "hash": "5b7d9f0a2c4e6b8d1f3a3f6a9c1e5b7d2f8a0c4e6b1d3f5a7c9e2b4d6f8a1c3e",
     "added": false, "unshuffled": 2},
    {"path": "Lumen Drift/Glass Harbor/04 Signal Fires.flac",
     "hash": "3f6a9c1e5b7d2f8a0c4e6b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b8d1f3a",
     "added": false, "unshuffled": 3},
    {"path": "Marrow Oak/Kindling.mp3", "added": true, "unshuffled": 0},
    {"path": "Lumen Drift/Glass Harbor/01 Tidewater.flac",
     "hash": "9d2b4f6a8c1e3a5b7d9f2c4e6a8b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b",
     "added": false, "unshuffled": 1}
  ]
}
```

`ratings.json` (`ratings.v1.schema.json`), the ratings kept beside the files (R10.3); `stars` 0 is
a rating cleared, kept so the clearing wins over an older rating from another computer:

```json
{
  "format": 1,
  "songs": [
    {"path": "Lumen Drift/Glass Harbor/04 Signal Fires.wav",
     "hash": "9d2b4f6a8c1e3a5b7d9f2c4e6a8b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b",
     "stars": 5, "changed": "2026-11-24T18:02:13Z"}
  ]
}
```

`ignored.json` (`ignored.v1.schema.json`), Needs attention's dismissals (R2.8). `about` is the file
or folder an entry is about (an album's, its folder), or for names that differ only in case, the
name; `modified` is the file's modification time when it was dismissed (an album's, the newest of
its songs'), so a change to the file brings the entry back. In a paired library, where a file's
modification time differs on every copy, an entry also holds `tags`, a fingerprint of the song's
tags (with its cover, for a cover problem), and matches by the audio hash and it; a file with
neither is matched by `size` and `sha256`, its whole file's (R20.24):

```json
{
  "format": 1,
  "entries": [
    {"kind": "cover-small", "about": "Lumen Drift/Glass Harbor",
     "changed": "2026-11-20T09:15:00Z"},
    {"kind": "tags-from-path", "about": "_Incoming/track07.mp3",
     "hash": "0c4e6b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b8d1f3a3f6a9c1e5b7d2f8a",
     "modified": 1795600000.0, "changed": "2026-11-21T10:00:00Z"}
  ]
}
```

A smart playlist's rule (`smart-rule.v1.schema.json`) is the JSON after `#MUSIKATA-RULE:`, on one
line of its playlist file (R8.9), which other players pass by as a comment. A condition is there
only when set, and every one there must hold: `rating` at least that many stars; `genre` and
`artist` (the song's, or its album's) that one, case aside; `years` from and to, both included,
`null` leaving an end open; `added` in the last that many days; `plays` at least that many, every
computer's added up (R7.9). `limit` keeps the first that many songs (none: every one) in its
`order`: `artist`, `title`, `rating`, `plays`, `played`, `added` or `year`, ties in the library's
artist order and then by path. Its shapes are read without failing: a number as text (`"4"`) or as
a whole fraction (`4.0`), `null` or empty text for none, years the other way round or a year
alone, an order in another case, `format` missing (read as 1); text that isn't JSON or an object,
or a condition, limit or order it can't use (a rating of 0 or 9, a bool, a fraction, another type,
an order it doesn't know), make the rule broken, and the playlist a plain list, kept as its file
has it until Edit rule saves a rule; a newer `format` is read for what it can and never written.
The fields it doesn't know are kept when it is written again:

```json
{"format": 1, "rating": 4, "genre": "Electronic", "years": [2015, null], "limit": 100,
 "order": "rating"}
```

A history entry, `history/<time>-<computer id>.json` (`history-entry.v1.schema.json`), the time
UTC to the millisecond (`20261125T204512000Z-b2c4….json`): what the save was (`action`, and
`description` in words for the list), the entry it undoes when it is an Undo (`undoes`, by file
name), and each file saved, by its path and audio hash, with the old value of each field that
changed (`fields`) and the value written (`new`, which Undo checks the file against, R4.9.1), its
old path when it moved (`from`), and, when the cover changed, its old cover by hash (`cover`,
`null` when it had none) and the new one's (`new_cover`). Moving a song's other copies to the
trash (R2.12) names each file moved (`trashed`, true: Undo can't take it out, R2.11), each deleted
for good by Review…'s Delete (`deleted`, true: nothing can bring it back) and, on the
copy kept, the plays it took from them on the computer that saved the entry (`plays_from`, each as
`plays.json` names a song), which Undo gives back; the Undo's own entry names those it gave back
(`plays_to`), which undoing it takes again. Text an ID3 tag held as Latin-1 that a save wrote as
Unicode (R4.10) is named in `latin1` (`["title", "artist"]`): its old value is those bytes, a
character each (A3.6), and Undo writes them as Latin-1 again:

```json
{
  "format": 1,
  "time": "2026-11-25T20:45:12Z",
  "computer": "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d",
  "action": "edit-tags",
  "description": "Year and Genre on 1 song",
  "files": [
    {"path": "Lumen Drift/Glass Harbor/04 Signal Fires.flac",
     "hash": "3f6a9c1e5b7d2f8a0c4e6b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b8d1f3a",
     "fields": {"year": null, "genre": ["Electronica"]},
     "new": {"year": 2019, "genre": ["Electronic"]},
     "cover": "5b7d9f0a2c4e6b8d1f3a3f6a9c1e5b7d2f8a0c4e6b1d3f5a7c9e2b4d6f8a1c3e",
     "new_cover": "9d2b4f6a8c1e3a5b7d9f2c4e6a8b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b"}
  ]
}
```

A save of album art (R5.3) adds to a song whose other pictures it removed each picture it had but
its front cover, with its type, MIME type and description and its bytes by hash (`pictures`), and
the hashes of those written (`new_pictures`, none when removed); and the `cover.jpg` it wrote
beside the songs is a file of the entry with its old bytes' hash (`image`, `null` when there was
none) and its new one's (`new_image`), as is a song's `.lrc` that a save of its lyrics wrote
(R17.5), whose lyrics in its tags are its field `lyrics`. Old pictures, images and lyrics are kept in
`history/images/` as old covers are.

The cluster, `.musikata/sync/cluster.json` (`sync-cluster.v1.schema.json`), holds the cluster's
records (A8.9) and what is worked out from them: the cluster's id (its founding's fingerprint) and
the library id; each member's id, display name, public key, the fingerprint of the key that
introduced it (`null` for the founder's) and its `order`, its default colour's place (A8.19); every
key a removal names; and every record, its kind, its fields and its signature, each signed over
A8.9's fixed layout, its time UTC to the millisecond. A copy that is out adds `notice`, the removal
its notice is about and whether it was closed (R20.12). The members and the keys removed are worked
out again from the records whenever it is read, never read back:

```json
{
  "format": 1,
  "cluster": "26dd92e3370d8c5488b42323ff5f5954f56e44a3fc755dc0ae50d7331b53de43",
  "library": "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f",
  "members": [
    {"computer": "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "name": "Desktop", "key": "8a88e3dd7409f195fd52db2d3cba5d72ca6709bf1d94121bf3748801b40f6f5c", "introducer": null, "order": 0},
    {"computer": "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c", "name": "Studio laptop", "key": "8139770ea87d175f56a35466c34c7ecccb8d8a91b4ee37a25df60f5b8fc9b394", "introducer": "34750f98bd59fcfc946da45aaabe933be154a4b5094e1c4abf42866505f3c97e", "order": 1}
  ],
  "removed": [],
  "records": [
    {"kind": "founding", "library": "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f", "computer": "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "key": "8a88e3dd7409f195fd52db2d3cba5d72ca6709bf1d94121bf3748801b40f6f5c", "name": "Desktop", "time": "2026-12-11T15:00:00.000Z", "signature": "3155cfe01eb50d3dbb5fb3ee9e9cd31f879866e6e73675e18668b097026efec827fad9d65208da879e175808fb27145700dfa12af89d79ff8a0b76ac3cd3ba04"},
    {"kind": "introduction", "cluster": "26dd92e3370d8c5488b42323ff5f5954f56e44a3fc755dc0ae50d7331b53de43", "computer": "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c", "key": "8139770ea87d175f56a35466c34c7ecccb8d8a91b4ee37a25df60f5b8fc9b394", "name": "Laptop", "replaces": "0000000000000000000000000000000000000000000000000000000000000000", "introducer": "34750f98bd59fcfc946da45aaabe933be154a4b5094e1c4abf42866505f3c97e", "time": "2026-12-11T15:01:00.000Z", "signature": "c242adc5bbd87ae0c88072902560052e81faf5edaa18197ffb193601beaadc03a5c0f70b5b4c78f85b69741078c26e7918d823373881d6644982a0da2b5cc501"},
    {"kind": "name", "cluster": "26dd92e3370d8c5488b42323ff5f5954f56e44a3fc755dc0ae50d7331b53de43", "signer": "6a3803d5f059902a1c6dafbc9ba4729212f7caac08634cc3ae76b27529f03827", "name": "Studio laptop", "time": "2026-12-11T15:02:00.000Z", "signature": "b5c9e70a2c11bdaacbf06dbc6cb7c9726127941ce38c33465191cc422d0f930907d017ad95e66c217e21ee10825c6048fc890283acc1ffefdbedca96b6f85a00"}
  ]
}
```

`sync-folders.json`, beside the key in the shared settings folder (`sync-folders.v1.schema.json`),
names for each cluster, by its id, the index (A2.9) of the one folder this computer pairs in it, so
a copy of that folder elsewhere on this computer isn't paired by the `cluster.json` it carries
(A8.9). Only this computer reads it:

```json
{
  "format": 1,
  "folders": {
    "26dd92e3370d8c5488b42323ff5f5954f56e44a3fc755dc0ae50d7331b53de43":
      "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
  }
}
```
