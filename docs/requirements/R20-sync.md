# R20. Sync

One person's music is often one collection copied to several computers. **Sync** keeps those
copies in step: MusiKata on each computer finds the other copies of the same library, trusts only
the ones paired with it, and brings them into step whenever they can reach each other. A song
added on one, a tag fixed, a rating set or a cover changed reaches the others without anything
copied by hand. The design behind it is A8.

R20.1. **What sync is.** A **copy** is a music root (R2.1) on one computer. Copies of one library
share the library's id (`root.json`, A2.9), and only they sync with each other. Every copy holds the
whole library. Sync is off until the user turns it on (R20.6), and copies talk only to each other,
with no account, no cloud and no server or relay of MusiKata's (Principle 4). Nothing about the
library goes anywhere but to the copies paired with it. A root that can't be written (R1.5.2)
doesn't sync: the Sync page says "Music root is readonly" with **Find computers** disabled, and its
card shows no sync icon.

## Transport

R20.2. **Each computer's key.** On its first start, each computer makes a key pair and a
certificate for it (A8). The private key stays in the shared settings folder (R1.5),
never in a music folder. The computer's id stays the one it has (A2.8), and wherever a copy
trusts it, the key's fingerprint is kept beside that id. A computer whose key is lost or replaced
while its settings stay makes a new key under the same id (R20.12). One key serves every library
the computer has, and it makes a new one when it is paired again after a removal (R20.9). A
computer whose shared settings folder is lost loses its id too, and comes back as a new computer.

R20.3. **Finding each other.**

- **On the local network** a copy announces only that a MusiKata is there, with mDNS / DNS-SD,
  under a name that is random on each start. The announcement holds no library id, computer id or
  display name.
- **Paired copies recognize each other by their keys** once connected, and connect on their own
  whenever one hears the other.
- **Find computers** (R20.10) connects to each MusiKata it hears and asks its display name. A copy
  gives an unpaired caller its display name and nothing more.
- **Add by address…** reaches a copy by host and port, over a VPN or on a network that blocks
  mDNS. An address added is tried again while it can't be reached.

R20.4. **The port and the connection.**

- **A fixed port** (A8 names it), which the Sync page can change. If it is in use when sync turns
  on, the Sync page says so ("Port 22718 is in use by another app") and offers to change it;
  MusiKata never moves to another port on its own. The page shows this computer's address, ready
  to type on another one ("This computer: 192.168.1.20:22718").
- **Nothing listens or announces until sync is turned on,** and turning it off closes the port and
  stops the announcement.
- **Every connection is TLS,** each side's key checked against the fingerprint kept for it.
- **Coming and going.** An announcement heard starts a connection, and the connection and its
  heartbeat keep each copy's state: Online, or "Last seen Dec 9". A laptop that sleeps or changes
  network connects again on its own.
- **Clocks.** Copies compare clocks on connecting. Sync with a copy whose clock is more than 5
  minutes off this one's pauses, and the list of copies says "Laptop's clock is 3 hours off"
  (R20.12), since settling a conflict by the latest change relies on them (R20.21).
- **Versions.** Each side states the log format it writes on connecting (R20.13).

R20.5. **The firewall.**

- **Before sync is first turned on,** a line says "Your system may ask whether to allow incoming
  connections. Allow them on private networks so your other computers can reach this one."
- **While this computer has never been reached,** the Sync page says a firewall may be blocking
  MusiKata's port and mDNS's (UDP 5353), and so does the list of copies for a paired copy that
  can't connect.
- **On Linux** the help detects ufw or firewalld by its service and shows its command as text to
  copy; with neither, it names the ports to open. **On Windows** it adds that a home network marked
  Public should be changed to Private in Windows' network settings. MusiKata never changes the
  firewall itself.

## The Sync page, the card and running without a window

