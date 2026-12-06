"""The Titler, phase 1 (docs/titler-spec.md; crates/titler, editbrain_shell/titler.py,
kinds/titler.py): titles as vector documents the engine draws.

    .venv/bin/python python/titler_check.py --dir /tmp/titler

The shell check's project, a sequence with the camera file cut in:
- TitlerQuery: the built-in fonts listed (Inter, Noto Sans Arabic...); a lower third
  drawn premultiplied at 1920x1080 with nothing missing, and the same at 960x540 boxed
  down; laid out (its name in the bottom left); checked (a broken document said so);
  set_anchor moves the anchor and the position, the text drawn where it was.
- A Titler title made in a bin: a title clip with its document; its bin frame drawn
  from it. Cut in twice, nothing copied to its items (both read the clip's document);
  the document changed on the clip is one undo step, and the rendered cut shows the new
  name at both uses (the frames between untouched); undone.
- The Titler panel: New title makes one in the bin used last, loads it in the source
  monitor and edits it; typing new text keeps it on the clip after a pause; dragging the
  + Text adds a layer (moving a layer on the picture: titler_monitor_check.py).
- Keyframes (phase 2): a title fading and sliding in drawn at frames 0 and 6; the
  document at frame 6 half way; cut in, rendered moving frame by frame, then holding.
  In the Titler at frame 6 the opacity field reads 0.5, its ◆ lit; ◆ at frame 20 and a
  value makes a rotation key; a keyed property's field sets its key at the frame; a
  key's ease set; the keys drawn on the strip.
- Range animators (phase 3): a typewriter shows nothing, then half, then all; the
  Titler's Animate ▸ Rise by word puts an animator on the text from the frame shown;
  No animators takes it off.
- Rolls (phase 4): how a roll moves (2 pixels a frame, its length in frames); off the
  frame at its start, on it half way; + Roll adds a credit roll, the frame slider
  running its length. Cut into a sequence a roll renders, moving frame by frame;
  Render roll writes it as ProRes 4444 with alpha, every frame, at the record
  sequence's size.
- Pictures: + Picture adds a picture layer (its file and height in the form, no fill or
  outline), drawn by the engine where it is put and laid out for its handles. Credits
  imported from a CSV file make the roll, a [logo] row a picture rolling with them.
- Phase 5: Fill ▸ Gradient makes a two-color gradient, its angle and Each letter set
  from the form; Path ▸ Arc sets the letters along an arch; Straight and Solid again.
- Scripted effects: every text and title example runs, and moves the title; a failing
  script names its line (a name error, a syntax error, a property not known); an
  unchanged script is not run again. In the Titler, Animate ▸ Script… opens the editor
  with an example; Apply runs it and keeps it on the clip, which then drops in; an error
  is said and its line picked out; Remove script takes it off; Title script… likewise.
- Title files: a title has its own readable .ebtitle file in the library's titles
  folder; an edit is written to it and an undo follows; a file changed elsewhere is
  taken in when the title is opened; changed in both places, this project's is kept and
  the other saved beside it; importing from the library points at the same file, from
  elsewhere copies it in; every title and its file are together.
- Presets: every built-in one checks and draws with no missing characters, and (but the
  rolls, which step whole pixels) is the same at UHD as at HD within anti-aliasing; New from
  preset makes a title with its own file and its fields; filling them sets the name,
  the color and the speed (a color that isn't one refused); credits make a roll's
  lines; a saved preset is listed and makes the same title.
- Scripts from elsewhere: an imported title's script is held, skipped when scripts run,
  the Titler says it waits, and Apply runs it.
- The Assistant's title tools: the primer points at the guide; title_check says frames,
  missing characters and layers outside title-safe; title_look gives a contact sheet;
  make_title makes the title in the bin with an AI's script held; change_title changes it.
"""

import json
import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from editbrain_shell import titler as T  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

LOWER_THIRD = {
    "name": "Lower third",
    "layers": [
        {"type": "shape", "id": "bar", "shape": "rounded_rect", "geometry": {"size": [0.9, 0.16], "radius": 0.02},
         "transform": {"position": [-0.35, -0.32]}, "fill": "#2E6FD9cc"},
        {"type": "text", "id": "name", "content": "Jane Doe", "style": {"font_family": "Inter", "font_weight": 700, "size": 0.07},
         "transform": {"anchor": "baseline_left", "position": [-0.76, -0.31]}, "fill": "#ffffff",
         "shadow": {"offset": [0.004, -0.004], "blur": 0.006, "opacity": 0.6}},
        {"type": "text", "id": "ar", "content": "مرحبا", "style": {"size": 0.04}, "transform": {"position": [0.5, 0.3]}},
    ]}


