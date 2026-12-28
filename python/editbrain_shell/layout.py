"""A layout as plain data, the JSON kept in the engine's "shell.layout" preference.

    {"windows": [window, ...]}  the first is the main window
    window: {"screen": name, "geometry": [x, y, w, h] (within the screen, in its pixels),
             "state": "normal" | "maximized" | "full_screen", "page": current index,
             "pages": [{"title"?, "root": node}, ...],
             the main window's "toolbars"?: {"top": bar, "side": bar} (buttons.py: each with
             its "area" and "shown"), "toolbar_state"?: Qt's own (base64): where they are}
    node:   {"split": "h" | "v", "sizes": [pixels...], "children": [node, ...]}
          | {"split": "stack", "sizes": [1, 1], "children": [bin area, tools]}  one showing
            at a time, in the same place: the bin area (the Bins panel's tree, and the
            open bins beside it), or the tools over it (bins_and_tools)
          | {"tabs": [panel, ...], "current": index}
    panel:  {"id": unique, "kind": "monitor" | "bins" | "bin" | "timeline" | ..., "title",
             "args": {...}, "home"?: where it last was among others (move_to_page)}

A page is named by its title, else by the panel showing in its first group. Every edit here is on the data
alone: the windows are rebuilt from it.
"""

import copy
from editbrain import text as TX


def panel(id, kind, title, **args):
    return {"id": id, "kind": kind, "title": title, "args": args}


def tabs(*panels, current=0):
    return {"tabs": list(panels), "current": current}


def split(direction, children, sizes):
    return {"split": direction, "sizes": list(sizes), "children": list(children)}


# The bin area's panels (the Project media tab sits among the bins' tabs); any other
# beside them is a tool, shown over them from the tool strip rather than among their tabs.
BIN_KINDS = ("bins", "bin", "project_media")
# Panels used with the bins (takes dropped from a bin onto the Page): beside the bin
# area, never over it, so both show at once.
BESIDE_KINDS = ("pages",)


def monitor_sizes(node):
    """A copy of `node` keeping only the sizes of splits with a monitor among their panels."""
    if "tabs" in node:
        return node
    children = [monitor_sizes(c) for c in node["children"]]
    has = any(p["kind"] == "monitor" for _, g in groups(node) for p in g["tabs"])
    return {**node, "children": children, "sizes": node["sizes"] if has else []}


def stack(bin_area, tools=None):
    """The bin area with the tools over it (a group of them, else none yet: made when one opens)."""
    return {"split": "stack", "sizes": [1, 1], "children": [bin_area, tools] if tools is not None else [bin_area]}


def bin_area(tree, bins=(), sizes=(220, 780)):
    """The Bins panel's tree, and the open bins as their own tabs beside it."""
    return split("h", [tabs(tree), tabs(*bins)], sizes) if bins else tabs(tree)


def area_node_path(root):
    """The path to the whole bin area holding the Bins panel: its stack (the tools over
    it) if it has one, else the tree's group or the split of it and the open bins; None
    if there is no Bins panel."""
    spath = area_path(root, "bins")
    if spath is not None:
        return spath
    for path, g in groups(root):
        if any(t["kind"] == "bins" for t in g["tabs"]):
            if path:
                parent = at(root, path[:-1])
                if parent["split"] == "h" and all("tabs" in c and all(t["kind"] in BIN_KINDS for t in c["tabs"]) for c in parent["children"]):
                    return path[:-1]
            return path
    return None


def beside_bin_area(layout, panels):
    """A new layout with `panels` (a list) as tabs of a group of their own right of the
    bin area, on its page; unchanged if there is no Bins panel."""
    layout = copy.deepcopy(layout)
    for w in layout["windows"]:
        for page in w["pages"]:
            path = area_node_path(page["root"])
            if path is None:
                continue
            node = at(page["root"], path)
            new = split("h", [node, tabs(*panels)], (1, 1))
            if path:
                at(page["root"], path[:-1])["children"][path[-1]] = new
            else:
                page["root"] = new
            return layout
    return layout


