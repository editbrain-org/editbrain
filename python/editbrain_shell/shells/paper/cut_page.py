"""Paper's cut page (docs/second-shells.md, Paper): the record sequence as said, in cut
order, a stretch at a time: its picture take and its sound take apart (an overcut shows
in the warn color), its words, a look or a gap with its length. Against the script: each
scene of the cut beside its script lines, those the cut doesn't say yet hatched in their
places.

Words are chosen as in the Transcript (a click, Shift+click, or a drag that selects as
text does: wordview.Selection); a double-click puts the record monitor on the word.
The source page's Readings is told when the choice changes, and lists the takes saying
the chosen words while it shows. Take out and Lift work on the chosen
words, padded as Mark in and out pad them, on every track not locked, as a preview
(BeginTransaction with preview): the words show struck, the record monitor plays across
the join, and a notice says what it did to the picture (model.join_report); Keep makes it
one undo step, Drop leaves the cut as it was. Find readings turns the source page to the
takes saying the chosen words. Set an anchor puts a sequence marker on the first word."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX

from ... import actions as A
from ... import controls as C
from ... import menus as M
from ... import words as W
from ... import wordview as WV
from . import model as MD

KIND = "paper.cut"
VIEWS = [("said", TX.tr_later("As said")), ("script", TX.tr_later("Against the script"))]
CUT_VIEW = "paper.cut_view"  # preference: which view
PAD = 8


def flicks_text(f):
    secs = f / MD.F
    return f"{secs:.1f} s" if secs < 60 else f"{int(secs // 60)}:{int(secs % 60):02d}"


class Text(QtWidgets.QWidget):
    """The cut as said, drawn: a heading line a stretch, then its words, wrapped."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.boxes = []  # (QRectF, row)
        self.box_of = {}  # row: its place in boxes
        self.selection = WV.Selection()  # a drag across the words, as text is selected
        self.heads = []  # (QRectF, stretch index)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)

    def lay_out(self):
        p, ctx = self.page, self.page.ctx
        c = p.cut_data
        self.boxes, self.heads, self.box_of = [], [], {}
        w = max(self.width(), 200)
        font, small = ctx.font("ui"), ctx.font("small")
        fm, sm = QtGui.QFontMetrics(font), QtGui.QFontMetrics(small)
        y = PAD
        if c is None or not c["stretches"]:
            self.selection.lay_out([], None, fm)
            self.setFixedHeight(int(ctx.theme.size("row_h")) * 4)
            self.update()
            return
        space = fm.horizontalAdvance(" ")
        for k, s in enumerate(c["stretches"]):
            self.heads.append((QtCore.QRectF(PAD, y, w - 2 * PAD, sm.height() + 2), k))
            y += sm.height() + 4
            x = PAD
            for n in s["rows"]:
                t = MD.text_of(c, n)
                tw = fm.horizontalAdvance(t)
                if x + tw > w - PAD and x > PAD:
                    x, y = PAD, y + fm.height() + 2
                self.boxes.append((QtCore.QRectF(x - 1, y, tw + 2, fm.height()), n))
                x += tw + space
            y += (fm.height() if s["rows"] else 0) + 10
        self.box_of = {n: k for k, (_, n) in enumerate(self.boxes)}
        self.selection.lay_out([r for r, _ in self.boxes], lambda k: MD.text_of(c, self.boxes[k][1]), fm)
        self.setFixedHeight(int(y + PAD))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.lay_out()

    def head_text(self, k):
        c = self.page.cut_data
        s = c["stretches"][k]
        names = c["names"]
        bits = [f"{k + 1}", self.page.timecode(s["a"]), flicks_text(s["b"] - s["a"])]
        if s["kind"] == "look":
            bits.append(TX.tr("a look") + " · " + (names.get(MD.clip_of(s['picture'])) or TX.tr("picture")))
        elif s["kind"] == "gap":
            bits.append(TX.tr("nothing said"))
        elif s["kind"] == "pause":
            bits.append(TX.tr("a pause") + " · " + (names.get(MD.clip_of(s['sound'] or s['picture'])) or TX.tr("nothing said")))
        if s["kind"] == "said":
            pic = names.get(MD.clip_of(s["picture"])) if s["picture"] else None
            snd = names.get(MD.clip_of(s["sound"])) if s["sound"] else None
            if s["overcut"]:
                bits.append(TX.tr("picture {picture} over sound {sound}", picture=pic or '—', sound=snd or '—'))
            else:
                bits.append(pic or snd or "")
        return " · ".join(b for b in bits if b)

    def paintEvent(self, _):
        p, t = QtGui.QPainter(self), self.page.ctx.theme
        p.fillRect(self.rect(), t.color("surface"))
        c = self.page.cut_data
        if c is None or not c["stretches"]:
            p.setPen(t.color("text_dim"))
            p.drawText(self.rect().adjusted(PAD, PAD, -PAD, -PAD), int(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.TextFlag.TextWordWrap),
                       self.page.empty_text())
            return
        small = self.page.ctx.font("small")
        p.setFont(small)
        for r, k in self.heads:
            s = c["stretches"][k]
            p.setPen(t.color("warn") if s["overcut"] else t.color("text_dim"))
            p.drawText(r, int(QtCore.Qt.AlignmentFlag.AlignVCenter), QtGui.QFontMetrics(small).elidedText(
                self.head_text(k), QtCore.Qt.TextElideMode.ElideRight, int(r.width())))
        p.setFont(self.page.ctx.font("ui"))
        chosen, struck = self.page.chosen, self.page.preview is not None
        playing = self.page.playing_row
        tried = self.page.tried
        # A selection dragged out is filled as dragged, part words and spaces too; words
        # chosen any other way, each whole.
        span = self.selection.shown(chosen)
        for r, n in self.boxes:
            if tried and tried[0] <= c["rows"][n]["start"] < tried[1]:
                p.fillRect(r, t.color("marks", 70))
            if n in chosen and span is None:
                p.fillRect(r, t.color("selected", 60))
        if span is not None:
            for r in self.selection.rects(QtCore.QRectF(self.rect())):
                p.fillRect(r, t.color("selected", 60))
        for r, n in self.boxes:
            p.setPen(t.color("text_dim") if (struck and n in chosen) else t.color("text"))
            p.drawText(r, int(QtCore.Qt.AlignmentFlag.AlignCenter), MD.text_of(c, n))
            if struck and n in chosen:
                p.drawLine(QtCore.QPointF(r.left(), r.center().y()), QtCore.QPointF(r.right(), r.center().y()))
            if n == playing:
                p.fillRect(QtCore.QRectF(r.left(), r.bottom() - 1, r.width(), 2), t.color("record_monitor"))

    def row_at(self, pos):
        return next((n for r, n in self.boxes if r.contains(pos)), None)

    def select(self, got):
        """What the selection touches (wordview.Selection's answer) chosen."""
        if got is None:
            return
        rows = [self.boxes[k][1] for k in got[0]]
        self.selection.rows = set(rows)
        if set(rows) != self.page.chosen:
            self.page.choose(set(rows), (rows[0] if got[1] else rows[-1]) if rows else None)
        self.update()

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton or self.page.preview is not None:
            return
        n = self.row_at(e.position())
        a = self.page.anchor
        if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier and a in self.box_of:
            self.select(self.selection.extend(e.position(), self.box_of[a], self.page.chosen, word=self.box_of.get(n)))
            return
        self.selection.clear()
        if n is None:
            self.page.choose(set(), None)
        else:
            self.page.choose({n}, n)
        self.selection.press(e.position())  # a drag from here, on a word or between two, selects as in text

    def mouseMoveEvent(self, e):
        if e.buttons() & QtCore.Qt.MouseButton.LeftButton and self.page.preview is None:
            self.select(self.selection.drag(e.position()))

    def mouseReleaseEvent(self, e):
        self.selection.release()

    def mouseDoubleClickEvent(self, e):
        n = self.row_at(e.position())
        if n is not None:
            self.page.go(n)

    def contextMenuEvent(self, e):
        self.page.more_menu(e.globalPos())


