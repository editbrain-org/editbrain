# Cutting from the script

The Page shows the script a scene at a time with that scene's takes beside it, each take lined up against the lines from its transcript. You read which takes say which lines and how, choose the readings you want, and splice them into the sequence. This page goes through the job in order; [The Page](help:panel/pages) has every detail.

## Loading the script

1. Open the Page: **Page** on the tool strip, or **Window ▸ Tools ▸ Page**. It opens beside the bins, so both are in sight.
2. Press **Load the script…** (**Load script…** once a script is there) and choose the file, or use **File ▸ Import ▸ Script (PDF, Final Draft, Fountain)…**, or drop the file on the Page. With no script yet, you can also paste its text into the Page and press **Read it**.

The project keeps one script for the whole production. It can be loaded whole, or a file at a time (a scene's pages, a reel): each further file's scenes join the list in the script's order.

## Choosing a scene

Choose the scene in the list at the top, or type into it: its number (36), where it is (KITCHEN) or who is in it. Alt+Down and Alt+Up go to the next scene and the one before. The Page remembers the scene it was on.

## Adding the takes

Takes line up from their transcripts: see Transcribing speech in [Bringing in media](help:task/ingesting). A take not transcribed shows nothing until it is, and is lined up by itself when its transcript is made.

- **Drag clips from a bin onto the Page.** They become the takes of the scene shown. Clips and multicam clips are taken (a multicam clip's words are those of the angle its sound comes from), not sequences or bins.
- **+ Add takes…** over the grid lists the project's transcribed clips that say the scene's lines and aren't its takes yet: tick them and press **Add the ticked**. **N more takes match** says when there are some.

Adding takes is one undo step. The clips stay in their bins.

## Reading the coverage

Beside the page is a grid, each cell level with its line. A setup comes in as one narrow column, however many takes it has: each cell counts the passes of it that say the line. Its heading sits right above the first line the setup says, and stays at the top of the grid once you scroll past it. Right-click the heading ▸ **Expand to its takes** (or double-click it) for a column for each take. The mini map at the grid's right shows which setups say which lines over the whole scene: click in it to go there. A take is split into **passes** wherever it goes back over the page (a reset, a line done again), and a take's cell shows its best reading of the line. The legend under the grid says what the marks mean:

- **Blue:** said as written.
- **Striped blue:** nearly as written (a sentence dropped, a word changed). **Nearly** in the Page's header sets how close that is, 80% of the speech's words to start.
- **Striped amber:** said differently (words changed, added or left out).
- **A dashed box:** skipped.
- **A red ×:** a pass stopped there, and the take restarts.

Each speech of the scene has its number beside it on the page; selections and tips count lines by these numbers. The tip on a cell said otherwise counts how many of the speech's words were as written and says what differs. Double-click a cell to play that take saying that line, marked in the source monitor.

## Opening takes over the page

Expand the take's setup, then click the take's column to open it over the page; Ctrl+click opens another beside it (or closes one already open). The take in the source monitor, when it is one of the scene's, opens by itself.

- Each open take has a **lane** beside the lines: a bar for each pass (p1, p2…) by each line it says, in the same colors. Click a bar to pick that pass: under each line the page shows what the pass said where it differs, with the words it left out struck through and those it changed underlined. Double-click a bar to play that pass saying the line, marked in the source monitor.
- Point at the lane for the take's tip: its picture, name, setup and passes, what each pass covers and its note. Right-click a pass's bar ▸ **Note for pass 1…** to write its note ("good from line 2") in the small field that opens there; Enter keeps it with the scene.
- Right-click a take's column or lane ▸ **Close** closes it; **Close all** closes every one.

## Finding the takes for some lines

Shift+click lines on the page to mark a stretch, then choose **Only setups that cover lines 3–5** in the Page's ⋯ menu (or the page's right-click): the grid narrows to the setups with a pass that says them, and the button over the grid counts the rest (**4 hidden**). Choose it again, or unmark the lines, for all of them.

**Hide without dialogue** in the Page's header does the same by the page being read: a setup none of whose takes says a speech on that page is not shown, and the setups follow the page as you scroll. It is a setting, off until you turn it on.

**Find a setup…** in the ⋯ menu finds one by its name, a take's name or a note, and brings it into sight.

## Making selections and cutting them in

1. Drag down a take's column in the grid (its setup expanded), or down a pass's bar in its lane, from one line to another. Those lines of that take are a selection. With Ctrl, the drag adds another selection; without it, the new one replaces the list.
2. The selections are listed under the grid, numbered, each with its take and pass, its lines, its in to out and its words. Click a word to start the selection there; Shift+click one to end it there.
3. For the selection chosen in the list: **Play in to out**, **Mark in the Source** (the take loaded in the source monitor, marked round it), **Splice in** or **Overwrite** (into the record monitor's sequence at its playhead), and **Remove**.
4. **Play all** plays every selection in order, to preview the cut. **Splice all** lays them all into the record monitor's sequence at its playhead, end to end and in order, as one undo step. Load the sequence in the record monitor first.

Each scene keeps its selections.

## Setups

Takes are grouped by setup from their names: 36A-2 is take 2 of setup 36A. Each setup is a column in the grid, or a column for each take. Right-click a setup's heading or its column:

- **Expand to its takes, Collapse to one column:** a column for each take, or one narrow column that says how many passes say each line. **Expand all setups** and **Collapse all setups** in the Page's ⋯ menu do every setup showing.
- **Hide:** the setup's column goes. The button over the grid says how many are hidden (**3 hidden**); its list shows one again, and **Show all** shows them all.
- **Order:** drag a setup's heading left or right, or choose **Move left** or **Move right**. The scene keeps the order. **Back in setup order** puts them back (1A, 1B … 2A).

## Taking takes off a scene

- **One or a few takes:** open them over the page and press Delete, or right-click a take's column or lane ▸ **Remove … from scene**.
- **A setup:** right-click its heading ▸ **Remove setup …'s takes from scene**, or **Remove one take** for one of them.

Each is one undo step, and the clips stay in their bins. With a selection chosen in the list of selections, Delete takes that selection off the list instead.

## Text, Original and pages

**Text** shows the lines as read, each page a sheet of its own. For a PDF, **Original** shows its own pages as printed: use it to check a line that looks misread. Where a scene runs over more than one page, the list of pages at the top (Page 1, Page 2…) goes to one, and says the page in view as you scroll.

## A new draft, more of the script, or another script

Load the new file the same way as the first. What it holds decides what happens:

- **A file that has every scene the script has** is a new draft: the Page shows the new one.
- **A file with other scenes, or only some of the script's,** is added: its scenes join the list, and a scene of a number already there takes that scene's place.
- **Load a script in place of this one** (the Page's ⋯ menu) makes the file the whole script whatever it holds.

Each scene keeps its takes, since scenes are known by their numbers, and each load is one undo step. Takes are lined up again by themselves when a new draft changes their scene's lines, as they are when their transcripts change; **Line up the takes again** (the ⋯ menu) does the scene shown at any other time.

See also [The Transcript panel](help:panel/transcript), [Multicam](help:task/multicam), [Cutting](help:task/cutting).
