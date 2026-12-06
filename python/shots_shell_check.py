"""Shots in the shell: the commands of Clip ▸ Shot (docs/shots.md).

    .venv/bin/python python/shots_shell_check.py --dir /tmp/shots_shell

The shell check's camera file cut in on V1 and A1, with a second, one-second piece after
it, the playhead parked on that piece; a bin Work open and used last.
- The Clip menu has a Shot submenu with the commands.
- Send the plate alone: the piece under the playhead is a shot, out.
- Take the result with none there: refused, saying where one is looked for.
- A result written, Take the result: its clip is in the bin used last and the piece
  plays version 1. A second result taken with another bin in front: it goes where the
  first is, the two one stack the bin shows, the newest on top.
- Play the original and Play the newest version.
- Say which shots are out says each shot and how it stands.
- The shot's clip in the timeline wears a tag saying how it stands: out, its result back
  (seen within a few seconds of the file arriving, nothing asked), the version it plays.
"""

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import correction as COR
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    st = e.status()
    was = CM.output_was(st)
    out = os.path.join(a.dir, "out")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        piece = e.edit_source("overwrite", seq, clip, ["V1"], 1000 * F, 24 * F, 2400 * F)["placed"][0]["item"]
        dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": [clip]})
        work = e.add_object("editbrain.bin", {"editbrain.name": "Work", "editbrain.contents": []})
        e.set_output(folder=out)
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(2410)
        sh = Shell(e)
        settle(1.5)

        def run(name, **kw):
            return A.ACTIONS[name].fn(A.Context(sh, sh.focused_panel()), **kw)

        def refused(name, **kw):
            try:
                run(name, **kw)
            except Exception as ex:  # noqa: BLE001
                return str(ex)
            return None

        def row():
            return next((s for s in e.shots(seq)["shots"] if s["item"] == piece), None)

        def until(state, secs=120):
            t0 = time.time()
            while time.time() - t0 < secs:
                r = row()
                if r and r["state"] == state:
                    return r
                settle(0.2)
            return row()

        def tagged(want, secs=8):
            t0 = time.time()
            while time.time() - t0 < secs:
                tl = COR.timeline_panel(sh)
                if tl is not None and tl.shots.get(piece) == want:
                    return want
                settle(0.2)
            tl = COR.timeline_panel(sh)
            return tl.shots.get(piece) if tl is not None else None

        def contents(b):
            return e.objects(ids=[b])[0]["props"]["editbrain.contents"]

        def front(b):
            sh.widgets["bins"].instance.open_bin(b)
            settle(0.5)
            sh.show_panel(f"bin-{b}")
            settle(0.3)

        print("== the menu")
        clip_menu = next(m for m in sh.windows[0].menuBar().findChildren(QtWidgets.QMenu) if m.title().replace("&", "") == "Clip")
        shot = next((q.menu() for q in clip_menu.actions() if q.menu() is not None and q.text() == "Shot"), None)
        names = [q.text() for q in shot.actions() if not q.isSeparator()] if shot else []
        c.expect(names == ["Send to Nuke", "Send to Fusion", "Send to Resolve", "Send the plate alone", "Take the result", "Play the original", "Play the newest version", "Say which shots are out", "Open the version's script", "Keep the saved script with this version"], f"Clip ▸ Shot has the commands ({names})")

        print("== sent")
        front(work)
        sent = run("shot.send_plate")
        r = until("out")
        c.expect(sent["item"] == piece and r is not None and r["state"] == "out" and r["frames"] == 40, f"Send the plate alone makes the piece under the playhead a shot, out ({r and (r['state'], r['frames'], r['problem'])})")
        c.expect(tagged("shot out") == "shot out", f"its clip in the timeline is tagged as out ({tagged('shot out', 0)!r})")
        why = refused("shot.take")
        c.expect(why is not None and "no result yet" in why and "result" in why, f"Take the result with none there is refused, saying where one is looked for ({why})")

        print("== taken")
        result = json.load(open(os.path.join(r["folder"], "shot.json")))["result"]
        shutil.copyfile(r["plate"], result)
        # The artist's Nuke script, saved in the shot's folder under the shot's name.
        made_with = b"#! nuke\nversion 14.0 v5\nRoot {\n name made_by_hand\n}\n"
        with open(os.path.join(r["folder"], r["name"] + ".nk"), "wb") as f:
            f.write(made_with)
        until("back")
        c.expect(tagged("result back") == "result back", f"the tag says the result is back, nothing asked ({tagged('result back', 0)!r})")
        took = run("shot.take")
        r = until("in")
        c.expect(took["bin"] == work and r["playing"] == 1 and r["versions"][0]["clip"] in contents(work), f"Take the result: its clip in the bin used last, the piece playing version 1 ({took['bin']} for {work}; {r['state']} {r['problem']})")
        print("== the script that made a version")
        front(work)
        settle(0.5)
        b = sh.widgets[f"bin-{work}"].instance
        first = r["versions"][0]["clip"]
        script = b.by_id[first]["props"].get("editbrain.shot_script")
        b.show_frames()
        settle(0.6)
        b.frames.viewport().grab().save(os.path.join(a.dir, "script-mark.png"))  # its frame drawn with the script's mark on it: kept to look at
        c.expect(isinstance(script, dict) and script.get("app") == "nuke" and script.get("name", "").endswith(".nk"), f"the version's clip in the bin has the script that made it, marked Nuke ({script})")
        wrote = run("shot.open_script", clip=first, launch=False)
        c.expect(os.path.isfile(wrote["path"]) and open(wrote["path"], "rb").read() == made_with and os.path.dirname(wrote["path"]) == r["folder"] and wrote["path"].endswith("_v002.nk"),
                 f"Open the version's script writes it to the shot's folder as the next version's ({wrote['path']})")
        # Opened in its app: the program Settings names is started on the script written.
        # (A stand-in that says what it was given; the same holds for Fusion's.)
        said = os.path.join(a.dir, "opened-with.txt")
        # (Windows starts a batch file as a program, not a shell script.)
        stand_in = os.path.join(a.dir, "stand-in-app.cmd" if os.name == "nt" else "stand-in-app.sh")
        with open(stand_in, "w") as f:
            f.write(f'@echo %~1> "{said}"\n' if os.name == "nt" else f"#!/bin/sh\nprintf '%s\\n' \"$1\" > '{said}'\n")
        os.chmod(stand_in, 0o755)
        if os.path.exists(said):
            os.remove(said)
        from editbrain_shell import shots as SHOTS
        e.set_preference(SHOTS.NUKE, stand_in)
        e.set_preference(SHOTS.FUSION, stand_in)
        try:
            opened = run("shot.open_script", clip=first)
            until_file = time.time()
            while not os.path.exists(said) and time.time() - until_file < 5:
                time.sleep(0.05)
            c.expect(opened.get("opened") == stand_in and os.path.exists(said) and open(said).read().strip() == opened["path"],
                     f"Open the version's script starts its app on the script written ({opened.get('opened')})")
            c.expect(SHOTS.fusion_program(e) == stand_in, "Fusion's program is the one Settings names too")
        finally:
            e.set_preference(SHOTS.NUKE, remove=True)
            e.set_preference(SHOTS.FUSION, remove=True)
        # Resolve's side is a program of its own: asked of a shot whose plate is a movie
        # it says why not, before Resolve is ever looked for.
        got = SHOTS.resolve_set_up(r["folder"], "")
        c.expect("OpenEXR" in (got.get("error") or ""), f"set up in Resolve, a shot whose plate is a movie is refused, saying why ({got})")
        c.expect("not set up in Resolve" in SHOTS.said_of_resolve("sh", got) and "Deliver's queue" in SHOTS.said_of_resolve("sh", {"project": "P", "timeline": "T", "render": "j"}),
                 "and the status bar says how it went either way")
        why = refused("shot.open_script", clip=clip, launch=False)
        c.expect(why is not None and "not a shot's version" in why, f"a clip that is no version is refused ({why})")
        front(dailies)
        shutil.copyfile(r["plate"], os.path.join(os.path.dirname(result), "second.mov"))
        until("back")
        took = run("shot.take")
        r = until("in")
        ids = [v["clip"] for v in r["versions"]]
        front(work)
        settle(0.5)
        b = sh.widgets[f"bin-{work}"].instance
        c.expect(took["bin"] == work and len(ids) == 2 and [s["ids"] for s in b.stacks] == [[ids[1], ids[0]]] and b.stacks[0].get("name") == r["name"],
                 f"a second version goes where the first is, and the bin shows the two as one stack named for the shot, the newest on top ({b.stacks})")

        print("== versions")
        run("shot.play_original")
        c.expect(row()["playing"] == 0 and tagged("shot: original") == "shot: original", f"Play the original, the tag saying so ({tagged('shot: original', 0)!r})")
        run("shot.play_newest")
        c.expect(row()["playing"] == 2 and tagged("shot v2") == "shot v2", f"Play the newest version, the tag saying which ({tagged('shot v2', 0)!r})")
        print("== the clip's right-click")
        tl = COR.timeline_panel(sh)
        tl.refresh() if hasattr(tl, "refresh") else None
        settle(0.5)
        tr = next(t for t in tl.tracks if any(i["id"] == piece for i in t["items"]))
        it = next(i for i in tr["items"] if i["id"] == piece)
        m = tl.canvas.clip_menu((tr, it), tr, it["start"])
        sub = next((q.menu() for q in m.q.actions() if q.menu() is not None and q.text() == "Shot"), None)
        titles = [q.text().split("\t")[0] for q in sub.actions() if not q.isSeparator()] if sub else []
        ticked = [q.text().split("\t")[0] for q in sub.actions() if q.isChecked()] if sub else []
        c.expect(titles == ["Play the original", "Play version 1", "Play version 2", "Take the result", "Open the version's script", "Keep the saved script with this version", "Send to Nuke", "Send to Fusion", "Send to Resolve", "Send the plate alone"]
                 and ticked == ["Play version 2"], f"Shot on a shot's clip: what it plays, the one playing ticked, the result, its script, sending ({titles}; ticked {ticked})")
        tl.select([])
        run("shot.play_version", item=piece, version=1)
        c.expect(row()["playing"] == 1 and tagged("shot v1") == "shot v1", "Play version 1 from it plays that version")
        run("shot.play_newest")
        # A version's clip deleted: its entry stays, grayed with why, and the newest is the newest left.
        gone = row()["versions"][1]["clip"]
        run("shot.play_original")
        e.remove_object(gone)
        m = tl.canvas.clip_menu((tr, next(i for i in next(t for t in tl.tracks if t["id"] == tr["id"])["items"] if i["id"] == piece)), tr, it["start"])
        sub = next((q.menu() for q in m.q.actions() if q.menu() is not None and q.text() == "Shot"), None)
        grayed = [q.text().split("\t")[0] for q in sub.actions() if not q.isSeparator() and not q.isEnabled() and q.text().startswith("Play")] if sub else []
        tl.select([])
        newest = run("shot.play_newest")
        c.expect(grayed == ["Play version 2"] and newest["playing"] == 1, f"a deleted version is grayed in the menu, its number kept, and Play the newest version plays the newest left ({grayed}, {newest['playing']})")
        e.undo()
        e.undo()
        e.undo()
        run("shot.play_newest")
        c.expect(row()["playing"] == 2, "undone, it is back")
        said = run("shot.say")
        c.expect(len(said) == 1 and said[0]["state"] == "in" and said[0]["playing"] == 2, f"Say which shots are out gives the shot and how it stands ({[(s['name'], s['state']) for s in said]})")
        e.seek_frame(300)
        settle(0.3)
        why = refused("shot.take")
        c.expect(why is not None and "not a shot" in why, f"a clip that is not a shot is refused ({why})")

        print("== a shot sent to an app opens there")
        heard = os.path.join(a.dir, "opened-with.txt")
        e.set_preference(SHOTS.NUKE, stand_in)

        def opened_with(secs):
            t0 = time.time()
            while not os.path.exists(heard) and time.time() - t0 < secs:
                settle(0.1)
            return open(heard).read().strip() if os.path.exists(heard) else None

        try:
            e.set_preference(SHOTS.OPEN, False)
            os.path.exists(heard) and os.remove(heard)
            sent = run("shot.send_nuke")
            c.expect(sent["script"].endswith(".nk") and opened_with(3) is None, "Open a shot's app after sending off: Send to Nuke writes the shot and starts nothing")
            e.set_preference(SHOTS.OPEN, remove=True)
            sent = run("shot.send_nuke")
            got = opened_with(30)
            now = next(s for s in e.shots(seq)["shots"] if s["item"] == sent["item"])
            c.expect(got == sent["script"] and now["state"] != "making" and os.path.exists(now["plate"]),
                     f"on, as it starts: Nuke is started on the shot's script once its plate is written ({got}, {now['state']})")
        finally:
            e.set_preference(SHOTS.NUKE, remove=True)
            e.set_preference(SHOTS.OPEN, remove=True)
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
    print(f"Shots shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
