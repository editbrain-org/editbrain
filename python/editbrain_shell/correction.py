"""Correcting the picture: the Color panel's actions (kinds/correction.py), and the
Color layout, its own arrangement for grading with the scopes, in and out on one key.

What is corrected is the picture item chosen in the timeline (one alone), else the top
picture under the record monitor's playhead on the selected tracks; with the panel's
"Track" chosen, that item's whole track (SetCorrection, GetCorrection). Its wheels are
in luma and color difference, as the vectorscope shows them: a wheel's puck at (cb,
cr), its master slider luma, both added to the control's neutral red, green and blue."""

import os

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX

from . import layout as L
from .actions import action

PANEL = "colour"
SCOPES = "scopes"
TRACKS_OFF = "timeline.tracks_off"
IMPORT = "\0import"  # the Look list's "Import a LUT file…"
PURPOSE = "\0purpose"  # and its "What this look is for…"
# What a look can be made for (docs/aces.md): it is applied through that picture.
MADE_FOR = {"rec709": "Rec. 709", "acescct": "ACEScct"}
LAYOUT = "shell.colour_layout"  # preference: the layout to go back to, while in the Color layout
LUMA = (0.2126, 0.7152, 0.0722)
NEUTRAL = {"lift": 0.0, "gamma": 0.0, "gain": 1.0, "offset": 0.0}
# The controls outside a window before any are set (the engine's defaults).
OUTSIDE = {"lift": [0.0] * 3, "gamma": [0.0] * 3, "gain": [1.0] * 3, "offset": [0.0] * 3, "contrast": 1.0, "pivot": 0.435,
           "saturation": 1.0, "temperature": 0.0, "tint": 0.0, "look": None, "bypass": False}
# The engine's ranges of each control (Correction in crates/engine/src/correction.rs).
RANGES = {"lift": (-1.0, 1.0), "gamma": (-2.0, 2.0), "gain": (0.0, 4.0), "offset": (-1.0, 1.0)}
WHEELS = {
    "lift": {"title": TX.tr_later("Lift"), "reach": 0.25, "master": (-0.5, 0.5)},
    "gamma": {"title": TX.tr_later("Gamma"), "reach": 0.5, "master": (-1.0, 1.0)},
    "gain": {"title": TX.tr_later("Gain"), "reach": 0.5, "master": (-1.0, 1.0)},
    "offset": {"title": TX.tr_later("Offset"), "reach": 0.25, "master": (-0.5, 0.5)},
}
# name, title, the slider's range, default, the typed range, decimals
SLIDERS = [
    ("contrast", TX.tr_later("Contrast"), (0.5, 2.0), 1.0, (0.0, 4.0), 3),
    ("pivot", TX.tr_later("Pivot"), (0.0, 1.0), 0.435, (0.0, 1.0), 3),
    ("saturation", TX.tr_later("Saturation"), (0.0, 2.0), 1.0, (0.0, 4.0), 3),
    ("temperature", TX.tr_later("Temperature"), (-1.0, 1.0), 0.0, (-1.0, 1.0), 3),
    ("tint", TX.tr_later("Tint"), (-1.0, 1.0), 0.0, (-1.0, 1.0), 3),
]


def rgb_of(y, cb, cr):
    """Red, green and blue of luma and color difference (Rec. 709)."""
    r = y + 1.5748 * cr
    b = y + 1.8556 * cb
    return r, (y - LUMA[0] * r - LUMA[2] * b) / LUMA[1], b


def split(name, rgb):
    """A wheel's (master, (cb, cr)) from its control's red, green and blue."""
    d = [v - NEUTRAL[name] for v in rgb]
    y = sum(k * v for k, v in zip(LUMA, d))
    return y, ((d[2] - y) / 1.8556, (d[0] - y) / 1.5748)


def join(name, master, chroma):
    """The control's red, green and blue from a wheel's master and (cb, cr), within the
    engine's range."""
    lo, hi = RANGES[name]
    return [round(min(hi, max(lo, NEUTRAL[name] + v)), 5) for v in rgb_of(master, *chroma)]


