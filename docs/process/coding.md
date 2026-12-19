# Coding

How MusiKata's code is written. How it is tested is [`testing.md`](testing.md); why each part is
built as it is, [`../architecture/`](../architecture/README.md).

## Built to be tested in isolation

Every piece is shaped so its logic can be tested in milliseconds, without the app, a window, a
device or the network. A piece that can only be shown working by starting MusiKata is shaped
wrongly.

- **Plain functions over plain data.** The logic takes and returns arrays, bytes, numbers,
  strings, dicts and dataclasses, with no Qt, file, device, network or clock inside. The waveform
  is `peaks(samples: ndarray, n: int) -> ndarray`, tested on generated sine waves and noise;
  decoding a file only feeds it (A5.1). The same holds for:
  - the equalizer: bands to a filter, the filter applied to a block, the headroom and the limiter
    (A4.4);
  - joining songs: trimming encoder padding, resampling, the ramps (A4.2);
  - the spectrum's bands (A5.2) and the landscape's projection (A5.3);
  - the path pattern engine (A3.3), sort names (R2.13) and the Organize layout (R12);
  - the root's own files: merging play files, matching entries by path and then hash (A2.8), and
    finding a root's index (A2.9);
  - scoring encodings (A3.6), matching a release (A7.4), parsing LRC (A7.6), reading and writing
    M3U (R8);
  - the queue and shuffle (R7.2, R7.3) and the sleep timer's arithmetic (R7.10).
- **Thin edges, passed in.** What touches the outside world is a small interface the logic is
  given, never one it reaches for: the file walker and the tag reader (A2.2), the decoder and the
  sound device (A4.1), the HTTP client (A7.1), the database connection, and the clock. Tests give
  it fakes: a walker over a dict, a decoder that yields generated blocks, a device that collects
  what it is sent, recorded answers.
- **No test waits on real time.** Whatever depends on time takes a clock: the sleep timer and its
  fade, the minute between play-file writes (A2.8), the 180-day cleanup (A2.9), the services' pace
  (A7.2), watching's one-second gathering (A2.4). A test moves the clock instead of sleeping.
- **QML only lays out and binds.** What a view shows and what a click does are decided by a Python
  model or bridge object, tested without a window. A condition in QML that a test would want to
  check belongs in Python.
- **Jobs are plain functions.** A job for the worker processes (A1.3) is a function of picklable
  arguments, tested by calling it directly; the pool that runs jobs is tested once, not per job.

## Data from outside: its shapes

A module that reads data it didn't write (a tag another program wrote, a playlist, an `.lrc`, a
`.cue`, an Equalizer APO file, a service's answer, a root's file written by another computer or
another version) is written for the shapes that data takes in the real world, not for the shape of
the first example. Those shapes, not the code's own branches, are where most of its bugs come from,
and mutation testing finds them only slowly.

- **Each such module names its shapes.** Before its code is ready, its shapes are listed in
  `testing.md` ("Shapes"): what varies in what it reads, and the test that covers each. What varies
  depends on the data, and the list is the module's own decision; it starts from these:
  - fields missing, empty, or present twice;
  - fields in another order, and fields it doesn't know;
  - values of another type, out of range, or in another case, encoding or form (a number as text,
    `4/10` against `4`, a date of four forms);
  - lines or entries in another order, blank, commented, or with other line ends;
  - what other programs write: the conventions of iTunes, foobar2000, MusicBee, Mp3tag, Picard,
    Windows Media Player and the rest, and an older or newer MusiKata;
  - size: none, one, very many, very long.
- **Real shapes, generated.** The demo library and the tests make files the way those programs do,
  and the online services' recorded answers (A7.8) include their odd ones; real music and real
  users' files are never committed (A6.7). Hypothesis (`testing.md`) generates the variations a list
  can't enumerate.

## Layout and imports

- The modules are A1.9's, each in its area; a new one is a row there in the same change.
- The two packages of A1.2: `musikata_core` imports `PySide6.QtCore` at most, never `QtGui`,
  `QtQuick` or `QtMultimedia`; `musikata` imports both. A test checks it.
- Each module of `musikata_core` has one subject (`tags`, `patterns`, `scanner`, `audio.eq`, …)
  and imports only the modules below it. There are no import cycles.
- Nothing runs at import: no file opened, thread started or setting read.

## Style and types

- **US English** in everything written: what the app shows, names, comments, docs and tests
  (`color`, `center`, `canceled`). The few British words left are data other versions or programs
  read (the sync log's `colour`, a pairing's `cancelled`, the cache's `-colour` files, GitHub's and
  asyncio's `cancelled`) and stay as they are.
- **ruff** lints and formats, at 100 columns, with its rules in `pyproject.toml`: pyflakes,
  pycodestyle's errors, import order, bugbear, pyupgrade and simplify. `ruff format` settles the
  layout; nothing is formatted by hand. A finding or an unformatted file fails tier 1.
- **mypy** checks types in tier 1: `--strict` on `musikata_core`. In `musikata`, every function's
  parameters and return are typed, and the looseness the Qt bridge needs (`@Property`, `@Slot`,
  `Signal`) is allowed there and nowhere else. A `# type: ignore` names its error code and says
  why.
- **Scripts run on the system's `python3` too** (Ubuntu 24.04's is 3.12), so `scripts/` keeps to
  3.12's syntax and its standard library; ruff holds it there (`per-file-target-version` in
  `pyproject.toml`).
