#!/usr/bin/env python3
"""M5b check: proxies, driven only through the engine's socket.

Step 2: proxy frames shown in place of originals. The M5 UHD mix (one UHD 10-bit layer
under four HD layers, all 1:1 on a UHD canvas) is shown with originals, then half and
quarter proxies. Each frame's number is read back off the composited canvas at the
rectangle the engine reports for each visible layer, so a proxy frame has to be the
right frame, scaled up to land exactly where the original does. The choice changes
while parked and while playing, and a clip with proxies for only part of its length
shows its original where none is made yet.

Needs half and quarter proxies of the mix clips, and half proxies of the first 480
frames of hd8_3 (the check makes those if they are missing):
    editbrain-ingest --library <m5/lib> proxy make <ids> --spec half --spec quarter

Usage: start the engine (target/release/editbrain-engine), then
    .venv/bin/python python/m5b_check.py --library <m5/lib>
"""

import argparse
import os
import random
import subprocess
import sys
import time

from m5_check import RATE, Check, by_name, runs  # also puts editbrain_api on the path
from editbrain.client import Engine  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INGEST = os.path.join(HERE, "..", "target", "release", "editbrain-ingest")
SHOWN = {"off": "", "half": "half-lb", "quarter": "quarter-lb"}


def proxies_of(e, layer_count):
    return [l.proxy for l in e.status().layers[:layer_count]]


def wait_for(e, ok, timeout=3.0):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        s = e.status()
        if ok(s):
            return s
        time.sleep(0.005)
    return None


def shown_frames(e, c, run, choices, frames):
    print("== the same frames from originals, half and quarter proxies")
    n = len(run["layers"])
    rects = {}
    for choice in choices:
        e.set_proxy(choice)
        e.evict_caches()
        bad = 0
        for f in frames:
            e.scrub_to(f)
            # Each layer placed too: the shown frame reads 0 before any picture is shown, so
            # frame 0, first after a switch, was "shown" before its layers had a place.
            s = wait_for(e, lambda s: s.pacer.shown_frame == f and proxies_of(e, n) == [SHOWN[choice]] * n and all(s.layers[i].width > 0 for i in run["visible"]))
            if s is None:
                c.fail(f"{'originals' if choice == 'off' else choice}: frame {f} never showed from {SHOWN[choice] or 'the originals'} on every layer "
                       f"(showing {e.status().pacer.shown_frame} from {proxies_of(e, n)})")
                bad += 1
                continue
            if not c.verify_codes(f"{'originals' if choice == 'off' else choice} at frame {f}"):
                bad += 1
        rects[choice] = [(l.x, l.y, l.width, l.height) for l in e.status().layers]
        print(f"  {'originals' if choice == 'off' else choice:9}: {len(frames)} frames, every visible layer shows the right frame code"
              + ("" if not bad else f" except {bad}") + f"; layer rects {rects[choice][0]} (UHD), {rects[choice][4]} (top HD)")
    if len({tuple(r) for r in rects.values()}) != 1:
        c.fail(f"layers land in different places with proxies: {rects}")
    else:
        print("  every layer lands on the same canvas rectangle with originals and proxies")


def switch_parked(e, c, run):
    print("== changing the proxy while parked shows at once, on the same frame")
    n = len(run["layers"])
    e.set_proxy("off")
    e.seek_frame(1234)
    wait_for(e, lambda s: s.pacer.shown_frame == 1234)
    for choice in ("quarter", "half", "off"):
        t0 = time.perf_counter()
        e.set_proxy(choice)
        s = wait_for(e, lambda s: proxies_of(e, n) == [SHOWN[choice]] * n)
        took = (time.perf_counter() - t0) * 1000
        if s is None or s.pacer.shown_frame != 1234:
            c.fail(f"parked on 1234, {'originals' if choice == 'off' else choice} did not show (showing {e.status().pacer.shown_frame} from {proxies_of(e, n)})")
            continue
        c.verify_codes(f"parked, {'originals' if choice == 'off' else choice}")
        print(f"  {'originals' if choice == 'off' else choice:9}: on screen in {took:.0f} ms, still frame 1234, codes right")