def _beside_out_of_stacks(page):
    """Panels of BESIDE_KINDS among the tools over a bin area taken out, to beside it."""
    spath = area_path(page["root"], "bins")
    if spath is None:
        return
    st = at(page["root"], spath)
    over = st["children"][1] if len(st["children"]) > 1 else None  # a stack of the bins alone: no tools yet
    if over is None or "tabs" not in over:
        return
    out = [t for t in over["tabs"] if t["kind"] in BESIDE_KINDS]
    if not out:
        return
    keep = [t for t in over["tabs"] if t["kind"] not in BESIDE_KINDS]
    node = st if keep else st["children"][0]
    if keep:
        shown = over["tabs"][over["current"]]
        over["tabs"] = keep
        over["current"] = keep.index(shown) if shown in keep else 0
    new = split("h", [node, tabs(*out)], (1, 1))
    if spath:
        at(page["root"], spath[:-1])["children"][spath[-1]] = new
    else:
        page["root"] = new


def bins_and_tools(layout):
    """Bins and tools apart: a group holding the Bins panel with tools or bins among its
    tabs becomes the bin area (the tree, the bins as tabs of their own beside it), with
    the tools in a stack over it, shown from the tool strip. Groups elsewhere stay as
    they are. A layout already apart is unchanged."""
    layout = copy.deepcopy(layout)
    for w in layout["windows"]:
        for page in w["pages"]:
            _beside_out_of_stacks(page)
            for path, g in list(groups(page["root"])):
                kinds = [t["kind"] for t in g["tabs"]]
                if "bins" not in kinds or len(kinds) == 1:
                    continue
                beside = [t for t in g["tabs"] if t["kind"] in BESIDE_KINDS]
                if beside:  # beside the bin area, not among its tabs nor over it
                    g["tabs"] = [t for t in g["tabs"] if t["kind"] not in BESIDE_KINDS]
                    g["current"] = 0
                    kinds = [t["kind"] for t in g["tabs"]]
                    if path:
                        at(page["root"], path[:-1])["children"][path[-1]] = split("h", [g, tabs(*beside)], (1, 1))
                    else:
                        page["root"] = split("h", [g, tabs(*beside)], (1, 1))
                    return bins_and_tools(layout)  # the paths have moved: again from the top
                tree = next(t for t in g["tabs"] if t["kind"] == "bins")
                bins = [t for t in g["tabs"] if t["kind"] == "bin"]
                tools = [t for t in g["tabs"] if t["kind"] not in BIN_KINDS]
                shown = g["tabs"][g["current"]]
                spath = area_path(page["root"], tree["id"])
                st = at(page["root"], spath) if spath is not None else None
                if tools and st is not None and len(st["children"]) == 1:
                    st["children"].append(tabs())  # a stack of the bins alone: its tools' group made, joined below
                over = st["children"][1] if st is not None and len(st["children"]) > 1 else None
                if tools and over is not None and "tabs" in over:
                    # Already a bin area: the tools join those over it.
                    over["tabs"].extend(tools)
                    over["current"] = len(over["tabs"]) - 1 if shown in tools else over["current"]
                    g["tabs"] = [t for t in g["tabs"] if t["kind"] in BIN_KINDS]
                    g["current"] = max(0, min(g["current"], len(g["tabs"]) - 1))
                    if len(g["tabs"]) == 1:
                        continue
                    tools = []
                    shown = g["tabs"][g["current"]]
                area = bin_area(tree, bins)
                if bins and shown in bins:
                    area["children"][1]["current"] = bins.index(shown)
                node = area
                if tools:
                    node = stack(area, tabs(*tools, current=tools.index(shown) if shown in tools else 0))
                if path:
                    parent = at(page["root"], path[:-1])
                    parent["children"][path[-1]] = node
                else:
                    page["root"] = node
    return layout


def monitor_buttons():
    """The bar of buttons under the source and record monitors (kinds/buttonbar.py)."""
    from editbrain_shell import buttons
    return panel("monitor_buttons", "buttonbar", TX.tr_later("Monitor buttons"), bar=buttons.default_monitor_bar())


