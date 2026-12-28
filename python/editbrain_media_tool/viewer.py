"""The viewer (docs/media-tool.md, "Playing a clip"): a library's clip played,
picture and sound, with editbrain's keys; Mark in and out, then Keep this range.

The tool's own engine is library-only: no graphics card, no sound. Playing takes an
ordinary engine, started when the viewer is first used and stopped when it is left
(ViewerEngine): the same engine as editbrain, so MXF, DNx and color look as they do
there. It plays from a project of its own in a settings folder of its own (the
machine's media locations copied in), so it is never listed as a project using the
libraries, and both go when it stops."""

import os
import shutil
import subprocess
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain_library_worker import work as W
from editbrain import text as TX
from editbrain_shell import controls as CT

from . import drives as D

IDLE_SECS = 300  # the viewer's engine stopped after this long unused


def viewer_dir():
    from editbrain import runtime
    return os.path.join(runtime.state_home(), "editbrain", "media-tool-viewer")


class ViewerEngine:
    """An ordinary engine, started on demand: its own socket and settings folder."""

    def __init__(self):
        from editbrain import runtime
        self.socket = os.path.join(runtime.runtime_dir(), "editbrain", f"media-tool-viewer-{os.getpid()}.sock")
        self.dir = viewer_dir()
        self.proc = self.engine = None
        self.clips = {}  # media key: the clip made for it in the viewer's project

    def running(self):
        return self.engine is not None and self.proc is not None and self.proc.poll() is None

    def start(self, timeout=60.0):
        if self.running():
            return self.engine
        from editbrain.client import Engine
        shutil.rmtree(self.dir, ignore_errors=True)
        conf_dir = os.path.join(self.dir, "config")
        os.makedirs(conf_dir)
        src = os.path.join(D.config_dir(), "engine.conf")
        if os.path.exists(src):  # the machine's media locations and measured speeds
            shutil.copy(src, os.path.join(conf_dir, "engine.conf"))
        exe = W.program("editbrain-engine")
        if not exe:
            raise RuntimeError(TX.tr("editbrain's engine isn't built: no editbrain-engine"))
        os.makedirs(os.path.dirname(self.socket), exist_ok=True)
        env = dict(os.environ, EDITBRAIN_SOCKET=self.socket, EDITBRAIN_CONFIG=conf_dir)
        log = open(os.path.join(self.dir, "engine.log"), "a")
        self.proc = subprocess.Popen([exe], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=W.ROOT)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(TX.tr("the viewer's engine stopped as it started (see {name})", name=log.name))
            try:
                self.engine = Engine(self.socket)
                break
            except (OSError, ConnectionError):
                time.sleep(0.1)
        else:
            raise RuntimeError(TX.tr("the viewer's engine didn't start in a minute"))
        self.engine.open_project(os.path.join(self.dir, "viewer.ebp"))
        self.clips = {}
        return self.engine

    def play(self, key, name, start_at=0):
        """Media `key` loaded into the viewer's monitor, parked at `start_at` (flicks)."""
        e = self.start()
        if key not in self.clips:
            self.clips[key] = e.add_clip(name, key)
        e.set_monitor("source")
        e.play_clip(self.clips[key], start_at=start_at)
        return self.clips[key]

    def stop(self):
        if self.engine is not None:
            try:
                self.engine.close_project()
                self.engine.stop_engine()
            except Exception:  # noqa: BLE001
                pass
            try:
                self.engine.close()
            except Exception:  # noqa: BLE001
                pass
        self.engine = None
        if self.proc is not None:
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        self.clips = {}
        shutil.rmtree(self.dir, ignore_errors=True)


class Scrub(QtWidgets.QWidget):
    """The clip's length: where the playhead is, the range marked; a click or a drag
    moves the playhead."""

    def __init__(self, viewer):
        super().__init__()
        self.v = viewer
        self.setFixedHeight(int(viewer.ctx.theme.size("control_h")))
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def frame_at(self, x):
        n = max(1, self.v.frames)
        return max(0, min(n - 1, round(x / max(1, self.width()) * n)))

    def mousePressEvent(self, e):
        self.v.seek(self.frame_at(e.position().x()))

    def mouseMoveEvent(self, e):
        if e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.v.seek(self.frame_at(e.position().x()))

    def paintEvent(self, _):
        t = self.v.ctx.theme
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, t.color("lane"))
        n = max(1, self.v.frames)
        if self.v.mark_in is not None or self.v.mark_out is not None:
            a = (self.v.mark_in or 0) / n * w
            b = ((self.v.mark_out if self.v.mark_out is not None else n - 1) + 1) / n * w
            p.fillRect(QtCore.QRectF(a, 0, b - a, h), t.color("marks", 70))
            p.fillRect(QtCore.QRectF(a, 0, 2, h), t.color("marks"))
            p.fillRect(QtCore.QRectF(b - 2, 0, 2, h), t.color("marks"))
        x = (self.v.frame + 0.5) / n * w
        p.fillRect(QtCore.QRectF(x - 1, 0, 2, h), t.color("text_bright"))
        p.end()


