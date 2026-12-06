# Rendering

Ctrl+M shows the Output panel over the bins (Output on the tool strip). It renders the record monitor's sequence: between its marks when both are set, else the whole. Every track as cut, or as muted and soloed, leaving out what the timeline's M and S leave out of playback.

1. Choose a preset on the left: Masters for full quality, Uploads for each platform's size and bitrate, Mine for your own. From an HDR sequence, the 10-bit masters (ProRes, DNxHR HQX, H.265 10-bit) make an HDR file; the others make the tone-mapped picture as Rec. 709.
2. Check the settings on the right: the size (the preset's, the sequence's, half, or your own), how a frame of another shape is reframed (crop, fit, or fit over a blurred fill), the file name (type over it to name the render yourself) and the folder. Anything over a platform's limit is said, not refused.
3. Press Enter (or Render).

The render joins the queue below. Background runs it at the lowest priority and holds it while the picture moves; Take over runs it at full speed. A finished render's clip goes into the project's Renders bin, made first if there is none. Show opens its folder; Cancel stops the chosen render, and Clear finished takes the finished ones off the list.

Ctrl+Shift+M renders the record monitor's sequence again as last time, without opening the panel. "Save as my preset…" keeps the settings as a preset of your own.

**Captions** (in the settings): None leaves caption tracks out; **Burn in** draws the chosen caption track onto the picture; **Beside it** writes it as an SCC file beside the render.

## Rendering in the timeline

What plays live needn't be rendered, but where pictures, effects or transitions stack up, a stretch can be rendered so it plays smoothly: the timeline's right-click **Render** has In to out (else the whole sequence), Everything that needs it, The chosen clips with their effects, Background rendering, the Render cache… and Delete unused renders. The render bar along the ruler shows what is rendered: see [The timeline](help:panel/timeline).

## Frames as pictures

Ctrl+E saves the frame the active monitor shows as a picture, with no render: File ▸ Export ▸ Frame…, or right-click the picture. A box asks the format (PNG at 8 bits, TIFF at 16 bits, or JPEG), the folder (the output folder unless you choose one) and the size (its own, or one you type, the picture fitted in it); it offers what you used last.

Ctrl+Shift+E (Export marked frames…) saves every marker's frame and the marked in and out the same way, one picture each.

Each picture is made as a render makes the frame, at full quality, and named after what it came from and its timecode ("Main cut 00-01-12-05.png"), numbered on if that name is taken. It runs in the Output panel's queue, in the background.

See also [The Output panel](help:panel/output).
