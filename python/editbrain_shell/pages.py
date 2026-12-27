"""The Page: the script's pages for a scene, with the takes to be lined up against them
(one script for the whole production, the pages of one
scene shown at a time, and the Page a single thing on the tool strip with a list to
switch scenes and a way to load the script in).

The engine keeps the script, reads it in, keeps each scene's takes, lines them up by
itself as they or their words change, and keeps the selections (LoadScript, GetScript,
AddSceneTakes, GetSceneTakes, LineUpTakes when asked again,
AddSelection, SpliceSelections: docs/engine.md, The script, its takes and selections).
What is here asks it and shows what it answers.

The Page panel (kinds/page.py, the tool strip's Page) shows one scene: the pages it is
on, its lines as a script lays them out, the rest of those pages dimmed, notes written
in a PDF's margin in the margin; or the PDF's own pages. Clips dropped on it are that
scene's takes.
"""

import hashlib
import json
import os

from PySide6 import QtCore, QtGui, QtWidgets
import shiboken6

from editbrain import text as TX
from editbrain_shell import controls as CT

from .overflow import OverflowRow
from .actions import action

SCENE_FILE = "from"  # in a scene, when the script is of more than one file: {"file", "kind", "name", "pages": its PDF's page index}
OBJECTS_MIME = "application/x-editbrain-objects"  # clips dragged from a bin
SCRIPT_FILES = "Scripts (*.pdf *.fdx *.fountain *.spmd *.txt)"


# The script in the project, as the engine answers (GetScript).

def the_script(engine):
    """The project's script with its scenes and their lines ({"id", "title", "kind",
    "file", "pdf_pages", "scenes": [{"key", "title", "who", "bin", "lines", ...}]}), or
    None."""
    try:
        got = engine.script(lines=True)
    except Exception:  # noqa: BLE001  (no project)
        return None
    if not got.get("script"):
        return None
    got["id"] = got["script"]
    return got


def scenes_of(obj):
    return (obj or {}).get("scenes") or []


def scene_key(sc, i=None):
    """How a scene is named: its number, else "#n" (its place, from 1)."""
    return sc["key"]


def find_scene(parsed_scenes, key):
    """(place, scene) of the scene named `key`, or None."""
    return next(((i, sc) for i, sc in enumerate(parsed_scenes) if sc["key"] == str(key)), None)


def scene_bin(obj, key):
    """The bin of scene `key`'s takes, or 0 if it has none yet."""
    found = find_scene(scenes_of(obj), key)
    return int(found[1].get("bin") or 0) if found else 0


def takes_of(engine, obj, key):
    """Scene `key`'s takes (clip ids): only the scene asked for is read."""
    try:
        return list(engine.script(scene=str(key))["scene"]["takes"])
    except Exception:  # noqa: BLE001
        return []


def lines_of(obj, key):
    """Scene `key`'s lines in the script `obj`, or []."""
    found = find_scene(scenes_of(obj), key)
    return found[1].get("lines") or [] if found else []


def remove_takes(engine, key, ids):
    """Clips `ids` taken off scene `key`'s takes, one undo step; the clips themselves,
    and their bins, untouched. Returns the ids taken off."""
    try:
        return engine.remove_scene_takes(str(key), [int(i) for i in ids])["removed"]
    except Exception:  # noqa: BLE001  (no script, no such scene)
        return []


def bring_in(engine, path=None, text=None, how=""):
    """The project's script set from a file (or pasted text) by the engine (LoadScript):
    its answer, {"script", "title", "scenes", "total", "added", "scanned"}. Raises with
    why when it can't be read."""
    return engine.load_script(path=path or "", text=text or "", how=how)


def add_takes(engine, key, ids):
    """Clips `ids` added to scene `key`'s takes (those there already, and anything not a
    clip, left out), one undo step. Returns (added, refused: [(id, why)])."""
    got = engine.add_scene_takes(str(key), [int(i) for i in ids])
    return got["added"], [(r["clip"], r["why"]) for r in got["refused"]]


# Takes lined up against the scene by the engine, read back with the notes written on
# their passes (GetSceneTakes).

GRID_THUMBS = "page.take_thumbnails"  # preference: a picture over each setup's heading in the grid (off unless true)
MINI_MAP = "page.mini_map"  # preference: the mini map at the grid's right (on unless false)
ORDER_SETUPS = "page.order_setups"  # preference: how every scene's setups run across (by name unless set), but for a scene moved into an order of its own
ORDER_CHOICES = {"name": TX.tr_later("By setup name"), "start_left": TX.tr_later("By where they start, earliest on the left"),
                 "start_right": TX.tr_later("By where they start, earliest on the right")}
HIDE_SILENT = "page.hide_without_dialogue"  # preference: setups with no dialogue on the page being read are not shown (off unless true)
NEARLY_PREF = "page.nearly"  # the share of a speech's words as written that makes it "nearly" (a percent)
NEARLY_DEFAULT = 80
PASSES_VIEW = "page.passes"  # on a scene's bin: {clip: {"sig", "passes"}}, the engine's


def take_words(engine, clip):
    """A take's words (each "index" its row, as GetWords marks by), and its rate;
    ([], None) if it has none (not transcribed)."""
    try:
        got = engine.words(clip=clip)
    except Exception:  # noqa: BLE001
        return [], None
    rows = [dict(w, index=k) for k, w in enumerate(got.get("words") or [])]
    return rows, got.get("rate")


def as_shown(take):
    """A take as GetSceneTakes answers it, its line numbers and pass numbers made
    numbers (JSON keeps them as text)."""
    t = dict(take)
    if t.get("passes") is not None:
        t["passes"] = [dict(p, lines={int(k): v for k, v in p["lines"].items()}) for p in t["passes"]]
    t["best"] = {int(k): n for k, n in (t.get("best") or {}).items()}
    t["notes"] = {int(k): n for k, n in (t.get("notes") or {}).items()}
    return t


def scene_takes(engine, key):
    """Scene `key`'s takes as they are lined up ([as_shown's]), and how many are still
    being lined up."""
    takes, left, _ = scene_setups(engine, key)
    return takes, left


def scene_setups(engine, key):
    """Scene `key`'s takes as scene_takes gives them, how many are still being lined up,
    and how its setups run across, as the engine answers: {"setups": [setup] in order,
    "order": the setting they follow, "own_order": whether the scene has its own}."""
    try:
        got = engine.scene_takes(str(key))
    except Exception:  # noqa: BLE001
        return [], 0, {"setups": [], "order": "name", "own_order": False}
    across = {"setups": list(got.get("setups") or []), "order": got.get("order") or "name", "own_order": bool(got.get("own_order"))}
    return [as_shown(t) for t in got["takes"]], got.get("lining_up", 0), across


def notes_of(engine, obj, key):
    """{clip: {pass number: note}} written on scene `key`'s takes."""
    return {t["clip"]: t["notes"] for t in scene_takes(engine, key)[0] if t["notes"]}


def set_note(engine, obj, key, clip, n, note):
    """Pass `n` of take `clip` in scene `key` noted `note` ("" takes it off): one undo step."""
    engine.set_pass_note(str(key), int(clip), int(n), note)


def suggest(engine, obj, key, limit=40):
    """Clips whose transcripts say scene `key`'s lines, not yet its takes: [{"clip",
    "name", "lines": [dialogue line numbers, from 1]}], those saying most first."""
    try:
        return engine.suggest_takes(str(key), limit=limit)
    except Exception:  # noqa: BLE001
        return []


class Matching(QtCore.QObject):
    """How many more takes match a scene, counted on a thread: `counted` (scene, how
    many) back on the shell's thread."""
    counted = QtCore.Signal(str, int)


def file_path(engine, fid):
    """The script file copied into the project, on disk (a cached copy), or None."""
    if not fid:
        return None
    base = os.path.join(QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.CacheLocation) or "/tmp", "scripts")
    os.makedirs(base, exist_ok=True)
    try:
        name, data = engine.file(fid)
    except Exception:  # noqa: BLE001
        return None
    path = os.path.join(base, f"{hashlib.sha1(data).hexdigest()[:16]}{os.path.splitext(name)[1] or '.bin'}")
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(data)
    return path


def show_page(shell, scene=None):
    """The Page panel shown (opened over the bins if it isn't), on `scene` if given."""
    A = __import__("editbrain_shell.actions", fromlist=["ACTIONS"])
    A.ACTIONS["window.page"].fn(A.Context(shell, None))
    h = shell.widgets.get("pages")
    page = h.instance if h is not None else None
    if page is not None and scene is not None:
        page.view.go_to_scene(str(scene))
    return page


# Actions.

@action("script.bring_in", "Load the script (PDF, Final Draft, Fountain)")
def bring_in_action(ctx, path="", text="", how=""):
    """Load the script from `path` (a PDF, Final Draft .fdx or Fountain file; asked for
    if not given) or from pasted `text`, and keep it in the project: the Page shows its
    pages a scene at a time. The script can be loaded whole, or a file at a time (a
    scene's pages, a reel): a file with the scenes the script has is a new draft of it;
    one with other scenes, or some of them, is added to it, a scene of a number already
    there taking that scene's place. `how` "add" or "replace" says which. Each scene
    keeps its takes. One undo step. A scanned PDF is read from its page pictures where
    tesseract is installed."""
    if not path and not text:
        from . import choosers as CH
        path = CH.file(ctx.shell, TX.tr("Load the script"), filters=SCRIPT_FILES)
        if not path:
            return None
    ctx.shell.doing = TX.tr("Reading the script…")  # a long one takes seconds: the busy notice says what
    try:
        got = bring_in(ctx.engine, path=path or None, text=text or None, how=how)
    except Exception as e:  # noqa: BLE001
        ctx.shell.say(TX.tr("The script couldn't be read: {problem}", problem=e))
        return None
    finally:
        ctx.shell.doing = None
    n = got["scenes"]
    if got["added"]:
        said = [TX.trn("Added to the script: {n} scene; it has {total} now", "Added to the script: {n} scenes; it has {total} now", n, total=got["total"])]
    else:
        said = [TX.trn("The script is in: {title}, {n} scene", "The script is in: {title}, {n} scenes", n, title=got.get("title") or TX.tr("untitled"))]
    if got.get("scanned"):
        said.append(TX.trn("{n} scanned page read from their pictures", "{n} scanned pages read from their pictures", got["scanned"]))
    ctx.shell.say("; ".join(said))
    return {"script": got["script"], "scenes": n, "title": got.get("title", ""), "added": got["added"]}


@action("script.add_takes", "Add takes to a scene")
def add_takes_action(ctx, scene="", clips=None):
    """Clips `clips` added to scene `scene`'s takes, one undo step; a sequence or anything
    else not a clip is refused, said why."""
    added, refused = add_takes(ctx.engine, str(scene), [int(c) for c in clips or []])
    if refused:
        ctx.shell.say(TX.tr("{count} left out: {why}", count=len(refused), why=refused[0][1]))
    if added:
        ask_slates(ctx, added)
    return {"added": added, "refused": [i for i, _ in refused]}


SLATES_SHOWN = 8  # the takes a question about slates lists; the rest are counted


