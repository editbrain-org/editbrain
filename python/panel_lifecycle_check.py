"""Every panel through its life, as a person uses the shell: nothing it does may fail.

    .venv/bin/python python/panel_lifecycle_check.py --dir /tmp/panel_lifecycle

Opening a project makes the panels again, a tool shows over the bins and Bins comes
back, a layout is applied, a panel is closed and opened again, the theme changes. A
panel's leftovers (a timer, a refresh it asked for, a header widget lent to its group)
must not outlive it. The running shell's loop deletes widgets (deleteLater) between
events; this check does the same after every step (settle), which a plain
processEvents does not, so a widget used after its deletion fails here as it would in
the shell.

- Every tool from the tool strip, each time back to Bins with the strip's own click.
- Every panel the Window menu opens, and every registered panel kind not opened so.
- Every tab of every group shown in turn after each step (a group showing its panel's
  header: a dead one fails).
- Each panel made again (as opening a project does), its old self's timers run late.
- The layout applied again, and the default one.
- Each panel closed, then opened again.
- A theme change.
- No uncaught error, no panel showing an error, after any of it.
- Every panel narrows to NARROW px or less (a panel sits beside others, the Page beside
  the bins: one that holds itself wide leaves its neighbors no room). Those not yet
  brought down are listed in NOT_YET_NARROW, a list that may only shrink.
"""

import argparse
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402

