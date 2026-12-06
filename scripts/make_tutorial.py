"""Make a tutorial video from its script (docs/tutorials.md, python/tutorials/).

    .venv/bin/python scripts/make_tutorial.py basic_edits            # the whole video
    .venv/bin/python scripts/make_tutorial.py basic_edits --voice    # only speak the lines
    .venv/bin/python scripts/make_tutorial.py basic_edits --no-record  # run it, unrecorded

Everything is kept in ~/editbrain-tutorials ($EDITBRAIN_TUTORIALS): media/ (the clips,
with their credits), voice/ (each line spoken, by its text), config/ (the tutorial
engine's own settings: never yours, never the checks'), projects/, runs/ (each run's
recording and log) and out/<name>.mp4.

The run takes the screen: editbrain maximized on monitor $TUTORIAL_MONITOR (DP-1), which
should be on a workspace whose windows float (workspace 9 on Omarchy, as the checks), and
recorded from it with gpu-screen-recorder (FFmpeg where that isn't installed), with the
sound editbrain plays, and takes the mouse: the pointer in the video is the real one. Quit nothing:
the tutorial's engine has its own socket and settings.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "python"), os.path.join(REPO, "python", "editbrain_api")]

HOME = os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials")
CONFIG = os.path.join(HOME, "config")
SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "editbrain-tutorials", "engine.sock")
LOCATION = "tutorials"
VOICE, ACCENT = "f1", "english"
FPS = 24
FLICKS_PER_FRAME = 705600000 // FPS
CARD_S, CREDIT_S = 3.0, 5.0
MONITOR = os.environ.get("TUTORIAL_MONITOR", "DP-1")
SHOTS = os.environ.get("TUTORIAL_SHOTS")  # a folder: the screen after each line kept there, as numbered sheets, to look over a try-out
FAST = bool(os.environ.get("TUTORIAL_FAST"))  # a try-out: the lines not waited out (with --no-record)

# Footage that is a project of its own, not a folder of clips (MEDIA names it): a copy of
# a project with a scene's dailies in it, kept in ~/editbrain-tutorials/<folder> with its
# library, and made ready once (--footage) as footage/<name>/<name>.ebp, which each run
# starts from a fresh copy of. "clips": each clip the tutorials load, by its media's
# number in that library, and its name in the bin they open.
FOOTAGE = {
    "scene16": {
        "folder": "cosmonaut", "bin": "Scene 16",
        "clips": {47: "Wide 1", 45: "Wide 2", 44: "Wide 3", 42: "Wide 4",
                  36: "Jacket CU 1", 38: "Jacket CU 2", 37: "Jacket CU 3",
                  40: "Cap CU 1", 41: "Cap CU 2", 39: "Cap CU 3",
                  49: "Woman 1", 48: "Woman 2"},
        "credit": [("Footage: The Cosmonaut, Riot Cinema Collective", 36, -40),
                   ("Creative Commons Attribution-NonCommercial-ShareAlike 3.0", 32, 20), ("Narrated by an editbrain stock voice", 28, 80)],
    },
    # The same takes named by slate (scene 16; setups A the wide shot, B on the woman, C on
    # the man in the cap, D on the man in the jacket), for the script's page and performances.
    "takes": {
        "folder": "cosmonaut", "bin": "Scene 16",
        "clips": {47: "16A-1", 45: "16A-2", 44: "16A-3", 42: "16A-4", 49: "16B-1", 48: "16B-2",
                  40: "16C-1", 41: "16C-2", 39: "16C-3", 36: "16D-1", 38: "16D-2", 37: "16D-3"},
    },
    # Take 3 of the second setup as it was shot: two cameras at once and the recorder's sound.
    "shoot": {
        "folder": "cosmonaut", "bin": "Take 3",
        "clips": {39: "Camera A", 37: "Camera B", 31: "Recorder"},
    },
}
for _f in FOOTAGE.values():
    _f.setdefault("credit", FOOTAGE["scene16"]["credit"])
BRIDGE_CREDIT = [("Footage: Tears of Steel (c) Blender Foundation, mango.blender.org", 36, -40),
                 ("Creative Commons Attribution 3.0", 32, 20), ("Narrated by an editbrain stock voice", 28, 80)]


def footage_project(name):
    return os.path.join(HOME, "footage", name, f"{FOOTAGE[name]['bin']}.ebp")


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def svg_png(svg, png, w, h):
    """A drawing made a picture: with rsvg-convert where it is installed, else with Qt."""
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h), "-o", png, svg], check=True)
        return
    code = ("import sys; from PySide6 import QtCore, QtGui, QtSvg; app = QtGui.QGuiApplication([]); "
            "r = QtSvg.QSvgRenderer(sys.argv[1]); i = QtGui.QImage(int(sys.argv[3]), int(sys.argv[4]), QtGui.QImage.Format_ARGB32); "
            "i.fill(0); p = QtGui.QPainter(i); r.render(p); p.end(); sys.exit(0 if r.isValid() and i.save(sys.argv[2]) else 1)")
    subprocess.run([sys.executable, "-c", code, svg, png, str(w), str(h)], check=True, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))


PARTS = "footage-parts.txt"  # in a footage folder: its library's parts that hold the footage, one a line


def footage_parts(folder):
    """The library parts in a footage folder (each a folder with a catalog)."""
    d = os.path.join(HOME, folder)
    return sorted(p for p in os.listdir(d) if os.path.exists(os.path.join(d, p, "catalog.db"))) if os.path.isdir(d) else []


def fresh_library(name):
    """What earlier runs put in footage `name`'s library removed, before the engine starts:
    a run's ingests, titles and voice-overs go in a part of their own beside the footage's,
    and a file left there makes the next run's ingest ask whether to replace it."""
    folder = FOOTAGE[name]["folder"]
    kept = os.path.join(HOME, folder, PARTS)
    if not os.path.exists(kept):
        return
    keep = set(open(kept).read().split("\n"))
    for p in footage_parts(folder):
        if p not in keep:
            shutil.rmtree(os.path.join(HOME, folder, p))


# What a script may name: every command, and every key with what it runs (the keymap's
# and each panel's own), read from the shell's source so no screen is needed.

def known():
    import glob
    import re
    import editbrain_shell.shell  # noqa: F401  (every module's commands registered, those made in loops too)
    from editbrain_shell import actions as A
    src = os.path.join(REPO, "python", "editbrain_shell")
    names = set(A.ACTIONS)
    keys = {k: (v["action"] if isinstance(v, dict) else v) for k, v in A.DEFAULT["anywhere"].items()}
    for f in glob.glob(os.path.join(src, "**", "*.py"), recursive=True):
        s = open(f).read()
        names |= set(re.findall(r'action\(\s*"([a-z0-9_.]+)"', s))
        if os.sep + "kinds" + os.sep in f:
            for block in re.findall(r"\n    keys = \{(.*?)\n\n", s, re.S):
                for k, v in re.findall(r'"([^"]+)": "([a-z0-9_]+\.[a-z0-9_]+)"', block):
                    keys.setdefault(k, v)
    return names, keys


SPECIAL_KEYS = {"space": "Space", "enter": "Return", "return": "Return", "escape": "Escape", "tab": "Tab", "backspace": "Backspace",
                "delete": "Delete", "home": "Home", "end": "End", "arrowleft": "Left", "arrowright": "Right", "arrowup": "Up",
                "arrowdown": "Down", ",": "Comma", ".": "Period", "/": "Slash", "\\": "Backslash", "=": "Equal", "-": "Minus",
                "[": "BracketLeft", "]": "BracketRight", "`": "QuoteLeft", ";": "Semicolon", "'": "Apostrophe",
                "plus": "Plus", "minus": "Minus"}


def qt_key(name):
    """A key as the keymap writes it ("ctrl+z", "alt+=", "num5", "\\") as Qt's key and
    modifiers; KeyError for one it can't press."""
    from PySide6 import QtCore
    K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
    mods = M.NoModifier
    parts = name.split("+") if name not in ("+",) else ["+"]
    if len(parts) > 1 and parts[-1] == "":  # "ctrl++"
        parts = parts[:-2] + ["+"]
    for p in parts[:-1]:
        mods |= {"ctrl": M.ControlModifier, "shift": M.ShiftModifier, "alt": M.AltModifier}[p]
    k = parts[-1]
    if k.startswith("num") and len(k) > 3:
        mods |= M.KeypadModifier
        k = {"enter": "enter", "plus": "plus", "minus": "minus"}.get(k[3:], k[3:])
        if k == "enter":
            return K.Key_Enter, mods
    qname = SPECIAL_KEYS.get(k) or k.upper()
    if not hasattr(K, f"Key_{qname}"):
        raise KeyError(name)
    return getattr(K, f"Key_{qname}"), mods


def check(t, name):
    """What is wrong with a tutorial's script, in words (nothing: it may be recorded)."""
    import tutorials as T
    names, keys = known()
    media = os.path.join(HOME, "media", t.MEDIA)
    if t.MEDIA in FOOTAGE:
        media = os.path.dirname(footage_project(t.MEDIA))
        clips = set(FOOTAGE[t.MEDIA]["clips"].values())
    else:
        clips = {os.path.splitext(f)[0] for f in os.listdir(media)} if os.path.isdir(media) else set()
    bad = []
    # What the run makes on the way (Sam's bin and sequence) can be loaded too.
    clips |= {s.name for s in [*getattr(t, "SETUP", []), *(x for ln in T.said(t) for x in ln.do)] if isinstance(s, T.Other) and s.name}
    clips |= set(getattr(t, "MAKES", ()))  # clips the run brings in
    if getattr(t, "KIND", "") == "explainer":
        shown = set()
        for item in t.LINES:
            if isinstance(item, T.Scene):
                if item.name not in t.SCENES:
                    bad.append(f"no scene {item.name!r}")
                scene = t.SCENES.get(item.name, {})
            else:
                bad += [f"no part {i!r} in its scene" for s in item.do if isinstance(s, T.Show) for i in s.ids if i not in scene]
        secs = T.estimate(t)
        if not 60 <= secs <= 240:
            bad.append(f"about {secs:.0f} s")
        return secs, bad
    for ln in t.LINES:
        for s in [x for d in ln.do for x in ([d.step, *d.inner] if isinstance(d, T.With) else [d])]:
            if isinstance(s, (T.Key, T.Hold)):
                if s.key not in keys and s.key not in ("enter", "escape", "tab"):
                    bad.append(f"no key {s.key!r} ({ln.text[:40]})")
                try:
                    qt_key(s.key)
                except KeyError:
                    bad.append(f"the runner can't press {s.key!r}")
            if isinstance(s, T.Track) and not re.fullmatch(r"[VA][1-9][0-9]*", s.name):
                bad.append(f"no track {s.name!r} ({ln.text[:40]})")
            if isinstance(s, T.Engine):
                from editbrain.client import Engine as E
                if not hasattr(E, s.call):
                    bad.append(f"no engine call {s.call!r}")
            if isinstance(s, T.Run) and s.action not in names:
                bad.append(f"no command {s.action!r}")
            if isinstance(s, T.Load) and clips and s.clip not in clips:
                bad.append(f"no clip {s.clip!r} in {t.MEDIA}")
            if isinstance(s, T.Choose) and clips:
                bad += [f"no clip {n!r} in {t.MEDIA}" for n in s.names if n not in clips]
    if not os.path.isdir(media):
        bad.append(f"its footage, {media}, isn't there yet")
    secs = T.estimate(t)
    if not 60 <= secs <= 180:
        bad.append(f"about {secs:.0f} s: keep it to one to three minutes")
    return secs, bad