class Viewer(QtWidgets.QWidget):
    """Picture, scrub bar, transport and marks for the clip chosen in the list."""

    kept = QtCore.Signal()  # a range kept

    def __init__(self, tool):
        super().__init__()
        self.tool, self.ctx = tool, tool.ctx
        self.ve = ViewerEngine()
        self.key = self.name = None
        self.clip = 0
        self.frames, self.rate, self.frame = 1, (24, 1), 0
        self.mark_in = self.mark_out = None
        self.words = []
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        t = self.ctx.theme
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(t.size("space_2")))
        top = QtWidgets.QHBoxLayout()
        self.title = CT.strong(QtWidgets.QLabel(TX.tr("Choose a clip to play it")))
        top.addWidget(self.title, 1)
        self.from_what = CT.dim(QtWidgets.QLabel())
        top.addWidget(self.from_what)
        lay.addLayout(top)
        self.picture = QtWidgets.QWidget()
        self.picture.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
        self.picture.setAttribute(QtCore.Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.picture.setAutoFillBackground(True)
        pal = self.picture.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(0, 0, 0))
        self.picture.setPalette(pal)
        self.picture.setMinimumHeight(200)
        lay.addWidget(self.picture, 1)
        self.scrub = Scrub(self)
        lay.addWidget(self.scrub)
        marks = QtWidgets.QHBoxLayout()
        self.tc = QtWidgets.QLabel("")
        marks.addWidget(self.tc)
        marks.addStretch(1)
        self.range_text = CT.dim(QtWidgets.QLabel(""))
        marks.addWidget(self.range_text)
        lay.addLayout(marks)
        row = QtWidgets.QHBoxLayout()
        self.back = CT.Button(self.ctx, "◀", key="←", on_click=lambda: self.step(-1))
        self.play_b = CT.Button(self.ctx, TX.tr("Play"), key="Space", on_click=self.toggle)
        self.fwd = CT.Button(self.ctx, "▶", key="→", on_click=lambda: self.step(1))
        self.in_b = CT.Button(self.ctx, TX.tr("Mark in"), key="I", on_click=self.mark_in_here)
        self.out_b = CT.Button(self.ctx, TX.tr("Mark out"), key="O", on_click=self.mark_out_here)
        for b in (self.back, self.play_b, self.fwd):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        row = QtWidgets.QHBoxLayout()  # the marks on a row of their own: the transport's keys need the room
        row.addWidget(self.in_b)
        row.addWidget(self.out_b)
        row.addStretch(1)
        self.keep_b = CT.Button(self.ctx, TX.tr("Keep this range"), kind="primary", key=False, on_click=self.keep_range)
        row.addWidget(self.keep_b)
        lay.addLayout(row)
        self.said = CT.dim(QtWidgets.QLabel(""))
        self.said.setWordWrap(True)
        lay.addWidget(self.said)
        self.note = CT.dim(QtWidgets.QLabel(TX.tr("J K L, space, ← → and I O as in editbrain. Picture and sound from the same engine as editbrain; "
                                            "it runs only while the viewer is in use.")))
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.poll = QtCore.QTimer(self, interval=40)
        self.poll.timeout.connect(self.follow)
        self.idle = QtCore.QTimer(self, singleShot=True, interval=IDLE_SECS * 1000)
        self.idle.timeout.connect(self.stop_engine)
        self.show_state()

    def show_state(self):
        on = self.key is not None
        for b in (self.back, self.play_b, self.fwd, self.in_b, self.out_b):
            b.setEnabled(on)
        self.keep_b.setEnabled(on and self.mark_in is not None and self.mark_out is not None and self.mark_out >= self.mark_in)
        self.scrub.update()

    def tc_text(self, f):
        num, den = self.rate
        fps = max(1, round(num / max(1, den)))
        secs = f // fps
        return f"{secs // 3600:02d}:{secs // 60 % 60:02d}:{secs % 60:02d}:{f % fps:02d}"

    # Loading and playing.

    def load(self, m, name):
        """Media `m` (MediaInfo) into the viewer, parked on its first frame."""
        self.key, self.name = m.key, name
        self.frames = max(1, m.frames)
        self.rate = (m.rate_num or 24, m.rate_den or 1)
        self.frame, self.mark_in, self.mark_out = 0, None, None
        self.title.setText(name)
        self.tc.setText(TX.tr("Starting the viewer's engine…"))
        QtWidgets.QApplication.processEvents()
        try:
            self.clip = self.ve.play(m.key, name)
            e = self.ve.engine
            if QtGui.QGuiApplication.platformName() == "xcb":  # presented into the picture's window by its X11 id
                e.show_in(int(self.picture.winId()), "source")
            self.from_what.setText(TX.tr("playing the proxy") if m.proxies_made else TX.tr("playing the original"))
        except Exception as ex:  # noqa: BLE001
            self.tc.setText(TX.tr("Can't play it: {problem}", problem=ex))
            self.key = None
            self.show_state()
            return
        try:
            self.words = self.ve.engine.words(clip=self.clip).get("words") or []
        except Exception:  # noqa: BLE001  (no transcript)
            self.words = []
        self.poll.start()
        self.idle.start()
        self.follow()
        self.show_state()

    def follow(self):
        e = self.ve.engine
        if e is None:
            return
        try:
            st = e.status()
        except Exception:  # noqa: BLE001
            return
        self.frame = st.frame
        playing = st.motion_num != 0
        self.play_b.setText(TX.tr("Pause") if playing else TX.tr("Play"))
        self.tc.setText(self.tc_text(self.frame))
        if playing:
            self.idle.start()
        num, den = self.rate
        at = self.frame * 705_600_000 * den // num
        near = [w["text"] for w in self.words if w.get("start", 0) - 705_600_000 * 2 <= at <= w.get("end", 0) + 705_600_000 * 2]
        self.said.setText(" ".join(near[:16]))
        self.scrub.update()

    def toggle(self):
        e = self.ve.engine
        if e is None:
            return
        if e.status().motion_num != 0:
            e.pause()
        else:
            e.play()
        self.follow()

    def shuttle(self, direction):
        if self.ve.engine is not None:
            self.ve.engine.shuttle(direction)
            self.follow()

    def step(self, n):
        self.seek(self.frame + n)

    def seek(self, f):
        e = self.ve.engine
        if e is None:
            return
        f = max(0, min(self.frames - 1, f))
        e.pause()
        e.seek_frame(f)
        self.frame = f
        self.follow()

    def mark_in_here(self):
        self.mark_in = self.frame
        if self.mark_out is not None and self.mark_out < self.mark_in:
            self.mark_out = None
        self.show_marks()

    def mark_out_here(self):
        self.mark_out = self.frame
        if self.mark_in is not None and self.mark_in > self.mark_out:
            self.mark_in = None
        self.show_marks()

    def show_marks(self):
        if self.mark_in is not None and self.mark_out is not None:
            n = self.mark_out - self.mark_in + 1
            num, den = self.rate
            self.range_text.setText(f"IN {self.tc_text(self.mark_in)}  ·  {n * den / num:.1f} s  ·  OUT {self.tc_text(self.mark_out)}")
        elif self.mark_in is not None:
            self.range_text.setText(f"IN {self.tc_text(self.mark_in)}")
        elif self.mark_out is not None:
            self.range_text.setText(f"OUT {self.tc_text(self.mark_out)}")
        else:
            self.range_text.setText("")
        self.show_state()

    def keep_range(self):
        """The marked stretch kept for Keep footage (step 6), with the handles set there."""
        if self.key is None or self.mark_in is None or self.mark_out is None:
            return
        self.tool.kept_ranges.append({"key": self.key, "name": self.name, "in": self.mark_in, "out": self.mark_out, "rate": self.rate})
        self.mark_in = self.mark_out = None
        self.show_marks()
        self.kept.emit()

    def keyPressEvent(self, e):
        k = e.key()
        Q = QtCore.Qt.Key
        acts = {Q.Key_Space: self.toggle, Q.Key_J: lambda: self.shuttle(-1), Q.Key_K: lambda: self.ve.engine and self.ve.engine.pause(),
                Q.Key_L: lambda: self.shuttle(1), Q.Key_Left: lambda: self.step(-1), Q.Key_Right: lambda: self.step(1),
                Q.Key_I: self.mark_in_here, Q.Key_O: self.mark_out_here}
        if k in acts and self.key is not None:
            acts[k]()
            self.follow()
            return
        super().keyPressEvent(e)

    def stop_engine(self):
        """Left unused (or the clips left): the viewer's engine stopped, its project gone."""
        self.poll.stop()
        self.idle.stop()
        self.ve.stop()
        self.key = None
        self.title.setText(TX.tr("Choose a clip to play it"))
        self.from_what.setText("")
        self.tc.setText("")
        self.said.setText("")
        self.show_state()
