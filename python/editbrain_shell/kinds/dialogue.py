"""The Dialogue panel (docs/dialogue-synth-spec.md §8): new words spoken in an actor's voice, and narration in any voice.

Fix: the line said at the record playhead, from its transcript. Type it as it should be
(a word changed, put in or taken out, the line run on at either end: the panel says what
it sees), choose the voice (from the line's own take by default) and Make 3 takes (or
Enter). Each take is heard back and said whole or not, joined into the line at once, and
played in it (▶); [ and ] step through them, \\ plays the line as it was. Put take N in
lays the fixed line on the Synth track over the line, the original keyed silent under it:
one undo step, nothing cut.

Voice-over: a script spoken in a voice onto a VO track at the record playhead, a clip a
paragraph and a marker a sentence, at -23 LUFS.

Voices: the project's own (kept as clips in the Voices bin, each with whether its speaker
agreed) and the built-in ones (made wholly by machine, in English, American and Australian
accents). A voice comes from the marked range of the record monitor's sequence, from a
file, from your own microphone (Record my voice: read a short passage aloud) or from a
description (Design a voice, once its tools are set up).

The work is the engine's (FixLine, MakeVoiceOver, CheckVoice and the rest: one job after
another on its dialogue thread); the panel asks, says what each job is doing and keeps
working meanwhile."""

import html
import os
import tempfile
import threading
import uuid

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain_shell import controls as CT
from editbrain_shell import spelling

from editbrain import registry
from editbrain.client import Engine
from editbrain import text as TX
from editbrain_shell.overflow import FlowLayout, narrow_combo

FLICKS = 705_600_000
PASSAGE = TX.tr_later("When the sun rose over the harbor, the fishing boats were already heading out past the lighthouse. "
                      "I could hear gulls, and somewhere a radio playing an old song. It was going to be a long, warm day.")


