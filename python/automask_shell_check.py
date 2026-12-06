"""Automatic masks in the shell (docs/compositing-audio-spec.md, step 6).

    .venv/bin/python python/automask_shell_check.py --dir /tmp/automask-shell

The shell in this process, the green-screen clip (automask_check's sequence) in the
record monitor, its item in the Inspector:
- Add ▾ Automatic mask: an Auto mask row in the stack, chosen; the record monitor's mask
  tools on Auto mask, with the range (Item), Propagate and how long it would take.
- A click on the disc through the mouse: its matte on that frame within 2/255 of the
  known alpha for 98% of pixels; the click drawn there; Alt-click another (1 in, 1 out);
  a click on that click takes it away.
- Propagate: the item's frames followed in the background, the header saying how far it
  has got as it goes, the timeline's item a strip along its foot and a tick at the
  clicked frame; the Inspector "240 of 240".
- The Inspector's refinement: Grow/shrink typed reaches the engine.
- Freeze to a matte: a frozen matte in its place, the Inspector saying so; undone.
- The AI setting None: the Inspector's banner, the Auto tool dimmed saying why.
- Settings ▸ Generative AI: the model, its memory, and which models are installed.

Skipped (saying so) when SAM 2.1 isn't set up (scripts/segment_setup.sh).
"""

