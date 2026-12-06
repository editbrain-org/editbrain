# EditBrain Sync & Multicam Plan

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

Steps 1 to 7 of the build order exist; step 8 does not (see Not built).

EditBrain stores sync as data and treats a multicam group as a view of that data. Sync can be fixed, and angles added or removed, at any time without moving a single cut.

## Purpose and principles

The goal is one path from camera and recorder files to an edited multicam timeline. No step bakes in a decision that can't be revisited.

- **Sync is data, not an operation.** Every source has an offset, a rate correction, a confidence and a method, stored in a sync map.
- **Groups are views.** Synced clips and multicam groups are derived from the sync map. Edits reference event time and an angle, never a position inside a container.
- **Nothing destructive.** There are no merged clips and no baked offsets. Export flattens automatically.
- **Everything is an API command.** The UI is one client of the engine, the same as the drag-session commands.
- **Sync and multicam are told apart.** Sync puts sound to picture and makes a synced clip; multicam ties clips of picture together in time and makes a multicam clip. Each has its own menu and each way of lining up (waveform, timecode, marks) is offered for both, so neither is reached through the other.
- **Name by behavior.** No other editing product's name appears in code, strings, tests or repo docs.

## Problems this plan solves

Each row is a failure seen in current sync and multicam tools, described by behavior, with EditBrain's answer.

| Problem | EditBrain's answer |
| --- | --- |
| Device clocks drift; a single offset per clip goes frames out over a long take | Fit offset and rate per device; re-anchor at every cut |
| Waveform matching fails on low-level or noisy audio, or on mismatched sample rates | Resample to one analysis rate; whitened, windowed correlation |
| Bad timecode metadata passes silently (drop/non-drop mix, record-run camera, 23.976 vs real time) | Ingest checks with a report before anything is built |
| A group can't be changed after it is built, or changing it shifts the cuts | Groups are views; cuts live in event time |
| Recording gaps are collapsed when many takes are grouped | One continuous event group per shoot, gaps kept |
| Grid tiles move when a camera starts or stops | A tile belongs to a device and never moves |
| Audio switching is tangled with picture switching | A separate audio policy per group, visible at all times |
| Live switching only lands after playback stops; a pass can't be compared or partly redone | Each pass is a take; cuts land as you play; punch-in over a range |
| Angle switching breaks after a speed change or reframe | Retime and reframe sit above the angle choice |
| Changing angles on a mixed selection fails | Range commands skip non-group items |
| Stepping through angles commits at once and lands on empty angles | Preview first, commit on confirm, skip angles with no coverage |
| Merged clips can't be undone; groups must be flattened by hand before interchange | No merging; export flattens automatically |
| Every clip is pushed through a sync step, even when its sound is already on the file | Sync roles at ingest; self-synced clips skip the solver |

## Data model

Six objects. Only the sync map knows where things are in time; everything downstream reads it.

```
Source file ──▶ Device ──▶ Sync map
 (media,         (one clock;  (per source: offset, rate,
  untouched)      serial/reel)  confidence, method, lock)
                                     │
                                     ▼
Take ──────▶ Timeline segment ◀── Event group
 (live pass:   (event in/out +      (angles = devices,
  time,angle,   angle, scope;        gaps kept, audio
  scope)        retime/reframe       policy, tile order)
                on top)
```

Sources belong to devices. The sync map places every device on one event clock. Groups and segments only read it, and takes write angle choices onto segments. Event time uses the engine's integer tick time base.

A synced clip is an event group with one picture device and its sound devices. A self-synced clip needs no sync-map entry until it joins a group.

## Ingest checks before sync

Ingest produces a sync report before any solving. Each item has a severity and a suggested action, and the user (or a script) accepts or edits it.

| Check | How it is detected | Action |
| --- | --- | --- |
| Drop-frame and non-drop mixed | Timecode flags differ within one device, or across devices at the same rate | Normalize; warn |
| Record-run camera | Timecode is continuous across files while file times show gaps | Don't use its timecode as the starting estimate |
| Picture and recorder rates differ | 23.976 picture against 24 or real-time recorder timecode | Convert the estimate; expect drift |
| Sample rates differ | Scratch and recorder rates disagree | Resample for analysis only |
| Silent, empty or clipped channels | Per-channel energy and peak scan | Choose the analysis channel by energy |
| LTC on an audio channel | LTC decoder finds a valid stream | Offer it as the source's timecode |
| No device identity | No camera serial, reel or ingest-folder match | Ask the user to assign a device |

Sources with no timecode at all, such as Raspberry Pi camera rigs, skip the timecode estimate and go straight to waveform matching.

## Clips that arrive with audio attached

