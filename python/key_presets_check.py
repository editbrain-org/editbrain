"""The starting keys there are to choose from (editbrain_shell/key_presets.py).

    .venv/bin/python python/key_presets_check.py [--write]

No engine or window is needed.
- Every key of every preset (Avid's, Premiere's, Resolve's) runs an action there is, and
  is written as keymaps write keys.
- Each preset keeps the keys nothing can be done without: play, the step keys, marks,
  the two edits, undo, save, the palette, Settings, Help.
- A kept keymap names its preset; one that names none is Avid's; one that names a
  preset there is not is refused.
- docs/keys-and-mouse.md lists what each of Premiere's and Resolve's has, as made from
  the presets themselves (--write puts the lists there).
"""

import importlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
DOC = os.path.join(ROOT, "docs", "keys-and-mouse.md")
NEEDED = ("editbrain.play_stop", "editbrain.step_back", "editbrain.step_forward", "editbrain.shuttle_forward", "editbrain.mark_in", "editbrain.mark_out",
          "editbrain.clear_marks", "editbrain.go_to_in", "editbrain.splice_in", "editbrain.overwrite", "editbrain.add_edit", "editbrain.previous_edit",
          "editbrain.next_edit", "editbrain.undo", "editbrain.redo", "project.save", "shell.palette", "shell.settings", "help.context", "trim.mode",
          "marker.add", "transition.quick", "editbrain.match_frame", "shell.quit")
SECTIONS = {"anywhere": "Anywhere", "timeline": "In the timeline", "bin": "In a bin", "bins": "In the Bins list"}


def name_of(b):
    return b if isinstance(b, str) else b.get("action")


def table(A, base):
    """A preset's keys that are not Avid's, as the document lists them: in words
    (Ctrl+K), as Linux and Windows show them, on macOS too (where a menu shows ⌘K)."""
    mac, A.MAC = A.MAC, False
    try:
        return _table(A, base)
    finally:
        A.MAC = mac


def _table(A, base):
    avid, mine = A.defaults("avid"), A.defaults(base)
    lines = []
    for section, title in SECTIONS.items():
        rows = [(k, b) for k, b in mine.get(section, {}).items() if avid.get(section, {}).get(k) != b]
        if not rows:
            continue
        by = {}
        for k, b in rows:
            by.setdefault(name_of(b), []).append(k)
        lines += ["", f"{title}:", "", "| Key | |", "| --- | --- |"]
        for name, keys in sorted(by.items(), key=lambda nk: A.ACTIONS[nk[0]].title.lower()):
            lines.append(f"| {', '.join(A.shown(k).replace('|', chr(92) + '|') for k in keys)} | {A.ACTIONS[name].title} |")
    gone = sorted({A.ACTIONS[name_of(b)].title for keys in avid.values() for b in keys.values()}
                  - {A.ACTIONS[name_of(b)].title for keys in mine.values() for b in keys.values()})
    lines += ["", "Without a key in this preset (each is in a menu and the palette, and can be given one): " + "; ".join(gone) + "."]
    return "\n".join(lines).strip()


