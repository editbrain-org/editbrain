"""The Titler's Python scripts run (docs/titler-spec.md §5.3), for the engine: it decides
which of a title's scripts are to run (never one held as from elsewhere), starts this
worker, and keeps what the scripts worked out in the title, so a scripted title plays
and renders as fast as any other, with no Python running.

    .venv/bin/python python/title_script_worker.py --serve

A job is a line of JSON on stdin; it answers "result <JSON>" or "failed <why>", as the
other workers do.

    {"op": "run", "scripts": [...], "length", "fps"}
        -> {"ran": [{"baked": {...}} or {"error": {"where", "message", "line", "text"}}]},
        one for each script, in order. All of them together may take TIME_LIMIT seconds.

Two kinds of script:

**Text effect** ({"kind": "text", "code", "name", "layer", "unit": "chars" | "words" |
"lines", "seed", "units": {"chars": [{"index", "text", "bounds"}], ...}}): an animator on
a text layer, whose code defines

    def animate(unit, t):
        # unit.index, unit.count, unit.kind ("chars"/"words"/"lines"), unit.text,
        # unit.bounds [x0, y0, x1, y1] (frame heights), unit.layer (its id);
        # t: the frame, from 0; also `length` (frames), `fps`, `math`, `random` (seeded)
        return {"opacity": 0.5, "position": [dx, dy], "scale": 1.2, "rotation": 15,
                "tracking": 0.1, "fill": "#ff0000"}   # any of these, or None: untouched

**Title effect** ({"kind": "title", "code", "seed", "doc": the title's document}): the
title's own script, whose code defines

    def frame(t, title):
        # title.layers: the layer ids; title.length, title.fps
        return {"name_text": {"transform.position": [0, 0.1], "transform.opacity": 0.5}}

any keyframeable property of any layer, by its path, set at that frame.

What a script prints goes to the worker's log, not to the engine.
"""

import argparse
import inspect
import json
import math
import os
import random
import sys
import time
import traceback
import types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import text as TX  # noqa: E402  (the standard library only)

TEXT_PROPS = ("opacity", "position", "scale", "rotation", "tracking", "fill")
TIME_LIMIT = 20.0           # seconds a title's scripts may take before they are stopped


class ScriptError(Exception):
    """A script that failed: `where` names it (a layer's animator or the title), `line`
    its line, if known."""

    def __init__(self, where, message, line=None):
        super().__init__(f"{where}: line {line}: {message}" if line else f"{where}: {message}")
        self.where, self.message, self.line = where, message, line


def all_layers(doc):
    out = []

    def walk(ls):
        for l in ls or []:
            out.append(l)
            walk(l.get("children"))
    walk(doc.get("layers"))
    return out


def _line_of(tb):
    """The script's own line where it failed, if it is in the traceback."""
    for fr in reversed(traceback.extract_tb(tb)):
        if fr.filename == "<script>":
            return fr.lineno
    return None


class _Random(random.Random):
    """A script's `random`: seeded, so it draws the same every time it runs, and with
    `random.Random(n)` for a generator of its own."""
    Random = random.Random


def _compile(code, where, name, seed):
    space = {"math": math, "random": _Random(seed), "__name__": "title_script"}
    try:
        exec(compile(code, "<script>", "exec"), space)  # noqa: S102 - the person's own script, run because they said so
    except SyntaxError as ex:
        raise ScriptError(where, ex.msg, ex.lineno) from None
    except Exception as ex:  # noqa: BLE001
        raise ScriptError(where, f"{type(ex).__name__}: {ex}", _line_of(ex.__traceback__)) from None
    fn = space.get(name)
    if not callable(fn):
        raise ScriptError(where, TX.tr("it needs a function {name}(…)", name=name))
    return fn, space


def _call(fn, where, *args):
    try:
        return fn(*args)
    except Exception as ex:  # noqa: BLE001
        raise ScriptError(where, f"{type(ex).__name__}: {ex}", _line_of(ex.__traceback__)) from None


def _number_pair(v, where, prop):
    if isinstance(v, (int, float)):
        return [float(v), float(v)] if prop == "scale" else None
    if isinstance(v, (list, tuple)) and len(v) >= 2 and all(isinstance(x, (int, float)) for x in v[:2]):
        return [float(v[0]), float(v[1])]
    raise ScriptError(where, TX.tr("{prop} must be [x, y] or one number, not {value}", prop=prop, value=repr(v)) if prop == "scale" else TX.tr("{prop} must be [x, y], not {value}", prop=prop, value=repr(v)))


def _text_value(prop, v, where):
    if v is None:
        return None
    if prop in ("position", "scale"):
        return _number_pair(v, where, prop)
    if prop == "fill":
        if isinstance(v, str) or (isinstance(v, (list, tuple)) and len(v) in (3, 4)):
            return v if isinstance(v, str) else [float(x) for x in v]
        raise ScriptError(where, TX.tr("fill must be \"#rrggbb\" or [r, g, b(, a)], not {value}", value=repr(v)))
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    raise ScriptError(where, TX.tr("{prop} must be a number, not {value}", prop=prop, value=repr(v)))


