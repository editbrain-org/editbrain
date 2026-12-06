# Sending a cut to other systems, and bringing one in

The Interchange panel writes a sequence as a file another edit system reads, and makes a sequence from a file another system wrote. Open it with **File ▸ Export ▸ Cut (OTIO, EDL, XML, AAF, ALE)…** or **File ▸ Import ▸ Cut (OTIO, EDL, XML, AAF)…** (also Window ▸ Other panels ▸ Interchange). It has **Send** at the top, **Bring in** under it, and the report of what happened at the bottom.

## Sending a sequence

1. **Sequence:** choose the one to send. The record monitor's is chosen to start.
2. **Format:** choose what the other system reads (below). The line under it says who reads it and what it carries.
3. **Starts at:** the record timecode of the sequence's first frame as the other system will show it, 01:00:00:00 to start. Tick **Drop-frame** for a 29.97 or 59.94 sequence counted that way.
4. **Tracks:** untick any to leave out. Empty tracks start unticked.
5. For an AAF, choose how the **Sound** goes and its **Handles** (below).
6. **File:** it is named for the sequence to start; **Choose…** picks another place. Writing over a file asks first.
7. Press **Send**, then read the report.

## What each format carries

| Format | For | Carries |
| --- | --- | --- |
| **OTIO** | Resolve, Avid 2025.6 and later, Premiere (beta), Kdenlive, Hiero, RV | Every track, cuts and dissolves, markers, each clip's file and timecode. Levels, pan, keyframes, picture settings and color ride in editbrain's own notes in the file: editbrain reads them back whole, other systems ignore them |
| **EDL (CMX 3600)** | Any edit system, color suite or online | One list for each picture track ("<file> V2.edl" and so on beside the first), with up to four sound tracks beside V1's. Cuts and dissolves, 8-character reels, clip and file names in comments, markers as locators. No levels, keyframes or effects |
| **FCP 7 XML** | Premiere, Resolve, Final Cut Pro 7, Lightworks | Every track, cuts and dissolves, picture and sound linked, markers, each clip's file and timecode, each sound clip's level and pan. No keyframes, picture settings or color |
| **FCPXML** | Final Cut Pro, Resolve | Every track, the first picture track as the primary storyline and the others connected to it. Dissolves on the first picture track only, markers, each clip's file and timecode. No levels, keyframes, picture settings or color |
| **AAF** | Pro Tools, Media Composer, Resolve, Fairlight | Every track, cuts and dissolves, markers, each clip's file, reel and timecode, and the sound itself. The one to send to a sound mixer |
| **ALE** | Media Composer, Resolve, dailies and color systems | A log of the clips the cut uses, each once. It is not the cut: send it beside an EDL |

An AAF's **Sound** goes one of three ways: **Inside the AAF** (one file to send, the first choice), **WAV files beside it** (Broadcast WAVs in a folder "<file> sound" next to the AAF: send the folder too), or **Not carried** (for a system that has your files). **Handles** is the seconds of sound either side of each clip for the mixer to trim and fade into, 2 to start. Each sound clip's level and pan go as you hear them, its keyframes and its track's level mixed in. Picture goes by file, reel and timecode, for the other system to link to its own copies.

## What changes on the way out

- **Multicam pieces** go as the clip of the angle each one plays, sound likewise; no format carries the multicam clip itself. An OTIO that editbrain wrote brings the multicam cut back when editbrain reads it.
- **Titles and generated clips** are written offline: the other system sees a clip with no media where each is. Render them to media first to send them (see [Rendering](help:task/rendering)).
- **Speed changes** go in OTIO, and on picture in an AAF. A variable speed is written as its average speed. An EDL, an FCP 7 XML and an FCPXML leave speed changes out: the clip is written at its own speed. An AAF leaves them out on sound.
- **Transitions:** in an EDL and an AAF, wipes and dips go as dissolves. In an FCPXML, a transition off the first picture track goes as a cut.
- **Marker colors** are left out of an AAF.
- **Caption tracks** are not in any of these: send them with **File ▸ Export ▸ Captions…**.

Each of these is counted in the report, with where.

## Bringing a cut in

1. **File:** **Choose…** an .otio, .edl, .xml (Final Cut Pro 7 XML, as Premiere and Resolve write it), .fcpxml or .aaf.
2. **Frame rate** (an EDL only): a list doesn't say what rate it was made at, so say it.
3. **Name:** the new sequence's; leave it empty for the file's own. **Put in:** a bin for it, or none.
4. Press **Bring in**. It makes the new sequence, as one undo step, and opens it in the record monitor.

The cut is made from clips already in the project, so ingest the media first (see [Bringing in media](help:task/ingesting)). Each clip in the file is found by editbrain's own note (in a file editbrain wrote), else by its file's path, else its file name, else the clip's name, else its reel. A clip found nowhere is left out, with a red marker **Missing: <name>** where it was: ingest its file and bring the cut in again.

- From an **AAF** come its dissolves, markers with their colors, speed changes, muted clips, and each sound clip's level and pan. Nested sequences and subclips come in as the clips they play. If the file holds several sequences, one comes in and the others are listed.
- From an **FCPXML**, compound clips, multicam clips and titles are left out, and speed changes with them.
- An **ALE** is written only; it is not read in.

A whole Avid project, with its bins and media, comes over another way: see [Converting an Avid project](help:task/avid-conversion).

## Reading the report

Under Send and Bring in, a line says what was sent (the files) or made (how many clips placed, how many not found). The list under it says what the format couldn't carry or what wasn't found, each kind once, with how many and where. Nothing is dropped without being listed there.

- **Open the sequence** puts a cut brought in into the record monitor again.
- **Show the folder** opens where the files went.
- **Copy the missing list** puts the clips not found on the clipboard, each with its file or reel, a line each.

See [The Interchange panel](help:panel/interchange) for every setting.
