"""The 3D camera solve (docs/tracking-particles-spec.md, step 10): a shot's camera worked
out from its frames with COLMAP (pycolmap, in its own venv: scripts/solve_setup.sh;
GLOMAP's global mapper is part of COLMAP 4). The engine runs it as a pass ("solve"):
one line of JSON on stdin, lines of JSON back.

    in:  {"kind": "solve", "path", "from", "to", "params": {"out": the sidecar folder,
          "step": every how many frames (1), "scale": 0.5 (frames read at half size:
          SIFT is scale-invariant), "masks": a folder of PNGs named by frame (12.png or
          000012.png), white where things move (left out of the solve), "most": 400 frames}}
    out: {"note": what it is doing}, {"total": n}, then {"frame": f, "s": [fx, fy, cx, cy,
          r00..r22, tx, ty, tz, error]} for each solved frame (the camera at full size;
          r and t world to camera, COLMAP's axes: x right, y down, z forward), {"done"}.

The sidecar folder holds camera.json (each frame's intrinsics, the model's own params
with them, all at full size, and 4x4 extrinsics), points.ply (the sparse points),
solve.json (the reprojection error, frames solved, the versions, the scale, and the job
with its file and folders by name only: no place on this machine), colmap/ (COLMAP text: cameras, images, points3D, which Blender's
photogrammetry importers read) and camera.chan (Nuke: a line a frame, translate, rotate
ZXY in degrees, vertical field of view). The solve is scale-free: units are its own.
"""

import json
import math
import os
import shutil
import subprocess
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import text as TX  # noqa: E402  (the standard library only)


def say(**kw):
    sys.stdout.write(json.dumps(kw) + "\n")
    sys.stdout.flush()


def euler_zxy(R):
    """Nuke's rotate (degrees) for rotation matrix R, its order ZXY: R = Rz Rx Ry ... read
    as the angles about x, y, z."""
    # R = Ry(y) Rx(x) Rz(z) applied in Z, X, Y order (Nuke's ZXY).
    x = math.asin(max(-1.0, min(1.0, -R[1][2])))
    if abs(math.cos(x)) > 1e-6:
        y = math.atan2(R[0][2], R[2][2])
        z = math.atan2(R[1][0], R[1][1])
    else:
        y = math.atan2(-R[2][0], R[0][0])
        z = 0.0
    return [math.degrees(x), math.degrees(y), math.degrees(z)]


