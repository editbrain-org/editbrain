"""One make on this machine, as far as ComfyUI goes: ComfyUI started, the workflow filled
and run, its file fetched into a working folder, ComfyUI's own copies removed and ComfyUI
stopped again (the card's memory back). The engine's worker (python/gen_worker.py) runs
it; conforming the file to the sequence, bringing it into the library and holding the
editing meanwhile are the engine's (crates/engine/src/generate_glue.rs)."""

import os
import urllib.request

from editbrain import text as TX
from editbrain_gen import local as L
from editbrain_gen import spec as SP
from editbrain_gen import workflows as W
from editbrain_gen.comfy import Comfy

# A stand-in ComfyUI for the checks ($EDITBRAIN_GEN_COMFY_AT, its address): the machine
# then counts as one with a 24 GB card and 64 GB of memory, nothing is started or
# stopped here, and the stand-in is told where ComfyUI would have been stopped.
STAND_IN = os.environ.get("EDITBRAIN_GEN_COMFY_AT", "").rstrip("/")
STOOD_CARD = {"name": "the checks' card", "gb": 24, "compute": 7.5}  # not text


def allowed(floor=None):
    """spec.allowed for this machine (or the stand-in's)."""
    if STAND_IN:
        return SP.allowed(floor, STOOD_CARD, 64)
    return SP.allowed(floor)


def install_of():
    """The ComfyUI folder on this machine, or None."""
    if STAND_IN:
        return None
    return (L.find() or [None])[0]


def make(workflow, folder, file_name, floor=None, size=None, rate=None, on_stage=None, stop=None, **given):
    """Run `workflow` (a WORKFLOWS name) with `given` (prompt, seconds, seed, width,
    height; image: a path on this machine, uploaded first) for a sequence of `size` at
    `rate` (asked of the model as near as it makes; a width, height or fps given are
    asked for instead), and fetch what it saves into `folder` as `file_name` with the
    file's own extension. Refused unless the machine may make it (spec.allowed) and has
    ComfyUI. on_stage(what) as it goes; stop() true cancels it. Gives {"path", "used"
    (the inputs as used), "prompt_id", "api_workflow", "server", "title", "licence",
    "kind"}."""
    say = on_stage or (lambda _what: None)
    if workflow not in W.WORKFLOWS:
        raise RuntimeError(TX.tr("no workflow {workflow}", workflow=workflow))
    fits = allowed(floor)
    if workflow not in fits["workflows"]:
        raise RuntimeError(fits["why"] or TX.tr("this machine doesn't make {workflow} itself", workflow=workflow))
    install = install_of()
    if not install and not STAND_IN:
        raise RuntimeError(TX.tr("no ComfyUI on this machine: set it up first (AI ▸ Set up ComfyUI)"))
    w = W.WORKFLOWS[workflow]
    say(TX.tr("starting ComfyUI"))
    try:
        comfy = Comfy(STAND_IN) if STAND_IN else L.start(install)
        if stop and stop():
            raise RuntimeError("canceled")
        image = given.pop("image", None)
        if image:
            given["image"] = comfy.upload_image(image)
        if rate:
            ask = W.plan(workflow, size if size and all(size) else w["native"], rate)
            for k, v in ask.items():
                if v is not None and k in w["takes"] and given.get(k) is None:
                    given[k] = v
        prompt, used = W.fill(workflow, **given)
        pid = comfy.queue(prompt)
        history = comfy.wait(pid, lambda st, _secs: say(TX.tr("making") if st != "done" else TX.tr("bringing it in")), stop=stop)
        outs = [o for o in comfy.outputs(history) if o["node"] == w["output"]] or comfy.outputs(history)
        if not outs:
            raise RuntimeError(TX.tr("ComfyUI ran it but saved nothing"))
        path = comfy.fetch(outs[0], folder, file_name + (os.path.splitext(outs[0]["filename"])[1] or ".mp4"))
        L.tidy_comfy(install, comfy.outputs(history), [given["image"]] if image else [])
        return {"path": path, "used": {**used, **({"image": image} if image else {})}, "prompt_id": pid, "api_workflow": prompt, "server": comfy.url,
                "title": w["title"], "licence": w.get("licence", ""), "kind": w["kind"]}
    finally:
        if STAND_IN:
            try:
                urllib.request.urlopen(urllib.request.Request(f"{STAND_IN}/stopped", data=b"{}", method="POST"), timeout=5).read()
            except OSError:
                pass
        else:
            L.stop()  # the card's memory back before editing goes on
