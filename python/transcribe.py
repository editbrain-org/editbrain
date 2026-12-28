"""Transcribe a clip's speech offline, word by word, for cutting by text, and find who
speaks each word.

Runs in the tools venv (faster-whisper, torch and torchaudio, SpeechBrain, on the GPU if
there is one), not the project's:

    $EDITBRAIN_TOOLS/venv/bin/python python/transcribe.py <media file> <out.json> [--model large-v3] [--progress] [--no-speakers]

    .../venv/bin/python python/transcribe.py --serve

is how the engine runs it (crates/engine/src/transcribing.rs): one process for a whole
batch, so the models load once, not once a clip. Each job is a
line of JSON on stdin, {"media", "out", "speakers_only": transcript or null, "sound":
a local copy of the media's sound or null}; it answers with "progress <0 to 1>" lines,
then "job done" or "job failed <why>". The engine takes the sound out of the media
ahead of time (16 kHz mono WAV in its cache), several files at once, so a camera master
on the NAS is not read end to end while the card waits.

Whisper hears the words, but its times for them can be a fifth of a second out, which
is too far to cut by. So each sentence whisper heard is then force-aligned (torchaudio's
wav2vec 2.0 English model, MIT licensed, as WhisperX does for English): the words are
known, and the aligner finds where each of their letters is spoken, to about 20 ms. A
clip in another language keeps whisper's times. Then the audio itself gives each pause.

Writes {"media": file, "model": name, "language": code, "aligner": its name or null, "words": [{"text", "start",
"end", "p", "heard", "aligned"}], "sentences": [[first word, last word]], "pauses":
[[start, end]]}, times in seconds from the
start of the file's audio. "heard" is whisper's own time for a word; "aligned" is false
for a word the aligner could not place (one with no letters, like "24"), which keeps
whisper's time. pauses[i] is the quiet stretch before words[i] (the last one is after
the last word), measured against the clip's own noise floor, or the quietest point
between the two words when they run together. "levels" is the sound's level every 5 ms
({"step": seconds, "db": base64 of signed bytes}), so a cut can be put on the quietest
frame boundary near a pause when none falls inside it.

Then who speaks (see find_speakers): "speakers" is [{"name": "Speaker 1"}, ...] and each
word has "speaker", its index in that list; "diarized" says how they were found. The
names are the user's to change (the Transcript panel renames them in the file, like any
fix). Without SpeechBrain in the venv, the words are written without speakers.

    ... transcribe.py <media file> <out.json> --speakers-only <transcript.json>

finds the speakers of a transcript already made, without hearing the words again: the
words and every fix in it are kept, and the speakers (found afresh) added; written to
out.json, for the engine to swap in (Transcribe with speakers).

The transcript plugin (python/plugins/transcript.py) reads it from the library's
transcripts folder, <library>/transcripts/<media id>.json.
"""

import argparse
import base64
import glob
import json
import math
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)
from editbrain import text as TX  # noqa: E402  (the standard library only)

# The CUDA libraries come as pip wheels in the tools venv; the loader has to be told
# where before the process starts, so start again with them on the path.
_libs = glob.glob(os.path.join(sys.prefix, "lib", "python3*", "site-packages", "nvidia", "*", "lib"))
if _libs and not os.environ.get("EDITBRAIN_CUDA_LIBS"):
    os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(_libs + [os.environ.get("LD_LIBRARY_PATH", "")])
    os.environ["EDITBRAIN_CUDA_LIBS"] = "1"
    os.execv(sys.executable, [sys.executable] + sys.argv)

# The models it downloads (whisper's, the aligner's) go in editbrain's data folder with
# the transcriber, not in hidden caches of their own:
# runtime.data_home()'s editbrain/models, else $EDITBRAIN_MODELS.
MODELS = os.environ.get("EDITBRAIN_MODELS") or os.path.join(runtime.data_home(), "editbrain", "models")
# A machine whose models are in the old caches already (the checks') keeps using them
# rather than downloading them again.
# (Its own Hugging Face folder is what says so: the speaker model makes the models folder
# on a machine whose whisper is in the old cache.)
if os.path.isdir(os.path.join(MODELS, "huggingface")) or not glob.glob(os.path.expanduser("~/.cache/huggingface/hub/models--*whisper*")):
    os.environ.setdefault("HF_HOME", os.path.join(MODELS, "huggingface"))
    os.environ.setdefault("TORCH_HOME", os.path.join(MODELS, "torch"))

