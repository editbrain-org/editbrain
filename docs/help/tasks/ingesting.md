# Bringing in media

Ingest brings files into the project's library. A file editbrain can play as it is (DNxHR, ProRes 422, ProRes 4444 without alpha and CineForm in QuickTime, Avid's DNx and sound in MXF, and most sound) needs nothing encoded. Ingest asks what to do with such files: **Use where they are** (the library points at the originals and nothing is copied) or **Copy as they are** (each goes into the library unchanged, for footage on a card or a drive that will go away). Once this machine has been measured (Settings ▸ System analytics ▸ Measure this machine), the question also says what the machine does with that footage: how many layers of it play in real time, or that it will be cut through proxies. Settings ▸ Media and ingest ▸ Files that can be cut as they are answers once and for all. Files outside every media location are only ever copied: used where they are, the project would lose them when their drive moves. A ProRes file whose sound isn't in the house format gets a copy in the library with its picture left as it is and only its sound made again. Anything else is copied into the library as DNxHR first, and the original is left where it was. Waveforms and pictures for the bins are made as it goes, and what each picture was recorded as is kept: its color tags, and a camera's log (see [Color](help:task/colour)).

## Long-GOP files

Phones, action cameras and mirrorless cameras mostly record long-GOP files (H.264, HEVC and the like): most of their frames are kept as changes from others, so they cost more to play and scrub than the library's copies. Ingest copies each as DNxHR before it can be cut. With Settings ▸ Media and ingest ▸ Cut long-GOP files while they are copied turned on, each goes into its bin at once instead: its pictures are read from the original by the long-GOP helper, a small program that comes with editbrain, while its copy is made, and it plays from the copy once that is in. Its row at the foot of the bin carries on until the copy is done. Until then it plays as smoothly as the machine can decode the original, and its proxies wait for the copy. Files that are turned, interlaced or resized as they come in are still copied first. So are files whose pixels are not square (footage shot through an anamorphic lens, and thin-raster HD), which are scaled as they are copied. When files are copied first with the setting on, the line that says the ingest has started says so and why, and each file's job keeps the reason in its note. The setting's line says whether the helper is running, and why not when it can't.

## What is outside the library

Files used where they are stay where they are: the library's folder does not hold them, so a copy of that folder is not the whole library. Wherever a library is managed, editbrain says so. The [Project media](help:panel/project_media) tab shows a notice above the files with how many there are and the folders they are in, the Projects and libraries window says it under the project, the media tool says the same beside a library and in its plan for a move, deleting a library says the originals stay, and the ABOUT THIS LIBRARY.txt file in the library's folder lists the folders. **File ▸ Media tool…** opens the media tool, where every library's media can be seen and moved between drives and libraries.

