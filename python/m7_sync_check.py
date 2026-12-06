"""M7 step 2 check: the sync rules are the engine's, for every client.

    target/release/editbrain-engine --headless --socket /tmp/eb.sock &
    .venv/bin/python python/m7_sync_check.py --socket /tmp/eb.sock --dir /tmp/m7

Talks to the engine with bare protocol messages on the socket, using none of the
Python client or its sync library, as a client in any language would: the M6 sync
cases (sync locks, refusals and the conflict choices, previews, linked pieces flagged,
sync points) hold. Then each way of turning the rules off (the engine setting, a
sequence's property, one edit's literal) lets an edit that clashes with them through.
"""

import argparse
import json
import os
import shutil
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402
from editbrain.v1 import commands_pb2 as cmd  # noqa: E402  (the protocol's messages only)
from editbrain.v1 import control_pb2 as ctl  # noqa: E402
from editbrain.v1 import state_pb2 as st  # noqa: E402
from editbrain.v1 import wire_pb2 as wire  # noqa: E402

LIBRARY = None  # the M5 library in the engine's "test-media" media location, found in main
FPS = 705_600_000  # flicks a second
F = FPS * 1001 // 24000  # one frame at 23.976


class Bare:
    """The wire format by hand: a 4-byte little-endian length, then the protobuf."""

    def __init__(self, path):
        self.s = runtime.connect(path)  # a Unix socket, or on Windows the engine's pipe
        self.n = 0

    def _send(self, msg):
        data = msg.SerializeToString()
        self.s.sendall(struct.pack("<I", len(data)) + data)
        n = struct.unpack("<I", self.s.recv(4, socket.MSG_WAITALL))[0]
        out = wire.ServerMessage()
        out.ParseFromString(self.s.recv(n, socket.MSG_WAITALL))
        return out

    def do(self, **kind):
        """A command; returns the reply, ok or not."""
        self.n += 1
        return self._send(wire.ClientMessage(command=cmd.Command(id=self.n, **kind))).reply

    def ok(self, **kind):
        r = self.do(**kind)
        if not r.ok:
            raise RuntimeError(r.error)
        return r

    def ask(self, **kind):
        self.n += 1
        r = self._send(wire.ClientMessage(query=ctl.Query(id=self.n, **kind))).query_reply
        if r.error:
            raise RuntimeError(r.error)
        return getattr(r, r.WhichOneof("kind"))

    def timeline(self, seq, kinds=()):
        return json.loads(self.ask(timeline=st.GetTimeline(sequence=seq, annotation_kinds=list(kinds))).json)


class Check:
    def __init__(self, quiet=False):
        self.fails = []
        self.quiet = quiet

    def expect(self, ok, what):
        if not self.quiet:
            print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.fails.append(what)
        return ok


def placed(media, source_in, dur):
    return cmd.Placed(media=media, source_in=source_in, dur=dur, props_json="{}")


def rules(**kw):
    return cmd.EditRules(**kw)


def cut(tracks, a, b, **kw):
    return cmd.Cut(tracks=tracks, to=b, rules=rules(**kw), **{"from": a})


def fresh(e, path):
    for ext in ("", "-wal", "-shm"):
        try:
            os.remove(path + ext)
        except FileNotFoundError:
            pass
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.ok(open_project=cmd.OpenProject(path=path))


def track(e, seq, kind, name):
    return e.ok(add_track=cmd.AddTrack(sequence=seq, kind=kind, name=name)).created


