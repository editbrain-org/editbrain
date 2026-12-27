"""The Particles panel (Window ▸ Tools ▸ Particles, the tool strip's Particles): the particle clip
under the record playhead (else in the source monitor), set up (item 8, step 3:
docs/tracking-particles-spec.md; the engine draws it, crates/particles).

Look: snow, rain, sparks, embers, lights, dust, a muzzle flash; choosing one keeps
where they come from. From: the whole frame, above it (falling in), below it (rising),
a point, a line, or a tracked point of the shot under the particle clip (Tracking
panel), the particles born where the point was at each moment, an offset from it if
wanted. How they move: amount (a second), life, speed, direction and spread, gravity,
wind, size; colors from birth to death, opacity, dots or streaks, glowing (added to the
picture) or laid over. Change seed throws them again the same way; Fire on this frame
gives a muzzle flash (or any look) a burst here.

Sound (step 4): Listen has the engine work out the sound under the particle clip (the
mix as heard, or every track), frame by frame from its samples (level, bass, mids,
highs, beats, sixteen bands), and keep it on the clip, so playing, scrubbing and
rendering show the same. Then any look can follow it (opacity with the
loudness, size with the bass, particles thrown on each beat), and the music looks
(Burst, Ring, Flow, Drift) are drawn from it.

Simulated (step 6): Kind ▸ Simulated carries them from frame to frame instead, for what a
formula can't do: a floor they land on and bounce off, pushing each other apart, pulled
to the middle. The engine keeps checkpoints as it goes, so scrubbing re-runs only from
the nearest one; the same settings always give the same particles.

Sprites and the library (step 9): Sprite draws each particle as a picture instead of a
soft dot: a puff of smoke, a star, a snowflake, a leaf, a ring (built in), a picture of
your own (a PNG with alpha), or a short clip whose frames play per particle; Spin turns
them, Tinted colors them. Save as a look… keeps the settings as a look of your own,
listed after the built-in ones (Mine), for any particle clip.

Bake to media (step 8): the engine writes the particle clip out at the sequence's size
and rate, as ProRes 4444 with its alpha (into the library; it then takes the particle
clip's place in the cut, glowing looks keeping the Add blend), or as DNxHR with a DNxHR
matte beside it (in the output folder, for another editor, the recipe beside them as
JSON); the recipe is kept on the baked clip, so it can be baked again.

Performing (step 5): Record what I move, then play over the particle clip and move its
controls: each move is noted at the frame it was made, and when play stops the take is
kept on the clip as one undo step (undo takes it back), replacing only the controls
touched, over the frames the take covered. The Lanes under the controls show each
performed control over the clip's frames; drag on a lane while stopped to draw it, or
right-click it to clear it. Particles take a performed control as it was when they
were born, so a move shapes what is thrown from then on. Each change is one undo step on the
clip, and every place the clip is cut in shows it.
"""

import copy

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import particles as P
from editbrain_shell.actions import FLICKS

FROM = [("frame", TX.tr_later("The whole frame")), ("above", TX.tr_later("Above the frame")), ("below", TX.tr_later("Below the frame")), ("point", TX.tr_later("A point")), ("line", TX.tr_later("A line")), ("track", TX.tr_later("A tracked point"))]
# The sliders: (key in the document, label, low, high, decimals, unit, how the value goes in).
NUMS = [("rate", TX.tr_later("Amount"), 0, 3000, 0, "/s"), ("life", TX.tr_later("Life"), 0.05, 30, 2, "s"), ("speed", TX.tr_later("Speed"), 0, 5, 3, ""), ("direction", TX.tr_later("Direction"), -360, 360, 0, "°"),
        ("spread", TX.tr_later("Spread"), 0, 360, 0, "°"), ("gravity", TX.tr_later("Gravity"), -5, 5, 3, ""), ("wind", TX.tr_later("Wind"), -2, 2, 3, ""), ("size", TX.tr_later("Size"), 0.0005, 0.3, 4, ""),
        ("opacity", TX.tr_later("Opacity"), 0, 1, 2, "")]
RANGED = ("life", "speed", "size")  # kept as [lo, hi]: the field sets their middle, the spread kept
# The controls a performance records (the engine reads them at each particle's birth).
PERFORMED = ("rate", "speed", "direction", "spread", "gravity", "wind", "size")