# The voice: each line spoken once, kept by its text.

# Words the voice says wrongly, spelled as it should say them; the scripts keep the real
# word. "record" as in the record monitor is said as the verb, re-CORD
# ("reCORD" chosen by ear of five spellings).
SAY_AS = {"record": "reCORD"}


def spoken(text):
    """A line as the voice is given it: SAY_AS's words respelled, a capital kept."""
    for word, said in SAY_AS.items():
        text = re.sub(rf"\b{word}\b", lambda m: (said[0].upper() + said[1:]) if m.group()[0].isupper() else said, text, flags=re.I)
    return text


def voice_path(text):
    h = hashlib.sha1(f"{VOICE}/{ACCENT}/{spoken(text)}".encode()).hexdigest()[:16]
    return os.path.join(HOME, "voice", f"{h}.wav")


def speak(lines):
    """Every line spoken (those not spoken already); {text: (path, seconds)}."""
    import speech_run as S  # python/speech_run.py: the speech worker run directly
    os.makedirs(os.path.join(HOME, "voice"), exist_ok=True)
    out, todo = {}, []
    for ln in lines:
        p = voice_path(ln.text)
        if os.path.exists(p) and os.path.exists(p + ".json"):
            out[ln.text] = (p, json.load(open(p + ".json"))["seconds"])
        else:
            todo.append(ln.text)
    if todo:
        ok, why = S.ready()
        if not ok:
            raise SystemExit(f"the speech worker isn't ready: {why}")
        voice = S.stock_voice(VOICE, ACCENT)
        tmp = os.path.join(HOME, "voice", "tmp")
        with S.Speech() as sp:
            for i, text in enumerate(todo, 1):
                say(f"speaking line {i} of {len(todo)}: {text}")
                shutil.rmtree(tmp, ignore_errors=True)
                r = sp.call("vo", voice=voice, paragraphs=[[spoken(text)]], out_dir=tmp)["paragraphs"][0]
                p = voice_path(text)
                shutil.move(r["path"], p)
                json.dump({"text": text, "seconds": r["seconds"], "match": [s.get("match") for s in r["sentences"]]}, open(p + ".json", "w"))
                out[text] = (p, r["seconds"])
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# The tutorial's own engine.

