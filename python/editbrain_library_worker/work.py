"""The library worker's work, apart from its window (so a check can run it): a private
engine, what a library has still to do, and the jobs done one after another (faces,
then transcription, then waveforms, then proxies: measured, running them
together saved nothing; docs/media-tool.md, The Work tab).

Each answer goes where editbrain keeps it, in the library: faces/<id>.json,
transcripts/<id>.json, peaks/<id>.peaks, the proxies. "To do" is always worked out from
what is there, so a stop, a crash or editbrain doing some of the same meanwhile only
means less to do next time."""

import collections
import os
import subprocess
import threading
import time

from editbrain import runtime
from editbrain import text as TX

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STAGES = ("faces", "transcribe", "waveforms", "proxies")
NAMES = {"faces": TX.tr_later("Find faces"), "transcribe": TX.tr_later("Transcribe"), "waveforms": TX.tr_later("Waveforms"), "proxies": TX.tr_later("Proxies")}


def program(name):
    """One of editbrain's own programs (a release's or a checkout's), else on the PATH."""
    return runtime.program(name)


def log_path():
    d = os.path.join(runtime.state_home(), "editbrain")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "library-worker.log")


def log(line):
    with open(log_path(), "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def editbrain_socket():
    """Where editbrain's own engine listens (a check names another)."""
    return os.environ.get("EDITBRAIN_LW_EDITOR_SOCKET") or runtime.users_socket()


def editbrain_open():
    """Whether editbrain is running: its engine answers on its socket. The worker and
    editbrain never work at once (editbrain does the same
    work itself): the worker refuses to start beside it, and steps aside when it
    starts."""
    try:
        s = runtime.connect(editbrain_socket())
    except OSError:
        return False
    try:
        s.close()
    except OSError:
        pass
    return True


REFUSED = TX.tr_later("Editbrain is open: the media tool's Work tab hands this work to it (it does it in the "
                      "background while you edit), or Bin ▸ Project media in editbrain.")


class Handover(threading.Thread):
    """The ticked work handed to editbrain's own engine, while editbrain is open: each
    kind sent as the one command editbrain's engine does it with (FindFaces, Transcribe,
    MakeWaveforms, MakeProxies with missing), all at once, its queues running side by
    side and held while the picture moves; then followed in its status until none is left.
    The same face as Runner (stage, done, total, now, failed, finished, stop()), so the
    window shows either. Stop cancels what is left there; Pause is editbrain's own (it
    holds this work while it plays)."""

    handed = True

    def __init__(self, lib_media, stages, on_change=None):
        super().__init__(daemon=True, name="handed to editbrain")
        self.media, self.stages = lib_media, list(stages)  # {stage: [MediaInfo]}
        self.on_change = on_change or (lambda: None)
        self.stage, self.done, self.total, self.now, self.failed = None, 0, 0, [], []
        self.paused, self.stopping, self.finished = False, False, False
        self.error = None
        self.keys = {s: [m.key for m in self.media.get(s, [])] for s in self.stages}

    def seconds_left(self):
        return None

    def stop(self):
        self.stopping = True

    def left(self, st, sent):
        """What is still to do of what was handed, by kind, from editbrain's status."""
        out = {}
        if "transcribe" in sent:
            mine = set(self.keys["transcribe"])
            out["transcribe"] = sum(1 for j in st.transcribing if j.key in mine and j.state in ("queued", "running"))
        if "faces" in sent:
            f = st.faces
            out["faces"] = int(f.queued) + len(f.running)
        if "waveforms" in sent:
            out["waveforms"] = int(st.waveforms.left)
        if "proxies" in sent:
            pm = st.proxy_maker
            out["proxies"] = len(pm.queued) + (1 if pm.making else 0)
        return out

    def run(self):
        from editbrain.client import Engine
        e = None
        sent = []
        try:
            e = Engine(editbrain_socket())
            for s in self.stages:
                keys = self.keys[s]
                if not keys:
                    continue
                if s == "faces":
                    e.find_faces(media=keys)
                elif s == "transcribe":
                    e.transcribe(media=keys)
                elif s == "waveforms":
                    e.make_waveforms(media=keys)
                elif s == "proxies":
                    e.make_proxies(media=keys, missing=True)
                sent.append(s)
                log(f"handed to editbrain: {NAMES[s]}, {len(keys)} files")
            self.total = sum(len(self.keys[s]) for s in sent)
            time.sleep(1.0)
            while not self.stopping:
                left = self.left(e.status(), sent)
                waiting = {s: n for s, n in left.items() if n}
                self.done = max(0, self.total - sum(min(n, len(self.keys[s])) for s, n in waiting.items()))
                self.stage = next(iter(waiting), None)
                self.now = [TX.tr("{stage}: {n} left", stage=TX.tr(NAMES[s]), n=f"{n:,}") for s, n in waiting.items()]
                self.on_change()
                if not waiting:
                    break
                time.sleep(2.0)
            if self.stopping:
                for s in sent:
                    keys = self.keys[s]
                    if s == "faces":
                        e.cancel_faces(keys)
                    elif s == "transcribe":
                        e.cancel_transcribe(keys)
                    elif s == "waveforms":
                        e.make_waveforms(cancel=True)
                    elif s == "proxies":
                        e.cancel_proxies(keys)
                log("handed work canceled in editbrain")
        except Exception as ex:  # noqa: BLE001  (editbrain closed: its engine went with the work)
            self.error = TX.tr("editbrain closed before it was done; Start again to do the rest here ({problem})", problem=ex)
            log(f"handed work: {ex}")
        finally:
            if e is not None:
                try:
                    e.close()
                except Exception:  # noqa: BLE001
                    pass
            self.finished = True
            self.on_change()


class PrivateEngine:
    """An engine of the worker's own (--library-only: no graphics card, no picture, its
    settings never saved): its own socket, no project open; the machine's settings,
    libraries and media locations as editbrain's. Stopped with the
    worker. EDITBRAIN_SOCKET names it, so editbrain's launcher never takes it for the
    user's own engine."""

    def __init__(self, socket=None, name=None):
        self.socket = socket or os.path.join(runtime.runtime_dir(), "editbrain", "library-worker.sock")
        self.name = name or TX.tr("The library worker")
        self.proc = None

    def start(self, timeout=60.0):
        from editbrain.client import Engine
        try:  # one worker at a time: another's engine answers here
            e = Engine(self.socket)
            e.close()
            raise RuntimeError(TX.tr("{name} is running already", name=self.name))
        except (OSError, ConnectionError):
            pass
        exe = program("editbrain-engine")
        if not exe:
            raise RuntimeError(TX.tr("editbrain's engine isn't built: no editbrain-engine"))
        os.makedirs(os.path.dirname(self.socket), exist_ok=True)
        env = dict(os.environ, EDITBRAIN_SOCKET=self.socket)
        logf = open(os.path.join(os.path.dirname(log_path()), "library-worker-engine.log"), "a")
        self.proc = subprocess.Popen([exe, "--library-only"], env=env, stdout=logf, stderr=subprocess.STDOUT, cwd=ROOT)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(TX.tr("its engine stopped as it started (see {name})", name=logf.name))
            try:
                return Engine(self.socket)
            except (OSError, ConnectionError):
                time.sleep(0.2)
        raise RuntimeError(TX.tr("its engine didn't start in a minute"))

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        # Its socket goes with it (an engine told to end leaves the file behind).
        if self.proc is not None:
            for f in (self.socket, self.socket + ".viewer"):
                try:
                    os.remove(f)
                except OSError:
                    pass
        self.proc = None


def libraries(engine):
    """The libraries this machine knows, each with its parts: [{"id", "name", "parts":
    [{"id", "path", "online"}], "media"}], by name."""
    out = {}
    for x in engine.libraries():
        whole = x.get("library") or x["id"]
        lib = out.setdefault(whole, {"id": whole, "name": None, "parts": [], "media": 0})
        lib["parts"].append({"id": x["id"], "path": x["path"], "online": x.get("online", True)})
        lib["media"] += x.get("media") or 0
        if lib["name"] is None or x.get("part", 1) == 1:
            lib["name"] = (x.get("project") or {}).get("name") or os.path.basename(x["path"].rstrip("/\\"))
    return sorted(out.values(), key=lambda l: l["name"].lower())


def todo(engine, lib):
    """What the library has still to do: {stage: [media info]} and {stage: done count};
    faces leave sound-only files out, waveforms picture-only ones, proxies sound-only."""
    media = []
    for part in lib["parts"]:
        try:
            media += engine.list_media(part["id"])
        except Exception:  # noqa: BLE001  (a part offline: its files left for another time)
            pass
    want = {
        "faces": lambda m: m.width, "transcribe": lambda m: m.audio_tracks,
        "waveforms": lambda m: m.audio_tracks, "proxies": lambda m: m.width,
    }
    done = {"faces": lambda m: m.faces_found, "transcribe": lambda m: m.transcribed,
            "waveforms": lambda m: m.peaks_made, "proxies": lambda m: m.proxies_made}
    left = {s: [m for m in media if want[s](m) and not done[s](m)] for s in STAGES}
    made = {s: sum(1 for m in media if want[s](m) and done[s](m)) for s in STAGES}
    return left, made


class Runner(threading.Thread):
    """The ticked jobs, one after another, on a library. `stage`, `done`, `total`,
    `now` (names being worked on) and `failed` say how far; `paused` holds it (nothing new
    started), `stop()` ends it once what is being worked on is done. `on_change` is
    called (from this thread) as it goes."""

    def __init__(self, engine_path, lib, stages, workers=6, on_change=None):
        super().__init__(daemon=True, name="library worker")
        self.engine_path, self.lib, self.stages, self.workers = engine_path, lib, list(stages), max(1, workers)
        self.on_change = on_change or (lambda: None)
        self.stage, self.done, self.total, self.now, self.failed = None, 0, 0, [], []
        self.paused, self.stopping, self.finished = False, False, False
        self.stage_started, self.paused_for = 0.0, 0.0
        self.lock = threading.Lock()
        self.error = None

    def stop(self):
        self.stopping = True
        self.paused = False

    def seconds_left(self):
        if self.done < 3 or not self.stage_started:
            return None
        spent = time.monotonic() - self.stage_started - self.paused_for
        return spent / self.done * (self.total - self.done)

    def hold(self):
        """While paused, wait (time paused left out of the time left); False to stop."""
        t0 = None
        while self.paused and not self.stopping:
            t0 = t0 or time.monotonic()
            time.sleep(0.2)
        if t0:
            self.paused_for += time.monotonic() - t0
        return not self.stopping

    def fail(self, m, why):
        with self.lock:
            self.failed.append((self.stage, os.path.basename(m.path), why))
        log(f"{NAMES[self.stage]}: {m.path}: {why}")

    def run(self):
        from editbrain.client import Engine
        e = Engine(self.engine_path)
        log(f"started on {self.lib['name']}: {', '.join(NAMES[s] for s in self.stages)}")
        try:
            for stage in self.stages:
                if self.stopping:
                    break
                left, _ = todo(e, self.lib)
                self.stage, self.done, self.total, self.now = stage, 0, len(left[stage]), []
                self.stage_started, self.paused_for = time.monotonic(), 0.0
                self.on_change()
                if left[stage]:
                    getattr(self, "run_" + stage)(e, left[stage])
            log(f"{'stopped' if self.stopping else 'done'} on {self.lib['name']}: {len(self.failed)} failed")
        except Exception as ex:  # noqa: BLE001
            self.error = str(ex)
            log(f"stopped: {ex}")
        finally:
            self.finished = True
            try:
                e.close()
            except Exception:  # noqa: BLE001
                pass
            self.on_change()

    # Faces: the engine's finder (FindFaces), fed as many files as are read at once, so
    # Pause and Stop hold it between files and what is being read is finished. With no
    # project open the engine leaves the faces in the library without people.

    def run_faces(self, e, media):
        queue = list(media)
        names = {m.key: m for m in media}
        running = set()
        while True:
            new = []
            while queue and len(running) + len(new) < self.workers and not self.paused and not self.stopping:
                new.append(queue.pop(0).key)
            if new:
                e.find_faces(media=new, workers=self.workers)
                running.update(new)
            with self.lock:
                self.now = [os.path.basename(names[k].path) for k in sorted(running)]
            if not running and (not queue or self.stopping):
                return
            self.on_change()
            time.sleep(0.2)
            jobs = e.faces_jobs()
            going = set(jobs["queued"]) | set(jobs["running"]) | set(jobs["naming"])
            why = {k: w for k, w in jobs["failed"]}
            for k in sorted(running - going):
                running.discard(k)
                m = names[k]
                if k in why:
                    self.fail(m, why[k])
                elif not any(x.faces_found for x in e.list_media(k.rpartition("#")[0], ids=[m.id])):
                    # Not there, and the engine's list no longer says why: said, never passed as done.
                    self.fail(m, TX.tr("its faces weren't found"))
                self.done += 1
            if self.paused:
                self.hold()

    # Transcription: the engine's queue (the models loaded once), fed a file or two at a
    # time so Pause and Stop hold it between files.

    def run_transcribe(self, e, media):
        queue = list(media)
        names = {m.key: m for m in media}
        running = set()
        while True:
            while queue and len(running) < 2 and not self.paused and not self.stopping:
                m = queue.pop(0)
                e.transcribe([m.key])
                running.add(m.key)
            if not running and (not queue or self.stopping):
                return
            time.sleep(0.5)
            jobs = {j.key: j for j in e.status().transcribing if j.key in running}
            for k in list(running):
                j = jobs.get(k)
                if j is None or j.state in ("done", "failed", "cancelled"):
                    running.discard(k)
                    self.done += 1
                    if j is not None and j.state == "failed":
                        self.fail(names[k], j.note)
                    elif (j is None or j.state == "cancelled") and not self.stopping:
                        # Not made, and not by this worker's stopping: said, never passed as done.
                        self.fail(names[k], TX.tr("its transcribing was canceled") if j is not None else TX.tr("its transcribing job was lost (cleared from the engine's list)"))
            self.now = [os.path.basename(names[k].path) for k in running]
            if self.paused:
                self.hold()
            self.on_change()

    # Waveforms: editbrain's ingest tool, a few files at a call.

    def run_waveforms(self, e, media):
        exe = program("editbrain-ingest")
        if not exe:
            raise RuntimeError(TX.tr("editbrain's ingest tool isn't built: no editbrain-ingest"))
        paths = {p["id"]: p["path"] for p in self.lib["parts"]}
        by_part = {}
        for m in media:
            by_part.setdefault(m.key.rpartition("#")[0], []).append(m)
        for part, ms in by_part.items():
            for i in range(0, len(ms), 8):
                if not self.hold():
                    return
                batch = ms[i:i + 8]
                self.now = [os.path.basename(m.path) for m in batch]
                self.on_change()
                r = subprocess.run([exe, "--library", paths[part], "peaks"] + [str(m.id) for m in batch], capture_output=True, text=True)
                if r.returncode != 0:
                    why = (r.stderr or r.stdout).strip().splitlines()[-1:] or [TX.tr("the ingest tool failed")]
                    for m in batch:
                        self.fail(m, why[0])
                self.done += len(batch)
                self.on_change()

    # Proxies: the engine's proxy maker, as the library's proxy settings say, a few files
    # at a time.

    def run_proxies(self, e, media):
        for i in range(0, len(media), 4):
            if not self.hold():
                return
            batch = media[i:i + 4]
            self.now = [os.path.basename(m.path) for m in batch]
            self.on_change()
            seen = collections.Counter(e.status().proxy_maker.errors)  # the same words twice are two failures
            e.make_proxies(media=[m.key for m in batch], missing=True)
            time.sleep(0.3)
            while not self.stopping:
                pm = e.status().proxy_maker
                if not pm.queued and not pm.making:
                    break
                time.sleep(0.5)
            if self.stopping:
                return  # the batch cut short: not counted as done
            for err in (collections.Counter(e.status().proxy_maker.errors) - seen).elements():
                key, _, why = err.partition(": ")
                m = next((m for m in batch if m.key == key), None)
                if m is not None:
                    self.fail(m, why)
            self.done += len(batch)
            self.on_change()
