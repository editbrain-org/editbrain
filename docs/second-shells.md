# The second shells: Paper, Flow, Modern and Workspace

The shell has more than one face. Classic is the shell as it has always been. Modern
is Classic's parts arranged around the picture. Paper is the cut as a document. Flow
is clip cards on a canvas, the cut a thread through them. Workspace is Classic in a
lighter frame. All five are one program
over the same engine and the same public API, switched like layouts. Anyone can still
write a wholly separate shell on the API; the faces are not a way around it.

Paper is in the code and switched off: it is not loaded, so it has no entry under Window ▸ Layouts, no panels, commands or help, and a layout kept for it is not used. It stays off until the rest of the program has been tested. `EDITBRAIN_SHOW_FACES=paper` in the environment loads it, as the checks' runners do, so its own check still holds it; `shells.HIDDEN` names the faces left out, and `hidden_faces_check.py` holds that one left out is gone whole.

This page says how one program holds several faces, how the switch works and what it
carries, and what each face is made of. How to use each face goes in the help.

## Ground rules

- **No assumed way of working.** The tools are small and combine in any order. Paper
  is checked against four ways of building a scene: a master shot cut in and then
  overcut; cutting forward (in, out, splice, next); cutting forward with long tails,
  the next clip overwritten over the tail; and anchor first, the climax cut and the
  scene built round it.
- **The editor decides.** Which take plays a line, and what to do when taking words
  out leaves a jump cut, are the editor's calls. A face points things out; it never
  picks a "best" take and never fixes a cut by itself.
- **Through the API only.** No face reaches into the engine another way. What a face
  needs and the API lacks is asked of the engine, and an engine change made for a face
  has to pay off well beyond it.
- **One keymap.** The same keys run the same commands in every face, transport
  included. A face adds keys only for commands of its own.

## One program, several faces

A face is a Python object registered by a package under `editbrain_shell/shells/`
(`shells/modern/`, `shells/paper/`, `shells/flow/`; Classic is `shells/classic.py`):

| Part | What it is |
| --- | --- |
| `name`, `title` | `classic`, `modern`, `paper`, `flow`; the menus' name for it |
| `default()` | Its factory layout: an ordinary layout (`layout.py`) of panels |
| `install(window)`, `remove(window)` | What it adds to the main window beyond panels (Modern's rail and drawers, its Menus button), and takes away again |
| `theme` | Its own changes to the theme's values, laid over the theme chosen in Settings |
| panel kinds | Registered like any other (`registry.panel`), named `paper.cut`, `flow.canvas` and so on |

A face's screen is a layout like any other, so splitting, docking, tabs, pages, saving
and the Settings window work in every face as they do now. What a layout cannot say
(a rail in place of the tool strip, a menu bar behind a button) is the face's
`install` and `remove`. Classic's do nothing: Classic is the shell exactly as it is,
and `--default` always gives Classic's factory layout, so the as-installed interface
is never more than one switch away.

### Where a face is kept

- The layout in use, `shell.layout`, says its face: `"face": "paper"`. A layout with
  no face is Classic's, so every layout kept before faces still opens as it did.
- Named layouts (`shell.layouts`) say their face too. Using a named layout of another
  face switches to that face: switching faces *is* switching layouts.
- `shell.face_layouts` keeps each face's layout as it was last left, so a face comes
  back as it was.

A script switches face as it switches layout: by setting `shell.layout`, or by running
the action `shell.use_face` with the face's name.

### The switch

Window ▸ Layouts lists the faces above the saved layouts, the one in use ticked. The
menu is the only way in: the faces have no keys and no button. `shell.use_face`:

1. Keeps the face being left in `shell.face_layouts`.
2. Takes the new face's layout from there, else its `default()`.
3. Calls the old face's `remove`, applies the layout with `Shell.apply`, then calls
   the new face's `install`.

The main window stays where it is and the size it is. While playing, nothing changes:
the switch waits for play to stop, as a layout change does, with a note saying so.

**Fast because the monitors stay.** Every face's layout names its monitors by the same
panel ids, `source` and `record`, so `Shell.apply` keeps the two monitor widgets and
moves them rather than closing and opening them, and the engine's picture sessions run
on. The same holds for any other panel two faces share (a bin, the Inspector). A check
measures the switch both ways between every pair of faces.

### What a switch carries

| What | How |
| --- | --- |
| The cut and its frame | The engine's: the record monitor's session and position go on |
| The source clip and its marks | The engine's: the source monitor's session goes on, and marks are kept in the project |
| The open bins | The bin panels of the face being left, put beside the new face's Bins panel (a drawer's tabs in Modern, the bin column in Flow and Paper) |
| What is chosen | Each face says what it has chosen as item ids (`Face.chosen`) and is given them after a switch (`Face.give_chosen`): items in the timeline are themselves; a card in Flow is its item; words chosen in Paper will be the items under them on the selected tracks |
| Track selection and patching | Already the sequence's view values (`timeline.track_sets`, `timeline.patch`); Paper's Picture and Sound switches set the same values |

