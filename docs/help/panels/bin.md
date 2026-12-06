# A bin

A bin's clips and sequences, as a list or as frames. Its header has **List** and **Frames**, the frame size and the bin map (in frames), **Sort** and **Arrange** (their menus), Ingest and New sequence.

## As a list

A row for each clip and sequence. Click a column's title to sort by it, drag it to move it, right-click a title to sort by that column (either way) or hide it, and for the list of columns and New field, a column of the project's own. Click a chosen cell (or F2) to type into it. The **Characters** and **Shots** columns say who is in each take and its kinds of shot, from the faces found (the [Characters panel](help:panel/people)).

## As frames

A picture of each clip, placed freely: drag frames to arrange them, and they snap near each other (hold N to place freely). Ctrl+wheel or the slider sizes them; drag a chosen frame's corner to give it its own size.

- **Stacks:** drop a frame on another, or Ctrl+G, to stack takes. A stack has rounded corners and an outline in the stack color (Settings ▸ Interface colors ▸ Stack); F2 on a closed stack names the stack itself.
- **Billboards:** a cover for a stack, saying what is in it. Choose the stack and press Ctrl+B (Bin ▸ Stack ▸ Billboard…, or the stack's right-click): type its text and choose what it shows, a color (the clip colors, or Other… for one of your own) or the bin frame of one of the stack's own clips, darkened so the text reads. The text is centered and as large as fits, on up to three lines; it is the stack's name, so F2 changes it. The stack's count stays on it. Opened, a stack's billboard is first in its row as a heading: it is not a clip, so it is never chosen, loaded or cut in, and a double-click on it opens the Billboard window to change it. In the list a folded stack with a billboard shows the billboard's text as its row, its color as a chip. Remove billboard takes it off, and the stack shows its top clip again; unstacking drops it with the stack; if the clip whose frame it shows leaves the stack, it shows the top clip's. A billboard is part of your own view of the bin, as stacks are.
- **Sequences** show the frame their topmost picture plays at their start, and a small timeline of their tracks along the bottom of it, picture above sound; edited, they show the change.
- **The bin map** (a mini map, or overview; Alt+M, or the Map button): the whole bin in small over a corner of the frames, each clip's tile its picture outlined in its color (a plain block when too small to make out), the part in view marked. Click or drag in it to look elsewhere; drag its free corner to size it, its edge to another corner to move it there. It is one setting for every bin. Click the count (or Enter) to open a stack; Alt+→ and Alt+← load its next and previous takes into the source monitor without opening it.
- **Notes, documents, images:** Ctrl+Alt+N notes the chosen clip (at its mark in, if it has one). Drop files or links on a frame to keep them with the clip (a picture too: dropped anywhere else in the bin, a picture comes in as a still clip); the icons on a frame open them.
- **Tidying:** right-click chosen frames (lasso them, or Shift-click) for Arrange: In a row, In a column or As a grid, from the group's top-left; Sort by a column, the frames swapping among the places they hold; Straighten, each onto its nearest grid place with nothing reordered. Right-click an empty spot for Sort and tidy (the whole bin from its top-left, no gaps, as many across as it is now, in its present order or by a column) and Straighten for every frame. Frames in the way move aside. Each is one undo step: Ctrl+Z takes back the latest tidy or edit, in the order they were made, and Redo makes it again; Put back as they were takes back this bin's last tidy whatever came after. All are in the Bin menu too, with no keys of their own (give them keys in the Keyboard panel), and scripts run them by name (bin.arrange_row, bin.arrange_column, bin.arrange_grid, bin.sort_frames, bin.tidy, bin.straighten).
- **Subclips:** Alt+S makes a subclip of the source monitor's clip between its marks. Alt-drag a frame to leave a subclip copy where you drop it.

## Versions of a sequence

Right-click a sequence and choose Duplicate (Ctrl+D) to make a new version of it: a copy beside it, named with the next version number and ready to rename. Every version stays linked to the one it came from, whatever it is called, so versions can be compared later; stack them (Ctrl+G) to keep them together. New ▸ Sequence… makes an empty sequence linked to no other.

## Using clips

Double-click a clip (or Enter) to load it into the source monitor (at its mark in, if it has one), a sequence into the record monitor; Alt+double-click a sequence (or its right-click Load in the source monitor) to cut from it into another. Drag frames or rows onto the timeline to cut them in where you let go (by Overwrite or Insert, as the timeline's button says; Ctrl for the other: see the timeline's Dragging), or Alt+V and Alt+B for a storyboard edit. Drop files from the desktop on the bin to ingest them into it.

Ctrl+Shift+N in a bin makes a new sequence there, its size and frame rate chosen in a dialog.

Delete deletes the chosen clips and sequences, after asking (undo brings them back); their media and the library are never touched. See [Clips and bins](help:task/shared-projects). F2 renames the chosen one. Ctrl+Shift+T sets the chosen clips' frames to their mark in.

## Files coming in

Files ingested into a bin, by dropping them on it or with Ingest, show at its foot at once, a row for each with a bar for how far it has got: waiting, coming in, or, for a long-GOP file cut at once, its clip already in the bin and its copy being made. Each becomes a clip in the bin when it is in. A file that didn't come in stays, its row saying so (its tip says why), until you deal with it; right-click a row to Cancel one still coming in, or Try again or Remove one that didn't come in. The jobs of every bin, and transcription, faces and proxies, are in the activity indicator at the right of the status bar.

## Right-click

On a clip (with the others chosen, if it is one of them): load it, rename it, add a note, Set thumbnail by in mark (its bin frame at its mark in); a subclip from its marks, cutting the chosen in storyboard order, Stack (stack, unstack, put on top, make or change its billboard, remove it, next and previous take), Channels, what its sound tracks are (Mono, Stereo pair, 5.1 by order, or what the file says), Color (none, a color of the rainbow or any other, or back to the color clips start with, set in Settings ▸ Editing: drawn round each frame, on the bin map and in the Color column), Alpha (for a shot with its own transparency: Straight, Premultiplied, Ignore, Invert), and Input color…; Sync ▸ (By waveform, By timecode, By marks, Sync mode, Sync panel…) to put sound to picture, and Multicam ▸ (By waveform, By timecode, By in marks, By out marks) to make a multicam clip of the chosen clips (see [Sync and multicam](help:panel/sync)); under Clip, also Clip gain…, Sound tracks that play… and Set thumbnail to the middle; on a color clip, Color… to change it; Sort and Arrange; Delete…, or take it out of the bin. On a sequence: Duplicate, Compare…, Sequence settings… and Match it to a clip. Where there is no clip: select everything, ingest, list or frames, the bin map, New field…. Then, anywhere in the bin, New: Color…, Bars and tone, Countdown leader, Silence, Adjustment layer or Particles…, made in this bin. Bin ▸ New, cut in also cuts one in at the record monitor's playhead.

Clip ▸ Input color ▸ Input color… says what the chosen clips were recorded as, when it is not what their files say (a camera's log, a LUT): see [Color](help:task/colour).

A clip with its own transparency has a small checkerboard in its frame's corner, and the Alpha column says how it is read; Clip ▸ Alpha changes that: see [Shots with their own transparency](help:task/alpha).

A version of a shot that came back from Nuke or Fusion has the app's name in its frame's corner, and the Script column says the same: the script that made that version is kept with it. Right-click ▸ Clip ▸ **Open its script in Nuke** (or Fusion) writes it out again and opens it: see [Effects shots](help:task/shots).

## Someone else's bin or sequence

A bin someone else has (red) opens read-only, with a banner over it saying who, and Ask … for it: play, mark and cut from its clips; what would change it is grayed in the menus, naming them. When they close it the banner says so, with Open for editing.

A sequence someone else has shows its name in red (and in the Held by column). It opens in the source monitor, to cut from, never in the record monitor. Its right-click: Open in the source monitor, Duplicate into a bin of mine… (your own copy, a new version in its family), Ask … for it, Compare…. Any sequence's right-click has Duplicate into a bin of mine… too. See [Working together](help:task/projects).

See also [Cutting](help:task/cutting), [Bringing in media](help:task/ingesting).
