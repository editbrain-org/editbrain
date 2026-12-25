"""The source monitor's waveform: its clip's sound tracks, a lane each, drawn by the engine
translucent over the bottom of the picture and scrolling past a playhead fixed at the
middle (SetMonitorWaveform). Shown or hidden with Ctrl+Shift+W; Alt+] closer and Alt+[
wider change the time across the picture. And the waveforms' magnify (audio.wave_zoom),
the timeline's and the monitor's both: Alt+= taller, Alt+- shorter, Alt+0 as they are."""

import json

from editbrain import text as TX
from .actions import action

# The times across the picture Alt+] and Alt+[ step through, in seconds.
STEPS = (0.5, 1, 2, 4, 8, 15, 30, 60, 120, 300, 600)


def waveform_of(ctx, role="source"):
    """A monitor's waveform as the engine keeps it: {"on", "seconds", "height"}."""
    want = {"record": 1, "source": 2}[role]
    m = next(m for m in ctx.status().monitors if m.monitor == want)
    return {"on": False, "seconds": 8.0, "height": 0.3, **(json.loads(m.waveform_json) if m.waveform_json else {})}


def band(size, canvas, height):
    """Where the waveform is on a picture widget `size` (w, h) showing a `canvas` (w, h)
    fitted whole and centered, its lanes taking `height` of the picture: (left, top,
    width, height), or None with no picture."""
    (w, h), (cw, ch) = size, canvas
    if min(w, h, cw, ch) <= 0:
        return None
    k = min(w / cw, h / ch)
    pw, ph = cw * k, ch * k
    return ((w - pw) / 2, (h - ph) / 2 + ph * (1 - height), pw, ph * height)


def frame_at(frame, dx, width, seconds, rate, end):
    """The frame `dx` pixels right of the waveform's middle, where `frame` plays: the
    waveform is `width` pixels and `seconds` across, of a clip of `end` frames at `rate`."""
    there = frame + round(dx / max(width, 1) * seconds * rate[0] / rate[1])
    return max(0, min(max(end - 1, 0), there))


@action("monitor.waveform", "Set the source monitor's waveform")
def set_waveform(ctx, on=None, seconds=None, height=None, monitor="source"):
    """The waveform over the source monitor's picture: shown (`on`), the time across the
    picture (`seconds`, 0.5 to 600) and the share of its height the lanes take (`height`,
    0.1 to 0.6). What is not given stays."""
    w = waveform_of(ctx, monitor)
    for k, v in dict(on=on, seconds=seconds, height=height).items():
        if v is not None:
            w[k] = v
    ctx.engine.set_monitor_waveform(monitor, on=bool(w["on"]), seconds=float(w["seconds"]), height=float(w["height"]))
    return w


@action("monitor.toggle_waveform", "Show or hide the waveform")
def toggle_waveform(ctx, monitor="source"):
    """Show the source monitor's clip's sound over the bottom of its picture, or hide it."""
    w = set_waveform(ctx, on=not waveform_of(ctx, monitor)["on"], monitor=monitor)
    ctx.shell.say(TX.tr("Waveform shown") if w["on"] else TX.tr("Waveform hidden"))
    return w


def _step(ctx, closer, monitor):
    now = waveform_of(ctx, monitor)["seconds"]
    pick = [s for s in STEPS if s < now - 1e-9] if closer else [s for s in STEPS if s > now + 1e-9]
    if not pick:
        raise RuntimeError(TX.tr("the waveform is as close as it goes ({seconds} s across)", seconds=f"{now:g}") if closer
                           else TX.tr("the waveform is as wide as it goes ({seconds} s across)", seconds=f"{now:g}"))
    w = set_waveform(ctx, on=True, seconds=float(pick[-1] if closer else pick[0]), monitor=monitor)
    ctx.shell.say(TX.tr("Waveform: {seconds} s across", seconds=f"{w['seconds']:g}"))
    return w


@action("monitor.waveform_closer", "Waveform closer")
def waveform_closer(ctx, monitor="source"):
    """Less time across the source monitor's waveform, to see its detail (showing it)."""
    return _step(ctx, True, monitor)


@action("monitor.waveform_wider", "Waveform wider")
def waveform_wider(ctx, monitor="source"):
    """More time across the source monitor's waveform (showing it)."""
    return _step(ctx, False, monitor)



