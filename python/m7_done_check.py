"""M7 done: a cut made from the keyboard alone, and a script and the interface on one
session at once.

    .venv/bin/python python/m7_done_check.py --dir /tmp/m7d

The shell in this process, the default layout, a bin of three takes in frames. With
nothing clicked: Ctrl+Alt+R and End put the record monitor at the end of the sequence;
Ctrl+Alt+B goes to the bin, → chooses the next take, Enter loads it into the source
monitor and hands the keys to the timeline, the source monitor still the one marked;
→ steps it, I and O mark it, V splices it in. The next take is overwritten in after it
with B. Ctrl+Alt+T and A go back to the cut between them, U chooses it, . rolls it
three frames later. Ctrl+Shift+→ chooses what follows and Shift+D turns it off; Space
plays the cut and the reading turned off is not heard. Ctrl+Tab goes round the panels.

Then a script on another connection and the interface edit the same sequence while
the record monitor plays: each sees the other's edits as they are made, the script on
its state stream. A panel file edited is rebuilt in place, the engine and the script's
connection running on.
The camera file from scripts/m7_sound_media.sh.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import widen  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import PANEL, Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtTest, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    e.set_preference("shell.keymap", remove=True)  # the default keys, as a new machine has them
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    Q, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return (time.perf_counter() - t0) * 1e3
            time.sleep(0.005)
        return None

    def settle(secs=0.3):
        until(lambda: False, secs)

    class Clicks(QtCore.QObject):
        """Every mouse press anywhere, counted: none are made."""
        n = 0

        def eventFilter(self, obj, ev):
            if ev.type() == QtCore.QEvent.Type.MouseButtonPress:
                Clicks.n += 1
            return False

    sh = None
    clicks = Clicks()
    try:
        print("== a cut from the keyboard alone")
        seq0, clip = cut(e, a.dir)
        media = e.objects(ids=[clip])[0]["props"]["editbrain.tracks"][0]["media"]
        takes = [e.add_clip(f"take {n}", media) for n in (1, 2, 3)]
        seq = e.add_sequence("keyboard cut", (24000, 1001))
        e.add_track(seq, "video", "V1")
        e.add_track(seq, "audio", "A1")
        e.edit_source("overwrite", seq, takes[0], ["V1", "A1"], 0, 48 * F, 0)  # the scene so far
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        bins = sh.widgets["bins"].instance
        b = bins.new_bin()
        bin_ = bins.open_bin(b)
        # The next take placed to the right of the first, on a small screen (a laptop's) too:
        # the bin as wide as there is room for, the frames smaller if two still don't fit.
        fr = bin_.frames
        widen(bin_.views, 2 * fr.W() + 3 * fr.gap() + 40)
        w0 = fr.W()
        while bin_.views.width() - 2 * fr.frameWidth() < 2 * (fr.W() + fr.gap()) + fr.gap() and fr.W() > 80:  # (the frames not shown yet: their own width is stale)
            bin_.set_frame_width(fr.W() - 8)
        if fr.W() != w0:
            bin_.keep_frame_width()  # kept now, not when the slider would stop: the takes added read the bin's view again
        bin_.add(takes)
        until(lambda: len(bin_.model.rows) == 3)
        bin_.show_frames()
        settle(0.3)
        bin_.select([takes[0]])
        tl = sh.widgets["timeline"].instance
        app.installEventFilter(clicks)
        sh.windows[0].activateWindow()
        settle(0.2)

        def key(k, mods=M.NoModifier, n=1):
            for _ in range(n):
                QtTest.QTest.keyClick(app.focusWidget() or sh.windows[0], k, mods)
                settle(0.03)
            settle(0.15)

        def mon():
            return {m.monitor: m for m in e.status().monitors}

        def items():
            return [(it["start"] // F, it["dur"] // F, it["source"]) for t in e.timeline(seq)["tracks"] if t["name"] == "V1" for it in t["items"]]

        key(Q.Key_R, M.ControlModifier | M.AltModifier)
        key(Q.Key_End)
        c.expect(sh.focused == "record" and e.status().monitor == 1 and mon()[1].frame == 48, f"Ctrl+Alt+R, End: the record monitor at the end, past the last frame ({mon()[1].frame})")
        key(Q.Key_B, M.ControlModifier | M.AltModifier)
        fw = app.focusWidget()
        c.expect(sh.focused == f"bin-{b}" and fw is not None and sh.widgets[f"bin-{b}"].isAncestorOf(fw),
                 f"Ctrl+Alt+B goes to the bin used last, the keys with it ({sh.focused}, {type(fw).__name__})")
        key(Q.Key_Right)
        c.expect(bin_.chosen() == [takes[1]], f"→ in the bin chooses the next take ({bin_.chosen()})")
        key(Q.Key_Return)
        ok = until(lambda: mon()[2].clip == takes[1])
        st = e.status()
        c.expect(ok is not None and sh.focused == "timeline" and st.monitor == 2,
                 f"Enter loads it into the source monitor and hands the keys to the timeline, the source still active ({sh.focused}, monitor {st.monitor})")
        key(Q.Key_Right, n=10)
        key(Q.Key_I)
        key(Q.Key_Right, n=24)
        key(Q.Key_O)
        marks = e.marks(takes[1])
        fl = F
        c.expect(list(marks) == [10 * fl, 35 * fl],
                 f"→ steps the source, I and O mark it ({[m // fl if m is not None else None for m in marks]})")
        key(Q.Key_V)
        ok = until(lambda: len(items()) >= 2)
        got = items()
        c.expect(ok is not None and got[1][0] == 48 and got[1][1] == 25 and len(got) == 2, f"V splices it in at the record monitor's place ({got})")
        key(Q.Key_B, M.ControlModifier | M.AltModifier)
        key(Q.Key_Right)
        key(Q.Key_Return)
        until(lambda: mon()[2].clip == takes[2])
        key(Q.Key_I)
        key(Q.Key_Right, n=12)
        key(Q.Key_O)
        key(Q.Key_B)
        ok = until(lambda: len(items()) == 3)
        got = items()
        c.expect(ok is not None and got[2][0] == got[1][0] + got[1][1], f"the next take, B: overwritten in after it ({got})")
        cut_at = got[2][0]
        key(Q.Key_T, M.ControlModifier | M.AltModifier)
        c.expect(sh.focused == "timeline" and e.status().monitor == 1, "Ctrl+Alt+T: the timeline, the record monitor active")
        key(Q.Key_A)
        ok = until(lambda: mon()[1].frame == cut_at, 1.0)
        c.expect(ok is not None, f"A goes back to the cut ({mon()[1].frame}, the cut at {cut_at})")
        key(Q.Key_U)
        c.expect({p[1] // F for p in tl.points} == {cut_at} and {p[2] for p in tl.points} == {"both"} and len(tl.points) == 2,
                 f"U chooses that cut on V1 and A1 as a roll ({sorted(tl.points)})")
        key(Q.Key_Period, n=3)
        ok = until(lambda: items()[2][0] == cut_at + 3)
        c.expect(ok is not None, f". three times rolls it three frames later ({items()})")
        e.pause()
        key(Q.Key_Escape)
        e.seek_frame(cut_at + 4)
        settle(0.2)
        key(Q.Key_Right, M.ControlModifier | M.ShiftModifier)
        last = [it for t in tl.tracks for it in t["items"] if it["start"] // F == cut_at + 3]
        c.expect(tl.selected and tl.selected == {it["id"] for it in last}, f"Ctrl+Shift+→ chooses what follows ({len(tl.selected)} pieces)")
        key(Q.Key_D, M.ShiftModifier)
        off = lambda: [it["id"] for t in e.timeline(seq)["tracks"] for it in t["items"] if it.get("props", {}).get("editbrain.off") is True]  # noqa: E731
        ok = until(lambda: sorted(off()) == sorted(it["id"] for it in last))
        c.expect(ok is not None, "Shift+D turns it off")
        e.seek_frame(cut_at + 3)
        settle(0.2)
        f0 = mon()[1].frame
        key(Q.Key_Space)
        settle(0.8)
        heard = {i for l in e.status().mix for i in l.items}
        key(Q.Key_Space)
        f1 = mon()[1].frame
        c.expect(f1 > f0 + 5 and not (heard & set(off())), f"Space plays the cut ({f0} to {f1}), the reading turned off not heard")
        order = []
        from check_media import action_key
        from editbrain_shell.actions import shown
        nxt = action_key(sh.keymap, "shell.next_panel")  # Ctrl+Tab; on the Mac ⌃Tab (⌘Tab is the system's)
        for _ in range(len(sh.showing())):
            key(*nxt)
            order.append(sh.focused)
        name = next(k for k, v in sh.keymap["anywhere"].items() if v == "shell.next_panel")
        c.expect(set(order) == set(sh.showing()), f"{shown(name)} goes round every panel showing ({order})")
        c.expect(Clicks.n == 0, f"and nothing was clicked ({Clicks.n} presses)")
        app.removeEventFilter(clicks)

        print("== a script and the interface together")
        other = Engine(a.socket)
        stream = other.subscribe(topics=["project"])
        e.seek_frame(0)
        e.play()
        n0 = len(items())
        end = max(s_ + d_ for s_, d_, _ in items())
        other.edit_source("overwrite", seq, takes[0], ["V1", "A1"], 100 * F, 24 * F, end * F)
        ms = until(lambda: any(it["start"] // F == end for t in tl.tracks if t["name"] == "V1" for it in t["items"]))
        c.expect(ms is not None, f"a script's edit shows in the timeline while it plays ({ms and round(ms)} ms)")
        settle(0.3)
        c.expect(mon()[1].playing, "and the record monitor plays on through it")
        while not stream.events.empty():
            stream.events.get()
        sh.focus("timeline")
        e.set_marks(seq, mark_in=0, mark_out=10 * F)  # the scene's first ten frames, lifted
        sh.windows[0].activateWindow()
        key(Q.Key_Z)  # it parks at the in, as Avid does
        seen = None
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 3:
            try:
                ev = stream.events.get(timeout=0.1)
            except Exception:  # noqa: BLE001
                continue
            if ev is not None and ev.HasField("project"):
                seen = (time.perf_counter() - t0) * 1e3
                break
        firsts = [it["start"] // F for t in other.timeline(seq)["tracks"] if t["name"] == "V1" for it in t["items"]]
        c.expect(seen is not None and firsts and firsts[0] == 10, f"the interface's lift (Z) reaches the script on its stream ({seen and round(seen)} ms) and in what it reads ({firsts[:2]})")
        e.pause()

        print("== a panel edited while the engine runs")
        folder = os.path.join(a.dir, "panels")
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        path = os.path.join(folder, "counter.py")

        def write(version):
            with open(path + ".part", "w", encoding="utf-8") as f:
                f.write(PANEL.replace("VERSION", version).replace("ON_EVENT", "pass"))
            os.replace(path + ".part", path)
        write("v1")
        e.set_preference("shell.panel_paths", [folder])
        ok = until(lambda: "m7check.counter" in __import__("editbrain.registry", fromlist=["panels"]).panels)
        sh.open_panel({"id": "counter", "kind": "m7check.counter", "title": "Counter", "args": {}}, next_to="bins")
        host = sh.widgets["counter"]
        label = lambda: host.instance.label.text() if host.instance is not None else ""  # noqa: E731
        c.expect(label().startswith("v1"), f"a panel from a file opens ({label()!r})")
        t_before = other.ping()
        write("v2")
        ms = until(lambda: label().startswith("v2"))
        t_after = other.ping()
        c.expect(ms is not None and t_after > t_before and other.project()["path"] == e.project()["path"],
                 f"edited, it is rebuilt in place ({ms and round(ms)} ms), the engine and the script's connection running on")
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7 done check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
