"""Text people read goes through the catalog (docs/text.md).

    .venv/bin/python python/text_check.py [--update] [--list FILE]

Reads the code and the catalogs; starts nothing.

- The reading of text: a text with its values filled in by name; one or many by the
  count, as a catalog's own rule counts; a word told apart by its context; a text with
  no translation, an empty one or one marked as a guess shown as the code has it; the
  test language bracketing every text and leaving its values whole; a catalog that isn't
  there or can't be read leaving English and saying why.
- Every marked text is written out whole (no sentence built from parts inside tr()), and
  the values it names are the values it is given.
- text/editbrain.pot is as the code has it (python/text_catalog.py writes it).
- Every catalog in text/ reads, and each translation takes the values its text takes.
  text/en.po, which rewords the English, has no entry for a text the code no longer has.
- The engine's texts (Rust, read by python/text_rust.py) are in the same catalog, and
  its messages with no marker (bail!, ensure!, anyhow!, .context) are counted with the
  rest; one that no person can cause says so with "// not text".
- Text not yet marked is counted file by file and may only fall: the counts are kept in
  python/text_baseline.json. A file in DONE has none. What is counted is a guess from
  how a line reads (words with a space between, or a word with a capital, where a person
  could come to read it); a line that is not for reading says so with "# not text",
  and a table that is not says it once, on its first line.
  --update writes the counts as they are; --list FILE shows a file's lines.
"""

import argparse
import ast
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import text as T  # noqa: E402
import text_catalog as C  # noqa: E402
import text_rust as R  # noqa: E402

BASELINE = os.path.join(HERE, "text_baseline.json")
# Files whose text is all marked: none may come back. (A command's title and its help,
# given where it is declared, are marked with the commands and not counted here.)
DONE = {"python/editbrain_shell/help.py", "python/editbrain_shell/kinds/help.py", "python/editbrain_api/editbrain/text.py"}
# Files of sentences no person reads on the screen: the table the engine line is held to, and the tools a developer runs.
NOT_READ = {"engine_line.py", "aces_reference.py", "bare_client.py", "check_media.py", "checks_trash.py", "gen_stand_ins.py", "m5_view.py", "m6_view.py", "make_api_reference.py"}
WORDS = re.compile(r"[A-Za-z]{2,}[,.:;]? +[A-Za-z]{2,}")
WORD = re.compile(r"[A-Z][a-z]{2,}(?: ?[a-z]+)*[….:]?")
# Calls whose words are not read by a person: names, patterns, paths, what a log is told.
QUIET = {"print", "log", "debug", "getattr", "hasattr", "setattr", "isinstance", "open", "join", "split", "rsplit", "partition", "startswith", "endswith", "strip", "lstrip",
         "rstrip", "replace", "removeprefix", "removesuffix", "get", "pop", "setdefault", "encode", "decode", "compile", "match", "fullmatch", "search", "sub", "findall",
         "finditer", "setObjectName", "setProperty", "property", "setStyleSheet", "preferences", "set_preference", "getenv", "environ", "QColor", "QFont", "color",
         "size", "icon", "run", "Popen", "check_output", "add_argument", "ArgumentParser", "exit", "index", "count", "find", "strftime", "strptime", "namedtuple",
         "TypeVar", "field", "import_module", "warn", "tr_later", "tr", "trn", "trc", "fromisoformat", "send", "command", "query", "say_log"}
DECLARE = {"action", "panel", "panel_action", "menu_entry"}  # a command's title, where it is declared


def looks_read(s):
    s = s.strip()
    if len(s) < 3 or "/" in s and " " not in s or s.startswith(("editbrain.", "http", "--", "#", "<", "{\"")):
        return False
    return bool(WORDS.search(s) or WORD.fullmatch(s))


def text_of(node):
    """A literal's words (a value put in shows as {})."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}" for v in node.values)
    return None


def unmarked(path):
    """A file's text not yet marked: [(line, text)]."""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    lines = src.split("\n")
    tree = ast.parse(src, path)
    skip = set()  # nodes whose words are not for reading

    def quiet(node):
        for n in ast.walk(node):
            skip.add(id(n))

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and "# not text" in lines[node.lineno - 1]:
            quiet(node)  # a table of notes: said once, on its first line
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and text_of(first.value) is not None:
                quiet(first)  # its doc
            for d in getattr(node, "decorator_list", []):
                if isinstance(d, ast.Call) and C.name_of(d) in DECLARE:
                    quiet(d)
        elif isinstance(node, ast.Call) and C.name_of(node) in QUIET:
            quiet(node)
        elif isinstance(node, ast.Dict):
            for k in node.keys:
                if k is not None:
                    quiet(k)
        elif isinstance(node, ast.Subscript):
            quiet(node.slice)
        elif isinstance(node, ast.Compare):
            quiet(node)
        elif isinstance(node, (ast.Assert, ast.FormattedValue)):
            quiet(node)
        elif isinstance(node, ast.keyword) and node.arg in ("script", "words", "help_id", "name", "kind", "id", "key"):
            quiet(node.value)
    out = []
    for node in ast.walk(tree):
        if id(node) in skip or not isinstance(node, (ast.Constant, ast.JoinedStr)):
            continue
        s = text_of(node)
        if s is None or not looks_read(s):
            continue
        if any("# not text" in ln for ln in lines[node.lineno - 1:(node.end_lineno or node.lineno)]):
            continue
        for part in getattr(node, "values", []):  # a text's own pieces are not counted again
            skip.add(id(part))
        out.append((node.lineno, s))
    return sorted(out)


