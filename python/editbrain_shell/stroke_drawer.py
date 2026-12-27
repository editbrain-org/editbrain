"""The timeline's paint drawers: a drawer of its own for
paint, under a picture track (below its keyframe drawer when that is open too), showing its
items' strokes.

It opens from the brush button in the track's header, which shows only on a picture track
with painted items (a sequence with no strokes shows no sign of it); Alt+P opens or closes
it on the chosen tracks, its right-click ▸ Close every paint drawer closes them all. Each
stroke is a bar over the frames it is on, a row each, in the order they are painted,
colored by its tool; a group's strokes sit together under a bracket with the group's name
(and that it follows a track). A one-frame stroke is a tick; a hidden stroke is hollow.

Drag a bar's end to lengthen or shorten it, by whole frames, catching on the playhead, its
new end said beside it; drag its middle to move it in time; drag a group's name to move all
its strokes. A click chooses a stroke (the Inspector's Paint section follows it, and the
other way round), Shift adds, Delete removes; a double-click goes to its first frame with
the paint tools out. Each drag is one undo step. The drawer's height drags at its foot, as
a keyframe drawer's; strokes past its height scroll in it (the wheel).

These are mixins: StrokeDrawers for the Timeline panel, StrokeDrawerCanvas for its canvas.
They read the timeline's layout from its module as it is now, since columns change width."""

import sys

from PySide6 import QtCore, QtGui

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import speed as SP

VIEW = "timeline.paint_drawers"  # a sequence's view: {track id: its paint drawer's height}
PAINT = "editbrain.paint"  # an item's property: its strokes' file, how many
H_DEFAULT, H_MIN, H_MAX = 96, 36, 400
ROW, BAR = 16, 12  # a row's height and its bar's, at 100% text
END_PX = 5  # pixels from a bar's end that take hold of the end
DRAG_PX = 4
TICK_W = 3  # a one-frame stroke's tick, at least this wide
TOOL_TITLES = {"colour": TX.tr_later("Color"), "clone": TX.tr_later("Clone"), "blur": TX.tr_later("Blur"), "smear": TX.tr_later("Smear"), "heal": TX.tr_later("Heal"), "matte": TX.tr_later("Matte"), "erase": TX.tr_later("Erase")}


def tool_title(tool):
    """A paint tool's title in the language, or its name when it has none."""
    return TX.tr(TOOL_TITLES[tool]) if tool in TOOL_TITLES else tool


def _tl(obj):
    return sys.modules[type(obj).__module__]


def painted(it):
    """How many strokes an item has (its PAINT property), 0 for none."""
    v = (it.get("props") or {}).get(PAINT)
    return int(v.get("count", 0)) if isinstance(v, dict) else 0


