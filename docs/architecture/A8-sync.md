# A8. Sync

How copies of one library on several computers find each other, trust each other and keep in step
(R20). Sync is the largest piece of MusiKata whose every part can go wrong in ways a person never
sees until a file is lost, so it is built as many small mechanisms, each a plain function or a small
class with no Qt, no socket and no clock of its own, tested alone on generated data, and a thin edge
that moves bytes between them (A8.20).

A8.1. **Core and edges.**

- **The logic** is `musikata_core.sync` (A8.2): what a message means, who is in the cluster, what
  the log holds and what to send, how two changes merge, what a scan logs, what a batch does to the
  folder, which names a folder can hold, whether there is room, who holds a shared folder. Each
  mechanism takes plain data (dicts, dataclasses, bytes) and a clock, and gives plain data back: the
  session of a connection is fed the messages that arrived and the time, and answers with the
  messages to send and the timers to set ("sans-IO"), so it never reads a socket. This is
  coding.md's first rule taken whole: no part of sync's logic is reached only through a network, a
  disk or a window.
- **The edges** are three, each as small as it can be. `sync.net` owns the sockets, TLS and the mDNS
  announcement, on a **sync thread** of its own running one asyncio loop (connections are long and
  mostly idle, which a pool's job doesn't suit; A1.3's pool keeps its short jobs). `sync.store`
  reads and writes sync's files in `.musikata` (A2.8) and parses them as A2.10 says. `sync.engine`
  joins the logic to the rest of MusiKata: it hands a batch's plan to the batch writer saves use
  (A3.4), on the thread pool, between scans; the index through its writer thread; whole-file hashes
  on the thread pool (hashlib lets go of the GIL). It imports no Qt.
- **The app's side** is `musikata.sync` (the Sync page, the card's icon and tooltip, the request
  dialog, the Sync group's actions) and `musikata.tray` (A8.19), over signals queued to the GUI
  thread. What a tooltip says is a plain function of the engine's state.

A8.2. **The modules.** `musikata_core.sync` is a package; each module below is one mechanism.

| Module | Kind | What it holds |
|---|---|---|
| `keys` | logic | the computer's key pair and certificate, fingerprints, signing and checking (A8.4) |
| `wire` | logic | messages: their framing, kinds, sizes and versions (A8.6) |
| `session` | logic | one connection's steps: hello, the clock, who the other is, what an unpaired caller may ask (A8.6) |
| `peers` | logic | each copy's state: Online or last seen, reconnecting, its clock, its version; the port's state (A8.6) |
| `firewall` | logic | the help's text from the platform and the services found (A8.7) |
| `pairing` | logic | commit, reveal and the three words; the request's rules (A8.8) |
| `cluster` | logic | introductions and removals, and who is in the cluster (A8.9) |
| `log` | logic | entries, numbering, what each copy has seen, what to send, what to drop, held entries (A8.10) |
| `merge` | logic | which change wins, and the listings (A8.11) |
| `record` | logic | the song record, what a scan logs, the checks before it, the comparison of two copies (A8.12) |
| `apply` | logic | a batch's plan, its many-deletes hold, and its order of steps (A8.13) |
| `transfer` | logic | sending files: when, in what order, resuming, the speed limit (A8.14) |
| `names` | logic | the probe's results, the strictest rule, the names compared and the clashes (A8.15) |
| `room` | logic | the room rule (A8.16) |
| `aside` | logic | the changes set aside and when they are tried again (A8.17) |
| `claim` | logic | a shared folder's claim (A8.18) |
| `store` | edge | sync's files in `.musikata`, read in their shapes and written whole (A2.8, A2.10) |
| `net` | edge | sockets, TLS and mDNS on the sync thread (A8.5, A8.6) |
| `engine` | edge | the mechanisms joined to the scan, the batch writer, the index and the app |

A1.9 gains three rows, each with the code that first builds it: `musikata_core.sync` in a new area,
`sync` (`scripts/areas.py` and the repository's `area:sync` label come with it), so sync has its own
coverage floor, mutation record and review step; and `musikata.sync` and `musikata.tray` in `app`.

A8.3. **Libraries** (R1.2.2).

- **PyNaCl** (Apache-2.0; libsodium inside, ISC; with `cffi`, MIT-0, and the `pycparser` it names,
  BSD-3-Clause) makes each computer's Ed25519 key pair and signs and checks with it (A8.4). Python's
  `ssl` can use a key and certificate but can't make one, and its standard library signs nothing.
  PyNaCl publishes `abi3` wheels for Linux x86_64, Windows x64 and a universal2 one for macOS, so
  every build of A6.1, the Intel one under Rosetta included, takes the same file; it is PyCA's, as
  `cryptography` is. Weighed: **`cryptography`** does keys, certificates and signatures in one, and
  is the usual choice, but has published no x86_64 macOS wheel since its 49.0.0: the Intel bundle
  would need an older pin apart from the others, or a Rust and OpenSSL build of its own. `pyOpenSSL`
  stands on it. The `openssl` command isn't on Windows, and the platforms' own keychains are three
  implementations. The cost of PyNaCl is the certificate itself, which MusiKata writes (A8.4): a
  fixed DER layout of a few hundred bytes, which tier 1 hands to Python's `ssl` in a real handshake.
- **python-zeroconf** (`zeroconf`, LGPL-2.1-or-later, which a GPL-3.0-or-later program may carry;
  with `ifaddr`, MIT) announces and finds MusiKata on the local network with mDNS / DNS-SD (A8.5).
  It is maintained with Home Assistant, which depends on it, and releases about monthly. It
  publishes compiled wheels for some platforms (no x86_64 macOS one), and is whole as pure Python:
  every build installs a pure-Python wheel built from its pinned source (`SKIP_CYTHON=1`), so all
  four builds and tier 1 run the same code; the compiled parts speed up thousands of records, and
  MusiKata has one. Weighed: the systems' own responders (Avahi over D-Bus, which not every Linux
  desktop runs; Bonjour, on Windows only where Apple's Bonjour is installed; Windows'
  `DnsServiceRegister`) are three implementations and none for a desktop without one; mDNS of
  MusiKata's own is probing, conflicts and every network interface, which zeroconf has settled.
- **The words** are EFF's Short Wordlist #1 (1,296 words, at most five letters, chosen by EFF as
  "the most memorable and distinct"), carried as a data file beside `pairing`, under EFF's Creative
  Commons Attribution licence, its notice in `THIRD-PARTY-NOTICES.txt` (A6.6) with the libraries'.
  The second short list's features (unique three-letter starts, words three edits apart) help
  typing, and pairing only compares.

