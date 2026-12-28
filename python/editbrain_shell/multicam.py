"""The multicam grid on the source monitor (docs/sync-multicam-spec.md, "The grid").

Multicam grid (Sequence ▸ Multicam, or the record monitor's right-click) shows every angle
of the groups the record monitor's sequence plays, each in its tile on the source monitor,
ganged to the cut at no offset (the engine's OpenMulticamGrid): the tile in the cut is
outlined as it plays. A bar across the top of the source monitor holds the layout (1, 4,
9 or 16 a page), the page, the scope (picture, sound or both) and, during a live pass,
Keep and Drop.

Playing, a tile's number key or a click on it cuts there and switches: the first one
starts a live pass by itself, and stopping keeps it as a take (one undo step); Esc drops
it. Stopped, a number or a click switches the piece under the playhead, Ctrl cuts there
first. Shift and a number switches every piece between the marks. Up and Down open a preview
of the next or previous angle with something under the piece; Enter keeps it (or letting
go, when that is set), Esc goes back. Takes… lists the live passes kept, to lay one down
again or compare two.
"""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import runtime
from editbrain import text as TX
from editbrain_shell import controls as C

from . import actions as A
from .actions import action

FLICKS = 705_600_000
LAYOUT = "multicam.layout"
TRACKS_OFF = "timeline.tracks_off"  # the sequence's view value: the tracks whose selectors are off
RELEASE_KEEPS = "multicam.release_keeps"  # letting go of Up or Down keeps the preview
SCOPES = {"video": TX.tr_later("Picture"), "audio": TX.tr_later("Sound"), "both": TX.tr_later("Both")}


# Each angle's color by its tile (multicam_grid.rs COLORS): on its tile's caption, its
# pieces in the timeline and its stretches of a take.
ANGLE_COLOURS = ["#f2b134", "#9ccc65", "#ff9f6b", "#b39ddb", "#f48fb1", "#7cc4ff", "#e57373", "#4db6ac", "#dce775"]


def angle_colour(i):
    return QtGui.QColor(ANGLE_COLOURS[i % len(ANGLE_COLOURS)])


def state(sh):
    """The grid open on the source monitor: {"seq", "grid" (MulticamGridQuery's json),
    "pass" (a live pass under way, BeginLivePass's answer), "preview" (a step open)}."""
    return getattr(sh, "multicam", None)


def pref(sh, key, default):
    try:
        return sh.engine.preferences(key).get(key, default)
    except Exception:  # noqa: BLE001
        return default


def refresh(sh):
    """Bars and the timeline brought up to date with the grid."""
    for b in list(getattr(sh, "multicam_bars", [])):
        try:
            b.follow()
        except RuntimeError:  # its monitor closed
            sh.multicam_bars.remove(b)
    for h in list(getattr(sh, "widgets", {}).values()):  # the source monitor's Picture and Sound lists
        inst = getattr(h, "instance", None)
        if inst is not None and hasattr(inst, "follow_angles"):
            inst.follow_angles()


def open_source_grid(ctx, layout=None, page=0):
    """The group the source monitor holds shown there as tiles, every angle at once, in
    its own time with its sound: the outlined tile is the angle an edit cuts in, and a
    tile's number or a click on it chooses another. Marks and edits are the group's."""
    sh, e = ctx.shell, ctx.engine
    group = source_group(sh)
    if group is None:
        raise RuntimeError(TX.tr("load a multicam group in the source monitor first"))
    layout = int(layout or pref(sh, LAYOUT, 9))
    g = e.open_multicam_grid(clip=group[0], layout=layout, page=page)
    sh.multicam = {"seq": 0, "source": True, "group": group[0], "grid": g, "pass": None, "preview": None}
    refresh(sh)
    return g


def open_grid(ctx, layout=None, page=0):
    sh, e = ctx.shell, ctx.engine
    if (state(sh) or {}).get("source"):  # the source monitor's own group: its layout or page
        return open_source_grid(ctx, layout=layout, page=page)
    seq = sh.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("open a sequence in the record monitor first: the grid shows the angles of the groups it plays"))
    layout = int(layout or pref(sh, LAYOUT, 9))
    g = e.open_multicam_grid(seq, layout=layout, page=page)
    e.set_monitor("record")  # the keys and the playhead stay on the cut
    m = state(sh)
    sh.multicam = {"seq": seq, "grid": g, "pass": (m or {}).get("pass"), "preview": None}
    refresh(sh)
    return g


def close_grid(ctx):
    sh = ctx.shell
    if state(sh) is None:
        return
    if sh.multicam.get("pass"):
        end_pass(ctx, keep=True)
    try:
        ctx.engine.close_multicam_grid()
    finally:
        sh.multicam = None
        refresh(sh)


def forget(sh):
    """The grid gone from the source monitor (it loaded something else, or the record
    monitor another cut): the bars put away, a live pass kept."""
    m = state(sh)
    if m is None:
        return
    if m.get("pass"):
        try:
            end_pass(A.Context(sh, sh.focused_panel()), keep=True)
        except Exception as ex:  # noqa: BLE001
            sh.say(TX.tr("live pass: {problem}", problem=ex))
    sh.multicam = None
    try:
        sh.engine.close_multicam_grid()
    except Exception:  # noqa: BLE001
        pass
    refresh(sh)


def need(ctx):
    m = state(ctx.shell)
    if m is None:
        raise RuntimeError(TX.tr("the multicam grid isn't open: Sequence ▸ Multicam ▸ Multicam grid"))
    return m


def frame_flicks(sh):
    return sh.monitor_states["record"].frame_flicks()


def piece_at(ctx, seq, at):
    """The multicam piece on the cut's first picture track at sequence time `at`."""
    e = ctx.engine
    tl = e.timeline(seq)
    mcs = None
    for t in tl["tracks"]:
        if t.get("kind") != "Video":
            continue
        items = [i for i in t["items"] if isinstance(i.get("source"), dict) and "Clip" in i["source"]]
        if not items:
            continue
        if mcs is None:
            ids = sorted({i["source"]["Clip"]["clip"] for i in items})
            mcs = {o["id"] for o in e.objects(ids=ids) if o["kind"] == "editbrain.multicam"}
        for i in items:
            if i["source"]["Clip"]["clip"] in mcs and i["start"] <= at < i["start"] + i["dur"]:
                return i
    return None


def angle_of(m, key):
    angles = m["grid"].get("angles") or []
    if not 1 <= key <= len(angles):
        raise RuntimeError(TX.trn("there is no tile {key}: this group has {n} angle", "there is no tile {key}: this group has {n} angles", len(angles), key=key))
    return angles[key - 1]


