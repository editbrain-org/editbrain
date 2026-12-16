# Getting started

editbrain is an editor you drive from the keys: you mark, then cut with a key. Everything it does is a command with a name, run alike from a key, a menu, the command palette (Ctrl+K) or a script, so any key can be changed and anything can be automated. Right-click anything for what can be done to it: each entry shows its key, and F1 on one opens its help.

## What is on the screen

- **Bins** (top left): the project's folders and bins. Double-click a bin to open it beside them; a bin holds clips and sequences. This Help is a tab here too.
- **The tool strip** (down the window's left): Projects, the Mixer, Inspector, Undo history, Color, Titler, Markers, Output (Ctrl+M), Transcript, Edit list, Page, Performances, Characters, Tracking and Particles. Click one and it shows over the bins; click it again, or Bins at the top of the strip, and the bins come back. See [Layouts and keys](help:task/layouts-and-keys).
- **The source monitor** (left): the clip you are choosing from.
- **The record monitor** (right): the sequence you are cutting.
- **The timeline** (bottom): the record monitor's sequence, track by track.
- **The monitor buttons** (under the monitors) and **the toolbars** (along the top, and in the timeline's tool row): a button for many commands, each run as its key runs it. See [The monitor buttons](help:panel/buttonbar) and [The Buttons panel](help:panel/buttons).

One monitor is active at a time, its bar lit: the keys that play and mark act on it. Clicking a monitor makes it active; the timeline makes the record monitor active.

## A first cut

1. Open or make a project in the [Projects and libraries window](help:task/projects-and-libraries) (Ctrl+O), or bring an Avid project over with File ▸ Import ▸ Avid project… (see [Converting an Avid project](help:task/avid-conversion)).
2. Bring in media: drop files on a bin, or Bin ▸ Ingest files into the bin…. See [Bringing in media](help:task/ingesting).
3. Double-click a clip: it loads into the source monitor.
4. Play with J, K and L; mark in with I and out with O. See [Playing and marking](help:task/playing-and-marking).
5. Press V to splice it into the sequence, or B to overwrite. See [Cutting](help:task/cutting).
6. Refine the cuts in the timeline. See [Trimming](help:task/trimming).
7. Render it with Ctrl+M. See [Rendering](help:task/rendering).

Every edit is saved as you make it, and Ctrl+Z undoes it.

## Finding your way

- **F1** shows help on what you are at: the button under the pointer if it has some, else the panel you are working in. In a menu or the palette, the command chosen there.
- **Shift+F1** opens these contents; type in the search box to find any page.
- **Ctrl+K** (Help ▸ Find a command…) finds any command by name, with its key. The menu bar has what you would look for there; the rest is on the right-click of what it acts on, with its tool, or in Settings.
- **Ctrl+,** opens Settings: every setting, by area, with Find. Export… and Import… there carry them all to another machine in one file (see [Layouts and keys](help:task/layouts-and-keys)).
- **Escape** here goes back to where you were.

Every key is on [Keys and mouse](help:keys), and each panel's page lists its keys as your keymap has them.

## When something goes wrong

While anything works in the background (ingest, transcription, faces being found, renders, proxies, bins being read, an Avid project being converted, a setup, a shot being made), the right of the status bar says so with a turning spinner and one short line, such as "Ingesting 37 of 124 · Transcribing 12"; hold the mouse over it for every job, click it for the jobs: a list above it of what is going on, with Pause, Cancel and Fast-track for ingest, and Show project media (also Window ▸ Jobs). A job that fails stays there ("1 failed") until you click it.

When editbrain can't answer for a second (opening a big project, a long piece of work), a small card with a turning brain shows over the window saying what it is doing, such as "Opening Reel 1…", else "Working…", and goes as soon as it answers. After opening a project it keeps saying Opening until editbrain has been free for a few seconds.

If editbrain hits an error it didn't expect, a notice in the bottom right of the window says what it was and where it happened. It stays until you choose Dismiss; the same error again counts up rather than stacking notices. Every such error is written, with the full detail, to the shell's log, shell.log, beside the engine's (in ~/.local/state/editbrain; on Windows, %LOCALAPPDATA%\editbrain), along with every message the status bar showed. Open the log from the notice or from Help ▸ Open the shell log; it is what to send with a bug report.

When something goes wrong that editbrain doesn't notice itself (a button that does nothing, a picture that is wrong), write it down as it happens with Help ▸ Note a bug… (F12): type what you did, what you expected and what happened, and choose Save note. The note is kept in a folder of its own under bugs/ beside the logs, with a picture of the window as it was (taken before the box showed), the last commands run and edits made (by the names Undo shows), what was chosen, which interface was in use (Classic, Modern, Workspace or Flow), the project's version, what the machine is (its model, processor, memory, graphics card and screens), and the ends of both logs, so you can carry on testing and hand the notes over together. Help ▸ Open the bug notes folder shows them. Nothing leaves your machine. A note stays on this machine until you send it: **Save and send…** in that box, or Help ▸ Send a bug note… later, shows it as it would go, with the project's and the clips' names and every folder taken out, to read and change first. **Send to editbrain** needs no account; **Open a GitHub issue** is for those who have one. The picture goes only if you switch **Send the picture too** on.

The shell also watches itself. When it is kept busy for ten seconds or more (more than 60% of its time; playing a long sequence is about a quarter), a line in shell.log says so, and what took the time over the next five seconds is written to shell-profile.txt beside it. Pictures that stall, a playhead that moves while the picture doesn't, and bin frames gone black can all come from a busy shell, and those two files show why. A moment when it didn't answer for over half a second is written down too, with what it was waiting on.

Each time the shell keeps you waiting (the busy notice, or a request to the engine that took a tenth of a second or more) is also written to waits.log beside shell.log, with what it was waiting on and where in the shell it asked. Help ▸ Show the slowest waits ranks them, the worst first: how many times each wait came, how long it typically took, and how often it was long enough for the busy notice. That list is what to send when editbrain feels slow.

After an update, editbrain shows what changed since the version you had, once; Help ▸ What's changed… shows it at any time.

As it starts, editbrain asks editbrain.org whether a newer version is out, and tells you only when one is: the first time with its release page to open, after that in the status bar. It sends nothing about your machine and installs nothing. To turn this off, open Settings ▸ General and switch off Check for updates at start. To ask at any time, choose Help ▸ Check for updates….
