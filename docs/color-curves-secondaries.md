# Color curves, ranges and secondaries

What a correction has past its basic controls: curves, the three ranges (shadows,
midtones, highlights) and secondaries, and the solo that shows what a range or a
secondary takes. What is not built is listed at the end.

## What there is to build on

A correction belongs to an item (one use of a clip) or to a track (everything on it,
after each item's own). It is applied on the graphics card after the clip's input
conversion and before the blend, on the working space's R'G'B' values: Rec. 709 or the
sequence's HDR color, or ACEScct in a project that works in ACES ([aces.md](aces.md)).
Monitors, renders and exports go through the same shader, so they match.

Everything on this page is part of that same correction, kept in the same property and
set by the same command (SetCorrection). Nothing here is a new kind of object.

## The order

1. The basic controls: white balance, offset, lift, gain, gamma, contrast, saturation.
2. Curves.
3. The three ranges' own controls.
4. Secondaries, in their places' order.
5. The look LUT.

Ranges and secondaries decide what they take from the picture **as it came to the
correction**, before step 1. So moving a wheel never changes which pixels a range or a
secondary has: what was picked stays picked. A track's correction reads the picture as
its item's correction left it.

## Curves

Eight to a correction, each a line through points (x, y), 0 to 1, up to 32 points:

- **master**, **red**, **green**, **blue**: a value in, a value out. Master goes to all
  three channels, then each channel's own. With no point at an end the curve runs to
  the corner; values under black and over white carry on straight from the ends, so
  highlights above white are moved, not clipped.
- **hue against hue**, **hue against saturation**, **hue against luma**: read at the
  pixel's hue, which joins round. 0.5 changes nothing. Hue turns by up to 90° either
  way; saturation goes from none to double; luma is scaled by how colorful the pixel
  is, so a gray, which has no hue, is left alone.
- **luma against saturation**: read at the pixel's brightness; 0.5 changes nothing.

The line through the points is a monotone cubic: between two points it never turns back,
so a curve drawn rising stays rising and cannot make a band.

Hue and how colorful a pixel is are taken from Rec. 709 luma and its two color
differences, the same plane the vectorscope draws, so a hue on a curve is where the
vectorscope shows it.

A curve reaches the graphics card as 256 values in a small texture, read with straight
lines between. The engine keeps a texture only while a correction holds those curves:
dragging a point makes a new table at each move and lets the last go. The ones let go
last are held a little longer (the last 64), because a layer described with them may
still be on its way to the picture; a layer that names curves nothing holds is drawn
without them until its next description, never refused.

## Ranges: shadows, midtones, highlights

A correction splits the picture's brightness in three, each with basic controls of its
own. Two settings place the split and two say how gradual it is: where shadows give way
to midtones, where midtones give way to highlights, and the stretch each fade takes.

A pixel's three shares always add up to one. Three ranges set alike are therefore
exactly one correction, with no seam where they meet, and a range with nothing set
changes nothing.

## Secondaries

Up to four to a correction. Each picks pixels by three ranges at once (hue, with a width
either side; saturation; luma), each with its own soft edge, and applies basic controls
of its own where they all hold, faded in by the softness. A secondary can be inverted
(everything but what it picks) and switched off without losing its settings.

A range that reaches an end takes everything past it: "luma from 0.5 to 1" includes
what is over white.

## Solo

One range or one secondary of one correction can be soloed. The monitors then show, in
place of that picture, how much of each pixel the soloed part takes: white all of it,
black none, gray between. It answers both questions a colorist has: where the range's
edges fall, and which parts of the picture a control is about to change. It stays on
while that part's controls are moved.

Solo is a way of looking, not part of the project: SetCorrectionSolo is not an undo
step, is never saved, is left out of renders and exports (a render's name ignores it),
and is gone when the project closes. A secondary that is switched off still shows what
it picks when soloed.

## In the Color tab

Three foldable sections under the wheels (Curves, Ranges, Secondaries), each built the
first time it opens, with a dot on a folded one that has something set. They are the
whole correction's, so they are grayed while the wheels are on the controls outside a
window.

- A range has one wheel, which sets that range's offset (its color and, on the slider
  under it, its level), then gain, saturation and contrast. A secondary has the same.
- The ranges, and the value curves, are drawn over the frame's histogram **before the
  correction** (GetCorrection's `histogram`; the red, green and blue curves over
  that channel's own, `histogram_channels`), because that is what they read: it does
  not move as the correction changes. The engine composites that frame with the
  correction left out, reads it and composites it as it was again before anything is
  shown, so the monitor never shows the read.
- Pick makes a secondary from a color clicked on the record monitor, read the same way
  (GetCorrection's `pick`), and solos it so what it takes is seen at once.
- The panel clears its solo when it moves to another item or closes.

## Where it is kept

In the correction's property, beside the basic controls and only when set: `curves`
(by name), `ranges`, `shadows`, `midtones`, `highlights` (each range's controls) and
`secondaries` (a list). SetCorrection's entry in the [API reference](api-reference.md)
gives each field. Setting any of it is one undo step; a run of changes in a preview is
one.

## How it is held to its arithmetic

`media::curves` is the arithmetic on the processor, with its own tests. The shader is
compared with it pixel by pixel in the compositor's tests, and the engine's correction
check reads the monitor's own canvas back for curves, ranges, secondaries and solo.

## Not built

- Cleaning up what a secondary picks: blurring, growing or shrinking its edge.
- Keyframes on curve points and on a range's or a secondary's settings.
- Curves inside a range or a secondary: each has the basic controls.
