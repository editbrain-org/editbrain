"""The words people read, in their language (docs/text.md).

Text a person reads is written in the code in English, inside one of these:

    tr("Relink media")                          the text in the language chosen
    tr("{n} found", n=len(found))               with values put in by name
    trn("{n} key changed", "{n} keys changed", n)   one or many, as the language counts
    trc("verb", "Open")                         a word that means two things, told apart
    tr_later("Getting started")                 kept as it is here, translated where shown

A command's title and its help are given where it is declared (@action("bin.new", "New
bin") and the function's doc) and are marked by that: shown() gives them in the language.

Values go in by name, never by building the sentence from parts: a translation puts them
where its grammar wants them.

The language is the preference "language" (LANGUAGE), read once as a program starts:
"en", a catalog's code ("fr", "pt_BR"), or the test language "zz", which brackets every
text so that any still not inside tr() stands out on the screen.

A catalog is a gettext file, text/<code>.po beside python/ and docs/, read as it is (no
compiling). text/en.po rewords the English itself: an entry there replaces the text as
the code has it. A text with no entry, or an empty one, shows as the code has it.
"""

import gettext
import inspect
import os
import re

LANGUAGE = "language"  # the preference
ENGLISH = "en"
TEST = "zz"  # the test language: no file, every text bracketed
TEST_NAME = "Test language (every text in brackets)"  # not text: for whoever tests, in English
FOLDER = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "text"))
FIELD = re.compile(r"\{[^{}]*\}")
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "r": "\r"}

_language = ENGLISH
_chosen = False  # set_language was called: this program shows text to a person
_catalog = {}  # (context, text): translation, or [translations] for a counted one
_plural = None  # n -> which of a counted text's translations


def unquote(s):
    """A .po line's quoted part as text."""
    s = s.strip()
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        raise ValueError(f"not a quoted text: {s}")  # not text: read before there is a language
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), s[1:-1])


def quote(s):
    """Text as a .po line's quoted part."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def read_po(path):
    """A .po file's entries: [{"context", "id", "plural", "text" (a list for a counted
    one), "line", "fuzzy"}], its header first (id ""). A line it can't read is a
    ValueError naming the file and the line."""
    out, cur, key, fuzzy = [], None, None, False

    def close():
        nonlocal cur
        if cur is not None and "id" in cur:
            many = cur.pop("many", None)
            if many:
                cur["text"] = [many[i] for i in sorted(many)]
            out.append({"context": "", "plural": "", "text": "", **cur})
        cur = None

    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            try:
                if not line:
                    close()
                    fuzzy = False
                elif line.startswith("#"):
                    if line.startswith("#,") and "fuzzy" in line:
                        fuzzy = True
                elif line.startswith('"'):
                    if cur is None or key is None:
                        raise ValueError("a text with nothing before it")  # not text
                    if isinstance(key, tuple):
                        cur["many"][key[1]] += unquote(line)
                    else:
                        cur[key] += unquote(line)
                else:
                    word, _, rest = line.partition(" ")
                    if word in ("msgctxt", "msgid") and cur is not None and "id" in cur and (word == "msgctxt" or "text" in cur or "many" in cur):
                        close()
                    if cur is None:
                        cur = {"line": n, "fuzzy": fuzzy}
                    m = re.fullmatch(r"msgstr\[(\d+)\]", word)
                    if m:
                        key = ("many", int(m.group(1)))
                        cur.setdefault("many", {})[key[1]] = unquote(rest)
                    elif word in ("msgctxt", "msgid", "msgid_plural", "msgstr"):
                        key = {"msgctxt": "context", "msgid": "id", "msgid_plural": "plural", "msgstr": "text"}[word]
                        cur[key] = unquote(rest)
                    else:
                        raise ValueError(f"not a line of a catalog: {line[:60]}")  # not text
            except ValueError as e:
                raise ValueError(f"{path}:{n}: {e}") from None
    close()
    return out


def header(entries):
    """A catalog's header fields ({"Language": "fr", "Plural-Forms": ...})."""
    head = next((e["text"] for e in entries if e["id"] == "" and not e["context"]), "")
    return {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in head.split("\n") if ":" in ln)}


def plural_rule(entries):
    """How a catalog counts: n -> which of a counted text's translations (English's rule
    when it gives none)."""
    m = re.search(r"plural\s*=\s*([^;]+)", header(entries).get("Plural-Forms", ""))
    return gettext.c2py(m.group(1)) if m else (lambda n: int(n != 1))


