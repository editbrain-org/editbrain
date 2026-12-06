"""Third-party audio plugins (docs/compositing-audio-spec.md, "Third-party audio plugins";
its lean scope), the engine headless, with the test
plugins (crates/test-plugins: a CLAP file with a gain, a 100-sample delay, a plugin that
crashes when told).

    .venv/bin/python python/plugins_check.py --dir /tmp/plugins

- The scan: a folder of the user's with the test plugins and a file that isn't a plugin,
  and an LV2 bundle (the test library with Turtle: a gain and a Normal/Inverted choice);
  the three found, with their settings, units, channels and latency; the broken file
  listed as failed, with why; GetEffectKinds lists them after the built-in effects.
- A plugin insert on a sound item (a mono chain: the stereo plugin fed it on both sides)
  and on a track: the gain exact against the sound without it; a setting keyframed
  follows its keys; the delay's 100 samples made up (clicks line up to the sample).
- LV2: the gain and choice heard exactly on a track; its state, Turtle text.
- VST3 (the vst3 crate's example gain, given a state): heard exactly on a track; its state
  (component and controller) put back with its setting at its default, heard.
- Its state: kept with the insert, put in (SetInsertState), heard, and as it was after
  the project is saved and opened again.
- A crash while rendering: the render finishes with the sound let through (as without
  the plugin), the insert says it stopped (GetInserts, GetPlugins); ReloadInsert starts
  it again.
- Missing: the plugins taken away (their folder dropped, scanned again), the project
  plays without them, their inserts kept with their settings and said to be missing;
  back when the folder is.
- Its own window: Test Gain's (a timer that turns its gain to -3 dB as a drag would)
  opened; the drag kept as one undo step, heard, undone; closed. Test Gain LV2's (told
  the gain by the host, it drags it 3 dB down from there, touched and let go): the same.
  LSP's Compressor Stereo's window, CLAP, VST3 and LV2, opened and closed (when this
  machine has LSP's plugins).
- Sixteen plugin inserts on eight tracks render 8 s of sound in under 4 s.
- The user's plugin folders put back as they were.
"""

import argparse
import os
import shutil
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("plugins")
FLICKS = 705_600_000
F = FLICKS // 25
SR = 48_000
# The test libraries' names here: libX.so on Linux, X.dll on Windows; LV2 (lilv) isn't hosted
# on Windows yet (docs/windows.md, "Audio plugins on Windows"), so its parts are Linux's.
WINDOWS = os.name == "nt"


def _lib(name):
    return os.path.join(HERE, "..", "target", "release", f"{name}.dll" if WINDOWS else f"lib{name}.so")