Each is pinned in `packaging/versions.env` with what it needs, as A6.1 says, and named in A6.6.

A8.4. **Each computer's key** (R20.2). An Ed25519 key pair, made on the computer's first start (and
on a start that finds it gone), kept in the shared settings folder as `sync-key.pem` (PKCS#8,
readable by its user only; never in a music folder). Its **fingerprint** is the SHA-256 of the
32-byte public key, in hexadecimal; it is what a copy keeps beside a computer's id (A8.9), what a
removal names, and what a connection is checked against. The **certificate** TLS needs is made from
the key whenever it is wanted, never kept as a file of its own: X.509 v3, issuer and subject
`CN=MusiKata`, no extensions, valid from 1970 to 9999-12-31 (RFC 5280's "no well-defined
expiration"), its serial from the fingerprint, self-signed. Ed25519's signatures are deterministic,
so one key always gives the same certificate, byte for byte. A certificate a peer presents is read
only as far as its public key: anything but this layout around an Ed25519 key, signed by that key,
is refused, and so is no certificate at all. Ed25519 in TLS needs TLS 1.3, which both ends speak:
they are MusiKata, on the OpenSSL of the Python it carries (OpenSSL 3.5, checked in a handshake
through Python's `ssl` with an Ed25519 certificate). Ed25519 over ECDSA P-256: no nonce to get
wrong, keys of 32 bytes, and the signing PyNaCl gives.

Python's `ssl` loads a certificate only from a file, so the listener (A8.6) writes it to a new
temporary file beside the key, readable by its user only, loads both and deletes it at once; nothing
is read back or trusted from it. **Every other signature names its purpose:** what else the key
signs (the caller's proof, A8.6; introductions and removals, A8.9; any kind to come) is signed after
a fixed context, `MusiKata <kind> v1` and a NUL (`MusiKata proof v1\0`), and checked against that
context alone, so no signature can pass for another kind's, nor for a certificate's (DER, starting
0x30). The slice that first signs one makes `keys` take the context.

A8.5. **Finding each other** (R20.3).

- **The announcement** is a DNS-SD service `_musikata._tcp.local.`, its instance name 16 random
  hexadecimal digits made at each start, its port the sync port, its TXT record empty. Nothing in it
  names the library, the computer or its user, and the name changes, so it can't follow a laptop
  from network to network. It is made while sync is on and taken back (a goodbye packet) when it
  turns off or MusiKata quits.
- **Paired copies** browse for the same service, and connect to each instance they hear; who it is
  shows only once connected (A8.6). An instance that turns out to be this computer is dropped.
- **Find computers** connects to every instance heard, asks each for its display name, and lists the
  answers; the paired ones are marked by their keys.
- **Add by address…** keeps the host and port given in the shared settings, and `peers` tries it at
  once and again while it can't be reached (A8.6).

A8.6. **The port and the connection** (R20.4).

- **The port is 22718,** TCP. IANA's Service Name and Transport Protocol Port Number Registry lists
  22556 to 22762 as Unassigned, inside the user ports (1024 to 49151) that a program may use without
  being an administrator (R1.3); it is above the ports common programs take and below the ports
  systems hand out for a moment (49152 and up), so it is free on nearly every computer. The setting
  changes it. Binding it failing with "in use" is a state of `peers`, which the Sync page shows
  (R20.4); it is never tried again on another port. Tests bind port 0 (`testing.md`).
- **Messages** are frames: a 4-byte length, a byte for the kind (JSON or file data), and the body. A
  JSON message is UTF-8 JSON of at most 1 MB with a `type`; a file's data comes in frames of at most
  256 KB, after a JSON message naming it. An unknown `type` is answered "unknown" and passed by, and
  unknown fields are ignored, so a newer MusiKata can add both. `wire` makes and reads them;
  anything else (cut short, too long, not JSON) closes the connection.
- **TLS 1.3, pinned.** The listening side presents its certificate; the caller checks the key in it
  against the fingerprint kept for the copy it expects (A8.9). Python's `ssl` has no hook to check a
  client's self-signed certificate by its fingerprint, and a client certificate it can't verify
  fails the handshake before MusiKata could say "has a new key", so the caller proves its key inside
  the connection: the listener sends 32 random bytes, and the caller signs them together with the
  listener's fingerprint and the library id. The listener's own fingerprint in what is signed stops
  a machine in the middle from passing the proof on to another listener: the caller checks that
  fingerprint before it signs anything.
- **The steps** (`session`): both send `hello` (protocol versions spoken, the log format written,
  the time, and why it called: `name`, `pair` or `sync`). An unpaired caller gets the display name
  for `name` and the pairing steps for `pair` (A8.8), and nothing else: the library id is said only
  after the listener's key has been checked against the cluster, and answered only after the
  caller's proof. A known computer id with another key is refused, and its line says it has a new
  key (R20.12). The highest protocol version both speak is used.
- **Clocks.** Each `hello` carries its sender's UTC time; the caller times the round trip and takes
  the other's clock as its time less half the trip. Further apart than 5 minutes, sync with that
  copy pauses (`peers`), the connection stays, and the clocks are compared again every 10 minutes.
- **Heartbeat.** A `ping` every 30 seconds both ways; 90 seconds without anything received ends the
  connection, and the copy is "Last seen" at the last thing received. A gap in the monotonic clock
  much longer than a tick (the computer slept) and the network's change (`QNetworkInformation`,
  passed in from the app) reconnect at once.
- **Reconnecting.** A paired copy heard is connected to at once; an address added is tried after 5
  seconds, doubling to 5 minutes. Two copies calling each other at once keep the connection made by
  the lower computer id, so both sides drop the same one.
- **Versions.** The log format in `hello` is what `log` compares (A8.10).

A8.7. **The firewall help** (R20.5) is text made by `firewall` from the platform, the services found
(Linux: `ufw` or `firewalld` active, asked of `systemctl is-active`; neither) and the port. With ufw
it is `sudo ufw allow 22718/tcp && sudo ufw allow 5353/udp`; with firewalld, `sudo firewall-cmd
--permanent --add-port=22718/tcp --add-service=mdns && sudo firewall-cmd --reload`; with neither,
the two ports by name. On Windows it adds R20.5's note on a network marked Public. "Never reached"
is a flag in the shared settings, set by the first connection accepted.

A8.8. **Pairing** (R20.10) is commit, then reveal, in the way Bluetooth's numeric comparison is
built. A, where Find computers was pressed, calls B with `pair`, inside TLS; A has B's public key
from the handshake, and B has A's from A's proof (A8.6).

1. Each makes a random 32-byte number, `Na` and `Nb`, and sends its **commit**: SHA-256 of
   `"musikata-pair-commit-1"`, its own number, its own public key and the other's public key.
   Neither sends its number until it has the other's commit.
2. Each then **reveals** its number, and checks the other's against its commit. A mismatch ends the
   pairing, saying the words didn't match.
3. Both make the **words** from SHA-256 of `"musikata-pair-words-1"`, A's key, B's key, `Na` and
   `Nb`: its first 8 bytes as a number, modulo 1,296³, written in base 1,296, each digit a word of
   the list. Both show them; each side's **Pair** sends `confirm`, and both pairings take effect
   when both confirms have crossed (A8.9).

A machine in the middle talks to A as B and to B as A, with keys of its own, so A's words come from
its keys and A's number and B's from others. To make them equal it must choose its numbers after
seeing A's and B's, and the commits make it choose first; it gets one guess, right once in 2.2
billion. The keys in each commit stop a commit being copied from one side to the other. A machine
that only listens learns nothing, the exchange being inside TLS. Each attempt uses new numbers, so a
message replayed from another attempt fails its commit.

The **requests** are `pairing`'s rules on plain data: one at a time (a second caller is answered
"busy"); unanswered for a minute it closes; **Find computers** pressed here replaces one from
elsewhere; **Cancel** keeps the caller's key in a list of keys ignored for 30 minutes, timed on this
computer's clock, which answers their `pair` with "busy" without showing anything. The dialog's
warning about a name already in the cluster compares names case aside.

A8.9. **The cluster** (R20.9, R20.12).

- **An introduction** is a note: the library id, the newcomer's computer id, name and public key,
  the introducer's fingerprint, and the time, signed by the introducer. The copy that paired the
  newcomer writes it into a `join` entry of the log, and gives the note to the newcomer, who shows
  it when it calls a copy that hasn't had the entry yet; that copy checks the signature against a
  key in its cluster and lets it in.
- **A removal** is a `remove` entry naming the removed key's fingerprint (and, for the list, its id
  and name). A computer paired again after a removal makes a new key first (A8.4), so the removal
  never catches it.
