"""Masks on the record monitor (docs/compositing-audio-spec.md, step 5): the Inspector's chosen mask shown over the picture by the engine
(SetMaskEditing), and the mouse drawing and changing it through the engine's mask session
(BeginMaskEdit, UpdateMaskEdit, CommitMaskEdit). The shell works out no shape: it sends
where the pointer is on the canvas, and finds what it is over from where the engine says
the mask is drawn ("drawn" in each reply).

The tools (the monitor's header while a mask is shown): Select (drag a point, a handle or
an edge; inside moves the whole shape, Ctrl scales it; just outside turns it; a corner of
a rectangle or ellipse resizes it; Alt-click a point makes it smooth or a corner;
double-click an edge puts a point there), Add point (click an edge), Pen (click a point
at a time, drag to pull its handles; click the first point, or Enter, to close it),
Rectangle and Ellipse (drag a box), Feather (drag an edge out or in; Alt on a point, that
point's own). Delete takes out the chosen point; Esc drops a shape being drawn, else puts
the tools away. Each drag is played as it goes and kept as one undo step.

Auto mask (step 6, an automatic mask): click the object and
the model makes its matte on that frame at once (SegmentAt; a new automatic mask if the
chosen one isn't); more clicks refine it, Alt-click marks what isn't the object, a click
on a click takes it away. Propagate (beside the tools while Auto mask is chosen) follows it
over the range chosen, Marks, Item or Shot, in the background (StartPass, kind segment),
saying roughly how long; where it drifts, click again there and propagate: it goes from
that frame both ways only as far as the clicks either side. Under the production's AI
policy None the tool is off, saying why."""

import math

from PySide6 import QtCore

from editbrain import text as TX

from .actions import action
from .titles import HANDLE, ROTATE, dist

TOOLS = [("select", TX.tr_later("Select")), ("add", TX.tr_later("Add point")), ("pen", TX.tr_later("Pen")), ("rectangle", TX.tr_later("Rectangle")),
         ("ellipse", TX.tr_later("Ellipse")), ("feather", TX.tr_later("Feather")), ("auto", TX.tr_later("Auto mask"))]
RANGES = [("marks", TX.tr_later("Marks")), ("item", TX.tr_later("Item")), ("shot", TX.tr_later("Shot"))]
MODEL_PREF, MEMORY_PREF = "segment.model", "segment.memory_gb"
AI_OFF = TX.tr_later("This production's AI setting is None, so automatic masks are off. Frozen ones still play.")
VIEWS = [("composite", TX.tr_later("Picture")), ("matte", TX.tr_later("Matte")), ("matte_overlay", TX.tr_later("Over"))]
EDGE_REACH = 5  # screen pixels from an edge that take it


def near_polyline(pts, p):
    """The distance from p to polyline `pts`."""
    best = math.inf
    for a, b in zip(pts, pts[1:]):
        ab = (b[0] - a[0], b[1] - a[1])
        l2 = ab[0] ** 2 + ab[1] ** 2
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / l2))
        best = min(best, dist(p, (a[0] + ab[0] * t, a[1] + ab[1] * t)))
    return best


def inside_ring(ring, p):
    """Whether p is inside closed polyline `ring` (non-zero winding)."""
    w = 0
    n = len(ring)
    for k in range(n):
        a, b = ring[k], ring[(k + 1) % n]
        cross = (b[0] - a[0]) * (p[1] - a[1]) - (p[0] - a[0]) * (b[1] - a[1])
        if a[1] <= p[1] < b[1] and cross > 0:
            w += 1
        elif b[1] <= p[1] < a[1] and cross < 0:
            w -= 1
    return w != 0


