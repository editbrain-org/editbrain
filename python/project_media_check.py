"""A project's media and the files coming into its bins, through the engine alone
(docs/projects-and-media.md).

    .venv/bin/python python/project_media_check.py --dir /tmp/project_media

- Ingested into a bin, a job says the bin (status IngestJob.bin) while its clip is on its
  way, and none once the clip is in the bin.
- A failed job says its bin until named to ClearIngested, then is forgotten; a finished one
  not named stays. A canceled one tried again goes into the same bin, one job for the file.
- GetProjectMedia: every file of the project's own library, each with the bins holding it;
  a file it uses from another library, not its own; where its library is kept (its parts,
  on which location); with others, each file's other projects.
- Its work: proxies and faces wanted by all three (picture, no sound), counted; Show picks
  files by what the engine says of each; MakeProxies with project makes the three, its own
  and the one it uses, and is refused with no project open.
- GetProjectsAndLibraries: each project's own library and where, the libraries it uses files
  of, the projects it shares media with; a library no project uses among the unused.
- The Projects and libraries window (a shell, offscreen is fine): the folder's projects,
  one opened out with its library and whom it shares media with, the unused library under
  its heading; Adopt makes it the open project's; File ▸ Open recent lists the first, not the
  one open; Open opens the one chosen.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, prune_project_libraries  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

CONTENTS = "editbrain.contents"
LOCATION = "test-media"
NAME = "project media check"


def make(path, color, secs=3):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:size=640x360:rate=24000/1001:duration={secs}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", path], check=True)


def window(c, e, first, second, unused):
    """The Projects and libraries window, in a shell (offscreen is fine): it shows what the
    engine says; Adopt and Open from it."""
    print("== the Projects and libraries window")
    from PySide6 import QtWidgets

    from editbrain_shell import actions as AC
    from editbrain_shell import layout as L
    from editbrain_shell import projects_window as PW
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(f, secs=30):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            if f():
                return True
            settle(0.05)
        return f()

    was = e.preferences("shell.layout").get("shell.layout")
    e.set_preference("shell.layout", L.default())
    sh = Shell(e)
    settle(1.0)
    ctx = AC.Context(sh, None)
    try:
        AC.run(ctx, "project.window")
        w = sh.projects_window
        c.expect(until(lambda: w.isVisible() and any(p["path"] == first for p in w.data.get("projects") or [])), "File ▸ Projects and libraries…: the window, read")
        rows = {}

        def walk(it, depth=0):
            rows.setdefault(it.data(0, PW.PATH) or it.data(0, PW.LIB) or it.text(0), it)
            for i in range(it.childCount()):
                walk(it.child(i), depth + 1)
        for i in range(w.tree.topLevelItemCount()):
            walk(w.tree.topLevelItem(i))
        heads = [w.tree.topLevelItem(i).text(0) for i in range(w.tree.topLevelItemCount())]
        c.expect("Projects · project_media_check" in heads and "Libraries no project uses" in heads, f"the folder's projects, then the libraries no project uses ({heads})")
        one = rows.get(first)
        lines = [one.child(i).text(0) for i in range(one.childCount())] if one else []
        c.expect(one is not None and any(x.startswith("Its library: test-media · ") for x in lines) and f"Shares media with: {NAME} 2 (1 file of its library)" in lines,
                 f"the first opened out: its library and where, whom it shares media with ({lines})")
        c.expect(unused in rows and rows[unused].parent().text(0) == "Libraries no project uses", "the unused library, under its heading")
        AC.run(ctx, {"action": "library.adopt", "args": {"library": unused, "sure": True}})
        got = {p["path"]: p for p in e.projects_and_libraries()["projects"]}
        c.expect((got[second]["library"] or {}).get("id") == unused, f"Adopt into the open project: its library now ({got[second]['library']})")
        c.expect(until(lambda: not any(x["id"] == unused for x in w.data.get("unused") or [])), "and the window reads again: no longer unused")
        rm = QtWidgets.QMenu()
        t0 = time.time()
        PW.fill_recent_menu(sh, rm)
        took = time.time() - t0
        paths = [q.toolTip() for q in rm.actions()]
        c.expect(first in paths and second not in paths and took < 0.2, f"File ▸ Open recent: the first, not the one open, at once ({[q.text() for q in rm.actions()][:5]}, {took:.3f} s)")
        rows.clear()
        for i in range(w.tree.topLevelItemCount()):
            walk(w.tree.topLevelItem(i))
        w.tree.setCurrentItem(rows[first])
        rows[first].setSelected(True)
        c.expect(w.open_b.isEnabled(), "a project not open chosen: Open is on")
        w.open_chosen()
        c.expect(until(lambda: e.project(header=True).get("path") == first, 10) and not w.isVisible(), "Open opens it, and the window goes")
    finally:
        sh.close()
        settle(0.3)
        e.set_preference("shell.layout", was)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    c = Check()
    e = Engine(a.socket)
    prune_project_libraries(e.status().media_locations[LOCATION], NAME)
    other = fresh_library(test_media("project_media"))
    made = [other]
    e.set_project_folder("project_media_check", a.dir)
    blue, red, green = (os.path.join(a.dir, f"{n}.mp4") for n in ("blue", "red", "green"))
    make(blue, "blue", 6)
    make(red, "red")
    make(green, "green")
    broken = os.path.join(a.dir, "broken.mov")
    with open(broken, "wb") as f:
        f.write(b"not a movie" * 100)

    def row(job):
        return next(j for j in e.status().ingest if (j.library, j.job) == (job["library"], job["job"]))

    try:
        e.close_project()
        e.open_project(os.path.join(a.dir, f"{NAME}.ebp"))
        dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: []})
        selects = e.add_object("editbrain.bin", {"editbrain.name": "Selects", CONTENTS: []})

        print("== files coming into a bin")
        jobs = e.ingest("", [blue, red], location=LOCATION, transcribe=False, faces=False, bin_id=dailies)
        on_way = [row(j) for j in jobs]
        c.expect(all(r.bin == dailies for r in on_way if r.state not in ("done", "failed")) and any(r.state != "done" for r in on_way),
                 f"on their way, the jobs say their bin ({[(r.state, r.bin) for r in on_way]}, Dailies is {dailies})")
        done = e.wait_ingest(jobs, timeout=300)
        t0 = time.time()  # done a moment before the clip is made: the bin is said until it is
        while len(e.object(dailies)["props"].get(CONTENTS) or []) < 2 and time.time() - t0 < 10:
            time.sleep(0.05)
        rows = [row(j) for j in jobs]
        c.expect(all(d["state"] == "done" for d in done) and all(r.bin == 0 for r in rows) and len(e.object(dailies)["props"].get(CONTENTS) or []) == 2,
                 f"in the bin, they say none ({[(d['state'], r.bin) for d, r in zip(done, rows)]}: {[d['note'] for d in done]})")

        print("== one failed job forgotten")
        bad = e.ingest("", [broken], location=LOCATION, transcribe=False, faces=False, bin_id=selects)[0]
        bad_end = e.wait_ingest(bad, timeout=120)[0]
        t0 = time.time()  # its bin said once the engine has seen it end
        while row(bad).bin != selects and time.time() - t0 < 5:
            time.sleep(0.05)
        c.expect(row(bad).bin == selects, f"failed, it still says its bin, to be shown there until forgotten ({row(bad).bin}, Selects {selects})")
        e.clear_ingested([(bad["library"], bad["job"])])
        left = {(j.library, j.job) for j in e.status().ingest}
        c.expect(bad_end["state"] in ("failed", "rejected") and (bad["library"], bad["job"]) not in left and all((j["library"], j["job"]) in left for j in jobs),
                 f"forgotten when named, the finished jobs not named kept ({bad_end['state']}: {bad_end['note']})")

        print("== one canceled, tried again into the same bin")
        e.pause_ingest(True)
        try:
            held = e.ingest("", [red], location=LOCATION, again=True, transcribe=False, faces=False, bin_id=selects)[0]
            e.cancel_ingest(of=[(held["library"], held["job"])])
        finally:
            e.pause_ingest(False)
        t0 = time.time()
        while row(held).bin != selects and time.time() - t0 < 5:
            time.sleep(0.05)
        c.expect(row(held).state == "cancelled" and row(held).bin == selects, f"canceled, its bin said ({row(held).state}, {row(held).bin})")
        new = e.retry_ingest([(held["library"], held["job"])])
        same = [j for j in e.status().ingest if j.source == red and j.state in ("cancelled", "queued", "running")]
        c.expect(len(new) == 1 and row(new[0]).bin == selects and len(same) == 1,
                 f"tried again: into the same bin, one job for the file ({[(n['state'], row(n).bin) for n in new]}; {[(j.job, j.state) for j in same]})")
        e.wait_ingest(new, timeout=300)
        t0 = time.time()
        while len(e.object(selects)["props"].get(CONTENTS) or []) < 1 and time.time() - t0 < 10:
            time.sleep(0.05)

        print("== a file from another library")
        o = e.wait_ingest(e.ingest(other, [green], transcribe=False, faces=False, bin_id=selects), timeout=300)[0]
        c.expect(o["state"] == "done", f"ingested into another library ({o['state']}: {o['note']})")

        print("== the project's media")
        t0 = time.time()
        m = e.project_media()
        took = time.time() - t0
        s = m["summary"]
        own = [f for f in m["files"] if f["own"]]
        theirs = [f for f in m["files"] if not f["own"]]
        want = {blue: ["Dailies"], red: ["Dailies", "Selects"]}  # red tried again into Selects
        c.expect(s["library"] and len(own) == 2 and all(sorted(f["bins"]) == want.get(f["media"]["source"]) for f in own),
                 f"its own library's two files, each in its bins ({[(f['media']['source'], f['bins']) for f in own]}, {took:.2f} s)")
        c.expect(all(f["name"] == os.path.splitext(os.path.basename(f["media"]["source"]))[0] for f in own),
                 f"each named as a clip of it is: the file it was ingested from ({[f['name'] for f in own]})")
        c.expect(len(theirs) == 1 and theirs[0]["bins"] == ["Selects"] and theirs[0]["media"]["key"] == o["key"],
                 f"the file it uses from another library, not its own ({[(f['media']['key'], f['bins']) for f in theirs]})")
        c.expect(s["parts"] and all(p["location"] == LOCATION for p in s["parts"]) and len(s["others"]) == 1 and s["others"][0]["files"] == 1 and s["checked"] is None,
                 f"where its library is kept, and the other library it uses ({s['parts']}, {s['others']}, checked {s['checked']})")
        w = s["work"]
        c.expect(w["proxies"] == {"done": 0, "left": 3} and w["faces"] == {"done": 0, "left": 3} and w["transcripts"] == {"done": 0, "left": 0}
                 and w["waveforms"] == {"done": 0, "left": 0},
                 f"the work its files still want, counted: proxies and faces for all three, no sound to transcribe ({w})")
        from editbrain_shell.kinds import project_media as PMK
        rows = {f["media"]["key"]: f for f in m["files"]}
        c.expect(sorted(k for k, f in rows.items() if PMK.shows(f, "no_proxies")) == sorted(rows) and not any(PMK.shows(f, "no_transcript") for f in rows.values())
                 and not any(PMK.shows(f, "not_used") for f in rows.values()) and all(PMK.shows(f, "all") for f in rows.values()),
                 "Show picks by what the engine says of each file: no proxies all three, not transcribed none (no sound), not used none")
        e.make_proxies(project=True, missing=True)
        t0 = time.time()
        while time.time() - t0 < 180 and e.project_media()["summary"]["work"]["proxies"]["left"]:
            time.sleep(0.5)
        w = e.project_media()["summary"]["work"]["proxies"]
        c.expect(w == {"done": 3, "left": 0}, f"MakeProxies with project, missing: the project's three files, its own and the one it uses ({w}, {time.time() - t0:.1f} s)")
        m2 = e.project_media(others=True)
        c.expect(len(m2["files"]) == 3 and all(f["projects"] == [] for f in m2["files"]),
                 f"with others: no other project uses them ({[f['projects'] for f in m2['files']]})")

        print("== projects and libraries")
        unused = fresh_library(test_media("project_media_unused"))
        made.append(unused)
        u = e.wait_ingest(e.ingest(unused, [green], transcribe=False, faces=False), timeout=300)[0]
        c.expect(u["state"] == "done", f"a library no project uses ({u['state']}: {u['note']})")
        first = os.path.join(a.dir, f"{NAME}.ebp")
        shared_key = own[0]["media"]["key"]
        e.close_project()
        try:
            e.make_proxies(project=True, missing=True)
            c.expect(False, "MakeProxies with project and no project open: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("no project is open" in str(ex), f"MakeProxies with project and no project open: refused, saying so ({ex})")
        e.open_project(os.path.join(a.dir, f"{NAME} 2.ebp"))
        b = e.add_object("editbrain.bin", {"editbrain.name": "Borrowed", CONTENTS: []})
        e.put_in_bin(b, media=[{"key": shared_key, "name": "borrowed"}])
        m3 = e.project_media(others=True)
        c.expect(m3["summary"]["library"] is None and [f["media"]["key"] for f in m3["files"]] == [shared_key] and m3["files"][0]["projects"] == [NAME],
                 f"the second project: no library of its own, the one file it borrows, used by the first too ({[(f['media']['key'], f['projects']) for f in m3['files']]})")
        t0 = time.time()
        pl = e.projects_and_libraries()
        took = time.time() - t0
        # By path: a run before may have left projects of the same names among the recent ones.
        by = {p["path"]: p for p in pl["projects"]}
        second = os.path.join(a.dir, f"{NAME} 2.ebp")
        one, two = by.get(first), by.get(second)
        c.expect(one is not None and two is not None and two["open"] and not one["open"] and pl["open"] == second,
                 f"both projects listed, the second open ({sorted(p['name'] for p in pl['projects'])}, {took:.2f} s)")
        c.expect(one["library"] is not None and one["library"]["id"] == s["library"] and one["library"]["media"] == 2 and one["library"]["parts"][0]["location"] == LOCATION,
                 f"the first's own library, its parts and where ({one['library']})")
        c.expect([x["files"] for x in one["uses"]] == [1] and one["uses"][0]["id"] == s["others"][0]["id"],
                 f"the first uses one file of another library ({one['uses']})")
        c.expect([(x["name"], x["files"]) for x in one["shares_with"]] == [(f"{NAME} 2", 1)] and two["library"] is None and [(x["id"], x["files"]) for x in two["uses"]] == [(s["library"], 1)],
                 f"they share a file: the first's library's, which the second uses ({one['shares_with']}; {two['uses']})")
        c.expect(any(x["id"] == e.list_media(unused)[0].key.split("#")[0] for x in pl["unused"]) and not any(x["id"] == s["library"] for x in pl["unused"]),
                 f"the library nobody uses is among the unused, the project's own isn't ({[x['name'] for x in pl['unused']][:6]})")
        window(c, e, first, second, e.list_media(unused)[0].key.split("#")[0])
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        e.set_project_folder("project_media_check", "")
        for lib in made:
            shutil.rmtree(lib, ignore_errors=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Project media check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