Most clips need no sync. Their sound was recorded on the same device as the picture, so they are ready to edit the moment ingest finishes, with no solver pass.

Ingest gives every source one of four sync roles:

| Role | What it is | Sync needed |
| --- | --- | --- |
| Self-synced | Picture with production sound on the same file: camera audio from an on-camera, wired or wireless mic, or a pre-synced file from a dailies pass | None; edit right away |
| Scratch | Picture with reference audio only, a recorder rolling alongside | Solver matches it to the recorder |
| Picture only | No audio track | Timecode or a manual mark |
| Sound only | Recorder files | Matched to picture |

- **How the role is set.** It is a default per device: the user marks once that a camera's audio is production sound. Ingest also checks the shoot. A picture file with no recorder file overlapping it in time is self-synced automatically.
- **The solver only runs where it has work.** Self-synced clips are skipped, which keeps ingest fast on big shoots.
- **Self-synced clips can still join a multicam group.** Their own audio becomes the matching reference, and the group places them on the event clock like any other source.
- **The role can be overridden at any time.** Changing a clip from self-synced to scratch (a recorder file turns up later) just queues it for the solver.

## Sync solver

The solver places every source on one event clock, with an offset and a rate per device. It runs in the engine as one command and is safe to re-run; locked sources are kept as constraints.

1. **Normalize.** Decode the analysis channel to mono at one fixed analysis rate, band-limited. This is for analysis only; the source media is untouched.
2. **Estimate.** If the timecode passed the ingest checks, place the source by timecode and search a window around that point. Otherwise search the full overlap.
3. **Coarse match.** Use phase-whitened cross-correlation (GCC-PHAT) on the overlapping region.
4. **Fine match.** Correlate short windows at intervals along the whole overlap. Interpolate each peak to below one sample.
5. **Fit drift.** Fit a straight line (offset plus rate) through the window matches for each device, with outlier rejection. The rate is stored per device session, between jams or power cycles.
6. **Solve globally.** Every pairwise match is an edge in a graph, solved by least squares onto the event clock. The master recorder is the reference. A camera that only overlaps other cameras still gets placed.
7. **Score.** Confidence comes from peak sharpness and fit residuals. Ambiguous matches, such as repeating music, are flagged and never accepted automatically.
8. **Re-anchor at cuts.** When a segment is cut in, its source in-point comes from the fitted line at that event time, so drift never builds up across cuts. Inside one long segment the error is rate × length; it is reported if it exceeds half a frame. Recorder audio is rate-corrected to the picture by resampling at playback and export.
9. **Manual override.** Slip a source by hand and lock it. A later re-solve treats locked sources as fixed.

Any other tool's sync step becomes a client of this command instead of a separate implementation.

## What syncing does to picture and sound

Syncing writes nothing to any media file. It adds an entry to the sync map, and the bin shows a synced clip: a group with one picture device and its sound devices. There is no separate synced-clip type and nothing is merged.

**Picture**

- The video file is unchanged and keeps its own timecode.
- The clip's range is the picture's extent. Sound outside it stays available as handles for split edits.

**Sound**

- Recorder tracks are added beside the camera audio. They are named from iXML (track names, scene, take) and play by default.
- Camera audio is kept, muted by default, so scratch is one switch away for checking sync or covering a dropout.
- Which tracks play, and in what channel layout, follows the group's audio policy. It can be changed per clip or per segment without re-syncing.
- Drift correction is applied to the sound by resampling at playback and export. The recorder file itself is never rewritten.

**Clip metadata**

- The clip carries both timecodes, picture and sound, and the user chooses which one to display.
- Scene and take from iXML can name the clip. This is a rule set once per project.

**In the timeline**

- Picture and sound are linked. If they are slipped apart, the segment shows the offset in frames, and one command puts them back in sync.
- Re-solving or slipping a source updates every use of it, because each use reads the sync map.
- Detaching sound from a segment is a scope change on that segment, not an unsync of the clip.

## Groups: building and changing

A group is built in one command and can be changed at any time. Every cut that uses it stays where it was.

