"""Checks a panel file before the shell loads it:

    PYTHONPATH=python:python/editbrain_api .venv/bin/python -m editbrain_shell check my_panel.py [--engine]

It loads the file on its own (no window shown) and, for each panel kind it registers:
the name and its actions' names are the plugin's own, each action has its help text, its keys are keys and run its
actions, it builds a widget, says its state as JSON and restores it into a new one,
takes a burst of the engine's events and a theme change, and closes; with the time
each takes. Its engine is a stand-in that refuses every call, as an engine that is not
there would; --engine gives it the running engine instead, and what it does there is
done (a monitor takes its picture, a seek moves the playhead).
"""

import argparse
import json
import os
import sys
import time
import traceback

from editbrain import registry
from editbrain import text as TX

# Each event a panel is sent takes less than this, on average, or the shell keeps up
# with 30 playhead updates a second across many panels only just.
EVENT_BUDGET_MS = 1.0
BUILD_BUDGET_MS = 100.0


class NoEngine:
    """An engine that is not there: every call is refused."""

    def __getattr__(self, name):
        def refuse(*a, **k):
            from editbrain.client import EngineError
            raise EngineError(TX.tr("no engine (checking): {name}", name=name))
        return refuse


class Shell:
    """What a panel's context reaches, without windows."""

    def __init__(self, engine, theme):
        from .panels import MonitorState
        self.engine, self.theme = engine, theme
        self.monitor_states = {"record": MonitorState(), "source": MonitorState()}
        self.said = []
        self.playing = False
        self.widgets, self.windows = {}, []

    def changed(self):
        pass

    def panel_font(self, kind, name):
        return self.theme.font(name)

    def key_text(self, action):
        return ""

    def focused_panel(self):
        return None

    def refused(self, text):
        self.said.append(text)

    def open_panel(self, panel, next_to=None):
        raise RuntimeError(TX.tr("the checker opens no other panels: try opening it in the shell"))

    def say(self, text):
        self.said.append(text)

    def show_tip(self, text, widget=None):
        self.said.append(text)

    def ask(self, text, choices):
        self.said.append(text)
        return None

    def pick(self, title, text, items, current=0):
        self.said.append(text)
        return None


class Host:
    def __init__(self, kind):
        self.panel = {"id": "check", "kind": kind, "title": "Check", "args": {}}  # not text


def events(n):
    """n of each event a panel is sent, as the engine sends them."""
    from editbrain.v1 import stream_pb2 as S
    out = []
    for i in range(n):
        out.append(S.Event(seq=len(out) + 1, transport=S.Transport(session_open=True, sequence=1, rate_num=24000, rate_den=1001,
                                                                  frame=i, end_frame=n, monitor=1, motion_num=1, motion_den=1)))
        out.append(S.Event(seq=len(out) + 1, view=S.ViewUpdate(target=1, key="editbrain.mark_in", value_json=str(i * 29429400))))
        out.append(S.Event(seq=len(out) + 1, preference=S.PreferenceUpdate(key="check.value", value_json=json.dumps(i))))
        out.append(S.Event(seq=len(out) + 1, project=S.ProjectUpdate(open=True, path="/check.ebproj", version=i + 1,
                                                                      updates_json=json.dumps([{"version": i + 1, "label": "edit", "changes": []}]))))
    out.append(S.Event(seq=len(out) + 1, project=S.ProjectUpdate(open=True, path="/check.ebproj", version=n + 1, reload=True)))
    return out


class Report:
    def __init__(self):
        self.fails = []

    def line(self, ok, what):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            self.fails.append(what)
        return ok


