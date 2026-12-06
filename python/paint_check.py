"""Painting (docs/compositing-audio-spec.md, step 8): strokes on an item's picture, headless.

    .venv/bin/python python/paint_check.py --dir /tmp/paint

On the keying clip (1080p, five picture tracks):
- A color stroke painted through the session (BeginStroke, UpdateStroke a few points at a
  time, CommitStroke) on frame 10: red under the brush there, not on frame 11; one undo
  step; its file beside the project.
- Its frames: extended to frame 20 (SetStroke extend_to) it is on 15, not 25; a stroke on
  the whole item is on frame 50.
- Clone: under the brush, the picture from the offset.
- The spec's acceptance: the project closed and opened again, its strokes replayed from
  their file give the same pixels as when painted.
- A stroke following a tracker's point track: where it was painted at frame 10, moved with
  the point at 30. A group of two strokes painted at frame 40 (following nothing) set to
  follow the track: both move with it from 40.
- A matte stroke gives the item a Paint source: its matte white under the brush; erase
  takes it away; hidden, the stroke plays nothing; moved and removed.
- Realtime: twenty strokes on the whole item (clone, heal, blur, color) on each of five
  layers play at 24 fps without a late or stale frame.
- Refused: an unknown tool, a second stroke while one is painted, a stroke with no points.
"""

import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from key_check import key_sequence, N, W, H  # noqa: E402