class Showing:
    """The Inspector's chosen mask (or a new one being drawn) on the record monitor."""

    role = "record"

    def __init__(self, sh, item, source):
        self.sh, self.e = sh, sh.engine
        self.item, self.source = item, source
        self.tool = "select" if source else "pen"
        self.range = "item"
        self.pass_id = 0  # a propagation running
        self.progress = None  # its (done, total)
        self.looking = False  # a quick look asked for, not yet made
        self.watch = QtCore.QTimer()
        self.watch.setInterval(400)
        self.watch.timeout.connect(self.follow_auto)
        self.pen_kind = "spline"  # what the pen draws: a spline, or a polygon
        self.onion = False
        self.auto_key = False
        self.auto_key_set = False  # the user has said, not the shape's keys
        self.view = "composite"
        self.drawn = None
        self.chosen = -1  # the point last clicked
        self.drag = None
        self.drawing = None  # a new shape being drawn (the pen, a box): its session's reply
        self.canvas = tuple(self.e.compositing(item)["canvas"])
        self.refresh()

    # What the engine shows.

    def refresh(self):
        """The mask shown again (the playhead moved, it changed): where it is drawn."""
        if self.drawing is not None or self.drag is not None:
            return
        if self.source:
            r = self.e.set_mask_editing(self.item, self.source, monitor=self.role, onion=self.onion)
            self.drawn = r.get("drawn")
            if self.drawn and self.drawn.get("kind") in ("auto", "media") and self.tool != "auto":
                self.tool = "auto"
            if self.drawn and not self.auto_key_set:
                self.auto_key = bool(self.drawn.get("keyed"))
        else:
            self.e.set_mask_editing(0, monitor=self.role)
            self.drawn = None
        changed(self.sh)

    def end(self):
        self.watch.stop()
        if self.drawing is not None or self.drag is not None:
            try:
                self.e.cancel_mask_edit()
            except Exception:  # noqa: BLE001
                pass
        self.drawing = self.drag = None
        try:
            self.e.set_mask_editing(0, monitor=self.role)
            if self.view != "composite":
                self.e.set_matte_view(0, "composite", monitor=self.role)
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"mask: {err}")
        if getattr(self.sh, "mask_show", None) is self:
            self.sh.mask_show = None
        changed(self.sh)

    def set_tool(self, tool):
        if self.drawing is not None:
            self.cancel()
        self.tool = tool
        changed(self.sh)

    def set_onion(self, on):
        self.onion = bool(on)
        self.refresh()

    def set_auto_key(self, on):
        self.auto_key, self.auto_key_set = bool(on), True
        changed(self.sh)

    def set_view(self, view):
        self.view = view
        self.e.set_matte_view(self.item if view != "composite" else 0, view, monitor=self.role)
        changed(self.sh)

    # Auto: an automatic mask.

    def ai_on(self):
        try:
            return self.e.ai_policy().get("level", "services") != "none"
        except Exception:  # noqa: BLE001
            return True

    def matte(self):
        return self.e.matte(self.item)

    def auto_row(self, m=None):
        """The shown automatic mask's GetMatte row (None if it isn't one)."""
        m = m or self.matte()
        return next((x for x in m.get("sources") or [] if x["id"] == self.source and x["kind"] in ("auto", "media")), None)

    def settings(self):
        """The model and the card memory it may use (Settings ▸ Generative AI)."""
        prefs = self.e.preferences("segment.")
        model = prefs.get(MODEL_PREF) or "small"
        try:
            memory = float(prefs.get(MEMORY_PREF) or 4)
        except (TypeError, ValueError):
            memory = 4.0
        return model, memory

    def to_share(self, p):
        """Canvas point p as shares of the shown picture (its corners from the engine)."""
        pic = (self.drawn or {}).get("picture")
        if not pic:
            return None
        (x0, y0), (x1, y1), (x2, y2) = pic
        ax, ay, bx, by = x1 - x0, y1 - y0, x2 - x0, y2 - y0
        det = ax * by - ay * bx
        if abs(det) < 1e-9:
            return None
        dx, dy = p[0] - x0, p[1] - y0
        return (dx * by - dy * bx) / det, (ax * dy - ay * dx) / det

    def auto_click(self, p, k, out):
        """A click with Auto: on a click, it taken away; else one more (`out`: not the
        object). A new automatic mask first if the shown one isn't."""
        if not self.ai_on():
            self.sh.say(TX.tr(AI_OFF))
            return
        row = self.auto_row()
        new = row is None or row["kind"] != "auto"  # no automatic mask shown: this click makes one
        d = self.drawn or {}
        frame = d.get("frame", -1)
        if frame is None or frame < 0:
            self.sh.say(TX.tr("mask: the playhead isn't on this item"))
            return
        row = {} if new else row
        clicks = next((q["clicks"] for q in (row.get("auto") or {}).get("prompts") or [] if q["frame"] == frame), [])
        clicks = [list(c) for c in clicks]
        near = next((i for i, c in enumerate(d.get("clicks") or []) if dist(p, c[:2]) <= HANDLE * k), None)
        if near is not None and near < len(clicks):
            clicks.pop(near)
        else:
            at = self.to_share(p)
            if at is None or not (0 <= at[0] <= 1 and 0 <= at[1] <= 1):
                self.sh.say(TX.tr("mask: click on the picture"))
                return
            clicks.append([round(at[0], 5), round(at[1], 5), 0 if out else 1])
        model, memory = self.settings()
        try:
            r = self.e.segment_at(self.item, 0 if new else self.source, frame, clicks, model=model, memory_gb=memory,
                                  label=TX.tr("Automatic mask click") if clicks else TX.tr("Automatic mask clicks taken away"))
        except Exception as err:  # noqa: BLE001  (refused: said)
            self.sh.say(f"mask: {err}")
            return
        if new:
            self.source = r["source"]
            self.refresh()
            inspector_follow(self.sh, choose=self.source)
        self.looking = bool(r.get("pending"))
        self.refresh()
        self.watch.start()
        inspector_follow(self.sh)

    def span(self, which=None):
        """The clip file's frames the range covers: (first, last), or None (GetShot's)."""
        from . import tracking_monitor as TR
        sh = TR.shot(self.e, self.role)
        if not sh or sh.get("item") != self.item:
            return None
        which = which or self.range
        if which == "item":
            return sh["first"], sh["last"]
        if which == "shot":
            return 0, max(0, (sh.get("frames") or 1) - 1)
        return tuple(sh["marked"]) if sh.get("marked") else None

    def estimate(self):
        """Roughly how long propagating the range takes, in words ("" if it can't say)."""
        sp = self.span()
        if sp is None:
            return ""
        model, _ = self.settings()
        try:
            fps = next((m["fps"] for m in self.matte().get("models") or [] if m["model"] == model), 10.0)
        except Exception:  # noqa: BLE001
            fps = 10.0
        secs = 3 + (sp[1] - sp[0] + 1) / max(fps, 0.1)
        return f"about {round(secs)} s" if secs < 90 else f"about {round(secs / 60)} min"

    def propagate(self):
        """The shown automatic mask followed over the range, in the background."""
        if not self.ai_on():
            self.sh.say(TX.tr(AI_OFF))
            return
        sp = self.span()
        if sp is None:
            self.sh.say(TX.tr("mask: no frames to propagate over: set marks on the record monitor first") if self.range == "marks"
                        else TX.tr("mask: no frames to propagate over: put the playhead on the item"))
            return
        model, memory = self.settings()
        try:
            self.pass_id = self.e.start_pass("segment", 0, sp[0], sp[1], item=self.item, params={"item": self.item, "source": self.source, "model": model, "memory_gb": memory})
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"mask: {err}")
            return
        self.progress = (0, sp[1] - sp[0] + 1)
        self.watch.start()
        changed(self.sh)

    def stop(self):
        if self.pass_id:
            try:
                self.e.stop_pass(self.pass_id)
            except Exception:  # noqa: BLE001
                pass

    def follow_auto(self):
        """While a quick look or a propagation is going: what it has done, shown."""
        busy = False
        if self.pass_id:
            p = next((x for x in self.e.passes() if x["id"] == self.pass_id), None)
            if p is None or p["state"] not in ("running", "held"):
                if p is not None and p["state"] == "failed":
                    self.sh.say(TX.tr("mask: propagating stopped: {note}", note=p.get("note")))
                self.pass_id, self.progress = 0, None
                timeline_live(self.sh, self.item, [])
                self.refresh()
                inspector_follow(self.sh)
            else:
                self.progress = (p["done"], p["total"])
                busy = True
                row = self.auto_row() or {}
                timeline_live(self.sh, self.item, live_spans((row.get("auto") or {}).get("going")))
        if self.looking:
            row = self.auto_row() or {}
            if not (row.get("auto") or {}).get("pending"):
                self.looking = False
                problem = self.matte().get("problem")
                if problem and not ((row.get("auto") or {}).get("done")):
                    self.sh.say(f"mask: {problem}")
                self.refresh()
            else:
                busy = True
        changed(self.sh)
        if not busy:
            self.watch.stop()

    def note(self):
        """What the header says beside Propagate: how far it has got, or the frame's clicks."""
        if self.progress:
            return TX.tr("Propagating: {done} of {total} frames", done=self.progress[0], total=self.progress[1])
        if self.looking:
            return TX.tr("Looking…")
        d = self.drawn or {}
        if d.get("kind") == "media":
            return TX.tr("Frozen: plays without the model")
        cl = d.get("clicks") or []
        if d.get("kind") != "auto":
            return TX.tr("Click the object")
        n_in = sum(1 for c in cl if c[2] > 0.5)
        n_out = len(cl) - n_in
        said = (TX.tr("{n_in} in, {n_out} out", n_in=n_in, n_out=n_out) if n_out else TX.tr("{n_in} in", n_in=n_in)) if cl else TX.tr("click the object")
        return TX.tr("Frame {frame}", frame=d.get("frame", 0)) + f" · {said}"

    # A session.

    def begin(self, source, kind="spline"):
        return self.e.begin_mask_edit(self.item, source, kind=kind, monitor=self.role, auto_key=self.auto_key)

    def step(self, gesture, p, index=-1, which="", begin=False, value=0.0):
        r = self.e.update_mask_edit(gesture, float(p[0]), float(p[1]), index=index, which=which, begin=begin, value=value)
        self.drawn = r.get("drawn") or self.drawn
        return r

    def commit(self):
        r = self.e.commit_mask_edit()
        self.drawn = r.get("drawn") or self.drawn
        return r

    def cancel(self):
        try:
            self.e.cancel_mask_edit()
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"mask: {err}")
        self.drawing = self.drag = None
        self.refresh()

    def one(self, gesture, p=(0.0, 0.0), **kw):
        """A gesture in a session of its own: one undo step."""
        self.begin(self.source)
        try:
            self.step(gesture, p, begin=True, **kw)
            self.commit()
        except Exception:
            self.e.cancel_mask_edit()
            raise
        self.refresh()
        inspector_follow(self.sh)

    def finished(self, r):
        """A new shape closed: it is the chosen mask now, Select the tool."""
        self.drawing = None
        sid = int(json_source(r).get("id", 0))
        if sid:
            self.source = sid
            self.tool = "select"
        self.refresh()
        inspector_follow(self.sh, choose=sid)

    # The mouse.

    def to_canvas(self, w, pos):
        """A point in the picture widget as canvas pixels, and canvas pixels a screen pixel."""
        cw, ch = self.canvas
        dpr = w.devicePixelRatioF()
        W, H = w.width() * dpr, w.height() * dpr
        s = min(W / cw, H / ch)
        x, y = (W - cw * s) / 2, (H - ch * s) / 2
        return ((pos.x() * dpr - x) / s, (pos.y() * dpr - y) / s), dpr / s

    def hit(self, p, k):
        """What of the shown mask is under canvas point p: ("handle", i, "in"|"out"),
        ("point", i), ("corner", i), ("edge", i), ("inside",), ("rotate",) or None."""
        d = self.drawn
        if not d:
            return None
        for side in ("in", "out"):
            for i, h in enumerate(d.get(side) or []):
                if h is not None and dist(p, h) <= HANDLE * k:
                    return ("handle", i, side)
        for i, q in enumerate(d.get("points") or []):
            if dist(p, q) <= HANDLE * k:
                return ("point", i)
        for i, q in enumerate(d.get("corners") or []):
            if dist(p, q) <= HANDLE * k:
                return ("corner", i)
        for i, e in enumerate(d.get("edges") or []):
            if near_polyline(e, p) <= EDGE_REACH * k:
                return ("edge", i)
        ring = d.get("outline") or []
        if len(ring) >= 3 and inside_ring(ring, p):
            return ("inside",)
        if len(ring) >= 3 and near_polyline(ring + ring[:1], p) <= ROTATE * k:
            return ("rotate",)
        return None

    CURSORS = {"handle": QtCore.Qt.CursorShape.CrossCursor, "point": QtCore.Qt.CursorShape.CrossCursor, "corner": QtCore.Qt.CursorShape.SizeFDiagCursor,
               "edge": QtCore.Qt.CursorShape.SizeAllCursor, "inside": QtCore.Qt.CursorShape.SizeAllCursor, "rotate": QtCore.Qt.CursorShape.PointingHandCursor}

    def mouse(self, w, ev):
        """A mouse event on the picture: True if the mask's."""
        Ty = QtCore.QEvent.Type
        t = ev.type()
        if self.sh.monitor_states[self.role].moving:
            return False
        M = QtCore.Qt.KeyboardModifier
        mods = ev.modifiers()
        p, k = self.to_canvas(w, ev.position())
        left = QtCore.Qt.MouseButton.LeftButton
        if self.tool == "auto":
            if t == Ty.MouseMove:
                w.setCursor(QtCore.Qt.CursorShape.CrossCursor)
                return True
            if t == Ty.MouseButtonPress and ev.button() == left:
                self.auto_click(p, k, bool(mods & M.AltModifier))
                return True
            return t in (Ty.MouseButtonRelease, Ty.MouseButtonDblClick)
        if t == Ty.MouseMove and self.drag is None and self.drawing is None:
            h = self.hit(p, k) if self.tool in ("select", "add", "feather") else None
            if h is not None and h[0] in self.CURSORS:
                w.setCursor(self.CURSORS[h[0]])
            elif self.tool in ("pen", "rectangle", "ellipse"):
                w.setCursor(QtCore.Qt.CursorShape.CrossCursor)
            else:
                w.unsetCursor()
            return self.tool != "select"
        if ev.button() not in (left, QtCore.Qt.MouseButton.NoButton):
            return False
        alt = bool(mods & M.AltModifier)
        if t == Ty.MouseButtonDblClick:
            h = self.hit(p, k)
            if self.tool == "select" and h is not None and h[0] == "edge":
                self.one("add_point", p)
                return True
            return self.drag is not None or self.drawing is not None
        if self.tool == "pen":
            return self.pen(t, p, k)
        if self.tool in ("rectangle", "ellipse"):
            return self.box(t, p, k)
        if t == Ty.MouseButtonPress:
            h = self.hit(p, k)
            if self.tool == "add":
                if h is not None and h[0] in ("edge", "point"):
                    self.one("add_point", p)
                    return True
                return False
            if self.tool == "feather":
                if h is None:
                    return False
                index = h[1] if alt and h[0] == "point" else -1
                self.drag = {"gesture": "feather", "index": index, "which": "", "at": p, "k": k, "moved": False, "hit": h}
                return True
            if h is None:
                return False
            kind = h[0]
            if kind == "point" and alt:
                self.chosen = h[1]
                self.one("toggle_smooth", index=h[1])
                return True
            gesture, index, which = {
                "handle": ("move_handle", h[1] if kind == "handle" else -1, h[2] if kind == "handle" else ""),
                "point": ("move_point", h[1] if kind == "point" else -1, ""),
                "corner": ("resize", -1, ""),
                "edge": ("drag_edge", h[1] if kind == "edge" else -1, ""),
                "inside": ("scale" if mods & M.ControlModifier else "move_whole", -1, ""),
                "rotate": ("rotate", -1, ""),
            }[kind]
            if kind == "edge" and self.drawn and self.drawn.get("kind") not in ("spline", "polygon"):
                gesture = "move_whole"
            if kind == "point":
                self.chosen = h[1]
            self.drag = {"gesture": gesture, "index": index, "which": which, "at": p, "k": k, "moved": False, "hit": h}
            return True
        if t == Ty.MouseMove and self.drag is not None:
            d = self.drag
            if not d["moved"] and dist(p, d["at"]) < 2 * d["k"]:
                return True
            if not d["moved"]:
                d["moved"] = True
                self.begin(self.source)
                self.step(d["gesture"], d["at"], index=d["index"], which=d["which"], begin=True)
            self.step(d["gesture"], p, index=d["index"], which=d["which"])
            return True
        if t == Ty.MouseButtonRelease and self.drag is not None:
            d, self.drag = self.drag, None
            if d["moved"]:
                self.commit()
                inspector_follow(self.sh)
            self.refresh()
            return True
        return False

    def pen(self, t, p, k):
        """The pen: a point a click (dragged, its handles pulled out); the first point
        clicked again closes the shape."""
        Ty = QtCore.QEvent.Type
        if t == Ty.MouseButtonPress:
            if self.drawing is None:
                self.drawing = self.begin(0, self.pen_kind)
            pts = (self.drawn or {}).get("points") or []
            if self.drawing is not None and len(pts) >= 3 and dist(p, pts[0]) <= HANDLE * k:
                self.close()
                return True
            r = self.step("add_point", p, begin=True)
            self.drag = {"gesture": "add_point", "index": r.get("index", -1), "at": p, "k": k, "moved": False}
            return True
        if t == Ty.MouseMove and self.drag is not None:
            d = self.drag
            if not d["moved"] and dist(p, d["at"]) < 2 * d["k"]:
                return True
            d["moved"] = True
            self.step("add_point", p, index=d["index"])
            return True
        if t == Ty.MouseButtonRelease:
            self.drag = None
            return True
        return False

    def close(self):
        """The shape being drawn closed and kept (3 points at least)."""
        if self.drawing is None:
            return
        pts = (self.drawn or {}).get("points") or []
        if len(pts) < 3:
            self.sh.say(TX.tr("mask: a shape needs 3 points"))
            return
        self.finished(self.commit())

    def box(self, t, p, k):
        """A rectangle or ellipse dragged out from the press."""
        Ty = QtCore.QEvent.Type
        if t == Ty.MouseButtonPress:
            self.drawing = self.begin(0, self.tool)
            self.drag = {"at": p, "k": k, "moved": False}
            self.step("box", p, begin=True)
            return True
        if t == Ty.MouseMove and self.drag is not None:
            self.drag["moved"] = self.drag["moved"] or dist(p, self.drag["at"]) >= 2 * self.drag["k"]
            self.step("box", p)
            return True
        if t == Ty.MouseButtonRelease and self.drag is not None:
            d, self.drag = self.drag, None
            if d["moved"]:
                self.finished(self.commit())
            else:
                self.cancel()
            return True
        return False

    def key(self, ev):
        """Delete, Enter and Esc on the picture: True if the mask's."""
        K = QtCore.Qt.Key
        if ev.key() == K.Key_Escape:
            if self.drawing is not None:
                self.cancel()
            else:
                self.end()
            return True
        if ev.key() in (K.Key_Return, K.Key_Enter) and self.drawing is not None:
            self.close()
            return True
        if ev.key() in (K.Key_Delete, K.Key_Backspace) and self.drawing is None and self.chosen >= 0:
            try:
                self.one("remove_point", index=self.chosen)
            except Exception as err:  # noqa: BLE001  (refused: said)
                self.sh.say(f"mask: {err}")
            self.chosen = -1
            return True
        return False