class StrokeDrawers:
    """The Timeline panel's side: which paint drawers are open, the strokes (fetched once
    a version of an item's paint), the strokes chosen, and the actions."""

    def init_stroke_drawers(self):
        self.paint_h = {}  # track id -> its paint drawer's height (open), kept with the sequence
        self.paint_cache = {}  # item id -> (its paint's file, what GetPaint said)
        self.paint_chosen = set()  # (item id, stroke id)
        self.paint_scroll = {}  # track id -> pixels scrolled down in its drawer

    def load_stroke_drawers(self, views):
        self.paint_h = {int(k): int(v) for k, v in (views.get(VIEW) or {}).items()}
        self.paint_chosen, self.paint_scroll = set(), {}

    def stroke_view_changed(self, v, json_mod):
        self.paint_h = {int(k): int(h) for k, h in ({} if v.removed else json_mod.loads(v.value_json) or {}).items()}
        self.canvas.update()

    def keep_stroke_drawers(self):
        if self.sequence:
            self.ctx.engine.set_view(self.sequence, VIEW, {str(k): v for k, v in self.paint_h.items()} or None)

    def painted_items(self, track):
        if track.get("kind") != "Video" or track.get("clip_view"):
            return []
        return [it for it in track.get("items", []) if painted(it)]

    def stroke_drawer_of(self, track):
        """Its paint drawer's height: 0 closed, or with nothing painted on it."""
        h = self.paint_h.get(track["id"], 0)
        return h if h and self.painted_items(track) else 0

    def strokes_of(self, it):
        """What GetPaint says of item `it` ({"strokes", "groups"}), fetched again only when
        its paint changes (each version is a file of its own); None if it can't be had."""
        v = (it.get("props") or {}).get(PAINT)
        key = v.get("file") if isinstance(v, dict) else None
        if key is None:
            return None
        got = self.paint_cache.get(it["id"])
        if got is None or got[0] != key:
            try:
                got = (key, self.ctx.engine.paint(it["id"]))
            except Exception:  # noqa: BLE001  (gone)
                return None
            self.paint_cache[it["id"]] = got
        return got[1]

    def set_stroke_drawer_height(self, tid, h, keep=True):
        self.paint_h[tid] = int(min(H_MAX, max(H_MIN, h)))
        self.canvas.update()
        if keep:
            self.keep_stroke_drawers()

    @registry.panel_action("timeline.paint_drawers", "Show or hide the paint drawers")
    def toggle_stroke_drawers(self, track=None):
        """The paint drawers under the tracks chosen (their selectors on; or `track`) that
        have painted items: opened if any is closed, else closed."""
        tracks = [t for t in self.drawer_tracks(track) if self.painted_items(t)]
        if not tracks:
            self.ctx.say(TX.tr("Nothing is painted on these tracks: paint on the monitor first (Picture ▸ Paint)"))
            return
        opening = any(not self.stroke_drawer_of(t) for t in tracks)
        for t in tracks:
            if opening:
                self.paint_h.setdefault(t["id"], H_DEFAULT)
            else:
                self.paint_h.pop(t["id"], None)
        self.canvas.update()
        self.keep_stroke_drawers()

    @registry.panel_action("timeline.paint_drawers_close", "Close every paint drawer")
    def close_stroke_drawers(self):
        """Every paint drawer in the sequence closed."""
        self.paint_h = {}
        self.paint_chosen = set()
        self.canvas.update()
        self.keep_stroke_drawers()

    @registry.panel_action("timeline.remove_strokes", "Remove the chosen strokes")
    def remove_strokes(self):
        """The strokes chosen in the paint drawers taken off their items, as one undo step."""
        if not self.paint_chosen:
            self.ctx.say(TX.tr("Choose a stroke in a paint drawer first"))
            return False
        (iid, sid), *more = sorted(self.paint_chosen)
        self.ctx.engine.remove_stroke(iid, sid, label=TX.tr("Remove strokes"), also=more)
        self.paint_chosen = set()
        self.tell_inspector()
        return True

    def choose_strokes(self, item, sids, add=False):
        """Strokes chosen in a drawer: the item chosen in the timeline (the Inspector
        shows it), and its Paint section the same strokes."""
        mine = {(item["id"], s) for s in sids}
        self.paint_chosen = (self.paint_chosen ^ mine) if add else mine
        if not add or not any(i != item["id"] for i, _ in self.paint_chosen):
            self.select([item])
        self.canvas.update()
        self.tell_inspector(item["id"])

    def tell_inspector(self, item=0):
        from editbrain_shell import painting as PT
        PT.inspector_choose(self.ctx._shell, item, sorted(s for i, s in self.paint_chosen if i == item))

    def follow_paint_choice(self, item, sids):
        """The Inspector's Paint section chose these strokes of `item`."""
        new = {(item, s) for s in sids}
        if new != self.paint_chosen:
            self.paint_chosen = new
            self.canvas.update()

    def set_stroke_frames(self, changes, label):
        """[(item id, stroke id, {"from", "to"})] kept as one undo step."""
        try:
            if changes:
                (iid, sid, fields), *more = changes
                self.ctx.engine.set_stroke(iid, sid, label=label, also=more, **fields)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"paint: {ex}")
        self.tell_inspector(changes[0][0] if changes else 0)


