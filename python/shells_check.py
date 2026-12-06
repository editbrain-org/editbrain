"""Switching the shell's face (docs/second-shells.md, shells/).

    .venv/bin/python python/shells_check.py --dir /tmp/shells

A face made for the check ("Trial") stands in for the others:

- Window ▸ Layouts lists the faces at its top, the one in use ticked.
- Switching keeps the source and record monitors (the same widgets, the engine's
  sessions running on), puts the new face's layout up and its install in place, and
  says the face in the layout kept (`shell.layout`). The main window stays where it is.
- Switching back: the face left is taken away, and Classic comes back as it was left
  (a toolbar moved before the switch is still moved).
- Each face's layout as last left is kept (`shell.face_layouts`), and a named layout
  saved in a face switches to that face when used.
- A layout that says no face is Classic's.
- While playing, a switch waits until play stops, then happens.
- Carried across a switch: the open bins (a bin open in Classic is open in Modern's Bins
  drawer, in Flow's bin column, and still open back in Classic), and what
  is chosen (a piece chosen in the timeline is its card chosen in Flow, and back).
- The switch is quick: both ways, timed (where the window is on screen: under
  Hyprland, a window on a workspace no screen shows has its pictures drawn a few times
  a second, and a monitor takes up to a second to let go).
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402

SWITCH_MS = 400  # a switch one way, at most: a layout change's time, for a switch is one


def on_screen(window):
    """Whether the window is on a workspace a screen shows (always, but under Hyprland)."""
    from editbrain_shell import hyprland as H
    if not H.here():
        return True
    shown = {m["activeWorkspace"]["id"] for m in (H._json("monitors") or [])}
    return any(c["workspace"]["id"] in shown for c in H.ours().values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    sh = None
    try:
        from PySide6 import QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import shells as S
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import LAYOUTS, Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(f, secs=5):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if f():
                    return True
                time.sleep(0.01)
            return False

        seen = []

        @S.register
        class Trial(S.Face):
            name, title = "trial", "Trial"

            def default(self, shell):
                lay = L.default()
                root = lay["windows"][0]["pages"][0]["root"]
                # the monitors kept, the bins and timeline swapped for a Help panel
                lay["windows"][0]["pages"][0]["root"] = L.split("v", [root["children"][0]["children"][1],
                                                                     L.tabs(L.panel("trial_help", "help", "Help"))], [1000, 600])
                return lay

            def install(self, shell, window):
                seen.append("install")
                window.trial = QtWidgets.QLabel("trial", window)

            def remove(self, shell, window):
                seen.append("remove")
                window.trial.deleteLater()
                del window.trial

        def use(name):
            A.run(A.Context(sh, sh.focused_panel()), {"action": "shell.use_face", "args": {"name": name}})

        seq, clip = cut(e, a.dir)
        e.set_preference(S.FACE_LAYOUTS, remove=True)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.5)
        win = sh.windows[0]

        print("== the menu")
        menu = next(m for m in win.findChildren(QtWidgets.QMenu) if m.title() == "Layouts")
        menu.aboutToShow.emit()
        menu.aboutToShow.emit()  # shown again: listed once, not twice
        listed = [(q.text(), q.isChecked()) for q in menu.actions() if q.property("editbrain_face")]
        c.expect(listed[0] == ("Classic", True) and ("Trial", False) in listed and listed[-1] == ("", False)
                 and menu.actions()[len(listed) - 1].isSeparator() and len(listed) == len(S.FACES) + 1,
                 f"Window ▸ Layouts lists the faces at its top, Classic ticked ({listed})")
        c.expect(sh.face == "classic" and "face" not in sh.snapshot(), "a layout that says no face is Classic's")

        print("== to the trial face")
        A.run(A.Context(sh, None), {"action": "shell.toolbar_area", "args": {"toolbar": "top", "area": "timeline"}})
        settle(0.4)
        src, rec = sh.widgets["source"], sh.widgets["record"]
        geo = win.geometry()
        e.seek_frame(40)
        settle(0.3)
        t0 = time.perf_counter()
        use("trial")
        there = (time.perf_counter() - t0) * 1000
        settle(0.6)
        c.expect(sh.face == "trial" and seen == ["install"] and hasattr(win, "trial"), f"the face installed ({sh.face}, {seen})")
        c.expect(sh.widgets.get("source") is src and sh.widgets.get("record") is rec, "the monitors kept, the same widgets")
        c.expect("trial_help" in sh.widgets and "timeline" not in sh.widgets, "its layout up (Help in, the timeline gone)")
        c.expect(win.geometry() == geo, f"the main window where it was ({geo} → {win.geometry()})")
        settle(0.6)
        kept = e.preferences(LAYOUT).get(LAYOUT) or {}
        c.expect(kept.get("face") == "trial", f"the layout kept says its face ({kept.get('face')})")

        import inspect
        from editbrain_shell import requests as RQ
        kinds = [p.kind for p in list(inspect.signature(RQ.ask).parameters.values())[:2]]
        c.expect(all(k is inspect.Parameter.POSITIONAL_ONLY for k in kinds), "a script can ask the shell for shell.use_face with its name: the asking's own first two are given by place")

        print("== back to Classic")
        t0 = time.perf_counter()
        use("classic")
        back = (time.perf_counter() - t0) * 1000
        settle(0.6)
        area = sh.snapshot()["windows"][0]["toolbars"]["top"]["area"]
        c.expect(sh.face == "classic" and seen == ["install", "remove"] and not hasattr(win, "trial"), f"the face taken away ({seen})")
        c.expect(area == "timeline" and "timeline" in sh.widgets, f"Classic as it was left (top toolbar {area})")
        c.expect(sh.widgets.get("source") is src and sh.widgets.get("record") is rec, "the monitors still the same widgets")
        faces = e.preferences(S.FACE_LAYOUTS).get(S.FACE_LAYOUTS) or {}
        c.expect(set(faces) == {"classic", "trial"} and faces["trial"].get("face") == "trial",
                 f"each face's layout kept as left ({sorted(faces)})")
        if on_screen(win):
            c.expect(max(there, back) < SWITCH_MS, f"quick: there {there:.0f} ms, back {back:.0f} ms (each under {SWITCH_MS})")
        else:
            # Under Hyprland, on a workspace no screen shows, the monitors' pictures are
            # drawn a few times a second and each takes up to a second to let go: the
            # switch is timed only where it is seen.
            print(f"  not timed: the window is on a workspace not on screen (there {there:.0f} ms, back {back:.0f} ms)")

        print("== a named layout switches face")
        use("trial")
        settle(0.4)
        A.run(A.Context(sh, None), {"action": "shell.save_layout_as", "args": {"name": "shells check"}})
        use("classic")
        settle(0.4)
        A.run(A.Context(sh, None), {"action": "shell.use_layout", "args": {"name": "shells check"}})
        settle(0.6)
        c.expect(sh.face == "trial" and "trial_help" in sh.widgets, f"using it puts its face up ({sh.face})")
        use("classic")
        settle(0.4)

        print("== carried across")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Shells check", "editbrain.contents": [clip]})
        settle(0.3)
        bh = sh.widgets["bins"].instance.open_bin(b) if "bins" in sh.widgets else None
        settle(0.5)
        bin_id = next((pid for pid, h in sh.widgets.items() if h.panel["kind"] == "bin" and h.panel["args"].get("bin") == b), None)
        c.expect(bin_id is not None, "a bin open in Classic")
        use("modern")
        settle(0.6)
        M = S.FACES["modern"]
        in_drawer = bin_id in sh.widgets and M.drawers.get("bins") is not None and M.drawers["bins"].content.isAncestorOf(sh.widgets[bin_id])
        c.expect(in_drawer, "open in Modern's Bins drawer")
        use("flow")
        settle(0.8)
        from editbrain_shell.shell import Stack as _Stack
        in_column = bin_id in sh.widgets and any(st.isAncestorOf(sh.widgets[bin_id]) for st in sh.stacks() if isinstance(st, _Stack))
        c.expect(in_column, "open in Flow's bin column")
        use("classic")
        settle(0.6)
        c.expect(bin_id in sh.widgets, "and still open back in Classic")
        tl = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline")
        piece = next(it for t in tl.tracks if t.get("label") == "V1" for it in t["items"])
        tl.select([piece])
        settle(0.2)
        use("flow")
        cv = sh.widgets["flow"].instance
        until(lambda: any(x.isSelected() for x in cv.cards), secs=3)
        c.expect([x.entry["id"] for x in cv.cards if x.isSelected()] == [piece["id"]], "a piece chosen in the timeline is its card chosen in Flow")
        use("classic")
        tl = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline")
        until(lambda: piece["id"] in tl.selected, secs=3)
        c.expect(piece["id"] in tl.selected, f"and chosen in the timeline again, back in Classic ({len(tl.selected)} chosen: the piece and the sound cut with it)")

        print("== while playing")
        e.set_monitor("record")
        e.play()
        until(lambda: sh.playing)
        use("trial")
        settle(0.5)
        c.expect(sh.playing and sh.face == "classic" and "timeline" in sh.widgets, f"no switch while playing ({sh.face})")
        e.pause()
        until(lambda: not sh.playing)
        settle(0.6)
        c.expect(sh.face == "trial" and "trial_help" in sh.widgets, f"then it happens once play stops ({sh.face})")
        use("classic")
        settle(0.4)
    finally:
        if sh is not None:
            sh.close()
        named = e.preferences(LAYOUTS).get(LAYOUTS) or {}
        named.pop("shells check", None)
        for k in list(e.preferences("shell.")):
            if k not in saved:
                e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
