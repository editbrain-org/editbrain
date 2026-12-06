# Shared projects: media, libraries, clips and projects

How editbrain keeps media, clips, sequences and projects, how they refer to each other, and how it all works when the files are on shared storage (a NAS, an SMB or NFS share, LucidLink) with one or more machines working at once. The help page for editors is `help/tasks/shared-projects.md`.

## The short version

```
camera files ──ingest──▶ LIBRARY (media)  ◀──plays── CLIP (in a bin)  ◀──cut in── SEQUENCE
 (originals,              one per project,            names media by key:          its items name the clip,
  never changed)          in parts, one per           "<part id>#<n>"              and keep a copy of what
                          machine and drive                                        they play from it
                                    ▲                          ▲                          ▲
                                    └──── PROJECT: the .ebp file + "<project> Bins" folder ┘
                                          (bin tree, bins, sequences, histories, locks)
```

- **Media** is a file in a **library**: the library's own copy (DNxHR, made at ingest) or the original used in place. A library has a **catalog** (SQLite) saying what each file is.
- A **clip** is the editor's handle on media. It lives in one **bin**, and names its media by **key**, never by path.
- A **sequence** is a cut. Its items name the clips they cut from, and keep a copy of what they play, so a sequence plays without reading its bins.
- A **project** is a small file plus a folder: the bin tree and settings in the file, each bin and sequence a file of its own in the folder, each person's undo in History, and the locks.
- Nothing refers to a file by its path except a library's own catalog. That is why drives can be mounted anywhere, libraries can be found again, and several machines can share one project.

## Media and libraries

### What ingest does

Ingest brings a file into the open project's library:

- **Copied, as DNxHR:** most camera files (H.264, H.265, ProRes...). The library keeps its own copy, `media/<number>_<name>.mov` (for example `00003_36A-2.mov`), in the project's format. The original is left where it was and is never changed or deleted by editbrain.
- **Used in place:** a file editbrain plays as it is (DNxHR, most sound). The catalog points at the original itself.
- **Beside it**, in the library: its waveform (`peaks/`), its pictures for bins (`thumbs/`), proxies (`proxies/`), and its transcript (`transcripts/<number>.json`) if transcribed.
- **Each of those is checked against its media** before it is used: waveforms and proxies by the media file's size and index, transcripts and thumbnails by the hash of the file the media was ingested from. One that names another file is never used, so files moved between libraries by hand never show another clip's picture or words.

The catalog records, for each media: its path, the file it was ingested from (its **source**) and that file's hash, its picture and sound, and its timecode. The source is what clips are named after (`36A-2`); the number in front of the library's file (`00003_`) is the library's own and is never shown as a clip's name.

Ingest runs in the engine's background workers at the lowest priority, so it gives way whenever you edit or play. Every job is listed in the jobs pop-up (from the activity indicator), with Pause, Cancel and, for jobs left from an ingest that stopped part way, Carry on; a bin shows the files coming into it at its foot.

### A library in parts

A project has **one library**, with one id and one name in the Projects and libraries window, however many drives and machines hold its files. Its files can be spread over several folders, called **parts**, each with its own catalog:

```
MyFilm_59a60d_edit1          this machine's first part
MyFilm_59a60d_edit1_part2    when its first drive filled
MyFilm_59a60d_edit2          another machine's part
```