def switch_playing(e, c, run, seconds=3):
    print("== changing the proxy while playing")
    n = len(run["layers"])
    e.set_proxy("quarter")
    e.evict_caches()
    e.seek_frame(2000)
    wait_for(e, lambda s: s.pacer.shown_frame == 2000)
    time.sleep(0.5)
    e.play()
    time.sleep(1)
    for choice in ("half", "quarter", "half"):
        c.reset()
        e.set_proxy(choice)
        time.sleep(seconds)
        s = e.status()
        took = proxies_of(e, n) == [SHOWN[choice]] * n
        line = c.clean(s, f"changing to {choice} while playing", forgiven=(2, 2, 2))
        print(f"  to {choice:8}: {'took over' if took else 'DID NOT take over'}, {s.pacer.frames_shown} pictures in {seconds} s; {line}")
        if not took:
            c.fail(f"while playing, {choice} did not take over: {proxies_of(e, n)}")
    # Originals while playing: the UHD mix leaves this CPU no slack to fill an emptied
    # pipeline (M5's limit), so originals come back only when parked. Measured, not judged.
    e.reset_stats()
    e.set_proxy("off")
    time.sleep(seconds)
    s = e.status()
    print(f"  to originals (not judged: no slack to catch up at 1x): late {s.pacer.late_ticks}, {s.pacer.frames_shown} pictures in {seconds} s")
    e.pause()
    time.sleep(0.3)
    c.verify_codes("after playing through the changes")


def partial(e, c, lib, media):
    print("== where a proxy is not made yet, the original shows")
    m = by_name(media)["hd8_3"]
    subprocess.run([INGEST, "--library", lib, "proxy", "make", str(m.id), "--spec", "half", "--to", "480"], check=True, capture_output=True)
    e.open_session(RATE, (1920, 1080), [(lib, m.id, 0, "fit")])
    wait_for(e, lambda s: not s.decode.warming, 30)
    e.set_proxy("half")
    run = dict(layers=[None], visible=[0])
    pc = Check(e, "partial", run, m.frames)
    for f, want in ((100, "half-lb"), (479, "half-lb"), (480, ""), (3000, "")):
        e.scrub_to(f)
        # The layer showing something (media set): no proxy is also what a layer with no
        # picture yet says.
        s = wait_for(e, lambda s: s.pacer.shown_frame == f and s.layers[0].media and s.layers[0].proxy == want)
        if s is None:
            c.fail(f"hd8_3 frame {f}: expected {want or 'the original'}, showing {e.status().pacer.shown_frame} from {e.status().layers[0].proxy or 'the original'}")
            continue
        if pc.verify_codes(f"hd8_3 frame {f}"):
            print(f"  frame {f}: {want or 'original'}, code right")
    c.fails += pc.fails


def automatic(e, c, lib, media, frames):
    print("== automatic: the smallest proxy covering each layer on screen, originals once parked")
    run = runs(media, lib)["mixed"]
    n = len(run["layers"])
    e.open_session(RATE, run["size"], run["layers"])
    wait_for(e, lambda s: not s.decode.warming, 30)
    e.set_proxy("auto", rest_ms=-1)
    # Shown at: (UHD layer, HD layers) expected proxies. HD layers sit 1:1 on the UHD
    # canvas, so they cover half its size.
    cases = [((3840, 2160), "", ""), ((1920, 1080), "half-lb", "half-lb"), ((960, 540), "quarter-lb", "quarter-lb"), ((1280, 720), "half-lb", "half-lb")]
    for at, uhd, hd in cases:
        e.set_proxy(shown_at=at)
        want = [uhd] + [hd] * (n - 1)
        e.scrub_to(500 + at[0])
        f = 500 + at[0]
        s = wait_for(e, lambda s: s.pacer.shown_frame == f and [l.proxy for l in s.layers] == want)
        got = e.status()
        sizes = [(l.screen_width, l.screen_height) for l in got.layers]
        if s is None:
            c.fail(f"shown at {at}: expected {want}, got {[l.proxy for l in got.layers]} (layers on screen {sizes})")
            continue
        c.verify_codes(f"shown at {at}")
        print(f"  shown at {at[0]}x{at[1]}: UHD layer {sizes[0][0]}x{sizes[0][1]} on screen -> {uhd or 'original'}, "
              f"HD layers {sizes[1][0]}x{sizes[1][1]} -> {hd or 'original'}; codes right")

    print("== parked: proxy at once, the original after the rest")
    e.set_proxy(shown_at=(960, 540), rest_ms=250)
    rng = random.Random(11)
    e.evict_caches()
    swaps = []
    for _ in range(6):
        f = rng.randrange(frames)
        t0 = time.perf_counter()
        e.scrub_to(f)
        first = wait_for(e, lambda s: s.pacer.shown_frame == f)
        firsts = [l.proxy for l in first.layers] if first else None
        s = wait_for(e, lambda s: s.pacer.shown_frame == f and all(l.proxy == "" for l in s.layers))
        if s is None or firsts is None:
            c.fail(f"parked on {f}: did not go to originals (first {firsts}, now {[l.proxy for l in e.status().layers]})")
            continue
        swaps.append((time.perf_counter() - t0) * 1000)
        c.verify_codes(f"parked on {f}, originals")
        if any(p == "" for p in firsts):
            print(f"  note: frame {f} first showed {firsts}")
    if swaps:
        print(f"  6 jumps: proxies first, originals on screen {min(swaps):.0f}-{max(swaps):.0f} ms after the jump (rest 250 ms); codes right")

    print("== playing at 960x540: the UHD mix plays from quarter proxies with no drops")
    e.evict_caches()
    e.seek_frame(100)
    wait_for(e, lambda s: s.pacer.shown_frame == 100 and all(l.proxy == "" for l in s.layers))
    time.sleep(0.5)
    c.reset()
    e.play()
    time.sleep(1)
    mid = [l.proxy for l in e.status().layers]
    time.sleep(9)
    e.pause()
    time.sleep(0.3)
    s = e.status()
    line = c.clean(s, "auto play at 960x540")
    print(f"  10 s from parked on originals: layers playing {mid}; {s.pacer.frames_shown} pictures; {line}")
    if mid != ["quarter-lb"] * n:
        c.fail(f"auto play at 960x540: layers played {mid}")
    e.set_proxy(rest_ms=-1)
    e.scrub_to(3001)
    wait_for(e, lambda s: s.pacer.shown_frame == 3001)
    time.sleep(0.6)
    stay = [l.proxy for l in e.status().layers]
    print(f"  rest never (-1): parked 0.6 s, still {stay}")
    if stay != ["quarter-lb"] * n:
        c.fail(f"rest -1: parked layers went to {stay}")