- Both are pinned in `packaging/versions.env`, as every tool is
  ([`build-and-release.md`](build-and-release.md)).

## Errors and logging

- An error is handled where something can be done about it. At the edge where a file, device or
  service failed, it becomes a message the user sees and a line in the App log (R14), saying what
  failed, on what, and what happens next.
- No bare `except`, and no `except Exception` that doesn't log. Nothing fails silently: what is
  skipped is logged.
- Logging is Python's `logging`, a logger per module, into the App log; debug lines only with
  `MUSIKATA_DEBUG=1` (R14.5).

## Threads and processes

- What runs where is A1.3's: the GUI thread only draws and answers clicks; work that keeps a core
  busy goes to the worker processes, waits on the disk or the network to the thread pool, and
  every write to the database through the writer thread.
- Nothing blocks the GUI thread: no file read, no query that can take long, no wait on another
  thread.
- Work crosses threads by Qt signals queued to the receiver, or through the ring buffers of A4.1
  and A4.3; no object is changed from two threads.
- No thread but the GUI thread starts a garbage collection (A1.3): Python's own collections are
  off, and only `musikata.garbage` and the closing of a window (`app.Session`) collect. A window's
  QObjects are deleted at its close, at once and on the GUI thread (`Shiboken.delete`), and
  nothing they hold or that holds them is left in a reference cycle: a bound method or callback
  stored on what outlives the close is let go at it, and an exception kept is kept without its
  traceback, whose frames would hold everything they referred to.
