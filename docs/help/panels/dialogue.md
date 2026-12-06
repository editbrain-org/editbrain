# The Dialogue panel

New words spoken in an actor's own voice, and narration in any voice (AI ▸ Dialogue). Everything is made on this machine, and nothing is cut: a fixed line goes on a track of its own over the original.

## Fix

Stop the record monitor on a line (a sequence whose take has been transcribed). The panel shows the line's words. Under **Say instead**, type it as it should be: a word changed, a word put in, words added at the end or the start. The panel says what it sees ("Replace: trees → branches"), and the words going are struck through.

- **Voice**: from the line's own take (the best match, the default), one of the project's voices, or a built-in one (with its accent). With the take's own voice, tick **The actor agreed** when they have: the fix records it.
- **Made by**: **This machine** (Chatterbox here: free, and nothing leaves the machine), or a service you keep a key for (Settings ▸ Generative AI): **ElevenLabs** (the voice cloned there for the takes and deleted after; its plan's credits pay, about one a character) or **Chatterbox on fal.ai** (the same model on fal's cards, for a machine without a big one; dollars, against the month's limit). Choosing one says what leaves the machine (whose voice, and the line) and where, and the price goes on the button. A service is never sent a voice whose speaker isn't marked as agreeing. Whatever makes the takes, editbrain hears them back, places their words and joins them in the same way.
- **Make 3 takes** (or Enter): each take is the whole line spoken anew, heard back to check every word was said (a take that left one out says which), and joined into the line at once: the new words cut in during the quiet between words, with a short crossfade, at the loudness of the speech round them (**Match the line's loudness**), room tone from the take laid under them (**Room tone under the new words**); untick either to leave it out.
- **▶** or double-click a take to hear the fixed line; **[** and **]** step through the takes; **\\** plays the line as it was. **More takes** makes three more.
- **A read of your own…**: a recording of the line with the read you want (yours, anyone's), turned into the voice. Its timing and delivery are kept; the sound is the actor's.
- **Fit to the original's length**: the new words made as long as the ones they replace (faster or slower by up to 15%, their pitch kept), so the line keeps its length. For a word replaced; a word put in or added has nothing to fit.
- **Put take N in** (Put the take in until a take is chosen) lays the fixed line on the **Synth** sound track over the line and keys the original silent under it (a level key, ramping in and out over 10 ms), with a *synthetic speech* annotation over the new words. One undo step. The fixed line comes into the **Dialogue** bin and records what made it (the voice, the text, the seed), with no watermark in the sound.

To take a fix back: Undo, or lift it from the Synth track and take the level keys off the original.

## Voice-over

Type or paste a script, choose a voice and **Make the voice-over**. It goes onto a **VO** sound track at the record playhead: a clip for each paragraph (a blank line between paragraphs), one after the other with the pause you set between them (**Between paragraphs**; **Between sentences** is the pause within one, 350 ms to start), and a marker on each clip at each sentence with its words. Each clip is as long as the whole frames of its sound, never longer. Each paragraph is brought to the loudness you set (-23 LUFS by default). The whole script is said in one voice from start to end; a sentence that dropped a word is said again.

- **Pace** says it slower or faster than the voice speaks it: 100 % as spoken, 90 % a little slower, 115 % faster, from 50 to 200. The pitch stays as it is. A sentence said again later is said at the same pace.
- **Versions** makes more than one reading of the script, up to six. With one, it goes straight in. With more, nothing is cut in yet: each version is listed under the button, with its length. Click a version to hear it. Tick the ones you want and **Cut the ticked in**: the first ticked goes on the VO track and sounds; each of the others goes on a VO track of its own under it (VO 2, VO 3), turned off, lying beside the first. To hear another in the cut, turn it on and the first off (right-click ▸ Turn off or on). The versions you did not tick stay in the Dialogue bin. One undo step.
- **Spelling.** A word the dictionary does not have is underlined in the script as you type. Right-click it for what it may have been meant to be, or **Add to the dictionary** for a name or a word of your own, which is then kept on this machine. The dictionary is American English.

Right-click a sentence's marker on the timeline: **Say it again** says that sentence anew (another take of it), **Change the words…** says it in words you type. Its paragraph comes back in the same place with the rest as it was and its markers with it, one undo step.

## Voices

The project's own voices are clips in its **Voices** bin, so they travel with the project. Each has **Agreed**: ticked when its speaker agreed to their voice being used. An engine elsewhere is never offered for a voice that isn't ticked.

- **From the marked range**: the speech between the marks of the monitor in use, 5 to 15 seconds of one person, clean: a take loaded in the source monitor when that is the active one, otherwise the record monitor's sequence.
- **From a file…**: a recording of the voice.
- **Record my voice…**: read a short passage aloud into your microphone (about 15 seconds). Your own voice then narrates any script, and you need not record again.
- **Design a voice…**: describe who is speaking (age, man or woman, how the voice sounds) and choose an accent; three versions are made, and you keep the one you like. No one's recording is behind it. It needs its tools set up once (`scripts/voicedesign_setup.sh`).

A voice under 3 seconds can't be used. A short, clipped or quiet one is kept with a warning, so you can choose a better stretch.

**Built in**: six narrators (three women, three men) in English, American and Australian accents, and voices with a style of their own: a 1950s newsreel narrator, a girl and a boy of about ten, and a movie-trailer voice. They were made wholly by machine from descriptions: no one's voice is behind them.

## Telling others

Synthetic speech is said wherever the cut goes:

- **Synthetic speech in this sequence…** (under the tabs) lists every piece in the record monitor's sequence: where it is, what it says and what it replaced, its voice and whether its speaker agreed, what made it. **Save as CSV…** keeps the list.
- Sent to another edit system (Interchange), each piece's clip has a **SYNTHETIC SPEECH** marker over it saying what made it and what it says, and `synthetic_speech` in its metadata (OTIO); an EDL carries it as a note on the event.
- Rendering or sending a sequence that holds synthetic speech in a voice whose speaker isn't marked as agreeing asks first (a warning: you can go on). A project voice counts as agreed when its **Agreed** box is ticked; a voice from the line's own take, when **The actor agreed** was ticked for the fix; the built-in voices are no one's.

## Setting it up

Dialogue runs on this machine's graphics card. Its tools are set up once with `scripts/speech_setup.sh` (about 6 GB, and the voice model, about 2 GB, on first use); Design a voice has its own, `scripts/voicedesign_setup.sh`. The first take after a while waits about half a minute for the model to load; after that a take takes a second or two.
