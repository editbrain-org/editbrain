# Captions

Captions are cues on a caption track of a sequence, made from the transcript of what is cut in, or typed or imported. A caption track keeps a broadcast standard, which says how its cues must read, and a style, which says how they look.

## Making them from the transcript

1. Transcribe the media in the cut, and fix its words: cues are made from the transcript as it stands. See [Editing by the transcript](help:task/text-editing).
2. Load the sequence in the record monitor. To caption only part of it, mark in and out.
3. Choose **Sequence ▸ Captions ▸ Make captions…**
4. Set the **Range** (In to out, or Whole sequence), the track they go **Onto** (a new one, or one there), the **Language** and the **Purpose** (Captions, Subtitles or Forced).
5. Choose the standard: **US broadcast**, **UK broadcast** or **Streaming**. Its rules are said under it.
6. Choose how a **Speaker change** is shown (Dash, Name or Nothing), and whether a cue ends at a picture edit.

The cues are made and the Captions panel opens on their track. What could not be kept to the standard is listed there.

The caption track sits above the picture tracks in the timeline, one line tall, and the record monitor draws its cues unless the track's M is on.

## Adding, splitting and joining cues

The Captions panel (Window ▸ Other panels ▸ Captions) lists the track's cues, each with its in and out, how long it is on screen, its characters a second and its text. The header chooses which caption track. Click a cue to go to it.

- **Add** puts a cue at the playhead. **Sequence ▸ Captions ▸ New caption track** makes an empty track to add them to.
- **Split** cuts the cue under the playhead in two there.
- **Join** makes the chosen cue and the next one cue.
- Delete takes the chosen cue off its track, leaving its time empty.
- A cue's right-click ▸ **Nudge** moves its in or out a frame. In the timeline, cues trim, slip, move and ripple as clips do.
- **Import…** (also **File ▸ Import ▸ Captions…**) reads an SRT, WebVTT, SBV or SCC file onto a new caption track.

## Editing a cue's text

1. Double-click the cue (or press Enter on it).
2. Type. Ctrl+Enter or clicking away keeps the text; Esc puts it back.
3. While it is open, set its speaker, **Sound** (a sound description, such as [door creaks]) and **Italic**. The open cue shows its longest line against the standard's most, and what it breaks.

Up and Down move between cues.

## Styling and placing them

1. Choose **Sequence ▸ Captions ▸ Caption styles…** (or the style in the panel's footer).
2. Set the font, size, color, outline, shadow, the box behind the text and its opacity, and how far up from the foot the cues sit. Under 10% is outside title-safe, and warned of. Changes are kept at once.

A track draws its cues in its style; choose the track's style in the panel's footer. A cue's own style wins: with one cue chosen in the timeline, the Inspector's **Caption** section chooses it.

To place one cue, choose it in the Captions panel, park the record playhead on it, and drag it on the record monitor's picture. The title-safe guide shows while you drag. The cue's right-click ▸ **Back to its style's place** puts it back.

## Keeping to a standard

A track keeps one standard, US broadcast unless another is chosen: the panel's footer, or its ⋯ menu ▸ **Broadcast standard**. Each sets the most characters in a line, the lines in a cue, the reading speed and how long a cue is on screen. Choosing a standard changes nothing by itself; the warnings follow it at once.

1. Look for warnings: ▲ at a row's end, and a duration or speed in the warn color. **Warnings** in the header shows only the cues that break the standard, and the banner counts them.
2. Press **Conform** on the banner (or **Sequence ▸ Captions ▸ Conform to the standard**). Lines are broken again, a cue too long for two lines is split, short cues are held longer, gaps are opened between cues, and starts and ends near a shot change are put on it. No word is lost.
3. Fix what is still listed by hand: shorten the cue, or give it more time.

## Getting them out

- **Burned into the picture:** in the Output panel (Ctrl+M), set **Captions** to **Burn in** and choose the track beside it. The cues are drawn onto the picture in their style, as the record monitor shows them.
- **A file beside the render:** set **Captions** to **Beside it**. The track is written as an SCC file of the render's name, next to it.
- **A file by itself:** **Export…** in the Captions panel (or **File ▸ Export ▸ Captions…**) writes SRT, WebVTT, SCC, TTML or SBV, with speaker names or not, and italics and places kept or not. It says first whether the track keeps to its standard.

A render leaves captions out unless Captions says otherwise. See [Rendering](help:task/rendering).

See [Captions](help:panel/captions) for the table of standards and every control.