Everything else in a face (Flow's card places, Paper's view on each page, Modern's
pinned tools) is that face's own and comes back as it was left.

### Keys

All the shared commands are the existing actions with their existing keys: marks,
Insert and Overwrite, Extract and Lift, trim mode and its nudges, transport. A face's
panels respond to them as the timeline and monitors do. A face's own commands are its
panels' commands, named with its prefix (`paper.find_readings`, `flow.open_sound`),
each in a menu with its key beside it, and the keymap check refuses a face key that
clashes with a shared one. The faces themselves have no keys by default.

## Modern

Classic's parts, every one kept, arranged around the picture. Its look is round edges:
clips with round ends so the cuts stand out, round tiles, round buttons.

**Reused as they are:** every panel (bins, monitors, timeline, Inspector, Mixer, Color,
Output, Markers, Page, Performances, Characters and the rest), the top, side and
monitor button bars (`buttons.py`: every default button kept), the timeline's source
and record track selectors in their fixed columns, the toolbar band, the command
palette (Ctrl+K), trim mode.

**New, in `shells/modern/`:**

- **The rail.** Down the left in place of the tool strip (or the right: its side is a
  choice). Every tool the tool strip has, with Bins and Find at its top (Find is the Find
  panel, one search over the footage: words said, clips' names, people and shots,
  markers; a result clicked loads into the source monitor marked). A button per
  tool; clicking one slides its panel out over the top in a
  drawer, clicking it again slides it away, one drawer out at a time. A drawer is
  always joined to the rail, as a drawer is to its chest: its edge stays against the
  rail as it opens and closes, and it is drawn out from under the rail, never across
  it. Its outer edge is dragged to make it wider or narrower while it is
  out, and it opens at that width next time, each tool's kept apart
  (`modern.drawer_sizes`). Nothing beneath changes size, so this works while playing
  too. Nothing beneath
  moves or changes size, so a drawer opens while playing. Bins are one of the rail's
  tools and come back with the bins that were open.
- **Drawers on a second screen.** With the rail on the edge next to a second screen, a
  drawer slides onto that screen from that edge, still joined to the rail across the
  screens' meeting edge, its own width, the whole screen, or
  the size that tool had last (a choice, kept per tool). Which screen is beside which is the
  window manager's to say: under Hyprland it comes from Hyprland (XWayland puts a
  screen left of another to its right in X11's places), and the drawer, a window of
  its own there, is placed and slid through Hyprland.
- **Pinning.** A drawer's pin docks its panel into the layout like any panel, where it
  is, and it stays while other drawers come and go: beside the monitors and timeline
  next to the rail, or, out on a second screen, a window of its own on that screen in
  the drawer's place (the layout's windows keep their screen). Unpinned, it goes back
  to the rail.
- **The tabs beside the rail.** The Inspector, Color and Audio as tabs down a bar
  beside the rail, nearer the picture, each sliding out the same way. Every drawer is
  drawn out past both bars, so neither is covered and the tools are all in one place.
