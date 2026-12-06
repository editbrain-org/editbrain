"""The stock narrators (docs/dialogue-synth-spec.md §10.3): voices made wholly by machine,
no real person's behind them, designed from a written description by Qwen3-TTS
VoiceDesign (Apache 2.0) and kept as references Chatterbox speaks in. Run once, by hand,
in the voice-design venv (the data folder's editbrain/voicedesign, `uv pip install qwen-tts
torch==2.10.0 torchaudio==2.10.0 soundfile`); the WAVs it writes are what ships, not the
model.

    .../voicedesign/venv/bin/python scripts/make_stock_voices.py OUT_DIR [--only f1,m2] [--seed N]

Writes OUT_DIR/<narrator>-<accent>.wav (24 kHz mono) and OUT_DIR/voices.json, each
voice's description, seed and text, for docs/licenses/dialogue-synth.md.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python", "editbrain_api"))
from editbrain import runtime  # noqa: E402

MODELS = os.path.join(runtime.data_home(), "editbrain", "models")
os.environ.setdefault("HF_HOME", os.path.join(MODELS, "huggingface"))

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"
TEXT = ("Every morning, the light comes in low across the valley. By nine, the fog has lifted from the river, "
        "and the first boats are already out on the water. It's quiet work, and it has been done this way for a very long time.")
NARRATORS = {
    "f1": "A woman in her thirties with a warm, mid-low voice, calm and measured, like a documentary narrator",
    "f2": "A woman in her twenties with a bright, clear, friendly voice, a little quick",
    "f3": "A woman in her fifties with a rich, low, authoritative voice, unhurried",
    "m1": "A man in his thirties with a warm baritone voice, relaxed and steady",
    "m2": "A man in his twenties with a light, clear tenor voice, energetic",
    "m3": "A man in his sixties with a deep, slightly gravelly bass voice, slow and thoughtful",
}
# Voices with a style of their own, each reading a line that suits
# it, as Chatterbox carries some of a reference's delivery over: (description, text,
# accents: None for the style's own).
STYLES = {
    "newsreel": ("A man in his forties narrating a 1950s newsreel, with a crisp Mid-Atlantic accent, brisk, emphatic and a little theatrical, "
                 "projecting confidently as if to a cinema audience",
                 "Here at the great dam on the Colorado, ten thousand men are building a wonder of the modern age! Steel and concrete rise "
                 "higher every day, and soon the mighty river itself will bow to the will of progress.", None),
    "girl": ("A ten-year-old girl with a clear, lively, natural voice, reading a story aloud",
             "Once upon a time there was a fox who lived at the edge of the woods. Every night she climbed the hill to look at the "
             "lights of the town, and wondered what it would be like to live there.", "accents"),
    "boy": ("A ten-year-old boy with a clear, cheerful, natural voice, reading a story aloud",
            "Once upon a time there was a fox who lived at the edge of the woods. Every night she climbed the hill to look at the "
            "lights of the town, and wondered what it would be like to live there.", "accents"),
    "trailer": ("A man with a very deep, booming, resonant bass voice, a classic action movie trailer narrator, slow, dramatic and intense, "
                "with a General American accent",
                "In a world where the rules no longer apply, one man stands between the city and the darkness. This summer, there is "
                "nowhere left to run.", None),
}
ACCENTS = {
    "english": "speaking with a standard southern English (British) accent",
    "american": "speaking with a General American accent",
    "australian": "speaking with a broad Australian accent",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--only", default="")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    import numpy as np
    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    os.makedirs(a.out, exist_ok=True)
    m = Qwen3TTSModel.from_pretrained(MODEL, device_map="cuda:0", dtype=torch.float16)  # Turing: no bf16
    done = {}
    path_json = os.path.join(a.out, "voices.json")
    if os.path.exists(path_json):
        done = json.load(open(path_json))
    only = set(filter(None, a.only.split(",")))
    jobs = [(n, f"{who}, {how}.", TEXT, acc) for n, who in NARRATORS.items() for acc, how in ACCENTS.items()]
    for n, (who, text, accents) in STYLES.items():
        if accents:
            jobs += [(n, f"{who}, {how}.", text, acc) for acc, how in ACCENTS.items()]
        else:
            jobs.append((n, who + ".", text, "own"))
    for n, instruct, text, acc in jobs:
        if only and n not in only:
            continue
        if True:
            torch.manual_seed(a.seed)
            wavs, sr = m.generate_voice_design(text=text, instruct=instruct, language="English")
            pcm = np.asarray(wavs[0], np.float32)
            name = n if acc == "own" else f"{n}-{acc}"
            sf.write(os.path.join(a.out, name + ".wav"), pcm, sr)
            done[name] = {"narrator": n, "accent": acc, "instruct": instruct, "seed": a.seed, "text": text, "model": MODEL,
                          "seconds": round(len(pcm) / sr, 2), "rate": sr}
            print(name, done[name]["seconds"], flush=True)
            json.dump(done, open(path_json, "w"), indent=1)


if __name__ == "__main__":
    sys.exit(main())
