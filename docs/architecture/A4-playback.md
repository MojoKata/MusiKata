# A4. Playback

MusiKata plays the audio itself: it decodes each song, applies the gain and the equalizer, and
hands one continuous stream to the sound device. That is what makes gapless playback (R7.6) and
the equalizer (R19) possible (A1.7.4).

A4.1. **The pipeline.**

```
 file ──PyAV decode──▶ trim encoder padding ──▶ resample to the device's rate ──┐
                                                                                ▼
 sound device ◀── QAudioSink ◀── volume ◀── ring buffer (≈2 s) ◀── equalizer ◀── ReplayGain
                                                 │
                                                 └──▶ the analyzer's ring buffer (A4.3)
```

- **Decoding** is PyAV, the Python binding of FFmpeg, whose wheels carry FFmpeg's decoders for
  every kind of R2.2. Qt's own `QAudioDecoder` can't seek and doesn't report encoder padding, and
  `QMediaPlayer` plays files one at a time with a gap between them.
  A file whose format FFmpeg can't work out by itself, such as an MP3 in a WAV wrapper behind an
  ID3 tag (#157), is opened again as the kind its first bytes say, then as the kind its
  extension says.
- **Output** is Qt Multimedia's `QAudioSink` in pull mode, reading float samples from a ring buffer
  at the device's own sample rate. In pull mode the sink asks for samples on the thread it lives on,
  so it lives on the playback thread, which runs its own event loop, and its own buffer is set to
  about 250 ms: a busy GUI thread or a wait for Python's lock never starves the device. Each sink
  is made on the GUI thread and moved there (`musikata.player.Sinks`), as a song opens or moves
  to another device: making one takes Qt's connection locks, which the playback thread, holding
  Python's lock, could wait on while the GUI thread holds one and waits on Python's lock
  (`docs/process/coding.md`, "Threads and processes").
- The playback thread (A1.3) decodes and processes blocks of about 20 ms until the ring buffer
  holds two seconds; the device pulls from it on its own schedule, so a busy GUI or a slow disk
  doesn't stop the sound.
- The volume is applied as the device pulls, after the ring: applied before it, a change would
  be heard two seconds late.

A4.2. **The queue and the joins between songs.** The queue lives in `musikata_core.audio` as a
list of song ids with a cursor and a shuffle order (R7.2, R7.3). Ten seconds before a song ends,
the next one is opened and its first blocks decoded, and its samples follow the last samples of the
current one in the same stream, so there is no gap:

- Everything is resampled to the one rate the device runs at, so songs of different sample rates
  and channels join exactly. Songs of one rate go through the same resampler one after the other,
  so their join is what resampling them as one song would give; a song of another rate starts a
  resampler of its own where the last one's output ends. At that seam each resampler is primed
  with its song continued past the seam by linear prediction (Burg's method), the one before
  forward and the one after back, and what it makes of the continuation dropped, so neither
  makes up an edge there: the seam doesn't click, and nothing of one song is mixed into the other
  (a crossfade is #4).
- The silence encoders add is trimmed: an MP3's start delay and end padding from its LAME or Xing
  header, an AAC file's from its `iTunSMPB` tag, an Opus file's pre-skip. Tests check each on
  generated files with a known number of samples. FFmpeg's demuxers read each of these and trim
  it as they decode, so MusiKata trims nothing again.
- A change of ReplayGain or equalizer preset at the join (R7.6.1) is ramped over 50 ms.

A4.3. **The analyzer's audio.** Each block the device takes from the ring buffer is also copied,
with its place in the stream and before the volume, into the analyzer's ring buffer of the last
second (A5.2; `musikata_core.audio.stream.Recent`), while a view that draws the spectrum wants it
(A5.5). The analyzer reads it up to the place the device reports it has played (its processed
time, which holds the device's own latency), so what is drawn is what is heard. The limiter's
look-ahead (A4.4) moves nothing: its frames are held back as the ring is filled, not delayed in
it, so a place in the stream is the same before and after the equalizer. A view keeps the spectra it draws itself (the
landscape's last few seconds, A5.3), so the ring needs only the device's buffer and a frame's
samples behind what was played.

A4.4. **Gain and the equalizer.**

- **ReplayGain** (R7.5) is a multiplication by `10^(gain/20)`, limited by the track's peak so it
  never clips.
- **The equalizer** (R19): each band's response is the standard biquad's of its type (the Audio
  EQ Cookbook's formulas), a graphic preset's ten sliders being ten one-octave bells. The bands'
  responses are added on a fine frequency grid, and the sum is turned into one minimum-phase
  filter (by its cepstrum, so it adds no delay), long enough that the lowest and narrowest band
  is still right, within 0.5 dB of its curve from 20 Hz to 20 kHz: four time constants of its
  slowest band's biquad (its pole, or a zero as near the unit circle), rounded up to a power of
  two. That is 16,384 samples at 44.1 and 48 kHz for every built-in preset and most others, at
  least, and 65,536 for R19.1's extreme (a +12 dB bell, Q 10, at 20 Hz; 32,768 at 62 Hz); twice
  those up to 96 kHz, four times up to 192 kHz. It is rebuilt when a band changes, crossfaded over
  50 ms, and applied block by block with NumPy's FFT: cut into parts of 1,024 samples at 44.1 and
  48 kHz (sixteen for 16,384, 64 for 65,536), each block's spectrum kept for the parts after it
  (uniformly partitioned overlap-save), so a block of 20 ms costs two FFTs of 2,048 and a sum over
  the parts. No SciPy is needed; at 44.1 kHz in stereo it costs 0.9 % of one core for 16,384
  samples and 1.5 % for 65,536 (3 % at 96 kHz, 8 % at 192 kHz for the longest). The filter is
  built and applied on the playback thread, where the samples are made: a build takes 3 to 8 ms
  at 44.1 and 48 kHz (18 ms at 96 kHz, 45 ms at 192 kHz for the longest), while the device plays
  from its own 250 ms buffer, and the ring's two seconds are taken back only once it is built. A
  change is heard at once, not two seconds on: the ring is taken back to what the device has
  taken, and what the equalizer was given from there, which it keeps, is filtered again with the
  new filter crossfaded in.
- **Parametric to graphic** (R19.6): the ten slider gains are the least-squares fit of the ten
  bells to the parametric curve, in dB, sampled every twelfth of an octave and held to ±12 dB; how
  close they come is the largest difference between the two curves.
- **Never clipping** (R19.1): when a filter is built, its curve's largest boost is known. When the
  preamp plus that boost is above 0 dB, the level is lowered by the difference, ramped with the
  filter's 50 ms crossfade, and the panel shows by how much: the engine says the headroom of each
  filter it builds, at the device's rate, and the panel shows that one. A look-ahead peak limiter of 5 ms then
  catches the few peaks the filter's phase still pushes over full scale; on ordinary music it seldom
  acts. Its look-ahead is taken from what is decoded ahead: the last 5 ms given are held until what
  follows them is known, or the stream ends, so the sound and the analyzer (A4.3) are not delayed.
  Off, the equalizer holds nothing and leaves the samples untouched.
- **Volume** is applied last, so the equalizer works at full resolution.

A4.5. **The system's media controls** (R7.8):

| Platform | How | Dependency |
|---|---|---|
| Linux | MPRIS 2 (`org.mpris.MediaPlayer2.musikata`) on the session bus, with `QtDBus` | none beyond PySide6 |
| Windows | System Media Transport Controls, through `ISystemMediaTransportControlsInterop` for the window | `winrt-Windows.Media` (PyWinRT), Windows only |
| macOS | `MPNowPlayingInfoCenter` and `MPRemoteCommandCenter` | `pyobjc-framework-MediaPlayer`, macOS only |

Each is a small module behind one interface (`now_playing(song)`, `state(playing)`, `seeked(position)`
for a song moved other than by playing on, which MPRIS's `Seeked` and the other platforms' timelines
need, and signals for the commands), so the rest of the app doesn't know which is in use, and a
platform without one still plays.

A4.6. **Seeking and devices.** A seek (R7.4) asks PyAV for the nearest keyframe before the
position, decodes forward to the exact sample, and replaces what is in the ring buffer, so the
sound moves within a block. Output devices are listed by `QMediaDevices`; when the device in use
goes away (`audioOutputsChanged`), playback pauses, a new `QAudioSink` is opened on the default
device at its rate, and the stream resumes from the same sample when the user presses play
(R7.7). The `QMediaDevices` watched is made and connected as the engine is made, on the GUI
thread, and moves to the playback thread with it: connecting to it connects it to Qt's own list of
devices with Python's lock held, under Qt's connection locks (`docs/process/coding.md`, "Threads
and processes").
