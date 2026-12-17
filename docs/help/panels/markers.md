# The Markers panel

The markers of what the active monitor shows, by time, and where their names and notes are typed (the tool strip's **Markers**, or Window ▸ Tools ▸ Markers). With the record monitor active: its sequence's own markers and its clips' markers, a row for each use of a clip that shows one. With the source monitor active: its clip's markers. The line at the top says which monitor and what it shows.

- **Color, Timecode, On, Name, Note, Clip:** what each marker is and where. On says the track for a clip marker in a sequence, Sequence for one of the sequence's own, Clip in the source monitor.
- **Show:** all of them, only the sequence's, or only the clips'.
- **Find:** only the rows whose name, note or clip hold every word typed.
- **Click a row** to put that monitor's playhead on it. **Enter**, **F2** or a **double-click** on the name or note types in it there: Enter keeps it, as one undo step, and Esc leaves it as it was. Click the color to choose another. **Shift+click** or **Ctrl+click** chooses several rows. **Delete** removes the chosen markers, as one undo step: a clip marker from its clip, so from every use of it. Right-click a row for its color, the box with its name, color and note, going to it, or removing what is chosen.
- **Ctrl+F5** adds a marker at the active monitor's playhead and opens its note here, ready to type.

## Markers

- **Clip markers** belong to the clip, in its own time: they show on every item playing that part of it, in every sequence, as dots on the item's top edge, and on a monitor's bar as dots along its foot. A trim past one takes it out of sight, and trimmed back it shows again; with Settings ▸ Timeline ▸ Trimming past a clip marker set to Removed from that use, it is gone from that use for good, the clip and its other uses keeping it.
- **Sequence markers** sit in the timeline's Markers lane, under the ruler, as flags. They keep sync like a locked track: a cut before one pulls it back, and one inside a stretch cut out goes with it. Drag a flag to move it.

F5 adds a marker at the active monitor's playhead (on the clip under the record playhead on the topmost selected track, or a sequence marker where there is none), Shift+F5 a sequence marker, Ctrl+F5 one with its note typed. F6 and Shift+F6 go to the next and the previous.

## The relative sync pair (Boss and Worker)

For music that must hit the same moment of picture as the picture is recut. The **Boss** is a mark on a clip in the timeline (the action); the **Worker** is on a track (the music's hit), and its tracks slide whole after every edit to keep the hit on the action. They are never cut: a lift or extract across them leaves them out, and an edit on them alone is refused. Their headers are striped with a lock, and the music may hang off the front or the back of the sequence.

1. Right-click the picture's clip at the action and choose **Markers ▸ Set Boss here** (or Mark ▸ Relative sync ▸ Set Boss, at the record playhead). Its ◆B shows on the clip at once, saying it is waiting for the Worker; Mark ▸ Relative sync ▸ Clear the waiting Boss (or the track header's right-click) forgets it.
2. Put the playhead on the music's hit, right-click the music's track header and choose **Set Worker here, at the playhead**: the other selected tracks of its kind slide with it. (Mark ▸ Relative sync ▸ Set Worker does the same at the record playhead, for every selected track but the Boss's; Break the pair, there and on either end's right-click, unties them.)

One pair to a sequence, drawn as ◆B and ◆W joined by a dashed line, gold unless its right-click gives it another color. Removing the Boss's clip breaks the pair (the status bar says so; Ctrl+Z brings it back); the Boss's or Worker's right-click breaks it too.

See [Playing and marking](help:task/playing-and-marking) and [The timeline](help:panel/timeline).
