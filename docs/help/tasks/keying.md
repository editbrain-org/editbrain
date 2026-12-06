# Keying a green or blue screen

A chroma key takes a green or blue screen out of a shot, so what is on the tracks below shows through. The key is one source of the item's mask, so it combines with shapes, paint and automatic masks (see [Masks](help:task/masks)), and it stays live: every setting can be changed, or the key turned off, at any time.

## Adding the key

1. Cut the background onto a picture track, and the screen shot onto a track above it, over the same stretch.
2. Choose the screen shot in the timeline, or park the record monitor on it.
3. Choose **Effects ▸ Keyer ▸ Chroma key**. The Keyer opens over the bins with the key added. (With the Keyer open already, from Window ▸ Other panels ▸ Keyer, **Add a chroma key** does the same.)

The screen's color is picked by itself, from the strongest green or blue round the picture's edges, and a despill comes with the key. On an evenly lit screen the background shows through at once.

## Picking the screen color

If the color picked isn't the screen's (the screen doesn't reach the edges, or is uneven):

1. Press **Pick** in the Keyer.
2. On the record monitor, click the screen, or drag a box over a stretch of it: the box's average becomes the key color.

Pick reads the picture as it was before the key and the despill, so picking again later still sees the screen. Esc stops picking.

## Looking at the matte

The Keyer's header has the matte view: **Picture** as it lands, **Matte** in black and white (white is kept), **Over** the picture with what the key takes away tinted red. Work in **Matte**: the subject should be solid white and the screen solid black, with gray only at soft edges, hair and motion blur. The view is the monitor's only: a render is always the picture as it lands.

## Pulling the key

- **Tolerance:** how far from the key color a pixel can be and still go. Raise it until the screen is black; lower it if the subject starts to go.
- **Softness:** how wide the edge between gone and kept is.
- **Saturation** and **Brightness:** paired sliders. Only pixels inside both ranges can go; a pixel outside either is kept.
- **Clip:** the matte's black and white points. Bring the black point up to clear gray noise in the screen, and the white point down to fill gray holes in the subject.

## The edge

Under **Refine**: **Shrink/grow** moves the matte's edge in or out by pixels of the picture, **Blur** softens it, and **Gamma** shifts its grays.

## Spill

**Despill** takes the screen's color out of the edges and off the subject, where the screen has lit it. **Average** holds the screen's channel to the average of the other two; **Clamp**, to the larger of them, is gentler. **Amount** sets how much. Look at it in **Picture**, not Matte: the despill changes the picture's color, not the matte. It is one of the item's effects, so it is listed in the Inspector's Effects too.

## What the key can't reach

- **Lights, stands and the screen's edges:** **Add a garbage matte** puts a rectangle before the key, and the key is kept inside it. The mask tools open on the record monitor to place it.
- **Part of the subject the key takes away** (a green prop, a reflection): **Add a holdout** puts an ellipse after the key that is kept whatever the key says.
- **Tracking marks on the screen:** paint them out. Paint is applied before the key, so the screen keys clean. See [Painting](help:task/paint).
- **A strand of hair lost, or a patch kept:** paint the matte with the paint tools' **Matte** tool.
- **A subject that moves out of a garbage matte or holdout:** keyframe the shape, or set its **Follows** to a tracked point or plane. See [Tracking](help:task/tracking).

## Changing it over time, and turning it off

Each setting of the key has keyframe buttons, as the Inspector's have, so it can change through the shot (the despill's Amount has none). **On** in the Keyer (or **Effects ▸ Keyer ▸ Key on or off**) turns the key off and back on, for before and after. The key's row in the Inspector's Mask section says what it does; **Open in the Keyer** there brings the Keyer back.

## Other keys

The Keyer also makes a **luma key**, which keeps a band of brightness, and a **difference key**, which keeps what differs from a clean plate (a frame of the shot without the subject, taken with **Use this frame**; the camera must not move). A chroma key uses no clean plate.

See also [The Keyer panel](help:panel/keyer), [The Inspector](help:panel/inspector), [Shots with their own transparency](help:task/alpha).
