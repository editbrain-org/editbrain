# Audio Engine and Master Clock

How the audio engine keeps up to 128 lanes playing without underruns and reports position to the sample. The most is `MAX_TRACKS`. Clip, track and bus inserts run in the reader thread (`crates/audio/src/graph.rs`; docs/compositing-audio-spec.md, step 1). Code is in `crates/audio`; what each lane plays and at what level is worked out in `crates/engine/src/playback.rs`.

## The clock is the sample count

The audio device consumes samples at a fixed 48 kHz, so the number of samples the engine has handed it is the only clock worth having. Wall-clock time is never used on the timing path. A device that runs at another rate (44.1 kHz, 96 kHz) plays through `audio_dsp::resample::SincResampler` in the callback: the engine mixes 48 kHz blocks into it and the device's buffer is filled from it, so the count is still of 48 kHz samples, and what the resampler holds is added to the device's latency.

A **segment** says which timeline sample each output sample carries:

```
position(out) = origin + floor((out - start_out) × num / den)    while out - start_out < stop_after
              = rest                                               after
```

A loop's position also wraps back into `[loop_from, loop_from + loop_len)`.

| Transport state | num/den | stop_after |
| --- | --- | --- |
| Play | 1/1 | none |
| Reverse | -1/1 | none |
| Shuttle (M4) | 2/1, 1/2, -4/1 ... (at most 16x) | none |
| Play up to a bound (start or end of the timeline) | as played | samples to the bound, then rest on the last frame or 0 |
| Pause, seek | 0 | none |
| Scrub window, step | 1/1 | window length |
| Loop | 1/1 | none; the position wraps |

The mixer and the clock use the same formula, so they cannot disagree. Position reported to callers:

- `rendered_position`: the last sample handed to the device. Exact.
- `dac_position`: that less the device's reported latency, so roughly what is coming out of the speakers now. For output samples rendered before the current segment took effect, this follows the previous segment, so a transport change reaches the listener and the picture at the same moment.
- `now_estimate`: `dac_position` advanced by the time since the last callback, for the video pacer between callbacks (M4).
- `now_out`: the output sample estimated at the DAC now; the pacer looks ahead by asking the segment for `now_out + k`.
- A scrub window may name a `rest` position to hold at when it ends; stepping to a frame plays the frame and rests at its start.

## Threads

| Thread | Does | Never does |
| --- | --- | --- |
| Control (owner of `AudioEngine`) | Issues segments; allocates each segment's ring; drops rings the callback has finished with | |
| Reader | Fills the current segment's ring from the files, in playback order, one `pread` per contiguous chunk run | |
| Audio callback (cpal) | Takes frames from the ring, mixes to stereo with each lane's gain and pan, records the meters' peaks and a copy of the mix, delays the output for the sync offset, advances the clock | Allocate, lock, block, touch a file |

Every segment that plays gets a fresh lock-free ring (`rtrb`) of interleaved frames, one float per lane per sample, a second deep. The producer goes to the reader, the consumer to the callback through a lock-free command queue. The callback switches to a new segment only once its ring holds `prime_frames` (default 1024), so a seek never starts with silence; a pause or a silent seek has no ring and applies at the next block. Of several commands waiting, only the newest is taken. Rings the callback is done with travel back to the control thread, which drops them.

An edit swaps the tracks the reader reads (`set_tracks`, the number of lanes kept); sound already read ahead is from the old tracks until the next segment, and the transport issues one at once.

Because the reader produces frames already in playback order, reverse and shuttle rates cost the mixer nothing.

## Lanes, levels and roles

