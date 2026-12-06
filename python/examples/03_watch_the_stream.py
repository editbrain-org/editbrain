"""The state stream: what changes, whoever changes it.

    .venv/bin/python python/examples/03_watch_the_stream.py --dir /tmp/eb-example

Subscribes on a connection of its own, then makes edits on another (as a second
client would) and prints the events they cause: each command's done event, and the
project's updates with the version they bring it to. A new subscriber is first sent the
state as it is now (status, transport and project, whatever the topics); once that has
come, nothing after it is missed, and subscribe() returns only then. An event is
published before the reply to the command that caused it, so by the time a command
returns its events are on the stream.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine()
    e.open_project(os.path.join(a.dir, "stream.ebp"))
    events = e.subscribe(topics=["project", "commands"])
    # The state as it is comes first, whatever the topics: status, transport, project.
    first = None
    for _ in range(3):
        first = events.get(timeout=5.0)
        if first is None or first.WhichOneof("kind") == "project":
            break
    if first is None or first.WhichOneof("kind") != "project":
        sys.exit("the stream did not start with the project as it is")
    print(f"event {first.seq}: subscribed; the project is at version {first.project.version}")
    seq = e.add_sequence("watched", (25, 1))
    e.add_track(seq, "video", "V1")
    e.undo()
    seen = 0
    while (ev := events.get(timeout=1.0)) is not None:
        kind = ev.WhichOneof("kind")
        detail = getattr(ev, kind)
        if kind == "project":
            print(f"event {ev.seq}: project now at version {detail.version}")
        elif kind == "command":
            print(f"event {ev.seq}: {detail.name} from client {detail.client}, ok {detail.ok}")
        seen += 1
    events.close()
    e.close_project()
    if not seen:
        sys.exit("no events came")


if __name__ == "__main__":
    main()
