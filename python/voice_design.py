"""Design a voice: a new voice made from a written description, no one's recording behind
it (docs/dialogue-synth-spec.md §4: the built-in voices are made
this way, and anyone can make their own).

Runs in its own venv (Qwen3-TTS VoiceDesign, Apache 2.0, which needs another transformers
than Chatterbox's): scripts/voicedesign_setup.sh makes it. The engine (DesignVoice:
crates/engine/src/speech.rs) runs

    $EDITBRAIN_VOICEDESIGN/venv/bin/python python/voice_design.py --serve

with the speech worker's protocol: a job a line of JSON, "stage" and "progress" lines,
then "result <JSON>" or "failed <why>". The model is let go after `--idle` minutes
(2 by default: it shares the card with the voice model).

    {"op": "design", "description", "accent": "english" | "american" | "australian" | "",
     "text": what it reads (a neutral paragraph by default), "n": 3, "seed": 1, "out_dir"}
        `n` versions of the voice, each reading `text`: 15 seconds or so, the right
        length for a voice. -> {"candidates": [{"path", "seed", "seconds", "instruct"}]}
    {"op": "status"}, {"op": "unload"}
"""

import argparse
import json
import os
import select
import sys
import time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)
from editbrain import text as TX  # noqa: E402  (the standard library only)

MODELS = os.environ.get("EDITBRAIN_MODELS") or os.path.join(runtime.data_home(), "editbrain", "models")
os.environ.setdefault("HF_HOME", os.path.join(MODELS, "huggingface"))
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"  # the official weights (Apache 2.0); never a fine-tune
TEXT = ("Every morning, the light comes in low across the valley. By nine, the fog has lifted from the river, "  # not text: what the voice is made to say
        "and the first boats are already out on the water. It's quiet work, and it has been done this way for a very long time.")
ACCENTS = {  # not text: said to the model that designs the voice
    "english": "speaking with a standard southern English (British) accent",
    "american": "speaking with a General American accent",
    "australian": "speaking with a broad Australian accent",
}
LOADED = {}


def stage(what):
    print(f"stage {what}", flush=True)


def progress(p):
    print(f"progress {p:.3f}", flush=True)


def model():
    if "m" not in LOADED:
        stage(TX.tr("loading the voice designer"))
        import torch
        from qwen_tts import Qwen3TTSModel
        dev = "cuda:0" if torch.cuda.is_available() else "cpu"
        # float16: a Turing card (the 2080 Ti) has no bfloat16.
        LOADED["m"] = Qwen3TTSModel.from_pretrained(MODEL, device_map=dev, dtype=torch.float16 if dev != "cpu" else torch.float32)
    return LOADED["m"]


def unload():
    LOADED.clear()
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def instruct_of(description, accent):
    d = description.strip().rstrip(".")
    if not d:
        raise RuntimeError(TX.tr("describe the voice: who is speaking, how old, how they sound"))
    how = ACCENTS.get(accent or "")
    return f"{d}, {how}." if how else f"{d}."


def design(j):
    import numpy as np
    import soundfile as sf
    import torch
    m = model()
    instruct = instruct_of(j.get("description", ""), j.get("accent", ""))
    text = (j.get("text") or TEXT).strip()
    n = max(1, int(j.get("n", 3)))
    seed = int(j.get("seed", 1))
    os.makedirs(j["out_dir"], exist_ok=True)
    out = []
    for k in range(n):
        stage(TX.tr("making version {version} of {versions}", version=k + 1, versions=n))
        progress(k / n)
        torch.manual_seed(seed + k)
        wavs, sr = m.generate_voice_design(text=text, instruct=instruct, language="English")  # not text: the model's name for it
        pcm = np.asarray(wavs[0], np.float32)
        path = os.path.join(j["out_dir"], f"design-{seed + k}.wav")
        sf.write(path, pcm, sr)
        out.append({"path": path, "seed": seed + k, "seconds": round(len(pcm) / sr, 2), "instruct": instruct, "text": text, "model": MODEL})
    progress(1.0)
    return {"candidates": out}


def status(_j=None):
    import torch
    d = {"loaded": sorted(LOADED), "device": "cuda" if torch.cuda.is_available() else "cpu", "model": MODEL}
    if torch.cuda.is_available():
        free, total = torch.cuda.mem_get_info()
        d.update(free_gb=round(free / 2**30, 2), total_gb=round(total / 2**30, 2))
    return d


OPS = {"design": design, "status": status, "unload": lambda j: (unload(), {})[1]}


def wait_line(secs):
    """stdin's next line, "" once it closes, or None if none came within `secs`. Linux
    waits on it with select; Windows' select takes sockets only (WinError 10038), and a
    thread reading stdin there blocks every program started meanwhile (CreateProcess waits
    on the handle being read), so the pipe is looked into until a line is there."""
    if os.name != "nt":
        ready, _, _ = select.select([sys.stdin], [], [], secs)
        return sys.stdin.readline() if ready else None
    import ctypes
    import msvcrt
    from ctypes import wintypes
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    avail = wintypes.DWORD()
    end = time.time() + secs
    while True:
        if not ctypes.windll.kernel32.PeekNamedPipe(wintypes.HANDLE(handle), None, 0, None, ctypes.byref(avail), None):
            return sys.stdin.readline()  # closed (or not a pipe): read as it is
        if avail.value:
            return sys.stdin.readline()
        if time.time() >= end:
            return None
        time.sleep(0.02)


def serve(idle_minutes):
    last = time.time()
    while True:
        line = wait_line(5.0)
        if line is None:
            if LOADED and time.time() - last > idle_minutes * 60:
                unload()
            continue
        if not line:
            return
        if not line.strip():
            continue
        try:
            j = json.loads(line)
            print("result " + json.dumps(OPS[j["op"]](j)), flush=True)
        except Exception as e:  # noqa: BLE001
            w = str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__
            if isinstance(e, KeyError):
                w = f"no such op or field: {e}"  # not text: a fault in what was asked
            if "out of memory" in w.lower():
                w = TX.tr("the graphics card ran out of memory (the voice model may be loaded too): try it again")
            print(f"failed {w}", flush=True)
        finally:
            torch = sys.modules.get("torch")
            if torch is not None and torch.cuda.is_available():
                torch.cuda.empty_cache()
            last = time.time()


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--idle", type=float, default=2.0)
    ap.add_argument("--job")
    a = ap.parse_args()
    if a.serve:
        serve(a.idle)
    elif a.job:
        j = json.loads(a.job)
        print(json.dumps(OPS[j["op"]](j), indent=1))
    else:
        ap.error("--serve or --job")


if __name__ == "__main__":
    main()
