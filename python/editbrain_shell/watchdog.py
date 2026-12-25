"""The shell watching itself: busy for long, or not answering, is written in its log.

A shell kept busy (a redraw that asks for itself again, say) makes the monitors' pictures
wait to be shown, so playing stalls; nothing failed, so nothing said so. Now:
- its main thread busy over BUSY of the time for BUSY_SECS seconds running: a line in
  shell.log, and a profile of the next PROFILE_SECS in shell-profile.txt beside it,
  naming what took the time (then quiet for QUIET_SECS);
- a pass of its event loop taking over STUCK_MS: a line saying how long, and where the
  main thread was while stuck (a thread of its own looks, BEAT_MS apart); in waits.log
  too, with the engine request it was waiting on (waits.py), to be ranked.
`kill -USR1 <shell>` profiles it the same way, whenever asked."""

import os
import threading
import time

from PySide6 import QtCore

from editbrain import text as TX
from . import errors
from . import waits

BUSY = 0.6  # playing a long sequence is about a quarter
BUSY_SECS = 10
PROFILE_SECS = 5
QUIET_SECS = 300
STUCK_MS = 500
NOTICE_MS = 1000  # not answering this long: the busy notice shows (busy_notice.py)
LOOK_EVERY_S = 1.0  # how often the heartbeat notes where the notice would go
EVERY_MS = 1000
BEAT_MS = 100  # the main thread's heartbeat, which the looking thread watches
FREE_S = 3.0  # free this long after an open, the notice's "Opening …" is let go of
STEADY_S = 0.3  # a heartbeat this late is the shell not free


def profile_path():
    return os.path.join(os.path.dirname(errors.path()), "shell-profile.txt")


def profile_for(secs, why=""):
    """Profile the shell for `secs`, what took the time written to shell-profile.txt."""
    import cProfile
    import io
    import pstats
    pr = cProfile.Profile()
    t0 = time.perf_counter()
    pr.enable()

    def done():
        pr.disable()
        out = io.StringIO()
        out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {why}\n{time.perf_counter() - t0:.1f} s\n")
        st = pstats.Stats(pr, stream=out)
        st.sort_stats("tottime").print_stats(30)
        st.sort_stats("cumulative").print_stats(40)
        try:
            with open(profile_path(), "w", encoding="utf-8") as f:
                f.write(out.getvalue())
        except OSError:
            pass

    QtCore.QTimer.singleShot(int(secs * 1000), done)


def main_stack(ident, limit=14):
    return stacks(ident, limit)[0]


def stacks(ident, limit=14):
    """main_stack's text, and a line for each other thread in the shell's own code (its
    name and where it is), or None: the main thread can be stuck on a line that costs
    nothing (a timeline paint held 2 s on a drawLine) while another thread
    holds Python's lock, and only the main thread's stack was written."""
    """The main thread's stack as text, read without touching its frames: faulthandler
    writes every thread's from C. A frame taken from another thread (sys._current_frames)
    holds its locals, a QPainter among them, past their time, and is let go of on this
    thread: Qt said "endPaint() called with active painter" and the shell crashed drawing
    (a feature project's reel, a timeline paint slow enough to be looked at)."""  # not text
    import faulthandler
    import tempfile
    with tempfile.TemporaryFile("w+") as f:
        faulthandler.dump_traceback(f, all_threads=True)
        f.seek(0)
        text = f.read()
    names = {t.ident: t.name for t in threading.enumerate()}
    main, others = None, []
    for part in text.split("\n\n"):
        lines = part.strip().splitlines()
        # "Thread 0x...", "Current thread 0x...": the id's digits as wide as the system
        # writes them (16 on Linux, 8 on Windows), so compared as a number.
        head = lines[0].split("0x", 1) if lines else []
        try:
            theirs = int(head[1].split()[0], 16) if len(head) == 2 else None
        except ValueError:
            theirs = None
        if theirs == ident:
            # Most recent call first, as faulthandler writes it; the last `limit` calls.
            main = "\n".join(lines[1:limit + 1]) + "\n"
        elif lines and not lines[0].startswith("Current"):  # not this, the watchdog's
            own = [ln.strip() for ln in lines[1:] if "/python/editbrain_" in ln]
            if own:
                at = own[0].split("/python/", 1)[1]
                others.append(f"  {names.get(theirs, 'a thread')}: {at}")
    return main, ("\n".join(others) + "\n" if others else None)


# What the busy notice says the shell is doing when it doesn't say itself (shell.doing):
# the first of these whose words are in the stack it was stuck in (loading a
# sequence says so, not only that it is working). The most particular first.
DOING = (  # not text: the first of each pair is what is looked for in a stack
    (" in play_sequence", TX.tr_later("Loading the sequence…")),
    (" in play_clip", TX.tr_later("Loading the clip…")),
    (" in open_project", TX.tr_later("Opening the project…")),
    (" in list_media", TX.tr_later("Reading the media list…")),
    (" in media_info", TX.tr_later("Reading the clip's media…")),
    (" in projects\n", TX.tr_later("Looking for projects…")),
    ("transcripts.py", TX.tr_later("Reading transcripts…")),
    ("words.py", TX.tr_later("Reading transcripts…")),
    ("kinds/bins.py", TX.tr_later("Reading the bin…")),
    ("kinds/timeline.py", TX.tr_later("Drawing the timeline…")),
    ("kinds/tracking.py", TX.tr_later("Finding the shot for Tracking…")),
    ("kinds/output.py", TX.tr_later("Reading the sequence for Output…")),
    ("projects_window.py", TX.tr_later("Reading the projects…")),
    (" in set_pages", TX.tr_later("Building the panels…")),
    (" in apply\n", TX.tr_later("Building the panels…")),
    (" in project\n", TX.tr_later("Reading the project…")),
    (" in timeline\n", TX.tr_later("Reading the timeline…")),
    ("editbrain/client.py", TX.tr_later("Waiting on the engine…")),
)


