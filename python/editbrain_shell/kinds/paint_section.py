"""The Inspector's Paint section (docs/compositing-audio-spec.md, step 8): Paint on the monitor; the brush (size, hardness, opacity, spacing,
what pressure changes, the Color tool's color, kept on this machine); the item's strokes
in the order they are painted, each row its tool, its frames and an eye to hide it, those
in a group under it (a click chooses one, Ctrl-click several); the chosen stroke's frames
(this frame, from–to, the whole item, and Extend to here), what it follows, Remove; Group
makes the chosen strokes a group, which can be named, hidden and set to follow a tracker's
track (its strokes move with it from the frames they were painted on); Ungroup."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import painting as PT

TOOL_TITLES = dict(PT.TOOLS)
TRACK_KINDS = ("track.point", "track.plane")


class Row(QtWidgets.QWidget):
    """A stroke or a group in the list: click to choose (Ctrl adds)."""

    def __init__(self, section, kind, key, text, frames, hidden, indent):
        super().__init__()
        self.section, self.kind, self.key = section, kind, key
        ctx = section.ctx
        self.setFixedHeight(int(ctx.theme.size("row_h")) + 4)
        self.setAutoFillBackground(True)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(int(ctx.theme.size("space_2")) + (int(ctx.theme.size("space_4")) if indent else 0), 0, int(ctx.theme.size("space_2")), 0)
        lay.setSpacing(int(ctx.theme.size("space_2")))
        self.eye = CT.Toggle(ctx, "", checked=not hidden, on_change=lambda on: section.set_hidden(kind, key, not on))
        self.eye.setToolTip(TX.tr("Shown, or hidden (it plays nothing)"))
        lay.addWidget(self.eye)
        name = QtWidgets.QLabel(text)
        if kind == "group":
            f = name.font()
            f.setWeight(QtGui.QFont.Weight.DemiBold)
            name.setFont(f)
        lay.addWidget(name, 1)
        lay.addWidget(CT.dim(QtWidgets.QLabel(frames)))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.section.owner.clicked_last = "paint"  # what Delete in the Inspector takes off
            self.section.choose(self.kind, self.key, bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier))
        super().mousePressEvent(e)

    def set_on(self, on):
        CT.fill(self, self.section.ctx.theme, "highlight" if on else "base")


class PaintSection(QtWidgets.QWidget):
    """The Inspector's item's strokes and the brush."""

    def __init__(self, owner):
        super().__init__()
        self.owner, self.ctx = owner, owner.ctx
        self.item = 0
        self.data = None
        self.chosen = set()  # stroke ids
        self.group = 0  # a chosen group
        self.filling = False
        t = self.ctx.theme
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(t.size("space_1")))
        top = QtWidgets.QHBoxLayout()
        self.note = CT.dim(QtWidgets.QLabel())
        self.note.setWordWrap(True)
        top.addWidget(self.note, 1)
        b = CT.Button(self.ctx, TX.tr("Paint on the monitor"), command="paint.window", key=False)
        H.tag(b, "paint.window")
        top.addWidget(b)
        lay.addLayout(top)
        lay.addWidget(CT.heading(QtWidgets.QLabel("BRUSH"), t))
        self.size = CT.ParamRow(self.ctx, TX.tr("Size"), 1, 400, 24, unit="px", decimals=0, on_change=lambda v, f: f and PT.set_brush(self.ctx._shell, size=v))
        self.hardness = CT.ParamRow(self.ctx, TX.tr("Hardness"), 0, 100, 60, unit="%", decimals=0, on_change=lambda v, f: f and PT.set_brush(self.ctx._shell, hardness=v / 100))
        self.opacity = CT.ParamRow(self.ctx, TX.tr("Opacity"), 0, 100, 100, unit="%", decimals=0, on_change=lambda v, f: f and PT.set_brush(self.ctx._shell, opacity=v / 100))
        self.spacing = CT.ParamRow(self.ctx, TX.tr("Spacing"), 1, 100, 15, unit="%", decimals=0, on_change=lambda v, f: f and PT.set_brush(self.ctx._shell, spacing=v / 100))
        for w in (self.size, self.hardness, self.opacity, self.spacing):
            lay.addWidget(w)
        pr = QtWidgets.QHBoxLayout()
        pl = CT.dim(QtWidgets.QLabel(TX.tr("Pressure")))
        pl.setMinimumWidth(96)
        pr.addWidget(pl)
        self.pressure = CT.Segmented(self.ctx, [("size", TX.tr("Size")), ("opacity", TX.tr("Opacity")), ("both", TX.tr("Both")), ("neither", TX.tr("Neither"))], "size",
                                     on_change=lambda k: PT.set_brush(self.ctx._shell, pressure=k))
        self.pressure.setToolTip(TX.tr("What a pen's pressure changes as you paint"))
        pr.addWidget(self.pressure)
        pr.addStretch(1)
        lay.addLayout(pr)
        cr = QtWidgets.QHBoxLayout()
        cl = CT.dim(QtWidgets.QLabel(TX.tr("Color")))
        cl.setMinimumWidth(96)
        cr.addWidget(cl)
        self.colour_b = CT.Button(self.ctx, TX.tr("Color…"), on_click=self.pick_colour, key=False)
        self.colour_b.setToolTip(TX.tr("The Color tool's color (Alt-click the picture with it to pick one there)"))
        cr.addWidget(self.colour_b)
        self.colour_note = CT.dim(QtWidgets.QLabel())
        cr.addWidget(self.colour_note, 1)
        lay.addLayout(cr)
        self.strokes_head = CT.heading(QtWidgets.QLabel("STROKES"), t)
        lay.addWidget(self.strokes_head)
        self.rows_box = QtWidgets.QVBoxLayout()
        self.rows_box.setSpacing(0)
        lay.addLayout(self.rows_box)
        self.rows = []
        # The chosen stroke's settings, or the chosen group's.
        self.stroke_box = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(self.stroke_box)
        sl.setContentsMargins(0, int(t.size("space_2")), 0, 0)
        self.stroke_title = CT.heading(QtWidgets.QLabel(), t)
        sl.addWidget(self.stroke_title)
        fr = QtWidgets.QHBoxLayout()
        flab = CT.dim(QtWidgets.QLabel(TX.tr("Frames")))
        flab.setMinimumWidth(96)
        fr.addWidget(flab)
        self.frames_note = QtWidgets.QLabel()
        fr.addWidget(self.frames_note, 1)
        self.whole_b = CT.Button(self.ctx, TX.tr("Whole item"), kind="ghost", on_click=lambda: self.set_fields({"from": None, "to": None}, TX.tr("Stroke on the whole item")), key=False)
        fr.addWidget(self.whole_b)
        self.extend_b = CT.Button(self.ctx, TX.tr("Extend to here"), command="paint.extend_here", key=False)
        self.extend_b.setToolTip(TX.tr("Make the stroke reach the frame the record monitor shows, either way"))
        fr.addWidget(self.extend_b)
        sl.addLayout(fr)
        fo = QtWidgets.QHBoxLayout()
        folab = CT.dim(QtWidgets.QLabel(TX.tr("Follows")))
        folab.setMinimumWidth(96)
        fo.addWidget(folab)
        self.follows = QtWidgets.QComboBox()
        H.tag(self.follows, "panel/inspector")
        self.follows.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.follows.setToolTip(TX.tr("Ride a point or plane tracked in the Tracking panel: from the frame it was painted on it moves with it, staying where it was painted"))
        self.follows.activated.connect(self.chose_follows)
        fo.addWidget(self.follows, 1)
        sl.addLayout(fo)
        br = QtWidgets.QHBoxLayout()
        br.addStretch(1)
        self.group_b = CT.Button(self.ctx, TX.tr("Group"), kind="ghost", on_click=self.make_group, key=False)
        self.group_b.setToolTip(TX.tr("Make the chosen strokes a group (Ctrl-click strokes to choose several): it can be hidden and follow a tracker together"))
        self.ungroup_b = CT.Button(self.ctx, TX.tr("Ungroup"), kind="ghost", on_click=self.ungroup, key=False)
        self.remove_b = CT.Button(self.ctx, TX.tr("Remove"), kind="ghost", on_click=self.remove, key=False)
        for w in (self.group_b, self.ungroup_b, self.remove_b):
            br.addWidget(w)
        sl.addLayout(br)
        lay.addWidget(self.stroke_box)
        self.show_brush()

    # What it shows.

    def show_item(self, items):
        self.item = items[0] if len(items) == 1 else 0
        self.refresh()

    def refresh(self):
        self.data = None
        if self.item:
            try:
                self.data = self.ctx.engine.paint(self.item)
            except Exception:  # noqa: BLE001  (a sound item, a title)
                self.data = None
        strokes = (self.data or {}).get("strokes") or []
        groups = (self.data or {}).get("groups") or []
        ids = {s["id"] for s in strokes}
        self.chosen &= ids
        if self.group and not any(g["id"] == self.group for g in groups):
            self.group = 0
        if self.data is None:
            self.note.setText(TX.tr("Choose one picture item to paint on it."))
        elif not strokes:
            self.note.setText(TX.tr("No strokes: Paint on the monitor, then drag on the picture."))
        else:
            self.note.setText(TX.trn("{n} stroke, painted in this order.", "{n} strokes, painted in this order.", len(strokes)))
        self.strokes_head.setText(TX.tr("STROKES · {count}", count=len(strokes)) if strokes else TX.tr("STROKES"))
        while self.rows_box.count():
            w = self.rows_box.takeAt(0).widget()
            if w is not None:
                # Off the section at once (a deleteLater alone waits for an event loop).
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.rows = []
        shown_groups = set()
        for s in strokes:
            g = s.get("group", 0)
            if g and g not in shown_groups:
                shown_groups.add(g)
                grp = next((x for x in groups if x["id"] == g), None)
                if grp is not None:
                    fol = " · follows a track" if grp.get("follows") else ""
                    self.add_row("group", g, grp["name"] + fol, f"{len(grp['strokes'])} strokes", grp.get("hidden"), False)
            self.add_row("stroke", s["id"], f"{TOOL_TITLES.get(s['tool'], s['tool'])} {s['id']}", self.frames_text(s), s.get("hidden"), bool(g))
        self.show_chosen()

    def add_row(self, kind, key, text, frames, hidden, indent):
        r = Row(self, kind, key, text, frames, bool(hidden), indent)
        self.rows.append(r)
        self.rows_box.addWidget(r)

    def frames_text(self, s):
        if s.get("whole_item"):
            return TX.tr("whole item")
        st = self.ctx._shell.monitor_states["record"]
        ff = st.frame_flicks() or 1

        a, b = s.get("from"), s.get("to")
        if a is None or b is None:
            return TX.tr("from the start") if a is None else TX.tr("to the end")
        # The clip's frames it is on.
        first, n = a // ff, max(1, round((b - a) / ff))
        return f"frame {first}" if n == 1 else f"frames {first}–{first + n - 1} ({n})"

    def show_chosen(self):
        strokes = {s["id"]: s for s in (self.data or {}).get("strokes") or []}
        groups = {g["id"]: g for g in (self.data or {}).get("groups") or []}
        for r in self.rows:
            r.set_on((r.kind == "stroke" and r.key in self.chosen) or (r.kind == "group" and r.key == self.group))
        one = strokes.get(next(iter(self.chosen))) if len(self.chosen) == 1 else None
        grp = groups.get(self.group) if self.group else None
        self.stroke_box.setVisible(bool(self.chosen) or grp is not None)
        self.filling = True
        try:
            if grp is not None and not self.chosen:
                self.stroke_title.setText(f"{grp['name'].upper()} · {len(grp['strokes'])} STROKES")
                self.frames_note.setText("")
                follows = grp.get("follows", 0)
            elif one is not None:
                self.stroke_title.setText(f"{TOOL_TITLES.get(one['tool'], one['tool']).upper()} {one['id']}")
                self.frames_note.setText(self.frames_text(one))
                follows = one.get("follows", 0)
            else:
                self.stroke_title.setText(f"{len(self.chosen)} STROKES")
                self.frames_note.setText("")
                follows = 0
            for w in (self.whole_b, self.extend_b):
                w.setVisible(bool(self.chosen))
            self.group_b.setVisible(bool(self.chosen))
            self.ungroup_b.setVisible(grp is not None and not self.chosen)
            self.remove_b.setVisible(bool(self.chosen))
            self.follows.clear()
            self.follows.addItem(TX.tr("Nothing"), 0)
            for a in self.clip_tracks():
                self.follows.addItem(a.get("props", {}).get("editbrain.name") or TX.tr("Track {id}", id=a['id']), a["id"])
            self.follows.setCurrentIndex(max(0, self.follows.findData(follows)))
            self.follows.setEnabled(one is not None or (grp is not None and not self.chosen))
        finally:
            self.filling = False

    def show_brush(self):
        b = PT.brush(self.ctx.engine)
        self.filling = True
        try:
            self.size.set_value(b["size"])
            self.hardness.set_value(b["hardness"] * 100)
            self.opacity.set_value(b["opacity"] * 100)
            self.spacing.set_value(b["spacing"] * 100)
            self.pressure.set_value(b.get("pressure", "size"))
            c = b.get("colour", [1, 1, 1])
            self.colour_note.setText(f"R {round(c[0] * 255)}  G {round(c[1] * 255)}  B {round(c[2] * 255)}")
        finally:
            self.filling = False

    def clip_tracks(self):
        try:
            clip = self.ctx.engine.matte(self.item).get("clip", 0) if self.item else 0
            anns = self.ctx.engine.project(annotations_of=[clip]).get("annotations") or [] if clip else []
        except Exception:  # noqa: BLE001
            return []
        return [a for a in anns if a.get("target") == clip and a.get("kind") in TRACK_KINDS]

    # Changing it.

    def choose(self, kind, key, add):
        if kind == "group":
            self.group = key
            self.chosen = set()
        elif add:
            self.chosen ^= {key}
            self.group = 0
        else:
            self.chosen = {key}
            self.group = 0
        m = getattr(self.ctx._shell, "paint_show", None)
        if m is not None and len(self.chosen) == 1:
            m.chosen = next(iter(self.chosen))
        PT.drawers_follow(self.ctx._shell, self.item, sorted(self.chosen))
        self.show_chosen()

    def run(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"paint: {ex}")
            return None
        finally:
            self.refresh()

    def set_fields(self, fields, label):
        if self.filling or not self.item:
            return
        for sid in sorted(self.chosen):
            self.run(self.ctx.engine.set_stroke, self.item, sid, label=label, **fields)

    def set_hidden(self, kind, key, hidden):
        if kind == "group":
            self.run(self.ctx.engine.set_stroke_group, self.item, key, hidden=hidden, label="Hide strokes" if hidden else "Show strokes")
        else:
            self.run(self.ctx.engine.set_stroke, self.item, key, hidden=hidden, label="Hide stroke" if hidden else "Show stroke")

    def chose_follows(self, i):
        if self.filling:
            return
        track = self.follows.itemData(i) or 0
        if self.group and not self.chosen:
            self.run(self.ctx.engine.set_stroke_group, self.item, self.group, follows=track, label="Strokes follow" if track else "Strokes follow nothing")
        else:
            self.set_fields({"follows": track}, TX.tr("Stroke follows") if track else TX.tr("Stroke follows nothing"))

    def make_group(self):
        if self.chosen:
            g = self.run(self.ctx.engine.set_stroke_group, self.item, 0, strokes=sorted(self.chosen), label="Group strokes")
            if g:
                self.group, self.chosen = g, set()
                self.refresh()

    def ungroup(self):
        if self.group:
            self.run(self.ctx.engine.remove_stroke_group, self.item, self.group)

    def remove(self):
        ids = sorted(self.chosen)
        try:
            if ids:
                self.ctx.engine.remove_stroke(self.item, ids[0], label=TX.tr("Remove strokes"), also=[(self.item, sid) for sid in ids[1:]])
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"paint: {ex}")
        self.chosen = set()
        self.refresh()

    def pick_colour(self):
        b = PT.brush(self.ctx.engine)
        c = b.get("colour", [1, 1, 1])
        d = QtWidgets.QColorDialog(QtGui.QColor.fromRgbF(*c), self)
        d.setOption(QtWidgets.QColorDialog.ColorDialogOption.DontUseNativeDialog)
        if d.exec():
            q = d.currentColor()
            PT.set_brush(self.ctx._shell, colour=[q.redF(), q.greenF(), q.blueF()])
