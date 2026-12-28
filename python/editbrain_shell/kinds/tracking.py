"""The Tracking panel (Window ▸ Tools ▸ Tracking, the tool strip's Tracking): points tracked
through the shot under the active monitor's playhead (item 8, step 2:
docs/tracking-particles-spec.md). Points belong to the shot's clip, in its file's own
frames, so any cut of it shows them on the right frames, and particles, titles and
effects over it can follow them.

Add a point, then click the picture where it goes (tracking_monitor.py draws it: its
pattern box, solid, what is followed; its search box, dashed, how far it may move in a
frame; its trail). Track forward (the main button), Track back, or a frame either way:
the engine tracks it in the background (StartPass), held while a monitor plays, the
line under the buttons saying how far. The graph under them is how sure the tracker
was, frame by frame (a click there goes to the frame); low runs show amber. Drag the
point on a frame to correct it: what was tracked after it is tracked again from there.
Pattern from this frame takes the pattern afresh where the subject has changed; Track
from elsewhere picks a stand-in pattern to follow where the point itself is hidden,
the point kept at the same distance from it.

Planes (step 7): Add a plane, then click its four corners (a screen, a sign, a wall),
top left first, going round; Track forward or back follows it in perspective (features
inside it, outliers left out). Pin a picture to it puts the clip on the track above the
shot onto the plane, frame by frame (its corners as keyframes: a corner pin), so a
screen's new picture moves with the shot.

The camera (step 10): Solve the camera works out the shot's 3D camera from its frames on
this monitor (COLMAP, on this machine: scripts/solve_setup.sh), in the background:
each frame's lens and place, kept as the shot's Camera track, and a folder beside the
project with camera.json, the points (points.ply), COLMAP text for 3D programs and a
Nuke .chan; Show the files opens it. It is scale-free, and the reprojection error says
how well it fits.

The learned tracker (step 10): with Learned tracker on, points are followed by a learned
model (DeepMind's BootsTAPIR, on this machine: scripts/tracker_setup.sh) over the whole
range at once, so a point is kept through a hand passing in front of it, blur or a change
of light; its confidence is how sure it is the point is seen (none while hidden).

Made inside the plane (step 10): Make inside the plane… sends the shot's frames here and
the chosen plane as a mask (white inside it, frame by frame) to a model that repaints
only the plane with what you say (Wan VACE, at fal.ai: your key, its price said first,
and asked before your footage leaves this machine; the project's AI policy must allow
services). It comes back as a clip in the Generated bin, its recipe on it, and is cut in
on the track above the shot.
"""

import bisect

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import tracking_monitor as TR

POINT = "track.point"
PLANE = "track.plane"
IDENTITY = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]


class _Back(QtCore.QObject):
    """A worker thread's answer brought back to the panel's thread."""
    got = QtCore.Signal(object)


