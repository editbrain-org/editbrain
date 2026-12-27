"""The Keyer panel (docs/compositing-audio-spec.md, step 7):
the key of the item the Color panel would correct (keying.place), a source of its mask
stack. Chroma, Luma or Difference across the top with On; a chroma key's color (Pick, the
eyedropper on the record monitor); the pull (tolerance, softness; saturation, brightness
and clip as paired sliders); a difference key's clean plate (Use this frame) and what it
compares; the refinement (shrink/grow, blur, gamma); despill (on with a chroma key, its
amount, Average or Clamp); a garbage matte and a holdout; the matte view in the header.
Each setting has its keyframe controls, as the Inspector's do ("matte.<id>.<setting>").
A drag on a setting is tried as it goes and kept as one undo step."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import correction as C
from editbrain_shell import help as H
from editbrain_shell import keyframes as K
from editbrain_shell import keying as KY
from editbrain_shell import menus as M


class Swatch(QtWidgets.QWidget):
    """The key color, filled."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.rgb = None
        self.setFixedHeight(int(ctx.theme.size("control_h")))
        self.setMinimumWidth(int(ctx.theme.size("control_h")) * 2)

    def set_rgb(self, rgb):
        self.rgb = rgb
        self.update()

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(QtGui.QColor.fromRgbF(*self.rgb) if self.rgb else t.color("sunken"))
        p.drawRoundedRect(r, t.size("radius_s"), t.size("radius_s"))


