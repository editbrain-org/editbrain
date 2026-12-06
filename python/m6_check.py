"""M6 acceptance check: timeline editing through the engine's command API.

    target/release/editbrain-engine --headless --socket /tmp/eb.sock &
    .venv/bin/python python/m6_check.py --socket /tmp/eb.sock --dir /tmp/m6

Everything goes through the socket, as a script, the UI or an AI would drive it.
Sections so far: the four literal edits, a 40-command transaction that undoes as one
step, the change stream and named versions, 10,000 edits timed one by one, all
undone and redone, then the project closed, reopened and compared; and a sequence
played, edited while parked and while playing, with mixed formats on one track.
"""

import argparse
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain.client import FLICKS_PER_SAMPLE, Engine, EngineError, frame_flicks, media_key, test_media  # noqa: E402

RATE = (24000, 1001)
F = frame_flicks(RATE)


class Check:
    def __init__(self, e):
        self.e = e
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.fails.append(what)
        return ok

    def track(self, seq, tid):
        p = self.e.project()
        s = next(s for s in p["sequences"] if s["id"] == seq)
        return next(t for t in s["tracks"] if t["id"] == tid)

    def layout(self, seq, tid):
        """(start, dur, media, source_in) in frames for each item."""
        return [(i["start"] // F, i["dur"] // F, i["source"]["Media"]["media"], i["source_in"] // F) for i in self.track(seq, tid)["items"]]


def clip(e, lib, name):
    """The library's media key for its file `name`: found by name, as a library's ids
    follow the order its files finished ingesting, which differs between machines."""
    m = next(m for m in e.list_media(lib) if os.path.basename(m.path) == name)
    return media_key(lib, m.id)


def fresh(e, path):
    for ext in ("", "-wal", "-shm"):
        try:
            os.remove(path + ext)
        except FileNotFoundError:
            pass
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def four_edits(c, path):
    print("== the four literal edits")
    e = c.e
    fresh(e, path)
    seq = e.add_sequence("cut 1", RATE)
    v1 = e.add_track(seq, "video", "V1")
    a1 = e.add_track(seq, "audio", "A1")
    e.overwrite(v1, 0, "a", 100 * F, 10 * F)
    e.overwrite(v1, 10 * F, "b", 0, 10 * F)
    e.overwrite(v1, 3 * F, "c", 50 * F, 2 * F)
    c.expect(c.layout(seq, v1) == [(0, 3, "a", 100), (3, 2, "c", 50), (5, 5, "a", 105), (10, 10, "b", 0)], "overwrite replaces, splitting what it lands in")
    e.insert(v1, 12 * F, "d", 0, 4 * F)
    c.expect(c.layout(seq, v1)[-3:] == [(10, 2, "b", 0), (12, 4, "d", 0), (16, 8, "b", 2)], "insert splits and moves everything after later")
    e.lift(v1, 4 * F, 6 * F)
    c.expect([x[:2] for x in c.layout(seq, v1)[:3]] == [(0, 3), (3, 1), (6, 4)], "lift leaves a hole")
    e.cut(v1, 11 * F, 14 * F)
    c.expect(c.layout(seq, v1)[-3:] == [(10, 1, "b", 0), (11, 2, "d", 2), (13, 8, "b", 2)], "cut closes the hole")
    c.expect(c.track(seq, a1)["items"] == [], "only the named track changed")
    try:
        e.overwrite(v1, 3 * F + 1, "x", 0, F)
        refused = False
    except EngineError as err:
        refused = "grid" in str(err)
    c.expect(refused, "an edit off the frame grid is refused, with the reason")
    return seq, v1, a1


def transaction(c, seq, v1):
    print("== a 40-command script undoes as one step")
    e = c.e
    before = c.layout(seq, v1)
    e.begin("forty edits")
    for n in range(40):
        [lambda: e.insert(v1, (n % 7) * F, f"t{n}", 0, F), lambda: e.cut(v1, 2 * F, 3 * F), lambda: e.overwrite(v1, 5 * F, f"o{n}", 0, 2 * F),
         lambda: e.set_property(v1, "myplugin.count", n)][n % 4]()
    e.commit()
    p = e.project()
    c.expect(p["undo"] == "forty edits", f"one undo step labeled 'forty edits' (got {p['undo']!r})")
    e.undo()
    c.expect(c.layout(seq, v1) == before and "myplugin.count" not in c.track(seq, v1)["props"], "one undo takes back all 40")
    e.redo()
    c.expect(c.track(seq, v1)["props"].get("myplugin.count") == 39, "redo brings them all back")


def stream_and_versions(c, seq, v1):
    print("== the change stream and named versions")
    e = c.e
    e.mark_version("before trims")
    v0 = e.project()["version"]
    marked = c.layout(seq, v1)
    e.lift(v1, 0, F, label="trim head")
    e.cut(v1, 0, F, label="close head")
    ver, ups = e.changes(v0)
    c.expect(ver == v0 + 2 and [u["label"] for u in ups] == ["trim head", "close head"], "changes since a version arrive in order, labeled")
    c.expect(any("Shift" in ch for ch in ups[1]["changes"]), "each update carries its literal changes")
    e.go_to_version("before trims")
    c.expect(c.layout(seq, v1) == marked, "going to a named version restores it")
    e.redo()
    e.redo()


def speed(c, path, n):
    print(f"== {n:,} edits through the API, undone, redone, reopened")
    e = c.e
    fresh(e, path)
    seq = e.add_sequence("speed", RATE)
    v1 = e.add_track(seq, "video", "V1")
    times = []
    for i in range(n):
        at = (i * 7 % 500) * F
        t0 = time.perf_counter()
        k = i % 4
        if k < 2:
            e.insert(v1, at, f"m{i}", 0, (1 + i % 5) * F)
        elif k == 2:
            e.overwrite(v1, at, f"m{i}", 0, 3 * F)
        else:
            e.cut(v1, at, at + F)
        times.append(time.perf_counter() - t0)
    end = e.project()
    items = len(c.track(seq, v1)["items"])
    t0 = time.perf_counter()
    for _ in range(n):
        e.undo()
    undo = (time.perf_counter() - t0) / n
    t0 = time.perf_counter()
    for _ in range(n):
        e.redo()
    redo = (time.perf_counter() - t0) / n
    after = e.project()
    e.close_project()
    t0 = time.perf_counter()
    e.open_project(path)
    reopen = time.perf_counter() - t0
    back = e.project()
    times.sort()
    mean = sum(times) / n
    print(f"  {items:,} items at the end; an edit through the socket: mean {mean * 1e6:.0f} us, median {times[n // 2] * 1e6:.0f} us, "
          f"slowest {times[-1] * 1e3:.1f} ms; undo {undo * 1e6:.0f} us, redo {redo * 1e6:.0f} us; reopen {reopen * 1e3:.0f} ms; "
          f"file {os.path.getsize(path) // 1024:,} KB")
    content = lambda p: json.dumps({k: p[k] for k in ("props", "sequences", "relationships", "annotations")}, sort_keys=True)  # noqa: E731
    c.expect(mean < 1e-3 and undo < 1e-3 and redo < 1e-3, "under a millisecond an edit, an undo and a redo")
    c.expect(content(after) == content(end), "undoing all and redoing all gives the same timeline")
    c.expect(content(back) == content(end) and back["undo"] == end["undo"], "the reopened project is the same, undo included")
    return dict(items=items, edit_us=mean * 1e6, median_us=times[n // 2] * 1e6, slowest_ms=times[-1] * 1e3, undo_us=undo * 1e6, redo_us=redo * 1e6, reopen_ms=reopen * 1e3)


def wait(e, ok, timeout=3.0):
    """Status once ok(status) holds, else the last status."""
    t0 = time.time()
    while True:
        st = e.status()
        if ok(st) or time.time() - t0 > timeout:
            return st
        time.sleep(0.02)


def showing(st):
    """(media id, clip frame) on each layer, None where it shows nothing."""
    return [(int(l.media.rsplit("#", 1)[1]), l.shown_frame) if l.media and l.shown_frame >= 0 else None for l in st.layers]


def playback(c, path, lib):
    print("== playing a sequence, and editing it while it plays")
    e = c.e
    k = lambda i: media_key(lib, i)  # noqa: E731
    fresh(e, path)
    seq = e.add_sequence("play", RATE)
    v1 = e.add_track(seq, "video", "V1")
    v2 = e.add_track(seq, "video", "V2")
    a1 = e.add_track(seq, "audio", "A1")
    # V1: 8-bit HD, a 10-bit HD piece (another layer: a different format), a gap, 8-bit HD.
    e.overwrite(v1, 0, k(3), 100 * F, 48 * F)
    e.overwrite(v1, 48 * F, k(2), 200 * F, 48 * F)
    e.overwrite(v1, 120 * F, k(4), 0, 48 * F)
    e.overwrite(a1, 0, k(3), 100 * F, 48 * F)
    e.play_sequence(seq)
    st = e.status()
    c.expect(st.sequence == seq and len(st.layers) == 2 and [l.track for l in st.layers] == [v1, v1], "V1's two formats play as two layers of the track")
    c.expect(st.end_frame == 168 and not st.problems, f"the sequence ends after its last item (end {st.end_frame}), with nothing unplayable")
    for frame, want, what in [(10, [(3, 110), None], "a frame of the first piece"), (50, [None, (2, 202)], "the 10-bit piece, on its own layer"),
                              (100, [None, None], "nothing in the gap"), (130, [(4, 10), None], "the piece after the gap")]:
        e.seek_frame(frame)
        st = wait(e, lambda st: showing(st) == want)
        c.expect(showing(st) == want, f"frame {frame} shows {what} {showing(st)}")

    t0 = time.perf_counter()
    e.overwrite(v1, 125 * F, k(5), 500 * F, 10 * F)
    took = time.perf_counter() - t0
    st = wait(e, lambda st: showing(st) == [(5, 505), None])
    c.expect(showing(st) == [(5, 505), None] and st.frame == 130, f"an overwrite under the parked playhead shows at once ({took * 1e3:.1f} ms for the edit)")
    e.overwrite(v2, 0, k(8), 0, 24 * F)
    st = wait(e, lambda st: st.frame == 130 and showing(st) == [(5, 505), None, None])
    c.expect(len(st.layers) == 3 and st.layers[2].track == v2 and st.frame == 130, f"a UHD clip on V2 adds a layer above V1, playhead kept ({len(st.layers)} layers, frame {st.frame}, {showing(st)})")
    e.overwrite(v2, 24 * F, "/nowhere#1", 0, 10 * F)
    st = e.status()
    c.expect(len(st.problems) == 1 and "nowhere" in st.problems[0].reason, f"media that cannot be found is reported per item ({st.problems[0].reason if st.problems else ''})")
    e.undo()
    e.undo()
    st = wait(e, lambda st: len(st.layers) == 2)
    c.expect(len(st.layers) == 2 and not st.problems, "undo takes the V2 layer away again")

    e.seek_frame(0)
    wait(e, lambda st: showing(st) == [(3, 100), None])
    e.reset_stats()
    e.play()
    time.sleep(1.0)
    t0 = time.perf_counter()
    # Two literal inserts, one per track: with the sync rules each would push the other.
    e.insert(v1, 60 * F, k(6), 0, 24 * F, label="insert while playing", literal=True)
    e.insert(a1, 60 * F, k(6), 0, 24 * F, literal=True)
    took = time.perf_counter() - t0
    time.sleep(1.0)
    st = e.status()
    c.expect(st.motion_num == 1 and 40 < st.frame < 60, f"playback carries on through an edit ahead of it (frame {st.frame}, edits {took * 1e3:.1f} ms)")
    c.expect(st.end_frame == 168 + 24, f"the end moves with the insert ({st.end_frame})")
    st = wait(e, lambda st: showing(st)[1] is not None and showing(st)[1][0] == 2, timeout=1.0)
    st = wait(e, lambda st: showing(st)[0] is not None and showing(st)[0][0] == 6, timeout=2.0)
    c.expect(showing(st)[0] is not None and showing(st)[0][0] == 6, f"the inserted clip plays when the playhead reaches it {showing(st)}")
    e.pause()
    p = st.pacer
    c.expect(p.late_ticks <= 2, f"no dropped frames to speak of across the edits ({p.late_ticks} late refreshes)")
    e.close_project()
    st = e.status()
    c.expect(not st.session_open, "closing the project stops playing its sequence")


def patching(c, path, lib):
    print("== editing from a source: patching, and coarse and fine audio")
    e = c.e
    fresh(e, path)
    seq = e.add_sequence("patch", RATE)
    v1, v2 = (e.add_track(seq, "video", n) for n in ("V1", "V2"))
    a1, a2, a3 = (e.add_track(seq, "audio", n) for n in ("A1", "A2", "A3"))
    sync = clip(e, lib, "sync.mov")
    got = e.edit_source("overwrite", seq, sync, ["V1", "A1"], 100 * F, 24 * F, 0)
    c.expect([g["track"] for g in got["placed"]] == [v1, a1], "with no patch, V1 and A1 go to the same-numbered tracks")
    e.edit_source("overwrite", seq, sync, ["V1", "A1"], 200 * F, 24 * F, 24 * F, patch={"V1": v2, "A1": a3})
    got = e.edit_source("overwrite", seq, sync, ["V1", "A1"], 300 * F, 24 * F, 48 * F)
    c.expect([g["track"] for g in got["placed"]] == [v2, a3], "then they go where they were last patched")
    for tracks, patch, why, what in [(["A1", "A2"], {"A2": a1}, "audio track,", "a source track the clip does not have"),
                                     (["V1", "A1"], {"A1": v1}, "not audio", "sound patched to a picture track")]:
        try:
            e.edit_source("overwrite", seq, sync, tracks, 0, 24 * F, 0, patch=patch)
            err = ""
        except EngineError as x:
            err = str(x)
        c.expect(why in err, f"{what} is refused, with the reason ({err})")
    c.expect(len(c.track(seq, a2)["items"]) == 0, "and nothing changes")

    fine_in = 400 * F + 500 * FLICKS_PER_SAMPLE
    e.edit_source("overwrite", seq, sync, ["V1", "A1"], fine_in, 24 * F, 72 * F, patch={"V1": v1, "A1": a1}, precision="fine")
    slips = e.slips(seq)
    c.expect([(s["track"], s["slip"]) for s in slips] == [(a1, 500)], f"a fine edit slips the sound 500 samples and says so ({slips})")
    item = next(i for i in c.track(seq, a1)["items"] if i["start"] == 72 * F)
    pic = next(i for i in c.track(seq, v1)["items"] if i["start"] == 72 * F)
    c.expect(item["source_in"] == pic["source_in"] == 400 * F and item["dur"] == pic["dur"] == 24 * F, "picture and sound both fill whole frames, from the same frame")
    e.set_audio_precision("fine")
    e.edit_source("overwrite", seq, sync, ["A1"], fine_in + 100 * FLICKS_PER_SAMPLE, 24 * F, 96 * F)
    c.expect(len(e.slips(seq)) == 2, "with the project set to fine, plain edits are fine")
    e.set_audio_precision("coarse")
    e.undo()
    e.undo()
    c.expect(len(e.slips(seq)) == 1, "undo takes a slipped edit away like any other")
    e.play_sequence(seq)
    e.seek_frame(40)
    wait(e, lambda st: st.frame == 40)
    e.play()
    time.sleep(1.0)
    st = e.status()
    e.pause()
    c.expect(st.motion_num == 1 and 60 < st.frame < 72 and not st.problems and st.audio.starved_frames == 0,
             f"a sequence with slipped sound plays (frame {st.frame}, problems {list(st.problems)}, starved {st.audio.starved_frames})")
    e.close_project()


def sync_models(c, path, lib):
    print("== sync models: sync locks, preview, and linked pieces flagged when out of sync")
    from editbrain.sync import OUT_OF_SYNC, Editor, Refused
    e = c.e
    fresh(e, path)
    sync, music = clip(e, lib, "sync.mov"), clip(e, lib, "hd8_2.mov")
    seq = e.add_sequence("sync", RATE)
    v1 = e.add_track(seq, "video", "V1")
    a1, a2 = (e.add_track(seq, "audio", n) for n in ("A1", "A2"))
    ed = Editor(e, seq)
    for n in range(4):
        ed.edit_source("overwrite", sync, ["V1", "A1"], (500 * n) * F, 24 * F, 24 * n * F)
    e.overwrite(a2, 0, music, 0, 96 * F)
    ends = lambda: [t["end"] // F for t in e.timeline(seq)["tracks"]]  # noqa: E731
    flagged = lambda: [i["id"] for t in e.timeline(seq, 0, 0)["tracks"] for i in t["items"] if OUT_OF_SYNC in i["props"]]  # noqa: E731
    c.expect(ends() == [96, 96, 96], "four linked V1+A1 pieces over music on A2")

    out = ed.insert(v1, 30 * F, sync, 3000 * F, 12 * F)
    c.expect(ends() == [108, 108, 108] and not out.warnings, f"an insert on V1 puts filler in every other locked track ({ends()}), nothing out of sync")
    e.undo()
    c.expect(ends() == [96, 96, 96], "and undoes as one step")

    p = ed.insert(v1, 30 * F, sync, 3000 * F, 12 * F, preview=True)
    c.expect(ends() == [96, 96, 96] and len(p.changes) >= 3 and not p.applied, f"a preview lists the changes ({len(p.changes)} steps) and leaves the timeline as it was")

    try:
        ed.cut([v1, a1], 10 * F, 14 * F)
        why = ""
    except Refused as r:
        why = str(r)
    c.expect("A2" in why and ends() == [96, 96, 96], f"a cut that would take media out of locked A2 is refused, changing nothing ({why[:70]}...)")
    p = ed.cut([v1, a1], 10 * F, 14 * F, preview=True)
    c.expect(p.refused and "A2" in p.refused, "a preview of it says so too, without raising")
    ed.cut([v1, a1, a2], 10 * F, 14 * F)
    c.expect(ends() == [92, 92, 92] and not flagged(), "cutting all three keeps sync")

    e.set_property(a1, "editbrain.sync_lock", False)
    out = ed.insert(v1, 30 * F, sync, 3000 * F, 12 * F)
    c.expect(ends() == [104, 92, 104] and out.warnings and flagged(), f"with A1 unlocked, the insert leaves A1 behind: warned and flagged ({len(out.warnings)} warnings, e.g. {out.warnings[0] if out.warnings else ''})")
    e.undo()
    c.expect(not flagged(), "undo takes the flags away with the edit")
    out = ed.edit_source("insert", sync, ["V1", "A1"], 4000 * F, 12 * F, 48 * F)
    c.expect(ends() == [104, 104, 104] and not out.warnings, "an insert from a source fills the locked tracks it was not patched to")

    e.set_property(a1, "editbrain.sync_lock", True)
    try:
        ed.cut([v1, a1], 10 * F, 14 * F)
    except Refused as r:
        c.expect("cut_through or skip" in str(r), "a refusal says what else could be done")
    out = ed.cut([v1, a1], 10 * F, 14 * F, on_conflict="cut_through")
    c.expect(ends() == [100, 100, 100] and not out.warnings, "on_conflict=cut_through cuts the locked track's media too, keeping sync")
    out = ed.cut([v1, a1], 10 * F, 14 * F, on_conflict="skip")
    c.expect(ends() == [96, 96, 100] and any("A2 left as it was" in w for w in out.warnings), f"on_conflict=skip leaves A2 as it was and says so ({out.warnings[:1]})")
    e.undo()
    e.set_property(seq, "editbrain.sync_conflict", "cut_through")
    ed.cut([v1, a1], 10 * F, 14 * F)
    c.expect(ends() == [96, 96, 96], "the sequence's editbrain.sync_conflict sets the choice for every edit")
    e.close_project()


def sync_points(c, path, lib):
    print("== sync points: a music hit kept on its picture cut")
    from editbrain.sync import POINT, Editor, Refused
    e = c.e
    fresh(e, path)
    sync, music = clip(e, lib, "sync.mov"), clip(e, lib, "hd8_2.mov")
    seq = e.add_sequence("points", RATE)
    v1 = e.add_track(seq, "video", "V1")
    a3 = e.add_track(seq, "audio", "A3 music")
    ed = Editor(e, seq)
    for n in range(10):
        e.overwrite(v1, 24 * n * F, sync, 300 * n * F, 24 * F)
    e.overwrite(a3, 0, music, 0, 60 * F)
    e.overwrite(a3, 80 * F, music, 1000 * F, 120 * F)  # a 20-frame gap at 60, the hit at 150
    ed.set_sync_point(a3, 150 * F)
    points = lambda: sorted(a["start"] // F for a in e.timeline(seq, -1, -1, [POINT])["annotations"])  # noqa: E731
    music_at = lambda: [(i["start"] // F, i["dur"] // F) for i in e.timeline(seq)["tracks"][1]["items"]]  # noqa: E731
    c.expect(points() == [150, 150], "a sync point ties frame 150 on the music to frame 150 on V1")
    ed.cut([v1], 20 * F, 30 * F)
    c.expect(points() == [140, 140] and music_at() == [(0, 60), (70, 120)], f"a cut on V1 before it: the music gives up 10 frames of its gap, no media cut {music_at()}")
    ed.insert(v1, 10 * F, sync, 5000 * F, 6 * F)
    c.expect(points() == [146, 146] and music_at() == [(0, 60), (76, 120)], f"an insert on V1: filler at the music clip's start, nothing split {music_at()}")
    ed.cut([v1], 200 * F, 210 * F)
    c.expect(points() == [146, 146] and music_at() == [(0, 60), (76, 120)], "a cut after the point leaves the music alone")
    try:
        ed.cut([v1], 0, 40 * F)
        why = ""
    except Refused as r:
        why = str(r)
    c.expect("no gap that big" in why and points() == [146, 146], f"a cut needing more filler than the music has is refused ({why[:60]}...)")
    out = ed.cut([v1], 0, 40 * F, on_conflict="skip")
    c.expect(points() == [106, 146] and out.warnings, f"or, skipped, left off by 40 frames and said so ({out.warnings[:1]})")
    e.undo()
    ed.cut([v1], 0, 40 * F, on_conflict="cut_through")
    c.expect(points() == [106, 106], "or cut through the music just before the point")
    e.undo()
    p = ed.cut([v1], 20 * F, 30 * F, preview=True)
    c.expect(points() == [146, 146] and p.changes and not p.refused, "previewed, nothing moves")
    e.close_project()


def plugin(c, path, lib):
    print("== a plugin: beat markers, with no engine change")
    from editbrain import registry
    from editbrain.sync import Editor
    e = c.e
    fresh(e, path)
    registry.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugins"))
    c.expect({"beats.mark", "beats.clear"} <= set(registry.commands) and "beats.beat" in registry.annotation_types and "beats.beats" in registry.lanes,
             "loading python/plugins registers its commands, annotation type and lane")
    sync = clip(e, lib, "sync.mov")
    seq = e.add_sequence("beats", RATE)
    v1 = e.add_track(seq, "video", "V1")
    a3 = e.add_track(seq, "audio", "A3 music")
    e.overwrite(v1, 0, sync, 0, 200 * F)
    e.overwrite(a3, 0, sync, 0, 200 * F)
    ids = registry.run("beats.mark", e, track=a3, start=0, end=96 * F, every=12 * F)
    lane = registry.lane("beats.beats")
    spans = lambda: [(s.start // F, s.label) for s in lane.spans(e, seq, a3, 0, 400 * F)]  # noqa: E731
    c.expect(len(ids) == 8 and spans()[:5] == [(0, "1.1"), (12, "1.2"), (24, "1.3"), (36, "1.4"), (48, "2.1")],
             f"beats.mark puts 8 beats on A3, and the lane shows them as bar.beat ({spans()[:3]}...)")
    Editor(e, seq).insert(v1, 30 * F, sync, 1000 * F, 6 * F)
    c.expect([a for a, _ in spans()] == [0, 12, 24, 42, 54, 66, 78, 90], "a sync-locked insert at 30 moves the beats after it with the track")
    Editor(e, seq).cut([v1, a3], 40 * F, 46 * F)
    c.expect([a for a, _ in spans()] == [0, 12, 24, 48, 60, 72, 84], "a cut that covers a beat takes it out; the rest close up")
    e.undo()
    c.expect(len(spans()) == 8 and [a for a, _ in spans()][3] == 42, "undo puts it back")
    e.close_project()
    e.open_project(path)
    c.expect(len(spans()) == 8, "the beats are saved in the project file")
    n = registry.run("beats.clear", e, sequence=seq, track=a3)
    c.expect(n == 8 and not spans(), "beats.clear removes them, as one undo step")
    e.undo()
    c.expect(len(spans()) == 8, "and undo brings them all back")
    items = registry.lane("editbrain.items").spans(e, seq, v1, 0, 400 * F)
    c.expect(len(items) == 3 and items[0].label == sync.rsplit("#", 1)[1], f"the built-in items lane shows V1's pieces ({len(items)}, {items[0].label if items else None})")
    e.close_project()


def transcript(c, path, lib, listen):
    print("== cutting by text")
    import text_cut
    from editbrain import registry
    e = c.e
    if not os.path.exists(os.path.join(lib, "transcripts")):
        c.expect(False, "the speech clip and its transcript are in the library (scripts/speech_media.sh, then python/transcribe.py)")
        return
    registry.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugins"))
    seq = text_cut.build(e, lib, path)
    tracks = e.timeline(seq, -1, -1)["tracks"]
    v1, a1 = (t["id"] for t in tracks)
    text = lambda: registry.run("transcript.text", e, sequence=seq)  # noqa: E731
    ends = lambda: [t["end"] for t in e.timeline(seq, -1, -1)["tracks"]]  # noqa: E731
    said = text()
    c.expect(said.startswith("This is a test of cutting by text.") and said.endswith("That is the end of the test.") and len(said.split()) == 63,
             "the sequence's text is the clip's transcript, 63 words")
    lane = registry.lane("transcript.words").spans(e, seq, a1, 0, 0)
    c.expect(len(lane) == 63 and lane[0].label == "This", "the words lane shows each word where it is spoken")
    sentence = "Nobody should hear the sentence in the final cut."
    p = registry.run("transcript.cut", e, sequence=seq, phrase=sentence, preview=True)
    c.expect(text() == said and p.changes, "a preview of a cut by text changes nothing")
    t0 = time.perf_counter()
    out = registry.run("transcript.cut", e, sequence=seq, phrase=sentence)
    ms = (time.perf_counter() - t0) * 1e3
    gone = (out.end - out.start) // F
    c.expect(sentence not in text() and text() == said.replace(sentence + " ", "") and ends()[0] == ends()[1],
             f"cutting a sentence by its words takes {gone} frames out of V1 and A1 together, in {ms:.1f} ms")
    sound_a = next(i for i in e.timeline(seq)["tracks"][1]["items"] if i["start"] == out.sound[0])
    off = sound_a["slip"]
    c.expect(out.sound[0] % F and abs(off) * FLICKS_PER_SAMPLE * 2 <= F and out.sound[1] == sound_a["source_in"] + off * FLICKS_PER_SAMPLE,
             f"by default the sound is joined to the sample, mid-pause to mid-pause; the piece after plays its sound {off} samples off its picture (under half a frame)")
    try:
        registry.run("transcript.cut", e, sequence=seq, phrase="That is the end", picture=False)
        why = ""
    except Exception as r:
        why = str(r)
    c.expect("V1" in why and "cut_through or skip" in why, "a cut of the sound only meets V1's sync lock, and by default is refused, saying why")
    out = registry.run("transcript.cut", e, sequence=seq, phrase="That is the end", picture=False, on_conflict="skip")
    c.expect(ends()[0] > ends()[1] and out.warnings, f"chosen, it cuts only the sound and says the picture is now out of step ({out.warnings[:1]})")
    e.undo()
    registry.run("transcript.cut", e, sequence=seq, phrase="brown")
    c.expect("The quick fox jumps" in text(), "a single word")
    before = ends()
    registry.run("transcript.lift", e, sequence=seq, phrase="lazy")
    c.expect("over the dog." in text() and ends() == before, "a lift takes the word out and leaves its time")
    for _ in range(3):
        e.undo()
    c.expect(text() == said, "undo puts every word back")
    if listen:
        registry.run("transcript.cut", e, sequence=seq, phrase=sentence)
        heard = text_cut.heard(e, seq, a1).lower()
        c.expect("nobody" not in heard and "lazy dog" in heard and "every word has a time" in heard,
                 f"listened to again, the sentence is gone and the words either side are whole ({heard[30:110]}...)")
    e.close_project()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where to write the test projects")
    ap.add_argument("--edits", type=int, default=10_000)
    ap.add_argument("--json", help="write the results here")
    ap.add_argument("--library", default=test_media("m5/lib"), help="the M5 ingest library")
    ap.add_argument("--listen", action="store_true", help="transcribe a cut by text again, to check it by ear (needs the tools venv)")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check(e)
    seq, v1, _ = four_edits(c, os.path.join(a.dir, "edits.ebproj"))
    transaction(c, seq, v1)
    stream_and_versions(c, seq, v1)
    results = dict(speed=speed(c, os.path.join(a.dir, "speed.ebproj"), a.edits))
    e.close_project()
    playback(c, os.path.join(a.dir, "play.ebproj"), a.library)
    patching(c, os.path.join(a.dir, "patch.ebproj"), a.library)
    sync_models(c, os.path.join(a.dir, "sync.ebproj"), a.library)
    sync_points(c, os.path.join(a.dir, "points.ebproj"), a.library)
    plugin(c, os.path.join(a.dir, "plugin.ebproj"), a.library)
    transcript(c, os.path.join(a.dir, "text.ebproj"), a.library, a.listen)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dict(results=results, fails=c.fails), f, indent=2)
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M6 check: FAIL")
        sys.exit(1)
    print("M6 check: PASS")


if __name__ == "__main__":
    main()