# Waveform magnify: every waveform drawn (the timeline's sound tracks and the source
# monitor's lanes) taller, to see quiet sound; how it looks only, never how it sounds.
ZOOM = "audio.wave_zoom"
ZOOMS = (1, 1.5, 2, 3, 4, 6, 8, 12, 16)
# Magnify one track or one clip in a sequence: Alt+= in the
# timeline acts on the selected sound tracks (selectors on), each as its header says: T
# (the drawer showing the track's own keys) everything on the track together, C the clip
# under the playhead on it alone. View values on the sequence, {id: zoom}, kept in the
# project, never an undo step. A clip's own comes first, then its track's, then every
# waveform's.
ITEM_ZOOMS = "timeline.wave_zooms"
TRACK_ZOOMS = "timeline.track_wave_zooms"


def _timeline(ctx):
    """The focused timeline panel showing a sequence, else the first one that does."""
    sh = ctx.shell
    h = sh.widgets.get(sh.focused) if getattr(sh, "focused", None) else None
    ok = lambda x: x is not None and x.panel.get("kind") == "timeline" and getattr(getattr(x, "instance", None), "sequence", None)  # noqa: E731
    if not ok(h):
        h = next((x for x in sh.widgets.values() if ok(x)), None)
    return getattr(h, "instance", None) if h is not None else None


def chosen_sound(ctx):
    """(the timeline, its sequence, [(track, [items])]) for the selected sound tracks of
    the timeline: a T track with all its clips, a C track with the clip under the playhead
    (or none); None with no timeline or no sound track selected."""
    inst = _timeline(ctx)
    if inst is None:
        return None
    sound = [t for t in inst.tracks if t.get("kind") == "Audio" and not t.get("clip_view")]
    on = [t for t in sound if t["id"] not in inst.tracks_off]
    if not on:
        return None
    at = inst.playhead_flicks()
    got = []
    for t in on:
        if _by_track(inst, t):
            got.append((t, list(t.get("items", []))))
        else:
            got.append((t, [i for i in t.get("items", []) if i["start"] <= at < i["start"] + i["dur"]][:1]))
    return inst, inst.sequence, got


def _zooms(ctx, seq, key):
    return dict(ctx.engine.view(seq).get(seq, {}).get(key) or {})


def _put(ctx, seq, key, zooms):
    if zooms:
        ctx.engine.set_view(seq, key, zooms)
    else:
        ctx.engine.set_view(seq, key, remove=True)


def _by_track(inst, track):
    """Whether the track's header says T: its drawer shows the track's own keys."""
    from . import keyframes as KF
    try:
        return KF.track_keys(track, inst.drawer_view())
    except Exception:  # noqa: BLE001
        return False


def _next(now, up):
    pick = [z for z in ZOOMS if z > now + 1e-9] if up else [z for z in ZOOMS if z < now - 1e-9]
    return (pick[0] if up else pick[-1]) if pick else None


def _chosen_step(ctx, got, up=None, whole=False):
    """Alt+= / Alt+- (up True or False) or Alt+0 (up None) on the chosen clips' tracks:
    a track showing T all its clips together, one showing C the clip under the playhead.
    `whole`: every track given as a whole, whatever its header shows (a track's own
    right-click)."""
    inst, seq, tracks = got
    every = zoom_of(ctx)
    items, by_track = _zooms(ctx, seq, ITEM_ZOOMS), _zooms(ctx, seq, TRACK_ZOOMS)
    said = []
    for t, its in tracks:
        tid = str(t["id"])
        base = float(by_track.get(tid, every))
        if whole or _by_track(inst, t):
            z = 1.0 if up is None else _next(base, up)
            if z is None:
                continue
            by_track[tid] = z
            for it in t.get("items", []):  # the whole track moves together
                items.pop(str(it["id"]), None)
            said.append(TX.tr("{track}: every clip {zoom}×", track=t.get("name", TX.tr("the track")), zoom=f"{z:g}"))
        else:
            moved = None
            for it in its:
                now = float(items.get(str(it["id"]), base))
                z = 1.0 if up is None else _next(now, up)
                if z is not None:
                    items[str(it["id"])] = z
                    moved = z
            if moved is not None:
                said.append(TX.tr("{track}: the clip at the playhead {zoom}×", track=t.get("name", TX.tr("the track")), zoom=f"{moved:g}"))
    if not said:
        if not any(its for t, its in tracks if not _by_track(inst, t)) and not any(_by_track(inst, t) for t, _ in tracks):
            raise RuntimeError(TX.tr("no clip under the playhead on the selected sound tracks"))
        if len(tracks) > 1:
            raise RuntimeError(TX.tr("those waveforms are as tall as they go") if up else TX.tr("those waveforms are as short as they go"))
        raise RuntimeError(TX.tr("that waveform is as tall as they go") if up else TX.tr("that waveform is as short as they go"))
    tz = {k: v for k, v in by_track.items() if v != every}
    track_of = {str(it["id"]): str(t["id"]) for t in inst.tracks for it in t.get("items", [])}
    iz = {k: v for k, v in items.items() if v != float(tz.get(track_of.get(k, ""), every))}
    _put(ctx, seq, TRACK_ZOOMS, tz)
    _put(ctx, seq, ITEM_ZOOMS, iz)
    ctx.shell.say(TX.tr("Waveform: {changes}", changes="; ".join(said)))
    return said


