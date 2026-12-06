"""Play an edited sequence in the viewer for a look and a listen: the sync clip from
scripts/sync_media.sh cut into pieces, each with its own sound, and one piece of
10-bit HD in the middle (another format on the same track). Every flash should land
on its beep, across every cut. Then the keyboard is yours (J/K/L, space, arrows).

    .venv/bin/python python/m6_view.py --library <m5 lib>

--edit-while-playing inserts a piece of the sync clip a few seconds ahead of the
playhead every few seconds, to see and hear edits land while it plays.

It starts the engine if none is running and stops it again on Ctrl+C. The project is
written to --project (by default a fresh m6_view.ebproj in the library's parent).
"""

import argparse
import os
import shutil
import time

from m5_view import Engine, by_name, start_engine  # also puts editbrain_api on the path
from editbrain.client import frame_flicks, media_key  # noqa: E402

RATE = (24000, 1001)
F = frame_flicks(RATE)


def build(e, lib, media, path):
    for ext in ("", "-wal", "-shm"):
        try:
            os.remove(path + ext)
        except FileNotFoundError:
            pass
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    named = by_name(media)
    sync, hd10 = media_key(lib, named["sync"].id), media_key(lib, named["hd10_1"].id)
    seq = e.add_sequence("m6 view", RATE)
    v1 = e.add_track(seq, "video", "V1")
    a1 = e.add_track(seq, "audio", "A1")
    a2 = e.add_track(seq, "audio", "A2")
    e.set_property(a1, "editbrain.pan", -1.0)
    e.set_property(a2, "editbrain.pan", 1.0)
    # Pieces of 60 frames from all over the clip: the flash falls at a different point
    # in each, so every cut moves it. The 10-bit piece is quiet test tone.
    e.begin("build the m6 view sequence")
    at = 0
    for n, src in enumerate([0, 1000, 2510, 517, 3333, None, 4001, 1234, 6007, 90]):
        key, src, dur = (hd10, 2000, 48) if src is None else (sync, src, 60)
        for t in (v1, a1, a2):
            e.overwrite(t, at * F, key, src * F, dur * F)
        at += dur
    e.commit()
    return seq, (v1, a1, a2), sync


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--library", required=True)
    ap.add_argument("--project")
    ap.add_argument("--space", choices=["half", "full"], default="half")
    ap.add_argument("--edit-while-playing", action="store_true")
    a = ap.parse_args()
    e, started = start_engine(a.socket)
    try:
        media = e.list_media(a.library)
        path = a.project or os.path.join(os.path.dirname(os.path.abspath(a.library)), "m6_view.ebproj")
        seq, tracks, sync = build(e, a.library, media, path)
        e.set_working_space(a.space)
        e.play_sequence(seq)
        while e.status().decode.warming:
            time.sleep(0.05)
        e.viewer(True, 1280, 720)
        st = e.status()
        print(f"{path}: {st.end_frame} frames, {len(st.layers)} layers on V1 (8-bit and 10-bit HD). Keys:")
        for k, v in sorted(e.key_bindings().items()):
            print(f"  {k:12} {v}")
        print("Click the viewer window to give it the keyboard. Ctrl+C here closes it.")
        n = 0
        while True:
            time.sleep(4)
            if a.edit_while_playing:
                st = e.status()
                at = st.frame + 72
                n += 1
                for t in tracks:
                    e.insert(t, at * F, sync, (200 + 300 * n) * F, 24 * F, label="insert while playing")
                print(f"inserted 24 frames at frame {at}, playing at frame {st.frame}")
    except KeyboardInterrupt:
        pass
    finally:
        try:
            e.viewer(False)
            e.close_project()
        except Exception:
            pass
        if started:
            started.terminate()
            started.wait()
            print("engine stopped")


if __name__ == "__main__":
    main()