def default():
    """Avid's composer arrangement: bins, source and record across the top with their
    buttons under them, the timeline below, in one maximized window (its toolbars as
    buttons.default_toolbars has them)."""
    monitors = split("v", [split("h", [tabs(panel("source", "monitor", TX.tr_later("Source"), monitor="source")),
                                       tabs(panel("record", "monitor", TX.tr_later("Record"), monitor="record"))], [1000, 1000]),
                           tabs(monitor_buttons())], [1000, 44])
    top = split("h", [stack(bin_area(panel("bins", "bins", TX.tr_later("Bins")))), monitors], [500, 2000])
    root = split("v", [top, tabs(panel("timeline", "timeline", TX.tr_later("Timeline")))], [1100, 900])
    return {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0,
                         "pages": [{"title": TX.tr_later("Edit"), "root": root}]}]}


def groups(node, path=()):
    """Every tab group under node, with its path of child indices."""
    if "tabs" in node:
        yield path, node
    else:
        for i, c in enumerate(node["children"]):
            yield from groups(c, path + (i,))


def panels(layout):
    for w in layout["windows"]:
        for root in roots(w):
            for _, g in groups(root):
                yield from g["tabs"]


def roots(window):
    """A window's pages' roots, then its drawers' (a face's panels kept out of the pages,
    shells/: {"drawers": {name: node}})."""
    return [p["root"] for p in window["pages"]] + list((window.get("drawers") or {}).values())


def at(node, path):
    for i in path:
        node = node["children"][i]
    return node


def find(layout, panel_id):
    """(window index, page index, group path, tab index) of a panel, or None."""
    for wi, w in enumerate(layout["windows"]):
        for pi, p in enumerate(w["pages"]):
            for path, g in groups(p["root"]):
                for ti, t in enumerate(g["tabs"]):
                    if t["id"] == panel_id:
                        return wi, pi, path, ti
    return None


# Panels whose title is the person's own name for what they show, never translated.
NAMED_BY_PERSON = ("bin",)


def shown(panel):
    """A panel's kept title as it is shown. A layout keeps the interface's own titles in
    English, so one layout reads right in any language; a title the person gave shows
    as it is (the catalog has no text for it)."""
    title = panel.get("title") or ""
    return title if not title or panel.get("kind") in NAMED_BY_PERSON else TX.tr(title)


def page_title(page):
    """A page's title as shown."""
    if page.get("title"):
        title = page["title"]
        return TX.tr(title)
    _, g = next(groups(page["root"]))
    return shown(g["tabs"][g["current"]]) if g["tabs"] else ""


def _tidy(node):
    """Empty groups and splits go; a split of one is that one; a split inside a split
    the same way joins it."""
    if "tabs" in node:
        node["current"] = max(0, min(node["current"], len(node["tabs"]) - 1))
        return node if node["tabs"] else None
    kept = []
    for c, size in zip(node["children"], node["sizes"]):
        c = _tidy(c)
        if c is None:
            continue
        if c.get("split") == node["split"]:
            total = sum(c["sizes"]) or 1
            kept += [(cc, size * s / total) for cc, s in zip(c["children"], c["sizes"])]
        else:
            kept.append((c, size))
    if not kept:
        return None
    if len(kept) == 1 and node["split"] != "stack":  # a stack of the bins alone stays one: its tools come over them, and it may be closed
        return kept[0][0]
    node["children"] = [c for c, _ in kept]
    node["sizes"] = [round(s) for _, s in kept]
    return node


HIDDEN_FACES = set()  # faces in the code but not loaded (shells.HIDDEN): a layout kept for one is not used
TRANSIENT_KINDS = ("found",)  # panels that last only while they are open: never kept in a layout
RETIRED_KINDS = ("projects",)  # kinds there are no more (the Projects tool: the Projects and libraries window now), left out of a layout kept from before
RENAMED = {("people", "People"): TX.tr_later("Characters")}  # a kind's title in layouts kept from before it was renamed


