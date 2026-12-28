"""Set up ComfyUI: a machine looked at, ComfyUI installed (or one already there adopted),
the model files its card runs downloaded, and a short test shot made. Each step can be
run again: what's done is skipped, a download picks up where it stopped.

    s = look()                           # the card, the driver, the disk, an install
    for step in install(folder, on_progress): ...   # a fresh ComfyUI in folder
    download(models_dir, "wan22_5b", on_progress)
    test(folder, "wan22_5b")

Nothing here signs up for anything or spends money; it only fetches free software and
free model files, and only after the user said yes to what look() reported.
"""

from editbrain import ai_policy as AIP
from editbrain import runtime
from editbrain import text as TX
import os
import shutil
import subprocess
import sys
import urllib.request

from editbrain_gen import local as L
from editbrain_gen import workflows as W

REPO = "https://github.com/Comfy-Org/ComfyUI"
# The preference that says a shot is being made on this machine: editing waits while it is set.
MAKING = "gen.making"
TAG = "v0.43.2"  # the release editbrain was tried with; later ones are the user's to take
SOFTWARE_GB = 12  # ComfyUI, PyTorch and the rest, with room to unpack
# Newest driver first: (least driver, PyTorch's wheels for it). CUDA 13 needs 580.
TORCH = [(580, "cu130"), (570, "cu128"), (560, "cu126")]