FLICKS = 705600000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    got = key_sequence(e, a.dir)
    if got is None:
        return 1
    seq, clip, item, library = got
    project = os.path.join(a.dir, "key.ebp")
    F = FLICKS // 24
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()

    def settle(n):
        e.seek_frame(n + 1 if n + 1 < N else n - 1)
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        time.sleep(0.05)

    def picture(n):
        settle(n)
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)

    def paint(tool, pts, n, brush=None, params=None, whole=False):
        settle(n)
        e.begin_stroke(item, tool, brush=dict({"size": 40, "hardness": 1.0, "opacity": 1.0, "spacing": 0.1, "pressure": "neither"}, **(brush or {})), params=params, whole_item=whole)
        for k in range(0, len(pts), 2):
            e.update_stroke([list(p) + [1.0] for p in pts[k:k + 2]])
        return e.commit_stroke()["stroke"]

    def red(img, x, y):
        return bool(np.abs(img[y, x] - [1.0, 0.0, 0.0]).max() < 1.5 / 255)

    plain10 = picture(10)
    plain30 = picture(30)

    print("== a color stroke")
    sid = paint("colour", [(400, 300), (600, 300), (800, 300)], 10, params={"colour": [1, 0, 0]})
    p10, p11 = picture(10), picture(11)
    c.expect(red(p10, 600, 300) and red(p10, 600, 315) and not red(p10, 600, 325), "red under the brush on frame 10 (within 1/255), its edge where it ends")
    c.expect(not red(p11, 600, 300), "not on frame 11")
    pv = e.paint(item)
    folder = os.path.join(a.dir, "key Paint")
    c.expect(len(pv["strokes"]) == 1 and pv["file"] and os.path.exists(os.path.join(folder, pv["file"])), f"kept in a file beside the project ({pv['file']})")
    e.undo()
    c.expect(not e.paint(item)["strokes"] and not red(picture(10), 600, 300), "one undo step")
    e.redo()

    print("== its frames")
    e.set_stroke(item, sid, extend_to=20 * F)
    c.expect(red(picture(15), 600, 300) and not red(picture(25), 600, 300), "extended to frame 20: on 15, not on 25")
    paint("colour", [(400, 700), (800, 700)], 10, params={"colour": [1, 0, 0]}, whole=True)
    c.expect(red(picture(50), 600, 700), "a stroke on the whole item: on frame 50")

    print("== clone")
    # From the subject (the ellipse, centered at 580, 601 at frame 10) onto the screen.
    off = [(580 - 1100) / W, (601 - 500) / H]
    paint("clone", [(1080, 500), (1120, 500)], 10, params={"offset": off})
    p = picture(10)
    want = plain10[601, 580]
    c.expect(np.abs(p[500, 1100] - want).max() < 2 / 255 and np.abs(plain10[500, 1100] - want).max() > 0.1,
             f"clone: the subject copied onto the screen ({np.round(p[500, 1100] * 255, 1)} from {np.round(want * 255, 1)})")

    print("== replayed from its file")
    before = picture(10)
    path = e.project()["path"]
    e.save_project()
    e.close_project()
    e.open_project(path)
    print(f"  (reopened {path}: {len(e.timeline(seq).get('tracks', []))} tracks)")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    after = picture(10)
    c.expect(float(np.abs(after - before).max()) == 0.0, "the project opened again: the same pixels, its strokes replayed from their file (the spec's acceptance)")

    print("== following a tracker")
    _, info = e.clip_picture(clip)
    rn, rd = info.rate_num or 24, info.rate_den or 1
    objs = {o["id"]: o for o in e.objects(ids=[clip])}
    vt = next((x for x in (objs.get(clip, {}).get("props") or {}).get("editbrain.tracks") or [] if x.get("name", "").startswith("V")), {})
    offset = vt.get("offset", 0)
    file_frame = lambda n: (n * F + offset) * rn / (rd * FLICKS)  # noqa: E731
    f0 = file_frame(10)
    track = e.add_annotation(clip, "track.point", 0, props={"editbrain.name": "Paint check", "track.samples": [[f0, 0.4, 0.5, 1.0], [f0 + 40, 0.5, 0.5, 1.0]]})
    e.set_paint(item, {})
    fid = paint("colour", [(300, 900), (400, 900)], 10, params={"colour": [1, 0, 0], "follows": track}, whole=True)
    shift = int(round(0.1 * W * (file_frame(30) - f0) / 40))
    p30 = picture(30)
    c.expect(red(picture(10), 350, 900) and red(p30, 350 + shift, 900) and not red(p30, 330, 900),
             f"painted at frame 10 it stays there; at 30 it has moved with the point, {shift} pixels")
    e.set_paint(item, {})
    g1 = paint("colour", [(300, 200), (340, 200)], 40, params={"colour": [1, 0, 0]}, whole=True)
    g2 = paint("colour", [(300, 400), (340, 400)], 40, params={"colour": [1, 0, 0]}, whole=True)
    gid = e.set_stroke_group(item, strokes=[g1, g2], name="Wire", follows=track)
    pv = e.paint(item)
    c.expect(pv["groups"][0]["strokes"] == [g1, g2] and pv["groups"][0]["follows"] == track, f"the two strokes grouped, the group following the track ({pv['groups']})")
    shift = int(round(0.1 * W * (file_frame(48) - file_frame(40)) / 40))
    p40, p48 = picture(40), picture(48)
    c.expect(red(p40, 320, 200) and red(p40, 320, 400) and red(p48, 320 + shift, 200) and red(p48, 320 + shift, 400) and not red(p48, 305, 200),
             f"both stay where painted at 40 and move with the point after ({shift} pixels at 48)")
    e.set_stroke_group(item, gid, hidden=True)
    c.expect(not red(picture(40), 320, 200), "the group hidden: its strokes play nothing")
    e.remove_stroke_group(item, gid)
    c.expect(not e.paint(item)["groups"] and red(picture(40), 320, 200), "ungrouped: the strokes kept, following nothing")
    e.set_paint(item, {})
    e.remove_annotation(track)

    print("== a painted matte")
    paint("matte", [(600, 540), (1300, 540)], 30, brush={"size": 200})
    src = e.matte(item)["sources"]
    c.expect([s["kind"] for s in src] == ["paint"], f"a Paint source in the mask ({[s['kind'] for s in src]})")
    settle(30)
    m = np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=item), np.float32).reshape(H, W, 4)[..., 0]
    c.expect(m[540, 900] > 0.999 and m[200, 900] < 0.001, f"its matte white under the brush, nothing elsewhere ({m[540, 900]:.3f}, {m[200, 900]:.3f})")
    er = paint("erase", [(900, 400), (900, 700)], 30, brush={"size": 60})
    settle(30)
    m = np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=item), np.float32).reshape(H, W, 4)[..., 0]
    c.expect(m[540, 900] < 0.001 and m[540, 1100] > 0.999, "erase takes it away under its brush")
    e.set_stroke(item, er, hidden=True)
    settle(30)
    m = np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=item), np.float32).reshape(H, W, 4)[..., 0]
    c.expect(m[540, 900] > 0.999, "the erase hidden: it plays nothing")
    ids = [s["id"] for s in e.paint(item)["strokes"]]
    e.move_stroke(item, ids[-1], 0)
    c.expect([s["id"] for s in e.paint(item)["strokes"]] == [ids[-1]] + ids[:-1], "moved first")
    e.remove_stroke(item, er)
    c.expect(er not in [s["id"] for s in e.paint(item)["strokes"]], "removed")
    e.set_paint(item, {})
    e.set_matte_stack(item, [])

    print("== refusals")
    settle(10)
    for what, fn, says in (("an unknown tool", lambda: e.begin_stroke(item, "spray"), "tool is colour"),
                           ("a stroke with no points", lambda: (e.begin_stroke(item, "colour"), e.commit_stroke()), "no points")):
        try:
            fn()
            c.expect(False, f"{what} refused")
        except EngineError as x:
            c.expect(says in str(x), f"{what} refused ({str(x)[:60]})")
    e.begin_stroke(item, "colour")
    try:
        e.begin_stroke(item, "colour")
        c.expect(False, "a second stroke while one is painted refused")
    except EngineError as x:
        c.expect("being painted already" in str(x), f"a second stroke while one is painted refused ({str(x)[:50]})")
    e.cancel_stroke()

    print("== realtime: twenty strokes on five layers")
    tracks = {t["name"]: t["id"] for t in e.timeline(seq)["tracks"]}
    for k in range(2, 6):
        e.edit_source("overwrite", seq, clip, ["V1"], 0, N * F, 0, patch={"V1": tracks[f"V{k}"]})
    tl = e.timeline(seq)
    items = [next(t for t in tl["tracks"] if t["name"] == f"V{k}")["items"][0]["id"] for k in range(1, 6)]
    tools = ["clone", "heal", "blur", "colour"]
    strokes = [{"tool": tools[i % 4], "size": 30 + (i % 3) * 10, "hardness": 0.5, "opacity": 1.0, "spacing": 0.15, "pressure": "neither",
                "points": [[0.1 + 0.04 * i, 0.2 + 0.02 * (i % 7), 1.0], [0.12 + 0.04 * i, 0.25 + 0.02 * (i % 7), 1.0], [0.14 + 0.04 * i, 0.2 + 0.02 * (i % 7), 1.0]],
                "colour": [0.5, 0.5, 0.5], "offset": [0.03, 0.0], "from": None, "to": None} for i in range(20)]
    for k, it in enumerate(items):
        e.set_paint(it, {"strokes": strokes})
        e.set_compositing([it], {"scale": 0.5, "position": [(k % 3 - 1) * 600, (k // 3 - 0.5) * 500]})
    settle(0)
    e.reset_stats()
    e.play()
    time.sleep(3.5)
    s = e.status()
    e.pause()
    p, rs = s.pacer, s.render
    c.expect(p.late_ticks == 0 and p.stale_ticks == 0, f"five layers of twenty held strokes play at 24 fps (late {p.late_ticks}, stale {p.stale_ticks}, longest composite {rs.max_composite_us / 1000:.1f} ms)")

    e.close_project()
    print(f"Paint check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