- **The top row.** The project, the command palette's field, and in the top right
  corner a **Menus** button: clicked, the menus lie along the top edge in the field's
  place, working as the menu bar does, and go once a command is chosen; **Pin** beside
  it keeps them there. The row keeps its height, so nothing beneath changes size.
- **The buttons, seated.** The top toolbar in a row under the top row; the editing
  buttons (splice, overwrite, lift, extract, add edit, quick transition) in the
  timeline's own tool row, first, with the side toolbar's buttons after them beside the
  timeline's tools. Editing buttons never float, and have no band of their own between
  the monitors and the timeline.
- **Open monitors.** Source and record side by side with no panel frame round them,
  their names on the picture, each monitor's view controls (Org, Auto, Prx, the
  sizes, guides, ⋯) in a quiet row under its picture, and the monitor button bar as a
  capsule under them.
- **Its theme:** larger corner radii, the tiles' colors, and a new size,
  `clip_radius`, for the ends of clips in the timeline (Classic's stays as it is now).

**A new panel in Modern.** Modern needs nothing of its own for a new panel; where it
shows follows from what it is:

- A section added to an existing panel shows wherever that panel does: a Color section
  is in the Color drawer, reached from the rail and from the Color tab down the edge.
- A new panel kind in the tool strip's list (`tool_strip.TOOLS`) gets a rail button and
  a drawer of its own, as every tool does (`RAIL` is Bins and that list), resized and
  pinned like the others. Its command needs an icon (`icons.py`), as a tool strip
  button does.
- A new panel kind not in that list opens the shell's way (`opening` returns None for
  it): a tab in Modern's layout, from Window ▸ Tools or Other panels, with no rail
  button or drawer.

