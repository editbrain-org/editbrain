"""A pass's worker (crates/engine/src/passes.rs; docs/tracking-particles-spec.md): the
engine starts it in the face finder's venv (OpenCV, numpy), tells it what to do in one
line of JSON on stdin, and reads a line of JSON for each frame it works out.

    in:  {"kind", "path", "from", "to", "params", "start": [frame, values...] or null,
          "checkpoint": {"frame", "state"} or null}
    out: {"total": n}, then {"frame": f, "s": [values...]} for each frame, now and then
         {"checkpoint": {"frame": f, "state": ...}}, and {"done": true}; {"error": "..."}
         if it can't go on (what it found before that stands).

Kinds:
- "constant": a test of the machinery: params {"x", "y"} (else the start sample's) at
  confidence 1 on every frame; "delay" seconds a frame; "fail_at" a frame to fail on.
  A checkpoint every 5 frames ({"count"}: frames done in all runs, carried on from the
  checkpoint it was given); "show_count" puts that count after the confidence.
- "point": a point tracker. Params: "x", "y" where the point is on the first frame (else
  the start sample's: where the track already is); "pattern" and "search" the boxes'
  sides as fractions of the picture's height (0.05 and 0.15): what is followed, and how
  far it may move in a frame; "reference" the frame the pattern is taken from (the first
  frame's) and "ref_x", "ref_y" where the point is on it; "offset" [dx, dy] in fractions of the picture (tracking a stand-in pattern
  there, the point written that far from it). Each frame the pattern is looked for in
  the search box (normalized cross-correlation), centered where the point is heading
  (its last move carried on), and refined to a fraction of a pixel; the confidence is
  how well it matched (0 to 1). A frame it can't be read stops it, with what it found.
- "plane": a planar tracker. Params: "corners" [[x, y] * 4] where the plane is on the
  first frame (fractions of the picture, top left first, going round); "base" the
  track's homography at that frame (9 numbers, from the track's reference frame; none:
  the first frame is the reference). Features are found inside the corners and
  followed frame by frame (Lucas-Kanade, each checked by tracking it back); the plane's
  homography from the first frame to each is fitted to them with RANSAC (outliers, a
  hand passing over, left out) and refined by ECC alignment when it can be; features
  found again inside the plane as they run out. Each sample is [h0..h8] from the
  track's reference frame (fractions of the picture), and the confidence (the share of
  features that agreed).
- "stabilize": the camera's motion over the whole picture, for stabilizing
  (docs/compositing-audio-spec.md, step 9). Params: "model" "translation" or
  "similarity" (moved, turned and scaled; the default). Features are found over the
  picture (its edges left out) on each frame and followed to the next (Lucas-Kanade,
  each checked by tracking it back); the step between them is fitted with RANSAC (what
  moves on its own left out) and the steps chained from the first frame. Written as a
  plane track is ([h0..h8] from the first frame, fractions of the picture, and the share
  of features that agreed), so the Tracking panel and anything that follows a plane can
  use it. Forwards only.
"""

import json
import os
import sys
import time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import text as TX  # noqa: E402  (the standard library only)


def say(**kw):
    sys.stdout.write(json.dumps(kw) + "\n")
    sys.stdout.flush()


def frames(job):
    a, b = int(job["from"]), int(job["to"])
    step = 1 if b >= a else -1
    return list(range(a, b + step, step))


def constant(job):
    p = job.get("params") or {}
    start = job.get("start")
    # The x and y given win; else where the track already is on the first frame.
    x, y = (float(p["x"]), float(p["y"])) if "x" in p else (start[1], start[2]) if start else (0.5, 0.5)
    delay = float(p.get("delay", 0))
    fail_at = p.get("fail_at")
    count = ((job.get("checkpoint") or {}).get("state") or {}).get("count", 0)
    todo = frames(job)
    say(total=len(todo))
    for n, f in enumerate(todo):
        if fail_at is not None and f == int(fail_at):
            say(error=f"failed on frame {f}, as asked")  # not text: a check asks for it
            return
        if delay:
            time.sleep(delay)
        count += 1
        say(frame=f, s=[x, y, 1.0] + ([count] if p.get("show_count") else []))
        if (n + 1) % 5 == 0:
            say(checkpoint={"frame": f, "state": {"count": count}})
    say(done=True)


