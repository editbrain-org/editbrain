"""How long each stage of starting took, written to shell.log in one line once the shell
is ready (a 28 s start said nothing of where the time went):

    start: 3.4 s to ready: launch and engine 0.9, imports 0.4, settings and panels 0.8,
    opening a feature project 0.7, windows 0.5, first draw 0.1

`mark(name)` ends a stage; the first is counted from when scripts/editbrain was run
(EDITBRAIN_LAUNCHED, seconds since 1970), else from when this process began. Time spent
waiting for an answer (which project?) is a stage of its own and left out of the total.
"""

import os
import time

try:
    # Taken out once read: a shell started again from this one (a new size) counts from its own beginning.
    T0 = float(os.environ.pop("EDITBRAIN_LAUNCHED", "") or 0) or time.time()
except ValueError:
    T0 = time.time()
MARKS = []  # (stage, when it ended, waited for the user)
SAID = False


def mark(name, waited=False):
    if not SAID:
        MARKS.append((name, time.time(), waited))


def line():
    parts, last, total = [], T0, 0.0
    for name, t, waited in MARKS:
        d = max(0.0, t - last)
        last = t
        if waited:
            parts.append(f"({name} {d:.1f}, not counted)")  # not text
        else:
            total += d
            parts.append(f"{name} {d:.1f}")
    return f"start: {total:.1f} s to ready: " + ", ".join(parts)  # not text


def said():
    """The line, once (None after)."""
    global SAID
    if SAID or not MARKS:
        return None
    SAID = True
    return line()


def reset():
    """Counted afresh (a check starting a shell again in one process)."""
    global SAID, T0
    SAID, T0 = False, time.time()
    MARKS.clear()


def sample(path, every=0.05):
    """Where the main thread is, looked at every `every` seconds from a thread of its own
    until the start has been said (`said`), then written to `path`: each place (its last
    three calls in editbrain's own code) and the seconds seen there, the longest first.
    For finding what a slow start spends its time on (EDITBRAIN_START_PROFILE=<file>)."""
    import threading

    from . import watchdog
    main = threading.main_thread().ident
    seen = {}

    def run():
        while not SAID:
            time.sleep(every)
            try:
                text = watchdog.main_stack(main, limit=40) or ""
            except Exception:  # noqa: BLE001
                continue
            own = [ln.strip().split("/python/", 1)[1] for ln in text.splitlines() if "/python/editbrain_" in ln]
            # Waiting on the engine: the call that asked, not the reading of its answer.
            own = [o for o in own if not any(w in o for w in (" in _read_exact", " in _recv", " in _exchange", " in query", " in command"))]  # not text
            key = " < ".join(own[:4]) or text.strip().splitlines()[0] if text.strip() else "?"
            seen[key] = seen.get(key, 0) + every
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(line() + "\n")
                for k, v in sorted(seen.items(), key=lambda kv: -kv[1]):
                    f.write(f"{v:6.2f} s  {k}\n")
        except OSError:
            pass
    threading.Thread(target=run, daemon=True, name="start sampler").start()
