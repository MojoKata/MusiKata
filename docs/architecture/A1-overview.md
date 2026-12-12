# A1. Overview

A1.1. **The stack.**

| Layer | Choice | Why |
|---|---|---|
| Language | Python, the version in `packaging/versions.env` | One language for the app, its scripts and its tests; the Kata toolchain |
| GUI | PySide6, Qt Quick (QML), `Basic` controls style | Full control of the look (R6.2), smooth lists and animation, the GPU scene graph for the analyzer (A5) |
| Playback | MusiKata's own: PyAV (FFmpeg) decodes, NumPy applies gain and the equalizer, Qt Multimedia's `QAudioSink` plays | Gapless playback (R7.6) and the equalizer (R19) need the audio in MusiKata's hands; PyAV decodes every kind of R2.2 and can seek, which Qt's `QAudioDecoder` can't (A4) |
| Tags | Mutagen | Pure Python, reads and writes every kind of R2.2, keeps frames it doesn't know (A3) |
| Library | SQLite, through Python's `sqlite3` | In Python already; FTS5 for search (A2) |
| Numbers | NumPy | The FFTs and peak reductions of A5, fast enough without native code of our own |

A1.2. **Two packages,** as in the rest of the Kata suite:

- `musikata_core`: everything that doesn't draw: the database, the scanner, tags, path patterns,
  art, playlists, organizing, the change history, the root's own files (A2.8), decoding and the
  audio chain (A4), waveform and spectrum arithmetic. It imports
  `PySide6.QtCore` at most (for signals and the file watcher), never `QtGui`, `QtQuick` or
  `QtMultimedia`, so its tests run without a display and its logic can be used from scripts.
- `musikata`: the app: QML, the models the QML lists bind to, the bridge objects (`Backend`,
  `Player`, `Library`) exposed to QML, playback, the system integrations of A4.5, and the tour
  (A1.6).

A1.3. **Threads and processes.** The GUI thread only draws and answers clicks.

- **Worker processes** do the Python work that keeps a core busy: the scan's tag reads and audio
  hashes (A2.2) and decoding for waveforms (A5.1). Python runs one thread's Python code at a time,
  so on threads this work would gain no speed and would make the GUI thread wait behind it for every
  row a list draws. A `ProcessPoolExecutor` of one process fewer than the cores, started when first
  needed with `spawn` (forking a process whose Qt threads are running is unsafe), runs
  `musikata_core` code that imports no Qt and sends plain data back. Each process lowers its own
  priority as it starts: `nice` and the idle I/O class (`ioprio_set`) on Linux,
  `PROCESS_MODE_BACKGROUND_BEGIN` on Windows, `PRIO_DARWIN_BG` on macOS, so a first scan never slows
  the window or the sound. They are MusiKata's own children and end with it; there is no service
  (R1.3). The frozen builds call `multiprocessing.freeze_support()`.
- **A thread pool** (`QThreadPool`) does the work that waits on the disk or the network: safe writes
  (A3.4), moving files (R12), mosaics (A2.7), lookups (A7), and passing the processes' results on.
  Each job reports progress and results through Qt signals queued to the GUI thread.
- **The database** has one writer connection, owned by a single writer thread, and read connections
  per thread (WAL mode), so a long write never stalls a list scrolling.
- **Playback** has a thread of its own (A4.1), which decodes a few seconds ahead of the sound
  device, so nothing else running can make the sound stop.
- **Garbage is collected on the GUI thread only.** Python's cyclic collector starts on whichever
  thread allocates when a collection is due, and what it frees is destroyed there: a QObject made
  in Python (a closed window's bridges and models, a watcher's socket notifier) destroyed on a
  scan's thread while the GUI thread delivers it an event crashes MusiKata. So no thread but the
  GUI thread starts a collection: MusiKata turns Python's own off as it starts, before any thread
  does, and a timer on the GUI thread collects instead (`musikata.garbage`): every second, the
  youngest generation when the counts say a collection is due and the older ones as theirs do, the
  whole heap at most every ten minutes, and whenever a window closes. And a closed window's
  objects aren't left for a collection: at its close they are deleted, on the GUI thread, and
  nothing holds them in a reference cycle.

A1.4. **From a file to the screen and back.**

```
 music root ──scan/watch──▶ scanner ──▶ Mutagen read ──▶ musikata.db ──▶ list models ──▶ QML views
     ▲                                                     │  ▲
     │                                                     │  └── change history (old values)
     └──── safe write (A3.4) ◀── Mutagen write ◀── edit (panel, R3, R5, R9, R10, R12)
```

A write goes to the file first; the index is updated from the file afterwards, by the same path
a scan takes. The database is never ahead of the files, so it can always be rebuilt from them
(R1.5.1).