def sync_locks(c, e, path):
    if not c.quiet:
        print("== sync locks, refusals, previews and linked pieces, by bare messages")
    fresh(e, path)
    sync, music = f"{LIBRARY}#9", f"{LIBRARY}#3"
    seq = e.ok(add_sequence=cmd.AddSequence(name="sync", rate_num=24000, rate_den=1001)).created
    v1 = track(e, seq, cmd.TRACK_KIND_VIDEO, "V1")
    a1, a2 = track(e, seq, cmd.TRACK_KIND_AUDIO, "A1"), track(e, seq, cmd.TRACK_KIND_AUDIO, "A2")
    for n in range(4):
        edit = dict(kind="overwrite", sequence=seq, media=sync, tracks=["V1", "A1"], source_in=500 * n * F, dur=24 * F, at=24 * n * F)
        e.ok(edit_source=cmd.EditSource(edit_json=json.dumps(edit)))
    e.ok(overwrite=cmd.Overwrite(track=a2, at=0, what=placed(music, 0, 96 * F)))
    ends = lambda: [t["end"] // F for t in e.timeline(seq)["tracks"]]  # noqa: E731
    flagged = lambda: [i["id"] for t in e.timeline(seq)["tracks"] for i in t["items"] if "editbrain.out_of_sync" in i["props"]]  # noqa: E731
    c.expect(ends() == [96, 96, 96], "four linked V1+A1 pieces over music on A2")

    t0 = time.perf_counter()
    r = e.ok(insert=cmd.Insert(track=v1, at=30 * F, what=placed(sync, 3000 * F, 12 * F)))
    ms = (time.perf_counter() - t0) * 1e3
    c.expect(ends() == [108, 108, 108] and not json.loads(r.result_json)["warnings"],
             f"a plain Insert on V1 puts filler in every other locked track ({ends()}), in {ms:.2f} ms")
    e.ok(undo=cmd.Undo())
    c.expect(ends() == [96, 96, 96], "and undoes as one step")

    r = e.ok(insert=cmd.Insert(track=v1, at=30 * F, what=placed(sync, 3000 * F, 12 * F), rules=rules(preview=True)))
    p = json.loads(r.result_json)
    c.expect(ends() == [96, 96, 96] and len(p["changes"]) >= 3, f"previewed, it lists its {len(p['changes'])} changes and changes nothing")

    r = e.do(cut=cut([v1, a1], 10 * F, 14 * F))
    c.expect(not r.ok and r.refused and "A2" in r.error and "cut_through or skip" in r.error and ends() == [96, 96, 96],
             f"a cut that would take media out of locked A2 is refused, saying why and what else to do ({r.error[:60]}...)")
    r = e.ok(cut=cut([v1, a1], 10 * F, 14 * F, preview=True))
    c.expect("A2" in json.loads(r.result_json).get("refused", ""), "previewed, the refusal comes back without an error")
    e.ok(cut=cut([v1, a1], 10 * F, 14 * F, on_conflict="cut_through"))
    c.expect(ends() == [92, 92, 92] and not flagged(), "on_conflict cut_through takes it out of A2 too, keeping sync")
    r = e.ok(cut=cut([v1, a1], 10 * F, 14 * F, on_conflict="skip"))
    w = json.loads(r.result_json)["warnings"]
    c.expect(ends() == [88, 88, 92] and any("A2 left as it was" in x for x in w), f"skip leaves A2 as it was and says so ({w[:1]})")
    e.ok(undo=cmd.Undo())

    e.ok(set_property=cmd.SetProperty(target=a1, key="editbrain.sync_lock", value_json="false"))
    r = e.ok(insert=cmd.Insert(track=v1, at=30 * F, what=placed(sync, 3000 * F, 12 * F)))
    w = json.loads(r.result_json)["warnings"]
    c.expect(ends() == [104, 92, 104] and w and flagged(), f"with A1 unlocked an insert leaves it behind: warned and flagged ({w[:1]})")
    e.ok(undo=cmd.Undo())
    c.expect(not flagged(), "undo takes the flags away with the edit")
    e.ok(set_property=cmd.SetProperty(target=a1, key="editbrain.sync_lock", value_json="true"))
    return seq, v1, a1, a2


def sync_points(c, e, path):
    print("== sync points, by bare messages")
    fresh(e, path)
    sync, music = f"{LIBRARY}#9", f"{LIBRARY}#3"
    seq = e.ok(add_sequence=cmd.AddSequence(name="points", rate_num=24000, rate_den=1001)).created
    v1, a3 = track(e, seq, cmd.TRACK_KIND_VIDEO, "V1"), track(e, seq, cmd.TRACK_KIND_AUDIO, "A3 music")
    for n in range(10):
        e.ok(overwrite=cmd.Overwrite(track=v1, at=24 * n * F, what=placed(sync, 300 * n * F, 24 * F)))
    e.ok(overwrite=cmd.Overwrite(track=a3, at=0, what=placed(music, 0, 60 * F)))
    e.ok(overwrite=cmd.Overwrite(track=a3, at=80 * F, what=placed(music, 1000 * F, 120 * F)))
    ref = e.ok(add_annotation=cmd.AddAnnotation(target=v1, kind="editbrain.sync_point", start=150 * F, props_json="{}")).created
    e.ok(add_annotation=cmd.AddAnnotation(target=a3, kind="editbrain.sync_point", start=150 * F, props_json=json.dumps({"against": ref})))
    points = lambda: sorted(a["start"] // F for a in e.timeline(seq, ["editbrain.sync_point"])["annotations"])  # noqa: E731
    music_at = lambda: [(i["start"] // F, i["dur"] // F) for i in e.timeline(seq)["tracks"][1]["items"]]  # noqa: E731
    t0 = time.perf_counter()
    e.ok(cut=cut([v1], 20 * F, 30 * F))
    ms = (time.perf_counter() - t0) * 1e3
    c.expect(points() == [140, 140] and music_at() == [(0, 60), (70, 120)], f"a cut on V1: the music gives up 10 frames of its gap, no media cut ({ms:.2f} ms)")
    e.ok(insert=cmd.Insert(track=v1, at=10 * F, what=placed(sync, 5000 * F, 6 * F)))
    c.expect(points() == [146, 146] and music_at() == [(0, 60), (76, 120)], "an insert: filler at the music clip's start, nothing split")
    r = e.do(cut=cut([v1], 0, 40 * F))
    c.expect(r.refused and "no gap that big" in r.error and points() == [146, 146], "a cut needing more filler than the music has is refused")
    return seq, v1, a3


def rules_off(c, e, path):
    print("== turning the rules off lets a clashing edit through")
    seq, v1, a1, a2 = sync_locks(Check(quiet=True), e, path)  # the same timeline, quietly
    ends = lambda: [t["end"] // F for t in e.timeline(seq)["tracks"]]  # noqa: E731
    clash = cut([v1, a1], 10 * F, 14 * F)  # refused above: A2 has media there
    b = ends()
    through = [b[0] - 4, b[1] - 4, b[2]]  # V1 and A1 cut, A2 left
    r = e.do(cut=cut([v1, a1], 10 * F, 14 * F, literal=True))
    c.expect(r.ok and ends() == through, f"literal on one edit: only V1 and A1 are cut ({b} to {ends()})")
    e.ok(undo=cmd.Undo())
    r = e.do(cut=clash)
    c.expect(r.refused, "the next edit, without literal, meets the rules again")

    e.ok(set_property=cmd.SetProperty(target=seq, key="editbrain.sync_rules", value_json="false"))
    r = e.do(cut=clash)
    c.expect(r.ok and ends() == through, "the sequence's editbrain.sync_rules false: its edits are literal")
    e.ok(undo=cmd.Undo())
    e.ok(set_property=cmd.SetProperty(target=seq, key="editbrain.sync_rules", remove=True, value_json="null"))

    e.ok(set_sync_rules=cmd.SetSyncRules(enabled=False))
    status = e.ask(status=ctl.GetStatus())
    r = e.do(cut=clash)
    c.expect(not status.sync_rules and r.ok and ends() == through, "SetSyncRules off: every client's edits are literal, and Status says so")
    e.ok(undo=cmd.Undo())
    e.ok(set_property=cmd.SetProperty(target=seq, key="editbrain.sync_rules", value_json="true"))
    r = e.do(cut=clash)
    c.expect(r.refused, "a sequence can still ask for the rules when the engine's are off")
    e.ok(set_sync_rules=cmd.SetSyncRules(enabled=True))
    c.expect(e.ask(status=ctl.GetStatus()).sync_rules, "and back on")


def speed(c, e, path):
    print("== a locked edit on a long sequence")
    fresh(e, path)
    sync = f"{LIBRARY}#9"
    seq = e.ok(add_sequence=cmd.AddSequence(name="long", rate_num=24000, rate_den=1001)).created
    tracks = [track(e, seq, cmd.TRACK_KIND_VIDEO, "V1")] + [track(e, seq, cmd.TRACK_KIND_AUDIO, f"A{n}") for n in range(1, 4)]
    e.ok(begin=cmd.BeginTransaction(label="build"))
    for t in tracks:
        for n in range(750):
            e.ok(overwrite=cmd.Overwrite(track=t, at=2 * n * F, what=placed(sync, n * F, F), rules=rules(literal=True)))
    e.ok(commit=cmd.CommitTransaction())
    times = []
    for n in range(50):
        t0 = time.perf_counter()
        e.ok(insert=cmd.Insert(track=tracks[0], at=(100 + 10 * n) * F, what=placed(sync, 0, F)))
        times.append(time.perf_counter() - t0)
    times.sort()
    c.expect(times[len(times) // 2] < 0.002, f"3,000 items on four locked tracks: an insert median {times[len(times) // 2] * 1e3:.2f} ms, slowest {times[-1] * 1e3:.2f} ms"
             f" (the project in {os.path.dirname(path)})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", required=True)
    ap.add_argument("--dir", default="/tmp/m7")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e, c = Bare(a.socket), Check()
    global LIBRARY
    LIBRARY = os.path.join(e.ask(status=ctl.GetStatus()).media_locations["test-media"], "m5/lib")
    # Nothing a check before it left loaded in the monitor: the engine is shared, and the
    # timing below is of an edit, not of a session's playback alongside it.
    e.ok(close_session=ctl.CloseSession())
    sync_locks(c, e, os.path.join(a.dir, "sync.ebproj"))
    sync_points(c, e, os.path.join(a.dir, "points.ebproj"))
    rules_off(c, e, os.path.join(a.dir, "off.ebproj"))
    # The timing's project in the system's temporary folder, not the run's: the limit is the
    # edit's, and a project on a slower drive (the Mac's run folder on a USB drive) adds its
    # own write to every edit (a median of 2.5 ms there against 1.0 on the internal drive).
    import tempfile
    timing = os.path.realpath(tempfile.mkdtemp(prefix="editbrain-m7-sync-"))
    try:
        speed(c, e, os.path.join(timing, "long.ebproj"))
        e.ok(close_project=cmd.CloseProject())
    finally:
        shutil.rmtree(timing, ignore_errors=True)
    if c.fails:
        print(f"M7 sync check: FAIL ({len(c.fails)})")
        sys.exit(1)
    print("M7 sync check: PASS")


if __name__ == "__main__":
    main()