The mixer knows only lanes, each with a gain and a constant-power pan (`set_mix`, changed from any thread without a new segment). A sequence's sound track plays in one to three lanes, one for each pan its items need; each piece carries its item's level, applied as it is read (Nov 6 2026). Before that it was one lane for each gain and pan: An item's gain is its clip's gain (`editbrain.clip_gain`) times its track's level times its own (`editbrain.gain`) times its channel role's; its pan is its own (`editbrain.pan`), else its role's, else its track's. Tracks stay mono, Avid style: a role (FL, FR, FC, LFE, SL...) from the file's channel layout at ingest, a clip's track, or set by hand on an item only sets where it pans by default. Left and right go hard to their side, centers to the middle, surrounds and the like to their side 3 dB down, LFE is left out; a project can override any of these (`editbrain.role_mix`). Muted tracks, and while a track is soloed every other of its kind, are left out of what plays, and of a render made as heard. A playing sequence keeps eight spare lanes (so 40 for its own), and a level, a pan or a new track while playing is swapped in rather than a new session.

## A surround output

The output is stereo unless this machine's preference `audio.output` says 5.1 or 7.1 and
the device takes that many channels (else stereo, with the reason in status, `audio.
output_problem`). It is the machine's, not the project's: what is plugged into it.

- With a surround output every sequence plays through the mix graph (buses.rs), which
  makes the mix in the output's layout: a sequence's master bus in the same layout goes
  channel to channel, a stereo master goes to the front left and right, a 5.1 master on
  a stereo output is folded down (center and surrounds at -3 dB into their side, the LFE
  left out).
- The graph's output channels are the callback's lanes, each sent whole to one channel
  of the device (`set_route`) in the order FL FR FC LFE BL BR (SL SR): the order of a
  WAVE file and of HDMI. The stereo callback is as it was; a surround one is a second
  loop with the same fades.
- A track is placed in a surround bus by its surround panner (`graph::Place`): its pan,
  `editbrain.pan_depth` (front to back; the sides halfway in 7.1), `editbrain.pan_center`
  (how much of what is between left and right comes from the center speaker; 0 is a
  phantom center) and `editbrain.lfe` (a send to the LFE). The power is the same wherever
  the sound sits. With all three at 0 a track sits exactly where its stereo pan puts
  it, so a mix made in stereo is unchanged in a surround bus.
- Keyframes: a track's "pan_depth", "pan_center" and "lfe" keys beside its "pan", in the
  sequence's time. A lane whose place moves has its gains worked out from the keys every
  64 samples, at samples that are whole multiples of 64, and run straight between: the
  same sound however the reads fall, in playback and in a render, and no step to hear.
  In a surround bus a track's pan keys move it through the center speaker as Center
  says; in a stereo bus a moving pan is two lanes, hard left and right, as it was. A
  piece with a pan or a channel role of its own keeps it, and takes the track's depth,
  Center and LFE send.
- In the shell (`editbrain_shell/surround.py`): a pad on the strip of a track that feeds
  a surround bus, the panner it opens (Center, LFE send, the speakers lit by the same
  arithmetic the engine places with), and the speaker test as a picture of the room in
  Settings ▸ Sound. The strip's automation mode covers the pad and the panner's sliders:
  held while it plays on Touch, Latch or Write, a move is written as keyframes (the pad's
  as pan and depth together) and reduced as a level pass is (Automation, below); on Read the puck, the
  words and the lit speakers follow the keys. The timeline's keyframe drawer draws the
  lines Depth, Center and LFE send.
- Meters: each device channel's peak (`Meters.channels`), and the left and right of the
  stereo fold-down, which is also what the loudness meters read.
- Changing the preference opens what plays again on the device with that many channels.
- The speaker test (SetSpeakerTest) adds half-second bursts of filtered noise to one
  channel in the callback, over whatever plays and while parked: which speaker is which
  is found by ear, the one thing a meter cannot say.
- A render's sound is its preset's layout, whatever this machine's output is: stereo
  (the mix folded down if it is wider), or 5.1 or 7.1 for a preset that says so (`WAV
  5.1`, `ProRes 422 HQ 5.1`, or a preset of your own with `"layout"`). A surround file's
  channels are the mix graph's, in a WAVE file's order, with no pan applied after.

## Automation

