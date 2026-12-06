# Multicam

A multicam clip ties a take's cameras together in time, each an angle, so you can cut between them. Making one, cutting it in, and switching angles are each a few keys.

## Making a multicam clip

Choose the clips of a take in a bin (two or more), then **Clip ▸ Multicam** (or the bin's right-click ▸ Multicam):

- **By waveform** lines them up by matching their sound. It works in the background; the multicam clip appears when it is done.
- **By timecode** lines them up by their timecode.
- **By in marks** or **By out marks** lines them up by each clip's mark (a clap, a tail slate).

Each chosen clip is an angle of its own. The multicam clip appears in the bin right after the first clip, named for what the clips' names share with (mc) after it, and marked MC with its number of angles. See [Sync and multicam](help:panel/sync) for the details of each way, and for the Sync panel, which does a whole shoot at once.

Putting sound to picture is a different thing, with its own menu: **Clip ▸ Sync**.

## In the source monitor

Double-click a multicam clip to load it like any clip. While it is loaded, the source monitor's header has two lists:

- **Picture**: the angle shown, and the one an edit cuts in. ↑ and ↓ turn to the previous or next angle.
- **Sound**: where its sound comes from. It follows the picture until you choose an angle here; then that angle's sound is what you hear, what the waveform shows and what an edit puts on the sound tracks, whatever the picture.

**Show every angle at once** (the first button in the header) puts each angle in its own tile. A tile's number, or a click on it, chooses the angle.

A multicam clip has every sound track any of its angles has. Two cameras with A1 and A2 each make a multicam with A1 and A2, each piece playing them from its own angle. In the timeline's source column, each source track's button has a stripe in the color of the angle it will cut in.

## Cutting it in and switching

Mark and cut a multicam clip like any clip: each piece keeps the angle it was cut in with.

With the cut in the record monitor, **Sequence ▸ Multicam ▸ Multicam grid** shows every angle in tiles on the source monitor, in step with the cut:

- **Playing:** a tile's number, or a click on it, cuts there and switches. The first one starts a live pass; stopping keeps it as a take (one undo step), and Esc drops it.
- **Stopped:** a number or a click switches the piece under the playhead; with Ctrl it cuts there first.
- **Shift** and a number switches every piece between the marks.
- **↑ ↓** preview another angle: Enter keeps it, Esc goes back.

A piece's right-click ▸ **Angle** in the timeline switches that piece without the grid.

See [The monitors](help:panel/monitor) for the grid's bar, takes and the live pass latency.

## Sound follows picture, unless you say otherwise

A switch changes the tracks whose **selectors** are on in the timeline. A sequence starts with every selector on, so switching moves picture and sound together. Turn a sound track's selector off and a switch leaves its sound alone; turn the picture's off and only the sound changes.

## Seeing which angle is where

Every multicam piece in the timeline has a band along its top in its angle's color (the color of its tile), sound pieces too. Where a sound piece plays another angle than the picture over it, a line in the picture's angle color runs under its own band for as long as it does, with a small square where that begins.
