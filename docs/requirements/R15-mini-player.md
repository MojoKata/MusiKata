# R15. Mini player

A mode of MusiKata's one window: the window turned into a small player that plays on while the
rest of MusiKata is out of the way. It has twelve layouts, each a different balance of art, visuals
and detail; the user picks one, and can switch at any time. Mockups: `M01-mini-players`,
`M02-mini-player-menu`, `M03-mini-player-states`, `M05-mini-player-radial`, `M06-mini-player-radial-cymatic`.

R15.1. **Two modes.** MusiKata has one window. **Mini-player mode** turns it into the mini player,
in the layout last used: from the pop-out button in the now-playing bar, just left of the Now
Playing button (R6.5), from ⋮ › **Mini-player mode** (R6.6), or with F6 or Ctrl+Shift+M (Shift+Cmd+M
on macOS). **Full-size mode** turns it back: from its menu (R15.4), or F6 or Ctrl+Shift+M again.
Ctrl+F6 (Cmd+F6 on macOS) steps through full size and the twelve layouts in turn, in their menu's
order (R15.4), from full size to Analyzer and from Strip back to full size. Playback never stops on a switch. Its **×** closes
MusiKata, as the full-size window's does (R1.8), and MusiKata opens again in the mode, and the
layout, it closed in.

R15.2. **The window.** As the mini player it has no title bar of its own: rounded corners, its own
shadow, and the same design tokens as full size (R6.2). It is moved by dragging the strip where ×
and the pin sit: along the top in most layouts, around them at the right end of Strip's and Remote's
one row; nothing marks it, and everywhere else a press is the control's or the picture's own. It is
resized from its edges within the limits of its layout, and snaps to the screen's edges. Each mode
has its own pin, kept, of two halves, **On top** keeping the window above other windows and **All
spaces** putting it on every space on macOS, or on every desktop on Linux under X11, where it is
called **All desktops**. The mini player's is its pin and its menu's (R15.4), both halves on by
default, and full size's is its pin in the title bar (R6.4), both halves off by default. A click on the pin steps
it through four states, each with its own look (`M04-pin-states`), off, on top, on top and on all
spaces, all spaces, then off again, and its tooltip names the state, as "Pin: on top, all spaces"
("all desktops" on Linux). Windows and Wayland give an app no way to put a window on every space,
so there the pin is off or on top and the mini player's menu shows On top alone; on Wayland the compositor
decides whether On top is honoured. Each mode keeps its own place: the mini player its
position, and a size per layout; full size its own position and size, or maximized.

R15.3. **Layouts,** chosen from its right-click menu (R15.4) and kept:

| Layout | What it shows | Default size |
|---|---|---|
| **Analyzer** | A small 3D analyzer (R11.3) filling the window and the progress along the bottom; the song's cover, title and artist in a card at the top left, × and the pin, and the controls in a pill at the bottom right show over it, and rest as R15.4 says | 496 × 170 |
| **Card** | Upright and complete: the cover edge to edge at its top with × and the pin over it, "Track 4 of 10 · Glass Harbor", title, rating (settable, R10.2), artist, year and genre, the song's waveform as a seek bar (R11.2) with the times, and the controls | 300 × 512 |
| **Cover** | The cover edge to edge, with spectrum bars over its lower part, black or white as reads on the cover and a stub each while paused (as R2.6.1), and the green progress line at its foot (as R11.4.3); the title, artist and album, the controls, × and the pin show over a dark gradient, and rest as R15.4 says | 300 × 300 |
| **Details** | The Card without the cover: track, title, rating, artist, year and genre, the waveform seek bar with the times, and the controls | 300 × 240 |
| **Disc** | The cover as a round disc, a progress ring around it in the `progress` colour that seeks as the waveform seek bar does (R11.2: a click jumps there, a drag scrubs round it, the time under the pointer in a tip, the ring a little thicker under it), the spectrum as short rays around the ring, then title, artist and album, and the controls | 264 × 320 |
| **Radial breath** | Laid out as the Disc: in the disc's place its radial analyzer (R11.5) with 72 rays, its ring moving as R11.5.2 says; then title, artist and album, the progress as a thin gradient line, as Analyzer's (it doesn't seek), and the controls | 264 × 320 |
| **Radial cymatic** | Laid out as the Disc: in the disc's place a round sand plate, its faint disc and thin rim, half as wide as the whole, its sand as Cymatic's (R11.6.1, R11.6.2) in tighter lines, its figures taking turns as Cymatic's do with Cycle pattern checked (R11.6.5), and round it the 72 rays of a radial analyzer (R11.5); then title, artist and album, the progress as a thin gradient line, as Analyzer's (it doesn't seek), and the controls | 264 × 320 |
| **Radial ripple** | Laid out as the Disc: in the disc's place its radial analyzer (R11.5) with 72 rays, its ring moving as R11.5.2 says; then title, artist and album, the progress as a thin gradient line, as Analyzer's (it doesn't seek), and the controls | 264 × 320 |
| **Radial scope** | Laid out as the Disc: in the disc's place its radial analyzer (R11.5) with 72 rays, its ring moving as R11.5.2 says; then title, artist and album, the progress as a thin gradient line, as Analyzer's (it doesn't seek), and the controls | 264 × 320 |
| **Radial wave** | Laid out as the Disc: in the disc's place its radial analyzer (R11.5) with 72 rays, its ring moving as R11.5.2 says; then title, artist and album, the progress as a thin gradient line, as Analyzer's (it doesn't seek), and the controls | 264 × 320 |
| **Remote** | The right half of the Strip: the ten-bar spectrum and the time, the controls, × and the pin, and the progress line; the song's title and artist are its tooltip | 346 × 76 |
| **Strip** | One row: the cover, title, artist and album, a ten-bar spectrum (R11.3's bands gathered into ten) with the time under it, the controls (R15.4), × and the pin, and the progress as a gradient line along the bottom | 576 × 76 |

R15.4. **Controls.** Every layout has shuffle, previous, play/pause, next and repeat, then **⋮**,
which opens the same menu as a right-click; and **×** and the pin. Where the controls end inside the
layout, ⋮ comes right after repeat; where they run to the window's edge (Cover, Analyzer's pill), it
sits at their right end. In **Cover** and **Analyzer** the song, the controls, × and the pin show on
a mouse move over the window or a key press, and go to rest 2 seconds after the mouse stops, leaving
the picture, its spectrum or the analyzer, and the progress; they stay while the pointer is over a
control, a control was given the focus by Tab or Shift+Tab (not by a click), or a menu is open, and
show for a moment when the song changes. As Now Playing's do (R11.4.2), they show only while the
window is the active one, never for a modifier key pressed alone, and go to rest at once when the
pointer leaves the window or another app or window becomes the active one. They fade in over about 0.2 seconds and out over 0.4, at once with Reduce motion on
(R18.5). The scroll wheel over it changes the volume; Space, ← / → and Ctrl+→ / Ctrl+← work as in
full size (R6.9) while it has focus. Its right-click menu (`M02-mini-player-menu`) lists the twelve
layouts by name, in alphabetical order as R15.3 does, the current one checked, then **Sleep timer** (R7.10), **Move** and
**Size** (R18.2), the pin's **On top** and **All spaces** (R15.2), and **Full-size mode** with its key, F6. Dropping songs onto it
adds them to the queue (R7.2).

R15.5. **Visuals.** Its spectrum and analyzer come from the same audio as Now Playing's (A5.2),
and stop drawing when it is hidden, covered by a full-screen window, or playback is paused (as
R11.3.2). With no song playing it shows the last one, paused.
