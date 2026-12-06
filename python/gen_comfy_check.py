"""Generating with ComfyUI: the plumbing, against a stand-in ComfyUI (no card needed).

    .venv/bin/python python/gen_comfy_check.py --dir /tmp/gen-comfy

A small HTTP server here answers as ComfyUI does (/system_stats, /prompt, /queue,
/history, /view, /upload/image), "making" a two-second FFmpeg clip:
- workflows: Wan 2.2 5B takes a prompt, seconds (in its 4n + 1 frames), size (to its 32
  pixels) and a seed (one chosen when not given); a frame to start from adds a LoadImage
  into start_image; what it doesn't take, no prompt, or a size out of range is refused.
  LTX-2.3 from a frame needs the frame. The card table: a Turing 24 GB card runs Wan,
  LTX and SDXL stills (tested), a 16 or 12 GB card Wan and stills, an 8 GB card none
  (what a machine is offered is spec.py's: gen_interface_check); LTX needs PyTorch 2.8 in the
  install.
- Made by the engine (Generate), its worker asking the stand-in the suite told it of:
  the workflow sent is the filled one (prompt, seed, editbrain's file prefix); the frame
  is uploaded first; the shot is named by a shot id, never its prompt, and comes into the
  Generated bin as a clip whose gen.* properties say what made it, in the sequence's
  size and rate; nothing is left outside the library.
- A workflow ComfyUI refuses (a model missing) says which node and why; one that fails
  as it runs says ComfyUI's own words.
- local: an install is found (main.py and its own Python); one editbrain starts is
  stopped by it, one it didn't start is never stopped.
- setup: look() adopts an install in the folder named, else plans a fresh one, and
  says what it would take; no card, a card too small, an old driver or too little disk
  each block it, saying why. A download stopped part way picks up where it stopped
  (a Range request), its size checked; a short file is refused and kept to pick up.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import own_homes, prune_project_libraries, processes_matching  # noqa: E402
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from gen_stand_ins import Fake, comfy as stand_in, server  # noqa: E402,F401  (gen_interface_check takes Fake and server from here)

prune_project_libraries(os.path.dirname(test_media("gen-comfy")), "gen-comfy")


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def own_python(folder):
    """An install's own Python at folder/venv: a link to this one on Unix, a real
    environment on Windows (links there need an administrator)."""
    if os.name == "nt":
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", os.path.join(folder, "venv")], check=True)
        return
    os.makedirs(os.path.join(folder, "venv", "bin"))
    os.symlink(sys.executable, os.path.join(folder, "venv", "bin", "python"))


def running_with(text):
    """The pids of processes whose command line has `text` in it (pgrep -f's pattern on
    Linux, as before; on Windows the text taken as it is)."""
    return processes_matching(re.escape(text) if os.name == "nt" else text)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    own_homes(state=os.path.join(d, "state"))  # local's pid file and log
    from editbrain_gen import local as L
    from editbrain_gen import workflows as W
    from editbrain_gen.comfy import Comfy
    c = Check()
    clip, frame = os.path.join(d, "made.mp4"), os.path.join(d, "frame.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=832x480:r=24:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", clip], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", frame], check=True)

    print("== workflows and cards")
    p, used = W.fill("wan22_5b", prompt="a street", seconds=3, width=840, height=470)
    c.expect(p["6"]["inputs"]["text"] == "a street" and p["55"]["inputs"]["length"] == 73 and (p["55"]["inputs"]["width"], p["55"]["inputs"]["height"]) == (832, 480),
             f"Wan: prompt in; 3 s is 73 frames (4n + 1 at 24 fps): {p['55']['inputs']['length']}; 840x470 is {p['55']['inputs']['width']}x{p['55']['inputs']['height']}")
    c.expect(isinstance(used["seed"], int) and p["3"]["inputs"]["seed"] == used["seed"] and "start_image" not in p["55"]["inputs"], f"a seed chosen and kept ({used['seed']}); no frame, no LoadImage")
    p, _ = W.fill("wan22_5b", prompt="a street", image="frame.png", seed=5)
    c.expect(p["editbrain_image"] == {"class_type": "LoadImage", "inputs": {"image": "frame.png"}} and p["55"]["inputs"]["start_image"] == ["editbrain_image", 0], "a frame to start from goes into start_image")
    for bad, why in (({"prompt": "x", "steps": 9}, "takes"), ({"seconds": 2}, "prompt"), ({"prompt": "x", "width": 5000}, "width")):
        try:
            W.fill("wan22_5b", **bad)
            c.expect(False, f"{bad} refused")
        except ValueError as ex:
            c.expect(why in str(ex), f"{bad} refused: {ex}")
    try:
        W.fill("ltx23_i2v", prompt="x")
        c.expect(False, "LTX from a frame needs the frame")
    except ValueError as ex:
        c.expect("frame" in str(ex), f"LTX from a frame needs the frame: {ex}")
    c.expect(W.for_card(7.5, 24) == (("ltx23_t2v", "ltx23_i2v", "wan22_5b", "sdxl_still"), "NVIDIA TITAN RTX 24 GB") and W.for_card(8.9, 16) == (("wan22_5b", "sdxl_still"), None)
             and W.for_card(8.6, 12) == (("wan22_5b", "sdxl_still"), None) and W.for_card(8.6, 8) == ((), None),
             f"cards: Turing 24 GB {W.for_card(7.5, 24)}, 16 GB {W.for_card(8.9, 16)}, 12 GB {W.for_card(8.6, 12)}, 8 GB {W.for_card(8.6, 8)} (what's offered: gen_interface_check)")
    names = W.for_card(7.5, 24)[0]
    c.expect(W.with_torch(names, (2, 6)) == (["wan22_5b", "sdxl_still"], ["ltx23_t2v", "ltx23_i2v"]) and W.with_torch(names, (2, 15))[1] == [] and W.with_torch(names, None)[1] == [],
             "LTX-2.3 needs PyTorch 2.8 in the install (2.6: Wan and stills; 2.15 or not known: all)")
    api = json.load(open(os.path.join(HERE, "editbrain_gen", "workflows", "ltx23_t2v.json"), encoding="utf-8"))
    c.expect(api["267:266"]["class_type"] == "PrimitiveStringMultiline" and api["75"]["class_type"] == "SaveVideo", "the shipped LTX workflow has its prompt and save where editbrain fills them")

    print("== made by the engine, against a stand-in ComfyUI")
    fake, srv = stand_in(clip)
    comfy = Comfy(f"http://127.0.0.1:{srv.server_port}")
    c.expect(comfy.alive() is not None and Comfy("http://127.0.0.1:9").alive() is None, "alive: the stand-in answers, a port with none doesn't")
    e = Engine(a.socket)
    e.open_project(os.path.join(d, "gen-comfy.ebp"))
    making = e.preferences("gen.making").get("gen.making")
    if making:  # left by a check that stopped part way
        e.cancel_generate()
    stages = set()

    def made(r, secs=120):
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            stages.update(g.stage for g in e.status().generating if g.job == r["job"])
            j = e.generate_jobs(r["job"])[0]
            if j["state"] != "making":
                return j
            time.sleep(0.05)
        return e.generate_jobs(r["job"])[0]
    j = made(e.generate("wan22_5b", "A rain-soaked street, neon at night", seconds=2, seed=7, image=frame))
    sent = fake.prompts.get("p1", {})
    c.expect(j["state"] == "made" and sent["6"]["inputs"]["text"] == "A rain-soaked street, neon at night" and sent["3"]["inputs"]["seed"] == 7
             and sent["58"]["inputs"]["filename_prefix"] == "editbrain/wan22_5b", f"the workflow sent has the prompt, the seed and editbrain's file prefix ({j['state']}: {j['error']})")
    c.expect(len(fake.uploads) == 1 and open(frame, "rb").read() in fake.uploads[0] and sent["editbrain_image"]["inputs"]["image"] == "frame.png", "the frame was uploaded and used")
    c.expect({"starting ComfyUI", "making"} & stages and fake.stopped == [True], f"how far it is said as it goes; ComfyUI told to stop after ({sorted(stages)}, {fake.stopped})")
    c.expect(j["name"].startswith("Gen_") and "rain" not in j["name"] and "no sequence" in j["format"],
             f"no sequence: kept as made, named by a unique shot id, never the prompt ({j['name']}: {j['format']})")
    c.expect(not j["kept"] and j["clip"], f"once ingested, nothing is left outside the library (kept: {j['kept']})")
    install = os.path.join(d, "comfy-install")
    os.makedirs(os.path.join(install, "output", "editbrain"))
    os.makedirs(os.path.join(install, "input"))
    for f in ("output/editbrain/editbrain_00001_.mp4", "input/frame.png", "output/someone-elses.png"):
        open(os.path.join(install, f), "wb").write(b"x")
    L.tidy_comfy(install, [{"filename": "editbrain_00001_.mp4", "subfolder": "editbrain"}], ["frame.png"])
    left = sorted(os.path.relpath(os.path.join(p, f), install).replace(os.sep, "/") for p, _, fs in os.walk(install) for f in fs)
    c.expect(left == ["output/someone-elses.png"], f"an install's own copies of a run removed, nothing else of its ({left})")
    b = [o for o in e.objects(kinds=("editbrain.bin",)) if o["props"].get("editbrain.name") == "Generated"]
    props = e.object(j["clip"])["props"] if j["clip"] else {}
    c.expect(b and j["clip"] in b[0]["props"].get("editbrain.contents", []) and props.get("gen.prompt") == "A rain-soaked street, neon at night" and props.get("gen.seed") == 7
             and props.get("gen.workflow") == "wan22_5b" and props.get("gen.asked", {}).get("image") == frame and props.get("editbrain.name") == j["name"],
             f"a clip in Generated that says what made it ({sorted(k for k in props if k.startswith('gen.'))})")
    recipe = props.get("gen.recipe") or {}
    c.expect(recipe.get("workflow") == "wan22_5b" and recipe.get("asked", {}).get("seed") == 7 and recipe.get("api_workflow", {}).get("6", {}).get("inputs", {}).get("text", "").startswith("A rain")
             and recipe.get("licence", "").startswith("Apache"), "its recipe on the clip: what was asked, and the whole workflow sent")

    print("== in the sequence's size and rate")
    seq = e.add_sequence("Scene 12", (24000, 1001), size=(1920, 1080))
    fake.polls.clear()
    j2 = made(e.generate("wan22_5b", "A foggy forest road", seconds=2, seed=3))
    sent = fake.prompts[max(fake.prompts, key=lambda k: int(k[1:]))]
    asked = (sent["55"]["inputs"]["width"], sent["55"]["inputs"]["height"])
    c.expect(asked == (1280, 704), f"the model asked for its own pixels at the sequence's aspect ({asked})")
    c.expect(j2["format"] == "832x480 at 24 fps made, 1920x1080 at 23.976 fps delivered (retimed)", f"said: {j2['format']}")
    c.expect(j2["state"] == "made" and not j2["kept"], f"delivered and ingested, nothing left outside ({j2['error']})")
    info = (e.clips([j2["clip"]]) or [{}])[0] if j2["clip"] else {}
    row = (info.get("width"), info.get("height"), tuple(info.get("rate") or ()), info.get("length"))
    c.expect(row == (1920, 1080, (24000, 1001), 48 * 705_600_000 * 1001 // 24000), f"in the library at the sequence's size and rate, 2 s long ({row})")
    c.expect((e.object(j2["clip"])["props"].get("gen.recipe") or {}).get("for_sequence", {}).get("sequence") == seq, "its recipe says the sequence it was made for")

    print("== ComfyUI saying no")
    fake.refuse = {"37": {"class_type": "UNETLoader", "errors": [{"message": "Value not in list", "details": "unet_name: 'wan2.2_ti2v_5B_fp16.safetensors' not in []"}]}}
    j3 = made(e.generate("wan22_5b", "x"))
    c.expect(j3["state"] == "failed" and "UNETLoader" in j3["error"] and "not in" in j3["error"], f"a refused workflow says which node and why: {j3['error']}")
    fake.refuse, fake.fail = None, "Allocation on device"
    j3 = made(e.generate("wan22_5b", "x"))
    c.expect(j3["state"] == "failed" and "Allocation on device" in j3["error"] and "KSampler" in j3["error"] and not e.preferences("gen.making").get("gen.making"),
             f"a failed run says ComfyUI's words, and editing goes on: {j3['error']}")
    e.close_project()
    srv.shutdown()
    srv.server_close()

    print("== an install on this machine")
    inst = os.path.join(d, "ComfyUI")
    own_python(inst)
    with open(os.path.join(inst, "main.py"), "w", encoding="utf-8") as f:  # a stand-in that answers /system_stats on --port
        f.write("import sys, http.server\nport = int(sys.argv[sys.argv.index('--port') + 1])\n"
                "class H(http.server.BaseHTTPRequestHandler):\n    def log_message(self, *a): pass\n"
                "    def do_GET(self):\n        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(b'{}')\n"
                "http.server.HTTPServer(('127.0.0.1', port), H).serve_forever()\n")
    c.expect(L.find([inst])[:1] == [os.path.realpath(inst)], "found: main.py with its own Python")
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    started = L.start(inst, port=port, wait_s=20)
    pid = L.ours()
    c.expect(started.alive() is not None and pid, f"started, answering, its pid kept ({pid})")
    c.expect(L.stop() and started.alive(timeout=1) is None and L.ours() is None, "stopped by editbrain, which started it")
    deaf = os.path.join(d, "Deaf")  # one that never answers is stopped, not left running
    own_python(deaf)
    open(os.path.join(deaf, "main.py"), "w", encoding="utf-8").write("import time\ntime.sleep(600)\n")
    try:
        L.start(deaf, port=port, wait_s=2)
        c.expect(False, "one that never answers is refused")
    except RuntimeError as ex:
        left = running_with(os.path.join(deaf, "venv"))
        c.expect("didn't answer" in str(ex) and L.ours() is None and not left, f"one that never answers is stopped, not left running ({left or 'none left'})")
    theirs = subprocess.Popen([sys.executable, os.path.join(inst, "main.py"), "--port", str(port)], **runtime.new_group())
    try:
        time.sleep(0.5)
        again = L.start(inst, port=port)
        c.expect(again.alive() is not None and L.ours() is None and not L.stop() and theirs.poll() is None, "one already running is used, never stopped")
    finally:
        theirs.terminate()
    print("== setting up")
    from editbrain_gen import setup as SU
    real_card, real_driver = L.card, SU.driver
    try:
        L.card, SU.driver = (lambda: {"name": "TITAN RTX", "gb": 24, "compute": 7.5}), (lambda: 580)
        s1 = SU.look(inst)
        c.expect(s1["install"] == os.path.realpath(inst) and s1["fresh_gb"] == 0 and s1["first"] == "wan22_5b" and s1["models_gb"] > 18 and not s1["blockers"],
                 f"an install there is adopted; only Wan's models to get ({s1['models_gb']} GB)")
        s2 = SU.look(os.path.join(d, "new"))
        c.expect(s2["install"] is None and s2["fresh_gb"] == SU.SOFTWARE_GB and not s2["blockers"], "an empty folder: a fresh install planned")
        L.card = lambda: None
        c.expect(any("no NVIDIA card" in b for b in SU.look(inst)["blockers"]), "no card blocks it")
        L.card = lambda: {"name": "small", "gb": 6, "compute": 8.6}
        c.expect(any("under the 16 GB" in b for b in SU.look(inst)["blockers"]), "a 6 GB card blocks it")
        L.card, SU.driver = (lambda: {"name": "TITAN RTX", "gb": 24, "compute": 7.5}), (lambda: 535)
        c.expect(any("driver (535)" in b for b in SU.look(os.path.join(d, "new"))["blockers"]) and not SU.look(inst)["blockers"],
                 "an old driver blocks a fresh install, not an adopted one")
        real_free, SU.free_gb = SU.free_gb, (lambda f: 20)
        SU.driver = lambda: 580
        c.expect(any("GB needed and 20 GB free" in b for b in SU.look(inst)["blockers"]), "too little disk blocks it")
        SU.free_gb = real_free
    finally:
        L.card, SU.driver = real_card, real_driver
    data = os.urandom(3_000_000)

    class Files(BaseHTTPRequestHandler):
        cut = True  # the first answer stops part way

        def log_message(self, *a):
            pass

        def do_GET(self):
            start = int(self.headers.get("Range", "bytes=0-")[6:].split("-")[0])
            body = data[start:]
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if Files.cut:
                Files.cut = False
                self.wfile.write(body[:1_000_000])
                return
            self.wfile.write(body)

    fs = ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=fs.serve_forever, daemon=True).start()
    url, dest = f"http://127.0.0.1:{fs.server_port}/m.safetensors", os.path.join(d, "models", "vae", "m.safetensors")
    try:
        SU.fetch(url, dest, len(data))
        c.expect(False, "a cut-off download is refused")
    except Exception as ex:
        c.expect(os.path.getsize(dest + ".part") == 1_000_000, f"a cut-off download is refused, its part kept ({type(ex).__name__})")
    seen = []
    SU.fetch(url, dest, len(data), lambda got, total: seen.append((got, total)))
    c.expect(open(dest, "rb").read() == data and not os.path.exists(dest + ".part") and seen[0][0] > 1_000_000 and seen[-1] == (len(data), len(data)),
             "tried again, it picks up where it stopped and comes out whole")
    fs.shutdown()
    print("ComfyUI generation check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
