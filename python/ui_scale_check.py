"""The interface's size ("shell.scale") and the panels' text sizes ("shell.text_size").

    .venv/bin/python python/ui_scale_check.py --dir /tmp/ui_scale

- A shell of its own (a process, as the user runs it), its window normal at a place
  and size: "shell.scale" 150 starts it again at 150% (the same process, within 3
  seconds; on Windows, where exec is a new process, the one the shell started), its window where it was in the screen's pixels; while playing it waits,
  saying so, and goes once play stops; back to 100 it starts again at 100%. A size
  out of range is refused and nothing restarts. Asked to quit as a new size comes, it
  quits, in either order: asked once the new size has ended its loop (in a pause the
  checks' shells make there, EDITBRAIN_CHECK_RELAUNCH_PAUSE_MS), and asked just before
  the new size. Not on Windows, where the signal doesn't reach the checks' shell.
- Text sizes, in a shell in this process: Larger text in the timeline steps it to 110%
  then 125% for every timeline, its headers, ruler and buttons widening with it, the
  default track heights too; Normal text puts it back. The bins at 150%: their list's
  font and rows grow; Help's text at 150%. Without a way to start again (run inside
  something else) a new scale is said and waits.
- A scaled desktop: xrandr's transform read (not 1 to 1 is scaled); this machine's is
  not; the warning's Don't warn again turns it off.
"""

import argparse
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, ShellProcess, built, cut  # noqa: E402

SCALE, TEXT = "shell.scale", "shell.text_size"
PAUSE_MS = 800  # between a shell's loop ending for a new size and its starting again (the quit step)
PLACE = [240, 160, 1600, 900]  # the window's place and size, in pixels on a screen at ratio 1
HERE_PLACE = list(PLACE)  # PLACE on this run's screen (on_this_screen)


def started(stream, secs):
    """Seconds until a shell starts (it sets "shell.theme_values" as it does), or None."""
    t0 = time.time()
    while time.time() - t0 < secs:
        ev = stream.get(0.05)
        if ev is not None and ev.HasField("preference") and ev.preference.key == "shell.theme_values":
            return time.time() - t0
    return None


def read(log):
    with open(log, encoding="utf-8", errors="replace") as f:
        return f.read()


