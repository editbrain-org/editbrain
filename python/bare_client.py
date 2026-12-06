"""A bare edit system: the engine's mandatory connections (docs/api.md) and nothing else.

    .venv/bin/python python/bare_client.py --media cam.mov --library /tmp/lib --project /tmp/cut.ebp

No editbrain library: a Unix socket (Windows: a named pipe), the protobuf modules generated from proto/
(scripts/gen_python_api.sh), and a Tk window. It opens a project, ingests a file and
makes a clip of it, cuts two pieces of it into a sequence, shows the record monitor in
its own window, plays, and undoes. What happens is read from the state stream, never
polled. It prints JSON lines on stdout (m7_api_check.py reads them): {"window"} once
the window is up, {"parked", "frame"} while it holds a frame until stdin says "next",
and {"done"} at the end with what it saw and every message it sent.
"""

import argparse
import json
import os
import queue
import socket
import struct
import sys
import tempfile
import threading
import time
import tkinter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain.v1 import commands_pb2 as cmd  # noqa: E402  (the protocol's messages only)
from editbrain.v1 import control_pb2 as ctl  # noqa: E402
from editbrain.v1 import state_pb2 as st  # noqa: E402
from editbrain.v1 import stream_pb2 as stream  # noqa: E402
from editbrain.v1 import wire_pb2 as wire  # noqa: E402

F = 705_600_000 * 1001 // 24000  # one frame at 23.976, in flicks
PIECE = 120  # frames in each piece of the cut
A_IN, B_IN = 100, 1000  # where each piece starts in the file


def send(s, msg):
    data = msg.SerializeToString()
    s.sendall(struct.pack("<I", len(data)) + data)


def receive(s):
    head = s.recv(4, socket.MSG_WAITALL)
    if len(head) < 4:
        return None
    n = struct.unpack("<I", head)[0]
    out = wire.ServerMessage()
    out.ParseFromString(s.recv(n, socket.MSG_WAITALL))
    return out


class Pipe:
    """On Windows the engine listens on a named pipe, not a Unix socket: opened as a file,
    with the socket calls used here."""

    def __init__(self, path):
        name = "\\\\.\\pipe\\editbrain-" + "".join("_" if c in "\\/:" else c for c in path)[-200:]
        # Every instance can be busy for a moment (the engine makes the next as it takes a
        # client): waited for, as long as five seconds. The open says only "Invalid argument"
        # then, so WaitNamedPipeW says whether there is one to wait for.
        import ctypes
        import time
        until = time.monotonic() + 5
        while True:
            try:
                self.f = open(name, "r+b", buffering=0)
                return
            except OSError:
                if time.monotonic() >= until or not ctypes.windll.kernel32.WaitNamedPipeW(name, 200):
                    if time.monotonic() >= until:
                        raise
                    time.sleep(0.02)

    def sendall(self, data):
        view = memoryview(data)
        while view:
            view = view[self.f.write(view):]

    def recv(self, n, flags=0):
        out = b""
        while len(out) < n:
            got = self.f.read(n - len(out))
            if not got:
                break
            out += got
            if not flags & socket.MSG_WAITALL:
                break
        return out

    def close(self):
        self.f.close()


def connect(path):
    """The engine's connection at `path`: a Unix socket, or on Windows its named pipe."""
    if os.name == "nt":
        return Pipe(path)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(path)
    return s


class Connection:
    """Commands and queries: each answered by one reply, in order."""

    def __init__(self, path):
        self.s = connect(path)
        self.n = 0
        self.sent = set()  # every kind of message sent, for the check

    def do(self, **kind):
        (name, msg), = kind.items()
        self.n += 1
        self.sent.add(type(msg).__name__)
        send(self.s, wire.ClientMessage(command=cmd.Command(id=self.n, **kind)))
        r = receive(self.s).reply
        if not r.ok:
            raise RuntimeError(f"{name}: {r.error}")
        return r

    def ask(self, **kind):
        (name, msg), = kind.items()
        self.n += 1
        self.sent.add(type(msg).__name__)
        send(self.s, wire.ClientMessage(query=ctl.Query(id=self.n, **kind)))
        r = receive(self.s).query_reply
        if r.error:
            raise RuntimeError(f"{name}: {r.error}")
        return getattr(r, r.WhichOneof("kind"))


