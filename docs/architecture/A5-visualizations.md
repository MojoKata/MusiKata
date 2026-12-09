# A5. Visualizations

A5.1. **Waveforms** (R11.1). A worker process (A1.3) decodes the song with PyAV (A4.1) to mono
floats and reduces it to 2,000 peak pairs (the largest and smallest sample in each slice), whatever
the song's length: enough for a 1920-pixel-wide view at two bars per pixel or fewer. The peaks are
stored as a 16-bit blob (8 KB a song) in the `waveform` table, keyed by the audio hash (A2.3), so
retagging or moving a song keeps its waveform. Views draw as many bars as fit and take the largest
peak of the slices under each bar.

A5.2. **The spectrum** (R11.3). Each frame takes the newest 4,096 samples from the ring buffer of
A4.3, mixes them to mono, applies a Hann window and runs NumPy's `rfft`. The magnitudes are gathered
into bands spaced logarithmically from 32 Hz to 16 kHz (each band the largest magnitude in its
range, which keeps the low bands, a few bins wide, from looking empty), converted to dB, and clamped
to a 60 dB range. Each band rises at once and falls at a set rate, so the landscape doesn't flicker.
A 4,096-point FFT is well under a millisecond in NumPy, a small part of a 16 ms frame.

A5.3. **Drawing.** Both are custom Qt Quick items that build their geometry for the scene graph
(`QSGGeometryNode`) instead of painting with `QPainter`, so drawing is done on the GPU and 60
frames a second costs the CPU little more than the arithmetic of A5.2.

- The waveform is one triangle-strip node, its vertices coloured (the played bars in the gradient,
  the rest grey), rebuilt only when the size, the peaks or the play head's bar changes. One node,
  not one per colour: PySide hands Qt only the node `updatePaintNode` returns, and a child node
  made in Python stays Python's to delete, behind the render thread's back. Qt Quick's software
  renderer (offscreen, and where there is no GPU) draws no custom geometry, so there the same
  bars, square-ended, are painted into an image (`QPainter`) shown by one image node, as the
  analyzer's slices are. Not a rectangle node per bar: each frame that renderer works out the
  region every opaque node hides and every node's region left to paint, and hundreds of bars of
  every height made those regions of thousands of rectangles, copied for each node under them, so
  a frame of Now Playing took half a second and gigabytes.
- The analyzer keeps the last N spectra (the speed of R11.3.1 sets N). Each frame it projects them
  into a perspective landscape: depth scales a slice's width and height towards a vanishing
  point and moves it up towards the horizon. Slices are drawn back to front, each as a filled
  strip in the background colour (which hides what is behind it) under a line strip in its
  colour, the colour stepping from cyan at the front to violet at the back. It too is one node: a
  triangle strip of every slice, each line a thin band of triangles about its points (the scene
  graph draws lines one pixel wide at most). Where Qt Quick renders in software, the same slices
  are painted into an image (`QPainter`) shown by one image node, made at the first render: the
  software renderer places a node added under one it has drawn already without the item's place,
  so no node is added later, there or in the waveform's.

A5.4. **Why not Qt Quick 3D or Qt Graphs.** Both could draw a 3D surface, but they add large
modules to every download (A6.3), their look would need much undoing to match R6.2, and the
landscape's "3D" is a projection of 2D lines that the scene graph draws directly. The mockup
`N02-now-playing-3d-analyzer` is drawn with the same projection.

A5.5. **When nothing is shown** (R11.3.2, R11.5.3), neither the 3D analyzer, a radial analyzer
(A5.7) nor the cover's spectrum (A5.6) on screen, in Now Playing or the mini player (R15.5: its
Analyzer, its radial layouts and its spectrums), they
stop requesting frames, and the playback thread stops copying blocks into the analyzer's ring
buffer (A4.3) until one is shown again. The 3D and radial analyzers share how (analyzeritem.py's
`Paced`): each stops when hidden, its window minimized or playback paused, its last frame kept.

A5.6. **The cover's spectrum** (R11.4.3) is the spectrum of A5.2 gathered into 32 bands, drawn as
one translucent geometry node over the cover image and updated at 30 frames a second, which is
plenty for bars that size; the progress line is a plain rectangle moved with the position. It
costs about as much as the now-playing bar's waveform, so it needs no setting to turn it off.