def main():
    from PySide6 import QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    import editbrain_shell.shell  # noqa: F401
    from editbrain import registry
    from editbrain_shell import actions as A
    for f in sorted(os.listdir(os.path.join(HERE, "editbrain_shell", "kinds"))):
        if f.endswith(".py"):
            importlib.import_module("editbrain_shell.kinds." + f[:-3])
    # The kinds' own actions, as the shell lists them when it starts.
    for kind in registry.panels.values():
        for pa in getattr(kind, "actions", None) or []:
            A.ACTIONS.setdefault(pa.name, A.Action(pa.name, pa.title, None, pa.doc, pa.repeat))
    failed = 0

    def expect(ok, what):
        nonlocal failed
        print(("  ok: " if ok else "  FAIL: ") + what)
        failed += 0 if ok else 1

    print("== the presets")
    expect(list(A.PRESETS) == ["avid", "premiere", "resolve"] and A.BASE == "avid" and A.defaults() == A.defaults("avid"), "Avid's, Premiere's and Resolve's; Avid's in use unless another is chosen")
    for base in A.PRESETS:
        d = A.defaults(base)
        unknown = [(s, k, name_of(b)) for s, keys in d.items() for k, b in keys.items() if name_of(b) not in A.ACTIONS]
        odd = [(s, k) for s, keys in A.PRESETS[base].items() for k in keys if A.normal(k) != k]
        bound = {name_of(b) for b in d["anywhere"].values()}
        expect(not unknown and not odd, f"{base}: every key runs an action there is, and is written as a keymap writes it ({sum(len(v) for v in d.values())} keys; {unknown[:3]} {odd[:3]})")
        expect(not [n for n in NEEDED if n not in bound], f"{base}: the keys nothing can be done without are there ({[n for n in NEEDED if n not in bound]})")
        expect(not [k for keys in d.values() for k, b in keys.items() if b is None], f"{base}: a key a preset takes off is gone, not left empty")
    p, r = A.defaults("premiere"), A.defaults("resolve")
    expect(p["anywhere"][","] == "editbrain.splice_in" and p["anywhere"]["."] == "editbrain.overwrite" and "," not in p["timeline"] and p["anywhere"]["ctrl+k"] == "editbrain.add_edit"
           and p["anywhere"]["v"] == "timeline.tool_arrow" and p["timeline"]["arrowup"] == "editbrain.previous_edit" and p["timeline"]["\\"] == "timeline.zoom_fit",
           "Premiere's: , and . cut in (the timeline's own trim keys given way), Ctrl+K adds an edit, V is the arrow, ↑ the edit before")
    expect(r["anywhere"]["f9"] == "editbrain.splice_in" and r["anywhere"]["f10"] == "editbrain.overwrite" and r["anywhere"]["ctrl+b"] == "editbrain.add_edit" and r["anywhere"]["alt+x"] == "editbrain.clear_marks"
           and r["timeline"][","] == "timeline.trim_left_1" and r["anywhere"]["shift+arrowdown"] == "marker.next" and "shift+arrowdown" not in r["timeline"],
           "Resolve's: F9 and F10 cut in, Ctrl+B adds an edit, Alt+X clears the marks, , trims a frame, Shift+↓ is the next marker")

    print("== a kept keymap")
    expect(A.base_of({"changes": {}}) == "avid" and A.base_of({"base": "premiere", "changes": {}}) == "premiere" and A.kept({}, "avid") == {"changes": {}}
           and A.kept({"anywhere": {"g": None}}, "resolve") == {"base": "resolve", "changes": {"anywhere": {"g": None}}},
           "names its preset when it is not Avid's; one that names none is Avid's")
    expect(A.check({"base": "premiere", "changes": {}}) is None and "final cut" in (A.check({"base": "final cut", "changes": {}}) or ""), "a preset there is not is refused, saying which there are")
    A.use_base("premiere")
    took = A.applied({"anywhere": {",": None}})
    expect("," not in took["anywhere"] and took["anywhere"]["."] == "editbrain.overwrite" and A.defaults()["anywhere"][","] == "editbrain.splice_in", "its changes are over that preset's keys")
    A.use_base("avid")

    print("== the document")
    text = open(DOC, encoding="utf-8").read()
    want = {base: table(A, base) for base in ("premiere", "resolve")}
    if "--write" in sys.argv:
        for base, t in want.items():
            text = re.sub(rf"(<!-- keys:{base} -->\n).*?(<!-- /keys:{base} -->)", lambda m, t=t: m.group(1) + t + "\n" + m.group(2), text, flags=re.S)
        open(DOC, "w", encoding="utf-8").write(text)
    for base, t in want.items():
        m = re.search(rf"<!-- keys:{base} -->\n(.*?)\n<!-- /keys:{base} -->", text, flags=re.S)
        expect(m is not None and m.group(1) == t, f"docs/keys-and-mouse.md lists {A.PRESET_TITLES[base]} as the preset has them (else: --write)")
    print("Key presets check: " + ("PASS" if not failed else f"FAIL ({failed})"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
