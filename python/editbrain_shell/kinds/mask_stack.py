"""The Inspector's Mask section (docs/compositing-audio-spec.md, step 5): the item's matte stack, a row a source (its combine, invert and opacity),
the chosen source's settings under the list, Add ▾ for a new one, and Follows to ride a
track from the Tracking panel. Choosing a row shows that mask on the record monitor with
its tools (masking.py). A drag on a setting is tried as it goes and kept as one undo
step.

An automatic mask (step 6) shows, instead of a shape's settings, how much of the item it
has propagated over, its clicked frames (Clear), its refinement (Grow/shrink, Soften,
Gamma, Steady) and Freeze to a matte; a frozen one, its frames. With the production's AI
setting None a banner says automatic masks are off."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import masking as MS
from editbrain_shell import menus as M

TITLES = {"rectangle": TX.tr_later("Rectangle"), "ellipse": TX.tr_later("Ellipse"), "spline": TX.tr_later("Spline"), "polygon": TX.tr_later("Polygon"), "track": TX.tr_later("Track matte"),
          "auto": TX.tr_later("Auto mask"), "media": TX.tr_later("Frozen matte")}
KEY_TITLES = {"chroma": TX.tr_later("Chroma key"), "luma": TX.tr_later("Luma key"), "difference": TX.tr_later("Difference key")}
REFINE = (("grow", TX.tr_later("Grow/shrink"), -50, 50, "px", 1, TX.tr_later("Grows the matte by this many pixels of the picture, or shrinks it (below 0)")),
          ("soften", TX.tr_later("Soften"), 0, 50, "px", 1, TX.tr_later("Softens its edge, a blur this many pixels wide")),
          ("gamma", TX.tr_later("Gamma"), 0.1, 10, "", 2, TX.tr_later("Above 1 lifts its grays (a softer edge kept more), below 1 lowers them")),
          ("steady", TX.tr_later("Steady"), 0, 100, "%", 0, TX.tr_later("Blends each frame's matte with its neighbors' where the edge flickers")))
COMBINES = [("intersect", TX.tr_later("Intersect")), ("union", TX.tr_later("Union")), ("subtract", TX.tr_later("Subtract")), ("replace", TX.tr_later("Replace"))]
TRACK_KINDS = ("track.point", "track.plane")


def name_of(s):
    if s["kind"] == "key":
        title = KEY_TITLES.get(s.get('keyer'))
        return f"{TX.tr(title) if title else TX.tr('Key')} {s['id']}"
    title = TITLES.get(s['kind'])
    return f"{TX.tr(title) if title else s['kind'].title()} {s['id']}"


def key_summary(s):
    """A key's settings in a line, for the Inspector."""
    k = s.get("keyer", "chroma")
    parts = []
    if k == "chroma":
        c = s.get("colour") or [0, 0, 0]
        parts.append(TX.tr("green screen") if c[1] >= max(c[0], c[2]) else TX.tr("blue screen") if c[2] >= c[0] else TX.tr("a color"))
    if k != "luma":
        parts.append(TX.tr("tolerance {percent}%", percent=round(s.get('tolerance', 0) * 100)))
    parts.append(TX.tr("softness {percent}%", percent=round(s.get('softness', 0) * 100)))
    if s.get("grow"):
        parts.append(TX.tr("grown {amount} px", amount=f"{abs(s['grow']):g}") if s['grow'] > 0 else TX.tr("shrunk {amount} px", amount=f"{abs(s['grow']):g}"))
    if s.get("blur"):
        parts.append(TX.tr("blur {amount} px", amount=f"{s['blur']:g}"))
    if k == "difference":
        parts.append(TX.tr("clean plate at frame {frame}", frame=s['plate_frame']) if s.get("plate_frame", -1) >= 0 else TX.tr("no clean plate yet"))
    return ", ".join(parts).capitalize() + "."


