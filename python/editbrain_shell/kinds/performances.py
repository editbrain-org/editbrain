"""The Performances panel (performance search; the tool strip's Performances, Window ▸
Tools ▸ Performances, or right-click in the timeline ▸ Find performances): the words marked in
the cut, every take that says them, heard and chosen, cut in stacked on tracks of their
own above the cut (performances.py).

Mark in and out round the words in the record monitor's sequence, then Find. Look in this
setup, this scene (to start) or the whole project; close readings too, or only those said
as written. Each reading is a row, grouped by setup: click one to load it in the source
monitor marked round its words, double-click (or Space) to hear it; tick the ones to cut
in. Picture and sound, picture or sound; Cut N in, stacked: one undo step.
"""

import threading

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import characters as CH
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import performances as PF

SCOPE_PREF = "performances.scope"  # where it looks: setup, scene or project
CLOSE_PREF = "performances.close"  # close readings too
WHAT_PREF = "performances.what"  # both, picture or sound
CAMERA_PREF, SHOTS_PREF, WHO_PREF = PF.CAMERA_PREF, PF.SHOTS_PREF, PF.WHO_PREF  # the readings filters (performances.search)
LOOK_MS = 200  # how often a search running says how far the engine has got
HEAD_PREF = "performances.head"  # frames of handle before each reading's first word
TAIL_PREF = "performances.tail"  # and after its last
PRE_ROLL_PREF = "performances.pre_roll"  # seconds heard before a reading's words when it is auditioned
POST_ROLL_PREF = "performances.post_roll"  # and after them
ROLL = 2.0  # both, until set
ROLL_MOST = 30.0


class Found(QtCore.QObject):
    done = QtCore.Signal(object, object)  # (the marked words, the readings, or an error text)
    progress = QtCore.Signal(int, int)


