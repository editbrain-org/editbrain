"""Cut a sequence by its text: lay the speech clip from scripts/speech_media.sh in, show
what is said, cut or lift phrases out by their words, and show what is said now.

    .venv/bin/python python/text_cut.py --library <m5 lib> --cut "nobody should hear" --lift "lazy"

--verify builds the cut sound from the timeline with ffmpeg and transcribes it again
(needs the tools venv, see scripts/speech_media.sh), so what is heard is checked, not
just what the timeline says. --play opens the viewer for a listen.

It starts the engine if none is running and stops it again at the end. The project is
written to --project (by default a fresh text_cut.ebproj in the library's parent).
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time

from m5_view import by_name, start_engine  # also puts editbrain_api on the path
from editbrain import runtime  # noqa: E402
from editbrain import registry  # noqa: E402
from editbrain.client import FLICKS_PER_SAMPLE, FLICKS_PER_SECOND, frame_flicks, media_key, test_media  # noqa: E402

RATE = (24000, 1001)
F = frame_flicks(RATE)
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.environ.get("EDITBRAIN_TOOLS") or test_media("tools")


def build(e, lib, path):
    """A sequence with the speech clip on V1 and A1, from the start of the clip to the
    end."""
    for ext in ("", "-wal", "-shm"):
        try:
            os.remove(path + ext)
        except FileNotFoundError:
            pass
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    speech = by_name(e.list_media(lib))["speech"]
    seq = e.add_sequence("text cut", RATE)
    e.add_track(seq, "video", "V1")
    e.add_track(seq, "audio", "A1")
    e.edit_source("insert", seq, media_key(lib, speech.id), ["V1", "A1"], 0, speech.frames * F, 0)
    return seq


def render(e, seq, track, out, fade_ms=None):
    """The track's sound as it plays, built by ffmpeg straight from the source files: a
    check that does not go through the engine's own playback. Joins get the engine's
    fades (fade_ms, by default what the engine is set to): sin² ramps centered on each
    edge that cuts into material, reaching into the material beyond it."""
    if fade_ms is None:
        fade_ms = e.status().join_fade_ms
    h = round(fade_ms * 48) // 2 / 48000  # half a fade, seconds, a whole number of samples
    t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)
    srcs, chain, labels = {}, [], []
    for n, i in enumerate(t["items"]):
        lib, _, mid = i["plays"]["media"].rpartition("#")
        with open(os.path.join(lib, "transcripts", f"{mid}.json"), encoding="utf-8") as f:
            src = json.load(f)["media"]
        k = srcs.setdefault(src, len(srcs))
        s = (i["source_in"] + i["slip"] * FLICKS_PER_SAMPLE) / FLICKS_PER_SECOND
        d = i["dur"] / FLICKS_PER_SECOND
        length = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration", "-of", "csv=p=0", src],
                                      capture_output=True, text=True, check=True).stdout)
        hin = h if s > 0 else 0.0
        hout = h if s + d < length - 1e-6 else 0.0
        f = [f"[{k}:a:0]atrim=start={s - hin:.6f}:end={s + d + hout:.6f},asetpts=PTS-STARTPTS"]
        if hin:
            f.append(f"afade=t=in:d={2 * hin:.6f}:curve=hsin")
        if hout:
            f.append(f"afade=t=out:st={d + hin - hout:.6f}:d={2 * hout:.6f}:curve=hsin")
        f.append(f"adelay={round((i['start'] / FLICKS_PER_SECOND - hin) * 48000)}S")
        chain.append(",".join(f) + f"[p{n}]")
        labels.append(f"[p{n}]")
    chain.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest[out]")
    inputs = [x for p in srcs for x in ("-i", p)]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(chain), "-map", "[out]", "-ac", "1", "-ar", "48000", out], check=True)


def heard(e, seq, track):
    """What a listener hears on the track: rendered and transcribed again."""
    with tempfile.TemporaryDirectory() as d:
        wav, words = os.path.join(d, "cut.wav"), os.path.join(d, "cut.json")
        render(e, seq, track, wav)
        subprocess.run([runtime.venv_python(os.path.join(TOOLS, "venv")), os.path.join(HERE, "transcribe.py"), wav, words],
                       check=True, capture_output=True)
        with open(words, encoding="utf-8") as f:
            return " ".join(w["text"] for w in json.load(f)["words"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--library", required=True)
    ap.add_argument("--project")
    ap.add_argument("--cut", action="append", default=[], help="a phrase to cut out (repeat for more)")
    ap.add_argument("--lift", action="append", default=[], help="a phrase to lift out, leaving a gap")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--play", action="store_true")
    a = ap.parse_args()
    registry.load(os.path.join(HERE, "plugins"))
    e, started = start_engine(a.socket)
    try:
        path = a.project or os.path.join(os.path.dirname(os.path.abspath(a.library)), "text_cut.ebproj")
        seq = build(e, a.library, path)
        a1 = next(t["id"] for t in e.timeline(seq, -1, -1)["tracks"] if t["name"] == "A1")
        print("Said:", registry.run("transcript.text", e, sequence=seq))
        for how, phrases in (("cut", a.cut), ("lift", a.lift)):
            for p in phrases:
                t0 = time.perf_counter()
                out = registry.run(f"transcript.{how}", e, sequence=seq, phrase=p)
                print(f"{how} \"{out.text}\": frames {out.start // F} to {out.end // F} in {(time.perf_counter() - t0) * 1e3:.1f} ms"
                      + (f" ({'; '.join(out.warnings)})" if out.warnings else ""))
        print("Now: ", registry.run("transcript.text", e, sequence=seq))
        if a.verify:
            print("Heard:", heard(e, seq, a1))
        if a.play:
            e.play_sequence(seq)
            e.viewer(True, 1280, 720)
            print("Space plays. Ctrl+C here closes it.")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            e.viewer(False)
            e.close_project()
        except Exception:
            pass
        if started:
            started.terminate()
            started.wait()


if __name__ == "__main__":
    main()
