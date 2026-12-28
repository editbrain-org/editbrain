"""The Compare page: two versions of a cut side by side (kinds/compare.py), opened from a
bin's right-click on two chosen sequences (or two reels of each), and its way back.

The page is a layout of its own: the source monitor showing side A or B (Tab flips
them), the record monitor showing the result, and the Compare panel under them. Esc or
Done goes back to the layout you were in, kept meanwhile in shell.compare_layout.

Which is A: the older, where one is made from the other (its editbrain.parent), else the
first chosen. Three chosen of one family, one the parent of both others: that one is the
base, and the comparison three-way. More than two, in pairs of one family each: reels,
A's in name order."""

from editbrain import text as TX
from . import layout as L
from .actions import action

LAYOUT = "shell.compare_layout"  # preference: the layout to go back to, while comparing
HANDLES = "compare.handles"  # seconds before and after a change, looping A or B
PREROLL = "compare.result_preroll"  # seconds before a taken change, looping the result
POSTROLL = "compare.result_postroll"  # and after it
PANEL = "compare"


def _seconds(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 2.0


def handles(engine):
    """Seconds before and after a change, looping it as A or B has it."""
    return _seconds(engine.preferences(HANDLES).get(HANDLES))


def preroll(engine):
    """Seconds before a taken change, looping the result."""
    return _seconds(engine.preferences(PREROLL).get(PREROLL))


def postroll(engine):
    """Seconds after it."""
    return _seconds(engine.preferences(POSTROLL).get(POSTROLL))


def compare_layout(args):
    """A and B in the source monitor, the result in the record monitor, the Compare panel
    under them."""
    top = L.split("h", [L.tabs(L.panel("source", "monitor", TX.tr_later("Source"), monitor="source")),
                        L.tabs(L.panel("record", "monitor", TX.tr_later("Record"), monitor="record"))], [1000, 1000])
    root = L.split("v", [top, L.tabs(L.panel(PANEL, PANEL, TX.tr_later("Compare"), **args))], [1000, 900])
    return {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0,
                         "pages": [{"title": TX.tr_later("Compare"), "root": root}]}]}


def family(seq):
    return (seq.get("props") or {}).get("editbrain.family", seq["id"])


def parent(seq):
    return ((seq.get("props") or {}).get("editbrain.parent") or {}).get("sequence")


def sides(sequences):
    """{"a", "b", "base"} for the chosen sequences (as GetProject has them, in the order
    chosen), or a reason they can't be compared."""
    if len(sequences) < 2:
        return TX.tr("choose two sequences")
    by_family = {}
    for s in sequences:
        by_family.setdefault(family(s), []).append(s)
    if len(sequences) == 3 and len(by_family) == 1:
        base = next((s for s in sequences if all(parent(o) == s["id"] for o in sequences if o is not s)), None)
        if base is None:
            return TX.tr("three chosen: one must be the version both others were made from")
        a, b = [s for s in sequences if s is not base]
        return {"a": [a["id"]], "b": [b["id"]], "base": [base["id"]]}
    if len(sequences) == 2 and len(by_family) == 2:
        # Any two: not made from one another (two cuts brought in
        # from Avid, say), so shots are matched by clip and source range. A is the one
        # first in name order, numbers as numbers (v2 before v10, X before X.Copy.01);
        # Swap A and B turns them round.
        a, b = sorted(sequences, key=lambda s: natural(name_of(s)))
        return {"a": [a["id"]], "b": [b["id"]], "base": [], "unrelated": True}
    if any(len(v) != 2 for v in by_family.values()):
        return TX.tr("choose two sequences, or two versions of each reel (versions made from one another, by Duplicate)")
    pairs = []
    for a, b in by_family.values():
        if parent(a) == b["id"]:
            a, b = b, a
        pairs.append((a, b))
    pairs.sort(key=lambda p: p[0]["name"].lower())
    return {"a": [a["id"] for a, _ in pairs], "b": [b["id"] for _, b in pairs], "base": []}


def name_of(seq):
    return (seq.get("props") or {}).get("editbrain.name") or seq.get("name", "")


def natural(text):
    """`text` to sort by with its numbers as numbers."""
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def why_not(sequences):
    """Why `sequences` ({"id", "name", "props"}, as a bin's rows have them) can't be
    compared, or None."""
    got = sides(sequences)
    return got if isinstance(got, str) else None


@action("compare.open", "Compare two versions")
def open_page(ctx, ids=(), bin=0):
    """Into the Compare page with the sequences `ids` (two versions of a sequence, of each
    reel, or three for three-way), a result made beside them in bin `bin`. A bin's
    Compare… on their right-click."""
    sh = ctx.shell
    project = {s["id"]: s for s in sh.engine.project(sequences=list(ids)).get("sequences") or []}
    chosen = [project[i] for i in ids if i in project]
    got = sides(chosen)
    if isinstance(got, str):
        sh.say(got)
        return False
    args = dict(got, result=[], bin=bin)
    # Compared before, the result kept on the first A: go on from where it was left.
    kept = (sh.engine.view(got["a"][0]).get(got["a"][0]) or {}).get("compare")
    there = {s["id"] for s in sh.engine.project(sequences=kept.get("result", [])).get("sequences") or []} if kept else set()
    if kept and kept.get("b") == got["b"] and all(r in there for r in kept.get("result", [])):
        args["result"] = kept["result"]
    if not sh.engine.preferences(LAYOUT).get(LAYOUT):
        sh.engine.set_preference(LAYOUT, sh.snapshot())
    stop(sh)
    sh.apply(compare_layout(args), place=True, wait=True)
    return True


def stop(sh):
    """Stop whatever plays (a loop going round), so the layout can change: it is used
    once play has stopped."""
    for role, st in sh.monitor_states.items():
        if st.moving:
            sh.engine.set_monitor(role)
            sh.engine.pause()


@action("compare.done", "Done comparing: back to the layout you were in")
def done(ctx):
    """Leave the Compare page for the layout you were in before it. What was taken stays
    in the result, and what was left or taken is kept with it, to go on later."""
    sh = ctx.shell
    back = sh.engine.preferences(LAYOUT).get(LAYOUT)
    if not back:
        return
    sh.engine.set_preference(LAYOUT, remove=True)
    stop(sh)
    sh.apply(back, place=True, wait=True)