The cover of what's playing in the library's lists (R2.6.1) is drawn by the same item, one for
the full-size window, lent to the playing cover shown (CoverBars.qml): a QML item of a Python type
is never let go while its window lives, since PySide keeps its wrapper, so one made in each
playing tile or row would be kept, about 45 KB each, every time a list made that row again or a
page was opened. Lent to no cover, or with Now Playing over the lists, it is hidden, so it draws
nothing and asks the ring for nothing (A5.5). Its bars there are black or white, the shade picked
from the cover's thumbnail with its colour (R6.2.2), off the GUI thread and kept beside it, each
bar over a halo a pixel wide in the other shade; where Qt Quick renders in software they are
rectangle nodes made at its first draw, enough for every bar and its halo, since a node added
later is placed without the item's place.

A5.7. **The radial analyzers** (R11.5) are one Qt Quick item, `Radial` (radialitem.py), whose
`kind` picks the ring: breath, wave, scope or ripple (R11.5.2). Its arithmetic is plain NumPy in
`musikata_core.analysis.radial`, laid out each frame from the item's size and the ring's.

- **What is drawn,** back to front: the middle's glow, a fan of triangles from the gradient's
  middle colour at the centre out to nothing at the ring, its brightness from the loudness; a faint
  glow from the ring out to the curve, a pair of triangles a stretch of the curve, each in its
  band's colour, fading outwards; the rays, a band each from just beyond the ring, low to high
  clockwise from the top as the Disc's, in its colour along the gradient at 75 %; the curve, a
  Catmull-Rom spline through the rays' distances from the centre, about 384 points round, never
  inside the rays' starts, each stretch coloured from one ray's colour to the next's and drawn as
  a band of triangles (the scene graph draws lines one pixel wide at most); and the ring's lines,
  coloured round the ring from cyan at the top to pink at the foot, alike on both sides, so it has
  no seam. At 96 bands a frame is about 2,700 to 3,000 triangles, and its arithmetic about a
  millisecond (measured in tests/test_analysis_radial.py).
- **The ring's size** is a fifth of the window's shorter side across (R11.5.1), in the
  interface's pixels so it is the same share at any Text size (R18.3), followed as the window is
  resized, or given (the mini player's); it is centred in the item, which fills Now
  Playing's view, so as the bar slides away the centre glides down with the view's middle while
  the ring keeps its size, and a full band's ray reaches 6 % of the view's shorter side from its
  nearer edge. The mini player's four radial layouts (R15.3, M05) give it 72 bands and a square
  212 px across where the Disc's ring and rays are, its ring 90 px across, the rays ending by the
  same 6 % rule, in the layout's 264 × 320 drawn at the card's size as the Disc's is.
- **The loudness** is the RMS of the newest 2,048 samples, in dB below full scale, the 42 dB under
  it mapped to 0 to 1, followed so that it rises most of the way in 0.05 seconds and falls at 0.8
  a second, as the bands rise at once and fall at a set rate (A5.2): breath's ring and the
  middle's glow don't jitter with every frame. Breath's ring is 72 % to 98 % of the ring's radius
  from silence to full loudness, its two echoes its sizes 0.12 and 0.24 seconds before; wave's
  eight ripples and its fainter five turn at 0.25 and 0.15 radians a second, their height from
  the loudness.
- **The scope's samples** are the last 0.04 seconds of the same block the spectrum takes, mixed
  to mono and resampled to 240 points, wrapped down the right half from the top and mirrored onto
  the left, pinched to the ring at the top and the foot so the halves meet.
- **The onset detector** (`Onsets`) is fed each frame the mean level of the bands under 150 Hz
  and the time; a ripple starts when that level is at least 0.15 and 0.1 (6 dB) above its
  average over the last second, and the last started 0.25 seconds ago or more. Each ring grows from
  the centre out to the rays' starts, easing out, and fades over a second, then is dropped. Music
  with no clear beat stays near its average and starts few rings or none, leaving only the
  middle's glow moving.
- **One node.** As the Disc's (A5.3), everything is one geometry node of triangles coloured per
  vertex, its vertices worked out on the GUI thread each frame; where Qt Quick renders in software
  the same parts are painted with `QPainter` into an image shown by one image node made at the
  first render: the middle's glow as a radial gradient, the glow out to the curve as a polygon a
  band, the rays with round ends, the curve a line a band, each ring in 32 lines of its colours.
- **Frames** are the 3D analyzer's (R11.3.2, A5.5): the display's rate up to 60 a second, 30 when
  frames come late, nothing while hidden, minimized or paused. The tour's screens show a still
  moment of each ring round generated levels (`Motion.hold`), as nothing is heard while they are
  taken.
