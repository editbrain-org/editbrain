"""Words laid out as text, a paragraph a pause, drawn and hit as boxes: the Transcript
panel's and the Edit list's. Its owner (`p`) holds what it shows and how it is chosen:
rows ({"media", "index", "start", "end", "item"?}), trs ({media: transcript}),
chosen (row numbers), anchor, cursor, playing, ctx, empty_text, found (rows matching a
search), cadence (pauses shown by spacing), and head_text(row),
choose(rows, anchor, cursor=None), go(n), word_tip(n), menu(global pos); optionally
only_speaker (a name: the others' words dimmed) and rename_speaker(media, index), which a
double-click on a speaker's name at a turn calls.

Where the transcript says who speaks, each change of speaker starts a line with the
speaker's name in a color of its own (the theme's speaker_1 to speaker_6, given in the
order the speakers are first heard in what is shown, by name, so a speaker named the
same in two clips has one color).

A drag chooses as a text editor selects (Selection): the highlight follows the pointer
letter by letter, the spaces between words too, from anywhere in the text; what is
chosen is the words it touches. A click chooses the word clicked whole. An owner with
press_head(row) is told of a click on the name over a clip's words."""

import bisect

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX

from . import transcripts as TS

from .theme import SPEAKER_COLOURS

GAP = 1.5 * 705_600_000  # a pause this long starts a new paragraph
SHOWN = 0.4 * 705_600_000  # a pause this long has its length shown in the gap
PAD_X, PAD_Y, SPACE = 10, 8, 5
WIDE = 36  # the most pixels a pause adds to the space after a word (at 1.2 s)
SLIP = 3  # pixels the pointer may slip during a click before it is a drag (a space between words is 5 wide)


class Carets:
    """Places between the letters of words laid out as boxes in reading order (each
    word's text centered in its box): a caret is (box, letters of its word before it),
    so the space after a word lies between that word's end and the next word's start."""

    def __init__(self, boxes, text_of, fm):
        self.boxes, self.text_of, self.fm = boxes, text_of, fm
        self.tops = [b.top() for b in boxes]

    def line(self, k):
        """The first and last box of box k's line."""
        t = self.tops[k]
        return bisect.bisect_left(self.tops, t), bisect.bisect_right(self.tops, t) - 1

    def end(self, k):
        return len(self.text_of(k))

    def x(self, caret):
        k, i = caret
        b, text = self.boxes[k], self.text_of(k)
        return b.left() + (b.width() - self.fm.horizontalAdvance(text)) / 2 + self.fm.horizontalAdvance(text[:i])

    def at(self, pos):
        """The caret nearest `pos`: on the line it is level with (the first above it, the
        last below it), before the letter it is nearest; None with no words."""
        if not self.boxes:
            return None
        k = bisect.bisect_right(self.tops, pos.y()) - 1
        if k < 0:
            return (0, 0)
        first, last = self.line(k)
        if last == len(self.boxes) - 1 and pos.y() > self.boxes[last].bottom():
            return (last, self.end(last))
        x = pos.x()
        if x <= self.boxes[first].left():
            return (first, 0)
        k = first
        while k < last and self.boxes[k + 1].left() <= x:
            k += 1
        b = self.boxes[k]
        if x >= b.right():  # in the space after it: its end, or the next word's start
            if k == last or x < (b.right() + self.boxes[k + 1].left()) / 2:
                return (k, self.end(k))
            return (k + 1, 0)
        return min(((k, i) for i in range(self.end(k) + 1)), key=lambda c: abs(self.x(c) - x))

    def touched(self, a, b):
        """The boxes with a letter or more between carets a and b, in order."""
        lo, hi = min(a, b), max(a, b)
        return [k for k in range(lo[0], hi[0] + 1) if (lo[1] if k == lo[0] else 0) < (hi[1] if k == hi[0] else self.end(k))]

    def rects(self, a, b, clip=None):
        """What lies between carets a and b, a rectangle a line (those `clip` shows)."""
        lo, hi = min(a, b), max(a, b)
        k0, k1 = lo[0], hi[0]
        if clip is not None:
            k0 = max(k0, bisect.bisect_left(self.tops, clip.top() - self.boxes[k0].height()))
            k1 = min(k1, bisect.bisect_right(self.tops, clip.bottom()) - 1)
        out = []
        for k in range(k0, k1 + 1):
            box = self.boxes[k]
            left = self.x(lo) if k == lo[0] else box.left()
            right = self.x(hi) if k == hi[0] else box.right()
            if out and out[-1].top() == box.top():
                out[-1].setRight(max(right, out[-1].right()))
            else:
                out.append(QtCore.QRectF(left, box.top(), max(0.0, right - left), box.height()))
        return [r for r in out if r.width() > 0]


