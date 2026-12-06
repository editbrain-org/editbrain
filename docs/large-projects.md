# Large projects

A feature's project is thousands of clips in hundreds of bins, its media on shared storage.
The measure used here is one reel of a feature converted from Avid: about 4,100 clips in
144 bins, 38 sequences, 7,100 media files (689 GB) in one library on a network drive, reels
of 1,000 to 1,260 items on 21 tracks.

## The rule

An editor works in the scenes they are cutting, not in every bin. So a bin is read only
when it is opened. Opening the project reads the project file and its index of bins.
Opening a sequence reads that sequence, which carries the clips it plays. Beyond that,
only the few bins the editor has open are read. Nothing else asks for every bin.

The same holds for the media. A library's catalog records every file it has: its size,
its sound, its transcript, whether its faces were found, and where it is kept. Whatever
asks about the media is answered from the catalog. The folders the media is in are looked
in at three times only, and never to answer a question about what is known:

- **At start**, behind the splash and before a project is open, the projects and the
  libraries in the media locations are read: a project's file, a library's catalog. No
  media folder is looked in.
- **When a file is used**: playing it, drawing its frames or its waveform finds it or
  finds it gone, one file at a time.
- **When asked**: Check files, on the Project media tab, looks whether the open
  project's media is where it is kept. The engine does the looking (`CheckFiles`,
  file_checks.rs), on a thread of its own: it lists each folder once, pauses after each
  for as long as it took, waits while the picture moves, says how far it has got in
  status (the activity indicator shows it) and can be stopped. What it finds is kept on
  the machine (`GetFileCheck`), and the Project media tab's head shows it with when it was made.

The reason is the storage. Media linked where it lies can be spread over hundreds of
folders on a NAS that answers one request at a time: a walk of them takes minutes, and
everything else read from that storage waits behind it. Listing a library for what is
known of it is `ListMedia` with `as_kept`, which reads the catalog alone.

## How it is kept

Each bin's row in the project's index keeps the objects the bin holds (`Row::objects`): each
clip's id, name, kind, media keys and tracks. So anything that asks for every clip of a
kind is answered from the rows (`Document::every_object`) without reading a bin: listing
every clip, which bins use a media file, search, the Pages panel finding the script, a new
title finding a free name, a finished generation finding its clip, and finding every take
that says marked words.

- A bin that lists a clip kept in another bin shows it from that bin's row.
- A bin's sequences come from the project's list of them. A sequence's file keeps a copy
  of every clip it plays, so playing never reads bins. A clip held in memory only as
  such a copy stays its own bin's, though another bin that lists it is read: it is never
  filed under that one, and the index always says where it is kept. A sequence read
  that lacks a copy of a clip it plays has that clip's bin read with it.
- The list of sequences is the project's own as well as their files: one just made is
  in it before its file is written, and one just removed is not.
- A bin whose file changed since its row was written (someone else's edit), or whose row
  an older engine wrote, is read once and its row written again.
- A bin is read when it is opened, or when a clip in it is changed.

On the measure above:

| What | Bins read | Time |
| --- | ---: | ---: |
| Every clip (3,905) | 0 (183 before) | 0.04 to 0.17 s |
| The Pages script | 0 (183 before) | 0.13 s or less |
| Opening a bin of 38 clips kept in other bins | 1 | 0.01 s |
| Opening a bin of 5 sequences | 1 (6 before) | 0.01 s |
| Opening a bin of 512 clips, with thumbnails | 1 | 1.75 s |

The project file grew from 2.4 to 4.0 MB for it, and is still read in 0.03 s.

## The check that holds it

`crates/project/tests/feature_sized.rs`, in the suite's `cargo test`, makes a
feature-sized project: 3,750 clips in 150 dailies bins, 40 scene bins listing them, 6 reels
of 1,000 items. It checks what each step reads (opening the project: nothing; every clip:
no bin; a scene bin: itself; a reel: itself; a change: the clip's own bin) and times each
against a limit. `EDITBRAIN_LOG_READS=1` logs each bin read on a real project.

## What still reads every bin

Whole-project jobs that change clips: relinking, moving media to another library, taking
media in, and exports. Each reads every bin into memory, to be let go of from a minute later: four at a time, those left longest first, a second apart, so that no one pass holds the engine for more than a few hundredths of a second. A clip leaving memory is asked about (does a cut that stays play it) of what is kept of who plays what, never of every cut's items, so what a pass takes does not grow with the cuts read.
What is planned for these, and for the engine doing one thing at a time, is in
[future.md](future.md), Large projects, what is left.