class StrokeDrawerCanvas:
    """The canvas's side: where the paint drawers are, drawing them, and the mouse in them."""

    def stroke_drawers(self):
        """[(track, top, height)] of the open paint drawers, under their lanes (and their
        keyframe drawers), scrolled."""
        o = self.owner
        out = []
        for t, top, lh in self.lanes():
            h = o.stroke_drawer_of(t)
            if h:
                out.append((t, top + lh + o.drawer_of(t), h))
        return out

    def stroke_drawer_at(self, y):
        if y < _tl(self).RULER_H:  # scrolled under the ruler: hidden there
            return None
        return next(((t, top, dh) for t, top, dh in self.stroke_drawers() if top <= y < top + dh), None)

    def row_px(self):
        return round(ROW * _tl(self).TEXT_K)

    def stroke_rows(self, data):
        """An item's rows, in the order they are painted: ("group", group) before its
        first stroke and its strokes straight after it, ("stroke", stroke) each."""
        strokes, groups = data.get("strokes") or [], {g["id"]: g for g in data.get("groups") or []}
        rows, seen = [], set()
        for s in strokes:
            g = s.get("group", 0)
            if g and g in groups:
                if g in seen:
                    continue
                seen.add(g)
                rows.append(("group", groups[g]))
                rows += [("stroke", x) for x in strokes if x.get("group", 0) == g]
            else:
                rows.append(("stroke", s))
        return rows

    def stroke_span(self, it, s):
        """A stroke's frames as sequence flicks [a, b), within its item."""
        a0, b0 = it["start"], it["start"] + it["dur"]
        a = a0 if s.get("from") is None else SP.time_of(it, s["from"])
        b = b0 if s.get("to") is None else SP.time_of(it, s["to"])
        return max(a0, min(a, b0)), max(a0, min(b, b0))

    def stroke_bars(self):
        """[(rect, kind, item, thing, (a, b))] of every bar and group bracket in sight:
        thing a stroke or a group, (a, b) its sequence flicks. Drawn, and hit."""
        o = self.owner
        TL = _tl(self)
        out = []
        rp = self.row_px()
        bar = round(BAR * TL.TEXT_K)
        lo, hi = self.flicks_at(TL.HEADER_W), self.flicks_at(self.width())
        for track, top, dh in self.stroke_drawers():
            y0 = top + 4 - o.paint_scroll.get(track["id"], 0)
            for it in o.painted_items(track):
                if it["start"] >= hi or it["start"] + it["dur"] <= lo:
                    continue
                data = o.strokes_of(it)
                if not data:
                    continue
                spans = {s["id"]: self.stroke_span(it, s) for s in data.get("strokes") or []}
                for i, (kind, thing) in enumerate(self.stroke_rows(data)):
                    y = y0 + i * rp
                    if kind == "group":
                        mine = [spans[x] for x in thing["strokes"] if x in spans]
                        if not mine:
                            continue
                        a, b = min(m[0] for m in mine), max(m[1] for m in mine)
                    else:
                        a, b = spans[thing["id"]]
                    x0, x1 = self.x_of(a), self.x_of(b)
                    if x1 - x0 < TICK_W:
                        c = (x0 + x1) / 2
                        x0, x1 = c - TICK_W / 2, c + TICK_W / 2
                    out.append((QtCore.QRectF(x0, y, x1 - x0, bar), kind, it, thing, (a, b), (track, top, dh)))
        return out

    def dragged_span(self, a, b, part, dt):
        """A bar's span as a drag of `dt` flicks on `part` ("start", "end", "body") leaves
        it: by whole frames, at least one long."""
        f = self.owner.frame_flicks()
        if part == "start":
            return min(a + dt, b - f), b
        if part == "end":
            return a, max(b + dt, a + f)
        return a + dt, b + dt

    def draw_stroke_drawers(self, p, t, w, h):
        o = self.owner
        TL = _tl(self)
        drawers = self.stroke_drawers()
        if not drawers:
            return
        held = self.held if self.held and self.held[0] == "strokes" else None
        moving = {}  # (item id, stroke id) -> its span as the drag leaves it
        if held is not None and held[5]:
            for iid, sid, a, b in held[3]:
                moving[(iid, sid)] = self.dragged_span(a, b, held[4], held[5])
        p.save()
        fm = QtGui.QFontMetrics(o.ctx.font("small"))
        p.setFont(o.ctx.font("small"))
        for track, top, dh in drawers:
            if top + dh < TL.RULER_H or top > h:
                continue
            p.fillRect(QtCore.QRectF(TL.HEADER_W, top, w - TL.HEADER_W, dh), t.color("window"))
            p.fillRect(QtCore.QRectF(TL.HEADER_W, top + dh - self.hair(), w - TL.HEADER_W, self.hair()), t.color("lane_edge"))
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        tag = None
        for r, kind, it, thing, (a, b), (track, top, dh) in self.stroke_bars():
            p.save()
            p.setClipRect(QtCore.QRectF(TL.HEADER_W, max(top, TL.RULER_H), w - TL.HEADER_W, top + dh - max(top, TL.RULER_H) - 1))
            if kind == "group":
                ids = thing["strokes"]
                if any((it["id"], x) in moving for x in ids):
                    spans = [moving.get((it["id"], x)) for x in ids if (it["id"], x) in moving]
                    r = QtCore.QRectF(self.x_of(min(s[0] for s in spans)), r.top(), self.x_of(max(s[1] for s in spans)) - self.x_of(min(s[0] for s in spans)), r.height())
                c = t.color("paint_group")
                p.setPen(QtGui.QPen(c, 1))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawLine(QtCore.QPointF(r.left(), r.bottom()), QtCore.QPointF(r.left(), r.top() + 3))
                p.drawLine(QtCore.QPointF(r.left(), r.top() + 3), QtCore.QPointF(r.right(), r.top() + 3))
                p.drawLine(QtCore.QPointF(r.right(), r.top() + 3), QtCore.QPointF(r.right(), r.bottom()))
                text = thing["name"] + (" · follows a track" if thing.get("follows") else "") + (" (hidden)" if thing.get("hidden") else "")
                tw = fm.horizontalAdvance(text) + 8
                box = QtCore.QRectF(r.left() + 6, r.top() - 1, min(tw, max(0.0, r.width() - 12)) if r.width() > 24 else tw, fm.height())
                p.fillRect(box, t.color("window"))
                p.setPen(c)
                p.drawText(box.adjusted(4, 0, 0, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, fm.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, int(box.width() - 4)))
                p.restore()
                continue
            key = (it["id"], thing["id"])
            if key in moving:
                na, nb = moving[key]
                x0, x1 = self.x_of(na), self.x_of(nb)
                if x1 - x0 < TICK_W:
                    c_ = (x0 + x1) / 2
                    x0, x1 = c_ - TICK_W / 2, c_ + TICK_W / 2
                r = QtCore.QRectF(x0, r.top(), x1 - x0, r.height())
                if tag is None:
                    tag = (r, thing, it, na, nb, held[4])
            col = t.color(f"paint_{thing['tool']}") if f"paint_{thing['tool']}" in t.colors else t.color("info")
            name = f"{tool_title(thing['tool'])} {thing['id']}" + (" · " + TX.tr("whole item") if thing.get("whole_item") else "")
            if thing.get("hidden"):
                p.setPen(QtGui.QPen(t.color("text_dim"), 1, QtCore.Qt.PenStyle.DashLine))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
                ink = t.color("text_dim")
            else:
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(r, 2, 2)
                ink = t.color("window")
            if key in o.paint_chosen:
                p.setPen(QtGui.QPen(t.color("selected"), 1.5))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 2, 2)
            if r.width() > fm.horizontalAdvance("Clone 9") * 0.6:
                p.setPen(ink)
                p.drawText(r.adjusted(4, 0, -2, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, fm.elidedText(name, QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 6)))
            p.restore()
        if tag is not None:
            r, s, it, na, nb, part = tag
            f = o.frame_flicks()
            if part == "start":
                text = TX.tr("{stroke}: from {timecode}", stroke=f"{tool_title(s['tool'])} {s['id']}", timecode=o.timecode(round(na / f)))
            elif part == "end":
                text = TX.tr("{stroke}: to {timecode}", stroke=f"{tool_title(s['tool'])} {s['id']}", timecode=o.timecode(round(nb / f) - 1))
            else:
                text = TX.tr("{stroke}: {first} to {last}", stroke=f"{tool_title(s['tool'])} {s['id']}", first=o.timecode(round(na / f)), last=o.timecode(round(nb / f) - 1))
            n = round((nb - na) / f)
            text += f" ({n} frame{'s' if n != 1 else ''})"
            tw = fm.horizontalAdvance(text) + 12
            x = r.right() + 8 if part != "start" else r.left() - 8 - tw
            box = QtCore.QRectF(max(TL.HEADER_W + 2, min(x, w - tw - 2)), r.top() - 2, tw, fm.height() + 4)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("window", 230))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(t.color("text_bright"))
            p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def draw_stroke_drawer_headers(self, p, t, fm, h):
        """Each open paint drawer's header: PAINT and how many strokes."""
        o = self.owner
        TL = _tl(self)
        for track, top, dh in self.stroke_drawers():
            if top + dh < TL.RULER_H or top > h:
                continue
            p.fillRect(QtCore.QRectF(0, top, TL.HEADER_W, dh), t.color("window"))
            p.fillRect(QtCore.QRectF(0, top + dh - self.hair(), TL.HEADER_W, self.hair()), t.color("edge"))
            n = sum(painted(it) for it in o.painted_items(track))
            p.setPen(t.color("text_dim"))
            x = TL.SOURCE_W + 6
            p.drawText(QtCore.QRectF(x, top + 2, TL.HEADER_W - x - 4, fm.height()), QtCore.Qt.AlignmentFlag.AlignVCenter, "PAINT")
            p.drawText(QtCore.QRectF(x, top + 2 + fm.height(), TL.HEADER_W - x - 4, fm.height()), QtCore.Qt.AlignmentFlag.AlignVCenter,
                       f"{n} stroke{'s' if n != 1 else ''}")

    def paint_brush_mark(self, p, r, colour):
        """The paint drawer's button's mark: a small brush, slanting up to the right."""
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setPen(QtGui.QPen(colour, 1.1))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        s = r.width()
        x, y = r.left(), r.top()
        path = QtGui.QPainterPath(QtCore.QPointF(x + s * 0.22, y + s * 0.8))
        for fx, fy in ((0.3, 0.58), (0.66, 0.22), (0.8, 0.36), (0.44, 0.72), (0.22, 0.8)):
            path.lineTo(QtCore.QPointF(x + s * fx, y + s * fy))
        p.drawPath(path)
        p.restore()

    def stroke_drawer_edge(self, pos):
        """The paint drawer whose foot is under the mouse in the header column: (track, height)."""
        TL = _tl(self)
        if pos.x() >= TL.HEADER_W or pos.y() < TL.RULER_H:
            return None
        for track, top, dh in self.stroke_drawers():
            if abs(pos.y() - (top + dh)) <= TL.EDGE:
                return track, dh
        return None

    def stroke_hit(self, pos):
        """What is under the mouse in a paint drawer: (kind, item, thing, part, span) with
        part "start", "end" or "body"; None off every bar."""
        for r, kind, it, thing, span, _ in reversed(self.stroke_bars()):
            grab = r.adjusted(-END_PX, -2, END_PX, 2)
            if not grab.contains(pos):
                continue
            if kind == "group":
                return kind, it, thing, "body", span
            if r.width() >= 2 * END_PX + 4 or abs(pos.x() - r.right()) < abs(pos.x() - r.left()):
                if abs(pos.x() - r.right()) <= END_PX:
                    return kind, it, thing, "end", span
                if abs(pos.x() - r.left()) <= END_PX:
                    return kind, it, thing, "start", span
            elif abs(pos.x() - r.left()) <= END_PX:
                return kind, it, thing, "start", span
            if r.adjusted(0, -2, 0, 2).contains(pos):
                return kind, it, thing, "body", span
            return kind, it, thing, "end" if pos.x() > r.center().x() else "start", span
        return None

    def stroke_cursor(self, pos):
        """The mouse over a paint drawer (or its foot): its cursor set, True."""
        TL = _tl(self)
        if self.stroke_drawer_edge(pos) is not None:
            self.setCursor(QtCore.Qt.CursorShape.SizeVerCursor)
            return True
        if pos.x() < TL.HEADER_W or self.stroke_drawer_at(pos.y()) is None:
            return False
        hit = self.stroke_hit(pos)
        if hit is None:
            self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        elif hit[3] in ("start", "end"):
            self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(QtCore.Qt.CursorShape.SizeAllCursor)
        return True

    def stroke_press(self, pos, e):
        """A press in a paint drawer or at its foot: taken (True), or not."""
        o = self.owner
        TL = _tl(self)
        if (edge := self.stroke_drawer_edge(pos)) is not None:
            self.held = ("paint_h", edge[0]["id"], pos.y(), edge[1])
            return True
        if self.stroke_drawer_at(pos.y()) is None:
            return False
        if pos.x() < TL.HEADER_W:
            return True
        add = bool(e.modifiers() & (QtCore.Qt.KeyboardModifier.ShiftModifier | QtCore.Qt.KeyboardModifier.ControlModifier))
        hit = self.stroke_hit(pos)
        if hit is None:
            if not add and o.paint_chosen:
                o.paint_chosen = set()
                o.tell_inspector()
            self.update()
            return True
        kind, it, thing, part, span = hit
        data = o.strokes_of(it) or {}
        by_id = {s["id"]: s for s in data.get("strokes") or []}
        if kind == "group":
            ids = [x for x in thing["strokes"] if x in by_id]
        elif (it["id"], thing["id"]) in o.paint_chosen and part == "body":
            ids = [s for i, s in o.paint_chosen if i == it["id"] and s in by_id]
        else:
            ids = [thing["id"]]
        if kind == "stroke" and (add or (it["id"], thing["id"]) not in o.paint_chosen):
            o.choose_strokes(it, [thing["id"]], add=add)
        elif kind == "group" and not add:
            o.choose_strokes(it, ids)
        # What a drag moves: (item id, stroke id, a, b) each, as it began; the whole item's
        # strokes (an end not set) stay as they are when the middle is dragged.
        moving = []
        for sid in ids:
            s = by_id[sid]
            if part == "body" and (s.get("from") is None or s.get("to") is None):
                continue
            a, b = self.stroke_span(it, s)
            moving.append((it["id"], sid, a, b))
        self.held = ("strokes", pos, it, moving, part, 0, kind, thing["id"], add)
        self.update()
        return True

    def stroke_move(self, pos, e):
        o = self.owner
        h = self.held
        if not h or h[0] not in ("paint_h", "strokes"):
            return False
        if h[0] == "paint_h":
            _, tid, y0, h0 = h
            o.set_stroke_drawer_height(tid, h0 + pos.y() - y0, keep=False)
            return True
        _, p0, it, moving, part, dt0, kind, _, _ = h
        if not moving or (dt0 == 0 and abs(pos.x() - p0.x()) < DRAG_PX):
            return True
        f = o.frame_flicks()
        dt = round((pos.x() - p0.x()) * o.fpp / f) * f
        # Catching on the playhead: the end dragged (or the start) lands on its frame.
        ph = o.playhead_flicks()
        if ph is not None and moving:
            _, _, a, b = moving[0]
            edge_now = (b if part == "end" else a) + dt
            target = ph + f if part == "end" else ph
            if abs(self.x_of(edge_now) - self.x_of(target)) <= o.snap_px:
                dt = target - (b if part == "end" else a)
        self.held = (*h[:5], dt, *h[6:])
        self.update()
        return True

    def stroke_release(self, pos, e):
        o = self.owner
        h = self.held
        if not h or h[0] not in ("paint_h", "strokes"):
            return False
        self.held = None
        if h[0] == "paint_h":
            o.keep_stroke_drawers()
            return True
        _, p0, it, moving, part, dt, kind, clicked, add = h
        if dt:
            changes = []
            for iid, sid, a, b in moving:
                na, nb = self.dragged_span(a, b, part, dt)
                fields = {}
                if part in ("start", "body"):
                    fields["from"] = int(round(SP.source_at(it, na)))
                if part in ("end", "body"):
                    fields["to"] = int(round(SP.source_at(it, nb)))
                changes.append((iid, sid, fields))
            label = {"start": TX.tr("Stroke starts earlier") if dt < 0 else TX.tr("Stroke starts later"), "end": TX.tr("Stroke lengthened") if dt > 0 else TX.tr("Stroke shortened"),
                     "body": TX.tr("Move strokes") if kind == "group" or len(moving) > 1 else TX.tr("Move stroke")}[part]
            o.set_stroke_frames(changes, label)
        elif kind == "stroke" and not add and o.paint_chosen != {(it["id"], clicked)}:
            o.choose_strokes(it, [clicked])  # a click (no drag) on one of several chosen: that one alone
        self.update()
        return True

    def stroke_double(self, pos):
        """A double-click on a stroke: the playhead to its first frame, the paint tools out."""
        o = self.owner
        if pos.x() < _tl(self).HEADER_W or self.stroke_drawer_at(pos.y()) is None:
            return False
        hit = self.stroke_hit(pos)
        self.held = None
        if hit is None:
            return True
        kind, it, thing, part, (a, b) = hit
        o.seek_to(a)
        from editbrain_shell import painting as PT
        o.choose_strokes(it, thing["strokes"] if kind == "group" else [thing["id"]])
        m = PT.show(o.ctx._shell, it["id"])
        if m is not None and kind == "stroke":
            m.chosen = thing["id"]
        return True

    def stroke_wheel(self, e):
        """The wheel over a paint drawer with more strokes than it shows: scrolled in it."""
        o = self.owner
        d = self.stroke_drawer_at(e.position().y())
        if d is None or e.modifiers() or e.position().x() < _tl(self).HEADER_W:
            return False
        track, top, dh = d
        rows = 0
        for it in o.painted_items(track):
            data = o.strokes_of(it)
            if data:
                rows = max(rows, len(self.stroke_rows(data)))
        most = max(0, rows * self.row_px() + 8 - dh)
        if most == 0:
            return False
        now = o.paint_scroll.get(track["id"], 0)
        o.paint_scroll[track["id"]] = int(min(most, max(0, now - e.angleDelta().y() / 120 * self.row_px() * 2)))
        self.update()
        return True

    def stroke_menu(self, pos):
        """A paint drawer's right-click menu."""
        o = self.owner
        d = self.stroke_drawer_at(pos.y())
        if d is None:
            return None
        track = d[0]
        hit = self.stroke_hit(pos) if pos.x() >= _tl(self).HEADER_W else None
        if hit is not None and hit[0] == "stroke" and (hit[1]["id"], hit[2]["id"]) not in o.paint_chosen:
            o.choose_strokes(hit[1], [hit[2]["id"]])
        M = _tl(self).M
        m = M.Menu(o.ctx, "timeline.paint", TX.tr("Paint"), help="task/paint", thing={"track": track["id"]})
        none = None if o.paint_chosen else TX.tr("no strokes are chosen")
        m.command("paint.extend_here", TX.tr("Extend the chosen strokes to the playhead"), why=none)
        m.command("timeline.remove_strokes", why=none)
        m.sep()
        m.command("paint.window", TX.tr("Paint on the monitor"))
        m.command("timeline.paint_drawers", TX.tr("Close this paint drawer"), track=track["id"])
        m.command("timeline.paint_drawers_close", TX.tr("Close every paint drawer"))
        return m