def offline(e, c, lib):
    print("== offline: an original whose file is missing plays from its proxies")
    e.open_session(RATE, (1920, 1080), [(lib, 2, 0, "fit")])
    wait_for(e, lambda s: not s.decode.warming, 30)
    e.set_proxy("auto", rest_ms=250, shown_at=(0, 0))
    for f in (0, 50, 100):
        e.scrub_to(f)
        s = wait_for(e, lambda s: s.pacer.shown_frame == f)
        time.sleep(0.4)  # past the rest: an online original would show now
        l = e.status().layers[0]
        if s is None or l.proxy != "half-lb" or not l.offline:
            c.fail(f"offline frame {f}: showing {e.status().pacer.shown_frame} from {l.proxy or 'the original'}, offline {l.offline}")
            continue
        print(f"  frame {f}: from half-lb, status offline")


def maker(e, c, lib):
    print("== making in the background: the playhead's chunk first, joining the open clip")
    key = f"{lib}#1"
    subprocess.run([INGEST, "--library", lib, "proxy", "remove", "1"], check=True, capture_output=True)
    e.open_session(RATE, (1920, 1080), [(lib, 1, 0, "fit")])
    wait_for(e, lambda s: not s.decode.warming, 30)
    e.cancel_proxies()
    e.set_proxy_making(pause_while_playing=True)
    e.set_proxy("auto", rest_ms=-1, shown_at=(960, 540))
    e.seek_frame(3000)
    wait_for(e, lambda s: s.pacer.shown_frame == 3000)
    t0 = time.perf_counter()
    e.make_proxies([key], ["half"])
    s = wait_for(e, lambda s: s.proxy_maker.making != "", 5)
    first = s.proxy_maker.making_frame if s else None
    s = wait_for(e, lambda s: s.layers[0].proxy == "half-lb", 30)
    took = time.perf_counter() - t0
    if first != 2976 or s is None:
        c.fail(f"maker: first chunk {first} (want 2976, the playhead's), proxy on screen {s is not None}")
    else:
        run = dict(layers=[None], visible=[0])
        mc = Check(e, "maker", run, 0)
        ok = mc.verify_codes("maker, frame 3000 from the new proxy")
        c.fails += mc.fails
        print(f"  first chunk made: frames {first}..{first + 95}, the playhead's; on screen from half-lb {took:.1f} s after asking"
              + ("; code right" if ok else ""))
    s = wait_for(e, lambda s: s.proxy_maker.making_frame not in (0, 2976), 10)
    print(f"  next: {s.proxy_maker.making_frame if s else '?'} (just ahead of the playhead)")
    if s is None or s.proxy_maker.making_frame != 3072:
        c.fail(f"maker: second chunk {s.proxy_maker.making_frame if s else None}, want 3072")

    print("== the maker holds still while playing")
    c.reset()
    e.play()
    s = wait_for(e, lambda s: s.proxy_maker.paused, 1)
    t_pause = time.perf_counter()
    before = e.status().proxy_maker.chunks_made
    time.sleep(4)
    mid = e.status()
    after = mid.proxy_maker.chunks_made
    e.pause()
    time.sleep(0.3)
    line = c.clean(e.status(), "playing while making")
    s2 = wait_for(e, lambda s: not s.proxy_maker.paused, 1)
    print(f"  playing 4 s: maker paused {'yes' if s else 'NO'}, chunks made meanwhile {after - before}; resumed when parked {'yes' if s2 else 'NO'}; {line}")
    if s is None or after != before or s2 is None:
        c.fail(f"maker: paused {s is not None}, chunks while playing {after - before}, resumed {s2 is not None}")
    e.set_proxy_making(pause_while_playing=False)
    e.play()
    time.sleep(0.5)
    running = not e.status().proxy_maker.paused
    e.pause()
    e.set_proxy_making(pause_while_playing=True)
    print(f"  pause_while_playing off: maker runs while playing {'yes' if running else 'NO'}")
    if not running:
        c.fail("maker: pause_while_playing off still paused it")

    print("== canceling")
    e.cancel_proxies([key])
    s = wait_for(e, lambda s: s.proxy_maker.making == "" and not s.proxy_maker.queued, 5)
    st = e.status().proxy_maker
    print(f"  canceled: queue empty and nothing being made {'yes' if s else 'NO'}; made {st.chunks_made} chunks in all at {st.speed:.1f}x real time; errors {list(st.errors)}")
    if s is None or st.errors:
        c.fail(f"maker: cancel left {st.making!r} {list(st.queued)}, errors {list(st.errors)}")


