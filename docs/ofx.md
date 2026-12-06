# OpenFX picture effects

How third-party picture effects in the OpenFX format are hosted. What is not built is
listed at the end.

## What OpenFX is here

OpenFX is the open standard for picture effect plugins. A plugin is a shared library in
a bundle (`Name.ofx.bundle/Contents/<system>/Name.ofx`) that a host loads and calls
through C structures the standard defines. editbrain hosts plugins of the image effect
kind as effects on a clip's picture.

## A plugin runs in a process of its own

The engine never loads a plugin's code. `editbrain-ofxhost` (crates/ofxhost) loads one
plugin and is spoken to over its standard input and output; whatever the plugin prints
goes to standard error. A plugin that crashes takes its host down and nothing else: the
render that needed it fails and says which effect stopped. It runs in a throwaway folder
of the engine's in the system's temporary folder, so what a plugin writes beside itself
(its logs) lands there and is removed with it, not where editbrain was started. One that does not answer is
stopped after a set time (a minute to load, two minutes a frame).

The host is the standard's host side: the property, image effect, parameter, memory,
multi-thread, message, progress and timeline suites. Most of it is Rust. The calls the
standard declares with a variable number of arguments (a parameter's values, a plugin's
messages) are in C, because Rust cannot define such functions. The standard's own
headers are in `crates/ofxhost/openfx/include` (BSD 3-Clause), and the names in them
reach the Rust code as constants made when the crate is built.

## What the host offers a plugin

- The **filter** context (one source, one output); **general** where a plugin has no
  filter context; the **generator** context is described but not used as an effect.
- **A second picture: what lies under the clip.** A plugin that must have one more
  picture than its source (a B to merge over, a UV map to distort by) is given the
  tracks below the item at that frame, composited as they land in the picture, on a
  transparent canvas where nothing is there. There is nothing to choose: to give a
  plugin some other picture, put it on the track below. A plugin with no input named
  Source that has an A and a B takes the item as A. One that must have three pictures
  or more is not run. Inputs a plugin marks optional (most masks) are left unconnected.
- **RGBA, 32-bit float, premultiplied** pictures, whole frames at full size, rows from
  the bottom as the standard has them. No tiles, no proxy scale.
