# Projects and saving

A project is its file and the folder beside it (`MyFilm Bins`) holding its bins, clips, sequences and every edit. Each edit is written as you make it, so there is nothing to lose; Ctrl+S (Save now) also folds the file and makes sure it is on the drive.

A project's name can't hold `/ \ : * ? " < > |`, start with a dot, end with a space or dot, or be a name Windows keeps (CON, NUL, COM1 and the like): other systems and shared drives refuse them. The name box says so as you type. The same goes for a render's file name, and names editbrain makes itself (a render named after its sequence, an ingested copy) have each such character made a `-`.

## The Projects and libraries window

File ▸ Projects and libraries… (Ctrl+O) opens it, a window of its own. It lists the projects in this machine's project folders and those opened lately from elsewhere, the open one in bold, each with its library and the projects it shares media with, and the libraries no project uses: see [Projects and libraries](help:task/projects-and-libraries).

**At start**, a small card with a turning brain says what editbrain is doing (Starting…, Opening your project…), and the editor's windows come up once the project is open, already drawn. It opens the last project again while **Settings ▸ General ▸ Open the last project at start** is ticked. Untick it and editbrain first shows a list of your projects to choose from, before the editor comes up: the recent ones first, then the rest in your project folders, each with its folder and when it was last saved. The same list shows the first time, or when the last project is gone or won't open (it says why). **Open** (or double-click, or Enter), **New project…**, **Open another…** for a project file anywhere, or **Not now** to start with no project and the Projects and libraries window showing. If you close a project later, the same list shows over the editor, which works behind it; it goes by itself once a project opens.

| Key | |
| --- | --- |
| Enter | Open the chosen project |
| Ctrl+N | A new project |
| F2 | Rename it |
| Ctrl+D | Duplicate it |
| Ctrl+Shift+S | Save the open project as a copy, and carry on in the copy |
| Delete | Move it to the Trash (its media stays) |
| Shift+Delete | Delete it with its media |

## Working together

Anyone may open a project, on any number of machines at once. A project is kept beside its file in a folder (`MyFilm Bins`): a file for each bin and each sequence, and a history for each person. Each bin and sequence is changed only by whoever holds it; everyone else sees what they change, about every half second while stopped.

Two colors mean one thing each, everywhere:

- **Green: it's yours.** You hold it, and you can change it.
- **Red: someone else's.** Hover to see who, on which machine, and since when.
- No color: nobody has it.

They show on the bins tree (a band, and "You" or a padlock and a name), a bin's tab along its top edge, a sequence's name and frame in its bin (and the Held by column), and in People….

- **Opening a bin holds it**, and closing it lets go. Changing something nobody holds takes it too.
- **A bin someone else has** opens read-only, with a banner saying who has it and **Ask … for it**. You can play, mark and cut from its clips; changes are grayed in the menus, naming them. When they close it, the banner says so, with **Open for editing**.
- **A sequence is held while it's in the record monitor.** One someone else has opens in the source monitor instead, so you can play it, mark it and cut from it into your own sequence, never into it. Right-click it for **Duplicate into a bin of mine…**: a copy that's yours (green), in a bin you hold or a new one, a new version in the same family, so Compare can show yours against theirs.
- **Ask for it.** They see "Jo would like Reels" with **Give it** and **Keep it**. If they don't answer in 3 minutes and their machine has been idle for 1, it comes to you by itself.
- **Idle release.** When nobody has touched editbrain on a machine for a while, it lets go of what it holds; its bins stay open there, and its next change takes each back if it's still free. Settings ▸ Project: on or off, and after how long (30 minutes to start). It's a project setting, the same for everyone working in it: for now anyone may change it, and everyone is told who did.
- **A machine that crashed.** Its locks go stale after 2 minutes with no heartbeat. Then the bin or sequence offers **Take over…** (editbrain asks first), or free all it held from People…. On this machine, a lock left by an editbrain that has stopped is freed by itself.
- **Undo** takes back only your own steps, and only while you hold what each one changed. When your last step changed something someone else has now, undo skips it and takes back the one before, as long as that one touched none of what the skipped steps did (the status line says what it skipped, and who has it). Redo brings back what it took. When every step it could reach is tied to what they have, it says who has it.

