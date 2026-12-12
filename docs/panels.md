# Panels and themes

One's own icons (files in `~/.config/editbrain/icons` drawn instead of the built-in ones, which always stay in the program) are in [help: Layouts and keys](help/tasks/layouts-and-keys.md#your-own-icons) and `editbrain_shell/icons.py`.

The shell (`python/editbrain_shell`) is one interface over the engine's API. Everything in it is a panel of some kind: the source and record monitors are panels like any other, and a panel written by anyone else has the same reach as the shell's own.

## A panel kind

How a panel should look and behave (the theme's sizes and colors, the shared controls, its header and ⋯, its menus) is in [docs/design-guide.md](design-guide.md): read it first.

A panel kind is a class registered with `registry.panel`, in a Python file:

```python
from PySide6 import QtWidgets
from editbrain import registry


@registry.panel("beats.count", "Beat count")
class BeatCount(registry.Panel):
    """How many beats the record monitor has passed."""
    keys = {"ctrl+alt+b": "beats.count.reset"}

    def build(self):
        self.count = 0
        self.label = QtWidgets.QLabel()
        self.on_theme()
        return self.label

    def on_event(self, event):
        if event.HasField("transport"):
            self.count += 1
            self.label.setText(str(self.count))

    def on_theme(self):
        self.label.setFont(self.ctx.font("mono"))

    @registry.panel_action("beats.count.reset", "Reset the beat count")
    def reset(self):
        """Start counting again from 0."""
        self.count = 0
        self.label.setText("0")

    def state(self):
        return {"count": self.count}

    def restore(self, s):
        self.count = s.get("count", 0)
```

The shell makes one of these for every panel of the kind a layout holds (`{"id", "kind": "beats.count", "title", "args"}`), and calls:

| Method | When |
| --- | --- |
| `build()` | Once. Returns the panel's Qt widget. |
| `on_event(event)` | For each of the engine's state events (`editbrain.v1` stream `Event`: status, transport, project, view, preference), in order. The shell has one subscription and passes it down; a panel never opens its own. |
| `on_theme()` | When the theme or the panel's text size changes. `ctx.theme` has the new values, `ctx.font()` the text size; the widget is repainted after. |
| `state()`, `restore(s)` | Around a rebuild (its file saved, or Reload): what it carries across, as JSON. |
| `on_resizing(resizing)` | `True` when a drag starts that resizes the panels, `False` when it ends. A panel that is slow to resize, like one the engine presents a picture into, can blank meanwhile and take its new size once, on the drop. The monitors go black. |
| `close()` | When it goes. |

`self.ctx` is what a panel may use:

| | |
| --- | --- |
| `engine` | The Python client (`editbrain.client.Engine`) |
| `theme` | `color(name, alpha=None)`, `font(name)`, `size(name)`, by the names below |
| `font(name="ui")` | A theme font at this panel's text size: what it draws text with. Its widget is given the `ui` one, so Qt's own widgets in it follow |
| `monitors` | `{"source", "record"}`: what each monitor plays (`target`, `sequence`), its `frame`, `end`, `rate`, `timecode_start`, marks (`mark_in`, `mark_out`, flicks) whether it is `moving` and its `speed` (num, den: a fraction of 1x, negative backwards); `timecode(frame)`, `duration(frames)` and `marks()` (frames) say them |
| `args`, `set_args(**args)` | This panel's own settings, kept in the layout and back with it |
| `panel` | Its place in the layout: id, kind, title, args |
| `say(text)` | A message in the status bar |
| `key_text(action)` | The key an action is on, as menus show it (`""` for none) |
| `ask(text, choices)` | Ask the user to choose (`{key: button text}`, Cancel added): the key chosen, or `None` |
| `pick(title, text, items, current=0)` | Ask the user to pick one of `items` (texts) from a list: the one picked, or `None` |
| `tip(text, widget=None)` | A tip at the mouse for a moment (just below a monitor's picture rather than over it: covering one holds the interface 80 to 110 ms), and the message in the status bar |
| `open_panel(id, kind, title, **args)` | Open another panel as a tab beside this one, or bring it forward if `id` is open; returns it. Added in place: nothing else is built again, and the monitors keep their picture |
| `set_title(title)` | This panel's tab title, kept in the layout |
| `show_in_tab(text, colour=None)` | What the panel shows, after its title on its tab ("Record · Reel 1"), in theme color `colour` (a name) if given; shown only, not kept in the layout; "" for the title alone |
| `button_bar(name="bar", default=None)` | A bar of buttons for this panel, a widget to put in it (see Toolbars and buttons) |
| `run(action, **args)` | Run a shell action by name, as its key would, with this panel focused; a problem is said, not raised |

Names are the plugin's own: `plugin.name` for a kind, `plugin.…` for its actions. Plain names (`monitor`, `bin`, `timeline`) and `editbrain.` are the shell's.

An action (`@registry.panel_action(name, title, repeat=False)`) runs from keys, menus, the command palette (Ctrl+K) and scripts like every other, on the focused panel of its kind, or else the first one open; with `repeat`, a key held down runs it again (as a step does), else once a press. Its method's docstring is its help text, which Help and F1 show: the checker fails an action without one. `keys` are the kind's default keys, in its own keymap section; a change to that section in the keymap wins over them, and with a panel of the kind focused its section is tried first, then `anywhere`.

Every command has a home (docs/design-guide.md, Menus). A kind's actions are in its tabs' right-click menu ("Beat count commands"), each with its key, so a panel's own need nothing more; a kind may also group some for a menu of the menu bar (`menu_groups` on its class, as the timeline does for the Timeline menu, and `menu_more` for the rest of its tab's list). The shell's own actions (`@action` in `editbrain_shell`) each go in the menu bar if an editor would look for them there, or in `actions.NOT_IN_BAR` with their home (a right-click place, the file whose control runs it, a Settings row, a key, or that it takes arguments), in the same commit; `python/help_check.py` looks each home up and fails on a command with none.

A panel's own right-click menus are built with `editbrain_shell.menus.Menu`, so they work as every other: `m = menus.Menu(self.ctx, "beats.grid", "Beat · 12", help="panel/beats.count")`, then `m.command(name, title=None, why=None, checked=None, **args)` for each command (its key shown, F1 its help, `why` graying it with the reason on hover, `args` given to it), `m.sub(title)` for a submenu, `m.do(title, fn)` for an entry that is not a command (a color swatch), and `m.exec(global_pos)`, which focuses the panel clicked and puts *Help on …* last. To add a command to any menu, the built-in ones included, register it for its place:

    registry.menu_entry("timeline.clip", "beats.count.reset", "Reset the beats here",
                        when=lambda thing: len(thing["items"]) == 1)

shown with its key before the menu's Help line, when `when(thing)` (what was clicked: `{"items": [...], "at": flicks}` for a timeline clip) says so. The places are listed in `menus.PLACES` (`timeline.clip`, `timeline.lane`, `timeline.ruler`, `timeline.transition`, `timeline.header`, `monitor.picture`, `bins.tree`, `bin.row`, `bin.empty`, `mixer.strip`, `projects.project`, `output.job`, `output.preset`, `markers.row`, `keyboard.command`, `colour`, `title`, `help`, `buttons.button`, `panel.tab`, `page.tab`, `screening`, and a panel kind's own). A plugin file loaded again takes its entries back first.

