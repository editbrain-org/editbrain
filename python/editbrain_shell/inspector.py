"""The Inspector: what is set on the chosen picture items, their Transform and how they
land on what is below (kinds/inspector.py), a tab beside Color.

It shows every picture item chosen in the timeline, else the top picture under the
record monitor's playhead on the selected tracks (as the Color panel finds it). A
setting the items differ on is shown blank; setting it gives them all that value
(SetCompositing, GetCompositing)."""

from editbrain import text as TX

from . import correction as C
from .actions import action

PANEL = "inspector"
# The engine's blend modes (media::composite::BlendMode), as the menu shows them.
BLENDS = [
    ("normal", TX.tr_later("Normal")), ("dissolve", TX.tr_later("Dissolve")), None,
    ("darken", TX.tr_later("Darken")), ("multiply", TX.tr_later("Multiply")), ("colour_burn", TX.tr_later("Color Burn")), ("linear_burn", TX.tr_later("Linear Burn")), ("darker_colour", TX.tr_later("Darker Color")), None,
    ("lighten", TX.tr_later("Lighten")), ("screen", TX.tr_later("Screen")), ("colour_dodge", TX.tr_later("Color Dodge")), ("add", TX.tr_later("Add (Linear Dodge)")), ("lighter_colour", TX.tr_later("Lighter Color")), None,
    ("overlay", TX.tr_later("Overlay")), ("soft_light", TX.tr_later("Soft Light")), ("hard_light", TX.tr_later("Hard Light")), ("vivid_light", TX.tr_later("Vivid Light")), ("linear_light", TX.tr_later("Linear Light")), ("pin_light", TX.tr_later("Pin Light")), ("hard_mix", TX.tr_later("Hard Mix")), None,
    ("difference", TX.tr_later("Difference")), ("exclusion", TX.tr_later("Exclusion")), ("subtract", TX.tr_later("Subtract")), ("divide", TX.tr_later("Divide")), None,
    ("hue", TX.tr_later("Hue")), ("saturation", TX.tr_later("Saturation")), ("colour", TX.tr_later("Color")), ("luminosity", TX.tr_later("Luminosity")),
]
ALPHAS = [("use", TX.tr_later("Use it")), ("ignore", TX.tr_later("Ignore it")), ("invert", TX.tr_later("Invert it"))]
PLACES = [("outside", TX.tr_later("Outside")), ("centre", TX.tr_later("Center")), ("inside", TX.tr_later("Inside"))]
DEFAULTS = {"position": [0.0, 0.0], "scale": [1.0, 1.0], "rotation": 0.0, "anchor": [0.0, 0.0], "flip": [False, False],
            "crop": [0.0, 0.0, 0.0, 0.0], "opacity": 1.0, "blend": "normal", "alpha": "use",
            "corner_radius": 0.0, "border": False, "border_width": 4.0, "border_colour": [1.0, 1.0, 1.0], "border_opacity": 1.0,
            "border_place": "outside", "shadow": False, "shadow_colour": [0.0, 0.0, 0.0], "shadow_opacity": 0.6, "shadow_distance": 10.0,
            "shadow_angle": 45.0, "shadow_softness": 12.0, "effects": [],
            "mask_shape": "none", "mask_centre": [0.5, 0.5], "mask_size": [0.5, 0.5], "mask_feather": 20.0, "mask_invert": False,
            "matte_track": 0, "matte": "alpha"}