# Memory PyTorch frees is given back in pieces it can use again, so a batch of long clips
# (the models staying loaded between them) doesn't run the card out by fragments.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np  # noqa: E402
if os.name == "nt":
    # Windows: the CUDA libraries are torch's own (torch\lib), as Linux's are the ones its
    # torch pins: cuBLAS for CUDA 12.4 and cuDNN 9.1. torch is loaded first, so they are in
    # when CTranslate2 asks for them by name; its wheel brings a newer cudnn64_9.dll of its
    # own, without the rest of its cuDNN, and loaded first it took torch's other parts
    # ("Could not load symbol cudnnGetLibConfig", then a crash; before that, with nothing
    # on the path, "cublas64_12.dll is not found").
    import torch  # noqa: E402,F401
from faster_whisper import WhisperModel  # noqa: E402

RATE = 16000
STEP = 0.005  # seconds per level reading
PAD = 0.3  # audio either side of a run of sentences given to the aligner
RUN_GAP = 1.0  # sentences closer than this are aligned together...
RUN_MAX = 30.0  # ...up to this long a run (seconds)



def audio(path, sound=None):
    """The file's first audio track as 16 kHz mono floats, decoded by ffmpeg: from
    `sound`, a local copy of it made already, if given."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", sound or path, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


PROGRESS = False  # --progress: "progress <0 to 1>" lines on stdout as it goes


def progress(p):
    if PROGRESS:
        print(f"progress {p:.3f}", flush=True)


def stage(what):
    """What it is doing now, for the engine's status ("hearing the words")."""
    if PROGRESS:
        print(f"stage {what}", flush=True)


LOADED = {}  # the models loaded, kept for the next job of a batch (--serve)


def whisper(model_name):
    if ("whisper", model_name) not in LOADED:
        stage(TX.tr("loading whisper"))
        try:
            model = WhisperModel(model_name, device="cuda", compute_type="float16")
        except Exception:
            model = WhisperModel(model_name, device="cpu", compute_type="int8")
        LOADED[("whisper", model_name)] = model
    return LOADED[("whisper", model_name)]


