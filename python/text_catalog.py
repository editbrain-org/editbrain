"""The catalog of every text marked for translation (docs/text.md).

    python python/text_catalog.py            write text/editbrain.pot as the code has it
    python python/text_catalog.py --check    say whether it is as the code has it

Reads the code, runs none of it: every tr(), trn(), trc() and tr_later() under python/ (the
checks left out), and every tx!(), txn!(), txc!() and tx_later!() in the engine's Rust under
crates/ (python/text_rust.py reads it), gives an entry, with the files it is in. A comment
on the line above a text that starts "# translators:" ("// translators:" in Rust) goes
with it, for whoever translates.

text/editbrain.pot is the template a language's catalog is started from and brought up
to date against, by hand or by any gettext tool (msgmerge, Poedit, a translation site).
"""

import argparse
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import text as T  # noqa: E402
import text_rust as R  # noqa: E402

TEMPLATE = os.path.join(T.FOLDER, "editbrain.pot")
CALLS = {"tr": 0, "trn": 0, "trc": 1, "tr_later": 0}  # the text's place among what the call is given
DECLARE = ("action", "panel_action")  # where a command is declared: its title, and its help in the doc below
NOTE = "# translators:"
HEAD = '''# The texts of editbrain, to translate (docs/text.md).
# Made by python/text_catalog.py from the code: not edited by hand.
msgid ""
msgstr ""
"Project-Id-Version: editbrain\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"
'''


def sources():
    """Every file of the programs, as text is looked for in it: python/'s, without its
    checks (python/'s own *_check.py), the recipes (examples a script writer reads, which
    docs/api-start.md shows line for line) and what a release leaves out."""
    out = []
    for dp, dirs, fs in os.walk(HERE):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "tutorials", "examples", "recipes") and not d.startswith("."))
        for f in sorted(fs):
            if f.endswith(".py") and not (dp == HERE and (f.endswith("_check.py") or f.startswith("text_"))):
                out.append(os.path.join(dp, f))
    return out


def data():
    """The texts kept in data the programs ship, which the engine gives in the language
    where it lists them: [(file, text, note)]. The built-in voices' names and groups."""
    import json
    out = []
    rel = "python/voices/voices.json"
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            voices = json.load(f).get("voices") or []
    except (OSError, ValueError):
        voices = []
    for v in voices:
        out += [(rel, v[k], note) for k, note in (("label", "A built-in voice's name"), ("group", "A group of built-in voices")) if v.get(k)]
    return out


def name_of(call):
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def calls(path):
    """The marked texts of a file: [{"call", "node", "context", "id", "plural", "note"}];
    "id" None where the text is not written out there (tr(p.section): marked elsewhere)."""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    lines = src.split("\n")
    out = []
    for node in ast.walk(ast.parse(src, path)):
        if not isinstance(node, ast.Call) or name_of(node) not in CALLS:
            continue
        name, at = name_of(node), CALLS[name_of(node)]
        if len(node.args) <= at:
            continue
        before = lines[node.lineno - 2].strip() if node.lineno >= 2 else ""
        out.append({"call": name, "node": node, "id": literal(node.args[at]),
                    "context": (literal(node.args[0]) or "") if name == "trc" else "",
                    "plural": (literal(node.args[1]) or "") if name == "trn" and len(node.args) > 1 else "",
                    "note": before[len(NOTE):].strip() if before.lower().startswith(NOTE) else ""})
    return out


def command(node):
    """How a note names the command a text is of: by its name, or as one of several
    where the name is made in a loop (f"multicam.layout_{n}": "multicam.layout_…")."""
    if literal(node) is not None:
        return f"the command {literal(node)}"
    if isinstance(node, ast.JoinedStr):
        return "the commands " + "".join(v.value if isinstance(v, ast.Constant) else "…" for v in node.values)
    return "a command"


def declared(path):
    """The texts a file gives where it declares a command: [(text, note)], its title
    (@action("bin.new", "New bin"), or action(...)(fn) with the title written out) and
    its help (the doc of the function under the decorator)."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and name_of(node) in DECLARE and len(node.args) > 1 and literal(node.args[1]):
            out.append((literal(node.args[1]), "The title of " + command(node.args[0])))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if isinstance(d, ast.Call) and name_of(d) in DECLARE and d.args and ast.get_docstring(node):
                    out.append((ast.get_docstring(node), "The help of " + command(d.args[0])))
    return out


def entries():
    """Every text, once: {(context, id): {"plural", "files", "notes", "values"}}."""
    out = {}

    def add(rel, context, text, plural="", note="", values=True):
        e = out.setdefault((context, text), {"plural": "", "files": [], "notes": [], "values": False})
        e["plural"] = e["plural"] or plural
        e["values"] = e["values"] or values
        if rel not in e["files"]:
            e["files"].append(rel)
        if note and note not in e["notes"]:
            e["notes"].append(note)

    for path in sources():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for c in calls(path):
            if c["id"]:
                add(rel, c["context"], c["id"], c["plural"], c["note"])
        for text, note in declared(path):
            add(rel, "", text, note=note, values=False)  # shown as written: a { in it is itself
    for path in R.sources():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for c in R.read(path)[0]:
            add(rel, c["context"], c["id"], c["plural"], c["note"], values=c["call"] != "tx_later")
    for rel, text, note in data():
        add(rel, "", text, note=note, values=False)
    return out


def template():
    """The template's text."""
    out = [HEAD]
    for (context, text), e in sorted(entries().items(), key=lambda kv: (kv[1]["files"][0], kv[0][1].lower(), kv[0][0])):
        out += [f"#. {n}" for n in e["notes"]]
        out += [f"#: {f}" for f in e["files"]]
        if e["values"] and T.fields(text):
            out.append("#, python-brace-format")
        if context:
            out.append(f"msgctxt {T.quote(context)}")
        out.append(f"msgid {T.quote(text)}")
        if e["plural"]:
            out += [f"msgid_plural {T.quote(e['plural'])}", 'msgstr[0] ""', 'msgstr[1] ""']
        else:
            out.append('msgstr ""')
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="The catalog of every text marked for translation.")
    ap.add_argument("--check", action="store_true", help="write nothing: say whether the template is as the code has it")
    a = ap.parse_args()
    now = template()
    try:
        with open(TEMPLATE, encoding="utf-8") as f:
            was = f.read()
    except OSError:
        was = None
    if a.check:
        if was != now:
            sys.exit("text: text/editbrain.pot is not as the code has it; run python/text_catalog.py")
        print("text: text/editbrain.pot is as the code has it")
        return
    os.makedirs(T.FOLDER, exist_ok=True)
    with open(TEMPLATE, "w", encoding="utf-8", newline="\n") as f:
        f.write(now)
    print(f"text: {len(entries())} texts in text/editbrain.pot" + ("" if was != now else " (unchanged)"))


if __name__ == "__main__":
    main()
