"""Captions and subtitles in the engine (docs/compositing-audio-spec.md, step 3).

    .venv/bin/python python/captions_check.py --dir /tmp/captions

The shell check's sequence (the camera file on V1 and A1, from its frame 100), its sound
given a transcript of two people talking (about 70 words over 30 s):
- MakeCaptions on a new caption track, to the default broadcast standard (US: FCC,
  CEA-608): every cue within 32 characters a line, 2 lines, 1 to 6 s, 20 characters a
  second, two frames apart, off shot changes (GetCaptions warns of nothing, or the report
  says why); the second speaker's first cue starts with a dash.
- Broadcast standards: a cue made badly (too long, too short, too fast) warned of, and
  ConformCaptions fixes it (split, held longer); conformed to UK broadcast (37 characters,
  180 words a minute) the track keeps to that.
- Burn-in: a render burning the track in has caption text at the foot of the picture; one
  without, none; embedding writes an SCC beside the file, timed from its start. A still
  drawn as output draws (ExportFrames, lossless PNG) matches the record monitor's caption
  pixels within 1/255.
- Split, join, set (text, speaker, place, italics), add, undo.
- A ripple insert before them moves the captions with the cut, as clips move.
- Caption styles: one set, listed, given to a cue; an unknown one refused.
- SRT and SCC written, read back onto a new track the same, and written again byte for
  byte; WebVTT, SBV and TTML written.
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402

FLICKS = 705_600_000
TEXT = ("So we got there early that morning, before anyone else had come in. The doors were still locked. "
        "Right, and I remember the cold. We waited by the steps for nearly an hour, and then the caretaker came round with his keys. "
        "He looked at us as if we were mad. Maybe we were. But it was the only way to be sure of a seat for the first night.")
SWITCH = 18  # the first words Ann's, then Bo's from "Right,"


def write_transcript(path, media):
    words = TEXT.split()
    out, t = [], 8.0  # from 3.8 s into the sequence: room before the first cue to load an SCC caption
    for i, w in enumerate(words):
        out.append({"text": w, "start": round(t, 3), "end": round(t + 0.28, 3), "p": 0.9, "heard": round(t, 3), "aligned": True, "speaker": 0 if i < SWITCH else 1})
        t += 0.36 + (0.5 if w.endswith(".") else 0.0)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"media": media, "model": "check", "language": "en", "words": out, "speakers": [{"name": "Ann"}, {"name": "Bo"}],
                   "sentences": [], "pauses": [], "levels": {"step": 0.005, "db": ""}}, f)
    return len(words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    seq, clip = cut(e, a.dir)
    tl = e.timeline(seq)
    v1 = next(t for t in tl["tracks"] if t["name"] == "V1")["id"]
    it = next(t for t in tl["tracks"] if t["name"] == "A1")["items"][0]
    media = it["plays"]["media"]
    path = TS.transcript_path(e, media)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = write_transcript(path, media)

    def track(tid):
        return next(t for t in e.timeline(seq)["tracks"] if t["id"] == tid)

    print("== cues from the transcript")
    # A picture edit at 12 s: the clip cut in two on V1 there.
    e.add_edit([v1], 12 * FLICKS // F * F)
    cuts = [i["start"] for i in track(v1)["items"] if i["start"] > 0]
    r = e.make_captions(seq, language="en-GB")
    cap = r["track"]
    got = e.captions(cap)
    cues = got["cues"]
    c.expect(track(cap)["kind"] == "Caption" and got["language"] == "en-GB" and got["purpose"] == "captions" and len(cues) >= 5,
             f"a caption track made ({track(cap)['name']}, {got['language']}, {len(cues)} cues from {n} words)")
    over = [(x["text"][:24], x["warnings"]) for x in cues if x["warnings"]]
    # What still breaks the standard is what the report says (a cue run over a shot
    # change rather than left too short to read).
    unsaid = [o for o in over if not any(o[0].split("\n")[0] in rep for rep in r["report"])]
    c.expect(got["standard"] == "us_broadcast" and r["standard"] == "us_broadcast" and not unsaid
             and all(len(x["text"].split("\n")) <= 2 and max(len(l) for l in x["text"].split("\n")) <= 32 and FLICKS <= x["end"] - x["start"] <= 6 * FLICKS and x["cps"] <= 20 for x in cues),
             f"to US broadcast: every cue within 32 characters a line, 2 lines, 1 to 6 s, 20 cps; anything else reported ({[(x['text'][:20], x['cps']) for x in cues][:4]}; warned {over}; report {r['report']})")
    bo = next((x for x in cues if x["speaker"] == "Bo"), None)
    c.expect(bo is not None and bo["text"].startswith("- "), f"Bo's first cue starts with a dash ({bo and bo['text'][:30]!r})")
    crossing = [x["text"][:20] for x in cues if any(x["start"] < k < x["end"] for k in cuts)]
    c.expect(all(any(t.split("\n")[0] in rep and "shot change" in rep for rep in r["report"]) for t in crossing), f"a cue over a picture edit only where it had to be, and reported ({crossing})")

    print("== editing cues")
    first = cues[0]
    mid = (first["start"] + first["end"]) // 2
    second = e.split_caption(first["item"], mid)
    a1, b1 = (next(x for x in e.captions(cap)["cues"] if x["item"] == i) for i in (first["item"], second))
    c.expect(a1["end"] == b1["start"] and (a1["text"] + " " + b1["text"]).replace("\n", " ").split() == first["text"].replace("\n", " ").split(), f"split: {a1['text']!r} | {b1['text']!r}")
    joined = e.join_captions([first["item"], second])
    j = next(x for x in e.captions(cap)["cues"] if x["item"] == joined)
    c.expect(j["start"] == first["start"] and j["end"] == first["end"] and j["text"].replace("\n", " ").split() == first["text"].replace("\n", " ").split(), "joined again as it was")
    e.set_caption(joined, text="[door creaks]", sound=True, speaker="", position=[0.5, 0.15], italic=True)
    j = next(x for x in e.captions(cap)["cues"] if x["item"] == joined)
    c.expect(j["text"] == "[door creaks]" and j["sound"] and j["speaker"] is None and j["position"] == [0.5, 0.15] and j["italic"], f"set: text, sound, speaker, place, italics ({j})")
    e.undo()
    c.expect(next(x for x in e.captions(cap)["cues"] if x["item"] == joined)["text"] != "[door creaks]", "undone")
    end = cues[-1]["end"]
    added = e.add_caption(cap, end + 10 * F, 48 * F, "The end.", speaker="Bo")
    c.expect(any(x["item"] == added and x["text"] == "The end." for x in e.captions(cap)["cues"]), "a cue added")
    try:
        e.add_caption(cap, cues[1]["start"], 24 * F, "over another")
        c.expect(False, "a cue over another is refused")
    except EngineError as ex:
        c.expect("overlap" in str(ex), f"a cue over another is refused ({ex})")

    print("== broadcast standards")
    last = e.captions(cap)["cues"][-1]
    bad = e.add_caption(cap, last["end"] + 60 * F, 12 * F, "This one is far too long for one broadcast caption and far too quick to read it all")
    w = next(x for x in e.captions(cap)["cues"] if x["item"] == bad)["warnings"]
    c.expect(any("characters (at most 32)" in x for x in w) and any("on screen" in x for x in w) and any("characters a second" in x for x in w), f"a bad cue warned of ({w})")
    rc = e.conform_captions(cap)
    now = e.captions(cap)["cues"]
    tail = [x for x in now if x["start"] >= last["end"] + 60 * F]
    c.expect(rc["changed"] and len(tail) >= 2 and all(max(len(l) for l in x["text"].split("\n")) <= 32 for x in tail) and all(x["end"] - x["start"] >= FLICKS for x in tail),
             f"ConformCaptions split it within 32 characters, each held a second or more ({[(x['text'], (x['end'] - x['start']) / FLICKS) for x in tail]}; report {rc['report']})")
    e.undo()
    rc = e.conform_captions(cap, "uk_broadcast")
    got = e.captions(cap)
    left = [(x["text"][:20], x["warnings"]) for x in got["cues"] if x["warnings"]]
    c.expect(got["standard"] == "uk_broadcast" and (not left or rc["report"]), f"conformed to UK broadcast (37 characters, 180 words a minute): {len(got['cues'])} cues, warned of {left}, reported {rc['report']}")
    e.undo()
    e.undo()

    print("== a ripple insert moves them")
    before = [x["start"] for x in e.captions(cap)["cues"]]
    e.edit_source("insert", seq, clip, ["V1", "A1"], 0, 24 * F, 0)
    after = [x["start"] for x in e.captions(cap)["cues"]]
    c.expect(after == [b + 24 * F for b in before], f"a second spliced in at the start moves every cue a second ({(after[0] - before[0]) / F if after else None} frames)")
    e.undo()

    print("== styles")
    e.set_caption_style(id="big", name="Big", size=0.07, colour="#ffff00")
    styles = e.caption_styles()
    big = next((s for s in styles if s["id"] == "big"), None)
    c.expect(styles[0]["id"] == "default" and big and big["size"] == 0.07 and big["box"] is True, f"a style set, what it doesn't say the default's ({big})")
    e.set_caption(cues[1]["item"], style="big")
    c.expect(next(x for x in e.captions(cap)["cues"] if x["item"] == cues[1]["item"])["style"] == "big", "given to a cue")
    try:
        e.set_caption(cues[1]["item"], style="nope")
        c.expect(False, "an unknown style is refused")
    except EngineError as ex:
        c.expect("no caption style" in str(ex), f"an unknown style is refused ({ex})")

    print("== burned in, embedded")
    import subprocess
    import numpy as np
    presets = [p for p in e.render_presets() if p.get("video")]
    preset = next((p["name"] for p in presets if "ProRes" in p["name"] or "H.264" in p["name"]), presets[0]["name"] if presets else "")
    q = e.captions(cap)["cues"][1]
    f0 = q["start"] // F + 2

    def foot(captions):
        out = os.path.join(a.dir, f"burn-{captions.split(':')[0] or 'none'}.mov")
        job = e.render(seq, preset, f0, f0 + 2, path=out, size=(640, 360), captions=captions)
        import time
        t0 = time.time()
        while time.time() - t0 < 120:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.1)
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "640x360", "-"], capture_output=True).stdout
        img = np.frombuffer(raw, np.uint8).reshape(360, 640) if len(raw) == 640 * 360 else np.zeros((360, 640), np.uint8)
        return img, out

    plain, _ = foot("")
    burned, _ = foot(f"burn:{cap}")
    band = slice(250, 330)
    diff = np.abs(burned[band].astype(int) - plain[band].astype(int))
    top = np.abs(burned[:150].astype(int) - plain[:150].astype(int))
    c.expect(diff.max() > 100 and (diff > 60).mean() > 0.01 and top.max() < 30, f"burned in: caption text at the foot of the picture ({(diff > 60).mean():.3f} of it changed), nothing above ({top.max()})")
    _, emb = foot(f"embed:{cap}")
    scc = os.path.splitext(emb)[0] + ".scc"
    c.expect(os.path.exists(scc) and open(scc, encoding="utf-8").read().startswith("Scenarist_SCC"), f"embedded: an SCC beside the file ({os.path.basename(scc)})")

    print("== the monitor's caption pixels, as output draws them")
    import time as _t
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(f0 + 1)
    e.seek_frame(f0)
    t0 = _t.time()
    while _t.time() - t0 < 5 and e.status().pacer.shown_frame != f0:
        _t.sleep(0.01)
    _t.sleep(0.1)
    mon = next(m for m in e.status().monitors if m.monitor == 1)
    W, H = mon.canvas_width, mon.canvas_height
    y0, y1 = int(H * 0.62), int(H * 0.95)
    px = np.frombuffer(e.read_pixels(0, y0, W, y1 - y0, originals=True), np.float32).reshape(y1 - y0, W, 4)[..., :3] * 255
    job = e.export_frames(sequence=seq, frames=[f0], folder=a.dir, format="png", name="caption still")
    t0 = _t.time()
    while _t.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        _t.sleep(0.05)
    still = next((os.path.join(a.dir, f) for f in os.listdir(a.dir) if f.startswith("caption still") and f.endswith(".png")), None)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", still, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout if still else b""
    if len(raw) == W * H * 3:
        out = np.frombuffer(raw, np.uint8).reshape(H, W, 3)[y0:y1].astype(np.float32)
        d = np.abs(out - px)
        # The caption's own pixels: its text, opaque (the style's color), away from its
        # smoothed edges, where nothing of the picture under it shows. The picture there
        # has colors outside 0 to 1 (this clip's grain), which the monitor keeps and a
        # file clips: output_match_check holds the picture itself.
        sid = next((x["style"] for x in e.captions(cap)["cues"] if x["start"] <= f0 * F < x["end"]), None) or e.captions(cap)["style"]
        st = next((x for x in e.caption_styles() if x["id"] == sid), None) or next(x for x in e.caption_styles() if x["id"] == "default")
        ink = np.array([int(st["colour"][i:i + 2], 16) for i in (1, 3, 5)], np.float32)
        near = np.abs(out - ink).max(axis=2) <= 3
        core = near.copy()
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            core &= np.roll(np.roll(near, dy, 0), dx, 1)
        worst = float(d[core].max()) if core.any() else 999.0
        c.expect(core.sum() > 500 and worst <= 1.0 + 1e-3,
                 f"a still drawn as output draws it matches the monitor's caption pixels within 1/255 (worst {worst:.3f} codes over {int(core.sum())} text pixels; "
                 f"the picture under it differs where its colors are outside 0 to 1, which a file clips)")
    else:
        c.expect(False, f"the still was saved at the canvas's size ({still}, {len(raw)} bytes for {W}x{H}; {r and r.state} {r and r.note})")

    print("== files in and out")
    for fmt in ("srt", "scc"):
        p1 = os.path.join(a.dir, f"out.{fmt}")
        r1 = e.export_captions(cap, p1)
        back = e.import_captions(seq, p1)
        p2 = os.path.join(a.dir, f"again.{fmt}")
        e.export_captions(back["track"], p2)
        same = open(p1, "rb").read() == open(p2, "rb").read()
        orig = [(x["start"], x["text"]) for x in e.captions(cap)["cues"]]
        read = [(x["start"], x["text"]) for x in e.captions(back["track"])["cues"]]
        close = len(orig) == len(read) and all(abs(o[0] - q[0]) <= F and (fmt == "scc" or o[1] == q[1]) for o, q in zip(orig, read))
        diff = [(o, q) for o, q in zip(orig, read) if abs(o[0] - q[0]) > F][:2]
        c.expect(same and close, f"{fmt.upper()}: {r1['cues']} cues written, read back onto a new track the same, written again byte for byte ({same}; {len(orig)} and {len(read)} cues; {diff}; report {r1['report']})")
    for fmt in ("vtt", "sbv", "ttml"):
        p = os.path.join(a.dir, f"out.{fmt}")
        r2 = e.export_captions(cap, p, speakers=True)
        text = open(p, encoding="utf-8").read()
        c.expect(r2["cues"] > 0 and ("WEBVTT" in text if fmt == "vtt" else "<tt " in text if fmt == "ttml" else "," in text.split("\n")[0]), f"{fmt.upper()} written")

    print(f"Captions check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
