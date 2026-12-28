"""The Page's grid (step 3 of its design): the page frozen at the left, and beside it
a column for each setup, each row the line beside it.

A setup is one narrow column to start with, however many takes and passes it has: how
many of its passes say each line. Expanded (its right-click, or a double-click on its
heading), it is a column for each take. A take's column shows its best reading of each
line: blue said as written, striped blue nearly (most of its words as written: the
Page's Nearly setting), striped amber said differently, a dashed box skipped, and a red
× where a pass of it stopped (a restart). A setup's heading is dragged left or right to
move it; its right-click hides it, expands or collapses it and moves it. A take is a
setup's when its name says so: 36A-2 is take 2 of setup 36A.

A setup's heading sits level with the first line the setup says, its column blank above
it; scrolled past, it stays at the top of the grid, so a column in view always has its
name. A setup that says no line yet (not transcribed, still being lined up) has its
heading at the top. The head of an open take's lane does the same by the take's first
line. The mini map (MiniMap) is the whole scene at a glance beside the grid.
"""

import re

from PySide6 import QtCore, QtGui, QtWidgets
import shiboken6

from editbrain import text as TX
from editbrain_shell import controls as CT

from . import pages as P

MODES_VIEW = "page.setup_modes"  # on a scene's bin: {setup: "open" (a column a take) | "comb" (one column) | "hide"}
START_MODE = "comb"  # a setup with no mode kept: one narrow column, whatever its place and however many there are
ORDER_VIEW = "page.setup_order"  # on a scene's bin: [setup], the order a person moved them into (the engine puts them in it)
DRAG_START = 6  # a heading pressed and moved this far is being dragged
NAME_H = 21  # a heading's top row: the setup's name over its bracket
TAKE_W, COMB_W, GAP = 18, 40, 10  # a take's column, a setup's one column, between setups
HEAD_H = 50  # a setup's heading (its bracket, each take's slate), and the head of an open take's lane
THUMB_W, THUMB_H = 64, 36  # a setup's picture over its heading, when the Page shows them
THUMB_BAND = THUMB_H + 6  # the room the pictures take over the headings
RANK = {"as written": 0, "nearly": 1, "different": 2, "stopped": 3, "skipped": 4}
SAY = ("as written", "nearly", "different", "stopped")  # the line said, in some way  # not text
# How a line was said, as the engine names it, in words.
STATUS = {"as written": TX.tr_later("as written"), "nearly": TX.tr_later("nearly"), "different": TX.tr_later("different"), "stopped": TX.tr_later("stopped"), "skipped": TX.tr_later("skipped")}
SAID = QtGui.QColor("#4f8fd6")


def status_text(status):
    """How a line was said, in words in the language."""
    shown = STATUS.get(status, status)
    return TX.tr(shown)


NEARLY_A, NEARLY_B = SAID, SAID.darker(190)  # nearly as written: blue, striped
DIFF_A, DIFF_B = QtGui.QColor("#e0963e"), QtGui.QColor("#7a4f1f")
RESTART = QtGui.QColor("#ff8a73")
PASS_W, LANE_PAD = 16, 12  # an open take's lane on the page: a bar this wide for each pass (2 between), padded
LANE_PAPER = QtGui.QColor("#ebe6da")  # a lane's paper, beside the page's
MARKED_PAPER = QtGui.QColor("#c3d6ee")  # the marked lines, across the lanes
SEL_TINTS = ["#f2c14e", "#ef6f9a", "#7fd1b9", "#b39ddb", "#ffa45c", "#9ccc65"]  # each selection's, numbered
TINTS = ["#4f8fd6", "#d6a04f", "#5fb88a", "#c57ad6", "#d66f6f", "#6fc9d6"]  # each open take's: its lane and its column


def paint_reading(p, shape, status):
    """A line's reading in a cell or a bar (a QRectF or a QPainterPath): blue as written,
    striped blue nearly, striped amber said otherwise. True if painted."""
    fill = p.fillPath if isinstance(shape, QtGui.QPainterPath) else p.fillRect
    if status == "as written":
        fill(shape, SAID)
    elif status == "nearly":
        fill(shape, NEARLY_B)
        fill(shape, QtGui.QBrush(NEARLY_A, QtCore.Qt.BrushStyle.BDiagPattern))
    elif status in ("different", "stopped"):
        fill(shape, DIFF_B)
        fill(shape, QtGui.QBrush(DIFF_A, QtCore.Qt.BrushStyle.BDiagPattern))
    else:
        return False
    return True


def best_reading(take, line):
    """The pass of `take` the engine says reads `line` best (GetSceneTakes' "best"), or None."""
    n = (take.get("best") or {}).get(line)
    return next((p for p in take.get("passes") or [] if p["n"] == n), None)


def differences(r, most=4):
    """What a line said otherwise has differ, as the engine counted it, in words: "44 of
    52 words as written (85%) · left out “here. We’re playing…”"; "" if it has no counts."""
    if "written" not in r:
        return ""
    parts = [TX.tr("{exact} of {written} words as written ({percent}%)", exact=r['exact'], written=r['written'], percent=round(100 * r.get('score', 0)))]
    ds = r.get("diffs") or []
    for d in ds[:most]:
        if d["kind"] == "left out":
            parts.append(TX.tr("left out “{words}”", words=d['script']))
        elif d["kind"] == "changed":
            parts.append(TX.tr("“{written}” said “{said}”", written=d['script'], said=d['said']))
        else:
            parts.append(TX.tr("added “{words}”", words=d['said']))
    if len(ds) > most:
        parts.append(TX.tr("{count} more", count=len(ds) - most))
    return " · ".join(parts)


def take_order(t):
    m = re.match(r"\d+", t)
    return (int(m.group(0)) if m else 0, t)


def last_line(p):
    """The last scene line a pass got to (said, changed or stopped in)."""
    got = [ln for ln, r in p["lines"].items() if r["status"] != "skipped"]
    return max(got) if got else p["covers"][1]


def first_line(p):
    got = [ln for ln, r in p["lines"].items() if r["status"] != "skipped"]
    return min(got) if got else p["covers"][0]


def resets(take):
    """Where a take went back over the page: [(pass before, pass after, the line it
    stopped at, the line it went back to)], scene line numbers."""
    ps = take["passes"] or []
    return [(a, b, last_line(a), first_line(b)) for a, b in zip(ps, ps[1:])]


def reset_before(take, p, lines):
    """(line it stopped at, line it went back to), counted among the dialogue from 1, for
    the reset that began pass `p`; None for a take's first pass."""
    dlg = [k for k, l in enumerate(lines) if l.get("kind") == "dialogue"]
    num = lambda ln: dlg.index(ln) + 1 if ln in dlg else ln + 1  # noqa: E731
    for a, b, stop, back in resets(take):
        if b is p or b.get("n") == p.get("n"):
            return num(stop), num(back)
    return None