def point(job):
    import cv2
    import numpy as np
    p = job.get("params") or {}
    cap = cv2.VideoCapture(job["path"])
    if not cap.isOpened():
        say(error=f"couldn't open {job['path']}")
        return
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    last_frame = [None]

    def grey(f):
        """The file's frame `f`, gray (read on from the last one when it follows it)."""
        if last_frame[0] != f - 1:
            cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = cap.read()
        last_frame[0] = f if ok else None
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if ok else None

    start = job.get("start")
    off = p.get("offset") or [0.0, 0.0]
    x0, y0 = (float(p["x"]), float(p["y"])) if "x" in p else (start[1], start[2]) if start else (0.5, 0.5)
    # The pattern followed: at the point, or at its stand-in (the point less the offset).
    px, py = (x0 - off[0]) * W, (y0 - off[1]) * H
    half = max(4, int(float(p.get("pattern", 0.05)) * H / 2))
    reach = max(half + 2, int(float(p.get("search", 0.15)) * H / 2))
    todo = frames(job)
    ref_frame = int(p.get("reference", todo[0]))
    ref = grey(ref_frame)
    if ref is None:
        say(error=TX.tr("couldn't read frame {frame}", frame=ref_frame))
        return
    # The pattern taken where the point is on its frame: "ref_x", "ref_y" (the point there)
    # when that isn't the first frame, else the start.
    rx, ry = px, py
    if "ref_x" in p and ref_frame != todo[0]:
        rx, ry = (float(p["ref_x"]) - off[0]) * W, (float(p["ref_y"]) - off[1]) * H

    def patch(img, cx, cy, h):
        x, y = int(round(cx)), int(round(cy))
        if x - h < 0 or y - h < 0 or x + h + 1 > img.shape[1] or y + h + 1 > img.shape[0]:
            return None
        return img[y - h:y + h + 1, x - h:x + h + 1]

    tpl = patch(ref, rx, ry, half)
    if tpl is None:
        say(error=TX.tr("the pattern runs off the picture: move the point in from the edge"))
        return
    say(total=len(todo))
    vx = vy = 0.0
    cx, cy = px, py
    for n, f in enumerate(todo):
        img = grey(f)
        if img is None:
            say(error=TX.tr("couldn't read frame {frame}", frame=f))
            return
        if n == 0 and f == ref_frame:
            conf = 1.0
        else:
            # Looked for round where it is heading, kept inside the picture.
            gx, gy = cx + vx, cy + vy
            x1, y1 = int(max(0, gx - reach)), int(max(0, gy - reach))
            x2, y2 = int(min(img.shape[1], gx + reach + 1)), int(min(img.shape[0], gy + reach + 1))
            win = img[y1:y2, x1:x2]
            if win.shape[0] <= tpl.shape[0] or win.shape[1] <= tpl.shape[1]:
                say(error=TX.tr("lost at frame {frame}: it left the picture", frame=f))
                return
            r = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
            _, best, _, (bx, by) = cv2.minMaxLoc(r)
            # A fraction of a pixel: a parabola through the best and its neighbors.
            dx = dy = 0.0
            if 0 < bx < r.shape[1] - 1:
                a, b, c = r[by, bx - 1], r[by, bx], r[by, bx + 1]
                dx = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
            if 0 < by < r.shape[0] - 1:
                a, b, c = r[by - 1, bx], r[by, bx], r[by + 1, bx]
                dy = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
            nx, ny = x1 + bx + half + float(dx), y1 + by + half + float(dy)
            vx, vy = nx - cx, ny - cy
            cx, cy = nx, ny
            conf = float(max(0.0, min(1.0, best)))
        say(frame=f, s=[round(float(cx) / W + off[0], 6), round(float(cy) / H + off[1], 6), round(conf, 4)])
        if (n + 1) % 25 == 0:
            say(checkpoint={"frame": f, "state": {"x": float(cx) / W, "y": float(cy) / H, "vx": float(vx), "vy": float(vy)}})
    say(done=True)


