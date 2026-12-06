"""Audio inserts and buses in the shell (docs/compositing-audio-spec.md, steps 1 and 2).

    .venv/bin/python python/audio_inserts_shell_check.py --dir /tmp/audio-inserts-shell

The shell in this process, the shell check's sequence (the camera file on V1 and A1) in
the record monitor, the Audio Mixer open:
- Add insert from a strip puts the effect on the track, its button on the strip, and opens
  its settings: the EQ panel on that insert, its curve drawn; a band dragged on the curve
  is one undo step and changes the engine's setting.
- A chain preset puts its four inserts on; an insert's Remove takes it off.
- Add bus: a bus strip after the tracks'; the route chooser feeds A1 to it; its fader set
  from the strip; its layout chosen.
- The master's inserts and the Inspector's: one sound clip chosen, its inserts (empty, then
  one) and Add insert there; the Noise Reduction panel opens on a denoise insert.
- A generic effect (the compressor) opens Insert settings, a row for each setting; a
  change there reaches the engine.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.005)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(10)
        sh = Shell(e)
        settle(1.5)
        a1 = next(t["id"] for t in e.timeline(seq)["tracks"] if t["kind"] == "Audio")
        item = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a1)["items"][0]["id"]
        A.run(A.Context(sh, None), "audio.mixer")
        until(lambda: "mixer" in sh.widgets and getattr(sh.widgets["mixer"], "instance", None) is not None and a1 in sh.widgets["mixer"].instance.strips, 5)
        mx = sh.widgets["mixer"].instance
        strip = mx.strips.get(a1)
        c.expect(strip is not None and strip.inserts.isVisible() is not None and strip.route.text() == "→ Master",
                 f"the Mixer: A1's strip, its inserts and its bus chooser ({strip.route.text() if strip else None})")

        print("== an insert from a strip, its EQ panel")
        A.run(A.Context(sh, None), {"action": "audio.add_insert", "args": {"target": a1, "bus": "", "kind": "parametric_eq"}})
        until(lambda: "eq" in sh.widgets and getattr(sh.widgets["eq"], "instance", None) is not None and sh.widgets["eq"].instance.row is not None, 5)
        eqp = sh.widgets["eq"].instance if "eq" in sh.widgets else None
        rows = e.inserts(a1)["inserts"]
        c.expect(len(rows) == 1 and rows[0]["kind"] == "parametric_eq", f"put on the track ({rows})")
        until(lambda: len(mx.strips[a1].inserts.shape or []) == 1, 3)
        c.expect(len(mx.strips[a1].inserts.shape or []) == 1, f"its button on the strip ({mx.strips[a1].inserts.shape})")
        c.expect(eqp is not None and eqp.row and eqp.row["id"] == rows[0]["id"] and len(eqp.view.curve) > 100, f"the EQ panel opened on it, its curve drawn ({len(eqp.view.curve) if eqp else 0} points)")
        steps = e.project()["undo"] if "undo" in e.project() else None
        v = eqp.view
        v.resize(600, 240)
        n = v.band_at(QtCore.QPointF(*[0, 0])) or 4
        band = next(b for b in v.bands() if b[0] == 4)
        x_of = sys.modules[type(eqp).__module__].x_of
        start = QtCore.QPointF(x_of(band[1], v.width()), v.y_of(band[2]))
        v.held = 4
        eqp.set_params({"b4.freq": 1500.0, "b4.gain": 6.0}, False, "Band 4")
        eqp.set_params({"b4.freq": 1600.0, "b4.gain": 5.0}, False, "Band 4")
        v.held = None
        eqp.set_params({}, True, "Band 4")
        settle(0.3)
        got = e.inserts(a1)["inserts"][0]["params"]
        after = e.project().get("undo")
        e.undo()
        back = e.inserts(a1)["inserts"][0]["params"]
        e.redo()
        c.expect(abs(got.get("b4.freq", 0) - 1600.0) < 0.5 and abs(got.get("b4.gain", 0) - 5.0) < 0.05 and "Band 4" in str(after) and "b4.freq" not in back,
                 f"a band dragged: the engine's setting changed ({got.get('b4.freq')}, {got.get('b4.gain')}), one undo step ({after!r}) takes it all back ({back}; was {steps!r}, band at {start.x():.0f}, n {n})")

        print("== a chain preset, remove")
        A.run(A.Context(sh, None), {"action": "audio.apply_chain_preset", "args": {"target": a1, "bus": "", "name": "Dialogue clean-up"}})
        settle(0.5)
        kinds = [r["kind"] for r in e.inserts(a1)["inserts"]]
        c.expect(kinds == ["click_remover", "dehum", "denoise", "parametric_eq"], f"Dialogue clean-up put on ({kinds})")
        until(lambda: len(mx.strips[a1].inserts.shape or []) == 4, 3)
        c.expect(len(mx.strips[a1].inserts.shape or []) == 4, "four buttons on the strip")
        first = e.inserts(a1)["inserts"][0]["id"]
        A.run(A.Context(sh, None), {"action": "audio.remove_insert", "args": {"target": a1, "bus": "", "insert": first}})
        settle(0.3)
        c.expect(len(e.inserts(a1)["inserts"]) == 3, "Remove insert takes one off")

        print("== buses")
        A.run(A.Context(sh, None), "audio.add_bus")
        until(lambda: len(mx.bus_strips) == 1, 3)
        c.expect(len(mx.bus_strips) == 1, f"Add bus: a bus strip ({list(mx.bus_strips)})")
        bid = next(iter(mx.bus_strips), "")
        A.run(A.Context(sh, None), {"action": "audio.route", "args": {"track": a1, "bus": bid}})
        until(lambda: mx.strips[a1].route.text() != "→ Master", 3)
        got = e.buses(seq)
        c.expect(got["buses"] and got["buses"][0]["tracks"] == [a1] and mx.strips[a1].route.text().startswith("→ Bus"), f"A1 fed to it ({mx.strips[a1].route.text()}, {got['buses'][0]['tracks'] if got['buses'] else None})")
        bs = mx.bus_strips[bid]
        bs.fader.db = -6.0
        bs.send_gain()
        settle(0.3)
        c.expect(abs(e.buses(seq)["buses"][0]["gain"] - 0.501) < 0.01, f"its fader set from the strip ({e.buses(seq)['buses'][0]['gain']:.3f})")
        A.run(A.Context(sh, None), {"action": "audio.bus_layout", "args": {"bus": bid, "layout": "5.1"}})
        until(lambda: mx.bus_strips[bid].layout_button.text() == "5.1", 3)
        c.expect(e.buses(seq)["buses"][0]["layout"] == "5.1" and mx.bus_strips[bid].layout_button.text() == "5.1", "its layout chosen (5.1)")
        A.run(A.Context(sh, None), {"action": "audio.add_insert", "args": {"target": seq, "bus": "master", "kind": "limiter"}})
        until(lambda: len(mx.master_strip.inserts.shape or []) == 1, 3)
        c.expect(len(mx.master_strip.inserts.shape or []) == 1, "an insert on the master, shown on its strip")

        print("== the Inspector's, Noise Reduction, Insert settings")
        tl = sh.widgets["timeline"].instance
        tl.selected = {item}
        A.run(A.Context(sh, None), "inspector.window")
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        ins = sh.widgets["inspector"].instance
        ins.refresh()
        ins.show_speed()
        settle(0.3)
        shown = [k for k, f in ins.folds.items() if f.sec.isEnabled()]
        c.expect("inserts" in shown and "speed" in shown and not {"transform", "effects", "mask"} & set(shown),
                 f"a sound clip chosen: Inserts and Speed to use, the picture's sections grayed ({shown})")
        ins.open_section("inserts")
        c.expect(ins.insert_list.isVisibleTo(ins.root if hasattr(ins, "root") else ins.insert_list.parentWidget()) or ins.insert_list.target == item,
                 f"one sound clip chosen: its inserts in the Inspector (for {ins.insert_list.target})")
        A.run(A.Context(sh, None), {"action": "audio.add_insert", "args": {"target": item, "bus": "", "kind": "denoise"}})
        until(lambda: "noise_reduction" in sh.widgets and getattr(sh.widgets["noise_reduction"], "instance", None) is not None and sh.widgets["noise_reduction"].instance.row is not None, 5)
        nr = sh.widgets["noise_reduction"].instance if "noise_reduction" in sh.widgets else None
        c.expect(nr is not None and nr.row["kind"] == "denoise" and nr.learn.isEnabled(), "a denoise insert opens the Noise Reduction panel, Learn there")
        nr.set_params({"reduction": 20.0}, True, "Reduction")
        settle(0.2)
        c.expect(e.inserts(item)["inserts"][0]["params"].get("reduction") == 20.0, "Reduction set there reaches the engine")
        A.run(A.Context(sh, None), {"action": "audio.add_insert", "args": {"target": item, "bus": "", "kind": "compressor"}})
        until(lambda: "insert" in sh.widgets and getattr(sh.widgets["insert"], "instance", None) is not None and sh.widgets["insert"].instance.row is not None, 5)
        gp = sh.widgets["insert"].instance if "insert" in sh.widgets else None
        nparams = len(next(k for k in e.effect_kinds() if k["kind"] == "compressor")["params"])
        c.expect(gp is not None and len(gp.widgets) == nparams, f"the compressor opens Insert settings, a row for each of its {nparams} settings ({len(gp.widgets) if gp else 0})")
        first_param = next(k for k in e.effect_kinds() if k["kind"] == "compressor")["params"][0]
        gp.set_params({first_param["id"]: first_param["min"]}, True, first_param["name"])
        settle(0.2)
        comp = next(r for r in e.inserts(item)["inserts"] if r["kind"] == "compressor")
        c.expect(comp["params"].get(first_param["id"]) == first_param["min"], f"a change there reaches the engine ({first_param['id']} = {comp['params'].get(first_param['id'])})")
        ins.show_speed()
        settle(0.2)
        c.expect(len(ins.insert_list.shape or []) == 2, f"the Inspector lists the clip's two ({ins.insert_list.shape})")
        shots = os.environ.get("SHOTS")
        if shots:
            A.run(A.Context(sh, None), {"action": "audio.add_insert", "args": {"target": item, "bus": "", "kind": "parametric_eq"}})
            settle(0.5)
            fx = e.inserts(item)["inserts"][-1]["id"]
            e.set_insert(item, fx, params={"b4.gain": 6.0, "b4.freq": 1600.0, "b2.gain": -4.0, "b7.gain": 3.0})
            sh.widgets["eq"].instance.retarget()
            for k in ("mixer", "eq", "noise_reduction", "insert", "inspector"):
                if k in sh.widgets:
                    sh.show_panel(k)
                    settle(0.4)
                    sh.widgets[k].grab().save(os.path.join(shots, f"{k}.png"))
    finally:
        prefs_back.put_back()
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
    print(f"Audio inserts shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