class Lanes(QtWidgets.QWidget):
    """Each performed control over the particle clip's frames: a lane each, its line drawn.
    Drag on one while stopped to draw it; its right-click clears it."""

    ROW = 22

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.drawing = None  # (name, {frame: value}) while a lane is drawn
        self.setMinimumWidth(1)
        H.tag(self, "panel/particles")

    def names(self):
        return [n for n in PERFORMED if ((self.panel.doc or {}).get("keys") or {}).get(n)]

    def sizeHint(self):
        return QtCore.QSize(200, max(1, len(self.names())) * self.ROW + 4)

    def frames(self):
        return max(1, int((self.panel.doc or {}).get("frames") or 240))

    def range_of(self, name):
        spec = next((x for x in NUMS if x[0] == name), None)
        return (spec[2], spec[3]) if spec else (0.0, 1.0)

    def paintEvent(self, _):
        t = self.panel.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        names = self.names()
        if not names:
            p.setPen(t.color("text_dim"))
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, TX.tr("No performed controls yet"))
            return
        n, w = self.frames(), self.width()
        for row, name in enumerate(names):
            y0 = row * self.ROW
            p.fillRect(0, y0 + 1, w, self.ROW - 2, t.color("sunken"))
            p.setPen(t.color("text"))
            p.drawText(QtCore.QRect(4, y0, 80, self.ROW), QtCore.Qt.AlignmentFlag.AlignVCenter, name)
            lo, hi = self.range_of(name)
            ks = (self.drawing[1] if self.drawing and self.drawing[0] == name else None) or {k["t"]: k["v"] for k in self.panel.doc["keys"][name]}
            pts = [QtCore.QPointF(f / n * w, y0 + self.ROW - 3 - (min(hi, max(lo, v)) - lo) / (hi - lo or 1) * (self.ROW - 6)) for f, v in sorted(ks.items())]
            p.setPen(QtGui.QPen(t.color("focus"), 1.5))
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
            for q in pts:
                p.drawEllipse(q, 1.5, 1.5)

    def at(self, pos):
        names = self.names()
        row = int(pos.y() // self.ROW)
        if not 0 <= row < len(names):
            return None, 0, 0.0
        name = names[row]
        lo, hi = self.range_of(name)
        f = int(round(pos.x() / max(1, self.width()) * self.frames()))
        v = lo + (1 - (pos.y() - row * self.ROW - 3) / (self.ROW - 6)) * (hi - lo)
        return name, max(0, f), min(hi, max(lo, v))

    def mousePressEvent(self, e):
        name, f, v = self.at(e.position())
        if name is None:
            return
        if e.button() == QtCore.Qt.MouseButton.RightButton:
            return self.panel.lane_menu(name, e.globalPosition().toPoint())
        self.drawing = (name, {k["t"]: k["v"] for k in self.panel.doc["keys"][name]})
        self.drawing[1][f] = v
        self.update()

    def mouseMoveEvent(self, e):
        if self.drawing is None:
            return
        name, f, v = self.at(QtCore.QPointF(e.position().x(), self.names().index(self.drawing[0]) * self.ROW + max(3.0, min(self.ROW - 3.0, e.position().y() - self.names().index(self.drawing[0]) * self.ROW))))
        if name == self.drawing[0]:
            self.drawing[1][f] = v
            self.update()

    def mouseReleaseEvent(self, e):
        if self.drawing is None:
            return
        name, ks = self.drawing
        self.drawing = None
        self.panel.set_lane(name, ks)


WHITE = QtGui.QColor(QtCore.Qt.GlobalColor.white).name()  # a particle's color when none is set (data, not chrome)


class Swatch(QtWidgets.QToolButton):
    def __init__(self, tip, on_change):
        super().__init__()
        self.colour = WHITE
        self.on_change = on_change
        self.setToolTip(tip)
        self.setMinimumSize(28, 20)
        self.clicked.connect(self.choose)

    def set_colour(self, c):
        self.colour = c
        self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect().adjusted(2, 2, -2, -2), QtGui.QColor(self.colour))

    def choose(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.colour), self, TX.tr("Color"))
        if c.isValid():
            self.set_colour(c.name())
            self.on_change()