A drawer slides out over the monitors, so a panel that works on the picture (picking a
color or drawing a qualifier's mask on the record monitor) is best kept narrow, pinned
beside the monitors, or opened on the second screen (Settings: the rail's drawers onto
the screen beside it), so it doesn't cover what is picked from.

**To prove first:** the monitors' pictures are windows the engine draws into, so a
drawer sliding over a picture, and a name on a picture, have to be windows of their
own stacked above it. Before the rest of Modern, a drawer is slid over a playing
monitor under XWayland and measured: no stall, no flicker, no frame missed. If that
fails, the answer is settled then, from what the measuring found.

## Workspace

Classic in a lighter frame: the same panels, layout, tool strip, keys and menus, so a
layout moves between the two as it is and nothing is learned again. Only the frame
round the panels changes (`shells/workspace/`, its look `theme.FACE_LOOKS["workspace"]`):

- **Panels are tiles on a dark ground**, with room between them (an 8 px divider in the
  ground's color); every panel's body is one tile color.
- **A panel's tabs are round at both top corners, with no outlines** (`tab_corners` 2,
  `tab_outline` 0). The tab showing is filled with its panel's color, joined to it; the
  others stand on the ground in dim text. The focused panel's tab carries the focus
  color, a blue, along its top, inside its round corners.
- **A window's pages are buttons of their own** (`page_pill` 1), round at both ends,
  the page showing filled with the focus color, on the ground with no line under them:
  each page reads as a workspace, switched with one click.

- **Drop buttons while a panel is dragged** (`drop_guides` 1): a cross of five buttons
  in the middle of the panel under the pointer (its left, right, top or bottom half, or
  among its tabs) and one along each edge of the page (beside the whole page), each a
  small picture of where the panel goes; the one it would land by is lit, and the place
  shows as a rounded card of the drop color (here the focus blue). Dropping anywhere
  else lands as it does in Classic. The buttons are a window of their own over the page
  (`shell.Guides`), as the drop tint is, so they show over the monitors' pictures.

Its `install` and `remove` do nothing: the switch is the theme laid over and taken off
again, with the layout as it is. `workspace_face_check.py` holds it: the switch keeps
the monitors and every panel, the look is laid over, drawn (the ground between two
panels, the page showing filled), the drop buttons shown while dragging and landing
where they show, and taken off again on the way back to Classic, where a drag shows no
buttons and lands as it always has.

## Paper

The cut as a document: a source page and a cut page side by side, a gutter of edit
buttons between them, and a time strip across the foot.

**The source page.** A picture with its marks at the top (the source monitor), with the
clip, its in, out and length beside it. Under it, lines in one of these views:

| View | What it shows | Built on |
| --- | --- | --- |
| Script | The scene's script lined up with its takes, each line with a strip of the takes that say it | The engine's script, takes and passes (`GetScript`, `GetSceneTakes`), through `pages.py` and `page_grid.py` |
| Transcripts | A bin's clips as their words, for footage with no script; words chosen load their clip marked | `words.py`, `wordview.py` |
| Take | One whole take, to lay in or mark | the source clip's words (`wordview.py`) |
| Readings | Every take saying the words chosen in the cut (none chosen: the words between the record marks), grouped by setup, with the Performances panel's filters | the engine's `FindReadings` (`performances.py` asks) |
| Bin | A bin's clips | `GetClips`, `GetThumbnails` |
| Words | Search by what is said, across the project | `SearchWords` |
| Characters | Who is in the shot and how big | `characters.py` |

Marks are made by keys while it plays, frame-accurate, or by choosing words. Clicking a
line's number chooses the words' edges padded as Mark in and out pads them
(`GetWords`). Marks show wherever they fall, silences and looks included.

**The cut page.** The record picture at the top, then the cut as said, in cut order:
each stretch with its picture take and its sound take shown apart, so an overcut
shows. A look or a pause is a stretch too, with its length: a silence of two seconds or
more inside a stretch (before its first word, between two, after its last) is a stretch
of its own, so a stretch's length is the time its words take. Two views: **As said**, and
**Against the script**, where what is not in the cut yet shows hatched in its place
(which lines the cut says is the engine's answer, `GetScriptSaid`).
Any sequence opens here, cut in any face or brought in.

**The gutter.** Picture and Sound switches (the record track selection: an edit is
picture, sound or both), Insert and Overwrite, Take out and Lift: the existing actions
and keys.

**The time strip.** The cut at its true length in super tracks (Picture, Dialogue,
Music: each lane a group of tracks, every edit made to all of them), the playhead and
the record marks. Paper is built once super tracks are. Marking works here, on the cut page, or on the record
picture. A switch turns it into the full timeline (the timeline panel itself), with
waveforms and trims by dragging.

**Taking words out.** Choose words or lines on the cut page; Take out extracts that
range on every track and closes up, Lift leaves a gap. The edit is made as a preview
(`BeginTransaction` with `preview`): the words show struck, the record monitor plays
across the join, and a banner names what the range did to the picture, a jump cut in a
shot that runs on both sides, or a picture cut that moved, worked out by comparing
`GetTimeline` before and with the preview. Keep commits it as one undo step; Drop
aborts it; an edge can be moved and played again first.

**Choosing words.** On the cut page and in the source page's Take and Transcripts a
drag selects as text is selected (`wordview.Selection`): the highlight runs from the
letter the drag began at to the letter under the pointer, spaces included, and what is
chosen is the words it touches, so marks and edits are always of whole words. A click
chooses a word whole.

**Readings.** While it shows, Readings lists the takes saying the words chosen on the
cut page, and says so; it asks the engine for them over the chosen words' stretch
(`FindReadings` with `within_from` and `within_to`), so the record marks are not
moved and nothing is loaded until a reading is chosen. With none chosen it lists the
takes saying the words between the record marks, as the Performances panel does. The
takes are read on a thread. Find readings on chosen words turns the source page to Readings and loads the first. Arrows
move down the list, loading each reading into the source picture marked round its
words. A key tries the reading in the cut, as a preview lined up by its sound the way
the Performances panel lines up a stack, and the record monitor plays it in place. Its
in and out can be moved before keeping it, with the trim mode's nudge keys; moving
them ripples the cut. Enter keeps it as one undo step; Esc goes back to what the cut
had. Picture, Sound or both decides what changes.

**The anchor.** An anchor is a sequence marker, so it moves along as material goes in
before it, and is found again like any marker.

**Where it is.** `shells/paper/`: the face and its layout (`__init__.py`), the cut as
said and the Take out notice's comparison with no Qt in them (`model.py`), the cut page
(`cut_page.py`), the source page and its views (`source_page.py`), the gutter
(`gutter.py`) and the time strip (`strip.py`). The bin column is Flow's, on the right
of the pages, closed until Bins or a tool is chosen on the tool strip (the source page's
Bin view is the bins most work needs). The cut as said is the record sequence
cut at every cut of its lowest picture track and of the sound track its words come from;
a stretch whose two takes differ is an overcut. Take out and Lift are begun as a preview
and the timeline with it is compared with the timeline before at the join. A reading is
tried as a preview, by the engine (`TryReading`): the cut's own stretch taken out of every track not locked, room as
long as the reading opened on each, and the reading overwritten into it on the record
tracks the cut's reading used, lined up by its sound; moving its start or
end sends the command again, which makes it anew, so the cut ripples. Keep commits the preview, Back drops it. While a reading is tried, the cut page reads the
cut from the preview's timeline (`model.words_in`: each piece says its file's words from
where the file's time 0 falls), as GetWords has no preview. Readings are filtered as the
Performances panel filters them (the engine's `FindReadings`, with its saved choices). Group the tracks makes the strip's three super tracks
(the engine's `MakeSuperTrack` with `by_kind`, the sequence's property: one undo step). The Picture and Sound
switches are the record sequence's track selectors (`timeline.tracks_off`).

## Flow

The cut as a thread through cards. For montage, laying out effects, basic editing,
and seeing how footage is used. It opens any existing sequence.

**The side column:** the source picture above the record picture, and what the chosen
card is. Trimming a join turns it into the join's two sides: trim mode, as in Classic,
with the same keys.

**The bin column**, on the right of the canvas: the bin area as Classic has it (the Bins
tree, the open bins beside it, and the tool strip's tools over them), because a sequence
is loaded and clips are brought to the shelf from a bin, and Find in bin needs one. A lit
button on the tool strip clicked again closes the column and the canvas takes its width;
Bins, a tool, or anything that brings a panel in it forward (a key, a menu, Find in bin)
opens it again. Closed or open is kept in the layout. A Flow layout kept from before the
column has it added (`Face.fitted`).

**The timeline** is on a page of its own, so the canvas has the window; Timeline in the
canvas's header puts it under the canvas instead (a layout change, `flow.timeline_under`),
kept with Flow's layout.

**The canvas** (`flow.canvas`, new) holds only the cut and a working set:

- **Cards in the cut,** numbered, joined in cut order by the thread. The thread is
  order, never time, and nothing timed (beats, a music band) is drawn along it. A gap
  in the sequence is an empty card with its length. Cards are all one size, or as wide
  as they are long: a view switch.
- **The working set:** loose cards anywhere, and a shelf along the foot. Nothing comes
  onto the canvas unless asked for: from Find, a bin or a take.
- **Placing and moving.** A plain drag only places a card, wherever it is let go, so
  arranging the board never changes the cut by accident. Alt+drag (Option on a Mac)
  takes it out of the flow: its wires let go, the thread joins its neighbours, and the
  place in the cut nearest it is lit as it moves; let go, it moves there (Esc, or
  letting go where it was, puts it back). A closed scene moves the same way. Alt+drag or
  re-tying the thread moves it in the cut, one undo step each. Re-tying: each card has a knot where the thread meets it; dragged off
  and let go on the thread between two other cards, that card moves there in the cut.
- **Putting cards in.** Dropped between two cards, a card is inserted there; on a card,
  it replaces that card at the same length from its marked in; on a gap's empty card,
  it overwrites the gap.
- **Layers** over a shot: stacked on its card, or each track a thread of its own above
  V1, with ties to the cards they sit over. Effect cards list their effects.
- **Sound** is a badge until opened: then every track of the card's sound shows under
  it with its waveform (`GetWaveform`), music included. Nowhere else does music show.
- **Footage use.** Each card in the cut has a thin band: its whole clip, with this
  piece's stretch lit (the item's source in and out and the clip's length, from
  `GetTimeline` and `GetClips`). A card's source, opened, shows every use: here, and in
  the other sequences `GetMediaUse` names. A faint line joins cards cut from the same
  clip.
- **Find** searches words said, bins, people and shots, and markers and notes, grouped
  by kind; a result is dragged onto the canvas or the shelf.

**Scenes.** Cards gather by the scene their clips belong to, the same scenes as the
timeline's Scene grouping (below); cards whose clips have none are grouped by hand
(Group as a scene).
A scene closes into one card, a card's size, so whole scenes are moved about the cut as
units; Shots | Scenes closes or opens every scene at once, so a feature's cut can be read
and rearranged as its handful of scenes. Closing is shown on the scene's name (▾, and ▸
on the closed card) as well as by double-click, since a gesture nothing points to is one
nobody finds. The move is one undo step: every track between the scene's first picture cut and
its last, cut straight at those two. Sound that ran over those cuts (a split edit) is
cut there too; a setting says what follows: **Ask** (a notice naming each sound cut,
with Leave them, Show me, and Let them run over again), **Only point them out**, or
**Let them run over again** at once, each extended back over the cut by as much as it
ran before, onto the scene now beside it, where the track has room. The engine makes
the move and the run-over (`MoveScene` with `cut_through`, `RunSoundsOver`).

**Where the cards are** is kept with the sequence, as its view value `flow.places`,
by item id (a trim or move keeps an item's id). The first time a sequence opens in
Flow, its cards wrap into rows in cut order, like lines of text; after that they stay
where they were put. The working set is kept the same way, `flow.working`.

**Arranging** moves where cards sit, never the cut: in a row, a column or a grid (the
chosen, in cut order), straightened onto the rows and the canvas's dots, or the whole cut
tidied into rows; Put back as they were undoes the last. The thread always runs in cut
order, so a bin's Sort has no counterpart here: sorting cards by name or length would send
the thread back and forth across the board. Arranging is not an undo step in the project:
it changes only the sequence's view value.

**Lines.** The thread leaves a card from the side facing the next (or its next joint)
and enters the side facing it, curving out of and into each, so it is never hidden under
its own cards. Joints, put in with Alt+double-click (a plain double-click is the join's
trim), route it round cards in its way; they are the sequence's view value `flow.joints`,
by the card after the join, and Tidy clears them. A double-click alone was the first
choice for a joint and was left to trimming, and a drag would make joints by accident.
Tidy the whole cut ends with Tidy the wires, so a tidied cut has no wire under a card. Tidy the wires routes each wire that passes under a card round it, with the fewest
joints (one bend, then two) through the lanes between rows and columns, the shortest of
those; it always finds one because cards are never edge to edge: one let go crowding
another (closer than a lane, GAP) slides to the nearest place with room all round.
The dashed same-clip lines get the facing sides but no joints: they are information, and
say on hover which cards, the clip and what each uses.

**Direction and wrapping.** The cut runs left to right, right to left, top to bottom or
bottom to top (`flow.direction`), wrapped at the canvas's edge or as one long line
(`flow.wrap`), both with the sequence; In a row and In a column follow the direction.
Between one card and the next a tidy leaves a lane, or (`flow.roomy`, one preference for
every sequence) a card's width with a lane each side, so a card can be put between two.
**The map** (`shells/flow/map.py`) is the bin map's, over the canvas: what makes a long
unwrapped cut usable. Its shown, corner and width are one preference, `flow.map`.

**Where the playhead is.** The card the record monitor's playhead is in has a ring in the
theme's `playing` color, a closed scene's card for any piece of the scene; the map marks
it too. It follows the transport's events, a search of the cards' starts each time, and
repaints only the two cards it leaves and enters.

**A scene opened by hand** on a canvas not left by a tidy has its cards laid in cut order
from where its stack was when each has a lane round it there; otherwise in lines of their
own after the stack's line, every card, closed scene, joint and loose card from there on
moved on by as much (`give_scene_room`). Where the sequence last kept the cards may since
have been given to others, and they would lie under those; a place found far off would
open the scene somewhere other than where it was clicked.

**Chosen with the timeline.** What is chosen on the canvas is chosen in the timeline (a
card: its piece and the sound cut with it; a closed scene: every item inside its
stretch, what moving it moves) and the other way, through the faces' `timeline_chose`:
the timeline tells the face in use whenever its choice changes. Marks are left alone,
since they are where the next edit goes; Mark the scene sets them on asking.

**Kept tidy.** Shots | Scenes is a mode (`flow.scope`), not a one-off: an edit changes how
the cut divides into scenes (a move cuts sound at a scene's edges, a neighbour can split
or take a short scene in), and a scene the cut has come to have since is closed (open)
with the rest. A canvas Tidy left (`flow.tidied`) is laid out again after each edit to
the cut, quietly and no step of the canvas's undo; anything placed by hand ends that.

**Billboards.** A closed scene's card can show a billboard in place of its first shot's
picture: a color, or the picture of one of the scene's own shots, with text centered, drawn
and asked for by the bins' billboards (`editbrain_shell/billboards.py`). They are the
sequence's view value `flow.billboards`, by scene key, with one under `*` for every scene
that has none of its own: it is a rule and not a copy on each scene, so a scene the cut
comes to have later (one split by a move) shows it too and no picture shows by surprise.
A billboard's text is the scene's name, read when drawn, unless one was typed.

**Undo.** The canvas's changes (places, joints, tidying, direction, wrapping, closing
scenes, billboards) are view values, not project steps, so a project's history isn't filled with
card drags. Ctrl+Z on the canvas undoes them first: each is kept with the project's
history step it came at, and the newer of the canvas's last change and the project's
last step is undone, so an Undo meant for an arrange never reaches back into the project
unseen. Redo goes the same way forward.

**Right-clicks**: a card (Match frame on that card, Play from here, Find in bin, the
scene commands, Arrange), a scene open or closed (Match frame, the scene commands,
Arrange), and the bare canvas (every scene closed or open, Group as a scene, Ungroup,
Arrange). The scene commands are one list (`scene_menu`), the same wherever it is opened:
close or open, Mark, Rename, Join with the previous and with the next, Split at this
card, Keep the shots taken in as their own, Group as a scene, Ungroup; one that can't be
done there is gray with its reason, so nothing has to be looked for in another menu. On a
card in no scene the joins take it into the scene before or after it.

**What was moved stays under the hand.** A card or closed scene let go into the cut is
chosen again once the cut is read, and the canvas scrolled so it is where it was let go
(`follow`, `keep_in_view`): a tidy canvas is laid out afresh after the move, and the
thing moved would otherwise be somewhere else on a canvas that all looks alike. A card's Match frame takes the record
monitor's frame while it is on the card, else the frame under the pointer when cards are
by length, else the card's first.

## Scene grouping in the timeline

Every face's timeline has Scene grouping: the cut's scenes as blocks over its tracks,
dragged to a new order. It is built for moving whole scenes fast in a cut of a few
scenes, so a block is for moving only; editing inside a scene is done with it off.

**The scenes** are one set for the timeline and Flow, grouped by the engine
(`GetScenes`, scenes.rs). A piece's scene is its take's slate or one given by hand. Up to 3
shots of another scene between two parts of one scene are taken into it, since an
intercut or a cutaway belongs to the scene it sits in; more than that is likely a scene
of its own, and the number is a setting (`scenes.absorb`). Scenes named alike (A20 and
B20) are only suggested for joining: joining is the user's call, because undoing a
wrong join costs more than making a right one. What is grouped by hand is the
sequence's property `editbrain.scenes` ({item id: scene name}), with
`editbrain.scenes_kept` for shots kept out of the scene around them: properties, not
view values, so each change is an undo step (`NameScene`, `JoinScenes`, `SplitScene`,
`KeepSceneShots`).

**Units.** The cut from its start to its last picture is laid out as units: each scene,
and between scenes the runs of pieces in no scene. Every item on a track that isn't
locked belongs to one unit, whole: the unit its clip is cut in, else the one it
overlaps most. Its part outside that unit is the scene's overlapping sound (or
picture), a lead-in or a run-out, and moves with it. Locked tracks are in no unit:
their items never move, which is how a music bed stays put under moving scenes.

**A move** is planned before anything changes (`GetScenes` with the unit and its new
place): the units in their new order, every item where its unit goes. A lead-in or run-out that lands on something is
a clash, shown amber while dragging and asked when let go, one at a time: a track of its
kind with room there (the nearest above or below, above first, chosen), or with none,
Overwrite, Straight cut or Add a track (chosen, since it loses nothing). Then
`MoveScene` makes it one undo step: overlaps going elsewhere are split at their
scene's edge, everything that moves is set aside past the end of the cut, then put
where it goes, with what overwrites last. It is made of the engine's own edits (add
edit, overwrite moves, lift, a new track). A script moves a scene the same way: asked
with a clash unanswered, the command changes nothing and says which.