def driver():
    """The NVIDIA driver's major version, or None."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10).stdout.split()
        return int(out[0].split(".")[0]) if out else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def torch_index(major):
    for least, wheels in TORCH:
        if major and major >= least:
            return f"https://download.pytorch.org/whl/{wheels}"
    return None


PYTHONS = ">=3.10,<3.14"  # what ComfyUI and its PyTorch wheels support


def _fits(p):
    return bool(p) and subprocess.run([p, "-c", "import sys, venv, ensurepip; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 13))"],
                                      capture_output=True).returncode == 0


def python():
    """A Python 3.10–3.13 with venv, for a fresh install's own environment: on the PATH,
    else one uv has installed (a system whose own is newer, as Arch's 3.14 is)."""
    for name in ("python3.12", "python3.13", "python3.11", "python3.10", "python3"):
        p = shutil.which(name)
        if _fits(p):
            return p
    if shutil.which("uv"):
        found = subprocess.run(["uv", "python", "find", PYTHONS], capture_output=True, text=True).stdout.strip()
        if _fits(found):
            return found
    return None


def python_or_uv():
    """python(), or with none but uv there, the Python uv will install for it."""
    return python() or (shutil.which("uv") and "uv")


def free_gb(folder):
    f = os.path.abspath(os.path.expanduser(folder))
    while not os.path.exists(f):
        f = os.path.dirname(f)
    return shutil.disk_usage(f).free / 1e9


def look(folder=None, floor=None):
    """What this machine has and what setting up would take, for the user to say yes to:
    {"card", "driver", "workflows", "tested_on", "install" (one found, or None),
    "folder", "fresh_gb", "models_gb", "free_gb", "blockers": [why it can't]}. With no
    folder, an install in the usual places is adopted, else one goes in ~/ComfyUI; with
    one, only that folder counts. `floor`: the Settings floor's value (spec.floor_of), else 16 GB."""
    card = L.card()
    major = driver()
    # What this machine may make itself (spec.py: a 16 GB floor by default, 12 if chosen,
    # and the machine's memory for the larger models).
    from editbrain_gen import spec as SP
    fits = SP.allowed(floor, card=card or {}) if card else {"ok": False, "workflows": [], "why": ""}
    names = tuple(fits["workflows"])
    tested = W.for_card(card["compute"], card["gb"])[1] if card else None
    if folder:
        folder = os.path.realpath(os.path.expanduser(folder))
        install = folder if L.find([folder])[:1] == [folder] else None
    else:
        found = L.find()
        install = found[0] if found else None
        folder = os.path.expanduser("~/ComfyUI")
    torch = L.torch_version(install) if install else None
    held = W.with_torch(names, torch)[1]
    models = os.path.join(install or folder, "models")
    # The video workflow sure to run (the table's lightest), else a still one.
    videos = [n for n in names if W.WORKFLOWS[n]["kind"] == "video"]
    first = (videos or list(names))[-1:]
    need_models = sum(m[3] for n in first for m in W.missing(models, n)) / 1e9
    fresh = 0 if install else SOFTWARE_GB
    blockers = []
    if not card:
        blockers.append(TX.tr("no NVIDIA card (or its driver isn't installed): use Comfy Cloud or a rented GPU instead"))
    elif not names:
        blockers.append(fits["why"] or TX.tr("the {card} ({gb} GB) is too small for local generation", card=card['name'], gb=card['gb']))
    if not install:
        if not torch_index(major):
            blockers.append(TX.tr("the NVIDIA driver ({major}) is older than PyTorch needs (560 or later): update it first", major=major))
        if not shutil.which("git"):
            blockers.append(TX.tr("git isn't installed (on Mint: sudo apt install git; elsewhere your system's package manager)"))
        if not python_or_uv():
            blockers.append(TX.tr("no Python 3.10 to 3.13 with venv (on Mint: sudo apt install python3-venv; elsewhere install uv, which brings one)"))
    free = free_gb(install or folder)
    if fresh + need_models + 5 > free:
        blockers.append(TX.tr("{needed} GB needed and {free} GB free", needed=f"{fresh + need_models:.0f}", free=f"{free:.0f}"))
    return {"card": card, "driver": major, "workflows": list(names), "tested_on": tested, "install": install, "folder": install or folder,
            "torch": ".".join(map(str, torch)) if torch else None, "need_newer_torch": held,
            "first": first[0] if first else None, "fresh_gb": fresh, "models_gb": round(need_models, 1), "free_gb": round(free), "blockers": blockers}


def _run(cmd, cwd, log, what, on_progress):
    if on_progress:
        on_progress(what, None)
    with open(log, "ab") as f:
        f.write(f"\n$ {' '.join(cmd)}\n".encode())
        f.flush()
        r = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode:
        raise RuntimeError(TX.tr("{what} failed (exit {code}): see {log}", what=what, code=r.returncode, log=log))


def install(folder, on_progress=None, repo=REPO, tag=TAG, index=None):
    """A fresh ComfyUI in `folder` with its own Python environment and PyTorch for this
    driver. on_progress(step, fraction or None). Steps already done are skipped."""
    folder = os.path.abspath(os.path.expanduser(folder))
    os.makedirs(L.STATE, exist_ok=True)
    log = os.path.join(L.STATE, "comfyui-setup.log")
    if not os.path.exists(os.path.join(folder, "main.py")):
        if os.path.exists(folder) and os.listdir(folder):
            raise RuntimeError(TX.tr("{folder} has other things in it: choose an empty folder", folder=folder))
        _run(["git", "clone", "--depth", "1", "--branch", tag, repo, folder], None, log, TX.tr("getting ComfyUI {tag}", tag=tag), on_progress)
    py = runtime.venv_python(os.path.join(folder, "venv"))
    if not os.path.exists(py):
        py_made = python()
        if py_made is None and shutil.which("uv"):
            _run(["uv", "python", "install", "3.12"], folder, log, TX.tr("getting a Python for it"), on_progress)
            py_made = python()
        _run([py_made, "-m", "venv", "venv"], folder, log, TX.tr("making its Python environment"), on_progress)
    done = os.path.join(folder, "venv", ".editbrain-installed")
    if not os.path.exists(done):
        index = index or torch_index(driver())
        _run([py, "-m", "pip", "install", "--upgrade", "pip"], folder, log, TX.tr("updating pip"), on_progress)
        _run([py, "-m", "pip", "install", "torch", "torchvision", "torchaudio", "--index-url", index], folder, log,
             TX.tr("installing PyTorch (about 3 GB)"), on_progress)
        _run([py, "-m", "pip", "install", "-r", "requirements.txt"], folder, log, TX.tr("installing ComfyUI's other parts"), on_progress)
        open(done, "w", encoding="utf-8").write(f"{tag} {index}\n")
    if on_progress:
        on_progress("installed", 1.0)
    return folder


def update_torch(folder, on_progress=None, index=None):
    """A newer PyTorch in an install that has one too old for some workflows. It changes
    the user's install, so only when they said so; nodes they added may need updating."""
    log = os.path.join(L.STATE, "comfyui-setup.log")
    os.makedirs(L.STATE, exist_ok=True)
    _run([L.python_of(folder), "-m", "pip", "install", "--upgrade", "torch", "torchvision", "torchaudio", "--index-url", index or torch_index(driver())],
         folder, log, TX.tr("updating PyTorch (about 3 GB)"), on_progress)


def fetch(url, path, size=None, on_progress=None, chunk=1 << 22):
    """Download url to path, picking up a .part left by an earlier try; its size checked."""
    if os.path.exists(path) and (size is None or os.path.getsize(path) == size):
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:  # the server started again from the beginning
            have = 0
        total = have + int(r.headers.get("Content-Length") or 0) if r.headers.get("Content-Length") else size
        with open(part, "ab" if have else "wb") as f:
            while True:
                b = r.read(chunk)
                if not b:
                    break
                f.write(b)
                have += len(b)
                if on_progress:
                    on_progress(have, total)
    if size is not None and os.path.getsize(part) != size:
        raise RuntimeError(TX.tr("{name} came to {got} bytes, not {size}: try again to pick up where it stopped", name=os.path.basename(path), got=os.path.getsize(part), size=size))
    os.replace(part, path)
    return path


def download(models_dir, workflow, on_progress=None):
    """The model files `workflow` needs and doesn't have. on_progress(file, done bytes,
    all bytes) over the whole set."""
    need = W.missing(models_dir, workflow)
    total = sum(m[3] for m in need)
    before = 0
    for folder, name, url, size in need:
        fetch(url, os.path.join(models_dir, folder, name), size,
              (lambda got, _t, n=name, b=before: on_progress(n, b + got, total)) if on_progress else None)
        before += size
    return [m[1] for m in need]


def test(folder, workflow, port=8188):
    """A one-second shot, small, to show it works, fetched and then removed (nothing is
    kept outside the libraries): {"bytes"}. ComfyUI is left running if it already was,
    else started and stopped again."""
    AIP.check(None, "local", TX.tr("A test shot"))
    from editbrain_gen.comfy import Comfy
    was = Comfy(f"http://127.0.0.1:{port}").alive() is not None
    comfy = L.start(folder, port=port)
    try:
        prompt, _ = W.fill(workflow, prompt="A calm lake at dawn, mist over the water, gentle ripples.", seconds=1, width=512, height=320, seed=1)  # not text
        pid = comfy.queue(prompt)
        h = comfy.wait(pid, timeout=1800)
        outs = comfy.outputs(h)
        if not outs:
            raise RuntimeError(TX.tr("ComfyUI ran the test but saved nothing"))
        import tempfile
        work = tempfile.mkdtemp(prefix="comfyui-test-")
        try:
            got = comfy.fetch(outs[0], work, "ComfyUI test.mp4")  # not text
            size = os.path.getsize(got)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            L.tidy_comfy(folder, outs)
        if not size:
            raise RuntimeError(TX.tr("ComfyUI's test shot was empty"))
        return {"bytes": size}
    finally:
        if not was:
            L.stop()


if __name__ == "__main__":  # python -m editbrain_gen.setup [folder]: what setting up would take
    import json
    print(json.dumps(look(*sys.argv[1:2]), indent=1))


def plan_size(folder, workflows, install, update_torch=False):
    """What setting up `workflows` would download, GB: the software for a fresh install,
    PyTorch if it is updated, and the model files not there yet."""
    models = os.path.join(folder, "models")
    seen, need = set(), 0
    for wf in workflows:
        for m in W.missing(models, wf):
            if (m[0], m[1]) not in seen:
                seen.add((m[0], m[1]))
                need += m[3]
    return round((0 if install else SOFTWARE_GB) + (3 if update_torch and install else 0) + need / 1e9, 1)


def run(plan, workflows, torch_update=False, on_step=None, engine=None):
    """Set up as `plan` (look()) said, for `workflows`: install ComfyUI (or keep the one
    found, its PyTorch updated only with `torch_update`), download each workflow's model
    files, and make a test shot of the first. on_step(name, fraction or None) as it goes.
    The test shot uses the card: with `engine`, editing waits meanwhile as for any make
    here (the preference "gen.making"), and ComfyUI is stopped after. Raises with what went wrong; a
    download stopped part way picks up where it stopped next time."""
    step = on_step or (lambda *_: None)
    folder = plan["folder"]
    if not plan["install"]:
        step(TX.tr("installing ComfyUI"), None)
        install(folder, lambda what, frac=None: step(TX.tr("installing ComfyUI: {what}", what=what), frac))
    elif torch_update:
        step(TX.tr("updating PyTorch"), None)
        update_torch(folder, lambda what, frac=None: step(TX.tr("updating PyTorch: {what}", what=what), frac))
    models = os.path.join(folder, "models")
    for wf in workflows:
        title = TX.tr(W.WORKFLOWS[wf]["title"])
        download(models, wf, lambda name, got, total, t=title: step(f"{t}: {name}", got / total if total else 1.0))
        step(TX.tr("{title}: ready", title=title), 1.0)
    first = next((w for w in workflows if W.WORKFLOWS[w]["kind"] == "video"), workflows[0] if workflows else None)
    if first is None:
        return {"tested": None}
    step(TX.tr("a test shot (one second, not kept)"), None)
    import time as _time
    import uuid
    if engine is not None:
        engine.set_preference(MAKING, {"id": uuid.uuid4().hex[:12], "label": "a test shot for Set up ComfyUI", "workflow": first, "by": "Set up ComfyUI", "pid": os.getpid(),
                                         "started": _time.time(), "about_s": W.estimate(first, 1), "seconds": 0, "state": "testing"})
    try:
        got = test(folder, first)
    finally:
        try:
            L.stop()
        finally:
            if engine is not None:
                engine.set_preference(MAKING, remove=True)
    step("ready", 1.0)
    return {"tested": first, "test": got}