def sequence_tracks(sh, seq):
    """A sequence's tracks [(id, "Video" or "Audio")] and those whose selectors are off:
    from the timeline when it shows that sequence, else asked of the engine."""
    tl = getattr(sh.widgets.get("timeline"), "instance", None)
    if tl is not None and getattr(tl, "sequence", 0) == seq and getattr(tl, "tracks", None):
        return [(t["id"], t["kind"]) for t in tl.tracks], set(tl.tracks_off)
    e = sh.engine
    return [(t["id"], t["kind"]) for t in e.timeline(seq)["tracks"]], set(e.view(seq).get(seq, {}).get(TRACKS_OFF) or [])


def switched(sh):
    """Which of the cut's tracks a switch changes: those whose selectors are on. With
    every selector on (as a sequence starts) the sound follows the picture."""
    seq = (state(sh) or {}).get("seq") or sh.monitor_states["record"].sequence
    if not seq:
        return [], []
    tracks, off = sequence_tracks(sh, seq)
    return tracks, [i for i, _ in tracks if i not in off]


def scope_of(sh):
    """What a switch changes, as the engine takes it: the tracks whose selectors are on."""
    _, on = switched(sh)
    if not on:
        raise RuntimeError(TX.tr("every track's selector is off: a switch changes the tracks whose selectors are on"))
    return "tracks:" + ",".join(str(i) for i in on)


def scope_kind(sh):
    """"video", "audio" or "both" when the selectors that are on are exactly the
    picture tracks, the sound tracks or all of them; None for any other choice."""
    try:
        tracks, on = switched(sh)
    except Exception:  # noqa: BLE001  (no sequence there now)
        return None
    on = set(on)
    for k, kinds in (("both", ("Video", "Audio")), ("video", ("Video",)), ("audio", ("Audio",))):  # not text
        if on and on == {i for i, kind in tracks if kind in kinds}:
            return k
    return None


def set_scope(sh, k):
    """The track selectors set so a switch changes the picture, the sound or both."""
    seq = (state(sh) or {}).get("seq") or sh.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("open a sequence in the record monitor first"))
    tracks, _ = sequence_tracks(sh, seq)
    kinds = {"video": ("Video",), "audio": ("Audio",), "both": ("Video", "Audio")}[k]  # not text
    off = sorted(i for i, kind in tracks if kind not in kinds)
    tl = getattr(sh.widgets.get("timeline"), "instance", None)
    if tl is not None and getattr(tl, "sequence", 0) == seq:
        tl.set_tracks_off(off)
    else:
        sh.engine.set_view(seq, TRACKS_OFF, off)


def switch(ctx, key, cut=False):
    """Tile `key`'s angle: playing, cut and switch there (a live pass started by the
    first); stopped, the piece under the playhead switched, or cut there first."""
    sh, e = ctx.shell, ctx.engine
    m = need(ctx)
    angle = angle_of(m, key)
    if m.get("source"):  # the source monitor's own group: the angle an edit cuts in
        source_angle(ctx, angle=angle)
        return None
    scope = scope_of(sh)
    rec = sh.monitor_states["record"]
    if rec.moving:
        # The first switch begins the pass (RecordSwitch with its sequence and scope).
        r = e.record_switch(angle) if m.get("pass") else e.record_switch(angle, scope=scope, sequence=m["seq"])
        if r.get("pass"):
            m["pass"] = r["pass"]
            sh.say(TX.tr("live pass: {take} — stop to keep it, Esc drops it", take=m["pass"].get("take", TX.tr("a take"))))
        m["switches"] = m.get("switches", 0) + 1
        refresh(sh)
        return r
    at = rec.frame * frame_flicks(sh)
    if cut:
        e.cut_and_switch(m["seq"], at, angle, scope)
    else:
        it = piece_at(ctx, m["seq"], at)
        if it is None:
            raise RuntimeError(TX.tr("no multicam piece under the playhead"))
        e.switch_range(m["seq"], it["start"], it["start"] + it["dur"], angle, scope)
    refresh(sh)
    return None


def switch_marked(ctx, key):
    """Every multicam piece between the record monitor's marks switched to tile `key`'s
    angle, cut at the marks: one undo step."""
    sh, e = ctx.shell, ctx.engine
    m = need(ctx)
    angle = angle_of(m, key)
    rec = sh.monitor_states["record"]
    if rec.mark_in is None or rec.mark_out is None or rec.mark_out <= rec.mark_in:
        raise RuntimeError(TX.tr("mark an in and an out on the cut first: Shift and a number switches between them"))
    e.switch_range(m["seq"], rec.mark_in, rec.mark_out, angle, scope_of(sh))
    refresh(sh)


def key_up(sh, key):
    """Up or Down let go: the preview kept, when that is set (multicam.release_keeps)."""
    m = state(sh)
    if m and m.get("preview") and key in ("arrowup", "arrowdown") and pref(sh, RELEASE_KEEPS, False):
        answer_preview(A.Context(sh, sh.focused_panel()), True)


def end_pass(ctx, keep=True):
    sh = ctx.shell
    m = state(sh)
    if not m or not m.get("pass"):
        return None
    name = m["pass"].get("take") or "a take"
    m["pass"], m["switches"] = None, 0
    try:
        r = ctx.engine.end_live_pass(keep=keep)
    finally:
        refresh(sh)
    sh.say(TX.tr("live pass kept as {name}: one undo step", name=name) if keep and r.get("kept") else TX.tr("live pass dropped"))
    return r


def follow_transport(sh):
    """The record monitor stopped during a live pass: the pass kept, as one undo step."""
    m = state(sh)
    if m and m.get("pass") and not sh.monitor_states["record"].moving:
        try:
            end_pass(A.Context(sh, sh.focused_panel()), keep=True)
        except Exception as ex:  # noqa: BLE001
            sh.say(TX.tr("live pass: {problem}", problem=ex))


def step(ctx, delta):
    sh, e = ctx.shell, ctx.engine
    m = need(ctx)
    if m.get("preview"):
        e.commit()  # the open one kept: stepping on goes from it
        m["preview"] = None
    it = piece_at(ctx, m["seq"], sh.monitor_states["record"].frame * frame_flicks(sh))
    if it is None:
        raise RuntimeError(TX.tr("no multicam piece under the playhead"))
    m["preview"] = e.step_angle(it["id"], delta)
    refresh(sh)
    return m["preview"]


def answer_preview(ctx, keep):
    m = state(ctx.shell)
    if not m or not m.get("preview"):
        return False
    m["preview"] = None
    if keep:
        ctx.engine.commit()
    else:
        ctx.engine.abort()
    refresh(ctx.shell)
    return True


DIGITS = {str(n): n for n in range(1, 10)}


