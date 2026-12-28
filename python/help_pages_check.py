"""The help's pages are whole: what to run after editing one (docs/text.md, Editing a
help page).

    python python/help_pages_check.py

Reads the pages and the code; starts nothing, and takes a second. Each fault is said with
its file and line, and what was probably meant.

- A page starts with its title, a line "# Title", and has no other line starting "# "
  (the app takes every such line for the title and shows none of them).
- A page's file is named in small letters, digits, "-", "_" and "." (its name is its
  id: tasks/cutting.md is help:task/cutting).
- Every link to a help page (help:start, help:task/<name>, help:panel/<kind>,
  help:action/<command>, help:keys) goes to one there is, in the pages and in the
  interface's own text; a link to a page's file is said (inside the app only help: links
  open a page).
- A page in panels/ is a panel kind's; every tutorial listed teaches a page there is, and
  a tutorial: link names a tutorial listed.
- Bold is closed on the line it opens on, a link's brackets are closed, and a table's
  rows have as many cells as its heading.
"""

import ast
import difflib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SHELL = os.path.join(HERE, "editbrain_shell")
HELP = os.path.join(ROOT, "docs", "help")
KEYS = os.path.join(ROOT, "docs", "keys-and-mouse.md")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]*\.md")
LINK = re.compile(r"\]\(([^)\s]*)\)?")
HELP_LINK = re.compile(r"\(help:([^)\s\"']*)\)")


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def declared():
    """The panel kinds and commands the interface declares, read from its code:
    (kinds, commands)."""
    kinds, commands = set(), set()
    for dp, dirs, fs in os.walk(SHELL):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in fs:
            if not f.endswith(".py"):
                continue
            with open(os.path.join(dp, f), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            named = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
                     for t in n.targets if isinstance(t, ast.Name)}  # KIND = "paper.cut"
            for node in ast.walk(tree):
                for d in getattr(node, "decorator_list", []):
                    if not (isinstance(d, ast.Call) and d.args):
                        continue
                    first = d.args[0].value if isinstance(d.args[0], ast.Constant) else named.get(d.args[0].id) if isinstance(d.args[0], ast.Name) else None
                    if not isinstance(first, str):
                        continue
                    name = d.func.id if isinstance(d.func, ast.Name) else d.func.attr if isinstance(d.func, ast.Attribute) else ""
                    if name == "panel":
                        kinds.add(first)
                    elif name in ("action", "panel_action"):
                        commands.add(first)
    # A command made as the interface starts (one for each layout, each tool) has no
    # declaration to read: the engine line's table lists every command, and is held to them.
    with open(os.path.join(HERE, "engine_line.py"), encoding="utf-8") as fh:
        for node in ast.parse(fh.read()).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "ACTIONS" for t in node.targets) and isinstance(node.value, ast.Dict):
                commands |= {k.value for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return kinds, commands


def pages():
    """The pages there are, by id: their files."""
    out = {"start": os.path.join(HELP, "start.md"), "keys": KEYS}
    for sub, prefix in (("tasks", "task/"), ("panels", "panel/")):
        d = os.path.join(HELP, sub)
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if f.endswith(".md"):
                out[prefix + f[:-3]] = os.path.join(d, f)
    return out


def meant(name, among):
    close = difflib.get_close_matches(name, sorted(among), 1, 0.6)
    return f"; did you mean {close[0]}?" if close else ""


def check_link(target, ids, where, bad):
    """One help: link's target."""
    if target in ids:
        return
    kind = target.split("/", 1)[0]
    what = {"task": "task page", "panel": "panel", "action": "command"}.get(kind)
    if what is None or "/" not in target:
        bad.append(f"{where}: links to help:{target}, which is no kind of page (help:start, help:keys, help:task/…, help:panel/…, help:action/…){meant(target, ids)}")
    else:
        bad.append(f"{where}: links to help:{target}, and there is no such {what}{meant(target, {i for i in ids if i.startswith(kind + '/')})}")


def check_page(path, ids, tutorials, bad):
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    r = rel(path)
    if not NAME.fullmatch(os.path.basename(path)):
        bad.append(f"{r}: a page's file is named in small letters, digits, - _ and . only (its name is its id)")
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None or not lines[first].startswith("# ") or not lines[first][2:].strip():
        bad.append(f"{r}:{(first or 0) + 1}: a page starts with its title, a line like \"# Cutting\"")
    fenced, table = False, None
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        where = f"{r}:{n}"
        if line.startswith("# ") and first is not None and n - 1 != first:
            bad.append(f"{where}: a second line starting \"# \": the app takes it for a title and does not show it (a section is \"## \")")
        prose = re.sub(r"`[^`]*`", "", line)  # what is in `code` is as typed
        if prose.count("**") % 2 and line.count("**") % 2:  # (a lone ` in a line pairs with the wrong one)
            bad.append(f"{where}: bold opened with ** and not closed on the line (or closed and not opened)")
        for m in LINK.finditer(prose):
            target = m.group(1)
            if not m.group(0).endswith(")"):
                bad.append(f"{where}: a link's ( is not closed: {m.group(0)[:50]}")
            elif target.startswith("help:"):
                check_link(target[5:], ids, where, bad)
            elif target.startswith("tutorial:"):
                if target[9:] not in tutorials:
                    bad.append(f"{where}: links to the tutorial {target[9:]!r}, which docs/help/tutorials.json does not list{meant(target[9:], tutorials)}")
            elif not re.match(r"[a-z][a-z0-9+.-]*:", target) and not target.startswith("#"):
                to = os.path.normpath(os.path.join(os.path.dirname(path), target.split("#")[0]))
                page = next((i for i, p in ids.items() if isinstance(p, str) and os.path.normpath(p) == to), None)
                bad.append(f"{where}: links to the file {target}; inside the app only help: links open a page" + (f" (help:{page})" if page else ""))
        cells = len(re.sub(r"\\\|", "", line).strip().strip("|").split("|")) if line.strip().startswith("|") else None
        if cells is None:
            table = None
        elif table is None:
            table = cells
        elif cells != table:
            bad.append(f"{where}: this row of the table has {cells} cells and its heading has {table}")


def main():
    bad = []
    kinds, commands = declared()
    files = pages()
    ids = dict(files)
    ids.update({f"panel/{k}": None for k in kinds})  # a kind without a page of its own shows its own words
    ids.update({f"action/{c}": None for c in commands})
    tutorials = {}
    path = os.path.join(HELP, "tutorials.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                tutorials = json.load(f).get("videos") or {}
        except ValueError as e:
            bad.append(f"{rel(path)}: can't be read: {e}")
        for name, v in tutorials.items():
            if v.get("help") and v["help"] not in ids:
                bad.append(f"{rel(path)}: the tutorial {name!r} teaches the page {v['help']!r}, and there is none{meant(v['help'], ids)}")
    if not os.path.exists(files["start"]):
        bad.append("docs/help/start.md, Getting started, is not there")
    for pid, p in files.items():
        if os.path.exists(p):
            check_page(p, ids, tutorials, bad)
        if pid.startswith("panel/") and pid[6:] not in kinds:
            bad.append(f"{rel(p)}: a page for the panel kind {pid[6:]!r}, and the interface has none{meant(pid[6:], kinds)}")
    for sub in sorted(os.listdir(HELP)) if os.path.isdir(HELP) else []:
        if sub.endswith(".md") and sub != "start.md":
            bad.append(f"docs/help/{sub}: not a page the app shows (a task goes in tasks/, a panel's in panels/)")
    for dp, dirs, fs in os.walk(SHELL):  # the links in the interface's own text
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in sorted(fs):
            if f.endswith(".py"):
                with open(os.path.join(dp, f), encoding="utf-8") as fh:
                    for n, line in enumerate(fh, 1):
                        for target in HELP_LINK.findall(line):
                            if "{" not in target:  # one made as it runs is the app's own check's
                                check_link(target, ids, f"{rel(os.path.join(dp, f))}:{n}", bad)
    for line in bad:
        print(f"FAIL {line}")
    print(f"help pages: {len(files)} pages, {len(kinds)} panel kinds, {len(commands)} commands")
    if bad:
        sys.exit(1)
    print("PASS")


if __name__ == "__main__":
    main()