class Script(QtWidgets.QWidget):
    """Against the script: each scene's lines, those not in the cut hatched."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.rows = []  # (QRectF, line)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)

    def lay_out(self):
        fm = QtGui.QFontMetrics(self.page.ctx.font("ui"))
        w = max(self.width(), 200) - 2 * PAD
        y, self.rows = PAD, []
        for sc in self.page.script or []:
            self.rows.append((QtCore.QRectF(PAD, y, w, fm.height() + 4), {"heading": TX.tr("Scene {name}", name=sc['scene'])}))
            y += fm.height() + 8
            for ln in sc["lines"]:
                text = f"{ln['who']}: {ln['text']}" if ln["who"] else ln["text"]
                h = fm.boundingRect(QtCore.QRect(0, 0, int(w - 8), 10000), int(QtCore.Qt.TextFlag.TextWordWrap), text).height() + 6
                self.rows.append((QtCore.QRectF(PAD, y, w, h), {**ln, "shown": text}))
                y += h + 4
            y += 8
        self.setFixedHeight(int(max(y + PAD, 80)))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.lay_out()

    def paintEvent(self, _):
        p, t = QtGui.QPainter(self), self.page.ctx.theme
        p.fillRect(self.rect(), t.color("surface"))
        if self.page.script is None:
            p.setPen(t.color("text_dim"))
            p.drawText(self.rect().adjusted(PAD, PAD, -PAD, -PAD), int(QtCore.Qt.TextFlag.TextWordWrap),
                       TX.tr("No script in this project: load it from the Page (the tool strip's Page), and the cut shows here beside it."))
            return
        for r, ln in self.rows:
            if "heading" in ln:
                p.setFont(self.page.ctx.font("heading"))
                p.setPen(t.color("text"))
                p.drawText(r, int(QtCore.Qt.AlignmentFlag.AlignVCenter), ln["heading"])
                continue
            p.setFont(self.page.ctx.font("ui"))
            if not ln["said"]:
                p.fillRect(r, QtGui.QBrush(t.color("text_dim", 50), QtCore.Qt.BrushStyle.BDiagPattern))
            p.setPen(t.color("text") if ln["said"] else t.color("text_dim"))
            p.drawText(r.adjusted(4, 3, -4, -3), int(QtCore.Qt.TextFlag.TextWordWrap), ln["shown"])

    def mouseDoubleClickEvent(self, e):
        ln = next((ln for r, ln in self.rows if r.contains(e.position())), None)
        if ln and ln.get("first") is not None:
            self.page.go(ln["first"])


class Told(QtCore.QObject):
    """How a thread hands the shell's thread what it read."""

    read = QtCore.Signal(int, object, object)  # which asking, the sequence, the cut (or what went wrong)