def item_marks(e, it, live=None):
    """An item's automatic masks on the timeline, in sequence flicks: (ticks at each
    clicked frame, spans [from, to) of frames done: runs, frozen ones, and `live`, a
    propagation going's so far (file frames)). None with none. When each file frame
    plays is the engine's to say (speed.frame_times)."""
    from . import speed as SP
    pics = (it.get("props") or {}).get("editbrain.matte_pictures") or {}
    src = it.get("source") if isinstance(it.get("source"), dict) else {}
    clip = (src.get("Clip") or {}).get("clip")
    if not (pics or live) or not clip:
        return None
    ticks, spans = [], list(live or [])
    for ent in pics.values():
        if ent.get("file"):
            spans.append((ent.get("first", 0), ent.get("first", 0) + ent.get("frames", 0) - 1))
            continue
        ticks += [q["frame"] for q in ent.get("prompts") or []]
        spans += [(min(r["from"], r["to"]), max(r["from"], r["to"])) for r in ent.get("runs") or []]
    try:
        at = SP.frame_times(it, ticks + [f for a, b in spans for f in (a, b + 1)], e)
    except Exception:  # noqa: BLE001  (no picture file)
        return None
    n = len(ticks)
    return at[:n], [(at[n + 2 * k], at[n + 2 * k + 1]) for k in range(len(spans))]


