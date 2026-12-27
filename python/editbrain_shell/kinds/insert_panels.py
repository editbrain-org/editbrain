"""An audio insert's settings (docs/compositing-audio-spec.md, step 2): the EQ panel (its response curve drawn from the engine's
GetEqResponse over a live spectrum of what goes into it, the bands dragged on the curve,
each band's type, frequency, gain and Q below), the Noise Reduction panel (Reduction,
Threshold, Smoothing; the floor tracked or learned from the marks; what is heard, or
what is removed; the spectrum in and out), and Insert settings for every other effect (a
row for each of its settings).

Each shows the insert Edit last opened it on (its args: target, bus, insert). A drag is one
undo step: SetInsert calls as it goes, in one transaction kept when it settles."""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import inserts_ui as IU
from editbrain_shell import menus as M
from editbrain_shell import overflow as O

SPECTRUM_MS = 50  # the analyzer read 20 times a second while it shows
SEND_MS = 40  # a drag's settings sent at most this often
LO_HZ, HI_HZ = 20.0, 20000.0
DB_RANGE = 24.0  # the curve's view: ±24 dB
TYPES = [TX.tr_later("Peaking"), TX.tr_later("Low shelf"), TX.tr_later("High shelf"), TX.tr_later("Low pass"), TX.tr_later("High pass"), TX.tr_later("Notch"), TX.tr_later("Band pass")]
GAINLESS = (3, 4, 5, 6)  # pass, notch and band-pass bands have no gain


def x_of(f, w):
    return w * math.log(max(f, LO_HZ) / LO_HZ) / math.log(HI_HZ / LO_HZ)


def f_of(x, w):
    return LO_HZ * (HI_HZ / LO_HZ) ** min(max(x / max(w, 1), 0.0), 1.0)


