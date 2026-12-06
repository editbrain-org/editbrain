"""Characters (characters.py, kinds/people.py, kinds/found.py; docs/characters-spec.md):
footage found by character, scene and kind of shot, from the faces already found.

    .venv/bin/python python/characters_check.py --dir /tmp/characters

The check's camera file has no faces, so its faces are written as the worker would have
(made-up people, each face a size and a place).
(How a take is cut into shots, a size from the face's height, how many from the faces
held, a background face left out, a wobble joined to its neighbors, a camera move, is
the engine's: crates/engine/src/characters.rs and its unit tests.)
- Found by character, by scene, by shot (a size, a two-shot, no one), Reframes; a take
  whole, marked round its first match, every match kept.
- A voice: an unnamed speaker who talks while the character alone is in the shot named
  as they are; then Speaking and Off camera.
- Not a character leaves the shot; a shot corrected by hand stays corrected.
- The Characters panel (it was People): its search opens a results panel that lasts
  while it is open, never kept in a layout; a take loads marked; Next match; Keep as a
  bin makes a bin with marks and a marker at every match, one undo step.
- The command characters.search, for scripts and the Assistant.
"""

import argparse
import base64
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402

F = 705_600_000


def person(seed):
    import numpy as np
    v = np.random.default_rng(seed).normal(size=128)
    return v / np.linalg.norm(v)


def take(spec, fps=2.0, jpeg=""):
    """A worker's answer from [(t0, t1, [(person vector or number, x center, height)])]:
    x and height shares of the picture, or functions of the time."""
    import numpy as np
    rng = np.random.default_rng(7)
    faces, embs, ids = [], [], []
    n = int(max(t1 for _, t1, _ in spec) * fps)
    for i in range(n):
        t = i / fps
        for t0, t1, fs in spec:
            if t0 <= t < t1:
                for who, x, h in fs:
                    x, h = (x(t) if callable(x) else x), (h(t) if callable(h) else h)
                    if isinstance(who, int):
                        ids.append(who)
                        e = person(100 + who)
                    else:
                        e = who + rng.normal(scale=0.045, size=128)
                        e /= np.linalg.norm(e)
                    embs.append(e.astype("float16"))
                    faces.append([t, round(x - h * 0.35, 4), 0.3, round(h * 0.7, 4), round(h, 4), 0.95, len(faces)])
    d = {"version": 1, "fps": fps, "width": 640, "height": 360, "duration": n / fps, "frames": n, "faces": faces,
         "embeddings": base64.b64encode(np.stack(embs).tobytes()).decode() if embs else "", "crops": {"0": jpeg} if jpeg else {}, "seconds": 1.0, "read_s": 0.5, "find_s": 0.5}
    if ids:
        d["people"] = ids
    return d


def faces_path(e, media):
    """Where a file's faces are kept: its library's faces folder."""
    lib, _, mid = media.rpartition("#")
    return os.path.join(TS.library_folder(e, lib), "faces", f"{mid}.json")


