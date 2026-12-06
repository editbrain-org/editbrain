"""Tracking (item 8, step 2: docs/tracking-particles-spec.md).

    .venv/bin/python python/tracking_check.py --dir /tmp/tracking

A made shot: a textured square moving along a known path over noise (ProRes, 640 x 360,
48 frames), ingested as a clip and loaded in the source monitor.
- The point tracker (the worker alone): the square followed within half a pixel, every
  frame, confident; backwards too.
- The Tracking panel finds the shot under the source playhead (its clip, the file's
  frame). Add a point, then a click on the picture: a point there, drawn on the picture
  (its pattern box, dashed search box). Track forward: the engine tracks it in the
  background, the panel saying so; every frame to the end within half a pixel of the
  square, the confidence graph high.
- Dragged on a frame: the point there where dropped, what was tracked after it tracked
  again from there (moved with it). 1 frame ▶ tracks one frame and steps there. Track
  back from the end fills the start. Rename and delete a point.
- The learned tracker (step 10): with Learned tracker on, the same point followed by
  BootsTAPIR (refined at full size) within a pixel on every frame; a marked card passing
  behind a bar for 8 frames: the pattern tracker stops at the bar, the learned one goes
  on, unsure while it is hidden and within a pixel after; without its tools set up, the panel says how to set
  them up and tracks nothing.
- Planes (step 7): a made shot of a textured plane moving in perspective. Add a plane by
  its four corners, Track forward: every frame's corners within a pixel of the truth.
  Pin a picture to it: a red title on the track above gets its corners keyframed frame
  by frame, and the engine draws it in perspective (red inside the plane, not outside).
- Made inside the plane (step 10): against a stand-in for fal.ai (no key, nothing
  leaves the machine): the shot and the plane's mask uploaded (the mask white inside the
  plane on its first frame, not outside), the price asked of it, the request sent with the
  prompt, the mask and the frames; the shot comes back into the Generated bin, its recipe
  and the plane on it, cut in on the track above. The spend it added is put back.
- The camera (step 10): a made 3D scene (textured planes at several depths, a camera
  sliding and turning). Solve the camera: every frame solved, its turn frame to frame
  within a tenth of a degree of the truth, the Camera track on the clip, the folder's
  files (camera.json, points.ply, solve.json, COLMAP text, Nuke .chan), the reprojection
  error said.
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain import runtime  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402

W, H, N = 640, 360, 48


def tool_home(var, name):
    """A tool's folder as the shell finds it: its variable, else editbrain/<name> in the data folder."""
    return os.environ.get(var) or os.path.join(runtime.data_home(), "editbrain", name)


def truth(f):
    return 100 + f * 6.3, 180 + 60 * math.sin(f / 9)


def make_shot(path):
    rng = np.random.default_rng(7)
    bg = (rng.random((H, W)) * 120).astype(np.uint8)
    pat = (rng.random((24, 24)) * 255).astype(np.uint8)
    ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "24", "-i", "-",
                           "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", path], stdin=subprocess.PIPE)
    for f in range(N):
        img = bg.copy()
        x, y = truth(f)
        xi, yi = int(round(x)) - 12, int(round(y)) - 12
        img[yi:yi + 24, xi:xi + 24] = pat
        ff.stdin.write(img.tobytes())
    ff.stdin.close()
    ff.wait()


