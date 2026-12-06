"""The activity indicator: a lasting place at the
right of the first window's status bar, shown while anything works in the background, so
background work never shows only as a status message that vanishes. A turning spinner and
one short line ("Ingesting 37 of 124 · Transcribing 12 · Setting up whisper"), every job
in its tip; a click opens the jobs pop-up (jobs.py). A failure stays shown
("1 failed", in the warning color) until it has been seen: clicked, or the jobs opened.

What it reads: the engine's status (ingest, transcription, renders, proxies, bins being
read) as it streams, and the shell's own work: setups (the transcriber's, a generation
service's), a shot made on this machine, an Avid project being converted and faces being found (left off,
a Find faces shows only as a status message that goes), looked at twice a second (no
engine call)."""

from PySide6 import QtCore, QtGui, QtWidgets

ENDED = ("done", "failed", "cancelled", "full", "moved", "rejected")
FAILED = ("failed", "full", "rejected")
TURN_MS = 50


def parts_of(st):
    """From a status: ([short phrase], [tip line], {failed job keys})."""
    short, tips, failed = [], [], set()
    jobs = list(st.ingest)
    live = [j for j in jobs if j.state not in ENDED]
    if live:
        ended = [j for j in jobs if j.state in ENDED]
        short.append(f"Ingesting {len(ended) + 1} of {len(jobs)}" + (" (paused)" if st.ingest_paused else ""))
        running = [j for j in live if j.state == "running"]
        tips.append(f"Ingest: {len(running)} running, {len(live) - len(running)} waiting, {len(ended)} finished of {len(jobs)}")
    failed |= {f"ingest:{j.library}#{j.job}" for j in jobs if j.state in FAILED}
    tr = list(st.transcribing)
    live = [j for j in tr if j.state in ("queued", "running")]
    if live:
        short.append(f"Transcribing {len(live)}")
        tips.append(transcribing_line(tr))
    failed |= {f"transcribe:{j.key}" for j in tr if j.state == "failed"}
    renders = [r for r in st.renders if r.state in ("queued", "rendering", "held")]
    if renders:
        short.append(f"Rendering {len(renders)}")
        tips.append(f"Renders: {len(renders)} going")
    failed |= {f"render:{r.id}" for r in st.renders if r.state == "failed"}
    m = st.proxy_maker
    if m.queued or m.making:
        short.append(f"Proxies {len(m.queued) + (1 if m.making else 0)}")
        tips.append(f"Proxies: {len(m.queued)} clip{'s' if len(m.queued) != 1 else ''} queued" + (" (waiting while it plays)" if m.paused else ""))
    if st.HasField("optical_flow") and st.optical_flow.left:
        o = st.optical_flow
        short.append(f"Optical flow {o.left}")
        tips.append(f"Optical flow: {o.left} retimed item{'s' if o.left != 1 else ''} to make" + (" (waiting while it plays)" if o.held else "")
                    + (f"; the last couldn't be made: {o.problem}" if o.problem else ""))
    if st.HasField("bin_reading"):
        b = st.bin_reading
        short.append("Reading bins")
        tips.append(f"Bins: {b.done} of {b.total} read")
    return short, tips, failed


def spoken(secs):
    """A time left as people say it: "about 4 min", "about 40 s", "under 10 s"."""
    if secs < 10:
        return "under 10 s"
    if secs < 90:
        return f"about {round(secs / 10) * 10:.0f} s"
    if secs < 5400:
        return f"about {round(secs / 60):.0f} min"
    return f"about {secs / 3600:.1f} h"


RUNNING_SINCE = {}  # media key -> when this shell first saw its transcription running (monotonic)


