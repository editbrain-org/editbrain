"""OpenFX effects in the shell: a plugin that takes a second picture (docs/ofx.md).

    .venv/bin/python python/ofx_shell_check.py --dir /tmp/ofx_shell

The shell check's camera file cut in on V1, a second of it again on V2 over the first,
the upper piece chosen, the test plugins scanned.
- A plugin of one picture: the Inspector's OpenFX section says nothing of a second
  picture, and Render now renders the clip alone (an item render).
- A plugin of two (the test file's mix): the section says its second picture is what
  lies under the clip, naming the plugin's input; Render now renders the timeline over
  the clip, not the clip alone, and when that is done the section's "Shows once
  rendered" goes.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

FILTER = "com.editbrain.test.filter"
MIX = "com.editbrain.test.mix"
FOLDER = os.path.join(os.path.dirname(HERE), "target", "release", "ofx-test")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import correction as COR
    from editbrain_shell import inspector as I
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    if not os.path.isdir(FOLDER):
        c.expect(False, f"the test plugin is built in {FOLDER} (a C compiler makes it with the host)")
        sys.exit(1)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    folders_was = [f["folder"] for f in e.ofx_plugins(brief=True)["folders"] if not f["standard"]]
    sh = None
    try:
        e.scan_ofx(all=True, folders=[FOLDER])
        t0 = time.time()
        while time.time() - t0 < 60 and (e.ofx_plugins(brief=True)["scanning"] or not e.ofx_plugins(brief=True)["scanned"]):
            time.sleep(0.1)
        seq, clip = cut(e, a.dir)
        v2 = e.add_track(seq, "video", "V2")
        top = e.edit_source("overwrite", seq, clip, ["V1"], 500 * F, 24 * F, 240 * F, patch={"V1": v2})["placed"][0]["item"]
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
        e.seek_frame(250)
        sh = Shell(e)
        settle(1.5)
        ctx = A.Context(sh, sh.focused_panel())

        def run(name, **kw):
            return A.ACTIONS[name].fn(A.Context(sh, sh.focused_panel()), **kw)

        tl = COR.timeline_panel(sh)
        tl.selected = {top}
        I.show_panel(ctx)
        settle(0.5)
        c.expect((I.chosen(sh) or {}).get("items") == [top], f"the upper piece is the one chosen ({I.chosen(sh)})")

        def said():
            """The section's lines of text for the item's effects, and whether it says it waits for a render."""
            p = I.panel(sh)
            p.refresh()
            settle(0.4)
            s = p.ofx_section
            texts = [w.text() for w in s.body.findChildren(QtWidgets.QLabel)]
            return texts, s.state.isVisible()

        def jobs_done(ids, secs=180):
            t0 = time.time()
            while time.time() - t0 < secs:
                rs = [r for r in e.status().renders if r.id in ids]
                if len(rs) == len(ids) and all(r.state in ("done", "failed", "cancelled") for r in rs):
                    return rs
                settle(0.2)
            return [r for r in e.status().renders if r.id in ids]

        print("== a plugin of one picture")
        run("ofx.add", plugin=FILTER)
        settle(0.5)
        texts, waiting = said()
        c.expect("Editbrain Test" in texts and not any("second picture" in t for t in texts), f"its effect is listed, nothing said of a second picture ({[t for t in texts if 'picture' in t]})")
        r = run("ofx.render")
        done = jobs_done(r["jobs"])
        # The render cache may hold this clip's render from a run before: asked for or there.
        c.expect(r["queued"] + r["rendered"] >= 1 and r.get("skipped") == 0 and all(x.state == "done" for x in done), f"Render now renders the clip alone, an item render ({r}; {[(x.state, x.note) for x in done]})")
        e.delete_renders(seq)
        run("ofx.remove")
        settle(0.3)

        print("== a plugin of two pictures")
        run("ofx.add", plugin=MIX)
        settle(0.5)
        texts, waiting = said()
        note = next((t for t in texts if "second picture" in t), None)
        c.expect(note == "Its second picture (B) is what lies under this clip." and waiting, f"the section says what its second picture is, by the plugin's name for it ({note!r}; waiting {waiting})")
        r = run("ofx.render")
        done = jobs_done(r["jobs"])
        c.expect(r["queued"] >= 1 and "skipped" not in r and all(x.state == "done" for x in done), f"Render now renders the timeline over the clip ({r}; {[(x.state, x.note) for x in done]})")
        t0 = time.time()
        while time.time() - t0 < 10 and e.ofx(top)["rendered"] is not True:
            settle(0.2)
        texts, waiting = said()
        c.expect(e.ofx(top)["rendered"] is True and not waiting, f"rendered, the section no longer says it waits ({e.ofx(top)['rendered']}, waiting {waiting})")
        bar = e.render_bar(seq)["stretches"]
        over = [s for s in bar if s["from"] < 264 * F and s["to"] > 240 * F]
        c.expect(over and all(s["state"] == "rendered" for s in over), f"the render bar has the clip's stretch rendered ({over})")
        e.delete_renders(seq)
        run("ofx.remove")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.scan_ofx(folders=folders_was)
        e.close_project()
    print(f"OFX shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
