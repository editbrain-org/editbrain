"""Output: rendering the record monitor's sequence through a preset, as actions any key,
menu or script runs. The Output panel (kinds/output.py) sets what to render and runs
output.render; Ctrl+Shift+M renders again as last time without opening it.

Settings, kept in the shell.output preference as last used:
    {"preset": "H.264", "size": "preset" | "sequence" | "half" | [w, h],
     "reframe": "crop" | "fit" | "blur", "offset": -1..1, "range": "auto" | "whole"}
range "auto" is between the marks when both are set, else the whole sequence. Every
render's clip goes into the project's Renders bin, made first if it isn't there."""

import os

from PySide6 import QtWidgets

from editbrain import text as TX
from .actions import action

PANEL = "output"
LAST = "shell.output"  # preference: the settings last rendered with
BIN = TX.tr_later("Renders")
DEFAULTS = {"preset": "H.264", "size": "preset", "reframe": "crop", "offset": 0.0, "range": "auto", "tracks": "all", "captions": "none", "caption_track": ""}
FLICKS = 705600000


def groups(presets):
    """The presets as the panel lists them: [(group, [preset])]."""
    masters = [p for p in presets if p["builtin"] and not p.get("size")]
    uploads = [p for p in presets if p["builtin"] and p.get("size")]
    mine = [p for p in presets if not p["builtin"]]
    return [(TX.tr_later("Masters"), masters), (TX.tr_later("Uploads"), uploads), (TX.tr_later("Mine"), mine)]