**On a NAS, a network share or LucidLink** it all works the same. editbrain notices shared storage by itself, works on copies on this machine, and puts each change back whole, so nobody ever reads half of one. Waveforms, thumbnails and transcripts read from there are kept on this machine too, up to Settings ▸ Media and ingest ▸ Local cache size (20 GB to start).

The Projects and libraries window shows a project someone else has open as "Sam has it open". Right-click a project for **People…**: who has worked on it, who is working in it now and what each holds. From there you can free what a machine that has stopped left held, or take someone off the list.

An older project (one file) is split into its bins and sequences the first time it opens; the file as it was is kept beside it as `MyFilm (before bins).ebp`. That copy is a backup: the Projects and libraries window lists it dimmed, saying "a backup: opens as a copy", and it is never opened itself. Open it and you're asked for a name; it is copied as a project of its own under that name ("MyFilm (restored)" to start), and that copy opens. A clip that was in two bins is copied into the second, and anything in no bin goes into a bin named Unbinned.

**A big project opens fast** because editbrain reads a bin only when it is opened. Lists of the whole project (every clip, the Page's script, marked words) come from the project's index of its bins, with no bin read. Only work that changes clips across the project, such as moving media to another library, taking media in, or relinking media moved while the project was closed, reads the rest in the background. A small dial at the foot of the tool strip, down the window's left, fills as it goes, and its tip names the work and how many bins are read (the same dial shows proxies being made). While a monitor plays, it waits (the dial goes gray with a pause mark), so playback is never touched. The work finishes once every bin is in.

**Opening a big project** can keep editbrain busy for some seconds after it opens, while the engine checks its renders and transcripts. While it can't answer for a moment, a small card with a turning brain says what it is doing ("Opening Reel 1…", else "Working…") and goes once it answers; after an open it keeps saying Opening until editbrain has settled.

An Avid project becomes an editbrain project with File ▸ Import ▸ Avid project…: see [Converting an Avid project](help:task/avid-conversion).

Who you are is Settings ▸ General ▸ Your name: at first your full name as this computer has it.

## Taking a project to another drive

A project's own folders are not always the whole of it: a library can use media where it lies, on a share or another drive (a converted Avid project does). The Projects and libraries window says so under the project, as **Uses where it lies**. Copied by hand, such a project arrives with those clips offline. To take it elsewhere, open it and use **Copy with media…** (its right-click in the Projects and libraries window, or File ▸ Copy project ▸ With its media…).

It asks for the folder on the drive it goes to, and which the copy is:

- **A travel project** goes out and comes back. Away, a sequence is given its next version's name the first time it is changed (Reel 5 v12 becomes Reel 5 v13), so what was left at home is never written over. The sequence as it was is kept beside it in its bin under its old name, shown in the note color in the bin's Color column and around its frame; it is what is at home, so it is not brought back unless you change it. Undoing that first change gives the sequence its own name back and takes the kept one away. A sequence made away keeps the name you give it.
- **A replacement project** moves there for good: the copy is the project from then on, and behaves as any other.

With media it also asks how much of it:

- **All of it**: every clip in its libraries, whole.
- **Only what the sequences use**: of each clip a sequence plays, the part played goes, with **handles** more each side (frames; 24 unless you say). A clip no sequence plays is left out and is offline in the copy. The picture is copied as it is and the sound cut to the sample, and each piece is checked against the clip it came from. In the copy the piece stands for the whole clip: every cut plays as it did, and a trim past the handles finds nothing there. Stills and clips used nearly whole go whole; a clip with its own transparency is cut like any other, its transparency with it. Proxies made already go for the parts that go; a clip left out leaves its proxies behind. On a big project the window first reads the project's bins, and says so, before it shows what would go.

A travel copy leaves the timeline renders behind unless **Take the timeline renders too** is on (the window says how much they are); taken along, they play there as they do at home. A replacement always takes them.

Before anything is copied it says what the copy takes: how many files, their size, the room on the drive, about how long (from a short copy timed between the two), and any files that are not connected now, which are left out. Each file is checked against its source, and nothing at the source is changed. It runs in the background, the activity indicator saying how far; stopped or cut short, the same copy asked for again carries on.

**Taking the same copy out again.** Choose the folder that already holds the travel copy and the window says so, with when it was made, and its button reads **Update the copy**. Updating replaces the project and bins there with the project as it is now (the ones there go to the trash on that drive) and copies only the media that is new or changed since; what is already there is kept as it is, and nothing on the drive is removed. The library's ABOUT THIS LIBRARY.txt goes with every copy and is not counted among the files. A copy with work that was never brought back is not updated: the window says what there is, and Bring project back… brings it first. With only what the sequences use, pieces are cut for what the cut uses now; pieces no longer needed stay on the drive.

The copy is the same project and the same media, not duplicates. On the machine it is opened on, add the drive as a media location (Settings ▸ Media and ingest ▸ Media locations) and every cut finds its media there. Back home with the drive connected, the media at home is used again by itself: nothing is relinked. A file that is not at home just then (its own drive away) plays from the copy meanwhile.

A project copied or moved by hand to another drive or share, with its library's folder beside it as editbrain made it, plays from the library beside it when opened, even while the old place can still be reached. Removing a media location (Settings ▸ Media and ingest ▸ Media locations) makes editbrain look for the libraries it held in the locations left: remove the old place's location to stop using it.

**Copy without media…** copies the project and its bins alone, small enough to send. Opened where its media already is, every clip finds it.

**Settings ▸ Project ▸ Version up a sequence when it is first changed** turns the same protection on or off for any project.

## Bringing a travel project back

Back home, open the project the copy was made from and use **Bring back…** (its right-click in the Projects and libraries window, or File ▸ Copy project ▸ Bring a travel copy back…). Choose the travel copy's project file on the drive that went away. The window reads it and says what would come before anything changes:

- Each sequence changed away comes as a new version beside the one here, in the same bin. The one here is not changed.
- Sequences, bins and clips made away come as they are.
- A clip renamed, marked or set away is changed here the same way. If it was changed here too, the travel copy's change is taken, and the window names it.
- What was put in a bin away is put in it here, and what was moved to another bin is moved.

Nothing here is removed or replaced, and it is one undo step. The travel copy is only read, so it can be brought back again later: only what is new since comes.

**The bins that traveled** are marked: every bin something came back into has a dot on its icon in the bin list, and its tip says when and from which copy. Right-click the bin list ▸ Clear the brought-back marks takes the dots off.

Media ingested away is in a part of the library of its own, on the travel drive, and so are timeline renders made away (in a project with a library of its own): the window says where, and how much the renders are. With that drive connected the window offers to move them home too (**Move the media ingested away home too**, named for what there is), on unless switched off, with the media location it goes to (where ingest would put media now, unless another is chosen), its size, the room there and how long it should take. A place without the room says so and the move is switched off until another is chosen. The move starts once the project is brought back and runs in the background: each file is checked as it is copied, the activity indicator says how far it is, and the status bar says when it is home. If the travel drive is unplugged meanwhile the move waits and carries on when the drive is back. What is on the travel drive is left there. Switched off, the media plays from the travel drive while that is connected, and can be moved later with the Media tool (File ▸ Media tool…).

A project with no library of its own (its media all in other libraries) keeps its timeline renders in a folder beside its project file, and so does its travel copy. The window says how much was rendered away and offers **Copy the renders made away home too**, on unless switched off: they are copied into the folder beside the project here, in the background, each file checked, those on the travel drive left there. With nothing else to bring, Bring back brings the renders alone. Switched off, what was rendered away is rendered again here.

Only a travel project can be brought back. A replacement keeps no record of how it left.

## Deleting a project with its media

Shift+Delete (or Delete with media…) shows what goes and what stays before anything happens:

- The project file goes, with the copies ingest made of its media.
- Originals used in place stay, and so does every copy's camera original.
- Files other projects use stay unless you tick them.
- Rendered files stay unless you untick "Keep the rendered files".

You type the project's name to go ahead. Everything goes to the Trash (on a Mac Finder's Trash, where Put Back brings it back; on Windows the Recycle Bin), the project file last, with a list of every file moved.

See also [Shared projects: media, clips and projects](help:task/shared-projects), [Bringing in media](help:task/ingesting), [Projects and libraries](help:task/projects-and-libraries).
