"""The AI primer says only what is so (docs/ai-primer.md).

    .venv/bin/python python/assistant_primer_check.py

The primer is what an AI working in editbrain (the Assistant panel, the MCP connector's
harness tool) is told about how editbrain is put together. Written by hand, it could
drift from the code; this check keeps it true:
- every engine message it names in backticks (`SetProperty`) is one the API reference has;
- every dotted name (`bin.show`, `editbrain.name`, `shell.keymap`) is an action of the
  shell's, or a property or preference the code uses;
- every tool of the connector is named in it (debug mode's logs aside), so a new tool
  comes with how to use it; and every tool it names is one the connector has.
No engine or window is needed.
"""

import asyncio
import glob
import importlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
DEBUG_ONLY = {"log", "playback_stats"}


def main():
    from PySide6 import QtWidgets
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    import editbrain_shell.shell  # noqa: F401  (the shell's actions)
    from editbrain_shell import actions as A
    for f in sorted(os.listdir(os.path.join(HERE, "editbrain_shell", "kinds"))):
        if f.endswith(".py"):
            importlib.import_module("editbrain_shell.kinds." + f[:-3])
    from editbrain_ai.__main__ import build
    from editbrain_ai.tools import Tools
    from editbrain_ai import assistant as AI

    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    primer = open(os.path.join(ROOT, "docs", "ai-primer.md"), encoding="utf-8").read()
    named = set(re.findall(r"`([^`\s]+)`", primer))

    reference = open(os.path.join(ROOT, "docs", "api-reference.md"), encoding="utf-8").read()
    messages = set(re.findall(r"^### `([A-Za-z]+)`", reference, re.M))
    camel = {n for n in named if re.fullmatch(r"[A-Z][a-zA-Z]+", n)}
    expect(camel and camel <= messages, f"the {len(camel)} engine messages it names are in the API reference (not: {sorted(camel - messages)})")

    # Strings the code uses: properties and preferences are named in it as literals.
    literals = set()
    for path in glob.glob(os.path.join(ROOT, "python", "**", "*.py"), recursive=True) + glob.glob(os.path.join(ROOT, "crates", "**", "*.rs"), recursive=True):
        if "/target/" in path:
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            literals.update(re.findall(r"\"([a-z_]+\.[a-z_.]+)\"", f.read()))
    dotted = {n for n in named if re.fullmatch(r"[a-z_]+\.[a-z_][a-z_.]*", n)}
    unknown = sorted(n for n in dotted if n not in A.ACTIONS and n not in literals)
    expect(dotted and not unknown, f"the {len(dotted)} actions, properties and preferences it names exist (not: {unknown})")

    tools = {t.name for t in asyncio.run(build(Tools(engine=object(), mode="debug")).list_tools())} | {AI.OFFER_CHOICE["name"]}
    missing = sorted(t for t in tools - DEBUG_ONLY if t not in named)
    expect(not missing, f"every one of the connector's {len(tools)} tools is named in it (not: {missing})")
    snake = {n for n in named if re.fullmatch(r"[a-z]+(_[a-z]+)+", n)}
    toolish = {n for n in snake if n.endswith(("_answer", "_interface", "_keys", "_choice", "_panel", "_look", "_comfyui", "_command", "_query", "_action", "_reference"))}
    expect(toolish <= tools, f"each tool it names is one the connector has (not: {sorted(toolish - tools)})")

    print(f"Assistant primer check: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
