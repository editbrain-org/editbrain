"""Paper's time strip (docs/second-shells.md, Paper): the record sequence at its true
length across the foot, a lane a super track (the engine's GetSuperTracks: Picture, Dialogue, Music),
each track in none a lane of its kind; every cut every track of a lane has runs the
lane's height, one only some have is a tick at its foot. The playhead and the record
marks over it. A click puts the record monitor there; a drag marks in and out. Group
the tracks makes the three super tracks the strip is meant for, one undo step (the
timeline's super tracks, the same for everyone). Full timeline brings the timeline
panel forward, with waveforms and trims by dragging."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX

from ... import controls as C

KIND = "paper.strip"
LANE_H = 20
HEAD_W = 86


def lanes_of(tl, supers):
    """([(name, [tracks])], [[(time, whether every track of the lane has a cut there)]])
    top to bottom: the super tracks (`supers`: GetSuperTracks' answer), then each other
    picture and sound track alone."""
    tracks = [t for t in tl.get("tracks") or [] if t.get("kind") in ("Video", "Audio")]
    by_id = {t["id"]: t for t in tracks}
    names = {t["id"]: t.get("label") or "" for t in tracks}
    pics = sorted((t for t in tracks if t["kind"] == "Video"), key=lambda t: -t.get("number", 0))
    snds = sorted((t for t in tracks if t["kind"] == "Audio"), key=lambda t: t.get("number", 0))
    out, cuts, done = [], [], set()
    for t in pics + snds:
        if t["id"] in done:
            continue
        g = next((g for g in supers.get("groups") or [] if t["id"] in g["tracks"]), None)
        if g is not None:
            shown = [by_id[i] for i in g["tracks"] if i in by_id]
            out.append((g["label"], shown))
            cuts.append([(at, len(have) == len(g["tracks"])) for at, have in g["cuts"]])
            done.update(g["tracks"])
        else:
            out.append((names[t["id"]], [t]))
            cuts.append([(at, True) for it in t.get("items") or [] for at in (it["start"], it["start"] + it["dur"])])
            done.add(t["id"])
    return out, cuts


class Lanes(QtWidgets.QWidget):
    def __init__(self, strip):
        super().__init__()
        self.strip = strip
        self.setMouseTracking(True)
        self.press = None
        self.drawn = None  # the lanes as last drawn, and what they were drawn for
        self.long = None  # the cut's length, worked out once a reading

    def stale(self):
        """The cut was read again: its lanes are drawn afresh at the next paint."""
        self.drawn = self.long = None
        self.update()

    def length(self):
        if self.long is None:
            tl = self.strip.tl
            self.long = max([it["start"] + it["dur"] for t in (tl or {}).get("tracks") or [] for it in t.get("items") or []] or [1])
        return self.long

    def x_of(self, f):
        return HEAD_W + (self.width() - HEAD_W - 4) * f / self.length()

    def f_at(self, x):
        return max(0, (x - HEAD_W) / max(self.width() - HEAD_W - 4, 1) * self.length())

    def paintEvent(self, _):
        p, t = QtGui.QPainter(self), self.strip.ctx.theme
        p.fillRect(self.rect(), t.color("surface"))
        tl = self.strip.tl
        if not tl:
            p.setPen(t.color("text_dim"))
            p.drawText(self.rect().adjusted(8, 0, 0, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), TX.tr("Open a sequence in the record monitor."))
            return
        # The lanes are a picture kept until the cut is read again, the strip resized or
        # the theme changed: the playhead moving over them draws only itself and the
        # marks. (Drawn whole at each move, a reel's pieces were half a second a paint.)
        key = (self.size(), self.devicePixelRatioF(), t.color("surface").name(), t.color("clip_video").name())
        if self.drawn is None or self.drawn[0] != key:
            pix = QtGui.QPixmap(self.size() * self.devicePixelRatioF())
            pix.setDevicePixelRatio(self.devicePixelRatioF())
            pix.fill(t.color("surface"))
            q = QtGui.QPainter(pix)
            y = self.draw_lanes(q, t)
            q.end()
            self.drawn = (key, pix, y)
        p.drawPixmap(0, 0, self.drawn[1])
        y = self.drawn[2]
        st = self.strip.ctx.monitors["record"]
        marks = self.strip.marks
        if marks[0] is not None or marks[1] is not None:
            a = self.x_of(marks[0] or 0)
            b = self.x_of(marks[1]) if marks[1] is not None else self.width()
            p.fillRect(QtCore.QRectF(a, 0, b - a, y), t.color("marks", 50))
        x = self.x_of(st.frame * st.frame_flicks())
        p.fillRect(QtCore.QRectF(x - 1, 0, 2, y), t.color("playhead"))

    def draw_lanes(self, p, t):
        """Every lane's pieces and cuts; where the lanes end."""
        small = self.strip.ctx.font("small")
        p.setFont(small)
        y = 2
        for (name, tracks), cuts in zip(self.strip.lanes, self.strip.cuts):
            p.setPen(t.color("text_dim"))
            p.drawText(QtCore.QRectF(4, y, HEAD_W - 8, LANE_H), int(QtCore.Qt.AlignmentFlag.AlignVCenter),
                       QtGui.QFontMetrics(small).elidedText(name, QtCore.Qt.TextElideMode.ElideRight, HEAD_W - 8))
            colour = t.color("clip_video" if tracks[0]["kind"] == "Video" else "clip_audio")
            for tr in tracks:
                for it in tr.get("items") or []:
                    a, b = self.x_of(it["start"]), self.x_of(it["start"] + it["dur"])
                    p.fillRect(QtCore.QRectF(a, y + 2, max(b - a, 1), LANE_H - 4), colour)
            for c, every in cuts:
                x = self.x_of(c)
                if every:
                    p.fillRect(QtCore.QRectF(x, y + 2, 1, LANE_H - 4), t.color("window"))
                else:
                    p.fillRect(QtCore.QRectF(x, y + LANE_H - 6, 1, 4), t.color("window"))
            y += LANE_H
        return y

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and e.position().x() >= HEAD_W and self.strip.seq:
            self.press = e.position().x()

    def mouseMoveEvent(self, e):
        if self.press is not None and abs(e.position().x() - self.press) > 4:
            self.drag_to = e.position().x()
            self.update()

    def mouseReleaseEvent(self, e):
        if self.press is None:
            return
        x0, x1, self.press = self.press, e.position().x(), None
        eng, st = self.strip.ctx.engine, self.strip.ctx.monitors["record"]
        ff = st.frame_flicks()
        try:
            if abs(x1 - x0) <= 4:  # a click: the record monitor there
                eng.set_monitor("record")
                eng.seek_frame(int(self.f_at(x1) // ff))
            else:  # a drag: marked in and out
                a, b = sorted((self.f_at(x0), self.f_at(x1)))
                eng.set_marks(self.strip.seq, int(a // ff) * ff, int(b // ff) * ff)
        except Exception as ex:  # noqa: BLE001
            self.strip.ctx.say(TX.tr("Time strip: {problem}", problem=ex))
        self.update()

    def contextMenuEvent(self, e):
        self.strip.more_menu(e.globalPos())


@registry.panel(KIND, "Time strip")
class Strip(registry.Panel):
    """The cut at its true length in super-track lanes, the playhead and the marks."""

    def build(self):
        self.tl, self.lanes, self.cuts, self.supers, self.seq = None, [], [], {}, 0
        self.marks = (None, None)  # the record marks, read when they may have changed: never while painting
        self.view = Lanes(self)
        self.timer = QtCore.QTimer(singleShot=True, interval=150)
        self.timer.timeout.connect(self.read)
        QtCore.QTimer.singleShot(0, self.read)
        return self.view

    def header(self):
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(int(self.ctx.theme.size("space_2")))
        h.addWidget(C.Button(self.ctx, TX.tr("Full timeline"), kind="ghost", command="paper.full_timeline"))
        return w

    def read(self):
        self.seq = self.ctx.monitors["record"].sequence or 0
        try:
            self.tl = self.ctx.engine.timeline(self.seq) if self.seq else None
            self.supers = self.ctx.engine.super_tracks(self.seq) if self.seq else {}
        except Exception:  # noqa: BLE001
            self.tl, self.supers = None, {}
        self.lanes, self.cuts = lanes_of(self.tl, self.supers) if self.tl else ([], [])
        self.view.setMinimumHeight(max(len(self.lanes), 1) * LANE_H + 6)
        self.read_marks()
        self.view.stale()

    def read_marks(self):
        try:
            self.marks = tuple(self.ctx.engine.marks(self.seq)) if self.seq else (None, None)
        except Exception:  # noqa: BLE001
            self.marks = (None, None)

    def on_event(self, event):
        if event.HasField("project"):
            if not self.timer.isActive():  # 250 ms after the first event, not the last (Flow's canvas)
                self.timer.start()
        elif event.HasField("transport"):
            if (self.ctx.monitors["record"].sequence or 0) != self.seq:
                if not self.timer.isActive():
                    self.timer.start()
            else:
                self.view.update()
        elif event.HasField("view"):
            self.read_marks()
            self.view.update()

    def more_menu(self, at):
        from ... import menus as M
        m = M.Menu(self.ctx, "paper.strip", TX.tr("Time strip"), help="panel/paper.strip")
        m.command("paper.group_tracks", why=None if self.tl and self.supers.get("by_kind") else TX.tr("no tracks to group"))
        m.command("paper.full_timeline")
        m.exec(at)
        return True

    @registry.panel_action("paper.full_timeline", "Full timeline")
    def full_timeline(self):
        """The timeline panel brought forward (Paper keeps it on a page of its own), with
        waveforms and trims by dragging."""
        sh = self.ctx._shell
        tl = next((pid for pid, h in sh.widgets.items() if h.panel["kind"] == "timeline"), None)
        if tl is None:
            raise RuntimeError(TX.tr("no timeline in this layout"))
        sh.show_panel(tl)

    @registry.panel_action("paper.group_tracks", "Group the tracks into Picture, Dialogue and Music")
    def group_tracks(self):
        """The record sequence's tracks made into super tracks: Picture (the picture tracks),
        Dialogue (the sound tracks) and Music (sound tracks named Music, MX or Score), each
        of two or more; one undo step, the same super tracks as the timeline's."""
        if not self.tl:
            raise RuntimeError(TX.tr("open a sequence in the record monitor first"))
        self.ctx.engine.make_super_track(by_kind=True, sequence=self.seq)
