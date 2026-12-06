"""The line between the engine and the interface: what a person does is done by an engine
command, and the shell only shows, asks and sends it.

    .venv/bin/python python/engine_line_check.py
    .venv/bin/python python/engine_line_check.py --explain timeline.lift

It reads the source and the table in `python/engine_line.py`; no engine runs and no window
opens.

- Every action the shell registers (each module of `editbrain_shell` imported, each panel
  kind loaded) is in the table once, as the engine's (the commands and queries it asks,
  each one in the protos), the interface's own (layout, selection, view, theme, keymap, a
  dialog that only asks, installation). One not in the table fails; so does an entry for
  an action that is gone, and an entry naming a command the protos do not have.
- The table is held to the code: an action said to be the interface's own whose function
  sends a command that changes something fails, and so does an engine action whose
  function sends one its entry does not name.
- No function of the shell or the client package sends more than one changing command
  for one thing a person does, unless it is listed with why (MORE_THAN_ONE).
- The client package holds no logic: its modules are the client, the generated protos
  and those listed with why (CLIENT_MODULES); a client method sends one command or asks
  one query, unless listed (CLIENT_METHODS).
- Nothing is still to move: an action, a function or a module of the client package
  marked so is printed and fails. The mark is for saying what a failure is while it is
  being put right, never for leaving it.

--explain NAME says what the code of one action (or `file.py:function`) sends.
"""

import argparse
import ast
import glob
import importlib
import os
import pkgutil
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import engine_line as T  # noqa: E402

CLIENT = "editbrain_api/editbrain/client.py"
# What an engine is called in the shell's code: ctx.engine, self.engine, e, eng, self.e,
# self.engine() and the like.
ENGINE = re.compile(r"(^|\.)_?(e|eng|engine)(\(\))?$")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def oneof(text, message):
    """{field: its message's name} for the kinds of `message`."""
    body = re.search(rf"^message {message} \{{\n(.*?)^\}}", text, re.S | re.M).group(1)
    return {m.group(2): m.group(1) for m in re.finditer(r"^\s+([A-Z]\w+) (\w+) = \d+;", body, re.M)}


class Client:
    """What each method of the client sends: its commands and its queries, by their
    messages' names."""

    def __init__(self, commands, queries):
        tree = ast.parse(read("python/" + CLIENT))
        engine = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Engine")
        own, calls = {}, {}
        for f in engine.body:
            if not isinstance(f, ast.FunctionDef):
                continue
            c, q, s = [], [], set()
            for n in ast.walk(f):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "self":
                    if n.func.attr == "command":
                        c += [commands[k.arg] for k in n.keywords if k.arg in commands]
                    elif n.func.attr == "query":
                        q += [queries[k.arg] for k in n.keywords if k.arg in queries]
                    else:
                        s.add(n.func.attr)
            own[f.name], calls[f.name] = (c, q), s
        self.own = own
        self.sends = {}
        for name in own:
            seen, c, q = set(), set(), set()
            todo = [name]
            while todo:
                m = todo.pop()
                if m in seen or m not in own:
                    continue
                seen.add(m)
                c |= set(own[m][0])
                q |= set(own[m][1])
                todo += calls[m]
            self.sends[name] = (c, q)


class Function:
    def __init__(self, module, rel, cls, node):
        self.module, self.rel, self.cls, self.node = module, rel, cls, node
        self.name = getattr(node, "name", "lambda")

    def where(self):
        return f"{self.rel}:{self.cls + '.' if self.cls else ''}{self.name}"