class Selection:
    """A stretch of words dragged out, or Shift+clicked to, as a text editor selects:
    from the caret where the button went down to the one under the pointer. A widget
    drawing words as boxes keeps one, gives it its boxes at each lay out, and hands it
    its presses and moves; it answers with the boxes touched, for the widget to choose
    its words by, and with what to fill while that is still what is chosen."""

    def __init__(self):
        self.carets = None
        self.span = None  # (the caret it began at, the caret it has reached)
        self.rows = None  # what its widget chose for it: it is shown while that is still chosen
        self.origin = None  # (where the button went down, the caret there) while it is held
        self.dragging = False

    def lay_out(self, boxes, text_of, fm):
        self.carets = Carets(boxes, text_of, fm)
        if self.span is not None and max(self.span)[0] >= len(boxes):
            self.clear()

    def clear(self):
        self.span, self.rows, self.origin, self.dragging = None, None, None, False

    def press(self, pos):
        """The button down at `pos`: where a drag would begin."""
        c = self.carets.at(pos) if self.carets else None
        self.span, self.rows, self.dragging = None, None, False
        self.origin = (QtCore.QPointF(pos), c) if c is not None else None

    def extend(self, pos, anchor, chosen, word=None):
        """Shift+click at `pos`: from where the selection shown began, or from box
        `anchor` whole, to there; a click on a word (box `word`) takes it whole. (The
        boxes touched, whether it runs forward.)"""
        c = self.carets.at(pos) if self.carets else None
        if c is None:
            return None
        if self.shown(chosen) is not None:
            a = self.span[0]
        else:
            a = (anchor, 0) if (c if word is None else (word, 1)) >= (anchor, 0) else (anchor, self.carets.end(anchor))
        if word is not None:
            c = (word, self.carets.end(word)) if (word, self.carets.end(word)) > a else (word, 0)
        self.origin, self.dragging = (QtCore.QPointF(pos), a), True
        return self.to(c, again=True)

    def drag(self, pos):
        """The pointer at `pos` with the button held: (the boxes touched, whether it runs
        forward), or None while nothing changed (a click's few pixels are no drag)."""
        if self.origin is None:
            return None
        if not self.dragging and (pos - self.origin[0]).manhattanLength() < SLIP:
            return None
        self.dragging = True
        return self.to(self.carets.at(pos))

    def to(self, c, again=False):
        a = self.origin[1]
        if not again and self.span is not None and self.span[1] == c:
            return None
        if not again and self.span is None and a == c:
            return None  # not off the caret it began at yet: the click's word stays chosen
        self.span = (a, c) if a != c else None
        self.rows = set()
        return self.carets.touched(a, c), a <= c

    def release(self):
        self.origin, self.dragging = None, False

    def shown(self, chosen):
        """The selection to draw: its two carets while `chosen` is still what it chose."""
        return self.span if self.span is not None and self.rows == chosen else None

    def rects(self, clip=None):
        return self.carets.rects(*self.span, clip=clip) if self.span is not None else []