TRANSFORM = ("position", "scale", "rotation", "anchor", "flip", "crop")
COMPOSITING = ("opacity", "blend", "alpha")
EFFECTS = ("effects",)
MASK = ("mask_shape", "mask_centre", "mask_size", "mask_feather", "mask_invert")
MASKS = [("none", TX.tr_later("None")), ("rectangle", TX.tr_later("Rectangle")), ("ellipse", TX.tr_later("Ellipse"))]
MATTE = ("matte_track", "matte")
MATTES = [("alpha", TX.tr_later("Alpha")), ("alpha_inverted", TX.tr_later("Alpha inverted")), ("luma", TX.tr_later("Luma")), ("luma_inverted", TX.tr_later("Luma inverted"))]
# Each effect (media::effects), as the Inspector shows it: its title, then each setting:
# (name, title, lowest, highest, the slider's ends, shown times, unit, notch, decimals).
# A blur's direction is a choice.
EFFECT_KINDS = {
    "blur": (TX.tr_later("Blur"), [("radius", TX.tr_later("Radius"), 0, 250, (0, 100), 1, "px", 1.0, 1)]),
    "sharpen": (TX.tr_later("Sharpen"), [("amount", TX.tr_later("Amount"), 0, 5, (0, 300), 100, "%", 1.0, 0), ("radius", TX.tr_later("Radius"), 0.1, 50, (0.1, 10), 1, "px", 0.1, 1)]),
    "vignette": (TX.tr_later("Vignette"), [("amount", TX.tr_later("Amount"), -1, 1, (-100, 100), 100, "%", 1.0, 0), ("size", TX.tr_later("Size"), 0, 1, (0, 100), 100, "%", 1.0, 0),
                              ("feather", TX.tr_later("Feather"), 0, 1, (0, 100), 100, "%", 1.0, 0), ("roundness", TX.tr_later("Roundness"), 0, 1, (0, 100), 100, "%", 1.0, 0)]),
    "mosaic": (TX.tr_later("Mosaic"), [("size", TX.tr_later("Cell size"), 2, 500, (2, 100), 1, "px", 1.0, 0)]),
    # Brought by a chroma key (the Keyer sets it): the screen's channel held down.
    "despill": (TX.tr_later("Despill"), [("amount", TX.tr_later("Amount"), 0, 1, (0, 100), 100, "%", 1.0, 0), ("channel", TX.tr_later("Screen channel (R, G, B)"), 0, 2, (0, 2), 1, "", 1.0, 0),
                            ("method", TX.tr_later("Clamp (0 average)"), 0, 1, (0, 1), 1, "", 1.0, 0)]),
}
DIRECTIONS = [("both", TX.tr_later("Both ways")), ("horizontal", TX.tr_later("Across")), ("vertical", TX.tr_later("Down"))]
EFFECT_DEFAULTS = {"blur": {"radius": 10.0, "direction": "both"}, "sharpen": {"amount": 1.0, "radius": 1.5},
                   "vignette": {"amount": -0.5, "size": 0.5, "feather": 0.5, "roundness": 0.0}, "mosaic": {"size": 24.0},
                   "despill": {"channel": 1.0, "amount": 1.0, "method": 0.0}}
FRAME = ("corner_radius", "border", "border_width", "border_colour", "border_opacity", "border_place",
         "shadow", "shadow_colour", "shadow_opacity", "shadow_distance", "shadow_angle", "shadow_softness")


def source_clip(shell):
    """The clip whose own Transform the Inspector shows: the one loaded in the source
    monitor while that is the active monitor. {"id", "name"}, or None."""
    from . import buttons as B
    m = shell.monitor_states["source"]
    if B.STATES.active != "source" or not m.target or m.sequence:
        return None
    try:
        ob = shell.engine.objects(ids=[m.target])
    except Exception:  # noqa: BLE001  (gone)
        return None
    return {"id": m.target, "name": ob[0]["props"].get("editbrain.name", "the clip")} if ob else None


def chosen(shell):
    """What the Inspector shows: {"items": [ids], "names": [...], "track_name", "sequence"},
    or None. The source monitor's clip while that monitor is the active one ("clip":
    true, its own Transform); else every picture item chosen in the timeline, else the
    one under the playhead."""
    clip = source_clip(shell)
    if clip is not None:
        return {"items": [clip["id"]], "names": [clip["name"]], "track_name": "", "sequence": 0, "clip": True}
    tl = C.timeline_panel(shell)
    seq = shell.monitor_states["record"].sequence
    if tl is not None and tl.sequence == seq and tl.selected:
        video = [t for t in tl.tracks if t["kind"] == "Video"]
        picked = [(t, it) for t in video for it in t["items"] if it["id"] in tl.selected]
        if picked:
            labels = sorted({t["label"] for t, _ in picked})
            return {"items": [it["id"] for _, it in picked], "names": [item_name(shell, it) for _, it in picked],
                    "track_name": ", ".join(labels), "sequence": seq}
    p = C.place(shell)
    if p is None:
        return None
    return {"items": [p["item"]], "names": [p["name"]], "track_name": p["track_name"], "sequence": p["sequence"]}