def stop_engine(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()


def engine(config=CONFIG, sock=SOCK, log="engine.log"):
    """The tutorial engine (started if it isn't running), its settings in `config` with the
    location its libraries go in."""
    from editbrain.client import Engine
    CONFIG = config
    SOCK = sock
    os.makedirs(CONFIG, exist_ok=True)
    os.makedirs(os.path.join(HOME, "library"), exist_ok=True)
    conf = os.path.join(CONFIG, "engine.conf")
    have = open(conf).read() if os.path.exists(conf) else ""
    if f"location {LOCATION} =" not in have:
        with open(conf, "a") as f:
            f.write(f"location {LOCATION} = {os.path.join(HOME, 'library')}\n")
    for f in FOOTAGE.values():  # a footage project's library, in its folder
        if os.path.isdir(os.path.join(HOME, f["folder"])) and f"location {f['folder']} =" not in have:
            with open(conf, "a") as c:
                c.write(f"location {f['folder']} = {os.path.join(HOME, f['folder'])}\n")
    if "output_folder =" not in have:  # renders and saved frames, not in the user's ~/Videos
        os.makedirs(os.path.join(HOME, "renders"), exist_ok=True)
        with open(conf, "a") as f:
            f.write(f"output_folder = {os.path.join(HOME, 'renders')}\n")
    try:
        return Engine(SOCK)
    except OSError:
        pass
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    # The narration's clips are English and short: whisper told to hear English (left to
    # guess, it heard a 3 s line as Norwegian, and no words).
    env = dict(os.environ, EDITBRAIN_CONFIG=CONFIG, EDITBRAIN_SOCKET=SOCK, EDITBRAIN_TRANSCRIBE_LANGUAGE="en")
    p = subprocess.Popen([os.path.join(REPO, "target/release/editbrain-engine")], cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                         stdout=open(os.path.join(HOME, log), "a"), stderr=subprocess.STDOUT, start_new_session=True)
    # Stopped when the run ends: an engine left running looks like the user's editbrain to the
    # checks, which then won't run.
    atexit.register(stop_engine, p)
    for _ in range(200):
        try:
            return Engine(SOCK)
        except OSError:
            time.sleep(0.1)
    raise SystemExit("the tutorial engine did not start (see ~/editbrain-tutorials/engine.log)")


def project(e, t, name):
    """A fresh project with the tutorial's clips in its bin; {clip name: id}."""
    path = os.path.join(HOME, "projects", f"{name}.ebp")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        e.close_project()
    except Exception:  # noqa: BLE001  (none open)
        pass
    # The tutorial's own and any it makes (CLEAR: a run stopped part way leaves them, and
    # the next can't make them again).
    for p in [path, *(os.path.expanduser(c) for c in getattr(t, "CLEAR", ()))]:
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(p + ext):
                os.remove(p + ext)
        shutil.rmtree(os.path.splitext(p)[0] + " Bins", ignore_errors=True)
    if t.MEDIA in FOOTAGE:
        return path, from_footage(e, t.MEDIA, path)
    e.open_project(path)
    media = os.path.join(HOME, "media", t.MEDIA)
    files = sorted(os.path.join(media, f) for f in os.listdir(media) if f.endswith((".mov", ".mxf", ".mp4")))
    jobs = e.ingest("", files, location=LOCATION, transcribe=False, bin=t.BIN)
    want = {(str(j["library"]), int(j["job"])) for j in jobs}
    say(f"ingesting {len(files)} clips")
    t0 = time.time()
    while time.time() - t0 < 600:
        st = {(str(j.library), int(j.job)): j.state for j in e.status().ingest if (str(j.library), int(j.job)) in want}
        if len(st) == len(want) and all(s in ("done", "rejected", "failed") for s in st.values()):
            break
        time.sleep(0.5)
    bad = [k for k, s in st.items() if s != "done"]
    if bad:
        raise SystemExit(f"{len(bad)} clips didn't ingest")
    for _ in range(100):  # the clips are made once each file is in
        clips = {o["props"].get("editbrain.name"): o["id"] for o in e.objects(kinds=["editbrain.clip"])}
        if len(clips) >= len(files):
            return path, clips
        time.sleep(0.2)
    raise SystemExit(f"only {len(clips)} of {len(files)} clips were made")


def all_clips(e, least=1):
    """Every clip of the open project by name, once its bins are read (they are read in
    the background after it opens)."""
    seen, same = -1, 0
    for _ in range(300):
        clips = {o["props"].get("editbrain.name"): o["id"] for o in e.objects(kinds=["editbrain.clip"])}
        same = same + 1 if len(clips) == seen else 0
        seen = len(clips)
        if seen >= least and same >= 5:
            return clips
        time.sleep(0.2)
    raise SystemExit(f"the project's bins weren't read: {seen} clips")


def from_footage(e, name, path):
    """A fresh copy of footage project `name` at `path`, opened; {clip name: id}."""
    src = footage_project(name)
    if not os.path.exists(src):
        raise SystemExit(f"the footage project {src} isn't made yet: --footage {name}")
    e.copy_project(src, path)
    e.open_project(path)
    return all_clips(e, len(FOOTAGE[name]["clips"]))


def make_footage(name):
    """Footage project `name` made ready from the project copied into its folder: a copy
    of it with the clips the tutorials load named and gathered in one bin."""
    f = FOOTAGE[name]
    found = sorted(p for p in os.listdir(os.path.join(HOME, f["folder"])) if p.endswith(".ebp")) if os.path.isdir(os.path.join(HOME, f["folder"])) else []
    dst = footage_project(name)
    if len(found) != 1:
        raise SystemExit(f"{os.path.join(HOME, f['folder'])} should hold one project, copied there with its media "
                         f"(Copy project and media, a replacement): {found or 'none there'}")
    src = os.path.join(HOME, f["folder"], found[0])
    if not os.path.exists(os.path.join(HOME, f["folder"], PARTS)):  # the parts the copy came with
        with open(os.path.join(HOME, f["folder"], PARTS), "w") as k:
            k.write("\n".join(footage_parts(f["folder"])))
    e = engine()
    try:
        e.close_project()
    except Exception:  # noqa: BLE001  (none open)
        pass
    shutil.rmtree(os.path.dirname(dst), ignore_errors=True)
    os.makedirs(os.path.dirname(dst))
    e.copy_project(src, dst)
    e.open_project(dst)
    all_clips(e, len(f["clips"]))
    ids = []
    for o in e.objects(kinds=["editbrain.clip"]):
        tracks = o["props"].get("editbrain.tracks") or []
        for tr in tracks[:1]:  # by its first track's media (a recorder's clip has sound only)
            n = str(tr.get("media") or "").rpartition("#")[2]
            if n.isdigit() and int(n) in f["clips"] and f["clips"][int(n)] not in dict(ids):
                e.set_property(o["id"], "editbrain.name", f["clips"][int(n)])
                ids.append((f["clips"][int(n)], o["id"]))
    if len(ids) != len(f["clips"]):
        raise SystemExit(f"{len(ids)} of {len(f['clips'])} clips found in {src}")
    ids = [i for _, i in sorted(ids)]
    for b in e.objects(kinds=["editbrain.bin"]):
        held = b["props"].get("editbrain.contents") or []
        if set(held) & set(ids):
            e.set_property(b["id"], "editbrain.contents", [i for i in held if i not in ids])
    e.add_object("editbrain.bin", {"editbrain.name": f["bin"], "editbrain.contents": ids})
    e.save_project()
    e.close_project()
    say(f"made {dst}: {len(ids)} clips in the bin {f['bin']}")


# The run.

class Runner:
    def __init__(self, t, e, clips, lines):
        from PySide6 import QtCore, QtWidgets
        from editbrain_shell import layout as L
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        self.t, self.e, self.clips, self.lines = t, e, clips, lines
        self.full = False
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(self.app)
        e.set_preference("shell.layout", L.default())
        from editbrain_shell import correction as CO
        e.set_preference(CO.LAYOUT, remove=True)  # a run stopped in the Color layout: the next starts out of it
        # Every run alike: the first clip of another format into the sequence asks only in
        # a tutorial that answers it (Basic edits shows it); every other keeps the sequence's.
        import tutorials as T
        from editbrain_shell import actions as A
        steps = [*getattr(t, "SETUP", []), *(s for ln in lines for s in ln.do)]
        if any(isinstance(s, T.Answer) and s.key in ("keep", "match", "always_keep", "always_match") for s in steps):
            e.set_preference(A.MATCH_FIRST, remove=True)
        else:
            e.set_preference(A.MATCH_FIRST, "keep")
        self.sh = Shell(e)
        self.settle(2.0)
        w = self.sh.windows[0]
        # On the monitor that is recorded, filling it (no title bar or desktop panel in the video).
        screen = next((sc for sc in self.app.screens() if sc.name() == MONITOR), None)
        if screen is not None:
            if w.windowHandle() is not None:
                w.windowHandle().setScreen(screen)
            w.setGeometry(screen.geometry())
            self.settle(0.3)
            w.showFullScreen()
            self.settle(1.0)
            if w.screen().name() != MONITOR:  # the window manager kept it where it opened
                w.showNormal()
                self.settle(0.5)
                w.windowHandle().setScreen(screen)
                w.setGeometry(screen.geometry())
                self.settle(0.5)
                w.showFullScreen()
                self.settle(1.0)
            say(f"the window is on {w.screen().name()}")
            self.full = True
        else:
            w.showMaximized()
        self.settle(1.0)
        self.bins = self.sh.widgets["bins"].instance
        b = next(o["id"] for o in e.objects(kinds=["editbrain.bin"]) if o["props"].get("editbrain.name") == t.BIN)
        self.bin = self.bins.open_bin(b)
        self.settle(1.0)
        s = getattr(t, "SEQUENCE", None)
        self.sequence = None  # the sequence made here (sequences aren't objects: named() can't find them)
        self.made = {}  # every sequence the run made (Sam's too), by name
        if s:
            self.bin.ctx.run("editbrain.new_sequence", name=s["name"], size=tuple(s["size"]), rate=tuple(s["rate"]))
            self.settle(1.0)
            self.sequence = next((m.sequence for m in e.status().monitors if m.monitor == 1), 0) or None
            if self.sequence:
                self.made[s["name"]] = self.sequence
        self.caption = Caption(self.sh.ctx if hasattr(self.sh, "ctx") else self.bin.ctx, w)
        self.QtCore = QtCore
        self.log = []
        self.cuts = []  # (from, to, caption): stretches of the run cut from the video
        self.pointer = Pointer(self)
        self.t0 = time.perf_counter()

    def settle(self, secs=0.1):
        from PySide6 import QtCore
        end = time.perf_counter() + secs
        while time.perf_counter() < end:
            self.app.processEvents()
            # What the shell let go (deleteLater) goes, as under the shell's own event loop:
            # processEvents alone never deletes it (a list redrawn kept its old Add… button).
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            time.sleep(0.005)

    def now(self):
        return time.perf_counter() - self.t0

    # What a line does.

    def qkey(self, name):
        return qt_key(name)

    def title_of(self, key):
        """What `key` does where it lands: the focused panel's own key first (Ctrl+F in the
        Transcript panel finds words; elsewhere it searches Help), else the keymap's."""
        from editbrain_shell import actions as A
        name = None
        host = self.sh.widgets.get(self.sh.focused)  # the panel the shell gives keys to
        inst = getattr(host, "instance", None)
        if inst is not None:
            name = (getattr(inst, "keys", None) or {}).get(key)
            if isinstance(name, dict):
                name = name.get("action")
        name = name or known()[1].get(key)
        a = A.ACTIONS.get(name) if name else None
        return a.title.rstrip("…") if a else ""

    def press(self, key, caption=""):
        from PySide6.QtTest import QTest
        from editbrain_shell import actions as A
        self.caption.show_key(A.shown(key), caption or self.title_of(key))
        k, mods = self.qkey(key)
        if FAST:
            f = self.app.focusWidget()
            say(f"  {key}: the keys are a {type(f).__name__}'s, the shell's panel {self.sh.focused}")
        QTest.keyClick(self.sh.windows[0], k, mods)
        self.settle(0.35)

    def do(self, step):
        self.step(step)
        w = self.sh.windows[0]
        if self.full and not w.isFullScreen():  # a layout put the window back as it keeps it
            w.showFullScreen()
            self.settle(0.8)

    def step(self, step):
        from PySide6 import QtCore
        from PySide6.QtTest import QTest
        import tutorials as T
        at = None if self.pointer.quiet else self.aim(step)
        self.pointer.to(at)
        if isinstance(step, T.Key):
            self.press(step.key, step.caption)
        elif isinstance(step, T.Hold):
            self.press(step.key)
            self.settle(step.seconds)
            self.press("k")
        elif isinstance(step, T.Load):
            cid = self.clips.get(step.clip) or self.made.get(step.clip) or self.named(step.clip)  # a clip, a sequence made in the run, or a clip it brought in
            self.bin.select([cid])
            self.settle(0.4)
            self.caption.show_key("Double-click", f"Load {step.clip}")
            self.pointer.click(double=True)
            self.bin.ctx.run("bin.load")
            self.settle(0.6)
        elif isinstance(step, (T.Press, T.Tick, T.Fill)):
            self.in_panel(step)
        elif isinstance(step, T.Track):
            tl = self.sh.widgets["timeline"].instance
            if step.source:
                on = step.name not in tl.source_off
                tl.toggle_source(step.name)
            else:
                track = next(x for x in tl.tracks if x["label"] == step.name)
                on = track["id"] not in tl.tracks_off
                tl.toggle_track(track["id"])
            self.caption.show_key("Click", f"{'Source ' if step.source else ''}{step.name} {'off' if on else 'on'}")
            self.pointer.click()
            self.settle(0.6)
        elif isinstance(step, T.Choose):
            self.caption.show_key("Control-click" if len(step.names) > 1 else "Click", ", ".join(step.names))
            ids = [self.named(n) for n in step.names]
            for n, cid in enumerate(ids):  # each clicked in turn, the choice growing
                self.pointer.to(self.clip_point(cid), 0.5)
                self.pointer.click()
                self.bin.select(ids[:n + 1])
                self.settle(0.15)
            self.bin.select(ids)
            self.settle(0.8)
        elif isinstance(step, T.Focus):
            w = self.sh.widgets[self.bin.ctx.panel["id"] if step.panel == "bin" else step.panel]  # "bin": the bin open
            self.pointer.click()
            QTest.mouseClick(w, QtCore.Qt.MouseButton.LeftButton)
            self.settle(0.3)
        elif isinstance(step, T.Seek):
            f = round(step.seconds * FPS)
            self.pointer.click()
            self.e.seek_frame(f)
            self.settle(0.4)
            mon = next((m for m in self.e.status().monitors if m.active), None)
            if mon is not None and mon.frame != f:  # said, so a step after it that fails is understood
                say(f"  seek to frame {f} left the {'record' if mon.monitor == 1 else 'source'} monitor at {mon.frame} (end {mon.end_frame})")
        elif isinstance(step, T.Wait):
            self.settle(step.seconds)
        elif isinstance(step, T.Pick):
            from PySide6 import QtWidgets
            box = next((c for c in self.app.allWidgets() if isinstance(c, QtWidgets.QComboBox) and c.isVisible()
                        and c.findText(step.choice) >= 0), None)
            if box is None:
                raise SystemExit(f"no list on the screen with the choice {step.choice!r}")
            n = box.findText(step.choice)
            self.caption.show_key("Click", step.choice)
            self.pointer.to(box.mapToGlobal(box.rect().center()))
            self.pointer.click()
            box.showPopup()
            self.settle(0.5)
            view = box.view()
            self.pointer.to(view.viewport().mapToGlobal(view.visualRect(box.model().index(n, box.modelColumn())).center()), 0.5)
            self.pointer.click()
            box.setCurrentIndex(n)
            box.hidePopup()
            self.settle(0.3)
            for _ in range(4):  # a list that stayed up is put away
                pop = self.app.activePopupWidget()
                if pop is None:
                    break
                pop.hide()
                self.settle(0.1)
            box.setFocus()
            self.settle(0.3)
        elif isinstance(step, T.Click):
            g = self.place(step.where, step.at)
            self.caption.show_key(step.caption or self.click_words(step), "")
            self.pointer.to(g)
            self.pointer.click(double=step.double)
            btn = self.button(step.button)
            if step.menu:  # the click opens a menu, which is walked while it waits
                self.later(lambda: self.walk_popup(step.menu, point=step.point), lambda: self.app.activePopupWidget() is not None)
            w = self.mouse("press", g, button=btn, mods=step.mods)
            self.mouse("release", g, w, button=btn, mods=step.mods)
            if step.menu:
                for _ in range(100):
                    if not self._later.isActive() and self.app.activePopupWidget() is None:
                        break
                    self.settle(0.1)
                self._later.stop()
                self.raise_failed()
            if step.double:
                self.mouse("double", g, w, button=btn, mods=step.mods)
                self.mouse("release", g, w, button=btn, mods=step.mods)
            self.settle(0.5)
        elif isinstance(step, T.Drag):
            a, b = self.place(step.where, step.at), self.place(step.where, step.to)
            self.caption.show_key(step.caption or ("Drag" if not step.mods else f"{step.mods.title()}-drag"), "")
            self.pointer.to(a)
            if step.real:
                self.pointer.real_drag(a, b, step.seconds)
            else:
                self.pointer.drag(a, b, step.seconds, step.mods)
            self.settle(0.5)
        elif isinstance(step, T.Context):
            g = self.place(step.where, step.at)
            self.caption.show_key("Right-click", " ▸ ".join(step.path))
            self.pointer.to(g)
            self.pointer.click()
            self.context(g, step.path, step.hold)
            self.settle(0.4)
        elif isinstance(step, T.Row):
            self.row(step)
        elif isinstance(step, T.Find):
            w, r = self.worded(self.panel_widget(step.panel), step.words)
            self.reveal(w)
            self.pointer.to(w.mapToGlobal(r.center()))
            sec = w
            while sec is not None and not hasattr(sec, "is_open"):
                sec = sec.parentWidget()
            if sec is not None and not sec.is_open():  # a folded section's heading: clicked open
                self.caption.show_key("Click", step.words)
                self.pointer.click()
                sec.toggle()
                self.settle(0.3)
                self.reveal(sec)
            self.settle(0.5)
        elif isinstance(step, T.With):
            self.with_box(step)
        elif isinstance(step, T.Type):
            w = self.app.focusWidget() or self.sh.windows[0]
            if FAST:
                say(f"  typing into a {type(w).__name__}" + (f" holding {w.text()!r}, {w.selectedText()!r} chosen" if hasattr(w, "selectedText") else ""))
            for ch in step.text:
                QTest.keyClicks(w, ch)
                self.settle(0.05)
            if step.enter:
                QTest.keyClick(w, QtCore.Qt.Key.Key_Return)
            self.settle(0.3)
        elif isinstance(step, T.Other):
            self.other(step)
        elif isinstance(step, T.WaitFor):
            self.wait_for(step)
        elif isinstance(step, T.Answer):
            self.sh.answers.append(step.key)
            if step.caption:
                self.caption.show_key("", step.caption)
        elif isinstance(step, T.OpenBin):
            b = self.resolve(f"@bin:{step.name}")  # a bin (the run's sequence may share its name)
            self.caption.show_key("Double-click", step.name)
            self.pointer.click(double=True)
            for _ in range(20):  # a project just opened: the Bins panel has its bins a moment later
                self.bin = self.bins.open_bin(b)
                if self.bin is not None:
                    break
                self.settle(0.25)
            else:
                raise SystemExit(f"the bin {step.name!r} didn't open")
            self.settle(1.0)
        elif isinstance(step, T.Engine):
            self.caption.show_key("", step.caption or step.call)
            getattr(self.e, step.call)(**{k: self.resolve(v) for k, v in self.path_args(step.args).items()})
            self.settle(0.8)
        elif isinstance(step, T.Run):
            from editbrain_shell import actions as A
            a = A.ACTIONS.get(step.action)
            self.caption.show_key("", a.title if a else step.action)
            if at is not None:  # its button clicked, else its menu opened down to it
                if self.button_for(step.action, step.args) is not None:
                    self.pointer.click()
                else:
                    self.walk_menu(self.menu_path(step.action))
            args = {k: self.resolve(v) for k, v in self.path_args(step.args).items()}
            self.ctx().run(step.action, **args)
            self.settle(0.4)

    def ctx(self):
        """A panel's context to run commands through: the open bin's while its panel is
        there, else the Bins panel's, else any panel's (a layout without bins)."""
        live = {id(h.instance): h.instance for h in self.sh.widgets.values() if getattr(h, "instance", None) is not None}
        for inst in (self.bin, self.bins):
            if inst is not None and id(inst) in live:
                return inst.ctx
        if "bins" in self.sh.widgets:  # the layout came back: its Bins panel is another
            self.bins = self.sh.widgets["bins"].instance
            return self.bins.ctx
        return next(iter(live.values())).ctx

    # Where the pointer goes for a step.

    def clip_point(self, cid):
        """The middle of a clip's row or frame in the open bin, on the screen (None when it
        isn't drawn: under a stack's top, scrolled away)."""
        from PySide6 import QtCore
        b = self.bin
        if b.views.currentWidget() is b.frames:
            r = b.frames.open_rects.get(cid) if b.frames.open is not None else None  # a take in the stack that is open
            r = r if r is not None else b.frames.rect_of(cid)
            if r is None:
                return None
            vp = b.frames.viewport().rect()
            seen = r.translated(-b.frames.offset())
            if not QtCore.QRectF(vp).contains(seen):  # partly out of view: scrolled to, as a hand would
                for bar, lo, hi, a, z in ((b.frames.horizontalScrollBar(), seen.left(), seen.right(), vp.left(), vp.right()),
                                          (b.frames.verticalScrollBar(), seen.top(), seen.bottom(), vp.top(), vp.bottom())):
                    if lo < a:
                        bar.setValue(bar.value() + int(lo - a) - 8)
                    elif hi > z:
                        bar.setValue(bar.value() + int(hi - z) + 8)
                self.settle(0.2)
            c = (r.center() - b.frames.offset()).toPoint()
            return b.frames.viewport().mapToGlobal(c) if b.frames.viewport().rect().contains(c) else None
        n = next((n for n, row in enumerate(b.model.rows) if row["id"] == cid), None)
        if n is None:
            return None
        r = b.table.visualRect(b.model.index(n, 0))
        c = QtCore.QPoint(r.left() + min(r.width() // 2, 60), r.center().y())
        return b.table.viewport().mapToGlobal(c) if b.table.viewport().rect().contains(c) else None

    def track_point(self, step):
        tl = self.sh.widgets["timeline"].instance
        cv = tl.canvas
        if step.source:
            r = next(r for n, r in cv.source_buttons() if n == step.name)
        else:
            r = next(cv.track_box(tr, top, lh) for tr, top, lh in cv.lanes() if tr["label"] == step.name)
        return cv.mapToGlobal(r.center().toPoint())

    def bar_point(self, frame):
        """Where `frame` is on the bar under the active monitor."""
        from PySide6 import QtCore
        mon = next((m for m in self.e.status().monitors if m.active), None)
        if mon is None:
            return None
        bar = self.sh.widgets["record" if mon.monitor == 1 else "source"].instance.bar
        x = 6 + (frame / max(mon.end_frame, 1)) * (bar.width() - 12)
        return bar.mapToGlobal(QtCore.QPoint(int(min(max(x, 6), bar.width() - 6)), bar.height() // 2))

    def button_for(self, action, args=None):
        """A button on the screen that runs `action` (tagged with its name for F1; a choice
        of one, as a timeline tool, with the choice's name after it), or None."""
        from PySide6 import QtWidgets
        from editbrain_shell import help as H
        names = {action} | ({f"{action}_{args['name']}"} if isinstance((args or {}).get("name"), str) else set())
        for w in self.app.allWidgets():
            if isinstance(w, QtWidgets.QAbstractButton) and w.property(H.TAG) in names and w.isVisible() and w.window().isVisible() \
                    and not w.visibleRegion().isEmpty():
                return w
        return None

    def menu_path(self, action):
        """The menu bar's way to `action`: [the menu's title, ..., its entry], or None."""
        bar = self.sh.windows[0].menuBar()
        if not bar.isVisible():
            return None

        def find(menu, path):
            for a in menu.actions():
                if a.menu() is not None:
                    got = find(a.menu(), path + [a])
                    if got:
                        return got
                elif a.data() == action:
                    return path + [a]
            return None
        for top in bar.actions():
            if top.menu() is not None:
                got = find(top.menu(), [top])
                if got:
                    return got
        return None

    def aim(self, step):
        """Where on the screen a step's click lands, or None for one with no click."""
        import tutorials as T
        try:
            if isinstance(step, T.Load):
                return self.clip_point(self.clips.get(step.clip) or self.made.get(step.clip) or self.named(step.clip))
            if isinstance(step, T.Choose):
                return self.clip_point(self.named(step.names[0]))
            if isinstance(step, T.Focus):
                w = self.sh.widgets[self.bin.ctx.panel["id"] if step.panel == "bin" else step.panel]
                return w.mapToGlobal(w.rect().center())
            if isinstance(step, T.Track):
                return self.track_point(step)
            if isinstance(step, T.OpenBin):
                it = self.bins.items.get(self.resolve(f"@bin:{step.name}"))
                tree = self.bins.tree
                return tree.viewport().mapToGlobal(tree.visualItemRect(it).center()) if it is not None else None
            if isinstance(step, T.Seek):
                return self.bar_point(round(step.seconds * FPS))
            if isinstance(step, (T.Click, T.Drag, T.Context)):
                return self.place(step.where, step.at)
            if isinstance(step, T.With):
                return self.aim(step.step)
            if isinstance(step, T.Run):
                b = self.button_for(step.action, step.args)
                if b is not None:
                    return b.mapToGlobal(b.rect().center())
                path = self.menu_path(step.action)
                if path:
                    bar = self.sh.windows[0].menuBar()
                    return bar.mapToGlobal(bar.actionGeometry(path[0]).center())
        except Exception as ex:  # noqa: BLE001  (nowhere to point: the step is still done)
            say(f"  no place to point for {step}: {ex}")
        return None

    def walk_menu(self, path):
        """The menus opened down to an entry, the pointer on each on the way, then closed:
        the command itself is run by the step, with what the script gives it."""
        from PySide6 import QtCore
        from PySide6.QtTest import QTest
        bar = self.sh.windows[0].menuBar()
        at = bar.actionGeometry(path[0]).center()
        self.pointer.to(bar.mapToGlobal(at))
        self.pointer.click()
        menu, opened = path[0].menu(), [path[0].menu()]
        QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, pos=at)
        self.settle(0.35)
        if not menu.isVisible():  # the bar took the click as closing the menu it thought open
            QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, pos=at)
            self.settle(0.35)
        for a in path[1:]:
            if not menu.isVisible():
                break
            r = menu.actionGeometry(a)
            self.pointer.to(menu.mapToGlobal(r.center()), 0.5)
            menu.setActiveAction(a)
            if a.menu() is not None:
                self.settle(0.45)
                if not a.menu().isVisible():
                    a.menu().popup(menu.mapToGlobal(r.topRight()))
                    self.settle(0.2)
                menu = a.menu()
                opened.append(menu)
            else:
                self.settle(0.25)
                self.pointer.click()
        for _ in range(8):  # closed as Esc closes them, so the bar knows none is open
            pop = self.app.activePopupWidget()
            if pop is None:
                break
            QTest.keyClick(pop, QtCore.Qt.Key.Key_Escape)
            self.settle(0.08)
        for m in reversed(opened):
            m.hide()
        bar.setActiveAction(None)
        self.settle(0.15)

    # The mouse itself: events given to the widget under a place, as the window system gives them.

    def button(self, name):
        from PySide6 import QtCore
        B = QtCore.Qt.MouseButton
        return {"left": B.LeftButton, "right": B.RightButton, "middle": B.MiddleButton}[name]

    def mods(self, names):
        from PySide6 import QtCore
        M = QtCore.Qt.KeyboardModifier
        m = M.NoModifier
        for n in (names or "").split("+"):
            if n:
                m |= {"ctrl": M.ControlModifier, "shift": M.ShiftModifier, "alt": M.AltModifier}[n]
        return m

    def mouse(self, kind, g, widget=None, button=None, mods="", held=True):
        """A mouse event at a place on the screen, given to the widget there (or `widget`,
        which has the mouse while its button is down); the widget it went to."""
        from PySide6 import QtCore, QtGui, QtWidgets
        Ty, B = QtCore.QEvent.Type, QtCore.Qt.MouseButton
        button = button or B.LeftButton
        w = widget or self.app.widgetAt(g)
        if w is None:
            raise SystemExit(f"nothing on the screen at {g.x()}, {g.y()}")
        local = QtCore.QPointF(w.mapFromGlobal(g))
        ty = {"press": Ty.MouseButtonPress, "release": Ty.MouseButtonRelease, "move": Ty.MouseMove, "double": Ty.MouseButtonDblClick}[kind]
        buttons = B.NoButton if kind == "release" or (kind == "move" and not held) else button
        ev = QtGui.QMouseEvent(ty, local, QtCore.QPointF(g), B.NoButton if kind == "move" else button, buttons, self.mods(mods))
        QtWidgets.QApplication.sendEvent(w, ev)
        return w

    def click_words(self, step):
        words = {"": "Click", "ctrl": "Control-click", "alt": "Alt-click", "shift": "Shift-click"}.get(step.mods, "Click")
        if step.button == "right":
            words = "Right-click"
        return ("Double-click" if step.double and not step.mods else words)

    def picture(self, role):
        """A monitor's picture widget, and where the picture is in it (fitted, centered)."""
        from PySide6 import QtCore
        pic = self.sh.widgets[role].instance.body.picture
        size = (getattr(self.t, "SEQUENCE", None) or {}).get("size") or (1920, 1080)
        k = min(pic.width() / size[0], pic.height() / size[1])
        w, h = size[0] * k, size[1] * k
        return pic, QtCore.QRectF((pic.width() - w) / 2, (pic.height() - h) / 2, w, h)

    def place(self, where, at):
        """A place a step names (tutorials.Click), as a point on the screen."""
        from PySide6 import QtCore, QtWidgets
        if where in ("record", "source"):
            pic, r = self.picture(where)
            return pic.mapToGlobal(QtCore.QPoint(int(r.left() + at[0] * r.width()), int(r.top() + at[1] * r.height())))
        if where == "title":
            # The title being edited: its block's corners are canvas pixels.
            ed = self.sh.title_edit
            pic, r = self.picture(ed.role)
            cw, ch = ed.info["canvas"]
            block = [tuple(c) for c in ed.layout["block"]]
            if at == "inside":
                x, y = sum(c[0] for c in block) / 4, sum(c[1] for c in block) / 4
            elif at == "corner":
                x, y = max(block, key=lambda c: c[0] + c[1])
            else:  # (x, y): parts of the canvas
                x, y = at[0] * cw, at[1] * ch
            return pic.mapToGlobal(QtCore.QPoint(int(r.left() + x / cw * r.width()), int(r.top() + y / ch * r.height())))
        if where == "timeline":
            cv = self.sh.widgets["timeline"].instance.canvas
            if at[0] == "level":  # ("level", track, frame): the level line of the sound item there
                _, track, frame = at
                top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["label"] == track)
                x = cv.x_of(round(frame * FLICKS_PER_FRAME))
                hit = cv.item_at(QtCore.QPointF(x, top + lh / 2))
                if hit is None:
                    raise SystemExit(f"no item on {track} at frame {frame}")
                return cv.mapToGlobal(QtCore.QPoint(int(x), round(cv.level_y(cv.owner.level_db(hit[1]), top, lh))))
            if at[0] in ("cut", "item"):
                # ("cut", track, n, y, pixels): the track's n-th cut (its item n's start), and
                # so far right of it; ("item", track, n, y): the middle of its item n.
                kind, track, n, y, *dx = at
                tr, top, lh = next(x for x in cv.lanes() if x[0]["label"] == track)
                it = tr["items"][n]
                f = it["start"] if kind == "cut" else it["start"] + it["dur"] / 2
                return cv.mapToGlobal(QtCore.QPoint(round(cv.x_of(f)) + (dx[0] if dx else 0), int(top + y * lh)))
            track, frame, y, *dx = at  # dx: so many pixels right of the frame (a side of a cut)
            top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["label"] == track)
            return cv.mapToGlobal(QtCore.QPoint(int(cv.x_of(round(frame * FLICKS_PER_FRAME))) + (dx[0] if dx else 0), int(top + y * lh)))
        if where == "header":
            # A button in a track's header in the timeline: (track, "mute"), "solo", "lock", "keys".
            cv = self.sh.widgets["timeline"].instance.canvas
            track, which = at
            tr, top, lh = next(x for x in cv.lanes() if x[0]["label"] == track)
            r = next((r for n, r in cv.header_buttons(tr, top, lh) if n == which), None)
            if r is None:
                raise SystemExit(f"no {which} button in {track}'s header")
            return cv.mapToGlobal(r.center().toPoint())
        if where == "bin":
            # The open bin: a clip's frame or row by its name; (name, "count") a stack's count on its top frame.
            name, part = (at, "") if isinstance(at, str) else at
            cid = self.named(name)
            if part == "count":
                fr = self.bin.frames
                c = (fr.badge(fr.rect_of(cid)).center() - fr.offset()).toPoint()
                return fr.viewport().mapToGlobal(c)
            g = self.clip_point(cid)
            if g is None:
                raise SystemExit(f"{name} isn't showing in the bin")
            return g
        if where == "divider":
            # The divider at the right of a panel (by its kind), and so many pixels right of it.
            kind, dx = at
            h = self.panel_widget(kind)
            g = h.mapToGlobal(QtCore.QPoint(h.width(), h.height() // 2))
            for x in range(0, 14):  # the handle itself, a few pixels on
                if isinstance(self.app.widgetAt(g + QtCore.QPoint(x, 0)), QtWidgets.QSplitterHandle):
                    return g + QtCore.QPoint(x + dx, 0)
            raise SystemExit(f"no divider right of the {kind} panel")
        if where.startswith("panel:") or where == "dialog":
            root = self.root_of(where)
            if isinstance(at, str):
                w, r = self.worded(root, at)
                self.reveal(w)
                return w.mapToGlobal(r.center())
            if isinstance(at[0], str) and at[0].startswith("#"):
                cls, n, x, y = at
                hits = [c for c in root.findChildren(QtWidgets.QWidget) if type(c).__name__ == cls[1:] and c.isVisible()]
                if isinstance(n, str):  # by its name
                    w = next((c for c in hits if n in (getattr(c, "name", None), c.objectName())), None)
                    if w is None:
                        raise SystemExit(f"no {cls[1:]} called {n!r} in {where}: {[getattr(c, 'name', c.objectName()) for c in hits]}; "
                                         f"{sorted({type(c).__name__ + ('' if c.isVisible() else ' (hidden)') for c in root.findChildren(QtWidgets.QWidget)})[:60]}")
                else:
                    if len(hits) <= n:
                        raise SystemExit(f"no {cls[1:]} number {n} in {where} ({len(hits)} there)")
                    w = hits[n]
                self.reveal(w, sideways=True)
            else:
                words, x, y = at
                w = self.beside(root, words)
                self.reveal(w, sideways=True)
            g = w.mapToGlobal(QtCore.QPoint(int(x * w.width()), int(y * w.height())))
            there = self.app.widgetAt(g)
            if FAST:
                say(f"  {at}: a {type(w).__name__} {w.width()}x{w.height()} at {g.x()},{g.y()}")
            if there is not w and (there is None or not w.isAncestorOf(there)):  # hidden, or scrolled out of its panel
                raise SystemExit(f"{at} in {where} isn't on the screen (there: {type(there).__name__})")
            return g
        raise SystemExit(f"no place called {where!r}")

    def reveal(self, w, sideways=False):
        """A widget in a scrolling area scrolled into view (down to it; across too only
        when `sideways`)."""
        from PySide6 import QtWidgets
        p = w.parentWidget()
        while p is not None:
            if isinstance(p, QtWidgets.QScrollArea):
                x = p.horizontalScrollBar().value()
                p.ensureWidgetVisible(w, 0, 40)
                p.horizontalScrollBar().setValue(x)  # across only when it is out of sight as it was
                at = w.mapTo(p.viewport(), w.rect().topLeft()).x()
                if sideways and (at < 0 or at + w.width() > p.viewport().width()):
                    p.ensureWidgetVisible(w, 10, 40)
                self.settle(0.15)
                return
            p = p.parentWidget()

    def root_of(self, where):
        if where in ("dialog", ""):
            w = self.app.activeModalWidget() or self.app.activePopupWidget()
            if w is None:
                raise SystemExit("no box is open")
            return w
        return self.panel_widget(where.split(":", 1)[-1])

    @staticmethod
    def plain(s):
        return (s or "").replace("&", "").strip().rstrip("…").rstrip(":").lower()

    def worded(self, root, words):
        """The thing in `root` showing `words`: a button or label (its widget and rect), or
        a row of a list, tree or table (the view's viewport and the row's rect)."""
        from PySide6 import QtCore, QtWidgets
        want = self.plain(words)
        head = root.header() if hasattr(root, "header") else None
        for c in root.findChildren(QtWidgets.QAbstractButton) + root.findChildren(QtWidgets.QLabel) + (head.findChildren(QtWidgets.QAbstractButton) if head else []):
            if c.isVisible() and self.plain(c.text() or getattr(c, "label", "")) == want:
                return c, c.rect()
        for bar in root.findChildren(QtWidgets.QTabBar):  # a tab of the panel's own (the Projects window's Media)
            for n in range(bar.count() if bar.isVisible() else 0):
                if self.plain(bar.tabText(n)) == want:
                    return bar, bar.tabRect(n)
        for v in root.findChildren(QtWidgets.QAbstractItemView):
            if not v.isVisible() or v.model() is None:
                continue
            m = v.model()

            def walk(parent, depth=0):
                for r in range(m.rowCount(parent)):
                    for c in range(self.columns(m, parent)):
                        i = m.index(r, c, parent)
                        text = i.data()
                        if not text:  # a row drawn by its list from what it holds (the Add insert chooser's)
                            held = [i.data(QtCore.Qt.ItemDataRole.UserRole + k) for k in range(3)]
                            text = next((d["title"] for d in held if isinstance(d, dict) and d.get("title")), "")
                        if want in self.plain(str(text or "")):
                            return i
                    if depth < 4:
                        got = walk(m.index(r, 0, parent), depth + 1)
                        if got is not None:
                            return got
                return None
            i = walk(QtCore.QModelIndex())
            if i is not None:
                v.scrollTo(i)
                r = v.visualRect(i)
                r.setWidth(min(r.width(), 240))
                return v.viewport(), r
        seen = [self.plain(c.text()) for c in root.findChildren(QtWidgets.QAbstractButton) + root.findChildren(QtWidgets.QLabel) if c.isVisible() and c.text()]
        for v in root.findChildren(QtWidgets.QAbstractItemView):
            if v.isVisible() and v.model() is not None:
                seen += [str(v.model().index(r, 0).data()) for r in range(min(v.model().rowCount(), 40))]
        raise SystemExit(f"nothing showing {words!r} there; it shows: {seen[:80]}")

    @staticmethod
    def columns(m, parent):
        try:
            return m.columnCount(parent)
        except TypeError:  # a list's own model keeps it to itself: one column
            return 1

    def beside(self, root, words):
        """The widget beside the label with those words (a field, a slider)."""
        from PySide6 import QtWidgets
        want = self.plain(words)
        for lab in root.findChildren(QtWidgets.QLabel):
            if lab.isVisible() and self.plain(lab.text()) == want:
                if lab.buddy() is not None:
                    return lab.buddy()
                def holding(lay):  # the layout the label is in itself (layouts nest)
                    if lay is None:
                        return None
                    if lay.indexOf(lab) >= 0:
                        return lay
                    for k in range(lay.count()):
                        got = holding(lay.itemAt(k).layout())
                        if got is not None:
                            return got
                    return None
                lay = holding(lab.parentWidget().layout()) if lab.parentWidget() is not None else None
                if lay is not None:
                    i = lay.indexOf(lab)
                    if isinstance(lay, QtWidgets.QGridLayout):
                        r, c, _, _ = lay.getItemPosition(i)
                        it = lay.itemAtPosition(r, c + 1)
                    else:
                        it = lay.itemAt(i + 1)
                    if isinstance(lay, QtWidgets.QFormLayout):
                        r, role = lay.getItemPosition(i)
                        it = lay.itemAt(r, QtWidgets.QFormLayout.ItemRole.FieldRole)
                    while it is not None and it.widget() is None and it.layout() is not None and it.layout().count():
                        it = it.layout().itemAt(0)
                    if it is not None and it.widget() is not None:
                        return it.widget()
        raise SystemExit(f"no field beside {words!r} there")

    def row(self, step):
        root = self.root_of(step.panel if step.panel == "dialog" else f"panel:{step.panel}")
        w, r = self.worded(root, step.text)
        g = w.mapToGlobal(r.center())
        self.caption.show_key("Double-click" if step.double else "Click", step.text)
        self.pointer.to(g)
        self.pointer.click(double=step.double)
        self.mouse("press", g, w)
        self.mouse("release", g, w)
        if step.double:
            self.mouse("double", g, w)
            self.mouse("release", g, w)
        self.settle(0.6)

    def later(self, fn, ready):
        """`fn` run once the step under way is waiting in a menu or a box of its own
        (`ready` says it is there): looked for from a timer, so the step isn't held up."""
        from PySide6 import QtCore
        t0 = time.perf_counter()
        timer = QtCore.QTimer(self.app)
        timer.setInterval(100)

        def go():
            if not ready():
                if time.perf_counter() - t0 > 20:
                    timer.stop()
                    self.failed = SystemExit("no menu or box opened")
                return
            timer.stop()
            try:
                fn()
            except BaseException as ex:  # noqa: BLE001  (said, and whatever is open closed, so the run isn't left waiting)
                self.failed = ex
                for _ in range(6):
                    w = self.app.activePopupWidget() or self.app.activeModalWidget()
                    if w is None:
                        break
                    w.close()
                    self.settle(0.1)
        timer.timeout.connect(go)
        timer.start()
        self._later = timer

    def raise_failed(self):
        ex, self.failed = getattr(self, "failed", None), None
        if ex is not None:
            raise ex

    def walk_popup(self, path, hold=1.0, point=False):
        """The menu that is open walked by its entries' words, the last one clicked (only
        pointed at, and the menu closed, when `point`); with no entries it is shown for
        `hold` seconds and closed."""
        from PySide6 import QtCore
        from PySide6.QtTest import QTest
        for _ in range(40):
            menu = self.app.activePopupWidget()
            if menu is not None:
                break
            self.settle(0.05)
        else:
            raise SystemExit("no menu opened")
        if not path:
            self.settle(hold)
        for n, words in enumerate(path):
            a = next((a for a in menu.actions() if self.plain(a.text().split("\t")[0]) == self.plain(words)), None)
            if a is None:
                raise SystemExit(f"no {words!r} in the menu: {[x.text() for x in menu.actions() if x.text()]}")
            r = menu.actionGeometry(a)
            self.pointer.to(menu.mapToGlobal(r.center()), 0.5)
            menu.setActiveAction(a)
            if a.menu() is not None:
                self.settle(0.45)
                if not a.menu().isVisible():
                    a.menu().popup(menu.mapToGlobal(r.topRight()))
                    self.settle(0.2)
                menu = a.menu()
            elif point:
                self.settle(hold)
            else:
                self.settle(0.3)
                self.pointer.click()
                QTest.mouseClick(menu, QtCore.Qt.MouseButton.LeftButton, pos=r.center())
                self.settle(0.2)
                return
        for _ in range(8):
            pop = self.app.activePopupWidget()
            if pop is None:
                break
            QTest.keyClick(pop, QtCore.Qt.Key.Key_Escape)
            self.settle(0.08)

    def context(self, g, path, hold=1.0):
        """A right-click at a place: its menu, walked."""
        from PySide6 import QtCore, QtGui, QtWidgets
        w = self.app.widgetAt(g)
        self.later(lambda: self.walk_popup(path, hold), lambda: self.app.activePopupWidget() is not None)
        B = QtCore.Qt.MouseButton
        self.mouse("press", g, w, button=B.RightButton)
        self.mouse("release", g, w, button=B.RightButton)
        if self.app.activePopupWidget() is None:  # no menu from the press: asked for as the window system asks
            QtWidgets.QApplication.sendEvent(w, QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, w.mapFromGlobal(g), g))
        for _ in range(100):  # a menu that doesn't wait is walked here
            if not self._later.isActive() and self.app.activePopupWidget() is None:
                break
            self.settle(0.1)
        self._later.stop()
        self.raise_failed()

    def with_box(self, step):
        """A step that waits in a box of its own, and what is done in the box."""
        def inner():
            self.settle(0.5)
            for s in step.inner:
                self.pointer.to(self.aim(s))
                self.do(s)
        self.later(inner, lambda: self.app.activeModalWidget() is not None)
        self.pointer.to(self.aim(step.step))
        self.do(step.step)
        self.settle(0.3)
        self._later.stop()
        self.raise_failed()

    def panel_widget(self, kind):
        hits = [h for h in self.sh.widgets.values() if getattr(h, "panel", {}).get("kind") == kind]
        for h in hits:  # the one on the screen, when a layout keeps another
            try:
                if h.isVisible():
                    return h
            except RuntimeError:  # its widget went with a layout
                pass
        if hits:
            return hits[-1]
        raise SystemExit(f"no {kind} panel open")

    def in_panel(self, step):
        """A panel's button pressed, box ticked or field filled, found by its words."""
        from PySide6 import QtCore, QtWidgets
        from PySide6.QtTest import QTest
        import tutorials as T
        root = self.root_of(step.panel if step.panel == "dialog" else f"panel:{step.panel}")
        plain = lambda s: (s or "").replace("&", "").strip().rstrip("…").lower()  # noqa: E731
        want = plain(step.label)
        if isinstance(step, (T.Press, T.Tick)):
            hits = [b for b in root.findChildren(QtWidgets.QAbstractButton) if b.isVisible() and plain(b.text() or getattr(b, "label", "")) == want]
            head = root.header() if not hits and hasattr(root, "header") else None  # what the panel puts in its header (its tabs)
            if head is not None:
                hits = [b for b in head.findChildren(QtWidgets.QAbstractButton) if b.isVisible() and plain(b.text() or getattr(b, "label", "")) == want]
            box = next((g for g in root.findChildren(QtWidgets.QGroupBox) if g.isVisible() and g.isCheckable() and plain(g.title()) == want), None)
            if not hits and box is not None and isinstance(step, T.Tick):  # a section with a tick box in its title
                self.reveal(box)
                self.caption.show_key("", step.label)
                self.pointer.to(box.mapToGlobal(QtCore.QPoint(12, 10)))
                if box.isChecked() != step.on:
                    self.pointer.click()
                    box.setChecked(step.on)
                return self.settle(0.6)
            if not hits:
                raise SystemExit(f"no button {step.label!r} in the {step.panel} panel; its buttons: {sorted({plain(b.text() or getattr(b, 'label', '')) for b in root.findChildren(QtWidgets.QAbstractButton) if b.isVisible()} - {''})[:60]}")
            b = hits[0]
            self.reveal(b)
            self.caption.show_key("", step.label)
            self.pointer.to(b.mapToGlobal(b.rect().center()))
            if isinstance(step, T.Tick) and b.isChecked() == step.on:
                return self.settle(0.4)
            self.pointer.click()
            QTest.mouseClick(b, QtCore.Qt.MouseButton.LeftButton)
            return self.settle(0.6)
        # A field: by placeholder, else the widget beside a label with those words.
        head = root.header() if hasattr(root, "header") else None  # a panel's header has fields too (Find a bin)
        field = next((f for f in root.findChildren(QtWidgets.QLineEdit) + root.findChildren(QtWidgets.QPlainTextEdit)
                      + root.findChildren(QtWidgets.QTextEdit) + (head.findChildren(QtWidgets.QLineEdit) if head else [])
                      if f.isVisible() and plain(f.placeholderText()) == want), None)
        if field is None:
            field = self.beside(root, step.label)
        if isinstance(field, QtWidgets.QAbstractSpinBox):
            field = field.lineEdit()
        self.reveal(field)
        g = field.mapToGlobal(field.rect().center())
        self.pointer.to(g)
        self.pointer.click()
        if field is None:
            raise SystemExit(f"no field {step.label!r} in the {step.panel} panel")
        field.setFocus()
        self.caption.show_key("", step.label)
        if hasattr(field, "selectAll"):
            field.selectAll()
        if not step.text and hasattr(field, "clear"):  # emptied
            field.clear()
        for ch in step.text:
            QTest.keyClicks(field, ch)
            self.settle(0.03)
        if step.enter:
            QTest.keyClick(field, QtCore.Qt.Key.Key_Return)
        self.settle(0.4)

    def path_args(self, args):
        """Arguments with "~/" folders made real (and made, for a "path")."""
        out = {}
        for k, v in args.items():
            if isinstance(v, str) and v.startswith("~/"):
                v = os.path.expanduser(v)
                if k == "path":
                    os.makedirs(v, exist_ok=True)
            out[k] = v
        return out

    def resolve(self, v):
        """An argument: "@media" every clip's media key, "@media:Name" that clip's, "@Name"
        the id of the bin, clip, sequence or multicam called Name ("@bin:Name" the bin); in lists and dicts too."""
        if isinstance(v, list):
            return [self.resolve(x) for x in v]
        if isinstance(v, dict):
            return {k: self.resolve(x) for k, x in v.items()}
        if not (isinstance(v, str) and v.startswith("@")):
            return v
        if v.startswith(("@track:", "@item:")):
            # A track of the record monitor's sequence, or its item under the record playhead.
            kind, name = v[1:].split(":", 1)
            st = self.e.status()
            mon = next(m for m in st.monitors if m.monitor == 1)
            seq = mon.sequence  # the record monitor's (the bin may share its name)
            tr = next(t for t in self.e.timeline(seq)["tracks"] if t["name"] == name)
            if kind == "track":
                return tr["id"]
            at = mon.frame * FLICKS_PER_FRAME
            return next(i["id"] for i in tr["items"] if i["start"] <= at < i["start"] + i["dur"])
        if v == "@media" or v.startswith("@media:"):
            ids = [self.named(v[7:])] if v.startswith("@media:") else list(self.clips.values())
            keys = []
            for i in ids:
                for tr in self.e.object(i)["props"].get("editbrain.tracks") or []:
                    if tr.get("media") and tr["media"] not in keys:
                        keys.append(tr["media"])
            return keys if v == "@media" else keys[0]
        if v.startswith("@bin:"):  # the bin itself, when a sequence the run made has its name
            return next(o["id"] for o in self.e.objects(kinds=["editbrain.bin"]) if o["props"].get("editbrain.name") == v[5:])
        return self.named(v[1:])

    def wait_for(self, step):
        """Background work waited out, the wait noted to be cut from the video."""
        t0 = self.now()

        def busy():
            st = self.e.status()
            if step.work == "transcribing":
                return any(j.state in ("queued", "running") for j in st.transcribing)
            if step.work == "ingest":
                return any(j.state in ("queued", "running", "waiting") for j in st.ingest)
            if step.work == "renders":
                return any(r.state in ("queued", "rendering", "held") for r in st.renders)
            if step.work == "passes":  # an analysis, a track, a mask followed: the engine's passes
                return any(p.get("state") in ("running", "held", "queued") for p in self.e.passes())
            if step.work == "generating":
                from editbrain_shell import generate_ui as G
                return any(j.get("state") == "making" for j in G.JOBS)
            if step.work == "dialogue":
                inst = next((h.instance for h in self.sh.widgets.values() if getattr(h, "panel", {}).get("kind") == "dialogue"), None)
                return bool(inst is not None and inst.busy is not None)
            if step.work == "assistant":
                inst = next((h.instance for h in self.sh.widgets.values() if getattr(h, "panel", {}).get("kind") == "assistant"), None)
                return bool(inst is not None and inst.busy())
            raise SystemExit(f"WaitFor: no work called {step.work!r}")
        self.settle(1.0)
        told = t0
        while busy() and self.now() - t0 < step.timeout:
            self.settle(0.5)
            if self.now() - told > 30:  # what it's still waiting on, so a wait that never ends says why
                told = self.now()
                st = self.e.status()
                jobs = {"transcribing": st.transcribing, "ingest": st.ingest, "renders": st.renders}.get(step.work, [])
                say(f"still waiting for {step.work}: " + "; ".join(str(j).replace("\n", " ")[:160] for j in jobs if getattr(j, "state", "") not in ("done", "failed"))[:600])
        self.settle(0.5)
        if step.work == "passes":  # how each ended, so one that failed is seen
            for p in self.e.passes():
                say(f"  pass {p.get('kind')}: {p.get('state')}, {p.get('done')} done, frames {p.get('from')} to {p.get('to')} {p.get('note') or ''}")
        self.cuts.append((t0 + 0.6, self.now() - 0.3, step.say))

    def record_from_start(self):
        """A record playhead left past the end of the cut (where the last splice leaves
        it) put back on its first frame, so the video doesn't open on a black record
        monitor; the monitor that was active is active again."""
        import tutorials as T
        st = self.e.status()
        rec = next((m for m in st.monitors if m.monitor == 1), None)
        if rec is None or not rec.sequence or rec.end_frame <= 0 or rec.frame < rec.end_frame:
            return
        was = "record" if rec.active else "source"
        self.do(T.Focus("record"))
        self.do(T.Seek(0))
        if was != "record":
            self.do(T.Focus(was))

    def named(self, name):
        """The id of the bin, clip or sequence called `name` (the sequence the run made
        first, before a bin of the same name)."""
        if name in self.made:
            return self.made[name]
        for o in self.e.objects(kinds=["editbrain.bin", "editbrain.clip", "editbrain.sequence", "editbrain.folder", "editbrain.multicam"]):
            if o["props"].get("editbrain.name") == name:
                return o["id"]
        raise SystemExit(f"nothing called {name!r} in the project")

    def other(self, step):
        """Sam, on another machine: a second engine of ours, in the same project."""
        if getattr(self, "sam", None) is None:
            self.sam = engine(os.path.join(HOME, "config-sam"), SOCK.replace("engine.sock", "sam.sock"), "engine-sam.log")
            self.sam.set_user_name("Sam")
            self.sam.set_machine_name("edit-2")
        s = self.sam
        named = lambda: {o["props"].get("editbrain.name"): o["id"] for o in s.objects(kinds=["editbrain.bin", "editbrain.sequence"])}  # noqa: E731
        if step.op == "open":
            s.open_project(self.e.project()["path"])
        elif step.op == "bin":
            b = s.add_object("editbrain.bin", {"editbrain.name": step.name, "editbrain.contents": []})
            s.hold(b)
            s.set_property(b, "editbrain.contents", [self.clips[c] for c in step.clips])
            self.sam_bin = b
        elif step.op == "sequence":
            seq = s.add_sequence(step.name, (24, 1))
            s.add_track(seq, "video", "V1")
            s.add_track(seq, "audio", "A1")
            at = 0
            for c in step.clips:
                s.edit_source("overwrite", seq, self.clips[c], ["V1", "A1"], 0, 48 * FLICKS_PER_FRAME, at)
                at += 48 * FLICKS_PER_FRAME
            s.hold(seq)
            self.made[step.name] = seq
            if getattr(self, "sam_bin", None):  # in Sam's bin, so it can be found
                held = s.object(self.sam_bin)["props"].get("editbrain.contents") or []
                s.set_property(self.sam_bin, "editbrain.contents", held + [seq])
        elif step.op == "let_go":
            s.let_go(self.made.get(step.name) or named()[step.name])
        elif step.op == "give":
            for a in [a for a in s.status().asks if not a.mine]:
                s.answer_ask(a.id, a.machine_id, a.pid, True)
        elif step.op == "close":
            s.close_project()
        self.settle(1.5)

    def shot(self):
        """The recorded monitor as it is now, small, with the line's number and a ring
        where the pointer is (a try-out's record: TUTORIAL_SHOTS)."""
        from PySide6 import QtCore, QtGui
        sc = self.sh.windows[0].screen()
        img = sc.grabWindow(0).toImage()
        img.setDevicePixelRatio(1.0)
        q = QtGui.QPainter(img)
        at = (QtGui.QCursor.pos() - sc.geometry().topLeft()) * (img.width() / sc.geometry().width())
        q.setPen(QtGui.QPen(QtGui.QColor("#ffd24a"), 6))
        q.drawEllipse(at, 26, 26)
        q.end()
        img = img.scaledToWidth(800, QtCore.Qt.TransformationMode.SmoothTransformation)
        q = QtGui.QPainter(img)
        f = q.font()
        f.setPixelSize(34)
        f.setBold(True)
        q.setFont(f)
        q.fillRect(0, 0, 64, 44, QtGui.QColor(0, 0, 0, 200))
        q.setPen(QtGui.QColor("#ffd24a"))
        self.shots = getattr(self, "shots", [])
        q.drawText(8, 34, str(len(self.shots) + 1))
        q.end()
        self.shots.append(img)

    def sheet(self, per=9, cols=3):
        from PySide6 import QtGui
        os.makedirs(SHOTS, exist_ok=True)
        name = self.t.__name__.rpartition(".")[2]
        for old in [f for f in os.listdir(SHOTS) if f.startswith(name + "_")]:
            os.remove(os.path.join(SHOTS, old))
        for n in range(0, len(self.shots), per):
            part = self.shots[n:n + per]
            w, h = part[0].width(), part[0].height()
            out = QtGui.QImage(w * cols, h * ((len(part) + cols - 1) // cols), QtGui.QImage.Format.Format_RGB32)
            out.fill(0)
            q = QtGui.QPainter(out)
            for k, img in enumerate(part):
                q.drawImage((k % cols) * w, (k // cols) * h, img)
            q.end()
            out.save(os.path.join(SHOTS, f"{name}_{n // per + 1}.jpg"), "JPG", 80)

    def play(self, voices):
        from PySide6 import QtGui
        self.pointer.quiet = False
        w = self.sh.windows[0]
        QtGui.QCursor.setPos(w.mapToGlobal(w.rect().center()))  # where it waits at the start
        self.settle(1.0)
        for ln in self.lines:
            path, secs = voices[ln.text]
            self.log.append({"at": self.now(), "text": ln.text, "voice": path, "seconds": secs})
            say(f"{self.now():6.1f}  {ln.text}")
            # The pointer is on its way to what the line names as the line ends.
            at = self.aim(ln.do[0]) if ln.do else None
            lead = min(0.9, secs / 2) if at is not None else 0.0
            self.settle((0.2 if FAST else secs) + 0.25 - (0.0 if FAST else lead))
            self.pointer.to(at, lead)
            for step in ln.do:
                self.do(step)
            self.settle(ln.after)
            if SHOTS:
                self.shot()
            if self.sh.answers:  # an Answer no question took: never left for another
                say(f"  unused answers {self.sh.answers} after: {ln.text[:50]}")
                self.sh.answers.clear()
        self.settle(1.0)
        if SHOTS:
            self.sheet()
        return self.now()


class Pointer:
    """The mouse pointer in the video: the real one, drawn large, moved to what is clicked
    (so a button lights under it as it would) with a ring round its tip as it clicks."""

    def __init__(self, runner):
        from PySide6 import QtCore, QtGui
        self.r = runner
        self.quiet = True  # nothing moved or shown (the steps before the recording)

        def drawn(ring):
            pm = QtGui.QPixmap(52, 52)
            pm.fill(QtCore.Qt.GlobalColor.transparent)
            q = QtGui.QPainter(pm)
            q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if ring:
                q.setPen(QtGui.QPen(QtGui.QColor("#ffd24a"), 3))
                q.setBrush(QtGui.QColor(255, 210, 74, 70))
                q.drawEllipse(QtCore.QPointF(14, 14), 12, 12)
            q.setPen(QtGui.QPen(QtGui.QColor("#101114"), 1.6))
            q.setBrush(QtGui.QColor("#ffffff"))
            q.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x + 14, y + 14) for x, y in
                                           ((0, 0), (0, 30), (8, 22.5), (13.5, 35), (18.5, 32.5), (13, 20.5), (22.5, 20.5))]))
            q.end()
            return QtGui.QCursor(pm, 14, 14)
        self.plain, self.ringed = drawn(False), drawn(True)
        runner.app.setOverrideCursor(self.plain)

        class NoTips(QtCore.QObject):
            """No tooltips in the video: the pointer rests on things longer than a hand does."""

            def eventFilter(self, obj, e):
                return e.type() == QtCore.QEvent.Type.ToolTip
        self.no_tips = NoTips()
        runner.app.installEventFilter(self.no_tips)

    def to(self, point, secs=0.7):
        """The pointer moved to a place on the screen, easing in and out."""
        from PySide6 import QtCore, QtGui
        if self.quiet or point is None:
            return
        a, b = QtCore.QPointF(QtGui.QCursor.pos()), QtCore.QPointF(point)
        far = ((b.x() - a.x()) ** 2 + (b.y() - a.y()) ** 2) ** 0.5
        if far < 3:
            return
        secs = max(0.2, min(secs, 0.25 + far / 900))
        t0 = time.perf_counter()
        while True:
            k = min(1.0, (time.perf_counter() - t0) / secs)
            e = k * k * (3 - 2 * k)
            QtGui.QCursor.setPos(int(a.x() + (b.x() - a.x()) * e), int(a.y() + (b.y() - a.y()) * e))
            self.r.settle(0.012)
            if k >= 1.0:
                break

    def drag(self, a, b, secs=1.2, mods=""):
        """The button pressed at `a`, the pointer moved to `b` with it down, and let go:
        the widget under `a` has the mouse throughout."""
        from PySide6 import QtCore, QtGui
        r = self.r
        if not self.quiet:
            r.app.changeOverrideCursor(self.ringed)
        w = r.mouse("press", a, mods=mods)
        r.settle(0.15)
        steps = max(8, int(secs / 0.016))
        for n in range(1, steps + 1):
            k = n / steps
            e = k * k * (3 - 2 * k)
            g = QtCore.QPoint(int(a.x() + (b.x() - a.x()) * e), int(a.y() + (b.y() - a.y()) * e))
            if not self.quiet:
                QtGui.QCursor.setPos(g)
            r.mouse("move", g, w, mods=mods)
            r.settle(secs / steps if not self.quiet else 0.002)
        r.settle(0.15)
        r.mouse("release", b, w, mods=mods)
        if not self.quiet:
            r.app.changeOverrideCursor(self.plain)

    def real_drag(self, a, b, secs=1.2):
        """A drag by the window system's own mouse (XTest), for one the toolkit carries
        itself (a bin onto a folder): Qt waits inside the press's move until the button is
        let go, so the moves and the letting go are done from a timer."""
        import ctypes
        import ctypes.util
        from PySide6 import QtCore, QtGui
        r = self.r
        x11, xtst = ctypes.CDLL(ctypes.util.find_library("X11")), ctypes.CDLL(ctypes.util.find_library("Xtst"))
        x11.XOpenDisplay.restype = ctypes.c_void_p
        dpy = ctypes.c_void_p(x11.XOpenDisplay(None))
        if not dpy:
            raise SystemExit("a real drag needs an X display")

        def button(down):
            xtst.XTestFakeButtonEvent(dpy, 1, 1 if down else 0, 0)
            x11.XFlush(dpy)
        QtGui.QCursor.setPos(a)
        r.settle(0.15)
        r.app.changeOverrideCursor(self.ringed)
        steps = max(10, int(secs / 0.03))
        state = {"n": 0, "done": False}
        timer = QtCore.QTimer(r.app)
        timer.setInterval(int(secs * 1000 / steps))

        def tick():
            state["n"] += 1
            k = min(1.0, state["n"] / steps)
            e = k * k * (3 - 2 * k)
            QtGui.QCursor.setPos(int(a.x() + (b.x() - a.x()) * e), int(a.y() + (b.y() - a.y()) * e))
            if state["n"] == steps + 6:  # a moment over the place, then let go
                timer.stop()
                button(False)
                state["done"] = True
        timer.timeout.connect(tick)
        try:
            button(True)
            r.settle(0.2)
            timer.start()
            t0 = time.perf_counter()
            while not state["done"] and time.perf_counter() - t0 < secs + 8:
                r.settle(0.05)
        finally:
            timer.stop()
            button(False)  # never left held down
            x11.XCloseDisplay(dpy)
        r.settle(0.3)
        r.app.changeOverrideCursor(self.plain)

    def click(self, double=False):
        if self.quiet:
            return
        for n in range(2 if double else 1):
            self.r.app.changeOverrideCursor(self.ringed)
            self.r.settle(0.16)
            self.r.app.changeOverrideCursor(self.plain)
            self.r.settle(0.09)


class Caption:
    """The key just pressed and what it does, at the foot of the window: "V · Splice in"."""

    def __init__(self, ctx, window):
        from PySide6 import QtCore, QtWidgets
        t = ctx.theme
        self.w = QtWidgets.QLabel(window)
        self.w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        f = t.font("heading")
        f.setPointSizeF(f.pointSizeF() * 1.6)
        self.w.setFont(f)
        pad = t.size("space_4")
        self.w.setStyleSheet(f"background: {t.color('raised').name()}; color: {t.color('text_bright').name()};"
                             f" border: 1px solid {t.color('line_strong').name()}; border-radius: {t.size('radius_l')}px;"
                             f" padding: {pad}px {pad * 2}px;")
        self.window = window
        self.timer = QtCore.QTimer(interval=1600, singleShot=True, timeout=self.w.hide)
        self.w.hide()

    def show_key(self, key, what):
        self.w.setText(f"{key}  ·  {what}" if key and what else (key or what))
        self.w.adjustSize()
        g = self.window.rect()
        self.w.move((g.width() - self.w.width()) // 2, g.height() - self.w.height() - 140)
        self.w.raise_()
        self.w.show()
        self.timer.start()


# The recording.

def monitor_place():
    """MONITOR's size and place on the X screen, "2560x1440" and "+0,0" (xrandr's)."""
    out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True).stdout
    m = re.search(rf"(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)\s+{re.escape(MONITOR)}\b", out)
    if not m:
        raise SystemExit(f"no monitor {MONITOR} (TUTORIAL_MONITOR): {out}")
    return f"{m[1]}x{m[2]}", f"+{m[3]},{m[4]}"


def record_start(path):
    if shutil.which("gpu-screen-recorder"):
        args = ["gpu-screen-recorder", "-w", MONITOR, "-f", "30", "-a", "default_output", "-c", "mp4", "-q", "very_high", "-o", path]
    else:
        # Without it (X11): FFmpeg takes the monitor, and the sound of the sink editbrain plays to.
        size, at = monitor_place()
        sink = os.environ.get("PULSE_SINK") or subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True).stdout.strip()
        args = ["ffmpeg", "-v", "error", "-y", "-f", "x11grab", "-framerate", "30", "-video_size", size, "-draw_mouse", "1",
                "-i", f"{os.environ.get('DISPLAY', ':0')}{at}", "-f", "pulse", "-i", f"{sink}.monitor",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", path]
    p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=open(path + ".log", "w"), start_new_session=True)
    time.sleep(1.5)
    if p.poll() is not None:
        raise SystemExit(f"the recorder stopped: {open(path + '.log').read()[-400:]}")
    return p


def record_stop(p):
    p.send_signal(signal.SIGINT)
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill()


# Put together.

def assemble(t, run_dir, rec, log, lead, out, cuts=()):
    """Title card, the recording (scaled to 1080p) with each line laid in at its time over
    the sound editbrain played, the credit; H.264 and AAC."""
    W, H = 1920, 1080
    card = os.path.join(run_dir, "card.mp4")
    credit = os.path.join(run_dir, "credit.mp4")
    font = os.path.join(REPO, "crates", "titler", "fonts", "Inter.ttf")
    ff = f":fontfile={font}" if os.path.exists(font) else ""

    def still(path, secs, lines):
        draws = []
        for n, (txt, size, dy) in enumerate(lines):
            tf = f"{path}.{n}.txt"
            open(tf, "w").write(txt)  # a file, so colons and quotes need no escaping
            draws.append(f"drawtext=textfile={tf}{ff}:fontcolor=white:fontsize={size}:x=(w-text_w)/2:y=(h/2)+({dy})")
        draws = ",".join(draws)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x141518:s={W}x{H}:r=30:d={secs}",
                        "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={secs}", "-vf", draws, "-shortest",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", path], check=True)

    still(card, CARD_S, [("editbrain", 96, -90), (t.TITLE, 64, 30)])
    still(credit, CREDIT_S, FOOTAGE[t.MEDIA]["credit"] if t.MEDIA in FOOTAGE else BRIDGE_CREDIT)
    # The recording, from where the first line starts less a moment, with the lines in.
    start = max(0.0, lead + log[0]["at"] - 0.8)
    inputs = ["-ss", f"{start:.3f}", "-i", rec]
    # Waits cut out (WaitFor): the recording's stretches dropped, and the lines after each
    # brought forward by it.
    spans = [(lead + a - start, lead + b - start) for a, b, _ in cuts if b > a]
    keep = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans)
    vcut = f"select='not({keep})',setpts=N/FRAME_RATE/TB," if keep else ""
    acut = f"aselect='not({keep})',asetpts=N/SR/TB," if keep else ""
    mix = [f"[0:a]{acut}volume=1.0[a0]"]
    labels = ["[a0]"]
    for n, ln in enumerate(log, 1):
        inputs += ["-i", ln["voice"]]
        at = lead + ln["at"] - start
        at -= sum(b - a for a, b in spans if b <= at)
        ms = int(round(at * 1000))
        mix.append(f"[{n}:a]aresample=48000,pan=stereo|c0=c0|c1=c0,adelay={ms}|{ms}[v{n}]")
        labels.append(f"[v{n}]")
    graph = ";".join(mix) + f";{''.join(labels)}amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.9[a];[0:v]fps=30,{vcut}scale={W}:{H}:flags=lanczos,format=yuv420p[v]"
    body = os.path.join(run_dir, "body.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-crf", "18", "-preset", "slow", "-c:a", "aac", "-b:a", "192k", body], check=True)
    lst = os.path.join(run_dir, "parts.txt")
    open(lst, "w").write("".join(f"file '{p}'\n" for p in (card, body, credit)))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c:v", "libx264", "-crf", "18", "-preset", "slow", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out], check=True)
    return out


