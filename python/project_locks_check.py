"""Working together: two engines on this machine as two machines, in one project.

    .venv/bin/python python/project_locks_check.py --dir /tmp/locks

The check starts engines of its own, A and B, each with a settings folder (so a machine
id) of its own, a heartbeat every second, locks stale after 3 s of no heartbeat, and a
"minute" of 1 s for idle release and asks; none is the suite's engine.
- SetUserName names each (refused empty, or with a control character); status says it.
- A opens a new project: Locks/open-… names A; its people are A, working in it.
- B opens it too, for editing: each sees both working. Renaming it or moving it to the
  Trash is refused while the other has it open.
- A makes a bin with a clip and a sequence: A holds both (the edit took them), and B
  reads them back within 3 s, Status.holds saying A holds them.
- B's change to the clip, to A's sequence or to the bin's name is refused naming A; Hold
  refused too. B's
  own new bin is B's. A sees it.
- Asks: B asks for A's bin, A keeps it (B told kept); asks again, A gives it: B holds
  it at once and can change the clip; A's change to it now refused naming B. A's undo
  skips making the bin (B's now) for A's track on its own sequence, saying so, and redo
  brings it back; after that, making the bin refused ("can't undo"), what is under it
  being what the bin lists.
- LetGo: A lets go of the sequence; B edits it and so holds it.
- An ask with no answer is given once the holder has been idle (3 "minutes" waiting, 1
  idle).
- Idle release: A sets it to 2 minutes: B's status says so, by A. With nothing sent for
  2 "minutes", B lets go of everything (Status.idle), and its next change takes it back.
- B's engine stops dead: A sees B's holds stale within 5 s; Hold refused, then with
  take_over taken; FreeProjectLock frees the rest; GetPeople says who was working.
- RemovePerson: refused for whoever has it open, done for anyone else.
- A shell (offscreen) on a third engine, C: A's bin and sequence red, the bin's tip naming
  A; opened, a banner says A has it with Ask; clips ingested for it go into one new bin
  of C's, Rushes left as it was; A's sequence loads into the source monitor,
  never the record. Duplicate into a bin of mine makes a green copy in a new bin of C's,
  in the record monitor, in the same family. A asks for that bin: C sees Give it, and
  given, A has it. A lets go of its bin: C's says it came free with Open for editing,
  which makes it C's. A sets idle release: C is told who, and Settings ▸ Project says it.
  The Bin menu has the sharing commands; File has People….
- StopEngine leaves no lock of A's behind.
- With --shared, all of it with the projects folder standing in for a NAS: no database is
  ever live there (no -wal, -shm or -journal), each machine working on copies of its own.
  A new media location there, not said to be read-only or not, is read-only; one on this
  machine's own drive is not; one there already stays as it was.
  A ingests into a library on the share: B sees the file once A publishes the part.
  B ingesting into it makes a part of B's own beside it, one library; a file already in
  A's part comes back as the one there, saying so, unless ingested again (into B's).
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError, test_media  # noqa: E402


class _None:
    answer = None


ctl_none = _None()


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def socket_dir():
    """A short folder for the check's sockets: a socket's path holds at most 107 bytes."""
    base = os.environ.get("XDG_RUNTIME_DIR") or ("/tmp" if os.name != "nt" else tempfile.gettempdir())
    d = os.path.join(base, f"eb-locks-{os.getpid()}")
    os.makedirs(d, exist_ok=True)
    return d


SHARED = False  # --shared: the projects folder stands in for a NAS


def shared_library(c, d, A, B):
    """A library part on the share, ingested into by A: B, another machine, sees the file
    come once A publishes its copy; B's own ingests go into a part of its own."""
    lib = os.path.join(d, "projects", "Shared library")
    src = test_media("m7i/src")
    A.ingest(lib, [os.path.join(test_media("m7i/src"), "tone.mov")], transcribe=False)
    t0 = time.perf_counter()
    while not A.list_media(lib) and time.perf_counter() - t0 < 60:
        time.sleep(0.2)
    c.expect(len(A.list_media(lib)) == 1, "A ingested a file into a library on the share")
    t0 = time.perf_counter()
    while not (os.path.exists(os.path.join(lib, "catalog.db")) and B.list_media(lib)) and time.perf_counter() - t0 < 15:
        time.sleep(0.2)
    seen = time.perf_counter() - t0
    c.expect(len(B.list_media(lib)) == 1, f"B, another machine, sees it once A publishes ({seen:.1f} s; within 5 s of the last change)")
    def finish(e, job):
        t0 = time.perf_counter()  # till the job is over, however it ends
        while time.perf_counter() - t0 < 60:
            j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
            if j is None or j.state not in ("queued", "running"):
                return j
            time.sleep(0.2)
        return None

    job = B.ingest(lib, [os.path.join(src, "claps.mov")], transcribe=False)[0]
    j = finish(B, job)
    ours = job["library"]
    c.expect(j is not None and j.state == "done" and ours != lib and os.path.dirname(ours) == os.path.dirname(lib) and len(A.list_media(lib)) == 1,
             f"B ingesting into A's part makes a part of B's own beside it ({os.path.basename(ours)}: {j.state if j else None}), A's left with its one")
    same = [p["library"] for p in B.libraries() if p["path"] in (lib, ours)]
    c.expect(len(same) == 2 and len(set(same)) == 1, f"the two parts are one library ({same})")
    time.sleep(6)  # B's part published
    c.expect(len(A.list_media(ours)) == 1, "A sees B's part and its file")

    again = B.ingest(lib, [os.path.join(src, "tone.mov")], transcribe=False)[0]
    c.expect(again["state"] == "done" and again["library"] == lib and "already in Shared library" in again["note"] and again["key"],
             f"a file already in A's part comes back as the one there, saying where ({again['state']}: {again['note']})")
    fresh = B.ingest(lib, [os.path.join(src, "tone.mov")], transcribe=False, again=True)[0]
    j = finish(B, fresh)
    c.expect(fresh["library"] == ours and j is not None and j.state == "done", f"ingested again, it goes into B's own part ({j.state if j else None})")
    c.expect(len(A.list_media(lib)) == 1, "A's part still has only its own")


