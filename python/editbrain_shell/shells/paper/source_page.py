"""Paper's source page (docs/second-shells.md, Paper): under the source picture, the
source clip with its in, out and length, then the lines of one view:

- Script: the project's script (pages.py), a scene's lines; a line chosen lists the
  takes that say it (the engine's passes, GetSceneTakes), each loaded marked round the line.
- Transcripts: a bin's clips as their words (wordview.Words), each under its clip's
  name, for footage with no script. Choosing words loads their clip marked round them;
  a click on a clip's name loads it.
- Take: the source clip's words (wordview.Words). Choosing words marks round them,
  padded as Mark in and out pad them; a double-click goes to the word.
- Readings: every take saying the words chosen on the cut page, or with none chosen
  there the words between the record marks (the engine's FindReadings, which
  performances.py asks: the Performances panel's search), grouped by setup, and which
  of the two it lists. It follows the cut page's choice while it shows; the takes are
  read on a thread. The arrows move down the list, loading each marked round its words.
  Try puts it in the cut in place of the cut's own, lined up by its sound, as a preview
  the record monitor plays; Keep makes it one undo step, Back drops it. Picture, Sound or
  both (the gutter) says what changes.
- Bin: a bin's clips; a click loads one.
- Words: the project searched by what is said; a hit loads its clip marked round it.
- Characters: the project's characters; one chosen lists the shots they are in, each
  loaded marked; and who is on the record monitor now, and how big."""

import threading

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX
from ... import transcripts as TS

from ... import characters as CH
from ... import controls as C
from ... import menus as M
from ... import pages as P
from ... import performances as PF
from ... import wordview as WV
from ... import words as W

KIND = "paper.source"
VIEWS = [("script", TX.tr_later("Script")), ("transcripts", TX.tr_later("Transcripts")), ("take", TX.tr_later("Take")), ("readings", TX.tr_later("Readings")),
         ("bin", TX.tr_later("Bin")), ("words", TX.tr_later("Words")), ("people", TX.tr_later("Characters"))]
SOURCE_VIEW = "paper.source_view"  # preference: which view
F = 705_600_000
# Which words Readings lists the takes of, as its line over the list says it.
READINGS_OF = {"chosen": TX.tr_later("Every take saying the words chosen on the cut page"),
               "marked": TX.tr_later("Every take saying the words between the record marks (none are chosen on the cut page)")}
NO_WORDS = TX.tr_later("Choose words on the cut page, or mark in and out round words in the cut: every take that says them is listed here.")


def load(ctx, clip, i=None, o=None):
    """The clip into the source monitor, marked i to o (clip flicks) when given."""
    e = ctx.engine
    e.set_monitor("source")
    e.play_clip(clip, start_at=i or 0)
    if i is not None and o is not None:
        e.set_marks(clip, i, o)


class Rows(QtWidgets.QStyledItemDelegate):
    """A list's rows a row tall at least (the theme's `row_h`), taller where a line wraps."""

    def __init__(self, parent, tall):
        super().__init__(parent)
        self.tall = tall

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        return QtCore.QSize(s.width(), max(s.height(), self.tall))


def clip_list(ctx):
    w = QtWidgets.QListWidget()
    w.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    w.setWordWrap(True)
    w.setItemDelegate(Rows(w, int(ctx.theme.size("row_h"))))
    return w


