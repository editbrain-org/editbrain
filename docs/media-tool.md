# editbrain-media-tool: seeing, moving and working on libraries

A separate app for looking after media outside editbrain. It shows what is on each drive,
moves libraries and clips, keeps footage from a library that is going, deletes what is no
longer needed, and finds faces and transcribes a whole library unattended (its Work tab).

It is for an editor or an assistant, each on their own machine, while others cut in
editbrain. It needs no project open and no editbrain running.

One window, five tabs: Drives, Libraries, Storage, Moves, Work. The code is
`python/editbrain_media_tool/`, `python/editbrain_library_worker/` (the Work tab) and
`crates/engine/src/media_moves.rs` (drive access, the media lock, part moves).

## How it fits with editbrain

- **Over the engine API.** Every look and every move is a command a script could send.
  editbrain's Project media tab and Projects and libraries window use the same commands.
- **An engine of its own.** The tool starts `editbrain-engine --library-only` on its own
  socket (`media-tool.sock` in the runtime folder) and stops it on quitting. A second
  tool on the same machine is refused. The library-only engine has no graphics card, no
  picture, no sound and no window, and never saves its settings, so the speeds editbrain
  measures and keeps are not touched. It takes about 38 MB of memory and none of the
  card, against about 322 MB and 268 MB of the card for a whole engine without a window,
  and about half the idle CPU. It lists a library of about 23,000 files in 2 s. It reads
  the machine's settings, libraries and media locations as editbrain does.