**Drawing.** While it is on, `timeline_scenes.py` draws the tracks that aren't locked
itself, from the engine's plan: the cut as it is, asked once when the timeline has read
the sequence and kept until it reads it again, or as dragged, asked each time the block
comes to another place among the others. The timeline draws the locked ones as always. Same size gives every scene one width, so its ruler shows no
times. It may not import the timeline's module (the shell loads panel kinds under names
of their own, and an import would load a second copy): the timeline hands it the
header's width and the ruler's height.

## On Windows, macOS and Linux

The faces are the same on every system; where the systems differ:

- **Over the pictures.** A Modern drawer is a window of its own above the monitors'
  (the engine draws into theirs, with GL on Linux and Direct3D on Windows). Modern's
  check looks at the screen where a drawer lies over a monitor and expects the drawer,
  not the picture, on whatever system it runs.
- **Which screen is beside which** comes from Qt's screens on Windows, macOS and X11,
  and from Hyprland under Hyprland, where X11's places for the screens are not their
  real ones. A drawer on a second screen is a tool window there (no taskbar button on
  Windows); under Hyprland it is placed and slid through Hyprland.
- **The menu bar.** On macOS it is the system's, at the top of the screen and never in
  the window: Modern leaves it there, and its Menus button shows the same menus.
- **Modern's look** is in `theme.py` (`FACE_LOOKS`), so it ships wherever the shell's
  Python does.

