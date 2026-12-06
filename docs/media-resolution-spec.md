# Project media resolution: spec

A project chooses what its library holds: each file at full size, or an offline copy at a
size and profile the project chooses, with each clip still linked to its original for
finishing. Two further parts, each optional, let cutting start sooner and let finishing come
straight from the originals:

- **Cut at once:** a clip is cut as soon as it is ingested, while its copy is still being
  made.
- **The long-GOP helper:** a program of its own that serves full-size frames from long-GOP
  originals (H.264, HEVC and the like) to the engine, for cut at once, for viewing at full
  size, and for color and the render in an offline project.

[premiere-resolve-spec.md](premiere-resolve-spec.md) builds on this spec: a converted Premiere
or Resolve project mostly points at long-GOP files, and without offline copies or cut at
once it waits on its transcode before anything can be cut.

## What does not change

- **Every clip has an intraframe copy in the library,** at full or offline size, in the house
  format (DNxHR, and CineForm at 12 bits, [media-spec.md](media-spec.md)). Editing is always
  from intraframe. There is no mode that never transcodes: every frame decoding on its own is
  what keeps the interface and the engine this responsive, and proxies, prefetch and the frame
  index are built on it.
- **Media enters by ingest only.**
- **Frame N is the same picture everywhere.** The original, its offline or full copy and its
  proxies all count frames through the one frame index made at ingest. A variable frame rate
  is pinned to the clip's rate there, by the same rule for every copy, so changing which copy
  a frame comes from never moves anything in a cut.
- **Settings follow the size.** A clip framed on its offline copy is framed the same on its
  original: size and position settings are kept relative to the picture, not in a copy's
  pixels. Any setting still kept in a copy's pixels is converted by the ratio of the two
  sizes.

## The setting

Settings ▸ Project ▸ Media resolution. Ingest says, before it starts, what it will make.

- **Full** (the default): the rule today. Each file at its native size, its profile following
  the source and never bigger than the source needs; intraframe media cut where it is. The
  library stands on its own.
- **Offline,** at a chosen size and profile, for example 1080p DNxHR LB. Ingest makes that copy
  as the library's media, for every file, intraframe or not, so every clip in the library
  plays alike. A file already at or below the offline size and in an intraframe format is used
  as it is. Each clip keeps the link to its original: its path, its size and a hash, so it is
  known again if it moves. This is how films are already cut: Avid's own offline media, used
  where it is after a conversion, is this mode in effect.

## Proxies, in both modes

Proxies are made in both modes, from whatever the library holds: full copies in a full
project, offline copies in an offline one. Their format does not change (DNxHR in chunks of 96
frames, [media-spec.md](media-spec.md), Beside each file). The reasons hold for offline media
too: shared storage over a slow link or Wi-Fi, a weaker machine, and many streams at once
(multicam, stacked takes, dissolves).

## What the screen shows

The default (`SetProxy`, auto) is the same in both modes: proxies while playing where the
machine needs them, and the library's media whenever the playhead is parked. In a full project
that is the full-size media; in an offline project, the offline copy. Neither costs more than
an intraframe read.

The originals of an offline project are shown only when the editor turns full size on and
accepts that it is slower: read by the engine where they are intraframe (ProRes, DNx, camera
raw once developed) and through the helper where they are long-GOP.

## Finishing an offline project

The editor chooses, per sequence:

- **From the originals:** color and the render read the originals directly, intraframe ones by
  the engine and long-GOP ones through the helper. Nothing more is copied.
- **A full-size transcode of what is used:** only the media in the final cut, at full size,
  with handles, the way Consolidate keeps used media ([media-tool.md](media-tool.md)). The cut
  is then switched to it, and color and the render read intraframe as in a full project.

**Originals are marked when they cannot be found.** An offline project needs its originals at
finishing, so each original is looked for when the project opens and whenever its media
location changes. A clip whose original is missing is marked on its clip and counted on the
Project media tab, long before the render, and Relink finds it by its path, size and hash.

## Changing modes mid-project

- **Offline to full:** the editor chooses the used media or everything. The full copies are
  made in the background, used media first; each clip switches as its copy passes validation,
  and its media id does not change.
- **Full to offline:** the offline copies are made in the background, and each clip switches
  as its copy is ready. The full copies are kept until the editor frees them.

Proxies made from the old copies are kept until new ones replace them: a frame N is the same
picture in both.

## Cut at once

A choice in either mode, not a mode of its own: a clip is cut as soon as it is ingested,
while its copy (full or offline) is made behind. Intraframe originals are read by the engine
meanwhile; long-GOP ones through the helper.

- **The copy behind** is written in chunks, as proxies are (96 frames), so each finished chunk
  is read from disk at once, as intraframe, before the whole file is done.
- **The copy is ingest's own work,** made and checked frame by frame as any ingest copy is,
  never the helper's. Where the playhead and the copy are in the same place, a frame is decoded
  twice, once by each; that is the price of the helper being needed for nothing but speed.
