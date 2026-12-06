"""Copy project and media check: a project copied to another folder with its media, driven
only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/copy_project_check.py

A camera file linked into a folder made a media location and ingested in place (used
where it is, outside its library's folder), a clip of it cut into a sequence.

- A dry run says what the copy takes and changes nothing.
- A travel copy: the project file, the library's folder and the file used outside it,
  copied in as the library's own; the same library id and media ids; its catalog says
  it is a copy; the home's catalog untouched. The copied project versions up, its
  sequences then recorded as its originals.
- With the home away the copied project opens and its clip's file is found in the copy;
  with the home back it is found at home again.
- With both connected, a file taken from the home plays from the copy, its clip online,
  and from the home again when it is put back.
- Brought back: read first, it says what would come and changes nothing; brought, the
  sequence changed away is a new version beside the one at home, what was made away is
  here, a clip renamed away has its name, the bin made away is marked; one undo step;
  read again there is nothing more.
- Media ingested away goes into a part of its own on the travel drive; the read says
  where it is, and moved home its clip plays from home, the travel drive's files left.
- Renders made away, in a project with a library of its own: the read names the part
  they are in though no media was ingested there, and moved home the version brought
  back plays its render with nothing to render again.
- A travel copy copied there again is brought up to date: refused while it holds work
  not brought back; then its project replaced with the one at home (the one there to
  the trash), only new media copied, and what is done on that trip brought back by itself.
- A render asked of a sequence whose library is in no media location is refused,
  naming the library, not answered with nothing queued.
- Without media only the project goes; a replacement
  says nothing of being a copy and doesn't version up.
"""

