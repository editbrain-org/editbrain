# Transitions

A transition goes on a cut: on picture, a dissolve, a dip to black or white, or a wipe from one side; on sound, a dissolve.

## Quick Transition

Park the record monitor's playhead near a cut and press **\\**: the default transition goes on the nearest cut, on every selected track that has a cut there, as one undo step. Picture tracks get a dissolve of 1 s, centered on the cut; sound tracks an equal-power dissolve of 6 frames. Select the picture and sound tracks together and one press does both.

Nearer an item's start or end with nothing against it (a title alone, the first or last shot), the item fades in or out there instead, inside the item: over what is below it, from or to black on the bottom track, from or to silence on sound. A fade's band drags by its inner end only.

A transition needs media past the cut: the outgoing clip's after its out, the incoming clip's before its in. Where there is not enough, it is shortened to what there is, and a tip says how long it is and how far the media runs. The timeline marks a shortened transition at its corner.

## Sound dissolves

Across a sound dissolve the outgoing clip plays on into its media past the cut, fading out, while the incoming one starts early from its media before the cut, fading in. Two curves:

- **Equal power** (the default): the loudness holds through the dissolve, each side 3 dB down at the middle. Right for two different sounds.
- **Linear**: straight lines that sum to one. Right for one sound into a continuation of itself, such as two takes of the same room tone.

What you hear is what a render writes, to the sample. A dissolve put on while playing is heard from the next play, as with any edit.

## The transition box

**Shift+\\** opens the box at the nearest cut (or double-click a transition on the timeline):

- **Kind:** dissolve, dip to black, dip to white, or a wipe left, right, up or down.
- **Length:** 1, 1.5, 2, 3 or 5 seconds, or any number of frames.
- **Where:** centered on the cut, starting at it, or ending at it.
- **Curve** (on a sound cut): equal power or linear. The lengths offered there are 6 frames, 1, 2, 3 and 5 seconds.

With picture tracks selected, the box is for them; with only sound tracks, for those. Double-clicking a transition opens the box for its own track.

Apply puts it on (Enter does too), Remove takes it off, and Make default makes it what Quick Transition puts on. Esc or a click elsewhere closes the box.

## On the timeline

A transition is a band across its cut, as wide as what plays, with its kind's name on it (a sound dissolve's with its curve).

- Click the band to choose it; Delete takes it off.
- Drag either end of the band to make it longer or shorter, a frame at a time. Centered, both ends move.
- Double-click it for the box.

Effects ▸ Add transition, and the command palette (Ctrl+K), have each kind (Transition: Dissolve, Transition: Dip to black…), Remove the transition at the nearest cut, and Quick Transition's lengths and sound curve.

See also [Cutting](help:task/cutting), [The timeline](help:panel/timeline).
