"""The edit list: lines gathered from clips and sequences by their words, in order, then
made into a sequence. A clipboard for editing by transcript, apart from the project's
undo. The engine keeps it (EditList, GetEditList, MakeSequenceFromEditList: see
edit_list.rs): in the project, saved with it, with an undo of its own for each project;
this is the shell's side of it, and the rows cut to paste.

A row: {"id", "source": {"clip": id} or {"sequence": id}, "in", "out" (flicks in the
source's own time), "rate" [num, den], "text", "tracks" (the source tracks it brings,
"V1", "A1"...; None: all of them)}."""

from editbrain.client import FLICKS_PER_SECOND
from editbrain import text as TX

from . import words as W
from .actions import action, reveal

LISTENERS = []  # called with nothing after any change
CUT = []  # rows cut, to paste


def rows(engine):
    """The open project's edit list."""
    return engine.edit_list()["rows"]


def changed():
    for f in list(LISTENERS):
        f()


def change(engine, **op):
    """An EditList change (client.edit_list_*), the panels told: what it answers."""
    got = getattr(engine, "edit_list_" + op.pop("op"))(**op)
    changed()
    return got


def frame_of(row):
    num, den = row.get("rate") or (24000, 1001)
    return FLICKS_PER_SECOND * den // num


def source_id(row):
    src = row["source"]
    return src.get("clip") or src.get("sequence")


def source_tracks(engine, source):
    """The tracks a source has to bring, "V1", "A1"...: a clip's (a subclip's, the clip it
    plays), a sequence's by number."""
    if "sequence" in source:
        from .actions import sequence_tracks
        return sequence_tracks(engine, source["sequence"])
    info = engine.clips([source["clip"]])
    return list(info[0].get("tracks") or []) if info else []


def words_of(engine, row):
    """The row's words (GetWords of its source, those within its in and out): ({media:
    transcript}, rows), numbered as EditList's cut_words numbers them."""
    src = row["source"]
    if "clip" in src:
        got = W.of_clip(engine, src["clip"])
        found = got[2] if got else []
    else:
        found = W.of_sequence(engine, engine.timeline(src["sequence"]))[1]
    found = [r for r in found if row["in"] <= (r["start"] + r["end"]) // 2 < row["out"]]
    trs = W.TS.many(engine, {r["media"] for r in found})
    return trs, found


def _active(ctx):
    from . import buttons as B
    return B.STATES.active


def show_panel(ctx):
    """The Edit list panel, opened (if it is not) beside the Transcript panel, so both
    are seen."""
    sh = ctx.shell
    if any(h.panel["kind"] == "editlist" for h in sh.widgets.values()):
        return
    if "transcript" in sh.widgets:
        sh.open_beside({"id": "editlist", "kind": "editlist", "title": TX.tr_later("Edit list"), "args": {}}, "transcript")
    else:
        reveal(sh, "editlist", "editlist", TX.tr_later("Edit list"), {}, ("markers", "bins", "projects"))


@action("editlist.add", "Add to edit list")
def add(ctx):
    """The words chosen in the Transcript panel (else the active monitor's marks) as a row
    at the end of the edit list: what they are in, their in and out (as Mark in/out puts
    them), and the words. Load the next clip, choose its lines, add them; Make sequence
    when done."""
    h = ctx.shell.widgets.get("transcript")
    panel = h.instance if h is not None else None
    if panel is not None and panel.chosen:
        source, a, b = panel.span()
        got = change(ctx.engine, op="add", first=a, last=b, **source)
    else:
        role = _active(ctx) if _active(ctx) in ("source", "record") else "record"
        st = ctx.shell.monitor_states[role]
        if not (st.sequence or st.target):
            raise RuntimeError(TX.tr("choose words in the Transcript panel, or mark in and out on a monitor"))
        got = change(ctx.engine, op="add", **({"sequence": st.sequence} if st.sequence else {"clip": st.target}))
    show_panel(ctx)
    row = next(r for r in got["rows"] if r["id"] == got["added"][0])
    words = len(row["text"].split())
    ctx.shell.say(TX.trn("Added to the edit list: {n} word", "Added to the edit list: {n} words", words) if words else TX.tr("Added to the edit list"))
    return row["id"]


@action("editlist.make_sequence", "Make sequence from the edit list…")
def make(ctx, name=None):
    """A new sequence from the edit list, its rows end to end in order, each bringing its
    tracks (all its source has, unless chosen): one undo step. Asks its name (or `name`);
    it goes into the bin used last and the record monitor. The list stays as it is."""
    e = ctx.engine
    list_rows = rows(e)
    if not list_rows:
        raise RuntimeError(TX.tr("the edit list is empty: add lines to it first"))
    if name is None:
        from PySide6 import QtWidgets
        taken = {s["name"] for s in e.sequence_names()}
        n = 1
        while f"Edit list {n}" in taken:
            n += 1
        win = QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0]
        name, ok = QtWidgets.QInputDialog.getText(win, TX.tr("Make sequence"), TX.tr("The new sequence's name:"), text=TX.tr("Edit list {n}", n=n))
        if not ok or not name.strip():
            return None
    sh = ctx.shell
    pid = sh.last_focused.get("bin") or next((p for p in sh.widgets if p.startswith("bin-")), None)
    host = sh.widgets.get(pid) if pid else None
    bin_id = getattr(host.instance, "bin", 0) if host is not None and host.instance is not None else 0
    seq = e.make_sequence_from_edit_list(name.strip(), bin_id or 0)
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    sh.say(TX.trn("Made {name}: {n} event", "Made {name}: {n} events", len(list_rows), name=name.strip()))
    return seq
