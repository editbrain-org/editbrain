"""Generation's worker, as the engine runs it (crates/engine/src/generate_glue.rs): what
the models are, what a service would be asked and what it says that costs, and one make:
by a service with the key the user keeps in the system keyring (editbrain_gen/services.py),
or by ComfyUI on this machine (editbrain_gen/here.py). The key is read here and goes
nowhere else: not to the engine, not into a log. Nothing of the project, the AI policy
or the month's spending is here: those are the engine's.

    .venv/bin/python python/gen_worker.py --serve

A job is a line of JSON on stdin with an "op"; it answers "stage <what>" lines, then
"result <JSON>" or "failed <why>", as the speech worker does. A line "stop" while a make
runs asks it to stop (a service's request is canceled if it has not started).

    {"op": "models"}
        Higgsfield's model list read again from its documentation: {"workflows": how many}.
    {"op": "facts", "floor"}
        -> {"models": {name: {...}}, "local": {...}, "vendors": [...], "sounds": [...]}:
        every model there is and what the engine needs to know of it, what this machine
        may make itself, and the vendors with whether a key is kept.
    {"op": "ask", "model", "size", "rate", "seconds", "prompt", "sound"}
        -> what a make would ask for: a service's request fields, or this machine's
        {"width", "height", "fps"}.
    {"op": "quote", "model", "size", "seconds", "prompt", "sound"}
        -> {"usd", "body", "worded"}: the vendor's price, asked now.
    {"op": "make", "model", "prompt", "seconds", "seed", "size", "rate", "sound", "image",
     "video", "mask", "width", "height", "floor", "folder", "file_name"}
        -> a service's: {"path", "request_id", "asked", "server", "endpoint", "vendor",
        "title", "kind", "seconds"}, or {"lost": why} when the service could not be
        reached for so long that the shot may have been made and charged all the same;
        this machine's: {"path", "used", "prompt_id", "api_workflow", "server", "title",
        "licence", "kind"}.

The checks stand in for the services: with $EDITBRAIN_GEN_SERVICES_AT (the address of a
stand-in that answers as they do, under /hf, /fal, /fal-price and /fal-rest) every call
goes there with $EDITBRAIN_GEN_SERVICES_KEY, a key counts as kept for Higgsfield and
fal.ai, and the keyring is never read. $EDITBRAIN_GEN_COMFY_AT stands in for ComfyUI
(editbrain_gen/here.py).
"""

import argparse
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import text as TX  # noqa: E402
from editbrain_gen import here as GH  # noqa: E402
from editbrain_gen import services as SV  # noqa: E402
from editbrain_gen import workflows as W  # noqa: E402

STAND_IN = os.environ.get("EDITBRAIN_GEN_SERVICES_AT", "").rstrip("/")
KEY = os.environ.get("EDITBRAIN_GEN_SERVICES_KEY") if STAND_IN else None
if STAND_IN:
    hf, fal = SV.VENDORS["higgsfield"], SV.VENDORS["fal"]
    hf.base, fal.base, fal.price_base, fal.rest, SV.POLL_S = f"{STAND_IN}/hf", f"{STAND_IN}/fal", f"{STAND_IN}/fal-price", f"{STAND_IN}/fal-rest", 0.05

STOP = threading.Event()
INSIDE = "fal_wan_vace_inside"  # the model that repaints inside a mask


def stage(what):
    print(f"stage {what}", flush=True)


def keyed(v):
    """Whether a key is kept for a vendor."""
    if STAND_IN:
        return v.name in ("higgsfield", "fal")
    return bool(v.key())


def installed(fits):
    """What is known of this machine's ComfyUI install, for whoever asks what it can make:
    {"torch" (its PyTorch's version, or None), "runs" (the workflows that PyTorch runs),
    "need_newer_torch" (those it doesn't), "tested_on" (a card such as this one it was
    tried on, or None), "running" (ComfyUI answers now), "missing": {workflow: [the model
    files not there yet, "folder/file (GB)"]}}."""
    card = fits.get("card") or {}
    out = {"torch": None, "runs": list(fits["workflows"]), "need_newer_torch": [], "running": False, "missing": {},
           "tested_on": W.for_card(card["compute"], card["gb"])[1] if card.get("compute") is not None and not STAND_IN else None}
    if not fits["install"]:
        return out
    from editbrain_gen import local as L
    from editbrain_gen.comfy import Comfy
    torch = L.torch_version(fits["install"])
    out["torch"] = ".".join(map(str, torch)) if torch else None
    out["runs"], out["need_newer_torch"] = W.with_torch(fits["workflows"], torch)
    out["running"] = Comfy("http://127.0.0.1:8188").alive() is not None
    models = os.path.join(fits["install"], "models")
    out["missing"] = {n: [f"{m[0]}/{m[1]} ({m[3] / 1e9:.1f} GB)" for m in W.missing(models, n)] for n in out["runs"]}
    return out


