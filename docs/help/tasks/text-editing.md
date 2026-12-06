# Editing by the transcript

Once a take has a transcript, its words are a way into it: read what is said, choose words to mark and cut by, gather lines into a list and make a sequence of them, and find every place a line is said. The transcriber runs on this machine, and nothing is transcribed unless you ask.

## Transcribing

1. Set the transcriber up, once: Settings ▸ Media and ingest ▸ Transcriber ▸ **Set it up** (about 6 GB).
2. Choose clips in a bin and use **Clip ▸ Transcript and faces ▸ Transcribe…**, or choose files on the [Project media](help:panel/project_media) tab and right-click ▸ **Transcribe…**. **Transcribe all not done** there takes every file of the project with sound and no transcript yet.
3. Carry on editing: it runs in the background. The line over the files follows the batch, and the **Transcript** column says how each file stands.

It is done as media comes in, unless Settings ▸ Media and ingest ▸ **Transcribe when ingesting** is off. A file that has a transcript already is asked about first: transcribed again, the fixes made to it are lost. See [Bringing in media](help:task/ingesting) for the rest.

## Reading it

Open the Transcript panel (**Transcript** on the tool strip, or Window ▸ Tools ▸ Transcript). It shows what the active monitor shows: the source monitor's clip, or the record monitor's sequence in cut order. The line at the top says which. The word playing is underlined as it plays.

- Click a word to choose it; Shift+click or drag chooses every word up to it; Ctrl+click adds or drops one. A click never moves the playhead.
- Double-click a word to put the playhead where its sound begins.
- Each change of speaker starts a new line under the speaker's name. They come as Speaker 1, Speaker 2: double-click a name to rename it.

In the timeline, hovering a transcribed clip says what is said under the mouse.

## Fixing it

1. Press **Fix words** (Ctrl+E).
2. Choose words that were never said and press Delete: they stay, struck through, and nothing reads them as said.
3. Press F2 or Enter on a word to type what was really said. Enter keeps it, Esc does not.
4. **Find suspect words** chooses the words likely not speech, so Delete takes them out in one go. **Bring back** puts chosen words back as they were heard.
5. Press **Fix words** again to stop.

Ctrl+Z undoes a fix, here in the panel: fixes have their own undo, apart from the project's. They are kept in the take's transcript, so every project that uses the take sees them.

## Marking and cutting by words

Choose the words, then:

- **Mark in/out** marks that monitor round them. Each end is padded by Settings ▸ Editing ▸ Padding before and after words, a pad stopping at the next word's sound. With **Auto mark** on, choosing words marks them at once.
- **With the source monitor shown,** **Insert** splices the chosen words into the record sequence at its in (or playhead), and **Overwrite** puts them over what is there.
- **With the record monitor shown,** **Lift** takes the chosen words out of the selected tracks and leaves a gap; **Delete** takes them out and closes it up.
- **To take the pauses out of a cut,** with the record monitor shown and **Cadence** on, press **Select all pauses** (every pause of 0.4 s or more between two words of a clip), then **Delete**, or **Lift** to leave gaps. One Ctrl+Z puts them all back.

## Building a cut in the Edit list

1. Load a clip and choose a line in the Transcript panel.
2. Press **Add to edit list**. A row goes in at the end of the Edit list (**Edit list** on the tool strip, or Window ▸ Tools ▸ Edit list), with its in, out and words.
3. Load the next clip, choose its line, add it. With **Follow on** on, a clip loaded has the first word after the list's last line chosen in it, ready for the next.
4. Put the list in order: drag rows; Delete removes the chosen rows. Choose a row and its words show under the list: choose some and press Delete to trim the row, or split it in two round them.
5. Press **Make sequence…** and name it. Every row goes end to end into a new sequence, in the list's order, as one undo step. It goes into the bin you used last and into the record monitor.

The list stays as it is, so you can change it and make another. It is saved with the project and has its own undo. See [The Edit list panel](help:panel/editlist).

## Finding what was said

- **In what the panel shows:** type in the Transcript panel's search box (Ctrl+F). Every match is marked; Enter or F3 chooses the next, Shift+Enter or Shift+F3 the one before.
- **In every clip:** turn on **Every clip**. The matches in every clip of the project are listed above the words; click one and its clip loads in the source monitor, marked round the words.
- **Another take of a line in the list:** click a row's words in the Edit list to search for them in the Transcript panel, then load the other take.
- **Every take of a line in the cut:** mark in and out round the words in the sequence, then **Bin ▸ Find footage ▸ Performances of the marked words** (or the timeline's right-click). See [The Performances panel](help:panel/performances).
- **Across the project, with names and markers too:** [The Find panel](help:panel/find) (Window ▸ Other panels ▸ Find) lists every place the words are said, grouped with clips, people and markers that match.

See [The Transcript panel](help:panel/transcript) for every button and key.
