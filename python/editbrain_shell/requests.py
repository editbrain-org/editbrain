"""Actions asked for from outside the shell: the AI connector, a script.

The shell's actions run in the shell, so another program can't call them. It asks
through the engine instead: a preference "shell.request.<id>" holding {"action", "args"}
(SetPreference). The shell runs it at once and answers in "shell.reply.<id>": {"ok":
true, "result": <what the action gave>} or {"ok": false, "error": "..."}. The asker
reads the reply and removes both (`ask` here does all of that). Nothing is asked of the
user and nothing is said on screen: the asker reports.

Also here: actions mostly for the connector, any of which a key or button may run too:
shell.restart, shell.screenshot."""

import json
import os
import time
import uuid

from PySide6 import QtCore, QtWidgets

from editbrain import runtime
from editbrain import text as TX

from . import actions as A
from .actions import action

REQUEST, REPLY = "shell.request.", "shell.reply."
CONNECTED = "ai.connected"  # the AI connector's: {name: {"mode", "since", "pid"}}


def handle(shell, key, value_json):
    """A request seen on the engine's stream: run it, and answer."""
    rid = key[len(REQUEST):]
    try:
        req = json.loads(value_json)
        name, args = req.get("action"), req.get("args") or {}
        a = A.ACTIONS.get(name)
        if a is None:
            raise LookupError(TX.tr("no action {name} (shell.actions lists them)", name=repr(name)))
        result = a.fn(A.Context(shell, None), **{**a.args, **args})
        reply = {"ok": True, "result": json.loads(json.dumps(result, default=str))}
    except Exception as e:  # noqa: BLE001  (any failure is the asker's to see)
        reply = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    shell.engine.set_preference(REPLY + rid, reply)


def ask(engine, name, /, timeout=10.0, **args):
    """From another program: run shell action `name` with `args` in the running shell,
    and give what it returned (raises RuntimeError with the shell's reason, or
    TimeoutError when no shell answers). The engine and the action are given by place,
    so an action's own argument may be called `name` or `engine` (shell.use_face's is)."""
    rid = uuid.uuid4().hex[:12]
    engine.set_preference(REQUEST + rid, {"action": name, "args": args})
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < timeout:
            got = engine.preferences(REPLY + rid).get(REPLY + rid)
            if got is not None:
                if got.get("ok"):
                    return got.get("result")
                raise RuntimeError(got.get("error") or TX.tr("the shell refused"))
            time.sleep(0.02)
        raise TimeoutError(TX.tr("no shell answered {name} in {timeout} s (is editbrain's shell running?)", name=repr(name), timeout=f"{timeout:g}"))
    finally:
        engine.set_preference(REQUEST + rid, remove=True)
        engine.set_preference(REPLY + rid, remove=True)


def tidy(engine):
    """Requests and replies left by a program that stopped while it waited (nobody can be
    waiting on a shell that wasn't running): taken away as a shell starts."""
    try:
        for k in list(engine.preferences(REQUEST)) + list(engine.preferences(REPLY)):
            engine.set_preference(k, remove=True)
    except Exception:  # noqa: BLE001
        pass


def show_connected(shell, value=...):
    """The status bar names each AI connected and its mode: "AI: connector (helper)",
    in the error color when one is in debug mode. A connector that went without saying
    so (its process gone) is left out; looked at again every few seconds."""
    if not shell.windows:
        return
    if value is ...:
        value = shell.engine.preferences(CONNECTED).get(CONNECTED)
    shell.ai_connected = value or {}
    lab = getattr(shell, "ai_label", None)
    if lab is None:
        lab = shell.ai_label = QtWidgets.QLabel()
        shell.windows[0].statusBar().addPermanentWidget(lab)
        shell.ai_timer = QtCore.QTimer(lab, interval=5000)
        shell.ai_timer.timeout.connect(lambda: show_connected(shell, shell.ai_connected))
    live = {n: v for n, v in sorted(shell.ai_connected.items()) if _alive(v.get("pid"))}
    if not live:
        lab.hide()
        shell.ai_timer.stop()
        return
    debug = any(v.get("mode") == "debug" for v in live.values())
    lab.setText("AI: " + ", ".join(f"{n} ({v.get('mode', 'helper')})" for n, v in live.items()))
    lab.setStyleSheet(f"color: {shell.theme.color('error' if debug else 'text_dim').name()}; padding: 0 8px")
    since = ", ".join(f"{n}: {v.get('since', '?')}" for n, v in live.items())
    lab.setToolTip(TX.tr("Connected to editbrain since {since}. Debug mode: it reads the logs and playback statistics too.", since=since) if debug
                   else TX.tr("Connected to editbrain since {since}. Helper mode.", since=since))
    lab.show()
    shell.ai_timer.start()


