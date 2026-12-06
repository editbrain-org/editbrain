"""The shell's look stays on the theme (docs/design-guide.md).

    .venv/bin/python python/style_check.py [--update]

- No style sheet names a color of its own: a setStyleSheet line with a hex color or a
  named one (black, white…) fails, unless it says why with "# data colour" (the screen
  round the picture is black).
- Hex colors and fixed sizes in numbers (setFixedWidth(40)) are counted file by file and
  may only fall: the counts are kept in python/style_baseline.json. Some are the
  content's own colors (a script page's paper and ink, each take's tint, a marker's
  color) and stay; a new one in chrome belongs in theme.py (a color or a size token)
  or controls.py. --update writes the counts as they are (after taking some out).
- theme.py, controls.py and the icon drawings (icons.py, icons_data.py) hold them by
  design and are not counted.
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "editbrain_shell")
BASELINE = os.path.join(HERE, "style_baseline.json")
EXEMPT = {"theme.py", "controls.py", "icons.py", "icons_data.py"}
HEX = re.compile(r"""["'][^"'\n]*#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3}(?:[0-9a-fA-F]{2})?)?\b""")
NAMED = re.compile(r"\b(?:black|white|red|green|blue|yellow|grey|gray)\b")
FIXED = re.compile(r"setFixed(?:Width|Height|Size)\(\s*\d")


def counts():
    out, bad = {}, []
    for dp, _, fs in os.walk(ROOT):
        for f in sorted(fs):
            if not f.endswith(".py") or f in EXEMPT:
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, HERE).replace(os.sep, "/")  # the baseline's keys, on Windows too
            hexes = fixed = 0
            for n, line in enumerate(open(p, encoding="utf-8"), 1):
                code = line.split("#", 1)[0] if line.lstrip().startswith("#") else line
                if line.lstrip().startswith("#"):
                    continue
                if "setStyleSheet" in code and (HEX.search(code) or NAMED.search(code.split("setStyleSheet", 1)[1])) and "# data colour" not in line:
                    bad.append(f"{rel}:{n}: a style sheet with a color of its own (theme.color(...) instead): {line.strip()[:120]}")
                hexes += len(HEX.findall(code))
                fixed += len(FIXED.findall(code))
            if hexes or fixed:
                out[rel] = {"hex": hexes, "fixed": fixed}
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args()
    now, bad = counts()
    if a.update:
        with open(BASELINE, "w", encoding="utf-8") as f:
            json.dump(now, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"style baseline written: {sum(v['hex'] for v in now.values())} hex colors, {sum(v['fixed'] for v in now.values())} fixed sizes")
    base = json.load(open(BASELINE, encoding="utf-8")) if os.path.exists(BASELINE) else {}
    fails = list(bad)
    for rel, v in sorted(now.items()):
        b = base.get(rel, {"hex": 0, "fixed": 0})
        for k, what in (("hex", "hex colors"), ("fixed", "fixed sizes in numbers")):
            if v[k] > b.get(k, 0):
                fails.append(f"{rel}: {v[k]} {what}, {b.get(k, 0)} allowed (a theme token, or controls.py; --update only to record a fall)")
    lower = [rel for rel, v in now.items() if any(v[k] < base.get(rel, {}).get(k, 0) for k in ("hex", "fixed"))]
    for f in fails:
        print(f"FAIL: {f}")
    if lower and not a.update:
        print(f"  (fewer than recorded in {len(lower)} file(s): --update to lock that in)")
    print(f"Style check: {'FAIL' if fails else 'PASS'} ({sum(v['hex'] for v in now.values())} hex colors, {sum(v['fixed'] for v in now.values())} fixed sizes left)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