A1.5. **List models.** The Songs view of a 50,000-song library is a `QAbstractListModel` that
pages rows from SQLite as they scroll into view; QML never holds the whole library. Sorting and
filtering are SQL, not proxy models. A list whose rows are grouped under headings (the queue's
groups, R11.4.3; an album's discs, R2.6.3) has each row say which heading it is under and whether
it is the first; where the heading held at the list's top goes is asked of the model from the row
at the top and the rows' heights (`musikata.listgroups`), as a view makes delegates only for the
rows in sight and can't measure a group from them.

A1.6. **The tour.** `--tour DIR` drives the real app through every screen of the mockups on a demo
library and saves `DIR/<screen>.png`, offscreen, as AppKata's does. It is how the screenshots are
made and how layout regressions are caught: each screen's visible text is checked against the box
it is drawn in, and each icon against what clips it, as Qt Quick's software renderer draws it
(offscreen, it clips no Shape: an icon is drawn into a layer of its own there, which is clipped).

A1.7. **Decisions.**

A1.7.1. **QML over Qt Widgets.** Widgets would give native-looking tables for free, but the look of
R6.2 (cards, tinted backgrounds, the waveform seek bar, smooth drag feedback) is far easier in QML,
and the analyzer needs the scene graph anyway. The cost, writing a table with resizable sortable
columns in QML, is paid once.

A1.7.2. **Files first.** Keeping ratings and playlists in the files (Principle 1) costs writes on
every star clicked and a parser for M3U. It buys a library that survives MusiKata, works with
other players, and needs no backup of its own.

A1.7.3. **No plugin system; online services only when asked.** Plugins would widen what has to be
tested and trusted for features nobody has asked for. The online services of R16 are four, named,
free and open, each used only when the user asks (A7), so MusiKata stays whole without them.

A1.7.4. **Our own audio pipeline.** Qt's media player is simple to use but opens each file on its
own, so it leaves a gap between songs and offers no way to filter the sound. Taking decoding, gain,
the equalizer and the hand-over to the device into MusiKata (A4) costs what Qt did for free:
seeking, buffering and devices that come and go are MusiKata's to write and test. It buys gapless
playback, the equalizer, the analyzer's audio without a second tap, and the ground for crossfade
([#4](https://github.com/MojoKata/MusiKata/issues/4)) and computing loudness
([#2](https://github.com/MojoKata/MusiKata/issues/2)).

A1.8. **One window, two modes.** MusiKata has one top-level `Window` (R15.1). The mini player is
a mode of it: Main.qml holds the full-size content and the mini player's (MiniPlayer.qml) side by
side, one shown at a time, so the mini player binds to the same `Player` and models as full size
and nothing is copied between them; each layout is a QML component loaded into it. A switch
changes what the window is rather than opening another: its flags (frameless,
`Qt.FramelessWindowHint`, as the mini player; the full-size window's own of R6.4 otherwise, with
`Qt.WindowStaysOnTopHint` while that mode's own On top is on, the mini player's on by default
and full size's off, which Wayland compositors may ignore, R15.2), its size limits and its place, each mode keeping its own (`musikata.miniplayer`).
Each mode's All spaces (R15.2), which Qt has no flag for, is set on the system's window
(`musikata.allspaces`): on macOS the NSWindow's collection behaviour "can join all spaces", through
the Objective-C runtime with ctypes; on Linux under X11 `_NET_WM_STATE_STICKY` and `_NET_WM_DESKTOP`
= all, asked of the window manager through Qt's own xcb connection. It is asked again after each
change of the window's flags, which can make the system's window anew, and as the window shows.
Windows and Wayland give an app no way to do it, so there it is neither offered nor asked; which
platform it is comes from the name Qt gives it (`QGuiApplication.platformName`). A second
window would have shown two windows to the system (the taskbar, the window switcher, the media
controls' Raise) and needed the main one hidden and brought back; one window keeps MusiKata one
thing to close, find and raise. The window is see-through where nothing is drawn, so the mini
player's rounded card can carry its own shadow; full size, its content's ground fills it. Every
change of the window's flags, limits and place is made with the GIL let go (`musikata.windows`,
A1.3): a change of flags can have the system draw the window anew, which waits on Qt Quick's render
thread. As the mini player it is moved and resized with `startSystemMove()` and
`startSystemResize()`, which work on Wayland as well as X11, Windows and macOS. Its visuals reuse
the items of A5.3 at a smaller size.

A1.9. **Modules.** Each module of the two packages, its subject and its area (`scripts/areas.py`),
by which coverage is floored, mutation runs are planned and a review is cut into steps
(`docs/process/testing.md`, `docs/REVIEW.md`). A module is a file (`tags.py`) or a package of
them (`audio/`). A new module is a row here in the same change, and `tests/test_areas.py` fails
on a module this table doesn't name, or one whose area isn't the table's.

| Module | Area | What it holds |
|---|---|---|
| `musikata_core.db` | library | The index: its schema, migrations, the writer thread and read connections, each with search's folding as `musikata_fold` (A2.1, A1.3, A2.5) |
| `musikata_core.scanner` | library | Walking the root, comparing, reading in batches, moves by audio hash (A2.2, A2.3); Ignore this folder's `.musikataignore` written and its songs taken out of the index (R2.11.1); whether a root is empty by the scan's skip rules, a plain function over its listing (R20.11, A8.8) |
| `musikata_core.misnamed` | library | Files whose first bytes are another kind than their extension says (R2.3, R2.8's Wrong extension): the kind found against the kind named, the extension each kind is renamed to, the plan of a rename with the names taken, and the background look at the songs an index had before it kept the kind found |
| `musikata_core.unreadable` | library | Why a file couldn't be read, in words: a failed read's cause from its error and its first bytes, and the plain sentence Needs attention shows over the exact error (R2.8) |
| `musikata_core.albums` | library | Albums, compilations and artists, kept by the scan (R2.5, A2.1) |
| `musikata_core.sortnames` | library | Sort names: sort tags, articles, case, punctuation and numbers (R2.13) |
| `musikata_core.watch` | library | Watching the root, and rescanning on focus where it can't (A2.4) |
| `musikata_core.inotify` | library | Watching folders with Linux's inotify, a file rewritten in place included (A2.4) |
| `musikata_core.search` | library | FTS5 queries, `field:` terms and a field's whole value, `=` folded and `==` exact (A2.5, R2.7), and the values in use the Edit tags panel suggests (R4.6) |
| `musikata_core.folders` | library | The folder table and the mosaics' sources (A2.7, R2.9, R5.8) |
| `musikata_core.attention` | library | Needs attention's groups (A2.6, R2.8): the queries over what the scan keeps for them, names with case and spacing set aside, an album's songs that differ, covers' sizes, the `.cue` sheet of an album in one file, Ignore's match, and the plan of a merge of an artist's or an album's names |
| `musikata_core.problems` | library | A song's problems and suggestions (R2.8.1, R2.8.2): each kind's level, the songs each Needs attention entry is about (a group problem's, those off its most used value, with the value each has), the survey of every song after a scan, and each folder's problems beneath it (R2.9.5) |
| `musikata_core.headings` | library | Needs attention's page (R2.8): each problem a heading with the songs it is about (a name's one song a spelling first), the first few before "…and N more", the chips and their counts, the count of problems and of their songs, and the entries dismissed under Ignored |
| `musikata_core.duplicates` | library | Exact and likely copies, and the best copy (R2.12): the key likely copies share, the groups found through the index's indexes, the copy proposed to keep and why, the ranking and why each copy ranks where it does, each copy's choice in Review… (kept, to the trash or deleted, at most one) and the copy kept that takes the plays, and the plan of what Clean up gives the kept one and when it asks first |
| `musikata_core.rootfiles` | library | The root's own files: plays, dismissals, merged and matched, and what naming and matching songs takes for every one of them, `ratings.json` included (A2.8, A2.10) |
| `musikata_core.ratings` | library | Ratings where they are kept: into the files or the root's `ratings.json`, read, merged and written, the rating each song shows worked out in the index, and a save's writer that puts each rating where it goes (R10, A2.8, A2.10) |
| `musikata_core.roots` | library | A root's id and finding its index; removing old ones (A2.9); an empty root taking the library id pairing gives it, its index and caches moving with it (R20.11, A2.10) |
| `musikata_core.nowplaying` | library | What's playing kept across restarts: `now-playing.json` read, matched to the index and written on its rhythm (R1.8, R7.2, A2.8, A2.10) |
| `musikata_core.settings` | library | The two `settings.json`, their defaults and the split (R13, R13.9, A2.10) |
| `musikata_core.workers` | library | The worker processes, at low priority (A1.3) |
| `musikata_core.clock` | library | The clock every timed piece is given (`docs/process/coding.md`) |
| `musikata_core.tags` | tags | The field mapping, reading and writing, the safe write: `fields`, `parse` and `read` (reading), `compose` and `write` (writing), `safe` (the safe write), `batch` (a save of many files), `edit` (what the Edit tags panel shows for a set of songs and the save its edits make), `tools` (the panel's bulk tools: what each would make of the songs, R4.5), `case` (Tidy case, R3.6.1); the MusicBrainz ids Look up tags writes, in Picard's frames, among the fields (`fields.MusicBrainzIds`, R16.9) (A3.1, A3.2, A3.4, R4) |
| `musikata_core.encodings` | tags | Scoring and fixing text in the wrong encoding (A3.6, R4.10): Latin-1 text read under each candidate and scored by the scripts and alphabets of its words, the song flagged when another reads far better, the readings ranked, and the plan of a fix for a song or its album |
| `musikata_core.art` | tags | Finding, embedding and saving covers (R5): what an image is from its bytes, the covers the Album art dialog lists, what saving writes, and cover.jpg written with the older one to the trash |
| `musikata_core.genres` | tags | Genres (R9): a genre's tile, the names that look like one genre (case, accents, spacing and punctuation aside, and the user's own), renaming and merging as plans the preview shows, the built-in genre list |
| `musikata_core.lyrics` | tags | LRC, and lyrics in files and tags (R17, A7.6): LRC read in every shape it is written in, an `.lrc`'s bytes in any encoding, the lyrics a song shows (its `.lrc`, else its tags), the line sung at a time, and what saving writes where R13.11 says; below `tags`, which reads and writes a song's lyrics through it |
| `musikata_core.patterns` | files | Path patterns, both ways (A3.3, R3, R12.1) |
| `musikata_core.playlists` | files | M3U and M3U8 (R8): read in every shape R8.1.2 names and written as R8.1 says, where an entry is, the index's playlists kept by the scan, Find's matching, Export's plan and its copies, the store that makes MusiKata's changes (a smart playlist's made, its rule edited and its songs refilled, changes by hand refused) and points playlists at files moved |
| `musikata_core.smart` | files | Smart playlists (R8.9): the rule, its `#MUSIKATA-RULE:` text read in every shape and written (A2.10), its songs' query over the index, whether its file must be written again and the pace of it, and the keeper that keeps every one current |
| `musikata_core.organize` | files | Moving and renaming files (R12): Organize files' plan of the moves under the layout, its conflicts, the files beside the songs and the folders left empty; the move, a batch's writer; what follows it in the index, the playlists and the folders; files from outside the root read and brought in (R12.5); the plan made once and checked over, a checkbox recounting only what it touches (`Checking`); a `.cue` sheet's FILE lines following the files it names; Needs attention's dismissals about an album's folder following it; and removing songs to the trash: what goes (a folder whole, the files beside an album's songs with them) and the trash as a batch's writer (R2.11); and deleting a file for good, Review…'s Delete alone, with the trasher's guards (R2.12) |
| `musikata_core.history` | files | The change history and Undo (A3.5, R4.9) |
| `musikata_core.audio` | playback | `decode`, `join`, `seam`, `gain`, `eq` (the filter, its crossfades and the limiter), `presets` (the equalizer's presets: the built-in ones, a kind changed, Equalizer APO's text, by genre), `queue`, `sleep`, `stream`, `played` (when a song counts as played, R7.9) (A4, R7, R19) |
| `musikata_core.analysis` | analysis | `peaks` (a waveform's peak pairs, a view's bars, the blob kept) and `waveform` (a song worked out a part at a time on the worker processes, and kept by its audio hash) (A5.1); `spectrum` (A5.2); `landscape` (the 3D analyzer's slices kept, projected in perspective, coloured and made one triangle strip) (A5.3); `radial` (the radial analyzers' ring sized from the window, the rays, the curve through their tips and the glows, the loudness followed, each kind's ring and radial ripple's bass onsets, made one set of triangles, R11.5, A5.7); `cymatic` (Cymatic's and Radial cymatic's sand: the pitch classes and the figure they pick, or the cycle of figures with Cycle pattern, the plate's modes and fields, rimless or in a disc, the sand shaken on them frame by frame, its grains made triangles or put into pixels, R11.6 to R11.6.5, R15.3, A5.8) |
| `musikata_core.online` | online | `http` (the one client: the gate of R16.2, each host's pace, the retries after a 503 or 429, Cancel, R16.7's failures, reading a service's JSON in its shapes), `cache` (answers kept 30 days in the `lookup` table and the cache folder, its size and Clear lookup cache, A7.7), a module per service turning a request into a URL and an answer into plain data: `musicbrainz`, `coverart`, `lrclib`, `acoustid` (A7); `match` (a release scored against an album's songs, its quality in a word and its detail, A7.4) and `covers` (Find online…'s and Find covers online's steps: the releases found and scored, a release's front cover, an album's best cover at full size, R16.2's question and what is sent, R16.4, A7.5), `lyrics` (Find online…'s and Find lyrics' steps: LRCLIB's `get`, then its `search`, the versions found listed timed first, an instrumental saved as a mark, R17.4, A7.6); `tagging` (Look up tags' steps: a release's fields mapped onto an album's songs as Picard maps them, each song paired with its track, the preview's plan under R16.5.1's options, the MusicBrainz ids written beside, R16.5, R16.9, A7.4); `fingerprint` (Chromaprint's fpcalc found beside the packages, in the checkout's `build/` or on the PATH, run on a file's first 120 seconds with a timeout and Cancel, its answer read in its shapes, A7.3) and `identify` (Identify by sound's steps: each file fingerprinted, looked up on AcoustID, the recording and its release chosen and fetched from MusicBrainz, mapped as Look up tags maps a release, the preview's plan with how sure each match is, R16.6) |
| `musikata_core.update` | online | Checking for, fetching and checking a release (R1.9): GitHub asked for MusiKata's latest release through the one client, never a lookup of R16.2's; its answer read in its shapes, its version ordered as PEP 440 orders versions, a draft or a prerelease never offered; this computer's build chosen, streamed with its progress and Cancel, checked against its `.sha256` and, the AppImage's, its signature by the system's gpgv against the release key the build carries; the AppImage replaced in one rename, and what starts once MusiKata has closed; when the weekly check is due (R13.10) |
| `musikata_core.sync` | sync | Sync (R20, A8), a mechanism a module (A8.2): `keys` (each computer's Ed25519 key pair, its fingerprint, signing and checking after each kind's context, the private key's PKCS#8 PEM bytes, and the X.509 certificate MusiKata writes for TLS, the same bytes for one key; a peer's certificate read only as far as its key, A8.4) and `wire` (a connection's frames read from bytes in any chunking and written, their limits, and the session's kinds of message read from what another computer sent, A8.6) and `session` (one connection's steps as a state machine fed bytes and a clock: hello both ways, versions, the caller's proof, who the other is against the cluster, what an unpaired caller is told, the clocks, the heartbeat, A8.6) and `peers` (each copy's state and the port's as a state machine fed the edge's events and a clock, giving the actions to take: Online or last seen, the tries and their waits, two connections to one copy, sleeps and network changes, clocks off, a newer log format, a new key, never reached; and the texts of the Sync page's lines, A8.6) and `firewall` (the firewall help's text and commands to copy from the platform, the firewalls `systemctl is-active` found and the port, A8.7) and `lan` (the local addresses of the default route's interfaces the announcement carries, the default route from each system's answer, and whether the system calls the network Public, A8.5) and `cluster` (the founding, introductions, removals and names, each signed over its fixed binary layout and checked; who is in as a function of the set of records held, in A8.9's three steps; the records passed between copies, a newcomer's vouching records and a removed computer's proof; `cluster.json`'s content as plain data, A8.9) and `log` (the sync log's entries, their canonical bytes and fingerprints, each log identity's chain of them, what a copy holds, what it sends for another's `have` and the window that paces it, forks, entries of a newer format held while the cluster's records in them apply, the drop rule, too far behind, entries marked ahead, and an entry past a message streamed in data frames and checked by its fingerprint, A8.10) and `pairing` (commit then reveal and the three words from EFF's short word list #1, kept beside it as data; each side's steps as a state machine behind the session's `Pairing`, from the names to the records kept; the outcome table as a plain function of the two sides' facts; this computer's requests: busy, Cancel's 30 minutes, the minute, crossing pairings; what Find computers lists and where Pair again calls; the texts of the pairing panel and the request, A8.8) and `room` (the room rule's floor, the lesser of 10 % of the disk and 5 GB, whether a size fits above it and the "212 GB needed, 180 GB free" text, A8.16) and `merge` (what every copy's library becomes from a set of entries, the same in any order or with any twice: before and after through `seen`, latest by time then log identity, each field's values kept while none replaced them after seeing them and the latest landed, moves, two files at one path and the rename after the entry's name under the strictest rule, the plain name coming back, a trash against a change that keeps the song, a song found by path then hash, the values kept beside the files, a playlist's whole list and a list written over a file's lines, entries marked ahead, and what lost as conflicts, A8.11) and `listings` (the listings as data, grouped from the merge's conflicts, the same entries over several songs one listing, each id from its field, key and entries; what is kept as entries are dropped; `listings.json`'s content, A8.11); and the edges: `store` (this computer's key file in the shared settings folder, made, mended or refused in each state it is found in, the certificate's short-lived file TLS loads, and sync's JSON files in `.musikata/sync/` read in their shapes and written whole, `cluster.json` among them, the folder this computer pairs each cluster in (`sync-folders.json`), a key put out set aside for a new one, `listings.json` read in its shapes and never written over a newer or unreadable one, and the log's files: each entry written once as it came, the marks beside them, an entry past a message's waiting file, read in their shapes, A8.4, A8.9, A8.10, A2.8) and `net` (the port, TLS 1.3 both ways, each connection fed to its session and its replies capped, at most 8 unproved connections (a pairing's counted, never closed for room), the calls to pair and the listener's pairings, the mDNS announcement and browsing through python-zeroconf, A8.5, A8.6) and `engine` (the sync thread and its asyncio loop, the key, `peers`, `net` and the firewall's question joined, the app's settings in and a state out after each change; the music folder's `cluster.json` loaded and kept after each change, pairing's panel and requests, the facts gathered, unpairing, the deliveries and the notice, with the plain functions it decides by, A8.8, A8.9, A8.19) |
| `musikata.app` | app | Starting, one MusiKata at a time, opening files (R1.6, R1.7); the window and its views released while the music plays on, and made again over the same bridges, and what runs beside it while Keep running when no window is open is on (`Shell.release_window`, `beside`, R20.8) |
| `musikata.instance` | app | One MusiKata at a time (R1.6): the local socket, one per user and data folder, a second start hands its arguments over and exits, and the running MusiKata shows its window, made again when it was released (R20.8); the message both ways as plain functions |
| `musikata.tray` | app | Keep running when no window is open (R20.8, R1.8, A8.19): when the tray or menu bar icon shows, its menu (Open, Play / Pause, Pause sync / Resume, Quit) and tooltip (the song playing, else the music folder), a click on it, what closing the window does, and whether a start at login opens to the icon, as plain functions; the bridge Tray.qml binds Qt Labs Platform's icon to, in a QML engine of its own; and `Running`, the switch, the last window closed and Open together |
| `musikata.sync` | app | Sync, the app's side (A8.19, R20.1, R20.3 to R20.7, R20.12, R13.12): the Sync page's and the card's words and states as plain functions of the engine's State and the settings; what a name, a port and an address typed may be; and the bridge SyncPage.qml and the card's sync icon bind to, which makes the engine the first time sync is on with a music folder open, keeps the page's fields in the shared settings, takes each State from the sync thread onto the GUI thread, keeps sync off on a root that can't be written, and passes QNetworkInformation's changes on |
| `musikata.login` | app | Start at login (R20.8, A8.19): the command (an AppImage, a frozen build, Python from source) with `--background`, and the item per platform as plain functions (Linux's XDG autostart file and its Exec's quoting, Windows' per-user Run value, macOS's LaunchAgent); the files and the registry as a thin edge; what is registered read at each start, and written anew when it starts another MusiKata |
| `musikata.applog` | app | The App log (R14): its file in the log folder of R1.5, turned over at 2 MB, each line's time and level, stderr's lines, the exceptions nothing caught, and ⋮ › Show app log, the file selected in the system's file manager |
| `musikata.bridges` | app | `Backend`, `Player` and `Library`, as QML sees them (A1.2) |
| `musikata.models` | app | The list models (A1.5) |
| `musikata.garbage` | app | Garbage collected on the GUI thread only: when to collect what, from the counts and the time, and the timer that asks (A1.3) |
| `musikata.updates` | app | Updates in the running app (R1.9, R13.10, R6.6): ⋮ › Check for updates… and the weekly check at start, the dialog (up to date, or the newer version with its notes made safe rich text), Update's download with its progress and Cancel, its failures in plain words with the release's page, when GitHub answered kept in the shared settings, and what starts once MusiKata has closed (`Then`) |
| `musikata.about` | app | ⋮ › About MusiKata and Quit MusiKata (R6.6): the dialog's facts (the version, the licence, the project's page, the release key's fingerprint from the key the build carries, the third-party notices' file each build carries, opened in the system's viewer), and quitting from the event loop, Ctrl+Q / Cmd+Q in both windows |
| `musikata.windows` | app | MusiKata quit, and a window hidden, closed, shown, moved and resized, given its size limits or its flags, from Python without the GIL held while Qt waits on Qt Quick's render thread: quitting queued to the event loop, the rest through `QMetaObject.invokeMethod`, the flags through the QML window's own function (A1.3) |
| `musikata.preferences` | app | The Settings dialog (R13): opened from Ctrl+, and ⋮ › Settings…, its groups and their rows, which settings file each is in (R13.9), each change in effect at once and kept in the root's or the shared settings.json on the keeping thread; ⋮ › Theme and the theme shown (R6.2, R6.6); General first, the music folder's rows then Keep running when no window is open and Start at login (R13.2); on the first start's window its shared groups and General's two switches, the music folder's waiting for one (R13.1) |
| `musikata.navigation` | app | Back and Forward (R6.11, A1.10): the window's one history of the places opened in it, a search one step, Now Playing one over the place under it, the last 50 kept; how each place was left (its scroll, current row and selections) and given back; the mouse's Back and Forward buttons and the trackpad's swipe from a filter on the window, and the keys' names on each platform |
| `musikata.selection` | app | A song list's selection, by song id, with its anchor and current row: clicks and keys as the lists take them, without Qt (R2.6, R7.1); and Needs attention's, a song listed under two headings selected under both (R2.8) |
| `musikata.picks` | app | Albums', Artists' and Genres' selection, by album or artist id or genre name, as Folders': a click, Ctrl-click, Shift-click, the checkbox, the arrows across a grid, Ctrl+A and Esc; a double click or Enter opens, and a click does with Open on double-click off; the songs the selection stands for, which its bar plays and adds to a playlist (R6.12.2) |
| `musikata.firstrun` | app | The first start: the root dropped, chosen or the platform's music folder (R2.1, X01-first-run), then its last step, pairing over the root's Sync bridge, and when it ends (R20.10, X10-first-run-pair) |
| `musikata.folders` | app | The Folders view: its model, the open folder, the selection, the strip heading a folder that holds songs, and what a song's tile shows (R2.9, A2.7, #148) |
| `musikata.covers` | app | Covers' thumbnails, folders' mosaics and a song's own embedded cover (Folders' song tiles, #148), made off the GUI thread and cached, as QML loads them (R5.1, R5.8, A2.1, A2.7), with their corners rounded for the mini player (R15.2), and how an image is decoded off the GUI thread (`decoded`, which the Album art dialog uses too), Qt's image threads started on the GUI thread (`start_image_threads`) |
| `musikata.player` | app | The playback thread and the sound device, its sinks made on the GUI thread (A4.1, A4.6) |
| `musikata.nowplaying` | app | The now-playing bar's words and Up next's list (R6.5, R7.2) |
| `musikata.listgroups` | app | A list's rows in groups under headings, each held at the list's top as it scrolls within the room its group takes, by the rows' own heights: the queue's three groups (R11.4.3) and an album's discs, "Disc 1 of 2", on its page and in Folders' List (R2.6.3); the plain functions every such list's model asks, and PinnedHeading.qml and Heading.qml the one look and placing they share |
| `musikata.waveforms` | app | Waveforms in the running app: the shown song's and the next one's, found in the index or worked out on the worker processes off the GUI thread, a flat line filling in as the parts come, kept once whole (R11.1.1, A5.1) |
| `musikata.waveitem` | app | The waveform's Qt Quick item: its bars as scene-graph geometry, the played part in the gradient, painted into an image where Qt Quick renders in software (R11.1, A5.3) |
| `musikata.analyzeritem` | app | The 3D analyzer's Qt Quick item: the landscape of the last seconds' spectra from the analyzer's ring as one scene-graph geometry node (one painted image node where Qt Quick renders in software), its frame rate (up to 60, 30 when frames come late), and when it draws and wants samples, the last shared with the radial analyzers (`Paced`) (R11.3 to R11.3.2, R11.5.3, A5.3, A5.5) |
| `musikata.radialitem` | app | The radial analyzers' Qt Quick item, in Now Playing and the mini player's four radial layouts: the spectrum round a ring of its kind (breath, wave, scope or ripple), the ring a fifth of its window's shorter side across or the size given (the mini player's), as one scene-graph geometry node (one painted image node where Qt Quick renders in software), drawn and stopped as the 3D analyzer is (R11.5 to R11.5.3, A5.3, A5.7) |
| `musikata.cymaticitem` | app | Cymatic's Qt Quick item, in Now Playing and the mini player's Radial cymatic: the sand on a rimless plate 3/8 of its window's shorter side in radius, its grains from the window's area at the sand chosen, or on the mini player's disc, its figures taking turns with Cycle pattern, as one scene-graph geometry node (one image node where Qt Quick renders in software, its grains put into the image's pixels), drawn and stopped as the 3D analyzer is (R11.6 to R11.6.5, R15.3, A5.3, A5.8) |
| `musikata.spectrumitem` | app | The cover's spectrum's Qt Quick item: 32 translucent bars over Now Playing's cover (and the mini player's ten, in the gradient, R15.3; over its Cover and the covers of what's playing, black or white over a halo, stubs while paused, R2.6.1) from the analyzer's ring, 30 frames a second on the GUI thread, as scene-graph geometry (rectangle nodes where Qt Quick renders in software), and when it draws and wants samples (R11.4.3, A5.2, A5.5, A5.6) |
| `musikata.nowplayingview` | app | Now Playing over the window: opened and closed, its visualization picked from the picker's seven, by name in alphabetical order, or the picker cleared, and kept, what it says of the song playing, its chips, Up next and the waveform's minute marks, what the gear says (a radial analyzer's only its bands, Cymatic's only its sand) and Cymatic's sand, Cycle pattern and cycle's seconds kept, the ring a radial analyzer draws, and when the 3D analyzer's, a radial one's or Cymatic's controls rest (R11.4, R11.4.2, R11.4.5, R11.5.3, R11.6.3, R11.6.5) |
| `musikata.resting` | app | Controls that rest, as a video player's: shown on a mouse move over the window or a key press (a modifier alone not) and for a moment when the song changes, only while the window is active, at rest 2 seconds after the mouse stops unless a control, a panel or a menu holds them, at rest at once as the pointer leaves the window or another becomes active, and their fades; the mini player's Cover and Analyzer and Now Playing's 3D and radial analyzers each have one (R15.4, R11.4.2) |
| `musikata.allspaces` | app | The window on every space or desktop (R15.2, A1.8): the NSWindow's collection behaviour on macOS, `_NET_WM_STATE_STICKY` and `_NET_WM_DESKTOP` on Linux under X11, nothing elsewhere |
| `musikata.miniplayer` | app | The window's two modes and the mini player (R15, A1.8): the switch to the mini player and back, Ctrl+F6's steps, the window's flags, limits and place in each mode, the full-size place and maximized, the mini player's twelve layouts, in its menu's order, and their places and limits, the strip that moves it, snapping to a screen's edges and coming back onto one, each mode's own pin (On top and All spaces, the click's four states, its tooltip, where All spaces can be set), all kept, and the mode MusiKata opens in; what stirs Cover's and Analyzer's rest (musikata.resting); what it says of the song and the next one, the wheel's volume, its menu, and whether it is exposed (R15.1 to R15.5) |
| `musikata.discitem` | app | The mini player's Disc: the progress ring and the spectrum's rays round the cover as one scene-graph geometry node (one painted image node where Qt Quick renders in software), their geometry plain functions, and where on the ring a press seeks (R15.3, A5.3) |
| `musikata.lyrics` | app | Lyrics in the running app: Now Playing's Lyrics switch, kept; the lyrics of the song shown read off the GUI thread, the line sung followed and a line clicked seeking there; Edit… and Add… saved where the root's setting says through the batch and the change history, and Find online… opening its dialog (R17.1 to R17.5) |
| `musikata.lyricsonline` | app | Lyrics found online in the running app: Find online… on the song shown, LRCLIB's versions listed timed first and the chosen one saved as Edit… saves; an album's Find lyrics, its songs without lyrics looked up one after another on a thread of its own, a row each with what was found and a checkbox, progress and Cancel, the checked ones saved as one entry in the change history; R16.2's question first while lookups are off (R17.4) |
| `musikata.sleeptimer` | app | The sleep timer in the running app: its choices in ⋮, the mini player's menu and the bar's moon, the one running checked, the moon's time left, Custom…'s sheet and its minutes, the fade told to the Player as a gain after the volume, the song or album's end found in the queue, and the pause at the end; never kept (R7.10) |
| `musikata.equalizer` | app | The Equalizer panel in the running app: opened from Now Playing's Equalizer button and ⋮ › Equalizer…, the preset playing and why, its actions (New preset, Duplicate, Save as new…, Update, Rename…, Delete), the graph's handles and the selected band's fields, the graphic sliders, the level held down, Choose by genre and its table, a kind changed after asking, Import… and Export…'s files on its own thread (R19.2 to R19.4, R19.6, R19.7) |
| `musikata.curveitem` | app | The equalizer's curve as a Qt Quick item: the preset's response in the gradient over its shade, and the selected band's or the ten sliders' dashed, painted as one image on the GUI thread and shown by one image node (R19.2, R19.6) |
| `musikata.tints` | app | The cover's colour: its dominant colour picked from its thumbnail off the GUI thread, the tint the large views and Folders' Cards draw from it, and the shade, black or white, of the spectrum's bars over it, each kept beside the thumbnail in the cover cache (R6.2.2, R2.6.1) |
| `musikata.playingcovers` | app | The cover of what's playing in the library's lists: how its bars and progress line sit on a cover of a side, scaled from the mini player's Cover, and Reduce motion's leaving it only the line; the window's one spectrum item lent to the cover shown (CoverBars.qml, R2.6.1, A5.6) |
| `musikata.scrolling` | app | Smooth scrolling by the wheel: a notch's move of where a view is going, a run of quick notches going further, a glide's place at a time, a touchpad's pixels at once, Reduce motion's moves at once, and the switch, as plain functions on a clock's time; the bridge SmoothWheel.qml asks for each wheel event and frame (R6.13, R18.5) |
| `musikata.edittags` | app | The Edit tags panel in the running app: what it edits and follows, its fields, suggestions, saving through the batch with progress, Cancel and Retry, and one song's file (R4.2 to R4.4, R4.6 to R4.8) |
| `musikata.albumart` | app | The Album art dialog in the running app: the album's art read, images decoded, converted and shrunk with Qt, dropped, chosen and pasted, Find online… (the album looked up on its own thread, the covers found added as they come, the chosen one fetched at full size, R16.4), saving through the batch with progress, Cancel and Retry, and Save cover (R5.2 to R5.5) |
| `musikata.coversonline` | app | Find covers online in the running app: Needs attention's albums with no cover or a small one looked up one after another on a thread of its own, a row each with its current cover, the best found, its size, release and match, and a checkbox on for a clear match; progress and Cancel; R16.2's question first while lookups are off; Save through the batch as one entry in the change history (R16.4.1, R5.3) |
| `musikata.bulktools` | app | The Edit tags panel's bulk tools: the ⋯ menu, and a tool's dialog with its options and its preview, saved through the panel (R4.5) |
| `musikata.attention` | app | Needs attention's page in the running app: its chips, its headings and their songs, found off the GUI thread and made a row at a time, the selection and the actions its bar offers, each heading's fixes (Edit tags, Album art, Merge, Review…, Fix encoding…, Show in folder), Ignore and Restore kept in `ignored.json` and watched; the Merge of an artist's or an album's names through the preview, the batch and the change history (R2.8) |
| `musikata.problems` | app | The marks and the Problems panel in the running app: a song's mark and a folder's dot looked up in Needs attention's survey, their tooltips, the panel docked beside Edit tags following the view's selection, its cards with the copies and a group's values (the song's own first), the fixes Needs attention opens, Ignore, a copy's link to Folders and a value's to Songs (R2.8.1, R2.8.2, R2.9.5) |
| `musikata.duplicates` | app | The same song more than once in the running app: what a group of copies and its rows say, Review…'s dialog (its rows' ▶, folder links, pills, why, Trash and Delete, its footer, Ignore and Clean up), and Clean up, asked first when a copy is deleted or none is kept, the files to the system's trash or deleted for good, the kept copy given their plays and highest rating, one entry in the change history (R2.12, R2.11) |
| `musikata.encodings` | app | Fix encoding… in the running app: a song's readings side by side, the choice for it or its album, the preview, saving through the batch and the change history, from Needs attention and the Edit tags panel (R4.10) |
| `musikata.infer` | app | Infer from path in the running app: the Infer tags from path dialog over a folder, a selection, an album, the Edit tags panel's songs or a Needs attention entry; the pattern detected, edited and picked, fill or correct and the tidying, the preview, saving through the batch and the change history (R3) |
| `musikata.removing` | app | Removing songs in the running app: Move to trash from the right-click menus, an album's ⋯ menu, Folders' ⋮ menu and Delete in the library views, what goes read off the GUI thread, asked first, the files to the system's trash between the library's scans, one entry in the change history; and Ignore this folder (R2.11, R2.11.1) |
| `musikata.organize` | app | Organize files in the running app: the dialog over a folder, an album, a selection or a row, its moves listed with their checkboxes and conflicts, the playlists they update, the moves run through the batch and the change history and followed in the library; and files dropped from outside the root, copied or moved in, their tags filled from their paths (R12, R12.5) |
| `musikata.renaming` | app | Wrong extension's Rename in the running app: the files whose new name is free given their kind's extension in one batch, one entry in the change history that Undo reverses, followed as Organize files' moves are, each read again; what the message says (R2.8) |
| `musikata.genres` | app | Genres in the running app: the Genres view's tiles worked out off the GUI thread, a genre's page, the ⋯ menu's Rename… and Merge into… and the near duplicates' banner with Review… and Not now, through the preview, saved through the batch and the change history (R9) |
| `musikata.preview` | app | The preview of a change to many files' tags before it is saved: each file's old and new values, its checkbox, the footer and Save (R3.7, R3.8; the bulk tools', Infer from path's and Look up tags', with its own last column) |
| `musikata.previews` | app | The preview players: a song heard by itself from Needs attention, the Problems panel, Review… and the tools' preview table, on an engine of its own, the queue's song paused as one starts and the preview as the queue's plays again, one at a time, each button's own, kept until its place closes (R7.11) |
| `musikata.tagsonline` | app | Look up tags in the running app: an album, from its page, the Edit tags panel or Needs attention, looked up on its own thread, its releases listed best first with their pills, the chosen one previewed as Infer from path previews, R16.5.1's options, R16.2's question first while lookups are off, Save through the batch as one entry in the change history (R16.5, R16.5.1, R16.9) |
| `musikata.identify` | app | Identify by sound in the running app: files from Needs attention or the Edit tags panel identified one after another on its own thread, with progress and Cancel, Look up tags' preview with how sure each match is in a pill and the files not recognised listed apart, R16.5.1's options, R16.2's question first, Save through the batch as one entry in the change history; faded, sending nothing, without MusiKata's AcoustID key (R16.6, A7.3) |
| `musikata.history` | app | The change history in the running app: the entries read and watched, the Change history panel, Ctrl+Z, R4.9.1's question and the message that follows a save, with Undo (R4.9, R6.7) |
| `musikata.ratings` | app | Ratings in the running app: a star clicked in a list or the now-playing bar, and Ctrl+1 to Ctrl+5 and Ctrl+Backspace on the selection, saved through the batch and the change history, shown at once and put back when the save fails; the root's `ratings.json` watched and read again (R10.2, R10.3) |
| `musikata.playlists` | app | Playlists in the running app: the sidebar's list, a playlist's page and its entries, + and a song menu's New playlist, Add to playlist with its Undo, renaming, duplicating and deleting, removing and reordering entries (by dragging and by Ctrl+Shift+↑ / ↓), a file manager's files added, Find and Export…, each through the store off the GUI thread (R8, R6.3, R18.2) |
| `musikata.smart` | app | Smart playlists in the running app: the rule in words, New smart playlist… and Edit rule's dialog with its count of songs as the rule changes and Save through the store, and the smart playlists kept current after a scan, a save, a rating and plays, off the GUI thread (R8.9) |
| `musikata.dragging` | app | Drag and drop in the running app: what a drag carries from every list and grid (its songs, its card, its files), where a drop lands and what it does (onto a playlist, within one, onto the queue, a file manager's files), MusiKata's own drag format, and the platform's drag with the card as its picture (R6.10, R8.5) |
| `musikata.plays` | app | Play counts in the running app: the player's plays kept, the other computers' play files watched and read again (R7.9, A2.8) |
| `musikata.media` | app | The system's media controls (A4.5): `MediaControls` over the Player bridge, kept while the window is released and the music plays on (its Raise making the window again; Windows' moved to a window of their own, R20.8), `controls` (what the system is told and what its commands do, without Qt), and the backends `mpris`, `smtc` and `nowplaying_mac` |
| `musikata.tour` | app | The tour (A1.6), the online services played back to it (A7.8) |
| `musikata.lastinput` | app | Whether the keyboard is the input in use, from one filter on the app's windows, for the focus rings of MusiKata's own items, and the item Tab last gave the focus, for the controls that rest; which keys press a button, open a right-click menu or set a rating, and whether what has the focus is a text box that edits (R18.2, R6.9) |
| `musikata.shortcuts` | app | Every key MusiKata answers, as one list (R6.9): the Keyboard shortcuts sheet's rows (F1, X08) with the platform's keys, and the tables of `docs/keyboard-shortcuts.md`, checked against it; the keys the ⋮ menu's entries show (R6.6) and the controls' tooltips name (R6.12) |
| `musikata.layout` | app | The tour's layout check: each text against the box it is drawn in, what clips it short and the texts it is drawn over; each icon the software renderer draws past what clips it (A1.6, R18.3) |
| `musikata.portal` | app | The desktop portal's settings on Linux, one read over the session bus and followed as it changes (SettingChanged): GNOME's text size on Wayland (R18.3) |
| `musikata.scaling` | app | The interface's size (R18.3): Text size (R13.8) times the system's text size where Qt doesn't follow it (GNOME's followed as it changes), each window's content scaled in one place, fractional display scaling passed through; the zoom keys' Text size (Ctrl++, Ctrl+−, Ctrl+0) |
| `musikata.narrow` | app | What a narrow or short window shows (R6.3, R6.4, R18.3): the sidebar narrowed to its icons by the width or its button, the root's card on one line, the tables' columns kept and scrolled across with the leading ones pinned, the header's count going before its title is elided; every grid's one tile size per mode, its columns for a width and its arrow keys' steps (R2.6.2, #148) |
| `musikata.scanprogress` | app | The scan's progress in the root's card (R2.3): when its bar shows and whether it is still counting, the rate and time left estimated from the scan's reports and said in its tooltip, and the pace that updates the card at most four times a second |
| `musikata.titlebar` | app | The window's own header (R6.4): on Linux and Windows the main and first start's windows frameless, their buttons' actions, the header's drag and double click, the edges and corners that resize them (full size only: the mini player has its own, R15.2), by the system so its snapping stays; on macOS the system's buttons over the sidebar's top, the room they take |
| `musikata/qml/` | qml | The views and the mini player |

A1.10. **One history, the window's.** Back and Forward (R6.11) go through one history of the places
opened in the window, kept in Python (`musikata.navigation`), never in a view: a place is plain data
(the view, its page, its search, Folders' folder, whether Now Playing is open over it, its page's
way back), so the history's rules (a step added, the steps after it dropped, a search typed as one
step, Now Playing's close a step back, the cap) are plain functions tested without a window. The
Library says as the place shown is about to change (`leaving`), before a model reads its new rows:
the view open then tells how it was left (its scroll and current row, from QML's KeepPlace) and its
lists' models their selections, which a view can't be asked once the Loader has let it go or a
model has been reset. Going back or forward shows the place again through the Library
(`go_to`), which records no step of its own; the selections are given back to the models, waiting
for their rows when a search's are still to come, and the view takes its scroll once its rows are
there. Folders' own history went into this one: each folder opened is a step like any place. The
mouse's Back and Forward buttons and the trackpad's swipe are taken by a filter on the window, as
the keyboard's use is seen (`musikata.lastinput`), so they reach Back and Forward over any item;
the keys are Main.qml's shortcuts, which a text box keeps for itself.