class Stream:
    """The state stream, on a second connection, read on a thread of its own."""

    def __init__(self, path):
        self.s = connect(path)
        send(self.s, wire.ClientMessage(subscribe=stream.Subscribe(positions_hz=30)))
        self.events = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while (m := receive(self.s)) is not None:
            self.events.put(m.event)

    def until(self, test, secs, tick=lambda: None):
        """Read events until test(event) is true; returns that event."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            tick()
            try:
                e = self.events.get(timeout=0.02)
            except queue.Empty:
                continue
            if test(e):
                return e
        raise TimeoutError("the stream did not say so in time")


def say(**what):
    print(json.dumps(what), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default=os.environ.get("EDITBRAIN_SOCKET") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "editbrain", "engine.sock"))
    ap.add_argument("--media", required=True)
    ap.add_argument("--library", required=True)
    ap.add_argument("--project", required=True)
    a = ap.parse_args()

    # Connection and state.
    c = Connection(a.socket)
    events = Stream(a.socket)
    c.ask(status=ctl.GetStatus())

    # Media, projects and the timeline.
    c.do(open_project=cmd.OpenProject(path=a.project))
    job = json.loads(c.do(ingest=ctl.Ingest(library=a.library, paths=[a.media])).result_json)[0]["job"]
    mine = lambda j: j.library == a.library and j.job == job  # job numbers are per library
    done = events.until(lambda e: e.HasField("status") and any(mine(j) and j.state in ("done", "rejected", "failed")
                                                                for j in e.status.ingest), 300)
    j = next(j for j in done.status.ingest if mine(j))
    if j.state != "done":
        raise RuntimeError(f"ingest {j.state}: {j.note}")
    clip = c.do(add_clip=cmd.AddClip(name="cam", media=[f"{a.library}#{j.media}"])).created
    seq = c.do(add_sequence=cmd.AddSequence(name="cut", rate_num=24000, rate_den=1001)).created
    c.do(add_track=cmd.AddTrack(sequence=seq, kind=cmd.TRACK_KIND_VIDEO, name="V1"))
    c.do(add_track=cmd.AddTrack(sequence=seq, kind=cmd.TRACK_KIND_AUDIO, name="A1"))
    for source_in, at in ((A_IN, 0), (B_IN, PIECE)):
        edit = dict(kind="overwrite", sequence=seq, clip=clip, tracks=["V1", "A1"], source_in=source_in * F, dur=PIECE * F, at=at * F)
        c.do(edit_source=cmd.EditSource(edit_json=json.dumps(edit)))
    events.until(lambda e: e.HasField("project") and e.project.version > 0, 5)
    cut = json.loads(c.ask(timeline=st.GetTimeline(sequence=seq)).json)

    # A picture path: the engine draws into this window, which never paints itself.
    root = tkinter.Tk()
    root.title("bare client")
    picture = tkinter.Frame(root, width=960, height=540, background="")
    picture.pack()
    root.update()
    window = picture.winfo_id()
    say(window=window)

    # Transport.
    c.do(open_session=ctl.OpenSession(sequence=seq))
    c.do(set_viewer=ctl.SetViewer(window=window, monitor=ctl.RECORD))
    for frame in (PIECE // 2, PIECE + PIECE // 2):
        c.do(seek_frame=ctl.SeekFrame(frame=frame))
        events.until(lambda e: e.HasField("transport") and e.transport.frame == frame, 5, root.update)
        say(parked=True, frame=frame)
        while sys.stdin.readline().strip() != "next":
            pass
    c.do(seek_frame=ctl.SeekFrame(frame=0))
    c.do(set_rate=cmd.SetRate(num=1, den=1))
    positions = []
    t0 = time.monotonic()
    while time.monotonic() - t0 < 4:
        try:
            e = events.until(lambda e: e.HasField("transport") and e.transport.motion_num != 0, 0.1, root.update)
            positions.append(e.transport.frame)
        except TimeoutError:
            pass
    c.do(pause=cmd.Pause())

    # Undo one piece, and see it go.
    c.do(undo=cmd.Undo())
    events.until(lambda e: e.HasField("project"), 5)
    after = json.loads(c.ask(timeline=st.GetTimeline(sequence=seq)).json)

    # Let the engine go before the window closes.
    c.do(set_viewer=ctl.SetViewer(open=False, monitor=ctl.RECORD))
    root.destroy()
    items = lambda t: sum(len(tr["items"]) for tr in t["tracks"])
    say(done=True, items=items(cut), items_after_undo=items(after), positions=len(positions),
        first=positions[0] if positions else None, last=positions[-1] if positions else None, sent=sorted(c.sent))


if __name__ == "__main__":
    main()
