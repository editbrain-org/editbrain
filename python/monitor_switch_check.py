"""Switching monitors while one plays: the one left is heard to stop.

    .venv/bin/python python/monitor_switch_check.py --dir /tmp/monitorswitch

The transport events say the active monitor's playhead. Playing the record monitor and
then making the source monitor active (a click on it) pauses the record monitor; the
stream must say so, or a timeline following the record monitor moves its playhead on by
itself while the picture has stopped.
- Record playing: its transport events move.
- SetMonitor source: an event for the record monitor not moving comes before the first
  for the source monitor, and the record monitor's playhead stays where it stopped.
- Ganged, both play on: no such stop is said.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

RECORD, SOURCE = 1, 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    st = None
    try:
        seq, clip = cut(e, a.dir)
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        st = e.subscribe(topics=("transport",))

        def drain(secs):
            out, t0 = [], time.time()
            while time.time() - t0 < secs:
                ev = st.get(timeout=0.05)
                if ev is not None and ev.HasField("transport"):
                    out.append(ev.transport)
            return out

        print("== the record monitor playing")
        drain(0.3)
        e.play()
        evs = drain(1.0)
        c.expect(any(t.monitor == RECORD and t.motion_num for t in evs), f"its events say it moves ({len(evs)} events)")

        print("== the source monitor made active")
        e.set_monitor("source")
        evs = drain(0.6)
        order = [(t.monitor, t.motion_num) for t in evs]
        first_source = next((i for i, t in enumerate(evs) if t.monitor == SOURCE), len(evs))
        stopped = [t for t in evs[:first_source] if t.monitor == RECORD and t.motion_num == 0]
        c.expect(bool(stopped), f"the record monitor is said to stop, before the source monitor is said ({order[:6]})")
        if stopped:
            at = stopped[-1].frame
            e.set_monitor("record")
            evs = drain(0.4)
            now = next((t.frame for t in evs if t.monitor == RECORD), None)
            c.expect(now == at and not any(t.motion_num for t in evs if t.monitor == RECORD),
                     f"and it is where it stopped, still, when made active again ({at}, {now})")

        print("== ganged")
        e.set_gang(True)
        e.play()
        drain(0.5)
        e.set_monitor("source")
        evs = drain(0.6)
        c.expect(not any(t.monitor == RECORD and t.motion_num == 0 for t in evs), "both play on: no stop is said")
        e.pause()
        e.set_monitor("record")
        e.pause()
    finally:
        try:
            e.set_gang(False)
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if st is not None:
            st.close()
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
    print(f"Monitor switch check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
