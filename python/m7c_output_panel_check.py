"""The Output panel in the shell: Ctrl+M, the presets, settings, the queue, Ctrl+Shift+M
and the Renders bin.

    .venv/bin/python python/m7c_output_panel_check.py --dir /tmp/m7op

With a 4 s HD 23.976 clip cut into an HD sequence: Ctrl+M opens the panel as a tab
as a tool over the bins; the presets are grouped Masters, Uploads and Mine; reframing is offered
only when the frame is another shape; the range is the marks when both are set; a
render from the panel makes its file and puts its clip in a Renders bin, made first,
one undo step; a typed file name is numbered rather than overwritten; Reels renders
1080x1920 over a blurred fill; Ctrl+Shift+M renders again as last time; a preset of
one's own is saved, listed under Mine, renders at its size and is deleted after asking;
a render is canceled from the queue; Take over is set from the panel; platform limits
are warned of. The panel's status events while playing are counted: few.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

from google.protobuf.json_format import MessageToDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, probe_streams, prune_project_libraries  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("m7f")
prune_project_libraries(os.path.dirname(LIBRARIES), "output-panel")  # the libraries its projects of runs before were given
FLICKS = 705_600_000
F = FLICKS * 1001 // 24000
CONTENTS = "editbrain.contents"


def flat(d, pre=""):
    """A message as a dict, flattened to {"a.b[0].c": value}."""
    if isinstance(d, dict):
        return {k: v for key, x in d.items() for k, v in flat(x, f"{pre}.{key}" if pre else key).items()}
    if isinstance(d, list):
        return {k: v for i, x in enumerate(d) for k, v in flat(x, f"{pre}[{i}]").items()}
    return {pre: d}


def probe(path):
    return probe_streams(path, ["codec_name", "width", "height"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import output as O
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    st = e.status()
    was = CM.output_was(st)
    os.makedirs(a.dir, exist_ok=True)
    out = os.path.join(a.dir, "out")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    src = os.path.join(a.dir, "hd2398.mov")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24000/1001", "-f", "lavfi",
                        "-i", "sine=frequency=440:sample_rate=48000", "-t", "4", "-c:v", "libx264", "-g", "6", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s24le", src], check=True)
    library = fresh_library(LIBRARIES)
    shells = []
    try:
        e.set_output(folder=out, takeover=True)
        e.clear_rendered()
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        key = j.key
        e.close_project()
        path = os.path.join(a.dir, "output-panel.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("hd2398", key)
        b = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: [clip]})
        e.set_preference(O.LAST, remove=True)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        shells.append(sh)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def run(action, /, **args):
            return A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)

        def job(id):
            return next((j for j in e.status().renders if j.id == id), None)

        def finished(id, secs=120):
            """The job once done and its clip in Renders (or failed, canceled)."""
            t0 = time.time()
            while time.time() - t0 < secs:
                settle(0.05)
                j = job(id)
                if j and (j.state in ("failed", "cancelled") or j.state == "done" and "Renders" in j.note):
                    return j
            return job(id)

        def renders_bin():
            bins = [o for o in e.objects("editbrain.bin") if o["props"].get("editbrain.name") == O.BIN]
            return bins[0]["props"].get(CONTENTS, []) if len(bins) == 1 else None

        settle(1.0)
        sh.widgets["bins"].instance.open_bin(b)
        seq = run("editbrain.new_sequence", name="cut", size=(1920, 1080), rate=(24000, 1001))
        e.set_monitor("source")
        e.play_clip(clip)
        e.set_marks(clip, mark_in=0, mark_out=2 * FLICKS)
        settle(0.3)
        run("editbrain.overwrite")
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.5)

        print("== opening it")
        found = A.keys_for(sh.keymap, "output.window")
        again = A.keys_for(sh.keymap, "output.render_again")
        c.expect(any(k == "ctrl+m" for _, k in found) and any(k == "ctrl+shift+m" for _, k in again),
                 f"Ctrl+M opens it, Ctrl+Shift+M renders again ({found}, {again})")
        t0 = time.perf_counter()
        run("output.window")
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.3)
        h = sh.widgets.get(O.PANEL)
        p = h.instance if h is not None else None
        st = next(iter(sh.stacks()), None)
        c.expect(p is not None and st is not None and st.currentIndex() == 1 and st.widget(1).isAncestorOf(h), f"as a tool over the bins ({ms:.0f} ms)")
        menus = [act.text() for m in sh.windows[0].menuBar().findChildren(QtWidgets.QMenu) for act in m.actions()]
        c.expect(any("Output…" in t for t in menus) and any("Render again" in t for t in menus), "Output… and Render again as last time are in the File menu")
        c.expect(p.presets.hasFocus(), "the presets take the keys")

        print("== the presets and settings")
        heads = [p.presets.topLevelItem(i).text(0) for i in range(p.presets.topLevelItemCount())]
        c.expect([t for t in heads if not t.startswith(" ")] == ["Masters", "Uploads", "Mine"], f"grouped Masters, Uploads, Mine ({heads[:3]}…)")

        def choose(name):
            for i in range(p.presets.topLevelItemCount()):
                it = p.presets.topLevelItem(i)
                if it.data(0, 256) == name:
                    p.presets.setCurrentItem(it)
                    return True
            return False
        choose("H.264")
        settle(0.1)
        c.expect(p.reframe_row.isHidden(), "H.264 at the sequence's shape: no reframing offered")
        choose("Reels, Stories, TikTok")
        settle(0.1)
        c.expect(not p.reframe_row.isHidden() and not p.offset.isHidden(), "Reels is 9:16: crop, fit or blur, with the crop's offset")
        c.expect("1080×1920" in p.size.itemText(0), f"its size is the preset's ({p.size.itemText(0)})")
        choose("WAV stereo")
        settle(0.1)
        c.expect(p.size_row.isHidden() and p.reframe_row.isHidden(), "sound alone: no size, no reframing")
        e.set_marks(seq, mark_in=12 * F, mark_out=36 * F)
        settle(0.3)
        c.expect("between the marks" in p.warn.text() and "0:01" in p.warn.text(), f"with both marks, the range is between them ({p.warn.text()})")
        info = {"id": 0, "name": "long", "size": (1920, 1080), "rate": (24000, 1001), "length": 24 * 600, "marks": None}
        presets = {x["name"]: x for x in e.render_presets()}
        w = O.plan(info, presets["X, LinkedIn, Vimeo 1080p"], {"size": "preset"})["warnings"]
        c.expect(len(w) == 2 and "10:01" in w[0] and "2:20" in w[0] and "MB" in w[1], f"over a platform's limits it warns, of length and size ({w})")

        print("== rendering from the panel")
        choose("H.264")
        p.range.setCurrentIndex(p.range.findData("auto"))
        settle(0.1)
        c.expect(renders_bin() is None, "no Renders bin yet")
        form = p.name.parentWidget().layout()
        c.expect(form.labelForField(p.name).text() == "File name" and p.name.text() == "cut H.264.mp4" and p.following,
                 f"the File name box holds the default as text, to type over ({form.labelForField(p.name).text()!r}, {p.name.text()!r})")
        choose("ProRes 422 HQ")
        settle(0.1)
        prores = p.name.text()
        e.set_property(seq, "editbrain.name", "cut two")
        settle(0.5)
        renamed = p.name.text()
        e.set_property(seq, "editbrain.name", "cut")
        choose("H.264")
        settle(0.5)
        c.expect(prores == "cut ProRes 422 HQ.mov" and renamed == "cut two ProRes 422 HQ.mov" and p.name.text() == "cut H.264.mp4" and p.following,
                 f"untouched, it follows the preset and the sequence ({prores!r}, {renamed!r}, {p.name.text()!r})")
        kept = p.state()
        p.restore(kept)
        choose("ProRes 422 HQ")
        settle(0.1)
        followed = p.name.text()
        choose("H.264")
        settle(0.1)
        c.expect(kept["name"] == "" and followed == "cut ProRes 422 HQ.mov", f"a kept layout holds no name for it, and it follows still ({kept['name']!r}, {followed!r})")
        calls = []
        real = p.ctx.run
        p.ctx.run = lambda action, **args: calls.append((action, args.get("name"))) or real(action, **args)
        p.render_chosen()
        jid = max(j.id for j in e.status().renders)
        j = finished(jid)
        c.expect(calls == [("output.render", "")] and j.path == os.path.join(out, "cut H.264.mp4"),
                 f"untouched, the render is asked for with no name and gets the engine's, the one shown ({calls}, {os.path.basename(j.path)})")
        info = probe(j.path)
        c.expect(j.state == "done" and info[:2] == ["h264,1920,1080", "aac"] and os.path.dirname(j.path) == out,
                 f"Render makes the file in the output folder ({j.state} {j.path} {info})")
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", j.path],
                                   capture_output=True, text=True).stdout.strip() or 0)
        c.expect(abs(dur - 24 * 1001 / 24000) < 0.05, f"of the marked second ({dur:.3f} s)")
        contents = renders_bin()
        c.expect(contents and len(contents) == 1 and e.project()["undo"] == "render into Renders",
                 f"its clip is in a Renders bin, made for it, one undo step ({contents}, {e.project()['undo']!r})")
        settle(0.3)
        rows = [p.queue.topLevelItem(i).text(1) for i in range(p.queue.topLevelItemCount())]
        c.expect(rows and rows[-1].startswith("done"), f"the queue shows it done ({rows})")
        c.expect(e.preferences(O.LAST)[O.LAST]["preset"] == "H.264", "the settings are kept for next time")

        p.name.setText("my cut")
        choose("ProRes 422 HQ")
        settle(0.1)
        across = (p.name.text(), p.following, p.state()["name"])
        choose("H.264")
        settle(0.1)
        c.expect(across == ("my cut", False, "my cut") and p.name.text() == "my cut", f"a typed name is kept across a change of preset ({across})")
        p.render_chosen()
        j1 = finished(max(j.id for j in e.status().renders))
        after = (p.name.text(), p.following)
        p.name.setText("my cut")
        p.render_chosen()
        j2 = finished(max(j.id for j in e.status().renders))
        c.expect(calls[-2:] == [("output.render", "my cut")] * 2 and j1.path == os.path.join(out, "my cut.mp4") and j2.path == os.path.join(out, "my cut 2.mp4"),
                 f"a typed name is used, numbered rather than overwriting ({os.path.basename(j1.path)}, {os.path.basename(j2.path)})")
        c.expect(after == ("cut H.264.mp4", True) and p.name.text() == "cut H.264.mp4", f"once queued, the box holds the default again and follows ({after})")
        p.name.setText("final.mp4")
        choose("ProRes 422 HQ")
        settle(0.1)
        swapped = p.name.text()
        p.name.setText("")
        emptied = (p.following, p.typed_name(), p.name.placeholderText())
        p.name_done()
        c.expect(swapped == "final.mov" and emptied == (True, "", "cut ProRes 422 HQ.mov") and p.name.text() == "cut ProRes 422 HQ.mov",
                 f"a typed name's extension follows the preset; emptied, the box follows the default again ({swapped!r}, {emptied}, {p.name.text()!r})")
        choose("H.264")
        settle(0.1)
        p.ctx.run = real

        choose("Reels, Stories, TikTok")
        p.reframe.setCurrentIndex(p.reframe.findData("blur"))
        settle(0.1)
        p.render_chosen()
        j = finished(max(j.id for j in e.status().renders))
        info = probe(j.path)
        c.expect(j.state == "done" and info[:1] == ["h264,1080,1920"], f"Reels renders 1080x1920 ({info})")
        c.expect(e.preferences(O.LAST)[O.LAST]["reframe"] == "blur", "over a blurred fill, kept for next time")
        count = len(renders_bin() or [])

        print("== Ctrl+Shift+M")
        choose("H.264")  # chosen, not rendered: again is as last rendered
        n0 = len(e.status().renders)
        run("output.render_again")
        j = finished(max(j.id for j in e.status().renders))
        c.expect(len(e.status().renders) == n0 + 1 and j.preset == "Reels, Stories, TikTok" and probe(j.path)[:1] == ["h264,1080,1920"],
                 f"renders again as last time ({j.preset})")
        c.expect(len(renders_bin() or []) == count + 1, "into the same Renders bin")

        print("== a preset of one's own")
        name = run("output.save_preset", name="Check 720", preset="H.264", size=[1280, 720])
        p.fill_presets()
        mine = [p.presets.topLevelItem(i).data(0, 256) for i in range(p.presets.topLevelItemCount())]
        c.expect(name == "Check 720" and mine.index("Check 720") > max(mine.index(x) for x in ("H.264", "Square")), "saved, listed under Mine")
        choose("Check 720")
        settle(0.1)
        c.expect(p.delete_b.isEnabled(), "one's own can be deleted")
        p.render_chosen()
        j = finished(max(j.id for j in e.status().renders))
        c.expect(probe(j.path)[:1] == ["h264,1280,720"], f"it renders at its size ({probe(j.path)[:1]})")
        sh.answers = [None]
        p.delete_preset()
        c.expect("Check 720" in [x["name"] for x in e.render_presets()], "Delete asks; put away, it stays")
        sh.answers = ["delete"]
        p.presets.setFocus()
        p.delete_chosen()
        c.expect("Check 720" not in [x["name"] for x in e.render_presets()], "and Delete in the presets, answered, deletes it")
        choose("H.264")
        settle(0.1)
        c.expect(not p.delete_b.isEnabled(), "a built-in one can't be")

        print("== the queue")
        p.background.click()
        settle(0.2)
        c.expect(not e.status().render_takeover, "Background is set from the panel")
        p.takeover.click()
        settle(0.2)
        c.expect(e.status().render_takeover, "and Take over")
        choose("ProRes 422 HQ")
        p.size.setCurrentIndex(p.size.findData("own"))
        p.own_w.setValue(3840)
        p.own_h.setValue(2160)
        p.range.setCurrentIndex(p.range.findData("whole"))
        settle(0.1)
        p.render_chosen()
        jid = max(j.id for j in e.status().renders)
        settle(0.1)
        for i in range(p.queue.topLevelItemCount()):
            if p.queue.topLevelItem(i).data(0, 256) == jid:
                p.queue.setCurrentItem(p.queue.topLevelItem(i))
        p.queue.setFocus()
        p.delete_chosen()
        j = finished(jid, 20)
        c.expect(j.state == "cancelled" and not os.path.exists(j.path), f"Delete in the queue cancels the chosen render ({j.state})")
        before = len(e.status().renders)
        p.clear_finished()
        settle(0.3)
        c.expect(before and not e.status().renders and p.queue.topLevelItemCount() == 0, "Clear finished empties it")

        print("== while playing")
        calls = {"n": 0, "seen": []}
        orig = p.on_status

        def counted(st):
            calls["n"] += 1
            calls["seen"].append(flat(MessageToDict(st)))
            return orig(st)
        p.on_status = counted
        e.seek_frame(0)
        e.play()
        settle(3.0)
        e.pause()
        p.on_status = orig
        seen = calls["seen"]
        changed = sorted({k for x, y in zip(seen, seen[1:]) for k in set(x) | set(y) if x.get(k) != y.get(k)})
        c.expect(calls["n"] <= 6, f"status events reach it seldom while playing ({calls['n']} in 3 s: {changed})")
    finally:
        for sh in shells:
            sh.quit()
        e.set_preference(O.LAST, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        try:
            e.clear_rendered()
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        e.set_output(folder=was[0], takeover=was[1])
        shutil.rmtree(library, ignore_errors=True)
    print(f"M7c output panel check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
