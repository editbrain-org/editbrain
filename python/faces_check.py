"""Faces in the shell (faces.py, kinds/people.py): the engine finds them, the shell asks
it and shows what it reports: who is in each take, people named once, readings on camera
or off.

    .venv/bin/python python/faces_check.py --dir /tmp/faces

The check's camera file has no faces, so the engine's worker is a stand-in
(python/faces_stand_in.py, named to the engine by scripts/all_checks.sh) that gives the
answer the check put in the library's faces folder: faces of made-up people (each 128
numbers near their own, as SFace's are), seen while the line is said and not after. The
real worker is timed on real footage apart (docs/faces.md). What the engine does with no
shell (found at ingest by the preference, found while the project was closed, kept
across a restart, stopped) is in engine_alone_check.py.
- Find faces on a file (the Media tab's command): the engine reads it in the background,
  keeps it in its library's faces folder and gives each face a person; the shell's
  count follows the engine's.
- People across files: a new face near a person's is theirs, one far is a new person;
  one person found twice (as the light changed) is made one.
- Renamed once, named everywhere; Same person as merges two (both by the engine).
- Who is in view between two moments; on camera (a face most of the time), off camera
  (none), not read yet.
- The People panel: each person with a face to name, those seen rarely left off.
- Performances: On camera shows the reading said while a face is seen, Off camera the
  one said after; each says who.
- Find faces at ingest: a file whose ingest is done is read, if the setting is on.
- Sound-only files left out; Find faces in all not done.
- Several files read at once (Settings: Faces: files at once), none started while
  playing, the Media tab's line and Faces column saying so.
"""

import argparse
import base64
import json
import os
import sys
import time
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, SOURCE, cut  # noqa: E402

LINE = "I told you I'd be back before dark"
SAID = ("scene thirty six take two action " + LINE + " sorry from the top I told you I'd be back before it got dark cut").split()
BASE = 6.0  # the words' start in the file, seconds


def person(seed):
    import numpy as np
    v = np.random.default_rng(seed).normal(size=128)
    return v / np.linalg.norm(v)


