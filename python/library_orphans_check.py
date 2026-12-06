"""Libraries whose project is gone: found, taken on by another project, or deleted.

    .venv/bin/python python/library_orphans_check.py --dir /tmp/orphans

A media location and a project folder of the check's own; projects A, B and C each ingest
one file into a library of their own.
- GetLibraries with uses: each library used by its own project ("own"); without, no
  used_by.
- A's library: DeleteLibrary refused (A uses it); AdoptLibrary into B refused (A's own).
- A moved to the Trash (its media stays): its library is used by no project found.
- DeleteLibrary dry run: its one part, one file, nothing moved.
- AdoptLibrary into B: B's library from now on (was B's own), its catalog saying B; kept
  when B is closed and opened again; B's next ingest goes into it.
- C moved to the Trash: DeleteLibrary takes C's library (its folder into the Trash, no
  longer listed); refused for a library still in use; no project open, adopt refused.
- The Media tab's line: a library no project found uses says so; one taken on, the
  project that took it.
Everything this check puts in the Trash it takes out again.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    media, projects = os.path.join(d, "orphans-media"), os.path.join(d, "projects")
    os.makedirs(media)
    os.makedirs(projects)
    srcs = []
    for i in range(4):
        src = os.path.join(d, f"shot {i}.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=24:duration={2 + i}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", src], check=True)
        srcs.append(src)
    was = [(s.location, s.keep_free_gb) for s in e.status().storage]
    trashed = []
    path = {n: os.path.join(projects, f"Orphan {n}.ebp") for n in "ABC"}

    def wait(jobs, secs=120):
        want = {(j["library"], j["job"]) for j in jobs}
        t0 = time.time()
        while time.time() - t0 < secs:
            got = [j for j in e.status().ingest if (j.library, j.job) in want]
            if got and all(j.state in ("done", "rejected", "failed") for j in got):
                return got
            time.sleep(0.1)
        return []

    def made(name, src):
        e.open_project(path[name])
        jobs = e.ingest("", [src])
        got = wait(jobs)
        c.expect(got and got[0].state == "done", f"{name} ingests its file")
        e.close_project()
        return jobs[0]["library_id"], jobs[0]["library"]

    def row(lib, uses=True):
        return next((r for r in e.libraries(uses) if r["id"] == lib), None)

    def refused(what, f):
        try:
            f()
            c.expect(False, f"{what} refused")
        except EngineError as ex:
            c.expect(True, f"{what} refused ({ex})")

    try:
        try:
            e.close_project()
        except EngineError:
            pass
        e.set_media_location("orphans-media", media)
        e.set_project_folder("orphans-projects", projects)
        e.set_storage([("orphans-media", 0)])
        libs = {n: made(n, srcs[i]) for i, n in enumerate("ABC")}

        print("== who uses each")
        for n in "ABC":
            r = row(libs[n][0])
            users = [(u["name"], u["own"], u["media"]) for u in (r or {}).get("used_by", [])]
            c.expect(users == [(f"Orphan {n}", True, 0)], f"{n}'s library is used by {n}, its own, none of its files cut or binned yet ({users})")
        r = row(libs["A"][0], uses=False)
        c.expect(r is not None and "used_by" not in r, "without uses, no used_by")

        print("== A's library while A is there")
        e.open_project(path["B"])
        refused("deleting it", lambda: e.delete_library(libs["A"][0]))
        refused("B taking it on", lambda: e.adopt_library(libs["A"][0]))
        e.close_project()

        print("== A moved to the Trash")
        r = e.trash_project(path["A"])
        trashed.extend(r.get("trashed", []) if isinstance(r, dict) else [])
        r = row(libs["A"][0])
        c.expect(r is not None and r["used_by"] == [] and r["project"]["name"] == "Orphan A",
                 f"its library is still listed, made for A, used by no project found ({r and r['used_by']})")
        dry = e.delete_library(libs["A"][0], dry_run=True)
        c.expect(len(dry["parts"]) == 1 and dry["parts"][0]["files"] == 1 and dry["parts"][0]["bytes"] > 0 and dry["in_place"] == 0 and dry["trashed"] == [],
                 f"a dry run says its one part and one file, and moves nothing ({dry})")
        c.expect(os.path.isdir(libs["A"][1]), "its folder is still there")
        label = media_label(row(libs["A"][0]))
        c.expect(label.endswith("(no project found: made for Orphan A)"), f"the Media tab says so ({label})")
        stock = {"path": "/m/B-roll", "name": "B-roll", "stock": True, "project": None, "used_by": [], "projects": ["/p/News.ebp", "/p/Film.ebp"]}
        label = media_label(stock)
        c.expect(label == "B-roll  (stock library: with Film, News)", f"a stock library is said to be one, with the projects it goes with ({label})")
        label = media_label(dict(stock, projects=[]))
        c.expect(label == "B-roll  (stock library)", f"and one that goes with none is not called an orphan ({label})")

        print("== B takes A's library on")
        refused("with no project open", lambda: e.adopt_library(libs["A"][0]))
        e.open_project(path["B"])
        r = e.adopt_library(libs["A"][0])
        c.expect(r["library"] == libs["A"][0] and r["was"] == libs["B"][0], f"B's library from now on, B's own before ({r})")
        c.expect(e.view(1).get(1, {}).get("editbrain.library") == libs["A"][0], "the project keeps its id")
        r = row(libs["A"][0])
        c.expect(r is not None and r["project"]["name"] == "Orphan B" and [u["name"] for u in r["used_by"] if u["own"]] == ["Orphan B"],
                 f"its catalog says it is B's ({r and (r['project'], r['used_by'])})")
        e.close_project()
        e.open_project(path["B"])
        c.expect(e.view(1).get(1, {}).get("editbrain.library") == libs["A"][0], "kept when B is closed and opened again")
        jobs = e.ingest("", [srcs[3]])
        c.expect(jobs and jobs[0]["library"] == libs["A"][1], f"B's next ingest goes into it ({jobs and jobs[0]['library']})")
        wait(jobs)
        e.close_project()

        print("== C's library deleted with its media")
        refused("deleting B's own (A's library, taken on)", lambda: e.delete_library(libs["A"][0]))
        r = e.trash_project(path["C"])
        trashed.extend(r.get("trashed", []) if isinstance(r, dict) else [])
        r = e.delete_library(libs["C"][0])
        trashed.extend(r["trashed"])
        c.expect(len(r["trashed"]) == 1 and os.path.isdir(r["trashed"][0]) and not os.path.exists(libs["C"][1]),
                 f"its folder goes into the Trash ({r['trashed']})")
        c.expect(row(libs["C"][0]) is None, "and it is no longer listed")
        c.expect(os.path.exists(srcs[2]), "its camera original stays")

        label = media_label(row(libs["A"][0]))
        c.expect(label.endswith("(for Orphan B)"), f"the Media tab: A's library, taken on, for B ({label})")
    finally:
        try:
            e.close_project()
        except EngineError:
            pass
        e.set_storage(was)
        for f in (lambda: e.set_media_location("orphans-media", ""), lambda: e.set_project_folder("orphans-projects", "")):
            try:
                f()
            except EngineError:
                pass
        for p in trashed:
            if not p:
                continue
            info = os.path.join(os.path.dirname(os.path.dirname(p)), "info", os.path.basename(p) + ".trashinfo")
            for x in (p, info):
                if os.path.isdir(x):
                    shutil.rmtree(x, ignore_errors=True)
                elif os.path.exists(x):
                    os.remove(x)
        shutil.rmtree(d, ignore_errors=True)
    print(f"Library orphans check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


def media_label(lib):
    """The Media tab's line for a library."""
    from editbrain_shell import libraries

    return libraries.library_label(lib)


if __name__ == "__main__":
    main()