- **Order:** what is cut into a sequence first, around the playhead first; then the files with
  the longest GOPs (a screen recording's 250 frames costs the most to cut directly); then the
  rest. Playback comes before the copy; the copy slows while editbrain is playing.
- **The switch:** when the whole file is written and passes validation as any ingest does, the
  catalog points the clip at it and the helper lets go of the original. The clip's media id
  does not change.
- **Which files:** progressive, square-pixel picture at a constant or variable rate, turned or
  not (the turn is applied as the frame is decoded). Interlaced files, non-square pixels and
  camera raw are still copied before they are cut.

Bin pictures, waveforms and transcripts are made as for any clip.

## The long-GOP helper

A stand-alone Rust program, in a process of its own, so a decoder that crashes takes only
itself; the engine then shows the clip as offline until the helper is back, and says why. It
ships in every release beside the engine, and a setting turns it on and off, off unless set.

It answers the engine's one question, "frame N of this clip", for a long-GOP file as the
engine answers it for an intraframe one, through the same frame index: the frame is decoded
from the original and handed back uncompressed, so there is no second encode and nothing is
lost on the way to the screen or the render. The engine's one change is that its decoder also
takes uncompressed frames. Nothing above the frame source knows the file is long-GOP.

**It only serves frames.** It never transcodes, never writes to a library and never changes the
catalog. The engine links none of its code, only its protocol, so its decoders and the
graphics drivers they use stay out of the engine.

### The protocol

Small and general, so that something other than the engine can use it later (the library
explorer's previews, AI tools reading originals, shots sent out from an offline project):
open a file, give frame N at a size, close it. What only the engine sends is optional and
may be ignored: where each stream's playhead is, which way and how fast it moves, and that
the picture is moving, so the helper's own work holds off as the engine's background work
does. A control socket carries the requests; the frames come back through a ring of shared
memory the helper writes and the engine reads, as plugins out of process and the shared
display already pass theirs.

### What the engine has for it

- **A frame source that is not a file:** beside packets read from a file through the frame
  index, frames from the helper, for the clips it serves.
- **A clip's state in the catalog:** served by the helper, being copied (how far), or done;
  shown where its media is shown, and asked by a command.
- **The switch,** by the proxies' own machinery: each finished chunk of the copy read from
  disk, then the catalog pointed at the whole file (Cut at once, above).
- **A handshake:** the engine looks for the helper beside itself, as it does for the plugin
  host, and checks the protocol's version. Missing or another version, the setting says it is
  not available, and why.
- **Commands** for the setting, the helper's state and each clip's state, as for everything
  else ([testing.md](testing.md), The engine line).

### Without it

Nothing depends on the helper for being right; it only makes things sooner.

| | With the helper off or missing |
| --- | --- |
| Long-GOP ingest | Copied before it is cut, as with no helper at all |
| A clip cut at once, its copy not done | Its finished chunks play; the rest is offline until ingest finishes the copy |
| An offline project, long-GOP originals at full size | Not shown; the full-size transcode of what is used still works |
| Rendering from long-GOP originals | Through the full-size transcode instead |

The checks use a stand-in helper, named by an environment variable as the face worker's is,
that serves frames by decoding in software: frame N from it equals frame N of the finished
copy, decoded, with no graphics card needed.

**Rejected: a layer in the filesystem.** A virtual drive could show each long-GOP file as a
DNxHR file that does not exist, each frame decoded and encoded when it is read. It was
rejected because every frame shown would be encoded and decoded a second time, with a small
loss of quality; it needs a different filesystem driver on each platform; and when it fails,
it fails as a broken disk does.

### Its cache

Its size is counted in GOPs, not gigabytes. **Three GOPs for each stream playing:** the one
the playhead is in (scrubbing and trimming in it are instant), the one before (playing
backwards and J-K-L back), and the one after (forward play never waits). Fewer and ordinary
moves thrash it; more barely helps, because cutting jumps about.

What a decoded frame and a one-second GOP at 30 frames a second cost:

| Footage | One frame | One second |
| --- | --- | --- |
| 1080p, 8-bit 4:2:0 | 3 MB | 93 MB |
| 1080p, 10-bit 4:2:0 | 6 MB | 186 MB |
| UHD, 8-bit 4:2:0 | 12 MB | 370 MB |
| UHD, 10-bit 4:2:0 | 25 MB | 750 MB |
| UHD, 10-bit 4:2:2 | 33 MB | 1 GB |

GOPs run about half a second from cameras, one to two seconds from phones and drones, and over
eight seconds from screen recorders. Three GOPs of one UHD 10-bit stream is about 2.2 GB, so
the cache has three tiers:

1. **Graphics memory: a small, fixed pool.** The decoder's working frames and the frames
   nearest the playhead. Claimed once when the helper starts, never grown behind the engine's
   back. Its starting size is 1 GB or a tenth of the card, whichever is smaller.
2. **System memory: the three-GOP window** for each stream. Its starting size is a quarter of
   the machine's memory, up to 8 GB.
3. **Disk: the copy itself,** while cut at once is making one. A frame decoded once is also
   encoded and written, so a second visit to it is an intraframe read.

**The graphics pool shares the card.** The compositor, the scopes and local AI generation use
the same card, and local AI can want most of it. While a local AI job runs, the pool shrinks
and the helper works from system memory. The AI policy ([ai-policy.md](ai-policy.md)) already
says when local AI may run.

**Frames reach the engine through system memory.** A path that stays on the graphics card
would need memory shared between processes, as the shared display has
([shared-display.md](shared-display.md)); whether that carries over is looked at after the
helper works.

### What it cannot hide

The helper hides the format, not the work:

- The first look at a frame deep in a GOP decodes every frame from the keyframe before it.
- Playing backwards decodes each GOP forwards into the cache, then shows it in reverse.
- Several long-GOP streams at once are bounded by the hardware decoder's sessions and formats;
  some 10-bit 4:2:2 camera codecs decode in hardware only on newer cards. Past the bound, the
  helper says so.

So full size from fresh long-GOP footage is slower than from DNxHR until the cache or the copy
has reached it. Each clip shows its state where its media is shown: cut directly, copying (how
far), or done; and in an offline project, whether its original is there.

### The numbers are measured before they are fixed

The starting sizes above are estimates. The cache's hit rate is shown in System analytics
while footage of each kind (phone, mirrorless, drone, screen recording) is cut in the ordinary
ways: play, J-K-L, scrub, trim, multicam. Each budget is raised until its hit rate stops
improving, and the defaults are set from that.

## Build order

1. The setting, and offline ingest: the offline copy as the library's media, each clip linked
   to its original. Check: frame N of the offline copy is frame N of the original, scaled.
2. Settings kept relative to the picture, checked by framing a clip on its offline copy and
   rendering from its original.
3. Full size by choice: an offline project's originals shown when the editor turns it on.
4. Finishing: from the originals for intraframe media, and the full-size transcode of what is
   used; missing originals marked.
5. The helper for one long-GOP clip, and the engine's decoder taking uncompressed frames.
   Check: frame N from the helper equals frame N of a finished copy, decoded.
6. Cut at once: the copy behind, in chunks, and the switch.
7. The helper's three tiers and their measurements in System analytics.
8. Hardware decoding, the graphics pool, and yielding to local AI.
9. Several long-GOP streams at once.
10. Changing modes mid-project.

## Not built

Built: the helper serving frames by decoding on the processor (`crates/lghelper`, checked
byte for byte against FFmpeg's decode of the whole file, full-range files included), its
protocol and client (`crates/lgproto`), a clip whose frames it serves (`cache::Clip::served`),
and the engine starting it while the preference `media.long_gop_helper` is on
(`GetLongGopHelper`).

Cut at once, in a first form: with the helper on, ingest takes a long-GOP file that needs
nothing done to its picture but a change of pixel format (`plan::servable`), has the helper
check it, makes only its sound into the library, and gives the media its original to be served
from (the catalog's `served` column). The clip is in its bin at once, its job said served in
status; the same job is queued again and makes the copy, which replaces the media under the same
id. Proxies, sending a shot out and faces on ingest wait for the copy; faces asked for by hand
read the original. With the helper off or failing, a served clip is offline until its copy is
in.

A long-GOP file the helper does not serve is copied before it is cut, and says why
(`plan::copied_first`): PlanIngest counts such files among those it looks at and gives the
first one's reason, which the bin says as the ingest starts, and each one's job keeps the
reason in its note.

The Settings window's Media area has its row, Cut long-GOP files while they are copied, with
the helper's state under it.

Not built: the copy behind in chunks, and its order by
what is cut and where the playhead is (the copy is made whole, in the order ingested); files
turned, deinterlaced, cropped or scaled as they are copied, which are still copied before they
are cut; the offline mode, finishing, the cache tiers and hardware decoding.

### What is kept in a file's pixels today

Most of what an item keeps is relative to the picture or in the sequence's pixels, and so is
the same whichever copy is read: the transform, crops and corner pins, the frame's radius,
border and shadow, the built-in effects, mask shapes and their feathers, point, plane and
stabilize tracks, face boxes, titles, particles, generated inserts and OpenFX settings. Proxies
are already handled where this matters, through the ratio of the decoded picture to the file's
size. These are in the pixels of the file an item opens, and so need converting, or remaking,
once that file can be an offline copy:

- **A key's grow and blur** (`media::key`).
- **A paint brush's size** (`media::paint`).
- **The automatic mask's grow and soften, and its matte pictures,** made at the file's size.
- **A camera solve's lens and principal point** (`track.camera`), in the solved file's pixels;
  its `camera.json` records the size it was solved at.
- **Shots sent out:** the plate is the item's file as it is, and its mattes and the version
  brought back are at that size. In an offline project a shot goes out from the original.
- **One-to-one placement** keeps no number, but shows the file at its own pixel size, so an
  offline copy shows smaller. It is placed by the original's size.

Optical-flow files are made at the file's size too; they are a cache, made again.