class SourceRow(QtWidgets.QWidget):
    """One source of the stack: click to choose it."""

    def __init__(self, stack, s, window):
        super().__init__()
        self.stack, self.id = stack, s["id"]
        ctx = stack.ctx
        self.setFixedHeight(int(ctx.theme.size("row_h")) + 4)
        self.setAutoFillBackground(True)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(int(ctx.theme.size("space_2")), 0, 0, 0)
        lay.setSpacing(int(ctx.theme.size("space_2")))
        name = QtWidgets.QLabel(name_of(s))
        name.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        lay.addWidget(name, 1)
        if window:
            # The Color panel's window: it grades only, it cuts nothing.
            tag = CT.dim(QtWidgets.QLabel(TX.tr("color window")))
            tag.setToolTip(TX.tr("The Color panel keeps its correction inside this shape; it no longer cuts the picture"))
            lay.addWidget(tag)
            return
        self.combine = QtWidgets.QComboBox()
        H.tag(self.combine, "panel/inspector")
        self.combine.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        for k, t in COMBINES:
            self.combine.addItem(TX.tr(t), k)
        self.combine.setCurrentIndex(max(0, self.combine.findData(s.get("combine", "intersect"))))
        self.combine.setToolTip(TX.tr("How it meets the sources above it: kept where both keep, where either keeps, above less this, or this alone"))
        self.combine.activated.connect(lambda i: stack.set(self.id, {"combine": self.combine.itemData(i)}, TX.tr("Mask combine")))
        lay.addWidget(self.combine)
        self.invert = CT.Toggle(ctx, TX.tr("Invert"), checked=bool(s.get("invert")), on_change=lambda on: stack.set(self.id, {"invert": on}, TX.tr("Invert mask") if on else TX.tr("Mask not inverted")))
        lay.addWidget(self.invert)
        self.opacity = CT.NumberField(ctx, round(s.get("opacity", 1.0) * 100, 1), 0, 100, 0, "%", on_change=lambda v, final: stack.drag(self.id, {"opacity": round(v / 100, 4)}, TX.tr("Mask opacity"), final), width=52)
        self.opacity.setToolTip(TX.tr("How much of the way it takes the stack"))
        lay.addWidget(self.opacity)

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.stack.owner.clicked_last = "mask"  # what Delete in the Inspector takes off
            self.stack.choose(self.id)
        super().mousePressEvent(e)

    def set_on(self, on):
        CT.fill(self, self.stack.ctx.theme, "highlight" if on else "base")


