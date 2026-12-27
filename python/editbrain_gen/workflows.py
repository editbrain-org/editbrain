"""The ComfyUI workflows editbrain ships: each an API-format workflow (workflows/*.json,
converted from ComfyUI's own templates, MIT, by scripts/comfy/to_api.py), how editbrain's
inputs go into it, the file it saves, and the model files it needs with where to get
them (for Set up ComfyUI). Which one a machine uses depends on its card: CARDS.

    prompt, used = fill("wan22_5b", prompt="a rain-soaked street at night", seconds=5)
"""

import copy
import json
import os
import random

from editbrain import text as TX

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workflows")
HF = "https://huggingface.co"

# Model files: (folder under models/, file, URL, bytes).
LTX23 = [
    ("checkpoints", "ltx-2.3-22b-dev-fp8.safetensors", f"{HF}/Lightricks/LTX-2.3-fp8/resolve/main/ltx-2.3-22b-dev-fp8.safetensors", 29_100_000_000),
    ("text_encoders", "gemma_3_12B_it_fp4_mixed.safetensors", f"{HF}/Comfy-Org/ltx-2/resolve/main/split_files/text_encoders/gemma_3_12B_it_fp4_mixed.safetensors", 9_400_000_000),
    ("latent_upscale_models", "ltx-2.3-spatial-upscaler-x2-1.1.safetensors", f"{HF}/Lightricks/LTX-2.3/resolve/main/ltx-2.3-spatial-upscaler-x2-1.1.safetensors", 1_000_000_000),
    ("loras", "ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors",
     f"{HF}/Comfy-Org/ltx-2.3/resolve/main/split_files/loras/ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors", 2_741_024_390),
    ("loras", "gemma-3-12b-it-abliterated_lora_rank64_bf16.safetensors",
     f"{HF}/Comfy-Org/ltx-2/resolve/main/split_files/loras/gemma-3-12b-it-abliterated_lora_rank64_bf16.safetensors", 628_203_616),
]
WAN22_5B = [
    ("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors", f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", 9_999_658_848),
    ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", 6_735_906_897),
    ("vae", "wan2.2_vae.safetensors", f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors", 1_409_400_960),
]

SDXL = [
    ("checkpoints", "sd_xl_base_1.0.safetensors", f"{HF}/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors", 6_938_078_334),
]


def _seconds_in_frames(seconds, fps, step):
    """A length in frames a model takes: step * n + 1."""
    return max(1, round(seconds * fps / step)) * step + 1


def _ltx(prefix, image_node=None, enhance_node="", bypass_node=""):
    def put(p, g):
        n = {"prompt": f"{prefix}:266", "width": f"{prefix}:257", "height": f"{prefix}:258", "seconds": f"{prefix}:225", "fps": f"{prefix}:260"}
        if prefix == "320":
            n = {"prompt": "320:319", "width": "320:312", "height": "320:299", "seconds": "320:301", "fps": "320:300"}
        for k, node in n.items():
            if g.get(k) is not None:
                p[node]["inputs"]["value"] = g[k]
        p[f"{prefix}:{'237' if prefix == '267' else '277'}"]["inputs"]["noise_seed"] = g["seed"]
        p[enhance_node]["inputs"]["value"] = bool(g.get("enhance"))
        if image_node:
            p[image_node]["inputs"]["image"] = g["image"]
    return put


def _wan(p, g):
    fps = 24  # the 5B model's own
    if g.get("prompt") is not None:
        p["6"]["inputs"]["text"] = g["prompt"]
    for k in ("width", "height"):
        if g.get(k) is not None:
            p["55"]["inputs"][k] = g[k]
    if g.get("seconds") is not None:
        p["55"]["inputs"]["length"] = _seconds_in_frames(g["seconds"], fps, 4)
    p["57"]["inputs"]["fps"] = fps
    p["3"]["inputs"]["seed"] = g["seed"]
    if g.get("image"):
        p["editbrain_image"] = {"class_type": "LoadImage", "inputs": {"image": g["image"]}}
        p["55"]["inputs"]["start_image"] = ["editbrain_image", 0]


def _sdxl(p, g):
    p["6"]["inputs"]["text"] = g["prompt"]
    for k in ("width", "height"):
        if g.get(k) is not None:
            p["5"]["inputs"][k] = g[k]
    p["3"]["inputs"]["seed"] = g["seed"]


# name -> what it is. "takes": what can be asked; "output": the saving node; "step": the
# pixels a size is rounded to.
WORKFLOWS = {
    "sdxl_still": {
        "title": TX.tr_later("SDXL: a still from words"),
        "kind": "still", "file": "sdxl_still.json", "takes": ("prompt", "width", "height", "seed"),
        "put": _sdxl, "output": "9", "step": 64, "native": (1344, 768), "models": SDXL,
        "licence": "CreativeML Open RAIL++-M: https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0",  # not text
    },
    "wan22_5b": {
        "title": TX.tr_later("Wan 2.2 5B: a shot from words or a frame"),
        "kind": "video", "file": "wan22_5b.json", "takes": ("prompt", "seconds", "width", "height", "seed", "image"),
        "put": _wan, "output": "58", "step": 32, "fps": 24, "native": (1280, 704), "models": WAN22_5B,
        "licence": "Apache 2.0: https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B",  # not text
    },
    "ltx23_t2v": {
        "title": TX.tr_later("LTX-2.3: a shot with sound, from words"),
        "kind": "video", "file": "ltx23_t2v.json", "takes": ("prompt", "seconds", "width", "height", "fps", "seed", "enhance"),
        "put": _ltx("267", enhance_node="267:330"), "output": "75", "step": 64, "native": (1280, 720), "models": LTX23, "torch": (2, 8),
        "licence": "LTX-2 Community License: https://huggingface.co/Lightricks/LTX-2.3",  # not text
    },
    "ltx23_i2v": {
        "title": TX.tr_later("LTX-2.3: a shot with sound, from a frame"),
        "kind": "video", "file": "ltx23_i2v.json", "takes": ("prompt", "seconds", "width", "height", "fps", "seed", "enhance", "image"),
        "put": _ltx("320", image_node="269", enhance_node="320:328"), "output": "75", "step": 64, "native": (1280, 720), "models": LTX23, "needs": "image", "torch": (2, 8),
        "licence": "LTX-2 Community License: https://huggingface.co/Lightricks/LTX-2.3",  # not text
    },
}

# Which workflows a card runs, best first: (least compute capability, least GB, names,
# tested on). A workflow's "torch" is the least PyTorch the install needs for it: LTX-2.3
# fits 24 GB only with ComfyUI's DynamicVRAM, which needs PyTorch 2.8 (on a TITAN RTX it
# ran out of memory with 2.6 and made 2 s in 158 s with 2.15).
# What a machine may actually make is spec.allowed's (the card's floor, 16 GB unless
# Settings says 12, and the machine's memory); this table is the card alone.
CARDS = [
    (7.5, 24, ("ltx23_t2v", "ltx23_i2v", "wan22_5b", "sdxl_still"), "NVIDIA TITAN RTX 24 GB"),  # not text
    (7.5, 12, ("wan22_5b", "sdxl_still"), None),
]

LIMITS = {"seconds": (1, 20), "width": (256, 1920), "height": (256, 1088), "fps": (8, 50)}


def for_card(compute, gb):
    """The workflows a card runs and whether that's been tried on such a card:
    (names, tested on or None); ((), None) for none (use the cloud)."""
    for least, mem, names, tested in CARDS:
        if compute >= least and gb >= mem:
            return names, tested
    return (), None


def with_torch(names, version):
    """Of `names`, (those the install's PyTorch runs, those needing a newer one);
    version: (major, minor), or None if not known (then all run)."""
    ok = [n for n in names if not version or version >= WORKFLOWS[n].get("torch", (0, 0))]
    return ok, [n for n in names if n not in ok]


def load(name):
    with open(os.path.join(HERE, WORKFLOWS[name]["file"]), encoding="utf-8") as f:
        return json.load(f)


def plan(name, size, rate):
    """What to ask a workflow for, to deliver `size` (w, h) at `rate` (num, den): the
    model's own number of pixels (its native size, or the target's if smaller) at the
    target's aspect, rounded to its step; and the frame rate nearest the target it makes
    (its own fixed one, else the target's to the whole frame). {"width", "height", "fps"
    (None for a still)}; delivering converts the rest."""
    w = WORKFLOWS[name]
    nw, nh = w["native"]
    tw, th = size
    pixels = min(nw * nh, tw * th)
    aspect = tw / th
    width = (pixels * aspect) ** 0.5
    lo_w, hi_w = LIMITS["width"]
    lo_h, hi_h = LIMITS["height"]
    step = w["step"]
    width = max(lo_w, min(hi_w, int(round(width / step)) * step))
    height = max(lo_h, min(hi_h, int(round(width / aspect / step)) * step))
    out = {"width": width, "height": height, "fps": None}
    if w["kind"] == "video":
        if "fps" in w["takes"]:
            lo, hi = LIMITS["fps"]
            out["fps"] = max(lo, min(hi, round(rate[0] / rate[1])))
        else:
            out["fps"] = w["fps"]
    return out


def fill(name, **given):
    """The API-format workflow with the given inputs in, and the inputs as used (a seed
    not given is chosen, so the recipe kept says which; sizes rounded to the model's
    step). `image` is an uploaded image's name (Comfy.upload_image)."""
    w = WORKFLOWS[name]
    given = {k: v for k, v in given.items() if v is not None}
    unknown = set(given) - set(w["takes"])
    if unknown:
        raise ValueError(TX.tr("{title} takes {takes}, not {given}", title=TX.tr(w['title']), takes=", ".join(w['takes']), given=", ".join(sorted(unknown))))
    if w.get("needs") and not given.get(w["needs"]):
        raise ValueError(TX.tr("{title} needs a frame to start from", title=TX.tr(w['title'])))
    if not given.get("prompt"):
        raise ValueError(TX.tr("say what to make: a prompt"))
    for k, (lo, hi) in LIMITS.items():
        if k in given and not lo <= given[k] <= hi:
            raise ValueError(TX.tr("{name} is from {lo} to {hi}, not {given}", name=k, lo=lo, hi=hi, given=given[k]))
    for k in ("width", "height"):
        if k in given:
            given[k] = max(w["step"] * 4, int(round(given[k] / w["step"])) * w["step"])
    given.setdefault("seed", random.randrange(1, 2**48))
    p = copy.deepcopy(load(name))
    w["put"](p, given)
    p[w["output"]]["inputs"]["filename_prefix"] = f"editbrain/{name}"  # told apart from other runs'
    return p, given


def missing(models_dir, name):
    """The model files a workflow needs that aren't in models_dir: [(folder, file, url, bytes)]."""
    return [m for m in WORKFLOWS[name]["models"] if not os.path.exists(os.path.join(models_dir, m[0], m[1]))]


# Seconds a second of video takes, and a still, from tests on a TITAN RTX
# (Wan 2.2: 2 s in 111 s; LTX-2.3: 2 s in 158 s; SDXL: 27 s), with ComfyUI's start and the
# models' loading on top: what "about N min" says before and while it runs.
TAKES = {"wan22_5b": 56, "ltx23_t2v": 80, "ltx23_i2v": 80, "sdxl_still": 30}
START_S = 45


def estimate(workflow, seconds=None):
    """About how long a make takes here, seconds."""
    per = TAKES.get(workflow, 60)
    return START_S + (per if WORKFLOWS.get(workflow, {}).get("kind") != "video" else per * (seconds or 4))