A sound track's level, pan and place in a surround mix are written as its own keyframes (`level` in dB, `pan`, `pan_depth`, `pan_center`, `lfe`; in the sequence's time) from a control's moves while the record monitor plays, the way a mixing desk does (automation.rs). Each track has a mode, a view value of its sequence as mute is (`editbrain.automation`, `{"<track id>": mode}`, Read when absent; never an undo step):

- **Off**: the track's keys are left out of what plays; its fader sets its one level.
- **Read**: the keys play.
- **Touch**: while a control is held, what is played over is replaced by its moves; let go, it glides back to the keys in a quarter second.
- **Latch**: as Touch, but after it is let go it writes on where it was left until playback stops.
- **Write**: everything played over is replaced by the control's value, held or not.

The pass is the engine's. A client (the Audio Mixer, a control surface, a script) sends `RecordAutomation`: `touch` when controls are held, each with its value; `values` as they move; `release` when they are let go; `end` to make the pass. While the record monitor plays, the engine takes each writing control's value at its own record playhead, frame by frame; about ten times a second it sets the keys so far in a preview, so the pass is heard and drawn as it is recorded, with a key 150 ms ahead of the playhead carrying the control's value into what plays next; and when playback stops it makes the pass by itself: every stretch ended and gliding back, the recorded points reduced, the keys played over replaced, the whole one undo step named after the tracks it began on. A control on a track in Write needs no touch: once a client has said where it is, it writes. With In and Out marked on the sequence, writing stays between them (a punch-in): a control held before the In begins there, and a stretch that reaches the Out ends there at the value the control had on its way. Stopped, a control moved on a track that has keys sets the one key at the playhead when it is let go; on a track with none, or on Off, or on Read while playing, nothing is recorded and the reply says why, so the client sets the track's one level instead. With a time given in each step the times are the client's own, and a pass can be recorded with nothing playing. `GetAutomation` says how the pass stands: what is held, what is writing, what waits for the In. A pass whose preview someone else keeps or drops is over.

