"""Sound channels' roles: shown, and set by hand (SetChannels).

    .venv/bin/python python/channels_check.py --dir /tmp/channels

A stereo tone (440 Hz left, 660 Hz right) and a mono one, ingested and made clips.
- GetClips: the stereo clip's roles are FL, FR from the file, "Stereo"; the mono one's
  "Mono".
- Cut in on A1 and A2: GetTimeline says each piece's role (FL, FR) and where it plays
  (pan -1 and 1); the mixer plays A1 to the left alone and A2 to the right.
- The clip set to mono: "2 mono", its pieces with no role, playing at their track's pan
  (the center), as one undo step; undone, stereo again; "auto" is the file's again.
- Two mono pieces on A3 and A4 set to stereo by hand: FL on A3, FR on A4, each the item's
  own; three set to 5.1 take FL, FR, FC in track order; an item's own pan still wins.
- Refused: clips and items together, a title, an unknown layout.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("channels")
FLICKS = 705_600_000
F = FLICKS // 24


def tone(path, expr):
    if not os.path.isfile(path):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc={expr}:s=48000:d=10",
                        "-c:a", "pcm_s24le", path], check=True)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    stereo = tone(os.path.join(a.dir, "stereo.wav"), "0.1*sin(2*PI*440*t)|0.1*sin(2*PI*660*t)")
    mono = tone(os.path.join(a.dir, "mono.wav"), "0.1*sin(2*PI*1000*t)")
    library = fresh_library(LIBRARIES)
    try:
        keys = []
        for job in e.ingest(library, [stereo, mono]):
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            c.expect(j.state == "done", f"ingested ({j.state}: {j.note})")
            keys.append(j.key)
        e.close_project()
        path = os.path.join(a.dir, "channels.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        sclip, mclip = e.add_clip("stereo", keys[0]), e.add_clip("mono", keys[1])

        def clip_row(clip):
            return e.clips([clip])[0]

        print("== shown")
        r, m = clip_row(sclip), clip_row(mclip)
        c.expect(r["roles"] == ["FL", "FR"] and r["channels"] == "Stereo", f"the stereo clip: FL, FR from the file, Stereo ({r['roles']}, {r['channels']})")
        c.expect(m["channels"] == "Mono", f"the mono clip: Mono ({m['roles']}, {m['channels']})")
        seq = e.add_sequence("channels", (24, 1))
        a1, a2, a3, a4, a5 = (e.add_track(seq, "audio", f"A{n}") for n in range(1, 6))
        e.set_monitor("record")
        e.play_sequence(seq)
        e.seek_frame(10)
        e.edit_source("overwrite", seq, sclip, ["A1", "A2"], 0, 120 * F, 0, patch={"A1": a1, "A2": a2})

        def rows():
            return {t["id"]: t["items"] for t in e.timeline(seq)["tracks"]}

        def lanes(track):
            time.sleep(0.2)
            return [(round(l.left, 3), round(l.right, 3)) for l in e.status().mix if l.track == track]
        got = rows()
        p1, p2 = got[a1][0], got[a2][0]
        c.expect((p1["role"], p1["pan"], p2["role"], p2["pan"]) == ("FL", -1.0, "FR", 1.0), f"its pieces say their roles and where they play ({p1['role']} {p1['pan']}, {p2['role']} {p2['pan']})")
        c.expect(lanes(a1) == [(1.0, 0.0)] and lanes(a2) == [(0.0, 1.0)], f"A1 plays to the left alone, A2 to the right ({lanes(a1)}, {lanes(a2)})")

        print("== a clip set by hand")
        version = e.project()["version"]
        got = e.set_channels(sclip, "mono")
        r = clip_row(sclip)
        c.expect(got == [{"id": sclip, "roles": [None, None]}] and r["channels"] == "2 mono", f"set to mono: 2 mono ({got}, {r['channels']})")
        got = rows()
        c.expect(got[a1][0]["role"] is None and got[a1][0]["pan"] == 0.0 and got[a2][0]["pan"] == 0.0, "its pieces have no role and play at their track's pan, the center")
        c.expect(lanes(a1) == [(0.707, 0.707)], f"A1 now plays in the middle ({lanes(a1)})")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        e.undo()
        c.expect(clip_row(sclip)["channels"] == "Stereo" and lanes(a1) == [(1.0, 0.0)], "undone: stereo again")
        e.set_channels(sclip, "mono")
        e.set_channels(sclip, "auto")
        c.expect(clip_row(sclip)["roles"] == ["FL", "FR"], f"auto: the file's again ({clip_row(sclip)['roles']})")

        print("== items set by hand")
        e.edit_source("overwrite", seq, mclip, ["A1"], 0, 120 * F, 0, patch={"A1": a4})
        e.edit_source("overwrite", seq, mclip, ["A1"], 0, 120 * F, 0, patch={"A1": a3})
        e.edit_source("overwrite", seq, mclip, ["A1"], 0, 120 * F, 0, patch={"A1": a5})
        got = rows()
        q3, q4, q5 = got[a3][0]["id"], got[a4][0]["id"], got[a5][0]["id"]
        back = e.set_channels([q4, q3], "stereo")
        got = rows()
        c.expect(back == [{"id": q3, "role": "FL"}, {"id": q4, "role": "FR"}] and (got[a3][0]["pan"], got[a4][0]["pan"]) == (-1.0, 1.0),
                 f"two mono pieces set to stereo: FL on A3, FR on A4, in track order ({back})")
        c.expect(got[a3][0]["props"].get("editbrain.role") == "FL" and clip_row(mclip)["channels"] == "Mono", "each the item's own; the clip is left as it was")
        c.expect(lanes(a3) == [(1.0, 0.0)], f"A3 plays to the left alone ({lanes(a3)})")
        back = e.set_channels([q5, q4, q3], "5.1")
        c.expect([b["role"] for b in back] == ["FL", "FR", "FC"], f"three set to 5.1: FL, FR, FC in track order ({back})")
        e.set_property(q3, "editbrain.pan", 0.5)
        c.expect(rows()[a3][0]["pan"] == 0.5, "an item's own pan still wins over its role")
        e.set_channels([q3, q4, q5], "auto")
        c.expect(all("editbrain.role" not in i["props"] for t in (a3, a4, a5) for i in rows()[t]), "auto takes the items' own roles away")

        print("== refused")
        title = e.add_title("t", {"text": "hello"})
        for what, call in (("clips and items together", lambda: e.set_channels([sclip, q3], "stereo")),
                           ("an unknown layout", lambda: e.set_channels(sclip, "7.1")),
                           ("a title", lambda: e.set_channels(title, "stereo"))):
            try:
                call()
                c.expect(False, f"{what}: refused")
            except Exception as ex:  # noqa: BLE001
                c.expect(True, f"{what}: refused ({ex})")
    finally:
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        e.close_project()
    print(f"Channels check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
