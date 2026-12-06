"""The proxy buttons and tag under the monitors.

    .venv/bin/python python/proxy_buttons_check.py

Offscreen, on the checks engine:
- The tag says what the picture comes from: "Playing Auto ▸ 1/4" in Auto, "Showing Org"
  parked on the original, "Prx ▸" in proxies where made, two layers "1/2 + 1/8", a size
  forced but not made "1/8 not made" in the warning color; nothing without a session.
- The record monitor's header has the six, Org Auto Prx 1/2 1/4 1/8 (docs/design-guide.md);
  the source monitor's has none; the row under each monitor is the tag alone.
- Each button clicked sets the engine's proxy mode at once and is the one lit.
- The same status twice repaints nothing (it comes every half second).
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, ctl  # noqa: E402


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    c = Check()
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtTest import QTest

    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.kinds import monitor as MON
    from editbrain_shell.shell import Shell

    print("== the tag")

    def status(mode, *layers, open_=True):
        return ctl.Status(proxy=mode, session_open=open_, layers=[ctl.LayerStatus(**l) for l in layers])

    cases = [
        (status("auto", dict(proxy="quarter-lb", shown_frame=3)), "auto", True, ("Playing Auto ▸ 1/4", False)),
        (status("auto", dict(proxy="", shown_frame=3)), "auto", False, ("Showing Auto ▸ Org", False)),
        (status("originals", dict(proxy="", shown_frame=3)), "originals", False, ("Showing Org", False)),
        (status("proxies", dict(proxy="half-lb", shown_frame=3)), "proxies", True, ("Playing Prx ▸ 1/2", False)),
        (status("auto", dict(proxy="eighth-lb", shown_frame=1), dict(proxy="half-lb", shown_frame=1)), "auto", True, ("Playing Auto ▸ 1/2 + 1/8", False)),
        (status("eighth-lb", dict(proxy_not_made="eighth-lb", shown_frame=-1)), "eighth", True, ("No Proxy", True)),
        (status("auto", dict(proxy="half-lb", shown_frame=-1)), "auto", True, ("", False)),
    ]
    for s, mode, moving, want in cases:
        got = MON.tag_of(s, mode, moving)
        c.expect(got == want, f"{want[0] or 'nothing'}{' (warning)' if want[1] else ''}: {got}")

    e = Engine(a.socket)
    from editbrain_shell import proxies as PX
    was = PX.mode_of(e.status())
    sh = None
    try:
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference("shell.layout", L.default())
        e.set_proxy(mode="auto", save_as_default=True)
        sh = Shell(e)
        for w in sh.windows:
            w.resize(1800, 1000)
            w.show()
        settle(1.5)
        mons = {h.instance.role: h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor"}
        rows = {r: m.proxy_row for r, m in mons.items()}

        print("== the buttons")
        rec, src = rows.get("record"), rows.get("source")
        c.expect(rec is not None and src is not None, f"both monitors have the row ({sorted(rows)})")
        rec.repaint()
        src.repaint()
        for m in mons.values():
            if m.hdr is None:
                m.header()
        seg = (mons["record"].hdr or {}).get("proxy")
        labels = [b.label for b in seg.buttons.values()] if seg is not None else []
        c.expect(labels == ["Org", "Auto", "Prx", "1/2", "1/4", "1/8"], f"the record monitor's header: {' '.join(labels)}")
        c.expect("proxy" not in (mons["source"].hdr or {}), "the source monitor's has none")
        c.expect(not rec.boxes and not src.boxes, "the rows under the monitors are the tag alone")
        c.expect(rec.mode == "auto" and seg is not None and seg.value() == "auto", f"Auto lit to start ({rec.mode}, {seg.value() if seg else None})")
        for mode, label in MON.ProxyRow.BUTTONS:
            if seg is None:
                break
            QTest.mouseClick(seg.buttons[mode], QtCore.Qt.MouseButton.LeftButton)
            settle(0.7)
            engine = MON.PX.mode_of(e.status())
            rec.follow(e.status(), True, False)
            c.expect(engine == mode and seg.value() == mode and rec.mode == mode,
                     f"{label} clicked: the engine plays {engine}, {seg.value()} lit (the tag follows: {rec.mode})")

        print("== light")
        s = e.status()
        rec.follow(s, True, False)
        settle(0.2)
        paints = []
        filt = PaintCount(paints)
        rec.installEventFilter(filt)
        rec.follow(s, True, False)
        settle(0.2)
        c.expect(not paints, f"the same status again repaints nothing ({len(paints)} paints)")
        rec.removeEventFilter(filt)
    finally:
        e.set_proxy(mode=was, save_as_default=True)
        if sh is not None:
            sh.quit()
    print("Proxy buttons check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


class PaintCount:
    """An event filter counting paints (made a QObject on first use)."""

    def __new__(cls, out):
        from PySide6 import QtCore

        class F(QtCore.QObject):
            def eventFilter(self, o, ev):
                if ev.type() == QtCore.QEvent.Type.Paint:
                    out.append(1)
                return False
        return F()


if __name__ == "__main__":
    main()
