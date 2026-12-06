"""The media tool's moves, keeping and deleting, through the engine API (docs/media-tool.md,
Moving and Deleting). No window: every step is a command a script could send.

    .venv/bin/python python/media_moves_check.py --dir /tmp/moves

Two media locations of the check's own, A and B, and a library on A of one file made
here (10 s of picture and sound, timecode 01:00:00:00):
- Drives: with A Look only, moving its part is refused naming A; with B Off, refused
  naming B; both Can write, the dry run says what goes and no refusal. Cleared, every
  drive again.
- The media lock: held by another machine, a move is refused naming who and what.
- Moving a part: a big file in the part, the move stopped part way says stopped and
  changes nothing; moved again it carries on and is done: the part's catalog is on B
  with its id, the old folder keeps its catalog put aside and a note, the library is
  listed on B, its media still listed under the same key, and the left-behind folder is
  listed.
- Deleting what a move left: with nobody named as owner, anyone may; the dry run trashes
  nothing, then it goes to the Trash.
- Owners: a new project names its maker; handed to someone else it can't be handed on
  without the production's password, and can with it. A stock library associated with
  that project: its owner may delete it; named as someone else's, refused saying who,
  and allowed with the production's password.
- Keeping footage with handles: a sequence cutting frames 100-148 of the clip directly
  and frames 60-72 through a clip; kept into the stock library with 12 frames of handles:
  one piece, frames 48 to 160, 112 frames long, its timecode 01:00:02:00; once taken in,
  both cuts play from it, each on the same frame; its transcript's words cut to match.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check  # noqa: E402

RATE = (24000, 1001)
F = 705600000 * RATE[1] // RATE[0]  # flicks a frame


def make(path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate={RATE[0]}/{RATE[1]}:duration=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=10", "-timecode", "01:00:00:00",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s24le", "-shortest", path], check=True)


def wait_ingest(e, job, secs=180):
    t0 = time.time()
    while time.time() - t0 < secs:
        j = next((j for j in e.status().ingest if j.job == job["job"] and os.path.realpath(j.library) == os.path.realpath(job["library"])), None)
        if j is not None and j.state not in ("queued", "running"):
            return j
        time.sleep(0.2)
    return None


def refused(f):
    try:
        f()
    except EngineError as ex:
        return str(ex)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    A, B = os.path.join(d, "A"), os.path.join(d, "B")
    os.makedirs(A)
    os.makedirs(B)
    c = Check()
    e = Engine(a.socket)
    names = ("mt_check_A", "mt_check_B")
    try:
        e.close_project()  # a project left open would own the library made below
        e.set_media_location(names[0], A)
        e.set_media_location(names[1], B)
        src = os.path.join(d, "shot.mov")
        make(src)
        lib = os.path.join(A, "Rescue_lib")
        j = wait_ingest(e, e.ingest(lib, [src], transcribe=False)[0])
        c.expect(j is not None and j.state == "done", f"the file ingested ({j.state if j else 'timed out'}: {j.note if j else ''})")
        m = e.list_media(lib)[0]
        key = m.key
        part = next(p for p in e.libraries() if os.path.realpath(p["path"]) == os.path.realpath(lib))
        pid = part["id"]

        print("== drives allowed per job")
        e.set_drive_access({names[0]: "look", names[1]: "write"})
        r = e.move_library_part(pid, names[1], dry_run=True)
        c.expect(any(names[0] in x and "Look only" in x for x in r["refused"]), f"A Look only: refused naming it ({r['refused']})")
        e.set_drive_access({names[0]: "write", names[1]: "off"})
        r = e.move_library_part(pid, names[1], dry_run=True)
        c.expect(any(names[1] in x and "Off" in x for x in r["refused"]), f"B Off: refused naming it ({r['refused']})")
        why = refused(lambda: e.move_library_part(pid, names[1]))
        c.expect(names[1] in why, f"and moving it is refused ({why!r})")
        e.set_drive_access({names[0]: "write", names[1]: "write"})
        r = e.move_library_part(pid, names[1], dry_run=True)
        c.expect(not r["refused"] and r["files"] > 0 and r["bytes"] > 0 and r["to"].startswith(B), f"both Can write: the dry run says what goes ({r})")

        print("== the media lock")
        lock = os.path.join(lib, ".editbrain-media.lock")
        with open(lock, "w", encoding="utf-8") as f:
            json.dump({"machine_id": "another-machine", "machine": "dell", "user": "Sam", "pid": 1, "since": int(time.time()), "beat": 0}, f)
        with open(os.path.join(lib, ".editbrain-media.what"), "w", encoding="utf-8") as f:
            f.write("moved")
        r = e.move_library_part(pid, names[1], dry_run=True)
        c.expect(any("being moved by dell (Sam)" in x for x in r["refused"]), f"held by another machine: refused naming who ({r['refused']})")
        row = next(p for p in e.libraries() if p["id"] == pid)
        c.expect("Sam" in (row.get("held_by") or ""), f"and the library list says who holds it ({row.get('held_by')!r})")
        os.remove(lock)
        os.remove(os.path.join(lib, ".editbrain-media.what"))

        print("== moving a part")
        big = os.path.join(lib, "media", "zz_big.bin")
        with open(big, "wb") as f:
            f.truncate(3 << 30)  # 3 GB of nothing: read and written long enough to stop
        job = e.move_library_part(pid, names[1])["job"]
        time.sleep(0.3)
        e.stop_move(job)
        t0 = time.time()
        while time.time() - t0 < 60:
            mv = next(x for x in e.moves()["moves"] if x["job"] == job)
            if mv["state"] != "copying":
                break
            time.sleep(0.1)
        c.expect(mv["state"] == "stopped" and os.path.isfile(os.path.join(lib, "catalog.db")), f"stopped part way: nothing changes for the part ({mv['state']}, {mv['note']})")
        done_before = mv["files_done"]
        job = e.move_library_part(pid, names[1])["job"]
        t0 = time.time()
        while time.time() - t0 < 300:
            mv = next(x for x in e.moves()["moves"] if x["job"] == job)
            if mv["state"] != "copying":
                break
            time.sleep(0.2)
        c.expect(mv["state"] == "done", f"moved again it carries on, done ({mv['state']}: {mv['note']}; {done_before} files before)")
        to = mv["to"]
        c.expect(os.path.isfile(os.path.join(to, "catalog.db")) and os.path.getsize(os.path.join(to, "media", "zz_big.bin")) == 3 << 30, f"its files and catalog at {to}")
        c.expect(os.path.isfile(os.path.join(lib, "catalog.db.moved")) and os.path.isfile(os.path.join(lib, "MOVED.json")) and not os.path.exists(os.path.join(lib, "catalog.db")),
                 "the old folder keeps its catalog put aside, and a note of where it went")
        time.sleep(1.5)  # the engine's loop forgets where it had the part
        row = next((p for p in e.libraries() if p["id"] == pid), None)
        c.expect(row is not None and os.path.realpath(row["path"]) == os.path.realpath(to) and row["location"] == names[1], f"the part is found on B now ({row and row['path']})")
        got = e.list_media(pid)
        c.expect(len(got) == 1 and got[0].key == key, f"its clip listed under the same key ({[g.key for g in got]})")
        left = e.moves()["left"]
        c.expect(any(os.path.realpath(x["path"]) == os.path.realpath(lib) for x in left), f"the folder left behind is listed ({[x['path'] for x in left]})")

        print("== deleting what a move left")
        os.remove(os.path.join(to, "media", "zz_big.bin"))
        why = refused(lambda: e.delete_left_behind(lib, dry_run=True))
        c.expect("zz_big.bin" in why and os.path.isdir(lib), f"a file it moved missing where it went: refused, kept ({why!r})")
        with open(os.path.join(to, "media", "zz_big.bin"), "wb") as f:
            f.truncate(3 << 30)
        r = e.delete_left_behind(lib, dry_run=True)
        c.expect(not r["trashed"] and "anyone" in r["note"] and os.path.isdir(lib), f"nobody named: anyone may; the dry run trashes nothing ({r['note']})")
        os.remove(os.path.join(lib, "media", "zz_big.bin"))  # not checked there: only where it went
        r = e.delete_left_behind(lib)
        c.expect(r["trashed"] and not os.path.exists(lib), f"then it goes to the Trash ({r['trashed']})")
        os.remove(os.path.join(to, "media", "zz_big.bin"))

        print("== owners")
        proj = os.path.join(d, "Rescue.ebproj")
        e.open_project(proj)
        r = e.set_project_owner("Sam")
        c.expect(r["name"] == "Sam", "a new project: handed to Sam by its maker")
        why = refused(lambda: e.set_project_owner("Alex"))
        c.expect("Sam" in why, f"not its owner now: handing it on is refused naming Sam ({why!r})")
        e.set_ai_policy(level="services", lock="pw-123")
        r = e.set_project_owner("Alex", password="pw-123")
        c.expect(r["name"] == "Alex", "with the production's password it may be")
        stock = e.make_library("B-roll", names[1], projects=[proj])
        row = next(p for p in e.libraries() if p["id"] == stock["library"])
        c.expect(row["stock"] and row["owner"] and row["projects"] == [os.path.realpath(proj)] or row["projects"] == [proj], f"a stock library, owned by its maker, associated with the project ({row['owner']}, {row['projects']})")
        r = e.delete_library(stock["library"], dry_run=True)
        c.expect("own it" in r["note"], f"its owner may delete it ({r['note']})")
        import sqlite3
        con = sqlite3.connect(os.path.join(stock["path"], "catalog.db"))
        con.execute("UPDATE library SET value = 'Somebody Else' WHERE key = 'owner'")
        con.commit()
        con.close()
        time.sleep(1.1)  # the library's glance is kept by the catalog's time
        why = refused(lambda: e.delete_library(stock["library"], dry_run=True))
        c.expect("Somebody Else" in why and "Alex" in why and "password" in why, f"someone else's: refused saying who may ({why!r})")
        r = e.delete_library(stock["library"], dry_run=True, password="pw-123")
        c.expect("password" in r["note"], f"with the production's password, allowed ({r['note']})")

        print("== keeping footage with handles")
        words = {"language": "en", "words": [{"text": w, "start": t, "end": t + 0.3, "p": 0.9} for w, t in (("early", 1.0), ("kept", 3.0), ("later", 8.0))],
                 "sentences": [[0, 2]], "source_hash": m.source_hash}
        tdir = os.path.join(to, "transcripts")
        os.makedirs(tdir, exist_ok=True)
        with open(os.path.join(tdir, f"{m.id}.json"), "w", encoding="utf-8") as f:
            json.dump(words, f)
        seq = e.add_sequence("cut", RATE)
        v1 = e.add_track(seq, "video", "V1")
        direct = e.overwrite(v1, 0, key, 100 * F, 48 * F)
        clip = e.add_clip("shot", key)
        through = e.overwrite(v1, 48 * F, (clip, "V1"), 60 * F, 12 * F)
        r = e.keep_footage(key, stock["library"], handles=12, dry_run=True)
        k = r["kept"][0] if r["kept"] else {}
        c.expect(not r["refused"] and k.get("start") == 48 and k.get("end") == 160, f"one piece, frames 48 to 160 ({r})")
        r = e.keep_footage(key, stock["library"], handles=12)
        t0 = time.time()
        new = None
        while time.time() - t0 < 180 and new is None:
            items = [it for t in e.sequence(seq)["tracks"] for it in t["items"]]
            srcs = [it.get("source", {}) for it in items]
            if any(json.dumps(s).find(key) < 0 and "media" in json.dumps(s) for s in srcs):
                new = items
            time.sleep(0.3)
        pieces = e.list_media(stock["library"])
        c.expect(len(pieces) == 1 and pieces[0].frames == 112, f"taken in: one piece of 112 frames ({[(p.key, p.frames) for p in pieces]})")
        piece = pieces[0].key if pieces else ""
        c.expect(pieces and pieces[0].timecode.startswith("01:00:02:00"), f"its timecode where the piece starts ({pieces[0].timecode if pieces else None})")
        it = next((i for i in (new or []) if i["id"] == direct or i.get("start") == 0), None)
        c.expect(it is not None and piece in json.dumps(it["source"]) and it["source_in"] == 52 * F, f"the direct cut plays the piece, same frame (source in {it and it['source_in'] / F})")
        tracks = e.object(clip)["props"].get("editbrain.tracks", [])
        c.expect(tracks and tracks[0]["media"] == piece and tracks[0].get("offset", 0) == -48 * F, f"the clip plays the piece, its offset back 48 frames ({tracks})")
        tr = os.path.join(next(p["path"] for p in e.libraries() if p["id"] == stock["library"]), "transcripts", f"{piece.rsplit('#', 1)[-1]}.json")
        t = json.load(open(tr, encoding="utf-8")) if os.path.isfile(tr) else {}
        ws = [(w["text"], w["start"]) for w in t.get("words", [])]
        c.expect(ws == [("kept", round(3.0 - 48 * RATE[1] / RATE[0], 3))], f"its transcript's words cut to match ({ws})")
        _ = through
    finally:
        try:
            e.set_drive_access(clear=True)
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        for n in names:
            try:
                e.set_media_location(n, "")
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(d, ignore_errors=True)
    print(f"Media moves check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