def explain(t, voices, out):
    """An explainer: each line's frame (its scene with the parts brought in so far) held
    while it is said, a moment's pause after; the title card first, the credit last."""
    import tutorials as T
    from tutorials import diagrams as D
    run_dir = os.path.join(HOME, "runs", f"{os.path.splitext(os.path.basename(out))[0]}-{time.strftime('%Y%m%d-%H%M%S')}")
    os.makedirs(run_dir)
    parts, scene, shown, n = [], {}, [], 0
    for item in t.LINES:
        if isinstance(item, T.Scene):
            scene, shown = t.SCENES[item.name], []
            continue
        for s in item.do:
            if isinstance(s, T.Show):
                shown += [i for i in s.ids if i not in shown]
        n += 1
        svg = os.path.join(run_dir, f"{n:03d}.svg")
        png = svg[:-4] + ".png"
        open(svg, "w").write(D.svg([scene[i] for i in scene if i in shown]))
        svg_png(svg, png, D.W, D.H)
        voice, secs = voices[item.text]
        hold = secs + 0.5 + item.after
        seg = svg[:-4] + ".mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i", png, "-i", voice,
                        "-filter_complex", f"[1:a]aresample=48000,pan=stereo|c0=c0|c1=c0,adelay=250|250,apad[a]",
                        "-map", "0:v", "-map", "[a]", "-t", f"{hold + 0.25:.3f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
                        "-c:a", "aac", "-ar", "48000", segs := seg], check=True)
        parts.append(segs)
    card, credit = os.path.join(run_dir, "card.mp4"), os.path.join(run_dir, "credit.mp4")
    title_still(card, CARD_S, [("editbrain", 96, -90), (t.TITLE, 64, 30)])
    title_still(credit, 3.0, [("Narrated by an editbrain stock voice", 32, 0)])
    lst = os.path.join(run_dir, "parts.txt")
    open(lst, "w").write("".join(f"file '{p}'\n" for p in (card, *parts, credit)))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out], check=True)
    return out