- **Who is in** is a function of the set of `join` and `remove` entries, never of the order they
  came in, so every copy that has the same entries has the same cluster: a key is in when a `join`
  names it and no `remove` does; a `join` counts only when its introducer was in when it was made,
  and not when a `remove` of the introducer was made without seeing it (the `remove`'s seen vector,
  A8.10, says). Two removals made apart both stand. A removed computer that hears of its removal
  stops syncing that library and keeps its music.
- **Kept forever.** The log drops entries once every copy has them (A8.10), so the cluster is also
  kept whole in `.musikata/sync/cluster.json`: each member's id, name, public key, introducer and
  colour (A8.19), and every key ever removed. It is worked out from entries, never edited, and
  travels with the folder; a folder copied to another computer doesn't name that computer's key, so
  it is never synced there until paired (A8.12). The entries of the cluster are written in `format`
  1 forever: a later MusiKata adds fields but never changes them, so every version reads them
  (R20.13).

A8.10. **The log** (R20.13).

- **An entry** is one JSON file, `.musikata/sync/log/<log identity>/<n>.json`, written once and
  never changed, as a history entry is (A3.5); the bytes written are the bytes sent and kept on
  every copy, so an entry's **fingerprint**, the SHA-256 of its bytes, is the same everywhere. A
  **log identity** is a UUID belonging to one music folder (A8.12), and `n` numbers its entries from
  one. Each entry holds the fingerprint of the one before it (`prev`), so a fingerprint vouches for
  the whole log up to it.
