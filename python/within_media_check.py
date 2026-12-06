"""Edits are held to the media they play: nothing is cut in longer than its source, and a
trim or slip puts no piece further outside its media than it was.

    ONLY=within_media bash scripts/all_checks.sh /tmp/within

Sources made here with FFmpeg, at 24 fps: a clip of 240 frames with sound, a sound file
of 87.048 frames, a clip of 100 frames whose sound is half a frame shorter, a clip of
240 frames at 25 fps, and a still.
- Cut in: an overwrite and a splice-in asking for 89 frames of the sound file, by its
  length and by both record marks, are refused, saying how many frames the source has
  and how many were asked; nothing changes and the marks stay. 87 frames go in; so do
  the last 40 of the clip, and 41 are refused. The clip whose sound is half a frame
  short goes in whole, and so does its sound alone (a clip's sound is held to the
  clip's length). At 200% an edit asking for more than is there is refused. The
  clip of another rate goes in for its whole length, to the nearest frame. A still goes
  in at any length. Pieces brought from a sequence come as they are.
- Trims beside a piece already past its media (one placed as a raw item, as a project
  from before holds them): at its head, a trim and a roll are made; its end can be
  brought in, and cannot be pushed further out; a slip that brings it in is made, one
  that pushes it out is refused; a trim that ripples it along is made.
- Slip into sync: a linked piece whose slip would run past its media's end, or start
  before its start, is refused and nothing changes; one with room is slipped.
"""

import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

LIBRARIES = test_media("within_media")
FLICKS = 705_600_000
F = FLICKS // 24
VO_SAMPLES = 174_096  # 87.048 frames of 24


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def make_sources(d):
    out = {k: os.path.join(d, f"{k}.{ext}") for k, ext in (("long", "mov"), ("vo", "wav"), ("short", "mov"), ("pal", "mov"), ("photo", "png"))}
    picture = ["-c:v", "mjpeg", "-q:v", "4", "-pix_fmt", "yuvj422p"]
    sound = ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1"]
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=10", "-f", "lavfi", "-i", "sine=f=440:r=48000:d=10", *picture, *sound, out["long"])
    ffmpeg("-f", "lavfi", "-i", "sine=f=330:r=48000", "-af", f"atrim=end_sample={VO_SAMPLES}", *sound, out["vo"])
    # 100 frames of picture, 99.5 of sound.
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24", "-f", "lavfi", "-i", "sine=f=550:r=48000", "-frames:v", "100", "-af", "atrim=end_sample=199000", *picture, *sound,
           out["short"])
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25", "-frames:v", "240", *picture, out["pal"])
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:d=1", "-frames:v", "1", out["photo"])
    return out


def refusal(fn):
    """What `fn` was refused with ("" if it was made)."""
    try:
        fn()
    except EngineError as err:
        return str(err)
    return ""


def layout(e, seq):
    """[(track, [(start, dur, source in) in frames])]."""
    return [(t["name"], [(i["start"] / F, i["dur"] / F, i["source_in"] / F) for i in t["items"]]) for t in e.timeline(seq)["tracks"]]


