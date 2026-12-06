"""Library parts and the storage table: a project's one library spread over drives.

    .venv/bin/python python/library_parts_check.py --dir /tmp/parts

Two media locations of the check's own (A and B) make the storage table, A first. No
drive is filled: A is made "full" by keeping free just under what its drive has free,
and the check's clips (under 100 MB) and parts are taken away at the end. That margin
is 2 MB of the drive's own free space, so the check runs by itself, not in a lane beside
checks that write to the same drive.
- Status says this machine's name; SetMachineName refuses a name with _ or ? or none, and
  names it partsbox, which the parts below are named by. SetStorage refuses an unknown location, a negative
  amount and a location twice; GetStorage lists the table in order with each drive's space.
- A new project's first ingest makes its library's first part in A, named
  <project>_<id, first 6>_<machine>, the project keeping the library's id; a source named
  "take: 1" goes in as a copy named with "take- 1".
- A kept so full that the next copy would pass it: the job is not begun ("full"), then
  moved into a new part in B, <project>_<id>_<machine>_part2, and done there; the project
  still keeps the one library, and the libraries list shows both parts as its, this
  machine's, numbered 1 and 2.
- The next ingest goes straight into part 2 (the latest with room).
- No destination with room: ingest refused, naming each destination's space.
- ABOUT THIS LIBRARY.txt in both parts, written once ingest is done: the library's name
  and id, part 1 of 2 and 2 of 2, the other part's folder, the project using it.
- The Project media tab: its head names the library's two parts; it lists the files of
  both. Check files: a file taken away is missing (its name in the warning color, the
  head saying 1 missing), and all there once put back and checked again.
- Rename library folders to match: part 1 renamed by hand ("Parts from before"); a dry
  run says it would be named back, part 2 the same, renaming nothing; done, it is, and
  the library, its media and a picture of it are found there.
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

NAME = "Parts Check"
ABOUT = "ABOUT THIS LIBRARY.txt"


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
    locs = {n: os.path.join(d, n) for n in ("parts-a", "parts-b")}
    for p in locs.values():
        os.makedirs(p)
    os.makedirs(os.path.join(d, "projects"))
    srcs = []
    for i, name in enumerate(("take: 1", "take 2", "take 3", "take 4")):
        src = os.path.join(d, f"{name}.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=24:duration={10 + i}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", src], check=True)
        srcs.append(src)
    was = [(s.location, s.keep_free_gb) for s in e.status().storage]

    def wait(jobs, secs=120, done=("done", "rejected", "failed", "moved")):
        want = {(j["library"], j["job"]) for j in jobs}
        t0 = time.time()
        while time.time() - t0 < secs:
            got = [j for j in e.status().ingest if (j.library, j.job) in want]
            if got and all(j.state in done for j in got):
                return got
            time.sleep(0.1)
        return [j for j in e.status().ingest if (j.library, j.job) in want]

    def free_gb(p):
        return shutil.disk_usage(p).free / 1e9  # statvfs's f_bavail * f_frsize, on Windows too

    try:
        try:
            e.close_project()
        except EngineError:
            pass
        for n, p in locs.items():
            e.set_media_location(n, p)
        machine_was = e.status().machine
        c.expect(bool(machine_was) and "/" not in machine_was, f"status says this machine's name ({machine_was!r})")
        for bad in ("a_b", "what?", ""):
            try:
                e.set_machine_name(bad)
                c.expect(False, f"the machine named {bad!r} refused")
            except EngineError as ex:
                c.expect(True, f"the machine named {bad!r} refused ({ex})")
        e.set_machine_name("partsbox")
        machine = e.status().machine
        c.expect(machine == "partsbox", f"and named partsbox ({machine})")

        print("== the storage table")
        for bad, why in (([("nowhere", 1)], "an unknown location"), ([("parts-a", -1)], "a negative amount"), ([("parts-a", 1), ("parts-a", 2)], "a location twice")):
            try:
                e.set_storage(bad)
                c.expect(False, f"{why} refused")
            except EngineError as ex:
                c.expect(True, f"{why} refused ({ex})")
        e.set_storage([("parts-a", 0), ("parts-b", 0)])
        rows = e.storage()
        c.expect([r["location"] for r in rows] == ["parts-a", "parts-b"] and all(r["free_bytes"] > 0 and r["total_bytes"] >= r["free_bytes"] and r["room"] for r in rows),
                 f"GetStorage lists the table in order with each drive's space ({[(r['location'], r['room']) for r in rows]})")

        print("== the first part")
        e.open_project(os.path.join(d, "projects", NAME + ".ebp"))
        jobs = e.ingest("", [srcs[0]])
        lib = jobs[0]["library_id"]
        first = jobs[0]["library"]
        want = f"{NAME}_{lib[:6]}_{machine}"
        c.expect(os.path.dirname(first) == locs["parts-a"] and os.path.basename(first) == want, f"made in A as {want} ({first})")
        got = wait(jobs)
        c.expect(got and got[0].state == "done", f"and the file goes in ({[j.state + ' ' + j.note for j in got]})")
        c.expect(e.view(1).get(1, {}).get("editbrain.library") == lib, "the project keeps the library's id")
        names = [os.path.basename(m.path) for m in e.list_media(first)]
        c.expect(any("take- 1" in n for n in names) and not any(":" in n for n in names), f"take: 1 is copied in as {names}")

        print("== A full: a second part in B")
        e.set_storage([("parts-a", max(free_gb(locs["parts-a"]) - 0.002, 0)), ("parts-b", 0)])
        jobs = e.ingest("", [srcs[1]])
        c.expect(jobs[0]["library"] == first, "the ingest is asked of the first part, which still has room above what is kept")
        got = wait(jobs)
        moved = got[0] if got else None
        c.expect(moved is not None and moved.state == "moved" and moved.moved_library, f"the job is not begun and is moved ({moved and (moved.state, moved.note)})")
        second = moved.moved_library if moved else ""
        want2 = f"{NAME}_{lib[:6]}_{machine}_part2"
        c.expect(os.path.dirname(second) == locs["parts-b"] and os.path.basename(second) == want2, f"into a new part in B, {want2} ({second})")
        got2 = wait([{"library": second, "job": moved.moved_job}]) if moved else []
        c.expect(got2 and got2[0].state == "done", f"and done there ({[j.state + ' ' + j.note for j in got2]})")
        c.expect(e.view(1).get(1, {}).get("editbrain.library") == lib, "the project still keeps the one library")
        parts = sorted((r for r in e.libraries() if r.get("library") == lib), key=lambda r: r["part"])
        c.expect([(r["path"], r["machine"], r["part"]) for r in parts] == [(first, machine, 1), (second, machine, 2)],
                 f"the libraries list shows both parts as the library's, this machine's, 1 and 2 ({[(os.path.basename(r['path']), r['machine'], r['part']) for r in parts]})")

        print("== the next ingest goes into part 2")
        jobs = e.ingest("", [srcs[2]])
        c.expect(jobs[0]["library"] == second, f"straight into part 2 ({jobs[0]['library']})")
        got = wait(jobs)
        c.expect(got and got[0].state == "done", f"done ({[j.state for j in got]})")

        print("== another person, or this one on another machine: no library in their view")
        # Their view of the project has no library (it's kept per person): the library made
        # for this project is found by its catalogs, not a new one made.
        e.set_view(1, "editbrain.library", remove=True)
        jobs = e.ingest("", [srcs[2]])
        c.expect(jobs and jobs[0]["library"] in (first, second), f"into a part of the project's library, not a new one ({jobs and jobs[0]['library']})")
        c.expect(e.view(1).get(1, {}).get("editbrain.library") == lib, "and their view keeps that library")
        rows = e.libraries()
        pid = next(((r.get("project") or {}).get("id") for r in rows if r.get("library") == lib and r.get("project")), None)
        libs = {r.get("library") for r in rows if pid and (r.get("project") or {}).get("id") == pid}
        c.expect(pid is not None and libs == {lib}, f"the project still has one library ({libs})")

        print("== nowhere with room")
        e.set_storage([("parts-a", 1e6), ("parts-b", 1e6)])
        try:
            e.ingest("", [srcs[3]])
            c.expect(False, "refused when no destination has room")
        except EngineError as ex:
            c.expect("parts-a" in str(ex) and "parts-b" in str(ex), f"refused when no destination has room, naming each ({ex})")

        print("== ABOUT THIS LIBRARY.txt")
        texts = {}
        t0 = time.time()
        while time.time() - t0 < 10:
            texts = {p: open(os.path.join(p, ABOUT), encoding="utf-8").read() for p in (first, second) if os.path.isfile(os.path.join(p, ABOUT))}
            if len(texts) == 2 and all("2 of 2" in t or "1 of 2" in t for t in texts.values()):
                break
            time.sleep(0.2)
        for p, n in ((first, "1 of 2"), (second, "2 of 2")):
            t = texts.get(p, "")
            c.expect(lib in t and n in t and NAME in t and "Project media tab" in t and os.path.basename(second if p == first else first) in t,
                     f"{os.path.basename(p)}'s says the library, {n}, the other part, the project, and to use the Project media tab")

        print("== the Project media tab")
        from PySide6 import QtWidgets

        from editbrain_shell import layout as L
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)
        try:
            settle(1.0)
            from editbrain_shell import actions as A
            from editbrain_shell import activity as AC
            from editbrain_shell import file_check as FC
            A.run(A.Context(sh, None), "bin.project_media")
            h = sh.widgets["project_media"]
            m = h.instance

            def read():
                m.files = []
                m.read()
                t0 = time.monotonic()
                while not m.files and time.monotonic() - t0 < 10:
                    settle(0.05)
            read()
            c.expect(m.parts.text().startswith("2 parts: ") and "parts-a · " in m.parts.text() and "parts-b · " in m.parts.text() and m.table.topLevelItemCount() == 3,
                     f"the Project media tab: its library's two parts in its head, the files of both ({m.parts.text()!r}, {m.table.topLevelItemCount()})")

            print("== Check files")
            state = lambda: sorted("missing" if f["missing"] else "" for f in m.files)  # noqa: E731
            checks = FC.of(sh)

            def check_files():
                A.run(A.Context(sh, h.panel), "media.check_files")
                t0 = time.monotonic()
                seen = False
                while (checks.busy() or checks.ended is not None and not m.files) and time.monotonic() - t0 < 20:
                    seen = seen or any("Checking files" in x for x in AC.shell_parts(sh)[0])
                    settle(0.02)
                read()
                return seen
            c.expect(m.checked.text() == "3 files · not checked yet" and state() == ["", "", ""] and m.check.text() == "Check files",
                     f"the files listed from the catalog, none looked for: the head says they were never checked ({m.checked.text()!r})")
            gone = m.files[0]["media"]["path"]
            os.rename(gone, gone + ".away")
            read()
            c.expect(state() == ["", "", ""], "a file taken away is not looked for by listing the library")
            check_files()
            whole = lib
            found = FC.last(e, whole)
            c.expect(found is not None and found["files"] == 3 and len(found["missing"]) == 1 and state() == ["", "", "missing"],
                     f"Check files: the file that is gone is missing ({state()}, {found and sorted(found['missing'])})")
            item = next((m.table.topLevelItem(i) for i in range(m.table.topLevelItemCount()) if "Not found" in m.table.topLevelItem(i).toolTip(0)), None)
            c.expect(item is not None and item.foreground(0).color() == m.ctx.theme.color("warn"), "its name in the warning color, its tip saying so")
            c.expect(m.checked.text().startswith("3 files · checked today ") and m.checked.text().endswith(": 1 missing"), f"and the head says what it found and when ({m.checked.text()!r})")
            os.rename(gone + ".away", gone)
            read()
            c.expect(state() == ["", "", "missing"], "put back, it reads missing until the files are checked again (the last check stands)")
            check_files()
            c.expect(state() == ["", "", ""] and m.checked.text().endswith(": all there"), f"checked again: all there ({m.checked.text()!r})")
            from editbrain import runtime
            os.remove(os.path.join(runtime.cache_dir(), "file-checks", f"{whole}.json"))
        finally:
            sh.close()
            settle(0.3)

        print("== Rename library folders to match")
        old = os.path.join(locs["parts-a"], "Parts from before")
        counts = lambda: (len(e.list_media(lib)), len(e.list_media(first)), len(e.list_media(second)))  # noqa: E731
        before = counts()
        os.rename(first, old)  # as a library from before parts were named, or a project renamed
        plan = {os.path.basename(r["from"]): r for r in e.rename_library_folders(lib, dry_run=True)}
        c.expect(plan.get("Parts from before", {}).get("state") == "renamed" and os.path.basename(plan["Parts from before"]["to"]) == want
                 and plan.get(os.path.basename(second), {}).get("state") == "same" and os.path.isdir(old),
                 f"a dry run says the part from before would be {want}, part 2 is named so already, and renames nothing ({[(k, r['state']) for k, r in plan.items()]})")
        done = e.rename_library_folders(lib)
        c.expect(os.path.isdir(first) and not os.path.exists(old) and [r["state"] for r in done].count("renamed") == 1, f"renamed back to {want}")
        n = counts()
        c.expect(n == before and n[1] > 0, f"the library and its media are found where they are now (by its id, part 1, part 2: {n}, before {before})")
        # A file of it is read from the new place: a picture of it is made.
        m1 = next(m for m in e.list_media(first) if m.width)
        clip = e.add_clip("renamed", f"{lib}#{m1.id}")
        th = e.thumbnails([clip], width=64)
        t0 = time.time()
        while th[0]["pending"] and time.time() - t0 < 10:
            time.sleep(0.2)
            th = e.thumbnails([clip], width=64)
        c.expect(not th[0]["pending"] and not th[0]["error"] and th[0]["width"] == 64, f"and a picture of its media is made from there ({th[0]['error'] or th[0]['width']})")
    finally:
        try:
            e.close_project()
        except EngineError:
            pass
        e.set_storage(was)
        try:
            e.set_machine_name(machine_was)
        except (EngineError, NameError):
            pass
        for n in locs:
            try:
                e.set_media_location(n, "")
            except EngineError:
                pass
        # Nothing left behind: the drive is never filled (A is "full" by what is kept free
        # there, set just under its free space), and the clips and parts go.
        shutil.rmtree(d, ignore_errors=True)
    print(f"Library parts check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
