"""Flow (docs/second-shells.md): the cut as a thread through cards on a canvas, for
montage, laying out effects, basic editing and seeing how footage is used. The source
picture above the record picture down a side column; the canvas (canvas.py) beside
them shows the record monitor's sequence."""

from editbrain import text as TX
from ... import layout as L
from ... import actions as A
from ...actions import action
from .. import Face, register, with_bin_column
from . import canvas  # noqa: F401  (registers the canvas panel kind)


def default_layout():
    side = L.split("v", [L.tabs(L.panel("source", "monitor", TX.tr_later("Source"), monitor="source")),
                         L.tabs(L.panel("record", "monitor", TX.tr_later("Record"), monitor="record")),
                         L.tabs(L.monitor_buttons())], [500, 500, 44])
    root = L.split("h", [side, L.tabs(L.panel("flow", canvas.KIND, TX.tr_later("Flow"))),
                         L.stack(L.bin_area(L.panel("bins", "bins", TX.tr_later("Bins"))))],
                   [700, 1800, 560])
    # The timeline on a page of its own: trim mode is the timeline's (a join chosen on the canvas
    # is trimmed there, the same as in Classic, with the same keys).
    return {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0,
                         "pages": [{"title": TX.tr_later("Flow"), "root": root},
                                   {"title": TX.tr_later("Timeline"), "root": L.tabs(L.panel("timeline", "timeline", TX.tr_later("Timeline")))}]}]}


@register
class Flow(Face):
    name, title = "flow", TX.tr_later("Flow")
    bins_close = True  # the bin column beside the canvas closes from the tool strip

    def default(self, shell):
        return default_layout()

    def fitted(self, layout):
        return with_bin_column(layout)

    def _canvas(self, shell):
        h = shell.widgets.get("flow")
        return h.instance if h is not None else None

    def chosen(self, shell):
        cv = self._canvas(shell)
        return [c.entry["id"] for c in cv.cards if c.isSelected() and c.entry["kind"] == "item"] if cv is not None else []

    def timeline_chose(self, shell, ids):
        cv = self._canvas(shell)
        if cv is not None:
            cv.choose_from_timeline(ids)

    def give_chosen(self, shell, ids):
        cv = self._canvas(shell)
        if cv is not None:
            cv.choose_items(ids)


def timeline_id(shell):
    return next((pid for pid, h in shell.widgets.items() if h.panel["kind"] == "timeline"), None)


def timeline_under(shell):
    """The timeline is under the canvas, on its page (else on a page of its own)."""
    tl, cv = timeline_id(shell), shell.widgets.get("flow")
    if tl is None or cv is None:
        return False
    lay = shell.snapshot()
    a, b = L.find(lay, tl), L.find(lay, "flow")
    return a is not None and b is not None and a[:2] == b[:2]


A.NOT_IN_BAR["flow.timeline_under"] = ("control", "shells/flow/canvas.py", "Flow's Timeline switch, in the canvas's header")  # not text


@action("flow.timeline_under", "Show the timeline under the Flow canvas")
def show_timeline_under(ctx, on=None):
    """In Flow: the timeline under the canvas, on its page (on), or on a page of its own
    (off, as Flow first has it); none given, the other way. Kept with Flow's layout."""
    sh = ctx.shell
    if "flow" not in sh.widgets:
        raise RuntimeError(TX.tr("Flow's canvas isn't open"))
    now = timeline_under(sh)
    on = (not now) if on is None else bool(on)
    if on == now:
        return on
    lay = sh.snapshot()
    tl = timeline_id(sh)
    if tl is None:  # none in the layout: one made
        tl = "timeline"
        wi, pi, _, _ = L.find(lay, "flow")
        lay["windows"][wi]["pages"].append({"title": TX.tr_later("Timeline"), "root": L.tabs(L.panel(tl, "timeline", TX.tr_later("Timeline")))})
    if on:
        h = sh.widgets["flow"].height() if "flow" in sh.widgets else 900
        lay = L.move(lay, tl, {"next_to": "flow", "zone": "bottom", "size": max(240, int(h * 0.38))})
    else:
        wi = L.find(lay, tl)[0]
        lay = L.move(lay, tl, {"page": wi, "at": len(lay["windows"][wi]["pages"])})
    # Still on the canvas's page after: the switch is the canvas's, and moving the timeline
    # to a page of its own left the window on that page, the canvas out of sight.
    at = L.find(lay, "flow")
    if at is not None:
        lay["windows"][at[0]]["page"] = at[1]
    sh.apply(lay, wait=True)
    cv = sh.widgets.get("flow")
    if cv is not None and cv.instance is not None:
        cv.instance.show_timeline_choice()
    return on

