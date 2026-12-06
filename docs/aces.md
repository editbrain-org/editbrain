# ACES and LUTs

How a project works in ACES, and how LUTs are handled with it on or off. What is not
built is listed at the end.

## What there is to build on

- The canvas every layer is drawn into is 16-bit float already (32-bit when a source is
  deeper than 10 bits), for every sequence. ACES asks for no deeper pictures between
  steps than the engine has now.
- A sequence has a color it is composited in: Rec. 709, or Rec. 2100 PQ or HLG. Each
  layer's picture is taken from what it was recorded as to that color by a 33-point cube
  on the GPU, before corrections and blending. A Rec. 709 picture in a Rec. 709 sequence
  skips the cube.
- An HDR sequence is shown on an ordinary monitor through a view LUT in the last step
  that draws to the screen; renders that hold no HDR go through the same LUT.
- Timeline renders are named by everything that makes their pixels, the sequence's color
  included.

ACES is a fourth working color through the same four places. No second pipeline.

## The setting

Settings ▸ Project ▸ Color management: **Off** (the default) or **ACES**. It is kept in
the project, so everyone on a shared project works the same way, and it is one undo step.

Off, everything is exactly as it is without this page.

On, every sequence of the project works in ACES. Nothing is rewritten in any sequence:
the engine asks the project, not the sequence, what the working color is. A sequence is
therefore in ACES the moment it is opened, and turning the setting off again gives back
exactly what was there before. What changes when it is turned on:

- Renders in the render cache made before the change are not used (their names differ);
  they are made again as each sequence is opened.
- Corrections already made look different, because the same controls now act on
  different numbers. The box that turns it on says so.
- Sub-masters made before show "out of date".

## The working color

