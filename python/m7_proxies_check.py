#!/usr/bin/env python3
"""M7 step 4 check: proxies by need, driven only through the engine's socket.

The largest timeline editbrain plans for, 8 video layers and 48 sound tracks, in auto:
- uhd8: eight UHD 10-bit layers on a UHD canvas shown at full size. Auto must hold
  every layer on a proxy, parked too, and play, JKL, reverse and cold-cache scrub with
  no dropped frames; stopping and starting never swaps originals in; asking for
  originals while parked shows them, and they go again when asked.
- hd8: eight HD layers. Auto moves to proxies only what the budget needs, and plays
  with no dropped frames.
- uhd1-originals: one UHD layer from originals, as a measure of the machine: reported,
  not judged.

Each frame's burned-in number is read back off the canvas after every phase (m5_check).

Needs scripts/m7_proxy_media.sh's media in the M5 library, and its 48-track sound file.
Usage: start the engine (target/release/editbrain-engine), then
    .venv/bin/python python/m7_proxies_check.py --library <m5/lib> --audio <m5/sound48.mov>
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from m5_check import RATE, Check, by_name, keep_cold  # noqa: E402
from editbrain.client import SPACE, Engine  # noqa: E402

TRACKS = 48


def runs(media, library):
    m = by_name(media)
    uhd = ["uhd10"] + [f"uhd10_{i}" for i in range(2, 9)]
    # Seven HD clips with frame codes and the HD sync clip under them: eight layers.
    hd = ["sync", "hd8_1", "hd8_2", "hd8_3", "hd8_4", "hd8_5", "hd10_1", "hd10_2"]
    return {
        "uhd8": dict(size=(3840, 2160), layers=[(library, m[n].id, 0, "fit") for n in uhd], visible=[7], mode="auto"),
        "hd8": dict(size=(1920, 1080), layers=[(library, m[n].id, 0, "fit") for n in hd], visible=[7], mode="auto"),
        "uhd1-originals": dict(size=(3840, 2160), layers=[(library, m["uhd10"].id, 0, "fit")], visible=[0], mode="originals",
                               originals=True, cold_judged=False),
    }


def budget_line(st):
    b = st.proxy_budget
    return (f"originals would take decode {b.decode_originals:.2f}, copy {b.copy_layer_originals:.2f} a layer, "
            f"{b.copy_total_originals:.2f} in all; as played {b.decode:.2f}, {b.copy_layer:.2f}, {b.copy_total:.2f} "
            f"(budget {b.budget_decode:.2f}, {b.budget_copy_layer:.2f}, {b.budget_copy_total:.2f}; copy {b.copy_mb_s:.0f} MB/s)")


def fits(b):
    return b.decode <= b.budget_decode and b.copy_layer <= b.budget_copy_layer and b.copy_total <= b.budget_copy_total


def budget_check(c):
    """The budget's choice: it fits, needs nothing unmade, and holds proxies only where
    the originals would not fit."""
    e = c.e
    t0 = time.perf_counter()
    # The first time a kind of clip is seen its decoding is measured, parked.
    while time.perf_counter() - t0 < 30:
        st = e.status()
        if st.proxy_budget.decode_originals > 0:
            break
        time.sleep(0.1)
    b = st.proxy_budget
    floors = [l.proxy_floor for l in st.layers]
    print(f"  budget: {budget_line(st)}")
    print(f"  floors: {floors}")
    over = not (b.decode_originals <= b.budget_decode and b.copy_layer_originals <= b.budget_copy_layer
                and b.copy_total_originals <= b.budget_copy_total)
    if b.needed:
        c.fail(f"budget: proxies still to make {list(b.needed)}")
    if not fits(b):
        c.fail("budget: as played it does not fit")
    if not over and any(floors):
        c.fail("budget: originals fit, yet layers are held on proxies")
    if over and not any(floors):
        c.fail("budget: originals do not fit, yet no layer is held on a proxy")
    c.results["budget"] = dict(before=[b.decode_originals, b.copy_layer_originals, b.copy_total_originals],
                               after=[b.decode, b.copy_layer, b.copy_total], copy_mb_s=b.copy_mb_s, floors=floors)
    return floors


def held_check(c, floors):
    """Stopping and starting never swaps originals in for a layer held on a proxy, and
    asking for originals while parked shows them, then lets the proxies back."""
    e = c.e
    held = [i for i, f in enumerate(floors) if f]
    if not held:
        return
    swapped = 0
    e.seek_frame(c.frames // 3)
    for _ in range(3):
        e.play()
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 2.0:
            st = e.status()
            swapped += sum(1 for i in held if st.layers[i].shown_frame >= 0 and not st.layers[i].proxy)
            time.sleep(0.05)
        e.shuttle(0)
        t0 = time.perf_counter()
        # Parked longer than auto's rest: an unheld layer would show its original by now.
        while time.perf_counter() - t0 < 1.0:
            st = e.status()
            swapped += sum(1 for i in held if st.layers[i].shown_frame >= 0 and not st.layers[i].proxy)
            time.sleep(0.05)
    print(f"  stop and start, 3 times: held layers showed their original in {swapped} samples")
    if swapped:
        c.fail(f"held layers showed originals {swapped} times while playing or parked")
    e.set_proxy(show_originals=True)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 5.0 and any(e.status().layers[i].proxy for i in held):
        time.sleep(0.05)
    took = time.perf_counter() - t0
    shown = not any(e.status().layers[i].proxy for i in held)
    codes = c.verify_codes("originals asked for")
    e.set_proxy(show_originals=False)
    t1 = time.perf_counter()
    while time.perf_counter() - t1 < 5.0 and not all(e.status().layers[i].proxy for i in held):
        time.sleep(0.05)
    back = all(e.status().layers[i].proxy for i in held)
    print(f"  show originals: {'shown' if shown else 'NOT shown'} in {took:.2f} s, frame codes {'right' if codes else 'WRONG'}; "
          f"proxies {'back' if back else 'NOT back'} when let go")
    if not shown or not back:
        c.fail("show originals: originals did not come, or the proxies did not come back")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--library", required=True)
    ap.add_argument("--audio", required=True, help="48-track MOV from scripts/m7_proxy_media.sh")
    ap.add_argument("--run", choices=["uhd8", "hd8", "uhd1-originals", "all"], default="all")
    ap.add_argument("--space", choices=["half", "full", "both"], default="half")
    ap.add_argument("--play-seconds", type=int, default=120)
    ap.add_argument("--json", help="write the results here")
    a = ap.parse_args()

    e = Engine(a.socket)
    media = e.list_media(a.library)
    keep_cold(a.library, media)
    defs = runs(media, a.library)
    audio = [(a.audio, t, 0, 0.02, -1.0 if t % 2 else 1.0) for t in range(TRACKS)]
    results, fails = {}, []
    space_was = {v: k for k, v in SPACE.items()}[e.status().working_space]
    for run in (["uhd8", "hd8", "uhd1-originals"] if a.run == "all" else [a.run]):
        d = defs[run]
        e.open_session(RATE, d["size"], d["layers"], audio)
        e.set_proxy(d["mode"], rest_ms=250, shown_at=(0, 0), show_originals=False)
        t0 = time.perf_counter()
        while e.status().decode.warming and time.perf_counter() - t0 < 30:
            time.sleep(0.05)
        frames = min(m.frames for m in media if m.id in [l[1] for l in d["layers"]])
        for space in (["half", "full"] if a.space == "both" else [a.space]):
            e.set_working_space(space)
            s = e.status()
            name = f"{run}/{space}"
            print(f"== {name}: {len(d['layers'])} layers on a {s.width}x{s.height} canvas shown at full size, "
                  f"{TRACKS} sound tracks, proxy mode {s.proxy}")
            c = Check(e, name, d, frames)
            floors = budget_check(c) if d["mode"] == "auto" else []
            c.play(a.play_seconds)
            c.jkl()
            c.reversals()
            c.informational = not d.get("cold_judged", True)
            c.scrub()
            c.informational = False
            held_check(c, floors)
            results[name] = c.results
            fails += c.fails
    e.pause()
    # The engine is shared: its session closed and the working space put back as it found
    # them, for the checks after it (left at half, m7_sync's inserts took longer).
    e.close_session()
    e.set_working_space(space_was)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dict(results=results, fails=fails), f, indent=2)
    if fails:
        for f in fails:
            print("FAIL:", f)
        print("M7 proxies check: FAIL")
        sys.exit(1)
    print("M7 proxies check: PASS")


if __name__ == "__main__":
    main()
