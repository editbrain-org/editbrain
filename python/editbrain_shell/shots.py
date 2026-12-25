"""Shots sent out to a compositing app and brought back, in the shell (docs/shots.md).

The commands of Clip ▸ Shot. They act on the picture clip chosen in the record timeline,
else on the one under the record monitor's playhead. A result's clip goes in the bin
used last (the engine keeps a shot's versions together, in one stack)."""

from editbrain import text as TX
from editbrain_shell import correction as COR
from editbrain_shell import titles as TI
from editbrain_shell.actions import action

SCRIPT = "editbrain.shot_script"  # on a version's clip: the script that made it, kept in the project
NUKE = "shots.nuke"  # preference: Nuke's program, whole; empty: found where its installer puts it
FUSION = "shots.fusion"  # preference: Fusion Studio's program, whole; empty: found where its installer puts it
OPEN = "shots.open_after"  # preference: a shot sent to Nuke or Fusion opens there once it is written (on unless false)

PROP = "editbrain.shot"  # on a shot's item: {"name", "folder", "versions", "playing", ...}
LOOK_MS = 3000  # how often a timeline with a shot out asks whether its result is back
WAITING = ("making", "out", "back", "taking")  # states that change by themselves, or by a file arriving
APPS = {"nuke": "Nuke", "fusion": "Fusion", "": TX.tr_later("no app: the plate alone")}  # not text
STATES = {"making": TX.tr_later("its plate is being made"), "out": TX.tr_later("out"), "back": TX.tr_later("a result is back"), "taking": TX.tr_later("its result is coming in"),
          "in": TX.tr_later("in"), "failed": TX.tr_later("failed")}


def tag_of(shot):
    """A shot's tag from its item alone, before the engine has been asked: the version
    it plays, or that it is out."""
    n = shot.get("playing") or 0
    return TX.tr("shot v{version}", version=n) if n else TX.tr("shot out")


def tag(row):
    """A shot's tag in the timeline, from its row as the engine lists it."""
    state = row["state"]
    if state == "back":
        return TX.tr("result back")
    if state == "failed":
        return TX.tr("shot failed")
    if state in ("making", "taking"):
        return TX.tr("shot coming in") if state == "taking" else TX.tr("shot going out")
    return tag_of(row) if row.get("playing") else (TX.tr("shot out") if not row.get("versions") else TX.tr("shot: original"))


def shell_of(ctx):
    return getattr(ctx, "shell", None) or ctx._shell


def target(ctx, item=None):
    """(sequence, item id) a shot command acts on: the one named; else the one picture
    clip chosen in the record timeline; else the picture under the record playhead."""
    sh = shell_of(ctx)
    seq = sh.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("no sequence in the record monitor"))
    if item:
        return seq, item
    tl = COR.timeline_panel(sh)
    if tl is not None and tl.sequence == seq:
        video = {t["id"] for t in tl.tracks if t["kind"] == "Video"}
        chosen = [it for t in tl.tracks if t["id"] in video for it in t["items"] if it["id"] in tl.selected]
        if len(chosen) == 1:
            return seq, chosen[0]["id"]
        if len(chosen) > 1:
            raise RuntimeError(TX.tr("choose one picture clip: a shot is one clip"))
    p = COR.place(sh)
    if p is None:
        raise RuntimeError(TX.tr("choose a picture clip in the timeline, or park on one"))
    return seq, p["item"]


def row(ctx, seq, item):
    """The item's shot as the engine lists it, or None."""
    return next((s for s in ctx.engine.shots(seq)["shots"] if s["item"] == item), None)


def send(ctx, app, item=None):
    seq, item = target(ctx, item)
    r = ctx.engine.send_shot(item, target=app)
    shell_of(ctx).say(TX.tr("Shot {name} sent out ({app}): {folder}", name=r['name'], app=TX.tr(APPS[app]), folder=r['folder']))
    if app in PROGRAMS and r.get("script") and ctx.engine.preferences(OPEN).get(OPEN) is not False:
        open_when_made(ctx, seq, item, app, r)
    return r


