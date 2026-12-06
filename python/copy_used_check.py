"""Copy only what is used check: a project copied with only the media its sequences use,
driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/copy_used_check.py

Two camera files used where they are; two seconds of one cut into a sequence, picture and
sound, the other in no sequence. The cut is blurred and rendered. Over its first second,
a second of a shot with its own transparency (an alpha element beside its picture).

- A dry run says a piece of one goes and the other is left out, and takes far less; the
  render stays behind unless asked for, and a replacement takes it either way.
- The copy: the piece is in the library's folder under the same media id, its catalog
  saying where in the whole it starts; the whole's length is kept; the shot with
  transparency is a piece too, its alpha element cut with it; the clip nothing uses
  is not there; of the proxies, only the chunks holding the piece's frames went.
- With the home away the sequence shows the same pictures and the same sound as at home,
  a frame within the handles is there, and a frame past them is not; the render taken
  along is the sequence's render there, with nothing to render again.
"""

import argparse
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_media import checks_engine_pid, holding  # noqa: E402

ROOT = test_media("copyused")
HOME, DRIVE = "copyused-home", "copyused-drive"
FRAME = 705_600_000 * 1001 // 24000
IN, LEN, HANDLES = 240, 48, 12
# The shot with its own transparency: 96 frames, 24 of them cut in from frame 36.
A_FRAMES, A_IN, A_LEN = 96, 36, 24


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def catalog(lib, sql):
    db = sqlite3.connect(f"file:{os.path.join(lib, 'catalog.db')}?mode=ro", uri=True)
    try:
        return list(db.execute(sql))
    finally:
        db.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default=None)
    ap.add_argument("--dir", default="/tmp/copyused", help="where the check's project file goes")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    shutil.rmtree(ROOT, ignore_errors=True)
    home, drive = os.path.join(ROOT, "home"), os.path.join(ROOT, "drive")
    os.makedirs(os.path.join(home, "src"))
    os.makedirs(drive)
    os.link(test_media("m7s/src/cam.mov"), os.path.join(home, "src", "cam.mov"))
    os.link(test_media("m7s/src/inspec.mov"), os.path.join(home, "src", "spare.mov"))
    e.set_media_location(HOME, home)
    path = os.path.join(a.dir, "Used.ebproj")
    away = os.path.join(a.dir, "home-away")

    def finish(job, wait=120):
        t0 = time.time()
        while time.time() - t0 < wait:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                return r
            time.sleep(0.1)
        return None

    def seen(seq, clip, sound, name):
        """What the sequence shows and plays: its first and last pictures, a picture of the
        clip within the handles, and its sound."""
        out = os.path.join(a.dir, name)
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        r = finish(e.export_frames(sequence=seq, frames=[0, LEN - 1], folder=out))
        h = finish(e.export_frames(clip=clip, frames=[IN - HANDLES + 1], folder=out, name="handle"))
        pictures = {n: hashlib.sha256(open(os.path.join(out, n), "rb").read()).hexdigest() for n in sorted(os.listdir(out))}
        w = None
        t0 = time.time()
        while time.time() - t0 < 60:
            w = e.waveform(0, LEN * FRAME, 400, track=sound, exact=True)
            if not w.pending:
                break
            time.sleep(0.2)
        return (r and r.state, h and h.state, pictures, list(w.min), list(w.max))

    try:
        print("== a project using two seconds of one clip of two")
        e.close_project()
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        shutil.rmtree(os.path.splitext(path)[0] + " Renders", ignore_errors=True)
        shutil.rmtree(away, ignore_errors=True)
        e.open_project(path)
        e.clear_ingested()
        lib = os.path.join(home, "lib")
        jobs = [(j["library"], j["job"]) for j in e.ingest(lib, [os.path.join(home, "src")])]
        t0 = time.perf_counter()
        done = []
        while time.perf_counter() - t0 < 600:
            done = [j for j in e.status().ingest if (j.library, j.job) in jobs and j.state in ("done", "rejected", "failed")]  # a job is numbered in its library
            if len(done) == len(jobs):
                break
            time.sleep(0.2)
        c.expect(len(done) == 2 and all(j.state == "done" for j in done), f"both ingested in place ({[(j.source, j.state, j.note) for j in done]})")
        cam = next(j.key for j in done if j.source.endswith("cam.mov"))
        spare = next(j.key for j in done if j.source.endswith("spare.mov"))
        lib_id, cam_id, spare_id = cam.split("#")[0], int(cam.split("#")[1]), int(spare.split("#")[1])
        clip = e.add_clip("cam", cam)
        e.add_clip("spare", spare)
        seq = e.add_sequence("scene 1")
        v1, a1 = e.add_track(seq, "video", "V1"), e.add_track(seq, "audio", "A1")
        e.overwrite(v1, 0, cam, IN * FRAME, LEN * FRAME)
        e.overwrite(a1, 0, cam, IN * FRAME, LEN * FRAME, channel=0)
        # A shot with its own transparency (a disc that moves), over the first second.
        src = os.path.join(a.dir, "disc.mkv")
        disc = "clip(255*(1-(hypot(X-320-120*sin(N/9),Y-180)-90)/7),0,255)"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s=640x360:r=24000/1001:d={A_FRAMES * 1001 / 24000:.4f},format=yuva420p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='{disc}'",
                        "-frames:v", str(A_FRAMES), "-c:v", "ffv1", "-pix_fmt", "yuva420p", src], check=True)
        got = e.ingest(lib, [src])
        t0 = time.perf_counter()
        shot_job = None
        while time.perf_counter() - t0 < 300:
            shot_job = next((j for j in e.status().ingest if j.job == got[0]["job"] and j.state in ("done", "rejected", "failed")), None)
            if shot_job:
                break
            time.sleep(0.2)
        shot = shot_job.key if shot_job and shot_job.state == "done" else ""
        shot_id = int(shot.split("#")[1]) if shot else 0
        shot_row = catalog(lib, f"SELECT path, alpha_name, frames FROM media WHERE id = {shot_id}")
        c.expect(shot and len(shot_row) == 1 and shot_row[0][1] and shot_row[0][2] == A_FRAMES, f"a shot with its own transparency is ingested, an alpha element beside it ({shot_job and (shot_job.state, shot_job.note)}, {shot_row})")
        shot_rel, shot_alpha = shot_row[0][0], os.path.join(os.path.dirname(shot_row[0][0]), shot_row[0][1])
        v2 = e.add_track(seq, "video", "V2")
        e.overwrite(v2, 0, shot, A_IN * FRAME, A_LEN * FRAME)
        e.save_project()
        # Blurred, so there is something to render, and rendered.
        e.set_compositing(next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")["items"][0]["id"], {"effects": [{"effect": "blur", "radius": 12}]})
        made = [finish(j) for j in e.render_timeline(seq)["jobs"]]

        def bar():
            return [(x["from"], x["to"], x["state"]) for x in e.render_bar(seq)["stretches"]]
        bar_home = bar()
        n_renders = e.render_timeline(seq)["rendered"]  # its render files: one for each stretch of the same layers
        c.expect(made and all(j and j.state == "done" for j in made) and [x[2] for x in bar_home] == ["rendered"], f"at home the sequence is rendered ({bar_home})")
        frames = catalog(lib, f"SELECT frames FROM media WHERE id = {cam_id}")[0][0]
        at_home = seen(seq, clip, a1, "seen-home")
        c.expect(at_home[0] == "done" and at_home[1] == "done" and len(at_home[2]) == 3 and any(at_home[3]) and any(at_home[4]), f"at home it shows and sounds ({at_home[:3]})")

        # A proxy of the whole clip: in chunks of 96 of its frames, a file each.
        want = -(-frames // 96)
        e.make_proxies([cam], specs=["half"])
        t0 = time.perf_counter()
        chunks = []
        while time.perf_counter() - t0 < 600:
            chunks = catalog(lib, "SELECT media_id, start, path FROM proxies ORDER BY media_id, start") if "proxies" in [r[0] for r in catalog(lib, "SELECT name FROM sqlite_master")] else []
            if len(chunks) >= want:
                break
            time.sleep(0.5)
        c.expect(len(chunks) == want, f"a proxy of the whole clip is made ({len(chunks)} chunks of {want})")

        print("== a dry run")
        whole = e.copy_project_out(drive, media=True, travel=True, dry_run=True)
        plan = e.copy_project_out(drive, media=True, travel=True, dry_run=True, used=True, handles=HANDLES)
        c.expect(not plan["refused"] and plan.get("pieces") == 2 and plan.get("left_out") == 1 and plan["bytes"] * 10 < whole["bytes"],
                 f"a piece of each clip played goes and the other is left out, taking far less ({plan.get('pieces')}, {plan.get('left_out')}; {plan['bytes']} of {whole['bytes']} bytes; {plan['refused']})")
        with_renders = e.copy_project_out(drive, media=True, travel=True, dry_run=True, used=True, handles=HANDLES, renders=True)
        c.expect(plan["renders"] > 0 and with_renders["files"] == plan["files"] + n_renders and with_renders["bytes"] == plan["bytes"] + plan["renders"],
                 f"the render stays behind unless asked for: {plan['files']} files without it, {with_renders['files']} with ({plan['renders']} bytes of renders)")
        moving = e.copy_project_out(drive, media=True, travel=False, dry_run=True)
        c.expect(moving["bytes"] == whole["bytes"] + plan["renders"], f"a replacement takes the renders, asked or not ({moving['bytes']} bytes, a travel copy {whole['bytes']})")
        c.expect(os.listdir(drive) == [], "and copies nothing")

        print("== the copy")
        got = e.copy_project_out(drive, media=True, travel=True, used=True, handles=HANDLES, renders=True)
        t0 = time.perf_counter()
        job = {}
        while time.perf_counter() - t0 < 300:
            job = next((x for x in e.project_copies() if x["job"] == got["job"]), {})
            if job.get("state") != "copying":
                break
            time.sleep(0.2)
        c.expect(job.get("state") == "done" and job.get("files_done") == job.get("files"), f"copied in the background ({job})")
        copy = os.path.join(drive, "lib")
        there = os.path.join(drive, "Used.ebproj")
        rel = f"media/{cam_id:05}_cam.mov"
        first = IN - HANDLES
        row = catalog(copy, f"SELECT path, frames, piece_first, piece_sample, length(frame_sizes) / 4 FROM media WHERE id = {cam_id}")
        c.expect(row == [(rel, frames, first, first * 2002, LEN + 2 * HANDLES)],
                 f"its catalog: the same clip at its whole length, its file a piece from frame {first}, {LEN + 2 * HANDLES} frames long ({row})")
        size = os.path.getsize(os.path.join(copy, rel)) if os.path.exists(os.path.join(copy, rel)) else 0
        c.expect(0 < size * 10 < os.path.getsize(test_media("m7s/src/cam.mov")), f"the piece is a small part of the file ({size} bytes)")
        c.expect(catalog(copy, f"SELECT piece_first FROM media WHERE id = {spare_id}") == [(None,)] and sorted(os.listdir(os.path.join(copy, "media"))) == sorted([f"{cam_id:05}_cam.mov", os.path.basename(shot_rel), os.path.basename(shot_alpha)]),
                 f"the clip nothing uses is in the catalog and its file is not there ({sorted(os.listdir(os.path.join(copy, 'media')))})")
        a_first, a_len = A_IN - HANDLES, A_LEN + 2 * HANDLES
        row = catalog(copy, f"SELECT piece_first, length(frame_sizes) / 4, length(alpha_sizes) / 4 FROM media WHERE id = {shot_id}")
        sizes = [(os.path.getsize(os.path.join(copy, r)) if os.path.exists(os.path.join(copy, r)) else 0, os.path.getsize(os.path.join(lib, r))) for r in (shot_rel, shot_alpha)]
        c.expect(row == [(a_first, a_len, a_len)] and all(0 < there_ < home_ * 0.75 for there_, home_ in sizes),
                 f"the shot with transparency is a piece from frame {a_first}, {a_len} frames long, its alpha element cut with it ({row}; picture and alpha {sizes})")
        # The piece's frames lie in two chunks of the whole's proxy.
        last = IN + LEN + HANDLES - 1
        held = [(m, st, pa) for m, st, pa in chunks if m == cam_id and st <= last and st + 96 > first]
        went = catalog(copy, "SELECT media_id, start, path FROM proxies ORDER BY media_id, start")
        files = sorted(os.path.relpath(os.path.join(r, f), copy).replace(os.sep, "/") for r, _, fs in os.walk(os.path.join(copy, "proxies")) for f in fs)  # as the catalog names them
        c.expect(len(held) == 2 and went == held and files == sorted(pa for _, _, pa in held)
                 and all(os.path.getsize(os.path.join(copy, pa)) == os.path.getsize(os.path.join(lib, pa)) for _, _, pa in held),
                 f"of the proxies, the chunks holding the piece's frames went, as they are, and no others ({[(m, st) for m, st, _ in went]}; {len(files)} files of {len(chunks)})")
        c.expect(len(catalog(lib, "SELECT 1 FROM proxies")) == want, "the home's proxies are as they were")
        c.expect(catalog(lib, f"SELECT path, frames FROM media WHERE id = {cam_id}") == [(f"@{HOME}/src/cam.mov", frames)] and "piece_first" not in [r[1] for r in catalog(lib, "PRAGMA table_info(media)")] or catalog(lib, f"SELECT piece_first FROM media WHERE id = {cam_id}") == [(None,)],
                 "the home's catalog is as it was")

        print("== away from home")
        e.set_media_location(DRIVE, drive)
        e.close_project()
        # The library's proxies still being made (its own work, which goes on after the
        # project is closed) keep its catalog and chunks open: on Windows its folder can't
        # be moved till they are done.
        t0 = time.time()
        while time.time() - t0 < 300 and (lambda m: m.queued or m.making)(e.status().proxy_maker):
            time.sleep(0.5)
        try:
            os.rename(home, away)
        except OSError as ex:
            pid = checks_engine_pid()
            held = [os.path.relpath(h, home) for h in holding(pid, home)] if pid else "(the engine's process not found)"
            c.expect(False, f"its home's folder moved away after the project was closed ({ex}; the engine holds {held})")
            raise SystemExit(1)
        try:
            e.open_project(there)
            t0 = time.perf_counter()
            at = None
            while time.perf_counter() - t0 < 20:
                at = {m.key: m.path for m in e.list_media(lib_id)}.get(cam)
                if at and os.path.normpath(at) == os.path.normpath(os.path.join(copy, rel)):  # rel is the catalog's, with "/"
                    break
                time.sleep(0.5)
            c.expect(at and os.path.normpath(at) == os.path.normpath(os.path.join(copy, rel)), f"the clip's file is the piece, by the same key ({at})")
            gone = seen(seq, clip, a1, "seen-away")
            c.expect(gone[0] == "done" and gone[2] == at_home[2], f"the sequence's pictures and one within the handles are the same as at home ({gone[0]}, {gone[1]}; {len(gone[2])} pictures)")
            c.expect(gone[3] == at_home[3] and gone[4] == at_home[4], "its sound is the same as at home")
            again = e.render_timeline(seq)
            c.expect(bar() == bar_home and again["queued"] == 0 and again["rendered"] == n_renders,
                     f"the render taken along is the sequence's render there, over the piece: nothing to render again ({bar()}, {again})")
            out = os.path.join(a.dir, "seen-past")
            shutil.rmtree(out, ignore_errors=True)
            os.makedirs(out)
            try:
                r = finish(e.export_frames(clip=clip, frames=[IN + LEN + HANDLES + 20], folder=out))
                past = r and r.state
            except EngineError as x:
                past = str(x)
            c.expect(past != "done", f"a frame past the handles is not there ({past})")
            e.close_project()
        finally:
            os.rename(away, home)
    finally:
        try:
            e.close_project()
        except EngineError:
            pass
        for name in (HOME, DRIVE):
            try:
                e.set_media_location(name, "")
            except EngineError:
                pass
        shutil.rmtree(ROOT, ignore_errors=True)
        shutil.rmtree(away, ignore_errors=True)
    print(f"Copy used check: {'FAIL (' + str(len(c.fails)) + ')' if c.fails else 'PASS'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
