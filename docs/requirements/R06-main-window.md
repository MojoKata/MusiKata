# R6. Main window and look

R6.1. **Layout.** From left to right: the sidebar (R6.3), the current view with its header
(R6.4), and, when open, the Edit tags panel (R4.2) docked on the right. The now-playing bar (R6.5)
runs the full width along the bottom.

R6.2. **The look.** The goal is a sleek, simple, modern interface: generous spacing, soft
rounded cards, the album art as the main color, clear typography and few lines. Dark is the
design target and the default; light and "Match system" are in ⋮ › Theme. Both themes use the
design tokens in `Theme.qml`, whose dark values are (the accent's, the gradient's and `progress` in
Ember, the default of R6.2.3's palettes):

| Token | Dark | Use |
|---|---|---|
| `bg` | `#0e1014` | Window |
| `side` | `#12151b` | Sidebar, panels |
| `surface` / `raised` | `#171a21` / `#1e222b` | Cards, menus |
| `border` / `borderStrong` | `#232731` / `#323744` | Lines |
| `text` / `muted` / `faint` | `#eceef4` / `#99a0b2` / `#838a9d` | Text, each at least 4.5:1 on `bg`, `side`, `surface` and `raised` (R18.4) |
| `accent` / `accentSoft` | `#fb8a45` / `#4b2003` | Selection |
| `primary` | `#904101` to `#a54c04` | Primary buttons, a gradient under white text, or dark text in Citrine (3:1 or more in every palette, R18.4) |
| `cyan`, `pink` | `#ffd84d`, `#e23d4f` | The visualizations' gradient (R11), `accent` its middle: the tokens have Neon's names in every palette |
| `ok`, `warn`, `err` | `#34d399`, `#fbbf24`, `#fb7185` | States |
| `star` | `#fbbf24` | Ratings |
| `progress` | `#ffc53d` | The progress line on Now Playing's cover (R11.4.3) |

R6.2.1. **Design point.** The window is designed for a 1920 × 1080 screen with MusiKata maximized
on it; the mockups are drawn at 1280 × 800, the smallest size the layout is checked at.

R6.2.2. Large views (the album page, Now Playing) tint their background with the cover's
dominant color. The tint is dark in the dark theme and pale in the light one, so that the text over
it reads in both (R18.4).

R6.2.3. **The color palettes.** The colors that are MusiKata's own come from the palette chosen in
Settings › Appearance (R13.8), one of seventeen, Ember (yellow, orange, red) by default, then Neon
(cyan, violet, pink), Ocean, Twilight, Aurora, Forest, Volt, Brass and Sunset; seven of one hue
each, light to deep, in the rainbow's order: Ruby (red), Tangerine (orange), Citrine (yellow),
Emerald (green), Cobalt (blue), Iris (indigo) and Amethyst (violet); and Mono. A palette sets, for
each theme, the visualizations' gradient, the progress, the accent (selection, switches, ticks,
links, the focus rings, the primary buttons and the words on them) and the Genres tiles' eight
colors (R9.1), and the colors of MusiKata's icon in its window, the same in both themes. The
grays, the stars, the states' colors (`ok`, `warn`, `err`), the covers' tints (R6.2.2) and each
computer's color in Sync (R20.12) are the same in every palette. A palette chosen recolors the
window at once. The icon the system shows (the taskbar, the Dock, the installers, the tray) is
Ember's, whichever palette is chosen.

R6.2.4. **Rotate palette.** Settings › Appearance (R13.8) can have the palettes take turns: **Never**
(the default), **Hourly**, on the hour, or **Daily**, at midnight, by the computer's clock. The next
is picked by **Random** (the default), every palette once in a random order before any comes again,
or by **Cycle**, in the order of the picker's cards, the first after the last. A turn recolors the
window at once and the picker shows its card chosen; the turns that pass while MusiKata is closed or
the computer sleeps have passed. A palette chosen while they rotate shows at once, until the next
turn, and the rotation goes on from it; a change to how often or how the next is picked leaves the
palette that shows until the next turn, and Never keeps it.

