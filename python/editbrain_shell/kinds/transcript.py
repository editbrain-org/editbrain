"""The Transcript panel: what is said in what the active monitor shows, as text, where
words are found, marked and gathered into the edit list, and (with Fix words on) where
the transcript is fixed. With the source monitor active: its clip's words (its sound
track's transcript); with the record monitor: its sequence's, in cut order, from its
first sound track with transcribed clips, each clip's words under its name. A line at
the top says which.

The word the monitor plays is underlined as it plays. A click chooses a word; Shift+click
or a drag chooses up to it, Ctrl+click adds or drops one, the arrow keys move (with
Shift, choosing). Only a double-click moves the monitor: to where the word's sound
begins. Mark in/out marks the monitor round the chosen words (each end in the pause
beside them, padded, so no word is clipped); Add to edit list puts them in the Edit list
panel. The search box finds words (Ctrl+F; Enter or F3 the next); with Every clip on, it
finds them in every clip of the project too, from this machine's word index, listed
above the words: choosing one loads its clip in the source monitor marked round them,
the words chosen. Cadence shows the
pauses by the space between words; Follow on, as a clip loads, chooses the first of the
words after the edit list's last row, ready to add the next line.

Fix words turns fixing on: Delete or Backspace takes the chosen words out (struck
through: noise, or words never said), F2 or Enter types over the word (Enter keeps it,
Esc does not), Bring back puts them back as whisper heard them, and Find suspect words
points out the words likely not speech and chooses them, so Delete takes them all out;
Keep says one is speech after all. Ctrl+Z and Ctrl+Shift+Z undo and redo these fixes,
which the engine makes and keeps in the take's transcript (words.py).

Where the transcriber found who speaks, each change of speaker starts a line with the
speaker's name in its own color. Speakers come as Speaker 1, Speaker 2… per clip;
double-click a name (or Rename speaker… on a word's right-click) to name them, kept in
the take's transcript. The speaker list beside the search box shows one speaker's lines:
the others' words dimmed, and the search (here and in every clip) finding only that
speaker's words. Spoken by… says who speaks the chosen words, where the transcriber got
it wrong. Find speakers (the Project media tab) finds them for transcripts made before."""

import bisect

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import transcripts as TS
from editbrain_shell import buttons as B
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import words as W
from editbrain_shell.wordview import Words
from editbrain_shell.overflow import FlowLayout

ROLE = {"record": 1, "source": 2}
class SearchBox(QtWidgets.QLineEdit):
    """The words to find: Enter or F3 the next match, Shift the one before; Esc empties it
    and gives the words back the keys."""

    def __init__(self, panel):
        super().__init__()
        self.p = panel
        self.setPlaceholderText(TX.tr("Find words (Ctrl+F)"))
        self.setClearButtonEnabled(True)

    def keyPressEvent(self, e):
        K = QtCore.Qt.Key
        back = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        if e.key() in (K.Key_Return, K.Key_Enter, K.Key_F3):
            self.p.find_step(-1 if back else 1)
            return
        if e.key() == K.Key_Escape:
            self.clear()
            self.p.view.setFocus()
            return
        super().keyPressEvent(e)