- The picture is the item's finished picture in the sequence's **working space values**
  (R'G'B', or ACEScct in an ACES project), at the sequence's size.
- One value a setting: the one for the frame being made.
- Time is the clip's frame number.
- A plugin that describes itself in more than one of those contexts is used in the
  first it can be run in and an instance of it can be made in (some describe a context
  they cannot start in, or need a mask as a filter that is optional as a general
  effect). One that starts in none is listed with why.
- A plugin that asks for the source at another time is given the frame it has.
- A plugin is asked first whether the frame is its source untouched, and then it is not
  asked to render it (some have no render for that case).
- A place in the picture whose default a plugin gives as a fraction of the frame is kept
  as fractions (of the width and the height, from the bottom left) in the item's
  settings and in the catalog, which marks it `fraction`; the host hands the plugin
  pixels at the sequence's size. So the setting means the same at any size. Every
  number setting says from the start which of the two its default is in (pixels, until
  the plugin says fractions): plugins made with the standard's support library read
  that to learn whether the host takes fractions, and one that does not find it works
  the fractions out itself behind a hidden setting, its numbers then meaning fractions
  while saying pixels.
- No overlays, no OpenGL render, no custom setting editors.

A plugin the host cannot run is still listed, with why: it takes no float pictures, it
needs more than two pictures, it has only contexts the host has not.

## The catalog

`ScanOfx` looks through `OFX_PLUGIN_PATH`, the system's standard folder
(`/usr/OFX/Plugins`; `/Library/OFX/Plugins`; `Common Files\OFX\Plugins`) and the
user's own, two folders deep. Each plugin file is probed by a host of its own, so one
that crashes the probe is listed as failed and skipped. What was found is kept in
`ofx.json` beside the engine's settings; a scan probes only files new or changed since
the last. `GetOfx` lists the plugins with their settings: each setting's kind, default,
range, choices, hint and group.

## An item's effects

An item keeps its OpenFX effects in its property `editbrain.ofx`: a list of
`{"plugin", "values", "off"}`, the plugin by its own identifier, the settings that are
off their defaults. `SetOfx` replaces the list as one undo step and refuses what cannot
work: a plugin not on this machine or one the host cannot run, a setting the plugin has
not, a value of the wrong shape.

They are applied in order to the item's **finished picture**: after its correction, its
built-in effects, its mask and its Transform, before it lands on what is below. The
item's blend mode, opacity in a transition and track matte are applied after, as for an
item render.

## In the Inspector

The OpenFX section, last, for one picture clip: Add effect… lists the plugins by the
group each names (one the host cannot run grayed, with why); each effect's settings are
rows made from what the plugin says of them (a number with its range, a switch, a
choice, text, a color or a few numbers), with On, Earlier and Remove. Settings of kinds
with no row (a custom or parametric setting, a push button) stay at the plugin's
defaults, and the section says how many. A slider's change is sent when it is let go:
each change makes the clip's render stale.

## Where the effects show

A plugin works on the processor and takes far longer than a frame lasts, so it is never
run while playing.

- **Every render has them.** An item render, a timeline render, an export and a picture
  file all go through the same frame loop (`output_picture.rs`). There a layer with
  OpenFX effects is drawn alone on a transparent canvas by a compositor of its own, read
  back, put through its plugins, and uploaded to its place as a finished picture. So an
  export is right whether or not anything was rendered beforehand.
- **Playback shows them from a render.** The render bar marks a stretch holding
  unrendered OpenFX effects as needing a render, and background rendering makes it.
  Until then the clip plays without the effect. `GetOfx` of an item says whether
  playback shows its effects.
- **A clip whose plugin takes what lies under it has no render of its own.** Its picture
  depends on the tracks below, so an item render (the clip alone) cannot hold it: it is
  made in timeline renders, exports and picture files, where the layers under it are
  drawn by a second compositor and handed to the plugin with the clip's own picture.
  `GetOfx` names the input (`second`) and where the item lies (`from`, `to`), which is
  the range to give `RenderTimeline`; the Inspector's Render now does that.
- **A render's name holds what the effects are**: each plugin, its version on this
  machine and its settings. Changing a setting or installing a new version makes the
  old render stale; undo makes it current again.

## Tested with

The host's own test plugin (`crates/ofxhost/test-plugin`), which reads its settings and
its pictures through the suites as plugins do, in the host's test and the engine's OFX
check.

The OpenFX examples (from the standard's own repository), each put on a clip at its
defaults and exported:

| Plugin | Result |
|---|---|
| OFX Gain Example | Runs: at a scale of 1 the picture is the clip's. |
| OFX Choice Param Example | Runs: its choices darken red and green as they say. |
| OFX Depth Converter Example | Runs: float in and float out, so it says the frame is its source untouched. |
| OFX Rectangle Example | Runs as a filter: its rectangle is drawn over the clip, its corners fractions of the frame. |
| OFX Invert Example | Listed, not usable: it takes 8-bit pictures only. |
| OFX Test Properties | Listed, not usable: it describes no output. |

| OFX OpenGL Example | Loads; its render fails, and says so: it renders only with OpenGL. |
| Custom, Overlay and DrawSuite examples | Listed, not usable: they need overlays or a custom editor. |

The ColourSpace example needs a logging library the machine had not, and was not built.

Natron's openfx-misc, 123 plugins in one file, each usable one put on a clip at its
defaults and exported:

- 104 run and export. 18 of them take a second picture and were put on a clip over
  another: the merge family (Merge, Plus, Multiply, Screen, Min, Max, In, Out, Matte,
  Absminus, KeyMix, Difference, CopyRectangle), whose A is the clip and whose B is what
  lies under it; IDistort and STMap, whose UV map is what lies under; and Roto.
- RotoMerge starts and then refuses to render outside Natron; the render says so.
- 5 need more than one view; 4 need frames at other times; 3 need a curve setting
  (the parametric suite); 2 need Natron's planes; 3 need more pictures than the two
  given (AppendClip, Dissolve, PIK). Each is listed with that reason.
- Switch cannot start outside Natron (it fetches inputs it did not describe), and is
  listed as that.

At their defaults most of these leave the picture as it is, so what that proves is that
each loads, describes its settings, starts and renders without a fault.

### Compared with Nuke

The 89 that take one picture, each with its number settings moved off their defaults
(a plugin with none: its switches the other way), the same values set in Nuke 14 on the
same frame, both results saved as 16-bit pictures and compared in 10-bit codes:

- 44 are the same to within 2 codes everywhere; 24 more within 1 code on average (color
  space conversions and curves, where the two hosts round differently, and a hue that
  wraps at a few pixels).
- 7 gave no picture to compare: Nuke stops while running ColorCorrect and TimeDissolve,
  gives FrameRange, LensDistortion and Shuffle no area to work on, and cannot write
  LayerContactSheet's result; the OpenGL example renders only with OpenGL.
- 14 differ, and are not yet explained one by one: CornerPinMasked, DirBlur, GodRays,
  HSVTool, SpriteSheet, Transform and TransformMasked by much; ChromaKeyer, PLogLin,
  ColorBars, ColorWheel, ContactSheet and Reformat by little, at a few places; Noise,
  whose pattern is not expected to be the same in two hosts.

Two things this found. A plugin sees the clip's own values, below black and above white
included, where a saved picture has them clipped: on a test picture with saturated bars
Add and Grade differed from Nuke until it was given a picture that stays in range. And
what lies outside the picture is nothing (transparent), where Nuke repeats the edge
unless told otherwise: Position agreed once it was.

## Not built

- Natron's other sets (openfx-io, openfx-arena and openfx-gmic) are not tried: the first
  two are readers, writers and generators, which the host does not run as effects, and
  openfx-misc already covers what the third would show.
- The parametric suite (a curve as a setting), more than one view, Natron's planes.
- Keyframes on a plugin's settings.
- 8-bit and 16-bit pictures for plugins that take no float; a plugin's optional inputs
  (a mask, an optional second picture) and a third picture; generators as clips;
  transitions.
- Frames at other times than the one being made (temporal effects get one frame).
- Overlays and custom setting editors; OpenGL render.
- Commercial plugins are not tried.
