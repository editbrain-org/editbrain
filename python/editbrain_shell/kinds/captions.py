"""The Captions panel (docs/compositing-audio-spec.md, step 3): a caption track's cues as rows
(in and out, duration, characters a second, text), the one chosen opened in place to type
into (its speaker, sound description, italics, its longest line against the standard's,
what it breaks); a banner when cues break the track's broadcast standard, Conform its
primary; the commands in the bar (Make…, Add, Split, Join, Import…, Export…); the track's
standard and style in the footer.

Header: which caption track (the record sequence's), and All or only the cues warned of.
Everything goes through captions_ui's actions, so a key, a menu and a script do the same."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import captions_ui as CU
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import overflow as O

FLICKS = 705600000
POLL_MS = 400  # the record sequence and its playhead looked at this often while shown


@registry.panel("captions", "Captions")
class CaptionsPanel(registry.Panel):

    keys = {"enter": "captions.edit_text", "delete": "captions.remove", "backspace": "captions.remove"}

    def build(self):
        self.track = 0  # the caption track shown
        self.sequence = 0
        self.rows = []  # GetCaptions' cues
        self.info = {}  # GetCaptions' reply but its cues
        self.selected = 0  # the cue chosen (its item id)
        self.only_warned = False
        self.report = []  # what the last command couldn't keep to
        t = self.ctx.theme
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        m = int(t.size("space_3"))
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QtWidgets.QVBoxLayout()
        top.setContentsMargins(m, m, m, m)
        top.setSpacing(int(t.size("space_3")))
        self.banner = CT.Banner(self.ctx, "", "", tone="warn", buttons=[(TX.tr("Show them"), self.show_warned), (TX.tr("Conform"), "captions.conform", "primary", False)])
        self.banner.title.setWordWrap(True)
        self.banner.text.setWordWrap(True)
        self.banner.text.setMinimumWidth(1)
        self.banner.text.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        top.addWidget(self.banner)
        self.empty = CT.Banner(self.ctx, TX.tr("No caption track"), TX.tr("Make cues from the transcript, or add a track to type or import them."), tone="info",
                               buttons=[(TX.tr("New caption track"), "captions.new_track", "secondary", False), (TX.tr("Make captions…"), "captions.make", "primary", False)])
        self.empty.title.setWordWrap(True)
        self.empty.text.setWordWrap(True)
        self.empty.text.setMinimumWidth(1)
        self.empty.text.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        top.addWidget(self.empty)
        self.bar = O.OverflowRow()
        for name, label, kind, gap in (("captions.make", TX.tr("Make…"), "secondary", 0), ("captions.add", TX.tr("Add"), "ghost", 0), ("captions.split", TX.tr("Split"), "ghost", 0),
                                       ("captions.join", TX.tr("Join"), "ghost", 0), ("captions.import", TX.tr("Import…"), "ghost", int(t.size("space_3"))),
                                       ("captions.export", TX.tr("Export…"), "ghost", 0)):
            b = CT.Button(self.ctx, label, kind=kind, command=name, key=False)
            self.bar.add(b, gap=gap)
        top.addWidget(self.bar)
        lay.addLayout(top)
        self.list = CueList(self)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidget(self.list)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        foot = QtWidgets.QWidget()
        fl = QtWidgets.QHBoxLayout(foot)
        fl.setContentsMargins(m, m, m, m)
        fl.setSpacing(int(t.size("space_2")))
        self.standard_b = H.tag(CT.Button(self.ctx, "", key=False, on_click=self.standard_menu), "captions.standard")
        self.style_b = H.tag(CT.Button(self.ctx, "", key=False, on_click=self.style_menu), "captions.track_style")
        fl.addWidget(self.standard_b)
        fl.addWidget(self.style_b)
        self.count = CT.dim(QtWidgets.QLabel())
        self.count.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.count.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        fl.addWidget(self.count, 1)
        self.foot = foot
        lay.addWidget(foot)
        self.timer = QtCore.QTimer(interval=POLL_MS)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.playing_at = None
        QtCore.QTimer.singleShot(0, self.reload)
        return root

    # The header: which track, and which cues.

    def header(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(self.ctx.theme.size("space_2")))
        self.track_b = CT.Button(self.ctx, "", kind="ghost", key=False, on_click=self.track_menu)
        self.track_b.setToolTip(TX.tr("The caption track shown"))
        lay.addWidget(self.track_b)
        self.which = CT.Segmented(self.ctx, [("all", TX.tr("All")), ("warned", TX.tr("Warnings"))], "all", on_change=self.set_which)
        lay.addWidget(self.which)
        self.show_header()
        return w

    def show_header(self):
        if not hasattr(self, "track_b"):
            return
        t = next((t for t in self.tracks() if t["id"] == self.track), None)
        self.track_b.setText((CU.track_title(t) if t else TX.tr("No caption track")) + "  ▾")
        warned = sum(1 for c in self.rows if c["warnings"])
        self.which.buttons["warned"].setText(TX.tr("Warnings {count}", count=warned) if warned else TX.tr("Warnings"))
        self.which.set_value("warned" if self.only_warned else "all")

    def set_which(self, key):
        self.only_warned = key == "warned"
        self.list.relayout()

    def show_warned(self):
        self.set_which("warned")
        self.show_header()

    def tracks(self):
        try:
            return CU.caption_tracks(self.ctx.engine, self.sequence)
        except Exception:  # noqa: BLE001
            return []

    def track_menu(self):
        m = M.Menu(self.ctx, "captions", TX.tr("Caption track"), help="panel/captions")
        for t in self.tracks():
            m.do(CU.track_title(t), lambda t=t: self.show_track(t["id"]), checked=t["id"] == self.track)
        if not self.tracks():
            m.none(TX.tr("No caption track yet"))
        m.sep()
        m.command("captions.new_track")
        if self.track:
            lang = m.sub(TX.tr("Language"))
            now = (self.info or {}).get("language")
            for code, name in CU.LANGUAGES:
                lang.command("captions.language", TX.tr(name), checked=code == now, track=self.track, language=code)
        m.exec(self.track_b.mapToGlobal(QtCore.QPoint(0, self.track_b.height())))

    def show_track(self, tid):
        self.track, self.selected = tid, 0
        self.reload()

    # The footer: the track's standard and style.

    def standard_menu(self):
        m = M.Menu(self.ctx, "captions", TX.tr("Broadcast standard"), help="panel/captions")
        now = self.info.get("standard")
        for sid, name in CU.STANDARDS:
            m.command("captions.standard", TX.tr(name), checked=sid == now, track=self.track, standard=sid)
        m.sep()
        m.command("captions.conform", track=self.track)
        m.exec(self.standard_b.mapToGlobal(QtCore.QPoint(0, 0)))

    def style_menu(self):
        m = M.Menu(self.ctx, "captions", TX.tr("Track style"), help="panel/captions")
        now = self.info.get("style") or "default"
        try:
            styles = self.ctx.engine.caption_styles()
        except Exception:  # noqa: BLE001
            styles = []
        for st in styles:
            m.command("captions.track_style", st.get("name") or st["id"], checked=st["id"] == now, track=self.track, style=st["id"])
        m.sep()
        m.command("captions.styles", style=now)
        m.exec(self.style_b.mapToGlobal(QtCore.QPoint(0, 0)))

    # Reading.

    def poll(self):
        if getattr(self, "closed", False):
            return
        seq = CU.record_sequence(self.ctx)
        if seq != self.sequence:
            self.sequence, self.track, self.selected = seq, 0, 0
            self.reload()
            return
        at = CU.playhead(self.ctx) if self.rows else None
        if at != self.playing_at:
            self.playing_at = at
            self.list.update()

    def reload(self):
        """Read the track's cues again (a project change, a command)."""
        if getattr(self, "closed", False):
            return
        self.sequence = CU.record_sequence(self.ctx)
        tracks = self.tracks()
        if self.track not in {t["id"] for t in tracks}:
            self.track = tracks[0]["id"] if tracks else 0
        self.rows, self.info = [], {}
        if self.track:
            try:
                got = self.ctx.engine.captions(self.track)
                self.rows = got["cues"]
                self.info = {k: v for k, v in got.items() if k != "cues"}
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("Captions: {problem}", problem=ex))
        if self.selected and self.selected not in {c["item"] for c in self.rows}:
            self.selected = 0
        has = bool(self.track)
        self.empty.setVisible(not has)
        self.foot.setVisible(has)
        warned = [c for c in self.rows if c["warnings"]]
        name = CU.standard_name(self.info.get("standard"))
        if has and (warned or self.report):
            if warned:
                self.banner.set_text(f"{len(warned)} cue{'s' if len(warned) != 1 else ''} break{'' if len(warned) != 1 else 's'} {name}",
                                     self.report[0] if self.report else TX.tr("Conform fixes what it can without losing a word; what it can't is listed."))
            else:
                self.banner.set_text(TX.tr("To look at"), "; ".join(self.report[:2]))
            self.banner.setVisible(True)
        else:
            self.banner.setVisible(False)
        self.standard_b.setText(name + "  ▾")
        style = self.info.get("style") or "default"
        try:
            sname = next((s.get("name") or s["id"] for s in self.ctx.engine.caption_styles() if s["id"] == style), style)
        except Exception:  # noqa: BLE001
            sname = style
        self.style_b.setText(TX.tr("Style: {sname}  ▾", sname=sname))
        self.count.setText(f"{len(self.rows)} cues · {len(warned)} warned" if self.rows else TX.tr("No cues yet"))
        self.show_header()
        self.list.relayout()

    def on_event(self, event):
        if event.HasField("project") and not self.list.typing():
            self.reload()

    # The chosen cue.

    def choose(self, item, seek=True):
        if self.list.typing():
            self.list.editor.commit()
        self.selected = item
        c = self.cue(item)
        if c is not None and seek:
            st = CU.record_state(self.ctx)
            try:
                self.ctx.engine.seek_frame(c["start"] // st.frame_flicks())
            except Exception:  # noqa: BLE001
                pass
        self.list.relayout()

    def cue(self, item):
        return next((c for c in self.rows if c["item"] == item), None)

    def edit_selected(self):
        if self.selected:
            self.list.relayout()
            self.list.editor.text.setFocus()
            self.list.editor.text.selectAll()

    def standard(self):
        sid = self.info.get("standard")
        return next((s for s in self.info.get("standards", []) if s["id"] == sid), {"max_chars": 32, "max_lines": 2, "max_cps": 20})

    def row_menu(self, item, at):
        c = self.cue(item)
        m = M.Menu(self.ctx, "captions", (c["text"].split("\n")[0][:30] if c else TX.tr("Cue")), help="panel/captions", own=True)
        m.command("captions.edit_text")
        m.command("captions.split", at=None)
        m.command("captions.join", item=item)
        nudge = m.sub(TX.tr("Nudge"))
        for name in ("captions.in_earlier", "captions.in_later", "captions.out_earlier", "captions.out_later"):
            nudge.command(name, item=item)
        if c is not None:
            m.command("captions.set", TX.tr("Sound description"), checked=c["sound"], item=item, sound=not c["sound"])
            m.command("captions.set", TX.tr("Italic"), checked=c["italic"], item=item, italic=not c["italic"])
            if c.get("position"):
                m.command("captions.set", TX.tr("Back to its style's place"), item=item, position=None)
        m.sep()
        m.command("captions.remove", item=item)
        m.exec(at)
        return True

    def more_menu(self, at):
        m = M.Menu(self.ctx, "captions", TX.tr("Captions"), help="panel/captions")
        m.command("captions.make")
        m.command("captions.new_track")
        m.command("captions.add")
        m.command("captions.split")
        m.command("captions.join")
        m.sep()
        m.command("captions.conform", track=self.track)
        std = m.sub(TX.tr("Broadcast standard"))
        for sid, name in CU.STANDARDS:
            std.command("captions.standard", TX.tr(name), checked=sid == self.info.get("standard"), track=self.track, standard=sid)
        m.command("captions.styles")
        m.sep()
        m.command("captions.import")
        m.command("captions.export")
        m.exec(at)
        return True

    def close(self):
        self.closed = True
        self.timer.stop()
        if self.list.typing():
            self.list.editor.commit()


class CueEditor(QtWidgets.QWidget):
    """The chosen cue opened in its row: its text typed in place (kept when it loses the
    keys, or on Ctrl+Enter; Esc puts it back), its speaker, Sound, Italic, its longest line
    against the standard's, and what it breaks."""

    def __init__(self, owner):
        super().__init__()
        self.owner, self.ctx = owner, owner.ctx
        self.item = 0
        t = self.ctx.theme
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, int(t.size("space_2")), 0, 0)
        lay.setSpacing(int(t.size("space_2")))
        self.text = CueText(self)
        lay.addWidget(self.text)
        row = O.OverflowRow()
        self.speaker = CT.Button(self.ctx, "", key=False, on_click=self.speaker_menu)
        self.sound = H.tag(CT.Toggle(self.ctx, TX.tr("Sound"), False, lambda v: self.set(sound=bool(v))), "captions.set")
        self.italic = H.tag(CT.Toggle(self.ctx, TX.tr("Italic"), False, lambda v: self.set(italic=bool(v))), "captions.set")
        self.chars = CT.dim(QtWidgets.QLabel())
        self.chars.setFont(self.ctx.theme.font("mono"))
        row.add(self.speaker)
        row.add(self.sound, gap=int(t.size("space_2")))
        row.add(self.italic)
        row.add(self.chars, trailing=True)
        lay.addWidget(row)
        self.warn = QtWidgets.QLabel()
        self.warn.setWordWrap(True)
        self.warn.setMinimumWidth(1)
        CT.tone(self.warn, t, "warn")
        lay.addWidget(self.warn)
        self.filling = False

    def show_cue(self, c):
        self.filling = True
        try:
            if c["item"] != self.item or not self.text.hasFocus():
                self.text.setPlainText(c["text"])
            self.item = c["item"]
            self.speaker.setText(TX.tr("Speaker: {speaker}  ▾", speaker=c["speaker"]) if c["speaker"] else TX.tr("Speaker: none  ▾"))
            self.sound.setChecked(bool(c["sound"]))
            self.italic.setChecked(bool(c["italic"]))
            self.warn.setText("\n".join(c["warnings"]))
            self.warn.setVisible(bool(c["warnings"]))
            self.count()
        finally:
            self.filling = False

    def count(self):
        longest = max((len(l) for l in self.text.toPlainText().split("\n")), default=0)
        most = self.owner.standard().get("max_chars", 32)
        self.chars.setText(f"{longest} / {most}")
        CT.tone(self.chars, self.ctx.theme, "warn" if longest > most else "text_dim")

    def set(self, **fields):
        if self.filling or not self.item:
            return
        try:
            self.ctx.run("captions.set", item=self.item, **fields)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Captions: {problem}", problem=ex))

    def commit(self):
        c = self.owner.cue(self.item)
        text = self.text.toPlainText().strip()
        if c is not None and text and text != c["text"]:
            self.set(text=text)

    def revert(self):
        c = self.owner.cue(self.item)
        if c is not None:
            self.text.setPlainText(c["text"])
        self.owner.list.setFocus()

    def speaker_menu(self):
        m = M.Menu(self.ctx, "captions", TX.tr("Speaker"), help="panel/captions")
        c = self.owner.cue(self.item) or {}
        names = sorted({r["speaker"] for r in self.owner.rows if r.get("speaker")})
        for n in names:
            m.do(n, lambda n=n: self.set(speaker=n), checked=n == c.get("speaker"))
        if not names:
            m.none(TX.tr("No speakers on this track yet"))
        m.sep()
        m.do(TX.tr("None"), lambda: self.set(speaker=""), checked=not c.get("speaker"))
        m.do(TX.tr("New speaker…"), self.new_speaker)
        m.exec(self.speaker.mapToGlobal(QtCore.QPoint(0, self.speaker.height())))

    def new_speaker(self):
        name, ok = QtWidgets.QInputDialog.getText(self, TX.tr("New speaker"), TX.tr("Name:"))
        if ok and name.strip():
            self.set(speaker=name.strip())


