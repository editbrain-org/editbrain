"""M7 step 1 check: the state stream.

    target/release/editbrain-engine --headless --socket /tmp/eb.sock &
    .venv/bin/python python/m7_stream_check.py --socket /tmp/eb.sock --dir /tmp/m7

Two clients edit one project in turn, 1,000 random edits, undos, redos and
transactions between them, each subscribed to the stream: each must see every step of
the project, its own and the other's, in order with none missed, and every command
either of them sent. Then the transport and settings one client changes reach the
other, positions come at the rate asked for while playing, and a subscriber that stops
reading is sent a Resync without slowing the engine down.
"""

import argparse
import json
import glob
import os
import shutil
import random
import socket
import statistics
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine, EngineError, frame_flicks, media_key, test_media  # noqa: E402
from editbrain.v1 import stream_pb2 as stream  # noqa: E402
from editbrain.v1 import wire_pb2 as wire  # noqa: E402

RATE = (24000, 1001)
F = frame_flicks(RATE)
LIBRARY = test_media("m5/lib")


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.fails.append(what)
        return ok


def fresh(e, path):
    for ext in ("", "-wal", "-shm"):
        try:
            os.remove(path + ext)
        except FileNotFoundError:
            pass
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def drain(s, until, timeout=5.0):
    """Events from stream s until until(event) is true; the events, or None on timeout."""
    out, end = [], time.monotonic() + timeout
    while True:
        ev = s.get(timeout=max(0.0, end - time.monotonic()))
        if ev is None:
            return None
        out.append(ev)
        if until(ev):
            return out


def kind(ev):
    return ev.WhichOneof("kind")


def random_edits(c, a, b, path, n, seed):
    print(f"== two clients, {n} random edits")
    fresh(a, path)
    seq = a.add_sequence("stream", RATE)
    tracks = [a.add_track(seq, "video", "V1"), a.add_track(seq, "audio", "A1"), a.add_track(seq, "audio", "A2")]
    media = media_key(LIBRARY, 3)
    streams = {"A": a.subscribe(), "B": b.subscribe()}
    starts = {}
    for name, s in streams.items():
        first = drain(s, lambda ev: kind(ev) == "project")
        c.expect(first is not None and [kind(ev) for ev in first] == ["status", "transport", "project"] and first[-1].project.reload,
                 f"{name} is sent the state as it stands on subscribing: status, transport, then the project to read")
        starts[name] = first[-1].project.version if first else 0
    c.expect(starts["A"] == starts["B"] == a.project()["version"], f"both start at the project's version, {starts['A']}")

    rng = random.Random(seed)
    sent = []  # (client number, command id)
    replied = {}  # command id per client -> monotonic time of the reply
    clients = {"A": a, "B": b}
    in_tx = None
    for i in range(n):
        who = in_tx or rng.choice("AB")
        e = clients[who]
        op = rng.random()
        t, at, dur = rng.choice(tracks), rng.randrange(0, 400) * F, rng.randrange(1, 48) * F
        try:
            if in_tx and op < 0.15:
                e.commit() if rng.random() < 0.8 else e.abort()
                in_tx = None
            elif op < 0.30:
                e.insert(t, at, media, rng.randrange(0, 200) * F, dur)
            elif op < 0.45:
                e.overwrite(t, at, media, rng.randrange(0, 200) * F, dur)
            elif op < 0.55:
                e.lift(t, at, at + dur)
            elif op < 0.65:
                e.cut(t, at, at + dur)
            elif op < 0.72:
                e.add_annotation(t, "marker", at, 0, {"n": i})
            elif op < 0.78:
                e.set_property(t, "note", f"edit {i}")
            elif op < 0.88 and not in_tx:
                e.undo()
            elif op < 0.95 and not in_tx:
                e.redo()
            elif not in_tx:
                e.begin(f"group {i}")
                in_tx = who
            else:
                e.set_property(seq, "n", i)
        except EngineError:
            pass  # refused (nothing to undo or redo): still a command the others see
        sent.append((e.client, e.next_id - 1))
        replied[(e.client, e.next_id - 1)] = runtime.monotonic()
    if in_tx:
        clients[in_tx].commit()
        sent.append((clients[in_tx].client, clients[in_tx].next_id - 1))
        replied[sent[-1]] = runtime.monotonic()
    final = a.project()["version"]
    print(f"  {len(sent)} commands, project version {starts['A']} to {final}")

    for name, s in streams.items():
        last = sent[-1]
        evs = drain(s, lambda ev: kind(ev) == "command" and (ev.command.client, ev.command.id) == last, timeout=10)
        if not c.expect(evs is not None, f"{name} sees the last command"):
            continue
        seqs = [ev.seq for ev in evs]
        c.expect(seqs == list(range(seqs[0], seqs[0] + len(seqs))), f"{name}: event numbers run on with no gap")
        c.expect(not any(kind(ev) == "resync" for ev in evs), f"{name}: no resync needed")
        projects = [ev.project for ev in evs if kind(ev) == "project"]
        c.expect(not any(p.reload for p in projects), f"{name}: never told to read the whole project again")
        versions = [u["version"] for p in projects for u in json.loads(p.updates_json or "[]")]
        c.expect(versions == list(range(starts[name] + 1, final + 1)),
                 f"{name} saw every project step {starts[name] + 1}..{final} once, in order ({len(versions)} steps)")
        done = [(ev.command.client, ev.command.id) for ev in evs if kind(ev) == "command"]
        c.expect(done == sent, f"{name} saw all {len(sent)} commands, both clients', in the order they ran")
        others = "B" if name == "A" else "A"
        lat = [(ev.at_us / 1e6) for ev in evs if kind(ev) == "command" and ev.command.client == clients[others].client]
        stamped = [ev for ev in evs if kind(ev) == "command"]
        lags = [replied[(ev.command.client, ev.command.id)] - ev.at_us / 1e6 for ev in stamped]
        print(f"  {name}: {len(evs)} events; command event stamped {statistics.median(lags) * 1e3:.2f} ms before its reply arrived (median)")
    for s in streams.values():
        s.close()
    return seq