SO = _lib("editbrain_test_plugins")
GAIN, DELAY, CRASH = "plugin:clap:editbrain.test.gain", "plugin:clap:editbrain.test.delay", "plugin:clap:editbrain.test.crash"
LV2_GAIN = "plugin:lv2:urn:editbrain:test:lv2-gain"
VST3_GAIN = "plugin:vst3:6E33225254224A00AA69301AF318797D"
SO3 = _lib("editbrain_test_vst3")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    if not os.path.exists(SO):
        print(f"the test plugins aren't built ({SO}): cargo build --release")
        return 1
    folder = os.path.join(d, "clap")
    os.makedirs(folder)
    shutil.copy(SO, os.path.join(folder, "editbrain-test.clap"))
    with open(os.path.join(folder, "broken.clap"), "wb") as f:
        f.write(b"not a plugin at all")
    # The LV2 test plugin: its bundle's Turtle and the same library.
    lv2 = os.path.join(d, "lv2")
    if not WINDOWS:
        bundle = os.path.join(lv2, "editbrain-test.lv2")
        os.makedirs(bundle)
        for f in ("manifest.ttl", "gain.ttl"):
            shutil.copy(os.path.join(HERE, "..", "crates", "test-plugins", "lv2", f), bundle)
        shutil.copy(SO, os.path.join(bundle, "editbrain-test.so"))
    # The VST3 test plugin (the vst3 crate's example gain), in a bundle: Contents/x86_64-linux
    # with a .so, Contents\x86_64-win with a .vst3 (a DLL) on Windows.
    vst3 = os.path.join(d, "vst3")
    v3 = os.path.join(vst3, "editbrain-test.vst3", "Contents", "x86_64-win" if WINDOWS else "x86_64-linux")
    os.makedirs(v3)
    shutil.copy(SO3, os.path.join(v3, "editbrain-test.vst3" if WINDOWS else "editbrain-test.so"))
    before = e.plugins()
    theirs = [x["folder"] for x in before["folders"]["clap"] if not x["standard"]]
    theirs_lv2 = [x["folder"] for x in before["folders"]["lv2"] if not x["standard"]]
    theirs_vst3 = [x["folder"] for x in before["folders"]["vst3"] if not x["standard"]]
    e.set_plugin_folders("lv2", theirs_lv2 + [lv2])
    e.set_plugin_folders("vst3", theirs_vst3 + [vst3])
    try:
        return run(e, c, d, folder, theirs)
    finally:
        e.set_plugin_folders("clap", theirs)
        e.set_plugin_folders("lv2", theirs_lv2)
        e.set_plugin_folders("vst3", theirs_vst3)
        e.scan_plugins()
        after = e.wait_for_plugin_scan()
        print(f"  (the plugin folders put back: {theirs}, {theirs_lv2}; {len(after['plugins'])} plugins)")


def lv2_window(c, e, a1, render, rms, l0):
    """Test Gain LV2's window (Linux's): told the gain (0 dB), it drags it to -3 dB."""
    lfx = e.add_insert(a1, LV2_GAIN)
    c.expect(e.inserts(a1)["inserts"][0]["gui"], "an LV2 plugin with an X11 window: said to have one")
    e.open_plugin_editor(a1, lfx, title="Test Gain LV2 (check)")
    c.expect(e.inserts(a1)["inserts"][0]["editor"], "LV2: its window open")
    t0 = time.time()
    while time.time() - t0 < 5 and e.inserts(a1)["inserts"][0]["params"].get("gain") != -3.0:
        time.sleep(0.05)
    got = e.inserts(a1)["inserts"][0]["params"].get("gain")
    c.expect(got == -3.0, f"LV2: told the gain, a drag in its window kept: -3 dB ({got}, in {time.time() - t0:.2f} s)")
    l, r = render()
    lvl = 20 * np.log10(rms(l) / rms(l0))
    c.expect(abs(lvl + 3) < 0.01, f"LV2: and heard ({lvl:.2f} dB)")
    e.undo()
    c.expect(e.inserts(a1)["inserts"][0]["params"].get("gain") is None, f"LV2: one undo step ({e.inserts(a1)['inserts'][0]['params']})")
    e.close_plugin_editor(a1, lfx)
    c.expect(not e.inserts(a1)["inserts"][0]["editor"], "LV2: closed")
    e.remove_insert(a1, lfx)


