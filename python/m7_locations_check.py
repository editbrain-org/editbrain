"""Media locations check: a library and its media move, and everything still plays,
driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_locations_check.py

The camera file from scripts/m7_sound_media.sh, linked twice (hard links, so no copy)
into a folder made a media location, and ingested in place into a library there.
- Media keys come back naming the library by its id; the catalog keeps the files as
  the location's name and the rest.
- The whole folder moves and the location is set to its new place: the library is
  found by its id and its files where they are now, quickly; a key naming the library
  by its old folder still finds it, and is kept by id.
- A file moved within the location is found again by name, size and frame index,
  kept where it is now, and listed in status.
- A file gone from every location is still listed where it was, and the search for it
  is quick.
- Media used where it lies outside every location gets a location by the engine's rule:
  for its folder, or at its drive's mount when --dir is on a drive of its own (not the
  system's, nor the home folder's); what the run made is taken away again.
"""

import argparse
import os
import shutil
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import outside_folder  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
ROOT = test_media("m7l")
LOCATION = "m7l-check"


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def kept(lib):
    """The catalog's paths, as kept, by file name."""
    db = sqlite3.connect(f"file:{os.path.join(lib, 'catalog.db')}?mode=ro", uri=True)
    try:
        return {os.path.basename(p): p for (p,) in db.execute("SELECT path FROM media")}
    finally:
        db.close()


def mount_of(path):
    """The location the engine makes for media at `path` outside every location, by its
    rule (locations::adopt, docs/engine.md "Media locations"): (name, folder). At the
    mount point of the drive `path` is on when that drive is one of its own (not the
    system's, nor the one the home folder is on), named for it; else None (made for the
    folder asked to be ingested)."""
    def mount(p):
        p = os.path.abspath(p)
        while not os.path.ismount(p):
            p = os.path.dirname(p)
        return p
    at = mount(path)
    if at == os.path.dirname(at) or at == mount(os.path.expanduser("~")):
        return None
    return "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_.") else "_" for ch in os.path.basename(at)) or "media", at


