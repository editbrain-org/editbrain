"""System analytics (Settings ▸ System analytics ▸ Measure this machine): the engine
measures where this machine's limits are, and the render bar follows the results.

- Not measured: no results, and the Settings summary says so.
- Measure this machine on the check's footage: status analytics says its progress, then
  results: each kind of picture decoded (frames a second, more than the sequence's rate),
  the GPU's time a layer and an effect, plain words for each.
- The render bar follows them: as many layers of the footage as the results say play stay
  live; past yellow's line, yellow or red.
- Stop: a measurement stopped says so and keeps the results it had.
- Forget: back to rough figures. The check leaves none behind (they would change the bar
  for the checks after it).
"""

import argparse
import math
import os
import sys
import time

sys.path[:0] = [os.path.dirname(__file__), os.path.join(os.path.dirname(__file__), "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402

CANVAS = (1920, 1080)


def wait_measured(e, secs=180):
    """Until status no longer says a measurement is under way; what it said meanwhile."""
    said = []
    t0 = time.time()
    while time.time() - t0 < secs:
        s = e.status().analytics
        if s and (not said or said[-1] != s):
            said.append(s)
        if not s and time.time() - t0 > 0.5:
            return said
        time.sleep(0.1)
    return said


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    background_was = e.preferences("renders.background").get("renders.background")
    try:
        e.set_preference("renders.background", False)
        e.measure_machine(forget=True)
        seq, clip = cut(e, a.dir)
        e.set_proxy(mode="originals")

        print("== not measured")
        got = e.analytics()
        c.expect(e.plan_ingest([os.path.join(a.dir, "shell.ebp")]).get("advice") is None, "not measured: no advice at ingest")
        c.expect(got["results"] is None and got["lines"] == [] and got["measuring"] == "", f"no results yet ({got})")
        sys.path.insert(0, os.path.dirname(__file__))
        from editbrain_shell import system_analytics

        class Ctx:
            engine = e
        # The checks' settings start from the user's measured figures: from before machines
        # were recorded, or another machine, they read as measured elsewhere until measured.
        said = system_analytics.summary(Ctx())
        c.expect(said.startswith("Not measured yet") if not got.get("other_machine") else said.startswith("Measured on another machine"),
                 f"the Settings summary says so ({said!r}; other machine {got.get('other_machine')!r})")

        print("== measure this machine")
        t0 = time.time()
        started = e.measure_machine()
        c.expect(started.get("started") and started.get("kinds", 0) >= 1, f"started on the project's kinds of picture ({started})")
        try:
            e.measure_machine()
            c.expect(False, "a second measurement while one runs is refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("already" in str(ex), f"a second measurement while one runs is refused ({ex})")
        said = wait_measured(e)
        took = time.time() - t0
        c.expect(any(s.startswith("Decoding") for s in said) and "Compositing on the GPU" in said, f"status says its progress ({said})")
        got = e.analytics()
        r = got["results"]
        c.expect(r is not None and got["failed"] == "", f"results ({got.get('failed')!r})")
        if r is None:
            raise SystemExit(1)
        print(f"  took {took:.1f} s; {got['lines']}")
        c.expect(r.get("machine") == got["this_machine"] and " threads" in r["machine"] and got["other_machine"] == "",
                 f"measured here: this machine recorded, nothing said of another ({r.get('machine')!r}, {got['other_machine']!r})")
        c.expect(r.get("gpu_memory", 0) >= 1 << 30, f"the GPU's video memory kept ({r.get('gpu_memory', 0) / 2 ** 30:.0f} GB)")
        c.expect(took < 90, f"measuring takes under a minute and a half ({took:.1f} s)")
        fps = got["fps"]
        kinds = r["kinds"]
        c.expect(kinds and all(k["fps"] > fps and k["frame_bytes"] > 0 and k["label"] for k in kinds.values()),
                 f"each kind decoded faster than the sequence's rate ({ {n: round(k['fps']) for n, k in kinds.items()} })")
        g = r.get("gpu") or {}
        c.expect(tuple(g.get("canvas", ())) == CANVAS and g.get("layer_ms", -1) >= 0 and g.get("effect_ms", -1) >= 0, f"the GPU's time a layer and an effect ({g})")
        c.expect(r["threads"] >= 1 and r["gpu_name"], f"threads and the GPU named ({r['threads']}, {r['gpu_name']!r})")
        refs = r.get("reference") or []
        c.expect(len(got["lines"]) == len(kinds) + len(refs) + 1 and all("layer" in ln or "proxies" in ln for ln in got["lines"]), f"plain words for each kind, each reference picture and the GPU ({got['lines']})")
        # The pictures cut as they are, measured at set sizes whatever the project holds:
        # what can come in, said before it does.
        c.expect(sorted((x["what"], x["width"]) for x in refs) == [("CineForm RGB 12-bit", 1920), ("CineForm RGB 12-bit", 3840), ("DNxHR HQX", 1920), ("DNxHR HQX", 3840), ("ProRes 422 HQ", 1920), ("ProRes 422 HQ", 3840)] and all(x["fps"] > 0 for x in refs),
                 f"DNxHR, ProRes and CineForm measured at HD and UHD ({[(x['what'], x['width'], round(x['fps'])) for x in refs]})")
        said = [ln for ln in got["lines"] if "cut as it is" in ln or "cut through proxies" in ln]
        c.expect(len(said) == 6 and any(ln.startswith("ProRes 422 HQ at UHD") for ln in said) and any(ln.startswith("CineForm RGB 12-bit at HD") for ln in said), f"each said in plain words ({said})")
        import subprocess
        pr = os.path.join(a.dir, "advice.mov")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=1", "-c:v", "prores_ks", "-profile:v", "3",
                        "-pix_fmt", "yuv422p10le", "-an", pr], check=True)
        plan = e.plan_ingest([pr])
        c.expect(plan["as_is"] == 1 and plan["kinds"][0]["what"] == "ProRes HQ" and isinstance(plan.get("advice"), str) and ("layer" in plan["advice"] or "proxies" in plan["advice"]),
                 f"asked what ingesting a ProRes file would do: it can be cut as it is, and what this machine does with it ({plan.get('advice')!r})")
        c.expect(system_analytics.summary(Ctx()).startswith("Measured "), f"the Settings summary says when ({system_analytics.summary(Ctx())!r})")

        print("== the render bar follows them")
        info = e.clips([clip])[0]
        key = next((n for n in kinds if n.startswith(f"{info['width']}x{info['height']} ") and len(n.split()) == 2), None)
        c.expect(key is not None, f"the check's footage measured ({list(kinds)}, {info['width']}x{info['height']})")
        if key:
            # Each layer's share of the decoding, and of a frame's time copying it to the GPU
            # at the copy speed measured: the bar is yellow past 0.8 of the one or 1.0 of
            # the other, red past 0.95 or 1.5 (renders_glue, proxies::Needs). Whichever
            # comes first: decoding on the suite's machine, the copy on a machine that
            # decodes faster than it copies (this laptop's 20 threads).
            per_layer = fps / (kinds[key]["fps"] * kinds[key].get("refined", 1.0))
            copy = kinds[key]["frame_bytes"] * fps / (r["copy_mb_s"] * 1e6) if r.get("copy_mb_s") else 0.0
            # And reading: the bar says may past 0.8 of the read speed measured where the
            # clip is, will past 1.0 (READ_MAY, READ_WILL). The test media's drive here
            # reads fewer layers than it decodes (19 against 26).
            lib = next((t["media"] for t in e.object(clip)["props"].get("editbrain.tracks", [])), "").rpartition("#")[0]
            held = next((x["path"] for x in e.libraries() if x.get("id") == lib and x.get("path")), "")
            where = [mb for mb, at in (r.get("locations") or {}).values() if mb > 0 and at and held and os.path.realpath(held).startswith(os.path.realpath(at))]
            read = kinds[key].get("file_bytes", 0) * fps / (max(where) * 1e6) if where and kinds[key].get("file_bytes") else 0.0
            live = math.floor(min(0.8 / per_layer, 1.0 / copy if copy else math.inf, 0.8 / read if read else math.inf) - 1e-9)
            over = min(math.floor(0.95 / per_layer) + 1, math.floor(1.5 / copy) + 1 if copy else math.inf, math.floor(1.0 / read) + 1 if read else math.inf)
            if over > 40:
                print(f"  ({over} layers to pass red: the bar's part skipped)")
            else:
                state = {}
                for n_layers in (max(live, 1), over):
                    cs = e.add_sequence(f"analytics {n_layers}", (24000, 1001), size=CANVAS)
                    for k in range(n_layers):
                        t = e.add_track(cs, "video", f"V{k + 1}")
                        it = e.edit_source("overwrite", cs, clip, ["V1"], (k * 30) * F, 24 * F, 0, patch={"V1": t})["placed"][0]["item"]
                        e.set_compositing(it, {"scale": 0.2})
                    st = e.render_bar(cs)["stretches"]
                    state[n_layers] = st[0]["state"] if st else "live"
                c.expect(state.get(max(live, 1)) == "live" and state.get(over) == "will", f"{live} layers live, {over} red, as measured ({state})")

        print("== stop")
        e.measure_machine()
        time.sleep(0.3)
        stopping = e.measure_machine(stop=True)
        wait_measured(e, 30)
        after = e.analytics()
        c.expect(stopping.get("stopping") and after["failed"] == "stopped" and after["results"] and after["results"]["at"] == r["at"],
                 f"a measurement stopped says so and keeps the results ({stopping}, {after['failed']!r})")

        print("== forget")
        forgot = e.measure_machine(forget=True)
        c.expect(forgot.get("forgot") and e.analytics()["results"] is None, f"forgotten: back to rough figures ({forgot})")
    finally:
        try:
            e.measure_machine(stop=True)
            wait_measured(e, 30)
            e.measure_machine(forget=True)
            e.set_proxy(mode="auto")
        except Exception:  # noqa: BLE001
            pass
        e.close_project()
        if background_was is None:
            e.set_preference("renders.background", remove=True)
        else:
            e.set_preference("renders.background", background_was)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Analytics check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
