"""The engine's connection as each system has it (editbrain.runtime, crates/platform's
ipc): the Windows named pipe's name and the wrapper the client talks through on it, here
where Windows isn't; and on this system, the engine reached through runtime.connect.

    .venv/bin/python python/runtime_check.py --dir /tmp/runtime

- A socket path names the same pipe as the engine names it (the cases in
  crates/platform/src/ipc.rs's a_pipe_is_named_from_the_socket_path).
- The pipe wrapper (runtime.Pipe), over a socket pair opened as a file as a pipe is on
  Windows: a message sent whole, read back in pieces, the end said as b"".
- The engine answers a status through runtime.connect.
- runtime.monotonic is the engine's clock (its events' at_us): status events, read as
  they come, are stamped just before this side's reading, never after it and the nearest
  within a few milliseconds (on macOS and Windows the system's usual clock for Python is
  another, seconds apart).
"""

import argparse
import io
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="/tmp/runtime")
    ap.parse_args()
    fails = []

    def expect(ok, what):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            fails.append(what)

    print("== the pipe's name")
    cases = [
        (r"C:\Users\ann\AppData\Local\Temp\editbrain\engine.sock", r"\\.\pipe\editbrain-C__Users_ann_AppData_Local_Temp_editbrain_engine.sock"),
        ("/run/user/1000/editbrain/engine.sock", r"\\.\pipe\editbrain-_run_user_1000_editbrain_engine.sock"),
    ]
    for path, want in cases:
        got = runtime.pipe_name(path)
        expect(got == want, f"{path} names {got}")
    long = "C:\\" + "x" * 300 + "\\engine.sock"
    got = runtime.pipe_name(long)
    expect(got.endswith("x_engine.sock") and len(got) == len(r"\\.\pipe\editbrain-") + 200, f"a long path keeps its last 200 characters ({len(got)})")

    print("== what is printed never raises")
    printed(expect)
    print("== the pipe wrapper")
    if os.name == "nt":
        # A socket isn't a file here; the engine's real pipe, below, is the test of it.
        print("  skip a socket pair isn't opened as a file on Windows")
    else:
        wrapper(expect)

    print("== the engine through runtime.connect")
    e = Engine()
    st = e.status()
    expect(st is not None, f"the engine at {e.path} answers")
    # The events' clock: each event is stamped (at_us) as it is sent, and read here moments
    # later, so its stamp lies just before this side's reading as it comes, never after it
    # (Pong's engine_time_us is time since the engine started, another count).
    stream = e.subscribe(topics=["status"])
    lags = []
    end = time.monotonic() + 10
    while len(lags) < 3 and time.monotonic() < end:
        ev = stream.get(timeout=max(0.0, end - time.monotonic()))
        if ev is not None:
            lags.append(runtime.monotonic() - ev.at_us / 1e6)
    stream.close()
    expect(len(lags) >= 3 and min(lags) > -0.001 and min(lags) < 0.005,
           f"the engine's clock is runtime.monotonic's: its events, read as they come, stamped just before ({len(lags)} events, "
           f"{min(lags, default=0) * 1e3:+.3f} to {max(lags, default=0) * 1e3:+.3f} ms before; the least under 5, none after)")

    print(f"Runtime check: {'FAIL' if fails else 'PASS'}")
    return 1 if fails else 0


def printed(expect):
    """A stream in Windows' code page, as an installed release's output is there: a
    status line with "▸" raised and ended the action that said it."""
    line, keep, real = "Settings ▸ Media → x", [], (sys.stdout, sys.stderr)
    try:
        # A line ends as a text stream ends it on this system (Windows: CR LF).
        end = os.linesep.encode()
        for utf8, want in ((True, line.encode("utf-8") + end), (False, b"Settings ? Media ? x" + end)):
            raw = io.BytesIO()
            keep.append(io.TextIOWrapper(raw, encoding="cp1252"))
            sys.stdout = keep[-1]
            runtime.plain_output(utf8=utf8)
            try:
                print(line)
                sys.stdout.flush()
                got = raw.getvalue()
            except UnicodeEncodeError as ex:
                got = repr(ex).encode()
            sys.stdout = real[0]
            expect(got == want, f"a line the code page lacks, {'as UTF-8 (a log)' if utf8 else 'in the reader\'s encoding, what it lacks as ?'} ({got!r})")
        sys.stdout = sys.stderr = None
        runtime.plain_output()
        ok = sys.stdout is not None and sys.stderr is not None
        try:
            print(line)
        except Exception:  # noqa: BLE001
            ok = False
    finally:
        sys.stdout, sys.stderr = real
    expect(ok, "no console at all (pythonw): printed to nothing")


def wrapper(expect):
    """runtime.Pipe over a socket pair opened as a file, as a pipe is on Windows."""
    a, b = socket.socketpair()
    if sys.platform == "darwin":
        # A socket pair holds 8 KiB here until told otherwise: the whole message is sent
        # before any of it is read, so the pair is made to hold it.
        for s in (a, b):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 18)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
    pa, pb = runtime.Pipe(io.FileIO(a.detach(), "r+b")), runtime.Pipe(io.FileIO(b.detach(), "r+b"))
    msg = bytes(range(256)) * 300
    pa.sendall(msg)
    got = bytearray()
    while len(got) < len(msg):
        chunk = pb.recv(4096)
        if not chunk:
            break
        got += chunk
    expect(bytes(got) == msg, f"{len(msg)} bytes sent whole, read back in pieces ({len(got)})")
    pa.shutdown(socket.SHUT_RDWR)
    pa.close()
    expect(pb.recv(10) == b"", "the other end closed: read as the end (b\"\")")
    pb.close()


if __name__ == "__main__":
    sys.exit(main())