def fields(text):
    """The values a text takes, by name, sorted: "{n} of {total}" → ["n", "total"]."""
    return sorted(set(FIELD.findall(text.replace("{{", "").replace("}}", ""))))


def languages():
    """The languages there are: [(code, its own name)], English first, then the catalogs
    in text/ by name."""
    out = []
    if os.path.isdir(FOLDER):
        for f in sorted(os.listdir(FOLDER)):
            code = f[:-3]
            if not f.endswith(".po") or code in (ENGLISH, TEST):
                continue
            try:
                name = header(read_po(os.path.join(FOLDER, f))).get("X-Language-Name") or code
            except (OSError, ValueError):
                continue
            out.append((code, name))
    return [(ENGLISH, "English")] + sorted(out, key=lambda cn: cn[1].lower())  # not text: a language in its own name


def language():
    return _language


def chosen():
    """Whether this program has set its language: it shows text to a person, so what the
    engine says went wrong reads in the language here (client.EngineError)."""
    return _chosen


def english(error):
    """What went wrong as the engine writes it, the same whatever the language: for a
    log, a bug note, the Assistant's model."""
    return getattr(error, "english", None) or str(error)


def set_language(code, folder=None):
    """Read language `code`'s catalog (None or "" for English). A catalog that isn't
    there or can't be read leaves English, and says why: the reason, else None."""
    global _language, _catalog, _plural, _chosen
    _chosen = True
    code = code or ENGLISH
    _language, _catalog, _plural = (TEST if code == TEST else ENGLISH), {}, None
    if code == TEST:
        return None
    path = os.path.join(folder or FOLDER, code + ".po")
    if not os.path.exists(path):
        return None if code == ENGLISH else f"no catalog for the language {code!r} ({path})"  # not text
    try:
        entries = read_po(path)
        rule = plural_rule(entries)
    except (OSError, ValueError) as e:
        return f"the catalog for {code!r} can't be read: {e}"  # not text
    cat = {}
    for e in entries:
        if not e["id"] or e["fuzzy"]:
            continue  # a guess a person has not passed is not shown
        if isinstance(e["text"], list):
            if all(e["text"]):
                cat[(e["context"], e["id"])] = e["text"]
        elif e["text"]:
            cat[(e["context"], e["id"])] = e["text"]
    _language, _catalog, _plural = code, cat, rule
    return None


def _test(text):
    """The test language's text: bracketed, its values' names left whole."""
    return "⟦" + text + "⟧"


def _fill(text, values):
    if not values:
        return text
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):
        return text  # a translation naming a value there isn't: shown unfilled, not an error


def tr(text, /, **values):
    """`text` in the language chosen, its {named} values filled in."""
    got = _catalog.get(("", text))
    out = got if isinstance(got, str) else text
    return _fill(_test(out) if _language == TEST else out, values)


def trc(context, text, /, **values):
    """As tr, for a text that means different things in different places: `context` says
    which ("verb"), for the translator, and is never shown."""
    got = _catalog.get((context, text))
    out = got if isinstance(got, str) else text
    return _fill(_test(out) if _language == TEST else out, values)


def trn(one, many, n, /, **values):
    """`one` or `many` by the count `n`, as the language counts (some have three forms or
    more); {n} in the text is the count."""
    got = _catalog.get(("", one))
    if isinstance(got, list):
        i = _plural(abs(int(n))) if _plural else int(n != 1)
        out = got[min(int(i), len(got) - 1)]
    else:
        out = one if n == 1 else many
    return _fill(_test(out) if _language == TEST else out, {"n": n, **values})


def shown(text):
    """A text given where a thing is declared (a command's title, its help), in the
    language: the text itself through tr(), or what it gives if it is a function (a
    title made from parts: lambda: tr("Trim shows: {what}", what=tr(what)))."""
    if callable(text):
        return text()
    return tr(text) if text else ""


def doc_of(fn):
    """A function's doc as its help: its lines set back to the margin, as the catalog
    has it. A doc that is a function already (made from parts) is itself."""
    doc = getattr(fn, "__doc__", None)
    return doc if callable(doc) else inspect.cleandoc(doc or "")


def sentences(*texts):
    """A help made of whole sentences, each marked where it is written (tr_later, or in
    a table that is): a function giving them in the language, one after another. For
    the commands made in a loop, whose first sentence differs and whose rest is shared."""
    return lambda: " ".join(tr(t) for t in texts)


def tr_later(text):
    """`text` as it is: marks a text kept in a list or a constant for the catalog. Where
    it is shown, tr() gives it in the language."""
    return text