## Changes to the shell's shared files

Kept to hooks and registrations:

- `shell.py`: after a layout is applied, the face it is for put in place
  (`shells.follow`); the layout kept says its face; the faces in Window ▸ Layouts;
  opening a panel and bringing one forward ask the face first (`shells.opening`,
  `shells.revealing`: Modern's drawers); the face's look laid over the chosen theme
  (`shells.dressed`).
- `layout.py`: a window's drawers are the layout's too (`roots`), walked by `panels`
  and `lasting`.
- `theme.py` and `kinds/timeline.py`: the `clip_radius` size, read where a clip's
  body is drawn; the `thread` color, Flow's.
- `kinds/timeline.py`: Scene grouping's hooks (its paint over the lanes, the mouse
  while it is on, the header's switch and sizes, its commands and menu entries, the
  geometry it is handed).
- `settings.py`: Modern's rows (the rail's side, drawers on a second screen), Scene
  grouping's two (shots taken in, suggesting joins), and the faces' kept values among
  what is not a setting.
- `docs/design-guide.md`: the tokens, and a face's look over the theme.

## Not built

- Flow's scene move still cuts sound at a scene's edges and offers to let it run over
  again; it does not yet carry a scene's overlapping sound or ask where it lands, as
  the timeline's Scene grouping does.

## Open questions

1. **Scenes in Flow** (below): the board for them is still to be made.
