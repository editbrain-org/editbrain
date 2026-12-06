"""Speed changes in the engine (docs/speed-spec.md, step 1): SetSpeed and what plays.

    .venv/bin/python python/speed_check.py --dir /tmp/speed

A clip whose every frame carries its number in eight black and white bars (bit k of N in
bar k), so a frame exported from the sequence says which clip frame plays there:
- 50% keeping the length: each clip frame twice; the item as long as it was.
- Backwards: the same frames the other way round; a freeze holds the first.
- 200% keeping what plays, rippling: the item half as long, what follows moved up.
- Past the media: refused, nothing changed; undo puts a speed change back.
- Sound: a sound item at a speed is left out by default (no problem said), plays as
  varispeed when asked; an unknown choice is refused.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("speed")
FLICKS = 705_600_000
F = FLICKS // 25
W, H = 320, 180


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def clip_frame(path):
    """Which clip frame a picture is, from its bars (the middle of each, light or dark)."""
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    img = np.frombuffer(raw, np.uint8).reshape(H, W).astype(np.float64)
    bar = W // 8
    return sum(1 << k for k in range(8) if img[H // 4:3 * H // 4, k * bar + bar // 4:(k + 1) * bar - bar // 4].mean() > 128)


def clip_frame_of(b):
    """Which clip frame a picture is, from its bars' brightness (bars())."""
    return sum(1 << k for k in range(8) if b[k] > 0.5)