**Bring into the library…** on that notice (or the Project media tab's right-click) copies those files into the library as they are. Nothing is encoded again, each copy takes its original's place so every clip plays on, and the originals are left alone.

## Ways in

- Drop files or folders from the desktop onto a bin: each becomes a clip there once it is ready.
- In a bin, Ingest files into the bin (the Bin menu, the top toolbar's button, or the palette), or Ctrl+V there with files copied in the file manager. Each file becomes a clip in the bin once it is in. **File ▸ Import** ingests into the bin used last. If you quit while some are still coming in, the engine finishes them and puts their clips in the bin itself, so they are there when you open editbrain again.

Files coming in show at the foot of their bin, a row each with how far it has got; the bins stay in view. A row that didn't come in stays, saying why, until you remove it; right-click a row to cancel it, try it again or remove it. The activity indicator at the right of the status bar says what is going on; click it for the **jobs** pop-up: every job by kind, with Pause, Cancel and Fast-track for ingest.

A file the library has already asks first: use the one there, or ingest it again, replacing it. Ingested again, it keeps its place: every clip and sequence using it plays the new file, its waveform and pictures made again, and the old copy goes. If ingesting again fails or is canceled, the one there stays.

A project's media goes into its own library, made the first time in a media location (asked which if there are several). On a machine with no media location yet, the first ingest offers to make one: a folder named editbrain media on the machine's largest drive of its own (network drives, LucidLink filespaces and drives nearly full are passed over). Take it, or choose another folder; a fast drive with room for your footage is best. It is asked once. If a project uses files from another library (left there by an earlier ingest), choose ⋯ ▸ Gather this project's media into its library on the Project media tab: each is played from the same file in the project's own library, ingested into it first if it is not there. The other library is left as it is: once nothing uses its files, the Projects and libraries window lists it under Libraries no project uses, where Delete… takes it away.

In the jobs pop-up, Pause holds ingest once the files ingesting finish, until Resume; making proxies goes on meanwhile. Bringing files in while it is paused asks whether to resume. Cancel stops every job not finished (a file's own row in its bin cancels that one): those waiting leave the queue, one running stops part way, nothing kept of it. A job canceled whose file is in the library already says so, and as which clip ("canceled: already in the library as 36B-2").

A file whose ingest failed or was canceled is tried again when you ingest it again. Or right-click its row in the bin and choose **Try again**.

## Fast-track ingest

When you aren't going to edit for a while (a whole shoot coming in, say), turn on **Fast-track: I'm not editing** in the jobs pop-up. Ingest is usually gentle, staying out of editing's way. Fast-tracked, it goes as fast as the machine can:

- camera files are decoded on the graphics card (an NVIDIA card through FFmpeg; if that fails for a file, it is decoded on the processor);
- the transcodes run at normal priority, and more of them at once while the processor has cores to spare;
- transcription, proxies and pictures for the bins wait until the transcodes are done, then carry on (transcription on the graphics card, as always).

Meanwhile playback and the timeline wait, as they do while a shot is made on this machine: a bar across the top says why, the monitors and the timeline are grayed, and playing or editing is refused, saying so. **Back to editing** on the bar (or the pop-up's switch) turns it off; it also goes off by itself once the ingest is done. Either way everything is back to normal. A file already ingesting when you turn it on or off carries on as it started. The engine keeps the setting, so it lasts if editbrain's window is closed and opened again while the engine runs. Turned on with nothing to ingest, nothing waits: a batch to transcribe or find speakers for runs at once, taking more files' sound at a time, and it goes off by itself once that batch is done.

## Stills

Pictures come in as files do: PNG, JPEG, TIFF, BMP, WebP, EXR, DPX and TGA, dropped on a bin or ingested. (Dropped on a clip's frame, a picture is kept with that clip as a reference instead.) Each becomes a clip as long as Settings ▸ Editing ▸ Still length says (5 seconds unless set) when it comes in. Cut in, a still runs as long as you trim it, and it has room for a transition either side. Only its one frame is kept on disk.

A picture with transparency (a PNG logo, say) keeps it, as a shot with alpha does. A picture of odd width or height loses its last column or row of pixels.

## Where media lives

Libraries are kept in media locations, folders on this machine's drives. A project finds its media by library, not by path, so it relinks by itself when a drive is mounted elsewhere.

Media used where it lies, outside every library (camera or Avid files on a shared drive), is kept by the name of its drive or share and the path inside it, never by one machine's whole path. editbrain makes a media location for that drive or folder by itself, and never ingests into it. On a network share, and for Avid media brought in by the converter, the location is also marked **Read-only**: editbrain plays the media from there and never writes anything inside it. Another machine that mounts the same share, at whatever folder, finds it by its name. If it cannot, a notice at the right of the menu bar says which media is not found, and **Say where…** (Clip ▸ Media ▸ Say where media is…) asks for that share's folder, once.

Any media location can be ticked Read-only in Settings ▸ Media and ingest ▸ Media locations: ingest never fills it, and no library, project, render or export is written inside it. A location you add on a network share starts ticked, unless a library is already kept there: untick it for a share your libraries go on. What a read-only location holds is read once and remembered for a day, so a missing file is not looked for through it again each time; a file put there since is found once the day is up, or at once after the media locations are saved again (Settings ▸ Media and ingest ▸ Media locations).

A file that is nowhere its folders say is looked for by name in the media locations; on a network drive that takes a while, and the clip shows offline until it is found.

A project has one library, which can be in several parts on different drives. Settings ▸ Media and ingest ▸ Where ingest puts media is the storage table: the media locations in the order ingest fills them, each keeping some gigabytes free on its drive (20 unless set). When the drive in use has no room left, ingest makes a new part of the library on the next one and carries on there; a file that would go past what is kept free is not started, and moves to the next part by itself. When no drive in the table has room, ingest says so before starting.

Each part is a folder named after the project, the library's id and this machine: MyFilm_59a60d_edit1, then MyFilm_59a60d_edit1_part2 and on. This machine's name is a setting beside the storage table. Each part holds ABOUT THIS LIBRARY.txt, which editbrain writes: what the folder is, its other parts, and the projects using it. Don't move or rename files in a library by hand; use the Project media tab.

The Project media tab lists the open project's files from every part of its library, its head naming each part with how much it holds; the Projects and libraries window shows each project's library with its parts.

## A library whose project is gone

A project moved to the Trash with Delete (not Shift+Delete) leaves its library behind, and so does a project file lost outside editbrain; a drive brought from another machine can hold a library with no project here. The Projects and libraries window lists it under **Libraries no project uses**, naming the project it was made for. editbrain finds the projects in the project folders and those opened lately, so a project on a drive not plugged in counts as not found.

Its files still play, and any project can make clips of them. Right-click it for:

- **Adopt into** the open project: the open project ingests into it from now on. The project's own library stays as it was, and the media in it plays from there as before. Refused while another project that is found has it as its own.
- **Rename its folders to match…**: each part's folder named as parts are named now, `<project>_<id>_<machine>`, then `_part2` and on. Use it after renaming a project, or for a library from before. It shows what it would rename and asks first. Only the parts this machine writes are renamed; another machine's are renamed there. Nothing that uses the library changes, because editbrain finds parts by their id. Refused while anything plays.
- **Delete…**: every part's folder goes to the Trash, with the copies ingest made and their waveforms, proxies, thumbnails and transcripts. Originals used in place stay, and so does every copy's camera original. You type the library's name to go ahead. Refused while any project found uses its files.

## Media editbrain makes

Some clips need no file: the engine draws them. Right-click a bin (or Bin ▸ New) for:

- **Color…:** one color or a gradient, made and changed in the Color box.
- **Bars and tone:** SMPTE color bars at 75% with 1 kHz tone at -20 dBFS on a stereo pair, 60 seconds.
- **Countdown leader:** from 8 to 2, the 2 for one frame with its 2-pop, then black: 8 seconds, ending where the picture starts.
- **Silence:** a stereo pair, 5 seconds.
- **Adjustment layer:** no picture of its own, 10 seconds. Cut in on a track above other pictures, its correction (the Color tab), effects, mask, opacity and blend (the Inspector) are done to everything below it as it is so far: one grade or blur for many shots, trimmed and faded like any item.

Each is made in the bin as one undo step. Bin ▸ New, cut in (for a color, Make + Cut In in the Color box) also cuts one in at the record monitor's playhead, its tracks where the source's are patched; an adjustment layer goes on the first picture track above the patched one with room for it, a new one if none has.

## Transcribing speech

A transcript lets the timeline show what is said under the mouse (word tips), the [Transcript panel](help:panel/transcript) show it as text, and cuts be made by choosing words. Nothing is transcribed unless you ask:

- **When ingesting:** each file is transcribed once it is in. This is on from the start; turn it off in Settings ▸ Media and ingest ▸ **Transcribe when ingesting**.
- **Afterwards:** choose files on the Project media tab and right-click ▸ **Transcribe…** (or **Transcribe all not done** for every file of the project with sound and no transcript), or choose clips in a bin and use Clip ▸ Transcript and faces ▸ Transcribe….

The jobs pop-up (and the activity indicator's tip) follows the whole batch: *Transcription: 37 of 124 · hearing the words 45% · about 12 min left*. It says what the file on now is doing (reading its sound, loading a model, hearing the words, placing the words, finding who speaks), how many failed, and a time left worked out from how long the finished files took, reading their sound included. Until one has finished it says it's working out the time left.

The Project media tab's **Transcript** column says how each file stands: waiting, what it is doing, then its words (and how many you have fixed), or *no speech* for a take with nobody speaking. It runs in the background, one file at a time on the graphics card: about 20 seconds for a 3-minute take. Editing goes on meanwhile. One transcriber takes the whole batch, so its models load once rather than once a file. Each file's sound is taken out ahead of its turn, three files at once, so media on a NAS doesn't keep the graphics card waiting. With **Fast-track: I'm not editing** on and nothing to ingest, it takes out six at once. Finding speakers then takes well under a second a file once its sound is in. Right-click ▸ **Cancel transcribing** stops it; a transcript there was is kept.

A file with a transcript already is asked about first: transcribed again, the new transcript replaces it, and the fixes made to it (words taken out or typed over) are lost. The question says how many.

Right-click ▸ **Delete transcript…** deletes the chosen files' transcripts, after asking (the question names the fixes lost with them). It is refused for a file being transcribed.

The transcriber is set up once: Settings ▸ Media and ingest ▸ Transcriber ▸ **Set it up** installs it (about 6 GB), or **Show the command** to run it yourself. If you ingest with Transcribe when ingesting on and it isn't there, editbrain asks: set it up, show the command, choose where it is installed, or ingest without transcribing. Transcribe… with none found asks for its tools folder (Settings ▸ Media and ingest ▸ Transcription tools).

## Finding faces

Who is in each take can be found from their faces, on this machine, so readings can be told on camera or off ([Performances](help:panel/performances)) and people named once ([the People panel](help:panel/people)).

- **When ingesting:** each file is read once its ingest is done. This is on from the start; turn it off in Settings ▸ Media and ingest ▸ **Find faces when ingesting**.
- **Takes already in:** choose files on the Project media tab and right-click ▸ **Find faces…**, or the Characters panel's **Find faces in every take**.

It reads two frames a second, about an eighth as long as the footage runs, in the background. Set it up once with `scripts/faces_setup.sh`.

## Deleting media

To move files into another library properly, choose them on the Project media tab and right-click ▸ Move to library… (also Clip ▸ Media ▸ Move to another library…). Pick the library, the open project's own listed first. You are shown which projects will be relinked before anything is done. Each file goes into this machine's part of that library under a new media number, with its proxies, waveform, thumbnails and transcript (word fixes and all). Every project found using it is relinked to play it from there: the open one as one undo step, the rest in their files. Then it leaves the old library. A project not found while it moved (on a drive not plugged in, say) is relinked the next time it opens. A file used in place stays where it is; only the library's record of it moves. It is refused while a file is being ingested or transcribed, when it is in a part another machine writes, and while a project using it is open somewhere else (it says where). If files are put in a library's folder by hand anyway (in a file manager), editbrain never plays them from there unasked. The Project media tab says so above the files ("2 files in this library's folder were put there by hand"). Take them in… (also on the tab's right-click) shows what happens to each and asks first. A file from another library editbrain can read comes with its proxies, waveform, thumbnails and transcript. If it was moved rather than copied, every project using it is relinked, and it leaves the library it was in. Any other file is ingested where it is.

Choose files on the Project media tab and press Delete (or right-click ▸ Move to Trash…). Only the copies ingest made can go, and you are asked first. An original used in place is never deleted from here, and a file cut into any project's sequence is refused, saying where: the clip's name, each sequence with the bin it is in, and the project ("36B-2 is cut into the sequence test in the bin Edits, in the project MyFilm"). A file only in bins asks first, naming each clip and the bins whose clips go offline. Everything goes to the Trash; put back, a file is not found again by itself, so ingest it again.

## Camera raw

Blackmagic RAW, RED R3D, ARRIRAW and ProRes RAW files are added like any other footage. Ingest develops each once, to the camera's own log and wide color as it was shot (ProRes RAW to Apple Log in Rec. 2020), and keeps the result in the library as 12-bit CineForm; the clip then plays converted from that log like a log file from the same camera (see [Color](help:task/colour)). The raw file is only read, and stays the clip's source.

editbrain does not include the software that reads these formats: each maker gives its own away, under its own terms, and you install it yourself. Then run `scripts/raw_setup.sh` once (again after installing another):

- **Blackmagic RAW:** the Blackmagic RAW SDK, from Blackmagic's developer page.
- **RED R3D:** REDline for Linux, from RED's downloads.
- **ARRIRAW:** the ARRI Reference Tool, command line (ART CMD), from ARRI's tools page.
- **ProRes RAW:** FFmpeg 8 or newer. If the `ffmpeg` on this machine is older, install a newer one beside it and run `scripts/raw_setup.sh --ffmpeg` with where it is; the rest of editbrain goes on using the machine's own.

A raw file whose tool is not set up is not brought in; its note in the ingest list says which tool it needs. Developing is slower than a transcode: a 6K clip takes a second or so a frame.

What to know: a Blackmagic RAW or ProRes RAW clip's sound comes with it, a RED or ARRI clip's does not yet; a clip shot through an anamorphic lens comes in as recorded, squeezed (the Inspector's Transform widens it); a picture whose width is not a multiple of 16 loses a few columns at its edges.

If developing is too slow, another program can render the raw clips to an intermediate first. From DaVinci Resolve, render Apple ProRes 4444 (or 4444 XQ) in QuickTime with no grade: it is cut where it is at its 12 bits. Resolve tags it Rec. 709, so set the clips' input color to the camera's log in the bin. Its DNxHR HQX 12-bit also comes in (made 12-bit CineForm), and so does its CineForm RGB (made anew, because Resolve writes its levels in video's range). Its DNxHR 444 12-bit is not brought in: the note says to render one of the others.

## Shots with transparency

Footage of 12 bits and more that is not cut as it is becomes CineForm in the library, keeping its 12 bits; to see every level of them, set Settings ▸ Color ▸ Working space to full.

A shot with its own alpha (ProRes 4444 from graphics, QuickTime Animation) keeps it, lossless, in an alpha element beside its DNxHR picture: see [Shots with their own transparency](help:task/alpha).

See also [Shared projects: media, clips and projects](help:task/shared-projects), [Projects and saving](help:task/projects), [Projects and libraries](help:task/projects-and-libraries), [Shots with their own transparency](help:task/alpha).
