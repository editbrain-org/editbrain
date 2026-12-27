"""Bars of buttons: the top and side toolbars, the monitors' button row, and any panel's.

Every bar is a grid of slots, `across` by `down` (one of them 1 or 2), each holding an
action's button (it runs that action, as its key would), nothing, a divider, or the
monitor letter ("which": S or R in the active monitor's color, doing nothing). A bar
is plain data, kept in the layout, so each layout has its own:

    {"across": 30, "down": 1, "size": "medium", "labels": "none",
     "slots": ["editbrain.undo", "editbrain.redo", "-", "", ...]}

size is "small", "medium" or "large"; labels "none", "keys" or "names" (under each
button). While the Buttons panel is open the bars are being customized: every slot
shows, a button drags to another slot or bar (Ctrl copies) or off a bar to take it off,
× takes it off, and the Buttons panel's buttons drag on. A bar's right-click menu sets
its slots, size and labels.

The toolbars (Toolbar) are the main window's own, docked at any edge or floating (Qt's);
the monitors' row is a panel (kinds/buttonbar.py). Nothing that resizes a bar happens
while playing, as nothing resizes a monitor then.
"""

import base64
import json
import weakref

import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import icons as I
from editbrain_shell import layout as L

MIME = "application/x-editbrain-button"
EMPTY, DIVIDER, WHICH = "", "-", "which"
BY_MONITOR = "editbrain.match_frame_by_monitor"
SIZES = {"small": 24, "medium": 30, "large": 38}  # a button's side, in points
LABELS = ("none", "keys", "names")
GAP = 2  # between buttons
NAME_W = 66  # a slot's width with names under the buttons
MOST = 60  # slots across or down, at most

TOP = ["editbrain.undo", "editbrain.redo", "project.save", DIVIDER,
       "editbrain.splice_in", "editbrain.overwrite", "editbrain.fit_to_fill", "editbrain.lift", "editbrain.extract", "editbrain.add_edit",
       "editbrain.join_edit", DIVIDER, "transition.quick", "transition.dip_black", "transition.remove", DIVIDER,
       "timeline.snapping", "timeline.zoom_out", "timeline.zoom_in", "timeline.zoom_fit", DIVIDER,
       "bins.new_bin", "bin.ingest", "editbrain.new_sequence", "bin.subclip", DIVIDER,
       "audio.mixer", "colour.layout", "window.scopes", "title.new", DIVIDER, "output.render_again", "shell.settings", "shell.buttons", "help.note_bug"]
SIDE = ["editbrain.previous_edit", "editbrain.next_edit", "trim.mode", "timeline.trim_left_10", "timeline.trim_left_1",
        "timeline.trim_right_1", "timeline.trim_right_10", DIVIDER, "timeline.new_video_track", "timeline.new_audio_track",
        "timeline.taller", "timeline.shorter", DIVIDER, "timeline.select_left", "timeline.select_right", "timeline.let_go"]
MONITORS = [WHICH, DIVIDER, "editbrain.mark_in", "editbrain.mark_out", "editbrain.clear_marks", DIVIDER, "editbrain.go_to_in",
            "editbrain.previous_edit", "editbrain.step_back", "editbrain.shuttle_back", "editbrain.stop", "editbrain.shuttle_forward",
            "editbrain.step_forward", "editbrain.next_edit", "editbrain.go_to_out", DIVIDER, "editbrain.splice_in", "editbrain.overwrite",
            DIVIDER, "editbrain.lift", "editbrain.extract", "editbrain.add_edit", "transition.quick", BY_MONITOR, EMPTY, "editbrain.gang"]


def default_toolbars():
    """The toolbars a layout without its own has: the top one along the window's top, the
    side one down its left."""
    return {"top": {"across": len(TOP), "down": 1, "size": "medium", "labels": "none", "slots": list(TOP), "area": "top"},
            "side": {"across": 1, "down": len(SIDE), "size": "medium", "labels": "none", "slots": list(SIDE), "area": "timeline"}}


def default_monitor_bar():
    return {"across": len(MONITORS), "down": 1, "size": "medium", "labels": "keys", "slots": list(MONITORS)}


def normal(c):
    """A bar's settings made whole: sizes in range (one of across and down 1 or 2), the
    slots as many as it has room for."""
    c = dict(c or {})
    across = max(1, min(MOST, int(c.get("across") or 1)))
    down = max(1, min(MOST, int(c.get("down") or 1)))
    if across > 2 and down > 2:
        down = 2
    slots = [s if isinstance(s, str) else EMPTY for s in (c.get("slots") or [])]
    slots = (slots + [EMPTY] * (across * down))[:max(across * down, len(slots))]
    # More slots than room: the ones past it go, but never a button while there is an empty slot to keep instead.
    while len(slots) > across * down:
        i = max((i for i, s in enumerate(slots) if s in (EMPTY, DIVIDER)), default=len(slots) - 1)
        slots.pop(i)
    return {**c, "across": across, "down": down, "size": c.get("size") if c.get("size") in SIZES else "medium",
            "labels": c.get("labels") if c.get("labels") in LABELS else "none", "slots": slots}


def transposed(c):
    """The same buttons the other way round: across becomes down."""
    a, d, s = c["across"], c["down"], c["slots"]
    return {**c, "across": d, "down": a, "slots": [s[r * a + col] for col in range(a) for r in range(d)]}


