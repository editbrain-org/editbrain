"""Open an M5 test session in the viewer for a hands-on look: the same layers and audio
as m5_check.py, then the keyboard is yours (J/K/L, space, arrows, or whatever is bound).

    .venv/bin/python python/m5_view.py --library <m5 lib> --audio <hour24.mov> --run five --space half

It starts the engine if none is running and stops it again on Ctrl+C.

--run sync plays the sync clip from scripts/sync_media.sh with its own beep: the picture
flashes white on the beep, and the sweeping bar crosses the red line there. If the beep
comes early or late, --display-latency-ms moves the picture against the sound (positive
when the picture is late).
"""

import argparse
import os
import subprocess
import time

from m5_check import RATE, by_name, runs  # noqa: F401  (also puts editbrain_api on the path)
from editbrain.client import Engine  # noqa: E402


def start_engine(socket=None):
    """Connect to the engine, starting one if none is running: (engine, the process
    started or None)."""
    try:
        return Engine(socket), None
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    exe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "target", "release", "editbrain-engine")
    # Its own process group, so Ctrl+C reaches only this script, which then stops it.
    started = subprocess.Popen([exe] + (["--socket", socket] if socket else []), start_new_session=True)
    for _ in range(100):
        time.sleep(0.1)
        try:
            return Engine(socket), started
        except (FileNotFoundError, ConnectionRefusedError):
            pass
    started.terminate()
    raise SystemExit("the engine did not start listening within 10 s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--library", required=True)
    ap.add_argument("--audio", help="24-track MOV, for the five and mixed runs")
    ap.add_argument("--run", choices=["five", "mixed", "sync"], default="five")
    ap.add_argument("--display-latency-ms", type=float, help="set the display latency for this session")
    ap.add_argument("--sync-offset-ms", type=float, help="offset for downstream gear: positive holds the sound back, negative the picture")
    ap.add_argument("--space", choices=["half", "full"], default="half")
    a = ap.parse_args()

    e, started = start_engine(a.socket)
    try:
        run(e, a, ap)
    except KeyboardInterrupt:
        pass
    finally:
        if started:
            started.terminate()
            started.wait()
            print("engine stopped")


def run(e, a, ap):
    media = e.list_media(a.library)
    if a.run == "sync":
        clip = by_name(media)["sync"]
        d = dict(size=(1920, 1080), layers=[(a.library, clip.id, 0, "fit")])
        audio = [(clip.path, 0, 0, 0.5, 0.0)]
    else:
        if not a.audio:
            ap.error("--audio is needed for the five and mixed runs")
        d = runs(media, a.library)[a.run]
        audio = [(a.audio, t, 0, 0.02, -1.0 if t % 2 else 1.0) for t in range(24)]
    e.set_working_space(a.space)
    e.open_session(RATE, d["size"], d["layers"], audio)
    while e.status().decode.warming:
        time.sleep(0.05)
    if a.display_latency_ms is not None:
        e.set_display_latency(round(a.display_latency_ms * 48))
    if a.sync_offset_ms is not None:
        e.set_sync_offset(ms=a.sync_offset_ms)
    st = e.status()
    print(f"display latency {st.display_latency / 48:.1f} ms, sync offset {st.sync_offset / 48:+.1f} ms")
    e.viewer(True, 1280, 720)
    print(f"{a.run}/{a.space} open in the viewer. Keys:")
    for k, v in sorted(e.key_bindings().items()):
        print(f"  {k:12} {v}")
    print("Click the viewer window to give it the keyboard. Ctrl+C here closes it.")
    try:
        while True:
            time.sleep(1)
    finally:
        try:
            e.viewer(False)
        except OSError:
            pass


if __name__ == "__main__":
    main()