def err(s, f):
    x, y = truth(f)
    return math.hypot(s[1] * W - round(x), s[2] * H - round(y))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtTest, QtWidgets

    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import tracking_monitor as TR
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()
    e = Engine(a.socket)
    shot = os.path.join(a.dir, "moving.mov")
    make_shot(shot)

    print("== the point tracker")
    worker = os.environ.get("EDITBRAIN_PASS_WORKER", "").split() or [runtime.venv_python(os.path.join(tool_home("EDITBRAIN_FACES", "faces"), "venv")), os.path.join(HERE, "pass_worker.py")]
    for frm, to in ((0, N - 1), (N - 1, 0)):
        x, y = truth(frm)
        job = {"kind": "point", "path": shot, "from": frm, "to": to, "params": {"x": round(x) / W, "y": round(y) / H, "pattern": 0.07, "search": 0.2}}
        out = subprocess.run(worker, input=json.dumps(job) + "\n", capture_output=True, text=True).stdout
        got = {d["frame"]: [d["frame"]] + d["s"] for d in map(json.loads, out.splitlines()) if "frame" in d}
        worst = max((err(s, f) for f, s in got.items()), default=99)
        c.expect(len(got) == N and worst < 0.5 and min(s[3] for s in got.values()) > 0.9, f"{frm} to {to}: followed within half a pixel ({worst:.3f} px), confident")

    # A project of its own.
    proj = os.path.join(a.dir, "tracking.ebp")
    try:
        e.close_project()
    except Exception:  # noqa: BLE001
        pass
    import shutil
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(proj + ext):
            os.remove(proj + ext)
    shutil.rmtree(os.path.splitext(proj)[0] + " Bins", ignore_errors=True)
    e.open_project(proj)
    library = fresh_library(test_media("tracking-check"))
    saved = e.preferences(LAYOUT)
    jobs = e.ingest(library, [shot], bin="Tracking check")
    t0 = time.time()
    while time.time() - t0 < 60 and not any(o["kind"] == "editbrain.clip" and (o.get("props") or {}).get("editbrain.name", "").startswith("moving")
                                            for o in e.project()["objects"]):
        time.sleep(0.2)
    clip = next(o["id"] for o in e.project()["objects"] if o["kind"] == "editbrain.clip" and (o.get("props") or {}).get("editbrain.name", "").startswith("moving"))
    _ = jobs
    e.set_monitor("source")
    e.play_clip(clip)
    e.pause()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=30):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.02)
        return False

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        e.set_monitor("source")
        e.seek_frame(0)
        A.run(A.Context(sh, None), "window.tracking")
        settle(0.5)
        host = sh.widgets.get("tracking")
        p = host.instance if host is not None else None
        c.expect(p is not None, "Window ▸ Tracking opens it")
        until(lambda: p.shot is not None, 5)
        c.expect(p.shot and p.shot["clip"] == clip and p.shot["frame"] == 0 and p.shot["role"] == "source" and p.shot["last"] == N - 1,
                 f"it finds the shot under the source playhead ({p.shot and {k: p.shot[k] for k in ('clip', 'frame', 'first', 'last')}})")

        print("== a point placed by a click, tracked forward")
        tm = TR.current(sh)
        pic = tm.picture()
        p.add_button.click()
        x0, y0 = truth(0)
        cw, ch = tm.canvas()
        dpr = pic.devicePixelRatioF()
        s = min(pic.width() * dpr / cw, pic.height() * dpr / ch)
        cx, cy = tm.to_canvas_xy(round(x0) / W, round(y0) / H)
        at = QtCore.QPoint(int(((pic.width() * dpr - cw * s) / 2 + cx * s) / dpr), int(((pic.height() * dpr - ch * s) / 2 + cy * s) / dpr))
        QtTest.QTest.mouseClick(pic, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, at)
        settle(0.3)
        t = p.chosen_track()
        c.expect(t is not None and t["name"] == "Point 1" and len(t["samples"]) == 1 and err(t["samples"][0], 0) < 3,
                 f"Add a point, a click on the picture: a point there ({t and t['samples']})")
        c.expect(tm.drawn and sum(1 for m in tm.drawn if "line" in m) >= 8, f"drawn on the picture: its pattern box and dashed search box ({len(tm.drawn or [])} marks)")
        track = t["track"]
        # From where the square really is (a click lands to a pixel or so).
        e.set_property(track, "track.samples", [[0, round(x0) / W, round(y0) / H, 1.0]])
        p.load_tracks()
        p.pattern, p.search = 0.07, 0.2
        p.forward.click()
        until(lambda: p.progress.text() != "", 10)
        c.expect(p.progress.text().startswith(("Tracking", "Tracked")), f"Track forward: tracked in the background, said ({p.progress.text()})")
        until(lambda: p.watching == 0, 60)
        settle(0.5)
        t = e.track(track)
        worst = max(err(s, int(s[0])) for s in t["samples"])
        c.expect(len(t["samples"]) == N and worst < 0.5, f"every frame to the end, within half a pixel of the square ({len(t['samples'])} frames, {worst:.3f} px)")
        c.expect(min(s[3] for s in t["samples"]) > 0.9 and p.progress.text().startswith("Tracked"), f"confident throughout; said done ({p.progress.text()})")

        print("== corrected, a frame, backwards")
        e.seek_frame(10)
        until(lambda: p.shot and p.shot["frame"] == 10, 5)
        x10, y10 = truth(10)
        moved = [round(x10) / W + 0.02, round(y10) / H]
        before = {int(s[0]): s for s in e.track(track)["samples"]}
        p.nudge(track, moved)
        until(lambda: p.watching == 0, 60)
        settle(0.5)
        after = {int(s[0]): s for s in e.track(track)["samples"]}
        c.expect(abs(after[10][1] - moved[0]) < 1e-6 and abs(after[20][1] - before[20][1]) > 0.01 and abs(after[5][1] - before[5][1]) < 1e-9,
                 f"dragged on frame 10: there where dropped, what was after it tracked again from there ({after[20][1] - before[20][1]:+.3f}), before it untouched")
        e.set_property(track, "track.samples", [[f, *before[f][1:]] for f in sorted(before)])
        p.load_tracks()
        p.step_on.click()
        until(lambda: p.watching == 0 and p.shot and p.shot["frame"] == 11, 10)
        c.expect(p.shot and p.shot["frame"] == 11, f"1 frame ▶ tracks a frame and steps there ({p.shot and p.shot['frame']})")
        p.add_point(round(truth(N - 1)[0]) / W, round(truth(N - 1)[1]) / H)
        e.seek_frame(N - 1)
        until(lambda: p.shot and p.shot["frame"] == N - 1, 5)
        second = p.chosen
        e.set_property(second, "track.samples", [[N - 1, round(truth(N - 1)[0]) / W, round(truth(N - 1)[1]) / H, 1.0]])
        p.load_tracks()
        p.back.click()
        until(lambda: p.watching == 0, 60)
        settle(0.5)
        t2 = e.track(second)
        c.expect(len(t2["samples"]) == N and max(err(s, int(s[0])) for s in t2["samples"]) < 0.5, f"Track back from the end fills the start ({len(t2['samples'])} frames)")
        print("== the learned tracker")
        tracker_py = runtime.venv_python(os.path.join(tool_home("EDITBRAIN_TRACKER", "tracker"), "venv"))
        e.seek_frame(0)
        until(lambda: p.shot and p.shot["frame"] == 0, 5)
        e.set_property(second, "track.samples", [[0, round(truth(0)[0]) / W, round(truth(0)[1]) / H, 1.0]])
        p.load_tracks()
        p.choose(second)
        p.learned_toggle.setChecked(True)
        if os.path.exists(tracker_py):
            p.forward.click()
            until(lambda: p.watching == 0, 300)
            settle(0.5)
            t3 = e.track(second)
            worst = max((err(s_, int(s_[0])) for s_ in t3["samples"]), default=99)
            c.expect(len(t3["samples"]) == N and worst < 1.0, f"Learned tracker: every frame within a pixel ({len(t3['samples'])} frames, {worst:.2f} px)")
            occ_avi, occ_mov = os.path.join(a.dir, "behind.avi"), os.path.join(a.dir, "behind.mov")
            subprocess.run([tracker_py, "-c", """
import cv2, numpy as np, sys
W, H, N = 640, 360, 60
rng = np.random.default_rng(3)
bg = cv2.resize(cv2.GaussianBlur((rng.random((H // 8, W // 8, 3)) * 255).astype(np.uint8), (3, 3), 0), (W, H), interpolation=cv2.INTER_CUBIC)
card = np.full((40, 40, 3), 235, np.uint8)
cv2.rectangle(card, (0, 0), (39, 39), (30, 30, 200), 3)
cv2.line(card, (20, 6), (20, 34), (20, 20, 20), 3)
cv2.line(card, (6, 20), (34, 20), (20, 20, 20), 3)
cv2.circle(card, (28, 12), 4, (200, 80, 20), -1)
vw = cv2.VideoWriter(sys.argv[1], cv2.VideoWriter_fourcc(*'MJPG'), 24, (W, H))
for f in range(N):
    img = bg.copy()
    x, y = 120 + 6 * f, 180 + 40 * np.sin(f / 9)
    img[int(round(y)) - 20:int(round(y)) + 20, int(round(x)) - 20:int(round(x)) + 20] = card
    if 25 <= f <= 32:
        img[:, int(x) - 45:int(x) + 45] = (90, 90, 90)
    vw.write(img)
vw.release()
""", occ_avi], check=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", occ_avi, "-c:v", "prores_ks", "-profile:v", "3", occ_mov], check=True)

            def behind(f):
                return 120 + 6 * f, 180 + 40 * math.sin(f / 9)

            def follow(py, script, kind):
                job = {"kind": kind, "path": occ_mov, "from": 0, "to": 59, "params": {"x": behind(0)[0] / 640, "y": behind(0)[1] / 360}}
                out = subprocess.run([py, script], input=json.dumps(job) + "\n", capture_output=True, text=True, timeout=300)
                return {d["frame"]: d["s"] for d in map(json.loads, out.stdout.splitlines()) if "frame" in d}
            pat = follow(runtime.venv_python(os.path.join(tool_home("EDITBRAIN_FACES", "faces"), "venv")), os.path.join(HERE, "pass_worker.py"), "point")
            got = follow(tracker_py, os.path.join(HERE, "tapir_worker.py"), "learned")
            after = max((math.hypot(got[f][0] * 640 - behind(f)[0], got[f][1] * 360 - behind(f)[1]) for f in range(34, 60) if f in got), default=99)
            hidden = max((got[f][2] for f in range(26, 32) if f in got), default=1)
            c.expect(max(pat, default=0) < 34 and len(got) == 60 and after < 1.0 and hidden < 0.2,
                     f"behind a bar: the pattern tracker stops ({len(pat)} frames), the learned one goes on, unsure while hidden ({hidden:.2f}), within a pixel after ({after:.2f} px)")
        else:
            try:
                e.start_pass("learned", clip, 0, N - 1, track=second, params={"x": 0.5, "y": 0.5}, path=p.shot["path"])
                why = ""
            except Exception as ex:  # noqa: BLE001
                why = str(ex)
            got = p.track(1)
            c.expect("scripts/tracker_setup.sh" in why and got is None and p.watching == 0, f"Learned tracker, not set up: says how, tracks nothing ({why[:90]})")
        p.learned_toggle.setChecked(False)
        e.set_property(second, "editbrain.name", "Wheel")
        p.load_tracks()
        c.expect(any("Wheel" in p.list.item(i).text() for i in range(p.list.count())), "a point renamed")
        p.choose(second)
        sh.show_panel("tracking")
        settle(0.2)
        p.list.setFocus()
        settle(0.2)
        QtTest.QTest.keyClick(p.list, QtCore.Qt.Key.Key_Delete)
        settle(0.3)
        c.expect(not any(x["track"] == second for x in p.tracks), "and deleted by the Delete key")

        print("== planes and the corner pin")
        plane_avi = os.path.join(a.dir, "plane.avi")
        plane_mov = os.path.join(a.dir, "plane.mov")
        maker = """
import cv2, numpy as np, math, sys
W, H, N = 640, 360, 36
rng = np.random.default_rng(3)
bg = cv2.GaussianBlur((rng.random((H, W)) * 90).astype(np.uint8), (3, 3), 0)
tex = cv2.GaussianBlur((rng.random((200, 300)) * 255).astype(np.uint8), (3, 3), 0)
src = np.float32([[0, 0], [300, 0], [300, 200], [0, 200]])
def quad(f):
    a = f / N
    cx, cy = 320 + 60 * math.sin(a * 3), 180 + 20 * math.cos(a * 2)
    w, h, sk = 140 + 30 * a, 95, 25 * math.sin(a * 2)
    return np.float32([[cx - w + sk, cy - h], [cx + w + sk, cy - h + 10 * a], [cx + w - sk, cy + h], [cx - w - sk, cy + h - 6 * a]])
vw = cv2.VideoWriter(sys.argv[1], cv2.VideoWriter_fourcc(*'MJPG'), 24, (W, H))
for f in range(N):
    Hm = cv2.getPerspectiveTransform(src, quad(f))
    img = np.where(cv2.warpPerspective(np.full_like(tex, 255), Hm, (W, H)) > 128, cv2.warpPerspective(tex, Hm, (W, H)), bg)
    vw.write(cv2.cvtColor(img, cv2.COLOR_GRAY2BGR))
vw.release()
"""
        subprocess.run([worker[0], "-c", maker, plane_avi], check=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", plane_avi, "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", plane_mov], check=True)

        def pquad(f):
            a_ = f / 36
            cx, cy = 320 + 60 * math.sin(a_ * 3), 180 + 20 * math.cos(a_ * 2)
            w, h, sk = 140 + 30 * a_, 95, 25 * math.sin(a_ * 2)
            return [(cx - w + sk, cy - h), (cx + w + sk, cy - h + 10 * a_), (cx + w - sk, cy + h), (cx - w - sk, cy + h - 6 * a_)]
        e.ingest(library, [plane_mov], bin="Tracking check")
        t0 = time.time()
        while time.time() - t0 < 60 and not any(o["kind"] == "editbrain.clip" and (o.get("props") or {}).get("editbrain.name", "").startswith("plane") for o in e.project()["objects"]):
            time.sleep(0.2)
        pclip = next(o["id"] for o in e.project()["objects"] if o["kind"] == "editbrain.clip" and (o.get("props") or {}).get("editbrain.name", "").startswith("plane"))
        red = {"name": "Red", "layers": [{"type": "shape", "id": "r", "shape": "rect", "geometry": {"size": [3.0, 1.0]}, "fill": "#ff0000"}]}
        rclip = e.make_title("Red", doc=red, length=36 * 29400000)["clip"]
        pseq = e.add_sequence("plane", (24, 1), size=(640, 360))
        e.add_track(pseq, "video", "V1")
        v2 = e.add_track(pseq, "video", "V2")
        e.edit_source("overwrite", pseq, pclip, ["V1"], 0, 36 * 29400000, 0)
        e.edit_source("overwrite", pseq, rclip, ["V1"], 0, 36 * 29400000, 0, patch={"V1": v2})
        e.set_monitor("record")
        e.play_sequence(pseq)
        e.pause()
        e.seek_frame(0)
        p.seen = None
        until(lambda: p.shot is not None and p.shot["clip"] == pclip, 8)
        c.expect(p.shot and p.shot["clip"] == pclip, "the shot found under a title on the track above")
        q0 = pquad(0)
        plane_id = p.add_plane([(x / W, y / H) for x, y in q0])
        p.forward.click()
        until(lambda: p.watching != 0, 3)
        until(lambda: p.watching == 0, 60)
        settle(0.5)
        p.load_tracks()
        tp = next(x for x in p.tracks if x["track"] == plane_id)
        worst = 0.0
        for s_ in tp["samples"]:
            cs = p.corners_at(tp, int(s_[0]))
            worst = max(worst, max(math.hypot(cx * W - tx, cy * H - ty) for (cx, cy), (tx, ty) in zip(cs, pquad(int(s_[0])))))
        c.expect(len(tp["samples"]) == 36 and worst < 1.0, f"Add a plane, Track forward: every frame's corners within a pixel of the truth ({len(tp['samples'])} frames, {worst:.2f} px)")
        p.choose(plane_id)
        pinned = p.pin()
        settle(0.3)
        keys = ((next(it for tr in e.timeline(pseq)["tracks"] for it in tr.get("items") or [] if it["id"] == pinned).get("props") or {}).get("editbrain.keys") or {}).get("corners") or []
        c.expect(len(keys) == 36 and len(keys[0]["v"]) == 8, f"Pin a picture to it: the title's corners keyframed frame by frame ({len(keys)} keys)")
        e.seek_frame(20)
        e.seek_frame(19)
        settle(0.6)
        px = np.frombuffer(e.read_pixels(0, 0, 640, 360, originals=True), np.float32).reshape(360, 640, 4)
        qq = pquad(19)
        cx_, cy_ = sum(x for x, _ in qq) / 4, sum(y for _, y in qq) / 4
        inside_red = px[int(cy_), int(cx_), 0] > 0.8 and px[int(cy_), int(cx_), 1] < 0.2
        outside = px[10, 10]
        c.expect(inside_red and not (outside[0] > 0.8 and outside[1] < 0.2), f"drawn in perspective: red inside the plane, not outside ({px[int(cy_), int(cx_), :3]}, {outside[:3]})")

        print("== made inside the plane")
        # The service stood in for (gen_stand_ins.py), where the suite told the engine's
        # worker to ask: fal.ai's storage, its price by the second and its queue.
        import gen_stand_ins as GSI
        made_clip = os.path.join(a.dir, "inside-made.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x360:r=24:d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p", made_clip], check=True)
        stand, srv = GSI.services(made_clip)
        stand.fal_unit = 0.08
        spent_back = CM.preferences_kept(e, "gen.spent")
        try:
            p.choose(plane_id)
            e.play_sequence(pseq)
            e.pause()
            e.seek_frame(0)
            p.seen = None
            until(lambda: p.shot is not None and p.shot["clip"] == pclip, 8)
            job = p.make_inside("a red poster", agreed=True)
            until(lambda: p.inside_job is None, 180)
            asked = (stand.submitted[-1]["body"] if stand.submitted else {})
            c.expect(job and job.get("clip") and asked.get("prompt") == "a red poster" and asked.get("mask_video_url", "").endswith("mask.mp4")
                     and asked.get("video_url", "").endswith("shot.mp4") and asked.get("num_frames") == 81 and asked.get("frames_per_second") == 16,
                     f"sent: the prompt, the shot and its mask, 81 frames at 16 ({ {k: v for k, v in asked.items() if k != 'prompt'} }, {p.progress.text()})")
            mpath = os.path.join(a.dir, "mask-sent.mp4")
            with open(mpath, "wb") as fh:
                fh.write(stand.uploads.get("mask.mp4", (b"",))[0])
            mw, mh = 640, 360
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mpath, "-frames:v", "1", "-vf", f"scale={mw}:{mh}", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
            m0 = np.frombuffer(raw, np.uint8).reshape(mh, mw) if len(raw) == mw * mh else np.zeros((mh, mw), np.uint8)
            cx_m = sum(x for x, _ in q0) / 4 / W
            cy_m = sum(y for _, y in q0) / 4 / H
            c.expect(m0[int(cy_m * mh), int(cx_m * mw)] > 200 and m0[2, 2] < 50, f"its mask white inside the plane, black outside ({m0[int(cy_m * mh), int(cx_m * mw)]}, {m0[2, 2]})")
            props = next((o.get("props") or {} for o in e.objects(ids=[job["clip"]])), {}) if job and job.get("clip") else {}
            ins = props.get("gen.inside") or {}
            c.expect(props.get("gen.workflow") == "fal_wan_vace_inside" and ins.get("plane") == plane_id and abs((props.get("gen.cost_usd") or 0) - 0.405) < 1e-6,
                     f"in the Generated bin, its recipe, the plane and the price on it ({props.get('gen.workflow')}, {ins}, {props.get('gen.cost_usd')})")
            on_v2 = [it for tr in e.timeline(pseq)["tracks"] if tr.get("name") == "V2" for it in tr.get("items") or [] if ((it.get("source") or {}).get("Clip") or {}).get("clip") == job.get("clip")] if job else []
            c.expect(bool(on_v2) and on_v2[0]["start"] == 0 and "cut in on V2" in p.progress.text(), f"cut in on the track above the shot ({p.progress.text()})")
        finally:
            spent_back.put_back()
            srv.shutdown()

        print("== the camera")
        solve_py = runtime.venv_python(os.path.join(tool_home("EDITBRAIN_SOLVE", "solve"), "venv"))
        scene_avi, scene_mov = os.path.join(a.dir, "scene.avi"), os.path.join(a.dir, "scene.mov")
        scene = """
import cv2, numpy as np, math, sys
W, H, N, f = 960, 540, 40, 700.0
K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]])
rng = np.random.default_rng(5)
def tex():
    return cv2.cvtColor(cv2.GaussianBlur((rng.random((512, 512)) * 255).astype(np.uint8), (5, 5), 0), cv2.COLOR_GRAY2BGR)
planes = [(np.array([[-6, 2, 4], [6, 2, 4], [6, 2, 18], [-6, 2, 18]], float), tex()), (np.array([[-8, -6, 18], [8, -6, 18], [8, 2, 18], [-8, 2, 18]], float), tex()),
          (np.array([[-2.5, -1, 8], [-0.5, -1, 8], [-0.5, 2, 8], [-2.5, 2, 8]], float), tex()), (np.array([[1, -2, 11], [3.5, -2, 11], [3.5, 2, 11], [1, 2, 11]], float), tex())]
def pose(i):
    a = math.radians(-6 + 12 * i / N)
    R = np.array([[math.cos(a), 0, -math.sin(a)], [0, 1, 0], [math.sin(a), 0, math.cos(a)]])
    return R, -R @ np.array([-2 + 4 * i / N, -0.3 * math.sin(i / 8), 0])
vw = cv2.VideoWriter(sys.argv[1], cv2.VideoWriter_fourcc(*'MJPG'), 24, (W, H))
for i in range(N):
    R, t = pose(i)
    img = np.zeros((H, W, 3), np.uint8)
    for corners, tx in sorted(planes, key=lambda p: -p[0][:, 2].mean()):
        uv = (K @ ((R @ corners.T).T + t).T).T
        Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [511, 0], [511, 511], [0, 511]]), np.float32(uv[:, :2] / uv[:, 2:3]))
        m = cv2.warpPerspective(np.full((512, 512), 255, np.uint8), Hm, (W, H)) > 128
        img[m] = cv2.warpPerspective(tx, Hm, (W, H))[m]
    vw.write(img)
vw.release()
"""
        subprocess.run([solve_py, "-c", scene, scene_avi], check=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", scene_avi, "-c:v", "prores_ks", "-profile:v", "3", scene_mov], check=True)

        def spose(i):
            a_ = math.radians(-6 + 12 * i / 40)
            return np.array([[math.cos(a_), 0, -math.sin(a_)], [0, 1, 0], [math.sin(a_), 0, math.cos(a_)]])
        e.ingest(library, [scene_mov], bin="Tracking check")
        t0 = time.time()
        while time.time() - t0 < 60 and not any(o["kind"] == "editbrain.clip" and (o.get("props") or {}).get("editbrain.name", "").startswith("scene") for o in e.project()["objects"]):
            time.sleep(0.2)
        sclip = next(o["id"] for o in e.project()["objects"] if o["kind"] == "editbrain.clip" and (o.get("props") or {}).get("editbrain.name", "").startswith("scene"))
        e.set_monitor("source")
        e.play_clip(sclip)
        e.pause()
        e.seek_frame(0)
        p.seen = None
        until(lambda: p.shot is not None and p.shot["clip"] == sclip, 8)
        pid = p.solve()
        until(lambda: p.watching == 0, 300)
        settle(0.5)
        cam = next((x for x in e.project()["annotations"] if x["target"] == sclip and x["kind"] == "track.camera"), None)
        rows = e.track(cam["id"])["samples"] if cam else []

        def rel(ra, rb):
            rr = rb @ ra.T
            return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(rr) - 1) / 2))))
        errs = [abs(rel(np.array(x[5:14]).reshape(3, 3), np.array(y[5:14]).reshape(3, 3)) - rel(spose(int(x[0])), spose(int(y[0])))) for x, y in zip(rows, rows[1:])]
        c.expect(pid and len(rows) == 40 and errs and max(errs) < 0.1, f"Solve the camera: every frame, its turn within a tenth of a degree ({len(rows)} frames, {max(errs) if errs else 0:.3f} deg)")
        files = sorted(os.listdir(p.solved_dir)) if p.solved_dir and os.path.isdir(p.solved_dir) else []
        c.expect({"camera.json", "points.ply", "solve.json", "camera.chan", "colmap"} <= set(files) and "reprojection error" in p.progress.text(),
                 f"its folder's files, the error said ({files}, {p.progress.text()})")
        # A solve stopped: whatever it had made to work in is gone, even when the worker
        # is ended before it can clear up itself (the engine clears it).
        work = os.path.join(p.solved_dir, "work")
        os.makedirs(os.path.join(work, "frames"), exist_ok=True)
        open(os.path.join(work, "frames", "left.png"), "w").close()
        pid2 = p.solve()
        e.stop_pass(pid2)
        settle(0.3)
        c.expect(pid2 and not os.path.exists(work), f"a solve stopped leaves no work folder behind ({sorted(os.listdir(p.solved_dir))})")
        c.expect({"camera.json", "points.ply"} <= set(os.listdir(p.solved_dir)), "and the solve made before is still there")
    finally:
        if sh is not None:
            try:
                sh.quit()
            except Exception:  # noqa: BLE001
                pass
        if saved.get(LAYOUT) is not None:
            e.set_preference(LAYOUT, saved[LAYOUT])
        try:
            e.set_monitor("record")  # as the next check expects to find it (the engine is shared)
        except Exception:  # noqa: BLE001
            pass
    print(f"Tracking check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