- **Build.** BuildGroups clusters sources by overlap on the event clock into events. Each event is one continuous group, with gaps kept as empty coverage. An explicit selection works too.
- **Or make one of chosen clips.** AddMulticam makes a group of the clips given, each an angle of its own, lined up by timecode, by marks or by their sound. What was chosen is what is made: a clip sharing a device with another chosen clip (cameras with nothing to tell them apart but a folder) gets a device of its own, and the alignment asked for replaces what the sync map held, a locked source's too.
- **Sync and Multicam on chosen clips.** Clip ▸ Sync and Clip ▸ Multicam work on the clips chosen in a bin, each one command. SyncPairs puts sound to picture: of the chosen clips, those with picture and those of sound alone are told apart, each picture clip is paired with the sound clip that runs with it for longest (by their sound, by timecode as the sync report reads it, or two clips by their marks), and each pair is made a synced clip beside the picture's, all one undo step; a picture clip nothing runs with is named. MakeMulticam makes the chosen clips one multicam: those with picture first in the order chosen, each angle named for its clip, the multicam named for what the cameras' names share. By sound and by timecode the engine looks at the clips on a thread of its own and answers when they are made; asked with `check` it only says whether what is chosen can be made.
- **A group is listed where its clips are.** A new group goes into the bins of its first camera's first clip, right after it, so it is found where the take is.
- **Angles are devices.** Each angle is a device (camera serial, reel or ingest folder), not a bin position. Angle order sets the tile layout and is stored on the group.
- **Change anything.**
  - Add or remove a device.
  - Trim, extend or split the event range.
  - Slip or re-solve a source.

  Segments reference event time plus an angle, so none of these moves a cut.
- **Losing an angle is flagged, never silent.** If a segment's angle is removed or no longer covers its range, the segment is flagged on the timeline and left in place.
- **Audio policy lives on the group.**
  - Choose which reference audio to use; recorder tracks are named from iXML.
  - A group has every sound track any of its angles has, so all of them can be cut in.
  - A switch changes the tracks whose selectors are on in the timeline. A sequence starts with every selector on, so the sound follows the picture unless a sound track's selector is turned off: the track selectors are where that is set, and nowhere else.
  - A group's sound can be set apart from its picture before it is cut in: the group keeps a sound angle (none: the sound follows the picture), which the source monitor plays and an edit puts on the sound tracks. It is chosen from a list on the source monitor.
  - A group's same-named tracks are one track: two cameras with A1 and A2 each make a group with A1 and A2, each piece playing them from its own angle. A sound piece playing another angle than the picture over it is marked in the timeline.
  - Optionally, audio follows video.

## Editing with groups

The rules are a stable grid, live passes kept as takes, stepping that previews before it commits, and one cut/switch convention everywhere.

### The grid

- Each tile belongs to an angle and never moves. An angle with no coverage shows as an empty, labeled tile.
- Layouts are 1, 4, 9 or 16 tiles. Pages switch during playback at any layout.
- Decode budget: tiles play at reduced resolution and the program angle plays at full resolution. Under load, tiles drop frames; the program never does.
- The tile border shows scope: video angle, audio angle, or both.

### Live pass

- Start a pass from the playhead. Number keys (plus page) or a click cut and switch, and the cuts appear in the timeline as you play.
- Each pass is saved as a **take**: a list of (event time, angle, scope) events. It is applied live and undoes as one unit. Earlier takes are kept and can be compared in the diff viewer.
- **Punch-in:** mark in and out to replace only that range of the current cut.
- **Latency offset:** a per-user offset in frames, calibrated by tapping along to a flash-and-beep test, shifts every live event back to where it was meant.

### After the cut

- **Stepping:** Up/Down previews the next or previous angle in the program monitor for the segment under the playhead. Enter or key release commits; Esc cancels. Angles with no coverage under that segment are skipped. Order follows the tiles.
- **One convention:** when stopped, a number switches the segment under the playhead with no cut, and modifier+number adds a cut at the playhead and switches. During a live pass, a number always cuts and switches.
- **Range switch:** mark in/out, then switch every group segment in the range. Non-group items in a mixed selection are skipped, not errors.
- **Scope:** video / audio / both, defaulting to the group's audio policy. The scope is always visible in the grid and as a badge on timeline segments.
- **Timeline segment:** shows the angle name and a coverage strip of which angles are live under it.
- **Retime and reframe** sit above the angle choice, so switching keeps speed changes and vertical crops intact.
- **Suggested take (not built):** the character-tagging module can generate a take that cuts to the on-camera speaker. It is a starting pass, overridden live like any other take.

## API commands

Every action above is one of these engine commands; the UI only calls them.

The table is the design. Some commands are named otherwise in the engine: SwitchSegment is `SwitchAngle`; an angle is previewed with the ordinary preview (`StepAngle` shows it, Commit keeps it, Abort goes back), so there is no PreviewAngle, CommitPreview or CancelPreview; the latency offset is a shell setting (`multicam.latency_frames`), not a SetLatencyOffset command; flattening is done by export, with no Flatten command. The commands as they are: docs/api.md and docs/api-reference.md.