@registry.panel("transcript", "Transcript")
class Transcript(registry.Panel):

    # Delete is one thing, the key and the button (docs/design-guide.md): while fixing words
    # it takes them out of the transcript, else it deletes them from the sequence.
    keys = {"delete": "transcript.delete", "backspace": "transcript.delete", "f2": "transcript.correct", "enter": "transcript.correct",
            "return": "transcript.correct", "ctrl+z": "transcript.undo", "ctrl+shift+z": "transcript.redo", "ctrl+r": "transcript.redo",
            "ctrl+a": "transcript.choose_all", "ctrl+e": "transcript.fixing", "ctrl+f": "transcript.find", "f3": "transcript.find_next",
            "shift+f3": "transcript.find_previous"}

    def build(self):
        self.role, self.shown = None, None  # the monitor followed, and (sequence, clip) it shows
        self.rows, self.trs, self.starts = [], {}, []
        self.chosen, self.anchor, self.cursor, self.playing = set(), None, None, None
        self.chosen_pauses = set()  # rows whose pause before them is chosen (Select all pauses)
        self.names, self.empty_text, self.typing = {}, "", None
        self.found, self.matches, self.match = set(), [], None  # rows of every match; the matches; the one on
        self.followed = None  # what the panel showed when it last looked for the edit list's next lines
        self.read_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.read_timer.timeout.connect(self.read)
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)
        self.what = QtWidgets.QLabel()
        lay.addWidget(self.what)
        top = FlowLayout()  # wraps when the panel is narrow
        self.fix_button = QtWidgets.QPushButton(TX.tr("Fix words"))
        self.fix_button.setCheckable(True)
        self.fix_button.setChecked(bool(self.ctx.args.get("fixing")))
        self.fix_button.setToolTip(TX.tr("Fixing the transcript: take words out, type over them, bring them back (Ctrl+E)"))
        # The command turns it over: the click's own toggle is taken back first.
        self.fix_button.clicked.connect(lambda on: (self.fix_button.setChecked(not on), self.ctx.run("transcript.fixing")))
        H.tag(self.fix_button, "transcript.fixing")
        top.addWidget(self.fix_button)
        self.fix_buttons = []
        for text, name, fixing in ((TX.tr("Mark in/out"), "transcript.mark", False), (TX.tr("Add to edit list"), "editlist.add", False),
                                    (TX.tr("Find suspect words"), "transcript.find_suspects", True), (TX.tr("Keep as is"), "transcript.keep", True),
                                    (TX.tr("Bring back"), "transcript.restore", True)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(registry_title(name))
            b.clicked.connect(lambda _=False, n=name: self.ctx.run(n))
            H.tag(b, name)
            top.addWidget(b)
            if fixing:
                self.fix_buttons.append(b)
        top.addStretch(1)
        lay.addLayout(top)
        # Editing from here: marks put round the words as they are chosen (Auto mark), and
        # the edit buttons, so a line can go into the sequence without the edit list.
        edits = FlowLayout()
        self.auto_mark_box = H.tag(CT.Toggle(self.ctx, TX.tr("Auto mark")), "transcript.auto_mark")  # a switch: at once
        self.auto_mark_box.setChecked(W.toggle_on(self.ctx.engine, W.AUTO_MARK))
        self.auto_mark_box.setToolTip(TX.tr("Choosing words marks in and out round them at once, in the clip or sequence they are in"))
        self.auto_mark_box.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.auto_mark_box.clicked.connect(lambda on: (self.auto_mark_box.setChecked(not on), self.ctx.run("transcript.auto_mark")))
        edits.addWidget(self.auto_mark_box)
        self.edit_buttons = {}
        for text, name in ((TX.tr("Insert"), "transcript.insert"), (TX.tr("Overwrite"), "transcript.overwrite"), (TX.tr("Lift"), "transcript.lift"),
                           (TX.tr("Delete"), "transcript.delete"), (TX.tr("Clear marks"), "transcript.clear_marks"), (TX.tr("Select all pauses"), "transcript.select_pauses")):
            b = H.tag(QtWidgets.QPushButton(text), name)
            b.setToolTip(registry_title(name))
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=name: self.ctx.run(n))
            edits.addWidget(b)
            self.edit_buttons[name] = b
        edits.addStretch(1)
        lay.addLayout(edits)
        find = FlowLayout()
        self.search = H.tag(SearchBox(self), "transcript.find")
        self.search.textChanged.connect(lambda _: self.find_again())
        find.addWidget(self.search, 1)
        self.count = QtWidgets.QLabel()
        self.count.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)  # dim, from the theme
        find.addWidget(self.count)
        self.toggles = {}
        for text, name, key, default, tip in (
                (TX.tr("Every clip"), "transcript.every_clip", W.EVERY_CLIP, False, TX.tr("Find the words in every clip of the project too, listed above the words: choose one to load it, marked round them")),
                (TX.tr("Cadence"), "transcript.cadence", W.CADENCE, True, TX.tr("Show the pauses: the space between words grows with each, and one of 0.4 s or more shows its length")),
                (TX.tr("Follow on"), "transcript.follow_on", W.FOLLOW_ON, True, TX.tr("A clip loaded is searched for the lines that come after the edit list's last row, and the first word found is chosen"))):
            b = H.tag(QtWidgets.QPushButton(text), name)
            b.setCheckable(True)
            b.setChecked(W.toggle_on(self.ctx.engine, key))
            b.setToolTip(tip)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            # The command turns it over: the click's own toggle is taken back first.
            b.clicked.connect(lambda on, b=b, n=name: (b.setChecked(not on), self.ctx.run(n)))
            find.addWidget(b)
            self.toggles[key] = b
        # One speaker's lines: the others dimmed, and the search finding only theirs.
        self.speaker_box = H.tag(QtWidgets.QComboBox(), "transcript.only_speaker")
        self.speaker_box.setToolTip(TX.tr("Show one speaker's lines: the others' words dimmed, and the search finding only that speaker's words"))
        self.speaker_box.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.speaker_box.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.speaker_box.addItem(TX.tr("Every speaker"), None)
        self.speaker_box.setVisible(False)
        self.speaker_box.activated.connect(lambda _: self.ctx.run("transcript.only_speaker", name=self.speaker_box.currentData() or ""))
        find.addWidget(self.speaker_box)
        self.only_speaker = None  # a name: only that speaker's lines shown
        lay.addLayout(find)
        # Every clip's runs of the words, above the words shown.
        self.hits = QtWidgets.QListWidget()
        self.hits.setVisible(False)
        self.hits.setMaximumHeight(160)
        self.hits.itemActivated.connect(lambda it: self.open_hit(it.data(QtCore.Qt.ItemDataRole.UserRole)))
        self.hits.itemClicked.connect(lambda it: self.open_hit(it.data(QtCore.Qt.ItemDataRole.UserRole)))
        H.tag(self.hits, "transcript.every_clip")
        lay.addWidget(self.hits)
        self.found_all = []
        self.hit = None
        self.searched_all = None  # the words last searched for in every clip
        self.pending_choose = None
        self.all_timer = QtCore.QTimer(root)
        self.all_timer.setSingleShot(True)
        self.all_timer.setInterval(150)  # typing: searched once it pauses
        self.all_timer.timeout.connect(self.search_all)
        self.view = Words(self)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.view)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        self.said = QtWidgets.QLabel()
        CT.dim(self.said)
        lay.addWidget(self.said)
        H.tag(root, "panel/transcript")
        self.show_fixing()
        W.LISTENERS.append(self.fixed)
        root.destroyed.connect(lambda *_: self.fixed in W.LISTENERS and W.LISTENERS.remove(self.fixed))
        self.read()
        return root

    @property
    def cadence(self):
        return self.toggles[W.CADENCE].isChecked()

    # What it shows.

    def on_event(self, event):
        if event.HasField("project"):
            self.read_timer.start()
        elif event.HasField("status"):
            active = next(({1: "record", 2: "source"}.get(m.monitor) for m in event.status.monitors if m.active), None)
            if active and active != self.role:
                self.role = active
                self.read_timer.start()
            self.show_edits()
        elif event.HasField("transport") and event.transport.monitor == ROLE.get(self.role):
            st = self.ctx.monitors[self.role]
            if self.showing(st) != self.shown:
                self.read_timer.start()
            else:
                self.follow(st)

    @staticmethod
    def showing(st):
        return (st.sequence, 0) if st.sequence else (0, st.target)

    def read(self):
        """Read the words of what the active monitor shows again."""
        if self.typing is not None:
            return
        if self.role is None:
            self.role = B.STATES.active if B.STATES.active in ROLE else "record"
        st = self.ctx.monitors[self.role]
        self.shown = self.showing(st)
        seq, clip = self.shown
        e = self.ctx.engine
        rows, title, track = [], "", None
        try:
            if seq:
                tl = e.timeline(seq)
                track, rows = W.of_sequence(e, tl)
                items = {it["id"]: it for t in tl["tracks"] for it in t["items"]}
                clips = sorted({(items[r["item"]].get("source") or {}).get("Clip", {}).get("clip", 0) for r in rows} - {0})
                names = {o["id"]: o["props"].get("editbrain.name", "") for o in e.objects(ids=clips)} if clips else {}
                self.names = {i: (names.get((it.get("source") or {}).get("Clip", {}).get("clip"), ""), it["start"]) for i, it in items.items()}
                title = next(((q.get("props") or {}).get("editbrain.name") or q["name"] for q in e.project(sequences=[seq]).get("sequences") or []), "")
            elif clip:
                got = W.of_clip(e, clip)
                rows = got[2] if got else []
                objs = e.objects(ids=[clip])
                title = objs[0]["props"].get("editbrain.name", "") if objs else ""
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))
        keep = {(self.rows[n]["media"], self.rows[n]["index"]) for n in self.chosen if n < len(self.rows)}
        self.rows = rows
        self.trs = TS.many(e, {r["media"] for r in rows})
        self.starts = [r["start"] for r in rows]
        self.chosen = {n for n, r in enumerate(rows) if (r["media"], r["index"]) in keep}
        self.anchor = self.cursor = min(self.chosen) if self.chosen else None
        self.chosen_pauses = set()
        on = f" · {track['name']}" if track else ""
        source = self.role == "source"
        if title:
            self.what.setText((TX.tr("<b>Source:</b> {title}", title=title) if source else TX.tr("<b>Record:</b> {title}", title=title)) + on)
        else:
            self.what.setText(TX.tr("<b>Source:</b> nothing loaded") if source else TX.tr("<b>Record:</b> nothing loaded"))
        self.empty_text = ((TX.tr("Nothing in the source monitor.") if source else TX.tr("Nothing in the record monitor.")) if not any(self.shown) else
                           TX.tr("No transcript for its sound. Transcribe its clips first.") if not rows else "")
        self.list_speakers()
        self.find_again(keep=True)
        # A run chosen in Every clip: its words chosen once its clip is shown.
        if self.pending_choose and self.shown == (0, self.pending_choose[0]) and len(self.rows) > self.pending_choose[2]:
            _, a, b = self.pending_choose
            self.pending_choose = None
            self.choose(set(range(a, b + 1)), a, cursor=b)
        self.view.lay_out()
        self.follow(st)
        if self.shown != self.followed:
            self.followed = self.shown
            if self.toggles[W.FOLLOW_ON].isChecked() and self.role == "source" and self.rows:
                self.follow_on()
        self.say_chosen()
        self.show_edits()

    def fixed(self):
        """A fix made, here or elsewhere: the words read again."""
        self.trs = TS.many(self.ctx.engine, self.trs)
        if any(tr is None for tr in self.trs.values()):  # one deleted: read afresh
            self.read()
            return
        self.list_speakers()
        self.view.lay_out()
        self.say_chosen()

    # Speakers.

    def speaker_of(self, n):
        """Who says row n's word: (index, name), or None."""
        r = self.rows[n]
        tr = self.trs.get(r["media"])
        return TS.speaker(tr, r["index"]) if tr else None

    def speakers_shown(self):
        """The names of the speakers of the words shown, in the order first heard."""
        out = []
        for n in range(len(self.rows)):
            sp = self.speaker_of(n)
            if sp is not None and sp[1] not in out:
                out.append(sp[1])
        return out

    def list_speakers(self):
        """The speaker list filled from what is shown: hidden when no speakers were found.
        A speaker shown alone who is no longer there (renamed, another clip): every
        speaker again."""
        names = self.speakers_shown()
        if self.only_speaker is not None and self.only_speaker not in names:
            self.only_speaker = None
        b = self.speaker_box
        b.blockSignals(True)
        b.clear()
        b.addItem(TX.tr("Every speaker"), None)
        for name in names:
            b.addItem(TX.tr("Only {name}", name=name), name)
        b.setCurrentIndex(b.findData(self.only_speaker) if self.only_speaker is not None else 0)
        b.blockSignals(False)
        b.setVisible(bool(names))

    def head_text(self, r):
        name, start = self.names.get(r.get("item"), ("", 0))
        st = self.ctx.monitors[self.role]
        return f"{name or 'Clip'} · {st.timecode(start // st.frame_flicks())}"

    def follow(self, st):
        """The word the monitor plays, underlined; kept in sight while it moves."""
        t = st.frame * st.frame_flicks()
        n = bisect.bisect_right(self.starts, t) - 1
        n = n if 0 <= n < len(self.rows) and t < self.rows[n]["end"] + st.frame_flicks() else None
        if n != self.playing:
            old, self.playing = self.playing, n
            for k in (old, n):
                if k is not None and k < len(self.view.boxes):
                    self.view.update(self.view.boxes[k].toAlignedRect().adjusted(-2, -2, 2, 2))
            if n is not None and st.moving and n < len(self.view.boxes):
                b = self.view.boxes[n]
                self.scroll.ensureVisible(int(b.center().x()), int(b.center().y()), 0, int(b.height() * 2))

    # Finding.

    def said_tokens(self):
        """[(row, token)] of the words said, in order."""
        out = []
        for n in range(len(self.rows)):
            w = self.word(n)
            if TS.said(w):
                t = W.token(w["text"])
                if t:
                    out.append((n, t))
        return out

    def find_again(self, keep=False):
        """The search box's words found again: every match marked, the first (or, `keep`,
        the one on) chosen."""
        text = self.search.text()
        if self.every_clip and text.strip() != self.searched_all:
            self.all_timer.start()
        self.matches = W.find(self.said_tokens(), text) if text.strip() else []
        if self.only_speaker is not None:  # one speaker's lines: theirs only
            self.matches = [m for m in self.matches if all((self.speaker_of(n) or (None, None))[1] == self.only_speaker for n in m)]
        self.found = {n for m in self.matches for n in m}
        if not self.matches:
            self.match = None
        elif not keep or self.match is None or self.match >= len(self.matches):
            self.match = 0
            if not keep:
                self.show_match()
        self.say_count()
        self.view.update()

    def show_match(self):
        m = self.matches[self.match]
        self.choose(set(m), m[0], cursor=m[-1])

    def find_step(self, step):
        if self.every_clip and self.found_all:
            self.hit = 0 if self.hit is None else (self.hit + step) % len(self.found_all)
            self.hits.setCurrentRow(self.hit)
            self.open_hit(self.found_all[self.hit])
            return
        if not self.matches:
            self.find_again()
            return
        self.match = (self.match + step) % len(self.matches)
        self.show_match()
        self.say_count()

    def say_count(self):
        text = self.search.text().strip()
        if self.every_clip and text:
            n, clips = len(self.found_all), len({h["clip"] for h in self.found_all})
            more = "+" if getattr(self, "found_more", False) else ""
            here = f"; {len(self.matches)} here" if self.matches else ""
            self.count.setText(f"{n}{more} in {clips} clip{'s' if clips != 1 else ''}{here}" if n else TX.tr("not found in any clip"))
            return
        self.count.setText("" if not text else f"{self.match + 1} of {len(self.matches)}" if self.matches else TX.tr("not found"))

    @property
    def every_clip(self):
        return self.toggles[W.EVERY_CLIP].isChecked()

    def search_all(self):
        """The search box's words in every clip of the project (the engine's word index),
        listed: the clip's name and the words with a few each side."""
        text = self.search.text().strip()
        self.searched_all = text
        self.hits.clear()
        self.found_all, self.hit, self.found_more = [], None, False
        if text:
            try:
                got = self.ctx.engine.search_words(text, 200, speaker=self.only_speaker or "")
                self.found_all, self.found_more = got["hits"], got["more"]
                if got["pending"]:
                    self.hits.setToolTip(TX.tr("Still indexing {n} transcripts: more may be found", n=got["pending"]))
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(str(ex))
        for h in self.found_all:
            who = f" ({h['speaker']})" if h.get("speaker") else ""
            it = QtWidgets.QListWidgetItem(f"{h['name'] or 'Clip'}{who}:  …{h['before']} {h['text'].upper()} {h['after']}…")
            it.setData(QtCore.Qt.ItemDataRole.UserRole, h)
            it.setToolTip(h["text"])
            self.hits.addItem(it)
        self.hits.setVisible(bool(text))
        self.say_count()

    def open_hit(self, h):
        """A run found in Every clip: its clip in the source monitor, marked round the
        words and parked at their start, the words chosen here."""
        if not h:
            return
        e = self.ctx.engine
        same = lambda x: (x["clip"], x["first"], x["last"]) == (h["clip"], h["first"], h["last"])  # noqa: E731
        self.hit = next((k for k, x in enumerate(self.found_all) if same(x)), self.hit)
        e.set_monitor("source")
        e.play_clip(h["clip"])
        e.set_marks(h["clip"], h["in"], h["out"])
        num, den = h["rate"]
        e.seek_frame(h["in"] * num // (705_600_000 * den))
        self.pending_choose = (h["clip"], h["first"], h["last"])
        if self.role == "source" and self.shown == (0, h["clip"]):
            self.read()
        self.ctx.say(f"{h['name'] or 'Clip'}: “{h['text']}”")

    @registry.panel_action("transcript.every_clip", "Every clip: find words in every clip of the project, or only here")
    def toggle_every_clip(self):
        """On, the search box finds its words in every clip of the project too, from this
        machine's index of transcripts, listed above the words; choosing one (a click,
        Enter or F3) loads its clip in the source monitor marked round the words. Off, only
        in what the panel shows. Remembered (Settings ▸ Editing)."""
        on = self.toggle(W.EVERY_CLIP, TX.tr("Every clip: the search finds words in every clip"), TX.tr("Every clip off: the search finds words here"))
        if on:
            self.search_all()
        else:
            self.hits.clear()
            self.hits.setVisible(False)
            self.found_all, self.searched_all = [], None
            self.say_count()

    def set_search(self, text):
        """`text` into the search box, searched at once (an edit list row's words)."""
        self.search.setText(text)
        self.find_again()

    def follow_on(self):
        """The lines after the edit list's last row looked for in what is shown now: the
        first word found chosen and brought into sight (the playhead stays)."""
        try:
            got = self.ctx.engine.follow_on(clip=self.shown[1], sequence=0 if self.shown[1] else self.shown[0])
        except Exception:  # noqa: BLE001
            return
        want, n = got["want"], got["row"]
        if not want:
            return
        if n is None:
            self.ctx.say(TX.tr("Follow on: “{words}…” not found here", words=" ".join(want)))
            return
        self.choose({n}, n)
        self.ctx.say(TX.tr("Follow on: “{words}…” found, its first word chosen", words=" ".join(want)))

    @registry.panel_action("transcript.find", "Find words in the transcript")
    def focus_search(self):
        """The search box, to type words to find in what the panel shows (case and
        punctuation aside). Every match is marked; Enter or F3 chooses the next, Shift the
        one before. The playhead stays: double-click a word to go to it."""
        self.search.setFocus()
        self.search.selectAll()

    @registry.panel_action("transcript.find_next", "Find the next match")
    def find_next(self):
        """The next match of the search box's words, chosen."""
        self.find_step(1)

    @registry.panel_action("transcript.find_previous", "Find the match before")
    def find_previous(self):
        """The match before, of the search box's words, chosen."""
        self.find_step(-1)

    def toggle(self, key, on_text, off_text):
        b = self.toggles[key]
        on = not b.isChecked()
        b.setChecked(on)
        W.set_toggle(self.ctx.engine, key, on)
        self.ctx.say(on_text if on else off_text)
        return on

    @registry.panel_action("transcript.cadence", "Cadence: show the pauses between words, or not")
    def toggle_cadence(self):
        """Show the cadence or plain text: on, the space between words grows with the
        pause and a pause of 0.4 s or more shows its length; off, the words evenly spaced.
        Remembered (Settings ▸ Editing ▸ Show the cadence)."""
        self.toggle(W.CADENCE, TX.tr("Cadence shown"), TX.tr("Cadence hidden: plain text"))
        if not self.cadence:
            self.chosen_pauses = set()
        self.view.lay_out()
        self.show_edits()

    @registry.panel_action("transcript.follow_on", "Follow on: look for the lines after the edit list's last")
    def toggle_follow_on(self):
        """On, a clip loaded in the source monitor is searched for the words that come
        right after the edit list's last row, and the first found is chosen, so the next
        line is ready to add; the playhead stays. Remembered (Settings ▸ Editing)."""
        if self.toggle(W.FOLLOW_ON, TX.tr("Follow on: a clip loaded is searched for the next lines"), TX.tr("Follow on off")):
            self.follow_on()

    # Choosing.

    def choose(self, rows, anchor, cursor=None):
        self.chosen, self.anchor, self.cursor = set(rows), anchor, anchor if cursor is None else cursor
        if self.chosen:
            self.chosen_pauses = set()
        self.view.update()
        if self.cursor is not None and self.cursor < len(self.view.boxes):
            b = self.view.boxes[self.cursor]
            self.scroll.ensureVisible(int(b.center().x()), int(b.center().y()), 0, int(b.height()))
        self.say_chosen()
        if self.chosen and self.auto_mark_box.isChecked() and self.role in self.ctx.monitors and any(self.shown or ()):
            try:
                self.mark(quiet=True)
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(str(ex))
        self.show_edits()

    def say_chosen(self):
        n = len(self.chosen)
        sus = sum(1 for k in self.chosen if k < len(self.rows) and self.word(k).get("suspect"))
        out = sum(1 for k in self.chosen if k < len(self.rows) and not TS.said(self.word(k)))
        bits = [TX.trn("{n} word chosen", "{n} words chosen", n)] if n else []
        bits += [TX.tr("{n} suspect", n=sus)] if sus else []
        bits += [TX.tr("{n} taken out", n=out)] if out else []
        if n and self.role in self.ctx.monitors:
            bits += [self.length_text()]
        self.said.setText(" · ".join(bits) + ((": " + TX.tr("Delete takes it out") if n == 1 else ": " + TX.tr("Delete takes them out")) if sus else ""))

    def word(self, n):
        r = self.rows[n]
        return self.trs[r["media"]]["words"][r["index"]]

    def word_tip(self, n):
        w, r = self.word(n), self.rows[n]
        st = self.ctx.monitors[self.role]
        lines = [f"{st.timecode(r['start'] // st.frame_flicks())}"]
        sp = self.speaker_of(n)
        if sp is not None:
            lines.append(TX.tr("Spoken by {name}", name=sp[1]))
        if "was" in w:
            lines.append(TX.tr("Typed over: whisper heard “{word}”", word=w["was"]))
        if not TS.said(w):
            lines.append(TX.tr("Taken out: Bring back puts it back"))
        if w.get("suspect"):
            lines.append(TX.tr("Suspect: {why}", why=w["suspect"]))
        if w.get("p", 1) < 0.5:
            lines.append(TX.tr("Heard unsure ({percent}%)", percent=round(w["p"] * 100)))
        return "<br>".join(lines)

    def go(self, n):
        """The monitor the panel follows, to the word."""
        e = self.ctx.engine
        try:
            e.set_monitor(self.role)
            e.seek_frame(self.rows[n]["start"] // self.ctx.monitors[self.role].frame_flicks())
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))

    def fix(self, rows, fix, label):
        """Fix `fix` ({"removed": True}, {"restore": True}...: FixWords') made to the words
        of `rows`, as one undo step."""
        W.fix(self.ctx.engine, [{"media": self.rows[n]["media"], "index": self.rows[n]["index"], **fix} for n in rows], label)

    @property
    def fixing(self):
        return self.fix_button.isChecked()

    def show_fixing(self):
        for b in self.fix_buttons:
            b.setVisible(self.fixing)
        self.view.update()

    def need_fixing(self):
        if not self.fixing:
            raise RuntimeError(TX.tr("turn on Fix words in the Transcript panel to fix the transcript (Ctrl+E)"))

    def chosen_span(self):
        """The first and last chosen rows (all between them, if the choice has gaps)."""
        rows = self.need_chosen()
        return rows[0], rows[-1]

    def frame(self):
        return self.ctx.monitors[self.role].frame_flicks()

    def length_text(self):
        """How long the chosen words run: from the first's sound to the last's end, and
        marked (as Mark in/out puts it, with the padding), in seconds and frames."""
        a, b = min(self.chosen), max(self.chosen)
        f = self.frame()
        spoken = self.rows[b]["end"] - self.rows[a]["start"]
        try:
            i, o = W.bounds(self.ctx.engine, self.source(), a, b)
        except Exception:  # noqa: BLE001
            i, o = self.rows[a]["start"], self.rows[b]["end"]
        return TX.tr("{spoken} s spoken, {frames} frames marked ({marked} s)", spoken=f"{spoken / 705_600_000:.2f}", frames=(o - i) // f, marked=f"{(o - i) / 705_600_000:.2f}")

    def need_chosen(self):
        if not self.chosen:
            raise RuntimeError(TX.tr("choose words in the Transcript panel"))
        return sorted(self.chosen)

    def type_over(self, n):
        """Type over word `n`, in place: Enter keeps it, Esc does not."""
        if n >= len(self.view.boxes):
            return
        box = self.view.boxes[n]
        ed = QtWidgets.QLineEdit(self.view)
        ed.setText(self.word(n)["text"])
        ed.selectAll()
        ed.setGeometry(box.toAlignedRect().adjusted(-2, -2, 60, 2))
        self.typing = n

        def done(keep):
            if self.typing is None:
                return
            self.typing = None
            text = " ".join(ed.text().split())
            ed.hide()
            ed.deleteLater()
            self.view.setFocus()
            if keep and text and text != self.word(n)["text"]:
                r = self.rows[n]
                W.fix(self.ctx.engine, [{"media": r["media"], "index": r["index"], "text": text}], TX.tr("Correct a word"))
            elif keep and not text:
                self.ctx.say(TX.tr("Type what is said; Delete takes the word out"))

        ed.returnPressed.connect(lambda: done(True))
        ed.editingFinished.connect(lambda: done(False))
        esc = QtGui.QShortcut(QtGui.QKeySequence("Escape"), ed)  # not text
        esc.activated.connect(lambda: done(False))
        ed.show()
        ed.setFocus()

    def more_menu(self, at):
        """⋯: the words' menu (Rename speaker…, Spoken by… and the rest)."""
        self.menu(at)
        return True

    def menu(self, pos):
        n = len(self.chosen)
        title = f"“{self.word(min(self.chosen))['text']}”" if n == 1 else TX.trn("{n} word", "{n} words", n) if n else TX.tr("Transcript")
        m = M.Menu(self.ctx, "transcript.words", title, help="panel/transcript", thing={"rows": sorted(self.chosen)}, parent=self.view, own=True)
        none = None if n else TX.tr("choose words first")
        m.command("transcript.mark", why=none)
        m.command("editlist.add", why=none)
        m.command("transcript.choose_all")
        # Cutting by the words: as the buttons over the words do.
        cut = m.sub(TX.tr("Cut by the words"))
        record = self.role == "record"
        seq = None if record else TX.tr("show the record monitor's words first")
        cut.command("transcript.insert", TX.tr("Insert (splice in)"))
        cut.command("transcript.overwrite", TX.tr("Overwrite"))
        cut.command("transcript.lift", TX.tr("Lift, leaving a gap"), why=seq)
        cut.command("transcript.delete", TX.tr("Delete, closing up"), why=None if self.fixing else seq)
        cut.sep()
        cut.command("transcript.select_pauses", TX.tr("Select all pauses"), why=seq)
        cut.command("transcript.auto_mark", TX.tr("Auto mark"), checked=self.auto_mark_box.isChecked())
        cut.command("transcript.clear_marks", TX.tr("Clear the marks"))
        m.sep()
        m.command("transcript.find")
        m.command("transcript.find_next", why=None if self.matches else TX.tr("nothing found"))
        m.command("transcript.find_previous", why=None if self.matches else TX.tr("nothing found"))
        m.command("transcript.every_clip", checked=self.every_clip)
        m.command("transcript.cadence", checked=self.cadence)
        m.command("transcript.follow_on", checked=self.toggles[W.FOLLOW_ON].isChecked())
        names = self.speakers_shown()
        m.sep()
        m.command("transcript.name_from_script")
        if names:
            nosp = None if n and self.speaker_of(self.cursor if self.cursor in self.chosen else min(self.chosen)) else TX.tr("choose a word with a speaker")
            m.command("transcript.rename_speaker", why=nosp)
            m.command("transcript.set_speaker", why=None if n else TX.tr("choose words first"))
            sub = m.sub(TX.tr("Show one speaker's lines"))
            sub.do(TX.tr("Every speaker"), lambda: self.ctx.run("transcript.only_speaker", name=""), checked=self.only_speaker is None)
            for name in names:
                sub.do(name, lambda name=name: self.ctx.run("transcript.only_speaker", name=name), checked=self.only_speaker == name)
        m.sep()
        m.command("transcript.fixing", checked=self.fixing)
        fix = none if self.fixing else TX.tr("turn on Fix words first")
        m.command("transcript.remove", why=fix or none)
        m.command("transcript.correct", why=fix or none)
        m.command("transcript.restore", why=fix or none)
        m.command("transcript.keep", why=fix or none)
        m.command("transcript.find_suspects", why=fix)
        m.sep()
        fixes = self.ctx.engine.word_fixes()
        m.command("transcript.undo", why=None if fixes["undo"] else TX.tr("no fix to undo"))
        m.command("transcript.redo", why=None if fixes["redo"] else TX.tr("no fix undone"))
        m.exec(pos)

    # Its commands.

    @registry.panel_action("transcript.fixing", "Fix words: turn fixing the transcript on or off")
    def toggle_fixing(self):
        """Turn fixing the transcript on or off: with it on, Delete takes chosen words out,
        F2 types over a word, and Bring back and Find suspect words show. Off, the panel
        is for finding, marking and gathering words, and nothing changes the transcript."""
        on = not self.fix_button.isChecked()
        self.fix_button.setChecked(on)
        self.ctx.set_args(fixing=on)
        self.show_fixing()
        self.ctx.say(TX.tr("Fix words on: Delete takes words out, F2 types over one") if on else TX.tr("Fix words off"))

    @registry.panel_action("transcript.mark", "Mark in and out round the chosen words")
    def mark(self, quiet=False):
        """Mark in and out on the monitor the panel follows round the chosen words, padded
        by the Settings' frames before and after (each stopping at the next word's sound
        if that comes first), on frames, so no word is clipped."""
        a, b = self.chosen_span()
        i, o = W.bounds(self.ctx.engine, self.source(), a, b)
        st = self.ctx.monitors[self.role]
        target = st.sequence or st.target
        self.ctx.engine.set_marks(target, i, o)
        if not quiet:
            self.ctx.say(TX.tr("Marked {first} to {last}", first=st.timecode(i // self.frame()), last=st.timecode(o // self.frame() - 1)))

    def source(self):
        """What the panel shows, as the engine names it: {"sequence": id} or {"clip": id}."""
        st = self.ctx.monitors[self.role]
        return {"sequence": st.sequence} if st.sequence else {"clip": st.target}

    def span(self):
        """What the chosen words are in, and the first and last of them (GetWords'
        numbers): an edit list row's words."""
        a, b = self.chosen_span()
        return self.source(), a, b

    @registry.panel_action("transcript.remove", "Take the chosen words out")
    def remove(self):
        """Take the chosen words out of their transcripts: noise, or words never said.
        Struck through here; nothing reads them as said (word tips, cutting by text).
        One undo step."""
        self.need_fixing()
        rows = self.need_chosen()
        self.fix(rows, {"removed": True}, TX.trn("Take {n} word out", "Take {n} words out", len(rows)))

    @registry.panel_action("transcript.correct", "Type over the chosen word")
    def correct(self):
        """Type over the first chosen word, in place: what was really said (it may be more
        than one word). Enter keeps it, Esc does not; whisper's word is kept to bring back."""
        self.need_fixing()
        self.type_over(self.need_chosen()[0])

    @registry.panel_action("transcript.restore", "Bring the chosen words back")
    def restore(self):
        """Bring the chosen words back as whisper heard them: not taken out, not typed
        over, not suspect. One undo step."""
        self.need_fixing()
        rows = self.need_chosen()
        self.fix(rows, {"restore": True}, TX.tr("Bring words back"))

    @registry.panel_action("transcript.keep", "Keep the chosen words: they are speech")
    def keep(self):
        """Say the chosen suspect words are speech after all: no longer pointed out."""
        self.need_fixing()
        self.fix(self.need_chosen(), {"keep": True}, TX.tr("Keep words"))

    @registry.panel_action("transcript.find_suspects", "Find suspect words")
    def find_suspects(self):
        """Point out the words likely not speech, and choose them: ones whisper was unsure
        of, ones quieter than the clip's speech (words made up in a quiet take), and words
        said over and over (whisper looping). Delete then takes them all out; Keep says
        one is speech. Only when you choose it."""
        self.need_fixing()
        got = self.ctx.engine.mark_suspect_words(**self.source())
        suspect = {(w["media"], w["index"]) for w in got["words"]}
        found = {n for n, r in enumerate(self.rows) if (r["media"], r["index"]) in suspect}
        if got["label"] is not None:
            W.changed()
        self.choose(found, min(found) if found else None)
        n = len(found)
        self.ctx.say(TX.trn("{n} suspect word found and chosen: Delete takes it out", "{n} suspect words found and chosen: Delete takes them out", n) if n
                     else TX.tr("0 suspect words found and chosen"))

    @registry.panel_action("transcript.name_from_script", "Name speakers from the script")
    def name_from_script(self):
        """Name the speakers of every take lined up with the script as the script has
        them: a line's words are its character's, a voice not named yet takes the
        character most of its lines belong to, and what you said by hand stays. The engine
        does this by itself as takes are lined up (Settings, Name speakers from the
        script); this does it now, as one undo step with the fixes."""
        got = self.ctx.engine.name_speakers_from_script()
        if got["label"] is None:
            self.ctx.say(TX.tr("The speakers are already as the script has them"))
            return
        W.changed()
        n = len(got["takes"])
        self.ctx.say(TX.trn("Speakers named from the script in {n} take: {changed}", "Speakers named from the script in {n} takes: {changed}", n,
                            changed=TX.trn("{n} word changed speaker", "{n} words changed speaker", got["words"])))

    @registry.panel_action("transcript.only_speaker", "Show one speaker's lines")
    def show_only_speaker(self, name=None):
        """Show one speaker's lines (`name`; empty or none: every speaker's): the others'
        words dimmed, and the search box finding only that speaker's words, here and, with
        Every clip on, in every clip (a speaker named the same in each)."""
        names = self.speakers_shown()
        name = (name or "").strip()
        if name and name not in names:
            name = next((x for x in names if x.lower() == name.lower()), None)
            if name is None:
                raise RuntimeError(TX.tr("no speaker called {name} here", name=repr(name)) if name else TX.tr("no such speaker here"))
        self.only_speaker = name or None
        self.list_speakers()
        self.searched_all = None
        self.find_again(keep=True)
        self.view.update()
        self.ctx.say(TX.tr("Only {name}'s lines", name=name) if name else TX.tr("Every speaker's lines"))

    def rename_speaker(self, media, index):
        """A speaker's name at a turn double-clicked: renamed (asked)."""
        self.ctx.run("transcript.rename_speaker", media=media, index=index)

    @registry.panel_action("transcript.rename_speaker", "Rename speaker…")
    def rename(self, name=None, media=None, index=None):
        """Name the speaker of the chosen word (or speaker `index` of media `media`): to
        `name`, else asked. Kept in the take's transcript, so every project using it has
        the name; one undo step with the fixes (Ctrl+Z). Speakers are per clip: the same
        voice in another clip is named there."""
        if media is None:
            rows = self.need_chosen()
            k = self.cursor if self.cursor in self.chosen else rows[0]
            sp = self.speaker_of(k)
            if sp is None:
                raise RuntimeError(TX.tr("no speaker was found for that word: Find speakers on the Project media tab"))
            media, index = self.rows[k]["media"], sp[0]
        old = TS.speakers(self.trs.get(media) or TS.of(self.ctx.engine, media))[index]
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.view, TX.tr("Rename speaker"), TX.tr("A name for {old}:", old=old), text=old)
            if not ok:
                return
        new = " ".join((name or "").split())
        alone = self.only_speaker
        if alone == old and new:  # shown alone: still shown alone under the new name
            self.only_speaker = new
        try:
            W.rename_speaker(self.ctx.engine, media, index, new)
        except Exception:
            self.only_speaker = alone
            raise
        self.ctx.say(TX.tr("{old} is now {new}", old=old, new=new))

    @registry.panel_action("transcript.set_speaker", "Spoken by…")
    def set_speaker(self, name=None):
        """Say who speaks the chosen words, where the transcriber got it wrong: the speaker
        called `name` (else asked, from those in the clip, or a new name, which adds a
        speaker). One undo step with the fixes."""
        rows = self.need_chosen()
        if name is None:
            names = self.speakers_shown()
            here = self.speaker_of(rows[0])
            name, ok = QtWidgets.QInputDialog.getItem(self.view, TX.tr("Spoken by"), TX.tr("Who speaks the chosen words (or type a new name):"), names or ["Speaker 1"],
                                                      names.index(here[1]) if here and here[1] in names else 0, True)
            if not ok:
                return
        by = {}
        for n in rows:
            by.setdefault(self.rows[n]["media"], []).append(self.rows[n]["index"])
        W.set_speaker(self.ctx.engine, by, name)
        self.ctx.say(TX.trn("{n} word spoken by {name}", "{n} words spoken by {name}", len(rows), name=" ".join(name.split())))

    # Editing from the panel.

    def show_edits(self):
        """The edit buttons on when they can do something: Insert and Overwrite with a clip
        in the source monitor and a sequence in the record monitor; Lift and Delete with
        the record monitor shown; Select all pauses with it shown and the cadence on."""
        if not hasattr(self, "edit_buttons"):
            return
        mons = self.ctx.monitors
        src, rec = mons.get("source"), mons.get("record")
        has_src = bool(src and (src.target or src.sequence))
        has_rec = bool(rec and rec.sequence)
        on_rec = self.role == "record" and has_rec
        can = {"transcript.insert": has_src and has_rec and not self.chosen_pauses,
               "transcript.overwrite": has_src and has_rec and not self.chosen_pauses,
               "transcript.lift": on_rec, "transcript.delete": on_rec,
               "transcript.clear_marks": any(self.shown or ()),
               "transcript.select_pauses": on_rec and self.cadence and bool(self.rows)}
        for name, b in self.edit_buttons.items():
            b.setEnabled(can[name])

    @registry.panel_action("transcript.auto_mark", "Auto mark: choosing words marks them")
    def toggle_auto_mark(self):
        """On, choosing words marks in and out round them at once (as Mark in/out does), in
        the clip or sequence the panel shows, so Insert, Overwrite, Lift and Delete are a
        click away. Remembered."""
        on = not self.auto_mark_box.isChecked()
        self.auto_mark_box.setChecked(on)
        W.set_toggle(self.ctx.engine, W.AUTO_MARK, on)
        self.ctx.say(TX.tr("Auto mark on: choosing words marks them") if on else TX.tr("Auto mark off"))
        if on and self.chosen and any(self.shown or ()):
            self.mark(quiet=True)

    def mark_chosen(self):
        """The chosen words marked first, if any are (whatever Auto mark says)."""
        if self.chosen and any(self.shown or ()):
            self.mark(quiet=True)

    @registry.panel_action("transcript.insert", "Insert: splice the source's marked clip into the sequence")
    def insert(self):
        """Splice in (insert) by the marks, the chosen words marked first: with the source
        monitor shown, its words go into the record sequence at its in (or playhead); with
        the record monitor shown, the source's marked clip goes in at the chosen words."""
        self.mark_chosen()
        self.ctx.run("editbrain.splice_in")

    @registry.panel_action("transcript.overwrite", "Overwrite: the source's marked clip over the sequence")
    def overwrite(self):
        """Overwrite by the marks, the chosen words marked first: as Insert, replacing what
        is there instead of moving it later."""
        self.mark_chosen()
        self.ctx.run("editbrain.overwrite")

    @registry.panel_action("transcript.lift", "Lift the chosen words or pauses out of the sequence, leaving a gap")
    def lift(self):
        """With the record monitor shown: the chosen pauses (Select all pauses), else the
        chosen words (else the record marks), lifted out of the selected tracks, a gap left."""
        self.take_out(close=False)

    @registry.panel_action("transcript.delete", "Delete the chosen words or pauses from the sequence, closing up")
    def delete(self):
        """With the record monitor shown: the chosen pauses (Select all pauses), else the
        chosen words (else the record marks), extracted from the selected tracks, what
        follows moving up. While fixing words: the chosen words taken out of the
        transcript instead (Take the chosen words out), the cut left alone."""
        if self.fixing:
            return self.remove()
        self.take_out(close=True)

    def take_out(self, close):
        if self.role != "record" or not self.ctx.monitors["record"].sequence:
            raise RuntimeError(TX.tr("show the record monitor's sequence in the Transcript panel to lift or delete from it"))
        if self.chosen_pauses:
            self.remove_pauses(close)
            return
        self.mark_chosen()
        self.ctx.run("editbrain.extract" if close else "editbrain.lift")

    def pause_rows(self):
        """Rows with a pause before them long enough to show its length (0.4 s or more),
        in the same clip as the word before: the cadence's pauses, as the engine lists
        them (GetPauses)."""
        return [p["row"] for p in self.ctx.engine.word_pauses(**self.source())["pauses"]]

    def choose_pauses(self, rows):
        """Pauses chosen (the words let go), for Lift or Delete to take out."""
        self.chosen, self.anchor, self.cursor = set(), None, None
        self.chosen_pauses = set(rows)
        self.view.update()
        self.show_edits()
        if self.chosen_pauses:
            secs = sum(self.rows[n]["start"] - self.rows[n - 1]["end"] for n in self.chosen_pauses) / 705_600_000
            k = len(self.chosen_pauses)
            self.said.setText(TX.trn("{n} pause chosen, {secs} s: Lift or Delete takes it out, the padding round the words kept",
                                     "{n} pauses chosen, {secs} s: Lift or Delete takes them out, the padding round the words kept", k, secs=f"{secs:.1f}"))
        else:
            self.say_chosen()

    @registry.panel_action("transcript.select_pauses", "Select all pauses: every pause the cadence shows")
    def select_pauses(self):
        """Choose every pause of 0.4 s or more between two words of a clip in the record
        monitor's sequence (those the cadence shows a length for), so Lift or Delete takes
        them all out at once, keeping the Settings' padding round each word."""
        if self.role != "record" or not self.ctx.monitors["record"].sequence:
            raise RuntimeError(TX.tr("show the record monitor's sequence in the Transcript panel"))
        if not self.cadence:
            raise RuntimeError(TX.tr("turn the cadence on to see and choose the pauses"))
        rows = self.pause_rows()
        if not rows:
            raise RuntimeError(TX.tr("no pauses of 0.4 s or more here"))
        self.choose_pauses(rows)

    def remove_pauses(self, close):
        """The chosen pauses out of the record sequence (the engine's RemovePauses): each
        from the padded end of the word before to the padded start of the word after,
        lifted or cut out of the selected tracks, the marks cleared, one undo step."""
        got = self.ctx.engine.remove_pauses(sorted(self.chosen_pauses), close=close, sequence=self.ctx.monitors["record"].sequence)
        n, secs = got["pauses"], got["flicks"] / 705_600_000
        self.chosen_pauses = set()
        self.ctx.say(TX.trn("Deleted {n} pause, {secs} s shorter", "Deleted {n} pauses, {secs} s shorter", n, secs=f"{secs:.1f}") if close
                     else TX.trn("Lifted {n} pause, {secs} s left as gaps", "Lifted {n} pauses, {secs} s left as gaps", n, secs=f"{secs:.1f}"))

    @registry.panel_action("transcript.clear_marks", "Clear the marks of what the panel shows")
    def clear_marks(self):
        """Clear in and out on the clip or sequence the panel shows."""
        st = self.ctx.monitors[self.role]
        target = st.sequence or st.target
        if not target:
            raise RuntimeError(TX.tr("nothing in the {role} monitor", role=self.role))
        self.ctx.engine.set_marks(target, clear_in=True, clear_out=True)
        self.ctx.say(TX.tr("Marks cleared"))

    @registry.panel_action("transcript.choose_all", "Choose every word in the Transcript panel")
    def choose_all(self):
        """Choose every word the panel shows: to take them all out, or bring them back."""
        self.choose(set(range(len(self.rows))), 0, cursor=len(self.rows) - 1 if self.rows else None)

    @registry.panel_action("transcript.undo", "Undo the last transcript fix")
    def undo(self):
        """Undo the last word taken out, typed over, brought back or pointed out, in any
        transcript."""
        label = W.undo(self.ctx.engine)
        self.ctx.say(TX.tr("Undid: {label}", label=label) if label else TX.tr("No transcript fix to undo"))

    @registry.panel_action("transcript.redo", "Redo the transcript fix undone")
    def redo(self):
        """Redo the transcript fix last undone."""
        label = W.redo(self.ctx.engine)
        self.ctx.say(TX.tr("Redid: {label}", label=label) if label else TX.tr("No transcript fix to redo"))


def registry_title(name):
    from editbrain_shell import actions as A
    a = A.ACTIONS.get(name)
    return a.title if a else name
