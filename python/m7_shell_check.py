"""M7 step 10 check, docking and layouts: the shell (python/editbrain_shell) builds what a
layout says, keeps it in the engine, and comes back as it was left.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_shell_check.py --dir /tmp/m7h [--part model|shell|keys|panels|resize|screens|all] [--scale 150]

- model: moving panels (into a group, beside one on each side, splitting a group,
  onto its own group, to a page, to a window), closing a window and tidying, on the
  layout data alone.
- shell: started with nothing saved it builds Avid's composer layout. A layout set in
  the engine (as a script would: two windows, pages, a group of two, a bin as a page of
  its own) is built exactly. With the record monitor playing, switching pages and
  named layouts lets the engine go and takes it back, with no GPU device lost, the
  sound clean and the playhead keeping time (nothing late, with the screen on). The
  shell and the engine are restarted and it all comes back as it was left, dividers,
  tabs, pages, windows and places included.
- keys: the shell in this process, keys sent as Qt sends them. Clicking a monitor
  makes it active (the timeline, record) and marks its group. Avid's keys: space plays
  and stops, L twice is 2x, K stops, a held L does not keep speeding up but a held
  arrow keeps stepping; with K held (the engine's own way, through KeyInput) a tap of
  L or J steps a frame and holding one plays slowly until it is let go; I and O mark the source clip and the record sequence; V
  splices in by three points and leaves the playhead after it, B overwrites, Ctrl+Z
  undoes it, X extracts and Z lifts the record marks' range (with a track's selector off,
  Z lifts and V splices on the others only), A and S go to the edits.
  Under each monitor its bar shows the marks (set by key or by a script) and the
  playhead as it plays, with timecode from the clip's own; clicking the bar seeks.
  A keymap set by a script is used at once and its keys show in the menus. Ctrl+K
  opens the palette; typed words find an action and Enter runs it. A key to its
  command and back takes a few milliseconds.
- panels: the shell in this process with a panel kind from a file of the check's own
  in a folder named by the "shell.panel_paths" preference, beside the monitors while
  record plays. It is built, sent the engine's events, and its action runs from the
  key its kind binds. The file edited, the panel is rebuilt in place within a second
  with its state carried, the record monitor playing on untouched. Broken (a syntax
  error, then an error in its event handler), it shows the error in its place while
  the monitors and keys carry on, and mended it comes back; its Reload button loads it
  again. Its own settings (ctx.set_args) come back with the layout in a new shell. A
  theme set as a preference recolors the interface and reaches the panel, a wrong one
  is refused saying why and the one in use kept, a theme file is used and an edit to
  it shows at once. The checker passes the panel's file and fails a bad one, saying
  what is wrong. Window ▸ Other panels ▸ Plugin panels lists the file's panel and no
  built-in one, the palette has it, and choosing it opens it again once closed.
- resize: nothing the user does resizes a monitor while it plays, as each resize of a
  window the engine presents into holds up the interface. Stopped, a divider drag
  blanks the monitors (the engine let go of them at once) and is smooth, and on the
  drop the picture is back at the new size. Playing, a divider dragged does not move
  and a tip at the mouse says to stop play, gone after 2 s; the window is held at its
  real size (the window manager asked to resize it does not, and play starting moves
  it not a pixel, run at 150% too, where Qt's pixels are not whole real ones and a
  hold a pixel off stalled the pictures each time); a panel's tab does not drag,
  full screen is refused, a layout set by a script waits until play stops; play
  carries on throughout with the picture shown.
- screens (with the screen on): the screen is split in two with xrandr --setmonitor
  so the shell sees two screens; a window on each comes back on its own screen after a
  restart, and the split is taken away after.
The camera file from scripts/m7_sound_media.sh.
"""

import argparse
import atexit
import faulthandler
import gc
import json
import os
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# Shells here, in this process or started from it, have nobody to answer a question:
# one put is canceled and fails the check (editbrain_shell.shell.unanswered_guard).
os.environ["EDITBRAIN_CHECK"] = "1"
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, load, grabbed, action_key  # noqa: E402
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
LIBRARIES = test_media("m7h")
F = 705_600_000 * 1001 // 24000
LAYOUT = "shell.layout"


class Check:
    def __init__(self):
        self.failures = []
        # Where it is, every 15 minutes, once a check runs that long: stop_engine took
        # 30 minutes once in a whole Windows run (7 s alone), with nothing to say where.
        faulthandler.dump_traceback_later(900, repeat=True)

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            self.failures.append(what)


def awake():
    """Whether the screen is on and unlocked: otherwise the driver throttles windows."""
    from check_media import asleep
    return not asleep()


def shape(layout):
    """What a layout holds, without sizes and places."""
    return [(w["state"], w["page"], [L.page_title(p) for p in w["pages"]],
             [[([t["id"] for t in g["tabs"]], g["current"]) for _, g in L.groups(p["root"])] for p in w["pages"]])
            for w in layout["windows"]]


def sizes(layout):
    out = []

    def walk(n):
        if "split" in n:
            out.append(tuple(n["sizes"]))
            for c in n["children"]:
                walk(c)
    for w in layout["windows"]:
        for p in w["pages"]:
            walk(p["root"])
    return out


def same(a, b, slack=2):
    """Same shape, and sizes and places within `slack` pixels."""
    if shape(a) != shape(b) or len(sizes(a)) != len(sizes(b)):
        return False
    near = lambda x, y: len(x) == len(y) and all(abs(p - q) <= slack for p, q in zip(x, y))
    return (all(near(x, y) for x, y in zip(sizes(a), sizes(b)))
            and all(near(w["geometry"], v["geometry"]) and w["screen"] == v["screen"] for w, v in zip(a["windows"], b["windows"])))


# The layout data.

def model_part(c):
    d = L.default()
    c.expect(L.check(d) == "" and [p["id"] for p in L.panels(d)] == ["bins", "source", "record", "monitor_buttons", "timeline"],
             "the default is Avid's composer: bins (in their stack, for the tools), source, record and their buttons, timeline")
    d = L.close_panel(L.close_panel(d, "projects"), "monitor_buttons")  # moves are checked with a panel alone in each group
    a = L.move(d, "bins", {"next_to": "timeline", "zone": "center"})
    c.expect(shape(a)[0][3] == [[(["source"], 0), (["record"], 0), (["timeline", "bins"], 1)]],
             "a panel dropped on a group joins it as the tab showing, and the split it left closes up")
    for zone, want in (("left", ["source", "record"]), ("right", ["record", "source"])):
        b = L.move(d, "source", {"next_to": "record", "zone": zone})
        top = b["windows"][0]["pages"][0]["root"]["children"][0]
        c.expect([g["tabs"][0]["id"] for g in top["children"][1:]] == want and len(top["children"]) == 3,
                 f"dropped {zone} of a group in a split the same way, it joins that split ({want})")
    b = L.move(d, "source", {"next_to": "record", "zone": "bottom"})
    top = b["windows"][0]["pages"][0]["root"]["children"][0]
    c.expect(top["children"][1].get("split") == "v" and [g["tabs"][0]["id"] for g in top["children"][1]["children"]] == ["record", "source"],
             "dropped below a group, the group splits the other way")
    g = L.move(d, "bins", {"next_to": "record", "zone": "center"})
    g2 = L.move(g, "bins", {"next_to": "bins", "zone": "right"})
    top = g2["windows"][0]["pages"][0]["root"]["children"][0]
    c.expect([[t["id"] for t in n["tabs"]] for n in top["children"]] == [["source"], ["record"], ["bins"]],
             "a tab dragged beside its own group splits off")
    c.expect(L.move(d, "record", {"next_to": "record", "zone": "left"}) == d and L.move(d, "record", {"next_to": "record", "zone": "center"}) == d,
             "a panel alone dropped on its own group changes nothing")
    p = L.move(d, "bins", {"page": 0, "at": 1})
    c.expect([L.page_title(x) for x in p["windows"][0]["pages"]] == ["Edit", "Bins"] and p["windows"][0]["page"] == 1,
             "a panel moved to the page tabs is a page of its own, showing")
    w = L.move(p, "timeline", {"window": "new", "screen": "X", "geometry": [1, 2, 3, 4]})
    c.expect(len(w["windows"]) == 2 and w["windows"][1]["pages"][0]["root"]["tabs"][0]["id"] == "timeline",
             "a panel moved off every window is a window of its own")
    back = L.close_window(w, 1)
    c.expect(len(back["windows"]) == 1 and [L.page_title(x) for x in back["windows"][0]["pages"]] == ["Edit", "Bins", "Timeline"],
             "closing a window moves its pages to the main window: nothing is lost")
    gone = L.move(w, "timeline", {"page": 0})
    c.expect(len(gone["windows"]) == 1, "a window left with nothing in it goes")
    home = L.move_to_page(L.move(d, "bins", {"page": 0, "at": 1}), "bins", 0, 0)
    c.expect(shape(home) == shape(d) and sizes(home)[1][0] == 500,
             "a panel moved to a page goes back beside what it was beside, at its old width")
    mates = L.move(L.move(d, "bins", {"next_to": "record", "zone": "center"}), "bins", {"page": 0})
    mates = L.move_to_page(mates, "bins", 0, 0)
    c.expect(shape(mates)[0][3] == [[(["source"], 0), (["record", "bins"], 1), (["timeline"], 0)]],
             "or back into the group it was a tab in")
    lone = L.move(d, "bins", {"window": "new"})
    lone["windows"][1]["pages"][0]["root"]["tabs"][0].pop("home")
    lone = L.move_to_page(lone, "bins", 0, 0)
    c.expect(lone["windows"][0]["pages"][0]["root"]["children"][0]["tabs"][0]["id"] == "bins" and len(lone["windows"]) == 1,
             "with nowhere it was, it goes down the page's left edge")
    c.expect(L.check({"windows": [{"state": "x"}]}) != "" and "twice" in L.check({"windows": d["windows"] * 2}),
             "a broken layout is refused, saying why")