def lasting(layout, alive=None):
    """A copy of a layout without the panels that last only while they are open (a
    search's results), but those `alive(panel)` says are open now; and each renamed
    panel given its name of today."""
    import copy
    out = copy.deepcopy(layout)

    gone = []

    def walk(node):
        if "tabs" in node:
            stay = [t for t in node["tabs"] if t.get("kind") not in RETIRED_KINDS and (t.get("kind") not in TRANSIENT_KINDS or (alive is not None and alive(t)))]
            if len(stay) != len(node["tabs"]):
                gone.append(len(node["tabs"]) - len(stay))
                node["tabs"] = stay
            for t in node["tabs"]:
                t["title"] = RENAMED.get((t.get("kind"), t.get("title")), t.get("title"))
        else:
            for c in node.get("children") or []:
                walk(c)
    for w in out.get("windows") or []:
        for root in roots(w):
            walk(root)
    return tidy(out) if gone else out  # a layout nothing was taken from is left exactly as it was


def tidy(layout):
    """Pages left empty go, and windows (but the main one) left with no pages."""
    for w in layout["windows"]:
        pages = []
        for p in w["pages"]:
            root = _tidy(p["root"])
            if root is not None:
                pages.append({**p, "root": root})
        w["pages"] = pages
        w["page"] = max(0, min(w["page"], len(pages) - 1))
    layout["windows"] = [w for i, w in enumerate(layout["windows"]) if i == 0 or w["pages"]]
    return layout


def _take_drawer(layout, panel_id):
    """A panel a face keeps out of the pages (a drawer's) removed from there: it has no
    home among the pages to remember."""
    for w in layout["windows"]:
        drawers = w.get("drawers") or {}
        for name, node in list(drawers.items()):
            for _, g in groups(node):
                for ti, t in enumerate(g["tabs"]):
                    if t["id"] == panel_id:
                        g["tabs"].pop(ti)
                        kept = _tidy(node)
                        if kept is None:
                            del drawers[name]
                        else:
                            drawers[name] = kept
                        return t
    raise KeyError(TX.tr("no panel {panel_id} in the layout", panel_id=repr(panel_id)))


def take(layout, panel_id):
    """Remove a panel, leaving the layout tidy; returns the panel, which remembers the
    panels it was with and beside, if any, as its home."""
    where = find(layout, panel_id)
    if where is None:
        return _take_drawer(layout, panel_id)
    wi, pi, path, ti = where
    root = layout["windows"][wi]["pages"][pi]["root"]
    g = at(root, path)
    home = {"with": [t["id"] for t in g["tabs"] if t["id"] != panel_id]}
    # What it is beside: at the nearest split with others in it. A stack is passed by (the
    # tools in it are over the bins, not beside them), as a split of one is.
    up = list(path)
    while up and (at(root, up[:-1])["split"] == "stack" or len(at(root, up[:-1])["children"]) < 2):
        up.pop()
    if up:
        parent, i = at(root, up[:-1]), up[-1]
        j = i + 1 if i + 1 < len(parent["children"]) else i - 1
        rel, near = next(groups(parent["children"][j]))
        before, after = ("left", "right") if parent["split"] == "h" else ("top", "bottom")
        home["beside"] = [near["tabs"][0]["id"], before if j > i else after]
        home["size"] = parent["sizes"][i]
        if rel:  # beside a split of groups: their panels, to find it again
            home["block"] = [t["id"] for _, g in groups(parent["children"][j]) for t in g["tabs"]]
    p = g["tabs"].pop(ti)
    if home["with"] or "beside" in home:
        p["home"] = home
    if g["current"] > ti or g["current"] >= len(g["tabs"]):
        g["current"] = max(0, g["current"] - 1)
    tidy(layout)
    return p