def live_spans(going):
    """A propagation going's frames done so far (file frames): from its seed on to where
    it is, then back."""
    if not going or not going.get("done"):
        return []
    a, b, seed, at = going["from"], going["to"], going["seed"], going["at"]
    return [(seed, at)] if at >= seed else [(seed, b), (at, seed)]


def timeline_live(sh, item, spans):
    """The timeline shows item `item`'s propagation going as far as it has got."""
    for h in sh.widgets.values():
        if h.panel["kind"] == "timeline" and h.instance is not None and hasattr(h.instance, "automask_live"):
            if spans:
                h.instance.automask_live[item] = spans
            else:
                h.instance.automask_live.pop(item, None)
            h.instance.automasks_for(item)
            h.instance.canvas.update()


def json_source(r):
    return (r or {}).get("source") or {}


def changed(sh):
    """The monitor's header shows the mask tools as they are."""
    for h in sh.widgets.values():
        if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == "record" and h.instance is not None:
            follow_header = getattr(h.instance, "follow_mask", None)
            if follow_header is not None:
                follow_header()


def inspector_follow(sh, choose=0):
    """The Inspector shows the stack as it is now (and `choose` chosen)."""
    for h in sh.widgets.values():
        if h.panel["kind"] == "inspector" and h.instance is not None:
            if choose and hasattr(h.instance, "open_section"):
                h.instance.open_section("mask")
            ms = getattr(h.instance, "mask_stack", None)
            if ms is not None:
                if choose:
                    ms.chosen = choose
                ms.owner.follow_timer.start()