def _alive(pid):
    if not pid:
        return True  # said without a process (another machine): taken at its word
    return runtime.alive(pid)


@action("shell.restart", "Restart the shell")
def restart(ctx):
    """Close the interface and start it again at once, in a fresh process (shell code
    changed since it began is used), the engine, the project, the layout and work going
    on (renders, ingests) carrying on. While playing, it refuses: the monitors close and
    open again."""
    sh = ctx.shell
    if sh.playing:
        raise RuntimeError(TX.tr("playing: stop first (the monitors close and open again)"))
    if sh.relaunch is None:
        raise RuntimeError(TX.tr("this shell can't start itself again (it runs inside something else)"))
    QtCore.QTimer.singleShot(0, lambda: sh.quit(relaunch=True))
    return "starting again"  # not text


def grab(w):
    """A window as the screen shows it, a pixmap. The screen's own pixels (under Hyprland,
    the compositor's): the monitors are drawn by the engine into windows of their own,
    which a grab of the widgets would show black."""
    from . import hyprland
    shot = hyprland.grab(w)  # under Hyprland, XWayland's screen is black: the compositor's pixels
    if shot is not None:
        return shot
    screen = w.screen()
    # Qt takes the place on that screen, not on the whole desktop (it adds the screen's
    # origin itself): given the desktop's, a window on a screen right of another was
    # grabbed off its edge, black.
    rect = w.frameGeometry().translated(-screen.geometry().topLeft()) if screen is not None else None
    shot = screen.grabWindow(0, *rect.getRect()) if screen is not None else w.grab()
    return w.grab() if shot.isNull() else shot


@action("shell.screenshot", "Save a picture of the interface")
def screenshot(ctx, path="", window=0):
    """A PNG of an editbrain window (the first, or `window`), the monitors' pictures as
    shown, saved to `path` (else the state folder's screenshots/). Gives the path."""
    sh = ctx.shell
    w = sh.windows[int(window)]
    if not path:
        state = runtime.state_home()
        folder = os.path.join(state, "editbrain", "screenshots")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, time.strftime("%Y-%m-%d %H.%M.%S") + ".png")
    if not grab(w).save(path, "PNG"):
        raise OSError(TX.tr("could not save {path}", path=path))
    sh.say(TX.tr("Saved a picture of the interface: {path}", path=path))
    return path


@action("shell.selection", "What is chosen")
def selection(ctx):
    """What is chosen in each open panel, for scripts and the AI connector: the
    timeline's items (with its sequence), each bin's clips and sequences, the Bins
    tree's bins and folders; and which panel has the keys. Ids are the engine's."""
    sh = ctx.shell
    out = {"focused": None, "timeline": [], "bins": [], "tree": []}
    focused = sh.focused_panel()
    if focused is not None:
        out["focused"] = {"kind": focused["kind"], "id": focused["id"]}
    for h in sh.widgets.values():
        inst, kind = h.instance, h.panel["kind"]
        if inst is None:
            continue
        if kind == "timeline":
            tracks = {t["id"]: t for t in inst.tracks}
            items = [{"id": it["id"], "track": t["id"], "track_label": t.get("label"), "start": it["start"], "dur": it["dur"]}
                     for t in tracks.values() for it in t["items"] if it["id"] in inst.selected]
            if items:
                out["timeline"].append({"sequence": inst.sequence, "items": items})
        elif kind == "bin":
            ids = inst.chosen()
            if ids:
                out["bins"].append({"bin": inst.bin, "chosen": ids})
        elif kind == "bins":
            ids = inst.chosen()
            if ids:
                out["tree"] = ids
    return out
