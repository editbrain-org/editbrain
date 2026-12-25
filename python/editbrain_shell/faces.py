"""Faces in the shell: what the engine found shown, and the engine asked to find more.

The engine finds faces (FindFaces: crates/engine/src/faces.rs, docs/faces.md): it queues
the files, runs the face worker, keeps each file's faces in its library
(faces/<media id>.json), gives each face one of the project's people, and keeps what is
still to read across a restart. It reads them too: who is in view between two moments,
on camera or off (GetInView), a person's small picture and their bigger one
(GetPersonPicture, MakePersonPicture). Here are the commands that ask it (the Media
tab's Find faces and Find faces in all not done, the Characters panel's Find faces in
every take) and `Jobs`, which tells the panels how far the engine has got from the
status the shell receives."""

import os
import time

from PySide6 import QtCore

from editbrain import runtime
from editbrain import text as TX

from .actions import action

ON_INGEST = "faces.on_ingest"  # preference, honored by the engine: find faces in each file as its ingest is done
WORKERS = "faces.workers"  # preference, honored by the engine: how many files are read for faces at once
PEOPLE_TARGET = 0x7EA0_0000_0001  # the project's people: a view value of a number of the interface's own
PEOPLE_KEY = "editbrain.people"
ASKED_MS = 1000  # after asking the engine for faces, its progress is looked at once, whatever status told


def home():
    return os.environ.get("EDITBRAIN_FACES") or os.path.join(runtime.data_home(), "editbrain", "faces")


def ready():
    """Whether the face tools look set up on this machine (or are stood in for); else what
    to set up, in words. For what the panels offer: the engine decides when it is asked."""
    if os.environ.get("EDITBRAIN_FACES_WORKER"):
        return True, ""
    if not os.path.exists(runtime.venv_python(os.path.join(home(), "venv"))):
        return False, TX.tr("Finding faces needs its tools set up once: run scripts/faces_setup.sh (about 250 MB)")
    for m in ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx"):
        if not os.path.exists(os.path.join(home(), "models", m)):
            return False, TX.tr("Finding faces is missing its model {m}: run scripts/faces_setup.sh again", m=m)
    return True, ""


# The project's people.

def people(engine):
    """{"people": [{"id", "name", "centroid" (base64 float16), "n", "face": {"media", "i"}}], "next"}."""
    try:
        v = (engine.view(PEOPLE_TARGET).get(PEOPLE_TARGET, {}) or {}).get(PEOPLE_KEY)
    except Exception:  # noqa: BLE001
        v = None
    return v if isinstance(v, dict) and "people" in v else {"people": [], "next": 1}


def names(engine):
    return {p["id"]: p["name"] for p in people(engine)["people"]}


def rename(engine, pid, name):
    engine.set_person(pid, name)


def merge(engine, keep, gone):
    """Person `gone` is person `keep` (the People panel's Same person as): the engine
    gives their faces to `keep` in every file they were seen in and takes `gone` off the
    list."""
    engine.merge_people(keep, gone)


# Finding them: the engine's work, told here as it goes.

class Jobs(QtCore.QObject):
    """How far the engine has got finding faces, for the panels, the Project media tab and the
    status bar: fed each status the shell receives (`follow`), `changed` when it moves.
    Nothing is found here."""
    changed = QtCore.Signal()

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.progress = None  # status' faces as last received
        self.at = None  # what of it was last told
        self.finished = 0  # files read and given people since the batch began
        self.failed = []  # [(media key, why)] since the batch began
        self.naming = 0  # files read whose faces are being given people
        self.fast = False  # ingest is fast-tracked
        self.state = {}  # media key -> "finding" or "waiting", as the engine last listed them
        self.state_at = 0.0  # when it did (monotonic)
        self.found = set()  # the media keys seen to finish since the batch began
        self.said_at, self.said_end = 0.0, True  # the status bar told last (monotonic), and of the end

    @staticmethod
    def going(f):
        return bool(f.queued or f.running or f.listing or f.waiting)

    def listed(self):
        """Each file's state as the engine has it now (faces_jobs); nothing if it is gone."""
        try:
            return self.shell.engine.faces_jobs()
        except Exception:  # noqa: BLE001  (the engine going)
            return {"queued": [], "running": [], "naming": [], "failed": []}

    def asked(self):
        """The engine was just asked to find faces: the end is said even when the batch is
        over before any status tells of it (nothing to do, or a file read at once)."""
        self.said_end = False
        QtCore.QTimer.singleShot(ASKED_MS, self.look)

    def look(self):
        try:
            self.follow(self.shell.engine.status().faces, fast=self.fast, again=True)
        except Exception:  # noqa: BLE001  (the engine going)
            pass

    def follow(self, f, files=None, fast=False, again=False):
        """The engine's progress (status' faces). The files' own states are asked of the
        engine only as a batch ends and when one fails (`files`: a check's, in their
        place). `again`: told even if nothing moved."""
        self.fast = fast
        at = (f.queued, tuple(f.running), f.done, f.failed, f.skipped, f.waiting, f.listing)
        if at == self.at and not again:
            self.progress = f  # the time left moves on its own
            return
        was = self.busy()
        if not self.going(f) and (was or f.failed != len(self.failed)):
            asked = files is None
            files = files or self.listed()
            if asked and was and not files["naming"]:
                # The end: the last file's people may have been given since this status.
                try:
                    f = self.shell.engine.status().faces
                except Exception:  # noqa: BLE001
                    pass
                at = (f.queued, tuple(f.running), f.done, f.failed, f.skipped, f.waiting, f.listing)
        if f.done < self.finished or (self.going(f) and not was):
            self.found.clear()  # a new batch
        if files is not None:
            self.naming = 0 if self.going(f) else len(files["naming"])
            self.failed = [(k, why) for k, why in files["failed"]]
        elif self.going(f):
            self.naming = 0
        if not f.failed:
            self.failed = []
        self.progress, self.at, self.finished = f, at, f.done
        if self.busy():
            self.said_end = False
        elif self.state:
            self.found |= set(self.state) - {k for k, _ in self.failed}
            self.state = {}
        self.changed.emit()

    def busy(self):
        f = self.progress
        return f is not None and (self.going(f) or self.naming > 0)

    def left(self):
        f = self.progress
        return int(f.queued) + len(f.running) + self.naming if f is not None else 0

    def seconds_left(self):
        """About how long the rest takes, as the engine reckons it; None until it can."""
        f = self.progress
        return f.seconds_left if f is not None and f.seconds_left > 0 else None

    @property
    def reading(self):
        """The names of the files being read now."""
        return list(self.progress.running) if self.progress is not None else []

    @property
    def current_name(self):
        return ", ".join(self.reading) or None

    @property
    def waiting_for_play(self):
        """Nothing is started: the picture moves, or a fast-tracked ingest holds."""
        return bool(self.progress is not None and self.progress.waiting)

    def waiting_words(self):
        try:
            playing = bool(self.shell.playing)
        except Exception:  # noqa: BLE001  (the shell going)
            playing = False
        return TX.tr("waiting for the fast-tracked ingest") if self.fast and not playing else TX.tr("waiting for play to stop")

    def states(self):
        """For the Project media tab's Faces column: ({media key: "finding" or "waiting"}, the keys
        found since the batch began). The engine is asked which files at most once a
        second, and only while it is finding."""
        if self.busy() and time.monotonic() - self.state_at >= 1.0:
            j = self.listed()
            now = {k: "waiting" for k in j["queued"]}
            now.update({k: "finding" for k in j["running"] + j["naming"]})
            self.found |= set(self.state) - set(now) - {k for k, _ in j["failed"]}
            self.state, self.state_at = now, time.monotonic()
        return self.state, self.found


