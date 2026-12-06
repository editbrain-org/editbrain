"""A face not shown yet is left out of the program whole, and one switch brings it back.

    .venv/bin/python python/hidden_faces_check.py

The checks' runners load every face (EDITBRAIN_SHOW_FACES), so each is held to its own
check. This one looks at the shell as people start it, in a process without that
setting: each face of shells.HIDDEN is no face, has no panel kind and no command, the
help's keys page has no section for it, and a layout kept for it is refused with why;
the faces shown are there. With the setting naming it, the face is back with its
panels and commands.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]

LOOK = r"""
import json, sys
from PySide6 import QtWidgets
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from editbrain import registry
from editbrain_shell import actions as A, help as H, layout as L, shells as S
import editbrain_shell.shell  # every panel kind and command registered, as at a start
layout = dict(L.default(), face="paper")
keys = H.pages(None)["keys"].text()
print(json.dumps({"hidden": list(S.HIDDEN), "faces": list(S.FACES),
                  "kinds": sorted(k for k in registry.panels if k.split(".")[0] in S.HIDDEN),
                  "actions": sorted(a for a in set(A.ACTIONS) | {x.name for k in registry.panels.values() for x in k.actions} if a.split(".")[0] in S.HIDDEN),
                  "refused": L.check(layout), "plain": L.check(L.default()),
                  "keys": [h for h in S.HIDDEN if f"## The {h.capitalize()} shell" in keys],
                  "pages": sorted(p for p in H.pages(None) if any(h in p for h in S.HIDDEN))}))
"""


def look(show):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=os.pathsep.join([HERE, os.path.join(HERE, "editbrain_api")]))
    env.pop("EDITBRAIN_SHOW_FACES", None)
    if show:
        env["EDITBRAIN_SHOW_FACES"] = show
    got = subprocess.run([sys.executable, "-c", LOOK], env=env, cwd=HERE, capture_output=True, text=True, timeout=120)
    if got.returncode:
        raise RuntimeError(got.stderr[-2000:])
    return json.loads(got.stdout.strip().splitlines()[-1])


def main():
    failures = []

    def expect(ok, what):
        print(("  ok: " if ok else "  FAIL: ") + what)
        if not ok:
            failures.append(what)

    print("== as people start it")
    off = look("")
    hidden = off["hidden"]
    expect(hidden == ["paper"], f"the faces not shown yet ({hidden})")
    expect(not set(hidden) & set(off["faces"]) and {"classic", "modern", "flow"} <= set(off["faces"]), f"no such face; the others are there ({off['faces']})")
    expect(not off["kinds"] and not off["actions"], f"none of its panel kinds or commands ({len(off['kinds'])} kinds, {len(off['actions'])} commands)")
    expect(not off["pages"] and not off["keys"], f"nothing of it in the help: no page, no section of the keys ({off['pages'][:3]}, {off['keys']})")
    expect("switched off" in off["refused"] and off["plain"] == "", f"a layout kept for it is refused, saying why ({off['refused']!r})")

    print("== with the setting naming it")
    on = look(" ".join(hidden))
    expect(set(hidden) <= set(on["faces"]) and on["kinds"] and on["actions"] and on["refused"] == "" and on["keys"] == hidden,
           f"the face is back, with its panels, commands, keys and layouts ({len(on['kinds'])} kinds, {len(on['actions'])} commands)")
    print(f"Hidden faces check: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