def transcribing_line(jobs, now=None):
    """Transcription's tip, for the whole batch: how many of how many, what the files on
    now are doing ("reading its sound", "hearing the words 45%", "finding who speaks"),
    how many failed, and about how long the rest should take.

    The time left comes from how long finished files took, reading their sound included
    (where most of the time goes with media on a NAS), each kind apart: finding speakers
    takes a fraction of transcribing. Until one of a kind has finished, the running file's
    own estimate stands in."""
    import time as _time
    now = _time.monotonic() if now is None else now
    running = [j for j in jobs if j.state == "running"]
    waiting = [j for j in jobs if j.state == "queued"]
    finished = [j for j in jobs if j.state in ("done", "failed", "cancelled")]
    for k in [k for k in RUNNING_SINCE if k not in {j.key for j in running}]:
        del RUNNING_SINCE[k]
    for j in running:
        RUNNING_SINCE.setdefault(j.key, now)
    if not running and not waiting:
        return ""
    total = len(finished) + len(running) + len(waiting)
    speakers = all(j.speakers_only for j in running + waiting)
    head = "Finding speakers" if speakers else "Transcription"

    def each(kind):
        """The seconds one file of this kind takes, from the last 20 done, or None."""
        took = [j.seconds for j in finished if j.state == "done" and j.speakers_only == kind and j.seconds > 0][-20:]
        if took:
            return sum(took) / len(took)
        guess = [(now - RUNNING_SINCE[j.key]) + j.seconds_left for j in running if j.speakers_only == kind and j.seconds_left > 0]
        return sum(guess) / len(guess) if guess else None

    left, known = 0.0, True
    for j in running + waiting:
        avg = each(j.speakers_only)
        so_far = now - RUNNING_SINCE.get(j.key, now) if j in running else 0.0
        if j in running and j.seconds_left > 0:
            left += j.seconds_left
        elif avg is not None:
            left += max(0.0, avg - so_far)
        else:
            known = False
    on = []
    for j in running:
        doing = j.stage or ("finding who speaks" if j.speakers_only else "transcribing")
        pct = f" {j.progress * 100:.0f}%" if doing == "hearing the words" and 0.01 <= j.progress < 1 else ""
        on.append(doing + pct)
    failed = sum(1 for j in finished if j.state == "failed")
    parts = [f"{len(finished) + len(running)} of {total}"] + on + ([f"{failed} failed"] if failed else [])
    parts.append(f"{spoken(left)} left" if known and left > 0 else "working out the time left" if not known else "")
    return f"{head}: " + " · ".join(p for p in parts if p)


def faces_line(fj):
    """Faces' tip: how many of how many, how many at once, waiting for play, how many
    failed, and about how long the rest should take."""
    done, left = fj.finished + len(fj.failed), fj.left()
    secs = fj.seconds_left()
    parts = [f"{done:,} of {done + left:,}", f"reading {fj.current_name}" if fj.current_name else "",
             f"{len(fj.reading)} at once" if len(fj.reading) > 1 else ""]
    parts += [fj.waiting_words() if fj.waiting_for_play else "", f"{len(fj.failed)} failed" if fj.failed else "",
              "" if fj.waiting_for_play else f"{spoken(secs)} left" if secs and secs >= 1 else "working out the time left"]
    return "Faces: " + " · ".join(p for p in parts if p)


def shell_parts(shell):
    """The shell's own background work: setups, a shot made on this machine, and files
    being read for faces: ([short phrase], [tip line], {failed job keys})."""
    short, tips, failed = [], [], set()
    try:
        from editbrain_shell import transcribe_setup as TS
        if TS.STATE.get("state") == "running":
            short.append("Setting up whisper")
            tips.append(f"Transcriber setup: {TS.STATE.get('step') or 'starting'}")
    except Exception:  # noqa: BLE001
        pass
    try:
        from editbrain_shell import gen_setup as GS
        if GS.STATE.get("state") == "running":
            short.append("Setting up a service")
            tips.append(f"Service setup: {GS.STATE.get('said') or 'starting'}")
    except Exception:  # noqa: BLE001
        pass
    c = getattr(shell, "avid_conversion", None)
    if c is not None:
        if c.running():
            short.append(c.short())
            tips.append(f"Avid conversion: {c.last}")
        elif c.failed:
            tips.append(f"Avid conversion stopped: {c.error or c.last}")
            failed.add("avid:conversion")
    try:
        from editbrain_shell import project_copy as PC
        pc = PC.activity(shell)
        if pc is not None:
            if pc[0]:
                short.append(pc[0])
            tips.append(pc[1])
            if pc[2]:
                failed.add(pc[2])
        for said in (PC.moving_home(shell), PC.renders_coming(shell)):
            if said is not None:
                if said[0]:
                    short.append(said[0])
                tips.append(said[1])
                if said[2]:
                    failed.add(said[2])
    except Exception:  # noqa: BLE001
        pass
    try:
        from editbrain_shell import file_check as FC
        fc = FC.activity(shell)
        if fc is not None:
            short.append(fc[0])
            tips.append(fc[1])
    except Exception:  # noqa: BLE001
        pass
    lining = getattr(shell, "lining_up", None)
    if lining:  # clips being matched by their sound (multicam.by_sound)
        short.append(lining["short"])
        tips.append(lining["tip"])
    g = getattr(shell, "generating", None)
    if g:
        short.append("Making a shot")
        tips.append(f"Making “{g.get('label', 'a shot')}” on this machine")
    j = getattr(shell, "face_jobs", None)
    if j is not None:
        if j.busy():
            done, left = j.finished + len(j.failed), j.left()
            short.append(f"Finding faces {min(done + 1, done + left)} of {done + left}")
            tips.append(faces_line(j))
        if j.failed:
            why = j.failed[-1][1]
            tips.append(f"Faces: {len(j.failed)} file{'s' if len(j.failed) != 1 else ''} couldn't be read (the last: {why})")
        failed |= {f"faces:{key}" for key, _ in j.failed}
    return short, tips, failed