def item_name(shell, it):
    src = it.get("source")
    if isinstance(src, dict) and "Clip" in src:
        ob = shell.engine.objects(ids=[src["Clip"]["clip"]])
        if ob:
            return ob[0]["props"].get("editbrain.name", TX.tr("the item"))
    return TX.tr("the item")


def common(infos):
    """Each setting the items share, None where they differ: {name: value or None}."""
    out = {}
    for k in DEFAULTS:
        vals = [i["compositing"].get(k, DEFAULTS[k]) for i in infos]  # (a clip's own has only its Transform)
        out[k] = vals[0] if all(v == vals[0] for v in vals) else None
    return out


def panel(shell):
    h = shell.widgets.get(PANEL)
    return h.instance if h is not None else None


SHOW_ON_EFFECT = "inspector.show_on_effect"  # adding an effect brings the Inspector forward


def show_panel(ctx):
    """The Inspector tab, beside Color (or the bins; opened there if the layout has none)."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        near = next((p for p in (C.PANEL, "bins") if p in sh.widgets), None)
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Inspector")}, next_to=near)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.bring_forward(h)
    return h.instance if h is not None else None


def _shown(ctx):
    p = panel(ctx.shell) or show_panel(ctx)
    if p is None:
        h = ctx.shell.widgets.get(PANEL)
        err = getattr(h, "error", None)
        if err:
            raise RuntimeError(TX.tr("the Inspector didn't open: {why}", why=" | ".join(err[1].strip().splitlines()[-4:])))
        raise RuntimeError(TX.tr("the Inspector didn't open"))
    p.refresh()
    return p


def _items(ctx):
    p = _shown(ctx)
    if not p.items():
        raise RuntimeError(p.clip_note or TX.tr("Nothing to change: choose a picture item in the timeline, or park the record monitor on one"))
    return p, p.items()


@action("inspector.window", "Inspector tab")
def inspector_window(ctx):
    """Show the Inspector tab: the Transform, opacity and blend mode of the picture items
    chosen in the timeline, or of the one under the record monitor's playhead."""
    show_panel(ctx)
    _shown(ctx)


@action("inspector.reset_transform", "Reset the Transform")
def reset_transform(ctx):
    """Put the Inspector's items back where they are placed: position, scale, rotation,
    anchor, flip and crop to their defaults, keeping opacity and blend (one undo step)."""
    p, items = _items(ctx)
    ctx.engine.set_compositing(items, {k: DEFAULTS[k] for k in TRANSFORM}, label=TX.tr("Reset Transform"))
    p.refresh()


@action("inspector.reset_frame", "Reset the border and shadow")
def reset_frame(ctx):
    """Square corners, no border and no shadow for the Inspector's items, their settings
    back to the defaults (one undo step)."""
    p, items = _items(ctx)
    ctx.engine.set_compositing(items, {k: DEFAULTS[k] for k in FRAME}, label=TX.tr("Reset border and shadow"))
    p.refresh()


@action("inspector.reset_compositing", "Reset opacity and blend")
def reset_compositing(ctx):
    """Full opacity, the Normal blend mode and the alpha used, for the Inspector's items
    (one undo step)."""
    p, items = _items(ctx)
    ctx.engine.set_compositing(items, {k: DEFAULTS[k] for k in COMPOSITING}, label=TX.tr("Reset opacity and blend"))
    p.refresh()