def transport_and_status(c, a, b, seq):
    print("== transport and settings, one client to the other")
    sb = b.subscribe(topics=["transport", "status"])
    first = drain(sb, lambda ev: kind(ev) == "transport")
    c.expect(first is not None and all(kind(ev) in ("status", "transport") for ev in first), "a stream of chosen topics sends only those")
    a.play_sequence(seq)
    evs = drain(sb, lambda ev: kind(ev) == "transport" and ev.transport.session_open)
    c.expect(evs is not None and evs[-1].transport.sequence == seq, "B sees A open a session on the sequence")
    t0 = time.monotonic()
    a.play()
    evs = drain(sb, lambda ev: kind(ev) == "transport" and ev.transport.motion_num == 1)
    c.expect(evs is not None, f"B sees A press play, {(time.monotonic() - t0) * 1e3:.1f} ms after A sent it")
    time.sleep(1.0)
    a.pause()
    evs = drain(sb, lambda ev: kind(ev) == "transport" and ev.transport.motion_num == 0)
    moving = [ev for ev in (evs or []) if kind(ev) == "transport" and ev.transport.motion_num != 0]
    c.expect(evs is not None and not moving, "B sees A stop, with no position events while moving when not asked for them")
    stopped = evs[-1].transport.frame if evs else -1
    c.expect(stopped == a.status().frame, f"the stopped frame is where the engine stands ({stopped})")
    a.seek_frame(10)
    evs = drain(sb, lambda ev: kind(ev) == "transport" and ev.transport.frame == 10)
    c.expect(evs is not None, "B sees A seek to frame 10")
    a.set_sound_joins(fade_ms=5)
    evs = drain(sb, lambda ev: kind(ev) == "status" and abs(ev.status.join_fade_ms - 5) < 1e-9)
    c.expect(evs is not None, "B sees A change a setting (join fades to 5 ms)")
    a.set_sound_joins(fade_ms=3)
    # A setting that rebuilds the sound, sent straight after a seek, used to park the
    # playhead back on the frame the screen still showed, undoing the seek.
    kept = 0
    for i in range(10):
        a.play()
        time.sleep(0.3)
        a.pause()
        a.seek_frame(10 + i)
        a.set_sound_joins(fade_ms=5 if i % 2 else 3)
        time.sleep(0.2)
        kept += a.status().frame == 10 + i
    c.expect(kept == 10, f"a setting changed straight after a seek keeps the seek ({kept} of 10)")
    # Steps sent faster than the screen refreshes each go on from the last, not from
    # the picture still on screen.
    a.seek_frame(40)
    time.sleep(0.2)
    for d in (1, 1, 1, -1, 1):
        a.step(d)
    time.sleep(0.3)
    c.expect(a.status().frame == 43, f"five steps sent back to back land three on ({a.status().frame}, 43 due)")
    a.set_sound_joins(fade_ms=3)
    a.seek_frame(10)
    sb.close()

    sp = b.subscribe(topics=["transport"], positions_hz=30)
    drain(sp, lambda ev: True)
    a.play()
    started = drain(sp, lambda ev: ev.transport.motion_num == 1) or []
    time.sleep(2.0)
    a.pause()
    evs = started[-1:] + (drain(sp, lambda ev: ev.transport.motion_num == 0) or [])
    frames = [ev.transport.frame for ev in evs if ev.transport.motion_num == 1]
    c.expect(50 <= len(frames) <= 65 and frames == sorted(frames), f"asked for 30 a second, B was sent {len(frames)} positions in 2 s, in order")
    # Where the picture is between events follows from the motion and the time.
    ok = True
    for ev in evs:
        if ev.transport.motion_num == 1:
            ok &= abs((ev.transport.position / 48000) - (ev.transport.frame * RATE[1] / RATE[0])) < 0.05
    c.expect(ok, "each position event's frame and sound position agree, the first after play too")
    sp.close()
    a.close_session() if hasattr(a, "close_session") else None


