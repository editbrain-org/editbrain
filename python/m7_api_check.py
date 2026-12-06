"""M7 step 9 check: the engine API docs, and a bare client built from them.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_api_check.py --dir /tmp/m7a

- docs/api.md lists every command and query in the protos once, as mandatory or
  optional, and names none that do not exist.
- python/bare_client.py, an edit system with no editbrain library (a socket, the
  generated protobuf modules and a Tk window), sends only messages the docs call
  mandatory, and with them opens a project, ingests and cuts, plays, and undoes.
- Its window shows the picture: captured from X while it holds a frame, the window has
  a picture in it (not one color), the same both times for one frame, and another
  picture for another frame. Played 4 s, nothing is late (judged with the screen on).
The camera file from scripts/m7_sound_media.sh.
"""

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "editbrain_api"))
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402  (the check's own view, not the bare client's)
from editbrain.v1 import commands_pb2 as cmd  # noqa: E402
from editbrain.v1 import control_pb2 as ctl  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
LIBRARIES = test_media("m7a")
DOCS = os.path.join(HERE, "..", "docs", "api.md")
GRID = (32, 18)


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            self.failures.append(what)


def messages():
    """Every command and query message the protocol has."""
    kinds = lambda m: {f.message_type.name for f in m.DESCRIPTOR.oneofs_by_name["kind"].fields}
    return kinds(cmd.Command), kinds(ctl.Query)


def documented():
    """The messages docs/api.md's tables name, mandatory and optional."""
    text = open(DOCS, encoding="utf-8").read()
    mandatory, optional = text.split("## Mandatory connections")[1].split("## Optional connections")
    names = lambda part: re.findall(r"`(\w+)`", "\n".join(line.split("|")[1] for line in part.splitlines()
                                                         if line.startswith("| `")))
    return names(mandatory), names(optional)


def docs_part(c):
    commands, queries = messages()
    every = commands | queries
    mandatory, optional = documented()
    listed = mandatory + optional
    missing = sorted(every - set(listed))
    twice = sorted({n for n in listed if listed.count(n) > 1})
    unknown = sorted(set(listed) - every)
    c.expect(not missing, f"every one of the {len(every)} commands and queries is in docs/api.md{': missing ' + ', '.join(missing) if missing else ''}")
    c.expect(not twice, f"each is listed once{': twice ' + ', '.join(twice) if twice else ''}")
    c.expect(not unknown, f"none listed that does not exist{': ' + ', '.join(unknown) if unknown else ''}")
    print(f"  {len(set(mandatory))} mandatory, {len(set(optional))} optional")
    return set(mandatory)


