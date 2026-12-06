# Titles

A title is text the engine draws over the tracks below it. Cut in, it is a clip like any other on a picture track: trim it, move it, put a dissolve on it.

For more than a line or two of text (layers, keyframes, rolls and crawls, presets, title files), use the Titler: Sequence ▸ Titles ▸ New Titler title, or File ▸ Import ▸ Title file…. See [The Titler](help:panel/titler).

## A new title

Park the record monitor where the title should start and press **Ctrl+T**. The title is made in the bin used last and cut in there for 5 seconds, on the track above the highest with picture at that point (a track is added if there is none), as one undo step. Its text is chosen: type to replace it, and press Enter.

With no sequence in the record monitor, Ctrl+T makes the title in the bin and edits it on the source monitor; cut it in like any clip, with V or B.

## Editing a title

Double-click a title in the timeline to edit that use of it, on the record monitor, parked on it; double-click a title clip in a bin to edit the clip on the source monitor. Each use cut in keeps its own copy: changing one changes no other, and changing the clip changes only what is cut in from it later.

A title is edited while stopped. Its frame, a handle at each corner and its anchor (a cross) are drawn over the picture, never into it:

- **Move it:** drag inside the frame.
- **Scale it:** drag a corner's handle; with Shift, one direction at a time.
- **Rotate it:** drag just outside a corner; with Shift, by 15 degrees.
- **Move its anchor**, the point it scales and turns about: Ctrl+drag the cross. The title stays where it is; the anchor snaps to the corners, the edges' middles and the center.

Double-click inside the frame to type there. The keyboard types as in a text field, J, K, L and Space too, until Enter or a click elsewhere; Shift+Enter makes a new line, and Esc puts the text back as it was. A run of typing is one undo step, as is each drag.

The rest of the look is in the [Title panel](help:panel/title). Play, Esc on the monitor, or Done stops editing.

## Guides

Right-click a monitor's picture for its Guides menu: the safe areas (action 93% and title 90%, or the older 90% and 80%), a center cross, and the frame of another aspect (2.39, 1.85, 4:3, or the social 9:16, 4:5 and 1:1) with what is outside it shown dim or solid black, to see what a crop will keep. **Ctrl+Shift+G** turns the active monitor's guides off and back on as last set. Guides are drawn over the monitor only, never into a render; each monitor keeps its own.

## A delivery matte

For a master that should carry its bars, such as a 2.39 letterbox in a 16:9 frame, choose **Sequence ▸ Delivery matte** and an aspect (2.39, 1.85, 4:3, 9:16, 4:5, 1:1). Black bars outside that aspect's frame go over the whole sequence, on a track of their own above the rest, as one undo step; unlike the guides, they are part of the picture and render. Choosing another aspect changes the same matte; **None** takes it off. It is an item like a title: trim it, or dissolve it in and out.