def slow_subscriber(c, a, path, socket_path, n):
    print(f"== a subscriber that stops reading, {n} edits")
    base_track = a.add_track(a.add_sequence("base", RATE), "video", "V1")
    times = []
    for i in range(3000):
        t = time.perf_counter()
        a.set_property(base_track, "n", i)
        times.append(time.perf_counter() - t)
    base = statistics.median(times)
    data = wire.ClientMessage(subscribe=stream.Subscribe(topics=["commands"])).SerializeToString()

    def subscriber():
        s = runtime.connect(socket_path)  # a Unix socket, or on Windows the engine's pipe
        s.sendall(struct.pack("<I", len(data)) + data)
        return s
    # Each command is published to a subscriber, read or not, so one that reads is the
    # measure to hold a stalled one to (with nobody subscribed a command is about half
    # the time: what a stalled subscriber costs is the question, not what publishing does).
    reader = subscriber()

    def drain():
        try:
            while reader.recv(1 << 16):
                pass
        except OSError:
            pass
    threading.Thread(target=drain, daemon=True).start()
    times = []
    for i in range(3000):
        t = time.perf_counter()
        a.set_property(base_track, "n", i)
        times.append(time.perf_counter() - t)
    reading = statistics.median(times)
    reader.shutdown(socket.SHUT_RDWR)
    reader.close()
    raw = subscriber()
    track = a.add_track(a.add_sequence("slow", RATE), "video", "V1")

    def timed(n):
        times = []
        for i in range(n):
            t = time.perf_counter()
            a.set_property(track, "n", i)
            times.append(time.perf_counter() - t)
        return statistics.median(times)
    stalled = timed(n)
    c.expect(stalled < 1.5 * reading,
             f"the engine kept answering: median {stalled * 1e3:.2f} ms a command with it stalled, {reading * 1e3:.2f} ms with one reading ({base * 1e3:.2f} with no stream)")
    raw.settimeout(5)

    def read():
        n = struct.unpack("<I", raw.recv(4, socket.MSG_WAITALL))[0]
        out = wire.ServerMessage()
        out.ParseFromString(raw.recv(n, socket.MSG_WAITALL))
        return out.event
    seqs, resync, got, after = [], False, 0, False
    try:
        while True:
            ev = read()
            seqs.append(ev.seq)
            got += 1
            if kind(ev) == "resync":
                resync = True
                a.set_property(track, "n", -1)  # and the stream carries on from here
            elif resync and kind(ev) == "command":
                after = True
                break
    except socket.timeout:
        pass
    c.expect(resync, f"it was sent a Resync after falling behind ({got} events read)")
    c.expect(after, "and the events after it carry on")
    c.expect(seqs == list(range(1, len(seqs) + 1)), "its event numbers still run with no gap")
    raw.close()