def until(test, secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        if test():
            return True
        time.sleep(0.05)
    return False


def process_part(c, e, dirpath, sock):
    global HERE_PLACE
    # PLACE on this screen: scaled by its pixel ratio (a Mac's 2), inside its available area.
    from check_media import on_this_screen
    HERE_PLACE, note = on_this_screen(PLACE)
    if note:
        print(f"  (the window's place: {note})")
    log = os.path.join(dirpath, "shell.log")
    open(log, "w", encoding="utf-8").close()
    # The shells started here pause between quitting for a new size and starting again,
    # saying so, so a quit can be made to land there (the quit step).
    os.environ["EDITBRAIN_CHECK_RELAUNCH_PAUSE_MS"] = str(PAUSE_MS)
    lay = L.default()
    lay["windows"][0].update(state="normal", geometry=list(HERE_PLACE))
    e.set_preference(LAYOUT, lay)
    e.set_preference(SCALE, 100)
    s = e.subscribe(topics=["preferences"])
    sh = ShellProcess(sock, log)
    try:
        first = built(s)
        c.expect(first is not None and same_place(first), f"at 100% the window is where it was put ({place(first)})")
        pids = sh.running()

        print("== 150%")
        e.set_preference(SCALE, 150)
        took = started(s, 5)
        now = sh.running()
        same = now == pids if os.name != "nt" else bool(now) and not set(now) & set(pids)
        c.expect(took is not None and took < 3 and same,
                 f"the shell starts again at once, {'the same process' if os.name != 'nt' else 'the process it started'} ({took and round(took, 2)} s; {pids} then {now})")
        got = built(s)
        c.expect(got is not None and same_place(got), f"its window where it was, in the screen's pixels ({place(got)})")
        c.expect("the interface at 150%" in open(log, encoding="utf-8").read(), "it says it is at 150%")

        print("== while playing")
        seq, _ = cut(e, dirpath)
        e.set_monitor("record")
        e.play_sequence(seq)
        time.sleep(1)
        e.play()
        time.sleep(0.3)
        e.set_preference(SCALE, 125)
        waited = started(s, 1.5)
        c.expect(waited is None and "goes to 125% when play stops" in open(log, encoding="utf-8").read(), "playing, it waits and says so")
        e.pause()
        took = started(s, 5)
        c.expect(took is not None and "the interface at 125%" in open(log, encoding="utf-8").read(), f"once play stops, it goes ({took and round(took, 2)} s)")
        built(s)

        print("== refused, then back")
        e.set_preference(SCALE, 400)
        c.expect(started(s, 1.5) is None and "from 100 to 300 percent" in open(log, encoding="utf-8").read(), "400% is refused; nothing restarts")
        e.set_preference(SCALE, 100)
        took = started(s, 5)
        got = built(s)
        c.expect(took is not None and got is not None and same_place(got), f"back to 100%, the window where it was ({place(got)})")

        print("== quit as the size changes")
        if os.name == "nt":
            # Asked by a signal, as a kill asks: Ctrl+Break doesn't reach a shell the checks
            # start (docs/windows.md, Known problems), so there is nothing to ask it with.
            print("  (not on Windows: Ctrl+Break doesn't reach the checks' shell)")
            return
        # After: the new size's quit has ended the shell's loop, and the quit lands in the
        # pause before it starts again (said in its log), every time.
        mark = len(read(log))
        e.set_preference(SCALE, 150)
        paused = until(lambda: "starting again in" in read(log)[mark:], 5)
        code = sh.stop()
        time.sleep(PAUSE_MS / 1000 + 2.5)
        again = "the interface at 150%" in read(log)[mark:]
        c.expect(paused and code is not None and not again and not sh.running(),
                 f"asked to quit once a new size has ended its loop, it quits rather than start again "
                 f"({'in the pause' if paused else 'NO pause said'}, exit {code}{', but it STARTED AGAIN' if again else ''})")
        # Before: asked to quit, and a new size at once after it.
        sh = ShellProcess(sock, log)
        built(s)
        mark = len(read(log))
        sh.p.send_signal(signal.SIGTERM)
        e.set_preference(SCALE, 125)
        code = sh.p.wait(10)
        time.sleep(PAUSE_MS / 1000 + 2.5)
        again = "the interface at 125%" in read(log)[mark:]
        c.expect(not again and not sh.running(), f"asked to quit and then a new size, it quits rather than start again (exit {code}{', but it STARTED AGAIN' if again else ''})")
    finally:
        s.close()
        sh.stop()
        e.set_preference(SCALE, 100)


def place(layout):
    return layout and layout["windows"][0]["geometry"]


def same_place(layout):
    return all(abs(a - b) <= 2 for a, b in zip(place(layout), HERE_PLACE))


def text_part(c, e, dirpath):
    from PySide6 import QtWidgets

    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    e.set_preference(LAYOUT, L.default())
    e.set_preference(TEXT, {})
    sh = Shell(e)
    try:
        settle(1.5)
        TL = sys.modules[type(sh.widgets["timeline"].instance).__module__]
        tl = sh.widgets["timeline"].instance

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args})
            settle(0.3)

        usual = sh.theme.font("ui").pointSizeF() or app.font().pointSizeF()
        print("== the timeline's text")
        sh.focus("timeline")
        run("shell.text_larger")
        c.expect(e.preferences(TEXT).get(TEXT) == {"timeline": 110}, f"Larger text: the timeline's at 110% ({e.preferences(TEXT).get(TEXT)})")
        run("shell.text_larger")
        size = tl.ctx.font().pointSizeF()
        c.expect(e.preferences(TEXT).get(TEXT) == {"timeline": 125} and abs(size - usual * 1.25) < 0.05,
                 f"again: 125%, its font {size:.2f} pt of {usual:.2f}")
        c.expect((TL.HEADER_W, TL.RULER_H, TL.BUTTON_W, TL.HEIGHT["Audio"]) == (round(26 * 1.25) + round(130 * 1.25), round(40 * 1.25), round(14 * 1.25), 50),
                 f"its headers, ruler, buttons and the tracks' usual heights grow with it ({TL.HEADER_W}, {TL.RULER_H}, {TL.BUTTON_W}, {TL.HEIGHT})")
        run("shell.text_normal")
        c.expect(e.preferences(TEXT).get(TEXT) == {} and TL.HEADER_W == 156 and TL.HEIGHT["Audio"] == 40, "Normal text: back as it was")

        print("== the bins and help")
        bins = sh.widgets["bins"]
        e.set_preference(TEXT, {"bins": 150, "help": 150})
        settle(0.3)
        tree = bins.content
        c.expect(abs(tree.font().pointSizeF() - usual * 1.5) < 0.05, f"the bins' text at 150% ({tree.font().pointSizeF():.2f} pt)")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Big text", "editbrain.contents": []})
        settle(0.5)  # the Bins panel has it
        bins.instance.open_bin(b)
        settle(0.5)
        table = next(h.instance for pid, h in sh.widgets.items() if pid.startswith("bin-")).table
        rows = table.verticalHeader().defaultSectionSize()
        c.expect(abs(table.font().pointSizeF() - usual * 1.5) < 0.05 and rows >= table.fontMetrics().height() + 8 > 22,
                 f"a bin's list too, its rows as tall as its text needs ({table.font().pointSizeF():.2f} pt, {rows} px)")
        run("help.contents")
        help_ = next(h for h in sh.widgets.values() if h.panel["kind"] == "help")
        c.expect(abs(help_.instance.view.font().pointSizeF() - usual * 1.5) < 0.05, f"Help's text at 150% ({help_.instance.view.font().pointSizeF():.2f} pt)")
        e.set_preference(TEXT, {})
        settle(0.3)
        c.expect(abs(tree.font().pointSizeF() - usual) < 0.05, "and back")

        print("== inside something else")
        e.set_preference(SCALE, 150)
        settle(0.5)
        c.expect(sh.scale == 100 and not sh.relaunching, "with no way to start again it stays, and says so")
        e.set_preference(SCALE, 100)
        settle(0.3)

        print("== a scaled desktop")
        import subprocess
        import types
        S = sys.modules[type(sh).__module__]
        real = subprocess.run
        scaled = ("HDMI-0 connected primary 5120x2880+0+0 (0x1bf) normal\n"
                  "\tTransform:  1.333333 0.000000 0.000000\n\t            0.000000 1.333333 0.000000\n")
        try:
            subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=scaled)
            how = S.desktop_scaled()
            subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=scaled.replace("1.333333", "1.000000"))
            plain = S.desktop_scaled()
        finally:
            subprocess.run = real
        c.expect(how == "HDMI-0 scaled by 1.33" and plain == "", f"xrandr read: a transform not 1 to 1 is a scaled desktop ({how!r}, {plain!r})")
        c.expect(S.desktop_scaled() == "", "this machine's desktop is not scaled (the checks need 100%)")
        e.set_preference(A.WARN_SCALED, True)
        sh.answers = ["never"]
        sh.warn_scaled(how)
        c.expect(e.preferences(A.WARN_SCALED).get(A.WARN_SCALED) is False and not sh.answers, "warned; Don't warn again turns it off")
        e.set_preference(A.WARN_SCALED, True)
    finally:
        sh.quit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.")
    try:
        process_part(c, e, a.dir, a.socket)
        text_part(c, e, a.dir)
    finally:
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        prefs_back.put_back()
        e.close_project()
    print(f"UI scale check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
