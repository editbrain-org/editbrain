# Captions

A caption track's cues, to read, type into and keep to a broadcast standard (Window ▸ Other panels ▸ Captions; Sequence ▸ Captions holds its commands, and Make captions… and New caption track there open it). It shows the record sequence's caption tracks.

- **The header:** which caption track (its label and language; its menu also adds a track and sets its language), and **All** or only the **Warnings**: the cues that break the track's standard.
- **The banner:** when cues break the standard, how many, with **Show them** and **Conform**. Conform keeps the track to its standard as far as it can without losing a word: lines broken again (never ending on "the", "and", "of" and the like, nor splitting a title from its name), a cue too long for two lines split in two with its time shared by what each part needs to be read, short cues held longer into the space after them, gaps of at least two frames opened, starts and ends within 12 frames of a shot change put on it. What still breaks it (too many words for the time, say) is listed: shorten the cue or give it more time. One undo step.
- **The bar:** **Make…** (cues from the transcript, below), **Add** (a cue at the playhead), **Split** (the cue under the playhead, in two there), **Join** (the chosen cue and the next), **Import…** (SRT, WebVTT, SBV or SCC onto a new caption track) and **Export…**. The ⋯ menu also chooses the track's **Broadcast standard** (US broadcast, UK broadcast, Streaming) and its styles.
- **The rows:** each cue's in over its out, how long it is on screen, its characters a second, and its text (italic as it is set; a sound description dimmed). A duration or speed in the warn color breaks the standard; ▲ at a row's end says the cue breaks it somewhere. The cue under the playhead is marked at its left. Click a cue to go to it; double-click it (or Enter) to type into it: Ctrl+Enter or clicking away keeps the text, Esc puts it back. The open cue shows its speaker (click to choose or add one), **Sound** (a sound description: [door creaks]), **Italic**, its longest line against the standard's most, and what it breaks. Up and Down move between cues. Its right-click has Edit cue text, Split, Join, Nudge (its in or out a frame), Sound description, Italic, Back to its style's place and Remove cue (Delete on the chosen cue does the same).
- **The footer:** the track's **standard** and its **style**.

**Standards.** A caption track keeps one; US broadcast unless another is chosen:

| Standard | A line | Lines | Reading speed | On screen |
|---|---|---|---|---|
| US broadcast (FCC caption quality, CEA-608) | 32 characters | 2 | 20 characters a second | 1 to 6 s |
| UK broadcast (Ofcom) | 37 characters | 2 | 180 words a minute | 1 to 7 s |
| Streaming | 42 characters | 2 | 20 characters a second | 5/6 to 7 s |

Each also asks for two frames between cues, starts and ends on shot changes (or 13 frames or more from them), and captions inside the title-safe area (10% in from each edge). Choosing a standard changes nothing until Conform; the warnings follow it at once. A broadcaster's own delivery spec may ask for less; Make captions takes changed limits from a script.

**Make captions…** asks the range (between the marks, or the whole sequence), the track (a new one, or one there), its language and purpose (captions, subtitles, or forced subtitles), the standard (its rules said under it), and how a change of speaker is shown (a dash, the name, or nothing) and whether a shot change ends a cue. Cues are made from the words the transcript has for what is cut in, and kept to the standard; a shot change that would leave a cue too short to read is run over, and said.

**Caption styles…** (the footer's style, or Sequence ▸ Captions) sets how cues look: font, size (a share of the picture's height), color, outline, shadow, the box behind them and its opacity, and how far up from the foot they sit (under 10% is outside title-safe, and warned of). A track draws its cues in its style; a cue's own style wins. Changes are kept at once.

**Export captions…** writes SRT, WebVTT, SCC (CEA-608 for broadcast: 29.97 drop-frame, 32 columns, 4 rows, pop-on; cues re-broken to fit are listed), TTML (IMSC1, the broadcast and streaming delivery format) or SBV, with speaker names or not and italics and places kept or not; it says first whether the track keeps to its standard.

A caption track sits above the picture tracks in the timeline, one line tall, its cues in their own color (a cue breaking the standard outlined in the warn color); cues trim, slip, move and ripple as clips do. The record monitor shows a caption track unless its M is on. A render leaves captions out unless the Output panel's Captions says Burn in (drawn onto the picture as the monitor shows them) or Beside it (an SCC file of the render's name next to it).
