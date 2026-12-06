# Trimming the Avid way: spec

Design notes for a feature that is built. How to use it is in the help pages (docs/help/); this page says how it is designed and why.

The aim: give editbrain Avid's trimming, trim mode included; where a choice is open,
Avid's way wins. Two things above all: **saved trim selections**, so getting back to a trim does not mean clicking each side of each cut
again after a lasso; and **a simple way to say what the source and record monitors show
while trimming**.

## Where editbrain was before this

On this page "today" means editbrain before this was built.

- No trim mode (docs/panels.md, Trimming; docs/engine.md, Trims and previews). An edit
  point is taken hold of where it is: within 8 px the cursor shows the side (`]` the end
  before it, `[` the start after it, `][` the point itself, a roll). A click chooses that
  side and the same side of its linked pieces; Shift-click adds a point or lets one go;
  clicking another side of a chosen point switches every chosen point to it. A lasso
  from an empty spot chooses every point in it as a roll. U chooses the cuts nearest the
  playhead on the selected tracks as a roll.
- Dragging trims (plain a ripple, Shift an overwrite trim, on the point a roll), in the
  engine's preview, one undo step on letting go. `,` `.` `M` `/` trim the chosen points
  1 and 10 frames, each press an undo step, the record monitor looping 2 s either side.
- The chosen points are `Timeline.points`, a set of `(track id, at, side)` in the shell
  only (`python/editbrain_shell/kinds/timeline.py`). Choosing items, clicking an empty
  spot or Esc empties it and nothing remembers it. That is the gap.
- The record monitor alone shows a trim: the last frame before the point when the end
  before it is trimmed, else the first after it (`show_trim`, `shown_frame`). The source
  monitor is left as it was. Two-up monitors had been put off as a release item, needing the source
  monitor to play the sequence's preview.
- The engine's `Trim` takes any number of points, each with its side, and one `by`.
  Sides trimmed together must change their tracks' length alike, so the end before a cut
  on V1 with the start after a cut on A1 is refused unless `literal`: Avid's asymmetric
  trim cannot be made today.
- Saved track selections are the pattern to copy: nine slots, Ctrl+Alt+1 to 9 calls one
  up, Shift+Ctrl+Alt+1 to 9 keeps one, held as a view value (`timeline.track_sets`), not
  undo steps.

## What an Avid editor expects

Read in Avid's own guides (the Media Composer Basics Guide for v4.0,
chapter 12, "Working in Trim Mode", pages 347 to 361, called BG below; the Media
Composer | First User's Guide of 2017, pages 239 to 242, called FG), and the other
pages listed under Sources.