def advice(e, c, lib, media):
    print("== advice for the UHD mix on this machine")
    run = runs(media, lib)["mixed"]
    e.open_session(RATE, run["size"], run["layers"])
    wait_for(e, lambda s: not s.decode.warming, 30)
    e.set_proxy("auto", rest_ms=250)
    names = {f"{lib}#{m.id}": os.path.basename(m.path) for m in media}
    for at in ((3840, 2160), (1920, 1080), (960, 540)):
        e.set_proxy(shown_at=at)
        e.seek_frame(1000)
        wait_for(e, lambda s: s.pacer.shown_frame == 1000 and s.layers[0].screen_width > 0)
        time.sleep(0.1)
        a = e.proxy_advice()
        print(f"  shown at {at[0]}x{at[1]}: decode load {a.load_originals:.2f} of {a.workers} threads with originals, {a.load_advised:.2f} with the advice (budget {a.budget})")
        for l in a.layers:
            print(f"    {names.get(l.media, l.media):11} {l.width}x{l.height} on screen {l.screen_width}x{l.screen_height}, filling {l.fill_width}x{l.fill_height}, "
                  f"{l.decode_ms:.1f} ms/frame: make {l.make or '-'}, plays {l.plays or 'original'}: {l.reason}")
        if a.load_advised > a.budget and any(l.make for l in a.layers):
            c.fail(f"advice at {at}: still {a.load_advised:.2f} over budget")