def _flip(ctx, axis, label):
    p, items = _items(ctx)
    ctx.engine.set_compositing(items, flip=("horizontal", "vertical")[axis], label=label)
    p.refresh()


@action("inspector.lock_scale", "Lock scale X and Y together")
def lock_scale(ctx, on=None):
    """Lock the Inspector's Scale X and Y together (the chain link), so either sets
    both, or unlock them; on=None turns it over. Locking items whose height differs
    gives them their width's (one undo step)."""
    p = _shown(ctx)
    p.set_locked(not p.locked() if on is None else bool(on))


@action("inspector.flip_horizontal", "Flip horizontally")
def flip_horizontal(ctx):
    """Mirror the Inspector's items left to right, or back (one undo step)."""
    _flip(ctx, 0, TX.tr("Flip horizontally"))


@action("inspector.flip_vertical", "Flip vertically")
def flip_vertical(ctx):
    """Turn the Inspector's items upside down, or back (one undo step)."""
    _flip(ctx, 1, TX.tr("Flip vertically"))


@action("inspector.linear_blend", "Blend in linear light")
def linear_blend(ctx):
    """Blend the sequence's layers in linear light, or back on gamma-encoded values (the
    default): a setting of the sequence."""
    seq = ctx.shell.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("No sequence in the record monitor"))
    on = not ctx.engine.compositing(seq)["linear"]
    ctx.engine.set_compositing(seq, {"linear": on}, label=TX.tr("Blend in linear light") if on else TX.tr("Blend on gamma-encoded values"))
    p = panel(ctx.shell)
    if p is not None:
        p.refresh()


def _add_effect(ctx, kind):
    p, items = _items(ctx)
    title = EFFECT_KINDS[kind][0]
    ctx.engine.set_compositing(items, add_effect=kind, label=TX.tr("Add {effect}", effect=TX.tr(title).lower()))
    p.open_section("effects")  # the effect just put on, in sight
    p.refresh()
    if ctx.engine.preferences(SHOW_ON_EFFECT).get(SHOW_ON_EFFECT, True):
        show_panel(ctx)  # the Inspector's tab brought forward, to set the effect


@action("inspector.add_blur", "Add a blur")
def add_blur(ctx):
    """Add a Gaussian blur to the end of the Inspector's items' effects (10 pixels at
    first; one undo step)."""
    _add_effect(ctx, "blur")


@action("inspector.add_sharpen", "Add sharpening")
def add_sharpen(ctx):
    """Add an unsharp mask to the end of the Inspector's items' effects (one undo step)."""
    _add_effect(ctx, "sharpen")


@action("inspector.add_vignette", "Add a vignette")
def add_vignette(ctx):
    """Add a vignette, darkening the picture's edges, to the end of the Inspector's
    items' effects (one undo step)."""
    _add_effect(ctx, "vignette")


@action("inspector.add_mosaic", "Add a mosaic")
def add_mosaic(ctx):
    """Add a mosaic, square cells of one color, to the end of the Inspector's items'
    effects (one undo step)."""
    _add_effect(ctx, "mosaic")


@action("inspector.remove_effects", "Remove all effects")
def remove_effects(ctx):
    """Take every effect off the Inspector's items (one undo step)."""
    p, items = _items(ctx)
    ctx.engine.set_compositing(items, {"effects": []}, label=TX.tr("Remove effects"))
    p.refresh()


@action("inspector.reset_mask", "Remove the mask")
def reset_mask(ctx):
    """Take the whole mask off the Inspector's items: every source of the stack, and the
    one mask an item had before (one undo step)."""
    p, items = _items(ctx)
    from . import masking as MS
    MS.done(ctx)
    ctx.engine.set_compositing(items, no_mask=True, label=TX.tr("Remove mask"))
    p.refresh()


def _one(ctx):
    p, items = _items(ctx)
    if len(items) != 1:
        raise RuntimeError(TX.tr("Choose one picture item to change its mask"))
    return p, items[0]