def placed(slots, i, name, zone):
    """The slots with `name` put at slot i: on it ("on", taking its place), or before or
    after it, the buttons from there on moving along into the first empty slot (or back,
    if none is after). None if the bar is full."""
    slots = list(slots)
    if zone == "on":
        slots[i] = name
        return slots
    at = i + (zone == "after")
    after = next((j for j in range(at, len(slots)) if slots[j] == EMPTY), None)
    if after is not None:
        slots[at + 1:after + 1] = slots[at:after]
        slots[at] = name
        return slots
    before = next((j for j in range(at - 1, -1, -1) if slots[j] == EMPTY), None)
    if before is None:
        return None
    slots[before:at - 1] = slots[before + 1:at]
    slots[at - 1] = name
    return slots


def as_shown(name):
    """The action a button is labeled and tipped as (its drawing is its own): Match frame
    by monitor as the one it runs with the active monitor (reverse on the source)."""
    if name == BY_MONITOR:
        return "editbrain.reverse_match_frame" if STATES.active == "source" else "editbrain.match_frame"
    return name


class States:
    """What makes a button "on" (drawn filled), kept from the engine's stream so a bar
    paints without asking: snapping, the active monitor's guides, which monitor is
    active."""

    def __init__(self):
        self.snap = True
        self.linked = True  # timeline.linked
        self.tools_shown = True  # timeline.tools
        self.guides = False
        self.active = "record"
        self.ganged = False
        self.waveform = False

    def on(self, shell, name):
        if name == "timeline.snapping":
            return self.snap
        if name.startswith("timeline.tool_"):
            return getattr(shell, "timeline_tool", "arrow") == name.removeprefix("timeline.tool_")
        if name == "timeline.linked":
            return self.linked
        if name == "timeline.show_tools":
            return self.tools_shown
        if name == "monitor.toggle_guides":
            return self.guides
        if name == "monitor.toggle_waveform":
            return self.waveform
        if name == "editbrain.gang":
            return self.ganged
        if name == "trim.mode":
            return bool(getattr(shell, "trim_mode", False))
        if name == "shell.full_screen":
            return bool(shell.windows) and shell.windows[0].isFullScreen()
        return False

    def event(self, ev):
        """Whether the event changed anything a bar shows."""
        if ev.HasField("preference") and ev.preference.key in ("timeline.snap", "timeline.linked", "timeline.tools"):
            v = ev.preference.removed or json.loads(ev.preference.value_json) is not False
            setattr(self, {"timeline.snap": "snap", "timeline.linked": "linked", "timeline.tools": "tools_shown"}[ev.preference.key], v)
            return True
        if ev.HasField("status"):
            return self.status(ev.status)
        return False

    def status(self, st):
        was = (self.guides, self.active, self.ganged, self.waveform)
        self.ganged = any(m.ganged for m in st.monitors)
        for m in st.monitors:
            if m.active:
                self.active = {1: "record", 2: "source"}.get(m.monitor, self.active)
                try:
                    g = json.loads(m.guides_json or "{}")
                except ValueError:
                    g = {}
                self.guides = any(v for v in g.values())
            if m.monitor == 2:
                try:
                    self.waveform = bool(json.loads(m.waveform_json or "{}").get("on"))
                except ValueError:
                    self.waveform = False
        return (self.guides, self.active, self.ganged, self.waveform) != was