def project_writes(c, a, path, n):
    print(f"== edits never wait for the disk, {n} edits")
    fresh(a, path)
    seq = a.add_sequence("writes", RATE)
    v1 = a.add_track(seq, "video", "V1")
    a.insert(v1, 0, media_key(LIBRARY, 3), 0, 2000 * F)
    # Edits to a sequence not being played, so the time is the file's alone, not
    # playback taking up the edit.
    other = a.add_track(a.add_sequence("other", RATE), "video", "V1")
    # Undo steps go to this person's history, beside the project in its Bins folder.
    stem = os.path.splitext(os.path.basename(path))[0]
    hist = glob.glob(os.path.join(os.path.dirname(path), f"{stem} Bins", "History", "*.ebh"))
    c.expect(len(hist) == 1, f"one history for this person ({hist})")
    history = hist[0] if hist else path
    size = lambda ext="": os.path.getsize(history + ext) if os.path.exists(history + ext) else 0

    def edits(k, big=False):
        times = []
        for i in range(k):
            t = time.perf_counter()
            a.set_property(other, "n", f"{i:08d}" * 128 if big else i)
            times.append(time.perf_counter() - t)
        return times
    a.play_sequence(seq)
    a.play()
    before = size()
    edits(3000, big=True)
    time.sleep(0.6)
    c.expect(size() == before and size("-wal") > 8 << 20,
             f"while playing, 3,000 edits of 1 KB each went to the log ({size('-wal') >> 20} MB) and the file was left alone")
    a.pause()
    # The writer looks at the log four times a second and the fold is megabytes synced to
    # the drive: waited for, not given a fixed 0.6 s (it took longer once with five other
    # checks writing to the same drive, and nothing was wrong).
    t0 = time.perf_counter()
    while size() <= before and time.perf_counter() - t0 < 10.0:
        time.sleep(0.05)
    c.expect(size() > before, f"once stopped, the log was folded into the file ({before >> 10} KB to {size() >> 10} KB, {time.perf_counter() - t0:.1f} s after the stop)")
    times = edits(n)
    times.sort()
    c.expect(times[-1] < 0.010, f"stopped, no edit waited: median {times[len(times) // 2] * 1e3:.2f} ms, slowest {times[-1] * 1e3:.2f} ms")
    c.expect(size("-wal") < 32 << 20, f"and the log stays small, folded as it goes ({size('-wal') >> 20} MB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", default="/tmp/m7")
    ap.add_argument("--edits", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    os.makedirs(args.dir, exist_ok=True)
    a, b = Engine(args.socket), Engine(args.socket)
    c = Check()
    print(f"clients {a.client} and {b.client}")
    project_writes(c, a, os.path.join(args.dir, "writes.ebproj"), 30000)
    seq = random_edits(c, a, b, os.path.join(args.dir, "stream.ebproj"), args.edits, args.seed)
    transport_and_status(c, a, b, seq)
    slow_subscriber(c, a, os.path.join(args.dir, "stream.ebproj"), a.path, 30000)
    a.close_project()
    if c.fails:
        print(f"M7 stream check: FAIL ({len(c.fails)})")
        for f in c.fails:
            print("  ", f)
        sys.exit(1)
    print("M7 stream check: PASS")


if __name__ == "__main__":
    main()
