# EditBrain Compositing, Captions & Audio Processing Spec

Design notes for features that are built. How to use them is in the help pages (docs/help/); this page says how they are designed and why.

## Scope and ground rules

This spec covers seven capabilities of EditBrain: keying, masking (drawn and automatic), stabilization, painting, captions and subtitles, native EQ and noise reduction, and third-party audio plugins. Each section says what existed before, what the data model gains, what the engine does, which API commands drive it, and what the shell shows.

The page has two halves. The sections down to the license register are the design. The "Step N" sections after it say how each step is built. Where the two differ, the step section describes what exists; each design section ends with a short list of those differences. What the design names and is not built is listed under "Not built" at the end.

Rules every section obeys:

- Everything a person can do is an API command first. The shell is one client of those commands; a Python script or another interface must be able to do the same thing with the same calls. Drag-style interactions (drawing a mask, painting a stroke) are sessions of Begin/Update/Commit/Cancel commands, as the drag plan already does for timeline drags.
- Engine and interface stay decoupled. The engine owns the model, the math and the pixels. The shell owns only presentation. Where UI-side logic is convenient, the engine still exposes enough that another interface can reproduce it.
- Everything is undoable through the existing transaction and `Change` model in `crates/timeline`. New state lives in item or track `props` (JSON, as `correction`, `compositing` and `effects` do today) or in new typed fields where the engine must read it on every frame.
- Keyframes follow the existing `keys.rs` model: `Curve` of `Key { at: source time, value }` with `Interp::{Linear, Bezier, EaseIn, EaseOut, Hold, Auto}`. Keys live in the item's existing editbrain.keys property, named as that file names them (effect.<n>.<setting>, level, pan): new settings follow the pattern (matte.<n>.<field>, insert.<n>.<param>, stabilize.<field>) rather than adding typed curve fields. Every numeric parameter in this spec is keyframeable unless marked otherwise.
- Media stays intraframe. Any new picture an effect produces that must persist (a stabilized clip, a painted plate, a key rendered out) goes through the render cache the way item renders already do (DNxHR HQX premultiplied with an FFV1 16-bit gray alpha element beside it, in 96-frame chunks on the clip's own grid; see RenderItems in the API reference) and is claimed like any other render. A matte alone is that FFV1 gray element without the picture.
- Licenses: open source, free, no restriction on outputs. Only MIT, BSD, Apache-2.0, MPL-2.0, zlib, ISC or CC0 dependencies come in; the register at the end records each one as it is added, as `docs/dependencies.md` does today.
- No other NLE's name in source, strings, tests or in-repo docs. Name things by behavior.
- Performance: per-frame analysis (stabilization, segmentation) runs as a pass kind on the Pass primitive (engine/passes.rs: a worker process, python/pass_worker.py in the OpenCV venv or a venv of its own, told its job as JSON, held still with SIGSTOP while a monitor plays, its findings written as a track annotation in one undo step); key pulling and matte rasterization run on the GPU. Nothing runs on the shell's thread. Realtime audio processing runs in the audio callback's budget with fixed, reported latency.

What this spec does not cover: nesting (dropped; a Sub-master, an in-to-out stretch rendered to new media and cut in above V1, is planned instead); speed changes, optical flow, tracking, particles, the camera solve and the generative send-off (docs/speed-spec.md and docs/tracking-particles-spec.md); surround mixing beyond what the bus model here makes room for; and OFX video plugin hosting.

## Mattes: the shared pipeline

Keying, masking and painting all produce or consume one thing, a per-frame single-channel matte, so they share one pipeline and one data model rather than three. Before this work an item had a `MaskShape` (none, rectangle, ellipse) and a `MatteMode` for a track matte (alpha, alpha inverted, luma, luma inverted) in `crates/media/src/effects.rs`, and the compositor applied both after the effect list and before Transform. That stays the attachment point; it gains a matte stack.

**Matte sources.** An item's matte is the product of a stack of up to 8 matte sources of six kinds, each with a combine mode (intersect, union, subtract, replace), an invert flag, a feather in sequence pixels, and an opacity. A source is one of:

- `Shape`: the existing rectangle and ellipse, plus a bezier spline (Masking section).
- `Key`: a keyer's output, evaluated on the item's own picture or on a named other item (Keying section).
- `Paint`: a painted matte, strokes rasterized per frame (Painting section).
- `Track`: the existing track matte, a video track above read with the `MatteMode`.
- `Media`: a rendered matte file (an FFV1 gray element as item renders make, a frozen Auto source, or a roto module's output).
- `Auto`: a model-segmented object followed through the shot from the editor's clicks (Automatic masking, under Masking).

**Order in the pipeline.** Per item, per frame, the compositor runs: decode → correction → effects (list order) → matte stack (sources combined into one R8 texture at the placed picture's size) → matte applied as premultiplied alpha → paint strokes that change color (Painting section) → Transform → layer composite. The matte and the color paint are separate stages because a clone stroke must see the un-matted picture. Under a speed change (timeline::speed) the stack is evaluated at the fractional source time the ramp maps to: shapes, keys and strokes read their curves there, and per-source-frame mattes (Auto, Media) are blended between the two neighboring source frames when the item's frames setting is blend or flow, nearest otherwise.

**Evaluation.** Each source is a GPU pass writing into the item's matte texture (wgsl beside `effects.wgsl`). Keyers and spline rasterization run on the GPU; paint strokes are rasterized on the GPU from their stroke list. The CPU reference in `effects.rs`, which the compositor checks compare against, gains the same stack, so the pixel-match acceptance checks extend to mattes.

**Keyframes.** Every numeric field in a matte source (spline points, feather, key tolerances, opacity) is a `Curve` in item source time, as all keyframes are, so trims never move them.

**Tracking hooks.** A matte source may be bound to a track `annotation on the clip (timeline::tracks: a track.point with [frame, x, y, confidence] samples or a track.plane with a homography per frame, both in the file's own frames, so a trim keeps them). The bound source's geometry is transformed by the sample at its frame before rasterization: a point moves it, a plane corner-pins it. One field: follows, the annotation's id`.

**Storage.** The stack is JSON in the item's `props["matte"]`, as `compositing` and `correction` are, read into a typed `MatteStack` by the engine when the item is built to play. Paint stroke lists can be large; strokes live in a sidecar file per item in the project folder (`mattes/<item id>.strokes`), referenced from the JSON, so the project file stays small and the undo history stays fast.

**Commands.**
| Command | Does |
|---|---|
| `SetMatteStack` | Replaces the item's whole stack (JSON). The simple path for scripts. |
| `AddMatteSource`, `RemoveMatteSource`, `MoveMatteSource` | Edit the stack by source id. |
| `SetMatteSource` | Changes one source's fields, keyframed or static. |
| `GetMatte` (query) | The stack as JSON, plus optional rendered matte pixels for one frame (`ReadPixels` with a matte flag) for scripts and for the viewer's matte display. |
| `RenderMatte` | Renders the stack to a matte media file through the render cache, for handing to a compositor or freezing an expensive key. |

The viewer gains a matte display mode (`SetViewer` with `show: matte | matte_overlay | composite`), the way every finishing tool shows a key in black and white and as a red overlay.

**Differences in what is built** (steps 4 to 8). The stack is the item's `editbrain.matte` property. Shapes and the track matte are evaluated per pixel from the layer's uniform; drawn shapes, keys, paint and matte pictures are layers of a half-float shape texture, not one R8 texture. The matte view is a command of its own, `SetMatteView`, and `ReadPixels` takes `matte_item`. Auto and Media mattes are kept in the `mattes` folder of the library that holds the clip's media, not in the render cache. Paint strokes are kept beside the project (`<project> Paint/`), not in `mattes/`. Paint runs before the effects and keys, not after the matte. Under a speed change a per-source-frame matte is read at the nearest file frame; blending the neighbors is not built. `RenderMatte` is not built.

## Keying

Three keyers, each a matte source, plus spill suppression as a color stage. All run on the GPU in the item's working color space (linear, after correction), which is why the matte stack sits after correction in the pipeline.

**Chroma keyer.** The standard for green and blue screen. Parameters: key color (picked from the viewer, keyframeable), tolerance (hue distance, 0–180°), saturation range (low, high), luminance range (low, high), softness (the ramp width at each edge), and the matte's black and white clip points. The math is the common one: the pixel's chroma distance from the key color in a YCbCr-like space weighted by saturation, through a soft threshold, clipped. Good enough for a clean screen; a difficult pull goes to a compositor through the composite harness.

**Luma keyer.** Threshold low and high with a softness ramp, on Rec. 709 luma of the premultiplied picture (transparent counting as black), inverted optionally. Also the keyer behind the existing `MatteMode::Luma`, now unified.

**Difference keyer.** Keys against a reference frame of the same item (a clean plate: one frame, chosen by source time, or an external still through `Media`). Parameters: tolerance, softness, and whether to compare in color or luma. The reference frame is held as a texture for the item's life.

**Matte refinement** (on every keyer, after the pull): shrink/grow in pixels (±20, a morphological pass), blur in pixels, and a post-gamma on the matte. These are the three controls that fix most edges.

**Spill suppression** is a color stage, not a matte, so it lives in the effect list (Effects is a fixed list of 8 Effect values with 4 settings each, which fits) as a new `EffectKind::Despill` with key color, amount (0–1) and a method (average of the other two channels, or clamp to the larger). It appears automatically when a chroma key is added and is removable.

**Keying another item.** A `Key` source may name another item on a higher video track as the picture to pull from (`of: Option<ItemId>`), so a key pulled from a clean copy can matte a corrected one. Playback reads that item's post-correction texture at the same timeline time; it is refused if the two items don't overlap in time.

**Garbage and holdout.** Not special: a `Shape` source set to intersect before the key is a garbage matte; one set to union after it is a holdout. The shell offers both as one-click additions in the keyer's panel.

**Commands.** `AddMatteSource` with `kind: key` and a `keyer: chroma | luma | difference`; `SetMatteSource` for its parameters; `PickKeyColour` (a viewer sampling command: average of an n×n box at a viewer coordinate, returning the color, for the shell's eyedropper and for scripts); `SetReferenceFrame` on a difference key. The viewer's matte display modes from the Mattes section cover inspection.

**Shell.** A Keyer panel kind (new `kinds/keyer.py`) with the eyedropper, the ranges as paired sliders, the refinement controls, a view toggle (composite, matte, overlay) and a Despill checkbox. Keyframe buttons per control as the Correction panel has. The CPU reference in `effects.rs` gains all three keyers for the pixel checks.

**Acceptance.** A synthetic green-screen clip (a colored shape moving over a flat #00B140 field with a 2-pixel soft edge, made by `scripts/test_media.sh`) keys to a matte whose edge error against the known alpha is under 1/255 for 99% of edge pixels. 1080p plays in realtime with a chroma key, despill and refinement on five layers on the test machine. CPU and GPU matte match within 1/255.

**Differences in what is built** (step 7). The chroma keyer measures a Cb-Cr distance as a share of the key color's own strength, not a hue angle, so an edge pixel keys to its share of the subject. Keys are pulled from the picture before the first despill. The clean plate is the item's picture after correction, kept as a 16-bit PNG in the library's mattes folder. A key cannot be a correction's window. Keying another item (`of`) is not built.

## Masking

Masks are `Shape` matte sources: rectangle, ellipse, polygon and bezier spline, each with position, rotation, scale, corner rounding (rectangle), feather (inner and outer, in sequence pixels) and opacity. The rectangle and ellipse already exist as `MaskShape`; they move into the stack unchanged so existing projects load.

**Splines.** A closed cubic bezier of up to 256 points, each point with position and two handles, a per-point feather offset (so a feather can be wide on one edge and tight on another), and a `smooth | corner` flag. Points are keyframed as a whole shape per key (one `Key` holds all points), interpolated point-by-point with the curve's `Interp`; the point count may not change between keys, so adding a point adds it to every key at the matching parametric position. Rasterization is a GPU pass: the spline is flattened to a polygon at a tolerance of 0.25 px, triangulated on the CPU when the shape changes (cached by shape hash), and drawn with a signed-distance feather in the fragment shader. Flattening and triangulation use `lyon` (MIT/Apache-2.0).

**Drawing is a session.** As with timeline drags, the shell never computes geometry itself. `BeginMaskEdit(item, source)` opens an edit; `UpdateMaskEdit` carries the gesture (add point at, move point, move handle, drag edge, move whole, rotate, scale, set feather at point, toggle smooth); `CommitMaskEdit` writes one `Change` to the item (one undo step for the whole gesture); `CancelMaskEdit` restores. The engine echoes the live shape on the viewer's overlay (the existing `overlay.rs` draws the points, handles and feather outline) so every interface sees the same picture. Keyframe behavior follows the panel's keyframe mode: in auto-key mode a commit writes a key at the playhead's source time; otherwise it moves the whole curve.

**Tracking.** `follows` binds the shape to a track.point or track.plane annotation (Tracking panel). The shape's own keyframes are then relative to the track's transform, so a hand-animated correction rides on top of the track.

**Mask as correction isolation.** The correction stage runs before the matte, so without more a mask cannot isolate a grade. `Correction` gains an optional `inside: Option<MatteSourceId>` and a second correction `outside`, evaluated as a two-way lerp by the named source's matte: the one-mask "power window" case without a node graph. More than one window on a clip is a masked adjustment layer above it (adjustment layers already exist: ADJUST_MEDIA in clip.rs, carrying a correction and no picture), which the shell offers as a one-click "Isolate" command; the matte stack applies to an adjustment layer's item like any other.

**Commands.** `AddMatteSource` with `kind: shape`; the four `*MaskEdit` session commands; `SetMatteSource` for static changes and scripts (the shell's drag session uses the same fields); `GetMatte` returns the shape with its keys; `SetCorrection` gains `inside` and `outside`.

**Shell.** The mask tools live in the viewer's tool strip (`tool_strip.py`): select, add point, pen (draw a spline), rectangle, ellipse, feather. The Inspector lists the stack with combine mode, invert, opacity and a `follows` chooser. An onion-skin toggle draws the shape at the previous and next key in the overlay.

**Acceptance.** A 12-point animated spline over 240 frames rasterizes in under 0.5 ms per frame at 1080p on the test machine's GPU. Drawing, moving and keyframing through the session commands from a Python check (`mask_check.py`) produces the same matte as the same gesture through the shell. CPU reference and GPU rasterization match within 1/255 away from the anti-aliased edge and within 4/255 on it.

**Differences in what is built** (step 5). `lyon` is not used: the spline is flattened in a dozen lines and filled as a fan of triangles with non-zero winding, so there is no triangulation and no new dependency. The mask tools are in the record monitor's header while a mask is chosen, not in a tool strip. A source named as a correction's `inside` window is the window only and no longer cuts the picture. `SetMaskEditing` shows the outline without a session. The session has gestures the list above lacks (resize, roundness, remove_point, box, feather).

### Automatic masking

Automatic masking makes a matte of an object from a click, follows it through the shot, and lets the editor correct it with a stroke where it drifts. It is an `Auto` matte source, the fourth kind in the stack, and the first AI feature in the compositor, so it goes through the project's AI policy (crates/engine/src/ai_policy.rs: none, local, services; locked behind a password and a recovery code): refused under none, allowed under local and services, since the model runs on the editor's own machine (the test machine has an 11 GB card). Segmentation is generation-adjacent, not a tool like transcription or face finding, so it is not exempted the way those are.

**Model.** Segment-anything-class video segmentation: SAM 2 (code and weights Apache-2.0, no field-of-use restriction, so it passes the license rule) in its small and base-plus sizes. It runs as a `segment` pass kind in a venv of its own, exactly as the learned point tracker (BootsTAPIR) does today, so no new runtime enters the engine; the pass worker protocol (JSON in, a line per frame out, checkpoints) carries the prompts in and the matte frames out. The small model fits in about 2 GB of VRAM at 1080p and propagates at roughly 10–20 frames per second on a 2080 Ti (an estimate; step 6 has the measured figures); base-plus is slower and tighter on edges. The user picks the size in Settings; the shell shows the estimated time for the shot. The two roto codebases weighed earlier (video-object-remover, MIT; Sammie-Roto 2, GPL-3.0) are references for the propagation and refinement flow, not dependencies: the GPL one is read, not linked.

**Flow.** The editor clicks the object in the viewer at any frame (positive click; a second click elsewhere on the object adds; alt-click marks background). `SegmentAt(item, source, frame, clicks)` returns the matte for that frame at once for preview. `StartPass(kind: segment) runs the model forward and backward from the clicked frame over the range, writing one matte frame per source frame to an FFV1 grey matte element in the render cache (the pass's track annotation holds the prompts and which frames are done), and reporting PassState` progress. Correction: at a frame where it drifts, another click or a `matte` paint stroke (Painting section) becomes a new prompt and propagation re-runs from that frame in both directions until it meets the next prompt. Prompts are stored with the source, keyed by source time, so a re-run after a trim or a model change reproduces the result.

**Refinement.** After propagation the matte goes through the same refinement controls as a key (shrink/grow, blur, gamma) and a `temporal` smoothing (0–100%, a per-pixel exponential blend across neighboring matte frames) that steadies the flicker these models leave at edges. Edge detail (hair, motion blur) stays soft; a hard roto still goes to a compositor through the composite harness with the auto matte as its starting point (`RenderMatte` hands it over). The generative send-off uses a plane as its mask because there was no roto tool; an Auto source becomes the better mask for it, offered in Make inside the plane as "use this mask" (not built: the send-off still uses the plane).

**Where it sits.** An `Auto` source combines in the stack like any other: intersect with a drawn `Shape` for a garbage matte, subtract from a key, feed `inside` on a correction to grade one person. `follows` is not needed; the model tracks the object itself. The result can be converted to a `Media` source (frozen) so the model need not be loaded to play the project, and that is what Flatten-style delivery does automatically.

**Commands.** `AddMatteSource` with `kind: auto`; `SegmentAt`; `StartPass with kind: segment (StopPass stops it)`; `SetMatteSource` for the refinement and temporal fields; `FreezeMatteSource` converts to `Media`; `GetMatte` returns the prompts and the propagation state (which frames are done, which were corrected).

**Shell.** An Auto Mask tool in the viewer's tool strip: click to select, alt-click to exclude, a Propagate button with a range chooser (marks, item, shot), a progress strip on the timeline item, and the refinement controls in the Inspector. Frames with a prompt show a tick on the item; a drifted frame is fixed by clicking there, which adds a prompt and re-propagates. The model size and VRAM budget sit in Settings beside the other AI settings; a banner says when the project's AI setting disables the tool.

**Acceptance.** On the synthetic green-screen clip (a shape with known alpha moving over a field), one click at frame 0 and propagation over 240 frames gives a matte within 2/255 of the known alpha for 98% of pixels, with no frame failing worse than 5% IoU drop from its neighbor. A corrected prompt at frame 120 re-propagates only frames 120 to the next prompt. The whole flow runs headless from `automask_check.py`, and is refused with a clear reply when the project's AI setting is none.

**Differences in what is built** (step 6). The model is SAM 2.1. The quick look at one frame comes from a small server process started at the first click, not from the pass. Mattes are gray PNGs, a file a frame, in the library's `mattes` folder, not an FFV1 element in the render cache; a frozen source is one FFV1 gray file in `mattes/frozen`. Clicks, runs and refinement are kept in the item's `editbrain.matte_pictures`, beside the stack. The refinement fields are `grow`, `soften`, `gamma` and `steady`. The tool is named Auto mask.

## Stabilization

Stabilization is an analysis pass that produces a per-frame camera motion track, and a playback stage that applies the inverse of that motion's high-frequency part through the item's Transform. It is a new kind on the Pass primitive (`crates/engine/src/passes.rs`, `python/pass_worker.py`), and its output is the `track.plane` annotation the planar tracker already writes, so the Tracking panel, `TrackQuery` and `follows` all work on it unchanged.

**Analysis.** A `stabilize` kind in `pass_worker.py` beside `point` and `plane`, in the same OpenCV venv: for each frame pair, detect features (ORB), match to the previous frame, estimate a transform with RANSAC, accumulate against the first frame. Three motion models as params: translation (2 DoF), similarity (4 DoF) and perspective (homography, 8 DoF), each written as the homography a `track.plane` holds (`[frame, h0..h8, confidence]`), so one annotation shape serves all three. It writes checkpoints as other passes do, is held with SIGSTOP while a monitor plays, and lands in the clip's annotations in one undo step. The pure-Rust fallback and the `opencv` crate the first draft named are dropped: the worker process already has OpenCV and already runs off the engine.

**Smoothing.** The accumulated motion is low-pass filtered (a Gaussian over `smoothness` frames, 1–120, default 30) and the per-frame correction is the difference between raw and smoothed. Mode `lock` smooths to a constant (tripod look); `smooth` is the default; `horizon` corrects rotation only. A `strength` 0–1 scales the correction, keyframeable, so a shot can be stabilized in only its shaky second half.

**Framing.** The correction leaves black at the edges. Three choices: `crop` (zoom to a fixed scale that hides the worst frame's edge, computed from the curve, reported as a percentage), `dynamic` (zoom per frame, smoothed, always the minimum), and `none` (show the edges, for handing to a compositor). Default `crop`. Maximum automatic zoom is a parameter (default 110%); beyond it the shell shows a warning and the edges show.

**Rolling shutter.** A per-frame vertical skew term is estimated from the row-wise motion difference between the top and bottom thirds of the frame and corrected as a shear in the Transform's vertex stage. Off by default; on, it adds one parameter, `rolling_shutter` 0–1, the fraction of the readout time to correct.

**Application.** The correction is composed into the item's Transform (translate, rotate, scale, skew) before the user's own Transform keyframes, so a stabilized clip can still be repositioned. `Smoothing runs in the engine from the track's samples at build-to-play time (cached by track hash and settings); the crop framing uses the Transform's existing crop and scale. There is no new compositor stage. Under a speed change the track is read at the frame the ramp maps to, as all annotations ar`e.

**Tracking reuse.** Because the result is a track.plane, a stabilization analysis can be used as a whole-frame planar track (a corner pin or a mask that follows the camera), and a planar track of a large static region can be used as a stabilization source by naming it in SetStabilize.

**Commands.**
| Command | Does |
|---|---|
| `StartPass` with `kind: stabilize` | Existing command; runs the analysis over an item or range, reporting `PassState` on the state stream. `StopPass` stops it. |
| `SetStabilize` | Mode, model, smoothness, strength, framing, max zoom, rolling shutter, on/off, and which `track.plane` to read (default: the one its own pass wrote). Applies instantly if the track exists; otherwise starts the pass. |
| `GetStabilize` (query) | The settings, the pass state, the smoothed curves and the computed crop. |
| `BakeStabilize` | Renders the stabilized item to new media through the render cache (as item renders are made) and relinks the item to it. |

**Shell.** A Stabilize section in the Inspector: an Analyze button with progress, the mode and model choosers, three sliders, the framing chooser with the computed zoom shown, and a before/after toggle wired to `bypass`. Analysis confidence draws on the timeline item as a thin strip (red where it dropped), the way audio waveforms draw.

**Acceptance.** A synthetic shaky clip (a known picture moved by a recorded jitter path, made by `scripts/test_media.sh`) analyses to within 0.5 px RMS of the known path at 1080p in the pass worker, in under 2× realtime on the test machine's CPU. Smoothed output's residual motion is under 1 px RMS at `smoothness` 30. Analysis survives a trim and a project reopen (it is a clip annotation). The pass runs headless from `stabilize_check.py`.

**Differences in what is built** (step 9). The scope is lean: modes Smooth and Lock, models translation and similarity, framing Crop or None. Perspective, rolling shutter, dynamic zoom, horizon-only and `BakeStabilize` are not built. The pass follows features with Lucas-Kanade and a back-check, not ORB matching. Smooth is a Gaussian (sigma half the smoothness) applied as a line fitted at each frame, so the ends follow the path's trend and a steady pan stays exact.

## Painting

Painting is for fixes an editor does without leaving the cut: a boom dip, a logo, a sensor spot, a wire, a quick matte. It is not a paint program. Strokes are vector data replayed by the GPU each frame, never baked pixels, so they survive a re-conform and a proxy switch.

**Strokes.** A stroke is a polyline of pressure-tagged points in the placed picture's pixel space, with a brush (size, hardness, opacity, spacing), a tool, a time range (`from`, `to` in source time; one frame, a range, or the whole item) and an optional `follows: Option<TrackId>` so a stroke rides a tracked point. Strokes are listed in order in the item's sidecar `mattes/<item id>.strokes` (MessagePack, `rmp-serde`, MIT), referenced from `props["paint"]`.

**Tools.**
| Tool | Does | Stage |
|---|---|---|
| `colour` | Paints a solid color at the brush's opacity. | color |
| `clone` | Copies pixels from an offset (dx, dy, and optionally a frame offset dt) of the same item, or from another item on a higher track. The offset is set by a first click, as every clone tool does. | color |
| `blur` | Gaussian blur under the stroke, radius from brush size. | color |
| `smear` | Pulls pixels along the stroke direction. | color |
| `heal` | Clone followed by a color match to the surroundings (mean and variance of a ring outside the brush), for spots and small objects. | color |
| `matte` | Paints into a `Paint` matte source: white adds, black (alt) subtracts. | matte |
| `erase` | Removes earlier strokes' effect under the brush, in the stroke's time range. | both |

**Rendering.** Color strokes run as a stage after the matte is applied and before Transform (Mattes section). Each stroke is rasterized as a chain of stamped disks with the brush's falloff into a stroke-mask texture, then the tool's operation is composited through it. Strokes within the frame's time range are drawn in list order. A frame's stroke set is hashed; the compositor caches the rasterized stroke mask per (frame, hash) so a held stroke costs its rasterization once. The CPU reference in `effects.rs` gains the same stages for the pixel checks.

**Per frame versus held.** Default `to == from`: the stroke is on the frame it was painted on, which is what a wire removal or a dust fix needs. Holding Shift extends to the item's whole range; a stroke's range can be edited afterward in the Inspector. Onion skin shows the previous and next frames' strokes faintly.

**Painting is a session.** `BeginStroke(item, tool, brush, time range)`; `UpdateStroke` appends points (batched, 100 Hz at most); `CommitStroke` writes one stroke (one undo step); `CancelStroke` drops it. The engine draws the in-progress stroke live, so every interface shows the same picture and a tablet client can paint through the API.

**Commands.** The four `*Stroke` session commands; `SetStroke` (edit a stroke's brush, range, tool or follows), `RemoveStroke`, `MoveStroke` (reorder); `SetPaint` (the item's whole stroke list, for scripts); `GetPaint` (query); `BakePaint`, which renders the painted item through the render cache to a new media file and relinks, for a heavy clean-up that need not stay live.

**Shell.** Paint tools in the viewer's tool strip beside the mask tools, a brush panel (size, hardness, opacity, spacing, pressure curve), a stroke list in the Inspector with per-stroke range and tool, and the onion skin toggle shared with masks. Tablet pressure comes through Qt's `QTabletEvent`.

**Acceptance.** A 500-stroke clean-up on one 1080p frame rasterizes in under 4 ms on the test machine's GPU; a 20-stroke held range plays in realtime on five layers. Painting through the session commands from `paint_check.py` yields the same pixels as the same strokes replayed from the sidecar. CPU and GPU match within 1/255 outside the brush's anti-aliased edge.

**Differences in what is built** (step 8). Paint runs after the item's correction and before its effects and keys, so paint fixes the footage and a marker painted off a screen keys clean. Points are shares of the picture, not pixels. A stroke's mask is the most of its dabs (no build-up). Heal takes its low frequencies from where it lands, a difference of blurs, not a mean-and-variance ring. The stroke file is `<project> Paint/<item>-<hash>.strokes`, a file a version, beside the project; the item's property is `editbrain.paint`. The per-(frame, hash) mask cache was not needed. Strokes can be grouped (`SetStrokeGroup`, `RemoveStrokeGroup`) and a group can follow a track. `SetStroke` has `extend_to`. The timeline has a paint drawer. `BakePaint`, cloning from another frame or item, and onion skin for strokes are not built.

## Captions and subtitles

Captions are a third track kind, cued text with timing and style, that can be written from the transcript already in the project, edited in place, exported as sidecar files, and burned in on output. Subtitles (translation) and captions (same-language, with sound descriptions) are one kind with a `purpose` and a language tag per track.

**Model.** `TrackKind` gains `Caption`. A caption track's items are `Source::Caption { text, speaker: Option<String>, style: Option<StyleId>, position: Option<(f32, f32)>, sound_description: bool }`; `start` and `dur` are timeline times, there is no source time, and items never overlap (as all tracks). The track's props hold `language` (BCP 47), `purpose: captions | subtitles | forced`, and a default `StyleId`. Styles are a project-level list: font (from the titler's OFL set and the user's own), size as a fraction of frame height, color, outline, shadow, background box with opacity, alignment, safe-area margin, maximum lines (2 default) and maximum characters per line (42 default for broadcast, 37 for the tighter standard). The titler's `TitleDoc` renders a caption; a caption is a one-layer title with a style, so no new text engine is written.

**Creation from the transcript.** `MakeCaptions(media or sequence range, track, rules)` builds cues from the words `Transcribe` produced (`GetWords`), with rules: maximum duration per cue (6 s default), minimum (1 s), maximum characters per line and lines per cue, a gap at cuts (break a cue at a picture edit, on by default), speaker change starts a new cue and may prefix a name or a dash, and sentence-aware breaking (prefer a break at punctuation, never split a number or a hyphenated word). Where speakers were diarized, the speaker name comes through. Sound descriptions are typed by hand; a later module may suggest them.

**Editing.** Caption items trim, slip and ripple like clips, with the text shown on the item. Text edits are `SetCaption` (text, speaker, style, position). A Captions panel lists cues as rows (in, out, duration, chars-per-second, text) with inline editing and a reading-speed column colored when over the limit (20 cps default), and the timeline's word view (`wordview.py`) extends to caption tracks so a cue boundary can be dragged to a word. Keyboard: split cue at playhead, join with next, nudge in/out one frame.

**Import.** SRT, WebVTT, SBV, and SCC (608) read into a caption track, keeping styles where the format has them (VTT cue settings, SCC positioning and italics). Timecodes are converted to the sequence's rate with drop-frame handled. Caption roles in FCPXML and caption tracks in AAF are out of scope here; the sidecar formats are what everyone exchanges.

**Export.** `ExportCaptions(track, format, path, options)` writes SRT, WebVTT, SBV, SCC (608, with the 32-column and 4-row limits enforced, and a report of cues that had to be re-broken), and TTML/IMSC1 (the broadcast and streaming delivery format). Options: offset, frame rate for SCC, strip styling, include speaker names.

**Burn-in.** The render presets gain `captions: none | burn <track> | embed <track>`. Burn renders the caption track through the titler onto the picture after the final composite, respecting the style and the sequence's safe area. Embed muxes 608 into an MOV's closed-caption track (`c608` sample description, through FFmpeg's `mov_text`/`eia_608` where it supports it) or writes a sidecar beside the output with the same base name when the container can't carry it.

**Commands.**
| Command | Does |
|---|---|
| `AddTrack` with `kind: caption` | A caption track, with language and purpose. |
| `MakeCaptions` | Cues from the transcript over a range, with breaking rules. |
| `AddCaption`, `SetCaption`, `SplitCaption`, `JoinCaptions` | Edit cues; `Trim`, `Slip`, `Move`, `Lift`, `Cut` work as on clips. |
| `SetCaptionStyle`, `GetCaptionStyles` | The project's style list. |
| `ImportCaptions`, `ExportCaptions` | Sidecar files in and out. |
| `GetCaptions` (query) | A track's cues with reading-speed and limit warnings. |

**Shell.** Caption tracks sit above the video tracks, collapsed to one line by default. The Captions panel (new kind) is the editing surface; the Inspector shows a cue's style and position; the viewer shows captions when the track is enabled and lets a cue be dragged to reposition (a `SetCaption` position). Styles edit in a Styles dialog built on the titler's controls.

**Acceptance.** A 10-minute transcript becomes cues that all pass the 42-character, 2-line, 20-cps limits on the first pass except where a single word exceeds them (reported). SRT and SCC round-trip (import → export) byte-identically for a conformant file. A burned-in render matches the viewer's caption pixels within 1/255. `captions_check.py` drives the whole flow headless.

**Differences in what is built** (step 3). A caption track has a standard (US broadcast, UK broadcast or streaming) that sets how captions read; the style says only how they look. `ConformCaptions` conforms a track to its standard. A cue's place is its item's `editbrain.position`, its italics `editbrain.italic`. Render's `captions` is "burn:<track>" or "embed:<track>"; embed writes an SCC beside the file. 608 inside the file is not built.

## Audio effects architecture

Before this work the audio engine (`crates/audio/src/engine.rs`) mixed `TrackSource`s with a gain and a pan per track straight to the output; items and tracks already had keyframed level (dB) and pan keys that playback.rs follows; and the `audio-dsp` crate's effects were compiled in but never called. This section adds insert chains, buses and a processing graph the native effects and third-party plugins both plug into. The master clock, the pacer and the output path do not change.

**Where processing happens.** Three insert points, each a chain of up to 8 effects:

- Clip inserts, on an item: processed in source time, so a trim doesn't change the sound. Stored in the item's `props["audio_fx"]`.
- Track inserts, on an audio track: processed after the track's items are joined. Stored in the track's props.
- Bus inserts, on a bus: processed on the summed signal. Stored in the sequence's props.

**Buses.** A sequence has a master bus and up to 15 submix buses, each with a channel layout (mono, stereo, 5.1, 7.1: the layout model makes room for surround without implementing a surround panner yet), a fader, a mute, a solo and inserts. Every track routes to one bus (default: master). Buses route to the master. The track fader and panner read the existing level and pan keys; the panner writes to the bus's layout (stereo constant-power as today; a surround panner is a later addition in the same slot). SetFader and SetPanner are the bus-level commands and a convenience over the item and track keys.

**The graph.** For playback the engine builds a fixed graph from the sequence: items → clip inserts → track join and fades → track inserts → track fader and panner → bus inserts → bus fader → master inserts → master fader → output. The graph runs in the audio callback in blocks of the output's period size (default 256 samples at 48 kHz, 5.3 ms), one block per node, with the existing lock-free handoff. It is rebuilt off the callback thread when the cut changes and swapped in at a block boundary, so an edit during playback never clicks.

**Latency.** Every effect reports its latency in samples (`fn latency(&self) -> usize`, zero for the biquad EQ, the FFT size for spectral noise reduction, whatever a plugin says). The graph compensates: each path's total latency is computed and the shorter paths are delayed to match, so picture-to-sound sync holds. The master clock sees the compensated total and the video pacer is offset by it, as it is for the output device's delay today (`set_output_delay`). The total is shown in the mixer and in `GetStatus`.

**Realtime and offline.** An effect declares `realtime: bool`. Realtime effects run in the callback. Offline effects (a heavy noise reduction model, a plugin that can't keep up) render to the audio render cache ahead of the playhead in a worker thread, the way the picture's render cache works; the graph reads the rendered block when it exists and silence with a `PlaybackProblem` when it doesn't. `Render` always runs the whole graph offline at full quality.

**Parameters.** Every effect exposes its parameters through one `ParamSpec` shape (`audio-dsp` already has `ParamSpec { id, name, min, max, default, unit }`), so the shell, the API and the keyframe system treat native and plugin parameters alike. Parameters are keyframeable `Curve`s in the item's source time (clip inserts) or the timeline's time (track and bus inserts), sampled once per block with linear interpolation inside the block.

**Automation.** Fader, pan and any parameter can be written live during playback: `BeginAutomation(target)` arms, the shell sends `UpdateAutomation` as the control moves, `CommitAutomation` writes the recorded curve as keys (thinned at a tolerance) in one undo step. Read, Touch and Latch modes; Write mode is left out for now.

**Metering.** Per node after the fader: peak and RMS, from the existing `take_peaks` path, extended to every track and bus; the master keeps the LUFS meter. `GetMeters` returns them all. A gain-reduction meter per dynamics effect.

**Bypass and compare.** Every insert has `on`; a chain has a bypass; A/B snapshots per chain (`StoreChainSnapshot`, `RecallChainSnapshot`) for comparing two settings.

**Storage of state.** Native effects store their parameters as JSON. Plugins store an opaque state blob (base64 in JSON, or a sidecar file past 64 KB) plus their parameters, so a project opens with the plugin's full state and still shows the parameters when the plugin is missing.

**Commands.** `AddInsert(target, kind, position)`, `RemoveInsert`, `MoveInsert`, `SetInsert(on, params)`, `SetInsertState`, `AddBus`, `RemoveBus`, `SetBus(layout, fader, mute, solo)`, `SetRoute(track or bus → bus)`, `SetFader`, `SetPanner`, the `*Automation` session, `StoreChainSnapshot`, `RecallChainSnapshot`; queries `GetInserts`, `GetBuses`, `GetEffectKinds` (native and scanned plugins with their `ParamSpec`s), `GetLatency`.

**Differences in what is built** (step 1). The whole graph, buses and master included, runs where the sound is read (the reader thread, up to a second ahead of the callback), not in the callback. Latency is made up by reading ahead, so no path is delayed and the picture is not held back; `GetLatency` reports a total held back of 0. A change while playing crossfades over 5 ms in the callback. There are no offline effects and no audio render cache: the reader's headroom covers a slow effect. Inserts are kept as `editbrain.audio_fx`, with keys named by insert id ("insert.<id>.<setting>"). Tracks and the output are stereo. The engine's automation sessions, keyframes on bus faders and bus inserts, and a surround panner are not built; automation of level and pan is written by the shell.

## Native EQ and noise reduction

The first native inserts are the ones already in `crates/audio-dsp/src/effects/`: `ParametricEq`, `SimpleEq`, `DeNoise`, `DeHum` and the declicker, wired through one `Effect` trait and given panels. Nothing new is written in DSP for this step; the work is the trait, the wiring, the keyframes and the UI.

**The trait.** `audio-dsp` gains `pub trait Effect: Send { fn params(&self) -> &[ParamSpec]; fn set(&mut self, id: &str, value: f32); fn process(&mut self, block: &mut [&mut [f32]], sample_rate: f32); fn latency(&self) -> usize; fn reset(&mut self); fn realtime(&self) -> bool { true } }`, implemented for every existing effect struct. Parameter changes are smoothed inside the effect (`Smoothed` already exists), so a keyframe ramp or a live fader move never zippers.

**EQ.** `ParametricEq`: 8 bands, each with type (high-pass, low shelf, peaking, high shelf, low-pass, notch), frequency (20 Hz–20 kHz, log), gain (±24 dB), Q (0.1–18) and on/off; defaults as the crate has them (HP and LP off, low shelf at 100 Hz, four peaks at 250, 700, 2k, 5k, high shelf at 10 kHz). Output trim ±24 dB. Zero latency. `SimpleEq` (low, mid, high) is the clip-insert default for a quick fix. Both are keyframeable per band. The EQ panel draws the response curve from the biquad coefficients (`audio-dsp` can compute magnitude at a frequency; the engine returns 256 points with `GetEqResponse`) over a live spectrum analyzer of the node's input (an FFT tap on the node, 2048 points, updated at 20 Hz, through the state stream as `Spectrum`). Bands are dragged on the curve: a drag is `SetInsert` calls, throttled, with the final value committed as one undo step on release (the shell batches into a transaction, as sliders do today).

**Noise reduction.** `DeNoise` is spectral subtraction with continuous minimum-statistics noise tracking, so it needs no learn step: reduction (0–40 dB), threshold (0–20 dB), smoothing (0–100%). Latency is the FFT size (`fft_size(sample_rate)`, 2048 at 48 kHz, 42.7 ms), compensated by the graph. It gains a `learn` mode as an option: `LearnNoise(insert, range)` measures a noise profile from a selected range (room tone) and fixes the floor to it, which beats the tracker on material with long tonal sounds. The profile is stored in the insert's state. Residual listen (`listen: output | removed`) plays what is being removed, which is how anyone sets the threshold.

**Hum and clicks.** `DeHum` (fundamental 50/60 Hz or measured, harmonics 1–16, depth) and the declicker (sensitivity, maximum click width) come along for free as inserts with the same wiring; they are the two other fixes an editor reaches for.

**Order and presets.** The usual chain for dialogue is declick → dehum → denoise → EQ, offered as a one-click "Dialogue clean-up" chain preset. Chain presets are a project-independent list (`~/.config/editbrain/audio_chains/`), saved and loaded through `SetChainPreset`/`GetChainPresets`, and shipped with a handful.

**Clip versus track.** Noise reduction usually belongs on the clip (each take has its own floor); EQ on the track (one voice, one treatment). The shell's defaults follow that: the Inspector's audio section adds clip inserts, the mixer's channel strip adds track inserts. Both are the same `AddInsert` with a different target.

**Shell.** An EQ panel kind (`kinds/eq.py`): the curve with draggable band handles over the analyzer, a band strip below with type, frequency, gain, Q, on; a trim fader. A Noise Reduction panel: three sliders, Learn with a range picker (uses the current marks), the listen toggle, an input/output spectrum. Both open from an insert in the Inspector or the mixer strip; both show the insert's latency. All controls from `controls.py`, per the design guide.

**Acceptance.** EQ response matches the analytical biquad response within 0.1 dB at 256 points for every band type. DeNoise on the synthetic spoken clip plus −40 dBFS pink noise improves SNR by at least 10 dB with reduction at 12 dB, measured by `denoise_check.py`. Sync: a click track processed through a 2048-sample-latency denoiser on one track and nothing on another stays sample-aligned at the output (latency compensation check). Keyframed EQ gain sweeps with no zipper noise (THD+N under −60 dB on a sine through a ramping band).

**Differences in what is built** (step 2). The effects sit behind audio-dsp's existing `AudioEffect` trait, which already had `latency()` and `response_db()`; no new `Effect` trait was written. DeNoise's gate became spectral subtraction per bin, its tracked floor's bias was corrected, and its modes are Tracked and Learned. The spectrum is a query, `GetSpectrum` (4096 points at the playhead), not a `Spectrum` message on the state stream. `ApplyChainPreset` puts a preset on a chain. The 10 dB SNR acceptance figure is above what an ideal reducer makes on the check's material (+9.9 dB); denoise_check measures the noise between syllables and the speech's level instead.

## Third-party audio plugins

Plugins are inserts like the native ones, hosted out of process so a crashing or slow plugin never takes the engine down. Three formats, in build order: CLAP, LV2, VST3. On Linux that covers the plugins that exist for Linux; Windows-only plugins through a compatibility layer are out of scope.

**Formats and licenses.**
| Format | Linux market | SDK license | Rust binding | Decision |
|---|---|---|---|---|
| CLAP | Growing; most new Linux releases ship it | MIT | `clack` / `clap-sys` (MIT) | First. Simplest, cleanest threading model, built for sandboxing. |
| LV2 | The established Linux format; most free and open plugins | ISC | `lv2` crate (ISC) | Second. Brings the open-source catalog (x42, LSP, Calf, Dragonfly). |
| VST3 | Most commercial Linux plugins ship it | Dual: proprietary Steinberg agreement or GPLv3 | `vst3-sys` (GPLv3) | Third, and only in the separate host process, built as its own GPLv3 binary, so the engine's license is unaffected. |

VST2 is not supported (its SDK can no longer be licensed). AU is macOS-only and waits for that port.

**Out-of-process host.** One `editbrain-plughost` process per plugin instance (or per plugin binary, grouping instances when the format allows), talking to the engine over a Unix socket for control and a shared-memory ring for audio blocks. The engine's graph node for a plugin writes its input block to shared memory, signals, and waits with a deadline of 80% of the block period; a miss plays the previous block's tail faded and counts a `PlaybackProblem`; three misses in a second mark the insert `offline` so it renders ahead instead (Audio architecture section). A crash is reported on the state stream, the insert bypasses, and Reload restarts the host with the saved state. Parameters, state blobs, latency and `ParamSpec`s cross the same socket as protobuf.

**Scanning.** `ScanPlugins` walks the standard paths (`~/.clap`, `/usr/lib/clap`, `~/.lv2`, `/usr/lib/lv2`, `~/.vst3`, `/usr/lib/vst3`, plus `CLAP_PATH`, `LV2_PATH`, `VST3_PATH`) in the host process, never in the engine, and writes a catalog (`~/.local/share/editbrain/plugins.db`) of id, name, vendor, format, category, channel layouts, has-GUI, and the last scan's result. A plugin that crashes the scanner is listed as broken and skipped. Rescans are incremental by file mtime. `GetEffectKinds` returns native kinds and cataloged plugins in one list.

**Parameters and state.** Parameters map onto `ParamSpec` (CLAP and VST3 give ranges and names; LV2 gives them in its TTL). Keyframes and automation work as for native effects, through the same curves. Full state (CLAP `state` extension, LV2 state, VST3 component and controller state) is saved as the opaque blob the architecture section describes, so a project reopens with the plugin exactly as left, and shows parameter values read-only when the plugin is missing on this machine (with a banner naming it).

**GUI.** A plugin's own editor opens as its own X11 window, parented to the shell's main window for stacking (the shell is on XWayland anyway); the host process owns the window. Floating only, no embedding, which avoids the XEmbed problems every Linux host has fought. The Inspector also shows a generic parameter panel built from `ParamSpec`s, which is what scripts and a GUI-less plugin get.

**Realtime discipline.** The host process runs its audio thread at realtime priority (SCHED_FIFO when permitted, as the engine's audio thread does) and never allocates or locks on it. Offline-only plugins (declared, or demoted after misses) render ahead through the audio render cache.

**Sidechain and multichannel.** A plugin with a sidechain input can be fed from any track or bus (`SetInsertSidechain`). Channel layouts negotiate at insert time; a stereo plugin on a 5.1 bus is refused with the layouts named.

**Commands.** `ScanPlugins`, `GetPlugins` (query, with filters), `AddInsert` with `kind: plugin:<id>`, `OpenPluginEditor`, `ClosePluginEditor`, `ReloadInsert`, `SetInsertSidechain`; `GetInsertState` for scripts that want the blob.

**Shell.** An Add Insert chooser (search by name, vendor, category, format) over `GetEffectKinds`; an insert's row in the Inspector or mixer strip shows name, format badge, latency, on/off, bypass, an Edit button for the GUI and a disclosure for the generic panel; broken and missing plugins show as `controls.Banner` notices.

**Acceptance.** A CLAP gain plugin (the `clack` example) and an LV2 gain plugin (`eg-amp` from the LV2 book) host with bit-exact output against the plugin run standalone. A deliberately crashing test plugin takes down only its host process; playback continues with the insert bypassed and a notice. 16 plugin instances on 16 tracks at 256-sample blocks play on the test machine with no misses over an hour. State round-trips through project save and reopen. Everything drives from `plugins_check.py`.

**Differences in what is built** (step 10). Plugins run in the chains in the reader thread, not in the audio callback, so the 80%-of-a-block deadline, the shared-memory ring and offline demotion are not needed. The host is one process a plugin instance, served over a socket pair with frames of JSON requests and binary audio blocks, not protobuf. One host binary serves all three formats: the VST3 SDK is MIT since VST 3.8 (October 2025), so there is no separate GPLv3 binary. CLAP is hosted through `clap-sys` directly, LV2 through `livi` over the system's lilv, VST3 through the `vst3` crate. The catalog is `plugins.json` beside the engine's settings. A plugin's editor is embedded in an X11 dialog the host owns, transient for the shell's main window. Sidechain inputs (`SetInsertSidechain`), instruments, the plugin's own presets browsed and surround plugins are not built.

## API summary

Every new command and query, by section. Each goes in `proto/editbrain/v1/control.proto` with a doc comment, so the generated reference and the undocumented-command check cover it. Session commands (Begin/Update/Commit/Cancel) follow the drag session's shape: one open session per client, Commit writes one `Change`.
| Section | Commands | Queries |
|---|---|---|
| Mattes | `SetMatteStack`, `AddMatteSource`, `RemoveMatteSource`, `MoveMatteSource`, `SetMatteSource`, `RenderMatte` | `GetMatte`; `ReadPixels` gains a matte flag; `SetViewer` gains `show` |
| Keying | `PickKeyColour`, `SetReferenceFrame` | (through `GetMatte`) |
| Masking | `BeginMaskEdit`, `UpdateMaskEdit`, `CommitMaskEdit`, `CancelMaskEdit`; `SetCorrection` gains `inside`/`outside` | (through `GetMatte`) |
| Automatic masking | AddMatteSource(kind: auto), SegmentAt, StartPass(kind: segment), FreezeMatteSource | (through GetMatte); PassState on the state stream |
| Stabilization | `StartPass(kind: stabilize)`, `SetStabilize`, `BakeStabilize` | `GetStabilize`; `PassState` on the state stream |
| Painting | `BeginStroke`, `UpdateStroke`, `CommitStroke`, `CancelStroke`, `SetStroke`, `RemoveStroke`, `MoveStroke`, `SetPaint`, `BakePaint` | `GetPaint` |
| Captions | `AddTrack(kind: caption)`, `MakeCaptions`, `AddCaption`, `SetCaption`, `SplitCaption`, `JoinCaptions`, `SetCaptionStyle`, `ImportCaptions`, `ExportCaptions`; render presets gain `captions` | `GetCaptions`, `GetCaptionStyles` |
| Audio architecture | `AddInsert`, `RemoveInsert`, `MoveInsert`, `SetInsert`, `SetInsertState`, `AddBus`, `RemoveBus`, `SetBus`, `SetRoute`, `SetFader`, `SetPanner`, `BeginAutomation`, `UpdateAutomation`, `CommitAutomation`, `CancelAutomation`, `StoreChainSnapshot`, `RecallChainSnapshot` | `GetInserts`, `GetBuses`, `GetEffectKinds`, `GetLatency`; `GetMeters` extends to every node |
| Native EQ and NR | `LearnNoise`, `SetChainPreset` | `GetEqResponse`, `GetChainPresets`; `Spectrum` on the state stream |
| Plugins | `ScanPlugins`, `OpenPluginEditor`, `ClosePluginEditor`, `ReloadInsert`, `SetInsertSidechain` | `GetPlugins`, `GetInsertState` |

Existing commands that widen: `Trim`, `Slip`, `Slide`, `Move`, `Lift`, `Cut` work on caption items; `SetMix` is kept for compatibility and maps onto `SetFader` and `SetPanner`.

## Build order and acceptance checks

The steps, in order of dependency and payoff. Code that cites "step N" of this page means these numbers. Each step is gated by its check in `scripts/all_checks.sh` and by the API reference check passing with the new commands documented.

1. **Audio effects architecture** (inserts, buses, graph, latency compensation, automation). Everything audio hangs off it. Gate: `audio_graph_check.py` (latency compensation, click-free graph swap during playback, bus routing).
2. **Native EQ and noise reduction** with their panels. Gate: `eq_check.py`, `denoise_check.py`.
3. **Captions and subtitles.** Independent of the picture work, high value for the social and master deliveries Phase 2 names. Gate: `captions_check.py`.
4. **Matte pipeline** with the existing shapes moved in, the viewer's matte display and the CPU reference. Gate: `matte_check.py` (CPU/GPU match).
5. **Masking** (splines, the edit session, tracking hook field, correction inside/outside). Gate: `mask_check.py`.
6. **Automatic masking** (SAM 2 `as a segment pass kind in its own venv, prompts and propagation). Needs the matte stack; the AI policy and the FFV1 matte element already exist`. Gate: `automask_check.py`.
7. **Keying** (three keyers, refinement, despill). Gate: `key_check.py` on the synthetic green screen.
8. **Painting.** Needs the matte stack and the color stage. Gate: `paint_check.py`.
9. **Stabilization**, `a stabilize pass kind writing a track.plane. Last, because it is the smallest step once the matte and Transform work above has settled`. Gate: `stabilize_check.py`.
10. **Plugins**: CLAP, then LV2, then VST3 (designed in a GPLv3 host binary; built in the one host). Gate: `plugins_check.py`.

Each step adds its synthetic media to `scripts/test_media.sh` (green-screen clip, shaky clip, noisy speech), its commands to the API reference, its help pages to `docs/help/`, its dependencies to `docs/dependencies.md`, and its shell additions pass `python/style_check.py`.

## License register for new dependencies

The dependencies the design named. `docs/dependencies.md` is the record of what is used. Only OSI-approved permissive licenses enter the engine; the design isolated the one GPLv3 item in its own binary.
| Dependency | For | License | Note |
|---|---|---|---|
| `lyon` | Spline flattening and triangulation (masks) | MIT OR Apache-2.0 | Pure Rust |
| `rmp-serde` | Stroke sidecar files (painting) | MIT | Pure Rust |
| `clack`, `clap-sys` | CLAP hosting | MIT | Pure Rust bindings to the MIT CLAP headers |
| `lv2` (crate), lilv optional | LV2 hosting | ISC | Pure Rust; lilv (ISC) only if the crate's discovery falls short |
| `vst3-sys` + VST3 SDK | VST3 hosting | GPLv3 (or Steinberg proprietary) | Only in `editbrain-plughost-vst3`, a separate GPLv3 binary. Not linked into the engine. |
| `realfft` / `rustfft` | Spectrum analyzer | MIT OR Apache-2.0 | `audio-dsp` has an FFT already; use it if adequate |
| Noto fonts (already in `crates/titler/fonts`) | Caption rendering | OFL 1.1 | No addition |
| FFmpeg `eia_608` / `mov_text` | Embedded 608 captions | LGPL-2.1 (as FFmpeg is used today) | No new linkage |
| SAM 2 (code and checkpoints) | Automatic masking | Apache-2.0 | Runs as a pass kind in its own venv, as the learned tracker (BootsTAPIR) does; PyTorch; weights downloaded on first use, not bundled |

SAM 2 is the one model this spec introduces; it goes through the AI policy (none, local, services). A learned noise reducer, if added later, follows the same route.

What is used differs from this table in five rows. `lyon` is not used (step 5). CLAP is hosted through `clap-sys` alone, without `clack`. LV2 is hosted through `livi` and the system's lilv (MIT; lilv ISC), not the `lv2` crate. VST3 is hosted through the `vst3` crate (MIT OR Apache-2.0; the SDK is MIT since VST 3.8), in the same host binary as the others, so nothing GPLv3 is built. The spectrum uses the FFT `audio-dsp` already has. `x11rb` (MIT OR Apache-2.0) was added for plugin windows.

## How the steps are built

The sections from here say how each step of the build order is built, what it is checked by, and where it leaves the design above.


## Step 1: the audio effects architecture

**Part 1, inserts on items and tracks:**

- **Where the effects run.** The engine reads sound ahead of the audio callback (up to a
  second) in its reader thread, a stretch of timeline samples at a time, and renders read
  it the same way. Clip and track inserts run there (crates/audio/src/graph.rs), so a
  render is what playback plays, to the sample. An effect's state carries from one read to
  the next while they follow on; a read that jumps (a seek, a scrub, a loop's start)
  starts the chain again with 0.25 s of the sound before it fed through first. Any change
  to what plays (an insert's setting with the rest) starts the sound again from the
  playhead, as every edit already did, so a change is heard at once.
- **Latency costs nothing here.** A chain is fed its latency's worth ahead of what it
  gives back, so its output lines up with the timeline: a click through the noise reducer
  (2048 samples) comes out where it went in. GetLatency reports each chain's latency and a
  total held back of 0. Bus and master inserts (part 2) are made up the same way.
- **The effects** are audio-dsp's registry (49 of them) behind its existing `AudioEffect`
  trait, which already has `latency()` and `response_db()`: the design's new `Effect` trait
  was not needed.
- **Kept** as `editbrain.audio_fx` on the item or track: a list of {id, kind, on, params},
  each insert with an id of its own ("fx1") so a move keeps its keyframes, which are
  "insert.<id>.<setting>" in the owner's editbrain.keys (the spec's insert.<n>.<param>,
  by id rather than place). On an item they are in its clip's time, as its level keys
  are; on a track, the sequence's.
- **Clip inserts** run on each of an item's channels as a mono signal, in its clip's time,
  before its level and fades.
- **Track inserts**: the track's lanes (each mono at its gain and pan, its own and its
  channel role's as before, the track's pan included) are mixed into the track's layout
  (stereo for now), through the chain, then the track's level keys; each channel plays
  as a lane of its own, hard to its side, at the track's fader. So a track's pan is before
  its inserts (as it always applied to items) and its fader after.
- **Layouts** (mono, stereo, 5.1, 7.1) are carried by the graph from the start (editbrain
  will support 5.1): a mono signal goes into a layout by its pan, or
  by its channel role where the layout has that channel (a 5.1 clip's center into the
  center). Tracks and the output are stereo for now.
- **Commands**: AddInsert, RemoveInsert, MoveInsert, SetInsert; queries GetInserts,
  GetEffectKinds, GetLatency. Checked by audio_graph_check and the audio crate's tests.

**Part 2, buses:**

- **Where they run: ahead, not in the callback.** The spec puts buses and bus inserts in
  the audio callback. The mixer moves faders as edits, and every edit starts the sound
  again from the playhead (about 20 ms to hear it), so running the whole graph where the
  sound is read gives up nothing in response, and gains three things: bus and master
  latency is made up by reading ahead like the rest (nothing holds the picture back), a
  render is what plays by construction, and an effect (a plugin too) has the reader's
  second of headroom rather than 80% of a 5 ms block. The callback is unchanged: it
  plays the master's channels as lanes hard to their sides.
- **Kept on the sequence**: `editbrain.buses` (up to 15 {id, name, layout, gain, mute,
  solo, fx}) and `editbrain.master` ({layout, gain, fx}); a track's bus is its
  `editbrain.bus` (none: the master). A sequence with none of these plays exactly as
  before, its tracks' lanes straight to the mixer.
- **The graph** (audio::graph::MixGraph): each track's lanes at their gains into their
  bus's layout; each bus through its inserts and fader, converted into the master's
  layout; the master through its inserts and fader into the output's (stereo: a 5.1 or
  7.1 master is folded down, center and surrounds at -3 dB into their side, the LFE left
  out). A soloed bus leaves out the other buses and the tracks fed straight to the master.
- **Meters**: the graph logs each track's and bus's level by timeline sample as it reads;
  GetMeters reports those at the samples played since it was last asked (Meters gains
  `buses`), so the meters are what is heard, not what was read ahead.
- **Commands**: AddBus, RemoveBus (its tracks back to the master), SetBus, SetRoute,
  SetFader, SetPanner; the insert commands take `bus` with the sequence as target ("master"
  or a bus's id); GetBuses; GetLatency lists the buses' too, total still 0.
- **Not built**: keyframes on a bus's fader and inserts (they belong with engine-side
  automation), a surround panner, a 5.1 output device.

**Part 3, changes while playing and snapshots:**

- **Click-free changes.** When what plays changes while it plays (any edit, an insert's
  setting), the transport starts the sound again from the playhead; the callback now
  crossfades the sound it was playing into the new over 5 ms (crates/audio/src/engine.rs,
  XFADE), where before it switched at once. Scrubs, loops, stops and starts switch as
  before. Checked by recording the speakers (PipeWire's monitor of the default output)
  while an insert's gain moves 12 dB six times: no bend in it larger than a tone's own.
- **A/B snapshots**: StoreChainSnapshot keeps a chain in slot a or b (with its owner:
  `editbrain.audio_fx_snapshots` on an item or track, `editbrain.bus_snapshots` on the
  sequence by bus id), RecallChainSnapshot puts it back; insert ids are kept, so their
  keyframes still apply.
- **Automation is one command.** Writing a track's level, pan and place while playing is
  the engine's (`RecordAutomation`: Off, Read, Touch, Latch, Write, with reduction and
  punch-in; [audio-engine.md](audio-engine.md), Automation), in place of the design's
  four sessions (Begin/Update/Commit/Cancel Automation). Automation of bus faders and
  insert settings is not built. SetInsertState came with plugins (step 10),
  whose state it carries.

## Step 2: native EQ and noise reduction, the engine

- **The EQ** is audio-dsp's ParametricEq (8 bands, RBJ cookbook biquads) as an insert.
  GetEqResponse gives its curve (256 log-spaced points by default) from the effect's own
  `response_db`; eq_check holds every band type to the cookbook worked out apart, within
  0.1 dB (they agree exactly), a +6 dB band to +6.00 dB as heard, and a band's gain
  keyframed 12 dB over two seconds to THD+N -85.6 dB (no zipper).
- **The noise reducer** (DeNoise) gained a learned floor and a residual listen, and two
  fixes. `mode` (Tracked, Learned): LearnNoise measures room tone's mean power per bin over
  a stretch of what its chain takes in (an item's sound, or a track's lanes) and keeps it
  with the insert (`state`, hex: AudioEffect gained `state`/`set_state`, which plugins use
  too). `listen` (Output, Removed) plays what is taken away. Fixes: its on/off gate
  became spectral subtraction (a bin turned down by how far it is above the noise, no
  further than the reduction), where noise flickering over the threshold kept opening the
  gate; and its tracked floor's bias was measured against room tone and corrected (2.5 left
  it at 0.78 of the noise; now 3.2, unit-tested).
- **Against the design's acceptance** (SNR 10 dB better at reduction 12 dB): an ideal reducer
  told the clean speech makes +9.9 dB on the check's material at a 12 dB cap, so that
  figure is the ceiling, not a target. denoise_check measures instead what it was after:
  learned, the noise between syllables -10.3 dB, the speech within 0.8 dB, +6.6 dB overall;
  tracked, -8.7 dB, within 1.0 dB, +5.5 dB; what is removed correlates 0.89 with the noise
  and 0.27 with the speech.
- **Chain presets**: GetChainPresets lists those shipped (Dialogue clean-up: declick,
  dehum, denoise, EQ with its high-pass at 80 Hz; Hum and hiss; Voice for broadcast) and
  the user's (audio_chains beside the engine's settings, named by the file-name rule);
  SetChainPreset keeps a chain as one or removes one; ApplyChainPreset puts one on a chain.

## Steps 1 and 2, the shell

- **The Mixer**: each strip's inserts under its name (the track's in Tracks, the clip's at
  the playhead in Clips), a button each, lit when on, short names; a click opens its
  settings, a right-click its menu (on, move up or down, compare A and B, save the chain
  as a preset, remove); **+ Insert** gives the chain presets, then the effects by kind.
  The bus a track feeds at the foot of its strip (→ Master, → Bus 1). **Add bus** in a
  bar under the header, with the inserts' latency made up; bus strips after the tracks'
  (layout, inserts, M and S, fader, meter from GetMeters' buses, what feeds it); the
  master strip has inserts, a fader, the meters and loudness. A bus's fader drag is one
  undo step.
- **The Inspector**: an Inserts section after Speed, with one sound clip chosen: a row
  each (on switch, name, latency, Edit) and + Add insert.
- **Three panels** (kinds/insert_panels.py), opened by Edit on an insert and listed in
  Window ▸ Other panels: **EQ** (the curve from GetEqResponse over GetSpectrum's input and
  output as it plays, the bands' handles dragged across for frequency and up and down for
  gain, the wheel for Q; each band's switch, type, frequency, gain and Q below; Output);
  **Noise Reduction** (Reduction, Threshold, Smoothing; Noise floor Tracked or Learned and
  Learn from the marks; Listen to Output or What's removed; the spectrum in and out);
  **Insert settings** for every other effect (a row for each setting). A drag is SetInsert
  calls in one preview transaction, one undo step.
- **GetSpectrum**: each chain keeps a tap of what it took in and gave out (its last few
  seconds, by timeline sample); the query reads a 4096-point spectrum at the playhead.
- Not built: the learned floor drawn on the Noise Reduction panel's spectrum, and
  engine-side automation of bus faders and insert settings. Typing to search Add insert
  came with plugins (step 10). Checked by audio_inserts_shell_check.

## Step 3: captions in the engine

- **The model**: TrackKind gains Caption (labels C1, C2), Source gains Caption {text,
  speaker, style, sound}; a cue's place, when moved from its style's, is its item's
  `editbrain.position`, its italics `editbrain.italic`. Captions only on caption tracks and
  nothing else there; no source time. Caption tracks are left out of what plays (burned in
  on output, part 4) and out of edit interchange (they go out as caption files). A ripple
  edit moves them as it moves clips (checked: a second spliced in at the start moves every
  cue a second).
- **Cues from the transcript** (interchange::captions::make, MakeCaptions): a cue ends at a
  sentence's end when one falls past halfway, at a speaker change, a pause (0.6 s) or a
  picture edit, and before it would break the lines (2), characters (42), seconds (1 to 6)
  or reading speed (20 cps); two lines balanced, a break at punctuation preferred; a
  speaker change said by a dash (or the name, or nothing). What can't keep to them is
  reported.
- **Editing**: AddCaption, SetCaption, SplitCaption (words shared by time), JoinCaptions;
  each one undo step (Editing::caption_edit). Styles are the project's settings
  (SetCaptionStyle; a default always there).
- **Files**: SRT, WebVTT (positions, voices, italics), SBV and SCC (CEA-608 pop-on, 29.97
  drop-frame, each caption loaded off screen and shown by End of Caption on the cue's
  first frame, cleared by Erase Displayed Memory; 32 columns and 4 rows kept, re-broken
  and reported) read and written, TTML/IMSC1 written. SRT and SCC go round byte for byte
  (SCC's timecode to the nearest 29.97 frame, so a cue snapped to a 23.976 sequence comes
  back where it was). A cue too early in the timeline to be loaded before 0 is shown a
  little late in SCC, as it must be.
- **Broadcast standards**: captions conform to broadcast standards. A caption track has
  a standard, `editbrain.caption_standard` - US broadcast
  (FCC caption quality, CEA-608: 32 characters, 2 lines, 20 a second, 1 to 6 s), UK
  broadcast (Ofcom: 37 characters, 180 words a minute, 1 to 7 s) or streaming (42
  characters, 20 a second, 5/6 to 7 s); each with two frames between cues, starts and ends
  within 12 frames of a shot change put on it (an end two frames before), and the
  title-safe area (10% each edge). MakeCaptions builds to the track's (US broadcast by
  default) and conforms what it makes; ConformCaptions conforms a track (lines re-broken,
  never ending on an article, short preposition or conjunction, nor a title split from its
  name; a cue too long for two lines split, its time laid out by what each part needs to
  be read; short cues held into the space after them; gaps opened). A shot change ends a
  cue unless that would leave it too short to read: reading comes first, and the cue over
  it is reported. GetCaptions warns of whatever each cue breaks. The style says only how
  captions look; how they read is the standard's. The values are the guidance as commonly
  applied; a broadcaster's own deliverables spec may tighten them (MakeCaptions'
  rules_json can).
- **Burn-in and embedding** (part 4): a caption track is one drawn layer over the picture
  tracks below it (caption_draw: each cue a piece of a whole-frame clip, drawn by the
  titler as a one-layer title in its style, so frames between cues cost nothing). The
  monitors show it unless muted; a render leaves caption tracks out unless Render's
  `captions` is "burn:<track>" (drawn on) or "embed:<track>" (an SCC beside the file,
  timed from the render's first frame). 608 inside the file is not built (it waits for an
  encoder that writes it); the sidecar SCC is what broadcast delivery takes. The check compares a
  burned render with one without: caption text at the foot, nothing above.
- Checked by captions_check and interchange's caption tests. A still drawn as output draws
  (ExportFrames, lossless PNG) matches the record monitor's caption pixels exactly (the
  design's 1/255); stills leave a muted caption track out, as the monitor does.

## Step 3, the shell

Five choices shape it: caption cues a meaning color of their own (`clip_caption`, a muted teal); a
caption track above the picture tracks, one line, its header lock and M (M hides it on the
monitors); the standard the track's, chosen in the panel's footer, Conform the banner's
primary; Styles a dialog from the footer's Style chooser, the Inspector showing a cue's
style and place; split, join and nudge new actions, unbound.

- **The Captions panel** (kinds/captions.py): rows of in over out, duration, characters a
  second, text; the chosen cue opened in place (text typed, Ctrl+Enter or leaving keeps
  it, Esc puts it back; speaker; Sound; Italic; longest line against the standard's; what
  it breaks); the banner (how many cues break the standard, Show them, Conform); the bar
  (Make…, Add, Split, Join, Import…, Export…); the footer (standard, style, counts); the
  header (which caption track and its language; All or Warnings).
- **Actions** (captions_ui.py): captions.make (the Make captions dialog), new_track, add,
  edit_text, split, join, remove, in_earlier/in_later/out_earlier/out_later, set,
  conform, standard, track_style, language, import, export (the Export captions dialog),
  styles (the Caption styles dialog), window.captions; Sequence ▸ Captions has them.
- **The timeline**: caption tracks ordered above the picture, 26 px, their cues' text on
  them, a cue breaking its standard outlined in warn; lanes, drops and patches keep sound
  and picture apart from caption tracks (the audit of `kind != "Video"`).
- **The record monitor**: the chosen cue dragged to a new place (title-safe shown
  meanwhile), one undo step. **The Inspector**: a Caption section (style; place in %).
- **The Output panel**: Captions None / Burn in / Beside it and which track; output.render
  takes captions and caption_track.
- **The engine**: a caption's source time is always 0 (Item::source_at), so trims and
  cuts of cues keep to the model; caption layers are drawn over every picture track.
- Checked by captions_shell_check (panel, timeline, editor, split/join/nudge, drag on the
  monitor, Inspector, Conform, standard, export, dialogs, styles, Output, remove), with
  help, panel_lifecycle (narrows to 400 px), style and the shell checks.

## The monitor and output's pictures

The captions check showed a still and the record monitor a mean of 34 codes apart under
the captions, on the shell check's camera file. The cause is not proxies: the monitor
shows the original, and output never uses proxies. That clip's grain puts 97% of its pixels' colors outside 0 to 1 (-248 to 522
codes); the monitor's canvas keeps them as floats, a file clips them. Against FFmpeg's own
decode made R'G'B' by BT.709, the monitor is right to 0.03 codes. Compared clipped, the
still was within 1.37 codes: FFmpeg's 10 to 8 bit conversion truncates (up to 1.25), so
the engine makes 8-bit stills itself, rounded (output::rgb24_of_gbrp10); within 0.62
with that. output_match_check holds both.

## Step 4: the matte pipeline

- **The stack** (media::matte): up to 8 sources, each a rectangle or ellipse on the
  picture (moving with it, after its Transform) or a track matte (a picture track of the
  sequence, read on the canvas; one a stack), with a combine (intersect, union, subtract,
  replace), invert, feather (sequence pixels; a shape's) and opacity. It starts keeping
  all; each source takes it its opacity's share of the way to what its combine makes.
  `MatteStack::cover` is the CPU reference. Keys, splines, paint, rendered mattes and
  automatic masks are the kinds steps 5 to 8 add.
- **Kept** as the item's `editbrain.matte` property, {"sources": [...]}, read into the
  typed stack when the item is built to play; keyframes "matte.<id>.center", ".size",
  ".feather", ".opacity" in the item's source time. An item's one mask (SetCompositing's
  mask_*) plays as a stack of one, and goes into its stack as its first source when the
  stack is set or a source added (the mask settings cleared, one undo step).
- **On the GPU**: the stack is in the layer's uniform (a header and three vec4s a
  source), evaluated per pixel in layer.wgsl where the mask was (stack_cover): shapes
  analytically, the track source reading the track matte's picture (the blend pipeline
  binds it; a stack with no track source never touches it). An item with no stack of its
  own keeps the track matte's path as it was (picture, shadow and border), so nothing
  that played before plays differently. The shapes and the track need no matte texture;
  the sources that need one (drawn shapes, keys, paint, matte pictures) are layers of the
  shape texture (steps 5 to 8), not the design's R8 texture.
- **The matte view**: SetMatteView (a command of its own: SetViewer is about windows)
  shows the layer of an item's track as its matte (black and white over the canvas) or
  its matte over it (what it doesn't keep tinted red 50%), on the monitor only
  (LayerSpec.show, set by the controller on the monitor's program; never on a render's
  or a still's). ReadPixels with `matte_item` reads it.
- **Commands**: SetMatteStack, AddMatteSource, RemoveMatteSource, MoveMatteSource,
  SetMatteSource, SetMatteView; GetMatte. RenderMatte is not built: an item render's
  alpha element is its shape sources' matte already, and freezing an expensive key is
  what RenderMatte is for.
- **Checked**: the compositor's own test holds the GPU to the reference within 1e-4 in
  full float (every combine, invert, feather, opacity, eight sources, a track source in
  its place, both views); matte_check holds the engine to it on the monitor (within its
  half-float working space's step), a track source by V2's luma, keyframes, the one mask
  taken in, the views, a still unaffected by them, refusals and undo.


## Step 5: masking

- **Shapes** (media::matte): rectangles and ellipses turn (rotation, degrees clockwise)
  and a rectangle's corners round (roundness, pixels); splines (closed cubic beziers) and
  polygons of 3 to 256 points, each point with its handles, a feather offset of its own
  and smooth or corner, scaled across and down and turned about the shape's center. Every
  shape's edge fades `feather_inner` pixels inside it and `feather_outer` outside ("feather"
  sets both halves); under a pixel between them they are widened to one, the edge's
  anti-aliasing. Step 4's ".feather" key became ".feather_inner"/".feather_outer".
- **A drawn shape's points** live in a registry by content (`media::matte::shapes`, the
  least lately used dropped past 4096), the source holding the id, so a source stays a
  small Copy value playback and the compositor pass around. A "points" keyframe holds the
  whole shape, 7 numbers a point (timeline::keys::max_parts lets a shape key have up to
  256 × 7); the count is the same in every key.
- **On the GPU** (compositor/shapes.rs, shapes.wgsl): each drawn shape is flattened on
  the CPU to straight pieces no more than 0.25 px off the curve and drawn into a layer of
  the layer's own half-float shape texture, covering the placed picture a texel a canvas
  pixel: its winding from a fan of triangles off the first corner (each adding its turn's
  sign: non-zero fill, so a shape crossing itself keeps both loops), and each piece's
  feathered edge as a band keeping the most an outside piece covers and the most an inside
  one takes away. The layer shader reads it where the stack names the shape. `lyon` was
  not needed: flattening a cubic is a dozen lines and the fan needs no triangulation, so
  no new dependency. Drawn again only when its outline or placement changes. Speed: a
  12-point spline moving every frame costs 0.37 ms a frame more at 1080p (the design asks
  under 0.5).
- **The edit session**: BeginMaskEdit, UpdateMaskEdit (gestures: add_point into the
  nearest edge within 12 px, else after the last, held to pull handles out; move_point,
  move_handle with a smooth point's other handle kept in line, drag_edge, move_whole,
  rotate, scale, resize, set_feather (a point's or the shape's inner/outer), roundness,
  toggle_smooth, remove_point), CommitMaskEdit (one undo step), CancelMaskEdit. The shell
  sends the pointer's place on the monitor's canvas; the engine takes back the item's
  Transform and any track it follows, works out the shape, plays it through a preview
  transaction (no undo step a move) and draws its outline, feather edges, points and
  handles over the monitor. SetMaskEditing shows them without a session, and its onion
  skin the outline at the keys either side. Keyframes follow the keyframe mode: auto_key
  keys what changed at the playhead's time in the item's clip; otherwise a keyed setting's
  whole curve moves by the change. A point put into (or taken from) a keyed shape goes into
  (or from) every key, at the same place along its edge.
- **Following a track**: a shape's "follows" names a point or plane track on the item's
  clip (checked when kept) and "follow_frame" the file frame it sits on as drawn (else
  the track's first). A point track moves it; a plane track corner-pins its points and
  their handles' ends by the plane's homography since (a rectangle's or ellipse's center
  only); past the track's ends the nearest sample holds. Worked out each frame in playback,
  so the shape's own keys ride on top.
- **A correction kept to a window**: an item's correction gains "inside" (one of its shape
  sources) and "outside" (other controls, no look of their own). The compositor mixes the
  two grades by the window's value at each pixel. The source named is the window only: it
  no longer cuts the picture (otherwise a power window would also matte the shot out,
  which is not what grading inside a shape means). A track's correction has none.
- **Commands**: AddMatteSource/SetMatteStack/SetMatteSource with kinds spline and
  polygon; BeginMaskEdit, UpdateMaskEdit, CommitMaskEdit, CancelMaskEdit; SetMaskEditing;
  SetCorrection's inside and outside.
- **Checked**: compositor tests (drawn shapes within 0.002 of the reference, a window's
  grades, the speed); mask_check (in the suite): drawn shapes within the design's bounds
  (0.16/255 on the edge), drawing by session the shape the pointer made in one undo step,
  each gesture, auto_key and whole-curve keyframes, a point added to every key, following
  a point track, a window's grades on the camera clip, refusals.
- **The shell**:
  the mask tools (Select, Add point, Pen, Rectangle, Ellipse, Feather), Auto-key, Onion
  and the matte view (Picture, Matte, Over) in the record monitor's header while a mask is
  chosen (masking.py; the window's strip down the left holds panels, so there is no
  separate tool strip on the monitor); the Inspector's Mask section the stack, a row a
  source with its combine, invert and opacity, the chosen one's settings and keyframe
  controls under it, Add ▾ and Follows (kinds/mask_stack.py); the Color panel's Window
  row with Inside/Outside and Isolate (an adjustment layer over the item, an ellipse its
  mask: the engine's Isolate, one command). The shell finds what the pointer is over from where the engine says the mask is
  drawn (each reply's "drawn"), and two gestures were added for it: "box" (a rectangle or
  ellipse dragged out) and "feather" (the pointer's distance from the edge). Help:
  task/masks. mask_shell_check drives it through the mouse on the picture and holds the
  shell's drawing to the matte of the same gestures sent to the engine from the check.

## Step 6: automatic masking in the engine

- **The model**: SAM 2.1 (Meta, Apache-2.0) in its own venv, ~/.local/share/editbrain/segment
  (scripts/segment_setup.sh: PyTorch 2.6 shared by uv with the learned tracker's, sam2 at
  commit 2b90b9f without its optional CUDA extension, the small and base-plus weights
  checked by sha256). python/segment_worker.py runs it two ways: as a pass ("segment",
  the pass worker protocol: JSON in, a line a frame out) and as a small server for the
  quick look at one frame (started at the first click, stopped after three idle minutes or
  when its project is closed; the same frame clicked again answered from what it saw of it
  last). It reads the clip's frames itself, on as asked (none written out first), in half
  floats on the card. Measured
  on the 2080 Ti: 11 to 14 frames a second over a 640 by 360 shot with the small model,
  its start (about 3 s) included; 1 GB of the card.
- **Two new source kinds** in media::matte: `Auto` (an automatic mask) and `Media` (a
  rendered matte: what Freeze makes). Both are a gray picture a frame over the item's
  picture, kept in a registry (`images`) as a recipe the source holds the id of: the frames
  it is made from (its own and, steadied, its neighbors' with their weights) and its
  refinement, made into its picture only when drawn (the files read once and kept a
  while). The compositor draws it into its layer of the shape texture the drawn shapes
  use, read between its pixels' centers as the CPU reference reads it, so the layer shader
  needed nothing new; the compositor's test holds the GPU to the reference within 2e-3 (a
  soft disc at another size than the picture, steadied, grown, softened, a gamma; a hard
  square shrunk; with shapes in the same stack). A frame with no matte made yet takes no
  part in the stack.
- **Kept beside the stack**, in the item's `editbrain.matte_pictures` (a source's entry by
  its id; the stack's own JSON unchanged): its clicks a frame (the clip file's frames, as
  a tracker's samples, so a trim keeps them), its runs (each propagation's frames and the
  folder its mattes are in), its refinement (grow or shrink and soften in the picture's
  own pixels, gamma, steady 0 to 100), and a rendered matte's file. Every change to them
  is one undo step with the stack's. The mattes are gray PNGs, a file a frame, in the
  `mattes` folder of the library that holds the clip's media (beside its media, proxies
  and thumbnails: they are needed later, so they are the library's, not the render
  cache's, and nothing cleans them away; the library's ABOUT file says so). A folder a click's quick look and a folder a run, each named by what made
  it (clip, clicks, frames, model): undo finds the old ones again, the same run asked twice
  finds its frames made, and a later run over the same frames leaves the earlier one's. At
  a frame the newest click or run with a matte there wins. Frozen, the frames go into one
  FFV1 gray file in `mattes/frozen`, read back with the alpha element's decoder. Not
  built: RenderMatte (handing one to a compositor). Not tried: the Project media tab's moving and
  gathering of a library with a mattes folder in it.
- **The flow**: `AddMatteSource` with kind `auto`; `SegmentAt(item, source, frame, clicks)`
  replaces that frame's clicks (one undo step) and asks the quick-look server for its
  matte (in the background; GetMatte's `pending` lists it until made, and what plays is
  built again when it comes). `StartPass` with kind `segment` and params {item, source,
  seed (the newest clicked frame unless given), model, memory_gb} follows the object from
  the seed both ways, as far as the clicks either side (each its own) inside the range
  asked; the model sees those clicked frames too. Its frames count in Status as a
  tracker's do and it is held while a monitor plays; when it ends (or is stopped) its run
  goes into the source as one undo step. So a correction at frame 120 between clicks at 0
  and 200 re-runs 1 to 199 only. `SetMatteSource` takes `grow`, `soften`, `gamma`,
  `steady` and `clear_clicks` for an automatic mask. `FreezeMatteSource` writes its frames
  as they play (refined) to the file on a thread of its own, then makes it a `media`
  source reading it, one undo step. GetMatte gives each such source's clicks, runs,
  refinement, the frames done (as spans), those pending, its pass, whether it is being
  frozen; and the models' speeds here (a guess until a pass has been timed), whether the
  AI policy allows them, and the last problem.
- **The AI policy**: under "none" SegmentAt, a segment pass and adding an automatic mask
  are refused, saying so; an automatic mask plays nothing (it takes no part) and a frozen
  one still plays. Changing the policy builds what plays again.
- **A correction window**: SetCorrection takes an automatic mask as its `inside` window
  (the design's "grade one person"), drawn through the same layer as a drawn shape's window;
  not yet checked on its own. The mask session refuses one (it is a made matte, not a drawn
  shape).
- **Speed changes**: the stack is read at the nearest file frame (blending the two
  neighbors under blend or flow, as the design asks, is not built).
- **Checked**: automask_check.py (in the suite, after mask_shell), on the synthetic
  green-screen clip (scripts/greenscreen_media.sh, a disc of known alpha moving over a
  noisy green field, in test_media.sh as part `greenscreen`): one click at frame 0, its
  quick look 99.8% of pixels within 2/255 of the known alpha; followed over 240 frames, every
  frame 99.8% within 2/255 (the design asks 98%), the largest IoU drop between neighbors
  0.002 (5% allowed); the correction at 120 re-running 1 to 199 and leaving 200 on as they
  were; grow, soften, steady and back; frozen in 0.4 s, its frames exactly as they played,
  undone in one step; under the policy none the refusals, nothing played, a frozen one
  playing; refusals of a click off the picture, following with no clicks, freezing with no
  mattes, a gamma of 0.

## Step 6, the shell

- **Auto mask**, the seventh mask tool on the record monitor (named so that it
  isn't read as the proxy choice's Auto): a click on the object asks SegmentAt for that
  frame's matte (a new automatic mask if the chosen source isn't one); Alt-click marks
  what isn't it; a click on a click takes it away. The engine draws the frame's clicks,
  green on the object and orange not, and says where the picture's corners are on the
  canvas, so the shell turns a click into shares of the picture without working out the
  Transform itself.
- **Propagate** beside the tools while Auto mask is chosen, with the range (Marks, Item,
  Shot), roughly how long (the model's frames a second here, from GetMatte) and, while it
  goes, how far it has got and Stop. The status is in the header beside Propagate, not on
  the picture or in the footer.
- **The timeline** draws a tick at each clicked frame on the item's top edge and a strip
  along its foot where it has mattes, filling as a propagation goes.
- **The Inspector**: where along the item it has frames (`SpanBar`, a new indicator in
  controls.py and the design guide), its clicked frames with Clear, Grow/shrink, Soften,
  Gamma, Steady (each tried as it is dragged, one undo step), Freeze to a matte; a frozen
  one says what it is. Under the AI setting None, a banner (Project settings…) and the
  tool dimmed with the reason as its tip.
- **Settings ▸ Generative AI**: Automatic masks' model (Small, Base plus), the card memory
  it may use (2, 4 or 8 GB), and which models are installed (Install… gives the setup
  command: a 3.5 GB download is asked for in a terminal).
- Menus: Picture ▸ Mask ▸ Tool ▸ Auto mask and ▸ Automatic mask (Propagate, Stop, the
  ranges, Clear, Freeze); help task/masks, Automatic masks.
- **Checked**: automask_shell_check.py (in the suite) through the mouse: a click on the
  disc gives its matte within 2/255 on 99.8% of pixels, the click drawn where made, Alt
  and take-away, Propagate over the item with the header counting, the timeline's tick and
  strip, the Inspector's 240 of 240, Grow typed, Freeze and undo, the AI-off banner and
  dimmed tool, the Settings rows.

## Step 7: keying in the engine

- **The keyers** (media::key), each a `key` source of the matte stack: **chroma**, the
  distance of a pixel's Rec. 709 Cb-Cr from the key color's as a share of the key's own
  strength, within the tolerance gone, past tolerance + softness kept, a straight ramp
  between; only pixels whose saturation (a share of the key's) and brightness are inside
  their windows can go. A distance, not the design's hue angle (the one change from the
  design): it moves in step with how much screen is mixed into a pixel,
  so an edge pixel that is a share of the subject keys to that share. **Luma**: a band of
  Rec. 709 luma (transparent as black), each edge ramped. **Difference**: against a clean
  plate, the R'G'B' distance over √3 or brightness alone. Then the black and white clip,
  and the refinement automatic masks have (grow or shrink, blur, gamma), in the
  picture's own pixels (a proxy's scaled).
- **On the GPU**: a key is passes after the item's effects, in the effects' textures:
  the pull, then the square's most or least across and down for the whole reaches either
  side of a fractional grow (blended), three box blurs, the gamma: the CPU reference's
  sums, held to it within 1/255 (the design's) by the compositor's test in every case
  (alone, refined, shrunk, luma clipped, difference, under a shape, despilled, after a
  blur and vignette). Drawn into the key's layer of the shape texture, so the layer
  shader reads it as any layered source. A key can't be a correction's window (it is
  pulled from the corrected picture).
- **Pulled before the despill**: keys read the picture after the effects up to the first
  despill (copied aside there), as a despilled screen is no longer the screen. Despill is
  an effect (media::effects::EffectKind::Despill: the screen's channel held to the
  average or the larger of the other two, by an amount); a chroma key added brings one of
  its color's strongest channel in the same undo step, taken off like any effect.
- **A key added with its screen found** (`AddKey`, small_edits.rs): a chroma key's color is set from the strongest green or blue (its chroma, as the keyer measures it) of eight 40-pixel boxes round the canvas's edges, read as the eyedropper reads; none that reads as a screen leaves the default color. `SetDespill` turns the item's despill on or off and changes its amount and method; with none, one is added for the key's color's strongest channel.
- **The eyedropper** (`PickKeyColour`): the average of a box of that same picture (before
  the key and the despill) on the active monitor, the box in canvas pixels turned into
  the picture's through its Transform; given a chroma key, its color set.
- **The clean plate** (`SetReferenceFrame`): the item's picture as the monitor shows it
  now, before the key, kept as a 16-bit PNG in the mattes folder of the library holding
  its media (`plates/`, beside automatic masks' mattes, and like them never cleaned
  up), its file frame kept with the key; playback loads it once. A picture, not the
  clip's frame decoded again, so it is compared after the same correction; taken again if
  the correction changes.
- **From the original, parked.** Both, and a matte read with `ReadPixels`' `originals`,
  wait for the layer's original first, whatever proxy auto holds it on: a color picked
  off an 8-bit proxy is a step or so off, and a plate taken from a half proxy would be
  kept at half size. Playing, they read what is shown.
- **Kept**: a key's settings in the stack's JSON ("keyer", "colour", "tolerance",
  "softness", "saturation", "brightness", "clip", "grow", "blur", "gamma", "compare",
  "plate_frame"); keyframes "matte.<id>.color/tolerance/softness/saturation/brightness/
  clip/grow/blur/gamma". Not built: keying another item (the design's `of`).
- **Test media**: scripts/greenscreen_media.sh makes key.mov too: 96 frames of 1080p
  DNxHR 444 as 10-bit RGB (so no chroma halving or matrix stands between the known alpha
  and the pixels), a flat skin-colored ellipse over a flat #00B140 field, its edge 2
  pixels soft.
- **Checked**: key_check.py (in the suite): the despill comes with a chroma key and goes
  with it in one undo; the eyedropper reads #00B140 (the picture before the despill) and
  sets the color; tuned to the subject, 99.95% of edge pixels within 1/255 of the known
  alpha at worst over four frames (99% asked); grow, blur and gamma; a garbage matte;
  a keyed tolerance; the luma band; a clean plate taken at frame 0 keeping, at 60, where
  the subject is or was; refusals. Five chroma keyed, despilled and refined 1080p layers
  play at 24 fps with no late or stale frame, the longest composite 9.7 ms (on a 2080 Ti).

## Step 7, the shell

- **The Keyer panel** (kinds/keyer.py; Window ▸ Other panels ▸ Keyer, Effects ▸ Keyer), on
  the item the Color panel would correct. With no key, the three to add. Then Chroma,
  Luma or Difference and On; the key color (Pick, a swatch, its R G B); the pull
  (Tolerance, Softness; Saturation, Brightness and Clip as paired sliders, a new
  `RangeSlider` in controls.py and the design guide); a difference key's clean plate (Use
  this frame) and Compare; Refine (Shrink/grow, Blur, Gamma); Spill (Despill, Average or
  Clamp, Amount); Add a garbage matte, Add a holdout; the matte view in its header. Each
  key setting has the Inspector's keyframe controls (matte.<id>.<setting>), labeled in
  keyframes.py. A drag is tried as it goes, one undo step.
- **Adding a chroma key** (keying.py) picks the screen's color by itself: the strongest
  green or blue of eight boxes round the picture's edges, read with PickKeyColour. The
  engine brings the despill.
- **The eyedropper**: Pick, then a click (5 by 5 of the picture) or a box dragged on the
  record monitor (drawn with the monitor's marks) sets the color; Esc, or Pick again,
  stops it. It is taken ahead of the mask tools; Esc is taken as the shortcut is looked
  for, so the mask tools stay.
- **The Inspector**: a key's row is "Chroma key 2" (or Luma, Difference), and its settings
  are a line saying what it does and Open in the Keyer; Add ▾ has the three keys. Despill
  shows in its Effects.
- **Help**: panel/keyer, and Keys in task/masks.
- **Checked**: key_shell_check.py (in the suite): no key said; Add a chroma key picks
  #00B140 by itself with a despill; the Keyer and the Inspector show it; Tolerance typed
  and Saturation's paired slider reach the engine; the eyedropper by a click and by a box
  through the mouse, Esc; Despill off; a garbage matte before the key with the mask tools
  shown; the view; a Tolerance keyframe from its button; Use this frame on a difference
  key.
- **Not built**: a keyframe button for the despill's amount in the Keyer (it is the
  effect's, keyed from the Inspector's Effects); a clean plate's thumbnail (its frame
  number is shown instead).

## Step 8: painting in the engine

- **Strokes** (media::paint): a polyline of points (shares of the picture, so a proxy switch
  keeps them, and the pen's pressure), a brush (size in the picture's pixels, hardness,
  opacity, spacing; pressure changes size, opacity, both or neither), stamped as round
  dabs along the line, the stroke's mask the most of them (no build-up). Seven tools on
  the picture as it was before the stroke: color; clone (an offset); smear (half the brush
  back along the stroke's way); blur (a Gaussian of a quarter of the brush, at most 20
  pixels); heal (clone with its low frequencies taken from where it lands, a Gaussian of a
  quarter of the brush: the design's mean-and-variance ring done as a difference of blurs,
  which the GPU does without per-stroke sums); matte (the painted matte towards white, or
  black); erase (the picture back towards unpainted, and the painted matte towards
  nothing). `render` is the CPU reference.
- **Where it runs**: after the item's correction, before its
  effects and keys, so paint fixes the footage (a marker painted off a screen keys clean).
  The design put it after the matte.
- **On the GPU**: strokes paint the picture the effects start from in place, each over the
  box it touches. Strokes one after another that don't touch what each other reads and
  writes are drawn as a group: one pass for their masks, one for each blur direction, one
  for their tools; their settings one buffer read at dynamic offsets, their stamps one
  buffer; the picture copied aside once a group; blurs by recurrence, taps in pairs. The
  compositor's test holds every tool, a mixed run and a painted matte to the CPU reference
  within 1/255, and 500 strokes (clones, heals, blurs, colors) on a 1080p frame take about
  3 ms over a plain frame (under 4 asked; on a 2080 Ti). The per-(frame, hash) mask cache
  the design suggested wasn't needed for that.
- **The painted matte** is a Paint source of the stack (one an item, added in the same
  undo step as its first matte stroke: intersect alone, union after other sources), drawn
  into its layer as a key's is.
- **Kept**: a stroke file a version beside the project, `<project> Paint/<item>-<hash>.strokes`
  (MessagePack, rmp-serde, MIT; the design's sidecar), named by what it holds, and the item's
  `editbrain.paint` {"file", "count", "next"}: an edit is one undo step, undo finds the old
  file. (Beside the project, not in the library.)
- **Frames**: a stroke is on the frame it was painted on (its clip time, so a trim keeps
  it), or the whole item; SetStroke's `extend_to` stretches its frames to reach any frame
  either way (this is how a stroke is lengthened in time), and from/to set
  them outright.
- **Following a tracker**: a stroke keeps the file frame it was painted
  on; following a point or plane track on the item's clip it moves as the track has moved
  since then (a plane corner-pins it), so it stays where painted, offset from what is
  tracked; its clone source moves with it.
- **Groups**: strokes grouped, named, hidden together, and the group can
  follow a track: each of its strokes that follows nothing of its own moves with it from
  the frame that stroke was painted on.
- **Commands**: BeginStroke, UpdateStroke (canvas pixels, turned into the picture's through
  its Transform), CommitStroke, CancelStroke (the stroke played as it is painted, on every
  interface); SetStroke, RemoveStroke, MoveStroke, SetPaint; SetStrokeGroup,
  RemoveStrokeGroup; GetPaint. Not built: BakePaint (rendering a heavy clean-up into a clip);
  cloning from another frame or another item; onion skin (the shell's).
- **Checked**: paint_check.py (in the suite): a color stroke through the session on its
  frame only, one undo step, its file beside the project; extended; on the whole item;
  clone copying the subject onto the screen exactly; the project saved, closed and opened
  again giving the same pixels from the file (the design's acceptance); a stroke following a
  point track and a group of two following it; the painted matte, erase, hidden, moved,
  removed; refusals; five layers of twenty held strokes at 24 fps without a late frame
  (longest composite 19.6 ms).

## Step 8, the shell

- **The paint tools** (painting.py), a mode of the record monitor as the mask tools are
  (Picture ▸ Paint, or Paint on the monitor in the Inspector): Color, Clone, Blur, Smear,
  Heal, Matte, Erase, Hold, the brush's size, Extend to here. A drag paints through the
  engine's stroke session (points sent at most 100 a second; a pen's pressure from Qt's
  tablet events); Shift or Hold for the whole item; Alt-click sets Clone's and Heal's
  source (a cross shows it; the offset is kept for the next strokes), picks Color's color,
  paints Matte black; Ctrl carries on the chosen stroke; [ and ] size, Shift+[ ] hardness;
  the brush drawn on the picture its size (GetPaint's canvas_per_pixel). The mask tools
  and the paint tools put each other away.
- **The Inspector's Paint section** (kinds/paint_section.py): the brush (size, hardness,
  opacity, spacing, pressure, color; kept on this machine), the strokes in the order they
  are painted (an eye each, their frames; a group's under it), the chosen strokes' frames,
  Whole item, Extend to here, Follows; Group (Ctrl-click several), a group's Follows and
  Ungroup; Remove.
- Help task/paint; the Inspector's and monitor's pages link it. paint_shell_check.py (in
  the suite): the tools in the header, clone through the mouse from an Alt-clicked source
  (the subject copied onto the screen exactly, on its frame only), a held color stroke
  with Shift, ] for the brush, the stroke list with no stale rows, Extend to here, Group,
  the group following a track, Esc. Rows rebuilt in a list are taken off at once (a
  deleteLater alone left the Paint section's and the mask stack's old rows on screen when
  no event loop came round).
- **The paint drawer**, a drawer for paint alone, which can be hidden and shows only
  where the sequence has paint strokes: stroke_drawer.py, beside the keyframe drawer (key_drawer.py) and laid
  under it. A picture track with painted items (their PAINT property's count) has a brush
  button in its header (the header's buttons tighten to fit six); Alt+P, Timeline ▸
  Show ▸ Paint drawers. Each stroke a bar over its frames (a row each, in paint order, a group's under
  its bracket, colored by tool: theme tokens paint_colour … paint_erase, paint_group);
  ends dragged by whole frames, catching on the playhead; the middle, or a group's name,
  moves them (strokes on the whole item stay); click chooses (the Inspector follows, and
  the other way), Delete removes, double-click goes to the first frame with the tools out;
  one undo step a drag; the drawer's height kept with the sequence (view
  timeline.paint_drawers); strokes fetched again only when an item's paint file changes.
  paint_shell_check covers it by the mouse.
- **Not built**: onion skin for strokes; BakePaint; cloning from another frame or item.

## Step 9: stabilization

The scope is lean, because this is an editor, not a VFX compositor: Smooth
and Lock; translation or similarity; framing Crop (zoom shown, warning past Most zoom) or
None; strength keyframeable; before/after. Left out: perspective, rolling shutter,
dynamic zoom, horizon-only, BakeStabilize (item renders cover playback).

- **The pass**: pass_worker.py kind "stabilize" (the faces venv's OpenCV): features over
  the picture less a 4% margin, Lucas-Kanade frame to frame with a back-check, the step
  fitted with RANSAC (estimateAffinePartial2D; translation: the inliers' mean move),
  chained from the first frame and written as a track.plane ([h0..h8] in fractions, the
  inlier share as confidence). StartPass kind "stabilize" makes a "Stabilize n" plane
  track. On the shaky clip: 0.025 px RMS from the known path, 4.7 s for 4 s of 1080p.
- **The test clip**: python/shaky_media.py (test_media part greenscreen, with the faces
  venv): a camera panning 2 px a frame and shaking (x, y and a turn) over a seeded scene;
  `motion(n)` is the truth, `pan` the move to keep.
- **stabilize.rs**: the item's `editbrain.stabilize` settings; each sample read as a
  similarity about the picture's center; Smooth: a Gaussian (sigma half the smoothness)
  as a line fitted at each frame, so the ends follow the path's trend and a steady pan
  stays exact (reflecting the path through its end frames, first built, kept their
  shake: 9 px on the shaky clip's last frame, 2.8 px RMS; the line, 0.36); Lock: the
  mean; the correction is the smoothed path after the motion undone, scaled by strength
  (keys "stabilize.strength"); Crop's zoom is the worst frame's need (bisection on the
  frame's corners), at most max_zoom. Cached by track samples, settings and size.
- **Applied** in FollowAt::stabilized, before the item's own keyed Transform: the
  correction and zoom composed exactly into position, scale and rotation (exact while the
  item's own scale is the same both ways; a flip one way turns it the other way; a corner
  pin is left alone). mask_frame uses it too, so masks, paint and the brush land where
  the picture is shown.
- **Commands**: SetStabilize (settings_json fields, "null" off), GetStabilize (settings,
  curves, need, zoom, over, frames_over: how many frames show an edge at max_zoom). Unit
  tests: a shake taken out with the pan kept on every frame, ends included (under 1 px
  RMS, 2.5 worst), a pan alone kept exactly, Lock holds every frame, the composition
  exact against the item's own Transform.
- stabilize_check.py (in the suite after paint_shell) holds: 0.026 px RMS from the
  known path, 5.5 s for 4 s; what is left after Smooth is the pan within 0.36 px RMS;
  Crop's zoom 104.1% with no edge on any frame, None showing them on every frame read;
  Lock's frames 10 and 70 0.58 of 255 apart (31 unstabilized); strength keyed to 0 the
  picture as it was; the correction the clip's frames after a 12-frame trim; reopened
  as it was.
- **The shell**:
  stabilizing.py (actions stabilize.analyse, .toggle, .lock, .off; Analyze covers the
  item's file frames and up to 12 more each side where the clip has them, so the
  smoothing has room at the cuts) and the Inspector's Stabilize section after Paint
  (kinds/stabilize_section.py): before analysis the Motion model and Analyze (primary);
  while the pass runs a banner with its progress and Stop; analyzed On, Smooth/Lock,
  Smoothness, Strength with its key buttons (stabilize.strength in the keyframe drawer,
  anchor's color: the style check allows no new one), Framing Crop (its zoom said) or
  None, Most zoom, Motion with Analyze again, and a warning banner saying on how many
  frames edges show. The timeline: "· Stabilized" after the item's name and a 2 px
  strip along its foot, ok or danger below half confidence. Effects ▸
  Stabilize and the item's right-click Picture ▸ Stabilize submenu (in Picture so that the item's menu keeps to 20 entries); help task stabilize.md.
  Checked by stabilize_shell_check.py (in the suite after stabilize).

## Step 10: third-party audio plugins

The scope is lean. Kept: CLAP, LV2, VST3 (in that order); a process a
plugin; scan with failures listed; settings as keyframeable rows and the plugin's own
window floating; state kept; latency made up; missing and stopped said. Left out:
sidechain inputs, instruments (MIDI), the plugin's own presets browsed (its window does
that), surround plugins (mono and stereo; 5.1 stays in the model), Windows plugins. The
VST3 SDK is MIT since VST 3.8 (October 2025), so VST3 needs no separate GPLv3 binary: one
host for all three.

- **Where plugins run**: in the chains as built (step 1: the reader thread, up to a second
  ahead), not in the audio callback, so a plugin has the reader's headroom and the design's
  80%-of-a-block deadline and offline demotion aren't needed. A plugin too slow still
  shows as late sound, as anything slow does; a render waits for it.
- **editbrain-plughost** (crates/plughost): `probe <format> <path>` prints a file's
  plugins as JSON; `host` serves the engine on fd 3 (a socket pair), one plugin, one
  thread (thread-check answered by the call being made), frames of JSON requests and
  binary audio blocks (crates/plugins/src/proto.rs). It dies with the engine
  (PR_SET_PDEATHSIG) and dumps no core when a plugin crashes. It runs in a throwaway folder of the engine's in the system's temporary folder, so a plugin's own logs land there, not where editbrain was started. CLAP through clap-sys
  (raw): params (hidden and read-only ones left out; units from the text a value shows
  with; a short stepped list's names as choices), state, latency, audio ports (other
  ports silence), log, thread-check. Fitted to the chain: same channels; a stereo plugin
  on a mono chain fed it both sides and the two averaged; a mono plugin on stereo run once
  a side; else refused with the channels named.
- **crates/plugins**: the catalog (plugins.json beside the engine's settings; the
  standard folders, CLAP_PATH/LV2_PATH/VST3_PATH, the user's own; each file probed in a
  process of its own, 4 at a time; failures kept with why; only new or changed files
  unless asked for all; only the formats hosted scanned), and the effect a chain
  runs (`AudioEffect`): kind "plugin:<format>:<id>", settings "p<id>" (CLAP), sent as
  changes with the next block. Chains are built again at every edit, so host processes
  are kept by slot ("<owner>/<insert id>") while a chain holds them and found again by the
  next: an edit never starts a plugin again. A crash or a reply that never comes (10 s)
  stops it: the sound let through delayed by its latency (nothing moves), the slot said
  stopped (GetInserts, GetPlugins) until ReloadInsert.
- **The engine**: a plugin that won't load, or a setting or state it no longer takes, is
  left out of its chain with the reason said, never the rest of the chain; a plugin not on
  this machine plays without it, its insert kept as it was (settings and state) and said
  missing; a scan that changes the plugins there are has what plays built again. Commands
  ScanPlugins (in the background; also at start unless preference
  plugins.no_scan_at_start), SetPluginFolders, ReloadInsert, SetInsertState; queries
  GetPlugins, GetInsertState (a plugin not running started a moment to be asked); GetInserts
  and GetEffectKinds give plugins with format, vendor, gui, missing, stopped.
- **Test plugins** (crates/test-plugins, never shipped): one CLAP file with Test Gain
  (state: its gain), Test Delay (100 samples, said) and Test Crash (aborts when told).
- **Checks**: the plugin host's test (crates/plughost/tests/host.rs: exact gain, state
  round trip, a slot found again, mono fitting, latency, a crash let through and
  reloaded); plugins_check.py (in the suite after denoise): the scan (three found
  with units, channels, choices and latency; a broken file failed with why); the gain
  exact on an item (mono chain, within 1.2e-7) and a track (6e-8); keyframes (-20.00 dB);
  state put in and after a save and reopen (-12.00 dB); latency made up (clicks to the
  sample); a crash mid-render (the render finished, the sound let through, stopped said,
  ReloadInsert); missing and back; 16 plugin inserts on 8 tracks render 8 s in 0.53 s.
- **LV2** (part 2): livi over the system's lilv. A bundle read on its own (a world of
  that bundle: a probe never reads every plugin on the machine); settings are control
  input ports by symbol, with units (units:unit), integer, toggled and enumerated ports
  (scale points as choices when they run 0, 1, 2...); its types from its own Turtle for
  the category; isSideChain inputs silence, atom and CV ports empty buffers; latency from
  its latency port after a run; state lilv's (port values and the state extension's), as
  Turtle text. LV2 has no reset, so a jump doesn't clear it: the chain's restart feeds
  0.25 s of the sound before the playhead through first, which clears short memories
  (long reverb tails can carry over a jump). The test plugin: an LV2 gain with a
  Normal/Inverted choice in the same test library, its Turtle in crates/test-plugins/lv2.
  Checked: the host test (exact, inverted, state round trip) and plugins_check (found with
  its ports as settings; -6.02 dB inverted on a track within 1.2e-7; its state as Turtle).
- **VST3** (part 3): the vst3 crate (MIT OR Apache-2.0; the SDK is MIT since 3.8). The
  bundle's Contents/x86_64-linux library opened, ModuleEntry, the factory's audio module
  classes (vendor, sub-categories and version from IPluginFactory2 where it has it); the
  id is the class id, hex. The component and its controller (one object, or a class of
  its own initialized, connected both ways and given the component's state); the host
  offers its name, a component handler (edits made in the plugin's window, for part 4)
  and memory streams; it makes no IMessage for a plugin's halves to talk through, so a
  plugin that needs one may not work yet. Settings are the controller's parameters (not
  read-only, hidden or program change), "p<id>", in plain values (normalizedParamToPlain),
  a list's steps named; changes go in as parameter changes at the block's start and to
  the controller. Main buses take the block, auxiliary ones (a sidechain) left inactive;
  reset is setProcessing off, setActive off and on. Its state: "EBV3", the component's
  length, the component's and the controller's. The test plugin: the vst3 crate's example
  gain, vendored (crates/test-vst3, MIT) and given a state. Checked: the host test (a
  quarter exactly; state into another instance, heard) and plugins_check (found; 0.5 on a
  track within 6e-8; its state put back with its setting at the default, heard).
- **The shell** (part 4): plugins_ui.py. **Add insert** is a chooser now
  (+ Add insert in the Inspector, + Insert on a Mixer strip): one list headed Chain presets,
  Built in, Plugins; typing searches name, maker and kind; Built in / CLAP / LV2 / VST3
  (Segmented) and Every kind (a menu) narrow it; each row its maker, kind, latency and
  format; a plugin that failed its scan dimmed with why, not choosable; Enter or a click
  adds. A plugin's insert row shows its maker and format; a Mixer strip's button its
  format after its name; stopped, a danger banner (It crashed / It stopped answering:
  Reload, Remove it) and the button in red; missing, a warn banner (Scan again,
  Replace…). The status bar says once when a plugin stops (status gains plugins_stopped).
  Settings ▸ Plugins (Settings' own rows): Plugins (what was
  found; Scan for plugins, Scan every plugin again), CLAP/LV2/VST3 folders (the user's own;
  the standard ones named), Plugins that failed (Try them again), Look for new plugins
  when editbrain starts. Effects ▸ Sound has Scan for plugins and Plugin settings…;
  an insert's right-click Reload plugin and Replace insert…. Help task plugins.md.
  Checked by plugins_shell_check.py. Not built: a plugin's settings opened inline in the
  Inspector (Edit opens Insert settings, as for any effect), Choose which, and key
  buttons on insert settings (no insert's settings have them in the shell; their keys
  work through the engine). The Window button is part 5.
- **Real plugins** (LSP's): the scan finds 190 CLAP, 198 LV2 and 190 VST3,
  none failing (CLAP 11 s, LV2 13 s with the bundle read once, VST3 16 s with its library
  opened once and "has a window" taken from its having an edit controller rather than
  making every view: 86 s before, past the scan's limit, now 2 minutes a file). Rendered
  through each format's Compressor Stereo with its Output gain at -12 dB: CLAP -12.00,
  LV2 (a multiplier, 0.25) -12.04, VST3 -12 dB of a multiplier, which is why a VST3 dB unit
  over a range that can't be decibels is no longer given. An LV2 plugin is hosted from a
  bundle of its own (part 6): its bundle's files linked into a folder whose manifest
  names that plugin alone, its own data files and the bundle's manifest, so a host reads
  its Turtle and not its bundle's every plugin's (LSP's: 17 MB, 2.5 to 4.5 s a process,
  now 0.02 s).
- **The plugin's own window** (part 5): editbrain-plughost waits (poll) on the engine, its
  window's X connection and the editor's descriptors and timers. Its window is an X11
  dialog (x11rb), transient for the shell's main window, its class RESOURCE_NAME's (so
  the checks' rule takes it), the editor put in it: CLAP's gui extension (X11, embedded)
  with the host's timer and posix-fd support, GUI resize requests and closed; VST3's
  IPlugView (X11EmbedWindowID) with a frame that is also its Linux IRunLoop. Closing puts
  the editor away before its window; an X error is logged, not fatal (Xlib's default
  handler ends the process). Edits come back: CLAP's flushed (request_flush) or given
  out while processing (param value and gesture events), VST3's through the component
  handler (and on to its processor at the next block); the host sends them unasked; the
  engine gathers a gesture (or a quarter second of changes without one), the chain
  playing it takes the values at once, and keeps them with the insert as one undo step
  named for the setting, with the plugin's state when it said something beyond its
  settings changed. OpenPluginEditor (starting the plugin when no chain plays it),
  ClosePluginEditor; GetInserts' editor; status's plugins_editing. The shell: Window /
  Close window on a plugin's row, Open its window on its right-click. Checked: Test
  Gain's window of a sort (a timer turns its gain to -3 dB as a drag) kept as one undo
  step, heard, undone; LSP's Compressor Stereo windows opened (CLAP 0.35 s, VST3 0.59 s)
  and closed; the shell's button.
- **LV2 windows** (part 6): an LV2 plugin's X11UI, hosted in editbrain-plughost itself
  (no suil): its library opened (and kept), lv2ui_descriptor, the editor instantiated in
  the window with the plugin's URID map, ui:parent, ui:resize, ui:touch, ui:portMap,
  ui:idleInterface and instance-access. An LV2 editor changes the plugin only through
  its host: what it writes to a control port is set and said as an edit (ui:touch as a
  gesture's start and end), what it writes to an atom port (atom:eventTransfer) goes in
  at the plugin's next run, a patch:Set or patch:Put also said as a change beyond its
  settings. The other way, each control port's value (inputs and outputs: its meters) is
  told the editor when it changes, and the plugin's atom output given it. While the
  window is open and no chain runs the plugin, it is run on silence (256 frames, 30
  times a second) so the editor's messages are answered. Its idle is called at the
  host's 16 ms wait; it closing itself is said. Its own resize is called with its handle
  when the window manager sizes the window. Atom ports' buffers are as large as each
  asks (rsz:minimumSize; LSP's up to 2 MB). The catalog says an LV2 plugin has a
  window only when it has an X11UI. The engine takes a window's process ending as the
  plugin stopping (its insert says it crashed) and the window closed. Checked: Test Gain
  LV2's window of a sort (told the gain by the host, it drags it 3 dB down, touched and
  let go) kept as one undo step, heard, undone; LSP's Compressor Stereo windows in all
  three formats opened (LV2 0.47 s), still open 1.5 s on (a SIGSEGV in the first try,
  from resize called with the wrong handle, is what that catches), closed, nothing
  changed by opening them.
- **A large catalog**: the catalog is kept as records read once, shared, by kind
  (kept as JSON values, every plugin looked up turned all of it into records again);
  written a file at a time, compact (30 MB to 15); the allocator's free memory given back
  after a scan or a load (a fresh engine grew 300 MB with LSP's 578 plugins, 96,000
  settings, and kept it; with lazy_bins, none). GetPlugins `brief` leaves out each
  plugin's settings (15 MB, 650 ms; brief 180 KB, 12 ms): Settings and the scan's
  progress ask brief (Settings opens again in 190 ms, from 980). Settings files have a
  Plugins section.

## Not built

What this page describes and the code does not do. Each is also marked where it is
described.

Sound:

- Automation or keyframes of bus faders, bus inserts and insert settings written while
  playing. A track's level, pan and place are recorded by the engine (`RecordAutomation`).
- A surround panner, and a 5.1 output device. The layouts (5.1, 7.1) are in the model;
  tracks and the output are stereo.
- Offline effects rendered ahead through an audio render cache. Not needed while the
  graph runs in the reader thread.
- The learned noise floor drawn on the Noise Reduction panel's spectrum.
- A learned (model) noise reducer.
- Sidechain inputs for plugins (SetInsertSidechain).
- Instrument plugins (MIDI), browsing a plugin's own presets, surround plugins.
- VST3 plugins whose two halves need an IMessage from the host to talk to each other.
- VST2, AU, and Windows-only plugins.
- In the shell: a plugin's settings opened inline in the Inspector, Choose which, and
  keyframe buttons on insert settings (their keys work through the engine).

Captions:

- 608 captions embedded inside the output file. Embed writes an SCC beside it.
- Suggested sound descriptions.
- Caption roles in FCPXML and caption tracks in AAF.

Picture:

- RenderMatte (a matte rendered out for a compositor, or an expensive key frozen).
- Keying another item (a key source's `of`).
- Blending a per-frame matte (Auto, Media) between its neighboring frames under a speed
  change with blend or flow. The nearest file frame is read.
- An automatic mask as a correction's window is built but not checked on its own. Moving
  or gathering a library with a mattes folder in it is not tried.
- A keyframe button for the despill's amount in the Keyer; a clean plate's thumbnail.
- BakePaint, cloning from another frame or another item, onion skin for strokes.
- Stabilization: the perspective model, rolling shutter correction, dynamic zoom,
  horizon-only mode, BakeStabilize.
- The generative send-off using an automatic mask in place of the plane's mask.
- OFX video plugin hosting, and nesting.