def plane(job):
    import cv2
    import numpy as np
    p = job.get("params") or {}
    cap = cv2.VideoCapture(job["path"])
    if not cap.isOpened():
        say(error=f"couldn't open {job['path']}")
        return
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    last_frame = [None]

    def grey(f):
        if last_frame[0] != f - 1:
            cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = cap.read()
        last_frame[0] = f if ok else None
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if ok else None

    corners = np.float32([[c[0] * W, c[1] * H] for c in p.get("corners") or []])
    if len(corners) != 4:
        say(error=TX.tr("a plane needs its four corners"))
        return
    S = np.diag([W, H, 1.0])
    Sinv = np.diag([1.0 / W, 1.0 / H, 1.0])
    base = np.array(p["base"], dtype=np.float64).reshape(3, 3) if p.get("base") else np.eye(3)
    todo = frames(job)
    ref = grey(todo[0])
    if ref is None:
        say(error=TX.tr("couldn't read frame {frame}", frame=todo[0]))
        return

    def inside(quad, img):
        m = np.zeros(img.shape, np.uint8)
        cv2.fillConvexPoly(m, quad.astype(np.int32), 255)
        return m

    def find(img, quad):
        pts = cv2.goodFeaturesToTrack(img, maxCorners=300, qualityLevel=0.005, minDistance=5, mask=inside(quad, img))
        return pts.reshape(-1, 2) if pts is not None else np.zeros((0, 2), np.float32)

    ref_pts = find(ref, corners)  # on the first frame
    cur_pts = ref_pts.copy()
    Hcur = np.eye(3)  # first frame -> this frame, in pixels
    prev = ref
    say(total=len(todo))
    lk = dict(winSize=(21, 21), maxLevel=3, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    for n, f in enumerate(todo):
        img = ref if n == 0 else grey(f)
        if img is None:
            say(error=TX.tr("couldn't read frame {frame}", frame=f))
            return
        conf = 1.0
        if n > 0:
            if len(cur_pts) < 8:
                say(error=TX.tr("lost the plane at frame {frame}: too little texture in it", frame=f))
                return
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, img, cur_pts.reshape(-1, 1, 2), None, **lk)
            back, st2, _ = cv2.calcOpticalFlowPyrLK(img, prev, nxt, None, **lk)
            good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back.reshape(-1, 2) - cur_pts, axis=1) < 1.0)
            if good.sum() < 8:
                say(error=TX.tr("lost the plane at frame {frame}", frame=f))
                return
            src, dst = ref_pts[good], nxt.reshape(-1, 2)[good]
            Hn, inl = cv2.findHomography(src, dst, cv2.RANSAC, 2.0)
            if Hn is None:
                say(error=TX.tr("lost the plane at frame {frame}", frame=f))
                return
            if p.get("refine", True):
                # ECC: this frame matched to the first over the plane (the first frame's
                # corners as its mask), from where the features put it.
                try:
                    _, warp = cv2.findTransformECC(ref, img, Hn.astype(np.float32), cv2.MOTION_HOMOGRAPHY,
                                                   (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-6), inside(corners, ref), 3)
                    Hn = warp.astype(np.float64)
                except cv2.error:
                    pass
            conf = float(inl.sum()) / max(1, len(src)) if inl is not None else 0.0
            keep = inl.ravel() == 1 if inl is not None else np.ones(len(src), bool)
            ref_pts, cur_pts = src[keep], dst[keep]
            Hcur = Hn / Hn[2, 2]
            # Running out: found again inside the plane, their first-frame places worked back.
            if len(cur_pts) < 60:
                quad = cv2.perspectiveTransform(corners.reshape(-1, 1, 2), Hcur).reshape(-1, 2)
                fresh = find(img, quad)
                if len(fresh):
                    back_ref = cv2.perspectiveTransform(fresh.reshape(-1, 1, 2), np.linalg.inv(Hcur)).reshape(-1, 2)
                    ref_pts = np.vstack([ref_pts, back_ref]).astype(np.float32)
                    cur_pts = np.vstack([cur_pts, fresh]).astype(np.float32)
            prev = img
        else:
            prev = img
        # From the track's reference frame, in fractions of the picture.
        Hn_frac = Sinv @ Hcur @ S @ base
        Hn_frac = Hn_frac / Hn_frac[2, 2]
        say(frame=f, s=[round(float(v), 9) for v in Hn_frac.ravel()] + [round(conf, 4)])
    say(done=True)