def zoom_of(ctx):
    """The waveforms' magnify, 1 to 16 (1: as loud as they are)."""
    try:
        z = float(ctx.engine.preferences(ZOOM).get(ZOOM) or 1)
    except Exception:  # noqa: BLE001  (no engine)
        return 1.0
    return z if 1 <= z <= 16 else 1.0


@action("audio.wave_zoom", "Set the waveforms' magnify")
def set_wave_zoom(ctx, zoom=1):
    """Draw every waveform `zoom` times taller (1 to 16): the timeline's and the source
    monitor's. 1 is as loud as they are."""
    z = float(zoom)
    if not 1 <= z <= 16:
        raise RuntimeError(TX.tr("the waveforms' magnify is 1 to 16, not {zoom}", zoom=zoom))
    if z == 1:
        ctx.engine.set_preference(ZOOM, remove=True)
    else:
        ctx.engine.set_preference(ZOOM, z)
    ctx.shell.say(TX.tr("Waveforms as loud as they are") if z == 1 else TX.tr("Waveforms {zoom}× taller", zoom=f"{z:g}"))
    return z


def _one_track(ctx, track):
    """The timeline showing sound track `track` (an id), as chosen_sound gives the chosen ones."""
    for h in getattr(ctx.shell, "widgets", {}).values():
        inst = h.instance
        if h.panel.get("kind") != "timeline" or inst is None:
            continue
        t = next((t for t in getattr(inst, "tracks", []) if t["id"] == track and t["kind"] == "Audio"), None)
        if t is not None:
            return inst, inst.sequence, [(t, list(t.get("items", [])))]
    raise RuntimeError(TX.tr("no sound track of that id in an open timeline"))


def _zoom_step(ctx, up, track=0):
    if track:
        return _chosen_step(ctx, _one_track(ctx, track), up, whole=True)
    got = chosen_sound(ctx)
    if got is not None:
        return _chosen_step(ctx, got, up)
    now = zoom_of(ctx)
    z = _next(now, up)
    if z is None:
        raise RuntimeError(TX.tr("the waveforms are as tall as they go ({zoom}×)", zoom=f"{now:g}") if up else TX.tr("the waveforms are as short as they go ({zoom}×)", zoom=f"{now:g}"))
    return set_wave_zoom(ctx, z)


@action("audio.wave_taller", "Waveforms taller")
def wave_taller(ctx, track=0):
    """Magnify waveforms a step, to see quiet sound (how it looks only): in a timeline,
    on each selected sound track everything if its header shows T, the clip under the
    playhead if C; with no timeline or no sound track selected, every waveform. `track`
    (an id): that sound track's, all of it (its header's right-click)."""
    return _zoom_step(ctx, True, track)


@action("audio.wave_shorter", "Waveforms shorter")
def wave_shorter(ctx, track=0):
    """Magnify waveforms a step less: as Alt+= chooses which (T a track, C the clip at the
    playhead); `track`: that sound track's."""
    return _zoom_step(ctx, False, track)


@action("audio.wave_actual", "Waveforms as loud as they are")
def wave_actual(ctx, track=0):
    """Waveforms back to their true height: in a timeline, the selected sound tracks (T)
    or the clip under the playhead on them (C); else every waveform, each track's and
    clip's own forgotten too. `track`: that sound track's."""
    if track:
        return _chosen_step(ctx, _one_track(ctx, track), None, whole=True)
    got = chosen_sound(ctx)
    if got is not None:
        return _chosen_step(ctx, got, None)
    for st in getattr(ctx.shell, "monitor_states", {}).values():
        seq = getattr(st, "sequence", None)
        if seq:
            for key in (ITEM_ZOOMS, TRACK_ZOOMS):
                if _zooms(ctx, seq, key):
                    _put(ctx, seq, key, {})
    return set_wave_zoom(ctx, 1)