@registry.panel("particles", "Particles")
class Particles(registry.Panel):
    """The particle clip under the record playhead, set up."""

    def build(self):
        th = self.ctx.theme
        sp = int(th.size("space_3"))
        self.clip = 0
        self.doc = None
        self.item = None  # the particle item on the record monitor, and the shot under it
        self.shot = None
        self.seen = None
        self.filling = False
        root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(sp, sp, sp, sp)
        outer.setSpacing(sp)
        self.title = CT.dim(QtWidgets.QLabel(TX.tr("No particle clip under the playhead: Bin ▸ New ▸ Particles… makes one")))
        self.title.setWordWrap(True)
        self.title.setMinimumWidth(1)
        outer.addWidget(self.title)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        body = QtWidgets.QWidget()
        form = self.form = QtWidgets.QFormLayout(body)
        form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.look = QtWidgets.QComboBox()
        self.fill_looks()
        self.look.currentIndexChanged.connect(self.look_chosen)
        self.look.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.look.customContextMenuRequested.connect(self.look_menu)
        form.addRow(TX.tr("Look"), self.look)
        self.sprite = QtWidgets.QComboBox()
        for k, t in (("dot", TX.tr("Soft dots")), ("puff", TX.tr("Smoke puffs")), ("star", TX.tr("Stars")), ("flake", TX.tr("Snowflakes")), ("leaf", TX.tr("Leaves")), ("ring", TX.tr("Rings")),
                     ("file", TX.tr("A picture of your own…")), ("clip", TX.tr("A clip's frames…"))):
            self.sprite.addItem(t, k)
        self.sprite.activated.connect(lambda _i: self.changed("sprite"))
        form.addRow(TX.tr("Sprite"), self.sprite)
        spr = QtWidgets.QWidget()
        sl = QtWidgets.QHBoxLayout(spr)
        sl.setContentsMargins(0, 0, 0, 0)
        self.spin = CT.NumberField(self.ctx, 0, -1080, 1080, 0, "°/s", on_change=lambda v, final: final and self.changed("spin"), width=80)
        self.spin.setToolTip(TX.tr("How fast each sprite turns (degrees a second)"))
        self.tint = CT.Toggle(self.ctx, TX.tr("Tinted"), True, on_change=lambda _v: self.changed("tint"))
        sl.addWidget(self.spin)
        sl.addWidget(self.tint)
        sl.addStretch(1)
        self.sprite_row = spr
        form.addRow(TX.tr("Spin"), spr)
        self.source = QtWidgets.QComboBox()
        for k, t in FROM:
            self.source.addItem(TX.tr(t), k)
        self.source.currentIndexChanged.connect(lambda _i: self.changed("from"))
        form.addRow(TX.tr("From"), self.source)
        self.where = QtWidgets.QWidget()
        wl = QtWidgets.QHBoxLayout(self.where)
        wl.setContentsMargins(0, 0, 0, 0)
        self.px = CT.NumberField(self.ctx, 50, -50, 150, 1, "%", on_change=lambda v, final: final and self.changed("where"), width=64)
        self.py = CT.NumberField(self.ctx, 50, -50, 150, 1, "%", on_change=lambda v, final: final and self.changed("where"), width=64)
        self.px.setToolTip(TX.tr("Across, a part of the frame's width from the left"))
        self.py.setToolTip(TX.tr("Down, a part of the frame's height from the top"))
        wl.addWidget(self.px)
        wl.addWidget(self.py)
        wl.addStretch(1)
        form.addRow("At", self.where)
        self.track_box = QtWidgets.QComboBox()
        self.track_box.setToolTip(TX.tr("A point tracked in the shot under the particle clip (the Tracking panel)"))
        self.track_box.currentIndexChanged.connect(lambda _i: self.changed("track"))
        form.addRow(TX.tr("Point"), self.track_box)
        self.fields = {}
        for key, label, lo, hi, dec, unit in NUMS:
            f = CT.NumberField(self.ctx, 0, lo, hi, dec, unit, on_change=lambda v, final, k=key: final and self.changed(k), width=90)
            self.fields[key] = f
            form.addRow(TX.tr(label), f)
        cols = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(cols)
        cl.setContentsMargins(0, 0, 0, 0)
        self.c0 = Swatch(TX.tr("Its color when born"), lambda: self.changed("colour"))
        self.c1 = Swatch(TX.tr("Its color as it dies"), lambda: self.changed("colour"))
        cl.addWidget(self.c0)
        cl.addWidget(self.c1)
        cl.addStretch(1)
        form.addRow(TX.tr("Colors"), cols)
        self.shape = CT.Segmented(self.ctx, [("dot", TX.tr("Dots")), ("streak", TX.tr("Streaks"))], "dot", on_change=lambda _v: self.changed("shape"))
        form.addRow(TX.tr("Shape"), self.shape)
        self.glow = CT.Toggle(self.ctx, TX.tr("Glowing (added to the picture)"), True, on_change=lambda _v: self.changed("blend"))
        form.addRow("", self.glow)
        head = QtWidgets.QLabel(TX.tr("SIMULATED"))
        CT.heading(head, th)
        form.addRow(head)
        self.kind = CT.Segmented(self.ctx, [("formula", TX.tr("Formula")), ("sim", TX.tr("Simulated"))], "formula", on_change=lambda _v: self.changed("kind"))
        self.kind.setToolTip(TX.tr("Formula: each frame worked out on its own. Simulated: carried from frame to frame (floors, pushing apart, pulling)"))
        form.addRow(TX.tr("Kind"), self.kind)
        self.floor_on = CT.Toggle(self.ctx, TX.tr("A floor"), False, on_change=lambda _v: self.changed("sim"))
        self.floor_at = CT.NumberField(self.ctx, 85, 0, 100, 0, "%", on_change=lambda v, final: final and self.changed("sim"), width=70)
        self.floor_at.setToolTip(TX.tr("How far down the floor is, a part of the frame's height"))
        self.bounce = CT.NumberField(self.ctx, 40, 0, 100, 0, "%", on_change=lambda v, final: final and self.changed("sim"), width=70)
        self.bounce.setToolTip(TX.tr("How much they bounce off it"))
        fl = QtWidgets.QHBoxLayout()
        fl.setContentsMargins(0, 0, 0, 0)
        for w_ in (self.floor_on, self.floor_at, self.bounce):
            fl.addWidget(w_)
        fl.addStretch(1)
        self.floor_row = QtWidgets.QWidget()
        self.floor_row.setLayout(fl)
        form.addRow(TX.tr("Floor"), self.floor_row)
        self.repel = CT.Toggle(self.ctx, TX.tr("Push each other apart"), False, on_change=lambda _v: self.changed("sim"))
        form.addRow("", self.repel)
        self.attract = CT.Toggle(self.ctx, TX.tr("Pulled to the middle"), False, on_change=lambda _v: self.changed("sim"))
        form.addRow("", self.attract)
        head = QtWidgets.QLabel(TX.tr("SOUND"))
        CT.heading(head, th)
        form.addRow(head)
        self.sound_from = CT.Segmented(self.ctx, [("heard", TX.tr("The mix as heard")), ("all", TX.tr("Every track"))], "heard")
        form.addRow(TX.tr("From"), self.sound_from)
        srow = QtWidgets.QHBoxLayout()
        self.listen = CT.Button(self.ctx, TX.tr("Listen"), kind="secondary", on_click=self.listen_now, key=False)
        self.listen.setToolTip(TX.tr("Work out the sound under the particle clip, frame by frame, and keep it on the clip"))
        srow.addWidget(self.listen)
        self.heard = CT.dim(QtWidgets.QLabel(TX.tr("Not listened yet")))
        self.heard.setMinimumWidth(1)
        srow.addWidget(self.heard, 1)
        srow_w = QtWidgets.QWidget()
        srow_w.setLayout(srow)
        form.addRow("", srow_w)
        self.react = {}
        for key, label, hi, unit, tip in (("level", TX.tr("Loudness"), 100, "%", TX.tr("How much their opacity follows the loudness")),
                                          ("bass", TX.tr("Bass"), 300, "%", TX.tr("How much their size swells with the bass")),
                                          ("beats", TX.tr("On each beat"), 2000, "", TX.tr("Particles thrown at once on each beat"))):
            f = CT.NumberField(self.ctx, 0, 0, hi, 0, unit, on_change=lambda v, final, kk=key: final and self.changed("react_" + kk), width=90)
            f.setToolTip(tip)
            self.react[key] = f
            form.addRow(label, f)
        head = QtWidgets.QLabel(TX.tr("PERFORMING"))
        CT.heading(head, th)
        form.addRow(head)
        self.arm = CT.Toggle(self.ctx, TX.tr("Record what I move"), False, on_change=self.armed)
        self.arm.setToolTip(TX.tr("Then play over the particle clip and move its controls: each move kept at its frame, the take kept when play stops"))
        form.addRow("", self.arm)
        self.lanes = Lanes(self)
        form.addRow(TX.tr("Lanes"), self.lanes)
        self.take = {}  # what this take has recorded: {control: {frame: value}}
        self.perf_frame = None
        self.was_playing = False
        self.takes = 0
        from editbrain_shell.overflow import FlowLayout
        row = FlowLayout(spacing=4)
        self.seed_button = CT.Button(self.ctx, TX.tr("Change seed"), kind="secondary", on_click=self.new_seed, key=False)
        self.seed_button.setToolTip(TX.tr("Throw them again: the same look, other particles"))
        self.burst_button = CT.Button(self.ctx, TX.tr("Fire on this frame"), kind="ghost", on_click=self.burst_here, key=False)
        self.burst_button.setToolTip(TX.tr("A burst of particles on the frame shown (a muzzle flash, a hit)"))
        row.addWidget(self.seed_button)
        row.addWidget(self.burst_button)
        self.bake_button = CT.Button(self.ctx, TX.tr("Bake to media…"), kind="ghost", on_click=self.bake_now, key=False)
        self.bake_button.setToolTip(TX.tr("Write the particles out as media: ProRes 4444 with alpha, or DNxHR with a matte; the recipe beside"))
        row.addWidget(self.bake_button)
        outer.addLayout(row)
        H.tag(root, "panel/particles")
        self.timer = QtCore.QTimer(interval=300)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tick()
        self.root = root  # what dialogs and menus open over
        return root

    def close(self):
        self.timer.stop()

    # What it edits.

    def tick(self):
        if getattr(self, "closed", False):
            return
        e = self.ctx.engine
        try:
            mons = {m.monitor: m for m in e.status().monitors}
        except Exception:  # noqa: BLE001
            return
        rec, src = mons.get(1), mons.get(2)
        if rec is not None and rec.playing:
            # Performing: the particle clip's frame under the playhead, for what is moved.
            self.was_playing = True
            if self.arm.isChecked() and self.item is not None:
                it, _ = self.item
                ff = FLICKS * rec.rate_den / rec.rate_num
                self.perf_frame = int(round((rec.frame * ff - it["start"] + it["source_in"]) / ff))
            return
        if self.was_playing:
            self.was_playing = False
            self.perf_frame = None
            if self.take:
                self.keep_take()
        key = (rec and (rec.sequence, rec.frame), src and (src.clip, src.frame))
        if key == self.seen:
            return
        self.seen = key
        self.find(rec, src)

    def find(self, rec, src):
        """The particle clip under the record playhead (with the shot under it), else in the
        source monitor: as the engine says (GetParticlesHere)."""
        try:
            here = self.ctx.engine.particles_here()
        except Exception:  # noqa: BLE001  (no project open)
            here = {"clip": 0, "item": 0, "doc": None, "shot": None}
        self.item = ({"id": here["item"], "start": here["start"], "dur": here["dur"], "source_in": here["source_in"]}, rec) if here["item"] else None
        self.shot = here["shot"]
        self.clip = here["clip"]
        self.load(here)

    def load(self, here=None):
        if here is None:
            try:
                here = self.ctx.engine.particles_here(self.item[0]["id"] if self.item else 0)
            except Exception:  # noqa: BLE001
                here = {"clip": 0, "doc": None, "name": ""}
        self.doc = copy.deepcopy(here["doc"]) if here["clip"] else None
        self.title.setText(f"{here['name']}: particles" if here["clip"] else TX.tr("No particle clip under the playhead: Bin ▸ New ▸ Particles… makes one"))
        self.fill_tracks()
        self.fill()
        if hasattr(self, "lanes"):
            self.lanes.updateGeometry()
            self.lanes.update()

    def tracks_of_shot(self):
        """The shot under the particle clip: (its clip, [(track id, name)])."""
        if self.shot is None:
            return None, []
        return self.shot["clip"], [(t["id"], t["name"]) for t in self.shot["tracks"]]

    def fill_tracks(self):
        self.filling = True
        self.track_box.clear()
        _, ts = self.tracks_of_shot()
        for tid, name in ts:
            self.track_box.addItem(name, tid)
        if not ts:
            self.track_box.addItem(TX.tr("No tracked points in the shot under it"), 0)
        self.filling = False

    def fill(self):
        d = self.doc
        self.filling = True
        try:
            on = d is not None
            for w in [self.look, self.source, self.where, self.track_box, self.c0, self.c1, self.shape, self.glow, self.seed_button, self.burst_button, *self.fields.values()]:
                w.setEnabled(on)
            if not on:
                return
            self.look.setCurrentIndex(max(0, self.look.findData(d.get("look"))))
            sp = d.get("sprite") or {}
            kind = sp.get("kind", "dot") if sp else "dot"
            if kind == "file" and sp.get("frames"):
                kind = "clip"
            self.sprite.setCurrentIndex(max(0, self.sprite.findData(kind)))
            spin = sp.get("spin") or [0, 0]
            self.spin.set_value((spin[0] + spin[1]) / 2 if isinstance(spin, list) else spin)
            self.tint.setChecked(sp.get("tint", True) if sp else True)
            self.sprite_row.setVisible(bool(sp))
            em = d.get("emitter") or {}
            self.source.setCurrentIndex(max(0, self.source.findData(em.get("kind", "point"))))
            self.px.set_value(em.get("x", 0.5) * 100)
            self.py.set_value(em.get("y", 0.5) * 100)
            if em.get("track"):
                self.track_box.setCurrentIndex(max(0, self.track_box.findData(em["track"])))
            for key, *_ in NUMS:
                v = d.get(key, 0)
                v = (v[0] + v[1]) / 2 if isinstance(v, list) and len(v) >= 2 else v
                self.fields[key].set_value(float(v))
            cols = d.get("colour") or [WHITE, WHITE]
            self.c0.set_colour(cols[0])
            self.c1.set_colour(cols[-1])
            self.shape.set_value(d.get("shape", "dot"))
            self.glow.setChecked(d.get("blend", "add") != "over")
            kind = em.get("kind")
            music = d.get("music") in self.music
            self.where.setVisible(kind in ("point", "line") and not music)
            self.track_box.setVisible(kind == "track" and not music)
            self.source.setVisible(not music)
            for f in self.fields.values():
                f.setVisible(not music)
            sim = d.get("sim")
            self.kind.set_value("sim" if sim is not None else "formula")
            self.floor_on.setChecked(bool(sim and sim.get("floor") is not None))
            if sim and sim.get("floor") is not None:
                self.floor_at.set_value(sim["floor"] * 100)
            if sim:
                self.bounce.set_value(sim.get("bounce", 0.4) * 100)
            self.repel.setChecked(bool(sim and sim.get("repel")))
            self.attract.setChecked(bool(sim and sim.get("attract")))
            for w_ in (self.floor_row, self.repel, self.attract):
                w_.setVisible(sim is not None and not music)
            rc = d.get("react") or {}
            self.react["level"].set_value(rc.get("level", 0) * 100)
            self.react["bass"].set_value(rc.get("bass", 0) * 100)
            self.react["beats"].set_value(rc.get("beats", 0))
            for f in self.react.values():
                f.setVisible(not music)
            snd = d.get("sound") or {}
            n = sum(1 for r in snd.get("frames") or [] if len(r) > 4 and r[4] >= 0.999)
            self.heard.setText(TX.tr("Listened: {frames} frames, {beats} beats", frames=len(snd.get('frames') or []), beats=n) if snd.get("frames") else TX.tr("Not listened yet"))
            for w in (self.where, self.track_box, self.source, *self.fields.values(), *self.react.values()):
                lab = self.form.labelForField(w)
                if lab is not None:
                    lab.setVisible(w.isVisible())
        finally:
            self.filling = False

    # Changing it.

    def keep(self, label, **changes):
        """The settings changed, by the engine's rules (ChangeParticles); the document as
        it is then."""
        self.doc = self.ctx.engine.change_particles(changes, clip=self.clip, item=self.item[0]["id"] if self.item else 0)["doc"]
        self.ctx.say(TX.tr("Particles: {label}", label=label))

    def fill_looks(self):
        keep = self.look.currentData()
        self.look.blockSignals(True)
        self.look.clear()
        looks = self.ctx.engine.particles_looks()
        self.music = {k["name"] for k in looks if k["music"]}  # the looks drawn from a sound: their own controls hidden
        for k in looks:
            self.look.addItem(f"★ {k['title']} (mine)" if k["mine"] else k["title"], k["name"])
        i = self.look.findData(keep)
        self.look.setCurrentIndex(max(0, i))
        self.look.blockSignals(False)

    def lane_menu(self, name, at):
        """A performed control's lane: clear what was performed on it. (A right-click
        cleared it at once before, with nothing to say it would.)"""
        from editbrain_shell import menus as M
        m = M.Menu(self.ctx, "particles.lane", TX.tr("Performed · {name}", name=name), help="panel/particles", thing={"lane": name}, parent=self.lanes, own=True)
        m.do(TX.tr("Clear this lane"), lambda: self.clear_lane(name), why=None if (self.doc.get("keys") or {}).get(name) else TX.tr("nothing is performed on it"))
        m.exec(at)

    def look_menu(self, pos):
        from editbrain_shell import menus as M
        m = M.Menu(self.ctx, "particles.look", TX.tr("Look"), help="panel/particles", parent=self.look)
        self.look_entries(m)
        m.exec(self.look.mapToGlobal(pos))

    def look_entries(self, m):
        none = None if self.doc is not None else TX.tr("choose a particle clip first")
        m.do(TX.tr("Save as a look…"), self.save_look, why=none)
        k = self.look.currentData() or ""
        if k.startswith("mine:"):
            m.do(TX.tr("Delete the look {look}…", look=k[5:]), lambda: self.delete_look(k[5:]))

    def more_menu(self, at):
        """⋯ and a right-click: the particle clip's commands."""
        from editbrain_shell import menus as M
        none = None if self.doc is not None else TX.tr("choose a particle clip first")
        m = M.Menu(self.ctx, "particles.panel", TX.tr("Particles"), help="panel/particles", parent=self.root, own=True)
        m.command("particles.new", TX.tr("New particles…"))
        m.sep()
        looks = [(self.look.itemData(i), self.look.itemText(i)) for i in range(self.look.count())]
        if self.doc is not None:
            m.choice(TX.tr("Look"), looks, self.look.currentData(), lambda v: self.look.setCurrentIndex(max(0, self.look.findData(v))))
        m.do(TX.tr("Change seed"), self.seed_button.click, why=none)
        m.do(TX.tr("Fire on this frame"), self.burst_button.click, why=none)
        m.do(TX.tr("Listen"), self.listen.click, why=none)
        m.do(TX.tr("Record what I move"), self.arm.toggle, checked=self.arm.isChecked(), why=none)
        m.sep()
        self.look_entries(m)
        m.do(TX.tr("Bake to media…"), self.bake_button.click, why=none)
        m.exec(at)
        return True

    def save_look(self, name=""):
        if self.doc is None:
            return None
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(self.root, TX.tr("Save as a look"), TX.tr("Name:"))
            if not ok or not name.strip():
                return None
        kept = self.ctx.engine.save_particles_look(name, doc=self.doc)
        self.fill_looks()
        self.ctx.say(TX.tr("Particles: kept as the look {title}", title=kept['title']))
        return kept["path"]

    def delete_look(self, name, sure=False):
        """A saved look's file deleted: asked first, as it cannot be undone."""
        if not sure and self.ctx._shell.ask(f"Delete the look {name}? Its file is deleted; this can't be undone. Clips made with it keep their particles.",
                                            {"delete": "Delete"}) != "delete":
            return False
        self.ctx.engine.remove_particles_look(f"mine:{name}")
        self.fill_looks()
        return True

    def look_chosen(self, _i):
        if self.filling or self.doc is None:
            return
        self.doc = self.ctx.engine.set_particles_look(self.clip, self.look.currentData())
        self.ctx.say(TX.tr("Particles: looks like {look}", look=self.look.currentText().lower()))
        self.fill()

    def changed(self, what):
        if self.filling or self.doc is None:
            return
        if self.perf_frame is not None and self.arm.isChecked() and what in PERFORMED:
            # Performing: noted at this frame, kept with the take when play stops.
            v = self.fields[what].value()
            if v is not None:
                self.take.setdefault(what, {})[self.perf_frame] = float(v)
            return
        d = self.doc
        change = {}
        if what == "from":
            kind = self.source.currentData()
            change["from"] = kind
            if kind == "track" and not self.bind_track(change):
                return
        elif what == "where":
            change["where"] = [self.px.value() / 100, self.py.value() / 100]
        elif what == "track":
            if not self.bind_track(change):
                return
        elif what in dict((k, 1) for k, *_ in NUMS):
            if self.fields[what].value() is None:
                return
            change[what] = self.fields[what].value()
        elif what == "kind":
            change["kind"] = "sim" if self.kind.value() == "sim" else ""
        elif what == "sim":
            change["sim"] = {"floor": (self.floor_at.value() or 85) / 100 if self.floor_on.isChecked() else None, "bounce": (self.bounce.value() or 0) / 100,
                             "repel": self.repel.isChecked(), "attract": self.attract.isChecked()}
        elif what == "sprite":
            kind = self.sprite.currentData()
            path = ""
            if kind in ("file", "clip"):
                from editbrain_shell import choosers
                if kind == "file":
                    path = choosers.file(self.ctx, TX.tr("A picture for the particles"), None, "Pictures (*.png)", over=self.root)
                else:
                    path = choosers.file(self.ctx, TX.tr("A short clip for the particles"), None, "Movies (*.mov *.mp4 *.mkv *.avi *.mxf)", over=self.root)
                if not path:
                    self.fill()
                    return
            self.doc = self.ctx.engine.set_particles_sprite(self.clip, kind, path=path)
            self.ctx.say(TX.tr("Particles: sprite changed"))
            self.fill()
            return
        elif what == "spin":
            if d.get("sprite"):
                change["spin"] = self.spin.value() or 0
        elif what == "tint":
            if d.get("sprite"):
                change["tint"] = self.tint.isChecked()
        elif what.startswith("react_"):
            key = what[6:]
            v = self.react[key].value() or 0
            change["react"] = {key: v / 100 if key in ("level", "bass") else int(v)}
        elif what == "colour":
            change["colour"] = [self.c0.colour, self.c1.colour]
        elif what == "shape":
            change["shape"] = self.shape.value()
        elif what == "blend":
            change["blend"] = "add" if self.glow.isChecked() else "over"
        self.keep(TX.tr("{what} changed", what=what), **change)
        self.fill()

    def bind_track(self, change):
        """The emitter bound to the tracked point chosen: put into `change`. False (and
        said) with no tracked point in the shot under the particle clip."""
        tid = self.track_box.currentData()
        if not tid or self.item is None or self.shot is None:
            self.ctx.say(TX.tr("Particles: track a point in the shot under the particle clip first (Window ▸ Tools ▸ Tracking)"))
            return False
        change.update({"from": "track", "track": tid})
        return True

    def listen_now(self):
        """The sound under the particle clip worked out frame by frame and kept on it (the
        engine's ListenParticles, waited for)."""
        if self.doc is None or self.item is None:
            self.ctx.say(TX.tr("Particles: listening needs the particle clip cut into the record monitor's sequence"))
            return None
        it, _ = self.item
        e = self.ctx.engine
        self.heard.setText(TX.tr("Listening…"))
        QtWidgets.QApplication.processEvents()
        row = e.wait_particles(e.listen_particles(item=it["id"], source=self.sound_from.value()), 300, tick=QtWidgets.QApplication.processEvents)
        if row["state"] != "done":
            self.ctx.say(TX.tr("Particles: the sound couldn't be rendered"))
            self.fill()
            return None
        self.ctx.say(TX.tr("Particles: listened"))
        self.load()
        return next(iter(e.objects(ids=[row["particles"]])))["props"][P.PROP].get("sound")

    def armed(self, on):
        if on:
            self.ctx.say(TX.tr("Particles: play over the particle clip and move its controls; the take is kept when play stops"))

    def keep_take(self):
        """This take onto the clip, one undo step: each control touched replaced over the
        frames the take covered (its other keys, and the controls not touched, as they were)."""
        take, self.take = self.take, {}
        self.takes += 1
        self.keep(TX.tr("take {number}", number=self.takes), take={name: {str(f): v for f, v in moves.items()} for name, moves in take.items()})
        self.fill()
        self.lanes.updateGeometry()
        self.lanes.update()

    def set_lane(self, name, ks):
        self.keep(TX.tr("{name} drawn", name=name), lane={name: {str(f): v for f, v in ks.items()}})
        self.lanes.update()

    def clear_lane(self, name):
        self.keep(TX.tr("{name} cleared", name=name), lane={name: None})
        self.lanes.updateGeometry()
        self.lanes.update()

    def bake_now(self, form="", folder=""):
        """The particle clip baked by the engine (BakeParticles, waited for) and brought
        into the bin "Baked" with its recipe; with ProRes, it replaces the particle clip
        in the cut. Its files are left in `folder` if given."""
        if self.doc is None or self.item is None:
            self.ctx.say(TX.tr("Particles: baking needs the particle clip cut into the record monitor's sequence"))
            return None
        if getattr(self, "baking", False):  # the wait below lets the shell's events run
            self.ctx.say(TX.tr("Particles: a bake is going already"))
            return None
        self.baking = True
        try:
            return self.bake(form, folder)
        finally:
            self.baking = False

    def bake(self, form, folder):
        e = self.ctx.engine
        # What is baked is what was showing when asked: the playhead (or the clip chosen)
        # can move on while the wait lets the shell's events run.
        item = self.item[0]["id"]
        if not form:
            ask = e.bake_particles(item=item)
            form = self.ctx._shell.ask(ask["text"], dict(ask["choices"]))
            if not form:
                return None
        self.ctx.say(TX.tr("Particles: baking…"))
        QtWidgets.QApplication.processEvents()
        job = e.bake_particles(item=item, form=form, folder=folder, cut_in=form == "prores")
        row = e.wait_particles(job["job"], tick=QtWidgets.QApplication.processEvents)
        if row["state"] != "done":
            self.ctx.say(TX.tr("Particles: not baked: {error}", error=row['error']))
            return None
        cut = row["cut"] == "in the cut"
        self.ctx.say(TX.tr("Particles: baked to {name}.mov, in the cut", name=row['name']) if cut else TX.tr("Particles: baked to {name}.mov", name=row['name']) if form == "prores" else
                     TX.tr("Particles: baked to {name}.mov and its matte", name=row['name']))
        return {"picture": row["picture"], "matte": row["matte"], "recipe": row["recipe"], "clip": row["clip"]}

    def new_seed(self):
        if self.doc is not None:
            self.keep(TX.tr("another throw"), next_seed=True)

    def burst_here(self):
        if self.doc is None or self.item is None:
            return
        p = self.ctx.engine.particles_here(self.item[0]["id"])["frame"]
        self.keep(TX.tr("a burst on frame {frame}", frame=p), burst=120)
