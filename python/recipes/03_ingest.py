"""Ingest a folder of footage, with transcripts and faces, wait for it, and put its clips in a bin.

    .venv/bin/python python/recipes/03_ingest.py --folder /media/card --bin 12 --transcribe --faces

Ingest, transcription and the face search run in the engine's background; each has a
call that waits for it. A file the library has already is not ingested twice: its job
comes back done. Prints the clips' ids.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


# recipe
def ingest(e, folder, bin, library="", transcribe=True, faces=True):
    """Every file under `folder` into `library` ("": the open project's own), and a clip
    of each in the bin: the clips' ids. A file that did not go in is said, not raised."""
    jobs = e.wait_ingest(e.ingest(library, [folder], transcribe=transcribe, faces=faces))
    for j in jobs:
        if j["state"] != "done":
            print(f"{j['source']}: {j['state']} {j['note']}", file=sys.stderr)
    keys = [j["key"] for j in jobs if j["state"] == "done"]
    if transcribe:
        for t in e.wait_transcribe(keys):  # the words said, with who speaks them
            if t["state"] not in ("done", ""):
                print(f"{t['key']}: transcript {t['state']} {t['note']}", file=sys.stderr)
    if faces:
        e.wait_faces()  # who is in each picture
    names = {j["key"]: os.path.splitext(os.path.basename(j["source"]))[0] for j in jobs}
    return e.put_in_bin(bin, media=[{"key": k, "name": names[k]} for k in keys])["made"]
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folder", required=True, help="the footage: a folder taken whole, or a file")
    ap.add_argument("--bin", type=int, required=True, help="the bin's id (02_project_and_bin.py prints it)")
    ap.add_argument("--library", default="", help="a library's folder or id; none: the open project's own")
    ap.add_argument("--transcribe", action="store_true", help="transcribe each file's speech")
    ap.add_argument("--faces", action="store_true", help="find who is in each picture")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    e = Engine(a.socket)
    print(*ingest(e, a.folder, a.bin, a.library, a.transcribe, a.faces))


if __name__ == "__main__":
    main()
