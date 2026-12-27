"""The engine's texts, read from its Rust (docs/text.md): what is marked (tx!, txn!, txc!,
tx_later!) for the catalog, and the messages not yet marked, for the count. Reads the code, runs none of it; python/text_catalog.py and
python/text_check.py use it.
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CRATES = os.path.join(ROOT, "crates")
# Crates with nothing a person reads: what the checks load, and the markers themselves.
LEFT_OUT = {"test-plugins", "test-vst3", "text", "text-macros"}
# Crates whose messages are faults in the machinery (a frame not in the cache, a wrong
# message between two programs), which no person causes and none can act on: they stay
# English, under what the engine says in the language about what it was doing.
FAULTS = {"cache", "compositor", "decode", "frameshare", "lghelper", "lgproto", "ofx", "transport", "viewer"}
# A marker and where its text is among what it is given.
MARKERS = {"tx": 0, "tx_later": 0, "txn": 0, "txc": 1}
# What makes a message with no marker: a macro and where its words are, and the calls that say what went wrong.
MESSAGES = {"bail": 0, "anyhow": 0, "ensure": 1}
SAYING = {"context", "with_context"}
NOT_TEXT = "// not text"
NOTE = "// translators:"
FIELD = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "'": "'"}


def sources():
    """Every Rust file a person's text could be in: each crate's src/, without its tests."""
    out = []
    for crate in sorted(os.listdir(CRATES)) if os.path.isdir(CRATES) else []:
        if crate in LEFT_OUT or crate in FAULTS:
            continue
        for dp, dirs, fs in os.walk(os.path.join(CRATES, crate, "src")):
            dirs[:] = sorted(d for d in dirs if d != "tests")
            out += [os.path.join(dp, f) for f in sorted(fs) if f.endswith(".rs") and f != "tests.rs" and not f.endswith("_tests.rs")]
    return out


def unescape(body):
    """A Rust string's text from what is between its quotes."""
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        n = body[i + 1] if i + 1 < len(body) else ""
        if n == "\n":  # the line goes on: the next line's indent is not in the text
            i += 2
            while i < len(body) and body[i] in " \t\n\r":
                i += 1
        elif n == "u":
            end = body.index("}", i)
            out.append(chr(int(body[i + 3:end].replace("_", ""), 16)))
            i = end + 1
        elif n == "x":
            out.append(chr(int(body[i + 2:i + 4], 16)))
            i += 4
        else:
            out.append(ESCAPES.get(n, n))
            i += 2
    return "".join(out)


