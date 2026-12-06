# Transport and Sync

How video follows the audio clock (built in M4, extended since), and how play, pause, seek, step, JKL and reverse map onto it. Code is in `crates/transport`; the render thread that ticks the pacer and the upload threads it feeds are in `crates/engine/src/render.rs` (docs/engine.md).

## Video keeps no time of its own

The audio engine's clock (`docs/audio-engine.md`) says which timeline sample is leaving the DAC. The **pacer** runs once per display refresh and does the same thing every time:

1. Ask the clock for the segment and the output sample index estimated to be at the DAC now, plus any display latency, less any hold-back of the picture for the sync offset (Sync offset in docs/engine.md).
2. Compute the timeline sample from the segment formula, and the sequence frame due at that sample: `time_to_frame`.
3. Ask the decode pool for that frame on every layer, from the clip the layer's size on screen chooses (the original or a proxy, see Proxies in docs/engine.md), waiting at most 60% of a refresh period for one that is not decoded yet.
4. If every layer's frame is ready, it becomes the picture. If not, the tick is counted as **late**, and the picture moves to the newest frame between the last picture and the due one that every layer has decoded (or stays as it was); the next tick starts again from the clock. A late tick within 42 ms (`settle_ms`) of a segment change is counted as **settling**, a seek still landing, not as late.
5. Prefetch the frames the next 30 refreshes will ask for, or the next half second if that is further (`AHEAD_SECS`), by evaluating the same segment formula that far ahead. This follows reverse and shuttle rates for free, and stops at the end of a scrub window. While parked it keeps eight frames either side decoded, nearest first, so stepping and J or L start at once; while scrubbing, eight the way it is moving and one behind. A command not yet at the DAC (a seek, a step, a speed change still inside the audio latency) has its landing frame and the path after it decoded early, so the picture is ready when the sound gets there.

Because every tick reads the clock, nothing can accumulate. A late frame costs one stale refresh, never a growing offset.

Transport changes are continuous on screen. When a new audio segment starts, the samples rendered under the old one are still on their way through the device (about 37 ms on this box), so the clock keeps the previous segment and reports positions from it until the new segment's first sample reaches the DAC. Before that the picture jumped ahead by the device latency on every J, K or L, froze while the sound caught up, and needed a frame nobody had prefetched; the 59.94 run caught it as two late refreshes during the 4x shuttle. In the engine the pacer runs inside each monitor's render thread, ticked once per vsync of the screen its window is on, at the refresh rate measured from the swapchain; with no window, and in `m4_check`, `run` ticks it on a timer. The display latency defaults to one refresh in the engine.

## Staging order

Each tick also gives every layer's upload thread its list of frames to stage, soonest first; the first eight (`STAGE_SLOTS`) are copied into staging buffers ahead of being shown. `stage_order` puts first the picture just chosen and the due frame; then, playing, the next frame on the current path; then where a pending speed change or jump lands; then the three frames behind the picture, so a reversal finds them staged; then the rest of the pending path and the prefetch. Parked, the due frame's proxy follows the due frame itself.

With the landing frame and its path put before the next frame on the current path, this went wrong: Playing J 1x with J 2x commanded but not yet at the DAC, 2x's even frames filled the slots and the odd frame shown next at 1x was never staged; with five or eight HD layers that is more than the render thread copies itself in a refresh (12 MB), so the picture waited a refresh. The m5 and m7 proxy checks caught it as a rare upload wait in JKL and reversals.

## Positions, frames and the cadence

Positions are timeline samples at 48 kHz. Frames belong to the sequence rate. The two mappings must round-trip at every cadence:

- `time_to_frame(sample)`: floor of the sample's time divided by the frame duration.
- `frame_to_sample(n)`: the **first sample at or after** the frame starts (a ceiling).

M4 found the original `frame_to_sample` floored instead. At 23.976 that is the same thing (2002 samples per frame, exactly), but at 29.97 frame 3001 starts at sample 4806401.6, and the floor gave 4806401, a sample that `time_to_frame` says belongs to frame 3000. A step to frame 3001 then showed frame 3000. The ceiling fixes it, the cadence is still 1602/1601 and 801/800 with no drift, and a test now round-trips the first 100,000 frames at all eight rates.

A paused playhead rests on the first sample of the frame it shows.

## Transport commands

| Command | Audio segment | Picture |
| --- | --- | --- |
| `play` / `play_speed(num, den)` | play from the current position at `num/den` | follows |
| `pause` (K) | hold where playback has reached; out of fast shuttle, at the frame on screen | holds on the frame at that sample |
| `seek(frame)` | hold at the frame's first sample, silent; clamped to 0 and the end, one past the last frame (Avid's end of the sequence) | that frame |
| `step_to(frame)` (arrow keys, audible scrub) | play the frame's samples once, then hold at the frame's first sample | that frame, and stays on it |
| `shuttle_forward` (L) | 1x, then 2x, 4x, 8x on each press; from reverse or pause, 1x | follows; above 1x every Nth frame |
| `shuttle_back` (J) | the same backwards | follows |
| `play_loop(from, to)` | play frames [from, to) over and over at 1x, from `from` (or from where it is, if inside) | follows round |

