"""Spelling in a text box: words not in the dictionary underlined as they are typed, and
right-click on one gives what it may have been meant to be.

    spelling.attach(box)          # a QPlainTextEdit or QTextEdit
    spelling.misspelled(text)     # [(start, length, word)]
    spelling.suggest("teh")       # ["the", ...]

The dictionary is American English, a plain list of words carried with the shell
(`words/en_US.txt`: SCOWL's, its notice in packaging/licenses/SCOWL.txt), read the first
time a word is looked up. Words a person adds (Add to dictionary) are kept on this machine
in the preference `spelling.words`, through the engine as every preference is.

It is the interface's own: it changes nothing in the project and sends nothing anywhere.
"""

import os
import re

from PySide6 import QtCore, QtGui, QtWidgets
from editbrain import text as TX

WORDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "words", "en_US.txt")
OWN = "spelling.words"  # preference: the words added on this machine, a list
MOST = 6  # suggestions offered

# A word: letters, with apostrophes inside it (don't, editor's). Numbers, and words with
# digits or underscores in them (names of files, takes), are not looked at.
WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
LETTERS = "abcdefghijklmnopqrstuvwxyz'"

_words = None  # the dictionary as written
_lower = None  # every word of it in small letters, to the word as the dictionary writes it
_own = set()  # the words added here


def words():
    global _words, _lower
    if _words is None:
        try:
            with open(WORDS, encoding="utf-8") as f:
                _words = {w for w in (line.strip() for line in f) if w}
        except OSError:
            _words = set()
        _lower = {}
        for w in _words:
            k = w.lower()
            if k not in _lower or w == k:  # (polish before Polish)
                _lower[k] = w
    return _words


def set_own(listed):
    """The words added on this machine (the preference's value)."""
    global _own
    _own = {str(w) for w in listed or [] if isinstance(w, str) and w}


def known(word):
    """Whether `word` is spelled as the dictionary has it. A word in small letters is
    known as written; with a capital first (a sentence's first word) or all in capitals,
    also as its small-letter word. A name the dictionary writes with a capital (Monday)
    is not known in small letters."""
    every = words()
    if not every:  # no dictionary to be had: nothing is marked
        return True
    w = word.replace("’", "'")
    if w in every or w in _own or w.lower() in _own:
        return True
    if len(w) == 1:
        return True
    if w[0].isupper() and (w[1:].islower() or w.isupper()):
        return w.lower() in every
    if w.endswith("'s") and len(w) > 2:
        return known(w[:-2])
    return False


def misspelled(text):
    """[(start, length, word)] of the words of `text` the dictionary doesn't have."""
    return [(m.start(), len(m.group()), m.group()) for m in WORD.finditer(text) if not known(m.group())]


def _edits(w):
    """(how likely the slip, the word) for every word one slip from `w`: two letters the
    wrong way round first, then a letter missing or too many, then a wrong letter."""
    for i in range(len(w) + 1):
        a, b = w[:i], w[i:]
        if len(b) > 1:
            yield 0, a + b[1] + b[0] + b[2:]
        if b:
            yield 1, a + b[1:]
        for c in LETTERS:
            yield 1, a + c + b
            if b:
                yield 2, a + c + b[1:]


def suggest(word, most=MOST):
    """Words the dictionary has that `word` may have been meant to be, the likeliest
    first: one slip away, then two; among those the likelier slip first, then the ones
    that start as it does. Written as the dictionary writes them, with a capital first
    (or all capitals) where `word` has."""
    words()
    w = word.replace("’", "'").lower()
    if not _lower or len(w) > 24:
        return []
    have = dict(_lower)
    have.update({x.lower(): x for x in _own})
    one = {}
    for kind, e in _edits(w):
        if e in have and e != w:
            one[e] = min(kind, one.get(e, 9))
    order = lambda found: sorted(found, key=lambda s: (found[s], s[:1] != w[:1], s))  # noqa: E731
    out = order(one)
    if len(out) < most and len(w) <= 12:
        two = {}
        for k1, e in set(_edits(w)):
            for k2, e2 in _edits(e):
                if e2 in have and e2 != w and e2 not in one:
                    two[e2] = min(k1 + k2, two.get(e2, 9))
        out += order(two)
    out = [have[s] for s in out[:most]]
    if word.isupper() and len(word) > 1:
        return [s.upper() for s in out]
    if word[:1].isupper():
        return [s[:1].upper() + s[1:] for s in out]
    return out


class Marks(QtGui.QSyntaxHighlighter):
    """The wavy line under each word of a document the dictionary doesn't have."""

    def __init__(self, document, color):
        super().__init__(document)
        self.format = QtGui.QTextCharFormat()
        self.set_color(color)

    def set_color(self, color):
        self.format.setUnderlineStyle(QtGui.QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        self.format.setUnderlineColor(QtGui.QColor(color))
        self.rehighlight()

    def highlightBlock(self, text):
        for start, length, _ in misspelled(text):
            self.setFormat(start, length, self.format)


class Spelling(QtCore.QObject):
    """Spelling on one text box: its marks, and its right-click's suggestions."""

    def __init__(self, box, color, engine=None):
        super().__init__(box)
        self.box, self.engine = box, engine
        if engine is not None:
            try:
                set_own(engine.preferences(OWN).get(OWN))
            except Exception:  # noqa: BLE001  (no engine to ask: the dictionary alone)
                pass
        self.marks = Marks(box.document(), color)
        box.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        box.customContextMenuRequested.connect(self.menu)

    def word_at(self, pos):
        """(cursor on the word, the word) under a point of the box, if it is marked."""
        c = self.box.cursorForPosition(pos)
        block, at = c.block(), c.positionInBlock()
        for start, length, word in misspelled(block.text()):
            if start <= at <= start + length:
                c.setPosition(block.position() + start)
                c.setPosition(block.position() + start + length, QtGui.QTextCursor.MoveMode.KeepAnchor)
                return c, word
        return None, ""

    def replace(self, cursor, word):
        cursor.insertText(word)

    def add(self, word):
        """Add to dictionary: the word kept on this machine, marked nowhere from now."""
        _own.add(word)
        if self.engine is not None:
            self.engine.set_preference(OWN, sorted(_own))
        self.marks.rehighlight()

    def menu(self, pos):
        """The box's own menu (cut, copy, paste), with the suggestions for a marked word
        under the pointer above it."""
        m = self.box.createStandardContextMenu()
        cursor, word = self.word_at(pos)
        if cursor is not None:
            first = m.actions()[0] if m.actions() else None
            found = suggest(word)
            for s in found:
                a = QtGui.QAction(s, m)
                a.triggered.connect(lambda _=False, s=s: self.replace(cursor, s))
                m.insertAction(first, a)
            if not found:
                none = QtGui.QAction(TX.tr("No spelling found"), m)
                none.setEnabled(False)
                m.insertAction(first, none)
            add = QtGui.QAction(TX.tr("Add “{word}” to the dictionary", word=word), m)
            add.triggered.connect(lambda: self.add(word))
            m.insertAction(first, add)
            m.insertSeparator(first)
        m.exec(self.box.mapToGlobal(pos))
        m.deleteLater()


def attach(box, theme=None, engine=None):
    """Spelling on `box` (a QPlainTextEdit or QTextEdit): marked as it is typed, and put
    right from its right-click. Returns the Spelling, kept by the box."""
    color = theme.color("error") if theme is not None else QtGui.QColor(QtCore.Qt.GlobalColor.red)
    box.spelling = Spelling(box, color, engine)
    return box.spelling