def move(layout, panel_id, to):
    """A new layout with the panel moved. `to` is one of:
      {"next_to": panel id, "zone": "center" | "left" | "right" | "top" | "bottom", "at"?}
          into that panel's group as a tab (at a place among its tabs, else last), or
          split beside the group ("size": the pixels it takes from the group, else half)
      {"page": window index, "at": index}  a page of its own
      {"window": "new", "screen": name, "geometry": [x, y, w, h]}  a window of its own
      {"edge": "left" | "right" | "top" | "bottom", "on": [window, page]}  beside all of
          that page, along its edge ("size": the share of the page it takes, else a fifth)
    Moving a panel onto its own group, or beside a group holding only itself, changes
    nothing."""
    layout = copy.deepcopy(layout)
    if "edge" in to:
        return _to_edge(layout, panel_id, to)
    anchor = to.get("next_to")
    if anchor is not None:
        wi, pi, path, _ = find(layout, anchor)
        group = at(layout["windows"][wi]["pages"][pi]["root"], path)["tabs"]
        if anchor == panel_id:
            if (to["zone"] == "center" and "at" not in to) or len(group) == 1:
                return layout
            # Split off its own group: beside what stays in it.
            anchor = next(t["id"] for t in group if t["id"] != panel_id)
    before = to.get("at")
    if anchor is not None and before is not None:
        # The place among the tabs, counted without the panel if it is in that group.
        ids = [t["id"] for t in group]
        if panel_id in ids and ids.index(panel_id) < before:
            before -= 1
        if panel_id in ids:
            anchor = next((t for t in ids if t != panel_id), None)
            if anchor is None:
                return layout
    p = take(layout, panel_id)
    if anchor is not None:
        wi, pi, path, _ = find(layout, anchor)
        page = layout["windows"][wi]["pages"][pi]
        g = at(page["root"], path)
        if to["zone"] == "center":
            i = len(g["tabs"]) if before is None else max(0, min(before, len(g["tabs"])))
            g["tabs"].insert(i, p)
            g["current"] = i
        else:
            direction = "h" if to["zone"] in ("left", "right") else "v"
            after = to["zone"] in ("right", "bottom")
            new = tabs(p)
            parent = at(page["root"], path[:-1]) if path else None
            if parent is not None and parent["split"] == direction:
                i = path[-1]
                share = min(to.get("size") or parent["sizes"][i] / 2, parent["sizes"][i] * 0.8)
                parent["sizes"][i] = round(parent["sizes"][i] - share)
                parent["children"].insert(i + after, new)
                parent["sizes"].insert(i + after, round(share))
            else:
                pair = [g, new] if after else [new, g]
                s = split(direction, pair, [500, 500])
                if path:
                    parent["children"][path[-1]] = s
                else:
                    page["root"] = s
        layout["windows"][wi]["page"] = pi
    elif "page" in to:
        w = layout["windows"][min(to["page"], len(layout["windows"]) - 1)]
        i = max(0, min(to.get("at", len(w["pages"])), len(w["pages"])))
        w["pages"].insert(i, {"root": tabs(p)})
        w["page"] = i
    else:
        layout["windows"].append({"screen": to.get("screen", ""), "geometry": list(to.get("geometry", [100, 100, 960, 600])),
                                  "state": "normal", "page": 0, "pages": [{"root": tabs(p)}]})
    return tidy(layout)


def area_path(root, panel_id="bins"):
    """The path to the stack (the bin area and the tools over it) holding a panel, or None."""
    def walk(node, path, stack):
        if "tabs" in node:
            return stack if any(t["id"] == panel_id for t in node["tabs"]) else None
        here = path if node["split"] == "stack" else stack
        for i, c in enumerate(node["children"]):
            got = walk(c, path + (i,), here)
            if got is not None:
                return got
        return None
    return walk(root, (), None)


AREA = "__bin_area__"  # stands in for the bin area while it moves


def move_area(layout, to):
    """A new layout with the bin area (the Bins panel's stack, the open bins and the
    tools with it) moved whole, as `move` moves a panel; onto a group's tabs, it goes
    beside that group, on its left. Onto itself, nothing changes."""
    layout = copy.deepcopy(layout)
    where = find(layout, "bins")
    if where is None:
        return layout
    wi, pi = where[:2]
    page = layout["windows"][wi]["pages"][pi]
    path = area_path(page["root"])
    if path is None:
        return move(layout, "bins", to)
    area = at(page["root"], path)
    anchor = to.get("next_to")
    if "edge" not in to and anchor is not None and any(t["id"] == anchor for _, g in groups(area) for t in g["tabs"]):
        return layout
    stand_in = tabs(panel(AREA, "bins", TX.tr_later("Bins")))
    if path:
        at(page["root"], path[:-1])["children"][path[-1]] = stand_in
    else:
        page["root"] = stand_in
    if to.get("zone") == "center":
        to = {**to, "zone": "left"}
        to.pop("at", None)
    out = move(layout, AREA, to)
    for w in out["windows"]:
        for p in w["pages"]:
            for gpath, g in list(groups(p["root"])):
                if [t["id"] for t in g["tabs"]] == [AREA]:
                    if gpath:
                        at(p["root"], gpath[:-1])["children"][gpath[-1]] = area
                    else:
                        p["root"] = area
                    return out
    return out


