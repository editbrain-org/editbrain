"""Audio inserts and buses in the shell (docs/compositing-audio-spec.md, steps 1 and 2): the
commands, the Add insert menu, and the lists of a chain's inserts the Inspector (a clip's)
and the Mixer's strips (a track's, a bus's, the master's) show.

A chain is named by its owner: a sound item or track (`target`), or a sequence with `bus`
("master" or a bus's id). Everything goes through the engine's commands (AddInsert and
the rest), so a script or another interface does the same with the same calls."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell.actions import action

CATEGORY_TITLES = {"filter": TX.tr_later("EQ and filters"), "dynamics": TX.tr_later("Dynamics"), "restoration": TX.tr_later("Restoration"), "time": TX.tr_later("Delay and reverb"),
                   "reverb": TX.tr_later("Reverb"), "modulation": TX.tr_later("Modulation"), "pitch": TX.tr_later("Pitch"), "channel": TX.tr_later("Channels"), "special": TX.tr_later("Special")}
# The panel each kind opens in; the rest open in the generic settings panel.
PANELS = {"parametric_eq": ("eq", "EQ"), "parametric_eq_full": ("eq", "EQ"), "simple_eq": ("eq", "EQ"), "denoise": ("noise_reduction", TX.tr_later("Noise Reduction"))}
_KINDS = []


def kinds(engine):
    """The effects an insert can be (GetEffectKinds), read once."""
    if not _KINDS:
        try:
            _KINDS.extend(engine.effect_kinds())
        except Exception:  # noqa: BLE001  (an engine without inserts)
            pass
    return _KINDS


def kind_info(engine, kind):
    return next((k for k in kinds(engine) if k["kind"] == kind), None)


def shell_of(ctx):
    return getattr(ctx, "shell", None) or ctx._shell


def latency_text(samples):
    return f"{samples} samples" if samples else ""


# The commands.

@action("audio.add_insert", "Add insert")
def add_insert(ctx, target=0, bus="", kind=""):
    """Put an audio effect on a chain: a sound clip's (its sound, in its own time, before
    its level and fades), a sound track's (before its fader), or a bus's. Opens its settings."""
    if not target or not kind:
        return
    fx = ctx.engine.add_insert(target, kind, bus=bus, label=TX.tr("Add {what}", what=kind_title(ctx.engine, kind)))
    edit_insert(ctx, target=target, bus=bus, insert=fx)


@action("audio.apply_chain_preset", "Put on a chain preset")
def apply_chain_preset(ctx, target=0, bus="", name=""):
    """Put a chain preset on a chain in place of the inserts there (Dialogue clean-up:
    declick, dehum, denoise, EQ)."""
    if target and name:
        ctx.engine.apply_chain_preset(name, target, bus=bus)


@action("audio.insert_on", "Insert on")
def insert_on(ctx, target=0, bus="", insert="", on=True):
    """Turn an insert on, or bypass it (the sound goes past it as it is)."""
    if target and insert:
        ctx.engine.set_insert(target, insert, on=bool(on), bus=bus, label=TX.tr("Insert on") if on else TX.tr("Bypass insert"))


@action("audio.remove_insert", "Remove insert")
def remove_insert(ctx, target=0, bus="", insert=""):
    """Take an insert off its chain, its keyframes with it."""
    if target and insert:
        ctx.engine.remove_insert(target, insert, bus=bus)


@action("audio.move_insert", "Move insert")
def move_insert(ctx, target=0, bus="", insert="", by=0):
    """Move an insert up (by -1) or down (by 1) its chain: the sound goes through them in order."""
    if not (target and insert and by):
        return
    ids = [i["id"] for i in ctx.engine.inserts(target, bus=bus)["inserts"]]
    if insert in ids:
        ctx.engine.move_insert(target, insert, max(0, ids.index(insert) + int(by)), bus=bus)


@action("audio.edit_insert", "Edit insert")
def edit_insert(ctx, target=0, bus="", insert=""):
    """Open an insert's settings: the EQ and Noise Reduction panels for theirs, the
    Insert settings panel for any other."""
    if not (target and insert):
        return
    row = next((i for i in ctx.engine.inserts(target, bus=bus)["inserts"] if i["id"] == insert), None)
    if row is None:
        return
    kind, title = PANELS.get(row["kind"], ("insert", TX.tr_later("Insert settings")))
    sh = shell_of(ctx)
    args = {"target": target, "bus": bus, "insert": insert}
    h = sh.open_panel({"id": kind, "kind": kind, "title": title, "args": args}, next_to="mixer" if "mixer" in sh.widgets else None)
    if h is not None:
        h.panel.setdefault("args", {}).update(args)
        inst = getattr(h, "instance", None)
        if inst is not None and hasattr(inst, "retarget"):
            inst.retarget()


@action("audio.store_chain", "Keep the chain as A or B")
def store_chain(ctx, target=0, bus="", slot="a"):
    """Keep a chain as it is now as A (or B), to compare two settings by recalling each."""
    if target:
        ctx.engine.store_chain_snapshot(target, slot, bus=bus)
        ctx.shell.say(TX.tr("The chain kept as {slot}", slot=slot.upper()))


@action("audio.recall_chain", "Put the chain back as A or B")
def recall_chain(ctx, target=0, bus="", slot="a"):
    """Put a chain back as A (or B) kept it."""
    if target:
        ctx.engine.recall_chain_snapshot(target, slot, bus=bus)


@action("audio.save_chain_preset", "Save the chain as a preset…")
def save_chain_preset(ctx, target=0, bus=""):
    """Keep a chain's inserts and their settings as a chain preset of your own, for Add
    insert to put on any chain."""
    if not target:
        return
    name, ok = QtWidgets.QInputDialog.getText(ctx.shell.windows[0], TX.tr("Save the chain as a preset"), TX.tr("Its name:"))
    if ok and name.strip():
        ctx.engine.set_chain_preset(name.strip(), target, bus=bus)
        ctx.shell.say(TX.tr("Kept as the chain preset {name}", name=repr(name.strip())))


@action("audio.learn_noise", "Learn the noise from the marks")
def learn_noise(ctx, target=0, insert=""):
    """Learn a noise reducer's floor from room tone: mark a second or more of noise alone
    in the sequence and learn; the floor is kept with the insert, which then uses it."""
    if not (target and insert):
        return
    seq = shell_of(ctx).monitor_states["record"].sequence
    views = ctx.engine.view(seq).get(seq, {}) if seq else {}
    a, b = views.get("editbrain.mark_in"), views.get("editbrain.mark_out")
    if a is None or b is None or b <= a:
        ctx.shell.say(TX.tr("Mark In and Out round a second or more of room tone first"))
        return
    r = ctx.engine.learn_noise(target, insert, int(a), int(b))
    ctx.shell.say(TX.tr("Learned the noise from {seconds} s", seconds=f"{r['seconds']:.1f}"))


@action("audio.add_bus", "Add bus")
def add_bus(ctx, layout="stereo"):
    """Add a submix bus to the record monitor's sequence: tracks routed to it are summed
    through its inserts and fader into the master."""
    seq = shell_of(ctx).monitor_states["record"].sequence
    if seq:
        ctx.engine.add_bus(seq, layout=layout)


@action("audio.remove_bus", "Remove bus")
def remove_bus(ctx, bus=""):
    """Take a bus away: its tracks go back to the master."""
    seq = shell_of(ctx).monitor_states["record"].sequence
    if seq and bus:
        ctx.engine.remove_bus(seq, bus)


@action("audio.route", "Route to a bus")
def route(ctx, track=0, bus=""):
    """Choose the bus a sound track feeds (the master, or a submix bus)."""
    if track:
        ctx.engine.set_route(track, bus)


@action("audio.bus_layout", "Bus layout")
def bus_layout(ctx, bus="", layout="stereo"):
    """A bus's or the master's channel layout: mono, stereo, 5.1 or 7.1 (a 5.1 master is
    folded down to the stereo output)."""
    seq = shell_of(ctx).monitor_states["record"].sequence
    if seq and bus:
        ctx.engine.set_bus(seq, bus, layout=layout)


def rows_of(engine, props):
    """A chain's rows as GetInserts gives them, from the owner's props as the timeline has
    them (its editbrain.audio_fx), without asking the engine: for a strip's refresh."""
    out = []
    for i in (props or {}).get("editbrain.audio_fx") or []:
        kind = i.get("kind", "")
        k = kind_info(engine, kind)
        plugin = kind.startswith("plugin:")
        name = k["name"] if k else (kind.rsplit(":", 1)[-1].rsplit(".", 1)[-1] if plugin else kind)
        out.append({"id": i.get("id", ""), "kind": kind, "name": name, "on": i.get("on", True) is not False,
                    "params": i.get("params") or {}, "latency": k["latency"] if k else 0, "state": len(i.get("state") or "") // 2,
                    "format": kind.split(":")[1] if plugin else "native", "vendor": (k or {}).get("vendor", ""), "missing": plugin and k is None,
                    "gui": bool((k or {}).get("gui"))})
    return out


