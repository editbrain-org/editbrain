"""Engine requests sent aside: asked on a thread and a connection of their own, the
answer handed to the shell's thread when it comes, so the shell carries on meanwhile.
The busy notice is the shell's own thread waiting on the engine (waits.py ranks where);
what only fills in a panel (a band on the timeline, rows under a card) is asked here.

    self.aside = Aside(engine, self)
    self.aside.ask("bar", lambda e: e.render_bar(seq), self.got_bar)

`done` is called on the shell's thread with the answer, or the exception the request
raised. Asked again for the same key before the answer came, only the newest is sent
and answered: a panel that reads at every edit is never handed an older reading after a
newer one. An engine with no socket (a check's stand-in) is asked at once, as before."""

import queue
import threading

from PySide6 import QtCore

IDLE_S = 30  # asked nothing this long, the thread and its connection go (started again when asked)


class Aside(QtCore.QObject):
    answered = QtCore.Signal(object, object, object)

    def __init__(self, engine, parent=None, name="editbrain-aside"):
        super().__init__(parent)
        self.engine, self.name = engine, name
        self.path = getattr(engine, "path", None) if isinstance(getattr(engine, "path", None), str) else None
        self.newest = {}  # key: the number of its newest ask
        self.waiting = set()  # keys asked for and not answered yet
        self.jobs = queue.Queue()
        self.thread = None
        self.lock = threading.Lock()
        self.answered.connect(self._answered)

    def ask(self, key, fn, done):
        """fn(engine) on the aside thread, then done(answer) on the shell's thread."""
        n = self.newest.get(key, 0) + 1
        self.newest[key] = n
        self.waiting.add(key)
        if self.path is None:
            try:
                got = fn(self.engine)
            except Exception as ex:  # noqa: BLE001  (handed to done, as from the thread)
                got = ex
            self.waiting.discard(key)
            done(got)
            return
        with self.lock:
            self.jobs.put((key, n, fn, done))
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name=self.name)
                self.thread.start()

    def pending(self, key):
        """Asked for `key` and not answered yet."""
        return key in self.waiting

    def _run(self):
        engine = None
        while True:
            try:
                key, n, fn, done = self.jobs.get(timeout=IDLE_S)
            except queue.Empty:
                with self.lock:
                    if self.jobs.empty():
                        self.thread = None
                        break
                continue
            if key is None:
                break
            if self.newest.get(key) != n:
                continue  # asked again since: the newer one is in the queue
            try:
                if engine is None:
                    from editbrain.client import Engine
                    engine = Engine(self.path)
                got = fn(engine)
            except Exception as ex:  # noqa: BLE001  (handed to done)
                got = ex
                engine = None  # connected afresh for the next: this one may be broken
            try:
                self.answered.emit(key, n, (done, got))
            except RuntimeError:  # the panel it was for has gone
                break
        if engine is not None:
            engine.close()

    def _answered(self, key, n, pair):
        if self.newest.get(key) != n:
            return  # asked again since: the newer answer is the one shown
        self.waiting.discard(key)
        done, got = pair
        done(got)

    def close(self):
        """The thread let go of (its panel closing)."""
        with self.lock:
            if self.thread is not None:
                self.jobs.put((None, 0, None, None))