def _to_edge(layout, panel_id, to):
    wi, pi = to["on"]
    page = layout["windows"][wi]["pages"][pi]
    marker = page.setdefault("_edge", True)  # the page found again after take tidies
    p = take(layout, panel_id)
    page = next(pg for w in layout["windows"] for pg in w["pages"] if pg.pop("_edge", None) is marker)
    side = to["edge"]
    direction = "h" if side in ("left", "right") else "v"
    share = to.get("size") or 0.2
    new, root = tabs(p), page["root"]
    pair, sizes = ([new, root], [share, 1 - share]) if side in ("left", "top") else ([root, new], [1 - share, share])
    page["root"] = split(direction, pair, [round(s * 10000) for s in sizes])
    return tidy(layout)


def under(layout, p, ids):
    """A new layout with panel p in a group of its own under the panels `ids` (all of
    them that are on one page with the first found): beneath the smallest part of the page
    holding them all."""
    layout = copy.deepcopy(layout)
    where = [find(layout, i) for i in ids]
    where = [w for w in where if w is not None]
    if not where:
        layout["windows"][0]["pages"][layout["windows"][0]["page"]]["root"] = split(
            "v", [layout["windows"][0]["pages"][layout["windows"][0]["page"]]["root"], tabs(p)], [1000, 44])
        return tidy(layout)
    wi, pi = where[0][:2]
    paths = [w[2] for w in where if w[:2] == (wi, pi)]
    common = paths[0]
    for q in paths[1:]:
        n = 0
        while n < min(len(common), len(q)) and common[n] == q[n]:
            n += 1
        common = common[:n]
    page = layout["windows"][wi]["pages"][pi]
    node = at(page["root"], common)
    s = split("v", [node, tabs(p)], [1000, 44])
    if common:
        at(page["root"], common[:-1])["children"][common[-1]] = s
    else:
        page["root"] = s
    layout["windows"][wi]["page"] = pi
    return tidy(layout)


MONITOR_BAR = "monitor_buttons"
BAND = "toolbar_band"


def _sole(node, ids):
    """Whether every group in node holds one of the panels `ids`."""
    return all(any(t["id"] in ids for t in g["tabs"]) for _, g in groups(node))


def _bar_sits(layout, bar, ids):
    """Whether panel `bar`, alone in its group, is right below a part of the page holding
    the panels `ids` and nothing else."""
    wi, pi, path, _ = find(layout, bar)
    root = layout["windows"][wi]["pages"][pi]["root"]
    if not path or len(at(root, path)["tabs"]) != 1:
        return False
    parent, i = at(root, path[:-1]), path[-1]
    if parent["split"] != "v" or i == 0:
        return False
    near = path[:-1] + (i - 1,)
    return _sole(at(root, near), ids) and all(find(layout, x)[:2] == (wi, pi) and _inside(near, find(layout, x)[2]) for x in ids)


def _inside(outer, path):
    return tuple(path[:len(outer)]) == tuple(outer)


def _wrap(layout, ids, p, below):
    """Panel p in a group of its own below (or above) the panels `ids`, as wide as they
    are: their part of the page, a run of a split's children made a split of its own when
    they share one with others. False if they are not side by side."""
    where = [find(layout, i) for i in ids]
    wi, pi = where[0][:2]
    page = layout["windows"][wi]["pages"][pi]
    paths = [w[2] for w in where]
    common = paths[0]
    for q in paths[1:]:
        n = 0
        while n < min(len(common), len(q)) and common[n] == q[n]:
            n += 1
        common = common[:n]
    node = at(page["root"], common)
    if "tabs" not in node:
        held = sorted({q[len(common)] for q in paths})
        if held != list(range(held[0], held[-1] + 1)):
            return False
        if len(held) < len(node["children"]) and all(_sole(node["children"][k], ids) for k in held):
            a, b = held[0], held[-1] + 1
            run = split(node["split"], node["children"][a:b], node["sizes"][a:b]) if b - a > 1 else node["children"][a]
            size = sum(node["sizes"][a:b])
            node["children"][a:b] = [split("v", [run, tabs(p)] if below else [tabs(p), run], [1000, 44] if below else [44, 1000])]
            node["sizes"][a:b] = [size]
            return True
        if not _sole(node, ids):
            return False
    s = split("v", [node, tabs(p)] if below else [tabs(p), node], [1000, 44] if below else [44, 1000])
    if common:
        at(page["root"], common[:-1])["children"][common[-1]] = s
    else:
        page["root"] = s
    return True