- Off the GUI thread, an image is decoded with `covers.decoded`, scaled as it is decoded when a
  smaller one is wanted (`covers.thumbnail`), read from a file with `QImage(path)`, and written with
  `QImage.save` to a path or to a `QDataStream`'s buffer; never with `QImage.fromData` or
  `loadFromData`, a `QImageReader`'s `size`, `canRead` or `format`, or a `QIODevice` made in Python
  (a `QBuffer`). Finding an image's handler takes Qt's locks: its image loader's mutex, and the
  connection locks of the `QTextStream` the SVG plugin's probe makes. Another thread can hold one of
  those while it waits on the GIL: QML's garbage collector, on the GUI thread, disconnects from a
  Python-made object while Qt holds its connection lock, and PySide takes the GIL there
  (`disconnectNotify`); a reader on a Python-made device holds the loader's mutex while its calls on
  the device take the GIL. A decode that keeps the GIL while Qt finds the handler (`fromData`, or a
  reader's `size`, `canRead` or `format`) then waits on the lock while the other waits on the GIL,
  and the app freezes. `QImageReader.read`, `QImage(path)` and `QImage.save` let go of the GIL while
  Qt works, and Qt's own file or buffer (`covers.decoded` reads the one `QDataStream` makes) never
  calls into Python. `QImage.scaled`, `convertToFormat` and `QPainter` keep the GIL while Qt works,
  a few milliseconds for a cover, but take no lock such a thread holds once Qt's GUI thread pool,
  which they share the work with, is there: made at its first use, it is made on the GUI thread as
  the window loads (`covers.start_image_threads`), never first by a cover's thread, whose making
  of it would take the connection locks. A wait there is the app's stutter, not a freeze.
- QML's image thread never wants the GIL while it holds Qt's lock. It asks a provider its image type
  holding the lock the GUI thread takes to ask for an image (the pixmap reader's), and for a
  provider made in Python, PySide looks for Python's `imageType` there, taking the GIL, the first
  time it is asked; it remembers after. The GUI thread asking for an image with the GIL held then
  waits on the lock while the image thread waits on the GIL, and the app freezes: a component made
  from Python (`QQmlComponent.create`), the tour's `grabWindow`, and a test's `QTest` click or key
  each have Qt make what they cause (a dialog's images, a view's rows) under a Python frame, and a
  test's click froze so, 7 runs in 200. So a provider is added through `covers.serve`, which asks it
  at once for one image (`covers.READY`, which it answers with a pixel) on the GUI thread: the image
  thread then never takes the GIL under its lock, and asks for each image itself after letting go
  of it. Nothing sets a callable on a provider after (`provider.x = f`), which has PySide look
  again (PYSIDE-803). `tests/test_app_covers.py` has a component made from Python load a provider's
  first 30 images.
- Off the GUI thread, nothing connects inside Qt while PySide holds the GIL. The GUI thread holds
  a connection lock while it waits on the GIL whenever Qt calls a Python-made object's
  `disconnectNotify` under it: as QML's garbage collector disconnects, and as a single-shot
  connection to one of its signals fires (Qt disconnects it then; a model's `modelReset` did, in
  a freeze seen). So a `QAudioSink` is made on the GUI thread and moved to the playback thread
  (`player.Sinks`), its making connecting one; and the engine's `QMediaDevices` is made and
  connected as the engine is made, on the GUI thread, and moves with it (`player.Engine`):
  PySide's `connect` lets go of the GIL while Qt connects, but then calls the sender's
  `connectNotify` itself, with the GIL held, and QMediaDevices' connects it to Qt's own list of
  devices there, under the locks. Connecting a signal to a signal, a signal's `disconnect(slot)`
  and `QObject.disconnect(connection)` keep the GIL while Qt waits on the lock, and are used on the
  GUI thread only. A signal emitted (with any arguments), `connect` to a slot of a sender whose
  `connectNotify` is QObject's, `QTimer(parent)`, `QMediaDevices(parent)`, `audioOutputs`,
  `defaultAudioOutput`, `QFile.moveToTrash`, a sink's `start` and `stop`, a `RingDevice` made and
  read, and `Shiboken.delete` let go of the GIL while Qt waits on a lock, or take none.
  `tests/locks.py` holds every connection lock from threads waiting on the GIL: `hold` once, which
  a call made with the GIL held waits on forever, and `keep_holding` over and over, which also
  catches a call that first waits without the GIL and then takes a lock with it, as `connect`
  does.
- On the GUI thread, no Qt call that waits on Qt Quick's render thread is made with the GIL held.
  Where the render loop is threaded (macOS, Windows, a Linux desktop; tier 1's offscreen one is
  the basic loop, which draws on the GUI thread), each window draws on a thread of its own and
  calls the Qt Quick items made in Python there (`waveitem`, `spectrumitem`, `analyzeritem`,
  `discitem`, `curveitem`: their `updatePaintNode`), which takes the GIL. Hiding or closing a
  window waits for that thread to end its frame; quitting closes every window, and on macOS runs
  Cocoa's own loop (`terminate`), which delivers a window's update request and waits for that
  thread to take the frame; `grabWindow` waits for the frame it asks for; moving and resizing a
  window waits for it to be drawn at its new size. PySide keeps the GIL through
  `QCoreApplication.quit`, `QWindow.close`, `hide`, `setVisible`, `setVisibility` and
  `setGeometry`, and `QQuickWindow.grabWindow`: made from a slot, the GUI thread waits on the
  render thread while the render thread waits on the GIL, and the app freezes (`--play`'s quit,
  made from the Player's signal, did on macOS, 1 run in 40 in CI). So they go through
  `musikata.windows`: quitting is queued to the event loop (`quit_later`), whose `exec` holds no
  GIL, so no Python frame is under it; a window is closed, hidden, shown as a visibility, or moved
  and resized (`close`, `hide`, `show_as`, `set_geometry`) through `QMetaObject.invokeMethod`,
  which lets go of the GIL while Qt runs the call. The tour, which
  grabs its screens, has the basic loop draw (`app.main`). What lets go of the GIL itself, by
  PySide's typesystem (`allow-thread`), needs none of it: `exec`, `QWindow.show`, `showNormal`,
  `showMinimized`, `showMaximized` and `showFullScreen`, `QDrag.exec`, `invokeMethod`, and
  `Shiboken.delete`, which deletes an engine and its windows. `QCoreApplication.exit` only tells
  the event loops to end. What Qt does on its own (a window's ×, the quit as the last window
  closes, macOS's Quit menu) runs from the event loop, with no Python under it.
  `tests/test_app_windows.py` holds a render thread inside a frame, wanting the GIL, while a slot
  makes each call.
- The sound device's callback only copies samples out of the ring buffer, at the volume (A4.4).

## QML

- Colors, sizes, radii and fonts come from the design tokens of R6.2, never literals.
- Every string the user sees goes through `qsTr` (R1.10).
- Every control has an accessible name and role (R18.1); a test checks them.
- An inline component (`component BarAction: Rectangle`) is named as nothing PySide converts:
  its class is that bare name, and PySide gives an item of it to Python (a tree walk, the layout
  check, the tour) as whatever type the name converts to. `Action`, the enum QInputMethod.Action's
  name too, crashed tier 1's walks; a test checks every name (`tests/test_tooling_tree.py`).
- No property is named `on` and a capital (`onTint`), the form of a signal handler's name: where
  the item has a property of the rest's name (`tint`), QML drops the declaration's value without a
  word, and the mini player's pin drew black (#148); the same test checks every one.

## Dependencies

- Nothing joins what MusiKata carries without a reason written in the architecture (R1.2.2), and
  every package and tool is pinned ([`build-and-release.md`](build-and-release.md)).
- Tools used only in development (ruff, mypy, pytest, coverage.py, mutmut, Hypothesis, jsonschema)
  are pinned the same way, and no build carries them.

## Comments and names

- Names say what a thing is, in the requirements' words: `play_count`, `album_artist`,
  `sleep_timer`, never `pc` or `aa`.
- Comments say why, not what, and cite requirement and architecture ids (`R7.6`, `A4.2`), never a
  review or other document that goes away ([`README.md`](README.md)).
- Each public function of `musikata_core` has a docstring saying what it takes and gives, in a
  sentence or two.
