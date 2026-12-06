"""Stabilization (docs/compositing-audio-spec.md, step 9, its lean scope),
the engine headless.

    .venv/bin/python python/stabilize_check.py --dir /tmp/stabilize

The shaky clip (greenscreen/shaky.mov, python/shaky_media.py: a camera panning 2 pixels
a frame and shaking over a still scene, its path known) cut into a 1080p sequence:
- The stabilize pass finds the picture's motion within 0.5 px RMS of the known path at
  1080p, in under twice real time (4 seconds of clip).
- Smooth at smoothness 30: what is left after the correction is the pan alone, within
  1 px RMS; framing crop says the zoom it needs (at most 110%).
- Played: locked with framing none, frames 10 and 70 show the scene in the same place
  (unstabilized, they don't); framing crop, no frame shows an edge; strength keyed to 0,
  the picture is as it was.
- It survives a trim (the clip's frames, not the item's) and the project reopened.
"""

import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from key_check import key_sequence  # noqa: E402
import shaky_media as SM  # noqa: E402

FLICKS = 705600000
W, H = SM.W, SM.H
F = FLICKS // 24


def sim(v, c):
    """[x, y, degrees, scale] about center c as a 3x3."""
    r = np.radians(v[2])
    a, b = v[3] * np.cos(r), v[3] * np.sin(r)
    m = np.eye(3)
    m[:2, :2] = [[a, -b], [b, a]]
    m[:2, 2] = [c[0] + v[0] - a * c[0] + b * c[1], c[1] + v[1] - b * c[0] - a * c[1]]
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    got = key_sequence(e, a.dir, c, name="shaky", library_name="stabilize")
    if got is None:
        return 1
    seq, clip, item, library = got
    grid = np.array([[x, y, 1.0] for x in np.linspace(200, 1720, 5) for y in np.linspace(150, 930, 4)]).T

    print("== the analysis")
    t0 = time.time()
    pid = e.start_pass("stabilize", clip, 0, SM.N - 1, name="Stabilize", params={"model": "similarity"})
    while time.time() - t0 < 120:
        p = next(p for p in e.passes() if p["id"] == pid)
        if p["state"] not in ("running", "held"):
            break
        time.sleep(0.1)
    took = time.time() - t0
    track = p["track"]
    samples = e.track(track)["samples"]
    S = np.diag([W, H, 1.0])
    errs = []
    for s in samples:
        Hp = S @ np.array(s[1:10]).reshape(3, 3) @ np.linalg.inv(S)
        got_ = Hp @ grid
        want = SM.motion(int(s[0])) @ grid
        errs.append(np.linalg.norm(got_[:2] / got_[2] - want[:2] / want[2], axis=0))
    rms = float(np.sqrt(np.mean(np.square(errs)))) if errs else 99.0
    c.expect(p["state"] == "done" and len(samples) == SM.N, f"the pass ran over the clip ({p['state']}, {len(samples)} frames, {p['note']!r})")
    c.expect(rms < 0.5, f"the picture's motion within 0.5 px RMS of the known path ({rms:.3f} px)")
    c.expect(took < 2 * SM.N / SM.FPS, f"in under twice real time ({took:.1f} s for {SM.N / SM.FPS:.0f} s)")

    print("== smoothing")
    e.set_stabilize(item, track=track)
    st = e.stabilize(item)
    cc = (W / 2, H / 2)
    res = []
    for f, v in enumerate(st.get("smooth") or []):
        shown = sim(v, cc) @ grid
        # The pan as frame 0's camera sees it: motion is measured from frame 0, whose own
        # shake (a constant offset) stays in the steadied shot.
        want = np.linalg.inv(SM.camera(*SM.pan(st["first"] + f))) @ SM.camera(*SM.path(0)) @ grid
        res.append(np.linalg.norm(shown[:2] / shown[2] - want[:2] / want[2], axis=0))
    rr = float(np.sqrt(np.mean(np.square(res)))) if res else 99.0
    c.expect(st["analysed"] and st["settings"]["mode"] == "smooth" and st["settings"]["smoothness"] == 30, f"set to smooth over 30 frames ({st['settings']})")
    c.expect(rr < 1.0, f"what is left is the pan, within 1 px RMS ({rr:.3f} px)")
    c.expect(1.0 < st["need"] and st["zoom"] == min(st["need"], 1.1), f"crop: the zoom it needs said ({st['need']:.3f}, used {st['zoom']:.3f})")

    print("== played")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()

    def picture(n):
        e.seek_frame(n + 1 if n + 1 < SM.N else n - 1)
        e.seek_frame(n)
        t1 = time.time()
        while time.time() - t1 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        time.sleep(0.15)
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)

    mid = (slice(300, 780), slice(500, 1420))
    e.stabilize_off(item)
    plain10, plain40, plain70 = picture(10), picture(40), picture(70)
    e.set_stabilize(item, track=track, mode="lock", framing="none")
    s10, s70 = picture(10), picture(70)
    still = float(np.abs(s10[mid] - s70[mid]).mean())
    moved = float(np.abs(plain10[mid] - plain70[mid]).mean())
    c.expect(still < 3 / 255 and moved > 10 / 255, f"locked: frames 10 and 70 show the scene in the same place ({still * 255:.2f} of 255 apart; {moved * 255:.1f} unstabilized)")
    e.set_stabilize(item, mode="smooth", framing="crop")
    edges = []
    for n in (0, 13, 31, 50, 77, 95):
        pic = picture(n)
        rim = np.concatenate([pic[:3].reshape(-1, 3), pic[-3:].reshape(-1, 3), pic[:, :3].reshape(-1, 3), pic[:, -3:].reshape(-1, 3)])
        edges.append(int((rim.max(axis=1) < 4 / 255).sum()))
    c.expect(sum(edges) == 0, f"framing crop: no frame shows an edge (black pixels round frames: {edges})")
    e.set_stabilize(item, framing="none")
    edges_none = []
    for n in (0, 13, 31, 50, 77, 95):
        pic = picture(n)
        rim = np.concatenate([pic[:3].reshape(-1, 3), pic[-3:].reshape(-1, 3), pic[:, :3].reshape(-1, 3), pic[:, -3:].reshape(-1, 3)])
        edges_none.append(int((rim.max(axis=1) < 4 / 255).sum()))
    c.expect(sum(edges_none) > 0, f"framing none: the edges show ({edges_none})")
    e.set_property(item, "editbrain.keys", {"stabilize.strength": [{"at": 0, "v": 0.0}]})
    k40 = picture(40)
    same = float(np.abs(k40[mid] - plain40[mid]).mean())
    c.expect(same < 1 / 255, f"strength keyed to 0: the picture as it was ({same * 255:.2f} of 255 apart)")
    e.set_property(item, "editbrain.keys", remove=True)

    print("== a trim and a reopen")
    v1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
    e.trim([(v1["id"], 0, "in")], 12 * F)
    it = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")["items"][0]
    st2 = e.stabilize(it["id"])
    c.expect(st2["analysed"] and st2["first"] == 0 and len(st2["correction"]) == SM.N, f"trimmed 12 frames: the correction still the clip's frames ({it['source_in'] // F}, first {st2.get('first')})")
    e.save_project()
    path = e.project()["path"]
    e.close_project()
    e.open_project(path)
    st3 = e.stabilize(it["id"])
    c.expect(st3["analysed"] and st3["settings"]["track"] == track and abs(st3["need"] - st2["need"]) < 1e-9, "reopened: as it was")
    e.close_project()
    print(f"Stabilize check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
