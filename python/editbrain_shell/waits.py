"""Where the shell waited, written down so the worst can be found and fixed (the busy
notice, busy_notice.py, is the shell's own thread not answering; most often it is waiting
on the engine).

Always on, in waits.log beside shell.log (moved to waits.log.1 past MOST bytes when the
shell starts), a line each, tab-separated:

    <date time>  wait   <ms>  <what was asked>        <where the shell asked it>
    <date time>  stall  <ms>  <what was being asked>  <where the shell was>

- wait: an engine request the shell's own thread waited on for WAIT_MS or more: which
  (the client's method and the command or query it sent) and the shell's calls that made
  it, innermost first. Timing a request is two clock reads; only a slow one is written.
- stall: the shell's own thread not answering for the watchdog's STUCK_MS or more, the
  busy notice's NOTICE_MS among them (watchdog.py): the request it was waiting on when it
  was seen stuck ("-" when none: the shell's own work) and where in the shell it was.

`python -m editbrain_shell.waits` (and Help ▸ Show the slowest waits) ranks them: the
stalls first, those long enough for the notice marked, then the requests, each kind by the
time it took in all."""

import os
import statistics
import sys
import threading
import time

from editbrain import text as TX
from .actions import action

WAIT_MS = 100  # a request waited on this long is written down
MOST = 2_000_000
HERE = os.path.dirname(os.path.abspath(__file__))
CLIENT = os.path.join("editbrain", "client.py")

_out = None
_lock = threading.Lock()
_main = threading.main_thread().ident
asking = None  # the request the shell's own thread is waiting on now: (what, since)


def path():
    from . import errors
    return os.path.join(os.path.dirname(errors.path()), "waits.log")


def _file():
    global _out
    if _out is None:
        p = path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if os.path.exists(p) and os.path.getsize(p) > MOST:
                os.replace(p, p + ".1")
            _out = open(p, "a", buffering=1, encoding="utf-8")
        except OSError:
            _out = False
    return _out or None


def write(kind, ms, what, where):
    f = _file()
    if f is None:
        return
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{kind}\t{ms:.0f}\t{what or '-'}\t{where or '-'}\n"
    with _lock:
        try:
            f.write(line)
        except OSError:
            pass


def _short(filename):
    """A shell file's name from editbrain_shell/ on ("kinds/bins.py"), or None."""
    filename = filename.replace("\\", "/")
    at = filename.rfind("/editbrain_shell/")
    return filename[at + len("/editbrain_shell/"):] if at >= 0 else None


def _asked(frame, msg):
    """What a request is ("objects: query objects") and where the shell asked it, from
    the frames on the shell's thread as it waits."""
    kind = msg.WhichOneof("kind")
    inner = getattr(msg, kind)
    what = f"{kind} {inner.WhichOneof('kind')}"
    method, where = None, []
    f = frame
    while f is not None and len(where) < 3:
        code = f.f_code
        name = code.co_filename
        if method is None and name.endswith(CLIENT) and code.co_name not in ("_exchange", "command", "query"):
            method = code.co_name
        short = _short(name)
        if short and short != "waits.py":
            where.append(f"{short}:{f.f_lineno} {code.co_name}")
        f = f.f_back
    if method and method != inner.WhichOneof("kind"):
        what = f"{method}: {what}"
    return what, " < ".join(where)


def watch(engine):
    """Time each request `engine` is asked on the shell's own thread; a slow one is
    written down. Requests from other threads are theirs to wait on, not the shell's."""
    exchange = getattr(engine, "_exchange", None)
    if exchange is None or getattr(exchange, "watched", False):
        return

    def timed(msg):
        global asking
        if threading.get_ident() != _main:
            return exchange(msg)
        t0 = time.perf_counter()
        before = asking
        asking = (msg, t0)
        try:
            return exchange(msg)
        finally:
            asking = before
            ms = (time.perf_counter() - t0) * 1000
            if ms >= WAIT_MS:
                try:
                    write("wait", ms, *_asked(sys._getframe(1), msg))
                except Exception:  # noqa: BLE001  (writing it down never stops the request)
                    pass

    timed.watched = True
    engine._exchange = timed


