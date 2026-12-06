"""M7 step 3 check: clips are containers, bins and how they were left are kept in the
project, and the project file has a format version.

    target/release/editbrain-engine --headless --socket /tmp/eb.sock &
    .venv/bin/python python/m7_containers_check.py --socket /tmp/eb.sock --dir /tmp/m7

- A project file of another format is refused, naming both versions, and left as it was.
- A project holding kinds the engine does not know (an object, an annotation, a
  property) opens, is edited, and saves with that data intact.
- A clip relinked once moves every item that plays it, in every sequence, and the
  sequence playing shows the new file at once.
- A bin reopens as it was left: its contents in the project, its view (outside undo).
- An image attached to a clip is copied into the project and travels with it.
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain.client import Engine, EngineError, Stream, test_media  # noqa: E402

LIBRARY = test_media("m5/lib")
F = 705_600_000 * 1001 // 24000
RATE = (24000, 1001)


KEYS = {}  # media id to its key, as the engine gives it


def key(n):
    return KEYS[n]


class Check:
    def __init__(self, e):
        self.e = e
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.fails.append(what)
        return ok


def fresh(e, path):
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def other_formats(c, d):
    print("== a project file of another format is refused, and left as it was")
    e = c.e
    # Format 2 (one file) is split as it opens and 3 (bins as files) is read: 1 and 4 aren't.
    for fmt in (1, 4):
        path = os.path.join(d, f"format{fmt}.ebproj")
        if os.path.exists(path):
            os.remove(path)
        db = sqlite3.connect(path)
        db.executescript("CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);"
                         "CREATE TABLE journal (n INTEGER PRIMARY KEY, label TEXT NOT NULL, changes TEXT NOT NULL, undo TEXT NOT NULL);")
        db.execute("INSERT INTO meta VALUES ('schema', ?), ('head', 0), ('version', 0)", (fmt,))
        db.commit()
        db.close()
        before = digest(path)
        was = e.project().get("path") if e.project()["open"] else None
        try:
            e.open_project(path)
            msg = None
        except EngineError as err:
            msg = str(err)
        c.expect(msg and f"format {fmt}" in msg and "formats 2 and 3" in msg and ("earlier" if fmt < 2 else "later") in msg,
                 f"format {fmt} refused: {msg}")
        c.expect(digest(path) == before and not os.path.exists(path + "-wal"), "  and the file is untouched")
        now = e.project().get("path") if e.project()["open"] else None
        c.expect(now == was, f"  and it is not opened: what was open stays open ({now})")


def unknown_kinds(c, d):
    print("== kinds the engine does not know open, are edited and save intact")
    e = c.e
    path = os.path.join(d, "unknown.ebproj")
    fresh(e, path)
    seq = e.add_sequence("story", RATE)
    v1 = e.add_track(seq, "video", "V1")
    clip = e.add_clip("hd8", key(3))
    board = {"panels": [{"shot": 1, "frames": [1, 2, 3], "note": "wide"}, {"shot": 2, "camera": {"lens": 35, "tilt": -4.5}}], "approved": False}
    thing = e.add_object("someplugin.storyboard", {"someplugin.board": board, "someplugin.for": clip})
    # The same kind of thing as literal changes, as a script would send them.
    e.apply_changes([{"AddObject": {"id": 9000, "kind": "otherplugin.shotlist", "props": {"otherplugin.rows": [["1A", "wide"], ["1B", "close"]]}}}])
    ann = e.add_annotation(clip, "someplugin.face", 10 * F, 5 * F, {"someplugin.who": "presenter", "someplugin.box": [0.1, 0.2, 0.3, 0.4]})
    e.overwrite(v1, 0, (clip, "V1"), 0, 48 * F, props={"someplugin.take": {"good": True, "rating": 4}})
    e.set_property(clip, "someplugin.score", 0.87)
    # Edit around them: the unknown data must come through untouched.
    e.insert(v1, 24 * F, (clip, "V1"), 100 * F, 12 * F)
    e.cut(v1, 0, 6 * F)
    e.undo()
    e.set_property(thing, "editbrain.name", "board")
    e.close_project()
    e.open_project(path)
    after = e.project()
    objs = {o["id"]: o for o in after["objects"]}
    c.expect(objs[thing]["props"]["someplugin.board"] == board and objs[thing]["kind"] == "someplugin.storyboard",
             "a plugin's object, nested data and all, is as it was after edits and a reopen")
    c.expect(objs.get(9000, {}).get("props", {}).get("otherplugin.rows") == [["1A", "wide"], ["1B", "close"]], "one added as a literal change too")
    anns = {a["id"]: a for a in after["annotations"]}
    c.expect(anns.get(ann, {}).get("props") == {"someplugin.who": "presenter", "someplugin.box": [0.1, 0.2, 0.3, 0.4]}, "an annotation of an unknown kind on the clip")
    items = e.timeline(seq)["tracks"][0]["items"]
    c.expect(items[0]["props"].get("someplugin.take") == {"good": True, "rating": 4} and objs[clip]["props"]["someplugin.score"] == 0.87,
             "unknown properties on an item and on the clip")
    e.undo()  # the name, across the reopen
    c.expect("editbrain.name" not in e.object(thing)["props"], "undo still works on them after the reopen")


def relink(c, d):
    print("== a clip relinked once moves every item that plays it")
    e = c.e
    path = os.path.join(d, "relink.ebproj")
    fresh(e, path)
    clip = e.add_clip("interview", key(3))
    tracks = e.object(clip)["props"]["editbrain.tracks"]
    c.expect([t["name"] for t in tracks][:2] == ["V1", "A1"] and tracks[0]["media"] == key(3),
             f"AddClip finds the file's picture and sound: {[t['name'] for t in tracks]}")
    seqs = []
    for name in ("cut one", "cut two"):
        s = e.add_sequence(name, RATE)
        e.add_track(s, "video", "V1")
        e.add_track(s, "audio", "A1")
        for n in range(3):
            e.edit_source("overwrite", s, clip, ["V1", "A1"], (100 + 50 * n) * F, 24 * F, 24 * n * F)
        seqs.append(s)
    plays = lambda: {i["plays"]["media"] for s in seqs for t in e.timeline(s)["tracks"] for i in t["items"]}  # noqa: E731
    c.expect(plays() == {key(3)}, "six pictures and six sounds in two sequences play the clip's file")
    e.play_sequence(seqs[0])
    e.seek_frame(30)
    st = wait(e, lambda st: showing(st) == [(3, 156)])
    c.expect(showing(st) == [(3, 156)], f"the first sequence plays from it ({showing(st)})")
    # Named by the library's folder, as an older client would: the engine keeps it by id.
    for t in tracks:
        t["media"] = f"{LIBRARY}#4"
    t0 = time.perf_counter()
    e.set_property(clip, "editbrain.tracks", tracks)
    ms = (time.perf_counter() - t0) * 1e3
    st = wait(e, lambda st: showing(st) == [(4, 156)])
    c.expect(plays() == {key(4)} and showing(st) == [(4, 156)] and not st.problems,
             f"one change relinks all twelve, and the playing sequence shows the new file at once ({ms:.2f} ms, {showing(st)})")
    e.undo()
    st = wait(e, lambda st: showing(st) == [(3, 156)])
    c.expect(plays() == {key(3)} and showing(st) == [(3, 156)], "undo links it back")
    e.set_property(clip, "editbrain.tracks", [dict(tracks[0], media="/nowhere#1")] + tracks[1:])
    st = wait(e, lambda st: len(st.problems) == 3)
    c.expect(len(st.problems) == 3 and "nowhere" in st.problems[0].reason, f"relinked to a missing file, each picture says so ({len(st.problems)})")
    e.undo()
    try:
        e.remove_object(clip)
        refused = None
    except EngineError as err:
        refused = str(err)
    c.expect(refused and "still played" in refused, f"a clip in use cannot be removed ({refused})")


def bins(c, d):
    print("== bins: contents in the project, and a bin reopens as it was left")
    e = c.e
    path = os.path.join(d, "bins.ebproj")
    fresh(e, path)
    sub = Stream(e.path, topics=["view"])
    dailies = e.add_object("editbrain.folder", {"editbrain.name": "Dailies"})
    day1 = e.add_object("editbrain.folder", {"editbrain.name": "Day 1", "editbrain.parent": dailies})
    clips = [e.add_clip(f"take {n}", key(n)) for n in (3, 4, 5)]
    seq = e.add_sequence("assembly", RATE)
    b = e.add_object("editbrain.bin", {"editbrain.name": "Scene 4", "editbrain.parent": day1, "editbrain.contents": clips + [seq]})
    selects = e.add_object("editbrain.bin", {"editbrain.name": "Selects", "editbrain.parent": dailies, "editbrain.contents": [clips[1]]})
    left = {
        "view": "thumbnails",
        "list": {"columns": ["name", "duration", "start", "rate", "tracks", "editbrain.color"], "widths": [180, 80, 100, 60, 60, 40],
                 "sort": [["name", "asc"]], "filter": "take", "scroll": 0, "selection": [clips[0]]},
        "thumbnails": {"size": 160, "positions": {str(clips[0]): [20, 30], str(clips[1]): [220, 30], str(clips[2]): [420, 210]}, "scroll": 40,
                       "selection": [clips[2]]},
        "panel": {"where": "detached", "screen": 1, "x": 2100, "y": 80, "width": 900, "height": 600},
    }
    version = e.project()["version"]
    for k, v in left.items():
        e.set_view(b, k, v)
    e.set_view(b, "thumbnails", dict(left["thumbnails"], size=200))  # changed, then back
    e.set_view(b, "thumbnails", left["thumbnails"])
    e.set_view(b, "scratch", 1)
    e.set_view(b, "scratch", remove=True)
    seen = []
    t0 = time.time()
    while len(seen) < 8 and time.time() - t0 < 2:
        ev = sub.get(timeout=0.5)
        if ev is not None and ev.WhichOneof("kind") == "view":
            seen.append(ev.view)
    sub.close()
    c.expect(len(seen) == 8 and seen[-1].removed and seen[0].target == b, f"every view change reaches a subscriber ({len(seen)} of 8)")
    c.expect(e.project()["version"] == version, "view changes are not edits: the project version stays")
    e.undo()  # the Selects bin, not any view change
    c.expect(e.view(b)[b] == left and not e.objects(ids=[selects]), "undo takes the last edit back and leaves the view alone")
    e.redo()
    e.close_project()
    e.open_project(path)
    tree = {o["id"]: o for o in e.objects(["editbrain.bin", "editbrain.folder"])}
    c.expect(tree[b]["props"]["editbrain.contents"] == clips + [seq] and tree[b]["props"]["editbrain.parent"] == day1
             and tree[day1]["props"]["editbrain.parent"] == dailies and selects in tree,
             "after a reopen: folders, bins and their contents as they were (a clip in two bins)")
    c.expect(e.view(b) == {b: left}, "and the bin's view exactly as it was left")
    c.expect(set(e.view()) == {b}, "only what was set is kept")


def files(c, d):
    print("== an image attached to a clip travels in the project")
    e = c.e
    path = os.path.join(d, "files.ebproj")
    fresh(e, path)
    clip = e.add_clip("hd8", key(3))
    image = bytes(range(256)) * 4096  # 1 MB
    t0 = time.perf_counter()
    f = e.put_file("still.png", image)
    ms = (time.perf_counter() - t0) * 1e3
    e.add_annotation(clip, "editbrain.image", 0, 0, {"editbrain.file": f, "editbrain.name": "continuity"})
    e.add_annotation(clip, "editbrain.document", 0, 0, {"editbrain.url": "file:///home/sam/scripts/scene4.pdf"})
    e.add_annotation(clip, "editbrain.note", 12 * F, 0, {"editbrain.text": "boom in shot"})
    e.close_project()
    moved = os.path.join(d, "files-moved.ebproj")
    if os.path.exists(moved):
        os.remove(moved)
    os.rename(path, moved)
    e.open_project(moved)
    kinds = sorted(a["kind"] for a in e.project()["annotations"])
    name, data = e.file(f)
    c.expect(data == image and name == "still.png", f"a 1 MB image copied in ({ms:.1f} ms) comes back from the moved file")
    c.expect(kinds == ["editbrain.document", "editbrain.image", "editbrain.note"], "the clip's image, document link and note are with it")
    e.close_project()


def wait(e, ok, timeout=3.0):
    t0 = time.time()
    while True:
        st = e.status()
        if ok(st) or time.time() - t0 > timeout:
            return st
        time.sleep(0.02)


def showing(st):
    return [(int(l.media.rsplit("#", 1)[1]), l.shown_frame) if l.media and l.shown_frame >= 0 else None for l in st.layers]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", required=True)
    ap.add_argument("--dir", default="/tmp/m7")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check(Engine(a.socket))
    KEYS.update({m.id: m.key for m in c.e.list_media(LIBRARY)})
    other_formats(c, a.dir)
    unknown_kinds(c, a.dir)
    relink(c, a.dir)
    bins(c, a.dir)
    files(c, a.dir)
    if c.fails:
        print(f"M7 containers check: FAIL ({len(c.fails)})")
        sys.exit(1)
    print("M7 containers check: PASS")


if __name__ == "__main__":
    main()