class Player(QtCore.QObject):
    """Plays a file (a take, a line, a voice) through the system's sound, one at a time."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.player = None
        self.playing = ""

    def play(self, path):
        from PySide6 import QtMultimedia as M
        if self.player is None:
            self.player = M.QMediaPlayer(self)
            self.out = M.QAudioOutput(self)
            self.player.setAudioOutput(self.out)
        self.player.stop()
        self.playing = path
        self.player.setSource(QtCore.QUrl.fromLocalFile(path))
        self.player.play()

    def stop(self):
        if self.player is not None:
            self.player.stop()
        self.playing = ""


class EnterMakes(QtCore.QObject):
    """Enter in the Say instead box makes takes (Shift+Enter a new line)."""

    def __init__(self, parent, fn):
        super().__init__(parent)
        self.fn = fn

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.KeyPress and e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) \
                and not e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
            self.fn()
            return True
        return False


def heading(text):
    lab = QtWidgets.QLabel(text.upper())
    CT.heading(lab)
    return lab


@registry.panel("dialogue", "Dialogue")
class Dialogue(registry.Panel):
    """New words in an actor's voice, narration in any voice, and the voices."""

    def build(self):
        self.busy = None  # (what, the engine's job, done) while a job runs
        self.line = None  # the line at the playhead (GetDialogueLine)
        self.line_at = None  # (sequence, a moment inside the line): where it is asked about again
        self.plan = None
        self.job = None  # the engine's job holding the takes
        self.takes = []  # the takes made, best heard first
        self.chosen = 0
        self.dirty = False  # the line's text typed over: not replaced as the playhead moves
        self.line_key = None
        self.why_not = {"local": "", "service": ""}  # why the production's AI policy allows no speech (GetVoices)
        self.design = (False, "")  # whether Design a voice is set up, and what to do if not
        self.player = Player(None)
        root = self.root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)
        tabs = QtWidgets.QHBoxLayout()
        tabs.setSpacing(4)
        self.tab_buttons = {}
        group = QtWidgets.QButtonGroup(root)
        for key, label in (("fix", TX.tr("Fix")), ("vo", TX.tr("Voice-over")), ("voices", TX.tr("Voices"))):
            b = QtWidgets.QToolButton(text=label, checkable=True)
            b.clicked.connect(lambda _=False, k=key: self.show_tab(k))
            group.addButton(b)
            tabs.addWidget(b)
            self.tab_buttons[key] = b
        tabs.addStretch(1)
        outer.addLayout(tabs)
        self.pages = QtWidgets.QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.pages.addWidget(self.build_fix())
        self.pages.addWidget(self.build_vo())
        self.pages.addWidget(self.build_voices())
        rep_row = QtWidgets.QHBoxLayout()
        rep_btn = QtWidgets.QPushButton(TX.tr("Synthetic speech in this sequence…"))
        rep_btn.setToolTip(TX.tr("Every piece of synthetic speech in the record monitor's sequence: where, what it says, its voice and whether its speaker agreed"))
        rep_btn.clicked.connect(self.show_report)
        rep_row.addWidget(rep_btn)
        rep_row.addStretch(1)
        outer.addLayout(rep_row)
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        CT.dim(self.status)
        outer.addWidget(self.status)
        self.poll = QtCore.QTimer(root, interval=100)
        self.poll.timeout.connect(self.check_busy)
        self.follow = QtCore.QTimer(root, singleShot=True, interval=250)
        self.follow.timeout.connect(self.follow_playhead)
        for key, fn in (("[", lambda: self.step_take(-1)), ("]", lambda: self.step_take(1)), ("\\", self.play_original)):
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), root)
            sc.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self.fill_voices()
        self.show_tab("fix")
        QtCore.QTimer.singleShot(0, self.root, self.follow_playhead)
        return root

    # The pages.

    def build_fix(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(heading(TX.tr("The line at the playhead")), 1)
        self.where = QtWidgets.QLabel("")
        CT.dim(self.where)
        top.addWidget(self.where)
        again = QtWidgets.QToolButton(text="↻")
        again.setToolTip(TX.tr("The line at the record playhead again (what you typed is replaced)"))
        again.clicked.connect(lambda: self.follow_playhead(force=True))
        top.addWidget(again)
        lay.addLayout(top)
        self.line_view = QtWidgets.QLabel(TX.tr("Stop on a line in the record monitor (a sequence with a transcribed take)"))
        self.line_view.setWordWrap(True)
        self.line_view.setTextFormat(QtCore.Qt.TextFormat.RichText)
        lay.addWidget(self.line_view)
        lay.addWidget(heading(TX.tr("Say instead")))
        self.say = QtWidgets.QPlainTextEdit()
        self.say.setMaximumHeight(90)
        self.say.setToolTip(TX.tr("The line as it should be. Enter makes takes (Shift+Enter a new line)"))
        self.say.textChanged.connect(self.said_changed)
        self.enter = EnterMakes(self.say, self.make_takes)
        self.say.installEventFilter(self.enter)
        lay.addWidget(self.say)
        self.plan_label = QtWidgets.QLabel("")
        CT.dim(self.plan_label)
        lay.addWidget(self.plan_label)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Voice")), 0, 0)
        self.fix_voice = narrow_combo(QtWidgets.QComboBox())
        self.fix_voice.currentIndexChanged.connect(lambda _i: self.voice_chosen(self.fix_voice, self.fix_accent))
        grid.addWidget(self.fix_voice, 0, 1)
        self.fix_accent = narrow_combo(QtWidgets.QComboBox())
        grid.addWidget(self.fix_accent, 0, 2)
        self.take_agreed = QtWidgets.QCheckBox(TX.tr("The actor agreed"))
        self.take_agreed.setToolTip(TX.tr("The actor agreed to their voice being used. Recorded with the fix: exporting a sequence with synthetic "
                                    "speech whose speaker didn't agree warns first"))
        self.take_agreed.toggled.connect(lambda _on: self.engine_changed())
        grid.addWidget(self.take_agreed, 2, 1, 1, 2)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Made by")), 1, 0)
        self.engine_box = narrow_combo(QtWidgets.QComboBox())
        self.engine_box.setToolTip(TX.tr("This machine: Chatterbox here, free, nothing leaves it. Elsewhere: a service with your key (Settings ▸ Generative AI)"))
        self.engine_box.currentIndexChanged.connect(lambda _i: self.engine_changed())
        grid.addWidget(self.engine_box, 1, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        self.sends = QtWidgets.QLabel("")
        self.sends.setWordWrap(True)
        CT.tone(self.sends, self.ctx.theme, "warn")  # what leaves this machine, said in the warning color
        self.sends.hide()
        lay.addWidget(self.sends)
        self.price = None  # (engine, text, n): the quote shown on the button
        self.quote_box = None
        self.make = QtWidgets.QPushButton(TX.tr("Make 3 takes"))
        self.make.setProperty("kind", "primary")
        self.make.clicked.connect(self.make_takes)
        lay.addWidget(self.make)
        head = QtWidgets.QHBoxLayout()
        head.addWidget(heading(TX.tr("Takes")), 1)
        hint = QtWidgets.QLabel(TX.tr("[ ] next · \\ the line as it was"))
        CT.dim(hint)
        head.addWidget(hint)
        lay.addLayout(head)
        self.take_list = QtWidgets.QListWidget()
        self.take_list.setMinimumHeight(90)
        self.take_list.setMaximumHeight(180)
        self.take_list.currentRowChanged.connect(self.take_chosen)
        self.take_list.itemDoubleClicked.connect(lambda _it: self.play_take())
        lay.addWidget(self.take_list)
        more = QtWidgets.QHBoxLayout()
        self.more = QtWidgets.QPushButton(TX.tr("More takes"))
        self.more.clicked.connect(lambda: self.make_takes(more=True))
        more.addWidget(self.more)
        self.read_btn = QtWidgets.QPushButton(TX.tr("A read of your own…"))
        self.read_btn.setToolTip(TX.tr("A recording of the line with the read you want (yours, anyone's), turned into the voice: its timing and delivery kept"))
        self.read_btn.clicked.connect(self.use_read)
        more.addWidget(self.read_btn)
        more.addStretch(1)
        lay.addLayout(more)
        self.room = QtWidgets.QCheckBox(TX.tr("Room tone under the new words"))
        self.room.setChecked(True)
        self.loud = QtWidgets.QCheckBox(TX.tr("Match the line's loudness"))
        self.loud.setChecked(True)
        self.fit = QtWidgets.QCheckBox(TX.tr("Fit to the original's length (up to 15%)"))
        self.fit.setToolTip(TX.tr("The new words made as long as the ones they replace, faster or slower by up to 15%, their pitch kept: the line keeps its length"))
        for w in (self.room, self.loud, self.fit):
            w.toggled.connect(self.options_changed)
            lay.addWidget(w)
        self.put = QtWidgets.QPushButton(TX.tr("Put the take in"))
        self.put.clicked.connect(self.put_in)
        lay.addWidget(self.put)
        note = QtWidgets.QLabel(TX.tr("On the Synth track over the line, the original keyed silent under it. One undo step; nothing cut."))
        note.setWordWrap(True)
        CT.dim(note)
        lay.addWidget(note)
        lay.addStretch(1)
        return page

    def build_vo(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(heading(TX.tr("Script")))
        self.script = QtWidgets.QPlainTextEdit()
        self.script.setPlaceholderText(TX.tr("The words to say. A blank line between paragraphs: each comes in as a clip of its own."))
        spelling.attach(self.script, self.ctx.theme, self.ctx.engine)  # misspelled words marked; put right from its right-click
        lay.addWidget(self.script, 1)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Voice")), 0, 0)
        self.vo_voice = narrow_combo(QtWidgets.QComboBox())
        self.vo_voice.currentIndexChanged.connect(lambda _i: self.voice_chosen(self.vo_voice, self.vo_accent))
        self.vo_accent = narrow_combo(QtWidgets.QComboBox())
        voice_row = FlowLayout()  # the voice and its accent side by side, or one over the other when narrow
        voice_row.addWidget(self.vo_voice, 1)
        voice_row.addWidget(self.vo_accent)
        grid.addLayout(voice_row, 0, 1, 1, 2)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Between sentences")), 1, 0)
        self.sent_pause = QtWidgets.QSpinBox()
        self.sent_pause.setRange(0, 3000)
        self.sent_pause.setSingleStep(50)
        self.sent_pause.setValue(350)
        self.sent_pause.setSuffix(" ms")
        grid.addWidget(self.sent_pause, 1, 1)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Between paragraphs")), 2, 0)
        self.para_pause = QtWidgets.QSpinBox()
        self.para_pause.setRange(0, 5000)
        self.para_pause.setSingleStep(100)
        self.para_pause.setValue(700)
        self.para_pause.setSuffix(" ms")
        grid.addWidget(self.para_pause, 2, 1)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Loudness")), 3, 0)
        self.vo_lufs = QtWidgets.QSpinBox()
        self.vo_lufs.setRange(-36, -10)
        self.vo_lufs.setValue(-23)
        self.vo_lufs.setSuffix(" LUFS")
        grid.addWidget(self.vo_lufs, 3, 1)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Pace")), 4, 0)
        self.vo_pace = QtWidgets.QSpinBox()
        self.vo_pace.setRange(50, 200)
        self.vo_pace.setSingleStep(5)
        self.vo_pace.setValue(100)
        self.vo_pace.setSuffix(" %")
        self.vo_pace.setToolTip(TX.tr("How fast it is said: 100 % as the voice speaks it, 90 % a little slower, 115 % faster. The pitch stays as it is"))
        self.vo_pace.valueChanged.connect(lambda _n: self.script_changed())
        grid.addWidget(self.vo_pace, 4, 1)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Versions")), 5, 0)
        self.vo_versions = QtWidgets.QSpinBox()
        self.vo_versions.setRange(1, 6)
        self.vo_versions.setValue(1)
        self.vo_versions.setToolTip(TX.tr("How many readings of the script to make. One goes straight in. With more, each is listed here to hear, and the ones you tick are cut in"))
        self.vo_versions.valueChanged.connect(lambda _n: self.script_changed())
        grid.addWidget(self.vo_versions, 5, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        self.vo_about = QtWidgets.QLabel(TX.tr("Onto a VO track at the record playhead."))
        CT.dim(self.vo_about)
        self.vo_about.setWordWrap(True)
        lay.addWidget(self.vo_about)
        self.vo_make = QtWidgets.QPushButton(TX.tr("Make the voice-over"))
        self.vo_make.setProperty("kind", "primary")
        self.vo_make.clicked.connect(self.make_vo)
        lay.addWidget(self.vo_make)
        # The versions made, to hear and choose: shown once there are some.
        self.vo_made = None  # (the job, its versions, where it goes in)
        self.vo_list = QtWidgets.QListWidget()
        self.vo_list.setToolTip(TX.tr("Click a version to hear it. Tick the ones to cut in: the first ticked sounds, the others go on VO tracks of their own under it, turned off"))
        self.vo_list.itemClicked.connect(lambda it: self.hear_version(self.vo_list.row(it)))
        self.vo_list.itemChanged.connect(lambda _it: self.enable())
        self.vo_list.hide()
        lay.addWidget(self.vo_list)
        self.vo_put = QtWidgets.QPushButton(TX.tr("Cut the ticked in"))
        self.vo_put.clicked.connect(self.put_versions_in)
        self.vo_put.hide()
        lay.addWidget(self.vo_put)
        # Followed once all it shows is made: the spelling's marks, drawn as they are
        # attached, change the script's document, and its textChanged comes at once.
        self.script.textChanged.connect(self.script_changed)
        return page

    def build_voices(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        for text, tip, fn in ((TX.tr("+ From the marked range"), TX.tr("The speech between the marks of the monitor in use (a take in the source monitor, or the record monitor's sequence): 5 to 15 seconds of one person, clean"), self.voice_from_marks),
                              (TX.tr("+ From a file…"), TX.tr("A recording of the voice: 5 to 15 seconds of one person speaking"), self.voice_from_file),
                              (TX.tr("+ Record my voice…"), TX.tr("Read a short passage aloud into your microphone: your own voice, to narrate with"), self.record_voice),
                              (TX.tr("+ Design a voice…"), TX.tr("A new voice made from a description: no one's recording behind it"), self.design_voice)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.setStyleSheet("text-align: left; padding-left: 10px;")
            b.clicked.connect(fn)
            lay.addWidget(b)
        self.voice_list = QtWidgets.QTreeWidget()
        self.voice_list.setHeaderLabels([TX.tr("Voice"), "", TX.tr("Agreed")])
        self.voice_list.setRootIsDecorated(True)
        self.voice_list.itemDoubleClicked.connect(lambda it, _c: self.play_voice(it))
        self.voice_list.itemChanged.connect(self.consent_changed)
        self.voice_list.header().setStretchLastSection(False)
        self.voice_list.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.voice_list, 1)
        tip = QtWidgets.QLabel(TX.tr("Double-click a voice to hear it. Agreed: its speaker agreed to their voice being used "
                               "(built-in voices are no one's). An engine elsewhere is offered only for those."))
        tip.setWordWrap(True)
        CT.dim(tip)
        lay.addWidget(tip)
        return page

    def show_tab(self, key):
        self.tab_buttons[key].setChecked(True)
        self.pages.setCurrentIndex(["fix", "vo", "voices"].index(key))
        if key == "fix":
            self.follow_playhead()

    # Voices: the choices in Fix and Voice-over, and the Voices page.

    def fill_voices(self):
        e = self.ctx.engine
        try:
            vs = e.voices()
        except Exception:  # noqa: BLE001
            vs = {}
        mine = vs.get("voices") or []
        stock = {"accents": vs.get("accents") or {}, "voices": vs.get("built_in") or []}
        self.why_not = {"local": vs.get("why_not", ""), "service": vs.get("why_not_service", "")}
        self.design = (bool(vs.get("design_ready")), vs.get("design_why", ""))
        self.accent_names = stock.get("accents") or {}
        for box, with_take in ((self.fix_voice, True), (self.vo_voice, False)):
            keep = box.currentData()
            box.blockSignals(True)
            box.clear()
            if with_take:
                box.addItem(TX.tr("From the line's own take"), {"kind": "take"})
            for v in mine:
                box.addItem(f"{v['name']}{'' if v['consent'] else ' (not agreed)'}", {**v, "kind": "project", "made_from": v["kind"]})
            for v in stock["voices"]:
                box.addItem(TX.tr("{label} (built in)", label=v['label']), {"kind": "stock", "id": v["id"], "label": v["label"], "accents": v["accents"]})
            k = next((i for i in range(box.count()) if box.itemData(i) == keep), 0)
            box.setCurrentIndex(k)
            box.blockSignals(False)
        self.voice_chosen(self.fix_voice, self.fix_accent)
        self.voice_chosen(self.vo_voice, self.vo_accent)
        keep = self.engine_box.currentData()
        self.engine_box.blockSignals(True)
        self.engine_box.clear()
        self.engine_box.addItem(TX.tr("This machine"), "here")
        # A service the production's AI policy doesn't allow stays listed, grayed, saying why.
        for x in vs.get("engines") or []:
            not_here = x.get("why_not")
            self.engine_box.addItem(TX.tr("{title} · not in this production", title=x['title']) if not_here else x["title"], x["id"])
            if not_here:
                it = self.engine_box.model().item(self.engine_box.count() - 1)
                it.setEnabled(False)
                it.setToolTip(not_here)
        self.engine_box.setCurrentIndex(max(0, self.engine_box.findData(keep)))
        self.engine_box.blockSignals(False)
        self.engine_changed()
        self.voice_list.blockSignals(True)
        self.voice_list.clear()
        top = QtWidgets.QTreeWidgetItem([TX.tr("This project")])
        self.voice_list.addTopLevelItem(top)
        for v in mine:
            made = {"take": "from a take", "file": "from a file", "recorded": "recorded", "designed": "designed"}.get(v["kind"], v["kind"])
            it = QtWidgets.QTreeWidgetItem([v["name"], made, ""])
            it.setData(0, QtCore.Qt.ItemDataRole.UserRole, {**v, "kind": "project", "made_from": v["kind"]})
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(2, QtCore.Qt.CheckState.Checked if v["consent"] else QtCore.Qt.CheckState.Unchecked)
            it.setToolTip(0, v.get("about") or "")
            top.addChild(it)
        if not mine:
            top.addChild(QtWidgets.QTreeWidgetItem([TX.tr("(none yet)")]))
        groups = {}
        for v in stock["voices"]:
            g = groups.get(v["group"])
            if g is None:
                g = groups[v["group"]] = QtWidgets.QTreeWidgetItem([TX.tr("Built in: {group}", group=v['group'].lower())])
                self.voice_list.addTopLevelItem(g)
            for acc, path in v["accents"].items():
                it = QtWidgets.QTreeWidgetItem([v["label"], self.accent_names.get(acc, ""), "—"])
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, {"kind": "stock", "path": path})
                it.setToolTip(0, (v.get("made") or {}).get(acc, {}).get("description", ""))
                g.addChild(it)
        self.voice_list.expandItem(top)
        self.voice_list.blockSignals(False)

    def voice_chosen(self, box, accent_box):
        v = box.currentData() or {}
        if box is getattr(self, "fix_voice", None) and hasattr(self, "take_agreed"):
            self.take_agreed.setVisible(v.get("kind") == "take")
            QtCore.QTimer.singleShot(0, self.root, self.engine_changed)
        accent_box.clear()
        accents = v.get("accents") or {}
        for acc in accents:
            if acc != "own":
                accent_box.addItem(self.accent_names.get(acc, acc), acc)
        accent_box.setVisible(accent_box.count() > 1)

    def fix_agreed(self):
        """(whether the Fix voice's speaker agreed, the voice's kind and name, its
        reference's seconds)."""
        v = self.fix_voice.currentData() or {"kind": "take"}
        if v["kind"] == "take":
            secs = None
            return self.take_agreed.isChecked(), ("take", ""), secs
        if v["kind"] == "project":
            return bool(v.get("consent")), ("project", v["name"]), v.get("seconds")
        return True, ("stock", v.get("label", "")), None

    def engine_changed(self):
        """Made by chosen: what leaves the machine said, the price asked, and an engine
        elsewhere refused for a voice its speaker didn't agree to."""
        if not hasattr(self, "sends"):
            return
        made_by = self.engine_box.currentData() or "here"
        if made_by == "here":
            self.sends.hide()
            self.make.setText(TX.tr("Make 3 takes"))
            self.enable()
            return
        title = self.engine_box.currentText()
        ok, (whose, name), secs = self.fix_agreed()
        if not ok and whose == "take":
            self.sends.setText(TX.tr("The actor's voice isn't sent anywhere until its speaker is marked as agreeing "
                                     "(The actor agreed, or Agreed in Voices). This machine can still make it."))
        elif not ok:
            self.sends.setText(TX.tr("{name}'s voice isn't sent anywhere until its speaker is marked as agreeing "
                                     "(The actor agreed, or Agreed in Voices). This machine can still make it.", name=name[:1].upper() + name[1:]))
        elif whose == "take":
            self.sends.setText(TX.tr("Sends the actor's voice (a stretch of it) and the line to {service}. What they keep is up to their terms.", service=title))
        elif whose == "project" and secs:
            self.sends.setText(TX.tr("Sends {name}'s voice ({seconds} s of it) and the line to {service}. What they keep is up to their terms.", name=name, seconds=f"{secs:.0f}", service=title))
        elif whose == "project":
            self.sends.setText(TX.tr("Sends {name}'s voice (a stretch of it) and the line to {service}. What they keep is up to their terms.", name=name, service=title))
        else:
            self.sends.setText(TX.tr("Sends the built-in {voice} voice (a stretch of it) and the line to {service}. What they keep is up to their terms.", voice=name, service=title))
        self.sends.show()
        self.make.setText(TX.tr("Make 3 takes · asking the price…"))
        text = self.plan["text"] if self.plan else ""
        if text and ok:
            # The price is the engine's to ask (QuoteVoice), on a connection of its own:
            # the service may take a moment to answer.
            box = {}
            self.quote_box = (made_by, box)
            path = self.ctx.engine.path

            def ask():
                try:
                    box["q"] = Engine(path).quote_voice(made_by, text, 3)
                except Exception as ex:  # noqa: BLE001
                    box["error"] = str(ex)
            threading.Thread(target=ask, daemon=True).start()
            QtCore.QTimer.singleShot(200, self.root, self.show_quote)
        else:
            self.make.setText(TX.tr("Make 3 takes"))
        self.enable()

    def show_quote(self):
        if self.quote_box is None:
            return
        made_by, box = self.quote_box
        if not box:
            QtCore.QTimer.singleShot(200, self.root, self.show_quote)
            return
        if made_by != self.engine_box.currentData():
            return
        q = box.get("q") or {}
        if "error" in box:
            self.make.setText(TX.tr("Make 3 takes"))
            self.said(box["error"])
        elif q.get("credits") is not None:
            left = q.get("left")
            self.make.setText(TX.tr("Make 3 takes · about {credits} credits ({left} left)", credits=q['credits'], left=left) if left is not None else
                              TX.tr("Make 3 takes · about {credits} credits", credits=q['credits']))
        elif q.get("usd") is not None:
            self.make.setText(TX.tr("Make 3 takes · ${price}", price=f"{q['usd']:.2f}"))
        else:
            self.make.setText(TX.tr("Make 3 takes · price not said"))
        if q.get("over"):
            self.wrong(q["over"])
        self.quote = q
        self.enable()

    def voice_of(self, box, accent_box):
        """The voice chosen, as the engine's commands take one."""
        v = box.currentData() or {"kind": "take"}
        if v["kind"] == "take":
            return {"kind": "take", "consent": self.take_agreed.isChecked()}
        if v["kind"] == "project":
            return {"kind": "project", "clip": v["clip"]}
        return {"kind": "built-in", "id": v["id"], "accent": accent_box.currentData() or "own"}

    def play_voice(self, item):
        v = item.data(0, QtCore.Qt.ItemDataRole.UserRole) or {}
        if v.get("path"):
            self.player.play(v["path"])
        elif v.get("clip"):
            self.said(TX.tr("the voice's file can't be found"))

    def consent_changed(self, item, column):
        v = item.data(0, QtCore.Qt.ItemDataRole.UserRole) or {}
        if column != 2 or v.get("kind") != "project":
            return
        on = item.checkState(2) == QtCore.Qt.CheckState.Checked
        try:
            self.ctx.engine.set_voice_consent(v["clip"], on)
            self.said(TX.tr("{name}: agreed (an engine elsewhere is offered for it)", name=v['name']) if on else
                      TX.tr("{name}: not agreed (an engine elsewhere is never offered for it)", name=v['name']))
        except Exception as ex:  # noqa: BLE001
            self.said(str(ex))
        QtCore.QTimer.singleShot(0, self.root, self.fill_voices)

    # The line at the playhead.

    def record(self):
        st = self.ctx._shell.monitor_states.get("record")
        if st is None or not st.sequence:
            return None
        rate = st.rate or (24000, 1001)
        return st.sequence, st.frame * FLICKS * rate[1] // rate[0], st.moving

    def follow_playhead(self, force=False):
        if self.pages.currentIndex() != 0 or (self.busy is not None and not force):
            return
        rec = self.record()
        if rec is None:
            self.line = None
            self.line_view.setText(TX.tr("Stop on a line in the record monitor (a sequence with a transcribed take)"))
            return
        seq, at, moving = rec
        if moving and not force:
            return
        if self.dirty and not force:
            return
        try:
            line = self.ctx.engine.dialogue_line(seq, at)
        except Exception as ex:  # noqa: BLE001
            self.line = None
            self.line_view.setText(html.escape(str(ex)))
            self.where.setText("")
            return
        key = (line["media"], line["first"], line["last"])
        if key == self.line_key and not force:
            return
        self.line_key = key
        self.line = line
        first = line["words"][0]
        self.line_at = (seq, line["base"] + round((first["start"] + first["end"]) / 2 * FLICKS))  # inside its first word
        self.where.setText(line["name"] + (f" · speaker {line['speaker'] + 1}" if line.get("speaker") is not None else ""))
        self.say.blockSignals(True)
        self.say.setPlainText(line["text"])
        self.say.blockSignals(False)
        self.dirty = False
        self.clear_takes()
        self.said_changed(typed=False)

    def said_changed(self, typed=True):
        if typed:
            self.dirty = True
        if self.line is None:
            self.plan = None
            self.plan_label.setText("")
            return
        try:
            p = self.ctx.engine.dialogue_line(*self.line_at, text=self.say.toPlainText().strip()).get("plan") if self.say.toPlainText().strip() else None
        except Exception:  # noqa: BLE001  (the line is gone from the cut: nothing to plan)
            p = None
        if self.plan and p and p["text"] != self.plan.get("text"):
            self.clear_takes()
        changed_text = (self.plan or {}).get("text") != (p or {}).get("text")
        self.plan = p
        if changed_text and (self.engine_box.currentData() or "here") != "here":
            QtCore.QTimer.singleShot(0, self.root, self.engine_changed)
        words = [w["text"] for w in self.line["words"]]
        if p is None:
            self.line_view.setText(html.escape(" ".join(words)))
            self.plan_label.setText(TX.tr("Type the line as it should be."))
        else:
            a, b = p["gone"]
            parts = [html.escape(w) for w in words]
            for k in range(a, b):
                parts[k] = f"<span style='background:#4a2b2b;color:#ffb4a8;text-decoration:line-through'>{parts[k]}</span>"
            self.line_view.setText(" ".join(parts))
            new = p["new"]
            gone = words[a:b]
            what = {"replace": TX.tr("Replace: {gone} → {words}", gone=' '.join(gone), words=' '.join(new)), "insert": TX.tr("Put in: {words}", words=' '.join(new)),
                    "extend_end": TX.tr("Add at the end: {words}", words=' '.join(new)), "extend_start": TX.tr("Add at the start: {words}", words=' '.join(new))}[p["mode"]]
            self.plan_label.setText(f"<span style='background:#2a3f63;color:#e8efff;padding:2px 6px'>{html.escape(what)}</span>  {TX.tr('Enter to make takes')}")
        self.enable()

    # Takes.

    def clear_takes(self):
        self.takes, self.job, self.chosen = [], None, 0
        self.take_list.clear()
        self.player.stop()
        self.enable()

    def enable(self):
        idle = self.busy is None
        elsewhere = getattr(self, "engine_box", None) is not None and (self.engine_box.currentData() or "here") != "here"
        blocked = elsewhere and (not self.fix_agreed()[0] or bool((getattr(self, "quote", None) or {}).get("over")))
        self.make.setEnabled(idle and self.plan is not None and not blocked)
        self.more.setEnabled(idle and bool(self.takes))
        self.read_btn.setEnabled(idle and self.plan is not None)
        n = self.take_list.currentRow()
        self.put.setEnabled(idle and 0 <= n < len(self.takes) and bool(self.takes[n].get("path")))
        self.put.setText(TX.tr("Put take {number} in", number=n + 1) if 0 <= n < len(self.takes) else TX.tr("Put the take in"))
        self.vo_make.setEnabled(idle and bool(self.script.toPlainText().strip()))
        ticked = len(self.ticked_versions())
        self.vo_put.setEnabled(idle and ticked > 0)
        self.vo_put.setText(TX.tr("Cut the {ticked} ticked in", ticked=ticked) if ticked > 1 else TX.tr("Cut the ticked one in") if ticked else TX.tr("Cut the ticked in"))
        self.fit.setEnabled(idle and self.plan is not None and self.plan["mode"] == "replace")
        # The production's AI policy (docs/ai-policy.md): making speech grayed, saying why.
        why = self.why_not["service" if elsewhere else "local"]
        tips = self.__dict__.setdefault("own_tips", {})
        for b in (self.make, self.more, self.read_btn, self.put, self.vo_make, self.vo_put):
            tips.setdefault(b, b.toolTip())
            if why:
                b.setEnabled(False)
            b.setToolTip(why or tips[b])



    def run(self, what, start, done):
        """A job of the engine's: `start()` asks for it (its id), `done(result)` here once
        it has ended."""
        if self.busy is not None:
            return
        try:
            job = start()
        except Exception as ex:  # noqa: BLE001  (refused: said in the panel)
            self.wrong(str(ex))
            return
        self.busy = (what, job, done)
        self.said(what + "…", working=True)
        self.enable()
        self.poll.start()

    def check_busy(self):
        if self.busy is None:
            self.poll.stop()
            return
        what, job, done = self.busy
        try:
            j = self.ctx.engine.dialogue_jobs(job)[0]
        except Exception as ex:  # noqa: BLE001
            j = {"state": "failed", "error": str(ex)}
        if j["state"] in ("queued", "running"):
            p = j.get("progress")
            self.said(f"{j.get('stage') or what}{f' ({int(p * 100)}%)' if p else ''}…", working=True)
            return
        self.busy, self.busy_job = None, job
        self.poll.stop()
        if j["state"] != "done" or j.get("error"):
            self.wrong(j.get("error") or j["state"])
        else:
            try:
                done(j["result"])
            except Exception as ex:  # noqa: BLE001
                self.wrong(str(ex))
        self.enable()

    def said(self, text, working=False):
        """The line under the panel; `working`: a job is running, said in the warning color."""
        CT.working(self.status, self.ctx.theme, working)
        self.status.setText(text)

    def wrong(self, why):
        """What went wrong, or was refused, said in the warning color."""
        self.said(f"<span style='color:#ff9f6b'>{html.escape(why)}</span>")

    def options(self):
        fits = self.plan is not None and self.plan["mode"] == "replace"
        return {"room_tone": self.room.isChecked(), "loudness": self.loud.isChecked(), "fit": fits and self.fit.isChecked()}

    def make_takes(self, more=False):
        if self.line is None or self.plan is None or self.busy is not None:
            return
        voice = self.voice_of(self.fix_voice, self.fix_accent)
        made_by = self.engine_box.currentData() or "here"
        if made_by != "here" and not self.fix_agreed()[0]:
            self.said(TX.tr("That voice isn't sent anywhere until its speaker is marked as agreeing."))
            return
        more = more and self.job is not None
        if not more:
            self.clear_takes()
        had = {t["seed"] for t in self.takes}
        e, (seq, at), text, opts = self.ctx.engine, self.line_at, self.plan["text"], self.options()

        def start():
            if more:
                return e.fix_line(job=self.job, voice=voice, made_by=made_by, **opts)
            return e.fix_line(seq, at, text, voice=voice, made_by=made_by, **opts)

        def done(got):
            self.job = self.busy_job
            self.takes = got["takes"]
            self.fill_takes()
            new = [t for t in got["takes"] if t["seed"] not in had]
            whole = sum(1 for t in new if t.get("match", 0) >= 0.99)
            self.said(TX.trn("{n} take, {whole} said every word. ▶ or double-click to hear one in the line; [ ] next; \\ the line as it was.",
                              "{n} takes, {whole} said every word. ▶ or double-click to hear one in the line; [ ] next; \\ the line as it was.", len(new), whole=whole))

        self.run(TX.tr("Making takes"), start, done)

    def fill_takes(self):
        self.take_list.blockSignals(True)
        self.take_list.clear()
        for k, t in enumerate(self.takes):
            whole = t.get("match", 1.0) >= 0.99
            missing = ""
            if not whole and t.get("heard") is not None:
                lost = t.get("missing") or []
                missing = TX.tr("left out “{words}”", words=' '.join(lost[:3])) if lost else TX.tr("said differently")
            ch = t.get("change")
            it = QtWidgets.QListWidgetItem(f"▶  {TX.tr('Take {number}', number=k + 1)}    {TX.tr('every word') if whole else missing}    {'' if ch is None else TX.tr('{seconds} s', seconds=f'{ch:+.2f}')}")
            it.setForeground(QtGui.QBrush(QtGui.QColor("#a6e3b4" if whole else "#f2b45b")))
            it.setToolTip(TX.tr("Heard: {words}", words=t.get('heard', '')))
            self.take_list.addItem(it)
        self.take_list.blockSignals(False)
        if self.takes:
            self.take_list.setCurrentRow(0)
        self.enable()

    def take_chosen(self, row):
        self.chosen = row
        self.enable()

    def step_take(self, d):
        if not self.takes:
            return
        self.take_list.setCurrentRow((self.take_list.currentRow() + d) % len(self.takes))
        self.play_take()

    def play_take(self):
        n = self.take_list.currentRow()
        if 0 <= n < len(self.takes) and self.takes[n].get("path"):
            self.player.play(self.takes[n]["path"])

    def play_original(self):
        """The line as it was, from its file (A/B against a take)."""
        if self.line is None:
            return
        try:
            out = self.ctx.engine.dialogue_line(*self.line_at, original=True).get("original")
        except Exception:  # noqa: BLE001
            out = None
        if out and os.path.exists(out):
            self.player.play(out)

    def options_changed(self):
        """Room tone or loudness changed: the takes joined in again with it."""
        if not self.takes or self.job is None or self.busy is not None:
            return
        e, job, opts = self.ctx.engine, self.job, self.options()

        def done(got):
            self.takes = got["takes"]
            self.fill_takes()
            self.said(TX.tr("The takes joined in again."))
        self.run(TX.tr("Joining the takes in again"), lambda: e.join_takes(job, **opts), done)

    def use_read(self):
        """A recording of the line (any read) turned into the voice, used as a take."""
        if self.line is None or self.plan is None:
            return
        from editbrain_shell import choosers
        path = choosers.file(self.ctx, TX.tr("A read of the line (a sound or video file)"))
        if not path:
            return
        voice = self.voice_of(self.fix_voice, self.fix_accent)
        made_by = self.engine_box.currentData() or "here"
        if made_by != "here" and not self.fix_agreed()[0]:
            self.said(TX.tr("That voice isn't sent anywhere until its speaker is marked as agreeing."))
            return
        e, (seq, at), text, opts, job = self.ctx.engine, self.line_at, self.plan["text"], self.options(), self.job

        def start():
            if job is not None:
                return e.fix_line(job=job, voice=voice, made_by=made_by, read=path, **opts)
            return e.fix_line(seq, at, text, voice=voice, made_by=made_by, read=path, **opts)

        def done(got):
            self.job = self.busy_job
            self.takes = got["takes"]
            self.fill_takes()
            self.said(TX.tr("Your read, in the voice, is take 1."))
        self.run(TX.tr("Turning the read into the voice"), start, done)

    def put_in(self):
        n = self.take_list.currentRow()
        if not (0 <= n < len(self.takes)) or self.job is None or self.busy is not None:
            return
        e, job, seed = self.ctx.engine, self.job, self.takes[n]["seed"]
        text = self.say.toPlainText()

        def done(_got):
            self.said(TX.tr("Take {number} is in, on the Synth track (one undo step: Edit ▸ Undo takes it out).", number=n + 1))
            if self.say.toPlainText() == text:  # a change typed while it went in is kept
                self.dirty = False
            self.line_key = None
            self.clear_takes()
            # The line again as it is now, unless a change was typed meanwhile (kept).
            QtCore.QTimer.singleShot(300, self.root, lambda: None if self.dirty else self.follow_playhead(force=True))
        self.run(TX.tr("Putting take {number} in", number=n + 1), lambda: e.put_take_in(job, seed), done)

    # Voice-over.

    def script_changed(self):
        try:
            got = self.ctx.engine.script_parts(self.script.toPlainText())
        except Exception:  # noqa: BLE001
            got = {"paragraphs": [], "sentences": 0}
        paras, n = got["paragraphs"], got["sentences"]
        if n:
            v = self.vo_versions.value()
            pace = self.vo_pace.value() / 100
            where = TX.tr("Onto a VO track at the record playhead.") if v == 1 else \
                TX.trn("{n} version to hear and choose from, none cut in until you say.", "{n} versions to hear and choose from, none cut in until you say.", v)
            about = TX.tr("{paragraphs}, {sentences}: about {spoken} s spoken, about {making} s to make here.",
                          paragraphs=TX.trn("{n} paragraph", "{n} paragraphs", len(paras)), sentences=TX.trn("{n} sentence", "{n} sentences", n),
                          spoken=f"{got['seconds_spoken'] / pace:.0f}", making=f"{got['seconds_to_make'] * v:.0f}")
            self.vo_about.setText(f"{about} {where}")
        else:
            self.vo_about.setText(TX.tr("Onto a VO track at the record playhead."))
        self.enable()

    def make_vo(self):
        rec = self.record()
        if rec is None:
            self.said(TX.tr("Put a sequence in the record monitor first: the voice-over goes in at its playhead."))
            return
        seq, at, _ = rec
        voice = self.voice_of(self.vo_voice, self.vo_accent)
        e, script = self.ctx.engine, self.script.toPlainText()
        kw = {"sentence_pause_ms": self.sent_pause.value(), "paragraph_pause_ms": self.para_pause.value(), "target_lufs": float(self.vo_lufs.value())}
        if self.vo_pace.value() != 100:
            kw["pace"] = self.vo_pace.value() / 100
        versions = self.vo_versions.value()
        if versions > 1:
            kw["versions"] = versions
        started = {}

        def start():
            started["job"] = e.make_voice_over(seq, at, script, voice, **kw)
            return started["job"]

        def done(g):
            if g.get("waiting"):
                self.show_versions(started["job"], g["versions"], seq, at)
                self.said(TX.trn("{n} version is made and in the Dialogue bin. Click one to hear it, tick the ones you want, then Cut the ticked in.",
                                  "{n} versions are made and in the Dialogue bin. Click one to hear it, tick the ones you want, then Cut the ticked in.", len(g['versions'])))
                return
            self.said(TX.trn("The voice-over is in: {n} clip on the VO track, a marker at each sentence (one undo step).",
                              "The voice-over is in: {n} clips on the VO track, a marker at each sentence (one undo step).", len(g['clips'])))
        self.run(TX.tr("Making the voice-over") if versions == 1 else TX.tr("Making {count} versions of the voice-over", count=versions), start, done)

    def show_versions(self, job, versions, seq, at):
        """The versions a voice-over job made, listed to hear and tick."""
        self.vo_made = (job, versions, seq, at)
        self.vo_list.blockSignals(True)
        self.vo_list.clear()
        for v in versions:
            it = QtWidgets.QListWidgetItem(TX.tr("Version {number} · {seconds} s", number=v['version'], seconds=f"{v['seconds']:.1f}"))
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Unchecked)
            self.vo_list.addItem(it)
        self.vo_list.blockSignals(False)
        self.vo_list.setFixedHeight(min(len(versions), 6) * self.vo_list.sizeHintForRow(0) + 2 * self.vo_list.frameWidth() if versions else 0)
        self.vo_list.setVisible(bool(versions))
        self.vo_put.setVisible(bool(versions))
        self.enable()

    def ticked_versions(self):
        """The numbers of the versions ticked, in the list's order."""
        if self.vo_made is None:
            return []
        return [v["version"] for k, v in enumerate(self.vo_made[1]) if self.vo_list.item(k) is not None and self.vo_list.item(k).checkState() == QtCore.Qt.CheckState.Checked]

    def hear_version(self, n):
        """Version `n` of the list played, from the file made to hear it by."""
        if self.vo_made is not None and 0 <= n < len(self.vo_made[1]):
            path = self.vo_made[1][n].get("hear")
            if path and os.path.exists(path):
                self.player.play(path)

    def put_versions_in(self):
        """The ticked versions cut in: the first on the VO track, the others on VO tracks
        of their own under it, turned off (PutVoiceOverIn; one undo step)."""
        chosen = self.ticked_versions()
        if not chosen or self.vo_made is None:
            return
        job = self.vo_made[0]
        try:
            got = self.ctx.engine.put_voice_over_in(job, chosen)
        except Exception as ex:  # noqa: BLE001  (refused: said in the panel)
            self.wrong(str(ex))
            return
        if len(chosen) == 1:
            self.said(TX.tr("Version {number} is in on the VO track, a marker at each sentence (one undo step).", number=chosen[0]))
        else:
            rest = ", ".join(str(n) for n in chosen[1:])
            if len(chosen) == 2:
                self.said(TX.tr("Version {number} is in on the VO track and sounds; {other} is on VO 2, turned off: turn one on (and the first off) to hear it in the cut. One undo step.",
                                number=chosen[0], other=rest))
            else:
                self.said(TX.tr("Version {number} is in on the VO track and sounds; {others} are on VO 2 to {last}, turned off: turn one on (and the first off) to hear it in the cut. One undo step.",
                                number=chosen[0], others=rest, last=len(chosen)))
        self.show_versions(job, [], 0, 0)
        self.vo_made = None

    def say_again(self, sequence, row, text=None):
        """A voice-over sentence (its marker's row) said again (another seed, or `text`)."""
        e = self.ctx.engine

        def done(g):
            self.said(TX.tr("Said again ({change} s): the paragraph is back in its place, its markers with it (one undo step).", change=f"{g['change']:+.2f}"))
        self.run(TX.tr("Saying the sentence again"), lambda: e.say_again(sequence, row, text=text or ""), done)

    def show_report(self):
        rec = self.record()
        if rec is None:
            self.said(TX.tr("Put a sequence in the record monitor."))
            return
        seq = rec[0]
        rows = self.ctx.engine.synthetic_speech(seq)["rows"]
        d = QtWidgets.QDialog(self.root)
        d.setWindowTitle(TX.tr("Synthetic speech in this sequence"))
        d.resize(900, 420)
        lay = QtWidgets.QVBoxLayout(d)
        lay.addWidget(QtWidgets.QLabel(TX.trn("{n} piece of synthetic speech", "{n} pieces of synthetic speech", len(rows)) if rows else TX.tr("0 pieces of synthetic speech: none")))
        cols = [TX.tr("Track"), TX.tr("In"), TX.tr("Out"), TX.tr("What"), TX.tr("Voice"), TX.tr("Agreed"), TX.tr("Says"), TX.tr("Replaced"), TX.tr("Made by")]
        t = QtWidgets.QTableWidget(len(rows), len(cols))
        t.setHorizontalHeaderLabels(cols)
        for i, r in enumerate(rows):
            for j, v in enumerate([r["track"], r["in"], r["out"], r["what"], r["voice"], TX.tr("yes") if r["agreed"] else TX.tr("NO"), r["said"], r["replaced"], r["engine"]]):
                t.setItem(i, j, QtWidgets.QTableWidgetItem(v))
        t.horizontalHeader().setStretchLastSection(False)
        t.horizontalHeader().setSectionResizeMode(6, QtWidgets.QHeaderView.ResizeMode.Stretch)
        lay.addWidget(t, 1)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        save = bb.addButton(TX.tr("Save as CSV…"), QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)

        def save_csv():
            from editbrain_shell import choosers
            path = choosers.file(self.ctx, TX.tr("Save the list"), save=True, filters="CSV (*.csv)")
            if path:
                try:
                    self.ctx.engine.write_synthetic_speech(seq, path)
                    self.said(TX.tr("The list is in {path}.", path=path))
                except Exception as ex:  # noqa: BLE001
                    self.wrong(str(ex))
        save.clicked.connect(save_csv)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        self.report_dialog = d
        d.show()

    # New voices.

    def ask_name(self, title, default_name, own=False, about="", nobody=False):
        """The name-and-consent question (a check sets self.answer to answer it)."""
        if getattr(self, "answer", None) is not None:
            return self.answer
        return self.name_and_consent(title, default_name, own=own, about=about, nobody=nobody)

    def name_and_consent(self, title, default_name, own=False, about="", nobody=False):
        """Asked: the voice's name and whether its speaker agreed (yours: ticked; a designed
        voice: no one's, so nothing to ask). (name, agreed) or None."""
        d = QtWidgets.QDialog(self.root)
        d.setWindowTitle(title)
        lay = QtWidgets.QFormLayout(d)
        name = QtWidgets.QLineEdit(default_name)
        lay.addRow(TX.tr("Name"), name)
        agreed = QtWidgets.QCheckBox(TX.tr("This is my own voice") if own else TX.tr("The speaker agreed to their voice being used"))
        agreed.setChecked(own or nobody)
        if nobody:
            agreed.hide()
            lay.addRow("", QtWidgets.QLabel(TX.tr("No one's voice: made from a description.")))
        else:
            lay.addRow("", agreed)
        if about:
            lab = QtWidgets.QLabel(about)
            lab.setWordWrap(True)
            CT.tone(lab, self.ctx.theme, "warn")
            lay.addRow("", lab)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addRow(bb)
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted or not name.text().strip():
            return None
        return name.text().strip(), agreed.isChecked()

    def keep_voice(self, look, own=False, nobody=False):
        """A stretch of sound looked at as a voice by the engine (`look()` asks for it: a
        CheckVoice job), then kept with the project once named."""
        e = self.ctx.engine

        def done(v):
            job = self.busy_job
            warn = "; ".join(v["warnings"])
            got = self.ask_name(TX.tr("Keep the voice"), v["name"], own=own, nobody=nobody,
                                about=f"{v['seconds']:.1f} s. {warn}" if warn else TX.tr("{seconds} s of speech.", seconds=f"{v['seconds']:.1f}"))
            if got is None:
                self.said(TX.tr("The voice wasn't kept."))
                return
            self.keep_named(lambda: e.keep_voice(got[0], job=job, consent=got[1]), got[0])
        self.run(TX.tr("Checking the voice"), look, done)

    def keep_named(self, keep, name):
        """`keep()` asks the engine to keep a voice called `name` (a KeepVoice job)."""
        def kept(_got):
            self.fill_voices()
            self.said(TX.tr("{name} is a voice of this project (in the Voices bin).", name=name))
        QtCore.QTimer.singleShot(0, self.root, lambda: self.run(TX.tr("Keeping {name}", name=name), keep, kept))





    def voice_from_marks(self):
        """A voice from the marks of the monitor in use: a take in the source monitor, else
        the record monitor's sequence (the engine says which, and what is missing)."""
        self.keep_voice(lambda: self.ctx.engine.check_voice())

    def voice_from_file(self):
        from editbrain_shell import choosers
        path = choosers.file(self.ctx, TX.tr("A recording of the voice (5 to 15 seconds of one person)"))
        if path:
            self.keep_voice(lambda: self.ctx.engine.check_voice(path=path))

    def record_voice(self):
        d = RecordDialog(self.root)
        if d.exec() == QtWidgets.QDialog.DialogCode.Accepted and d.path:
            self.use_recording(d.path)

    def use_recording(self, path):
        """A recording of your own voice (Record my voice) kept as a voice."""
        self.keep_voice(lambda: self.ctx.engine.check_voice(path=path, kind="recorded"), own=True)

    def design_voice(self):
        ok, why = self.design
        if not ok:
            QtWidgets.QMessageBox.information(self.root, TX.tr("Design a voice"), TX.tr("{why}.\n\nIt makes a new voice from a description, on this machine; set it up once, then try again.", why=why))
            return
        d = DesignDialog(self)
        d.exec()

    # Following the record monitor.

    def on_event(self, event):
        # The line followed is the record monitor's: the source monitor playing, or the
        # record playhead where it was, asks nothing (every move of either looked the line
        # up again, a second or more each with the shell not answering).
        if event.HasField("project"):
            self.looked = None
            self.follow.start()
        elif event.HasField("transport") and event.transport.monitor == 1:
            t = event.transport
            now = (t.sequence if t.session_open else 0, t.frame)
            if now != getattr(self, "looked", None) and not (t.session_open and t.motion_num != 0):
                self.looked = now
                self.follow.start()
        if event.HasField("project") and self.busy is None:
            QtCore.QTimer.singleShot(400, self.root, self.fill_voices)

    def close(self):
        self.poll.stop()
        self.follow.stop()
        self.player.stop()

class RecordDialog(QtWidgets.QDialog):
    """Record my voice: a short passage read aloud into the microphone."""

    def __init__(self, parent):
        super().__init__(parent)
        from PySide6 import QtMultimedia as M
        self.setWindowTitle(TX.tr("Record my voice"))
        self.path = ""
        lay = QtWidgets.QVBoxLayout(self)
        lab = QtWidgets.QLabel(TX.tr("Read this aloud, in the voice you want to narrate with, somewhere quiet. About 15 seconds."))
        lab.setWordWrap(True)
        lay.addWidget(lab)
        passage = QtWidgets.QLabel(TX.tr(PASSAGE))
        passage.setWordWrap(True)
        passage.setAutoFillBackground(True)  # set apart from the dialog, from the theme's palette
        passage.setBackgroundRole(QtGui.QPalette.ColorRole.AlternateBase)
        passage.setContentsMargins(10, 10, 10, 10)
        f = passage.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        passage.setFont(f)
        lay.addWidget(passage)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Microphone")))
        self.mics = QtWidgets.QComboBox()
        for dev in M.QMediaDevices.audioInputs():
            self.mics.addItem(dev.description(), dev)
        row.addWidget(self.mics, 1)
        lay.addLayout(row)
        self.time = QtWidgets.QLabel("")
        lay.addWidget(self.time)
        self.button = QtWidgets.QPushButton(TX.tr("Record"))
        self.button.clicked.connect(self.toggle)
        lay.addWidget(self.button)
        self.use = QtWidgets.QPushButton(TX.tr("Use it"))
        self.use.setEnabled(False)
        self.use.clicked.connect(self.accept)
        lay.addWidget(self.use)
        self.session = M.QMediaCaptureSession(self)
        self.input = M.QAudioInput(self)
        self.session.setAudioInput(self.input)
        self.recorder = M.QMediaRecorder(self)
        self.session.setRecorder(self.recorder)
        fmt = M.QMediaFormat()
        fmt.setFileFormat(M.QMediaFormat.FileFormat.Wave)
        fmt.setAudioCodec(M.QMediaFormat.AudioCodec.Wave)
        self.recorder.setMediaFormat(fmt)
        self.recorder.durationChanged.connect(lambda ms: self.time.setText(f"{ms / 1000:.1f} s"))
        # Wide enough to read the passage in a few lines, and as tall as its wrapped text
        # then needs: a dialog of wrapped labels otherwise opens too small to show them.
        self.setMinimumWidth(560)
        self.resize(560, max(lay.heightForWidth(560), lay.sizeHint().height()))

    def toggle(self):
        from PySide6 import QtMultimedia as M
        if self.recorder.recorderState() == M.QMediaRecorder.RecorderState.RecordingState:
            self.recorder.stop()
            self.button.setText(TX.tr("Record again"))
            self.path = self.recorder.actualLocation().toLocalFile()
            self.use.setEnabled(bool(self.path))
            return
        dev = self.mics.currentData()
        if dev is not None:
            self.input.setDevice(dev)
        out = os.path.join(tempfile.gettempdir(), f"editbrain-my-voice-{uuid.uuid4().hex[:8]}.wav")
        self.recorder.setOutputLocation(QtCore.QUrl.fromLocalFile(out))
        self.recorder.record()
        self.button.setText(TX.tr("Stop"))
        self.use.setEnabled(False)


class DesignDialog(QtWidgets.QDialog):
    """Design a voice: described, three versions made, one kept."""

    def __init__(self, panel):
        super().__init__(panel.root)
        self.panel = panel
        self.setWindowTitle(TX.tr("Design a voice"))
        self.resize(520, 420)
        self.versions = []
        self.busy = None
        lay = QtWidgets.QVBoxLayout(self)
        lab = QtWidgets.QLabel(TX.tr("Describe who is speaking: age, man or woman, how the voice sounds and how they speak. "
                               "A new voice is made from it, no one's recording behind it."))
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.description = QtWidgets.QPlainTextEdit(TX.tr("A woman in her forties with a warm, husky voice, unhurried"))
        self.description.setMaximumHeight(80)
        lay.addWidget(self.description)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Accent")))
        self.accent = QtWidgets.QComboBox()
        for key, label in (("english", TX.tr("English")), ("american", TX.tr("American")), ("australian", TX.tr("Australian")), ("", TX.tr("As described"))):
            self.accent.addItem(label, key)
        row.addWidget(self.accent, 1)
        lay.addLayout(row)
        self.make = QtWidgets.QPushButton("Make 3 versions")
        self.make.clicked.connect(self.go)
        lay.addWidget(self.make)
        self.list = QtWidgets.QListWidget()
        self.list.itemDoubleClicked.connect(lambda _it: self.play())
        lay.addWidget(self.list, 1)
        self.status = QtWidgets.QLabel(TX.tr("About a minute on this machine."))
        CT.dim(self.status)
        lay.addWidget(self.status)
        self.keep = QtWidgets.QPushButton(TX.tr("Keep this one"))
        self.keep.setEnabled(False)
        self.keep.clicked.connect(self.kept)
        lay.addWidget(self.keep)
        self.poll = QtCore.QTimer(self, interval=150)
        self.poll.timeout.connect(self.check)

    def go(self):
        if self.busy is not None:
            return
        desc, acc = self.description.toPlainText(), self.accent.currentData()
        try:
            self.busy = self.panel.ctx.engine.design_voice(desc, accent=acc, versions=3, seed=len(self.versions) + 1)
        except Exception as ex:  # noqa: BLE001
            self.status.setText(str(ex))
            return
        self.make.setEnabled(False)
        self.poll.start()

    def check(self):
        try:
            j = self.panel.ctx.engine.dialogue_jobs(self.busy)[0]
        except Exception as ex:  # noqa: BLE001
            j = {"state": "failed", "error": str(ex)}
        if j["state"] in ("queued", "running"):
            CT.working(self.status, self.panel.ctx.theme)
            self.status.setText((j.get("stage") or TX.tr("Starting")) + "…")
            return
        job, self.busy = self.busy, None
        self.poll.stop()
        CT.working(self.status, self.panel.ctx.theme, False)
        self.make.setEnabled(True)
        if j["state"] != "done":
            self.status.setText(j.get("error") or j["state"])
            return
        made = [dict(c, job=job, version=k + 1) for k, c in enumerate(j["result"]["versions"])]
        self.versions += made
        self.list.clear()
        for k, c in enumerate(self.versions):
            self.list.addItem(f"▶  Version {k + 1}    {c['seconds']:.0f} s")
        self.list.setCurrentRow(len(self.versions) - len(made))
        self.keep.setEnabled(True)
        self.status.setText(TX.tr("Double-click a version to hear it; Make 3 versions again for more."))

    def play(self):
        n = self.list.currentRow()
        if 0 <= n < len(self.versions):
            self.panel.player.play(self.versions[n]["path"])

    def kept(self):
        n = self.list.currentRow()
        if not (0 <= n < len(self.versions)):
            return
        c = self.versions[n]
        self.accept()
        p = self.panel
        got = p.ask_name(TX.tr("Keep the voice"), TX.tr("Designed voice"), about=TX.tr("{seconds} s of speech.", seconds=f"{c['seconds']:.1f}"), nobody=True)
        if got is None:
            p.said(TX.tr("The voice wasn't kept."))
            return
        p.keep_named(lambda: p.ctx.engine.keep_voice(got[0], job=c["job"], version=c["version"]), got[0])
