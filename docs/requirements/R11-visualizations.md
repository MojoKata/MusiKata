# R11. Visualizations

MusiKata's visualizations are kept few on purpose: a linear waveform of the whole song, a 3D
spectrum analyzer of what is playing now, four radial analyzers of it, the spectrum round a ring
that moves with the sound (#170), and Cymatic, sand on a shaken plate gathering on its still lines
(#172). All use the gradient of the design tokens, cyan to violet to pink (R6.2). With the picker
cleared, Now Playing shows the queue, and only a faint spectrum on the cover (R11.4.3). The mini
player (R15) carries small ones of its own.

R11.1. **The waveform** is the loudness of the whole song from start to end, drawn as thin rounded
bars mirrored about a centre line. The part already played is drawn in the gradient, the rest in
grey.

R11.1.1. A song's waveform is worked out from its audio the first time it is played, or ahead of
time for the next song in the queue, and kept in the cache (R1.5). Until it is ready a flat line
is shown, filling in as the decoding goes.

R11.2. **As the seek bar.** The now-playing bar's seek bar is the song's waveform (R6.5). Hovering
shows the time under the pointer; clicking or dragging seeks (R7.4).

R11.3. **The 3D analyzer** (`N02-now-playing-3d-analyzer`) shows the spectrum of the last few
seconds as a landscape: each slice is the spectrum at one moment, from low frequencies on the left
to high on the right, its height the level of each band. The newest slice is at the front, and
older ones recede towards the horizon, shrinking and turning from cyan to violet. Nearer slices
hide the ones behind them.

R11.3.1. The bands are spaced by octave from 32 Hz to 16 kHz, labelled along the front. The
number of bands (48, 96 or 128) and the speed (how many seconds the landscape holds) are set from
the gear in its corner, and kept. The radial analyzers (R11.5) draw the same number of bands.

R11.3.2. It draws at the display's refresh rate, up to 60 frames a second, and drops to 30 when
the computer can't keep up. It stops drawing when Now Playing is hidden, the window is minimized,
or playback is paused (the last landscape stays).

R11.4. **Now Playing** opens from the **Now Playing** button at the right end of the now-playing
bar (R6.5), or by clicking the bar's cover. It takes over everything above the now-playing bar,
the sidebar and the view's header included; its own top row has **‹ Library** on the left, the
visualization picker (R11.4.5), the **Lyrics** switch (R17.3) and the **Equalizer** button
(R19.2) in the middle, and the window
buttons on the right.

R11.4.1. With **Waveform** (`N01-now-playing-waveform`): the cover large on the left, then "Now
playing · Track 4 of 10", the title, artist, album, year and genre, the rating, and chips for the
format, bit depth and sample rate, bit rate and ReplayGain; the queue at full size on the right, as
with the picker cleared (R11.4.3), from the top down to just above the waveform; and across the
bottom the song's waveform, large, with the play head, its time, and minute marks, with no panel
behind it.

R11.4.2. With **3D analyzer**: the analyzer fills the view, with a small card of the cover, title
and artist in the top-left corner. With a radial analyzer (R11.5) or Cymatic (R11.6) the same card,
and all that follows here, holds as for the 3D analyzer. Its controls rest, as a video player's do
(`N11-now-playing-3d-analyzer-at-rest`): 2 seconds after the mouse stops, the top row (‹ Library,
the picker, Lyrics, Equalizer and the window buttons), the song's card, the gear's box and the
octaves' labels fade out, and the now-playing bar slides down out of view, leaving the analyzer,
grown into the bar's room. While the bar is away, a thin gradient line along the window's bottom
edge shows how much of the song has played, as the mini player's does (R15.3). A mouse move over
the window or a key press shows them again, and the song's change for a moment, only while the
window is the active one, and never a modifier key pressed alone (Cmd, Ctrl, Alt, Shift); they stay
while the pointer is over a control or the bar, a control was given the focus by Tab or Shift+Tab
(not by a click), or a menu, the Equalizer panel or Up next is open. They go to rest at once,
nothing holding them, when the pointer leaves the window (other than into a menu of its own) or
another app or window becomes the active one; the window becoming active again doesn't show them.
They fade in over about 0.2 seconds and out over 0.4, the bar sliding with them, at once with
Reduce motion on (R18.5). With Waveform, and with the picker cleared, they stay shown.

R11.4.3. With **the picker cleared** (`N03-now-playing-queue`): the playing song on the left and the
queue on the right.

- **The cover**, large, with the song's spectrum drawn over its lower part as 32 translucent white
  bars (the bands of R11.3.1 gathered into 32), rising and falling with the music, and along its
  very bottom edge a thin bright green line (`progress`, R6.2) showing how much of the song has
  played. Paused, the bars settle to nothing and the line stays. Under the cover: "Now playing ·
  Track 4 of 10", the title, artist, album, year and genre, the rating, and the format.
- **The queue** (R7.2) at full size: just its songs, in three groups, with no title and no
  panel behind them. **Played**: every song played, dimmed, oldest first; **Now playing**: the
  playing song, highlighted; **Coming up**: the songs added with **Play next** or **Add to
  queue**, then the rest of what is playing; each with its cover, title, artist and album, and
  length. Played's and Coming up's headings give their songs' count and time, as "(22 songs ·
  4h 30m)"; a group with no songs isn't shown. Above it, at its right, **Save as playlist…**
  (R8.3) and **Clear** as icons, each with its tooltip. A row under the pointer shows its drag handle and
  **×**; rows are reordered by dragging, and songs dropped on it are added (R6.10). It opens with
  the last song played just above the song playing, and goes back there when the song changes,
  unless it was scrolled by hand in the last 10 seconds. As it scrolls, each group's heading
  stays in view while its group does: it leaves its place over the group's first row only to stay
  at the top of the list, never the room its group takes, and goes with the group's last row; the
  rows go out of sight under it.

R11.4.4. **Esc**, **‹ Library**, or the **Now Playing** button again goes back to the view it was
opened from.

R11.4.5. **The visualization picker** is a drop-down showing the current choice with its icon
("3D analyzer ▾"). Its menu lists, in alphabetical order with no lines between them, **3D
analyzer**, **Cymatic**, **Radial breath**, **Radial ripple**, **Radial scope**, **Radial wave** and
**Waveform**, each with its icon, the current one checked (`N02-now-playing-3d-analyzer`,
`N18-now-playing-cymatic`); the choice is kept. A radial one's icon is its ring (R11.5.2) with
short rays round it; Cymatic's is a plate's rim with a four-lobed figure inside. A click on the
checked one clears the picker, and so does its **×**, left of its chevron, whose tooltip is
"Clear". Cleared, it shows "Visualization" in the muted colour, with no icon and no ×, and Now
Playing shows the song and the queue (R11.4.3); that is kept too.

R11.5. **The radial analyzers** (#170, `N13-now-playing-radial-wave` to
`N16-now-playing-radial-ripple`) show the spectrum of what is playing now round a ring in the middle of the view: each band
of R11.3.1 a ray out from just beyond the ring, low to high clockwise from the top, as the mini
player's Disc's rays (R15.3), as long as its band's level, in its band's colour along the gradient
at 75 %; a smooth curve through the rays' tips, each stretch of it in the colour of the rays it
joins; a faint glow filling the room between the ring and the curve; and in the ring's middle,
empty, a soft glow in the gradient's colours, the brighter the louder the music. There is no cover
and no progress ring: the card (R11.4.2) names the song.

R11.5.1. The ring at rest is a fifth of the window's shorter side across (160 px at 1280 × 800),
centred in the view, and a full band's ray reaches near the view's edge. As the bar slides away at
rest (R11.4.2) the ring keeps its size and its centre glides down with the view's middle
(`N17-now-playing-radial-at-rest`).

R11.5.2. Each moves its ring in its own way:

- **Radial breath:** the ring is one circle in the gradient whose size follows the loudness, with
  two faint echoes of the sizes just before fading behind it.
- **Radial wave:** the ring ripples evenly all the way round, the ripples taller the louder the
  music, over a fainter second wave of fewer ripples; both turn slowly.
- **Radial scope:** the ring is the sound's own wave, its last few hundredths of a second, wrapped
  round it and mirrored left to right.
- **Radial ripple:** a ring starts at the centre when the low bands rise well above their average
  over the last second, at most one every quarter second, and grows out to the rays, fading, over
  about a second; music with no clear beat starts few or none, and only the middle's glow moves.

R11.5.3. They draw, slow down and stop as the 3D analyzer does (R11.3.2), and with Reduce motion on
are replaced as it is (R18.5). The gear's box says only the bands ("Bands: 96"): they have no
speed.

R11.6. **Cymatic** (#172, `N18-now-playing-cymatic`) shows sand on a round plate shaken by the
music, gathering on the lines of the plate's figure that stay still, as on a Chladni plate. The
plate has no rim: the figure, its radius three eighths of the window's shorter side (300 px at
1280 × 800), is in the middle of the view, and its rings carry on out to the view's edges, the
outer ones as strong as the inner. Each grain is coloured by its angle round the centre, cyan at
the top to pink at the foot, alike on both sides, as the radial analyzers' rings are (R11.5.2).
The card and the gear sit over it as R11.4.2 says, and at rest the sand fills the window
(`N19-now-playing-cymatic-at-rest`).

R11.6.1. **The figure** is one of twelve, one a pitch class, the simplest at C: the strongest pitch
class in what is heard (the spectrum's energy, A5.2, gathered into the twelve) picks it. A new
pitch class must lead for about a quarter of a second before the figure changes, and when nothing
has a clear pitch (drums, noise, silence) the last figure holds. With Cycle pattern checked the
figures take turns instead (R11.6.5).

R11.6.2. **The sand** follows the loudness: quiet music gathers it in tight, fine lines, and loud
music shakes it looser, towards a cloud round them; each beat in the low bands (as radial ripple's,
R11.5.2) gives it a brief kick. Even settled, some grains stay loose, hopping clear of the lines.
When the figure changes no grain jumps: the sand slides from the old lines to the new.

R11.6.3. Its gear sets the sand, **Fine**, **Medium** or **Coarse**, Medium by default, and its box
says only that ("Sand: Medium"): Fine is more grains and smaller, Coarse fewer and larger, and
cheaper to draw. There are as many grains as the window's size asks at that density, about 48,000
in the view at Medium at 1280 × 800. The sand chosen is kept, and Settings' Cymatic sand (R13.8) is
the same setting. It is Now Playing's alone: the mini player's Radial cymatic keeps its own 2,000
grains (R15.3).

R11.6.4. It draws, slows down and stops as the 3D analyzer does (R11.3.2), and with Reduce motion on
is replaced as it is (R18.5).

R11.6.5. **Cycle pattern** (#174), a check item in its gear under the sand, with the tooltip "Cycle
the patterns instead of follow the music", unchecked by default, has the figures take turns in
place of the music picking them: from C up to B, then back down to C, and up again, each held for
Settings' Cymatic cycle (R13.8), 10, 15, 30 or 60 seconds, 15 by default. Only the time it draws
counts: the count stops while it doesn't draw (R11.6.4) and carries on across songs. Checked, the
cycle starts at the figure on screen, changing one interval later to the next one up (down from B).
The sand follows the loudness and slides from one figure to the next as R11.6.2 says. The choice
is kept, Settings' Cycle pattern (R13.8) is the same setting, and the mini player's Radial cymatic
cycles too, in the same order and at the same interval (R15.3).