class Bar(QtWidgets.QWidget):
    """A grid of buttons, painted (a bar of 30 repaints in well under a millisecond).
    `get()` is its settings; `put(settings)` keeps a change; `menu(menu)` adds its
    owner's items to the right-click menu; `default()`, its settings to put back."""

    def __init__(self, shell, get, put, menu=None, default=None, monitor=False):
        super().__init__()
        self.shell, self.get, self.put_, self.owner_menu, self.default = shell, get, put, menu, default
        self.monitor = monitor  # the monitors' bar: its buttons outlined in the active monitor's color
        self.hover = self.pressed = None  # slot under the mouse; (slot, where) pressed
        self.drop = None  # (slot, "before" | "on" | "after") a drag would land on
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        bars(shell).add(self)
        self.refit()

    # Shape.

    @property
    def c(self):
        """Its settings made whole: a copy, to change and put."""
        n = self.n()
        return {**n, "slots": list(n["slots"])}

    def n(self):
        """Its settings made whole, to read: made again only when they change."""
        raw = self.get()
        if raw is not getattr(self, "_raw", None):
            self._raw, self._n = raw, normal(raw)
        return self._n

    def slot_size(self):
        c = self.n()
        side = SIZES[c["size"]]
        w = max(side, NAME_W) if c["labels"] == "names" else side
        h = side
        if c["labels"] != "none":
            # A second line where a name or a key is too long for one: wrapped, not cut
            # short ("Quick tran…", "Shif…").
            m = QtGui.QFontMetrics(self.label_font())
            two = any(len(self.label_lines(n, c["labels"], w, m)) > 1 for n in c["slots"][:c["across"] * c["down"]] if n not in (EMPTY, DIVIDER))
            h += max(self.fontMetrics().height(), m.height() * (2 if two else 1))
        return w, h

    def label_font(self):
        small = QtGui.QFont(self.font())
        small.setPointSizeF(max(6.0, self.font().pointSizeF() * 0.8))
        return small

    def label_lines(self, name, labels, width, m):
        """What is written under a button, on one line or two: a name broken between its
        words, a key after a + ("Shift+" over "Z"); a line still too long is cut short."""
        text = self.label(name, labels)
        if not text or m.horizontalAdvance(text) <= width:
            return [text] if text else []
        parts = text.split(" ") if labels != "keys" else [p + "+" for p in text.split("+")[:-1]] + [text.split("+")[-1]]
        join = " " if labels != "keys" else ""
        best = None
        for k in range(1, len(parts)):
            a, b = join.join(parts[:k]), join.join(parts[k:])
            wide = max(m.horizontalAdvance(a), m.horizontalAdvance(b))
            if best is None or wide < best[0]:
                best = (wide, [a, b])
        lines = best[1] if best else [text]
        if labels == "keys":
            # A modifier's name is a little wider than a small button ("Shift+"): written
            # whole, over the gap to its neighbors, where cut short it read "Shif…".
            return lines
        return [m.elidedText(x, QtCore.Qt.TextElideMode.ElideRight, width) for x in lines]

    def _sized(self, c):
        self._slot_of, self._slot = c, self.slot_size()
        return self._slot

    def sizeHint(self):
        c = self.n()
        w, h = self.slot_size()
        return QtCore.QSize(c["across"] * w + (c["across"] - 1) * GAP, c["down"] * h + (c["down"] - 1) * GAP)

    def refit(self):
        """Its size: all its buttons if there is room, else as few as one slot along its
        length (the rest on its » menu), never less across."""
        full = self.sizeHint()
        w, h = self.slot_size()
        P = QtWidgets.QSizePolicy.Policy
        if self.vertical():
            self.setMinimumSize(full.width(), min(full.height(), 2 * h + GAP))
            self.setSizePolicy(P.Fixed, P.Preferred)
        else:
            self.setMinimumSize(min(full.width(), 2 * w + GAP), full.height())
            self.setSizePolicy(P.Preferred, P.Fixed)
        self.setMaximumSize(full)
        self.updateGeometry()
        w = self.parentWidget()
        while w is not None and not hasattr(w, "fit_bars"):
            w = w.parentWidget()
        if w is not None:
            w.fit_bars()
        self.update()

    def rect_of(self, i):
        c = self.n()
        w, h = self._slot if getattr(self, "_slot_of", None) is c else self._sized(c)
        r, col = divmod(i, c["across"])
        return QtCore.QRect(col * (w + GAP), r * (h + GAP), w, h)

    def slot_at(self, pos):
        c = self.n()
        hidden = self.hidden()
        for i in range(c["across"] * c["down"]):
            if i not in hidden and self.rect_of(i).adjusted(-GAP, -GAP, GAP, GAP).contains(pos):
                return i
        return None

    def shown(self):
        """How many columns (rows, down the side) there is room for: all, or fewer, the
        last of them then holding the » button."""
        c = self.n()
        w, h = self._slot if getattr(self, "_slot_of", None) is c else self._sized(c)
        if self.vertical():
            return min(c["down"], max(1, (self.height() + GAP) // (h + GAP)))
        return min(c["across"], max(1, (self.width() + GAP) // (w + GAP)))

    def hidden(self):
        """The slots with no room, and the » slot (the first of the last column or row
        shown) if any are: {slot: True if it is »}."""
        c = self.n()
        n = self.shown()
        total = c["down"] if self.vertical() else c["across"]
        if n >= total:
            return {}
        keep = n - 1  # columns or rows of buttons; the next one holds »
        out = {}
        for i in range(c["across"] * c["down"]):
            r, col = divmod(i, c["across"])
            along = r if self.vertical() else col
            if along >= keep:
                out[i] = along == keep and (col if self.vertical() else r) == 0
        return out

    def more(self, at):
        """The » menu: the buttons with no room, each its command (its key, its help)."""
        from . import menus as M
        mm = M.Menu(A.Context(self.shell, self.shell.focused_panel()), "toolbar.slot", help="panel/buttons", parent=self)
        c = self.n()
        for i, is_more in self.hidden().items():
            name = c["slots"][i]
            if name in (EMPTY, DIVIDER, WHICH):
                continue
            q = mm.command(as_shown(name), I.short(as_shown(name)))
            pm = I.pixmap(name, 16, self.shell.theme, self.devicePixelRatioF())
            if q is not None and pm is not None:
                q.setIcon(QtGui.QIcon(pm))
        if mm.q.isEmpty():
            mm.none(TX.tr("Nothing more"))
        mm.exec(at)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.update()

    def vertical(self):
        c = self.n()
        return c["down"] > c["across"]

    def put(self, c, resizes=False):
        """Keep new settings; one that resizes the bar waits for play to stop."""
        if resizes and self.shell.playing:
            self.shell.refused(self)
            return False
        self.put_(normal(c))
        self.refit()
        return True

    # Painting.

    def paintEvent(self, _):
        t = self.shell.theme
        c = self.n()
        editing = customising(self.shell)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        side = SIZES[c["size"]]
        icon = round(side * 0.66)
        ratio = self.devicePixelRatioF()
        small = self.label_font()
        small_m = QtGui.QFontMetrics(small)
        # Made once a paint, not once a button.
        dashed = QtGui.QPen(t.color("divider"), 1, QtCore.Qt.PenStyle.DashLine)
        monitor = t.color("source_monitor" if STATES.active == "source" else "record_monitor")
        edge = dashed if editing else QtGui.QPen(monitor if self.monitor else t.color("divider"), 1)
        edge_on = QtGui.QPen(monitor if self.monitor else t.color("focus"), 1, QtCore.Qt.PenStyle.DashLine if editing else QtCore.Qt.PenStyle.SolidLine)
        fills = {k: t.color(k) for k in ("highlight", "on", "raised", "button")}
        radius = float(t.size("radius_m"))
        clear = QtGui.QColor(0, 0, 0, 0)
        vertical = self.vertical()
        hidden = self.hidden()
        for i, name in enumerate(c["slots"][:c["across"] * c["down"]]):
            r = self.rect_of(i)
            if i in hidden:
                if hidden[i]:
                    box = QtCore.QRectF(r.x() + (r.width() - side) / 2, r.y(), side, side)
                    p.setPen(edge)
                    p.setBrush(fills["raised" if self.hover == i else "button"])
                    p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
                    p.setPen(t.color("text"))
                    p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, "»")
                continue
            if editing:
                p.setPen(dashed)
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QtCore.QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            if name == EMPTY:
                continue
            if name == DIVIDER:
                p.setPen(QtGui.QPen(t.color("line_strong"), 1))
                ctr = QtCore.QRectF(r).center()
                if vertical:
                    p.drawLine(QtCore.QPointF(r.left() + 4, ctr.y()), QtCore.QPointF(r.right() - 4, ctr.y()))
                else:
                    p.drawLine(QtCore.QPointF(ctr.x(), r.top() + 4), QtCore.QPointF(ctr.x(), r.bottom() - 4))
                continue
            box = QtCore.QRectF(r.x() + (r.width() - side) / 2, r.y(), side, side)
            if name == WHICH:
                f = QtGui.QFont(self.font())
                f.setPixelSize(round(side * 0.8))
                f.setBold(True)
                p.setFont(f)
                p.setPen(monitor)
                p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, "S" if STATES.active == "source" else "R")
            else:
                on = STATES.on(self.shell, name)
                down = self.pressed is not None and self.pressed[0] == i and self.hover == i
                hover = self.hover == i
                # The icon button's face (docs/design-guide.md): on a toolbar, no face at
                # rest, raised under the mouse; a monitor bar's keep their outline in the
                # active monitor's color, which says which monitor they act on. On is a
                # lifted fill with a light line under it.
                if self.monitor or editing:
                    p.setPen(edge_on if on else edge)
                    p.setBrush(fills["highlight" if down else "on" if on else "raised" if hover else "button"])
                elif down or on or hover:
                    p.setPen(QtGui.QPen(t.color("line_strong"), 1) if hover or down else QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(fills["highlight" if down else "on" if on else "raised"])
                else:
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(clear)
                p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
                if on:
                    p.save()
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
                    p.fillRect(QtCore.QRectF(box.left() + radius, box.bottom() - 2, max(1.0, box.width() - 2 * radius), 2), t.color("focus"))
                    p.restore()
                pm = I.pixmap(name, icon, t, ratio, on=on)
                if pm is not None:
                    p.drawPixmap(QtCore.QPointF(box.center().x() - icon / 2, box.center().y() - icon / 2), pm)
                else:  # an action with no icon (a plugin's): its title's first letter
                    a = A.ACTIONS.get(name)
                    p.setPen(t.color("text"))
                    p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, (a.title[:1] if a else "?").upper())
            if c["labels"] != "none":
                lines = self.label_lines(name, c["labels"], r.width(), small_m)
                p.setFont(small)
                p.setPen(t.color("text_dim"))
                room = (r.height() - side) // max(small_m.height(), 1)
                if len(lines) > max(room, 1):  # the keys changed since it was sized: on one line until it is sized again
                    lines = [small_m.elidedText(self.label(name, c["labels"]), QtCore.Qt.TextElideMode.ElideRight, r.width())]
                    self.updateGeometry()
                    self._slot_of = None
                for k, line in enumerate(lines):
                    over = max(0, (small_m.horizontalAdvance(line) - r.width() + 1) // 2)
                    lr = QtCore.QRect(r.x() - over, round(box.bottom()) + k * small_m.height(), r.width() + 2 * over, small_m.height())
                    p.drawText(lr, QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop, line)
            if editing:
                x = self.cross(i)
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("overwrite"))
                p.drawEllipse(x)
                p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.4))
                k = x.adjusted(3.5, 3.5, -3.5, -3.5)
                p.drawLine(k.topLeft(), k.bottomRight())
                p.drawLine(k.topRight(), k.bottomLeft())
        if self.drop is not None:
            i, zone = self.drop
            r = QtCore.QRectF(self.rect_of(i))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("trim"))
            if zone == "on":
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.setPen(QtGui.QPen(t.color("trim"), 2))
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
            elif self.vertical():
                y = r.top() - GAP / 2 if zone == "before" else r.bottom() + GAP / 2
                p.drawRoundedRect(QtCore.QRectF(r.left(), y - 1.5, r.width(), 3), 1.5, 1.5)
            else:
                x = r.left() - GAP / 2 if zone == "before" else r.right() + GAP / 2
                p.drawRoundedRect(QtCore.QRectF(x - 1.5, r.top(), 3, r.height()), 1.5, 1.5)

    def cross(self, i):
        """Where a slot's × is, while customizing."""
        r = self.rect_of(i)
        return QtCore.QRectF(r.right() - 11, r.top() - 1, 12, 12)

    def label(self, name, labels):
        name = as_shown(name)
        if name == WHICH:
            return ""
        if labels == "keys":
            return self.shell.key_text(name)
        return I.short(name)

    def tip(self, name):
        name = as_shown(name)
        if name == WHICH:
            return TX.tr("The active monitor: S for source, R for record. It does nothing; it shows which monitor the buttons act on.")
        a = A.ACTIONS.get(name)
        if a is None:
            return TX.tr("{name}: no such action now", name=name)
        key = self.shell.key_text(name)
        return f"{a.title}" + (f"  ({key})" if key else "")

    # The mouse.

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:
            i = self.slot_at(e.pos())
            name = self.c["slots"][i] if i is not None else EMPTY
            if name not in (EMPTY, DIVIDER):
                QtWidgets.QToolTip.showText(e.globalPos(), self.tip(name), self)
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().event(e)

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def panel_id(self):
        """The panel this bar is (a bar of buttons in the layout), or None (a window's own
        toolbar)."""
        w = self.parentWidget()
        while w is not None and not (hasattr(w, "panel") and hasattr(w, "instance")):
            w = w.parentWidget()
        return w.panel["id"] if w is not None else None

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        pos = e.position().toPoint()
        pid = self.panel_id()
        if e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier and pid and not customising(self.shell):
            # Alt-drag: the whole bar picked up and docked elsewhere, as a tab is (a bar has none).
            self.bar_drag = pos
            return
        more = next((j for j, m in self.hidden().items() if m and self.rect_of(j).contains(pos)), None)
        if more is not None:
            self.more(self.mapToGlobal(self.rect_of(more).bottomLeft()))
            return
        i = self.slot_at(pos)
        if i is None:
            return
        name = self.c["slots"][i]
        if customising(self.shell) and name != EMPTY and self.cross(i).contains(QtCore.QPointF(pos)):
            self.take_off(i)
            return
        self.pressed = (i, pos)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        start = getattr(self, "bar_drag", None)
        if start is not None:
            if (pos - start).manhattanLength() > QtWidgets.QApplication.startDragDistance():
                self.bar_drag = None
                pid = self.panel_id()
                if pid and not self.shell.refused(self, e.globalPosition().toPoint()):
                    self.shell.drag(pid, self)
            return
        i = self.slot_at(pos)
        if i != self.hover:
            self.hover = i
            self.update()
        if (self.pressed is not None and customising(self.shell) and self.c["slots"][self.pressed[0]] != EMPTY
                and (pos - self.pressed[1]).manhattanLength() > QtWidgets.QApplication.startDragDistance()):
            j, self.pressed = self.pressed[0], None
            self.drag(j)

    def mouseReleaseEvent(self, e):
        if getattr(self, "bar_drag", None) is not None:
            self.bar_drag = None
            return
        pressed, self.pressed = self.pressed, None
        self.update()
        if pressed is None or e.button() != QtCore.Qt.MouseButton.LeftButton or customising(self.shell):
            return
        i = self.slot_at(e.position().toPoint())
        name = self.c["slots"][i] if i is not None else EMPTY
        if i == pressed[0] and name not in (EMPTY, DIVIDER, WHICH):
            A.run(A.Context(self.shell, self.shell.focused_panel()), name)
            self.update()

    # Customizing.

    def take_off(self, i):
        c = self.c
        c["slots"][i] = EMPTY
        self.put(c)

    def drag(self, i):
        name = self.c["slots"][i]
        d = QtGui.QDrag(self)
        m = QtCore.QMimeData()
        m.setData(MIME, json.dumps({"action": name}).encode())
        d.setMimeData(m)
        pm = I.pixmap(name, 26, self.shell.theme, self.devicePixelRatioF())
        if pm is not None:
            d.setPixmap(pm)
        DRAG.update(source=self, slot=i, landed=False)
        d.exec(QtCore.Qt.DropAction.MoveAction | QtCore.Qt.DropAction.CopyAction, QtCore.Qt.DropAction.MoveAction)
        if not DRAG["landed"]:  # dropped off every bar: taken off
            self.take_off(i)
        DRAG.update(source=None, slot=None, landed=False)

    def land(self, name, i, zone, source=None, slot=None, copy=False):
        """A button dropped on slot i ("on" it, or "before" or "after" it), from this or
        another bar's `slot` (moved, unless copy) or from the Buttons panel (source None).
        Onto another button, a moved one swaps with it. False if the bar is full."""
        c = self.c
        slots = list(c["slots"])
        moved = source is not None and not copy
        if moved and source is self:
            if zone == "on":
                slots[slot], slots[i] = slots[i], name
            else:
                slots[slot] = EMPTY
                slots = placed(slots, i, name, zone)
        else:
            swapped = slots[i] if zone == "on" and moved and slots[i] not in (EMPTY, WHICH) else EMPTY
            slots = placed(slots, i, name, zone)
            if slots is not None and moved:
                sc = source.c
                sc["slots"][slot] = swapped
                source.put(sc)
        if slots is None:
            self.shell.say(TX.tr("This bar is full: give it more slots (right-click it)"))
            return False
        self.put({**c, "slots": slots})
        return True

    def zone(self, pos):
        i = self.slot_at(pos)
        if i is None:
            return None
        r = self.rect_of(i)
        along, start, length = (pos.y(), r.top(), r.height()) if self.vertical() else (pos.x(), r.left(), r.width())
        f = (along - start) / max(1, length)
        return i, "before" if f < 0.25 else "after" if f > 0.75 else "on"

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME) and customising(self.shell):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if not e.mimeData().hasFormat(MIME):
            return
        copy = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier) or DRAG["source"] is None
        e.setDropAction(QtCore.Qt.DropAction.CopyAction if copy else QtCore.Qt.DropAction.MoveAction)
        e.accept()
        z = self.zone(e.position().toPoint())
        if z != self.drop:
            self.drop = z
            self.update()

    def dragLeaveEvent(self, _):
        self.drop = None
        self.update()

    def dropEvent(self, e):
        z, self.drop = self.zone(e.position().toPoint()), None
        self.update()
        if z is None or not e.mimeData().hasFormat(MIME):
            return
        name = json.loads(bytes(e.mimeData().data(MIME)).decode())["action"]
        copy = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
        DRAG["landed"] = True  # full or not, it was dropped on a bar: not taken off
        if self.land(name, *z, source=DRAG["source"], slot=DRAG["slot"], copy=copy):
            e.setDropAction(QtCore.Qt.DropAction.CopyAction if copy or DRAG["source"] is None else QtCore.Qt.DropAction.MoveAction)
            e.accept()
        else:
            e.ignore()

    # Its menu.

    def put_back(self):
        """Its default buttons, size and labels again (a toolbar stays where it is)."""
        d = normal(self.default())
        if "area" in self.c:
            d["area"] = self.c["area"]
        return self.put(d, resizes=True)

    def contextMenuEvent(self, e):
        from . import menus as M
        i = self.slot_at(e.pos())
        c = self.c
        name = c["slots"][i] if i is not None else EMPTY
        a = A.ACTIONS.get(name)
        mm = M.Menu(A.Context(self.shell, self.shell.focused_panel()), "toolbar.slot", help=f"action/{name}" if a else "panel/buttons",
                    thing={"action": name if a else None}, parent=self)
        m = mm.q
        if a is not None:  # the button's own command first: run it, its key, its help
            mm.section(a.title)
            mm.command(as_shown(name), TX.tr("Run it"))
            mm.command("shell.keyboard", TX.tr("Change its key…"), action=as_shown(name))
            mm.sep()
        if customising(self.shell):
            mm.do(TX.tr("Done customizing"), lambda: done_customising(self.shell))
        else:
            mm.command("shell.buttons", TX.tr("Customize buttons…"))
        mm.sep()
        slots = QtWidgets.QWidgetAction(m)
        row = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(row)
        h.setContentsMargins(24, 4, 12, 4)
        h.addWidget(QtWidgets.QLabel(TX.tr("Slots")))
        across = QtWidgets.QSpinBox(minimum=1, maximum=MOST, value=c["across"])
        down = QtWidgets.QSpinBox(minimum=1, maximum=MOST, value=c["down"])
        across.setAccessibleName(TX.tr("Slots across"))
        down.setAccessibleName(TX.tr("Slots down"))
        h.addWidget(across)
        h.addWidget(QtWidgets.QLabel("×"))
        h.addWidget(down)
        h.addWidget(QtWidgets.QLabel("across × down"))
        slots.setDefaultWidget(row)
        m.addAction(slots)
        mm.choice(TX.tr("Button size"), [("small", TX.tr("Small")), ("medium", TX.tr("Medium")), ("large", TX.tr("Large"))], c["size"], lambda s: self.put({**self.c, "size": s}, resizes=True))
        mm.choice(TX.tr("Under the buttons"), list(zip(LABELS, (TX.tr("Nothing"), TX.tr("Their keys"), TX.tr("Their names")))), c["labels"],
                  lambda lab: self.put({**self.c, "labels": lab}, resizes=True))
        if i is not None:
            mm.sep()
            if name not in (EMPTY, DIVIDER, WHICH):
                a = A.ACTIONS.get(name)
                mm.do(TX.tr("Take off {button}", button=a.title if a else name), lambda: self.take_off(i))
            elif name != EMPTY:
                mm.do(TX.tr("Empty this slot"), lambda: self.take_off(i))
            if name != DIVIDER:
                mm.do(TX.tr("Put a divider here"), lambda: self.put({**self.c, "slots": self.c["slots"][:i] + [DIVIDER] + self.c["slots"][i + 1:]}))
            if name != WHICH:
                mm.do(TX.tr("Put the monitor letter here"), lambda: self.put({**self.c, "slots": self.c["slots"][:i] + [WHICH] + self.c["slots"][i + 1:]}))
        if self.default is not None:
            mm.sep()
            mm.do(TX.tr("Put back its default buttons"), self.put_back)
        if self.owner_menu is not None:
            mm.sep()
            self.owner_menu(mm)
        pid = self.panel_id()
        if pid and hasattr(self.shell, "move_entries"):
            mm.sep()
            # It has no tab to drag (or Alt-drag it): moved from here instead.
            self.shell.move_entries(mm.sub(TX.tr("Move this bar")).q, pid, e.globalPos())
        mm.exec(e.globalPos())
        if (across.value(), down.value()) != (c["across"], c["down"]):
            self.put({**self.c, "across": across.value(), "down": down.value()}, resizes=True)