def timeline_panel(shell):
    return next((h.instance for h in shell.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)


def place(shell):
    """What the Color panel corrects: {"item", "track", "name", "track_name"}, or None."""
    m = shell.monitor_states["record"]
    seq = m.sequence
    if not seq:
        return None
    e = shell.engine
    tl = timeline_panel(shell)
    if tl is not None and tl.sequence == seq and tl.tracks:
        tracks, off, chosen = tl.tracks, tl.tracks_off, tl.selected
    else:
        try:
            tracks = e.timeline(seq).get("tracks", [])
            off = set(e.view(seq).get(seq, {}).get(TRACKS_OFF) or [])
        except Exception:  # noqa: BLE001  (gone)
            return None
        chosen = set()
    video = [t for t in tracks if t["kind"] == "Video"]
    names = {t["id"]: t["label"] for t in video}
    found = None
    picked = [(t, it) for t in video for it in t["items"] if it["id"] in chosen]
    if len(picked) == 1:
        found = picked[0]
    else:
        at = m.frame * m.frame_flicks()
        for t in reversed(video):
            if t["id"] in off:
                continue
            it = next((it for it in t["items"] if it["start"] <= at < it["start"] + it["dur"]), None)
            if it is not None:
                found = (t, it)
                break
    if found is None:
        return None
    t, it = found
    name = TX.tr("the item")
    src = it.get("source")
    if isinstance(src, dict) and "Clip" in src:
        ob = e.objects(ids=[src["Clip"]["clip"]])
        if ob:
            name = ob[0]["props"].get("editbrain.name", name)
    track_name = t.get("name") or names[t["id"]]
    if track_name != names[t["id"]]:
        track_name = f"{names[t['id']]} ({track_name})"
    return {"item": it["id"], "track": t["id"], "name": name, "track_name": track_name, "sequence": seq,
            "clip": src["Clip"]["clip"] if isinstance(src, dict) and "Clip" in src else 0}


def panel(shell):
    h = shell.widgets.get(PANEL)
    return h.instance if h is not None else None


def show_panel(ctx):
    """The Color tab, beside the Bins panel (opened there if the layout has none)."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Color")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.bring_forward(h)
    return h.instance if h is not None else None


def _shown(ctx):
    p = panel(ctx.shell) or show_panel(ctx)
    if p is None:
        raise RuntimeError(TX.tr("the Color panel didn't open"))
    p.refresh()
    return p


def _target(ctx):
    p = _shown(ctx)
    t = p.target()
    if not t:
        raise RuntimeError(TX.tr("Nothing to correct: park the record monitor on a picture in the sequence"))
    return p, t


@action("colour.window", "Color tab")
def colour_window(ctx):
    """Show the Color tab beside the bins, correcting the picture under the record
    monitor's playhead (or the one chosen in the timeline)."""
    show_panel(ctx)
    _shown(ctx)


@action("colour.target_item", "Correct this use")
def target_item(ctx):
    """The Color panel corrects the item itself: this one use of its clip."""
    p = _shown(ctx)
    p.ctx.set_args(target="item")
    p.refresh()


@action("colour.target_track", "Correct the whole track")
def target_track(ctx):
    """The Color panel corrects the item's track: everything on it, after each item's
    own correction."""
    p = _shown(ctx)
    p.ctx.set_args(target="track")
    p.refresh()


@action("colour.bypass", "Bypass the correction")
def bypass(ctx):
    """Turn the correction being edited off, or back on, kept as it is: to see the
    picture without it."""
    p, t = _target(ctx)
    on = not p.info["correction"].get("bypass")
    ctx.engine.set_correction(t, {"bypass": on}, label=TX.tr("Bypass correction") if on else TX.tr("Correction back on"))
    p.refresh()


@action("colour.reset", "Reset the correction")
def reset(ctx):
    """Put every control of the correction being edited back to its default: no
    correction (one undo step)."""
    p, t = _target(ctx)
    ctx.engine.set_correction(t, {}, replace=True, label=TX.tr("Reset correction"))
    p.refresh()


@action("colour.copy", "Copy the correction")
def copy_correction(ctx):
    """Copy the correction being edited (the item's, or its track's), to paste onto
    other clips with Paste the correction."""
    p, t = _target(ctx)
    ctx.shell.copied_correction = {"name": p.place["name"], "correction": ctx.engine.correction(t)["correction"]}
    ctx.shell.say(TX.tr("Copied the correction of {name}", name=p.place['name']))


@action("colour.paste", "Paste the correction")
def paste_correction(ctx):
    """Give the copied correction to the picture items chosen in the timeline, else to
    what is being corrected (one undo step); each keeps its own from then on."""
    from . import paste_settings as PS
    cp = getattr(ctx.shell, "copied_correction", None)
    if not cp:
        raise RuntimeError(TX.tr("Nothing copied: Copy the correction first"))
    to = [it["id"] for it, kind in PS.chosen_items(ctx.shell) if kind == "Video"]
    if not to:
        p, t = _target(ctx)
        to = [t]
    ctx.engine.set_correction(to, cp["correction"], replace=True, label=TX.tr("Paste correction"))
    ctx.shell.say(TX.trn("Pasted the correction of {name} onto {n} item", "Pasted the correction of {name} onto {n} items", len(to), name=cp["name"]))
    shown = panel(ctx.shell)
    if shown is not None:
        shown.refresh()


@action("colour.copy_to_uses", "Copy the correction to the clip's other uses")
def copy_to_uses(ctx):
    """Give every other use of this item's clip in the sequence the same correction
    (one undo step); each keeps its own from then on."""
    p, _ = _target(ctx)
    pl = p.place
    if not pl["clip"]:
        raise RuntimeError(TX.tr("This item isn't a clip's use"))
    tracks = ctx.engine.timeline(pl["sequence"]).get("tracks", [])
    others = [it["id"] for t in tracks if t["kind"] == "Video" for it in t["items"]
              if it["id"] != pl["item"] and isinstance(it.get("source"), dict) and it["source"].get("Clip", {}).get("clip") == pl["clip"]]
    if not others:
        ctx.shell.say(TX.tr("{name} isn't used anywhere else in the sequence", name=pl['name']))
        return
    mine = ctx.engine.correction(pl["item"])["correction"]
    ctx.engine.set_correction(others, mine, replace=True, label=TX.tr("Copy correction"))
    ctx.shell.say(TX.trn("Copied to {n} other use of {name}", "Copied to {n} other uses of {name}", len(others), name=pl["name"]))


def look_library(ctx, p):
    """Whose library the corrected item's looks are in: its clip's media's, or (0) the
    project's own for an adjustment layer, which has no media."""
    clip = p.place["clip"]
    if not clip:
        raise RuntimeError(TX.tr("A look goes on a clip's use: this item has no media"))
    row = (ctx.engine.clips([clip]) or [{}])[0]
    return 0 if row.get("generated") == "adjustment" else clip


def ask_made_for(ctx, name, now="", what="look"):
    """Ask what picture look `name` was made for: "rec709", "acescct", or None (put away)."""
    said = " " + TX.tr("It is said to be for {picture} now.", picture=MADE_FOR[now]) if now in MADE_FOR else ""
    if what != "look":
        return ctx.shell.ask(TX.tr("What picture was the {what} {name} made for?", what=what, name=name) + "\n\n"
                             + TX.tr("One made for Rec. 709 takes the picture as a screen shows it, after an ACES project's output transform.") + " "
                             + TX.tr("One made for ACEScct takes an ACES project's picture in place of that transform, and cannot be used in any other project."),
                             MADE_FOR, default="rec709")
    return ctx.shell.ask(TX.tr("What picture was the look {name} made for?", name=name) + said + "\n\n"
                         + TX.tr("A look made for Rec. 709 is applied to the picture as a screen shows it; in an ACES project that goes "
                                 "by way of the output transform and back, and what is brighter than white is lost.") + " "
                         + TX.tr("A look made for ACEScct is applied to an ACES project's picture as it is, and to no other project's."),
                         MADE_FOR, default=now if now in MADE_FOR else "rec709")


@action("colour.import_look", "Import a look LUT…")
def import_look(ctx, path=None, made_for=None):
    """Copy a LUT file (.cube or .3dl) into the library of the corrected item's media (an
    adjustment layer's into the project's own), to choose as its look. `made_for` says
    the picture it was made for, "rec709" or "acescct"; none asks."""
    p, t = _target(ctx)
    clip = look_library(ctx, p)
    if path is None:
        from . import choosers as CH
        path = CH.file(ctx, TX.tr("Import a look"), None, "LUTs (*.cube *.3dl)", over=QtWidgets.QApplication.activeWindow())
        if not path:
            return
    if made_for is None:
        made_for = ask_made_for(ctx, os.path.basename(path))
        if made_for is None:
            return
    ctx.engine.import_lut(path, clip, takes=made_for, gives=made_for, look_of=[t] if isinstance(t, int) else list(t))
    p.refresh()


@action("colour.viewing_lut", "Viewing LUT on or off")
def viewing_lut(ctx, on=None):
    """Show this machine's monitors through the project's viewing LUT (Settings ▸
    Project ▸ Viewing LUT), or not: `on` true or false, none for the other of what it
    is. The project's choice of LUT stays; renders never have it."""
    v = ctx.engine.color_management().get("viewing_lut") or {}
    if not v.get("name"):
        raise RuntimeError(TX.tr("The project has no viewing LUT: choose one in Settings ▸ Project ▸ Viewing LUT"))
    on = (not v.get("on")) if on is None else bool(on)
    if on:
        ctx.engine.set_preference("color.viewing_lut_off", remove=True)
    else:
        ctx.engine.set_preference("color.viewing_lut_off", True)
    why = (ctx.engine.color_management().get("viewing_lut") or {}).get("problem")
    ctx.shell.say(TX.tr("Viewing LUT {name} off", name=v["name"]) if not on else TX.tr("Viewing LUT {name} cannot be shown: {why}", name=v["name"], why=why) if why
                  else TX.tr("Viewing LUT {name} on", name=v["name"]))


@action("colour.look_purpose", "What this look is for…")
def look_purpose(ctx, made_for=None):
    """Say what picture the corrected item's look was made for, "rec709" or "acescct"
    (none asks): it is applied through that picture from then on, wherever it is used."""
    p, _ = _target(ctx)
    name = ((p.info or {}).get("correction") or {}).get("look")
    if not name:
        raise RuntimeError(TX.tr("This correction has no look"))
    if made_for is None:
        made_for = ask_made_for(ctx, name, ((p.info or {}).get("lut_purposes") or {}).get(name, {}).get("takes", ""))
        if made_for is None:
            return
    ctx.engine.set_lut_purpose(name, takes=made_for, gives=made_for, clip=look_library(ctx, p))
    p.refresh()


def show_scopes(shell, key, windows, values=None):
    """The scopes a Scopes panel (key) shows, as [(window, kind)] (empty: none); the
    engine is given every panel's. `values`: what they measure in an ACES project,
    "shown" or "working" (one answer for every panel: the last given)."""
    shown = shell.__dict__.setdefault("scope_windows", {})
    if windows:
        shown[key] = list(windows)
    else:
        shown.pop(key, None)
    if values is not None:
        shell.scope_values = values
    shell.engine.set_scopes([w for ws in shown.values() for w in ws], values=shell.__dict__.get("scope_values", ""))


def colour_layout():
    """The Color layout: the Color panel and the record monitor across the top with the
    scopes beside it, the timeline below."""
    top = L.split("h", [L.tabs(L.panel(PANEL, PANEL, TX.tr_later("Color")), L.panel("bins", "bins", TX.tr_later("Bins"))),
                        L.tabs(L.panel("record", "monitor", TX.tr_later("Record"), monitor="record")),
                        L.tabs(L.panel(SCOPES, SCOPES, TX.tr_later("Scopes")))], [760, 960, 700])
    root = L.split("v", [top, L.tabs(L.panel("timeline", "timeline", TX.tr_later("Timeline")))], [1250, 750])
    return {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0,
                         "pages": [{"title": TX.tr_later("Color"), "root": root}]}]}


