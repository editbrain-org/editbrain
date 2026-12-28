"""Markers as the interface shows and makes them (the engine's AddMarker, GetMarkers and
SetRelativeSync): sequence markers as flags in the timeline's Markers lane and above a
monitor's bar, clip markers as dots on every item playing them and below the bar, and
the relative sync pair as a Boss ◆B on its item and a Worker ◆W on its tracks, tied by a
dashed line, the Worker's track headers striped and locked.

F5 puts a marker on what the active monitor shows: the source's clip, or the clip under
the record playhead on the topmost selected track (a sequence marker where there is
none); Shift+F5 a sequence marker; Ctrl+F5 either, its note typed in the Markers
panel. F6 and
Shift+F6 go to the next and previous one. A marker's right-click changes its color,
edits it or removes it; the pair's ends take a color alike."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from .actions import action, _frame_flicks, _selected_tracks

# The engine's colors (timeline::marker::COLOURS), as they are drawn.
COLOURS = {"red": "#e05a4a", "green": "#4cc06a", "blue": "#5a9ad8", "cyan": "#4cc0d0", "magenta": "#d066c8",
           "yellow": "#e6d24a", "white": "#ececec", "black": "#202020", "gold": "#f0c85a"}
NAMES = {"red": TX.tr_later("Red"), "green": TX.tr_later("Green"), "blue": TX.tr_later("Blue"), "cyan": TX.tr_later("Cyan"), "magenta": TX.tr_later("Magenta"), "yellow": TX.tr_later("Yellow"),
         "white": TX.tr_later("White"), "black": TX.tr_later("Black"), "gold": TX.tr_later("Gold")}
PAIR = "gold"
TRIM_HIDES = "timeline.trim_hides_markers"  # preference: a trim past a clip marker takes it from that use (true), or only out of sight
NOTHING = {"markers": [], "pair": None}


def colour(name):
    return QtGui.QColor(COLOURS.get(name, COLOURS["red"]))


def pair_colour(pair, alpha=255):
    c = colour((pair or {}).get("colour") or PAIR)
    c.setAlpha(alpha)
    return c


def fetch(engine, sequence=0, clip=0):
    """GetMarkers, or nothing (an engine without markers, or nothing loaded)."""
    if not sequence and not clip:
        return NOTHING
    try:
        return engine.markers(sequence=sequence, clip=0 if sequence else clip)
    except Exception:  # noqa: BLE001
        return NOTHING


def swatch(name, size=12):
    pix = QtGui.QPixmap(size, size)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor("#000"), 1))
    p.setBrush(colour(name))
    p.drawEllipse(QtCore.QRectF(1, 1, size - 2, size - 2))
    p.end()
    return QtGui.QIcon(pix)


def trim_rules(engine):
    """The edit rules a trim, slip or slide is sent with: whether one past a clip marker
    removes it from that use (the Settings window's Trimming past a clip marker)."""
    try:
        return {"trim_hides_markers": engine.preferences(TRIM_HIDES).get(TRIM_HIDES) is True}
    except Exception:  # noqa: BLE001
        return {}


# Drawing.

def flag(p, x, top, h, c):
    """A sequence marker: a flag pointing down at x."""
    w = max(8, round(h * 0.75))
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 160), 1))
    p.setBrush(c)
    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x - w / 2, top), QtCore.QPointF(x + w / 2, top), QtCore.QPointF(x + w / 2, top + h * 0.65),
                                   QtCore.QPointF(x, top + h), QtCore.QPointF(x - w / 2, top + h * 0.65)]))
    p.restore()
    return QtCore.QRectF(x - w / 2 - 2, top, w + 4, h)


def dot(p, x, y, r, c):
    """A clip marker: a dot centered on (x, y)."""
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 200), 1))
    p.setBrush(c)
    p.drawEllipse(QtCore.QPointF(x, y), r, r)
    p.restore()
    return QtCore.QRectF(x - r - 2, y - r - 2, 2 * r + 4, 2 * r + 4)