- **What it holds:** who made the change (`computer`), when (`time`, UTC to the millisecond, this
  computer's clock), what this copy had **seen** of every log when it made it (`seen`, a log
  identity to the highest `n` applied), its `kind`, a description for the list of copies, and its
  changes, each naming a song as A2.8 does (path and audio hash):

```json
{"format": 1, "log": "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f", "n": 1205,
 "prev": "8c1e3a5b7d9f2c4e6a8b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b8d1f3a5c",
 "computer": "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "time": "2026-12-10T20:45:12.120Z",
 "seen": {"0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f": 1204, "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c": 57},
 "kind": "tags", "description": "Year and Genre on 1 song",
 "changes": [{"path": "Lumen Drift/Glass Harbor/04 Signal Fires.flac",
              "hash": "3f6a9c1e5b7d2f8a0c4e6b1d3f5a7c9e2b4d6f8a1c3e5b7d9f0a2c4e6b8d1f3a",
              "fields": {"year": 2019, "genre": ["Electronic"]}}]}
```

- **The kinds** and what a change of each holds: `tags` (the fields a save wrote, new values only);
  `file` (a new file: path, size, SHA-256 of the whole file, audio hash for a song, when it was
  added, R8.9); `replace` (a song's audio replaced at its path: the old hashes and the new file's);
  `outside` (a change outside MusiKata's fields: the file's new whole hash and its non-sound
  fingerprint, A8.14); `move` (from, to, hash); `trash` (Move to trash, R2.11); `missing` (a file a
  scan finds gone); `exclude` and `include` (a folder, R2.11.1); `rating` (an entry of
  `ratings.json`, R10.3); `dismiss` and `restore` (an entry of `ignored.json`, keyed as R20.24
  says); `settings` (the root's settings changed, each by its path in the file,
  `tags.history_days`); `playlist` (an ordinary playlist's entry added, removed or moved, A8.11);
  `rule` (a smart playlist's rule); `allow` (what a copy's folders allow, A8.15); `join` and
  `remove` (A8.9); `colour` (a member's colour, A8.19); `settle` (a choice on a listing, A8.11). An
  Undo is a save like another, and logs the kinds it wrote.
- **A save is logged once it ends,** from what the batch writer reports it wrote, after its history
  entry (A3.5); what a scan finds is logged as A8.12 says; ratings, dismissals and settings as they
  are kept. The logging is `log`'s function of those reports; the file is written by `store`.
- **The exchange.** On connecting, each side sends `have`: for every log identity it holds, its
  highest `n` and that entry's fingerprint. Each sends the entries the other lacks, oldest first per
  log, and `have` again as it stores them. An entry whose `prev` isn't the fingerprint of the entry
  before it that the receiver holds, or a `have` whose fingerprint differs from the receiver's entry
  at that `n`, is a **fork**: two folders writing one log identity. The receiver keeps the chain it
  has and refuses the other; the folder that owns that identity finds it in its own check (A8.12).
- **Applied is apart from held.** Entries are stored as they come and applied by `engine` (A8.13);
  `seen` advances only as entries are applied. Applying never waits for order between logs: the
  merge settles any order the same way (A8.11).
- **Versions.** An entry whose `format` is newer than this MusiKata reads is kept and not applied,
  and neither is any later entry of its log, so that computer's changes wait, and its line and the
  card say "Update MusiKata here…" (R20.13); `join` and `remove` entries are applied all the same
  (A8.9). `hello`'s log format lets the list say so before any entry comes.
- **Dropping entries.** An entry is dropped once it is **stable**: every member has said (in a
  `have`, or in an entry's `seen`) that it has it, and this copy has applied every entry those
  members had made by then. Anything still to come was then made after it, so it can never be
  concurrent with what is still to arrive. An entry older than a year is dropped all the same, and a
  copy whose `have` is below the first entry still kept of some log is **too far behind**: it is
  compared back in (A8.12), and its line says why.
- **Kept apart from the history.** The log is written whatever the history setting says (R13.3). The
  history's entries never travel, and a received batch's history entry is its receiver's alone
  (A3.5).

A8.11. **Latest, and the merge** (R20.21).

- **Before and after.** Entry `e` of log `L` came before entry `f` when `f.seen[L] >= e.n` (or `f`
  is later in `L`). Two entries neither of which came before the other were made without seeing each
  other: only those can conflict, and the seen vectors say so for sure.
- **Latest** among such entries is the later `time`, then the greater log identity, compared as
  text, so every copy picks the same one even when the times are equal. Clocks are within 5 minutes
  of each other (A8.6), and "latest" means no more than that.
- **Per field.** For each song and field (and each `ratings.json` and `ignored.json` entry, each
  setting, each playlist entry) the index keeps the entry that set it last, while that entry is in
  the log (`sync_stamp`, rebuilt from the entries kept, as the rest of the index is from files). An
  entry applied to a field set by one that came after it is passed by; one that came after wins;
  between two concurrent ones the latest wins. So the same entries applied in any order, or any one
  twice, leave the same values: what tier 1's properties hold (A8.20). Once an entry is stable
  (A8.10) nothing can arrive concurrent with it, and its stamp goes.
- **The rules,** one function each, from two concurrent entries to what lands and what is listed:
  different fields, both land; the same field, the latest; two different files at one path (a
  `file`, `replace` or `move` putting each there, with different whole hashes), both kept, the later
  renamed by its computer's name before its extension, ` (Laptop)`, under A8.15's rules, while files
  with the same whole hash are one file, added at its earliest entry's time; moved two ways, the
  latest `move`; `trash` against any change of that song, the change, the song sent back to the copy
  that removed it. A `playlist` entry is placed after the entry it was added after, ties by latest,
  removed entries kept as removed (the scheme of a replicated list), so two copies adding and moving
  keep every song once.
- **Listings** (R20.21, R20.23) are worked out by every copy from the entries, so they agree
  without a message. A listing is one song and field (a tag, a rating), or one song's place, its
  trash, or its files at one path, and holds every value set by entries made apart from each other,
  each with the computers whose entries set it, however many: three computers make one listing, not
  one a pair. A value an entry replaced after seeing it (one that came before another of the set) is
  not in it. Its id is the song, the field (or `place`, `trash`, `files`) and its entries' log
  identities and numbers. The same entries setting one field on several songs are one listing, its
  id their entries and the field, each value with the songs it covers; a song only some of them
  touched takes its value unlisted. A `missing` entry is a listing of its song, but the `missing`
  entries one scan logged on one computer, past 20 songs, are one listing (R20.16), whose `settle`
  trashes them all on every copy or sends them all back to that computer. A trash listing's words
  name the other change by its kind: `tags` edited, `move` moved, `replace` replaced.
- **Kept and settled.** Listings are kept in `.musikata/sync/listings.json`, each with its values
  (R20.21), until a `settle` entry settles it, naming the value chosen, or for files at one path the
  files kept: every copy moves the others to its trash, and when the file under the plain name is
  one of them, the earliest added of those kept is moved to the plain name. A `settle` is an ordinary
  change for the merge: two settled apart, the latest stands, and the two are listed again. A field
  changed by hand after a listing settles it the same way.
- **The first pairing's listings** (A8.12) are a listing per song and field or place that differs,
  holding the two copies' values with neither held by both, and one **pairing listing** over them
  all; its `settle` names one copy, and every song still listed takes that copy's values and places,
  as one batch and one history entry.

A8.12. **What a scan logs, and the song record** (R20.14, R20.22).

- **The song record** is `.musikata/sync/record.json`: the library id, the folder's log identity,
  its entry counter, what it has seen of each log (`n` and fingerprint), the computer that wrote it,
  how far it has logged each sharer's file (A8.18), and per song (each file the scan doesn't skip)
  its path, size, whole-file or audio hash, and the **non-sound fingerprint**: SHA-256 of the file's
  bytes outside the audio frames (A2.3 finds where they start and end; for a file that isn't a song,
  the whole-file hash stands for both). It is what this folder held when it last logged, written
  whole as A2.8's files are, at most once a minute and on the sync thread, and also in the same step
  as the batch that changes it (A8.13).
- **A scan logs a difference.** What a scan finds is logged as the difference between the record and
  the folder as scanned, a plain function of the two: a new path is `file`, a path gone whose hash
  turns up elsewhere is `move`, gone for good is `missing`, a song whose fields changed is `tags`,
  one whose non-sound fingerprint changed without its fields is `outside`, a new audio hash at a
  path is `replace`. A playlist file that has once arrived changes only by entries: an ordinary
  one's difference is logged as `playlist` entries, a smart one's as its `rule`, and the songs a
  smart one lists, which each copy works out and writes (A2.8), are never logged. A difference that
  a batch record (A8.13) says sync made is not logged. Logging can wait: the record stays the
  baseline until the difference is logged.
- **The checks before it.** The difference is logged only once this copy has seen what a member of
  the cluster holds of this folder's log identity (by a connection, or the log's own entries), and:
  the record is there; its counter and fingerprint are the latest any member holds of that identity
  (not behind, as a folder restored from a backup is; not forked, as a cloned computer's is); and
  this computer synced it last, which its index keeps (the root's log identity beside its id, A2.9),
  or took it over by the claim (A8.18). Otherwise the scan logs nothing: the folder takes a fresh
  log identity and counter, and is compared with another copy.
- **The comparison** (`record`) is a function of two copies' song lists: matched by path, then by
  audio hash: the same everywhere agrees; on one side only is sent to the other (as `file`); the
  same path and audio with other fields **differs** in tags; the same audio at another path differs
  in place. Each difference is a listing, one per song and field or place, with the pairing listing
  over them (A8.11), held out of logging and applying until settled (R20.22). Nothing is deleted and
  nothing overwritten. For different libraries it starts with R20.22's question, and the two take
  the id of the copy that asked.

A8.13. **Applying a batch** (R20.16).

1. **Plan.** `apply` turns the entries received and still to apply into a batch: their writes,
   moves, trashes and files to fetch, in log order per log, those of a song set aside waiting behind
   it (A8.17), those of a song held by a listing passed by. One computer's `trash` changes still to
   apply here that reach past 20 songs are held as one listing (R20.16) and planned only once
   settled.
2. **Check.** The folder's `root.json` is read and its id must be the paired one (R20.16), the claim
   must be this computer's in a shared folder (A8.18), and each file needs room (A8.16).
3. **Record it first:** `.musikata/sync/batch.json`, naming each path the batch will change and what
   it will hold after (size and hashes). Then its history entry, "From Laptop: …" (A3.5).
4. **Write,** through the batch writer of saves (A3.4) and its move and trash, between scans; a file
   received is moved into place from its waiting name (A8.14). A change that can't be made is set
   aside (A8.17), and the rest go on.
5. **Close:** the record and `seen` are updated, and `batch.json` removed.

A crash leaves `batch.json`: at the next start its paths' changes are taken as sync's, the record is
brought up to what is there, and the batch is planned again; each step finds a path already holding
what it should and passes by. An entry applied twice is passed by on its number. Changes are applied
as they come, with no preview (R20.16).

A8.14. **Moving files** (R20.15, R20.18, R20.19).

- **When.** A file is offered once it has stood unchanged (size and modification time) for a minute
  on its sender's clock.
- **How.** The receiver asks for a file by path and whole hash, from an offset; what has come waits
  beside its place as `.<name>.musikata-sync`, which the scan skips (R2.3.1) and A3.4's cleanup of
  `.musikata-tmp` doesn't touch, so a transfer resumes after a break; sync removes its own waiting
  files that no transfer wants. The whole file is checked against its hash before the move into
  place; a file that changed on the sender while sent fails it and is asked for again.
- **Only what changed.** A tag edit sends fields, never the file. An `outside` change makes the file
  match the sender's: where the receiver's audio is the same (its audio hash), the sender sends its
  bytes outside the audio frames, the receiver writes them around its own frames, and checks the
  result's whole hash; otherwise the whole file comes. Fields edited here that the sender hadn't
  seen are then written again, as a save of this copy's.
- **Order.** Missing files come album by album (by folder), in the sender's folder order, so an
  empty folder fills playable from its first album; the card counts what is left (R20.7).
- **Speed.** The speed limit is a token bucket over what is sent and received, given the clock.

A8.15. **Names across filesystems** (R20.17).

- **The probe** writes files in `.musikata/sync/probe/` (and, for a linked folder, hidden files in
  it, R2.3.2), removed after: `a` and `A` (case), `é` written as NFC and read back (the form kept),
  each of `\ : * ? " < > |` and a name ending in a dot or space (refused or not), and `con.txt` (a
  device name). Its answer, with the longest name the filesystem takes, is an `allow` entry for each
  folder, logged when it differs from the last one.
- **The strictest rule** is a function of every member's latest `allow`: case set aside if any copy
  sets it aside, every refused character, device names and trailing dots and spaces if any copy
  refuses them, the shortest length.
- **Names compared** are each path in NFC, folded by `str.casefold` when the rule sets case aside:
  the key under which two paths are one. A file is written under the name its sender sent, and a
  scan reads it back as its filesystem keeps it (macOS's in NFD), which keys the same.
- **A clash** (two paths of one key, or a name the rule refuses) is worked out per copy for the
  songs it would hold; such a song is set aside there (A8.17) and listed with **Rename everywhere**,
  which makes a rename under R12.1.1's replacements, logged as a `move`.

A8.16. **Room** (R20.19). The floor is the smaller of 10 % of the disk and 5 GB. A file is taken
when the free space less its size stays at or above the floor; otherwise sync stops, the card says
how much more is needed (what is left to receive, less the free space above the floor), and the free
space is asked again each minute. Pairing an empty folder uses the same function on the whole
library's size (R20.11).

A8.17. **Set aside** (R20.16). A change that can't be made (the file in use on Windows, read-only,
no trash on its drive, a name the folder can't hold) goes to `.musikata/sync/aside.json` with why
and when, and every later change to that song waits behind it. They are tried again when the song
stops playing, after each scan, at each start and on **Retry**; after a day of failing they are
listed. A `trash` is never done where there is no trash: it waits.

A8.18. **A shared folder's claim** (R20.20). `.musikata/sync/claim.json` holds the claiming
computer's id and a counter it raises each minute. A sharer reads it every minute, and takes the
claim when the counter hasn't moved for 10 minutes by its own monotonic clock, so no two computers'
clocks are ever compared. **Sync from this computer** takes it at once. Taking is writing the file
(`os.replace`) and reading it back; the claimer reads it before each batch, and one that finds
another's id stops before it writes, so two taking at once end with whichever wrote last. The
record, the log identity and the folder's sync files go with the folder, so the taker carries on the
log. The other sharer writes each save, once it ends, as an entry in a file of its own,
`.musikata/sync/shared/<computer id>.json`, whatever its history setting says (R13.3): A8.10's
`kind`, `time` and `changes`, numbered in order, the file written whole as A2.8's files are. The
claimer reads it before each scan and logs each entry it hasn't logged as that computer's
(`computer`), so a **Move to trash** there is a `trash`; the record keeps how far it has logged each
sharer's file (A8.12), and the sharer drops the entries the record says are logged. A sharer that
takes the claim logs what is left in its own file first.

A8.19. **The app's side** (R20.6 to R20.8, R20.12, R20.23). The Sync page and the card bind to
`musikata.sync`, whose texts and states are plain functions of the engine's. The tray or menu bar
icon is Qt Labs Platform's `SystemTrayIcon` with its `Menu`, native on all three platforms
(StatusNotifierItem over D-Bus on Linux), so MusiKata stays a `QGuiApplication` with no Qt Widgets;
where the desktop shows no tray, a second start brings the window back (R1.6). With **Keep running
when no window is open**, closing the window destroys the window and its QML engine and keeps the
core, the engine and the icon (`quitOnLastWindowClosed` off), and **Open** makes them again. **Start
at login** starts MusiKata with `--background`: an XDG autostart file on Linux, the `HKCU\…\Run`
value on Windows, a LaunchAgent in `~/Library/LaunchAgents` on macOS (`musikata.tray`). Both
switches are kept in the shared settings (A2.10) and shown under Settings › General (R13.2).

- **The Sync group** (R20.23) is `musikata.sync`'s model of the listings (A8.11), each part a plain
  function of a listing and this computer's id. A grid row's words are the song, then the field and
  how many computers ("on two computers", "on 3 computers"), and its pills the listing's computers.
  The panel has a row per distinct value with the pills of the computers that set it. The **pin** is
  on the row of this computer's own entry, and on none when the listing holds no entry of this
  computer's; the **check** the panel opens with is on the row whose value the folder holds, and a
  first pairing's listing checks none. The rows are ordered pinned, held, then by their latest
  entry's time, latest first. **Apply** writes the `settle` and selects the next row of the grid.
  The grid is a model whose rows the view makes only as they scroll into view, filtered by the
  search box's words and the kind chosen; under All it is a section after the library's headings,
  its first rows then "…and N more" (R2.8). The sync panel docks in the slot the Problems panel and
  Edit tags share, one of the three at a time (R2.8.1), and a sync problem's card there opens it.
- **Colours.** A computer's colour is kept with the cluster, per member in `cluster.json` (A8.9),
  from the latest `colour` entry naming it, so every copy shows the same colours and a swatch set on
  one copy reaches all. A member with none takes the colours of a fixed palette in turn, by the order
  of the cluster's joins, removed members counted, so a computer's default never changes. The
  palette is design tokens (R6.2), each kept apart from the others and from both themes' surfaces
  (R18.4). The shared settings were weighed: there each computer would keep its own choices, and one
  computer would show in a different colour on each copy.

A8.20. **How it is tested.** The owner's rule for sync: test the whole area thoroughly, cover data
patterns and their combinations as exhaustively as fast tests can, and isolate the mechanisms so
most tests aren't end to end. So each slice of sync is held to this, beside `testing.md`'s rows:

- **Each mechanism alone,** on generated data, in milliseconds: the words from given keys and
  numbers; the cluster from any set of joins and removals; the exchange from two `have`s; the merge
  from two entries; the scan's difference from a record and a folder's listing; a batch's plan from
  entries and a folder; the strictest rule from probe results; the room from sizes; the claim from
  its counter and a clock. Each mechanism's data patterns are listed in `testing.md` ("Shapes"),
  each by a test that names it.
- **A deterministic simulation** (`tests/syncsim.py`): several copies in one process, each the real
  `musikata_core.sync` logic over an in-memory folder (or a temporary one where a real filesystem is
  the point), with a fake clock per copy (each can be set off from the others) and a fake network
  that delays, reorders, drops and duplicates messages, cuts and rejoins copies, and crashes a copy
  between any two steps of a batch, restarting it from its files. All of it is driven by one seed,
  so a failure is replayed from its seed, and a seed that found a bug is kept as a test.
- **Hypothesis properties** over the simulation, with scenarios of changes generated on each copy:
  any delivery order of the same entries leaves every copy the same; an entry applied twice is
  applied once; no file leaves a copy but by **Move to trash** or a rule R20 decides (audio
  replaced, a file left unchecked), and then only into its trash; every value that loses is kept in a
  listing; fields and entry kinds a copy doesn't know survive it; joins and removals applied in any
  order give the same cluster; a crash at any step loses no change and makes no second one. They run
  tier 1's fixed examples and the weekly run's thousands (`testing.md`).
- **End to end,** few and on top: two MusiKata processes over real TLS on loopback, ports chosen by
  the system, pairing, a change each way, and a crash mid-file; the announcement on a real network
  is checked by hand (tier 3).
