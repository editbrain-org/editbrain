"""Dialogue synthesis, offline: a voice taken from a stretch of a recorded take, and new
words spoken in it (docs/dialogue-synth-spec.md).

Runs in its own venv (Chatterbox, which pins its own torch and numpy), not the project's
nor the transcriber's:

    $EDITBRAIN_SPEECH/venv/bin/python python/speech.py --serve

is how the engine runs it (crates/engine/src/speech.rs): one process, the model loaded on the first
job and kept until it has been idle `--idle` minutes (10), then let go to free the card.
Each job is a line of JSON on stdin with an "op"; it answers with "stage <what>" and
"progress <0 to 1>" lines, then "result <JSON>" or "failed <why>".

    {"op": "voice", "media", "start", "end", "out"}
        A voice: that stretch of the media's sound as 24 kHz mono WAV at `out`, checked
        for what makes a poor voice (too short, clipped, too quiet). -> {"path",
        "seconds", "peak_db", "rms_db", "warnings": [...]}; under 3 s it fails.
    {"op": "generate", "voice", "text", "out_dir", "n": 3, "seed": 1, "exaggeration": 0.5,
     "cfg_weight": 0.5, "temperature": 0.8, "check": true}
        `n` takes of `text` in the voice (seeds seed, seed + 1, ...), each written as a
        24 kHz WAV in out_dir and its words placed by the aligner. With "check", each is
        heard back (whisper) and given "match", the share of the words it said as
        written: Chatterbox now and then drops or repeats a word. -> {"candidates":
        [{"path", "seed", "seconds", "words": [{"text", "start", "end", "aligned"}],
        "heard", "match"}]}, best match first.
    {"op": "align", "audio", "text"}
        Where each of `text`'s words is spoken in `audio`. -> {"words": [...]}
    {"op": "convert", "audio", "voice", "out"}
        A read recorded by anyone, spoken in the voice (Chatterbox's voice conversion):
        its timing and delivery kept, the voice's sound given it. -> {"path", "seconds"}
    {"op": "splice", "original", "line": [a, b], "words": [...], "span": [i, j],
     "candidate", "cand_words": [...], "cand_span": [k, l], "out", "rate": 48000,
     "crossfade_ms": 10, "loudness": true, "room_tone": true, "tone_search": [lo, hi], "fit": false,
     "all_words": the transcript's words}
        The line (seconds a to b of the original's sound, its words at media times)
        with its words i to j (none when i == j: an insertion before word i; i == j ==
        len(words) adds at the end) replaced by the take's words k to l. Each cut is in
        the quiet between two words, on a zero crossing, with an equal-power crossfade;
        the take's part is brought to the loudness of the speech round the join, and room
        tone found in the original (between lo and hi, the line and 10 s either side by
        default, clear of every word in all_words and 20 dB under the speech; none if
        there is no such quiet) is laid under it. With "fit", the take's part is made as
        long as the words it replaces (faster or slower by 15% at most, its pitch kept),
        so the line keeps its length. -> {"path", "seconds", "change" (seconds longer than
        the line), "synthetic": [s0, s1] (seconds in it), "cuts": [...], "gain_db", "tone":
        [t0, t1] or null, "loudness": {"line", "synthetic"}, "fit": {"wanted", "used",
        "limited"} or null}
    {"op": "vo", "voice", "paragraphs": [[sentence, ...], ...], "out_dir", "seed": 1,
     "n": 2, "sentence_pause_ms": 350, "target_lufs": -23, "rate": 48000, "pace": 1,
     "versions": 1, "paragraph_pause_ms": 700}
        A script spoken in the voice (temp voice-over, spec §5.4): each sentence said
        with the same seed (one voice throughout; said again with the next seed only if
        it dropped a word), trimmed to its words, the sentences of a paragraph joined
        with the pause between them, each paragraph brought to the target loudness and
        written as a file of its own. -> {"paragraphs": [{"path", "seconds",
        "loudness", "sentences": [{"text", "start", "end", "seed", "match"}]}]}
    {"op": "resay", "voice", "paragraph", "sentences": [{"text", "start", "end"}], "index",
     "text": new words (else its own), "seed", "out", "rate": 48000}
        Sentence `index` of a voice-over paragraph (its file, and its sentences' times
        in it) said again with `seed` (or with new words): the rest of the paragraph as
        it was, the new sentence at the loudness of the one it replaces. -> {"path",
        "seconds", "sentences" (moved on after it), "change", "match"}
    {"op": "similar", "a", "b"}
        How alike two recordings' voices are (Chatterbox's voice embeddings, cosine).
        -> {"similarity"}
    {"op": "hear", "audio"}
        What whisper hears in it. -> {"text"}
    {"op": "status"}
        -> {"loaded": [...], "device", "free_gb", "total_gb"}
    {"op": "unload"}
        The models let go now.

No watermark is put in what it makes: what is synthetic is said
in each clip's sidecar, the timeline and the exported lists instead.
"""

