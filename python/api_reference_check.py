"""The API reference and the worked examples, held to account.

    .venv/bin/python python/api_reference_check.py --dir /tmp/eb-api

docs/api-reference.md must be what the protos make now (python/make_api_reference.py),
and every message, field, enum and value in them must say what it is. Each example in
python/examples runs, in order, against the running engine on a test picture made here
with FFmpeg, and must finish without error: a guide that no longer works fails here
rather than misleading whoever reads it.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLES = os.path.join(HERE, "examples")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    fails = []
    r = subprocess.run([sys.executable, os.path.join(HERE, "make_api_reference.py"), "--check"], capture_output=True, text=True)
    print(r.stdout.rstrip())
    if r.returncode:
        fails.append("the reference")
    work = os.path.join(a.dir, "examples")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    media = os.path.join(a.dir, "example.mov")
    if not os.path.isfile(media):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24000/1001",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-ac", "2", "-t", "8",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s24le", "-shortest", media], check=True)
    for name in sorted(f for f in os.listdir(EXAMPLES) if f.endswith(".py")):
        args = [sys.executable, os.path.join(EXAMPLES, name)]
        with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
            text = f.read()
        if "--dir" in text:
            args += ["--dir", work]
        if "--media" in text:
            args += ["--media", media]
        t0 = time.time()
        r = subprocess.run(args, capture_output=True, text=True, timeout=600)
        ok = r.returncode == 0
        print(f"  {'ok' if ok else 'FAIL'}: example {name} runs ({time.time() - t0:.1f} s)")
        if not ok:
            print("    " + (r.stderr or r.stdout).strip().replace("\n", "\n    ")[-2000:])
            fails.append(name)
    print(f"API reference check: {'PASS' if not fails else 'FAIL'}")
    for f in fails:
        print(f"FAIL: {f}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