def _added(ctx, p, item, sid):
    """A new source chosen in the Inspector and shown on the record monitor."""
    from . import masking as MS
    p.open_section("mask")
    ms = getattr(p, "mask_stack", None)
    if ms is not None:
        ms.chosen = sid
    p.refresh()
    if sid:
        MS.show(ctx.shell, item, sid)
    return sid


def _add_shape(kind):
    def run(ctx):
        p, item = _one(ctx)
        sid = ctx.engine.add_matte_source(item, kind=kind, centre=[0.5, 0.5], size=[0.5, 0.5], feather=20, label=TX.tr("Add {kind} mask", kind=kind))
        return _added(ctx, p, item, sid)
    title, run.__doc__ = SHAPES[kind]
    action(f"inspector.add_mask_{kind}", title)(run)


SHAPES = {  # kind: its command's title and help
    "rectangle": (TX.tr_later("Add a rectangle mask"), TX.tr_later(
        "Add a rectangle to the Inspector's item's mask, half its size in the middle, "
        "chosen and shown on the record monitor to move and size there. One undo step.")),
    "ellipse": (TX.tr_later("Add an ellipse mask"), TX.tr_later(
        "Add an ellipse to the Inspector's item's mask, half its size in the middle, "
        "chosen and shown on the record monitor to move and size there. One undo step.")),
}


for _kind in ("rectangle", "ellipse"):
    _add_shape(_kind)


def _draw(kind):
    def run(ctx):
        from . import masking as MS
        p, item = _one(ctx)
        m = MS.show(ctx.shell, item, 0)
        if m is not None:
            m.pen_kind = kind
            m.set_tool("pen")
        ctx.shell.say(TX.tr("Click the {kind}'s points on the record monitor; drag to pull a point's handles; click the first again, or Enter, to close it", kind=kind)
                      if kind == "spline" else TX.tr("Click the polygon's corners on the record monitor; click the first again, or Enter, to close it"))
    title, run.__doc__ = DRAWN[kind]
    action("inspector.draw_mask" if kind == "spline" else "inspector.draw_polygon", title)(run)


DRAWN = {  # kind: its command's title and help
    "spline": (TX.tr_later("Draw a spline mask"), TX.tr_later(
        "Draw a spline on the record monitor for the Inspector's item's mask: the pen, a click a point"
        " (dragged, its handles pulled out); the first point clicked again, or Enter, closes it as one undo step; Esc drops it.")),
    "polygon": (TX.tr_later("Draw a polygon mask"), TX.tr_later(
        "Draw a polygon on the record monitor for the Inspector's item's mask: the pen, a click a point"
        "; the first point clicked again, or Enter, closes it as one undo step; Esc drops it.")),
}


for _kind in ("spline", "polygon"):
    _draw(_kind)


@action("inspector.add_mask_track", "Add a track matte to the mask")
def add_mask_track(ctx):
    """Add the picture track just above the Inspector's item's to its mask as a track
    matte, read by its alpha (that track then not shown; change how it is read in the
    stack). One undo step."""
    p, item = _one(ctx)
    info = p.infos[0] if p.infos else ctx.engine.compositing(item)
    seq = (p.what_chosen or {}).get("sequence")
    tracks = sorted((t for t in ctx.engine.timeline(seq)["tracks"] if t["kind"] == "Video"), key=lambda t: int(t["label"][1:] or 0)) if seq else []
    k = next((i for i, t in enumerate(tracks) if t["id"] == info.get("track")), None)
    if k is None or k + 1 >= len(tracks):
        raise RuntimeError(TX.tr("No picture track above this item's to use as its matte"))
    sid = ctx.engine.add_matte_source(item, kind="track", track=tracks[k + 1]["id"], mode="alpha", label=TX.tr("Add track matte"))
    return _added(ctx, p, item, sid)


