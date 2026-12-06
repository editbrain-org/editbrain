# The Output panel

A tool on the tool strip, shown over the bins (Ctrl+M, File ▸ Output…): render the record monitor's sequence through a preset. At the top, the sequence and its range: between the marks when both are set, else the whole (or the whole, chosen); and its tracks: every track as cut, or as muted and soloed (leaving out what the timeline's M and S leave out of playback). Left, the presets: Masters, Uploads (each platform's size and bitrate) and Mine. Right, the chosen preset's settings: the size, how a frame of another shape is reframed, the file name and the output folder; anything over a platform's limit is said, not refused. With a caption track in the sequence, **Captions**: **None** (caption tracks left out, the default), **Burn in** (the chosen caption track drawn onto the picture, in its style, as the record monitor shows it) or **Beside it** (written next to the file as an SCC of the same name, timed from the render's first frame, for broadcast delivery); the track chooser beside it picks which. See [Captions](help:panel/captions).

Rendering reads the originals. When a media location the sequence's clips are in reads too slowly here for a render to keep up with real time, the panel says so under the length, with about how long reading it will take (the speed is the one in Settings ▸ Media and ingest ▸ Proxies by media location).

**File name** holds the name the render's file will get: the sequence's name and the preset's, with the preset's extension. Type over it to name the render yourself, with or without the extension; a name already taken in the folder gets a number after it, so nothing is overwritten. The name you type is for that one render: once it is queued, or when you empty the box, the box holds the sequence's and the preset's again.

Enter or Render renders with the chosen preset; double-clicking a preset does too. Save as my preset… keeps the settings as a preset of your own, and Delete removes one of your own.

Below, the render queue: Background runs renders at the lowest priority, held while the picture moves; Take over runs them at full speed, editing going on. Cancel (or Delete) stops the chosen render, Show (or a double-click) opens its folder, and Clear finished takes the finished ones out of the list. A finished render's clip goes into the project's Renders bin, made first if there is none.

Ctrl+Shift+M renders again as last time from anywhere.

See [Rendering](help:task/rendering).