def jobs(shell):
    j = getattr(shell, "face_jobs", None)
    if j is None:
        j = shell.face_jobs = Jobs(shell)
        j.changed.connect(lambda: say_progress(shell))
    return j


def follow(shell, status):
    """Each status the shell receives: the engine's progress finding faces."""
    jobs(shell).follow(status.faces, fast=status.ingest_fast_track)
    # How far a search that reads many takes has got (FindShots, FindReadings): (what, done, of), or None.
    shell.looking = (status.looking.what, status.looking.done, status.looking.total) if status.HasField("looking") else None


def say_progress(shell):
    """The status bar told how far: at most once a second while busy, and once at the end."""
    j = shell.face_jobs
    now = time.monotonic()
    if j.busy():
        if now - j.said_at < 1.0:
            return
        j.said_at = now
        done, n = j.finished + len(j.failed), j.left()
        left = j.seconds_left()
        shell.say(TX.tr("Finding faces: {done} of {total} files", done=f"{done:,}", total=f"{done + n:,}") + (f" · {j.waiting_words()}" if j.waiting_for_play else "")
                  + (" · " + TX.tr("{time} left", time=spoken(left)) if left and left >= 1 and not j.waiting_for_play else ""))
    elif not j.said_end:
        j.said_end = True
        if j.finished or j.failed:
            shell.say(TX.trn("Faces found in {files} file", "Faces found in {files} files", j.finished, files=f"{j.finished:,}")
                      + ("; " + TX.tr("{n} couldn't be read", n=len(j.failed)) if j.failed else ""))
        else:
            shell.say(TX.tr("Every picture file's faces are found"))


def spoken(secs):
    secs = int(secs)
    if secs >= 3600:
        return f"{secs // 3600} h {secs // 60 % 60} min"
    if secs >= 60:
        return f"{secs // 60} min"
    return f"{secs} s"


@action("media.find_faces", "Find faces…")
def find_faces(ctx, keys=None, again=False):
    """Find who is in the files chosen on the Project media tab (or `keys`), in the background, on
    this machine: two frames a second read, each face given a person (the project's
    people: name them in the People panel). Files read already are left unless `again`.
    Gives the engine's answer ({"queued": n, "libraries": []})."""
    if keys is None:
        from . import words as W
        keys = W.chosen_media(ctx)
    keys = list(keys)
    if not keys:
        raise RuntimeError(TX.tr("choose clips in a bin, or files on the Project media tab"))
    got = ctx.engine.find_faces(media=keys, again=again)
    jobs(ctx.shell).asked()
    n = got["queued"]
    ctx.shell.say(TX.trn("Finding faces in {n} file in the background", "Finding faces in {n} files in the background", n) if n else TX.tr("Their faces are being found already"))
    return got


def chosen_libraries(ctx):
    """The libraries an "all not done" acts on: the parts of the Project media tab's
    library, else of the open project's own. [part id]."""
    from . import project_media as PM
    return PM.parts(ctx)


@action("media.find_faces_not_done", "Find faces in all not done")
def find_faces_not_done(ctx):
    """Find who is in every picture file of the open project's libraries whose faces
    weren't found yet, in the background (FindFaces with neither media nor libraries);
    sound-only files are left out. Gives the engine's answer."""
    got = ctx.engine.find_faces()
    jobs(ctx.shell).asked()
    ctx.shell.say(TX.tr("Finding faces in every picture file not done, in the background"))
    return got


@action("people.find_all", "Find faces in every take")
def find_all(ctx, again=False):
    """Find who is in every picture file the project uses, in the background (those read
    already left unless `again`). Gives the engine's answer."""
    got = ctx.engine.find_faces(again=again)
    jobs(ctx.shell).asked()
    ctx.shell.say(TX.tr("Finding faces in every take, in the background"))
    return got
