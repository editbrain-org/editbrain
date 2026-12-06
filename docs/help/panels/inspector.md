# The Inspector

A tool on the tool strip, shown over the bins: where the chosen picture items go and how they land on what is below (Window ▸ Tools ▸ Inspector, a picture item's right-click ▸ Picture ▸ Show in the Inspector, or Ctrl+Shift+I). It shows every picture item chosen in the timeline, else the top picture under the record monitor's playhead on the selected tracks, and follows the playhead whenever play stops.

**A clip's own Transform.** Load a clip in the source monitor and click that monitor, and the Inspector shows the clip itself: its line at the top says so, and only Transform applies. What you set there is kept on the clip: the source monitor shows it, and every cut from that clip plays with it, in every sequence, the ones already cut too. A cut's own Transform still works as ever and goes on top of the clip's, so a clip at 50% under a cut at 200% shows at its first size. Position and anchor are in the clip's own pixels, so a move is the same share of the picture in a sequence of any size. Click the record monitor or the timeline and the Inspector is back on the cut. A subclip follows its clip until you give it its own. It has no keyframes and no handles on the source picture; a title, a color and a multicam group have none (set a group's on each angle's clip).

**Every section's header is always there; those that don't apply are grayed** (hover for what they are for). A picture clip has Transform, Mask, Paint, Stabilize (a clip that plays from a file), Track matte (with another picture track to take it from), Border and shadow, Compositing and Effects; a sound clip has Inserts; a caption cue has Caption; Speed is there for any clip. Choose a picture and its sound together (a click with linked selection) and you have both kinds', each acting on its own clips. With nothing chosen and nothing under the playhead, every section is grayed and it says so.

**Sections are folded**, but Transform (and Caption) and any section with something set: click a section's header to open or fold it, and it stays that way for every clip until you change it. A folded section that holds something set has a **dot** after its title; hover over it for what (opacity 50%, Blur, 3 strokes). A section is made the first time it opens, so the Inspector opens quickly. Add a mask or an effect and its section opens.

**Speed**, first: the chosen pieces' speed in percent, Backwards, how frames between the clip's are made and what sound does at a speed. **Remove speed effect** puts them back at 100%. A speed set here keeps the item's length; Speed… (the clip's right-click) can keep what plays instead. See [Speed changes](help:task/speed).

**Inserts**, after Speed, with one sound clip chosen: the effects its sound goes through, in its own time, before its level and fades, so a trim doesn't change how it sounds (its track's inserts are on its strip in the [Audio Mixer](help:panel/mixer)). Each row: its on switch, its name, its latency if it has any (made up, never out of step), and **Edit**, which opens its settings ([EQ](help:panel/eq), [Noise Reduction](help:panel/noise_reduction) or [Insert settings](help:panel/insert)); right-click a row to move it up or down, compare, save the chain as a preset or remove it. **+ Add insert** puts one on: a chain preset (Dialogue clean-up), any of editbrain's effects or an [audio plugin](help:task/plugins), searched by name. A plugin's row shows its maker and format, and a banner when it stopped (**Reload**) or isn't on this machine (**Replace…**). Noise reduction usually belongs here, on the clip: each take has its own noise.