@action("inspector.add_mask_auto", "Add an automatic mask")
def add_mask_auto(ctx):
    """Add an automatic mask to the Inspector's item's mask and choose the Auto mask tool on
    the record monitor: click the object there for its matte (the model, on this machine),
    then Propagate. One undo step. Off when the production's AI setting is None."""
    from . import masking as MS
    p, item = _one(ctx)
    if ctx.engine.ai_policy().get("level") == "none":
        raise RuntimeError(TX.tr(MS.AI_OFF))
    sid = ctx.engine.add_matte_source(item, kind="auto", label=TX.tr("Add an automatic mask"))
    _added(ctx, p, item, sid)
    m = getattr(ctx.shell, "mask_show", None)
    if m is not None:
        m.set_tool("auto")
    ctx.shell.say(TX.tr("Click the object on the record monitor (Alt-click what isn't it), then Propagate"))
    return sid


def _chosen_auto(ctx):
    p, item = _one(ctx)
    p.open_section("mask")
    ms = getattr(p, "mask_stack", None)
    s = ms.source() if ms is not None else None
    if s is None or s["kind"] != "auto":
        raise RuntimeError(TX.tr("Choose an automatic mask in the Inspector first"))
    return p, item, s


@action("inspector.freeze_mask", "Freeze the automatic mask to a matte")
def freeze_mask(ctx):
    """The Inspector's chosen automatic mask written, as it plays, to a matte file in the
    library's mattes folder, and a rendered matte put in its place: it then plays without the model
    (and under the AI setting None). In the background; one undo step when done."""
    p, item, s = _chosen_auto(ctx)
    r = ctx.engine.freeze_matte_source(item, s["id"])
    ctx.shell.say(TX.trn("Freezing {n} frame of the automatic mask…", "Freezing {n} frames of the automatic mask…", r.get("frames", 0)))
    ms = p.mask_stack
    ms.freezing = True
    ms.owner.follow_timer.start()


@action("inspector.clear_mask_clicks", "Clear the automatic mask's clicks")
def clear_mask_clicks(ctx):
    """The Inspector's chosen automatic mask's clicks taken away (the frames it has made
    stay until it propagates again). One undo step."""
    p, item, s = _chosen_auto(ctx)
    ctx.engine.set_matte_source(item, s["id"], clear_clicks=True, label=TX.tr("Clear the automatic mask's clicks"))
    p.refresh()


@action("inspector.remove_mask_source", "Remove this mask shape")
def remove_mask_source(ctx):
    """Take the Inspector's chosen mask source out of its item's stack (one undo step)."""
    from . import masking as MS
    p, item = _one(ctx)
    ms = getattr(p, "mask_stack", None)
    sid = ms.chosen if ms is not None else 0
    if not sid:
        raise RuntimeError(TX.tr("Choose a mask in the Inspector first"))
    MS.done(ctx)
    ctx.engine.remove_matte_source(item, sid, label=TX.tr("Remove mask shape"))
    if ms is not None:
        ms.chosen = 0
    p.refresh()


@action("inspector.show_matte_track", "Show the matte track too")
def show_matte_track(ctx, on=None):
    """Show the track the Inspector's items take their matte from as well as using it
    as the matte, or only use it (the default); on=None turns it over. A setting of that
    track (one undo step)."""
    p, items = _items(ctx)
    m = p.values.get("matte_track")
    if not m:
        raise RuntimeError(TX.tr("The Inspector's items take no track matte") if m == 0 else TX.tr("The Inspector's items take their mattes from different tracks"))
    if on is None:
        on = not ctx.engine.compositing(m)["matte_shown"]
    ctx.engine.set_compositing(m, {"matte_shown": bool(on)}, label=TX.tr("Show the matte track") if on else TX.tr("Matte track not shown"))
    p.refresh()


@action("inspector.reset_matte", "Remove the track matte")
def reset_matte(ctx):
    """No track matte for the Inspector's items: all of each is kept again (and its matte
    track, if nothing else takes a matte from it, is shown again; one undo step)."""
    p, items = _items(ctx)
    ctx.engine.set_compositing(items, {k: DEFAULTS[k] for k in MATTE}, label=TX.tr("Remove track matte"))
    p.refresh()
