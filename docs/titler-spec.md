# EditBrain Titler: design

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

Phases 1 to 4 and most of phase 5 exist (§12); what does not is under Not built at the end. The architectural decisions in §2 are fixed.

## 1. Goal

A built-in title tool for EditBrain that fixes the failures of Avid's Title Tool / Marquee / Titler+:

| Legacy failure | EditBrain requirement |
|---|---|
| HD-only, raster text that degrades when scaled | Vector text and shapes, rasterized per frame at timeline resolution and bit depth |
| Titles-as-effects: delete from timeline and it's gone; can't stack effects on them | Titles are bin assets; timeline holds a reference; output is an ordinary RGBA plane that any effect can sit on |
| No real animation; "basic styles only" | Keyframes on all properties, plus per-character/word/line range animators, plus scripted animation via Python |
| Rolls/crawls judder, can't contain logos | Integer-pixel or correctly filtered subpixel motion; inline images in credits |
| Locale/Unicode breakage | Full shaping (HarfBuzz semantics), bidi, font fallback |
| Decades without updates | Presets are plain documents; users and scripts can author them |

Non-goals for v1: 3D text, extrusion, lighting, particle text, live-data tickers.

## 2. Architectural decisions (fixed)

1. **A title is a document, not an effect.** Serialized as JSON (`.ebtitle`), stored as a bin asset. Timeline clips reference the asset by ID. Editing the asset updates every clip that uses it. Documents are human-readable and diff-friendly so EditBrain's git-style diff viewer works on them. What exists: the title clip in the bin carries the document (`editbrain.titler`), which is what the engine draws, and items cut from the clip read it from the clip, never a copy. Each title is also kept as its own `.ebtitle` file in the library's media folder (`titles/`), so it moves and backs up with the library and can be read, compared or handed over as a file. The engine keeps the two together (`MakeTitle`, `KeepTitle`, `SyncTitleFiles`, `ImportTitleFile`; crates/engine/src/titles.rs and titles_glue.rs): the file follows the clip at every edit and undo; a file changed elsewhere since this machine last wrote or read it is taken into the clip, its scripts held; changed in both places, the clip's is kept and the file's saved beside it as `<name> (changed elsewhere).ebtitle`. What this machine last wrote or read is kept outside the project (`title_files.json` in the configuration folder), so an undo never looks like a change made elsewhere.
2. **Rendering is deterministic and cached.** `render(doc, frame_index, width, height, bit_depth, fps) -> RGBA` is a pure function. Cache keyed on `(doc_hash, frame_index, width, height, bit_depth)`. Invalidate on doc change only.
3. **Output is premultiplied RGBA at timeline bit depth** (8/10/12/16-bit, or float — follow the engine's existing plane types). The compositor treats a title frame exactly like any other source frame; no special-casing.
4. **All geometry is resolution-independent.** Positions and sizes are expressed in normalized frame coordinates (see §3.2). No pixel values in the document except where the user explicitly asks for pixel-locked behavior (crawl speed).
5. **Rendering lives in the Rust engine.** The Python UI never rasterizes text. UI edits the document and asks the engine for frames via the existing gRPC command API.
6. **Fonts ship with the app.** Bundle a small set of OFL-licensed fonts so presets render identically on every machine. System fonts are discoverable and usable, but presets must not depend on them.

## 3. Document model

### 3.1 Top level

```jsonc
{
  "version": 1,
  "id": "uuid",
  "name": "Lower Third — Name/Role",
  "duration_frames": 150,          // optional; null = follows clip length
  "canvas": { "aspect": [16, 9] }, // aspect only; resolution comes from timeline
  "layers": [ /* Layer */ ],
  "params": { /* exposed preset parameters, see §7 */ }
}
```

### 3.2 Coordinates

- Origin at frame center, `x` in `[-aspect/2, +aspect/2]`, `y` in `[-0.5, +0.5]`, `y` up. Frame height = 1.0.
- Font size is a fraction of frame height (e.g. `0.06` ≈ 65 px at 1080, 130 px at 2160).
- Stroke widths, shadow offsets, blur radii: same unit.
- Rationale: identical composition in any project size; matches EditBrain's frame-size-agnostic engine.

### 3.3 Layer types

```jsonc
{ "type": "text",  "id": "...", "content": "string", "style": TextStyle, "paragraph": ParagraphStyle,
  "transform": Transform, "fill": Paint, "stroke": Stroke?, "shadow": Shadow?,
  "animators": [ Animator ], "keyframes": { prop: [Keyframe] } }

{ "type": "shape", "id": "...", "shape": "rect"|"rounded_rect"|"ellipse"|"line"|"path",
  "geometry": {...}, "transform": Transform, "fill": Paint, "stroke": Stroke?, "keyframes": {...} }

{ "type": "image", "id": "...", "src": "asset-id", "transform": Transform, "keyframes": {...} }

{ "type": "group", "id": "...", "children": [ Layer ], "transform": Transform, "keyframes": {...} }

{ "type": "scroll", "id": "...", "direction": "up"|"left", "speed": {...}, "children": [ Layer ] }  // §6
```

Common sub-objects:

- `Transform`: `anchor` (named: `center`, `baseline_left`, … or explicit `[x,y]`), `position`, `scale` (`[sx, sy]`), `rotation` (degrees), `opacity`.
  - **Anchor is relative to the glyph ink bounds of the text, not the layout box.** This was a specific Titler+ annoyance. Changing anchor via the API must not move the rendered text (recompute position to compensate).
- `TextStyle`: `font_family`, `font_weight`, `font_style`, `size`, `tracking`, `leading`, `kerning: bool`, `ligatures: bool`, `case`.
- `ParagraphStyle`: `align` (`left`/`center`/`right`/`justify`), `box` (optional wrap width), `direction` (`auto`/`ltr`/`rtl`).
- `Paint`: solid color, linear gradient, radial gradient. Colors as linear float RGBA; document stores sRGB floats and the renderer converts.
- `Stroke`: paint + width + join + align (`inside`/`center`/`outside`).
- `Shadow`: paint, offset, blur, opacity. Also `glow` (same struct, zero offset).

### 3.4 Keyframes

Every numeric or color property on a layer can be keyframed:

```jsonc
"keyframes": {
  "transform.opacity": [ { "t": 0, "v": 0, "ease": "ease_out" }, { "t": 12, "v": 1 } ],
  "transform.position": [ { "t": 0, "v": [-0.9, -0.3], "ease": "cubic_bezier", "bez": [0.2,0,0,1] }, ... ]
}
```

- `t` in frames relative to clip start. Support negative/overflow for clips longer than the design.
- Easing: `linear`, `hold`, `ease_in`, `ease_out`, `ease_in_out`, `cubic_bezier` (CSS-style control points), `spring` (damping/stiffness).
- Interpolate colors in linear light.

## 4. Text pipeline (Rust)

1. **Font discovery:** `fontdb` for system + bundled fonts. Cache face handles.
2. **Shaping:** `rustybuzz` (pure-Rust HarfBuzz port). Run per paragraph run after bidi segmentation (`unicode-bidi`), script itemization (`unicode-script`), and font fallback (walk a fallback chain until every codepoint has a glyph; `.notdef` is a rendering error, log it).
3. **Line layout:** break with `unicode-linebreak`, apply align/justify, leading, tracking. Produce a list of positioned glyph IDs with per-glyph metadata: `char_index`, `word_index`, `line_index`, `ink_bounds`. This metadata feeds the animators (§5).
4. **Outlines:** `ttf-parser` → path commands. Apply per-glyph transform from animators, then layer transform, then canvas → pixel transform.
5. **Rasterization:** fill/stroke paths with anti-aliasing.
   - **v1: `tiny-skia`** (CPU, simple, good AA, no GPU dependency). Matches the engine's CPU-first design.
   - **v2 option: `vello`** (wgpu) if CPU rasterization becomes the bottleneck on long credit rolls at UHD. Keep the rasterizer behind a trait so the swap is local.
6. **Effects:** shadows/glows as Gaussian blur on a copy of the alpha → tint → composite under. Stroke align `outside` = stroke then fill over it; `inside` = clip to fill.
7. **Output:** premultiply, convert to timeline plane type, hand back to the compositor.

Verify crate names/versions against crates.io at build time; the names above are current as of this writing but not guaranteed.

## 5. Animation

### 5.1 Layer keyframes
Evaluate `keyframes` per frame → override layer properties. Straightforward.

### 5.2 Range animators (text layers)

Modeled on After Effects text animators, which is the proven design:

```jsonc
"animators": [
  {
    "name": "typewriter-ish fade",
    "selector": {
      "unit": "chars" | "words" | "lines",
      "start": 0.0, "end": 1.0, "offset": 0.0,      // 0..1 of the unit range; keyframeable
      "shape": "square" | "ramp_up" | "ramp_down" | "triangle" | "smooth",
      "randomize": false, "seed": 7
    },
    "properties": {                                  // applied to units inside the selector, scaled by selector amount
      "opacity": 0.0, "position": [0, -0.05], "scale": [0.5, 0.5], "rotation": 15, "tracking": 0.02, "fill": "#ff0000"
    },
    "keyframes": { "selector.offset": [ { "t": 0, "v": -1.0 }, { "t": 30, "v": 1.0 } ] }
  }
]
```

- Multiple animators stack; later ones compose on earlier ones.
- Selector amount per unit is a 0..1 weight; properties are lerped by that weight from base to animator value.
- This single mechanism yields: staggered reveal, typewriter, wipe-on, random letter drop-in, per-word pops, tracking expansion.

### 5.3 Scripted animators (Python)

Through the existing scripting layer, allow an animator whose per-unit weight or per-unit transform is computed by a user function:

```python
def animate(unit: TextUnit, t_frames: int, doc: TitleDoc) -> UnitTransform:
    # unit.index, unit.count, unit.kind ("char"/"word"/"line"), unit.ink_bounds
    ...
```

The engine calls this per unit per frame via the gRPC bridge. Cache results by `(script_hash, doc_hash, frame)`. Scripts are stored in the document (inline) or referenced as a project asset. Flag clearly in the UI that scripted animators are slower to render.

What exists: a script is plain Python kept in the title, a text layer's animator with `animate(unit, t)` or the title's own with `frame(t, title)`. It is run ahead of time, frame by frame, and what it works out is kept in the title (`baked`), so a scripted title plays and renders as fast as any other with no Python running. The engine decides which scripts are to run (`RunTitleScripts`: those whose code, text or length changed, by a hash kept with each) and runs them in a process of their own (python/title_script_worker.py), all of a title's within 20 seconds; a script that fails keeps what it last worked out and says its line. A script that came from elsewhere (a title file brought in or taken in, a title something other than the person wrote) is marked `"trusted": false` and is never run until the person runs it in the script editor, so a title handed over cannot run code by being opened.

## 6. Roll and crawl

- `scroll` layer lays out its children as one tall (roll) or one wide (crawl) document, then windows it over time.
- Speed is specified one of two ways; the other is derived:
  - `{"mode": "duration"}` — fit content to clip length.
  - `{"mode": "rate", "lines_per_sec": 2.5}` or `{"mode": "rate", "px_per_frame": 2}` — clip length is derived; UI shows the computed duration and offers to set the clip to it.
- **Motion quality (non-negotiable):**
  - Default: integer pixel step per frame at output resolution. If the requested rate is non-integer, snap and tell the user.
  - Optional subpixel mode: render at 4× vertical (roll) / horizontal (crawl) supersample and box-filter down, so fractional positions are correctly filtered rather than nearest-neighbor jittered.
  - Interlaced output (if the engine ever supports it): field-accurate stepping.
- Children may be `text`, `shape`, `image`, `group` — logos and rules inside credits are required.
- Ease-in/ease-out at the ends of a roll are optional keyframes on the scroll offset, not a separate feature.
- Long rolls: render only the visible window plus a margin; don't rasterize the full column each frame.

## 7. Presets

- A preset is an `.ebtitle` document with a `params` block exposing a small set of user-facing fields:

```jsonc
"params": {
  "name":  { "type": "text",  "bind": "layers.name_text.content",  "default": "NAME" },
  "role":  { "type": "text",  "bind": "layers.role_text.content",  "default": "Role" },
  "accent":{ "type": "color", "bind": "layers.bar.fill.color",     "default": "#2E6FD9" },
  "in_len":{ "type": "frames","bind": "timing.in",                 "default": 18 }
}
```

- The UI shows only `params` by default; "Edit design" opens the full document.
- Ship a starter library (all vector, all using bundled fonts): 6 lower thirds (clean bar, slide-in box, underline reveal, two-line stacked, locator/timestamp, name-only), 4 full-screen title cards (fade, scale-up, tracking-expand, mask wipe), 2 credit rolls (centered single-column, two-column name/role), 1 crawl (ticker bar).
- Presets live in `presets/titles/` in the repo as plain JSON; user presets in the project or user config dir. No binary preset format.

What exists: thirteen built-in presets in the engine (crates/engine/src/title_presets.json: lower thirds, cards, rolls and a crawl, two for fun), each a title document with a `params` block and a `preset` block naming it. Field types are `text`, `color`, `speed` (the frames it takes to come in: every key in the title stretched to match) and `credits` (lines made into a roll: `Role | Name`, `# Heading`, a name alone, an empty line for a gap, `[logo.png 0.15]` for a picture; `GetCredits` reads them from a text or CSV file). `GetTitlePresets` lists them and gives one's document with fields filled; `TitlerQuery`'s `fill` sets fields of a title made from one, leaving the rest as edited; `MakeTitle` makes a title from one. A title saved as a preset (`SaveTitlePreset`) is a `.ebtitle` file in `title_presets` in the configuration folder, listed after the built-in ones; `RemoveTitlePreset` removes one.

## 8. Engine API (gRPC additions)

Extend the existing command API; follow its naming conventions.

The list is the design. What exists: `TitlerQuery`, with an `op` ("render", "layout", "fonts", "check", "set_anchor", "at", "scroll", "units", "fill", "scripts", "hold", "script_examples"), given a document or a title clip; there is no separate asset to create, update or patch, because the clip carries the document. Beside it: `MakeTitle` (a title clip with its file, in a bin and cut in, one undo step), `CutTitleIn`, `KeepTitle`, `SyncTitleFiles`, `ImportTitleFile`, `GetTitleFiles`, `RemoveTitleFile`, `GetTitlePresets`, `SaveTitlePreset`, `RemoveTitlePreset`, `RunTitleScripts`, `GetCredits`, and `RenderRoll` with `CancelRenderRoll` and `GetRollJobs` (a title written to a ProRes 4444 movie with its alpha, each frame drawn by the engine; to a path, or brought into a bin and cut in). "render" gives premultiplied 8-bit RGBA. See docs/engine.md ("The Titler") and docs/api-reference.md.

- `Title.Create(doc) -> asset_id`
- `Title.Update(asset_id, doc)` (whole doc) and `Title.Patch(asset_id, json_patch)` (RFC 6902) for interactive editing
- `Title.Get(asset_id) -> doc`
- `Title.Render(asset_id, frame, width, height, bit_depth) -> frame` (same frame type the compositor uses)
- `Title.Layout(asset_id, frame, width, height) -> glyph/unit bounds` — for the UI to draw selection handles and ink-bounds anchors without rasterizing
- `Title.Fonts.List() -> families/styles` and `Title.Fonts.Fallback(text) -> [faces]`
- `Title.Presets.List()`, `Title.Presets.Instantiate(preset_id, params) -> asset_id`
- `Title.Scroll.ComputeDuration(asset_id, width, height, fps) -> frames`

## 9. UI (Python)

- Canvas widget shows the engine's rendered frame over the timeline video at the playhead, with overlay handles from `Title.Layout`. Direct manipulation: move, scale (shift = uniform, alt = non-uniform), rotate, drag anchor (anchor drag must not move the text).
- Text editing in place: typing sends `Title.Patch` on the content path; re-render on a short debounce.
- Property panel reflects the selected layer; keyframe toggle per property; mini timeline for the selected title with keyframes and animator selector ranges drawn as bars.
- Title-safe / action-safe guides toggle.
- Bin shows `.ebtitle` assets with a thumbnail from frame 0 (or the midpoint).

## 10. Performance targets

- Static 1080p title, 3 text layers, shadow: render < 4 ms on the test machine's CPU, from cache < 0.1 ms.
- Animated title, 200 characters, 2 animators: < 12 ms/frame at 1080p, < 40 ms at UHD (CPU). If not achievable, that's the trigger for the `vello` path.
- Credit roll, 400 lines at UHD: windowed render < 20 ms/frame.
- Render must never stall playback: if a frame isn't cached and can't be produced in budget, the engine returns the last good frame and schedules the miss, consistent with how the engine handles other slow sources.

## 11. Testing

- Golden-image tests: render each shipped preset at 1080p and 2160p, compare with tolerance; the 2160p output must equal the 1080p output upscaled within AA tolerance (resolution independence check).
- Shaping tests: Arabic, Hebrew (bidi), Devanagari, CJK, emoji with fallback, combining diacritics. No `.notdef` boxes.
- Anchor invariance: changing anchor via API leaves rendered pixels unchanged.
- Determinism: same doc + frame → byte-identical output across runs.
- Crawl stepping: measure per-frame displacement; must be constant integer in default mode.
- Keep tests out of the hot path; run golden-image tests in a separate CI job, not on every build (CPU contention concern already noted for the project).

## 12. Build phases

Each phase is shippable and usable on its own.

1. **Static vector titles.** Document model, font discovery, shaping, layout, tiny-skia raster, premultiplied output into the compositor, bin asset, cache, `Title.Create/Get/Update/Render/Layout`, basic canvas editing. Golden tests at two resolutions.
2. **Layer keyframes.** Keyframe evaluation, easing, color interpolation, property panel keyframing, mini timeline. Fade/slide lower thirds possible here.
3. **Animators and presets.** Range animators, Python scripted animators, `params` block, preset library, instantiate flow.
4. **Roll and crawl.** `scroll` layer, rate/duration modes, integer stepping + supersampled subpixel option, windowed rendering, inline images, duration computation.
5. **Later.** `vello` GPU rasterizer behind the trait; text on a path; per-glyph fill gradients; import of a plain-text/CSV credits list into a roll.

Phases 1 to 4 exist, with pictures (PNG, JPEG, SVG) in titles and rolls. Of phase 5, text on a path (`on_path`), gradients per glyph, word or line (`per`) and credits from a text or CSV file exist. The `vello` path does not, because every CPU target in §10 is met (a lower third about 4 ms, 200 animated characters about 7 ms at 1080p and 11 ms at UHD, a 400-line roll 12 ms at UHD; `cargo test --release -p titler --test render -- --ignored --nocapture`).

## 13. Points left open by the design

- **Where `.ebtitle` lives:** embedded in the project file or stored as sibling files in the project folder. (Sibling files diff better in git; embedded is simpler for portability.) Both: the clip carries the document inside the project, and each title is also written as its own file in the library's media folder (§2, item 1).
- **Bit depth of the title cache:** store at timeline depth (exact) or always 16-bit and convert (one cache serves all). What exists draws and caches premultiplied 8-bit RGBA, keyed by document, frame and size (docs/engine.md, "The Titler").
- **Bundled font set:** 3–4 OFL families (e.g. one grotesque sans, one humanist sans, one serif, one condensed). The built-in faces are in `crates/titler/fonts`, each with its OFL text: Inter (upright and italic), Source Serif 4, Barlow Condensed, Noto Sans (with Arabic, Hebrew and Devanagari), Anton, Caveat and JetBrains Mono.

## Not built

- **The `vello` GPU rasterizer** behind the rasterizer trait (§4, §12 phase 5): not needed while the CPU targets in §10 are met.
- **Interlaced output with field-accurate stepping** for rolls and crawls (§6): only if the engine ever supports interlaced output.
- **Title frames at timeline bit depth** (§2 item 3, §10): frames are premultiplied 8-bit RGBA.
- Left out of v1 on purpose (§1): 3D text, extrusion, lighting, particle text, live-data tickers.
