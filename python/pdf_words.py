"""A PDF's words where they sit, and its pages as pictures, by QtPdf (part of PySide6):
the worker the engine runs to read a script (LoadScript, crates/engine/src/script.rs)
where poppler's programs are not installed, or when told to.

    python pdf_words.py words <file.pdf>
        prints {"pages": [[[x, y, text, height], ...], ...]}: each page's words, inches
        from its top left; {"error": why} if the file cannot be opened.
    python pdf_words.py picture <file.pdf> <page, from 0> <dots an inch> <out.png>
        writes that page's picture (for tesseract to read a scanned page from).
"""

import json
import sys


def words_of(doc, n):
    """A page's words: its text's lines, each split into words, each word where its own
    letters are (a line can hold words far apart: a heading's number either side of it);
    where the text comes as letters placed one by one (no spaces), put back together
    from each letter's place."""
    sel = doc.getAllText(n)
    text = sel.text() if sel else ""
    if not text.strip():
        return []
    parts = text.split("\r\n")
    words = []
    if sum(len(p) for p in parts) / max(1, len(parts)) >= 3:
        i = 0
        for line in parts:
            if line.strip():
                r = doc.getSelectionAtIndex(n, i, len(line)).boundingRectangle()
                col = 0
                for w in line.split(" "):
                    if w:
                        x = doc.getSelectionAtIndex(n, i + col, len(w)).boundingRectangle().x()
                        words.append((x / 72, r.y() / 72, w, r.height() / 72))  # the line's top and height: its words one row
                    col += len(w) + 1
            i += len(line) + 2
        return words
    # Letter by letter: the letters come in the order they were drawn, a line at a time:
    # a new line where the next letter is back to the left or well below. A script is
    # set in a typewriter face, every letter a step apart, so a gap of more than a step
    # and a half is a space.
    letters = []
    i = 0
    for part in parts:
        for k, ch in enumerate(part):  # a piece can hold letters of two lines (".J")
            if ch.strip():
                r = doc.getSelectionAtIndex(n, i + k, 1).boundingRectangle()
                letters.append((r.x(), r.top(), r.bottom(), ch))
        i += len(part) + 2
    if not letters:
        return []
    lines = []
    for x, top, bottom, ch in letters:
        cur = lines[-1] if lines else None
        if cur is not None:
            lo, hi = min(l[1] for l in cur), max(l[2] for l in cur)
            overlap = min(hi, bottom) - max(lo, top)
        if cur is None or x < cur[-1][0] - 1 or overlap < 0.3 * min(bottom - top, hi - lo):
            lines.append([(x, top, bottom, ch)])
        else:
            cur.append((x, top, bottom, ch))
    for ls in lines:
        top = min(l[1] for l in ls)
        h = max(l[2] for l in ls) - top
        steps = sorted(b[0] - a[0] for a, b in zip(ls, ls[1:]) if b[0] - a[0] > 0.5)
        step = steps[len(steps) // 4] if steps else 7.2
        word, wx, prev = "", ls[0][0], None
        for x, _, _, ch in ls:
            if prev is not None and x - prev > 1.5 * step:
                words.append((wx / 72, top / 72, word, h / 72))
                word, wx = "", x
            word += ch
            prev = x
        words.append((wx / 72, top / 72, word, h / 72))
    return words


def main(argv):
    from PySide6 import QtCore, QtGui, QtPdf
    if len(argv) < 3 or argv[1] not in ("words", "picture"):
        print(__doc__, file=sys.stderr)
        return 2
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication(argv[:1])  # noqa: F841  (QtPdf draws with it)
    doc = QtPdf.QPdfDocument()
    doc.load(argv[2])
    if doc.status() != QtPdf.QPdfDocument.Status.Ready:
        print(json.dumps({"error": "not opened"}))
        return 0 if argv[1] == "words" else 1
    if argv[1] == "words":
        print(json.dumps({"pages": [words_of(doc, n) for n in range(doc.pageCount())]}))
        return 0
    n, dpi, out = int(argv[3]), int(argv[4]), argv[5]
    size = doc.pagePointSize(n)
    img = doc.render(n, QtCore.QSize(int(size.width() / 72 * dpi), int(size.height() / 72 * dpi)))
    return 0 if img.save(out) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