def check_kind(r, kind, engine, built_in):
    from . import actions as A
    from .panels import Context
    from .theme import Theme
    from PySide6 import QtWidgets
    print(f"== panel {kind.kind!r} ({kind.title})")
    ns = kind.kind.split(".")[0]
    r.line(built_in or ("." in kind.kind and ns != "editbrain"),
           f"its name is the plugin's own (\"plugin.name\", not \"editbrain.\"): {kind.kind}")  # not text
    names = [a.name for a in kind.actions]
    for a in kind.actions:
        r.line(built_in or a.name.startswith(ns + "."), f"action {a.name} is named for the plugin ({ns}.…)")  # not text
        r.line(bool(a.title), f"action {a.name} has a title")
        r.line(bool(a.doc), f"action {a.name} has its help text (a docstring: Help shows it, and F1 on it)")  # not text
        r.line(a.name not in A.ACTIONS, f"action {a.name} is not the interface's own")  # not text
    r.line(len(set(names)) == len(names), "no action is named twice")  # not text
    for key, b in (kind.cls.keys or {}).items():
        name = b if isinstance(b, str) else (b.get("action") if isinstance(b, dict) else None)
        r.line(A.normal(key) == key, f"key {key!r} is written as keymaps write keys ({A.normal(key)!r})")  # not text
        r.line(name in names or name in A.ACTIONS, f"key {key} runs an action there is ({name})")  # not text
    shell = Shell(engine, Theme())
    host = Host(kind.kind)

    def timed(what, f):
        t0 = time.perf_counter()
        try:
            out = f()
        except Exception:  # noqa: BLE001
            r.line(False, f"{what}:\n" + traceback.format_exc())
            return None, None
        return out, (time.perf_counter() - t0) * 1e3

    inst, ms = timed("it is made", lambda: kind.cls(Context(shell, host)))  # not text
    if inst is None:
        return
    w, ms = timed("it builds", inst.build)  # not text
    if ms is None:
        return
    r.line(isinstance(w, QtWidgets.QWidget), f"build() gives a widget ({type(w).__name__})")
    r.line(ms < BUILD_BUDGET_MS, f"it builds in {ms:.1f} ms (under {BUILD_BUDGET_MS:.0f})")  # not text
    if not isinstance(w, QtWidgets.QWidget):
        return
    w.resize(640, 360)
    w.show()
    QtWidgets.QApplication.processEvents()
    evs = events(250)
    _, ms = timed(f"it takes {len(evs)} events", lambda: [inst.on_event(e) for e in evs] and QtWidgets.QApplication.processEvents())  # not text
    if ms is not None:
        each = ms / len(evs)
        r.line(each < EVENT_BUDGET_MS, f"it takes {len(evs)} events, {each * 1e3:.0f} µs each (under {EVENT_BUDGET_MS * 1e3:.0f})")  # not text
    shell.theme = Theme({"colors": {"window": "#203040", "text": "#ffeecc"}, "sizes": {"divider": 7}})
    _, ms = timed("it takes a theme change", inst.on_theme)  # not text
    if ms is not None:
        r.line(True, f"it takes a theme change ({ms:.1f} ms)")  # not text
    state, ms = timed("it says its state", inst.state)  # not text
    if ms is not None:
        try:
            json.dumps(state)
            r.line(True, f"its state is JSON ({len(json.dumps(state))} bytes)")  # not text
        except (TypeError, ValueError) as e:
            r.line(False, f"its state is JSON: {e}")  # not text
            state = None
    again, _ = timed("a new one is made", lambda: kind.cls(Context(shell, host)))  # not text
    if again is not None:
        w2, _ = timed("the new one builds", again.build)  # not text
        if w2 is not None:
            _, ms = timed("the new one restores the state", lambda: again.restore(state or {}))  # not text
            if ms is not None:
                r.line(True, f"a new one restores the state ({ms:.1f} ms)")  # not text
            timed("the new one closes", again.close)  # not text
            w2.deleteLater()
    _, ms = timed("it closes", inst.close)  # not text
    if ms is not None:
        r.line(True, "it closes")  # not text
    w.deleteLater()
    QtWidgets.QApplication.processEvents()
    if shell.said:
        print(f"  (it said: {'; '.join(shell.said[:5])})")


def main(argv):
    ap = argparse.ArgumentParser(prog="editbrain_shell check")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--engine", action="store_true", help="give the panels the running engine (what they do is done)")
    ap.add_argument("--socket")
    a = ap.parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    from .theme import Theme
    from .panels import BUILT_IN
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    Theme().apply(app)
    engine = NoEngine()
    if a.engine:
        from editbrain.client import Engine
        engine = Engine(a.socket)
        print("(with the running engine: what the panels do is done)")
    else:
        print("(with a stand-in engine that refuses every call; --engine for the running one)")
    # The interface's own kinds are loaded first, as in the shell, so a name taken
    # twice shows.
    registry.load(BUILT_IN)
    r = Report()
    for f in a.files:
        path = os.path.abspath(f)
        print(f"== {f}")
        t0 = time.perf_counter()
        try:
            registry.load(path, reload=True)
        except Exception:  # noqa: BLE001
            r.line(False, "it loads:\n" + traceback.format_exc())  # not text
            continue
        r.line(True, f"it loads ({(time.perf_counter() - t0) * 1e3:.1f} ms)")  # not text
        kinds = [registry.panels[n] for w, n in registry.owned(path) if w == "panel"]
        r.line(bool(kinds), f"it registers a panel kind ({', '.join(k.kind for k in kinds) or 'none'})")  # not text
        for k in kinds:
            check_kind(r, k, engine, os.path.dirname(path) == BUILT_IN)
    print(f"panel check: {'FAIL (' + str(len(r.fails)) + ')' if r.fails else 'PASS'}")
    return 1 if r.fails else 0