def show(sh, item, source):
    """Show `item`'s mask source `source` on the record monitor with its tools (source 0:
    the tools to draw a new one; item 0: none)."""
    cur = getattr(sh, "mask_show", None)
    if cur is not None and cur.item == item and cur.source == source:
        try:
            cur.refresh()
        except Exception:  # noqa: BLE001  (gone)
            cur.end()
        return cur
    if cur is not None:
        cur.end()
    if not item:
        return None
    ps = getattr(sh, "paint_show", None)
    if ps is not None:
        ps.end()
    try:
        sh.mask_show = Showing(sh, item, source)
    except Exception as err:  # noqa: BLE001
        sh.say(f"mask: {err}")
        sh.mask_show = None
    from . import transforming as T
    pic = T.picture(sh)
    if pic is not None:
        pic.setMouseTracking(True)
    changed(sh)
    return sh.mask_show


def current(ctx):
    m = getattr(ctx.shell, "mask_show", None)
    if m is None:
        raise RuntimeError(TX.tr("choose a mask in the Inspector first"))
    return m


def _tool_action(key, title):
    def run(ctx):
        current(ctx).set_tool(key)
    run.__doc__ = lambda: TX.tr("The mask tool on the record monitor: {tool} (the Inspector's chosen mask).", tool=TX.tr(title))
    action(f"mask.tool_{key}", lambda: TX.tr("Mask tool: {tool}", tool=TX.tr(title)))(run)