R6.3. **Sidebar.** The app's icon and name; **Library**: Albums, Artists, Songs, Genres, Folders
and Needs attention with its count (R2.8); **Playlists** with **+** (R8.3) and each playlist
with its count; the music root's card at the bottom (R2.1.1). The sidebar can be narrowed to its
icons.

R6.4. **Header.** The view's title and count, the search box (R2.7), the view-mode switch where
the view has more than one mode (grid and list in Albums; four in Folders, R2.9.4), the sort, and
the ⋮ menu. In Folders the title is the open folder's path (R2.9.1). When the header is too narrow
for everything (the Edit tags panel open, a small window), the search box becomes its icon, which
opens it over the title. On Linux and Windows the window draws its own header and
the window buttons (minimize, maximize, close) sit at its right end; on macOS the system's buttons
sit at the left of the sidebar. Full size's pin (R15.2) sits at the header's right end on every
platform, left of the window buttons on Linux and Windows.

R6.5. **Now-playing bar.** Left: the cover, title, artist and album, and the song's rating, which
can be set there (R10.2). Center: shuffle, previous, play/pause, next and repeat, and under them the
song's waveform as its seek bar (R11.2) with the time played and the length. Right: the sleep
timer's moon and time left while one runs (R7.10), the queue (R7.2), the volume, the pop-out button
that turns the window into the mini player (R15.1), and at the far end the **Now Playing**
button (R11.4): it opens Now Playing over the whole window above the bar, is highlighted while it is
open, and closes it again. While Now Playing's 3D analyzer, a radial analyzer or Cymatic rests,
the bar slides down out of view (R11.4.2).

R6.6. **The ⋮ menu,** in this order: **Rescan library** (R2.3), **Change history** (R4.9),
**Mini-player mode** (R15.1), **Equalizer…** (R19), **Sleep timer** (R7.10), **Settings…** (R13), the theme (Match
system, Dark, Light), **Keyboard shortcuts** (R6.9), **Show app log** (R14), **About MusiKata**,
**Check for updates…** (R1.9), **Quit MusiKata** (Ctrl+Q / Cmd+Q). Each entry that has a key shows it at its right
end, the platform's, in words (`X07-more-menu`): Rescan library F5, Mini-player mode F6, Settings…
Ctrl+, (Cmd+, on macOS), Keyboard shortcuts F1, Quit MusiKata Ctrl+Q (Cmd+Q); so do a list's
right-click menu's Edit tags (F2) and Remove from playlist and Move to trash (Delete, outside a
playlist for the trash). Every menu of MusiKata
(this one and its submenus, the right-click and ⋯ menus, the sort, the crumbs' and the mini player's)
is drawn as the mini player's (`M02-mini-player-menu`): the raised surface with its strong border
and round corners, a column for a check or an icon, keys at the right, lines between groups, and a
rounded band under the pointer.

R6.7. **Messages.** Finished actions and errors are shown in a short-lived message at the bottom of
the view, above the now-playing bar; a message about a save carries **Undo** (R4.9).

R6.8. **Confirmations.** Actions that move or remove files, or rewrite more than one file without
a preview, ask first, naming what they do: "Remove 3 songs from Road Trip?" asks nothing (the
files stay), "Move 2 files to the trash?" does.