def hear(pcm, model_name, language):
    """Whisper's sentences, each a list of words with its own times."""
    model = whisper(model_name)
    stage(TX.tr("hearing the words"))
    # Primed with punctuated speech, and each stretch heard on its own: carried over from
    # one stretch to the next, whisper soon stops writing full stops and capitals, and
    # the sentences are lost. Only where someone speaks (Silero's voice finder): left to
    # listen to silence, whisper writes words never said, the prompt among them.
    def heard(word_times):
        segments, info = model.transcribe(pcm, word_timestamps=word_times, language=language, condition_on_previous_text=False,
                                          initial_prompt="Hello. Are you ready? Yes, I am. Let's begin.",  # not text: what whisper is shown, for its punctuation
                                          vad_filter=True, vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 200})
        out = []
        for s in segments:
            progress(0.85 * min(1.0, s.end / max(info.duration, 0.001)))  # hearing: most of the time
            ws = ([{"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3), "p": round(w.probability, 3)} for w in s.words or []]
                  if word_times else spread(s))
            if ws:
                out.append((s.start, s.end, ws))
        return out, info

    try:
        return heard(True)
    except IndexError:
        # faster-whisper's word timing fails on some stretches (an empty alignment it
        # indexes: "boolean index did not match indexed array"). Heard again without it,
        # each sentence's words spread over it; the aligner places them as ever.
        print("whisper's word timing failed: heard again, the words spread over each sentence", file=sys.stderr, flush=True)
        return heard(False)


def spread(s):
    """A sentence's words with times shared out over it by their length, for when
    whisper gives none of its own (the aligner then finds where each is spoken)."""
    words = s.text.split()
    if not words:
        return []
    total = sum(len(w) for w in words)
    p = round(math.exp(s.avg_logprob), 3)
    out, at = [], s.start
    for w in words:
        end = at + (s.end - s.start) * len(w) / total
        out.append({"text": w, "start": round(at, 3), "end": round(end, 3), "p": p})
        at = end
    return out


# The aligner: wav2vec 2.0 (base, fine-tuned on LibriSpeech's 960 hours), released by its
# authors under the MIT license, so it may be used for paid work. It knows English only.
# torchaudio's MMS_FA, used before, knows many languages but its weights are CC-BY-NC,
# non-commercial; editors cut paid work, so it was swapped out.
# A clip in another language keeps whisper's own word times ("aligned" false).
ALIGNER = "wav2vec2-base-960h"
ALIGN_LANGUAGES = {"en"}


def align(pcm, sentences, language="en"):
    """Move every word to where the aligner finds it, a sentence at a time."""
    for s0, s1, ws in sentences:
        for w in ws:
            w["heard"] = [w["start"], w["end"]]
            w["aligned"] = False
    if language not in ALIGN_LANGUAGES:
        return [w for _, _, ws in sentences for w in ws]
    import torch
    import torchaudio
    import torchaudio.functional as F

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    bundle = torchaudio.pipelines.WAV2VEC2_ASR_BASE_960H
    if "aligner" not in LOADED:
        stage(TX.tr("loading the aligner"))
        LOADED["aligner"] = bundle.get_model().to(dev)
    stage(TX.tr("placing the words"))
    model = LOADED["aligner"]
    labels = bundle.get_labels()  # "-" the blank, "|" between words, then A to Z and '
    index = {c: i for i, c in enumerate(labels)}
    letters = set(labels) - {"-", "|"}
    # Sentences close together are aligned as one run: whisper's own boundary between
    # two can fall inside a word, and a sentence aligned alone takes the sound of the
    # one before's last word for its first. Together, each word gets its own sound.
    runs, run = [], []
    for n, sent in enumerate(sentences):
        if run and (sent[0] - sentences[run[-1]][1] > RUN_GAP or sent[1] - sentences[run[0]][0] > RUN_MAX):
            runs.append(run)
            run = []
        run.append(n)
    if run:
        runs.append(run)
    for r, run in enumerate(runs):
        progress(0.85 + 0.1 * r / max(len(runs), 1))
        ws = [w for n in run for w in sentences[n][2]]
        # The aligner knows plain capital letters (and '); words without any keep
        # whisper's times.
        spelt = ["".join(c for c in w["text"].upper() if c in letters) for w in ws]
        placed = [k for k, sp in enumerate(spelt) if sp]
        if not placed:
            continue
        # The words' letters with "|" between them, as the model writes speech.
        targets, owner = [], []
        for j, k in enumerate(placed):
            if j:
                targets.append(index["|"])
                owner.append(None)
            for c in spelt[k]:
                targets.append(index[c])
                owner.append(k)
        s0, s1 = sentences[run[0]][0], sentences[run[-1]][1]
        lo = max(s0 - PAD, sentences[run[0] - 1][1] if run[0] else 0.0)
        hi = min(s1 + PAD, sentences[run[-1] + 1][0] if run[-1] + 1 < len(sentences) else len(pcm) / RATE)
        a, b = max(0, int(min(lo, s0) * RATE)), min(len(pcm), int(max(hi, s1) * RATE))
        try:
            with torch.inference_mode():
                emission, _ = model(torch.from_numpy(pcm[a:b].copy()).unsqueeze(0).to(dev))
                emission = torch.log_softmax(emission, dim=-1)
                path, scores = F.forced_align(emission, torch.tensor([targets], dtype=torch.int32, device=dev), blank=0)
            spans = F.merge_tokens(path[0].cpu(), scores[0].exp().cpu(), blank=0)
        except Exception:
            continue
        if len(spans) != len(targets):
            continue
        per = (b - a) / emission.shape[1] / RATE
        first, last = {}, {}
        for sp, k in zip(spans, owner):
            if k is None:
                continue
            first.setdefault(k, sp.start)
            last[k] = sp.end
        for k in placed:
            ws[k]["start"] = round(a / RATE + first[k] * per, 3)
            ws[k]["end"] = round(a / RATE + last[k] * per, 3)
            ws[k]["aligned"] = True
    return [w for _, _, ws in sentences for w in ws]


def sentence_spans(sentences):
    """Each sentence as [first word, last word] (indices into the words): split where a
    word ends with . ? or !, and at the end of each stretch whisper heard."""
    out, i = [], 0
    for _, _, ws in sentences:
        first = i
        for k, w in enumerate(ws):
            if w["text"].rstrip("\"')").endswith((".", "?", "!")) or k == len(ws) - 1:
                out.append([first, i])
                first = i + 1
            i += 1
    return out


def levels(pcm):
    """The level every STEP over a 20 ms window, in dB, and where it is quiet against
    the clip's own noise floor."""
    n = int(STEP * RATE)
    frames = pcm[: len(pcm) // n * n].reshape(-1, n)
    level = 10 * np.log10(np.convolve((frames ** 2).mean(axis=1), np.ones(4) / 4, "same") + 1e-12)
    return level, level < max(np.percentile(level, 5) + 12, -50)


def pauses(level, quiet, words):
    """The quiet stretch before each word and after the last, in seconds: the longest
    quiet run between the two words, else the quietest point there."""
    end = len(level) * STEP
    out = []
    for i in range(len(words) + 1):
        lo = words[i - 1]["end"] if i else 0.0
        hi = words[i]["start"] if i < len(words) else end
        if out:
            lo = max(lo, out[-1][1])
        # Words that run together, or overlap by a letter's width: look a little either
        # side of where they meet.
        if hi - lo < 0.02:
            mid = (lo + hi) / 2
            lo, hi = max(mid - 0.02, out[-1][1] if out else 0.0), mid + 0.02
        a, b = int(lo / STEP), max(int(lo / STEP) + 1, int(hi / STEP))
        best, run, start = (0, 0), 0, 0
        for k, v in enumerate(quiet[a:b]):
            run = run + 1 if v else 0
            if run == 1:
                start = k
            if run > best[1] - best[0]:
                best = (start, k + 1)
        if best[1] > best[0]:
            out.append([round((a + best[0]) * STEP, 3), round((a + best[1]) * STEP, 3)])
        else:
            k = a + int(np.argmin(level[a:b]))
            out.append([round(k * STEP, 3), round(k * STEP, 3)])
    return out


# Who speaks (speaker diarization): SpeechBrain's ECAPA
# voice embeddings (trained on VoxCeleb; Apache-2.0, no account or token), downloaded
# once into the models folder, on the GPU if there is one. A clip's speech is cut into
# short windows, each window's voice is embedded, and the windows are grouped by how alike
# they sound, so the number of speakers comes out of the grouping. Speakers are per clip:
# the same voice in two clips is two clips' Speaker 1s.
SPEAKER_MODEL = "speechbrain/spkrec-ecapa-voxceleb"
WINDOW = 1.5  # seconds of speech per voice embedding
HOP = 0.75  # seconds between windows: each word is heard in about two
BREAK = 0.3  # a pause this long between words ends a stretch of speech; windows never span one
SHORTEST = 0.5  # a stretch shorter than this is heard in a window this long round its middle
SAME_VOICE = 0.65  # windows (and groups) closer than this in cosine distance are one voice
LEAST_SPEECH = 0.04  # a voice heard less than this part of the speech, or under LEAST_SECONDS,
LEAST_SECONDS = 2.0  # is folded into the nearest one: a cough, a laugh, a window across a turn
TURN_WORDS = 2  # the words each side of a turn heard again on their own, to place it


def voice_model():
    """SpeechBrain's ECAPA speaker encoder, from the models folder (downloaded the first
    time), on the GPU if there is one: (model, device). Loaded once a process."""
    if "voice" not in LOADED:
        stage(TX.tr("loading the voice model"))
        LOADED["voice"] = load_voice_model()
    return LOADED["voice"]


def load_voice_model():
    import torch
    from huggingface_hub import snapshot_download
    try:
        from speechbrain.inference.speaker import EncoderClassifier
    except ImportError:
        raise RuntimeError(TX.tr("SpeechBrain isn't in the transcriber's venv: install it there (pip install speechbrain) to find speakers")) from None

    where = os.path.join(MODELS, "speechbrain", SPEAKER_MODEL.split("/")[-1])
    if not os.path.exists(os.path.join(where, "embedding_model.ckpt")):
        snapshot_download(SPEAKER_MODEL, local_dir=where)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    # Loaded from the folder (its pretrained_path pointed there), so nothing is fetched
    # again and no network is needed once it is downloaded.
    return EncoderClassifier.from_hparams(source=where, savedir=where, run_opts={"device": dev}, overrides={"pretrained_path": where}), dev


def stretches(words):
    """The stretches of speech, [start, end] in seconds: the words (said ones; all if none
    is) run together where the pause between them is under BREAK."""
    ws = [w for w in words if not w.get("removed")] or words
    out = []
    for w in sorted(ws, key=lambda w: w["start"]):
        a, b = w["start"], max(w["end"], w["start"] + 0.02)
        if out and a - out[-1][1] < BREAK:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def windows(spans, length):
    """Windows (start, end) over the stretches: WINDOW long, HOP apart, the last ending
    with its stretch; a stretch no longer than WINDOW is one window (at least SHORTEST,
    kept within the file's `length` seconds)."""
    out = []
    for a, b in spans:
        if b - a <= WINDOW:
            if b - a < SHORTEST:
                mid = (a + b) / 2
                a, b = max(0.0, mid - SHORTEST / 2), min(length, mid + SHORTEST / 2)
            out.append((a, b))
            continue
        t = a
        while t + WINDOW < b:
            out.append((t, t + WINDOW))
            t += HOP
        out.append((b - WINDOW, b))
    return out


def capped(a, b):
    """A span no longer than WINDOW: one longer keeps its middle WINDOW. A word whisper or
    the aligner stretched over a long silence (21 s) would otherwise
    make a batch of that length and run the card out of memory."""
    if b - a <= WINDOW:
        return a, b
    mid = (a + b) / 2
    return mid - WINDOW / 2, mid + WINDOW / 2


def embed(pcm, wins, model, dev):
    """Each window's voice, as a unit-length vector. 64 windows a batch; a batch the card
    hasn't room for is halved until it has (one window alone that still doesn't fit is a
    real failure)."""
    import torch

    def encode(part):
        most = max(len(x) for x in part)
        batch = np.zeros((len(part), most), np.float32)
        for n, x in enumerate(part):
            batch[n, :len(x)] = x
        lens = torch.tensor([len(x) / most for x in part], dtype=torch.float32)
        try:
            with torch.inference_mode():
                e = model.encode_batch(torch.from_numpy(batch).to(dev), lens.to(dev))
            return e.squeeze(1).float().cpu().numpy()
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if len(part) == 1:
                raise
            half = len(part) // 2
            return np.concatenate([encode(part[:half]), encode(part[half:])])

    out = []
    for k in range(0, len(wins), 64):
        part = []
        for a, b in wins[k:k + 64]:
            a, b = capped(a, b)
            part.append(pcm[max(0, int(a * RATE)):max(int(a * RATE) + 1, int(b * RATE))])
        out.append(encode(part))
    e = np.concatenate(out)
    return e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-9)


def group(e, seconds):
    """A voice for each window: average-linkage clustering on cosine distance, cut at
    SAME_VOICE, so the count is found, not given. Voices heard too little are then folded
    into the nearest, and every window goes to the voice it is nearest (three times over),
    which tidies windows that straddle a turn. (The voices, numbered from 0; their centers.)"""
    from scipy.cluster.hierarchy import fcluster, linkage

    if len(e) < 2:
        return np.zeros(len(e), int), e[:1]
    labels = fcluster(linkage(e, method="average", metric="cosine"), t=SAME_VOICE, criterion="distance") - 1
    total = seconds.sum()
    for _ in range(3):
        ids = np.unique(labels)
        heard = np.array([seconds[labels == k].sum() for k in ids])
        keep = ids[(heard >= LEAST_SPEECH * total) & (heard >= min(LEAST_SECONDS, 0.5 * total))]
        if len(keep) == 0:
            keep = ids[[int(np.argmax(heard))]]
        centres = np.stack([e[labels == k].mean(axis=0) for k in keep])
        centres /= np.maximum(np.linalg.norm(centres, axis=1, keepdims=True), 1e-9)
        labels = keep[np.argmax(e @ centres.T, axis=1)]
    return np.searchsorted(keep, labels), centres


def find_speakers(pcm, words, model=None):
    """Give each word a speaker, words[i]["speaker"], numbered in the order the voices are
    first heard. Returns the speakers, [{"name": "Speaker 1"}, ...]."""
    if not words:
        return []
    model = model or voice_model()
    stage(TX.tr("finding who speaks"))
    length = len(pcm) / RATE
    wins = windows(stretches(words), length)
    voices, centres = group(embed(pcm, wins, *model), np.array([b - a for a, b in wins]))
    starts = np.array([a for a, _ in wins])
    ends = np.array([b for _, b in wins])
    mids = (starts + ends) / 2
    for w in words:
        a, b = w["start"], max(w["end"], w["start"] + 0.02)
        # The voice of the windows it is heard in, by how much of the word each holds;
        # one in no window (a word taken out, between stretches) takes the nearest's.
        over = np.clip(np.minimum(ends, b) - np.maximum(starts, a), 0, None)
        if over.sum() > 0:
            score = {}
            for k in np.nonzero(over)[0]:
                score[int(voices[k])] = score.get(int(voices[k]), 0) + over[k]
            w["speaker"] = max(score, key=score.get)
        else:
            w["speaker"] = int(voices[int(np.argmin(np.abs(mids - (a + b) / 2)))])
    # A window across a turn blurs it by a word or two: the words either side of each
    # turn are heard again on their own and go to the voice they are nearest.
    near = sorted({k for i in range(1, len(words)) if words[i]["speaker"] != words[i - 1]["speaker"]
                   for k in range(i - TURN_WORDS, i + TURN_WORDS) if 0 <= k < len(words)})
    if near and len(centres) > 1:
        spans = []
        for k in near:
            a, b = words[k]["start"], max(words[k]["end"], words[k]["start"] + 0.02)
            if b - a < SHORTEST:
                mid = (a + b) / 2
                a, b = max(0.0, mid - SHORTEST / 2), min(length, mid + SHORTEST / 2)
            spans.append((a, b))
        for k, h in zip(near, embed(pcm, spans, *model) @ centres.T):
            words[k]["speaker"] = int(np.argmax(h))
    smooth(words)
    order = {}
    for w in sorted(words, key=lambda w: w["start"]):
        order.setdefault(w["speaker"], len(order))
    for w in words:
        w["speaker"] = order[w["speaker"]]
    return [{"name": f"Speaker {n + 1}"} for n in range(len(order))]  # not text: kept in the transcript, and the engine names an unnamed speaker the same way


def smooth(words):
    """A single word given to another voice between two of one speaker's, with no pause
    either side to part them, is that speaker's: a window's blur, not a turn."""
    for i in range(1, len(words) - 1):
        a, w, b = words[i - 1], words[i], words[i + 1]
        if a["speaker"] == b["speaker"] != w["speaker"] and w["start"] - a["end"] < BREAK and b["start"] - w["end"] < BREAK:
            w["speaker"] = a["speaker"]


def speakers_only(media, existing, out, sound=None):
    """Find who speaks in a transcript already made (`existing`), the words and every fix
    kept as they are: only the speakers are added (or found again). Written to `out`."""
    with open(existing, encoding="utf-8") as f:
        tr = json.load(f)
    pcm = audio(media, sound)
    progress(0.1)
    t0 = time.perf_counter()
    tr["speakers"] = find_speakers(pcm, tr["words"])
    tr["diarized"] = {"model": SPEAKER_MODEL, "window": WINDOW, "threshold": SAME_VOICE}
    progress(0.95)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(tr, f, indent=1)
    print(f"{out}: {len(tr['speakers'])} speakers in {len(tr['words'])} words; found in {time.perf_counter() - t0:.1f} s")


def transcribe(media, out, model="large-v3", language=None, no_speakers=False, sound=None):
    """Hear the words of `media`, place them, find who speaks: its transcript, to `out`.
    `language` a code ("en"), or None or "auto" for whisper to guess it."""
    if language == "auto":
        language = None
    t0 = time.perf_counter()
    pcm = audio(media, sound)
    sentences, info = hear(pcm, model, language)
    t1 = time.perf_counter()
    words = align(pcm, sentences, info.language)
    t2 = time.perf_counter()
    speakers = None
    if not no_speakers:
        # The words are kept whatever happens here: a transcriber set up before speakers
        # (no SpeechBrain in its venv) still transcribes, and Find speakers adds them later.
        try:
            speakers = find_speakers(pcm, words)
        except Exception as e:  # noqa: BLE001
            for w in words:
                w.pop("speaker", None)
            print(f"speakers not found: {e}", file=sys.stderr)
    t3 = time.perf_counter()
    level, quiet = levels(pcm)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        db = base64.b64encode(np.clip(np.round(level), -127, 0).astype(np.int8).tobytes()).decode()
        tr = {"media": os.path.abspath(media), "model": model, "language": info.language,
              "aligner": ALIGNER if info.language in ALIGN_LANGUAGES else None, "words": words,
              "sentences": sentence_spans(sentences),
              "pauses": pauses(level, quiet, words), "levels": {"step": STEP, "db": db}}
        if speakers is not None:
            tr["speakers"] = speakers
            tr["diarized"] = {"model": SPEAKER_MODEL, "window": WINDOW, "threshold": SAME_VOICE}
        json.dump(tr, f, indent=1)
    unplaced = sum(not w["aligned"] for w in words)
    print(f"{out}: {len(words)} words of {info.duration:.1f} s; heard in {t1 - t0:.1f} s, aligned in {t2 - t1:.1f} s"
          + (f", {len(speakers)} speakers found in {t3 - t2:.1f} s" if speakers is not None else "")
          + (f"; {unplaced} words not aligned" if unplaced else ""), file=sys.stderr)


def free_card():
    """What PyTorch holds on the card but isn't using, given back after each job, so the
    next (whisper's own memory beside it) has the room: the models stay loaded."""
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


def serve(model, language, no_speakers):
    """Jobs from stdin, a line of JSON each, until it closes (see the top)."""
    global PROGRESS
    PROGRESS = True
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            j = json.loads(line)
            if j.get("speakers_only"):
                speakers_only(j["media"], j["speakers_only"], j["out"], j.get("sound"))
            else:
                transcribe(j["media"], j["out"], j.get("model") or model, j.get("language") or language, no_speakers, j.get("sound"))
            print("job done", flush=True)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc(file=sys.stderr)  # for the engine's log: where it went wrong
            why = str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__
            if isinstance(e, subprocess.CalledProcessError):
                why = (e.stderr or b"").decode(errors="replace").strip().splitlines()[-1:] or [TX.tr("ffmpeg could not read its sound")]
                why = why[0]
            if "out of memory" in why.lower():
                why = TX.tr("the graphics card ran out of memory (other programs using it, or a very long take): try it again")
            print(f"job failed {why}", flush=True)
        finally:
            free_card()


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    ap = argparse.ArgumentParser()
    ap.add_argument("media", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--model", default="large-v3")
    # Whisper guesses the language when none is given, and on a clip of a few seconds can
    # guess wrong and hear nothing; $EDITBRAIN_TRANSCRIBE_LANGUAGE ("en") gives it instead.
    ap.add_argument("--language", default=os.environ.get("EDITBRAIN_TRANSCRIBE_LANGUAGE") or None)
    ap.add_argument("--progress", action="store_true", help='print "progress <0 to 1>" lines as it goes')
    ap.add_argument("--speakers-only", metavar="TRANSCRIPT",
                    help="add speakers to this transcript, its words and fixes kept, without hearing the words again")
    ap.add_argument("--no-speakers", action="store_true", help="the words only: don't find who speaks")
    ap.add_argument("--serve", action="store_true", help="jobs as lines of JSON on stdin, the models kept loaded")
    a = ap.parse_args()
    if a.serve:
        serve(a.model, a.language, a.no_speakers)
        return
    if not (a.media and a.out):
        ap.error("media and out are needed (or --serve)")  # not text: for whoever runs it by hand
    global PROGRESS
    PROGRESS = a.progress
    if a.speakers_only:
        try:
            speakers_only(a.media, a.speakers_only, a.out)
        except RuntimeError as e:
            sys.exit(str(e))
        return
    transcribe(a.media, a.out, a.model, a.language, a.no_speakers)


if __name__ == "__main__":
    main()