def start(d, name):
    """An engine of the check's own, as machine `name`."""
    config, sock = os.path.join(d, f"config-{name}"), os.path.join(socket_dir(), f"{name}.sock")
    os.makedirs(config, exist_ok=True)
    env = {**os.environ, "EDITBRAIN_CONFIG": config, "EDITBRAIN_SOCKET": sock, "EDITBRAIN_LOCK_BEAT_S": "1", "EDITBRAIN_LOCK_STALE_S": "3",
           "EDITBRAIN_IDLE_MINUTE_S": "1"}
    if SHARED:  # each machine with a cache of its own
        env.update(EDITBRAIN_SHARED_ROOTS=os.path.join(d, "projects"), EDITBRAIN_CACHE=os.path.join(d, f"cache-{name}"))
    p = subprocess.Popen([os.path.join(ROOT, "target/release/editbrain-engine")], cwd=ROOT, env=env, stdout=open(os.path.join(d, f"engine-{name}.log"), "a", encoding="utf-8"),
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(100):
        try:
            e = Engine(sock)
        except OSError:
            time.sleep(0.1)
            continue
        # Ingest only: transcribing and finding faces (on unless set off) are not what is checked.
        e.set_preference("ingest.transcribe", False)
        e.set_preference("faces.on_ingest", False)
        return p, e
    raise RuntimeError(f"engine {name} did not start")


def until(f, secs, step=0.1):
    t0 = time.time()
    while time.time() - t0 < secs:
        v = f()
        if v:
            return v, time.time() - t0
        time.sleep(step)
    return None, time.time() - t0


def shell_part(c, d, A, path, procs):
    """A shell on a third engine, C, in the project A works in."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6 import QtWidgets

    from editbrain_shell import actions as AC
    from editbrain_shell import layout as L
    from editbrain_shell import settings as ST
    from editbrain_shell import sharing as SH
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    pc, C = start(d, "c")
    procs.append(pc)
    C.set_user_name("Check C")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def wait(f, secs=4):
        t0 = time.time()
        while time.time() - t0 < secs:
            settle(0.1)
            v = f()
            if v:
                return v
        return f()

    A.open_project(path)
    clip = A.add_object("editbrain.clip", {"editbrain.name": "Shot 1"})
    reel = A.add_sequence("Reel 9")
    bin_ = A.add_object("editbrain.bin", {"editbrain.name": "Rushes", "editbrain.contents": [clip, reel]})
    C.set_preference("shell.layout", L.default())
    sh = Shell(C)
    settle(1.0)
    said = []
    real_say = sh.say
    sh.say = lambda t: (said.append(t), real_say(t))
    ctx = AC.Context(sh, None)
    try:
        AC.ACTIONS["project.open"].fn(ctx, path=path)
        hs = SH.holds(sh)
        c.expect(wait(lambda: hs.state(bin_) == "locked" and hs.state(reel) == "locked"), f"C's shell: A's bin and sequence are red ({hs.held})")
        c.expect("(read-only)" not in sh.windows[0].windowTitle(), f"the project itself isn't read-only ({sh.windows[0].windowTitle()})")
        tree = next(h.instance for pid, h in sh.widgets.items() if h.panel["kind"] == "bins")
        tree.reload()
        settle(0.2)
        tip = tree.items[bin_].toolTip(0)
        c.expect("open by Check A" in tip and "ask Check A" in tip, f"hovering the bin says who has it ({tip!r})")
        tree.open_bin(bin_)
        b = wait(lambda: getattr(sh.widgets.get(f"bin-{bin_}"), "instance", None))
        c.expect(b is not None and b.banner.isVisible() and "open by Check A" in b.banner.label.text() and b.banner.buttons[0].text() == "Ask Check A for it",
                 f"opened, it says A has it, offering Ask ({b.banner.label.text() if b else None!r})")
        c.expect(hs.state(bin_) == "locked" and b.locked_why() == "Check A has Rushes", "it stays A's, its changes grayed naming A")
        src = test_media("m7i/src")
        jobs = C.ingest(os.path.join(d, "c library"), [os.path.join(src, "tone.mov"), os.path.join(src, "claps.mov")], transcribe=False, faces=False, bin_id=bin_)

        def new_bins():
            return [o for o in C.objects() if o["kind"] == "editbrain.bin" and o["props"].get("editbrain.name", "").startswith("Rushes ingest ")]
        wait(lambda: sum(len(o["props"].get("editbrain.contents") or []) for o in new_bins()) == 2, 120)
        mine = new_bins()
        shots = [o["props"].get("editbrain.name") for o in C.objects(ids=mine[0]["props"].get("editbrain.contents") or [])] if mine else []
        notes = [j.note for j in C.status().ingest if (j.library, j.job) in [(x["library"], x["job"]) for x in jobs]]
        c.expect(len(mine) == 1 and sorted(shots) == ["claps", "tone"] and wait(lambda: hs.state(mine[0]["id"]) == "yours")
                 and C.object(bin_)["props"].get("editbrain.contents") == [clip, reel] and all("a new bin of yours" in n and "Rushes is open by Check A" in n for n in notes),
                 f"files ingested into A's bin: their clips go into one new bin of C's, held by C, Rushes left as it was, the jobs' notes saying so ({[(o['props'].get('editbrain.name'), hs.state(o['id'])) for o in mine]}, {shots}, {notes})")
        row = next(r for r in b.model.rows if r["id"] == reel)
        b.load_row(row)
        src = wait(lambda: any(m.monitor == 2 and m.sequence == reel for m in C.status().monitors))
        c.expect(bool(src) and not any(m.monitor == 1 and m.sequence == reel for m in C.status().monitors), "A's sequence loads into the source monitor, never the record")
        print("== duplicate into a bin of mine")
        copy = SH.duplicate_into(ctx, reel, "Reel 9 (C)", 0)
        mine = wait(lambda: hs.state(copy) == "yours")
        c.expect(bool(mine), "the copy is C's, green")
        holder = next(o["id"] for o in C.objects(kinds=["editbrain.bin"]) if copy in o["props"].get("editbrain.contents", []))
        c.expect(hs.state(holder) == "yours" and wait(lambda: sh.monitor_states["record"].sequence == copy), "in a new bin of C's, and in the record monitor")
        fam = {s["id"]: s for s in C.project()["sequences"]}
        c.expect(fam[copy]["props"].get("editbrain.family") == fam[reel]["props"].get("editbrain.family"), "the same family of versions")
        print("== asked for it")
        until(lambda: any(h.id == holder and not h.ours for h in A.status().holds), 3)
        A.ask_for(holder)
        n = wait(lambda: hs.notice is not None and hs.notice.isVisible() and "would like" in hs.notice.label.text() and hs.notice)
        c.expect(bool(n) and n.label.text() == f"Check A would like Reel 9 (C) bin" and n.buttons[0].text() == "Give it", f"C is asked, with Give it ({n and n.label.text()!r})")
        if n:
            n.buttons[0].click()
        got, _ = until(lambda: any(h.id == holder and h.ours for h in A.status().holds), 3)
        c.expect(bool(got), "given, A has it")
        print("== it comes free")
        A.let_go(bin_)
        freed = wait(lambda: b.banner.isVisible() and "closed Rushes" in b.banner.label.text())
        c.expect(bool(freed) and b.banner.buttons[0].text() == "Open for editing", f"A closes Rushes: it says so, offering Open for editing ({b.banner.label.text()!r})")
        b.banner.buttons[0].click()
        c.expect(wait(lambda: hs.state(bin_) == "yours" and not b.banner.isVisible()), "clicked, it's C's, green")
        print("== idle release, told")
        A.set_idle_release(True, 45)
        told = wait(lambda: "Check A set idle release to 45 minutes" in said)
        c.expect(bool(told), f"A sets idle release: C is told who ({said[-3:]})")
        row = next(r for r in ST.settings() if r.title == "Give up locks after")
        c.expect(row.value(ctx) == 45 and row.area == "Project", "Settings ▸ Project says 45 minutes")
        names = {n for q, n in sh.menu_items if top_menu(q) == "&Bin"}
        c.expect({"sharing.open_for_editing", "sharing.ask", "sharing.take_over", "sharing.duplicate_mine"} <= names, "the Bin menu (Sharing) has Open for editing, Ask, Take over and Duplicate into a bin of mine")
        c.expect("project.people" in {n for q, n in sh.menu_items if top_menu(q) == "&File"}, "File has People…")
        print("== the owner, in Settings")
        maker = A.people()["owner"]["name"]
        mine = next(p for p in C.projects()["projects"] if p["path"] == A.project()["path"])
        c.expect(maker == "Check A" and mine["owner"] == "Check A", f"whoever made it owns it, GetPeople and GetProjects say ({maker}, {mine['owner']})")
        row = next(r for r in ST.settings() if r.title == "Owner")
        c.expect(row.area == "Project" and row.value(ctx) == "Check A", f"Settings ▸ Project says who owns it ({row.value(ctx)!r})")
        sh.answers = ["not the password"]
        try:
            row.set(ctx, "Check C")
            why = ""
        except Exception as ex:  # noqa: BLE001
            why = str(ex)
        c.expect("Check A" in why and row.value(ctx) == "Check A", f"C, not its owner, with a wrong password: refused, naming A ({why!r})")
        A.set_project_owner("Check C")
        c.expect(wait(lambda: row.value(ctx) == "Check C"), f"A hands it to C: Settings says so ({row.value(ctx)!r})")
        sh.answers = [None]
        row.set(ctx, "Check A")
        c.expect(row.value(ctx) == "Check C", "C, its owner now, asked before handing it on and canceling: nothing changes")
        sh.answers = ["yes"]
        row.set(ctx, "Check A")
        c.expect(row.value(ctx) == "Check A" and "Check A owns" in said[-1] and wait(lambda: A.people()["owner"]["name"] == "Check A"),
                 f"saying yes, it is A's again ({said[-1]!r})")
    finally:
        sh.quit()
        settle(0.2)
    C.close_project()
    C.stop_engine()



def top_menu(q):
    """The menu bar menu an entry is in, through its submenus ("&Bin")."""
    m = q.parent()
    while m.parent() is not None and m.parent().inherits("QMenu"):
        m = m.parent()
    return m.title()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")  # the suite's engine: not used
    ap.add_argument("--shared", action="store_true", help="the project on a stand-in for shared storage")
    a = ap.parse_args()
    global SHARED
    SHARED = a.shared
    if SHARED:  # the shell's own reading too
        os.environ.update(EDITBRAIN_SHARED_ROOTS=os.path.join(os.path.abspath(a.dir), "projects"), EDITBRAIN_CACHE=os.path.join(os.path.abspath(a.dir), "cache-c"))
    c = Check()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "projects"))
    path = os.path.join(d, "projects", "Shared.ebp")
    procs = []
    try:
        pa, A = start(d, "a")
        pb, B = start(d, "b")
        procs += [pa, pb]

        def refused(what, f):
            try:
                f()
                c.expect(False, f"{what} refused")
                return ""
            except EngineError as ex:
                c.expect(True, f"{what} refused ({ex})")
                return str(ex)

        print("== who you are")
        for bad in ("", "a\nb"):
            refused(f"the name {bad!r}", lambda bad=bad: A.set_user_name(bad))
        A.set_user_name("Check A")
        B.set_user_name("Check B")
        c.expect(A.status().user == "Check A" and B.status().user == "Check B", "status says each")
        locks = os.path.join(d, "projects", "Shared Bins", "Locks")
        files = lambda: sorted(os.listdir(locks)) if os.path.isdir(locks) else []

        if SHARED:
            print("== a new media location on a share")
            share, own = os.path.join(d, "projects", "camera files"), os.path.join(d, "own drive")
            os.makedirs(share)
            os.makedirs(own)
            ro = lambda: set(A.status().read_only_locations)
            A.set_media_location("check_share", share, read_only=None)
            A.set_media_location("check_own", own, read_only=None)
            c.expect("check_share" in ro() and "check_own" not in ro(), f"not said: one on a share with no library in it is read-only, one on this machine's drive is not ({sorted(ro())})")
            A.set_media_location("check_share", share, read_only=False)
            c.expect("check_share" not in ro(), "said to be written to: it is")
            A.set_media_location("check_share", share, read_only=None)
            c.expect("check_share" not in ro(), "not said, of a location there already: as it was")
            A.set_media_location("check_share", "")
            A.set_media_location("check_own", "")
            # One a library is kept in is the engine's own to write to.
            os.makedirs(os.path.join(share, "films", "MyFilm-abc123"))
            open(os.path.join(share, "films", "MyFilm-abc123", "catalog.db"), "wb").close()
            A.set_media_location("check_share", share, read_only=None)
            c.expect("check_share" not in ro(), "not said, with a library kept inside it: not read-only")
            A.set_media_location("check_share", "")
            shutil.rmtree(os.path.join(share, "films"))

        print("== A opens it")
        A.open_project(path)
        here = [json.load(open(os.path.join(locks, f), encoding="utf-8")) for f in files() if f.startswith("open-")]
        c.expect([(h["user"], h["pid"]) for h in here] == [("Check A", pa.pid)], f"Locks/open-… names A ({files()})")
        ppl = A.people()
        c.expect([(p["user"], p["holding"], p["me"]) for p in ppl["people"]] == [("Check A", True, True)], f"its people: A, working in it ({ppl['people']})")

        print("== B opens it too")
        B.open_project(path)
        c.expect(not B.status().project_lock.read_only, "for editing")
        both, secs = until(lambda: len(A.status().working) == 2 and len(B.status().working) == 2, 3)
        c.expect(bool(both), f"each sees both working ({secs:.1f} s)")
        w = B.status().working
        c.expect(w[0].me and w[0].user == "Check B" and w[1].user == "Check A" and not w[1].stale, f"B first, then A ({[(x.user, x.me) for x in w]})")
        refused("renaming it", lambda: B.rename_project(path, os.path.join(d, "projects", "Moved.ebp")))
        refused("moving it to the Trash", lambda: B.trash_project(path))

        print("== A makes a bin with a clip and a sequence")
        clip = A.add_object("editbrain.clip", {"editbrain.name": "Take 1"})
        reel = A.add_sequence("Reel 1")
        A.add_track(reel, "video", "V9")
        dailies = A.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": [clip, reel]})
        held = lambda e: {h.id: (h.user, h.ours, h.stale) for h in e.status().holds}
        c.expect(held(A).get(dailies) == ("Check A", True, False) and held(A).get(reel) == ("Check A", True, False), f"A holds both, the edits took them ({held(A)})")
        seen, secs = until(lambda: any(o["id"] == clip for o in B.objects(ids=[clip])) and held(B).get(dailies) == ("Check A", False, False), 3)
        c.expect(bool(seen), f"B reads them back, A holding them, in {secs:.1f} s ({held(B)})")

        print("== what A holds, B can't change")
        why = refused("B renaming the clip", lambda: B.set_property(clip, "editbrain.name", "Mine"))
        c.expect("Dailies" in why and "Check A" in why, "naming the bin and A")
        why = refused("B adding a track to A's sequence", lambda: B.add_track(reel, "video", "V1"))
        c.expect("Reel 1" in why and "Check A" in why, "naming the sequence and A")
        refused("B holding the bin", lambda: B.hold(dailies))
        refused("B renaming A's bin", lambda: B.set_property(dailies, "editbrain.name", "Not yours"))
        selects = B.add_object("editbrain.bin", {"editbrain.name": "Selects", "editbrain.contents": []})
        c.expect(held(B).get(selects) == ("Check B", True, False), "B's own new bin is B's")
        seen, secs = until(lambda: held(A).get(selects) == ("Check B", False, False), 3)
        c.expect(bool(seen), f"A sees it, B's ({secs:.1f} s)")

        print("== asking for it")
        mine = lambda e, i: next((a for a in e.status().asks if a.id == i and a.mine), None)
        theirs = lambda e, i: next((a for a in e.status().asks if a.id == i and not a.mine), None)
        refused("asking for what nobody else holds", lambda: B.ask_for(selects))
        B.ask_for(dailies)
        got, secs = until(lambda: theirs(A, dailies), 3)
        c.expect(got is not None and got.user == "Check B" and got.name == "Dailies", f"A is asked, by B, for Dailies ({secs:.1f} s)")
        A.answer_ask(dailies, got.machine_id, got.pid, give=False)
        kept, secs = until(lambda: (mine(B, dailies) or ctl_none).answer == "kept", 3)
        c.expect(bool(kept), f"A keeps it: B is told ({secs:.1f} s)")
        c.expect(theirs(A, dailies) is None, "and A is asked no more")
        B.ask_for(dailies)
        got, _ = until(lambda: theirs(A, dailies), 3)
        A.answer_ask(dailies, got.machine_id, got.pid, give=True)
        given, secs = until(lambda: held(B).get(dailies) == ("Check B", True, False), 3)
        c.expect(bool(given) and mine(B, dailies).answer == "given", f"A gives it: B holds it at once ({secs:.1f} s)")
        B.set_property(clip, "editbrain.name", "Take 1 (B)")
        c.expect(B.objects(ids=[clip])[0]["props"]["editbrain.name"] == "Take 1 (B)", "and B renames the clip")
        until(lambda: held(A).get(dailies) == ("Check B", False, False), 3)
        why = refused("A changing it now", lambda: A.set_property(clip, "editbrain.colour", "red"))
        c.expect("Check B" in why, "naming B")
        # A's last step made the bin, B's now: undo skips it for the one before, A's track
        # on its own sequence, saying so; redo brings the track back.
        tracks = lambda: [t["name"] for t in A.timeline(reel)["tracks"]]
        said = A.undo()
        c.expect(said.startswith("new track V9") and "skipping" in said and "Check B" in said and "V9" not in tracks(),
                 f"A's undo skips making the bin, B's now, and takes back the track ({said!r}, {tracks()})")
        A.redo()
        c.expect("V9" in tracks(), f"redo brings the track back ({tracks()})")
        # Redone, the track is the last step again, undone as any; under it the bin, and
        # under that only what the bin lists: refused, naming B. Redo puts the track back.
        A.undo()
        why = refused("A undoing making it", A.undo)
        c.expect("Check B" in why, "naming B")
        A.redo()

        print("== letting go")
        A.let_go(reel)
        free, secs = until(lambda: reel not in held(B), 3)
        c.expect(bool(free), f"A lets go of the sequence: free for B ({secs:.1f} s)")
        B.add_track(reel, "video", "V1")
        c.expect(held(B).get(reel) == ("Check B", True, False), "B's edit to it takes it")

        print("== an ask with no answer")
        until(lambda: held(A).get(reel) == ("Check B", False, False), 3)
        A.ask_for(reel)
        given, secs = until(lambda: held(A).get(reel) == ("Check A", True, False), 10)
        c.expect(bool(given), f"B idle, no answer: given to A by itself ({secs:.1f} s, 3 minutes waiting and 1 idle)")
        A.let_go(reel)

        print("== idle release")
        A.set_idle_release(True, 2)
        ir, secs = until(lambda: (B.status().idle_release.minutes, B.status().idle_release.by) == (2, "Check A"), 3)
        c.expect(bool(ir) and B.status().idle_release.on, f"A sets it to 2 minutes: B's status says so, by A ({secs:.1f} s)")
        B.hold(dailies)
        pick = B.add_object("editbrain.clip", {"editbrain.name": "Pick"})
        B.set_property(selects, "editbrain.contents", [pick])
        c.expect(held(B).get(selects) == ("Check B", True, False) and held(B).get(dailies) == ("Check B", True, False), "B holds Selects and Dailies")
        let, secs = until(lambda: B.status().idle and selects not in held(B) and dailies not in held(B), 6)
        c.expect(bool(let), f"nothing sent for 2 minutes: B let go of everything ({secs:.1f} s)")
        B.set_property(pick, "editbrain.name", "Pick (back)")
        c.expect(held(B).get(selects) == ("Check B", True, False) and not B.status().idle, "the next change takes it back")
        A.set_idle_release(False, 2)
        # B follows the setting as it reads A's write: until it has, it would let go again
        # (of Dailies, held next) on being idle, and its holds not be there to go stale.
        off, secs = until(lambda: not B.status().idle_release.on, 5)
        c.expect(bool(off), f"A turns it off: B's status says so ({secs:.1f} s)")
        B.hold(dailies)

        if SHARED:
            print("== a library on the share")
            shared_library(c, d, A, B)

        print("== B's engine stops dead")
        bm = next(w for w in A.status().working if not w.me)
        pb.kill()  # SIGKILL, or on Windows TerminateProcess
        pb.wait()
        stale, secs = until(lambda: held(A).get(dailies) == ("Check B", False, True), 6)
        c.expect(bool(stale), f"A sees B's holds stale in {secs:.1f} s")
        refused("A holding it without take_over", lambda: A.hold(dailies))
        A.hold(dailies, take_over=True)
        c.expect(held(A).get(dailies) == ("Check A", True, False), "with it, A holds it")
        A.set_property(clip, "editbrain.colour", "blue")
        n = A.free_project_lock(machine_id=bm.machine_id, pid=bm.pid)
        c.expect(selects not in held(A) and not any(w.user == "Check B" for w in A.status().working), f"FreeProjectLock frees the rest ({n.created})")
        c.expect([w["user"] for w in A.people()["working"]] == ["Check A"], "GetPeople: A alone working")

        print("== people")
        b = next(p for p in A.people()["people"] if p["user"] == "Check B")
        me = next(p for p in A.people()["people"] if p["me"])
        refused("taking off whoever has it open", lambda: A.remove_person(me["machine_id"], me["user"]))
        A.remove_person(b["machine_id"], b["user"])
        c.expect([p["user"] for p in A.people()["people"]] == ["Check A"], "anyone else taken off")

        print("== the shell (offscreen)")
        shell_part(c, d, A, path, procs)

        if SHARED:
            live = [n for _, _, fs in os.walk(os.path.join(d, "projects")) for n in fs if n.endswith(("-wal", "-shm", "-journal"))]
            c.expect(not live, f"on shared storage, no database was ever live there ({live})")
            caches = [n for n in os.listdir(d) if n.startswith("cache-")]
            c.expect(len(caches) >= 2, f"each machine worked on copies of its own ({caches})")

        print("== stopping")
        A.stop_engine()
        pa.wait(timeout=10)
        left = [f for f in files() if f.endswith(".lock") and json.load(open(os.path.join(locks, f), encoding="utf-8")).get("pid") == pa.pid]
        c.expect(not left, f"StopEngine leaves no lock of A's ({left})")
    finally:
        for p in procs:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
        if c.fails or sys.exc_info()[0] is not None:  # each engine's log is in it (kept too when the check stopped on an error)
            print(f"left for reading: {d}")
        else:
            shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(socket_dir(), ignore_errors=True)
    print(f"Working together check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