R20.6. **The Sync page,** a group of Settings (R13.12, `S06-settings-sync`), holds, in order:
**Sync** on or off; this computer's display name and address, and the port; **Unpair this
computer**, while it is paired (R20.12); **Find computers** and **Add by address…**; the list of
copies, each with its colour (R20.12); **Pause sync** / **Resume** and the speed limit (R20.19); and
the firewall help (R20.5). The line before sync is first turned on (R20.5) shows under **Sync**
until then. **Keep running when no window is open** and **Start at
login** (R20.8) are rows of Settings › General (R13.2), not of this page.

R20.7. **The card's sync icon** (R2.1.1, `L39-sync-card`). Once the library is paired, the music
folder's card in the sidebar always shows a sync icon, and clicking it opens the Sync page. Its
tooltip gives the state, and a count of what needs a look when there is one (R20.23): "Fully
synced", "Fully synced · 3 to look at", "Receiving from Desktop: 1,204 of 8,310 songs · 41 GB to
go", "Sending to Laptop: 12 songs", "Paused", "Stopped: disk nearly full. 18 GB more needed.",
"Synced by Studio-PC" (R20.20), "Desktop has a newer version. Update here to keep syncing."
(R20.13), or "No other computer reachable". A green progress line runs along the card's bottom edge
only while songs are sent or received.

R20.8. **Running without a window,** two rows of Settings › General (R13.2).

- **Keep running when no window is open** (off by default). With it on, closing the window leaves
  MusiKata running, syncing and playing, with its window released to keep memory low, and a tray
  icon (Windows, Linux) or menu bar icon (macOS) is always shown, window open or not: the sync
  icon, with the card's tooltip (R20.7), or the song while one plays ("Signal Fires · Lumen
  Drift"), and a menu of **Open**, **Play** / **Pause**, **Pause sync** / **Resume** and **Quit**.
  Open shows the window again over what plays. With it off there is no icon, and closing the
  window quits (R1.8). Where the desktop has no tray (GNOME without AppIndicator), starting
  MusiKata again brings the window back (R1.6).
- **Start at login** (off by default) starts MusiKata at login: to its icon, without its window,
  while Keep running when no window is open is on, and with its window while it is off.

## Trust

R20.9. **The cluster.** The copies of a library paired with each other are its **cluster**: one
person's library on their own computers, not a share with friends. A copy is **paired** while its
cluster holds this computer and at least one other.

