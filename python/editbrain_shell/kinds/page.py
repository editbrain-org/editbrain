"""The Page (the tool strip's Page): the script's pages for one scene, with that scene's
takes (pages.py). One for the project, the scene switched from the list at its top (or
typed in), the script loaded from its Load script button (or a file dropped on it, or
pasted); opened beside the bins, so takes are dragged from a bin onto it.

No script in the project yet: load it here. Then the pages the scene is on, its own
lines full strength and the rest of those pages dimmed, notes written in a PDF's margin
in the margin; Original shows a PDF's own pages. Clips dropped here become the scene's
takes.
"""

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import pages as P


@registry.panel("pages", "Page")
class Page(registry.Panel):
    """The script's pages for a scene, with the takes to line up against them."""

    keys = {"alt+arrowdown": "page.next_scene", "alt+arrowup": "page.previous_scene",
            "delete": "page.delete_chosen", "backspace": "page.delete_chosen"}

    def build(self):
        self.view = P.PageView(self)
        from editbrain_shell import help as H
        H.tag(self.view, "panel/pages")
        self.view.refresh()
        return self.view

    def header(self):
        """How takes are graded: Nearly, the share of a speech's words said as written
        that shows it as nearly as written (striped blue), not said differently. And what
        the grid shows: a picture over each setup, and the setups with no dialogue on the
        page being read, or not."""
        from editbrain_shell import controls as CT
        from PySide6 import QtWidgets
        row = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(self.ctx.theme.size("space_2")))
        label = QtWidgets.QLabel(TX.tr("Nearly"))
        CT.dim(label)
        tip = (TX.tr("Nearly as written: a speech with at least this share of its words said as written (and few added) shows "
               "striped blue, not as said differently. Changing it lines nothing up again."))
        label.setToolTip(tip)
        lay.addWidget(label)
        self.nearly_field = CT.NumberField(self.ctx, round(self.view.nearly() * 100), lo=50, hi=100, unit="%", step=5, width=60,
                                           on_change=lambda v, final: final and self.view.set_nearly(v))
        self.nearly_field.setToolTip(tip)
        lay.addWidget(self.nearly_field)
        self.thumbs_toggle = CT.Toggle(self.ctx, TX.tr("Thumbnails"), self.view.grid.thumbs, on_change=self.view.set_grid_thumbs)
        self.thumbs_toggle.setToolTip(TX.tr("A picture over each setup's columns in the grid, to tell the angles apart: the take under the pointer, else the setup's first"))
        lay.addWidget(self.thumbs_toggle)
        self.silent_toggle = CT.Toggle(self.ctx, TX.tr("Hide without dialogue"), self.view.hide_silent, on_change=self.view.set_hide_silent)
        self.silent_toggle.setToolTip(TX.tr("Hide setups with no dialogue on this page: a setup none of whose takes says a speech on the page being read "
                                      "is not shown, following the page as it scrolls. The button over the grid counts those hidden and brings one back"))
        lay.addWidget(self.silent_toggle)
        self.map_toggle = CT.Toggle(self.ctx, TX.tr("Mini map"), self.view.mini_map, on_change=self.view.set_mini_map)
        self.map_toggle.setToolTip(TX.tr("The whole scene at a glance in a strip at the grid's right: a mark wherever a setup says a line, a frame round "
                                   "what is in view. Click or drag in it to go there"))
        lay.addWidget(self.map_toggle)
        return row

    def more_menu(self, at):
        """The Page's own menu (⋯, and a right-click on the page): for the page being read."""
        return self.view.menu(at)

    @staticmethod
    def menu_checked(shell, name):
        """Whether one of the Page's menu entries is ticked (None: not a tick box)."""
        if name == "page.mini_map":
            try:
                return shell.engine.preferences(P.MINI_MAP).get(P.MINI_MAP) is not False
            except Exception:  # noqa: BLE001
                return True
        pref = {"page.take_thumbnails": P.GRID_THUMBS, "page.hide_without_dialogue": P.HIDE_SILENT}.get(name)
        if pref:
            try:
                return shell.engine.preferences(pref).get(pref) is True
            except Exception:  # noqa: BLE001
                return False
        if name == "page.only_covering":
            host = shell.widgets.get("pages")
            return bool(host is not None and host.instance is not None and host.instance.view.only_covering)
        return None

    @staticmethod
    def set_toggle(toggle, on):
        """A header switch shown as its setting now is, without setting it again."""
        if toggle is not None and toggle.isChecked() != on:
            toggle.blockSignals(True)
            toggle.setChecked(on)
            toggle.blockSignals(False)

    def on_event(self, event):
        if event.HasField("project"):
            self.view.refresh()
        elif event.HasField("preference") and event.preference.key == P.GRID_THUMBS:  # set in Settings, or by a script
            on = self.view.grid_thumbs()
            self.view.grid.set_thumbs(on)
            self.set_toggle(getattr(self, "thumbs_toggle", None), on)
        elif event.HasField("preference") and event.preference.key == P.ORDER_SETUPS:  # set in Settings, or by a script
            if self.view.takes:
                self.view.show_takes(force=True)
        elif event.HasField("preference") and event.preference.key == P.HIDE_SILENT:  # set in Settings, or by a script
            on = self.view.hide_silent_pref()
            self.view.apply_hide_silent(on)
            self.set_toggle(getattr(self, "silent_toggle", None), on)
        elif event.HasField("preference") and event.preference.key == P.MINI_MAP:  # set in Settings, or by a script
            on = self.view.mini_map_pref()
            if on != self.view.mini_map:
                self.view.mini_map = on
                self.view.map_changed()
            self.set_toggle(getattr(self, "map_toggle", None), on)
        elif event.HasField("transport"):
            self.view.minimap.caught_up()  # what changed while the picture played, drawn now it has stopped
            # The take in the source monitor, when it is one of this scene's: shown here,
            # opened over the page with its resets.
            try:
                st = self.ctx.monitors["source"]
                clip = 0 if st.sequence else st.target
            except Exception:  # noqa: BLE001
                return
            if clip != getattr(self, "last_source", None):
                self.last_source = clip
                self.view.follow_source(clip)

    @registry.panel_action("page.load_script", "Load the script, a new draft of it, or more of it")
    def load_script(self):
        """Choose a script file (PDF, Final Draft, Fountain): the whole script, or a file
        at a time (a scene's pages, a reel). Over a script already there, a file with
        the scenes it has is a new draft of it; one with other scenes, or some of them,
        is added to it, a scene of a number already there taking that scene's place.
        Each scene keeps its takes."""
        self.view.bring_in()

    @registry.panel_action("page.replace_script", "Load a script in place of this one")
    def replace_script(self):
        """Choose a script file to be the whole script, whatever scenes it has: the
        scenes loaded before that it doesn't have go from the list (their takes are
        kept, and come back with their scene). One undo step."""
        self.view.bring_in(how="replace")

    @registry.panel_action("page.original", "Show the PDF's own pages, or the text")
    def original(self):
        """A PDF script's pages as printed, or its text as read; the same pages either way."""
        self.view.show_original(not self.view.wants_original)

    @registry.panel_action("page.line_up_again", "Line up the takes again")
    def line_up_again(self):
        """Every take of the scene shown lined up against the script afresh, as when it
        was first added (they are lined up again by themselves after a new draft of the
        script or a changed transcript; this is for any other time)."""
        if not self.view.line_up_again():
            self.ctx.tip(TX.tr("No takes to line up in this scene"))

    @registry.panel_action("page.slate_differences", "Check take names against their sound files…")
    def slate_differences(self):
        """The scene's takes whose names say one slate and whose sound files another (the
        scene and take the recorder was told as it rolled): listed, and asked whether
        the Page goes by the names or the sound files for them. Asked by itself when
        takes are added; this asks again, for those chosen before too."""
        got = self.view.slate_differences()
        if got is None:
            self.ctx.tip(TX.tr("No takes in this scene"))
        elif not got["differ"]:
            self.ctx.say(TX.tr("No take's name differs from its sound file ({count} have no sound file that says a slate)", count=got['silent']) if got.get("silent") else TX.tr("No take's name differs from its sound file"))

    @registry.panel_action("page.take_thumbnails", "Show or hide the grid's thumbnails")
    def take_thumbnails(self):
        """A picture over each setup's columns in the grid, shown or hidden (a setting):
        the take under the pointer, else the setup's first, where its first pass starts.
        A setup narrower than a picture is widened to it."""
        on = not self.view.grid.thumbs
        self.view.set_grid_thumbs(on)
        self.set_toggle(getattr(self, "thumbs_toggle", None), on)

    @registry.panel_action("page.mini_map", "Show or hide the mini map")
    def mini_map(self, on=None):
        """The mini map at the grid's right shown or hidden (a setting, on to start with):
        the whole scene at a glance, the setups across in their order and its lines down
        across all its pages, a mark wherever a setup says a line, a hidden setup's dim,
        and a frame round the part of the grid in view. Click or drag in it to go there.
        `on` sets it; not given, it is turned the other way."""
        on = (not self.view.mini_map) if on is None else bool(on)
        self.view.set_mini_map(on)
        self.set_toggle(getattr(self, "map_toggle", None), on)
        return on

    @registry.panel_action("page.setup_order", "Give up this scene's own order")
    def setup_order(self):
        """The order this scene's setups were moved into by hand forgotten: they run
        across as every scene's do (Order setups)."""
        self.view.sort_setups()

    @registry.panel_action("page.order_setups", "Order setups")
    def order_setups(self, by=None):
        """How every scene's setups run across the grid (a setting): `by` name (1A, 1B …
        2A), start_left or start_right: by the first line any take of the setup says,
        the earliest at the left or at the right, setups starting level in name order
        and one that says no line yet at the end away from the earliest. A take added or
        lined up later takes its place by itself. A scene whose setups were moved by
        hand keeps that order; the scene shown gives its own up. None given: the next."""
        order = list(P.ORDER_CHOICES)
        if by is None:
            by = order[(order.index(self.view.order_by) + 1) % len(order)] if self.view.order_by in order else "name"
        if by not in order:
            self.ctx.say(TX.tr("page: setups are ordered by {orders}, not {given}", orders=', '.join(order), given=repr(by)))
            return None
        self.view.set_order(by)
        return by

    def setup_named(self, setup):
        """The setup an action is for: the one named, else the one under the pointer in
        the grid. None (said) if there is none."""
        sid = setup or (self.view.grid.hover[0] if self.view.grid.hover else "")
        if not any(g["id"] == sid for g in self.view.groups):
            self.ctx.tip(TX.tr("Point at a setup's column in the grid first") if not sid else TX.tr("This scene has no setup {setup}", setup=sid))
            return None
        return sid

    @registry.panel_action("page.hide_setup", "Hide a setup")
    def hide_setup(self, setup=""):
        """Setup `setup` (not given: the one under the pointer in the grid) hidden: its
        column goes, and the button over the grid counts it ("3 hidden"), its list
        showing it again. Kept with the scene. On a setup's heading or column, its
        right-click ▸ Hide."""
        sid = self.setup_named(setup)
        if sid:
            self.view.set_setup_mode(sid, "hide")
        return sid

    @registry.panel_action("page.show_setup", "Show a hidden setup")
    def show_setup(self, setup=""):
        """Setup `setup` shown again, as one column, brought into sight across the grid
        with its heading lit for a moment. One hidden for having no dialogue on the page
        being read, or for not saying the marked lines, is shown anyway until the scene
        changes. The list under the "N hidden" button over the grid."""
        if not any(g["id"] == setup for g in self.view.groups):
            self.ctx.tip(TX.tr("This scene has no setup {setup}", setup=setup) if setup else TX.tr("Choose a setup in the list under the hidden button over the grid"))
            return False
        return self.view.show_setup(setup)

    @registry.panel_action("page.show_all_setups", "Show all setups")
    def show_all_setups(self):
        """Every hidden setup shown again: those hidden by hand come back as one column
        each, Hide setups with no dialogue on this page is turned off, and the marked
        lines no longer narrow them."""
        n = self.view.show_all_setups()
        self.set_toggle(getattr(self, "silent_toggle", None), False)
        self.ctx.say(TX.trn("{n} setup shown again", "{n} setups shown again", n) if n else TX.tr("No setup was hidden"))
        return n

    @registry.panel_action("page.expand_setup", "Expand a setup to its takes, or collapse it")
    def expand_setup(self, setup="", how=""):
        """Setup `setup` (not given: the one under the pointer in the grid) expanded to a
        column for each take (`how` "open"), or collapsed to one narrow column that
        counts the passes saying each line ("comb"); with `how` not given, the other of
        the two. Kept with the scene. A setup's right-click, or a double-click on its
        heading."""
        sid = self.setup_named(setup)
        if not sid:
            return None
        now = next(g["mode"] for g in self.view.groups if g["id"] == sid)
        how = how if how in ("open", "comb") else "comb" if now == "open" else "open"
        self.view.set_setup_mode(sid, how)
        return how

    @registry.panel_action("page.expand_all", "Expand all setups")
    def expand_all(self):
        """Every setup the grid is showing expanded to a column for each take. Kept with
        the scene."""
        return self.view.set_shown_modes("open")

    @registry.panel_action("page.collapse_all", "Collapse all setups")
    def collapse_all(self):
        """Every setup the grid is showing collapsed to one narrow column. Kept with the
        scene."""
        return self.view.set_shown_modes("comb")

    def move_by(self, setup, by):
        sid = self.setup_named(setup)
        shown = self.view.grid.shown_ids()
        if not sid or sid not in shown:
            return None
        k = shown.index(sid)
        if not 0 <= k + by < len(shown):
            self.ctx.tip(TX.tr("{setup} is the first showing", setup=sid) if by < 0 else TX.tr("{setup} is the last showing", setup=sid))
            return None
        self.view.move_setup(sid, k + (by if by < 0 else by + 1), shown)
        return sid

    @registry.panel_action("page.move_setup_left", "Move a setup left")
    def move_setup_left(self, setup=""):
        """Setup `setup` (not given: the one under the pointer in the grid) one place to
        the left among the setups showing. The scene keeps the order. Also done by
        dragging the setup's heading."""
        return self.move_by(setup, -1)

    @registry.panel_action("page.move_setup_right", "Move a setup right")
    def move_setup_right(self, setup=""):
        """Setup `setup` (not given: the one under the pointer in the grid) one place to
        the right among the setups showing. The scene keeps the order. Also done by
        dragging the setup's heading."""
        return self.move_by(setup, 1)

    @registry.panel_action("page.find_setup", "Find a setup…")
    def find_setup(self, text=""):
        """A small list of the scene's setups to type into: it narrows by a setup's name,
        a take's name or a note on a pass, and the one chosen is brought into sight
        across the grid, its heading lit for a moment (shown again first, if it was
        hidden). With `text` given, the first setup found by it, at once."""
        return self.view.find_setup(text)

    @registry.panel_action("page.hide_without_dialogue", "Hide setups with no dialogue on this page")
    def hide_without_dialogue(self, on=None):
        """A setting, off to start with. On, a setup none of whose takes says a speech on
        the page being read is not shown, and the setups shown follow the page as it
        scrolls or another is gone to; a setup with a take still being lined up stays.
        The button over the grid counts the setups hidden and its list shows one again.
        `on` sets it; not given, it is turned the other way."""
        on = (not self.view.hide_silent) if on is None else bool(on)
        self.view.set_hide_silent(on)
        self.set_toggle(getattr(self, "silent_toggle", None), on)
        return on

    @registry.panel_action("page.only_covering", "Only setups that cover the marked lines")
    def only_covering(self, on=None):
        """Shift-click lines on the page to mark a stretch; then only the setups with a
        pass that says one of those lines are shown, the rest counted on the button over
        the grid. Chosen again, or with no lines marked any more, all show. Not kept: it
        lasts while the scene is shown."""
        on = (not self.view.only_covering) if on is None else bool(on)
        return self.view.set_only_covering(on) and on

    @registry.panel_action("page.close_all", "Close all takes open over the page")
    def close_all(self):
        """Every take open over the page closed: their lanes go, the page and the grid
        stay as they are."""
        n = len(self.view.grid.open)
        self.view.grid.close_all()
        return n

    @registry.panel_action("page.delete_chosen", "Take what is chosen off the scene")
    def delete_chosen(self):
        """The takes open over the page off the scene: one undo step, the clips kept in
        their bins. In the list of selections, the chosen selection off the list. A
        setup's takes come off by its right-click."""
        if not self.view.delete_chosen():
            self.ctx.tip(TX.tr("Click a take's column, to open it over the page, to choose what to take off the scene"))

    @registry.panel_action("page.next_scene", "The next scene")
    def next_scene(self):
        """The scene after this one in the script."""
        self.step(1)

    @registry.panel_action("page.previous_scene", "The scene before")
    def previous_scene(self):
        """The scene before this one in the script."""
        self.step(-1)

    def step(self, by):
        scenes = P.scenes_of(self.view.script)
        found = P.find_scene(scenes, self.view.key)
        if not scenes or found is None:
            return
        i = max(0, min(len(scenes) - 1, found[0] + by))
        self.view.go_to_scene(P.scene_key(scenes[i], i))
