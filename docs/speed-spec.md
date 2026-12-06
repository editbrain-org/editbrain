# Speed changes and optical flow: spec

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

Four points were open when this was written; what was chosen is marked **Decided**. The
page gathers what was decided before it (the first design of it; the tools
strip, board 10 of the alpha mock-ups; the sync and multicam plan) and adds what nothing
covered then: variable speed, fit to fill, how sound follows, how the interface shows
speed, and the optical flow method.

## What is decided already

- Speed changes are the third part of Alpha 2, after timeline renders and effects
  (both built). First: freeze frame, constant speed and reverse, changing time rather
  than pixels, so they live in the timeline model and **sound follows**.
- **Optical flow** is an option on them: frames made between frames
  for slow motion and smooth retimes, shown live where it can be and through the
  timeline's renders where it cannot. The method was left to choose.
- A **rate stretch** tool on the timeline's tool strip comes with speed changes.
- **Multicam:** retime sits above the angle choice, so switching angle keeps a speed
  change ("a retimed, reframed segment still switches angle").
- Renders: sound is never rendered; item renders carry transparency.

## Where the engine was before step 1

Nothing knew about speed. An item was `start`, `dur`, `source_in`, `slip`, `props`, and
every place that turned record time into source time assumed one to one: `Item::source_at`
had few callers and about fifty places worked out `source_in + (t - start)` themselves
(playback's picture and sound pieces, the transport's frame choice, waveforms, trims,
edits, renders' hashes, compare, multicam, markers, transcript words, interchange, and a
dozen places in the shell). Frame rate conversion existed (a clip at another rate plays at
its own speed: `Timed` in the transport, floor of the source frame). Reverse existed only
as transport play. Sound: shuttle picked the nearest sample, there was no time stretch.
Interchange: OTIO and AAF speeds were read and then **dropped without a mark**, against
docs/avid-conversion.md (fixed in step 1).

## The model

A speed change is a property of the timeline item, not a new clip: the item keeps its
`start`, `dur` and `source_in` (now: the source time at the item's first frame), and a
**time map** says which source time plays at each record time. One function in the
timeline crate answers that (`Item::source_at`), and every place above goes through it.

| Kind | Stored | Source time at record time t (u = t - start) |
|---|---|---|
| Normal | nothing | source_in + u |
| Constant speed | rate as a fraction (50% = 1/2, 200% = 2/1), exact | source_in + u × rate |
| Reverse | a negative rate (-100% = -1/1) | source_in - u × rate's size |
| Freeze | rate 0 | source_in |
| Variable speed | keys of speed % at times in the item's clip (step 6) | source_in + the speed's integral to u |

- Kept as the item's `editbrain.speed` property: `{"rate": [num, den]}`, plus how
  in-between frames are made (`"frames"`) and what sound does (`"sound"`); variable
  speed is the item's "speed" keyframes (step 6). Rates are fractions, so 50% of 23.976 lands on exact
  frames forever and undo, compare and renders' names stay exact.
- Variable speed keys are at times in the **item's clip** (source time), as every
  other keyframe is, so trims, splits and moves need nothing done to them and the ramp
  stays with the picture it slows. The first plan put them in the item's own time
  (record time from its start), on the ground that keys in source time can't say which
  source time plays; a ramp along the clip works out exactly all the same (step 6).
  The item's other keyframes stay in source time, so a fade keyed on a moment of the
  picture stays on that moment whatever the speed.
- Trims and edits go through the map: trimming a 50% item's tail by 10 frames uses 5
  frames more of the clip. An edit that would run past the media is refused as now.
- Speed is kept in the hash that names renders, so a speed change makes them stale.

## Picture: how in-between frames are made

At 50% every other frame falls between two of the clip's. Three ways, chosen per item
("Frames"):

| Way | What it shows | Live? |
|---|---|---|
| **Nearest frame** | Each frame shown twice (at 50%) | Yes |
| **Blended** | The two frames either side mixed by how near each is | Yes (the layer decodes two frames a tick) |
| **Optical flow** | A new frame made by following the motion between the two | Rendered: plays nearest frame until its render is done, the render bar striped (queued, rendering) over it meanwhile, green once made |

Above 100% the clip's frames are skipped (or blended, which reads as motion blur).
Freeze is a held frame and needs none of these.

### The optical flow method

| Method | Quality | Speed on the test machine (2080 Ti) | License | Notes |
|---|---|---|---|---|
| **Learned interpolator (RIFE 4.25)** | Best of these on ordinary motion; trouble with very large motion and thin things crossing | Fast enough for background renders | MIT (code and weights) | Runs in the learned tracker's CUDA venv, as a pass writing item renders |
| Learned (FILM) | Better on large motion | Slower than RIFE | Apache-2.0 | A second choice if RIFE fails on a shot |
| Classic dense flow (OpenCV DIS) + warp | Visible tearing at edges on fast motion | Fast, CPU | Apache-2.0 | A fallback on machines without a CUDA card |
| The card's optical flow hardware | Coarse (4×4 blocks on this card's generation) | Fastest | Closed SDK | Not open: against the open core |