class InsertPanel(registry.Panel):
    """What the three share: the insert followed, its settings read and sent, the bar."""

    scrolls = True
    kind_title = TX.tr_later("Insert settings")

    def build(self):
        self.filling = False  # settings being shown: their controls' changes aren't edits
        self.row = None  # the insert as GetInserts has it
        self.info = None  # its kind as GetEffectKinds has it
        self.open = False
        self.pending = {}
        self.label = ""
        self.send_timer = QtCore.QTimer(singleShot=True, interval=SEND_MS)
        self.send_timer.timeout.connect(self.send)
        self.spectrum_timer = QtCore.QTimer(interval=SPECTRUM_MS)
        self.spectrum_timer.timeout.connect(self.read_spectrum)
        self.spectrum = None
        t = self.ctx.theme
        root = QtWidgets.QWidget()
        self.outer = QtWidgets.QVBoxLayout(root)
        m = t.size("space_3")
        self.outer.setContentsMargins(m, m, m, m)
        self.outer.setSpacing(t.size("space_3"))
        self.banner = CT.Banner(self.ctx, TX.tr("No insert"), TX.tr("Edit an insert in the Mixer's strips or the Inspector to show its settings here."), tone="info")
        self.banner.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)
        self.outer.addWidget(self.banner, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(t.size("space_2"))
        self.title = CT.strong(QtWidgets.QLabel())
        self.title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        bar.addWidget(self.title, 1)
        self.latency = CT.dim(QtWidgets.QLabel())
        bar.addWidget(self.latency)
        self.on = H.tag(CT.Toggle(self.ctx, "On", True, lambda v: None if self.filling else self.ctx.run("audio.insert_on", **self.where(on=v))), "audio.insert_on")
        bar.addWidget(self.on)
        self.bar = QtWidgets.QWidget()
        self.bar.setLayout(bar)
        self.outer.addWidget(self.bar)
        self.body = QtWidgets.QWidget()
        self.body_lay = QtWidgets.QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(t.size("space_3"))
        self.outer.addWidget(self.body, 1)
        self.make_body()
        QtCore.QTimer.singleShot(0, self.retarget)
        return root

    def make_body(self):
        pass

    def header(self):
        return None

    def args(self):
        a = self.ctx.args or {}
        return int(a.get("target") or 0), a.get("bus", ""), a.get("insert", "")

    def where(self, **more):
        target, bus, insert = self.args()
        return {"target": target, "bus": bus, "insert": insert, **more}

    def retarget(self):
        """Show the insert its args name (Edit on an insert sets them), read afresh."""
        if getattr(self, "closed", False):
            return
        target, bus, insert = self.args()
        self.row = None
        if target and insert:
            try:
                self.row = next((r for r in self.ctx.engine.inserts(target, bus=bus)["inserts"] if r["id"] == insert), None)
            except Exception:  # noqa: BLE001  (gone)
                self.row = None
        has = self.row is not None
        self.banner.setVisible(not has)
        self.outer.setStretch(self.outer.indexOf(self.banner), 0 if has else 1)
        self.bar.setVisible(has)
        self.body.setVisible(has)
        if not has:
            self.spectrum_timer.stop()
            return
        self.info = IU.kind_info(self.ctx.engine, self.row["kind"])
        self.title.setText(f"{self.row['name']} · {IU.owner_name(self.ctx, target, bus)}")
        self.latency.setText(TX.tr("Latency {samples} samples, made up", samples=self.row["latency"]) if self.row["latency"] else TX.tr("Latency 0"))
        self.filling = True
        try:
            self.on.setChecked(self.row["on"])
            self.show_settings()
        finally:
            self.filling = False
        if self.wants_spectrum():
            self.spectrum_timer.start()

    def wants_spectrum(self):
        return False

    def value(self, pid):
        """A setting as set, else its default."""
        if pid in self.pending:
            return self.pending[pid]
        if self.row and pid in self.row["params"]:
            return float(self.row["params"][pid])
        p = next((p for p in (self.info or {}).get("params", []) if p["id"] == pid), None)
        return float(p["default"]) if p else 0.0

    def set_params(self, params, final, label):
        """Settings changed: sent as they go (at most every SEND_MS), one undo step when
        the drag settles."""
        if not self.row or self.filling:
            return
        if not self.open and not final:
            self.ctx.engine.begin(f"{label} ({self.row['name']})", preview=True)
            self.open = True
        self.label = label
        self.pending.update(params)
        if final:
            self.send()
            if self.open:
                self.open = False
                try:
                    self.ctx.engine.commit()
                except Exception as ex:  # noqa: BLE001
                    self.ctx.say(f"{TX.tr(self.kind_title)}: {ex}")
            self.retarget()
        elif not self.send_timer.isActive():
            self.send_timer.start()

    def send(self):
        if not self.pending or not self.row:
            return
        target, bus, insert = self.args()
        params, self.pending = dict(self.pending), {}
        try:
            self.ctx.engine.set_insert(target, insert, params=params, bus=bus, label=self.label)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"{TX.tr(self.kind_title)}: {ex}")
        self.row["params"].update(params)
        self.after_send()

    def after_send(self):
        pass

    def read_spectrum(self):
        target, bus, _ = self.args()
        if not target or not self.root_visible():
            return
        try:
            self.spectrum = self.ctx.engine.spectrum(target, bus=bus)
        except Exception:  # noqa: BLE001
            self.spectrum = None
        self.spectrum_changed()

    def root_visible(self):
        return self.body.isVisible()

    def spectrum_changed(self):
        pass

    def show_settings(self):
        pass

    def on_event(self, event):
        if event.HasField("project") and not self.open:
            self.retarget()

    def more_menu(self, at):
        target, bus, insert = self.args()
        m = M.Menu(self.ctx, "inserts", TX.tr(self.kind_title), help=f"panel/{self.ctx.kind}" if hasattr(self.ctx, "kind") else "panel/mixer", own=True)
        if self.row:
            m.command("audio.insert_on", TX.tr("On"), checked=self.row["on"], **self.where(on=not self.row["on"]))
            IU.chain_entries(m, target, bus)
            m.sep()
            m.command("audio.remove_insert", **self.where())
        m.exec(at)
        return True

    def close(self):
        self.closed = True
        self.spectrum_timer.stop()
        if self.open:
            self.open = False
            try:
                self.ctx.engine.commit()
            except Exception:  # noqa: BLE001
                pass