# The shell.

class ShellProcess:
    def __init__(self, sock, log):
        # Each start of this shell, a new size's too, writes its pid and start here
        # (editbrain_shell/__main__.py), so the shell is found however often it started again.
        self.pids = f"{log}.{id(self)}.pids"
        open(self.pids, "w").close()
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERE, os.path.join(HERE, "editbrain_api")]),
                   EDITBRAIN_CHECK_SHELL_PIDS=self.pids)
        args = [sys.executable, "-m", "editbrain_shell"] + (["--socket", sock] if sock else [])
        self.p = subprocess.Popen(args, env=env, stdout=open(log, "a", encoding="utf-8"), stderr=subprocess.STDOUT, **runtime.new_group())
        # On Windows the shell's processes: a venv's python.exe is a launcher, the shell its
        # child, and starting again at a new size is a new process (runtime.exec_again),
        # started by the one before, which exits. The launchers found by the parent they were
        # started by; the shells themselves by what they wrote (a chain of parents breaks
        # once two in a row have gone between looks).
        self.family = {self.p.pid}
        # Its own session, so a check that dies would leave it running: not if it can help it.
        atexit.register(self.stop)

    def started(self):
        """The shell's own processes, each start of it: those still running, by what each
        wrote (its pid and when it started, so a pid given to another process since isn't
        taken for it)."""
        try:
            with open(self.pids, encoding="utf-8") as f:
                rows = [line.split() for line in f if line.strip()]
        except OSError:
            return set()
        return {int(pid) for pid, at in rows if at != "None" and str(runtime.started_at(int(pid))) == at}

    def running(self):
        """The shell's pids now, the shell started again at a new size followed: on Linux
        the same process (exec), on Windows the processes it started. [] once it's gone."""
        if os.name != "nt":
            return [self.p.pid] if self.p.poll() is None else []
        for pid in list(self.family):
            self.family |= runtime.descendants(pid)
        return sorted(p for p in self.family | self.started() if runtime.alive(p))

    def stop(self):
        """As a kill does: saves, lets the engine go (running on), quits. On Windows, which
        has no SIGTERM (it would end the shell unsaved), Ctrl+Break to its group (the shell
        started again at a new size is in it too); without a console to send that through,
        its windows closed, which is Quit: the engine stops too (the runner says so and
        starts it again)."""
        if os.name == "nt" and self.p.poll() is not None and self.running():
            return self.stop_followed()
        if self.p.poll() is None:
            if os.name == "nt":
                try:
                    os.kill(self.p.pid, signal.CTRL_BREAK_EVENT)
                except OSError:
                    runtime.close_windows(self.p.pid)
            else:
                self.p.send_signal(signal.SIGTERM)
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
        # On Windows the shell started again at a new size is a process of its own: one
        # starting as it was asked to quit outlived its first and ran on into the next
        # check, starting again as its settings were put back.
        if os.name == "nt" and self.running():
            self.stop_followed()
        return self.p.returncode

    def stop_followed(self):
        """stop for a shell started again on Windows, not this check's child (its first
        process gone): asked as stop asks, waited for, ended if it won't go. 0 once it
        quit when asked, 1 if it had to be ended."""
        try:
            os.kill(self.p.pid, signal.CTRL_BREAK_EVENT)  # its group, the one it started in
        except OSError:
            for pid in self.running():
                runtime.close_windows(pid)
        t0 = time.time()
        while self.running() and time.time() - t0 < 10:
            time.sleep(0.1)
        left = self.running()
        for pid in left:
            runtime.end_group(pid, force=True)
        return 1 if left else 0


def built(stream, after_set=None, secs=10, quiet=1.5):
    """What the shell saves once it settles: the last layout it saves (not the one this
    check just set) before nothing more comes for `quiet` seconds."""
    t0 = time.time()
    last, at = None, None
    while time.time() - t0 < secs and not (at and time.time() - at > quiet):
        try:
            ev = stream.events.get(timeout=0.1)
        except Exception:  # noqa: BLE001  (queue.Empty)
            continue
        if ev is not None and ev.HasField("preference") and ev.preference.key == LAYOUT and not ev.preference.removed:
            v = json.loads(ev.preference.value_json)
            if after_set is None or json.dumps(v, sort_keys=True) != json.dumps(after_set, sort_keys=True):
                last, at = v, time.time()
    return last


def ours(pid):
    """Whether engine `pid` is this run's: with $EDITBRAIN_SOCKET set (the checks' own
    engine), only the one started with it, never the user's."""
    from check_media import serves
    want = os.environ.get("EDITBRAIN_SOCKET")
    return not want or serves(pid, want)


