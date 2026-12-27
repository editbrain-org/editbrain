"""The Inspector's Stabilize section (docs/compositing-audio-spec.md, step 9). Before analysis: the motion model and Analyze. While a pass runs: a
banner with its progress and Stop. Analyzed: On (off: the shot as it was), Mode Smooth or
Lock, Smoothness, Strength (keyframeable), Framing Crop (the zoom it uses said) or None,
Most zoom, and Analyze again; a warning banner when the steadiest framing needs more zoom
than allowed. The work is stabilizing.py's and the engine's (SetStabilize)."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import keyframes as K
from editbrain_shell import stabilizing as ST

MODELS = [("translation", TX.tr_later("Move")), ("similarity", TX.tr_later("Move, turn and scale"))]
STRENGTH = "stabilize.strength"


class StabilizeSection(QtWidgets.QWidget):
    def __init__(self, owner, KeyControls):
        super().__init__()
        self.owner, self.ctx = owner, owner.ctx
        self.item = 0
        self.data = {}
        self.filling = False
        self.pass_id = 0
        t = self.ctx.theme
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(t.size("space_1")))

        def row(label, w, stretch=True):
            r = QtWidgets.QHBoxLayout()
            lab = CT.dim(QtWidgets.QLabel(label))
            lab.setMinimumWidth(96)
            r.addWidget(lab)
            r.addWidget(w)
            if stretch:
                r.addStretch(1)
            return r

        self.note = CT.dim(QtWidgets.QLabel())
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        # Before analysis.
        self.before = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(self.before)
        bl.setContentsMargins(0, 0, 0, 0)
        self.model = CT.Segmented(self.ctx, [(k, TX.tr(v)) for k, v in MODELS], "similarity")
        self.model.setToolTip(TX.tr("Move: the camera only moved; Move, turn and scale: it turned and leaned too (most handheld shots)"))
        bl.addLayout(row(TX.tr("Motion"), self.model))
        ar = QtWidgets.QHBoxLayout()
        ar.addStretch(1)
        self.analyse_b = CT.Button(self.ctx, TX.tr("Analyze"), kind="primary", on_click=self.analyse, key=False)
        H.tag(self.analyse_b, "stabilize.analyse")
        ar.addWidget(self.analyse_b)
        bl.addLayout(ar)
        lay.addWidget(self.before)
        # While a pass runs.
        self.progress = CT.Banner(self.ctx, TX.tr("Analyzing"), "", tone="info", buttons=[(TX.tr("Stop"), self.stop, "secondary", False)])
        self.bar = self.progress.insert(QtWidgets.QProgressBar())
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(int(t.size("space_2")) + 2)
        self.bar.setMaximumWidth(120)
        lay.addWidget(self.progress)
        # Analyzed.
        self.after = QtWidgets.QWidget()
        al = QtWidgets.QVBoxLayout(self.after)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(int(t.size("space_1")))
        self.on = CT.Toggle(self.ctx, TX.tr("On"), on_change=lambda v: self.set(label=TX.tr("Stabilize on") if v else TX.tr("Stabilize off"), on=v))
        self.on.setToolTip(TX.tr("Off shows the shot as it was: before and after"))
        al.addLayout(row(TX.tr("Stabilize"), self.on))
        self.mode = CT.Segmented(self.ctx, [("smooth", TX.tr("Smooth")), ("lock", TX.tr("Lock"))], "smooth", on_change=lambda k: self.set(label=TX.tr("Lock the shot") if k == "lock" else TX.tr("Smooth the shot"), mode=k))
        self.mode.setToolTip(TX.tr("Smooth keeps the camera's own move and takes out the shake; Lock holds the shot still, as on a tripod"))
        al.addLayout(row(TX.tr("Mode"), self.mode))
        self.smooth = CT.ParamRow(self.ctx, TX.tr("Smoothness"), 1, 120, 30, unit="fr", decimals=0, on_change=lambda v, f: f and self.set(label=TX.tr("Smoothness"), smoothness=float(v)))
        self.smooth.setToolTip(TX.tr("How many frames the camera's path is smoothed over: more is steadier and needs more zoom"))
        al.addWidget(self.smooth)
        self.keys = KeyControls(owner, STRENGTH)
        self.strength = CT.ParamRow(self.ctx, TX.tr("Strength"), 0, 100, 100, unit="%", decimals=0, keys=self.keys, on_change=lambda v, f: f and self.set_strength(v / 100))
        self.strength.setToolTip(TX.tr("How much of the correction is used: keyframe it to steady only part of the shot"))
        al.addWidget(self.strength)
        fr = QtWidgets.QHBoxLayout()
        flab = CT.dim(QtWidgets.QLabel(TX.tr("Framing")))
        flab.setMinimumWidth(96)
        fr.addWidget(flab)
        self.framing = CT.Segmented(self.ctx, [("crop", TX.tr("Crop")), ("none", TX.tr("None"))], "crop", on_change=lambda k: self.set(label=TX.tr("Framing"), framing=k))
        self.framing.setToolTip(TX.tr("Crop zooms in just enough to hide the edges the correction leaves; None shows them"))
        fr.addWidget(self.framing)
        self.zoom_note = CT.dim(QtWidgets.QLabel())
        fr.addWidget(self.zoom_note)
        fr.addStretch(1)
        al.addLayout(fr)
        self.most = CT.ParamRow(self.ctx, TX.tr("Most zoom"), 100, 200, 110, unit="%", decimals=0, on_change=lambda v, f: f and self.set(label=TX.tr("Most zoom"), max_zoom=v / 100))
        self.most.setToolTip(TX.tr("The most Crop may zoom in; past it, some edges show"))
        al.addWidget(self.most)
        mr = QtWidgets.QHBoxLayout()
        mlab = CT.dim(QtWidgets.QLabel(TX.tr("Motion")))
        mlab.setMinimumWidth(96)
        mr.addWidget(mlab)
        self.model_note = CT.dim(QtWidgets.QLabel())
        mr.addWidget(self.model_note, 1)
        self.again = CT.Button(self.ctx, TX.tr("Analyze again"), kind="ghost", on_click=self.analyse, key=False)
        H.tag(self.again, "stabilize.analyse")
        mr.addWidget(self.again)
        al.addLayout(mr)
        self.warn = CT.Banner(self.ctx, TX.tr("More zoom needed"), "", tone="warn")
        self.warn.text.setWordWrap(True)
        al.addWidget(self.warn)
        lay.addWidget(self.after)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.poll)
        self.refresh()

    # What it shows.

    def show_item(self, items):
        self.item = items[0] if len(items) == 1 else 0
        self.refresh()

    def refresh(self):
        self.data = {}
        if self.item:
            try:
                self.data = self.ctx.engine.stabilize(self.item)
            except Exception:  # noqa: BLE001  (not a picture item)
                self.data = {}
        s = self.data.get("settings")
        p = self.pass_now()
        self.filling = True
        try:
            if not self.item or not self.data.get("size"):
                self.note.setText(TX.tr("Choose one picture item that plays a clip to stabilize it."))
                self.note.show()
                for w in (self.before, self.progress, self.after):
                    w.hide()
                return
            analysed = bool(self.data.get("analysed"))
            self.progress.setVisible(p is not None)
            if p is not None:
                self.progress.set_text(TX.tr("Analyzing"), TX.tr("frame {done} of {total}", done=p["done"], total=p["total"] or "…") + (" · " + TX.tr("waiting while you play") if p["state"] == "held" else ""))
                self.bar.setMaximum(max(1, p["total"]))
                self.bar.setValue(p["done"])
                self.timer.start()
            else:
                self.timer.stop()
            self.before.setVisible(not analysed and p is None)
            self.note.setVisible(not analysed)
            self.note.setText(TX.tr("Not analyzed. Analyze finds how the camera moved over the clip, in the background (it waits while you play)."))
            self.after.setVisible(analysed)
            if s:
                self.model.set_value(s["model"])
            if not analysed:
                return
            self.on.blockSignals(True)
            self.on.setChecked(bool(s["on"]))
            self.on.blockSignals(False)
            self.mode.set_value(s["mode"])
            self.smooth.set_value(s["smoothness"])
            self.strength.set_value(self.strength_now() * 100)
            self.framing.set_value(s["framing"])
            self.most.set_value(s["max_zoom"] * 100)
            self.most.setEnabled(s["framing"] == "crop")
            z = self.data.get("zoom", 1.0)
            self.zoom_note.setText(TX.tr("zoom {percent}%", percent=f"{z * 100:.1f}") if s["framing"] == "crop" else TX.tr("edges show"))
            model = dict(MODELS).get(s["model"], s["model"])
            self.model_note.setText(TX.tr(model) + " · " + TX.tr("analyzed"))
            over = bool(self.data.get("over"))
            self.warn.setVisible(over)
            if over:
                n = int(self.data.get("frames_over", 0))
                self.warn.set_text(TX.tr("More zoom needed"), TX.trn("The steadiest framing needs {need}% zoom; at most {most}% some edges show on {n} frame. Raise Most zoom, lower Strength or Smoothness, or choose None.",
                                          "The steadiest framing needs {need}% zoom; at most {most}% some edges show on {n} frames. Raise Most zoom, lower Strength or Smoothness, or choose None.",
                                          n, need=f"{self.data['need'] * 100:.0f}", most=f"{s['max_zoom'] * 100:.0f}"))
        finally:
            self.filling = False

    def strength_now(self):
        """Strength at the playhead (its keys there, if it has any), 0 to 1."""
        s = self.data.get("settings") or {}
        k = self.owner.keyed_item()
        if k is not None:
            _, it, at = k
            if K.of(it.get("props")).get(STRENGTH) and K.covers(it, at):
                try:
                    v = self.ctx.engine.key_value(it["id"], STRENGTH, at, sequence_time=True)
                except Exception:  # noqa: BLE001  (gone: as it is set)
                    v = None
                if v:
                    return float(v[0])
        return float(s.get("strength", 1.0))

    def pass_now(self):
        if not self.item:
            return None
        track = (self.data.get("settings") or {}).get("track") or 0
        try:
            ps = self.ctx.engine.passes()
        except Exception:  # noqa: BLE001
            return None
        return next((p for p in ps if p["kind"] == "stabilize" and track and p["track"] == track and p["state"] in ("running", "held")), None)

    def poll(self):
        p = self.pass_now()
        if p is None:
            self.timer.stop()
            self.refresh()
            ST.follow(self.ctx._shell)
            return
        self.progress.set_text(TX.tr("Analyzing"), TX.tr("frame {done} of {total}", done=p["done"], total=p["total"] or "…") + (" · " + TX.tr("waiting while you play") if p["state"] == "held" else ""))
        self.bar.setMaximum(max(1, p["total"]))
        self.bar.setValue(p["done"])

    # Changing it.

    def set(self, label="", **fields):
        if self.filling or not self.item:
            return
        try:
            self.ctx.engine.set_stabilize(self.item, label=label, **fields)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"stabilize: {ex}")
        self.refresh()

    def set_strength(self, v):
        """Strength: at the playhead when it has keys (a key there set), else the setting."""
        if self.filling or not self.item:
            return
        k = self.owner.keyed_item()
        if k is not None:
            _, it, at = k
            if K.of(it.get("props")).get(STRENGTH) and K.covers(it, at):
                try:
                    self.ctx.engine.set_key(it["id"], STRENGTH, at, value=v, sequence_time=True, label=TX.tr("Strength"))
                except Exception as ex:  # noqa: BLE001  (refused: said)
                    self.ctx.say(f"stabilize: {ex}")
                self.refresh()
                return
        self.set(label=TX.tr("Strength"), strength=v)

    def analyse(self):
        try:
            ST.analyse(self.ctx._shell, self.item, self.model.value() if not self.data.get("analysed") else None)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"stabilize: {ex}")
        self.refresh()

    def stop(self):
        p = self.pass_now()
        if p is not None:
            self.ctx.engine.stop_pass(p["id"])
        self.refresh()