class Words(QtWidgets.QWidget):
    """The words, laid out as text a paragraph a pause, drawn and hit as boxes."""

    def __init__(self, panel):
        super().__init__()
        self.p = panel
        self.boxes = []  # per row: QRectF
        self.tops = []  # per row: its box's top, for finding the line at a height
        self.selection = Selection()
        self.heads = []  # (QRectF, text): a clip's name over its words, in a sequence
        self.head_rows = []  # the row each of heads is over
        self.pauses = []  # (QRectF, text): a pause's length, in the gap it leaves
        self.pause_rows = []  # the row each of pauses comes before (the owner's chosen_pauses are these)
        self.turns = []  # (QRectF, name, color, media, speaker index): who speaks, at each turn
        self.colours = {}  # a speaker's name: its color's number, in the order first heard
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)

    def text_of(self, r):
        return self.p.trs[r["media"]]["words"][r["index"]]["text"]

    def speaker_of(self, r):
        """Who says row r's word: (index, name), or None."""
        tr = self.p.trs.get(r["media"])
        return TS.speaker(tr, r["index"]) if tr else None

    def colour_of(self, name):
        """The theme's color name for a speaker."""
        n = self.colours.setdefault(name, len(self.colours))
        return f"speaker_{n % SPEAKER_COLOURS + 1}"

    def lay_out(self):
        p, fm = self.p, self.fontMetrics()
        hfm = QtGui.QFontMetrics(self.head_font())
        width = max(200, self.width())
        sfm = QtGui.QFontMetrics(self.pause_font())
        cadence = getattr(p, "cadence", True)
        lh = fm.height() + 6
        x, y = PAD_X, PAD_Y
        self.boxes, self.heads, self.pauses, self.turns = [], [], [], []
        self.pause_rows, self.head_rows = [], []
        self.colours = {}
        prev, said_by = None, None
        for n, r in enumerate(p.rows):
            # The cadence: the space before a word grows with the pause before it, and one
            # long enough to hear has its length in the gap.
            pause = r["start"] - prev["end"] if prev is not None and r.get("item") == prev.get("item") else 0
            label = f"{pause / 705_600_000:.1f}s" if pause >= SHOWN and cadence else ""
            if prev is not None and (r.get("item") != prev.get("item") or pause >= GAP):
                x, y = PAD_X, y + lh + (lh // 2)
                if label:  # at the start of the paragraph it parts
                    lw = sfm.horizontalAdvance(label) + 4
                    self.pauses.append((QtCore.QRectF(x, y, lw, lh - 2), label))
                    self.pause_rows.append(n)
                    x += lw + SPACE
                label = ""
            elif prev is not None and cadence:
                x += min(WIDE, round(WIDE * pause / (1.2 * 705_600_000)))
                if label:
                    lw = sfm.horizontalAdvance(label) + 4
                    if x + lw > width - PAD_X:
                        x, y = PAD_X, y + lh
                    self.pauses.append((QtCore.QRectF(x - SPACE, y, lw, lh - 2), label))
                    self.pause_rows.append(n)
                    x += lw
            if r.get("item") is not None and (prev is None or r.get("item") != prev.get("item")):
                if prev is not None:
                    y += lh // 3
                self.heads.append((QtCore.QRectF(PAD_X, y, width - 2 * PAD_X, hfm.height()), p.head_text(r)))
                self.head_rows.append(n)
                y += hfm.height() + 4
                said_by = None
            # A change of speaker: a line of its own, starting with the name.
            sp = self.speaker_of(r)
            if sp is not None and (sp[1] != said_by or (prev is not None and r.get("item") != prev.get("item"))):
                if x > PAD_X:
                    x, y = PAD_X, y + lh
                tw = hfm.horizontalAdvance(sp[1]) + 8
                self.turns.append((QtCore.QRectF(x, y, tw, lh - 2), sp[1], self.colour_of(sp[1]), r["media"], sp[0]))
                x += tw + SPACE
            said_by = sp[1] if sp is not None else None
            w = fm.horizontalAdvance(self.text_of(r)) + 4
            if x + w > width - PAD_X and x > PAD_X:
                x, y = PAD_X, y + lh
            self.boxes.append(QtCore.QRectF(x, y, w, lh - 2))
            x += w + SPACE
            prev = r
        self.tops = [b.top() for b in self.boxes]
        self.selection.lay_out(self.boxes, lambda k: self.text_of(p.rows[k]), fm)
        self.setFixedHeight(int(y + lh + PAD_Y))
        self.update()

    def pause_font(self):
        f = QtGui.QFont(self.font())
        f.setPointSizeF(f.pointSizeF() * 0.75)
        return f

    def head_font(self):
        f = QtGui.QFont(self.font())
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 0.9)
        return f

    def resizeEvent(self, e):
        if e.oldSize().width() != e.size().width():
            self.lay_out()
        super().resizeEvent(e)

    def at(self, pos):
        """The row of the word at `pos`, or None."""
        n = bisect.bisect_right(self.tops, pos.y()) - 1
        for k in range(max(0, n - 200), min(len(self.boxes), n + 1)):
            if self.boxes[k].contains(pos):
                return k
        return None

    def paintEvent(self, e):
        p, th = self.p, self.p.ctx.theme
        q = QtGui.QPainter(self)
        q.fillRect(self.rect(), th.color("base"))
        clip = QtCore.QRectF(e.rect())
        q.setFont(self.head_font())
        q.setPen(th.color("text_dim"))
        for r, text in self.heads:
            if r.intersects(clip):
                q.drawText(r, QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, text)
        for r, name, colour, _, _ in self.turns:
            if r.intersects(clip):
                q.setPen(th.color(colour))
                q.drawText(r.adjusted(0, 0, -6, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, name)
                q.drawLine(QtCore.QPointF(r.right() - 3, r.top() + 3), QtCore.QPointF(r.right() - 3, r.bottom() - 3))
        q.setFont(self.pause_font())
        q.setPen(th.color("text_dim"))
        chosen_pauses = getattr(p, "chosen_pauses", ())
        for (r, text), n in zip(self.pauses, self.pause_rows):
            if r.intersects(clip):
                if n in chosen_pauses:
                    q.fillRect(r, th.color("highlight"))
                    q.setPen(th.color("text"))
                q.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, text)
                q.setPen(th.color("text_dim"))
        q.setFont(self.font())
        only = getattr(p, "only_speaker", None)
        # A selection dragged out is filled as dragged, part words and spaces too; words
        # chosen any other way, each whole.
        span = self.selection.shown(p.chosen)
        if span is not None:
            for r in self.selection.rects(clip):
                q.fillRect(r, th.color("highlight"))
        for n, (row, box) in enumerate(zip(p.rows, self.boxes)):
            if not box.intersects(clip):
                continue
            w = p.trs[row["media"]]["words"][row["index"]]
            if n in p.chosen:
                if span is None:
                    q.fillRect(box, th.color("highlight"))
            elif n in getattr(p, "found", ()):
                q.fillRect(box, th.color("word_found"))
            colour = th.color("text")
            if not TS.said(w):
                colour = th.color("text_dim")
            elif "was" in w:
                colour = th.color("word_fixed")
            elif w.get("p", 1) < 0.5:
                colour = th.color("text_dim")
            if only and (self.speaker_of(row) or (None, None))[1] != only:
                colour = th.color("text_dim")  # another speaker's, with one speaker's lines shown
            q.setPen(colour)
            q.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, w["text"])
            mid = box.center().y()
            if not TS.said(w):
                q.drawLine(QtCore.QPointF(box.left() + 1, mid), QtCore.QPointF(box.right() - 1, mid))
            line = th.color("word_playing") if n == p.playing else th.color("word_suspect") if w.get("suspect") and TS.said(w) else None
            if line is not None:
                pen = QtGui.QPen(line, 2)
                if n != p.playing:
                    pen.setStyle(QtCore.Qt.PenStyle.DotLine)
                q.setPen(pen)
                q.drawLine(QtCore.QPointF(box.left() + 1, box.bottom() - 1), QtCore.QPointF(box.right() - 1, box.bottom() - 1))
        if not p.rows:
            q.setPen(th.color("text_dim"))
            q.drawText(self.rect().adjusted(PAD_X, PAD_Y, -PAD_X, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.TextFlag.TextWordWrap, p.empty_text)

    def pause_at(self, pos):
        """The row whose pause length is under `pos`, or None."""
        for (r, _), n in zip(self.pauses, self.pause_rows):
            if r.contains(pos):
                return n
        return None

    def head_at(self, pos):
        """The row under the clip's name at `pos`, or None."""
        return next((n for (r, _), n in zip(self.heads, self.head_rows) if r.contains(pos)), None)

    def select(self, got):
        """What the selection touches (Selection's answer) chosen."""
        if got is None:
            return
        rows, forward = got
        self.selection.rows = set(rows)
        if set(rows) != self.p.chosen:
            if rows:
                first, last = (rows[0], rows[-1]) if forward else (rows[-1], rows[0])
                self.p.choose(set(rows), first, cursor=last)
            else:
                self.p.choose(set(), None)
        self.update()

    def mousePressEvent(self, e):
        self.setFocus()
        n = self.at(e.position())
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            if n is not None and n not in self.p.chosen:
                self.p.choose({n}, n)
            return
        mods = e.modifiers()
        if mods & QtCore.Qt.KeyboardModifier.ShiftModifier and self.p.anchor is not None and self.p.anchor < len(self.boxes):
            self.select(self.selection.extend(e.position(), self.p.anchor, self.p.chosen, word=n))
            return
        self.selection.clear()
        if n is None:
            k = self.pause_at(e.position())
            if k is not None and hasattr(self.p, "choose_pauses"):
                ctrl = mods & QtCore.Qt.KeyboardModifier.ControlModifier
                self.p.choose_pauses(self.p.chosen_pauses ^ {k} if ctrl else {k})
                return
            h = self.head_at(e.position())
            if h is not None and hasattr(self.p, "press_head"):
                self.p.press_head(h)
                return
            self.selection.press(e.position())  # between words: a drag from here selects, as in text
            return
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier:
            self.p.choose(self.p.chosen ^ {n}, n)
        else:
            self.p.choose({n}, n)
            self.selection.press(e.position())

    def mouseMoveEvent(self, e):
        if e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.select(self.selection.drag(e.position()))

    def mouseReleaseEvent(self, e):
        self.selection.release()

    def turn_at(self, pos):
        """The speaker's name at a turn at `pos`: (media, speaker index, name), or None."""
        return next(((m, k, name) for r, name, _, m, k in self.turns if r.contains(pos)), None)

    def mouseDoubleClickEvent(self, e):
        t = self.turn_at(e.position())
        if t is not None and hasattr(self.p, "rename_speaker"):
            self.p.rename_speaker(t[0], t[1])
            return
        n = self.at(e.position())
        if n is not None:
            self.p.choose({n}, n)
            self.p.go(n)

    def keyPressEvent(self, e):
        k, p = e.key(), self.p
        step = {QtCore.Qt.Key.Key_Left: -1, QtCore.Qt.Key.Key_Right: 1}.get(k)
        if step is not None and p.rows:
            self.selection.clear()
            n = max(0, min(len(p.rows) - 1, (p.cursor if p.cursor is not None else -1) + step))
            if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier and p.anchor is not None:
                p.choose(set(range(min(p.anchor, n), max(p.anchor, n) + 1)), p.anchor, cursor=n)
            else:
                p.choose({n}, n)
            return
        super().keyPressEvent(e)

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:
            n = self.at(QtCore.QPointF(e.pos()))
            t = self.turn_at(QtCore.QPointF(e.pos()))
            if t is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), TX.tr("{speaker}: double-click to rename", speaker=t[2]) if hasattr(self.p, "rename_speaker") else t[2], self)
            elif n is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), self.p.word_tip(n), self)
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().event(e)

    def contextMenuEvent(self, e):
        self.p.menu(e.globalPos())