def key(sh, key):
    """A key while the grid is open: 1–9 switch (Ctrl cuts first), Up and Down step,
    Enter keeps a step and Esc drops it, or drops a live pass. True when it was taken."""
    m = state(sh)
    if m is None:
        # No grid: with the keys in the source monitor and a group loaded there, Up and
        # Down turn it to the previous or next angle.
        if key in ("arrowup", "arrowdown") and (sh.focused_panel() or {}).get("id") == "source" and source_group(sh):
            try:
                source_angle(A.Context(sh, sh.focused_panel()), step=-1 if key == "arrowup" else 1)
            except Exception as ex:  # noqa: BLE001  (said, the key taken all the same)
                sh.say(f"multicam: {ex}")
            return True
        return False
    ctx = A.Context(sh, sh.focused_panel())
    if m.get("source"):
        # The source monitor's own group in tiles: a number chooses that tile's angle, Up
        # and Down the one before or after; nothing else is taken.
        try:
            if key in DIGITS:
                switch(ctx, DIGITS[key])
            elif key in ("arrowup", "arrowdown") and (sh.focused_panel() or {}).get("id") == "source":
                source_angle(ctx, step=-1 if key == "arrowup" else 1)
            else:
                return False
        except Exception as ex:  # noqa: BLE001  (said, the key taken all the same)
            sh.say(f"multicam: {ex}")
        return True
    try:
        if key in DIGITS:
            switch(ctx, DIGITS[key])
        elif key.startswith("ctrl+") and key[5:] in DIGITS:
            switch(ctx, DIGITS[key[5:]], cut=True)
        elif key.startswith("shift+") and key[6:] in DIGITS:
            switch_marked(ctx, DIGITS[key[6:]])
        elif key in ("arrowup", "arrowdown"):
            step(ctx, -1 if key == "arrowup" else 1)
        elif key == "enter" and m.get("preview"):
            answer_preview(ctx, True)
        elif key == "escape" and m.get("preview"):
            answer_preview(ctx, False)
        elif key == "escape" and m.get("pass"):
            end_pass(ctx, keep=False)
            sh.engine.pause()
        else:
            return False
    except Exception as ex:  # noqa: BLE001  (said, the key taken all the same)
        sh.say(f"multicam: {ex}")
    return True


def source_group(sh):
    """The multicam group the source monitor holds: (its id, its angles' names, the angle
    it shows: the group's default); None for anything else."""
    clip = getattr(sh.monitor_states.get("source"), "target", 0)
    if not clip:
        return None
    try:
        o = next(iter(sh.engine.objects(ids=[clip])), None)
    except Exception:  # noqa: BLE001  (gone)
        return None
    if o is None or o["kind"] != "editbrain.multicam":
        return None
    names = [a.get("name", "") for a in o["props"].get("editbrain.angles") or []]
    if not names:
        return None
    now = o["props"].get("editbrain.default_angle")
    return clip, names, now if now in names else names[0]


def source_angle(ctx, angle=None, step=0):
    """The source monitor's group turned to `angle` (or `step` angles on, round the end):
    the group's default angle, so it is the one shown the next time the group is loaded
    and the one an edit from the source cuts in. The monitor stays on its frame, its
    marks kept (they are the group's)."""
    sh, e = ctx.shell, ctx.engine
    g = source_group(sh)
    if g is None:
        raise RuntimeError(TX.tr("the source monitor holds no multicam group"))
    clip, names, now = g
    if angle is None:
        angle = names[(names.index(now) + step) % len(names)]
    if angle not in names:
        raise RuntimeError(TX.tr("this group has no angle {angle}: it has {names}", angle=angle, names=", ".join(names)))
    if angle == now:
        return angle
    grid = state(sh)
    if grid and grid.get("source"):
        # Shown in tiles: the monitor plays on as it is, the outline goes to this angle
        # and the group's sound becomes its sound.
        e.set_property(clip, "editbrain.default_angle", angle)
        grid["grid"] = e.multicam_grid()
        refresh(sh)
        sh.say(TX.tr("Source: angle {number} · {angle}", number=names.index(angle) + 1, angle=angle))
        return angle
    m = sh.monitor_states["source"]
    at = m.frame * m.frame_flicks()
    was = next((x.monitor for x in e.status().monitors if x.active), 2)
    e.set_property(clip, "editbrain.default_angle", angle)
    e.set_monitor("source")
    e.play_clip(clip, start_at=at)
    if was == 1:
        e.set_monitor("record")
    sh.say(TX.tr("Source: angle {number} · {angle}", number=names.index(angle) + 1, angle=angle))
    return angle


def tile_at(sh, widget, pos):
    """The tile under `pos` on the source monitor's picture `widget`: the canvas fitted
    whole in it, as the monitor shows it."""
    m = state(sh)
    if m is None:
        return None
    w, h = widget.width(), widget.height()
    cw, ch = 16, 9
    s = min(w / cw, h / ch)
    x0, y0 = (w - cw * s) / 2, (h - ch * s) / 2
    fx, fy = (pos.x() - x0) / (cw * s), (pos.y() - y0) / (ch * s)
    for t in m["grid"].get("tiles") or []:
        x, y, tw, th = t["rect"]
        if x <= fx < x + tw and y <= fy < y + th:
            return t
    return None


def click(sh, widget, e):
    """A press on the source monitor's picture while the grid is open: that tile."""
    if e.button() != QtCore.Qt.MouseButton.LeftButton:
        return False
    t = tile_at(sh, widget, e.position())
    if t is None:
        return True
    ctrl = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
    try:
        switch(A.Context(sh, sh.focused_panel()), t["key"], cut=ctrl)
    except Exception as ex:  # noqa: BLE001
        sh.say(f"multicam: {ex}")
    return True