def run(e, c, d, folder, theirs):
    print("== the scan")
    e.set_plugin_folders("clap", theirs + [folder])
    c.expect(e.scan_plugins().get("started") or e.plugins()["scanning"], "a scan started")
    p = e.wait_for_plugin_scan()
    mine = {x["kind"]: x for x in p["plugins"] if x["path"].startswith(folder)}
    g = mine.get(GAIN)
    c.expect(set(mine) == {GAIN, DELAY, CRASH}, f"the three test plugins found ({sorted(mine)})")
    c.expect(g and g["vendor"] == "editbrain tests" and (g["inputs"], g["outputs"]) == (2, 2) and g["params"][0]["unit"] == "dB" and g["params"][0]["min"] == -60,
             f"with their settings, units and channels ({g and g['params']})")
    c.expect(mine.get(DELAY, {}).get("latency") == 100, f"the delay's latency said ({mine.get(DELAY, {}).get('latency')})")
    c.expect(mine.get(CRASH, {}).get("params", [{}])[0].get("choices") == ["Off", "On"], "a stepped setting's choices named")
    if not WINDOWS:
        lg = next((x for x in p["plugins"] if x["kind"] == LV2_GAIN), None)
        c.expect(lg and lg["format"] == "lv2" and [q["id"] for q in lg["params"]] == ["gain", "mode"] and lg["params"][1]["choices"] == ["Normal", "Inverted"] and lg["params"][0]["unit"] == "dB",
                 f"the LV2 test plugin found, its ports as settings ({lg and lg['params']})")
    vg = next((x for x in p["plugins"] if x["kind"] == VST3_GAIN), None)
    c.expect(vg and vg["format"] == "vst3" and vg["name"] == "Test Gain VST3" and vg["vendor"] == "editbrain tests" and (vg["inputs"], vg["outputs"]) == (2, 2) and vg["params"][0]["name"] == "Gain",
             f"the VST3 test plugin found ({vg and (vg['name'], vg['vendor'], vg['params'])})")
    bad = [f for f in p["failed"] if f["path"].endswith("broken.clap")]
    c.expect(bad and bad[0]["error"], f"the file that isn't a plugin listed as failed, with why ({bad})")
    kinds = e.effect_kinds()
    natives = [k for k in kinds if k["format"] == "native"]
    ours = [k for k in kinds if k["kind"] in mine]
    c.expect(len(ours) == 3 and kinds.index(ours[0]) >= len(natives) and ours[0]["params"] and (WINDOWS or any(k["kind"] == LV2_GAIN for k in kinds)), "GetEffectKinds lists them after the built-in effects")

    print("== media and a sequence")
    tone, clicks = os.path.join(d, "tone.mov"), os.path.join(d, "clicks.mov")
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=8", "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=8",
           "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", tone)
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=8", "-f", "lavfi", "-i", "aevalsrc='if(eq(mod(n\\,24000)\\,12000)\\,0.8\\,0)':s=48000:d=8",
           "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", clicks)
    library = fresh_library(LIBRARIES)
    keys = {}
    for path in (tone, clicks):
        job = e.ingest(library, [path])[0]
        t0, j = time.time(), None
        while time.time() - t0 < 120:
            j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j is not None and j.state == "done", f"{os.path.basename(path)} came in ({j and j.state} {j and j.note})")
        keys[path] = j.key
    project = os.path.join(d, "plugins.ebp")
    e.open_project(project)
    tclip, cclip = e.add_clip("tone", keys[tone]), e.add_clip("clicks", keys[clicks])
    seq = e.add_sequence("Plugins", (25, 1), size=(320, 180))
    a1, a2 = e.add_track(seq, "audio", "A1"), e.add_track(seq, "audio", "A2")
    e.edit_source("overwrite", seq, tclip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})

    def items(track):
        return next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)["items"]

    n = [0]

    def render(frm=0, to=100, s=None):
        n[0] += 1
        out = os.path.join(d, f"mix{n[0]}.wav")
        t1 = time.time()
        job = e.render(s or seq, "WAV stereo", frm, to, path=out)
        r = None
        while time.time() - t1 < 120:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        took = time.time() - t1
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-f", "f32le", "-"], capture_output=True, check=True).stdout
        v = np.frombuffer(raw, np.float32).reshape(-1, 2)
        render.took = took
        return v[:, 0].astype(np.float64), v[:, 1].astype(np.float64)

    def rms(v, a=SR // 2, b=SR * 3):
        return float(np.sqrt(np.mean(v[a:b] ** 2)))

    print("== a plugin insert on an item, and on a track")
    item = items(a1)[0]["id"]
    l0, r0 = render()
    gdb = 20 * np.log10(2.0)
    fx = e.add_insert(item, GAIN, params={"p0": gdb})
    ins = e.inserts(item)["inserts"][0]
    c.expect(ins["format"] == "clap" and ins["name"] == "Test Gain" and ins["vendor"] == "editbrain tests" and not ins["missing"] and ins["stopped"] is None,
             f"GetInserts: a plugin's insert ({ins['format']}, {ins['name']}, missing {ins['missing']}, stopped {ins['stopped']})")
    l, r = render()
    err = max(np.abs(l - 2 * l0).max(), np.abs(r - 2 * r0).max())
    c.expect(err < 1e-6, f"+6.02 dB on the item (its mono chain, the stereo plugin fed it on both sides): twice the sound, within {err:.1e}")
    e.remove_insert(item, fx)
    tfx = e.add_insert(a1, GAIN, params={"p0": -gdb})
    l, r = render()
    err = max(np.abs(l - l0 / 2).max(), np.abs(r - r0 / 2).max())
    c.expect(err < 1e-6, f"-6.02 dB on the track (a stereo chain): half the sound, within {err:.1e}")
    try:
        e.set_insert(a1, tfx, params={"nope": 1})
        c.expect(False, "a setting the plugin hasn't got is refused")
    except EngineError as ex:
        c.expect("no setting" in str(ex) and "Gain" in str(ex), f"a setting the plugin hasn't got is refused, its settings named ({ex})")
    e.remove_insert(a1, tfx)

    print("== keyframes on a plugin's setting")
    fx = e.add_insert(item, GAIN)
    e.set_property(item, "editbrain.keys", {f"insert.{fx}.p0": [{"at": 0, "v": 0.0}, {"at": 1 * FLICKS, "v": 0.0}, {"at": 3 * FLICKS, "v": -20.0}]})
    l, r = render()
    early, late = rms(l, SR // 4, SR * 3 // 4), rms(l, SR * 3 + SR // 4, SR * 3 + SR * 3 // 4)
    c.expect(abs(20 * np.log10(late / early) + 20) < 0.1, f"its gain follows its keys: {20 * np.log10(late / early):.2f} dB later (-20)")
    e.remove_insert(item, fx)

    print("== its state")
    fx = e.add_insert(item, GAIN)
    hexed = e.insert_state(item, fx)
    c.expect(hexed == struct.pack("<d", 0.0).hex(), f"GetInsertState: what the plugin keeps (its gain, 8 bytes: {hexed})")
    e.set_insert_state(item, fx, struct.pack("<d", -12.0).hex())
    l, r = render()
    lvl = 20 * np.log10(rms(l) / rms(l0))
    c.expect(abs(lvl + 12) < 0.01, f"SetInsertState: the state put in is heard ({lvl:.2f} dB, -12)")
    e.save_project()
    e.close_project()
    e.open_project(project)
    l, r = render()
    lvl = 20 * np.log10(rms(l) / rms(l0))
    c.expect(abs(lvl + 12) < 0.01, f"saved and opened again: as it was ({lvl:.2f} dB)")
    e.remove_insert(item, fx)

    if not WINDOWS:
        print("== LV2")
        lfx = e.add_insert(a1, LV2_GAIN, params={"gain": -gdb, "mode": 1})
        l, r = render()
        err = max(np.abs(l + l0 / 2).max(), np.abs(r + r0 / 2).max())
        c.expect(err < 1e-6, f"an LV2 plugin on the track, -6.02 dB and Inverted: minus half the sound, within {err:.1e}")
        st = bytes.fromhex(e.insert_state(a1, lfx)).decode()
        c.expect("gain" in st and "mode" in st, "its state: its port values, as Turtle")
        e.remove_insert(a1, lfx)

    print("== VST3")
    vfx = e.add_insert(a1, VST3_GAIN, params={"p0": 0.5})
    l, r = render()
    err = max(np.abs(l - l0 / 2).max(), np.abs(r - r0 / 2).max())
    c.expect(err < 1e-6, f"a VST3 plugin on the track, gain 0.5: half the sound, within {err:.1e}")
    st = e.insert_state(a1, vfx)
    c.expect(st.startswith(b"EBV3".hex()), f"its state: the component's and the controller's ({st})")
    e.set_insert(a1, vfx, params={}, replace=True)
    e.set_insert_state(a1, vfx, st)
    l, r = render()
    err = max(np.abs(l - l0 / 2).max(), np.abs(r - r0 / 2).max())
    c.expect(err < 1e-6, f"its setting back at its default, its state put in: heard from the state ({err:.1e})")
    e.remove_insert(a1, vfx)

    print("== latency made up")
    e.edit_source("overwrite", seq, cclip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})
    e.edit_source("overwrite", seq, cclip, ["A1"], 0, 100 * F, 0, patch={"A1": a2})
    e.set_property(a1, "editbrain.pan", -1.0)
    e.set_property(a2, "editbrain.pan", 1.0)
    e.add_insert(a1, DELAY)
    c.expect(e.inserts(a1)["latency"] == 100, f"the chain's latency: the plugin's 100 samples ({e.inserts(a1)['latency']})")
    l, r = render()
    pl = np.flatnonzero(np.abs(l) > 0.4)
    pr = np.flatnonzero(np.abs(r) > 0.4)
    c.expect(len(pl) >= 8 and len(pl) == len(pr) and np.array_equal(pl, pr), f"the clicks line up to the sample ({pl[:4]} and {pr[:4]})")

    print("== a crash")
    for t in (a1, a2):
        for i in e.inserts(t)["inserts"]:
            e.remove_insert(t, i["id"])
    e.set_property(a1, "editbrain.pan", remove=True)
    e.set_property(a2, "editbrain.pan", remove=True)
    e.edit_source("overwrite", seq, tclip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})
    e.lift([a2], 0, 100 * F)
    l0, r0 = render()
    cfx = e.add_insert(a1, CRASH)
    l, r = render()
    c.expect(np.abs(l - l0).max() < 1e-6 and e.inserts(a1)["inserts"][0]["stopped"] is None, "running: the sound through it as it was")
    e.set_insert(a1, cfx, params={"p0": 1.0})
    l, r = render()
    st = e.inserts(a1)["inserts"][0]["stopped"]
    gp = [s for s in e.plugins()["stopped"] if s["kind"] == CRASH]
    c.expect(len(l) == len(l0) and np.abs(l - l0).max() < 1e-6, f"crashed while rendering: the render finished, the sound let through ({np.abs(l - l0).max():.1e})")
    c.expect(st and gp, f"the insert says it stopped ({st}); GetPlugins too ({gp})")
    e.set_insert(a1, cfx, params={"p0": 0.0})
    got = e.reload_insert(a1, cfx)
    l, r = render()
    c.expect(got.get("stopped") is None and e.inserts(a1)["inserts"][0]["stopped"] is None and np.abs(l - l0).max() < 1e-6, f"ReloadInsert: started again ({got})")
    e.remove_insert(a1, cfx)

    print("== missing")
    fx = e.add_insert(a1, GAIN, params={"p0": -gdb})
    e.set_plugin_folders("clap", theirs)
    e.scan_plugins()
    e.wait_for_plugin_scan()
    ins = e.inserts(a1)["inserts"][0]
    l, r = render()
    c.expect(ins["missing"] and ins["params"] == {"p0": -gdb} and np.abs(l - l0).max() < 1e-6,
             f"the plugin gone: the sound plays without it, the insert kept with its settings, said missing ({ins['missing']}, {ins['params']})")
    try:
        e.add_insert(a1, GAIN)
        c.expect(False, "a missing plugin can't be added")
    except EngineError as ex:
        c.expect("isn't on this machine" in str(ex), f"a missing plugin can't be added ({ex})")
    e.set_plugin_folders("clap", theirs + [folder])
    e.scan_plugins()
    e.wait_for_plugin_scan()
    l, r = render()
    c.expect(not e.inserts(a1)["inserts"][0]["missing"] and np.abs(l - l0 / 2).max() < 1e-6, "back when its folder is: heard again")
    e.remove_insert(a1, fx)

    print("== its own window")
    # Test Gain's window, of a sort, turns its gain to -3 dB 300 ms after it opens, as a
    # drag would: begin, the value, end.
    wfx = e.add_insert(a1, GAIN)
    e.open_plugin_editor(a1, wfx, title="Test Gain (check)")
    c.expect(e.inserts(a1)["inserts"][0]["editor"], "OpenPluginEditor: its window open")
    t0 = time.time()
    while time.time() - t0 < 5 and e.inserts(a1)["inserts"][0]["params"].get("p0") != -3.0:
        time.sleep(0.05)
    got = e.inserts(a1)["inserts"][0]["params"].get("p0")
    c.expect(got == -3.0, f"a drag in its window kept: the gain -3 dB ({got}, in {time.time() - t0:.2f} s)")
    l, r = render()
    lvl = 20 * np.log10(rms(l) / rms(l0))
    c.expect(abs(lvl + 3) < 0.01, f"and heard ({lvl:.2f} dB)")
    e.undo()
    c.expect(e.inserts(a1)["inserts"][0]["params"].get("p0") is None, f"one undo step: undone, the gain as it was ({e.inserts(a1)['inserts'][0]['params']})")
    e.close_plugin_editor(a1, wfx)
    c.expect(not e.inserts(a1)["inserts"][0]["editor"], "ClosePluginEditor: closed")
    e.remove_insert(a1, wfx)
    # Test Gain LV2's: an LV2 window changes the plugin only through the host. Told the
    # gain (0 dB), it drags it to -3 dB. (Linux's: LV2 isn't hosted on Windows yet.)
    if not WINDOWS:
        lv2_window(c, e, a1, render, rms, l0)
    # A real plugin's window, when this machine has LSP's.
    allp = e.plugins()["plugins"]
    for fmt in ("clap", "vst3") if WINDOWS else ("clap", "vst3", "lv2"):
        k = next((x for x in allp if x["format"] == fmt and x["name"] in ("Compressor Stereo", "LSP Compressor Stereo") and x["gui"]), None)
        if k is None:
            print(f"  (no LSP {fmt.upper()} plugins here: its window not tried)")
            continue
        fx = e.add_insert(a1, k["kind"])
        t1 = time.time()
        try:
            e.open_plugin_editor(a1, fx, title=f"Compressor Stereo ({fmt}, check)")
            opened = e.inserts(a1)["inserts"][0]["editor"]
        except EngineError as ex:
            opened = f"refused: {ex}"
        took = time.time() - t1
        # Left open a while (the window manager sizes it, its meters run): still open.
        time.sleep(1.5)
        still = e.inserts(a1)["inserts"][0]["editor"]
        e.close_plugin_editor(a1, fx)
        ins = e.inserts(a1)["inserts"][0]
        c.expect(opened is True and still is True and not ins["editor"] and ins["stopped"] is None and not ins["params"],
                 f"LSP's Compressor Stereo ({fmt.upper()}): its window opened in {took:.2f} s, still open 1.5 s on, closed, nothing changed by opening it ({opened}, {still}, stopped {ins['stopped']}, {ins['params']})")
        e.remove_insert(a1, fx)

    print("== sixteen at once")
    s16 = e.add_sequence("Sixteen", (25, 1), size=(320, 180))
    for k in range(8):
        t = e.add_track(s16, "audio", f"A{k + 1}")
        e.edit_source("overwrite", s16, tclip, ["A1"], 0, 200 * F, 0, patch={"A1": t})
        e.add_insert(t, GAIN, params={"p0": -18.0})
        e.add_insert(t, DELAY)
    l, r = render(0, 200, s=s16)
    took = render.took
    c.expect(rms(l) > 0.01 and took < 4.0, f"16 plugin inserts on 8 tracks: 8 s rendered in {took:.2f} s")

    e.close_project()
    print(f"Plugins check: {'FAIL' if c.fails else 'PASS'}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