| In Avid | Source |
| --- | --- |
| A side is the outgoing side (the tail), B side the incoming (the head), both a dual-roller trim | BG p. 354 |
| The Composer becomes two pictures, outgoing left and incoming right, with a frame counter under each saying how many frames that side has been trimmed | BG p. 354 |
| Clicking the outgoing picture takes the A side on every roller, the incoming the B side, between the two both. Alt-click: the picture tracks' rollers only | BG pp. 354-355 |
| Three keys on the default keyboard choose side A, both, side B; Cycle Trim Sides goes round them | BG p. 355. The guides draw the keys as pictures; a third-party sheet names P and `]` (editorskeys). That the middle one is `[` is **not confirmed** |
| U goes into trim; a lasso round cuts on one or more tracks goes into trim with them all; Shift-lasso adds more | editorskeys; Avid's Keyboard Shortcuts sheet; BG p. 357 |
| Turning a record track's selector on or off adds or takes away that track's cut, on the same side | BG p. 356 |
| Shift-click adds a roller anywhere; A sides and B sides chosen together trim in opposite directions (asymmetrical), which a dual-roller trim cannot | BG p. 356 |
| "Press the Alt key when you return to Trim mode using the Trim Mode button" brings back the rollers' last position; Alt+U from the keys | BG p. 355; provideocoalition |
| Play Loop pressed twice outside trim goes into trim at the transition trimmed last | BG p. 352 |
| Trim keys: 1 and 10 frames (8 at 24p) each way | BG p. 357; in editbrain today |
| Keypad: `+` or `-`, 1 to 99, Enter moves that many frames; over 99 is read as timecode (102 is 1:02) unless followed by `f` (200f) | BG p. 358 |
| Play Loop plays from a pre-roll before the cut to a post-roll after, over and over; a trim from the keys is made before the next pass; Space or Play Loop ends it | BG pp. 359, 361; in editbrain today from the keys |
| J-K-L: click the outgoing or incoming picture to say which plays; J or L plays or shuttles and Space or K makes the trim there; with K held, J and L go slowly and letting go of K makes it. One frame of a segment is always left | BG pp. 359-360 |
| Dual Image Play, a setting: both pictures play during a J-K-L trim (real-time effects off) | BG p. 360 |
| Small Trim mode, a setting: the Source monitor stays as it is while trimming | BG p. 353 |
| Slip and slide show four frames: outgoing, the item's head, its tail, incoming. A slip changes the inner two, a slide the outer two | FG p. 240 |
| A right-to-left lasso round a segment, or a double-click on its cut in trim, slips it; with Shift+Alt, or a second double-click, it slides | FG p. 241 |
| A step with the arrow keys or a click in the timecode track leaves trim | BG p. 353 |

What Avid editors complain of, and this spec fixes: the trim set-up is lost on leaving
the mode (even a step with an arrow key leaves it), Alt+U remembers only the last one,
and not always (creativecow); and which cut the two pictures show, with several chosen,
is not something the editor chooses.

## The idea: the trim selection is the mode

Trim is a mode, as Avid's is, and the mode is a **trim selection** held (one or more
chosen edit points): it is what makes the trim keys, the loop and the two-up monitors
apply. `trim.mode` on U, from anywhere, goes in at the cuts nearest the playhead (a
roll) and out again; a click on a cut or a lasso goes in too. Out: U, Esc, the Trim mode
button (in both monitors' headers and the side toolbar, lit while the mode is on), a
click in the timeline's timecode bar (the playhead goes there), a step with the arrow
keys, or choosing something else. An edit or an undo that takes the chosen points away
leaves it too. The trim selection left is kept as the last one (Alt+U), so nothing is
lost by leaving. `trim_view.mode(shell)` says whether it is on.

While it is on both monitors paint their whole outline (4 px) in the theme's `trim`, the
active monitor's solid and the other's fainter, and their tabs read "Trim · Before the
cut · V1 · 14B-3" in `trim`: the mode is seen wherever the eye is.

Three additions make that work:

1. A trim selection is a thing with a shape (points, sides, the point watched) that is
   **remembered**, by itself and in numbered slots, and follows its cuts as the sequence
   changes.
2. One of its points is the **watched point**, and one control, **Trim shows**, says
   what the monitors do with it.
3. The Avid keys that were missing: sides from the keys, the next and previous cut,
   trimming by playing, by number, and asymmetric trims.

Names stay editbrain's (the design guide: no other editor's name is borrowed): edit
point, the end before it, the start after it, a roll, slip, slide. "A side" and "B side"
appear only in help and tooltips' second line, for Avid editors finding their way.

## 1. Trim selections, remembered

### What one is

```
{"points": [{"track": "V1", "side": "out", "before": 1041, "after": 1042}, ...],
 "watch": 0, "shows": "two_up"}
```

- A point is kept by **the items either side of it** (`before`, `after`: item ids, 0 for
  filler), not by its time. Called up, each point is found again where the item before
  it now ends (else where the item after it starts), so a selection made at 01:02:10:00
  is still right after ten shots were cut out upstream. Item ids are kept through moves,
  trims and slips already.
- A point whose two items are both gone, or no longer meet a cut on that side, is left
  out, and the status line says so: "Trim 2: 3 of 4 edit points (A2's cut is gone)". If
  none is left the slot says "Trim 2's cuts are gone" and nothing changes.