def items(e, seq, name):
    return next(t["items"] for t in e.timeline(seq)["tracks"] if t["name"] == name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    src = make_sources(a.dir)
    library = fresh_library(LIBRARIES)
    names = ("long", "vo", "short", "pal", "photo")
    try:
        e.close_project()
        e.open_project(os.path.join(a.dir, "within.ebp"))
        jobs = e.wait_ingest(e.ingest(library, [src[k] for k in names], transcribe=False, faces=False), timeout=300)
        print("== ingest")
        for k, j in zip(names, jobs):
            print(f"  {k}: {j['state']} ({j['note']})")
        if not all(j["state"] == "done" for j in jobs):
            c.expect(False, "the sources came in")
            raise SystemExit
        key = {k: j["key"] for k, j in zip(names, jobs)}
        clip = {k: e.add_clip(k, key[k]) for k in names}
        length = {r["id"]: r["length"] for r in e.clips(list(clip.values()))}
        c.expect(length[clip["long"]] == 240 * F and length[clip["short"]] == 100 * F, f"the clips are 240 and 100 frames ({length[clip['long']] / F:g}, {length[clip['short']] / F:g})")

        def sequence(name, tracks):
            seq = e.new_sequence(name, rate=(24, 1), size=(320, 180), tracks=tracks)["sequence"]
            return seq, [t["id"] for t in e.timeline(seq)["tracks"]]

        print("== nothing is cut in longer than its source")
        seq, (v1, a1, a2) = sequence("cut in", ["V1", "A1", "A2"])
        e.edit_source("overwrite", seq, clip["long"], ["V1", "A1"], 48 * F, 144 * F, 0, patch={"V1": v1, "A1": a1})
        before = layout(e, seq)
        want = "the source has 87 frames on A1 from its in; the edit asks for 89"
        got = [refusal(lambda k=k: e.edit_source(k, seq, clip["vo"], ["A1"], 0, 89 * F, 0, patch={"A1": a2})) for k in ("overwrite", "insert")]
        c.expect(got == [want, want] and layout(e, seq) == before, f"89 frames of an 87-frame sound file, overwritten and spliced in: refused, nothing changed ({got})")
        got = []
        for k in ("overwrite", "insert"):
            e.set_marks(clip["vo"], clear_in=True, clear_out=True)
            e.set_marks(seq, mark_in=40 * F, mark_out=129 * F)
            got.append(refusal(lambda k=k: e.edit_by_marks(k, sequence=seq, source=clip["vo"], unpatched="leave_out")))
        marks = e.marks(seq)
        c.expect(got == [want, want] and layout(e, seq) == before and marks == (40 * F, 129 * F),
                 f"the same by both record marks, 89 frames apart: refused, nothing changed, the marks kept ({got}, {marks})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["vo"], ["A1"], 50 * F, 40 * F, 0, patch={"A1": a2}))
        c.expect(got == "the source has 37 frames on A1 from its in; the edit asks for 40", f"from 50 frames in, 40 asked: refused ({got!r})")
        e.set_marks(seq, mark_in=40 * F, mark_out=127 * F)
        r = e.edit_by_marks("overwrite", sequence=seq, source=clip["vo"], unpatched="leave_out")
        there = [x for x in layout(e, seq) if x[0] == "A1"][0][1]
        c.expect((40, 87, 0) in there and e.marks(seq) == (None, None), f"87 frames by the record marks: cut in ({r.get('dur', 0) / F:g} frames; A1 {there})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["long"], ["V1", "A1"], 200 * F, 41 * F, 300 * F, patch={"V1": v1, "A1": a1}))
        c.expect(got == "the source has 40 frames on V1 from its in; the edit asks for 41", f"41 frames from 200 of a 240-frame clip: refused ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["long"], ["V1", "A1"], -2 * F, 10 * F, 300 * F, patch={"V1": v1, "A1": a1}))
        c.expect(got == "V1 would start 2 frames before the start of its media", f"from before the clip's start: refused ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["long"], ["V1", "A1"], 200 * F, 40 * F, 300 * F, patch={"V1": v1, "A1": a1}))
        c.expect(got == "", f"its last 40 frames: cut in ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["short"], ["V1", "A1"], 0, 100 * F, 400 * F, patch={"V1": v1, "A1": a1}))
        there = [(i["start"] / F, i["dur"] / F) for i in items(e, seq, "A1") if i["start"] == 400 * F]
        c.expect(got == "" and there == [(400, 100)], f"100 frames of picture with 99.5 of sound: cut in whole ({got!r}, {there})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["short"], ["V1", "A1"], 0, 101 * F, 600 * F, patch={"V1": v1, "A1": a1}))
        c.expect(got == "the source has 100 frames on V1 from its in; the edit asks for 101", f"101 frames of it: refused ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["short"], ["A1"], 0, 101 * F, 600 * F, patch={"A1": a1}))
        c.expect(got == "the source has 100 frames on A1 from its in; the edit asks for 101", f"101 frames of its sound alone: refused, as past the clip's end ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["short"], ["A1"], 0, 100 * F, 600 * F, patch={"A1": a1}))
        c.expect(got == "", f"its sound alone for the clip's 100 frames: cut in ({got!r})")
        fast = {"editbrain.speed": {"rate": [2, 1]}}
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["long"], ["V1"], 100 * F, 100 * F, 600 * F, patch={"V1": v1}, props=fast))
        c.expect(got == "V1 would run 60 frames past the end of its media", f"100 frames at 200% from 100 of 240: refused ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["long"], ["V1"], 100 * F, 70 * F, 600 * F, patch={"V1": v1}, props=fast))
        c.expect(got == "", f"70 frames at 200% from 100: cut in ({got!r})")
        # 240 frames of 25 fps are 9.6 s: 230.4 frames of 24, cut in as 230.
        whole = length[clip["pal"]]
        e.set_marks(clip["pal"], mark_in=0, mark_out=whole)
        e.set_marks(seq, mark_in=800 * F, clear_out=True)
        r = e.edit_by_marks("overwrite", sequence=seq, source=clip["pal"], unpatched="leave_out")
        c.expect(whole == 240 * (FLICKS // 25) and r.get("dur") == 230 * F, f"a 25 fps clip, whole: cut in for its 9.6 s ({r.get('dur', 0) / F:g} frames of 24)")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["pal"], ["V1"], 0, 232 * F, 1100 * F, patch={"V1": v1}))
        c.expect(got == "the source has 230 frames on V1 from its in; the edit asks for 232", f"232 frames of 24 of it: refused ({got!r})")
        got = refusal(lambda: e.edit_source("overwrite", seq, clip["photo"], ["V1"], 100 * FLICKS, 12 * FLICKS, 1400 * F, patch={"V1": v1}))
        c.expect(got == "", f"a still for 12 s from 100 s into it: cut in ({got!r})")

        print("== trims beside a piece already past its media")
        seq, (v1, a1, a2) = sequence("trims", ["V1", "A1", "A2"])
        e.edit_source("overwrite", seq, clip["long"], ["V1", "A1"], 0, 200 * F, 0, patch={"V1": v1, "A1": a1})
        # A2: 40 frames of the clip's sound, the sound file for 89 frames (1.952 past its
        # end), 40 more of the clip's sound.
        e.overwrite(a2, 0, key["long"], 100 * F, 40 * F)
        e.overwrite(a2, 40 * F, key["vo"], 0, 89 * F)
        e.overwrite(a2, 129 * F, key["long"], 10 * F, 40 * F)
        start = layout(e, seq)

        def a2_is(want):
            return [x for x in layout(e, seq) if x[0] == "A2"][0][1] == want

        got = refusal(lambda: e.trim([(a2, 40 * F, "in")], 2 * F, overwrite=True))
        c.expect(got == "" and a2_is([(0, 40, 100), (42, 87, 2), (129, 40, 10)]), f"its head trimmed 2 frames, its end left alone: made ({got!r})")
        e.undo()
        got = refusal(lambda: e.trim([(a2, 40 * F, "both")], 2 * F))
        c.expect(got == "" and a2_is([(0, 42, 100), (42, 87, 2), (129, 40, 10)]), f"the cut at its head rolled 2 frames: made ({got!r})")
        e.undo()
        got = refusal(lambda: e.trim([(a2, 40 * F, "out")], -5 * F, literal=True))
        c.expect(got == "" and a2_is([(0, 35, 100), (35, 89, 0), (124, 40, 10)]), f"the piece before it trimmed, rippling it along: made ({got!r})")
        e.undo()
        got = refusal(lambda: e.trim([(a2, 40 * F, "both")], -2 * F))
        c.expect(got == "A2 would start 2 frames before the start of its media", f"the cut at its head rolled before its media's start: refused ({got!r})")
        got = refusal(lambda: e.trim([(a2, 129 * F, "both")], 1 * F))
        c.expect(got == "A2 would run 3 frames past the end of its media", f"its end rolled a frame further out: refused ({got!r})")
        got = refusal(lambda: e.slip_content([vo_id(e, seq)], 1 * F))
        c.expect(got == "A2 would run 3 frames past the end of its media", f"slipped a frame further out: refused ({got!r})")
        c.expect(layout(e, seq) == start, "nothing changed")
        got = refusal(lambda: e.slip_content([vo_id(e, seq)], -1 * F))
        c.expect("before the start" in got, f"slipped the other way, before its start: refused ({got!r})")
        got = refusal(lambda: e.trim([(a2, 129 * F, "both")], -1 * F))
        c.expect(got == "" and a2_is([(0, 40, 100), (40, 88, 0), (128, 41, 9)]), f"its end rolled a frame in, still past its media: made ({got!r})")
        got = refusal(lambda: e.trim([(a2, 128 * F, "out")], -1 * F, overwrite=True))
        c.expect(got == "" and a2_is([(0, 40, 100), (40, 87, 0), (128, 41, 9)]), f"and trimmed a frame more, within it now: made ({got!r})")
        got = refusal(lambda: e.trim([(a2, 127 * F, "out")], 1 * F, overwrite=True))
        c.expect(got == "A2 would run 1 frames past the end of its media", f"back out past its end: refused now ({got!r})")

        print("== slip into sync is held to the media")

        def out_of_sync(tracks, source_in, dur, lift, by, split):
            """A sequence with the clip's `source_in` for `dur` cut in at 0, its picture
            from `lift` moved `by` frames (over what is there), its sound split at
            `split`: the sequence, and its last sound piece."""
            seq, (v1, a1) = sequence(tracks, ["V1", "A1"])
            e.edit_source("overwrite", seq, clip["long"], ["V1", "A1"], source_in * F, dur * F, 0, patch={"V1": v1, "A1": a1})
            e.lift(tracks=[v1], start=lift[0] * F, end=lift[1] * F)
            e.move(items=[items(e, seq, "V1")[-1]["id"]], by=by * F, mode="overwrite")
            if split:
                e.add_edit([a1], split * F)
            return seq, items(e, seq, "A1")[-1]

        # The clip to its end: the picture's tail moved 10 frames earlier, so its sound,
        # slipped 10 frames into line with it, would end 10 past the media.
        seq, tail = out_of_sync("past the end", 48, 192, (100, 110), -10, 110)
        off = tail["props"].get("editbrain.out_of_sync", 0)
        start, undo = layout(e, seq), e.project()["undo"]
        got = refusal(lambda: e.into_sync([tail["id"]], slip=True))
        c.expect(off == 10 * F and got == "A1 would run 10 frames past the end of its media" and layout(e, seq) == start and e.project()["undo"] == undo,
                 f"a piece {off / F:g} frames out whose slip would pass its media's end: refused, nothing changed ({got!r})")
        got = refusal(lambda: e.slip_content([tail["id"]], off))
        c.expect(got == "A1 would run 10 frames past the end of its media" and layout(e, seq) == start, f"the same as a slip of the piece alone ({got!r})")
        # From the clip's start: the picture moved 10 frames later, so its sound would
        # start 10 frames before the media.
        seq, tail = out_of_sync("before the start", 0, 144, (0, 5), 10, 0)
        off = tail["props"].get("editbrain.out_of_sync", 0)
        start = layout(e, seq)
        got = refusal(lambda: e.into_sync([tail["id"]], slip=True))
        c.expect(off == -10 * F and got == "A1 would start 10 frames before the start of its media" and layout(e, seq) == start,
                 f"a piece {off / F:g} frames out whose slip would start before its media: refused, nothing changed ({got!r})")
        # With room: 10 frames short of the clip's end.
        seq, tail = out_of_sync("with room", 48, 182, (100, 110), -10, 110)
        r = e.into_sync([tail["id"]], slip=True)
        now = items(e, seq, "A1")[-1]
        c.expect(r.get("fixed") == [tail["id"]] and now["source_in"] == tail["source_in"] + 10 * F and not now["props"].get("editbrain.out_of_sync"),
                 f"with room in its media: slipped into sync ({r}, from {now['source_in'] / F:g})")

        print("== pieces brought from a sequence come as they are")
        seq, (v1, a1, a2) = sequence("from", ["V1", "A1", "A2"])
        e.overwrite(a2, 0, key["vo"], 0, 89 * F)
        into, (v1, a1, a2) = sequence("into", ["V1", "A1", "A2"])
        got = refusal(lambda: e.edit_source("overwrite", into, None, ["A2"], 0, 89 * F, 0, patch={"A2": a2}, from_sequence=seq))
        c.expect(got == "" and [x for x in layout(e, into) if x[0] == "A2"][0][1] == [(0, 89, 0)], f"a piece past its media in one sequence, cut into another: made ({got!r})")
    except SystemExit:
        pass
    finally:
        e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("Within media check: FAIL")
        sys.exit(1)
    print("Within media check: PASS")


def vo_id(e, seq):
    return items(e, seq, "A2")[1]["id"]


if __name__ == "__main__":
    main()
