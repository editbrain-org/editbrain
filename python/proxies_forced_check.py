"""A forced proxy size: where it isn't made, the original shows and the layer says so
(the monitor's "No Proxy"); Make missing proxies makes what's lacking.

    .venv/bin/python python/proxies_forced_check.py --dir /tmp/forced

A 1280x720 clip, 8 seconds, ingested into a fresh library, played as a session of one layer:
- Always quarter, parked on frame 30: the layer says its quarter proxy isn't made and names
  the file, showing the original in its place.
- Make missing proxies of it: the quarter proxy is made, and the layer shows it, its
  pieces opened as read (no more than 2048 proxy pieces open in all).
- Asked again, nothing is queued: it isn't missing any more.
- Auto again: nothing said missing.
- A media location of its own: with this machine on Auto and the clip's location set to
  quarter, a fresh clip there says its quarter isn't made; the location set back to this
  machine's choice, it plays as Auto again. A location making quarter at ingest: a file
  ingested there gets its quarter proxy made, untouched.
- Read speeds: the location measured in the background gives a speed. Set by hand to
  1 MB/s, Auto plays the clip from its quarter proxy, parked too (its location can't read
  the original fast enough); set fast, the original again once parked. A render of the
  sequence reads from that location for longer than the sequence lasts, at 1 MB/s.
- In a project, a sequence cutting the clip in: Make missing proxies of the sequence at
  half queues its half proxy; of a bin holding it, the same. An eighth can't be made of
  720p (DNxHR's least size), so forced eighth shows the original and says nothing.
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("proxies-forced")
FLICKS = 705_600_000


def until(f, secs, step=0.1):
    t0 = time.time()
    while time.time() - t0 < secs:
        v = f()
        if v:
            return v, time.time() - t0
        time.sleep(step)
    return None, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    src = os.path.join(a.dir, "shot.mov")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=8", "-c:v", "prores_ks", "-profile:v", "1", src], check=True)
    library = fresh_library(LIBRARIES)
    measured = where = None
    try:
        # (Copied into the library as it is: ProRes is cut where it is, and this check is of media in the location.)
        job = e.ingest(library, [src], transcribe=False, copy=True)[0]
        j, _ = until(lambda: next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"] and j.state in ("done", "failed", "rejected")), None), 300, 0.2)
        c.expect(j is not None and j.state == "done", f"ingested ({j.state if j else None})")
        key = j.key
        mid = int(key.split("#")[1])

        print("== always quarter")
        e.set_proxy("quarter")
        e.open_session((24, 1), (1280, 720), [(library, mid, 0, "fit")])
        e.seek_frame(30)
        # Said and shown: the session's first picture comes a moment after it opens.
        lay, secs = until(lambda: next((l for l in e.status().layers if l.proxy_not_made and l.media), None), 5)
        c.expect(lay is not None and lay.proxy_not_made == "quarter-lb" and lay.not_made_file.endswith(".mov"),
                 f"parked, the layer says its quarter proxy isn't made, naming the file ({lay.proxy_not_made if lay else None}, {lay.not_made_file if lay else None})")
        c.expect(lay is not None and lay.media != "" and lay.proxy == "" and lay.shown_frame >= 0, f"the original shows in its place ({lay.media if lay else None!r})")

        print("== make missing proxies")
        e.make_proxies(media=[key], missing=True)
        shown, secs = until(lambda: next((l for l in e.status().layers if l.proxy == "quarter-lb" and not l.proxy_not_made), None), 120, 0.25)
        c.expect(shown is not None, f"the quarter proxy made and shown ({secs:.1f} s)")
        n = e.status().open_proxy_pieces
        c.expect(0 < n <= 2048, f"its pieces opened as read, no more than 2048 open in all ({n})")
        done, _ = until(lambda: not e.status().proxy_maker.queued and not e.status().proxy_maker.making, 120, 0.25)
        e.make_proxies(media=[key], missing=True)
        q = list(e.status().proxy_maker.queued)
        c.expect(not q, f"asked again, nothing queued: none missing ({q})")
        e.set_proxy("auto")
        time.sleep(0.3)
        c.expect(not any(l.proxy_not_made for l in e.status().layers), "Auto: nothing said missing")

        print("== by media location")
        # The deepest media location holding the library: the one the engine reads it by.
        where = max((n for n, at in e.status().media_locations.items() if os.path.realpath(library).startswith(os.path.join(os.path.realpath(at), ""))),
                    key=lambda n: len(os.path.realpath(e.status().media_locations[n])))
        src2 = os.path.join(a.dir, "shot2.mov")
        if not os.path.isfile(src2):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=6", "-c:v", "prores_ks", "-profile:v", "1", src2], check=True)
        e.set_location_proxy(where, ingest="quarter")
        c.expect(e.status().location_ingest_proxy.get(where) == "quarter", f"{where} makes quarter at ingest ({dict(e.status().location_ingest_proxy)})")
        job2 = e.ingest(library, [src2], transcribe=False, copy=True)[0]
        j2, _ = until(lambda: next((j for j in e.status().ingest if j.library == job2["library"] and j.job == job2["job"] and j.state in ("done", "failed", "rejected")), None), 300, 0.2)
        key2 = j2.key
        q, _ = until(lambda: any(key2 in x and "quarter" in x for x in list(e.status().proxy_maker.queued) + [e.status().proxy_maker.making]) or None, 30, 0.02)
        until(lambda: not e.status().proxy_maker.queued and not e.status().proxy_maker.making, 120, 0.25)
        e.set_proxy("quarter")
        e.open_session((24, 1), (1280, 720), [(library, int(key2.split("#")[1]), 0, "fit")])
        e.seek_frame(20)
        shown, secs = until(lambda: next((l for l in e.status().layers if l.proxy == "quarter-lb"), None), 5)
        c.expect(shown is not None, f"ingested there, its quarter proxy made without asking (queued: {bool(q)})")
        e.set_location_proxy(where, ingest="")
        e.set_proxy("auto")
        e.set_location_proxy(where, mode="quarter")
        c.expect(e.status().location_proxy.get(where) == "quarter" and e.status().proxy == "auto", f"{where} plays quarter, this machine Auto ({dict(e.status().location_proxy)}, {e.status().proxy})")
        # The first clip has a quarter but no half: the location playing half says so.
        e.set_location_proxy(where, mode="half")
        e.open_session((24, 1), (1280, 720), [(library, mid, 0, "fit")])
        e.seek_frame(20)
        lay, _ = until(lambda: next((l for l in e.status().layers if l.proxy_not_made), None), 5)
        c.expect(lay is not None and lay.proxy_not_made == "half-lb", f"the location's half, not made: said so ({lay.proxy_not_made if lay else None})")
        e.set_location_proxy(where, mode="")
        time.sleep(0.3)
        c.expect(not any(l.proxy_not_made for l in e.status().layers) and where not in e.status().location_proxy,
                 "back to this machine's choice (Auto): nothing said missing")

        print("== read speeds")
        e.measure_location(where)
        got, secs = until(lambda: where not in e.status().location_measuring and e.status().location_read_mb_s.get(where, 0) > 0 or None, 60, 0.1)
        c.expect(got, f"{where} measured: {e.status().location_read_mb_s.get(where, 0):.0f} MB/s ({secs:.1f} s)")
        measured = e.status().location_read_mb_s.get(where, 0)
        e.measure_location(where, mb_s=1)
        # The last section's session decides at 1 MB/s first: the new one, its clip with
        # the same live id, must be decided afresh (it once kept the old one's decision).
        time.sleep(0.3)
        e.open_session((24, 1), (1280, 720), [(library, mid, 0, "fit")])
        e.seek_frame(40)
        lay, secs = until(lambda: next((l for l in e.status().layers if l.proxy == "quarter-lb"), None), 5)
        time.sleep(1.5)
        lay2 = e.status().layers[0]
        ok = lay is not None and lay2.proxy == "quarter-lb"
        c.expect(ok, f"at 1 MB/s Auto plays its quarter, parked too ({lay2.proxy!r} after 1.5 s parked)")
        if not ok:
            st = e.status()
            print("   layer:", str(lay2).replace("\n", " "))
            print("   proxy:", st.proxy, dict(st.location_proxy), dict(st.location_read_mb_s), "viewer:", str(st.viewer).replace("\n", " ")[:300])
            print("   budget:", str(st.proxy_budget).replace("\n", " ")[:400])
        e.measure_location(where, mb_s=100000)
        back, secs = until(lambda: e.status().layers[0].proxy == "" or None, 5)
        c.expect(back, f"fast again: the original once parked ({secs:.1f} s)")

        print("== a sequence, a bin")
        proj = os.path.join(a.dir, "forced.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(proj + ext):
                os.remove(proj + ext)
        import shutil
        shutil.rmtree(os.path.splitext(proj)[0] + " Bins", ignore_errors=True)
        e.open_project(proj)
        clip = e.add_clip("shot", key)
        seq = e.add_sequence("Reel", (24, 1), size=(1280, 720))
        v1 = e.add_track(seq, "video", "V1")
        e.apply_changes([{"AddItem": {"track": v1, "item": {"id": 9_000_000_001, "start": 0, "dur": 48 * FLICKS // 24,
                          "source": {"Clip": {"clip": clip, "track": "V1"}}, "source_in": 0, "slip": 0, "props": {}}}}], label="cut")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Shots", "editbrain.contents": [clip]})
        e.set_proxy("half")
        e.make_proxies(sequence=seq, missing=True)
        q = list(e.status().proxy_maker.queued) + [e.status().proxy_maker.making]
        c.expect(any(key in x for x in q), f"the sequence's missing half proxy queued ({q})")
        e.cancel_proxies([key])
        e.make_proxies(bin=b, missing=True)
        q = list(e.status().proxy_maker.queued) + [e.status().proxy_maker.making]
        c.expect(any(key in x for x in q), f"and the bin's ({q})")
        e.cancel_proxies([key])
        e.measure_location(where, mb_s=1)
        r = e.render_reads(seq)
        x = next((x for x in r["reads"] if x["location"] == where), None)
        c.expect(x and x["bytes"] > 0 and x["seconds"] > r["seconds"] > 1.9,
                 f"a render reads {x['bytes'] if x else 0} bytes from {where}: {x['seconds'] if x else 0:.1f} s at 1 MB/s, for {r['seconds']:.1f} s of sequence")
        half = e.render_reads(seq, 0, FLICKS)
        hx = next((x for x in half["reads"] if x["location"] == where), None)
        c.expect(hx and x and abs(hx["bytes"] * 2 - x["bytes"]) < x["bytes"] * 0.1 and abs(half["seconds"] - 1.0) < 1e-6, f"its first second, half that ({hx['bytes'] if hx else 0})")
        e.measure_location(where, mb_s=measured)
        e.set_proxy("eighth")
        e.play_sequence(seq)
        e.seek_frame(10)
        time.sleep(0.5)
        lays = e.status().layers
        c.expect(lays and not lays[0].proxy_not_made, f"an eighth of 720p can't be made: forced eighth shows the original, saying nothing ({[l.proxy_not_made for l in lays]})")
        e.close_project()
    finally:
        try:
            if measured:
                e.measure_location(where, mb_s=measured)
            for n in list(e.status().location_proxy) + list(e.status().location_ingest_proxy):
                e.set_location_proxy(n, mode="", ingest="")
            e.set_proxy("auto")
            e.cancel_proxies([])
        except Exception:  # noqa: BLE001
            pass
    print(f"Proxies forced check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