@registry.panel(KIND, "Cut page")
class CutPage(registry.Panel):
    """The record sequence as said, to read, choose words in, and take them out."""

    keys = {",": "paper.end_earlier", ".": "paper.end_later", "shift+,": "paper.start_earlier", "shift+.": "paper.start_later",
            "m": "paper.end_earlier_10", "/": "paper.end_later_10", "shift+m": "paper.start_earlier_10", "shift+/": "paper.start_later_10",
            # Extract's and Lift's keys, on this page for its words (none chosen: the marks, as everywhere).
            "z": "paper.take_out", "x": "paper.lift"}

    def build(self):
        self.cut_data, self.script = None, None
        self.chosen, self.anchor, self.preview, self.playing_row = set(), None, None, None
        self.tried = None  # (start, end) of a reading being tried from the source page, the cut read from its preview
        try:
            self.view_name = self.ctx.engine.preferences(CUT_VIEW).get(CUT_VIEW) or "said"
        except Exception:  # noqa: BLE001
            self.view_name = "said"
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.banner_box = QtWidgets.QVBoxLayout()
        v.addLayout(self.banner_box)
        self.banner = None
        self.text, self.lines = Text(self), Script(self)
        self.stack = QtWidgets.QStackedWidget()
        for body in (self.text, self.lines):
            sc = QtWidgets.QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            sc.setWidget(body)
            self.stack.addWidget(sc)
        v.addWidget(self.stack, 1)
        self.timer = QtCore.QTimer(singleShot=True, interval=150)
        self.timer.timeout.connect(self.read_aside)
        # The words chosen, told to the source page's Readings once a drag rests.
        self.chosen_timer = QtCore.QTimer(singleShot=True, interval=250)
        self.chosen_timer.timeout.connect(self.tell_chosen)
        self.seq = 0
        self.asides = 0  # readings asked for aside: the last one's answer is the one shown
        self.told = Told()
        self.told.read.connect(self.read_in)
        QtCore.QTimer.singleShot(0, self.read_aside)
        return w

    def header(self):
        self.views = C.Segmented(self.ctx, [(k, TX.tr(title)) for k, title in VIEWS], self.view_name, on_change=self.set_view)
        self.views.setToolTip(TX.tr("The cut as said, or against the script: lines not in the cut yet shown hatched"))
        return self.views

    def set_view(self, name):
        self.view_name = name
        try:
            self.ctx.engine.set_preference(CUT_VIEW, name)
        except Exception:  # noqa: BLE001
            pass
        self.show_view()

    def show_view(self):
        self.stack.setCurrentIndex(1 if self.view_name == "script" else 0)
        if self.view_name == "script" and self.cut_data is not None:
            try:
                self.script = MD.against_script(self.ctx.engine, self.cut_data)
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("Cut page: {problem}", problem=ex))
                self.script = []
            self.lines.lay_out()

    def empty_text(self):
        if not self.seq:
            return TX.tr("Open a sequence in the record monitor: its cut shows here as said.")
        return TX.tr("Nothing in this sequence is transcribed yet: transcribe its clips (Clip ▸ Transcript and faces), and the cut shows here as said.")

    def timecode(self, f):
        st = self.ctx.monitors["record"]
        return st.timecode(f // st.frame_flicks())

    # Reading.

    def read(self):
        if self.preview is not None:
            return
        self.asides += 1  # one being read aside is no longer wanted
        st = self.ctx.monitors["record"]
        self.seq = st.sequence or 0
        if not self.seq:
            self.cut_data = None
        else:
            try:
                self.cut_data = MD.cut(self.ctx.engine, self.seq, preview=self.tried is not None)
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("Cut page: {problem}", problem=ex))
                self.cut_data = None
        self.shown_read()

    def shown_read(self):
        self.chosen = {n for n in self.chosen if self.cut_data and n < len(self.cut_data["rows"])}
        self.text.lay_out()
        self.show_view()

    def read_aside(self):
        """The cut read on a thread of its own and shown when it is in: after an edit or
        a change of sequence, where nobody waits on the answer. A reel's words are over a
        second in the asking, and read on the shell's thread they held it at each edit
        and each switch to Paper. While a reading is tried (a preview, which only the
        shell's own connection sees) it is read here as before."""
        if self.preview is not None:
            return
        seq = self.ctx.monitors["record"].sequence or 0
        if not seq or self.tried is not None:
            return self.read()
        self.asides += 1
        mine, path = self.asides, self.ctx.engine.path

        def work():
            from editbrain.client import Engine
            try:
                got = MD.cut(Engine(path), seq)
            except Exception as ex:  # noqa: BLE001
                got = ex
            try:
                self.told.read.emit(mine, seq, got)
            except RuntimeError:  # the page closed while its cut was read: nobody to tell
                pass
        import threading
        threading.Thread(target=work, daemon=True, name="paper cut").start()

    def read_in(self, mine, seq, got):
        if mine != self.asides or self.preview is not None or self.tried is not None:
            return  # read again since, or a preview began: this one is stale
        self.seq = seq
        if isinstance(got, Exception):
            self.ctx.say(TX.tr("Cut page: {got}", got=got))
            got = None
        self.cut_data = got
        self.shown_read()

    def on_event(self, event):
        if event.HasField("project"):
            if not self.timer.isActive():  # 250 ms after the first event, not the last (canvas.py's on_event)
                self.timer.start()
        elif event.HasField("transport"):
            st = self.ctx.monitors["record"]
            if (st.sequence or 0) != self.seq:
                if not self.timer.isActive():
                    self.timer.start()
            elif self.cut_data is not None:
                at = getattr(event.transport, "position", None)
                self.follow()

    def follow(self):
        """The word the record monitor is on, underlined."""
        c = self.cut_data
        try:
            st = self.ctx.monitors["record"]
            t = st.frame * st.frame_flicks()
        except Exception:  # noqa: BLE001
            return
        n = next((k for k, r in enumerate(c["rows"]) if r["start"] <= t < r["end"]), None)
        if n != self.playing_row:
            self.playing_row = n
            self.text.update()

    # Choosing.

    def choose(self, rows, anchor):
        changed = set(rows) != self.chosen
        self.chosen, self.anchor = set(rows), anchor
        self.text.update()
        if changed:
            self.chosen_timer.start()

    def tell_chosen(self):
        """The source page's Readings lists the takes saying the chosen words."""
        src = next((h.instance for h in self.ctx._shell.widgets.values() if h.panel["kind"] == "paper.source" and h.instance), None)
        if src is not None:
            src.cut_chosen()

    def go(self, n):
        e = self.ctx.engine
        try:
            e.set_monitor("record")
            e.seek_frame(self.cut_data["rows"][n]["start"] // self.ctx.monitors["record"].frame_flicks())
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Cut page: {problem}", problem=ex))

    def range_of_chosen(self):
        """(in, out) round the chosen words, padded as Mark in and out pad them."""
        if not self.chosen or not self.seq:
            raise RuntimeError(TX.tr("choose words on the cut page first"))
        return W.bounds(self.ctx.engine, {"sequence": self.seq}, min(self.chosen), max(self.chosen))

    def more_menu(self, at):
        n = len(self.chosen)
        m = M.Menu(self.ctx, "paper.cut", TX.trn("{n} word chosen", "{n} words chosen", n) if n else TX.tr("Cut page"), help="panel/paper.cut", thing={"rows": sorted(self.chosen)})
        none = None if n else TX.tr("choose words first")
        m.command("paper.take_out", why=none)
        m.command("paper.lift", why=none)
        m.command("paper.mark", why=none)
        m.command("paper.find_readings", why=none)
        m.command("paper.anchor", why=none)
        src = next((h.instance for h in self.ctx._shell.widgets.values() if h.panel["kind"] == "paper.source" and h.instance), None)
        trying = None if self.preview is not None or (src is not None and src.trying is not None) else TX.tr("nothing is being tried")
        m.sep()
        for name in ("paper.start_earlier", "paper.start_later", "paper.end_earlier", "paper.end_later"):
            m.command(name, why=trying)
        m.sep()
        for k, title in VIEWS:
            m.do(TX.tr(title), lambda k=k: (self.views.set_value(k), self.set_view(k)), checked=self.view_name == k)
        m.exec(at)
        return True

    # Commands.

    @registry.panel_action("paper.mark", "Mark the chosen words")
    def mark(self):
        """The record marks round the chosen words, padded as Mark in and out pad them."""
        i, o = self.range_of_chosen()
        self.ctx.engine.set_marks(self.seq, i, o)

    @registry.panel_action("paper.take_out", "Take out the chosen words")
    def take_out(self):
        """The chosen words' stretch out of every track not locked, closing up: tried as a
        preview first, with what it does to the picture said; Keep or Drop. On the cut
        page it has Extract's key; with no words chosen it is Extract, of the marked
        stretch on the selected tracks."""
        if not self.chosen:
            return A.run(A.Context(self.ctx._shell, None), "editbrain.extract")
        self.try_removing(close=True)

    @registry.panel_action("paper.lift", "Lift the chosen words")
    def lift(self):
        """The chosen words' stretch out of every track not locked, leaving a gap: tried as
        a preview first; Keep or Drop. On the cut page it has Lift's key; with no words
        chosen it is Lift, of the marked stretch on the selected tracks."""
        if not self.chosen:
            return A.run(A.Context(self.ctx._shell, None), "editbrain.lift")
        self.try_removing(close=False)

    def try_removing(self, close):
        if self.preview is not None:
            raise RuntimeError(TX.tr("keep or drop the change being tried first"))
        i, o = self.range_of_chosen()
        self.before = self.cut_data["timeline"]
        self.preview = {"in": i, "out": o, "close": close}
        self.apply_removing(first=True)

    def apply_removing(self, first=False):
        """The preview made (again, after an edge moved): the stretch out, what it did
        to the picture said, the record monitor across the join."""
        e, pv = self.ctx.engine, self.preview
        i, o, close = pv["in"], pv["out"], pv["close"]
        tracks = [t["id"] for t in self.before.get("tracks") or [] if t.get("kind") in ("Video", "Audio")
                  and not (t.get("props") or {}).get("editbrain.locked")]
        if first:
            e.begin(label=TX.tr("Take out {n} words", n=len(self.chosen)) if close else TX.tr("Lift {n} words", n=len(self.chosen)), preview=True)
        else:
            e.abort(reopen=True)
        try:
            (e.cut if close else e.lift)(tracks, i, o)
            after = e.timeline(self.seq, preview=True)
        except Exception as ex:  # noqa: BLE001
            e.abort()
            self.preview = None
            self.close_banner()
            self.text.update()
            raise RuntimeError(TX.tr("couldn't take out that: {problem}", problem=ex) if close else TX.tr("couldn't lift that: {problem}", problem=ex)) from ex
        frame = self.ctx.monitors["record"].frame_flicks()
        said = MD.join_report(self.before, after, i, o - i, self.cut_data["names"], frame) if close else []
        if not said:
            title = TX.tr("Take out: tried") if close else TX.tr("Lift: tried")
        else:
            did = said[0].split(':')[0].rstrip('.')
            title = TX.tr("Take out: {what}", what=did) if close else TX.tr("Lift: {what}", what=did)
        text = (" ".join(said) if said else TX.tr("The picture cuts where the words do.")) + " " + TX.tr("{seconds} s out; the record monitor plays across it.", seconds=f"{(o - i) / MD.F:.2f}")
        self.show_banner(title, text, "warn" if said else "info")
        self.text.update()
        self.play_again()

    def nudge(self, edge, frames):
        """A change being tried, its start or end moved by `frames` (the trim keys): a
        Take out's here, a reading's in the source page."""
        if self.preview is not None:
            f = self.ctx.monitors["record"].frame_flicks()
            pv = dict(self.preview)
            pv[edge] += frames * f
            if pv["out"] - pv["in"] < f or pv["in"] < 0:
                return
            self.preview = pv
            self.apply_removing()
            return
        src = next((h.instance for h in self.ctx._shell.widgets.values() if h.panel["kind"] == "paper.source" and h.instance), None)
        if src is not None and src.trying is not None:
            src.nudge(edge, frames)
            return
        raise RuntimeError(TX.tr("nothing is being tried: Take out, Lift or Try a reading first"))

    @registry.panel_action("paper.start_earlier", "Start the change tried a frame earlier")
    def start_earlier(self):
        """The Take out, Lift or reading being tried starts a frame earlier."""
        self.nudge("in", -1)

    @registry.panel_action("paper.start_later", "Start the change tried a frame later")
    def start_later(self):
        """The Take out, Lift or reading being tried starts a frame later."""
        self.nudge("in", 1)

    @registry.panel_action("paper.end_earlier", "End the change tried a frame earlier")
    def end_earlier(self):
        """The Take out, Lift or reading being tried ends a frame earlier."""
        self.nudge("out", -1)

    @registry.panel_action("paper.end_later", "End the change tried a frame later")
    def end_later(self):
        """The Take out, Lift or reading being tried ends a frame later."""
        self.nudge("out", 1)

    @registry.panel_action("paper.start_earlier_10", "Start the change tried ten frames earlier")
    def start_earlier_10(self):
        """The Take out, Lift or reading being tried starts ten frames earlier."""
        self.nudge("in", -10)

    @registry.panel_action("paper.start_later_10", "Start the change tried ten frames later")
    def start_later_10(self):
        """The Take out, Lift or reading being tried starts ten frames later."""
        self.nudge("in", 10)

    @registry.panel_action("paper.end_earlier_10", "End the change tried ten frames earlier")
    def end_earlier_10(self):
        """The Take out, Lift or reading being tried ends ten frames earlier."""
        self.nudge("out", -10)

    @registry.panel_action("paper.end_later_10", "End the change tried ten frames later")
    def end_later_10(self):
        """The Take out, Lift or reading being tried ends ten frames later."""
        self.nudge("out", 10)

    def show_tried(self, span):
        """A reading being tried from the source page (span: its stretch in the cut), or
        none any more: the cut read from the preview, or as it is."""
        self.tried = span
        self.read()

    def show_banner(self, title, text, tone):
        self.close_banner()
        self.banner = C.Banner(self.ctx, title, text, tone=tone,
                               buttons=[(TX.tr("Keep"), self.keep, "primary"), (TX.tr("Play again"), self.play_again), (TX.tr("Drop"), self.drop)])
        self.banner_box.addWidget(self.banner)

    def close_banner(self):
        if self.banner is not None:
            # Hidden where it is until it is deleted: taken out of its parent it is a
            # window of its own, and anything showing it again put it over the main window.
            self.banner_box.removeWidget(self.banner)
            self.banner.hide()
            self.banner.deleteLater()
            self.banner = None

    def play_again(self):
        if self.preview is None:
            return
        e = self.ctx.engine
        try:
            e.set_monitor("record")
            e.seek_frame(max(self.preview["in"] - 2 * MD.F, 0) // self.ctx.monitors["record"].frame_flicks())
            e.play()
        except Exception:  # noqa: BLE001
            pass

    @registry.panel_action("paper.keep", "Keep the change tried")
    def keep(self):
        """The change being tried (Take out, Lift, a reading) made, one undo step."""
        if self.preview is None:
            return
        try:
            self.ctx.engine.stop()
        except Exception:  # noqa: BLE001
            pass
        self.ctx.engine.commit()
        self.preview = None
        self.chosen = set()
        self.chosen_timer.start()
        self.close_banner()
        self.read()

    @registry.panel_action("paper.drop", "Drop the change tried")
    def drop(self):
        """The change being tried dropped: the cut as it was."""
        if self.preview is None:
            return
        try:
            self.ctx.engine.stop()
        except Exception:  # noqa: BLE001
            pass
        self.ctx.engine.abort()
        self.preview = None
        self.close_banner()
        self.read()

    @registry.panel_action("paper.find_readings", "Find readings of the chosen words")
    def find_readings(self):
        """Every take saying the chosen words, in the source page's Readings."""
        self.mark()
        src = next((h.instance for h in self.ctx._shell.widgets.values() if h.panel["kind"] == "paper.source" and h.instance), None)
        if src is None:
            raise RuntimeError(TX.tr("Paper's source page isn't open"))
        src.find_readings()

    @registry.panel_action("paper.anchor", "Set an anchor at the chosen words")
    def anchor_here(self):
        """A sequence marker on the first chosen word: it moves along as material goes in
        before it, and is found again like any marker (Mark ▸ Go to)."""
        if not self.chosen:
            raise RuntimeError(TX.tr("choose words first"))
        n = min(self.chosen)
        r = self.cut_data["rows"][n]
        self.ctx.engine.add_marker(self.seq, r["start"], colour="cyan", name=f"Anchor: {MD.text_of(self.cut_data, n)}", label=TX.tr("Set an anchor"))
        self.ctx.tip(TX.tr("Anchor set"))