def restart_engine(dirpath):
    if os.name == "nt":
        return restart_engine_windows(dirpath)
    old = subprocess.run(["pgrep", "-f", "^target/release/editbrain-engine|/editbrain-engine( |$)"], capture_output=True, text=True).stdout.split()
    old = [p for p in old if ours(p)]
    for pid in old:
        os.kill(int(pid), signal.SIGTERM)
    t0 = time.time()
    from check_media import alive
    while time.time() - t0 < 10 and any(alive(p) for p in old):
        time.sleep(0.1)
    subprocess.Popen([os.path.join(ROOT, "target/release/editbrain-engine")], cwd=ROOT, stdout=open(os.path.join(dirpath, "engine.log"), "a", encoding="utf-8"),
                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(100):
        try:
            return Engine()
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("the engine did not come back")


def restart_engine_windows(dirpath):
    """On Windows, where an engine's environment can't be read: the one on this run's
    socket asked to stop, its pipe waited for, and this worktree's started again on it."""
    try:
        Engine().stop_engine()
    except Exception:  # noqa: BLE001  (not running)
        pass
    pipes = "\\\\.\\pipe\\"
    name = runtime.pipe_name(runtime.default_socket())[len(pipes):]
    t0 = time.time()
    while time.time() - t0 < 15 and name in os.listdir(pipes):
        time.sleep(0.1)
    subprocess.Popen([os.path.join(ROOT, "target", "release", "editbrain-engine.exe")], cwd=ROOT, stdout=open(os.path.join(dirpath, "engine.log"), "a", encoding="utf-8"),
                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **runtime.new_group())
    for _ in range(150):
        try:
            e = Engine()
            e.status()
            return e
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("the engine did not come back")


def cut(e, dirpath):
    """A sequence to play: two pieces of the camera file."""
    library = fresh_library(LIBRARIES)
    job = e.ingest(library, [SOURCE])[0]["job"]
    t0 = time.time()
    while time.time() - t0 < 300:
        j = next((j for j in e.status().ingest if j.library == library and j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    path = os.path.join(dirpath, "shell.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("cam", f"{library}#{j.media}")
    seq = e.add_sequence("cut", (24000, 1001))
    e.add_track(seq, "video", "V1")
    e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], 100 * F, 2400 * F, 0)
    return seq, clip


def busy():
    """The layout the shell part builds: the Edit page with record and source as one
    group (record showing) over the timeline, a page holding the bins and a bin, and a
    second window with another timeline."""
    x = L.close_panel(L.default(), "projects")
    x = L.move(x, "source", {"next_to": "record", "zone": "center"})
    x = L.move(x, "bins", {"page": 0, "at": 1})
    x["windows"][0]["pages"][1]["root"]["tabs"].append(L.panel("dailies", "bin", "Dailies", bin=7))
    x["windows"][0]["pages"][1]["title"] = "Dailies and bins"
    x["windows"].append({"screen": "", "geometry": [300, 200, 1500, 800], "state": "normal", "page": 0,
                         "pages": [{"root": L.tabs(L.panel("cut2", "timeline", "Cut 2"))}]})
    w = x["windows"][0]
    w.update(state="normal", geometry=[60, 60, 2600, 1500], page=0)
    w["pages"][0]["root"]["children"][0]["current"] = 0
    # The bins and the bin in one group open apart: the bin beside the tree.
    return L.bins_and_tools(x)


def monitors(e):
    return {m.monitor: m.viewer.window for m in e.status().monitors}


def shell_part(c, e, dirpath, sock):
    log = os.path.join(dirpath, "shell.log")
    e.set_preference(LAYOUT, remove=True)
    e.set_preference("shell.layouts", remove=True)
    s = e.subscribe(topics=["preferences"])
    sh = ShellProcess(sock, log)
    first = built(s)
    c.expect(first is not None and shape(first) == shape(L.default()), "with nothing saved it builds Avid's composer layout")

    # A layout set by a script.
    want = busy()
    screen = first["windows"][0]["screen"]
    for w in want["windows"]:
        w["screen"] = screen
    # Each place as written for a screen at ratio 1, on this one: scaled by its pixel ratio
    # (a Mac's 2) and inside its available area (on_this_screen). The main window is asked
    # where the screen has room for it (the suite's machine); on a smaller one (a laptop's)
    # the shell rightly fits it to the screen, so it is asked for what fits. (Not the first
    # window's place: maximized, what it keeps is the size it goes back to, not the screen's.)
    from check_media import on_this_screen
    if sys.platform == "darwin":
        for w in want["windows"]:
            w["geometry"], note = on_this_screen(w["geometry"], screen, margin=60)
            if note:
                print(f"  (a window's place: {note})")
    else:
        # Off macOS a first window is not maximized, and what it was given is the room there
        # is: a window manager that keeps a bar or a title of its own leaves less than the
        # screen's available area says.
        room = (first["windows"][0].get("geometry") or [0, 0, 0, 0])[2:]
        g = want["windows"][0]["geometry"]
        if room[0] and room[1] and (g[2] > room[0] or g[3] > room[1]):
            want["windows"][0]["geometry"] = [g[0], g[1], min(g[2], room[0] - 2 * g[0]), min(g[3], room[1] - 2 * g[1])]
    e.set_preference(LAYOUT, want)
    got = built(s, want)
    c.expect(got is not None and shape(got) == shape(want), "a layout set in the engine is built: windows, pages, groups and tabs")
    c.expect(got is not None and all(w["geometry"] == v["geometry"] for w, v in zip(got["windows"], want["windows"])),
             f"each window where it was asked: {[w['geometry'] for w in got['windows']] if got else None}"
             f" (asked {[w['geometry'] for w in want['windows']]}; the first window the shell made {first['windows'][0].get('geometry')} on {screen!r})")
    m = monitors(e)
    c.expect(m.get(1, 0) != 0 and m.get(2, 0) == 0, "the record monitor shows; source, a tab behind it, has let the engine go")

    # Playing while pages and layouts change.
    seq, _ = cut(e, dirpath)
    e.set_monitor("record")
    e.play_sequence(seq)
    time.sleep(1)
    e.reset_stats()
    e.play()
    t0, f0 = time.time(), e.status().frame
    resets = e.status().render.device_resets  # the engine's whole life: what came before is not this part's
    named = dict(edit=got, bins=json.loads(json.dumps(got)))
    named["bins"]["windows"][0]["page"] = 1
    e.set_preference("shell.layouts", named)
    switches = 0
    for i in range(12):
        layout = json.loads(json.dumps(got))
        layout["windows"][0]["page"] = i % 2
        if i % 3 == 2:
            layout = named["bins" if i % 2 else "edit"]
        e.set_preference(LAYOUT, layout)
        # Half a second each, as a person would switch; then until it has happened (3 s
        # at most: beside other checks a switch can take longer than the half second).
        time.sleep(0.5)
        t1 = time.time()
        showing = monitors(e).get(1, 0) != 0
        while showing != (i % 2 == 0) and time.time() - t1 < 3:
            time.sleep(0.02)
            showing = monitors(e).get(1, 0) != 0
        switches += showing == (i % 2 == 0)
    played = time.time() - t0
    st = e.status()
    e.pause()
    rate = 24000 / 1001
    moved = st.frame - f0
    c.expect(switches == 12, f"each of 12 page and layout switches showed or hid the record monitor ({switches})")
    c.expect(st.render.device_resets == resets, f"no GPU device lost ({st.render.device_resets - resets})")
    rates = [x.refresh_hz for x in st.viewer.screens if x.refresh_hz > 0]
    c.expect(not rates or any(abs(st.render.display_hz - r) <= 0.02 * r for r in rates),
             f"paced to the screen's refresh after the switches ({st.render.display_hz:.2f} Hz; screens {rates})")
    c.expect(st.audio.starved_frames == 0 and st.audio.xruns == 0, f"the sound played clean (starved {st.audio.starved_frames}, xruns {st.audio.xruns})")
    c.expect(abs(moved - played * rate) < 0.1 * rate, f"the playhead kept time: {moved} frames in {played:.2f} s ({played * rate:.0f} due)")
    if awake():
        pm = st.proxy_maker
        why = (f"; longest tick {st.pacer.max_tick_us} us, proxy maker {'making ' + pm.making if pm.making else 'idle'}"
               f"{' (paused)' if pm.paused else ''}, {len(pm.queued)} queued, {load()}") if st.pacer.late_ticks else ""
        c.expect(st.pacer.late_ticks == 0, f"nothing late while showing ({st.pacer.late_ticks}{why})")
    else:
        print(f"  (screen off: lateness not judged; late {st.pacer.late_ticks})")

    # Left as a person leaves it, then everything restarts.
    left = json.loads(json.dumps(got))
    left["windows"][0]["page"] = 0
    left["windows"][0]["pages"][0]["root"]["sizes"] = [1700, 900]
    e.set_preference(LAYOUT, left)
    left = built(s, left)
    c.expect(sh.stop() == 0, "the shell quits cleanly, letting the engine go")
    c.expect(all(v == 0 for v in monitors(e).values()), "no monitor is left drawing into a closed window")
    e = restart_engine(dirpath)
    s = e.subscribe(topics=["preferences"])
    sh = ShellProcess(sock, log)
    again = built(s)
    c.expect(again is not None and left is not None and same(left, again),
             "after restarting the shell and the engine, it is back as it was left (dividers, tabs, pages, windows, places)")
    if not (again and left and same(left, again)):
        print(f"    left  {shape(left) if left else None} {sizes(left) if left else None}\n    again {shape(again) if again else None} {sizes(again) if again else None}")
    c.expect(e.status().render.device_resets == 0, "and no GPU device was lost")
    sh.stop()
    return e


def keys_part(c, e, dirpath):
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A
    Q, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.time()
        while time.time() - t0 < secs:
            app.processEvents()
            time.sleep(0.01)

    def press(key, mods=M.NoModifier, to=None):
        t0 = time.perf_counter()
        QTest.keyClick(to or sh.windows[0], key, mods)
        took = time.perf_counter() - t0
        settle(0.05)
        return took

    def held(key):
        """A key held down: its first press, then one repeated as a held key repeats."""
        w = sh.windows[0]
        QtWidgets.QApplication.sendEvent(w, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, M.NoModifier, "", True))
        settle(0.05)

    def mon(role):
        return next(m for m in e.status().monitors if m.monitor == {"record": 1, "source": 2}[role])

    def end(seq):
        return max(t["end"] for t in e.timeline(seq, end=-1)["tracks"])

    seq, clip = cut(e, dirpath)
    e.set_preference(LAYOUT, remove=True)
    e.set_preference("shell.keymap", remove=True)
    e.set_monitor("source")
    e.play_clip(clip)
    e.set_monitor("record")
    e.play_sequence(seq)
    sh = Shell(e)
    settle(1.5)
    try:
        # Focus picks the active monitor.
        QTest.mouseClick(sh.widgets["source"], QtCore.Qt.MouseButton.LeftButton)
        settle()
        src_active = e.status().monitor == 2
        bar = sh.widgets["source"].parentWidget().parentWidget().tabBar()
        QTest.mouseClick(sh.widgets["timeline"], QtCore.Qt.MouseButton.LeftButton)
        settle()
        c.expect(src_active and e.status().monitor == 1 and bar.property("focused") is False,
                 "clicking the source monitor makes it active; clicking the timeline makes record active and moves the focus mark")

        # Transport.
        e.seek_frame(200)
        press(Q.Key_Space)
        settle(0.5)
        playing = mon("record").playing
        press(Q.Key_Space)
        settle(0.2)
        c.expect(playing and not mon("record").playing, "space plays and space again stops")
        press(Q.Key_L)
        press(Q.Key_L)
        two = e.status().motion_num
        held(Q.Key_L)
        still = e.status().motion_num
        press(Q.Key_K)
        c.expect(two == 2 and still == 2 and e.status().motion_num == 0, f"L twice is 2x ({two}), held it stays there ({still}), K stops")
        settle(0.3)
        f0 = mon("record").frame
        for _ in range(3):
            press(Q.Key_Right)
        held(Q.Key_Right)
        held(Q.Key_Right)
        press(Q.Key_Left)
        settle(0.2)
        c.expect(mon("record").frame == f0 + 4, f"arrows step, a held one keeps stepping ({f0} to {mon('record').frame}, 4 due)")
        w = sh.windows[0]
        f0 = mon("record").frame
        QTest.keyPress(w, Q.Key_K)
        QTest.keyClick(w, Q.Key_L)
        QTest.keyClick(w, Q.Key_L)
        QTest.keyClick(w, Q.Key_J)
        settle(0.2)
        taps = mon("record").frame - f0
        QTest.keyPress(w, Q.Key_J)
        held(Q.Key_J)
        settle(0.8)
        st = e.status()
        slow = (st.motion_num, st.motion_den)
        QTest.keyRelease(w, Q.Key_J)
        settle(0.2)
        stopped = e.status().motion_num == 0
        f1 = mon("record").frame
        QTest.keyPress(w, Q.Key_L)
        held(Q.Key_L)
        settle(0.4)
        QTest.keyRelease(w, Q.Key_K)  # letting go of K stops it too
        settle(0.2)
        QTest.keyRelease(w, Q.Key_L)
        c.expect(taps == 1 and slow == (-1, 4) and stopped and e.status().motion_num == 0 and mon("record").frame > f1,
                 f"with K held: L, L, J tapped step +1 ({taps:+d}); J held plays at {slow[0]}/{slow[1]} until let go; L held plays on until K is let go")
        times = []
        for _ in range(20):
            times.append(press(Q.Key_K))
        times.sort()
        c.expect(times[10] < 0.003, f"a key to its command and back: median {times[10] * 1e3:.2f} ms, slowest {times[-1] * 1e3:.2f} ms")

        # Marks and three-point edits.
        QTest.mouseClick(sh.widgets["source"], QtCore.Qt.MouseButton.LeftButton)
        e.seek_frame(200)
        settle(0.1)
        press(Q.Key_I)
        e.seek_frame(247)
        settle(0.1)
        press(Q.Key_O)
        c.expect(e.marks(clip) == (200 * F, 248 * F), f"I and O mark the source clip, the out after its frame ({e.marks(clip)})")
        settle(0.3)
        src = sh.monitor_states["source"]
        c.expect(src.target == clip and src.marks() == (200, 248) and src.timecode(0) == "01:00:01:00" and src.timecode(247) == "01:00:11:07",
                 f"the source bar has the marks ({src.marks()}) and the clip's own timecode ({src.timecode(0)} at its start)")
        QTest.mouseClick(sh.widgets["record"], QtCore.Qt.MouseButton.LeftButton)
        e.seek_frame(48)
        settle(0.1)
        before = end(seq)
        press(Q.Key_V)
        settle(0.2)
        c.expect(end(seq) == before + 48 * F and mon("record").frame == 96 and e.marks(seq) == (None, None),
                 f"V splices the 48 marked frames in at the playhead, then the playhead is after them ({mon('record').frame}) and the record marks clear")
        items = e.timeline(seq)["tracks"]
        press(Q.Key_B)
        changed = e.timeline(seq)["tracks"] != items
        press(Q.Key_Z, M.ControlModifier)
        c.expect(changed and e.timeline(seq)["tracks"] == items, "B overwrites and Ctrl+Z takes it back")
        for f, k in ((10, Q.Key_I), (19, Q.Key_O)):
            e.seek_frame(f)
            settle(0.1)
            press(k)
        n = end(seq)
        press(Q.Key_X)
        c.expect(end(seq) == n - 10 * F and mon("record").frame == 10, "X extracts the record marks' 10 frames and the playhead goes to the in")
        for f, k in ((100, Q.Key_I), (109, Q.Key_O)):
            e.seek_frame(f)
            settle(0.1)
            press(k)
        press(Q.Key_Z)
        v1 = e.timeline(seq)["tracks"][0]["items"]
        hole = not any(i["start"] <= 105 * F < i["start"] + i["dur"] for i in v1)
        c.expect(end(seq) == n - 10 * F and hole, "Z lifts the range, leaving a hole")
        # Only the tracks whose selectors are on.
        names = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        e.set_view(seq, "timeline.tracks_off", [names["A1"]])

        def playing_at(name, f):
            t = next(t for t in e.timeline(seq)["tracks"] if t["name"] == name)
            return any(i["start"] <= f * F < i["start"] + i["dur"] for i in t["items"])
        for f, k in ((200, Q.Key_I), (209, Q.Key_O)):
            e.seek_frame(f)
            settle(0.1)
            press(k)
        press(Q.Key_Z)
        c.expect(not playing_at("V1", 205) and playing_at("A1", 205), "with A1's selector off, Z lifts from V1 only")
        e.seek_frame(300)
        settle(0.1)
        before = end(seq)
        press(Q.Key_V)
        c.expect(end(seq) == before + 48 * F and playing_at("V1", 310) and not playing_at("A1", 310),
                 "and V splices the clip's picture in alone, A1 kept in step with filler")
        e.set_view(seq, "timeline.tracks_off", remove=True)
        # Through the patch, and only the source tracks on.
        a2 = e.add_track(seq, "audio", "A2")
        e.set_view(seq, "timeline.patch", {"A1": a2})

        def until(test, secs=3.0):
            t0 = time.time()
            while time.time() - t0 < secs and not test():
                settle(0.02)
            return test()
        e.seek_frame(400)
        settle(0.1)
        n = len(next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")["items"])
        press(Q.Key_B)
        a1_items = len(next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")["items"])
        c.expect(playing_at("A2", 410) and playing_at("V1", 410) and a1_items == n, "patched to A2, B overwrites the clip's sound onto A2, not A1")
        e.set_view(seq, "timeline.source_off", ["A1"])
        e.seek_frame(500)
        settle(0.1)
        press(Q.Key_B)
        c.expect(playing_at("V1", 510) and not playing_at("A2", 510), "with A1 turned off, B overwrites the picture alone")
        e.set_view(seq, "timeline.source_off", remove=True)
        e.set_view(seq, "timeline.tracks_off", [a2])
        e.seek_frame(600)
        settle(0.1)
        press(Q.Key_B)
        c.expect(playing_at("V1", 610) and not playing_at("A2", 610), "and with A2's selector off, the same: A1 is patched to a track not selected")
        e.set_view(seq, "timeline.tracks_off", remove=True)
        e.set_view(seq, "timeline.patch", remove=True)
        # A source track with nowhere to go: as the setting says.
        bare = e.add_sequence("picture only", (24000, 1001))
        e.add_track(bare, "video", "V1")
        e.set_monitor("record")
        e.play_sequence(bare)
        e.pause()
        until(lambda: sh.monitor_states["record"].sequence == bare)

        def bare_tracks():
            return [t["name"] for t in e.timeline(bare, end=-1)["tracks"]]
        e.set_preference("shell.unpatched", "ask")
        sh.answers = [None]
        press(Q.Key_V)
        c.expect(bare_tracks() == ["V1"] and not e.timeline(bare)["tracks"][0]["items"], "set to ask, A1 with nowhere to go asks first; canceled, nothing is cut")
        sh.answers = ["add"]
        press(Q.Key_V)
        c.expect(bare_tracks() == ["V1", "A1"] and all(t["items"] for t in e.timeline(bare)["tracks"]), "answered add: an A1 is made and the clip cut onto both")
        press(Q.Key_Z, M.ControlModifier)
        c.expect(bare_tracks() == ["V1"], "one undo takes the cut and the track away")
        e.set_preference("shell.unpatched", "leave_out")
        press(Q.Key_V)
        c.expect(bare_tracks() == ["V1"] and e.timeline(bare)["tracks"][0]["items"], "set to leave out, the picture alone goes in")
        e.set_preference("shell.unpatched", remove=True)
        e.play_sequence(seq)
        e.pause()
        until(lambda: sh.monitor_states["record"].sequence == seq)
        e.seek_frame(1)
        settle(0.1)
        points = sorted({p // F for t in e.timeline(seq)["tracks"] for i in t["items"] for p in (i["start"], i["start"] + i["dur"])})
        press(Q.Key_S)
        nxt = mon("record").frame
        press(Q.Key_S)
        press(Q.Key_A)
        c.expect(nxt == min((p for p in points if p > 1), default=None) and mon("record").frame == nxt, f"S goes to the next edit ({nxt}), A back")

        # The record bar: marks from a script, the playhead as it plays, a click seeks.
        e.set_marks(seq, mark_in=30 * F, mark_out=60 * F)
        settle(0.3)
        rec = sh.monitor_states["record"]
        marked = rec.marks() == (30, 60)
        e.set_marks(seq, clear_in=True, clear_out=True)
        e.play()
        settle(1.0)
        lag = abs(rec.frame - mon("record").frame)
        e.pause()
        settle(0.3)
        bar = sh.widgets["record"].instance.bar
        QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, M.NoModifier, QtCore.QPoint(bar.width() // 2, bar.height() // 2))
        settle(0.3)
        half = rec.end // 2
        c.expect(marked and lag <= 4 and abs(mon("record").frame - half) <= rec.end // 100 + 1 and rec.frame == mon("record").frame,
                 f"the record bar has a script's marks ({marked}), follows play within {lag} frames, and a click in its middle seeks to {mon('record').frame} ({half} due)")

        # A keymap from a script, and the palette.
        km = json.loads(json.dumps(A.DEFAULT))
        km["anywhere"]["p"] = "editbrain.go_to_start"
        km["anywhere"]["i"] = "editbrain.mark_out"
        e.set_preference("shell.keymap", km)
        settle(0.5)
        e.seek_frame(30)
        settle(0.1)
        press(Q.Key_P)
        texts = {name: q.text() for q, name in sh.menu_items}
        c.expect(mon("record").frame == 0 and texts.get("editbrain.mark_out", "").endswith("\tI"),
                 f"a keymap set by a script is used at once, and the menus show its keys ({texts.get('editbrain.mark_out')!r})")
        e.set_preference("shell.keymap", remove=True)
        settle(0.5)
        e.seek_frame(40)
        settle(0.1)
        press(Q.Key_K, M.ControlModifier)
        settle(0.2)
        pal = sh.palette_popup
        shown = pal.isVisible()
        QTest.keyClicks(pal.edit, "go start")
        first = pal.shown[0][0] if pal.shown else None
        QTest.keyClick(pal.edit, Q.Key_Return)
        settle(0.2)
        c.expect(shown and first == "Go to start" and not pal.isVisible() and mon("record").frame == 0,
                 f"Ctrl+K opens the palette, \"go start\" finds {first!r}, Enter runs it")
    finally:
        # Closed, not just hidden: a shell left up keeps its keys and loads the next
        # part's panel files, taking keys meant for the next part's shell.
        if sh.windows:
            sh.close()
        settle(0.2)


# A panel kind as a third party writes one; VERSION and ON_EVENT are filled in per test.
PANEL = '''
from PySide6 import QtWidgets
from editbrain import registry


@registry.panel("m7check.counter", "Counter")
class Counter(registry.Panel):
    """Counts the engine's transport events."""
    keys = {"ctrl+alt+b": "m7check.bump"}

    def build(self):
        self.count = 0
        self.seen_theme = None
        self.label = QtWidgets.QLabel()
        self.show_()
        return self.label

    def show_(self):
        self.label.setText(f"VERSION {self.count} {self.ctx.args.get('note', '')}")

    def on_event(self, event):
        if event.HasField("transport"):
            self.count += 1
            ON_EVENT
            self.show_()

    def on_theme(self):
        self.seen_theme = self.ctx.theme.colors["window"]

    @registry.panel_action("m7check.bump", "Bump the counter")
    def bump(self, by=100):
        """Add `by` to the counter, and note it in the panel's settings."""
        self.count += by
        self.ctx.set_args(note="bumped")
        self.show_()

    def state(self):
        return {"count": self.count}

    def restore(self, s):
        self.count = s.get("count", 0)
        self.show_()
'''

# A panel reaching what a panel can (its font, keys, a bar of buttons, a shell action):
# the checker passes it.
REACH_PANEL = '''
from PySide6 import QtWidgets
from editbrain import registry


@registry.panel("reach.check", "Reach check")
class Reach(registry.Panel):
    """What a panel reaches."""

    def build(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        self.label = QtWidgets.QLabel("x")
        self.label.setFont(self.ctx.font())
        self.label.setText(self.ctx.key_text("editbrain.play") or "-")
        lay.addWidget(self.label)
        lay.addWidget(self.ctx.button_bar(default={"across": 2, "down": 1, "slots": ["editbrain.play", ""]}))
        return w

    @registry.panel_action("reach.check.snap", "Snapping")
    def snap(self):
        """Turns snapping off or on."""
        self.ctx.run("timeline.snapping")
'''

BAD_PANEL = '''
from PySide6 import QtWidgets
from editbrain import registry


@registry.panel("counter2", "Counter")
class Counter(registry.Panel):
    keys = {"Ctrl+B": "bump2", "f9": "nothing.here"}

    def build(self):
        return QtWidgets.QLabel("x")

    @registry.panel_action("bump2", "")
    def bump(self):
        pass
'''


def panels_part(c, e, dirpath):
    import shutil
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import theme as T
    M = QtCore.Qt.KeyboardModifier
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.time()
        while time.time() - t0 < secs:
            app.processEvents()
            time.sleep(0.01)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return (time.perf_counter() - t0) * 1e3
            time.sleep(0.005)
        return None

    def idle():
        """Until the interface has nothing left to do (three quick passes running)."""
        quick = 0
        while quick < 3:
            t0 = time.perf_counter()
            app.processEvents()
            quick = quick + 1 if time.perf_counter() - t0 < 0.001 else 0

    folder = os.path.join(dirpath, "panels")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    path = os.path.join(folder, "counter.py")

    def write(version, on_event="pass", text=None):
        with open(path + ".part", "w", encoding="utf-8") as f:  # as editors save: a new file in its place
            f.write(text if text is not None else PANEL.replace("VERSION", version).replace("ON_EVENT", on_event))
        os.replace(path + ".part", path)

    write("v1")
    seq, clip = cut(e, dirpath)
    e.set_preference("shell.panel_paths", [folder])
    e.set_preference("shell.theme", remove=True)
    lay = L.default()
    top = lay["windows"][0]["pages"][0]["root"]["children"][0]
    top["children"].insert(1, L.tabs(L.panel("counter", "m7check.counter", "Counter")))  # beside the bins
    top["sizes"].insert(1, 400)
    e.set_preference(LAYOUT, lay)
    e.set_monitor("record")
    e.play_sequence(seq)
    sh = Shell(e)
    sh2 = None
    theme_file = os.path.join(T.themes_dir(), "m7-check.json")
    settle(1.0)
    host = sh.widgets.get("counter")
    label = lambda: host.instance.label.text() if host.instance is not None else ""  # noqa: E731
    try:
        c.expect(host is not None and host.instance is not None and label().startswith("v1"), f"a panel kind from a file is built where the layout says ({label()!r})")
        e.seek_frame(10)
        e.play()
        settle(1.0)
        n = host.instance.count if host.instance else 0
        c.expect(n >= 10, f"it is sent the engine's events ({n} transport events in a second of play)")
        QTest.mouseClick(host, QtCore.Qt.MouseButton.LeftButton)
        settle(0.1)
        QTest.keyClick(sh.windows[0], QtCore.Qt.Key.Key_B, M.ControlModifier | M.AltModifier)
        settle(0.1)
        c.expect(host.instance is not None and host.instance.count >= n + 100 and label().endswith("bumped"),
                 f"the key its kind binds runs its action ({label()!r})")

        # Edited: rebuilt in place, its state carried, the engine untouched.
        before = host.instance.count
        st0 = e.status()
        wins = monitors(e)
        write("v2")
        ms = until(lambda: label().startswith("v2"))
        settle(1.0)
        st1 = e.status()
        rec = next(m for m in st1.monitors if m.monitor == 1)
        c.expect(ms is not None and ms < 1000 and host.instance.count >= before,
                 f"the file edited, the panel is rebuilt in place in {ms if ms is None else round(ms)} ms with its count carried ({before} -> {host.instance.count if host.instance else None})")
        c.expect(rec.playing and monitors(e) == wins and st1.render.device_resets == st0.render.device_resets and rec.frame > 30,
                 f"the record monitor plays on through it, untouched (frame {rec.frame}, its window {wins.get(1)} kept)")

        # Broken, then mended.
        write("v3", text=PANEL.replace("VERSION", "v3").replace("ON_EVENT", "pass").replace("def build(self):", "def build(self)"))
        ms = until(lambda: host.instance is None and host.error is not None)
        err = host.error or ("", "")
        e.seek_frame(20)
        e.play()
        settle(0.5)
        others = all(h.instance is not None for pid, h in sh.widgets.items() if pid != "counter")
        playing = next(m for m in e.status().monitors if m.monitor == 1).playing
        QTest.keyClick(sh.windows[0], QtCore.Qt.Key.Key_Space)  # the keys carry on
        settle(0.3)
        stopped = next(m for m in e.status().monitors if m.monitor == 1).playing is False
        c.expect(ms is not None and "SyntaxError" in err[1] and others and playing and stopped,
                 f"a syntax error shows in the panel's place ({err[0]!r}) while the monitors and keys carry on")
        write("v4", on_event="raise RuntimeError('boom in on_event')")
        until(lambda: label().startswith("v4"))
        e.play()
        ms = until(lambda: host.error is not None and "boom" in host.error[1])
        others = all(h.instance is not None for pid, h in sh.widgets.items() if pid != "counter")
        e.pause()
        c.expect(ms is not None and others, f"an error in its event handler shows in its place ({(host.error or ('',))[0]!r}), the rest carry on")
        write("v5")
        ms = until(lambda: label().startswith("v5"))
        c.expect(ms is not None, "mended, it comes back")
        host.fail("a check", "pretend")  # its Reload button loads the file again
        view = host.content
        QTest.mouseClick(view.findChild(QtWidgets.QPushButton), QtCore.Qt.MouseButton.LeftButton)
        ms = until(lambda: label().startswith("v5") and host.error is None)
        c.expect(ms is not None, "its Reload button loads it again")

        # Its own settings come back with the layout.
        host.instance.bump(by=1)
        sh.save(force=True)
        settle(0.2)
        sh.close()
        sh2 = Shell(e)
        settle(1.0)
        h2 = sh2.widgets.get("counter")
        c.expect(h2 is not None and h2.instance is not None and h2.panel["args"].get("note") == "bumped" and h2.instance.label.text().endswith("bumped"),
                 f"its own settings come back with the layout in a new shell ({h2.panel['args'] if h2 else None})")
        sh, host = sh2, h2

        # The theme.
        win = lambda: app.palette().color(QtGui.QPalette.ColorRole.Window).name()  # noqa: E731
        idle()  # the new shell's monitors attached and sized
        e.set_preference("shell.theme", {"name": "check", "colors": {"window": "#203040", "focus": "#d89a5a"}, "sizes": {"divider": 6}})
        ms = until(lambda: win() == "#203040")
        from editbrain_shell.shell import Handle
        settle(0.2)
        sh.focus("record")
        settle(0.1)
        bar = sh.widgets["record"].parentWidget().parentWidget().tabBar()
        tab = bar.tabRect(bar.currentIndex())
        top = grabbed(bar).pixelColor(tab.left() + 4, tab.top() + 1).name()
        handles = [h for h in sh.windows[0].findChildren(Handle) if h.isVisible()]
        thick = {min(h.width(), h.height()) for h in handles}
        c.expect(ms is not None and ms < 150 and host.instance.seen_theme == "#203040" and top == "#d89a5a" and thick == {6},
                 f"a theme set as a preference is applied in {ms if ms is None else round(ms)} ms, recoloring the interface and reaching the panel "
                 f"(the focused tab's edge {top}, dividers {sorted(thick)} px)")
        e.set_preference("shell.theme", {"colors": {"nope": "#ffffff"}})
        settle(0.3)
        said = sh.windows[0].statusBar().currentMessage()
        c.expect(win() == "#203040" and "no color 'nope'" in said, f"a wrong theme is refused, saying why ({said!r}), and the one in use kept")
        os.makedirs(T.themes_dir(), exist_ok=True)
        with open(theme_file, "w", encoding="utf-8") as f:
            json.dump({"colors": {"window": "#304020"}}, f)
        e.set_preference("shell.theme", "m7-check")
        ok = until(lambda: win() == "#304020") is not None
        idle()  # the dividers went back to 4 px, so the monitors were resized: let that finish
        # Timed from when the system says the file changed (its file watcher's signal): what
        # the shell does then is held to 300 ms; how long the system took to say so is
        # printed apart (Linux's inotify a millisecond or so, macOS's FSEvents about 200 ms
        # after its first change).
        told = []
        sh.theme_watch.fileChanged.connect(lambda _: told.append(time.perf_counter()))
        with open(theme_file + ".part", "w", encoding="utf-8") as f:
            json.dump({"colors": {"window": "#402030"}}, f)
        written = time.perf_counter()
        os.replace(theme_file + ".part", theme_file)
        ms = until(lambda: win() == "#402030")
        shown = time.perf_counter()
        own = (shown - told[0]) * 1e3 if told and ms is not None else None
        print(f"  (the system said the file changed {round((told[0] - written) * 1e3) if told else '-'} ms after it was written; shown {ms if ms is None else round(ms)} ms after)")
        c.expect(ok and own is not None and own < 300, f"a theme file is used, and an edit to it shows {own if own is None else round(own)} ms after the system says it changed")
        e.set_preference("shell.theme", remove=True)
        c.expect(until(lambda: win() == T.COLORS["window"][0]) is not None, "with none set, the built-in theme")
        d = e.preferences("shell.theme_values").get("shell.theme_values") or {}
        c.expect("playhead" in d.get("colors", {}) and "mono" in d.get("fonts", {}), "every value a theme can set is in shell.theme_values for scripts")

        # The checker.
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([HERE, os.path.join(HERE, "editbrain_api")]))
        good = subprocess.run([sys.executable, "-m", "editbrain_shell", "check", path], env=env, capture_output=True, text=True, timeout=60)
        bad_path = os.path.join(dirpath, "bad_panel.py")
        with open(bad_path, "w", encoding="utf-8") as f:
            f.write(BAD_PANEL)
        bad = subprocess.run([sys.executable, "-m", "editbrain_shell", "check", bad_path], env=env, capture_output=True, text=True, timeout=60)
        fails = [ln.strip() for ln in bad.stdout.splitlines() if ln.strip().startswith("FAIL")]
        c.expect(good.returncode == 0 and "panel check: PASS" in good.stdout, f"the checker passes the panel's file{'' if good.returncode == 0 else ': ' + good.stdout[-800:]}")
        want = ["plugin's own", "action bump2 is named for the plugin", "action bump2 has a title", "'Ctrl+B' is written", "f9 runs an action there is"]
        c.expect(bad.returncode == 1 and all(any(w in f for f in fails) for w in want),
                 f"and fails a bad one, saying what is wrong ({len(fails)} problems)")
        reach_path = os.path.join(dirpath, "reach_panel.py")
        with open(reach_path, "w", encoding="utf-8") as f:
            f.write(REACH_PANEL)
        reach = subprocess.run([sys.executable, "-m", "editbrain_shell", "check", reach_path], env=env, capture_output=True, text=True, timeout=60)
        c.expect(reach.returncode == 0, f"and passes one using its font, keys, a bar of buttons and a shell action{'' if reach.returncode == 0 else ': ' + reach.stdout[-800:]}")

        # A plugin's panel is listed in the Window menu and the palette, and opened from there.
        from editbrain_shell import palette as P
        menu = next(q for q in sh.windows[0].findChildren(QtWidgets.QMenu) if q.title() == "Plugin panels")
        menu.aboutToShow.emit()
        listed = [a.text() for a in menu.actions()]
        in_palette = [t for t, _b, _k in P.entries(sh) if t.startswith("Panel: ")]
        sh.close_in_place(["counter"])
        settle(0.3)
        gone = not any(h.panel["kind"] == "m7check.counter" for h in sh.widgets.values())
        next(a for a in menu.actions() if a.text() == "Counter").trigger()
        ms = until(lambda: any(h.panel["kind"] == "m7check.counter" and h.instance is not None for h in sh.widgets.values()))
        c.expect("Counter" in listed and "Find" not in listed and "Panel: Counter" in in_palette and gone and ms is not None,
                 f"Window ▸ Other panels ▸ Plugin panels lists the file's panel and no built-in one ({listed}), the palette has it, "
                 f"and choosing it opens it again once closed ({ms if ms is None else round(ms)} ms)")
    finally:
        for s in {sh, sh2} - {None}:
            if s.windows:
                s.close()
        if os.path.exists(theme_file):
            os.remove(theme_file)
        e.pause()
        settle(0.2)


def screens_part(c, e, dirpath, sock):
    if not awake():
        print("  (screen off: the two-screen part needs it on; skipped)")
        return
    q = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True).stdout
    out = next(line.split()[-1] for line in q.splitlines()[1:])
    mode = subprocess.run(["xrandr"], capture_output=True, text=True).stdout
    w, h = 3840, 2160
    for line in mode.splitlines():
        if line.startswith(out) and " connected" in line:
            w, h = (int(v) for v in line.split("+")[0].split()[-1].split("x"))
    subprocess.run(["xrandr", "--setmonitor", "EB-LEFT", f"{w // 2}/300x{h}/340+0+0", out], check=True)
    subprocess.run(["xrandr", "--setmonitor", "EB-RIGHT", f"{w // 2}/300x{h}/340+{w // 2}+0", "none"], check=True)
    try:
        time.sleep(2)
        log = os.path.join(dirpath, "shell.log")
        s = e.subscribe(topics=["preferences"])
        want = L.move(L.default(), "timeline", {"window": "new", "screen": "EB-RIGHT", "geometry": [100, 100, 1500, 900]})
        want["windows"][0].update(screen="EB-LEFT", state="normal", geometry=[50, 50, 1700, 1800])
        e.set_preference(LAYOUT, want)
        sh = ShellProcess(sock, log)
        got = built(s)
        c.expect(got is not None and [w["screen"] for w in got["windows"]] == ["EB-LEFT", "EB-RIGHT"],
                 f"the shell sees two screens and puts a window on each ({[w['screen'] for w in got['windows']] if got else None})")
        sh.stop()
        sh = ShellProcess(sock, log)
        again = built(s)
        c.expect(again is not None and got is not None and same(got, again), "restarted, each window comes back on its own screen")
        sh.stop()
    finally:
        subprocess.run(["xrandr", "--delmonitor", "EB-LEFT"])
        subprocess.run(["xrandr", "--delmonitor", "EB-RIGHT"])
        e.set_preference(LAYOUT, remove=True)


def resize_part(c, e, dirpath):
    """While playing nothing the user does resizes a monitor (the display holds up the
    interface each time a window the engine presents into is resized); stopped, a
    drag blanks the monitors and gives them their size on the drop."""
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell, Handle, GroupBar, STOP_TO_RESIZE
    from editbrain_shell.xhints import real_size
    B = QtCore.Qt.MouseButton
    Ty = QtCore.QEvent.Type
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def real_width(w):
        """A picture's width as the engine has it: in the display's own pixels."""
        return (real_size(w) or (round(w.width() * w.devicePixelRatioF()), 0))[0]

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return (time.perf_counter() - t0) * 1e3
            time.sleep(0.005)
        return None

    def settle(secs=0.3):
        until(lambda: False, secs)

    def mouse(w, kind, pos, buttons):
        button = B.LeftButton if kind != Ty.MouseMove else B.NoButton
        ev = QtGui.QMouseEvent(kind, QtCore.QPointF(pos), QtCore.QPointF(w.mapToGlobal(pos)), button, buttons, QtCore.Qt.KeyboardModifier.NoModifier)
        QtWidgets.QApplication.sendEvent(w, ev)

    def drag(handle, steps=12, step=5, blanks=False):
        """Press, move step px a refresh `steps` times, release: how long the
        interface was held in all of the first steps, the longest in any after (ms),
        and how many first steps there were. The first steps show a window or hide the
        monitors', which costs about 80 ms a window while the engine presents into the
        shell's windows (a known cost); after that the drag should be smooth: each step
        is the layout and repaint of the window, 15 to 20 ms for a maximized 4K one.
        The first steps are three; with `blanks`, until the monitors' windows are
        unmapped: the X server sends the shell nothing until the engine has let go of
        them, 90 to 150 ms in, and the drag's held-up layout lands in that step, the
        first, second, third or fourth. On macOS the monitors are black within the first
        step and that layout lands in the next, so the first steps run one past them there.

        Each step also notes where its time went, so a slow one explains itself
        (drag.slowest: the slowest step after the first ones): the shell's engine calls
        by name, and Python's garbage collection; the rest is Qt's layout and paint."""
        horizontal = handle.orientation() == QtCore.Qt.Orientation.Horizontal
        spent = {"engine": [], "gc": 0.0}
        plain = {n: getattr(e, n) for n in ("command", "query")}

        def timed_call(n):
            def call(**kind):
                t = time.perf_counter()
                try:
                    return plain[n](**kind)
                finally:
                    spent["engine"].append((next(iter(kind), n), (time.perf_counter() - t) * 1e3))
            return call

        def gc_timed(phase, info, t=[0.0]):
            if phase == "start":
                t[0] = time.perf_counter()
            else:
                spent["gc"] += (time.perf_counter() - t[0]) * 1e3
        for n in plain:
            setattr(e, n, timed_call(n))
        gc.callbacks.append(gc_timed)
        drag.slowest = None
        at = QtCore.QPoint(handle.width() // 2, handle.height() // 2)
        QtGui.QCursor.setPos(handle.mapToGlobal(at))
        mouse(handle, Ty.MouseButtonPress, at, B.LeftButton)
        worst = first = last = 0
        pictures = [sh.widgets[r].instance.body.picture for r in ("source", "record")]
        warm = None if blanks else 3  # the first steps, once known
        for k in range(steps):
            d = (k + 1) * step
            t0 = time.perf_counter()
            to = at + (QtCore.QPoint(d, 0) if horizontal else QtCore.QPoint(0, d))
            if not sh.playing:
                QtGui.QCursor.setPos(handle.mapToGlobal(to))
            mouse(handle, Ty.MouseMove, to, B.LeftButton)
            while time.perf_counter() - t0 < 1 / 60:
                a = time.perf_counter()
                app.processEvents()
                worst = max(worst, time.perf_counter() - a)
                time.sleep(0.001)
            held = max(worst, time.perf_counter() - t0 - 1 / 60)
            worst = 0
            if warm is None or k < warm:
                first += held
                if warm is None and not any(p.windowHandle() is not None and p.windowHandle().isExposed() for p in pictures):
                    # On macOS the monitors are black within the first step, and the layout
                    # held up by their going lands in the step after (twice a steady step's
                    # time): that step is the drag's start too, as on X11, where it lands in
                    # the step the windows are unmapped in.
                    warm = k + 1 + (1 if sys.platform == "darwin" else 0)
            else:
                if held >= last:
                    calls = spent["engine"]
                    by = {}
                    for n, ms in calls:
                        by[n] = by.get(n, 0) + ms
                    drag.slowest = (f"step {k + 1}: {held * 1e3:.0f} ms, engine calls {sum(by.values()):.1f} ms"
                                    + (f" ({', '.join(f'{n} {ms:.1f}' for n, ms in sorted(by.items(), key=lambda x: -x[1]))})" if by else "")
                                    + f", garbage collection {spent['gc']:.1f} ms, the rest Qt's layout and paint")
                last = max(last, held)
            spent["engine"], spent["gc"] = [], 0.0
        for n in plain:
            setattr(e, n, plain[n])
        gc.callbacks.remove(gc_timed)
        mouse(handle, Ty.MouseButtonRelease, at + (QtCore.QPoint(steps * step, 0) if horizontal else QtCore.QPoint(0, steps * step)), B.NoButton)
        return first * 1e3, last * 1e3, warm

    def rec():
        return next(m for m in e.status().monitors if m.monitor == 1)

    def src():
        return next(m for m in e.status().monitors if m.monitor == 2)

    seq, _ = cut(e, dirpath)
    e.set_preference(LAYOUT, L.default())
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    sh = Shell(e)
    drags = []
    sh.drag = lambda panel_id, source: drags.append(panel_id)  # a real one would wait for a drop
    try:
        win = sh.windows[0]
        settle(1.5)
        picture = sh.widgets["record"].instance.body.picture
        split = sh.widgets["record"].parentWidget()
        while not isinstance(split, QtWidgets.QSplitter):
            split = split.parentWidget()
        # The divider between the source and record monitors.
        handle = next(split.handle(i) for i in range(1, split.count())
                      if isinstance(split.handle(i), Handle) and split.widget(i).isAncestorOf(sh.widgets["record"]))
        c.expect(rec().viewer.open and rec().viewer.window == picture.window_id(), "the record monitor shows its picture")

        print("== stopped: a drag blanks the monitors, and they take the picture back on the drop")
        w0 = rec().viewer.width
        horizontal = handle.orientation() == QtCore.Qt.Orientation.Horizontal
        at = QtCore.QPoint(handle.width() // 2, handle.height() // 2)
        mouse(handle, Ty.MouseButtonPress, at, B.LeftButton)
        mouse(handle, Ty.MouseMove, at + (QtCore.QPoint(5, 0) if horizontal else QtCore.QPoint(0, 5)), B.LeftButton)
        let_go = until(lambda: not rec().viewer.open)
        c.expect(let_go is not None and not picture.isVisible(),
                 f"once the divider moves, the record monitor is black and the engine let go of it ({let_go if let_go is None else round(let_go)} ms)")
        mouse(handle, Ty.MouseButtonRelease, at, B.NoButton)
        until(lambda: rec().viewer.open, 5)
        settle(0.5)
        first, worst, warm = drag(handle, blanks=True)
        c.expect(warm is not None and first < 250 and worst < 40,
                 f"a divider drag holds the interface {first:.0f} ms until the monitors are black ({warm} steps; under 250), then at most {worst:.0f} ms a step (under 40)")
        print(f"  (the slowest of those, {drag.slowest})")
        t0 = time.perf_counter()
        back = until(lambda: rec().viewer.open and rec().viewer.window == picture.window_id() and rec().viewer.width == real_width(picture), 5)
        # Played from settled monitors: both back at their new size and presenting for
        # some refreshes. Play started and a tip shown within a few ms of new swapchains
        # (giving a window is answered at once) hold the shell up 150 to 230 ms here, the
        # display busy with both, which is no drag's doing.
        theirs = sh.widgets["source"].instance.body.picture
        until(lambda: src().viewer.open and src().viewer.window == theirs.window_id() and src().viewer.width == real_width(theirs), 5)
        f1 = e.status().render.frames
        until(lambda: e.status().render.frames >= f1 + 30, 2)
        c.expect(back is not None and picture.isVisible(),
                 f"dropped, the picture is back in {back if back is None else round(back)} ms at the new size ({w0} to {rec().viewer.width} px wide)")
        c.expect(rec().viewer.width != w0, "the monitor did change size")

        print("== playing: nothing resizes a monitor, and play carries on")
        size = win.size()
        geometry = win.windowHandle().geometry()
        missed_start = e.status().render.missed_vsyncs
        e.play()
        c.expect(until(lambda: sh.playing and sh.held) is not None, "play started, the shell knows (the windows held)")
        # In Qt's pixels the nearest sizes either side of the real one (the same at 100%);
        # the window manager is told the real one, below.
        low, high = win.minimumSize(), win.maximumSize()
        c.expect(low.width() <= size.width() <= high.width() <= low.width() + 1 and low.height() <= size.height() <= high.height() <= low.height() + 1,
                 f"the window is held at its size for the window manager ({size.width()}x{size.height()}, "
                 f"{low.width()}x{low.height()} to {high.width()}x{high.height()} in Qt's pixels, maximized {win.isMaximized()})")
        # Held at its size in Qt's pixels, at 150% (no whole size in Qt's pixels for the
        # real one) the window manager moved the window a pixel each time play started,
        # and the display stalled the pictures 5 to 9 refreshes while it caught up.
        settle(0.8)
        c.expect(win.windowHandle().geometry() == geometry and e.status().render.missed_vsyncs - missed_start <= 1,
                 f"and the window manager leaves it as it was: no move, no refresh missed as play starts "
                 f"({e.status().render.missed_vsyncs - missed_start} missed, at {round(win.devicePixelRatioF() * 100)}%)")
        sizes = split.sizes()
        f0, missed0 = rec().frame, e.status().render.missed_vsyncs
        first, worst, _ = drag(handle)
        tip = sh.tip.text() if sh.tip and sh.tip.isVisible() else ""
        c.expect(split.sizes() == sizes, f"a divider dragged does not move ({sizes} -> {split.sizes()})")
        at = sh.tip.mapToGlobal(QtCore.QPoint(0, 0))
        # Under the mouse is a monitor: the tip goes just below its picture, at the
        # mouse's x (covering a picture would hold the shell 80 to 110 ms).
        # Measured in the window, where the shell places it: at a scale like 150% a window's
        # place on the screen falls between pixels, and the tip and the picture rounded to
        # the screen apart came out a pixel over each other though they meet in the window.
        tw = sh.tip.parentWidget()
        below = picture.mapTo(tw, QtCore.QPoint(0, picture.height()))
        tip_rect = sh.tip.geometry()
        near = abs(at.x() - QtGui.QCursor.pos().x()) < 80 and 0 <= tip_rect.top() - below.y() < 10
        clear = not any(QtCore.QRect(p.mapTo(tw, QtCore.QPoint(0, 0)), p.size()).intersects(tip_rect)
                        for p in (picture, sh.widgets["source"].instance.body.picture))
        shot = grabbed(sh.tip.parentWidget())
        spot = (QtCore.QPointF(sh.tip.geometry().topLeft() + QtCore.QPoint(2, 2)) * shot.devicePixelRatio()).toPoint()
        shown = shot.pixelColor(spot).name() == sh.tip.palette().color(QtGui.QPalette.ColorRole.ToolTipBase).name()
        c.expect(tip == STOP_TO_RESIZE and near and clear and shown,
                 f"and a tip says {tip!r} just below the monitors at the mouse's x, covering neither picture (at {at.toTuple()}, in the window {tip_rect.topLeft().toTuple()}, "
                 f"the mouse at {QtGui.QCursor.pos().toTuple()}, the picture's foot at {below.y()}, drawn {shown})")
        settle(2.5)
        c.expect(not sh.tip.isVisible(), "the tip goes after 2 s")
        c.expect(first < 40 and worst < 40, f"the interface is held {first:.0f} ms in the first three steps as the tip shows (under 40: no new window, no picture covered), then at most {worst:.0f} ms a step (under 40)")
        if shutil_which("xprop"):
            hints = subprocess.run(["xprop", "-id", str(int(win.winId())), "WM_NORMAL_HINTS"], capture_output=True, text=True).stdout
            rw, rh = real_size(win)
            c.expect(f"minimum size: {rw} by {rh}" in hints and f"maximum size: {rw} by {rh}" in hints,
                     "the window manager is told its smallest and largest size are its size: " + " ".join(l.strip() for l in hints.splitlines() if "size" in l))
        if shutil_which("wmctrl"):
            subprocess.run(["wmctrl", "-i", "-r", hex(int(win.winId())), "-b", "remove,maximized_vert,maximized_horz"], capture_output=True)
            subprocess.run(["wmctrl", "-i", "-r", hex(int(win.winId())), "-e", f"0,-1,-1,{size.width() - 300},{size.height() - 300}"], capture_output=True)
            settle(0.5)
            c.expect(win.size() == size, f"asked by the window manager to resize, the window stays at its size ({win.width()}x{win.height()})")
        bar = sh.widgets["record"].parentWidget()
        while not isinstance(bar, QtWidgets.QTabWidget):
            bar = bar.parentWidget()
        bar = bar.tabBar()
        QTest.mousePress(bar, B.LeftButton, pos=bar.tabRect(0).center())
        QTest.mouseMove(bar, bar.tabRect(0).center() + QtCore.QPoint(60, 40))
        mouse(bar, Ty.MouseMove, bar.tabRect(0).center() + QtCore.QPoint(60, 40), B.LeftButton)
        QTest.mouseRelease(bar, B.LeftButton, pos=bar.tabRect(0).center() + QtCore.QPoint(60, 40))
        c.expect(not drags, "a panel's tab dragged does not start a move")
        sh.full_screen()
        settle(0.3)
        c.expect(not win.isFullScreen(), "full screen is refused")
        lay = L.default()
        lay["windows"][0]["pages"][0]["root"]["sizes"] = [s + d for s, d in zip(lay["windows"][0]["pages"][0]["root"]["sizes"], (200, -200))]
        e.set_preference(LAYOUT, lay)
        settle(0.5)
        c.expect(split.sizes() == sizes, "a layout set by a script waits")
        settle(0.5)
        r = rec()
        missed = e.status().render.missed_vsyncs - missed0
        c.expect(r.playing and r.frame > f0 + 30 and r.viewer.open and r.viewer.window == picture.window_id(),
                 f"play carried on throughout, the picture shown ({r.frame - f0} frames; {missed} refreshes missed)")

        print("== stopped again")
        e.pause()
        c.expect(until(lambda: not sh.held) is not None and win.maximumSize().width() > size.width(), "stopped, the window is let go")
        root = win.stack.currentWidget()
        got = until(lambda: abs(root.sizes()[0] - sh.snapshot()["windows"][0]["pages"][0]["root"]["sizes"][0]) < 3
                    and abs(root.sizes()[0] - lay["windows"][0]["pages"][0]["root"]["sizes"][0] * sum(root.sizes()) / sum(lay["windows"][0]["pages"][0]["root"]["sizes"])) < 30)
        c.expect(got is not None, f"and the layout the script set is used ({root.sizes()})")
        if win.isMaximized() is False and shutil_which("wmctrl"):
            subprocess.run(["wmctrl", "-i", "-r", hex(int(win.winId())), "-b", "add,maximized_vert,maximized_horz"], capture_output=True)
    finally:
        e.pause()
        if sh.windows:
            sh.close()


def screening_part(c, e, dirpath):
    """Full-screen playback: the active monitor's picture alone on the screen, keys
    working there, Esc back; playing carries on across both switches."""
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A, screening as SC
    K = QtCore.Qt.Key
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return (time.perf_counter() - t0) * 1e3
            time.sleep(0.005)
        return None

    def rec():
        return next(m for m in e.status().monitors if m.monitor == 1)

    seq, _ = cut(e, dirpath)
    e.set_preference(LAYOUT, L.default())
    e.set_preference(SC.TIMECODE, remove=True)
    e.set_preference(SC.PLAY_STATE, remove=True)
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    sh = Shell(e)
    # Its key as the keymap has it: Ctrl+`, on the Mac ⌃⌘F (⌘` is the system's next-window key).
    SCREENING = A.shown(next(k for k, v in sh.keymap["anywhere"].items() if v == "shell.screening"))
    try:
        until(lambda: False, 1.5)
        panel = sh.widgets["record"].instance.body.picture
        sh.focus("timeline")
        QTest.keyClick(app.focusWidget() or sh.windows[0], *action_key(sh.keymap, "shell.screening"))
        s = sh.screening
        up = s is not None and until(lambda: s.isVisible() and s.isFullScreen() and rec().viewer.window == s.picture.window_id()) is not None
        c.expect(up, f"{SCREENING} puts the record monitor's picture on the whole screen")
        if not up:
            return
        geo = s.screen().geometry()
        c.expect(s.geometry() == geo, f"filling the screen ({s.geometry().getRect()} on {geo.getRect()})")
        st = sh.monitor_states["record"]
        until(lambda: s.readout.text() == f"{st.timecode(st.frame)}    ❚❚")
        c.expect(s.readout.text() == f"{st.timecode(st.frame)}    ❚❚", f"the timecode shown under it, and that it is still ({s.readout.text()!r})")
        f0 = rec().frame
        QTest.keyPress(s, K.Key_L)
        QTest.keyRelease(s, K.Key_L)
        c.expect(until(lambda: rec().playing and rec().frame > f0 + 10) is not None, "L plays there, as anywhere")
        c.expect(until(lambda: s.readout.text().endswith("▶ 1×")) is not None, f"how it plays shown beside the timecode ({s.readout.text()!r})")
        QTest.keyClick(s, K.Key_K)
        c.expect(until(lambda: not rec().playing) is not None, "and K stops")
        c.expect(SC.play_state((-2, 1)) == "◀ 2×" and SC.play_state((1, 2)) == "▶ 0.5×" and SC.play_state((0, 1)) == "❚❚", "backwards, slow and still")
        A.run(A.Context(sh, sh.focused_panel()), "shell.screening_timecode")
        c.expect(until(lambda: s.readout.text() == "❚❚") is not None and e.preferences(SC.TIMECODE).get(SC.TIMECODE) is False and s.readout.isVisible(),
                 f"the timecode hidden, remembered, the picture keeping its size ({s.readout.text()!r})")
        A.run(A.Context(sh, sh.focused_panel()), "shell.screening_play_state")
        c.expect(s.readout.text() == "" and e.preferences(SC.PLAY_STATE).get(SC.PLAY_STATE) is False, "how it plays hidden too, remembered")
        e.play()
        until(lambda: rec().playing and rec().frame > f0 + 40)
        f1, t1 = rec().frame, time.monotonic()
        QTest.keyClick(s, K.Key_Escape)
        back = until(lambda: sh.screening is None and rec().viewer.window == panel.window_id()) is not None
        c.expect(back, "Esc comes back: the picture in its panel again")
        until(lambda: False, 0.5)
        r = rec()
        # As many frames as the time taken (23.976 a second), within a few: a quick switch
        # plays fewer, not none (it once asked for 15, which only a slow switch reached).
        due = (time.monotonic() - t1) * 24000 / 1001
        c.expect(r.playing and r.frame - f1 >= due - 4, f"play carried on across the switch ({r.frame - f1} frames in the {due:.1f} its time took)")
        e.pause()
        sh.focus("timeline")
        QTest.keyClick(app.focusWidget() or sh.windows[0], *action_key(sh.keymap, "shell.screening"))
        s = sh.screening
        c.expect(s is not None and until(lambda: rec().viewer.window == s.picture.window_id()) is not None and s.readout.text() == "",
                 "opened again, the timecode and how it plays are still hidden")
        if s is not None:
            QTest.keyClick(s, *action_key(sh.keymap, "shell.screening"))
        c.expect(until(lambda: sh.screening is None and rec().viewer.window == panel.window_id()) is not None, f"and {SCREENING} again comes back")

        # The screen it plays on: chosen by name, kept; one not plugged in falls back to
        # editbrain's own, said so.
        from PySide6 import QtGui
        own = sh.windows[0].screen()
        names = [n for n, _ in SC.screen_choices()]
        c.expect(names[0] == "" and {q.name() for q in QtGui.QGuiApplication.screens()} <= set(names), f"the screens to choose from: editbrain's own, then each ({names})")
        other = next((q for q in QtGui.QGuiApplication.screens() if q is not own), own)
        A.run(A.Context(sh, sh.focused_panel()), {"action": "shell.screening_screen", "args": {"name": other.name()}})
        c.expect(e.preferences(SC.SCREEN).get(SC.SCREEN) == other.name() and SC.chosen_screen(sh) == (other, ""), f"Play on {other.name()}: chosen and kept")
        A.run(A.Context(sh, sh.focused_panel()), "shell.screening")
        s = sh.screening
        c.expect(s is not None and getattr(s, "screen_name", None) == other.name() and s.geometry() == other.geometry(),
                 f"full-screen playback opens on it ({getattr(s, 'screen_name', None)}, {s.geometry().getRect() if s else None})")
        if s is not None:
            A.run(A.Context(sh, sh.focused_panel()), "shell.screening")
            until(lambda: sh.screening is None and rec().viewer.window == panel.window_id())
        e.set_preference(SC.SCREEN, "UNPLUGGED-9")
        said = []
        real_say = sh.say
        sh.say = lambda text, *a, **k: said.append(text)
        A.run(A.Context(sh, sh.focused_panel()), "shell.screening")
        sh.say = real_say
        s = sh.screening
        c.expect(s is not None and s.screen_name == own.name() and any("UNPLUGGED-9 isn't plugged in" in t for t in said),
                 f"a screen not plugged in: editbrain's own, said so ({getattr(s, 'screen_name', None)}, {said})")
        if s is not None:
            A.run(A.Context(sh, sh.focused_panel()), "shell.screening")
            until(lambda: sh.screening is None)
    finally:
        e.pause()
        e.set_preference(SC.TIMECODE, remove=True)
        e.set_preference(SC.PLAY_STATE, remove=True)
        e.set_preference(SC.SCREEN, remove=True)
        if sh.windows:
            sh.close()


def shutil_which(name):
    import shutil
    return shutil.which(name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--part", default="all", choices=["model", "shell", "keys", "panels", "resize", "screening", "screens", "all"])
    ap.add_argument("--scale", type=int, help="the interface size in percent, as shell.scale gives it (150: Qt's pixels not whole real ones)")
    a = ap.parse_args()
    if a.scale:
        os.environ["QT_SCALE_FACTOR"] = str(a.scale / 100)
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    if a.part in ("model", "all"):
        print("model:")
        model_part(c)
    e = Engine(a.socket) if a.part != "model" else None
    # Read before the check sets its own, so what it put back is what was there.
    saved = e.preferences("shell.") if e else {}
    if e:
        e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    try:
        if a.part in ("shell", "all"):
            print("shell:")
            e = shell_part(c, e, a.dir, a.socket)
        if a.part in ("keys", "all"):
            print("keys:")
            keys_part(c, e, a.dir)
        if a.part in ("panels", "all"):
            print("panels:")
            panels_part(c, e, a.dir)
        if a.part in ("resize", "all"):
            print("resize:")
            resize_part(c, e, a.dir)
        if a.part in ("screening", "all"):
            print("screening:")
            screening_part(c, e, a.dir)
        if a.part in ("screens", "all"):
            print("screens:")
            screens_part(c, e, a.dir, a.socket)
    finally:
        if e:
            e.set_preference("shell.match_first_clip", remove=True)
        if e is not None:  # the person's own layouts back as they were, and nothing of the check's left
            for k in set(e.preferences("shell.")) - set(saved):
                e.set_preference(k, remove=True)
            for k, v in saved.items():
                e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7 shell check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