**Decided: RIFE and FILM.** RIFE 4.25 by default, FILM chosen per item for
large motion (Optical flow (RIFE) and Optical flow, large motion (FILM) in Frames), both
through the timeline's renders (an optical flow item is rendered in the background like
any yellow stretch), classic flow where there is no CUDA card.

## Sound

**Decided: Left out by default**; each item can be set otherwise ("Sound" on the item):

- **Pitch kept** (time stretched): the voice stays the voice. Signalsmith Stretch (MIT,
  a Rust wrapper exists) sounds best between about 75% and 150%; outside that it gets
  watery, as every stretcher does.
- **Varispeed**: as tape, slower is lower. Cheap and clean at any speed; how film
  editors traditionally heard it.
- **Left out** (the default): the sound item silent while its speed isn't 100%.

Reverse plays the samples backwards. Freeze is silent. Linked sound follows its picture's
speed change unless unlinked first.

## The interface (mock-up first, per the design guide)

- **Speed…** on an item's right-click, the Clip menu and a key: a box with the speed
  (%), Reverse, and what stays: **the item's length** (more or less of the clip plays) or
  **what plays** (the item grows or shrinks; what follows ripples on a ripple edit, is
  overwritten otherwise). **Decided: the item's length** by default.
- **Freeze frame** at the playhead: the frame held, for a length typed or the usual
  (2 s), cut in over what follows (or spliced in).
- **Fit to fill:** with in and out marked on both source and record and their lengths
  different, the edit makes the speed that fits.
- **Rate stretch tool** on the tool strip: drag an item's end to change its speed, the
  clip's range kept.
- On the timeline: a speed badge on a retimed item (50%, -100%, Freeze), the filmstrip
  showing the frames that really play.
- The **Inspector** gains a Speed section: speed, reverse, Frames (Nearest, Blended,
  Optical flow), Sound (Pitch kept, Varispeed, Left out).
- Variable speed: a Speed lane in the item's keyframe drawer, as level and opacity have,
  a speed graph (%) with the keys' usual shapes.

