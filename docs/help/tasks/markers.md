# Markers

A marker is a colored point with a name and a note. There are two kinds, and which one you get depends on where you put it:

- A **clip marker** belongs to the clip, in the clip's own time. Every item that plays that part of the clip shows it, in every sequence: a dot on the item's top edge in the timeline, and a dot along the foot of a monitor's bar.
- A **sequence marker** belongs to the sequence. It is a flag in the timeline's Markers lane, under the ruler, and along the top of the record monitor's bar. It keeps sync as the sequence is cut: a cut before it pulls it back, and it goes with a stretch that is cut out.

## Adding a marker

1. Make the monitor you mean active (click it) and put its playhead on the frame.
2. Press F5 (**Mark ▸ Add marker**).
   - Source monitor: the marker goes on its clip.
   - Record monitor: it goes on the clip under the playhead on the topmost selected track. Where no clip is under the playhead there, it is a sequence marker.
3. For a sequence marker whatever is under the playhead, press Shift+F5 (**Mark ▸ Add sequence marker**).

With the mouse: right-click a clip in the timeline and choose **Markers ▸ Add marker here**, or right-click the Markers lane or the time ruler and choose **Add sequence marker here**. A monitor's right-click has **Add marker** too.

Each marker added is one undo step.

## Typing its note

To add a marker and write its note in one go, press Ctrl+F5 (**Mark ▸ Add marker and type its note**, or **Add a note marker** in a monitor's right-click). The Markers panel opens if the layout has none, with the new marker's note ready to type: Enter keeps it.

For a marker that is already there:

- Double-click it, in the timeline or on a monitor's bar (or right-click it ▸ **Edit marker…**). A box has its **Name**, **Color** and **Note**.
- Right-click it ▸ **Color** to change only the color: red, green, blue, cyan, magenta, yellow, white, black or gold.
- Hover over it to read its name, timecode and note.

## Moving between markers

F6 goes to the next marker and Shift+F6 to the one before (**Mark ▸ Next marker**, **Previous marker**), on the active monitor: the source clip's markers, or the sequence's own and its clips' together.

Click a flag in the Markers lane to put the playhead on it. Drag a flag to move that sequence marker; it snaps as the playhead does.

## Finding them in the Markers panel

Open **Markers** on the tool strip (**Window ▸ Tools ▸ Markers**). It lists the markers of what the active monitor shows, by time; the line at the top says which monitor that is.

1. **Show** picks all of them, only the sequence's, or only the clips'.
2. Type in **Find** to keep only the rows whose name, note or clip hold every word.
3. Click a row to put the playhead on that marker.
4. Press Enter or F2, or double-click the name or the note, to type in it there. Enter keeps it; Esc leaves it as it was. Click the color to choose another.

See [The Markers panel](help:panel/markers) for its columns.

## Removing a marker

Right-click the marker ▸ **Remove marker**, or choose its row in the Markers panel and press Delete. A clip marker is removed from its clip, so from every use of it. Ctrl+Z brings it back.

Trimming an item past a clip marker only takes it out of sight; trimmed back, it shows again. Settings ▸ Timeline ▸ **Trimming past a clip marker** can have the trim remove it from that use instead.

## Relative sync: the Boss and the Worker

For music that must hit the same moment of picture however the picture is recut. The **Boss** marks the action, on a clip in the timeline. The **Worker** marks the music's hit, on its track. After every edit the Worker's tracks slide whole to keep the hit on the action.

1. Select the picture's track, put the record playhead on the action, and choose **Mark ▸ Relative sync ▸ Set Boss** (or right-click the clip at the action ▸ **Markers ▸ Set Boss here**). A ◆B shows on the clip, waiting for its Worker.
2. Put the playhead on the music's hit. Right-click the music's track header and choose **Set Worker here, at the playhead**. The other selected tracks of its kind slide with it. **Mark ▸ Relative sync ▸ Set Worker** does the same at the record playhead, for every selected track but the Boss's.

The pair is drawn as ◆B and ◆W joined by a dashed line, and the Worker's track headers are striped with a lock. There is one pair to a sequence.

- The Worker's tracks are never cut. A lift or an extract across them leaves them out, and an edit on them alone is refused.
- The music may hang off the front or the back of the sequence.
- F6 and Shift+F6 stop at the Boss too.
- Right-click the ◆B or the ◆W ▸ **Pair color** to change the color of both ends.
- **Mark ▸ Relative sync ▸ Clear the waiting Boss** forgets a Boss that has no Worker yet.
- **Mark ▸ Relative sync ▸ Break the pair** unties them (also in the right-click of either end, and of the track header): the Worker's tracks are ordinary tracks again. Removing the Boss's clip breaks the pair too; the status bar says so, and Ctrl+Z brings it back.

See also [Playing and marking](help:task/playing-and-marking), [The timeline](help:panel/timeline).
