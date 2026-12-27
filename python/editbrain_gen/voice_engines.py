"""Dialogue synthesis's engines elsewhere (docs/dialogue-synth-spec.md §2a): the takes of a line made by a service with the user's own key, instead of
Chatterbox on this machine. Everything round them is editbrain's own (the words placed
by its aligner, heard back by its whisper, the join, loudness, room tone), so a fix
behaves the same whichever made it.

    ElevenLabs   the voice cloned from its reference (instant voice cloning), each take
                 spoken in it with its own seed (eleven_multilingual_v2), the clone
                 deleted after; a read turned into the voice by its speech-to-speech.
                 Billed in its plan's credits, a credit a character.
    fal.ai       Chatterbox there (MIT, the same model as on this machine, on fal's
                 cards: for a machine without a big one), its reference sent as a data
                 URI, through fal's queue. Billed in dollars, against the monthly limit.

F5-TTS (on fal too) is left out: its base weights are trained on CC-BY-NC data, and the
spec says check first (§5.3). A model is a row of ENGINES once tried with a key.

An engine elsewhere is sent the voice's reference sound (and the line): the speaker's
voice leaves the machine. The engine sends only a voice its speaker agreed to
(FixLine refuses the rest), holds each call to the production's AI policy, and keeps the
month's spending; this module only talks to the services, run by the engine as
python/voice_services.py.

Keys are the generators' (editbrain_gen/services.py): the keyring, Settings ▸ Generative
AI. A check points a vendor's `base` at its own stand-in and gives `key` straight."""

import base64
import io
import json
import os
import time
import urllib.error
import urllib.request
import uuid
import wave

from editbrain import text as TX
from editbrain_gen import services as SV

RATE = 24000  # what each engine is asked for (pcm or WAV), as Chatterbox makes
ENGINES = {
    "elevenlabs": {"vendor": "elevenlabs", "title": "ElevenLabs", "model": "eleven_multilingual_v2", "sts": "eleven_multilingual_sts_v2",
                   "billing": "credits"},
    "fal_chatterbox": {"vendor": "fal", "title": "Chatterbox on fal.ai", "endpoint": "fal-ai/chatterbox/text-to-speech", "billing": "usd"},  # not text
}


def vendor(engine_id):
    return SV.VENDORS[ENGINES[engine_id]["vendor"]]


def offered():
    """The engines elsewhere a key is kept for: [(id, title)]."""
    out = []
    for k, e in ENGINES.items():
        try:
            if SV.VENDORS[e["vendor"]].key():
                out.append((k, e["title"]))
        except Exception:  # noqa: BLE001
            pass
    return out


def write_wav(path, pcm16, rate=RATE):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm16)


def wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def multipart(fields, files):
    """A multipart/form-data body: (body bytes, content type)."""
    b = uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for k, (name, data, ctype) in files.items():
        out.write(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{name}\"\r\nContent-Type: {ctype}\r\n\r\n".encode())
        out.write(data)
        out.write(b"\r\n")
    out.write(f"--{b}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={b}"  # not text


def raw(v, method, url, key, body=None, ctype="application/json", timeout=180):
    """A request whose answer is bytes (sound), a vendor's refusal raised with its words."""
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    heads = {**v.headers(key), "Content-Type": ctype, "Accept": "*/*"}
    req = urllib.request.Request(url, data=data, method=method, headers=heads)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise SV.Refused(v.why(e.code, e.read().decode(errors="replace"))) from None


def quote(engine_id, text, n, key=None):
    """What `n` takes of `text` would cost: {"usd" or None, "credits" or None, "left"
    (credits left on the plan, or None), "over": why the plan's credits refuse it, or ""}.
    Whether a price in US dollars passes the month's limit is the engine's to say."""
    e = ENGINES[engine_id]
    v = vendor(engine_id)
    key = key or v.key()
    if not key:
        raise SV.Refused(TX.tr("no {service} key kept: Settings ▸ Generative AI", service=v.title))
    if e["billing"] == "credits":
        credits = len(text) * n
        left = None
        try:
            sub = v.call("GET", f"{v.base}/v1/user/subscription", key)
            left = int(sub.get("character_limit", 0)) - int(sub.get("character_count", 0))
        except Exception:  # noqa: BLE001  (said as not known)
            pass
        over = TX.tr("it needs about {credits} credits and the plan has {left} left", credits=credits, left=left) if left is not None and credits > left else ""
        return {"usd": None, "credits": credits, "left": left, "over": over}
    usd = None
    try:
        r = v.call("GET", f"{v.price_base}/v1/models/pricing?endpoint_id={e['endpoint']}", key)
        p = next(iter(r.get("prices") or []), None)
        if p and p.get("unit_price") is not None:
            unit = str(p.get("unit", "")).lower()
            per = float(p["unit_price"])
            usd = round(per * n * (len(text) / 1000 if unit.startswith(("1000 char", "kchar", "thousand")) else 1), 4)
    except Exception:  # noqa: BLE001
        pass
    return {"usd": usd, "credits": None, "left": None, "over": ""}


def _eleven_clone(v, key, ref, name):
    with open(ref, "rb") as f:
        data = f.read()
    body, ctype = multipart({"name": name, "description": "editbrain dialogue (deleted after use)", "remove_background_noise": "false"},  # not text
                            {"files": (os.path.basename(ref), data, "audio/wav" if ref.lower().endswith(".wav") else "application/octet-stream")})
    got = json.loads(raw(v, "POST", f"{v.base}/v1/voices/add", key, body, ctype).decode() or "{}")
    vid = got.get("voice_id")
    if not vid:
        raise SV.Refused(TX.tr("{service} didn't make the voice", service=v.title))
    return vid


def _eleven_forget(v, key, vid):
    try:
        raw(v, "DELETE", f"{v.base}/v1/voices/{vid}", key)
    except Exception:  # noqa: BLE001  (left on the account: said nowhere, harmless)
        pass


def speak(engine_id, ref, text, n, seed, out_dir, key=None, on_stage=None):
    """`n` takes of `text` in the voice of `ref` (its reference sound) made elsewhere,
    written as 24 kHz WAVs in `out_dir`: {"takes": [{"path", "seed", "seconds"}], "usd":
    what they cost in US dollars (0 where the service bills in credits)}. The engine
    asks the price first (quote) and refuses one that would pass the month's limit."""
    e = ENGINES[engine_id]
    v = vendor(engine_id)
    key = key or v.key()
    if not key:
        raise SV.Refused(TX.tr("no {service} key kept: Settings ▸ Generative AI", service=v.title))
    say = on_stage or (lambda _x: None)
    os.makedirs(out_dir, exist_ok=True)
    out = []
    if engine_id == "elevenlabs":
        say(TX.tr("sending the voice to {service}", service=v.title))
        vid = _eleven_clone(v, key, ref, f"editbrain {uuid.uuid4().hex[:6]}")
        try:
            for k in range(n):
                say(f"{v.title}: take {k + 1} of {n}")
                pcm = raw(v, "POST", f"{v.base}/v1/text-to-speech/{vid}?output_format=pcm_{RATE}", key,
                          {"text": text, "model_id": e["model"], "seed": int(seed + k), "voice_settings": {"stability": 0.5, "similarity_boost": 0.8}})
                path = os.path.join(out_dir, f"take-{seed + k}.wav")
                write_wav(path, pcm)
                out.append({"path": path, "seed": seed + k, "seconds": round(wav_seconds(path), 3)})
        finally:
            _eleven_forget(v, key, vid)
        return {"takes": out, "usd": 0.0}
    # fal: Chatterbox through the queue, its reference as a data URI.
    q = quote(engine_id, text, n, key=key)
    with open(ref, "rb") as f:
        uri = "data:audio/wav;base64," + base64.b64encode(f.read()).decode()
    cost = 0.0
    for k in range(n):
        say(f"{v.title}: take {k + 1} of {n}")
        job = v.submit({"endpoint": e["endpoint"]}, {"text": text, "audio_url": uri, "seed": int(seed + k), "exaggeration": 0.5, "cfg": 0.5, "temperature": 0.8}, key)
        t0 = time.time()
        while True:
            st, ans = v.state(job, key)
            if st in ("done", "failed", "refused", "cancelled"):
                break
            if time.time() - t0 > 600:
                raise SV.Refused(TX.tr("{service} was still making it after 10 minutes", service=v.title))
            time.sleep(SV.POLL_S)
        if st != "done":
            raise SV.Refused(TX.tr("{service}: the take {state}", service=v.title, state=st))
        res = v.result(job, ans, key)
        url = ((res.get("audio") or {}).get("url")) or ((res.get("audio_url") or {}).get("url") if isinstance(res.get("audio_url"), dict) else res.get("audio_url"))
        if not url:
            raise SV.Refused(TX.tr("{service} gave no sound back", service=v.title))
        tmp = SV.fetch(url, out_dir, f"take-{seed + k}-got")
        path = os.path.join(out_dir, f"take-{seed + k}.wav")
        import subprocess
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", path], check=True)
        out.append({"path": path, "seed": seed + k, "seconds": round(wav_seconds(path), 3)})
        if q["usd"] is not None:
            cost += q["usd"] / n
    return {"takes": out, "usd": round(cost, 4)}


def convert(engine_id, ref, read, out, key=None):
    """A read turned into the voice of `ref` elsewhere (ElevenLabs' speech to speech):
    the 24 kHz WAV written at `out`."""
    if engine_id != "elevenlabs":
        raise SV.Refused(TX.tr("{service} doesn't turn a read into a voice: use This machine for that", service=ENGINES[engine_id]["title"]))
    e = ENGINES[engine_id]
    v = vendor(engine_id)
    key = key or v.key()
    if not key:
        raise SV.Refused(TX.tr("no {service} key kept: Settings ▸ Generative AI", service=v.title))
    vid = _eleven_clone(v, key, ref, f"editbrain {uuid.uuid4().hex[:6]}")
    try:
        with open(read, "rb") as f:
            data = f.read()
        body, ctype = multipart({"model_id": e["sts"]}, {"audio": (os.path.basename(read), data, "application/octet-stream")})
        pcm = raw(v, "POST", f"{v.base}/v1/speech-to-speech/{vid}?output_format=pcm_{RATE}", key, body, ctype)
    finally:
        _eleven_forget(v, key, vid)
    write_wav(out, pcm)
    return {"path": out, "seconds": round(wav_seconds(out), 3)}