def bake_text(s, length, fps, deadline):
    """Run one text effect over `length` frames: its `baked` block."""
    layer_id = s.get("layer")
    where = f"{s.get('name') or 'text script'} on {layer_id}"
    kind = s.get("unit") if s.get("unit") in ("chars", "words", "lines") else "chars"
    us = (s.get("units") or {}).get(kind) or []
    seed = s.get("seed")
    fn, space = _compile(s["code"], where, "animate", 7 if seed is None else seed)
    space["length"], space["fps"] = length, fps
    takes_three = len(inspect.signature(fn).parameters) >= 3
    objs = [types.SimpleNamespace(index=u["index"], count=len(us), kind=kind, text=u["text"], bounds=u["bounds"], layer=layer_id) for u in us]
    values = {p: [] for p in TEXT_PROPS}
    for t in range(length):
        rows = {p: [None] * len(objs) for p in TEXT_PROPS}
        for k, u in enumerate(objs):
            r = _call(fn, where, u, t, None) if takes_three else _call(fn, where, u, t)
            if r is None:
                continue
            if not isinstance(r, dict):
                raise ScriptError(where, TX.tr("animate must return a dict or None, not {kind}", kind=type(r).__name__))
            for p, v in r.items():
                if p not in rows:
                    raise ScriptError(where, TX.tr("no property {prop} (it can set {props})", prop=repr(p), props=", ".join(TEXT_PROPS)))
                rows[p][k] = _text_value(p, v, where)
        for p in TEXT_PROPS:
            values[p].append(rows[p])
        if time.monotonic() > deadline:
            raise ScriptError(where, TX.tr("took over {secs} seconds; stopped at frame {frame}", secs=f"{TIME_LIMIT:.0f}", frame=t))
    # Only the properties it set at all.
    values = {p: v for p, v in values.items() if any(x is not None for row in v for x in row)}
    return {"unit": kind, "from": 0, "values": values}


def bake_title(s, length, fps, deadline):
    """Run the title's script over `length` frames: its `baked` block."""
    where = TX.tr("title script")
    doc = s.get("doc") or {}
    seed = s.get("seed")
    fn, space = _compile(s["code"], where, "frame", 7 if seed is None else seed)
    space["length"], space["fps"] = length, fps
    layers = all_layers(doc)
    ids = [l.get("id") for l in layers if l.get("id")]
    by_id = {l.get("id"): l for l in layers}

    def position(lid):
        return list((by_id.get(lid, {}).get("transform") or {}).get("position") or [0.0, 0.0])

    def prop(lid, path, default=None):
        cur = by_id.get(lid, {})
        for p in path.split("."):
            if not isinstance(cur, dict) or p not in cur:
                return default
            cur = cur[p]
        return cur
    title = types.SimpleNamespace(layers=[l.get("id") for l in doc.get("layers") or [] if l.get("id")], all_layers=ids, length=length, fps=fps,
                                  position=position, prop=prop)
    out = {}
    for t in range(length):
        r = _call(fn, where, t, title)
        if r is None:
            continue
        if not isinstance(r, dict):
            raise ScriptError(where, TX.tr("frame must return a dict of layer id -> {{path: value}}, not {kind}", kind=type(r).__name__))
        for lid, props in r.items():
            if lid not in by_id:
                raise ScriptError(where, TX.tr("no layer {layer} (layers: {layers})", layer=repr(lid), layers=", ".join(ids)))
            if not isinstance(props, dict):
                raise ScriptError(where, TX.tr("layer {layer}: a dict of property path -> value, not {value}", layer=lid, value=repr(props)))
            for path, v in props.items():
                if not isinstance(v, (int, float, str, list, tuple, bool)) and v is not None:
                    raise ScriptError(where, TX.tr("layer {layer} {path}: a number, text or list, not {kind}", layer=lid, path=path, kind=type(v).__name__))
                col = out.setdefault(lid, {}).setdefault(path, [None] * length)
                col[t] = list(v) if isinstance(v, tuple) else (round(v, 6) if isinstance(v, float) else v)
        if time.monotonic() > deadline:
            raise ScriptError(where, TX.tr("took over {secs} seconds; stopped at frame {frame}", secs=f"{TIME_LIMIT:.0f}", frame=t))
    return {"from": 0, "layers": out}


def run(job):
    length, fps = int(job["length"]), float(job.get("fps") or 24.0)
    deadline = time.monotonic() + TIME_LIMIT
    ran = []
    for s in job["scripts"]:
        try:
            ran.append({"baked": bake_text(s, length, fps, deadline) if s.get("kind") == "text" else bake_title(s, length, fps, deadline)})
        except ScriptError as ex:
            ran.append({"error": {"where": ex.where, "message": ex.message, "line": ex.line, "text": str(ex)}})
    return {"ran": ran}


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="jobs as lines of JSON on stdin")
    ap.add_argument("--idle", type=float, default=1.0, help="taken as the other workers take it; nothing is held between jobs")
    a = ap.parse_args()
    if not a.serve:
        ap.error("--serve")
    answers = sys.stdout
    sys.stdout = sys.stderr  # what a script prints is not an answer
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            j = json.loads(line)
            if j.get("op") != "run":
                raise ValueError(f"no op {j.get('op')!r}")  # not text: a fault in what was asked
            print("result " + json.dumps(run(j)), file=answers, flush=True)
        except Exception as e:  # noqa: BLE001  (said to the engine)
            print(f"failed {type(e).__name__}: {e}".replace("\n", " "), file=answers, flush=True)


if __name__ == "__main__":
    main()
