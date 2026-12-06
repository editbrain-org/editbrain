# Projects and media

How a project's files come in, where they are seen, and where projects and libraries are
managed. Three places, by how near each is to the editing:

1. **Ingest stays in the bin.** Files dropped on a bin, or ingested into it, show in that bin
   at once, each a row (or frame) for a clip still coming in, with how far it has got. The
   status bar's activity indicator says what is running; clicking it opens the jobs pop-up.
   Nothing is put over the bins.
2. **Project media** is a tab in the bin row, shown only when asked for (Bin ▸ Project media,
   or the jobs pop-up's link), closed like a bin tab. It lists the open project's files:
   its library's, and those it uses where they lie.
3. **Projects and libraries** is a window of its own (File ▸ Projects and libraries…), never
   over the bins, laid out by how things belong together: each project, its library's parts,
   the media it uses where it lies, and the other projects it shares media with; libraries no
   project uses in a group of their own.

## Why

The window this replaces put projects, every library on every drive, their files, the ingest
jobs, transcription and faces in one tool over the bins, with two tabs. A drop on a bin brought
it forward, so the bin a file was going into was hidden while it went in. Libraries were listed
by the drive they are on, the open project's in bold among them, so how a library belongs to a
project, and a project to another through media they share, had to be pieced together. What is
used while editing (files coming in, this project's media) and what is done rarely (opening
another project, tidying libraries) were in the same place, and the rare work took the room.

## Files coming in

A file given to a bin is listed in it at once, before it is media: its name, dimmed, a dashed
color chip, and a thin bar under the name for how far its job has got, with the job's state at
the right ("reading 12%", "waiting", "cut at once · copying 40%"). The engine says which bin each
ingest job's clip goes into (`IngestJob.bin`, in the status it streams), so a bin shows the jobs
whose bin it is and works nothing out; any client can do the same. When the job is done the row becomes the clip, in the same place.
A job cut at once is an ordinary clip from the start, used as any other; its bar stays until its
copy is in. A failed job's row stays, in the warning color, with Try again (`RetryIngest`) and Remove
(`ClearIngested` naming the job) on its right-click.

The jobs pop-up opens from the status bar's indicator, above it, and goes when clicked away from.
It lists what is running in groups (ingest, transcription, faces, proxies, renders; a group only
while something in it is running or failed), each job with its bar and state, and has Pause,
Cancel and Fast-track: I'm not editing for ingest, each the one command it was (`PauseIngest`,
`CancelIngest`, `FastTrackIngest`). The groups and their states are status as it streams: the
pop-up only shows it. Its link, Show
project media, opens the Project media tab.

## Project media

The open project's files: what each is, its length, when it
was added, where it is used, its transcript and faces, sorted by any column. It is this project's
only: the parts of its library and the files it uses where they lie, never another project's
library. It is a tab in the bin row, so it sits where bins are and is dragged from as a bin is
(onto a bin, a monitor or the timeline), and it cannot be edited: files are not put in it or
taken out of it by hand. It is shown only when asked for and closed with its ×, as any bin tab.

What it lists is one query, `GetProjectMedia`: the open project's files with each one's kind,
length, when added, where used, transcript and faces, and the summary its top line shows, all
worked out in the engine (which already has the catalogs and the project's use of each file).
The tab shows the answer and sorts it; it joins nothing. A script asks the same query for a
project's media.

Under that line, a band with a row for each kind of work the files may still want
(transcripts, faces, proxies, waveforms): how many are done and how many are left, counted in
the engine (the summary's `work`), and a button for the rest, each one command:
Transcribe and FindFaces naming no media, MakeProxies with `project` and `missing`
(the open project's picture files, as this tab lists them) and MakeWaveforms with
`project` (waveforms are made at ingest; this makes those of files that came in without). While work goes, its row says how far (the jobs pop-up's line). With
thousands of files a right-click alone hides these: the band says what is left before
anyone asks. Show (All, Not transcribed, No faces, No proxies, Missing, Not used) narrows
the list by what the engine says of each file, and clicking a row's count shows those files.

Its line at the top says where the library is kept: each part, on its drive, with its size; and
the places it uses files where they lie, with how many; then the last file check. A notice over
the files says when files were put in the library's folder by hand (Take them in…) and when the
library plays files where they lie (Bring into the library…), each from the engine's own dry run.
A file's commands (make clips, transcribe, find speakers or faces, delete a transcript, move to
another library, move to the Trash) and the library's (transcribe or find faces in all not done,
check files, take in, bring in) are on its right-click; Show other projects, Read again, Gather
and Rename its folders to match are on its ⋯. Enter or a double-click makes clips of the chosen
in the bin used last, and Delete moves them to the Trash. Library commands act on the open
project's own library, with or without the tab open, and "not done" is the engine's to find:
Transcribe and FindFaces naming no media take the open project's files without one.

## Projects and libraries

A window of its own, opened from File ▸ Projects and libraries… (Ctrl+O), and at start-up when no
project was open last time. It is laid out by relationship, not by drive:

- Each project is a row (name, sequences, bins, files, when it changed; the open one marked),
  grouped by project folder. Opened, it shows its library's parts, the media it uses where it
  lies, and the projects it shares media with (from the libraries' `used_by`).
- Libraries no project uses are grouped at the bottom, each with Adopt into the open project,
  Rename its folders to match and Delete with its media. `DeleteLibrary` refuses any library
  that is not among them, by the same rule, so the window never offers a delete the engine
  turns down.

What the window shows is one query, `GetProjectsAndLibraries`: the projects by folder, each
with its library's parts, the places it uses files where they lie and the projects it shares
media with (worked out in the engine from the catalogs and each project's summary, as
`GetLibraries` with uses already reads them), and the libraries no project uses. The window
shows that answer; whether a project shares media with another is the engine's to say, not the
window's to piece together from lists. A project's own library is the one the engine ingests
into for it: the open project's as it is set, another's the library made for it with the most
files. A library made for a project that is not its own is listed under what the project uses,
when it uses a file of it, or among the libraries no project uses.

A project closed, or another opened over it, lets go of every file the engine opened for it:
its media with their waveform peaks and sidecars, its libraries' catalogs and its renders. Its
library and media folders can then be renamed or moved, which Windows refuses while a file in
them is open. Work already handed off keeps its files until it ends: a render queued for the
project, and a library's own work, the proxies being made, which goes on after the project is
closed. So on Windows a library's folder can't be renamed or moved while its proxies are being
made.

Open is its one main button. Its other commands (New, Duplicate, Rename, Copy with or without
media, Bring back, Move to Trash, Delete with media) are where they were, on a project's
right-click and its ⋯, and File ▸ Open recent opens a recent project without it.

## The engine line

Every action of these places is one engine command or query, or the interface's own because it
changes only what is shown (opening the pop-up, the tab or the window; sorting; folding a
project's row). Each is in `python/engine_line.py` when it is made. New in the engine:
`IngestJob.bin`, `ClearIngested` naming jobs, `GetProjectMedia` and `GetProjectsAndLibraries`. Whether
the window opens at start-up is the shell's (layout), from the engine's own record of the last
project.

## Not built

Dragging from the Project media tab into the timeline or a monitor: it drags onto bins.
