"""Dialogue's engines elsewhere against a stand-in that answers as ElevenLabs and fal.ai
do, speaking with piper: nothing goes to a real service and no key of the user's is used.
The engine's own calls go to the stand-in too: the suite starts the engine with
$EDITBRAIN_VOICE_SERVICES_AT naming the address the stand-in listens on here
(python/voice_services.py then sends every call there with the checks' key and never
reads the keyring).

    .venv/bin/python python/voice_engines_check.py --dir /tmp/voice_engines

The services' side (editbrain_gen/voice_engines.py, keys given straight to the calls):
- ElevenLabs: its key test asks the subscription (free); a quote is the line's characters
  times the takes, with the credits left; two takes made: the voice cloned from the
  reference sent (its bytes arrive), each take asked for with its own seed and the key
  as xi-api-key, written as 24 kHz WAVs, and the clone deleted after.
- fal.ai: Chatterbox there through the queue, the reference sent as a data URI and the
  key as "Key ..."; its price per request said, and given back as what it cost; one that
  would pass the month's limit refused before anything is sent.
- A read turned into the voice there (speech to speech): a WAV back.
- A wrong key: refused, in the service's words ("isn't accepted").
The engine's side (a line in a sequence, as dialogue_check makes it):
- voices() lists both services; quote_voice asks ElevenLabs' price in credits.
- fix_line with made_by="elevenlabs", the actor agreed: two takes made there (the voice
  cloned, the clone deleted), heard back here (every word said), their words placed and
  each joined into the line, each saying which engine made it; without the actor's
  agreement it is refused and nothing is sent.
- fix_line with made_by="fal_chatterbox": a take through fal's queue, its price added to
  the month's spending (the preference "gen.spent").
- A read turned into the voice there is the job's one take.
Without the speech venv, or with the engine not started by the suite, the engine's side
is left out and said so.
"""

import argparse
import base64
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
import speech_run as SP  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from editbrain_gen import services as SV  # noqa: E402
from editbrain_gen import voice_engines as VE  # noqa: E402

KEY = "check-key-0123456789abcdef"
# The checks' tools (piper and its voice): $EDITBRAIN_TOOLS, else tools/ in the test media,
# set once the engine is known (the test-media location it has, as speech_media.sh finds it).
TOOLS = os.environ.get("EDITBRAIN_TOOLS") or (os.path.join(os.environ["EDITBRAIN_TEST_MEDIA"], "tools") if os.environ.get("EDITBRAIN_TEST_MEDIA") else None)
SEEN = {"clones": [], "deleted": [], "tts": [], "fal": [], "sts": 0}


