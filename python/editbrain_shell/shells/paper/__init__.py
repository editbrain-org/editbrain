"""Paper (docs/second-shells.md): the cut as a document. The source page (the source
picture over its lines, source_page.py) and the cut page (the record picture over the
cut as said, cut_page.py) side by side, the gutter of edit buttons between them
(gutter.py), and the time strip across the foot (strip.py); the full timeline on a page
of its own."""

from editbrain import text as TX

from ... import layout as L
from .. import Face, register, with_bin_column
from . import cut_page, gutter, source_page, strip  # noqa: F401  (register their panel kinds)


def default_layout():
    source = L.split("v", [L.tabs(L.panel("source", "monitor", "Source", monitor="source")),
                           L.tabs(L.panel("paper_source", source_page.KIND, "Source page"))], [420, 900])
    record = L.split("v", [L.tabs(L.panel("record", "monitor", "Record", monitor="record")),
                           L.tabs(L.panel("paper_cut", cut_page.KIND, "Cut page"))], [420, 900])
    pages = L.split("h", [source, L.tabs(L.panel("paper_gutter", gutter.KIND, "Edit")), record], [1400, 200, 1400])
    column = L.stack(L.bin_area(L.panel("bins", "bins", "Bins")))
    column["closed"] = True  # the source page has a bin view of its own: opened from the tool strip
    root = L.split("v", [L.split("h", [pages, column], [3000, 560]), L.tabs(L.panel("paper_strip", strip.KIND, "Time strip"))], [1500, 160])
    return {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0,
                         "pages": [{"title": "Paper", "root": root},
                                   {"title": "Timeline", "root": L.tabs(L.panel("timeline", "timeline", "Timeline"))}]}]}


@register
class Paper(Face):
    name, title = "paper", TX.tr_later("Paper")
    bins_close = True  # the bin column beside the pages closes from the tool strip

    def default(self, shell):
        return default_layout()

    def fitted(self, layout):
        return with_bin_column(layout, closed=True)

    def _cut(self, shell):
        h = shell.widgets.get("paper_cut")
        return h.instance if h is not None else None

    def chosen(self, shell):
        """The pieces under the words chosen on the cut page."""
        cp = self._cut(shell)
        if cp is None or not cp.chosen or cp.cut_data is None:
            return super().chosen(shell)
        rows = cp.cut_data["rows"]
        return sorted({rows[n]["item"] for n in cp.chosen if rows[n].get("item")})
