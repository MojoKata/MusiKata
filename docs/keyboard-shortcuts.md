# Keyboard shortcuts

Every key MusiKata answers, and the keys Mac users expect from other apps, side by side. On a Mac,
MusiKata's Ctrl keys are Cmd keys: Ctrl+Q is Cmd+Q, Ctrl+1 is Cmd+1. The requirements say where
each key comes from (R6.9 lists the main window's; R15 the mini player's). A Mac keyboard's
Delete key is what Linux and Windows call Backspace, and Fn+Delete is their Delete.

Keys marked **(#143)** are decided and being built.

## MusiKata's keys

### Playing

| Action | Linux and Windows | macOS |
|---|---|---|
| Play or pause | Space | Space |
| Next song / previous song | Ctrl+Right / Ctrl+Left | Cmd+Right / Cmd+Left |
| Seek 5 seconds forward / back | Right / Left | Right / Left |
| Play the selection | Enter | Return |

### Library and lists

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
| Go up a folder (Folders) | Alt+Up or Backspace | Cmd+Up or Delete |
| Edit tags | F2 or Ctrl+E | F2 or Cmd+E |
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
| Step through full size and the seven mini-player layouts | Ctrl+F6 | Cmd+F6 |
| Full screen | F11 | Ctrl+Cmd+F |
| Minimize | Ctrl+M | Cmd+M |
| Larger / smaller text and interface | Ctrl++ / Ctrl+- | Cmd++ / Cmd+- |
| Text size back to 100 % | Ctrl+0 | Cmd+0 |
| Move between controls | Tab / Shift+Tab | Tab / Shift+Tab |

Text size runs from 90 % to 150 % in 10 % steps today; **(#143)** widens it to 80 % to 200 %.

F6 switches between full size and the mini-player layout last used. Ctrl+F6 steps through full
size, Strip, Cover, Card, Analyzer, Disc, Details and Remote, then back to full size. On a Mac
keyboard, F6 needs the Fn key held unless System Settings › Keyboard uses F1, F2 and so on as
standard function keys.

### In the mini player

Space, Right / Left and Ctrl+Right / Ctrl+Left (Cmd on a Mac) work as in the full-size window, as
do F6, Ctrl+Shift+M, Ctrl+F6 and Ctrl+Q, and the scroll wheel over it changes the volume.

| Action | Linux and Windows | macOS |
|---|---|---|
| Choose a layout | 1 to 7 | 1 to 7 |
| Open its menu (as its ⋮ button and a right-click do) | Menu key or Shift+F10 | Shift+F10 |
| After its menu's Move or Size: move or resize it | Arrow keys or Shift+arrow keys | Arrow keys or Shift+arrow keys |
| End moving or resizing | Enter or Esc | Return or Esc |

Its menu lists the layouts, Sleep timer, Move, Size, Stay on top and Full-size mode. On Disc, a
click on the progress ring jumps there; Right / Left still seek 5 seconds.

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

## Keys Mac users expect

### Every Mac app

| Keys | What it does in Mac apps | In MusiKata |
|---|---|---|
| Cmd+Q | Quit | The same |
| Cmd+, | Settings | The same |
| Cmd+Z / Shift+Cmd+Z | Undo / redo | Undo only |
| Cmd+A, Cmd+C, Cmd+X, Cmd+V | Select all, copy, cut, paste | Select all in lists; paste in Album art; text fields' own |
| Cmd+W | Close the window | Nothing |
| Cmd+M | Minimize | Nothing |
| Cmd+H | Hide the app | Qt's application menu gives it; to check on a Mac |
| Ctrl+Cmd+F | Full screen | To check on a Mac |
| Cmd+F | Find | Nothing (search is /) |
| Cmd+Delete | Delete the selected item (Finder: move to the trash) | Clears the selection's rating |

### Apple Music

| Keys | What it does in Apple Music | In MusiKata |
|---|---|---|
| Space | Play or pause | The same |
| Cmd+Right / Cmd+Left | Next / previous song | The same |
| Cmd+Up / Cmd+Down | Volume up / down | Nothing (Cmd+Up goes up a folder in Folders) |
| Shift+Cmd+M or Alt+Cmd+M | Switch to the MiniPlayer | Shift+Cmd+M; F6 |
| Shift+Cmd+F | Full-screen player | Nothing (Now Playing is in the window) |
| Cmd+L | Show the playing song in the list | Nothing |
| Alt+Cmd+U | Show what plays next (the queue) | Nothing |
| Cmd+I | Song info | Cmd+E Edit tags |
| Cmd+N | New playlist | Nothing |
| Cmd+F | Search | / |

## To discuss

- Function keys for common actions, beside F6 (#143).
- Which of the Mac's and Apple Music's keys above that MusiKata lacks it should add, and on
  Linux and Windows with Ctrl.
