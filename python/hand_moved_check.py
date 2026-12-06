"""Files moved in by hand from another library: never taken for a clip's own.

    .venv/bin/python python/hand_moved_check.py --dir /tmp/moved

Two libraries of the check's own, each with a different file as media 1 (red and blue
pictures made here with FFmpeg). Library 1's transcript (written here, stamped with its
file's source hash, as the engine stamps the ones it makes) and thumbnails are copied
by hand into library 2, over the places media 2's own would be:
- ListMedia gives each file's source hash; library 1's media 1 is transcribed, library
  2's is not (the copy there names another file), and the Python API reads library 1's
  and gives none for library 2's.
- Transcribe for library 2's media 1 isn't refused as "transcribed already": it is
  queued (and canceled at once).
- Library 2's thumbnail is of its own blue picture, not library 1's red one copied in,
  and its thumbnail folder now names its own file.
- Move to library: library 1's file (a transcript word fixed) used by the open project,
  a closed one, and one moved away (not found). A dry run names the two found and moves
  nothing. Moved into library 2: new media there, library 1 empty, its file gone from
  its folder; the transcript went with it, fix and all, and the thumbnails; the open
  project's clip and the closed project's play it from library 2, and the one away is
  relinked as it opens.
- Taking in: library 2's blue file moved by hand into library 1's folder isn't played by
  library 2 from there. Library 1 lists it as from library 2, moved, used by Moved; and a
  file from nowhere put there too, from no library. Taken in, the first is library 1's
  media, the open project plays it from there and it left library 2; the second is
  ingested, and nothing is left to take in.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check  # noqa: E402


def make(path, colour):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:size=640x360:rate=24000/1001:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    c = Check()
    e = Engine(a.socket)
    try:
        libs, keys = [os.path.join(d, "one"), os.path.join(d, "two")], []
        for lib, colour in zip(libs, ("red", "blue")):
            src = os.path.join(d, f"{colour}.mp4")
            make(src, colour)
            job = e.ingest(lib, [src], transcribe=False)[0]
            t0 = time.time()
            while time.time() - t0 < 120:
                j = next((j for j in e.status().ingest if j.job == job["job"] and os.path.realpath(j.library) == os.path.realpath(job["library"])), None)
                if j is not None and j.state not in ("queued", "running"):
                    break
                time.sleep(0.2)
            m = e.list_media(lib)
            c.expect(len(m) == 1 and m[0].id == 1 and m[0].source_hash, f"{os.path.basename(lib)}: its file in as media 1, with its source hash")
            keys.append(m[0].key)
        one, two = (e.list_media(lib)[0] for lib in libs)
        c.expect(one.source_hash != two.source_hash, "the two files hash apart")

        print("== a transcript moved in by hand")
        words = {"language": "en", "words": [{"text": "hello", "start": 0.1, "end": 0.5, "p": 0.9}], "sentences": [[0, 0]], "source_hash": one.source_hash}
        for lib in libs:  # library 1's own, then the same file put into library 2 by hand
            os.makedirs(os.path.join(lib, "transcripts"), exist_ok=True)
            with open(os.path.join(lib, "transcripts", "1.json"), "w", encoding="utf-8") as f:
                json.dump(words, f)
        one, two = (e.list_media(lib)[0] for lib in libs)
        c.expect(one.transcribed and one.transcript_words == 1 and not two.transcribed, f"library 1's is its transcript; library 2's copy is not ({one.transcribed}, {two.transcribed})")
        kept = e.list_media(libs[0], as_kept=True)
        c.expect(len(kept) == 1 and kept[0].key == one.key and kept[0].path == one.path and kept[0].transcribed and kept[0].width == one.width,
                 f"listed as kept (from the catalog alone, no folder looked in): the same media, what is known of it, its path as the library keeps it ({kept[0].path if kept else None})")
        got = (e.transcript(keys[0]), e.transcript(keys[1]))
        c.expect(got[0] is not None and got[1] is None, "the Python API reads library 1's, and gives none for library 2's")
        jobs = e.transcribe(keys[1])
        c.expect(jobs and jobs[0]["state"] != "done", f"transcribing library 2's isn't refused as transcribed already ({jobs[0]['state'] if jobs else None}: {jobs[0]['note'] if jobs else ''})")
        e.cancel_transcribe(keys[1])

        print("== thumbnails moved in by hand")
        e.open_project(os.path.join(d, "Moved.ebp"))
        clips = [e.add_clip(f"clip {i}", k) for i, k in enumerate(keys)]

        def thumb(clip):
            t0 = time.time()
            while True:
                t = e.thumbnails([clip], width=32)[0]
                if not t["pending"] or time.time() - t0 > 20:
                    return t
                time.sleep(0.2)

        red = thumb(clips[0])
        c.expect(not red["error"] and red["rgb"], f"library 1's thumbnail made ({red['error']})")
        th1, th2 = (os.path.join(lib, "thumbs", "1") for lib in libs)
        shutil.rmtree(th2, ignore_errors=True)
        shutil.copytree(th1, th2)  # library 1's thumbnails, by hand where library 2's go
        blue = thumb(clips[1])
        rgb = blue["rgb"]
        mean = [sum(rgb[i::3]) / max(1, len(rgb) // 3) for i in range(3)]
        c.expect(not blue["error"] and mean[2] > mean[0], f"library 2's thumbnail is its own blue picture, not the red copied in (mean RGB {[round(v) for v in mean]})")
        mark = os.path.join(th2, "source")
        c.expect(os.path.isfile(mark) and open(mark, encoding="utf-8").read() == two.source_hash, "and its thumbnail folder names its own file now")

        print("== Move to library")
        # Library 1's file: a word of its transcript fixed; used by the open project, a
        # closed one, and one away (not found) while it moves.
        tr1 = os.path.join(libs[0], "transcripts", "1.json")
        fixed = dict(words, words=[dict(words["words"][0], text="hullo", was="hello")])
        with open(tr1, "w", encoding="utf-8") as f:
            json.dump(fixed, f)
        e.close_project()
        others = {}
        for name in ("Other", "Away"):
            path = os.path.join(d, f"{name}.ebp")
            e.open_project(path)
            others[name] = (path, e.add_clip(f"{name} clip", keys[0]))
            e.close_project()
        away, hidden = others["Away"][0], os.path.join(d, "hidden", "Away.ebp")
        os.makedirs(os.path.dirname(hidden))
        os.rename(away, hidden)
        shutil.move(away[:-4] + " Bins", hidden[:-4] + " Bins")
        e.open_project(os.path.join(d, "Moved.ebp"))
        plan = e.move_media([keys[0]], keys[1].rpartition("#")[0], dry_run=True)
        names = sorted(p["name"] for p in plan["projects"])
        c.expect(not plan["refused"] and names == ["Moved", "Other"] and os.path.isfile(tr1),
                 f"a dry run names the open project and the closed one using it, and moves nothing ({names}, {plan['refused']})")
        done = e.move_media([keys[0]], keys[1].rpartition("#")[0])
        to = done["moved"][0]["to"]
        c.expect(to.startswith(keys[1].rpartition("#")[0] + "#") and to != keys[1], f"it is new media in library 2 ({to})")
        c.expect(not e.list_media(libs[0]) and len(e.list_media(libs[1])) == 2 and not os.listdir(os.path.join(libs[0], "media")),
                 "library 1 has nothing left, its file gone from its folder; library 2 has both")
        n = to.rpartition("#")[2]
        moved_tr = os.path.join(libs[1], "transcripts", f"{n}.json")
        tr = json.load(open(moved_tr, encoding="utf-8")) if os.path.isfile(moved_tr) else {}
        c.expect(tr.get("words", [{}])[0].get("text") == "hullo" and tr["words"][0].get("was") == "hello" and not os.path.exists(tr1),
                 "its transcript went with it, the word fixed as it was")
        c.expect(os.path.isdir(os.path.join(libs[1], "thumbs", n)) and e.transcript(to) is not None, "and its thumbnails, and the transcript is read as its own")
        plays = lambda clip: [t["media"] for t in e.object(clip)["props"]["editbrain.tracks"]]  # noqa: E731
        c.expect(set(plays(clips[0])) == {to}, f"the open project's clip plays it from library 2 ({plays(clips[0])})")
        e.close_project()
        e.open_project(others["Other"][0])
        c.expect(set(plays(others["Other"][1])) == {to}, "the closed project was relinked in its file")
        e.close_project()
        os.rename(hidden, away)
        shutil.move(hidden[:-4] + " Bins", away[:-4] + " Bins")
        e.open_project(away)
        c.expect(set(plays(others["Away"][1])) == {to}, "the project away when it moved is relinked as it opens")

        print("== taking in a file put in a library's folder by hand")
        e.close_project()
        blue_at = e.list_media(libs[1])[0].path  # library 2's own blue file, keys[1]
        moved_to = os.path.join(libs[0], "media", os.path.basename(blue_at))
        shutil.move(blue_at, moved_to)
        e.open_project(os.path.join(d, "Moved.ebp"))
        e.thumbnails([clips[1]], width=48)  # asks for its frames: the missing file is looked for
        time.sleep(1.0)
        e.thumbnails([clips[1]], width=48)
        still = next(m for m in e.list_media(libs[1]) if m.key == keys[1])
        c.expect(still.path == blue_at, f"library 2 doesn't take it from library 1's folder to play ({still.path})")
        gone = next(m for m in e.list_media(libs[1], as_kept=True) if m.key == keys[1])
        c.expect(gone.path == blue_at and not os.path.exists(gone.path), f"listed as kept, a file no longer there is answered where the library keeps it, not looked for ({gone.path})")
        plan = e.take_in_media(libs[0], dry_run=True)
        f = plan["files"][0] if len(plan["files"]) == 1 else {}
        c.expect(f.get("path") == moved_to and f.get("from") == keys[1] and f.get("moved") and not f.get("refused") and [p["name"] for p in plan["projects"]] == ["Moved"],
                 f"library 1 lists it, from library 2, moved, used by Moved ({plan})")
        green = os.path.join(d, "green.mp4")
        make(green, "green")
        dropped = os.path.join(libs[0], "media", "green.mp4")
        shutil.move(green, dropped)
        plan = e.take_in_media(libs[0], dry_run=True)
        c.expect(sorted(os.path.basename(f["path"]) for f in plan["files"]) == sorted([os.path.basename(moved_to), "green.mp4"])
                 and next(f for f in plan["files"] if f["path"] == dropped)["from"] == "", "a file from nowhere is listed too, from no library")
        done = e.take_in_media(libs[0])
        took = next(f for f in done["files"] if f["path"] == moved_to)["to"]
        c.expect(took.startswith(e.list_media(libs[0])[0].key.rpartition("#")[0] + "#") if e.list_media(libs[0]) else False, f"the moved file is library 1's media now ({took})")
        c.expect(took.rpartition("#")[2] != "1", f"under a new id, never that of the media that moved out of library 1 ({took})")
        c.expect(set(plays(clips[1])) == {took} and keys[1] not in [m.key for m in e.list_media(libs[1])], "the open project plays it from library 1, and it left library 2")
        job = next(f for f in done["files"] if f["path"] == dropped)["job"]
        t0 = time.time()
        while time.time() - t0 < 120 and any(j.state in ("queued", "running") for j in e.status().ingest if os.path.realpath(j.library) == os.path.realpath(libs[0])):
            time.sleep(0.2)
        names = sorted(os.path.basename(m.path) for m in e.list_media(libs[0]))
        c.expect(job is not None and len(names) == 2 and not e.take_in_media(libs[0], dry_run=True)["files"],
                 f"the other was ingested, and nothing is left to take in ({names}; jobs {[(j.job, j.state, j.note) for j in e.status().ingest if os.path.realpath(j.library) == os.path.realpath(libs[0])]})")
    finally:
        try:
            e.close_project()
        except EngineError:
            pass
        shutil.rmtree(d, ignore_errors=True)
    print(f"Hand moved check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