R6.9. **Keyboard.** Space plays and pauses; Ctrl+→ / Ctrl+← (Cmd on macOS) next and previous; ← / →
seek 5 seconds; `/`, F3 and Ctrl+F search; Ctrl+E and F2 Edit tags; Ctrl+I and F4 the Problems
panel, open or closed; Ctrl+1 to Ctrl+5 rate the selection and Ctrl+Backspace clears its rating; Ctrl++ / Ctrl+− make the Text size larger and smaller, and Ctrl+0 sets it back
to 100 % (R13.8); Ctrl+Z undo; Ctrl+, Settings; Enter plays the selection (in Folders, Albums,
Artists and Genres, opens the current one, R6.12.2); Alt+↑ / Cmd+↑ and Backspace go up a folder (R2.9.1); Alt+← / Alt+→, and Cmd+[ / Cmd+]
on macOS, go back and forward (R6.11); F6 and Ctrl+Shift+M / Shift+Cmd+M switch between full size and the mini player, and Ctrl+F6 / Cmd+F6 steps through full size and its
layouts (R15.1); Delete removes from a playlist, and in the library views moves to the trash
after asking (R2.11); Ctrl+Shift+↑ / ↓ moves the selected songs in a playlist, the keyboard's way to reorder
(R18.2). F1 opens and closes the **Keyboard shortcuts** sheet (`X08-keyboard-shortcuts`): every key
MusiKata answers, grouped as [`../keyboard-shortcuts.md`](../keyboard-shortcuts.md) groups them,
with the platform's keys, both made from one list so they agree. F5 rescans the library (R2.3);
Ctrl+L shows the song playing, selected, in the list open when it lists it, else on its album's
page; Ctrl+N makes a new playlist (R8.3); F11 (Ctrl+Cmd+F on macOS) fills the screen with the
window in full size and takes it back as it was; Ctrl+M minimizes the window. None of these keys
but Alt+← / Alt+→ is one a text box uses, and a text box keeps those for itself; none but F11 and
Ctrl+M acts while a dialog is open over the window.
Every action is reachable by keyboard, and focus is always visible.

R6.10. **Drag and drop.** Songs, albums, artists, genres and folders can be dragged from any
view:

- onto a playlist in the sidebar, to add them (R8.5);
- within a playlist, to reorder (R8.5);
- onto the queue, to play them next;
- out of MusiKata, onto a file manager or another app, as the files themselves.

