# Shots with their own transparency

Most footage is solid and is ingested as it always is. A shot that carries its own transparency (an alpha channel: ProRes 4444 from a graphics package, QuickTime Animation, a keyed shot) keeps it as an **alpha element**: its picture is made DNxHR like any other, and its alpha goes beside it in a separate lossless file. Nothing about the shot changes in the bin or the timeline: it is one clip, cut in like any other, and its transparency comes with it.

## What ingest does

- The alpha is kept **lossless** (FFV1), 16-bit for 10-bit and deeper pictures and 8-bit for 8-bit ones, so soft edges stay soft and nothing is jagged. Its pixels are exactly the file's.
- A 12-bit picture with alpha (ProRes 4444 decodes as 12-bit) is taken to 10-bit DNxHR, and the ingest note says so. ProRes 4444 without alpha is cut as it is, at its 12 bits; other 12-bit footage without alpha is made CineForm, keeping its 12 bits.
- An alpha that is opaque all the way through (many QuickTime Animation files) is not kept: the note says "its alpha is opaque throughout: none kept", and the clip is solid.
- Proxies of the shot get their own alpha elements, area-averaged to their size.

## Seeing which clips have it

In frame view a clip with an alpha element has a small checkerboard in its corner. In list view the **Alpha** column says how it is read (right-click the column titles to show it).

## How it is read

Choose clips in a bin and use **Clip ▸ Alpha** (or right-click the clip, or an item of it in the timeline):

- **Straight alpha:** the picture's colors are whole and the alpha says how much of them shows. Most files are straight, so this is the default.
- **Premultiplied alpha:** the colors are already multiplied by the alpha (they go dark toward the edges). Choose it if a shot shows a dark fringe round its edges.
- **Ignore alpha:** the picture is shown solid, the alpha left aside.
- **Invert alpha:** what was clear shows and what showed is clear.

Each is one undo step, and a subclip follows its clip. A shadow (Inspector) follows the shape of the alpha, as it follows a title's letters.

See also [Bringing in media](help:task/ingesting), [A bin](help:panel/bin), [The Inspector](help:panel/inspector).
