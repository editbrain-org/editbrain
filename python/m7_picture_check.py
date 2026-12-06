"""M7 step 8 check: the picture path, driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_picture_check.py --dir /tmp/m7v
    .venv/bin/python python/m5_check.py --library ... --audio ... --client-window

The camera file from scripts/m7_sound_media.sh, ingested into a fresh library: a cut
of two pieces of it on the record monitor, the clip itself on the source monitor, each
presented into a window this check owns (python/client_window.py).
- The two monitors keep their own positions; one plays at a time; an edit made from
  the source is played by the record monitor waiting behind it.
- Each window is the client's: the engine follows its size and lets it go when it
  closes. The engine's own window goes full screen and back, and shows the record
  monitor only.
- With the screen on (part "screen"): the picture is paced by the window's own vsync
  at each refresh the screen is switched to with xrandr (60, 50 and 23.98 Hz), with
  nothing late, stale or missed. The screen goes back to its mode afterwards.
The M5 acceptance run into a client window is m5_check.py --client-window.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
LIBRARIES = test_media("m7v")
LIBRARY = fresh_library(LIBRARIES)
F = 705_600_000 * 1001 // 24000
RATE = (24000, 1001)
CUT = 240
A_IN, B_IN = 100, 1000
HERE = os.path.dirname(os.path.abspath(__file__))
RATES = ["60.00", "50.00", "23.98"]


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


class Window:
    """A window this client owns, in a process of its own."""

    def __init__(self, title, size, at):
        self.p = subprocess.Popen([sys.executable, os.path.join(HERE, "client_window.py"), "--title", title, "--size", size, "--at", at],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.id = json.loads(self.p.stdout.readline())["window"]

    def send(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()

    def close(self):
        if self.p.poll() is None:
            self.send("close")
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()


def awake():
    """Whether the screen is on and unlocked: otherwise the driver throttles windows."""
    from check_media import asleep
    return not asleep()


def screen_mode():
    """(output, mode, rate) of the screen in use, from xrandr."""
    out = subprocess.run(["xrandr"], capture_output=True, text=True).stdout
    output = None
    for line in out.splitlines():
        if " connected" in line:
            output = line.split()[0]
        m = re.match(r"\s+(\d+x\d+)\s+(.*)", line)
        if output and m and "*" in m.group(2):
            rate = next(r for r in m.group(2).split() if "*" in r)
            return output, m.group(1), rate.rstrip("*+")
    raise RuntimeError("no screen in use")


def wait_for(cond, secs=5):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < secs:
        if cond():
            return True
        time.sleep(0.05)
    return False


def monitor(st, role):
    return next(m for m in st.monitors if m.monitor == role)


def setup(e, c, path):
    for old in os.listdir(LIBRARIES):
        if old.startswith("lib"):
            shutil.rmtree(os.path.join(LIBRARIES, old), ignore_errors=True)
    e.clear_ingested()
    job = e.ingest(LIBRARY, [SOURCE])[0]["job"]
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 300:
        j = next((j for j in e.status().ingest if j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(j.state == "done", f"the camera file ingested: {j.state}: {j.note}")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("cam", f"{LIBRARY}#{j.media}")
    seq = e.add_sequence("cut", RATE)
    e.add_track(seq, "video", "V1")
    e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], A_IN * F, CUT * F, 0)
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], B_IN * F, CUT * F, CUT * F)
    return clip, seq


def warm(e):
    t0 = time.perf_counter()
    while e.status().decode.warming and time.perf_counter() - t0 < 30:
        time.sleep(0.05)


def monitors_part(e, c, clip, seq):
    print("== two monitors, each in a window of the client's")
    ROLE = {"record": 1, "source": 2}
    rec, src = Window("record monitor", "1280x720", "0,0"), Window("source monitor", "1280x720", "1300,0")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.show_in(rec.id, "record")
    e.set_monitor("source")
    e.play_clip(clip)
    e.show_in(src.id, "source")
    warm(e)
    # Each render thread reports its window at the end of its next refresh.
    wait_for(lambda: all(m.viewer.window for m in e.status().monitors))
    st = e.status()
    c.expect(st.end_frame > 2000 and st.rate_num == RATE[0] and len(st.layers) == 1 and len(st.mix) == 1 and not st.problems,
             f"the source monitor plays the clip: {st.end_frame} frames at {st.rate_num}/{st.rate_den}, its picture and its sound")
    views = {m.monitor: m.viewer.window for m in st.monitors}
    c.expect(views == {ROLE["record"]: rec.id, ROLE["source"]: src.id}, f"each monitor in its own window: {views}")
    e.set_monitor("record")
    e.seek_frame(100)
    e.set_monitor("source")
    e.seek_frame(1500)
    time.sleep(0.3)
    e.play()
    time.sleep(2)
    st = e.status()
    s, r = monitor(st, ROLE["source"]), monitor(st, ROLE["record"])
    c.expect(st.monitor == ROLE["source"] and s.playing and s.frame > 1530 and not r.playing and r.frame == 100,
             f"the source plays on from 1500 ({s.frame}), the record stays on 100 ({r.frame})")
    e.set_monitor("record")
    time.sleep(0.3)
    st = e.status()
    s, r = monitor(st, ROLE["source"]), monitor(st, ROLE["record"])
    left = s.frame
    c.expect(st.monitor == ROLE["record"] and st.frame == 100 and not s.playing, f"making the record active stops the source where it is ({left}), and status is the record's")
    e.play()
    time.sleep(2)
    e.pause()
    st = e.status()
    s, r = monitor(st, ROLE["source"]), monitor(st, ROLE["record"])
    c.expect(r.frame > 130 and s.frame == left, f"the record plays ({r.frame}), the source keeps its place ({s.frame})")
    st = e.status()
    line = f"nothing late or stale ({st.pacer.late_ticks}, {st.pacer.stale_ticks})"
    if awake():
        c.expect(st.pacer.late_ticks == 0 and st.pacer.stale_ticks == 0, line)
    else:
        print(f"  not judged with the screen off (the driver holds the windows back): {line}")

    print("== an edit from the source plays on the record monitor behind it")
    e.set_monitor("source")
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], 2000 * F, 24 * F, 0)
    e.set_monitor("record")
    e.seek_frame(10)
    c.expect(wait_for(lambda: e.status().layers[0].shown_frame == 2010), f"frame 10 now shows clip frame 2010 ({e.status().layers[0].shown_frame})")
    e.undo()
    e.seek_frame(10)
    c.expect(wait_for(lambda: e.status().layers[0].shown_frame == A_IN + 10), "and undone, frame 110 again")

    print("== the client's windows are the client's")
    # Sizes are the window's pixels, which Qt scales on a high-density screen.
    was = (e.status().viewer.width, e.status().viewer.height)
    rec.send("resize 960 540")
    c.expect(wait_for(lambda: e.status().viewer.width * 4 == was[0] * 3), f"the record window made smaller, the engine follows: {was} to {e.status().viewer.width}x{e.status().viewer.height}")
    # Destroyed without a word: the engine finds out, and may lose its device (it is
    # made again).
    src.close()
    e.set_monitor("source")
    c.expect(wait_for(lambda: e.status().viewer.window_lost != ""), f"the source window destroyed without a word, let go: {e.status().viewer.window_lost!r}")
    st = e.status()
    c.expect(not st.viewer.open and st.session_open, f"the source monitor plays on without a window: open {st.viewer.open}, session {st.session_open}")
    # The driver can take 16 s or more to give up on a device that presented into a
    # destroyed window, before the new window is given or after: either way the engine
    # answers once it has, and the new window, still there, is kept on the new device.
    src = Window("source monitor again", "1280x720", "1300,0")
    t0 = time.perf_counter()
    e.show_in(src.id, "source")
    took = time.perf_counter() - t0
    t1 = time.perf_counter()
    e.seek_frame(1000)
    behind = time.perf_counter() - t1
    # Answered at once, holding nothing up behind it, however long the surface takes.
    c.expect(took < 0.05 and behind < 0.05, f"giving a window is answered at once ({took * 1e3:.1f} ms) and the next command waits for nothing ({behind * 1e3:.1f} ms)")
    ok = wait_for(lambda: e.status().viewer.window == src.id and e.status().layers[0].shown_frame == 1000, secs=40)
    st = e.status()
    c.expect(ok, f"and takes a new window, picture and all, in {time.perf_counter() - t0:.1f} s (the device made again {st.render.device_resets} times)")
    e.show_in(0, "source")
    src.close()
    e.set_monitor("source")
    e.show_in(0x7ffffff0, "source")  # no such window
    said = wait_for(lambda: "could not be presented into" in e.status().viewer.window_lost)
    c.expect(said and not e.status().viewer.open, f"a window that is not there is reported on the stream: {e.status().viewer.window_lost!r}")
    e.show_in(0, "source")
    try:
        e.viewer(True, 1280, 720)
        refused = ""
    except EngineError as err:
        refused = str(err)
    c.expect("record monitor" in refused, f"the engine's own window is the record monitor's: {refused!r}")
    e.set_monitor("record")
    # Let go first, as editbrain.qt.Monitor does when its window closes: then the
    # window can go at once, and the device is kept.
    resets = e.status().render.device_resets
    e.show_in(0, "record")
    c.expect(not e.status().viewer.open, "the record window let go before it closes")
    rec.close()
    time.sleep(1)
    c.expect(e.status().render.device_resets == resets, f"which keeps the device ({e.status().render.device_resets - resets} resets)")
    return rec, src


def own_window_part(e, c):
    print("== the engine's own window, full screen and back")
    e.set_monitor("record")
    e.viewer(True, 1280, 720)
    c.expect(wait_for(lambda: (lambda v: v.open and v.window == 0)(e.status().viewer)), "open")
    screens = list(e.status().viewer.screens)
    name = screens[0].name if screens else ""
    e.viewer(True, full_screen=True, screen=name)
    ok = wait_for(lambda: e.status().viewer.full_screen and e.status().viewer.width == screens[0].width)
    v = e.status().viewer
    c.expect(ok, f"full screen on {name}: {v.width}x{v.height}, screens {[(s.name, s.width, s.height, s.refresh_hz) for s in screens]}")
    e.viewer(True, 1280, 720, full_screen=False)
    ok = wait_for(lambda: not e.status().viewer.full_screen and e.status().viewer.width == 1280)
    v = e.status().viewer
    c.expect(ok, f"and back to a window ({'full screen' if v.full_screen else 'a window'}, {v.width}x{v.height})")
    e.viewer(False)


def screen_part(e, c, seq):
    print("== paced by the screen's own refresh, switched with xrandr")
    if not awake():
        c.expect(False, "the screen is on and unlocked (it is off or locked: windows are throttled, so pacing can't be seen)")
        return
    output, mode, was = screen_mode()
    rec = Window("record monitor", "1280x720", "0,0")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.show_in(rec.id, "record")
    warm(e)
    try:
        for rate in RATES:
            subprocess.run(["xrandr", "--output", output, "--mode", mode, "--rate", rate], check=True)
            time.sleep(4)
            e.seek_frame(0)
            time.sleep(1)
            e.reset_stats()
            e.play()
            a = e.status()
            time.sleep(10)
            b = e.status()
            e.pause()
            passes = (b.render.frames - a.render.frames) / 10
            want = float(rate)
            hz = b.viewer.display_hz
            line = (f"{rate} Hz: measured {hz:.3f}, {passes:.1f} refreshes a second; late {b.pacer.late_ticks}, stale {b.pacer.stale_ticks}, "
                    f"missed {b.render.missed_vsyncs}, stalls {b.render.viewer_stalls}")
            c.expect(abs(hz - want) < 0.01 * want and abs(passes - want) < 0.03 * want and b.render.viewer_stalls == 0
                     and (b.pacer.late_ticks, b.pacer.stale_ticks, b.render.missed_vsyncs) == (0, 0, 0), line)
    finally:
        subprocess.run(["xrandr", "--output", output, "--mode", mode, "--rate", was])
        rec.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where the check's project files go")
    ap.add_argument("--part", choices=["monitors", "screen", "all"], default="all")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.makedirs(LIBRARIES, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    print("== a cut of two pieces of the camera file, and the clip")
    clip, seq = setup(e, c, os.path.join(a.dir, "picture.ebproj"))
    if a.part in ("monitors", "all"):
        monitors_part(e, c, clip, seq)
        own_window_part(e, c)
    if a.part in ("screen", "all"):
        screen_part(e, c, seq)
    e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M7 picture check: FAIL")
        sys.exit(1)
    print("M7 picture check: PASS")


if __name__ == "__main__":
    main()