import argparse
import json
import os
import re
import select
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import transcribe as TR  # noqa: E402  (the same aligner and whisper, its models folder, its CUDA set-up)
from editbrain import text as TX  # noqa: E402  (the standard library only; transcribe put editbrain_api on the path)

import numpy as np  # noqa: E402

SR = 24000  # what Chatterbox makes
MIN_VOICE = 3.0  # seconds: a shorter voice is refused
LONG_VOICE = 30.0  # seconds: longer gains nothing and is slower
LOADED = {}
DEVICE = None
PRECISION = "fp32"


def stage(what):
    print(f"stage {what}", flush=True)


def progress(p):
    print(f"progress {p:.3f}", flush=True)


def device():
    global DEVICE
    if DEVICE is None:
        import torch
        DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
    return DEVICE


class NoMark:
    """In place of Chatterbox's watermarker: the sound left as it is."""

    def apply_watermark(self, wav, sample_rate=None):
        return wav


def no_watermark():
    """Chatterbox makes Perth's watermarker as it starts: a pass-through in its place, so
    none is put in and its own model never loads."""
    import perth
    perth.PerthImplicitWatermarker = NoMark


def tts():
    if "tts" not in LOADED:
        no_watermark()
        stage(TX.tr("loading the voice model"))
        from chatterbox.tts import ChatterboxTTS
        m = ChatterboxTTS.from_pretrained(device=device())
        m.watermarker = NoMark()
        LOADED["tts"] = m
        LOADED["tts_voice"] = None
    return LOADED["tts"]


def vc():
    if "vc" not in LOADED:
        no_watermark()
        stage(TX.tr("loading the voice converter"))
        from chatterbox.vc import ChatterboxVC
        m = ChatterboxVC.from_pretrained(device())
        m.watermarker = NoMark()
        LOADED["vc"] = m
    return LOADED["vc"]


def unload():
    LOADED.clear()
    TR.LOADED.clear()
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def free_card():
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def sound(path, start=None, end=None, rate=SR):
    """The file's first audio track (from `start` to `end` seconds) as mono floats."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start is not None:
        cmd += ["-ss", f"{float(start):.6f}"]
    if end is not None:
        cmd += ["-t", f"{float(end) - float(start or 0):.6f}"]
    cmd += ["-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, check=True, capture_output=True).stdout, np.float32)


def write_wav(path, pcm, rate=SR):
    import soundfile as sf
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    sf.write(path, np.asarray(pcm, np.float32), rate, subtype="FLOAT")


def db(x):
    return round(20 * np.log10(max(float(x), 1e-9)), 1)


def voice(j):
    pcm = sound(j["media"], j.get("start"), j.get("end"))
    secs = len(pcm) / SR
    if secs < MIN_VOICE:
        raise RuntimeError(TX.tr("a voice needs at least {least} seconds of speech; this is {secs}", least=f"{MIN_VOICE:.0f}", secs=f"{secs:.1f}"))
    peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
    rms = float(np.sqrt(np.mean(pcm ** 2))) if len(pcm) else 0.0
    warnings = []
    if secs > LONG_VOICE:
        warnings.append(TX.tr("{secs} seconds: more than {most} gains nothing and is slower; 5 to 15 is best", secs=f"{secs:.0f}", most=f"{LONG_VOICE:.0f}"))
    if np.mean(np.abs(pcm) > 0.99) > 0.0005:
        warnings.append(TX.tr("it clips: the voice will carry the distortion"))
    if db(rms) < -40:
        warnings.append(TX.tr("it is quiet ({level} dB): noise will be a larger part of the voice", level=db(rms)))
    write_wav(j["out"], pcm)
    return {"path": j["out"], "seconds": round(secs, 3), "peak_db": db(peak), "rms_db": db(rms), "warnings": warnings}


def spoken_words(text):
    """The words of `text` as the aligner and the check count them."""
    return [w for w in re.split(r"\s+", text.strip()) if w]



NUMBERS = {w: str(n) for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                           "sixteen seventeen eighteen nineteen twenty".split())}
NUMBERS.update({w: str(n) for n, w in zip(range(30, 100, 10), "thirty forty fifty sixty seventy eighty ninety".split())})


def plain(w):
    """A word as compared: lower case, no punctuation, a number word as its digits."""
    w = re.sub(r"[^a-z0-9']", "", w.lower())
    return NUMBERS.get(w, w)


def align(pcm16, text):
    """`text`'s words placed in 16 kHz sound `pcm16`: the transcriber's aligner given the
    whole of it as one sentence."""
    words = spoken_words(text)
    if not words:
        return []
    dur = len(pcm16) / TR.RATE
    step = dur / len(words)
    ws = [{"text": w, "start": round(k * step, 3), "end": round((k + 1) * step, 3)} for k, w in enumerate(words)]
    TR.align(pcm16, [(0.0, dur, ws)], "en")
    return [{"text": w["text"], "start": w["start"], "end": w["end"], "aligned": w.get("aligned", False)} for w in ws]


def match(said, heard):
    """The share of `said`'s words heard, in order (a longest common run of words)."""
    a, b = [plain(w) for w in said if plain(w)], [plain(w) for w in heard if plain(w)]
    if not a:
        return 1.0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for k, y in enumerate(b):
            cur.append(prev[k] + 1 if x == y else max(prev[k + 1], cur[k]))
        prev = cur
    extra = max(0, len(b) - len(a))  # a word said twice counts against it too
    return round(max(0.0, (prev[-1] - extra) / len(a)), 3)