class Source:
    """The shell's and the client package's functions, and what each sends."""

    def __init__(self, client, commands, queries):
        self.client, self.commands, self.queries = client, commands, queries
        self.changing = set(commands.values()) - set(T.SHOWING)
        self.functions = {}  # (module, class or "", name) -> Function
        self.by_line = {}  # (file, line) -> Function
        self.imports = {}  # module -> {alias: module or (module, name)}
        self.modules = {}
        files = glob.glob(os.path.join(HERE, "editbrain_shell", "**", "*.py"), recursive=True)
        files += glob.glob(os.path.join(HERE, "editbrain_api", "editbrain", "*.py"))
        for path in sorted(files):
            rel = os.path.relpath(path, HERE).replace(os.sep, "/")  # as engine_line and CLIENT name files, on Windows too
            module = rel[:-3].replace("/", ".").removesuffix(".__init__")
            if module.startswith("editbrain_api."):
                module = module[len("editbrain_api."):]
            tree = ast.parse(read("python/" + rel))
            self.modules[module] = rel
            self.imports[module] = self.imported(module, rel, tree)
            self.collect(module, rel, "", tree)
        self._reach, self._most = {}, {}

    def imported(self, module, rel, tree):
        package = module if rel.endswith("__init__.py") else module.rpartition(".")[0]
        out = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    out[a.asname or a.name.partition(".")[0]] = a.name if a.asname else a.name.partition(".")[0]
            elif isinstance(n, ast.ImportFrom):
                base = package
                for _ in range(max(n.level - 1, 0)):
                    base = base.rpartition(".")[0]
                source = ".".join(x for x in ((base if n.level else ""), n.module or "") if x)
                for a in n.names:
                    out[a.asname or a.name] = (source, a.name)
        return out

    def collect(self, module, rel, cls, node):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                f = Function(module, rel, cls, n)
                if not isinstance(n, ast.Lambda):
                    self.functions.setdefault((module, cls, n.name), f)
                self.by_line.setdefault((rel, n.lineno), f)
                for d in getattr(n, "decorator_list", []):
                    self.by_line.setdefault((rel, d.lineno), f)
                self.collect(module, rel, cls, n)
            elif isinstance(n, ast.ClassDef):
                self.collect(module, rel, n.name, n)
            else:
                self.collect(module, rel, cls, n)

    def target(self, alias, module):
        """The module an imported name stands for, if it is one of ours."""
        t = self.imports[module].get(alias)
        if isinstance(t, tuple):
            t = f"{t[0]}.{t[1]}" if t[0] else t[1]
        return t if t in self.modules else None

    def sent(self, call):
        """(commands, queries) an engine call sends, or None if it is not one."""
        f = call.func
        if not isinstance(f, ast.Attribute) or not ENGINE.search(ast.unparse(f.value)):
            return None
        if f.attr == "command":
            return {self.commands[k.arg] for k in call.keywords if k.arg in self.commands}, set()
        if f.attr == "query":
            return set(), {self.queries[k.arg] for k in call.keywords if k.arg in self.queries}
        if f.attr in self.client.sends:
            return self.client.sends[f.attr]
        return None

    def callee(self, call, fn):
        """The function of ours a call runs, where its name says so: one of this module,
        one of an imported module, a method of the same class."""
        f = call.func
        if isinstance(f, ast.Name):
            t = self.imports[fn.module].get(f.id)
            if isinstance(t, tuple) and (t[0], "", t[1]) in self.functions:
                return self.functions[(t[0], "", t[1])]
            return self.functions.get((fn.module, "", f.id))
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id == "self" and fn.cls:
                return self.functions.get((fn.module, fn.cls, f.attr))
            m = self.target(f.value.id, fn.module)
            if m:
                return self.functions.get((m, "", f.attr))
        return None

    def own(self, fn):
        """(commands, queries) the function's own lines send, those of the functions
        written inside it among them."""
        c, q = set(), set()
        for n in ast.walk(fn.node):
            if isinstance(n, ast.Call):
                s = self.sent(n)
                if s:
                    c |= s[0]
                    q |= s[1]
        return c, q

    def reach(self, fn):
        """(commands, queries) the function sends, with the functions it calls."""
        key = id(fn.node)
        if key in self._reach:
            return self._reach[key]
        self._reach[key] = (set(), set())  # a function that calls itself
        c, q = self.own(fn)
        c, q = set(c), set(q)
        for n in ast.walk(fn.node):
            if isinstance(n, ast.Call):
                g = self.callee(n, fn)
                if g is not None and g.node is not fn.node:
                    gc, gq = self.reach(g)
                    c |= gc
                    q |= gq
        self._reach[key] = (c, q)
        return c, q

    # What one run of a function sends that changes something, at most: each call of the
    # client once however often it is made with the same things (a command sent again with
    # the answer it asked for is the same command), each function it calls that sends any as one thing, and
    # what is sent for each thing gone through marked as sent again. More than one is
    # a procedure.

    def most(self, fn):
        return len(self.parts(fn))

    def parts(self, fn):
        key = id(fn.node)
        if key not in self._most:
            self._most[key] = frozenset()
            body = fn.node.body if isinstance(fn.node.body, list) else [ast.Expr(fn.node.body)]
            through, ended = self.block(body, fn)
            self._most[key] = bigger(through or frozenset(), ended)
        return self._most[key]

    def expression(self, node, fn):
        """Changing sends in an expression: not those of a function written inside it,
        which runs later."""
        if node is None or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return frozenset()
        if isinstance(node, ast.IfExp):
            return self.expression(node.test, fn) | bigger(self.expression(node.body, fn), self.expression(node.orelse, fn))
        out = frozenset()
        if isinstance(node, ast.Call):
            s = self.sent(node)
            if s and s[0] & self.changing:
                # (the same call sent again with one more answer is the same command)
                out |= {f"{node.func.attr}({', '.join(ast.unparse(a) for a in node.args)})"}
            elif s is None:
                g = self.callee(node, fn)
                if g is not None and g.node is not fn.node and self.parts(g):
                    out |= {g.where()}
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            # What it goes through is asked for once; the rest runs for each thing.
            once = self.expression(node.generators[0].iter, fn)
            each = frozenset()
            for c in ast.iter_child_nodes(node):
                for g in ast.iter_child_nodes(c) if isinstance(c, ast.comprehension) else [c]:
                    if g is not node.generators[0].iter:
                        each |= self.expression(g, fn)
            return once | each | ({AGAIN} if each else frozenset())
        for c in ast.iter_child_nodes(node):
            out |= self.expression(c, fn)
        return out

    def block(self, body, fn):
        """(what a run that goes on past the block sends, what one that ends in it sends):
        the first None when no run goes past."""
        through, ended = frozenset(), frozenset()
        for s in body:
            if through is None:
                break
            t, e = self.statement(s, fn)
            if e is not None:
                ended = bigger(ended, through | e)
            through = None if t is None else through | t
        return through, ended

    def statement(self, s, fn):
        """(through, ended) for one statement; through None when no run goes past it, ended
        None when none ends in it."""
        none = frozenset()
        ex = lambda *nodes: frozenset().union(*[self.expression(n, fn) for n in nodes])
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return none, None
        if isinstance(s, (ast.Return, ast.Raise)):
            return None, ex(*ast.iter_child_nodes(s))
        if isinstance(s, (ast.Continue, ast.Break)):
            return none, None
        if isinstance(s, ast.If):
            n = ex(s.test)
            a, b = self.block(s.body, fn), self.block(s.orelse, fn)
            through = [x[0] for x in (a, b) if x[0] is not None]
            return (n | bigger(*through) if through else None), n | bigger(a[1], b[1])
        if isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
            n = ex(s.test if isinstance(s, ast.While) else s.iter)
            t, e = self.block(s.body, fn)
            inside = bigger(t or none, e)
            if inside:
                inside |= {AGAIN}
            o = self.block(s.orelse, fn)
            return n | inside | (o[0] or none), n | inside | o[1]
        if isinstance(s, (ast.With, ast.AsyncWith)):
            n = ex(*[i.context_expr for i in s.items])
            t, e = self.block(s.body, fn)
            return (None if t is None else n | t), n | e
        if isinstance(s, ast.Try):
            t, e = self.block(s.body, fn)
            parts = [self.block(h.body, fn) for h in s.handlers]
            o, f = self.block(s.orelse, fn), self.block(s.finalbody, fn)
            # A handler runs after a body that failed: what the body sent before is
            # not counted with it (a refusal changes nothing).
            through = [x for x in [None if t is None or o[0] is None else t | o[0]] + [p[0] for p in parts] if x is not None]
            ended = bigger(e, (t or none) | o[1], *[p[1] for p in parts])
            last = bigger(f[0] or none, f[1])
            return (bigger(*through) | last if through else None), ended | last
        if isinstance(s, ast.Match):
            n = ex(s.subject)
            parts = [self.block(c.body, fn) for c in s.cases]
            through = [p[0] for p in parts if p[0] is not None]
            return n | bigger(none, *through), n | bigger(none, *[p[1] for p in parts])
        return ex(s), None