- **A cluster is one library.** Trust belongs to the library, the key to the computer. A computer
  with two libraries (a USB drive's, say) pairs each one apart, and pairing for one gives no access
  to the other.
- **One cluster, not pairs.** Pairing a computer with any copy joins it to all of them, and
  unpairing it on any copy removes it from all of them. The list of copies is the same on each.
- **A cluster starts with its founding,** a record signed by the copy whose library id is kept when
  the library is first paired (R20.11). The cluster is known by its founding, and every later record
  names it.
- **Joins, removals and names are signed records,** passed between copies as they connect, and
  carried unchanged in the log (R20.13). Who is in follows from the records a copy holds, whatever
  the order they came in, so copies holding the same records list the same copies. The records are
  kept in a form every MusiKata version reads, and applied even while a copy holds entries it can't
  read.
  - An introduction is a record signed by the copy that paired the newcomer, which the newcomer
    carries and shows to any other copy.
  - A removal names the computer's key, not its id, and lists the introductions by that computer
    that the remover held when it removed it. Any other introduction by that computer is void. Its
    changes to the music stand.
  - Two removals made without seeing each other both stand. The copies then agree, and the user
    pairs the wanted one again.
  - A computer's display name is a record it signs itself, and the newest wins on every copy.
- **One key per computer** (R20.2). A removed computer makes a new key when it is paired again, so
  an old removal never catches the new pairing. The copies of its other libraries then know it by
  another key, and ask once to pair it again (R20.10, R20.12). A computer is in the cluster under
  one key at a time: another key takes its place only by pairing it again, which replaces the key
  it had.
- **Only a library with a different id joins a cluster as new.** A copy of a library in another
  cluster is unpaired there first. A copy of this library that was restored or long away is
  compared back in (R20.14), not joined.

R20.10. **Pairing.**

- **Find computers** on the Sync page lists the MusiKata copies found, by display name and address
  ("Desktop · 192.168.1.37"), and marks those already in this library's cluster "Paired". A copy
  elsewhere is reached with **Add by address…**: the address added is asked its display name too,
  listed with those found and marked "Added", and paired the same way.
- **The user picks one,** and the pairing panel opens on it (`S09-sync-pairing`). Both computers
  then show the same **three words** from EFF's short word list, English on every computer
  whatever its language (R1.10). They are made by commit, then reveal (A8), so a machine in the
  middle gets one blind guess a request, and requests cut short hold callers back: at most 11
  guesses in its first hour and 6 an hour after. The user compares the words and presses **Pair**
  on both.
- **The panel follows the pairing.** Once **Pair** is pressed there, it says "Waiting for Desktop to
  press Pair" until the other's is, then "Paired with Desktop", with the room line when this folder
  fills (R20.11), and **Done**.
- **A pairing that ends** says why in the panel, with **Close** (`S10-sync-pairing-ended`): "The
  words didn't match", "Desktop cancelled", "Desktop didn't answer", "Desktop is busy. Press Find
  computers there, then try again.", "Couldn't reach Desktop. Press Find computers there.", or what
  the folders hold (R20.11); "Couldn't pair with Desktop. Nothing changed." when the other said
  something out of turn. A side that never pressed **Pair** closes without a word. A pairing that
  ends changes nothing on either computer, unless the introducer had kept the newcomer's
  introduction: its panel then says "Laptop is listed here as paired; pairing again finishes it."
- **The request** comes up on the other computer as a dialog over whatever is open, at any time
  (`X09-pair-request`): "Pair with 'Desktop' at 192.168.1.37? It gets your whole library and can
  change it on every computer.", with the three words, **Pair** and **Cancel**. With no window open
  (R20.8), the window opens with the request on top.
  - **Cancel** is the default button, and it ignores further requests from that sender, by its key
    and by its address, for 30 minutes. A restart forgets them.
  - If a paired copy already has that name, the dialog adds "You already have a computer named
    Desktop. Is this a new one?"
  - A computer the cluster knows by another key asks "Pair 'Laptop' again at 192.168.1.41? It has a
    new key." A pairing that would replace a member's key without that question (or **Pair again**
    on its line) ends, "Studio-PC has a new key. Pair it again." on this computer and "Laptop knows
    this computer by another key." on the other.
  - One request at a time. While this computer is pairing, another computer's request is answered
    "busy". A request unanswered for a minute closes, and pressing **Find computers** on this
    computer replaces a request from another. When two computers ask each other at once, one of the
    two pairings goes on, the same one on both.
  - **Requests cut short hold callers back.** After a request that ends before its words are
    confirmed, and not by the user here, every computer not paired with this library is answered
    "busy" for 10 seconds, doubling each time one so ends, up to 10 minutes. A pairing done, or
    **Find computers** or **Pair** pressed here, starts it over.
- **An unpaired computer learns only the other's display name** before the words are confirmed;
  the library's size and counts come after.
- **Pairing is done once the newcomer holds its introduction** (R20.9). Until then nothing has
  changed on the newcomer, and pairing again is harmless, with a copy paired already too.
- **The first start** picks the music folder as R2.1 says, and its last step asks "Have MusiKata on
  another computer? Pair with it to keep your library in step.", with **Find computers** and **Not
  now** (`X10-first-run-pair`). It is the Sync page's pairing, and turns sync on: **Find
  computers** lists what it finds under the question, a pick opens the same panel over the step,
  **Done** opens the library, and a pairing that ends goes back to the step.

R20.11. **What pairing does, by what the folders hold,** decided once both computers have pressed
**Pair**, before anything is written.

- **An empty folder,** one holding no file the scan wouldn't skip (R2.3.1), takes the other copy's
  library id and fills with its library (R20.18). When both folders are empty and neither is paired,
  the library id of the computer where **Find computers** was pressed is kept.