def now():
    """The request the shell's own thread waits on now, as a line says it, or None. Read
    from the watchdog's thread, so only what was set (no frames)."""
    got = asking
    if got is None:
        return None
    msg, since = got
    try:
        kind = msg.WhichOneof("kind")
        return f"{kind} {getattr(msg, kind).WhichOneof('kind')} ({(time.perf_counter() - since) * 1000:.0f} ms in)"  # not text: written to waits.log
    except Exception:  # noqa: BLE001
        return None


def where_in(stack):
    """The shell's own frames in a stack as watchdog.stacks writes it (innermost first),
    the first three, as a wait's are written."""
    out = []
    for line in (stack or "").splitlines():
        line = line.strip()
        if not line.startswith("File "):
            continue
        try:
            name = line.split('"', 2)[1]
            rest = line.rsplit('", line ', 1)[1]
            num, _, func = rest.partition(" in ")
        except IndexError:
            continue
        short = _short(name)
        if short and short not in ("waits.py", "watchdog.py"):
            out.append(f"{short}:{num} {func}")
        if len(out) == 3:
            break
    return " < ".join(out)


def stalled(ms, asked, stack):
    """The shell's own thread didn't answer for `ms`: written down with what it was asking
    the engine then (now()'s, read while it was stuck) and where it was."""
    write("stall", ms, (asked or "").split(" (")[0], where_in(stack))


# The ranking

def read(lines):
    rows = []
    for line in lines:
        parts = line.rstrip("\n").split("\t")
        if len(parts) != 5:
            continue
        try:
            rows.append((parts[0], parts[1], float(parts[2]), parts[3], parts[4]))
        except ValueError:
            continue
    return rows


def ranked(rows, notice_ms=1000, top=15):
    """The worst waits as text: the stalls, then the engine requests, each grouped by what
    and the shell's call nearest it, by the time they took in all."""
    if not rows:
        return TX.tr("No waits written down yet (waits.log is empty).\n")
    out = [TX.tr("Waits written down from {first} to {last} (waits.log)", first=rows[0][0], last=rows[-1][0]), ""]
    for kind, title in (("stall", TX.tr("The shell not answering (the busy notice shows past 1 s)")),
                        ("wait", TX.tr("Engine requests the shell waited on (each {ms} ms or more)", ms=WAIT_MS))):
        groups = {}
        for _, k, ms, what, where in rows:
            if k == kind:
                groups.setdefault((what, where.split(" < ")[0]), []).append(ms)
        out.append(f"{title}: {sum(len(v) for v in groups.values())}")
        if not groups:
            out.append("  " + TX.tr("none"))
        else:
            heads = [TX.tr("in all"), TX.tr("times"), TX.tr("typical"), TX.tr("longest"), TX.tr("notice"), TX.tr("waiting on  /  where")]
            out.append(f"  {heads[0]:>8} {heads[1]:>5} {heads[2]:>8} {heads[3]:>8} {heads[4]:>6}  {heads[5]}")
            for (what, where), ms in sorted(groups.items(), key=lambda g: -sum(g[1]))[:top]:
                over = sum(1 for m in ms if m >= notice_ms)
                out.append(f"  {sum(ms) / 1000:7.1f}s {len(ms):5} {statistics.median(ms):6.0f}ms {max(ms):6.0f}ms {over or '':>6}  "
                           f"{what}  /  {where}")
        out.append("")
    return "\n".join(out)


def summary(top=15):
    try:
        with open(path(), encoding="utf-8") as f:
            rows = read(f)
    except OSError:
        rows = []
    from .watchdog import NOTICE_MS
    return ranked(rows, NOTICE_MS, top)


@action("help.slow_waits", "Show the slowest waits")
def help_slow_waits(ctx):
    """Where the shell kept you waiting, worst first, in the desktop's text editor: the
    times it didn't answer (the busy notice among them) and the engine requests it waited
    on, from waits.log beside the shell's log. Written to waits-ranked.txt beside it."""
    from PySide6 import QtCore, QtGui
    out = os.path.join(os.path.dirname(path()), "waits-ranked.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(summary(40))
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(out))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="The shell's slowest waits, from waits.log beside shell.log.")
    ap.add_argument("log", nargs="?", help="a waits.log of one's own (else the shell's)")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args(argv)
    if a.log:
        with open(a.log, encoding="utf-8") as f:
            print(ranked(read(f), top=a.top))
    else:
        print(summary(a.top))


if __name__ == "__main__":
    main()