def place_bars(layout, band=False):
    """The layout with the monitor buttons right under the monitors, exactly as wide as
    they are (source and record side by side, else record alone), and, with band, the
    toolbar band right above the timeline, as wide as it (none without band)."""
    layout = copy.deepcopy(layout)
    if find(layout, MONITOR_BAR) is not None:
        both = [find(layout, i) for i in ("source", "record")]
        choices = [["source", "record"], ["record"]] if all(both) and both[0][:2] == both[1][:2] else [["record"]] if both[1] else [["source"]] if both[0] else []
        for ids in choices:
            if _bar_sits(layout, MONITOR_BAR, ids):
                break
            trial = copy.deepcopy(layout)
            p = take(trial, MONITOR_BAR)
            p.pop("home", None)
            if all(find(trial, i) for i in ids) and _wrap(trial, ids, p, True):
                layout = tidy(trial)
                break
    tl = next((t["id"] for t in panels(layout) if t["kind"] == "timeline"), None)
    have = find(layout, BAND) is not None
    if have and (not band or tl is None):
        take(layout, BAND)
    elif band and tl is not None:
        if have and _bar_sits_above(layout, BAND, tl):
            return layout
        if have:
            take(layout, BAND)
        if _wrap(layout, [tl], panel(BAND, "toolband", TX.tr_later("Toolbars")), False):
            tidy(layout)
    return layout


def _bar_sits_above(layout, bar, below_id):
    """Whether panel `bar`, alone in its group, is right above the group of `below_id`."""
    wi, pi, path, _ = find(layout, bar)
    root = layout["windows"][wi]["pages"][pi]["root"]
    if not path or len(at(root, path)["tabs"]) != 1:
        return False
    parent, i = at(root, path[:-1]), path[-1]
    w = find(layout, below_id)
    return parent["split"] == "v" and i + 1 < len(parent["children"]) and w[:2] == (wi, pi) and tuple(w[2]) == tuple(path[:-1]) + (i + 1,)


def _ids(node):
    return {t["id"] for _, g in groups(node) for t in g["tabs"]}


def _back_beside(layout, panel_id, block, zone, size):
    """A panel put back beside the split it was beside, the one holding the panels of
    `block`, on the side it was (`zone`), at its old size; the Bins panel with its stack,
    for the tools. Tidying may have merged that split into its parent, so its children
    holding those panels are gathered into a split of their own again."""
    p = take(layout, panel_id)
    p.pop("home", None)
    node = stack(tabs(p)) if p["kind"] == "bins" else tabs(p)
    want = set(block)
    wi, pi, _, _ = find(layout, block[0])
    pg = layout["windows"][wi]["pages"][pi]
    path = []
    while True:  # down to the smallest split holding the whole block
        n = at(pg["root"], path)
        inner = [i for i, c in enumerate(n.get("children", [])) if want <= _ids(c)]
        if not inner:
            break
        path.append(inner[0])
    n = at(pg["root"], path)
    first = zone in ("left", "top")
    way = "h" if zone in ("left", "right") else "v"
    size = size or 500
    if "children" in n:
        ks = [i for i, c in enumerate(n["children"]) if _ids(c) & want]
        lo, hi = ks[0], ks[-1]
        if len(ks) < len(n["children"]) and n["split"] != way:
            # The block merged into a split the other way: gathered back into one node.
            sub = split(n["split"], n["children"][lo:hi + 1], list(n["sizes"][lo:hi + 1]))
            n["children"][lo:hi + 1] = [sub]
            n["sizes"] = list(n["sizes"][:lo]) + [sum(n["sizes"][lo:hi + 1])] + list(n["sizes"][hi + 1:])
            path, n = path + [lo], sub
        elif n["split"] == way and len(ks) < len(n["children"]):
            at_k = lo if first else hi + 1
            n["children"].insert(at_k, node)
            n["sizes"] = list(n["sizes"])
            n["sizes"].insert(at_k, size)
            layout["windows"][wi]["page"] = pi
            return tidy(layout)
    rest = 2000
    new = split(way, [node, n] if first else [n, node], [size, rest] if first else [rest, size])
    if path:
        at(pg["root"], path[:-1])["children"][path[-1]] = new
    else:
        pg["root"] = new
    layout["windows"][wi]["page"] = pi
    return tidy(layout)