**ACEScct** (ACES's log curve on the AP1 primaries). The engine keeps pictures as encoded
values, not linear light, and its corrections (lift, gamma, gain, offset, contrast) are
made for encoded values; ACEScct is the ACES encoding designed for exactly those
controls, and what colorists expect them to feel like.

Dissolves, opacity and blend modes are done in linear light (ACEScg) with ACES on: the
layer shader's "blend in linear light" path, switched on per sequence otherwise, is
always taken (the sequence's own switch is not offered), with ACEScct's curve in place
of the display curve. Mixing log values gives a washed dissolve whose brights die early,
so there is no choice to leave it off. A comp then matches what Nuke and Fusion give for
the same layers. It does not match the same layers with ACES off: half of a bright
picture over a dark one is brighter as scene light than as display values.

## What comes in

| Picture | Into ACES by |
| --- | --- |
| Camera log (the curves the engine knows) | Its curve undone, its primaries to AP1 (Bradford, to ACES white) |
| Linear files (EXR): ACES2065-1, ACEScg, linear Rec. 709 | Primaries to AP1 |
| ACEScct, ACEScc | As it is, or its curve changed |
| Rec. 709, sRGB, titles, colors, generated media | The output transform backward, so it looks the same on the monitor as it does with ACES off (see below) |
| PQ and HLG | The HDR output transform backward |

New input color spaces for clips: ACES2065-1, ACEScg, ACEScct, ACEScc.

How closely a display picture comes back. The output transform cannot show a display's
brightest saturated colors (a full green with no blue, about one color in thirty of all
a Rec. 709 file can hold): those come back duller, as they do in any ACES 1 pipeline.
The rest come back within one 8-bit step for all but a few, a quarter of a step on
average. The few are beside the colors that cannot be reached: the way in is a 65-point
cube (the transform backward is solved for, too slow for each pixel), and a weak channel
is lost between its entries there.

With ACES on, a clip's input is best a color space. A camera LUT (code values to
Rec. 709) set as a clip's input is still honored, taken as a Rec. 709 picture, so turning
ACES on never stops a clip playing; the bin's Recorded as column and the Input color box
note that its highlights are already clipped by the LUT. A LUT that says it gives
ACEScct is used as it is.

**Clip ▸ Input color ▸ Camera LUTs back to Automatic…** sets such clips back to Automatic, every one
in the project or those chosen in a bin, as one undo step; the LUT files stay in the
library. The box that turns ACES on names the command. Before changing anything it lists
the clips in two groups: those whose file names a log curve, which Automatic converts
properly, and those whose file does not, which Automatic would take as Rec. 709 and
which need a color space chosen by hand. Only the first group is ticked to begin with.

The second group is set in the same box: its clips are listed by camera (the make and
model the file names; those with none together), each row ticked on its own or a
camera's rows together, and **Set color space…** gives the ticked ones a space, one undo
step for the box as a whole. A camera's rows offer that maker's log curves first. The
same list is reached on its own as **Clip ▸ Input color ▸ Clips with no named color…**, with ACES on
or off, for any clip whose file names neither a log nor an HDR curve and that has
nothing set by hand.

The box that turns ACES on counts nothing: counting the sequences that hold corrections
and the clips set to a LUT means reading every bin and sequence of the project, which a
setting should not wait for.

## What goes out

The ACES output transform. The setting says which version: ACES 1.3,
which finished shows and their LUTs are mostly made with, is the first; ACES 2.0 is a
second choice beside it. A project stays with one, the one its color house uses.

- **Monitors:** to Rec. 709, worked out for each pixel in the step that draws to the
  screen, where the HDR view LUT goes today. A cube of the transform is too coarse: a
  65-point one is off by several percent for saturated colors, where one channel of the
  display is near nothing. Picture files and Rec. 709 renders go through the same code.
- **Output presets:** a sequence's own color setting says what it is cut for, as it does
  today: Rec. 709 (the default), or Rec. 2100 PQ or HLG (1000 cd/m²), which a preset
  that holds HDR is given through the HDR output transform. A preset can also ask for
  **no transform** (its `video.color` is "working"): ACEScct as DNxHR 444, full-range
  R'G'B', or ACES2065-1 as EXR: plates for visual effects and color. Such a preset is
  refused in a project that is not in ACES.
- **Scopes** measure the picture as the monitor shows it; a choice in the Scopes panel's
  menu (`SetScopes.values`) measures the working values instead.
- **Timeline renders and sub-masters** hold ACEScct, so they play through the same
  output transform. Ten bits of ACEScct holds about what the ten-bit log of a camera
  does. Timeline renders stay DNxHR HQX, a cache made again at will; sub-masters, which
  may go on to a finish, are DNxHR 444 with ACES on (ten bits, full color detail, twice
  the size, read at about two thirds the speed). FFmpeg writes neither DNxHR nor ProRes
  deeper than ten bits.

The transforms are written in the color crate (no OpenColorIO in the engine), which also
writes the shader's code for the output transform from the same numbers. They are held
to OpenColorIO's built-in ACES configuration by a table of its results kept with the
crate's tests, and the shader to the crate.

## LUTs

**Import asks what a LUT is for**, and keeps the answer beside the file in the library's
luts folder (`<its name>.json`; `SetLutPurpose`): what it takes (Rec. 709, ACEScct, a
camera's log) and what it gives (Rec. 709, ACEScct). A LUT brought in before this is taken as it is used today: an input
LUT takes camera code values to Rec. 709, a look takes Rec. 709 to Rec. 709. Right-click
a LUT ▸ What it is for… changes the answer.

**A look** (the Color panel's Look) is applied through the space it was made for:

| Look made for | ACES off | ACES on |
| --- | --- | --- |
| Rec. 709 | As it is | The picture to Rec. 709 through the output transform, the look, and back (one 65-point cube of the three). The panel says highlights above white are lost |
| ACEScct | Refused, with why | As it is |

**A viewing LUT** is on the monitors alone, never in renders, sub-masters, picture
files or the scopes: Settings ▸ Project ▸ Viewing LUT (`SetViewingLut`), a LUT from the
project's own library, kept in the project so everyone sees the same. One made for
Rec. 709 goes after the output transform; one made for ACEScct (giving Rec. 709) goes
in its place. It works with ACES off too: a Rec. 709 sequence's picture goes through it
as it is, an HDR sequence's after its tone map. Whether it is shown is each machine's
(the preference `color.viewing_lut_off`, on a key), so one person can look without it
and change nothing for the others. It is the last step of drawing to a window, which is
why nothing that reads the picture back can have it.

**A show's look** is the Look of an adjustment layer over the cut, not a setting. It then
sits over every shot's own correction, is in renders and output, can be cut, trimmed,
turned off for a stretch and given keyframes like any item. Adjustment layers take
corrections today but refuse a look (a look is found in the library of the item's media,
and an adjustment layer has none): it is found in the project's own library instead, in
whichever of its parts is here; `ImportLut` with no clip copies one into this machine's
part.

## What it costs

Nothing for the canvas, which is float already. The new work on the GPU:

- one cube lookup for each Rec. 709 layer, which skips it today (log and HDR layers
  already pay it);
- ACEScct's curve undone and redone around each blend (a log and an exponent per pixel
  per layer);
- the output transform at each monitor, for each pixel shown.

Measured on the machine it was written on, ACES on against off: five half-transparent
HD layers on an HD canvas, five on a UHD canvas and eight on a UHD canvas all play
without a late, stale or missed frame either way, the longest composite under 5 ms of a
42 ms frame with ACES on. Decoding limits the layer count, not color.

With ACES off there is no cost at all: the paths are those of today.

## Not built

What this page describes and the engine does not have:

- The choice of ACES 2.0.
- ACES2065-1 as EXR: renders write no picture sequences and nothing deeper than ten
  bits.
- The HDR output transform for each pixel: it is a 65-point cube, as coarse for
  saturated colors as the Rec. 709 one was.
- Blurs and resizes in linear light: they work on ACEScct's values.
- A display picture's way in worked out for each pixel.
