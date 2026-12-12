"""Dialogue synthesis's licenses (docs/licenses/dialogue-synth.md): every package in the
speech worker's venv under a license allowed there, and every model the worker loads
listed there.

    .venv/bin/python python/speech_licences_check.py

Each venv (the speech worker's, scripts/speech_setup.sh; the voice designer's,
scripts/voicedesign_setup.sh) is checked when it is there; the models always.
"""

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
import speech_run as SP  # noqa: E402

DOC = os.path.join(HERE, "..", "docs", "licenses", "dialogue-synth.md")
ALLOWED = re.compile(r"\b(MIT|BSD|Apache|ISC|PSF|Python Software Foundation|MPL|Mozilla Public|LGPL|CNRI|Unlicense|Zlib|HPND)", re.I)
EXCEPTIONS = {"pykakasi"}  # in the doc's exceptions table
NVIDIA = {"cuda-bindings"}  # NVIDIA's CUDA Python bindings, which torch requires: the doc's nvidia-* row
REFUSED = re.compile(r"non-?commercial|\bNC\b|CC-BY-NC|research only|no commercial", re.I)

DUMP = """
import importlib.metadata as m, json
out = []
for d in m.distributions():
    md = d.metadata
    cls = [c.split('::')[-1].strip() for c in (md.get_all('Classifier') or []) if c.startswith('License ::')]
    out.append({'name': md['Name'].lower(), 'version': d.version, 'licence': (md.get('License-Expression') or md.get('License') or '')[:200], 'classifiers': cls})
print(json.dumps(out))
"""


def main():
    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    doc = open(DOC, encoding="utf-8").read()
    worker = open(os.path.join(HERE, "speech.py"), encoding="utf-8").read()
    expect("ResembleAI/chatterbox" in doc, "the voice model is listed")
    hear = re.search(r'HEAR_MODEL = "([^"]+)"', worker).group(1)
    expect(hear in doc, f"the model that hears a take back ({hear}) is listed")
    expect("wav2vec2-base-960h" in doc and "MMS_FA" not in re.sub(r"Not used.*", "", doc), "the aligner is listed, and MMS_FA isn't used")

    expect("Qwen3-TTS-12Hz-1.7B-VoiceDesign" in doc and re.search(r'MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"', open(os.path.join(HERE, "voice_design.py"), encoding="utf-8").read()),
           "the voice designer's model is listed, the official weights")
    for designer, name in ((False, "speech worker"), (True, "voice designer")):
        ok, why = SP.ready(designer=designer)
        if not ok:
            print(f"  (no {name} venv: {why}; its packages not checked)")
            continue
        py = runtime.venv_python(os.path.join(SP.folder(designer), "venv"))
        pkgs = json.loads(subprocess.run([py, "-c", DUMP], capture_output=True, text=True, check=True).stdout)
        bad = []
        for p in pkgs:
            text = " ".join([p["licence"]] + p["classifiers"])
            if p["name"].startswith("nvidia-") or p["name"] in NVIDIA or p["name"] in EXCEPTIONS:
                continue
            if REFUSED.search(text) or not ALLOWED.search(text):
                bad.append(f"{p['name']} {p['version']} ({text.strip()[:60] or 'no license given'})")
        expect(not bad, f"the {name}: every package's license allowed ({len(pkgs)} packages{': ' + '; '.join(bad) if bad else ''})")
        for x in EXCEPTIONS:
            if any(p["name"] == x for p in pkgs):
                expect(x in doc, f"{x}, an exception, is said why in the doc")
    for f in failures:
        print(f"FAIL: {f}")
    print(f"Speech licenses check: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