class Spectrum(QtWidgets.QWidget):
    """What goes in (gray) and comes out (green), and over them what an EQ draws: its
    response curve and its bands' handles (`eq`)."""

    def __init__(self, panel, eq=False):
        super().__init__()
        self.panel, self.eq = panel, eq
        self.curve = []  # [[hertz, dB]] from GetEqResponse
        self.held = None  # the band being dragged
        self.chosen = 0  # the band picked (0: none)
        self.setMinimumHeight(160)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        H.tag(self, "audio.edit_insert")
        if eq:
            self.setToolTip(TX.tr("Drag a band's handle: across for its frequency, up and down for its gain; the wheel over it for its Q"))

    def y_of(self, db):
        h = self.height()
        return h / 2 - db / DB_RANGE * (h / 2 - 8)

    def db_of(self, y):
        h = self.height()
        return (h / 2 - y) / (h / 2 - 8) * DB_RANGE

    def bands(self):
        p = self.panel
        out = []
        for n in range(1, 9):
            if p.value(f"b{n}.on") < 0.5:
                continue
            t = int(p.value(f"b{n}.type"))
            out.append((n, p.value(f"b{n}.freq"), 0.0 if t in GAINLESS else p.value(f"b{n}.gain"), t))
        return out

    def paintEvent(self, _):
        t = self.panel.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), t.color("sunken"))
        p.setPen(QtGui.QPen(t.color("line"), 1))
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            x = x_of(f, w)
            p.drawLine(QtCore.QPointF(x, 0), QtCore.QPointF(x, h))
        for db in (-12, 0, 12):
            y = self.y_of(db)
            p.drawLine(QtCore.QPointF(0, y), QtCore.QPointF(w, y))
        small = QtGui.QFont(t.font("small"))
        p.setFont(small)
        p.setPen(t.color("text_dim"))
        for f, s in ((100, "100"), (1000, "1k"), (10000, "10k")):
            p.drawText(QtCore.QPointF(x_of(f, w) + 3, h - 4), s)
        sp = self.panel.spectrum or {}
        for key, colour in (("input", "text_dim"), ("output", "waveform")):
            vals = sp.get(key) or []
            if not vals:
                continue
            path = QtGui.QPainterPath(QtCore.QPointF(0, h))
            for f, db in zip(sp["freqs"], vals):
                # The spectrum's own scale: 0 dB at the top, -90 at the foot.
                path.lineTo(QtCore.QPointF(x_of(f, w), h * min(max(-db / 90.0, 0.0), 1.0)))
            path.lineTo(QtCore.QPointF(w, h))
            c = QtGui.QColor(t.color(colour))
            c.setAlpha(70)
            p.fillPath(path, c)
        if not self.eq:
            return
        if self.curve:
            path = QtGui.QPainterPath()
            for i, (f, db) in enumerate(self.curve):
                pt = QtCore.QPointF(x_of(f, w), self.y_of(max(-DB_RANGE, min(DB_RANGE, db))))
                path.moveTo(pt) if i == 0 else path.lineTo(pt)
            p.setPen(QtGui.QPen(t.color("text_bright"), 2))
            p.drawPath(path)
        for n, f, db, _ in self.bands():
            pt = QtCore.QPointF(x_of(f, w), self.y_of(db))
            on = n in (self.chosen, self.held)
            p.setPen(QtGui.QPen(t.color("selected" if on else "marks"), 2))
            p.setBrush(t.color("marks") if on else t.color("sunken"))
            p.drawEllipse(pt, 6, 6)

    def band_at(self, pos):
        w = self.width()
        best, dist = 0, 12.0
        for n, f, db, _ in self.bands():
            d = math.hypot(x_of(f, w) - pos.x(), self.y_of(db) - pos.y())
            if d < dist:
                best, dist = n, d
        return best

    def mousePressEvent(self, e):
        if self.eq and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.held = self.band_at(e.position())
            if self.held:
                self.chosen = self.held
                self.panel.choose_band(self.held)
            self.update()

    def mouseMoveEvent(self, e):
        if not self.held:
            return
        n = self.held
        params = {f"b{n}.freq": round(f_of(e.position().x(), self.width()), 1)}
        if int(self.panel.value(f"b{n}.type")) not in GAINLESS:
            params[f"b{n}.gain"] = round(max(-DB_RANGE, min(DB_RANGE, self.db_of(e.position().y()))), 1)
        self.panel.set_params(params, False, TX.tr("Band {n}", n=n))
        self.update()

    def mouseReleaseEvent(self, e):
        if self.held:
            self.held = None
            self.panel.set_params({}, True, self.panel.label or TX.tr("Band"))

    def wheelEvent(self, e):
        n = self.band_at(e.position()) if self.eq else 0
        if not n:
            return
        q = self.panel.value(f"b{n}.q") * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)
        self.panel.set_params({f"b{n}.q": round(max(0.1, min(30.0, q)), 2)}, True, TX.tr("Band {n} Q", n=n))


