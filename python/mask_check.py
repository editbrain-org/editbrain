"""Masking (docs/compositing-audio-spec.md, step 5): drawn shapes (splines and polygons) in
an item's matte stack, and drawing them as a session.

    .venv/bin/python python/mask_check.py --dir /tmp/mask

The shell check's sequence (the camera file, two pieces on V1), in the record monitor:
- A spline of 12 points (one with a wide feather of its own, inner and outer feathers
  apart) and a turned polygon star land as the reference says (media::matte::Outline:
  flattened to 0.25 px, non-zero winding, each piece's feather): within 1/255 away from
  the edge, 4/255 on it (the spec's bounds).
- Drawing through the session: BeginMaskEdit for a new spline, four add_point clicks on
  the monitor's canvas, a handle pulled out, CommitMaskEdit: the points where the pointer
  put them, the matte as a SetMatteStack of the same shape gives, one undo step. While
  drawing the monitor plays the shape so far (a preview; Cancel leaves nothing).
- A point clicked onto an edge goes into it without changing the shape; move_point,
  drag_edge, move_whole, rotate, scale, set_feather, toggle_smooth and remove_point do
  what they say.
- Keyframes: auto_key sessions at two frames key the shape's center there and its points;
  between, the matte is the reference's at the curve's values; without auto_key a move
  shifts the whole curve; a point added to a keyed shape is added to every key.
- Following a tracker's point track: the spline where it was drawn at its frame, moved
  with the point after; a point dragged on the moved shape moves as far in the shape.
- A correction kept to a window (inside one of the item's shapes, other controls outside
  it): gain inside an ellipse, black and white outside, mixed over its feather, the
  picture not cut by the window.
- Refused: a second session while one is open, a shape of two points committed, handles
  on a polygon.
"""

import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

FLICKS = 705600000
KEYS = "editbrain.keys"
TOLERANCE = 0.25  # media::matte::OUTLINE_TOLERANCE
MAX_PIECES = 64


def widened(i, o):
    i, o = max(i, 0.0), max(o, 0.0)
    short = max(1.0 - (i + o), 0.0) / 2
    return i + short, o + short


def place(s, v, w, h):
    """media::matte::MatteSource::place: shares from the center to pixels."""
    wx, wy = v[0] * s["size"][0] * w, v[1] * s["size"][1] * h
    a = math.radians(s.get("rotation", 0.0))
    sn, cs = math.sin(a), math.cos(a)
    return s["centre"][0] * w + cs * wx - sn * wy, s["centre"][1] * h + sn * wx + cs * wy


def outline(s, w, h):
    """media::matte::outline_of: the shape flattened, each corner's inner and outer feather."""
    pts = s["points"]
    n = len(pts)
    poly = s["kind"] == "polygon"
    fi, fo = s.get("feather_inner", 10.0), s.get("feather_outer", 10.0)
    out, feathers = [], []
    for k in range(n):
        a, b = pts[k], pts[(k + 1) % n]
        p0, p3 = place(s, a["at"], w, h), place(s, b["at"], w, h)
        if poly:
            p1, p2 = p0, p3
        else:
            ao, bi = a.get("out", [0, 0]), b.get("in", [0, 0])
            p1 = place(s, [a["at"][0] + ao[0], a["at"][1] + ao[1]], w, h)
            p2 = place(s, [b["at"][0] + bi[0], b["at"][1] + bi[1]], w, h)
        bend = lambda u, v, x: math.hypot(u[0] - 2 * v[0] + x[0], u[1] - 2 * v[1] + x[1])  # noqa: E731
        m = 6 * max(bend(p0, p1, p2), bend(p1, p2, p3))
        pieces = min(max(math.ceil(math.sqrt(m / (8 * TOLERANCE))), 1), MAX_PIECES)
        fa, fb = a.get("feather", 0.0), b.get("feather", 0.0)
        for j in range(pieces):
            t = j / pieces
            u = 1 - t
            c = (u ** 3, 3 * u * u * t, 3 * u * t * t, t ** 3)
            out.append((sum(ci * p[0] for ci, p in zip(c, (p0, p1, p2, p3))), sum(ci * p[1] for ci, p in zip(c, (p0, p1, p2, p3)))))
            f = fa + (fb - fa) * t
            feathers.append(widened(fi + f / 2, fo + f / 2))
    return np.array(out), np.array(feathers)


