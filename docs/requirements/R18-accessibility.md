# R18. Accessibility

MusiKata is usable without a mouse, without sight, with large text, and without motion. These
hold in every view, dialog and window, the mini player's included.

R18.1. **Screen readers.** Every control has an accessible name, role and state (Qt Quick's
`Accessible`), so Orca, NVDA, Narrator and VoiceOver can use MusiKata:

- list rows read as a sentence ("Signal Fires, Lumen Drift, Glass Harbor, 4 minutes 18, rated 5
  stars, playing");
- covers and mosaics are named by what they show ("Cover of Glass Harbor", "Folder Lumen Drift,
  3 folders, 37 songs, 2 to fix");
- the short messages of R6.7, a scan's progress and the end of a long lookup are announced;
- the visualizations are described, not read: "Waveform, 1 minute 38 of 4 minutes 18".

R18.2. **Keyboard.** Everything can be done from the keyboard (R6.9), with focus always visible.
What is done by dragging has another way: **Add to playlist…** and **Play next** instead of
dropping, Ctrl+Shift+↑ / ↓ to reorder a playlist, the arrow keys to seek and to set a rating.

R18.3. **Text size and scaling.** MusiKata follows the system's display scaling, fractional
scaling included, and its text size. **Text size** in Settings (R13.8) scales the whole interface
from 80 % to 200 %; every view stays usable at 150 % and 200 % on the 1280 × 800 window of R6.2.1,
with text elided, never cut off or overlapping (the tour checks each size). Above 150 % the
window's smallest size in full size grows with the scale, so its content never has less room than
at 150 % (960 × 600 at 150 %, 1280 × 800 at 200 %). Ctrl++ and Ctrl+- (Cmd on macOS) step it to
the next of R13.8's steps up and down, and Ctrl+0 sets it back to 100 %, in the main window and
the first start's. At every Text size, what the pointer hovers and clicks is what is drawn under it.

R18.4. **Contrast and colour.** Text is at least 4.5:1 against what it is drawn on, and large text,
icons and the lines that bound controls at least 3:1 (WCAG 2.2 AA), in both themes; a test checks
every text token against every surface it is used on (R6.2), in every palette (R6.2.3). What is
drawn in a palette's own colours is held to less, so that each keeps its hue: links and other text
in the accent's colours, and the words on the primary buttons, at least 3:1, under WCAG AA's 4.5:1
for text of their size; the visualizations' gradient and the progress at least 2:1 on the window.
Two marks on the accent are the exception, near white in the dark theme as a slider's thumb is: the
knob of a switch that is on and the number on the equalizer's chosen band (#218); on an accent too
bright for white (Citrine's) both are dark, as the words on its primary buttons are. Nothing is told
by colour alone: chips carry an icon and a word, path-match dots (R2.9.5) have a tooltip and are in
the folder's accessible name, and old and new values in previews (R3.7) are struck through and
labelled, not only red and green.

R18.5. **Motion.** **Reduce motion** (R13.8) follows the system's setting by default. On, views
change without sliding or fading, lyrics jump to the current line instead of scrolling (R17.2),
and the moving visualizations (the 3D analyzer, the radial analyzers, Cymatic, the cover's
spectrum, the mini player's) are
replaced by the song's still waveform. On, the covers of what's playing in the library's lists
have only their progress line (R2.6.1), and the wheel moves a view at once, without gliding
(R6.13). Nothing in MusiKata ever flashes more than three times a second.
