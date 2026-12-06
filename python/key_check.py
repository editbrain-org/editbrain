"""Keying (docs/compositing-audio-spec.md, step 7): chroma, luma and difference keys in an
item's matte stack, refinement, despill, the eyedropper and a clean plate, headless.

    .venv/bin/python python/key_check.py --dir /tmp/key

On the keying clip (scripts/greenscreen_media.sh: a flat skin-colored ellipse moving
over a flat #00B140 field, its edge 2 pixels soft, 1080p, 10-bit RGB), in a sequence of
its size:
- A chroma key added: a despill of the green comes with it (an effect, one undo step with
  the key). The eyedropper on the field reads #00B140 (the picture before the key, not
  despilled) and sets the key's color.
- Tuned to the subject (tolerance 0, softness its distance from the screen), the matte's
  edge within 1/255 of the known alpha for 99% of edge pixels (the spec's acceptance), at
  four frames; the field gone, the subject kept.
- On a proxy (the half one forced, made and shown, as auto holds a layer where it is over
  budget): the matte read with originals is still the originals' matte, the same; the
  eyedropper parked on it reads the original's color, and the clean plate taken on it is
  the original's, at its size.
- Refinement: grown by 2 pixels a ring more, none fewer; blurred, its edge wider; gamma.
- A luma key keeps the band of brightness asked for; clipped, its grays pushed apart.
- A difference key against a clean plate taken at frame 0 (SetReferenceFrame, kept in the
  library's mattes/plates): at frame 60 it keeps where the subject is now or was then.
- A garbage matte (a rectangle intersecting before the key) keeps the key inside it.
- Keyframes on the tolerance move the matte between them.
- Realtime: five layers of the clip, each chroma keyed, despilled and refined, play at 24
  fps without a late or stale frame (on an RTX 2080 Ti).
- Refused: a key given shape settings, the eyedropper on a luma key, a clean plate for a
  chroma key, an item with no key.
"""

import argparse
import math
import os
import shutil
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402
from check_media import fresh_library  # noqa: E402
from m7_shell_check import Check, test_media  # noqa: E402

FLICKS = 705600000
W, H, N = 1920, 1080, 96
SCREEN = np.array([0, 177, 64]) / 255
SUBJECT = np.array([217, 115, 77]) / 255
KEYS = "editbrain.keys"


def known(f):
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    cx, cy = 500 + 8 * f, 540 + 100 * math.sin(f / 15)
    d = (np.sqrt(((xs + 0.5 - cx) / 300) ** 2 + ((ys + 0.5 - cy) / 220) ** 2) - 1) * 220
    return np.clip(0.5 - d / 2, 0, 1)


def chroma(c):
    y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    return np.array([(c[2] - y) / 1.8556, (c[0] - y) / 1.5748])


