# Avid project conversion

The design and reference for the converter. How to use it is in [docs/help/tasks/avid-conversion.md](help/tasks/avid-conversion.md). What is not built is collected under Not built, at the end.

## What it is for

Take a copy of an Avid Media Composer project (bins and its MXF media) and make an editbrain project of it: every clip ingested into the project's library with waveforms, proxies and transcripts as editbrain makes them, the bins as bins, and each sequence cut as Avid had it, as far as editbrain can play it. Whatever editbrain can't do is left out, and a report and markers say where.

**Not for:** working back and forth with Avid, writing Avid projects, or converting while Avid is open. Avid isn't needed at all.

## Its shape

- **A converter of its own** (`python/editbrain_avid`, a Python package and command), not part of the engine. It reads the Avid project, works out a plan, and does the conversion entirely through editbrain's command API, as any script would. The shell runs it as its own program (File ▸ Import ▸ Avid project…).
- **No engine change.** Avid keeps each clip as separate files, one for picture and one for each sound channel (OP-Atom MXF). Each file is ingested as media of its own and the clip is made of its files (AddClip takes several media, picture first).
- **Typed and type-checked.** The conversion's bugs are in IDs, timecodes and edit rates, so each gets a distinct type: a clip ID can't be passed where a file ID is expected, and frames and sound samples are different types. Edit rates are held exactly (Avid's float 23.976 is 24000/1001). The package is held to `mypy --strict`, and a change that doesn't pass it doesn't go in.
- **Reading Avid's files:** bins (`.avb`) with [pyavb](https://github.com/markreidvfx/pyavb) (MIT license), which reads sequences, clips, tracks, effects, locators and the IDs that tie clips to their media. Media files are matched by those IDs (each MXF says which clip it belongs to), so Avid's media database files aren't needed. MXF headers are read with pyaaf2.
- **A venv of its own** (`scripts/avid_setup.sh`: pyavb, pyaaf2, mypy), checked by `python/avid_check.py` (in the suite), which makes a small Avid project of its own (pyavb bins, OP-Atom MXF by ffmpeg).

The modules:

- `types.py`: clip IDs, media IDs, edit units and samples as types of their own.
- `bins.py` (the only module that touches pyavb): a bin's clips (master clips, subclips, groups), its media files (file source mobs with a file descriptor; tape, film and sound recorder descriptors are where media came from, not media), and its sequences as events (cuts, gaps, transitions, effects with their inputs, group cuts with every angle).
- `mxf.py` (the only module that touches pyaaf2): an MXF's header partition only: its clip (the material package), its media (the file package), picture or sound, rate, length, codec (Avid DNx by compression ID).
- `project.py`: the project folder's bins read into one model.
- `index.py`: the media index.
- `survey.py`: the survey's report.
- `related.py`: the bin index and bringing in a bin.
- `plan.py`: the plan.
- `convert.py`: the conversion, through the running engine.

The commands, from `python/`:

    ~/.local/share/editbrain/avid/venv/bin/python -m editbrain_avid survey <project folder> --media <folder> [--media <folder> ...] [--bin <bin> ...]
    ~/.local/share/editbrain/avid/venv/bin/python -m editbrain_avid plan <project folder> --media <folder> [...]
    ~/.local/share/editbrain/avid/venv/bin/python -m editbrain_avid convert <plan .json> --project <editbrain project> [--location <media location>]

`--work` names the converter's own folder (the work folder, `~/.local/share/editbrain/avid` by default); `--json` says what is going on as lines of JSON, for the shell.

## What real Avid bins show

Findings from a feature project that shape the design:

- A shared project has a folder per editor holding only that editor's settings (`.avp`); the bins are in the project's own folders. One film can have 3,436 bins, 3.1 GB.
- Dailies bins hold subclips (AutoSync), scene bins group clips. A bin keeps the clips its sequences cut from, so what a sequence uses can be worked out from its bin alone.
- In the cuts most effects are sound: pan and volume, level keyframes (ControlClip), channel combiners, audio dissolves, and Avid's audio time warp. Almost all the time warps are Avid's own mixed-rate adapters: a 23.976 clip's sound in a 24 sequence sped 1001/1000 to play in step with its picture, frame for frame. The converter gives such a cut the speed of the rates' ratio, picture and sound, and the survey counts them apart from time warps an editor set. Picture effects are few: dissolves, speed changes, AniMatte and 2D mattes, resizes, flips and graphics.
- An MXF names its clip and media; its own track number is not the clip's channel (the bins say which file is which).
- An imported graphic (a .psd, .tif or .png with transparency) keeps its alpha as a file of its own: an RGBA file of the A channel alone, 8- or 10-bit, beside the picture's DNxHD under the same clip. The master clip's picture track is an essence group whose choices are the picture's file and the matte's. The converter reads both (a track's `alpha`).
- Media is on more shares than the dailies': sound effects, music, mixdowns, VFX and render shares, where the editors' renders and imported graphics go. Every share with an `Avid MediaFiles` folder is a search root.
- Some MXFs have their first blocks overwritten with zeros. Most still say whose they are from the rest of their header, and the plan names them for sure; those zeroed further are matched by name.
- Codecs found: DNxHD 36 (most picture), 115/120, 80, 175x; ProRes 422 HQ and 4444 (Avid resolutions 3710 and 3790, a few mixdowns and VFX); PCM 16- and 24-bit.

## How it is put together

### Settings

- **Search roots:** the folders and shares media is looked for in (`--media`), in priority order. The window fills in every folder holding `Avid MediaFiles` beside and above the project.
- **Destination:** the editbrain project, and the media location its library goes in (`--location`).
- **Rules:** when the same media is found more than once, it comes from the first search root that has it, then the newest. Transcription is ingest's setting, or set for the conversion (`convert --transcribe yes|no|setting`).

### Media index (kept, separate from any project)

It crawls the search roots and reads the header of every MXF: the IDs that tie the file to its clip, format, duration and path. The index is saved in the work folder, keyed by path, size and modified time, so a rescan reads only new or changed files. A NAS's snapshot and recycle folders are passed over. Crawling the shares is the slow part on a big project; this way it is done once, not on every open. A root is searched for new files when it is new to the index or when asked (`--search`); otherwise a survey or plan checks only the files it needs (still there, same size and time, else read again) and says when the roots were last searched. One reel of a feature project (7,126 files on eight shares): a plan in under 2 minutes, where searching the shares took 40.

### Project reader

The user opens the Avid project folder (the `.avp` and its bins). pyavb reads every `.avb` into one model of bins, clips, subclips and sequences. The Attic (Avid's automatic bin backups), the trash's copies and a NAS's snapshots are ignored.

### Resolver and plan

It joins the project model to the media index. Every clip ends up found, found more than once (the rule picks one and the report says which), or offline. The result is the survey report and a **plan file**: a JSON file and its summary in the work folder, listing the media to copy, the missing (damaged ones named), the bins with their items, the clips (a master's files in order, a subclip's range, a group's angles and where each starts) and the sequences. The user reviews it; nothing has been written to the library yet.

### Executor

It runs the plan through the engine API: ingest into the library, make the clips, rebuild bins, build sequences.

- **Re-runnable without duplicates:** every object keeps its Avid id, and its editbrain ids are the converter's own writer tag over a counter. The project's ids are all read first (sequences, tracks, items) and the counter is kept on the project (`avid.next_id`), so a run again neither makes a sequence twice nor takes an id in use. A later run (more bins, or an offline drive found) reuses what is there and adds only what is new, adding to bins that are there. A conversion that stopped part way is carried on by running it again.
- `--sequence <name>` converts one sequence alone, with the clips it cuts from and their media.

### Report

`converted-<plan>.md`, in the work folder: what was done, everything left out or changed, and offline media.

### The window

**File ▸ Import ▸ Avid project…** (`python/editbrain_shell/avid_convert.py`). One window asks for the Avid project folder, the folders its media is in, the whole project or chosen bins, the editbrain project's name and folder, where its library goes (a media location), what happens to the media files (used where they are, or copied into the library: the cost of each is said under the choice, since a project whose media is used where it is plays only while that media is connected), and Transcribe and Find faces (on by default, for this conversion whatever the settings say).

- **Look** runs the plan and says what it takes (files, GB, missing, clips, sequences, bins). When it finds no clips or sequences (an empty bin) it says there is nothing to convert and Convert stays off.
- **Convert** is offered once it has looked. It opens the new project in the editor and runs the conversion in the background, the activity indicator saying how far, at what rate and about how long is left: the converter says each batch of media in and each sequence begun, and the shell takes the rate over the last five minutes of those. At the end it offers the report.
- The converter runs as its own program with `--json`: each line it says, each batch of media ingested with its keys, and the end of a plan or conversion, as JSON. Each file is transcribed and read for faces by the engine once it is in, as the converter's ingest asks (`--transcribe`, `--faces`).

## Read only

The Avid project and its media are only ever read. Media editbrain plays as it is (Avid's DNx picture and PCM sound, which is nearly all of it) is **used where it is**: the library points at the MXF files and nothing is copied, so its media step is minutes of indexing where copying a feature's media took hours. The whole conversion still takes hours on a feature: its bins are read, waveforms made and, unless turned off, its sound transcribed and its faces found. The editbrain project then needs the Avid media to stay where it is; the Project media tab says how many files the library uses outside its own folder, and Bring into the library… copies them in later. With `--copy` the converter copies them into the library unchanged as it goes, and the editbrain project needs only the library, so the Avid media can be archived once the conversion is checked. Media kept by its place wants a media location: files outside every location are kept by their whole path, which breaks when the drive moves.

- **Mount the Avid shares read-only** on the converter's machine, so a bug can't write there even if the code tries. This is the guarantee; the rest is defense in depth.
- **Every Avid file is opened read-only** in the code too. Each bin is opened `'rb'` by the converter and handed to pyavb as an open file, so pyavb never opens a path itself.
- **Nothing is written beside the Avid media** or in the Avid project folder. The media index, plan and reports live in the work folder. The command refuses a work folder or report inside the Avid project or media, and the window refuses an editbrain project or library there.

## Bringing in a bin, or the whole project

The user picks a project, then either the whole project or a bin (`--bin`). A bin brings in:

- **The bin itself, whole.**
- **Every bin directly related to it, whole:** each bin that shows a clip the chosen bin's items use directly (a sequence's cuts, every angle of a group, a subclip's master clip). Every clip in those bins comes in, cut or not, with all its media.
- **What those bins' clips need to play, and nothing more:** a clip one of them needs that none of them shows (a scene bin's group clip made of a dailies bin's subclips, say) comes in alone, into the bin that shows it; that bin is not brought in whole. One level only: the user can bring in such a bin whole by choosing it too.
- **Never whole: copies, libraries and the Trash.** Bins in the Trash are never brought in whole. The folders of copies and libraries are the project's own names, so they are a setting (`--not-whole <folder>`, remembered for the project). Their bins still give the clips needed, alone, and a clip shown in both an original and a copy comes from the original. Why: without the rule one reel of a feature project brings in 167 bins whole, 50 of them assistants' copies and 48 sound-effect libraries; with the folders of copies, music, sound effects and stock named, it brings in 57 bins whole and 953 clips alone from 85 others.

The survey lists the bins brought in whole and why (how many of the chosen bin's clips each shows), and the bins brought in for some clips. A bin's related bins are found from the **bin index**: every bin's shown clips and what each clip refers to, kept in the work folder by path, size and modified time, so it is read in full once and after that only for bins changed since.

- **Small runs add up to the whole.** Because clips keep their Avid IDs, a reel brought in first is the first part of the real conversion, not throwaway work; a later bin or the whole project adds only what is new.

## Three steps

### 1. Survey (read only)

It reads the bins and the MXF headers and changes nothing. It reports:

- the bins, with how many clips, subclips and sequences each holds;
- each sequence's length, format (size, rate) and number of tracks;
- **the effects census:** every kind of effect, how many times it is used, in which sequences, and what becomes of it (see below);
- **the media:** what is found, found twice and missing, and how much of it the cuts use with handles (`--handles`, 1 second by default).

### 2. Plan

- The whole project, or a bin (see Bringing in a bin).
- All the media of the bins brought in.
- The library and its media location.
- Transcripts: as ingest's setting has them, or on or off for this conversion.

The plan's summary gives the files, their GB and the time to copy them (what `--copy` would take).

### 3. Convert

- **Media:** each file is ingested from where it is into the project's library. DNxHD/DNxHR picture and PCM sound at 48 kHz (Avid's usual) are used where they are, or with `--copy` copied in unchanged; anything else is encoded as ingest encodes it (docs/media-spec.md). Waveforms are made at ingest; proxies and transcripts follow in the background.
- **Clips:** each master clip is made of its files (V1, then A1, A2...). A track whose file is missing, damaged or failed is left off the clip and kept in its `avid.offline` to relink (an engine clip with a track it can't find can't be measured at all). A subclip is a range of its clip. A group is a multicam of its angles, each marked where the others' latest start falls.
- **Graphics:** a graphic's picture and matte are joined in the work folder (`mattes/`, FFmpeg's alphamerge into ProRes 4444) and that file is ingested, the picture scaled to its matte's size when it is stored narrower (thin-raster DNxHD, 1440 wide for 1920), so its clip has an alpha element, read premultiplied (Avid's fill is made over black; its matte is 0 clear, 255 solid). The matte alone is never ingested. Every picture track of the clip plays the joined file, and a key over the picture (Blend Graphic, a matte key) is then its alpha, unmarked. A graphic whose matte can't be joined comes in turned off (`editbrain.off`) and marked, rather than solid over the picture. A later run that can join it gives the clip already there its joined file, turns the graphic on where it was cut in, and takes away the markers saying it was off.
- **Bins:** as bins, in the same folders, each holding all it shows in Avid's order (a clip may be in several), the clips named as Avid named them.
- **Sequences:** built track for track as literal changes, each cut an item of its clip's track.
  - A clip of a compatible rate plays frame for frame as Avid plays it (23.976 in 24 at 1001/1000, its sound varispeed: the mixed-rate adapters). Avid's motion effects come over as speeds.
  - Transitions are made at their cuts: the outgoing item runs to the cut and the incoming from it, and SetTransition fits them to the media's handles. Dissolves and dips come over as themselves; others as a dissolve, marked.
  - Locators become markers, each at its place on the track.
  - Audio Pan Volume carries over: its level (Avid's fixed point, 2^29 at unity) as the item's gain, its pan (0 left, 16384 center) as its pan, and its rubber band (a ControlClip of points, each frames from the effect's start and a level) as "level" keyframes in dB at times in the item's clip, the fixed level folded in.
  - A cut whose clip wasn't brought in or whose file is missing leaves a red marker (Missing:, Offline:) and a gap. An effect that is left out leaves a magenta one (Avid: <effect>, for example "Avid: Color Correction"), the item kept, so it can be found and redone by hand.
- **Report:** what was done and what was left out.

It never writes to the Avid project or its media (see Read only).

## What carries over

| Avid | editbrain |
| --- | --- |
| Clips, subclips | Clips, subclips |
| Bins and folders | Bins and folders |
| Cuts, splices, gaps (filler) | Items and gaps |
| Dissolves, dips to color | Transitions |
| Other transitions | A dissolve, marked |
| Locators | Markers (color and comment kept) |
| Clip gain, sound levels and pan (fixed values) | Item levels and pan |
| Audio keyframes (rubber banding) | Level keyframes (dB, in the clip's time) |
| Track names, sync, patching | Tracks |
| Multicam | Group clips as multicams in bins; a sequence's group cuts flattened to the angle cut in |
| Nested sequences (collapsed tracks) | Flattened to the pieces, as editbrain does when cutting from a sequence (no nesting); noted |
| Imported graphics with a matte | A clip with an alpha element; a key over picture is its alpha |
| Speed changes | Speeds (motion effects, and the mixed-rate adapters as the two rates' ratio, frame for frame) |
| Freeze frames | Left out, marked |
| Color correction | Left out, marked |
| Avid titles (Title Tool, Titler+) | Left out; the title's text kept in the marker's note |
| Resize, picture-in-picture, crops | Left out, marked (editbrain has Transform; the converter doesn't set it) |
| Other video and audio effects | The item kept and the effect left out, marked |

What is never brought over, and why:

- **Avid's media database files:** not needed, since each MXF says which clip it belongs to.
- **The Attic, the Trash's copies and a NAS's snapshot and recycle folders:** backups and deleted work, not the project.
- **Tape, film and sound recorder sources:** they say where media came from; they are not media.
- **A matte file on its own:** it is the alpha of its picture, joined to it.
- **Nesting:** editbrain has none, so nested sequences are flattened.

The survey's census shows how much of each effect there is before any decision about building more of it.

## Not built

- **Effect clips and motion effect clips** in bins: the report lists each as not carried over.
- **Effects left out and marked** that editbrain could take: resizes, picture-in-picture, crops and flips as Transform; AniMatte and 2D mattes as mattes; Avid's EQ as the EQ insert; freeze frames, strobe and repeated frames; color correction; AudioSuite plug-ins.
- **Titles** as plain editbrain titles made from the text. Only the marker is made.
- **A journal** of finished actions. A run again works out what is there from the Avid ids instead.
- **A check of each copy against its source** by the converter (a checksum for a straight copy).
- **The survey's estimates** of ingest, proxy and transcript time. (The window refuses a copy the library's place has no room for, and says about how long the copy takes.)
- **Taking only the media the cuts use**, with handles. The survey reports how much that is; the plan takes all the media of the bins brought in.
- **Choices of proxies and transcripts in the plan** (all up front, or only what the cuts use).
- **Search roots kept as a share plus a path**, mapped to each machine's own mount point. They are given as folders.
- **AMA-linked media** (camera files left where they were, found through the paths the bins hold). The converter is built for media made in Avid (MXF under `Avid MediaFiles`).
- **Rebuilding one failed sequence** through a check of its events. A sequence can be deleted by hand and converted again with `--sequence`.
- **Converters for Premiere and Resolve**, each a sibling of the same shape ([premiere-resolve-spec.md](premiere-resolve-spec.md)), and one for Final Cut XML.
- **Sequences sent back to Avid**, linked to its own master clips ([avid-round-trip-spec.md](avid-round-trip-spec.md)).