def rgba(buf, w, h):
    return np.frombuffer(buf, np.uint8).reshape(h, w, 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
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

    # The title jobs asked of the engine, in short.
    examples = e.titler("script_examples")
    TEXT_EXAMPLES, TITLE_EXAMPLES = dict(examples["text"]), dict(examples["title"])

    def bake(doc, frames):
        ran = e.run_title_scripts(doc, length=frames)
        return ran["doc"], ran["errors"]

    def held(doc):
        return e.titler("scripts", doc)["held"]

    def ref_of(clip):
        return e.object(clip)["props"].get("editbrain.titler_file")

    def path_of(ref):
        return next((f["file"] for f in e.title_files()["files"] if ref and f["path"] == ref["path"] and f["part"] == ref["part"]), None)

    def read(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def text_of(doc):
        return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    def sync(clip):
        return next(iter(e.sync_title_files([clip])), "")

    sh = None
    try:
        seq, clip = cut(e, a.dir)

        print("== the engine")
        fams = dict(e.titler("fonts"))
        c.expect("Inter" in fams and "Noto Sans Arabic" in fams, f"the built-in fonts listed ({len(fams)} families)")
        info, buf, w, h = e.titler("render", LOWER_THIRD, width=1920, height=1080)
        big = rgba(buf, w, h)
        c.expect((w, h) == (1920, 1080) and info.get("notdef") == 0 and big[..., 3].sum() > 0, f"drawn at 1920x1080, nothing missing ({info})")
        c.expect(bool((big[..., :3] <= big[..., 3:4]).all()), "premultiplied: no channel over its alpha")
        _, sbuf, sw, shh = e.titler("render", LOWER_THIRD, width=960, height=540)
        small = rgba(sbuf, sw, shh).astype(float)
        boxed = big.astype(float).reshape(540, 2, 960, 2, 4).mean(axis=(1, 3))
        c.expect(np.abs(small - boxed).mean() < 1.0, f"the same at half the size ({np.abs(small - boxed).mean():.3f} levels apart on average)")
        lay = {b["id"]: b for b in e.titler("layout", LOWER_THIRD, width=1920, height=1080)}
        c.expect(lay["name"]["ink"][0] < 960 and lay["name"]["ink"][1] > 540 and len(lay["name"]["units"]) == 8, f"laid out: the name in the bottom left ({lay['name']['ink']})")
        bad = e.titler("check", {"layers": [{"type": "nonsense"}]})
        c.expect(bad and bad.get("ok") is False and bad.get("error"), f"a broken document said so ({bad})")
        moved = e.titler("set_anchor", LOWER_THIRD, layer="name", anchor="top_right")
        nl = next(l for l in moved["layers"] if l["id"] == "name")
        _, mbuf, _, _ = e.titler("render", moved, width=1920, height=1080)
        diff = np.abs(rgba(mbuf, 1920, 1080).astype(int) - big.astype(int)).max()
        c.expect(nl["transform"]["anchor"] == "top_right" and nl["transform"]["position"] != [-0.76, -0.31] and diff <= 2,
                 f"set_anchor: the anchor and position moved, the text drawn where it was (off by {diff})")

        print("== a Titler title in a bin")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Titles", "editbrain.contents": []})
        tclip = e.make_title("Lower third", doc=LOWER_THIRD, bin=b)["clip"]
        o = e.objects(ids=[tclip])[0]
        c.expect(o["props"].get(T.PROP, {}).get("name") == "Lower third" and e.objects(ids=[b])[0]["props"]["editbrain.contents"] == [tclip],
                 "a title clip with its document, in the bin, one undo step")
        th = None
        for _ in range(50):
            th = e.thumbnails([tclip], width=160)[0]
            if not th["pending"]:
                break
            time.sleep(0.1)
        px = np.frombuffer(th["rgb"], np.uint8).reshape(th["height"], th["width"], 3)
        c.expect(not th["error"] and px.max() > 200, f"its bin frame drawn from it ({th['error'] or px.max()})")
        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, tclip, ["V1"], 0, 48 * F, 0, patch={"V1": v2})
        e.edit_source("overwrite", seq, tclip, ["V1"], 0, 48 * F, 96 * F, patch={"V1": v2})
        items = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v2)["items"]
        c.expect(len(items) == 2 and all(T.PROP not in (it.get("props") or {}) for it in items), "cut in twice, nothing copied to the items")
        def frames(n_list):
            """The sequence rendered (its first 120 frames), the frames asked for as RGB."""
            import subprocess
            path = os.path.join(a.dir, f"cut{time.time_ns()}.mov")
            job = e.render(seq, "ProRes 422 HQ", 0, 120, path=path)
            t0 = time.time()
            r = None
            while time.time() - t0 < 120:
                r = next((x for x in e.status().renders if x.id == job), None)
                if r and r.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.1)
            out = {}
            wh = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                                capture_output=True, text=True, check=True).stdout.strip().splitlines()[0].split(",")
            fw, fh = int(wh[0]), int(wh[1])
            for n in n_list:
                raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", f"select=eq(n\\,{n})", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                     capture_output=True, check=True).stdout
                out[n] = np.frombuffer(raw, np.uint8).reshape(fh, fw, 3).astype(int)
            return out

        before = frames([10, 110, 60])
        doc2 = dict(LOWER_THIRD)
        doc2["layers"] = [dict(l) for l in LOWER_THIRD["layers"]]
        doc2["layers"][1] = dict(doc2["layers"][1], content="John Smith")
        version = e.project()["version"]
        e.set_property(tclip, T.PROP, doc2)
        c.expect(e.project()["version"] == version + 1, "the document changed on the clip: one undo step")
        after = frames([10, 110, 60])
        d_first = np.abs(after[10] - before[10]).mean()
        d_second = np.abs(after[110] - before[110]).mean()
        d_none = np.abs(after[60] - before[60]).mean()
        c.expect(d_first > 0.05 and d_second > 0.05 and d_none < 0.01 and np.abs(after[10] - after[110]).mean() < 0.5 + np.abs(before[10] - before[110]).mean(),
                 f"rendered: both uses show the new name, the frames between untouched ({d_first:.3f}, {d_second:.3f}, {d_none:.4f})")
        e.undo()
        c.expect(e.objects(ids=[tclip])[0]["props"][T.PROP]["layers"][1]["content"] == "Jane Doe", "undone")

        print("== the Titler panel")
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        ctx = A.Context(sh, None)
        made = A.ACTIONS["titler.new"].fn(ctx, name="Card")
        settle(0.6)
        host = sh.widgets.get("titler")
        panel = host.instance if host is not None else None
        c.expect(panel is not None and panel.clip == made and T.doc_of(e, made) is not None, "New title: made, opened in the Titler")
        c.expect(sh.monitor_states["source"].target == made, "and loaded in the source monitor")
        if panel is not None:
            panel.fields["content"].setPlainText("Night Shoot")
            until(lambda: (T.doc_of(e, made) or {}).get("layers", [{}])[0].get("content") == "Night Shoot", 3)
            c.expect((T.doc_of(e, made) or {}).get("layers", [{}])[0].get("content") == "Night Shoot", "typed text kept on the title after a pause")
            settle(0.3)
            n0 = len(panel.doc["layers"])
            panel.add_text()
            panel.keep_now()
            c.expect(len(T.doc_of(e, made)["layers"]) == n0 + 1, "+ Text: a layer added")

        print("== keyframes (phase 2)")
        fade = {"layers": [{"type": "text", "id": "t", "content": "Fade", "style": {"size": 0.1}, "fill": "#ffffff",
                            "keyframes": {"transform.opacity": [{"t": 0, "v": 0}, {"t": 12, "v": 1}],
                                          "transform.position": [{"t": 0, "v": [-0.4, 0]}, {"t": 12, "v": [0, 0]}]}}]}
        i0, b0, w0, h0 = e.titler("render", fade, width=480, height=270, frame=0)
        i6, b6, _, _ = e.titler("render", fade, width=480, height=270, frame=6)
        a0, a6 = rgba(b0, w0, h0)[..., 3].sum(), rgba(b6, w0, h0)[..., 3].sum()
        c.expect(a0 == 0 and a6 > 0, f"frame 0 drawn at opacity 0, frame 6 half in ({a0}, {a6})")
        at6 = e.titler("at", fade, frame=6)
        c.expect(abs(at6["layers"][0]["transform"]["opacity"] - 0.5) < 1e-6 and abs(at6["layers"][0]["transform"]["position"][0] + 0.2) < 1e-6,
                 f"the document at frame 6: opacity 0.5, half way across ({at6['layers'][0]['transform']})")
        fc = e.make_title("Fade", doc=fade, bin=b)["clip"]
        v3 = e.add_track(seq, "video", "V3")
        e.edit_source("overwrite", seq, fc, ["V1"], 0, 24 * F, 0, patch={"V1": v3})
        got = frames([0, 6, 18])
        c.expect(np.abs(got[6] - got[0]).mean() > 0.05 and np.abs(got[18] - got[6]).mean() > 0.05,
                 "rendered in the cut: it fades and slides in frame by frame, then holds")
        if panel is not None:
            panel.edit(fc)
            settle(0.3)
            panel.go_to_frame(6)
            c.expect(abs(panel.fields["opacity"].value() - 0.5) < 0.01 and panel.key_buttons["opacity"].has_keys,
                     f"the Titler at frame 6: its opacity field 0.5, key circle drawn as keyed ({panel.fields['opacity'].value()})")
            panel.go_to_frame(20)
            panel.toggle_key("rotation")
            panel.fields["rotation"].setValue(15.0)
            panel.keep_now()
            kr = (T.doc_of(e, fc)["layers"][0].get("keyframes") or {}).get("transform.rotation")
            c.expect(kr == [{"t": 20, "v": 15.0}], f"◆ at frame 20 then a value: a rotation key there ({kr})")
            panel.fields["opacity"].setValue(0.8)
            panel.keep_now()
            ko = T.doc_of(e, fc)["layers"][0]["keyframes"]["transform.opacity"]
            c.expect([k["t"] for k in ko] == [0, 12, 20] and ko[-1]["v"] == 0.8, f"a keyed property's field sets its key at this frame ({ko})")
            panel.set_ease("transform.opacity", 0, "ease_out")
            panel.keep_now()
            c.expect(T.doc_of(e, fc)["layers"][0]["keyframes"]["transform.opacity"][0].get("ease") == "ease_out", "a key's ease set")
            c.expect("transform.rotation" in panel.strip.paths() and panel.strip.grab().width() > 0, "the keys drawn on the strip")

            print("== range animators (phase 3)")
            tw = {"layers": [{"type": "text", "id": "t", "content": "Typewriter", "style": {"size": 0.1}, "fill": "#ffffff",
                              "animators": [{"selector": {"unit": "chars", "start": 0, "end": 1}, "properties": {"opacity": 0},
                                             "keyframes": {"selector.start": [{"t": 0, "v": 0}, {"t": 20, "v": 1}]}}]}]}
            a0 = rgba(e.titler("render", tw, width=480, height=270, frame=0)[1], 480, 270)[..., 3].sum()
            a10 = rgba(e.titler("render", tw, width=480, height=270, frame=10)[1], 480, 270)[..., 3].sum()
            a20 = rgba(e.titler("render", tw, width=480, height=270, frame=20)[1], 480, 270)[..., 3].sum()
            c.expect(a0 == 0 < a10 < a20, f"a typewriter: nothing, then half, then all ({a0}, {a10}, {a20})")
            panel.edit(fc)
            settle(0.3)
            panel.go_to_frame(30)
            k = next(i for i in range(panel.animate.count()) if panel.animate.itemData(i) == "rise_words")
            panel.add_animator(panel.animate.itemData(k))
            panel.keep_now()
            ans = T.doc_of(e, fc)["layers"][0].get("animators") or []
            c.expect(len(ans) == 1 and ans[0]["name"] == "Rise by word" and ans[0]["keyframes"]["selector.start"][0]["t"] == 30,
                     f"Animate ▸ Rise by word: an animator from frame 30 ({[a.get('name') for a in ans]})")
            panel.add_animator("none")
            panel.keep_now()
            c.expect(not T.doc_of(e, fc)["layers"][0].get("animators"), "No animators: taken off")

            print("== rolls and crawls (phase 4)")
            roll = {"layers": [{"type": "scroll", "id": "r", "direction": "up", "speed": {"mode": "rate", "px_per_frame": 2},
                                "children": [{"type": "text", "id": f"l{k}", "content": f"Line {k}", "style": {"size": 0.05}, "fill": "#ffffff",
                                              "transform": {"position": [0, -k * 0.08]}} for k in range(5)]}]}
            pl = e.titler("scroll", roll, width=960, height=540)
            c.expect(pl and pl[0]["px_per_frame"] == 2 and pl[0]["frames"] > 270 and not pl[0]["snapped"], f"how the roll moves: 2 pixels a frame, its frames ({pl})")
            mid = pl[0]["frames"] // 2
            am = rgba(e.titler("render", roll, width=960, height=540, frame=mid)[1], 960, 540)[..., 3].sum()
            a_0 = rgba(e.titler("render", roll, width=960, height=540, frame=0)[1], 960, 540)[..., 3].sum()
            c.expect(a_0 == 0 and am > 0, "drawn off the frame at its start, on it half way")
            panel.add_roll()
            panel.keep_now()
            c.expect(any(l.get("type") == "scroll" for l in T.doc_of(e, fc)["layers"]) and panel.frames() > 300, f"+ Roll: a credit roll, the frames running its length ({panel.frames()})")

            # A roll in a sequence: drawn as it plays, moving every frame.
            fast = {"layers": [{"type": "scroll", "id": "r", "direction": "up", "speed": {"mode": "rate", "px_per_frame": 12},
                                "children": [{"type": "text", "id": f"l{k}", "content": f"Credit line {k}", "style": {"size": 0.06}, "fill": "#ffffff",
                                              "transform": {"position": [0, -k * 0.1]}} for k in range(12)]}]}
            rc = e.make_title("Roll", doc=fast, bin=b)["clip"]
            v4 = e.add_track(seq, "video", "V4")
            e.edit_source("overwrite", seq, rc, ["V1"], 0, 120 * F, 0, patch={"V1": v4})
            probs = [p for p in (e.timeline(seq).get("problems") or []) if "roll" in str(p).lower()]
            got = frames([0, 40, 41, 80])
            moved = [np.abs(got[x] - got[y]).mean() for x, y in ((40, 41), (41, 80))]
            c.expect(not probs and all(m > 0.05 for m in moved), f"cut into a sequence, the roll renders, moving frame by frame ({moved}, {probs})")

            # Render roll: a ProRes 4444 movie with its alpha.
            panel.edit(rc)
            settle(0.3)
            out = os.path.join(a.dir, "Roll roll.mov")
            # In the record monitor, a square sequence: the roll is rendered at its size.
            square = e.add_sequence("Square", (24, 1), size=(1080, 1080))
            e.set_monitor("record")
            e.play_sequence(square, size=(1080, 1080))
            e.pause()
            until(lambda: any(m.monitor == 1 and m.canvas_width == 1080 and m.canvas_height == 1080 for m in e.status().monitors), 3)
            got_path = panel.render_roll(out, wait=True)
            import subprocess
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt,nb_frames", "-of", "csv=p=0", out],
                                   capture_output=True, text=True).stdout.strip() if got_path else ""
            want = max(p["frames"] for p in e.titler("scroll", fast, width=1080, height=1080)) + 1
            c.expect(got_path == out and probe.startswith("prores,yuva444p") and probe.endswith(f",{want}"),
                     f"Render roll: ProRes 4444 with alpha, every frame of the roll ({probe}, {want} frames)")
            size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", out],
                                  capture_output=True, text=True).stdout.strip()
            rec = next((m for m in e.status().monitors if m.monitor == 1), None)
            c.expect(size == "1080,1080" and panel.canvas() == (1080, 1080),
                     f"at the record sequence's size ({size}, the record monitor's {rec and (rec.canvas_width, rec.canvas_height)})")

            print("== pictures in titles")
            from PySide6 import QtGui as QG
            logo = os.path.join(a.dir, "logo.png")
            im = QG.QImage(200, 100, QG.QImage.Format.Format_RGBA8888)
            im.fill(QG.QColor(255, 0, 0))
            im.save(logo)
            panel.edit(fc)
            settle(0.3)
            panel.add_picture(logo)
            panel.keep_now()
            pic = next((l for l in T.doc_of(e, fc)["layers"] if l.get("type") == "image"), None)
            c.expect(pic and pic["src"] == logo and panel.fields["picture_src"].isVisibleTo(panel.root) and not panel.fields["fill"].isVisibleTo(panel.root),
                     "+ Picture: a picture layer, its file and height in the form (no fill or outline)")
            px = rgba(e.titler("render", {"layers": [pic]}, width=960, height=540, frame=0)[1], 960, 540)
            c.expect(tuple(px[270, 480]) == (255, 0, 0, 255) and px[270, 100, 3] == 0, f"drawn by the engine where it is put ({tuple(px[270, 480])})")
            lay = e.titler("layout", {"layers": [pic]}, width=960, height=540, frame=0) or []
            box = lay[0].get("box") if lay and isinstance(lay[0], dict) else (lay[0][1] if lay else None)
            c.expect(bool(lay), f"and laid out, so the monitor can show its handles ({str(lay)[:120]})")
            panel.fields["picture_h"].setValue(0.5)
            panel.keep_now()
            pic = next(l for l in T.doc_of(e, fc)["layers"] if l.get("type") == "image")
            c.expect(abs(pic.get("height", 0) - 0.5) < 1e-6, f"its height set from the form ({pic.get('height')})")

            print("== gradients and text on a path (phase 5)")
            tl = next(l for l in T.doc_of(e, fc)["layers"] if l.get("type") == "text")
            panel.choose(tl["id"])
            settle(0.1)
            panel.fields["fill_kind"].setCurrentText("Gradient")
            panel.fields["fill_per"].setCurrentText("Each letter")
            panel.fields["fill_angle"].setValue(90)
            panel.keep_now()
            tl = next(l for l in T.doc_of(e, fc)["layers"] if l.get("id") == tl["id"])
            fl = tl.get("fill")
            c.expect(isinstance(fl, dict) and fl.get("type") == "linear" and fl.get("per") == "glyph" and abs(fl["to"][1] - 1.0) < 1e-3 and panel.fields["fill2"].isVisibleTo(panel.root),
                     f"Fill ▸ Gradient: two colors, bottom to top, over each letter ({fl})")
            panel.fields["path_shape"].setCurrentText("Arc")
            panel.fields["path_amount"].setValue(0.3)
            panel.keep_now()
            tl = next(l for l in T.doc_of(e, fc)["layers"] if l.get("id") == tl["id"])
            op = tl.get("on_path") or {}
            units = (e.titler("layout", {"layers": [tl]}, width=960, height=540, frame=0) or [{}])[0].get("units") or []
            ys = [(u[3][1] + u[3][3]) / 2 for u in units if u[3][2] > u[3][0]]
            c.expect(op.get("shape") == "arc" and abs(op.get("amount", 0) - 0.3) < 1e-6 and op.get("d", "").startswith("M ") and len(ys) > 2 and max(ys) - min(ys) > 10,
                     f"Path ▸ Arc, bent 30%: its letters along an arch ({op.get('shape')}, {op.get('amount')}, the letters' heights {[round(y) for y in ys][:6]})")
            panel.fields["path_shape"].setCurrentText("Straight")
            panel.fields["fill_kind"].setCurrentText("Solid")
            panel.keep_now()
            tl = next(l for l in T.doc_of(e, fc)["layers"] if l.get("id") == tl["id"])
            c.expect("on_path" not in tl and isinstance(tl.get("fill"), str), "and straight and solid again")

            print("== credits from a file, logos among them")
            k = next(i for i in range(panel.preset_list.count()) if panel.preset_list.itemData(i) == "end_credits")
            panel.from_preset(panel.preset_list.itemData(k))
            settle(0.4)
            cc = panel.clip
            csv_path = os.path.join(a.dir, "credits.csv")
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write(f"# Cast,\nMara,Lena Holt\nTomas,Ivo Brandt\n,\n[{logo}],\nDirected by,Jo Park\n")
            panel.import_credits("credits", panel.field_widgets["credits"], csv_path)
            panel.keep_now()
            kids = next(l for l in T.doc_of(e, cc)["layers"] if l.get("type") == "scroll")["children"]
            kinds = [x["type"] for x in kids]
            c.expect(panel.field_widgets["credits"].toPlainText().startswith("# Cast\nMara | Lena Holt") and kinds.count("image") == 1 and len(kids) == 8,
                     f"Import…: a CSV's rows made the roll, a [logo] row a picture in it ({kinds})")
            rd = T.doc_of(e, cc)
            plans = e.titler("scroll", rd, width=960, height=540) or []
            red = max(int(((lambda p: (p[..., 0] > 200) & (p[..., 1] < 60) & (p[..., 3] > 200))(rgba(e.titler("render", rd, width=960, height=540, frame=f)[1], 960, 540))).sum())
                      for f in range(0, plans[0]["frames"], 15))
            c.expect(red > 500, f"the logo rolls with the credits ({red} red pixels at its most)")

            print("== scripted effects (phase 3)")
            base = {"layers": [{"type": "text", "id": "t", "content": "Scripted words here", "style": {"size": 0.08}, "fill": "#ffffff"},
                               {"type": "shape", "id": "bar", "shape": "rect", "size": [0.6, 0.02], "fill": "#2e6fd9", "transform": {"position": [0, -0.08]}}]}
            for name, code in TEXT_EXAMPLES.items():
                d = json.loads(json.dumps(base))
                d["layers"][0]["animators"] = [{"name": name, "unit": "chars", "script": {"code": code}}]
                d, errs = bake(d, 48)
                f_a = e.titler("render", d, width=480, height=270, frame=2)[1]
                f_b = e.titler("render", d, width=480, height=270, frame=14)[1]
                c.expect(not errs and d["layers"][0]["animators"][0].get("baked") and f_a != f_b, f"text example {name!r}: runs, and frames 2 and 14 differ ({errs})")
            for name, code in TITLE_EXAMPLES.items():
                d = json.loads(json.dumps(base))
                d["script"] = {"code": code}
                d, errs = bake(d, 60)
                c.expect(not errs and d["script"].get("baked") and e.titler("render", d, width=480, height=270, frame=3)[1] != e.titler("render", d, width=480, height=270, frame=40)[1],
                         f"title example {name!r}: runs, and it moves ({errs})")
            bad = json.loads(json.dumps(base))
            bad["layers"][0]["animators"] = [{"name": "Bad", "script": {"code": "def animate(unit, t):\n    x = 1\n    return {'opacity': nope}\n"}}]
            bad, errs = bake(bad, 10)
            c.expect(errs and errs[0]["line"] == 3 and "nope" in errs[0]["text"] and "error" in bad["layers"][0]["animators"][0]["script"], f"a failing script names its line ({errs and errs[0]['text']})")
            syn = json.loads(json.dumps(base))
            syn["script"] = {"code": "def frame(t, title):\n    return {{\n"}
            syn, errs = bake(syn, 10)
            c.expect(errs and errs[0]["line"] in (2, 3) and errs[0]["where"] == "title script", f"a syntax error names its line ({errs and errs[0]['text']})")
            wrong = json.loads(json.dumps(base))
            wrong["layers"][0]["animators"] = [{"script": {"code": "def animate(unit, t):\n    return {'colour': '#fff'}\n"}}]
            _, errs = bake(wrong, 10)
            c.expect(errs and "no property 'colour'" in errs[0]["text"], f"an unknown property is named ({errs and errs[0]['text']})")
            again, errs = bake(d, 60)
            c.expect(again == d and not errs, "unchanged: not run again")

            # The Titler: a text script and a title script, kept on the clip, played from it.
            panel.edit(fc)
            settle(0.3)
            panel.layer_id = next(l["id"] for l in panel.doc["layers"] if l.get("type") == "text")
            panel.fill_layers()
            k = next(i for i in range(panel.animate.count()) if panel.animate.itemData(i) == "script")
            panel.add_animator(panel.animate.itemData(k))
            dlg = panel.script_dialog
            c.expect(dlg is not None and dlg.isVisible() and "def animate" in dlg.code.toPlainText(), "Animate ▸ Script…: the editor, a working example in it")
            dlg.code.setPlainText(TEXT_EXAMPLES["Drop in"])
            dlg.apply()
            settle(0.2)
            kept = T.doc_of(e, fc)
            an = next((a for l in kept["layers"] for a in l.get("animators") or [] if "script" in a), None)
            c.expect(an and an.get("baked") and "Ran over" in dlg.status.text(), f"Apply: run and kept on the clip ({dlg.status.text()})")
            p0 = e.titler("render", clip=fc, width=480, height=270, frame=0)[1]
            p30 = e.titler("render", clip=fc, width=480, height=270, frame=30)[1]
            c.expect(p0 != p30 and rgba(p0, 480, 270)[..., 3].sum() < rgba(p30, 480, 270)[..., 3].sum(), "the clip drops in: less at frame 0 than at 30")
            dlg.code.setPlainText("def animate(unit, t):\n    return {'opacity': undefined_name}\n")
            dlg.apply()
            c.expect("line 2" in dlg.status.text() and dlg.code.textCursor().blockNumber() == 1, f"an error: said, its line picked out ({dlg.status.text()})")
            dlg.remove()
            settle(0.2)
            c.expect(not any("script" in a for l in T.doc_of(e, fc)["layers"] for a in l.get("animators") or []), "Remove script: taken off")
            dlg.close()
            tdlg = panel.open_script("title")
            tdlg.apply()
            settle(0.2)
            c.expect((T.doc_of(e, fc).get("script") or {}).get("baked") and "Ran over" in tdlg.status.text(), f"Title script…: the example runs and is kept ({tdlg.status.text()})")
            tdlg.remove()
            tdlg.close()
            c.expect(not T.doc_of(e, fc).get("script"), "the title script taken off")

            print("== title files")
            ref = ref_of(fc)
            fpath = path_of(ref)
            c.expect(ref and ref["path"].startswith("titles/") and ref["path"].endswith(".ebtitle") and fpath and os.path.exists(fpath),
                     f"a title has its own .ebtitle file in the library's titles folder ({ref}, {fpath})")
            c.expect(fpath and read(fpath) == T.doc_of(e, fc), "the file holds the title")
            c.expect(fpath and open(fpath, encoding="utf-8").read().startswith("{\n  "), "written readable: indented")
            panel.edit(fc)
            settle(0.2)
            tl = next(l for l in panel.doc["layers"] if l.get("type") == "text")
            tl["content"] = "Written to its file"
            panel.changed()
            panel.keep_now()
            c.expect(read(fpath) == T.doc_of(e, fc) and "Written to its file" in open(fpath, encoding="utf-8").read(), "an edit is written to the file")
            e.undo()
            settle(0.4)
            sync(fc)
            c.expect("Written to its file" not in open(fpath, encoding="utf-8").read() and read(fpath) == T.doc_of(e, fc), "undone: the file follows the clip")
            # Changed elsewhere (another project, a text editor): taken in on opening.
            outside = read(fpath)
            next(l for l in outside["layers"] if l.get("type") == "text")["content"] = "Changed elsewhere"
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(text_of(outside))
            panel.clip = 0
            panel.edit(fc)
            settle(0.2)
            c.expect(T.doc_of(e, fc) == outside and any("Changed elsewhere" == l.get("content") for l in panel.doc["layers"]),
                     "a file changed elsewhere: taken in when the title is opened")
            # Changed in both places: this project's kept, the other's saved beside it.
            here = T.doc_of(e, fc)
            next(l for l in here["layers"] if l.get("type") == "text")["content"] = "Changed here"
            e.set_property(fc, T.PROP, here)
            other = json.loads(json.dumps(outside))
            next(l for l in other["layers"] if l.get("type") == "text")["content"] = "Changed there"
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(text_of(other))
            r = sync(fc)
            beside = [n for n in os.listdir(os.path.dirname(fpath)) if "changed elsewhere" in n]
            c.expect(r == "both" and T.doc_of(e, fc) == here and read(fpath) == here and beside
                     and read(os.path.join(os.path.dirname(fpath), beside[0])) == other, f"changed in both places: kept here, the other saved beside ({r}, {beside})")
            # Imported: from inside the library it points at the same file; from outside, copied in.
            c2 = A.ACTIONS["titler.import_file"].fn(ctx, path=fpath)["clip"]
            c.expect(path_of(ref_of(c2)) == fpath and T.doc_of(e, c2) == here, "imported from the library: the same file, the same title")
            ext = os.path.join(a.dir, "handed over.ebtitle")
            with open(ext, "w", encoding="utf-8") as f:
                f.write(text_of(other))
            c3 = A.ACTIONS["titler.import_file"].fn(ctx, path=ext)["clip"]
            p3 = path_of(ref_of(c3))
            c.expect(p3 and p3 != ext and os.path.dirname(p3) == os.path.dirname(fpath) and T.doc_of(e, c3) == other,
                     f"imported from elsewhere: copied into the library's titles ({p3})")
            got = e.sync_title_files([o["id"] for o in e.objects(kinds="editbrain.clip")])
            c.expect(not got.get("both") and not got.get("taken") and not any(k.startswith("failed") for k in got), f"every title and its file together ({got})")

            print("== presets")
            names = [p["name"] for p in e.title_presets()]
            c.expect(len(names) >= 13 and {"lower_third_bar", "end_credits", "news_ticker", "trailer_card"} <= set(names), f"the built-in presets listed ({len(names)})")
            for n in names:
                d = e.title_preset(n)
                ck = e.titler("check", d)
                drawn = rgba(e.titler("render", d, width=480, height=270, frame=60)[1], 480, 270)[..., 3].sum()
                c.expect(ck.get("ok") and ck.get("notdef") == 0 and drawn > 0, f"preset {n}: checks and draws, no missing characters")
                if not e.titler("scripts", d)["has"] and not any(l.get("type") == "scroll" for l in d.get("layers") or []):
                    # The same at any size (§11): at 2160 lines the 1080 picture, within
                    # anti-aliasing (rolls step whole pixels of their size, so differ).
                    small = rgba(e.titler("render", d, width=1920, height=1080, frame=60)[1], 1920, 1080)[..., 3].astype(float)
                    big = rgba(e.titler("render", d, width=3840, height=2160, frame=60)[1], 3840, 2160)[..., 3].astype(float)
                    down = big.reshape(1080, 2, 1920, 2).mean(axis=(1, 3))
                    inked = (small > 0) | (down > 0)
                    diff = float(np.abs(small - down)[inked].mean()) if inked.any() else 0.0
                    c.expect(diff < 8.0, f"preset {n}: the same at UHD as at HD, within anti-aliasing (mean difference {diff:.2f} of 255)")
            k = next(i for i in range(panel.preset_list.count()) if panel.preset_list.itemData(i) == "lower_third_bar")
            panel.from_preset(panel.preset_list.itemData(k))
            settle(0.4)
            pc = panel.clip
            pd = T.doc_of(e, pc)
            c.expect(pd and pd.get("preset", {}).get("name") == "lower_third_bar" and ref_of(pc), "New from preset: a title from it, with its own file")
            c.expect(panel.fields_box.isVisible() and set(panel.field_widgets) == {"name", "role", "accent", "speed"}, f"its fields to fill in ({list(panel.field_widgets)})")
            panel.set_field("name", "Dr Ana Ruiz")
            panel.set_field("accent", "#00a676")
            panel.set_field("speed", 40)
            panel.keep_now()
            pd = T.doc_of(e, pc)
            ly = {l["id"]: l for l in pd["layers"]}
            c.expect(ly["name"]["content"] == "Dr Ana Ruiz" and ly["bar"]["fill"] == "#00a676" and ly["bar"]["keyframes"]["transform.scale"][-1]["t"] == 24,
                     f"fields filled: the name, the bar's color, twice as slow ({ly['bar']['keyframes']['transform.scale'][-1]['t']})")
            panel.set_field("accent", "blue")
            c.expect(T.doc_of(e, pc)["layers"][0]["fill"] == "#00a676", "a color that isn't one: refused, said")
            roll = e.title_preset("end_credits", {"credits": "# Cast\nMara | Lena Holt\n\nThanks"})
            c.expect(len(roll["layers"][0]["children"]) == 4, f"credits made into the roll's lines ({len(roll['layers'][0]['children'])})")
            saved_path = e.save_title_preset("Ana lower third", doc=T.doc_of(e, pc))["path"]
            c.expect("saved:Ana lower third" in [p["name"] for p in e.title_presets()] and e.title_preset("saved:Ana lower third")["layers"][1]["content"] == "Dr Ana Ruiz",
                     "saved as a preset: listed, and makes the same title")
            e.remove_title_preset("saved:Ana lower third")
            c.expect(not os.path.exists(saved_path) and "saved:Ana lower third" not in [p["name"] for p in e.title_presets()], "and removed again")

            print("== scripts from elsewhere wait")
            sd = json.loads(json.dumps(base))
            sd["layers"][0]["animators"] = [{"name": "Wave", "unit": "chars", "script": {"code": TEXT_EXAMPLES["Wave"]}}]
            sp = os.path.join(a.dir, "scripted from elsewhere.ebtitle")
            with open(sp, "w", encoding="utf-8") as f:
                f.write(text_of(sd))
            sc = A.ACTIONS["titler.import_file"].fn(ctx, path=sp)["clip"]
            sdoc = T.doc_of(e, sc)
            c.expect(held(sdoc) == 1 and not sdoc["layers"][0]["animators"][0].get("baked"), "an imported title's script: held, not run")
            again, errs = bake(sdoc, 48)
            c.expect(not again["layers"][0]["animators"][0].get("baked"), "running scripts skips it")
            panel.edit(sc)
            settle(0.2)
            c.expect("not run" in panel.title.text(), f"the Titler says it waits ({panel.title.text()})")
            panel.layer_id = "t"
            panel.fill_layers()
            dl = panel.open_script("text")
            dl.apply()
            settle(0.2)
            sdoc = T.doc_of(e, sc)
            c.expect(held(sdoc) == 0 and sdoc["layers"][0]["animators"][0].get("baked"), "Apply in the editor: the person runs it")
            dl.close()

            print("== the Assistant's title tools")
            from editbrain_ai.tools import Tools
            from editbrain_shell import ai_preview as AP
            tools = Tools(engine=e)
            c.expect("title_presets" in tools.primer() and "lower_third_bar" in tools.title_guide(), "the primer points at the title guide; the guide names the presets")
            td = tools.title_from_preset("card_centred", {"title": "Ana Ruiz"})
            tc = tools.title_check(td)
            c.expect(tc["ok"] and tc["missing_characters"] == 0 and tc["frames"] >= 30 and not tc["outside_title_safe"], f"title_check: right, its frames ({tc})")
            wide = json.loads(json.dumps(td))
            wide["layers"][0]["transform"]["position"] = [0.75, 0.0]
            c.expect(tools.title_check(wide)["outside_title_safe"] == ["title"], "title_check: a layer outside title-safe named")
            look = tools.title_look(td, width=320)
            with open(look["path"], "rb") as f:
                head = f.read(24)
            c.expect(head.startswith(b"\x89PNG") and int.from_bytes(head[16:20], "big") == 3 * 320 + 4 * 6 and len(look["frames"]) == 6,
                     f"title_look: a contact sheet of six frames ({look['frames']})")
            keep_back = CM.preferences_kept(e, AP.KEEP)
            e.set_preference(AP.KEEP, True)
            try:
                sdd = json.loads(json.dumps(td))
                sdd["layers"][0]["animators"] = [{"name": "Wave", "unit": "chars", "script": {"code": TEXT_EXAMPLES["Wave"]}}]
                before = {o["id"] for o in e.objects(kinds="editbrain.clip")}
                r = tools.make_title("Ana card", sdd, seconds=4, bin=b)
                new = [o for o in e.objects(kinds="editbrain.clip") if o["id"] not in before]
                ok_make = r.get("kept") and len(new) == 1 and new[0]["props"]["editbrain.titler"]["layers"][0]["content"] == "Ana Ruiz"
                c.expect(ok_make and new[0]["id"] in e.object(b)["props"]["editbrain.contents"], f"make_title: the title made, in the bin ({r})")
                c.expect(ok_make and held(new[0]["props"]["editbrain.titler"]) == 1, "a script the AI wrote: held for the person")
                if ok_make:
                    nd = new[0]["props"]["editbrain.titler"]
                    nd["layers"][0]["fill"] = "#ffcc33"
                    tools.change_title(new[0]["id"], nd)
                    c.expect(T.doc_of(e, new[0]["id"])["layers"][0]["fill"] == "#ffcc33", "change_title: the title changed")
            finally:
                keep_back.put_back()
    finally:
        if sh is not None and sh.windows:
            sh.close()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Titler check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