def ask_slates(ctx, clips, again=False):
    """Takes among `clips` whose name and sound file say different slates (the engine's
    GetSlateDifferences): asked once which the Page goes by, and that kept on each
    (SetSlateFrom). Those chosen for before are left out unless `again`. Returns the
    engine's answer with "went_by" (what was chosen, None when not asked or put off)."""
    try:
        got = ctx.engine.slate_differences(clips, again=again)
    except Exception:  # noqa: BLE001  (no project, an engine that can't say)
        return None
    differ = got["differ"]
    got["went_by"] = None
    if not differ:
        return got

    def says(d):
        n, s = d["name_says"], d["sound_says"]
        sound = " ".join(x for x in (s["scene"], f"take {s['take']}" if s["take"] else "") if x)
        return TX.tr("{name}: named {setup} take {take}; its sound file says {sound}", name=d['name'], setup=n['setup'], take=n['take'], sound=sound)

    more = len(differ) - SLATES_SHOWN
    listed = "\n".join(says(d) for d in differ[:SLATES_SHOWN]) + ("\n" + TX.tr("and {more} more", more=more) if more > 0 else "")
    one = len(differ) == 1
    if one:
        text = TX.tr("This take is named differently from what the sound recorder was told as it rolled:\n\n{listed}\n\nWhich should the Page go by for it? "
                     "Cancel leaves the names for now and asks again from the Page's ⋯ menu.", listed=listed)
    else:
        text = TX.tr("These {count} takes are named differently from what the sound recorder was told as they rolled:\n\n{listed}\n\nWhich should the Page go by for them? "
                     "Cancel leaves the names for now and asks again from the Page's ⋯ menu.", count=len(differ), listed=listed)
    choice = ctx.shell.ask(text, {"name": TX.tr("The names"), "sound": TX.tr("The sound files")})
    if choice:
        try:
            ctx.engine.set_slate_from([d["clip"] for d in differ], choice)
            ctx.shell.say(TX.trn("{n} take: the Page goes by the names", "{n} takes: the Page goes by the names", len(differ)) if choice == "name"
                          else TX.trn("{n} take: the Page goes by the sound files", "{n} takes: the Page goes by the sound files", len(differ)))
        except Exception as ex:  # noqa: BLE001
            ctx.shell.say(TX.tr("slates: {problem}", problem=ex))
            return got
        got["went_by"] = choice
    return got


@action("script.remove_takes", "Remove takes from a scene")
def remove_takes_action(ctx, scene="", clips=None):
    """Clips `clips` taken off scene `scene`'s takes, one undo step (the clips stay in
    their bins)."""
    gone = remove_takes(ctx.engine, str(scene), [int(c) for c in clips or []])
    if gone:
        ctx.shell.say(TX.trn("{n} take taken off scene {scene} (still in their bins)", "{n} takes taken off scene {scene} (still in their bins)", len(gone), scene=scene))
    return {"removed": gone}


@action("script.pass_note", "Note a pass of a take")
def pass_note_action(ctx, scene="", clip=0, n=1, note=""):
    """Pass `n` of take `clip` in scene `scene` noted `note` ("false start", "good from
    Jane's line 2"); an empty note takes it off. One undo step."""
    set_note(ctx.engine, the_script(ctx.engine), str(scene), int(clip), int(n), note or "")
    return True


@action("script.suggest_takes", "Find takes that say a scene's lines")
def suggest_takes_action(ctx, scene=""):
    """Clips whose transcripts say scene `scene`'s lines and aren't its takes yet:
    [{"clip", "name", "lines"}], to be added (each confirmed) with script.add_takes."""
    return suggest(ctx.engine, the_script(ctx.engine), str(scene))


@action("script.show_take_place", "Show a take at a place on the page")
def show_take_place_action(ctx, scene="", clip=0, place=0.0, n=None):
    """Take `clip` of scene `scene` loaded in the source monitor at about the place in it
    that a place on the page comes to. `place` is a line's number in the scene plus how
    far down that line (12.5 is half way down line 12): action and headings too, not
    only speeches. The engine works the time out from where pass `n` (not given: the
    pass that says the lines nearest either side) says the lines before and after it.
    On the Page, double-click a take's column or lane where it says no line."""
    try:
        got = ctx.engine.show_take_place(str(scene), int(clip), float(place), n=int(n) if n else None)
    except Exception as e:  # noqa: BLE001  (not lined up yet, or it says none of the scene's lines)
        ctx.shell.say(TX.tr("The take can't be shown there: {problem}", problem=e))
        return None
    ctx.shell.say(f"{got['name']}: pass {got['pass']}, about {clock(got['at'])} in")
    return got


@action("script.show_scene", "Show a scene on the Page")
def show_scene_action(ctx, scene=""):
    """The Page shown on scene `scene` (its number)."""
    page = show_page(ctx.shell, scene or None)
    return bool(page)


# The Page view.

INCH_KINDS = {  # where a line starts and how wide it runs, in inches from the margin
    "heading": (0.0, 5.6), "action": (0.0, 6.0), "character": (2.2, 3.3), "dialogue": (1.0, 3.5),
    "parenthetical": (1.6, 2.4), "transition": (4.0, 2.0), "note": (-1.4, 1.3)}


class PageColumn(QtWidgets.QAbstractScrollArea):
    """The pages a page bin's scenes are on, drawn as a script lays them out: its lines
    full strength, the rest of those pages dimmed, notes written in the margin in the
    margin; a page's number at its top."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.items = []  # (page label or None, line or None, mine) laid out: see layout()
        self.counts = {}
        self.readings = {}  # scene line -> (status, what the chosen take said): drawn under it
        self.drawn = []  # (y, h, kind, payload) in document pixels
        self.doc_h = 0
        self.setMinimumWidth(260)
        # The page's scale follows its width, so its height does too: a scroll bar that
        # came and went with the height would change the width it is laid out for, and
        # the two could chase each other without end. Always there, the width is its own.
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.viewport().setAutoFillBackground(False)

    def set_lines(self, rows):
        """[(page label, [(line, mine)])] to show."""
        self.items = rows
        self.layout()

    def script_font(self, scale, bold=False):
        fams = set(QtGui.QFontDatabase.families())
        f = QtGui.QFont(next((n for n in ("Courier Prime", "Courier New", "Courier", "Liberation Mono", "DejaVu Sans Mono") if n in fams), "Monospace"))
        f.setStyleHint(QtGui.QFont.StyleHint.TypeWriter)
        f.setPixelSize(max(9, int(scale / 6.0)))  # Courier: ten letters an inch
        f.setBold(bold)
        return f

    def geometry_for(self, w):
        """(scale: pixels an inch, left of the text) for a viewport `w` wide: the page's
        six inches of text with an inch and a half of margin for notes."""
        scale = max(40.0, min(110.0, (w - 24) / 7.6))
        page_w = 7.6 * scale
        return scale, max(12.0, (w - page_w) / 2) + 1.5 * scale

    def layout(self):
        w = self.viewport().width()
        scale, left = self.geometry_for(w)
        fm = QtGui.QFontMetricsF(self.script_font(scale))
        lh = fm.height()
        y = 12.0
        drawn = []
        for page, lines in self.items:
            top = y
            y += lh * 1.2
            drawn.append((top, lh, "page", page))
            prev = None
            for line, mine in lines:
                k = line["kind"]
                if prev is not None and k not in ("dialogue", "parenthetical") and not (k == "note"):
                    y += lh * 0.6
                x0, width = INCH_KINDS.get(k, (0.0, 6.0))
                text = line["text"].upper() if k in ("character", "heading", "transition") else line["text"]
                rect = fm.boundingRect(QtCore.QRectF(0, 0, width * scale, 1e6), int(QtCore.Qt.TextFlag.TextWordWrap), text)
                h = max(lh, rect.height())
                # Under a line, the chosen take's own words where it said them otherwise.
                reading = None
                got = self.readings.get(line.get("_id")) if mine else None
                if got:
                    status, rtext = got[0], got[1]
                    rr = fm.boundingRect(QtCore.QRectF(0, 0, width * scale, 1e6), int(QtCore.Qt.TextFlag.TextWordWrap), rtext)
                    reading = (status, rtext, h, got[2] if len(got) > 2 else None)
                    h += max(lh, rr.height()) + 2
                drawn.append((y, h, "line", (line, mine, left + x0 * scale, width * scale, text, reading)))
                if k != "note":
                    y += h
                prev = k
            y += lh * 1.5
            drawn.append((top, y - top, "paper", page))
            y += self.PAGE_GAP  # each page a sheet of its own, the window showing between
        self.drawn = drawn
        self.doc_h = y + 12
        self.verticalScrollBar().setRange(0, max(0, int(self.doc_h - self.viewport().height())))
        self.verticalScrollBar().setPageStep(self.viewport().height())
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.layout()

    PAGE_GAP = 12  # between one page's sheet and the next

    def scroll_to_page(self, page):
        for y, h, kind, payload in self.drawn:
            if kind == "page" and payload == page:
                self.verticalScrollBar().setValue(int(y) - 6)
                return

    def page_in_view(self):
        """The page being read: the first whose sheet is still showing at the top of the
        view (the next one once the one before has scrolled away)."""
        top = self.verticalScrollBar().value() + 8
        last = None
        for y, h, kind, payload in self.drawn:
            if kind == "paper":
                last = payload
                if y + h > top:
                    return payload
        return last

    def dialogue_numbers(self):
        """{scene line: its number among the scene's dialogue, from 1}: the numbers the
        selections and the grid's tips give lines."""
        lines = getattr(self.view, "scene_lines", None) or []
        key = (id(lines), len(lines))
        if getattr(self, "_numbers_for", None) != key:
            dlg = [k for k, ln in enumerate(lines) if ln.get("kind") == "dialogue"]
            self._numbers = {k: i + 1 for i, k in enumerate(dlg)}
            self._numbers_for = key
        return self._numbers

    def first_line_y(self):
        for y, h, kind, payload in self.drawn:
            if kind == "line" and payload[1]:
                return y
        return 0

    def paintEvent(self, e):
        p = QtGui.QPainter(self.viewport())
        th = self.view.theme()
        w = self.viewport().width()
        scale, left = self.geometry_for(w)
        dy = -self.verticalScrollBar().value()
        p.fillRect(self.viewport().rect(), th.color("window") if th else QtGui.QColor("#222"))
        paper = QtGui.QColor("#f7f5ef")
        ink = QtGui.QColor("#1d1d1b")
        dim = QtGui.QColor(ink)
        dim.setAlpha(80)
        note_ink = QtGui.QColor("#b5482f")
        x0 = left - 1.5 * scale  # the paper's left edge
        page_w = 7.6 * scale - 4
        for y, h, kind, payload in self.drawn:
            if kind == "paper" and y + h + dy >= 0 and y + dy <= self.viewport().height():
                p.fillRect(QtCore.QRectF(x0, y + dy, page_w, h), paper)
        f = self.script_font(scale)
        fb = self.script_font(scale, bold=True)
        for y, h, kind, payload in self.drawn:
            if y + h + dy < 0 or y + dy > self.viewport().height():
                continue
            if kind == "page":
                p.setFont(f)
                p.setPen(QtGui.QColor("#77746c"))
                p.drawText(QtCore.QRectF(x0, y + dy, page_w - 12, h), int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter),
                           f"{payload}." if payload and payload != "title" else "")
            elif kind == "line":
                line, mine, x, width, text, reading = payload
                marks = None
                if reading:
                    status, rtext, text_h, marks = reading
                    rf = QtGui.QFont(f)
                    rf.setItalic(True)
                    p.setFont(rf)
                    from . import page_grid as G
                    p.setPen({"nearly": G.SAID.darker(150), "different": QtGui.QColor("#b0701a"), "stopped": QtGui.QColor("#c4432c")}.get(status, QtGui.QColor("#8a877f")))
                    p.drawText(QtCore.QRectF(x, y + dy + text_h + 1, width, h - text_h), int(QtCore.Qt.TextFlag.TextWordWrap), rtext)
                    h = text_h
                k = line["kind"]
                if k == "heading" and mine:
                    band = QtGui.QColor("#e8c547")
                    band.setAlpha(90)
                    p.fillRect(QtCore.QRectF(x - 4, y + dy - 1, width + 8, h + 2), band)
                if k == "note":
                    nf = QtGui.QFont(f)
                    nf.setItalic(True)
                    nf.setPixelSize(max(8, int(f.pixelSize() * 0.85)))
                    p.setFont(nf)
                    c = QtGui.QColor(note_ink)
                    if not mine:
                        c.setAlpha(90)
                    p.setPen(c)
                else:
                    p.setFont(fb if k == "heading" else f)
                    p.setPen(ink if mine else dim)
                flags = QtCore.Qt.TextFlag.TextWordWrap | (QtCore.Qt.AlignmentFlag.AlignRight if k == "transition" else QtCore.Qt.AlignmentFlag.AlignLeft)
                p.drawText(QtCore.QRectF(x, y + dy, width, h + 2), int(flags), text)
                if marks and k == "dialogue":
                    mark_words(p, QtCore.QPointF(x, y + dy), width, text, p.font(), marks, line.get("spans") or [])
                if k == "dialogue" and mine:
                    # Its number in the scene's dialogue, as the selections and the grid's tips
                    # count lines ("lines 3–5"), in the indent beside it.
                    n = self.dialogue_numbers().get(line.get("_id"))
                    if n:
                        nf = QtGui.QFont(f)
                        nf.setPixelSize(max(8, int(f.pixelSize() * 0.8)))
                        p.setFont(nf)
                        num_ink = QtGui.QColor(ink)
                        num_ink.setAlpha(110)
                        p.setPen(num_ink)
                        p.drawText(QtCore.QRectF(x - 0.72 * scale, y + dy, 0.6 * scale, QtGui.QFontMetricsF(f).height()),
                                   int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter), str(n))
                if k == "heading" and line.get("number"):
                    num_w = 0.8 * scale
                    p.drawText(QtCore.QRectF(x - 0.25 * scale - num_w, y + dy, num_w, h + 2),
                               int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignTop), line["number"])
                    p.drawText(QtCore.QRectF(x + width + 0.1 * scale, y + dy, num_w, h + 2),
                               int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop), line["number"])
        p.end()

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()
        if dy:  # the list of pages says the one being read
            self.view.page_scrolled(self.page_in_view())