def title_still(path, secs, lines, W=1920, H=1080):
    """A plain card: lines of (text, size, offset from the middle) on the window color."""
    font = os.path.join(REPO, "crates", "titler", "fonts", "Inter.ttf")
    ff = f":fontfile={font}" if os.path.exists(font) else ""
    draws = []
    for n, (txt, size, dy) in enumerate(lines):
        tf = f"{path}.{n}.txt"
        open(tf, "w").write(txt)
        draws.append(f"drawtext=textfile={tf}{ff}:fontcolor=white:fontsize={size}:x=(w-text_w)/2:y=(h/2)+({dy})")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x141518:s={W}x{H}:r=30:d={secs}",
                    "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={secs}", "-vf", ",".join(draws), "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", help="a tutorial (python/tutorials/<name>.py); with --check, all when none")
    ap.add_argument("--check", action="store_true", help="check the scripts (keys, commands, clips, length), nothing run")
    ap.add_argument("--voice", action="store_true", help="only speak the lines")
    ap.add_argument("--no-record", action="store_true", help="run it without recording (and so without a video)")
    ap.add_argument("--footage", metavar="NAME", help=f"make a footage project ready ({', '.join(FOOTAGE)}), nothing else")
    a = ap.parse_args()
    # The Python API made from proto/ as it is now, as the checks have it (one made before
    # a field was added doesn't have it: the monitors' viewer_socket, say).
    subprocess.run(["bash", os.path.join(REPO, "scripts", "gen_python_api.sh")], cwd=REPO, check=True)
    # Whatever in this process connects to "the engine" with no socket named (the
    # Assistant's tools) finds the tutorial engine, never the user's.
    os.environ["EDITBRAIN_SOCKET"] = SOCK
    # Stopped from outside (timeout, kill), the recorder and the engine are stopped too: the
    # recorder runs in a session of its own, and went on filling the drive after a
    # SIGTERM that skipped the cleanup.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if a.footage:
        return make_footage(a.footage)
    import tutorials
    every = tutorials.all_tutorials()
    if a.check:
        total, failed = 0.0, 0
        for name, t in every.items():
            if a.name and name != a.name:
                continue
            secs, bad = check(t, name)
            total += secs
            failed += bool(bad)
            print(f"{getattr(t, 'ORDER', 99):>3}  {t.TITLE:<32} ~{secs / 60:.1f} min  {'ok' if not bad else '; '.join(bad)}")
        print(f"{len(every)} tutorials, about {total / 60:.0f} minutes in all; {failed} to fix")
        sys.exit(1 if failed else 0)
    t = every[a.name]
    voices = speak(tutorials.said(t))
    say(f"{len(voices)} lines spoken, {sum(s for _, s in voices.values()):.0f} s")
    if a.voice:
        return
    if getattr(t, "KIND", "") == "explainer":
        say(f"made {explain(t, voices, os.path.join(HOME, 'out', f'{a.name}.mp4'))}")
        return
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    # The shell laid out as on a 1920x1080 screen (the video's size): 200% on a 4K one, so
    # its words read in the video. Qt takes it at start (editbrain_shell/__main__.py).
    os.environ.setdefault("QT_SCALE_FACTOR", "2")
    if not os.environ.get("PULSE_SINK") and shutil.which("pactl"):
        # What editbrain plays goes to a sink of its own: recorded from there, heard by nobody,
        # and nothing else the desktop plays is in the video.
        have = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True).stdout
        if "editbrain_tutorial" not in have:
            subprocess.run(["pactl", "load-module", "module-null-sink", "sink_name=editbrain_tutorial",
                            "sink_properties=device.description=editbrain_tutorial"], capture_output=True)
        os.environ["PULSE_SINK"] = "editbrain_tutorial"
        os.environ["PIPEWIRE_NODE"] = "editbrain_tutorial"  # the same, for sound that goes by ALSA to PipeWire
    if t.MEDIA in FOOTAGE:
        fresh_library(t.MEDIA)
    e = engine()
    path, clips = project(e, t, a.name)
    run_dir = os.path.join(HOME, "runs", f"{a.name}-{time.strftime('%Y%m%d-%H%M%S')}")
    os.makedirs(run_dir)
    r = Runner(t, e, clips, t.LINES)
    # What the tutorial starts from (a cut already made, say), done before the recording.
    for step in getattr(t, "SETUP", []):
        r.do(step)
    r.record_from_start()
    r.caption.w.hide()
    r.settle(1.0)
    rec = None
    if not a.no_record:
        rec_path = os.path.join(run_dir, "screen.mp4")
        rec_t0 = time.perf_counter()
        rec = record_start(rec_path)
        lead = r.t0 - rec_t0  # the run's clock, from the recording's start
        r.t0 = time.perf_counter()
        lead = r.t0 - rec_t0
    try:
        end = r.play(voices)
    except BaseException:
        if SHOTS:  # a try-out that stopped: the screen as it stopped
            r.shot()
            r.sheet()
        raise
    finally:
        if rec is not None:
            record_stop(rec)
    json.dump({"lines": r.log, "cuts": r.cuts, "end": end, "project": path}, open(os.path.join(run_dir, "log.json"), "w"), indent=1)
    say(f"run done in {end:.0f} s ({run_dir})")
    if rec is not None:
        out = assemble(t, run_dir, rec_path, r.log, lead, os.path.join(HOME, "out", f"{a.name}.mp4"), r.cuts)
        say(f"made {out}")


if __name__ == "__main__":
    main()
