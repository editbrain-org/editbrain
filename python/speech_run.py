"""For the checks and the tutorial maker: the speech worker (python/speech.py) and the
voice designer (python/voice_design.py) run directly, as the engine runs them
(crates/engine/src/speech.rs), so a check can try the worker's own jobs and hear what the
engine made, and scripts/make_tutorial.py can speak its narration with no project open.

    from speech_run import Speech
    with Speech() as s:
        heard = s.call("hear", audio=path)["text"]

The worker's venv: $EDITBRAIN_SPEECH, else the data folder's editbrain/speech (runtime.data_home; the
designer's: $EDITBRAIN_VOICEDESIGN, else .../voicedesign).
"""

import json
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
import sys  # noqa: E402
sys.path[:0] = [os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402

STOCK = os.path.join(HERE, "voices")


class SpeechError(RuntimeError):
    pass


def folder(designer=False):
    env, name = ("EDITBRAIN_VOICEDESIGN", "voicedesign") if designer else ("EDITBRAIN_SPEECH", "speech")
    return os.environ.get(env) or os.path.join(runtime.data_home(), "editbrain", name)


def ready(designer=False):
    """(True, "") when the worker (or the designer) is set up, else (False, why)."""
    where = folder(designer)
    if not os.path.exists(runtime.venv_python(os.path.join(where, "venv"))):
        return False, f"{'Design a voice' if designer else 'dialogue synthesis'} isn't set up: no venv in {where}"  # not text: for the checks
    return True, ""


NUMBERS = {w: str(n) for n, w in enumerate("zero one two three four five six seven eight nine ten".split())}


def plain(word):
    """A word as heard words are compared: lower case, no punctuation, a small number
    word as its digit (whisper writes "7" for "seven")."""
    w = re.sub(r"[^a-z0-9']", "", word.lower())
    return NUMBERS.get(w, w)


def stock():
    """The built-in voices (python/voices/voices.json), each accent's file a full path."""
    with open(os.path.join(STOCK, "voices.json"), encoding="utf-8") as f:
        doc = json.load(f)
    for v in doc["voices"]:
        v["accents"] = {a: os.path.join(STOCK, p) for a, p in v["accents"].items()}
    return doc


def stock_voice(voice_id, accent="english"):
    """A built-in voice's reference file."""
    a = next(v for v in stock()["voices"] if v["id"] == voice_id)["accents"]
    return a.get(accent) or a.get("own") or next(iter(a.values()))


class Speech:
    def __init__(self, designer=False):
        self.designer = designer
        self.proc = None

    def call(self, op, on_stage=None, **fields):
        """Job `op` with `fields` (see python/speech.py); its result. SpeechError with the
        worker's reason if it fails."""
        if self.proc is None or self.proc.poll() is not None:
            script = os.path.join(HERE, "voice_design.py" if self.designer else "speech.py")
            self.proc = subprocess.Popen([runtime.venv_python(os.path.join(folder(self.designer), "venv")), script, "--serve"],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.proc.stdin.write(json.dumps({"op": op, **fields}) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                self.proc = None
                raise SpeechError("the speech worker stopped")  # not text: for the checks
            line = line.rstrip("\n")
            if line.startswith("result "):
                return json.loads(line[7:])
            if line.startswith("failed "):
                raise SpeechError(line[7:])
            if line.startswith("stage ") and on_stage:
                on_stage(line[6:])

    def close(self):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(timeout=10)
            except Exception:  # noqa: BLE001
                p.kill()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