class Bar(QtWidgets.QFrame):
    """Across the top of the source monitor while the grid shows."""

    def __init__(self, sh):
        super().__init__()
        self.sh = sh
        self.setObjectName("multicamBar")
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(11, 2, 4, 2)
        row.setSpacing(4)
        self.title = QtWidgets.QLabel()
        row.addWidget(self.title, 1)
        self.layouts = {}
        for n in (1, 4, 9, 16):
            b = self.button(str(n), f"multicam.layout_{n}", checkable=True)
            self.layouts[n] = b
            row.addWidget(b)
        row.addSpacing(6)
        self.prev = self.button("‹", "multicam.previous_page")
        self.page = QtWidgets.QLabel()
        self.next = self.button("›", "multicam.next_page")
        for w in (self.prev, self.page, self.next):
            row.addWidget(w)
        row.addSpacing(6)
        self.scopes = {}
        for k, t in SCOPES.items():
            b = self.button(TX.tr(t), f"multicam.scope_{k}", checkable=True)
            self.scopes[k] = b
            row.addWidget(b)
        row.addSpacing(6)
        self.live = QtWidgets.QLabel()
        row.addWidget(self.live)
        # Keep the one primary; Drop's key in a chip, not its words (docs/design-guide.md).
        ctx = C.ShellCtx(sh)
        self.keep = C.Button(ctx, TX.tr("Keep"), kind="primary", command="multicam.keep_pass", key=False)
        self.drop = C.Button(ctx, TX.tr("Drop"), command="multicam.drop_pass", key="Esc")
        for b, n in ((self.keep, "multicam.keep_pass"), (self.drop, "multicam.drop_pass")):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.setProperty("editbrain_action", n)
        row.addWidget(self.keep)
        row.addWidget(self.drop)
        row.addWidget(self.button(TX.tr("Takes…"), "multicam.takes"))
        row.addWidget(self.button("✕", "multicam.grid"))
        self.hide()
        if not hasattr(sh, "multicam_bars"):
            sh.multicam_bars = []
        sh.multicam_bars.append(self)

    def button(self, text, name, checkable=False):
        b = QtWidgets.QToolButton()
        b.setText(text)
        b.setCheckable(checkable)
        b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the keys stay on the cut
        a = A.ACTIONS.get(name)
        b.setToolTip(a.title if a else name)
        b.clicked.connect(lambda _=False, n=name: A.run(A.Context(self.sh, self.sh.focused_panel()), n))
        b.setProperty("editbrain_action", name)
        return b

    def follow(self):
        m = state(self.sh)
        self.setVisible(m is not None)
        if m is None:
            return
        g = m["grid"]
        self.title.setText(f"Multicam · {g.get('group_name') or 'group'} · {len(g.get('angles') or [])} angles")
        for n, b in self.layouts.items():
            b.setChecked(n == g.get("layout"))
        pages = g.get("pages", 1)
        self.page.setText(f"{g.get('page', 0) + 1} of {pages}")
        for w in (self.prev, self.page, self.next):
            w.setVisible(pages > 1)
        scope = scope_kind(self.sh)
        for k, b in self.scopes.items():
            b.setChecked(k == scope)
            b.setVisible(not m.get("source"))  # a group by itself: nothing to switch on a cut
        if m.get("source"):
            self.recording = False
            self.update()
            self.live.setText(TX.tr("Showing {angle}: a number or a click chooses the camera an edit cuts in", angle=g.get("shown") or TX.tr("an angle")))
            self.keep.setVisible(False)
            self.drop.setVisible(False)
            return
        on = bool(m.get("pass"))
        p = m.get("preview")
        self.recording = on
        self.update()
        if on:
            self.live.setText(f"<b style='color:{self.sh.theme.color('overwrite').name()}'>●</b> " + TX.trn("Live pass · {n} switch · stop to keep", "Live pass · {n} switches · stop to keep", m.get("switches", 0)))
        elif p:
            self.live.setText(TX.tr("Preview: {angle} · Enter keeps, Esc goes back", angle=p.get("preview")))
        else:
            self.live.setText(TX.tr("Playing: a number or a click cuts there · stopped: switches the piece"))
        self.keep.setVisible(on)
        self.drop.setVisible(on)


    def paintEvent(self, _):
        """A banner (docs/design-guide.md, rule 7): raised, its stripe red while a live pass
        records."""
        t = self.sh.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("raised"))
        p.fillRect(QtCore.QRect(0, 0, 3, self.height()), t.color("overwrite" if getattr(self, "recording", False) else "info"))
        p.setPen(t.color("line"))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


def take_strip(take, angles, w=240, h=12):
    """A take as a strip: each switch's angle in its color, from the pass's start to its stop."""
    pm = QtGui.QPixmap(w, h)
    pm.fill(QtGui.QColor("#3a3f46"))
    ev = sorted(take.get("events") or [], key=lambda x: x.get("t", 0))
    a, z = take.get("from") or 0, take.get("stop") or (ev[-1]["t"] if ev else 0)
    if not ev or z <= a:
        return pm
    p = QtGui.QPainter(pm)
    for k, x in enumerate(ev):
        end = ev[k + 1]["t"] if k + 1 < len(ev) else z
        x0, x1 = (x["t"] - a) / (z - a) * w, (end - a) / (z - a) * w
        i = angles.index(x["angle"]) if x["angle"] in angles else -1
        p.fillRect(QtCore.QRectF(x0, 0, max(x1 - x0, 1), h), angle_colour(i) if i >= 0 else QtGui.QColor("#5a6068"))
    p.end()
    return pm


LATENCY = "multicam.latency_frames"


def beep_file():
    """A short beep as a WAV in the user's cache, made once."""
    import math
    import os
    import struct
    import wave
    d = runtime.cache_dir()
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "latency_beep.wav")
    if not os.path.exists(path):
        rate, n = 48000, 48000 * 60 // 1000
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 1000 * i / rate) * min(1, (n - i) / 200))) for i in range(n)))
    return path