def piper_pcm(text, rate=24000):
    """`text` spoken by piper, as 16-bit mono PCM at `rate`. Without piper's noise: with
    it every reading differs, and one in a few is heard a word short."""
    # To a file of its own: piper's "-f -" writes a temporary file it holds open while it
    # opens it again, which Windows refuses (PermissionError).
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "voice.wav")
        subprocess.run([runtime.venv_program(os.path.join(TOOLS, "venv"), "piper"), "--noise-scale", "0", "--noise-w-scale", "0", "-m", os.path.join(TOOLS, "en_US-lessac-medium.onnx"), "-f", out],
                       input=text.encode(), capture_output=True, check=True)
        with open(out, "rb") as f:
            wav = f.read()
    return subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"], input=wav, capture_output=True, check=True).stdout


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def base(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def keyed(self):
        if self.path.startswith("/el/"):
            return self.headers.get("xi-api-key") == KEY
        return self.headers.get("Authorization") == f"Key {KEY}"

    def refuse(self):
        # The request read first, as a service reads it: closed with it unread, Windows
        # resets the connection and the client never sees the 401.
        self.body()
        return self.send(401, {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}})

    def do_GET(self):
        if not self.path.startswith("/file") and not self.keyed():
            return self.refuse()
        if self.path == "/el/v1/user/subscription":
            return self.send(200, {"tier": "creator", "character_count": 100, "character_limit": 10000})
        if self.path.startswith("/fal-price/v1/models/pricing"):
            return self.send(200, {"prices": [{"endpoint_id": "fal-ai/chatterbox/text-to-speech", "unit_price": 0.02, "unit": "request"}]})
        if self.path.startswith("/fal/requests/") and self.path.endswith("/status"):
            return self.send(200, {"status": "COMPLETED"})
        if self.path.startswith("/fal/requests/") and self.path.endswith("/result"):
            rid = self.path.split("/")[3]
            return self.send(200, {"audio": {"url": f"{self.base()}/file/{rid}.wav"}})
        if self.path.startswith("/file/"):
            rid = self.path.split("/")[2][:-4]
            text = next(t for r, t in SEEN["fal"] if r == rid)
            import io
            out = io.BytesIO()
            with wave.open(out, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(piper_pcm(text))
            return self.send(200, out.getvalue(), "audio/wav")
        return self.send(404, {"detail": "no such"})

    def do_POST(self):
        if not self.keyed():
            return self.refuse()
        data = self.body()
        if self.path == "/el/v1/voices/add":
            SEEN["clones"].append(len(data))
            return self.send(200, {"voice_id": f"v{len(SEEN['clones'])}", "requires_verification": False})
        if self.path.startswith("/el/v1/text-to-speech/"):
            j = json.loads(data)
            SEEN["tts"].append((self.path.split("/")[4].split("?")[0], j.get("seed"), j.get("model_id")))
            return self.send(200, piper_pcm(j["text"]), "audio/pcm")
        if self.path.startswith("/el/v1/speech-to-speech/"):
            SEEN["sts"] += 1
            return self.send(200, piper_pcm("A read of my own, in the voice."), "audio/pcm")
        if self.path == "/fal/fal-ai/chatterbox/text-to-speech":
            j = json.loads(data)
            rid = f"r{len(SEEN['fal']) + 1}"
            ok = j.get("audio_url", "").startswith("data:audio/wav;base64,") and len(base64.b64decode(j["audio_url"].split(",", 1)[1])) > 10000
            SEEN["fal"].append((rid, j["text"] if ok else "no reference came"))
            return self.send(200, {"request_id": rid, "status": "IN_QUEUE", "status_url": f"{self.base()}/fal/requests/{rid}/status",
                                   "response_url": f"{self.base()}/fal/requests/{rid}/result", "cancel_url": f"{self.base()}/fal/requests/{rid}/cancel"})
        return self.send(404, {"detail": "no such"})

    def do_DELETE(self):
        if not self.keyed():
            return self.refuse()
        if self.path.startswith("/el/v1/voices/"):
            SEEN["deleted"].append(self.path.rsplit("/", 1)[1])
            return self.send(200, {"status": "ok"})
        return self.send(404, {})


def by_engine(e, folder, line, expect):
    """The engine's side: a line of a sequence said anew by each service."""
    from dialogue_check import FL, NEW, scene
    st = e.status()
    output_was = CM.output_was(st)  # scene() sets the output folder: put back after
    os.makedirs(os.path.join(folder, "scene"), exist_ok=True)
    with SP.Speech() as s:
        seq, words, take = scene(e, s, os.path.join(folder, "scene"), "voice_engines.ebp")
    try:
        trees = next(w for w in words if w["text"].startswith("trees"))
        at = round((trees["start"] + trees["end"]) / 2 * FL)
        vs = e.voices()
        expect(sorted(x["id"] for x in vs["engines"]) == ["elevenlabs", "fal_chatterbox"] and all(x["why_not"] == "" for x in vs["engines"]), f"voices lists both services ({vs['engines']})")
        q = e.quote_voice("elevenlabs", NEW, 2)
        expect(q["credits"] == len(NEW) * 2 and q["left"] == 9900 and not q["over"], f"quote_voice: ElevenLabs' price in credits ({q})")
        clones, sent = len(SEEN["clones"]), len(SEEN["tts"])
        try:
            e.fix_line(seq, at, NEW, made_by="elevenlabs")
            expect(False, "without the actor's agreement, refused")
        except EngineError as ex:
            expect("isn't sent anywhere" in str(ex) and len(SEEN["clones"]) == clones, f"without the actor's agreement refused, nothing sent ({ex})")
        got = e.wait_dialogue(e.fix_line(seq, at, NEW, voice={"kind": "take", "consent": True}, made_by="elevenlabs", takes=2, seed=5), timeout=600)
        expect(len(got["takes"]) == 2 and all(t["match"] >= 0.9 and t["engine"] == "elevenlabs" and os.path.isfile(t["path"]) for t in got["takes"]),
               f"two takes made there, heard back here whole, each joined into the line ({[(t['seed'], t['match'], t['engine']) for t in got['takes']]})")
        expect(len(SEEN["clones"]) == clones + 1 and [x[1] for x in SEEN["tts"][sent:]] == [5, 6] and len(SEEN["deleted"]) == len(SEEN["clones"]),
               f"the voice cloned from the take, each take its own seed, the clone deleted ({SEEN['tts'][sent:]})")
        month = time.strftime("%Y-%m")
        before = float((e.preferences("gen.spent").get("gen.spent") or {}).get(month, 0))
        got = e.wait_dialogue(e.fix_line(seq, at, NEW, voice={"kind": "take", "consent": True}, made_by="fal_chatterbox", takes=1, seed=9), timeout=600)
        after = float((e.preferences("gen.spent").get("gen.spent") or {}).get(month, 0))
        expect(len(got["takes"]) == 1 and got["takes"][0]["engine"] == "fal_chatterbox" and SEEN["fal"][-1][1] == NEW, f"a take through fal's queue ({got['takes'][0]['match']})")
        expect(abs(after - before - 0.02) < 1e-6, f"its price added to the month's spending (${after - before:.2f})")
        # The month's limit is the engine's: a take that would pass it is not sent.
        limit_was, spent_was = (e.preferences(k).get(k) for k in ("gen.spend_limit_usd", "gen.spent"))
        sent = len(SEEN["fal"])
        try:
            e.set_preference("gen.spend_limit_usd", 20)
            e.set_preference("gen.spent", {month: 19.99})
            q = e.quote_voice("fal_chatterbox", NEW, 1)
            expect("$20 limit" in q["over"] and abs(q["usd"] - 0.02) < 1e-6, f"quote_voice: one that would pass the month's limit says so ({q})")
            j = e.fix_line(seq, at, NEW, voice={"kind": "take", "consent": True}, made_by="fal_chatterbox", takes=1, seed=11)
            t0 = time.time()
            while time.time() - t0 < 120 and e.dialogue_jobs(j)[0]["state"] in ("queued", "running"):
                time.sleep(0.2)
            row = e.dialogue_jobs(j)[0]
            expect(row["state"] == "failed" and "$20 limit" in row["error"] and len(SEEN["fal"]) == sent, f"and the take is refused, nothing sent ({row['state']}: {row['error']})")
        finally:
            for k, was in (("gen.spend_limit_usd", limit_was), ("gen.spent", spent_was)):
                e.set_preference(k, was) if was is not None else e.set_preference(k, remove=True)
        sts = SEEN["sts"]
        got = e.wait_dialogue(e.fix_line(seq, at, NEW, voice={"kind": "take", "consent": True}, made_by="elevenlabs", read=take), timeout=600)
        expect(len(got["takes"]) == 1 and got["takes"][0].get("read") == "take.wav" and SEEN["sts"] == sts + 1 and got["voice"].get("read") == "take.wav",
               f"a read turned into the voice there is the job's one take ({got['takes'][0].get('heard', '')[:40]!r})")
    finally:
        e.set_output(folder=output_was[0], takeover=output_was[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    # Where the suite's engine sends its voice services' calls, if it was told to.
    at = os.environ.get("EDITBRAIN_VOICE_SERVICES_AT", "")
    port = int(at.rsplit(":", 1)[1]) if at.startswith("http://127.0.0.1:") and os.environ.get("EDITBRAIN_VOICE_SERVICES_KEY") == KEY else 0
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host = f"http://127.0.0.1:{srv.server_port}"
    el, fal = SV.VENDORS["elevenlabs"], SV.VENDORS["fal"]
    real = (el.base, fal.base, fal.price_base, SV.POLL_S)
    el.base, fal.base, fal.price_base, SV.POLL_S = f"{host}/el", f"{host}/fal", f"{host}/fal-price", 0.05
    e = Engine(a.socket)
    global TOOLS
    TOOLS = TOOLS or test_media("tools", a.socket)
    saved = e.preferences("gen.spent").get("gen.spent")
    try:
        ref = os.path.join(a.dir, "voice.wav")
        VE.write_wav(ref, piper_pcm("The valley road reopened this morning after the storm, and the first cars came through just after seven."))
        line = "Crews worked through the night to clear the fallen branches."

        print("== ElevenLabs")
        expect(el.test(KEY) == "" and "isn't accepted" in el.test("wrong-key-0123456789"), "its key tested at no cost (a wrong one refused)")
        q = VE.quote("elevenlabs", line, 2, key=KEY)
        expect(q["credits"] == len(line) * 2 and q["left"] == 9900 and not q["over"], f"quoted in credits, with what's left ({q})")
        got = VE.speak("elevenlabs", ref, line, 2, 5, os.path.join(a.dir, "el"), key=KEY)["takes"]
        rates = []
        for g in got:
            with wave.open(g["path"]) as w:
                rates.append(w.getframerate())
        expect(len(got) == 2 and rates == [24000, 24000] and all(g["seconds"] > 1 for g in got), f"two takes, 24 kHz WAVs ({[g['seconds'] for g in got]})")
        expect(SEEN["clones"] and SEEN["clones"][-1] > 10000 and [s for _, s, _ in SEEN["tts"]] == [5, 6] and SEEN["tts"][0][2] == "eleven_multilingual_v2",
               f"the voice cloned from its reference, each take its own seed ({SEEN['tts']})")
        expect(SEEN["deleted"] == ["v1"], f"the clone deleted after ({SEEN['deleted']})")

        print("== fal.ai")
        got = VE.speak("fal_chatterbox", ref, line, 1, 9, os.path.join(a.dir, "fal"), key=KEY)
        expect(len(got["takes"]) == 1 and got["takes"][0]["seconds"] > 1 and SEEN["fal"] and SEEN["fal"][-1][1] == line,
               f"a take through fal's queue, the reference sent as a data URI ({SEEN['fal'][-1:]})")
        expect(abs(got["usd"] - 0.02) < 1e-6, f"what it cost said (${got['usd']:.2f})")

        print("== a read, and a wrong key")
        conv = VE.convert("elevenlabs", ref, ref, os.path.join(a.dir, "read.wav"), key=KEY)
        expect(os.path.isfile(conv["path"]) and SEEN["sts"] == 1, "a read turned into the voice there")
        try:
            VE.speak("elevenlabs", ref, line, 1, 1, os.path.join(a.dir, "bad"), key="wrong-key-0123456789")
            expect(False, "a wrong key refused")
        except SV.Refused as ex:
            expect("isn't accepted" in str(ex), f"a wrong key refused, in the service's words ({ex})")

        print("== by the engine")
        if not port:
            print("  (the engine was not started by the suite with the stand-in's address: its side not checked)")
        elif not SP.ready()[0]:
            print(f"  (no speech venv: {SP.ready()[1]}; the engine's side not checked)")
        else:
            by_engine(e, a.dir, line, expect)
    finally:
        el.base, fal.base, fal.price_base, SV.POLL_S = real
        e.set_preference("gen.spent", saved) if saved is not None else e.set_preference("gen.spent", remove=True)
        srv.shutdown()
    for f in failures:
        print(f"FAIL: {f}")
    print(f"Voice engines check: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
