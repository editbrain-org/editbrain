"""Relinking media, and gathering a project's media into its own library.

    .venv/bin/python python/gather_check.py --dir /tmp/gather

- RelinkMedia moves the open project from one media to another: a clip's track and an
  item placed straight from the file play the other, one undo step that undo takes
  back; refused for a key not in its library, or the same key.
- A file dropped on a bin in a project with no library yet, with several media
  locations, asks where to make it; turned down, nothing is ingested; answered, the
  library is made there, the clip in the bin; a drop's clip is never made in another
  project opened meanwhile.
- The Project media tab's ⋯ has Gather. Gathering: of two files the project uses from another library, the one
  its own library has already (ingested from the same file) is relinked at once, the
  other is ingested into it and relinked once in; then every key the project uses is in
  its own library, and gathering again says there is nothing to do.
- Used in names the sequences, then the bins. Gathered, the library left is used by no
  project: the Projects and libraries window lists it as unused, and Delete… there puts
  its folder in the Trash and it is no longer listed.
"""

import argparse
import glob
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, prune_project_libraries  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import SOURCE, Check, F  # noqa: E402

FOLDER = "gather-check"
LOCATION = "test-media"
SECOND = "gather-check-second"
NAME = "gather check"
CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets

    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    folder = os.path.join(a.dir, "projects")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    root = e.status().media_locations[LOCATION]
    prune_project_libraries(root, NAME, NAME + " 2")
    second = os.path.join(a.dir, "second-location")
    shutil.rmtree(second, ignore_errors=True)
    os.makedirs(second)
    other = fresh_library(test_media("gather"))
    made = [other]
    trashed = []  # what this check put in the Trash, to take out again
    b_src = os.path.join(a.dir, "other.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:size=640x360:rate=24000/1001:duration=3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", b_src], check=True)

    def wait(jobs, secs=300):
        want = {(j["library"], j["job"]) for j in jobs}
        t0 = time.time()
        while time.time() - t0 < secs:
            got = [j for j in e.status().ingest if (j.library, j.job) in want]
            if got and all(j.state in ("done", "rejected", "failed", "cancelled") for j in got):
                return got
            time.sleep(0.2)
        return []

    def path(name):
        return os.path.join(folder, name + ".ebp")

    def used():
        listed = e.projects(media=True)
        return set(next(p["summary"]["media"] for p in listed["projects"] if p["path"] == listed["open"]))

    sh = None
    try:
        e.close_project()
        e.set_project_folder(FOLDER, folder)

        print("== relinking")
        e.open_project(path(NAME))
        by_source = {os.path.basename(j.source): j.key for j in wait(e.ingest(other, [SOURCE, b_src]))}
        a_key, b_key = by_source[os.path.basename(SOURCE)], by_source[os.path.basename(b_src)]
        own = wait(e.ingest("", [SOURCE], location=LOCATION))
        made.append(own[0].library)
        mine = e.view(1).get(1, {}).get("editbrain.library")
        here = own[0].key
        clip = e.add_clip("cam", a_key)
        b_clip = e.add_clip("other", b_key)
        e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: [clip, b_clip]})
        seq = e.add_sequence("scene", (24000, 1001))
        v1 = e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)
        straight = e.overwrite(v1, 48 * F, a_key, 0, 24 * F)

        def media_of():
            tracks = e.object(clip)["props"]["editbrain.tracks"]
            item = next(it for t in e.timeline(seq)["tracks"] for it in t["items"] if it["id"] == straight)
            return [t["media"] for t in tracks], (item["source"].get("Media") or {}).get("media")
        got = e.relink_media(a_key, here)
        now = media_of()
        c.expect(got == {"clips": 1, "items": 1} and set(now[0]) == {here} and now[1] == here,
                 f"a clip's tracks and an item placed straight from the file play the other ({got}, {now})")
        e.undo()
        now = media_of()
        c.expect(set(now[0]) == {a_key} and now[1] == a_key, f"one undo step: undone, back as they were ({now})")
        for bad, why in ((f"{mine}#999", "a key not in its library"), (a_key, "the same key")):
            try:
                e.relink_media(a_key, bad)
                c.expect(False, f"refused for {why}")
            except Exception as ex:  # noqa: BLE001
                c.expect(True, f"refused for {why} ({str(ex)[:60]})")

        print("== the shell")
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)
        settle(1.0)

        print("== a bin drop with no library yet")
        e.close_project()
        e.open_project(path(NAME + " 2"))
        settle(0.5)
        e.set_media_location(SECOND, second)
        b = e.add_object("editbrain.bin", {"editbrain.name": "Drops"})
        settle(0.5)
        sh.widgets["bins"].instance.open_bin(b)
        settle(0.5)
        host = sh.widgets[f"bin-{b}"]
        before = len(e.status().ingest)
        sh.answers = [None]
        got = host.instance.ingest(paths=[b_src])
        c.expect(got == [] and len(e.status().ingest) == before and not e.view(1).get(1, {}).get("editbrain.library"),
                 "several media locations: asked where to make its library; turned down, nothing ingested")
        sh.answers = [SECOND]
        jobs = host.instance.ingest(paths=[b_src])
        done = wait(jobs)
        made.append(jobs[0]["library"] if jobs else "")
        settle(1.5)
        c.expect(len(e.objects("editbrain.clip")) == 1, "and its clip made in the bin")
        c.expect(done and done[0].state == "done" and os.path.dirname(os.path.normpath(jobs[0]["library"])) == os.path.normpath(second),
                 f"answered: its library made in that location ({jobs and jobs[0]['library']})")
        sh.answers = []
        e.close_project()
        e.set_media_location(SECOND, "")

        print("== gathering")
        e.open_project(path(NAME))
        clips_1 = len(e.objects("editbrain.clip"))
        settle(1.5)
        c.expect(len(e.objects("editbrain.clip")) == clips_1, "the bin's drop made its clip in its own project, none in the next one opened")
        A.run(A.Context(sh, None), "bin.project_media")
        h = sh.widgets["project_media"]
        tab = h.instance
        tctx = A.Context(sh, h.panel)
        # The tab reads the project's media on a thread, and offers Gather only once it has
        # its library: waited for, not a fixed time (half a second was too short for an
        # engine that has been through a whole run, and the menu's Gather did nothing).
        t0 = time.time()
        while not tab.summary.get("library") and time.time() - t0 < 30:
            settle(0.1)
        c.expect(used() >= {a_key, b_key}, "the project uses two files from another library")
        seen = []
        real = QtWidgets.QMenu

        class Seen(real):
            def exec(self, *a):
                seen.extend((x.text(), x) for x in self.actions() if x.text())
        QtWidgets.QMenu = Seen
        try:
            tab.more_menu(QtCore.QPoint(5, 5))
        finally:
            QtWidgets.QMenu = real
        gather = next((x for t, x in seen if t.startswith("Gather this project's media")), None)
        c.expect(gather is not None and gather.isEnabled(), f"the Project media tab's ⋯ has Gather, to be chosen ({[t for t, _ in seen]})")
        if gather is not None:
            gather.trigger()
        settle(0.3)
        tracks = e.object(clip)["props"]["editbrain.tracks"]
        c.expect({t["media"] for t in tracks} == {here}, f"the one its library has (the same file) relinked at once ({tracks[0]['media']})")
        b_in = lambda: {t["media"].split("#")[0] for t in e.object(b_clip)["props"]["editbrain.tracks"]} == {mine}  # noqa: E731
        t0 = time.time()
        while not b_in() and time.time() - t0 < 120:
            settle(0.3)
        b_now = {t["media"] for t in e.object(b_clip)["props"]["editbrain.tracks"]}
        c.expect(b_in(), f"the other ingested into it, and relinked once in ({b_now})")
        keys = used()
        c.expect(keys and all(k.split("#")[0] == mine for k in keys if "#" in k), f"every key the project uses in its own library ({sorted(keys)})")
        A.run(tctx, "media.gather")
        said = sh.windows[0].statusBar().currentMessage()
        c.expect(said == "All of this project's media is in its own library", f"gathered again: nothing to do, and says so ({said!r})")

        print("== the Project media tab's Used in, and deleting the library left")
        tab.read()
        t0 = time.perf_counter()
        texts = []
        while time.perf_counter() - t0 < 10:
            settle(0.1)
            texts = [tab.table.topLevelItem(i).text(4) for i in range(tab.table.topLevelItemCount())]
            if any(t.startswith("scene · Dailies") for t in texts):
                break
        c.expect(any(t.startswith("scene · Dailies") for t in texts), f"Used in names the sequences, then the bins ({texts})")
        from editbrain_shell import projects_window as PW
        listing = lambda: e.projects_and_libraries()  # noqa: E731
        other_id = next(l["id"] for l in e.libraries() if os.path.realpath(l["path"]).rstrip("/") == os.path.realpath(other).rstrip("/"))
        c.expect(other_id in {u["id"] for u in listing()["unused"]}, "gathered, the library left is used by no project: listed as unused in the Projects and libraries window")
        deleted = PW.delete(A.Context(sh, None), other_id, sure=True)
        settle(0.3)
        gone = not os.path.exists(other) and all(l["id"] != other_id for l in e.libraries())
        c.expect(gone, f"Delete… takes it away: its folder in the Trash, no longer listed (folder there {os.path.exists(other)})")
        if gone and sys.platform == "darwin":
            trashed.extend((deleted or {}).get("trashed") or [])  # Finder's Trash: where the engine said
        elif gone:
            trashed.extend(glob.glob(os.path.join(e.folders()["trash"] or "", "files", os.path.basename(other) + "*")))
        sh.answers = []
    finally:
        if sh is not None:
            sh.quit()
        try:
            e.set_media_location(SECOND, "")
        except Exception:  # noqa: BLE001
            pass
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        e.set_project_folder(FOLDER, "")
        for d in made:  # every library this run made, so the checks' location does not fill up
            if d:
                shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(second, ignore_errors=True)
        for p in trashed:
            info = os.path.join(os.path.dirname(os.path.dirname(p)), "info", os.path.basename(p) + ".trashinfo")
            for x in (p, info):
                if os.path.isdir(x):
                    shutil.rmtree(x, ignore_errors=True)
                elif os.path.exists(x):
                    os.remove(x)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Gather check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
