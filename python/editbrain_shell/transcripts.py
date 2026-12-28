"""Transcripts, for what shows words: asked of the engine (GetTranscript), which reads
them from their libraries on a thread of its own, and kept here until they change.

    tr = transcripts.of(engine, item["plays"]["media"])
    at = transcripts.at(tr, seconds)   # {"word": i or None, "sentence": (first, last)}

A media key is "<library>#<media id>". Each transcript kept has the stamp the engine gave
with it; asked again with the stamp, the engine answers "same" while the file has not
changed, and nothing is read or sent. `of` and `many` ask each time, so what they give is
the transcript as it is now. `glance` is for what follows the pointer (a word tip): it
gives what is kept at once, and has it looked at again on a thread of this module's own,
no more than once a second for each file.

Words are fixed in the transcript itself, so every project using the take sees the fix:
a word taken out (noise, or words whisper made up in a quiet stretch) keeps its place
with "removed": true, and nothing reads it as said; a word typed over keeps what whisper
heard as "was"; a word Find suspect words points out has "suspect": why. Who speaks is
kept there too: "speakers", [{"name"}], and each word's "speaker", its index in that
list. The engine makes every change (Engine.fix_words and the methods beside it).
"""

import bisect
import html
import queue
import threading
import time

from editbrain import text as TX

FRESH_S = 1.0  # a transcript glanced at is looked at again no sooner

_lock = threading.Lock()
_kept = {}  # media key: (stamp, transcript or None)
_looked = {}  # media key: when the engine was last asked about it
_todo = queue.Queue()  # (engine's socket path, media key): to look at again, off the caller's thread
_worker = None


def _take(rows):
    """The engine's answers kept: {media: transcript or None}."""
    out = {}
    now = time.monotonic()
    with _lock:
        for r in rows:
            media = r["media"]
            if not r.get("same"):
                tr = r.get("transcript")
                if tr is not None:
                    tr["_starts"] = [w["start"] for w in tr["words"]]
                    if not tr.get("sentences"):  # written before sentences were kept: one, the whole
                        tr["sentences"] = [[0, len(tr["words"]) - 1]] if tr["words"] else []
                _kept[media] = (r.get("stamp") or "", tr)
            _looked[media] = now
            out[media] = _kept[media][1] if media in _kept else None
    return out


def many(engine, media):
    """The transcripts of media keys `media` as they are now, {key: transcript or None
    (none there, or one made from another file)}: one question to the engine, which
    reads only those changed since they were last given."""
    media = [m for m in dict.fromkeys(media) if m]
    if not media:
        return {}
    with _lock:
        stamps = [_kept.get(m, ("", None))[0] for m in media]
    try:
        return _take(engine.transcripts(media, stamps=stamps))
    except Exception:  # noqa: BLE001  (no engine: no transcripts)
        return {m: None for m in media}


def of(engine, media):
    """The transcript of media key `media` as it is now, or None."""
    return many(engine, [media]).get(media) if media else None


def glance(engine, media):
    """The transcript of `media` as last kept, at once: for a tip that follows the
    pointer. One never asked for is asked for now; one kept is looked at again on a
    thread of its own, once a second at most, so a change shows at the next glance."""
    if not media:
        return None
    with _lock:
        looked, kept = _looked.get(media), _kept.get(media)
    if looked is None or kept is None:
        return of(engine, media)
    if time.monotonic() - looked > FRESH_S and getattr(engine, "path", None):
        with _lock:
            _looked[media] = time.monotonic()
        _todo.put((engine.path, media))
        _start()
    return kept[1]


def changed():
    """Transcripts were changed from here (a word fixed, a speaker named): the next
    glance at each asks the engine first."""
    with _lock:
        _looked.clear()


def _start():
    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_look_again, daemon=True, name="transcripts")
        _worker.start()


def _look_again():
    """Transcripts glanced at, asked about again with an Engine of this thread's own."""
    from editbrain.client import Engine
    engines = {}
    while True:
        path, media = _todo.get()
        batch = {media}
        try:
            while True:
                p, m = _todo.get_nowait()
                if p == path:
                    batch.add(m)
        except queue.Empty:
            pass
        try:
            if path not in engines:
                engines[path] = Engine(path)
            many(engines[path], sorted(batch))
        except Exception:  # noqa: BLE001  (the engine gone: asked again at the next glance)
            engines.pop(path, None)


def said(w):
    """Whether a word counts as said: not taken out."""
    return not w.get("removed")


def speakers(tr):
    """The names of the voices found in a transcript, by index ([] if none were)."""
    return [s.get("name") or TX.tr("Speaker {n}", n=k + 1) for k, s in enumerate((tr or {}).get("speakers") or [])]


def speaker(tr, i):
    """Who says word `i`: (index, name), or None if no speakers were found."""
    k = tr["words"][i].get("speaker")
    names = speakers(tr)
    return (k, names[k]) if isinstance(k, int) and 0 <= k < len(names) else None


def at(tr, seconds, near=0.25):
    """The word spoken at `seconds` in the file's sound (or within `near` of it), and the
    sentence it is in or nearest: {"word": index or None, "sentence": (first, last) or
    None}: which word a pointer is over."""
    ws = tr["words"]
    if not ws:
        return {"word": None, "sentence": None}
    n = bisect.bisect_right(tr["_starts"], seconds) - 1
    word = None
    for k in (n, n + 1):
        if 0 <= k < len(ws) and said(ws[k]) and ws[k]["start"] - near <= seconds <= ws[k]["end"] + near:
            if word is None or abs((ws[k]["start"] + ws[k]["end"]) / 2 - seconds) < abs((ws[word]["start"] + ws[word]["end"]) / 2 - seconds):
                word = k
    pivot = word if word is not None else max(n, 0)
    if word is None and not said(ws[pivot]):
        return {"word": None, "sentence": None}
    sentence = next((tuple(s) for s in tr["sentences"] if s[0] <= pivot <= s[1]), None)
    if word is None and sentence is not None:
        a, b = sentence
        if not (ws[a]["start"] - near <= seconds <= ws[b]["end"] + near):
            sentence = None  # between sentences, in a pause: nothing is being said
    return {"word": word, "sentence": sentence}


def sentence_text(tr, sentence, word=None, mark=("<b>", "</b>")):
    """The sentence's words as rich text (escaped), the word `word` marked."""
    a, b = sentence
    return " ".join(f"{mark[0]}{html.escape(w['text'])}{mark[1]}" if k == word else html.escape(w["text"])
                    for k, w in enumerate(tr["words"][a:b + 1], a) if said(w))
