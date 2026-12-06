"""A big project opens reading only its bin tree and index; bins are read as needed.

    .venv/bin/python python/lazy_bins_check.py --dir /tmp/lazy

On an engine of the check's own (a minute of 1 s, so bins are let go of quickly), a
project of 40 bins of 300 clips each and a sequence cutting in three clips of one bin:
- Opened (once indexed), it opens in under 250 ms, the engine growing by under 40 MB,
  with no bin read and every bin's contents listed from the index.
- One bin's 300 clips are read when asked for, in under 100 ms.
- The project's list of sequences reads them, not their clips' bin; the sequence's clips
  play from its copies (their tracks resolve) with the bin unread.
- A clip renamed in a bin not read: the bin is read for it, and it stays renamed.
- Left alone, the bins are let go of; every bin's clips looked at in turn (from the rows:
  a bin is read only when it is opened), round after round, the engine stays the same
  size after the first round (under 20 MB more over five).
- A shot added to a bin, the bin then let go: listed by kind the bin has it, and it is
  found by its id ("no object", and missing from Generated).
- The project file's index row behind a bin's file (as an engine stopped between writing
  the two leaves it): listing bins by kind reads that bin first and lists the shot; the
  shot is found by its id; opened again, the row is right and no bin is read to list.
- A bin's clips looked at come from its row; changed, it alone is read.
- Every clip asked for by kind: all 12,000 and the shots, from the index rows, no bin read.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import rss_mb  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from project_locks_check import start, until  # noqa: E402

BINS, PER = 40, 300
KEY = "0123456789abcdef0123456789abcdef#1"
TRACKS = [{"name": "V1", "media": KEY, "channel": 0, "offset": 0}, {"name": "A1", "media": KEY, "channel": 1, "offset": 0}]


def rss(pid):
    return rss_mb(pid)


def read(e):
    return e.project()["read"]


def behind(e, path, bin_id, ids, name):
    """A shot added to a bin, then the project file put back as it was before: its index
    row for the bin is behind the bin's file. Returns the shot's id, the project open."""
    e.close_project()
    kept = path + ".kept"
    shutil.copy(path, kept)
    e.open_project(path)
    shot = e.add_object("editbrain.clip", {"editbrain.name": name, "editbrain.tracks": TRACKS})
    e.set_property(bin_id, "editbrain.contents", ids + [shot])
    e.close_project()
    shutil.copy(kept, path)
    os.remove(kept)
    for ext in ("-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    return shot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    c = Check()
    proc, e = start(d, "lazy")
    try:
        path = os.path.join(d, "Big.ebp")
        e.open_project(path)
        bins = []
        for b in range(BINS):
            e.begin(f"bin {b}")
            ids = [e.add_object("editbrain.clip", {"editbrain.name": f"bin {b} clip {i}", "editbrain.tracks": TRACKS}) for i in range(PER)]
            bins.append((e.add_object("editbrain.bin", {"editbrain.name": f"Bin {b}", "editbrain.contents": ids}), ids))
            e.commit()
        seq = e.add_sequence("Reel 1", (24000, 1001), size=(1920, 1080))
        v1 = e.add_track(seq, "video", "V1")
        clips = bins[3][1][:3]
        f = 705_600_000 * 1001 // 24000
        e.apply_changes([{"AddItem": {"track": v1, "item": {"id": 7_000_000_000 + i, "start": i * 24 * f, "dur": 24 * f, "source": {"Clip": {"clip": cl, "track": "V1"}}, "source_in": 0, "slip": 0, "props": {}}}}
                         for i, cl in enumerate(clips)], label="cut")
        e.close_project()
        e.open_project(path)  # indexed by now
        e.close_project()
        time.sleep(1)

        print("== opening")
        before = rss(proc.pid)
        t0 = time.perf_counter()
        e.open_project(path)
        ms = (time.perf_counter() - t0) * 1e3
        grew = rss(proc.pid) - before
        c.expect(ms < 250 and grew < 40, f"opens in {ms:.0f} ms (under 250), the engine {grew} MB bigger (under 40)")
        listed = e.objects(kinds=["editbrain.bin"])
        sizes = sorted({len(o["props"].get("editbrain.contents", [])) for o in listed})
        c.expect(len(listed) == BINS and sizes == [PER], f"every bin listed with its contents, from the index ({len(listed)} bins, sizes {sizes})")
        # (Before anything asks for the whole project, which reads every sequence.)
        names = e.sequence_names()
        after = e.project(header=True).get("read") or {}
        c.expect(names == [{"id": seq, "name": "Reel 1"}] and after.get("sequences") == 0 and after.get("bins") == 0,
                 f"every sequence's name from the index, none read for it ({names}, read {after})")
        r = read(e)
        c.expect(r["bins"] == 0, f"no bin read ({r})")

        print("== a bin's clips looked at, then the bin changed")
        t0 = time.perf_counter()
        got = e.objects(ids=bins[5][1])
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(len(got) == PER and ms < 100 and read(e)["bins"] == 0, f"its {len(got)} clips in {ms:.0f} ms (under 100), from its row, no bin read ({read(e)})")
        e.set_property(bins[5][0], "lazy.touched", "1")
        c.expect(read(e)["bins"] == 1, f"changed, it is read for the change, it alone ({read(e)})")

        print("== a sequence plays from its copies")
        r = read(e)
        names = [s["name"] for s in e.project()["sequences"]]
        c.expect("Reel 1" in names and r["sequences"] == 1, f"the sequences listed, read ({names}, {r})")
        items = e.project()["sequences"][0]["tracks"][0]["items"]
        # Bin 5, read above, may be let go of by now (idle): Bin 3 is the one not to read.
        c.expect(len(items) == 3 and read(e)["bins"] <= 1, f"its items there, Bin 3 not read ({read(e)})")
        info = e.clips(clips)
        c.expect(len(info) == 3 and read(e)["bins"] <= 1, f"its clips answer from the copies, Bin 3 still not read ({read(e)})")

        print("== a clip renamed in a bin not read")
        e.set_property(bins[9][1][0], "editbrain.name", "renamed")
        c.expect(e.objects(ids=[bins[9][1][0]])[0]["props"]["editbrain.name"] == "renamed", "renamed, its bin read for it")

        print("== letting go")
        gone, secs = until(lambda: read(e)["bins"] == 0, 20, 0.5)
        c.expect(bool(gone), f"left alone, every bin is let go of ({secs:.1f} s; {read(e)})")
        rounds = []
        for _ in range(6):
            for bid, ids in bins:
                e.objects(ids=ids)  # its clips, from its row (looking reads no bin)
            until(lambda: read(e)["bins"] == 0, 20, 0.5)
            rounds.append(rss(proc.pid))
        grew = rounds[-1] - rounds[1]
        c.expect(grew < 20, f"every bin's clips looked at in turn, round after round, the engine stays the same size (after the first: {rounds} MB, {grew} MB more; under 20)")
        e.close_project()
        e.open_project(path)
        c.expect(e.objects(ids=[bins[9][1][0]])[0]["props"]["editbrain.name"] == "renamed", "the rename kept")

        print("== a shot added, its bin let go")
        gen_id, gen_ids = bins[7]
        shot = e.add_object("editbrain.clip", {"editbrain.name": "shot", "editbrain.tracks": TRACKS})
        e.set_property(gen_id, "editbrain.contents", gen_ids + [shot])
        gone, secs = until(lambda: read(e)["bins"] == 0, 20, 0.5)
        c.expect(bool(gone), f"the bin let go ({secs:.1f} s)")
        listed = {o["id"]: o for o in e.objects(kinds=["editbrain.bin"])}
        c.expect(shot in listed[gen_id]["props"].get("editbrain.contents", []), "listed by kind, the bin has the shot")
        got = e.objects(ids=[shot])
        c.expect(len(got) == 1 and got[0]["props"]["editbrain.name"] == "shot", "the shot found by its id")

        print("== an index row behind its bin's file")
        late = behind(e, path, bins[11][0], bins[11][1], "late shot")
        listed = {o["id"]: o for o in e.objects(kinds=["editbrain.bin"])}
        c.expect(late in listed[bins[11][0]]["props"].get("editbrain.contents", []) and read(e)["bins"] == 1,
                 f"listed by kind, that bin is read first and has the shot ({read(e)})")
        later = behind(e, path, bins[13][0], bins[13][1], "later shot")
        got = e.objects(ids=[later])
        c.expect(len(got) == 1 and got[0]["props"]["editbrain.name"] == "later shot", f"a shot its row lacks found by its id ({read(e)})")
        e.close_project()
        e.open_project(path)
        listed = {o["id"]: o for o in e.objects(kinds=["editbrain.bin"])}
        c.expect(read(e)["bins"] == 0 and late in listed[bins[11][0]]["props"]["editbrain.contents"] and later in listed[bins[13][0]]["props"]["editbrain.contents"],
                 f"opened again, the rows put right: listed with no bin read ({read(e)})")

        print("== every clip")
        n = len(e.objects(kinds=["editbrain.clip"]))
        c.expect(n == BINS * PER + 3 and read(e)["bins"] == 0, f"all {n} clips, from the index rows, no bin read ({read(e)})")
        e.close_project()
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        proc.terminate()
        proc.wait(10)
        shutil.rmtree(d, ignore_errors=True)
    print(f"Lazy bins check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