class OriginalPages(QtWidgets.QAbstractScrollArea):
    """A PDF script's own pages, those a page bin's scenes are on, one under another."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.doc = None
        self.path = None
        self.pages = []  # file page indices
        self.cache = {}

    def set_pages(self, path, indices):
        from PySide6 import QtPdf
        if path != self.path:
            self.doc = QtPdf.QPdfDocument(self)
            self.doc.load(path)
            self.path = path
            self.cache = {}
        self.pages = indices
        self.relayout()

    MAX_W = 820  # a page this wide at most, centered: wider is no easier to read

    def left(self):
        return max(12, (self.viewport().width() - self.page_size()[0]) / 2)

    def page_size(self):
        w = max(200, min(self.MAX_W, self.viewport().width() - 24))
        if not self.doc or not self.pages:
            return w, w * 11 / 8.5
        s = self.doc.pagePointSize(self.pages[0])
        return w, w * s.height() / max(1, s.width())

    def relayout(self):
        w, h = self.page_size()
        total = len(self.pages) * (h + 12) + 12
        self.verticalScrollBar().setRange(0, max(0, int(total - self.viewport().height())))
        self.verticalScrollBar().setPageStep(self.viewport().height())
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()
        if dy:
            self.view.page_scrolled(self.view.page_in_view())

    def paintEvent(self, e):
        p = QtGui.QPainter(self.viewport())
        th = self.view.theme()
        p.fillRect(self.viewport().rect(), th.color("window") if th else QtGui.QColor("#222"))
        if not self.doc:
            p.end()
            return
        w, h = self.page_size()
        dy = -self.verticalScrollBar().value()
        ratio = self.devicePixelRatioF()
        for k, n in enumerate(self.pages):
            y = 12 + k * (h + 12) + dy
            if y + h < 0 or y > self.viewport().height():
                continue
            key = (n, int(w * ratio))
            img = self.cache.get(key)
            if img is None:
                img = self.doc.render(n, QtCore.QSize(int(w * ratio), int(h * ratio)))
                img.setDevicePixelRatio(ratio)
                self.cache[key] = img
            # A PDF page has no paper of its own: white under it, or its dark type is
            # drawn on the dark window.
            p.fillRect(QtCore.QRectF(self.left(), y, w, h), QtGui.QColor("white"))  # data colour: the paper
            p.drawImage(QtCore.QPointF(self.left(), y), img)
        p.end()


def mark_words(p, at, width, text, font, marks, spans):
    """Over a line drawn at `at`, `width` wide, wrapped as drawText wraps it: the words a
    take left out struck through, those it changed underlined (the marks the engine
    gives with a line's reading, naming words of `spans`, where the engine says the
    line's words are in its text)."""
    from . import page_grid as G
    lay = QtGui.QTextLayout(text, font)
    opt = QtGui.QTextOption()
    opt.setWrapMode(QtGui.QTextOption.WrapMode.WordWrap)
    lay.setTextOption(opt)
    fm = QtGui.QFontMetricsF(font)
    lay.beginLayout()
    y = 0.0
    while True:
        ln = lay.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(width)
        y += fm.leading()
        ln.setPosition(QtCore.QPointF(0, y))
        y += ln.height()
    lay.endLayout()
    looks = (("left out", G.RESTART.darker(130), 0.55), ("changed", G.DIFF_A.darker(120), 1.0))  # not text
    for kind, colour, where in looks:
        p.setPen(QtGui.QPen(colour, max(1.0, fm.height() / 14)))
        ks = set(marks.get(kind) or [])
        for k in sorted(ks):
            if k >= len(spans):
                continue
            a, b = spans[k]
            if k + 1 in ks and k + 1 < len(spans):
                b = spans[k + 1][0]  # a run of them marked as one, through the space between
            for i in range(lay.lineCount()):
                ln = lay.lineAt(i)
                lo, hi = max(a, ln.textStart()), min(b, ln.textStart() + ln.textLength())
                if lo >= hi:
                    continue
                x1, _ = ln.cursorToX(lo)
                x2, _ = ln.cursorToX(hi)
                yy = at.y() + ln.y() + (ln.ascent() * where if kind == "left out" else ln.ascent() + 2)
                p.drawLine(QtCore.QPointF(at.x() + x1, yy), QtCore.QPointF(at.x() + x2, yy))


def place_popup(anchor, size, screen):
    """Where a popup `size` big goes for the button at `anchor` (a rectangle on the
    desktop): under it, their left edges level; moved left where it would run past the
    screen's right edge; over the button where there is no room under it; and in from
    the screen's top and left, so all of it is on `screen` (its available area)."""
    x = max(screen.left(), min(anchor.left(), screen.right() + 1 - size.width()))
    y = anchor.bottom() + 1
    if y + size.height() > screen.bottom() + 1:
        over = anchor.top() - size.height()
        y = over if over >= screen.top() else max(screen.top(), screen.bottom() + 1 - size.height())
    return QtCore.QPoint(x, y)


class PageView(QtWidgets.QWidget):
    """The Page panel's insides. No script yet: load one (choose a file, drop one here,
    or paste it). Then one scene at a time, switched from the list at the top (typed in
    to find one): its pages, as text or (a PDF) as printed."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner  # the Page panel
        self.setAcceptDrops(True)
        self.stack = QtWidgets.QStackedWidget()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # The bar: the scene, its pages, text or as printed, load the script.
        self.bar = QtWidgets.QWidget()
        bl = QtWidgets.QHBoxLayout(self.bar)
        bl.setContentsMargins(6, 4, 6, 4)
        self.scenes = QtWidgets.QComboBox()
        self.scenes.setEditable(True)
        self.scenes.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.scenes.setToolTip(TX.tr("The scene shown: choose one, or type its number, where it is or who is in it"))
        self.scenes.lineEdit().setPlaceholderText(TX.tr("Scene…"))
        self.scenes.completer().setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        self.scenes.completer().setCompletionMode(QtWidgets.QCompleter.CompletionMode.PopupCompletion)
        self.scenes.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.scenes.setMinimumContentsLength(10)  # the rest of a heading as the Page widens
        self.scenes.activated.connect(lambda i: self.go_to_scene(self.scenes.itemData(i)))
        bl.addWidget(self.scenes, 1)
        self.info = QtWidgets.QLabel()
        self.info.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.info.setMinimumWidth(0)
        bl.addWidget(self.info, 1)

        self.jump = QtWidgets.QComboBox()
        self.jump.setToolTip(TX.tr("Go to a page"))
        self.jump.activated.connect(lambda i: self.go_to_page(self.jump.itemData(i)))
        bl.addWidget(self.jump)
        self.as_text = QtWidgets.QToolButton(text=TX.tr("Text"), checkable=True, autoExclusive=True)
        self.as_print = QtWidgets.QToolButton(text=TX.tr("Original"), checkable=True, autoExclusive=True)
        self.as_print.setToolTip(TX.tr("The PDF's own pages, as printed"))
        self.as_text.clicked.connect(lambda: self.show_original(False))
        self.as_print.clicked.connect(lambda: self.show_original(True))
        # Text or Original, and Load script: into a » when the Page is narrow.
        self.bar_buttons = OverflowRow()
        self.bar_buttons.add(self.as_text)
        self.bar_buttons.add(self.as_print)
        self.load = QtWidgets.QToolButton(text=TX.tr("Load script…"))
        self.load.setToolTip(TX.tr("Load the script (PDF, Final Draft, Fountain): whole, a new draft of it, or more of it a file at a time (a scene's pages). Each scene keeps its takes"))
        self.load.clicked.connect(lambda: self.bring_in())
        self.bar_buttons.add(self.load, gap=12)
        bl.addWidget(self.bar_buttons)
        lay.addWidget(self.bar)
        self.thumb_pics = {}  # (clip, at) -> its picture
        self.thumb_uris = {}  # (clip, at) -> the picture as a tip shows it
        self.thumb_sound = set()  # (clip, at) the engine answered "no picture" for: sound alone
        self.thumb_poll = QtCore.QTimer(singleShot=True, interval=400)
        self.thumb_poll.timeout.connect(lambda: self.grid.viewport().update())
        from . import page_grid as G
        # The setups not shown: hidden by hand (kept with the scene); with no dialogue on
        # the page being read, while that setting is on; not saying the marked lines,
        # while asked for those only. One of the last two shown anyway is in shown_anyway.
        self.hide_silent = self.hide_silent_pref()
        self.order_by, self.own_order = "name", False  # how the setups run across, as the engine last answered
        self.only_covering = False
        self.shown_anyway = set()
        self.reading = None  # the page the list of pages says is being read (gone to, or scrolled to)
        self.auto_page = None  # the page the setups were last hidden by
        self.notes_stale = False  # the project changed since the takes' notes were read
        # Over the grid: what it shows, the setups hidden, adding takes; under it, what its marks mean.
        top = QtWidgets.QHBoxLayout()
        top.setContentsMargins(8, 4, 8, 2)
        self.showing = QtWidgets.QLabel()
        self.showing.setWordWrap(True)  # onto more lines, never holding the Page wide
        CT.dim(self.showing)
        top.addWidget(self.showing, 1)
        # There only while some setups are hidden: how many, and its list brings them back.
        self.hidden_button = CT.Button(owner.ctx, "", on_click=self.hidden_menu, key=False, menu=True)
        self.hidden_button.hide()
        top.addWidget(self.hidden_button)
        self.add_takes = QtWidgets.QToolButton(text=TX.tr("+ Add takes…"))
        self.add_takes.setToolTip(TX.tr("Clips whose transcripts say this scene's lines: tick them to add them as takes (or drop clips on the Page)"))
        self.add_takes.clicked.connect(self.offer_takes)
        top.addWidget(self.add_takes)
        self.more = QtWidgets.QToolButton()
        CT.tone(self.more, self.theme(), "warn")  # N more takes match: a call to look
        self.more.clicked.connect(self.offer_takes)
        self.more.hide()
        top.addWidget(self.more)
        self.body = QtWidgets.QWidget()
        rlay = QtWidgets.QVBoxLayout(self.body)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(2)
        rlay.addLayout(top)
        # The grid, and the whole scene at a glance in a strip at its right (the mini map).
        self.mini_map = self.mini_map_pref()
        self.minimap = G.MiniMap(self)
        self.minimap.hide()
        mid = QtWidgets.QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        mid.addWidget(self.stack, 1)
        mid.addWidget(self.minimap)
        rlay.addLayout(mid, 1)
        self.sel_panel = SelectionsPanel(self)
        rlay.addWidget(self.sel_panel)
        self.legend = QtWidgets.QLabel(TX.tr(
            "<span style='color:#b3b0a8'><span style='background:#4f8fd6'>&nbsp;&nbsp;</span> said as written &nbsp;&nbsp; "
            "<span style='background:{nearly_b}; color:{nearly_a}'>╱╱</span> nearly as written &nbsp;&nbsp; "
            "<span style='background:{differ_b}; color:{differ_a}'>╱╱</span> said differently &nbsp;&nbsp; "
            "<span style='color:#8a877f'>⬚</span> skipped &nbsp;&nbsp; "
            "<span style='color:#ff8a73'><b>×</b></span> restart &nbsp;&nbsp; "
            "<span style='background:#4f8fd6; color:white'>&nbsp;5&nbsp;</span> a setup in one column: passes that say the line</span>",
            nearly_b=G.NEARLY_B.name(), nearly_a=G.NEARLY_A.name(), differ_b=G.DIFF_B.name(), differ_a=G.DIFF_A.name()))
        self.legend.setContentsMargins(8, 2, 8, 4)
        self.legend.setWordWrap(True)  # onto more lines, never holding the Page wide
        rlay.addWidget(self.legend)
        lay.addWidget(self.body, 1)
        # No script yet.
        empty = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(empty)
        el.setContentsMargins(24, 24, 24, 24)
        msg = QtWidgets.QLabel("<b>" + TX.tr("The script") + "</b><br>" + TX.tr("Load the script for the whole production once: a PDF, a Final Draft file (.fdx) or Fountain. The Page then shows it a scene at a time.")
                               + "<br>" + TX.tr("Drop the file here, choose it, or paste the text below."))
        msg.setWordWrap(True)
        el.addWidget(msg)
        b = QtWidgets.QPushButton(TX.tr("Load the script…"))
        b.clicked.connect(lambda: self.bring_in())
        row = QtWidgets.QHBoxLayout()
        row.addWidget(b)
        row.addStretch(1)
        el.addLayout(row)
        self.paste = QtWidgets.QPlainTextEdit()
        self.paste.setPlaceholderText(TX.tr("…or paste the script here (laid out as printed, or Fountain), then Read it"))
        el.addWidget(self.paste, 1)
        rb = QtWidgets.QPushButton(TX.tr("Read it"))
        rb.clicked.connect(lambda: self.bring_in(text=self.paste.toPlainText()))
        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(rb)
        row2.addStretch(1)
        el.addLayout(row2)
        self.empty = empty
        self.column = G.Grid(self)
        self.grid = self.column
        self.grid.thumbs = self.grid_thumbs()
        self.original = OriginalPages(self)
        for wdg in (self.empty, self.column, self.original):
            self.stack.addWidget(wdg)
        self.script = None
        self.key = str(owner.ctx.args.get("scene") or "")
        self.wants_original = bool(owner.ctx.args.get("original"))
        self.shown_pages = []
        self.takes = []
        self.scene_lines = []
        self.filled = None  # the scenes the list was filled from
        self.groups_for = None  # (scene, takes) the setups were made for
        self.groups = []
        self.selections = []  # [{"clip", "name", "n", "a", "b", "first", "last"}]: numbered from 1
        self.words_cache = {}
        self.matching_signal = Matching(self)
        self.matching_signal.counted.connect(self.matching_counted)
        self.lining_poll = QtCore.QTimer(self, interval=120)  # while the engine lines takes up
        self.lining_poll.timeout.connect(self.lining_watch)
        self.lining_up = None  # the scene whose takes are being lined up on the thread
        self.lining_left = 0
        self.has_pdf = False  # whether the scene shown has a PDF's own pages to show

    def theme(self):
        try:
            return self.owner.ctx._shell.theme
        except Exception:  # noqa: BLE001
            return None

    def engine(self):
        return self.owner.ctx.engine

    def refresh(self):
        """Show what there is now: the script, the scene, its takes."""
        self.script = the_script(self.engine())
        scenes = scenes_of(self.script)
        if not self.script or not scenes:
            self.bar.hide()
            self.stack.setCurrentWidget(self.empty)
            self.map_changed()
            return
        self.bar.show()
        sig = [(sc["key"], sc["title"]) for sc in scenes]
        if sig != self.filled:
            self.scenes.blockSignals(True)
            self.scenes.clear()
            for sc in scenes:
                who = sc.get("who") or []
                self.scenes.addItem(sc["title"] + (f"  —  {', '.join(who)}" if who else ""), sc["key"])
            self.scenes.blockSignals(False)
            self.filled = sig
        found = find_scene(scenes, self.key) or (0, scenes[0])
        place, sc = found
        self.key = scene_key(sc, place)
        self.scenes.blockSignals(True)
        self.scenes.setCurrentIndex(place)
        self.scenes.lineEdit().setCursorPosition(0)  # its start showing: the scene's number
        self.scenes.blockSignals(False)
        self.takes = takes_of(self.engine(), self.script, self.key)
        n = len(self.takes)
        self.info.setText(f"{n} take{'s' if n != 1 else ''}" if n else TX.tr("no takes yet: drop clips here"))
        # The pages this scene is on, each whole: its other lines dimmed. Its own lines
        # carry their place in it ("_id"), for the passes saying each.
        pages = list(sc.get("pages") or [])
        mine = {id(l): k for k, l in enumerate(sc["lines"])}
        rows = []
        for pg in pages:
            lines = []
            for s2 in scenes:
                if s2.get(SCENE_FILE) != sc.get(SCENE_FILE):
                    continue  # of another file: its page 1 is another page 1
                for l in s2["lines"]:
                    if l.get("page") != pg:
                        continue
                    shown = dict(l, _id=mine[id(l)]) if id(l) in mine else dict(l)
                    if l["kind"] == "heading":  # its scene's number, drawn either side of it as printed
                        shown["number"] = s2.get("number", "")
                    lines.append((shown, id(l) in mine))
            rows.append((pg, lines))
        changed = pages != self.shown_pages
        self.shown_pages = pages
        self.scene_lines = sc["lines"]
        self.column.set_lines(rows)
        if changed:
            self.grid.marked = None
            self.grid.open, self.grid.picked, self.grid.readings = [], None, {}
            self.only_covering, self.shown_anyway, self.reading = False, set(), None
            self.selections = self.kept_selections()
        self.notes_stale = True
        self.show_takes(force=changed)
        if changed:
            self.sel_panel.fill()
        self.jump.clear()
        for pg in pages:
            self.jump.addItem(TX.tr("Page {page}", page=pg), pg)
        self.jump.setVisible(len(pages) > 1)
        # The scene's own file, where the script was loaded from more than one.
        mine = sc.get(SCENE_FILE) or {}
        fid = mine.get("file") if mine else self.script.get("file")
        has_pdf = (mine.get("kind") if mine else self.script.get("kind")) == "pdf" and bool(fid)
        self.has_pdf = has_pdf
        self.bar_buttons.set_shown(self.as_text, has_pdf)
        self.bar_buttons.set_shown(self.as_print, has_pdf)
        self.as_text.setChecked(not self.wants_original)
        self.as_print.setChecked(self.wants_original)
        if has_pdf and self.wants_original:
            path = file_path(self.engine(), fid)
            index = (mine.get("pages") if mine else self.script.get("pdf_pages")) or {}
            if path:
                self.original.set_pages(path, [index[pg] for pg in pages if pg in index])
                self.stack.setCurrentWidget(self.original)
                self.map_changed()
                return
        self.stack.setCurrentWidget(self.column)
        self.map_changed()
        if changed:
            QtCore.QTimer.singleShot(0, self.to_scene)

    # The takes, by setup, lined up (step 2) and shown in the grid (step 3).

    def nearly(self):
        """The Nearly setting as a share (0.8): a speech said differently with at least
        this much of it as written shows as nearly as written."""
        try:
            pct = self.engine().preferences(NEARLY_PREF).get(NEARLY_PREF, NEARLY_DEFAULT)
        except Exception:  # noqa: BLE001
            pct = NEARLY_DEFAULT
        return max(0.5, min(1.0, float(pct) / 100))

    def set_nearly(self, pct):
        """The Nearly setting changed: every take graded again as it is (nothing lined up
        again)."""
        pct = max(50, min(100, round(pct)))
        try:
            self.engine().set_preference(NEARLY_PREF, pct)
        except Exception:  # noqa: BLE001
            pass
        graded = {t["clip"]: t for t in scene_takes(self.engine(), self.key)[0]}
        for g in self.groups:
            for t in g["takes"]:
                now = graded.get(t["clip"])
                if now is not None:
                    t["passes"], t["best"] = now["passes"], now["best"]
        self.grid.opened_changed()
        self.grid.viewport().update()
        self.map_changed()

    def slate_differences(self):
        """The scene's takes whose name and sound file say different slates, asked about
        (again for those chosen before); what ask_slates answers, None with no takes."""
        if not self.takes:
            return None
        from .actions import Context
        got = ask_slates(Context(self.owner.ctx._shell, None), list(self.takes), again=True)
        if got and got.get("went_by"):
            self.show_takes(force=True)
        return got

    def line_up_again(self):
        """The scene's takes lined up afresh by the engine, shown when they are."""
        if not scene_bin(self.script, self.key) or not self.takes:
            return False
        try:
            left = self.engine().line_up_takes(self.key, again=True)["takes"]
        except Exception:  # noqa: BLE001
            return False
        self.groups_for = None
        self.lining(left)
        self.show_takes(force=True)
        return True

    def lining(self, left):
        """The engine is lining `left` of this scene's takes up: watched until it has."""
        self.lining_up, self.lining_left = (self.key, left) if left else (None, 0)
        if left:
            self.lining_poll.start()

    def lining_watch(self):
        """How far the engine has got: the takes shown once all are lined up."""
        key = self.lining_up
        if key is None:
            self.lining_poll.stop()
            return
        try:
            left = self.engine().scene_takes(key).get("lining_up", 0)
        except Exception:  # noqa: BLE001
            left = 0
        if left:
            if left != self.lining_left:
                self.lining_left = left
                self.say_showing()
            return
        self.lining_poll.stop()
        self.lining_up, self.lining_left = None, 0
        if key == self.key:
            self.show_takes(force=True)

    def show_takes(self, force=False):
        from . import page_grid as G
        now = (self.key, tuple(self.takes))
        if now == self.groups_for and not force:
            self.show_groups()
            return
        self.groups_for = now
        e = self.engine()
        takes, left, across = scene_setups(e, self.key) if self.takes else ([], 0, {"setups": [], "order": self.order_by, "own_order": False})
        self.order_by, self.own_order = across["order"], across["own_order"]
        by = {}
        for t in takes:
            by.setdefault(t["setup"], []).append(t)
        if left and self.lining_up != self.key:
            self.lining(left)  # the engine lining them up on its thread: shown when done
        order = [s for s in across["setups"] if s in by]  # as the engine orders them: the scene's own order, else the setting's
        order += [s for s in sorted(by, key=G.setup_key) if s not in set(order)]
        # Each setup as it was left; one never touched is one narrow column, whatever its
        # place in the order, so moving a setup or adding one changes no other.
        modes = self.setup_modes()
        off = self.thumbs()
        self.groups = [{"id": sid, "mode": modes.get(sid) if modes.get(sid) in ("open", "comb", "hide") else G.START_MODE,
                        "thumb": off.get(sid, True) is not False, "takes": sorted(by[sid], key=lambda t: G.take_order(t["short"]))} for sid in order]
        self.notes_stale = False  # read with the takes
        self.show_groups()
        self.matching = None
        QtCore.QTimer.singleShot(50, self.count_matching)

    def show_groups(self):
        """The grid shown from the setups as they are now, those hidden left out, and the
        line and the button over it saying what shows and how many are hidden."""
        self.grid.hidden = self.hidden_setups()
        self.grid.set_groups(self.groups)
        self.say_showing()
        self.map_changed()

    def say_showing(self):
        """"8 of 12 setups showing · 2 expanded · 1 over the page", and "4 hidden" on its
        button while some are."""
        hidden = self.grid.hidden
        n = len(self.groups)
        n_open = sum(1 for g in self.groups if g["mode"] == "open" and g["id"] not in hidden)
        over = len(self.grid.open)
        said = [TX.tr("{shown} of {total} setups showing", shown=n - len(hidden), total=n) if hidden else TX.trn("{n} setup", "{n} setups", n)]
        if n_open:
            said.append(TX.tr("{count} expanded", count=n_open))
        if over:
            said.append(TX.tr("{count} over the page", count=over))
        if self.lining_up == self.key and self.lining_left:
            said.append(TX.trn("lining up {n} take…", "lining up {n} takes…", self.lining_left))
        self.showing.setText(" · ".join(said))
        self.hidden_button.setText(TX.tr("{count} hidden", count=len(hidden)))
        self.hidden_button.setToolTip(TX.trn("{n} setup not shown: the list shows one again, or all", "{n} setups not shown: the list shows one again, or all", len(hidden)))
        self.hidden_button.setVisible(bool(hidden))

    def count_matching(self):
        """How many more clips' transcripts say this scene's lines: "2 more takes match".
        A search a line: on a thread, on a connection of its own."""
        import threading
        from editbrain.client import Engine
        key, path = self.key, self.engine().path

        def work():
            w = None
            try:
                w = Engine(path)
                n = len(suggest(w, None, key))
            except Exception:  # noqa: BLE001
                n = 0
            finally:
                if w is not None:
                    w.close()
            self.matching_signal.counted.emit(key, n)

        threading.Thread(target=work, daemon=True, name=f"matching scene {key}").start()

    def matching_counted(self, key, n):
        if key != self.key:
            return
        self.more.setText(TX.trn("{n} more take matches", "{n} more takes match", n))
        self.more.setVisible(n > 0)

    def setup_modes(self):
        from . import page_grid as G
        b = scene_bin(self.script, self.key)
        if not b:
            return {}
        try:
            return (self.engine().view(b).get(b, {}) or {}).get(G.MODES_VIEW) or {}
        except Exception:  # noqa: BLE001
            return {}

    def set_setup_modes(self, ids, mode):
        """Setups `ids` hidden, one column each or a column for each take ("hide", "comb",
        "open"), kept with the scene."""
        from . import page_grid as G
        ids = set(ids)
        for g in self.groups:
            if g["id"] in ids:
                g["mode"] = mode
        if mode == "hide":
            self.shown_anyway -= ids  # hidden by hand now, whatever else would hide it
        b = scene_bin(self.script, self.key)
        if b:
            try:
                self.engine().set_view(b, G.MODES_VIEW, {g["id"]: g["mode"] for g in self.groups})
            except Exception:  # noqa: BLE001
                pass
        self.show_groups()

    def setup_order(self):
        """The scene's setups in the order they were dragged into (kept with it), or []."""
        from . import page_grid as G
        b = scene_bin(self.script, self.key)
        if not b:
            return []
        try:
            return list((self.engine().view(b).get(b, {}) or {}).get(G.ORDER_VIEW) or [])
        except Exception:  # noqa: BLE001
            return []

    def custom_order(self):
        """Whether the scene's setups are in an order of its own (moved into by hand),
        not the one every scene follows."""
        return self.own_order

    def sort_setups(self):
        """The scene's own order forgotten: its setups run as every scene's do again."""
        from . import page_grid as G
        b = scene_bin(self.script, self.key)
        if b:
            try:
                self.engine().set_view(b, G.ORDER_VIEW, [])
            except Exception:  # noqa: BLE001
                pass
        self.show_takes(force=True)
        return True

    def set_order(self, by):
        """Every scene's setups run across `by` name, or by where they start, the
        earliest at the left or the right (a setting); the scene shown gives up an order
        of its own for it."""
        try:
            self.engine().set_preference(ORDER_SETUPS, by)
        except Exception:  # noqa: BLE001
            return False
        if self.own_order:
            return self.sort_setups()
        self.show_takes(force=True)
        return True

    def order_menu(self, m):
        """The Order setups submenu: the three orders, the one every scene follows
        ticked, and the scene's own order given up."""
        o = m.sub(TX.tr("Order setups"), help="panel/pages")
        for by, title in ORDER_CHOICES.items():
            o.command("page.order_setups", TX.tr(title), checked=self.order_by == by and not self.own_order, by=by)
        o.sep()
        o.command("page.setup_order", why=None if self.own_order else TX.tr("this scene's setups were not moved by hand"))

    def move_setup(self, sid, to, shown=None):
        """Setup `sid` moved to place `to` among those `shown` (else all): the setups in
        that order across the grid, kept with the scene."""
        from . import page_grid as G
        order = [g["id"] for g in self.groups]
        new = G.moved_order(order, list(shown) if shown is not None else order, sid, to)
        if new == order:
            return
        by = {g["id"]: g for g in self.groups}
        self.groups = [by[s] for s in new]
        self.own_order = True
        b = scene_bin(self.script, self.key)
        if b:
            try:
                self.engine().set_view(b, G.ORDER_VIEW, new)
            except Exception:  # noqa: BLE001
                pass
        self.show_groups()

    def set_setup_mode(self, sid, mode):
        self.set_setup_modes([sid], mode)

    def set_shown_modes(self, mode):
        """Every setup the grid is showing expanded ("open") or collapsed ("comb"). Those changed."""
        hidden = self.grid.hidden
        ids = [g["id"] for g in self.groups if g["id"] not in hidden and g["mode"] != mode]
        if ids:
            self.set_setup_modes(ids, mode)
        return ids

    # The setups by the page being read: those that say a speech on it, and those that don't.

    def page_in_view(self):
        """The page being read, in the text or in a PDF's own pages."""
        if self.stack.currentWidget() is self.original and self.shown_pages:
            _, h = self.original.page_size()
            k = int((self.original.verticalScrollBar().value() + 8) // (h + 12))
            return self.shown_pages[max(0, min(len(self.shown_pages) - 1, k))]
        return self.column.page_in_view()

    def setups_saying(self, page):
        """(the setups with a take that says a speech on `page`, those whose takes say
        none there), as the engine says of each take (its "pages"). A setup with a take
        still being lined up, and none that says one there, is in neither: not known yet."""
        page = str(page)
        yes, no = [], []
        for g in self.groups:
            if any(page in [str(pg) for pg in t.get("pages") or []] for t in g["takes"]):
                yes.append(g["id"])
            elif not any(t.get("pages") is None and t.get("words") for t in g["takes"]):
                no.append(g["id"])
        return yes, no

    def covering(self, marked):
        """The setups with a pass that says one of the lines `marked` (first, last)."""
        from . import page_grid as G
        return [g["id"] for g in self.groups
                if any(p["lines"].get(ln, {}).get("status") in G.SAY for t in g["takes"] for p in t["passes"] or [] for ln in range(marked[0], marked[1] + 1))]

    def hidden_setups(self):
        """{setup: why} for the setups not shown now: "hand" (hidden by its right-click,
        kept with the scene), "page" (none of its takes says a speech on the page being
        read, while Hide setups with no dialogue on this page is on) or "lines" (no pass
        of it says the marked lines, while only those are asked for)."""
        out = {g["id"]: "hand" for g in self.groups if g["mode"] == "hide"}
        if self.hide_silent and self.groups:
            page = self.reading if self.reading in self.shown_pages else self.page_in_view()
            self.auto_page = page
            if page is not None:
                for sid in self.setups_saying(page)[1]:
                    if sid not in self.shown_anyway:
                        out.setdefault(sid, "page")
        marked = self.grid.marked
        if self.only_covering and marked:
            covering = set(self.covering(marked))
            for g in self.groups:
                if g["id"] not in covering and g["id"] not in self.shown_anyway:
                    out.setdefault(g["id"], "lines")
        return out

    # The mini map: the scene's coverage at a glance, at the grid's right.

    def mini_map_pref(self):
        """Whether the mini map shows (a setting, on unless turned off)."""
        try:
            return self.engine().preferences(MINI_MAP).get(MINI_MAP) is not False
        except Exception:  # noqa: BLE001
            return True

    def set_mini_map(self, on):
        """The mini map shown or not: kept as a setting."""
        try:
            self.engine().set_preference(MINI_MAP, bool(on))
        except Exception:  # noqa: BLE001
            pass
        self.mini_map = bool(on)
        self.map_changed()

    def map_changed(self):
        """What the mini map shows has changed (the takes, how the setups show, their
        order, where the lines are): it is there while the grid is, with setups to show."""
        mm = getattr(self, "minimap", None)
        if mm is None or not hasattr(self, "groups"):
            return
        mm.setVisible(self.mini_map and bool(self.groups) and self.stack.currentWidget() is self.column)
        mm.invalidate()

    def view_moved(self):
        """The grid scrolled, down or across: the mini map's frame follows."""
        mm = getattr(self, "minimap", None)
        if mm is not None and mm.isVisible():
            mm.update()

    def hide_silent_pref(self):
        """Whether setups with no dialogue on the page being read are hidden (a setting)."""
        try:
            return self.engine().preferences(HIDE_SILENT).get(HIDE_SILENT) is True
        except Exception:  # noqa: BLE001
            return False

    def set_hide_silent(self, on):
        """Hide setups with no dialogue on this page turned on or off: kept as a setting."""
        try:
            self.engine().set_preference(HIDE_SILENT, bool(on))
        except Exception:  # noqa: BLE001
            pass
        self.apply_hide_silent(on)

    def apply_hide_silent(self, on):
        """The setting as it now is: the setups with no dialogue on the page being read
        go, or come back; they follow the page from here on."""
        if bool(on) == self.hide_silent:
            return
        self.hide_silent = bool(on)
        self.shown_anyway = set()
        self.show_groups()

    def marked_words(self):
        """The marked lines in words ("lines 3–5"), counted among the dialogue; "" with none."""
        if not self.grid.marked:
            return ""
        nums = self.grid.dialogue_numbers()
        a, b = (nums.get(ln, ln + 1) for ln in self.grid.marked)
        return f"line {a}" if a == b else f"lines {a}–{b}"

    def set_only_covering(self, on):
        """Only the setups with a pass that says the marked lines shown, or all again.
        False with no lines marked."""
        if on and not self.grid.marked:
            self.owner.ctx.tip(TX.tr("Shift-click lines on the page to mark a stretch first"), self.grid)
            return False
        self.only_covering = bool(on)
        self.shown_anyway = set()
        self.show_groups()
        return True

    def show_setup(self, sid):
        """Setup `sid` shown again if it is hidden (one hidden by the page or the marked
        lines: anyway, until the scene changes), brought into sight across the grid, its
        heading lit for a moment."""
        why = self.grid.hidden.get(sid)
        if why == "hand":
            from . import page_grid as G
            self.set_setup_modes([sid], G.START_MODE)
        elif why:
            self.shown_anyway.add(sid)
            self.show_groups()
        return self.grid.show_setup(sid)

    def show_all_setups(self):
        """Every hidden setup shown: those hidden by hand back as one column each, Hide
        setups with no dialogue on this page turned off, and the marked lines no longer
        narrowing them. How many came back."""
        from . import page_grid as G
        n = len(self.grid.hidden)
        by_hand = [g["id"] for g in self.groups if g["mode"] == "hide"]
        self.only_covering = False
        self.shown_anyway = set()
        if self.hide_silent:
            self.set_hide_silent(False)
        if by_hand:
            self.set_setup_modes(by_hand, G.START_MODE)
        else:
            self.show_groups()
        return n

    def hidden_menu(self, at=None):
        """The hidden setups, under what hid each: one chosen shows it again; Show all,
        all of them. Under the "N hidden" button."""
        from . import menus as M
        hidden = self.grid.hidden
        if at is None:
            at = self.hidden_button.mapToGlobal(QtCore.QPoint(0, self.hidden_button.height()))
        m = M.Menu(self.owner.ctx, "page.hidden", help="panel/pages", parent=self, thing={"scene": self.key})
        whys = (("hand", TX.tr("Hidden by hand")), ("page", TX.tr("No dialogue on page {auto_page}", auto_page=self.auto_page)), ("lines", TX.tr("Not saying {words}", words=self.marked_words())))
        for why, title in whys:
            ids = [g for g in self.groups if hidden.get(g["id"]) == why]
            if not ids:
                continue
            m.section(f"{title} · {len(ids)}")
            for g in ids:
                nt = len(g["takes"])
                m.command("page.show_setup", TX.trn("{setup} · {n} take", "{setup} · {n} takes", nt, setup=g["id"]), setup=g["id"])
        m.sep()
        m.command("page.show_all_setups", TX.tr("Show all"), why=None if hidden else TX.tr("no setup is hidden"))
        m.exec(at)
        return True

    def pop_up(self, kept):
        """A small pop-up of the Page's (gone at a click away), the one before it that
        was kept as `kept` let go."""
        old = getattr(self, kept, None)
        if old is not None and shiboken6.isValid(old[0]):
            old[0].deleteLater()
        pop = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        pop.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        return pop

    # Finding a setup: by its name, a take's or a note on a pass.

    def setups_matching(self, text):
        """The setups whose name, a take's name or a pass's note has `text` in it."""
        q = text.strip().lower()
        self.fresh_notes()
        return [g["id"] for g in self.groups
                if q in " ".join([g["id"]] + [t["name"] for t in g["takes"]] + [n for t in g["takes"] for n in (t.get("notes") or {}).values()]).lower()]

    def find_setup(self, text=""):
        """Setup found by `text` (its name, a take's, a note) brought into sight, shown
        if it was hidden; with none given, a small list to type into, under the line
        over the grid. The setup gone to, or None."""
        if text:
            hits = self.setups_matching(text)
            if not hits:
                self.owner.ctx.tip(TX.tr("No setup, take or note has “{text}” in it", text=text), self.grid)
                return None
            self.show_setup(hits[0])
            return hits[0]
        ctx = self.owner.ctx
        th = ctx.theme
        pop = self.pop_up("finding")
        pl = QtWidgets.QVBoxLayout(pop)
        pl.setContentsMargins(*[int(th.size("space_3"))] * 4)
        pl.setSpacing(int(th.size("space_2")))
        field = QtWidgets.QLineEdit()
        field.setPlaceholderText(TX.tr("Find: setup, take or note"))
        field.setClearButtonEnabled(True)
        pl.addWidget(field)
        lst = QtWidgets.QListWidget()
        pl.addWidget(lst, 1)
        by = {g["id"]: g for g in self.groups}

        def fill():
            lst.clear()
            for sid in self.setups_matching(field.text()):
                nt = len(by[sid]["takes"])
                it = QtWidgets.QListWidgetItem(f"{sid}  ·  {nt} take{'s' if nt != 1 else ''}" + ("  ·  hidden" if sid in self.grid.hidden else ""))
                it.setData(QtCore.Qt.ItemDataRole.UserRole, sid)
                lst.addItem(it)
            lst.setCurrentRow(0)

        def go(item=None):
            item = item or lst.currentItem()
            lst.window().close()  # (the pop-up, by its list: the calls hold nothing that holds them)
            if item is not None:
                self.show_setup(item.data(QtCore.Qt.ItemDataRole.UserRole))

        field.textChanged.connect(lambda _: fill())
        field.returnPressed.connect(lambda: go())
        lst.itemClicked.connect(go)
        fill()
        self.finding = (pop, field, lst, go)
        anchor = QtCore.QRect(self.showing.mapToGlobal(QtCore.QPoint(0, 0)), self.showing.size())
        scr = QtGui.QGuiApplication.screenAt(anchor.center()) or self.screen()
        room = scr.availableGeometry()
        row_h = int(th.size("row_h"))
        size = QtCore.QSize(row_h * 12, min(row_h * 14, row_h * (4 + len(self.groups)))).expandedTo(pop.minimumSizeHint()).boundedTo(room.size())
        pop.resize(size)
        pop.move(place_popup(anchor, size, room))
        pop.show()
        field.setFocus()
        return None

    def menu(self, at, page=None):
        """The Page's own menu (its ⋯, and a right-click on the page) at global point
        `at`, for sheet `page` (not given: the page being read): what the grid shows of
        the setups, then the Page's commands. False with no script."""
        from . import menus as M
        if not self.script or self.stack.currentWidget() is self.empty:
            return False
        page = (self.reading if self.reading in self.shown_pages else self.page_in_view()) if page is None else page
        none = None if self.groups else TX.tr("this scene has no takes")
        hidden = self.grid.hidden
        shown = [g for g in self.groups if g["id"] not in hidden]
        m = M.Menu(self.owner.ctx, "page.sheet", TX.tr("Scene {scene} · page {page}", scene=self.key, page=page) if page not in (None, "title") else TX.tr("Scene {scene}", scene=self.key),
                   help="panel/pages", parent=self, own=True, thing={"scene": self.key, "page": page})
        m.command("page.hide_without_dialogue", checked=self.hide_silent)
        words = self.marked_words()
        m.command("page.only_covering", TX.tr("Only setups that cover {words}", words=words) if words else None, checked=self.only_covering,
                  why=None if words else TX.tr("Shift-click lines on the page to mark a stretch first"))
        m.command("page.show_all_setups", why=none or (None if hidden else TX.tr("no setup is hidden")))
        m.sep()
        m.command("page.expand_all", why=none or (None if any(g["mode"] != "open" for g in shown) else TX.tr("every setup showing is expanded")))
        m.command("page.collapse_all", why=none or (None if any(g["mode"] == "open" for g in shown) else TX.tr("every setup showing is one column")))
        m.command("page.find_setup", why=none)
        self.order_menu(m)
        m.sep()
        m.command("page.close_all", why=None if self.grid.open else TX.tr("no take is open over the page"))
        m.command("page.line_up_again", why=None if self.takes else TX.tr("this scene has no takes"))
        m.command("page.slate_differences", why=None if self.takes else TX.tr("this scene has no takes"))
        m.command("page.delete_chosen", why=None if self.chosen_takes() else TX.tr("click a take's column first, to open it over the page"))
        m.sep()
        m.command("page.take_thumbnails", TX.tr("Thumbnails over the setups"), checked=self.grid.thumbs)
        m.command("page.mini_map", checked=self.mini_map)
        m.command("page.original", TX.tr("Show the text") if self.wants_original else TX.tr("Show the PDF's own pages"), why=None if self.has_pdf else TX.tr("this scene's script is not a PDF"))
        m.command("page.previous_scene")
        m.command("page.next_scene")
        m.sep()
        m.command("page.load_script")
        m.command("page.replace_script")
        m.exec(at)
        return True

    def follow_source(self, clip):
        """Clip `clip` in the source monitor: if it is one of this scene's takes, opened
        over the page (already open: kept as it is), its column lit, its resets drawn."""
        t = next((t for g in self.groups for t in g["takes"] if t["clip"] == clip), None)
        if t is None:
            return
        if any(o["clip"] == clip for o in self.grid.open):
            if not self.grid.picked or self.grid.picked[0] != clip:
                self.grid.pick(clip, len(t["passes"] or []) or 0)
            return
        self.grid.open_take(t)

    def marked_changed(self):
        """The lines marked on the page changed: the setups narrowed to those that say
        them follow; with none marked now, all show again."""
        if self.only_covering:
            if not self.grid.marked:
                self.only_covering = False
            self.show_groups()

    def opened_changed(self):
        """A take opened over the page or closed, or another pass picked."""
        self.say_showing()

    def play_take_line(self, take, ln, p=None):
        """Take `take` saying scene line `ln` (pass `p`'s words there, else its best
        pass's), marked in the source monitor and played from the in."""
        if p is None or ln not in p["lines"] or not p["lines"][ln].get("said"):
            from . import page_grid as G
            p = G.best_reading(take, ln)
        if p is None:
            self.owner.ctx.tip(TX.tr("{name} doesn't say this line", name=take["name"]), self.grid)
            return
        r = p["lines"][ln]
        # The take open over the page with the pass played picked, before the source
        # monitor has it (follow_source then leaves it so): the page keeps its place.
        g = self.grid
        if not any(o["clip"] == take["clip"] for o in g.open):
            g.open = [take]  # as the source monitor opening it does
        if g.picked != (take["clip"], p["n"]):
            g.picked = (take["clip"], p["n"])
        g.opened_changed()
        e = self.engine()
        try:
            from . import words as W
            e.set_monitor("source")
            e.play_clip(take["clip"])
            i, o = W.bounds(e, {"clip": take["clip"]}, r["first"], r["last"])
            e.set_marks(take["clip"], i, o)
            _, rate = take_words(e, take["clip"])
            if rate:
                e.seek_frame(i * rate[0] // (705_600_000 * rate[1]))
            e.play()
        except Exception as ex:  # noqa: BLE001
            self.owner.ctx.say(f"page: {ex}")

    def show_take_place(self, take, place, p=None):
        """Take `take` loaded in the source monitor at about `place` on the page (a scene
        line's number plus how far down it), where it says no line there: by pass `p`,
        else the pass the engine goes by. The take is open over the page, that pass
        picked. What the engine answered, or None when it can't say."""
        from .actions import Context
        got = show_take_place_action(Context(self.owner.ctx._shell, None), scene=self.key, clip=take["clip"], place=place, n=p["n"] if p else None)
        if not got:
            return None
        # Open over the page with the pass gone by picked, before the source monitor's
        # news of it comes (follow_source then leaves it so): the page keeps its place.
        g = self.grid
        if not any(o["clip"] == take["clip"] for o in g.open):
            g.open = [take]
        g.picked = (take["clip"], got["pass"])
        g.opened_changed()
        return got

    # Pictures and notes (step 4): a picture over each setup's columns (on or off for
    # each setup) and in an open take's tip; a note on each pass, typed where it is asked for.

    THUMBS_VIEW = "page.thumbnails"  # on a scene's bin: {setup: false} where they are off

    def thumbs(self):
        b = scene_bin(self.script, self.key)
        if not b:
            return {}
        try:
            return (self.engine().view(b).get(b, {}) or {}).get(self.THUMBS_VIEW) or {}
        except Exception:  # noqa: BLE001
            return {}

    def set_thumb(self, setup, on):
        """Setup `setup`'s picture over its columns (while the grid shows them) and in its
        takes' tips, or none: kept with the scene."""
        b = scene_bin(self.script, self.key)
        if b:
            t = dict(self.thumbs())
            t[setup] = bool(on)
            try:
                self.engine().set_view(b, self.THUMBS_VIEW, t)
            except Exception:  # noqa: BLE001
                pass
        for g in self.groups:
            if g["id"] == setup:
                g["thumb"] = bool(on)
        self.show_groups()

    def grid_thumbs(self):
        """Whether the grid shows a picture over each setup's heading (a setting)."""
        try:
            return self.engine().preferences(GRID_THUMBS).get(GRID_THUMBS) is True
        except Exception:  # noqa: BLE001
            return False

    def set_grid_thumbs(self, on):
        """The grid's pictures over its setups' headings shown, or not: kept as a setting."""
        try:
            self.engine().set_preference(GRID_THUMBS, bool(on))
        except Exception:  # noqa: BLE001
            pass
        self.grid.set_thumbs(on)

    def thumb_of(self, clip, at):
        """A take's picture at `at` (flicks into it), or None while it's made."""
        key = (clip, at)
        if key in self.thumb_pics:
            return self.thumb_pics[key]
        try:
            got = self.engine().thumbnails([clip], width=128, at=[at])
        except Exception:  # noqa: BLE001
            return None
        g = got[0] if got else None
        if not g or g["pending"]:
            self.thumb_poll.start()
            return None
        if g["error"]:
            self.thumb_pics[key] = None
            if g["error"] == "no picture":
                self.thumb_sound.add(key)
            return None
        img = QtGui.QImage(g["rgb"], g["width"], g["height"], g["width"] * 3, QtGui.QImage.Format.Format_RGB888).copy()
        self.thumb_pics[key] = QtGui.QPixmap.fromImage(img)
        return self.thumb_pics[key]

    def sound_only(self, clip, at):
        """Whether the engine answered that this take has no picture: sound alone."""
        return (clip, at) in self.thumb_sound

    def thumb_uri(self, clip, at):
        """A take's picture as a tip shows it (an image in the tip's own text), or "" while
        it's made."""
        key = (clip, at)
        if key not in self.thumb_uris:
            pm = self.thumb_of(clip, at)
            if pm is None or pm.isNull():
                return ""
            data = QtCore.QByteArray()
            buf = QtCore.QBuffer(data)
            buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
            pm.save(buf, "PNG")
            buf.close()
            self.thumb_uris[key] = "data:image/png;base64," + bytes(data.toBase64()).decode("ascii")
        return self.thumb_uris[key]

    def fresh_notes(self):
        """The takes' notes as the engine has them now, read again if the project has
        changed since (an undo, a note written by a script)."""
        if not self.notes_stale:
            return
        self.notes_stale = False
        got = notes_of(self.engine(), self.script, self.key)
        for g in self.groups:
            for t in g["takes"]:
                t["notes"] = got.get(t["clip"], {})

    def notes_of_take(self, take):
        """{pass number: note} written on a take's passes."""
        self.fresh_notes()
        return take.get("notes") or {}

    def edit_note(self, take, n, at=None):
        """Pass `n` of `take` noted in a small field at global point `at` (not given: at
        the pointer), where it was asked for: Enter keeps it (script.pass_note, one undo
        step; emptied, the note is taken off), Esc or a click away leaves it as it was."""
        ctx = self.owner.ctx
        th = ctx.theme
        pop = self.pop_up("noting")
        pl = QtWidgets.QVBoxLayout(pop)
        pl.setContentsMargins(*[int(th.size("space_3"))] * 4)
        pl.setSpacing(int(th.size("space_2")))
        pl.addWidget(CT.dim(QtWidgets.QLabel(f"{take['name']} · pass {n} · {self.grid.pass_words(take, [p['n'] for p in take['passes'] or []].index(n))}")))
        field = QtWidgets.QLineEdit(self.notes_of_take(take).get(n, ""))
        field.setPlaceholderText(TX.tr("Note"))
        field.setMinimumWidth(int(th.size("row_h")) * 12)
        pl.addWidget(field)

        def keep():
            text = field.text()
            field.window().close()  # (the pop-up, by its field: the call holds nothing that holds it)
            self.note_typed(take["clip"], n, text)

        field.returnPressed.connect(keep)
        self.noting = (pop, field, keep)
        at = at if at is not None else QtGui.QCursor.pos()
        scr = QtGui.QGuiApplication.screenAt(at) or self.screen()
        pop.adjustSize()
        pop.move(place_popup(QtCore.QRect(at, QtCore.QSize(1, 1)), pop.size(), scr.availableGeometry()))
        pop.show()
        field.setFocus()
        field.selectAll()
        return field

    def note_typed(self, clip, n, text):
        """A pass's note as typed: kept with the scene if it has changed."""
        text = text.strip()
        if notes_of(self.engine(), self.script, self.key).get(clip, {}).get(n, "") == text:
            return
        pass_note_action(__import__("editbrain_shell.actions", fromlist=["Context"]).Context(self.owner.ctx._shell, None),  # not text
                         scene=self.key, clip=clip, n=n, note=text)
        self.notes_stale = True

    # Selections (step 5): a take's pass, from one line to another, trimmed to the word;
    # numbered, listed under the grid, each played, marked, spliced in or overwritten;
    # all played in order, or spliced in at the playhead as one undo step.

    SELECTIONS_VIEW = "page.selections"  # on a scene's bin: the list, kept by the engine

    def kept_selections(self):
        """The scene's selections as the engine keeps them, each with its in and out."""
        if not scene_bin(self.script, self.key):
            return []
        try:
            return self.engine().selections(self.key)
        except Exception:  # noqa: BLE001
            return []

    def selections_changed(self):
        """The list as the engine now has it, shown."""
        self.selections = self.kept_selections()
        self.sel_panel.fill()
        self.grid.viewport().update()

    def add_selection(self, take, p, a, b, add=False):
        """Lines a to b (scene line numbers) of take `take`, pass `p` (None: the pass that
        says most of them), a selection: added to the list with `add`, else the list."""
        try:
            sel = self.engine().add_selection(self.key, take["clip"], a, b, n=p["n"] if p else None, add=add)["selection"]
        except Exception:  # noqa: BLE001  (it says none of them)
            self.owner.ctx.tip(TX.tr("{name} doesn't say those lines", name=take["name"]), self.grid)
            return None
        self.selections_changed()
        return sel

    def chosen_takes(self):
        """The takes Delete takes off the scene (clip ids): those open over the page."""
        return [t["clip"] for t in self.grid.open]

    def remove_takes(self, clips):
        """Takes `clips` off this scene, one undo step; the clips stay in their bins."""
        for c in clips:
            if any(t["clip"] == c for t in self.grid.open):
                self.grid.close_take(c)
        return self.owner.ctx.run("script.remove_takes", scene=self.key, clips=list(clips))

    def delete_chosen(self):
        """What Delete does on the Page: in the list of selections, the chosen one off
        the list; else the chosen takes off the scene. False with nothing chosen."""
        sels = self.sel_panel.list
        if sels.hasFocus() and 0 <= sels.currentRow() < len(self.selections):
            self.remove_selection(sels.currentRow())
            return True
        clips = self.chosen_takes()
        if not clips:
            return False
        self.remove_takes(clips)
        return True

    def remove_selection(self, k):
        if 0 <= k < len(self.selections):
            self.engine().change_selection(self.key, k, remove=True)
            self.selections_changed()

    def trim_selection(self, k, first=None, last=None):
        """Selection k's words from `first` to `last` (word rows of its take)."""
        self.engine().change_selection(self.key, k, first=first, last=last)
        self.selections_changed()

    def take_rows(self, clip):
        if clip not in self.words_cache:
            self.words_cache[clip] = take_words(self.engine(), clip)
        return self.words_cache[clip]

    def sel_bounds(self, sel):
        """A selection's in and out in its take (flicks), as Mark in/out puts them."""
        if sel.get("in") is None:
            raise RuntimeError(TX.tr("{name} no longer has those words", name=sel['name']))
        return sel["in"], sel["out"]

    def load_selection(self, sel, play=False):
        """A selection's take in the source monitor, marked round its words, at its in."""
        e = self.engine()
        i, o = self.sel_bounds(sel)
        e.set_monitor("source")
        e.play_clip(sel["clip"])
        e.set_marks(sel["clip"], i, o)
        _, rate = self.take_rows(sel["clip"])
        if rate:
            e.seek_frame(i * rate[0] // (705_600_000 * rate[1]))
        if play:
            e.play()
        # The shell's own idea of the source monitor caught up, for the edits that read it.
        sh = self.owner.ctx._shell
        t0 = QtCore.QElapsedTimer()
        t0.start()
        while t0.elapsed() < 1500 and (sh.monitor_states["source"].target != sel["clip"] or sh.monitor_states["source"].mark_out != o):
            QtWidgets.QApplication.processEvents()
        return i, o

    def cut_selection(self, sel, kind):
        """A selection spliced in ("insert") or overwritten into the record monitor's
        sequence at its mark in, else its playhead (SpliceSelections, the one alone); the
        source monitor shows it, marked."""
        from . import actions as A
        ctx = A.Context(self.owner.ctx._shell, None)
        try:
            A.asked(ctx, lambda **choices: self.engine().splice_selections(self.key, index=self.selections.index(sel), kind=kind, show=True, **choices))
        except Exception as ex:  # noqa: BLE001
            self.owner.ctx.say(f"{'Overwrite' if kind == 'overwrite' else 'Splice in'}: {ex}")

    def splice_all(self):
        """Every selection in order spliced into the record monitor's sequence at its
        playhead, end to end, as one undo step; the playhead after the last."""
        from . import actions as A
        if not self.selections:
            self.owner.ctx.tip(TX.tr("No selections: drag down a take's column or a pass's bar"), self.sel_panel)
            return False
        ctx = A.Context(self.owner.ctx._shell, None)
        rec = ctx.monitor("record")
        if not rec.sequence:
            self.owner.ctx.say(TX.tr("Load a sequence in the record monitor to splice into"))
            return False
        e = self.engine()
        at = rec.frame * A._frame_flicks(rec)
        try:
            done = A.asked(ctx, lambda **choices: e.splice_selections(self.key, sequence=rec.sequence, at=at, **choices))
        except Exception as ex:  # noqa: BLE001
            self.owner.ctx.say(TX.tr("Splice all: {problem}", problem=ex))
            return False
        return done is not None

    def play_all(self):
        """Every selection played in order in the source monitor, each in to out."""
        self.playing_all = list(self.selections)
        self.play_next()

    def play_next(self):
        if not getattr(self, "playing_all", None):
            return
        sel = self.playing_all.pop(0)
        i, o = self.load_selection(sel, play=True)
        _, rate = self.take_rows(sel["clip"])
        self.play_out = (sel["clip"], o * rate[0] // (705_600_000 * rate[1]) if rate else 0)
        if not hasattr(self, "play_timer"):
            self.play_timer = QtCore.QTimer(self, interval=40)
            self.play_timer.timeout.connect(self.play_watch)
        self.play_timer.start()

    def play_watch(self):
        st = self.owner.ctx._shell.monitor_states["source"]
        clip, out = self.play_out
        if st.target != clip or st.frame >= out - 1 or not st.moving:
            self.play_timer.stop()
            if st.target == clip and st.frame >= out - 1:
                self.engine().pause()
            if getattr(self, "playing_all", None):
                self.play_next()

    def offer_takes(self):
        """The clips whose transcripts say this scene's lines, to tick (one by one, or
        all at once) and add: under the + Add takes… button, the whole of it on the
        screen the button is on."""
        got = suggest(self.engine(), self.script, self.key)
        if not got:
            self.owner.ctx.tip(TX.tr("No clip's transcript says this scene's lines that isn't a take already (or none are transcribed yet). Drop clips on the Page to add them."),
                               self.add_takes)
            return
        ctx = self.owner.ctx
        th = ctx.theme
        pop = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        pop.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        pl = QtWidgets.QVBoxLayout(pop)
        pl.setContentsMargins(*[int(th.size("space_3"))] * 4)
        pl.setSpacing(int(th.size("space_2")))
        pl.addWidget(QtWidgets.QLabel(TX.trn("{n} clip say this scene's lines: tick the takes", "{n} clips say this scene's lines: tick the takes", len(got))))
        lst = QtWidgets.QListWidget()
        for r in got:
            it = QtWidgets.QListWidgetItem(TX.tr("{name}  —  says lines {lines}", name=r["name"], lines=", ".join(map(str, r["lines"]))) if len(r["lines"]) > 1
                                           else TX.tr("{name}  —  says line {lines}", name=r["name"], lines=", ".join(map(str, r["lines"]))))
            it.setData(QtCore.Qt.ItemDataRole.UserRole, r["clip"])
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Unchecked)
            lst.addItem(it)
        pl.addWidget(lst, 1)

        def tick(on):
            for k in range(lst.count()):
                lst.item(k).setCheckState(QtCore.Qt.CheckState.Checked if on else QtCore.Qt.CheckState.Unchecked)

        def go():
            clips = [lst.item(k).data(QtCore.Qt.ItemDataRole.UserRole) for k in range(lst.count()) if lst.item(k).checkState() == QtCore.Qt.CheckState.Checked]
            lst.window().close()  # (the pop-up, by its list: the buttons' calls hold nothing that holds them)
            if clips:
                add_takes_action(__import__("editbrain_shell.actions", fromlist=["Context"]).Context(self.owner.ctx._shell, None), scene=self.key, clips=clips)  # not text
                self.refresh()
        # Tick all and Untick all at the left, the one primary at the right.
        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(int(th.size("space_2")))
        pop.tick_all = CT.Button(ctx, TX.tr("Tick all"), kind="ghost", on_click=lambda: tick(True), key=False)
        pop.tick_all.setToolTip(TX.tr("Tick every clip in the list"))
        pop.untick_all = CT.Button(ctx, TX.tr("Untick all"), kind="ghost", on_click=lambda: tick(False), key=False)
        pop.untick_all.setToolTip(TX.tr("Untick every clip in the list"))
        add = CT.Button(ctx, TX.tr("Add the ticked"), kind="primary", on_click=go, key=False)
        foot.addWidget(pop.tick_all)
        foot.addWidget(pop.untick_all)
        foot.addStretch(1)
        foot.addWidget(add)
        pl.addLayout(foot)
        self.offered = (pop, lst, go)
        # Under the button, kept on its screen: no wider or taller than the screen has room for.
        anchor = QtCore.QRect(self.add_takes.mapToGlobal(QtCore.QPoint(0, 0)), self.add_takes.size())
        scr = QtGui.QGuiApplication.screenAt(anchor.center()) or self.screen()
        room = scr.availableGeometry()
        size = QtCore.QSize(420, min(400, 80 + 24 * len(got))).expandedTo(pop.minimumSizeHint()).boundedTo(room.size())
        pop.resize(size)
        pop.move(place_popup(anchor, size, room))
        pop.show()

    def to_scene(self):
        y = self.column.first_line_y()
        self.column.verticalScrollBar().setValue(max(0, int(y) - 40))

    def go_to_scene(self, key):
        """Scene `key` shown, kept for next time."""
        if key is None:
            return
        self.key = str(key)
        self.owner.ctx.set_args(scene=self.key)
        self.shown_pages = []
        self.refresh()

    def go_to_page(self, page):
        if self.stack.currentWidget() is self.original:
            k = self.shown_pages.index(page) if page in self.shown_pages else 0
            w, h = self.original.page_size()
            self.original.verticalScrollBar().setValue(int(k * (h + 12)))
        else:
            self.column.scroll_to_page(page)
        self.page_scrolled(page)  # the page asked for, even where both fit and nothing scrolls

    def page_scrolled(self, page):
        """The pages scrolled: the list of pages says the one now in view, and with Hide
        setups with no dialogue on this page on, the setups shown follow it."""
        k = self.jump.findData(page) if page is not None else -1
        if k >= 0 and k != self.jump.currentIndex():
            self.jump.blockSignals(True)
            self.jump.setCurrentIndex(k)
            self.jump.blockSignals(False)
        if page is None or not hasattr(self, "groups"):
            return
        self.reading = page
        if self.hide_silent and page != self.auto_page and self.groups:
            self.show_groups()

    def show_original(self, on):
        self.wants_original = on
        self.owner.ctx.set_args(original=on)
        self.refresh()

    def bring_in(self, path=None, text=None, how=""):
        if text is not None and not text.strip():
            self.owner.ctx.tip(TX.tr("Paste the script first"), self.paste)
            return
        from .actions import Context
        got = bring_in_action(Context(self.owner.ctx._shell, None), path=path or "", text=text or "", how=how)
        if got:
            self.paste.clear()
            self.filled = None
            self.refresh()

    # Dropped here: a script file is loaded; clips from a bin are this scene's takes.

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if script_paths(md) or (md.hasFormat(OBJECTS_MIME) and self.script):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        md = e.mimeData()
        paths = script_paths(md)
        if paths:
            e.acceptProposedAction()
            self.bring_in(path=paths[0])
            return
        if md.hasFormat(OBJECTS_MIME) and self.script:
            ids = [int(i) for i in json.loads(bytes(md.data(OBJECTS_MIME)).decode())]
            e.acceptProposedAction()
            self.owner.ctx.run("script.add_takes", scene=self.key, clips=ids)


def clock(flicks):
    """Flicks as m:ss."""
    s = int(round((flicks or 0) / 705_600_000))
    return f"{s // 60}:{s % 60:02d}"


class SelectionsPanel(QtWidgets.QWidget):
    """Under the grid: the selections, numbered and in their colors, each its take and
    pass, its lines and its in to out; its words, a click on one starting it there and a
    Shift-click ending it there. For the one chosen: Play in to out, Mark in the Source,
    Splice in, Overwrite, Remove; for all: Play all, Splice all."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(3)
        self.list = QtWidgets.QListWidget()
        self.list.setMaximumHeight(150)
        self.list.setSpacing(1)
        lay.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        self.title.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)  # dim, from the theme
        # Never holding the Page wide: cut short when the room goes to the buttons.
        self.title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.title.setMinimumWidth(0)
        row.addWidget(self.title, 1)
        # Four groups (docs/design-guide.md): look at the chosen one, cut it in, take it off,
        # and all of them (Splice all the one primary, always showing). Those with no room
        # go into the » at the end, so the Page narrows beside the bins.
        self.buttons = OverflowRow()
        groups = (((TX.tr("Play in to out"), self.play, TX.tr("Play the chosen selection in the source monitor, in to out"), ""),
                   (TX.tr("Mark in the Source"), self.mark, TX.tr("The chosen selection's take in the source monitor, marked round it"), "")),
                  ((TX.tr("Splice in"), lambda: self.cut("insert"), TX.tr("Splice the chosen selection into the record sequence at its playhead"), ""),
                   (TX.tr("Overwrite"), lambda: self.cut("overwrite"), TX.tr("Overwrite the chosen selection into the record sequence at its playhead"), "")),
                  ((TX.tr("Remove"), self.remove, TX.tr("Take the chosen selection off the list"), "ghost"),),
                  ((TX.tr("Play all"), lambda: self.view.play_all(), TX.tr("Every selection in order, each in to out: the cut previewed"), ""),
                   (TX.tr("Splice all"), lambda: self.view.splice_all(), TX.tr("Every selection in order spliced in at the record playhead, one undo step"), "primary")))
        for gi, group in enumerate(groups):
            for bi, (label, fn, tip, kind) in enumerate(group):
                b = QtWidgets.QPushButton(label)
                b.setToolTip(tip)
                b.setProperty("kind", kind)
                b.clicked.connect(fn)
                self.buttons.add(b, trailing=kind == "primary", gap=12 if gi and not bi else 0)
        row.addWidget(self.buttons, 3)
        lay.addLayout(row)
        self.hint = TX.tr("Drag down a take's column, or a pass's bar over the page, to select lines (Ctrl: another)")

    def fill(self):
        from . import page_grid as G
        v = self.view
        keep = self.list.currentRow()
        self.list.clear()
        dlg = [k for k, l in enumerate(v.scene_lines) if l.get("kind") == "dialogue"]
        num = lambda ln: dlg.index(ln) + 1 if ln in dlg else ln + 1  # noqa: E731
        for k, sel in enumerate(v.selections):
            rows, _ = v.take_rows(sel["clip"])
            words = rows[sel["first"]:sel["last"] + 1] if rows else []
            try:
                i, o = v.sel_bounds(sel)
                when = f"{clock(i)}–{clock(o)} ({(o - i) / 705_600_000:.1f} s)"
            except Exception:  # noqa: BLE001
                when = ""
            lines = f"line {num(sel['a'])}" if sel["a"] == sel["b"] else f"lines {num(sel['a'])}–{num(sel['b'])}"
            col = G.SEL_TINTS[k % len(G.SEL_TINTS)]
            # Its words, and a few either side to start or end it on: a click starts it
            # at a word, a Shift-click ends it there.
            lo, hi = max(0, sel["first"] - 6), min(len(rows) - 1, sel["last"] + 6) if rows else -1
            parts = []
            for r in range(lo, hi + 1) if rows else []:
                inside = sel["first"] <= r <= sel["last"]
                style = "color:#e6e4df" if inside else "color:#6f6c66"
                parts.append(f"<a href='{r}' style='{style}; text-decoration:none'>{rows[r].get('text', '')}</a>")
            text = (f"<span style='background:{col}; color:#10151c'>&nbsp;<b>{k + 1}</b>&nbsp;</span> <b>{sel['name']}</b> p{sel['n']} · {lines} · {when}"
                    f"<br><span style='font-family:monospace'>{' '.join(parts)}</span>")
            lab = QtWidgets.QLabel(text)
            lab.setTextFormat(QtCore.Qt.TextFormat.RichText)
            lab.setWordWrap(True)
            lab.setContentsMargins(4, 2, 4, 2)
            lab.linkActivated.connect(lambda href, kk=k: self.word_clicked(kk, int(href)))
            it = QtWidgets.QListWidgetItem()
            w = max(200, self.list.viewport().width() - 8)
            it.setSizeHint(QtCore.QSize(w, lab.heightForWidth(w) + 6))
            self.list.addItem(it)
            self.list.setItemWidget(it, lab)
        if v.selections:
            self.list.setCurrentRow(min(max(keep, 0), len(v.selections) - 1))
            self.title.setText(f"{len(v.selections)} selection{'s' if len(v.selections) != 1 else ''}")
        else:
            self.title.setText(self.hint)
        self.list.setVisible(bool(v.selections))

    def word_clicked(self, k, r):
        if QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
            self.view.trim_selection(k, last=r)
        else:
            self.view.trim_selection(k, first=r)

    def chosen(self):
        k = self.list.currentRow()
        if k < 0 or k >= len(self.view.selections):
            self.view.owner.ctx.tip(TX.tr("Choose a selection first (drag down a take's column to make one)"), self)
            return None
        return self.view.selections[k]

    def play(self):
        sel = self.chosen()
        if sel:
            self.view.playing_all = [sel]
            self.view.play_next()

    def mark(self):
        sel = self.chosen()
        if sel:
            self.view.load_selection(sel)

    def cut(self, kind):
        sel = self.chosen()
        if sel:
            try:
                self.view.cut_selection(sel, kind)
            except Exception as ex:  # noqa: BLE001
                self.view.owner.ctx.say(f"{'Splice in' if kind == 'insert' else 'Overwrite'}: {ex}")

    def remove(self):
        k = self.list.currentRow()
        self.view.remove_selection(k)


def script_paths(md):
    exts = (".pdf", ".fdx", ".fountain", ".spmd", ".txt")
    return [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile().lower().endswith(exts)] if md.hasUrls() else []