class Activity(QtWidgets.QWidget):
    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.engine_short, self.engine_tips, self.failed = [], [], set()
        self.seen = None  # the failed keys there when last seen (None: not yet read: none count as new)
        self.angle = 0
        self.text = ""
        self.new_failures = 0
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.fontMetrics().height() + 4)
        self.spin = QtCore.QTimer(self, interval=TURN_MS)
        self.spin.timeout.connect(self.turn)
        self.watch = QtCore.QTimer(self, interval=500)
        self.watch.timeout.connect(self.refresh)
        self.watch.start()
        self.hide()

    def follow(self, st):
        self.engine_short, self.engine_tips, self.failed = parts_of(st)
        if self.seen is None:
            # Failures from before the shell came are not news: the engine's jobs', and the
            # files it could not read for faces (faces.Jobs has them from this same status).
            self.seen = set(self.failed) | shell_parts(self.shell)[2]
        self.refresh()

    def refresh(self):
        s_short, s_tips, s_failed = shell_parts(self.shell)
        short, tips = self.engine_short + s_short, self.engine_tips + s_tips
        self.new_failures = len((self.failed | s_failed) - (self.seen or set()))
        busy = bool(short)
        if self.new_failures:
            short = short + [f"{self.new_failures} failed"]
            tips = tips + [f"{self.new_failures} job{'s' if self.new_failures != 1 else ''} failed: click to see them"]
        text = " · ".join(short)
        if not text:
            self.spin.stop()
            self.hide()
            self.text = ""
            return
        if text != self.text:
            self.text = text
            self.setToolTip("\n".join(tips) + "\nClick for the jobs")
            self.setFixedWidth(self.height() + 8 + self.fontMetrics().horizontalAdvance(text) + 8)
            self.update()
        if busy and not self.spin.isActive():
            self.spin.start()
        elif not busy:
            self.spin.stop()
        self.show()

    def turn(self):
        self.angle = (self.angle + 30) % 360
        self.update()

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.seen = self.failed | shell_parts(self.shell)[2]
            self.refresh()
            open_jobs(self.shell)

    def paintEvent(self, _e):
        t = self.shell.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        d = self.height() - 4
        r = QtCore.QRectF(3, 2, d - 2, d - 2)
        if self.spin.isActive():
            pen = QtGui.QPen(t.color("progress"), max(2.0, d / 7))
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(r, -self.angle * 16, 270 * 16)
        elif self.new_failures:
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("meter_over"))
            p.drawEllipse(r.adjusted(2, 2, -2, -2))
        p.setPen(t.color("warn") if self.spin.isActive() else t.color("meter_over") if self.new_failures else t.color("text"))
        p.drawText(QtCore.QRectF(d + 8, 0, self.width() - d - 8, self.height()),
                   int(QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft), self.text)


def open_jobs(shell):
    """The jobs pop-up, above the indicator (jobs.py)."""
    from editbrain_shell import jobs
    jobs.open_popup(shell)


def indicator(shell):
    """The first window's indicator, made the first time."""
    a = getattr(shell, "_activity", None)
    if a is None and shell.windows:
        a = shell._activity = Activity(shell)
        shell.windows[0].statusBar().addPermanentWidget(a)
    return a


def follow(shell, st):
    if not shell.windows:
        return
    a = indicator(shell)
    if a is not None:
        a.follow(st)
