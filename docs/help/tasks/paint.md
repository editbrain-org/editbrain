# Painting

Painting is for quick fixes without leaving the cut: a boom dipping in, a logo, a dust spot, a wire, a quick matte. It is not a paint program: each stroke is kept as the line you painted and the brush, and drawn again on every frame it is on, so it survives a proxy switch and a re-conform. Paint fixes the footage: it is applied after the item's color correction and before its effects and keys, so a marker painted out of a green screen keys clean.

## Painting on the monitor

Choose the picture (in the timeline, or park the record monitor on it) and choose **Paint on the monitor** (in the Inspector's Paint section, or Effects ▸ Paint on the monitor). The record monitor's header shows the paint tools; drag on the picture to paint. Each stroke plays as you paint it and is one undo step. **Esc** puts the tools away.

- **Color** paints a color (the brush's; **Alt-click** the picture to pick one there).
- **Clone** paints a copy of another part of the picture: **Alt-click** where it copies from, then paint where it should go. A cross shows the source as you paint, and the same offset is kept for the next strokes until you Alt-click again.
- **Blur** softens the picture under the brush. **Smear** pulls it along the stroke.
- **Heal** clones, then takes on the color and light round where it lands: for spots and small things on skin, sky, walls.
- **Matte** paints the item's matte: white keeps, **Alt** paints black and takes away. The first matte stroke gives the item a **Paint** source in its mask stack (see [Masks](help:task/masks)), so it combines with shapes, keys and automatic masks: put back a strand of hair a key lost, or take away what a key kept.
- **Erase** takes earlier strokes' effect away under the brush (on the picture and the painted matte).

**Ctrl** as you start a stroke carries on the stroke chosen in the Inspector. **[** and **]** make the brush smaller and bigger; **Shift+[** and **Shift+]** softer and harder. The brush is drawn on the picture as a circle its size.

## Which frames a stroke is on

A stroke is on the frame it was painted on, which is what a wire or a dust spot needs. **Shift** while painting, or **Hold** in the header, makes it last the whole item. To lengthen one afterwards, choose it in the Inspector, go to the frame it should reach and press **Extend to here** (in the Inspector or the header): it stretches to that frame, forwards or back. **Whole item** makes it last the whole item. In the timeline, a track's **paint drawer** (the brush button in its header, or Alt+P) shows every stroke as a bar over its frames: drag a bar's end to lengthen or shorten it, its middle to move it (see [Timeline](help:panel/timeline)).

## The brush

In the Inspector's Paint section: **Size** (pixels of the picture), **Hardness** (how much of the brush is solid before its edge fades), **Opacity**, **Spacing** (how far apart its dabs are, as a share of its size), what a pen's **Pressure** changes (size, opacity, both or neither), and the Color tool's **Color**. The brush is kept on this machine.

## The strokes

The Inspector lists the item's strokes in the order they are painted: each its tool, its frames, and an eye to hide it. Click one to choose it; **Ctrl-click** several. **Remove** takes the chosen ones away.

**Follows** rides a point or plane tracked in the Tracking panel: from the frame the stroke was painted on, it moves with what is tracked (a plane also turns and scales it), so it stays where you painted it, offset from the tracked feature; a clone's source moves with it.

**Group** makes the chosen strokes a group: a row of its own with its strokes under it. A group can be hidden at once and can follow a tracker: each of its strokes moves with it from the frame that stroke was painted on, so a whole clean-up rides one track. **Ungroup** keeps the strokes.

The strokes are kept beside the project, in its "Paint" folder; the project names the version in use, so undo goes back through them.