def shuttle(e, c, lib, media):
    print("== fast shuttle: every Nth frame, proxies where made, and a cap for UHD")
    run = runs(media, lib)["mixed"]
    n = len(run["layers"])
    e.open_session(RATE, run["size"], run["layers"])
    wait_for(e, lambda s: not s.decode.warming, 30)
    e.set_proxy("auto", rest_ms=250, shown_at=(0, 0))

    def go(rate, label, seconds=3):
        e.seek_frame(800)
        wait_for(e, lambda s: s.pacer.shown_frame == 800)
        time.sleep(0.5)
        c.reset()
        e.play(*rate)
        time.sleep(0.5)
        seen = [l.proxy for l in e.status().layers]
        frames = set()
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < seconds:
            frames.add(e.status().pacer.shown_frame)
            time.sleep(0.01)
        s = e.status()
        e.pause()
        time.sleep(0.3)
        steps = sorted(frames)
        gaps = {b - a for a, b in zip(steps, steps[1:])}
        pps = s.pacer.frames_shown / (seconds + 0.5)
        print(f"  {label}: layers from {seen}, {pps:.1f} pictures a second, frame steps {sorted(gaps)}, late {s.pacer.late_ticks}, step setting {s.shuttle_step}")
        return seen, pps, gaps, s

    e.set_shuttle(caps={}, proxies=True)
    seen, pps, gaps, s = go((4, 1), "4x, shown at full size, shuttle proxies on")
    if seen != ["half-lb"] * n or gaps != {4} or s.pacer.late_ticks > 1:
        c.fail(f"4x shuttle: layers {seen}, steps {gaps}, late {s.pacer.late_ticks}")
    seen, pps, gaps, s = go((1, 1), "1x, shown at full size (originals)")
    if seen != [""] * n:
        c.fail(f"1x at full size showed {seen}")
    e.set_shuttle(caps={2160: 12})
    seen, pps, gaps, s = go((4, 1), "4x with UHD capped at 12 a second")
    if gaps != {8} or not 10 <= pps <= 13 or s.shuttle_step != 2:
        c.fail(f"capped shuttle: steps {gaps}, {pps:.1f} pictures a second, step {s.shuttle_step}")
    e.set_shuttle(caps={}, proxies=False)
    seen, pps, gaps, s = go((4, 1), "4x, shuttle proxies off (not judged: UHD originals)")
    if seen != [""] * n:
        c.fail(f"shuttle proxies off still showed {seen}")
    e.set_shuttle(caps={}, proxies=True)

    print("== reading pixels from originals")
    e.set_proxy("half")
    e.seek_frame(2222)
    wait_for(e, lambda s: s.pacer.shown_frame == 2222 and all(l.proxy == "half-lb" for l in s.layers))
    st = e.status()
    l = st.layers[0]
    box = (int(l.x) + 1000, int(l.y) + 600, 64, 64)  # inside the UHD layer, clear of the HD ones
    proxy_px = e.read_pixels(*box)
    t0 = time.perf_counter()
    orig_px = e.read_pixels(*box, originals=True)
    took = (time.perf_counter() - t0) * 1000
    after = wait_for(e, lambda s: all(l.proxy == "half-lb" for l in s.layers), 2)
    again = e.read_pixels(*box, originals=True)
    diff = max(abs(a - b) for a, b in zip(proxy_px, orig_px))
    same = max(abs(a - b) for a, b in zip(again, orig_px))
    print(f"  with half proxies chosen: originals read in {took:.0f} ms; they differ from the proxy's pixels by up to {diff:.3f}, "
          f"and two reads of originals by {same:.4f}; back on half-lb afterwards {'yes' if after else 'NO'}")
    if diff == 0 or same > 1e-6 or after is None:
        c.fail(f"reading originals: proxy differs {diff}, originals repeat within {same}, back on proxies {after is not None}")
    e.set_proxy("auto")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--library", required=True)
    ap.add_argument("--offline-library", help="a library whose media 2 has half proxies and its original file moved away")
    ap.add_argument("--maker-library", help="a library whose media 1 is a coded HD clip; its half proxies are made (and removed first)")
    ap.add_argument("--only", help="run only these sections, comma separated")
    a = ap.parse_args()
    e = Engine(a.socket)
    media = e.list_media(a.library)
    run = runs(media, a.library)["mixed"]
    e.open_session(RATE, run["size"], run["layers"])
    wait_for(e, lambda s: not s.decode.warming, 30)
    frames = min(m.frames for m in media if m.id in [l[1] for l in run["layers"]])
    c = Check(e, "proxies", run, frames)
    c.reset()
    rng = random.Random(7)
    only = set(a.only.split(",")) if a.only else None
    sections = [
        ("shown", lambda: shown_frames(e, c, run, ("off", "half", "quarter"), [0, 95, 96, 7000] + [rng.randrange(frames) for _ in range(8)])),
        ("parked", lambda: switch_parked(e, c, run)),
        ("playing", lambda: switch_playing(e, c, run)),
        ("partial", lambda: partial(e, c, a.library, media)),
        ("auto", lambda: automatic(e, c, a.library, media, frames)),
        ("offline", lambda: a.offline_library and offline(e, c, a.offline_library)),
        ("advice", lambda: advice(e, c, a.library, media)),
        ("maker", lambda: a.maker_library and maker(e, c, a.maker_library)),
        ("shuttle", lambda: shuttle(e, c, a.library, media)),
    ]
    for name, f in sections:
        if only is None or name in only:
            f()
    e.set_proxy("auto", rest_ms=250, shown_at=(0, 0))
    e.set_shuttle(caps={}, proxies=True)
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M5b check: FAIL")
        sys.exit(1)
    print("M5b check: PASS")


if __name__ == "__main__":
    main()