@registry.panel("eq", "EQ")
class EqPanel(InsertPanel):
    """The EQ's curve over the spectrum of what goes into it, its bands below."""

    kind_title = "EQ"

    def make_body(self):
        self.view = Spectrum(self, eq=True)
        self.body_lay.addWidget(self.view, 1)
        self.strip = QtWidgets.QWidget()
        self.flow = O.FlowLayout(self.strip)
        self.body_lay.addWidget(self.strip)
        self.cells = {}
        for n in range(1, 9):
            cell = QtWidgets.QWidget()
            g = QtWidgets.QGridLayout(cell)
            g.setContentsMargins(0, 0, 0, 0)
            g.setSpacing(self.ctx.theme.size("space_1"))
            on = CT.Toggle(self.ctx, TX.tr("Band {n}", n=n), True, lambda v, n=n: self.set_params({f"b{n}.on": 1.0 if v else 0.0}, True, TX.tr("Band {n}", n=n)))
            typ = CT.Button(self.ctx, TX.tr("Peaking"), kind="ghost", key=False)
            typ.clicked.connect(lambda _=False, n=n, b=typ: self.type_menu(n, b))
            freq = CT.NumberField(self.ctx, 1000, LO_HZ, HI_HZ, 0, "Hz", on_change=lambda v, f, n=n: self.set_params({f"b{n}.freq": v}, f, TX.tr("Band {n}", n=n)), width=76)
            gain = CT.NumberField(self.ctx, 0, -30, 30, 1, "dB", on_change=lambda v, f, n=n: self.set_params({f"b{n}.gain": v}, f, TX.tr("Band {n}", n=n)), width=76)
            q = CT.NumberField(self.ctx, 1.0, 0.1, 30, 2, "Q", on_change=lambda v, f, n=n: self.set_params({f"b{n}.q": v}, f, TX.tr("Band {n}", n=n)), width=76)
            for r, w in enumerate((on, typ, freq, gain, q)):
                g.addWidget(w, r, 0)
            self.flow.addWidget(cell)
            self.cells[n] = (on, typ, freq, gain, q)
        self.trim = CT.ParamRow(self.ctx, TX.tr("Output"), -30, 30, 0.0, 0.0, "dB", 1, on_change=lambda v, f: self.set_params({"output": v}, f, TX.tr("EQ output")))
        self.body_lay.addWidget(self.trim)

    def wants_spectrum(self):
        return True

    def type_menu(self, n, at):
        m = M.Menu(self.ctx, "inserts", TX.tr("Band {n}", n=n), help="panel/eq")
        now = int(self.value(f"b{n}.type"))
        for i, name in enumerate(TYPES):
            m.do(TX.tr(name), lambda i=i: self.set_params({f"b{n}.type": float(i)}, True, TX.tr("Band {n} type", n=n)), checked=i == now)
        m.exec(at.mapToGlobal(QtCore.QPoint(0, at.height())))

    def choose_band(self, n):
        pass

    def show_settings(self):
        if not self.row or self.row["kind"] not in ("parametric_eq", "parametric_eq_full"):
            self.strip.setVisible(False)
        else:
            self.strip.setVisible(True)
            for n, (on, typ, freq, gain, q) in self.cells.items():
                t = int(self.value(f"b{n}.type"))
                on.setChecked(self.value(f"b{n}.on") >= 0.5)
                typ.setText(TX.tr(TYPES[t]) if t < len(TYPES) else "?")
                freq.set_value(self.value(f"b{n}.freq"))
                gain.set_value(self.value(f"b{n}.gain"))
                gain.setEnabled(t not in GAINLESS)
                q.set_value(self.value(f"b{n}.q"))
        self.trim.set_value(self.value("output"))
        self.after_send()

    def after_send(self):
        target, bus, insert = self.args()
        try:
            self.view.curve = self.ctx.engine.eq_response(target, insert, bus=bus, points=192)
        except Exception:  # noqa: BLE001  (an effect with no curve)
            self.view.curve = []
        self.view.update()

    def spectrum_changed(self):
        self.view.update()