def _window(ctx, kind, title):
    sh = shell_of(ctx)
    sh.open_panel({"id": kind, "kind": kind, "title": title, "args": {}}, next_to="mixer" if "mixer" in sh.widgets else None)


@action("window.eq", "EQ")
def window_eq(ctx):
    """Show the EQ panel: the settings of the EQ insert Edit last opened it on."""
    _window(ctx, "eq", "EQ")


@action("window.noise_reduction", "Noise Reduction")
def window_noise(ctx):
    """Show the Noise Reduction panel: the settings of the noise reducer Edit last opened it on."""
    _window(ctx, "noise_reduction", TX.tr_later("Noise Reduction"))


@action("window.insert", "Insert settings")
def window_insert(ctx):
    """Show the Insert settings panel: the settings of the insert Edit last opened it on."""
    _window(ctx, "insert", TX.tr_later("Insert settings"))


def kind_title(engine, kind):
    k = kind_info(engine, kind)
    return k["name"] if k else kind


# The menus.

def add_menu(ctx, target, bus, at, parent=None):
    """Add insert: chain presets first, then the effects by kind."""
    m = M.Menu(ctx, "inserts", TX.tr("Add insert"), help="panel/mixer", thing={"target": target, "bus": bus}, parent=parent)
    try:
        presets = ctx.engine.chain_presets()
    except Exception:  # noqa: BLE001
        presets = []
    if presets:
        m.section(TX.tr("Chain presets"))
        for p in presets:
            m.command("audio.apply_chain_preset", p["name"], target=target, bus=bus, name=p["name"])
        m.sep()
    groups = {}
    for k in kinds(ctx.engine):
        groups.setdefault(k["category"], []).append(k)
    for cat in CATEGORY_TITLES:
        if cat not in groups:
            continue
        sub = m.sub(TX.tr(CATEGORY_TITLES[cat]))
        for k in sorted(groups[cat], key=lambda k: k["name"]):
            title = k["name"] + (f"  ({k['latency']} samples)" if k["latency"] else "")
            sub.command("audio.add_insert", title, target=target, bus=bus, kind=k["kind"])
    m.exec(at)