AGAIN = "(for each)"


def bigger(*sets):
    return max(sets, key=len)


def registered():
    """Every action the shell registers: {name: (file, line of its function)}. Each module
    of the shell is imported and each panel kind loaded, with no engine and no window."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import editbrain_shell
    from editbrain import registry
    from editbrain_shell import actions as A

    for m in pkgutil.walk_packages(editbrain_shell.__path__, "editbrain_shell."):
        if ".kinds." not in m.name and not m.name.endswith("__main__"):
            importlib.import_module(m.name)
    for path in sorted(glob.glob(os.path.join(HERE, "editbrain_shell", "kinds", "*.py"))):
        registry.load(path)

    def place(fn):
        while hasattr(fn, "__wrapped__"):
            fn = fn.__wrapped__
        code = fn.__code__
        return os.path.relpath(code.co_filename, HERE).replace(os.sep, "/"), code.co_firstlineno  # as Source keys its by_line

    out = {name: place(a.fn) for name, a in A.ACTIONS.items()}
    doubled = []
    for kind in registry.panels.values():
        for pa in kind.actions:
            if pa.name in out:
                doubled.append(pa.name)
            out[pa.name] = place(getattr(kind.cls, pa.method))
    return out, doubled, dict(registry.failed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--explain")
    ap.add_argument("--dir")  # (the suite gives every check one; nothing is written)
    a = ap.parse_args()
    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    commands = oneof(read("proto/editbrain/v1/commands.proto"), "Command")
    queries = oneof(read("proto/editbrain/v1/control.proto"), "Query")
    known = set(commands.values()) | set(queries.values())
    src = Source(Client(commands, queries), commands, queries)
    actions, doubled, failed = registered()

    def function_of(name):
        return src.by_line.get(actions[name])

    if a.explain:
        if a.explain in actions:
            fn = function_of(a.explain)
        else:
            fn = next((f for f in list(src.functions.values()) + list(src.by_line.values()) if f.where() == a.explain), None)
        if fn is None:
            sys.exit(f"no action or function {a.explain!r}")
        own, reach = src.own(fn), src.reach(fn)
        print(f"{a.explain}: {fn.where()}")
        print(f"  its own lines send: {', '.join(sorted(own[0])) or 'no command'}; ask: {', '.join(sorted(own[1])) or 'nothing'}")
        print(f"  with what it calls: {', '.join(sorted(reach[0])) or 'no command'}; ask: {', '.join(sorted(reach[1])) or 'nothing'}")
        print(f"  changing commands in one run, at most: {src.most(fn)}")
        print(f"  the table: {T.ACTIONS.get(a.explain, 'not in it')}")
        return

    print("== every action is in the table")
    expect(not failed and not doubled, f"every module of the shell and every panel kind loads, and no action is registered twice (failed: {failed}; twice: {doubled})")
    missing = sorted(set(actions) - set(T.ACTIONS))
    gone = sorted(set(T.ACTIONS) - set(actions))
    expect(not missing, f"each of the {len(actions)} actions the shell registers is in the table (not in it: {missing[:12]}{' …' if len(missing) > 12 else ''}, {len(missing)})")
    expect(not gone, f"each of the table's entries is an action there is ({gone[:12]}, {len(gone)})")
    kinds = {"engine": [], "interface": [], "still to move": []}
    wrong = []
    for name, entry in T.ACTIONS.items():
        if not (isinstance(entry, tuple) and len(entry) == 3 and entry[0] in kinds and entry[2].strip()):
            wrong.append(name)
            continue
        kinds[entry[0]].append(name)
        if entry[0] == "engine" and (not entry[1].split() or set(entry[1].split()) - known):
            wrong.append(f"{name}: {sorted(set(entry[1].split()) - known) or 'names no command'}")
        if entry[0] == "interface" and entry[1] not in T.OWN:
            wrong.append(f"{name}: {entry[1]!r} is not one of {sorted(T.OWN)}")
    expect(not wrong, f"each entry is the engine's with commands or queries the protos have, the interface's own with which kind, or still to move, and says why ({wrong[:8]}, {len(wrong)})")
    unplaced = sorted(n for n in actions if function_of(n) is None)
    expect(not unplaced, f"each action's function is found in the source ({unplaced[:8]})")

    print("== the table is held to the code")
    sends, unnamed = [], []
    for name in sorted(set(actions) & set(T.ACTIONS)):
        fn, entry = function_of(name), T.ACTIONS[name]
        if fn is None or name in wrong:
            continue
        changing = src.own(fn)[0] & src.changing
        reached = src.reach(fn)[0] & src.changing
        if entry[0] == "interface" and reached:
            sends.append(f"{name}: {sorted(reached)}")
        if entry[0] == "engine" and changing - set(entry[1].split()):
            unnamed.append(f"{name}: {sorted(changing - set(entry[1].split()))}")
    expect(not sends, f"no action said to be the interface's own sends a command that changes something ({sends[:8]}, {len(sends)})")
    expect(not unnamed, f"an engine action's entry names every changing command its function sends ({unnamed[:8]}, {len(unnamed)})")
    stale = sorted(set(T.SHOWING) - set(commands.values()))
    expect(not stale and all(T.SHOWING.values()), f"each command listed as showing only (SHOWING: {len(T.SHOWING)}) is in the protos, with why ({stale})")

    print("== one command for one thing done")
    several = {}
    for fn in list(src.by_line.values()):
        if fn.rel == CLIENT:
            continue
        if src.most(fn) > 1:
            several[fn.where()] = fn
    unlisted = sorted(set(several) - set(T.MORE_THAN_ONE) - set(T.STILL_TO_MOVE))
    expect(not unlisted, f"no function of the shell sends more than one changing command in one run, but the {len(T.MORE_THAN_ONE)} listed with why ({unlisted[:10]}{' …' if len(unlisted) > 10 else ''}, {len(unlisted)})")
    over = sorted(k for k in list(T.MORE_THAN_ONE) + list(T.STILL_TO_MOVE) if k not in several)
    expect(not over and all(T.MORE_THAN_ONE.values()) and all(T.STILL_TO_MOVE.values()), f"each function listed sends more than one, and says why ({over[:10]}, {len(over)})")

    print("== the client package holds no logic")
    modules = sorted(os.path.basename(p) for p in glob.glob(os.path.join(HERE, "editbrain_api", "editbrain", "*.py")) if not p.endswith("__init__.py"))
    extra = sorted(set(modules) - set(T.CLIENT_MODULES))
    lost = sorted(set(T.CLIENT_MODULES) - set(modules))
    bad = sorted(m for m, v in T.CLIENT_MODULES.items() if not (len(v) == 2 and v[0] in ("client", "helper", "still to move") and v[1].strip()))
    expect(not extra and not lost and not bad, f"each module of the client package is listed as the client, a helper or still to move, with what it is ({', '.join(modules)}; not listed: {extra}; gone: {lost}; {bad})")
    many = sorted(m for m, (c, q) in src.client.own.items() if len(set(c) & src.changing) > 1)
    unlisted = sorted(set(many) - set(T.CLIENT_METHODS))
    over = sorted(set(T.CLIENT_METHODS) - set(many))
    expect(not unlisted and not over and all(T.CLIENT_METHODS.values()), f"a client method sends one changing command, but the {len(T.CLIENT_METHODS)} listed with why (not listed: {unlisted[:10]}; listed but sending one: {over[:10]})")

    print("== nothing is still to move")
    left = []
    for name in sorted(kinds["still to move"]):
        print(f"  still to move: {name}: {T.ACTIONS[name][2]}")
        left.append(name)
    for where, what in sorted(T.STILL_TO_MOVE.items()):
        print(f"  still to move: {where}: {what}")
        left.append(where)
    for module, (kind, what) in sorted(T.CLIENT_MODULES.items()):
        if kind == "still to move":
            print(f"  still to move: the client package's {what}")
            left.append(module)
    expect(not left, f"nothing is still to move: no action, no function of the shell and no module of the client package ({left[:8]}, {len(left)})")
    print(f"  {len(kinds['engine'])} actions are the engine's, {len(kinds['interface'])} the interface's own")
    print(f"Engine line check: {'PASS' if not failures else 'FAIL'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