Dragged while it is selected, a song, folder, album, artist or genre carries the whole selection
(R2.9.6, R6.12.2); one not selected carries only itself. Files and folders dropped onto MusiKata
from outside are added to the library (R12.5), and an image dropped onto a cover sets it (R5.4).
While dragging, the drag shows the cover and "3 songs", the target is highlighted and named ("Add to
Evening Focus"), and an insertion line shows where a reorder lands (`P01-playlist-drag`).

R6.11. **Back and Forward.** As in a browser, the window keeps one history of the places opened in
it, while MusiKata runs (nothing of it is kept between runs), its last 50 steps. A step is each
place opened: a view of the sidebar (Albums, Artists, Songs, Genres, Folders, Needs attention, a
playlist), an album's, artist's or genre's page, each folder opened in Folders (R2.9.1), a search,
and Now Playing (R11.4). A search is one step however many letters it takes: the step is added as
its first letter is typed and changes with the rest while the search box keeps the focus; typed
back to the search before it (emptied, as a rule), it is gone, and a search typed after the box was
left is another step. Selecting, sorting, scrolling, a dialog, a panel (Edit tags, Change history,
the Equalizer, Up next) and the switch to the mini player are not steps. **Back** goes to the step
before and **Forward** to the one after, each place as it was left: its search, its scroll
position and its selection. A place opened after going back drops the steps after it, as a browser
does. Closing Now Playing goes back a step, to the place it was opened over (R11.4.4). Back and
Forward are the mouse's Back and Forward buttons anywhere in the full-size window, the trackpad's
swipe to the left or right on macOS, Alt+← / Alt+→ (Cmd+[ / Cmd+] too on macOS), which in a
text box are its own (on macOS they move the cursor by a word), and the keyboard's own Back and
Forward keys, which some Linux setups send for the mouse's side buttons and which act in a text box
too. None of them acts while a dialog is
open over the window, nor in the mini player, and no button on screen stands for them.

R6.12. **Tooltips.** Labels stay brief, and tooltips carry the rest. Every control that is an
icon alone, in the window and the mini player, has a tooltip that says what a click does, with its
key after it in words where it has one, the platform's, as Next (Ctrl+Right), Cmd+Right on macOS;
each button of the view-mode switch (R6.4) says its mode. That tooltip doesn't repeat the
control's name, which is what a screen reader says: a selection bar's Play says "Play the songs
selected, from the first (Enter)", and a fix "Choose the spelling you want for all 415 songs". A
labeled button or menu entry says what it does in a word or two, three at most, as Move to trash. When there is more worth knowing (what
exactly it acts on, its scope, its key), its tooltip says it rather than a longer label, as Move
the 2 copies checked to the trash; a menu entry's key is at its right end (R6.6). A labeled
control whose word or two says it all has none. Rows, tiles and cards of a list (a click selects
one, a double click opens it, R6.12.2), sliders, choices drawn with their words (a checkbox, a radio
button, a switch, a tab) and the window dimmed behind a dialog are exempt.

R6.12.1. **What a label says.** A button or menu entry ends in "…" only when its next step asks for
choices or typing: a dialog with options, a preview with files to tick, a name to type in a box. One
that only asks yes or no first, as Delete and Move to trash do, or that edits in place, has none. A
right-click menu doesn't name the item it was opened on (Delete, Exclude), though it names where
something goes (Add to playlist, Move to trash, Show in folder, Remove from playlist); a menu that
gathers the whole window's actions, as the header's ⋮, keeps the subject (Exclude this folder). A
message added to MusiKata never names it.

R6.12.2. **Clicks.** In Folders, Albums, Artists and Genres, in every mode, and in the albums of an
artist's or a genre's page, a click selects a folder, album, artist or genre, as Folders' are
selected (R2.9.6): Ctrl-click / Cmd-click adds it or takes it away, Shift-click takes the range from
the one clicked before, and the checkbox on it, shown under the pointer and while it is selected,
adds it or takes it away. A double click, or Enter on the current one, opens it. The arrows move
across a grid's tiles, selecting the one they reach, and with Shift the range; Ctrl+A / Cmd+A
selects them all and Esc clears the selection. Albums, artists and genres selected have a small
selection bar (`L01-albums`) with their count ("2 albums"), Play (their songs from the first, R7.1),
Add to playlist (R8.5) and ×; the right-click and ⋯ menus stay as they are. **Open on
double-click**, kept in this computer's shared settings (R13.9) and on to start, turns this off: a
click then opens a folder, album, artist or genre, and they are selected with the checkbox,
Ctrl-click / Cmd-click or Shift-click. A song plays on a double click either way (R7.1).
What the pointer does over a dialog, a sheet, the Equalizer panel, Now Playing or Up next, or over
the window dimmed behind a dialog, stays there, as in a browser: a click, a double click, any
button's, a turn of the wheel and the pointer passing over reach nothing behind it, and the dialog's
own controls take theirs as before.

R6.13. **Scrolling.** The wheel scrolls every list, grid, page, panel and dialog as a browser does:
each notch moves where the view is going a step further, 100 pixels, and the view glides there,
easing out, in about an eighth of a second. A notch that comes mid-glide moves that place on from
where the view was going, so the motion stays one. Notches that come close together each go
further, up to four steps a notch. The view stops at its ends, and a notch it can't take there goes
on to the view it is inside. A touchpad, or another device that scrolls by pixels with a phase as
macOS trackpads do, moves the content by its own pixels at once, with no glide and no speed-up.
Shift+wheel and sideways scrolling still scroll a table's columns across (R18.3), and the keys, the
scroll bar and a drag scroll as before; a glide stops where they put the view. With Reduce motion
on, the view moves at once, without the glide (R18.5). **Smooth scrolling**, kept in this
computer's shared settings (R13.9) and on to start, turns it off: each view then scrolls as the
toolkit's own lists do, and Folders a notch's 120 pixels at once.