`scrolls = True` on a kind of controls (a form, a row of sliders) puts its widget in a scroll area: made smaller than it needs, it scrolls rather than crush. A panel that shows a picture or a list scrolls itself and leaves it False.

A drop on a panel's tab goes to the panel if it has `can_take(mime)` saying yes: then `take(mime)` gets it (a bin takes files, and media dragged from the Project media tab).

## The keymap

The keys are kept in the `shell.keymap` preference as changes over the default keys, so a key added to the defaults later reaches everyone who has not changed that key:

    {"changes": {"anywhere": {"ctrl+shift+p": "editbrain.go_to_end", "g": null},
                 "bin": {"f5": "bin.stack"}}}

The default keys are a preset, Avid's unless the keymap names another in `base` (`"avid"`, `"premiere"`, `"resolve"`; `actions.PRESETS`, the last two made in `key_presets.py`): `{"base": "premiere", "changes": {}}` is Premiere's keys unchanged. A preset's section for a panel can take a key the panel binds itself off, so the key means there what it means anywhere. `shell.keys_avid`, `shell.keys_premiere` and `shell.keys_resolve` start from one; `shell.export_keymap` and `shell.import_keymap` (arg `path`) write and read the keymap and the named ones as a file. `python/key_presets_check.py` holds every preset's keys to actions there are, and the lists in `docs/keys-and-mouse.md` to the presets.

A section is `anywhere` or a kind of panel; a key is its modifiers (in the order ctrl, alt, shift, meta) then its name, joined by `+`: letters, digits and punctuation by their key (`shift+[`, not `{`), `f1`…, `space`, `enter`, `escape`, `arrowleft`…, and the number pad's `num0`…`num9`, `numenter`, `numplus`, `numminus`, `numstar`, `numslash`, `numdot`. A binding is an action's name, or `{"action", "args"}`; `null` takes a default key off. A keymap written whole (sections of keys, as kept before) is still taken, and kept as its changes from then on.

The keys in use, the defaults with the changes made, are in `shell.keys` for scripts to read; the actions, with their titles, in `shell.actions`; named keymaps in `shell.keymaps`. The shell action `shell.set_keymap` (arg `changes`) puts changes in use at once and keeps them; setting the preference does the same, taking effect when the engine's echo of it reaches the shell. The Keyboard panel (`kinds/keyboard.py`) sets the keys through that action, so the shell has them as the change is made, and otherwise reads these preferences alone.