def counts():
    out = {}
    for path in C.sources():
        if os.path.relpath(path, HERE) in NOT_READ:
            continue
        n = len(unmarked(path))
        if n:
            out[os.path.relpath(path, ROOT).replace(os.sep, "/")] = n
    for path in R.sources():
        n = len(R.read(path)[1])
        if n:
            out[os.path.relpath(path, ROOT).replace(os.sep, "/")] = n
    return out


def reading(bad):
    """text.py reads as its page says."""
    def expect(ok, what):
        if not ok:
            bad.append(f"reading text: {what}")

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "xx.po"), "w", encoding="utf-8") as f:
            f.write('msgid ""\nmsgstr ""\n"Language: xx\\n"\n"X-Language-Name: Xish\\n"\n"Plural-Forms: nplurals=3; plural=(n==1 ? 0 : n<5 ? 1 : 2);\\n"\n\n'
                    'msgid "{n} of {total}"\nmsgstr "{total} holds {n}"\n\n'
                    'msgid "{n} key changed"\nmsgid_plural "{n} keys changed"\nmsgstr[0] "{n} one"\nmsgstr[1] "{n} few"\nmsgstr[2] "{n} many"\n\n'
                    'msgctxt "verb"\nmsgid "Open"\nmsgstr "Do-open"\n\nmsgid "Open"\nmsgstr "Is-open"\n\n'
                    'msgid "A long "\n"one\\n"\nmsgstr "Long "\n"\\"one\\"\\n"\n\n'
                    '#, fuzzy\nmsgid "Guessed"\nmsgstr "A guess"\n\nmsgid "Empty"\nmsgstr ""\n\n'
                    'msgid "Names {n}"\nmsgstr "Names {nobody}"\n')
        with open(os.path.join(d, "bad.po"), "w", encoding="utf-8") as f:
            f.write('msgid "a"\nmsgstr "b"\nnonsense here\n')
        try:
            expect(T.set_language("xx", d) is None and T.language() == "xx", "a catalog is read")
            expect(T.tr("{n} of {total}", n=2, total=9) == "9 holds 2", "values go in by name, where the translation puts them")
            expect([T.trn("{n} key changed", "{n} keys changed", n) for n in (1, 3, 8)] == ["1 one", "3 few", "8 many"], "one or many as the catalog's own rule counts")
            expect(T.trc("verb", "Open") == "Do-open" and T.tr("Open") == "Is-open", "a word is told apart by its context")
            expect(T.tr("A long one\n") == 'Long "one"\n', "a text over several lines, with quotes, reads whole")
            expect(T.tr("Guessed") == "Guessed" and T.tr("Empty") == "Empty" and T.tr("Never seen") == "Never seen", "a guess, an empty translation and a text not there show as the code has them")
            expect(T.tr("Names {n}", n=1) == "Names {nobody}", "a translation naming a value there isn't is shown, not an error")
            why = T.set_language("bad", d)
            expect(why and "bad.po:3" in why and T.language() == T.ENGLISH and T.tr("a") == "a", f"a catalog that can't be read leaves English and says where ({why})")
            why = T.set_language("nn", d)
            expect(why and "nn" in why and T.language() == T.ENGLISH, "a language with no catalog leaves English and says so")
            T.set_language(T.TEST)
            expect(T.tr("{n} of {total}", n=2, total=9) == "⟦2 of 9⟧" and T.trn("{n} key changed", "{n} keys changed", 2) == "⟦2 keys changed⟧" and T.tr_later("Tasks") == "Tasks",
                   "the test language brackets a text and fills its values")
            T.set_language(None, d)
            expect(T.tr("{text} and {context}", text="a", context="b") == "a and b" and T.trn("{n} {one}", "{n} {many}", 2, one="x", many="y") == "2 y", "a value may have any name")
            expect(T.tr("{n} of {total}", n=2, total=9) == "2 of 9" and T.trn("{n} key changed", "{n} keys changed", 1) == "1 key changed", "English is the text as the code has it")
        finally:
            T.set_language(None)
    expect(T.languages()[0] == (T.ENGLISH, "English"), "English is the first language listed")