def hear(pcm16):
    if "hear" not in LOADED:
        stage(TX.tr("loading the ear"))
        from faster_whisper import WhisperModel
        try:  # 8-bit, about half float16's memory, beside the voice model on the card
            LOADED["hear"] = WhisperModel(HEAR_MODEL, device="cuda", compute_type="int8_float16")
        except Exception:  # noqa: BLE001
            LOADED["hear"] = WhisperModel(HEAR_MODEL, device="cpu", compute_type="int8")
    model = LOADED["hear"]
    segs, _ = model.transcribe(pcm16, language="en", condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segs).strip()


HEAR_MODEL = "large-v3"  # the transcriber's own: small.en mishears spliced lines ("two stars")


def resample(pcm, a, b):
    import soxr
    return soxr.resample(pcm, a, b, quality="HQ").astype(np.float32)


def generate(j):
    import torch
    m = tts()
    text = j["text"].strip()
    if not text:
        raise RuntimeError(TX.tr("no words to say"))
    n = max(1, int(j.get("n", 3)))
    seed = int(j.get("seed", 1))
    ex = float(j.get("exaggeration", 0.5))
    if LOADED.get("tts_voice") != (j["voice"], ex):
        stage(TX.tr("taking in the voice"))
        m.prepare_conditionals(j["voice"], exaggeration=ex)
        LOADED["tts_voice"] = (j["voice"], ex)
    os.makedirs(j["out_dir"], exist_ok=True)
    out = []
    for k in range(n):
        stage(TX.tr("speaking take {take} of {takes}", take=k + 1, takes=n))
        progress(k / n)
        torch.manual_seed(seed + k)
        if device() == "cuda":
            torch.cuda.manual_seed_all(seed + k)
        wav = m.generate(text, exaggeration=ex, cfg_weight=float(j.get("cfg_weight", 0.5)), temperature=float(j.get("temperature", 0.8)))
        pcm = wav.squeeze(0).cpu().numpy().astype(np.float32)
        path = os.path.join(j["out_dir"], f"take-{seed + k}.wav")
        write_wav(path, pcm)
        pcm16 = resample(pcm, SR, TR.RATE)
        cand = {"path": path, "seed": seed + k, "seconds": round(len(pcm) / SR, 3), "words": align(pcm16, text)}
        if j.get("check", True):
            cand["heard"] = hear(pcm16)
            cand["match"] = match(spoken_words(text), spoken_words(cand["heard"]))
        out.append(cand)
    progress(1.0)
    out.sort(key=lambda c: -c.get("match", 1.0))
    return {"candidates": out}