Another program runs a shell action through the engine (`editbrain_shell/requests.py`): it sets the preference `shell.request.<id>` to `{"action": name, "args": {...}}`, the shell runs it at once and answers in `shell.reply.<id>` (`{"ok": true, "result": ...}`, or `{"ok": false, "error": "..."}`), and the asker removes both. `requests.ask(engine, name, **args)` does all of it, raising the shell's reason when it refuses (an answer takes about 30 ms). The AI connector works this way. Actions mainly for it, each also in the Help menu or there for scripts: `shell.selection` (what is chosen in each panel, as engine ids: the timeline's items with its sequence, each bin's clips and sequences, the Bins tree's; and the focused panel), `shell.screenshot` (args `path`, `window`: a PNG of the window as the screen shows it, the monitors' pictures in it; its path given) and `shell.restart` (the shell started again in a new process, shell code changed since used, the engine, project and layout carrying on; refused while playing).

## Where panel files go

The shell loads every `.py` file not starting with `_` in:
- its own `kinds/` folder;
- `~/.config/editbrain/panels`;
- each folder listed in the `shell.panel_paths` preference (a list of paths).

A kind registered by a file outside `kinds/` is a plugin's: Window ▸ Other panels ▸ Plugin panels lists each by its title as the menu opens, and the command palette as "Panel: <title>" (`actions.plugin_panels()`). Both run the shell action `window.plugin_panel` (arg `kind`), which brings that kind's panel forward, or opens one beside the bins if the layout has none, as the Window menu's own panels open; a script asks for it the same way (`requests.ask(engine, "window.plugin_panel", kind=...)`).

A file saved while the shell runs is loaded again. Every panel of its kinds is then rebuilt in place, its `state()` carried across, in about 100 ms. The engine is not touched: a monitor plays on through it.

While a monitor plays, nothing the user does resizes one. Each resize of a window the engine presents into holds up the interface, so a drag would stutter, and a screening would be interrupted by a border moved by accident. So while playing:
- dividers don't move, and a tip at the mouse (below the monitors, never over them) says "Stop play to resize";
- a panel's tab doesn't drag, and full screen is refused;
- the windows are held at their size, so the window manager doesn't resize or maximize them. The window manager is told the size in the display's own pixels (`editbrain_shell/xhints.py`): at 150% Qt's rounded figure was a pixel off, and the window moved a pixel each time play started, stalling the pictures 5 to 9 refreshes;
- a layout set by a script is used once play stops.

What happens inside a panel is free while playing: a timeline scrolls and zooms, a meter redraws.

Errors are caught per panel:
- If a file fails to load, its panels show the error in their place, with a Reload button.
- If a panel raises in `build`, `on_event`, `on_theme` or `restore`, that panel shows the error in its place.

Either way, the rest of the interface carries on.

## Checking a panel file

```
PYTHONPATH=python:python/editbrain_api .venv/bin/python -m editbrain_shell check my_panel.py [--engine]
```

The checker loads the file on its own, with no window shown, and checks:
- its names are the plugin's own, and its actions' names are the plugin's and not the shell's, none twice;
- each action has a title and its help text (a docstring);
- its keys are written as keymaps write them, and run actions there are;
- it builds a widget;
- it takes a burst of 1,000 engine events and a theme change;
- its state is JSON and restores into a new one;
- it closes.

It also gives the time each step takes. Building should take under 100 ms, and an event under 1 ms, so many panels keep up with 30 playhead updates a second. Its engine is a stand-in that refuses every call. With `--engine` the panel gets the running engine instead, and what it does there is done.

A shell run with `EDITBRAIN_CHECK` set in its environment (the repository's checks set it, and the shells they start inherit it) has nobody to answer a question: a dialog waiting for an answer is canceled within a fifth of a second, a `FAIL` line names it and its text, and the process exits failed. A check that expects a question answers it through `Shell.answers`, which `Shell.ask` takes before showing anything.

## Themes

A theme is colors, fonts and sizes by name, and nothing else. The shell draws its tabs, dividers and bars from those values, and every panel draws with them, so a theme recolors a third party's panels too, and cannot break a layout. A theme change takes about 20 ms, repaint included.

```json
{"name": "warm", "colors": {"window": "#201c18", "focus": "#d89a5a"}, "fonts": {"mono": ["DejaVu Sans Mono", 10]}, "sizes": {"divider": 6}}
```

A theme names only the values it changes; the rest are the built-in `dark` theme's. The `shell.theme` preference picks the theme:
- the name of a file `~/.config/editbrain/themes/<name>.json`, which is used again as soon as it is saved;
- or a theme object itself;
- or nothing, for `dark`.

Settings ▸ Interface colors changes them without writing a file by hand: every color with its swatch (click to pick; the interface follows as you pick, Cancel puts it back), what it colors, and Usual to put it back. A change is kept in a theme file of your own: the one in use if it is yours, else `My colours`, made from the theme in use and chosen. Save as a new theme copies the theme in use under a name; the built-in `dark` never changes. The picker's custom colors are kept in the `shell.custom_colours` preference.

A wrong theme is refused, saying why, and the theme in use is kept. Every value, with its default and what it colors, is in the `shell.theme_values` preference, for scripts and theme editors.

Colors: `window`, `base`, `base_alt`, `button`, `button_edge`, `text`, `text_dim`, `text_bright`, `highlight`, `edge`, `bar`, `tab`, `tab_text`, `tab_selected`, `tab_selected_text`, `tab_hover`, `page`, `page_text`, `page_selected`, `page_selected_text`, `page_hover`, `menu_bar`, `focus`, `link`, `divider`, `divider_hover`, `drop`, `track`, `track_line`, `playhead`, `marks`, `marks_text`, `progress`; the timeline's `lane`, `lane_edge`, `header`, `header_text`, `header_on`, `ruler`, `ruler_text`, `clip_video`, `clip_audio`, `clip_text`, `clip_edge`, `waveform`, `level`, `selected`, `snap`, `mute`, `solo`, `source_on`, `transition`, `transition_text`; the meters' `meter`, `meter_warn`, `meter_over`; the Keyboard panel's `key`, `key_transport`, `key_marks`, `key_editing`, `key_bins`, `key_timeline`, `key_shell`, `key_other`; the buttons' `icon`, `splice`, `overwrite`, `trim`, `marker`, `source_monitor`, `record_monitor`, `proxy_warning`, `button_on`; the sound items' `pan`; a bin's stacks' `stack`; and `error`. `editbrain_shell/theme.py` (`COLORS`) says what each colors.

Fonts (`[family, points]`; `""` and `0` are the desktop's): `ui` (the desktop's to start), `mono` (`monospace`, 9).

Sizes (pixels): `divider`, `tab_radius`, `page_radius`, `bar_height`, `readout_height`.

## Settings

Every setting is in one place: the Settings window (Ctrl+, or Edit ▸ Settings…), by area (General, Project, Editing, Timeline, Media and ingest, Playback, Render cache, Sound, Plugins, Color, Output, System analytics, Generative AI, Keyboard, Appearance and scale, Interface colors), with Find over every area. Each row says what the setting does and changes it at once; its tooltip names the preference or engine command a script sets it with, and the window follows changes made anywhere else as they come on the state stream. `shell.settings` opens it from scripts (`area`, `find`).

The rows are `editbrain_shell.settings.settings()`. A new preference or engine setting gets its row in the same commit: `python/settings_check.py` reads the shell's code for every preference it reads or writes, and the engine's settings (`crates/engine/src/settings.rs`) for every field, and fails on any no row reaches (those that are not settings, like a published list or a value measured on this machine, are in `settings.NOT_SETTINGS` with why). The check reads the shell's own code only: a third party's panel keeps its settings in its args, or in preferences under its own name, and has no row there yet.

## Toolbars and buttons

Every button is an action's (`icons.ICONS` names a drawing for each that suits a button; `icons.NOT_BUTTONS` says why the rest have none, and the buttons check fails on an action in neither). The drawings are the signed-off icon sheets', in the theme's colors (`icon`, `marks`, `splice`, `overwrite`, `trim`, `marker`, `transition`, `source_monitor`, `record_monitor`, and `button_on` behind one that is on).

A bar of buttons is plain data, kept in the layout so each layout has its own: `{"across", "down", "size": "small" | "medium" | "large", "labels": "none" | "keys" | "names", "slots": [...]}`, a slot holding an action's name, `""` (empty), `"-"` (a divider) or `"which"` (the monitor letter: S or R in the active monitor's color). The main window's top and side toolbars are its window's `toolbars` (with `toolbar_state`, Qt's own record of where they are docked), each with its `area`: an edge, or `"timeline"`, parked in the toolbar band, a `toolband` panel (`kinds/toolband.py`, id `toolbar_band`) right above the timeline and as wide as it, which the layout has only while a toolbar is parked there (`shell.toolbar_area` puts one; Qt's state is not used then, the edges coming from each toolbar's area). The monitor buttons are a `buttonbar` panel (id `monitor_buttons`, args `bar`), in a group with no tabs; `layout.place_bars` keeps them right under source and record, exactly as wide (record alone when the monitors are apart), and the band above the timeline, on every layout the shell applies, so a drag or an old layout cannot leave them elsewhere. A panel of any kind gets a bar of its own with `ctx.button_bar(name, default)`: a widget (`buttons.Bar`) to put where the panel wants it, its buttons kept in the panel's args under `name` (`default` until changed, and put back from its right-click menu; with none, six empty slots across), customized as every bar is. Window ▸ Toolbars shows and hides them (`shell.toolbar_top`, `shell.toolbar_side`, `window.monitor_buttons`); the Buttons panel (`shell.buttons`) lists every button by group, and while it shows the bars are customized.

## Interface packages

The whole interface (the layouts, keys, theme and colors, text sizes, monitor guides, every setting outside Settings' Project area, and your own panels, themes and icons) can be saved as one file and loaded again: Window ▸ Interface ▸ Save the interface as a package… and Load an interface package. Packages are `<name>.ebinterface` files in `~/.config/editbrain/interfaces` (a zip of `interface.json` and the files), to keep, move to another machine or give to someone. Left out: what belongs to the machine (panel folders, the interface size, the cache, the transcription tools' folder) and editing state (patching, track selections).

Loading a package first saves what was there as a package in `interfaces/backups` and moves your own panel, theme and icon files there (never deleting them), so any load can be undone by loading that backup. A package made on another machine that brings panels asks first, naming them: a panel is a program.

**editbrain default** is the one built-in package, the interface as first installed, which nothing can change. `scripts/editbrain --default`, or Window ▸ Interface ▸ Start the default interface, starts the shell on it, fresh every time: it reads and writes its interface settings under names of its own (`default_interface.…`), loads only the built-in panels and icons, and never touches your own. The menu bar says so, with **Back to my interface** and **Make this mine** (your own saved as a package first). `python/interface_packages_check.py` checks it over a deliberately broken interface. The code is `python/editbrain_shell/interface.py`.

## Interface size and text size

With the desktop at 100% on a big screen everything is small, and the desktop's own fractional scaling costs the monitors their timing. editbrain has a size of its own instead:

- `shell.scale` (Settings ▸ Appearance and scale ▸ Interface size): the whole interface at 100, 125, 150, 175, 200, 250 or 300 percent: text, controls, track heights, icons and the mouse pointer, a third party's panels too. The monitors' pictures stay drawn at the screen's own pixels. Qt fixes its scale when it starts, so a change starts the shell again in its own process (under a second here), the engine, the project and the layout carrying on; while playing it waits until play stops. Windows' places in the layout are kept in the screen's pixels, so they stay put across sizes. A `QT_SCALE_FACTOR` set before the shell starts is left as it is.
- `shell.text_size` (a panel's tab right-click ▸ Text size: Larger, Smaller, The usual size): `{kind: percent}` of the interface's text, from 70 to 200%, for every panel of a kind (a bin's is `bins`): the bins, the timeline and Help, or any panel kind, a third party's included, through `ctx.font()`. Used at once. The timeline's headers, ruler, buttons and its tracks' usual heights grow with its text; heights set by hand stay.

Both are in Settings ▸ Appearance and scale too, kept per machine in the engine's preferences, and set from scripts with `SetPreference`.

## Projects

Projects and libraries are a window of their own (`editbrain_shell/projects_window.py`, File ▸ Projects and libraries…, Ctrl+O), never over the bins; the open project's files are the Project media tab (`kinds/project_media.py`), a tab in the bin row shown only when asked. Both show one engine query each (`GetProjectsAndLibraries`, `GetProjectMedia`) and join nothing: their design is [projects-and-media.md](projects-and-media.md). The project actions (`editbrain_shell/projects.py`: `project.new`, `project.open`, `project.close`, `project.save`, `project.save_as`, `project.duplicate`, `project.rename`, `project.trash`, `project.add_folder`, `project.remove_folder`; and in `editbrain_shell/deletes.py`, `project.trash_with_media` and `media.trash`, the careful deletes, whose dialogs are built from the engine's dry runs) take what they need as arguments (a name, a folder, a path) and ask with a dialog only for what is missing, so a script runs them as the window does. They act on the project chosen in the window when it is the one focused, else on the open one.

When another project opens, the bins of the one before are closed (their ids mean other things now); save as and rename keep them, the project the same. The windows' title names the open project. With no project open at start, the shell opens the last one again, or lists the projects to choose from, as the `shell.startup` preference says (`"last"`, the default, or `"projects"`; Settings ▸ General ▸ Open the last project at start). Either way the project is opened before the windows are built (`Shell.open_at_start`), under the start-up notice (docs/design-guide.md: Busy), and `shell.log` gets a `start:` line with each stage's time.

## Bins

The Bins panel (`bins`) holds the project's folders and bins; a bin (`bin`, args `{"bin": id}`) lists its clips and sequences. Both are the engine's objects, so every change is an edit, undone like any other and seen by every client:

| Object | Properties |
| --- | --- |
| `editbrain.folder` | `editbrain.name`, `editbrain.parent` (its folder; none at the top), `editbrain.trash` (true on the project's Trash) |
| `editbrain.bin` | `editbrain.name`, `editbrain.parent`, `editbrain.contents` (clip and sequence ids, in order) |

A new bin or folder goes into the chosen folder (beside the chosen bin), its name open to type. Dragging bins and folders onto a folder moves them there, one undo step; a folder never goes inside itself. Delete asks first, then moves the chosen bins and folders into the Trash, a folder made the first time; Ctrl+Z brings them back. Taking clips out of a bin leaves them in the project and in any other bin. Double-click a bin (or Enter) to open it as a tab beside the Bins panel; it can be dragged anywhere, like any panel, and comes back with the layout.

A group of tabs folds (`shell.fold_panel`, args `panel`: a panel's id, else the one under the mouse or focused, and `folded`: true, false, or neither for the other way; `shell.fold_bins` is the same for the Bins panel): what stands for the group in its splitter is hidden (the group, or the stack it is the showing side of) and a strip (`maximize.PanelFold`) stands where it was, the header's height wide or tall, its panels' names along it, the next part showing beside it taking the rest (`Shell.fold_group`). A group folds beside something showing in its splitter. The last one showing folds only where its splitter sits in one that runs the same way with something showing beside it (`Shell.fold_outer`: the bin area beside the monitors): the inner splitter closes to its strips, how long it was kept on it (`closed_from`) for opening and for the layout, and the part beside it in the outer one takes the room. Anywhere else the last one showing stays. It opens when a name on the strip is clicked (that panel showing), when a panel in it is asked for (`show_panel`, `bring_forward`), when the other side of its stack is asked for, and when nothing is left showing beside it (the last bin beside the folded Bins list closed). Playing, a fold or an opening in a splitter that holds a monitor is refused, as any resize of a monitor is. Folded is a view state the layout keeps: `"folded": true` on the entries of the group's panels, the split's sizes those of the group open. The strip keeps the group's share of its split, not a pixel size, so a window resized meanwhile, or a layout folded again before its window has settled, opens it to the same share. The dividers above the fold are set again as they stood when it folds: a splitter told its sizes while a part was at its least width keeps the share it was told, and would give that back once the fold lowers the least. A panel maximized leaves folded groups and their strips as they are.

A bin starts with the columns Name, Duration, Tracks and Color. Right-click its header for the rest (Start, End, Mark in, Mark out, Size, Rate, Reel, Made, Media) and the project's own fields; New field makes one. Click a column's title to sort by it, again for the other way. Columns, their order, widths and the sort are kept as the bin's view:

| Setting | |
| --- | --- |
| `bin.columns` view value, on the bin | the columns shown, in order: `"name"`, `"duration"`, `"tracks"`, `"color"`, `"start"`, `"end"`, `"mark_in"`, `"mark_out"`, `"size"`, `"rate"`, `"reel"`, `"created"`, `"online"`, and `"field:<key>"` for a field |
| `bin.widths` view value, on the bin | `{column: pixels}` |
| `bin.sort` view value, on the bin | `[column, descending]`; none, the bin's own order |
| `editbrain.fields` property, on the project | the fields made for bins: `[{"key", "name"}]` |
| `editbrain.field.<key>` property, on a clip or sequence | its value for that field (typed into the bin, in place) |
| `shell.ingest_library` preference | the library files dropped onto a bin are ingested into; else `<project> media` beside the project |

A clip's duration, tracks, start, size and so on come from the engine's `GetClips`, read from the catalogs without opening the media (a bin of 300 clips in about 15 ms). A clip whose media is missing shows red, and why in its tip.

A bin shows as a list or as frames (List and Frames on its toolbar, or the Bin menu). In frames each clip shows its bin frame, a still: the frame at its `editbrain.thumbnail` view value (set to its mark in with Ctrl+Shift+T), else its first. Frames are placed freely: a frame dragged near another snaps edge to edge, the snap gap apart, or in line with it; held N, it goes where it is put. Several chosen frames move together. The slider on the toolbar (or Ctrl+wheel) sizes every frame and the arrangement with them; dragging a chosen frame's corner gives that frame its own size. Frames new to the bin go to the next free places in reading order. Frames and list share the selection.

| Setting | |
| --- | --- |
| `bin.mode` view value, on the bin | `"list"` (the default) or `"frames"` |
| `bin.places` view value, on the bin | `{id: [x, y]}`: each frame's place, in frame widths from the bin's corner |
| `bin.sizes` view value, on the bin | `{id: scale}`: frames given a size of their own, as a share of the bin's |
| `bin.frame_width` view value, on the bin | its frames' width, 80 to 480 px (160 to start) |
| `editbrain.thumbnail` view value, on a clip | its bin frame, flicks into the clip: kept in the project, never an undo step |
| `bin.snap_gap` preference | the gap frames snap to, pixels (8 to start) |
| `bin.stacks` view value, on the bin | `[{"ids": [top, ...], "name"?, "billboard"?}]`: its stacks, top first; a billboard is `{"color": "#rrggbb"}` or `{"clip": id}` (a clip of the stack), its text the stack's name |

A frame dropped on another stacks under it (Ctrl+G stacks the chosen frames on the first of them in reading order). A stack is only an arrangement of that bin: its clips stay ordinary clips, and the same clip elsewhere is not stacked there. It sits in its top frame's place, showing how many it holds, and takes its top frame's name unless given one (F2). Opened (its count clicked, a double-click, or Enter), its frames lie over its neighbors: one chosen closes it again, and it then shows how many of its frames are chosen. A frame double-clicked in it, or chosen in it and then Enter, loads into the source monitor; Alt+→ and Alt+← load its frames in turn without opening it, for going through takes. Dragged within it, a frame moves in its order; dragged out, it leaves the stack, placed where it is dropped; Ctrl+Up makes the chosen frame the top. A stack left with one frame is a plain frame again. In the list, a stack's frames follow its top, folded away until its arrow is clicked. Delete on a closed stack takes all its frames out of the bin.

What a clip holds besides its tracks shows on its frame as small icons along the bottom of its picture, one for each kind it holds (notes, documents, images, and other kinds, a plugin's, together), each with its count; a kind it does not hold shows nothing. An icon clicked opens those things over the neighbors: notes with their text and time (or "whole clip"), documents by name, images as pictures. Double-clicked (or chosen and Enter), a document opens in its application, an image full size, a note at a moment loads its clip into the source monitor there. F2 changes a chosen note, Delete removes the chosen things (one undo step), Escape closes them. Files and links dropped on a clip's frame are held by it as one undo step: images copied into the project (`PutFile`, up to 64 MB), anything else linked as a document where it is; media dropped there is still ingested as new clips. Ctrl+Alt+N notes the chosen clip, typed in place: at its mark in, or for the whole clip if it has none. The list has Notes, Documents and Images count columns and a Note column (its first note), in the header's menu; a count clicked lists them to open.

A subclip is a clip that plays part of another: Alt+S makes one of the source monitor's clip between its marks, into the bin used last, after its clip (with a bin focused, of the chosen clip); an unmarked end is the clip's own. A frame Alt-dragged leaves a copy where it is dropped, a subclip of it with its marks. A subclip's frame is its in point; it plays, marks and edits as its range alone; the list's "Subclip of" column names its clip, and Find the clip (the subclip's right-click) chooses it. A subclip of a subclip plays the first clip.

Sequences and their formats (the Sequence menu): New sequence (Ctrl+Shift+N in a bin) asks for a name and a format, from the engine's presets (HD, UHD, 720, DCI 2K and 4K, vertical 9:16, 4:5, square) or a size of one's own (even on both sides), a frame rate the preset is made at (the one chosen stays if the preset has it, else the preset's usual one) how media of another size is placed, and its color (Rec. 709, or HDR as Rec. 2100 PQ or HLG), the dialog starting from the engine's format for a new sequence (GetNewSequenceName: that of the sequence in the record monitor, else of one in the source monitor, else the format used last on this machine), so a sequence made beside another can be cut with it; the sequence goes into the bin used last with V1, A1 and A2, loaded in the record monitor, as one undo step. Sequence settings changes the record monitor's sequence's name and format, as one step, its rate fixed (shown, not changeable) once it has items. When the first clip goes into an empty sequence of another size or rate (a splice, an overwrite, a storyboard or a drop), the engine's edit replies that it is to be asked (engine.md, A command that has a question) and the shell asks once: Match makes the sequence the clip's size and rate (its own undo step, before the cut), Keep leaves it, Always match and Always keep answer for every time after (the `shell.match_first_clip` preference, set back in Settings ▸ Editing); put away, nothing is cut. Match sequence to clip does it by hand, from the source monitor's clip, else the one chosen in the bin used last, refused saying why if the rate would change under items. These are the shell actions `editbrain.new_sequence` (args `name`, `size`, `rate`, `fit`: given a size and rate, no dialog), `editbrain.sequence_settings` (args likewise) and `editbrain.match_sequence_to_clip` (arg `clip`). A cut from a source of another rate is rounded to whole frames of the sequence.

Storyboard editing: Alt+V splices and Alt+B overwrites the chosen clips into the record monitor's sequence one after another, from the record in (else the playhead), each from its marks (an unmarked end: the clip's own), through the patch and the track selectors, as one undo step (the engine's `Storyboard`). As frames they go in reading order (a stack gives the frames chosen in it, in its order; its top if only the stack is chosen); as a list, in the list's order. Dragged out of the bin onto the timeline, they go in where dropped (snapped to an edit point or the playhead near it, with snapping on), spliced, or overwritten with Ctrl held at the drop. This is the shell action `editbrain.storyboard` (args `clips`, `kind`, `at`), for any panel or script.

The pictures come from the engine's `GetThumbnails`, made in the background from the smallest proxy that has the frame and kept in the library, so a bin opened again shows them at once.

Double-click a clip (or Enter) to play it in the source monitor, a sequence in the record monitor. Files or folders dragged from the desktop onto a bin are ingested and come into it as clips as each is done; clips dragged from another bin are added to it.

## The timeline

The timeline shows the record monitor's sequence: picture tracks above, the highest first, then sound tracks from A1; each item named for its clip; a timecode ruler with the record in and out each as a fine upright with a small arrow pointing into the marked stretch (hover one for its timecode; each has its own color in Settings ▸ Interface colors), a fine line from each down through every track and the marked stretch tinted across them (an in or an out alone shown alone); the playhead through every track. Click or drag in the ruler to move the playhead.

Its settings are preferences and view values, so a script sets them as the timeline does:

| Setting | |
| --- | --- |
| `timeline.follow` preference | `"page"` (the default) or `"scroll"`: while playing, the view moves on a page as the playhead reaches its edge, or the playhead goes across to the center and holds there while the timeline moves under it |
| `timeline.zoom_presets` preference | `{"medium", "close"}`: the span each zoom shows, in flicks (30 s and 2 s to start) |
| `timeline.waveforms` preference | `false` turns sound items' waveforms off (drawn on tracks 30 px or taller) |
| `timeline.color_by` preference | `"track"` (the default): items take their track's color; `"clip"`: their clip's, where it has one |
| `timeline.snap` preference | `false` turns snapping off while moving (on by default) |
| `timeline.snap_px` preference | how near, in pixels, a snap takes hold (8 to start) |
| `timeline.heights` view value, on the sequence | `{track id: pixels}` |
| `timeline.tracks_off` view value, on the sequence | the tracks whose selectors are off (every track's is on to start) |
| `timeline.track_sets` view value, on target `1 << 48` (the project's) | the saved track selections: `{"1": {"tracks": ["V1", "A1"], "patch": {"A1": "A3"}, "source_off": []}, ...}` |
| `timeline.patch` view value, on the sequence | `{source track: record track id}`, 0 for none: where the source monitor's clip's tracks go (the rest as the engine patches them) |
| `timeline.source_off` view value, on the sequence | the source tracks turned off: not cut in |
| `shell.match_first_clip` preference | the first clip of another size or rate into an empty sequence: `"ask"` (the default), `"match"` (the sequence takes the clip's size and rate) or `"keep"` |
| `shell.new_sequence` preference | the format a new sequence was last made in: `{"size", "rate", "fit"}` |
| `shell.unpatched` preference | a source track with nowhere to go: `"leave_out"` (the default), `"add"` (record tracks are added for it) or `"ask"` (each time) |
| `editbrain.color` property, on a track | its color (`"#b85450"`); right-click a track's header to set it |
| `editbrain.off` property, on an item | `true`: turned off, kept in place, neither seen nor heard (Shift+D, Ctrl+Shift+D for only this one, or right-click it) |

Keys (the `timeline` section of the keymap), and the buttons beside the zoom slider:

| Key | |
| --- | --- |
| Ctrl+/ | Fit: the whole sequence |
| Ctrl+1, Ctrl+2 | The medium and close zooms (the Med and Close buttons) |
| Shift+Ctrl+1, Shift+Ctrl+2 | Keep the span shown now as the medium or close zoom (Shift-click a button) |
| Ctrl+], Ctrl+[ | Zoom in, out |
| Ctrl+↑, Ctrl+↓ | Every track taller, shorter |
| Ctrl+Shift+→, Ctrl+Shift+← | Select everything after (or before) the playhead on the selected tracks |
| Ctrl+A | Select every track |
| Ctrl+Y, Ctrl+U | A new picture track, a new sound track |
| Ctrl+Alt+Y, Ctrl+Alt+U | A new picture or sound track numbered as picked |
| Ctrl+Alt+1 to 9 | Call up a saved track selection |
| Shift+Ctrl+Alt+1 to 9 | Keep the selected tracks, the patch and the source tracks off as that track selection |
| N | Snapping on or off; held while dragging, the other way until let go |
| `,` `.`, M `/` | Trim the chosen edit points 1 frame earlier, later, 10 earlier, 10 later (with items chosen instead, slide them) |
| Shift+D, Ctrl+Shift+D | Turn the chosen clips off, or on again; only this one on, what overlaps it on the other selected tracks off |
| Delete, Backspace | Take the chosen transition off, or join the chosen through edits |
| Esc | Drop the edit being dragged, else let go of what is chosen |

Ctrl+wheel zooms about the mouse; the wheel moves through the tracks, Shift+wheel along the timeline. Every other zoom keeps the playhead where it is.

### Choosing and moving

Each track's header is its selector: lit when on, a click turns it on or off. The selectors decide which tracks splice-in, overwrite, lift and extract work on, which tracks selecting left and right of the playhead works on, and which linked pieces come with a clicked item; they are kept in the engine, so a script reads the same ones. A track's number (the 3 of V3) is kept apart from its name, as Avid does: the header shows its label, and its name after it if it has one of its own ("A3 Dialog"). Deleting a track leaves the others' numbers (V1, V3) unless the Track numbers setting (`timeline.track_numbers`, "keep" or "close") closes the gap. A saved track selection names tracks by kind and number (V1, A3), not by name, and is kept in the project for every sequence; calling one up selects the tracks a sequence has and ignores the rest. It keeps the patch too (below).

### Patching

With a clip in the source monitor, its tracks (V1, A1, A2...) stand in a column at the headers' left, each beside the record track it goes to: where it was patched in this sequence, else where it went last time, else the record track of its kind numbered the same. Drag one up or down onto another record track of its kind to patch it there; dropped on a track another source track is on, the two change places; dropped below the tracks, it is patched to none. A source track with nowhere to go stands in a row of its own under the tracks, dashed. A click turns a source track off or on.

Splice-in and overwrite (the engine's `EditByMarks`; engine.md, Editing by the marks and the selectors) cut in each source track that is on and is patched to a record track whose selector is on. The patch and the source tracks off are kept with the sequence (`timeline.patch`, `timeline.source_off`), not undo steps; each edit still records the patch it used (`editbrain.patch`). A source track with nowhere to go is left out, has a track added for it as part of the edit, or is asked about each time, as the `shell.unpatched` preference says (the palette's "Source tracks with nowhere to go" actions set it). A saved track selection holds the patch by kind and number (A1 to A3) and the source tracks off; called up, a source track patched to a record track the sequence lacks goes where it would by default.

Clicking an item selects it and the pieces placed with it (sharing `editbrain.link`) beside it on selected tracks; Shift-click adds an item or lets one go; clicking nothing lets them all go. Dragging a selected item moves the selection, by whole frames, along its tracks or up and down to others of the same kind:

| Drag | Move |
| --- | --- |
| Plain | Safe: only into filler, stopping at the first thing in the way (nothing is damaged) |
| Ctrl | Insert: taken out, closing up, and opened where it lands; the locked tracks keep in step |
| Shift | Overwrite: lifted, leaving filler, and replacing what is where it lands |

The modifier held at each moment decides; Alt is left alone, as the window manager takes Alt-drag. While dragging, the move is made in a preview (see `docs/engine.md`, Moves): the timeline shows it as the engine makes it and a playing record monitor plays it. Esc drops it; letting go keeps it as one undo step, or says why the engine refused it. The selection's ends snap to edit points, the playhead and the marks within the snap distance (8 px to start).

### Trimming

There is no trim mode: an edit point is taken hold of where it is. Within 8 px of a point the cursor shows which side the mouse would take: the end of what plays before it (`]`), the start of what plays after it (`[`), or, within 2 px, the point itself (`][`, a roll). A click chooses that side of the point and the same side of its linked pieces' points on selected tracks (sound joined to the sample may be cut up to half a frame away); Shift-click adds points on any track or lets one go. Chosen points have a bar on the side taken.

| Drag a point | Trim |
| --- | --- |
| Plain | Ripple: that side gets longer or shorter and what follows moves to suit; the locked tracks keep in step. On the point itself, a roll |
| Shift | Overwrite: only that piece changes, covering what is beside it when lengthened and leaving filler when shortened; nothing moves |
| Ctrl+Shift on an item | Slip: the chosen items show a later or earlier part of their source, where they are |

As with moves, it is made in a preview as the mouse goes, one undo step on letting go, Esc dropping it. Each try goes as far as it can (`as_far_as_it_goes`): where the end of the media, a piece trimmed to nothing or a sync lock with media in the way stops it, it stops there and a tip says why. The point snaps to edit points and marks (not the playhead, which the trim moves). Stopped, the record monitor shows the frame being trimmed: the last before the point when the end before it is trimmed, else the first after it.

From the keys, `,` and `.` trim the chosen points a frame, M and `/` ten (a ripple, or a roll on the point itself), each press one undo step; the first starts the record monitor looping 2 s either side of the point, which plays each trim as it is made. With items chosen and no points, the same keys slide them between their neighbors. Esc lets go and stops the loop.

Every key and gesture is listed in `docs/keys-and-mouse.md`.

The digit row is named by its digits whatever the keyboard layout, so Shift+Ctrl+2 is `ctrl+shift+2` even where Shift+2 types "@" or '"'.

## Output

The Output panel (`kinds/output.py`) renders the record monitor's sequence through a preset, and follows the engine's render queue from `Status.renders` on the state stream. The presets (`GetRenderPresets`) are grouped Masters (built in, at the sequence's size), Uploads (built in, each with a platform's size and bitrate) and Mine (one's own). For the chosen preset it shows the size (the preset's, the sequence's, half, or one's own), the reframing (crop with its offset, fit, or fit over a blurred fill) only when the frame is another shape than the sequence, the file name and output folder, the length to render, and any platform limit it would pass, warned of and never refused. The File name box holds the default name ("<sequence> <preset>" as `CheckFileName` makes it, with the preset's extension) as text rather than as a hint, so it reads as a name to change. While it holds the default it follows the sequence and the preset, and the render is asked for with no `name`: the engine makes and numbers the name, past files there and renders queued. A name typed over it is sent as `name` (its extension the preset's, added if not typed; numbered past a file there), is kept through a change of preset, and is for one render: once that is queued, or the box is emptied, the box follows the default again. The panel's kept state holds a typed name only, never the default. Render runs the shell action `output.render` (`editbrain_shell/output.py`), which takes every setting as an argument (`preset`, `size` "preset" | "sequence" | "half" | [w, h], `reframe`, `offset`, `range` "auto" | "whole", `tracks` "all" | "as_heard", `name`, and `sequence` for another than the record monitor's) and uses those last rendered with (the `shell.output` preference) for any not given, so `output.render_again` (Ctrl+Shift+M) and a script render as the panel does. Every render asks the engine to put its clip in the Renders bin (`Render.bin`). `output.save_preset` and `output.delete_preset` keep and take away presets of one's own. Like Projects, it is a tab beside Bins, not a page of its own.

The shell subscribes to the `status` topic for it, and passes those events to every panel: they come when a setting or job changes, a few at the start and end of playback, never per frame.

## Help

The Help panel (`kinds/help.py`, actions in `editbrain_shell/help.py`) is a tab beside Bins. Its pages come from the docs and from the code, so they stay current:

| Page | From |
| --- | --- |
| `start` | `docs/help/start.md` (Getting started) |
| `task/<name>` | `docs/help/tasks/<name>.md` |
| `panel/<kind>` | `docs/help/panels/<kind>.md`, else the kind's docstring; then its keys and commands as the keymap has them now |
| `action/<name>` | the action's title and docstring, its keys, its menu and its panel |
| `keys` | `docs/keys-and-mouse.md` |

A help file's first `# ` line is its title. Links between pages are `help:<page id>`. `help.show` (with `page`) opens a page from a script or a key; `help.context` (F1) and `help.contents` (Shift+F1) are the keys'.

F1 shows the help of the widget under the pointer if it, or one it is in, names some: `help.tag(widget, name)` names an action or a page id (it sets the widget's `editbrain_help` property, which a third party's panel can set itself). Otherwise it shows the focused panel's page. In an open menu, F1 shows the help of the item under the pointer or keys; in the palette, the chosen command's.

Every action has its help text: its docstring (a panel action's method docstring). The panel checker fails an action without one, and `python/help_check.py` fails any action, built-in panel kind without its page, or link to no page. A new action or panel comes with its help in the same commit.
