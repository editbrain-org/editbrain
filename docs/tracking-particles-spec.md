# EditBrain: Tracking, Particles & Generative Pipeline — Spec

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

## Scope and ground rules

This spec covers four features for EditBrain that share one engine primitive: a 2D tracker, a 2D particle engine, 3D camera tracking, and a generative send-off that consumes the tracking and roto outputs. It is written for Claude Code working in the editbrain repo; the existing stack (Rust/FFmpeg playback engine, gRPC daemon, Python UI, annotation tracks, Python scripting) is assumed.

Rules that constrain every choice below:
- Licensing. EditBrain is open source and free, with no restrictions on users' outputs. Any bundled code, model weights, or assets must carry no non-commercial, military, or field-of-use restriction. CC0, MIT, BSD, and Apache-2.0 pass; CC BY-NC and "commercial except military" licenses fail. Section 7 is the register.
- Media. All media on the timeline is intraframe. DNxHR is the mezzanine; FFmpeg's DNxHR encoder has no alpha pixel format, so elements that need a matte get one exception class (section 4).
- Code-controlled. Every feature is driven through the command API; UI widgets are code-built on top. Nothing lives only in a GUI.
- Performance. The engine runs on CPU except imaging and rendering. Per-frame work in Python is acceptable for trackers (OpenCV does the heavy lifting in C++); the formula kind of particle is drawn by the engine (crates/particles), and the simulated kind runs on the CPU in double precision (see Design rules).

## Shared engine: the Pass primitive

The tracker and the particle engine share nothing in their math; they share the loop around it. Both are stateful per-frame processes that run forward over a clip range during playback, carry state from frame to frame, and write output the timeline already understands. Build that loop once as a Pass and both features are thin step() implementations on top.

A Pass has a signature of step(frame, state, params) -> (state, outputs), run by the engine from an in-point to an out-point at the timeline frame rate. It is exposed over gRPC and callable from Python scripting, so users can write their own trackers and emitters.

### Components (Rust side, exposed over gRPC)

| Component | Responsibility | Notes |
|---|---|---|
| Pass runner | Iterate in→out, fixed timestep, call step() with carried state; pause, cancel, re-arm from the in-point on scrub; report progress and per-frame confidence | Sim time is the frame clock, never the wall clock: a playback hitch still advances exactly one step |
| Annotation-track types | Point track (x, y, confidence) per frame; plane track 3×3 homography per frame; parameter automation = named float keyframes | Trackers write these, emitters read them, the UI draws them |
| Baker | Frames out of a Pass → DNxHR element on disk, with blend mode (Add / Screen / Over) and matte reference stored as clip metadata | Same primitive serves the projectM visualizer recording; the element is ordinary media afterwards |
| Recipe | Seed + parameter automation + Pass params saved beside any baked element | A bake can be re-run at full quality and produce the identical result; preview at proxy, bake at full |

### Pass kinds

| Pass | Inputs | Outputs | Where step() lives |
|---|---|---|---|
| Point tracker | frames | point track | Python (OpenCV) |
| Planar tracker | frames | plane track | Python (OpenCV) |
| Particle sim | point/plane track, roto mask, params | frames → Baker | Rust (CPU, double precision; designed as wgpu compute, see Design rules) |
| Live-source recorder (projectM) | audio | frames → Baker | Rust |
| Generative send-off | frames, roto mask, depth control video | batched job → returned clip | Python (batch, not per-frame) |

## 2D tracker

Three tiers, chosen per shot. Each is a Pass whose step() consumes a frame and emits a track sample. Start with the point tracker: it is the smallest possible Pass and proves the runner, the track types, and the UI end to end.

| Tier | Method | Library / license | Output | Use |
|---|---|---|---|---|
| Point / pattern | Pyramidal Lucas-Kanade | OpenCV calcOpticalFlowPyrLK, Apache-2.0 | point track | Stabilization, match-moved text, particle emitter position |
| Planar | ECC template alignment under a homography (findTransformECC) + LK corners with RANSAC | OpenCV, Apache-2.0 | plane track (3×3 per frame) | Screen and sign replacement, corner pin, control surface for the generative step |
| Learned point | TAPIR / TAPNext from DeepMind tapnet (BootsTAPIR is what is built) | Apache-2.0 | point track with occlusion handling | Points that leave and return |