def even(n):
    return max(2, int(n) // 2 * 2)


def bitrate(s):
    """Bits a second from "8M", "384k"; None if not given."""
    if not s:
        return None
    s = str(s).strip()
    mult = {"k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}.get(s[-1], 1)
    try:
        return float(s[:-1] if mult != 1 else s) * mult
    except ValueError:
        return None


def clock(s):
    s = int(round(s))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def sequence_info(e, seq):
    """The sequence's name, size (or None), rate, length in frames and marks (frames)."""
    s = e.sequence(seq)
    f = e.sequence_format(seq)
    num, den = f["rate"]
    frame = FLICKS * den // num
    ends = [t.get("end", 0) for t in e.timeline(seq, end=-1)["tracks"]]
    length = -(-max(ends, default=0) // frame)
    mi, mo = e.marks(seq)
    marks = (mi // frame, -(-mo // frame)) if mi is not None and mo is not None else None
    return {"id": seq, "name": s["props"].get("editbrain.name") or s["name"], "size": f["size"], "rate": f["rate"],
            "length": length, "marks": marks}


def plan(seq, preset, settings, name="", folder=""):
    """What a render with these settings makes: {"from", "to" (frames; both 0 for the
    engine's own choice), "frames", "size" ((w, h) or None for the engine's),
    "shown_size" (for saying; None if not known), "reshape" (the frame is another shape
    than the sequence), "path" ("" for the engine's numbered name), "warnings"}."""
    s = {**DEFAULTS, **settings}
    if s["range"] == "whole":
        frm, to = 0, seq["length"]
    else:
        frm, to = 0, 0
    frames = (to - frm) if to else (seq["marks"][1] - seq["marks"][0] if seq["marks"] else seq["length"])
    video = preset.get("video")
    size = shown = None
    if video:
        own = seq["size"]
        want = s["size"]
        if want == "sequence":
            size = shown = own
        elif want == "half":
            size = shown = (even(own[0] / 2), even(own[1] / 2)) if own else None
        elif isinstance(want, (list, tuple)):
            size = shown = (even(want[0]), even(want[1]))
        else:
            shown = tuple(preset["size"]) if preset.get("size") else own
            size = None
    reshape = bool(video and shown and seq["size"] and abs(shown[0] / shown[1] - seq["size"][0] / seq["size"][1]) > 0.01)
    path = ""
    if name.strip():
        n = name.strip()
        if "/" in n or os.sep in n:
            raise RuntimeError(TX.tr("a file name, not a path: {n}", n=repr(n)))
        ext = "." + preset["ext"]
        base = n[: -len(ext)] if n.endswith(ext) else n
        path, k = os.path.join(folder, base + ext), 2
        while os.path.exists(path):
            path, k = os.path.join(folder, f"{base} {k}{ext}"), k + 1
    num, den = seq["rate"]
    seconds = frames * den / num
    warnings = []
    lim = preset.get("limits") or {}
    if lim.get("seconds") and seconds > lim["seconds"]:
        warnings.append(TX.tr("{length} is over {preset}'s {limit} limit", length=clock(seconds), preset=preset['name'], limit=clock(lim['seconds'])))
    if lim.get("bytes"):
        fps = num / den
        v = bitrate(video and (video.get("bitrate_high") if fps > 30 and video.get("bitrate_high") else video.get("bitrate")))
        a = bitrate((preset.get("audio") or {}).get("bitrate"))
        if v and seconds * (v + (a or 0)) / 8 > lim["bytes"]:
            warnings.append(TX.tr("about {size} GB, over {preset}'s {limit} GB limit", size=f"{seconds * (v + (a or 0)) / 8 / 2**30:.1f}", preset=preset['name'], limit=f"{lim['bytes'] / 2**30:.1f}")
                            if lim["bytes"] >= 2**30 else
                            TX.tr("about {size} MB, over {preset}'s {limit} MB limit", size=f"{seconds * (v + (a or 0)) / 8 / 2**20:.0f}", preset=preset['name'], limit=f"{lim['bytes'] / 2**20:.0f}"))
    return {"from": frm, "to": to, "frames": frames, "size": size, "shown_size": shown, "reshape": reshape, "path": path, "warnings": warnings}


def last(e):
    return {**DEFAULTS, **(e.preferences(LAST).get(LAST) or {})}


def show(ctx):
    """The Output panel: a tab beside the Bins panel, opened there if the layout has none."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Output")}, next_to="bins" if "bins" in sh.widgets else None)
    sh.show_panel(PANEL)
    h = sh.widgets.get(PANEL)
    if h is not None and h.instance is not None:
        h.instance.focus()
    return h


@action("output.window", "Output…")
def window(ctx):
    """Open the Output panel, beside the bins: choose a preset and render the record
    monitor's sequence."""
    show(ctx)


@action("output.render", "Render")
def render(ctx, preset=None, size=None, reframe=None, offset=None, range=None, name="", sequence=None, tracks=None, captions=None, caption_track=None):
    """Render the record monitor's sequence (or `sequence`) through `preset`, in the
    engine's queue; its clip goes into the Renders bin when done. A setting not given
    is as last time: size "preset", "sequence", "half" or [w, h]; reframe "crop",
    "fit" or "blur" with offset -1 to 1 for crop; range "auto" (between the marks if
    both are set, else the whole) or "whole"; tracks "all" (every track, as cut) or "as_heard" (leaving out the muted
    tracks and those a solo leaves out, as playback does); name a file name in the
    output folder (else "<sequence> <preset>", numbered); captions "none" (caption tracks
    left out), "burn" (caption_track, "C1", drawn onto the picture) or "beside" (written
    beside the file as SCC). Returns the job's id."""
    e = ctx.engine
    seq = sequence or ctx.monitor("record").sequence
    if not seq:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    given = {k: v for k, v in dict(preset=preset, size=size, reframe=reframe, offset=offset, range=range, tracks=tracks, captions=captions,
                                    caption_track=caption_track).items() if v is not None}
    s = {**last(e), **given}
    presets = {p["name"]: p for p in e.render_presets()}
    p = presets.get(s["preset"])
    if p is None:
        raise RuntimeError(TX.tr("no render preset {preset}", preset=repr(s['preset'])))
    info = sequence_info(e, seq)
    pl = plan(info, p, s, name, ctx.status().output_folder)
    if pl["frames"] <= 0:
        raise RuntimeError(TX.tr("{name} has nothing to render", name=info['name']))
    caps = ""
    if s.get("captions") in ("burn", "beside"):
        tracks_ = [t for t in e.timeline(seq, end=-1)["tracks"] if t["kind"] == "Caption"]
        t = next((t for t in tracks_ if t["label"] == s.get("caption_track")), None) or (max(tracks_, key=lambda t: t["number"]) if tracks_ else None)
        if t is None:
            pl["warnings"].append(TX.tr("no caption track to burn in") if s["captions"] == "burn" else TX.tr("no caption track to write beside it"))
        else:
            caps = f"{'burn' if s['captions'] == 'burn' else 'embed'}:{t['id']}"
    from editbrain_shell import dialogue_hooks

    def ask(choice=""):
        return e.render(seq, p["name"], pl["from"], pl["to"], path=pl["path"], size=pl["size"],
                        reframe=s["reframe"] if pl["reshape"] else "", offset=float(s["offset"]) if pl["reshape"] else 0.0, bin=TX.tr(BIN),
                        as_heard=s.get("tracks") == "as_heard", captions=caps, unagreed_voices=choice)
    job = ask()
    go = dialogue_hooks.go_anyway(ctx, job, "Render")  # not text: which button; synthetic speech in voices not agreed to: asked about first
    if go is False:
        return None
    if go:
        job = ask("go")
    e.set_preference(LAST, s)
    ctx.shell.say(TX.tr("Rendering {name} through {preset}", name=info['name'], preset=p['name']) + "".join(f"; {w}" for w in pl["warnings"]))
    return job


@action("output.render_again", "Render again as last time")
def render_again(ctx):
    """Render the record monitor's sequence with the preset and settings last rendered
    with, without opening the Output panel."""
    if not ctx.engine.preferences(LAST).get(LAST):
        show(ctx)
        raise RuntimeError(TX.tr("nothing rendered yet: choose a preset and Render"))
    return render(ctx)


@action("output.save_preset", "Save as my preset…")
def save_preset(ctx, name=None, preset=None, size=None):
    """A preset of one's own: a copy of `preset` (else the one last chosen) under
    `name`, with `size` ([w, h]) if given. Given no name, it asks."""
    e = ctx.engine
    s = last(e)
    base = {p["name"]: p for p in e.render_presets()}.get(preset or s["preset"])
    if base is None:
        raise RuntimeError(TX.tr("no render preset {name}", name=repr(preset or s['preset'])))
    if name is None:
        name, ok = QtWidgets.QInputDialog.getText(ctx.shell.windows[0], TX.tr("Save as my preset"), TX.tr("Name:"), text=f"{base['name']} mine")
        if not ok:
            return None
    name = name.strip()
    if not name:
        raise RuntimeError(TX.tr("a preset needs a name"))
    json_ = {k: v for k, v in base.items() if k != "builtin"}
    if size:
        json_["size"] = [even(size[0]), even(size[1])]
    e.set_render_preset(name, json_)
    ctx.shell.say(TX.tr("Saved {name}", name=name))
    return name


@action("output.delete_preset", "Delete my preset…")
def delete_preset(ctx, name=None, ask=True):
    """Take away a preset of one's own (the built-in ones stay): `name`, else the one
    last chosen. Asks first unless ask is false."""
    e = ctx.engine
    name = name or last(e)["preset"]
    p = {p["name"]: p for p in e.render_presets()}.get(name)
    if p is None:
        raise RuntimeError(TX.tr("no render preset {name}", name=repr(name)))
    if p["builtin"]:
        raise RuntimeError(TX.tr("{name} is built in: it can't be deleted", name=name))
    if ask and ctx.shell.ask(f"Delete your preset {name}?", {"delete": "Delete"}) != "delete":
        return False
    e.set_render_preset(name, remove=True)
    ctx.shell.say(TX.tr("Deleted {name}", name=name))
    return True