import argparse
import os
import shutil
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import empty_trashed, outside_folder, trash_now, trashed_said
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
SOURCE2 = test_media("m7s/src/inspec.mov")
ROOT = test_media("copyproject")
HOME, DRIVE = "copyproject-home", "copyproject-drive"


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
    ap.add_argument("--dir", default="/tmp/copyproject", help="where the check's project file goes")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    shutil.rmtree(ROOT, ignore_errors=True)
    home, drive = os.path.join(ROOT, "home"), os.path.join(ROOT, "drive")
    os.makedirs(os.path.join(home, "src"))
    for d in ("drive", "drive2", "drive3"):
        os.makedirs(os.path.join(ROOT, d))
    os.link(SOURCE, os.path.join(home, "src", "cam.mov"))
    e.set_media_location(HOME, home)
    path = os.path.join(a.dir, "Trip.ebproj")
    try:
        print("== a project whose media is used where it is")
        e.close_project()
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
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
        c.expect(len(done) == 1 and done[0].state == "done", f"ingested in place ({[(j.source, j.state, j.note) for j in done]})")
        key = done[0].key
        lib_id, media_id = key.split("#")[0], int(key.split("#")[1])
        clip = e.add_clip("cam", key)
        seq = e.add_sequence("scene 1")
        e.save_project()
        kept_home = catalog(lib, "SELECT path, in_place FROM media")
        c.expect(kept_home == [(f"@{HOME}/src/cam.mov", 1)], f"its file is outside the library's folder, in the location ({kept_home})")

        print("== a dry run")
        plan = e.copy_project_out(drive, media=True, travel=True, dry_run=True)
        part = plan["parts"][0] if plan["parts"] else {}
        c.expect(not plan["refused"] and len(plan["parts"]) == 1 and part.get("id") == lib_id and part.get("outside") == 1 and part.get("missing") == 0
                 and plan["bytes"] >= os.path.getsize(SOURCE) and plan["free"] > 0,
                 f"says what goes: the library's part, its one file outside it, the size and the room ({plan['files']} files, {plan['bytes']} bytes; {plan['refused']})")
        c.expect(os.listdir(drive) == [], "and copies nothing")

        print("== a travel copy")
        got = e.copy_project_out(drive, media=True, travel=True)
        t0 = time.perf_counter()
        job = {}
        while time.perf_counter() - t0 < 300:
            job = next((x for x in e.project_copies() if x["job"] == got["job"]), {})
            if job.get("state") != "copying":
                break
            time.sleep(0.2)
        c.expect(job.get("state") == "done" and job.get("files_done") == job.get("files") and job.get("bytes_done") == job.get("bytes"),
                 f"copied in the background, every file ({job})")
        copy = os.path.join(drive, "lib")
        there = os.path.join(drive, "Trip.ebproj")
        rel = f"media/{media_id:05}_cam.mov"
        in_copy = os.path.join(copy, *rel.split("/"))  # the copy's file, as the engine names it (\ on Windows)
        c.expect(os.path.isfile(there) and os.path.isdir(os.path.splitext(there)[0] + " Bins") or os.path.isfile(there), "the project is there")
        c.expect(catalog(copy, "SELECT value FROM library WHERE key = 'id'") == [(lib_id,)] and catalog(copy, "SELECT id, path, in_place FROM media") == [(media_id, rel, 0)]
                 and os.path.getsize(in_copy) == os.path.getsize(SOURCE),
                 f"the same library and media id, the file used outside copied in as the library's own ({catalog(copy, 'SELECT id, path, in_place FROM media')})")
        c.expect(catalog(copy, "SELECT value FROM library WHERE key = 'copy'") == [("travel",)] and not os.path.exists(os.path.join(copy, ".editbrain-copy.json")),
                 "its catalog says it is a copy made to travel; no journal left")
        c.expect(catalog(lib, "SELECT path, in_place FROM media") == kept_home and catalog(lib, "SELECT value FROM library WHERE key = 'copy'") == [],
                 "the home's catalog is as it was")
        for sub in ("peaks", "proxies"):
            if os.path.isdir(os.path.join(lib, sub)):
                c.expect(sorted(os.listdir(os.path.join(copy, sub))) == sorted(os.listdir(os.path.join(lib, sub))), f"its {sub} went with it")
        mine = e.version_up()
        c.expect(mine["version_up"] is None and mine["copied"] is None, f"the home project is as it was ({mine})")
        def plan_out(to, **kw):
            """A dry run, asked until what it needs read is read."""
            t0 = time.perf_counter()
            while True:
                p = e.copy_project_out(to, dry_run=True, **kw)
                if not p.get("reading") or time.perf_counter() - t0 > 60:
                    return p
                time.sleep(0.1)
        again = plan_out(drive, media=True, travel=True)
        c.expect(again.get("update") and not again["refused"] and again["files"] > 0 and again["bytes"] == again["there_bytes"] and again["files"] == again["there_files"],
                 f"copied there again as a travel project: it would be brought up to date, every file there kept ({again.get('update')}, {again['refused']}, {again.get('there_files')} of {again['files']})")
        again = plan_out(drive, media=True, travel=False)
        c.expect(any("already exists" in r for r in again["refused"]) and not again.get("update"), f"as a replacement: refused, a project is there ({again['refused']})")

        print("== away from home, and back")
        e.set_media_location(DRIVE, drive)
        e.close_project()
        away = os.path.join(outside_folder(e, "copy_project-home"), "home-away")  # in no media location
        shutil.move(home, away)
        try:
            e.open_project(there)
            v = e.version_up()
            c.expect(v["version_up"] == {"on": True, "originals": [str(seq)]} and (v["copied"] or {}).get("travel") is True and (v["copied"] or {}).get("from") == path,
                     f"the copied project versions up, its sequence recorded as an original, and says where it came from ({v})")
            t0 = time.perf_counter()
            at = None
            while time.perf_counter() - t0 < 20:
                at = {m.key: m.path for m in e.list_media(lib_id)}.get(key)
                if at == in_copy:
                    break
                time.sleep(0.5)
            tracks = e.object(clip)["props"]["editbrain.tracks"]
            c.expect(at == in_copy and all(t["media"] == key for t in tracks), f"its clip's file is found in the copy, by the same key ({at})")

            print("== away, a sequence is versioned up when it is first changed")
            def names():
                return {q["id"]: q["name"] for q in e.project()["sequences"]}
            c.expect(names().get(seq) == "scene 1", f"untouched, it keeps its name ({names()})")
            e.add_track(seq, "video", "V1")
            first = (names().get(seq), e.project()["undo"])
            c.expect(first[0] == "scene 1 v2", f"its first change: it is the next version, in the same step ({first})")
            def kept():
                return [(q["name"], len(q["tracks"])) for q in e.project()["sequences"] if q["props"].get("editbrain.travel_original")]
            c.expect(kept() == [("scene 1", 0)], f"and the original is kept beside it as it was, under its own name ({kept()})")
            e.add_track(seq, "audio", "A1")
            c.expect(names().get(seq) == "scene 1 v2", f"changed again: no version on a version ({names().get(seq)})")
            said = [e.project()["undo"]]
            e.undo()
            said.append(e.project()["undo"])
            e.undo()
            said.append(e.project()["undo"])
            c.expect(names().get(seq) == "scene 1" and kept() == [], f"the first change undone: the original again, by its own name, and no copy kept ({names().get(seq)}, {kept()}; undo was {said})")
            e.add_track(seq, "video", "V1")
            c.expect(names().get(seq) == "scene 1 v2" and kept() == [("scene 1", 0)], f"and changed again, versioned up again, its original kept again ({kept()})")
            new = e.add_sequence("made away")
            e.add_track(new, "video", "V1")
            c.expect(names().get(new) == "made away", f"a sequence made away is not an original: it keeps its name ({names().get(new)})")
            # Media ingested away: a part of the library of its own, on the travel drive.
            os.makedirs(os.path.join(drive, "shot away"))
            os.link(SOURCE2, os.path.join(drive, "shot away", "away.mov"))
            jobs2 = [(j["library"], j["job"]) for j in e.ingest("", [os.path.join(drive, "shot away")], location=DRIVE, copy=True)]
            t0 = time.perf_counter()
            done2 = []
            while time.perf_counter() - t0 < 600:
                done2 = [j for j in e.status().ingest if (j.library, j.job) in jobs2 and j.state in ("done", "rejected", "failed")]
                if len(done2) == len(jobs2):
                    break
                time.sleep(0.2)
            key2 = done2[0].key if done2 and done2[0].state == "done" else ""
            away_part = key2.split("#")[0]
            away_dir = next((p["path"] for p in e.libraries() if p["id"] == away_part), "")
            c.expect(key2 and away_part != lib_id and away_dir.startswith(drive + os.sep) and away_dir != copy,
                     f"media ingested away goes into a part of its own on the travel drive, not into the copy ({[(j.state, j.note) for j in done2]}; {away_dir})")
            clip2 = e.add_clip("shot away", key2)
            e.set_property(clip, "editbrain.name", "cam away")
            away_bin = e.add_object("editbrain.bin", {"editbrain.name": "Away bin", "editbrain.contents": [new]})
            e.save_project()
            e.close_project()
        finally:
            shutil.move(away, home)
        e.open_project(path)
        e.add_track(seq, "video", "V1")
        c.expect({q["id"]: q["name"] for q in e.project()["sequences"]}.get(seq) == "scene 1", "at home, where nothing versions up, a change leaves its name alone")
        e.undo()
        t0 = time.perf_counter()
        at = None
        while time.perf_counter() - t0 < 90:
            at = {m.key: m.path for m in e.list_media(lib_id)}.get(key)
            if at == os.path.join(home, "src", "cam.mov"):
                break
            time.sleep(0.5)
        c.expect(at == os.path.join(home, "src", "cam.mov"), f"home again, the home's file is the one used ({time.perf_counter() - t0:.0f} s; {at})")

        print("== home and copy both here: a file the home lacks plays from the copy")
        def used(want, limit=20):
            t0 = time.perf_counter()
            at = None
            while time.perf_counter() - t0 < limit:
                at = {m.key: m.path for m in e.list_media(lib_id)}.get(key)
                if at == want:
                    break
                time.sleep(0.5)
            return at
        def online():
            return next((x.get("online") for x in e.clips([clip]) if x["id"] == clip), None)
        c.expect(online() is True, f"with its file at home the clip is online ({online()})")
        gone = os.path.join(a.dir, "cam-away.mov")
        os.rename(os.path.join(home, "src", "cam.mov"), gone)
        try:
            at = used(in_copy)
            c.expect(at == in_copy, f"the home's file taken away, the copy's is the one used ({at})")
            c.expect(online() is True, f"and its clip is online ({online()})")
            e.set_monitor("source")
            e.play_clip(clip, start_at=0)
            e.seek_frame(3)
            st = e.status()
            c.expect(st.frame == 3 and not [p for p in e.clips([clip]) if "error" in p], f"and it shows (frame {st.frame})")
            c.expect(catalog(lib, "SELECT path, in_place FROM media") == kept_home, "the home's catalog keeps where its file belongs")
        finally:
            os.rename(gone, os.path.join(home, "src", "cam.mov"))
        at = used(os.path.join(home, "src", "cam.mov"))
        c.expect(at == os.path.join(home, "src", "cam.mov"), f"put back, the home's file is the one used again ({at})")

        print("== brought back")
        def seqs():
            return {q["id"]: (q["name"], len(q["tracks"])) for q in e.project()["sequences"]}
        def read(p):
            e.read_project_back(p)
            t0 = time.perf_counter()
            r = {}
            while time.perf_counter() - t0 < 60:
                r = e.project_back()
                if r.get("state") != "reading":
                    break
                time.sleep(0.1)
            return r
        c.expect(os.path.isfile(os.path.join(drive, ".editbrain-as-copied", "Trip.ebproj")), "the project as it left is kept beside the travel copy")
        before = seqs()
        r = read(there)
        rep = r.get("report") or {}
        c.expect(r.get("state") == "read" and rep.get("versions") == [{"name": "scene 1 v2", "of": "scene 1"}] and rep.get("sequences") == ["made away"]
                 and rep.get("bins") == ["Away bin"] and rep.get("changed") == 1 and rep.get("nothing") is False,
                 f"read, it says what would come: the version, the sequence and the bin made away, the clip renamed ({r})")
        c.expect(seqs() == before and e.object(clip)["props"]["editbrain.name"] == "cam", "and changes nothing")
        c.expect(r.get("media") == [{"part": away_part, "folder": away_dir, "files": 1, "renders": 0}], f"and where the media ingested away is ({r.get('media')})")
        got = e.bring_project_back(there)
        now = seqs()
        new_ids = [i for i in now if i not in before]
        v2 = next((i for i in new_ids if now[i][0] == "scene 1 v2"), None)
        c.expect(now.get(seq) == before[seq] and v2 is not None and now[v2] == ("scene 1 v2", 1) and now.get(new) == ("made away", 1) and len(new_ids) == 2,
                 f"brought: the sequence here is as it was, its version beside it, the one made away as it is, and not the original kept away ({now})")
        marks = {o["props"].get("editbrain.name"): o["props"].get("editbrain.came_back") for o in e.objects(kinds="editbrain.bin")}
        c.expect(e.object(clip)["props"]["editbrain.name"] == "cam away" and (marks.get("Away bin") or {}).get("from") == "drive" and e.object(away_bin)["props"]["editbrain.contents"] == [new],
                 f"the clip has its name from away; the bin made away is here, marked as come back ({marks})")
        print("== the media ingested away, moved home")
        plan = e.move_library_part(away_part, HOME, dry_run=True)
        c.expect(not plan["refused"] and plan["files"] >= 1 and plan["bytes"] >= os.path.getsize(SOURCE2) and plan["to"].startswith(home + os.sep),
                 f"asked first, it says what the move takes and where it goes ({plan})")
        mv = e.move_library_part(away_part, HOME)
        t0 = time.perf_counter()
        job = {}
        while time.perf_counter() - t0 < 120:
            job = next((x for x in e.moves()["moves"] if x["job"] == mv["job"]), {})
            if job.get("state") != "copying":
                break
            time.sleep(0.2)
        c.expect(job.get("state") == "done", f"moved in the background, every file checked ({job})")
        t0 = time.perf_counter()
        at2 = ""
        while time.perf_counter() - t0 < 30:
            at2 = {m.key: m.path for m in e.list_media(away_part)}.get(key2) or ""
            if at2.startswith(home + os.sep):
                break
            time.sleep(0.5)
        on2 = next((x.get("online") for x in e.clips([clip2]) if x["id"] == clip2), None)
        c.expect(os.path.isdir(away_dir) and os.path.isfile(os.path.join(away_dir, "media", os.path.basename(at2))), "what was on the travel drive is left there")
        c.expect(at2.startswith(home + os.sep) and on2 is True, f"the clip made away plays from home, by the same key ({at2}; online {on2})")
        c.expect(e.project()["undo"] == "bring project back" and got.get("nothing") is False, f"one undo step ({e.project()['undo']})")
        r = read(there)
        c.expect((r.get("report") or {}).get("nothing") is True, f"read again: nothing more to bring ({r.get('report')})")
        e.undo()
        c.expect(seqs() == before and e.object(clip)["props"]["editbrain.name"] == "cam" and not e.objects(kinds="editbrain.bin"), "undone, it is all taken back")
        e.redo()
        c.expect(len(seqs()) == len(before) + 2, "and redone")

        print("== without media, and a replacement")
        drive2, drive3 = os.path.join(ROOT, "drive2"), os.path.join(ROOT, "drive3")
        got = e.copy_project_out(drive2, media=False, travel=True)
        c.expect(got["job"] == 0 and not got["parts"] and sorted(n for n in os.listdir(drive2) if not n.startswith(".")) == sorted(n for n in os.listdir(drive) if n.startswith("Trip") and not n.startswith("Trip_")),
                 f"without media: the project alone ({sorted(os.listdir(drive2))})")
        got = e.copy_project_out(drive3, media=True, travel=False)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 300 and any(x["job"] == got["job"] and x["state"] == "copying" for x in e.project_copies()):
            time.sleep(0.2)
        copy3 = os.path.join(drive3, "lib")
        c.expect(catalog(copy3, "SELECT value FROM library WHERE key = 'copy'") == [] and catalog(copy3, "SELECT id, path FROM media") == [(media_id, rel)],
                 "a replacement: the library whole, saying nothing of being a copy")
        e.close_project()
        e.open_project(os.path.join(drive3, "Trip.ebproj"))
        v = e.version_up()
        c.expect(v["version_up"] is None and (v["copied"] or {}).get("travel") is False, f"and its project doesn't version up ({v})")
        e.close_project()
        e.open_project(path)
        try:
            e.read_project_back(os.path.join(drive3, "Trip.ebproj"))
            said = ""
        except EngineError as x:
            said = str(x)
        c.expect("was not made as a travel project" in said, f"a replacement can't be brought back: nothing keeps how it left ({said})")
        e.close_project()

        print("== renders made away come home")
        FRAME = 705_600_000 * 1001 // 24000
        def wait(states, what, limit=300):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < limit:
                got = what()
                if got is not None and got.get("state") not in states:
                    return got
                time.sleep(0.2)
            return {}
        def render(q):
            out = []
            for j in e.render_timeline(q)["jobs"]:
                t0 = time.perf_counter()
                r = None
                while time.perf_counter() - t0 < 120:
                    r = next((r for r in e.status().renders if r.id == j), None)
                    if r and r.state in ("done", "failed", "cancelled"):
                        break
                    time.sleep(0.1)
                out.append(r.state if r else None)
            return out
        def bar(q):
            return [x["state"] for x in e.render_bar(q)["stretches"]]
        own = os.path.join(a.dir, "Own.ebproj")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(own + ext):
                os.remove(own + ext)
        shutil.rmtree(os.path.splitext(own)[0] + " Bins", ignore_errors=True)
        e.open_project(own)
        e.clear_ingested()
        mine = e.ingest("", [os.path.join(home, "src", "cam.mov")], location=HOME)
        got = wait(("queued", "running"), lambda: next(({"state": j.state, "key": j.key} for j in e.status().ingest if (j.library, j.job) == (mine[0]["library"], mine[0]["job"])), None), 600)
        own_key = got.get("key") or ""
        own_lib = own_key.split("#")[0]
        q = e.add_sequence("scene 1")
        qv = e.add_track(q, "video", "V1")
        e.overwrite(qv, 0, own_key, 0, 24 * FRAME)
        item = e.sequence(q)["tracks"][0]["items"][0]["id"]
        e.set_compositing(item, {"effects": [{"effect": "blur", "radius": 12}]})
        e.save_project()
        drive4 = os.path.join(ROOT, "drive4")
        os.makedirs(drive4)
        got = e.copy_project_out(drive4, media=True, travel=True)
        job = wait(("copying",), lambda: next((x for x in e.project_copies() if x["job"] == got["job"]), None))
        there4 = os.path.join(drive4, "Own.ebproj")
        c.expect(job.get("state") == "done" and os.path.isfile(there4), f"a project with a library of its own, copied to travel ({job.get('state')}, {job.get('note')})")
        e.set_media_location(DRIVE, drive4)
        e.close_project()
        shutil.move(home, away)
        try:
            e.open_project(there4)
            item = e.sequence(q)["tracks"][0]["items"][0]["id"]
            e.set_compositing(item, {"effects": [{"effect": "blur", "radius": 20}]})
            made = render(q)
            c.expect(made and all(m == "done" for m in made) and bar(q) == ["rendered"], f"away, the cut is changed and rendered ({made}, {bar(q)})")
            e.save_project()
            e.close_project()
        finally:
            shutil.move(away, home)
        e.open_project(own)
        r = {}
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 90:  # the home is found again
            r = read(there4)
            if r.get("media") and all(m.get("folder") for m in r["media"]):
                break
            time.sleep(1)
        made_away = r.get("media") or []
        c.expect(len(made_away) == 1 and made_away[0]["part"] != own_lib and (made_away[0].get("folder") or "").startswith(drive4 + os.sep)
                 and made_away[0]["files"] == 0 and made_away[0]["renders"] > 0,
                 f"read back, it says the part made away that holds the renders, though no media was ingested there ({made_away})")
        part4 = made_away[0]["part"] if made_away else ""
        got4 = e.bring_project_back(there4, move_to=HOME)
        v2 = next((x["id"] for x in e.project()["sequences"] if x["name"] == "scene 1 v2"), 0)
        mv = (got4.get("moves") or [{}])[0]
        c.expect(mv.get("part") == part4 and mv.get("job") and (e.moves()["home"] or {}).get("to") == HOME,
                 f"brought back with a place to move it home to: the part's move started by the engine, and followed ({got4.get('moves')}, {got4.get('moves_error')})")
        job = wait(("copying",), lambda: next((x for x in e.moves()["moves"] if x["job"] == mv.get("job")), None), 120)
        home_now = e.moves()["home"] or {}
        c.expect(job.get("state") == "done" and job.get("to", "").startswith(home + os.sep) and home_now.get("state") == "done" and home_now.get("done") == 1,
                 f"moved home with the part move ({job.get('state')}, {job.get('note')}; {job.get('to')}; {home_now.get('state')})")
        e.set_media_location(DRIVE, "")
        t0 = time.perf_counter()
        again = {}
        while time.perf_counter() - t0 < 30:
            if v2 and bar(v2) == ["rendered"]:
                again = e.render_timeline(v2)
                break
            time.sleep(0.5)
        c.expect(v2 and bar(v2) == ["rendered"] and again.get("queued") == 0,
                 f"the travel drive away, the version brought back plays its render from home: nothing to render again ({v2 and bar(v2)}, {again})")
        e.close_project()

        print("== renders made away beside a project with no library of its own come home")
        def files_under(d):
            return sorted(os.path.relpath(os.path.join(r, f), d) for r, _, fs in os.walk(d) for f in fs if f.endswith(".mov"))
        bare = os.path.join(a.dir, "Bare.ebproj")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(bare + ext):
                os.remove(bare + ext)
        shutil.rmtree(os.path.splitext(bare)[0] + " Bins", ignore_errors=True)
        beside_home = os.path.join(a.dir, "Bare Renders")
        shutil.rmtree(beside_home, ignore_errors=True)
        e.open_project(bare)
        q = e.add_sequence("scene 2")
        qv = e.add_track(q, "video", "V1")
        e.overwrite(qv, 0, own_key, 0, 24 * FRAME)
        item = e.sequence(q)["tracks"][0]["items"][0]["id"]
        e.set_compositing(item, {"effects": [{"effect": "blur", "radius": 12}]})
        made = render(q)
        at_home = files_under(beside_home)
        c.expect(made and all(m == "done" for m in made) and len(at_home) >= 1, f"a project cutting another library's clip renders beside its project file ({made}, {at_home})")
        e.save_project()
        drive5 = os.path.join(ROOT, "drive5")
        os.makedirs(drive5)
        got = e.copy_project_out(drive5, media=True, travel=True)
        job = wait(("copying",), lambda: next((x for x in e.project_copies() if x["job"] == got["job"]), None))
        there5 = os.path.join(drive5, "Bare.ebproj")
        beside_away = os.path.join(drive5, "Bare Renders")
        c.expect(job.get("state") == "done" and os.path.isfile(there5), f"copied to travel ({job.get('state')}, {job.get('note')})")
        e.set_media_location(DRIVE, drive5)
        e.close_project()
        shutil.move(home, away)
        try:
            e.open_project(there5)
            item = e.sequence(q)["tracks"][0]["items"][0]["id"]
            e.set_compositing(item, {"effects": [{"effect": "blur", "radius": 20}]})
            made = render(q)
            new_away = [f for f in files_under(beside_away) if f not in at_home]
            c.expect(made and all(m == "done" for m in made) and len(new_away) >= 1, f"away, the cut is changed and rendered beside the travel project ({made}, {new_away})")
            e.save_project()
            e.close_project()
        finally:
            shutil.move(away, home)
        e.open_project(bare)
        r = read(there5)
        rb = r.get("renders_beside") or {}
        c.expect(rb.get("files") == len(new_away) and rb.get("bytes", 0) > 0 and rb.get("folder") == beside_away and rb.get("to") == beside_home and not r.get("media"),
                 f"read back, it says the renders beside the travel project that home lacks ({rb}, media {r.get('media')})")
        got = e.bring_project_back(there5)
        c.expect("renders_job" not in got and not [f for f in new_away if f in files_under(beside_home)], f"brought without them, none is copied ({got.get('renders_job')})")
        r = read(there5)
        c.expect((r.get("report") or {}).get("nothing") and (r.get("renders_beside") or {}).get("files") == len(new_away), f"read again, nothing is left to bring but the renders ({r.get('report')}, {r.get('renders_beside')})")
        seqs_before = len(e.project()["sequences"])
        got = e.bring_project_back(there5, renders=True)
        c.expect(len(e.project()["sequences"]) == seqs_before, "they are brought by themselves: the project is not changed")
        job = wait(("copying",), lambda: next((x for x in e.project_copies() if x["job"] == got.get("renders_job")), None), 120)
        c.expect(job.get("state") == "done" and all(f in files_under(beside_home) for f in new_away) and len(new_away) >= 1
                 and files_under(beside_away) and not os.path.exists(os.path.join(beside_home, ".editbrain-copy.json")),
                 f"brought with them, they are copied beside the project at home, those on the travel drive left there ({job.get('state')}, {job.get('note')}; {files_under(beside_home)})")
        e.set_media_location(DRIVE, "")
        v2 = next((x["id"] for x in e.project()["sequences"] if x["name"] == "scene 2 v2"), 0)
        t0 = time.perf_counter()
        again = {}
        while time.perf_counter() - t0 < 30:
            if v2 and bar(v2) == ["rendered"]:
                again = e.render_timeline(v2)
                break
            time.sleep(0.5)
        c.expect(v2 and bar(v2) == ["rendered"] and again.get("queued") == 0,
                 f"the travel drive away, the version brought back plays its render from beside the project: nothing to render again ({v2 and bar(v2)}, {again})")
        r = read(there5)
        c.expect(not r.get("renders_beside"), f"read again, no render is left to bring ({r.get('renders_beside')})")
        e.close_project()

        print("== a travel copy made before, brought up to date")
        from m7c_projects_check import trash_dir
        def ingested(path):
            got = e.ingest("", [path], location=HOME)
            return wait(("queued", "running"), lambda: next(({"state": j.state, "key": j.key} for j in e.status().ingest if (j.library, j.job) == (got[0]["library"], got[0]["job"])), None), 600).get("key") or ""
        def copied_out(to, **kw):
            got = e.copy_project_out(to, **kw)
            job = wait(("copying",), lambda: next((x for x in e.project_copies() if x["job"] == got["job"]), None)) if got["job"] else {"state": "done"}
            return got, job
        def media_in(d):
            return sorted(os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs if f.endswith(".mov"))
        again_p = os.path.join(a.dir, "Again.ebproj")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(again_p + ext):
                os.remove(again_p + ext)
        shutil.rmtree(os.path.splitext(again_p)[0] + " Bins", ignore_errors=True)
        e.open_project(again_p)
        e.clear_ingested()
        k1 = ingested(os.path.join(home, "src", "cam.mov"))
        q = e.add_sequence("scene 3")
        qv = e.add_track(q, "video", "V1")
        e.overwrite(qv, 0, k1, 0, 24 * FRAME)
        e.save_project()
        drive6 = os.path.join(ROOT, "drive6")
        os.makedirs(drive6)
        got, job = copied_out(drive6, media=True, travel=True)
        there6 = os.path.join(drive6, "Again.ebproj")
        first, files_first = media_in(drive6), got["files"]
        inodes = {f: os.stat(f).st_ino for f in first}
        c.expect(job.get("state") == "done" and os.path.isfile(there6) and len(first) >= 1 and not got.get("update"), f"copied to travel ({job.get('state')}, {job.get('note')}; {len(first)} media files)")
        e.set_media_location(DRIVE, drive6)
        e.close_project()
        shutil.move(home, away)
        try:
            e.open_project(there6)
            c.expect((e.version_up()["copied"] or {}).get("trip") == 0, f"the copy says it is on its first trip ({e.version_up()['copied']})")
            e.overwrite(qv, 24 * FRAME, k1, 0, 12 * FRAME)
            e.save_project()
            e.close_project()
        finally:
            shutil.move(away, home)
        e.open_project(again_p)
        def home_found():
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 90:
                if any(x["id"] == k1.split("#")[0] and x["path"].startswith(home + os.sep) for x in e.libraries()):
                    return True
                time.sleep(0.5)
            return False
        c.expect(home_found(), "the home library is found again")
        p = plan_out(drive6, media=True, travel=True)
        c.expect(p.get("update") and len(p["refused"]) == 1 and "work that was not brought back (1 sequence changed)" in p["refused"][0] and "Bring project back" in p["refused"][0],
                 f"work done away and not brought back: bringing the copy up to date is refused, saying what and what to do ({p['refused']})")
        try:
            e.copy_project_out(drive6, media=True, travel=True)
            refused = ""
        except EngineError as ex:
            refused = str(ex)
        c.expect("not brought back" in refused and os.path.isfile(there6), f"and asked for anyway it is refused, the copy as it was ({refused[:80]})")
        read(there6)
        e.bring_project_back(there6)
        k2 = ingested(SOURCE2)  # the travel drive still connected
        q4 = e.add_sequence("scene 4")
        q4v = e.add_track(q4, "video", "V1")
        e.overwrite(q4v, 0, k2, 0, 24 * FRAME)
        e.save_project()
        k2_at = next((x["path"] for x in e.libraries() if x["id"] == k2.split("#")[0]), "")
        c.expect(k2_at.startswith(home + os.sep), f"what is ingested at home meanwhile, the travel drive connected, is at home and not in the part made away ({k2_at})")
        home_names = sorted(x["name"] for x in e.project()["sequences"])
        in_trash = trash_now(drive6, trash_dir)  # (on Windows the Recycle Bin)
        p = plan_out(drive6, media=True, travel=True)
        new = p["files"] - p.get("there_files", 0)
        c.expect(p.get("update") and not p["refused"] and p["update"].get("trip") == 1 and p["there_files"] >= files_first and new >= 1 and 0 < p["bytes"] - p["there_bytes"] < p["bytes"],
                 f"brought back, and more ingested and cut at home: it would be brought up to date, only what is new copied ({p.get('update')}, {p['refused']}; {new} new, {p.get('there_files')} kept)")
        got, job = copied_out(drive6, media=True, travel=True)
        now = media_in(drive6)
        # macOS: where the engine said each went (Finder's Trash can't be listed).
        new_in_trash = trashed_said(got.get("trashed")) if sys.platform == "darwin" else {i: n for i, n in trash_now(drive6, trash_dir).items() if i not in in_trash}
        trashed = sorted(new_in_trash.values())
        c.expect(job.get("state") == "done" and got.get("update") and len(now) > len(first) and all(os.stat(f).st_ino == inodes[f] for f in first),
                 f"brought up to date: the new media is copied, what was there is not copied again ({job.get('state')}, {job.get('note')}; {len(first)} then {len(now)})")
        c.expect(any(n.startswith("Again.ebproj") for n in trashed) and any(n.startswith("Again Bins") for n in trashed) and len([n for n in trashed if n.startswith("Again.ebproj")]) >= 2,
                 f"the project that was there, and how it had left, are in the trash ({trashed})")
        empty_trashed(new_in_trash)  # nothing left behind
        r = read(there6)
        c.expect(r.get("state") == "read" and (r.get("report") or {}).get("nothing") is True, f"read back as it is, it holds nothing home lacks ({r.get('state')}, {r.get('note')}, {r.get('report')})")
        p = plan_out(drive6, media=True, travel=True)
        c.expect(p.get("update") and not p["refused"] and p["bytes"] == p["there_bytes"] and p["files"] == p["there_files"], f"asked again, nothing is new ({p.get('there_files')} of {p['files']})")
        e.close_project()
        shutil.move(home, away)
        try:
            e.open_project(there6)
            there_names = sorted(x["name"] for x in e.project()["sequences"])
            v = e.version_up()
            c.expect(there_names == home_names and "scene 4" in there_names and "scene 3 v2" in there_names and (v["copied"] or {}).get("trip") == 1
                     and len(v["version_up"]["originals"]) == len(there_names),
                     f"the travel copy is the project as it was at home, on its second trip, every sequence an original ({there_names}, {v['copied']})")
            e.overwrite(q4v, 24 * FRAME, k2, 0, 12 * FRAME)
            e.save_project()
            e.close_project()
        finally:
            shutil.move(away, home)
        e.open_project(again_p)
        home_found()
        r = read(there6)
        rep = r.get("report") or {}
        c.expect([x["name"] for x in rep.get("versions") or []] == ["scene 4 v2"] and not rep.get("sequences") and not rep.get("clips"),
                 f"what is done on that trip is what comes back: the one sequence changed, nothing from before ({rep})")
        e.bring_project_back(there6)
        c.expect("scene 4 v2" in [x["name"] for x in e.project()["sequences"]], "and it is brought")
        e.set_media_location(DRIVE, "")
        e.close_project()

        print("== a render asked of a sequence whose library is nowhere: refused, naming it")
        gone_p = os.path.join(a.dir, "Gone.ebproj")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(gone_p + ext):
                os.remove(gone_p + ext)
        shutil.rmtree(os.path.splitext(gone_p)[0] + " Bins", ignore_errors=True)
        e.open_project(gone_p)
        e.clear_ingested()
        kg = ingested(os.path.join(home, "src", "cam.mov"))
        qg = e.add_sequence("scene 5")
        qgv = e.add_track(qg, "video", "V1")
        e.overwrite(qgv, 0, kg, 0, 24 * FRAME)
        e.set_compositing(e.sequence(qg)["tracks"][0]["items"][0]["id"], {"effects": [{"effect": "blur", "radius": 12}]})
        e.save_project()
        gone_lib = kg.split("#")[0]
        gone_dir = next((x["path"] for x in e.libraries() if x["id"] == gone_lib), "")
        e.close_project()
        outside = outside_folder(e, "copy_project-library")  # in no media location
        shutil.move(gone_dir, outside)
        try:
            e.open_project(gone_p)
            try:
                said = f"answered {e.render_timeline(qg)}"
            except EngineError as x:
                said = str(x)
            c.expect(said.startswith("not rendered: ") and gone_lib in said, f"refused, naming the library, not answered with nothing queued ({said})")
            e.close_project()
        finally:
            shutil.move(os.path.join(outside, os.path.basename(gone_dir)), os.path.dirname(gone_dir))
            shutil.rmtree(outside, ignore_errors=True)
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
        shutil.rmtree(os.path.join(a.dir, "home-away"), ignore_errors=True)
    print(f"Copy project check: {'FAIL (' + str(len(c.fails)) + ')' if c.fails else 'PASS'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