def tokens(src):
    """The code's tokens, [(kind, value, line, start, end)] with kind "id", "str" or "p"
    (one mark) and where in the text it is, and its comments by line, {line: text}. What
    is built only for the tests is left out."""
    out, notes, i, line, n = [], {}, 0, 1, len(src)
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
        elif c in " \t\r":
            i += 1
        elif src.startswith("//", i):
            end = src.find("\n", i)
            end = n if end < 0 else end
            notes[line] = notes.get(line, "") + src[i:end]
            i = end
        elif src.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif src.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            line += src.count("\n", i, j)
            i = j
        elif c == '"' or (c in "rbc" and re.match(r'(?:b|c)?r?#*"', src[i:i + 12])):
            m = re.match(r'((?:b|c)?)(r?)(#*)"', src[i:i + 12])
            raw, hashes, j = bool(m.group(2)), m.group(3), i + m.end()
            if raw:
                end = src.index('"' + hashes, j)
                value, after = src[j:end], end + 1 + len(hashes)
            else:
                k = j
                while src[k] != '"':
                    k += 2 if src[k] == "\\" else 1
                value, after = unescape(src[j:k]), k + 1
            out.append(("str", value, line, i, after))
            line += src.count("\n", i, after)
            i = after
        elif c == "'":
            m = re.match(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^\\'])'", src[i:i + 14])
            i += m.end() if m else 1  # a character, else a lifetime's mark
        elif c.isalpha() or c == "_":
            m = re.match(r"\w+", src[i:])
            out.append(("id", m.group(0), line, i, i + m.end()))
            i += m.end()
        else:
            out.append(("p", c, line, i, i + 1))
            i += 1
    return without_tests(out), notes


TEST_MARK = [("p", "#"), ("p", "["), ("id", "cfg"), ("p", "("), ("id", "test"), ("p", ")"), ("p", "]")]


def without_tests(toks):
    """The tokens without what is only built for the tests: each item under #[cfg(test)]
    (a module, a function, a use), to its closing brace or its semicolon."""
    out, i = [], 0
    while i < len(toks):
        if [t[:2] for t in toks[i:i + len(TEST_MARK)]] != TEST_MARK:
            out.append(toks[i])
            i += 1
            continue
        i += len(TEST_MARK)
        depth = 0
        while i < len(toks):
            kind, value = toks[i][:2]
            i += 1
            if kind != "p":
                continue
            if value in "([{":
                depth += 1
            elif value in ")]}":
                depth -= 1
                if depth == 0 and value == "}":
                    break
            elif value == ";" and depth == 0:
                break
    return out


OPEN, CLOSE = "([{", ")]}"


def given(toks, at):
    """What a call is given, from its opening mark at toks[at]: ([its parts, each a list
    of tokens], the index after its closing mark)."""
    parts, depth, i = [[]], 0, at
    while i < len(toks):
        kind, value = toks[i][:2]
        if kind == "p" and value in OPEN:
            depth += 1
            if depth > 1:
                parts[-1].append(toks[i])
        elif kind == "p" and value in CLOSE:
            depth -= 1
            if depth == 0:
                break
            parts[-1].append(toks[i])
        elif kind == "p" and value == "," and depth == 1:
            parts.append([])
        else:
            parts[-1].append(toks[i])
        i += 1
    if parts and not parts[-1]:
        parts.pop()
    return parts, i + 1


def catalog_text(text):
    """A literal as the catalog has it: its values by name, their formats left out."""
    return FIELD.sub(lambda m: "{" + m.group(1) + "}", text)


def literal(part):
    return part[0][1] if len(part) == 1 and part[0][0] == "str" else None


def quiet(notes, first, last):
    return any(NOT_TEXT in notes.get(ln, "") for ln in range(first, last + 1))


def wordless(text):
    """Whether a message has no words of its own: another's message passed on ("{e}")."""
    return not re.search(r"[A-Za-z]{2,}", FIELD.sub("", text.replace("{}", "")))


def read(path):
    """A file's texts: (marked, unmarked). marked: [{"call", "line", "context", "id",
    "plural", "note", "names" (the values given by name)}]; unmarked: [(line, text)]."""
    with open(path, encoding="utf-8") as f:
        toks, notes = tokens(f.read())
    marked, unmarked = [], []
    for i, (kind, value, line, _start, _end) in enumerate(toks):
        if kind != "id" or i + 2 >= len(toks):
            continue
        macro = toks[i + 1][:2] == ("p", "!") and toks[i + 2][0] == "p" and toks[i + 2][1] in OPEN
        if macro and value in MARKERS:
            parts, end = given(toks, i + 2)
            at = MARKERS[value]
            if len(parts) <= at or literal(parts[at]) is None:
                continue
            last = at + 1 if value == "txn" else at
            before = notes.get(line - 1, "").strip()
            names = [p[0][1] for p in parts[last + 1 + (value == "txn"):] if len(p) > 2 and p[0][0] == "id" and p[1][:2] == ("p", "=")]
            marked.append({"call": value, "line": line, "id": catalog_text(literal(parts[at])),
                           "context": (literal(parts[0]) or "") if value == "txc" else "",
                           "plural": catalog_text(literal(parts[1]) or "") if value == "txn" and len(parts) > 1 else "",
                           "note": before[len(NOTE):].strip() if before.lower().startswith(NOTE) else "", "names": names})
        elif macro and value in MESSAGES:
            parts, end = given(toks, i + 2)
            at = MESSAGES[value]
            text = literal(parts[at]) if len(parts) > at else None
            if text is not None and not wordless(text) and not quiet(notes, line, toks[min(end, len(toks)) - 1][2]):
                unmarked.append((line, text))
        elif value in SAYING and i >= 1 and toks[i - 1][:2] == ("p", ".") and toks[i + 1][:2] == ("p", "("):
            parts, end = given(toks, i + 1)
            first = parts[0] if parts else []
            text = None if any(t[0] == "id" and t[1] in MARKERS for t in first) else next((t[1] for t in first if t[0] == "str"), None)
            if text is not None and not wordless(text) and not quiet(notes, line, toks[min(end, len(toks)) - 1][2]):
                unmarked.append((line, text))
        elif value == "Err" and toks[i + 1][:2] == ("p", "("):
            nxt = toks[i + 2:i + 6]
            text = nxt[0][1] if nxt and nxt[0][0] == "str" else nxt[3][1] if len(nxt) > 3 and nxt[0][:2] == ("id", "format") and nxt[3][0] == "str" else None
            if text is not None and not wordless(text) and not quiet(notes, line, line):
                unmarked.append((line, text))
    return marked, unmarked