def marked(bad):
    """Every marked text is written out whole and given the values it names."""
    n = 0
    for path in C.sources():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for c in C.calls(path):
            node, at = c["node"], C.CALLS[c["call"]]
            arg = node.args[at]
            if c["id"] is None:
                if not isinstance(arg, (ast.Name, ast.Attribute, ast.Subscript)):
                    bad.append(f"{rel}:{node.lineno}: {c['call']}() of a text built from parts: write the sentence whole, with its values by name ({{n}})")
                continue
            n += 1
            if c["call"] == "tr_later" or any(k.arg is None for k in node.keywords):
                continue
            given = {"{" + k.arg + "}" for k in node.keywords} | ({"{n}"} if c["call"] == "trn" else set())
            for text in filter(None, (c["id"], c["plural"])):
                named = {re.sub(r"[!:].*", "}", f) for f in T.fields(text)}
                if named - given:
                    bad.append(f"{rel}:{node.lineno}: the text names {sorted(named - given)} and is not given them: {text[:60]!r}")
                elif given - named - {"{n}"}:
                    bad.append(f"{rel}:{node.lineno}: the text is given {sorted(given - named)} and does not name them: {text[:60]!r}")
    # A text counted (trn) can't also be a text that is not: a catalog has one entry for it.
    counted, plain = {}, set()
    for path in C.sources():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for c in C.calls(path):
            if c["id"]:
                counted.setdefault(c["id"], rel) if c["call"] == "trn" else plain.add((c["context"], c["id"]))
        plain |= {("", text) for text, _note in C.declared(path)}
    for path in R.sources():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for c in R.read(path)[0]:
            n += 1
            counted.setdefault(c["id"], rel) if c["call"] == "txn" else plain.add((c["context"], c["id"]))
    for text, rel in sorted(counted.items()):
        if ("", text) in plain:
            bad.append(f"{rel}: {text[:60]!r} is counted with trn() here and is a text of its own elsewhere: word one of them differently")
    return n


def catalogs(bad):
    """Every catalog reads and fits its texts."""
    known = set(C.entries())
    names = []
    for f in sorted(os.listdir(T.FOLDER)) if os.path.isdir(T.FOLDER) else []:
        if not f.endswith(".po"):
            continue
        try:
            entries = T.read_po(os.path.join(T.FOLDER, f))
            T.plural_rule(entries)
        except ValueError as e:
            bad.append(str(e))
            continue
        gone = 0
        for e in entries:
            if not e["id"]:
                continue
            for text in (e["text"] if isinstance(e["text"], list) else [e["text"]]):
                if text and T.fields(text) != T.fields(e["id"]) and (not e["plural"] or T.fields(text) != T.fields(e["plural"])):
                    bad.append(f"text/{f}:{e['line']}: the translation takes {T.fields(text)} where its text takes {T.fields(e['id'])}: {e['id'][:60]!r}")
            if (e["context"], e["id"]) not in known:
                gone += 1
                if f == T.ENGLISH + ".po":
                    bad.append(f"text/{f}:{e['line']}: rewords a text the code no longer has: {e['id'][:60]!r}")
        names.append(f"{f} ({len(entries) - 1} texts" + (f", {gone} no longer in the code)" if gone else ")"))
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true", help="write the counts of unmarked text as they are")
    ap.add_argument("--list", metavar="FILE", help="show a file's unmarked lines")
    a = ap.parse_args()
    if a.list:
        for line, s in (R.read(os.path.abspath(a.list))[1] if a.list.endswith(".rs") else unmarked(os.path.abspath(a.list))):
            print(f"{a.list}:{line}: {s[:100]!r}")
        return
    bad = []
    reading(bad)
    n = marked(bad)
    if C.template() != (open(C.TEMPLATE, encoding="utf-8").read() if os.path.exists(C.TEMPLATE) else None):
        bad.append("text/editbrain.pot is not as the code has it: run python/text_catalog.py")
    names = catalogs(bad)
    now = counts()
    if a.update:
        with open(BASELINE, "w", encoding="utf-8", newline="\n") as f:
            json.dump(now, f, indent=1, sort_keys=True)
            f.write("\n")
    try:
        with open(BASELINE, encoding="utf-8") as f:
            was = json.load(f)
    except OSError:
        was = {}
        bad.append("no python/text_baseline.json: --update writes it")
    for rel in sorted(now):
        if rel in DONE:
            bad += [f"{rel}:{line}: text not marked, in a file whose text is all marked: {s[:80]!r}" for line, s in (R.read(os.path.join(ROOT, rel))[1] if rel.endswith(".rs") else unmarked(os.path.join(ROOT, rel)))]
        elif now[rel] > was.get(rel, 0):
            bad.append(f"{rel}: {now[rel]} texts not marked, {was.get(rel, 0)} before: new text goes inside tr() (python/text_check.py --list {rel} shows them)")
    lower = sorted(r for r in was if now.get(r, 0) < was[r])
    if lower and not a.update:
        bad.append(f"fewer unmarked texts than python/text_baseline.json has in {', '.join(lower[:6])}: --update keeps the gain")
    for line in bad:
        print(f"FAIL {line}")
    print(f"text: {len(C.entries())} texts in the catalog ({n} marked in the code, the rest commands' titles and help); "
          f"{sum(now.values())} left to mark in {len(now)} files; catalogs: {', '.join(names) or 'none'}")
    if bad:
        sys.exit(1)
    print("PASS")


if __name__ == "__main__":
    main()