@action("colour.layout", "Color layout, in and out")
def toggle_layout(ctx):
    """Into the Color layout (the Color panel, the record monitor and the scopes over the
    timeline), or back to the layout you were in."""
    sh = ctx.shell
    back = sh.engine.preferences(LAYOUT).get(LAYOUT)
    if back:
        sh.engine.set_preference(LAYOUT, remove=True)
        sh.apply(back, place=True)
        return
    sh.engine.set_preference(LAYOUT, sh.snapshot())
    sh.apply(colour_layout(), place=True)
    sh.show_panel(PANEL)  # a tool over the bins: shown, not a click away


@action("colour.isolate", "Isolate: a second window")
def isolate(ctx):
    """A masked adjustment layer over the Color panel's item, for the whole of it: an
    ellipse in the middle as its mask (move and size it on the record monitor), chosen in
    the timeline so the Color panel corrects it. Its correction is done to what is below
    it inside the ellipse, on top of the item's own: another window. One undo step."""
    sh, e = ctx.shell, ctx.engine
    p = place(sh)
    if p is None:
        raise RuntimeError(TX.tr("Park the record monitor on a picture in the sequence, or choose one in the timeline"))
    made = e.isolate(p["item"])
    layer, sid = made["item"], made["source"]
    tl = timeline_panel(sh)
    if tl is not None:
        tl.select([{"id": layer}])
    from . import masking as MS
    MS.show(sh, layer, sid)
    sh.say(TX.tr("A window over the item: move and size its ellipse on the record monitor, then correct it in the Color panel"))
    return layer