class Grid(P.PageColumn):
    """The page, frozen at the left, and the takes' columns beside it, scrolled across
    on their own; the headings pinned at the top."""

    def __init__(self, view):
        super().__init__(view)
        self.groups = []  # [{"id", "mode", "thumb", "takes": [{"clip", "short", "name", "passes"}]}]
        self.hidden = {}  # {setup: why} the setups not shown: "hand", "page" (no dialogue on it), "lines" (not saying those marked)
        self.head_drag = None  # a setup's heading pressed, maybe dragged: {"sid", "col", "x0", "add", "moved", "to"}
        self.lit = None  # the setup whose heading is lit for a moment (found)
        self.lit_timer = QtCore.QTimer(self, singleShot=True, interval=1200)
        self.lit_timer.timeout.connect(self.unlight)
        self.starts = {}  # {setup: the first scene line it says}, for where its heading sits
        self.tops = {}  # {scene line: its top in document pixels}
        self.cols = []  # [(kind "take" | "comb", group, take or None, x, w)] x from the columns' left
        self.marked = None  # (first, last) scene line numbers marked with Shift-clicks
        self.anchor = None
        self.hover = None  # the column under the mouse: (setup, clip or None)
        self.sel_drag = None  # a selection being dragged out: {"take", "pass", "a", "b", "add", "y0", "moved"}
        self.open = []  # the takes opened over the page, in order: each a lane beside the lines
        self.picked = None  # (clip, pass number): its words shown under the lines
        self.thumbs = False  # a picture over each setup's heading (the Page's Thumbnails)
        # More columns than fit go across by the scroll bar under the grid, there while
        # some are out of sight: it moves the columns only, the page staying put.
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.horizontalScrollBar().setSingleStep(TAKE_W)
        self.setMouseTracking(True)

    # Where things are.

    def head(self):
        """A heading's height: taller by the picture's band when pictures show."""
        return HEAD_H + (THUMB_BAND if self.thumbs else 0)

    @staticmethod
    def start_of(takes):
        """The first scene line any of `takes` says (in any pass), or None if they say none
        (not transcribed, not lined up yet, or none of the scene's lines in them)."""
        said = [ln for t in takes for p in t["passes"] or [] for ln, r in p["lines"].items() if r["status"] != "skipped"]
        return min(said) if said else None

    def sticky_top(self, ln, height):
        """The top, in the viewport, of a heading `height` tall that belongs over scene
        line `ln`: right above the line, and at the top of the grid once the line has
        scrolled past it. At the top too when it has no line (None)."""
        y = self.tops.get(ln) if ln is not None else None
        if y is None:
            return 0
        return max(0, int(y - height - self.verticalScrollBar().value()))

    def head_top(self, sid):
        """Where setup `sid`'s heading is now: its top in the viewport."""
        return self.sticky_top(self.starts.get(sid), self.head())

    def lane_top(self, take):
        """Where an open take's lane has its head (its name, its passes' p1, p2) now."""
        return self.sticky_top(self.start_of([take]), HEAD_H)

    def set_thumbs(self, on):
        """A picture over each setup's heading, or none: the columns of a setup narrower
        than a picture widen to it, and the headings grow by its height."""
        if bool(on) == self.thumbs:
            return
        self.thumbs = bool(on)
        self.layout()
        self.set_groups(self.groups)

    def geometry_for(self, w):
        """The page's scale and text left, the page taking at most three fifths of the
        width (the columns the rest), never less than 40 pixels an inch."""
        scale = max(40.0, min(100.0, (w * 0.6 - 24) / 7.6))
        return scale, 12 + 1.5 * scale

    def paper_right(self):
        """Where the page's paper ends: the lanes of the takes open over it begin there."""
        scale, left = self.geometry_for(self.viewport().width())
        return left - 1.5 * scale + 7.6 * scale + 4

    @staticmethod
    def lane_w(t):
        return max(1, len(t["passes"] or [])) * (PASS_W + 2) + LANE_PAD

    def lanes_w(self):
        return sum(self.lane_w(t) for t in self.open)

    def page_w(self):
        """The frozen part: the page and the lanes of the takes opened over it."""
        return self.paper_right() + self.lanes_w() + 8

    def lanes(self):
        """[(take, tint, x)] each open take's lane, x from the viewport's left."""
        x = self.paper_right()
        out = []
        for k, t in enumerate(self.open):
            out.append((t, QtGui.QColor(TINTS[k % len(TINTS)]), x))
            x += self.lane_w(t)
        return out

    @staticmethod
    def bar_x(lx, k):
        """The left of pass k's bar in a lane at lx (after its 3-pixel colored edge)."""
        return lx + 3 + LANE_PAD / 2 - 1 + k * (PASS_W + 2)

    def tint_of(self, clip):
        k = next((k for k, t in enumerate(self.open) if t["clip"] == clip), 0)
        return TINTS[k % len(TINTS)]

    # Takes opened over the page, and the one picked.

    def open_take(self, take, add=False):
        """Take `take` opened over the page (with `add`, beside those open; open already,
        closed), its latest pass picked."""
        clips = [t["clip"] for t in self.open]
        if add:
            if take["clip"] in clips:
                self.open = [t for t in self.open if t["clip"] != take["clip"]]
            else:
                self.open = self.open + [take]
        else:
            self.open = [take]
        if self.open and (self.picked is None or self.picked[0] not in [t["clip"] for t in self.open] or not add):
            last = self.open[-1]
            self.picked = (last["clip"], len(last["passes"] or [])) if last["passes"] else (last["clip"], 0)
        if not self.open:
            self.picked = None
        self.opened_changed()

    def close_take(self, clip):
        self.open = [t for t in self.open if t["clip"] != clip]
        if self.picked and self.picked[0] == clip:
            self.picked = (self.open[-1]["clip"], len(self.open[-1]["passes"] or [])) if self.open else None
        self.opened_changed()

    def close_all(self):
        self.open = []
        self.picked = None
        self.opened_changed()

    def pick(self, clip, n):
        self.picked = (clip, n)
        self.opened_changed()

    def picked_pass(self):
        if not self.picked:
            return None, None
        t = next((t for t in self.open if t["clip"] == self.picked[0]), None)
        p = next((p for p in (t["passes"] or []) if p["n"] == self.picked[1]), None) if t else None
        return t, p

    def opened_changed(self):
        t, p = self.picked_pass()
        self.readings = {}
        if p:
            who = f"{t['name']} p{p['n']}"
            last = (t["passes"] or [])[-1] if t["passes"] else None
            for ln, r in p["lines"].items():
                said = r.get("said", "")
                marks = r.get("marks")
                if r["status"] in ("nearly", "different"):
                    # What differs, the words left out and changed marked on the page.
                    got = differences(r)
                    self.readings[ln] = (r["status"], f"{who}: {got}" if got else TX.tr("{who} said: “{said}”", who=who, said=said), marks)
                elif r["status"] == "skipped":
                    self.readings[ln] = ("skipped", TX.tr("{who}: skipped", who=who), None)
                elif r["status"] == "stopped":
                    then = last is not None and p is not last
                    self.readings[ln] = ("stopped", (TX.tr("{who} said: “{said}” · stops here, pass {next} starts", who=who, said=said, next=p['n'] + 1) if then
                                                     else TX.tr("{who} said: “{said}” · stops here", who=who, said=said)) if said
                                         else (TX.tr("{who}: stops here, pass {next} starts", who=who, next=p['n'] + 1) if then else TX.tr("{who}: stops here", who=who)), None)
        anchor = self.place_on_screen()
        self.layout()
        self.relayout_cols()
        self.view.opened_changed()
        # Opening a take or picking a pass makes lines taller (what it said, under them):
        # the line under the mouse stays where it is on the screen.
        self.keep_place(anchor)
        QtCore.QTimer.singleShot(0, lambda: shiboken6.isValid(self) and self.keep_place(anchor))

    def place_on_screen(self):
        """(scene line, its top on the screen) for the line under the mouse, else the
        first one showing; None if none shows."""
        if not self.isVisible():
            return None
        vp = self.viewport()
        dy = -self.verticalScrollBar().value()
        rows = self.line_rows()
        at = vp.mapFromGlobal(QtGui.QCursor.pos())
        under = vp.rect().contains(at)
        for y, h, ln, _ in rows:
            top = y + dy
            if (under and top <= at.y() < top + h) or (not under and top + h > 0):
                return ln, vp.mapToGlobal(QtCore.QPoint(0, int(top))).y()
        return None

    def keep_place(self, anchor):
        """The page scrolled so `anchor`'s line is where it was on the screen."""
        if anchor is None or not self.isVisible():
            return
        ln, gy = anchor
        y = next((ry for ry, _, l, _ in self.line_rows() if l == ln), None)
        if y is None:
            return
        want = self.viewport().mapFromGlobal(QtCore.QPoint(0, gy)).y()
        bar = self.verticalScrollBar()
        to = int(round(y - want))
        if to > bar.maximum():  # near the end of the pages: room below them to keep the place
            bar.setMaximum(to)
        bar.setValue(max(bar.minimum(), min(bar.maximum(), to)))
    def set_groups(self, groups):
        self.groups = groups
        # The takes open stay open (the same clips, as made again).
        takes = {t["clip"]: t for g in groups for t in g["takes"]}
        self.open = [takes[t["clip"]] for t in self.open if t["clip"] in takes]
        if self.picked and self.picked[0] not in takes:
            self.picked = None
        x, cols = 0, []
        for g in groups:
            if g["mode"] == "hide" or g["id"] in self.hidden:
                continue
            # With pictures showing, a setup is at least a picture wide (unless its own
            # is off): its takes share it.
            least = THUMB_W if self.thumbs and g.get("thumb", True) else 0
            if g["mode"] == "comb":
                cw = max(COMB_W, least)
                cols.append(("comb", g, None, x, cw))
                x += cw
            else:
                tw = max(TAKE_W, -(-least // max(1, len(g["takes"]))))
                for t in g["takes"]:
                    cols.append(("take", g, t, x, tw))
                    x += tw
                if not g["takes"]:
                    x += tw
            x += GAP
        self.cols = cols
        self.cols_w = x
        self.starts = {g["id"]: self.start_of(g["takes"]) for g in groups}
        self.relayout_cols()
        self.viewport().update()

    def relayout_cols(self):
        room = max(0, self.viewport().width() - self.page_w())
        self.horizontalScrollBar().setRange(0, max(0, int(getattr(self, "cols_w", 0) - room)))
        self.horizontalScrollBar().setPageStep(max(1, int(room)))

    def layout(self):
        super().layout()
        # The columns start level with the page's top. Room is made above the first page
        # only where the scene's first speech is so near the top that the heading over
        # it would not fit.
        first = min((y for y, h, k, pl in self.drawn if k == "line" and pl[1] and pl[0].get("kind") == "dialogue"), default=None)
        room = max(0.0, self.head() - first) if first is not None else 0.0
        if room:
            self.drawn = [(y + room, h, k, pl) for y, h, k, pl in self.drawn]
            self.doc_h += room
        self.tops = {pl[0].get("_id"): y for y, h, k, pl in self.drawn if k == "line" and pl[1] and pl[0].get("_id") is not None}
        self.view.map_changed()  # the lines are elsewhere down the scene: the mini map's too
        self.verticalScrollBar().setRange(0, max(0, int(self.doc_h - self.viewport().height())))
        self.relayout_cols()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout_cols()
        self.verticalScrollBar().setRange(0, max(0, int(getattr(self, "doc_h", 0) - self.viewport().height())))
        self.verticalScrollBar().setPageStep(self.viewport().height())

    def cols_left(self):
        return self.page_w() + 4 - self.horizontalScrollBar().value()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.view.view_moved()  # the mini map's frame follows

    def cell_status(self, take, ln):
        """A take's best reading of scene line `ln`, and whether a pass of it stopped there."""
        best, stopped = None, False
        for p in take["passes"] or []:
            r = p["lines"].get(ln)
            if r is None:
                continue
            if r["status"] == "stopped":
                stopped = True
            if best is None or RANK[r["status"]] < RANK[best]:
                best = r["status"]
        return best, stopped

    def comb_count(self, g, ln):
        return sum(1 for t in g["takes"] for p in t["passes"] or [] if p["lines"].get(ln, {}).get("status") in SAY)

    def line_rows(self):
        """[(y, h, scene line number, line)] of the scene's own lines, in document pixels."""
        return [(y, h, pl[0].get("_id"), pl[0]) for y, h, k, pl in self.drawn if k == "line" and pl[1] and pl[0].get("_id") is not None]

    # Drawing.

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QtGui.QPainter(self.viewport())
        th = self.view.theme()
        dy = -self.verticalScrollBar().value()
        pw = self.page_w()
        vw, vh = self.viewport().width(), self.viewport().height()
        x0 = self.cols_left()
        bg = th.color("window") if th else QtGui.QColor("#222")
        rows = self.line_rows()
        # The marked lines, pale blue on the page (the ink kept dark beneath it).
        if self.marked:
            a, b = self.marked
            scale, left = self.geometry_for(vw)
            p.save()
            p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Multiply)
            for y, h, ln, _ in rows:
                if a <= ln <= b:
                    p.fillRect(QtCore.QRectF(left - 1.5 * scale, y + dy, self.paper_right() - (left - 1.5 * scale), h), QtGui.QColor("#cfe0f5"))
            p.restore()
        p.fillRect(QtCore.QRectF(pw, 0, vw - pw, vh), bg)
        p.setClipRect(QtCore.QRectF(pw, 0, vw - pw, vh))
        if self.marked:
            band = QtGui.QColor("#4f8fd6")
            band.setAlpha(30)
            for y, h, ln, _ in rows:
                if a <= ln <= b:
                    p.fillRect(QtCore.QRectF(pw, y + dy, vw - pw, h), band)
        f = QtGui.QFont(QtWidgets.QWidget.font(self))
        f.setPixelSize(11)
        p.setFont(f)
        heads = {g["id"]: self.head_top(g["id"]) for g, _, _ in self.setup_spans(0)}
        self.paint_strips(p, x0, pw, vw, vh, heads)
        for kind, g, t, cx, cw in self.cols:
            x = x0 + cx
            if x + cw < pw or x > vw:
                continue
            under = heads[g["id"]] + self.head()  # its cells start under its heading
            for y, h, ln, line in rows:
                if line.get("kind") != "dialogue" or y + h + dy <= under or y + dy > vh:
                    continue
                r = QtCore.QRectF(x + 2, y + dy + 1, cw - 4, h - 2)
                if kind == "take":
                    best, stopped = self.cell_status(t, ln)
                    if paint_reading(p, r, best):
                        pass
                    elif best == "skipped":
                        pen = QtGui.QPen(QtGui.QColor("#8a877f"), 1, QtCore.Qt.PenStyle.DashLine)
                        p.setPen(pen)
                        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
                    if stopped:
                        p.setPen(RESTART)
                        bf = QtGui.QFont(f)
                        bf.setBold(True)
                        bf.setPixelSize(13)
                        p.setFont(bf)
                        p.drawText(QtCore.QRectF(x, y + dy + h - 15, cw, 14), int(QtCore.Qt.AlignmentFlag.AlignCenter), "×")
                        p.setFont(f)
                else:
                    # A setup in one column: how many of its passes say the line, in a box
                    # bluer the more there are; none, an empty dashed box.
                    n = self.comb_count(g, ln)
                    box = QtCore.QRectF(x + (cw - 32) / 2, y + dy + 2, 32, h - 4)
                    if n:
                        c = QtGui.QColor(SAID)
                        c.setAlphaF(min(0.2 + 0.06 * n, 0.95))
                        path = QtGui.QPainterPath()
                        path.addRoundedRect(box, 3, 3)
                        p.fillPath(path, c)
                        bf = QtGui.QFont(f)
                        bf.setBold(True)
                        p.setFont(bf)
                        p.setPen(QtGui.QColor("white"))
                        p.drawText(box, int(QtCore.Qt.AlignmentFlag.AlignCenter), str(n))
                        p.setFont(f)
                    else:
                        p.setPen(QtGui.QPen(QtGui.QColor("#5a5852"), 1, QtCore.Qt.PenStyle.DashLine))
                        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                        p.drawRoundedRect(box, 3, 3)
        self.paint_lanes(p, rows, dy, vh, f)
        self.paint_selections(p, rows, dy, vh, f, x0, pw, vw)
        p.setClipRect(QtCore.QRectF(pw, 0, vw - pw, vh))
        # The headings, each where its setup starts or at the top once that has scrolled
        # past: the setup over its columns, a take's number over its own, a one-column
        # setup's take count; its picture over them when pictures show. The heads of the
        # open takes' lanes the same way.
        p.setClipRect(QtCore.QRectF(0, 0, vw, vh))
        self.paint_lane_heads(p, f)
        p.setClipRect(QtCore.QRectF(pw, 0, vw - pw, vh))
        self.paint_slates(p, x0, f, heads)
        if self.thumbs:
            self.paint_thumbs(p, x0)
        d = self.head_drag
        if d is not None and d["moved"] and d["to"] is not None and th is not None:
            # A setup's heading being dragged: a line down the grid where it will land.
            p.setClipRect(QtCore.QRectF(pw, 0, vw - pw, vh))
            p.fillRect(QtCore.QRectF(self.drop_line_x(d["to"]) - 1, 0, 3, vh), th.color("focus"))
        p.end()

    # Each take a column of its own, joined to its slate at the top.

    def strip_colour(self, kind, g, t, k):
        """A column's strip: the take's color if it is open over the page, else a pale
        ink, every other take a shade apart; brighter under the mouse."""
        open_ = kind == "take" and any(o["clip"] == t["clip"] for o in self.open)
        if open_:
            c = QtGui.QColor(self.tint_of(t["clip"]))
            c.setAlpha(60)
        else:
            c = QtGui.QColor(255, 255, 255, 16 if k % 2 == 0 else 26)
        hov = self.hover == (g["id"], t["clip"] if t else None)
        if hov:
            c.setAlpha(min(255, c.alpha() + 40))
        return c

    def setup_spans(self, x0):
        """[(group, x, w)] each shown setup's span of columns, x in the viewport."""
        spans = []
        for kind, g, t, cx, cw in self.cols:
            if spans and spans[-1][0] is g:
                spans[-1][2] += cw
            else:
                spans.append([g, x0 + cx, cw])
        return spans

    def paint_strips(self, p, x0, pw, vw, vh, heads):
        """Behind the cells: each take's strip, from its slate (at `heads`' top for its
        setup) to the foot, its edges drawn; a firmer line between setups, from the
        heading down. Above its heading a column is blank."""
        k_in = {}
        for kind, g, t, cx, cw in self.cols:
            x = x0 + cx
            if x + cw < pw or x > vw:
                continue
            k = k_in.get(g["id"], 0)
            k_in[g["id"]] = k + 1
            top = heads[g["id"]] + self.head() - 14
            r = QtCore.QRectF(x + 1, top, cw - 2, vh)
            p.fillRect(r, self.strip_colour(kind, g, t, k))
            edge = QtGui.QColor(255, 255, 255, 30)
            p.setPen(QtGui.QPen(edge, 1))
            p.drawLine(QtCore.QPointF(x + 0.5, top), QtCore.QPointF(x + 0.5, vh))
        for g, x, w in self.setup_spans(x0):
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 70), 1))
            p.drawLine(QtCore.QPointF(x + w + GAP / 2, heads[g["id"]] + 4), QtCore.QPointF(x + w + GAP / 2, vh))

    def thumb_take(self, g):
        """The take a setup's picture is of: the one under the mouse, else its first."""
        if self.hover is not None and self.hover[0] == g["id"]:
            t = next((t for t in g["takes"] if t["clip"] == self.hover[1]), None)
            if t is not None:
                return t
        return g["takes"][0] if g["takes"] else None

    SOUND_MARK = (0.2, 0.5, 0.9, 0.4, 0.7, 1.0, 0.55, 0.3, 0.75, 0.45, 0.2)  # a waveform's bars, as parts of its height

    def paint_sound_mark(self, p, box, th):
        """A small waveform in the middle of a picture's box: the take is sound alone."""
        step, high = 4.0, box.height() * 0.6
        x = box.center().x() - step * (len(self.SOUND_MARK) - 1) / 2
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pen = QtGui.QPen(th.color("text_dim"), 1.75)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for k, part in enumerate(self.SOUND_MARK):
            h = high * part / 2
            p.drawLine(QtCore.QPointF(x + k * step, box.center().y() - h), QtCore.QPointF(x + k * step, box.center().y() + h))
        p.restore()

    def paint_thumbs(self, p, x0):
        """At the top of each setup's heading, wherever that is: its picture (the take under the mouse, else its
        first; where the take's first pass starts), whole, in the middle of the setup's
        columns; none for a setup whose own Thumbnail is off. A dark box while the
        picture is made; a waveform in it for a take that is sound alone."""
        for g, x, w in self.setup_spans(x0):
            t = self.thumb_take(g)
            if t is None or not g.get("thumb", True) or x + w < self.page_w() or x > p.device().width():
                continue
            box = QtCore.QRectF(x + (w - THUMB_W) / 2, self.head_top(g["id"]) + 3, THUMB_W, THUMB_H)
            ps = t["passes"] or []
            pm = self.view.thumb_of(t["clip"], ps[0]["start"] if ps else 0)
            if pm is None or pm.isNull():
                th = self.view.theme()
                if th is not None:
                    p.fillRect(box, th.color("sunken"))
                    if self.view.sound_only(t["clip"], ps[0]["start"] if ps else 0):
                        self.paint_sound_mark(p, box, th)
                continue
            k = min(box.width() / pm.width(), box.height() / pm.height())
            pw_, ph_ = pm.width() * k, pm.height() * k
            p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(QtCore.QRectF(box.center().x() - pw_ / 2, box.center().y() - ph_ / 2, pw_, ph_), pm, QtCore.QRectF(pm.rect()))

    def paint_slates(self, p, x0, f, heads):
        """Each setup's heading, its top at `heads`' place for it: a bracket over the
        setup's columns with its name, and under it a slate for each take, its number on
        it, the slate running on into its column's strip; a one-column setup's slate
        says how many takes. It covers the cells that have scrolled under it."""
        hf = QtGui.QFont(f)
        hf.setBold(True)
        th = self.view.theme()
        bg = th.color("window") if th else QtGui.QColor("#222")
        room = self.head() - HEAD_H  # the picture's room, over the bracket
        dragged = self.head_drag["sid"] if self.head_drag is not None and self.head_drag["moved"] else None
        for g, x, w in self.setup_spans(x0):
            p.save()
            p.translate(0, heads[g["id"]] + room)
            p.fillRect(QtCore.QRectF(x, -room, w, self.head()), bg)
            if th is not None and g["id"] in (self.lit, dragged):  # found, or being dragged: its heading lit
                glow = QtGui.QColor(th.color("focus"))
                glow.setAlpha(110)
                p.fillRect(QtCore.QRectF(x, 0, w, HEAD_H), glow)
            p.setPen(QtGui.QPen(QtGui.QColor("#b3b0a8"), 1))
            p.drawLine(QtCore.QPointF(x + 1, 20), QtCore.QPointF(x + 1, 16))
            p.drawLine(QtCore.QPointF(x + 1, 16), QtCore.QPointF(x + w - 1, 16))
            p.drawLine(QtCore.QPointF(x + w - 1, 16), QtCore.QPointF(x + w - 1, 20))
            p.setFont(hf)
            p.setPen(QtGui.QColor("#e6e4df"))
            fm = QtGui.QFontMetrics(hf)
            # Its name, cut short to its own width (whole in its tip): a narrow setup's
            # never runs over the next one's.
            label = fm.elidedText(g["id"], QtCore.Qt.TextElideMode.ElideRight, int(w + GAP - 6))
            tw = fm.horizontalAdvance(label) + 6
            if g["id"] not in (self.lit, dragged):
                p.fillRect(QtCore.QRectF(x + 2, 2, tw, 13), bg)
            p.drawText(QtCore.QRectF(x + 3, 1, tw, 14), int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter), label)
            p.restore()
        k_in = {}
        p.setFont(f)
        for kind, g, t, cx, cw in self.cols:
            x = x0 + cx
            k = k_in.get(g["id"], 0)
            k_in[g["id"]] = k + 1
            p.save()
            p.translate(0, heads[g["id"]] + room)
            slate = QtCore.QRectF(x + 1, 22, cw - 2, HEAD_H - 22)
            # The slate: a dark tab with a band across its top (a clapper's sticks),
            # its column's color running down from it.
            path = QtGui.QPainterPath()
            path.addRoundedRect(slate.adjusted(0, 0, 0, 6), 3, 3)
            p.fillPath(path, QtGui.QColor("#2b2c31"))
            band = self.strip_colour(kind, g, t, k)
            band.setAlpha(max(band.alpha(), 90) if kind == "take" and any(o["clip"] == t["clip"] for o in self.open) else max(band.alpha() * 3, 60))
            p.fillRect(QtCore.QRectF(slate.x(), slate.y(), slate.width(), 4), band)
            p.fillRect(QtCore.QRectF(slate.x(), HEAD_H - 2, slate.width(), 2), self.strip_colour(kind, g, t, k))
            hov = self.hover == (g["id"], t["clip"] if t else None)
            is_open = kind == "take" and any(o["clip"] == t["clip"] for o in self.open)
            if is_open:
                # Open over the page: its slate in its color, as its lane is.
                path2 = QtGui.QPainterPath()
                path2.addRoundedRect(slate.adjusted(0, 0, 0, 6), 3, 3)
                p.fillPath(path2, QtGui.QColor(self.tint_of(t["clip"])))
            p.setPen(QtGui.QColor("#10151c") if is_open else QtGui.QColor("#ffffff") if hov else QtGui.QColor("#d6d3cc"))
            if kind == "take":
                # The take's number written up the slate.
                p.save()
                p.translate(slate.center().x(), slate.y() + 4 + (slate.height() - 4) / 2)
                p.rotate(-90)
                p.drawText(QtCore.QRectF(-(slate.height() - 4) / 2, -slate.width() / 2, slate.height() - 4, slate.width()), int(QtCore.Qt.AlignmentFlag.AlignCenter), t["short"])
                p.restore()
            else:
                p.drawText(QtCore.QRectF(slate.x(), slate.y() + 4, slate.width(), slate.height() - 4), int(QtCore.Qt.AlignmentFlag.AlignCenter), f"{len(g['takes'])}t")
            p.restore()

    def paint_lanes(self, p, rows, dy, vh, f):
        """Each open take's lane, on paper joined to the page's, its edge in its color: a
        bar for each pass by each line it says (blue as written, striped blue nearly,
        striped amber said otherwise, dashed skipped; a pass that stopped in a line, a short bar and a red ×
        under it); the picked pass's bars ringed; the marked lines pale blue across."""
        if not self.open:
            return
        bg = self.view.theme().color("window") if self.view.theme() else QtGui.QColor("#222")
        x0, w0 = self.paper_right(), self.lanes_w()
        p.setClipRect(QtCore.QRectF(x0, 0, w0 + 8, vh))
        p.fillRect(QtCore.QRectF(x0, 0, w0 + 8, vh), bg)
        papers = [(y, h, pl) for y, h, k, pl in self.drawn if k == "paper"]
        marked = self.marked or (None, None)
        for t, tint, x in self.lanes():
            lw = self.lane_w(t)
            for y, h, _ in papers:
                p.fillRect(QtCore.QRectF(x, y + dy, lw, h), LANE_PAPER)
            for y, h, ln, line in rows:
                if marked[0] is not None and marked[0] <= ln <= marked[1]:
                    p.fillRect(QtCore.QRectF(x, y + dy, lw, h), MARKED_PAPER)
            for y, h, _ in papers:
                p.fillRect(QtCore.QRectF(x, y + dy, 3, h), tint)
            under = self.lane_top(t) + HEAD_H  # its bars start under its head
            for k, ps in enumerate(t["passes"] or []):
                bx = self.bar_x(x, k)
                picked = self.picked == (t["clip"], ps["n"])
                for y, h, ln, line in rows:
                    if line.get("kind") != "dialogue" or y + h + dy <= under or y + dy > vh:
                        continue
                    r = ps["lines"].get(ln)
                    if r is None:
                        continue
                    bh = h - 6
                    if r["status"] == "stopped":
                        bh = min(bh - 14, 38)
                    cell = QtCore.QRectF(bx, y + dy + 3, PASS_W, max(6, bh))
                    path = QtGui.QPainterPath()
                    path.addRoundedRect(cell, 2, 2)
                    if not paint_reading(p, path, r["status"]):
                        p.setPen(QtGui.QPen(QtGui.QColor("#6f6c66"), 1, QtCore.Qt.PenStyle.DashLine))
                        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                        p.drawPath(path)
                    if r["status"] == "stopped":
                        xf = QtGui.QFont(f)
                        xf.setBold(True)
                        xf.setPixelSize(14)
                        p.setFont(xf)
                        p.setPen(QtGui.QColor("#c4432c"))
                        p.drawText(QtCore.QRectF(bx - 2, cell.bottom(), PASS_W + 4, 14), int(QtCore.Qt.AlignmentFlag.AlignCenter), "×")
                        p.setFont(f)
                    if picked:
                        p.setPen(QtGui.QPen(QtGui.QColor("#1d1c1a"), 2))
                        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                        p.drawRoundedRect(cell.adjusted(-1, -1, 1, 1), 2, 2)

    def paint_selections(self, p, rows, dy, vh, f, x0, pw, vw):
        """Each selection, numbered and in its color, round its lines: on its take's
        column in the grid and on its pass's bars in the take's lane if open; the one being
        dragged out dashed."""
        where = {ln: (y + dy, h) for y, h, ln, _ in rows}
        sels = list(enumerate(self.view.selections, 1))
        d = self.sel_drag
        if d is not None and d["moved"]:
            sels.append((0, {"clip": d["take"]["clip"], "n": d["pass"]["n"] if d["pass"] else None, "a": min(d["a"], d["b"]), "b": max(d["a"], d["b"])}))
        bf = QtGui.QFont(f)
        bf.setBold(True)
        bf.setPixelSize(10)
        for k, sel in sels:
            if sel["a"] not in where or sel["b"] not in where:
                continue
            y1 = where[sel["a"]][0]
            y2 = where[sel["b"]][0] + where[sel["b"]][1]
            col = QtGui.QColor(SEL_TINTS[(k - 1) % len(SEL_TINTS)]) if k else QtGui.QColor("#ffffff")
            boxes = []
            for kind, g, t, cx, cw in self.cols:
                if kind == "take" and t["clip"] == sel["clip"]:
                    boxes.append((QtCore.QRectF(x0 + cx + 1, y1, cw - 2, y2 - y1), QtCore.QRectF(pw, 0, vw - pw, vh)))
            for t, tint, lx in self.lanes():
                if t["clip"] != sel["clip"]:
                    continue
                for kk, ps in enumerate(t["passes"] or []):
                    if sel.get("n") is None or ps["n"] == sel["n"]:
                        bx = self.bar_x(lx, kk)
                        boxes.append((QtCore.QRectF(bx - 2, y1, PASS_W + 4, y2 - y1), QtCore.QRectF(self.paper_right(), 0, self.lanes_w(), vh)))
                        if sel.get("n") is not None:
                            break
            for r, clip in boxes:
                p.setClipRect(clip)
                p.setPen(QtGui.QPen(col, 2, QtCore.Qt.PenStyle.DashLine if not k else QtCore.Qt.PenStyle.SolidLine))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r, 3, 3)
                if k:
                    badge = QtCore.QRectF(r.x() + r.width() / 2 - 7, r.y() - 7, 14, 14)
                    p.setBrush(col)
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.drawEllipse(badge)
                    p.setFont(bf)
                    p.setPen(QtGui.QColor("#10151c"))
                    p.drawText(badge, int(QtCore.Qt.AlignmentFlag.AlignCenter), str(k))
        p.setFont(f)

    def paint_lane_heads(self, p, f):
        """The head of each open take's lane, right above the first line the take says
        and at the top once that has scrolled past: its name, each pass's "p1", "p2"
        over its bar, a line in the take's color under them; the take picked from
        highlighted."""
        if not self.open:
            return
        th = self.view.theme()
        bg = th.color("window") if th else QtGui.QColor("#222")
        p.setClipRect(QtCore.QRectF(self.paper_right(), 0, self.lanes_w(), self.viewport().height()))
        for t, tint, x in self.lanes():
            lw = self.lane_w(t)
            p.save()
            p.translate(0, self.lane_top(t))
            p.fillRect(QtCore.QRectF(x, 0, lw, HEAD_H), bg)
            if self.picked and self.picked[0] == t["clip"]:
                p.fillRect(QtCore.QRectF(x, 4, lw, HEAD_H - 4), QtGui.QColor("#2d3a4d"))
            p.fillRect(QtCore.QRectF(x, HEAD_H - 3, lw, 3), tint)
            hf = QtGui.QFont(f)
            hf.setBold(True)
            p.setFont(hf)
            p.setPen(QtGui.QColor("#e6e4df"))
            fm = QtGui.QFontMetrics(hf)
            p.drawText(QtCore.QRectF(x, 8, lw, 16), int(QtCore.Qt.AlignmentFlag.AlignCenter), fm.elidedText(t["name"], QtCore.Qt.TextElideMode.ElideMiddle, int(lw)))
            p.setFont(f)
            p.setPen(QtGui.QColor("#b3b0a8"))
            for k, ps in enumerate(t["passes"] or []):
                p.drawText(QtCore.QRectF(self.bar_x(x, k) - 2, 26, PASS_W + 4, HEAD_H - 30), int(QtCore.Qt.AlignmentFlag.AlignCenter), f"p{ps['n']}")
            p.restore()

    def lane_at(self, x):
        """(take, pass) of the lane bar at x, or None."""
        for t, tint, lx in self.lanes():
            for k, ps in enumerate(t["passes"] or []):
                bx = self.bar_x(lx, k)
                if bx - 1 <= x < bx + PASS_W + 1:
                    return t, ps
        return None

    # The mouse.

    def col_at(self, x):
        x0 = self.cols_left()
        for c in self.cols:
            if x0 + c[3] <= x < x0 + c[3] + c[4]:
                return c
        return None

    def lane_take_at(self, x):
        """The open take whose lane x is in (on a bar of it or beside one), or None."""
        for t, tint, lx in self.lanes():
            if lx <= x < lx + self.lane_w(t):
                return t
        return None

    def sheet_at(self, y):
        """The page whose sheet viewport y is on, or None between sheets."""
        at = y + self.verticalScrollBar().value()
        return next((pl for py, h, k, pl in self.drawn if k == "paper" and py <= at < py + h), None)

    def place_at(self, y):
        """Where viewport y is down the scene's lines, as ShowTakePlace takes it: a line's
        number plus how far down that line (12.5: half way down line 12). The space above
        a line, down from the one before, counts as that line's, so a place goes on down
        between the lines as well as over them; over the first, its top; under the last,
        its end. None with no lines. Notes in the margin sit beside other lines and are
        not counted."""
        dy = -self.verticalScrollBar().value()
        above = last = None  # the bottom of the line before, and its number
        for ry, h, ln, line in self.line_rows():
            if line.get("kind") == "note":
                continue
            top, bottom = ry + dy, ry + dy + h
            if y < bottom:
                start = top if above is None else min(above, top)
                return ln + max(0.0, y - start) / max(1.0, bottom - start)
            above, last = bottom, ln
        return float(last + 1) if last is not None else None

    def row_at(self, y):
        dy = -self.verticalScrollBar().value()
        for ry, h, ln, line in self.line_rows():
            if ry + dy <= y < ry + dy + h:
                return ln, line
        return None

    # The setups as they show: moved by their headings, found, lit.

    def shown_ids(self):
        """The setups with columns in the grid, in their order."""
        return [g["id"] for g, _, _ in self.setup_spans(0)]

    def head_part(self, c, y):
        """What of column `c` viewport y is on: "above" its heading (blank), the heading's
        "name" (the setup's picture and its name), its "slate" row, or its "cells"."""
        top = self.head_top(c[1]["id"])
        if y < top:
            return "above"
        if y < top + self.head() - HEAD_H + NAME_H:
            return "name"
        return "slate" if y < top + self.head() else "cells"

    def place_for(self, x):
        """The place among the setups showing that a heading dropped at x takes: before
        the first whose middle is right of x."""
        spans = self.setup_spans(self.cols_left())
        return next((k for k, (g, sx, w) in enumerate(spans) if x < sx + w / 2), len(spans))

    def drop_x(self, to, x0):
        """Where the line is drawn for a heading dropped at place `to`: between two setups."""
        spans = self.setup_spans(x0)
        if not spans:
            return x0
        if to < len(spans):
            return spans[to][1] - GAP / 2
        return spans[-1][1] + spans[-1][2] + GAP / 2

    def drop_line_x(self, to):
        """Where that line is in the viewport: before the first setup, just clear of the page."""
        x0 = self.cols_left()
        x = self.drop_x(to, x0)
        return max(x, min(self.page_w() + 2, x0)) if to == 0 else x

    def show_setup(self, sid):
        """Setup `sid` scrolled into sight across the grid, its heading lit for a moment.
        False if it has no column."""
        span = next(((x, w) for g, x, w in self.setup_spans(0) if g["id"] == sid), None)
        if span is None:
            return False
        y = self.tops.get(self.starts.get(sid))
        down = self.verticalScrollBar()
        if y is not None and y - self.head() - down.value() > self.viewport().height() - 2 * self.head():
            down.setValue(int(y - self.head() - self.viewport().height() / 3))  # it starts further down the scene: there
        room = max(0, self.viewport().width() - self.page_w())
        bar = self.horizontalScrollBar()
        if span[0] < bar.value() or span[0] + span[1] > bar.value() + room:
            bar.setValue(int(span[0] - max(0, room - span[1]) / 2))
        self.lit = sid
        self.lit_timer.start()
        self.viewport().update()
        return True

    def unlight(self):
        self.lit = None
        self.viewport().update()

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return  # a right-click is its menu's, and opens nothing
        pos = e.position()
        pw = self.page_w()
        add = bool(e.modifiers() & (QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.MetaModifier))
        if pos.x() >= pw:
            c = self.col_at(pos.x())
            if c is None:
                return
            kind, g, t, _, _ = c
            part = self.head_part(c, pos.y())
            if part == "above":
                return  # blank, over the place its setup starts
            if part != "cells":
                # A heading: dragged left or right, its setup moves; let go where it was
                # pressed, a take's slate opens the take as a click on its column does.
                self.head_drag = {"sid": g["id"], "col": c, "x0": pos.x(), "add": add, "moved": False, "to": None}
                return
            if kind == "comb":
                return  # one column for the whole setup: its takes' columns come with Expand
            # A take's column: opened over the page (Ctrl: beside those open), the pass
            # saying the line clicked picked. Dragged down, its lines are a selection.
            row = self.row_at(pos.y())
            if row is not None:
                self.sel_drag = {"take": t, "pass": None, "a": row[0], "b": row[0], "add": add, "y0": pos.y(), "moved": False}
            if add and any(o["clip"] == t["clip"] for o in self.open) and row is not None:
                return  # Ctrl on an open take: maybe another selection; opened or closed on release
            self.open_take(t, add=add)
            if row is not None and any(o["clip"] == t["clip"] for o in self.open):
                best = best_reading(t, row[0])
                if best is not None:
                    self.pick(t["clip"], best["n"])
            return
        if pos.x() >= self.paper_right():
            hit = self.lane_at(pos.x())
            if hit is not None:
                self.pick(hit[0]["clip"], hit[1]["n"])
                row = self.row_at(pos.y()) if pos.y() >= self.lane_top(hit[0]) + HEAD_H else None
                if row is not None:
                    self.sel_drag = {"take": hit[0], "pass": hit[1], "a": row[0], "b": row[0], "add": add, "y0": pos.y(), "moved": False}
            return
        row = self.row_at(pos.y())
        if row is None:
            return
        ln = row[0]
        if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier and self.anchor is not None:
            self.marked = (min(self.anchor, ln), max(self.anchor, ln))
        else:
            self.anchor = ln
            self.marked = (ln, ln) if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else None
            if self.marked is None:
                self.anchor = ln
        self.view.marked_changed()
        self.viewport().update()

    def contextMenuEvent(self, e):
        """Right-click a setup's heading or its column: the setup's menu (hide it, expand
        or collapse it, move it), with the take's own first on a take's column. A take's
        lane over the page: the take's (a note for the pass whose bar was clicked, close
        it, take it off the scene). On the page itself: the Page's menu for the sheet
        clicked."""
        x, y = e.pos().x(), e.pos().y()
        if x >= self.page_w():
            c = self.col_at(x)
            if c is None:
                return e.ignore()  # beside the columns: its panel's menu (panels.Host)
            kind, g, t, _, _ = c
            part = self.head_part(c, y)
            if part == "above":
                return e.ignore()
            row = self.row_at(y) if part == "cells" else None
            take = None if kind == "comb" or part == "name" else t
            return self.setup_menu(g, e.globalPos(), take=take, line=row[0] if row else None)
        if x >= self.paper_right():
            hit = self.lane_at(x)
            take = hit[0] if hit else self.lane_take_at(x)
            if take is None:
                return e.ignore()
            return self.take_menu(take, e.globalPos(), p=hit[1] if hit else None)
        if not self.view.menu(e.globalPos(), self.sheet_at(y)):
            return e.ignore()
        return None

    def take_menu(self, take, at, p=None):
        """A take's right-click, in its lane over the page: for the take, and for pass `p`
        where its bar was clicked."""
        from editbrain_shell import menus as M
        m = M.Menu(self.view.owner.ctx, "page.take", take["name"], help="panel/pages", thing={"take": take["clip"], "scene": self.view.key}, parent=self)
        self.take_entries(m, take, at, p)
        m.exec(at)

    def setup_menu(self, g, at, take=None, line=None):
        """A setup's right-click, on its heading or its column: Expand or Collapse, Hide,
        Move left and right, back in setup order, its Thumbnail, its takes off the scene.
        On a take's own column (`take`), the take's entries first, the note being for the
        pass that says `line` best."""
        from editbrain_shell import menus as M
        thing = {"setup": g["id"], "scene": self.view.key}
        if take is not None:
            m = M.Menu(self.view.owner.ctx, "page.take", take["name"], help="panel/pages", thing=dict(thing, take=take["clip"]), parent=self)
            self.take_entries(m, take, at, best_reading(take, line) if line is not None else None)
            m.section(TX.tr("Setup {setup}", setup=g["id"]))
        else:
            m = M.Menu(self.view.owner.ctx, "page.setup", TX.tr("Setup {setup}", setup=g["id"]), help="panel/pages", thing=thing, parent=self)
        self.setup_entries(m, g, alone=take is None)
        m.exec(at)

    NOTES_LISTED = 3  # a take of up to this many passes lists a note for each; more go in a submenu
    MENU_TAKES = 8  # a setup of up to this many takes lists each to take off by itself

    def take_entries(self, m, take, at, p=None):
        """A take's entries in a menu: open it over the page or close it, close them all,
        a note for a pass (`p` first, where one was clicked), and take it off the scene
        (script.remove_takes, one undo step, the clips kept)."""
        v = self.view
        key = v.key
        opened = any(t["clip"] == take["clip"] for t in self.open)
        others = [t for t in self.open if t["clip"] != take["clip"]]
        if opened:
            m.do(TX.tr("Close"), lambda: self.close_take(take["clip"]))
        else:
            m.do(TX.tr("Open over the page"), lambda: self.open_take(take))
            if self.open:
                m.do(TX.tr("Open beside those open"), lambda: self.open_take(take, add=True))
        m.command("page.close_all", TX.tr("Close all"), why=None if self.open else TX.tr("no take is open over the page"))
        passes = take["passes"] or []
        if passes:
            m.sep()
            noted = v.notes_of_take(take)
            word = lambda q: TX.tr("Note for pass {number}…", number=q['n']) + (f"  “{noted[q['n']]}”" if noted.get(q["n"]) else "")  # noqa: E731
            if p is not None:
                m.do(word(p), lambda: v.edit_note(take, p["n"], at))
            rest = [q for q in passes if p is None or q["n"] != p["n"]]
            if rest:
                into = m if p is None and len(rest) <= self.NOTES_LISTED else m.sub(TX.tr("Note for another pass") if p is not None else TX.tr("Note for a pass"))
                for q in rest:
                    into.do(word(q), lambda q=q: v.edit_note(take, q["n"], at))
        m.sep()
        # The key is beside the entry that does what it does: every take open over the page.
        delete = m.shell.key_text("page.delete_chosen")
        m.do(TX.tr("Remove {take} from scene {scene}", take=take["name"], scene=key), lambda: v.remove_takes([take["clip"]]), key=delete if opened and not others else "")
        if others and opened:
            m.do(TX.tr("Remove the {n} takes open over the page from scene {scene}", n=len(others) + 1, scene=key), lambda: v.remove_takes([t["clip"] for t in self.open]), key=delete)

    def setup_entries(self, m, g, alone=True):
        """A setup's entries in a menu. `alone`: the menu is the setup's own (not under a
        take's entries), so its one take is offered to take off too."""
        v = self.view
        sid, key = g["id"], v.key
        shown = self.shown_ids()
        k = shown.index(sid) if sid in shown else -1
        if g["mode"] == "open":
            m.command("page.expand_setup", TX.tr("Collapse to one column"), setup=sid, how="comb")
        else:
            m.command("page.expand_setup", TX.tr("Expand to its takes"), setup=sid, how="open")
        m.command("page.hide_setup", TX.tr("Hide"), setup=sid)
        m.sep()
        m.command("page.move_setup_left", TX.tr("Move left"), setup=sid, why=None if k > 0 else TX.tr("it is the first showing"))
        m.command("page.move_setup_right", TX.tr("Move right"), setup=sid, why=None if 0 <= k < len(shown) - 1 else TX.tr("it is the last showing"))
        v.order_menu(m)
        m.sep()
        on = g.get("thumb", True)
        m.do(TX.tr("Thumbnail"), lambda: v.set_thumb(sid, not on), checked=on)
        takes = g["takes"]
        if len(takes) > 1 or alone:
            m.sep()
            if len(takes) == 1:
                m.do(TX.tr("Remove {take} from scene {scene}", take=takes[0]["name"], scene=key), lambda: v.remove_takes([takes[0]["clip"]]))
            else:
                m.do(TX.tr("Remove setup {setup}'s {n} takes from scene {scene}", setup=sid, n=len(takes), scene=key), lambda: v.remove_takes([t["clip"] for t in takes]))
                if alone and len(takes) <= self.MENU_TAKES:
                    one = m.sub(TX.tr("Remove one take"))
                    for t in takes:
                        one.do(t["name"], lambda t=t: v.remove_takes([t["clip"]]))

    def mouseDoubleClickEvent(self, e):
        """A setup's heading (its name; a narrow setup's anywhere): the setup expanded to
        its takes, or collapsed to one column. A take's cell, or a pass's bar in its
        lane: that take saying the line (that pass's words) marked in the source monitor
        and played. Where the take says no line (action, a heading, between speeches, a
        speech it leaves out): the take loaded in the source monitor at about that place
        on the page, as the engine works it out from the lines said before and after."""
        pos = e.position()
        take = p = None
        if pos.x() >= self.page_w():
            c = self.col_at(pos.x())
            part = self.head_part(c, pos.y()) if c is not None else "above"
            if part != "cells":
                if part == "name" or (part == "slate" and c[0] == "comb"):
                    self.head_drag = None
                    self.view.set_setup_mode(c[1]["id"], "open" if c[0] == "comb" else "comb")
                return
            take = c[2] if c[0] == "take" else None
        elif pos.x() >= self.paper_right():
            hit = self.lane_at(pos.x())
            take, p = hit if hit is not None else (self.lane_take_at(pos.x()), None)
            if take is not None and pos.y() < self.lane_top(take) + HEAD_H:
                return
        if take is None:
            return
        dy = -self.verticalScrollBar().value()
        speech = next((ln for ry, h, ln, line in self.line_rows() if line.get("kind") == "dialogue" and ry + dy <= pos.y() < ry + dy + h), None)
        if speech is not None and (best_reading(take, speech) is not None or (p is not None and p["lines"].get(speech, {}).get("said"))):
            self.view.play_take_line(take, speech, p)
            return
        place = self.place_at(pos.y())
        if place is not None:
            self.view.show_take_place(take, place, p)

    def mouseReleaseEvent(self, e):
        h, self.head_drag = self.head_drag, None
        if h is not None:
            self.viewport().unsetCursor()
            kind, g, t, _, _ = h["col"]
            if h["moved"]:
                if h["to"] is not None:
                    self.view.move_setup(h["sid"], h["to"], self.shown_ids())
            elif kind == "take" and self.head_part(h["col"], e.position().y()) == "slate":
                self.open_take(t, add=h["add"])  # its slate clicked: the take over the page
            self.viewport().update()
            return
        d = self.sel_drag
        self.sel_drag = None
        if d is None:
            return
        if d["moved"]:
            self.view.add_selection(d["take"], d["pass"], min(d["a"], d["b"]), max(d["a"], d["b"]), d["add"])
        elif d["add"] and d["pass"] is None:
            self.open_take(d["take"], add=True)  # a Ctrl-click, not a drag: open or close it beside the rest
        self.viewport().update()

    def leaveEvent(self, e):
        if self.hover is not None:
            self.hover = None
            self.viewport().update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        h = self.head_drag
        if h is not None and e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            if abs(pos.x() - h["x0"]) > DRAG_START and not h["moved"]:
                h["moved"] = True
                self.viewport().setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            if h["moved"]:
                # Near an edge of the columns, they come across under the pointer.
                bar, edge = self.horizontalScrollBar(), 2 * TAKE_W
                if pos.x() > self.viewport().width() - edge:
                    bar.setValue(bar.value() + TAKE_W)
                elif pos.x() < self.page_w() + edge:
                    bar.setValue(bar.value() - TAKE_W)
                h["to"] = self.place_for(pos.x())
                self.viewport().update()
            return
        d = self.sel_drag
        if d is not None and e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            row = self.row_at(pos.y())
            if row is not None and row[0] != d["b"]:
                d["b"] = row[0]
            if abs(pos.y() - d["y0"]) > 6:
                d["moved"] = True
            self.viewport().update()
            return
        c = self.col_at(pos.x()) if pos.x() >= self.page_w() else None
        if c is not None and self.head_part(c, pos.y()) == "above":
            c = None  # blank, over its heading
        hov = (c[1]["id"], c[2]["clip"] if c[2] else None) if c is not None else None
        if hov != self.hover:
            self.hover = hov
            self.viewport().update()
        tip = self.tip_at(pos, c)
        if tip:
            QtWidgets.QToolTip.showText(e.globalPosition().toPoint(), tip, self)
        else:
            QtWidgets.QToolTip.hideText()

    # What the pointer is over, in words.

    def tip_at(self, pos, c):
        """The tip at `pos`: for column `c` if it is over one, for a take's lane over the
        page, else none."""
        if c is None:
            if self.paper_right() <= pos.x() < self.page_w():
                hit = self.lane_at(pos.x())
                take = hit[0] if hit else self.lane_take_at(pos.x())
                return self.take_tip(take, hit[1] if hit else None) if take is not None else ""
            return ""
        kind, g, t, _, _ = c
        row = self.row_at(pos.y())
        if self.head_part(c, pos.y()) != "cells":
            return self.setup_tip(g)
        if row is not None and kind == "take":
            best, stopped = self.cell_status(t, row[0])
            said = next((p["lines"][row[0]]["said"] for p in t["passes"] or [] if row[0] in p["lines"] and p["lines"][row[0]].get("said")), "")
            bp = best_reading(t, row[0])
            counts = differences(bp["lines"][row[0]], most=2) if bp is not None and best in ("nearly", "different", "stopped") else ""
            speech = row[1].get("kind") == "dialogue"
            notes = self.view.notes_of_take(t)
            how = TX.tr("nearly as written") if best == "nearly" else status_text(best) if best else TX.tr("not in this take")
            if speech:
                first = TX.tr("{take}: {status}, a pass stopped here (a restart)", take=t['name'], status=how) if stopped else f"{t['name']}: {how}"
            else:
                first = TX.tr("{take}, a pass stopped here (a restart)", take=t['name']) if stopped else t["name"]
            return first \
                + (f"\n{counts}" if counts else "") + (f"\n“{said}”" if said else "") \
                + "".join("\n" + TX.tr("Note, pass {number}: {note}", number=n, note=note) for n, note in sorted(notes.items())) \
                + "\n" + (TX.tr("Click to open it over the page (Ctrl: beside those open); double-click to play it, marked, in the source monitor") if bp is not None
                          else TX.tr("Click to open it over the page (Ctrl: beside those open); double-click to load the take at about this place in the source monitor"))
        if row is not None:
            return TX.tr("{setup}: {passes} passes say this line. Right-click to expand the setup to its takes", setup=g['id'], passes=self.comb_count(g, row[0]))
        return ""

    def setup_tip(self, g):
        """A setup's heading: its name whole, its takes and passes, the lines they cover."""
        nums = self.dialogue_numbers()
        nt = len(g["takes"])
        passes = sum(len(t["passes"] or []) for t in g["takes"])
        said = [ln for t in g["takes"] for p in t["passes"] or [] for ln, r in p["lines"].items() if r["status"] != "skipped"]
        span = ""
        if said:
            first, last = nums.get(min(said), min(said) + 1), nums.get(max(said), max(said) + 1)
            span = " · " + (TX.tr("lines {first}–{last}", first=first, last=last) if max(said) != min(said) else TX.tr("lines {first}", first=first))
        angle = next((t.get("angle") for t in g["takes"] if t.get("angle")), "")
        return (f"{g['id']}{f' · {angle}' if angle else ''}: {TX.trn('{n} take', '{n} takes', nt)} · {TX.trn('{n} pass', '{n} passes', passes)}{span}\n"
                + (TX.tr("Drag left or right to move it; double-click its name to collapse it to one column; right-click to hide it, and for more") if g['mode'] == 'open'
                   else TX.tr("Drag left or right to move it; double-click to expand it to its takes; right-click to hide it, and for more")))

    def pass_words(self, take, k):
        """What pass k (from 0) of a take covers, in words: "lines 1–2 · restarts after 2 ·
        1 ad lib"."""
        nums = self.dialogue_numbers()
        num = lambda ln: nums.get(ln, ln + 1)  # noqa: E731
        ps = take["passes"] or []
        pz = ps[k]
        said = [ln for ln, r in pz["lines"].items() if r["status"] != "skipped"]
        cover = TX.tr("lines {first}–{last}", first=num(min(said)), last=num(max(said))) if said and min(said) != max(said) else TX.tr("line {number}", number=num(said[0])) if said else TX.tr("no line")
        if k < len(ps) - 1:
            cover += " · " + TX.tr("restarts after {line}", line=num(last_line(pz)))
        libs = len(pz.get("ad_libs") or [])
        if libs:
            cover += " · " + TX.trn("{n} ad lib", "{n} ad libs", libs)
        return cover

    def take_tip(self, take, p=None):
        """An open take's lane: its picture (where its first pass starts; none with its
        setup's Thumbnail off), its name, its setup and passes, and each pass with what
        it covers and its note; pass `p`, the one whose bar the pointer is on, in bold."""
        import html
        v = self.view
        ps = take["passes"] or []
        notes = v.notes_of_take(take)
        g = next((g for g in self.groups if any(t["clip"] == take["clip"] for t in g["takes"])), None)
        pic = v.thumb_uri(take["clip"], ps[0]["start"] if ps else 0) if g is None or g.get("thumb", True) else ""
        rows = []
        for k, pz in enumerate(ps):
            line = f"{TX.tr('Pass {number}', number=pz['n'])} · {html.escape(self.pass_words(take, k))}"
            if notes.get(pz["n"]):
                line += f" · <i>{html.escape(notes[pz['n']])}</i>"
            rows.append(f"<b>{line}</b>" if p is not None and p["n"] == pz["n"] else line)
        angle = take.get("angle") or take.get("setup") or ""
        head = f"<b>{html.escape(take['name'])}</b><br>{html.escape(str(angle))} · {len(ps)} pass{'es' if len(ps) != 1 else ''}"
        return ("<html>" + (f"<img src='{pic}' width='{THUMB_W * 2}'><br>" if pic else "") + head
                + "".join(f"<br>{r}" for r in rows)
                + "<br>Click a bar to pick its pass; double-click it to play; right-click for its note, or to close the take</html>")