def apply(h, pts):
    """Points through homography `h` (row-major, 9 numbers)."""
    out = []
    for x, y in pts:
        w = h[6] * x + h[7] * y + h[8]
        out.append(((h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w))
    return out
LOW = 0.5  # a confidence under this shows amber


def at(samples, frame):
    """A track's [x, y, confidence] at `frame`: a sample there, else between its
    neighbors in a line; None outside what was tracked."""
    frames = [s[0] for s in samples]
    i = bisect.bisect_left(frames, frame)
    if i < len(samples) and samples[i][0] == frame:
        return samples[i][1:]
    if i == 0 or i == len(samples):
        return None
    a, b = samples[i - 1], samples[i]
    t = (frame - a[0]) / (b[0] - a[0])
    return [x + (y - x) * t for x, y in zip(a[1:], b[1:])]


class Graph(QtWidgets.QWidget):
    """How sure the tracker was for the chosen point, frame by frame across the shot's
    frames on this monitor; the frame shown a line. A click goes to a frame."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setMinimumHeight(int(panel.ctx.theme.size("row_h")) + 10)
        self.setMinimumWidth(1)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        H.tag(self, "panel/tracking")

    def span(self):
        sh = self.panel.shot
        return (sh["first"], sh["last"]) if sh else (0, 1)

    def paintEvent(self, _):
        t = self.panel.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("sunken"))
        sh, tr = self.panel.shot, self.panel.chosen_track()
        if sh is None:
            return
        a, b = self.span()
        n = max(1, b - a + 1)
        w, h = self.width(), self.height() - 2
        if tr is not None:
            for s in tr["samples"]:
                if not a <= s[0] <= b:
                    continue
                x0 = int((s[0] - a) / n * w)
                x1 = max(x0 + 1, int((s[0] - a + 1) / n * w))
                c = s[3] if len(s) > 3 else 1.0
                p.fillRect(x0, int(h - c * h) + 1, x1 - x0, int(c * h), t.color("ok" if c >= LOW else "warn"))
        x = int((sh["frame"] - a + 0.5) / n * w)
        p.setPen(QtGui.QPen(t.color("text"), 1))
        p.drawLine(x, 0, x, self.height())

    def mousePressEvent(self, e):
        sh = self.panel.shot
        if sh is None:
            return
        a, b = self.span()
        f = a + int(e.position().x() / max(1, self.width()) * (b - a + 1))
        self.panel.go_to(max(a, min(b, f)))


@registry.panel("tracking", "Tracking")
class Tracking(registry.Panel):
    """Points tracked through the shot under the active monitor's playhead."""

    keys = {"delete": "tracking.delete", "backspace": "tracking.delete"}

    @registry.panel_action("tracking.delete", "Delete the chosen point or plane")
    def delete_chosen(self):
        """The point or plane chosen in the list taken off its shot, one undo step;
        refused while a track is running."""
        if self.chosen_track() is None:
            self.ctx.tip(TX.tr("Choose a point or a plane in the list to delete it"))
        elif self.watching:
            self.ctx.tip(TX.tr("Tracking: Stop it first"))
        else:
            self.delete()

    def build(self):
        th = self.ctx.theme
        sp = int(th.size("space_3"))
        self.shot = None
        self.seen = None  # what the shot was worked out from: (monitor, its sequence or clip, frame)
        self.tracks = []
        self.chosen = 0
        self.adding = False
        self.plane_clicks = None  # the corners clicked so far while adding a plane
        self.elsewhere = False
        self.pattern, self.search = 0.05, 0.15
        self.reference = {}  # track -> the frame its pattern is taken from
        self.offsets = {}  # track -> [dx, dy] from its stand-in
        self.watching = 0  # a pass of ours running
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(sp, sp, sp, sp)
        lay.setSpacing(sp)
        self.title = CT.dim(QtWidgets.QLabel(TX.tr("No shot under the playhead")))
        self.title.setWordWrap(True)
        self.title.setMinimumWidth(1)
        lay.addWidget(self.title)
        self.list = QtWidgets.QListWidget()
        self.list.setMinimumWidth(1)
        self.list.setMaximumHeight(120)
        self.list.currentRowChanged.connect(self.row_chosen)
        self.list.itemDoubleClicked.connect(lambda _it: self.rename())
        self.list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        H.tag(self.list, "panel/tracking")
        lay.addWidget(self.list)
        from editbrain_shell.overflow import FlowLayout
        row = FlowLayout(spacing=4)
        self.back = CT.Button(self.ctx, TX.tr("◀◀ Track back"), on_click=lambda: self.track(-1), key=False)
        self.step_back = CT.Button(self.ctx, TX.tr("◀ 1 frame"), kind="ghost", on_click=lambda: self.step(-1), key=False)
        self.step_on = CT.Button(self.ctx, TX.tr("1 frame ▶"), kind="ghost", on_click=lambda: self.step(1), key=False)
        self.forward = CT.Button(self.ctx, TX.tr("Track forward ▶▶"), kind="primary", on_click=lambda: self.track(1), key=False)
        self.stop_button = CT.Button(self.ctx, TX.tr("Stop"), kind="secondary", on_click=self.stop, key=False)
        self.stop_button.hide()
        for b in (self.back, self.step_back, self.step_on, self.forward, self.stop_button):
            row.addWidget(b)
        lay.addLayout(row)
        self.progress = CT.dim(QtWidgets.QLabel(""))
        self.progress.setMinimumWidth(1)
        lay.addWidget(self.progress)
        self.graph = Graph(self)
        lay.addWidget(self.graph)
        add = FlowLayout(spacing=4)
        self.add_button = CT.Button(self.ctx, TX.tr("Add a point"), kind="secondary", on_click=self.arm, key=False)
        self.add_button.setCheckable(True)
        self.add_button.setToolTip(TX.tr("Then click the picture where the point goes"))
        add.addWidget(self.add_button)
        self.plane_button = CT.Button(self.ctx, TX.tr("Add a plane"), kind="secondary", on_click=self.arm_plane, key=False)
        self.plane_button.setToolTip(TX.tr("Then click its four corners on the picture, top left first, going round"))
        add.addWidget(self.plane_button)
        self.pin_button = CT.Button(self.ctx, TX.tr("Pin a picture to it"), kind="ghost", on_click=self.pin, key=False)
        self.pin_button.setToolTip(TX.tr("The clip on the track above the shot put onto the chosen plane, frame by frame (a corner pin)"))
        add.addWidget(self.pin_button)
        self.inside_button = CT.Button(self.ctx, TX.tr("Make inside the plane…"), kind="secondary", on_click=self.make_inside, key=False)
        self.inside_button.setToolTip(TX.tr("Repaint just the chosen plane, frame by frame, with what you say (a service: its price said first)"))
        add.addWidget(self.inside_button)
        self.inside_job = None
        self.back_from = _Back()
        self.back_from.got.connect(lambda fn: fn())
        self.solve_button = CT.Button(self.ctx, TX.tr("Solve the camera"), kind="secondary", on_click=self.solve, key=False)
        self.solve_button.setToolTip(TX.tr("Work out the shot's 3D camera from its frames here (COLMAP, on this machine)"))
        add.addWidget(self.solve_button)
        self.files_button = CT.Button(self.ctx, TX.tr("Show the files"), kind="ghost", on_click=self.show_files, key=False)
        self.files_button.setToolTip(TX.tr("The solve's folder: camera.json, points.ply, COLMAP text, Nuke .chan"))
        self.files_button.hide()
        add.addWidget(self.files_button)
        self.solved_dir = ""
        self.ref_button = CT.Button(self.ctx, TX.tr("Pattern from this frame"), kind="ghost", on_click=self.take_reference, key=False)
        self.ref_button.setToolTip(TX.tr("Follow the pattern as it looks here (where the subject has changed); the next tracking uses it"))
        add.addWidget(self.ref_button)
        self.else_toggle = CT.Toggle(self.ctx, TX.tr("Track from elsewhere"), False, on_change=self.set_elsewhere)
        self.else_toggle.setToolTip(TX.tr("Then click a stand-in to follow where the point itself is hidden: the point is kept at the same distance from it"))
        add.addWidget(self.else_toggle)
        self.learned_toggle = CT.Toggle(self.ctx, TX.tr("Learned tracker"), False, on_change=lambda _v: None)
        self.learned_toggle.setToolTip(TX.tr("Track points with a learned model (BootsTAPIR, on this machine): it carries on through a hand passing in front, "
                                       "blur or a change of light. Set up once with scripts/tracker_setup.sh"))
        add.addWidget(self.learned_toggle)
        lay.addLayout(add)
        sizes = FlowLayout(spacing=6)
        sizes.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Pattern"))))
        self.pattern_field = CT.NumberField(self.ctx, self.pattern * 100, 1, 50, 1, "%", on_change=lambda v, final: self.set_size("pattern", v, final), width=70)
        self.pattern_field.setToolTip(TX.tr("The pattern box's side, as a part of the picture's height: what is followed"))
        sizes.addWidget(self.pattern_field)
        sizes.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Search"))))
        self.search_field = CT.NumberField(self.ctx, self.search * 100, 2, 100, 1, "%", on_change=lambda v, final: self.set_size("search", v, final), width=70)
        self.search_field.setToolTip(TX.tr("The search box's side: how far the point may move in a frame"))
        sizes.addWidget(self.search_field)
        lay.addLayout(sizes)
        lay.addStretch(1)
        self.timer = QtCore.QTimer(interval=250)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tick()
        self.root = root  # what dialogs and menus open over
        return root

    def close(self):
        self.timer.stop()
        tm = TR.current(self.ctx._shell)
        if tm is not None and tm.panel is self:
            tm.clear()
            self.ctx._shell.tracking_monitor = None
        super().close() if hasattr(super(), "close") else None

    # What is shown.

    def role(self):
        m = next((m for m in self.ctx.engine.status().monitors if m.active), None)
        return "source" if m is not None and m.monitor == 2 else "record"

    def tick(self):
        """The shot under the active monitor's playhead found again when the playhead moved
        or the monitor changed (not while it plays), our running pass followed."""
        if getattr(self, "closed", False):
            return
        e = self.ctx.engine
        try:
            role = self.role()
            m = TR.monitor(e, role)
        except Exception:  # noqa: BLE001
            return
        if m is None or m.playing:
            return
        key = (role, m.sequence, m.clip, m.frame)
        running = self.follow_pass()
        if key != self.seen or running:
            old = (self.shot or {}).get("clip")
            self.seen = key
            try:
                self.shot = TR.shot(e, role)
            except Exception:  # noqa: BLE001
                self.shot = None
            if (self.shot or {}).get("clip") != old or running:
                self.load_tracks()
            self.show_shot()

    def show_shot(self):
        sh = self.shot
        tm = TR.current(self.ctx._shell)
        if sh is None:
            self.title.setText(TX.tr("No shot under the playhead: stop on a clip in either monitor"))
            if tm is not None:
                tm.clear()
            self.graph.update()
            self.enable()
            return
        if tm is None or tm.panel is not self or tm.role != sh["role"]:
            if tm is not None:
                tm.clear()
            tm = self.ctx._shell.tracking_monitor = TR.OnMonitor(self, sh["role"])
        name = next((o["props"].get("editbrain.name", "") for o in self.ctx.engine.objects(ids=[sh["clip"]])), "")
        self.title.setText(TX.tr("{name} · frame {frame} of the file", name=name or TX.tr("The shot"), frame=sh["frame"]))
        tm.draw()
        self.graph.update()
        self.enable()

    def load_tracks(self):
        """The shot's point tracks, from the project."""
        sh = self.shot
        if sh is None:
            self.tracks = []
        else:
            # The project read once (it was twice), for both.
            on = [a for a in self.ctx.engine.project(annotations_of=[sh["clip"]]).get("annotations") or [] if a.get("target") == sh["clip"]]
            anns = [a for a in on if a.get("kind") in (POINT, PLANE)]
            self.cameras = [a for a in on if a.get("kind") == "track.camera"]
            self.tracks = []
            for a in sorted(anns, key=lambda a: a["id"]):
                try:
                    self.tracks.append(self.ctx.engine.track(a["id"]))
                except Exception:  # noqa: BLE001
                    pass
            for t in self.tracks:
                if t["kind"] == PLANE:
                    t["corners"] = (next(a for a in anns if a["id"] == t["track"]).get("props") or {}).get("track.corners")
                rec = ((next(a for a in anns if a["id"] == t["track"]).get("props") or {}).get("track.recipe") or {}).get("params") or {}
                if rec.get("offset") and t["track"] not in self.offsets:
                    self.offsets[t["track"]] = rec["offset"]
        ids = [t["track"] for t in self.tracks]
        if self.chosen not in ids:
            self.chosen = ids[-1] if ids else 0
        self.list.blockSignals(True)
        self.list.clear()
        for t in self.tracks:
            secs = len(t["samples"]) * (sh["rate"][1] / sh["rate"][0]) if sh else 0
            mark = "▱" if t["kind"] == PLANE else "●"
            self.list.addItem(f"{mark}  {t['name']}  ·  {secs:.1f} s tracked" if t["samples"] else f"{mark}  {t['name']}")
        if self.chosen in ids:
            self.list.setCurrentRow(ids.index(self.chosen))
        self.list.blockSignals(False)

    def chosen_track(self):
        return next((t for t in self.tracks if t["track"] == self.chosen), None)

    def at(self, t, frame):
        return at(t["samples"], frame)

    def corners_at(self, t, frame):
        """A plane's four corners on `frame` (fractions of the picture), or None."""
        h = self.at(t, frame)
        ref = t.get("corners")
        return apply(h[:9], ref) if h is not None and ref else None

    def offset_of(self, track):
        return self.offsets.get(track) or [0.0, 0.0]

    def enable(self):
        has = self.shot is not None and self.chosen_track() is not None
        busy = bool(self.watching)
        for b in (self.back, self.step_back, self.step_on, self.forward, self.ref_button, self.else_toggle, self.learned_toggle):
            b.setEnabled(has and not busy)
        self.add_button.setEnabled(self.shot is not None and not busy)
        self.plane_button.setEnabled(self.shot is not None and not busy)
        self.solve_button.setEnabled(self.shot is not None and not busy)
        t = self.chosen_track()
        self.pin_button.setEnabled(t is not None and t["kind"] == PLANE and not busy and bool((self.shot or {}).get("sequence")))
        self.inside_button.setEnabled(t is not None and t["kind"] == PLANE and len(t["samples"]) > 1 and not busy and self.inside_job is None)
        if t is not None and t["kind"] == PLANE:
            self.ref_button.setEnabled(False)
            self.else_toggle.setEnabled(False)
            self.learned_toggle.setEnabled(False)
        self.stop_button.setVisible(busy)

    # Choosing, naming.

    def row_chosen(self, row):
        if 0 <= row < len(self.tracks):
            self.choose(self.tracks[row]["track"])

    def choose(self, track):
        self.chosen = track
        ids = [t["track"] for t in self.tracks]
        if track in ids and self.list.currentRow() != ids.index(track):
            self.list.setCurrentRow(ids.index(track))
        tm = TR.current(self.ctx._shell)
        if tm is not None:
            tm.draw()
        self.graph.update()
        self.enable()

    def menu(self, pos):
        it = self.list.itemAt(pos)
        if it is not None:
            self.row_chosen(self.list.row(it))
        self.more_menu(self.list.viewport().mapToGlobal(pos))

    def more_menu(self, at):
        """⋯ and a right-click: the panel's commands, and the chosen point's or plane's."""
        sh, t = self.shot, self.chosen_track()
        busy = bool(self.watching)

        def why(b, need):
            return None if b.isEnabled() else (TX.tr("tracking: Stop it first") if busy else need)
        no_shot = TX.tr("play a shot on a monitor first")
        m = M.Menu(self.ctx, "tracking.panel", t["name"] if t else TX.tr("Tracking"), help="panel/tracking", parent=self.root, own=True)
        m.do(TX.tr("Add a point"), self.add_button.click, why=why(self.add_button, no_shot))
        m.do(TX.tr("Add a plane"), self.plane_button.click, why=why(self.plane_button, no_shot))
        m.sep()
        need = TX.tr("choose a point or plane first") if sh is not None else no_shot
        m.do(TX.tr("Track forward"), self.forward.click, why=why(self.forward, need))
        m.do(TX.tr("Track back"), self.back.click, why=why(self.back, need))
        m.do(TX.tr("Track 1 frame on"), self.step_on.click, why=why(self.step_on, need))
        m.do(TX.tr("Track 1 frame back"), self.step_back.click, why=why(self.step_back, need))
        m.do(TX.tr("Stop"), self.stop_button.click, why=None if busy else TX.tr("nothing is tracking"))
        m.do(TX.tr("Learned tracker"), self.learned_toggle.toggle, checked=self.learned_toggle.isChecked(), why=why(self.learned_toggle, need))
        m.do(TX.tr("Track from elsewhere"), self.else_toggle.toggle, checked=self.else_toggle.isChecked(), why=why(self.else_toggle, need))
        if t is not None:
            m.sep()
            word = "plane" if t["kind"] == PLANE else "point"
            m.do(TX.tr("Rename the plane…") if word == "plane" else TX.tr("Rename the point…"), self.rename)
            m.do(TX.tr("Delete the plane") if word == "plane" else TX.tr("Delete the point"), self.delete, why=TX.tr("tracking: Stop it first") if busy else None)
            if t["kind"] == PLANE:
                m.do(TX.tr("Pin a picture to it"), self.pin_button.click, why=why(self.pin_button, TX.tr("the shot must be in a sequence, a picture on the track above")))
                m.do(TX.tr("Make inside the plane…"), self.inside_button.click, why=why(self.inside_button, TX.tr("track the plane first")))
        m.sep()
        m.do(TX.tr("Solve the camera"), self.solve_button.click, why=why(self.solve_button, no_shot))
        m.do(TX.tr("Show the solve's files"), self.files_button.click, why=None if self.solved_dir else TX.tr("solve the camera first"))
        m.exec(at)
        return True

    def rename(self):
        t = self.chosen_track()
        if t is None:
            return
        name, ok = QtWidgets.QInputDialog.getText(self.root, TX.tr("Rename the plane") if t["kind"] == PLANE else TX.tr("Rename the point"), TX.tr("Name:"), text=t["name"])
        if ok and name.strip():
            self.ctx.engine.set_property(t["track"], "editbrain.name", name.strip())
            self.load_tracks()

    def delete(self):
        t = self.chosen_track()
        if t is not None:
            self.ctx.engine.remove_annotation(t["track"], label=TX.tr("delete the plane {name}", name=t['name']) if t['kind'] == PLANE else TX.tr("delete the point {name}", name=t['name']))
            self.load_tracks()
            self.show_shot()

    # Placing and correcting.

    def arm(self):
        self.adding = self.add_button.isChecked()
        if self.adding:
            self.ctx.tip(TX.tr("Click the picture where the point goes"), self.add_button)

    def set_elsewhere(self, on):
        self.elsewhere = bool(on)
        if on:
            self.ctx.tip(TX.tr("Click a stand-in near the point to follow instead"), self.else_toggle)

    def arm_plane(self):
        self.plane_clicks = []
        self.ctx.tip(TX.tr("Click the plane's four corners, top left first, going round"), self.plane_button)

    def plane_click(self, fx, fy):
        self.plane_clicks.append((fx, fy))
        tm = TR.current(self.ctx._shell)
        if tm is not None:
            tm.draw()
        if len(self.plane_clicks) < 4:
            return
        corners, self.plane_clicks = self.plane_clicks, None
        self.add_plane(corners)

    def add_plane(self, corners):
        """A new plane (a track on the shot's clip) with these corners on this frame."""
        sh = self.shot
        if sh is None:
            return None
        n = sum(1 for t in self.tracks if t["kind"] == PLANE) + 1
        name = TX.tr("Plane {n}", n=n)
        tid = self.ctx.engine.add_annotation(sh["clip"], PLANE, 0, 0, {"editbrain.name": name, "track.corners": [list(c) for c in corners],
                                                                       "track.reference": sh["frame"], "track.samples": [[sh["frame"], *IDENTITY, 1.0]]},
                                             label=TX.tr("add the plane {name}", name=name))
        if hasattr(tid, "created"):
            tid = tid.created
        self.chosen = tid
        self.load_tracks()
        self.show_shot()
        return tid

    def pin(self):
        """The clip on the track above the shot, over its frames here, put onto the chosen
        plane: its corners keyframed frame by frame (the engine's PinToPlane, one undo step)."""
        sh, t = self.shot, self.chosen_track()
        if sh is None or t is None or t["kind"] != PLANE or not sh.get("sequence"):
            return None
        try:
            got = self.ctx.engine.pin_to_plane(t["track"])
        except Exception as ex:  # noqa: BLE001  (nothing above the shot, or not tracked there: said)
            self.ctx.say(str(ex))
            return None
        self.ctx.say(TX.trn("Pinned to {name}: {n} frame", "Pinned to {name}: {n} frames", got["keys"], name=t["name"]))
        return got["item"]

    # Made inside the plane.
    def later(self, fn):
        """`fn` run on the panel's thread (from a worker)."""
        self.back_from.got.emit(fn)

    def make_inside(self, prompt=None, agreed=False, cut_in=True):
        """The chosen plane, over the frames it is tracked on this monitor, repainted with
        `prompt` (asked if None) by the service: the engine makes the shot and its mask
        ready, sends them and brings the clip in, cut in above the shot (Generate's
        inside). Its price is asked first (unless `agreed`), and that footage goes."""
        import threading
        import time

        from editbrain import ai_policy as AIP
        sh, t = self.shot, self.chosen_track()
        if sh is None or t is None or t["kind"] != PLANE:
            return None
        e = self.ctx.engine
        why = AIP.why_not(e, "service", TX.tr("Making inside the plane"))
        if why:
            self.ctx.say(why)
            return None
        gens = e.generators()
        if not any(v["name"] == "fal" and v["key_kept"] for v in gens["vendors"]):
            self.ctx.say(TX.tr("Make inside the plane uses fal.ai: keep its key in Settings ▸ Generative AI ▸ Services elsewhere"))
            return None
        model = gens["inside"]
        if prompt is None:
            prompt, ok = QtWidgets.QInputDialog.getMultiLineText(self.root, TX.tr("Make inside the plane"), TX.tr("What should the plane show?"))
            if not ok or not prompt.strip():
                return None
        frames = [int(s[0]) for s in t["samples"] if sh["first"] <= s[0] <= sh["last"]]
        if len(frames) < 2:
            self.ctx.say(TX.tr("Make inside the plane: track it over the shot first"))
            return None
        first, last = min(frames), max(frames)
        most = model["frames"][1] / model["fps"]
        fps = sh["rate"][0] / sh["rate"][1]
        if (last - first + 1) / fps > most:
            last = first + int(most * fps) - 1
            self.ctx.say(TX.tr("Make inside the plane: the model makes {most} s at most, so the first {most} s of the plane are sent", most=f"{most:.0f}"))
        seconds = (last - first + 1) / fps
        inside = {"clip": sh["clip"], "first": first, "last": last, "plane": t["track"], "sequence": sh.get("sequence") or 0,
                  "above_track": sh.get("number") or 0, "at": int(round(sh["to_seq"](first))) if sh.get("sequence") else 0}
        job = self.inside_job = {"state": "preparing", "stop": False}
        self.enable()
        self.progress.setText(TX.tr("Making inside the plane: preparing the shot and its mask"))
        sock = getattr(e, "path", None)

        def engine():
            from editbrain.client import Engine
            return Engine(sock) if sock else Engine()

        def finish(text):
            self.inside_job = None
            self.progress.setText(text)
            self.ctx.say(text)
            self.enable()

        def ended(j):
            if j["state"] != "made":
                why = j["error"]
                finish(TX.tr("Made inside the plane, but it didn't come into the library: {why}", why=why) if j.get("kept") else TX.tr("Not made inside the plane: {why}", why=why))
                return
            job["clip"] = j["clip"]
            took = f"{j['seconds']:.0f}"
            said = (TX.tr("Made inside {name} in {seconds} s for ${usd}: it's in the Generated bin", name=t["name"], seconds=took, usd=f"{j['usd']:.2f}") if j.get("usd") is not None
                    else TX.tr("Made inside {name} in {seconds} s: it's in the Generated bin", name=t["name"], seconds=took))
            finish(said + (f"; {j['cut']}" if j.get("cut") else ""))

        def send(q, offsite=""):
            if job["stop"]:
                finish(TX.tr("Make inside the plane: stopped"))
                return
            try:
                r = e.generate(model["model"], prompt.strip(), inside=inside, agreed_usd=q.get("usd"), cut_in=bool(cut_in and sh.get("sequence")), offsite=offsite,
                               by="the Tracking panel")  # not text
            except Exception as ex:  # noqa: BLE001
                finish(TX.tr("Not made inside the plane: {why}", why=ex))
                return
            if r.get("ask") == "offsite":
                # Footage going off site is theirs to allow: asked as the engine says to.
                choice = self.ctx.ask(r["text"], r["choices"])
                if choice not in ("send", "always"):
                    finish(TX.tr("Make inside the plane: not sent, your footage stays on this machine"))
                    return
                return send(q, choice)
            job.update(state="sending", job=r["job"])

            def watch():
                en, said, told = engine(), None, False
                while True:
                    j = en.generate_jobs(r["job"])[0]
                    if j["state"] != "making":
                        break
                    if job["stop"] and not told:
                        told = True
                        en.cancel_generate(r["job"])
                    if j["stage"] and j["stage"] != said:
                        said = j["stage"]
                        self.later(lambda st=said: self.progress.setText(TX.tr("Making inside the plane: {st}", st=st)))
                    time.sleep(0.3)
                self.later(lambda: ended(j))
            threading.Thread(target=watch, daemon=True, name="inside").start()

        def go(q):
            if job["stop"]:
                finish(TX.tr("Make inside the plane: stopped"))
                return
            if agreed:
                return send(q, "send")
            price = f"${q['usd']:.2f}" if q.get("usd") is not None else TX.tr("a price fal.ai doesn't say ahead")
            if self.ctx.ask(TX.tr("Repaint {name} over {seconds} s of the shot with “{prompt}”, by {model}, for {price}?", name=t["name"], seconds=f"{seconds:.1f}",
                                  prompt=prompt.strip(), model=model["title"], price=price),
                            {"send": TX.tr("Make it")}) != "send":
                finish(TX.tr("Make inside the plane: not sent"))
                return
            send(q)

        def price():
            # The price is the engine's to ask (QuoteGenerate), on a connection of its own.
            try:
                q = engine().quote_generate(model["model"], seconds=seconds)
                if q.get("over"):
                    self.later(lambda: finish(TX.tr("Make inside the plane: not sent, {why}", why=q["over"])))
                    return
                self.later(lambda: go(q))
            except Exception as ex:  # noqa: BLE001
                self.later(lambda ex=ex: finish(TX.tr("Make inside the plane: {problem}", problem=ex)))
        threading.Thread(target=price, daemon=True, name="inside-price").start()
        return job

    def solve_dir(self):
        import os
        sh = self.shot
        proj = self.ctx.engine.project(header=True).get("path") or os.path.expanduser("~/editbrain")
        name = next((o["props"].get("editbrain.name", "") for o in self.ctx.engine.objects(ids=[sh["clip"]])), "") or f"clip {sh['clip']}"
        safe = self.ctx.engine.check_file_name(f"{name} {sh['first']}-{sh['last']}")["made"] or "solve"
        return os.path.join(os.path.splitext(proj)[0] + " Solves", safe)

    def solve(self):
        """The shot's camera solved over its frames on this monitor (a "solve" pass)."""
        sh = self.shot
        if sh is None:
            return None
        out = self.solve_dir()
        try:
            self.watching = self.ctx.engine.start_pass("solve", sh["clip"], sh["first"], sh["last"], name="Camera", params={"out": out})
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Solving the camera: {problem}", problem=ex))
            return None
        self.solved_dir = out
        self.enable()
        return self.watching

    def show_files(self):
        if self.solved_dir:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self.solved_dir))

    def add_point(self, fx, fy):
        """A new point (a track on the shot's clip) where clicked, on this frame."""
        sh = self.shot
        self.adding = False
        self.add_button.setChecked(False)
        if sh is None:
            return
        n = len(self.tracks) + 1
        name = TX.tr("Point {n}", n=n)
        tid = self.ctx.engine.add_annotation(sh["clip"], POINT, 0, 0, {"editbrain.name": name, "track.samples": [[sh["frame"], fx, fy, 1.0]]},
                                             label=TX.tr("add the point {name}", name=name))
        if hasattr(tid, "created"):
            tid = tid.created
        self.chosen = tid
        self.load_tracks()
        self.show_shot()

    def nudge(self, track, pos):
        """The point corrected on this frame; what was tracked after it tracked again from here."""
        sh = self.shot
        t = next((t for t in self.tracks if t["track"] == track), None)
        if sh is None or t is None:
            return
        f = sh["frame"]
        after = [s[0] for s in t["samples"] if s[0] > f]
        self.run(f, int(max(after)) if after else f, track, correct=[pos[0], pos[1]])
        self.load_tracks()
        self.show_shot()

    def take_reference(self):
        if self.shot and self.chosen:
            self.reference[self.chosen] = self.shot["frame"]
            self.ctx.say(TX.tr("Tracking follows the pattern as it is on frame {frame} from now", frame=self.shot['frame']))

    def set_stand_in(self, fx, fy):
        t, sh = self.chosen_track(), self.shot
        self.elsewhere = False
        self.else_toggle.setChecked(False)
        if t is None or sh is None:
            return
        p = self.at(t, sh["frame"])
        if p is None:
            self.ctx.say(TX.tr("Place the point on this frame first: the stand-in keeps its distance from it"))
            return
        self.offsets[t["track"]] = [p[0] - fx, p[1] - fy]
        self.reference[t["track"]] = sh["frame"]
        self.ctx.say(TX.tr("Tracking follows the stand-in, the point kept at the same distance from it"))
        TR.current(self.ctx._shell).draw()

    def set_size(self, which, v, final):
        setattr(self, which, max(0.005, v / 100))
        tm = TR.current(self.ctx._shell)
        if tm is not None:
            tm.drawn = None
            tm.draw()

    # Tracking.

    def start_place(self, t, f):
        """Where the point is on frame `f` (to start from): its sample there, else between
        or the nearest."""
        p = self.at(t, f)
        if p is not None:
            return p[:2]
        if not t["samples"]:
            return None
        return min(t["samples"], key=lambda s: abs(s[0] - f))[1:3]

    def run(self, frm, to, track=None, correct=None):
        """A pass from frame `frm` to `to` on the chosen track (or `track`). `correct`
        [x, y]: the point put right on `frm` first, by the same command."""
        sh = self.shot
        t = next((x for x in self.tracks if x["track"] == (track or self.chosen)), None)
        if sh is None or t is None or (frm == to and correct is None):
            return None
        if t["kind"] == PLANE:
            h = self.at(t, frm)
            cs = self.corners_at(t, frm)
            if h is None or cs is None:
                self.ctx.say(TX.tr("Track the plane from a frame it is on"))
                return None
            try:
                self.watching = self.ctx.engine.start_pass("plane", sh["clip"], frm, to, track=t["track"], params={"corners": [list(c) for c in cs], "base": h[:9]})
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("Tracking: {problem}", problem=ex))
                return None
            self.enable()
            return self.watching
        place = correct or self.start_place(t, frm)
        if place is None:
            self.ctx.say(TX.tr("Place the point first: Add a point, then click the picture"))
            return None
        params = {"x": place[0], "y": place[1], "pattern": self.pattern, "search": self.search}
        off = self.offsets.get(t["track"])
        if off:
            params["offset"] = off
        ref = self.reference.get(t["track"])
        if ref is not None and ref != frm:
            there = self.at(t, ref)
            if there is not None:  # the pattern as it is on that frame, where the point is there
                params.update(reference=ref, ref_x=there[0], ref_y=there[1])
        try:
            kind = "learned" if self.learned_toggle.isChecked() else "point"
            self.watching = self.ctx.engine.start_pass(kind, sh["clip"], frm, to, track=t["track"], params=params, correct=correct)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Tracking: {problem}", problem=ex))
            return None
        self.enable()
        return self.watching

    def track(self, direction):
        sh = self.shot
        if sh is not None:
            self.run(sh["frame"], sh["last"] if direction > 0 else sh["first"])

    def step(self, direction):
        sh = self.shot
        if sh is None:
            return
        to = sh["frame"] + direction
        if not sh["first"] <= to <= sh["last"]:
            return
        if self.run(sh["frame"], to):
            self.go_to(to)

    def stop(self):
        if self.watching:
            try:
                self.ctx.engine.stop_pass(self.watching)
            except Exception:  # noqa: BLE001
                pass

    def follow_pass(self):
        """Our pass's progress said; True while it runs (or just ended)."""
        if not self.watching:
            return False
        p = next((p for p in self.ctx.engine.passes() if p["id"] == self.watching), None)
        if p is None:
            self.watching = 0
            return True
        if p["state"] in ("running", "held"):
            if p["kind"] == "solve":
                note = p["note"] or TX.tr("starting")
                self.progress.setText(TX.tr("Solving the camera: {note} (held while playing)", note=note) if p["state"] == "held" else TX.tr("Solving the camera: {note}", note=note))
            elif p["state"] == "held":
                self.progress.setText(TX.tr("Tracking {done} of {total} frames (held while playing)", done=p["done"], total=p["total"]))
            else:
                self.progress.setText(TX.tr("Tracking {done} of {total} frames", done=p["done"], total=p["total"]))
            return True
        self.watching = 0
        if p["kind"] == "solve" and p["state"] == "done":
            import json
            import os
            info = {}
            try:
                with open(os.path.join(self.solved_dir, "solve.json"), encoding="utf-8") as fh:
                    info = json.load(fh)
            except (OSError, ValueError):
                pass
            self.progress.setText(TX.tr("Solved {done} of {total} frames, reprojection error {error} px", done=info.get("solved", p["done"]), total=info.get("frames", p["total"]),
                                        error=f"{info.get('reprojection_error_px', 0):.2f}"))
            self.files_button.show()
        else:
            self.progress.setText({"done": f"Tracked {p['done']} frames", "stopped": f"Stopped after {p['done']} frames"}.get(p["state"], f"Stopped: {p['note']}"))
        self.enable()
        return True

    def go_to(self, file_frame):
        sh = self.shot
        if sh is None:
            return
        e = self.ctx.engine
        e.set_monitor(sh["role"])
        e.seek_frame(sh["to_monitor"](file_frame))