@registry.panel("noise_reduction", "Noise Reduction")
class NoisePanel(InsertPanel):
    """A noise reducer's settings, the floor it works from, and what is heard."""

    kind_title = TX.tr_later("Noise Reduction")

    def make_body(self):
        rows = [("reduction", TX.tr_later("Reduction"), 0, 40, "dB", 0), ("threshold", TX.tr_later("Threshold"), 0, 20, "dB", 1), ("smoothing", TX.tr_later("Smoothing"), 0, 100, "%", 0)]
        self.rows = {}
        for pid, name, lo, hi, unit, dec in rows:
            r = CT.ParamRow(self.ctx, TX.tr(name), lo, hi, 0.0, None, unit, dec, on_change=lambda v, f, pid=pid, name=name: self.set_params({pid: v}, f, name))
            self.rows[pid] = r
            self.body_lay.addWidget(r)
        self.body_lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Noise floor")), self.ctx.theme))
        self.floor = CT.Segmented(self.ctx, [("tracked", TX.tr("Tracked")), ("learned", TX.tr("Learned"))], "tracked",
                                  on_change=lambda k: self.set_params({"mode": 1.0 if k == "learned" else 0.0}, True, TX.tr("Noise floor")))
        self.body_lay.addWidget(self.floor)
        learn_row = QtWidgets.QHBoxLayout()
        self.learn_note = CT.dim(QtWidgets.QLabel(TX.tr("Mark a second or more of room tone (noise alone), then learn: the floor is kept with this insert.")))
        self.learn_note.setWordWrap(True)
        learn_row.addWidget(self.learn_note, 1)
        self.learn = H.tag(CT.Button(self.ctx, TX.tr("Learn from the marks"), kind="primary", key=False), "audio.learn_noise")
        self.learn.clicked.connect(lambda: self.ctx.run("audio.learn_noise", **{"target": self.args()[0], "insert": self.args()[2]}))
        learn_row.addWidget(self.learn)
        self.body_lay.addLayout(learn_row)
        self.body_lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Listen to")), self.ctx.theme))
        self.listen = CT.Segmented(self.ctx, [("output", TX.tr("Output")), ("removed", TX.tr("What's removed"))], "output",
                                   on_change=lambda k: self.set_params({"listen": 1.0 if k == "removed" else 0.0}, True, TX.tr("Listen to")))
        self.body_lay.addWidget(self.listen)
        self.view = Spectrum(self)
        self.view.setToolTip(TX.tr("What goes in (gray) and what comes out (green), as it plays"))
        self.body_lay.addWidget(self.view, 1)

    def wants_spectrum(self):
        return True

    def show_settings(self):
        for pid, r in self.rows.items():
            r.set_value(self.value(pid))
        learned = self.value("mode") >= 0.5
        self.floor.set_value("learned" if learned else "tracked")
        kept = bool(self.row and self.row.get("state"))
        self.learn_note.setText(TX.tr("A floor is learned and kept with this insert.") if kept else
                                TX.tr("Mark a second or more of room tone (noise alone), then learn: the floor is kept with this insert."))
        self.listen.set_value("removed" if self.value("listen") >= 0.5 else "output")
        # Only a clip's or a track's chain can learn (a bus has no one sound to learn from).
        self.learn.setEnabled(not self.args()[1])

    def spectrum_changed(self):
        self.view.update()