def row_menu(ctx, target, bus, row, index, count, at, parent=None):
    """An insert's own menu: edit, on or bypassed, move, remove; the chain's A/B and preset;
    a plugin's Reload and Replace."""
    from editbrain_shell import plugins_ui as PU
    m = M.Menu(ctx, "inserts", row["name"] or row["kind"], help="panel/mixer", thing={"target": target, "bus": bus, "insert": row["id"]}, parent=parent)
    m.command("audio.edit_insert", target=target, bus=bus, insert=row["id"])
    m.command("audio.insert_on", TX.tr("On"), checked=row["on"], target=target, bus=bus, insert=row["id"], on=not row["on"])
    if PU.is_plugin(row["kind"]):
        m.command("audio.plugin_window", TX.tr("Close its window") if row.get("editor") else TX.tr("Open its window"),
                  why=None if row.get("gui") and not row.get("missing") and not PU.stopped(target, bus, row["id"]) else TX.tr("it has no window here"), target=target, bus=bus, insert=row["id"])
        m.command("audio.reload_insert", why=None if PU.stopped(target, bus, row["id"]) else TX.tr("it is running"), target=target, bus=bus, insert=row["id"])
        m.command("audio.replace_insert", target=target, bus=bus, insert=row["id"])
    m.command("audio.move_insert", TX.tr("Move up"), why=None if index > 0 else TX.tr("it is first"), target=target, bus=bus, insert=row["id"], by=-1)
    m.command("audio.move_insert", TX.tr("Move down"), why=None if index < count - 1 else TX.tr("it is last"), target=target, bus=bus, insert=row["id"], by=1)
    m.sep()
    chain_entries(m, target, bus)
    m.sep()
    m.command("audio.remove_insert", target=target, bus=bus, insert=row["id"])
    m.exec(at)


def chain_entries(m, target, bus):
    sub = m.sub(TX.tr("Compare (A and B)"))
    for slot in ("a", "b"):
        sub.command("audio.store_chain", TX.tr("Keep as {slot}", slot=slot.upper()), target=target, bus=bus, slot=slot)
    for slot in ("a", "b"):
        sub.command("audio.recall_chain", TX.tr("Put back as {slot}", slot=slot.upper()), target=target, bus=bus, slot=slot)
    m.command("audio.save_chain_preset", target=target, bus=bus)