- **Room.** An empty folder pairs only if the room rule (R20.19) would still hold once the whole
  library has arrived. The panel then shows the size needed beside the free space, after "Paired"
  ("Paired with Desktop: 212 GB needed, 640 GB free"). Otherwise the pairing ends before anything
  is written, both computers saying "212 GB needed, 180 GB free", the one to fill adding "There
  isn't room here for Desktop's library. Nothing was written." and the other "There isn't room on
  Laptop for this library. Nothing was written." A disk that fills later stops sync by the room
  rule.
- **A copy of the same library** (the same id) is checked against its song record (R20.14), then
  synced or compared back in.
- **A folder holding a different library** is the first pairing of R20.22. Until #180 builds it,
  the pairing ends after the words, both computers saying "This folder holds another library.
  Pairing it with Desktop's comes in a later version."
- **A library in another cluster** ends the pairing after the words: its computer says "This
  folder's library syncs with other computers. Unpair it there first.", and the other "Laptop's
  library syncs with other computers."
- **When neither copy is paired,** the one whose library id is kept founds the cluster (R20.9), and
  the other joins it.
- **Two copies of one cluster** are paired already only when each holds the other in; otherwise
  each is told why, "Desktop unpaired this computer. Find computers pairs it again." on a computer
  unpaired while away (which is told then, R20.12), "Studio-PC isn't paired here." on the other.
- **A key unpaired or replaced** is never paired in again: the pairing ends, "Desktop unpaired this
  computer. Find computers pairs it again." on it, told then, and "Laptop was unpaired here." on
  the other; it pairs again with a new key (R20.9).

R20.12. **The list of copies, and keys.**

- **The Sync page lists the cluster's copies:** each one's name, Online or "Last seen Dec 9", how
  far behind it is ("12 songs to send"), and **Unpair**. A copy's line also says when its clock is
  off (R20.4), when a firewall may be blocking it (R20.5), when it is too far behind and being
  compared back in (R20.14), and when it writes a newer log format (R20.13). The page says that
  unpairing doesn't take the music off that computer.
- **A known computer with a new key** is refused, and its line says "Laptop has a new key. Pair it
  again." Pairing it again replaces the key in place, keeping its id, plays and history.
- **Pair again,** on the line of a key refused as new (`S06-settings-sync`), finds that computer by
  its key among the copies heard; failing that, it tries the address it called from on this
  computer's own port; failing that, it says "Couldn't reach Laptop. Press Find computers there."
- **A computer whose shared settings folder was lost** comes back as a new computer, and its old
  line stays until it is unpaired.
- **Unpair** asks first ("Unpair Laptop? It takes Laptop out of sync on every copy. The music stays
  on Laptop.", `S12-sync-unpair`), then removes the computer from the cluster on every copy as each
  hears of it, and works while that computer is away.
- **A removed computer is told** when it next calls a copy, or when the copy that removed it calls
  it, as that copy does until the removed computer holds the removal: the refusal carries the signed
  removal, which it checks against its own records (R20.9). It then stops calling, its card's sync
  icon goes, and its Sync page says, in the list's place, "Desktop unpaired this computer on Dec 11.
  It no longer syncs with the others. The music stays here; Find computers pairs it again."
  (`S11-sync-unpaired`). Two computers that unpaired each other without hearing of it are each told
  so.
- **A pairing that came too late is told too.** A computer paired by a copy that was unpaired before
  that pairing reached the others is refused by them, and the refusal carries the removal that
  voids its pairing, which it checks the same way. It then stops calling, its card's sync icon goes,
  and its Sync page says, in the list's place, "Laptop was unpaired before its pairing of this
  computer reached Studio-PC. Find computers pairs it again." (the computer that paired it, and the
  one that unpaired that computer).