for _k, _t in TOOLS:
    if _k != "auto":
        _tool_action(_k, _t)


@action("mask.tool_auto", "Mask tool: Auto mask")
def tool_auto(ctx):
    """Automatic masking on the record monitor: click the object for its matte on that
    frame (the model, on this machine), Alt-click what isn't it, click a click to take it
    away; then Propagate. A new automatic mask if the chosen one isn't. Off when the
    production's AI setting is None."""
    sh = ctx.shell
    m = getattr(sh, "mask_show", None)
    if m is None:
        raise RuntimeError(TX.tr("choose the item's mask in the Inspector first (or Add ▾ Automatic mask)"))
    if not m.ai_on():
        raise RuntimeError(TX.tr(AI_OFF))
    m.set_tool("auto")


@action("mask.propagate", "Propagate the automatic mask")
def propagate(ctx, range=None):  # noqa: A002
    """The chosen automatic mask followed through the range (Marks, Item or Shot: the
    monitor's choice, or `range`) in the background, from its newest clicked frame both
    ways as far as the clicks either side."""
    m = current(ctx)
    if range in dict(RANGES):
        m.range = range
    m.propagate()


@action("mask.stop_propagating", "Stop propagating")
def stop_propagating(ctx):
    """The propagation running stopped: the frames it made kept."""
    current(ctx).stop()