- A slipped or slid item was to be kept as `{"item": 1042, "side": "slip"}` or
  `"slide"` (see 3, Slip and slide). Items are not kept in trim selections (see Not
  built).
- `watch` is the watched point (see 2); `shows` is what the monitors showed.

### The last one, always

Every time a trim selection is let go, by any road (Esc, a click elsewhere, choosing
items, another sequence, closing the project), it is kept as the sequence's **last trim
selection**, if it was trimmed with or had more than one point or a side changed (a
single cut clicked and left is not worth keeping).

| Key | Does |
| --- | --- |
| Alt+U | The last trim selection again: its points chosen with their sides, the playhead parked on the watched point, the timeline scrolled to show it. Pressed again: the one before it, back through the last eight |
| U | As today: the cuts nearest the playhead on the selected tracks, as a roll |

Alt+U is Avid's key for it (and Avid's Play Loop pressed twice goes back to the cut
trimmed last). Unlike Avid's it is kept with the sequence, so it is there
after the project is closed and opened, and it is eight deep.

### Nine kept by number

As saved track selections work, so an editor learns one habit:

| Key | Does |
| --- | --- |
| Alt+1 to 9 | Call up that trim selection |
| Shift+Alt+1 to 9 | Keep the chosen edit points as it |

- Also the timeline tab's Timeline commands ▸ Trim selections: Keep as ▸ 1 to 9 (with the next free one
  first), each kept one listed to call up, named by where it is and what it holds:
  "2: V1 A1 A2 at 01:02:10:00, end before" or "5: V1 start after, A1 A2 end before".
  Rename… gives it a name of the editor's own ("the door slam"). Forget ▸ takes one out.
  The same entries are in the timeline's right-click on a chosen point.
- Kept per sequence (they name its items) as the view value `timeline.trim_sets`, with
  the last eight as `timeline.trim_recent`: kept in the project, streamed to other
  windows, not undo steps. A duplicated sequence's copy starts with none: the
  engine gives a copy new item ids.
- Calling one up from a kept slot does not need the tracks to be selected; it turns no
  track selector on or off.

**Decided:** Alt+1 to 9. They are free in today's keymap (only Alt+0 is taken, by the
waveform's actual size), but Alt+digit may be a desktop's own on some set-ups, as
Alt-drag is; the keymap editor moves them then. The other choice was Ctrl+Shift+3 to 9,
which is fewer slots.

### Getting the shape right without clicking each side

The second half of the aim: after a lasso or U every point is a roll, and today
each side wanted has to be clicked.

| Key or click | Does |
| --- | --- |
| P | Every chosen point: the end before it (A side) |
| `]` | Every chosen point: the start after it (B side) |
| `[` | Every chosen point: both, a roll |
| Click another side of a chosen point | Every chosen point to that side (today) |
| Ctrl-click a side of a chosen point | Only that point, and its linked pieces' points, to that side: the others stay. This is how an asymmetric selection is made |
| Shift-click | Adds a point or lets it go (today) |
| A track's selector turned on or off with a trim selection held | That track's cut at the watched point joins the selection on the watched point's side, or leaves it, as in Avid. The selector itself changes as it always does |
| A, S with a trim selection held | The same shape at the previous or next cut: the same tracks and sides where those tracks have a cut there, the rest left out. Without one held, as today (the playhead only) |

P and `]` are Avid's keys as a third-party sheet names them, `[` between them is the
likely third (not confirmed, see Sources); all three are free in editbrain's keymap and
can be moved in the keymap editor. With nothing chosen
they choose the nearest cut on the selected tracks on that side (U, with a side), so one
key press gets an Avid editor from the playhead to a ripple trim.

## 2. What the monitors show

### The watched point

With several points chosen, one is **watched**: it is the cut the monitors show, the one
the loop plays round, and the one a trim's snapping and limits are told about first.