class Take(QtWidgets.QWidget):
    """The source clip's words, the owner the shared word view asks."""

    def __init__(self, page):
        super().__init__()
        self.page, self.ctx = page, page.ctx
        self.rows, self.trs, self.chosen, self.anchor, self.cursor = [], {}, set(), None, None
        self.playing, self.found, self.cadence, self.clip = None, set(), True, 0
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.view = WV.Words(self)
        sc = QtWidgets.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sc.setWidget(self.view)
        v.addWidget(sc)

    @property
    def empty_text(self):
        return TX.tr("Load a clip into the source monitor: its words show here.") if not self.clip else TX.tr("This clip isn't transcribed yet (Clip ▸ Transcript and faces).")

    def read(self, clip):
        self.clip, self.rows, self.trs, self.chosen, self.anchor = clip, [], {}, set(), None
        try:
            got = W.of_clip(self.ctx.engine, clip) if clip else None
        except Exception:  # noqa: BLE001  (a clip gone with an undo)
            got = None
        if got:
            media, tr, rows = got
            self.rows, self.trs = rows, {media: tr}
        self.view.lay_out()

    def head_text(self, r):
        return ""

    def choose(self, rows, anchor, cursor=None):
        self.chosen, self.anchor, self.cursor = set(rows), anchor, anchor if cursor is None else cursor
        self.view.update()
        if self.chosen and self.clip:
            try:
                i, o = W.bounds(self.ctx.engine, {"clip": self.clip}, min(self.chosen), max(self.chosen))
                self.ctx.engine.set_marks(self.clip, i, o)
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    def go(self, n):
        st = self.ctx.monitors["source"]
        try:
            self.ctx.engine.set_monitor("source")
            self.ctx.engine.seek_frame(self.rows[n]["start"] // st.frame_flicks())
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    def word_tip(self, n):
        st = self.ctx.monitors["source"]
        return st.timecode(self.rows[n]["start"] // st.frame_flicks())

    def menu(self, at):
        m = M.Menu(self.ctx, "paper.take", TX.tr("Take"), help="panel/paper.source", own=True)
        m.command("editbrain.splice_in")
        m.command("editbrain.overwrite")
        m.exec(at)


class Transcripts(QtWidgets.QWidget):
    """A bin's clips as their words, each under its clip's name: the owner the shared
    word view asks. Words are chosen within one clip (the clip of the word the choosing
    began on), which is loaded into the source monitor marked round them."""

    @property
    def empty_text(self):
        return TX.tr("No clip in this bin is transcribed yet (Clip ▸ Transcript and faces).")

    def __init__(self, page):
        super().__init__()
        self.page, self.ctx = page, page.ctx
        self.rows, self.trs, self.chosen, self.anchor, self.cursor = [], {}, set(), None, None
        self.playing, self.found, self.cadence = None, set(), True
        self.names = {}  # clip: its name
        self.loading = None  # the clip it loaded, until the source monitor says it has it
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.bins = QtWidgets.QComboBox()
        v.addWidget(self.bins)
        self.view = WV.Words(self)
        sc = QtWidgets.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sc.setWidget(self.view)
        v.addWidget(sc, 1)

    def read(self, clips):
        """`clips` ([(id, name)]): the words of those transcribed, a row a word:
        GetWords' rows with "item" (the clip, which the word view heads its words by)
        and "word" (its number among the clip's words)."""
        self.rows, self.trs, self.names, self.chosen, self.anchor, self.cursor = [], {}, {}, set(), None, None
        e = self.ctx.engine
        for clip, name in clips:
            try:
                got = W.of_clip(e, clip)
            except Exception:  # noqa: BLE001  (a clip gone with an undo)
                got = None
            if not got:
                continue
            media, tr, rows = got
            self.trs[media] = tr
            self.names[clip] = name
            self.rows += [{**r, "item": clip, "word": k} for k, r in enumerate(rows)]
        self.view.lay_out()

    def head_text(self, r):
        return self.names.get(r["item"], "")

    def load(self, clip, i=None, o=None):
        """The clip into the source monitor (marked i to o), or only marked when it is there."""
        if self.page.clip == clip or self.loading == clip:
            if i is not None:
                self.ctx.engine.set_marks(clip, i, o)
            return
        load(self.ctx, clip, i, o)
        self.loading = clip

    def choose(self, rows, anchor, cursor=None):
        clip = self.rows[anchor]["item"] if anchor is not None and anchor < len(self.rows) else None
        rows = {n for n in rows if self.rows[n]["item"] == clip}
        was, self.chosen, self.anchor, self.cursor = self.chosen, rows, anchor, anchor if cursor is None else cursor
        self.view.update()
        if not rows or (rows == was and clip in (self.page.clip, self.loading)):
            return  # a drag still inside the same words asks the engine nothing
        try:
            i, o = W.bounds(self.ctx.engine, {"clip": clip}, self.rows[min(self.chosen)]["word"], self.rows[max(self.chosen)]["word"])
            self.load(clip, i, o)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    def press_head(self, n):
        """A click on a clip's name: the clip loaded, its marks as they were."""
        self.chosen, self.anchor, self.cursor = set(), None, None
        self.view.update()
        try:
            self.load(self.rows[n]["item"])
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    def go(self, n):
        r = self.rows[n]
        try:
            self.ctx.engine.set_monitor("source")
            self.ctx.engine.play_clip(r["item"], start_at=r["start"])
            self.loading = r["item"]
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    def word_tip(self, n):
        r = self.rows[n]
        return f"{self.names.get(r['item'], '')} · {r['start'] / F:.1f} s in"

    def menu(self, at):
        m = M.Menu(self.ctx, "paper.transcripts", TX.tr("Transcripts"), help="panel/paper.source", own=True)
        m.command("editbrain.splice_in")
        m.command("editbrain.overwrite")
        m.exec(at)


class Found(QtCore.QObject):
    """How the thread that read the takes for readings hands the shell's thread what it found."""

    done = QtCore.Signal(int, object)  # which asking, (the readings, how many not judged) or what went wrong


@registry.panel(KIND, "Source page")
class SourcePage(registry.Panel):
    """The source picture's clip and marks, then the lines of one view."""

    keys = {"arrowdown": "paper.next_reading", "arrowup": "paper.previous_reading",
            "enter": "paper.keep_reading", "return": "paper.keep_reading", "escape": "paper.back_reading",
            ",": "paper.end_earlier", ".": "paper.end_later", "shift+,": "paper.start_earlier", "shift+.": "paper.start_later",
            "m": "paper.end_earlier_10", "/": "paper.end_later_10", "shift+m": "paper.start_earlier_10", "shift+/": "paper.start_later_10"}

    def build(self):
        try:
            self.view_name = self.ctx.engine.preferences(SOURCE_VIEW).get(SOURCE_VIEW) or "take"
        except Exception:  # noqa: BLE001
            self.view_name = "take"
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        sp = int(self.ctx.theme.size("space_3"))
        v.setContentsMargins(sp, sp, sp, 0)
        v.setSpacing(int(self.ctx.theme.size("space_2")))
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        self.banner_box = QtWidgets.QVBoxLayout()
        v.addLayout(self.banner_box)
        self.banner = None
        self.stack = QtWidgets.QStackedWidget()
        v.addWidget(self.stack, 1)
        self.pages = {}
        # Script: scenes, a scene's lines, the takes saying the line chosen.
        s = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(s)
        sl.setContentsMargins(0, 0, 0, 0)
        self.scene_list, self.line_list, self.take_list = clip_list(self.ctx), clip_list(self.ctx), clip_list(self.ctx)
        for x in (self.scene_list, self.line_list, self.take_list):
            sl.addWidget(x, 1 if x is not self.scene_list else 0)
        self.scene_list.setMaximumHeight(int(self.ctx.theme.size("row_h")) * 5)
        self.scene_list.currentRowChanged.connect(self.scene_chosen)
        self.line_list.currentRowChanged.connect(self.line_chosen)
        self.take_list.itemClicked.connect(lambda it: self.load_item(it))
        self.pages["script"] = s
        # Transcripts: a bin chosen, its clips' words.
        self.transcripts = Transcripts(self)
        self.transcripts_bins = self.transcripts.bins
        self.transcripts_bins.currentIndexChanged.connect(lambda _i: self.fill_bin("transcripts"))
        self.pages["transcripts"] = self.transcripts
        # Bin: a bin chosen, its clips.
        b = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(b)
        bl.setContentsMargins(0, 0, 0, 0)
        self.bin_bins = QtWidgets.QComboBox()
        self.bin_list = clip_list(self.ctx)
        self.bin_bins.currentIndexChanged.connect(lambda _i: self.fill_bin("bin"))
        self.bin_list.itemClicked.connect(lambda it: self.load_item(it))
        bl.addWidget(self.bin_bins)
        bl.addWidget(self.bin_list, 1)
        self.pages["bin"] = b
        self.take = Take(self)
        self.pages["take"] = self.take
        # Readings.
        r = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(r)
        rl.setContentsMargins(0, 0, 0, 0)
        self.reading_from = QtWidgets.QLabel()  # which words it lists the takes of (READINGS_OF)
        self.reading_from.setWordWrap(True)
        self.reading_from.hide()  # until there are words to list the takes of
        rl.addWidget(self.reading_from)
        camera, shots, who = PF.filters(self.ctx.engine)
        self.camera_seg = C.Segmented(self.ctx, [("both", TX.tr("Anyone")), ("on", TX.tr("On camera")), ("off", TX.tr("Off camera"))], camera,
                                      on_change=lambda v: self.set_filter(PF.CAMERA_PREF, v))
        self.camera_seg.setToolTip(TX.tr(PF.CAMERA_TIP))
        self.shot_seg = C.Segmented(self.ctx, [(k, TX.tr(short)) for k, _n, short in CH.SIZES], set(shots), multi=True,
                                    on_change=lambda v: self.set_filter(PF.SHOTS_PREF, sorted(v)))
        self.shot_seg.setToolTip(TX.tr("Only readings in these sizes of shot; none chosen: any"))
        self.who_box = QtWidgets.QComboBox()
        self.who_box.setToolTip(TX.tr("Only readings with this character in the shot"))
        self.who_box.currentIndexChanged.connect(lambda _i: self.set_filter(PF.WHO_PREF, self.who_box.currentData() or ""))
        self.who_now = who
        # Each as wide as what it holds, from the left (the Performances panel's rows).
        for filters in ((self.camera_seg,), (self.shot_seg,), (C.dim(QtWidgets.QLabel(TX.tr("In the shot"))), self.who_box)):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(int(self.ctx.theme.size("space_3")))
            for x in filters:
                row.addWidget(x)
            row.addStretch(1)
            rl.addLayout(row)
        self.reading_count = QtWidgets.QLabel()
        self.reading_count.setWordWrap(True)
        C.dim(self.reading_count)
        rl.addWidget(self.reading_count)
        self.reading_list = clip_list(self.ctx)
        self.reading_list.currentRowChanged.connect(self.reading_moved)
        rl.addWidget(self.reading_list, 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(C.Button(self.ctx, TX.tr("Try in the cut"), command="paper.try_reading"))
        rl.addLayout(row)
        self.pages["readings"] = r
        self.readings, self.unread, self.got, self.trying = [], (0, 0), None, None
        self.rows_of = []  # the reading of each row of the list, None for a heading
        self.readings_of = None  # "chosen" (on the cut page) or "marked" (the record marks): whose readings
        self.scope = "scene"
        self.asked, self.busy, self.step_after = 0, False, False  # the takes are read on a thread: the last asking's answer is shown
        self.found = Found()
        self.found.done.connect(self.found_readings)
        # The record marks moved with no words chosen on the cut page: read once they rest.
        self.marks_timer = QtCore.QTimer(singleShot=True, interval=300)
        self.marks_timer.timeout.connect(self.read_readings)
        # Words.
        wd = QtWidgets.QWidget()
        wl = QtWidgets.QVBoxLayout(wd)
        wl.setContentsMargins(0, 0, 0, 0)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText(TX.tr("Words said, across the project"))
        self.search.returnPressed.connect(self.find_words)
        self.hits = clip_list(self.ctx)
        self.hits.itemClicked.connect(lambda it: self.load_item(it))
        wl.addWidget(self.search)
        wl.addWidget(self.hits, 1)
        self.pages["words"] = wd
        # People.
        pe = QtWidgets.QWidget()
        pl = QtWidgets.QVBoxLayout(pe)
        pl.setContentsMargins(0, 0, 0, 0)
        self.now_on = QtWidgets.QLabel()
        self.now_on.setWordWrap(True)
        C.dim(self.now_on)
        self.people, self.shots = clip_list(self.ctx), clip_list(self.ctx)
        self.people.setMaximumHeight(int(self.ctx.theme.size("row_h")) * 6)
        self.people.currentRowChanged.connect(self.person_chosen)
        self.shots.itemClicked.connect(lambda it: self.load_item(it))
        pl.addWidget(self.now_on)
        pl.addWidget(self.people)
        pl.addWidget(self.shots, 1)
        self.pages["people"] = pe
        for k, _t in VIEWS:
            self.stack.addWidget(self.pages[k])
        self.clip, self.filled = 0, set()
        QtCore.QTimer.singleShot(0, self.follow)
        QtCore.QTimer.singleShot(0, self.show_view)
        return w

    def header(self):
        self.views = C.Segmented(self.ctx, [(k, TX.tr(title)) for k, title in VIEWS], self.view_name, on_change=self.set_view)
        return self.views

    def set_view(self, name):
        self.view_name = name
        self.views.set_value(name)
        try:
            self.ctx.engine.set_preference(SOURCE_VIEW, name)
        except Exception:  # noqa: BLE001
            pass
        self.show_view()

    def show_view(self):
        self.stack.setCurrentWidget(self.pages[self.view_name])
        if self.view_name not in self.filled:
            self.filled.add(self.view_name)
            try:
                {"script": self.fill_scenes, "transcripts": lambda: self.fill_bins("transcripts"), "bin": lambda: self.fill_bins("bin"),
                 "people": self.fill_people}.get(self.view_name, lambda: None)()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("Source page: {problem}", problem=ex))
        if self.view_name == "people":
            self.show_on_screen()
        if self.view_name == "readings":
            self.read_readings()

    # The source clip and its marks.

    def follow(self):
        st = self.ctx.monitors["source"]
        clip = 0 if st.sequence else st.target
        if clip != self.clip:
            self.clip = clip
            self.transcripts.loading = None
            self.take.read(clip)
        self.show_info()

    def show_info(self):
        st = self.ctx.monitors["source"]
        if not self.clip:
            self.info.setText(TX.tr("No clip in the source monitor."))
            return
        try:
            name = self.ctx.engine.object(self.clip)["props"].get("editbrain.name") or f"clip {self.clip}"
            i, o = self.ctx.engine.marks(self.clip)
        except Exception:  # noqa: BLE001
            return
        ff = st.frame_flicks()
        bits = [name]
        if i is not None:
            bits.append(f"in {st.timecode(i // ff)}")
        if o is not None:
            bits.append(f"out {st.timecode(o // ff - 1)}")  # the last frame in, as the monitor above says it
        if i is not None and o is not None:
            bits.append(f"{(o - i) / F:.1f} s")
        self.info.setText(" · ".join(bits))

    def on_event(self, event):
        if event.HasField("transport"):
            self.follow()
            if self.view_name == "people":
                self.show_on_screen()
        elif event.HasField("view") and event.view.key.startswith("editbrain.mark"):
            self.show_info()
            if self.view_name == "readings" and self.readings_of != "chosen":
                self.marks_timer.start()
        elif event.HasField("project"):
            self.filled.discard("bin")
            self.filled.discard("transcripts")

    def load_item(self, it):
        d = it.data(QtCore.Qt.ItemDataRole.UserRole)
        if not d:
            return
        try:
            load(self.ctx, d["clip"], d.get("in"), d.get("out"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    @staticmethod
    def add(lst, text, data=None, heading=False):
        it = QtWidgets.QListWidgetItem(text)
        if data is not None:
            it.setData(QtCore.Qt.ItemDataRole.UserRole, data)
        if heading:
            it.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            f = it.font()
            f.setBold(True)
            it.setFont(f)
        lst.addItem(it)
        return it

    # Script.

    def fill_scenes(self):
        self.scene_list.clear()
        self.script = P.the_script(self.ctx.engine)
        self.parsed = P.scenes_of(self.script) if self.script else []
        if not self.parsed:
            self.add(self.scene_list, TX.tr("No script in this project: load it from the Page (the tool strip's Page)."), heading=True)
            return
        for sc in self.parsed:
            self.add(self.scene_list, f"{sc.get('number') or ''}  {sc.get('heading') or ''}".strip())

    def scene_chosen(self, k):
        self.line_list.clear()
        self.take_list.clear()
        if not self.parsed or k < 0 or k >= len(self.parsed):
            return
        sc = self.parsed[k]
        self.scene_key = P.scene_key(sc, k)
        self.lines = [ln for ln in sc.get("lines") or [] if ln.get("kind") in ("dialogue", "action")]
        for ln in self.lines:
            self.add(self.line_list, f"{ln['who']}: {ln['text']}" if ln.get("who") else ln["text"])

    def line_chosen(self, k):
        """The takes saying the line, best first, each marked round it."""
        self.take_list.clear()
        if k < 0 or not getattr(self, "lines", None):
            return
        e = self.ctx.engine
        all_lines = P.lines_of(self.script, self.scene_key)
        want = self.lines[k]
        ln = next((n for n, x in enumerate(all_lines) if x is want or (x.get("text") == want.get("text") and x.get("who") == want.get("who"))), None)
        takes, _ = P.scene_takes(e, self.scene_key)
        if not takes:
            self.add(self.take_list, TX.tr("No takes in this scene yet: add them on the Page."), heading=True)
            return
        if any(t["words"] and t["passes"] is None for t in takes):
            # Not lined up yet: the engine is lining them up by itself, waited for here.
            try:
                e.wait_line_up(timeout=20)
            except Exception:  # noqa: BLE001
                pass
            takes, _ = P.scene_takes(e, self.scene_key)
        from ... import page_grid as G
        found = []
        for t in takes:
            clip = t["clip"]
            best = G.best_reading(t, ln) if ln is not None else None
            said = (best or {}).get("lines", {}).get(ln) if best else None
            if said and said.get("status") not in (None, "missing"):
                try:
                    i, o = W.bounds(e, {"clip": clip}, said["first"], said["last"])
                except Exception:  # noqa: BLE001
                    i, o = None, None
                found.append((said.get("status") != "said", t["name"] or f"clip {clip}", {"clip": clip, "in": i, "out": o}, said.get("status")))
        found.sort(key=lambda x: (x[0], x[1]))
        for _, name, d, status in found:
            self.add(self.take_list, f"{name} · {status}", d)
        if not found:
            self.add(self.take_list, TX.tr("No take says this line."), heading=True)

    # Transcripts and Bin.

    def fill_bins(self, name):
        combo = getattr(self, f"{name}_bins")
        combo.blockSignals(True)
        combo.clear()
        for o in self.ctx.engine.objects(kinds=["editbrain.bin"]):
            props = o.get("props") or {}
            if props.get("editbrain.scene_of"):
                continue
            combo.addItem(props.get("editbrain.name") or f"bin {o['id']}", o["id"])
        combo.blockSignals(False)
        self.fill_bin(name)

    def fill_bin(self, name):
        combo = getattr(self, f"{name}_bins")
        b = combo.currentData()
        e = self.ctx.engine
        contents = ((e.object(b).get("props") or {}).get("editbrain.contents") or []) if b else []
        ids = [i for i in contents if isinstance(i, int)]
        obs = [o for o in e.objects(ids=ids) if o.get("kind") == "editbrain.clip"] if ids else []
        clips = [(o["id"], o["props"].get("editbrain.name") or f"clip {o['id']}") for o in obs[:200]]
        if name == "transcripts":
            self.transcripts.read(clips)
            return
        self.bin_list.clear()
        for clip, label in clips:
            self.add(self.bin_list, label, {"clip": clip})

    # Words.

    def find_words(self):
        self.hits.clear()
        q = self.search.text().strip()
        if not q:
            return
        got = self.ctx.engine.search_words(q, limit=100)
        for h in got.get("hits") or []:
            self.add(self.hits, f"{h['name']}: …{h.get('before', '')} [{h['text']}] {h.get('after', '')}…",
                     {"clip": h["clip"], "in": h.get("in"), "out": h.get("out")})
        if not got.get("hits"):
            self.add(self.hits, TX.tr("Nothing found."), heading=True)

    # People.

    def fill_people(self):
        self.people.clear()
        self.cast = CH.characters(self.ctx.engine)
        for p in self.cast:
            self.add(self.people, p.get("name") or "?", {"person": p["id"]})
        if not self.cast:
            self.add(self.people, TX.tr("No characters yet: name the faces in the Characters panel."), heading=True)

    def person_chosen(self, k):
        self.shots.clear()
        if k < 0 or not getattr(self, "cast", None) or k >= len(self.cast):
            return
        got = CH.find(self.ctx.engine, who=[self.cast[k]["id"]])
        for t in got.get("takes") or []:
            self.add(self.shots, f"{t.get('name', '')} · {t.get('label', '')}", {"clip": t["clip"], "in": t.get("in"), "out": t.get("out")})

    def show_on_screen(self):
        st = self.ctx.monitors["record"]
        if not st.sequence:
            self.now_on.setText("")
            return
        try:
            got = CH.on_screen(self.ctx.engine, st.sequence, st.frame * st.frame_flicks())
        except Exception:  # noqa: BLE001
            got = None
        if not got:
            self.now_on.setText(TX.tr("On the record monitor now: no one named."))
            return
        size = got.get("size") or ""
        size = TX.tr(CH.SHOT_NAMES[size]) if size in CH.SHOT_NAMES else size
        self.now_on.setText(TX.tr("On the record monitor now: {people} · {size}", people=", ".join(got.get("people") or []) or TX.tr("no one named"), size=size))

    # Readings.

    def cut_page(self):
        return next((h.instance for h in self.ctx._shell.widgets.values() if h.panel["kind"] == "paper.cut" and h.instance), None)

    def find_readings(self):
        """The Readings view shown, and its first reading loaded: the cut page's Find readings."""
        self.step_after = True
        self.set_view("readings")
        if not self.busy and self.got is not None:
            self.step_after = False
            self.reading_list.setCurrentRow(-1)
            self.step_reading(1)

    def cut_chosen(self):
        """The cut page's chosen words changed: Readings, while it shows, lists their takes."""
        if self.view_name == "readings":
            self.read_readings()

    def wanted(self):
        """The words Readings lists the takes of (FindReadings' "marked"), and whose they
        are: "chosen", the words chosen on the cut page; with none chosen there,
        "marked", the words between the record marks. A ValueError says what is missing."""
        e = self.ctx.engine
        seq = self.ctx.monitors["record"].sequence
        if not seq:
            raise ValueError(TX.tr("Open a sequence in the record monitor: the takes saying the words chosen on the cut page are listed here."))
        cp = self.cut_page()
        if cp is not None and cp.chosen and cp.seq == seq:
            try:
                return e.find_readings(seq, scope="none", within=cp.range_of_chosen())["marked"], "chosen"
            except Exception as ex:  # noqa: BLE001  (words taken out, or not from a take: the engine says which)
                raise ValueError(str(ex)) from ex
        try:
            return PF.marked(e, seq), "marked"
        except ValueError as ex:
            raise ValueError(TX.tr(NO_WORDS) if "Mark in and out" in str(ex) else TX.tr("{problem}. Choose words on the cut page to list every take that says them.", problem=ex)) from ex

    def read_readings(self):
        """Readings for the words wanted now (wanted): asked again only when they are
        other words than those listed. Not while a reading is tried: it is tried
        against the words it was found for."""
        if self.trying is not None:
            return
        try:
            got, of = self.wanted()
        except ValueError as ex:
            self.asked += 1  # an answer still on its way is for words no longer wanted
            self.busy, self.step_after = False, False
            self.got, self.readings_of, self.readings, self.unread = None, None, [], (0, 0)
            self.reading_from.setText("")
            self.reading_from.hide()
            self.reading_count.setText("")
            self.reading_list.clear()
            self.rows_of = [None]
            self.add(self.reading_list, str(ex), heading=True)
            return
        self.readings_of = of
        self.reading_from.setText(TX.tr(READINGS_OF[of]))
        self.reading_from.show()
        if self.got is not None and all(self.got.get(k) == got.get(k) for k in ("sequence", "in", "out", "rows")):
            return
        self.got = got
        try:
            scope = self.ctx.engine.preferences("performances.scope").get("performances.scope") or "scene"
        except Exception:  # noqa: BLE001
            scope = "scene"
        self.scope = scope if scope in ("setup", "scene", "project") else "scene"
        self.search_readings()

    def search_readings(self):
        """Every take saying the wanted words (the Performances panel's search, the
        engine's FindReadings), best first, with the filters' say on each: read on a
        thread, as a project's takes can be many, and shown when it is in."""
        e, got, scope = self.ctx.engine, self.got, self.scope
        self.asked += 1
        mine = self.asked
        camera, shots, who = PF.filters(e)
        self.busy = True
        self.reading_list.clear()
        self.rows_of = []
        self.reading_count.setText(TX.tr("Reading the takes for “{text_}”…", text_=got['text']))

        def work():
            w = None
            try:
                w = CH.aside(e)
                found = PF.search(w, got, scope, True, camera, shots, who)
            except Exception as ex:  # noqa: BLE001
                found = str(ex)
            finally:
                if w is not None:
                    try:
                        w.close()
                    except Exception:  # noqa: BLE001
                        pass
            try:
                self.found.done.emit(mine, found)
            except RuntimeError:  # the page closed while it looked: nobody to tell
                pass

        threading.Thread(target=work, daemon=True, name="paper readings").start()

    def found_readings(self, mine, found):
        if mine != self.asked:
            return  # asked again since: this answer is for other words or filters
        self.busy = False
        if isinstance(found, str):
            self.step_after = False
            self.reading_count.setText(TX.tr("Couldn't read the takes: {found}", found=found))
            return
        self.readings, self.unread = found
        self.fill_readings()
        if self.step_after:
            self.step_after = False
            self.step_reading(1)

    def fill_who(self):
        try:
            names = [p["name"] for p in CH.characters(self.ctx.engine)]
        except Exception:  # noqa: BLE001
            names = []
        self.who_box.blockSignals(True)
        self.who_box.clear()
        self.who_box.addItem(TX.tr("Anyone"), "")
        for n in names:
            self.who_box.addItem(n, n)
        self.who_box.setCurrentIndex(max(0, self.who_box.findData(self.who_now)))
        self.who_box.blockSignals(False)

    def set_filter(self, key, value):
        """A readings filter changed: kept as the Performances panel's, the list again."""
        if key == PF.WHO_PREF:
            self.who_now = value
        try:
            self.ctx.engine.set_preference(key, value)
        except Exception:  # noqa: BLE001
            pass
        if self.got is not None and self.trying is None:
            self.search_readings()

    def fill_readings(self):
        self.fill_who()
        unread = self.unread
        by = PF.by_setup(self.readings)
        self.reading_list.blockSignals(True)
        self.reading_list.clear()
        self.rows_of = []
        for setup in sorted(by, key=lambda x: min(k for k, _ in by[x])):
            self.add(self.reading_list, setup or TX.tr("No setup"), heading=True)
            self.rows_of.append(None)
            for _k, rd in by[setup]:
                where = PF.camera_words(rd)
                where = f" · {where}" if where else ""
                # Which of a take's readings and how long: two of one take never read alike.
                nth = f" · {rd['n']}" if rd.get("n", 1) > 1 else ""
                self.add(self.reading_list, f"{rd['name']}{nth}{where} · “{rd['said']}” · {(rd['end'] - rd['start']) / PF.F:.1f} s")
                self.rows_of.append(rd)
        n = sum(len(v) for v in by.values())
        if not n:
            self.add(self.reading_list, TX.tr("No other take says “{words}” as the filters ask.", words=self.got["text"]) if self.readings else TX.tr("No other take says “{words}”.", words=self.got["text"]), heading=True)
            self.rows_of.append(None)
        self.reading_list.blockSignals(False)
        self.reading_count.setText(f"{n} reading{'s' if n != 1 else ''} of “{self.got['text']}”"
                                   + PF.unread_words(unread))

    def step_reading(self, by):
        rows = self.rows_of
        k = self.reading_list.currentRow()
        n = k + by
        while 0 <= n < len(rows) and rows[n] is None:
            n += by
        if 0 <= n < len(rows):
            self.reading_list.setCurrentRow(n)

    def reading_moved(self, k):
        rows = getattr(self, "rows_of", [])
        rd = rows[k] if 0 <= k < len(rows) else None
        if rd is None:
            return
        try:
            i, o = W.bounds(self.ctx.engine, {"clip": rd["clip"]}, rd["first"], rd["last"])
            load(self.ctx, rd["clip"], i, o)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Source page: {problem}", problem=ex))

    @registry.panel_action("paper.next_reading", "The next reading")
    def next_reading(self):
        """Down the list of readings: the next one loaded into the source, marked round its words."""
        self.step_reading(1)

    @registry.panel_action("paper.previous_reading", "The previous reading")
    def previous_reading(self):
        """Up the list of readings."""
        self.step_reading(-1)

    @registry.panel_action("paper.try_reading", "Try the reading in the cut")
    def try_reading(self):
        """The reading chosen put in the cut in place of the cut's own, lined up by its
        sound, as a preview the record monitor plays: its start and end move with the trim
        keys (Shift for the start), rippling the cut; Keep makes it one undo step, Back
        goes back to what the cut had. The gutter's Picture and Sound say what changes."""
        rows = getattr(self, "rows_of", [])
        k = self.reading_list.currentRow()
        rd = rows[k] if 0 <= k < len(rows) else None
        if rd is None or self.got is None:
            raise RuntimeError(TX.tr("choose a reading first (choose words on the cut page: Readings lists the takes saying them)"))
        if self.trying is not None:
            raise RuntimeError(TX.tr("keep or go back from the reading being tried first"))
        gutter = next((h.instance for h in self.ctx._shell.widgets.values() if h.panel["kind"] == "paper.gutter" and h.instance), None)
        what = gutter.what.value() if gutter is not None else {"picture", "sound"}
        if not what:
            raise RuntimeError(TX.tr("nothing to change: turn Picture or Sound on in the gutter"))
        self.apply_try({"rd": rd, "what": "both" if len(what) > 1 else next(iter(what)), "slip": None, "start_later": 0, "end_later": 0})

    def apply_try(self, tr):
        """The reading put in (again, after an edge moved) as a preview, by the engine's
        TryReading: the cut's own stretch taken out and the reading in its place, the
        cut rippling by the change. False when it changed nothing (an edge moved past
        where the reading can go)."""
        e, got = self.ctx.engine, self.got
        try:
            r = e.try_reading(tr["rd"], got["sequence"], what=tr["what"], marked=got, slip=tr["slip"], start_later=tr["start_later"], end_later=tr["end_later"])
        except Exception as ex:  # noqa: BLE001
            try:
                e.abort()  # its preview, if the engine left it open
            except Exception:  # noqa: BLE001
                pass
            self.trying = None
            self.close_try()
            raise RuntimeError(TX.tr("couldn't try it: {problem}", problem=ex)) from ex
        if not r["tried"]:
            return False
        self.trying = {**tr, "slip": r["slip"]}
        change, at = r["change"], r["at"]
        text = TX.tr("In the cut in place of the cut's own, lined up by its sound; the record monitor plays it.")
        if change:
            text += " " + (TX.tr("The cut is {seconds} s longer for it.", seconds=f"{abs(change) / F:.2f}") if change > 0 else TX.tr("The cut is {seconds} s shorter for it.", seconds=f"{abs(change) / F:.2f}"))
        if self.banner is None:
            self.banner = C.Banner(self.ctx, TX.tr("Trying {name}", name=r["name"]), text, tone="info",
                                   buttons=[(TX.tr("Keep"), self.keep_reading, "primary"), (TX.tr("Back"), self.back_reading)])
            self.banner_box.addWidget(self.banner)
        else:
            self.banner.set_text(TX.tr("Trying {name}", name=r["name"]), text)
        cp = self.cut_page()
        if cp is not None:
            cp.show_tried((at, at + r["dur"]))
        try:
            f = self.ctx.monitors["record"].frame_flicks()
            e.set_monitor("record")
            e.seek_frame(max(at - 2 * F, 0) // f)
            e.play()
        except Exception:  # noqa: BLE001
            pass
        return True

    def nudge(self, edge, frames):
        """The reading being tried starts ("in") or ends ("out") `frames` later."""
        tr = dict(self.trying)
        tr["start_later" if edge == "in" else "end_later"] += frames
        self.apply_try(tr)

    def end_try(self, keep):
        e = self.ctx.engine
        try:
            e.stop()
        except Exception:  # noqa: BLE001
            pass
        (e.commit if keep else e.abort)()
        self.trying = None
        self.close_try()

    def close_try(self):
        if self.banner is not None:
            self.banner.hide()  # where it is: out of its parent it would be a window of its own
            self.banner.deleteLater()
            self.banner = None
        cp = self.cut_page()
        if cp is not None:
            cp.show_tried(None)

    @registry.panel_action("paper.keep_reading", "Keep the reading tried")
    def keep_reading(self):
        """The reading being tried kept in the cut, one undo step."""
        if self.trying is not None:
            self.end_try(True)

    @registry.panel_action("paper.back_reading", "Back to the cut's own reading")
    def back_reading(self):
        """The reading being tried dropped: the cut as it was."""
        if self.trying is not None:
            self.end_try(False)

    def more_menu(self, at):
        m = M.Menu(self.ctx, "paper.source", TX.tr("Source page"), help="panel/paper.source")
        for k, title in VIEWS:
            m.do(TX.tr(title), lambda k=k: self.set_view(k), checked=self.view_name == k)
        m.sep()
        m.command("paper.try_reading", why=None if self.view_name == "readings" and any(self.rows_of) else TX.tr("choose words on the cut page first: Readings lists the takes saying them"))
        m.exec(at)
        return True
