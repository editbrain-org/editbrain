"""Sound dissolves: SetTransition on a sound track, rendered to the sample.

    .venv/bin/python python/m8_sound_dissolves_check.py --dir /tmp/m8a

The recorder test file cut twice on A1 at 23.976 fps, panned left of center, its cut at
frame 240. A dissolve of 24 frames, centered, equal power: the outgoing piece plays on 12
frames into its handle fading by cos, the incoming one starts 12 frames early fading in
by sin, over the same samples. The WAV stereo render is compared with that worked out
here from the source samples (the engine's own reads, its join fades and pan as the
Output check proves them): every sample to the 24-bit step, and one sample off they
differ. Linear the same with straight lines. An incoming clip with 5 frames before its
in plays 5 before the cut, shortened. With nothing against it, the first item fades in
from silence (equal power) and the last out to it (linear) over their own samples, to
the sample likewise. Put on and taken off while playing, the sound
never starves or underruns. A sound track refuses a wipe; GetTransitions gives the curve.
"""

import argparse
import os
import shutil
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_check import SOURCE, F, SPF, Check, pan_gains, q24, ramp, read_wav, source, steps  # noqa: E402

LIBRARIES = test_media("m8a")
RATE = (24000, 1001)
CUT = 240
FILE_LEN = 130 * 48000
PAN = -0.3


def curve_gains(curve, k, n):
    """The incoming and outgoing gains at samples k of a dissolve n long, as the engine
    takes them: at each sample's center, in doubles, then to floats."""
    x = np.clip((k + 0.5) / n, 0.0, 1.0)
    if curve == "linear":
        return x.astype(np.float32), (1.0 - x).astype(np.float32)
    a = x * (np.pi / 2)
    return np.sin(a).astype(np.float32), np.cos(a).astype(np.float32)