CoTracker3 is the better-known learned tracker but the majority of it is CC-BY-NC — it fails the licensing rule and is excluded.

The learned tier is BootsTAPIR, DeepMind's PyTorch TAPIR, run as a "learned" pass in a venv of its own. It reads frames at 256 square, as the model is set up: 512 or the picture's own shape threw it off by tens of pixels. It then refines each place it sees at full size by the point's pattern: within 0.02 px on the check's moving square, and through a bar hiding a card for 8 frames (where the pattern tracker stops) within 0.5 px after, about 3 s for 60 frames on an RTX 2080 Ti.

### UI features that make a tracker usable

The math is the easy part. These are what separate a demo from a tool, and all of them are UI and state logic, not algorithms:
- Pattern box and search box drawn on the viewer; track forward, backward, or both from any frame.
- Per-frame confidence shown as a graph under the viewer; low-confidence runs flagged.
- Offset tracking: when the pattern is occluded, the user picks a stand-in pattern and the track continues with a fixed offset.
- Reference refresh: re-seed the reference pattern from the current frame on a keyframe when the subject changes appearance.
- Manual nudge: drag the tracked point on any frame; the Pass re-arms from that frame with the corrected position.
- Track data is an annotation track: one sidecar per clip, same convention as the 3D solve (section 5).

## 2D particle engine

The particle engine is a play-forward effect, not a renderer: the user performs it live during playback, records the pass once it plays the way they want, and the result is baked as an element that is composited over the background. This kills the random-access problem (no need to reproduce frame 400 without simulating 0–399) and makes the interaction a performance rather than a parameter hunt.

### Design rules
- Sim on the frame clock. Fixed timestep at the timeline frame rate, one step per frame, never wall-clock time. If playback hitches, the sim still advances exactly one step, so preview and bake cannot diverge.
- Record the recipe, not just the pixels. Seed, parameter automation (every slider move keyframed during the pass), and emitter binding are stored beside the baked element. Preview runs at proxy resolution in real time; the bake re-runs the identical sim at full resolution offline. Same seed + same automation + fixed timestep = bit-identical particles.
- The sim runs on the CPU in double precision. The design was GPU compute via wgpu: particle state (position, velocity, age, lifetime, size, color, rotation, sprite index) in a GPU buffer, step() dispatching one compute pass to update it and one render pass to draw. That was dropped because the rule above (same seed, automation and timestep give bit-identical particles, so a full-size bake matches the preview) doesn't hold on GPUs, whose floating point differs between cards and drivers. Ten seconds of about 4,800 particles pushing each other apart simulate in under half a second, then about 30 ms a 1080p frame. The step function is one place, so a GPU path can be added behind it if speed ever needs it. bevy_hanabi (MIT / Apache-2.0) is Bevy-bound and not a direct dependency, but its shader layout, modifier stack, and expressions API are worth reading before writing a GPU path.
- The emitter reads tracks. Emitter position binds to a point or plane track; the roto mask gates emission so particles come off the tracked object; the 3D solve's depth (section 5) gives parallax and occlusion when present.

### Element formats

| Particle type | Examples | Bake format | Composite |
|---|---|---|---|
| Emissive | sparks, fire, embers, light streaks, bokeh | DNxHR over black, no alpha | Add or Screen |
| Non-emissive (occluding) | snow, dust, leaves, debris | RGB DNxHR + separate DNxHR matte file, or ProRes 4444 / EXR sequence as an alpha-capable intraframe exception | Over with matte |

FFmpeg's DNxHR encoder accepts only yuv422p, yuv422p10le, yuv444p10le and gbrp10le, so there is no alpha on the mezzanine. Emissive particles need none; non-emissive particles get the one exception class. The intraframe rule survives either way.

### Where the particles come from