def drawn_value(s, w, h):
    """media::matte::Outline::value at every pixel center."""
    pts, fe = outline(s, w, h)
    py, px = np.mgrid[0:h, 0:w].astype(np.float64)
    px, py = px + 0.5, py + 0.5
    n = len(pts)
    winding = np.zeros((h, w), np.int32)
    out_cov = np.zeros((h, w))
    in_gap = np.zeros((h, w))
    for k in range(n):
        a, b = pts[k], pts[(k + 1) % n]
        cross = (b[0] - a[0]) * (py - a[1]) - (px - a[0]) * (b[1] - a[1])
        up = (a[1] <= py) & (b[1] > py) & (cross > 0)
        down = (a[1] > py) & (b[1] <= py) & (cross < 0)
        winding += up.astype(np.int32) - down.astype(np.int32)
        abx, aby = b[0] - a[0], b[1] - a[1]
        l2 = abx * abx + aby * aby
        t = np.clip(((px - a[0]) * abx + (py - a[1]) * aby) / l2, 0, 1) if l2 > 0 else np.zeros_like(px)
        d = np.hypot(px - a[0] - abx * t, py - a[1] - aby * t)
        fa, fb = fe[k], fe[(k + 1) % n]
        i = fa[0] + (fb[0] - fa[0]) * t
        o = fa[1] + (fb[1] - fa[1]) * t
        out_cov = np.maximum(out_cov, np.clip((o - d) / (i + o), 0, 1))
        in_gap = np.maximum(in_gap, 1 - np.clip((o + d) / (i + o), 0, 1))
    v = np.where(winding != 0, 1 - in_gap, out_cov)
    return 1 - v if s.get("invert") else v


def cover(sources, w, h):
    m = np.ones((h, w))
    for s in sources:
        v = drawn_value(s, w, h)
        c = s.get("combine", "intersect")
        to = {"intersect": m * v, "union": m + v - m * v, "subtract": m * (1 - v), "replace": v}[c]
        m = m + (to - m) * min(max(s.get("opacity", 1.0), 0.0), 1.0)
    return np.clip(m, 0, 1)