def owner_name(ctx, target, bus=""):
    """Whose chain, in words: "A1" (a track), "A1 · Interview 4" (a clip), a bus's name, "Master"."""
    if bus:
        if bus == "master":
            return TX.tr("Master")
        try:
            return next((b["name"] for b in ctx.engine.buses(target)["buses"] if b["id"] == bus), bus)
        except Exception:  # noqa: BLE001
            return bus
    from editbrain_shell import correction as COR
    tl = COR.timeline_panel(shell_of(ctx))
    for t in (tl.tracks if tl is not None else []):
        label = t.get("label") or t.get("name") or ""
        if t["id"] == target:
            return label
        for it in t["items"]:
            if it["id"] == target:
                return f"{label} · {it.get('name') or it.get('clip_name') or TX.tr('clip')}"
    return TX.tr("this chain")


def short_name(name):
    """An effect's name for a narrow strip: its words cut down, the end kept to a dot."""
    words = {"Parametric": "Param.", "Equalizer": "EQ", "Automatic": "", "Compressor": "Comp.", "Graphic": "Graph.", "Multiband": "Multi"}  # not text
    s = " ".join(words.get(w, w) for w in name.split()).strip()
    return s if len(s) <= 12 else s[:11].rstrip() + "…"


# The lists.

class InsertList(QtWidgets.QWidget):
    """A chain's inserts, a row each (on, name, latency, Edit), and Add insert: the
    Inspector's for a clip. `compact` (a mixer strip): a button each, named, lit when
    on; a click edits it, a right-click gives its menu."""

    def __init__(self, ctx, compact=False):
        super().__init__()
        self.ctx = ctx
        self.compact = compact
        self.target, self.bus = 0, ""
        self.shape = None
        self.lay = QtWidgets.QVBoxLayout(self)
        t = ctx.theme
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(t.size("space_1") if compact else t.size("space_2"))
        self.rows = QtWidgets.QVBoxLayout()
        self.rows.setSpacing(self.lay.spacing())
        self.lay.addLayout(self.rows)
        self.add = H.tag(CT.Button(ctx, TX.tr("+ Add insert") if not compact else "+ Insert", kind="ghost", key=False), "audio.add_insert")
        self.add.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.add.clicked.connect(self.choose)
        self.lay.addWidget(self.add)
        from editbrain_shell import plugins_ui as PU
        PU.watch(self)

    def choose(self):
        """Add insert: the chooser (built-in effects and plugins, searched), below the button."""
        from editbrain_shell import plugins_ui as PU
        self.chooser = PU.open_chooser(self.ctx, self.target, self.bus, self.add.mapToGlobal(QtCore.QPoint(0, self.add.height())), parent=self.window())

    def show_for(self, target, bus="", rows=None):
        """Show `target`'s (or a bus's) chain; `rows` as GetInserts gives them, else read."""
        self.target, self.bus = target, bus
        if rows is None:
            try:
                rows = self.ctx.engine.inserts(target, bus=bus)["inserts"] if target else []
            except Exception:  # noqa: BLE001  (gone, or no sound there)
                rows = []
        self.add.setEnabled(bool(target) and len(rows) < 8)
        from editbrain_shell import plugins_ui as PU
        for r in rows:
            r["stopped"] = PU.stopped(target, bus, r["id"]) or r.get("stopped")
        shape = [(r["id"], r["name"], r["on"], r["latency"], r.get("stopped"), r.get("missing"), r.get("editor")) for r in rows]
        if shape == self.shape:
            return
        self.shape = shape
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w is not None:
                # Off at once: deleteLater waits for the event loop, and the old row
                # (a stopped plugin's banner) would show meanwhile.
                w.hide()
                w.setParent(None)
                w.deleteLater()
        for i, r in enumerate(rows):
            self.rows.addWidget(self.compact_row(r, i, len(rows)) if self.compact else self.full_row(r, i, len(rows)))

    def menu_for(self, w, r, i, n):
        w.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        w.customContextMenuRequested.connect(lambda p: row_menu(self.ctx, self.target, self.bus, r, i, n, w.mapToGlobal(p), self))

    def compact_row(self, r, i, n):
        fmt = r.get("format", "native")
        label = short_name(r["name"] or r["kind"]) + (f" · {fmt.upper()}" if fmt != "native" else "")
        kind = "danger" if r.get("stopped") else ("secondary" if r["on"] and not r.get("missing") else "ghost")
        b = CT.Button(self.ctx, label, kind=kind, key=False)
        state = TX.tr("stopped: {why}", why=r["stopped"]) if r.get("stopped") else (TX.tr("not on this machine: it plays without it") if r.get("missing") else (TX.tr("on") if r["on"] else TX.tr("bypassed")))
        b.setToolTip(TX.tr("{name}: {state}, {latency} samples of latency (made up). Click to edit; right-click for more", name=r['name'], state=state, latency=r['latency']) if r["latency"]
                     else TX.tr("{name}: {state}. Click to edit; right-click for more", name=r['name'], state=state))
        b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        H.tag(b, "audio.edit_insert")
        b.clicked.connect(lambda: self.ctx.run("audio.edit_insert", **{"target": self.target, "bus": self.bus, "insert": r["id"]}))
        self.menu_for(b, r, i, n)
        return b

    def full_row(self, r, i, n):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(self.ctx.theme.size("space_2"))
        on = CT.Toggle(self.ctx, "", r["on"], lambda v: self.ctx.run("audio.insert_on", **{"target": self.target, "bus": self.bus, "insert": r["id"], "on": v}))
        H.tag(on, "audio.insert_on")
        on.setToolTip(TX.tr("On, or bypassed"))
        lay.addWidget(on)
        name = QtWidgets.QLabel(r["name"] or r["kind"])
        name.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        if not r["on"]:
            CT.dim(name)
        lay.addWidget(name, 1)
        if r["latency"]:
            lat = CT.dim(QtWidgets.QLabel(str(r["latency"])))
            lat.setToolTip(TX.tr("{latency} samples of latency, made up by reading ahead: nothing goes out of step", latency=r['latency']))
            lay.addWidget(lat)
        edit = H.tag(CT.Button(self.ctx, TX.tr("Edit"), kind="ghost", key=False), "audio.edit_insert")
        edit.clicked.connect(lambda: self.ctx.run("audio.edit_insert", **{"target": self.target, "bus": self.bus, "insert": r["id"]}))
        lay.addWidget(edit)
        self.menu_for(w, r, i, n)
        fmt = r.get("format", "native")
        if fmt == "native":
            return w
        # A plugin: its vendor and format; a banner when it stopped or isn't here.
        from editbrain_shell import plugins_ui as PU
        if r.get("vendor"):
            name.setText(f"{r['name']} · {r['vendor']}")
        badge = CT.dim(QtWidgets.QLabel(fmt.upper()))
        badge.setToolTip(TX.tr("A {format} plugin, in a process of its own", format=fmt.upper()))
        lay.insertWidget(lay.indexOf(edit) - (1 if r["latency"] else 0), badge)
        if r.get("gui") and not r.get("missing") and not r.get("stopped"):
            win = H.tag(CT.Button(self.ctx, TX.tr("Close window") if r.get("editor") else TX.tr("Window"), kind="ghost", key=False), "audio.plugin_window")
            win.setToolTip(TX.tr("Its own window, floating over editbrain: changes made in it are kept, one undo step a drag"))
            win.clicked.connect(lambda: self.ctx.run("audio.plugin_window", target=self.target, bus=self.bus, insert=r["id"]))
            lay.addWidget(win)
        box = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(self.ctx.theme.size("space_1"))
        bl.addWidget(w)
        where = {"target": self.target, "bus": self.bus, "insert": r["id"]}
        if r.get("stopped"):
            CT.tone(name, self.ctx.theme, "danger")
            b = CT.Banner(self.ctx, TX.tr("{name} stopped working.", name=r['name']), TX.tr("{why}: it is bypassed so the sound carries on, and its settings are kept.", why=PU.plain_why(r['stopped'])), tone="danger",
                          buttons=[(TX.tr("Reload"), lambda: self.ctx.run("audio.reload_insert", **where), "primary", False),
                                   (TX.tr("Remove it"), lambda: self.ctx.run("audio.remove_insert", **where), "secondary", False)])
            b.text.setWordWrap(True)
            b.setToolTip(r["stopped"])
            bl.addWidget(b)
        elif r.get("missing"):
            who = r["name"] if f"({fmt.upper()})" in r["name"] else f"{r['name']} ({fmt.upper()})"
            b = CT.Banner(self.ctx, TX.tr("{who} isn't on this machine.", who=who),
                          TX.tr("The sound plays without it. Its settings and state are kept in the project and come back when it is installed."), tone="warn",
                          buttons=[(TX.tr("Scan again"), lambda: self.ctx.run("plugins.scan"), "secondary", False),
                                   (TX.tr("Replace…"), lambda: self.ctx.run("audio.replace_insert", **where), "secondary", False)])
            b.text.setWordWrap(True)
            bl.addWidget(b)
        return box