def doing_shown(stack):
    """doing_of's words in the language, or that it is working."""
    say = doing_of(stack)
    return TX.tr(say) if say else TX.tr("Working…")


def doing_of(stack):
    """What the shell was doing, by its stack (main_stack's text), or None."""
    if not stack:
        return None
    text = stack.replace("\\", "/") + "\n"
    for words, say in DOING:
        if words in text:
            return say
    return None


class Watchdog(QtCore.QObject):
    def __init__(self, every_ms=EVERY_MS, shell=None):
        super().__init__()
        # The busy notice: shown by the looking thread once the main thread is late, with
        # what the shell says it is doing (shell.doing), hidden when it answers again.
        self.shell = shell
        self.notice = None
        self.look_at, self.looked = None, 0.0
        # Not in the checks (a shell on an engine of its own): it would show in their pictures.
        from . import busy_notice
        if shell is not None and busy_notice.STARTING is not None:
            self.notice = busy_notice.STARTING  # the one shown while starting, held until the shell is ready
        elif shell is not None and not os.environ.get("EDITBRAIN_NO_BUSY_NOTICE") and not os.environ.get("EDITBRAIN_SOCKET"):
            self.notice = busy_notice.Notice()
            self.notice.start()
        self.every = every_ms / 1000
        self.wall, self.cpu = time.perf_counter(), time.thread_time()
        self.busy_for = 0.0
        self.quiet_until = 0.0
        self.timer = QtCore.QTimer(self, interval=every_ms)
        self.timer.timeout.connect(self.look)
        self.timer.start()
        # Where the main thread is while it doesn't answer: a heartbeat on it, watched
        # from a thread of its own, which notes the main thread's stack once it is late.
        self.main = threading.main_thread().ident
        self.beat = time.perf_counter()
        self.free_since = self.beat
        # Seen while stuck (the main thread late since the beat `stuck_beat`), said with
        # the "didn't answer" line: its stack, where the shell's other threads were, and
        # the engine request it was waiting on (waits.now).
        self.stuck_beat, self.stuck_at, self.stuck_others, self.stuck_asked = None, None, None, None
        self.beat_timer = QtCore.QTimer(self, interval=BEAT_MS)
        self.beat_timer.timeout.connect(self.heartbeat)
        self.beat_timer.start()
        threading.Thread(target=self.watch_beat, daemon=True, name="watchdog").start()

    def heartbeat(self):
        now = time.perf_counter()
        if now - self.beat > STEADY_S:
            self.free_since = now
        before, self.beat = self.beat, now
        # Not answering is timed here, beat to beat (to within BEAT_MS): the once-a-second
        # look saw a stall only by how much of it ran past its own tick.
        late = (now - before) * 1000 - BEAT_MS
        if late > STUCK_MS:
            self.stalled(late, self.stuck_beat == before)
        # "Opening …" said until the shell has been free a moment (projects.opening).
        if getattr(self.shell, "doing_till_free", False) and now - self.free_since >= FREE_S:
            self.shell.doing, self.shell.doing_till_free = None, False
        if self.notice is not None and self.beat - self.looked >= LOOK_EVERY_S:
            self.looked = self.beat
            try:
                from . import busy_notice
                self.look_at = busy_notice.look_of(self.shell)
            except Exception:  # noqa: BLE001  (no window yet, or one going)
                self.look_at = None

    def watch_beat(self):
        while True:
            time.sleep(BEAT_MS / 1000)
            beat = self.beat
            late = time.perf_counter() - beat
            if self.stuck_beat != beat and late > STUCK_MS / 1000:
                asked = waits.now()
                at, others = stacks(self.main)
                self.stuck_asked, self.stuck_at, self.stuck_others, self.stuck_beat = asked, at, others, beat
            if self.notice is not None:
                if self.notice.hold:
                    pass  # starting: it says what, and goes when the shell is ready (busy_notice.ready)
                elif late > NOTICE_MS / 1000 and not self.notice.shown:
                    self.notice.show(getattr(self.shell, "doing", None) or doing_shown(self.stuck_at if self.stuck_beat == beat else None), self.look_at)
                elif late < BEAT_MS * 3 / 1000 and self.notice.shown:
                    self.notice.hide()

    def look(self):
        wall, cpu = time.perf_counter(), time.thread_time()
        dw, dc = wall - self.wall, cpu - self.cpu
        self.wall, self.cpu = wall, cpu
        share = dc / dw if dw > 0 else 0.0
        self.busy_for = self.busy_for + dw if share > BUSY else 0.0
        if self.busy_for >= BUSY_SECS and wall >= self.quiet_until:
            why = TX.tr("busy {share} of the time for {busy_for} s", share=f"{share:.0%}", busy_for=f"{self.busy_for:.0f}")
            errors.log(f"shell: {why}; what took the time: {profile_path()}")
            profile_for(PROFILE_SECS, why)
            self.quiet_until = wall + QUIET_SECS
            self.busy_for = 0.0

    def stalled(self, late, seen):
        """The main thread didn't answer for `late` ms: a line in shell.log, and one in
        waits.log to be ranked; with where it was if the looking thread saw it (`seen`)."""
        where, others, asked = (self.stuck_at, self.stuck_others, self.stuck_asked) if seen else (None, None, None)
        errors.log(f"shell: didn't answer for {late:.0f} ms" + (f", waiting on the engine's {asked}" if asked else "")
                   + (f"; it was in:\n{where}" if where else "")
                   + (f"its other threads were in:\n{others}" if others else ""))
        waits.stalled(late, asked, where)