def diamond(p, x, y, s, c, letter, font):
    """An end of the relative sync pair: a diamond with B or W on it."""
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 200), 1))
    p.setBrush(c)
    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y - s), QtCore.QPointF(x + s, y), QtCore.QPointF(x, y + s), QtCore.QPointF(x - s, y)]))
    f = QtGui.QFont(font)
    f.setBold(True)
    f.setPixelSize(max(7, round(s * 1.1)))
    p.setFont(f)
    p.setPen(QtGui.QColor("#1a1a1a"))
    p.drawText(QtCore.QRectF(x - s, y - s, 2 * s, 2 * s), QtCore.Qt.AlignmentFlag.AlignCenter, letter)
    p.restore()
    return QtCore.QRectF(x - s - 2, y - s - 2, 2 * s + 4, 2 * s + 4)


def tip(row, timecode):
    """What hovering a marker says."""
    head = row.get("name") or (TX.tr("Sequence marker") if row.get("kind") == "sequence" else TX.tr("Clip marker"))
    text = f"<b>{head.replace('<', '&lt;')}</b> · {timecode}"
    if row.get("note"):
        text += "<br>" + row["note"].replace("<", "&lt;").replace("\n", "<br>")
    return text + "<br><span style='color:#8a8a8a'>Double-click to edit · right-click for its color</span>"


# Changing them.

class EditBox(QtWidgets.QDialog):
    """A marker's name, color and note."""

    def __init__(self, parent, row, title=None):
        super().__init__(parent)
        self.setWindowTitle(title or TX.tr("Marker"))
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(row.get("name", ""))
        self.colour = QtWidgets.QComboBox()
        for key in COLOURS:
            self.colour.addItem(swatch(key), TX.tr(NAMES[key]), key)
        self.colour.setCurrentIndex(max(0, self.colour.findData(row.get("colour") or "red")))
        self.note = QtWidgets.QPlainTextEdit(row.get("note", ""))
        self.note.setTabChangesFocus(True)
        self.note.setMinimumSize(320, 90)
        form.addRow(TX.tr("Name"), self.name)
        form.addRow(TX.tr("Color"), self.colour)
        form.addRow(TX.tr("Note"), self.note)
        ok = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        ok.accepted.connect(self.accept)
        ok.rejected.connect(self.reject)
        form.addRow(ok)

    def values(self):
        return {"name": self.name.text().strip(), "colour": self.colour.currentData(), "note": self.note.toPlainText().strip()}


def edit(engine, parent, row, title=None):
    """Ask a marker's name, color and note and change it; True if changed."""
    box = EditBox(parent, row, title)
    if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return False
    v = box.values()
    engine.set_marker(row["id"], colour=v["colour"], name=v["name"], note=v["note"], label=TX.tr("Change marker"))
    return True


def colour_menu(menu, engine, mid, now, title=None):
    """A marker's colors as a submenu of `menu` (a menus.Menu), the one it has ticked."""
    sub = menu.sub(title or TX.tr("Color"))
    for key in COLOURS:
        sub.do(TX.tr(NAMES[key]), lambda k=key: engine.set_marker(mid, colour=k, label=TX.tr("Marker color")), icon=swatch(key), checked=key == now)
    return sub


def marker_menu(menu, engine, parent, row, go=None, ctx=None, sequence=0):
    """A marker's right-click entries on `menu` (a menus.Menu): edit, color, go to,
    remove; on a voice-over sentence (with
    `ctx` and the `sequence` it is in), Say it again and Change the words too."""
    if ctx is not None and sequence and row.get("clip"):
        try:
            vo = engine.voice_over_sentence(row["clip"], row.get("source") or 0) if row.get("source") is not None else None
        except Exception:  # noqa: BLE001
            vo = None
        if vo is not None:
            from editbrain_shell.dialogue_hooks import say_again
            menu.do(TX.tr("Say it again"), lambda: say_again(ctx, sequence, row))
            menu.do(TX.tr("Change the words…"), lambda: say_again(ctx, sequence, row, ask=True, now=vo["text"]))
            menu.sep()
    menu.do(TX.tr("Edit marker…"), lambda: edit(engine, parent, row))
    colour_menu(menu, engine, row["id"], row.get("colour"))
    if go is not None:
        menu.do(TX.tr("Go to it"), go)
    menu.do(TX.tr("Remove marker"), lambda: engine.remove_annotation(row["id"], label=TX.tr("Remove marker")))


