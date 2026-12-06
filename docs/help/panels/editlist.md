# The Edit list panel

Editing by transcript: gather lines from clips and sequences by their words, put them in order, then make a sequence of them in one go (the tool strip's **Edit list**, or Window ▸ Tools ▸ Edit list).

1. Load a clip (or a sequence) and choose its lines in the [Transcript panel](help:panel/transcript).
2. Press **Add to edit list**. A row goes in at the end holding what the lines are in, their in and out, and the words. The in and out are where Mark in/out would put them: padded by Settings ▸ Editing ▸ Padding before and after words, each stopping at the next word's sound if that comes first.
3. Load the next clip, choose its lines, add them. With no words chosen, Add uses the active monitor's in and out.
4. Press **Make sequence…** to put every row end to end in a new sequence, in the list's order, as one undo step. It goes into the bin you used last and into the record monitor. A row from a sequence brings that sequence's pieces, each its own item, never the sequence nested. The list stays as it is, so you can change it and make another.

The list is the open project's and is saved with it.

## Changing the list

- **Drag rows** to put them in another order.
- **Delete** (or Backspace) removes the chosen rows. **Ctrl+X** cuts them and **Ctrl+V** pastes them after the row chosen (at the end if none is).
- **Words in a row**: choose a row and its words show under the list. Choose some and press Delete (or Ctrl+X) to cut them out of it. Words at the row's start or end trim it; words in its middle split it in two around them. Each new end is padded as Add pads it.
- **Tracks**: a row brings the picture and every track its clip or sequence has. Right-click ▸ Tracks chooses which.
- **Click a row's words** to search for them in the Transcript panel: load another take, click the line, see where that take says it.
- With **Follow on** on (the Transcript panel's button), loading the next take chooses the first word after the last row's line in it, ready to add the next line.
- **Enter** or a double-click loads a row into the source monitor, marked at its in and out. A double-click on one of its words goes to that word.
- **Speakers**: where the transcriber found who speaks, the Speakers column names who says each row's words (as named in the [Transcript panel](help:panel/transcript)). The speaker list at the top shows only the rows one speaker says; the others are hidden, not removed, and Make sequence still takes every row. Every speaker shows them all again.
- **Ctrl+Z** and **Ctrl+Shift+Z** (or Ctrl+R) undo and redo changes to the list, here in the panel. The list has its own undo, apart from the project's, so reshuffling it never gets between you and your edits. Make sequence is an ordinary undo step of the project.

See [The Transcript panel](help:panel/transcript).
