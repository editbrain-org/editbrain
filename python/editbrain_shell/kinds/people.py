"""The Characters panel (Window ▸ Tools ▸ Characters, the tool strip's Characters): the people the faces found in the project's takes belong to
(faces.py), each one thing with a face, a name, an actor and a voice, named once: Person 3
becomes Jane everywhere. Two found as different people who are one: right-click ▸ Same
person as. Someone who isn't in the story (crew, an extra): right-click ▸ Not a character.

And footage asked for by character (characters.py, docs/characters-spec.md): choose who
in the list, a scene or every scene, the kind of shot, then Find. What is found opens as
a panel of its own that lasts while it is open (kinds/found.py).

Find faces in every take reads the takes not read yet, in the background, the line over
it saying how far and about how long is left. (The panel's kind is still "people", so
layouts and keys kept from before still find it.)"""

import threading

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import characters as CH
from editbrain_shell import controls as CT
from editbrain_shell import faces as FC
from editbrain_shell import help as H
from editbrain_shell import menus as M

SEARCH_PREF = "characters.search"  # the search as last asked: {"shots", "scenes", "camera", "mode", "reframes"}
FEWER_PREF = "characters.fewer_takes"  # the number of takes last typed for Mark those in fewer than so many takes
PICTURE = 96  # a character's picture in the list, pixels a side
EVERYONE_PREF = "characters.everyone"  # those marked Not a character listed too (dimmed)
FIRST = CH.SIZE_KEYS + ["two"]  # the Shot list's first row (two-shot with the sizes)
MORE = ["three", "group", "none"]  # and further down it


class Pictures(QtCore.QObject):
    made = QtCore.Signal(int)  # a character's bigger picture is ready: their id


class Looked(QtCore.QObject):
    done = QtCore.Signal(object)  # a find's result, or an error text
    progress = QtCore.Signal(int, int)


