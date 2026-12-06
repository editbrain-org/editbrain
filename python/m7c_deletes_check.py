"""Careful deletes through the engine: TrashMedia and TrashProject with its media.

    .venv/bin/python python/m7c_deletes_check.py --dir /tmp/m7del

Media: a DNxHR HQ file (indexed in place: the original itself) and H.264 files (copied
by ingest, the original left where it was). Project A cuts the DNxHR file and one copy
into a sequence, holds another copy in a bin only, and has a render put in its Renders
bin; project B holds a copy A also cuts. Deleting media is refused, all or none, for
the original in place, for a file cut in and for one in bins unless that is allowed,
each said by its clip's name (never the library's numbered file) with where it is used:
the sequence, the bin holding that sequence and the project; the bins and project; allowed, the copy goes to the Trash and out of its
library, the camera original staying. Deleting A with its media: a dry run says what
each file would do; a wrong name is refused with nothing moved; done, A's copies go,
the original in place, the file B shares and the render's own file stay, the project
file goes and a manifest lists every move. With trash_renders the render's file goes
too. Everything this check puts in the Trash it takes out again.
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
from check_media import fresh_library, prune_project_libraries  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, Refused, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("m7f")
prune_project_libraries(os.path.dirname(LIBRARIES), "deletes A", "deletes B", "deletes C")  # the libraries its projects of runs before were given
FLICKS = 705_600_000
F = FLICKS * 1001 // 24000
CONTENTS = "editbrain.contents"


def make(dir):
    out = {}
    v = ["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24000/1001", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "2"]
    for name, args in (("inplace.mov", ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p", "-c:a", "pcm_s24le", "-ac", "1"]),
                       ("cam.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]),
                       ("binned.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]),
                       ("shared.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]),
                       ("unused.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"])):
        p = os.path.join(dir, name)
        if not os.path.isfile(p):
            subprocess.run(["ffmpeg", "-v", "error", "-y", *v, *args, p], check=True)
        out[name.split(".")[0]] = p
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = make(os.path.join(a.dir))
    out = os.path.join(a.dir, "out")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    st = e.status()
    was = CM.output_was(st)
    library = fresh_library(LIBRARIES)
    trashed = []  # what this check put in the Trash, to take out again

    def keep(paths):
        trashed.extend(p for p in paths if p)

    def project(name):
        p = os.path.join(a.dir, name + ".ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(p + ext):
                os.remove(p + ext)
        shutil.rmtree(os.path.splitext(p)[0] + " Bins", ignore_errors=True)
        return p

    def wait_ingest(jobs):
        t0 = time.time()
        keys = {}
        while time.time() - t0 < 300 and len(keys) < len(jobs):
            for j in e.status().ingest:
                for want in jobs:
                    if j.library == want["library"] and j.job == want["job"] and j.state in ("done", "rejected", "failed"):
                        keys[want["source"]] = j.key
            time.sleep(0.2)
        return keys

    def media_in(lib):
        return {m.path for m in e.list_media(lib)}

    try:
        e.set_output(folder=out, takeover=True)
        e.close_project()
        keys = wait_ingest(e.ingest(library, list(src.values())))
        k = {n: keys.get(p) for n, p in src.items()}
        c.expect(all(k.values()), f"the test media ingested ({sorted(n for n, v in k.items() if v)})")
        listed = {m.id: m for m in e.list_media(library)}
        files = {n: listed[int(k[n].split("#")[1])].path for n in k}
        c.expect(files["inplace"] == src["inplace"] and files["cam"] != src["cam"],
                 f"DNxHR is used in place, H.264 is copied ({files['inplace']}, {files['cam']})")

        b_path = project("deletes B")
        e.open_project(b_path)
        sb = e.add_clip("shared", k["shared"])
        e.add_object("editbrain.bin", {"editbrain.name": "B bin", CONTENTS: [sb]})
        e.close_project()

        a_path = project("deletes A")
        e.open_project(a_path)
        seq = e.add_sequence("A cut", (24000, 1001), size=(1920, 1080))
        v1 = e.add_track(seq, "video", "V1")
        clips = {n: e.add_clip(n, k[n]) for n in ("inplace", "cam", "binned", "shared")}
        e.add_object("editbrain.bin", {"editbrain.name": "A bin", CONTENTS: list(clips.values())})
        e.add_object("editbrain.bin", {"editbrain.name": "Edits", CONTENTS: [seq]})
        for i, n in enumerate(("inplace", "cam", "shared")):
            e.edit_source("overwrite", seq, clips[n], ["V1"], 0, 24 * F, i * 24 * F, patch={"V1": v1})
        job = e.render(seq, "H.264", 0, 24, bin="Renders")
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next(r for r in e.status().renders if r.id == job)
            if j.state in ("failed", "cancelled") or "Renders" in j.note:
                break
            time.sleep(0.1)
        c.expect("in Renders" in j.note, f"a render is put in A's Renders bin ({j.state} {j.note})")
        render_file = j.path
        rendered = [o for o in e.objects("editbrain.clip") if o["props"].get("editbrain.rendered")]
        c.expect(len(rendered) == 1, "its clip is marked as a render")

        print("== deleting media")
        plan = {r["key"]: r for r in e.trash_media([k["inplace"], k["cam"], k["binned"], k["unused"]], dry_run=True)}
        why = {n: plan[k[n]]["refused"] for n in ("inplace", "cam", "binned", "unused")}
        c.expect(why["inplace"] and "original" in why["inplace"], f"the original in place is refused ({why['inplace']})")
        c.expect(why["cam"] == "cam is cut into the sequence A cut in the bin Edits, in the project deletes A",
                 f"one cut in is refused, naming its clip, the sequence, the bin holding it and the project ({why['cam']})")
        c.expect(why["binned"] == "binned is in the bin A bin, in the project deletes A: its clips would go offline",
                 f"one in bins only is refused unless allowed, naming its clip, the bin and the project ({why['binned']})")
        c.expect(plan[k["cam"]].get("name") == "cam", f"the dry run names each file's clip ({plan[k['cam']].get('name')})")
        c.expect(why["unused"] is None, "one used nowhere is not")
        try:
            e.trash_media([k["unused"], k["cam"]])
            refused = None
        except Refused as ex:
            refused = str(ex)
        except EngineError as ex:
            refused = f"not as refused: {ex}"
        c.expect(refused and "cut into" in refused and os.path.exists(files["unused"]), f"all or none: nothing goes ({refused})")
        r = e.trash_media([k["binned"]], bins_ok=True)
        keep([r[0]["trashed"]])
        c.expect(r[0]["trashed"] and not os.path.exists(files["binned"]) and os.path.exists(r[0]["trashed"]) and os.path.exists(src["binned"]),
                 "allowed, the copy goes to the Trash and the camera original stays")
        c.expect(files["binned"] not in media_in(library), "and out of its library")
        info = {x["id"]: x for x in e.clips([clips["binned"]])}.get(clips["binned"], {})
        c.expect(info.get("error") or not info.get("online", True), f"its clip is offline ({info})")
        r = e.trash_media([k["unused"]])
        keep([r[0]["trashed"]])
        c.expect(r[0]["trashed"] and not os.path.exists(files["unused"]), "one used nowhere goes")

        print("== deleting a project with its media")
        e.close_project()
        plan = e.trash_project(a_path, with_media=True, dry_run=True)
        acts = {f["key"]: f["action"] for f in plan["files"]}
        rkey = next(f["key"] for f in plan["files"] if f["rendered"])
        c.expect(acts.get(k["inplace"]) == "keep original" and acts.get(k["cam"]) == "trash" and acts.get(k["shared"]) == "keep shared"
                 and acts.get(k["binned"]) == "missing" and acts.get(rkey) in ("trash", "keep render"),
                 f"a dry run says what each file would do ({sorted(acts.values())})")
        shared_row = next(f for f in plan["files"] if f["key"] == k["shared"])
        c.expect([o["name"] for o in shared_row["others"]] == ["deletes B"], f"naming the other project using one ({shared_row['others']})")
        c.expect(plan["sequences"] == 1 and plan["bins"] == 3 and plan["bytes"] > 0, f"with the project's counts and the size to go ({plan['bytes']} bytes)")
        try:
            e.trash_project(a_path, with_media=True, name="deletes")
            wrong = None
        except EngineError as ex:
            wrong = str(ex)
        c.expect(wrong and "type the project's name" in wrong and os.path.exists(a_path) and os.path.exists(files["cam"]),
                 f"a wrong name is refused, nothing moved ({wrong})")
        done = e.trash_project(a_path, with_media=True, name="deletes A")
        manifest = done.get("manifest")
        moved = json.load(open(manifest, encoding="utf-8"))["moved"] if manifest and os.path.exists(manifest) else []
        keep([m["now"] for m in moved] + [manifest])
        c.expect(not os.path.exists(a_path) and not os.path.exists(files["cam"]) and os.path.exists(src["cam"]),
                 "the project file and A's copy go; the camera original stays")
        c.expect(os.path.exists(src["inplace"]) and os.path.exists(files["shared"]) and os.path.exists(render_file),
                 "the original in place, the file B shares and the render's own file stay")
        c.expect(moved and moved[-1]["was"] == a_path or any(m["was"] == a_path for m in moved[-3:]),
                 f"the project file last, and a manifest of every move ({len(moved)} moves)")
        c.expect(files["cam"] not in media_in(library) and files["shared"] in media_in(library), "the copy leaves its library; the shared one stays")

        print("== with the renders")
        c_path = project("deletes C")
        e.open_project(c_path)
        seq = e.add_sequence("C cut", (24000, 1001), size=(1920, 1080))
        v1 = e.add_track(seq, "video", "V1")
        sc = e.add_clip("shared", k["shared"])
        e.edit_source("overwrite", seq, sc, ["V1"], 0, 24 * F, 0, patch={"V1": v1})
        job = e.render(seq, "H.264", 0, 24, bin="Renders")
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next(r for r in e.status().renders if r.id == job)
            if j.state in ("failed", "cancelled") or "Renders" in j.note:
                break
            time.sleep(0.1)
        e.close_project()
        done = e.trash_project(c_path, with_media=True, name="deletes C", trash_renders=True)
        manifest = done.get("manifest")
        moved = json.load(open(manifest, encoding="utf-8"))["moved"] if manifest and os.path.exists(manifest) else []
        keep([m["now"] for m in moved] + [manifest])
        c.expect(not os.path.exists(j.path) and any(m["was"] == j.path for m in moved), "with trash_renders the render's own file goes too")
        c.expect(os.path.exists(files["shared"]), "and B's file still stays")
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        for p in trashed:
            info = os.path.join(os.path.dirname(os.path.dirname(p)), "info", os.path.basename(p) + ".trashinfo")
            for x in (p, info):
                if os.path.isdir(x):
                    shutil.rmtree(x, ignore_errors=True)
                elif os.path.exists(x):
                    os.remove(x)
        e.clear_rendered()
        e.set_output(folder=was[0], takeover=was[1])
        shutil.rmtree(library, ignore_errors=True)
    print(f"M7c deletes check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