def faces_json(times_people, jpeg):
    """A worker's answer: a face for each (t, person vector), small noise on each."""
    import numpy as np
    rng = np.random.default_rng(7)
    faces, embs = [], []
    for k, (t, v) in enumerate(times_people):
        e = v + rng.normal(scale=0.045, size=128)
        e /= np.linalg.norm(e)
        embs.append(e.astype("float16"))
        faces.append([t, 0.4, 0.2, 0.2, 0.35, 0.95, k])
    arr = np.stack(embs)
    return {"version": 1, "fps": 2.0, "width": 640, "height": 360, "duration": 60.0, "frames": 120, "faces": faces,
            "embeddings": base64.b64encode(arr.tobytes()).decode(), "crops": {"0": jpeg}, "seconds": 1.0, "read_s": 0.5, "find_s": 0.5}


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    import numpy as np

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

    # A face's picture, and the people: Jane, Tom, and Ann (found twice: two looks of one face).
    img = QtGui.QImage(96, 96, QtGui.QImage.Format.Format_RGB32)
    img.fill(QtGui.QColor("#a07050"))
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG")
    jpeg = base64.b64encode(bytes(buf.data())).decode()
    jane, tom, ann = person(1), person(2), person(3)
    ann2 = ann + person(4) * 0.5
    ann2 /= np.linalg.norm(ann2)  # Ann in another light: her face, a little changed

    from editbrain_shell import faces as FC
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    dark(app)

    saved = e.preferences(LAYOUT).get(LAYOUT)
    on0 = e.preferences(FC.ON_INGEST).get(FC.ON_INGEST)
    sh = None
    try:
        e.cancel_faces()
        seq, clip = cut(e, a.dir)
        media = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")["items"][0]["plays"]["media"]
        lib = media.rpartition("#")[0]
        tpath = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(tpath), exist_ok=True)
        with open(tpath, "w", encoding="utf-8") as f:
            json.dump({"media": media, "model": "check", "language": "en",
                       "words": [{"text": w, "start": BASE + k / 3, "end": BASE + (k + 1) / 3 - 0.02, "p": 0.9, "heard": BASE + k / 3, "aligned": True, "speaker": 0}
                                 for k, w in enumerate(SAID)], "speakers": [{"name": "Speaker 1"}], "sentences": [[0, len(SAID) - 1]], "pauses": []}, f)
        e.index_words([media])
        e.set_property(clip, "editbrain.name", "36A-2")
        for n in ("36A-1", "36B-2"):
            e.add_clip(n, media)
        where = os.path.dirname(faces_path(e, media))
        os.makedirs(where, exist_ok=True)
        answer = os.path.join(where, "stand-in-answer.json")

        def say(times_people):
            with open(answer, "w", encoding="utf-8") as f:
                json.dump(faces_json(times_people, jpeg), f)

        def ingested(paths, **how):
            """Ingest into the check's library and wait: the media keys, as the library lists them."""
            before = {m.key for m in e.list_media(lib)}
            jobs = {(x["library"], x["job"]) for x in e.ingest(lib, paths, transcribe=False, **how)}
            t0 = time.time()
            while time.time() - t0 < 300:
                mine = [x for x in e.status().ingest if (x.library, x.job) in jobs]
                if len(mine) == len(jobs) and all(x.state in ("done", "rejected", "failed") for x in mine):
                    break
                time.sleep(0.2)
            new = [m.key for m in e.list_media(lib) if m.key not in before]
            if len(new) != len(paths):
                raise RuntimeError(f"{paths} weren't ingested ({[(x.state, x.note) for x in mine]})")
            return new

        def another(n):
            """Another camera file for the library: the same picture, not the same file."""
            path = os.path.join(a.dir, f"cam{n}.mov")
            shutil.copy(SOURCE, path)
            with open(path, "ab") as f:
                f.write(b"\0" * n)
            return path

        # Jane and Tom seen while the line is said (8 to 10.7 s), nobody after (12 to 15.3 s).
        line_at = [(round(8.0 + k * 0.5, 2), jane if k % 2 == 0 else tom) for k in range(6)]
        say(line_at)
        key = next(m.key for m in e.list_media(lib))  # as the library names it, which is how the engine names it to the people

        print("== found on a file")
        c.expect(FC.ready()[0], "the worker (a stand-in here) is ready")
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        said = []
        real_say = sh.say
        sh.say = lambda text, *a_, **k_: (said.append(text), real_say(text, *a_, **k_))[1]
        ctx = A.Context(sh, None)
        j = FC.jobs(sh)

        def settled(n):
            """The engine has nothing left to find or to give a person, `n` files read in
            the batch, and the shell has caught up with it."""
            f = e.status().faces
            return (not (f.queued or f.running or f.listing or f.waiting) and not e.faces_jobs()["naming"] and f.done == n
                    and j.finished == n and not j.busy())
        got = A.ACTIONS["media.find_faces"].fn(ctx, keys=[media])
        ok = until(lambda: settled(1))
        d = faces_of(e, media)
        c.expect(got["queued"] == 1 and ok and d is not None and len(d["faces"]) == 6 and faces_path(e, media).endswith(os.path.join("faces", f"{media.rpartition('#')[2]}.json")),
                 f"Find faces: the engine reads it in the background, kept in the library's faces folder; the shell counts it done ({faces_path(e, media)}, {j.finished})")
        ps = FC.people(e)["people"]
        c.expect(len(ps) == 2 and sorted(p["n"] for p in ps) == [3, 3] and set(d["people"]) == {p["id"] for p in ps},
                 f"each face given a person: two people, three faces each ({[(p['name'], p['n']) for p in ps]})")
        c.expect(until(lambda: any(t.startswith("Faces found in 1 file") for t in said), 5), f"the status bar says when it is done ({said[-2:]})")
        stamp = os.stat(faces_path(e, media)).st_mtime_ns
        A.ACTIONS["media.find_faces"].fn(ctx, keys=[media])
        until(lambda: settled(1), 10)
        settle(0.3)
        c.expect(os.stat(faces_path(e, media)).st_mtime_ns == stamp and sorted(p["n"] for p in FC.people(e)["people"]) == [3, 3],
                 "read already: not read again, nobody counted twice (unless asked again)")
        try:
            A.ACTIONS["media.find_faces"].fn(ctx, keys=[])
            c.expect(False, "with no file chosen it is refused")
        except RuntimeError as ex:
            c.expect("choose" in str(ex), f"with no file chosen it is refused ({ex})")

        print("== people across files")
        f2, f3 = ingested([another(2), another(3)], faces=False)
        for k, tp in ((f2, [(1.0, jane), (1.5, jane), (2.0, ann), (2.5, ann), (3.0, ann)]),
                      (f3, [(1.0, ann2), (1.5, ann2), (2.0, ann2), (4.0, tom)])):
            say(tp)
            e.find_faces(media=[k])
            e.wait_faces(timeout=30)
        ps = FC.people(e)["people"]
        by_n = sorted(p["n"] for p in ps)
        c.expect(len(ps) == 3 and by_n == [4, 5, 6], f"Jane's faces hers, Ann new, Ann in another light hers too: three people ({by_n})")
        ann_p = next(p for p in ps if p["n"] == 6)
        c.expect(set(ann_p.get("media", [])) == {f2, f3} and set(faces_of(e, f3)["people"]) <= {ann_p["id"], next(p for p in ps if p["n"] == 4)["id"]},
                 f"the files each person is seen in kept, their faces given the person kept ({ann_p.get('media')})")

        data = FC.people(e)
        tom_p = next(p for p in data["people"] if p["n"] == 4)
        data["people"].append(dict(tom_p, id=data["next"], name=f"Person {data['next']}", n=2, media=[]))  # Tom found twice
        data["next"] += 1
        e.set_view(FC.PEOPLE_TARGET, FC.PEOPLE_KEY, data)
        e.find_faces(media=[f3], again=True)
        e.wait_faces(timeout=30)
        c.expect(len(FC.people(e)["people"]) == 3, f"a person found twice (alike averages) made one as the next file is read ({len(FC.people(e)['people'])})")

        print("== named")
        jane_id = next(x for x in faces_of(e, media)["people"])
        FC.rename(e, jane_id, "Jane")
        c.expect(FC.names(e)[jane_id] == "Jane", "renamed once, named everywhere")

        print("== in view")
        on_camera = lambda m, a, b: e.in_view(m, a, b)["on_camera"]  # noqa: E731
        c.expect(on_camera(media, 8.0, 10.6) is True and on_camera(media, 12.0, 15.3) is False and on_camera(f"{lib}#999999", 0, 5) is None,
                 "on camera while the line is said, off after, not read for a file not read")
        v = e.in_view(media, 8.0, 10.6)
        c.expect(set(v["people"]) == {p["id"] for p in FC.people(e)["people"] if p["id"] in faces_of(e, media)["people"]}, f"who is in view ({v})")

        print("== the People panel")
        A.run(A.Context(sh, sh.focused_panel()), "window.people")
        settle(0.5)
        h = sh.widgets.get("people")
        pp = h.instance if h is not None else None
        c.expect(pp is not None and h.isVisible() and pp.list.count() == 3, f"each person listed ({pp.list.count() if pp else None})")
        if pp is not None:
            pictured = lambda: [w for w in pp.list.itemWidget(pp.list.item(0)).findChildren(QtWidgets.QLabel) if w.pixmap() is not None and not w.pixmap().isNull()]  # noqa: E731
            until(pictured, 10)  # the engine is asked for each picture on a thread
            row = pp.list.itemWidget(pp.list.item(0))
            pics = pictured()
            names = [w.text() for w in row.findChildren(QtWidgets.QLineEdit)]
            c.expect(pics and names, f"with a face and a name to type ({names})")
            two = [pp.list.item(k).data(QtCore.Qt.ItemDataRole.UserRole) for k in range(2)]
            seen = {p["id"]: p for p in FC.people(e)["people"]}
            pp.merge(two[0], two[1])
            now = {p["id"]: p for p in FC.people(e)["people"]}
            c.expect(len(now) == 2 and pp.list.count() == 2 and now[two[0]]["n"] == seen[two[0]]["n"] + seen[two[1]]["n"], "Same person as: two made one, by the engine")
            theirs = lambda: [x for m in seen[two[1]].get("media") or [] for x in (faces_of(e, m) or {}).get("people") or []]  # noqa: E731
            c.expect(until(lambda: two[1] not in theirs(), 10), "and in the files the one gone was seen in, their faces are the other's")
            pp.merge(two[0], 987654)
            c.expect(len(FC.people(e)["people"]) == 2 and any("no person 987654" in t for t in said), f"one who is not there: refused, the engine's reason said ({said[-1:]})")
            c.expect(h.minimumSizeHint().width() <= 400, f"it narrows to {h.minimumSizeHint().width()} px")
            h.grab().save(os.path.join(a.dir, "people.png"))

        print("== on camera in Performances")
        from editbrain_shell import words as W
        rows = W.of_sequence(e, e.timeline(seq))[1]
        line_rows = [r for r in rows if 6 <= r["index"] <= 13]
        e.set_marks(seq, line_rows[0]["start"] - 4_000_000, line_rows[-1]["end"] + 4_000_000)
        A.run(A.Context(sh, sh.focused_panel()), "performances.find_marked")
        hp = sh.widgets.get("performances")
        perf = hp.instance if hp is not None else None
        until(lambda: perf is not None and not perf.busy)
        settle(0.2)
        if perf is not None:
            def kept(change, value):
                """The readings listed once the engine has answered for the filter changed."""
                change(value)
                until(lambda: not perf.busy)
                settle(0.1)
                return [rd for _, rd in perf.rows()]
            # Who speaks is not named yet: a reading with Jane in the shot is not known,
            # and says so; one with no one in the shot is off camera whoever speaks.
            on = kept(perf.set_camera, "on")
            said_on = perf.count.text()
            off = kept(perf.set_camera, "off")
            both = kept(perf.set_camera, "both")
            texts = [perf.list.topLevelItem(k).text(1) for k in range(perf.list.topLevelItemCount())]
            c.expect(not on and off and all(r["status"] == "close" for r in off) and any(r["camera"] is None and r["camera_why"] == "speaker" for r in both)
                     and any(t.startswith("on or off camera not known (not lined up with the script, and Speaker 1 is not named)") for t in texts) and "2 not shown: who speaks them isn't known (add the takes to their scene on the Page" in said_on,
                     f"the speaker not named: a reading with a character in the shot is not known and says why, neither filter showing it ({len(on)}, {len(off)}; {said_on[-90:]})")
            # Their voice named as the character is: on camera is the speaker's own face.
            e.rename_speaker(media, 0, "Jane")
            on = kept(perf.set_camera, "on")
            off = kept(perf.set_camera, "off")
            kept(perf.set_camera, "both")
            c.expect(on and all(r["status"] == "as written" and r["speaker"] == "Jane" for r in on) and off and all(r["status"] == "close" for r in off) and "isn't known" not in perf.count.text(),
                     f"On camera: the readings Jane says while she is seen; Off camera: those said after ({len(on)}, {len(off)})")
            # The Characters panel's filters, in Performances too: the shot, and who is in it.
            close_up = kept(perf.set_shots, ["cu"])
            wide = kept(perf.set_shots, ["wide"])
            kept(perf.set_shots, [])
            hers = kept(perf.set_who, "Jane")
            nobodys = kept(perf.set_who, "Nobody of that name")
            kept(perf.set_who, "")
            c.expect(len(close_up) == len(on) and not wide and len(hers) == len(on) and not nobodys and len([rd for _, rd in perf.rows()]) == len(on) + len(off),
                     f"by shot and by character: the readings said in close-up, none in a wide; Jane's; all again with neither ({len(close_up)}, {len(wide)}, {len(hers)}, {len(nobodys)})")
            texts = [perf.list.topLevelItem(k).text(1) for k in range(perf.list.topLevelItemCount())]
            c.expect(any(t.startswith("on camera (") for t in texts) and any(t.startswith("off camera") for t in texts), f"each says it, and who ({texts[1:3]})")
        else:
            c.expect(False, "the Performances panel")

        print("== at ingest")
        e.set_preference(FC.ON_INGEST, True)
        say([(1.0, tom)])
        f4, = ingested([another(4)])  # Ingest says neither way: as the setting says
        ok = until(lambda: (faces_of(e, f4) or {}).get("people") and settled(1), 20)
        c.expect(ok, "Find faces at ingest on: a file whose ingest is done is read by the engine, its faces given people")
        e.set_preference(FC.ON_INGEST, False)
        from editbrain_shell import settings as ST
        c.expect(any(FC.ON_INGEST in r.keys for r in ST.settings()), "the setting in Settings ▸ Media and ingest")
        c.expect(not hasattr(sh, "faces_ingest_seen") and not hasattr(FC, "carry_on") and not hasattr(FC, "give_people") and not hasattr(FC, "assign") and not hasattr(FC, "scan"),
                 "the shell neither reads files, gives people, nor follows ingest for faces itself")

        print("== sound-only files left out, all not done")
        import subprocess
        wav = os.path.join(a.dir, "sound_only.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-ar", "48000", wav], check=True)
        sound, = ingested([wav], faces=False)
        info = {m.key: m for m in e.list_media(lib)}
        c.expect(info[key].faces_found and not info[sound].faces_found and info[sound].added,
                 f"the engine says whose faces are found and when each came in ({sound}, {info[key].added})")
        got = A.ACTIONS["media.find_faces"].fn(ctx, keys=[sound])
        until(lambda: settled(0), 10)
        settle(0.3)
        c.expect(e.status().faces.skipped == 1 and e.status().faces.done == 0 and not e.list_media(lib, ids=[int(sound.rpartition('#')[2])])[0].faces_found,
                 f"a sound-only file asked for is left out by the engine ({e.status().faces.skipped} left out)")
        os.remove(faces_path(e, media))
        say(line_at)
        del said[:]
        A.ACTIONS["media.find_faces_not_done"].fn(ctx)
        ok = until(lambda: faces_of(e, media) is not None and settled(1), 20)
        c.expect(ok and not j.failed and e.status().faces.skipped == 0, f"Find faces in all not done: the project's picture files not done, the sound left out ({j.finished} read, {j.failed})")
        stamp = os.stat(faces_path(e, media)).st_mtime_ns
        del said[:]
        A.ACTIONS["media.find_faces_not_done"].fn(ctx)
        ok = until(lambda: any(t == "Every picture file's faces are found" for t in said), 10)
        c.expect(ok and os.stat(faces_path(e, media)).st_mtime_ns == stamp and j.finished == 0, f"and none again once done, which the status bar says ({said[-2:]})")
        asked = []
        real_tr = ctx.engine.transcribe
        ctx.engine.transcribe = lambda *a, **k: asked.append((a, k)) or []
        try:
            A.ACTIONS["media.transcribe_not_done"].fn(ctx)
        finally:
            ctx.engine.transcribe = real_tr
        c.expect(asked == [((), {})], f"Transcribe all not done: one Transcribe naming no media, the engine finding the files ({asked})")

        print("== several at once, none started while playing")
        from editbrain_shell import activity as ACT
        PM = next(m for n, m in list(sys.modules.items()) if n.endswith("project_media") and hasattr(m, "faces_words"))  # as the shell loaded it
        pictures = sorted(m.key for m in e.list_media(lib) if m.width)
        infos = {m.key: m for m in e.list_media(lib)}
        stamps = lambda: [os.stat(faces_path(e, k)).st_mtime_ns for k in pictures]  # noqa: E731
        wait = os.path.join(where, "stand-in-wait")
        e.set_preference(FC.WORKERS, 2)
        try:
            with open(wait, "w", encoding="utf-8") as f:
                f.write("1.5")  # each file takes the stand-in this long: the Faces column asks the engine which files once a second
            before = stamps()
            e.play()
            until(lambda: sh.playing, 5)
            A.ACTIONS["media.find_faces"].fn(ctx, keys=pictures, again=True)
            ok = until(lambda: j.waiting_for_play and j.left() == len(pictures), 5)
            settle(1.5)
            c.expect(ok and len(pictures) == 4 and j.busy() and j.waiting_for_play and j.finished == 0 and not j.reading and stamps() == before,
                     f"while playing, the engine starts none, and the shell says so ({j.left()} to go, {j.finished} read)")
            line = ACT.faces_line(j)
            c.expect("waiting for play to stop" in line and line.startswith("Faces: 0 of 4"), f"the jobs pop-up's line says so ({line!r})")
            finding = j.states()[0]
            cell = lambda m: PM.faces_words({"key": m.key, "width": m.width, "faces_found": m.faces_found}, finding)  # noqa: E731
            c.expect([cell(infos[k]) for k in pictures] == ["waiting"] * 4 and cell(infos[sound]) == "",
                     f"and the Project media tab's Faces column says each is waiting ({finding})")
            e.pause()
            most, lines, cells = 0, [], set()
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 30:
                app.processEvents()
                most = max(most, len(j.reading))
                lines.append(ACT.faces_line(j))
                cells |= set(j.states()[0].values())
                if settled(4):
                    break
                time.sleep(0.01)
            after = stamps()
            c.expect(j.finished == 4 and not j.failed and all(x != y for x, y in zip(after, before)), f"play stopped, the rest read ({j.finished})")
            c.expect(most == 2 and any("2 at once" in t for t in lines) and "finding" in cells,
                     f"two files read at once, as set, never more; the line and the column say so ({most} at once, {sorted(cells)})")
            c.expect(set(pictures) <= j.states()[1] and not j.states()[0], f"each then found, for its cell ({len(j.states()[1])})")
        finally:
            e.pause()
            e.set_preference(FC.WORKERS, remove=True)
            if os.path.exists(wait):
                os.remove(wait)
        row = next(r for r in ST.settings() if FC.WORKERS in r.keys)
        c.expect(row.value(ctx) == e.status().faces.workers == max(1, min(6, (os.cpu_count() or 8) // 12)),
                 f"unset, Settings ▸ Media and ingest shows the engine's own count from this machine's cores ({row.value(ctx)})")
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
        e.set_preference(LAYOUT, saved) if saved is not None else e.set_preference(LAYOUT, remove=True)
        e.set_preference(FC.ON_INGEST, on0) if on0 is not None else e.set_preference(FC.ON_INGEST, remove=True)
        e.cancel_faces()
        for k in list(e.preferences("performances.")):
            e.set_preference(k, remove=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Faces check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
