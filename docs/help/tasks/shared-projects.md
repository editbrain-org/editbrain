# Shared projects: media, clips and projects

How editbrain keeps your media, clips, sequences and projects, how they hang together, and how it all works on a NAS or other shared storage with several people or machines at once.

## How it fits together

- **Media** is a file in the project's **library**: editbrain's own copy of a camera file (made at ingest, in the project's format), or the original itself when editbrain plays it as it is. Your camera originals are never changed or deleted.
- A **clip** is your handle on media. It lives in one bin and plays its media by an id, never by a path, so a drive mounted somewhere else, or a library on another machine, is found again by itself.
- A **sequence** is a cut. It plays pieces of clips, and keeps its own note of what each piece plays, so it plays without opening its bins.
- A **project** is its file (`MyFilm.ebp`) and the folder beside it (`MyFilm Bins`), which holds a file for each bin and each sequence, each person's undo, and who has what open. Keep the two together.

Every edit is written as you make it; there is nothing to forget to save.

## The library

A project has one library. Its files can be spread over several folders, called **parts**, as drives fill or when several machines ingest: `MyFilm_59a60d_edit1`, `MyFilm_59a60d_edit1_part2`, `MyFilm_59a60d_edit2`. Each part is written by one machine (its name is in the folder's name) and read by every machine. Each holds `ABOUT THIS LIBRARY.txt`, which says what it is.

The library's own copies are numbered (`00003_36A-2.mov`). The number is the library's: clips and the Project media tab show the camera file's name (`36A-2`), and hovering a file on the Project media tab shows the library's file.

Projects ▸ Media lists each file with where it is used, across every project editbrain can find:

- **cut into a sequence:** it can't be deleted, and editbrain says which sequences use it;
- **in bins only:** deleting asks first, naming the bins whose clips would go offline;
- **unused:** it can go to the Trash after one question.

Only editbrain's own copies are ever deleted, and they go to the Trash. See [Bringing in media](help:task/ingesting).

## Clips and bins

Every clip and every sequence lives in one bin. Copying a clip into another bin makes a separate clip of the same media; changing one never changes the other.

- **Delete** (in a bin) deletes the chosen clips and sequences, after asking. One that is also in another bin is only taken out of this one. A clip a kept sequence still uses is refused, naming the sequence. Undo brings them back.
- **Take out of the bin** (right-click) takes them out of this bin only. Anything in no bin is still in the project, out of sight, and still keeps its media from the Trash, so prefer Delete.

## Working together

Anyone may open a project, on any number of machines at once. Each bin and each sequence is changed only by whoever holds it:

- **Green** is yours; **red** is someone else's (hover for who, on which machine, since when).
- **Opening a bin holds it.** A bin someone else has opens read-only, with **Ask … for it**. You can play, mark and cut from its clips.
- **A sequence is held while it's in the record monitor.** One someone else has opens in the source monitor, to cut from; **Duplicate into a bin of mine…** gives you your own copy.
- Everyone sees each other's changes about every half second while stopped, never while playing.
- **Two machines can ingest at once:** each fills its own part of the library. A file already brought in on the other machine is found, and you're asked whether to use it.
- **A crashed machine's** locks free after 2 minutes (Take over…, or People… on the project's right-click). Idle machines give their locks up after 30 minutes (Settings ▸ Project).
- **Undo** takes back only your own steps, and skips one tied to something someone else holds, saying so.

See [Projects and saving](help:task/projects) for People…, asking and idle release.

## On a NAS, a network share or LucidLink

It all works the same; editbrain notices shared storage by itself.

- Nothing on the share is ever a live database: editbrain works on copies on this machine and puts each change back whole, so nobody reads half of one.
- Waveforms, pictures and transcripts are kept on this machine too, so bins open fast over the network (Settings ▸ Media and ingest ▸ Local cache size, 20 GB to start).
- Over a slow link, proxies keep playback smooth: Play ▸ Proxies can force a smaller size for this machine or for one media location.
- A library's record of what it holds is changed only by the machine that writes it. A NAS that adjusts a file's time after it is written can't undo that record.

## Don't do by hand

- **Don't move, rename or delete files in a library folder** in a file manager. Use the Project media tab: Move to library… moves files and relinks every project using them.
- **Files put there by hand anyway** are never used unasked: the Project media tab offers **Take them in…**. A file from another library keeps its link to its camera original; any other file is taken as it is, and its link to the original is lost, so ingesting the camera files again is better when you still have them.
- **Don't copy a project's file without its Bins folder.**

## When something looks wrong

- **"Files left waiting to ingest from before":** an ingest stopped part way (editbrain or its engine closed). editbrain asks when it opens: **Carry on**, or **Show them** and cancel what you don't want. They're listed in the jobs (click the right of the status bar, or Window ▸ Jobs) with Carry on beside Pause and Cancel.
- **Move to Trash refuses a file:** something still uses it; the message names the sequences or bins.
- **Transcripts missing:** Settings ▸ Media and ingest ▸ Transcriber says whether the transcriber is set up, with Set it up.

See also [Bringing in media](help:task/ingesting), [Projects and saving](help:task/projects), [Projects and libraries](help:task/projects-and-libraries).
