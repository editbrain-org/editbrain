"""Start an engine alone, with a socket and settings of its own, ask it something, stop it.

    .venv/bin/python python/recipes/01_start_engine.py --dir /tmp/eb

No shell is started and none is needed: the engine does everything, and
`editbrain.client.Engine` has a method for each command and query. An engine started
this way never touches the editbrain a person has open, which listens on another socket
and keeps its settings elsewhere. With --keep it is left running, and says its socket.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine  # noqa: E402


# recipe
def start(folder):
    """An engine of the script's own: (its process, its socket, the client). Its settings,
    preferences and library list are kept in `folder`, not in the person's own."""
    config = os.path.join(folder, "config")
    os.makedirs(config, exist_ok=True)
    sock = os.path.join(tempfile.mkdtemp(prefix="eb-"), "engine.sock")  # (a socket's path is short: 107 bytes at most)
    env = {**os.environ, "EDITBRAIN_SOCKET": sock, "EDITBRAIN_CONFIG": config}
    with open(os.path.join(folder, "engine.log"), "a", encoding="utf-8") as log:
        process = subprocess.Popen([runtime.program("editbrain-engine")], env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   start_new_session=True)
    for _ in range(100):
        try:
            return process, sock, Engine(sock)
        except OSError:  # not listening yet
            time.sleep(0.1)
    process.kill()
    raise RuntimeError(f"the engine did not start: {os.path.join(folder, 'engine.log')} says why")  # not text: an example for whoever writes a script


def stop(process, sock, e):
    """Stop it: every change is saved already, renders and ingests still going are canceled."""
    e.stop_engine()
    process.wait(timeout=30)
    shutil.rmtree(os.path.dirname(sock), ignore_errors=True)
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", required=True, help="a folder for the engine's settings and log")
    ap.add_argument("--keep", action="store_true", help="leave the engine running")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    process, sock, e = start(a.dir)
    try:
        st = e.status()
        print(f"an engine alone on {sock}: machine {st.machine!r}, {len(st.media_locations)} media locations, {'a' if e.project(header=True).get('open') else 'no'} project open")
    except BaseException:
        stop(process, sock, e)
        raise
    if a.keep:
        print(f"left running: EDITBRAIN_SOCKET={sock} for the other recipes, or Engine({sock!r})")
        return
    stop(process, sock, e)
    print("stopped")


if __name__ == "__main__":
    main()
