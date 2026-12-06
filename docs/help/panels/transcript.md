# The Transcript panel

What is said in what the active monitor shows, as text, where its words are found, marked, gathered into the edit list, and fixed (Window ▸ Tools ▸ Transcript). With the source monitor active: its clip's words, from its sound track's transcript. With the record monitor active: its sequence's words in cut order, from its first sound track with transcribed clips, each clip's words under its name and where it starts. The line at the top says which. The word the monitor plays is underlined as it plays, and kept in sight.

- **Click a word** to choose it. **Shift+click** chooses every word up to it; a drag selects as text is selected, letter by letter and the spaces too, choosing the words it touches; **Ctrl+click** adds or drops one; **Left** and **Right** move, choosing with Shift. A click never moves the playhead.
- **Double-click a word** to put that monitor's playhead where its sound begins.
- **Mark in/out** marks that monitor around the chosen words. Each end is padded by Settings ▸ Editing ▸ Padding before and after words (in frames). A pad stops at the next word's sound if it reaches it first, so no other word comes in. The line under the words says how long the choice runs: as spoken, and as marked.
- **Add to edit list** puts the chosen words in the [Edit list](help:panel/editlist), to make a sequence of later.
- **Auto mark** (a tick box, off to start): choosing words marks in and out round them at once, in the clip or sequence they are in, padded as Mark in/out does. Remembered.
- **Insert**, **Overwrite**, **Lift**, **Delete** and **Clear marks** edit straight from the panel, without building a sequence from the edit list. Each marks the chosen words first, so they work with Auto mark off too.
  - With the source monitor shown, Insert splices the chosen words into the record sequence at its in (or playhead), and Overwrite puts them over what's there, by the usual three-point rules.
  - With the record monitor shown, Lift takes the chosen words out of the selected tracks and leaves a gap, and Delete takes them out and closes it up. Insert and Overwrite put the source monitor's marked clip in at the chosen words.
  - Clear marks clears in and out on whatever the panel shows.
- **Select all pauses** (with the record monitor shown and Cadence on) chooses every pause of 0.4 s or more between two words of a clip: the ones whose length the cadence shows. Ctrl+click a pause's length to drop it from the choice or add it back; a plain click chooses that pause alone. Then **Delete** takes them out one after another, as you would by hand: mark in at the end of the word before, mark out at the start of the word after (keeping the padding round each word), extract, from the last pause back. **Lift** leaves gaps instead. One Ctrl+Z puts them all back.
- **Cadence** (a button, on unless turned off): the space between words grows with the pause between them, and a pause of 0.4 s or more shows its length in the gap. Turn it off for plain, evenly spaced text.
- **The search box** (Ctrl+F) finds words in what the panel shows, case and punctuation aside: every match is marked, and the box says which of how many you are on. Enter or F3 chooses the next, Shift+Enter or Shift+F3 the one before; Esc empties it. The playhead stays: double-click a word to go there. Clicking a row's words in the Edit list searches for them here, so you can load another take and see where it says the line.
- **Every clip** (a button, off to start): the search box also finds its words in every clip of the project, listed above the words with each clip's name and a few words either side. Click one, or press Enter or F3 to step through them, and its clip loads in the source monitor, marked round the words and parked at their start, with the words chosen here. The list comes from this machine's index of transcripts, kept up to date by itself (words you fix are indexed again at once). While it's still indexing, the list's tip says more may be found.
- **Follow on** (a button, on unless turned off): when a clip is loaded in the source monitor, the panel looks for the words that come right after the Edit list's last row (in that row's own clip) and chooses the first one it finds, so the next line is ready to choose and add. It matches loosely, since takes rarely say it the same; if nothing near is found, it says so. The playhead stays.

## Who speaks

Transcribing also finds who speaks each word, on this machine, by how the voices sound. Each change of speaker starts a new line with the speaker's name in a color of its own. Speakers are found clip by clip and come as Speaker 1, Speaker 2 and so on, in the order they first speak; the same person in two clips is found separately in each, so name them in each.

- **Named from the script**: a take lined up with its scene (see [the Page](help:panel/pages)) has its speakers named by the script, with nothing to do. The words of each line the take says are that line's character's; a voice not named yet takes the name of the character most of its lines belong to, and its words that are of no line (an aside, the slate) stay with it. Where one voice was found for two characters, each line goes to its own character, so the two come apart. What you say by hand (Rename speaker…, Spoken by…) is never changed. It happens as a take is lined up and again whenever its speakers change; right-click ▸ **Name speakers from the script** does it at once for every take, as one undo step, and Settings ▸ Editing ▸ **Name speakers from the script** turns the automatic naming off. Takes of no scene, or not lined up, keep the speakers as found.
- **Rename a speaker**: double-click the name at a turn, or right-click a word ▸ **Rename speaker…**. The name is kept in the take's transcript, so every project using the take shows it, and Ctrl+Z undoes it like a fix.
- **Spoken by…** (a word's right-click) says who speaks the chosen words, where the speakers were found wrong: choose a speaker of the clip, or type a new name to add one.
- **The speaker list** (beside the search box, shown once speakers were found) shows one speaker's lines: the other speakers' words are dimmed, and the search box finds only that speaker's words, here and, with Every clip on, in every clip (a speaker with that name in each). Every speaker shows them all again. The right-click has it too, under **Show one speaker's lines**.
- Transcripts made before speakers were found have none: choose their files on the Project media tab and right-click ▸ **Find speakers…**. Only the voices are heard again, not the words, so the words and every fix are kept. Found again, a clip's speakers lose the names you gave them.

It is least sure where two people talk over each other, and with very short replies (a "yes" between two long lines may go to the speaker either side): fix those with Spoken by….

## Fixing the transcript

Press **Fix words** (Ctrl+E) to fix the transcript; press it again to stop. Only while it is on:

- **Delete** (or Backspace) takes the chosen words out: noise, coughs, or words whisper made up where nothing was said. They stay in place, struck through, and nothing reads them as said: the timeline's word tips skip them, and so does cutting by text.
- **F2** or **Enter** types over a word, in place: what was really said, which may be more than one word. Enter keeps it, Esc does not. A word typed over is shown in teal; hover it to see what whisper heard.
- **Bring back** puts the chosen words back as whisper heard them.
- **Find suspect words** points out the words likely not speech, underlined in amber, and chooses them all, so Delete takes them out in one go: words whisper was unsure of, words in a stretch far quieter than the take's speech (made up in a quiet take or room tone), and words said over and over (whisper looping). **Keep**, on the right-click, says a word is speech after all. It runs only when you choose it.
- **Ctrl+Z** and **Ctrl+Shift+Z** (or Ctrl+R) undo and redo these fixes, here in the panel. They have their own undo, apart from the project's, because they belong to the take, not the project.

## Where fixes are kept

In the take's transcript, in its library (`transcripts/<media id>.json`), so every project that uses the take sees them. What whisper heard is kept beside each word typed over, so any word can be brought back.

In the timeline, a clip's right-click has a **Word** submenu for the word under the mouse: take it out, correct it, or bring it back as whisper heard it.

See [The timeline](help:panel/timeline).
