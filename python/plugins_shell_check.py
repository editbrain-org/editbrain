"""Audio plugins in the shell (docs/compositing-audio-spec.md, step 10), with the test plugins (crates/test-plugins).

    .venv/bin/python python/plugins_shell_check.py --dir /tmp/plugins-shell

The shell in this process, a sound track playing a tone:
- Add insert's chooser: built-in effects and plugins in one list, headed; typing "test"
  finds the test plugins; CLAP narrows it to them; a plugin that failed its scan is shown
  dimmed and can't be chosen; Enter adds the one chosen to the track.
- A plugin's row (the Inspector's form) shows its maker and format; a strip's (the
  Mixer's) its format after its name.
- A plugin with a window of its own: Window opens it (Test Gain's turns its gain to -3 dB
  as a drag would: kept), the button Close window; closing it.
- A plugin that crashes: the status bar says so, its row shows the stopped banner; Reload
  starts it again and the banner goes.
- One not on this machine (its folder dropped, scanned again): the missing banner.
- Settings ▸ Plugins: what was found, the folders, those that failed.
- The plugin folders put back as they were.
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
import check_media as CM  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT  # noqa: E402

FLICKS = 705_600_000
F = FLICKS // 25
SO = os.path.join(HERE, "..", "target", "release", "editbrain_test_plugins.dll" if os.name == "nt" else "libeditbrain_test_plugins.so")
GAIN, CRASH = "plugin:clap:editbrain.test.gain", "plugin:clap:editbrain.test.crash"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import inserts_ui as IU
    from editbrain_shell import plugins_ui as PU
    from editbrain_shell import actions as A
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.01)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    folder = os.path.join(d, "clap")
    os.makedirs(folder)
    shutil.copy(SO, os.path.join(folder, "editbrain-test.clap"))
    with open(os.path.join(folder, "broken.clap"), "wb") as f:
        f.write(b"not a plugin")
    theirs = [x["folder"] for x in e.plugins()["folders"]["clap"] if not x["standard"]]
    e.set_plugin_folders("clap", theirs + [folder])
    e.scan_plugins()
    e.wait_for_plugin_scan()
    tone = os.path.join(d, "tone.mov")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=6", "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=6",
                    "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", tone], check=True)
    library = fresh_library(test_media("plugins-shell"))
    job = e.ingest(library, [tone])[0]
    t0, j = time.time(), None
    while time.time() - t0 < 120:
        j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    e.open_project(os.path.join(d, "plugins.ebp"))
    clip = e.add_clip("tone", j.key)
    seq = e.add_sequence("Plugins", (25, 1), size=(320, 180))
    a1 = e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})
    e.set_preference(LAYOUT, L.default())
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    sh = None
    shots = os.environ.get("EDITBRAIN_SHOTS")
    try:
        sh = Shell(e)
        settle(1.5)
        # A panel's context (theme, engine, run, say): the Inspector's.
        act = A.ACTIONS["inspector.window"]
        act.fn(A.Context(sh, None), **act.args)
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        ctx = sh.widgets["inspector"].instance.ctx

        print("== Add insert's chooser")
        host = QtWidgets.QWidget()
        host.resize(520, 300)
        lst = IU.InsertList(ctx)
        hl = QtWidgets.QVBoxLayout(host)
        hl.addWidget(lst)
        strip = IU.InsertList(ctx, compact=True)
        hl.addWidget(strip)
        host.show()
        lst.show_for(a1)
        strip.show_for(a1)
        settle(0.3)
        lst.add.click()
        settle(0.5)
        ch = lst.chooser
        groups = [ch.list.item(i).data(PU.HEAD) for i in range(ch.list.count()) if ch.list.item(i).data(PU.HEAD)]
        c.expect(ch.isVisible() and groups[:3] == ["Chain presets", "Built in", "Plugins"], f"one list, headed ({groups})")
        ch.edit.setText("test")
        settle(0.2)
        titles = [x["title"] for x in ch.shown]
        c.expect({"Test Gain", "Test Delay", "Test Crash"} <= set(titles), f"typing \"test\" finds the test plugins ({titles})")
        ch.edit.setText("")
        ch.formats.set_value("clap")
        ch.set_format("clap")
        settle(0.2)
        fmts = {x["format"] for x in ch.shown}
        failed = [x for x in ch.shown if x.get("failed")]
        c.expect(fmts == {"clap"} and failed and "broken.clap" in failed[0]["title"], f"CLAP: only CLAP plugins, the broken file dimmed with why ({fmts}, {[x['title'] for x in failed]})")
        rows = [i for i in range(ch.list.count()) if (ch.list.item(i).data(PU.ENTRY) or {}).get("failed")]
        c.expect(rows and not ch.selectable(rows[0]), "the failed one can't be chosen")
        ch.edit.setText("test gain")
        settle(0.2)
        if shots:
            os.makedirs(shots, exist_ok=True)
            ch.grab().save(os.path.join(shots, "plugins_chooser.png"))
        c.expect(ch.current() and ch.current()["kind"] == GAIN, f"the first row chosen ({ch.current() and ch.current()['title']})")
        ch.choose_current()
        settle(0.5)
        ins = e.inserts(a1)["inserts"]
        c.expect(ins and ins[0]["kind"] == GAIN, f"Enter adds it to the track ({[i['kind'] for i in ins]})")

        print("== its rows")
        lst.shape = None
        lst.show_for(a1)
        strip.shape = None
        strip.show_for(a1)
        settle(0.3)
        labels = [w.text() for w in lst.findChildren(QtWidgets.QLabel) if w.isVisibleTo(lst)]
        c.expect(any("Test Gain · editbrain tests" == t for t in labels) and "CLAP" in labels, f"the Inspector's row: its maker and format ({labels})")
        btns = [b.text() for b in strip.findChildren(QtWidgets.QPushButton) if b.isVisibleTo(strip)]
        c.expect(any(t.endswith("· CLAP") for t in btns), f"the Mixer's: its format after its name ({btns})")

        print("== its own window")
        lst.shape = None
        lst.show_for(a1)
        settle(0.3)
        win_b = next((b for b in lst.findChildren(QtWidgets.QPushButton) if b.text() == "Window" and b.isVisibleTo(lst)), None)
        c.expect(win_b is not None, "a plugin with a window of its own: Window on its row")
        if win_b:
            win_b.click()
            ok = until(lambda: e.inserts(a1)["inserts"][0]["params"].get("p0") == -3.0, 5)
            until(lambda: any(b.text() == "Close window" for b in lst.findChildren(QtWidgets.QPushButton) if b.isVisibleTo(lst)), 3)
            closer = next((b for b in lst.findChildren(QtWidgets.QPushButton) if b.text() == "Close window" and b.isVisibleTo(lst)), None)
            c.expect(ok and closer is not None, f"opened: a drag in it kept (the gain {e.inserts(a1)['inserts'][0]['params'].get('p0')}), the button Close window")
            if closer:
                closer.click()
            until(lambda: not e.inserts(a1)["inserts"][0]["editor"], 3)
            ok = until(lambda: any(b.text() == "Window" for b in lst.findChildren(QtWidgets.QPushButton) if b.isVisibleTo(lst)), 3)
            c.expect(ok and not e.inserts(a1)["inserts"][0]["editor"], "Close window: closed, the button Window again")

        print("== a crash")
        cfx = e.add_insert(a1, CRASH, params={"p0": 1.0})
        e.render(seq, "WAV stereo", 0, 25, path=os.path.join(d, "crash.wav"))
        said = []
        orig_say = sh.say
        sh.say = lambda text, *k, **kw: (said.append(text), orig_say(text, *k, **kw))[1]
        ok = until(lambda: PU.stopped(a1, "", cfx) is not None, 20)
        settle(0.5)
        banners = [b for b in lst.findChildren(QtWidgets.QFrame) if type(b).__name__ == "Banner" and b.isVisibleTo(lst)]
        c.expect(ok and any("stopped" in s for s in said), f"the status bar says it stopped ({said[-1:] if said else None})")
        c.expect(banners and "stopped working" in banners[0].title.text(), f"its row's banner ({[b.title.text() for b in banners]})")
        if shots:
            host.grab().save(os.path.join(shots, "plugins_rows.png"))
        e.set_insert(a1, cfx, params={"p0": 0.0})
        reload_b = next((b for b in banners[0].findChildren(QtWidgets.QPushButton) if b.text() == "Reload"), None) if banners else None
        if reload_b:
            reload_b.click()
        settle(0.5)
        banners = [b for b in lst.findChildren(QtWidgets.QFrame) if type(b).__name__ == "Banner" and b.isVisibleTo(lst)]
        c.expect(reload_b is not None and not banners and e.inserts(a1)["inserts"][1]["stopped"] is None, "Reload starts it again; the banner goes")
        e.remove_insert(a1, cfx)

        print("== missing")
        e.set_plugin_folders("clap", theirs)
        ctx.run("plugins.scan")
        until(lambda: not e.plugins()["scanning"], 20)
        settle(0.8)
        lst.shape = None
        lst.show_for(a1)
        settle(0.3)
        banners = [b for b in lst.findChildren(QtWidgets.QFrame) if type(b).__name__ == "Banner" and b.isVisibleTo(lst)]
        c.expect(banners and "isn't on this machine" in banners[0].title.text(), f"the missing banner ({[b.title.text() for b in banners]})")
        e.set_plugin_folders("clap", theirs + [folder])
        e.scan_plugins()
        e.wait_for_plugin_scan()

        print("== Settings ▸ Plugins")
        from editbrain_shell import settings as ST
        w = ST.SettingsWindow(sh)
        w.open(area="Plugins")
        settle(0.5)
        rows = [r for r in w.findChildren(QtWidgets.QWidget) if getattr(r, "s", None) is not None and r.s.area == "Plugins"]
        titles = [r.s.title for r in rows]
        summ = PU.summary(ctx)
        c.expect({"Plugins", "CLAP folders", "LV2 folders", "VST3 folders", "Plugins that failed", "Look for new plugins when editbrain starts"} <= set(titles)
                 and "3 CLAP" in summ, f"its rows ({titles}); the summary ({summ!r})")
        c.expect("broken.clap" in PU.failed_summary(ctx), "the failed one listed with why")
        if shots:
            w.grab().save(os.path.join(shots, "plugins_settings.png"))
        w.close()
        host.close()
    finally:
        prefs_back.put_back()
        e.set_plugin_folders("clap", theirs)
        e.scan_plugins()
        e.wait_for_plugin_scan()
        if sh is not None:
            sh.close()
        print(f"  (the plugin folders put back: {theirs})")
    print(f"Plugins shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