DRAG = {"source": None, "slot": None, "landed": False}  # a button being dragged from a bar
STATES = States()


def bars(shell):
    """The bars there are: a bar whose widget Qt has deleted (its Python side kept a
    while) is left out, and forgotten."""
    if not hasattr(shell, "bars"):
        shell.bars = weakref.WeakSet()
    for b in [b for b in shell.bars if not shiboken6.isValid(b)]:
        shell.bars.discard(b)
    return shell.bars


def customising(shell):
    return getattr(shell, "customising", False)


def set_customising(shell, on):
    if customising(shell) != on:
        shell.customising = on
        for b in list(bars(shell)):
            b.update()


def done_customising(shell):
    """Close the Buttons panel, which ends customizing."""
    for pid, h in list(shell.widgets.items()):
        if h.panel["kind"] == "buttons":
            shell.close_in_place([pid])
    set_customising(shell, False)


def on_event(shell, ev):
    if STATES.event(ev):
        for b in list(bars(shell)):
            b.update()


def repaint(shell):
    for b in list(bars(shell)):
        b.update()


class Toolbar(QtWidgets.QToolBar):
    """The main window's top or side toolbar: a bar Qt docks at any edge or floats.
    Docked down a side, a bar wider than tall turns round, and back."""

    def __init__(self, shell, window, tid, title):
        super().__init__(title)
        self.shell, self.window_, self.tid = shell, window, tid
        self.setObjectName(f"toolbar_{tid}")
        self.parked = False  # in the band above the timeline (kinds/toolband.py), not at an edge
        self.config = normal(default_toolbars()[tid])
        self.bar = Bar(shell, lambda: self.config, self._put, self._menu, lambda: default_toolbars()[tid])
        self.addWidget(self.bar)
        self.setFloatable(True)
        self.orientationChanged.connect(self._turned)
        self.topLevelChanged.connect(lambda _: shell.changed())
        self.visibilityChanged.connect(lambda _: shell.changed())

    def set_config(self, c):
        c = normal(c)
        # Turned to lie as the toolbar does (a layout's config for one down the side, given
        # to one lying in the timeline's tool row, would stand on end in it).
        vertical = self.orientation() == QtCore.Qt.Orientation.Vertical
        if vertical != (c["down"] > c["across"]) and c["across"] != c["down"]:
            c = transposed(c)
        if c != self.config:
            self.config = c
            self.bar.refit()

    def _put(self, c):
        self.config = normal(c)
        self.shell.changed()

    def _turned(self, o):
        vertical = o == QtCore.Qt.Orientation.Vertical
        if vertical != (self.config["down"] > self.config["across"]) and self.config["across"] != self.config["down"]:
            self.config = transposed(self.config)
            self.bar.refit()
        self.shell.changed()

    def _menu(self, m):
        """The toolbar's own entries on its bar's menu (`m`, a menus.Menu)."""
        here = "timeline" if self.parked else {v: k for k, v in AREAS.items()}.get(self.window_.toolBarArea(self), "top")
        m.choice(TX.tr("Put it"), [(k, TX.tr(v)) for k, v in PLACES.items()], here, lambda area: A.run(A.Context(self.shell, None), {"action": "shell.toolbar_area", "args": {"toolbar": self.tid, "area": area}}))
        m.do(TX.tr("Hide the {toolbar}", toolbar=self.windowTitle().lower()), lambda: show_toolbar(self.shell, self.tid, False))

    def moveEvent(self, e):
        super().moveEvent(e)
        self.shell.changed()

    def event(self, e):
        # Dragged by its handle, Qt makes room for it at each edge it passes, resizing
        # the monitors again and again: they go blank while it is held, as for a divider.
        t = e.type()
        if t == QtCore.QEvent.Type.MouseButtonPress and e.button() == QtCore.Qt.MouseButton.LeftButton and self.isMovable():
            self.shell.resizing(True)
        elif t == QtCore.QEvent.Type.MouseButtonRelease and self.shell.blanked:
            QtCore.QTimer.singleShot(0, lambda: self.shell.resizing(False))
        return super().event(e)


