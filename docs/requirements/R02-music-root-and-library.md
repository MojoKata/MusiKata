# R2. The music root and the library

R2.1. **The music root.** MusiKata's library is one folder and everything under it. On the first
start (mockup `X01-first-run`) the user drops a folder onto the window, chooses one, or takes the
platform's music folder (`~/Music`, `%USERPROFILE%\Music`). Settings opens there too, its shared
groups working (R13.1). That folder is the configured root, changed in Settings (R13.2); changing
it opens the other root's library, with its own `.musikata` folder (R1.5), and scans it. The first
start's last step asks whether MusiKata is on another computer, to pair with it (R20.10).

R2.1.2. **A root for one run.** `musikata --root PATH` makes PATH the music root for that run
only, and leaves the setting as it is. The window's title then names the root ("MusiKata —
/media/usb/Music"), so a library that isn't the usual one is never mistaken for it.

R2.1.1. The root's card at the bottom of the sidebar shows its path, the number of songs and
albums, the space they take and a dot: green when the library is up to date, turning while a
scan runs, amber when something couldn't be read (its tooltip says what, and links to R14). Once
the library is paired, it also shows a sync icon, with its state in its tooltip, and a green line
along its bottom while syncing (R20.7).

R2.2. **File kinds.** MusiKata plays and tags MP3, FLAC, M4A (AAC and ALAC), Ogg Vorbis, Opus,
WAV and AIFF. WAV files are played but their tags are limited to what their RIFF `INFO` and ID3
chunks hold. Other files under the root are ignored, except images (R5) and playlists (R8).

R2.3. **Scanning.** On start, and when asked (⋮ › **Rescan library**), MusiKata walks the root.
It reads a file's tags only when its size or modification time changed since the last scan, so
a scan of an unchanged library of 10,000 songs takes seconds. A file that couldn't be read is read
again by every scan, a whole one or a folder's, since what stopped it, such as its permissions, is
often fixed without changing the file. Every file read is first looked at by its first bytes: one
whose bytes are another of R2.2's kinds than its extension says isn't read as the kind its name
says, but listed as a file with the wrong extension (R2.8). A WAV file holding MP3 audio is an MP3
file, its tags and length read as an MP3's. The songs a library had before it
looked at them are looked at once, in the background between scans, by their first bytes alone.
A first scan shows its progress in the root's card and fills the views as it goes.

R2.3.1. Hidden files and folders (a leading `.` on Linux and macOS, the hidden attribute on
Windows) are skipped, and so is any folder holding a file named `.musikataignore`. The root's
`.musikata` folder is never part of the library.

R2.3.2. **Links.** Symbolic links (Linux, macOS) and junctions (Windows) inside the root are
followed like folders, so a folder on another drive joins the library by a link. A link leading
back to a folder already walked is skipped, and the log says so.

R2.4. **Watching.** While MusiKata runs, files added, changed, moved or removed under the root, by
MusiKata or anything else, appear in the library within seconds. When the platform can't watch
that many folders, MusiKata rescans when its window gains focus instead, and says so in the log.

R2.5. **Songs, albums and artists.**

R2.5.1. A **song** is one audio file. Its identity in the database is its path under the root,
and a song moved by MusiKata (R12) keeps its play count and history.

R2.5.2. An **album** is the songs that share an album artist and an album title. A song without an
album artist uses its artist. Songs with the same album title in different folders are one album
only when their album artist matches; otherwise they are two albums of the same name.

R2.5.3. A **compilation** is an album whose songs have different artists and the compilation flag
(`TCMP`, `COMPILATION`, `cpil`), or whose album artist is "Various Artists". It is listed once,
under its album artist.

R2.5.4. An **artist** is anyone named as a song's artist or album artist. Names that differ only
in case are shown as one and reported in Needs attention (R2.8).

R2.6. **The library views,** chosen in the sidebar (R6.3):

- **Albums** (`L01-albums`): a grid of covers with the title, artist and year under each, filter
  chips for the most common genres, and a list mode. A double click on an album (a click, with
  Open on double-click off, R6.12.2) opens its page (`L02-album`): the cover, title, artist, year,
  genre, number of songs, length and format; Play, Shuffle, Edit tags, Album art; chips for the album's state (art embedded in all songs,
  `cover.jpg` present, tags match the path); and its songs.