What is recorded is reduced to the few keys its shape needs, and `ReduceKeys` does the same to keys already there (of any setting, all of them or a stretch): the points are averaged over 100 ms (a recorded pass only: the hand's wobble), then a key goes when the line between its neighbors passes near enough, and keys nearer than an eighth of a second go where the line without them fits at twice that. Near enough for a level is 0.75 dB at full level, growing to 6 dB by -60 dB, where little is heard; for a pan or a place 3% of its travel; for anything else 1% of the range its keys cover; and on a slope a line as near as 50 ms counts as on it, so a steep move a frame off is not kept for its value's sake. The preference `audio.automation_reduce` halves (`light`) or doubles (`heavy`) what is allowed. The first and last keys stay, and a kept key stays as it was.

### Not built

- Automation of bus faders and of insert settings written while playing.
- A choice of sound device (the system's default is used), and the lip-sync calibration
  for an HDMI output.
- An item's own depth, center and LFE (an item has a pan; the rest is its track's).

## Joins and sound dissolves

Each edge where a piece cuts into its material gets a raised-cosine join fade, centered on the edge (`join_fade_ms`, 3 ms by default, at most 100 ms; 0 cuts straight). The two sides of a join sum to exactly one, so lengths and sync are kept, the step that would tick is gone, and a join between continuous material is unchanged. Next to a gap it is a fade in or out.

A sound dissolve at a cut replaces the join fade there: the outgoing piece plays on into its handle, fading out, and the incoming one starts early from its handle, fading in, over the same samples, equal power (sin and cos) or linear. At an item's start or end with nothing against it, the piece fades in from silence or out to it over its own samples. The reader applies all of this as it reads (`TrackSource::read`), so the callback does no more work.

## Meters

The callback keeps each lane's highest sample since the last read, after gain and pan (the louder side), and the mix's left and right, as atomics, and copies the mix into a one-second ring. `GetMeters` reads and resets the peaks (lanes of one track are one meter) and runs the copied mix through `audio_dsp::loudness` off the real-time thread for EBU R128 momentary, short-term and integrated loudness and true peak.

## Sync offset and renders

A positive sync offset holds the sound back through a stereo delay line in the callback, allocated once for up to ten seconds; the clock still counts what is sent, so the picture keeps pace with that and leads the sound (Sync offset in docs/engine.md). A change of delay starts in silence rather than replaying what already played.

Renders mix with the same function as the callback (`mix_sample`, through `mix_range`), so a render is the monitors' mix to the sample, without the scrub and loop fades.

Generated sound (tone, a leader's 2-pop, silence) is a media key, `editbrain:sound:...`, read like a one-track file a day long and made as it is read.

## When things go wrong

- **Reader falls behind** (ring empty mid-segment): the callback outputs silence and re-bases the segment so the clock does not advance over the silence. Counted as `starved_frames`; any value above zero fails the M3 check. A track that cannot be read plays silence and the error is reported (`reader_errors`).
- **Device underrun (xrun)**: cpal reports it through the error callback and recovers the stream. Counted as `xruns`.
- **Callback too slow**: a callback that takes longer than the audio it produced is counted as an overrun. On this box the worst case is about 0.35 ms against a 10.7 ms block.
- **Device clock jump**: if the device's playback timestamp moves by more than half a block from what the sample count predicts, it is counted as a timestamp jump. This catches xruns the backend recovers silently.

## Real-time priority

cpal's `realtime` feature only promotes the audio thread for hardware ALSA devices. On Linux Mint the default device is PipeWire's ALSA plugin, which it skips, so the engine asks RtKit for real-time priority itself on the first callback. That needs `rtkit-daemon` (installed with PipeWire) and the D-Bus headers at build time (`libdbus-1-dev`).

RtKit grants real-time priority only to a process with RLIMIT_RTTIME set, and `audio_thread_priority` sets its soft limit to one buffer, about 10 ms at 512 frames: a real-time thread that runs that long without blocking is sent SIGXCPU, which by default kills the process. This once killed the engine mid-check, as cpal's stream thread freed its memory on the way out when a session closed. The engine handles SIGXCPU: the thread that overran goes back to normal priority and is counted: `Status.audio.realtime_overruns` says how many times since the engine started, and `Status.audio.realtime` what priority the audio thread was granted. `cargo test -p audio rttime` spins a real-time thread past its slice and checks the process lives (without the handler it dies of signal 24).

## The M3 check

`scripts/m3_media.sh` makes a 60-minute MOV with 24 mono 24-bit PCM tracks. Track 1 is a ramp whose value at sample *n* is *(n mod 2^23) − 2^22*, so the audio encodes its own sample index. `m3_check` plays all 24 tracks for an hour with track 1 hard left at a power-of-two gain, so the left channel is exactly the ramp. For every block the mixer records the first and last left-channel values, and the check compares them with the ramp at the position the clock reports for those output samples. Outside the file the mixer produces silence and the check expects it, so playing past the end is covered too. One mismatch, underrun, starvation or overrun fails the run. It then checks that pause holds at the next sample, reverse counts down, and a scrub window plays once and holds at its end.

```
scripts/m3_media.sh $TEST_MEDIA/m3/hour24.mov
cargo build --release -p audio
target/release/m3_check --file $TEST_MEDIA/m3/hour24.mov            # the hour; --seconds 20 for a smoke test
target/release/m3_check --file $TEST_MEDIA/m3/hour24.mov --seconds 20 --start 172320000 --no-transport   # across the end of the file
```

Results on a four-core workstation (PipeWire default device, 512-frame buffer), three hour-long runs: 0 xruns, 0 starved frames, 0 callback overruns, 0 timestamp jumps, and all 337,518 blocks matching the clock in the acceptance run. Worst callback 389 µs without real-time priority, 241 µs with it, against a 10.7 ms block. Pause held at the next sample, reverse counted down, and the scrub window held at its end.