@registry.panel("performances", "Performances")
class Performances(registry.Panel):
    """Every take saying the words marked in the cut, heard, chosen and cut in stacked."""

    keys = {"space": "performances.hear", "return": "performances.cut_in", "enter": "performances.cut_in"}

    def build(self):
        e = self.ctx.engine
        try:
            prefs = e.preferences("performances.")
        except Exception:  # noqa: BLE001  (no engine: checked on its own)
            prefs = {}
        self.scope = prefs.get(SCOPE_PREF, "scene")
        self.close_too = prefs.get(CLOSE_PREF, True)
        self.what = prefs.get(WHAT_PREF, "both")
        self.camera = prefs.get(CAMERA_PREF, "both")
        self.shots = [s for s in prefs.get(SHOTS_PREF) or [] if s in CH.SHOT_NAMES]
        self.who = prefs.get(WHO_PREF) or ""
        self.head = int(prefs.get(HEAD_PREF, PF.HANDLES[0]))
        self.tail = int(prefs.get(TAIL_PREF, PF.HANDLES[1]))
        self.pre_roll = float(prefs.get(PRE_ROLL_PREF, ROLL))
        self.post_roll = float(prefs.get(POST_ROLL_PREF, ROLL))
        self.got = None  # the marked words (performances.marked)
        self.found = []  # the readings
        self.unread = (0, 0)  # those the filters couldn't judge, and how many of them for want of knowing who speaks
        self.busy = False
        self.events = Found()
        self.look_timer = QtCore.QTimer(self.events)
        self.look_timer.setInterval(LOOK_MS)
        self.look_timer.timeout.connect(self.look)
        self.events.done.connect(self.found_them)
        self.events.progress.connect(self.reading)
        th = self.ctx.theme
        sp = int(th.size("space_3"))
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(sp, sp, sp, sp)
        lay.setSpacing(sp)
        self.banner_slot = QtWidgets.QVBoxLayout()
        lay.addLayout(self.banner_slot)
        self.banner = None

        head = QtWidgets.QHBoxLayout()
        head.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Between the marks")), th), 1)
        self.find_button = CT.Button(self.ctx, TX.tr("Find"), command="performances.find")
        head.addWidget(self.find_button)
        lay.addLayout(head)
        self.words = QtWidgets.QLabel(TX.tr("Mark in and out round the words in the cut, then Find."))
        self.words.setWordWrap(True)
        self.words.setMinimumWidth(1)
        f = self.words.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        self.words.setFont(f)
        lay.addWidget(self.words)
        self.where = CT.dim(QtWidgets.QLabel(""))
        self.where.setWordWrap(True)
        self.where.setMinimumWidth(1)
        lay.addWidget(self.where)

        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Look in")), th))
        self.scope_slot = QtWidgets.QHBoxLayout()
        lay.addLayout(self.scope_slot)
        self.scope_seg = None
        self.make_scopes("", "")
        self.close_toggle = CT.Toggle(self.ctx, TX.tr("Close readings too"), self.close_too, self.set_close)
        self.camera_seg = CT.Segmented(self.ctx, [("both", TX.tr("Both")), ("on", TX.tr("On camera")), ("off", TX.tr("Off camera"))], self.camera, self.set_camera)
        self.camera_seg.setToolTip(TX.tr(PF.CAMERA_TIP))
        lay.addWidget(self.camera_seg, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        # The Characters panel's filters, here too (docs/characters-spec.md): the shot the
        # reading is said in, and who is in it.
        shot_row = QtWidgets.QHBoxLayout()
        shot_row.setSpacing(sp)
        self.shot_seg = CT.Segmented(self.ctx, [(k, TX.tr(CH.SHOT_SHORT[k])) for k in CH.SIZE_KEYS + ["two"]], self.shots, self.set_shots, multi=True)
        self.shot_seg.setToolTip(TX.tr("Only readings said in these kinds of shot (none chosen: any): extreme close-up, close-up, medium close-up, medium, wide, "
                                 "two-shot; a size and 2-shot together, a two-shot of that size. From the faces found (the Characters panel)"))
        shot_row.addWidget(self.shot_seg)
        shot_row.addStretch(1)
        lay.addLayout(shot_row)
        # Who is in the shot, on a row of its own: beside the six shot sizes the two held
        # the panel wider than 400 px where the interface's font runs a little wide.
        who_row = QtWidgets.QHBoxLayout()
        who_row.setSpacing(sp)
        who_row.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("In the shot"))))
        self.who_box = QtWidgets.QComboBox()
        self.who_box.setToolTip(TX.tr("Only readings with this character in the shot"))
        self.who_box.activated.connect(lambda i: self.set_who(self.who_box.itemData(i)))
        who_row.addWidget(self.who_box)
        who_row.addStretch(1)
        lay.addLayout(who_row)
        self.fill_who()
        self.close_toggle.setToolTip(TX.tr("Takes that say the words a little differently too: a word changed, added or left out "
                                     "(six in ten of them at least, in order)"))
        lay.addWidget(self.close_toggle)

        self.count = CT.dim(QtWidgets.QLabel(""))
        self.count.setWordWrap(True)
        self.count.setMinimumWidth(1)
        lay.addWidget(self.count)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels([TX.tr("Take"), TX.tr("Reading"), TX.tr("Length")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.list.header().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.list.setMinimumWidth(1)
        self.list.itemClicked.connect(lambda it, _c: self.load(it))
        self.list.itemDoubleClicked.connect(lambda it, _c: self.hear(it))
        self.list.itemChanged.connect(lambda _it, c: c == 0 and self.chosen_changed())
        self.list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.row_menu)
        H.tag(self.list, "panel/performances")
        lay.addWidget(self.list, 1)

        self.what_seg = CT.Segmented(self.ctx, [("both", TX.tr("Picture and sound")), ("picture", TX.tr("Picture")), ("sound", TX.tr("Sound"))], self.what, self.set_what)
        lay.addWidget(self.what_seg, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        hand = QtWidgets.QHBoxLayout()
        hand.setSpacing(sp)
        hand.addWidget(QtWidgets.QLabel(TX.tr("Handles")))
        self.head_field = CT.NumberField(self.ctx, self.head, 0, 240, 0, "fr", on_change=lambda v, final: final and self.set_handles(head=v), width=64)
        self.head_field.setToolTip(TX.tr("Frames before each take's first word"))
        self.tail_field = CT.NumberField(self.ctx, self.tail, 0, 240, 0, "fr", on_change=lambda v, final: final and self.set_handles(tail=v), width=64)
        self.tail_field.setToolTip(TX.tr("Frames after each take's last word"))
        hand.addWidget(CT.dim(QtWidgets.QLabel(TX.trc("handle", "head"))))
        hand.addWidget(self.head_field)
        hand.addWidget(CT.dim(QtWidgets.QLabel(TX.trc("handle", "tail"))))
        hand.addWidget(self.tail_field)
        hand.addStretch(1)
        lay.addLayout(hand)
        roll = QtWidgets.QHBoxLayout()
        roll.setSpacing(sp)
        roll.addWidget(QtWidgets.QLabel(TX.tr("Hear")))
        self.pre_field = CT.NumberField(self.ctx, self.pre_roll, 0, ROLL_MOST, 1, "s", on_change=lambda v, final: final and self.set_rolls(pre=v), width=64)
        self.pre_field.setToolTip(TX.tr("Seconds of the take played before a reading's words when it is heard"))
        self.post_field = CT.NumberField(self.ctx, self.post_roll, 0, ROLL_MOST, 1, "s", on_change=lambda v, final: final and self.set_rolls(post=v), width=64)
        self.post_field.setToolTip(TX.tr("Seconds of the take played after a reading's words when it is heard"))
        roll.addWidget(CT.dim(QtWidgets.QLabel(TX.trc("roll", "before"))))
        roll.addWidget(self.pre_field)
        roll.addWidget(CT.dim(QtWidgets.QLabel(TX.trc("roll", "after"))))
        roll.addWidget(self.post_field)
        roll.addStretch(1)
        lay.addLayout(roll)
        foot = QtWidgets.QHBoxLayout()
        self.hear_button = CT.Button(self.ctx, TX.tr("Hear"), command="performances.hear")
        foot.addWidget(self.hear_button)
        foot.addStretch(1)
        self.cut_button = CT.Button(self.ctx, TX.tr("Cut in, stacked"), kind="primary", command="performances.cut_in")
        foot.addWidget(self.cut_button)
        lay.addLayout(foot)
        note = CT.dim(QtWidgets.QLabel(TX.tr("At the in mark, each on tracks of its own above the cut, the best lowest, lined up with the cut by its "
                                       "sound, its handles either side. One undo step.")))
        note.setWordWrap(True)
        note.setMinimumWidth(1)
        lay.addWidget(note)
        self.chosen_changed()
        return root

    # Saying things.

    def say(self, text, tone="warn"):
        if self.banner is not None:
            self.banner.hide()  # where it is: out of its parent it would be a window of its own
            self.banner.deleteLater()
            self.banner = None
        if text:
            self.banner = CT.Banner(self.ctx, "", text, tone, closable=True, on_close=lambda: self.say(""))
            self.banner_slot.addWidget(self.banner)

    def make_scopes(self, scene, setup):
        if self.scope_seg is not None:
            self.scope_seg.setParent(None)
            self.scope_seg.deleteLater()
        items = [(s, PF.scope_short(s, scene or "…", setup or "…")) for s in PF.SCOPES]
        self.scope_seg = CT.Segmented(self.ctx, items, self.scope, self.set_scope)
        for s, b in self.scope_seg.buttons.items():
            b.setToolTip(TX.tr("Look in: {where}", where=PF.scope_label(s, scene or "…", setup or "…").lower()))
        # The slot emptied first: each search made the buttons again and added another
        # stretch before them, so they walked across the panel a step a click.
        while self.scope_slot.count():
            self.scope_slot.takeAt(0)
        self.scope_slot.addWidget(self.scope_seg)
        self.scope_slot.addStretch(1)

    # Settings.

    def set_scope(self, s):
        self.scope = s
        self.ctx.engine.set_preference(SCOPE_PREF, s)
        if self.got is not None:
            self.find(again=True)

    def set_close(self, on):
        self.close_too = bool(on)
        self.ctx.engine.set_preference(CLOSE_PREF, self.close_too)
        if self.got is not None:
            self.find(again=True)

    def set_camera(self, c):
        self.camera = c
        self.ctx.engine.set_preference(CAMERA_PREF, c)
        if self.got is not None:
            self.find(again=True, quietly=True)

    def set_shots(self, v):
        self.shots = list(v or [])
        self.ctx.engine.set_preference(SHOTS_PREF, self.shots)
        if self.got is not None:
            self.find(again=True, quietly=True)

    def set_who(self, name):
        self.who = name or ""
        self.ctx.engine.set_preference(WHO_PREF, self.who)
        if self.got is not None:
            self.find(again=True, quietly=True)

    def fill_who(self):
        """The characters to choose from, the one chosen kept if they are still there."""
        try:
            names = [p["name"] for p in CH.characters(self.ctx.engine)]
        except Exception:  # noqa: BLE001  (no project)
            names = []
        self.who_box.blockSignals(True)
        self.who_box.clear()
        self.who_box.addItem(TX.tr("Anyone"), "")
        for n in names:
            self.who_box.addItem(n, n)
        self.who_box.setCurrentIndex(max(0, self.who_box.findData(self.who)))
        self.who_box.blockSignals(False)

    def set_what(self, w):
        self.what = w
        self.ctx.engine.set_preference(WHAT_PREF, w)

    def set_handles(self, head=None, tail=None):
        """Frames of handle before each take's first word and after its last, kept."""
        if head is not None:
            self.head = int(head)
            self.ctx.engine.set_preference(HEAD_PREF, self.head)
        if tail is not None:
            self.tail = int(tail)
            self.ctx.engine.set_preference(TAIL_PREF, self.tail)

    def set_rolls(self, pre=None, post=None):
        """Seconds of pre-roll and post-roll round a reading when it is heard, kept. They
        change what plays, never what is cut in (that is the handles')."""
        if pre is not None:
            self.pre_roll = min(max(float(pre), 0.0), ROLL_MOST)
            self.ctx.engine.set_preference(PRE_ROLL_PREF, self.pre_roll)
        if post is not None:
            self.post_roll = min(max(float(post), 0.0), ROLL_MOST)
            self.ctx.engine.set_preference(POST_ROLL_PREF, self.post_roll)

    # Finding.

    @registry.panel_action("performances.find", "Find performances of the words between the marks")
    def find(self, again=False, quietly=False):
        """Every take saying the words between the record monitor's marks, in the setup,
        the scene or the whole project as Look in says; on a thread, the list filled as it
        ends."""
        if self.busy and not again:
            return False
        # A search running is let go of: asking again (Look in, Close readings or a
        # filter changed) starts over at once, and the one before is not listened to.
        self.search_n = getattr(self, "search_n", 0) + 1
        rec = self.ctx.monitors.get("record")
        seq = getattr(rec, "sequence", 0) if rec is not None else 0
        if not seq:
            self.say(TX.tr("Load a sequence in the record monitor, and mark in and out round the words"))
            return False
        e = self.ctx.engine
        try:
            got = self.got if again and self.got and self.got["sequence"] == seq else PF.marked(e, seq)
        except ValueError as ex:
            self.say(str(ex))
            return False
        self.say("")
        self.got = got
        self.make_scopes(got["scene"], got["setup"])
        self.words.setText(f"“{got['text']}”")
        tc_in = rec.timecode(got["in"] // rec.frame_flicks()) if hasattr(rec, "timecode") else ""
        tc_out = rec.timecode(got["out"] // rec.frame_flicks()) if hasattr(rec, "timecode") else ""
        self.where.setText(" · ".join(x for x in (got["speaker"], f"from {got['name']}", f"{tc_in} to {tc_out}" if tc_in else "") if x))
        self.busy = True
        if not quietly:  # a filter changed: the list stays as it is until the engine has answered
            self.list.clear()
            CT.working(self.count, self.ctx.theme)
            self.count.setText(TX.tr("Reading the takes…"))
        self.look_timer.start()
        scope, close, mine = self.scope, self.close_too, self.search_n
        camera, shots, who = self.camera, list(self.shots), self.who

        def work():
            w = None
            try:
                w = CH.aside(e)
                found = PF.search(w, got, scope, close, camera, shots, who)
            except Exception as ex:  # noqa: BLE001
                found = str(ex)
            finally:
                if w is not None:
                    try:
                        w.close()
                    except Exception:  # noqa: BLE001
                        pass
            if self.search_n == mine:
                try:
                    self.events.done.emit(got, found)
                except RuntimeError:  # the panel closed while it looked: nobody to tell
                    pass

        threading.Thread(target=work, daemon=True, name="performance search").start()
        return True

    def look(self):
        """How far the engine has got reading the takes, while a search runs."""
        got = getattr(self.ctx._shell, "looking", None)
        if not self.busy or getattr(self, "closed", False):
            self.look_timer.stop()
        elif got and got[0] == "readings" and got[2]:
            self.events.progress.emit(got[1], got[2])

    def reading(self, k, n):
        if self.busy and not getattr(self, "closed", False) and not self.list.topLevelItemCount():
            self.count.setText(TX.tr("Reading the takes… {k} of {n}", k=k, n=n))

    def found_them(self, got, found):
        self.busy = False
        self.look_timer.stop()
        if getattr(self, "closed", False):
            return
        CT.working(self.count, self.ctx.theme, False)
        if isinstance(found, str):
            self.say(f"Couldn't search: {found}")
            self.count.setText("")
            return
        self.found, self.unread = found
        self.fill()

    def fill(self):
        th = self.ctx.theme
        self.list.blockSignals(True)
        self.list.clear()
        e = self.ctx.engine
        self.fill_who()
        by, unread = PF.by_setup(self.found), self.unread
        rate = self.rate()
        for setup in sorted(by, key=lambda s: min(k for k, _ in by[s])):
            head = QtWidgets.QTreeWidgetItem([setup, "", ""])
            head.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            hf = head.font(0)
            hf.setBold(True)
            head.setFont(0, hf)
            head.setForeground(0, th.color("text_dim"))
            self.list.addTopLevelItem(head)
            for k, rd in by[setup]:
                name = rd["name"] + (f" · {rd['n']}" if rd["n"] > 1 else "")
                reading = TX.tr("as written") if rd["status"] == PF.AS_WRITTEN else f"“{rd['said']}”"
                where = PF.camera_words(rd)
                if where:
                    reading = where + (f" ({', '.join(rd['people'])})" if rd.get("camera") and rd["people"] else "") + " · " + reading
                secs = (rd["end"] - rd["start"]) / PF.F
                it = QtWidgets.QTreeWidgetItem([name, reading, f"{secs:.1f} s"])
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, k)
                it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
                if rd["status"] != PF.AS_WRITTEN:
                    it.setForeground(1, th.color("warn"))
                it.setToolTip(1, f"{rd['said']}\n" + TX.tr("{exact} of {total} words as marked", exact=rd["exact"], total=len(self.got["tokens"]))
                                 + (", " + TX.tr("{n} more said", n=rd["extra"]) if rd["extra"] else "") + (f" · {rate}" if rate else ""))
                self.list.addTopLevelItem(it)
        self.list.blockSignals(False)
        n = sum(len(v) for v in by.values())
        hidden = PF.left_out_words(self.found, unread) + PF.unread_words(unread)
        if n:
            takes = len({r["clip"] for k_, r in (x for v in by.values() for x in v)})
            found = (TX.trn("{n} reading found in {takes} takes", "{n} readings found in {takes} takes", n, takes=takes)
                     + " · " + TX.tr("click to load, double-click or Space to hear, tick to cut in"))
        else:
            found = TX.tr("0 readings found") + ("" if hidden else " · " + TX.tr("try the whole scene or project, or close readings too"))
        self.count.setText(found + hidden)
        self.chosen_changed()

    def rate(self):
        return ""

    # Choosing, hearing.

    def rows(self):
        out = []
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            k = it.data(0, QtCore.Qt.ItemDataRole.UserRole)
            if k is not None:
                out.append((it, self.found[k]))
        return out

    def chosen(self):
        return [rd for it, rd in self.rows() if it.checkState(0) == QtCore.Qt.CheckState.Checked]

    def chosen_changed(self):
        n = len(self.chosen())
        self.cut_button.setText(TX.tr("Cut {n} in, stacked", n=n) if n else TX.tr("Cut in, stacked"))
        self.cut_button.setEnabled(bool(n))
        self.hear_button.setEnabled(bool(self.list.currentItem() and self.list.currentItem().data(0, QtCore.Qt.ItemDataRole.UserRole) is not None))

    def reading_of(self, it):
        k = it.data(0, QtCore.Qt.ItemDataRole.UserRole) if it is not None else None
        return self.found[k] if k is not None else None

    def load(self, it, play=False):
        """A reading in the source monitor, marked round its words, parked at the in; with
        `play`, heard once with its pre-roll and post-roll."""
        rd = self.reading_of(it)
        self.chosen_changed()
        if rd is None:
            return
        from editbrain_shell import words as W
        e = self.ctx.engine
        try:
            e.set_monitor("source")
            # Opened at the reading's in: opened at its first frame and then moved, the
            # take's slate showed for a moment before the words played.
            i, o = W.bounds(e, {"clip": rd["clip"]}, rd["first"], rd["last"])
            e.play_clip(rd["clip"], start_at=max(int(i), 0))
            e.set_marks(rd["clip"], i, o)
            info = e.clips([rd["clip"]])[0]
            r = info.get("rate") or [24, 1]
            first, after = i * r[0] // (PF.F * r[1]), -(-o * r[0] // (PF.F * r[1]))
            if play:
                # Heard with its pre-roll and post-roll: from that long before the words
                # to that long after them, once, the marks still round the words.
                fps = r[0] / r[1]
                e.play_once(max(first - round(self.pre_roll * fps), 0), max(after, first + 1) + round(self.post_roll * fps))
            else:
                e.seek_frame(first)
        except Exception as ex:  # noqa: BLE001
            self.say(f"Couldn't load {rd['name']}: {ex}")

    @registry.panel_action("performances.hear", "Hear the reading chosen in Performances")
    def hear(self, it=None):
        """The reading chosen in the list played in the source monitor, marked round its words."""
        it = it if isinstance(it, QtWidgets.QTreeWidgetItem) else self.list.currentItem()
        if self.reading_of(it) is None:
            self.ctx.tip(TX.tr("Choose a reading in the list first"), self.list)
            return False
        self.load(it, play=True)
        return True

    @registry.panel_action("performances.cut_in", "Cut the ticked performances in, stacked")
    def cut_in(self):
        """The ticked readings cut into the record monitor's sequence on tracks of their own
        above the cut, the best lowest, each lined up with the words marked by its sound
        (else its first word): picture and sound, picture or sound as chosen. One undo step."""
        chosen = self.chosen()
        if not chosen or self.got is None:
            self.ctx.tip(TX.tr("Tick the takes to cut in"), self.list)
            return False
        chosen.sort(key=lambda r: (-r["score"], r["name"], r["n"]))
        try:
            placed = PF.cut_in(self.ctx.engine, self.got["sequence"], self.got, chosen, self.what, head=self.head, tail=self.tail)
        except Exception as ex:  # noqa: BLE001
            self.say(TX.tr("Couldn't cut them in: {problem}", problem=ex))
            return False
        self.say("")
        by_words = [x["name"] for x in placed if x.get("by") == "words"]
        how = (TX.tr("lined up by their waveforms") if not by_words else
               TX.trn("{names} by its words alone (no clear match in the sound)", "{names} by their words alone (no clear match in the sound)", len(by_words), names=", ".join(by_words)))
        self.ctx.say(TX.trn("Cut {n} performance in, stacked over the cut", "Cut {n} performances in, stacked over the cut", len(placed)) + " · " + how)
        return placed

    # Its menu: ⋯, and a right-click anywhere in it.

    def more_menu(self, at):
        self.menu(at)
        return True

    def row_menu(self, pos):
        it = self.list.itemAt(pos)
        if it is not None and self.reading_of(it) is not None:
            self.list.setCurrentItem(it)
        self.menu(self.list.viewport().mapToGlobal(pos))

    def menu(self, at):
        it = self.list.currentItem()
        rd = self.reading_of(it) if it is not None else None
        n = len(self.chosen())
        m = M.Menu(self.ctx, "performances.panel", rd["name"] if rd else TX.tr("Performances"), help="panel/performances", parent=self.list, own=True)
        m.command("performances.find")
        m.command("performances.hear", why=None if rd else TX.tr("choose a reading first"))
        if rd is not None and it.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable:
            ticked = it.checkState(0) == QtCore.Qt.CheckState.Checked
            m.do(TX.tr("Untick it") if ticked else TX.tr("Tick it to cut in"),
                 lambda: it.setCheckState(0, QtCore.Qt.CheckState.Unchecked if ticked else QtCore.Qt.CheckState.Checked))
        m.command("performances.cut_in", TX.tr("Cut {n} in, stacked", n=n) if n else None, why=None if n else TX.tr("tick the takes to cut in"))
        m.sep()
        scene, setup = (self.got["scene"], self.got["setup"]) if self.got else ("", "")
        m.choice(TX.tr("Look in"), [(s, PF.scope_label(s, scene or "…", setup or "…")) for s in PF.SCOPES], self.scope, self.set_scope)
        m.do(TX.tr("Close readings too"), lambda: self.close_toggle.setChecked(not self.close_too), checked=self.close_too)
        m.choice(TX.tr("Faces"), [("both", TX.tr("Both")), ("on", TX.tr("On camera")), ("off", TX.tr("Off camera"))], self.camera,
                 lambda v: (self.camera_seg.set_value(v), self.set_camera(v)))
        m.choice(TX.tr("Cut in"), [("both", TX.tr("Picture and sound")), ("picture", TX.tr("Picture")), ("sound", TX.tr("Sound"))], self.what,
                 lambda v: (self.what_seg.set_value(v), self.set_what(v)))
        m.exec(at)

    def close(self):  # noqa: D401  (the panel going, closed or reloaded)
        # A search still running is not listened to: its answer would be written to this
        # panel's labels after a reload had deleted them.
        self.closed = True
        self.look_timer.stop()
        self.search_n = getattr(self, "search_n", 0) + 1


registry.menu_entry("timeline.clip", "performances.find_marked", TX.tr_later("Find performances of the marked words"))
registry.menu_entry("timeline.lane", "performances.find_marked", TX.tr_later("Find performances of the marked words"))
