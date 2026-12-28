"""ComfyUI on this machine: finding an install, the card it has, and starting and stopping
it for editbrain. One editbrain started is stopped when editbrain is done with it; one
already running (the user's own) is used as it is and never stopped."""

import glob
import os
import shutil
import subprocess
import time

from editbrain import runtime
from editbrain import text as TX
from editbrain_gen.comfy import Comfy

STATE = os.path.join(runtime.state_home(), "editbrain")
PIDFILE = os.path.join(STATE, "comfyui.pid")
LOG = os.path.join(STATE, "comfyui.log")
PLACES = ("~/ComfyUI", "~/comfy/ComfyUI", "~/comfy")


def python_of(folder):
    """An install's own Python, or None."""
    for v in ("venv", ".venv"):
        p = runtime.venv_python(os.path.join(folder, v))
        if os.path.exists(p):
            return p
    return None


def find(also=()):
    """ComfyUI installs on this machine (a folder with main.py and its own Python): the
    ones given first, then the usual places."""
    seen, found = set(), []
    for f in (*also, *PLACES):
        f = os.path.realpath(os.path.expanduser(f)) if f else ""
        if f and f not in seen and os.path.exists(os.path.join(f, "main.py")) and python_of(f):
            seen.add(f)
            found.append(f)
    return found


def torch_version(folder):
    """The PyTorch an install has, (major, minor), or None if it hasn't one. Read from
    its environment's own folder where it has one (no process started: Settings asks
    each time it opens); only an install without one is asked by running its Python."""
    py = python_of(folder)
    env = os.path.dirname(os.path.dirname(py)) if py else ""
    if env and os.path.exists(os.path.join(env, "pyvenv.cfg")):
        for d in glob.glob(os.path.join(env, "lib", "python*", "site-packages", "torch-*.dist-info")) + glob.glob(os.path.join(env, "Lib", "site-packages", "torch-*.dist-info")):
            try:
                return tuple(int(x) for x in os.path.basename(d)[len("torch-"):-len(".dist-info")].split("+")[0].split(".")[:2])
            except ValueError:
                continue
        return None
    try:
        out = subprocess.run([python_of(folder), "-c", "import importlib.metadata as m; print(m.version('torch'))"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return tuple(int(x) for x in out.split("+")[0].split(".")[:2])
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        return None


_card: list[dict] = []


def card():
    """The NVIDIA card: {"name", "gb", "compute"} (compute capability, 7.5 for Turing), or
    None without one (or without its driver). A card found is remembered while this
    process runs: asking takes 30 ms, and hundreds while the driver is busy."""
    if _card:
        return dict(_card[0])
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,compute_cap", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
    except (OSError, subprocess.TimeoutExpired):
        return None
    if not out:
        return None
    name, mib, cc = [x.strip() for x in out[0].split(",")]
    _card.append({"name": name, "gb": round(int(mib) / 1024), "compute": float(cc)})
    return dict(_card[0])


def flags(c):
    """How ComfyUI is started for a card: an older one keeps more of a model in RAM."""
    return ["--lowvram"] if c and c["compute"] < 8.0 else []


def ours():
    """The pid of a ComfyUI editbrain started that is still running, or None."""
    try:
        pid = int(open(PIDFILE, encoding="utf-8").read().split()[0])
        return pid if runtime.alive(pid) else None
    except (OSError, ValueError, IndexError):
        return None


def start(folder, port=8188, wait_s=180):
    """Start the install at `folder` on 127.0.0.1:port (only this machine can reach it),
    unless one answers there already; a Comfy. Its output goes to LOG."""
    c = Comfy(f"http://127.0.0.1:{port}")
    if c.alive() is not None:
        return c
    py = python_of(folder)
    if not py:
        raise RuntimeError(TX.tr("{folder} has no Python of its own (venv): not a ComfyUI install editbrain can start", folder=folder))
    os.makedirs(STATE, exist_ok=True)
    log = open(LOG, "ab")
    p = subprocess.Popen([py, "main.py", "--listen", "127.0.0.1", "--port", str(port), *flags(card())], cwd=folder,
                         stdout=log, stderr=subprocess.STDOUT, **runtime.new_group())
    with open(PIDFILE, "w", encoding="utf-8") as f:
        f.write(f"{p.pid} {port} {folder}\n")
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait_s:
        if p.poll() is not None:
            raise RuntimeError(TX.tr("ComfyUI stopped as it started (exit {code}): see {log}", code=p.returncode, log=LOG))
        if c.alive(timeout=1) is not None:
            return c
        time.sleep(0.5)
    stop()  # not left running unanswering
    raise RuntimeError(TX.tr("ComfyUI didn't answer in {seconds} s: see {log}", seconds=wait_s, log=LOG))


def stop():
    """Stop a ComfyUI editbrain started (never one of the user's own); whether one was."""
    pid = ours()
    if not pid:
        return False
    runtime.end_group(pid)
    for _ in range(40):
        if not runtime.alive(pid):
            break
        time.sleep(0.25)
    else:
        runtime.end_group(pid, force=True)
    try:
        os.remove(PIDFILE)
    except OSError:
        pass
    return True


def tidy_comfy(install, outs, uploaded=()):
    """Remove what a ComfyUI on this machine kept of a run once editbrain has it: its
    saved outputs and the pictures sent to it. Only inside that install's own output and
    input folders. A ComfyUI elsewhere (the cloud, a rented GPU) keeps its own copies."""
    if not install:
        return
    for base, names in (("output", [os.path.join(o.get("subfolder", ""), o["filename"]) for o in outs]), ("input", list(uploaded))):
        root = os.path.realpath(os.path.join(install, base))
        for n in names:
            f = os.path.realpath(os.path.join(root, n))
            if f.startswith(root + os.sep) and os.path.isfile(f):
                os.remove(f)