- **Artists**: a grid of artists with a mosaic of their covers; an artist's page, opened as an
  album's is (R6.12.2), lists their albums, then songs on others' albums.
- **Songs** (`L03-songs-bulk-edit`): every song in a table: track, title, artist, album, genre,
  year, rating, length; columns can be shown, hidden, resized and sorted. Rows are selected with
  a click, Ctrl-click / Cmd-click, Shift-click and their checkboxes.
- **Genres**: R9.
- **Folders** (`L04-folders` to `L08-folder-songs`): the folders under the music root, shown with
  their covers the way Albums shows albums, and the files in them with their tags and whether
  they match their path (R3). It is the view for working on files as files: R2.9.
- **Needs attention**: R2.8.

R2.6.1. **The cover of what's playing** (`L20-playing-covers`). Wherever songs are listed or
presented, the cover of what's playing takes the mini player's Cover look (R15.3), sized to the
cover: the spectrum's bars along its foot, and the green progress line (`progress`, R6.2) on its
bottom edge. That is an album's tile in Albums and on an artist's or a genre's page, the album
page's cover, Folders' tiles, cards and list rows (R2.9.4), Albums' list rows, and a playlist's song
rows (R8.2); not the mini player or Now Playing, which have their own. The outline of what's
playing stays, and on a Folders tile the bars take the place of its small playing mark. A cover
56 px or larger has as many bars as fit, up to 28; a smaller one has only the line. The bars are
black or white at about 75 % opacity, whichever reads better on the cover's bottom strip, each
with a faint 1 px halo in the other. Paused, each bar drops to a 2 px stub and stays still, and the
line stays where it stopped. With Reduce motion on (R18.5) there are no bars, only the line.