@registry.panel("insert", "Insert settings")
class SettingsPanel(InsertPanel):
    """Any effect's settings, a row each."""

    kind_title = TX.tr_later("Insert settings")

    def make_body(self):
        self.form = QtWidgets.QWidget()
        self.form_lay = QtWidgets.QVBoxLayout(self.form)
        self.form_lay.setContentsMargins(0, 0, 0, 0)
        self.form_lay.setSpacing(self.ctx.theme.size("space_2"))
        self.body_lay.addWidget(self.form)
        self.body_lay.addStretch(1)
        self.shape = None
        self.widgets = {}

    def show_settings(self):
        params = (self.info or {}).get("params", [])
        shape = (self.row["kind"], tuple(p["id"] for p in params))
        if shape != self.shape:
            self.shape = shape
            while self.form_lay.count():
                w = self.form_lay.takeAt(0).widget()
                if w is not None:
                    w.deleteLater()
            self.widgets = {}
            for p in params:
                self.form_lay.addWidget(self.make_row(p))
        for p in params:
            w = self.widgets.get(p["id"])
            v = self.value(p["id"])
            if isinstance(w, CT.ParamRow):
                w.set_value(v)
            elif isinstance(w, CT.Toggle):
                w.setChecked(v >= 0.5)
            elif isinstance(w, CT.Segmented):
                w.set_value(int(round(v)))
            elif isinstance(w, CT.NumberField):
                w.set_value(v)

    def make_row(self, p):
        pid, name = p["id"], p["name"]
        if p["unit"] == "toggle":
            w = CT.Toggle(self.ctx, name, False, lambda v: self.set_params({pid: 1.0 if v else 0.0}, True, name))
        elif p["unit"] == "choice" and len(p["choices"]) <= 4:
            row = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(CT.dim(QtWidgets.QLabel(name)))
            w = CT.Segmented(self.ctx, list(enumerate(p["choices"])), 0, on_change=lambda k: self.set_params({pid: float(k)}, True, name))
            lay.addWidget(w, 1)
            self.widgets[pid] = w
            return row
        elif p["unit"] == "choice":
            row = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(CT.dim(QtWidgets.QLabel(name)))
            b = CT.Button(self.ctx, p["choices"][0], kind="ghost", key=False)
            b.clicked.connect(lambda _=False, b=b: self.choice_menu(p, b))
            lay.addWidget(b, 1)
            self.widgets[pid] = b
            return row
        elif p["log"]:
            row = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(CT.dim(QtWidgets.QLabel(name)), 1)
            w = CT.NumberField(self.ctx, p["default"], p["min"], p["max"], 1 if p["max"] < 100 else 0, UNITS.get(p["unit"], ""),
                               on_change=lambda v, f: self.set_params({pid: v}, f, name), width=96)
            lay.addWidget(w)
            self.widgets[pid] = w
            return row
        else:
            dec = 0 if p["max"] - p["min"] >= 50 else (1 if p["max"] - p["min"] >= 5 else 2)
            w = CT.ParamRow(self.ctx, name, p["min"], p["max"], p["default"], p["default"], UNITS.get(p["unit"], ""), dec,
                            on_change=lambda v, f: self.set_params({pid: v}, f, name))
        self.widgets[pid] = w
        return w

    def choice_menu(self, p, at):
        m = M.Menu(self.ctx, "inserts", p["name"], help="panel/insert")
        now = int(round(self.value(p["id"])))
        for i, c in enumerate(p["choices"]):
            m.do(c, lambda i=i: self.set_params({p["id"]: float(i)}, True, p["name"]), checked=i == now)
        m.exec(at.mapToGlobal(QtCore.QPoint(0, at.height())))


UNITS = {"decibels": "dB", "hertz": "Hz", "percent": "%", "milliseconds": "ms", "seconds": "s", "q": "", "ratio": ":1", "none": ""}