- **Unpair this computer,** a row after Name and port while the library is paired, asks first
  ("Unpair this computer? It stops syncing with Desktop, Studio-PC and Media-PC. The music stays
  here.", `S12-sync-unpair`), and takes this computer out of the cluster on every copy, as each
  hears of it. Its calls carry the removal until a copy holds it, even when this computer's key is
  lost and made again meanwhile. Its Sync page then says, in the list's place, "This computer left
  sync on Dec 11. The music stays here; Find computers pairs it again."
- **Each notice closes with an ×** at its top right. It lasts across restarts until closed, and goes
  when the computer is paired again.
- **Each computer's colour.** Each copy's line has a colour swatch, which sets the colour of that
  computer's pill in Sync's listings (R20.23), the same on every copy. By default each computer has
  a colour of its own, from a set chosen to stay apart from each other in the dark and the light
  theme (R6.2).

## Syncing

R20.13. **The log.** Each library keeps a **sync log** while it is paired, apart from the change
history (R4.9).

- **Every change is an entry,** numbered in order per log identity (R20.14): saves made in
  MusiKata, changes a scan finds (another program's edits, files added, moved or removed by hand),
  playlist changes, ratings, dismissals (R20.24), the folder's settings and its exclusions, the
  cluster's records (R20.9), the computers' colours (R20.12), and choices made on listings (R20.23).
  `ratings.json`, `ignored.json` and the root's `settings.json` travel as entries, never as files.
- **A save is logged once it has finished,** with only what it actually wrote. Its change history
  entry is still written first, for Undo (A3.5).
- **Copies tell each other how far they have seen each log** ("Desktop's up to 1,204, Laptop's up
  to 57"), with a fingerprint of the last entry seen, and send what is missing.
- **Each entry notes how far its copy had seen the others,** so two changes made without seeing
  each other are known for sure (R20.21).
- **Entries are kept until every paired copy has seen them,** for at most a year. A copy away
  longer is too far behind, and is compared back in (R20.14).
- **Only the log travels.** The change history's own entries are never copied from one copy to
  another, so no change shows twice.
- **Versions.** A copy that meets entries in a log format it can't read holds that computer's
  changes unseen, and its line in the list of copies and the card's tooltip say "Desktop has a
  newer version. Update here to keep syncing." The cluster's records are read by every version.
- **Changes a scan finds** show in Change history ("Found on Desktop: 3 songs added"), undoable
  where an old value is known.

R20.14. **The song record.** Each music folder keeps a **song record** in its own `.musikata`
(R1.5): per song, its path, its audio hash (A2.3) and a fingerprint of everything in the file that
isn't sound; and with them the folder's entry counter, its log identity, and how far it has seen
each copy. It belongs to the folder, not the computer: a shared folder's goes with its claim
(R20.20), and two copies of one library on one computer each keep their own.

- **Before logging what a scan finds, a copy checks its record** against what the other copies
  hold of it. A record that is missing, behind what the others hold, or shared by two running copies
  (their last-entry fingerprints disagree), and a folder never synced on this computer, log nothing
  from the scan. The folder takes a fresh log identity and is compared song by song with another
  copy, as the first pairing does (R20.22), with no question and no id step, and its line in the list
  of copies says why. This covers a folder restored from a backup, a cloned computer and a copied
  folder. A shared folder taken over by its claim (R20.20) is not "never synced".
- **A library's id changes only by pairing** (A2.9).
- **The record is written** whole, as the root's own files are (A2.8), at most once a minute and
  never on the window's thread, and also in the same step as each batch sync applies (R20.16,
  A8.12, A8.13).

R20.15. **What moves.**

| Change | How it travels |
|---|---|
| A new file (a song, cover, lyrics, cue sheet, booklet or playlist: every file under the folder the scan doesn't skip, R2.3.1) | Whole, once it has stood unchanged for a minute; resumable; checked by a hash of the whole file |
| A tag edit, a rating written into the file included | Only the fields changed, written into the file there |
| A change outside MusiKata's fields (ReplayGain, another program's private frames) | The file is made to match the sender's, sending only the part that isn't sound where it can; fields edited on this copy that the sender hadn't seen are then written again |
| The audio replaced at one path (a better rip) | The new file is sent, and each copy moves its old one to its trash |
| A move or rename | Found by the audio hash and done as a move, never sent again |
| **Move to trash** in MusiKata (R2.11) | A delete: each copy moves the file to its own trash (Principle 5) |
| A song or file a scan finds missing | Not a delete: listed on every copy (R20.23), with **Move to trash on every computer** and **Send back to Desktop** (the computer whose scan found it missing); past 20 songs in one scan, one row for them all (R20.16) |
| **Exclude** (R2.11.1) | The exclusion travels, and no file is touched |
| A smart playlist (R8.9) | Its rule only; each copy works out its songs. A song's added time travels with it, so "added in the last 30 days" means the same everywhere |
| An ordinary playlist (R8.1) | Its changes (songs added, removed or moved) as entries, merged entry by entry |
| A computer's own files, `<computer id>/` (plays, what was playing) | Copied whole: each has one writer |

A playlist file travels whole only as a new file. Once it has arrived it changes only by entries: an
ordinary playlist's edits, even those made by hand in the file, as songs added, removed or moved,
and a smart playlist's as its rule. The songs a smart playlist lists are never logged; each copy
works them out.

R20.16. **Applying what arrives.**

- **Changes apply as they come, without a preview** (Principle 2): a change previewed on the copy
  where it was made isn't previewed again on the others.
- **Each batch received is one change history entry** on the copy that received it ("From Laptop:
  tags of 12 songs, 3 songs added"), shown only there.
- **Undo.** Ctrl+Z / Cmd+Z undoes only this computer's own latest save (R4.9). A received batch is
  undone from Change history, and undoing one that added songs asks first, saying it removes them
  on every copy. An undo is itself a change, and syncs.
- **Many deletes.** When one computer's deletes waiting to be applied here pass 20 songs, they wait,
  listed once (R20.23: "Laptop removed 1,204 songs") with **Move to trash** and **Keep them**,
  settled once on any copy. **Keep them** sends the songs back to every copy.
- **Many songs missing.** When one scan on one computer finds more than 20 songs missing (R20.15),
  they are one row (R20.23: "Desktop is missing 1,200 songs"), whose panel lists the songs over
  **Move to trash on every computer** and **Send back to Desktop**; the choice is applied once, to
  them all, on any copy. Fewer are a row each.
- **Receiving a file.** What has arrived of a file waits beside its place under a name the scan
  and A3.4's cleanup of leftovers skip, and is checked whole before it is moved into place. The
  batch's own record is written first, so a crash never leaves the scan taking sync's writes for the
  user's. A file that changed on the sender while it was being sent is sent again. Changes are
  applied only between scans, through the same writer as saves (A3.4).
- **A change that can't be applied** (the file is playing on Windows, is read-only, is on a drive
  with no trash, or has a name this folder can't hold) is set aside in the folder's `.musikata`,
  and the rest flows on. Later changes to the same song wait behind it. It is tried again when the
  song stops playing, after a scan and at each start, and after a day it is listed (R20.23:
  "Couldn't apply: 2 changes from Laptop"), saying why, with **Retry** and, for a name, **Rename
  everywhere**. A delete is never done on a drive with no trash.
- **The folder must be there.** Sync writes nothing unless the folder's `root.json` with the paired
  library id can be read, checked before each batch, so an empty mount point is never filled
  (R2.10).

R20.17. **File names.**

- **Each music folder's filesystem is probed** when it opens and whenever it is found at another
  path, and so is each linked folder's (R2.3.2): whether names that differ only in case are
  different files, which Unicode form it keeps, and which characters it refuses. The probe writes
  its files in `.musikata`, or for a linked folder inside it under a name the scan skips, and
  removes them after.
- **Each copy tells the others what its folders allow,** and the strictest rule in the cluster
  applies. Only if every copy tells case apart do `ABBA/` and `Abba/` live side by side.
- **Paths are compared in one Unicode form,** and each copy writes the form its filesystem returns.
- **A song some copy can't name** is set aside there (R20.16) and listed (R20.23: "Can't be named
  on Laptop: 14 songs") with **Rename everywhere**, which renames with R12.1.1's replacements as an
  ordinary rename that syncs. A stricter copy joining has its clashes listed when it pairs.

R20.18. **Filling an empty folder.** Songs show up as they arrive and play at once. They come a
whole album at a time, in the sender's folder order, and the card's tooltip and progress line show
how far it has got (R20.7).

R20.19. **Room, pause and speed.**

- **The room rule.** Sync never fills a disk past 10 % free, or 5 GB if that is less, checked before
  each file. At that floor it stops, the card's tooltip says how much more room is needed ("Stopped:
  disk nearly full. 18 GB more needed."), and it carries on by itself once there is room.
- **Pause sync** / **Resume**, on the Sync page and in the tray or menu bar menu (R20.8), stop and
  restart sending and receiving. The tooltip then says "Paused", and a pause lasts across restarts.
- **A speed limit** on the Sync page (off by default), such as 5 MB/s.

R20.20. **A folder shared by two computers** (A2.8).

- **One computer syncs a shared folder at a time.** It claims the folder in its `.musikata` with
  its computer id, renews the claim while it runs, and reads it again before each batch.
- **The other shows "Synced by Studio-PC"** in its sync icon's tooltip and sends and receives
  nothing itself. It always writes its saves as log entries in a file of its own in the folder's
  `.musikata`, whatever its history setting (R13.3), and the claimer logs them as that computer's,
  so its **Move to trash** stays a delete.
- **A claim unrenewed for 10 minutes,** timed on the taker's own clock, can be taken over by a
  paired computer sharing the folder, and **Sync from this computer** on the Sync page takes it at
  once. The song record and log identity go with the claim.

## Conflicts

R20.21. **Changes made without seeing each other** are settled at once, the same way on every copy,
and what a person might want back is listed (R20.23). "Latest" is by the copies' clocks, which R20.4
keeps within 5 minutes of each other.

| Disagreement | Settled as | Listed as, with |
|---|---|---|
| Different fields of one song changed on two copies | Both land, field by field | Not listed |
| The same field set two ways (a rating too) | The latest change wins everywhere | "Year changed on two computers", a row per value |
| Two different files at one path, added or moved there | Both kept; the later renamed with its computer's name ("01 Glass Harbor (Laptop).flac") | "Two files for one song", a checkbox per file: those left unchecked go to the trash everywhere |
| Moved or renamed two ways | The latest move wins everywhere | "Moved on two computers", a row per place |
| Moved to the trash on one, changed on another | The change wins; the song stays, and goes back to the copy that removed it, with the change (Principle 5) | "Moved to trash on Desktop, edited on Laptop" ("moved", "replaced", as the other change was): the change, or **Moved to trash** (everywhere) |

- **Three or more computers** in one disagreement are one listing with every value, not a listing
  per pair.
- **Only changes made apart are listed.** A value that a later change replaced after seeing it is
  not listed.
- **Two files at one path,** whether added or moved there: the later is renamed with its computer's
  name. Identical files (the same hash of the whole file) are one file, which counts from its
  earliest add.
- **The plain name comes back.** When the file under the plain name goes to the trash, a renamed
  file kept takes the plain name back on every copy; of several kept, the earliest added takes it.
- **The same two saves over several songs** (an album's year set two ways) are one listing, and each
  value's row says the songs it covers. A song only one of the saves touched takes its value, and is
  not listed.
- **A listing per field.** Two fields of one song set two ways are two listings, each linking the
  other (R20.23); a song's place, its trash and its files at one path are a listing each.

Each listing holds every value itself, so a value that lost is never kept only in the change
history, which may be off or expired (R4.9, R13.3).

R20.22. **The first pairing of different libraries.** Two folders holding different libraries
(copies made before MusiKata, copied without `.musikata`, or set up apart on each computer) become
one library when paired, which is likely a user's first use of sync. The same comparison brings
back a copy whose song record can't be trusted (R20.14).

- **For different libraries, it starts with a question naming both** ("Desktop's library: 8,310
  songs. This one: 8,122. Make them one library?"), and the two then share the library id of the
  copy that asked.
- **What agrees, and the songs missing on either side** (matched by path and audio hash), sync at
  once, under the room rule (R20.19). Nothing is deleted and nothing is overwritten.
- **Each song that differs,** in its tags or its place, is listed (R20.23, `L41-attention-differs`),
  a row per song and field or place ("Neap Tide · Lumen Drift: Title differs between Desktop and
  Laptop"), each settled alone.
- **One row for the pairing,** "Desktop and Laptop differ · 214 songs", settles them all: its panel
  has two rows, Desktop's and Laptop's "for every song still listed", and **Apply** applies the one
  chosen once, as one Change history entry that Undo reverses.
- **Nothing is checked** when such a panel opens, as no value is held by both copies, and **Apply**
  waits for a choice.
- **Until a song is settled,** each copy keeps its own version, and that song doesn't sync.

R20.23. **The Sync group in Needs attention** (R2.8, `L40-attention-sync`), on every copy, lists
the conflicts of R20.21, the differing songs of R20.22, songs missing (R20.15), many deletes
(R20.16), changes that couldn't be applied (R20.16) and names a copy can't hold (R20.17).

- **The Sync chip,** clicked, chooses Sync and opens a menu of All and each kind, each with its
  count; the chip then names the kind chosen, with its count.
- **Under the Sync chip every row is listed,** each made only as it scrolls into view, so a grid of
  thousands opens as quickly as one of three. The search box (R2.7) narrows it to the rows whose
  song matches, and the kind menu to one kind; narrowed, the line's right end says how many rows
  are left of all ("24 of 1,214") where R2.8 puts the songs' count.
- **Under All** (R2.8), the grid is a section after the library's headings, in the chips' order:
  its heading ("Sync · 8") over its first few rows, then "…and N more", which lists the rest in
  place. Each row counts as one problem, in the sidebar's count, the chips and the Sync chip's menu.
- **A grid, one problem per row,** in words: the song, then the problem ("Small Hours · Lumen
  Drift: Year changed on two computers"; past two, a count: "Year changed on 3 computers"), and the
  pills of the computers involved at its right end. A row is one line where it fits, and otherwise
  the song over the problem. Rows have no buttons, there is no choice for all, and a sync listing has
  no **Ignore**.
- **Clicking a row opens its panel,** docked on the right where the Problems panel opens (R2.8.1),
  on that problem only, as **Settle…** on its card in the song's Problems panel does, one panel
  there at a time (R2.8.1): the song's cover, title, artist and file; the problem; the song's other
  problems as "Also:" links; and **a row per distinct value**, drawn as what it is (text; a rating in
  stars; a cover as its thumbnail; a place as its folder, a link; a file as its name, length, format
  and size, with ▶; "Moved to trash" with the trash glyph), with a pill per computer that chose it,
  the computer's name in its colour (R20.12). The value from before the changes has no row.
- **The pin** (a map pin) marks this computer's own choice, and is only ever beside its own pill; a
  computer that took no part has none. **The check** the panel opens with is on the value every
  computer holds.
- **The rows' order:** the pinned row, then the row every computer holds, then the rest, latest
  change first.
- **Choosing.** A round mark where one row can be chosen; for files at one path a checkbox per file,
  a file left unchecked going to every computer's trash, and **Apply** needs one checked. **Apply**,
  at the panel's bottom right, settles the problem and selects the next row.
- **Listings that aren't conflicts** (songs missing, changes that couldn't be applied, names a copy
  can't hold) are a row per song, each settled alone with its own choices; many deletes stay one row
  for their batch ("Laptop removed 1,204 songs"), and so do more than 20 songs one scan found
  missing ("Desktop is missing 1,200 songs", R20.16).
- **Settling a listing on any copy settles it everywhere,** as the choice travels in the log. So
  does fixing it by hand, such as a third title typed in Edit tags. Settled two ways on two copies
  while apart, the later choice wins, and it is listed again, between the two choices.
- **Each choice is a change history entry,** so it can be undone.
- The card's tooltip counts them (R20.7).

R20.24. **Dismissals on every copy.** A problem dismissed in Needs attention (R2.8) is dismissed
on every copy. A dismissal names the song by its audio hash and a fingerprint of its tags, not the
file's modification time, which differs on every copy; a real change to the tags still brings the
problem back. A file with no audio hash or no tags (one that can't be read, or with the wrong
extension) is named by its size and a hash of the whole file, and a cover problem's fingerprint
includes the cover.

**Not now:** a copy that holds only part of the library.