A loop is one audio segment whose position goes back to the loop's start each time it reaches the end (`Segment::loop_from`, `loop_len`), so the mixer, the clock and the pacer agree on every sample as for any other segment: the reader reads each pass up to the end and then from the start, the sound joins end to start with no gap (faded out and in over 2 ms so the join does not click), and the pacer's lookahead, asking the clock which frame is due a few refreshes on, asks for the loop's first frames before it gets there. Swapping in an edited program (a trim while it loops) starts a new loop from where the sound has reached, and a session restarted by an edit loops on too. Any other transport command ends it; `Status.loop` says what is looping.

Commands take effect in the order sent, however close together. A seek or step reaches the audio callback a moment after it is sent, and is heard after the sound already queued plays out; until then the clock still says where the sound was. So the transport remembers where its last seek or step rests: a play sent straight after starts from there (before Oct 21, 2026 it started from where the sound had been), and the playhead the engine keeps across a session restart (`playhead_frame`, by the clock as the pacer reckons it, before any picture hold-back) counts the seek from when it was sent, so several edits that each restart the session in quick succession keep the place instead of falling back to the start.

Play runs up to the start or the last frame of the timeline and holds there (`play_until`), and `Picture.limit` says which bound it is held at. Reversing (L straight to J, or J to L) is a brief software K: the transport holds on the frame on screen until the first frame the other way is decoded, at most 200 ms, then plays from there. An edit while playing swaps the new layers and tracks in (`set_program`) and the transport carries on doing what it was doing, from where it is.

Fast shuttle shows every Nth frame at N times speed, so decoding stays at the 1x rate. A shuttle cap (the `shuttle_caps` setting, by the tallest layer's height) widens that step to limit the pictures a second, and with `shuttle_proxies` on (the default) fast shuttle shows proxies wherever they are made.

Stepping needed one addition to the audio engine: a scrub window can now name a `rest` position to hold at when the window ends, instead of always holding at the window's end. Without it the picture after a step would sit on the *next* frame.

## The M4 check

`scripts/m4_media.sh` makes beep-and-flash clips: every frame whose number is a multiple of the timecode base is white, and the mono track carries a 1 kHz tone for exactly those frames' samples, computed with the same frame-to-sample rule the engine uses. Everything else is black and silent, with the frame number burned in.

`m4_check` plays a clip at normal speed for an hour and, on every refresh, compares the frame on screen with the frame due at the DAC position. Whenever the picture changes it also reads the frame's brightness and the file's audio for that frame: a flash must have a beep and a black frame must be silent, so the picture and the sound are checked against each other, not just against the clock. Then it seeks, steps onto a flash frame, shuttles L L L and J J, pauses, and plays again, all with the picture required to stay on the clock.

```
scripts/m4_media.sh $TEST_MEDIA/m4          # 60 min at 23.976, 10 min at 29.97 and 59.94
cargo build --release -p transport
target/release/m4_check --library $TEST_MEDIA/m4/lib --rate 23.976            # the hour
target/release/m4_check --library ... --rate 59.94 --seconds 600
```

Results on the Dell 5820, 60 Hz timer, media on the SATA SSD, single 1080p DNxHR HQ layer:

| Run | Refreshes | Late | Stale | Drift | Flash frames seen | Frames seen | Device clock vs wall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 60 min at 23.976 (acceptance) | 216,007 | 0 | 0 | 0 | 3597 of 3597 | 86,314 of 86,314 | -3 ppm |
| 60 min at 23.976 (earlier build) | 216,007 | 0 | 0 | 0 | 3597 of 3597 | all | +37 ppm |
| 10 min at 29.97 | 36,006 | 0 | 0 | 0 | 600 of 600 | 17,982 of 17,983 | -1 ppm |
| 10 min at 59.94 | 36,007 | 0 | 0 | 0 | 600 of 600 | 35,926 of 35,965 | -6 ppm |

Every picture sampled had the brightness its beep predicted, and in every run seek, step, L L L, J J, K and play landed on the right frame at the right sample, with shuttle speeds measuring exactly 1, 2 and 4 times the frame rate in both directions. The cold seek from the end of the hour-long file back to frame 2400 reached the screen in 33 ms, inside the one-frame budget. The acceptance hour logged two device timestamp jumps with no xrun or starvation; three checks were sharing the audio device at the time, and the clock runs on sample counts, so sync was unaffected.

Every frame can reach the screen only if it outlasts two refreshes. On a 60 Hz display 59.94 content gets one refresh per frame with 0.1% to spare, so about one frame in a thousand is skipped whatever the pacer does, and timer jitter adds a few more; the check allows 1% missed flashes in that regime and none at 23.976 or 29.97. Drift is still required to be zero: a skipped frame is never shown late, the next refresh simply shows the frame due then.
