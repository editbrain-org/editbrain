# Masks

A mask keeps part of a picture item and drops the rest. An item's mask is a stack of up to eight shapes, each a rectangle, an ellipse, a spline (a curve drawn point by point), a polygon, or a track matte (another picture track's alpha or brightness). Each shape meets the ones above it in the stack: **Intersect** (kept where both keep), **Union** (where either keeps), **Subtract** (what is above, less this) or **Replace** (this alone), at an opacity, and can be inverted. Its edge fades **Feather inside** pixels inside it and **Feather outside** pixels outside it.

## Adding a mask

Choose one picture item in the timeline (or park the record monitor on one) and open the Inspector's **Mask** section. **Add ▾** adds a **Rectangle** or **Ellipse** (half the picture, in the middle), starts drawing a **Spline** or **Polygon** with the pen, adds the picture track above as a **Track matte**, adds an **Automatic mask** (below), or adds a **Chroma**, **Luma** or **Difference key** (the [Keyer](help:panel/keyer) panel sets it). An item that had the one rectangle or ellipse mask of earlier versions shows it as the stack's first shape.

Click a row in the stack to choose it: its settings show under the list (center, width and height, or a spline's scale; rotation; a rectangle's rounded corners; the two feathers; what it follows), and it shows on the record monitor with the mask tools in the monitor's header.

## On the monitor

The engine draws the chosen shape over the picture: its outline in blue, its feather's inner and outer edges fainter, its points white (a corner smaller than a smooth point), a spline's handles, and its center. The tools:

- **Select:** drag a point, a handle or an edge; drag inside to move the whole shape (with Ctrl, to scale it); just outside it to turn it; a corner of a rectangle or ellipse to resize it. Alt-click a point to make it smooth or a corner. Double-click an edge to put a point there. Delete takes out the point last clicked.
- **Add point:** click an edge to put a point there, the curve unchanged.
- **Pen:** click to put a point, drag as you click to pull its handles out; click the first point again, or press Enter, to close the shape. Esc drops it.
- **Rectangle**, **Ellipse:** drag a box.
- **Feather:** drag from an edge outwards to widen the outer feather, inwards the inner; with Alt on a point, that point's own (a feather wide on one side of a shape and tight on another).

Each drag plays as it goes and is one undo step. **Esc** puts the tools away.

**Matte view** (in the tools, and the monitor's right-click menu): **Picture** as it lands, **Matte** the item's mask in black and white (what it keeps white), **Over** the picture with what the mask takes away tinted red. It is the monitor's only: renders and stills are as they land.

## Keyframes

**Auto-key** (in the tools) keys what a change moves at the playhead: a shape's points, center, size, rotation, feathers. It is on by itself for a shape that has keyframes. Off, a change to a keyed setting moves its whole curve, every key by as much. A point added to a keyed shape is added to every key, at the same place along its edge. **Onion** draws the shape at its keyframes either side of the playhead, orange before and green after. The keyframe diamonds in the stack's settings work as the Inspector's others do.

## Following a track

A shape's **Follows** rides a point or plane tracked on its clip in the Tracking panel: from the frame it was chosen at, a point track moves it with the point, a plane track corner-pins it. Its own keyframes ride on top, so a hand-made correction stays where the track takes it.

## A color window

In the Color panel (this use), **Window** keeps the correction inside one of the item's shapes. **Inside** and **Outside** choose which set of wheels you are on: the correction inside the shape, or another outside it, mixed over its feather. A shape used as the window grades only: it no longer cuts the picture (the Inspector's stack says so on its row). **Isolate** puts an adjustment layer over the item with an ellipse as its mask: a second window, corrected in the Color panel once it is chosen.

## Automatic masks

An automatic mask is made by a model from your clicks: it finds the object you click and follows it through the shot. The model (SAM 2.1, from Meta) runs on this machine; nothing is sent anywhere. Its mattes are kept in the library that holds the clip's media (its mattes folder), beside the footage, and nothing cleans them away. It is set up once (Settings ▸ Generative AI ▸ Automatic masks: installed).

- **Click the object.** Choose **Auto mask** in the mask tools (or **Add ▾ Automatic mask**) and click the object on the record monitor: its matte on that frame comes at once (green marks are your clicks on it). Click again to add more of it; **Alt-click** what isn't it (orange). Click a click to take it away. Use **Over** in the matte view to see what it keeps.
- **Propagate.** Choose what to follow it over, **Marks**, **Item** or **Shot**, and press **Propagate**: it goes through those frames in the background, saying roughly how long it will take, and the item in the timeline fills a strip along its foot as frames are done. It waits while you play. **Stop** keeps what it has done.
- **Where it drifts,** go to that frame and click again, then Propagate: it goes from there both ways only as far as the frames you clicked before (each clicked frame shows as a green tick on the item), so the rest stays as it was.
- **Refine** it in the Inspector: **Grow/shrink** (pixels of the picture; below 0 shrinks), **Soften** its edge, **Gamma** (above 1 keeps more of a soft edge), and **Steady**, which blends each frame with its neighbors where the edge flickers. **Clear** takes away its clicks.
- **Freeze to a matte** writes it, as it plays, to a matte file in the library's mattes folder and puts a frozen matte in its place: it then plays without the model. Undo makes it automatic again.

An automatic mask combines in the stack like any shape: intersect it with a drawn shape to keep it to part of the picture, or use it as the Color panel's **Window** to grade one person. **Settings ▸ Generative AI** chooses the model (**Small** is faster; **Base plus** is closer at the edges) and how much of the card it may use.

When the production's AI level is **No AI** (AI ▸ AI in this production…), automatic masks are off: the tool is dimmed, the Inspector says why, and an automatic mask plays nothing. Frozen ones still play.

## Keys

A key is a source of the mask too, set in the [Keyer](help:panel/keyer) panel: a chroma key takes a green or blue screen away, a luma key keeps a band of brightness, a difference key keeps what differs from a clean plate. In the stack it combines like any shape: a rectangle set to **Intersect** above it is a garbage matte (the key kept inside it), an ellipse set to **Union** below it a holdout (kept whatever the key says). The Keyer adds both in one click. Its row in the Inspector says what it does and opens it in the Keyer.