@registry.panel("people", "Characters")
class People(registry.Panel):
    """The project's characters, from the faces in its takes: named here, and found."""

    keys = {"return": "characters.find", "enter": "characters.find",
            "delete": {"action": "characters.not_characters", "args": {"hide": True}},
            "backspace": {"action": "characters.not_characters", "args": {"hide": True}}}

    def build(self):
        th = self.ctx.theme
        sp = int(th.size("space_3"))
        e = self.ctx.engine
        try:
            prefs = e.preferences("characters.")
        except Exception:  # noqa: BLE001  (no engine: checked on its own)
            prefs = {}
        last = prefs.get(SEARCH_PREF) or {}
        self.shots = [s for s in last.get("shots") or [] if s in CH.SHOT_NAMES]
        self.camera = last.get("camera") or ""
        self.mode = last.get("mode") or "with"
        self.reframes = bool(last.get("reframes"))
        self.everyone = bool(prefs.get(EVERYONE_PREF))
        self.pictured, self.picturing = set(), False  # characters whose bigger picture was tried this session; a thread making them
        self.jpgs = {}  # each character's picture as the engine gave it: id -> (JPEG bytes, whether it is the bigger one)
        self.pictures = Pictures()
        self.pictures.made.connect(self.picture_made)
        self.busy = False
        self.from_script = []
        self.events = Looked()
        self.events.done.connect(self.looked)
        self.events.progress.connect(self.reading)
        self.look_timer = QtCore.QTimer(self.events)  # while a find runs: how far the engine has got
        self.look_timer.setInterval(200)
        self.look_timer.timeout.connect(self.look)
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(sp, sp, sp, sp)
        lay.setSpacing(sp)
        self.banner = None
        self.banner_slot = QtWidgets.QVBoxLayout()
        lay.addLayout(self.banner_slot)
        self.summary = CT.dim(QtWidgets.QLabel(""))
        self.summary.setWordWrap(True)
        self.summary.setMinimumWidth(1)
        lay.addWidget(self.summary)
        self.list = QtWidgets.QListWidget()
        self.list.setMinimumWidth(1)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        self.list.itemSelectionChanged.connect(self.say_search)
        H.tag(self.list, "panel/people")
        lay.addWidget(self.list, 1)

        # Find footage: who is chosen in the list above, then where and what kind of shot.
        self.search = CT.Section(self.ctx, TX.tr("Find footage"))
        form = self.search.rows
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Scene")))
        self.scene = QtWidgets.QLineEdit(", ".join(str(s) for s in last.get("scenes") or []))
        self.scene.setPlaceholderText(TX.tr("Every scene"))
        self.scene.setToolTip(TX.tr("A scene's number as the takes are slated (36, or 36, 37 for both); empty: the whole project"))
        self.scene.textChanged.connect(lambda _t: self.say_search())
        row.addWidget(self.scene, 1)
        form.addLayout(row)
        form.addWidget(QtWidgets.QLabel(TX.tr("Shot")))
        self.size_seg = CT.Segmented(self.ctx, [(k, TX.tr(CH.SHOT_SHORT[k])) for k in FIRST], [s for s in self.shots if s in FIRST], self.set_shots, multi=True)
        self.size_seg.setToolTip(TX.tr("Any of these: extreme close-up, close-up, medium close-up, medium, wide (by how much of the frame the face fills), two-shot. "
                                 "A size and Two-shot together: a two-shot of that size. Over the shoulder is a close-up"))
        form.addWidget(self.size_seg, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.more_seg = CT.Segmented(self.ctx, [(k, TX.tr(CH.SHOT_SHORT[k])) for k in MORE], [s for s in self.shots if s in MORE], self.set_shots, multi=True)
        self.more_seg.setToolTip(TX.tr("Three-shot, a group of four or more, or no one in shot (inserts, hands, an empty room)"))
        form.addWidget(self.more_seg, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.camera_seg = CT.Segmented(self.ctx, [("", TX.tr("Seen")), ("speaking", TX.tr("Speaking")), ("off", TX.tr("Off camera"))], self.camera, self.set_camera)
        self.camera_seg.setToolTip(TX.tr("Seen: they are in the shot. Speaking: in the shot and their voice talking. Off camera: their voice talking while they aren't seen. "
                                   "A voice is a transcript's speaker with the character's name"))
        form.addWidget(self.camera_seg, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.mode_seg = CT.Segmented(self.ctx, [("with", TX.tr("Together")), ("any", TX.tr("Any of them"))], self.mode, self.set_mode)
        self.mode_seg.setToolTip(TX.tr("With several characters chosen: all of them in the shot together, or any one of them"))
        form.addWidget(self.mode_seg, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.reframes_toggle = CT.Toggle(self.ctx, TX.tr("Reframes"), self.reframes, self.set_reframes)
        self.reframes_toggle.setToolTip(TX.tr("Only takes whose shot changes size, or who is in it, part way. It can't say why: "
                                        "where two or more faces move together it was likely the camera"))
        form.addWidget(self.reframes_toggle)
        lay.addWidget(self.search)
        # The record monitor's sequence: who is on screen at its playhead, and how long
        # each character is on screen and speaks in it (worked out when asked: folded
        # away it costs nothing).
        self.cut = CT.Section(self.ctx, TX.tr("In the sequence"), open=False, on_fold=self.cut_folded)
        self.now = QtWidgets.QLabel("")
        self.now.setWordWrap(True)
        self.now.setMinimumWidth(1)
        self.cut.rows.addWidget(self.now)
        self.times = CT.dim(QtWidgets.QLabel(""))
        self.times.setWordWrap(True)
        self.times.setMinimumWidth(1)
        self.cut.rows.addWidget(self.times)
        self.times_button = CT.Button(self.ctx, TX.tr("Work out screen time"), kind="ghost", command="characters.screen_time", key=False)
        self.cut.rows.addWidget(self.times_button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.cut)
        self.now_timer = QtCore.QTimer(interval=500)
        self.now_timer.timeout.connect(self.say_now)
        self.now_at = None
        self.asking = CT.dim(QtWidgets.QLabel(""))
        self.asking.setWordWrap(True)
        self.asking.setMinimumWidth(1)
        lay.addWidget(self.asking)

        self.progress = CT.dim(QtWidgets.QLabel(""))
        self.progress.setWordWrap(True)
        self.progress.setMinimumWidth(1)
        lay.addWidget(self.progress)
        foot = QtWidgets.QHBoxLayout()
        self.faces_button = CT.Button(self.ctx, TX.tr("Find faces in every take"), kind="ghost", command="people.find_all", key=False)
        foot.addWidget(self.faces_button)
        foot.addStretch(1)
        self.find_button = CT.Button(self.ctx, TX.tr("Find"), kind="primary", command="characters.find", key="Enter")
        foot.addWidget(self.find_button)
        lay.addLayout(foot)
        j = FC.jobs(self.ctx._shell)
        j.changed.connect(self.later)
        self.timer = QtCore.QTimer(singleShot=True, interval=300)
        self.timer.timeout.connect(self.fill)
        self.fill()
        return root

    def later(self):
        if not getattr(self, "closed", False):
            self.timer.start()

    def say(self, text, tone="info"):
        if self.banner is not None:
            self.banner.hide()  # where it is: out of its parent it would be a window of its own
            self.banner.deleteLater()
            self.banner = None
        if text:
            self.banner = CT.Banner(self.ctx, "", text, tone)
            self.banner_slot.addWidget(self.banner)

    # The list.

    def chosen(self):
        """The characters chosen in the list: their ids."""
        return [it.data(QtCore.Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]

    def fill(self):
        ok, why = FC.ready()
        self.say("" if ok else why)
        self.faces_button.setEnabled(ok)
        e = self.ctx.engine
        try:
            got = e.characters(everyone=self.everyone)
        except Exception:  # noqa: BLE001  (no project)
            got = {"characters": []}
        ps, few, out, least = got["characters"], got.get("few", 0), got.get("not_characters", 0), got.get("seen_least", 3)
        keep = set(self.chosen())
        try:
            taken = {p["name"].casefold() for p in ps}
            self.from_script = [n for n in CH.script_names(e) if n.casefold() not in taken]  # the script's characters not yet given to a face
        except Exception:  # noqa: BLE001
            self.from_script = []
        self.list.blockSignals(True)
        self.list.clear()
        side = PICTURE  # bigger, and of their closest shot once one is made
        self.pics = {}
        for p in ps:
            it = QtWidgets.QListWidgetItem()
            it.setData(QtCore.Qt.ItemDataRole.UserRole, p["id"])
            row = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(row)
            h.setContentsMargins(4, 4, 4, 4)
            pic = QtWidgets.QLabel()
            pic.setFixedSize(side, side)
            self.pics[p["id"]] = pic
            # The picture the engine gave before: never asked for now (each is a file in
            # the library or the cache, and the panel took 0.9 s to open reading them; the
            # thread below asks for them).
            self.set_picture(pic, (self.jpgs.get(p["id"]) or (None, False))[0])
            h.addWidget(pic)
            col = QtWidgets.QVBoxLayout()
            col.setSpacing(2)
            name = QtWidgets.QLineEdit(p["name"])
            name.setToolTip(TX.tr("The character's name, wherever their face is found. A transcript's speaker with the same name is their voice"))
            name.editingFinished.connect(lambda pid=p["id"], ed=name: ed.isModified() and self.changed(pid, name=ed.text()))
            if self.from_script:
                done = QtWidgets.QCompleter(self.from_script, name)
                done.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
                name.setCompleter(done)
            col.addWidget(name)
            actor = QtWidgets.QLineEdit(p.get("actor") or "")
            actor.setPlaceholderText(TX.tr("Actor"))
            actor.setToolTip(TX.tr("Who plays them"))
            actor.editingFinished.connect(lambda pid=p["id"], ed=actor: ed.isModified() and self.changed(pid, actor=ed.text()))
            col.addWidget(actor)
            takes = len(p.get("media") or [])
            said = f"in {takes} take{'s' if takes != 1 else ''} · seen {p.get('n', 0)} time{'s' if p.get('n', 0) != 1 else ''}"
            standing = p.get("standing", "character")
            col.addWidget(CT.dim(QtWidgets.QLabel(said + {"not": " · not a character", "occasional": " · an occasional face"}.get(standing, ""))))
            h.addLayout(col, 1)
            if standing != "character":
                name.setEnabled(False)
                actor.setEnabled(False)
            it.setSizeHint(QtCore.QSize(row.sizeHint().width(), max(side + 10, row.sizeHint().height())))
            self.list.addItem(it)
            self.list.setItemWidget(it, row)
            if p["id"] in keep:
                it.setSelected(True)
        self.list.blockSignals(False)
        cast = [p for p in ps if p.get("standing", "character") == "character"]
        self.make_pictures(cast)
        n = len(cast)
        seldom = got.get("occasional", 0)
        extras = [TX.trn("{n} occasional face", "{n} occasional faces", seldom)] if seldom and not self.everyone else []
        if few:
            extras.append(TX.tr("{few} more seen fewer than {least} times: faces in the crowd", few=few, least=least))
        if out and not self.everyone:
            extras.append(TX.tr("{count} marked not a character", count=out))
        self.summary.setToolTip(CH.rule_words(got.get("rule")) + " " + TX.tr("Someone you name, or mark a character, is one whatever it says. Settings ▸ Project changes it."))
        self.summary.setText((TX.trn("{n} character found in the takes read so far ({more})", "{n} characters found in the takes read so far ({more})", n, more="; ".join(extras)) if extras
                              else TX.trn("{n} character found in the takes read so far", "{n} characters found in the takes read so far", n)) if n or out else
                             TX.tr("No faces found yet: Find faces in every take, or right-click files on the Project media tab ▸ Find faces"))
        j = FC.jobs(self.ctx._shell)
        if self.busy:
            pass  # a find is saying how far it is
        elif j.busy():
            left = j.left()
            secs = j.seconds_left()
            self.progress.setText(TX.tr("Reading the takes: {done} done, {left} to go (about {time})", done=f"{j.finished:,}", left=f"{left:,}", time=FC.spoken(secs)) if secs
                                  else TX.tr("Reading the takes: {done} done, {left} to go", done=f"{j.finished:,}", left=f"{left:,}"))
        elif j.failed:
            self.progress.setText(TX.trn("{n} file couldn't be read: {why}", "{n} files couldn't be read: {why}", len(j.failed), why=j.failed[-1][1]))
        else:
            self.progress.setText("")
        self.say_search()

    def set_picture(self, pic, jpg):
        if not jpg:
            return
        pm = QtGui.QPixmap()
        pm.loadFromData(jpg)
        k = pic.devicePixelRatioF()
        pm = pm.scaled(int(PICTURE * k), int(PICTURE * k), QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding, QtCore.Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(k)
        pic.setPixmap(pm)

    def make_pictures(self, ps):
        """Each listed character's picture asked of the engine, on a thread, the most seen
        first: the one it has (the bigger one if it was made, else the small one kept
        with a take), then the bigger one made for each that has none yet; each shows in
        the list as it comes."""
        e = self.ctx.engine
        want = [p["id"] for p in ps if p["id"] not in self.pictured and not self.jpgs.get(p["id"], (None, False))[1]]
        if not want or self.picturing:
            return
        self.picturing = True

        def run():
            mine = None
            try:
                mine = CH.aside(e)
                for big in (False, True):  # first what there is, quickly; then each bigger one made
                    for pid in want:
                        if getattr(self, "closed", False):
                            return
                        if big and self.jpgs.get(pid, (None, False))[1]:
                            continue
                        try:
                            if big:
                                self.pictured.add(pid)  # tried once a session, made or not
                                if not mine.make_person_picture(pid):
                                    continue
                            jpg, is_big = mine.person_picture(pid)
                            if jpg:
                                self.jpgs[pid] = (jpg, is_big)
                                self.pictures.made.emit(pid)
                        except Exception:  # noqa: BLE001  (a take gone: the picture there is stays)
                            pass
            except Exception:  # noqa: BLE001  (no engine to ask)
                pass
            finally:
                if mine is not None:
                    try:
                        mine.close()
                    except Exception:  # noqa: BLE001
                        pass
                self.picturing = False
        threading.Thread(target=run, daemon=True, name="character pictures").start()

    def picture_made(self, pid):
        pic = getattr(self, "pics", {}).get(pid)
        if pic is None or getattr(self, "closed", False):
            return
        try:
            self.set_picture(pic, (self.jpgs.get(pid) or (None, False))[0])
        except RuntimeError:  # the row was made again meanwhile
            pass

    def changed(self, pid, **fields):
        CH.change(self.ctx.engine, pid, **fields)
        self.later()

    # The search.

    def asked(self):
        """The search as the form has it: find()'s arguments."""
        scenes = [s.strip() for s in self.scene.text().replace(";", ",").split(",") if s.strip()]
        return {"who": self.chosen(), "mode": self.mode, "scenes": scenes, "shots": [s for s in CH.LIST if s in self.shots], "reframes": self.reframes,
                "camera": self.camera if self.chosen() else ""}

    def say_search(self):
        a = self.asked()
        try:
            said = CH.describe(self.ctx.engine, a["who"], a["shots"], a["scenes"], a["reframes"], a["camera"], a["mode"])
        except Exception:  # noqa: BLE001  (no project)
            said = ""
        self.asking.setText(TX.tr("Find: {what}", what=said))
        self.mode_seg.setEnabled(len(a["who"]) > 1)
        self.camera_seg.setEnabled(bool(a["who"]))

    def keep_search(self):
        a = self.asked()
        try:
            self.ctx.engine.set_preference(SEARCH_PREF, {k: a[k] for k in ("shots", "scenes", "camera", "mode", "reframes")})
        except Exception:  # noqa: BLE001
            pass
        self.say_search()

    def set_shots(self, _v=None):
        self.shots = list(self.size_seg.value() or []) + list(self.more_seg.value() or [])
        self.keep_search()

    def set_camera(self, v):
        self.camera = v
        self.keep_search()

    def set_mode(self, v):
        self.mode = v
        self.keep_search()

    def set_reframes(self, on):
        self.reframes = bool(on)
        self.keep_search()

    @registry.panel_action("characters.find", "Find footage by character, scene and shot")
    def find(self, **asked):
        """The takes that match the Characters panel's search (who is chosen in its list,
        the scene, the kind of shot, Reframes, seen, speaking or off camera), opened as a
        panel of their own that lasts while it is open: each take whole, marked round its
        first match. The results come when the takes have been looked through."""
        if self.busy:
            return
        a = dict(self.asked(), **asked)
        self.keep_search()
        self.busy = True
        self.find_button.setEnabled(False)
        self.progress.setText(TX.tr("Looking through the takes…"))
        self.look_timer.start()
        e = self.ctx.engine

        def run():
            mine = None
            try:
                mine = CH.aside(e)
                got = CH.find(mine, **a)
            except Exception as ex:  # noqa: BLE001
                got = f"{type(ex).__name__}: {ex}"
            finally:
                if mine is not None:
                    try:
                        mine.close()
                    except Exception:  # noqa: BLE001
                        pass
            try:
                self.events.done.emit(got)
            except RuntimeError:  # the panel closed while it looked: nobody to tell
                pass
        threading.Thread(target=run, name="characters find", daemon=True).start()

    def look(self):
        """How far the engine has got working out the takes' shots, while a find runs."""
        got = getattr(self.ctx._shell, "looking", None)
        if not self.busy or getattr(self, "closed", False):
            self.look_timer.stop()
        elif got and got[0] == "shots" and got[2]:
            self.events.progress.emit(got[1], got[2])

    def reading(self, k, n):
        if self.busy and n:
            self.progress.setText(TX.trn("Working out the shots of {takes} take: {done} done", "Working out the shots of {takes} takes: {done} done", n, takes=f"{n:,}", done=f"{k:,}"))

    def looked(self, got):
        self.busy = False
        self.look_timer.stop()
        if getattr(self, "closed", False):
            return
        self.find_button.setEnabled(True)
        self.progress.setText("")
        if isinstance(got, str):
            self.say(TX.tr("Couldn't look: {problem}", problem=got), "warn")
            return
        if not got["takes"]:
            said = [TX.tr("Nothing found for {label}.", label=got["label"])]
            if got["unread"]:
                said.append(TX.trn("{takes} take there haven't been read for faces yet.", "{takes} takes there haven't been read for faces yet.", got["unread"], takes=f"{got['unread']:,}"))
            elif not got["read"]:
                said.append(TX.tr("No take there has been read for faces: Find faces in every take."))
            self.say(" ".join(said))
            return
        self.say("")
        CH.show(self.ctx._shell, got, next_to=self.ctx.panel["id"])
        self.fill()

    # In the sequence.

    def cut_folded(self, open_):
        if open_:
            self.now_at = None
            self.say_now()
            self.now_timer.start()
        else:
            self.now_timer.stop()

    def say_now(self):
        """Who is on screen at the record monitor's playhead (asked again only when it has
        moved, and not while it plays: the picture comes first)."""
        if getattr(self, "closed", False):
            self.now_timer.stop()
            return
        st = self.ctx.monitors["record"]
        if not st.sequence:
            self.now.setText(TX.tr("No sequence is in the record monitor."))
            return
        at = (st.sequence, st.frame)
        if st.moving or at == self.now_at:
            return
        self.now_at = at
        try:
            got = CH.on_screen(self.ctx.engine, st.sequence, st.frame * st.frame_flicks())
        except Exception:  # noqa: BLE001
            got = None
        if got is None:
            self.now.setText(TX.tr("At the playhead: no take whose faces were found."))
            return
        kind = " · ".join(x for x in (TX.tr(CH.SHOT_NAMES[got["size"]]) if got["size"] else "", TX.tr(CH.SHOT_NAMES[got["count"]]) if got["count"] != "single" or not got["size"] else "") if x)
        self.now.setText(TX.tr("At the playhead: {people} · {kind}", people=", ".join(got["people"]), kind=kind) if got["people"] else TX.tr("At the playhead: no one · {kind}", kind=kind))

    @registry.panel_action("characters.screen_time", "Work out each character's screen time in the sequence")
    def screen_time(self):
        """How long each character is on screen, and how long each speaks, in the record
        monitor's sequence: shown in the Characters panel's In the sequence. Gives
        [{"name", "seen", "speaks"}] in seconds, the most seen first."""
        st = self.ctx.monitors["record"]
        if not st.sequence:
            self.ctx.tip(TX.tr("Load a sequence in the record monitor first"), self.times_button)
            return []
        try:
            rows = CH.screen_time(self.ctx.engine, st.sequence)
        except Exception as ex:  # noqa: BLE001
            self.times.setText(TX.tr("Couldn't work it out: {problem}", problem=ex))
            return []
        clock = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"  # noqa: E731
        self.times.setText("\n".join(TX.tr("{name}: on screen {seen}, speaks {speaks}", name=r["name"], seen=clock(r["seen"]), speaks=clock(r["speaks"])) for r in rows)
                           or TX.tr("No character is in it (or its takes weren't read for faces)."))
        self.cut.set_open(True)
        self.cut_folded(True)
        return rows

    # Menus.

    def more_menu(self, at):
        m = M.Menu(self.ctx, "characters.panel", TX.tr("Characters"), help="panel/people", parent=self.list)
        self.entries(m, None)
        m.exec(at)
        return True

    def menu(self, pos):
        it = self.list.itemAt(pos)
        pid = it.data(QtCore.Qt.ItemDataRole.UserRole) if it is not None else None
        e = self.ctx.engine
        me = next((p for p in FC.people(e)["people"] if p["id"] == pid), None)
        m = M.Menu(self.ctx, "people.person" if me else "characters.panel", me["name"] if me else TX.tr("Characters"), help="panel/people", parent=self.list, own=True)
        self.entries(m, me)
        m.exec(self.list.viewport().mapToGlobal(pos))

    def entries(self, m, me):
        e = self.ctx.engine
        if me is not None:
            pid = me["id"]
            m.do(TX.tr("Find their takes"), lambda: self.find(who=[pid]))
            n = len(CH.voice_takes(e, pid)) if me.get("standing", "character") == "character" else 0
            m.do(TX.trn("Name their voice in {n} take", "Name their voice in {n} takes", n) if n else TX.tr("Name their voice"), lambda: self.name_voice(pid),
                 why=None if n else TX.tr("no unnamed speaker talks mostly while they alone are in the shot"))
            script = m.sub(TX.tr("Name from the script"))
            for n_ in getattr(self, "from_script", [])[:30]:
                script.do(n_, lambda n_=n_: self.changed(pid, name=n_))
            if not getattr(self, "from_script", []):
                script.none(TX.tr("No script brought in (the Page panel), or every name given"))
            m.sep()
            same = m.sub(TX.tr("Same person as"))
            others = [p for p in CH.characters(e) if p["id"] != pid]
            for p in others:
                same.do(p["name"], lambda keep=p["id"]: self.merge(keep, pid))
            if not others:
                same.none()
            out = me.get("standing", "character") != "character"  # (an occasional face, or marked: either is made a character)
            m.do(TX.tr("Not a character"), lambda: self.changed(pid, hidden=not out), checked=out)
            m.sep()
        # The cast kept to who matters: several at once.
        m.command("characters.not_characters")
        m.command("characters.only_chosen")
        m.command("characters.fewer_takes")
        m.sep()
        m.command("characters.find")
        m.command("characters.screen_time")
        m.command("people.find_all")
        m.do(TX.tr("Show occasional faces and those marked not a character"), self.toggle_everyone, checked=self.everyone)
        m.command("characters.rule")

    def named(self, who):
        """The ids of `who` (names, whatever their capitals, or ids), among everyone
        found: those marked not a character too."""
        every = CH.characters(self.ctx.engine, everyone=True)
        by = {p["name"].strip().casefold(): p["id"] for p in every}
        ids = {p["id"] for p in every}
        return [i for i in (by.get(w.strip().casefold()) if isinstance(w, str) else (w if w in ids else None) for w in who) if i is not None]

    @registry.panel_action("characters.not_characters", "Mark the chosen not characters")
    def not_characters(self, who=None, hide=None):
        """Everyone chosen in the Characters panel's list (or `who`: names or ids) marked
        Not a character, at once: crew, extras, faces in the crowd. They drop out of the
        list and every search; Show occasional faces and those marked not a character brings them into view,
        and the same command on ones already marked makes them characters again. With
        `hide` true it only ever marks them (the Delete key), false only unmarks."""
        e = self.ctx.engine
        pids = self.named(who) if who else self.chosen()
        if not pids:
            self.ctx.tip(TX.tr("Choose characters in the list first (Ctrl+click or Shift+click for several)"), self.list)
            return 0
        out = {p["id"] for p in CH.characters(e, everyone=True) if p.get("standing", "character") != "character"}
        n = CH.set_hidden(e, pids, not all(p in out for p in pids) if hide is None else bool(hide))
        self.later()
        return n

    @registry.panel_action("characters.only_chosen", "Keep only the chosen as characters")
    def only_chosen(self, who=None):
        """The main cast kept: everyone found but those chosen in the Characters panel's
        list (or `who`: names or ids) is marked Not a character, and the chosen are
        characters. Asked first. Any of them is made a character again from Show those
        marked not a character."""
        e = self.ctx.engine
        keep = set(self.named(who)) if who else set(self.chosen())
        if not keep:
            self.ctx.tip(TX.tr("Choose the main cast in the list first (Ctrl+click or Shift+click for several)"), self.list)
            return 0
        rest = [p["id"] for p in CH.characters(e) if p["id"] not in keep]
        if not who and rest and self.ctx.ask(f"Keep {len(keep)} as the characters, and mark the other {len(rest)} not a character?\n\n"
                                             "They drop out of the list and every search. Show occasional faces and those marked not a character brings them into view to change back.",
                                             {"keep": "Keep only these"}) != "keep":
            return 0
        n = e.set_character(sorted(keep), hidden=False, only=True)
        self.later()
        return n

    @registry.panel_action("characters.rule", "Who is a character…")
    def rule(self, share=None, takes=None):
        """The project's rule for who is a character and who an occasional face: seen at
        least `share` percent as often as the most seen person, in at least `takes`
        takes. From a menu it opens Settings at the rule, which says how it works and
        what it comes to; a script gives either number. The rule as it then is."""
        if share is None and takes is None:
            from .. import settings
            settings.open_settings(self.ctx, area="Project", find="A character is")  # not text
            return self.ctx.engine.characters().get("rule")
        got = self.ctx.engine.set_character_rule(share=share, takes=takes)
        self.later()
        self.ctx.say(TX.trn("{n} character by the rule ({were} before)", "{n} characters by the rule ({were} before)", got["characters"], were=got["were"]))
        return got["rule"]

    @registry.panel_action("characters.fewer_takes", "Mark those in fewer than so many takes not characters…")
    def fewer_takes(self, takes=None):
        """Everyone found in fewer than `takes` takes marked Not a character: the quick
        way down to the main cast, who are in many takes where crew and extras are in a
        few. Asked for the number, saying as it changes how many it would mark and how
        many it would keep (a script gives `takes` and nothing is asked). Those already
        named are marked like anyone else; any is made a character again from Show those
        marked not a character. How many were marked."""
        e = self.ctx.engine
        ps = CH.characters(e)
        if not ps:
            self.ctx.tip(TX.tr("No characters found yet"), self.list)
            return 0
        most = max(len(p.get("media") or []) for p in ps)
        if takes is None:
            d = QtWidgets.QInputDialog(self.list.window())
            d.setWindowTitle(TX.tr("Not characters: in few takes"))
            d.setInputMode(QtWidgets.QInputDialog.InputMode.IntInput)
            d.setIntRange(1, most + 1)
            d.setOkButtonText(TX.tr("Mark them"))

            def said(n):
                m = e.set_character(fewer_takes=n, dry_run=True)
                d.setLabelText(TX.tr("Mark everyone in fewer than this many takes not a character.\n"
                                     "{marked} of {total} would be marked, {kept} kept (the most seen is in {most} takes).", marked=m, total=len(ps), kept=len(ps) - m, most=most))
            d.intValueChanged.connect(said)
            start = min(max(int(self.ctx.engine.preferences(FEWER_PREF).get(FEWER_PREF) or 5), 1), most + 1)
            d.setIntValue(start)
            said(start)
            if d.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return 0
            takes = d.intValue()
            e.set_preference(FEWER_PREF, takes)
        n = e.set_character(fewer_takes=int(takes))
        self.later()
        self.ctx.say(TX.tr("{count} marked not a character: in fewer than {takes} takes", count=n, takes=int(takes)))
        return n

    def toggle_everyone(self):
        self.everyone = not self.everyone
        try:
            self.ctx.engine.set_preference(EVERYONE_PREF, self.everyone)
        except Exception:  # noqa: BLE001
            pass
        self.fill()

    def name_voice(self, pid):
        n = CH.name_voice(self.ctx.engine, pid)
        name = FC.names(self.ctx.engine).get(pid, "them")
        self.ctx.say(TX.trn("{name}'s voice named in {n} take", "{name}'s voice named in {n} takes", n, name=name) if n else TX.tr("No speaker to name as {name}", name=name))

    def merge(self, keep, gone):
        try:
            FC.merge(self.ctx.engine, keep, gone)
        except RuntimeError as ex:  # the engine says why not
            self.ctx.say(str(ex))
        self.fill()

    def on_event(self, event):
        if event.HasField("project"):
            self.later()

    def close(self):
        self.closed = True
        self.now_timer.stop()
        self.look_timer.stop()