# Curves, ranges and secondaries (kinds/correction_sections.py).

@action("colour.reset_curve", "Reset the curve shown")
def reset_curve(ctx, curve=None):
    """Take every point off the curve the Color tab's Curves section shows (or `curve`,
    by name: "master", "red", "hue_saturation", ...): it changes nothing again. One undo
    step."""
    p, t = _target(ctx)
    name = curve or (p.sections.editor.name if "curves" in p.sections.built else "master")
    ctx.engine.set_correction(t, {"curves": {name: None}}, label=TX.tr("Reset the curve"))
    p.refresh()


def _solo(part):
    def run(ctx, secondary=0):
        p, _t = _target(ctx)
        which = (part, int(secondary) or p.sections.sel + 1) if part == "secondary" else (part, 0)
        if part == "secondary" and which[1] > len(p.correction().get("secondaries") or []):
            raise RuntimeError(TX.tr("The correction has no such secondary to solo"))
        p.solo(None if p.soloed() == which else which)
    title, first = SOLOS[part]
    run.__doc__ = TX.sentences(first, TX.tr_later("Again turns it off. A way of looking: never saved, and not in renders."),
                               *([TX.tr_later("`secondary`: which, from 1.")] if part == "secondary" else []))
    action(f"colour.solo_{part}", title)(run)


