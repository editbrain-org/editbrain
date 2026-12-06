# The Interchange panel

Send a sequence to another edit system, or bring another system's cut in as a sequence (Window ▸ Other panels ▸ Interchange, or File ▸ Export ▸ Cut, or File ▸ Import ▸ Cut). For finishing elsewhere: color, an online, or a cut started on another system brought over.

## Send

- **Sequence:** the one to send. The record monitor's is chosen to start; ↻ reads the list again.
- **Format:** what the other system reads. The line under it says who reads it and what it carries.
  - **OTIO (OpenTimelineIO):** for Resolve, Avid 2025.6 and later, Premiere (beta), Kdenlive, Hiero and RV. Every track, cuts and dissolves, markers, and each clip's file and timecode. Levels, pan, keyframes, picture settings and color ride along in editbrain's own notes in the file: editbrain reads them back whole, other systems ignore them.
  - **EDL (CMX 3600):** for any edit system, color suite or online. A list carries one picture track, so each picture track gets its own list (named "<file> V2.edl" and so on beside the first), with up to four sound tracks (A to A4) beside V1's. Cuts and dissolves, 8-character reels, the clip's name and file in comments (`* FROM CLIP NAME`, `* SOURCE FILE`), and markers as locators (`* LOC`). No levels, keyframes or effects.
  - **FCP 7 XML (Final Cut Pro 7, Premiere):** for Premiere, Resolve, Final Cut Pro 7 and Lightworks. Every track, cuts and dissolves, picture and sound linked, markers, each clip's file and timecode, and each sound clip's level and pan. No keyframes, picture settings or color.
  - **FCPXML (Final Cut Pro):** for Final Cut Pro and Resolve. Every track: the first picture track becomes Final Cut's primary storyline, the others are connected to it. Dissolves on the first picture track, markers, and each clip's file and timecode. No levels, keyframes, picture settings or color; a transition on another track goes as a cut, and the note says so.
  - **AAF (Pro Tools, Avid):** for Pro Tools, Media Composer, Resolve and Fairlight; the one to send to a sound mixer. Every track, cuts and dissolves, markers, and each clip's file, reel and timecode. The sound goes as media, so the mixer can open it without your files: each sound clip's part of its file, with handles either side, at 24-bit 48 kHz. Each sound clip's level and pan go with it as the mixer's system reads them (Audio Gain and Audio Pan on the clip), with the clip's own level, its keyframes and its track's level and Mixer automation already mixed in, as you hear them. Picture is referred to by file, reel and timecode, for the other system to link to its own copies. Wipes and dips go as dissolves, and marker colors are left out (the report says so).
  - **ALE (Avid Log Exchange):** for Media Composer, Resolve, dailies and color systems. A log of the clips the cut uses, each once: its name, tape, the start, end and duration of the whole clip, its tracks, rate and file's name. It is not the cut: send it beside an EDL, so the other system knows the clips the list names.
- **Sound** (AAF only): how the sound goes.
  - **Inside the AAF:** one file to send, the sound in it. The first choice.
  - **WAV files beside it:** Broadcast WAVs in a folder "<file> sound" next to the AAF, each stamped with its time of day, the AAF linking to them. Send the folder with the AAF.
  - **Not carried:** no sound media: sound refers to its files as picture does, for a system that has your files.
- **Handles** (AAF only): seconds of media either side of each sound clip, for the mixer to trim and fade into. 2 seconds to start. Less where the file runs out.
- **Starts at:** the record timecode of the sequence's first frame as the other system will show it, 01:00:00:00 to start. **Drop-frame** counts it drop-frame, for 29.97 and 59.94 sequences.
- **Tracks:** untick any to leave out. Empty tracks start unticked.
- **File:** where it goes; **Choose…** to pick. It's named for the sequence to start. Writing over a file there asks first.
- **Send** writes it. Each clip's file is the library's copy that plays (the original it was ingested from is in editbrain's notes in OTIO), and source times are written from midnight, its start timecode included, as other systems count them.

## Bring in

- **File:** an .otio, .edl, .xml (Final Cut Pro 7 XML, as Premiere and Resolve write it), .fcpxml (Final Cut Pro's own; compound clips, multicam clips and titles in it are left out, with a note) or .aaf (as Media Composer, Pro Tools, Resolve and Premiere write it). From an AAF come its sequence (the top one, if it holds several: the others are listed), every picture layer as a track, dissolves, markers with their colors, speed changes, muted clips, and each sound clip's level and pan; nested sequences and subclips come in as the clips they play. Effects editbrain can't carry are listed, their clips kept.
- **Frame rate** (EDLs only): a list doesn't say what rate it was made at, so say it. The record monitor's sequence's rate is chosen to start.
- **Name:** the new sequence's; empty for the file's own.
- **Put in:** a bin for it, or none.
- **Bring in** makes the new sequence, one undo step, and opens it in the record monitor. Each clip in the file is found among the project's clips: by editbrain's own note (a file editbrain wrote), else by its file's path, else its file name, else the clip's name, else its reel. Picture and sound of one clip at one place are cut in linked. A clip found nowhere is left out, with a red marker **Missing: <name>** where it was: ingest its file and bring the cut in again.

## What happened

Under the two, a line says what was sent (the files) or made (how many clips placed, how many not found), and a list says what the format couldn't carry or what wasn't found, each kind once with how many and where. Nothing is dropped without being listed here. For example, an EDL lists the dissolves it moved to start at their cut (a list can't say a dissolve was centered: the same frames play), reel names it had to shorten, and levels it couldn't carry.

- **Open the sequence:** a cut brought in, into the record monitor again.
- **Show the folder:** where the files went.
- **Copy the missing list:** the clips not found, each with its file or reel, a line each, to paste or to find them by.

Scripts and the Assistant do the same with **interchange.export** (sequence, path, format, start_timecode, drop_frame, tracks, and for an AAF sound: "embed", "beside" or "link", and handles in seconds) and **interchange.import** (path, rate for an EDL, name, bin). The formats to send are "otio", "edl", "xml", "fcpxml", "aaf" and "ale"; all but "ale" are read in too.
