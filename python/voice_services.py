"""Dialogue's voice services, as the engine runs them (crates/engine/src/speech.rs): takes
of a line made by ElevenLabs or fal.ai (editbrain_gen/voice_engines.py), with the key the
user keeps in the system keyring. The key is read here and goes nowhere else: not to the
engine, not into a log.

    .venv/bin/python python/voice_services.py --serve

A job is a line of JSON on stdin with an "op"; it answers "stage <what>" lines, then
"result <JSON>" or "failed <why>", as the speech worker does.

    {"op": "offered"}
        -> {"engines": [{"id", "title"}]}: the services a key is kept for.
    {"op": "quote", "engine", "text", "n"}
        -> {"usd", "credits", "left", "over"}: what n takes would cost; "over" says why
        the plan's credits refuse it (the month's limit in US dollars is the engine's).
    {"op": "speak", "engine", "voice", "text", "n", "seed", "out_dir"}
        -> {"takes": [{"path", "seed", "seconds"}], "usd"}: 24 kHz WAVs in out_dir.
    {"op": "convert", "engine", "voice", "read", "out"}
        -> {"path", "seconds"}: a read turned into the voice (ElevenLabs).

The checks stand in for the services: with $EDITBRAIN_VOICE_SERVICES_AT (the address of a
stand-in that answers as they do, under /el, /fal and /fal-price) every call goes there
with $EDITBRAIN_VOICE_SERVICES_KEY, and the keyring is never read.
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import text as TX  # noqa: E402
from editbrain_gen import services as SV  # noqa: E402
from editbrain_gen import voice_engines as VE  # noqa: E402

STAND_IN = os.environ.get("EDITBRAIN_VOICE_SERVICES_AT", "").rstrip("/")
KEY = os.environ.get("EDITBRAIN_VOICE_SERVICES_KEY") if STAND_IN else None
if STAND_IN:
    el, fal = SV.VENDORS["elevenlabs"], SV.VENDORS["fal"]
    el.base, fal.base, fal.price_base, SV.POLL_S = f"{STAND_IN}/el", f"{STAND_IN}/fal", f"{STAND_IN}/fal-price", 0.05


def stage(what):
    print(f"stage {what}", flush=True)


def offered(_j):
    if STAND_IN:
        return {"engines": [{"id": k, "title": e["title"]} for k, e in VE.ENGINES.items()]}
    return {"engines": [{"id": k, "title": title} for k, title in VE.offered()]}


OPS = {
    "offered": offered,
    "quote": lambda j: VE.quote(j["engine"], j["text"], int(j.get("n") or 3), key=KEY),
    "speak": lambda j: VE.speak(j["engine"], j["voice"], j["text"], int(j.get("n") or 3), int(j.get("seed") or 1), j["out_dir"], key=KEY, on_stage=stage),
    "convert": lambda j: VE.convert(j["engine"], j["voice"], j["read"], j["out"], key=KEY),
}


def why(e):
    if isinstance(e, KeyError):
        return f"no such service, op or field: {e}"  # not text: a fault in what was asked
    return (str(e).strip().splitlines() or [type(e).__name__])[-1]


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="jobs as lines of JSON on stdin")
    ap.add_argument("--idle", type=float, default=1.0, help="taken as the other workers take it; nothing is held between jobs")
    a = ap.parse_args()
    if not a.serve:
        ap.error("--serve")
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            j = json.loads(line)
            print("result " + json.dumps(OPS[j["op"]](j)), flush=True)
        except Exception as e:  # noqa: BLE001  (said to the engine; the key is in no message)
            print(f"failed {why(e)}", flush=True)


if __name__ == "__main__":
    main()