def pair_menu(menu, engine, parent, pair, sequence):
    """The Boss's or Worker's right-click: the pair's color, and breaking it."""
    colour_menu(menu, engine, pair["worker"], pair.get("colour"), TX.tr("Pair color"))
    menu.do(TX.tr("Break the pair"), lambda: engine.break_relative_sync(sequence, label=TX.tr("Break relative sync")))


# Where markers go, from the keys.

def _monitor_target(ctx):
    """(monitor state, target id, is a clip, the playhead in the target's time)."""
    m = ctx.monitor()
    if not (m.clip or m.sequence):
        raise RuntimeError(TX.tr("nothing is loaded in the monitor"))
    at = m.frame * _frame_flicks(m)
    return m, (m.clip or m.sequence), bool(m.clip), at


def _clip_item_at(ctx, sequence, at):
    """The clip item under `at` on the topmost of the selected tracks (Avid's order:
    picture from the highest, then sound from A1), with its track (each its id), or None."""
    got = ctx.engine.playing(sequence, at=at)  # the engine's finding (GetPlaying)
    return ({"id": got["track"]}, {"id": got["item"]}) if got["item"] else None


def add_here(ctx, sequence_only=False):
    """Put a marker where the active monitor is; its id and the target it went on."""
    m, target, is_clip, at = _monitor_target(ctx)
    e = ctx.engine
    if is_clip:
        if sequence_only:
            raise RuntimeError(TX.tr("a sequence marker goes in a sequence: the active monitor shows a clip"))
        return e.add_marker(target, at, label=TX.tr("Add marker"))
    hit = None if sequence_only else _clip_item_at(ctx, m.sequence, at)
    if hit is not None:
        return e.add_marker(hit[1]["id"], at, label=TX.tr("Add marker"))
    return e.add_marker(m.sequence, at, label=TX.tr("Add marker"))


def _row(ctx, mid):
    m, target, is_clip, _ = _monitor_target(ctx)
    rows = fetch(ctx.engine, clip=target) if is_clip else fetch(ctx.engine, sequence=target)
    return next((r for r in rows["markers"] if r["id"] == mid), {"id": mid})


@action("marker.add", "Add marker")
def add(ctx, target=None, at=None):
    """Put a marker at the active monitor's playhead: on the source monitor's clip, or on
    the clip under the record playhead on the topmost selected track, every use of that
    clip showing it (a sequence marker where no clip is under it). One undo step. Given a
    target (a clip, an item or a sequence) and a time (flicks, in the sequence's time for
    an item), there."""
    if target is not None:
        return ctx.engine.add_marker(target, at or 0, label=TX.tr("Add marker"))
    return add_here(ctx)


@action("marker.add_sequence", "Add sequence marker")
def add_sequence(ctx):
    """Put a sequence marker at the record playhead: above the tracks, keeping sync as
    the sequence is cut (gone if the stretch under it is cut out). One undo step."""
    add_here(ctx, sequence_only=True)


@action("marker.add_note", "Add marker and type its note")
def add_note(ctx):
    """Put a marker at the active monitor's playhead, as Add marker does, and type its
    note in the Markers panel (opened if the layout has none): Enter keeps it."""
    from .actions import PANELS, reveal
    mid = add_here(ctx)
    p = next(p for p in PANELS if p[0] == "window.markers")
    reveal(ctx.shell, *p[1:])
    h = next((h for h in ctx.shell.widgets.values() if h.panel["kind"] == "markers"), None)
    if h is None or h.instance is None or not h.instance.type_in(mid):
        edit(ctx.engine, None, _row(ctx, mid), TX.tr("New marker"))


