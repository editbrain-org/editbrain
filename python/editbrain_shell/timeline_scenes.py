"""The timeline's Scene grouping (docs/second-shells.md): the cut's scenes (the engine's
GetScenes, the same set as Flow's) drawn as blocks over the timeline's tracks, each a
scene's takes with their sound beneath, dragged to a new place in the cut.

Switched on in the timeline's header, it stays on until switched off; the switch leaves
the cut as it is. While it is on, this view draws every track that isn't locked itself,
from the engine's plan of the cut: as it is (asked once, kept until the sequence
changes), or as it would be while a block is dragged (asked when the block comes to
another place). A locked track is drawn by the timeline as always, outside every block.

A scene's sound (or picture) that leads into it or runs on past it is a striped tab
outside its block, and moves with it. While a block is dragged, the blocks take their
places as it would leave them and each tab shows where it lands; a tab with no room
there is amber. Let go, each clash is asked in the notice over the foot of the tracks:
another track of its kind with room (the nearest, above first, chosen), or with none,
Overwrite, Straight cut or Add a track (chosen); Put the scene back leaves the cut as it
was. The move and the answers are one undo step (the engine's MoveScene).

A click chooses a block (Shift adds); right-click: join, split, keep shots as their own
scene, rename, back to the slates, and the view's own entries. A double-click on a
scene's name renames it; anywhere else on the block, Scene grouping goes off with the
record monitor on the scene's first frame. Scenes named alike (A20, B20) are suggested
for joining in the notice, never joined by themselves.

By length, each block is as long as its scene on the timeline's scale; Same size, every
scene as wide, in cut order (the ruler then says so, with no times).

Preferences: `timeline.scene_grouping` (on or off) and `timeline.scene_size` ("length" or
"same")."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as C

ON = "timeline.scene_grouping"
SIZE = "timeline.scene_size"
SIZES = [("length", TX.tr_later("By length")), ("same", TX.tr_later("Same size"))]
LOOSE_W = 24  # pieces in no scene, Same size
PAD = 4  # between blocks, Same size
FLICKS = 705_600_000
SUGGEST = "scenes.suggest"  # preference: suggest joining scenes named alike (true unless false)
NONE = {"entries": [], "groups": [], "units": [], "suggestions": [], "order": [], "plan": {"delta": {}, "items": {}, "own": {}, "tabs": []}}


def locked(track):
    return (track.get("props") or {}).get("editbrain.locked") is True


def adopted(got):
    """GetScenes' answer as the view keeps it: each unit with its scene, the plan's ids
    as numbers."""
    gs, p = got["groups"], got["plan"]
    units = [{**u, "group": gs[u["group"]] if u["group"] is not None else None} for u in got["units"]]
    plan = {"delta": {int(k): v for k, v in p["delta"].items()}, "items": {int(k): tuple(v) for k, v in p["items"].items()},
            "own": {int(k): v for k, v in p["own"].items()}, "tabs": p["tabs"]}
    return {"entries": got["entries"], "groups": gs, "units": units, "suggestions": got["suggestions"], "order": got["order"], "plan": plan}


def clashes(plan):
    return [t for t in plan["tabs"] if t["state"] == "clash"]


def length_text(flicks):
    """A length as minutes and seconds: 1:07."""
    secs = round(flicks / FLICKS)
    return f"{secs // 60}:{secs % 60:02d}"


class View:
    """One timeline's Scene grouping: its scenes, its blocks, a drag, the questions."""

    def __init__(self, owner):
        self.owner = owner
        self.on = False
        self.size = "length"
        self.cache = None
        self.drag = None  # {"unit", "x0", "dx", "to", "order", "plan", "moved"}
        self.asking = None  # {"unit", "to", "order", "answers", "plan"}
        self.banner = None
        self.banner_for = None  # what the notice is for: "ask", "suggest", "said"
        self.chosen = set()  # unit indices chosen
        self.dismissed = set()  # suggestions closed: (name, name)
        self.editor = None  # a name being typed

    def settings(self, prefs):
        on = prefs.get(ON) is True
        if on != self.on and not on:
            self.cancel()
        self.on = on
        self.size = "same" if prefs.get(SIZE) == "same" else "length"
        self.cache = None

    # The cut's scenes.

    def data(self):
        """{"entries", "groups", "units", "suggestions", "plan"} of the record sequence
        (the plan: the cut as it is), as the engine answers: asked when the timeline
        has read the sequence again, and kept until then."""
        o = self.owner
        key = (o.sequence, id(o.tracks), id(getattr(o, "seq_props", None)))
        if self.cache is None or self.cache["key"] != key:
            try:
                self.cache = {"key": key, **adopted(o.ctx.engine.scenes(o.sequence))}
            except Exception as ex:  # noqa: BLE001  (the sequence gone)
                o.ctx.say(TX.tr("Scene grouping: {problem}", problem=ex))
                self.cache = {"key": key, **NONE}
        return self.cache

    def forget(self):
        self.cache = None

    def planned(self, unit, to, answers=None):
        """The cut with `unit` at place `to` among the others, as the engine plans it:
        (order, plan)."""
        given = [(item, edge, *ans) for (item, edge), ans in (answers or {}).items()]
        got = adopted(self.owner.ctx.engine.scenes(self.owner.sequence, unit=unit, to=to, answers=given))
        return got["order"], got["plan"]

    def showing(self):
        """(order of units, plan) shown now: as dragged or asked, else as it is."""
        d = self.data()
        if self.asking is not None:
            return self.asking["order"], self.asking["plan"]
        if self.drag is not None and self.drag.get("plan") is not None:
            return self.drag["order"], self.drag["plan"]
        return list(range(len(d["units"]))), d["plan"]

    def pieces(self, unit):
        """The picture pieces (item ids) of a unit."""
        return list(self.data()["units"][unit]["pieces"])

    # Where things are.

    def spans(self, order):
        """{unit: (x0, x1, new start)} on the canvas for units in `order`."""
        cv, us = self.owner.canvas, self.data()["units"]
        out, at = {}, 0
        if self.size == "same":
            scenes = sum(1 for i in order if us[i]["group"]) or 1
            loose = len(order) - scenes
            room = cv.width() - self.owner.canvas.header_w() - PAD - loose * (LOOSE_W + PAD)
            w = max(60.0, room / scenes - PAD)
            x = self.owner.canvas.header_w() + PAD
            for i in order:
                bw = w if us[i]["group"] else LOOSE_W
                out[i] = (x, x + bw, at)
                at += us[i]["end"] - us[i]["start"]
                x += bw + PAD
            return out
        for i in order:
            n = us[i]["end"] - us[i]["start"]
            out[i] = (cv.x_of(at), cv.x_of(at + n), at)
            at += n
        return out

    def x_in(self, spans, unit, t):
        """Where time t (in the cut as shown) of something of `unit` is on the canvas."""
        x0, x1, start = spans[unit]
        if self.size != "same":
            return self.owner.canvas.x_of(t)
        us = self.data()["units"]
        n = max(us[unit]["end"] - us[unit]["start"], 1)
        return x0 + (t - start) * (x1 - x0) / n

    def unit_at(self, pos, scenes_only=True):
        if pos.x() < self.owner.canvas.header_w() or pos.y() < self.owner.canvas.ruler_h():
            return None
        track = self.owner.canvas.lane_at(pos.y())
        if track is None or locked(track) or track.get("kind") not in ("Video", "Audio"):
            return None
        order, _ = self.showing()
        sp = self.spans(order)
        us = self.data()["units"]
        for i in order:
            if sp[i][0] <= pos.x() < sp[i][1] and (us[i]["group"] or not scenes_only):
                return i
        return None

    def free_lanes(self):
        return [(tr, top, lh) for tr, top, lh in self.owner.canvas.lanes()
                if lh > 0 and tr.get("kind") in ("Video", "Audio") and not locked(tr)]

    def tag_rect(self, unit, spans=None):
        sp = (spans or self.spans(self.showing()[0])).get(unit)
        lanes = self.free_lanes()
        if sp is None or not lanes:
            return None
        f = self.owner.ctx.font("small")
        h = QtGui.QFontMetrics(f).height() + 4
        return QtCore.QRectF(sp[0] + 4, lanes[0][1] + 4, max(min(sp[1] - sp[0] - 8, 360), 0), h)

    # Drawing.

    def paint(self, cv, p):
        o, t = self.owner, self.owner.ctx.theme
        if not o.sequence or not o.tracks:
            return
        d = self.data()
        us = d["units"]
        order, plan = self.showing()
        sp = self.spans(order)
        lanes = self.free_lanes()
        w, h = cv.width(), cv.height()
        p.save()
        p.setClipRect(QtCore.QRectF(self.owner.canvas.header_w(), 0, w - self.owner.canvas.header_w(), h))
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        small = o.ctx.font("small")
        p.setFont(small)
        fm = QtGui.QFontMetrics(small)
        if self.size == "same":
            r = QtCore.QRectF(self.owner.canvas.header_w(), 0, w, self.owner.canvas.ruler_h())
            p.fillRect(r, t.color("window"))
            p.setPen(t.color("text_dim"))
            p.drawText(r.adjusted(8, 0, 0, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), TX.tr("Scene grouping, same size: the scenes' order, no times"))
            for tr, top, lh in o.canvas.lanes():
                if locked(tr) and lh > 0:
                    lr = QtCore.QRectF(self.owner.canvas.header_w(), top, w, lh)
                    p.fillRect(lr, t.color("lane"))
                    p.fillRect(lr, QtGui.QBrush(t.color("text_dim", 40), QtCore.Qt.BrushStyle.BDiagPattern))
                    p.setPen(t.color("text_dim"))
                    p.drawText(lr.adjusted(8, 0, 0, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), TX.tr("Locked: stays where it is"))
        lane_of = {tr["id"]: (top, lh) for tr, top, lh in lanes}
        for tr, top, lh in lanes:
            p.fillRect(QtCore.QRectF(self.owner.canvas.header_w(), top, w, lh), t.color("lane"))
        tabs = {(tb["item"], tb["edge"]): tb for tb in plan["tabs"]}
        warn = t.color("warn")
        # Every item where the plan puts it, less its overlaps (drawn as tabs).
        for tr in o.tracks:
            if tr["id"] not in lane_of:
                continue
            top, lh = lane_of[tr["id"]]
            colour = t.color("clip_video" if tr["kind"] == "Video" else "clip_audio")
            for it in tr.get("items") or []:
                if it["id"] not in plan["items"]:
                    continue
                unit = plan["own"].get(it["id"])
                if unit is None or unit >= len(us):
                    continue
                _tid, a, b = plan["items"][it["id"]]
                u0 = us[unit]["start"] + plan["delta"].get(unit, 0)
                u1 = us[unit]["end"] + plan["delta"].get(unit, 0)
                lo, hi = (max(a, u0), min(b, u1)) if (it["id"], "in") in tabs or (it["id"], "out") in tabs else (a, b)
                if hi <= lo:
                    continue
                xa, xb = self.x_in(sp, unit, lo), self.x_in(sp, unit, hi)
                if xb < self.owner.canvas.header_w() or xa > w:
                    continue
                r = QtCore.QRectF(xa, top + 3, max(xb - xa - 1, 1), lh - 6)
                p.fillRect(r, colour.darker(135))
                if r.width() > 30:
                    p.setPen(t.color("text"))
                    p.drawText(r.adjusted(4, 0, -2, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), fm.elidedText(o.name_of(it) or "", QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 6)))
        # The overlaps, striped: where each lands, amber when it doesn't land as it is.
        asking = self.asking["clash"] if self.asking is not None else None
        for tb in plan["tabs"]:
            if tb["state"] == "straight":
                continue
            where = tb["track"] if tb["state"] != "clash" else (tb["free"][0] if tb.get("free") else tb["home"])
            if tb["state"] == "new":
                where = tb["home"]
            if where not in lane_of:
                continue
            top, lh = lane_of[where]
            xa, xb = self.x_in(sp, tb["unit"], tb["a"]), self.x_in(sp, tb["unit"], tb["b"])
            r = QtCore.QRectF(xa, top + 3, max(xb - xa - 1, 3), lh - 6)
            amber = tb["state"] != "ok"
            ink = warn if amber else t.color("marks")
            p.setBrush(QtGui.QBrush(QtGui.QColor(ink.red(), ink.green(), ink.blue(), 120), QtCore.Qt.BrushStyle.BDiagPattern))
            p.setPen(QtGui.QPen(ink, 2 if (tb["item"], tb["edge"]) == asking else 1.2, QtCore.Qt.PenStyle.DashLine))
            p.drawRoundedRect(r, 3, 3)
            label = {"ok": TX.tr("leads in") if tb["edge"] == "in" else TX.tr("runs on"), "track": TX.tr("from {track}", track=self.label(tb['home'])),
                     "over": TX.tr("overwrites"), "new": TX.tr("new track"),
                     "clash": f"? {self.label(tb['free'][0])}" if tb.get("free") else "?"}[tb["state"]]
            if r.width() > 26:
                p.setPen(t.color("text"))
                p.drawText(r.adjusted(4, 0, -2, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), fm.elidedText(label, QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 6)))
        # The blocks.
        if lanes:
            for i in order:
                self.paint_block(p, t, fm, lanes, i, sp[i], us[i], lifted=self.drag is not None and self.drag.get("moved") and self.drag["unit"] == i)
        p.restore()

    def label(self, tid):
        return next((t.get("label") or t.get("name") or "" for t in self.owner.tracks if t["id"] == tid), "")

    def paint_block(self, p, t, fm, lanes, i, span, u, lifted=False):
        x0, x1 = span[0], span[1]
        if x1 - x0 < 2:
            return
        g = u["group"]
        path = QtGui.QPainterPath()
        for _tr, top, lh in lanes:
            path.addRect(QtCore.QRectF(x0, top + 1, x1 - x0, lh - 2))
        path = path.simplified()
        rad = float(t.size("radius_l"))
        chosen = i in self.chosen
        if g is None:
            line, fill, width = t.color("line_strong"), t.color("text_dim", 10), 1.0
        else:
            line = t.color("selected") if lifted or chosen else t.color("marks")
            fill, width = t.color("marks", 60 if lifted else 24), 2.0 if lifted or chosen else 1.5
        p.setPen(QtGui.QPen(line, width))
        p.setBrush(fill)
        for poly in path.toSubpathPolygons():
            r = poly.boundingRect().adjusted(0.75, 0.75, -0.75, -0.75)
            p.drawRoundedRect(r, rad, rad)
        if g is None:
            return
        r = self.tag_rect(i, {i: span})
        if r is None or r.width() < 24:
            return
        bits = TX.tr("Scene {name}", name=g['name'])
        more = []
        if g["by_hand"]:
            more.append(TX.tr("grouped"))
        elif g["borrowed"]:
            more.append(TX.trn("{n} shot taken in", "{n} shots taken in", len(g['borrowed'])))
        more += [TX.trn("{n} take", "{n} takes", g['takes']), length_text(u["end"] - u["start"])]
        text = bits + " · " + " · ".join(more)
        tw = min(fm.horizontalAdvance(text) + 12, r.width())
        r.setWidth(tw)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("window", 210))
        p.drawRoundedRect(r, float(t.size("radius_s")), float(t.size("radius_s")))
        p.setPen(t.color("text"))
        p.drawText(r.adjusted(6, 0, -4, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), fm.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 10)))

    # The mouse.

    def press(self, pos, shift=False):
        if self.asking is not None or self.editor is not None:
            return
        i = self.unit_at(pos)
        if i is None:
            if not shift:
                self.chosen.clear()
                self.owner.canvas.update()
            return
        self.drag = {"unit": i, "x0": pos.x(), "dx": 0, "to": None, "order": None, "plan": None, "moved": False, "shift": shift}
        self.owner.canvas.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)

    def moved(self, pos):
        d = self.drag
        if d is None:
            return False
        d["dx"] = pos.x() - d["x0"]
        if not d["moved"] and abs(d["dx"]) < 5:
            return True
        d["moved"] = True
        us = self.data()["units"]
        here = list(range(len(us)))
        rest = [i for i in here if i != d["unit"]]
        sp = self.spans(here)
        to = len(rest)
        for k, i in enumerate(rest):
            if pos.x() < (sp[i][0] + sp[i][1]) / 2:
                to = k
                break
        if to != d["to"]:
            try:
                d["order"], d["plan"] = self.planned(d["unit"], to)
                d["to"] = to
            except Exception as ex:  # noqa: BLE001
                self.owner.ctx.say(TX.tr("Scene grouping: {problem}", problem=ex))
        self.owner.canvas.update()
        return True

    def released(self, pos):
        d = self.drag
        if d is None:
            return False
        self.drag = None
        self.owner.canvas.unsetCursor()
        if not d["moved"]:  # a click: chosen (Shift: added or taken away)
            if d["shift"]:
                self.chosen ^= {d["unit"]}
            else:
                self.chosen = {d["unit"]}
            self.owner.canvas.update()
            return True
        if d["order"] is None or d["order"] == list(range(len(self.data()["units"]))):
            self.owner.canvas.update()
            return True
        self.move(d["unit"], d["to"])
        return True

    def cancel(self):
        if self.drag is not None:
            self.drag = None
            self.owner.canvas.unsetCursor()
        if self.asking is not None:
            self.asking = None
            self.close_banner()
        self.owner.canvas.update()

    def double_clicked(self, pos):
        i = self.unit_at(pos)
        if i is None or self.asking is not None:
            return
        r = self.tag_rect(i)
        if r is not None and r.adjusted(-4, -4, 4, 4).contains(pos):
            self.rename(i)
            return
        start = self.data()["units"][i]["start"]
        self.owner.set_scene_grouping(False)
        self.owner.seek_to(start)

    # Moving.

    def move(self, unit, to):
        """Unit `unit` moved to place `to` among the others: asked about each clash first."""
        try:
            order, p = self.planned(unit, to)
        except Exception as ex:  # noqa: BLE001
            self.owner.say_notice(TX.tr("Couldn't move the scene"), str(ex), tone="warn")
            return
        self.asking = {"unit": unit, "to": to, "order": order, "answers": {}, "plan": p, "clash": None}
        self.next_question()

    def next_question(self):
        a = self.asking
        cl = clashes(a["plan"])
        if not cl:
            self.asking = None
            self.close_banner()
            self.go(a)
            return
        tb = cl[0]
        a["clash"] = (tb["item"], tb["edge"])
        g = self.data()["units"][tb["unit"]]["group"]
        length = length_text(tb['b'] - tb['a'])
        if g:
            title = TX.tr("Scene {name}'s lead-in ({length})", name=g['name'], length=length) if tb["edge"] == "in" else TX.tr("Scene {name}'s run-out ({length})", name=g['name'], length=length)
        else:
            title = TX.tr("The lead-in ({length})", length=length) if tb["edge"] == "in" else TX.tr("The run-out ({length})", length=length)
        home = self.label(tb["home"])
        buttons = [(TX.tr("Put the scene back"), self.put_back)]
        if tb["free"]:
            text = TX.tr("There's no room for it on {home} there. Put it on:", home=home)
            for k, tid in enumerate(tb["free"]):
                buttons.append((TX.tr("{track} (nearest)", track=self.label(tid)) if k == 0 else self.label(tid), lambda tid=tid: self.answer(("track", tid)), "primary" if k == 0 else "secondary"))
        else:
            text = TX.tr("No track of its kind has room there. Overwrite what's on {home}, end it at the scene's edge, or add a track for it.", home=home)
            buttons += [(TX.tr("Overwrite on {home}", home=home), lambda: self.answer(("over",))), (TX.tr("Straight cut"), lambda: self.answer(("straight",))),
                        (TX.tr("Add a track"), lambda: self.answer(("new",)), "primary")]
        self.show_banner("ask", title, text, "warn", buttons, closable=False)
        self.owner.canvas.update()

    def answer(self, ans):
        a = self.asking
        if a is None:
            return
        a["answers"][a["clash"]] = ans
        try:
            a["order"], a["plan"] = self.planned(a["unit"], a["to"], a["answers"])
        except Exception as ex:  # noqa: BLE001
            self.put_back()
            self.owner.say_notice(TX.tr("Couldn't move the scene"), str(ex), tone="warn")
            return
        self.next_question()

    def put_back(self):
        self.asking = None
        self.close_banner()
        self.owner.canvas.update()

    def go(self, a):
        """The move made, one undo step (MoveScene)."""
        o = self.owner
        try:
            given = [(item, edge, *ans) for (item, edge), ans in a["answers"].items()]
            o.ctx.engine.move_scene(a["to"], unit=a["unit"], answers=given, sequence=o.sequence)
        except Exception as ex:  # noqa: BLE001
            o.say_notice(TX.tr("Couldn't move the scene"), str(ex), tone="warn")
        self.chosen = {a["order"].index(a["unit"])}
        self.forget()
        o.canvas.update()

    # Grouping by hand.

    def name_unit(self, unit, name):
        """The unit's scene named `name` by hand ("": back to what its slates say)."""
        o = self.owner
        g = self.data()["units"][unit]["group"]
        try:
            o.ctx.engine.name_scene(name, scene=g["key"], sequence=o.sequence)
        except Exception as ex:  # noqa: BLE001
            o.say_notice(TX.tr("Couldn't group the scene"), str(ex), tone="warn")
        self.chosen.clear()

    def join(self, units):
        o = self.owner
        us = self.data()["units"]
        keys = [us[u]["group"]["key"] for u in units if us[u]["group"]]
        if not keys:
            return
        try:
            o.ctx.engine.join_scenes(keys, sequence=o.sequence)
        except Exception as ex:  # noqa: BLE001
            o.say_notice(TX.tr("Couldn't group the scene"), str(ex), tone="warn")
        self.chosen.clear()

    def split(self, unit, piece):
        """A new scene from `piece` to the end of the unit's scene, named after it."""
        o = self.owner
        try:
            o.ctx.engine.split_scene(piece, sequence=o.sequence)
        except Exception as ex:  # noqa: BLE001
            o.say_notice(TX.tr("Couldn't split the scene"), str(ex), tone="warn")

    def keep_own(self, unit):
        o = self.owner
        g = self.data()["units"][unit]["group"]
        if g and g["borrowed"]:
            o.ctx.engine.keep_scene_shots(g["key"], sequence=o.sequence)

    def rename(self, unit):
        """The scene's name typed over its tag: Enter keeps it, Esc leaves it."""
        g = self.data()["units"][unit]["group"]
        r = self.tag_rect(unit)
        if g is None or r is None:
            return
        cv = self.owner.canvas
        ed = QtWidgets.QLineEdit(g["name"], cv)
        ed.setGeometry(r.toRect().adjusted(0, -2, 0, 2).united(QtCore.QRect(r.toRect().topLeft(), QtCore.QSize(140, r.toRect().height() + 4))))
        ed.selectAll()
        ed.show()
        ed.setFocus()
        self.editor = ed
        done = {"was": False}

        def finish(keep):
            if done["was"]:
                return
            done["was"] = True
            name = ed.text().strip()
            self.editor = None
            ed.deleteLater()
            if keep and name and name != g["name"]:
                self.name_unit(unit, name)
            cv.setFocus()
        ed.returnPressed.connect(lambda: finish(True))
        ed.editingFinished.connect(lambda: finish(True))
        esc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), ed)
        esc.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        esc.activated.connect(lambda: finish(False))

    def menu(self, m, pos):
        """A block's right-click, into `m` (a menus.Menu): grouping, then the view's own."""
        d = self.data()
        us = d["units"]
        i = self.unit_at(pos)
        if i is not None:
            g = us[i]["group"]
            if i not in self.chosen:
                self.chosen = {i}
            scenes = [k for k in range(len(us)) if us[k]["group"]]
            at = scenes.index(i)
            prev = scenes[at - 1] if at > 0 and scenes[at - 1] == i - 1 else None
            nxt = scenes[at + 1] if at + 1 < len(scenes) and scenes[at + 1] == i + 1 else None
            m.section(TX.tr("Scene {scene}", scene=g["name"]))
            m.do(TX.tr("Join with the previous scene ({scene})", scene=us[prev]["group"]["name"]) if prev is not None else TX.tr("Join with the previous scene"),
                   (lambda: self.join([prev, i])) if prev is not None else None, why=None if prev is not None else TX.tr("no scene right before it"))
            m.do(TX.tr("Join with the next scene ({scene})", scene=us[nxt]["group"]["name"]) if nxt is not None else TX.tr("Join with the next scene"),
                   (lambda: self.join([i, nxt])) if nxt is not None else None, why=None if nxt is not None else TX.tr("no scene right after it"))
            picked = sorted(self.chosen)
            run = len(picked) > 1 and all(us[k]["group"] for k in picked) and picked == list(range(picked[0], picked[-1] + 1))
            m.do(TX.tr("Join the {n} chosen scenes", n=len(picked)) if len(picked) > 1 else TX.tr("Join the chosen scenes"),
                   (lambda: self.join(picked)) if run else None, why=None if run else TX.tr("choose scenes side by side (Shift-click)"))
            m.sep()
            if g["borrowed"] and not g["by_hand"]:
                m.do(TX.tr("Keep the shots taken in as their own scene"), lambda: self.keep_own(i))
            sx = self.spans(list(range(len(us))))[i]
            t = us[i]["start"] + (pos.x() - sx[0]) / max(sx[1] - sx[0], 1) * (us[i]["end"] - us[i]["start"])
            ids = self.pieces(i)
            piece = next((en["id"] for en in reversed(d["entries"]) if en["kind"] == "item" and en["id"] in ids and en["start"] <= t), None)
            m.do(TX.tr("Split the scene here"), (lambda: self.split(i, piece)) if piece is not None and piece != ids[0] else None,
                   why=None if piece is not None and piece != ids[0] else TX.tr("at its first piece"))
            m.do(TX.tr("Rename the scene…"), lambda: self.rename(i))
            m.do(TX.tr("Back to what the slates say"), (lambda: self.name_unit(i, "")) if g["by_hand"] else None,
                   why=None if g["by_hand"] else TX.tr("not grouped by hand"))
            m.sep()
        m.command("timeline.scene_grouping", TX.tr("Scene grouping"), checked=self.on)
        for k, title in SIZES:
            m.command("timeline.scene_size", TX.tr(title), checked=self.size == k, size=k)
        m.command("shell.settings", TX.tr("Scene grouping settings…"), area="Editing", find="Scene grouping")
        return m

    # The notice over the foot of the tracks: a question, a suggestion.

    def show_banner(self, kind, title, text, tone, buttons, closable=True):
        self.close_banner()
        o = self.owner
        self.banner = C.Banner(o.ctx, title, text, tone=tone, buttons=buttons, closable=closable, on_close=self.banner_closed)
        self.banner.setParent(o.canvas)
        self.banner_for = kind
        self.banner.show()
        self.place()

    def banner_closed(self):
        if self.banner_for == "suggest" and getattr(self, "suggested", None):
            self.dismissed.add(self.suggested)
        self.close_banner()

    def close_banner(self):
        if self.banner is not None:
            self.banner.hide()  # where it is: out of its parent it would be a window of its own
            self.banner.deleteLater()
            self.banner = None
            self.banner_for = None

    def place(self):
        b = self.banner
        if b is None:
            return
        cv = self.owner.canvas
        w = max(cv.width() - self.owner.canvas.header_w(), 200)
        h = max(b.minimumHeight(), b.sizeHint().height())
        b.setGeometry(self.owner.canvas.header_w(), max(cv.height() - h, 0), w, h)
        b.raise_()

    def suggest_on(self):
        try:
            return self.owner.ctx.engine.preferences(SUGGEST).get(SUGGEST) is not False
        except Exception:  # noqa: BLE001
            return True

    def suggest(self):
        """Scenes named alike side by side: a notice offering to join them (once each)."""
        if not self.on or self.asking is not None or self.banner_for in ("ask",) or not self.suggest_on():
            if not self.on and self.banner_for == "suggest":
                self.close_banner()
            return
        d = self.data()
        us = d["units"]
        for ga, gb in d["suggestions"]:
            a, b = d["groups"][ga], d["groups"][gb]
            pair = (a["name"], b["name"])
            if pair in self.dismissed:
                continue
            ia = next(k for k, u in enumerate(us) if u["group"] is a)
            ib = next(k for k, u in enumerate(us) if u["group"] is b)
            if self.banner_for == "suggest" and getattr(self, "suggested", None) == pair:
                return
            self.suggested = pair
            self.show_banner("suggest", TX.tr("{first} and {second} may be one scene", first=a['name'], second=b['name']), TX.tr("Join them to move them as one; they stay apart until you do."), "info",
                             [(TX.tr("Join them"), lambda: (self.close_banner(), self.join([ia, ib])), "primary")])
            return
        if self.banner_for == "suggest":
            self.close_banner()