- It is the point clicked last. After a lasso, U or a slot called up with none kept: the
  point on the highest picture track that is on and not muted, else on the highest sound
  track.
- A plain click on a point already chosen makes it the watched one and changes nothing
  else. (Today that click throws the others away; that moves to a double-click, see
  the changes list.)
- Drawn on the timeline as the chosen points are, with its bar in `text_bright` and the
  others' in `trim` at their present weight, so it reads at a glance without a new
  color.
- Kept in a saved trim selection.

### Trim shows: one control

In both monitors' headers, right-aligned with gang and full screen, shown only while a
trim selection is held (a `controls.Segmented`, as rule 2 of the design guide asks for
an either/or), and in the monitors' ⋯ menu and Timeline ▸ Trim at all
times:

| Choice | Source monitor | Record monitor |
| --- | --- | --- |
| **Both sides** | The last frame before the watched point (outgoing) | The first frame after it (incoming) |
| **This side** | Left as it is: the clip loaded stays | The frame being trimmed: the last before the point when the end before it is trimmed, else the first after it (today's behavior) |
| **Off** | Left as it is | Left as it is; the playhead stays where it was |

- The choice is kept on this machine (`timeline.trim_shows`; not `shell.`, so the
  timeline hears it change) and is the default for the next trim; a saved trim selection remembers the choice it was kept with and uses it
  when called up.
- **Both sides** is the default for a new user: it is what an Avid editor expects.
  **This side** is today's behavior, kept for editors who cut with a clip waiting in
  the source monitor; it is what Avid's Small Trim mode is for. A stored choice is kept.
- A key, Shift+U (`trim.shows_next`), goes round the three; the keymap editor lists it
  as "Trim shows: the next choice". No key is typed into the control's label (rule 6).

While **Both sides** shows:

- Each monitor's header says what it is showing in place of the clip's name: "Before the
  cut · V1 · 14B-3" and "After the cut · V1 · 15A-1", and a counter of the frames
  trimmed on that side since the selection was made (+12, −3), as Avid's counters.
- Both monitors' outlines are the trim band (see The idea).
- Clicking the source monitor's picture takes the end before the point on every chosen
  point; the record monitor's, the start after, as Avid's two pictures do. Ctrl-click:
  only the watched point (Avid's Alt-click changes the picture tracks only; Alt is the
  window manager's here, and one point is the finer choice). Avid takes both sides by a
  click between its two pictures; editbrain's monitors are separate panels that may not
  be side by side, so double-clicking either takes both (a roll). The cursor over each
  picture is the timeline's `]` or `[`.
- Clicking a side's counter takes that side, Shift-clicking both, as Avid's counters
  do.
- In a roll, one side is **watched**: the sound heard when trimming by playing, and the
  picture that plays when only one does. It is the side whose picture the pointer was
  over last (the end before the cut until then), and its monitor's band is the solid
  one, the other's fainter. `trim.watch_other` (a monitor's right-click, Trim shows)
  changes it from a key or a script. It stays as it was while a trim plays. In a
  one-sided trim the watched side is the side taken.
- When the trim selection is let go, the source monitor goes back to exactly what it
  had: its clip, its position, its marks, its gang. A source monitor that held nothing
  is emptied (`CloseSession`).

How it is done (`editbrain_shell/trim_view.py`): the source monitor plays the record
sequence (`play_sequence`; the parked monitor already follows edits and previews) and is
parked on the outgoing frame, the record monitor on the incoming.

### Slip and slide in trim mode

A clip is slipped or slid as Avid has it: by its two cuts. Its start's start-after and
its end's end-before chosen together (the inner sides) are a **slip**: the trim changes
which part of its source shows, where it is. Its start's end-before and its end's
start-after (the outer sides) are a **slide**: it moves between its neighbors, which get
longer and shorter to suit. So a slip or a slide is an ordinary trim selection (`TS.segment`
reads the shape): it is drawn by its points, kept in the slots and the last eight, and
brought back as any other.

Into it:

- A double-click on a clip in trim mode slips it; a second, or Ctrl or Alt held, slides
  it. Its linked pieces on tracks whose selectors are on go with it.
- A lasso drawn right to left round a whole clip slips it; Ctrl or Alt held as it is let
  go slides it. Drawn left to right it chooses the cuts as rolls, as ever. (Avid's slide
  modifier is Shift+Alt; Shift adds to the lasso here and Alt may be the window
  manager's, so Ctrl does it too.)
- A clip's right-click in trim mode: Slip, Slide (`timeline.slip_trim`,
  `timeline.slide_trim`; from a script or a key, at any time).
- Shift-clicking the two sides one by one, as in Avid.
- Several clips in a row on a track, with nothing between them, are slipped or slid as
  one: chosen by the first one's start and the last one's end (a lasso round them, or
  the commands with those clips). Slipped, each shows an earlier or later part of its
  own source. Slid, they move together and only what is before the first and after the
  last gives and takes (the engine's `Slide` of items in a row).

In it:

- The trim keys and a number typed on the keypad slip or slide it, each one undo step.
  Later (to the right) slips an earlier part of the source into view, as Avid's Slip
  Right does. A drag on either cut does the same.
- By playing (J, K, L): the watched picture's clip plays, and K makes the slip or the
  slide where it stopped. Slipping, the left picture is the clip's first frame and the
  right its last; played forward, a later part of the source shows (the other way to
  the trim keys' later). Sliding, the left picture is the last frame before the clip
  and the right the first after it. The watched picture is chosen as a roll's is (the
  pointer over it; the left one until then), and with Trim plays both pictures on, both
  play in step.
- Both counters show the same number. A slid clip's points go with it.
- The loop plays from before the clip to after it.
- At its limit (no more of the source, or the next cut) the trim stops, a notice says
  why, and each chosen point wears a bracket in the theme's error color until a trim
  goes through or the selection changes. The same bracket shows on any trim that
  stopped at a limit or was refused. (Avid's is red for a slip or a slide and white at
  the end of media; here it is one.)

What the monitors show while Both sides shows: Avid's four frames, each monitor in two
halves, so they read left to right as Avid's do.

| Trim | Source monitor | Record monitor |
| --- | --- | --- |
| Slip | The frame before the clip (held) · the clip's first frame | Its last frame · the frame after it (held) |
| Slide | The frame before it · the clip's first frame (held) | Its last frame (held) · the frame after it |

The two that change are the monitors' own pictures, live, and said in their tabs. The
two that hold are stills beside them, dimmed, each with what it is under it: asked for
once when the clip is chosen (the bins' frames of a clip, so the clip's own picture
without the sequence's correction or effects on it) and kept while they are the same
frames. A neighbor that is not a clip (filler, a title) is black. Each monitor's
picture takes its half in one resize, which holds the window 60 to 180 ms going in and
coming out; a roll or a one-sided trim keeps a monitor whole.

### Looping

- Space with a trim selection held plays the loop round the watched point in the record
  monitor (Avid's rule: play in trim is the loop). Space again stops it. The source
  monitor holds the outgoing frame while it loops.
- Pre-roll and post-roll are two settings (Settings ▸ Timeline ▸ Trim: before the cut,
  after the cut; `timeline.trim_preroll` and `timeline.trim_postroll`, in seconds; 2 s
  each to start, as `LOOP_AROUND` is now).
- Trims from the keys while it loops are played on the next pass, as today.

**Decided:** Space is the loop while a trim selection is held. It is what an Avid
editor expects and it is one rule, but it means Esc before playing on from a cut. The
other choice was to leave Space alone and give the loop its own key (Avid's is 6).

## 3. Trimming, the Avid ways still missing

### By playing (J-K-L)

With a trim selection held, J and L play back and forward from the watched point, at
every shuttle speed, K+J and K+L a frame at a time or slow, as they do now. K or Space
stops, and the trim is where it stopped: one undo step. Esc drops it. The trim goes as
far as it can (the end of the media, an item trimmed to nothing, a sync lock with media
in the way) with the tip a drag gives; like Avid's, it always leaves a frame of an item.

What plays is the watched side: the end before the point plays the outgoing picture and
sound on past the cut, the start after it plays the incoming from before the cut. The
other monitor holds its frame.

**Both pictures (Avid's Dual Image Play).** With the setting on (Settings ▸ Timeline ▸
Trim plays both pictures, `timeline.trim_dual`; `trim.dual`), a roll trimmed by playing
plays both: the end before the cut in the left monitor and the start after it in the
right, each side's clip in its own monitor, ganged (`SetGang`) so they move in step at
every speed and stop the same distance apart. The watched side is the active monitor:
it is the one heard, and the one the trim is measured from. The left picture is always
the frame the cut would leave on and the right the frame it would arrive on. A side
that is not a clip's, or has a speed change, does not play: the watched side plays
alone. A one-sided trim plays one picture whatever the setting. Each side's clip plays
alone, without the sequence's effects on it (Avid turns real-time effects off).

Avid's guides do not say all of this, so these are taken as the likeliest and are the
first things to change if an Avid editor finds them wrong: the setting is off until
turned on; it applies to rolls, slips and slides; the pointer over a picture (not a click) chooses
the watched side; and it does not apply to the loop.

It is done in the shell, not in the engine, and each side plays in its own monitor, as
Avid's two pictures do. J or L loads the followed side's clip and plays it: the end
before the cut in the source monitor (kept and given back as Both sides keeps it), from
its last frame before the cut; the start after it in the record monitor, from its first
frame after the cut. While the record monitor plays a clip the timeline keeps the
sequence and ignores that monitor's status; it gets the sequence back, at the cut, when
the trim stops. K reads the stopped frame and makes one `Trim` of the difference, as far
as it goes, before the monitors are put back. The trim is made in the preview as it plays, so the timeline draws
the cuts where they would be; the sequence changes when it stops. A piece with a speed change is refused with a tip.

A roll chosen beside one-sided trims is made, not refused (the sync crate's `trim`): the
rolled tracks keep their length, the one-sided ones change, the other locked tracks
follow those, and the rolled tracks' pieces after the cut are flagged out of sync. Sides
that lengthen and shorten at once without `asymmetric` are still refused.

The first design was an engine command, `PlayTrim`: the chosen points go with the
playhead, in the engine's preview, the timeline drawing them as they go, and it stops by
itself at the limit. That is not built. See Not built.

### By number

Avid's rule (BG p. 358), so the fingers know it. With a trim selection held and the
timeline or a monitor focused, on the keypad:

| Typed, then Enter | Trims |
| --- | --- |
| `+` or `-` and 1 to 99 | That many frames later or earlier |
| `+` or `-` and a number then `f` (`+200f`) | That many frames, however many |
| `+` or `-` and a number over 99 (`+102`) | That timecode: 1 second and 2 frames |

One undo step. The number shows in the status line as it is typed; Esc drops it. It goes
as far as it can, with the tip, as every trim does.

The keypad's digits go to the trim while a trim selection is held (`type_timecode`); Num
Enter is `trim.enter`. The keypad has no `f`, so frames over 99 are only from a script
(`timeline.trim_typed` with `text`).

### Asymmetric

Points on different sides trim together so every track changes length alike, as Avid's
do: the watched point moves the way the key or drag says, the points on its side with
it, and the points on the other side move the same number of frames the opposite way.
The classic use: the end before a cut on V1 with the start after the cut on A1 and A2.

- This is an engine change: `Trim` gains `asymmetric` (true from the shell whenever the
  chosen points are on both sides and none is a roll), which gives each point its own
  sign from its side against the first point's. `by`, `as_far_as_it_goes` and the result
  are told for the first point, which the shell sends as the watched one (or the one
  dragged). Without it, mixed sides are refused as today, so scripts see no change.
- `Trim.asymmetric` (proto field 7) becomes the sync crate's
  `Intent::Trim { asymmetric: Option<Side> }`, the side `by` is told for.
- Rolls in the same selection move with the watched point's direction, as today.

### Chosen items, outside trim mode

With items chosen and no edit points, `,` `.` `M` `/` slide them, and `[` switches the
keys to slipping them (bars outside a chosen item's ends: a slide; inside: a slip). The
Slip and Slide tools and Ctrl+Shift-drag do the same by dragging. In trim mode it is
Avid's way instead (see Slip and slide in trim mode), where a slip comes first.

## What changes for someone who knows today's editbrain

Nothing is taken away. Three things act differently:

| Today | With this |
| --- | --- |
| A plain click on one of several chosen points keeps it alone | It makes it the watched point; a double-click keeps it alone |
| A and S move the playhead | The same with nothing chosen; with a trim selection held they take it to the next cut |
| Space plays on from where it is | With a trim selection held, it loops round the watched point |

## Engine and API

| Change | For |
| --- | --- |
| The source monitor plays the record sequence (`play_sequence`), parked on the outgoing frame; `CloseSession` empties a monitor that held nothing. The design had a session at an offset from the record monitor's (`SetGang` with an `offset` in frames, or a `TrimView` command taking the two frames); it was not needed, the parked monitor already following edits and previews | Both sides |
| `Trim` with `asymmetric` | Asymmetric trims |
| `Trim`, `SlipContent`, `Slide` driven from transport position inside a preview transaction (`PlayTrim`: the points, the followed side, a speed; the engine moves the points each refresh and reports where it stopped). Not built: by playing is done in the shell (see 3) | By playing, frame-exact, without a round trip from Python each frame |
| View values `timeline.trim_sets`, `timeline.trim_recent` on the sequence; preference `timeline.trim_shows`; settings `timeline.trim_preroll`, `timeline.trim_postroll` | Remembering |

The client (`python/editbrain_api`) gets each, and docs/api.md and docs/engine.md their
rows, in the step that builds it. The connector's tools were to gain `trim_selection`
(read, keep, call up), so the Assistant can be told "go back to trim 3"; that is not
built (see Not built).

## Shell

- `kinds/timeline.py`: `points` gains a watched point; `select_points` records the last
  selection on the way out; the slot actions (`timeline.recall_trim_1`…,
  `timeline.keep_trim_1`…, `timeline.last_trim`), the side actions (`timeline.side_out`,
  `side_in`, `side_both`), `trim.shows_next`; point finding by item ids;
  Timeline ▸ Trim's new entries built with `menus.Menu`.
- `trim_sets.py`: a selection's shape, kept by the items either side of each point.
  `trim_view.py`: what the monitors show of a trim.
- `kinds/monitor.py`: the Trim shows control in `header()` and the ⋯ menu; the headers'
  names and counters; clicks on the picture; putting the source monitor back.
- `actions.py`: the new default keys (P, `[`, `]`, Alt+U, Shift+U, Alt+1 to 9,
  Shift+Alt+1 to 9, the keypad).
- docs/design-guide.md gains the Trim shows control and the watched point's drawing in
  the same commit; docs/panels.md, docs/keys-and-mouse.md, the help pages and
  `python/tutorials/trimming.py` follow each step. `python/style_check.py` before each
  commit.

## Steps

Each is useful alone and ends with its check in the suite.

1. **Remembering.** Points by item ids; the last eight and Alt+U; the nine slots, their
   keys and menu. Shell only. Check: keep a three-track selection with mixed sides, cut
   ten frames out upstream and delete one of its items, call it up: the two left are
   chosen on their sides at their new times and the status line names the third
   (`python/trim_sets_check.py`).
2. **Sides from the keys.** P, `[`, `]`; Ctrl-click; the watched point and its drawing;
   A and S carrying the selection. Shell only.
3. **Asymmetric trims.** The engine's `asymmetric`, with tests in
   `crates/sync/tests/rules.rs`; the shell sending it.
4. **Both sides.** The source monitor playing the record sequence; Trim shows; the
   headers, counters and clicks. Check: the two monitors' frames (by frame number, not
   pixels) are those either side of the watched point through a drag, a key trim and a
   loop, and the source monitor is as it was after Esc.
5. **By playing and by number.** By playing, in the shell; the keypad. Check: L for 12
   frames then K is one undo step of 12 frames on every chosen point, and stops at the
   media's end with the tip.
6. **Slip and slide from the same keys** (`[` switching between them), the loop's
   settings, the tutorial and help.

## Decided

1. The slot keys: **Alt+1 to 9** to call up, **Shift+Alt+1 to 9** to keep. If the
   desktop takes Alt+digit, the keymap editor moves them.
2. **Space loops** while a trim selection is held (Avid's rule); Esc first to play on
   from a cut.
3. Chosen items **start as a slide** (today's keys keep doing what they do); `[` switches
   to a slip.
4. **Both sides** is the default; a stored choice is kept.
5. **Trim is a mode**, with a band round both monitors, because trimming without one
   was harder to follow than Avid's. In it the timeline's trim keys and side keys are live
   whatever panel has the focus (the shell's key filter sends them to the timeline),
   as Avid's are.

## Not built

- The two held frames of a slip or a slide as the sequence shows them (with its
  correction and effects): they are the clips' own pictures.
- The engine's `PlayTrim`: the points moving with the playhead in the engine's preview,
  stopping by itself at the limit. By playing is done in the shell and trims on
  stopping.
- Both pictures playing in the trim loop, and in a one-sided trim.
- `f` for frames over 99 from the keypad: the keypad has none, so it is only from a
  script.
- A duplicated sequence's copies of its trim selections: the engine gives a copy new
  item ids, so a copy starts with none.
- The connector's `trim_selection` tool (read, keep, call up) for the Assistant.

## Sources

Read in November 2026.

- Avid, Media Composer Basics Guide (v4.0, 2009), chapter 12, "Working in Trim Mode":
  https://resources.avid.com/SupportFiles/attach/MCBasicsGuide_4.0.pdf
- Avid, Media Composer | First User's Guide (2017), "Slipping or Sliding Segments":
  https://resources.avid.com/SupportFiles/attach/MC_FirstUserGuide.pdf
- Avid, Keyboard Shortcuts for Avid Editors (the lassos):
  https://resources.avid.com/SupportFiles/attach/Keyboard%20Shortcuts.pdf
- Avid, What's New for Media Composer v8.0 (J-K-L trim, the Small Trim settings):
  https://resources.avid.com/supportfiles/attach/whatsnew_mediacomposer_v8.0.pdf
- Avid, Media Composer and Film Composer keyboard sheet (1999; Trim A Side, AB Sides, B
  Side keys): https://resources.avid.com/SupportFiles/attach/70024_MediaComposer_FilmComposer_Keyboard.pdf
- Alt+U, "Avid enters Trim Mode, but with the Trim Roller configuration that was last
  used": https://www.provideocoalition.com/day-20-28daysofquicktips-alt-option-u-to-re-enter-avid-media-composer-trim/
- Key names (U, P, `]`), a third-party sheet:
  https://www.editorskeys.com/blogs/news/avid-media-composer-keyboard-shortcuts-pdf-cheat-sheet
- Alt+Trim failing to bring the sides back in some versions (a search result's summary;
  the thread itself was not opened): https://creativecow.net/?p=1220211

The guides are of 2009 and 2017; nothing later than v8.0's notes was read, so a current
Media Composer may differ in details. Not confirmed anywhere read: that `[` is the key
for both sides. The Packt cookbook's pages on the monitors' green lights would not open
(the site refuses anything but a browser), so nothing here rests on them.