def within(got, want):
    """The spec's bounds: 1/255 away from the edge (where the reference is all or nothing),
    4/255 on it. Returns (ok, worst away, worst on)."""
    err = np.abs(got - want)
    edge = (want > 1e-6) & (want < 1 - 1e-6)
    # A pixel beside the edge holds the edge's rounding too: away means a pixel clear of it.
    near = edge.copy()
    near[1:, :] |= edge[:-1, :]
    near[:-1, :] |= edge[1:, :]
    near[:, 1:] |= edge[:, :-1]
    near[:, :-1] |= edge[:, 1:]
    away = float(err[~near].max()) if (~near).any() else 0.0
    on = float(err[near].max()) if near.any() else 0.0
    return away <= 1 / 255 and on <= 4 / 255, away * 255, on * 255


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    seq, clip = cut(e, a.dir)
    tl = e.timeline(seq)
    v1 = next(t for t in tl["tracks"] if t["name"] == "V1")
    item = v1["items"][0]["id"]
    start, source_in = v1["items"][0]["start"], v1["items"][0]["source_in"]
    rate = tl.get("rate")
    num, den = (rate["num"], rate["den"]) if isinstance(rate, dict) else tuple(rate) if isinstance(rate, list) else (24000, 1001)
    F = FLICKS * den // num
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()

    def settle(n=20):
        e.seek_frame(n + 1)  # away, seen shown, then back: n already shown passed at once, read off n + 1 on its way
        t_away = time.time()
        while time.time() - t_away < 5 and e.status().pacer.shown_frame != n + 1:
            time.sleep(0.01)
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        time.sleep(0.08)
        m = next(m for m in e.status().monitors if m.monitor == 1)
        return m.canvas_width, m.canvas_height

    W, H = settle()

    def matte():
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=item), np.float32).reshape(H, W, 4)[..., 0].astype(np.float64)

    def stack():
        return e.matte(item)["sources"]

    def item_keys():
        t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1["id"])
        it = next(i for i in t["items"] if i["id"] == item)
        return (it.get("props") or {}).get(KEYS) or {}

    print("== drawn shapes")
    pt = lambda x, y, hx=0.0, hy=0.0, f=0.0: {"at": [x, y], "in": [-hx, -hy], "out": [hx, hy], "feather": f, "smooth": True}  # noqa: E731
    blob = []
    for k in range(12):
        ang = k * math.tau / 12
        r = 0.28 + 0.06 * math.sin(3 * ang)
        tx, ty = -math.sin(ang) * 0.07, math.cos(ang) * 0.07
        blob.append(pt(r * math.cos(ang), r * math.sin(ang), tx, ty, 24.0 if k == 4 else 0.0))
    spline = {"kind": "spline", "centre": [0.45, 0.5], "size": [0.9, 1.2], "points": blob, "feather_inner": 4, "feather_outer": 14}
    star = {"kind": "polygon", "centre": [0.6, 0.45], "size": [0.6, 0.9], "rotation": 15,
            "points": [pt((0.3 if i % 2 == 0 else 0.12) * math.cos(i * math.pi / 5), (0.3 if i % 2 == 0 else 0.12) * math.sin(i * math.pi / 5)) for i in range(10)], "feather": 6}
    for name, st in (("a spline of 12 points", [spline]), ("a turned polygon star", [star]), ("the spline less the star at 70%", [spline, dict(star, combine="subtract", opacity=0.7)])):
        e.set_matte_stack(item, st)
        settle()
        kept = stack()
        ok, away, on = within(matte(), cover(kept, W, H))
        c.expect(ok, f"{name}: as the reference says, {away:.2f}/255 at worst away from the edge (1), {on:.2f}/255 on it (4)")
    got = stack()
    c.expect(len(got[0]["points"]) == 12 and got[0]["points"][4]["feather"] == 24.0 and got[0]["feather_outer"] == 14, "GetMatte gives the points back, their feathers, inner and outer")

    print("== drawing as a session")
    e.set_matte_stack(item, [])
    settle()
    r = e.begin_mask_edit(item, kind="spline")
    clicks = [(0.3 * W, 0.3 * H), (0.7 * W, 0.3 * H), (0.7 * W, 0.7 * H), (0.3 * W, 0.7 * H)]
    for i, (x, y) in enumerate(clicks):
        u = e.update_mask_edit("add_point", x, y, begin=True)
        if i == 1:
            # Held and dragged: its handles pulled out.
            u = e.update_mask_edit("add_point", x + 0.05 * W, y, index=u["index"])
    settle()
    live = matte()
    preview = e.status().preview.open
    done = e.commit_mask_edit()
    src = done["source"]
    pts = src["points"]
    c.expect(len(pts) == 4 and all(abs((src["centre"][0] + p["at"][0] * src["size"][0]) * W - x) < 0.01 and abs((src["centre"][1] + p["at"][1] * src["size"][1]) * H - y) < 0.01 for p, (x, y) in zip(pts, clicks)),
             f"four clicks: four points where the pointer put them ({[p['at'] for p in pts]})")
    c.expect(abs(pts[1]["out"][0] - 0.05 / src["size"][0]) < 1e-4 and abs(pts[1]["in"][0] + 0.05 / src["size"][0]) < 1e-4, f"the second held and dragged: its handles pulled out ({pts[1]['in']}, {pts[1]['out']})")
    settle()
    drawn = matte()
    e.set_matte_stack(item, [dict(src, id=1)])
    settle()
    same = matte()
    c.expect(float(np.abs(drawn - same).max()) < 1e-6, "the shape drawn mattes as SetMatteStack of the same shape does")
    c.expect(preview and float(np.abs(live - drawn).max()) < 1e-6, f"while drawing, the monitor played it (a preview open: {preview})")
    e.undo()
    e.undo()
    c.expect(stack() == [], "one undo step for the whole drawing")
    r = e.begin_mask_edit(item, kind="polygon")
    for x, y in clicks[:3]:
        e.update_mask_edit("add_point", x, y, begin=True)
    e.cancel_mask_edit()
    c.expect(stack() == [] and not e.status().preview.open, "canceled: nothing")

    print("== gestures")
    e.set_matte_stack(item, [dict(spline, id=1)])
    base = stack()[0]
    sid = 1
    settle()
    before = matte()
    # Onto an edge: into it, the shape the same.
    o, _ = outline(base, W, H)
    mid = o[len(o) // 24]
    e.begin_mask_edit(item, sid)
    u = e.update_mask_edit("add_point", float(mid[0]), float(mid[1]), begin=True)
    e.commit_mask_edit()
    settle()
    after = matte()
    s1 = stack()[0]
    c.expect(len(s1["points"]) == 13 and u["index"] == 1 and float(np.abs(after - before).max()) < 4 / 255, f"a point clicked onto an edge goes into it, the shape unchanged ({len(s1['points'])} points, at {u['index']}, {float(np.abs(after - before).max()) * 255:.2f}/255)")
    e.undo()

    def session(gesture, frm, to, index=-1, which="", auto_key=False):
        e.begin_mask_edit(item, sid, auto_key=auto_key)
        e.update_mask_edit(gesture, *frm, index=index, which=which, begin=True)
        r = e.update_mask_edit(gesture, *to, index=index, which=which)
        e.commit_mask_edit()
        return r["source"]

    cx, cy = base["centre"][0] * W, base["centre"][1] * H
    s = session("move_whole", (cx, cy), (cx + 96, cy - 54))
    c.expect(abs(s["centre"][0] - (base["centre"][0] + 96 / W)) < 1e-5 and abs(s["centre"][1] - (base["centre"][1] - 54 / H)) < 1e-5, f"move_whole: the center moved 96, -54 pixels ({s['centre']})")
    e.undo()
    s = session("rotate", (cx + 100, cy), (cx, cy + 100))
    c.expect(abs(s["rotation"] - 90) < 1e-3, f"rotate: a quarter turn clockwise ({s['rotation']})")
    e.undo()
    s = session("scale", (cx + 100, cy), (cx + 150, cy))
    c.expect(abs(s["size"][0] - base["size"][0] * 1.5) < 1e-4, f"scale: half as big again ({s['size']})")
    e.undo()
    p0 = place(base, base["points"][0]["at"], W, H)
    s = session("move_point", p0, (p0[0] + 20, p0[1]), index=0)
    c.expect(abs((s["points"][0]["at"][0] - base["points"][0]["at"][0]) * base["size"][0] * W - 20) < 0.01, "move_point: the point moved 20 pixels")
    e.undo()
    s = session("drag_edge", p0, (p0[0], p0[1] + 10), index=0)
    moved = [round((s["points"][i]["at"][1] - base["points"][i]["at"][1]) * base["size"][1] * H, 3) for i in (0, 1, 2)]
    c.expect(moved[0] == 10 and moved[1] == 10 and moved[2] == 0, f"drag_edge: the edge's two points moved, no other ({moved})")
    e.undo()
    s = session("move_handle", p0, (p0[0], p0[1] + 30), index=0, which="out")
    h_in, h_out = s["points"][0]["in"], s["points"][0]["out"]
    cross = h_in[0] * h_out[1] - h_in[1] * h_out[0]
    c.expect(abs(cross) < 1e-6 and h_in[0] * h_out[0] + h_in[1] * h_out[1] < 0, "move_handle on a smooth point: the other handle kept in line")
    e.undo()
    e.begin_mask_edit(item, sid)
    e.update_mask_edit("set_feather", index=3, value=40)
    e.update_mask_edit("set_feather", index=-1, which="outer", value=2)
    e.update_mask_edit("toggle_smooth", index=5)
    s = e.update_mask_edit("remove_point", index=7)["source"]
    e.commit_mask_edit()
    c.expect(s["points"][3]["feather"] == 40 and s["feather_outer"] == 2 and s["points"][5]["smooth"] is False and len(s["points"]) == 11,
             "set_feather (a point's, the outer), toggle_smooth and remove_point, one session")
    e.undo()

    print("== keyframes")
    e.set_matte_stack(item, [dict(spline, id=1)])
    base = stack()[0]
    cx, cy = base["centre"][0] * W, base["centre"][1] * H
    settle(10)
    s10 = session("move_whole", (cx, cy), (cx - 100, cy), auto_key=True)
    settle(30)
    p3 = place(s10, s10["points"][3]["at"], W, H)
    session("move_whole", (cx - 100, cy), (cx + 100, cy), auto_key=True)
    session("move_point", place(dict(s10, centre=[base["centre"][0] + 100 / W, base["centre"][1]]), s10["points"][3]["at"], W, H),
            (p3[0] + 200 + 30, p3[1]), index=3, auto_key=True)
    keys = item_keys()
    kc = keys.get("matte.1.centre", [])
    kp = keys.get("matte.1.points", [])
    t10, t30 = source_in + (10 * F - start), source_in + (30 * F - start)
    c.expect([k["at"] for k in kc] == [t10, t30] and len(kp) == 1 and kp[0]["at"] == t30,
             f"auto_key: the center keyed at frames 10 and 30, the points at 30 ({[k['at'] for k in kc]}, {[k['at'] for k in kp]})")
    settle(20)
    got = matte()
    pts20 = [dict(p) for p in base["points"]]
    # Between: the center midway; the points from their one key (held both sides).
    one = kp[0]["v"]
    for i, p in enumerate(pts20):
        p["at"] = one[7 * i:7 * i + 2]
        p["in"], p["out"], p["feather"] = one[7 * i + 2:7 * i + 4], one[7 * i + 4:7 * i + 6], one[7 * i + 6]
    want = cover([dict(base, centre=[base["centre"][0], base["centre"][1]], points=pts20)], W, H)
    ok, away, on = within(got, want)
    c.expect(ok, f"at frame 20 the matte is the reference's at the curve's values ({away:.2f}, {on:.2f}/255)")
    session("move_whole", (cx, cy), (cx, cy + 20))
    keys = item_keys()
    ys = [round((k["v"][1] - base["centre"][1]) * H, 3) for k in keys.get("matte.1.centre", [])]
    c.expect(ys == [20, 20], f"without auto_key a move shifts the whole curve ({ys})")
    o, _ = outline(dict(base, points=pts20), W, H)
    mid = o[len(o) // 24]
    e.begin_mask_edit(item, sid)
    e.update_mask_edit("add_point", float(mid[0]), float(mid[1] + 20), begin=True)
    e.commit_mask_edit()
    keys = item_keys()
    c.expect(len(stack()[0]["points"]) == 13 and all(len(k["v"]) == 13 * 7 for k in keys.get("matte.1.points", [])), "a point added to a keyed shape: added to every key")
    e.set_property(item, KEYS, None, remove=True)

    print("== following a track")
    # A point track on the clip moving right a tenth of the picture over 40 frames.
    _, info = e.clip_picture(clip)
    rn, rd = info.rate_num or 24, info.rate_den or 1
    objs = {o["id"]: o for o in e.objects(ids=[clip])}
    vt = next((x for x in (objs.get(clip, {}).get("props") or {}).get("editbrain.tracks") or [] if x.get("name", "").startswith("V")), {})
    offset = vt.get("offset", 0)
    file_frame = lambda n: (source_in + n * F - start + offset) * rn / (rd * FLICKS)  # noqa: E731
    f0 = file_frame(10)
    track = e.add_annotation(clip, "track.point", 0, props={"editbrain.name": "Mask check", "track.samples": [[f0, 0.4, 0.5, 1.0], [f0 + 40, 0.5, 0.5, 1.0]]})
    e.set_matte_stack(item, [dict(spline, id=1, follows=track, follow_frame=f0)])
    shape = stack()[0]
    worst = []
    for n in (10, 30):
        settle(n)
        dx = 0.1 * (file_frame(n) - f0) / 40
        want = cover([dict(shape, centre=[shape["centre"][0] + dx, shape["centre"][1]])], W, H)
        worst.append(within(matte(), want))
    c.expect(all(w[0] for w in worst), f"a spline following a point track: where it was drawn at frame 10, moved with the point at 30 ({[(round(w[1], 2), round(w[2], 2)) for w in worst]}/255)")
    # Drawn on while following: the pointer's place taken back by the track.
    settle(30)
    p0 = place(shape, shape["points"][0]["at"], W, H)
    shift = 0.1 * (file_frame(30) - f0) / 40 * W
    e.begin_mask_edit(item, 1)
    e.update_mask_edit("move_point", p0[0] + shift, p0[1], index=0, begin=True)
    s = e.update_mask_edit("move_point", p0[0] + shift + 15, p0[1], index=0)["source"]
    e.cancel_mask_edit()
    moved = (s["points"][0]["at"][0] - shape["points"][0]["at"][0]) * shape["size"][0] * W
    c.expect(abs(moved - 15) < 0.05, f"a point dragged 15 pixels on the moved shape moves 15 pixels in the shape as drawn ({moved:.3f})")
    refused = False
    try:
        e.set_matte_stack(item, [dict(spline, id=1, follows=track + 999)])
    except Exception:  # noqa: BLE001
        refused = True
    c.expect(refused, "following what isn't a track of the item's clip: refused")
    e.set_matte_stack(item, [])
    e.remove_annotation(track)

    print("== a correction kept to a window")
    e.set_matte_stack(item, [])
    e.set_correction([item], {}, replace=True)
    settle()
    plain = np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)
    disc = {"kind": "ellipse", "centre": [0.45, 0.5], "size": [0.4, 0.5], "feather": 40}
    e.set_matte_stack(item, [dict(disc, id=1)])
    e.set_correction([item], {"gain": [1.5, 1.5, 1.5], "inside": 1, "outside": {"saturation": 0}})
    settle()
    got = np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)
    py, px = np.mgrid[0:H, 0:W].astype(np.float64) + 0.5
    cx, cy, hx, hy = 0.45 * W, 0.5 * H, 0.2 * W, 0.25 * H
    k = np.sqrt(((px - cx) / hx) ** 2 + ((py - cy) / hy) ** 2)
    r = np.hypot(px - cx, py - cy)
    dist = np.where(k <= 0, -min(hx, hy), (k - 1) * r / np.maximum(k, 1e-12))
    v = np.clip((20 - dist) / 40, 0, 1)[..., None]
    y = (plain @ np.array([0.2126, 0.7152, 0.0722]))[..., None]
    want = y + (plain * 1.5 - y) * v
    steps = np.abs(got - want) / (2.0 ** -10 * np.maximum(1.0, np.abs(want)))
    err = float(steps.max())
    c.expect(err <= 3.0, f"gain 1.5 inside the ellipse, black and white outside, mixed over its feather; the picture not cut ({err:.2f} half-float steps at worst)")
    refused = []
    for bad in ({"inside": 9}, ):
        try:
            e.set_correction([item], bad)
            refused.append(False)
        except Exception:  # noqa: BLE001
            refused.append(True)
    try:
        e.set_correction([v1["id"]], {"inside": 1})
        refused.append(False)
    except Exception:  # noqa: BLE001
        refused.append(True)
    c.expect(all(refused), f"refused: a window the item hasn't, a window on a track's correction ({refused})")
    e.set_correction([item], {}, replace=True)
    e.set_matte_stack(item, [])

    print("== refused")
    refused = []
    e.begin_mask_edit(item, kind="spline")
    for f in (lambda: e.begin_mask_edit(item, kind="ellipse"), lambda: (e.update_mask_edit("add_point", 10, 10, begin=True), e.update_mask_edit("add_point", 50, 10, begin=True), e.commit_mask_edit())):
        try:
            f()
            refused.append(False)
        except Exception:  # noqa: BLE001
            refused.append(True)
    e.cancel_mask_edit()
    e.set_matte_stack(item, [dict(star, id=1)])
    e.begin_mask_edit(item, 1)
    try:
        e.update_mask_edit("move_handle", 10, 10, index=0, which="out", begin=True)
        refused.append(False)
    except Exception:  # noqa: BLE001
        refused.append(True)
    e.cancel_mask_edit()
    c.expect(all(refused), f"refused: a second session, a shape of two points committed, handles on a polygon ({refused})")
    e.set_matte_stack(item, [])
    print(f"Mask check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