def voice_over(j):
    """A script spoken in a voice, a paragraph a file (see the top: "vo")."""
    m = tts()
    ex = float(j.get("exaggeration", 0.5))
    if LOADED.get("tts_voice") != (j["voice"], ex):
        stage(TX.tr("taking in the voice"))
        m.prepare_conditionals(j["voice"], exaggeration=ex)
        LOADED["tts_voice"] = (j["voice"], ex)
    rate = int(j.get("rate", 48000))
    first_seed = int(j.get("seed", 1))
    tries = max(1, int(j.get("n", 2)))
    pause = float(j.get("sentence_pause_ms", 350)) / 1000
    between = float(j.get("paragraph_pause_ms", 700)) / 1000
    target = float(j.get("target_lufs", -23.0))
    pace = float(j.get("pace") or 1.0)
    versions = max(1, int(j.get("versions") or 1))
    os.makedirs(j["out_dir"], exist_ok=True)
    paras = [[x for x in p if x.strip()] for p in j["paragraphs"]]
    total = (sum(len(p) for p in paras) or 1) * versions
    done = 0
    made = []
    import soundfile as sf
    for v in range(versions):
        # A version is the script said with another seed: another reading of it.
        seed = first_seed + VERSION_SEEDS * v
        out, whole = voice_over_once(j, m, ex, paras, rate, seed, tries, pause, target, pace, f"vo-v{v + 1}-" if versions > 1 else "vo-", done, total,
                                     total // versions, (v + 1, versions) if versions > 1 else None)
        done += sum(len(p) for p in paras)
        one = {"seed": seed, "paragraphs": out, "seconds": round(sum(p["seconds"] for p in out) + between * max(len(out) - 1, 0), 4)}
        if versions > 1:
            # The version in one file, its paragraphs as far apart as they go in: to hear it by.
            gap = np.zeros(int(between * rate), np.float32)
            parts = [x for k, w in enumerate(whole) for x in ((gap, w) if k else (w,))]
            one["hear"] = os.path.join(j["out_dir"], f"vo-v{v + 1}-hear.wav")
            sf.write(one["hear"], np.concatenate(parts) if parts else np.zeros(1, np.float32), rate, subtype="PCM_16")
        made.append(one)
    progress(1.0)
    return {"paragraphs": made[0]["paragraphs"], "versions": made} if versions > 1 else {"paragraphs": made[0]["paragraphs"]}


VERSION_SEEDS = 1000  # between one version's seed and the next's: a version's own tries stay inside it


def paced(piece, rate, pace):
    """A sentence said `pace` times as fast, its pitch kept; 1: as it was spoken."""
    return piece if abs(pace - 1.0) < 0.005 else stretched(piece, rate, pace).astype(np.float32)


def voice_over_once(j, m, ex, paras, rate, seed, tries, pause, target, pace, prefix, done, total, per, saying):
    """One reading of a script: ([a paragraph's {"path", "seconds", "sentences",
    "loudness"}], [each paragraph's sound])."""
    import torch
    out, whole = [], []
    for pi, sentences in enumerate(paras):
        pieces, marks, t = [], [], 0.0
        for si, text in enumerate(sentences):
            if saying:  # (which version, of how many)
                stage(TX.tr("version {version} of {versions}: saying sentence {sentence} of {sentences}", version=saying[0], versions=saying[1], sentence=done % per + 1, sentences=per))
            else:
                stage(TX.tr("saying sentence {sentence} of {sentences}", sentence=done % per + 1, sentences=per))
            progress(done / total)
            best = None
            for k in range(tries):
                # The same seed for every sentence (the voice stays one voice); another
                # try only if a word was dropped.
                torch.manual_seed(seed + k)
                if device() == "cuda":
                    torch.cuda.manual_seed_all(seed + k)
                wav = m.generate(text, exaggeration=ex, cfg_weight=float(j.get("cfg_weight", 0.5)), temperature=float(j.get("temperature", 0.8)))
                pcm = wav.squeeze(0).cpu().numpy().astype(np.float32)
                pcm16 = resample(pcm, SR, TR.RATE)
                ws = align(pcm16, text)
                score = match(spoken_words(text), spoken_words(hear(pcm16))) if j.get("check", True) else 1.0
                if best is None or score > best[0]:
                    best = (score, pcm, ws, seed + k)
                if score >= 0.99:
                    break
            score, pcm, ws, used = best
            # Trimmed to its words, a little air either side.
            a = max(0.0, (ws[0]["start"] if ws else 0.0) - 0.08)
            b = min(len(pcm) / SR, (ws[-1]["end"] if ws else len(pcm) / SR) + 0.15)
            piece = paced(resample(pcm[int(a * SR):int(b * SR)], SR, rate), rate, pace)
            marks.append({"text": text, "start": round(t, 4), "end": round(t + len(piece) / rate, 4), "seed": used, "match": score})
            pieces.append(piece)
            t += len(piece) / rate
            if si < len(sentences) - 1:
                pieces.append(np.zeros(int(pause * rate), np.float32))
                t += pause
            done += 1
        para = np.concatenate(pieces) if pieces else np.zeros(1, np.float32)
        gain = target - loudness(para, rate)
        para = np.clip(para * np.float32(10 ** (gain / 20)), -1.0, 1.0)
        path = os.path.join(j["out_dir"], f"{prefix}{pi + 1}.wav")
        import soundfile as sf
        sf.write(path, para, rate, subtype="PCM_24")
        out.append({"path": path, "seconds": round(len(para) / rate, 4), "sentences": marks, "loudness": round(loudness(para, rate), 2)})
        whole.append(para)
    return out, whole


def say_again(j):
    """One sentence of a voice-over paragraph said anew (see the top: "resay")."""
    import torch
    m = tts()
    ex = float(j.get("exaggeration", 0.5))
    if LOADED.get("tts_voice") != (j["voice"], ex):
        stage(TX.tr("taking in the voice"))
        m.prepare_conditionals(j["voice"], exaggeration=ex)
        LOADED["tts_voice"] = (j["voice"], ex)
    rate = int(j.get("rate", 48000))
    para = sound(j["paragraph"], rate=rate)
    marks = [dict(x) for x in j["sentences"]]
    n = int(j["index"])
    text = (j.get("text") or marks[n]["text"]).strip()
    seed = int(j.get("seed", 1))
    stage(TX.tr("saying the sentence again"))
    best = None
    for k in range(max(1, int(j.get("n", 2)))):
        torch.manual_seed(seed + k)
        if device() == "cuda":
            torch.cuda.manual_seed_all(seed + k)
        wav = m.generate(text, exaggeration=ex, cfg_weight=float(j.get("cfg_weight", 0.5)), temperature=float(j.get("temperature", 0.8)))
        pcm = wav.squeeze(0).cpu().numpy().astype(np.float32)
        pcm16 = resample(pcm, SR, TR.RATE)
        ws = align(pcm16, text)
        score = match(spoken_words(text), spoken_words(hear(pcm16)))
        if best is None or score > best[0]:
            best = (score, pcm, ws, seed + k)
        if score >= 0.99:
            break
    score, pcm, ws, used = best
    a = max(0.0, (ws[0]["start"] if ws else 0.0) - 0.08)
    b = min(len(pcm) / SR, (ws[-1]["end"] if ws else len(pcm) / SR) + 0.15)
    piece = paced(resample(pcm[int(a * SR):int(b * SR)], SR, rate), rate, float(j.get("pace") or 1.0))
    # The rest of the paragraph as it was, at its own loudness: the new sentence brought
    # to the loudness of the one it replaces.
    s0, s1 = int(marks[n]["start"] * rate), int(marks[n]["end"] * rate)
    was = para[s0:s1]
    if len(was) > int(0.45 * rate) and len(piece) > int(0.45 * rate):
        piece = piece * np.float32(10 ** ((loudness(was, rate) - loudness(piece, rate)) / 20))
    out = np.concatenate([para[:s0], piece, para[s1:]])
    delta = len(piece) / rate - (s1 - s0) / rate
    marks[n] = {"text": text, "start": marks[n]["start"], "end": round(marks[n]["start"] + len(piece) / rate, 4), "seed": used, "match": score}
    for x in marks[n + 1:]:
        x["start"], x["end"] = round(x["start"] + delta, 4), round(x["end"] + delta, 4)
    import soundfile as sf
    os.makedirs(os.path.dirname(os.path.abspath(j["out"])), exist_ok=True)
    sf.write(j["out"], np.clip(out, -1.0, 1.0), rate, subtype="PCM_24")
    return {"path": j["out"], "seconds": round(len(out) / rate, 4), "sentences": marks, "change": round(delta, 4), "match": score}


def convert(j):
    m = vc()
    stage(TX.tr("converting the read"))
    wav = m.generate(j["audio"], target_voice_path=j["voice"])
    pcm = wav.squeeze(0).cpu().numpy().astype(np.float32)
    write_wav(j["out"], pcm, m.sr)
    return {"path": j["out"], "seconds": round(len(pcm) / m.sr, 3)}


def similar(j):
    """How alike two recordings' voices sound: the cosine of Chatterbox's own voice
    embeddings (1 the same voice; different people come out well under 0.8)."""
    import librosa
    m = tts()

    def emb(path):
        wav, _ = librosa.load(path, sr=16000)
        e = m.ve.embeds_from_wavs([wav], sample_rate=16000)
        e = np.asarray(e, np.float32).reshape(-1)
        return e / max(float(np.linalg.norm(e)), 1e-9)
    return {"similarity": round(float(np.dot(emb(j["a"]), emb(j["b"]))), 4)}


def status(_j=None):
    d = {"loaded": sorted(k for k in LOADED if not k.endswith("_voice")), "device": device(), "precision": PRECISION}
    import torch
    if torch.cuda.is_available():
        free, total = torch.cuda.mem_get_info()
        d.update(free_gb=round(free / 2**30, 2), total_gb=round(total / 2**30, 2))
    return d


# Splicing (spec §5, §6).

EDGE = 0.25  # seconds looked at past a line's first or last word for the quiet to cut in


def quiet_cut(pcm, rate, lo, hi):
    """The quietest point between `lo` and `hi` seconds (5 ms windows), moved to the
    nearest zero crossing within 2 ms: a sample index. If the words touch (hi <= lo), a
    window of 20 ms either side of where they meet."""
    if hi <= lo + 0.005:
        mid = (lo + hi) / 2
        lo, hi = mid - 0.02, mid + 0.02
    a, b = max(0, int(lo * rate)), min(len(pcm), int(hi * rate))
    if b - a < 4:
        return max(0, min(len(pcm), a))
    win = max(1, int(0.005 * rate))
    e = np.convolve(pcm[a:b] ** 2, np.ones(win) / win, mode="same")
    at = a + int(np.argmin(e))
    r = int(0.002 * rate)
    seg = pcm[max(0, at - r):min(len(pcm), at + r)]
    zc = np.where(np.signbit(seg[:-1]) != np.signbit(seg[1:]))[0]
    if len(zc):
        at = max(0, at - r) + int(zc[np.argmin(np.abs(zc - (at - max(0, at - r))))]) + 1
    return at


def gap(words, n, t0, t1):
    """(lo, hi): the quiet before words[n] (after the last word when n == len), times as
    in `words`; t0 and t1 bound what there is. At either end of the words, a little air
    is left by the word (AIR): a line doesn't end the instant its last word does."""
    if not words:
        return t0, t1
    if n >= len(words):
        end = words[-1]["end"]
        return min(t1, end + AIR), min(t1, end + EDGE)
    if n == 0:
        start = words[0]["start"]
        return max(t0, start - EDGE), max(t0, start - AIR)
    return words[n - 1]["end"], words[n]["start"]


AIR = 0.08  # seconds kept past a line's last word (before its first) when cutting there


def joined(a, b, x):
    """`a` then `b`, the last `x` samples of a faded out over the first `x` of b
    (equal power)."""
    x = min(x, len(a), len(b))
    if x <= 0:
        return np.concatenate([a, b])
    t = np.linspace(0, np.pi / 2, x, dtype=np.float32)
    mid = a[-x:] * np.cos(t) + b[:x] * np.sin(t)
    return np.concatenate([a[:-x], mid, b[x:]])


def loudness(pcm, rate):
    """Integrated loudness (LUFS) where it can be measured (0.4 s or more), else RMS dB."""
    import pyloudnorm as pyln
    if len(pcm) >= int(0.45 * rate):
        v = pyln.Meter(rate).integrated_loudness(pcm.astype(np.float64))
        if np.isfinite(v):
            return float(v)
    return db(np.sqrt(np.mean(pcm ** 2)) if len(pcm) else 0.0) - 0.7


TONE_BELOW = 20.0  # dB: room tone must be at least this far below the line's speech
TONE_CLEAR = 0.05  # s: room tone kept this far from any word (a breath or a word's onset)


def room_tone(path, lo, hi, rate, skip=(), speech_db=None):
    """The quietest second of the original between `lo` and `hi` seconds, clear of every
    word in `skip` by TONE_CLEAR ([start, end], media times: all the transcript's words, not just the
    line's, or another line's speech is laid under the new words, doubling them), and
    TONE_BELOW dB under `speech_db` (the line's loudness): (samples, t0), else (None,
    None)."""
    pcm = sound(path, max(0.0, lo), hi, rate)
    if len(pcm) < rate:
        return None, None
    hop = int(0.05 * rate)
    best, at = None, None
    for s0 in range(0, len(pcm) - rate, hop):
        t0 = max(0.0, lo) + s0 / rate
        if any(w["start"] < t0 + 1.0 + TONE_CLEAR and w["end"] > t0 - TONE_CLEAR for w in skip):
            continue
        e = float(np.mean(pcm[s0:s0 + rate] ** 2))
        if best is None or e < best:
            best, at = e, s0
    if at is None:
        return None, None
    if speech_db is not None and db(np.sqrt(best)) > speech_db - TONE_BELOW:
        return None, None  # nothing quiet enough: speech or noise, not room tone
    return pcm[at:at + rate].copy(), round(max(0.0, lo) + at / rate, 3)


MAX_STRETCH = 0.15  # fit to the original's length: at most this much faster or slower


def stretched(pcm, rate, speed):
    """`pcm` played `speed` times as fast, its pitch kept (WSOLA, audiotsm: the method
    SoundTouch uses, MIT licensed)."""
    from audiotsm import wsola
    from audiotsm.io.array import ArrayReader, ArrayWriter
    reader = ArrayReader(pcm.reshape(1, -1).astype(np.float32))
    writer = ArrayWriter(channels=1)
    wsola(channels=1, speed=speed, frame_length=int(0.02 * rate) * 2, synthesis_hop=int(0.01 * rate)).run(reader, writer)
    return writer.data.reshape(-1).astype(np.float32)


def splice(j):
    rate = int(j.get("rate", 48000))
    a, b = float(j["line"][0]), float(j["line"][1])
    words = [dict(w, start=w["start"] - a, end=w["end"] - a) for w in j["words"]]  # line time
    i, jj = int(j["span"][0]), int(j["span"][1])
    cw = j["cand_words"]
    k, l = int(j["cand_span"][0]), int(j["cand_span"][1])
    if not (0 <= i <= jj <= len(words)) or not (0 <= k < l <= len(cw)):
        raise RuntimeError(f"spans out of range: words {i} to {jj} of {len(words)}, take's {k} to {l} of {len(cw)}")  # not text: a fault in what was asked
    stage(TX.tr("joining the take into the line"))
    orig = sound(j["original"], a, b, rate)
    cand = resample(sound(j["candidate"], rate=SR), SR, rate)
    line_len = len(orig) / rate
    cand_len = len(cand) / rate
    o1 = quiet_cut(orig, rate, *gap(words, i, 0.0, line_len))
    o2 = o1 if i == jj else quiet_cut(orig, rate, *gap(words, jj, 0.0, line_len))
    c1 = quiet_cut(cand, rate, *gap(cw, k, 0.0, cand_len))
    c2 = quiet_cut(cand, rate, *gap(cw, l, 0.0, cand_len))
    fit = None
    if j.get("fit") and o2 > o1 and c2 > c1:
        # The take's part made as long as the words it replaces, within MAX_STRETCH; the
        # line then keeps its length (and what follows its place).
        speed = (c2 - c1) / (o2 - o1)
        use = min(1 + MAX_STRETCH, max(1 - MAX_STRETCH, speed))
        if abs(use - 1) > 0.005:
            # Stretched with the half crossfade either side of it, so where the stretched
            # sound meets the unstretched (never in step with it) is at the very ends of
            # the piece laid in, where its crossfades have it at nothing. Stretched alone
            # and butted against its neighbors it clicked inside the crossfades (the
            # speech check: 0.18 at a join against 0.14 in the speech).
            hx = int(float(j.get("crossfade_ms", 10)) / 1000 * rate) // 2
            lo, hi = max(0, c1 - hx), min(len(cand), c2 + hx)
            part = stretched(cand[lo:hi], rate, use)
            # WSOLA's length is near, not exact: made exact in the quiet after its last
            # word (cut there, or that quiet carried on, mirrored so it goes on unbroken).
            body = round((c2 - c1) / use)
            want = body + (c1 - lo) + (hi - c2)
            if len(part) > want:
                part = part[:want]
            elif len(part) < want:
                more = want - len(part)
                tail = part[-more - 1:-1][::-1] if len(part) > more + 1 else np.zeros(more, np.float32)
                part = np.concatenate([part, np.resize(tail, more) * np.linspace(1, 0.5, more, dtype=np.float32)])
            cand = np.concatenate([cand[:lo], part, cand[hi:]])
            c2 = c1 + body
        fit = {"wanted": round(speed, 4), "used": round(use, 4), "limited": abs(use - speed) > 1e-6}
    gain = 0.0
    part = cand[c1:c2]
    # The original's speech around the join (2 s either side, its words only).
    near = [w for w in words if w["end"] > o1 / rate - 2.0 and w["start"] < o2 / rate + 2.0] or words
    spoken = np.concatenate([orig[int(max(0, w["start"]) * rate):int(min(line_len, w["end"]) * rate)] for w in near]) if near else orig
    if j.get("loudness", True):
        # The take's part brought to that loudness, measured on the part itself where it
        # is long enough.
        took = np.concatenate([part[int(max(0, w["start"] - c1 / rate) * rate):int(max(0, w["end"] - c1 / rate) * rate)]
                               for w in cw[k:l]]) if l > k else part
        # Words alone long enough to measure; else the part with its gaps; else the take.
        ref = took if len(took) >= int(0.45 * rate) else part if len(part) >= int(0.45 * rate) else cand
        gain = max(-20.0, min(20.0, loudness(spoken, rate) - loudness(ref, rate)))
    cand = cand * np.float32(10 ** (gain / 20))
    x = int(float(j.get("crossfade_ms", 10)) / 1000 * rate)
    h = x // 2
    left = orig[:min(len(orig), o1 + h)]
    piece = cand[max(0, c1 - h):min(len(cand), c2 + h)]
    right = orig[max(0, o2 - h):]
    out = joined(left, piece, min(x, len(left), len(piece)))
    s0 = len(left) - min(x, len(left), len(piece))  # where the take's part starts in it
    out = joined(out, right, min(x, len(piece), len(right)))
    s1 = s0 + len(piece)
    tone = None
    if j.get("room_tone", True):
        lo, hi = j.get("tone_search") or [a - 10.0, b + 10.0]
        bed, t0 = room_tone(j["original"], lo, hi, rate, j.get("all_words") or j["words"], loudness(spoken, rate) if words else None)
        if bed is not None:
            n = s1 - s0
            under = np.tile(bed, n // len(bed) + 1)[:n]
            f = min(int(0.02 * rate), n // 2)
            if f:
                ramp = np.linspace(0, 1, f, dtype=np.float32)
                under[:f] *= ramp
                under[-f:] *= ramp[::-1]
            out[s0:s1] += under
            tone = [t0, round(t0 + 1.0, 3)]
    import soundfile as sf
    os.makedirs(os.path.dirname(os.path.abspath(j["out"])), exist_ok=True)
    sf.write(j["out"], np.clip(out, -1.0, 1.0), rate, subtype="PCM_24")
    measured = {"line": round(loudness(spoken, rate), 2), "synthetic": round(loudness(ref * np.float32(10 ** (gain / 20)), rate), 2)} \
        if j.get("loudness", True) else {}
    return {"fit": fit, "loudness": measured, "path": j["out"], "seconds": round(len(out) / rate, 4), "change": round((len(out) - len(orig)) / rate, 4),
            "synthetic": [round(s0 / rate, 4), round(s1 / rate, 4)], "cuts": [round(o1 / rate, 4), round(o2 / rate, 4), round(c1 / rate, 4), round(c2 / rate, 4)],
            "gain_db": round(gain, 2), "tone": tone}


OPS = {"resay": say_again, "vo": voice_over, "similar": similar, "hear": lambda j: {"text": hear(sound(j["audio"], rate=TR.RATE))}, "splice": splice, "voice": voice, "generate": generate, "convert": convert, "status": status,
       "align": lambda j: {"words": align(sound(j["audio"], rate=TR.RATE), j["text"])},
       "unload": lambda j: (unload(), {})[1]}


def run(j):
    return OPS[j["op"]](j)


def why(e):
    w = str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__
    if isinstance(e, subprocess.CalledProcessError):
        w = ((e.stderr or b"").decode(errors="replace").strip().splitlines()[-1:] or [TX.tr("ffmpeg could not read its sound")])[0]
    if "out of memory" in w.lower():
        w = TX.tr("the graphics card ran out of memory (other programs using it): try it again")
    if isinstance(e, KeyError):
        w = f"no such op or field: {e}"  # not text: a fault in what was asked
    return w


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
    """Jobs from stdin, a line of JSON each, until it closes; the models let go after
    `idle_minutes` with no job."""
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
            print("result " + json.dumps(run(json.loads(line))), flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"failed {why(e)}", flush=True)
        finally:
            free_card()
            last = time.time()


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    global PRECISION
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="jobs as lines of JSON on stdin")
    ap.add_argument("--idle", type=float, default=10.0, help="minutes idle before the models are let go")
    ap.add_argument("--job", help="one job's JSON, run and printed")
    a = ap.parse_args()
    if a.serve:
        serve(a.idle)
    elif a.job:
        print(json.dumps(run(json.loads(a.job)), indent=1))
    else:
        ap.error("--serve or --job")


if __name__ == "__main__":
    main()
