# Keyboard shortcuts

Every key MusiKata answers, and the keys Mac users expect from other apps, side by side. On a Mac,
MusiKata's Ctrl keys are Cmd keys: Ctrl+Q is Cmd+Q, Ctrl+1 is Cmd+1. The requirements say where
each key comes from (R6.9 lists the main window's; R15 the mini player's). A Mac keyboard's
Delete key is what Linux and Windows call Backspace, and Fn+Delete is their Delete.

F1 (or ⋮ › Keyboard shortcuts) opens the same keys in MusiKata, on its **Keyboard shortcuts**
sheet, with the keys of the computer it runs on. The sheet and the tables of "MusiKata's keys"
below come from one list (`src/musikata/shortcuts.py`), and a test fails when they differ, so a
key changed in one is changed in both. The sheet words a few rows shorter to fit.

On a Mac keyboard, the function keys (F1, F2, F3, F4, F5, F6) need the Fn key held unless System
Settings › Keyboard uses F1, F2 and so on as standard function keys.

## MusiKata's keys

### Playing

| Action | Linux and Windows | macOS |
|---|---|---|
| Play or pause | Space | Space |
| Next song / previous song | Ctrl+Right / Ctrl+Left | Cmd+Right / Cmd+Left |
| Seek 5 seconds forward / back | Right / Left | Right / Left |
| Play the selection | Enter | Return |

### Library and lists

Ctrl+L selects the song playing in the list open when the list holds it, and otherwise opens its
album's page with it selected. F2 is Ctrl+E's other key, F4 is Ctrl+I's, and F3 and Ctrl+F are
/'s. Ctrl+I and F4 open the Problems panel on the song selected, and close it again.

Back and forward go through the places opened in the window, as a browser's do: each view, page,
folder and search, and Now Playing, each brought back scrolled and selected as it was left. The
mouse's Back and Forward buttons do the same, and on a Mac the trackpad's swipe to the left or
right. In a text box Alt+Left and Alt+Right are the box's own (on a Mac they move the cursor by a
word). Back and Forward are the keyboard's own Back and Forward keys, which some keyboards have and
some Linux setups send for the mouse's side buttons; they act in a text box too.

| Action | Linux and Windows | macOS |
|---|---|---|
| Search the library | / or F3 or Ctrl+F | / or F3 or Cmd+F |
| Show the playing song in its list | Ctrl+L | Cmd+L |
| Move in a list or grid | Arrow keys, Home, End | Arrow keys, Home, End |
| Move a page up / down | Page Up / Page Down | Page Up / Page Down |
| Add to the selection as you move | Shift+arrow keys | Shift+arrow keys |
| Select every row | Ctrl+A | Cmd+A |
| Clear the selection, or close what is open | Esc | Esc |
| Open the selected album, artist, genre or folder | Enter or Space | Return or Space |
| Open a row's menu | Menu key or Shift+F10 | Shift+F10 |
| Go back / forward, as in a browser | Alt+Left / Alt+Right or Back / Forward | Cmd+[ / Cmd+] or Alt+Left / Alt+Right |
| Go up a folder (Folders) | Alt+Up or Backspace | Cmd+Up or Delete |
| Edit tags | F2 or Ctrl+E | F2 or Cmd+E |
| Problems of the selected song, open or closed | Ctrl+I or F4 | Cmd+I or F4 |
| Rate the selection 1 to 5 stars | Ctrl+1 to Ctrl+5 | Cmd+1 to Cmd+5 |
| Clear the selection's rating | Ctrl+Backspace | Cmd+Delete |
| New playlist | Ctrl+N | Cmd+N |
| Move the selected songs up / down in a playlist | Ctrl+Shift+Up / Ctrl+Shift+Down | Cmd+Shift+Up / Cmd+Shift+Down |
| Remove from a playlist; in the library, move to the trash after asking | Delete | Fn+Delete |
| Rescan library | F5 | F5 |
| Undo | Ctrl+Z | Cmd+Z |

### The window

| Action | Linux and Windows | macOS |
|---|---|---|
| Settings | Ctrl+, | Cmd+, |
| Keyboard shortcuts | F1 | F1 |
| Quit MusiKata | Ctrl+Q | Cmd+Q |
| Close Now Playing | Esc | Esc |
| Mini-player mode or full size | F6 or Ctrl+Shift+M | F6 or Shift+Cmd+M |
| Step through full size and the twelve mini-player layouts | Ctrl+F6 | Cmd+F6 |
| Full screen | F11 | Ctrl+Cmd+F |
| Minimize | Ctrl+M | Cmd+M |
| Larger / smaller text and interface | Ctrl++ / Ctrl+- | Cmd++ / Cmd+- |
| Text size back to 100 % | Ctrl+0 | Cmd+0 |
| Move between controls | Tab / Shift+Tab | Tab / Shift+Tab |

Text size steps through 80, 90, 100, 110, 125, 150, 175 and 200 %. Ctrl+= is Ctrl++ (the same key
without Shift), and the keypad's + and - work too.

