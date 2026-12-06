"""Edit interchange: a sequence sent as OTIO, EDL, FCP 7 XML and AAF and brought back, and the panel.

    .venv/bin/python python/interchange_check.py --dir /tmp/interchange

The shell check's camera file cut in on V1 and A1, three pieces (cuts at frames 1200
and 1800, a 12-frame centered dissolve on V1 at 1200), a level on the second A1 piece, a sequence marker.
- OTIO: written with the timeline, both tracks, the dissolve, the marker and each clip's
  file as a file:// URL; the report says levels ride in editbrain's notes. (Read by
  OpenTimelineIO itself too, when it is installed.)
- Brought back: a new sequence, one undo step, the same pieces at the same places from
  the same clip and times, picture and sound linked, the level, the dissolve and the
  marker as they were.
- EDL: TITLE and FCM, the cut and the D event (12 frames, its cut moved 6 earlier), the
  clip's name and file in comments, the marker as a LOC; the report says the levels
  were left out.
- Brought in at 23.976: the same picture, the dissolve starting at its cut, the report
  saying so.
- FCP 7 XML: six clipitems, the dissolve, the level, linked; brought back the same.
- AAF: one compound file with the sound inside (2-second handles), brought back the same
  with the marker; the sound as WAVs beside it (each a Broadcast WAV at least its piece
  long, with the camera's sound in it), brought back the same; not carried, the AAF
  alone; an unknown way of carrying sound refused.
- A list naming a clip the project hasn't: left out, a red "Missing:" marker there, in
  the missing list with its file.
- The panel: Window ▸ Interchange opens it on the record monitor's sequence, OTIO
  chosen; AAF chosen, it asks how the sound goes and the handles (2 seconds), handles
  grayed when the sound isn't carried, Send writes the AAF and its WAVs; EDL chosen,
  Send writes the list and shows the report; Bring in makes the
  sequence and offers to open it; refused things are said in it.
"""

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, F, cut  # noqa: E402