def _go(ctx, forward):
    m, target, is_clip, at = _monitor_target(ctx)
    rows = (fetch(ctx.engine, clip=target) if is_clip else fetch(ctx.engine, sequence=target))["markers"]
    f = _frame_flicks(m)
    frames = sorted({r["at"] // f for r in rows})
    pair = None if is_clip else fetch(ctx.engine, sequence=target)["pair"]
    if pair:
        frames = sorted(set(frames) | {pair["boss_at"] // f})
    want = [n for n in frames if n > m.frame] if forward else [n for n in frames if n < m.frame][::-1]
    if not want:
        ctx.shell.say(TX.tr("no marker after the playhead") if forward else TX.tr("no marker before the playhead"))
        return
    ctx.engine.seek_frame(want[0])


@action("marker.next", "Go to next marker")
def next_marker(ctx):
    """Move the active monitor's playhead to the next marker (its clip's, or the
    sequence's and the clip markers in it)."""
    _go(ctx, True)


@action("marker.previous", "Go to previous marker")
def previous_marker(ctx):
    """Move the active monitor's playhead to the marker before it."""
    _go(ctx, False)


def set_boss_at(ctx, item, at):
    """Keep where the Boss goes, for Set Worker to tie it; the timeline draws it waiting."""
    ctx.shell.pending_boss = (item, at)
    _repaint_timelines(ctx)
    ctx.shell.say(TX.tr("Boss set: now right-click the music track's header at its hit ▸ Set Worker here"))


def _repaint_timelines(ctx):
    for h in ctx.shell.widgets.values():
        canvas = getattr(getattr(h, "instance", None), "canvas", None)
        if canvas is not None:
            canvas.update()


@action("marker.clear_boss", "Clear the Boss waiting for its Worker")
def clear_boss(ctx):
    """Forget a Boss set but not yet tied to a Worker."""
    if not getattr(ctx.shell, "pending_boss", None):
        raise RuntimeError(TX.tr("no Boss is waiting for its Worker"))
    ctx.shell.pending_boss = None
    _repaint_timelines(ctx)


def set_worker_at(ctx, sequence, tracks, at):
    """Tie the Worker on `tracks` (the first its own, the rest sliding with it) at `at`
    to the Boss kept by Set Boss."""
    boss = getattr(ctx.shell, "pending_boss", None)
    if not boss:
        raise RuntimeError(TX.tr("set the Boss first: on the picture, at the action the music must hit"))
    if not tracks:
        raise RuntimeError(TX.tr("select the music's tracks for the Worker"))
    ctx.engine.set_relative_sync(boss[0], boss[1], tracks[0], at, tracks[1:], label=TX.tr("Relative sync"))
    ctx.shell.pending_boss = None
    _repaint_timelines(ctx)
    ctx.shell.say(TX.tr("Relative sync: the Worker's tracks now slide with the Boss"))


@action("marker.set_boss", "Set Boss")
def set_boss(ctx, item=None, at=None):
    """The first half of a relative sync pair: the Boss, on the clip under the record
    playhead on the topmost selected track, at the playhead (the action the music must
    hit). Then Set Worker ties the music to it. Also on a clip's right-click."""
    if item is not None:
        set_boss_at(ctx, item, at)
        return
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    at = rec.frame * _frame_flicks(rec)
    hit = _clip_item_at(ctx, rec.sequence, at)
    if hit is None:
        raise RuntimeError(TX.tr("no clip under the playhead on the selected tracks for the Boss"))
    set_boss_at(ctx, hit[1]["id"], at)


@action("marker.set_worker", "Set Worker")
def set_worker(ctx, tracks=None, at=None):
    """The second half: the Worker at the record playhead (the music's hit) on the
    selected tracks but the Boss's, which then slide whole to keep the hit on the Boss
    as the picture is cut, and are never cut themselves. One pair to a sequence."""
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    at = rec.frame * _frame_flicks(rec) if at is None else at
    if tracks is None:
        boss = getattr(ctx.shell, "pending_boss", None)
        pair_boss = (boss or (0,))[0]
        boss_track = next((t["id"] for t in ctx.engine.timeline(rec.sequence)["tracks"] if any(i["id"] == pair_boss for i in t["items"])), None)
        tracks = [t["id"] for t in _selected_tracks(ctx.engine, rec.sequence) if t["id"] != boss_track]
    set_worker_at(ctx, rec.sequence, list(tracks), at)


@action("marker.break_pair", "Break the relative sync pair")
def break_pair(ctx):
    """Untie the record monitor's sequence's Boss and Worker: its Worker tracks are
    ordinary tracks again. One undo step."""
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    ctx.engine.break_relative_sync(rec.sequence, label=TX.tr("Break relative sync"))
