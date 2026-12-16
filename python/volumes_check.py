"""Asking whether folders are there without waiting on a slow drive (editbrain.volumes.dirs),
on either system; no engine needed.

    .venv/bin/python python/volumes_check.py --dir /tmp/volumes

- Several folders on one drive, asked in one call: each is found, in the order given, and
  one that isn't a folder (missing, or a file) is left out.
- The same again at once: all found (a call's own questions never count as a slow drive's).
- A drive still not answering an earlier question (stood in for here): its paths are left
  out without being asked, the other drive's still found; once it has answered, asked again.
- A call asking several paths of a drive that takes long: it returns within its time,
  whatever the drive does.
"""

import argparse
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import volumes  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(tempfile.gettempdir(), "volumes"))
    a = ap.parse_args()
    fails = []

    def expect(ok, what):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            fails.append(what)

    root = os.path.abspath(a.dir)
    os.makedirs(root, exist_ok=True)
    folders = [os.path.join(root, f"folder {i}") for i in range(6)]
    for f in folders:
        os.makedirs(f, exist_ok=True)
    afile = os.path.join(root, "a file")
    with open(afile, "w") as f:
        f.write("x")
    missing = os.path.join(root, "not there")

    print("== several folders on one drive, in one call")
    asked = [folders[0], missing, folders[1], afile, *folders[2:]]
    got = volumes.dirs(asked)
    expect(got == folders, f"each folder found, in order, the file and the missing one left out ({len(got)} of {len(folders)})")
    got = volumes.dirs(folders)
    expect(got == folders, f"asked again at once: all found ({len(got)} of {len(folders)})")

    print("== a drive still not answering")
    slow = volumes._drive(folders[0])
    other = os.path.dirname(os.path.abspath(HERE))
    with volumes._lock:
        volumes._waiting[slow] = volumes._waiting.get(slow, 0) + 1
    try:
        t0 = time.monotonic()
        got = volumes.dirs([folders[0], other] if volumes._drive(other) != slow else [folders[0]])
        took = time.monotonic() - t0
        expect(folders[0] not in got, "a path on a drive still waiting is left out")
        if volumes._drive(other) != slow:
            expect(other in got, "another drive's folder still found")
        expect(took < volumes.TIMEOUT, f"and not waited on ({took * 1000:.0f} ms)")
    finally:
        with volumes._lock:
            volumes._waiting[slow] -= 1
            if not volumes._waiting[slow]:
                del volumes._waiting[slow]
    expect(volumes.dirs(folders[:2]) == folders[:2], "once it has answered, asked again")

    print("== a drive that takes long")
    real = os.path.isdir

    def slow_isdir(p):
        time.sleep(2.0)
        return real(p)

    volumes.os.path.isdir = slow_isdir
    try:
        t0 = time.monotonic()
        got = volumes.dirs(folders, timeout=0.3)
        took = time.monotonic() - t0
    finally:
        volumes.os.path.isdir = real
    expect(got == [] and took < 1.0, f"the call returns within its time with none found ({took * 1000:.0f} ms)")

    if os.name == "nt":
        print("== this machine's own drives (Windows)")
        system = os.environ.get("SystemDrive", "C:") + "\\"
        expect(volumes._on_a_disk(system), f"the system's drive ({system}) lies on a disk")
        drives = volumes.local_drives()
        expect(drives[:1] == [system], f"local_drives has it first ({drives})")
        expect(all(volumes._on_a_disk(d if d.endswith("\\") else d + "\\") for d in drives), "each drive it gives lies on a disk")

    print(f"Volumes check: {'FAIL' if fails else 'PASS'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