def facts(j):
    models = {}
    for n, w in W.WORKFLOWS.items():
        models[n] = {"service": False, "title": w["title"], "kind": w["kind"], "takes": list(w["takes"]), "needs_frame": w.get("needs") == "image",
                     "takes_frame": "image" in w["takes"], "needs_prompt": True, "about_s": [W.START_S, W.TAKES.get(n, 60)]}
    for n, m in SV.MODELS.items():
        v = SV.VENDORS[m["vendor"]]
        models[n] = {"service": True, "title": SV.title_of(n), "kind": m["kind"], "vendor": v.name, "vendor_title": v.title, "seconds": list(m["seconds"]),
                     "sound": bool(m.get("sound_field")), "from_frame": bool(m.get("image_field") or m.get("image_list_field")), "video": bool(m.get("video_field")),
                     "video_s": list(m["video_s"]) if m.get("video_s") else None, "task": m.get("task"), "needs_prompt": m.get("needs_prompt", True),
                     "inside": bool(m.get("mask_field")), "frames16": bool(m.get("frames16")), "model_title": m["title"]}
    fits = GH.allowed(j.get("floor"))
    fits["install"] = GH.install_of() if fits["ok"] else None
    fits["ready"] = bool(fits["install"] or GH.STAND_IN)
    fits.update(installed(fits))
    vendors = [{"name": v.name, "title": v.title, "key_kept": keyed(v)} for v in SV.VENDORS.values()]
    return {"models": models, "local": fits, "vendors": vendors, "sounds": [[k, TX.tr(t)] for k, t in SV.SOUNDS], "video_most_s": SV.VIDEO_MOST_S,
            "inside": {"model": INSIDE, "title": SV.title_of(INSIDE), "fps": SV.VACE_FPS, "frames": list(SV.VACE_FRAMES)}}


def size_of(j):
    s = j.get("size")
    return tuple(s) if s and all(s) else None


def ask(j):
    name = j["model"]
    if name in SV.MODELS:
        return {"body": SV.ask(name, size_of(j), j.get("seconds"), j.get("prompt") or "", sound=j.get("sound") or "no_music")}
    if name not in W.WORKFLOWS:
        raise RuntimeError(TX.tr("no model {name}", name=name))
    w = W.WORKFLOWS[name]
    rate = j.get("rate")
    return {"asks": W.plan(name, size_of(j) or w["native"], tuple(rate)) if rate else None}


def quote(j):
    return SV.quote(j["model"], size_of(j), j.get("seconds"), j.get("prompt") or "", key=KEY, sound=j.get("sound") or "no_music")


def make(j):
    name = j["model"]
    if name in SV.MODELS:
        try:
            return SV.make(name, j.get("prompt") or "", j["folder"], j["file_name"], seconds=j.get("seconds"), seed=j.get("seed"), size=size_of(j), on_stage=stage,
                           stop=STOP.is_set, key=KEY, sound=j.get("sound") or "no_music", image=j.get("image"), video=j.get("video"), mask=j.get("mask"))
        except SV.Lost as e:
            return {"lost": str(e)}
    given = {k: j.get(k) for k in ("prompt", "seconds", "seed", "width", "height", "image") if j.get(k) is not None}
    return GH.make(name, j["folder"], j["file_name"], floor=j.get("floor"), size=size_of(j), rate=tuple(j["rate"]) if j.get("rate") else None, on_stage=stage,
                   stop=STOP.is_set, **given)


def models(_j):
    """Higgsfield's models read again from its documentation into editbrain's data folder:
    how many workflows. A worker started after this knows them."""
    from editbrain_gen import catalog_higgsfield as CH
    if STAND_IN:  # the services stood in for (a check): nothing is read from the network, the list is as it was
        return {"workflows": len(CH.load()["workflows"])}
    return {"workflows": CH.refresh(say=lambda t: None)}


OPS = {"facts": facts, "ask": ask, "quote": quote, "make": make, "models": models}


def why(e):
    if isinstance(e, KeyError):
        return f"no such model, op or field: {e}"  # not text: a fault in what was asked
    return " ".join(str(e).split()) or type(e).__name__



class Inbox:
    """The lines the engine writes, in order: jobs to run one at a time, and "stop". A stop
    is for the last job given: one still waiting for its turn (the engine writes "stop" as
    soon as it is asked, which can be before the job is taken) is stopped before it starts;
    else the one running. A stop that comes after its job ended stops no later one."""

    def __init__(self):
        self.jobs = []  # (line, stopped), and None once stdin has ended
        self.more = threading.Condition()

    def given(self, line):
        """A line read (None: stdin ended)."""
        with self.more:
            if line is None:
                self.jobs.append(None)
            elif line.strip() == "stop":
                if self.jobs and self.jobs[-1] is not None:
                    self.jobs[-1] = (self.jobs[-1][0], True)
                else:
                    STOP.set()
                return
            elif line.strip():
                self.jobs.append((line.strip(), False))
            else:
                return
            self.more.notify()

    def take(self):
        """The next job's line, waited for (None: no more): STOP set if it was stopped
        before its turn, cleared if not."""
        with self.more:
            while not self.jobs:
                self.more.wait()
            taken = self.jobs.pop(0)
            if taken is None:
                return None
            line, stopped = taken
            if stopped:
                STOP.set()
            else:
                STOP.clear()
            return line


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="jobs as lines of JSON on stdin")
    ap.add_argument("--idle", type=float, default=1.0, help="taken as the other workers take it; nothing is held between jobs")
    a = ap.parse_args()
    if not a.serve:
        ap.error("--serve")
    inbox = Inbox()

    def read():
        # Read on a thread of its own, so "stop" is heard while a make runs.
        for line in sys.stdin:
            inbox.given(line)
        inbox.given(None)
    threading.Thread(target=read, daemon=True).start()
    while True:
        line = inbox.take()
        if line is None:
            return
        try:
            j = json.loads(line)
            print("result " + json.dumps(OPS[j["op"]](j)), flush=True)
        except Exception as e:  # noqa: BLE001  (said to the engine; the key is in no message)
            print(f"failed {why(e)}", flush=True)


if __name__ == "__main__":
    main()