def faces_of(e, media):
    """A file's faces as the engine keeps them, or None if they weren't found yet."""
    try:
        with open(faces_path(e, media), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return None


def main():  # noqa: C901
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.environ.setdefault("XDG_CACHE_HOME", os.path.join(a.dir, "cache"))
    from PySide6 import QtCore, QtGui, QtWidgets

    from editbrain_shell import characters as CH

    c = Check()

    e = Engine()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=15.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.01)
        return False

    img = QtGui.QImage(96, 96, QtGui.QImage.Format.Format_RGB32)
    img.fill(QtGui.QColor("#a07050"))
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG")
    jpeg = base64.b64encode(bytes(buf.data())).decode()
    jane_v, tom_v = person(1), person(2)

    from editbrain_shell import actions as A
    from editbrain_shell import faces as FC
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    dark(app)
    prefs_back = TS.preferences_kept(e, LAYOUT, "characters.search")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        media = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")["items"][0]["plays"]["media"]
        e.set_property(clip, "editbrain.name", "36A-2")
        other = e.add_clip("37B-1", media)
        # No one to 8 s; Jane alone in close-up to 14; Jane and Tom wide to 20; no one to 26.
        # The engine finds them: its worker a stand-in here (python/faces_stand_in.py), whose
        # answer is the one put in the library's faces folder.
        os.makedirs(os.path.dirname(faces_path(e, media)), exist_ok=True)
        with open(os.path.join(os.path.dirname(faces_path(e, media)), "stand-in-answer.json"), "w", encoding="utf-8") as f:
            json.dump(take([(0, 8, []), (8, 14, [(jane_v, .5, .45)]), (14, 20, [(jane_v, .3, .10), (tom_v, .7, .09)]), (20, 26, [])], jpeg=jpeg), f)
        e.find_faces(media=[media])
        found = e.wait_faces(timeout=30)
        d = faces_of(e, media)
        if d is None or not d.get("people"):
            raise RuntimeError(f"the engine didn't find the take's faces ({found.done} done, {e.faces_jobs()['failed']})")
        jane = d["people"][0]
        tom = next(p for p in d["people"] if p != jane)
        FC.rename(e, jane, "Jane")
        FC.rename(e, tom, "Tom")
        # Someone talks from 8 to 13 s and again from 21 to 22.5: an unnamed speaker.
        words = [{"text": f"w{k}", "start": t, "end": t + 0.45, "p": 0.9, "heard": t, "aligned": True, "speaker": 0}
                 for k, t in enumerate([8 + 0.5 * i for i in range(10)] + [21, 21.5, 22])]
        tpath = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(tpath), exist_ok=True)
        with open(tpath, "w", encoding="utf-8") as f:
            json.dump({"media": media, "model": "check", "language": "en", "words": words, "sentences": [[0, len(words) - 1]], "pauses": [], "speakers": [{"name": "Speaker 1"}]}, f)

        print("== found")
        got = CH.find(e, who=[jane], shots=["cu"])
        names = [t["name"] for t in got["takes"]]
        c.expect(names == ["36A-2", "37B-1"] and got["label"] == "Jane · Close-up", f"Jane in close-up: both takes of the file, by scene ({names}, {got['label']!r})")
        t = got["takes"][0]
        c.expect(t["clip"] == clip and (t["in"], t["out"]) == (8 * F, 14 * F) and [(m["t0"], m["t1"]) for m in t["matches"]] == [(8.0, 14.0)],
                 f"the whole take, marked round the match ({t['in'] / F}, {t['out'] / F})")
        c.expect([t["name"] for t in CH.find(e, who=[jane], shots=["cu"], scenes=["37"])["takes"]] == ["37B-1"] and not CH.find(e, who=[jane], scenes=["12"])["takes"],
                 "a scene narrows it; a scene with no takes finds nothing")
        two = CH.find(e, who=[jane], shots=["two"], scenes=["36"])["takes"]
        c.expect(len(two) == 1 and [(m["t0"], m["t1"], m["size"]) for m in two[0]["matches"]] == [(14.0, 20.0, "wide")] and set(two[0]["matches"][0]["people"]) == {jane, tom},
                 "a two-shot with Jane: she and one other")
        c.expect(len(CH.find(e, who=[jane, tom], scenes=["36"])["takes"][0]["matches"]) == 1 and len(CH.find(e, who=[jane, tom], mode="any", scenes=["36"])["takes"][0]["matches"]) == 2,
                 "Jane and Tom together: the two-shot; any of them: the close-up too")
        c.expect(not CH.find(e, shots=["cu", "two"], scenes=["36"])["takes"] and len(CH.find(e, shots=["wide", "two"], scenes=["36"])["takes"]) == 1,
                 "a size and Two-shot together: a two-shot of that size")
        none = CH.find(e, shots=["none"], scenes=["36"])["takes"]
        c.expect(len(none) == 1 and [(m["t0"], m["t1"]) for m in none[0]["matches"]] == [(0.0, 8.0), (20.0, 26.0)] and (none[0]["in"], none[0]["out"]) == (0, 8 * F),
                 f"no one in shot, a search of its own: the take once, both stretches, marked round the first ({[(m['t0'], m['t1']) for m in none[0]['matches']] if none else None})")
        c.expect(not CH.find(e, shots=["cu"], scenes=["36"])["takes"][0]["matches"][0]["people"] == [] and all(m["size"] for t in CH.find(e, shots=["cu", "wide"])["takes"] for m in t["matches"]),
                 "a shot-size search never brings back a stretch with no one in it")
        ref = CH.find(e, reframes=True, scenes=["36"])
        c.expect(len(ref["takes"]) == 1 and ref["takes"][0]["reframes"] and not CH.find(e, reframes=True, scenes=["12"])["takes"], "Reframes: the take whose shot changes part way")
        c.expect(e.characters(scenes=True)["scenes"] == ["36", "37"] and e.in_view(media, 9, 12)["shot"] == {"people": [jane], "size": "cu", "count": "single"}, "the project's scenes; who and what shot at a moment of a take")

        print("== a voice")
        c.expect(CH.voice_takes(e, jane) == [(media, 0)] and CH.voice_takes(e, tom) == [], "the unnamed speaker talks mostly while Jane alone is in the shot: hers to name")
        c.expect(not CH.find(e, who=[jane], camera="speaking")["takes"], "before her voice is named, nothing is known to be her speaking")
        c.expect(CH.name_voice(e, jane) == 1 and TS.speakers(e.transcript(media)) == ["Jane"], "Name their voice: the speaker named Jane in that take")
        sp = CH.find(e, who=[jane], camera="speaking", scenes=["36"])["takes"]
        off = CH.find(e, who=[jane], camera="off", scenes=["36"])["takes"]
        c.expect(len(sp) == 1 and [(m["t0"], m["t1"]) for m in sp[0]["matches"]] == [(8.0, 14.0)] and len(off) == 1 and [(m["t0"], m["t1"]) for m in off[0]["matches"]] == [(20.0, 26.0)],
                 "Speaking: seen while her voice talks; Off camera: her voice while she isn't seen")

        print("== not a character, and a shot corrected")
        CH.change(e, tom, hidden=True)
        c.expect(not CH.find(e, shots=["two"])["takes"] and [p["id"] for p in CH.characters(e)] == [jane] and len(CH.characters(e, everyone=True)) == 2,
                 "Tom marked Not a character: off the list, and the two-shot is a single")
        CH.change(e, tom, hidden=False)
        c.expect(len(CH.find(e, shots=["two"], scenes=["36"])["takes"]) == 1, "taken back, the two-shot is one again")
        CH.fix(e, media, 8.0, 14.0, "mcu")
        c.expect(not CH.find(e, who=[jane], shots=["cu"])["takes"] and len(CH.find(e, who=[jane], shots=["mcu"])["takes"]) == 2, "It is a medium close-up: found as one from then on")
        CH.fix(e, media, 8.0, 14.0, "cu")
        CH.change(e, jane, actor="Ann Actor")
        c.expect(next(p for p in CH.characters(e) if p["id"] == jane).get("actor") == "Ann Actor" and CH.find(e, who=["jane"])["label"] == "Jane", "an actor kept with the character; found by name whatever its capitals")

        print("== the Characters panel")
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        ctx = A.Context(sh, sh.focused_panel())
        A.run(ctx, "window.people")
        settle(0.5)
        h = sh.widgets.get("people")
        pp = h.instance if h is not None else None
        group = h.parentWidget().parentWidget() if h is not None else None
        tab = next((group.tabText(i) for i in range(group.count()) if group.widget(i) is h), None) if hasattr(group, "tabText") else None
        c.expect(pp is not None and pp.list.count() == 2 and (tab is None or tab == "Characters"), f"Window ▸ Characters: each character listed ({pp.list.count() if pp else None}, tab {tab!r})")
        c.expect(L.lasting({"windows": [{"page": 0, "pages": [{"root": {"tabs": [{"id": "people", "kind": "people", "title": "People", "args": {}}], "current": 0}}]}]})
                 ["windows"][0]["pages"][0]["root"]["tabs"][0]["title"] == "Characters", "a layout kept from before shows the People tab as Characters")
        # The cast kept to who matters: several marked at once, or only the chosen kept.
        n1 = pp.only_chosen(who=["Jane"])
        c.expect(n1 == 1 and [p["id"] for p in CH.characters(e)] == [jane], f"Keep only the chosen as characters: Tom marked not a character ({n1})")
        n2 = pp.not_characters(who=["Tom"])
        c.expect(n2 == 1 and len(CH.characters(e)) == 2, f"Mark the chosen not characters on one already marked: a character again ({n2})")
        most = max(len(p.get("media") or []) for p in CH.characters(e))
        c.expect(pp.fewer_takes(takes=1) == 0 and len(CH.characters(e)) == 2, "fewer than 1 take: no one marked")
        n3 = pp.fewer_takes(takes=most + 1)
        c.expect(n3 == 2 and not CH.characters(e), f"fewer than one more than the most seen is in: everyone marked ({n3}, most {most})")
        CH.set_hidden(e, [jane, tom], False)
        pp.fill()
        # The Delete key: the chosen marked not a character, and only ever that.
        key = sh.binding("people", "delete")
        c.expect(isinstance(key, dict) and key.get("action") == "characters.not_characters" and key.get("args") == {"hide": True}, f"Delete in the list marks the chosen not a character ({key})")
        was_chosen, was_row = pp.chosen(), pp.list.currentRow()
        for k in range(pp.list.count()):
            pp.list.item(k).setSelected(pp.list.item(k).data(QtCore.Qt.ItemDataRole.UserRole) == tom)
        pp.not_characters(hide=True)
        c.expect([p["id"] for p in CH.characters(e)] == [jane], "Tom marked not a character")
        pp.not_characters(who=["Tom"], hide=True)
        c.expect([p["id"] for p in CH.characters(e)] == [jane], "and again leaves him marked: Delete never brings one back")
        CH.set_hidden(e, [tom], False)
        pp.fill()
        # Who is a character: the project's rule. A grip seen 40 times in two takes and a
        # stand-in seen 9 times in twelve are occasional faces beside a lead seen 1,000
        # times in twelve; an extra someone named is a character whatever the rule says.
        kept_people = FC.people(e)
        data = json.loads(json.dumps(kept_people))
        # Takes of a library id no library has: a key whose library is a folder's name is
        # looked for as that folder, relative to wherever the engine runs.
        takes = [f"{'0' * 32}#{k}" for k in range(12)]
        nxt = data["next"]
        data["people"] += [{"id": nxt, "name": f"Person {nxt}", "n": 1000, "face": None, "media": takes},
                           {"id": nxt + 1, "name": f"Person {nxt + 1}", "n": 40, "face": None, "media": takes[:2]},
                           {"id": nxt + 2, "name": f"Person {nxt + 2}", "n": 9, "face": None, "media": takes},
                           {"id": nxt + 3, "name": "The Extra", "n": 9, "face": None, "media": takes[:1]}]
        data["next"] = nxt + 4
        e.set_view(FC.PEOPLE_TARGET, FC.PEOPLE_KEY, data)
        got = e.characters(everyone=True)
        standing = {p["id"]: p["standing"] for p in got["characters"]}
        rule = got["rule"]
        c.expect((rule["share"], rule["takes"], rule["most"], rule["least_seen"], rule["least_takes"]) == (5, 5, 1000, 50, 5) and got["occasional"] == 2
                 and (standing[nxt], standing[nxt + 1], standing[nxt + 2], standing[nxt + 3]) == ("character", "occasional", "occasional", "character")
                 and nxt + 1 not in [p["id"] for p in CH.characters(e)],
                 f"the rule (5% of the most seen, 5 takes): seen too seldom or in too few takes is an occasional face; one named is a character ({rule}, {got['occasional']} occasional)")
        words = CH.rule_words(rule)
        early = CH.rule_words(dict(rule, read=3, least_takes=1))
        c.expect(rule["counted_from"] == 10 and "the takes aren't counted yet, with 3 read for faces and 10 needed" in early, f"and when too few takes are read to count them ({early})")
        c.expect("at least 5% as often as the most seen person and in at least 5 takes" in words and "at least 50 times (the most seen is seen 1,000 times)" in words,
                 f"the rule said in words with what it comes to now ({words})")
        dry = e.set_character_rule(share=0.5, dry_run=True)
        c.expect(dry["characters"] == dry["were"] + 1 and e.characters()["rule"]["share"] == 5, f"asked what another share would keep: one more, nothing kept ({dry['were']} then {dry['characters']})")
        pp.fill()
        c.expect("2 occasional faces" in pp.summary.text() and "at least 50 times" in pp.summary.toolTip(), f"the panel counts the occasional faces, its tip saying the rule ({pp.summary.text()})")
        r = pp.rule(takes=2)
        c.expect(r["takes"] == 2 and e.characters()["rule"]["takes"] == 2 and nxt + 1 not in [p["id"] for p in CH.characters(e)] and FC.people(e)["rule"] == {"share": 5.0, "takes": 2},
                 f"the rule set from the panel's action, kept with the project's people: 40 sightings is still under 50 ({r})")
        pp.rule(share=4, takes=5)
        c.expect(nxt + 1 not in [p["id"] for p in CH.characters(e)], "seen often enough at 4%, in too few takes: still an occasional face")
        CH.set_hidden(e, [nxt + 1], False)
        c.expect(nxt + 1 in [p["id"] for p in CH.characters(e)] and FC.people(e)["people"][-3]["hidden"] is False, "an occasional face marked a character by hand is one, whatever the rule says")
        from editbrain_shell import settings as ST
        row = next(x for x in ST.settings() if x.title == "A character is seen at least")
        c.expect(row.area == "Project" and row.get(ctx) == 4 and "occasional face" in row.help and "someone you name is a character" in row.help and "character" in row.summary(ctx),
                 f"Settings ▸ Project has the rule, saying how it works and what it comes to ({row.summary(ctx)})")
        row.put(ctx, 5)
        c.expect(e.characters()["rule"]["share"] == 5, "and sets it")
        e.set_view(FC.PEOPLE_TARGET, FC.PEOPLE_KEY, kept_people)
        pp.fill()
        pp.list.clearSelection()
        pp.list.setCurrentRow(was_row)
        for k in range(pp.list.count()):  # the list as it was chosen before
            pp.list.item(k).setSelected(pp.list.item(k).data(QtCore.Qt.ItemDataRole.UserRole) in was_chosen)
        row = pp.list.itemWidget(pp.list.item(0))
        fields = [w.text() for w in row.findChildren(QtWidgets.QLineEdit)]
        c.expect(fields == ["Jane", "Ann Actor"], f"a name and an actor to type ({fields})")
        pp.list.item(0).setSelected(True)
        pp.scene.setText("36")
        pp.size_seg.set_value(["cu"])
        pp.more_seg.set_value([])
        pp.set_shots()
        c.expect(pp.asking.text() == "Find: Jane · Close-up · sc 36", f"the form says what it will find ({pp.asking.text()!r})")
        pp.find()
        ok = until(lambda: not pp.busy and any(hh.panel["kind"] == "found" for hh in sh.widgets.values()))
        fid, fh = next(((i, hh) for i, hh in sh.widgets.items() if hh.panel["kind"] == "found"), (None, None))
        fp = fh.instance if fh is not None else None
        c.expect(ok and fp is not None and fp.list.topLevelItemCount() == 1 and fh.panel["title"] == "Jane · Close-up · sc 36",
                 f"Find: the takes open as a panel of their own, named for the search ({fh.panel['title'] if fh else None!r})")
        if fp is None:
            raise RuntimeError("no results panel")
        fp.set_view("list")
        it = fp.list.topLevelItem(0)
        c.expect([it.text(k) for k in range(5)] == ["36A-2", "Close-up", "Jane", "0:08", "6 s"], f"a row: the take, its shot, who, where and how long ({[it.text(k) for k in range(6)]})")
        e.set_marks(clip, clear_in=True, clear_out=True)
        fp.list.setCurrentItem(it)
        c.expect(fp.load() and until(lambda: any(m.monitor == 2 and m.clip == clip for m in e.status().monitors), 5) and e.marks(clip) == (8 * F, 14 * F),
                 f"loaded: in the source monitor, marked round the match ({e.marks(clip)})")
        fp.set_view("frames")
        until(lambda: len(fp.have) == 1, 10)
        c.expect(fp.frames.count() == 1 and not fp.frames.item(0).icon().isNull(), "as frames: each take's picture at its match")
        fp.set_view("list")
        sh.save(force=True)
        kept = json.dumps(e.preferences(LAYOUT).get(LAYOUT))
        c.expect('"found"' not in kept and '"people"' in kept, "the layout kept never holds a results panel")
        sh.close_in_place([fid])
        settle(0.3)
        c.expect(fid not in sh.widgets and not CH.FOUND and not [o for o in e.objects(kinds=["editbrain.bin"]) if "Jane" in (o["props"].get("editbrain.name") or "")],
                 "closed, it is gone: nothing of it left in the project")

        print("== in bins and in the cut")
        rows = [{"id": clip, "kind": "editbrain.clip", "props": e.objects(ids=[clip])[0]["props"]}]
        sub_props = {"editbrain.name": "36A-2 sub", "editbrain.subclip_of": clip, "editbrain.range": [15 * F, 3 * F]}
        sub = {"id": e.add_object("editbrain.clip", sub_props), "kind": "editbrain.clip", "props": sub_props}
        CH.bin_rows(e, rows + [sub])
        c.expect((rows[0]["characters"], rows[0]["shots"]) == ("Jane, Tom", "CU, Wide, 2-shot") and (sub["characters"], sub["shots"]) == ("Jane, Tom", "Wide, 2-shot"),
                 f"a bin's Characters and Shots columns: who is in the take and its kinds of shot; a subclip's from its own part ({rows[0]['characters']!r}, {rows[0]['shots']!r}; {sub['shots']!r})")
        BN = sys.modules[type(next(hh.instance for hh in sh.widgets.values() if hh.panel["kind"] == "bins" and hh.instance is not None)).__module__]
        c.expect({"characters", "shots"} <= set(BN.BY_KEY), "both are columns a bin can show")
        seq2 = e.add_sequence("who", (24000, 1001))
        e.add_track(seq2, "video", "V1")
        e.add_track(seq2, "audio", "A1")
        fr = F * 1001 // 24000  # edits land on whole frames
        e.edit_source("overwrite", seq2, clip, ["V1", "A1"], 240 * fr, 192 * fr, 0)  # the take's 10 to 18 s: Jane alone 4 s, then Jane and Tom 4 s
        now = CH.on_screen(e, seq2, 1 * F)
        later = CH.on_screen(e, seq2, 6 * F)
        c.expect(now is not None and now["people"] == ["Jane"] and now["size"] == "cu" and later is not None and set(later["people"]) == {"Jane", "Tom"} and later["count"] == "two",
                 f"who is on screen at the playhead, and the shot ({now}, {later})")
        tm = {r["name"]: (r["seen"], r["speaks"]) for r in CH.screen_time(e, seq2)}
        c.expect(abs(tm.get("Jane", (0, 0))[0] - 8.0) < 0.05 and abs(tm.get("Tom", (0, 0))[0] - 4.0) < 0.05 and 2.5 <= tm["Jane"][1] <= 3.0 and tm["Tom"][1] == 0,
                 f"screen time: Jane the 8 s, Tom his 4; Jane speaks while her voice talks ({tm})")
        e.set_monitor("record")
        e.play_sequence(seq2)
        e.pause()
        until(lambda: sh.monitor_states["record"].sequence == seq2, 5)
        got = pp.screen_time()
        c.expect([r["name"] for r in got] == ["Jane", "Tom"] and "Jane: on screen 0:08, speaks 0:02" in pp.times.text() and "At the playhead: Jane" in pp.now.text(),
                 f"In the sequence, in the panel: at the playhead, and each one's time ({pp.now.text()!r}; {pp.times.text()!r})")

        print("== names from the script")
        from editbrain_shell import pages as PG
        PG.bring_in(e, text="INT. KITCHEN - DAY\n\nJANE\nI told you.\n\nMARGARET (O.S.)\nDid you.\n\nJANE\nYes.\n\nTOM\nWell.\n\nMARGARET\nGo on.\n")
        c.expect(CH.script_names(e) == ["Jane", "Margaret", "Tom"], f"the script's characters, those who speak most first ({CH.script_names(e)})")
        pp.fill()
        c.expect(pp.from_script == ["Margaret"], f"offered as names: those not yet given to a face ({pp.from_script})")

        print("== matches, and Keep as a bin")
        r = A.ACTIONS["characters.search"].fn(ctx, shots=["none"], scenes=["36"])
        fid = r["panel"]
        fp = sh.widgets[fid].instance
        c.expect(r["label"] == "No one · sc 36" and len(r["takes"]) == 1 and fp.list.topLevelItem(0).text(5) == "2 matches  reframes", f"characters.search: the same, as a command ({r['label']!r}, {fp.list.topLevelItem(0).text(5)!r})")
        fp.list.setCurrentItem(fp.list.topLevelItem(0))
        c.expect(fp.next_match() and e.marks(clip) == (20 * F, 26 * F) and fp.list.topLevelItem(0).text(3) == "0:20", f"Next match: its marks round the second ({e.marks(clip)})")
        c.expect(fp.next_match() and e.marks(clip) == (0, 8 * F), "and after the last, the first again")
        before = len(e.markers(clip=clip)["markers"])
        bin_ = fp.keep()
        settle(0.5)
        b = next((o for o in e.objects(kinds=["editbrain.bin"]) if o["id"] == bin_), None)
        ms = sorted(e.markers(clip=clip)["markers"], key=lambda m: m["at"])
        c.expect(b is not None and b["props"].get("editbrain.name") == "No one · sc 36" and b["props"].get("editbrain.contents") == [clip],
                 f"Keep as a bin: an ordinary bin of the whole takes ({b and b['props'].get('editbrain.name')!r})")
        c.expect(e.marks(clip) == (0, 8 * F) and len(ms) - before == 2 and [m["at"] for m in ms[-2:]] == [0, 20 * F] and "No one" in ms[-1]["name"],
                 f"marked round the first match, a marker at every match, the first too ({[(m['at'] / F, m['name']) for m in ms]})")
        c.expect(fid not in sh.widgets and f"bin-{bin_}" in sh.widgets, "the results panel closes and the bin opens")
        e.undo()
        c.expect(not [o for o in e.objects(kinds=["editbrain.bin"]) if o["id"] == bin_] and len(e.markers(clip=clip)["markers"]) == before, "one undo step: the bin and its markers gone")
        try:
            A.ACTIONS["characters.search"].fn(ctx, who=["Nobody"])
            why = ""
        except Exception as ex:  # noqa: BLE001
            why = str(ex)
        c.expect("no character called Nobody" in why and "Jane" in why, f"a name it doesn't know is refused, saying who there is ({why!r})")
        h.grab().save(os.path.join(a.dir, "characters.png"))
    finally:
        if sh is not None:
            sh.quit()
            settle(0.2)
        prefs_back.put_back()
        e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Characters check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