F6 switches between full size and the mini-player layout last used. Ctrl+F6 steps through full
size, Analyzer, Card, Cover, Details, Disc, Radial breath, Radial ripple, Radial scope, Radial wave,
Remote and Strip, as the mini player's menu lists them, then back to full size. F11 (Ctrl+Cmd+F
on a Mac) fills the screen with the full-size window, and takes it back as it was, maximized or
not; the mini player is never full screen. Ctrl+M minimizes the window in either mode.

### In the mini player

Space, Right / Left and Ctrl+Right / Ctrl+Left (Cmd on a Mac) work as in the full-size window, as
do F6, Ctrl+Shift+M, Ctrl+F6, Ctrl+M and Ctrl+Q, and the scroll wheel over it changes the volume.
F6 or Ctrl+Shift+M (Shift+Cmd+M), or the menu's Full-size mode, bring the window back to full
size.

| Action | Linux and Windows | macOS |
|---|---|---|
| Open its menu (as its ⋮ button and a right-click do) | Menu key or Shift+F10 | Shift+F10 |
| After its menu's Move or Size: move or resize it | Arrow keys or Shift+arrow keys | Arrow keys or Shift+arrow keys |
| End moving or resizing | Enter or Esc | Return or Esc |

Its menu lists the layouts, Sleep timer, Move, Size, the pin's On top and All spaces (All desktops
on Linux; On top alone on Windows and Wayland) and Full-size mode. After Move or
Size, an arrow key moves or resizes it 10 pixels, and with Shift a pixel. On Disc, a click on the
progress ring jumps there; Right / Left still seek 5 seconds.

### In the equalizer's curve

With a band's handle focused:

| Action | Linux and Windows | macOS |
|---|---|---|
| Move between bands | Tab | Tab |
| Its frequency down / up, a twelfth of an octave | Left / Right | Left / Right |
| Its gain up / down, half a dB | Up / Down | Up / Down |
| Wider / narrower (its Q) | Page Down / Page Up | Page Down / Page Up |
| Its gain back to 0 dB | Home | Home |
| Add a band in the widest gap | Insert | Insert |
| Remove the band | Delete or Backspace | Delete or Fn+Delete |

Most Mac keyboards have no Insert key: there a double click on the curve adds a band where it is.

## The system's media keys

MusiKata takes play, pause, next, previous and seek from the system (R7.8), so a keyboard's media
keys and the system's own controls work while another app has the focus, and show the song and its
cover.

| Key | What it does |
|---|---|
| Play/Pause | Play or pause |
| Next track | The next song |
| Previous track | The song before |
| Stop | Stop |

- **Linux:** through MPRIS on the session bus, so the desktop's media keys, its sound menu and
  other MPRIS controllers (`playerctl`) work; they seek too.
- **Windows:** through the System Media Transport Controls, so the media keys and the volume
  overlay's buttons work; the overlay seeks where the system offers it.
- **macOS:** through Now Playing, so the media keys (F7, F8 and F9 on a Mac keyboard), Control
  Centre's Now Playing work, seeking included.

## Keys Mac users expect

### Every Mac app

| Keys | What it does in Mac apps | In MusiKata |
|---|---|---|
| Cmd+Q | Quit | The same |
| Cmd+, | Settings | The same |
| Cmd+Z / Shift+Cmd+Z | Undo / redo | Undo only |
| Cmd+A, Cmd+C, Cmd+X, Cmd+V | Select all, copy, cut, paste | Select all in lists; paste in Album art; text fields' own |
| Cmd+W | Close the window | Nothing |
| Cmd+M | Minimize | The same |
| Cmd+H | Hide the app | Qt's application menu gives it; to check on a Mac |
| Ctrl+Cmd+F | Full screen | The same, in full size |
| Cmd+F | Find | Search the library, as / and F3 do |
| Cmd+[ / Cmd+] | Back / forward (Finder, Safari) | The same, through the places opened in the window |
| Cmd+Delete | Delete the selected item (Finder: move to the trash) | Clears the selection's rating |

### Apple Music

| Keys | What it does in Apple Music | In MusiKata |
|---|---|---|
| Space | Play or pause | The same |
| Cmd+Right / Cmd+Left | Next / previous song | The same |
| Cmd+Up / Cmd+Down | Volume up / down | Nothing (Cmd+Up goes up a folder in Folders) |
| Shift+Cmd+M or Alt+Cmd+M | Switch to the MiniPlayer | Shift+Cmd+M; F6 |
| Shift+Cmd+F | Full-screen player | Nothing (Now Playing is in the window) |
| Cmd+L | Show the playing song in the list | The same: in the list open, else on its album's page |
| Alt+Cmd+U | Show what plays next (the queue) | Nothing |
| Cmd+I | Song info | Cmd+I opens the Problems panel of the selected song, and closes it; Cmd+E Edit tags |
| Cmd+N | New playlist | The same |
| Cmd+F | Search | The same; / and F3 too |

## To discuss

- Which of the Mac's and Apple Music's keys above that MusiKata still lacks it should add (Cmd+W,
  Cmd+Up / Cmd+Down for the volume, Alt+Cmd+U for the queue), and on Linux and Windows with Ctrl.