SOLOS = {  # part: its command's title, and how its help starts
    "shadows": (TX.tr_later("Solo the shadows"), TX.tr_later(
        "Solo the shadows of the correction the Color tab shows: the record monitor shows, in black and white, how much of each pixel "
        "it takes (white all of it, black none), so what its controls change is seen before they are moved.")),
    "midtones": (TX.tr_later("Solo the midtones"), TX.tr_later(
        "Solo the midtones of the correction the Color tab shows: the record monitor shows, in black and white, how much of each pixel "
        "it takes (white all of it, black none), so what its controls change is seen before they are moved.")),
    "highlights": (TX.tr_later("Solo the highlights"), TX.tr_later(
        "Solo the highlights of the correction the Color tab shows: the record monitor shows, in black and white, how much of each pixel "
        "it takes (white all of it, black none), so what its controls change is seen before they are moved.")),
    "secondary": (TX.tr_later("Solo the secondary shown"), TX.tr_later(
        "Solo the secondary shown of the correction the Color tab shows: the record monitor shows, in black and white, how much of each pixel "
        "it takes (white all of it, black none), so what its controls change is seen before they are moved.")),
}


for _part in ("shadows", "midtones", "highlights", "secondary"):
    _solo(_part)


@action("colour.solo_off", "Solo nothing")
def solo_off(ctx):
    """Turn off the Color tab's solo: the record monitor shows the picture again."""
    p, _t = _target(ctx)
    p.solo(None)