- **Any platform.** Libraries are found by id across the machine's media locations,
  never by path, so a drive can be `/mnt/nas`, `/Volumes/NAS` or `N:\`. The tool names
  no path but the ones the user picks.
- **Beside editbrain.** Everything runs while editbrain is open on the same machine; the
  Work tab's jobs are then handed to editbrain's engine (In step with editbrain).
- **No new kind of storage.** Libraries, parts and clips are as
  [shared-projects.md](shared-projects.md) describes them (A library in parts).

## Drives, allowed per job

The Drives tab lists the machine's media locations. Each is set, for this job, to one of:

| | |
|---|---|
| **Off** | Not read. Its libraries aren't listed. |
| **Look only** | Read: its libraries, parts and clips listed and measured. Never written. |
| **Can write** | Read and written: moves and copies can land here or leave from here. |

- Every drive starts **Off** each time the tool opens. **Same as the last job** offers
  the last job's choices again; they are never assumed. They are kept per machine in
  `media-tool.json` beside the engine's settings, as the job's, not as an editbrain
  setting.
- Can write is grayed when the system won't let this machine write there (a read-only
  mount, a share without permission). It is asked without writing anything: on Windows
  the folder is opened for adding a file, which its access list answers, and a read-only
  volume is not writable. A drive not there now can only be Off.
- **Use these drives** sends the choices to the engine (SetDriveAccess). Until then the
  engine has every drive off. A choice changed after that goes to the engine at once.
- The engine checks the choices in every command that moves, takes in, renames or
  deletes media. A command that would touch a drive not set to Can write is refused
  before it starts, naming the drive. editbrain never sends SetDriveAccess, so it works
  as before.
- The choices show along the top of the window the whole time.
- **Add a drive…** adds a media location (SetMediaLocation). That is how the engine
  finds libraries on a drive, so it stays a media location, for editbrain too.

## Seeing

### Libraries

One row per library on the drives the job may read: name, the project it belongs to (or
that no project was found, and which it was made for), its parts and their drives, its
clips and its size. Only parts on drives the job may read count; a library with none
isn't listed. A side panel shows each part (drive, size, the machine that writes it,
whether it is there now) and each project using it, with the project's owner.

- Read with GetLibraries on a thread of its own when the tab is first chosen. **Look
  again** reads it again.
- Search by library or project name; filter by drive.
- A library whose media is held by a move says who holds it (`held_by`).

### A library's clips

Each clip's name, kind (picture and sound), length, where it is used, and what it takes
on disk: the original, its proxies, and its side files (waveform, thumbnails, transcript,
faces), apart.

- Read with ListMedia and GetMediaUse. Sizes are measured by the tool: the file,
  `proxies/<id>/`, and the side files.
- Search by name or by where it is used; filter by Used or Not used.

### Playing a clip

Beside a library's clips is a viewer: picture with sound, the proxy where there is one,
else the original. Keys while the viewer has the keyboard: J K L, space, ← →, I and O.
A scrub bar shows the playhead and the marked range. The transcript's words near the
playhead show under the picture. It plays and marks; cutting stays in editbrain.

- **Mark in and out, then Keep this range** keeps that stretch in the tool (said under
  the clips) for Keep footage.
- The viewer uses a second, ordinary engine, started the first time a clip is chosen and
  stopped when the clips are left, the tool closes, or after 5 minutes unused. It is the
  same engine as editbrain, so MXF, DNx and color look as they do there. Turning
  playback on inside the library-only engine would mean starting its graphics card and
  sound part way through its life; a second engine does the same with no engine change,
  and the Work tab's jobs keep the library-only one to themselves.
- It plays from a project of its own in a settings folder of its own
  (`media-tool-viewer` in the state folder, the machine's `engine.conf` copied in so it
  finds the same libraries). So it is never listed as a project using them. Both are
  deleted when it stops.
- Its picture is presented into the viewer's window by window id, as editbrain's
  monitors are.

### Storage

For each drive the job may read: space used and free, by kind.

- **Originals**, counted file by file on the drive each is on, since one used in place
  isn't in its library's folder.
- **Proxies**, **renders** (the render cache's folders), **side files** (waveforms,
  thumbnails, transcripts, faces), and the rest of the drive as not editbrain's.

And what could go:

- libraries no project uses (sized by their folders; originals used in place stay);
- clips no sequence or bin uses (their files in the library, and proxies);
- files in a library's folder its catalog doesn't know, put there by hand (found with
  TakeInMedia's dry run);
- renders, which are made again where they are next needed.

Nothing in Storage deletes. **Show** opens the library, or its clips with Not used.

The tool measures on a thread of its own: walking the folders is the same work wherever
it runs, and the engine needs no change for it. 235 libraries on one drive take about
24 s. **Measure again** does it over.

## Moving

Every move is a dialog with its **dry run first**: what goes where, its size, the time
it will take, the projects relinked, and anything refused and why. One button then does
it.

### A library, or one part, to another drive

**Move to a drive…** in the Libraries tab (MoveLibraryPart). For example MyFilm to a NAS.

- A background job. Each file is hashed as it is read, then read back from where it
  went and hashed again.
- Then the catalog is written on the new drive whole, from the database. The old
  catalog is put aside (`catalog.db.moved`) with `MOVED.json` saying where the part
  went, when, by whom, and each file moved.
- The part is found on the new drive by id. Projects need no relinking; every engine
  finds it there the next time it looks. An engine playing from the old copy keeps its
  open files and opens the new copy next time.
- The old folder is left until the user deletes it (see Deleting).
- A part another machine writes is refused: move it on that machine.
- A link to a folder inside the part, or a folder that can't be read, stops the move:
  a short list would be moved, and later deleted, as if it were whole.
- Renders are in the render cache, not the library's folder, so a move leaves them.

### Clips into another library

**Into another library…** on a library's clips (MoveMedia, as editbrain's Project media tab).
The media moves with its proxies, waveform, thumbnails and transcript, renumbered. Every
project found using it is relinked. A note is left in the old library for projects not
found now.

### Keeping footage from a library that is going

**Keep footage…** on the chosen clips (KeepFootage). Choose how much of each clip:

- **Whole clips**: moved as MoveMedia moves them.
- **What is used, with handles** of a length the user sets, in frames each side.

With handles, **one piece per clip**: from the first frame any project's cuts use (or a
range kept in the viewer starts) to the last, plus the handles.

- Picture is copied without re-encoding. Sound is decoded and written again in its own
  codec, to the sample. The timecode is moved on to the piece's first frame.
- The piece is then taken in. Once it is in, every cut within the piece is relinked,
  keeping its frame. A cut reaching beyond the piece stays on the old library.
- Its transcript is cut to match. Faces are found again by the Work tab.
- A clip nothing uses, with no range kept, is refused: keep it whole or mark a range.
- A project held open elsewhere is not relinked; the dry run says so.

The kept media goes into a library that stays: an existing one, or **a new stock
library** (named, on a drive the job may write to, associated with any of the projects
using the old one, or none). Deleting the old library is a separate step.

Closing the tool while a part is being moved or kept pieces are being taken in asks
first: the pieces would be left without their cuts relinked.

## Deleting

The tool never deletes as a side effect. Deleting is its own command, with a dry run:

- **A library no project uses** (DeleteLibrary; Delete in the Libraries tab, its name
  typed). A library a project uses is refused, naming the projects. Each part's folder
  goes to the system's Trash. Originals used in place stay where they are.
- **A folder a move left behind** (DeleteLeftBehind; Delete… in the Moves tab). It goes
  only once every file it moved is checked where it went. Where its drive has no Trash,
  the plain command to delete it is given for the user to run.

**Who may delete** a library's media:

- the library's own owner (whoever made a stock library);
- the owner of a project it belongs to or is associated with;
- anyone who types the production's password, the one that locks its AI policy
  ([ai-policy.md](ai-policy.md)), or its recovery code.

Everyone else is refused, saying who may.

- A project's owner is whoever made it (a project setting). SetProjectOwner hands it
  on: by its owner, or with the production's password. In editbrain it is Settings ▸
  Project ▸ Owner. The Projects and libraries window and the tool's Libraries tab name each
  project's owner.
- An owner's name is who you say you are on this machine, not a login; the password is
  the real lock. With no password set, the owner's name alone protects the media. With
  no owner and no password, anyone may delete. The dry run says so in both cases.

## Libraries for many projects

A library need not belong to one project.

- **A stock library** is no project's own, made on purpose: B-roll, stock footage, kept
  footage. MakeLibrary makes one (**Make a stock library…**, or Keep footage's "A new
  stock library"). Its maker is its owner.
- **It can be associated with any number of projects** (SetLibraryProjects), or none.
  Associating or letting go of it doesn't touch its media.
- editbrain's Projects and libraries window lists a stock library under each project that
  uses its files.

## Shared storage

The tool works while others edit, on other machines, in the same projects and libraries.

- **A move holds the media it moves.** The media lock is `.editbrain-media.lock` in the
  library's first part (else the first part there now), with the project locks'
  heartbeats and stale rule. A file beside it says what is being done (`moved`). A stale
  holder is taken over.
- While someone else holds it, Ingest, MoveMedia, TakeInMedia, RenameLibraryFolders,
  DeleteLibrary and part moves are refused, naming who ("its media is being moved by
  edit2 (Sam) since 14:02"). GetLibraries says who (`held_by`). The engine moving a part
  refuses its own writes into that library too: what is written into a part being
  copied would be left behind.
- **Playing isn't stopped.** Others keep playing from the old copy while the new one is
  made.

## The Work tab

Faces, transcripts, waveforms and proxies for a whole library, unattended. Finding faces
in about 23,000 files at 1.5 files a second takes four hours; this does it overnight
without editbrain open.

### Why it can run on its own

Each answer is written into the library, not the project:

- transcripts: `<library>/transcripts/<media id>.json`
- faces: `<library>/faces/<media id>.json`
- waveforms: `<library>/peaks/<media id>.peaks`
- proxies: `<library>/proxies/`

So a file is read once, whatever project uses it. The only part that needs a project is
giving each face a person (Person 1, Person 2…, named in the People panel). The worker
has no project open, so its engine leaves the faces in the library without people;
editbrain's engine gives a project's people to faces found while it was closed when the
project opens, in the background, once (remembered in the project's people as "given").

### Using it

- **Library:** only libraries whose parts are all on drives the job may write to, once
  Use these drives is pressed. Choosing one counts what is done and what is to do.
- **What to do:** Find faces, Transcribe, Waveforms, Proxies, each ticked on its own.
  "To do" leaves out files already done. Faces and proxies leave out sound-only files;
  transcripts and waveforms leave out files with no sound.
- **Faces: files at once:** 1 to 16. The default is the engine's own: the machine's cores
  divided by 12, at most 6 (see How it works).
- **Pause** holds it between files. **Stop** finishes the files being worked on and
  leaves the rest. Start later carries on where it left off, because "to do" is always
  worked out from the files present.
- **Shut down the computer when done:** off by default. It is ticked only by a click,
  never by the keyboard, so a stray Space can't shut the machine down. When everything
  ticked is done it shows a 60-second countdown with Cancel, then shuts down. It does
  not shut down after Stop or an error.
- **Failures** don't stop a run. The window says how many; the log has each.
- **The tray:** minimized while working, the tool goes to the tray. Closing while
  working asks whether to stop or keep going in the tray. On macOS, from Start until the
  work ends it holds an activity (`editbrain_library_worker/awake.py`), so macOS never
  naps it in the tray; the engine it drives holds one for its life.

### How it works

- The jobs run one after another: faces, transcription, waveforms, proxies, each if
  ticked. Running faces and transcription together saved nothing: transcription ran 2.2
  times slower beside four face workers, and the total was the same.
- **Faces:** the engine's finder (`FindFaces`, as editbrain's Find faces), several files
  at once, each with its own worker process. The worker's engine is given as many
  files as are read at once (`FindFaces`' `workers` says how many, in place of the
  editor's setting), so Pause and Stop hold between files; it neither keeps nor
  carries on with the files editbrain left waiting. A file the engine could not read
  is counted as failed with its reason. Faces use the processor and the network, not the graphics card. Reading
  from a network drive, one worker takes about 4 s for a minute of footage, four about
  1.3 s, six about 1 s, and eight are no faster. Keeping the models loaded between files
  gained only about 7%, so each file keeps its own process.
- **Transcription:** the engine's own queue (the models load once, about 6.5 GB of the
  card), fed two files at a time so Pause and Stop hold between files. A job canceled
  or lost is counted as failed, never as done.
- **Waveforms:** editbrain's ingest tool (`editbrain-ingest peaks`), eight files a call.
- **Proxies:** the engine's proxy maker, as the library's proxy settings say, only what
  is missing, four files at a time. A batch cut short by Stop is not counted as done.
- The engine says, for each file, whether its faces, waveform and proxies are made and
  when it was added (MediaInfo `faces_found`, `peaks_made`, `proxies_made`, `added`).
- **Logs:** `library-worker.log` in the state folder
  (`~/.local/state/editbrain/` on Linux): each failure, each run's start and end, and
  each change of the shut-down tick. The engine's log, `library-worker-engine.log`, is
  beside it. Nothing is written beside the library.

### In step with editbrain

editbrain's engine does this work too, so two engines never do it at once on one machine
(two transcribers on one graphics card, two writers of one catalog).

- With editbrain open, Start hands the ticked work to editbrain's engine, each kind as
  the one command it has for it (FindFaces, Transcribe, MakeWaveforms, MakeProxies with
  missing), naming the library's files still to do. It runs in the background there,
  held while the picture moves, and shows in editbrain's jobs pop-up and its Project media
  tab. The Work tab follows it in editbrain's status until none is left; Stop cancels
  what is left there. Pause is editbrain's own: it holds the work while it plays.
- Quitting editbrain is never asked for (an editor mid-edit keeps their place), and the
  work is not sent to the Project media tab instead: that tab is the open project's,
  and the Work tab's library may be any.
- Shut down the computer when done is grayed while editbrain is open: a machine with an
  editor open is not shut down from here.
- If editbrain closes before handed work is done, the tab says so; Start again does the
  rest on the tool's own engine.
- If editbrain starts while the tool's own jobs run (looked for every 2 seconds), they
  finish the files being worked on, then stop. The tool stays open; Start again hands
  the rest over.
- Each answer is written whole: to a temporary name, then renamed. Both sides work out
  "to do" from what is there. So a stop, a crash, or another machine doing some of the
  same work can at worst read a file twice. Neither reads half a file.
- editbrain's own Find faces uses the same workers, the same number at once, and starts
  no new file while playing.

## Long jobs

A part move can take hours over a network.

- It keeps a journal (`.editbrain-move.json` in the new folder): each file checked
  there, with its source's size and time when checked.
- **Stop** in the Moves tab stops it; a stopped move changes nothing in the old part.
  **Carry on** (or moving it there again) picks it up, trusting only files the journal
  says were checked and that have not changed since. This also covers a crash or a
  closed laptop.
- The Moves tab lists each move with its state, how far it is, and who started it, and
  the folders moves left behind.

## Starting it

- `scripts/editbrain-media-tool` opens the tool.
- **File ▸ Media tool…** in editbrain opens it too, as a program of its own that stays open when editbrain quits; asked for again while it is open, editbrain says so (it is told open by its own engine's socket). The Work tab's jobs are handed to editbrain's engine while it is open.
- `scripts/editbrain-library-worker` opens it on the Work tab (the same as `--work`).
- Both make the Python API from `proto/` first if it is out of date.
- The engine must be built (`editbrain-engine` in `target/release` or `target/debug`,
  or on the PATH); waveforms need `editbrain-ingest` too.

## The checks that hold it

All three are in the suite (`scripts/all_checks.sh`).

- `python/media_tool_check.py` (the window, offscreen): its own engine, the Drives tab's
  rules, libraries and clips listed by drive, the viewer and its engine, the Work tab
  embedded.
- `python/media_moves_check.py` (the engine, no window): drive access, the media lock, a
  part move stopped and carried on, deleting what a move left, owners and the
  production's password, stock libraries, keeping footage with handles.
- `python/library_worker_check.py`: the Work tab's engine, what a library has to do,
  Pause, each job in turn, the log, the shut-down countdown.

## Not built

- Who has a project using a library open now, and when a library was last used.
- The clip's waveform and markers on the viewer's scrub bar.
- Several pieces for a clip used in places far apart: one piece per clip is kept.
- Handles on long-GOP originals. They are refused; keep them whole.
- Choosing what to keep by sequence, bin, marker or search (clips are chosen by hand).
- A **Bring renders** choice on a move or copy.
- Gather, rename a library's folders and take in files, from the tool (editbrain's
  Project media tab has them).
- Filters by project, part, kind and date, and search by timecode or transcript words.
- A drive allowed for one job without becoming a media location.
- A message telling engines to switch to a moved part at their next stop.
- Asking another machine for a part it writes. It is refused.
- Relinking a project held open on another machine, through the engine that has it open.
- Moves shown in editbrain's People list.
- A report for each move saying what moved, what was refused and how long each part took.
- An engine storage report (the tool measures).
- The plain delete commands when a whole library's drive has no Trash.
- A "working on it" note beside a file one side is reading, so the other skips it.
- A desktop launcher entry.