R2.6.2. **Grids** (#148). Every grid of tiles (Albums, Artists, an artist's and a genre's albums,
Genres, and Folders' image modes, R2.9.4) is laid out as a file manager lays out its icons. Each
view mode has one tile size, which the Text size scales with the rest of the interface (R13.8). The
rows wrap to fit the window, as many tiles to a row as fit, and the room left over stays at the
row's end rather than stretching the tiles. The arrow keys step across the columns the grid has
(R6.9).

R2.6.3. **Disc headings** (#166). Where an album's songs are listed by disc and track, on its
page and among a folder's songs in Folders' List (R2.9.4), a heading **"Disc 1 of 2"** sits over
each disc's songs when they are on more than one disc. A song with no disc number counts as disc 1.
The "of 2" is the Disc total tag, else the highest disc number among them. Each heading stays in
view while its disc's songs do, as the queue's headings do (R11.4.3): it leaves its place over the
disc's first row only to stay at the top of the list, never the room its disc takes, and goes with
the disc's last row. Folders' image modes, an artist's page, Songs, a genre's page and playlists
have no disc headings.

R2.7. **Search.** The header's search box (`/` to focus it) filters the current view as the user
types, matching title, artist, album, album artist, genre, year and file name, ignoring case and
accents. A field narrows a term three ways: with `:` the field contains it, ignoring case and
accents (`artist:lumen`); with `=` its whole value is the term, ignoring case and accents
(`artist="Lumen drift"`); with `==` its whole value is exactly the term, case, accents and spacing
as written (`artist=="Lumen drift"`). Every field takes all three: `title`, `artist` (the album
artist too), `albumartist`, `album`, `genre` (any one of a song's), `year` and `file` (its name),
the value quoted when it holds a space. `rating:` and `year:` compare too, keeping their colon
(`rating:>=4`, `year:<2000`), and `rating=4` or `year=2021` is that number. Plain words and
fields combine, a song meeting all of them.

R2.8. **Needs attention.** A page of what MusiKata can help fix, as `L09-needs-attention` draws
it, with its count in the sidebar. Each problem is a heading: its glyph, a short line ("Signal
Fires · 3 files"), and its fixes as icons at its right edge, the Problems panel's (R2.8.1), Ignore
last. The problems and their fixes:

- Tags that differ from the path, or are missing where the path gives them (R3): **Infer…**.
- An album whose songs differ in album, album artist, year, genre or cover: **Edit tags** or
  **Look up…**.
- Names that differ only in case or spacing (artists, albums, genres, R9.5): **Merge…**.
- The same song more than once (R2.12): **Review…**.
- Tags in the wrong text encoding (R4.10): **Fix encoding…**.
- Files whose tags and path say nothing of what they are: **Identify…** (R16.6).
- Files that couldn't be read: **Retry**, which reads the file again at once, **Show in folder**
  and **Move to trash** (R2.11); the Problems panel says what is wrong in a short sentence that
  names no program, over the exact error to select or copy (R2.8.1).
- Files whose bytes are another kind than their extension says ("An M4A file named .mp3"):
  **Rename**, which gives each its kind's extension (`.mp3`, `.flac`, `.m4a`, `.ogg`, `.opus`,
  `.wav` or `.aiff`) as one change that Undo reverses; the song keeps its plays, rating and
  playlists, and joins the library. A file whose new name another file has is left alone, its row
  saying so in amber ("Signal Fires.m4a already exists"). While the music folder is read-only,
  Rename waits, saying why.

The suggestions are listed under their own chip only: no cover, or a cover smaller than 500 × 500
(R5.6), with **Album art…** and **Find covers…** (R16.4.1); an album kept as one file with a
`.cue` sheet, which plays as one song (splitting it into tracks is
[#3](https://github.com/MojoKata/MusiKata/issues/3)).

Under each heading are the songs it is about, a row each with its checkbox, title, artist, and
album or folder: the first few, then "…and N more", which lists the rest in place. A name spelled
several ways shows one song of each spelling first. A song with two problems is listed under both.
A row is made only as it scrolls into view, so a heading over thousands of songs opens as quickly
as one over three. A folder in a row is a link, drawn as the copies' folders in Review… (R2.12):
underlined under the pointer, its full path in its tooltip; a click opens Folders with the file
selected, and Back returns (R6.11). Under "Album's songs differ in …", the album's place holds the
song's own values for the fields the album differs in, in the fields' order ("Various Artists ·
2019 · Rock"), a small cover first when the cover differs, as `L36-attention-values` draws it. A
value most of the album's songs don't share is amber, its tooltip saying what most of them say
("Most of the album says 2021"), and the heading's album is a link to its page ("Go to this
album"). Under "Tags differ from the path", the album's place holds the tag's value, then the
path's ("2012 → 2021"). A double click on a song's row opens the Problems panel on it (R2.8.1). Its
▶, at the row's right end under the pointer, on the current row and while its preview plays or is
paused partway, previews that song (R7.11). On a file that can't play, one that couldn't be read or has the wrong
extension, the ▶ is faded and does nothing, its tooltip saying why ("Files that couldn't be read
don't play", "Files with the wrong extension don't play until renamed"). The rows carry no marks
(R2.8.2), and selecting a song doesn't open the panel.

A song's own problem is one heading of its kind, its songs under it: every file that couldn't be
read ("Couldn't be read · 50 files"), every file with the wrong extension ("Wrong extension · 12
files"), every song in the wrong encoding ("Wrong encoding · 12 songs") and every file whose tags and path say nothing ("Tags and path say nothing · 7 files").
The heading's fix acts on all of them: Retry reads every file again, Rename renames every file whose
new name is free ("Rename 12 files to the correct extension for their format"), Fix encoding…
opens over all its songs, and Identify… on all its files; Show in folder and Move to trash are each
file's own, in its row's menu and the Problems panel.
Its Ignore ignores all of them, its tooltip saying how many ("Ignore all 50 files until they
change"), and under Ignored its Restore brings them all back; a song's own card in the Problems
panel ignores that song only (R2.8.1).

The chips across the top, on one line that scrolls sideways as Albums' genre chips do, filter the
page, each a word and how many problems it lists ("All (57)",
a chip at 0 its word alone), its tooltip saying what it lists: **All** (the problems), **Copies**,
**Names**, **Paths**, **Encoding**, **Unreadable**, **Extensions**, **Unnamed** and **Albums**,
and **Sync** while the library is paired (R20.23); then **Suggestions** and **Ignored**. They are the one exception to a pill's single word with its count
left to its tooltip. **Sync**, clicked, also opens a menu of All and each kind of sync's problems,
each with its count, and then names the kind chosen, with its count, as every chip keeps its count
(R20.23). Under **Sync** the problems are a grid, a row each, and a row opens its panel on the right
in place of the Problems panel, as R20.23 says, not headings with their songs. Under **All**, the
library's headings come first, then a **Sync** section, in the chips' order: its heading ("Sync ·
8") over the grid's first 3 rows, then "…and N more", which lists the rest in place, as a
heading's songs do (`L40-attention-sync`'s inset). At the line's right
end, outside what scrolls, are the songs the chosen chip's
problems are about ("212 songs", "1 song"); under **Sync** narrowed by the search box or the kind
menu, how many rows are left of all ("24 of 1,214", R20.23). Songs are selected as in Songs (R2.6), a song selected wherever it is listed,
and the Problems panel, once open, follows the selection. A song's row opens
the right-click menu a song has in Songs and Folders, as does the Menu key on the current row
(R18.2): Play next, Add to queue, the playlists, Edit tags, Problems, Infer…, Organize…, Show in
folder, Album art… and Move to trash, for the row's song or the selection it is in (R7.2). The
selection bar says how many songs, then the actions that fit them, each an icon: Play, Infer…,
Edit tags, Album art…, Find covers… (for their albums), Retry (for files that couldn't be read),
Rename (for files with the wrong extension), Identify… and Fix encoding…, then ×. A fix in bulk is a chip, Ctrl+A and the action: Suggestions, Ctrl+A and Find
covers… look up every album that lacks a cover.

The sidebar's count is the problems, not their songs, the suggestions or the problems ignored,
a kind's one heading counting as one problem across its songs, and each sync row as one, as in
the chips and the Sync chip's menu (R20.23); its
tooltip says "14 problems across 427 songs", and the page's header is its title alone. A problem the user dismisses (**Ignore**) stays dismissed until the file changes,
listed under **Ignored** with **Restore** ("Show this problem again"), which brings the
problem and its marks back on every computer sharing the music folder. A paired library's
dismissals and restores reach every copy, each naming its song by sound and tags, not by the
file's modification time (R20.24). A playlist's entry whose
file is missing is its playlist's (R8.7). Each problem's fix is reached from its songs too, in the
Problems panel (R2.8.1), and a song with a problem is marked where the library lists it (R2.8.2).

R2.8.1. **The Problems panel.** What needs attention in a song shows in a panel docked on the right
where Edit tags opens (R4.2), as `L29-problems-copies-b`, `L31-problems-group` and
`L34-problems-unreadable` draw it. One panel shows there at a time, this one, Edit tags or a sync
problem's panel (R20.23): opening one closes the one open, Edit tags asking first when its changes
aren't saved. It opens from a song's mark (R2.8.2), from
**Problems** in a song's right-click menu when the song has a problem or a suggestion or belongs
to a group problem, from a double click on a song's row in Needs attention (R2.8), and with Ctrl+I (Cmd+I on macOS) or F4, which close it again too, their key
named in the mark's and the menu entry's tooltips. It follows the selection in Folders, Songs, and an album's, an artist's and a
genre's page, and in Needs attention; with several songs selected it shows the one clicked last and says how many are
selected.

- **The song:** its cover, title, artist and file.
- **Each problem** is a card (`L35-problems-cards`): its glyph (amber, red for a file that
  couldn't be read), a heading, a line or two, its fixes and **Ignore**, whose tooltip says what it
  covers ("Ignore for all 415 songs with these spellings"). The suggestions (no cover, a cover
  under 500 × 500, an album in one file) follow under their heading, drawn quieter, with no Ignore.
- **A sync problem** of the song (R20.23) is a card of one line, the problem in words ("Year
  changed on two computers"; for a row that holds many songs, "Laptop removed 1,204 songs, this one
  among them"), with **Settle…**, the sync glyph, its words in its tooltip as every fix's are,
  which opens that problem's sync panel in the Problems panel's place; it has no **Ignore**, as the
  grid's rows have none.
- **A fix** opens the dialog its Needs attention entry opens, with its preview; nothing is written
  in one click; only Ignore and a file's Retry act at once. Infer…, Fix encoding…, Identify… and Merge… open
  theirs, Review… the copies' dialog; an album whose songs differ has Edit tags (the Edit tags panel
  on its songs, the field that differs showing its values mixed, R4.3) and Look up…; a cover's
  suggestions have Album art… and Find covers… (R16.4.1, for that album); an album in one file has
  none.
- **The same song more than once:** a row per file, the selected song's own first and highlighted
  only, then the copy that would be kept, then the others as R2.12 ranks them. Each has **Keep**,
  **Exact** or **Likely**, its folder (cut in the middle when long) and ▶ to preview that copy
  (R7.11). The
  folder is a link, its full path in its tooltip: Folders opens there with the file selected, and
  Back returns (R6.11). **Review…** and **Ignore** follow the rows.
- **A problem many songs share** (an artist or an album spelled two ways, an album whose songs
  differ): each spelling or value with its song count, the selected song's own first and
  highlighted, the rest by their counts, each a link to its songs in Songs (a search, R2.7): a
  spelling's exactly as written (`artist=="Lumen drift"`), so it lists only its own songs, and a
  value's whole beside its album (`album="Tide Tables" year=2021`). The fix acts on the whole
  group, and Ignore covers the whole group. Every song of the group shows its card, one with the
  most used spelling or value too (the example a Needs attention heading lists for it), its own
  row highlighted, though only the songs off the most used carry the mark (R2.8.2).
- **A file that couldn't be read:** what is wrong in a sentence (R2.8) and its exact error, to
  select or copy (the copy icon inside its box), then **Retry**, which reads it again at once,
  **Show in folder**, **Move to trash** (R2.11) and **Ignore**.
- **A file with the wrong extension:** what it is and what it is named ("An M4A file named .mp3"),
  then **Rename** and **Ignore**. Rename's tooltip names the file it makes ("Rename to Signal
  Fires.m4a"); where that name is taken the card says so ("Signal Fires.m4a already exists") and
  Rename waits. Rename is Infer…'s wand, its tooltip telling the two apart, with no "…", as it
  asks nothing.
- **Icons alone:** every button is an icon, its words in its tooltip, its name what a screen
  reader says. A fix's tooltip says what it does, not its name, with the problem's numbers
  ("Choose the spelling you want for all 415 songs", "Read 50 files again", "Read the file
  again" for one): Infer… a wand, Album art… a picture, Find covers… a picture with a
  magnifier, Look up… a globe, Merge… git's merge glyph, Review… a wrench, Fix encoding… a hammer,
  Identify… a fingerprint, Edit tags a tag. Retry is a circular arrow, Show in folder a folder,
  Move to trash a trash can and Copy stacked sheets; Ignore, an ear with a slash through it, comes
  last, its tooltip saying what it covers. A card's row of buttons sits at its right edge, as a
  dialog's buttons do, Ignore rightmost, on Needs attention's entries too.

R2.8.2. **Marks.** A song with a problem is marked wherever the library lists it
(`L33-problem-marks`). Its problems are: a file that couldn't be read, a file with the wrong
extension, the same song more than once, tags in the wrong encoding, tags that differ from the
path, tags and path that say nothing, an album whose songs differ (for the songs off its most used
value), names that differ only in case or spacing (for the songs with a spelling other than the
most used), and a sync problem (R20.23), each song of a row that holds many songs ("Laptop
removed 1,204 songs") included. The mark is amber, red for a file
that couldn't be read; suggestions mark nothing. It shows on a song's tile and card in Folders'
image modes, and in a narrow column of List, Songs and the songs of an album's, an artist's and a
genre's page. Its tooltip lists the song's problems in words ("2 copies · tags differ from the
path"), and a click on it opens the Problems panel. A problem ignored marks nothing, and a file that
couldn't be read whose problem was ignored stays listed, dimmed, its tooltip saying "File cannot be
read; its problem is ignored". An album's tile carries a dot for its songs' problems, as a folder's
does (R2.9.5), its tooltip counting them ("2 songs with copies · the album's songs differ in year");
an artist's tile carries none.

R2.9. **The Folders view.** Folders browses the music root one folder at a time, and looks and
works like Albums: covers first, names under them, the same header.

R2.9.1. **Where you are.** The header is the one Albums has (R6.4): search, view mode, sort and
⋮. In place of the view's title it shows the open folder's path under the root, one crumb per
folder after a `/` for the root (`/ Lumen Drift › Remixes`), the last in the title's weight and the
rest muted; each crumb opens its folder, and the `/` the root. The root's own name, and any other
stand-in for it ("Music", a home icon), is never shown: at the root the title is **Your music
folders**. Beside the title is the open folder's count, "3 folders · 34 songs".

- **Going up**: a crumb or the `/`, Alt+Up (Cmd+Up on macOS), or Backspace. Each folder opened is a
  step of the window's history, so Back and Forward (R6.11) go through the folders opened. Clicking
  **Folders** in the sidebar returns to the root.
- **Long paths**: when the crumbs don't fit, the middle ones become **…**, which opens a menu of
  them.
- MusiKata remembers the open folder and the view mode, and opens Folders there next time.

R2.9.2. **What is listed.** The open folder's subfolders, then its own audio files. A folder with
no audio file anywhere beneath it (a `Playlists` folder, a folder of scans) is not listed; hidden
and ignored folders never are (R2.3.1). Names sort as people read them (case and leading
punctuation ignored, numbers by value), so `_Incoming` sorts under I and `Disc 10` after `Disc 9`.
A folder's subfolders that hold songs of their own (albums' folders) sort by the year those songs
share, then by name; the rest (an artist's folder, a folder of mixed years) follow them, by name
(#165). A folder's own files sort as an album's songs do: by disc, then track number, a file
without one after those with it, then by name (#165); Play on a folder plays them in that order
(R7.1).
Double-click or Enter opens a folder or plays a file; with Open on double-click off, a click
opens a folder (R6.12.2). Search (R2.7) filters the open folder and
everything beneath it, listing the matching folders and files with the path under the open folder
beside each, the files by name.

R2.9.3. **Covers.** Each folder shows its own cover or a mosaic of the covers beneath it
(R5.8), so an artist's folder looks like the artist and a folder of albums looks like an album.

R2.9.4. **View modes,** chosen in the header's view switch, the same for every folder:

| Mode | Folders | Mockup |
|---|---|---|
| **Large images** | Covers 220 px wide, name and count under each | `L05-folders-large` |
| **Small images** (default) | Covers the size of Albums' (R2.6), 150 px, name and count under each | `L04-folders` |
| **Cards** | Wide cards like the Genres view's (R9.1), 300 px: tinted by the cover's colour, the cover at the left, the name, "2 folders · 21 songs", and the folder's state | `L06-folders-cards` |
| **List** | One table with Songs' columns (R2.6); a folder's row is two rows tall, its cover the row's full height, the name on the first line and "2 folders · 43 songs" on the second; its other columns show the value its songs share (artist, album, year) or stay empty, and its time is their total | `L07-folders-list` |

The mode governs the folder's own songs as it does its folders (#148, `L26-songs-folder-e-songs`,
`L27-songs-folder-e-mixed`). In the three image modes the songs follow the folders in the same grid,
each the size of a folder's tile or card, told apart by its style alone. A song's tile is a flat,
untinted panel with its embedded cover set in it (its album's when the album's cover is embedded),
else a note, and a note badge in its lower left corner; its name is in the regular weight, and its
time is under it. In Cards a song's card is plain: untinted, its picture with the note badge, its
name and its time. A song with a problem has its mark on its tile or card (R2.8.2). In List the
songs are one-row entries of the same table, after the folders, whose columns are #, the name,
artist, album, genre, year, rating, time and FROM PATH: a song's path-match chip, a folder's state
chip, the values that differ from the rest of the folder marked (R2.9.7). Under # a song shows its
track number, as an album's # does, its disc shown by the disc headings over its songs
(R2.6.3); a folder shows none (#165). A song's tile, card or row is
selected, played, dragged and given its menu as a folder's is (R2.9.6). Each mode's tiles keep their
one size (R2.6.2).

R2.9.5. **State.** Each folder carries a dot on its cover in the image modes, on its card and
beside its List row's checkbox, for every problem of the songs beneath it (R2.8.2): amber, red
where a file couldn't be read, its tooltip counting them by kind ("3 songs with copies · 2 whose
tags differ from the path · 1 file couldn't be read", `L33-problem-marks`). A folder with no
problem beneath it shows no dot. Its cards and List rows carry the worst path-match state of the
files beneath it too (R3.9), a chip ("Fixable", "Untagged", its tooltip saying how many files, as
"3 files can be fixed from the path"); a folder whose files all match shows no chip.

R2.9.6. **Acting on a selection.** Folders and files are selected together, with a click,
Ctrl-click / Cmd-click, Shift-click, a drag box in the image modes, or the checkbox that appears on
a cover under the pointer and on every row in List; with Open on double-click off, a click on a
folder opens it instead (R6.12.2). A selected folder stands for every song
beneath it. The selection bar counts both ("2 folders · 21 songs") and offers, each as an icon
whose tooltip says what it does, then its key, its name what a screen reader says (R6.12):

- **Play** and **Add to playlist** (R8.5);
- **Edit tags**: the Edit tags panel (R4.2) for every song selected or beneath a selected folder,
  with mixed values as R4.3 says (`L07-folders-list`);
- **Infer…**: the Infer tags from path dialog (R3) for the same songs, each read against its own
  path;
- **Album art…** (R5.2), when the songs are one album;
- **Organize…** (R12.2).

The same actions are in the right-click menu of a folder or file, with **Show in folder**.
Folders and files are dragged as R6.10 says.

R2.9.7. **A folder that holds songs.** When the open folder holds audio files of its own, with
subfolders or none (an album's folder, most often), and no search lists what is beneath it, a strip
like an album's page (R2.6) heads it (`L08-folder-songs`, `L27-songs-folder-e-mixed`): its cover,
or the mosaic of those beneath it when it has none of its own; its name; its counts ("Folder · 9
songs · 312 MB · FLAC", or "Folder · 3 folders · 31 songs · 3 here") and where its art comes from;
chips for its state, a word each with the detail in its tooltip (art, as "Embedded" or "Mosaic";
tags match path, as "Match", "Fixable" or "Untagged", with "Tags match path for 7 of 9 files");
**Play**, then a plain **⋮**; and, when its own files differ from their path, one
line saying how ("The path says the album is from 2022, but 1 file has no year"). A click on Play
plays every song beneath the folder; a long press (about half a second), a right click or the Menu key opens **Play
now**, **Play next** and **Add to queue** (R7.2). The ⋮ opens **Infer…**, **Edit tags**, **Album
art…**, then **Add to playlist**, **Organize…** and **Show in folder**. Play
and every ⋮ action take the songs selected if any, otherwise the whole folder, and say which
("Play 3 selected" in Play's tooltip, "Edit tags (3 selected)" in the menu, `L19-folder-menus`).
Its folders and songs follow in the mode chosen (R2.9.4); in List, a song's artist, genre or year
that differs from the rest of the folder is marked.

R2.10. **When the music root isn't there.** If the root can't be reached when MusiKata starts,
or goes away while it runs (an unplugged drive, a sleeping NAS, a share not mounted), MusiKata
keeps the library as it was and never takes its songs for removed (`X02-root-unavailable`):

- a banner across the view says "~/Music isn't available. Its drive may be unplugged or its share
  not mounted.", with **Try again** and **Choose another folder…** (R2.1);
- the root's card in the sidebar turns red and says "Not available";
- the library can still be browsed and searched, with covers from the cache, but playing and
  every change to files are unavailable, each saying why; the song playing stops at its end;
- when the root comes back, MusiKata rescans it and the banner goes.

A folder joined by a link (R2.3.2) that can't be reached makes only its own songs unavailable, and
the banner names it.

R2.10.1. A scan that finds the root but more than a quarter of its songs, and more than 20, gone
asks before taking them out of the library ("12,040 songs are missing from ~/Music. Remove them
from the library?", **Keep them** / **Remove**), since a folder renamed or a share half mounted
looks the same as songs deleted; fewer are taken out without asking. In a paired library,
**Remove** takes them out of this computer's index only, and they are listed as missing, never
removed from another copy (R20.15). Until **Remove** is pressed, no other copy hears that they are
gone, and after **Keep them** none does.

R2.11. **Removing songs.** **Move to trash** in the ⋯ and right-click menus of songs, albums and
folders, and Delete in the library views, moves the files to the system's trash after asking,
naming what goes ("Move 3 songs to the trash?", "Move the folder Kindling and its 10 songs to the
trash?") (R6.8, Principle 5). Images and sidecar files beside an album's songs go with them when
the whole album goes (R12.3). Playlists keep their entries, which show as missing (R8.7). The
change history records the removal, but Undo can't take files out of the trash; the message says
so. Nothing is deleted for good but by Review…'s Delete (R2.12), and only after its question.

R2.11.1. A folder under the root can be kept out of the library without removing anything:
**Exclude** in its right-click menu, or **Exclude this folder** in the header's ⋮ while it is open,
writes the `.musikataignore` of R2.3.1, and Settings lists the folders excluded among the folders
to skip (R13.2). In a paired library the exclusion reaches every copy, and no file is touched
(R20.15); including the folder again compares its songs with the other copies' (R20.14), so a song
changed elsewhere meanwhile is listed, never sent over theirs.

R2.12. **The same song more than once.** Needs attention's group "Same song more than once", and
the Problems panel for each copy (R2.8.1), list exact copies (the same audio, by its hash, A2.3)
and likely ones (the same artist and title, lengths within 2 seconds, in different files), each
group with its copies' format, bit rate,
folder, plays and rating.

- MusiKata ranks the copies: lossless over lossy, then the higher bit rate, then the one whose
  path matches its tags (R3.9).
- **Review…** opens a group in a dialog (`L30-review-copies`) with a row per copy, best first. A
  row has ▶ to preview that copy (R7.11); its folder, a link to the file in Folders that Back returns from
  (R6.11), its full path in its tooltip, and the file's name under it; a pill, **Keep** on the
  copy that would be kept and **Exact** or **Likely** on each other copy; its format and bit rate,
  its sample rate and length under them; its plays and rating; why it ranks where it does, in a few
  words ("Lossless", "Lower bit rate", "Path doesn't match its tags"); and two icon toggles,
  **Trash** and **Delete**.
- At most one of a row's toggles is on, and clicking the one that's on turns it off. A copy with
  neither on is kept. Exact copies start on Trash; likely ones start kept.
- Of the copies kept, the best ranked takes the removed ones' plays and their highest rating, and
  **Keep** moves to it as the toggles change, its tooltip saying so.
- The footer says what will happen, the kept copy's plays and rating as they will be, its own
  with the removed ones' ("1 to the trash · 1 deleted · the kept copy will have 15 plays and 4
  stars · Undo puts back plays and ratings; deleted files can't come back"), then **Ignore**,
  **Cancel** and a red **Clean up**, which waits until a copy is on Trash or Delete.
- **Clean up** acts at once, unless a copy is on Delete or no copy is kept. Then it asks first, as
  `L32-review-confirm` draws it ("Permanently delete 1 file?"), naming the files deleted, those
  going to the trash and the plays and rating the kept copy will have, or that the song leaves the
  library with its plays and rating. Delete exists only here, and only after that question.
- Copies on Trash go to the system's trash (R2.11), and copies on Delete are deleted for good.
  Playlists naming a removed copy are pointed at the copy kept (R8); with no copy kept, they show
  the entries as missing (R8.7). The plays, the rating and the files are one change in the history
  (R4.9). Undo puts back the plays and the rating, and says the files stay in the trash and those
  deleted can't come back.
- Needs attention's selection bar moves every group's copies checked, asking first (R2.11).

R2.13. **Sort names.** Artists, album artists and albums are shown as tagged and sorted by their
sort names, so "The Beatles" is listed under B:

- A name's sort tag (Artist sort, Album artist sort, Album sort; R4.1) is used when it has one,
  so "Bowie, David" can sort under B too.
- Without one, a leading article is skipped: The, A and An, a list in Settings (R13.3) to which
  others (Die, Le, La, Les, El) can be added.
- Sorting ignores case and leading punctuation and reads numbers by value, as folder names do
  (R2.9.2).