def move_to_page(layout, panel_id, window, page):
    """Put a panel on a page: back with the panels it was with, else beside the one it
    was beside, else as a new split down the page's left edge."""
    layout = copy.deepcopy(layout)
    target = layout["windows"][window]["pages"][page]
    here = [t["id"] for _, g in groups(target["root"]) for t in g["tabs"]]
    if panel_id in here:
        return layout
    p = next(x for x in panels(layout) if x["id"] == panel_id)
    home = p.get("home", {})
    mate = next((m for m in home.get("with", []) if m in here), None)
    if mate:
        return move(layout, panel_id, {"next_to": mate, "zone": "center"})
    beside = home.get("beside")
    if beside and home.get("block") and set(home["block"]) <= set(here):
        return _back_beside(layout, panel_id, home["block"], beside[1], home.get("size"))
    if beside and beside[0] in here:
        return move(layout, panel_id, {"next_to": beside[0], "zone": beside[1], "size": home.get("size")})
    anchor = here[0]
    p = take(layout, panel_id)
    wi, pi, _, _ = find(layout, anchor)
    pg = layout["windows"][wi]["pages"][pi]
    pg["root"] = split("h", [tabs(p), pg["root"]], [500, 1500])
    layout["windows"][wi]["page"] = pi
    return tidy(layout)


def move_page(layout, window, page, to_window=None, geometry=None, screen=""):
    """A page to another window, or (to_window None) to a new window of its own."""
    layout = copy.deepcopy(layout)
    p = layout["windows"][window]["pages"].pop(page)
    if to_window is None:
        layout["windows"].append({"screen": screen, "geometry": list(geometry or [100, 100, 960, 600]), "state": "normal",
                                  "page": 0, "pages": [p]})
    else:
        w = layout["windows"][to_window]
        w["pages"].append(p)
        w["page"] = len(w["pages"]) - 1
    return tidy(layout)


def close_window(layout, window):
    """A window closes; its pages join the main window, so nothing is lost."""
    layout = copy.deepcopy(layout)
    if window == 0:
        return layout
    w = layout["windows"].pop(window)
    layout["windows"][0]["pages"] += w["pages"]
    return tidy(layout)


def close_panel(layout, panel_id):
    layout = copy.deepcopy(layout)
    if find(layout, panel_id) is not None:  # (one the layout doesn't hold: nothing to take)
        take(layout, panel_id)
    return layout


def check(layout):
    """Problems with a layout given by someone else, as text; empty if none."""
    try:
        ids = [p["id"] for p in panels(layout)]
        if not layout["windows"]:
            return TX.tr("a layout needs a window")
        for w in layout["windows"]:
            if w["state"] not in ("normal", "maximized", "full_screen") or len(w["geometry"]) != 4:
                return TX.tr("window {w}: state or geometry", w=w)
            for p in w["pages"]:
                for _, g in groups(p["root"]):
                    if not g["tabs"]:
                        return TX.tr("an empty tab group")
    except (KeyError, TypeError, IndexError) as e:
        return f"not a layout: {e!r}"
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        return TX.tr("panels listed twice: {names}", names=', '.join(sorted(dup)))
    if layout.get("face") in HIDDEN_FACES:
        return TX.tr("it is for {face}, which is switched off for now", face=layout['face'].capitalize())
    return ""
