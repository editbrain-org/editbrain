"""Captions in the shell (docs/compositing-audio-spec.md, step 3).

    .venv/bin/python python/captions_shell_check.py --dir /tmp/captions-shell

The shell in this process, the shell check's sequence (the camera file, two pieces on V1
and A1) in the record monitor:
- The Captions panel with no caption track says so, Make captions… its primary.
- New caption track: the panel shows it (its language), the timeline draws it above the
  picture tracks, one line tall, in the caption color, its header lock and M only.
- Cues added: rows in the panel; one breaking US broadcast is warned of in the banner and
  outlined in the timeline; All or Warnings in the header.
- A cue chosen opens its editor; text typed and kept is one undo step; Italic reaches the
  engine; the chars count follows the standard's most.
- Split at the playhead, Join with the next, a nudge of a cue's in a frame later.
- Conform from the banner: the bad cue fixed or reported; the standard chosen in the
  footer (UK broadcast) is the track's.
- Export captions answered: an SCC written. The Make, Export and Styles dialogs open; a
  style changed in Styles is kept.
- The Output panel's Captions row: shown with a caption track, Burn in its setting.
- Remove cue takes it off.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402

FLICKS = 705600000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A
    from editbrain_shell import captions_ui as CU
    from editbrain_shell.kinds import timeline as TL
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip", "shell.captions")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.005)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    def run(name, **args):
        """An action run as a key would, its answer kept (A.run says problems instead)."""
        act = A.ACTIONS[name]
        try:
            return act.fn(A.Context(sh, None), **{**act.args, **args})
        except Exception as ex:  # noqa: BLE001
            print(f"  ({name}: {ex})")
            return None

    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(0)
        sh = Shell(e)
        settle(1.5)
        rate = e.timeline(seq, end=-1).get("rate") or {}
        num, den = (rate["num"], rate["den"]) if isinstance(rate, dict) and rate.get("num") else (24000, 1001)
        F = FLICKS * den // num

        print("== the panel, no caption track")
        run("window.captions")
        until(lambda: "captions" in sh.widgets and getattr(sh.widgets["captions"], "instance", None) is not None, 5)
        settle(0.5)
        cp = sh.widgets["captions"].instance
        c.expect(cp is not None and not cp.track and cp.empty.isVisibleTo(cp.empty.parentWidget()) and not cp.foot.isVisibleTo(cp.foot.parentWidget()),
                 f"no caption track: said, Make captions… its primary ({cp and cp.track})")

        print("== a new caption track")
        tid = run("captions.new_track")
        settle(0.5)
        cp.reload()
        tracks = e.timeline(seq, end=-1)["tracks"]
        cap = next((t for t in tracks if t["kind"] == "Caption"), None)
        c.expect(cap is not None and cap["id"] == tid and cp.track == tid and (cap.get("props") or {}).get(CU.LANGUAGE) == "en-US" and "English (US)" in cp.track_b.text(),
                 f"made, English (US), the panel on it ({cap and cap['label']}, {cp.track_b.text()!r})")
        tl = sh.widgets["timeline"].instance if "timeline" in sh.widgets else None
        if tl is not None:
            tl.load()
            settle(0.3)
            lanes = tl.canvas.lanes()
            first = lanes[0] if lanes else None
            heads = [n for n, _r in tl.canvas.header_buttons(first[0], first[1], first[2])] if first else []
            c.expect(first is not None and first[0]["kind"] == "Caption" and first[2] == TL.HEIGHT["Caption"] and heads == ["lock", "mute"]
                     and TL.lane_kind_colour(sh.theme, "Caption").name() == sh.theme.color("clip_caption").name(),
                     f"the timeline: the caption track on top, one line ({first and first[2]} px), lock and M only ({heads}), its own color")
        else:
            c.expect(False, "the timeline is open")

        print("== cues, warnings")
        ids = [e.add_caption(tid, 0, 48 * F, "So we got there early."),
               e.add_caption(tid, 50 * F, 40 * F, "The doors were still locked."),
               e.add_caption(tid, 100 * F, 8 * F, "And this one is far too long and far too quick to read at all")]
        settle(0.3)
        cp.reload()
        warned = [r for r in cp.rows if r["warnings"]]
        c.expect(len(cp.rows) == 3 and [r["item"] for r in warned] == [ids[2]] and cp.banner.isVisibleTo(cp.banner.parentWidget()) and "US broadcast" in cp.banner.title.text(),
                 f"three rows, the bad one warned of in the banner ({len(cp.rows)}; {cp.banner.title.text()!r})")
        cp.set_which("warned")
        c.expect([r["item"] for r in cp.list.shown()] == [ids[2]], "Warnings shows only it")
        cp.set_which("all")
        tl.load()
        c.expect(ids[2] in tl.caption_warned and ids[0] not in tl.caption_warned, f"the timeline outlines it ({tl.caption_warned})")

        print("== the editor")
        cp.choose(ids[0])
        settle(0.2)
        ed = cp.list.editor
        c.expect(ed.isVisible() and ed.item == ids[0] and ed.chars.text().endswith("/ 32"), f"chosen: its editor open, its longest line against 32 ({ed.chars.text()!r})")
        ed.text.setPlainText("So we got there early\nthat morning.")
        ed.commit()
        settle(0.3)
        now = next(r for r in e.captions(tid)["cues"] if r["item"] == ids[0])
        e.undo()
        back = next(r for r in e.captions(tid)["cues"] if r["item"] == ids[0])
        e.redo()
        c.expect(now["text"] == "So we got there early\nthat morning." and back["text"] == "So we got there early.", f"typed and kept, one undo step ({now['text']!r}, {back['text']!r})")
        cp.reload()
        cp.choose(ids[0], seek=False)
        ed.italic.click()
        settle(0.3)
        c.expect(next(r for r in e.captions(tid)["cues"] if r["item"] == ids[0])["italic"] is True, "Italic reaches the engine")

        print("== split, join, nudge")
        e.seek_frame(20)
        until(lambda: sh.monitor_states["record"].frame == 20, 2)
        second = run("captions.split", item=ids[0], at=20 * F)
        rows = e.captions(tid)["cues"]
        c.expect(len(rows) == 4 and any(r["item"] == second and r["start"] == 20 * F for r in rows), f"split at the playhead ({[(r['start'] // F, r['text'][:12]) for r in rows]})")
        run("captions.join", item=ids[0])
        rows = e.captions(tid)["cues"]
        c.expect(len(rows) == 3 and rows[0]["end"] == 48 * F, f"joined again ({[(r['start'] // F, r['end'] // F) for r in rows]})")
        j = rows[0]["item"]
        run("captions.in_later", item=rows[1]["item"])
        rows2 = e.captions(tid)["cues"]
        c.expect(rows2[1]["start"] == 51 * F and rows2[1]["end"] == 90 * F, f"a cue's in a frame later ({rows2[1]['start'] // F}..{rows2[1]['end'] // F})")

        print("== a cue dragged on the record monitor")
        from editbrain_shell import transforming as TF
        from PySide6 import QtGui
        pic = TF.picture(sh)
        row = e.captions(tid)["cues"][1]
        e.seek_frame((row["start"] + row["end"]) // 2 // F)
        until(lambda: sh.monitor_states["record"].frame == (row["start"] + row["end"]) // 2 // F, 2)
        cp.reload()
        cp.choose(row["item"], seek=False)
        moved = None
        if pic is not None:
            canvas = CU._canvas(sh)[0]
            W, H = pic.width(), pic.height()
            s = min(W / canvas[0], H / canvas[1])
            x0, y0 = (W - canvas[0] * s) / 2, (H - canvas[1] * s) / 2

            def pt(fx, fy):
                return QtCore.QPointF(x0 + fx * canvas[0] * s, y0 + fy * canvas[1] * s)

            def send(kind, p, button):
                ev = QtGui.QMouseEvent(kind, p, pic.mapToGlobal(p.toPoint()).toPointF(), button, button if kind != QtCore.QEvent.Type.MouseButtonRelease else QtCore.Qt.MouseButton.NoButton,
                                       QtCore.Qt.KeyboardModifier.NoModifier)
                return CU.mouse(sh, pic, ev)

            L_ = QtCore.Qt.MouseButton.LeftButton
            took = send(QtCore.QEvent.Type.MouseButtonPress, pt(0.5, 0.88), L_)
            send(QtCore.QEvent.Type.MouseMove, pt(0.5, 0.6), L_)
            send(QtCore.QEvent.Type.MouseMove, pt(0.5, 0.5), L_)
            send(QtCore.QEvent.Type.MouseButtonRelease, pt(0.5, 0.5), L_)
            moved = next(r for r in e.captions(tid)["cues"] if r["item"] == row["item"]).get("position")
            undo_name = e.project().get("undo")
            c.expect(took and moved is not None and abs(moved[1] - 0.52) < 0.03 and abs(moved[0] - 0.5) < 0.01 and "Move cue" in str(undo_name),
                     f"pressed on the cue and dragged up: its place moved, one undo step ({moved}, {undo_name!r})")
            e.undo()
        else:
            c.expect(False, "the record monitor's picture is there")

        print("== the Inspector")
        run("inspector.window")
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        ins = sh.widgets["inspector"].instance
        until(lambda: getattr(ins, "SU", None) is not None, 3)
        tl.selected = {row["item"]}
        ins.show_speed()
        shown = ins.caption_box.isVisibleTo(ins.caption_box.parentWidget()) if ins.caption is not None else False
        ins.set_caption_place(0, 30)
        pos = next(r for r in e.captions(tid)["cues"] if r["item"] == row["item"]).get("position")
        e.undo()
        c.expect(shown and pos is not None and abs(pos[0] - 0.3) < 0.001 and "Default" in ins.caption_style.text(),
                 f"one cue chosen: its style and place; its place set there ({pos}, {ins.caption_style.text()!r})")
        tl.selected = set()
        ins.show_speed()

        print("== conform, standard")
        cp.reload()
        r = run("captions.conform", track=tid)
        rows3 = e.captions(tid)["cues"]
        c.expect(r["changed"] and (not any(x["warnings"] for x in rows3) or r["report"]), f"Conform: changed, the rest reported ({r['report'][:2]})")
        run("captions.standard", track=tid, standard="uk_broadcast")
        settle(0.2)
        c.expect(e.captions(tid)["standard"] == "uk_broadcast" and "UK broadcast" in cp.standard_b.text(), f"the standard chosen is the track's ({cp.standard_b.text()!r})")

        print("== export, dialogs, styles")
        out = os.path.join(a.dir, "captions.scc")
        sh.answers.append({"format": "scc", "path": out, "speakers": False, "styling": True, "track": tid})
        got = run("captions.export", track=tid)
        c.expect(got and os.path.exists(out) and open(out, encoding="utf-8").read().startswith("Scenarist_SCC"), f"Export captions answered: an SCC written ({got})")
        mk = CU.MakeBox(sh.widgets["captions"].instance.ctx, seq, {"range": "marks", "language": "en-GB", "purpose": "captions", "standard": "uk_broadcast", "speaker": "dash",
                                                                    "break_at_cuts": True, "track": 0})
        mk.changed()
        ex = CU.ExportBox(cp.ctx, seq, {"format": "vtt", "speakers": False, "styling": True, "path": os.path.join(a.dir, "x.vtt"), "track": tid})
        c.expect("37 characters" in mk.rules.text() and mk.values()["standard"] == "uk_broadcast" and ex.values()["format"] == "vtt" and "WebVTT" in ex.about.text(),
                 f"the Make and Export dialogs ({mk.rules.text()[:50]!r}; {ex.about.text()[:30]!r})")
        mk.close()
        ex.close()
        sb = CU.StylesBox(cp.ctx, "default")
        sb.set_value("colour", "#ffff00")
        st = next(s for s in e.caption_styles() if s["id"] == "default")
        sb.close()
        c.expect(st.get("colour") == "#ffff00", f"Caption styles: a change kept ({st.get('colour')})")
        sb = CU.StylesBox(cp.ctx, "default")
        sb.new_style()
        n_styles = len(e.caption_styles())
        sh.answers = [None]
        sb.remove_style()
        c.expect(len(e.caption_styles()) == n_styles, "removing a style asks first (it is not an undo step): canceled, it stays")
        sh.answers = ["remove"]
        sb.remove_style()
        c.expect(len(e.caption_styles()) == n_styles - 1, "removed")
        sb.close()

        print("== the Output panel")
        run("output.window")
        until(lambda: "output" in sh.widgets and getattr(sh.widgets["output"], "instance", None) is not None, 5)
        op = sh.widgets["output"].instance
        if op is not None:
            op.follow_sequence()
            op.captions.set_value("burn")
            op.changed()
            cur = op.current()
            c.expect(op.captions_row.isVisibleTo(op.captions_row.parentWidget()) and cur["captions"] == "burn" and cur["caption_track"] == cap["label"],
                     f"its Captions row: shown with a caption track, Burn in on {cur.get('caption_track')!r}")
            op.captions.set_value("none")
            op.changed()

        print("== remove")
        n = len(e.captions(tid)["cues"])
        run("captions.remove", item=e.captions(tid)["cues"][0]["item"])
        c.expect(len(e.captions(tid)["cues"]) == n - 1, "Remove cue takes it off")
        from PySide6 import QtTest
        first = e.captions(tid)["cues"][0]["item"]
        sh.show_panel("captions")
        settle(0.3)
        cp.choose(first)
        cp.list.setFocus()
        settle(0.2)
        QtTest.QTest.keyClick(cp.list, QtCore.Qt.Key.Key_Delete)
        settle(0.3)
        left = [q["item"] for q in e.captions(tid)["cues"]]
        c.expect(first not in left and len(left) == n - 2 and e.project()["undo"] == "Remove cue", f"the Delete key takes the chosen cue off, one undo step ({e.project()['undo']})")
        e.undo()
        settle(0.3)
        c.expect(len(e.captions(tid)["cues"]) == n - 1, "undone: the cue back")
        sh.show_panel("captions")
        settle(0.3)
        sh.widgets["captions"].grab().save(os.path.join(a.dir, "captions.png"))
    finally:
        prefs_back.put_back()
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
    print(f"Captions shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