- The name is `<project>_<first 6 of the library id>_<machine>`. The short id keeps two libraries of one name apart, and the machine says who writes the part. Names are for people only: the engine finds each part by the id in its catalog, whatever the folder is called and wherever the drive is mounted.
- **Each part has one writer:** the machine named in it. Every machine reads every part. One writer for each catalog is what lets machines ingest at the same moment, at full speed, with no locking over the network. A part that names no writer becomes the part of the first machine to open it for writing.
- Another machine, or another person, finds the project's library by the record in its catalog that it is that project's own (`own_of`, written when it is ingested into as the project's, or adopted), so their media goes into a part of it, not a new library. A library given a name of its own at ingest is never taken as the project's, even if it was filled with the project open. A library with no such record gets it the next time media goes into it as the project's own.
- Parts are made as drives fill and, one per machine, when several machines ingest.
- Renaming a project doesn't rename its library's folders. Rename its folders to match… (the Project media tab's ⋯) renames the parts this machine writes (another machine's are renamed there), and is refused while anything plays or an ingest into the library runs.
- Each part holds `ABOUT THIS LIBRARY.txt`, written by editbrain for people looking in the folder: what it is, its other parts, the projects using it, and the folders of any files it uses where they are (which a copy of the folder does not hold).

### Where ingest puts media

Each machine has its own list of media locations, in the order ingest fills them, each keeping some space free (Settings ▸ Media and ingest ▸ Where ingest puts media).

- Ingest writes into this machine's latest part, on the first location with room above what it keeps free.
- An ingest's size is estimated before it starts (the project format's bitrate × length, or the file's own size when it is used in place). One that won't fit goes to the next location, which gets a new part. With no room anywhere, it is refused before it starts.
- A drive that fills anyway stops the job cleanly: nothing is half kept, and the job is offered to the next location.

### Media keys

A clip names its media by **key**: `<part id>#<media number>`, for example `9cafb4…#126`. The key doesn't change when a drive is mounted somewhere else, a folder is renamed, or the part is copied to another machine. Each part keeps its media, waveforms and thumbnails in its own folder, so two machines' numbers never clash however parts are copied about. A media number is never given out twice in a part, so a key a bin still holds never plays a different file.

### How media is used

Projects ▸ Media shows, for each file, where it is used, across every project editbrain can find (the project folders and those opened lately):

- **Cut in:** a sequence uses it (through a clip, a subclip or a multicam). It can't be deleted; the refusal names the sequences.
- **In bins only:** a clip of it is in a bin but no sequence uses it. Deleting asks first, naming the bins whose clips would go offline.
- **Unused:** nothing uses it. It can go to the Trash after one question.

Only the library's own copies are ever deleted from here; an original used in place, and every copy's camera original, always stay. Deleted media goes to the Trash.

### A library whose project is gone

A library can outlive its project (the project trashed without its media, its file lost, the library brought on a drive). Its media still plays, and any project can use it.

- The Projects and libraries window lists a library under the project whose own it is, under each other project that uses its files, and otherwise among the libraries no project uses, naming the project it was made for. A project on a drive that isn't connected counts as not found, so editbrain never deletes anything because no project was found.
- **Adopt into** the open project (AdoptLibrary) makes every part the open project's own, and the project ingests into it from then on. Its old library stays where it is. Refused while another project that is found has the library as its own.
- **Delete…** (DeleteLibrary) moves every part's folder to the Trash, after the name is typed. Offered only for a library no project uses, and refused for any other by the same rule; while a part is offline, or while an ingest into it runs.

## Clips, bins and sequences

### Clips

A clip is an object in a bin with a name (`editbrain.name`) and its tracks (`editbrain.tracks`): `V1`, `V2`... for pictures and `A1`, `A2`... for sound channels, each naming a media key and channel. One clip can join a picture and separately recorded sound. A **subclip** plays part of another clip (`editbrain.subclip_of`).

A clip made from ingested media is named after the file the media came from (`36A-2`), never the library's numbered copy. Generated shots are named from their prompt.

### One home each

Every clip and sequence lives in **exactly one bin** (its home). There are no reference clips: copying a clip into another bin makes a separate clip of the same media, and changing one never changes another. So a bin's file holds all of what is in it, one lock covers it, and no change in one bin reaches into another.

- **Delete** in a bin deletes the chosen clips and sequences from the project, after asking ("Delete 126 clips and 1 sequence? Undo brings them back."). One also in another bin is only taken out of this one. A sequence goes with its items, so a clip only it plays can go with it; a clip a kept sequence plays is refused, naming the sequence.
- **Take out of the bin** (right-click) takes them out of this bin only. What is in no bin is still in the project, unseen, and still holds its media.

### Sequences

A sequence has tracks; each track holds items, each a piece of a clip's track placed at a time. An item names its clip (`Source::Clip { clip, track }`).

Each sequence file also keeps **a copy of every clip it plays** (subclips' parents and multicam angles too). A reel cut from 30 or 40 bins must not bring them all into memory to play, and with the copies it doesn't need them. So:

- opening or playing a sequence reads none of its bins; match frame and the like go back to the clip, reading just its bin;
- a change to a clip that changes how it plays (relinking, gain, color) rewrites the copies in every sequence using it;
- deleting a clip whose sequence is also deleted is fine; deleting one a kept sequence plays is refused.

A sequence can be deleted (RemoveSequence: its items, track markers and tracks, out of every bin, as one undo step).

## Projects on disk

```
MyFilm.ebp                         the project file: bin tree, project settings, people, index
MyFilm Bins/
    project.json                    which project this folder belongs to
    Dailies_16ec9e00000002.ebb      a bin: its contents list, and every clip in it
    test_16ec9e0000001e.ebs         a sequence: its tracks, items, markers, words, clip copies
    History/
        c790d800b604-1000.ebh       one person's undo steps and view (a machine and a login)
    Locks/
        open-<machine>-<process>.lock     each engine with the project open
        bin-<id>.lock, sequence-<id>.lock who holds what
```

- **The project file** keeps what belongs to the whole project: the bin tree (folders, bins, names and order), project settings, the people who have worked on it, the library it ingests into, and an **index** of every bin and sequence (names, contents, what each sequence plays) so the project opens without reading every bin.
- **Each bin and each sequence is a file**, so each can have its own lock and two people can work in one project at once. A sequence is not inside its bin's file, so it is locked apart from its bin. Each file is written whole (written beside itself, synced, renamed into place), so nobody ever reads half of one. A file is named by what the bin or sequence was called when made plus its id; renaming never renames the file.
- **A bin or sequence has one writer at a time, its holder, and is never merged.** Everyone else always reads a whole, consistent file. Only the bin tree, in the project file, is merged, thing by thing, when two people change it at once.
- **Every edit is written as you make it.** There is no save to forget; Ctrl+S (Save now) also folds the history and makes sure it is on the drive.
- **Undo and the view are each person's own**, kept in their History file: undo steps, named versions, and the view (bin arrangement, column widths, sorting, where a sequence was scrolled). They survive closing and reopening, and looking at a bin never changes its file.
- **Bins are read when needed,** so memory and opening time follow what is open, not the size of the project. Opening a project reads the tree, the index and the sequences. A bin is read when it is opened or something in it is needed, and let go of after a minute unneeded; the sequence in a monitor and the bins of its clips are never let go of. Locks, asks and names use the index, so a bin not read can still be held, asked for and named.
- **A new bin's file is written before the project file that names it,** and another machine may look between the two. What it reads of the bin then can't all go in (its bin is not in the tree yet), so the file is not taken as seen: it is read again at the next looks, until the project file has caught up.
- **The index is never answered from when it may be behind.** Each row keeps its file's size and time (`unit_stamps`). A bin or sequence whose file differs is read before anything is answered from its row, and reading puts the row right.
- **Work across every bin** (every clip by kind, moving media, taking media in) reads the rest in the background at low priority, waiting while anything plays. The status bar shows a dial filling as bins are read.
- **A project from before bins were files** is split the first time it is opened. The file as it was is kept as `MyFilm (before bins).ebp` and anything in no bin goes into a bin named "Unbinned".
- **File and folder names** editbrain makes never hold a character some system or share reserves (`ingest::names`; see `engine.md`, File names).

## Shared storage

### What counts as shared

editbrain notices shared storage by itself, from the filesystem: NFS, SMB/CIFS, FUSE (LucidLink, sshfs, rclone), 9P, Ceph, Lustre, GPFS. Nothing to set. (`EDITBRAIN_SHARED_ROOTS`, colon separated, marks folders by hand; the checks use it to stand a folder in for a NAS.)

### The rule: nothing is a live database on the share

SQLite isn't safe over SMB or NFS in any journal mode, and changes can take time to reach other machines. So each machine works on a copy of its own, and what goes to the share is always a whole file with one writer, put in place in one step. No `-wal`, `-shm` or `-journal` file is ever on the share. On shared storage:

- **The project file** is read from a copy on this machine, fetched again when the file on the share changes (its size or time). A copy is kept only when it is as long as the file said it was and the file has not changed meanwhile: storage that tells of a file before it holds its bytes (a cloud filespace just after another machine wrote) gives a short or empty copy, which is fetched again, not read. A change to it takes a short write lock (`.MyFilm.ebp.writing`, taken over after 20 seconds if its writer stopped), copies the file here, makes the change, merges the bin tree with anyone else's, and puts the file back whole.
- **Each person's history** is worked on here (`~/.cache/editbrain/projects/<hash>/History`) and put back whole on Save now and on closing. Opening fetches it when the share's copy is newer, so moving between machines keeps your undo.
- **Bins, sequences and locks** are files written whole, so they stay where they are.
- **Putting a whole file in place** is a rename over the one there. A file server refuses that while anyone has the file open (another machine fetching it, or this one), saying "permission denied", and may take the old file away as it refuses. A reader has it open only for as long as its copy takes, so the rename is tried again for up to 15 seconds before the write is given up.
- **Library catalogs:** the machine that writes a part works on a copy here (`~/.cache/editbrain/catalogs/<hash>/catalog.db`) as a normal database, and publishes a consistent snapshot of it whole to the share once a change settles (after a second unchanged, 5 seconds at most), and on quitting. Opening a catalog is no change (the empty log it leaves is not counted), so nothing is published when a project is only opened. A part is published again no sooner than ten times what its last publish took: a feature's catalog is over a hundred megabytes and takes seconds to put on a NAS, and whoever opens the catalog meanwhile waits, so a long ingest spends at most a tenth of its time on publishes and other machines see its files up to a minute later; what a killed engine left is published as the next one starts. Every other machine reads its own copy, fetched when the share's file changes, and can't write to it, so nothing written there is lost unseen: ingest aimed at another machine's part goes into this machine's own part instead.

### When the share's file changes

A machine fetches the share's copy of a catalog part it writes only when the file **really** changed there (put back by hand, say), and the engine's log says so.

- The share's file time is not taken on trust. A NAS can settle a file's time a few tens of milliseconds after it is written over SMB, so a moved time alone would make every publish look like a change made elsewhere, and fetching then would put the share's copy over work here. A moved time is checked against the contents published from here (a hash kept with it), and only a file whose contents differ is fetched.
- Work here not yet published is never thrown away: it is kept, and published over the share's file.

### Local caches

The library stays the master copy. The caches keep opening bins and searching from reading thousands of small files over the link.

- **Waveforms, thumbnails and transcripts** read from shared storage are copied to `~/.cache/editbrain/files` (a waveform's on threads of their own, the timeline drawing it when it is in) and read from there until the file changes, up to Settings ▸ Media and ingest ▸ Local cache size (`media.cache_gb`, 20 GB to start), the least lately used dropped first.
- **The word index** (`words.sqlite` in the cache), for searching what was said, and what the media listing says of each transcript (its words, fixes and speakers, in the cache's `transcript-summaries`) are each machine's own: a search or a listing never goes to the share. Both are brought up to date as a project opens, on threads of their own, by listing the transcripts folder and reading only the files whose time or size moved (on macOS each file's time and size are taken from the listing itself, `platform::fs::listed_with_times`: asked of a share a file at a time they cost a round trip each, 14 s for a feature's 18,842 transcripts against 2.4 s); `Status` says how many are still to read (`words_pending`, `summaries_reading`), and at start the shell waits for them at its start-up card. So that a machine new to a project need not read every transcript, each machine publishes a copy of what it has into the library's `index` folder on shared storage (`words.sqlite`, `transcript-summaries.json`): transcripts by file name, since a share is not at the same place on every machine, each with the time and size it was read at. A machine wanting many takes from the published copy those that are still as published, and reads the rest itself. A copy is made on the machine and put there whole under another name, then renamed, at once after a large reading and otherwise no oftener than every ten minutes; it keeps what the copy before had of transcripts this machine has not looked at. The published database is never opened where it lies, and never written in place: one written over a share by several machines does not stay sound. The folder can be deleted; it is made again. A few minutes after the engine starts, and every six hours, the word index forgets what no library has any more, a library at a time and never while the picture moves: the transcripts of a library deleted (its folder gone while the folder it was in is there, or another library made in it) and of media its library's catalog no longer has. A library on a drive or share that is not here now (the folder it was in empty or missing, or its catalog not readable just now) is kept, as the library list keeps it.
- **Each sound file's index** (where its samples lie in the file) read from shared storage is kept in the cache (`audio-index`) by the file's path, size and change time, so a sequence's sound files open without reading each one again.
- **Add-ons** (the transcriber, its models) are in `~/.local/share/editbrain`, never on the share and never in the app's own folder.

### Media and proxies over a link

Playing originals over a slow link is limited by its speed. Proxies help:

- **A forced size:** Play ▸ Proxies can force half, quarter or eighth size for this machine or for one media location. A clip plays by the mode of the location its original is in, the deepest folder if they nest.
- **Made at ingest:** a location can make proxies of everything ingested into it, so other machines read only the small files. Proxies live in the library: one machine makes them and every machine uses them.
- **No Proxy:** with a size forced, a frame whose proxy isn't made shows the original, and the monitor's tag says "No Proxy". Make missing proxies makes what a sequence or bin lacks.
- **Auto** measures each location's read speed on this machine once (Measure in Settings measures again), and turns to proxies where a moment's originals need more than 80% of it.
- **A sequence opens before its sound has.** A sound file this machine has not opened before has its index read from the share, which takes the drive about 40 ms a file however many are asked for at once, and a reel plays some 400. The sequence opens after a quarter second at most; files not open by then are silent, open two at a time on threads of their own (more would only stand in the way of the engine's own reads), and the sequence is made again with them twice a second until all are in. An export waits for the files it asks for. What the timeline asks while they come does not: the sequence's transitions are answered at once (`GetTransitions` with `so_far`), those against a file still opening left out, and a track's waveform is answered with those pieces silent and marked pending; the timeline asks for both again until every file is open.
- **Renders use originals.** The Output panel warns when reading a location would take longer than the part rendered lasts.

## More than one machine

It works with no setup: no accounts, no server, no switch.

- **Who you are:** each machine makes itself a permanent id the first time editbrain runs (kept in `~/.config/editbrain`), named after the computer (`edit1`, `edit2`; `-2` is added if two share a name). You are whoever is logged in (Settings ▸ General ▸ Your name). A machine adds itself to a project's list of people and machines the first time it opens it (People… on a project's right-click). This isn't security: who can open the files is down to the drive's own permissions.
- **Anyone may open a project**, on any number of machines at once.
- **Each bin and each sequence has its own lock.** Opening a bin holds it and closing it lets go; a sequence is held while it is in the record monitor; any edit takes what it changes if nobody holds it, and is otherwise refused, naming who holds it, on which machine and since when. Green means yours, red someone else's (hover for who), no color nobody's. An engine lets go only once its writer has put every edit so far into the files: edits are written a thread behind, and whoever takes the bin next reads its file.
- **What a lock covers:** a bin's lock covers its clips, and its own name, color and place in the tree. A sequence's name and color are in its own file, under the sequence's lock. An edit that changes two bins needs both.
- **A bin someone else holds** opens read-only, with a banner and **Ask … for it**. You can play, mark and cut from its clips, and copy them into your own bins; renaming, moving, deleting, adding and changing settings are grayed out, with a tip naming the holder. It becomes editable in place when the lock is freed. **A sequence someone else holds** opens in the source monitor, to cut from, never into; **Duplicate into a bin of mine…** makes a copy that is yours.
- **Each engine reads back what the others write**, about every half second while stopped and never while playing. The project's files are looked at on a thread of their own (the project file, copied to this machine when it changed, and the listing of its folder of bins): the engine's control loop only follows what a look found, so a busy share never holds a command up.
- **Two machines ingesting at once** each ingest into their own part, at full speed, with no network locking. A file already in another machine's part is found (by name, then confirmed by hash) and you are asked whether to use it. Clips ready for a bin someone else holds go into a new bin of yours, `<bin> ingest <time>`, one for the whole ingest.
- **Locks are files with a heartbeat**, since locking by the filesystem can't be relied on over a share. A held lock's heartbeat counts up every 30 seconds, written on a thread of its own so that a few hundred held bins and sequences on a share never hold the engine; that thread stops beating when the engine's control loop has not turned for a minute, so a stuck engine's locks still go stale. A lock is written, then read back to make sure it won.
- **Locks nobody is using:** a crashed machine would otherwise hold its bins for ever, so its locks go stale after 2 minutes without a heartbeat, counted by the checking machine's own clock so machines' clocks need not agree (Take over…, or free them in People…). On the same machine a lock is free as soon as its engine is gone. Idle release gives locks up after a quiet spell (Settings ▸ Project, 30 minutes to start); it is kept in the project, so it is the same for everyone and not in an exported settings file, and changing it is an undo step. An ask is answered Give it or Keep it; unanswered for 3 minutes with the holder's machine idle for 1, it is given by itself.
- **Undo** takes back only your own steps, and only while you hold what each changed, so no step lands on a state it wasn't made on. A step tied to something someone else holds is skipped, and the status line says so: undo takes your latest step (up to 50 back) that shares no file with any step after it and refers to nothing they make or remove, never past a named version.

### Hiding bins

Each person can hide bins from their own view. The view is kept in the project file under their name (never an undo step), so it follows them to any machine where they are named the same.

- Every new bin records who made it (`editbrain.made_by`). A bin with no maker is everyone's.
- **Hide bins I didn't make**, and **Hide from my view** on a bin, a selection or a folder, change only your view (`SetBinView`).
- **Hide from others** (`HideFromOthers`, bins you made only, one undo step) hides a bin from everyone else's tree.
- **Show all bins** shows them dimmed, each tip giving the reason. Otherwise the tree says how many are hidden. Hiding only affects the tree: sequences, match frame and Find in bin reach hidden bins as before.
- **No bin is private.** A hidden bin opens and works normally for anyone, with the usual locking. Private bins would leave media and sequences others can't reach, lose work when an editor leaves, and confuse what the project holds.

## Things not to do by hand, and what happens if you do

- **Don't move, rename or delete files inside a library folder.** Use Projects ▸ Media: Move to library… moves media and every project using it; Delete or Move to Trash… only deletes what nothing cuts in.
- **Move to library…** (MoveMedia) puts the file into this machine's own part of the library, linked where both are on one drive, else copied, with its proxies, waveform and thumbnails renumbered. Its transcript is copied, never linked, so word fixes stay apart. Every project found is relinked, and the old library keeps a note of where each media went, so a project not found then is relinked as it next opens. It is all or nothing, names the projects first, and is refused while the media is being ingested or transcribed, when it is in a part another machine writes, and while a project using it is open elsewhere.
- **Files put in a library folder by hand** are never played from there unasked, and a missing file is never looked for in another library's folder. The Project media tab says how many, with **Take them in…**. Take in records each file where it is. A file from another library editbrain can read comes with its proxies, waveform, thumbnails and transcript, and keeps its source. Any other file is recorded as its own source: its clips are named after it without the library's number, but its link to the camera original is lost. Ingesting the camera files again is better where they are still there.
- **Don't edit `ABOUT THIS LIBRARY.txt`:** editbrain rewrites it, and never trusts it over the catalogs.
- **Don't copy a project's `.ebp` without its Bins folder:** the bins and sequences are in the folder.

## When something looks wrong

- **Jobs "waiting from before":** an ingest that stopped part way (the engine closed, a crash) left jobs in a library's catalog. They are listed when the project opens and editbrain asks: Carry on, or Show them (then Cancel the ones not wanted). Nothing is ingested unseen.
- **A file cut into a sequence nobody can see:** use Delete in the bin rather than Take out of the bin, so a sequence isn't left in no bin. Move to Trash names the sequences that use a file.
- **The engine's log** is `~/.local/state/editbrain/engine.log`: catalog fetches and publishes, jobs left waiting, refusals. **Drags from outside** (a file manager) are noted in `~/.local/state/editbrain/drops.log`.
- **The local caches** can be deleted at any time with editbrain closed; they are fetched or rebuilt as needed. Never delete anything on the share by hand.

## Where it is in the code

- Libraries, parts and catalogs: `crates/ingest/src/catalog.rs` (copies, publishing, fetching), `crates/engine/src/libraries.rs`, `crates/engine/src/ingesting.rs` (the ingest queue, jobs left waiting).
- Shared storage detection and caches: `crates/shared/src/lib.rs`.
- Projects, bins as files, histories, locks: `crates/project/src/lib.rs`, `crates/project/src/store.rs`, `crates/engine/src/locks.rs`.
- Clips and sequences: `crates/timeline/src/clip.rs`, `crates/timeline/src/model.rs`, `crates/timeline/src/edit.rs` (remove_sequence).
- The checks: `crates/project/tests/shared.rs`, `crates/ingest/tests/shared_catalog.rs`, `crates/ingest/tests/shared_catalog_settling.rs`, `lazy_bins_check.py`, `bin_delete_check.py`, `bin_hiding_check.py`, `library_orphans_check.py`, and the working-together check, `project_locks_check.py --shared`.