class CueText(QtWidgets.QPlainTextEdit):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setTabChangesFocus(True)
        self.setFixedHeight(int(editor.ctx.theme.size("row_h")) * 2 + 12)
        self.textChanged.connect(editor.count)
        H.tag(self, "captions.edit_text")

    def keyPressEvent(self, e):
        if e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            self.editor.commit()
            self.editor.owner.list.setFocus()
            return
        if e.key() == QtCore.Qt.Key.Key_Escape:
            self.editor.revert()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.editor.commit()


class CueList(QtWidgets.QWidget):
    """The cues as rows (two lines each: in over out, duration, characters a second, the
    text), the chosen one opened in place with its editor; the cue under the playhead
    marked at its left."""

    def __init__(self, owner):
        super().__init__()
        self.owner, self.ctx = owner, owner.ctx
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.editor = CueEditor(owner)
        self.editor.setParent(self)
        self.editor.hide()
        self.tops = []  # [(cue, top, height)]
        self.setMinimumWidth(1)

    def typing(self):
        return self.editor.isVisible() and self.editor.text.hasFocus()

    def shown(self):
        o = self.owner
        return [c for c in o.rows if c["warnings"]] if o.only_warned else o.rows

    def metrics(self):
        f = self.ctx.theme.font("ui")
        fm = QtGui.QFontMetrics(f)
        line = fm.height()
        pad = int(self.ctx.theme.size("space_2"))
        return fm, line, pad, 2 * line + 2 * pad

    def columns(self):
        """x of each column: in/out, duration, cps, text, warning; and the width."""
        mono = QtGui.QFontMetrics(self.ctx.theme.font("mono"))
        fm = self.metrics()[0]
        m = int(self.ctx.theme.size("space_3"))
        tc = mono.horizontalAdvance("00:00:00:00") + int(self.ctx.theme.size("space_4"))
        num = fm.horizontalAdvance("00.0") + 8
        w = max(self.width(), 1)
        return m, m + tc, m + tc + num, m + tc + 2 * num, w - m - 12, w

    def relayout(self):
        fm, line, pad, rh = self.metrics()
        y = 0
        self.tops = []
        head = line + pad
        y += head
        ed = None
        for c in self.shown():
            h = rh
            if c["item"] == self.owner.selected:
                self.editor.show_cue(c)
                eh = self.editor.sizeHint().height()
                ed = (y, h, eh)
                h += eh + pad
            self.tops.append((c, y, h))
            y += h
        if ed is not None:
            x0 = self.columns()[0]
            self.editor.setGeometry(x0, ed[0] + ed[1] - pad, max(self.width() - 2 * x0, 50), ed[2])
            self.editor.show()
        else:
            self.editor.hide()
        self.setMinimumHeight(y + pad)
        self.update()
        if ed is not None and isinstance(self.parent(), QtWidgets.QWidget):
            sc = self.owner.scroll
            sc.ensureVisible(0, ed[0] + ed[1] + ed[2], 0, ed[1] + ed[2])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("surface"))
        fm, line, pad, rh = self.metrics()
        x_tc, x_dur, x_cps, x_text, x_warn, w = self.columns()
        small = t.font("label")
        p.setFont(small)
        p.setPen(t.color("text_dim"))
        for x, label in ((x_tc, TX.tr("In / out")), (x_dur, TX.tr("Dur")), (x_cps, TX.tr("CPS")), (x_text, TX.tr("Text"))):
            p.drawText(QtCore.QRectF(x, 0, 200, line + pad), QtCore.Qt.AlignmentFlag.AlignVCenter, label)
        p.fillRect(QtCore.QRectF(0, line + pad - 1, w, 1), t.color("line"))
        mono = t.font("mono")
        ui = t.font("ui")
        st = CU.record_state(self.ctx)
        ff = st.frame_flicks()
        at = self.owner.playing_at
        most = self.owner.standard().get("max_cps") or 20
        for c, top, h in self.tops:
            chosen = c["item"] == self.owner.selected
            if chosen:
                p.fillRect(QtCore.QRectF(0, top, w, h), t.color("highlight"))
                p.setPen(QtGui.QPen(t.color("selected"), 1))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(QtCore.QRectF(0.5, top + 0.5, w - 1, h - 1))
            if at is not None and c["start"] <= at < c["end"]:
                p.fillRect(QtCore.QRectF(0, top, 3, h), t.color("record_monitor"))
            p.fillRect(QtCore.QRectF(0, top + h - 1, w, 1), t.color("line"))
            y = top + pad
            p.setFont(mono)
            p.setPen(t.color("text"))
            p.drawText(QtCore.QRectF(x_tc, y, x_dur - x_tc, line), QtCore.Qt.AlignmentFlag.AlignVCenter, st.timecode(c["start"] // ff))
            p.setPen(t.color("text_dim"))
            p.drawText(QtCore.QRectF(x_tc, y + line, x_dur - x_tc, line), QtCore.Qt.AlignmentFlag.AlignVCenter, st.timecode(c["end"] // ff))
            p.setFont(ui)
            dur = (c["end"] - c["start"]) / FLICKS
            short = any("on screen" in x for x in c["warnings"])
            p.setPen(t.color("warn") if short else t.color("text"))
            p.drawText(QtCore.QRectF(x_dur, y, x_cps - x_dur, line), QtCore.Qt.AlignmentFlag.AlignVCenter, f"{dur:.1f}")
            p.setPen(t.color("warn") if c["cps"] > most + 0.05 else t.color("text"))
            p.drawText(QtCore.QRectF(x_cps, y, x_text - x_cps, line), QtCore.Qt.AlignmentFlag.AlignVCenter, f"{c['cps']:.1f}")
            f = QtGui.QFont(ui)
            f.setItalic(bool(c["italic"]))
            p.setFont(f)
            p.setPen(t.color("text_dim") if c["sound"] else t.color("text"))
            room = max(int(x_warn - x_text - 4), 10)
            lines = c["text"].split("\n")[:2]
            for k, ln in enumerate(lines):
                p.drawText(QtCore.QRectF(x_text, y + k * line, room, line), QtCore.Qt.AlignmentFlag.AlignVCenter,
                           QtGui.QFontMetrics(f).elidedText(ln, QtCore.Qt.TextElideMode.ElideRight, room))
            if c["warnings"]:
                p.setFont(ui)
                p.setPen(t.color("warn"))
                p.drawText(QtCore.QRectF(x_warn, y, 12, line), QtCore.Qt.AlignmentFlag.AlignCenter, "▲")

    def cue_at(self, y):
        return next((c for c, top, h in self.tops if top <= y < top + h), None)

    def mousePressEvent(self, e):
        c = self.cue_at(e.position().y())
        self.setFocus()
        if c is None:
            return
        if e.button() == QtCore.Qt.MouseButton.RightButton:
            if c["item"] != self.owner.selected:
                self.owner.choose(c["item"], seek=False)
            self.owner.row_menu(c["item"], e.globalPosition().toPoint())
            return
        if c["item"] != self.owner.selected:
            self.owner.choose(c["item"])

    def mouseDoubleClickEvent(self, e):
        c = self.cue_at(e.position().y())
        if c is not None:
            self.owner.selected = c["item"]
            self.owner.edit_selected()

    def keyPressEvent(self, e):
        rows = self.shown()
        k = next((i for i, c in enumerate(rows) if c["item"] == self.owner.selected), -1)
        if e.key() in (QtCore.Qt.Key.Key_Down, QtCore.Qt.Key.Key_Up) and rows:
            k = min(len(rows) - 1, k + 1) if e.key() == QtCore.Qt.Key.Key_Down else max(0, k - 1)
            self.owner.choose(rows[k]["item"])
            return
        if e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and self.owner.selected:
            self.owner.edit_selected()
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        if self.cue_at(e.pos().y()) is None:
            self.owner.ctx.panel_menu(e.globalPos())