import argparse
import glob
import os
import shutil
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT  # noqa: E402
from automask_check import N, centre, disc_sequence, known, segment_home  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    if not os.path.exists(runtime.venv_python(os.path.join(segment_home(), "venv"))):
        print("  skipped: SAM 2.1 isn't set up here (scripts/segment_setup.sh)")
        return 0
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A
    from editbrain_shell import masking as MS
    from editbrain_shell import settings as ST
    from editbrain_shell import transforming as T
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

    def run(name, **args):
        act = A.ACTIONS[name]
        try:
            return act.fn(A.Context(sh, None), **{**act.args, **args})
        except Exception as ex:  # noqa: BLE001
            print(f"  ({name}: {ex})")
            return None

    sh = None
    policy_was = None
    try:
        got = disc_sequence(e, a.dir)
        if got is None:
            return 1
        seq, clip, item, library = got
        policy_was = e.ai_policy().get("level", "services")
        e.set_ai_policy("local")
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(0)
        sh = Shell(e)
        settle(1.5)
        run("inspector.window")
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        settle(0.5)
        insp = sh.widgets["inspector"].instance
        insp.refresh()
        settle(0.3)
        insp.open_section("mask")  # folded till opened (kinds/inspector.py)
        ms_w = insp.mask_stack
        mon = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == "record")
        tl = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)
        pic = T.picture(sh)
        W, H = tuple(e.compositing(item)["canvas"])

        def matte():
            m = next(m for m in e.status().monitors if m.monitor == 1)
            return np.frombuffer(e.read_pixels(0, 0, m.canvas_width, m.canvas_height, originals=True, matte_item=item), np.float32).reshape(m.canvas_height, m.canvas_width, 4)[..., 0].astype(np.float64)

        def refresh_frame(n=0):
            # Away and back, each seen shown: waiting only for n passed at once when n was
            # already shown, and the matte was read off n + 1 on its way (97.56%).
            e.seek_frame(n + 1)
            until(lambda: e.status().pacer.shown_frame == n + 1, 3)
            e.seek_frame(n)
            until(lambda: e.status().pacer.shown_frame == n, 3)
            settle(0.15)

        def at(p):
            dpr = pic.devicePixelRatioF()
            Wd, Hd = pic.width() * dpr, pic.height() * dpr
            s = min(Wd / W, Hd / H)
            x0, y0 = (Wd - W * s) / 2, (Hd - H * s) / 2
            return QtCore.QPointF((p[0] * s + x0) / dpr, (p[1] * s + y0) / dpr)

        Ty, B, M = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier

        def mouse(kind, p, mods=M.NoModifier):
            q = at(p)
            button = B.NoButton if kind == Ty.MouseMove else B.LeftButton
            buttons = B.LeftButton if kind == Ty.MouseButtonPress else B.NoButton
            QtWidgets.QApplication.sendEvent(pic, QtGui.QMouseEvent(kind, q, pic.mapToGlobal(q), button, buttons, mods))
            app.processEvents()

        def click(p, mods=M.NoModifier):
            mouse(Ty.MouseButtonPress, p, mods=mods)
            mouse(Ty.MouseButtonRelease, p, mods=mods)

        def auto():
            return next((s for s in e.matte(item)["sources"] if s["kind"] in ("auto", "media")), None)

        print("== Add ▾ Automatic mask")
        sid = run("inspector.add_mask_auto")
        settle(0.4)
        hd = mon.hdr or {}
        s = auto()
        c.expect(s is not None and s["id"] == sid and ms_w.chosen == sid and ms_w.auto_box.isVisibleTo(insp.form), f"an Auto mask row in the stack, chosen, its own settings shown ({s and s['kind']})")
        ms = sh.mask_show
        mon.follow_mask()
        c.expect(ms is not None and ms.tool == "auto" and hd["auto"].isVisibleTo(hd["mask"]) and hd["auto_range"].value() == "item",
                 "the monitor's mask tools on Auto mask, with the range (Item)")
        c.expect("about" in hd["auto_note"].text(), f"how long Propagate would take ({hd['auto_note'].text()!r})")

        print("== clicks")
        cx, cy = centre(0)
        click((cx * W, cy * H))
        c.expect(until(lambda: not ms.looking, 90), "the quick look made")
        refresh_frame(0)
        m = matte()
        share = float((np.abs(m - known(0)) <= 2.0 / 255 + 1e-6).mean())
        why = ""
        if share < 0.98:
            # Seen in four full runs and once after two other mask checks (90 to 93%), and
            # it stayed so a second later; never alone, nor alone with every processor busy.
            # Not yet explained: what the matte and the row were is said here.
            why = ""
            # What the wrong matte is: where it sits, its size and how soft, against the known one.
            ys, xs = np.nonzero(m > 0.5)
            kys, kxs = np.nonzero(known(0) > 0.5)
            shape = (f"; its matte is centered ({xs.mean():.1f}, {ys.mean():.1f}), {xs.max() - xs.min() + 1}x{ys.max() - ys.min() + 1}, {int(((m > 0.02) & (m < 0.98)).sum())} soft pixels; "
                     f"the known one ({kxs.mean():.1f}, {kys.mean():.1f}), {kxs.max() - kxs.min() + 1}x{kys.max() - kys.min() + 1}, {int(((known(0) > 0.02) & (known(0) < 0.98)).sum())} soft; "
                     f"the known disc's centers at frames 1 to 5 {[round(float(np.nonzero(known(k) > 0.5)[1].mean()), 1) for k in range(1, 6)]}; canvas {W}x{H}, proxy mode {e.status().proxy}") if len(xs) else "; its matte is empty"
            row = auto() or {}
            # The pictures themselves, kept beside the check's project: the matte as read
            # and every quick look's file as the worker wrote it.
            np.save(os.path.join(a.dir, "wrong-matte.npy"), m.astype(np.float32))
            looks = sorted(glob.glob(os.path.join(library, "**", "p*", "*.png"), recursive=True))
            for i, f in enumerate(looks):
                shutil.copyfile(f, os.path.join(a.dir, f"wrong-look-{i}.png"))
            shape += f"; kept in {a.dir}: wrong-matte.npy and {len(looks)} quick look file(s) {[os.path.relpath(f, library) for f in looks]}"
            why = (f"; the matte covers {float((m > 0.5).mean()):.2%} of the frame, the known one {float((known(0) > 0.5).mean()):.2%}; "
                   f"the row {({k: v for k, v in (row.get('auto') or {}).items() if k in ('pending', 'done', 'going', 'prompts')})}; "
                   f"shown frame {e.status().pacer.shown_frame}, problem {e.matte(item).get('problem')!r}" + shape)
            settle(1.0)
            refresh_frame(0)
            m2 = matte()
            why += f"; a second later {float((np.abs(m2 - known(0)) <= 2.0 / 255 + 1e-6).mean()):.2%}"
        c.expect(share >= 0.98, f"the disc's matte from a click on the monitor: {share:.2%} within 2/255 of the known alpha{why}")
        d = ms.drawn or {}
        c.expect(len(d.get("clicks") or []) == 1 and d["clicks"][0][2] == 1 and abs(d["clicks"][0][0] - cx * W) < 1.5, f"the click drawn where it was made ({d.get('clicks')})")
        click((0.05 * W, 0.05 * H), mods=M.AltModifier)
        until(lambda: not ms.looking, 30)
        settle(0.2)
        mon.follow_mask()
        c.expect("1 in, 1 out" in hd["auto_note"].text(), f"Alt-click: a click on what isn't it ({hd['auto_note'].text()!r})")
        click((0.05 * W, 0.05 * H))
        until(lambda: not ms.looking, 30)
        settle(0.2)
        prompts = (auto().get("auto") or {}).get("prompts") or []
        c.expect(len(prompts) == 1 and len(prompts[0]["clicks"]) == 1, f"a click on a click takes it away ({prompts})")

        shots = os.environ.get("EDITBRAIN_SHOTS")  # a folder: the monitor and Inspector kept as pictures, to look at
        if shots:
            os.makedirs(shots, exist_ok=True)
            mon.follow_mask()
            settle(0.3)
            mon_w = pic.window()
            mon_w.grab().save(os.path.join(shots, "automask_window.png"))

        print("== Propagate")
        run("mask.propagate")
        seen = []

        def going():
            mon.follow_mask()
            t = hd["auto_note"].text()
            if t.startswith("Propagating") and t not in seen:
                seen.append(t)
            return ms.pass_id == 0
        done = until(going, 300)
        settle(0.5)
        a_ = auto()["auto"]
        c.expect(done and a_["done"] == [[0, N - 1]], f"the item's {N} frames followed ({a_['done']})")
        c.expect(len(seen) >= 2, f"the header said how far it had got as it went ({seen[:1]}… {len(seen)})")
        if tl is not None:
            tl.load()
            settle(0.4)
            got = tl.automasks.get(item)
            c.expect(got is not None and len(got[0]) == 1 and got[1], f"the timeline: a tick at the clicked frame and a strip ({got and (len(got[0]), len(got[1]))})")
        insp.refresh()
        settle(0.3)
        c.expect(ms_w.auto_done.text().startswith(f"{N} of {N}"), f"the Inspector: {ms_w.auto_done.text()!r}")
        if shots:
            pic.window().grab().save(os.path.join(shots, "automask_done.png"))

        print("== refinement")
        f = ms_w.refine["grow"].number
        f.setText("3")
        f.editingFinished.emit()
        settle(0.3)
        c.expect(auto()["auto"]["grow"] == 3, f"Grow/shrink typed reaches the engine ({auto()['auto']['grow']})")
        f.setText("0")
        f.editingFinished.emit()
        settle(0.3)

        print("== Freeze")
        run("inspector.freeze_mask")
        c.expect(until(lambda: auto()["kind"] == "media", 60), "frozen: a frozen matte in its place")
        insp.refresh()
        settle(0.3)
        c.expect(ms_w.frozen_note.isVisibleTo(insp.form) and not ms_w.freeze_b.isVisibleTo(insp.form), f"the Inspector says so ({ms_w.frozen_note.text()[:40]!r})")
        e.undo()
        settle(0.3)
        c.expect(auto()["kind"] == "auto", "undone: automatic again")

        print("== the AI setting None")
        e.set_ai_policy("none")
        insp.refresh()
        settle(0.3)
        ms_w.choose(sid)
        settle(0.3)
        ms = sh.mask_show
        mon.follow_mask()
        b = hd["mask_tools"].buttons["auto"]
        c.expect(ms_w.ai_banner.isVisibleTo(insp.form), "the Inspector's banner: automatic masks are off")
        c.expect(not b.isEnabled() and "None" in b.toolTip(), f"the Auto mask tool dimmed, saying why ({b.toolTip()[:50]!r})")
        e.set_ai_policy("local")

        print("== Settings")
        rows = {x.title: x for x in ST.settings() if x.area == "Generative AI"}
        c.expect({"Automatic masks: model", "Automatic masks: graphics memory", "Automatic masks: installed"} <= set(rows), f"Settings ▸ Generative AI has the model, its memory and what is installed ({[t for t in rows if 'mask' in t]})")
        if "Automatic masks: installed" in rows:
            summ = rows["Automatic masks: installed"].summary(A.Context(sh, None))
            c.expect(summ == "Small, Base plus", f"installed: {summ!r}")
    finally:
        prefs_back.put_back()
        if policy_was is not None:
            try:
                e.set_ai_policy(policy_was if policy_was in ("none", "local", "services") else "services")
            except Exception:  # noqa: BLE001
                pass
        if sh is not None:
            sh.close()
    print(f"Automatic mask shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
