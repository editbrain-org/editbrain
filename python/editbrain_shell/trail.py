"""What was done lately, in order: each command run (a key, a menu, a button, a script's
request), each step the project took (an edit, an undo, a redo, with its label), and what
the shell said or got wrong. Kept in memory only, the last MOST of them, for a bug note
(bug_notes.py) to say what led up to it. The same thing again at once counts up instead
of filling the list (a held arrow key is one line).

It imports nothing of the shell's, so anything may write to it.
"""

import collections
import time

MOST = 400

_items = collections.deque(maxlen=MOST)


def did(kind, text):
    """One more thing done: `kind` is "did" (a command), "step" (the project changed),
    "said" (the status bar) or "error"."""
    text = " ".join(str(text).split())
    if len(text) > 300:
        text = text[:299] + "…"
    now = time.time()
    if _items and _items[-1][1] == kind and _items[-1][2] == text:
        _items[-1] = (now, kind, text, _items[-1][3] + 1)
    else:
        _items.append((now, kind, text, 1))


def recent(n=60):
    """The last `n`, oldest first: (time, kind, text, times)."""
    return list(_items)[-int(n):]


def lines(items):
    """Them as text, a line each: the time, the kind, what it was (and how many times)."""
    return [f"{time.strftime('%H:%M:%S', time.localtime(t))}  {kind:<5}  {text}" + (f"  (×{n})" if n > 1 else "") for t, kind, text, n in items]


def clear():
    _items.clear()
