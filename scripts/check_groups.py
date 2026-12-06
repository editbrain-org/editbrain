#!/usr/bin/env python3
"""The checks of scripts/all_checks.sh by group, for GROUP= (docs/testing.md):

    scripts/check_groups.py shell          the names of that group's checks, on one line
    scripts/check_groups.py faces 'bin*'   several groups, and names by pattern
    scripts/check_groups.py --list         every group and how many checks it has

A check's groups are read from what it is: the suite's `run` lines name each check and
its file, and the file says what it drives. A new check is in its groups by being
written; nothing is listed by hand.

    shell    drives the shell (opens its window, or reads its source)
    engine   drives the engine alone, through the API
    faces    the faces beside Classic, and switching between them
    modern, paper, flow   one face's
    lanes    runs beside others, its windows off screen (scripts/parallel_checks.txt)
    screen   needs the screen and the machine to itself (the rest)
    all      every check

Anything else is a pattern on the checks' names ('bin*', '*_shell', 'm8_*')."""

import fnmatch
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACES = {"modern": ("shells.modern", "shells/modern"), "paper": ("shells.paper", "shells/paper"), "flow": ("shells.flow", "shells/flow")}
GROUPS = ["shell", "engine", "faces", *FACES, "lanes", "screen", "all"]


def checks():
    """{name: its file's text} for each `run <name> python/<file>` of the suite, in order."""
    out = {}
    for line in open(os.path.join(ROOT, "scripts", "all_checks.sh")):
        m = re.match(r"\s*(?:\[.*\] && )?run (\S+) (python/\S+\.py)", line)
        if m and m.group(1) not in out:
            try:
                out[m.group(1)] = open(os.path.join(ROOT, m.group(2))).read()
            except OSError:
                out[m.group(1)] = ""
    return out


def groups_of(name, text, lanes):
    g = {"all", "lanes" if name in lanes else "screen", "shell" if "editbrain_shell" in text else "engine"}
    for face, marks in FACES.items():
        if any(m in text for m in marks) or name.split("_")[0] == face:
            g |= {face, "faces"}
    if "use_face" in text or name == "shells":
        g.add("faces")
    return g


def main(args):
    all_ = checks()
    try:
        lanes = {ln.strip() for ln in open(os.path.join(ROOT, "scripts", "parallel_checks.txt")) if ln.strip() and not ln.startswith("#")}
    except OSError:
        lanes = set()
    by = {n: groups_of(n, t, lanes) for n, t in all_.items()}
    if not args or args[0] in ("--list", "-l"):
        for g in GROUPS:
            names = [n for n in all_ if g in by[n]]
            print(f"{g:8} {len(names):4}  {' '.join(names[:6])}{' …' if len(names) > 6 else ''}")
        return 0
    want, unknown = [], []
    for a in args:
        got = [n for n in all_ if a in by[n]] if a in GROUPS else fnmatch.filter(list(all_), a)
        if not got:
            unknown.append(a)
        want += [n for n in got if n not in want]
    if unknown:
        print(f"no check is in or named {', '.join(unknown)} (groups: {' '.join(GROUPS)}; else a pattern on the names)", file=sys.stderr)
        return 2
    print(" ".join(want))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