**Decided with the mock-ups (boards 1–5 of "Speed changes mock-ups"):** no
default keys for Speed…, Freeze frame or Fit to fill (anyone can give them keys); the
speed label (50%, a backwards arrow and 100%, Freeze) beside a retimed item's name; Fit
to fill its own edit button beside Splice and Overwrite; the rate stretch tool doesn't
snap to set speeds (its end snaps as any trim's does).

## High-frame-rate footage

Ingest conforms 120 fps (and anything off the list) to the nearest supported rate,
keeping running time, so a 120 fps take arrives as 60 and half its frames are gone
before a slow motion can use them. **Decided:** keep high-frame-rate files at their own
rate (the Timed path plays them at their real speed in a 23.976 or 25 sequence), with a
**Play every frame (slow motion)** speed that plays them frame for frame: 120 fps in
23.976 is 20%, true slow motion with no frames made.

## Interchange

Constant speeds, reverse and freezes go out and come in: OTIO LinearTimeWarp and
FreezeFrame, AAF speed control, EDL M2 lines (negative for reverse, a freeze as such),
FCP 7 XML's time remap where it is linear. Variable speed is written as its average speed
with a marker and a report line, as other things left out are. Speed read on import is
kept (no longer dropped without a mark).

What exists: OTIO, AAF and EDL M2 speeds are read; OTIO and AAF write them. The EDL and
FCP 7 XML exports leave a speed change out (the clip written at its own speed) and report
it; see Not built.

## Build order

Each step with its checks. What each became is in the sections after the list.

1. **The time map in the engine:** the speed property, `source_at` through it and every
   place in the engine and shell that works out source time moved to it; constant
   speed, reverse and freeze; trims and edits; playback with Nearest frame; sound
   left out (the default), varispeed and reverse; renders' names; interchange in and out; the silent drop fixed.
   Checked by frame-exact tests (50% of 23.976 for an hour lands where it should).
2. **The interface:** a mock-up first, then Speed…, Freeze frame, Fit to fill, the
   rate stretch tool, the badge, the Inspector's Speed section.
3. **Sound with pitch kept** (Signalsmith Stretch in the audio engine).
4. **Blended frames live** (a layer taking two frames a tick).
5. **Optical flow:** the RIFE and FILM workers as a pass writing item renders,
   background rendering of optical flow items, classic flow without CUDA, checked
   against a known motion.
6. **Variable speed:** the speed lane in the keyframe drawer, ramps through all of the
   above.
7. **High-frame-rate footage at its own rate** and Play every frame.

## Step 1: the time map

- **The model** (crates/timeline/src/speed.rs): `editbrain.speed` on an item, `{"rate":
  [num, den], "frames", "sound"}`; `Item::source_at` goes by it, `time_of` is its inverse,
  `source_span` what an item uses. Trims move the clip by the item's speed, splits carry
  on where they were, markers and Boss points are found through it.
- **SetSpeed** (Python `set_speed`): keeps the item's length (the default) or what plays
  (rippling, or overwriting and leaving filler); turning an item round plays the same
  frames the other way (its first frame is the one it ended on); refused past the media.
  100% with nothing else set takes the property off.
- **Playback**: the transport's `Timed` carries the rate; a retimed item's frames are
  chosen by time (Nearest frame; Blended and Optical flow are steps 4 and 5). Handles and keyframes go by it; renders' names carry the rate only
  where there is one, so renders made before keep their names.
- **Sound**: left out at a speed unless the item says varispeed (read between the file's
  samples; backwards reads backwards; a freeze is silent). Waveforms show what a varispeed
  piece plays.
- **Interchange**: OTIO (LinearTimeWarp, FreezeFrame), AAF and EDL M2 speeds come in and
  OTIO and AAF write them; FCP 7 XML and EDL report them left out on export.
- **Checked**: crates/timeline/tests/speed.rs, the audio crate's varispeed test,
  python/speed_check.py (frames marked with their number in bars, read back from frames
  exported at 50%, backwards, freeze and 200%; past the media; sound; an OTIO round trip;
  what GetItemTimes says against the frames exported).

## Step 2: the interface

The shell has none of the speed's arithmetic (`python/editbrain_shell/speed.py`). What a
retimed item says beside its name, its rate and the clip it uses come with the item
(`retime` on GetTimeline's items). Which clip time plays at a moment of an item, and when
a clip time or a file frame plays (thumbnails along a clip, keyframes on the drawer's
lines, mask and stabilize marks, paint strokes), is asked with `GetItemTimes`: once for an
item as it is, the answers kept until its place, length, speed or speed keyframes change,
so a redraw asks nothing. An item at 100% is one to one from its source in and is not
asked about.

- **python/editbrain_shell/speed_ui.py**: Speed… (the Speed box, board 1), Freeze frame…
  (held at the record playhead, 2 s the first time, over what follows or spliced in; its
  length and way kept as preferences), Backwards, Remove speed effect, Frames and Sound at a
  speed, and Fit to fill (all four marks; the speed that fits, an overwrite). No keys.
  Freeze frame, Fit to fill and Add a speed keyframe are the engine's `FreezeFrame`,
  `EditByMarks` (kind "fit") and `AddSpeedKey`: the shell says which picture or pieces
  and asks the length.
- **The timeline**: the speed label after a retimed item's name; sound left out drawn
  striped with a dashed outline; the clip's right-click Speed submenu (Frames and Sound
  ticked); the Rate stretch tool (a clip's end dragged as far as the mouse moves, snapping
  as trims do, never to set speeds; linked pieces with it, what follows moved).
- **The Edit menu**: Fit to fill after Overwrite; **the Clip menu**: a Speed submenu; Fit to fill a button
  by default (its own icon).
- **The Inspector**: a Speed section first (speed, Backwards, Frames, Sound), made just
  after the panel opens; set there a speed keeps the item's length.
- **Checked**: python/speed_shell_check.py (the box at 50%, the labels, the menus and no
  keys, Backwards, Frames, Sound, Remove speed effect, Freeze frame, Fit to fill at 72%, Rate
  stretch to 66.67%, the Inspector).
- **Cost**: the Inspector check asks that it open within 100 ms; it opened in 94 ms before
  the Speed section and in 98 to 121 ms with it (it swings by 20 ms run to run).

## Step 3: sound with pitch kept

Pitch kept: a sound piece at a speed set to Pitch kept is time stretched by Signalsmith
Stretch (MIT, the signalsmith-stretch crate, built from its C++ source) as it is read
(crates/audio/src/source.rs, `Stretching`): one stretcher a piece, carried from block
to block while playback reads on, started again where a read jumps (given the file at the
new place first, so its first samples are already right), the last block kept for a
second read of the same samples (each side of a pan). Backwards, it stretches the file
read the other way. Checked by the audio crate's test: a 1 kHz tone at 50% stays 1 kHz at
its level, read in blocks and after a jump. Waveforms draw a pitch-kept piece as they do a
varispeed one (from the file samples its time covers).

## Step 4: blended frames

Blended frames, live: over a blended retimed item playback lays the same clip one of its
frames on, as a layer of its own, its opacity each timeline frame how far that moment is
past the frame below (0 on a frame of the clip's own), so the two either side cross-fade
(crates/engine/src/playback.rs, `blend_over`); the item's own keyframes and compositing
carry on in it. Where a transition plays on the item it shows the nearest frame. Checked by
the speed check: at 50% blended, the frame halfway between clip frames 50 and 51 reads the
one bar where their numbers differ at half brightness, the others clean.

## Step 5: optical flow

- **The worker** (python/flow_worker.py, its venv and models by scripts/flow_setup.sh in
  ~/.local/share/editbrain/flow): RIFE 4.25, the network written out again for inference
  (Practical-RIFE, MIT, its notice kept; weights loaded as tensors only, from a mirror
  checked by hash, the author's being on Google Drive alone), or FILM as TorchScript
  (dajes/frame-interpolation-pytorch v1.0.2, Apache-2.0, half precision) for large motion.
  It reads the clip at 16 bits a channel in order and writes the item's frames as DNxHR HQX
  at the sequence's rate.
- **In the engine** (crates/engine/src/flow.rs): a retimed item set to Optical flow plays
  from `flow/<name>.mov` in the project's render folder once it is made, named by the clip,
  the item's timing and speed, its length, the way and the sequence's rate; until then the
  nearest frame, and the file is asked for. The controller's tick makes one at a time while
  nothing plays (held still while something does), then builds what plays again. Status
  carries its progress (OpticalFlow), shown by the activity indicator.
- **The files are renders**, and play forwards and backwards. They are in the render cache (the
  render cache's own folders, read once a project); the render bar marks an item waiting for
  its file queued or rendering, and green once made; the sequence claims the files its cut
  plays, so a clean-up keeps them and lets go of old ones as recent; RenderTimeline makes
  those in its range first (and skips the stretch renders there, which would be of the
  nearest frames); background rendering leaves stretches waiting for one alone, and with it
  off a file is made only when asked for. A file holds the handles a transition plays into,
  and is named by its frames' places in the clip, so 50% backwards uses 50% forwards' file:
  made forwards (the worker reads forwards), played backwards (a Timed of -1 over it).
  Playing the timeline either way plays the made frames. Another project's render folders
  start flow afresh; a file deleted underneath is noticed.
- **Checked**: flow_check (a 50 fps picture halved and made again: RIFE 29.8 dB and FILM
  28.6 dB from the real frames against blending's 24.3, a kept frame unchanged) and the speed
  check (made in the background, then played: whole frames clean, a frame made between; the
  render bar before and after, the claim; with background rendering off, waiting till
  Render asks; backwards from the forward file; J and L over both, the file's frame at each
  timeline frame; under a centered dissolve, the frames past A's end made too, 45 in its
  file).

## Step 7: high-frame-rate footage

High-frame-rate files kept at their own rate: ingest keeps a clip at 47.952, 48, 100,
119.88 or 120 fps (media::time::Rate::CLIP_RATES; sequences stay at the eight SUPPORTED
rates), conforming only what is off those; a clip played alone plays at its rate. In a
sequence such a clip plays at its real speed as any other rate does (a 119.88 clip in
23.976 shows every fifth frame), and **Play every frame** (speed.every_frame: the clip's
right-click Speed submenu, the Clip menu's Speed, and a button in the Speed box when the
clip is faster than the sequence) sets the speed to the sequence's rate over the clip's
(20% there): true slow motion, no frames made. Ingest compares timecodes by their numbers
(past 99 fps FFmpeg writes three frame digits). Checked by the speed check: a 119.88 file
comes in unconformed, plays every fifth frame at 100% and every frame at 20%.

## Step 6: variable speed

Variable speed: an item's "speed" keyframes (percent, 1% to 10000%, forwards) make a ramp.
The keys are at times in the item's clip, as every other keyframe is, not in the item's
own time (the first plan), so trims, splits and moves need nothing
done to them and the ramp stays with the picture it slows. Between keys the speed changes
in a straight line along the clip (a hold steps; a curved key's way is cut into 16 straight
pieces), so where the clip is at each moment comes out exactly: a stretch of clip at a
straight-changing speed takes a logarithm of item time, turned back with an exponential
(timeline::speed::Ramp; the shell's speed.Ramp the same). The transport's Timed carries it
(transport::pacer::ClipTime); blended and optical flow frames follow it; its sound is left
out, follows it as varispeed sample by sample, or keeps its pitch along it (the
stretcher given, block by block, as much of the file as the ramp covers then). **Add a speed keyframe** (speed.add_key: the Speed submenu, the Clip menu's
Speed) puts one at the playhead at the speed there, and so does a key added to a speed
with none in the Inspector or the keyframe drawer (SetKey with no value: the engine gives
it the speed the item plays at); the keyframe drawer's Speed line shapes
it as any line; a constant speed set takes the ramp off; the label says "Ramp 100–40%".
Exported, a ramp is written as its average speed, reported. Checked by the timeline tests
(a fall from 100% to 50% takes ln 2 × 2 of the item, inverses both ways, a hold steps) and
the speed and speed shell checks (frames as GetItemTimes says them, the sound at 930 Hz
falling to 500, the command, the label and the drawer's line).

## Not built

- **A retimed item's words** are left out of the edit list and word tips (they aren't
  where the transcript puts them).
- **Sync's out-of-sync test and multicam's angle coverage** read an item's clip as one to
  one, whatever its speed.
- **EDL and FCP 7 XML export of a speed change** (M2 lines, FCP 7 XML's linear time
  remap): the clip is written at its own speed and the speed reported left out.

## Sources

- [Practical-RIFE](https://github.com/hzwer/Practical-RIFE) (MIT; 4.25 recommended by
  its author for most scenes)
- [FILM](https://github.com/google-research/frame-interpolation) (Apache-2.0; license to
  confirm for its weights before step 5)
- [signalsmith-stretch Rust wrapper](https://lib.rs/crates/signalsmith-stretch) (MIT)