def track(e, clip, pieces, fade, length):
    """A track as TrackSource reads it: pieces (track, at, len, source_in, fade_in,
    fade_out), a dissolve's side (len, curve) taking the place of the join fade there."""
    out = np.zeros(length, dtype=np.float32)
    h = fade // 2
    for (tr, at, ln, src_in, fin, fout) in pieces:
        end = at + ln
        hin = h if src_in > 0 and fin is None else 0
        hout = h if src_in + ln < FILE_LEN and fout is None else 0
        start, stop = at - hin, end + hout
        a, b = max(start, 0), min(stop, length)
        v = source(e, clip, tr, src_in + a - at, src_in + b - at)
        t = np.arange(a, b)
        if fin is not None:
            gin = np.where(t < at + fin[0], curve_gains(fin[1], t - at, fin[0])[0], np.float32(1))
        else:
            gin = ramp((t - (at - hin)) / (2 * hin) + 0.5 / (2 * hin)) if hin else np.ones(len(t), np.float32)
        if fout is not None:
            gout = np.where(t >= end - fout[0], curve_gains(fout[1], t - (end - fout[0]), fout[0])[1], np.float32(1))
        else:
            gout = ramp(((end + hout) - t) / (2 * hout) - 0.5 / (2 * hout)) if hout else np.ones(len(t), np.float32)
        m0 = min(at + (fin[0] if fin else hin), stop)
        m1 = max(end - (fout[0] if fout else hout), m0)
        flat = (t >= m0) & (t < m1)
        edge = ~flat
        out[a:b][flat] = v[flat]
        out[a:b][edge] = out[a:b][edge] + v[edge] * (gin[edge].astype(np.float32) * gout[edge].astype(np.float32))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    st = e.status()
    was = CM.output_was(st)
    out = os.path.join(a.dir, "renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    library = fresh_library(LIBRARIES)

    def wait(job, secs=60):
        t0 = time.time()
        while time.time() - t0 < secs:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in ("done", "failed", "cancelled"):
                return j
            time.sleep(0.05)
        return None

    try:
        e.set_output(folder=out, takeover=False)
        jobs = e.ingest(library, [SOURCE])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        key = j.key
        e.close_project()
        path = os.path.join(a.dir, "sound-dissolves.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("recorder", key)
        seq = e.add_sequence("dissolves", RATE)
        a1 = e.add_track(seq, "audio", "A1")
        e.edit_source("overwrite", seq, clip, ["A1"], 24 * F, CUT * F, 0)
        e.edit_source("overwrite", seq, clip, ["A1"], 1000 * F, 120 * F, CUT * F, patch={"A1": a1})

        def pan_items():
            # An item's own pan comes before its channel's role (the recorder's are set).
            for i in e.timeline(seq)["tracks"][0]["items"]:
                e.set_property(i["id"], "editbrain.pan", PAN)

        pan_items()
        fade = round(e.status().join_fade_ms * 48)
        length = (CUT + 120) * SPF
        g = pan_gains(1.0, PAN)

        def render_and_compare(pieces, what):
            job = e.render(seq, "WAV stereo")
            j = wait(job)
            if not (j and j.state == "done"):
                c.expect(False, f"{what}: rendered ({j and j.state} {j and j.note})")
                return
            left, right = read_wav(j.path)
            t1 = track(e, clip, pieces, fade, length)
            want_l, want_r = np.float32(0) + t1 * g[0], np.float32(0) + t1 * g[1]
            n = min(len(left), length)
            same_l, same_r = steps(left[:n]) == q24(want_l[:n]), steps(right[:n]) == q24(want_r[:n])
            bad = np.flatnonzero(~same_l)[:3]
            c.expect(n == length and same_l.all() and same_r.all(),
                     f"{what}: every sample is the dissolve worked out here, to the 24-bit step ({int((~same_l).sum())} and {int((~same_r).sum())} of {n} differ"
                     + (f", first at {bad.tolist()}" if len(bad) else "") + ")")
            off = int((steps(left[1:n]) != q24(want_l[:n - 1])).sum())
            c.expect(off > n // 2, f"{what}: and one sample off they differ ({off} of {n - 1})")

        print("== equal power, 24 frames centered")
        rows = e.set_transition([a1], CUT * F, frames=24)
        r = rows[0] if rows else {}
        c.expect((r.get("kind"), r.get("curve"), r.get("before"), r.get("after"), r.get("shortened")) == ("dissolve", "equal_power", 12, 12, False),
                 f"a dissolve on a sound track, equal power by default, 12 frames either side ({rows})")
        s0, s1 = (CUT - 12) * SPF, (CUT + 12) * SPF
        fd = (s1 - s0, "equal_power")
        render_and_compare([("A1", 0, s1, 24 * SPF, None, fd), ("A1", s0, length - s0, 1000 * SPF - 12 * SPF, fd, None)], "equal power")

        print("== linear")
        rows = e.set_transition([a1], CUT * F, frames=24, curve="linear")
        c.expect(rows and rows[0]["curve"] == "linear", f"linear asked, linear kept ({rows})")
        fd = (s1 - s0, "linear")
        render_and_compare([("A1", 0, s1, 24 * SPF, None, fd), ("A1", s0, length - s0, 1000 * SPF - 12 * SPF, fd, None)], "linear")
        c.expect(e.transitions(seq)[0]["curve"] == "linear", "GetTransitions gives the curve")
        c.expect(e.transitions_so_far(seq) == (e.transitions(seq), 0), "asked for at once with every sound file open: the same rows, none still opening")

        print("== shortened by the incoming clip's handle")
        e.set_transition([a1], CUT * F, remove=True)
        e.edit_source("overwrite", seq, clip, ["A1"], 5 * F, 120 * F, CUT * F, patch={"A1": a1})
        pan_items()
        rows = e.set_transition([a1], CUT * F, frames=24)
        r = rows[0] if rows else {}
        c.expect((r.get("before"), r.get("after"), r.get("shortened")) == (5, 12, True), f"the incoming clip has 5 frames before its in: 5 before the cut ({rows})")
        s0 = (CUT - 5) * SPF
        fd = (s1 - s0, "equal_power")
        render_and_compare([("A1", 0, s1, 24 * SPF, None, fd), ("A1", s0, length - s0, 0, fd, None)], "shortened")

        print("== from and to silence")
        e.set_transition([a1], CUT * F, remove=True)
        rows = e.set_transition([a1], 0, frames=24) + e.set_transition([a1], (CUT + 120) * F, frames=36, curve="linear")
        c.expect([(r["edge"], r["cut"], r["curve"], r["before"], r["after"]) for r in rows] == [("start", 0, "equal_power", 0, 24), ("end", CUT + 120, "linear", 36, 0)],
                 f"the first item in from silence, the last out to it ({rows})")
        render_and_compare([("A1", 0, CUT * SPF, 24 * SPF, (24 * SPF, "equal_power"), None),
                            ("A1", CUT * SPF, 120 * SPF, 5 * SPF, None, (36 * SPF, "linear"))], "from and to silence")
        e.set_transition([a1], 0, remove=True)
        e.set_transition([a1], (CUT + 120) * F, remove=True)
        c.expect(e.transitions(seq) == [], "both taken off")

        print("== while playing")
        e.play_sequence(seq)
        e.seek_frame(CUT - 80)
        e.play()
        time.sleep(0.5)
        a0 = e.status().audio
        times = []
        for i in range(6):
            t = time.perf_counter()
            e.set_transition([a1], CUT * F, frames=24, remove=i % 2 == 0)
            times.append((time.perf_counter() - t) * 1e3)
            time.sleep(0.3)
        st = e.status()
        e.pause()
        au = st.audio
        c.expect(au.xruns == a0.xruns and au.starved_frames == a0.starved_frames and next(m for m in st.monitors if m.active).frame > CUT - 80,
                 f"put on and off six times while playing: no underrun, no starved sound, still playing (at {next(m for m in st.monitors if m.active).frame}; {au.xruns - a0.xruns} underruns, "
                 f"{au.starved_frames - a0.starved_frames} starved; each in at most {max(times):.1f} ms)")

        print("== refused")
        try:
            e.set_transition([a1], CUT * F, frames=24, kind="wipe_left")
            err = None
        except EngineError as ex:
            err = str(ex)
        c.expect(err and "dissolves" in err, f"a wipe on a sound track is refused ({err})")
        try:
            e.set_transition([a1], CUT * F, frames=24, curve="s")
            err = None
        except EngineError as ex:
            err = str(ex)
        c.expect(err and "equal_power or linear" in err, f"an unknown curve is refused ({err})")
    finally:
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"M8 sound dissolves check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