def _range_action(key, title):
    def run(ctx):
        m = current(ctx)
        m.range = key
        changed(ctx.shell)
    run.__doc__ = {"marks": TX.tr_later("Propagate covers marks: the record monitor's marks."),
                   "item": TX.tr_later("Propagate covers item: the item's frames."),
                   "shot": TX.tr_later("Propagate covers shot: the whole shot (all of its clip's frames).")}[key]
    action(f"mask.range_{key}", lambda: TX.tr("Propagate over: {range}", range=TX.tr(title)))(run)


for _k, _t in RANGES:
    _range_action(_k, _t)


@action("mask.onion", "Mask onion skin")
def onion(ctx, on=None):
    """The chosen mask's outline at its keyframes either side of the playhead too, dimmed
    (orange before, green after)."""
    m = current(ctx)
    m.set_onion(not m.onion if on is None else on)


@action("mask.auto_key", "Mask auto-key")
def auto_key(ctx, on=None):
    """A change to the mask on the monitor keys it at the playhead (on by itself when it
    has keyframes); off, a change to a keyed setting moves its whole curve."""
    m = current(ctx)
    m.set_auto_key(not m.auto_key if on is None else on)


def _view_action(key, title):
    def run(ctx):
        current(ctx).set_view(key)
    run.__doc__ = {"composite": TX.tr_later("The record monitor shows the picture as it lands (no matte view)."),
                   "matte": TX.tr_later("The record monitor shows the chosen mask's item's matte in black and white, what it keeps white. On the monitor only, never a render."),
                   "matte_overlay": TX.tr_later("The record monitor shows the chosen mask's item with what its matte takes away tinted red. On the monitor only, never a render.")}[key]
    action(f"mask.view_{key}", lambda: TX.tr("Matte view: {view}", view=TX.tr(title)))(run)


for _k, _t in VIEWS:
    _view_action(_k, _t)


@action("mask.close", "Close the shape")
def close_shape(ctx):
    """The shape being drawn with the pen closed and kept (3 points at least): one undo
    step."""
    current(ctx).close()


@action("mask.done", "Put the mask tools away")
def done(ctx):
    """The mask tools and the mask's points off the record monitor (a shape being drawn
    dropped)."""
    m = getattr(ctx.shell, "mask_show", None)
    if m is not None:
        m.end()