def stabilize(job):
    import cv2
    import numpy as np
    p = job.get("params") or {}
    model = p.get("model", "similarity")
    if model not in ("translation", "similarity"):
        say(error=TX.tr("a stabilize pass's model is translation or similarity, not {model}", model=repr(model)))
        return
    cap = cv2.VideoCapture(job["path"])
    if not cap.isOpened():
        say(error=f"couldn't open {job['path']}")
        return
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    todo = frames(job)
    if len(todo) > 1 and todo[1] < todo[0]:
        say(error=TX.tr("a stabilize pass runs forwards"))
        return
    cap.set(cv2.CAP_PROP_POS_FRAMES, todo[0])
    # The picture less a margin (black edges, burned-in titles at the very edge).
    mx, my = int(W * 0.04), int(H * 0.04)
    mask = np.zeros((H, W), np.uint8)
    mask[my:H - my, mx:W - mx] = 255
    lk = dict(winSize=(21, 21), maxLevel=3, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    S = np.diag([float(W), float(H), 1.0])
    Sinv = np.diag([1.0 / W, 1.0 / H, 1.0])
    M = np.eye(3)  # the first frame's picture -> this frame's, pixels
    prev = None
    say(total=len(todo))
    for f in todo:
        ok, img = cap.read()
        if not ok:
            say(error=TX.tr("couldn't read frame {frame}", frame=f))
            return
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        conf = 1.0
        if prev is not None:
            pts = cv2.goodFeaturesToTrack(prev, maxCorners=500, qualityLevel=0.01, minDistance=12, mask=mask)
            if pts is None or len(pts) < 8:
                say(error=TX.tr("too little detail to follow at frame {frame}", frame=f))
                return
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, pts, None, **lk)
            back, st2, _ = cv2.calcOpticalFlowPyrLK(g, prev, nxt, None, **lk)
            a, b = pts.reshape(-1, 2), nxt.reshape(-1, 2)
            good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back.reshape(-1, 2) - a, axis=1) < 0.5)
            if good.sum() < 8:
                say(error=TX.tr("lost the picture's motion at frame {frame}", frame=f))
                return
            a, b = a[good], b[good]
            step = np.eye(3)
            if model == "translation":
                d = b - a
                med = np.median(d, axis=0)
                inl = np.linalg.norm(d - med, axis=1) < 1.5
                step[:2, 2] = d[inl].mean(axis=0)
                conf = float(inl.mean())
            else:
                A, inl = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=1.0, maxIters=2000, confidence=0.999, refineIters=20)
                if A is None:
                    say(error=TX.tr("lost the picture's motion at frame {frame}", frame=f))
                    return
                step[:2] = A
                conf = float(inl.ravel().mean()) if inl is not None else 0.0
            M = step @ M
        prev = g
        Hf = Sinv @ M @ S
        Hf = Hf / Hf[2, 2]
        say(frame=f, s=[round(float(v), 10) for v in Hf.ravel()] + [round(conf, 4)])
    say(done=True)


KINDS = {"constant": constant, "point": point, "plane": plane, "stabilize": stabilize}


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    job = json.loads(sys.stdin.readline())
    kind = job.get("kind")
    if kind not in KINDS:
        say(error=TX.tr("the {kind} pass isn't built yet", kind=kind))
        return
    try:
        KINDS[kind](job)
    except Exception as e:  # noqa: BLE001 (said to the engine, which keeps what came before)
        say(error=f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
