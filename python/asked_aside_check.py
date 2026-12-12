"""What only fills in a panel is asked aside (aside.py), the shell carrying on meanwhile.

    .venv/bin/python python/asked_aside_check.py --dir /tmp/aside

On the checks' engine:
- Aside: asked three times for one key while the first is being answered, only the
  newest is answered; an engine with no socket (a check's stand-in) is answered at once.
- The shell check's cut, a second piece and a dissolve between, in the timeline. Read
  again while GetTransitions and GetRenderBar each take a second (the client made slow, as
  a busy engine is): the read takes well under a second, neither is asked on the shell's
  own connection, and the band and the bar come when they answer, the band at the cut.
- Another sequence shown before a slow answer comes: the first one's band is not drawn
  on it.
"""

import argparse
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import F, LAYOUT, Check, cut  # noqa: E402

SLOW_S = 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    from PySide6 import QtWidgets
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.aside import Aside
    from editbrain_shell.check import NoEngine
    from editbrain_shell.shell import Shell
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(f, secs):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            if f():
                return True
            settle(0.02)
        return False

    print("== Aside")
    holder = QtWidgets.QWidget()
    aside = Aside(e, holder)
    answers = []
    for n in range(3):
        aside.ask("k", lambda _e, n=n: (time.sleep(0.3), n)[1], answers.append)
    until(lambda: not aside.pending("k"), 5)
    settle(0.5)
    c.expect(answers == [2], f"asked three times at once, only the newest answered ({answers})")
    on_thread = []
    aside.ask("t", lambda _e: threading.current_thread().name, on_thread.append)
    until(lambda: on_thread, 5)
    c.expect(on_thread and on_thread[0] != threading.main_thread().name, f"asked on a thread of its own ({on_thread})")
    stand_in = []
    Aside(NoEngine(), holder).ask("k", lambda e_: e_.status(), stand_in.append)
    c.expect(len(stand_in) == 1 and isinstance(stand_in[0], Exception), f"a stand-in engine with no socket: answered at once ({stand_in})")
    aside.close()

    print("== the timeline's band and render bar")
    seq, clip = cut(e, a.dir)
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], 200 * F, 200 * F, 2400 * F)  # a second piece, cut against the first at 2400
    e.set_transition([t["id"] for t in e.timeline(seq)["tracks"] if t["kind"] == "Video"], 2400 * F, frames=24)
    other = e.add_sequence("other", (24000, 1001))
    e.add_track(other, "video", "V1")
    e.set_preference(LAYOUT, L.default())
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    sh = Shell(e)
    try:
        settle(2.0)
        host = next(h for h in sh.widgets.values() if h.panel["kind"] == "timeline" and getattr(h, "instance", None) is not None)
        tl = host.instance
        until(lambda: tl.transitions, 5)
        v1 = next(t["id"] for t in tl.tracks if t["kind"] == "Video")
        c.expect(bool(tl.transitions.get(v1)), f"the dissolve's band read ({tl.transitions})")

        asked = []
        inner = e._exchange

        def counted(msg):
            if threading.get_ident() == threading.main_thread().ident:
                k = msg.WhichOneof("kind")
                asked.append(getattr(msg, k).WhichOneof("kind"))
            return inner(msg)
        e._exchange = counted
        slow = {}
        for name in ("transitions_so_far", "render_bar"):
            real = getattr(Engine, name)

            def slowed(self, *args, real=real, **kw):
                time.sleep(SLOW_S)
                return real(self, *args, **kw)
            slow[name] = real
            setattr(Engine, name, slowed)
        try:
            tl.transitions, tl.render_stretches = {}, []
            t0 = time.perf_counter()
            tl.load()
            ms = (time.perf_counter() - t0) * 1000
            c.expect(ms < 500, f"read again with both slow ({SLOW_S:.0f} s each), the read takes {ms:.0f} ms (under 500)")
            c.expect("transitions" not in asked and "get_render_bar" not in asked,
                     f"neither asked on the shell's own connection ({sorted(set(asked))})")
            came = until(lambda: tl.transitions.get(v1), 2 * SLOW_S + 3)
            row = (tl.transitions.get(v1) or [{}])[0]
            c.expect(came and abs(row.get("cut", 0) - 2400) <= 1, f"the band comes when it answers, at the cut ({row})")
            c.expect(until(lambda: not tl.aside.pending("render bar"), 2 * SLOW_S + 3), "and the render bar")

            print("== another sequence shown before the answer")
            tl.transitions = {}
            tl.load()  # asked again (slow)
            e.play_sequence(other)
            e.pause()
            until(lambda: tl.sequence == other, 5)
            settle(2 * SLOW_S + 0.5)
            c.expect(tl.sequence == other and not tl.transitions, f"the first's band not drawn on it ({tl.transitions})")
        finally:
            e._exchange = inner
            for name, real in slow.items():
                setattr(Engine, name, real)
    finally:
        sh.close()
        e.close_project()
    print(f"Asked aside check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