**Caption**, with one caption cue chosen in the timeline: its style (the track's, or one of its own: click to choose, or Caption styles… to change them) and its place, the bottom center of its lines across and down the frame in %, typed or dragged on the record monitor; **Its style's place** puts it back. Inside 10% to 90% is title-safe; outside it the cue is warned of. See [Captions](help:panel/captions).

**Transform**, built into every item and doing nothing until changed:

- **Position:** how far the picture moves from where it is placed, in the sequence's pixels (x right, y down).
- **Scale:** X and Y in percent; the **chain link** beside them, lit, locks them together so either sets both; click it to give each its own.
- **Rotation:** degrees clockwise, about the **Anchor**.
- **Anchor:** the point it scales and turns about, in pixels from the placed picture's center.
- **Flip** mirrors it left to right, **Flop** upside down.
- **Crop:** percent of the picture cut off each side, before it moves. Cut edges are softened by a pixel once the picture is moved, so they don't stair-step.

**Border and shadow**, for a picture smaller than the frame (a picture-in-picture), all in the sequence's pixels whatever its scale:

- **Corners:** their radius; the picture, its border and its shadow are all rounded.
- **Border:** tick it to turn it on. Its **Width**, its color (click the swatch), its **Opacity**, and its **Place**: Outside the picture's edge (the default, covering none of it), Center on the edge, or Inside it.
- **Drop shadow:** tick it to turn it on. Its color (black at first), **Opacity**, **Distance** and **Angle** (degrees clockwise from the right: 45 falls down and to the right; it stays put as the picture turns, as a light would) and **Softness**, how wide its edge fades.

The border and shadow land as Normal whatever the blend mode, which is the picture's alone; opacity fades them all. On a title (or a color clip, bars, a leader: anything drawn with its own transparency) only the shadow applies, and it follows the letters: their shape blurred by its softness, moved by its distance, after the item's Transform. The Title tab's own shadow is the text's; this one is the whole item's, the same as a picture's.

**Compositing**, how it lands on what is below:

- **Opacity:** 100% covers what is below; less lets it through.
- **Blend:** Normal lays it over; the others mix it with what is below by their math, grouped: darken (Multiply, Color Burn …), lighten (Screen, Add …), contrast (Overlay, Soft Light …), difference and the color modes (Hue, Saturation, Color, Luminosity). Opacity applies after the blend.
- **Alpha:** a picture with its own transparency (a title) uses it; Ignore it makes it solid, Invert it swaps what shows.

**Keyframes:** each setting that can change over time has controls at its row's right. The **circle** adds a keyframe at the playhead, or takes off the one there: hollow, it turns solid when the playhead is on a key. **◀** and **▶** go to the previous and next key. **S** solos the setting in the item's track's keyframe drawer (in the timeline, under the track), so the drawer shows only that line; click it again for every line. Once a setting has keys, the value shown is the one at the playhead, and changing it sets a key there. With several items chosen the keyframe controls are off.

Every number has a slider beside it: drag the slider or the setting's name (Shift finely), or turn the mouse wheel over any of them, a step a notch (Shift a tenth, Ctrl ten). It is seen as it goes and kept as one undo step. Typing a number is one step, and goes past a slider's ends if you need it to; double-clicking a name or slider puts it back. With several items chosen, a setting they differ on is blank: setting it gives every one of them that value.

**Blend in linear light** (the panel's right-click) is a setting of the sequence: its blends work on light as it is rather than on the gamma-encoded values most editors blend (the default). Linear light makes dissolves and Add look the way light mixes; Multiply and Screen give their usual look only without it.

With one item shown, the record monitor shows its outline while stopped: drag inside it to move the picture, a corner to scale it (Shift: width and height each their own), just outside a corner to turn it (Shift: by 15 degrees), an edge's amber mark with Alt to crop that edge, the anchor's cross with Ctrl to move it, the picture staying put. The numbers here follow.

**Mask**, what of the picture is kept, moving with it: a stack of up to eight sources (rectangles, ellipses, splines, polygons, track mattes, automatic masks, keys), a row each with how it meets those above (**Intersect**, **Union**, **Subtract**, **Replace**), **Invert** and its opacity. **Add ▾** adds one; click a row to see its settings (center, size or scale, rotation, corners, the feather inside and outside, **Follows** a tracked point or plane) and to draw and change it on the record monitor with the mask tools. **Remove** takes the chosen one out; the section's reset takes the whole mask off. See [Masks](help:task/masks).

**Paint**: the brush and the item's strokes (painted fixes: a wire, a dust spot, a quick matte). **Paint on the monitor** shows the paint tools; the strokes are listed in the order they are painted, with their frames, an eye to hide them, **Extend to here**, **Follows** a tracked point or plane, and **Group** to hide or move several together. See [Painting](help:task/paint).

**Stabilize**: steadies a handheld shot. **Analyze** finds how the camera moved (in the background); then **On** (off: as it was), **Mode** Smooth or Lock, **Smoothness**, **Strength** (keyframeable), **Framing** Crop or None and **Most zoom**. See [Stabilizing](help:task/stabilize).

**Track matte**, another picture track that says what of this one is kept: **From** a track of the sequence (None for no matte); **Read by** its **Alpha** (kept where that track has a picture: a title's letters, a shape), **Alpha inverted**, **Luma** (kept by its brightness, white all, black and nothing none) or **Luma inverted**. That track's picture is drawn alone, with its own Transform and effects, and is not shown itself while anything takes a matte from it (its lane dimmed), unless **Show it too** is ticked (Show the matte track too, a setting of that track); its track header says **matte**. A sequence has at most four. Remove the track matte (the panel's right-click, Effects ▸ Mask or the item's) puts it back.

**Effects**, done to the picture after its color correction and before its Transform, top to bottom. Adding one brings the Inspector's tab forward (Settings ▸ Editing ▸ Show the Inspector when an effect is added turns that off). **+ Add effect** (or Effects ▸ Picture effect, or a timeline item's right-click ▸ Effects) puts one at the end:

- **Blur:** a Gaussian blur; its **Radius** in pixels and its **Direction** (both ways, across, or down).
- **Sharpen:** an unsharp mask; its **Amount** and **Radius**.
- **Vignette:** the edges darkened (a negative **Amount**) or lightened; **Size** is where it starts, **Feather** how gradually, **Roundness** from the frame's shape to a circle.
- **Mosaic:** square cells of one color, each **Cell size** pixels.

Each effect's box turns it off and on; ▲ ▼ move it earlier or later; ✕ takes it off; **Remove all effects** takes them all off. Sizes are in the sequence's pixels before the Transform scales the picture, so a blur scales with it. An item with effects shows **fx** at the top right of it in the timeline (**fx off** when they are all turned off). An item has at most eight. Chosen items with different effects show only that: Remove all effects, or Paste settings, makes them the same.

**OpenFX**, last: effects from OpenFX plugins installed on this machine, for one picture clip. **Add effect…** lists the plugins by the group each one names; a plugin editbrain can't run is grayed, with why. Each effect has its plugin's own settings as rows, **On** to turn it off without losing it, **Earlier** to apply it before the one above, and **Remove**. They are applied after everything else of the clip (its correction, effects, mask and Transform), before it lands on what is below.

Some plugins work on two pictures (a merge, a distortion by a map). Their second picture is whatever lies under the clip on the tracks below, and the effect says so under its name; to give it a different picture, put that picture on the track below.

A plugin is far slower than playback, so its effect is never worked out while you play. It is in every export, timeline render and picture file whatever you do. To see it while playing, the clip has to be rendered: the section says so with **Render now**, the render bar marks the stretch, and background rendering does it by itself when it is on. Until then the clip plays without the effect.

**Scan for plugins** looks through the OpenFX folders again (the folders in `OFX_PLUGIN_PATH`, and the system's: `/usr/OFX/Plugins` on Linux, `/Library/OFX/Plugins` on a Mac, `Common Files\OFX\Plugins` on Windows). Each plugin runs in a process of its own: one that crashes stops that render and says which effect it was, and nothing else.

**Right-click** a section (its header or anywhere in it) for that section's own commands (its reset, Transform's flips and Lock scale, Effects' Add and Remove, and so on), Fold this section or Open this section, and Copy and Paste settings. On a setting's name or slider the menu starts with that one setting's reset. The ⋯ button, and a right-click outside every section, give the whole panel's menu.

**Copy and paste settings** (Edit, the panel's or a timeline item's right-click): **Copy settings** (Ctrl+Alt+C) takes the chosen item's settings, **Paste settings** (Ctrl+Alt+V) puts them on every item chosen, one undo step. **Paste settings…** asks which: Transform and crop, mask, border and shadow, effects, opacity and blend, color correction (a look LUT is left off items whose library hasn't got it), sound level and pan; Paste settings then pastes those until you choose again. A picture's settings go onto the chosen pictures, a sound's onto the chosen sound.

The Inspector's settings play live, while playing too. For a single item, the link at the top opens its correction in the Color tab.

See [The Color panel](help:panel/colour), [The timeline](help:panel/timeline).