def timed(f):
    t0 = time.perf_counter()
    r = f()
    return r, (time.perf_counter() - t0) * 1e3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default=None)
    ap.add_argument("--dir", default="/tmp/m7", help="where the check's project file goes")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    shutil.rmtree(ROOT, ignore_errors=True)
    here, there = os.path.join(ROOT, "a"), os.path.join(ROOT, "b")
    os.makedirs(os.path.join(here, "src"))
    for name in ("cam.mov", "take2.mov"):
        os.link(SOURCE, os.path.join(here, "src", name))
    e.set_media_location(LOCATION, here)
    adopted = []  # the locations the engine made for media outside every one
    try:
        print("== two files linked in place in a media location")
        e.clear_ingested()
        lib = os.path.join(here, "lib")
        jobs = [(j["library"], j["job"]) for j in e.ingest(lib, [os.path.join(here, "src")])]
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 600:
            done = [j for j in e.status().ingest if (j.library, j.job) in jobs and j.state in ("done", "rejected", "failed")]  # a job is numbered in its library
            if len(done) == len(jobs):
                break
            time.sleep(0.2)
        keys = {os.path.basename(j.source): j.key for j in done}
        c.expect(len(done) == 2 and all(j.state == "done" for j in done), f"both ingested: {[(j.source, j.state, j.note) for j in done]}")
        lib_id = keys["cam.mov"].split("#")[0]
        c.expect(len(lib_id) == 32 and all(k.split("#")[0] == lib_id for k in keys.values()), f"keys name the library by its id: {keys}")
        c.expect(kept(lib) == {"cam.mov": f"@{LOCATION}/src/cam.mov", "take2.mov": f"@{LOCATION}/src/take2.mov"}, f"the catalog keeps them in the location: {kept(lib)}")

        print("== the whole folder moves")
        os.rename(here, there)
        e.set_media_location(LOCATION, there)
        e.close_project()
        path = os.path.join(a.dir, "locations.ebproj")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip, ms = timed(lambda: e.add_clip("cam", keys["cam.mov"]))
        tracks = e.object(clip)["props"]["editbrain.tracks"]
        c.expect(tracks and all(t["media"] == keys["cam.mov"] for t in tracks), f"the clip's file is found by the library's id ({ms:.1f} ms)")
        c.expect(ms < 1000, f"finding the moved library takes under a second ({ms:.1f} ms)")
        listed = {m.key: m.path for m in e.list_media(lib_id)}
        c.expect(listed.get(keys["cam.mov"]) == os.path.join(there, "src", "cam.mov"), f"the media list names the library by id and says where the file is now: {listed}")
        old = e.add_clip("old key", f"{lib}#{keys['cam.mov'].split('#')[1]}")
        c.expect(e.object(old)["props"]["editbrain.tracks"][0]["media"] == keys["cam.mov"], "a key naming the library by its old folder finds it, and is kept by id")

        print("== a file moved within the location")
        os.makedirs(os.path.join(there, "moved"))
        os.rename(os.path.join(there, "src", "take2.mov"), os.path.join(there, "moved", "take2.mov"))
        _, ms = timed(lambda: e.add_clip("take 2", keys["take2.mov"]))
        relinked = [r for r in e.status().relinked if r.startswith(keys["take2.mov"] + " ")]
        c.expect(len(relinked) == 1 and relinked[0].endswith(os.path.join(there, "moved", "take2.mov")), f"found again and said so ({ms:.1f} ms): {relinked}")
        c.expect(kept(os.path.join(there, "lib"))["take2.mov"] == f"@{LOCATION}/moved/take2.mov", "the catalog keeps it where it is now")

        print("== a file gone from every location")
        os.remove(os.path.join(there, "src", "cam.mov"))
        gone = f"{lib_id}#{keys['cam.mov'].split('#')[1]}"
        e.close_project()
        try:
            got, ms = timed(lambda: e.list_media(lib_id))
            listed = {m.key: m.path for m in got}
            c.expect(listed.get(gone, "").endswith(os.path.join("src", "cam.mov")), f"the media list still lists it where it was ({ms:.1f} ms)")
        except EngineError as err:
            c.expect(False, f"the media list answers with a file gone: {err}")

        print("== no whole paths: media used where it lies, outside every location")
        # Outside every location, the checks' own among them (outside_folder): not in the
        # run's folder, which may lie inside the test-media location.
        out = outside_folder(e, "m7_locations")
        card = os.path.join(out, "camera card")
        os.makedirs(os.path.join(card, "day 1"))
        shutil.copy(SOURCE, os.path.join(card, "day 1", "shot.mov"))
        e.set_media_location("beside", os.path.join(out, "beside")) if os.makedirs(os.path.join(out, "beside")) is None else None
        lib2 = os.path.join(there, "lib2")
        # (A job's number is its library's own.)
        jobs = [(j["library"], j["job"]) for j in e.ingest(lib2, [card])]
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 600:
            done = [j for j in e.status().ingest if (j.library, j.job) in jobs and j.state in ("done", "rejected", "failed")]
            if len(done) == len(jobs):
                break
            time.sleep(0.2)
        st = e.status()
        # Made for the folder; or, the folder being on a drive of its own, at that drive's
        # mount, named for it (and taken away again below: the checks' settings keep none).
        drive = mount_of(card)
        made, made_at = drive or ("camera_card", card)
        adopted.append(made)
        rel = os.path.relpath(os.path.join(card, "day 1", "shot.mov"), made_at).replace(os.sep, "/")  # as a catalog keeps it, on Windows too
        c.expect(kept(lib2) == {"shot.mov": f"@{made}/{rel}"}, f"the catalog keeps it by a location made {'at its drive' if drive else 'for its folder'}, not a whole path: {kept(lib2)} {[(j.state, j.note) for j in done]}")
        c.expect(st.media_locations.get(made) == made_at and made in st.linked_locations and made not in st.read_only_locations,
                 f"the location is this machine's: made for media where it lies, and on this machine's own drive not read-only ({made}: {dict(st.media_locations).get(made)})")
        c.expect(all(s["location"] != made for s in e.storage()), "never where ingest puts media")
        if drive:
            # The rest as on the system's drive: the card's own location, its file kept by
            # it (a catalog naming the drive would bring the drive's location back: a
            # location a catalog names is found without asking where a drive has its name).
            e.set_media_location(made, "")
            e.set_media_location("camera_card", card)
            db = sqlite3.connect(os.path.join(lib2, "catalog.db"))
            db.execute("UPDATE media SET path = '@camera_card/day 1/shot.mov'")
            db.commit()
            db.close()
        e.set_media_location("camera_card", card, read_only=True)
        c.expect("camera_card" in e.status().read_only_locations and all(s["location"] != "camera_card" for s in e.storage()), "made read-only")
        for what, do in (("a render", lambda: e.set_output(folder=card)), ("a library", lambda: e.ingest(os.path.join(card, "lib"), [os.path.join(there, "src", "take2.mov")])),
                         ("a project", lambda: e.open_project(os.path.join(card, "p.ebp")))):
            try:
                do()
                c.expect(False, f"{what} inside a read-only location is refused")
            except EngineError as err:
                c.expect("read-only" in str(err), f"{what} inside a read-only location is refused ({str(err)[:90]})")
        c.expect(not os.path.exists(os.path.join(card, "lib")) and os.listdir(card) == ["day 1"], "nothing was written in it")
        try:
            e.set_media_location(LOCATION, there, read_only=True)
            c.expect(False, "a location that holds a library cannot be made read-only")
        except EngineError as err:
            c.expect("holds a library" in str(err), f"a location that holds a library cannot be made read-only ({str(err)[:80]})")

        print("== a location another machine named")
        db = sqlite3.connect(os.path.join(lib2, "catalog.db"))
        db.execute("UPDATE media SET path = '@far_share/day 1/shot.mov'")
        db.commit()
        db.close()
        e.set_media_location("camera_card", "")
        os.rename(card, os.path.join(out, "far_share"))
        key2 = next(j.key for j in done)
        got = {m.key: m.path for m in e.list_media(lib2)}
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 3 and "far_share" not in e.status().media_locations:  # kept at the engine's next turn
            time.sleep(0.05)
        st = e.status()
        c.expect(got.get(key2) == os.path.join(out, "far_share", "day 1", "shot.mov") and st.media_locations.get("far_share") == os.path.join(out, "far_share")
                 and "far_share" in st.linked_locations and not list(st.unknown_locations),
                 f"a folder of that name beside a location this machine has is found without asking ({got.get(key2)}, unknown {list(st.unknown_locations)})")
        db = sqlite3.connect(os.path.join(lib2, "catalog.db"))
        db.execute("UPDATE media SET path = '@nowhere_share/day 1/shot.mov'")
        db.commit()
        db.close()
        e.set_media_location("far_share", "")
        e.list_media(lib2)
        c.expect(list(e.status().unknown_locations) == ["nowhere_share"], f"one it cannot find, its media asked for, is named as unknown, to be asked about ({list(e.status().unknown_locations)})")
        e.set_media_location("nowhere_share", os.path.join(out, "far_share"), read_only=True)
        got = {m.key: m.path for m in e.list_media(lib2)}
        c.expect(got.get(key2) == os.path.join(out, "far_share", "day 1", "shot.mov") and not list(e.status().unknown_locations), "said where it is, its media is found")

        print("== read-only locations are not gone through for libraries")
        # A converted show's shares of camera files are read-only locations of thousands of
        # folders: no library is in one (a library is written to), so listing the
        # libraries, or asking what parts one has, never walks them.
        big = os.path.join(out, "big_share")
        for i in range(20):
            for j in range(20):
                for k in range(20):
                    os.makedirs(os.path.join(big, f"reel {i}", f"day {j}", f"mag {k}"))

        def listing_ms():
            took = []
            for _ in range(5):
                _, ms = timed(lambda: e.libraries())
                took.append(ms)
            return sorted(took)[2]
        before = listing_ms()
        e.set_media_location("big_share", big, read_only=True)
        after = listing_ms()
        c.expect(after < before + 10, f"listing the libraries takes no longer with a read-only location of 8,000 folders ({before:.1f} ms before, {after:.1f} with it)")
        e.set_media_location("big_share", "")
        shutil.rmtree(big, ignore_errors=True)

        print("== a project whose library is on no drive here")
        # Sixty clips of a library's file in a project, then the library's folder taken out
        # of every media location (a drive not mounted, a project brought from elsewhere).
        e.close_project()
        path2 = os.path.join(a.dir, "away.ebproj")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path2 + ext):
                os.remove(path2 + ext)
        shutil.rmtree(os.path.splitext(path2)[0] + " Bins", ignore_errors=True)
        e.open_project(path2)
        # Clips of sixty of the library's files (one real, the rest named as its others
        # would be): each file's library is what is looked for.
        first = e.add_clip("take", keys["take2.mov"])
        props = e.object(first)["props"]
        for n in range(1, 60):
            tracks = [dict(t, media=f"{lib_id}#{9000 + n}") for t in props["editbrain.tracks"]]
            e.add_object("editbrain.clip", dict(props, **{"editbrain.name": f"take {n}", "editbrain.tracks": tracks}))
        e.close_project()
        away = os.path.join(outside_folder(e, "m7_locations-away"), "library-away")
        shutil.move(os.path.join(there, "lib"), away)
        try:
            _, ms = timed(lambda: e.open_project(path2))
            _, after = timed(lambda: e.project(header=True))
            # Each of its files looked for by walking every media location, on the engine's
            # own thread, it never finished opening on a feature.
            c.expect(ms < 3000 and after < 500, f"it opens at once, its media away: the library is looked for aside, once ({ms:.0f} ms, and the next thing asked answered in {after:.0f} ms)")
            e.close_project()
        finally:
            shutil.move(away, os.path.join(there, "lib"))
        # Back where it was: once the libraries are listed (a walk of the locations, as the
        # Projects and libraries window does), it is found by its id at once, though the
        # engine forgot it while it was in no location (libraries::all remembers it again).
        t0 = time.perf_counter()
        listed = any(x["id"] == lib_id for x in e.libraries())
        try:
            e.list_media(lib_id)
            by_id = True
        except EngineError:
            by_id = False
        c.expect(listed and by_id, f"back home and listed, it is found by its id at once ({(time.perf_counter() - t0) * 1e3:.0f} ms; listed {listed}, by its id {by_id})")

        print("== a library in two places: its home, and a copy of it")
        # A copy made to travel: the same library by the same id and media ids, its
        # catalog saying it is a copy, here with one file copied into it.
        home = os.path.join(there, "lib")
        home_file = {m.key: m.path for m in e.list_media(lib_id)}[keys["cam.mov"]]  # where the home has it (found again earlier, moved)
        trip = os.path.join(ROOT, "t")
        copy = os.path.join(trip, "lib")
        os.makedirs(trip)
        shutil.copytree(home, copy)
        os.makedirs(os.path.join(copy, "media"), exist_ok=True)
        os.link(SOURCE, os.path.join(copy, "media", "cam.mov"))
        db = sqlite3.connect(os.path.join(copy, "catalog.db"))
        db.execute("INSERT OR REPLACE INTO library (key, value) VALUES ('copy', 'travel')")
        db.execute("UPDATE media SET path = 'media/cam.mov' WHERE path LIKE '%/cam.mov'")
        db.commit()
        db.close()
        e.set_media_location("m7l-travel", trip)

        def where():
            rows = [x for x in e.libraries() if x["id"] == lib_id]
            listed = {m.key: m.path for m in e.list_media(lib_id)}
            return [(x["path"], x["copy"]) for x in rows], listed.get(keys["cam.mov"])

        def until(want, secs):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                got = where()
                if got == want:
                    return got, time.perf_counter() - t0
                time.sleep(0.5)
            return where(), secs
        at_home = ([(home, False)], home_file)
        on_copy = ([(copy, True)], os.path.join(copy, "media", "cam.mov"))
        got, took = until(at_home, 5)
        c.expect(got == at_home, f"both connected: the home is the library, listed once, its files played from there ({got})")
        shutil.move(home, away)
        try:
            got, took = until(on_copy, 20)
            c.expect(got == on_copy, f"the home away: the copy is found by the same id and played from ({took:.1f} s; {got})")
        finally:
            shutil.move(away, home)
        got, took = until(at_home, 90)
        c.expect(got == at_home, f"the home back: it is the library again by itself, nothing relinked ({took:.0f} s; {got})")
    finally:
        try:
            e.set_media_location("m7l-travel", "")
        except EngineError:
            pass
        for name in ("camera_card", "far_share", "nowhere_share", "beside", "big_share", *adopted):
            try:
                e.set_media_location(name, "")
            except EngineError:
                pass
        e.set_media_location(LOCATION, "")
        shutil.rmtree(ROOT, ignore_errors=True)
    print(f"M7 locations check: {'FAIL (' + str(len(c.fails)) + ')' if c.fails else 'PASS'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