def open_when_made(ctx, seq, item, app, r):
    """The shot's script opened in its app once its plate (and matte) are written: an app
    opened sooner would find frames missing. Nothing where the app is not on this
    machine, or the plate fails; Settings ▸ Output ▸ Open a shot's app after sending."""
    from PySide6 import QtCore
    program = PROGRAMS[app](ctx.engine)
    if not program:
        return
    sh = shell_of(ctx)
    timer = QtCore.QTimer()
    timer.setInterval(300)
    waiting = sh.__dict__.setdefault("shots_opening", [])

    def look():
        try:
            now = row(ctx, seq, item)
        except Exception:  # noqa: BLE001  (the project closed, the sequence gone)
            now = None
        if now is not None and now["state"] == "making":
            return
        timer.stop()
        if timer in waiting:
            waiting.remove(timer)
        if now is not None and now["state"] != "failed":
            import subprocess
            subprocess.Popen([program, r["script"]], env=app_environment(app), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sh.say(TX.tr("Shot {name} sent out: opening it in {app}", name=r['name'], app=APPS[app]))

    timer.timeout.connect(look)
    waiting.append(timer)
    timer.start()


@action("shot.send_nuke", "Send to Nuke")
def send_nuke(ctx, item=None):
    """Send the chosen picture clip out as a shot for Nuke: its own frames, copied, with
    8 frames of handles each side, and a script that reads the plate and writes the
    result, in a folder of its own in Shots in the output folder. Sent again, the plate
    is cut again into the same folder. One undo step. Gives the shot."""
    return send(ctx, "nuke", item)


@action("shot.send_fusion", "Send to Fusion")
def send_fusion(ctx, item=None):
    """Send the chosen picture clip out as a shot for Fusion: its own frames, copied,
    with 8 frames of handles each side, and a composition that loads the plate and
    saves the result, in a folder of its own in Shots in the output folder. One undo
    step. Gives the shot."""
    return send(ctx, "fusion", item)


def resolve_set_up(folder, comp, timeout=180):
    """The shot in `folder` set up in Resolve by the helper (`resolve_send.py`, a program
    of its own): what it says, {"timeline", "render", "note"} or {"error"}."""
    import json
    import os
    import subprocess
    import sys
    helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resolve_send.py")
    try:
        done = subprocess.run([sys.executable, helper, folder, comp or ""], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                              env={**os.environ, "EDITBRAIN_LANGUAGE": TX.language()})
    except subprocess.TimeoutExpired:
        return {"error": TX.tr("Resolve did not answer: it may be waiting on a message of its own. Answer it, then send again")}
    line = next((x for x in reversed(done.stdout.splitlines()) if x.startswith("{")), None)
    try:
        return json.loads(line) if line else {"error": (done.stderr.strip() or TX.tr("nothing was said"))[-300:]}
    except ValueError:
        return {"error": line[-300:]}


def said_of_resolve(name, got):
    """What Send to Resolve says of the helper's answer."""
    if got.get("error"):
        return TX.tr("Shot {name} is out, but not set up in Resolve: {error}", name=name, error=got['error'])
    how = TX.tr("its render is in Deliver's queue, into the shot's result folder") if got.get("render") else TX.tr("no render job")
    said = TX.tr("Shot {name} is in Resolve (project {project}): timeline {timeline}, its composition on the clip, {how}", name=name, project=got['project'], timeline=got['timeline'], how=how)
    return said + (f". {got['note']}" if got.get("note") else "")


@action("shot.send_resolve", "Send to Resolve")
def send_resolve(ctx, item=None, wait=False):
    """Send the chosen picture clip out as a shot and set it up in DaVinci Resolve: the
    plate as an OpenEXR sequence with its composition, as Send to Fusion makes them,
    then, in the project open in Resolve, the plate in a bin named editbrain shots, a
    timeline of it named for the version, the composition on its clip, and a render
    job that writes the result's frames into the shot's result folder (only where that
    is inside Resolve's media storage: Resolve writes nowhere else). Resolve must be
    running with a project open and its scripting open to other programs. The setting
    up goes on once the plate is made, and the status bar says how it went; `wait`
    true waits for it and gives what Resolve's side said under "resolve"."""
    from PySide6 import QtCore
    sh = shell_of(ctx)
    seq, item = target(ctx, item)
    r = send(ctx, "fusion", item)

    def ready():
        now = row(ctx, seq, item)
        return now is None or now["state"] != "making", now

    def set_up(now):
        if now is None or now["state"] == "failed":
            return {"error": (now or {}).get("problem") or TX.tr("its plate was not made")}
        return resolve_set_up(r["folder"], r.get("script") or "")

    if wait:
        import time
        t0 = time.time()
        while time.time() - t0 < 600:
            ok, now = ready()
            if ok:
                break
            time.sleep(0.2)
        r["resolve"] = set_up(now)
        sh.say(said_of_resolve(r["name"], r["resolve"]))
        return r

    # Not held: the plate is looked for now and then, then Resolve's side runs aside.
    def look():
        ok, now = ready()
        if not ok:
            QtCore.QTimer.singleShot(400, look)
            return
        import threading
        box = {}
        work = threading.Thread(target=lambda: box.update(got=set_up(now)), daemon=True)
        work.start()

        def done():
            if work.is_alive():
                QtCore.QTimer.singleShot(300, done)
                return
            sh.say(said_of_resolve(r["name"], box.get("got") or {"error": TX.tr("nothing was said")}))
        done()
    sh.say(TX.tr("Shot {name} sent out: setting it up in Resolve once its plate is made", name=r['name']))
    QtCore.QTimer.singleShot(200, look)
    return r


@action("shot.send_plate", "Send the plate alone")
def send_plate(ctx, item=None):
    """Send the chosen picture clip out as a shot with no app's script: the plate with
    its handles and a file saying what it is, for any app. The result is a movie of the
    plate's length saved in the shot's result folder. One undo step. Gives the shot."""
    return send(ctx, "", item)


@action("shot.take", "Take the result")
def take(ctx, item=None, path=""):
    """Bring the chosen shot's result back: the newest in its result folder (a movie, or
    for a shot sent as an image sequence a folder of frames; or `path`) comes into the
    project's library and the clip plays it, frame for frame
    where the original was. Its clip goes in the bin used last, and a shot's later
    versions go where its first is, stacked there with the newest on top. One undo
    step once it is in."""
    sh = shell_of(ctx)
    seq, item = target(ctx, item)
    r = row(ctx, seq, item)
    if r is None:
        raise RuntimeError(TX.tr("that clip is not a shot sent out"))
    if not path and r["state"] != "back":
        raise RuntimeError(TX.tr("no result yet for {name}: it is looked for in {folder}/result", name=r['name'], folder=r['folder']))
    host = TI._bin_host(sh)
    took = ctx.engine.take_shot(item, path=path, bin=getattr(getattr(host, "instance", None), "bin", 0) or 0)
    sh.say(TX.tr("Taking version {version} of {name}: its script has none of the work in it yet. Save the script in its app, then Clip ▸ Shot ▸ Keep the saved script with this version",
                 version=took['version'], name=r['name']) if took.get("script") == "as_sent" else TX.tr("Taking version {version} of {name}", version=took['version'], name=r['name']))
    return took



@action("shot.keep_script", "Keep the saved script with this version")
def keep_script(ctx, clip=None, path=""):
    """Put right the script kept with a shot's version: one taken before its script was
    saved has the script as it was sent, with none of the work. Keeps the copy the
    result's render left beside it, else the script in the shot's folder as it stands
    now (or `path`). `clip`, else the one clip chosen in the bin, or the clip the chosen
    timeline piece plays. One undo step."""
    sh = shell_of(ctx)
    if clip is None:
        from editbrain_shell.colour import clips_here
        clips = clips_here(ctx)
        if len(clips) != 1:
            raise RuntimeError(TX.tr("choose one version of a shot (its clip in the bin, or its piece in the timeline)"))
        clip = clips[0]
    r = ctx.engine.keep_shot_script(int(clip), path=path)
    sh.say(TX.tr("{name} is kept with this version, from {from_}", name=r['name'], from_=r['from']))
    return r


def play(ctx, item, pick, what):
    seq, item = target(ctx, item)
    r = row(ctx, seq, item)
    if r is None:
        raise RuntimeError(TX.tr("that clip is not a shot sent out"))
    n = pick(r)
    if n == r["playing"]:
        shell_of(ctx).say(TX.tr("{name} already plays {what}", name=r['name'], what=what))
        return r
    r = ctx.engine.set_shot_version(item, n)
    shell_of(ctx).say(TX.tr("{name} plays the original", name=r['name']) if n == 0 else TX.tr("{name} plays version {version}", name=r['name'], version=n))
    return r


@action("shot.play_original", "Play the original")
def play_original(ctx, item=None):
    """Have the chosen shot's clip play its original again, where it is and as long as
    it is; its versions are kept. One undo step."""
    return play(ctx, item, lambda r: 0, TX.tr("the original"))


@action("shot.play_newest", "Play the newest version")
def play_newest(ctx, item=None):
    """Have the chosen shot's clip play the newest version taken, where it is and as
    long as it is. One undo step."""
    def pick(r):
        there = clips_there(ctx, [v.get("clip") for v in r["versions"]])
        left = [n for n, v in enumerate(r["versions"], 1) if v.get("clip") in there]
        if not left:
            raise RuntimeError(TX.tr("no version of {name} has been taken", name=r['name']) if not r["versions"] else TX.tr("every version of {name} was deleted from the project", name=r['name']))
        return left[-1]
    return play(ctx, item, pick, TX.tr("its newest version"))


@action("shot.play_version", "Play a version")
def play_version(ctx, item=None, version=1):
    """Have the chosen shot's clip play version `version` of those taken (1 the first),
    where it is and as long as it is. One undo step."""
    def pick(r):
        if not 1 <= version <= len(r["versions"]):
            raise RuntimeError(TX.tr("{name} has {count} versions: no version {version}", name=r['name'], count=len(r['versions']), version=version))
        return version
    return play(ctx, item, pick, f"version {version}")


def clips_there(ctx, ids):
    """Those of `ids` that are still clips in the project."""
    there = set()
    for i in ids:
        try:
            there |= {o["id"] for o in ctx.engine.objects(ids=[i])}
        except Exception:  # noqa: BLE001  (gone: the engine says so)
            pass
    return there


def add_menu(m, ctx, item, shot, tag):
    """A picture clip's Shot entries on its right-click in the timeline: what it plays
    (the original or a version, the one playing ticked), the result waiting, its script,
    and sending it out. `shot`: its editbrain.shot, or None; `tag`: how it stands."""
    if shot:
        versions = shot.get("versions") or []
        playing = shot.get("playing") or 0
        m.command("shot.play_original", checked=playing == 0, item=item)
        there = clips_there(ctx, [v.get("clip") for v in versions])
        for n, v in enumerate(versions, 1):
            # A version whose clip was deleted keeps its number, grayed: the others keep theirs.
            m.command("shot.play_version", TX.tr("Play version {n}", n=n), checked=playing == n, item=item, version=n,
                      why=None if v.get("clip") in there else TX.tr("This version's clip was deleted from the project"))
        m.sep()
        m.command("shot.take", item=item, why=None if tag == "result back" else TX.tr("No result is waiting in the shot's result folder"))
        if playing and versions[playing - 1].get("clip"):
            m.command("shot.open_script", clip=versions[playing - 1]["clip"])
            m.command("shot.keep_script", clip=versions[playing - 1]["clip"])
        m.sep()
    for name in ("shot.send_nuke", "shot.send_fusion", "shot.send_resolve", "shot.send_plate"):
        m.command(name, item=item)


@action("shot.say", "Say which shots are out")
def say(ctx):
    """Say each shot of the record monitor's sequence and how it stands: out, a result
    back and waiting to be taken, in (and which version plays), or failed and why.
    Gives the shots as the engine lists them."""
    sh = shell_of(ctx)
    seq = sh.monitor_states["record"].sequence
    if not seq:
        raise RuntimeError(TX.tr("no sequence in the record monitor"))
    shots = ctx.engine.shots(seq)["shots"]
    if not shots:
        sh.say(TX.tr("No shot of this sequence has been sent out"))
        return shots

    def one(s):
        how = TX.tr(STATES[s["state"]]) if s["state"] in STATES else s["state"]
        if s["state"] == "in":
            how = TX.tr("in, version {version} of {count}", version=s['playing'], count=len(s['versions']))
        elif s["state"] == "failed":
            how = TX.tr("failed: {problem}", problem=s['problem'])
        return f"{s['name']} {how}"
    sh.say(TX.tr("Shots: {shots}", shots="; ".join(one(s) for s in shots)))
    return shots


def nuke_program(engine):
    """Nuke's program: the one Settings names, else the newest Nuke<version> folder in the
    places its installer offers. None if there is none."""
    import glob
    import os
    given = (engine.preferences(NUKE).get(NUKE) or "").strip()
    if given:
        return given if os.path.isfile(given) else None
    found = sorted(p for top in (os.path.expanduser("~"), "/usr/local", "/opt", "/Applications", "C:/Program Files")  # not text
                   for p in glob.glob(os.path.join(top, "Nuke[0-9]*", "Nuke[0-9]*.[0-9]*")) if os.path.isfile(p) and os.access(p, os.X_OK))
    return found[-1] if found else None


def fusion_program(engine):
    """Fusion Studio's program: the one Settings names, else the newest Fusion<version>
    folder where its installer puts one. None if there is none."""
    import glob
    import os
    given = (engine.preferences(FUSION).get(FUSION) or "").strip()
    if given:
        return given if os.path.isfile(given) else None
    found = sorted(p for pattern in ("/opt/BlackmagicDesign/Fusion[0-9]*/Fusion", "/Applications/Blackmagic Fusion [0-9]*/Fusion.app/Contents/MacOS/Fusion",  # not text
                                     "C:/Program Files/Blackmagic Design/Fusion [0-9]*/Fusion.exe")  # not text
                   for p in glob.glob(pattern) if os.path.isfile(p) and os.access(p, os.X_OK))
    return found[-1] if found else None


def app_environment(app):
    """The environment an app is started in. Fusion on Linux has the system's OpenSSL
    loaded first where that is version 3: Fusion 21 falls over at its start beside it
    otherwise."""
    import os
    env = dict(os.environ)
    ssl = ["/usr/lib/x86_64-linux-gnu/libcrypto.so.3", "/usr/lib/x86_64-linux-gnu/libssl.so.3"]
    if app == "fusion" and all(os.path.exists(x) for x in ssl):
        env["LD_PRELOAD"] = ":".join(ssl + ([env["LD_PRELOAD"]] if env.get("LD_PRELOAD") else []))
    return env


PROGRAMS = {"nuke": nuke_program, "fusion": fusion_program}


@action("shot.open_script", "Open the version's script")
def open_script(ctx, clip=None, launch=True):
    """Open the script that made a shot's version, versioned up: the Nuke script or
    Fusion composition as it stood when that version's result was taken, kept in the
    project with its clip, written to the shot's folder as the next version's script,
    the result it writes named for that version. A next version's script already begun
    there is opened as it is. `clip`, else the one clip chosen in the bin, or the clip
    the chosen timeline piece plays. It is opened in its app, Nuke or
    Fusion Studio, where that is found (Settings ▸ Output ▸ Nuke, Fusion); where it is
    not, where the script is written is said. `launch` false: written only."""
    sh = shell_of(ctx)
    if clip is None:
        from editbrain_shell.colour import clips_here
        clips = clips_here(ctx)
        if len(clips) != 1:
            raise RuntimeError(TX.tr("choose one version of a shot (its clip in the bin, or its piece in the timeline)"))
        clip = clips[0]
    r = ctx.engine.write_shot_script(int(clip))
    app = APPS.get(r["app"], r["app"])
    find = PROGRAMS.get(r["app"])
    program = find(ctx.engine) if find and launch else None
    if program:
        import subprocess
        subprocess.Popen([program, r["path"]], env=app_environment(r["app"]), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sh.say(TX.tr("Opening {name} in {app}", name=r['name'], app=app))
        r["opened"] = program
    elif find:
        sh.say(TX.tr("{name} is written to {path}: {app} was not found (Settings ▸ Output ▸ {app} says where it is)", name=r['name'], path=r['path'], app=app) if launch else
               TX.tr("{name} is written to {path}", name=r['name'], path=r['path']))
    else:
        sh.say(TX.tr("{name} is written to {path}, for {app} to open", name=r['name'], path=r['path'], app=app))
    return r