def bars(path):
    """The brightness (0 to 1) in the middle of each of a picture's eight bars."""
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    img = np.frombuffer(raw, np.uint8).reshape(H, W).astype(np.float64) / 255
    bar = W // 8
    return [round(float(img[H // 4:3 * H // 4, k * bar + bar // 4:(k + 1) * bar - bar // 4].mean()), 3) for k in range(8)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    src = os.path.join(d, "greys.mov")
    # 200 frames, frame N's number in bars (bit k light in bar k), with a 1 kHz tone.
    ffmpeg("-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r=25:d=8,format=yuv422p,geq=lum='if(bitand(N\\,pow(2\\,floor(X*8/W)))\\,235\\,16)':cb=128:cr=128",
           "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=8",
           "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", "-c:a", "pcm_s24le", "-shortest", src)
    library = fresh_library(LIBRARIES)
    job = e.ingest(library, [src])[0]
    t0, j = time.time(), None
    while time.time() - t0 < 120:
        j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(j is not None and j.state == "done", f"the clip came in ({j and j.state} {j and j.note})")
    e.open_project(os.path.join(d, "speed.ebp"))
    clip = e.add_clip("greys", j.key)
    seq = e.add_sequence("Speed", (25, 1), size=(W, H))
    v1, a1 = e.add_track(seq, "video", "V1"), e.add_track(seq, "audio", "A1")
    # A: 40 frames from clip frame 50 at 0 (picture and sound); B: 10 frames from 150 after it.
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], 50 * F, 40 * F, 0, patch={"V1": v1, "A1": a1})
    e.edit_source("overwrite", seq, clip, ["V1"], 150 * F, 10 * F, 40 * F, patch={"V1": v1})

    def items(track=v1):
        t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)
        return t["items"]

    a_pic, a_snd = items()[0]["id"], items(a1)[0]["id"]
    n = [0]

    def shown(frames):
        """The clip frame each sequence frame shows."""
        n[0] += 1
        out = os.path.join(d, f"frames{n[0]}")
        os.makedirs(out)
        job = e.export_frames(sequence=seq, frames=list(frames), folder=out, name="f")
        t0 = time.time()
        while time.time() - t0 < 60:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        files = sorted(os.listdir(out))
        return [clip_frame(os.path.join(out, f)) for f in files]

    print("== as it is")
    c.expect(shown([0, 1, 2, 39, 40]) == [50, 51, 52, 89, 150], f"one to one ({shown([0, 1, 2, 39, 40])})")

    print("== 50%, keeping the length")
    e.set_speed([a_pic], 1, 2)
    got = shown([0, 1, 2, 3, 10, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39])
    c.expect(got == [50, 50, 51, 51, 55, 65, 65, 66, 66, 67, 67, 68, 68, 69, 69], f"each clip frame twice ({got})")
    c.expect((items()[0]["dur"], items()[1]["start"]) == (40 * F, 40 * F), "the item as long as it was, B where it was")
    c.expect(items()[0]["props"].get("editbrain.speed") == {"rate": [1, 2]}, f"kept on the item ({items()[0]['props'].get('editbrain.speed')})")
    source_at = lambda it, t: e.item_times(it["id"], at=[t])["clip_at"][0]  # noqa: E731
    mine = [source_at(items()[0], k * F) // F for k in (0, 1, 2, 3, 10, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39)]
    c.expect(mine == got, f"asked which clip time plays at each (GetItemTimes), the same frames ({mine})")
    asked = e.item_times(a_pic, at=[10 * F], clip=[55 * F], frames=[55])
    c.expect(asked["at_clip"] == [10 * F] and asked["at_frame"] == [10 * F] and asked["frame_at"] == [55] and asked["retime"]["label"] == "50%"
             and items()[0]["retime"] == asked["retime"] and asked["retime"]["span"] == [50 * F, 70 * F],
             f"and when a clip time and a file frame play, with what the item says of its speed ({asked})")

    print("== blended")
    e.set_speed([a_pic], 1, 2, frames="blend")
    n[0] += 1
    out = os.path.join(d, f"frames{n[0]}")
    os.makedirs(out)
    job = e.export_frames(sequence=seq, frames=[0, 1, 2], folder=out, name="f")
    t0 = time.time()
    while time.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    b0, b1, b2 = (bars(os.path.join(out, f)) for f in sorted(os.listdir(out)))
    # Clip frame 50 is 0b110010, 51 is 0b110011: only bar 0 differs.
    c.expect(b0[0] < 0.1 and b2[0] > 0.9, f"on its frames, each clip frame clean (bar 0: {b0[0]}, then {b2[0]})")
    c.expect(0.35 < b1[0] < 0.65 and all(abs(b1[k] - b0[k]) < 0.05 for k in range(1, 8)), f"halfway between, the two mixed half and half where they differ ({b1})")
    e.set_speed([a_pic], 1, 2, frames="nearest")
    c.expect(shown([1]) == [50], "Nearest again: the frame below")
    e.set_speed([a_pic], 1, 1)

    print("== blended under a dissolve")
    # A (40 frames from 50) and B (10 from 150) both at 50% blended, a centered 10-frame
    # dissolve on their cut at 40 (frames 35 to 44): each frame is B's two frames either side
    # mixed, laid over A's two mixed, at the dissolve's (k + 1/2)/10, exactly.
    b_pic = items()[1]["id"]
    e.set_speed([a_pic, b_pic], 1, 2, frames="blend")
    e.set_transition([v1], 40 * F, frames=10)

    def mixed(place):
        lo, w = int(place // 1), place % 1
        return [(1 - w) * (lo >> k & 1) + w * ((lo + 1) >> k & 1) for k in range(8)]
    n[0] += 1
    out = os.path.join(d, f"frames{n[0]}")
    os.makedirs(out)
    job = e.export_frames(sequence=seq, frames=list(range(35, 45)), folder=out, name="f")
    t0 = time.time()
    while time.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    got = [bars(os.path.join(out, f)) for f in sorted(os.listdir(out))]
    worst = 0.0
    for i, fr in enumerate(range(35, 45)):
        p = (fr - 35 + 0.5) / 10
        a, b = mixed(50 + fr / 2), mixed(150 + (fr - 40) / 2)
        want = [p * b[k] + (1 - p) * a[k] for k in range(8)]
        worst = max(worst, max(abs(got[i][k] - want[k]) for k in range(8)))
    c.expect(len(got) == 10 and worst < 0.03, f"under a dissolve both play blended, the mix exact (furthest {worst:.3f} from the sum, 10 frames)")
    e.set_transition([v1], 40 * F, remove=True)
    e.set_speed([a_pic, b_pic], 1, 1)

    print("== optical flow")
    flow_home = os.environ.get("EDITBRAIN_FLOW") or os.path.join(runtime.data_home(), "editbrain", "flow")
    if not os.path.exists(runtime.venv_python(os.path.join(flow_home, "venv"))):
        print("  (skipped: scripts/flow_setup.sh not run)")
    else:
        import glob

        def wait_flow(made0, limit=180):
            t0 = time.time()
            while time.time() - t0 < limit:
                of = e.status().optical_flow
                if of.made > made0 and of.left == 0:
                    break
                time.sleep(0.25)
            of = e.status().optical_flow
            return of.made > made0 and of.left == 0 and not of.problem, f"{of.made - made0} made, {of.left} left, {of.problem!r}, {time.time() - t0:.1f} s"

        def bars_at(frames):
            n[0] += 1
            out = os.path.join(d, f"frames{n[0]}")
            os.makedirs(out)
            job = e.export_frames(sequence=seq, frames=list(frames), folder=out, name="f")
            t0 = time.time()
            while time.time() - t0 < 60:
                r = next((r for r in e.status().renders if r.id == job), None)
                if r and r.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            return [bars(os.path.join(out, f)) for f in sorted(os.listdir(out))]

        def bar_at(frame):
            """The render bar's state and why at a sequence frame (None: plays live)."""
            st = next((s for s in e.render_bar(seq)["stretches"] if s["from"] <= frame * F < s["to"]), None)
            return (st["state"], st["why"]) if st else (None, "")

        def newest_flow():
            files = [f for dd in e.render_cache()["dirs"] for f in glob.glob(os.path.join(dd, "flow", "*.mov"))]
            return max(files, key=os.path.getmtime) if files else None

        clean = lambda b: all(v < 0.1 or v > 0.9 for v in b)  # noqa: E731
        # The same project file every run, so the same render folders: no files from before.
        for dd in e.render_cache()["dirs"]:
            shutil.rmtree(os.path.join(dd, "flow"), ignore_errors=True)
        # Made in the background as renders are: background rendering on for this (the
        # checks' settings have it off), as it was after.
        background_was = e.preferences("renders.background").get("renders.background")

        def put_back():
            if background_was is None:
                e.set_preference("renders.background", remove=True)
            else:
                e.set_preference("renders.background", background_was)
        import atexit
        atexit.register(put_back)  # however the check ends
        e.set_preference("renders.background", True)
        made0 = e.status().optical_flow.made
        e.set_speed([a_pic], 1, 2, frames="flow")
        shown([0])  # played once: the engine asks for the file
        state, why = bar_at(10)
        c.expect(state in ("queued", "rendering") and "optical flow" in why, f"the render bar: waiting for its optical flow, queued or rendering ({state}, {why!r})")
        ok, said = wait_flow(made0)
        c.expect(ok, f"made in the background ({said})")
        b0, b1, b2, b39 = bars_at([0, 1, 2, 39])
        c.expect(clean(b0) and clean(b2) and b0[0] < 0.1 and b2[0] > 0.9, f"then played from it: on the clip's frames, the frames clean ({b0}, {b2})")
        c.expect(0.1 < b1[0] < 0.9 and all(abs(b1[k] - b0[k]) < 0.1 for k in range(1, 8)), f"between them, a frame made: only the bar that changes between ({b1})")
        state, why = bar_at(10)
        c.expect(state == "rendered" and "optical flow" in why, f"the render bar: rendered, played from its optical flow ({state}, {why!r})")
        # A render: in the render cache, claimed by the sequence playing it.
        name = os.path.splitext(os.path.basename(newest_flow() or ""))[0]
        e.set_monitor("record")
        e.play_sequence(seq, size=(W, H))
        t0, claimed = time.time(), False
        while time.time() - t0 < 10 and not claimed:
            claimed = any(name in json.load(open(f, encoding="utf-8")).get("hashes", []) for dd in e.render_cache()["dirs"] for f in glob.glob(os.path.join(dd, "claims", "*.json")))
            time.sleep(0.2)
        c.expect(bool(name) and claimed, f"the file is a render the sequence claims, so a clean-up keeps it ({name})")

        def played(direction, start, file_frame):
            """Played from `start` with L (1) or J (-1) for a second: of the frames shown
            over the item, how many came from its optical flow file at the frame it should
            (file_frame of the timeline frame; the clip itself would be at 50 and more, the
            file's frames number from 0), and the frames seen."""
            e.seek_frame(start)
            time.sleep(0.5)
            e.shuttle(direction)
            seen, t0 = [], time.time()
            while time.time() - t0 < 1.0:
                st = e.status()
                f = st.pacer.shown_frame
                if 0 <= f < 40:
                    seen.append((f, [x.shown_frame for x in st.layers if x.shown_frame >= 0]))
                time.sleep(0.02)
            e.shuttle(0)
            time.sleep(0.3)
            good = [x for x in seen if file_frame(x[0]) in x[1]]
            wrong = [x for x in seen if file_frame(x[0]) not in x[1]]
            return len(good), len(seen), [x[0] for x in seen], (seen[:3], "wrong:", wrong[:6])

        for direction, start, word in ((1, 5, "forwards (L)"), (-1, 35, "backwards (J)")):
            good, total, frames, first = played(direction, start, lambda f: f)
            moved = frames[-1] > frames[0] if direction > 0 else frames[-1] < frames[0]
            c.expect(total >= 10 and good >= total - 2 and moved, f"the timeline played {word} over it plays its optical flow frames ({good} of {total} from the file at their frame, {frames[0] if frames else '-'} to {frames[-1] if frames else '-'}, {first})")

        print("== optical flow rendered when asked")
        try:
            e.set_preference("renders.background", False)
            made0 = e.status().optical_flow.made
            e.set_speed([a_pic], 1, 4, frames="flow")
            shown([0])
            time.sleep(3)
            of = e.status().optical_flow
            state, why = bar_at(10)
            c.expect(of.made == made0 and of.left >= 1 and state == "queued", f"background rendering off: waits, queued on the bar ({of.made - made0} made, {of.left} left, {state})")
            r = e.render_timeline(seq, 0, 40 * F)
            c.expect(r["queued"] >= 1, f"Render over it asks for its optical flow ({r})")
            ok, said = wait_flow(made0)
            c.expect(ok, f"then made ({said})")
        finally:
            e.set_preference("renders.background", True)
        state, why = bar_at(10)
        c.expect(state == "rendered", f"the render bar: rendered ({state}, {why!r})")

        print("== optical flow backwards")
        e.set_speed([a_pic], 1, 2, frames="flow")  # the item from frame 50 again
        e.set_speed([a_pic], -1, 2, frames="flow")
        it = items()[0]
        want = [source_at(it, k * F) / F for k in (0, 1, 2, 3)]
        state, why = bar_at(10)
        c.expect(state == "rendered" and e.status().optical_flow.left == 0, f"50% backwards plays 50% forwards' frames the other way round: the same file, made already ({state}, {e.status().optical_flow.left} left)")
        # Backwards at 50% the item starts halfway between clip frames: 69.5, 69, 68.5, 68.
        b0, b1, b2, b3 = bars_at([0, 1, 2, 3])
        got = [clip_frame_of(b) for b in (b1, b3)]
        c.expect(want == [69.5, 69.0, 68.5, 68.0] and clean(b1) and clean(b3) and got == [69, 68], f"played backwards from it: on the clip's frames, those frames, going down ({got}, the shell's {want})")
        between = lambda b, lo, hi: all(0.05 < b[k] < 0.95 for k in range(8) if (lo >> k & 1) != (hi >> k & 1)) and all(abs(b[k] - (lo >> k & 1)) < 0.1 for k in range(8) if (lo >> k & 1) == (hi >> k & 1))  # noqa: E731
        c.expect(between(b0, 69, 70) and between(b2, 68, 69), f"between them, frames made: only the bars that change between 70 and 69, 69 and 68 ({b0}, {b2})")
        for direction, start, word in ((1, 5, "forwards (L)"), (-1, 35, "backwards (J)")):
            good, total, frames, first = played(direction, start, lambda f: 39 - f)
            moved = frames[-1] > frames[0] if direction > 0 else frames[-1] < frames[0]
            c.expect(total >= 10 and good >= total - 2 and moved, f"the timeline played {word} over the backwards item plays its file the other way ({good} of {total} at their frame, {frames[0] if frames else '-'} to {frames[-1] if frames else '-'}, {first})")

        print("== optical flow under a dissolve")
        # A (50%, Nearest) into B with a 10-frame dissolve on the cut: from frame 40 A plays
        # on into its handle, mixed with B. At 41 A is at clip frame 70.5, at 42 on 71.
        e.set_speed([a_pic], 1, 2, frames="nearest")
        e.set_transition([v1], 40 * F, frames=10)
        tr = e.transitions(seq)
        c.expect(tr and tr[0]["before"] == 5 and tr[0]["after"] == 5, f"a centered dissolve, 5 frames each side ({tr})")
        n41, n42 = bars_at([41, 42])
        made0 = e.status().optical_flow.made
        e.set_speed([a_pic], 1, 2, frames="flow")
        shown([0])
        ok, said = wait_flow(made0)
        c.expect(ok, f"made ({said})")
        f41, f42 = bars_at([41, 42])
        c.expect(abs(f41[0] - n41[0]) > 0.05, f"under the dissolve, A plays from its optical flow: halfway between 70 and 71, not 70 (bar 0 {f41[0]} against {n41[0]} nearest)")
        c.expect(all(abs(f42[k] - n42[k]) < 0.03 for k in range(8)), f"and on a frame of its own, that frame ({f42} against {n42})")
        newest = newest_flow()
        frames = int(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", newest],
                                    capture_output=True, text=True).stdout.strip().split(",")[0] or 0) if newest else 0
        c.expect(frames == 45, f"its file holds A's 40 frames and the 5 the dissolve plays past its end ({frames})")
        e.set_transition([v1], 40 * F, remove=True)
        put_back()
        atexit.unregister(put_back)
        e.set_speed([a_pic], 1, 1)

    print("== backwards, and a freeze")
    e.set_speed([a_pic], 1, 1)
    e.set_speed([a_pic], -1, 1)
    got = shown([0, 1, 39])
    c.expect(got == [89, 88, 50], f"the same frames the other way round ({got})")
    e.set_speed([a_pic], 1, 1)
    c.expect(shown([0, 39]) == [50, 89], "turned forward again, as it was")
    e.set_speed([a_pic], 0, 1)
    got = shown([0, 20, 39])
    c.expect(got == [50, 50, 50], f"a freeze holds the first frame ({got})")
    e.undo()
    c.expect(shown([0, 39]) == [50, 89] and "editbrain.speed" not in items()[0]["props"], "undone, as it was")

    print("== 200%, keeping what plays, rippling")
    e.set_speed([a_pic], 2, 1, keep_content=True, ripple=True)
    c.expect((items()[0]["dur"], items()[1]["start"]) == (20 * F, 20 * F), f"20 frames long, B moved up ({items()[0]['dur'] // F}, {items()[1]['start'] // F})")
    got = shown([0, 1, 19, 20])
    c.expect(got == [50, 52, 88, 150], f"every other clip frame, then B ({got})")
    e.undo()

    print("== past the media")
    before = items()
    try:
        e.set_speed([a_pic], 4, 1)
        c.expect(False, "400% for 40 frames from frame 50 (160 frames) is refused")
    except EngineError as ex:
        c.expect("past the end of its media" in str(ex) and items() == before, f"400% for 40 frames from frame 50 runs past the end: refused, nothing changed ({ex})")
    try:
        e.set_speed([a_pic], 1, 2, frames="sideways")
        c.expect(False, "an unknown way of making frames is refused")
    except EngineError as ex:
        c.expect("not one of the choices" in str(ex), f"an unknown way of making frames is refused ({ex})")

    print("== a ramp (variable speed)")
    # The item's clip starts at frame 50: over its next 10 frames the speed falls straight
    # from 100% to 50%, then stays at 50%.
    e.set_speed([a_pic], 1, 1)
    e.set_property(a_pic, "editbrain.keys", {"speed": [{"at": 50 * F, "v": 100}, {"at": 60 * F, "v": 50}]})
    it = items()[0]
    want = [t // F for t in e.item_times(it["id"], at=[k * F for k in range(0, 40, 3)])["clip_at"]]
    got = shown(range(0, 40, 3))
    c.expect(got == want, f"frames as GetItemTimes says them ({got} against {want})")
    c.expect(want[0] == 50 and 59 <= source_at(it, 14 * F) // F <= 60 and it["retime"]["label"] == "Ramp 100–50%" and it["retime"]["ramp"],
             f"the 10 frames of the fall take ln 2 × 20 = 13.9 frames, then 50%; labeled {it['retime']['label']!r}")
    e.set_property(a_snd, "editbrain.keys", {"speed": [{"at": 50 * F, "v": 100}, {"at": 60 * F, "v": 50}]})
    e.set_speed([a_snd], 1, 1, sound="varispeed")
    e.set_property(a_snd, "editbrain.keys", {"speed": [{"at": 50 * F, "v": 100}, {"at": 60 * F, "v": 50}]})
    out = os.path.join(d, "tone-ramp.wav")
    job = e.render(seq, "WAV stereo", 0, 40, path=out)
    t0 = time.time()
    while time.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    v = np.frombuffer(raw, np.float32)
    hz = lambda w: int(((w[:-1] < 0) & (w[1:] >= 0)).sum()) / (len(w) / 48_000)  # noqa: E731
    early, late = hz(v[0:4800]), hz(v[48_000:72_000])
    c.expect(early > 850 and abs(late - 500) < 15, f"its sound as varispeed follows the ramp: {early:.0f} Hz at the start, {late:.0f} Hz after the fall (peak {float(np.abs(v).max()) if len(v) else 0:.3f}, {len(v)} samples, props {items(a1)[0]['props']})")
    e.set_speed([a_snd], 1, 1, sound="pitch_kept")
    e.set_property(a_snd, "editbrain.keys", {"speed": [{"at": 50 * F, "v": 100}, {"at": 60 * F, "v": 50}]})
    out = os.path.join(d, "tone-ramp-kept.wav")
    job = e.render(seq, "WAV stereo", 0, 40, path=out)
    t0 = time.time()
    while time.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    v = np.frombuffer(raw, np.float32)
    early, late = hz(v[4800:14_400]), hz(v[48_000:72_000])
    c.expect(abs(early - 1000) < 30 and abs(late - 1000) < 30 and float(np.abs(v[4800:]).max()) > 0.05,
             f"and with the pitch kept, 1 kHz all along the ramp ({early:.0f} Hz at the start, {late:.0f} Hz after the fall; props {items(a1)[0]['props'].get('editbrain.speed')})")
    e.set_speed([a_pic, a_snd], 1, 1)
    c.expect("speed" not in (items()[0]["props"].get("editbrain.keys") or {}), "a constant speed set takes the ramp off")

    print("== high frame rate")
    hfr = os.path.join(d, "hfr.mov")
    ffmpeg("-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r=120000/1001:d=2,format=yuv422p,geq=lum='if(bitand(N\\,pow(2\\,floor(X*8/W)))\\,235\\,16)':cb=128:cr=128",
           "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", hfr)
    hjob = e.ingest(library, [hfr])[0]
    t0, hj = time.time(), None
    while time.time() - t0 < 120:
        hj = next((j for j in e.status().ingest if j.library == hjob["library"] and j.job == hjob["job"]), None)
        if hj and hj.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(hj is not None and hj.state == "done" and "conformed" not in hj.note, f"a 119.88 fps file comes in at its own rate, not conformed ({hj and hj.state} {hj and hj.note!r})")
    hclip = e.add_clip("hfr", hj.key)
    rate = e.clips([hclip])[0]["rate"]
    c.expect(list(rate) == [120000, 1001], f"its clip is 119.88 fps ({rate})")
    hseq = e.add_sequence("Slow", (24000, 1001), size=(W, H))
    hv1 = e.add_track(hseq, "video", "V1")
    hf = FLICKS * 1001 // 24000
    e.edit_source("overwrite", hseq, hclip, ["V1"], 0, 20 * hf, 0, patch={"V1": hv1})

    def shown_in(sq, frames):
        n[0] += 1
        out = os.path.join(d, f"frames{n[0]}")
        os.makedirs(out)
        job = e.export_frames(sequence=sq, frames=list(frames), folder=out, name="f")
        t0 = time.time()
        while time.time() - t0 < 60:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        return [clip_frame(os.path.join(out, f)) for f in sorted(os.listdir(out))]
    got = shown_in(hseq, [0, 1, 2])
    c.expect(got == [0, 5, 10], f"in a 23.976 sequence it plays at its own speed: every fifth frame ({got})")
    hitem = next(t for t in e.timeline(hseq)["tracks"] if t["id"] == hv1)["items"][0]["id"]
    e.set_speed([hitem], 1, 5)
    got = shown_in(hseq, [0, 1, 2, 19])
    c.expect(got == [0, 1, 2, 19], f"at 20% (Play every frame), every frame: true slow motion ({got})")

    print("== to and from other systems")
    e.set_speed([a_pic], 1, 2)
    path = os.path.join(d, "speed.otio")
    e.export_interchange(seq, path)
    doc = json.load(open(path, encoding="utf-8"))
    clips = [ch for tr in doc["tracks"]["children"] for ch in tr.get("children", []) if ch.get("OTIO_SCHEMA", "").startswith("Clip")]
    warp = [ef for ch in clips for ef in ch.get("effects", [])]
    c.expect([w["OTIO_SCHEMA"] for w in warp] == ["LinearTimeWarp.1"] and warp[0]["time_scalar"] == 0.5, f"OTIO: a LinearTimeWarp of 0.5 ({warp})")
    # As another system writes it: the warp alone, none of editbrain's own properties.
    for ch in clips:
        ch.get("metadata", {}).get("editbrain", {}).get("props", {}).pop("editbrain.speed", None)
    json.dump(doc, open(path, "w", encoding="utf-8"))
    got = e.import_interchange(path, name="from otio")
    back = next(t for t in e.timeline(got["sequence"])["tracks"] if t["items"])["items"][0]
    c.expect(back["props"].get("editbrain.speed") == {"rate": [1, 2]} and back["source_in"] == 50 * F, f"read back: 50% from the same frame ({back['props'].get('editbrain.speed')}, {back['source_in'] // F})")
    e.set_speed([a_pic], 0, 1)
    e.export_interchange(seq, path)
    doc = json.load(open(path, encoding="utf-8"))
    warp = [ef["OTIO_SCHEMA"] for tr in doc["tracks"]["children"] for ch in tr.get("children", []) for ef in ch.get("effects", [])]
    c.expect(warp == ["FreezeFrame.1"], f"a freeze as OTIO's FreezeFrame ({warp})")
    e.set_speed([a_pic], 1, 1)

    print("== sound")
    e.set_speed([a_pic, a_snd], 1, 2)
    snd = items(a1)[0]
    c.expect(snd["props"].get("editbrain.speed") == {"rate": [1, 2]}, f"the sound item has the speed too ({snd['props'].get('editbrain.speed')})")
    problems = [p for p in getattr(e.status(), "problems", []) if str(a_snd) in str(p)]
    c.expect(not problems, f"left out by default, no problem said ({problems})")
    e.set_speed([a_snd], 1, 2, sound="varispeed")
    c.expect(items(a1)[0]["props"]["editbrain.speed"] == {"rate": [1, 2], "sound": "varispeed"}, "varispeed when asked")
    def tone_hz(sound):
        """The sound item at 50% with `sound`, rendered: the frequency heard in its
        middle second (zero crossings going up)."""
        e.set_speed([a_snd], 1, 2, sound=sound)
        out = os.path.join(d, f"tone-{sound}.wav")
        job = e.render(seq, "WAV stereo", 0, 40, path=out)
        t0 = time.time()
        while time.time() - t0 < 60:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-ac", "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
        v = np.frombuffer(raw, np.float32)[12_000:36_000]
        ups = int(((v[:-1] < 0) & (v[1:] >= 0)).sum())
        return ups / (len(v) / 48_000), float(np.abs(v).max())
    hz, peak = tone_hz("varispeed")
    c.expect(abs(hz - 500) < 15 and peak > 0.05, f"rendered, a 1 kHz tone at 50% varispeed is 500 Hz ({hz:.0f} Hz)")
    hz, peak = tone_hz("pitch_kept")
    c.expect(abs(hz - 1000) < 20 and peak > 0.05, f"and with the pitch kept, 1 kHz ({hz:.0f} Hz, peak {peak:.2f})")
    hz, peak = tone_hz("left_out")
    c.expect(peak < 1e-4, f"and left out, silence (peak {peak:.5f})")
    e.set_speed([a_pic, a_snd], 1, 1)
    c.expect(all("editbrain.speed" not in i["props"] for i in items() + items(a1)), "100% takes the speed off")

    print(f"Speed check: {'FAIL' if c.fails else 'PASS'}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
