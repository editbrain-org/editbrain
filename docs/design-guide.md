# The editbrain design guide

How the shell looks and behaves, for anyone changing it: a person, Claude Code, or the
Assistant writing a panel. It says what the November 2026 redesign built.

Read it before you add or change anything a person sees in the shell: a panel, a
control, a menu, a banner, a dialog, a color, a size or a label.

## The eight rules

1. **Chrome is gray; color means something.** Panels, bars and controls are neutral
   graphite. Color is kept for what it encodes: source amber, record blue, splice
   yellow, overwrite red, clips, meters, marks, markers, lock and hold states. A control
   that is on is a lifted fill with a light line under it, never a hue, so it can't be
   mistaken for a monitor or a media color.
2. **One of each control.** One icon button, one text button in four kinds, one
   segmented control for every either/or, one field, one number field, one slider, one
   switch, one key chip. They are in `editbrain_shell/controls.py`; sizes come from the
   theme's tokens. Never make a second one.
3. **Every panel has the same header.** Tabs on the left, then the panel's own view
   controls right-aligned in the same 30 px strip, then the fold button (the group
   folds to a strip, `shell.fold_panel`), then ⋯. The shell puts those two there; a
   panel puts its controls there with `header()`; it has no toolbar row of its own. A tool shown over the bins
   from the tool strip keeps it too, with its own tab alone (the strip is the others').
4. **Nothing is right-click only, and every panel has a right-click.** ⋯ in every
   header opens the panel's right-click menu (`more_menu`), and the most used entries are
   also visible buttons. A right-click anywhere in a panel that nothing in it answers
   opens the same menu (else its tab's). A panel's own menu ends with **This panel**
   (Maximize, Text size, Move to…, Close: its tab's entries), so Close is on every
   panel's right-click; a tool's strip button's right-click is its tab's menu. Every menu
   goes through `menus.Menu`.
5. **One primary per area.** Each form, card, dialog, banner and footer has at most one
   light-filled primary (Render, Send, Bring in, Make, Done, Keep, Open), on the right.
   Safe choices sit left of it; destructive ones are danger (red text).
6. **Keys look the same everywhere.** A key is never typed into a label ("Drop Esc",
   "Shuttle forward (L)"): it shows as a key chip or in a tooltip, read live from the
   keymap, so it is right after someone changes their keys.
7. **Banners are one component.** Hold notices, Sync mode, AI preview, multicam,
   strays, generating, fast-track, the default-interface notice and anything new like
   them: `controls.Banner`, a 3 px tone stripe, a title and text (which wraps, so a long
   notice never holds its panel wide), buttons on the right, an optional close.
8. **Sections and rows are shared.** A group of settings has one section heading (title,
   reset or remove on the right) and rows of name · control · number · unit · keys. A
   Settings row is its name, what it covers in a few words under it where the name alone
   doesn't say (`subtitle`), its help, and a dim line saying the state of what it turns on
   where that can be missing or fail (`summary`), its control greyed while it is missing.

And always: no feature, action, key or setting is removed to tidy the look (a menu entry
may move to the place it belongs, never out of reach: see Menus); and no other editor's
look or name is borrowed.

## Tokens

Everything comes from the theme (`editbrain_shell/theme.py`); a panel reads it through
`self.ctx.theme` and draws again in `on_theme()`.

**Sizes** — `theme.size(name)`:

| Token | px | For |
| --- | --- | --- |
| `space_1` | 2 | between a control and its own label |
| `space_2` | 4 | between controls in a group |
| `space_3` | 8 | between groups; a panel's inner margin |
| `space_4` | 12 | between sections |
| `space_5` | 16 | around a dialog's content |
| `control_h` | 24 | a button's, field's or other control's height |
| `icon_button` | 26 | an icon button's side (`size="sm"` 22, `"lg"` 30) |
| `icon` | 16 | an icon's side |
| `header_h` | 30 | a panel header's height |
| `row_h` | 24 | a row in a list or a section |
| `radius_s` / `radius_m` / `radius_l` | 3 / 5 / 8 | fields and chips / buttons / cards and dialogs |
| `clip_radius` | 0 | the ends of a clip in the timeline (0 square; more rounds them so each cut shows) |
| `tab_corners` | 1 | a panel's tab's round corners: 1 its top right (a folder's tab), 2 both at its top |
| `tab_outline` | 1 | a line round a panel's tab and under those not showing; 0 none, the tab joined to its panel by its fill |
| `page_pill` | 0 | a page's tab: 0 a tab over the window's panels, 1 a button of its own, round at both ends |
| `drop_guides` | 0 | while a panel is dragged: 0 where it lands is tinted; 1 also buttons to drop it on, in the middle of the panel under it and along the page's edges |

A face of the shell (docs/second-shells.md) may lay its own values over these and the
colors below, on top of the theme chosen in Settings: Modern's and Workspace's are in
`theme.FACE_LOOKS`. A panel reads the tokens as always and follows.

**Fonts** — `theme.font(name)`: `ui` (Inter, shipped), `mono` (JetBrains Mono: timecode
and code), `small` (85%: what matters less), `label` (80%, upper case, semibold: a
section's title), `heading` (125%, semibold).

**Chrome colors** — `theme.color(name)`:

| Role | For |
| --- | --- |
| `surface` | a panel's body |
| `raised` | a control standing on it: a button, a card |
| `sunken` | a well: a field, a picture's surround |
| `line` / `line_strong` | a line between parts / a control's outline |
| `on` | a control switched on (its fill; a light line under it says on) |
| `primary` / `primary_text` | the one main button: its fill / its text |
| `danger` | an action that deletes or can't be undone: its text |
| `warn` / `ok` / `info` | a banner's stripe, a note; `warn` is also a status line's text while its work runs (`C.working`) (`info` is also the bin color of a sequence kept as it was in a travel copy) |
| `in_use` | a section header's dot: something in the section is set, seen while it is folded |
| `text`, `focus`, `selected`, `link`, `error` | text, the focused tab, a selection's outline, a link, a panel's error |

`thread` is Flow's: the cut's order through its cards, and the stretch of a clip a card uses. `playing`
is Flow's too: the ring round the card the record monitor's playhead is in.

**Meaning colors** stay as they are and are used only for what they mean: the monitor
colors (source, record), `splice`, `overwrite`, clips, caption cues (`clip_caption`, a
muted teal, so a cue is never taken for a clip or a title), sub-masters (`sub_master`, a bronze, outlined in `sub_master_edge`: whole when current, broken when out of date), meters, marks, markers, lock,
hold, compare and transcript colors, chosen edit points (a bar each side taken, in
`selected`; with several chosen, the watched one's in `text_bright`, so it reads at a
glance without a color of its own; while Trim shows both sides the source monitor shows
the sequence, so its outline takes `record_monitor`; in trim mode (edit points chosen) both monitors wear a band the outline's whole width in `trim`, the active one's solid and the other's fainter, and their tabs take `trim`: the one sign of the mode), and the paint tools' (`paint_clone` and the rest,
a stroke's bar in the timeline's paint drawer; `paint_group`, a group's bracket). **Content colors** are the picture's or the
document's own, not chrome: a script page's paper and ink, each take's tint, a marker's
color, keyframe colors, the black round a picture. Those may be literal, marked
`# data colour` where they sit in a style sheet.

## Controls

All in `editbrain_shell/controls.py` (imported as `C`, or `CT` where `C` is taken).
Each takes the panel's `ctx` and follows the theme. A control with a `command` runs that
action, shows its title and key in its tooltip, and opens its help on F1.

| Control | Use it for |
| --- | --- |
| `IconButton(ctx, command, icon=None, tip="", on_click=None, checkable=False, size="m")` | a command with an icon: headers, tool rows, section resets |
| `Button(ctx, text, kind="secondary", command="", on_click=None, key=True, menu=False)` | a command in words. One that opens a list of choices is made with `menu=True` and has a small chevron at its right, so it reads as a list (the source monitor's Picture and Sound, a bin's Sort and Arrange). `kind`: `"secondary"`, `"primary"` (one per area, right), `"ghost"` (no face until hovered: quiet actions), `"danger"`. `key=True` shows the command's key in a chip; a string shows that key (Enter in a form); `False` none |
| `Segmented(ctx, [(key, label), …], value, on_change, multi=False)` | every either/or and every small set of views (List / Frames, This use / Track, 1–4). Never a pair of checkable buttons, radio buttons or tool buttons. A worded segment squeezed narrow cuts its words short with …, its tip saying them whole |
| `Toggle(ctx, text, checked, on_change)` | a setting that is on or off (Bypass, Auto mark, Transcribe when ingesting). Not a checkbox |
| `NumberField(ctx, value, lo, hi, decimals, unit, step, on_change, width)` | a number; drag its label to scrub |
| `Slider(ctx, lo, hi, value, default, on_change, on_begin, on_end, decimals, step)` | a continuous value. `on_change(v, final)`: `final` False while dragging |
| `ParamRow(ctx, name, lo, hi, value, default, unit, decimals, on_change, keys, slider)` | name · slider · number · unit · keys, the row of rule 8 |
| `Section(ctx, title, open=True, actions=(), on_fold=None)` | a section heading with its actions (reset, remove) on the right; a click on the header folds it; `set_dot(on, tip)` marks it in use (`in_use`), `set_open(on)` folds it from code |
| `KeyChip(ctx, command)` | a key shown beside something, read live from the keymap |
| `Banner(ctx, title, text, tone, buttons=[(label, command or fn, kind, key)], closable, on_close)` | every notice across a panel (rule 7). `tone`: `info`, `warn`, `ok`, `danger`. The first button is the primary |
| `RangeSlider(ctx, lo, hi, values, default, on_change, on_begin, on_end, decimals)` | a low and a high value on one groove (a key's saturation, brightness, clip): drag a knob, or between them to move both; `on_change((a, b), final)`; with the two numbers shown beside it as a dim label |
| `SpanBar(ctx)` | how much of a range is done and where: `set((first, last), spans)` fills each span in the info color over a sunken track (an automatic mask's propagated frames). An indicator, not a control: progress of one whole job is a banner's progress bar |
| `Lit(ctx, text, colour, tip, checkable)` | a small lettered state button that lights in a meaning color: M, S, the automation letter |

Helpers that replace style sheets: `C.dim(label)` (dim text), `C.strong(label)`
(semibold), `C.heading(label, theme)` (a section label), `C.tone(widget, theme, "warn")`
(text in a theme color), `C.working(label, theme, on)` (a status line in the warning color
while its work runs, dim once it has ended), `C.link(button, theme)` (a flat link button), `C.fill(widget,
theme, "sunken")` (a background in a theme color). All follow theme changes.

## A panel's anatomy

```
┌ Tabs ─────────── header(): view controls ── fold ⋯ ┐  header_h, 30 px
│ Banner (when there is something to say)            │
│ Bar: the panel's commands, grouped                 │  control_h
│ Body: the panel's content                          │
│ Footer: settings left, safe actions, primary right │
└────────────────────────────────────────────────────┘
```

- **`header()`** returns one widget (a row of controls) or None. It holds how the
  panel is *viewed*: Segmented views, toggles, zoom, an icon button or two. It is asked
  for once and shown while the panel is the showing tab. Keep it narrow: a panel can be
  small.
- **`more_menu(at)`** shows the panel's own right-click menu at global point `at` and
  returns True; without it ⋯ shows the tab's menu. Built from ⋯ or a right-click in the
  panel, its `menus.Menu` gets "This panel" at its end by itself; a menu a list's own
  right-click shows passes `own=True` for it. A right-click handler with nothing under
  the pointer (a list's empty space, between a grid's buttons) calls
  `self.ctx.panel_menu(at)`, which shows the same menu ⋯ does: no right-click in a
  panel shows nothing, and none does something at once (a lane's right-click offers
  Clear this lane; it does not clear it).
- **The bar** holds what the panel *does*, grouped by subject with space between groups
  (`space_3`). The most used right-click entries are promoted here.
- **The footer** ends a form: settings on the left, then safe actions, the primary on
  the right; Delete-like actions are `danger`, away from the primary.
- Margins are `space_3`; between controls `space_2`; between sections `space_4`.
- A panel that is a form uses `Section` and `ParamRow`; a panel that is a list uses rows
  `row_h` tall.
- **A long form grays what doesn't apply.** Every section's header stays in its place;
  those that don't apply to what is chosen are grayed and folded, their tip saying what
  they are for (a sound clip's Transform); the rest are folded but the main one and any
  in use, each built the first time it opens, then kept. Which are open is
  remembered once someone folds or opens one. A folded section that holds something set
  has its dot (`set_dot`), its tip saying what (the Inspector).
- **A panel gives way.** It sits beside others (the Page beside the bins), so it never
  holds itself wider than 400 px: a label that can run long wraps (`setWordWrap`) or is
  cut short (`Ignored` width); a row of buttons is an `overflow.OverflowRow`, those
  without room going into a » at its end (the primary added `trailing`, always
  showing; `gap=` sets a group apart; `set_shown` in place of `setVisible`). Chips or buttons that must all show wrap onto more lines (`overflow.FlowLayout`); a scroll area of text never scrolls sideways (its labels `setMinimumWidth(1)`, long words given places to break). Never `setMinimumWidth`
  beyond what the panel cannot do without.
- Tools show over the bin area, from the tool strip. A panel used *with* the bins
  (clips dragged from a bin onto it, as the Page) is in `layout.BESIDE_KINDS`: it opens
  beside the bin area, never over it. Never leave a place with no way back: tools in a
  window without the strip keep their tabs and a Bins button.
- **Every panel can be moved and resized.** A panel moves by its tab (dragged, or its
  right-click ▸ Move to…); a tool under the strip by its strip button, dragged out; a bar
  of buttons, which has no tab, by Alt-drag or its right-click ▸ Move this bar
  (`Shell.move_entries` gives every menu the same Move entries). Every divider beside a
  panel moves, so no panel holds itself wider than 400 px (above).

## Menus

**Every command can be found, and every command has a home.** Any command runs by its
name from the command palette (Help ▸ Find a command…, Ctrl+K). The menu bar holds the
commands an editor would look for there: those that work on what is chosen, at the
playhead or on the active monitor, grouped by what they act on, in the order of the work:
File, Edit, Bin, Clip, Mark, Play, Sequence, Timeline, Effects, AI, Window, Help. A
command that is not in the bar lives where it is used:

- one that needs the thing under the pointer (this word, this marker, this track header,
  this cue) is on that thing's right-click;
- a tool's own controls (which mask tool, the brush, the matte view) are with the tool,
  on screen while it is up;
- a setting is in Settings; the bar keeps one only if it is changed while cutting
  (snapping, linked selection, proxies, what trim shows);
- moves and numbered selections are on their keys;
- a panel kind's own commands are all in its tab's right-click, under "<Panel> commands".

The bar keeps its shape:

- each command once (Window lists every panel, in Tools and Other panels, so a panel's
  command may be there a second time; a command given a choice, such as a sort order, is
  there once a choice);
- at most 16 entries at a menu's top and 12 in a submenu, and no submenu inside a submenu
  but a list of the user's own (saved layouts, saved keymaps, interface packages, plugin
  panels);
- an entry is 45 letters at most, short where its menu already says what it acts on, its
  full title on hover;
- AI holds what the production's AI policy governs (the Assistant, generation, dialogue)
  and the policy itself. Transcribing, finding speakers and finding faces are tools the
  policy allows at every level: they are in Clip, with what they are done to.

A new command goes in the bar (`Shell.menus`, or the timeline's `menu_groups`) if an
editor would look for it there; otherwise it is a panel kind's own, or it goes in
`actions.NOT_IN_BAR` with its home (a right-click place, the file whose control runs it, a
Settings row, its key, or that it takes arguments or is for scripts). `python/help_check.py`
looks each home up and holds the bar to its shape, so a command with no home fails.

Every right-click menu is `menus.Menu` (see the top of `editbrain_shell/menus.py`):

- every entry is a command (its title and live key shown, F1 on it opens its help);
- a command that can't be done now is grayed with the reason on hover (`why=`); one that
  never applies is left out;
- the order: a heading naming the thing, what is done most, edits, submenus by subject,
  the panel's own, then "Help on …" last;
- a choice that is a setting is ticked when set (`checked=`);
- a new place a script can add to goes in `menus.PLACES`.

Never a raw `QMenu`.

## Words

- One name for one thing, the same in a button, a menu, a tooltip and help: "Mark in",
  "Go to in", "Clear in and out"; the command's title is the name.
- Plain words, sentence case, no jargon a newcomer wouldn't know. An ellipsis (…) when a
  command asks something before it acts.
- No keys in labels (rule 6). No other editor's name, except to say which systems an
  export format suits, or which system a project is converted from (File ▸ Import ▸ Avid
  project…).
- Tooltips say what happens, briefly; the command's help says the rest.
- Text a person reads is written whole inside `tr()` (`editbrain.text`), its values by
  name, so it can be reworded and translated: `tr("{n} of {total} copied", n=n,
  total=total)`, never a sentence joined from parts. A count uses `trn()`.
  [text.md](text.md) has the rules.

## Dialogs

Ask with `ctx.ask(text, {key: label})` (the shell's standard ask), say with
`ctx.say(text)` (the status bar). A dialog of its own is `radius_l`, `space_5` round its
content, one primary on the right, Cancel left of it, never a native message box. (The
remaining hand-built dialogs are listed under Not yet below.)

## Busy

Work in the background shows in the activity indicator (`activity.py`, at the right of the
first window's status bar). When the shell itself can't answer for over a second (a
project opening, a long engine call), the **busy notice** shows over the main window: a
card in `raised` with a brain and an arc turning round it in `focus`, and what is being
done. It is drawn by a helper process (`busy_notice.py`), since a stuck shell can't draw;
the watchdog shows and hides it. Before a call that may take a while, set
`shell.doing = "Opening …"` (and back to None after) so the notice names it; otherwise it
says "Working…". Opening a project goes through `projects.opening`, which keeps
"Opening <name>…" until the shell has been free for 3 seconds, since a big project's
engine is still busy for a few seconds after the open. On macOS the helper is an
accessory, not an application of its own: it has no icon in the Dock, never becomes the
active application, and its notice is in every Space, over the shell full screen too.
Its windows are put in front without the process being made active, and don't hide
for its not being so.

The notice is a fault to fix, not a way to show progress. What only fills in a panel (a
band on the timeline, the render bar, rows under a card) is asked aside
(`aside.Aside`: a thread and a connection of its own, the answer handed back to the
shell's thread, only the newest asked for each thing), the panel drawn without it
meanwhile; at most a dim line in the panel says it is coming ("Looking in the other
sequences…"). Each wait of the shell's own thread is written to `waits.log` (`waits.py`)
and Help ▸ Show the slowest waits ranks them: the worst there is the next to move aside.

**Starting.** While it starts editbrain shows a splash, drawn by the same process: up
before any window (`busy_notice.begin`, from `__main__`), in the middle of where the main
window will be. It has the mark, the name and version, a line saying the stage ("Starting
editbrain…", "Reading projects and libraries…", "Opening <name>…", "Building the
windows…") and a bar of how far the start has got; each stage is named with
`busy_notice.say(text, step=…)`. The projects and libraries in the media locations are
read first (`Shell.inventory`: their own files, never a media folder), then the project is
opened, with no window up; the windows are then built once, on the
open project, and the splash goes when they have drawn (`Shell.started`). Nothing of the
shell's is shown undrawn or empty meanwhile. Work at start that needs the engine for more
than a moment goes on a thread of its own and says what it does through `say`, never on
the shell's thread. One thing is waited for at the card instead: a project's transcripts
still being read (`Shell.read_index`). They are read once on each machine, then only
those that change, so most starts pass straight through; on a machine's first start on a
feature the card says "Reading <name>'s transcripts: 4,210 of 18,841…" until they are in,
since reading them behind the windows made the first minutes of work slow. If the last project isn't to be opened (Settings ▸ General ▸ Open the
last project at start, off) or can't be, the list of projects (`startup.choose`) is the
first window shown, and the card steps aside for it. `shell.log` gets one line saying how
long each stage took (`starting.py`); `EDITBRAIN_START_PROFILE=<file> scripts/editbrain` also
writes where the shell's thread spent a slow start.

## Help and F1

Every visible control says what it is on F1: a control from `controls.py` with a
`command` does this itself; anything else is tagged with `help.tag(widget, command or
page)`. A new action has a title and a docstring (its help); a new panel kind has
`docs/help/panels/<kind>.md`.

## Painting

Painted surfaces (the timeline, monitors, bins in Frames, meters) take every color and
size from the theme at paint time, never from a value kept at build time, so a theme
change shows at the next paint. Track-header buttons are one style: outlined
`line_strong`, `radius_s`, lit in their meaning color when on.

## A panel's life

A panel is made again whenever a project opens or its file changes, and closed and
opened as people work, so nothing it leaves behind may call it later:

- keep its timers as attributes (`self.x_timer = QtCore.QTimer()`): the shell stops
  them when the panel closes or is made again;
- a call for a moment later (`QTimer.singleShot`) goes to something that is gone with
  the panel, or checks it is still open when it runs;
- its header widget is lent to the group's corner and given back when the panel
  moves; never keep it elsewhere or delete it yourself;
- a list of widgets kept across the shell (bars, banners) leaves out ones Qt has
  deleted (`shiboken6.isValid`).

## Checks that hold it

- `python/style_check.py` (in the suite): no style sheet with a literal color; hex
  colors and fixed numeric sizes may only fall, file by file
  (`python/style_baseline.json`; `--update` after taking some out). `theme.py`,
  `controls.py` and the icon drawings are exempt.
- `python/controls_check.py` and `python/panel_header_check.py`: the controls and the
  header protocol.
- `python/panel_lifecycle_check.py`: every panel opened by every route, made again,
  closed and opened, through layouts and a theme change, with nothing failing; and each
  narrows to 400 px (those not yet in `NOT_YET_NARROW`, a list that may only shrink). A
  new panel kind is in it without being named.
- `python/text_check.py` (in the suite): a marked text is whole and given the values it
  names; text not yet marked may only fall, file by file (`python/text_baseline.json`).
- `python/help_pages_check.py` (in the suite): every help page has its title and every
  link in it goes to a page. A second to run, after editing a page.
- A panel file is checked with `python -m editbrain_shell check my_panel.py` (it builds
  in under 100 ms and survives a theme change).

## Before you finish a change

- [ ] Sizes from tokens, colors from roles; no `setStyleSheet` with a color; no new
      literal sizes.
- [ ] Only controls from `controls.py`; either/or is a Segmented; on/off is a Toggle.
- [ ] View controls in `header()`; the right-click menu reachable from ⋯ and built with
      `menus.Menu`; the most used entries visible.
- [ ] At most one primary per area, on the right; destructive actions `danger`.
- [ ] No keys typed into labels; commands carry their keys and F1 help.
- [ ] Notices are a `Banner`.
- [ ] Redraws right after a theme change (`on_theme`).
- [ ] Nothing a person could do before has gone.
- [ ] The panel still works squeezed narrow beside another (400 px).
- [ ] New text is inside `tr()`; `text_catalog.py` run; `text_check.py` passes.
- [ ] `style_check.py` passes; take a picture (`scripts/ui_shots.py`) and look.

## Not yet

Built to the old pattern and waiting to be brought in: don't copy these.

- Sync's four steps (to become a stepper).
- The Inspector's rows: its own name, slider and number (to become `ParamRow`s; its
  sections are `Section`s now).
- Interchange's group boxes (to become two cards and a report).
- Settings' rows (to share the row layout).
- Hand-built dialogs: Takes, Latency, Export frame, Marker edit, Input color, Script,
  ComfyUI setup.
- The Mixer's level number (a spin box: it shows −∞).
- Track-header buttons are 16 px, not the brief's 18.