| Source | What it covers | Cost |
|---|---|---|
| Procedural (shader-drawn) | Soft disc with falloff: sparks, embers, snow, dust, bokeh; a quad stretched along velocity: streaks, rain | No assets; start here |
| Sprite textures (PNG with alpha, or an atlas picked by seed) | Smoke puffs, leaves, structured snowflakes, debris | Any alpha image in the media bin should be usable; Kenney's Particle Pack (80 sprites) and smoke pack (77 sprites) are CC0 starters |
| Clips as sprites | A short loop (flame, flicker) played per particle, offset by seed | Heavier; where fire stops looking like dots |

One render path draws a textured quad; procedural is a quad with a shader-generated texture. Data model: a particle style = {texture | none, size curve, color gradient, rotation, blend}, and an emitter picks a style.

What is built: puff, star, flake, leaf and ring sprites drawn by the engine, any PNG, a clip's frames played per particle, and the person's own looks in the library. The Kenney packs are not bundled (their site refuses automated downloads), so the built-in sprites are drawn instead.

### Particle clips by the engine

Everything about a particle clip is an engine command, so a script with the engine alone does what the Particles panel does, and the panel only asks and shows.

- **A new clip.** `MakeParticles` makes a clip from a look, puts it in a bin and cuts it in above the cut at the record playhead, as a title is, in one undo step. The looks are data in the particles crate (looks.json); a look of the person's own is a JSON file in the configuration folder (`SaveParticlesLook`, `RemoveParticlesLook`, `GetParticlesLooks`), holding how it looks and not where or when: its sound, bursts, length and performed controls are left out, and a tracked emitter becomes a point in the middle. `SetParticlesLook` gives a clip another look and keeps where its particles come from when that is a point, a line or a tracked point.
- **Its length.** A new clip is whole frames of the rate it is made at (the record monitor's sequence's, or the one stated), as long as its document says: three seconds in a 24 fps cut is 72 frames, the clip's, its document's and its item's.
- **Its settings.** `ChangeParticles` changes them as the panel's controls do, the rules in the engine (particle_settings.rs); `GetParticlesHere` says which particle clip is under the record playhead, the frame of it shown, and the shot under it with its tracked points. The panel shows the document and sends what was changed; a performed take is gathered by the panel while the picture plays and merged by the engine when it stops.
- **Sprites.** `SetParticlesSprite` sets what the particles are drawn as. A clip's frames are made into PNG files once for a file as it is (ffmpeg, into this machine's data folder, named by a hash of the file's path and when it changed), and the document lists them, so drawing reads pictures only.
- **Sound.** `ListenParticles` renders the stretch of the sequence under the item to sound (the mix as heard, or every track), reads it frame by frame (the loudness, the energy below 250 Hz, to 2 kHz and to 10 kHz, sixteen bands evenly spaced in pitch from 40 Hz to 16 kHz, each scaled by its own loud end, and a beat where the bass jumps well above its recent run), and keeps a row for each of the clip's own frames on its document. The rows are numbers on the clip, so playing, scrubbing and rendering show the same and nothing listens while a picture is drawn. A unit test holds the analysis to a reference worked out in double precision for a fixed signal, within a thousandth of every value.
- **Bake to media.** `BakeParticles` draws every frame of the clip at the sequence's size and rate. ProRes 4444 with its alpha is for editbrain: it is made in a working folder, ingested into the Baked bin, takes the particle clip's place in the cut when asked (a glowing look keeping the Add blend, one undo step), and the working folder is removed, so nothing of it is left outside the library. DNxHR over black with a DNxHR matte beside it is for another editor: the two files are left in the output folder (or the folder named) with the recipe as JSON beside them, and are brought into Baked too. Either way the baked clip keeps its recipe (`bake.recipe`, the particle clip's document, and `bake.from`, the particle clip), so it can be baked again the same.

A listen and a bake are jobs: answered at once, told in status and by `GetParticlesJobs`, stopped by `CancelParticlesJob` with nothing of them left.

## 3D camera tracking

Do not write a solver; wrap three BSD-licensed binaries driven from the Python layer, with the roto feeding the first stage. The solve is not a per-frame Pass (SfM needs all frames at once); it is a batch job the Pass runner launches and tracks for progress.

### Pipeline
- Frames out — decode the clip range to JPEG at half resolution. COLMAP's SIFT extractor downsizes to max_image_size = 3200 and caps features at 8192 per image anyway, and SIFT is scale-invariant; solve accuracy comes from match count and spread across frames plus bundle adjustment, not pixel pitch. Full res only for a hero shot whose only trackable texture is tiny.
- COLMAP feature_extractor + sequential_matcher — pass the roto as ImageReader.mask_path so no features are extracted on moving subjects. Sequential matching is for consecutive video frames and is far faster than exhaustive.
- GLOMAP mapper in place of COLMAP's incremental mapper — takes the COLMAP database, outputs a COLMAP sparse reconstruction, typically 1–2 orders of magnitude faster with on-par quality.
- bundle_adjuster with principal-point refinement, then model_converter --output_type TXT. instant-ngp's colmap2nerf.py is a compact reference for the whole chain.
- Scale intrinsics back up — multiply focal length and principal point by the downsample factor so the camera projects over the full-res plate. Extrinsics are unchanged.

pycolmap gives Python bindings if shelling out is unwanted. VGGSfM is the learned alternative (masks in a masks/ folder, sliding-window mode for 1,000+ frames, COLMAP-format output) — check its weights license before bundling.

What is built goes through pycolmap, not the binaries: COLMAP 4 with GLOMAP's global mapper, masked SIFT, sequential matching. The mapper is run from three starting lenses, 0.7, 1.2 and 2.0 times the frame's width, each in a process of its own, keeping the one with the most frames solved and then the least reprojection error. From COLMAP's own 1.2 alone the mapper kept a 700 px lens at about 1,000 in 3 of 40 solves of the tracking check's shot, each frame turned 2 degrees wrong, and a 400 px lens solved only 13 of 40 frames.

### Storage

One sidecar directory per solved clip, referenced from the clip's OTIO metadata dict (OTIO and AAF carry arbitrary metadata but no camera semantics):
- camera.json — per-frame intrinsics (fx, fy, cx, cy, distortion model + params) and 4×4 extrinsics
- points.ply — sparse point cloud
- solve.json — reprojection error, frame count, solver versions, downsample factor

The solve is a track.camera with this sidecar folder; the folder also holds the COLMAP text and a Nuke .chan.

### Hand-off formats

| Format | Reads it | Use |
|---|---|---|
| COLMAP text (cameras / images / points3D) | Blender photogrammetry importer → exports Alembic, FBX, USD for Resolve/Fusion, Nuke, Houdini | Universal bridge |
| Nuke .chan | Nuke | One ASCII line per frame (translate, rotate, FOV); trivial to write directly |
| transforms.json | NeRF / Gaussian-splat tools | If a splat pipeline is ever attached |
| Depth video + mask video | The generative step (section 6) | What actually ships; the camera file stays home |

### Gotchas
- SfM output is scale-free: accept relative units or set scale from one known distance.
- Solve on undistorted frames or carry the distortion model through to every consumer.
- Masking is not always a win: on some scenes dynamic masks degraded the solve because moving objects supplied the only usable keypoints in textureless areas. Make mask-in a toggle, not a default.
- Rolling-shutter and textureless shots will fail; report reprojection error and let the user judge.

## Generative send-off

The generator does not consume a camera matrix. Every current open approach to camera-aware video generation works by warping the source into the target view first — TrajectoryCrafter and Gen3C reproject 3D point clouds into the new viewpoint, then a video diffusion model refines the coarse frames and inpaints the gaps; DepthDirector injects the source video plus a depth sequence rendered under the target camera. So EditBrain's job is: solve → render a control signal (depth or warped frames) → pair it with the roto mask → ship with the prompt. The camera file never leaves the machine.

### What ships per job

| Input | Produced by | Format |
|---|---|---|
| Source clip range | timeline | video |
| Mask video | roto module | video, white = region to regenerate |
| Control video | depth render from the 3D solve, or planar track warped to a flat target | video |
| Reference image(s) | user, optional | PNG |
| Prompt + seed | user | text |

The returned clip is treated like any baked element: it lands on a layer with a blend mode and matte, and the job recipe is stored beside it.

The shot a monitor is on is the engine's to find (`GetShot`): the clip, its picture file, the file frame under the playhead and the frames in play, on the record monitor those of the highest picture item under the playhead that plays a file. A pass is started by naming the item (`StartPass` with `item` and `range`), and Pin a picture is `PinToPlane`: the picture on the track above the shot gets its corners keyframed to the plane's on every tracked frame it plays, one undo step.

What is built is Make inside the plane: Wan VACE at fal, sent the plane's mask and the shot's frames. The job is priced, and the AI policy and the off-site question come first. The shot comes back in the Generated bin and is cut in above. The plane is the mask, not roto or depth: there was no roto tool when it was built. Masks (docs/compositing-audio-spec.md, steps 5–6) and a depth control video are not used by the send-off yet (see Not built).

### What the 3D solve buys beyond mask + prompt
- Insert consistency — render a proxy of the new element through the solved camera and send it as depth/edge control so the generated object sticks to the plate.
- Cleanplate projection — generate the fill once, project it through the camera onto every frame. No per-frame generative flicker; this is the cheap path for a large share of erase jobs and needs no diffusion at all beyond the first frame.
- Reshoots — camera-trajectory editing, which the papers above target directly.
- Better solves — the roto feeds the tracker too: mask moving subjects out of SfM.

### Candidate models

| Model | Inputs | License | Status |
|---|---|---|---|
| Wan2.1-VACE (1.3B, 14B) | text + optional video, mask, reference image; depth / flow / pose / scribble control annotators; mask-track inpainting mode | Apache-2.0 | Passes; first choice for a self-hosted or pay-per-use GPU backend |
| VACE-LTX-Video-0.9 | same interface | RAIL-M | Fails (use restrictions) |
| TrajectoryCrafter, Gen3C, DepthDirector | source video + camera trajectory / depth | check each repo | Research code; evaluate for the reshoot path |

Backend is pay-per-use GPU (RunPod-style) or a hosted API; the Pass is batched, not per-frame, and the job is a recipe so it can be resubmitted at full quality after a proxy preview.

## Licensing register

Everything bundled or recommended, checked against the no-restrictions rule. Verify each license file at the pinned commit before vendoring; this table is as of 2026-10-30.

| Component | Role | License | Verdict |
|---|---|---|---|
| OpenCV | LK point tracker, ECC planar tracker, homography RANSAC | Apache-2.0 | Pass |
| COLMAP | SfM feature extraction, matching, bundle adjustment | BSD-3-Clause | Pass |
| GLOMAP | Global SfM mapper | BSD-3-Clause | Pass |
| pycolmap | Python bindings for COLMAP | BSD-3-Clause | Pass |
| DeepMind tapnet (TAPIR / TAPNext) | Learned point tracker | Apache-2.0 (core software) | Pass |
| Wan2.1-VACE 1.3B / 14B | Generative inpaint / control | Apache-2.0 | Pass |
| Kenney Particle Pack (80 sprites) | Particle sprites | CC0 | Pass |
| Kenney smoke particles (77 sprites) | Particle sprites | CC0 | Pass |
| bevy_hanabi | Reference design only, not a dependency | MIT / Apache-2.0 | Pass (if ever vendored) |
| video-object-remover | Roto module candidate | MIT | Pass |
| Sammie-Roto 2 | Roto module candidate | GPL-3.0 | Pass for an open-source EditBrain; decide before any dual-license plan |
| CoTracker3 | Learned point tracker | CC-BY-NC (majority) | Fail |
| VGGT-1B-Commercial | Feed-forward 3D reconstruction | Commercial except military | Fail (field-of-use restriction) |
| VGGT-1B (original) | Feed-forward 3D reconstruction | CC BY-NC 4.0 | Fail |
| VACE-LTX-Video-0.9 | Generative | RAIL-M | Fail |
| VGGSfM | Learned SfM | not yet verified | Check before bundling |

## Build order

Each step is usable on its own and proves the layer below it. Do not start the particle sim before the point tracker has run end to end through the Pass runner.
- Pass runner + annotation-track types + Baker + Recipe (Rust, gRPC). Test: a trivial step() that writes a constant point track and bakes a solid-color element.
- Point tracker (Python, OpenCV LK) with pattern/search boxes, forward/back, confidence graph, manual nudge.
- Particle emitter on a track — emissive, Add blend, procedural sprites, live sliders recorded as automation, proxy preview + full-res bake.
- Planar tracker (ECC + RANSAC) with corner-pin output.
- Matte path for non-emissive particles (second DNxHR file or the alpha-capable exception).
- Sprite textures and clip-as-sprite; vendor the Kenney CC0 packs.
- 3D solve wrapper (COLMAP → GLOMAP) with roto masks, sidecar storage, COLMAP-text and .chan export.
- Generative send-off as a batched Pass against Wan2.1-VACE: mask + depth control, recipe stored, returned clip lands as an element.
- Learned point tracker (TAPIR) as a third tier, once the Pass interface is stable.

### Open questions

Asked of the design before it was built. The third is answered: lanes are keyframes (timeline::keys), not a new track type. The second applies only if a GPU path is added.
- Does step() live behind a gRPC streaming call (engine drives, Python answers per frame) or does Python drive the engine frame by frame? Streaming is faster; Python-driven is simpler to debug.
- Particle state buffer layout: struct-of-arrays vs array-of-structs in the wgpu buffer; pick for the compute shader, not the CPU side.
- Where parameter automation is stored — in the annotation track model, or as its own track type?
- Which alpha-capable intraframe format for the exception class: ProRes 4444 via FFmpeg, or EXR sequence? EXR is the cleaner open option.
- Should the Baker write the matte as a second DNxHR file by default and reserve the exception format for user opt-in?

## Sources
- CamDirector: video trajectory editing (arXiv, Feb 2026) — survey of warp-then-inpaint camera control
- DepthDirector (arXiv, Jan 2026) — depth-sequence camera conditioning
- VACE user guide — control annotators and inpainting modes
- VACE GitHub wiki — model table and Apache-2.0 license
- VGGT-1B-Commercial — license terms
- GLOMAP
- COLMAP parameter reference — max_image_size, mask_path
- COLMAP sift.h defaults
- colmap2nerf.py — reference SfM chain
- VGGSfM
- Consistent Video Depth Estimation — COLMAP feature masking for dynamic subjects
- Dynamic masks can degrade SfM (arXiv, Mar 2026)
- tapnet licensing summary
- CoTracker license
- bevy_hanabi
- ASWF DNxHD/DNxHR encoding guide — FFmpeg pixel formats
- Kenney Particle Pack · OpenGameArt listing · Kenney smoke particles

## Merged with the Particle engine mock-up

A mock-up of the particle engine (eight boards) follows this spec's build order and adds what the editor sees and touches. This section takes the best of both; where they differ, the choice and why.

### What each has that the other doesn't

| Area | This spec | The mock-up |
|---|---|---|
| Planar tracker, 3D solve, generative send-off, learned tracker | Full plans | Not covered |
| Licensing register | Full | Not covered |
| Music-driven looks | Only "projectM recorder" as a Pass kind | 4 particle looks (Burst, Ring, Flow, Drift) and 20 more (bars, VU meters, Winamp, spectrogram, scope, Lissajous, audiogram, fireworks, tunnel, aurora, plasma...), each driven by level, bass, mids, highs and beats |
| Effects presets | Particle types by bake format | Rain, Snow, Sparks, Embers, Lights, Dust, Muzzle flash (fires on marked frames, one shot or a burst) |
| Where particles come from | Emitter bound to a point or plane track, roto gates emission | Whole frame, above or below it, a placed point or line, a tracked point, each tracked point, the line between two points; tracking by position, position and turn, or position, turn and size; an offset; direction turning with the object |
| Tracks | One sidecar per clip | Points belong to the shot's clip, named, in its own time (trims keep them right), reusable by any particle clip, title or effect over it; tracking runs in the background, held while playing, and is an engine command |
| Performing a pass | Record slider moves as automation | Arm the clip (red dot), play, move sliders; each move a lane under the clip; another take replaces only the sliders touched; lanes drawn or nudged while stopped; undo takes a take back; "Change seed" for another throw of the same recipe |
| How it lives on the timeline | Baked to a DNxHR element, ordinary media afterwards | A particle clip in the bin (Bin ▸ New ▸ Particles), cut in like a title, set in the Inspector, staying editable; the render bar renders it at full size from the recipe |
| Sound source | Not covered | The sequence's mix, a track, or what's under it; "As heard" (mutes, solos, levels count) |
| Library | Kenney sprite packs | Hundreds of presets in categories (weather, fire, magic, space, music, transitions, title backgrounds...), a tab beside Bins, moving previews on hover, drag to cut in, Mine for saved looks, presets shared and imported; to start from projectM's packs culled to the good ones |

### The choices

1. **Two kinds of particle, not one.** The mock-up's effects and music looks are worked out from the time (or the sound) at each frame: each particle is born at a set moment and its place is a formula of its age (gravity, wind, drift). Any frame can be drawn directly, scrubbing and renders match, and nothing needs simulating from the start. Use that for every look it can do: rain, snow, embers, sparks, lights, dust, muzzle flash and the music looks. Keep the spec's stateful sim (state carried frame to frame; on the CPU, see Design rules) for what a formula can't do: particles reacting to each other, collisions, performed passes with forces changing as they go. For those, the mock-up's answer to scrubbing stands: re-run from the nearest saved checkpoint.
2. **A live clip first, a bake when wanted.** A particle clip stays a recipe on the timeline, editable, drawn live at proxy size and rendered at full size by the timeline's render pipeline (Alpha 2's render-in-timeline, cached like any render). The spec's Baker stays, as "Bake to media": a DNxHR element (and its alpha element) for interchange, for another editor, or to stop a heavy sim being re-run. The recipe stays beside either.
3. **Tracks as the mock-up has them.** Points owned by the shot's clip, named, kept in source time, usable by particles, titles and effects; the spec's track types (point, plane, confidence per frame) are what they hold. The tracker's UI is the union: the spec's pattern and search boxes, both directions, confidence graph, offset tracking, reference refresh and manual nudge, with the mock-up's points list, forward/back buttons and frame stepping on the record monitor.
4. **Emitters as the mock-up has them**, plus the spec's roto gating and, once solved, its 3D depth for parallax and occlusion.
5. **Performing as the mock-up has it.** Lanes are keyframes (timeline::keys, already built), not a new track type; a take replaces only what was touched.
6. **Sound as the mock-up has it**: level, bass, mids, highs and beats from the mix, a track, or what's under it, as heard or as cut; worked out from the samples, never the clock, so a render matches the monitor. This is the audio visualizer item already on the list.
7. **The library as the mock-up has it.** projectM's preset packs are its start for the music looks; check each pack's license (and projectM's own, LGPL-2.1) against this spec's licensing rule before any is bundled, and add them to the register. None is bundled: projectM's presets need projectM's own renderer and are left out (see Not built).
8. **Everything else as this spec has it**: the Pass runner, the planar tracker, the 3D solve, the generative send-off, the learned tracker and the licensing register.

### Build order, merged

1. Pass runner, track types, recipe, checkpoints (engine, no UI).
2. Point tracker with the merged UI; points owned by the clip.
3. Particle clips, formula kind first: Bin ▸ New ▸ Particles, the Inspector, the effects looks, emitters on placed or tracked points, rendered by the timeline.
4. Sound driving them: the analysis (the engine's particle_sound.rs), the music looks (Burst, Ring, Flow, Drift), "As heard".
5. Performing: arm, record lanes as keyframes, takes, seed.
6. The stateful sim, with checkpoints for scrubbing (on the CPU, see Design rules).
7. Planar tracker and corner pin.
8. Bake to media, and the matte through the alpha element.
9. Sprites and clips as sprites (built-in sprites drawn by the engine, any PNG, a clip's frames), then the library and its looks.
10. 3D solve, then the generative send-off, then the learned tracker.

## Not built

- A GPU (wgpu) path for the simulated kind. The step function is one place, so one can be added behind it if speed ever needs it.
- The Kenney CC0 sprite packs: not bundled, their site refuses automated downloads. The built-in sprites are drawn instead.
- projectM's preset packs as the start of the music looks: they need projectM's own renderer.
- The generative send-off using roto masks (docs/compositing-audio-spec.md, steps 5–6) in place of the plane's mask.
- A depth control video for the send-off: fal's VACE depth endpoint can be added beside the present one the same way.
