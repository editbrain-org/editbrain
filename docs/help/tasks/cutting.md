# Cutting

Cutting is three-point editing: two marks on one monitor and one on the other say where a piece of a clip goes.

## Splice and overwrite

Load a clip in the source monitor and mark it; put a mark in on the record monitor (or just park the playhead there). Then:

- **V, splice in:** the clip goes in at the record in, and everything after it moves later.
- **B, overwrite:** the clip replaces what was there; nothing moves.

How the marks are read: any three marks will do. The length is the record in to out when both are set (with all four, the source out is not used), else the source in to out. An in not marked is backtimed from its out (the source's from its out when the record marks give the length), else it is that monitor's playhead. Afterwards the record playhead goes to the end of the new piece and the record marks clear, ready for the next.

**Sync point overwrite** (Edit menu) lines the two playheads up instead: park the source on a frame and the record on the frame it belongs on, and that source frame lands on that record frame. What it replaces runs from the record in to the record out; an end with no record mark is the source mark there, and with no mark at all it is the edit on that side of the record playhead on the tracks whose selectors are on, so with nothing marked it fills the clip the playhead is parked in. Where the source hasn't that much, it fills as far as the source goes and the status bar says so. It has no key until you give it one (Settings, Keys).

Nothing is cut in longer than its source. If the marks ask for more than the clip has from its in (record marks further apart than the clip is long, say), the edit is refused and says how many frames the source has and how many were asked; nothing changes and the marks stay, so move one and cut again. A still goes in at any length.

Or drag the source monitor's picture onto the timeline: its marked piece lands where you let go, shown as a ghost as long as it is while you drag. Its picture, or its sound if dropped on a sound track, goes onto the track under the pointer and the rest as many tracks on (dropped on V2: V2 and A2); the patch, the track selectors and the record marks don't change a drag (they are for the keys). It goes in by Overwrite or Insert, as the button under the timeline says, Ctrl held for the other. Where it can't go (a locked track it would land on, or an insert that would push a locked track), it says why before you let go and nothing changes. See the timeline's Dragging.

The first clip into an empty sequence of another size or rate asks whether the sequence should match it; Settings ▸ Editing ▸ First clip of another format sets that to ask, always match the sequence, or always keep the sequence's format.

## From another sequence

A sequence can be the source too: drag it from a bin onto the source monitor, or right-click it in a bin and choose Load in the source monitor (or Alt+double-click it). The timeline then has a Record and a Source tab above it: click Source (or Timeline ▸ Show ▸ The source sequence) to see the source sequence's tracks, move along it and mark it there, its ruler edged in the source monitor's color; it can't be changed there (load it in the record monitor for that). Record brings back the sequence you are cutting into, each tab where you left it. Mark it and splice in or overwrite as with a clip: what lies between its marks comes into the record monitor's sequence as its own pieces, each a clip of its own to trim, with its levels, effects and the transitions inside the marks. Nothing is nested. A sequence can't be cut into itself.

## Which tracks

In the timeline, the column left of the track headers holds the source tracks. Each source track that is on goes to the record track it is patched to, if that record track's selector is on. A source track patched to a locked track goes to the next record track of its kind that is on and unlocked; patched to one whose selector is off, it is left out (a drop lands it on the next one that is on). Click a source track to turn it off; drag it up or down to patch it to another track. When source tracks have nowhere to go, Settings ▸ Timeline ▸ Source tracks with nowhere to go sets what happens: leave them out, add tracks for them, or ask each time.

Ctrl+Y adds a picture track, Ctrl+U a sound track (Ctrl+Alt+Y, Ctrl+Alt+U with the number you pick); Timeline ▸ Tracks (or right-click a track's header) also renames, mutes, solos and deletes them.

## Taking things out

Mark a range on the record monitor and select the tracks:

- **Z, lift:** takes it out and leaves a gap.
- **X, extract:** takes it out and closes the gap; tracks with sync locks stay in step, or the extract is refused.

Or choose clips in the timeline with nothing marked: Z and X then take those clips out. **Delete** lifts the chosen clips whatever is marked. A clip's right-click (Lift or Extract the chosen) does it whatever is marked.

## Splitting

**H (Add edit)** splits whatever plays at the record playhead on the selected tracks into two items; **Ctrl+click** an item in the timeline splits it where you click, with its linked sound or picture. Both halves play on exactly as before, so the cut is drawn dotted (a through edit). Now each half can be trimmed, moved, corrected or faded on its own; once either changes, the cut is an ordinary one. To take a through edit out, click it to choose its points and press Delete: the two halves join back into one. Each is one undo step.

## Other readings of a line

Mark in and out round words in the cut and right-click ▸ **Find performances of the marked words**: the [Performances panel](help:panel/performances) lists every take that says them (this setup, this scene or the whole project; close readings too). Hear them, tick the ones you want and **Cut N in, stacked**: each goes on tracks of its own above the cut, lined up on the first word, to play against each other. One undo step.

## Storyboards

In a bin, choose several clips and press Alt+V (splice) or Alt+B (overwrite): they go in one after another, in reading order as frames, in list order as a list. You can also drag them onto the timeline: they go in one after another where you let go, by Overwrite or Insert as the timeline's button says (Ctrl for the other).

See also [Playing and marking](help:task/playing-and-marking), [Trimming](help:task/trimming), [Transitions](help:task/transitions), [The timeline](help:panel/timeline).