def capture(window):
    """The window's pixels from X (xwd), or on Windows from the screen, as luminance means
    on a coarse grid."""
    if os.name == "nt":
        from check_media import screen_pixels
        width, height, stride, data = screen_pixels(window)
    else:
        raw = subprocess.run(["xwd", "-silent", "-id", str(window)], capture_output=True, check=True).stdout
        h = struct.unpack(">25I", raw[:100])
        header, width, height, bpp, stride, ncolors = h[0], h[4], h[5], h[11], h[12], h[19]
        if bpp != 32:
            raise RuntimeError(f"xwd gave {bpp} bits a pixel")
        data = raw[header + 12 * ncolors:]
    gw, gh = GRID
    grid = []
    for gy in range(gh):
        for gx in range(gw):
            total = n = 0
            for y in range(gy * height // gh, (gy + 1) * height // gh, 4):
                row = y * stride
                for x in range(gx * width // gw, (gx + 1) * width // gw, 4):
                    b, g, r = data[row + 4 * x:row + 4 * x + 3]
                    total += 0.2126 * r + 0.7152 * g + 0.0722 * b
                    n += 1
            grid.append(total / max(n, 1))
    return grid, (width, height)


def spread(a):
    m = sum(a) / len(a)
    return (sum((v - m) ** 2 for v in a) / len(a)) ** 0.5


def apart(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def awake():
    if os.name == "nt":
        return True  # the check runner holds the screen on (SetThreadExecutionState)
    q = subprocess.run(["xset", "q"], capture_output=True, text=True).stdout
    return "Monitor is On" in q


def client_part(c, e, mandatory, scratch):
    shutil.rmtree(LIBRARIES, ignore_errors=True)
    os.makedirs(LIBRARIES)
    library = fresh_library(LIBRARIES)
    project = os.path.join(scratch, "bare.ebp")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(project + ext):
            os.remove(project + ext)
    shutil.rmtree(os.path.splitext(project)[0] + " Bins", ignore_errors=True)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "bare_client.py"), "--socket", e.path,
                          "--media", SOURCE, "--library", library, "--project", project],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    window, shots, done = 0, [], None
    try:
        for line in p.stdout:
            said = json.loads(line)
            if "window" in said:
                window = said["window"]
            elif "parked" in said:
                t0 = time.time()
                while True:
                    v = e.status().viewer
                    if (v.open and v.window == window) or time.time() - t0 > 10:
                        break
                    time.sleep(0.05)
                c.expect(v.open and v.window == window, f"frame {said['frame']}: the engine presents into the bare client's window ({v.window})")
                # Read once the frame is up and held: a first frame from files not in the
                # disk's cache takes longer than a few refreshes.
                t0 = time.time()
                while True:
                    a, size = capture(window)
                    time.sleep(0.2)
                    b, _ = capture(window)
                    if (spread(a) > 3 and apart(a, b) < 1.5) or time.time() - t0 > 10:
                        break
                shots.append((said["frame"], a, b))
                if len(shots) == 2:
                    e.reset_stats()  # count only the playing that follows
                p.stdin.write("next\n")
            elif "done" in said:
                done = said
                st = e.status()
        p.wait(30)
    finally:
        if p.poll() is None:
            p.kill()
    c.expect(p.returncode == 0 and done is not None, f"the bare client ran to the end (exit {p.returncode})")
    if not done:
        return
    sent = set(done["sent"])
    c.expect(sent <= mandatory, f"it sent only mandatory messages ({len(sent)}: {', '.join(sorted(sent))})"
             + (f"; not mandatory: {', '.join(sorted(sent - mandatory))}" if sent - mandatory else ""))
    c.expect(done["items"] == 4 and done["items_after_undo"] == 2,
             f"its cut has two pieces on V1 and A1 ({done['items']} items), one each after undo ({done['items_after_undo']})")
    want = 4 * 24000 / 1001
    c.expect(done["positions"] >= 60 and done["first"] <= 2 and abs(done["last"] - want) < 6,
             f"it played 4 s, seen on the stream: {done['positions']} positions, frame {done['first']} to {done['last']} (about {want:.0f})")
    (fa, a1, a2), (fb, b1, b2) = shots
    print(f"  window {size[0]}x{size[1]}: frame {fa} spread {spread(a1):.1f}, frame {fb} spread {spread(b1):.1f}; "
          f"same frame apart {apart(a1, a2):.2f} and {apart(b1, b2):.2f}, the two frames apart {apart(a1, b1):.2f}")
    c.expect(spread(a1) > 3 and spread(b1) > 3, "its window shows a picture, not one color")
    c.expect(apart(a1, a2) < 1.5 and apart(b1, b2) < 1.5, "a frame held shows the same both times")
    c.expect(apart(a1, b1) > 4 * max(apart(a1, a2), apart(b1, b2), 0.5), "another frame shows another picture")
    late = st.pacer.late_ticks
    if awake():
        c.expect(late == 0 and st.render.viewer_stalls == 0, f"played into its window with nothing late ({late}) or stalled ({st.render.viewer_stalls})")
    else:
        print(f"  (screen off: pacing not judged; late {late})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    print("docs:")
    mandatory = docs_part(c)
    print("bare client:")
    client_part(c, Engine(a.socket), mandatory, a.dir)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7 API check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