@action("colour.add_secondary", "Add a secondary")
def add_secondary(ctx):
    """Add a secondary to the correction the Color tab shows: a correction of its own
    for the pixels it picks by hue, saturation and brightness. It starts by taking
    everything; narrow its ranges, or use Pick. Up to four. One undo step; returns which
    it is, from 1."""
    p, _t = _target(ctx)
    p.sections.build("secondaries")
    return p.sections.add_secondary()


@action("colour.remove_secondary", "Remove the secondary shown")
def remove_secondary(ctx):
    """Remove the secondary the Color tab's Secondaries section shows. One undo step."""
    p, _t = _target(ctx)
    p.sections.build("secondaries")
    p.sections.remove_secondary()


class SecondaryPick:
    """The eyedropper on the record monitor for a secondary: a click (5 by 5 of the
    picture) or a box dragged makes one that picks that color, as it was before the
    correction, and solos it."""

    def __new__(cls, sh, panel, target):
        from . import keying as K

        class Pick(K.Picking):
            def __init__(self):
                self.sh, self.e, self.start = sh, sh.engine, None
                self.item = self.source = 0
                self.canvas = tuple(sh.engine.compositing(panel.place["item"])["canvas"])

            def mouse(self, w, ev):
                Ty = QtCore.QEvent.Type
                if ev.type() == Ty.MouseButtonRelease and self.start is not None:
                    p, k = self.to_canvas(w, ev.position())
                    a, self.start = self.start, None
                    moved = abs(p[0] - a[0]) > 3 * k or abs(p[1] - a[1]) > 3 * k
                    try:
                        got = self.e.correction(target, pick=(a + p) if moved else a)["picked"]
                        n = panel.sections.add_secondary(got["secondary"])
                        panel.solo(("secondary", n))
                        c = [round(v * 255) for v in got["color"]]
                        sh.say(TX.tr("Secondary {n} picks R {red} G {green} B {blue}: soloed, so what it takes shows", n=n, red=c[0], green=c[1], blue=c[2]))
                    except Exception as err:  # noqa: BLE001  (refused: said)
                        sh.say(f"color: {err}")
                    self.end()
                    return True
                return super().mouse(w, ev)
        return Pick()


@action("colour.pick_secondary", "Pick a secondary's color")
def pick_secondary(ctx):
    """The eyedropper on the record monitor: click a color, or drag a box over it, and
    the correction the Color tab shows gets a secondary that picks it (its hue, saturation
    and brightness, softly, read before the correction), soloed so what it takes is seen.
    Again, or Esc, stops it."""
    sh = ctx.shell
    cur = getattr(sh, "key_pick", None)
    if cur is not None:
        cur.end()
        return
    p, t = _target(ctx)
    if p.place is None:
        raise RuntimeError(TX.tr("Park the record monitor on the picture first"))
    p.sections.build("secondaries")
    from . import keying as K
    from . import transforming as T
    sh.key_pick = SecondaryPick(sh, p, t)
    K.changed(sh)
    pic = T.picture(sh)
    if pic is not None:
        pic.setMouseTracking(True)
    sh.say(TX.tr("Click a color on the record monitor, or drag a box over it; Esc stops"))