class MaskStack(QtWidgets.QWidget):
    """The Inspector's item's matte stack and its chosen source's settings."""

    def __init__(self, owner, key_controls):
        super().__init__()
        self.owner, self.ctx = owner, owner.ctx
        self.KeyControls = key_controls
        self.keys = []  # the chosen source's settings' keyframe controls (the Inspector shows their state)
        self.keys_for = None
        self.item = 0
        self.chosen = 0
        self.matte = None
        self.window = 0  # the source the Color panel's window is (grades only)
        self.open = False  # a drag's preview
        self.filling = False
        self.tracks_cache = (None, [])
        t = self.ctx.theme
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(t.size("space_1")))
        top = QtWidgets.QHBoxLayout()
        self.note = CT.dim(QtWidgets.QLabel())
        self.note.setWordWrap(True)
        top.addWidget(self.note, 1)
        self.add_b = CT.Button(self.ctx, "Add ▾", on_click=self.add_menu, key=False)
        H.tag(self.add_b, "inspector.add_mask_ellipse")
        top.addWidget(self.add_b)
        lay.addLayout(top)
        self.rows_box = QtWidgets.QVBoxLayout()
        self.rows_box.setSpacing(0)
        lay.addLayout(self.rows_box)
        self.rows = {}
        self.settings = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(self.settings)
        sl.setContentsMargins(0, int(t.size("space_2")), 0, 0)
        sl.setSpacing(0)
        self.title = CT.heading(QtWidgets.QLabel(), t)
        sl.addWidget(self.title)
        self.params = {}
        for key, name, lo, hi, unit, dec in (("cx", TX.tr_later("Center X"), -100, 200, "%", 1), ("cy", TX.tr_later("Center Y"), -100, 200, "%", 1),
                                             ("w", TX.tr_later("Width"), 0, 200, "%", 1), ("h", TX.tr_later("Height"), 0, 200, "%", 1), ("rotation", TX.tr_later("Rotation"), -180, 180, "°", 1),
                                             ("roundness", TX.tr_later("Corners"), 0, 500, "px", 1), ("inner", TX.tr_later("Feather inside"), 0, 200, "px", 1),
                                             ("outer", TX.tr_later("Feather outside"), 0, 200, "px", 1)):
            holder = QtWidgets.QWidget()
            hl = QtWidgets.QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(0)
            row = CT.ParamRow(self.ctx, TX.tr(name), lo, hi, 0, unit=unit, decimals=dec, on_change=lambda v, final, k=key: self.param(k, v, final))
            row.english = name  # for the undo step's name
            hl.addWidget(row, 1)
            row.key_slot = QtWidgets.QHBoxLayout()
            hl.addLayout(row.key_slot)
            row.holder = holder
            self.params[key] = row
            sl.addWidget(holder)
        self.shape_row = QtWidgets.QWidget()
        srl = QtWidgets.QHBoxLayout(self.shape_row)
        srl.setContentsMargins(0, 0, 0, 0)
        sn = CT.dim(QtWidgets.QLabel(TX.tr("Shape")))
        sn.setMinimumWidth(96)
        srl.addWidget(sn)
        self.shape_note = CT.dim(QtWidgets.QLabel())
        srl.addWidget(self.shape_note, 1)
        self.shape_slot = QtWidgets.QHBoxLayout()
        srl.addLayout(self.shape_slot)
        sl.addWidget(self.shape_row)
        fr = QtWidgets.QHBoxLayout()
        fl = self.follows_label = CT.dim(QtWidgets.QLabel(TX.tr("Follows")))
        fl.setMinimumWidth(96)
        fr.addWidget(fl)
        self.follows = QtWidgets.QComboBox()
        H.tag(self.follows, "panel/inspector")
        self.follows.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.follows.setToolTip(TX.tr("Ride a point or plane tracked in the Tracking panel: it moves with it from the frame it is drawn on; its keyframes ride on top"))
        self.follows.activated.connect(self.chose_follows)
        fr.addWidget(self.follows, 1)
        sl.addLayout(fr)
        self.auto_box = self.make_auto()
        sl.addWidget(self.auto_box)
        self.key_box = QtWidgets.QWidget()
        kl = QtWidgets.QVBoxLayout(self.key_box)
        kl.setContentsMargins(0, 0, 0, 0)
        self.key_note = CT.dim(QtWidgets.QLabel())
        self.key_note.setWordWrap(True)
        kl.addWidget(self.key_note)
        kr = QtWidgets.QHBoxLayout()
        kr.addWidget(CT.Button(self.ctx, TX.tr("Open in the Keyer"), command="keyer.window", key=False))
        kr.addStretch(1)
        kl.addLayout(kr)
        sl.addWidget(self.key_box)
        br = QtWidgets.QHBoxLayout()
        br.addStretch(1)
        self.edit_b = CT.Button(self.ctx, TX.tr("Show on the monitor"), kind="ghost", on_click=lambda: self.choose(self.chosen), key=False)
        self.remove_b = CT.Button(self.ctx, TX.tr("Remove"), kind="ghost", on_click=self.remove, key=False)
        H.tag(self.remove_b, "inspector.remove_mask_source")
        br.addWidget(self.edit_b)
        br.addWidget(self.remove_b)
        sl.addLayout(br)
        lay.addWidget(self.settings)

    def make_auto(self):
        """An automatic mask's own settings (shown in place of a shape's)."""
        ctx, t = self.ctx, self.ctx.theme
        box = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(int(t.size("space_1")))
        self.ai_banner = CT.Banner(ctx, TX.tr("Automatic masks are off"), TX.tr("Automatic masks are off. Frozen ones still play."), tone="warn",
                                   buttons=[(TX.tr("Project settings…"), "project.ai_policy", "secondary", False)])
        self.ai_banner.text.setWordWrap(True)
        bl.addWidget(self.ai_banner)

        def row(name):
            r = QtWidgets.QHBoxLayout()
            lab = CT.dim(QtWidgets.QLabel(name))
            lab.setMinimumWidth(96)
            r.addWidget(lab)
            bl.addLayout(r)
            return r
        r = row(TX.tr("Propagated"))
        self.auto_bar = CT.SpanBar(ctx)
        r.addWidget(self.auto_bar, 1)
        self.auto_done = CT.dim(QtWidgets.QLabel())
        r.addWidget(self.auto_done)
        r = row(TX.tr("Clicks"))
        self.auto_clicks = QtWidgets.QLabel()
        self.auto_clicks.setWordWrap(True)
        r.addWidget(self.auto_clicks, 1)
        self.clear_b = CT.Button(ctx, TX.tr("Clear"), kind="ghost", command="inspector.clear_mask_clicks", key=False)
        r.addWidget(self.clear_b)
        self.refine = {}
        for key, name, lo, hi, unit, dec, tip in REFINE:
            pr = CT.ParamRow(ctx, TX.tr(name), lo, hi, 1.0 if key == "gamma" else 0.0, unit=unit, decimals=dec, on_change=lambda v, final, k=key: self.refine_changed(k, v, final))
            pr.setToolTip(TX.tr(tip))
            self.refine[key] = pr
            bl.addWidget(pr)
        r = QtWidgets.QHBoxLayout()
        self.freeze_b = CT.Button(ctx, TX.tr("Freeze to a matte"), command="inspector.freeze_mask", key=False)
        r.addWidget(self.freeze_b)
        self.freeze_note = CT.dim(QtWidgets.QLabel(TX.tr("plays without the model")))
        r.addWidget(self.freeze_note, 1)
        bl.addLayout(r)
        self.frozen_note = CT.dim(QtWidgets.QLabel())
        self.frozen_note.setWordWrap(True)
        bl.addWidget(self.frozen_note)
        self.freezing = False
        return box

    def show_auto(self, s):
        """An automatic (or frozen) mask's own: how far it has got, its clicks, its refinement."""
        a = s.get("auto") or {}
        frozen = s["kind"] == "media"
        ai = bool((self.matte or {}).get("ai", True))
        self.ai_banner.setVisible(not ai)
        done = int(a.get("frames_done", 0))
        span = self.item_span()
        total = (span[1] - span[0] + 1) if span else max(done, 1)
        inside = sum(max(0, min(b, span[1]) - max(f, span[0]) + 1) for f, b in a.get("done") or []) if span else done
        self.auto_bar.set(span or (0, max(done - 1, 0)), a.get("done") or [])
        going = bool(a.get("pass"))
        self.auto_done.setText(f"{inside} of {total}" + (" · going" if going else ""))
        frames = [q["frame"] for q in a.get("prompts") or []]
        if frozen:
            self.auto_clicks.setText("")
        elif not frames:
            self.auto_clicks.setText(TX.tr("none yet: click the object on the record monitor"))
        else:
            words = ", ".join(str(f) for f in frames[:-1]) + (" and " if len(frames) > 1 else "") + str(frames[-1])
            self.auto_clicks.setText(("frame " if len(frames) == 1 else "frames ") + words)
        self.clear_b.setEnabled(bool(frames) and not frozen)
        for k, pr in self.refine.items():
            pr.setVisible(not frozen)
            if not frozen:
                pr.set_value(a.get(k, 1.0 if k == "gamma" else 0.0))
                pr.setEnabled(ai)
        if a.get("freezing"):
            self.freezing = True
        elif self.freezing:
            self.freezing = False
        self.freeze_b.setVisible(not frozen)
        self.freeze_note.setVisible(not frozen)
        self.freeze_b.setEnabled(done > 0 and not going and not self.freezing)
        self.freeze_b.setText(TX.tr("Freezing…") if self.freezing else TX.tr("Freeze to a matte"))
        self.frozen_note.setVisible(frozen)
        if frozen:
            self.frozen_note.setText(TX.tr("{count} frames in a matte file in the library's mattes folder: it plays without the model, and with the AI setting None. Undo to make it automatic again.", count=done))
        for w in (self.auto_bar, self.auto_done):
            w.setVisible(not frozen)
        if self.freezing or going:
            QtCore.QTimer.singleShot(500, self.owner.follow_timer.start)

    def item_span(self):
        """The clip file's frames the item plays, (first, last), from the record monitor."""
        from editbrain_shell import tracking_monitor as TR
        try:
            sh = TR.shot(self.ctx.engine, "record")
        except Exception:  # noqa: BLE001
            return None
        if not sh or sh.get("item") != self.item:
            return getattr(self, "_span", None) if getattr(self, "_span_item", None) == self.item else None
        self._span, self._span_item = (sh["first"], sh["last"]), self.item
        return self._span

    def refine_changed(self, key, v, final):
        s = self.source()
        if s is None or s["kind"] != "auto":
            return
        names = {"grow": TX.tr("Grow or shrink"), "soften": TX.tr("Soften"), "gamma": TX.tr("Gamma"), "steady": TX.tr("Steady")}
        self.drag(s["id"], {key: round(v, 3)}, TX.tr("Automatic mask: {setting}", setting=names[key].lower()), final)

    # What it shows.

    def show_item(self, items):
        """The stack of the Inspector's item (one only), as it is now."""
        self.item = items[0] if len(items) == 1 else 0
        self.matte = None
        if self.item:
            try:
                self.matte = self.ctx.engine.matte(self.item)
                self.window = int(((self.ctx.engine.correction(self.item) or {}).get("correction") or {}).get("inside") or 0)
            except Exception:  # noqa: BLE001  (a sound item, a title: no stack)
                self.matte = None
        sources = (self.matte or {}).get("sources") or []
        self.add_b.setEnabled(self.matte is not None and len(sources) < (self.matte or {}).get("most", 8))
        if self.matte is None:
            self.note.setText(TX.tr("Choose one picture item to see its mask.") if len(items) != 1 else TX.tr("This item has no mask."))
        elif not sources:
            self.note.setText(TX.tr("No mask: Add ▾ a shape, or draw one with the pen."))
        else:
            self.note.setText(TX.tr("Click a row to show it on the record monitor with its tools."))
        ids = [s["id"] for s in sources]
        if self.chosen not in ids:
            self.chosen = ids[0] if ids else 0
        # The rows made again when the sources change (their ids, kinds or the window).
        sig = [(s["id"], s["kind"], s["id"] == self.window) for s in sources]
        if sig != getattr(self, "_sig", None):
            self._sig = sig
            while self.rows_box.count():
                w = self.rows_box.takeAt(0).widget()
                if w is not None:
                    # Off the stack at once (a deleteLater alone waits for an event loop).
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            self.rows = {}
            for s in sources:
                r = SourceRow(self, s, s["id"] == self.window)
                self.rows[s["id"]] = r
                self.rows_box.addWidget(r)
        else:
            for s in sources:
                r = self.rows.get(s["id"])
                if r is not None and hasattr(r, "combine"):
                    r.combine.setCurrentIndex(max(0, r.combine.findData(s.get("combine"))))
                    r.invert.blockSignals(True)
                    r.invert.setChecked(bool(s.get("invert")))
                    r.invert.blockSignals(False)
                    r.opacity.set_value(round(s.get("opacity", 1.0) * 100, 1))
        for sid, r in self.rows.items():
            r.set_on(sid == self.chosen)
        self.show_settings()
        ms = getattr(self.ctx._shell, "mask_show", None)
        if ms is not None and (ms.item != self.item or (ms.source and ms.source not in ids)):
            ms.end()
        elif ms is not None:
            try:
                ms.refresh()
            except Exception:  # noqa: BLE001
                ms.end()

    def source(self, sid=None):
        sid = self.chosen if sid is None else sid
        return next((s for s in (self.matte or {}).get("sources") or [] if s["id"] == sid), None)

    def show_settings(self):
        s = self.source()
        self.settings.setVisible(s is not None)
        if s is None:
            return
        self.filling = True
        try:
            made = s["kind"] in ("auto", "media")
            keyed = s["kind"] == "key"
            shape = s["kind"] != "track" and not made and not keyed
            self.key_box.setVisible(keyed)
            if keyed:
                self.key_note.setText(key_summary(s))
            drawn = s["kind"] in ("spline", "polygon")
            self.auto_box.setVisible(made)
            if made:
                self.show_auto(s)
            self.title.setText(TX.tr("{name} · {count} POINTS", name=name_of(s).upper(), count=len(s.get('points') or [])) if drawn else name_of(s).upper())
            for k in self.params:
                self.params[k].holder.setVisible(shape and (k != "roundness" or s["kind"] == "rectangle"))
            self.shape_row.setVisible(drawn)
            self.make_keys(s)
            for k, plain, scaled in (("w", TX.tr_later("Width"), TX.tr_later("Scale X")), ("h", TX.tr_later("Height"), TX.tr_later("Scale Y"))):
                self.params[k].english = scaled if drawn else plain
                self.params[k].name.setText(TX.tr(self.params[k].english))
            if shape:
                self.params["cx"].set_value(s["centre"][0] * 100)
                self.params["cy"].set_value(s["centre"][1] * 100)
                self.params["w"].set_value(s["size"][0] * 100)
                self.params["h"].set_value(s["size"][1] * 100)
                self.params["rotation"].set_value(s.get("rotation", 0.0))
                self.params["roundness"].set_value(s.get("roundness", 0.0))
                self.params["inner"].set_value(s.get("feather_inner", 0.0))
                self.params["outer"].set_value(s.get("feather_outer", 0.0))
            self.follows.setVisible(shape)
            self.follows_label.setVisible(shape)
            self.follows.clear()
            self.follows.addItem(TX.tr("Nothing"), 0)
            for a in self.clip_tracks():
                self.follows.addItem(a.get("props", {}).get("editbrain.name") or TX.tr("Track {id}", id=a['id']), a["id"])
            self.follows.setCurrentIndex(max(0, self.follows.findData(s.get("follows", 0))))
        finally:
            self.filling = False

    # Keyframes: the Inspector's own controls, for "matte.<id>.<setting>".

    KEYED = {"cx": "centre", "w": "size", "rotation": "rotation", "roundness": "roundness", "inner": "feather_inner", "outer": "feather_outer"}

    def make_keys(self, s):
        """The chosen source's keyframe controls, made again when another is chosen."""
        if self.keys_for == (s["id"], s["kind"]):
            return
        self.keys_for = (s["id"], s["kind"])
        for kc in self.keys:
            kc.setParent(None)
            kc.deleteLater()
        self.keys = []
        for key, setting in self.KEYED.items():
            kc = self.KeyControls(self.owner, f"matte.{s['id']}.{setting}")
            self.params[key].key_slot.addWidget(kc)
            self.keys.append(kc)
        if s["kind"] in ("spline", "polygon"):
            kc = self.KeyControls(self.owner, f"matte.{s['id']}.points")
            self.shape_slot.addWidget(kc)
            self.keys.append(kc)
        n = len(s.get("points") or [])
        self.shape_note.setText(f"{n} points")
        self.owner.show_keys()

    def current(self, name):
        """A mask setting's value now, as stored (parts), for a keyframe of it."""
        _, n, setting = (name.split(".") + ["", ""])[:3]
        s = self.source(int(n)) if n.isdigit() else None
        if s is None:
            return [0.0]
        if setting == "points":
            return [x for p in s.get("points") or [] for x in (*p["at"], *p["in"], *p["out"], p.get("feather", 0.0))]
        v = {"centre": s.get("centre"), "size": s.get("size"), "rotation": s.get("rotation", 0.0), "roundness": s.get("roundness", 0.0),
             "feather_inner": s.get("feather_inner", 0.0), "feather_outer": s.get("feather_outer", 0.0), "opacity": s.get("opacity", 1.0)}.get(setting, 0.0)
        return list(v) if isinstance(v, list) else [v]

    def clip_tracks(self):
        """The point and plane tracks on the item's clip (the Tracking panel's)."""
        clip = (self.matte or {}).get("clip", 0)
        if not clip:
            return []
        if self.tracks_cache[0] != clip:
            try:
                anns = self.ctx.engine.project(annotations_of=[clip]).get("annotations") or []
            except Exception:  # noqa: BLE001
                anns = []
            self.tracks_cache = (clip, [a for a in anns if a.get("target") == clip and a.get("kind") in TRACK_KINDS])
        return self.tracks_cache[1]

    # Changing it.

    def choose(self, sid):
        """Source `sid` chosen: its settings shown, and it on the record monitor."""
        self.chosen = sid
        for k, r in self.rows.items():
            r.set_on(k == sid)
        self.show_settings()
        if self.item and sid:
            MS.show(self.ctx._shell, self.item, sid)

    def set(self, sid, fields, label):
        """A source's settings changed at once: one undo step."""
        if self.filling or not self.item:
            return
        try:
            self.ctx.engine.set_matte_source(self.item, sid, label=label, **fields)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"mask: {ex}")
        self.owner.follow_timer.start()

    def drag(self, sid, fields, label, final):
        """A setting dragged: tried as it goes (a preview), one undo step at the end."""
        if self.filling or not self.item:
            return
        e = self.ctx.engine
        try:
            if not final and not self.open:
                e.begin(label, preview=True)
                self.open = True
            e.set_matte_source(self.item, sid, label=label, **fields)
            if final and self.open:
                self.open = False
                e.commit()
        except Exception as ex:  # noqa: BLE001  (refused: said, the preview dropped)
            self.ctx.say(f"mask: {ex}")
            if self.open:
                self.open = False
                e.abort()
        if final:
            self.owner.follow_timer.start()

    def param(self, key, v, final):
        s = self.source()
        if s is None:
            return
        fields = {"cx": lambda: {"centre": [round(v / 100, 5), s["centre"][1]]}, "cy": lambda: {"centre": [s["centre"][0], round(v / 100, 5)]},
                  "w": lambda: {"size": [round(v / 100, 5), s["size"][1]]}, "h": lambda: {"size": [s["size"][0], round(v / 100, 5)]},
                  "rotation": lambda: {"rotation": round(v, 3)}, "roundness": lambda: {"roundness": round(v, 3)},
                  "inner": lambda: {"feather_inner": round(v, 3)}, "outer": lambda: {"feather_outer": round(v, 3)}}[key]()
        for k, x in fields.items():
            s[k] = x
        self.drag(s["id"], fields, TX.tr("Mask {setting}", setting=TX.tr(self.params[key].english).lower()), final)

    def chose_follows(self, i):
        if self.filling:
            return
        s = self.source()
        if s is None:
            return
        track = self.follows.itemData(i) or 0
        fields = {"follows": track}
        if track:
            # Where the shape sits as drawn: the file's frame the record monitor shows now.
            from editbrain_shell import tracking_monitor as TR
            shot = TR.shot(self.ctx.engine, "record")
            fields["follow_frame"] = shot["frame"] if shot and shot.get("clip") == (self.matte or {}).get("clip") else -1
        self.set(s["id"], fields, TX.tr("Mask follows") if track else TX.tr("Mask follows nothing"))

    def remove(self):
        if self.item and self.chosen:
            self.owner.ctx.run("inspector.remove_mask_source")

    def add_menu(self):
        m = M.Menu(self.ctx, "inspector.mask", TX.tr("Add a mask"))
        for k in ("rectangle", "ellipse"):
            m.command(f"inspector.add_mask_{k}")
        m.command("inspector.draw_mask", TX.tr("Spline (draw it with the pen)"))
        m.command("inspector.draw_polygon", TX.tr("Polygon (draw it with the pen)"))
        m.command("inspector.add_mask_track", TX.tr("Track matte"))
        m.command("inspector.add_mask_auto", TX.tr("Automatic mask (click the object)"))
        m.sep()
        m.command("keyer.add_chroma", TX.tr("Chroma key (opens the Keyer)"))
        m.command("keyer.add_luma", TX.tr("Luma key"))
        m.command("keyer.add_difference", TX.tr("Difference key"))
        m.exec(self.add_b.mapToGlobal(QtCore.QPoint(0, self.add_b.height())))