TITLES = {"top": TX.tr_later("Top toolbar"), "side": TX.tr_later("Side toolbar")}
AREAS = {"top": QtCore.Qt.ToolBarArea.TopToolBarArea, "bottom": QtCore.Qt.ToolBarArea.BottomToolBarArea,
         "left": QtCore.Qt.ToolBarArea.LeftToolBarArea, "right": QtCore.Qt.ToolBarArea.RightToolBarArea}
# Where a toolbar can go: the window's edges, or the band above the timeline.
PLACES = {"top": TX.tr_later("Along the top"), "timeline": TX.tr_later("Above the timeline"), "bottom": TX.tr_later("Along the bottom"),
          "left": TX.tr_later("Down the left"), "right": TX.tr_later("Down the right")}


def band(shell):
    """Where toolbars parked above the timeline go: the timeline's tool row while there is
    a timeline (docs/design-guide.md), else the toolbar band's panel if the layout has one."""
    tl = next((h for h in shell.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)
    if tl is not None and hasattr(tl.instance, "strip"):
        return tl.instance.strip
    h = shell.widgets.get(L.BAND)
    return h.instance if h is not None else None


def make_toolbars(shell, window):
    window.toolbars = {}
    for tid, title in TITLES.items():
        tb = Toolbar(shell, window, tid, TX.tr(title))
        # Parked above the timeline (the side toolbar's default): at the left edge until the
        # timeline's tool row takes it (apply_toolbars, Timeline.take_parked).
        window.addToolBar(AREAS.get(tb.config["area"], AREAS["left"]), tb)
        window.toolbars[tid] = tb


def apply_toolbars(window, saved, state):
    """A layout's toolbars on the main window: their buttons, then where they are (Qt's own
    state, kept as base64), else where they start."""
    tbs = getattr(window, "toolbars", None)
    if not tbs:
        return
    saved = saved or default_toolbars()
    for tid, tb in tbs.items():
        tb.set_config(saved.get(tid) or default_toolbars()[tid])
    # Qt's own state knows only the window's edges: with a toolbar parked in the band
    # above the timeline, the edges are put from each toolbar's area instead.
    parked = any((saved.get(tid) or {}).get("area") == "timeline" for tid in tbs)
    if state and not parked:
        want = QtCore.QByteArray(base64.b64decode(state))
        if bytes(window.saveState()) != bytes(want):
            window.restoreState(want)
    else:
        for tid, tb in tbs.items():
            if (saved.get(tid) or {}).get("area") == "timeline":
                continue
            area = AREAS.get((saved.get(tid) or {}).get("area"), AREAS.get(default_toolbars()[tid]["area"], AREAS["left"]))
            if not tb.parked and window.toolBarArea(tb) != area:
                window.addToolBar(area, tb)
            tb.setVisible((saved.get(tid) or {}).get("shown", True))
    # Parked above the timeline, or come back from there to an edge.
    for tid, tb in tbs.items():
        want = (saved.get(tid) or {}).get("area")
        b = band(window.shell)
        if want == "timeline" and b is not None:
            tb.parked = True
            b.hold(tb)
            tb.setVisible((saved.get(tid) or {}).get("shown", True))
        elif tb.parked:
            tb.parked = False
            if b is not None:
                b.let_go(tb)
            window.addToolBar(AREAS.get(want, AREAS["top"]), tb)
            tb.setMovable(True)


def snapshot_toolbars(window):
    """(their buttons, where they are) for the layout."""
    tbs = getattr(window, "toolbars", None)
    if not tbs:
        return None, None
    names = {v: k for k, v in AREAS.items()}
    out = {}
    for tid, tb in tbs.items():
        out[tid] = {**tb.config, "area": "timeline" if tb.parked else names.get(window.toolBarArea(tb), "top"), "shown": not tb.isHidden()}
    return out, base64.b64encode(bytes(window.saveState())).decode()


def show_toolbar(shell, tid, on=None):
    """Show or hide a toolbar (on None: the other way); refused while playing, as it
    resizes the monitors."""
    win = shell.windows[0] if shell.windows else None
    tb = getattr(win, "toolbars", {}).get(tid) if win else None
    if tb is None:
        return
    on = tb.isHidden() if on is None else on
    if on == (not tb.isHidden()):
        return
    if shell.playing:
        shell.refused()
        return
    tb.setVisible(on)
    shell.changed()


def hold(window, on):
    """While playing a toolbar stays where it is."""
    for tb in getattr(window, "toolbars", {}).values():
        tb.setMovable(not on and not tb.parked)  # parked in the band: moved by its menu


# The bars' actions.

@A.action("shell.buttons", "Buttons…")
def buttons_panel(ctx):
    """The Buttons panel: every button there is, by group, to drag onto the toolbars, the
    monitor buttons or any bar of buttons. While it shows, the bars are customized: drag
    a button to move it (Ctrl copies), off a bar or its × to take it off."""
    sh = ctx.shell
    sh.open_panel({"id": "buttons", "kind": "buttons", "title": TX.tr_later("Buttons")}, next_to="bins" if "bins" in sh.widgets else ctx.panel["id"] if ctx.panel else None)


@A.action("shell.toolbar_top", "Top toolbar")
def toolbar_top(ctx, shown=None):
    """Show or hide the top toolbar (shown: true or false, else the other way). Not while
    playing: it resizes the monitors."""
    show_toolbar(ctx.shell, "top", shown)


@A.action("shell.toolbar_area", "Put a toolbar")
def toolbar_area(ctx, toolbar="top", area="timeline"):
    """Put a toolbar (toolbar: "top" or "side") at an edge of the window (area: "top",
    "bottom", "left", "right") or in the band right above the timeline ("timeline"),
    which runs as wide as the timeline, below the monitor buttons. Its right-click menu's
    Put it does the same. Not while playing: it resizes the monitors."""
    sh = ctx.shell
    win = sh.windows[0] if sh.windows else None
    tb = getattr(win, "toolbars", {}).get(toolbar) if win else None
    if tb is None:
        raise RuntimeError(TX.tr("a toolbar is one of {names}", names=", ".join(TITLES)))
    if area not in PLACES:
        raise RuntimeError(TX.tr("a toolbar goes {places}", places=", ".join(PLACES)))
    if sh.playing:
        sh.refused()
        return
    layout = sh.snapshot()
    w = layout["windows"][0]
    w["toolbars"][toolbar]["area"] = area
    w["toolbars"][toolbar]["shown"] = True
    if area != "timeline" and not tb.parked:
        win.addToolBar(AREAS[area], tb)
    w["toolbar_state"] = None if area == "timeline" or tb.parked else base64.b64encode(bytes(win.saveState())).decode()
    sh.apply(layout)
    if area != "timeline":
        win.addToolBar(AREAS[area], tb)  # come back from the band: at this edge
    tb.show()
    sh.say(f"{TX.tr(TITLES[toolbar])}: {TX.tr(PLACES[area]).lower()}")


@A.action("shell.toolbar_side", "Side toolbar")
def toolbar_side(ctx, shown=None):
    """Show or hide the side toolbar (shown: true or false, else the other way)."""
    show_toolbar(ctx.shell, "side", shown)


@A.action("window.monitor_buttons", "Monitor buttons")
def monitor_buttons(ctx):
    """Show the monitor buttons: the bar under the source and record monitors, put back
    under them if the layout has none."""
    sh = ctx.shell
    pid = next((i for i, h in sh.widgets.items() if h.panel["kind"] == "buttonbar"), None)
    if pid is not None:
        sh.show_panel(pid)
        return
    if sh.playing:
        sh.refused()
        return
    panel = {"id": "monitor_buttons", "kind": "buttonbar", "title": TX.tr_later("Monitor buttons"), "args": {"bar": default_monitor_bar()}}
    sh.apply(L.under(sh.snapshot(), panel, ["source", "record"]))