# Kinds made only by the layout or the shell itself, or that need a thing to show.
NARROW = 400  # px: the most a panel may hold itself wide
# Not yet brought down (docs/design-guide.md, Not yet), their narrowest when listed.
NOT_YET_NARROW = {}  # every panel brought down
SKIP_KINDS = {"monitor", "timeline", "bin", "buttonbar", "toolband"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain import registry
    from editbrain_shell import actions as A
    from editbrain_shell import tool_strip as TS
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Group, Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    errors = []
    details = {}  # each different error's whole traceback, the first time

    def note(where_, text):
        last = text.strip().splitlines()[-1]
        last = last.replace("Error calling Python override of QObject::eventFilter(): ", "")
        errors.append(f"{where_}: {last}")
        details.setdefault(last[:200], f"{where_}\n{text.strip()}")

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)
        # As the shell's own loop does between events: widgets given up are deleted.
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete.value)
        app.processEvents()

    def caught(where):
        def hook(t, v, tb):
            note(where[0], "".join(traceback.format_exception(t, v, tb)))
        return hook

    where = ["start"]

    def step(name, fn):
        where[0] = name
        if os.environ.get("EDITBRAIN_STEP_LOG"):  # each step with the time, to set beside the engine's log
            print(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} step {name}", flush=True)
        try:
            fn()
        except Exception:  # noqa: BLE001
            note(name, traceback.format_exc())
        settle(0.35)
        sweep(name)

    def sweep(name):
        """Every tab of every group shown in turn (its header with it), then the first back."""
        where[0] = f"{name}, every tab shown"
        for win in sh.windows:
            for g in win.findChildren(Group):
                was = g.currentIndex()
                for i in range(g.count()):
                    try:
                        g.setCurrentIndex(i)
                    except Exception:  # noqa: BLE001
                        note(where[0], traceback.format_exc())
                    app.processEvents()
                g.setCurrentIndex(was)
        settle(0.1)
        bad = [(p, h.error) for p, h in sh.widgets.items() if getattr(h, "error", None)]
        for p, err in bad:
            note(f"{name}: the {p} panel shows an error", "\n".join(map(str, err)) if isinstance(err, tuple) else str(err))

    def run(action):
        A.run(A.Context(sh, sh.focused_panel()), action)

    saved = e.preferences(LAYOUT).get(LAYOUT)
    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        seq, _clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        before = sys.excepthook
        sys.excepthook = caught(where)
        settle(1.5)
        resets0 = e.status().render.device_resets

        print("== the tool strip: each tool, then Bins")
        strip = getattr(sh.windows[0], "tool_strip", None)
        for kind, action in TS.TOOLS_ACTION:
            if action not in A.ACTIONS:
                continue
            if strip is not None:
                step(f"tool {kind}", lambda k=kind, ac=action: strip.clicked(k, ac))
                step(f"tool {kind}, then Bins", lambda k=kind, ac=action: strip.clicked(k, ac) if strip.showing() == k else sh.show_bins())
            else:
                step(f"tool {kind}", lambda ac=action: run(ac))
                step(f"tool {kind}, then Bins", sh.show_bins)
        c.expect(not errors, f"every tool and back to Bins, {len(TS.TOOLS_ACTION)} tools ({errors[:3]})")

        print("== every panel the Window menu opens, and every other kind")
        n = len(errors)
        for p in A.PANELS:
            if p[0] in A.ACTIONS:
                step(f"open {p[2]}", lambda ac=p[0]: run(ac))
        for name in ("shell.keyboard", "shell.settings", "help.show", "analytics.show", "project.window"):
            if name in A.ACTIONS:
                step(f"open by {name}", lambda ac=name: run(ac))
        open_kinds = {h.panel["kind"] for h in sh.widgets.values()}
        for kind, k in sorted(registry.panels.items()):
            if kind in SKIP_KINDS or kind in open_kinds or kind == "header_test":
                continue
            step(f"open kind {kind}", lambda kind=kind, k=k: sh.open_panel({"id": f"lc-{kind}", "kind": kind, "title": k.title}, next_to="timeline"))
        kinds = sorted({h.panel["kind"] for h in sh.widgets.values()})
        c.expect(len(errors) == n, f"every panel opened, {len(kinds)} kinds ({errors[n:n + 3]})")

        print("== each panel narrows")
        wide = {}
        for pid, h in sh.widgets.items():
            w = h.minimumSizeHint().width()
            k = h.panel["kind"]
            if w > NARROW and k not in NOT_YET_NARROW:
                wide[k] = w
        c.expect(not wide, f"every panel narrows to {NARROW} px or less, but for those not yet brought down ({wide})")
        down = sorted(k for k in NOT_YET_NARROW if all(h.minimumSizeHint().width() <= NARROW for h in sh.widgets.values() if h.panel["kind"] == k)
                      and any(h.panel["kind"] == k for h in sh.widgets.values()))
        c.expect(not down, f"those brought down since are off the not-yet list ({down})")

        print("== each panel made again (as opening a project does), its old self's timers late")
        n = len(errors)
        for pid, h in list(sh.widgets.items()):
            if h.instance is None:
                continue
            old = h.instance
            timers = [t for t in vars(old).values() if isinstance(t, QtCore.QTimer)]

            def again(h=h, old=old, timers=timers):
                for t in timers:  # the old one's timers due as it goes
                    t.start(0)
                state = old.state()
                h.build(state)
                h.build(state)  # made twice in one moment (a project opening): the first one's own calls still to come
            step(f"rebuild {pid}", again)
        c.expect(len(errors) == n, f"each of {len(sh.widgets)} panels made again, nothing of the old one failing ({errors[n:n + 3]})")

        print("== layouts")
        n = len(errors)
        step("the layout applied again", lambda: sh.apply(sh.snapshot()))
        step("the default layout", lambda: sh.apply(L.default()))
        for kind, action in TS.TOOLS_ACTION:
            if action in A.ACTIONS:
                step(f"tool {kind} after the default", lambda ac=action: run(ac))
        step("Bins again", sh.show_bins)
        c.expect(len(errors) == n, f"layouts applied, the tools again ({errors[n:n + 3]})")

        print("== closed and opened again")
        n = len(errors)
        for pid, h in list(sh.widgets.items()):
            if h.panel["kind"] in SKIP_KINDS or pid in ("bins",):
                continue
            panel = dict(h.panel)
            step(f"close {pid}", lambda pid=pid: sh.close_in_place([pid]))
            step(f"open {pid} again", lambda panel=panel: sh.open_panel(panel, next_to="timeline"))
        c.expect(len(errors) == n, f"each panel closed and opened again ({errors[n:n + 3]})")

        print("== a theme change")
        n = len(errors)
        step("theme", lambda: sh.load_theme())
        c.expect(len(errors) == n, f"a theme change ({errors[n:n + 3]})")
        # Every tab switch hides and shows the scopes and monitors: the engine must keep
        # its GPU device through all of it (the scopes' swapchains, made and destroyed
        # over and over, lost it; the scopes are plain X images).
        st = e.status()
        c.expect(st.render.device_resets == resets0 and not st.scopes.window_lost,
                 f"the engine kept its GPU device throughout ({st.render.device_resets - resets0} losses; scopes: {st.scopes.window_lost!r})")
        sys.excepthook = before
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
        e.set_preference(LAYOUT, saved) if saved is not None else e.set_preference(LAYOUT, remove=True)
    if errors:
        print(f"{len(errors)} errors in all, {len(details)} different:")
        for text in details.values():
            print("---- " + "\n     ".join(text.splitlines()[-14:]))
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Panel lifecycle check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