class MiniMap(QtWidgets.QWidget):
    """The whole scene at a glance, in a narrow strip at the grid's right: the setups
    across in their order (hidden ones too, dim), the scene's lines down across all its
    pages, a mark wherever a setup says a line in the grid's own colors, a line at each
    page's end, and a frame round the part of the grid in view. A click or a drag moves
    the view there, down the scene and across the setups; the tip names the setup and
    the line under the pointer; a setup's strip has the setup's right-click.

    It is drawn once into a picture, made again only when the takes, how the setups
    show, their order or the lines' places change (and not while the picture plays);
    scrolling draws that picture and the frame."""
    STRIP = 5  # a setup's strip, where there is room for all of them at that
    DIM = 0.3  # a hidden setup's marks, this much of the others'

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.pix = None  # the marks, as last drawn
        self.dirty = True
        self.setMouseTracking(True)
        self.setToolTip("")
        self.fit()

    def pad(self):
        th = self.view.theme()
        return int(th.size("space_1")) if th is not None else 2

    def fit(self):
        """As wide as its setups need at a strip each, between two and six rows' height."""
        th = self.view.theme()
        row = int(th.size("row_h")) if th is not None else 24
        want = len(getattr(self.view, "groups", [])) * self.STRIP + 2 * self.pad()
        w = max(2 * row, min(6 * row, want))
        if w != self.width() or self.minimumWidth() != w:
            self.setFixedWidth(w)

    def playing(self):
        try:
            return any(m.moving for m in self.view.owner.ctx.monitors.values())
        except Exception:  # noqa: BLE001
            return False

    def invalidate(self):
        """What it shows has changed: drawn again at the next paint, asked for now unless
        the picture is playing (then once it stops: caught_up)."""
        self.dirty = True
        self.fit()
        if not self.playing():
            self.update()

    def caught_up(self):
        """Play has stopped: drawn again if something changed meanwhile."""
        if self.dirty and self.isVisible():
            self.update()

    # Where things are.

    def strips(self):
        """[(setup group, x, w)] every setup's strip across it, in the setups' order."""
        gs = self.view.groups
        pad = self.pad()
        w = (self.width() - 2 * pad) / max(1, len(gs))
        return [(g, pad + k * w, w) for k, g in enumerate(gs)]

    def scale(self):
        """Mini map pixels for one pixel down the scene's pages."""
        return max(1, self.height() - 2 * self.pad()) / max(1.0, self.view.grid.doc_h)

    def y_of(self, doc_y):
        return self.pad() + doc_y * self.scale()

    def marks(self):
        """{(setup, scene line): how the setup says it at its best ("as written",
        "nearly", "different", "stopped")}, for every line a pass of the setup says."""
        out = {}
        for g in self.view.groups:
            for t in g["takes"]:
                for p in t["passes"] or []:
                    for ln, r in p["lines"].items():
                        st = r["status"]
                        if st in SAY and RANK[st] < RANK.get(out.get((g["id"], ln)), 9):
                            out[(g["id"], ln)] = st
        return out

    def mark_colour(self, status, hidden=False):
        """A mark's color: the grid's blue for a line said as written, paler for nearly,
        its amber for said otherwise; a hidden setup's dim."""
        c = QtGui.QColor(SAID if status in ("as written", "nearly") else DIFF_A)
        c.setAlphaF((0.6 if status == "nearly" else 1.0) * (self.DIM if hidden else 1.0))
        return c

    def frame(self):
        """The part of the grid in view, as a rectangle here: down the scene by the
        page's scroll, across from the first setup in sight to the last."""
        grid = self.view.grid
        y = self.y_of(grid.verticalScrollBar().value())
        h = min(self.height() - 2 * self.pad(), grid.viewport().height() * self.scale())
        room = max(0, grid.viewport().width() - grid.page_w())
        left = grid.horizontalScrollBar().value()
        seen = {g["id"] for g, x, w in grid.setup_spans(0) if x + w > left and x < left + room}
        xs = [(x, x + w) for g, x, w in self.strips() if g["id"] in seen]
        x1, x2 = (min(a for a, _ in xs), max(b for _, b in xs)) if xs else (self.pad(), self.width() - self.pad())
        return QtCore.QRectF(x1, y, x2 - x1, h)

    def at(self, pos):
        """(setup group or None, scene line or None, page or None) under `pos`."""
        g = next((g for g, x, w in self.strips() if x <= pos.x() < x + w), None)
        grid = self.view.grid
        doc_y = (pos.y() - self.pad()) / self.scale()
        ln = next((ln for y, h, ln, line in grid.line_rows() if line.get("kind") == "dialogue" and y <= doc_y < y + max(h, 2 / self.scale())), None)
        page = next((pl for y, h, k, pl in grid.drawn if k == "paper" and y <= doc_y < y + h), None)
        return g, ln, page

    def tip_at(self, pos):
        g, ln, page = self.at(pos)
        if g is None:
            return ""
        words = TX.tr("{setup} (hidden)", setup=g["id"]) if g["id"] in self.view.grid.hidden else g["id"]
        if ln is not None:
            n = self.view.grid.dialogue_numbers().get(ln, ln + 1)
            st = self.marks().get((g["id"], ln))
            said = TX.tr("not said") if st is None else TX.tr("nearly as written") if st == "nearly" else TX.tr("a pass stops here") if st == "stopped" else status_text(st)
            words += " · " + TX.tr("line {number}: {status}", number=n, status=said)
        elif page is not None:
            words += " · " + TX.tr("page {number}", number=page)
        return words + "\n" + TX.tr("Click or drag to go there")

    def go(self, pos):
        """The grid moved so the place at `pos` is in the middle of the view: down the
        scene, and across to the setup there if it has a column."""
        grid = self.view.grid
        doc_y = (pos.y() - self.pad()) / self.scale()
        grid.verticalScrollBar().setValue(int(doc_y - grid.viewport().height() / 2))
        g = next((g for g, x, w in self.strips() if x <= pos.x() < x + w), None)
        span = next(((x, w) for sg, x, w in grid.setup_spans(0) if g is not None and sg["id"] == g["id"]), None)
        if span is not None:
            room = max(0, grid.viewport().width() - grid.page_w())
            grid.horizontalScrollBar().setValue(int(span[0] + span[1] / 2 - room / 2))
        self.update()

    # Drawing.

    def rebuild(self):
        th = self.view.theme()
        grid = self.view.grid
        ratio = self.devicePixelRatioF()
        pix = QtGui.QPixmap(int(self.width() * ratio), int(self.height() * ratio))
        pix.setDevicePixelRatio(ratio)
        pix.fill(th.color("sunken") if th is not None else QtGui.QColor(20, 20, 20))
        p = QtGui.QPainter(pix)
        pad, k = self.pad(), self.scale()
        # Each page a band, a line at its end.
        for y, h, kind, pl in grid.drawn:
            if kind == "paper" and th is not None:
                p.fillRect(QtCore.QRectF(pad, self.y_of(y), self.width() - 2 * pad, h * k), th.color("surface"))
                p.fillRect(QtCore.QRectF(0, self.y_of(y + h), self.width(), 1), th.color("line_strong"))
        marks = self.marks()
        rows = [(y, h, ln) for y, h, ln, line in grid.line_rows() if line.get("kind") == "dialogue"]
        hidden = grid.hidden
        for g, x, w in self.strips():
            dim = g["id"] in hidden
            for y, h, ln in rows:
                st = marks.get((g["id"], ln))
                if st is not None:
                    p.fillRect(QtCore.QRectF(x + (0.5 if w > 3 else 0), self.y_of(y), max(1.0, w - (1 if w > 3 else 0)), max(2.0, h * k - 1)), self.mark_colour(st, dim))
        p.end()
        self.pix, self.dirty = pix, False

    def paintEvent(self, e):
        size = QtCore.QSize(int(self.width() * self.devicePixelRatioF()), int(self.height() * self.devicePixelRatioF()))
        if self.pix is None or self.pix.size() != size or (self.dirty and not self.playing()):
            self.rebuild()
        p = QtGui.QPainter(self)
        p.drawPixmap(0, 0, self.pix)
        th = self.view.theme()
        if th is not None:
            p.setPen(QtGui.QPen(th.color("focus"), 1))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(self.frame().adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()

    def resizeEvent(self, e):
        self.dirty = True

    # The mouse.

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.go(e.position())

    def mouseMoveEvent(self, e):
        if e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.go(e.position())
            return
        tip = self.tip_at(e.position())
        if tip:
            QtWidgets.QToolTip.showText(e.globalPosition().toPoint(), tip, self)
        else:
            QtWidgets.QToolTip.hideText()

    def contextMenuEvent(self, e):
        """A setup's strip: the setup's own menu, as its heading's in the grid."""
        g = self.at(QtCore.QPointF(e.pos()))[0]
        if g is None:
            return e.ignore()
        self.view.grid.setup_menu(g, e.globalPos())
        return None


def setup_key(sid):
    """A setup's place in setup order: 1A, 1B … 2A, 10A (numbers as numbers)."""
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", sid)]


def in_order(natural, saved):
    """Setups in the order kept (`saved`, as dragged), any not in it after, in `natural`
    order."""
    have = set(natural)
    first = [s for s in saved or [] if s in have]
    return first + [s for s in natural if s not in set(first)]


def moved_order(order, shown, sid, to):
    """The whole order after setup `sid` is moved to place `to` among those `shown`
    (some may be hidden): it goes right before the shown setup it lands before (after
    the last shown one, at the end of them), and every other setup, hidden ones too,
    keeps its place among the rest."""
    if sid not in shown:
        return list(order)
    others = [s for s in shown if s != sid]
    at = max(0, min(len(others), to - (1 if shown.index(sid) < to else 0)))
    rest = [s for s in order if s != sid]
    k = rest.index(others[at]) if at < len(others) else rest.index(others[-1]) + 1 if others else len(rest)
    return rest[:k] + [sid] + rest[k:]