GAIN = "editbrain.gain"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 400 * F, 600 * F, 1200 * F)
        tl = e.timeline(seq)
        tracks = {t["label"]: t for t in tl["tracks"]}
        v1, a1 = tracks["V1"], tracks["A1"]
        e.set_transition([v1["id"]], 1200 * F, frames=12)
        second_a = sorted(a1["items"], key=lambda i: i["start"])[1]
        e.set_property(second_a["id"], GAIN, 0.5)
        e.add_marker(seq, 300 * F, name="look", note="here")

        def pieces(s):
            out = {}
            for t in e.timeline(s)["tracks"]:
                out[t["label"]] = [(i["start"] // F, i["dur"] // F, i["source_in"] // F, json.dumps(i["source"], sort_keys=True),
                                    (i.get("props") or {}).get(GAIN), ((i.get("props") or {}).get("editbrain.transition") or {}).get("frames"))
                                   for i in sorted(t["items"], key=lambda i: i["start"])]
            return out

        before = pieces(seq)
        print("== otio")
        path = os.path.join(a.dir, "cut.otio")
        got = e.export_interchange(seq, path)
        doc = json.load(open(path, encoding="utf-8"))
        kids = doc["tracks"]["children"]
        schemas = [ch["OTIO_SCHEMA"] for ch in kids[0]["children"]]
        url = next(ch for ch in kids[0]["children"] if ch["OTIO_SCHEMA"] == "Clip.2")["media_references"]["DEFAULT_MEDIA"]["target_url"]
        c.expect(got["files"] == [path] and doc["OTIO_SCHEMA"] == "Timeline.1" and [k["kind"] for k in kids] == ["Video", "Audio"],
                 f"written: a Timeline.1 with a picture and a sound track ({got['files']})")
        c.expect(schemas == ["Clip.2", "Transition.1", "Clip.2", "Clip.2"] and url.startswith("file:///"), f"V1: a clip, the dissolve, two clips; each clip's file a file:// URL ({schemas}, {url[:40]})")
        c.expect(doc["global_start_time"]["value"] == 86400 and doc["tracks"]["markers"][0]["name"] == "look", "it starts at 01:00:00:00, the marker with it")
        whats = [n["what"] for n in got["report"]["notes"]]
        c.expect(any("editbrain's own notes" in w for w in whats), f"the report says the level rides in editbrain's notes ({whats})")
        try:
            import opentimelineio as otio
            t = otio.adapters.read_from_file(path)
            c.expect(len(t.video_tracks()) == 1 and len(t.audio_tracks()) == 1 and len(list(t.find_clips())) == 6, "OpenTimelineIO reads it: one picture track, one sound, six clips")
        except ImportError:
            print("  (OpenTimelineIO not installed here: its own reading skipped)")

        print("== otio brought back")
        version = e.project()["version"]
        back = e.import_interchange(path, name="cut back")
        s2 = back["sequence"]
        after = pieces(s2)
        c.expect(after == before, f"the same pieces, sources, times, level and dissolve ({after} against {before})")
        c.expect(back["placed"] == 6 and not back["missing"], f"all six placed, none missing ({back['placed']}, {back['missing']})")
        links = [(i.get("props") or {}).get("editbrain.link") for t in e.timeline(s2)["tracks"] for i in sorted(t["items"], key=lambda i: i["start"])]
        c.expect(len(links) == 6 and None not in links and links[:3] == links[3:] and len(set(links)) == 3, f"picture and sound of each linked ({links})")
        ms = [m for m in e.markers(sequence=s2)["markers"] if m["kind"] == "sequence"]
        c.expect([(m["at"] // F, m["name"], m["note"]) for m in ms] == [(300, "look", "here")], f"the marker as it was ({ms})")
        c.expect(e.project()["undo"] == "Import cut back", f"one undo step ({e.project()['undo']!r})")

        print("== edl")
        epath = os.path.join(a.dir, "cut.edl")
        got = e.export_interchange(seq, epath, format="edl")
        text = open(epath, encoding="utf-8").read()
        events = [ln for ln in text.splitlines() if ln[:3].isdigit()]
        c.expect(text.startswith("TITLE: cut\nFCM: NON-DROP FRAME") and len(events) == 7, f"TITLE, FCM and seven event lines (V1: a cut, the D pair, a cut; A1: three) ({len(events)})\n{text}")
        d = next((ln for ln in events if " D " in ln), "")
        c.expect(" V     D    012 " in d and "01:00:49:18" in d, f"the dissolve: 12 frames from 6 before the cut ({d!r})")
        # The source file by its absolute path (/... on Linux, C:\... on Windows).
        source_file = any(ln.startswith("* SOURCE FILE: ") and os.path.isabs(ln[len("* SOURCE FILE: "):]) for ln in text.splitlines())
        c.expect("* FROM CLIP NAME: cam" in text and source_file and "* LOC: 01:00:12:12 RED     look" in text, "the clip's name and file in comments, the marker as a LOC")
        whats = [n["what"] for n in got["report"]["notes"]]
        c.expect(any("Levels" in w and "left out" in w for w in whats), f"the report says the level was left out ({whats})")

        print("== ale")
        apath = os.path.join(a.dir, "cut.ale")
        got = e.export_interchange(seq, apath)
        lines = open(apath, encoding="utf-8", newline="").read().split("\r\n")
        cols = lines[lines.index("Column") + 1].split("\t")
        rows = [dict(zip(cols, ln.split("\t"))) for ln in lines[lines.index("Data") + 1:] if ln]
        c.expect(got["format"] == "ale" and lines[:2] == ["Heading", "FIELD_DELIM\tTABS"] and "FPS\t23.976" in lines and cols[:6] == ["Name", "Tape", "Start", "End", "Duration", "Tracks"],
                 f"an ALE: its heading, the columns every reader knows ({lines[:6]}, {cols})")
        c.expect(len(rows) >= 1 and all(r["Tracks"].startswith("V") or r["Tracks"].startswith("A") for r in rows) and all(len(r["Start"]) == 11 and r["Source File"] for r in rows),
                 f"each clip the cut uses once, with its tracks, timecodes and file ({rows})")

        print("== edl brought in")
        back = e.import_interchange(epath, rate=(24000, 1001), name="from the list")
        p3 = pieces(back["sequence"])
        v = p3.get("V1") or []
        c.expect(len(v) == 3 and v[0][:3] == (0, 1194, 100) and v[1][:3] == (1194, 606, 394) and v[2][:3] == (1800, 600, 1900) and v[1][5] == 12,
                 f"the same picture: the cut 6 earlier, the dissolve from it ({v}; {back['report']})")
        whats = [n["what"] for n in back["report"]["notes"]]
        c.expect(any("starting at their cut" in w for w in whats), f"the report says so ({whats})")

        print("== fcp 7 xml")
        xpath = os.path.join(a.dir, "cut.xml")
        got = e.export_interchange(seq, xpath)
        xml = open(xpath, encoding="utf-8").read()
        c.expect(got["format"] == "xml" and "<xmeml version=\"4\">" in xml and xml.count("<clipitem ") == 6 and xml.count("<transitionitem>") == 1 and "<value>0.5</value>" in xml,
                 f"written: six clipitems, the dissolve, the level ({xml.count('<clipitem ')}, {xml.count('<transitionitem>')})")
        c.expect(xml.count("<link>") == 12 and "<pathurl>file://localhost/" in xml, "picture and sound linked, each file by its URL")
        back = e.import_interchange(xpath, name="from the xml")
        p4 = pieces(back["sequence"])
        c.expect(p4 == before, f"brought back: the same pieces, level and dissolve ({p4} against {before})")

        print("== fcpxml")
        fpath = os.path.join(a.dir, "cut.fcpxml")
        got = e.export_interchange(seq, fpath)
        fx = open(fpath, encoding="utf-8").read()
        c.expect(got["format"] == "fcpxml" and "<fcpxml version=\"1.9\">" in fx and fx.count("<asset-clip ") == 6 and fx.count("<transition ") == 1 and fx.count(" lane=\"-1\"") == 3,
                 f"written: six clips, V1 the spine with its dissolve, the sound connected below ({fx.count('<asset-clip ')}, {fx.count('<transition ')}, {fx.count(' lane=')})")
        whats = [n["what"] for n in got["report"]["notes"]]
        c.expect(any("Levels" in w and "left out" in w for w in whats), f"the report says the level was left out ({whats})")
        back = e.import_interchange(fpath, name="from the fcpxml")
        p5 = pieces(back["sequence"])
        plain = {k: [x[:4] + (None,) + x[5:] for x in v] for k, v in before.items()}
        c.expect(p5 == plain and back["placed"] == 6 and not back["missing"], f"brought back: the same pieces and dissolve, the level apart ({p5} against {plain})")

        print("== aaf")
        apath = os.path.join(a.dir, "cut.aaf")
        got = e.export_interchange(seq, apath)
        head = open(apath, "rb").read(8)
        whats = [n["what"] for n in got["report"]["notes"]]
        c.expect(got["format"] == "aaf" and got["files"] == [apath] and head == bytes.fromhex("d0cf11e0a1b11ae1"),
                 f"written: one compound file, the sound inside it ({got['files']}, {head.hex()})")
        c.expect(any(w.startswith("Sound carried inside the AAF, with 2-second handles") for w in whats) and any(w.startswith("Picture referred to") for w in whats),
                 f"the report says the sound is inside with 2-second handles, the picture referred to ({whats})")
        back = e.import_interchange(apath, name="from the aaf")
        p5 = pieces(back["sequence"])
        c.expect(p5 == before and back["placed"] == 6, f"brought back: the same pieces, level and dissolve ({p5} against {before})")
        ms = [m for m in e.markers(sequence=back["sequence"])["markers"] if m["kind"] == "sequence"]
        c.expect([(m["at"] // F, m["name"]) for m in ms] == [(300, "look")], f"the marker with it ({ms})")
        bpath = os.path.join(a.dir, "beside.aaf")
        got = e.export_interchange(seq, bpath, sound="beside", handles=1.0)
        wavs = [f for f in got["files"] if f.endswith(".wav")]
        folder = os.path.join(a.dir, "beside sound")
        c.expect(got["files"][0] == bpath and len(wavs) == 3 and all(os.path.dirname(w) == folder for w in wavs),
                 f"beside: the AAF and a WAV for each of A1's three pieces in \"beside sound\" ({got['files']})")
        sizes = []
        loud = []
        for w in wavs:
            b = open(w, "rb").read()
            data = b.find(b"data")
            n = int.from_bytes(b[data + 4:data + 8], "little") // 3
            sizes.append(n)
            samples = b[data + 8:data + 8 + 3 * min(n, 48000)]
            loud.append(any(samples[i:i + 3] != b"\0\0\0" for i in range(0, len(samples), 3)))
        durs = sorted(d for (_, d, *_r) in before["A1"])
        # Each piece's samples with up to a second either side: no less than the piece.
        ok = all(n >= round(d * 48000 * 1001 / 24000) - 2 for n, d in zip(sorted(sizes), durs))
        c.expect(ok and all(b"bext" in open(w, "rb").read(64) for w in wavs), f"Broadcast WAVs, each at least its piece long ({sizes} samples for {durs} frames)")
        c.expect(all(loud), f"with the camera file's sound in them ({loud})")
        back = e.import_interchange(bpath, name="from the wavs aaf")
        c.expect(pieces(back["sequence"]) == before, "brought back the same")
        lpath = os.path.join(a.dir, "linked.aaf")
        got = e.export_interchange(seq, lpath, sound="link")
        c.expect(got["files"] == [lpath] and os.path.getsize(lpath) < os.path.getsize(apath) / 2, f"not carried: the AAF alone, and small ({os.path.getsize(lpath)} against {os.path.getsize(apath)})")
        try:
            e.export_interchange(seq, os.path.join(a.dir, "bad.aaf"), sound="loud")
            c.expect(False, "an unknown sound refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("embed, beside or link" in str(ex), f"an unknown sound refused ({ex})")

        print("== missing")
        lost = os.path.join(a.dir, "lost.edl")
        with open(lost, "w", encoding="utf-8") as f:
            f.write("TITLE: lost\nFCM: NON-DROP FRAME\n\n001  NOWHERE  V     C        10:00:00:00 10:00:02:00 01:00:00:00 01:00:02:00\n* FROM CLIP NAME: not here\n* SOURCE FILE: /nowhere/not here.mov\n")
        back = e.import_interchange(lost, rate=(24000, 1001))
        ms = e.markers(sequence=back["sequence"])["markers"]
        c.expect(back["placed"] == 0 and back["missing"] and back["missing"][0]["path"] == "/nowhere/not here.mov", f"left out, in the missing list with its file ({back['missing']})")
        c.expect([(m["name"], m["colour"]) for m in ms] == [("Missing: not here", "red")], f"a red marker where it was ({[(m['name'], m['colour']) for m in ms]})")

        print("== the panel")
        from PySide6 import QtWidgets
        from editbrain_shell import actions as A
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.0)
        A.run(A.Context(sh, sh.focused_panel()), "window.interchange")
        settle(0.5)
        host = sh.widgets.get("interchange")
        p = host.instance if host is not None else None
        c.expect(p is not None and host.isVisible(), "Window ▸ Interchange opens it")
        if p is None:
            raise SystemExit
        c.expect(p.sequence.currentData() == seq and p.format.currentData() == "otio" and p.tracks.count() == 2,
                 f"on the record monitor's sequence, OTIO, both tracks ({p.sequence.currentText()}, {p.format.currentData()}, {p.tracks.count()})")
        c.expect(p.format.model().item(p.format.findData("aaf")).isEnabled() and not p.sound.isVisibleTo(p.root), "AAF can be chosen; its sound rows hidden for OTIO")
        p.format.setCurrentIndex(p.format.findData("aaf"))
        settle(0.1)
        c.expect(p.sound.isVisibleTo(p.root) and p.handles.isVisibleTo(p.root) and p.handles.value() == 2.0 and p.sound.currentData() == "embed",
                 f"AAF: how the sound goes (inside, to start) and 2-second handles asked ({p.sound.currentData()}, {p.handles.value()})")
        p.sound.setCurrentIndex(p.sound.findData("link"))
        settle(0.05)
        c.expect(not p.handles.isEnabled(), "handles grayed when the sound isn't carried")
        p.sound.setCurrentIndex(p.sound.findData("beside"))
        p.handles.setValue(0.5)
        # What the panel wrote last run is cleared, so Send doesn't ask to write over it.
        for old in ("panel.aaf", "panel.edl", "panel.otio", "panel.xml"):
            if os.path.exists(os.path.join(a.dir, old)):
                os.remove(os.path.join(a.dir, old))
        shutil.rmtree(os.path.join(a.dir, "panel sound"), ignore_errors=True)
        aout = os.path.join(a.dir, "panel.aaf")
        p.out_path.setText(aout)
        p.send_button.click()
        settle(0.5)
        c.expect(os.path.exists(aout) and "panel.aaf and 3 sound files" in p.result.text() and os.path.isdir(os.path.join(a.dir, "panel sound")),
                 f"Send wrote the AAF and its WAVs beside it ({p.result.text()!r})")
        p.format.setCurrentIndex(p.format.findData("edl"))
        settle(0.1)
        out = os.path.join(a.dir, "panel.edl")
        p.out_path.setText(out)
        p.send_button.click()
        settle(0.3)
        c.expect(os.path.exists(out) and "panel.edl" in p.result.text() and p.report.topLevelItemCount() >= 1 and p.folder_button.isVisibleTo(p.root),
                 f"Send wrote the list and shows the report ({p.result.text()!r}, {p.report.topLevelItemCount()} rows)")
        p.in_path.setText(path)
        settle(0.1)
        c.expect(not p.rate.isVisibleTo(p.root), "no frame rate asked for an OTIO")
        p.name.setText("from the panel")
        p.bring_button.click()
        settle(0.5)
        made = sh.monitor_states["record"].sequence
        c.expect("6 placed" in p.result.text() and p.open_button.isVisibleTo(p.root), f"Bring in made it and offers to open it ({p.result.text()!r})")
        c.expect(made and made != seq, f"and it's in the record monitor ({made})")
        p.in_path.setText(os.path.join(a.dir, "nothing.otio"))
        p.bring_button.click()
        settle(0.2)
        c.expect(p.result.text().startswith("Couldn't"), f"a file that isn't there: said in the panel ({p.result.text()!r})")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        if LAYOUT not in saved:
            e.set_preference(LAYOUT, remove=True)
        e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Interchange check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