def key_sequence(e, dirpath, c=None, name="key", library_name="keying"):
    """The keying clip (or greenscreen/<name>.mov) cut into a sequence of its size with
    five picture tracks, the clip on V1: (sequence, clip, item, library folder), or None
    (said) without the clip."""
    source = test_media(f"greenscreen/{name}.mov")
    if not os.path.exists(source):
        print(f"  FAIL: no {source}: run scripts/test_media.sh <folder> greenscreen")
        return None
    library = fresh_library(test_media(library_name))
    job = e.ingest(library, [source])[0]["job"]
    t0 = time.time()
    while time.time() - t0 < 600:
        j = next((j for j in e.status().ingest if j.library == library and j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    if c is not None:
        c.expect(j is not None and j.state == "done", f"the keying clip brought in ({j and j.state})")
    path = os.path.join(dirpath, f"{name}.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip(name, f"{library}#{j.media}")
    F = FLICKS // 24
    seq = e.add_sequence(name, (24, 1), size=(W, H))
    for k in range(1, 6):
        e.add_track(seq, "video", f"V{k}")
    e.edit_source("overwrite", seq, clip, ["V1"], 0, N * F, 0)
    v1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
    return seq, clip, v1["items"][0]["id"], library


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    got = key_sequence(e, a.dir, c)
    if got is None:
        return 1
    seq, clip, item, library = got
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

    def matte(n):
        settle(n)
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=item), np.float32).reshape(H, W, 4)[..., 0].astype(np.float64)

    def src(sid):
        return next(s for s in e.matte(item)["sources"] if s["id"] == sid)

    def effects():
        return (e.compositing(item)["compositing"].get("effects") or [])

    print("== a chroma key")
    sid = e.add_matte_source(item, kind="key", keyer="chroma")
    fx = effects()
    c.expect(src(sid)["kind"] == "key" and src(sid)["keyer"] == "chroma", "a chroma key in the stack")
    c.expect(any(x.get("effect") == "despill" for x in fx), f"a despill came with it ({[x.get('effect') for x in fx]})")
    e.undo()
    c.expect(not e.matte(item)["sources"] and not any(x.get("effect") == "despill" for x in effects()), "one undo step takes both away")
    e.redo()
    settle(0)
    got = e.pick_key_colour(item, 60, 60, source=sid)
    picked = np.array(got["colour"])
    c.expect(np.abs(picked - SCREEN).max() < 1.5 / 1023, f"the eyedropper on the field reads #00B140 before the despill ({np.round(picked * 255, 2)})")
    c.expect(np.abs(np.array(src(sid)["colour"]) - picked).max() < 1e-6, "and sets the key's color")
    k = chroma(SCREEN)
    dist = float(np.linalg.norm(chroma(SUBJECT) - k) / np.linalg.norm(k))
    e.set_matte_source(item, sid, tolerance=0.0, softness=dist)

    def against_known():
        """The matte read (from the originals) at four frames against the known alpha: the
        worst share of edge pixels within 1/255, the edge pixels counted, and at frame 30
        the least kept inside and the most kept outside."""
        worst_share, edge_counts = 1.0, []
        for f in (0, 30, 60, 95):
            m, ka = matte(f), known(f)
            edge = (ka > 0.0) & (ka < 1.0)
            err = np.abs(m[edge] - ka[edge])
            worst_share = min(worst_share, float((err < 1 / 255).mean()))
            edge_counts.append(int(edge.sum()))
            if f == 30:
                inside, outside = float(m[ka >= 1].min()), float(m[ka <= 0].max())
        return worst_share, edge_counts, inside, outside

    worst_share, edge_counts, inside, outside = against_known()
    c.expect(worst_share >= 0.99, f"the edge within 1/255 of the known alpha for {worst_share:.2%} of edge pixels at worst (99% asked; {edge_counts} edge pixels)")
    c.expect(inside > 0.99 and outside < 0.01, f"the field gone, the subject kept (to within 10-bit rounding) ({outside:.4f}, {inside:.4f})")

    print("== on a proxy, read from the originals")
    # Auto holds a layer on a proxy where this machine's measured speeds put it over its
    # budget (half-lb, on a slow one). Forced here, the half proxy made and shown, the
    # matte read with originals is still the originals' matte: as above, not the proxy's
    # keyed and scaled up (its edge half a pixel off).
    settle(30)
    media = next((l.media for l in e.status().layers if l.media), "")
    def on_half(n, secs):
        """Forced to half, parked on frame n, the keyed layer showing its half proxy: the
        layer's status, or None."""
        e.set_proxy("half")
        settle(n)
        t0, lay = time.time(), None
        while time.time() - t0 < secs and lay is None:
            lay = next((l for l in e.status().layers if l.media == media and l.proxy.startswith("half")), None)
            time.sleep(0.25)
        return lay

    e.set_proxy("half")
    try:
        e.make_proxies(media=[media], missing=True)
        lay = on_half(30, 120)
        c.expect(lay is not None, f"forced to half, the keyed layer shows its half proxy ({lay.proxy if lay else 'not within 120 s'}, {media})")
        if lay is not None:
            worst_share, edge_counts, inside, outside = against_known()
            c.expect(worst_share >= 0.99 and inside > 0.99 and outside < 0.01,
                     f"and its matte read with originals is the originals': the edge within 1/255 for {worst_share:.2%} of edge pixels at worst, "
                     f"the field gone and the subject kept ({outside:.4f}, {inside:.4f})")
            lay = on_half(0, 10)
            picked = np.array(e.pick_key_colour(item, 60, 60)["colour"])
            c.expect(lay is not None and np.abs(picked - SCREEN).max() < 1.5 / 1023,
                     f"and the eyedropper, parked on it, reads the original's #00B140 ({np.round(picked * 255, 2)}; {lay.proxy if lay else 'no proxy shown'})")
    finally:
        e.set_proxy("auto")
    plain = matte(30)

    print("== refinement")
    e.set_matte_source(item, sid, grow=2)
    g = matte(30)
    ring = int(((g > 0.5) & (plain <= 0.5)).sum())
    perim = 2 * math.pi * math.sqrt((300 ** 2 + 220 ** 2) / 2)
    c.expect(1.5 * perim < ring < 3.5 * perim and int(((plain > 0.5) & (g <= 0.5)).sum()) == 0, f"grown by 2: a ring of {ring} pixels more ({2 * perim:.0f} round it), none fewer")
    e.set_matte_source(item, sid, grow=0, blur=3)
    b = matte(30)
    between = lambda m: int(((m > 0.02) & (m < 0.98)).sum())  # noqa: E731
    c.expect(between(b) > 2.5 * between(plain), f"blurred by 3: its edge wider ({between(plain)} pixels between, {between(b)})")
    e.set_matte_source(item, sid, blur=0, gamma=2)
    gm = matte(30)
    edge = (plain > 0.05) & (plain < 0.95)
    c.expect(np.abs(gm[edge] - plain[edge] ** 0.5).max() < 2 / 255, "gamma 2: its grays v^(1/2)")
    e.set_matte_source(item, sid, gamma=1)

    print("== a garbage matte")
    e.add_matte_source(item, kind="rectangle", centre=[0.25, 0.5], size=[0.3, 1.0], feather=0, at=0)
    m = matte(30)
    c.expect(float(m[:, int(0.45 * W):].max()) < 0.001 and float(m[600, 600]) > 0.99, "a rectangle before the key keeps it inside the rectangle")
    gid = next(s["id"] for s in e.matte(item)["sources"] if s["kind"] == "rectangle")
    e.remove_matte_source(item, gid)

    print("== keyframes")
    e.set_property(item, KEYS, {f"matte.{sid}.tolerance": [{"at": 0, "v": 0.0}, {"at": 60 * F, "v": 0.6}]})
    a0, a1 = matte(0), matte(60)
    c.expect(float(a1.mean()) < float(a0.mean()) - 0.01, f"a tolerance keyed 0 then 0.6 keys more away at the second key (kept {a0.mean():.3f}, then {a1.mean():.3f})")
    e.set_property(item, KEYS, remove=True)

    print("== a luma key")
    lid = e.add_matte_source(item, kind="key", keyer="luma", brightness=[0.52, 0.9], softness=0.002)
    e.set_matte_stack(item, [x for x in e.matte(item)["sources"] if x["id"] == lid])
    m = matte(30)
    ys = 0.2126 * SUBJECT[0] + 0.7152 * SUBJECT[1] + 0.0722 * SUBJECT[2]
    yg = 0.2126 * SCREEN[0] + 0.7152 * SCREEN[1] + 0.0722 * SCREEN[2]
    want_in, want_out = (0.522 <= ys <= 0.9), (0.522 <= yg <= 0.9)
    ka = known(30)
    c.expect((float(m[ka >= 1].min()) > 0.99) == want_in and (float(m[ka <= 0].max()) > 0.99) == want_out,
             f"the band 0.52 to 0.9 kept: the subject's {ys:.3f} {'in' if want_in else 'out'}, the screen's {yg:.3f} {'in' if want_out else 'out'}")
    try:
        e.pick_key_colour(item, 60, 60, source=lid)
        c.expect(False, "the eyedropper on a luma key refused")
    except EngineError as x:
        c.expect("only a chroma key" in str(x), f"the eyedropper on a luma key refused ({str(x)[:60]})")

    print("== a difference key")
    did = e.add_matte_source(item, kind="key", keyer="difference", tolerance=0.05, softness=0.05)
    e.set_matte_stack(item, [x for x in e.matte(item)["sources"] if x["id"] == did])
    # Taken parked on the half proxy (made above): kept from the original, at its size.
    lay = on_half(0, 10)
    try:
        r = e.set_reference_frame(item, did)
    finally:
        e.set_proxy("auto")
    plates = os.path.join(library, "mattes", "plates")
    c.expect(r.get("frame") == 0 and r.get("size") == [W, H] and os.path.isdir(plates) and len(os.listdir(plates)) == 1,
             f"a clean plate at frame 0, kept in the library from the original at its size, taken on its half proxy ({r}; {lay.proxy if lay else 'no proxy shown'})")
    m = matte(60)
    k0, k60 = known(0), known(60)
    now_only = (k60 >= 1) & (k0 <= 0)
    then_only = (k0 >= 1) & (k60 <= 0)
    neither = (k0 <= 0) & (k60 <= 0)
    c.expect(float(m[now_only].min()) > 0.99 and float(m[then_only].min()) > 0.99 and float(m[neither].max()) < 0.01,
             "at frame 60 it keeps where the subject is now or was at frame 0, nothing else")
    try:
        e.set_reference_frame(item, sid)
        c.expect(False, "a clean plate for a chroma key refused")
    except EngineError as x:
        c.expect("only a difference key" in str(x) or "no matte source" in str(x), f"a clean plate for a non-difference key refused ({str(x)[:60]})")

    print("== refusals")
    try:
        e.add_matte_source(item, kind="key", centre=[0.5, 0.5])
        c.expect(False, "a key with shape settings refused")
    except EngineError as x:
        c.expect("a key has no centre" in str(x), f"a key with shape settings refused ({str(x)[:60]})")
    e.set_matte_stack(item, [])
    try:
        e.pick_key_colour(item, 60, 60)
        c.expect(False, "the eyedropper on an item with no key refused")
    except EngineError as x:
        c.expect("has no key" in str(x), f"the eyedropper on an item with no key refused ({str(x)[:60]})")

    print("== realtime: five keyed layers")
    key = {"kind": "key", "keyer": "chroma", "colour": SCREEN.tolist(), "tolerance": 0.0, "softness": dist, "grow": -1, "blur": 1.5, "gamma": 1.2}
    tracks = {t["name"]: t["id"] for t in e.timeline(seq)["tracks"]}
    for k in range(2, 6):
        e.edit_source("overwrite", seq, clip, ["V1"], 0, N * F, 0, patch={"V1": tracks[f"V{k}"]})
    tl = e.timeline(seq)
    items = [next(t for t in tl["tracks"] if t["name"] == f"V{k}")["items"][0]["id"] for k in range(1, 6)]
    for k, it in enumerate(items):
        e.set_matte_stack(it, [key])
        e.set_compositing([it], {"scale": 0.5, "position": [(k % 3 - 1) * 600, (k // 3 - 0.5) * 500], "effects": [{"effect": "despill", "channel": 1, "amount": 1.0, "method": 0}]})
    settle(0)
    e.reset_stats()
    e.play()
    time.sleep(3.5)
    s = e.status()
    e.pause()
    p, rs = s.pacer, s.render
    c.expect(p.late_ticks == 0 and p.stale_ticks == 0 and rs.max_composite_us < 41_000,
             f"five keyed, despilled, refined 1080p layers play at 24 fps (late {p.late_ticks}, stale {p.stale_ticks}, longest composite {rs.max_composite_us / 1000:.1f} ms)")

    e.close_project()
    print(f"Key check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
