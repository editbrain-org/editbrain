"""Talking to the engine with nothing but a socket and the generated protobuf modules.

    .venv/bin/python python/examples/01_the_wire.py

Every message either way is a 4-byte little-endian length and then that many bytes of
protobuf: a ClientMessage out, a ServerMessage back with the same id. This asks the
engine for its status and prints a little of it; any language with protobuf can do the
same (the modules come from proto/ with protoc).
"""

import os
import socket
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.v1 import control_pb2 as ctl  # noqa: E402
from editbrain.v1 import wire_pb2 as wire  # noqa: E402


def send(sock, message):
    data = message.SerializeToString()
    sock.sendall(struct.pack("<I", len(data)) + data)


def receive(sock):
    def exactly(n):
        out = b""
        while len(out) < n:
            chunk = sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("the engine closed the connection")
            out += chunk
        return out
    (n,) = struct.unpack("<I", exactly(4))
    reply = wire.ServerMessage()
    reply.ParseFromString(exactly(n))
    return reply


class Pipe:
    """On Windows the engine's named pipe, opened as a file, with the socket calls used here."""

    def __init__(self, f):
        self.f = f

    def sendall(self, data):
        self.f.write(data)

    def recv(self, n):
        return self.f.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.f.close()


def main():
    path = os.environ.get("EDITBRAIN_SOCKET") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "editbrain", "engine.sock")
    # On Windows the engine listens on a named pipe named from that path, opened as a file.
    if os.name == "nt":
        pipe = r"\\.\pipe\editbrain-" + "".join("_" if c in "\\/:" else c for c in path)[-200:]
        sock = Pipe(open(pipe, "r+b", buffering=0))
    else:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(path)
    with sock:
        send(sock, wire.ClientMessage(query=ctl.Query(id=1, status=ctl.GetStatus())))
        reply = receive(sock).query_reply
        if reply.error:
            sys.exit(f"the engine said: {reply.error}")
        s = reply.status
        print(f"reply to query {reply.id}: session open {s.session_open}, renders go to {s.output_folder or '~/Videos'}, "
              f"{len(s.renders)} renders and {len(s.ingest)} ingest jobs listed")


if __name__ == "__main__":
    main()