@registry.panel("keyer", "Keyer")
class Keyer(registry.Panel):

    scrolls = True

    def build(self):
        # The Inspector's keyframe controls, from its kind as loaded (kinds load by file:
        # importing it again would register it twice).
        import sys
        self.KeyControls = sys.modules[registry.panels["inspector"].cls.__module__].KeyControls
        ctx, t = self.ctx, self.ctx.theme
        self.item = 0
        self.source = 0
        self.key = None
        self.view = "composite"
        self.filling = False
        self.open = False
        self.keys = []
        self.keys_for = None
        self.follow_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.follow_timer.timeout.connect(self.refresh)
        self.chosen_was = None
        self.frame_was = None
        self.chosen_watch = QtCore.QTimer(interval=300)
        self.chosen_watch.timeout.connect(self.watch_chosen)
        self.chosen_watch.start()

        w = QtWidgets.QWidget()
        H.tag(w, "panel/keyer")
        lay = QtWidgets.QVBoxLayout(w)
        sp = int(t.size("space_2"))
        lay.setContentsMargins(sp, sp, sp, sp)
        lay.setSpacing(int(t.size("space_1")))
        self.form = w
        top = QtWidgets.QHBoxLayout()
        self.title = CT.strong(QtWidgets.QLabel())
        top.addWidget(self.title, 1)
        lay.addLayout(top)
        # No key yet: say so, and the three to add.
        self.none = QtWidgets.QWidget()
        nl = QtWidgets.QVBoxLayout(self.none)
        nl.setContentsMargins(0, 0, 0, 0)
        self.none_note = CT.dim(QtWidgets.QLabel())
        self.none_note.setWordWrap(True)
        nl.addWidget(self.none_note)
        nb = QtWidgets.QHBoxLayout()
        add = {"chroma": TX.tr("Add a chroma key"), "luma": TX.tr("Add a luma key"), "difference": TX.tr("Add a difference key")}
        for k, _title in KY.KEYERS:
            nb.addWidget(CT.Button(ctx, add[k], command=f"keyer.add_{k}", key=False))
        nb.addStretch(1)
        nl.addLayout(nb)
        lay.addWidget(self.none)
        # The key.
        self.body = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(int(t.size("space_1")))
        row = QtWidgets.QHBoxLayout()
        self.keyer_seg = CT.Segmented(ctx, KY.KEYERS, "chroma", on_change=lambda k: self.ctx.run(f"keyer.keyer_{k}"))
        self.keyer_seg.setToolTip(TX.tr("What it keys by: a color (green or blue screen), brightness, or the difference from a clean plate"))
        row.addWidget(self.keyer_seg)
        row.addStretch(1)
        self.on_t = CT.Toggle(ctx, "On", on_change=lambda on: self.ctx.run("keyer.toggle", on=on))
        self.on_t.setToolTip(TX.tr("The key on, or off (it takes no part in the mask)"))
        row.addWidget(self.on_t)
        bl.addLayout(row)

        def section(name):
            s = CT.heading(QtWidgets.QLabel(name), t)
            bl.addWidget(s)
            return s

        def keyed(widget, setting):
            """`widget` with the setting's keyframe controls at its right (made per key)."""
            holder = QtWidgets.QWidget()
            hl = QtWidgets.QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(0)
            hl.addWidget(widget, 1)
            slot = QtWidgets.QHBoxLayout()
            hl.addLayout(slot)
            holder.slot, holder.setting = slot, setting
            bl.addWidget(holder)
            return holder

        # The key color.
        self.colour_head = section(TX.tr("KEY COLOR"))
        cw = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(cw)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(int(t.size("space_2")))
        self.pick_b = CT.Button(ctx, TX.tr("Pick"), command="keyer.pick", key=False)
        self.pick_b.setToolTip(TX.tr("Click the screen on the record monitor, or drag a box over it: its average becomes the key color"))
        cl.addWidget(self.pick_b)
        self.swatch = Swatch(ctx)
        cl.addWidget(self.swatch)
        self.rgb = CT.dim(QtWidgets.QLabel())
        cl.addWidget(self.rgb, 1)
        self.colour_row = keyed(cw, "colour")
        # The pull.
        section("PULL")
        self.rows = {}
        self.tolerance = CT.ParamRow(ctx, TX.tr("Tolerance"), 0, 100, 30, unit="%", decimals=0, on_change=lambda v, f: self.drag({"tolerance": round(v / 100, 4)}, TX.tr("Key tolerance"), f))
        self.tolerance.setToolTip(TX.tr("How far from the key color a pixel can be and still go, as a share of the key color's strength"))
        self.rows["tolerance"] = keyed(self.tolerance, "tolerance")
        self.softness = CT.ParamRow(ctx, TX.tr("Softness"), 0, 100, 30, unit="%", decimals=0, on_change=lambda v, f: self.drag({"softness": round(v / 100, 4)}, TX.tr("Key softness"), f))
        self.softness.setToolTip(TX.tr("How wide the edge between gone and kept is"))
        self.rows["softness"] = keyed(self.softness, "softness")
        self.ranges = {}
        for key, name, lo, hi, tip in (("saturation", TX.tr("Saturation"), 0, 200, TX.tr("Only pixels this saturated (as a share of the key color's) can go")),
                                       ("brightness", TX.tr("Brightness"), 0, 100, TX.tr("Only pixels this bright can go; a luma key keeps this band")),
                                       ("clip", TX.tr("Clip"), 0, 100, TX.tr("The matte's black and white points: grays below black go, above white stay"))):
            rw = QtWidgets.QWidget()
            rw.setFixedHeight(int(t.size("row_h")) + 2)  # as a ParamRow
            rl = QtWidgets.QHBoxLayout(rw)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(int(t.size("space_3")))
            lab = CT.dim(QtWidgets.QLabel(name))
            lab.setMinimumWidth(96)
            rl.addWidget(lab)
            rs = CT.RangeSlider(ctx, lo, hi, (lo, hi), default=(lo, hi) if key != "saturation" else (0, 1000), decimals=0,
                                on_change=lambda v, f, k=key: self.drag({k: [round(v[0] / 100, 4), round(v[1] / 100, 4)]}, TX.tr("Key {what}", what=k), f))
            rs.setToolTip(tip)
            rl.addWidget(rs, 1)
            nums = CT.dim(QtWidgets.QLabel())
            nums.setMinimumWidth(56)
            nums.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            rl.addWidget(nums)
            self.ranges[key] = (rs, nums, keyed(rw, key))
        # A difference key's clean plate.
        self.plate_head = section(TX.tr("CLEAN PLATE"))
        pw = QtWidgets.QWidget()
        pl = QtWidgets.QHBoxLayout(pw)
        pl.setContentsMargins(0, 0, 0, 0)
        self.plate_note = QtWidgets.QLabel()
        pl.addWidget(self.plate_note, 1)
        pl.addWidget(CT.Button(ctx, TX.tr("Use this frame"), command="keyer.use_this_frame", key=False))
        bl.addWidget(pw)
        self.plate_row = pw
        cr = QtWidgets.QHBoxLayout()
        self.compare_lab = CT.dim(QtWidgets.QLabel(TX.tr("Compare")))
        self.compare_lab.setMinimumWidth(96)
        cr.addWidget(self.compare_lab)
        self.compare = CT.Segmented(ctx, [("colour", TX.tr("Color")), ("brightness", TX.tr("Brightness"))], "colour", on_change=lambda k: self.set({"compare": k}, TX.tr("Key compares {what}", what=k)))
        cr.addWidget(self.compare)
        cr.addStretch(1)
        bl.addLayout(cr)
        # The refinement.
        section("REFINE")
        self.grow = CT.ParamRow(ctx, TX.tr("Shrink/grow"), -20, 20, 0, unit="px", decimals=1, on_change=lambda v, f: self.drag({"grow": round(v, 3)}, TX.tr("Key shrink/grow"), f))
        self.rows["grow"] = keyed(self.grow, "grow")
        self.blur = CT.ParamRow(ctx, TX.tr("Blur"), 0, 20, 0, unit="px", decimals=1, on_change=lambda v, f: self.drag({"blur": round(v, 3)}, TX.tr("Key blur"), f))
        self.rows["blur"] = keyed(self.blur, "blur")
        self.gamma = CT.ParamRow(ctx, TX.tr("Gamma"), 0.1, 3, 1.0, unit="", decimals=2, on_change=lambda v, f: self.drag({"gamma": round(v, 3)}, TX.tr("Key gamma"), f))
        self.rows["gamma"] = keyed(self.gamma, "gamma")
        # Spill.
        self.spill_head = section("SPILL")
        sr = QtWidgets.QHBoxLayout()
        self.despill_t = CT.Toggle(ctx, TX.tr("Despill"), on_change=lambda on: self.ctx.run("keyer.despill", on=on))
        self.despill_t.setToolTip(TX.tr("The screen's color taken out of the picture's edges and spill (an effect of the item's)"))
        sr.addWidget(self.despill_t)
        self.method = CT.Segmented(ctx, [(0, TX.tr("Average")), (1, TX.tr("Clamp"))], 0, on_change=lambda k: KY.set_despill(self.ctx, TX.tr("Despill method"), method=k))
        self.method.setToolTip(TX.tr("Hold the screen's channel down to the average of the other two, or to the larger of them (gentler)"))
        sr.addWidget(self.method)
        sr.addStretch(1)
        bl.addLayout(sr)
        self.spill_row = sr
        self.amount = CT.ParamRow(ctx, TX.tr("Amount"), 0, 100, 100, unit="%", decimals=0, on_change=lambda v, f: f and KY.set_despill(self.ctx, TX.tr("Despill amount"), amount=round(v / 100, 3)))
        bl.addWidget(self.amount)
        # Around the key.
        section(TX.tr("AROUND THE KEY"))
        ar = QtWidgets.QHBoxLayout()
        ar.addWidget(CT.Button(ctx, TX.tr("Add a garbage matte"), command="keyer.add_garbage", key=False))
        ar.addWidget(CT.Button(ctx, TX.tr("Add a holdout"), command="keyer.add_holdout", key=False))
        ar.addStretch(1)
        bl.addLayout(ar)
        note = CT.dim(QtWidgets.QLabel(TX.tr("A garbage matte keeps the key to inside a rectangle; a holdout is an ellipse kept whatever the key says. "
                                       "Both open the mask tools on the record monitor to place them.")))
        note.setWordWrap(True)
        bl.addWidget(note)
        lay.addWidget(self.body)
        self.foot = CT.dim(QtWidgets.QLabel())
        self.foot.setWordWrap(True)
        lay.addWidget(self.foot)
        lay.addStretch(1)
        self.refresh()
        return w

    def header(self):
        self.view_seg = CT.Segmented(self.ctx, KY.VIEWS, self.view, on_change=lambda k: self.ctx.run(f"keyer.view_{k}"))
        self.view_seg.setToolTip(TX.tr("The picture, its matte in black and white, or its matte over it (what it takes away red): on the monitor only"))
        return self.view_seg

    def more_menu(self, at):
        m = M.Menu(self.ctx, "keyer", TX.tr("Keyer"), help="panel/keyer", parent=self.ctx._host)
        for k, title in KY.KEYERS:
            m.command(f"keyer.add_{k}", {"chroma": TX.tr("Add a chroma key"), "luma": TX.tr("Add a luma key"), "difference": TX.tr("Add a difference key")}[k])
        m.sep()
        m.command("keyer.toggle")
        m.command("keyer.pick")
        m.command("keyer.use_this_frame")
        m.command("keyer.despill")
        m.sep()
        m.command("keyer.add_garbage")
        m.command("keyer.add_holdout")
        m.exec(at)
        return True

    # What it shows.

    def watch_chosen(self):
        tl = C.timeline_panel(self.ctx._shell)
        chosen = frozenset(tl.selected) if tl is not None else None
        if chosen != self.chosen_was:
            self.chosen_was = chosen
            self.follow_timer.start()

    def on_event(self, event):
        if event.HasField("transport"):
            tr = event.transport
            if tr.monitor != 1:
                return
            moving = tr.session_open and tr.motion_num != 0
            frame = (tr.sequence if tr.session_open else 0, tr.frame)
            if not moving and frame != self.frame_was:
                self.frame_was = frame
                self.follow_timer.start()
        elif event.HasField("project") and not self.open:
            self.follow_timer.start()

    def refresh(self):
        if self.open:
            return
        pl = KY.place(self.ctx._shell)
        self.item = pl["item"] if pl else 0
        self.key, sources = KY.the_key(self.ctx.engine, self.item, self.source) if self.item else (None, [])
        # The Inspector's chosen key, if it is one.
        from editbrain_shell import masking as MS  # noqa: F401
        if self.key is not None:
            self.source = self.key["id"]
        self.place = pl
        self.show_key()

    def show_key(self):
        k = self.key
        self.filling = True
        try:
            self.none.setVisible(k is None)
            self.body.setVisible(k is not None)
            if self.place is None:
                self.title.setText(TX.tr("Nothing to key"))
                self.none_note.setText(TX.tr("Park the record monitor on a picture in the sequence, or choose one in the timeline."))
                self.none.setVisible(True)
                for b in self.none.findChildren(CT.Button):
                    b.setEnabled(False)
                self.foot.setText("")
                return
            for b in self.none.findChildren(CT.Button):
                b.setEnabled(True)
            name = self.place.get("name", "")
            if k is None:
                self.title.setText(name)
                self.none_note.setText(TX.tr("This item has no key. A chroma key takes a green or blue screen away; a luma key keeps a band of brightness; "
                                       "a difference key keeps what differs from a clean plate."))
                self.foot.setText("")
                return
            kind = k.get("keyer", "chroma")
            self.title.setText(f"{name} · {TX.tr(KY.TITLES[kind])} {k['id']}")
            self.keyer_seg.set_value(kind)
            self.on_t.blockSignals(True)
            self.on_t.setChecked(k.get("opacity", 1.0) > 0)
            self.on_t.blockSignals(False)
            chroma, diff, luma = kind == "chroma", kind == "difference", kind == "luma"
            for w in (self.colour_head, self.colour_row, self.spill_head, self.amount):
                w.setVisible(chroma)
            for w in (self.despill_t, self.method):
                w.setVisible(chroma)
            c = k.get("colour") or [0, 0, 0]
            self.swatch.set_rgb(c)
            self.rgb.setText(f"R {round(c[0] * 255)}  G {round(c[1] * 255)}  B {round(c[2] * 255)}")
            self.rows["tolerance"].setVisible(not luma)
            self.tolerance.set_value(k.get("tolerance", 0.3) * 100)
            self.softness.set_value(k.get("softness", 0.3) * 100)
            for key, (rs, nums, holder) in self.ranges.items():
                holder.setVisible(key == "clip" or (key == "saturation" and chroma) or (key == "brightness" and not diff))
                v = k.get(key) or [0, 1]
                rs.set_values(v[0] * 100, v[1] * 100)
                nums.setText(f"{round(v[0] * 100)}–{round(v[1] * 100)}")
            for w in (self.plate_head, self.plate_row, self.compare, self.compare_lab):
                w.setVisible(diff)
            pf = k.get("plate_frame", -1)
            self.plate_note.setText(TX.tr("Frame {frame}", frame=pf) if pf is not None and pf >= 0 else TX.tr("No clean plate yet"))
            self.compare.set_value(k.get("compare", "colour"))
            self.grow.set_value(k.get("grow", 0.0))
            self.blur.set_value(k.get("blur", 0.0))
            self.gamma.set_value(k.get("gamma", 1.0))
            fx = []
            try:
                fx = self.ctx.engine.compositing(self.item)["compositing"].get("effects") or []
            except Exception:  # noqa: BLE001
                pass
            d = next((x for x in fx if x.get("effect") == "despill"), None)
            self.despill_t.blockSignals(True)
            self.despill_t.setChecked(bool(d and d.get("on", True)))
            self.despill_t.blockSignals(False)
            self.method.set_value(int(d.get("method", 0)) if d else 0)
            self.amount.set_value((d.get("amount", 1.0) if d else 1.0) * 100)
            self.amount.setEnabled(bool(d and d.get("on", True)))
            self.method.setEnabled(bool(d and d.get("on", True)))
            self.foot.setText({"chroma": TX.tr("Tolerance is how far from the key color a pixel can be and still go, as a share of the key color's own strength: "
                                               "soft edges, hair and motion blur stay in between."),
                               "luma": TX.tr("A luma key keeps the band of brightness between the two Brightness points, its edges as soft as Softness."),
                               "difference": TX.tr("A difference key keeps what has changed from the clean plate: the camera must not move between them. "
                                                   "Use this frame takes the record monitor's frame of this item; take it again if its correction changes.")}[kind])
            self.make_keys(k)
            self.show_keys()
            self.show_picking()
        finally:
            self.filling = False

    def show_picking(self):
        p = getattr(self.ctx._shell, "key_pick", None)
        self.pick_b.setText("Picking… (Esc)" if p is not None else TX.tr("Pick"))

    def show_view(self):
        if getattr(self, "view_seg", None) is not None:
            self.view_seg.set_value(self.view)

    # Keyframes: the Inspector's controls, for "matte.<id>.<setting>".

    def make_keys(self, k):
        if self.keys_for == (k["id"], k.get("keyer")):
            return
        self.keys_for = (k["id"], k.get("keyer"))
        for kc in self.keys:
            kc.setParent(None)
            kc.deleteLater()
        self.keys = []
        holders = [self.colour_row] + list(self.rows.values()) + [h for (_, _, h) in self.ranges.values()]
        for h in holders:
            kc = self.KeyControls(self, f"matte.{k['id']}.{h.setting}")
            h.slot.addWidget(kc)
            self.keys.append(kc)

    def items(self):
        return [self.item] if self.item else []

    def keyed_item(self):
        tl = C.timeline_panel(self.ctx._shell)
        if tl is None or not self.item:
            return None
        hit = next(((t, it) for t in tl.tracks for it in t["items"] if it["id"] == self.item), None)
        if hit is None:
            return None
        return hit[0], hit[1], tl.playhead_flicks()

    def current(self, name):
        """A key setting's value now, as stored (parts), for a keyframe of it."""
        setting = name.split(".", 2)[-1]
        k = self.key or {}
        v = k.get(setting, 0.0)
        return list(v) if isinstance(v, list) else [v]

    def toggle_key(self, name):
        kd = self.keyed_item()
        if kd is None:
            return
        _, it, at = kd
        if not K.covers(it, at):
            self.ctx.tip(TX.tr("Put the playhead on the item to key it"), self.form)
            return
        src = K.source_time(it, at)
        e = self.ctx.engine
        try:
            if K.key_index(K.of(it.get("props")).get(name, []), src) is not None:
                e.delete_keys([(it["id"], name, [src])], label=TX.tr("Remove {setting} keyframe", setting=K.label(name)))
            else:
                e.set_key(it["id"], name, at, value=self.current(name), sequence_time=True, label=TX.tr("Add {setting} keyframe", setting=K.label(name)))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("keyer: {problem}", problem=ex))
        self.follow_timer.start()

    def go_key(self, name, way):
        kd = self.keyed_item()
        if kd is None:
            return
        _, it, at = kd
        ks = K.of(it.get("props")).get(name, [])
        src = K.source_time(it, at)
        to = K.previous_before(ks, src) if way < 0 else K.next_after(ks, src)
        tl = C.timeline_panel(self.ctx._shell)
        if to is not None and tl is not None:
            tl.seek_to(K.timeline_time(it, to))

    def solo_setting(self, name, on):
        kd = self.keyed_item()
        tl = C.timeline_panel(self.ctx._shell)
        if kd is None or tl is None:
            return
        tl.solo_keys(track=kd[0]["id"], setting=name if on else "")
        self.show_keys()

    def show_keys(self):
        kd = self.keyed_item()
        tl = C.timeline_panel(self.ctx._shell)
        for kc in self.keys:
            if kd is None or tl is None:
                kc.show_state(False, False, False, False, False, False)
                continue
            track, it, at = kd
            ks = K.of(it.get("props")).get(kc.name, [])
            src = K.source_time(it, at)
            covers = K.covers(it, at)
            kc.show_state(tl.key_solo.get(str(track["id"])) == kc.name, covers, bool(ks), covers and K.key_index(ks, src) is not None,
                          K.previous_before(ks, src) is not None, K.next_after(ks, src) is not None)

    # Changing it.

    def set(self, fields, label):
        if self.filling or self.key is None:
            return
        try:
            self.ctx.engine.set_matte_source(self.item, self.key["id"], label=label, **fields)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(TX.tr("keyer: {problem}", problem=ex))
        self.follow_timer.start()

    def drag(self, fields, label, final):
        """A setting dragged: tried as it goes (a preview), one undo step at the end."""
        if self.filling or self.key is None:
            return
        e = self.ctx.engine
        try:
            if not final and not self.open:
                e.begin(label, preview=True)
                self.open = True
            e.set_matte_source(self.item, self.key["id"], label=label, **fields)
            self.key.update(fields)
            if final and self.open:
                self.open = False
                e.commit()
        except Exception as ex:  # noqa: BLE001  (refused: said, the preview dropped)
            self.ctx.say(TX.tr("keyer: {problem}", problem=ex))
            if self.open:
                self.open = False
                e.abort()
        if final:
            self.follow_timer.start()
            KY.follow(self.ctx._shell)

    def close(self):
        self.chosen_watch.stop()
        p = getattr(self.ctx._shell, "key_pick", None)
        if p is not None:
            p.end()