def map_from(db, tdb, images, sparse, focal):
    """The global mapper on a copy of database `db` whose camera starts at lens `focal`,
    into folder `sparse` (one numbered folder for each model). Run in a process of its
    own. (True, "") or (False, why)."""
    import pycolmap
    try:
        with_parent()
        shutil.copy(db, tdb)
        d = pycolmap.Database.open(tdb)
        for c in d.read_all_cameras():
            ps = list(c.params)
            ps[0] = focal
            c.params = ps
            d.update_camera(c)
        d.close()
        os.makedirs(sparse, exist_ok=True)
        opts = pycolmap.GlobalPipelineOptions()
        opts.num_threads = max(1, (os.cpu_count() or 3) // 3)  # three of them at once
        got = pycolmap.global_mapping(tdb, images, sparse, opts)
        for i, r in got.items():  # written whatever the version does by itself
            out = os.path.join(sparse, str(i))
            os.makedirs(out, exist_ok=True)
            r.write(out)
        return True, ""
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def with_parent():
    """This process ends when the one that started it does (Linux): a solve stopped by
    the engine is killed outright, and its mappers must not carry on without it."""
    if not sys.platform.startswith("linux"):
        return
    try:
        import ctypes
        import signal
        parent = os.getppid()
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
        if os.getppid() != parent:  # gone in between
            os._exit(1)
    except Exception:  # noqa: BLE001  (no prctl here: as it was)
        pass


def one_at_a_time(fn, calls):
    """`fn` run for each of `calls` (argument tuples) at once, each in a process of its
    own with nothing shared: one that dies (a crash inside COLMAP) fails alone, as
    (False, why), and the others' answers stand."""
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    ctx = multiprocessing.get_context("spawn")
    pools = [ProcessPoolExecutor(1, mp_context=ctx) for _ in calls]
    try:
        futures = [pool.submit(fn, *c) for pool, c in zip(pools, calls)]
        done = []
        for f in futures:
            try:
                done.append(f.result())
            except Exception as e:  # noqa: BLE001  (BrokenProcessPool: its process died)
                done.append((False, TX.tr("its process died ({why})", why=type(e).__name__)))
        return done
    finally:
        for pool in pools:
            pool.shutdown(wait=False, cancel_futures=True)


def told(job):
    """The job as solve.json keeps it: no place on this machine in it (the media's file
    and the folders by name only; the sidecar is found from its clip)."""
    j = dict(job)
    j["path"] = os.path.basename(str(job.get("path", "")))
    if isinstance(job.get("params"), dict):
        j["params"] = {k: (os.path.basename(str(v).rstrip("/\\")) if k in ("out", "masks") and v else v) for k, v in job["params"].items()}
    return j


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    job = json.loads(sys.stdin.readline())
    p = job.get("params") or {}
    out = p.get("out") or os.path.join(os.path.dirname(job["path"]), "solve")
    work = os.path.join(out, "work")
    # Stopped by the engine (asked to end, then killed a second later): ended as an
    # exception, so the work folder goes below.
    import signal

    def ended(*_):
        raise SystemExit(1)
    signal.signal(signal.SIGTERM, ended)
    try:
        solve(job, p, out, work)
    finally:  # whatever became of it, the frames and databases it worked in go
        shutil.rmtree(work, ignore_errors=True)


def solve(job, p, out, work):
    import numpy as np
    import pycolmap
    if os.environ.get("EDITBRAIN_SOLVE_SEED"):  # tests: the features' and matches' chance fixed
        pycolmap.set_random_seed(int(os.environ["EDITBRAIN_SOLVE_SEED"]))
    path, a, b = job["path"], int(job["from"]), int(job["to"])
    lo, hi = min(a, b), max(a, b)
    step = max(1, int(p.get("step", 1)))
    most = int(p.get("most", 400))
    if (hi - lo) // step + 1 > most:
        step = (hi - lo) // most + 1
    scale = float(p.get("scale", 0.5))
    shutil.rmtree(work, ignore_errors=True)
    images = os.path.join(work, "images")
    os.makedirs(images, exist_ok=True)
    frames = list(range(lo, hi + 1, step))
    say(note=f"reading {len(frames)} frames")
    sel = "+".join(f"eq(n\\,{f})" for f in frames)
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", path, "-vf", f"select='{sel}',scale=iw*{scale}:-2", "-fps_mode", "passthrough",
                        "-q:v", "2", os.path.join(images, "f%06d.jpg")], capture_output=True, text=True)
    made = sorted(os.listdir(images))
    if r.returncode != 0 or len(made) != len(frames):
        say(error=TX.tr("couldn't read the frames ({made} of {frames}): {why}", made=len(made), frames=len(frames), why=r.stderr.strip()[-200:]))
        return
    # Named by the file's frame, so what COLMAP says is about that frame.
    names = {}
    for k, f in enumerate(frames):
        name = f"{f:06d}.jpg"
        os.replace(os.path.join(images, made[k]), os.path.join(images, name))
        names[name] = f
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "SIMPLE_RADIAL"
    masks = p.get("masks")
    if masks and os.path.isdir(masks):
        # COLMAP leaves out features where a mask is black; ours are white where things
        # move: inverted, at the frames' size, named <image>.png.
        import cv2
        mdir = os.path.join(work, "masks")
        os.makedirs(mdir, exist_ok=True)
        for name, f in names.items():
            # Named by frame, with or without leading zeros (12.png, 000012.png).
            src = next((s for s in (os.path.join(masks, f"{f}.png"), os.path.join(masks, f"{f:06d}.png")) if os.path.exists(s)), None)
            m = cv2.imread(src, cv2.IMREAD_GRAYSCALE) if src else None
            if m is None:  # none for this frame, or one that can't be read: the frame solved unmasked
                if src:
                    say(note=TX.tr("the mask for frame {frame} couldn't be read: that frame is solved without it", frame=f))
                continue
            h, w = cv2.imread(os.path.join(images, name)).shape[:2]
            cv2.imwrite(os.path.join(mdir, name + ".png"), 255 - cv2.resize(m, (w, h)))
        reader.mask_path = mdir
    db = os.path.join(work, "database.db")
    say(note=TX.tr("finding features"), total=len(frames))
    pycolmap.extract_features(db, images, camera_mode=pycolmap.CameraMode.SINGLE, reader_options=reader)
    say(note=TX.tr("matching them frame to frame"))
    pair = pycolmap.SequentialPairingOptions()
    pair.overlap = 10
    pycolmap.match_sequential(db, pairing_options=pair)
    # The global mapper refines the lens from where it starts and can stay near a wrong
    # one: from COLMAP's guess (1.2 x the frame's width) it kept a 700 px lens at about
    # 1,000 in 3 of 40 solves of the tracking check's shot (and 5 of 6 for some matches),
    # turning each frame 2 degrees wrong. So it is solved from three starting lenses, wide
    # to long, and the solve kept is the one with the most frames, then the least
    # reprojection error: a wrong lens always left more (0.19-0.27 px against 0.16).
    d = pycolmap.Database.open(db)
    try:
        cams = d.read_all_cameras()
    finally:
        d.close()
    if not cams:
        say(error=TX.tr("couldn't solve the camera: no features were found in its frames"))
        return
    width = max(cams[0].width, 1)
    # Each in a process of its own: two global mappers on threads of one process spoiled
    # each other (a wide lens solved nothing at all).
    say(note=TX.tr("solving (global mapper, from three starting lenses at once)"))
    starts = [(os.path.join(work, f"start{n}.db"), images, os.path.join(work, f"sparse{n}"), factor * width) for n, factor in enumerate((0.7, 1.2, 2.0))]
    done = one_at_a_time(map_from, [(db, *st) for st in starts])
    tries = []
    for n, (ok, why) in enumerate(done):
        if not ok:
            say(note=TX.tr("the global mapper failed from lens {lens} ({why})", lens=n + 1, why=why))
            continue
        sparse = starts[n][2]
        subs = sorted(d for d in os.listdir(sparse) if os.path.isdir(os.path.join(sparse, d)))
        recs = [pycolmap.Reconstruction(os.path.join(sparse, d)) for d in subs]
        if recs:
            r = max(recs, key=lambda r: r.num_reg_images())
            tries.append((r.num_reg_images(), -r.compute_mean_reprojection_error(), n, r))
    if not tries:
        say(note=TX.tr("the global mapper solved nothing: solving frame by frame instead"))
        sparse = os.path.join(work, "sparse")
        os.makedirs(sparse, exist_ok=True)
        recs = pycolmap.incremental_mapping(db, images, sparse)
        if recs:
            r = max(recs.values(), key=lambda r: r.num_reg_images())
            tries.append((r.num_reg_images(), -r.compute_mean_reprojection_error(), 3, r))
    if not tries:
        say(error=TX.tr("couldn't solve the camera: too little texture, or the camera only turned (no parallax)"))
        return
    rec = max(tries, key=lambda t: t[:2])[3]
    err = rec.compute_mean_reprojection_error()
    cam = next(iter(rec.cameras.values()))
    k = 1.0 / scale
    f_px, cx, cy = cam.params[0] * k, cam.params[1] * k, cam.params[2] * k
    W, H = int(cam.width * k), int(cam.height * k)
    # The model's own values at full size too, as fx, fy, cx and cy are: lengths in
    # pixels scaled, its distortion terms (numbers without a unit) as they are.
    try:
        lengths = {*cam.focal_length_idxs(), *cam.principal_point_idxs()}
    except Exception:  # noqa: BLE001  (a pycolmap without them: SIMPLE_RADIAL's f, cx, cy)
        lengths = {0, 1, 2}
    full_params = [float(v) * (k if i in lengths else 1.0) for i, v in enumerate(cam.params)]
    rows = {}
    for img in rec.images.values():
        if not img.has_pose:
            continue
        f = names.get(img.name)
        if f is None:
            continue
        pose = img.cam_from_world() if callable(getattr(img, "cam_from_world", None)) else img.cam_from_world
        R = np.array(pose.rotation.matrix())
        t = np.array(pose.translation)
        rows[f] = (R, t)
    os.makedirs(out, exist_ok=True)
    cameras = {}
    chan = []
    for f in sorted(rows):
        R, t = rows[f]
        ext = np.eye(4)
        ext[:3, :3], ext[:3, 3] = R, t
        cameras[str(f)] = {"fx": f_px, "fy": f_px, "cx": cx, "cy": cy, "model": cam.model.name if hasattr(cam.model, "name") else str(cam.model),
                           "params": full_params, "extrinsics": ext.tolist()}
        # Nuke: the camera's place and turn in the world, its axes y up and looking down -z.
        C = -R.T @ t
        Rn = R.T @ np.diag([1.0, -1.0, -1.0])
        fov = math.degrees(2 * math.atan(H / (2 * f_px)))
        chan.append(" ".join(f"{v:.6f}" for v in [f, *C, *euler_zxy(Rn.tolist()), fov]))
        say(frame=f, s=[f_px, f_px, cx, cy, *R.ravel().tolist(), *t.tolist(), err])
    with open(os.path.join(out, "camera.json"), "w", encoding="utf-8") as fh:
        json.dump({"size": [W, H], "frames": cameras}, fh, indent=1)
    rec.export_PLY(os.path.join(out, "points.ply"))
    tdir = os.path.join(out, "colmap")
    os.makedirs(tdir, exist_ok=True)
    rec.write_text(tdir)
    with open(os.path.join(out, "camera.chan"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(chan) + "\n")
    with open(os.path.join(out, "solve.json"), "w", encoding="utf-8") as fh:
        json.dump({"reprojection_error_px": err * k, "frames": len(frames), "solved": len(rows), "points": rec.num_points3D(),
                   "colmap": pycolmap.__version__, "scale": scale, "step": step, "from": lo, "to": hi,
                   "masked": bool(masks), "job": told(job)}, fh, indent=1)
    say(done=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        say(error=f"{type(e).__name__}: {e}")