class Latency(QtWidgets.QDialog):
    """Tap along to a flash and a beep, once a second: how late the presses land, the
    first two left out, sets the offset live switches are moved back by."""

    BEATS, EVERY = 10, 1.0

    def flash_at_rest(self):
        self.flash.setStyleSheet(f"background: {self.theme.color('sunken').name()}; border-radius: 8px")

    def __init__(self, ctx):
        super().__init__(ctx.shell.windows[0] if getattr(ctx.shell, "windows", None) else None)
        self.ctx = ctx
        self.theme = ctx.shell.theme
        self.setWindowTitle(TX.tr("Live pass latency"))
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)  # the taps come here while it counts
        lay = QtWidgets.QVBoxLayout(self)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        self.flash = QtWidgets.QFrame()
        self.flash.setMinimumSize(360, 160)
        self.flash_at_rest()
        lay.addWidget(self.flash, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Offset:")))
        self.frames = QtWidgets.QSpinBox()
        self.frames.setRange(0, 30)
        self.frames.setSuffix(" frames")
        self.frames.setValue(int(pref(ctx.shell, LATENCY, 0) or 0))
        row.addWidget(self.frames)
        row.addStretch(1)
        self.start = QtWidgets.QPushButton(TX.tr("Start tapping"))
        self.save = QtWidgets.QPushButton(TX.tr("Use it"))
        close = QtWidgets.QPushButton(TX.tr("Close"))
        for b in (self.start, self.save, close):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            row.addWidget(b)
        lay.addLayout(row)
        self.start.clicked.connect(self.begin)
        self.save.clicked.connect(self.use)
        close.clicked.connect(self.reject)
        self.timer = QtCore.QTimer(self, interval=int(self.EVERY * 1000))
        self.timer.timeout.connect(self.tick)
        self.off = QtCore.QTimer(self, singleShot=True, interval=90)
        self.off.timeout.connect(self.flash_at_rest)
        self.sound = None
        try:
            from PySide6.QtMultimedia import QSoundEffect
            self.sound = QSoundEffect(self)
            self.sound.setSource(QtCore.QUrl.fromLocalFile(beep_file()))
        except Exception:  # noqa: BLE001  (no sound: the flash alone)
            self.sound = None
        self.beats, self.taps = [], []
        self.text.setText(TX.tr("Press Start, then tap Space (or any key) on each flash and beep, as you would press a tile's number. "
                          "Ten beats; the first two are left out."))
        self.resize(480, 300)

    def begin(self):
        self.beats, self.taps = [], []
        self.frames.setEnabled(False)
        self.setFocus()
        self.text.setText(TX.tr("Tap on each flash…"))
        self.timer.start()
        self.tick()

    def tick(self):
        if len(self.beats) >= self.BEATS:
            self.timer.stop()
            self.finish()
            return
        self.beats.append(QtCore.QDateTime.currentMSecsSinceEpoch() / 1000)
        self.flash.setStyleSheet(f"background: {self.theme.color('warn').name()}; border-radius: 8px")
        if self.sound is not None:
            self.sound.play()
        self.off.start()

    def keyPressEvent(self, e):
        if self.timer.isActive() and not e.isAutoRepeat():
            self.taps.append(QtCore.QDateTime.currentMSecsSinceEpoch() / 1000)
            return
        super().keyPressEvent(e)

    def lateness(self):
        """Each tap's lateness after its nearest beat, seconds, the first two beats' and
        any more than half a beat off left out."""
        out = []
        for t in self.taps:
            beat = min(self.beats, key=lambda b: abs(t - b))
            if self.beats.index(beat) >= 2 and abs(t - beat) < self.EVERY / 2:
                out.append(t - beat)
        return out

    def finish(self):
        self.frames.setEnabled(True)
        late = self.lateness()
        if len(late) < 4:
            self.text.setText(TX.trn("Only {n} tap counted: start again and tap on each beat.", "Only {n} taps counted: start again and tap on each beat.", len(late)))
            return
        late.sort()
        mid = late[len(late) // 2]
        rec = self.ctx.shell.monitor_states["record"]
        fps = rec.rate[0] / rec.rate[1]
        frames = max(0, round(mid * fps))
        self.frames.setValue(frames)
        self.text.setText(TX.trn("Your taps land {ms} ms late (the middle of {taps}): {n} frame at {fps} fps. Use it to move live switches back by that much.",
                                 "Your taps land {ms} ms late (the middle of {taps}): {n} frames at {fps} fps. Use it to move live switches back by that much.",
                                 frames, ms=f"{mid * 1000:.0f}", taps=len(late), fps=f"{fps:.3g}"))

    def use(self):
        self.ctx.engine.set_preference(LATENCY, self.frames.value())
        self.ctx.shell.say(TX.trn("live switches are moved back {n} frame", "live switches are moved back {n} frames", self.frames.value()))
        self.accept()


@action("multicam.latency", "Live pass latency…")
def latency_action(ctx):
    """Tap along to a flash and a beep to measure how late your presses land; live
    switches are moved back by that many frames."""
    Latency(ctx).exec()


class Takes(QtWidgets.QDialog):
    """The live passes kept on the cut: lay one down again, over its range or the marks,
    or compare two."""

    def __init__(self, ctx, seq):
        super().__init__(ctx.shell.windows[0] if getattr(ctx.shell, "windows", None) else None)
        self.ctx, self.seq = ctx, seq
        self.setWindowTitle(TX.tr("Takes"))
        lay = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        lay.addWidget(self.list, 1)
        self.diff = QtWidgets.QLabel()
        self.diff.setWordWrap(True)
        lay.addWidget(self.diff)
        row = QtWidgets.QHBoxLayout()
        self.apply = QtWidgets.QPushButton(TX.tr("Apply"))
        self.over = QtWidgets.QPushButton(TX.tr("Apply over the marks"))
        self.compare = QtWidgets.QPushButton(TX.tr("Compare the two chosen"))
        def latency():
            return TX.trn("Latency: {n} frame…", "Latency: {n} frames…", int(pref(ctx.shell, LATENCY, 0) or 0))

        lat = QtWidgets.QPushButton(latency())
        lat.clicked.connect(lambda: (Latency(ctx).exec(), lat.setText(latency())))
        row.addWidget(lat)
        close = QtWidgets.QPushButton(TX.tr("Close"))
        for b in (self.apply, self.over, self.compare):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.apply.clicked.connect(lambda: self.lay_down(marks=False))
        self.over.clicked.connect(lambda: self.lay_down(marks=True))
        self.compare.clicked.connect(self.do_compare)
        close.clicked.connect(self.accept)
        self.list.itemSelectionChanged.connect(self.enable)
        self.fill()
        self.resize(760, 360)

    def fill(self):
        self.list.clear()
        self.takes = self.ctx.engine.takes(self.seq)["takes"]
        ff = frame_flicks(self.ctx.shell)
        rec = self.ctx.shell.monitor_states["record"]
        angles = (state(self.ctx.shell) or {}).get("grid", {}).get("angles") or []
        for t in reversed(self.takes):
            span = f"{rec.timecode(t['from'] // ff)} – {rec.timecode(t['stop'] // ff)}" if t.get("stop") is not None else ""
            punch = " · punch-in" if t.get("punch") else ""
            it = QtWidgets.QListWidgetItem(f"{t['name']}  ·  {len(t.get('events') or [])} switches  ·  {span}{punch}")
            it.setData(QtCore.Qt.ItemDataRole.UserRole, t["id"])
            it.setIcon(QtGui.QIcon(take_strip(t, angles)))
            self.list.setIconSize(QtCore.QSize(240, 12))
            self.list.addItem(it)
        if not self.takes:
            self.list.addItem(TX.tr("No takes yet: play the cut and press a tile's number to start a live pass."))
        self.enable()

    def chosen(self):
        return [i.data(QtCore.Qt.ItemDataRole.UserRole) for i in self.list.selectedItems() if i.data(QtCore.Qt.ItemDataRole.UserRole)]

    def enable(self):
        n = len(self.chosen())
        self.apply.setEnabled(n == 1)
        self.over.setEnabled(n == 1)
        self.compare.setEnabled(n == 2)

    def lay_down(self, marks):
        take = self.chosen()[0]
        rec = self.ctx.shell.monitor_states["record"]
        kw = {}
        if marks:
            if rec.mark_in is None or rec.mark_out is None:
                self.diff.setText(TX.tr("Mark an in and an out on the cut first."))
                return
            kw = {"frm": rec.mark_in, "to": rec.mark_out}
        self.ctx.engine.apply_take(take, sequence=self.seq, **kw)
        self.diff.setText(TX.tr("Laid down: one undo step."))

    def do_compare(self):
        a, b = self.chosen()
        d = self.ctx.engine.takes(self.seq, a=a, b=b).get("diff") or []
        ff = frame_flicks(self.ctx.shell)
        rec = self.ctx.shell.monitor_states["record"]
        names = {t["id"]: t["name"] for t in self.takes}
        if not d:
            self.diff.setText(TX.tr("{one} and {other} make the same cut where both lay one down.", one=names.get(a), other=names.get(b)))
            return
        lines = [TX.tr("{start} – {end}: {angle} in {one}, {other_angle} in {other}", start=rec.timecode(x["from"] // ff), end=rec.timecode(x["to"] // ff),
                       angle=x["a"] or TX.tr("nothing"), one=names.get(a), other_angle=x["b"] or TX.tr("nothing"), other=names.get(b)) for x in d[:12]]
        self.diff.setText(TX.tr("Where they differ:") + "\n" + "\n".join(lines) + ("\n" + TX.tr("…and {more} more", more=len(d) - 12) if len(d) > 12 else ""))


@action("multicam.grid", "Multicam grid")
def grid_action(ctx, layout=None):
    """Show every angle of the record monitor's cut in tiles on the source monitor, ganged
    to it, or put the source monitor back. Playing, a tile's number or a click cuts there
    (a live pass, kept when you stop); stopped, it switches the piece under the playhead."""
    if state(ctx.shell) is not None and layout is None:
        close_grid(ctx)
        return None
    return open_grid(ctx, layout=layout)


def _layout(n):
    @action(f"multicam.layout_{n}", lambda: TX.trn("{n} tile a page", "{n} tiles a page", n))
    def fn(ctx):
        """The grid with this many tiles a page (remembered)."""
        ctx.engine.set_preference(LAYOUT, n)
        return open_grid(ctx, layout=n)
    return fn


for _n in (1, 4, 9, 16):
    _layout(_n)


@action("multicam.next_page", "Next page of tiles")
def next_page(ctx):
    """The grid's next page of angles (the number keys still go by tile number)."""
    m = need(ctx)
    g = m["grid"]
    return open_grid(ctx, layout=g["layout"], page=(g["page"] + 1) % g["pages"])


@action("multicam.previous_page", "Previous page of tiles")
def previous_page(ctx):
    """The grid's previous page of angles."""
    m = need(ctx)
    g = m["grid"]
    return open_grid(ctx, layout=g["layout"], page=(g["page"] - 1) % g["pages"])


def _scope(k, title):
    @action(f"multicam.scope_{k}", {"video": TX.tr_later("Switch the picture"), "audio": TX.tr_later("Switch the sound"), "both": TX.tr_later("Switch picture and sound")}[k])
    def fn(ctx):
        """What a switch changes: the picture, the sound, or both. It sets the timeline's
        track selectors (the picture tracks' on, the sound tracks' on, or all of them): a
        switch changes the tracks whose selectors are on, so with all on the sound
        follows the picture."""
        set_scope(ctx.shell, k)
        refresh(ctx.shell)
    return fn


for _k, _t in SCOPES.items():
    _scope(_k, _t)


@action("multicam.switch", "Switch to a tile's angle")
def switch_action(ctx, key=1, cut=False):
    """Tile `key`'s angle: playing, cut there (a live pass); stopped, the piece under the
    playhead switched, or with cut, cut there first."""
    return switch(ctx, int(key), cut=bool(cut))


@action("multicam.keep_pass", "Keep the live pass")
def keep_pass(ctx):
    """Stop and keep the live pass as a take: one undo step."""
    ctx.engine.pause()
    return end_pass(ctx, keep=True)


@action("multicam.drop_pass", "Drop the live pass")
def drop_pass(ctx):
    """Stop and drop the live pass: the cut as it was before it."""
    r = end_pass(ctx, keep=False)
    ctx.engine.pause()
    return r


@action("multicam.step_previous", "Preview the previous angle")
def step_previous(ctx):
    """A preview of the angle before this piece's, skipping any with nothing under it:
    Enter keeps it, Esc goes back."""
    return step(ctx, -1)


@action("multicam.step_next", "Preview the next angle")
def step_next(ctx):
    """A preview of the angle after this piece's, skipping any with nothing under it."""
    return step(ctx, 1)


@action("multicam.release_keeps", "Letting go of the step keys keeps the preview")
def release_keeps(ctx):
    """Stepping: keep the preview as soon as Up or Down is let go, rather than waiting for
    Enter (Esc while it is held still goes back). On or off."""
    on = not pref(ctx.shell, RELEASE_KEEPS, False)
    ctx.engine.set_preference(RELEASE_KEEPS, on)
    ctx.shell.say(TX.tr("letting go of ↑ ↓ keeps the preview") if on else TX.tr("↑ ↓ preview until Enter keeps it"))


@action("multicam.switch_marked", "Switch between the marks")
def switch_marked_action(ctx, key=1):
    """Every multicam piece between the record monitor's marks switched to tile `key`'s
    angle (Shift and its number in the grid)."""
    return switch_marked(ctx, int(key))


@action("multicam.source_grid", "Source monitor: every angle at once")
def source_grid_action(ctx):
    """Show the group in the source monitor as tiles, every angle at once, playing in its
    own time with its sound; again, back to one angle. The outlined tile is the angle an
    edit cuts in: a tile's number or a click on it, or Up and Down, chooses another."""
    m = state(ctx.shell)
    if m is not None and m.get("source"):
        close_grid(ctx)
        return None
    if m is not None:
        close_grid(ctx)
    return open_source_grid(ctx)


@action("multicam.source_next", "Source monitor: the next angle")
def source_next(ctx):
    """Turn the group in the source monitor to its next angle (Down with the keys in the
    source monitor): what it shows, and what an edit from it cuts in."""
    return source_angle(ctx, step=1)


@action("multicam.source_previous", "Source monitor: the previous angle")
def source_previous(ctx):
    """Turn the group in the source monitor to its previous angle (Up with the keys in the
    source monitor)."""
    return source_angle(ctx, step=-1)


def source_sound(sh):
    """The angle whose sound the source monitor's group plays and cuts in: None while the
    sound follows the picture."""
    clip = getattr(sh.monitor_states.get("source"), "target", 0)
    try:
        o = next(iter(sh.engine.objects(ids=[clip])), None) if clip else None
    except Exception:  # noqa: BLE001  (gone)
        return None
    if o is None or o["kind"] != "editbrain.multicam":
        return None
    names = [a.get("name", "") for a in o["props"].get("editbrain.angles") or []]
    s = o["props"].get("editbrain.sound_angle")
    return s if s in names else None


@action("multicam.source_sound", "Source monitor: sound from an angle")
def source_sound_action(ctx, angle=""):
    """The sound of the group in the source monitor taken from the angle named, whatever
    picture it shows: what is heard there, and what an edit from it cuts in on the
    sound tracks. No angle named: the sound follows the picture again. Kept with the
    group. (The source monitor's Sound list.)"""
    sh, e = ctx.shell, ctx.engine
    g = source_group(sh)
    if g is None:
        raise RuntimeError(TX.tr("the source monitor holds no multicam group"))
    clip, names, _ = g
    if angle and angle not in names:
        raise RuntimeError(TX.tr("this group has no angle {angle}: it has {names}", angle=angle, names=", ".join(names)))
    if (source_sound(sh) or "") == angle:
        return angle
    if angle:
        e.set_property(clip, "editbrain.sound_angle", angle)
    else:
        e.set_property(clip, "editbrain.sound_angle", remove=True)
    sh.say(TX.tr("The group's sound: from {angle}", angle=angle) if angle else TX.tr("The group's sound follows its picture"))
    refresh(sh)
    return angle


@action("multicam.source_angle", "Source monitor: show an angle")
def source_angle_action(ctx, angle=""):
    """Turn the group in the source monitor to the angle named."""
    return source_angle(ctx, angle=angle or None)


@action("multicam.piece_angle", "Switch a multicam piece to an angle")
def piece_angle(ctx, sequence=0, start=0, end=0, angle=""):
    """Every multicam piece of `sequence` from `start` to `end` (flicks) switched to
    `angle`, as the grid's scope says (picture, sound or both): one undo step. A
    timeline piece's right-click ▸ Angle sends its own span."""
    if not (sequence and angle and end > start):
        raise RuntimeError(TX.tr("right-click a multicam piece in the timeline ▸ Angle"))
    ctx.engine.switch_range(sequence, start, end, angle, scope_of(ctx.shell), label=TX.tr("switch to {angle}", angle=angle))
    refresh(ctx.shell)


@action("multicam.takes", "Takes…")
def takes_action(ctx):
    """The live passes kept on the record monitor's cut: lay one down again, over its
    range or the marks, or compare two."""
    seq = (state(ctx.shell) or {}).get("seq") or ctx.shell.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("open a sequence in the record monitor first"))
    Takes(ctx, seq).exec()


# Clip ▸ Multicam: a multicam clip made of the clips chosen in a bin.
MAKE_MENU = [("multicam.make_by_waveform", TX.tr_later("By waveform")), ("multicam.make_by_timecode", TX.tr_later("By timecode")),
             ("multicam.make_by_in", TX.tr_later("By in marks")), ("multicam.make_by_out", TX.tr_later("By out marks"))]

# Sequence ▸ Multicam. The grid's layout and pages are its own buttons and the latency a
# setting: their homes are in actions.NOT_IN_BAR.
MENU = [("multicam.grid", TX.tr_later("Multicam grid")), ("multicam.source_grid", TX.tr_later("Source monitor: every angle at once")), None,
        ("multicam.scope_video", TX.tr_later("Switch the picture")), ("multicam.scope_audio", TX.tr_later("Switch the sound")), ("multicam.scope_both", TX.tr_later("Switch both")), None,
        ("multicam.step_previous", TX.tr_later("Preview the previous angle")), ("multicam.step_next", TX.tr_later("Preview the next angle")), None,
        ("multicam.keep_pass", TX.tr_later("Keep the live pass")), ("multicam.drop_pass", TX.tr_later("Drop the live pass")), ("multicam.takes", TX.tr_later("Takes…"))]


def chosen_in_bins(shell):
    """The clips chosen in the bins: those chosen in the bin used last (clips only: a
    multicam is synced already); else every clip of the bins, and of the bins in the
    folders, chosen in the Bins panel."""
    engine = shell.engine
    last = shell.last_focused.get("bin")
    bins = [last] if last else []
    bins += [pid for pid, h in shell.widgets.items() if h.panel["kind"] == "bin" and pid not in bins]
    for pid in bins:
        h = shell.widgets.get(pid)
        inst = getattr(h, "instance", None)
        try:
            ids = [i for i in inst.chosen() if (inst.by_id.get(i) or {}).get("kind") == "editbrain.clip"] if inst is not None else []
        except Exception:  # noqa: BLE001  (a bin going)
            ids = []
        if ids:
            return ids
    tree = getattr(shell.widgets.get("bins"), "instance", None)
    try:
        picked = list(tree.chosen()) if tree is not None else []
    except Exception:  # noqa: BLE001
        picked = []
    if not picked:
        return []
    objs = {o["id"]: o for o in engine.objects(kinds=["editbrain.bin", "editbrain.folder"])}
    todo, inside = list(picked), []
    while todo:
        oid = todo.pop()
        o = objs.get(oid)
        if o is None:
            continue
        if o["kind"] == "editbrain.folder":
            todo += [i for i, x in objs.items() if (x.get("props") or {}).get("editbrain.parent") == oid]
        else:
            inside += [i for i in (o.get("props") or {}).get("editbrain.contents") or [] if i not in inside]
    if not inside:
        return []
    # Of what the bins hold, the clips to sync (no sequence, title or subclip): the engine's to say.
    keep = {c["id"] for c in engine.sync_map(inside, sources=True)["clips"]}
    return [i for i in inside if i in keep]


# How a multicam clip's angles are lined up: its title (the English is the undo step's name) and what is said when it is made.
MAKE = {"sound": (TX.tr_later("Multicam by waveform"), lambda name, n: TX.trn("made {name}: {n} angle, lined up by waveform", "made {name}: {n} angles, lined up by waveform", n, name=name)),
        "timecode": (TX.tr_later("Multicam by timecode"), lambda name, n: TX.trn("made {name}: {n} angle, lined up by timecode", "made {name}: {n} angles, lined up by timecode", n, name=name)),
        "in": (TX.tr_later("Multicam by in marks"), lambda name, n: TX.trn("made {name}: {n} angle, lined up by in marks", "made {name}: {n} angles, lined up by in marks", n, name=name)),
        "out": (TX.tr_later("Multicam by out marks"), lambda name, n: TX.trn("made {name}: {n} angle, lined up by out marks", "made {name}: {n} angles, lined up by out marks", n, name=name))}
SYNC = {"sound": TX.tr_later("Sync by waveform"), "timecode": TX.tr_later("Sync by timecode")}


def tell(sh, title, why):
    """Work that was asked for and made nothing: said where it can't be missed."""
    sh.tell(TX.tr("{title} made nothing.\n\n{why}", title=title, why=why))


def by_sound(sh, n, title, saying, ask, then, wait, reading=None):
    """`ask(engine)` (a command that matches clips by their sound, or looks at each one's
    file, and makes something of them), then `then(its answer)`. Reading the sound takes
    a while the first time, a minute for long clips on shared storage: unless `wait`, it
    is asked on a thread of its own with its own connection, shown in the activity
    indicator, the shell free meanwhile; what `then` says or why nothing was made is
    told when it is done."""
    if wait:
        return then(ask(sh.engine))
    if getattr(sh, "lining_up", None):
        raise RuntimeError(TX.tr("clips are being lined up by their sound already: wait for that to finish"))
    import threading
    from editbrain.client import Engine
    box = {}

    def work():
        try:
            box["got"] = ask(Engine(sh.engine.path))
        except Exception as ex:  # noqa: BLE001  (told when it is back)
            box["error"] = str(ex)

    t = threading.Thread(target=work, daemon=True, name="editbrain-line-up")
    timer = QtCore.QTimer(sh.windows[0] if sh.windows else None)
    timer.setInterval(150)

    def back():
        if t.is_alive():
            return
        timer.stop()
        sh.lining_up = None
        try:
            if "error" in box:
                raise RuntimeError(box["error"])
            then(box["got"])
        except Exception as ex:  # noqa: BLE001
            tell(sh, title, str(ex))

    timer.timeout.connect(back)
    reading = reading or TX.trn("reading the sound of {n} clip and matching them", "reading the sound of {n} clips and matching them", n)
    sh.lining_up = {"short": saying, "tip": f"{title}: {reading}", "timer": timer}
    sh.say(TX.tr("{title}: {doing}… (the first time a clip's sound is read can take a minute)", title=title, doing=saying.lower()))
    t.start()
    timer.start()
    return None


def make_multicam(ctx, clips, how, wait=False):
    """A multicam clip of the chosen clips (the engine's MakeMulticam: each an angle of
    its own, those with picture first), lined up by `how`, and listed in the bin beside
    the first. One undo step; returns its id. By sound it is made when the sound has
    been read and matched (by_sound): at once with `wait`, for a script."""
    sh = ctx.shell
    clips = list(dict.fromkeys(clips or [])) or chosen_in_bins(sh)
    label, say_made = MAKE[how]
    title = TX.tr(label)

    def ask(e):
        return e.make_multicam(clips, how, label=label)

    def made(got):
        sh.say(say_made(got["name"], len(got["angles"])))
        return got["id"]

    if how == "sound":
        if not wait:
            ctx.engine.make_multicam(clips, how, check=True)  # what can't be made is refused before a thread is started for it
        return by_sound(sh, len(clips), title, TX.trn("Lining up {n} angle by their sound", "Lining up {n} angles by their sound", len(clips)), ask, made, wait)
    if wait:
        return made(ask(ctx.engine))
    try:
        return made(ask(ctx.engine))
    except Exception as ex:  # noqa: BLE001  (from a menu: told, not left in the status bar)
        tell(sh, title, str(ex))
        return None


@action("multicam.make_by_waveform", "Multicam by waveform")
def make_by_waveform(ctx, clips=(), wait=False):
    """A multicam clip of the chosen clips, each an angle, lined up by their sound, and
    listed in the bin beside the first. For a take's cameras (and its recorder), each
    with sound. One that matches nothing is named, and nothing is made. Their sound is
    read and matched in the background (the activity indicator says so): the multicam
    appears when that is done, or a box says why none was made. `wait`: done before
    this returns, for a script."""
    return make_multicam(ctx, clips, "sound", wait)


@action("multicam.make_by_timecode", "Multicam by timecode")
def make_by_timecode(ctx, clips=(), wait=False):
    """A multicam clip of the chosen clips, each an angle, lined up by their timecode
    (the same timecode is the same moment in each), and listed in the bin beside the
    first."""
    return make_multicam(ctx, clips, "timecode", wait)


@action("multicam.make_by_in", "Multicam by in marks")
def make_by_in(ctx, clips=(), wait=False):
    """A multicam clip of the chosen clips, each an angle, lined up by each one's mark in
    (a clap, a flash), and listed in the bin beside the first."""
    return make_multicam(ctx, clips, "in", wait)


@action("multicam.make_by_out", "Multicam by out marks")
def make_by_out(ctx, clips=(), wait=False):
    """A multicam clip of the chosen clips, each an angle, lined up by each one's mark
    out (a tail slate), and listed in the bin beside the first."""
    return make_multicam(ctx, clips, "out", wait)


def sync_pairs(ctx, clips, how, wait=False):
    """Sound put to picture for the chosen clips (the engine's SyncPairs): each clip with
    picture and the clip of sound alone that runs with it (by their sound, or by
    timecode) made a synced clip beside the picture's. Returns the synced clips made
    (without `wait`: None, made when the clips have been looked at, as by_sound says)."""
    sh = ctx.shell
    clips = list(dict.fromkeys(clips or [])) or chosen_in_bins(sh)
    label = SYNC[how]
    title = TX.tr(label)

    def ask(e):
        return e.sync_pairs(clips, how, label=label)

    def made(got):
        n, left = len(got["made"]), got.get("left") or []
        none = ""
        if left:
            none = (TX.tr("no sound found for {names} and more", names=", ".join(left[:4])) if len(left) > 4
                    else TX.tr("no sound found for {names}", names=", ".join(left[:4])))
        sh.say(TX.trn("{title}: {n} synced clip made", "{title}: {n} synced clips made", n, title=title) + (f"; {none}" if none else ""))
        return got["made"]

    if not wait:
        ctx.engine.sync_pairs(clips, how, check=True)  # what can't be paired is refused before a thread is started for it
    if how == "sound":
        return by_sound(sh, len(clips), title, TX.trn("Lining up {n} clip by their sound", "Lining up {n} clips by their sound", len(clips)), ask, made, wait)
    return by_sound(sh, len(clips), title, TX.trn("Lining up {n} clip by their timecode", "Lining up {n} clips by their timecode", len(clips)), ask, made, wait,
                    reading=TX.trn("looking at {n} clip's timecode", "looking at {n} clips' timecode", len(clips)))


@action("sync.by_waveform", "Sync by waveform")
def sync_by_waveform(ctx, clips=(), wait=False):
    """Sound put to picture by their sound: each chosen clip with picture and the chosen
    clip of sound alone recorded with it made a synced clip, beside the picture's in its
    bin. One undo step. Their sound is read and matched in the background, as Multicam
    by waveform's is. (Cameras into a multicam: Clip ▸ Multicam.)"""
    return sync_pairs(ctx, clips, "sound", wait)


@action("sync.by_timecode", "Sync by timecode")
def sync_by_timecode(ctx, clips=(), wait=False):
    """Sound put to picture by timecode: each chosen clip with picture and the chosen
    clip of sound alone whose timecode runs with it made a synced clip, beside the
    picture's in its bin. One undo step."""
    return sync_pairs(ctx, clips, "timecode", wait)


@action("sync.clips", "Sync the chosen clips…")
def sync_clips(ctx, clips=()):
    """The Sync panel for these clips (a bin's chosen; none: those chosen in the bins, else every clip of a small project): check them, give
    them devices and roles, sync them by sound and group them."""
    clips = list(clips or []) or chosen_in_bins(ctx.shell)  # from the menu bar: the bins' chosen (none: the panel says how to choose)
    A.reveal(ctx.shell, *next((p[1], p[2], p[3], p[4], p[5]) for p in A.PANELS if p[0] == "window.sync"))
    h = ctx.shell.widgets.get("sync") or next((h for h in ctx.shell.widgets.values() if h.panel["kind"] == "sync"), None)
    if h is not None and h.instance is not None:
        h.instance.set_clips(clips)