| Area | Command | Does |
| --- | --- | --- |
| Sync | IngestCheck(sources) | Returns the sync report |
| Sync | SetDevice(source, device) | Assigns device identity |
| Sync | SolveSync(scope, options) | Runs the solver; respects locks |
| Sync | SlipSource(source, delta) / LockSource(source) | Manual override |
| Sync | GetSyncMap(scope) | Offsets, rates, confidence, method |
| Groups | BuildGroups(scope) | Clusters sources into event groups |
| Groups | AddAngle / RemoveAngle(group, device) | Changes angles without moving cuts |
| Groups | SetEventRange / SplitGroup(group, …) | Trims, extends or splits |
| Groups | SetAngleOrder / SetAudioPolicy(group, …) | Tile layout and audio rules |
| Edit | SwitchSegment(segment, angle, scope) | Switch, no cut |
| Edit | CutAndSwitch(time, angle, scope) | Cut at time, then switch |
| Edit | SwitchRange(in, out, angle, scope) | Switches group segments in range |
| Edit | StepAngle(segment, ±1) → PreviewAngle; CommitPreview / CancelPreview | Stepping with preview |
| Live | BeginLivePass(from, punchIn?, punchOut?) | Starts a pass |
| Live | RecordSwitch(time, angle, scope) | One live event |
| Live | EndLivePass → take | Saves the take |
| Live | ApplyTake(take, range?) / ListTakes / DiffTakes(a, b) | Reuse and compare takes |
| Live | SetLatencyOffset(frames) | Per-user calibration |
| Export | Flatten(sequence) | Turns groups into plain source clips |
| Sync | SetSyncRole(source \| device, role) | Self-synced, scratch, picture only, sound only |
| Groups | AddMulticam(clips, sync) | A group of chosen clips, each an angle: by timecode, marks or sound |
| Groups | MakeMulticam(clips, how) | The same from chosen clips, the angles ordered and named and the group named by the engine |
| Sync | ApplySyncReport(report) | Devices made and given to their clips, sync roles set, as the report suggests |
| Sync | SyncAndGroup(clips) | The Sync panel's four steps in one undo step |
| Sync | SyncPairs(clips, how) | Each chosen picture clip and the sound clip that runs with it made a synced clip: by sound, timecode or marks |
| Edit | SetClipAudio(clip \| segment, tracks, layout) | Which tracks play; no re-sync |
| Edit | Resync(segment) | Puts slipped picture and sound back in sync |

## Interchange and flattening

Export always flattens; nobody flattens by hand.

- **OTIO / AAF out:** each group segment becomes plain source clips for its video angle and audio angle. Source timecode is computed from the sync map at that segment's in-point.
- **Rate-corrected audio:** for a DAW hand-off, render the corrected recorder audio to new files instead of relying on clip speed metadata.
- **Round trip:** groups, sync map and takes are written as EditBrain metadata in OTIO, so an export and re-import keeps them.
- **Import:** the legacy-project converter maps grouped clips to EditBrain groups, seeding the sync map from their timecode alignment, then runs the ingest checks.
- **Open question:** whether AAF export should also offer flattened-but-annotated angle names for the receiving system.

## Build order and acceptance tests

Build from the data model outward, so every UI piece lands on commands that already pass their tests.

1. Data model and commands: devices, sync map, groups, segments in event time, takes.
2. Ingest checks and the sync report.
3. Solver: timecode estimate, GCC-PHAT, drift fit, global solve. Test on real multi-camera footage and phone clips.
4. Group building and changes.
5. Grid, live pass and takes, including the latency offset.
6. Stepping, range switch and audio scope.
7. Export flattening (OTIO, then AAF).
8. Suggested takes from character tagging (after that module exists). Not built.

**Acceptance tests**

- Adding an angle that starts earlier leaves every cut at the same event time.
- On a 2-hour take with 20 ppm simulated drift (about 4 frames at 30 fps uncorrected), every segment start is within half a frame.
- Scratch audio at 48 kHz syncs to a recorder file at 44.1 kHz.
- A record-run camera is flagged at ingest, and its timecode is not used.
- Repeating music produces a flagged, unaccepted match, not a wrong one.
- A retimed, reframed segment still switches angle.
- A range switch over a mixed selection changes only group segments.
- A full live pass runs from a script with no UI and produces the same take as a recorded one.
- Removing an angle flags the affected segments and leaves them in place.
- Export flattens every group, and re-import restores groups, sync map and takes.
- A shoot with camera audio only and no recorder files ingests with no solver pass, and every clip is editable at once.
- After sync, every source file's checksum is unchanged.
- Camera scratch audio on a synced clip can be unmuted per segment without re-syncing.

## Not built

- **Step 8, suggested takes:** a take made by the character-tagging module that cuts to the on-camera speaker, as a starting pass. It waits for that module (docs/characters-spec.md).
- **Annotated angle names in AAF export:** the open question under Interchange and flattening; not decided, not built.
