# The Color panel

A tool on the tool strip, shown over the bins: the correction of the picture under the record monitor's playhead (the tool strip's **Color**, Window ▸ Tools ▸ Color, or the Color layout, Ctrl+Shift+C). It corrects the item chosen in the timeline when one alone is chosen, else the top picture under the playhead on the selected tracks, and follows the playhead whenever play stops.

At the top, what it corrects, and which way:

- **This use:** that one use of the clip; its other uses keep their own. **Copy to other uses** gives every other use of the clip in the sequence the same. **Copy** and **Paste** carry a correction to any other clip: Copy takes the one you are editing; choose the clips to give it to in the timeline (or park on one) and Paste, one undo step. Each keeps its own from then on. Both are in this panel's menu and a clip's right-click ▸ Color too.
- **Track:** everything on the item's track, after each item's own correction: a correction for a scene, or for the whole sequence on a track of its own.

Then the controls, in the order the picture goes through them:

- **Lift, Gamma, Gain, Offset:** four wheels. Drag a wheel's puck towards a color to push that part of the picture towards it (lift the shadows, gamma the middle, gain the highlights, offset all of it alike), as the vectorscope shows it; the slider under it is its brightness, and its red, green and blue are typed below.
- **Contrast** about its **Pivot** (the level that stays put), **Saturation**, **Temperature** (warmer, cooler) and **Tint** (magenta, green), each a slider with its value typed beside it.
- **Look:** a LUT applied last, over the corrected picture. The list holds the LUTs in the media's library; Import a LUT file… copies one in and asks what picture it was made for, Rec. 709 or ACEScct. **What this look is for…** changes the answer, for every use of that look.
  - A look made for Rec. 709 is applied to the picture as a screen shows it. In an ACES project that goes by way of the output transform and back, and what is brighter than white is lost; the panel says so.
  - A look made for ACEScct is applied to an ACES project's picture as it is. With ACES off it is refused.
  - An adjustment layer's look is kept in the project's own library, not a clip's. On a layer over the whole cut it is the show's look: over every shot's own correction, in renders and output, and trimmed, turned off or keyframed like any item.
- **Bypass:** the picture without the correction, kept as it is to turn back on.
- **Reset all:** no correction.

Under those, three sections that open with a click on their name. A dot beside a folded one says something in it is set.

- **Curves:** eight curves, chosen above the graph. Click the line to add a point and drag it; right-click a point to remove it; double-click one to put it back where it changes nothing. **Master**, **Red**, **Green** and **Blue** map brightness in to brightness out, drawn over the frame's histogram. **Hue / Hue**, **Hue / Sat** and **Hue / Luma** change one hue (the colors run along the foot of the graph): turn it towards another, make it more or less colorful, brighter or darker. **Luma / Sat** makes the picture more or less colorful by how bright it is: pull the left end down to take color out of the shadows.
- **Ranges:** the picture split into **Shadows**, **Midtones** and **Highlights**, each with a wheel and sliders of its own. The graph shows the three over the frame's histogram; drag a dashed line (or the sliders under it) to move where shadows end and highlights begin, and **Fade** to set how gradually one gives way to the next.
- **Secondaries:** up to four, each a correction for one color alone. **Pick**, then click that color on the record monitor (or drag a box over it): a secondary is made that takes its hue, saturation and brightness, softly. Widen or narrow what it takes with the rows under it; **Invert** corrects everything else instead; **On** turns it off without losing it.

**S** beside a range or a secondary solos it: the record monitor shows, in black and white, how much of each pixel it takes. White is all of it, black none. Use it to set a range's edges, and leave it on while you move that range's wheel to see which parts of the picture you are about to change. S again turns it off; it also goes when you move to another clip. A solo is never saved and is never in a render.

The histogram behind the curves and ranges is the frame before this correction (its brightness; behind the Red, Green and Blue curves, that channel's own, in its color), because that is what the ranges and secondaries read: it stays put while you grade. The Scopes panel shows the result.

The picture goes through all of it in this order: the wheels and sliders above, the curves, the ranges, the secondaries, then the look.

A drag is seen as it goes, on the monitor and the scopes, and kept as one undo step on release; Shift drags finely; double-click puts a control back (a wheel's color to neutral, its brightness kept). A typed number is one step. You can correct while playing.

Its commands are in Effects ▸ Color.

See [Color](help:task/colour), [The Scopes panel](help:panel/scopes).

**Window** (this use): keep the correction inside one of the item's mask shapes; **Inside** and **Outside** choose which set of wheels you are on (outside has no look of its own). The shape then grades only, cutting nothing. **Isolate** adds an adjustment layer over the item with an ellipse mask: a second window. See [Masks](help:task/masks).
