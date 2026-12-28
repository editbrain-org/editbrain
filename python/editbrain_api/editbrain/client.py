"""Python client for the editbrain engine socket.

    import sys; sys.path.insert(0, "python/editbrain_api")
    from editbrain.client import Engine
    e = Engine()                 # $XDG_RUNTIME_DIR/editbrain/engine.sock
    e.play(); e.status().frame

Every engine setting and action is a method here. Wire format: 4-byte little-endian
length, then a protobuf ClientMessage; one ServerMessage comes back per message.

The state stream (every change, whoever made it) comes on a connection of its own:

    for ev in e.subscribe():     # or subscribe(topics=["project"], positions_hz=30)
        print(ev.WhichOneof("kind"))
"""

import array
import json
import os
import socket
import struct
import threading
import time
import queue

from editbrain import text as TX
from editbrain.v1 import commands_pb2 as cmd
from editbrain.v1 import control_pb2 as ctl
from editbrain.v1 import state_pb2 as st
from editbrain.v1 import stream_pb2 as stream
from editbrain.v1 import wire_pb2 as wire
from editbrain import runtime
from editbrain.runtime import default_socket  # noqa: F401  (imported from here by others)

FIT = {"fit": ctl.FIT, "fill": ctl.FILL, "1:1": ctl.ONE_TO_ONE}
TRACK_KIND = {"video": cmd.TRACK_KIND_VIDEO, "audio": cmd.TRACK_KIND_AUDIO, "caption": cmd.TRACK_KIND_CAPTION}
# Timeline time is in flicks: 1/705,600,000 of a second.
FLICKS_PER_SECOND = 705_600_000
FLICKS_PER_SAMPLE = FLICKS_PER_SECOND // 48_000


def media_key(library, media_id):
    """How a timeline item names media: a clip in an ingest library, the library by its
    id or its folder (the engine keeps it by id). The media list and ingest replies give
    each file's key ready made."""
    return f"{library}#{media_id}"


def frame_flicks(rate=(24000, 1001)):
    """Flicks in one frame at rate (num, den)."""
    return FLICKS_PER_SECOND * rate[1] // rate[0]


SPACE = {"half": ctl.HALF, "full": ctl.FULL, None: ctl.WORKING_SPACE_UNSPECIFIED}


class EngineError(RuntimeError):
    """What the engine said went wrong. `english` is the message as the engine writes it,
    the same whatever the language: what a script reads, and what str() gives one.
    `shown` is the message in the engine's language, for a person; str() gives it in a
    program that has set its language (text.set_language), as the interface has."""

    def __init__(self, english="", shown=None):
        super().__init__(english)
        self.english = str(english)
        self.shown = shown or self.english

    def __str__(self):
        return self.shown if TX.chosen() else self.english


class Refused(EngineError):
    """A sync rule would not make the edit; nothing was changed. The message says why
    and what else could be done."""




def _read_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EngineError("engine closed the connection")  # not text
        buf += chunk
    return bytes(buf)


class Stream:
    """The engine's state stream on a connection of its own. Events are read on a
    background thread into a queue: get() takes the next (None after timeout), and
    iterating yields them until close(). Each is an editbrain.v1.Event: status,
    transport, project, command or resync. It returns once the engine has subscribed it
    (the state as it is, the first events, has come, whatever the topics), so no change
    made after is missed."""

    def __init__(self, path, topics=(), positions_hz=0.0, timeout=10.0):
        self.sock = runtime.connect(path)
        sub = stream.Subscribe(topics=list(topics), positions_hz=positions_hz)
        data = wire.ClientMessage(subscribe=sub).SerializeToString()
        self.sock.sendall(struct.pack("<I", len(data)) + data)
        self.events = queue.Queue()
        self.closed = False
        self.subscribed = threading.Event()
        threading.Thread(target=self._read, daemon=True, name="editbrain-stream").start()
        if not self.subscribed.wait(timeout):
            self.close()
            raise EngineError(f"the engine didn't subscribe the stream within {timeout} s")  # not text

    def _read(self):
        try:
            while True:
                n = struct.unpack("<I", _read_exact(self.sock, 4))[0]
                out = wire.ServerMessage()
                out.ParseFromString(_read_exact(self.sock, n))
                self.events.put(out.event)
                self.subscribed.set()
        except (EngineError, OSError):
            pass
        self.events.put(None)
        self.subscribed.set()

    def get(self, timeout=None):
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            return None

    def __iter__(self):
        while (ev := self.events.get()) is not None:
            yield ev

    def close(self):
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


def _monitor(m):
    return {None: ctl.MONITOR_ACTIVE, "active": ctl.MONITOR_ACTIVE, "record": ctl.RECORD, "source": ctl.SOURCE}[m]


def _format(size=None, rate=None, aspect=None, fit=None, color=None):
    f = cmd.SequenceFormat()
    if size:
        f.width, f.height = size
    if rate:
        f.rate_num, f.rate_den = rate
    if aspect:
        f.aspect_num, f.aspect_den = aspect
    if fit:
        f.fit = fit
    if color:
        f.color = color
    return f


class Engine:
    def __init__(self, path=None):
        self.path = path or default_socket()
        self.sock = runtime.connect(self.path)
        self.next_id = 1
        self._client = None
        # One request and its answer at a time on this connection: threads that share an
        # Engine (the Assistant's preview waits on one) would otherwise read each other's
        # answers (a corrupt message, then a hang).
        self._lock = threading.Lock()

    def subscribe(self, topics=(), positions_hz=0.0):
        """The state stream: topics from "status", "transport", "project", "commands",
        "view", "preferences", "media" (empty for all); positions_hz also sends the playhead that often while it moves."""
        return Stream(self.path, topics, positions_hz)

    @property
    def client(self):
        """This connection's number, as the stream's command events give it."""
        if self._client is None:
            self._client = self.query(ping=ctl.Ping()).client
        return self._client

    def close(self):
        self.sock.close()

    def _exchange(self, msg):
        data = msg.SerializeToString()
        with self._lock:
            self.sock.sendall(struct.pack("<I", len(data)) + data)
            n = struct.unpack("<I", self._recv(4))[0]
            body = self._recv(n)
        out = wire.ServerMessage()
        out.ParseFromString(body)
        return out

    def _recv(self, n):
        return _read_exact(self.sock, n)

    def command(self, **kind):
        """Send one command, e.g. command(play=cmd.Play()). Raises on failure."""
        c = cmd.Command(id=self.next_id, **kind)
        self.next_id += 1
        r = self._exchange(wire.ClientMessage(command=c)).reply
        if not r.ok:
            raise (Refused if r.refused else EngineError)(r.error, r.error_shown)
        return r

    def query(self, **kind):
        q = ctl.Query(id=self.next_id, **kind)
        self.next_id += 1
        r = self._exchange(wire.ClientMessage(query=q)).query_reply
        if r.error:
            raise EngineError(r.error, r.error_shown)
        return getattr(r, r.WhichOneof("kind"))

    # Session

    def open_session(self, rate, size, layers, audio=(), workers=0, slice_threads=0, cache_mb=0, urgent_threads=0):
        """rate: (num, den); size: (w, h); layers: [(library, media_id, at_frame, fit)];
        audio: [(path, track, at_sample, gain, pan)]."""
        o = ctl.OpenSession(rate_num=rate[0], rate_den=rate[1], width=size[0], height=size[1],
                            decode=ctl.DecodeSettings(workers=workers, slice_threads=slice_threads, cache_mb=cache_mb,
                                                      urgent_threads=urgent_threads))
        for lib, mid, at, fit in layers:
            o.layers.add(library=str(lib), media_id=mid, at_frame=at, fit=FIT[fit])
        for path, track, at, gain, pan in audio:
            o.audio.add(path=str(path), track=track, at_sample=at, gain=gain, pan=pan)
        return self.command(open_session=o)

    def play_sequence(self, sequence, size=(0, 0), workers=0, slice_threads=0, cache_mb=0, urgent_threads=0, start_at=0):
        """Open a session that plays a sequence of the open project and follows its edits.
        size (0, 0) is 1920x1080. A video track's "editbrain.fit" property ("fit", "fill",
        "1:1") places it; an audio track's "editbrain.gain" and "editbrain.pan" mix it."""
        o = ctl.OpenSession(sequence=sequence, width=size[0], height=size[1], start_at=start_at,
                            decode=ctl.DecodeSettings(workers=workers, slice_threads=slice_threads, cache_mb=cache_mb,
                                                      urgent_threads=urgent_threads))
        return self.command(open_session=o)

    def play_clip(self, clip, size=(0, 0), workers=0, slice_threads=0, cache_mb=0, urgent_threads=0, start_at=0):
        """Open a session that plays a clip of the open project, as the source monitor
        does: all its tracks, at its picture's rate, parked on the frame at `start_at` (flicks
        in the clip's time; its first frame by default)."""
        o = ctl.OpenSession(clip=clip, width=size[0], height=size[1], start_at=start_at,
                            decode=ctl.DecodeSettings(workers=workers, slice_threads=slice_threads, cache_mb=cache_mb,
                                                      urgent_threads=urgent_threads))
        return self.command(open_session=o)

    def list_media(self, library, ids=None, as_kept=False):
        """The media in a library (by id or folder): all of it, or only `ids` (media ids in
        its catalog), which answers at once however big the library is. Each file is
        looked for, so its path is where it is now: for a whole library that lists every
        folder its media is in, which on shared storage can take minutes and slows
        everything else read from there. `as_kept` answers from the catalog alone, each
        path as the library keeps it: for what is known of the media, not where it is."""
        return list(self.query(list_media=ctl.ListMedia(library=str(library), ids=[int(i) for i in ids or ()], as_kept=bool(as_kept))).media)

    def media_info(self, key):
        """One media file's MediaInfo by its key ("<library>#<id>"), or None."""
        lib, _, mid = str(key).rpartition("#")
        if not lib or not mid.isdigit():
            return None
        return next(iter(self.list_media(lib, ids=[int(mid)])), None)

    # Transport

    def play(self, num=1, den=1):
        return self.command(set_rate=cmd.SetRate(num=num, den=den))

    def pause(self):
        return self.command(pause=cmd.Pause())

    def shuttle(self, direction):
        """1 = L, -1 = J, 0 = K."""
        return self.command(shuttle=ctl.Shuttle(direction=direction))

    # Viewer keys

    def key_bindings(self):
        """{key: action name}, e.g. {"l": "SHUTTLE_FORWARD", ...}."""
        r = self.query(key_bindings=ctl.GetKeyBindings())
        return {b.key: ctl.KeyAction.Name(b.action) for b in r.bindings}

    def set_key_bindings(self, bindings, replace_all=False, reset_to_defaults=False, save_as_default=False):
        """bindings: {key: action name or None to unbind}. Keys like "l", "shift+l", "ctrl+space"."""
        kb = [ctl.KeyBinding(key=k, action=ctl.KeyAction.Value(a) if a else ctl.KEY_ACTION_NONE) for k, a in bindings.items()]
        return self.command(set_key_bindings=ctl.SetKeyBindings(
            bindings=kb, replace_all=replace_all, reset_to_defaults=reset_to_defaults, save_as_default=save_as_default))

    def key_input(self, action, key, pressed=True, repeat=False):
        """A key of this client's window for a transport action ("SHUTTLE_FORWARD"...),
        pressed or let go, played as the engine plays its own window's keys: hold STOP
        and tap a shuttle key for a frame, keep it down (repeating) for slow play."""
        return self.command(key_input=ctl.KeyInput(action=ctl.KeyAction.Value(action) if action else 0, key=key,
                                                   pressed=pressed, repeat=repeat))

    def seek_frame(self, frame):
        return self.command(seek_frame=ctl.SeekFrame(frame=frame))

    def scrub_to(self, frame):
        return self.command(scrub_to=ctl.ScrubTo(frame=frame))

    def step(self, frames):
        return self.command(step=cmd.Step(frames=frames))

    # Picture and sound

    def set_proxy(self, mode=None, rest_ms=None, shown_at=None, show_originals=None, toggle_originals=False,
                  save_as_default=False, copy_mb_s=None):
        """mode: "auto" (smallest proxy covering each layer on screen, originals once
        parked rest_ms; but proxies, parked too, for the layers that would take more
        of this machine than its budget: status().proxy_budget), "proxies" (wherever
        made, parked too), "originals" (or "off"), or a kind ("half", "quarter-sq")
        wherever made. rest_ms negative stays on proxies when parked. shown_at: (w, h)
        the canvas is shown at, (0, 0) for the viewer's size. show_originals: parked,
        originals in place of proxies whatever the mode. save_as_default keeps the mode
        as this machine's. copy_mb_s: the copy speed to the GPU the budget assumes (0
        forgets the measured one). None keeps a setting."""
        p = ctl.SetProxy(toggle_originals=toggle_originals, save_as_default=save_as_default)
        if mode is not None:
            p.mode = mode
        if rest_ms is not None:
            p.rest_ms = rest_ms
        if shown_at is not None:
            p.shown_width, p.shown_height = shown_at
        if show_originals is not None:
            p.show_originals = show_originals
        if copy_mb_s is not None:
            p.copy_mb_s = copy_mb_s
        return self.command(set_proxy=p)

    def make_waveforms(self, media=(), project=False, cancel=False):
        """Make the waveforms (sound peaks) these media keys are missing, in the background,
        held while the picture moves; project also the open project's files with sound.
        Files with peaks already are left out. cancel drops what is queued instead.
        Returns {"queued": n} (or {"cancelled": n}); status().waveforms says how far."""
        return json.loads(self.command(make_waveforms=ctl.MakeWaveforms(media=list(media), project=project, cancel=cancel)).result_json or "{}")

    def make_proxies(self, media=(), specs=(), advised=False, sequence=0, bin=0, missing=False, project=False):
        """Make proxies in the background: media keys "<library>#<id>", kinds ("half",
        "quarter-sq"; none: the size forced, else half). advised also makes what
        proxy_advice() says; sequence and bin also the picture media of a sequence or of a
        bin's clips; project also the open project's picture files (as project_media()
        lists them); missing only what isn't made whole yet of each kind."""
        return self.command(make_proxies=ctl.MakeProxies(media=list(media), specs=list(specs), advised=advised, sequence=sequence, bin=bin, missing=missing, project=project))

    def cancel_proxies(self, media=()):
        """Drop queued proxy making for these media keys (all if none)."""
        return self.command(cancel_proxies=ctl.CancelProxies(media=list(media)))

    def set_proxy_making(self, pause_while_playing=None, threads=None):
        m = ctl.SetProxyMaking()
        if pause_while_playing is not None:
            m.pause_while_playing = pause_while_playing
        if threads is not None:
            m.threads = threads
        return self.command(set_proxy_making=m)

    def proxy_advice(self):
        """Which proxies the session's layers need on this machine, per layer."""
        return self.query(proxy_advice=ctl.GetProxyAdvice())

    def set_sound_joins(self, fade_ms=None, save_as_default=False):
        """fade_ms: crossfade at every sound join of a sequence, 0 to 100 (default 3);
        0 cuts straight."""
        j = ctl.SetSoundJoins(save_as_default=save_as_default)
        if fade_ms is not None:
            j.fade_ms = fade_ms
        return self.command(set_sound_joins=j)

    def set_shuttle(self, caps=None, proxies=None, save_as_default=False):
        """caps: {min_height: pictures_per_second} replaces the shuttle caps ({} for none);
        proxies: fast shuttle shows proxies even where they do not cover the screen."""
        sh = ctl.SetShuttle(save_as_default=save_as_default)
        if caps is not None:
            sh.set_caps = True
            for h, fps in caps.items():
                sh.caps.add(min_height=h, pictures_per_second=fps)
        if proxies is not None:
            sh.proxies = proxies
        return self.command(set_shuttle=sh)

    def set_working_space(self, space, save_as_default=False):
        return self.command(set_working_space=ctl.SetWorkingSpace(space=SPACE[space], save_as_default=save_as_default))

    def set_placement(self, layer, fit):
        return self.command(set_placement=ctl.SetPlacement(layer=layer, fit=FIT[fit]))

    def viewer(self, open=True, width=0, height=0, full_screen=False, screen=""):
        """The engine's own window, which shows the record monitor: open or closed, its
        size (0 keeps it), full screen, and the screen to show it on by name
        (status().viewer.screens)."""
        return self.command(set_viewer=ctl.SetViewer(open=open, width=width, height=height, full_screen=full_screen, screen=screen))

    def show_in(self, window, monitor=None, window_stays=False):
        """Present a monitor's picture ("source" or "record"; the active one if None)
        into a window this client owns, by its X11 id (Qt's winId()), paced to its
        screen; 0 lets it go. Giving one is answered at once: status().viewer.window
        says once the picture is in it, viewer.window_lost if it could not be. Letting go, window_stays says the window is kept (hidden,
        say): the answer comes at once rather than once the engine's swapchain is gone,
        so the window must not be destroyed on it."""
        m = _monitor(monitor)
        if window:
            return self.command(set_viewer=ctl.SetViewer(window=window, monitor=m))
        return self.command(set_viewer=ctl.SetViewer(open=False, monitor=m, window_stays=window_stays))

    def set_monitor(self, monitor):
        """Make "source" or "record" the active monitor: playback commands and status
        are then its. The other stops where it is."""
        return self.command(set_monitor=ctl.SetMonitor(monitor=_monitor(monitor)))

    def close_session(self):
        """Empty the active monitor: nothing shown or heard, as before anything was loaded."""
        return self.command(close_session=ctl.CloseSession())

    def set_gang(self, on=True):
        """Gang the monitors: the active one's playhead moves the other's by the same
        time, playing in step, unheard. Let go when either loads something else."""
        return self.command(set_gang=ctl.SetGang(on=on))

    def set_monitor_guides(self, monitor=None, safe="", centre=False, aspect="", mask=""):
        """Guides over a monitor's picture, in its window only (never the canvas or a
        render), kept on this machine: safe "" / "93/90" / "90/80", a center cross, an
        aspect's frame ("2.39", "1.85", "4:3", "9:16", "4:5", "1:1") and outside it mask
        "" / "dim" / "solid"."""
        return self.command(set_monitor_guides=ctl.SetMonitorGuides(monitor=_monitor(monitor), safe=safe, centre=centre, aspect=aspect, mask=mask))

    def set_monitor_waveform(self, monitor=None, on=True, seconds=0.0, height=0.0):
        """The sound's waveforms over the bottom of a monitor's picture (its clip's sound
        tracks, a lane each, scrolling past a playhead at the middle), in its window only,
        kept on this machine: `seconds` across the picture (0.5 to 600) and `height` its
        share of the picture (0.1 to 0.6); 0 keeps either."""
        return self.command(set_monitor_waveform=ctl.SetMonitorWaveform(monitor=_monitor(monitor), on=on, seconds=seconds, height=height))

    def set_monitor_marks(self, marks, monitor=None):
        """The shell's own marks over a monitor's picture while it is still, replacing its
        last: [{"line": [[x, y], [x, y]], "width": px} | {"square": [x, y], "size": px} |
        {"fill": [[x, y], ...]}, each with "colour": [r, g, b, a] and maybe "frames":
        [first, end)], in canvas pixels. [] clears them."""
        return self.command(set_monitor_marks=ctl.SetMonitorMarks(monitor=_monitor(monitor), marks_json=json.dumps(marks or [])))

    def set_title_editing(self, target, cursor=-1, selection_from=None, monitor=None):
        """Show a title's frame, corner handles, anchor and text cursor (before character
        `cursor`; -1 none) and selection (from `selection_from` to the cursor) over a
        monitor's picture while it is still; target 0 ends it."""
        sel = cursor if selection_from is None else selection_from
        return self.command(set_title_editing=ctl.SetTitleEditing(monitor=_monitor(monitor), target=target, cursor=cursor, selection_from=sel))

    def set_transform_editing(self, target, monitor=None):
        """Show a picture item's Transform over a monitor's picture while it is still: the
        cropped picture's outline, its corner handles, crop marks and anchor
        (compositing()'s "corners" and "anchor_at" say where); target 0 ends it."""
        return self.command(set_transform_editing=ctl.SetTransformEditing(monitor=_monitor(monitor), target=target))

    def set_display_latency(self, samples, save_as_default=False):
        return self.command(set_display_latency=ctl.SetDisplayLatency(samples=samples, save_as_default=save_as_default))

    def set_sync_offset(self, ms=None, frames=None, rate=(24000, 1001), samples=None, save_as_default=False):
        """Offset for gear downstream: positive holds the sound back, negative the
        picture, up to 10 s either way. Give one of ms, frames (at rate) or samples."""
        if samples is None:
            samples = round(ms * 48) if ms is not None else round(frames * 48000 * rate[1] / rate[0])
        return self.command(set_sync_offset=ctl.SetSyncOffset(samples=samples, save_as_default=save_as_default))

    def set_mix(self, track, gain, pan=0.0):
        return self.command(set_mix=ctl.SetMix(track=track, gain=gain, pan=pan))

    # Tests and diagnostics

    def evict_caches(self):
        return self.command(evict_caches=ctl.EvictCaches())

    def reset_stats(self):
        return self.command(reset_stats=ctl.ResetStats())

    def status(self):
        return self.query(status=ctl.GetStatus())

    def ping(self):
        return self.query(ping=ctl.Ping()).engine_time_us

    def ingest_into_bin(self, library, job, bin, name=""):
        """An ingest already queued (ingest() gave its job) left to the engine to finish:
        once the file is in, its clip is made and put in bin `bin` (its id), named `name`
        (else for the file), as one undo step (IngestIntoBin). For a client that makes
        the clips itself and is leaving while files are still coming in."""
        return self.command(ingest_into_bin=cmd.IngestIntoBin(library=library, job=job, bin=bin, name=name))

    def wait_ingest(self, jobs, timeout=None, every=0.2):
        """Wait for ingests to end: `jobs` as ingest() returned them (or one; each needs its
        "library" and "job"). Returns them as status().ingest has them then, in the order
        given: [{"library", "job", "source", "state" (done, rejected, failed or cancelled;
        full: not begun, its drive too full), "note", "seconds", "media", "key"}]. One moved
        into the library's next part is followed there. TimeoutError past `timeout`
        seconds."""
        jobs = [jobs] if isinstance(jobs, dict) else list(jobs)
        want = [(j["library"], j["job"]) for j in jobs]
        t0 = time.monotonic()
        while True:
            now = {(j.library, j.job): j for j in self.status().ingest}
            rows = []
            for k in want:
                j = now.get(k)
                while j is not None and j.state == "moved":
                    j = now.get((j.moved_library, j.moved_job))
                rows.append(j)
            if all(j is not None and j.state in ("done", "rejected", "failed", "cancelled", "full") for j in rows):
                return [{"library": j.library, "job": j.job, "source": j.source, "state": j.state, "note": j.note, "seconds": j.seconds, "media": j.media, "key": j.key} for j in rows]
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"ingest not finished after {timeout} s: {sum(1 for j in rows if j is None or j.state in ('queued', 'running'))} of {len(rows)} still going")  # not text
            time.sleep(every)

    def wait_render(self, job, timeout=None, every=0.2):
        """Wait for a render (render() gave its id) to end: its row of status().renders
        then, {"id", "sequence", "preset", "path", "state" (done, failed or cancelled),
        "seconds", "note"}. TimeoutError past `timeout` seconds; LookupError when the
        engine has no such render."""
        t0 = time.monotonic()
        while True:
            j = next((r for r in self.status().renders if r.id == job), None)
            if j is None:
                raise LookupError(f"no render {job}")  # not text
            if j.state in ("done", "failed", "cancelled"):
                return {"id": j.id, "sequence": j.sequence, "preset": j.preset, "path": j.path, "state": j.state, "seconds": j.seconds, "note": j.note}
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"render {job} not finished after {timeout} s: {j.state}, {j.done:.0%}")  # not text
            time.sleep(every)

    def wait_transcribe(self, media, timeout=None, every=0.2):
        """Wait for transcriptions (transcribe(), or an ingest's) of these media keys to
        end: [{"key", "state" (done, failed or cancelled; "" for one never asked for),
        "note"}], in the order given. TimeoutError past `timeout` seconds."""
        media = [media] if isinstance(media, str) else list(media)
        t0 = time.monotonic()
        while True:
            now = {j.key: j for j in self.status().transcribing}
            rows = [now.get(k) for k in media]
            if all(j is None or j.state in ("done", "failed", "cancelled") for j in rows):
                return [{"key": k, "state": j.state if j else "", "note": j.note if j else ""} for k, j in zip(media, rows)]
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"transcription not finished after {timeout} s")  # not text
            time.sleep(every)

    def put_in_bin(self, bin, ids=(), after=0, media=()):
        """Clips and sequences into bin `bin`, each once (one it lists already stays where it
        is), after the one `after` in it (0: at the end); `media` ([{"key", "name"}]) makes
        a clip of each file first and lists those too, all as one undo step (PutInBin).
        {"bin", "added": the ids that went in, "made": the clips made}."""
        media = [cmd.BinMedia(key=m["key"], name=m.get("name", "")) for m in media]
        return json.loads(self.command(put_in_bin=cmd.PutInBin(bin=bin, ids=list(ids), after=after, media=media)).result_json)

    def take_out_of_bin(self, bin, ids):
        """Clips and sequences out of bin `bin` only: they stay in the project and in any
        other bin (TakeOutOfBin). {"bin", "taken_out": those that were in it}."""
        return json.loads(self.command(take_out_of_bin=cmd.TakeOutOfBin(bin=bin, ids=list(ids))).result_json)

    def delete_from_bin(self, bin, ids, dry_run=False):
        """Delete bin `bin`'s clips and sequences `ids` from the project as one undo step
        (DeleteFromBin): one another bin lists too is only taken out of this one; a
        sequence goes with its items; a clip a sequence left plays is refused, by name.
        dry_run: nothing changes. {"deleted": ids, "taken_out": ids, "clips": n,
        "sequences": n, "what": "2 clips and 1 sequence", "had": the bin's list before}."""
        return json.loads(self.command(delete_from_bin=cmd.DeleteFromBin(bin=bin, ids=list(ids), dry_run=dry_run)).result_json)

    def read_pixels(self, x, y, width, height, originals=False, matte_item=0):
        """Canvas pixels as a flat array of floats, RGBA, row by row. originals: parked,
        first wait for every layer to show its original, whatever the proxy setting.
        matte_item: that picture item's matte instead (what it keeps white), made from the
        originals too when originals is set."""
        p = self.query(read_pixels=ctl.ReadPixels(x=x, y=y, width=width, height=height, originals=originals, matte_item=matte_item))
        a = array.array("f")
        a.frombytes(p.rgba_f32)
        return a

    # Project and timeline editing. Times are flicks (see frame_flicks). Timeline
    # content comes back as the timeline crate's JSON.

    def open_project(self, path, take_over=False):
        """Open the project file at path, creating it if missing. No save is needed. Its
        lock is taken; while someone else holds it, it opens read-only instead (status()
        .project_lock says so). take_over: take a stale lock from another machine."""
        return self.command(open_project=cmd.OpenProject(path=str(path), take_over=take_over))

    def close_project(self):
        return self.command(close_project=cmd.CloseProject())

    def save_project(self):
        """Save now: every edit so far into the file, its log folded in and synced. Edits
        are written as made anyway; this is for before a drive is taken away."""
        return self.command(save_project=cmd.SaveProject())

    def save_project_as(self, path):
        """A copy of the open project at path, which then becomes the open project."""
        return self.command(save_project_as=cmd.SaveProjectAs(path=str(path)))

    def restore_backup(self, src, dst, open=False):
        """A project's backup from before bins (projects()' backup_of) copied to `dst` as a
        project of its own, to open with open_project; with `open`, opened once made."""
        return self.command(restore_backup=cmd.RestoreBackup(to=str(dst), open=open, **{"from": str(src)}))

    def copy_project(self, src, dst):
        """A copy of a project file (the open one as it stands, or a closed one); the
        open project stays open."""
        return self.command(copy_project=cmd.CopyProject(to=str(dst), **{"from": str(src)}))

    def rename_project(self, src, dst):
        """Rename or move a project file; the open one is closed, moved and reopened."""
        return self.command(rename_project=cmd.RenameProject(to=str(dst), **{"from": str(src)}))

    def trash_project(self, path, with_media=False, name="", shared=(), trash_renders=False, dry_run=False):
        """A closed project file into the Trash; its media is left alone unless
        with_media (then `name` must be the project's name): the copies ingest made of
        what it uses go too, never an original used in place, a file another project
        uses only if its key is in `shared`, a render's own file only with
        trash_renders; a manifest goes with them. dry_run: only what would be done.
        Returns the plan or what was done (see TrashProject)."""
        r = self.command(trash_project=cmd.TrashProject(path=str(path), with_media=with_media, name=name, shared=list(shared),
                                                        trash_renders=trash_renders, dry_run=dry_run))
        return json.loads(r.result_json) if r.result_json else {}

    def trash_media(self, keys, bins_ok=False, dry_run=False):
        """Media files ingest made into the Trash, all or none (see TrashMedia): refused
        for an original used in place, a file cut into any project's sequence, and one in
        bins unless bins_ok. dry_run says what would be done, and why not. Returns
        [{"key", "path", "bytes", "in_place", "source", "sequences", "bins", "refused",
        "trashed"}]."""
        keys = [keys] if isinstance(keys, str) else list(keys)
        r = self.command(trash_media=cmd.TrashMedia(keys=keys, bins_ok=bins_ok, dry_run=dry_run))
        return json.loads(r.result_json)

    def set_project_folder(self, name, path):
        """A named folder projects are kept in on this machine; "" removes it."""
        return self.command(set_project_folder=cmd.SetProjectFolder(name=name, path=str(path)))

    def libraries(self, uses=False):
        """Every library part this machine knows (GetLibraries): [{"id", "path", "online",
        "location", "media", "bytes", "project": {"id", "name"} or None, "library" (the
        library it is part of: its first part's id), "machine" (the machine writing it, None
        for a library from before parts), "part" (its number among that machine's), "outside"
        (the files it uses where they are, outside its own folder: [{"place", "files"}], a
        place a media location's name or a drive's)}]. With
        uses, each also has "used_by": [{"path", "name", "own", "media"}], the projects
        listed that use it (empty: no project found does); reading every project's summary."""
        return json.loads(self.query(libraries=ctl.GetLibraries(uses=uses)).json)

    def project_media(self, others=False):
        """The open project's media (GetProjectMedia): {"files": [{"media" (as list_media
        says each, a dict), "name" (the name a clip of it takes), "own" (in the project's own library), "library", "sequences",
        "bins" (this project's, by name), "projects" (with `others`: the other projects
        using it), "missing" (the last file check didn't find it)}], "summary": {"library",
        "name", "parts", "outside", "others", "checked", "files", "bytes"}}."""
        from google.protobuf.json_format import MessageToDict
        r = self.query(project_media=ctl.GetProjectMedia(others=bool(others)))
        files = [{"media": MessageToDict(f.media, preserving_proto_field_name=True, always_print_fields_with_no_presence=True), "name": f.name, "own": f.own, "library": f.library,
                  "sequences": list(f.sequences), "bins": list(f.bins), "projects": list(f.projects), "missing": f.missing} for f in r.files]
        return {"files": files, "summary": json.loads(r.json)}

    def projects_and_libraries(self):
        """The projects and libraries by how they belong together (GetProjectsAndLibraries):
        {"open", "folders", "projects": [... "library", "outside", "uses", "shares_with"],
        "unused": [libraries no project uses]}, as the query describes."""
        return json.loads(self.query(projects_and_libraries=ctl.GetProjectsAndLibraries()).json)

    def media_use(self, keys=()):
        """How media is used across the listed projects (GetMediaUse): {key: [{"path",
        "name", "open", "sequences", "bins"}]}, for `keys` (every key used if empty)."""
        return json.loads(self.query(media_use=ctl.GetMediaUse(keys=list(keys))).json)

    # Output

    def render(self, sequence, preset, frm=0, to=0, path="", size=None, reframe="", offset=0.0, bin="", as_heard=False, captions="", unagreed_voices=""):
        """Render frames [frm, to) of `sequence` (both 0: its marks if set, else the whole)
        through `preset` (a name from render_presets()) to `path`, or a numbered name in
        the output folder. The sequence is taken as it is now. Picture is made at `size`
        (w, h), else the preset's, else the sequence's; a frame of another shape is
        reframed by `reframe`: "crop" (the default, `offset` -1 left or top to 1 right or
        bottom), "fit" (black bars) or "blur" (over a blurred fill). With `bin`, the
        finished file is ingested and its clip put in the bin of that name, made if
        missing. as_heard leaves out the tracks muted or left out by a solo, as playback
        does; else every track is rendered. Caption tracks are left out unless `captions`
        is "burn:<track>" (drawn on) or "embed:<track>" (an SCC beside the file). Returns
        the job's id; progress is in status().renders. A sequence holding synthetic
        speech in voices whose speakers are not marked as agreeing is not rendered unless
        `unagreed_voices` is "go": the answer is then {"ask": "unagreed_voices", "voices":
        [{"clip", "name", "voice"}], "text", "choices"}, nothing queued."""
        w, h = size or (0, 0)
        r = cmd.Render(sequence=sequence, preset=preset, **{"from": frm}, to=to, path=str(path), width=w, height=h, reframe=reframe, offset=offset, bin=bin, as_heard=as_heard,
                       captions=captions, unagreed_voices=unagreed_voices)
        got = self.command(render=r)
        return got.created or (json.loads(got.result_json) if got.result_json else 0)

    def make_sub_master(self, sequence, frm=0, to=0, tracks=(), name="", in_cut=True, again=0):
        """A sub-master: frames [frm, to) of `sequence` (both 0: its marks) on `tracks`
        (ids, picture and sound; empty for all) rendered to one clip in the project's
        library, in the bin "Sub-masters"; with in_cut, cut in on a new picture track
        above, what it was made of left under it (one undo step). `again` (a
        sub-master's item) makes that one again, of its own stretch and tracks as they
        are now. Returns the render job's id (status().renders); sub_masters() lists
        them once made."""
        r = cmd.Render(sequence=sequence, **{"from": frm}, to=to, only_tracks=list(tracks), sub_master=cmd.SubMaster(name=name, in_cut=in_cut, again=again))
        return self.command(render=r).created

    def sub_masters(self, sequence):
        """The sub-masters cut into a sequence: [{"item", "track", "name", "from", "to"
        (flicks), "tracks", "out_of_date" (what it was made of has changed since)}]."""
        return json.loads(self.query(sub_masters=ctl.GetSubMasters(sequence=sequence)).json)

    def export_frames(self, sequence=0, clip=0, frames=(), markers=False, marks=False, folder="", format="png", name="", size=None):
        """Save frames of a sequence (or a clip, as the source monitor plays it) as
        pictures, "<name> <timecode>.<ext>" in `folder` (empty: the output folder): the
        `frames` given (of its rate), every marker's with markers=True, its marked in and
        out with marks=True. format "png", "tiff" or "jpeg"; size (w, h) to fit them in.
        A job in the render queue: its id (renders() follows it)."""
        w, h = size or (0, 0)
        return self.command(export_frames=cmd.ExportFrames(sequence=sequence, clip=clip, frames=list(frames), markers=markers, marks=marks, folder=folder,
                                                           format=format, name=name, width=w, height=h)).created

    def cancel_render(self, job):
        return self.command(cancel_render=cmd.CancelRender(job=job))

    def clear_rendered(self):
        return self.command(clear_rendered=cmd.ClearRendered())

    def set_output(self, folder=None, takeover=None):
        """Where renders go by default ("" for none set: ~/Videos; ~/Movies on macOS), and whether they take over (full
        speed, never held while playing) or run in the background. Saved. To put back what a status said:
        status.output_folder if status.output_folder_set, else ""."""
        o = cmd.SetOutput()
        if folder is not None:
            o.folder = str(folder)
        if takeover is not None:
            o.takeover = takeover
        return self.command(set_output=o)

    def render_presets(self):
        """Every render preset, built in and one's own: [{"name", "builtin", "ext",
        "format", "video", "audio", "size", "limits", "note"}]."""
        return json.loads(self.query(render_presets=ctl.GetRenderPresets()).json)

    def set_render_preset(self, name, preset=None, remove=False):
        """Keep a preset of one's own (`preset` a dict as render_presets() gives one), or
        remove it."""
        return self.command(set_render_preset=cmd.SetRenderPreset(name=name, json=json.dumps(preset or {}), remove=remove))

    def recent_projects(self):
        """The open project and the recent ones whose file is there (GetProjects with
        recent_only): {"open", "recent": [path]}, no project's file read."""
        return json.loads(self.query(projects=ctl.GetProjects(recent_only=True)).json)

    def projects(self, media=False):
        """The projects in the project folders and the recent ones (GetProjects):
        {"folders", "open", "recent", "projects": [{"path", "name", "folder",
        "modified", "size", "summary", "error"}]}. `media`: each summary with its
        "media" too (which of its bins and sequences use each file: megabytes for a
        feature, so not sent unless asked for)."""
        return json.loads(self.query(projects=ctl.GetProjects(media=media)).json)

    def add_sequence(self, name, rate=(24000, 1001), size=None, aspect=None, fit=None, color=None):
        """Returns the new sequence's id. `size` (width, height), `aspect` (a pixel's
        width over its height), `fit` ("fit", "fill", "1:1") and `color` ("rec709",
        "rec2100-pq", "rec2100-hlg") are its format, in the same undo step; a sequence
        without a size shows at its monitor's."""
        f = _format(size=size, aspect=aspect, fit=fit, color=color)
        return self.command(add_sequence=cmd.AddSequence(name=name, rate_num=rate[0], rate_den=rate[1], format=f)).created

    def new_version(self, sequence, name="", at=0, as_of="", bin=0, new_bin="", label=""):
        """A copy of `sequence` as a new version of it, named `name` (none: with the next
        version number, "Reel 2 v2"), one undo step: same family, its parent the
        sequence, every item keeping its origin. With `at` (a history step: project()'s
        head then) or `as_of` (a named version), of the sequence as it was then. With
        `bin` it is listed in that bin after the sequence, with `new_bin` in a new bin of
        that name, in the same undo step; else it is put in no bin. Returns its id."""
        return self.command(new_version=cmd.NewVersion(sequence=sequence, name=name, at=at, as_of=as_of, bin=bin, new_bin=new_bin, label=label)).created

    def new_versions(self, sequences, bin=0, new_bin="", label=""):
        """A new version of each of `sequences`, each named with the next version number,
        as one undo step ("Duplicate 3 sequences"); with `bin` each is listed in that bin
        after the one it was made of, with `new_bin` they are a new bin's contents.
        {"made": their ids in order, "names", "bin"}."""
        r = self.command(new_version=cmd.NewVersion(sequences=list(sequences), bin=bin, new_bin=new_bin, label=label))
        return json.loads(r.result_json)

    def set_sequence_format(self, sequence, size=None, rate=None, aspect=None, fit=None, color=None, name=""):
        """Change what is given of a sequence's format, as one undo step; its rate only
        while it is empty. `color` is what it is composited and rendered in: "rec709",
        or HDR as "rec2100-pq" or "rec2100-hlg". With `name` the sequence is named that
        in the same undo step ("Sequence settings"). sequence_format() reads it."""
        given = any(v is not None for v in (size, rate, aspect, fit, color))
        return self.command(set_sequence_format=cmd.SetSequenceFormat(sequence=sequence, format=_format(size, rate, aspect, fit, color) if given or not name else None, name=name))

    def sequence_presets(self):
        """The common formats for a new sequence: [{"name", "size", "rates", "rate"}]."""
        return json.loads(self.query(sequence_presets=ctl.GetSequencePresets()).json)

    def sequence(self, sequence):
        """One sequence of the open project, whole ({"id", "name", "props", "rate",
        "tracks"}), read for itself: not the whole project's."""
        got = self.project(sequences=[sequence]).get("sequences") or []
        if not got:
            raise EngineError(f"no sequence {sequence}")  # not text
        return got[0]

    def sequence_format(self, sequence):
        """{"size": (w, h) or None, "rate": (num, den), "aspect": (num, den), "fit", "color"}."""
        s = self.sequence(sequence)
        props = s.get("props", {})
        size = props.get("editbrain.size")
        return {"size": tuple(size) if size else None, "rate": tuple(s["rate"]),
                "aspect": tuple(props.get("editbrain.aspect", (1, 1))), "fit": props.get("editbrain.fit", "fit"), "color": props.get("editbrain.color", "rec709")}

    def add_track(self, sequence, kind, name="", number=0, close_gaps=False, props=None):
        """kind: "video", "audio" or "caption". Numbered `number` among its kind (0: the next above
        the highest, or a free label's: "V3"), named `name` or its label. A number taken
        is refused, or with close_gaps those from it up move up one. `props`: properties
        it is made with, {key: value}, in the same undo step. Returns its id."""
        return self.command(add_track=cmd.AddTrack(sequence=sequence, kind=TRACK_KIND[kind], name=name, number=number, close_gaps=close_gaps,
                                                   props_json=json.dumps(props) if props else "")).created

    def remove_track(self, sequence, track, close_gaps=False, label=""):
        """A track and everything on it, one undo step; the others keep their numbers,
        or with close_gaps those above it move down one (V3 becomes V2). `track` a list
        of tracks: each of them, the whole one undo step named `label`."""
        if isinstance(track, int):
            return self.command(remove_track=cmd.RemoveTrack(sequence=sequence, track=track, close_gaps=close_gaps))
        return self.command(remove_track=cmd.RemoveTrack(sequence=sequence, tracks=list(track), close_gaps=close_gaps, label=label))

    def rename_track(self, sequence, track, name):
        return self.command(rename_track=cmd.RenameTrack(sequence=sequence, track=track, name=name))

    def track_monitoring(self, sequence):
        """{"muted": [track ids], "soloed": [track ids]} of a sequence (view values)."""
        v = self.view(sequence).get(sequence, {})
        return {"muted": v.get("editbrain.muted") or [], "soloed": v.get("editbrain.soloed") or []}

    def set_track_monitoring(self, sequence, track, muted=None, soloed=None):
        """Mute or solo a track (True or False; None leaves it): kept in the project, not
        undone; playback and renders leave muted tracks out, and while any track of a kind
        is soloed, the others of that kind."""
        now = self.track_monitoring(sequence)
        for key, on in (("muted", muted), ("soloed", soloed)):
            if on is None:
                continue
            ids = [t for t in now[key] if t != track] + ([track] if on else [])
            self.set_view(sequence, f"editbrain.{key}", sorted(ids))

    @staticmethod
    def _placed(media, source_in, dur, channel=0, props=None):
        # media is a file's key, or (clip id, "V1") for one of a clip's tracks.
        if isinstance(media, tuple):
            return cmd.Placed(clip=media[0], clip_track=media[1], source_in=source_in, dur=dur, props_json=json.dumps(props or {}))
        return cmd.Placed(media=str(media), channel=channel, source_in=source_in, dur=dur, props_json=json.dumps(props or {}))

    @staticmethod
    def _rules(preview=False, on_conflict=None, literal=False, trim_hides_markers=False):
        return cmd.EditRules(preview=preview, on_conflict=on_conflict or "", literal=literal, trim_hides_markers=trim_hides_markers)

    @staticmethod
    def _tracks(tracks):
        return dict(tracks=list(tracks)) if isinstance(tracks, (list, tuple)) else dict(track=tracks)

    @staticmethod
    def _sound(sound):
        return dict(sound_from=sound[0], sound_to=sound[1]) if sound else {}

    # The edits keep sync by the engine's rules (sync locks, sync points) unless they are
    # off or literal=True; on_conflict: "refuse", "cut_through" or "skip"; preview=True
    # changes nothing (Editor reports what it would do). A refusal raises Refused.

    def insert(self, track, at, media, source_in, dur, channel=0, props=None, label="", **rules):
        """Place a range of media at `at`, moving everything after later. Returns the item id."""
        return self.command(insert=cmd.Insert(track=track, at=at, what=self._placed(media, source_in, dur, channel, props), label=label,
                                              rules=self._rules(**rules))).created

    def overwrite(self, track, at, media, source_in, dur, channel=0, props=None, label="", **rules):
        """Place a range of media at `at`, replacing what was there. Returns the item id."""
        return self.command(overwrite=cmd.Overwrite(track=track, at=at, what=self._placed(media, source_in, dur, channel, props), label=label,
                                                    rules=self._rules(**rules))).created

    def lift(self, tracks=(), start=0, end=0, label="", sound=None, items=(), **rules):
        """Remove [start, end) from a track (or a list of them) and leave a hole; sound
        tracks remove exactly sound=(start, end) if given. With `items`: each of those
        items lifted instead, its own stretch out of its track, the whole one undo step."""
        return self.command(lift=cmd.Lift(to=end, label=label, rules=self._rules(**rules), items=list(items), **self._tracks(tracks), **self._sound(sound),
                                          **{"from": start}))

    def cut(self, tracks=(), start=0, end=0, label="", sound=None, items=(), **rules):
        """Remove [start, end) from a track (or a list of them) and close the hole. With
        sound=(a, b) on the sample grid, sound tracks are joined a to b to the sample.
        With `items`: each of those items cut out instead and closed up, the whole one
        undo step."""
        return self.command(cut=cmd.Cut(to=end, label=label, rules=self._rules(**rules), items=list(items), **self._tracks(tracks), **self._sound(sound),
                                        **{"from": start}))

    def set_media_location(self, name, path, read_only=False):
        """A named folder media lives in on this machine; "" removes it. Catalogs keep
        paths inside it as the name and the rest, so moving media to another drive is
        setting its new folder here. read_only: only read from (media something else
        keeps, played where it lies): ingest never fills it and nothing is written
        inside it. read_only None leaves that to the engine: a location there already
        stays as it is, and a new one is read-only when its folder is on a network share
        and holds no library. Saved in the engine's settings; status().read_only_locations
        and unknown_locations (named by a library, not known here) say the rest."""
        m = cmd.SetMediaLocation(name=name, path=path)
        if read_only is not None:
            m.read_only = read_only
        return self.command(set_media_location=m)

    def set_location_proxy(self, location, mode=None, ingest=None):
        """For a media location on this machine: mode, what plays from it in place of
        set_proxy's ("" this machine's choice, else "auto", "proxies", "originals",
        "quarter"...); ingest, a proxy kind made of what is ingested into it ("" none).
        None keeps a setting. status().location_proxy and location_ingest_proxy say them."""
        p = cmd.SetLocationProxy(location=location)
        if mode is not None:
            p.mode = mode
        if ingest is not None:
            p.ingest = ingest
        return self.command(set_location_proxy=p)

    def set_storage(self, destinations):
        """The storage table: where ingest puts media on this machine, in order, as
        [(media location name, gigabytes to keep free on its drive)]; [] goes back to
        every media location by name keeping 20 GB free (SetStorage)."""
        return self.command(set_storage=cmd.SetStorage(destinations=[ctl.StorageDestination(location=n, keep_free_gb=float(gb)) for n, gb in destinations]))

    def set_machine_name(self, name):
        """This machine's name, as the library parts it makes from now on are named
        (SetMachineName); status().machine says it."""
        return self.command(set_machine_name=cmd.SetMachineName(name=name))

    def set_user_name(self, name):
        """Who you are, as projects' people lists and locks say it (SetUserName);
        status().user says it."""
        return self.command(set_user_name=cmd.SetUserName(name=name))

    def people(self, path=""):
        """Who has worked on a project (GetPeople; the open one if no path), who is working
        in it now and what each holds: {"people": [{"machine_id", "machine", "user",
        "first", "last", "holding", "me"}], "working": [{"machine_id", "machine", "user",
        "pid", "since", "stale", "me", "holds": [{"kind", "id", "name"}]}], "lock": the
        first other engine working in it, {"machine", "user", "since", "stale", "ours"},
        or None}."""
        return json.loads(self.query(people=ctl.GetPeople(path=str(path))).json)

    def free_project_lock(self, path="", machine_id="", pid=0):
        """Take away the locks a stopped engine left in a project (FreeProjectLock): that
        engine's, or with no machine_id every stale one's. Returns how many."""
        return self.command(free_project_lock=cmd.FreeProjectLock(path=str(path), machine_id=machine_id, pid=pid))

    def hold(self, id, take_over=False):
        """Hold a bin or sequence of the open project (Hold): only this engine may change
        it. Refused naming whoever holds it; take_over takes it from a stopped engine."""
        return self.command(hold=cmd.Hold(id=id, take_over=take_over))

    def let_go(self, id):
        """Let go of a bin or sequence this engine holds (LetGo)."""
        return self.command(let_go=cmd.LetGo(id=id))

    def ask_for(self, id):
        """Ask whoever holds a bin or sequence to give it up (AskFor); status().asks
        says how it went."""
        return self.command(ask_for=cmd.AskFor(id=id))

    def answer_ask(self, id, machine_id, pid, give):
        """Answer an ask for something this engine holds (AnswerAsk): give it up, or
        keep it."""
        return self.command(answer_ask=cmd.AnswerAsk(id=id, machine_id=machine_id, pid=pid, give=give))

    def set_slates(self, style="", pattern=""):
        """How the open project's clip names are read as slates (SetSlates), the same for
        everyone in it: `style` "us" (36A-2: the setup is the scene and a letter), "uk"
        (2A_4_1: scene, slate number, take) or "pattern" with `pattern` written with
        {scene}, {setup}, {slate}, {take} and {any} ("{scene}_{slate}_{take}"); empty:
        the project's own taken off, this machine's default (the preference
        slates.default) again. One undo step. Returns {"style", "pattern"}."""
        return json.loads(self.command(set_slates=cmd.SetSlates(style=style, pattern=pattern)).result_json)

    def slate_differences(self, clips, again=False):
        """Clips whose name and sound file say different slates (GetSlateDifferences):
        {"differ": [{"clip", "name", "name_says": {"setup", "take"}, "sound_says":
        {"scene", "take"}}], "agree", "silent", "chosen"}. A clip already chosen for
        (set_slate_from) is left out unless `again`."""
        return json.loads(self.query(slate_differences=ctl.GetSlateDifferences(clips=list(clips), again=again)).json)

    def set_slate_from(self, clips, from_=""):
        """Which of its name ("name") and its sound file ("sound") each of `clips` has
        its slate read from (SetSlateFrom); empty takes the choice off. One undo step.
        Returns the clips changed."""
        return json.loads(self.command(set_slate_from=cmd.SetSlateFrom(clips=list(clips), **{"from": from_})).result_json)["set"]

    def set_idle_release(self, on, minutes):
        """The open project's idle release (SetIdleRelease), the same for everyone in it;
        status().idle_release says it, and who set it."""
        return self.command(set_idle_release=cmd.SetIdleRelease(on=on, minutes=minutes))

    def remove_person(self, machine_id, user, path=""):
        """Take someone off a project's people list (RemovePerson); refused while they
        hold it."""
        return self.command(remove_person=cmd.RemovePerson(path=str(path), machine_id=machine_id, user=user))

    def storage(self):
        """Where ingest would put media now (GetStorage): [{"location", "path",
        "keep_free_gb", "free_bytes", "total_bytes", "room"}], in the order they fill."""
        return json.loads(self.query(storage=ctl.GetStorage()).json)

    def media_location(self, name):
        """Where media location `name` is on this machine."""
        locs = self.status().media_locations
        if name not in locs:
            raise EngineError(f"no media location {name!r} on this machine: set it with set_media_location")  # not text
        return locs[name]

    def set_sync_rules(self, enabled, save_as_default=False):
        """The engine's sync rules on or off for every client. A sequence's
        "editbrain.sync_rules" property overrides it; an edit's literal=True skips them."""
        return self.command(set_sync_rules=cmd.SetSyncRules(enabled=enabled, save_as_default=save_as_default))

    def edit_source(self, kind, sequence, media, tracks, source_in, dur, at, patch=None, precision=None, props=None, label="", unpatched=None, from_sequence=None, **rules):
        """Insert or overwrite a range of a clip's tracks into a sequence, as one edit.
        kind: "insert" or "overwrite"; tracks: source tracks, ["V1", "A1", "A2"];
        patch: {"A1": track id} for any that should not go where they went last time
        (else the same-numbered track; 0 patches one to nothing); a track with nowhere
        to go is handled as `unpatched` says, else the project's "editbrain.unpatched":
        "leave_out" (the default), "add" (tracks added), "ask" or "refuse"; precision:
        "coarse" or "fine" (else the project's default). media is a file's key or a
        clip's id (an int): a clip's items refer to the clip. from_sequence (media
        then None): a sequence to cut from, its range in its own time and `tracks` its
        tracks; its pieces come in as items of their own, never nested. Returns
        {"placed": [{"source_track", "track", "item"}], "left_out": [{"source_track", "reason"}]}."""
        if from_sequence:
            source = dict(media="", from_sequence=from_sequence)
        else:
            source = dict(clip=media) if isinstance(media, int) else dict(media=str(media))
        edit = dict(kind=kind, sequence=sequence, tracks=list(tracks), source_in=source_in, dur=dur, at=at,
                    patch=patch or {}, precision=precision, props=props or {}, unpatched=unpatched, **source)
        r = self.command(edit_source=cmd.EditSource(edit_json=json.dumps(edit), label=label, rules=self._rules(**rules)))
        return json.loads(r.result_json)["source"]

    def patch_plan(self, sequence, tracks, patch=None, unpatched=""):
        """Where source tracks ("V1", "A1"...) would go in a sequence through `patch`
        ({"A1": track id}; the rest as edit_source patches them): {"placed": {"V1": id},
        "left_out": [{"source_track", "reason"}], "added": ["A4"], "unpatched"}."""
        q = ctl.GetPatch(sequence=sequence, tracks=list(tracks), patch_json=json.dumps(patch or {}), unpatched=unpatched)
        return json.loads(self.query(patch=q).json)

    def edit_by_marks(self, kind, sequence=0, source=0, at=None, track=0, dropped=False, unpatched="", match_first=""):
        """Splice-in ("insert"), Overwrite ("overwrite"), Fit to fill ("fit") or a sync
        point overwrite ("sync") of the
        source monitor's clip or sequence (or `source`, a clip's or a sequence's id) into
        the record monitor's sequence (or `sequence`) by their marks, as one undo step
        that also clears the record marks; the record monitor is then at the end of the new
        material. Any three marks place it, Avid's way (a missing in is the playhead, or
        backtimed from its out); the source's tracks go through the sequence's patch to
        the record tracks whose selectors are on and that are not locked. `at` (flicks)
        and `track` (a record track) are a drop on the timeline, with `dropped`.
        `unpatched` ("add" or "leave_out") says what becomes of source tracks with no
        record track, `match_first` ("match" or "keep") whether an empty sequence of
        another format takes the first clip's; each is the preference's when left out
        ("shell.unpatched", "shell.match_first_clip"), and where that says "ask" nothing
        changes and the answer is {"ask": "unpatched" or "match_first", "text",
        "choices", ...}: ask, and call again with the choice. Otherwise {"sequence",
        "source_in", "dur", "at", "end", "tracks", "patch", "unpatched", "matched",
        "source"}, and for a fit "speed", "source_length", "record_length". A sync point
        overwrite ("sync") is placed by the playheads instead: the source playhead's frame
        lands on the record playhead's, each end of what is overwritten the record mark
        there, else the source mark there, else the edit on that side of the record
        playhead on the tracks that are on; "short" says the source ran out before an end."""
        r = self.command(edit_by_marks=cmd.EditByMarks(kind=kind, sequence=sequence, source=source, at=at, track=track, dropped=dropped,
                                                       unpatched=unpatched, match_first=match_first))
        return json.loads(r.result_json)

    def remove_by_marks(self, close=False, sequence=0):
        """Lift the record marks' range out of the tracks whose selectors are on, leaving
        a hole, or with `close` Extract it (what follows moves earlier): the record
        monitor's sequence (or `sequence`), one undo step that also clears the marks; the
        record monitor is then at the in. {"sequence", "from", "to", "tracks"}."""
        return json.loads(self.command(remove_by_marks=cmd.RemoveByMarks(close=close, sequence=sequence)).result_json)

    def storyboard(self, clips, kind="insert", sequence=0, at=None, dropped=False, unpatched="", match_first="", label="", keep_marks=False):
        """Clips into the record monitor's sequence (or `sequence`) one after another, in
        the order given, each from its mark in to its mark out (unmarked: all of it), from
        `at` (else the record mark in, else the playhead), through the patch and the
        track selectors as edit_by_marks: one undo step that also clears the record
        marks (unless keep_marks). `clips`: ids, or {"clip", "source_in", "source_out"} to
        give a range (flicks). `unpatched` and `match_first` as edit_by_marks, with the same
        answers to ask. {"sequence", "at", "end", "clips", "unpatched", "matched"}."""
        rows = [cmd.StoryboardClip(clip=c["clip"], source_in=c.get("source_in"), source_out=c.get("source_out")) if isinstance(c, dict)
                else cmd.StoryboardClip(clip=int(c)) for c in clips]
        r = self.command(storyboard=cmd.Storyboard(kind=kind, sequence=sequence, clips=rows, at=at, dropped=dropped, unpatched=unpatched,
                                                   match_first=match_first, label=label, keep_marks=keep_marks))
        return json.loads(r.result_json)

    def match_sequence(self, clip, sequence=0, first=False, choice=""):
        """The record monitor's sequence (or `sequence`) takes the size and rate of
        `clip`'s picture, one undo step; the rate only while the sequence is empty.
        With `first`, the rule for the first clip into an empty sequence of another
        format instead: matched or kept as `choice` ("match" or "keep") says, else the
        preference "shell.match_first_clip"; told to ask, nothing changes and the answer
        is {"ask": "match_first", "clip", "sequence", "text", "choices"}. {"matched": the
        format as said} when it was matched, else {}."""
        return json.loads(self.command(match_sequence=cmd.MatchSequence(sequence=sequence, clip=clip, first=first, choice=choice)).result_json)

    def new_sequence(self, name="", rate=(24000, 1001), size=None, aspect=None, fit=None, color=None, tracks=(), bin=0):
        """A new sequence with its format (as add_sequence's) and its tracks (labels,
        "V1", "A1"...; none: V1, A1 and A2), put at the end of bin `bin` (0: in none), as one
        undo step. Without a name it is "Untitled sequence", numbered if that is taken.
        {"sequence": its id, "name", "format": as said ("1920×1080 at 25"), "bin"}; it is
        loaded in no monitor (play_sequence)."""
        f = _format(size=size, aspect=aspect, fit=fit, color=color)
        r = self.command(new_sequence=cmd.NewSequence(name=name, rate_num=rate[0], rate_den=rate[1], format=f, tracks=list(tracks), bin=bin))
        return json.loads(r.result_json)

    def new_sequence_name(self):
        """The name new_sequence gives a sequence made without one."""
        return self.query(new_sequence_name=ctl.GetNewSequenceName()).name

    def new_sequence_format(self):
        """The format a new sequence starts at: {"size": [w, h] or None, "rate": [num,
        den], "fit", "color"}, that of the record monitor's sequence, else of a sequence
        in the source monitor (with "of", its id), else the one last made on this machine;
        {} when there is none."""
        return json.loads(self.query(new_sequence_name=ctl.GetNewSequenceName()).format_json or "{}")

    def transition_at_cut(self, sequence=0, at=None, kind="", remove=False):
        """The quick transition: a transition on the edit nearest `at` (flicks; else the
        record playhead) on the tracks of the record monitor's sequence (or `sequence`)
        whose selectors are on, as one undo step: picture tracks get `kind` (else the
        default kind), sound tracks a dissolve; lengths, alignment and curve are the
        defaults (transition_defaults). remove=True takes those there off. {"sequence",
        "rate", "at", "kind", "picture": rows, "sound": rows}, rows as set_transition's."""
        return json.loads(self.command(transition_at_cut=cmd.TransitionAtCut(sequence=sequence, at=at, kind=kind, remove=remove)).result_json)

    def nearest_cut(self, sequence=0, at=None):
        """Where transition_at_cut would put a transition: {"sequence", "rate", "at",
        "picture": [track id], "sound": [track id], "defaults"}."""
        return json.loads(self.query(nearest_cut=ctl.GetNearestCut(sequence=sequence, at=at)).json)

    def transition_defaults(self, rate=(24, 1), lengths=()):
        """What the quick transition puts on a cut (the preference "transitions.defaults"
        over a dissolve centered on the cut, 1 s on picture, 6 frames on sound, equal
        power): {"kind", "align", "picture": length, "sound": length, "curve",
        "picture_frames", "sound_frames"}, the frames at `rate`; and "frames": each of
        `lengths` ({"seconds": n} or {"frames": n}) counted in frames at `rate`."""
        return json.loads(self.query(transition_defaults=ctl.GetTransitionDefaults(rate_num=rate[0], rate_den=rate[1], lengths=[json.dumps(x) for x in lengths])).json)

    def add_speed_key(self, items=(), sequence=0, at=None):
        """A speed keyframe at `at` (flicks; else the record playhead) on each of `items`
        that plays there (none given: the picture there on the top picture track that is
        on, and the pieces placed with it), at the speed it plays at there: a speed ramp
        begun or added to. One undo step. {"sequence", "at", "keys": [{"item", "at",
        "percent"}]}."""
        return json.loads(self.command(add_speed_key=cmd.AddSpeedKey(sequence=sequence, at=at, items=list(items))).result_json)

    def freeze_frame(self, sequence=0, at=None, item=0, seconds=None, how=""):
        """A freeze frame: the picture playing at `at` (flicks; else the record playhead;
        `item`, else the top picture track that is on) held for `seconds` (else the
        preference "speed.freeze_hold", else 2), cut in there on its track over what
        follows ("overwrite") or spliced in ("insert"; `how`, else the preference
        "speed.freeze_how"). Silent; one undo step. {"sequence", "at", "dur",
        "source_in", "track", "how", "seconds", "source"}."""
        return json.loads(self.command(freeze_frame=cmd.FreezeFrame(sequence=sequence, at=at, item=item, seconds=seconds, how=how)).result_json)

    def set_key(self, target, setting, at, value=None, sequence_time=False, interp="", slope_in=(), slope_out=(), label="", also=()):
        """A keyframe of `setting` ("opacity", "level", "effect.0.radius"...) on `target` (an
        item, a track or a clip) at `at` (flicks: the key's own time, an item's being its
        clip's; with sequence_time the sequence's, the engine working out where the
        item's clip is then). One there is changed, keeping how it moves. `value` a
        number or one for each part; None: the value the setting has there. `interp`
        "linear", "hold", "bezier" (with slope_in and slope_out, value a second), "auto",
        "ease_in" or "ease_out"; empty: a new key moves as the one before it. One undo
        step named `label`. {"target", "setting", "at", "value", "added", "key", "keys"}.
        `also`, a list of (target, setting): the same key on each of them too, the whole
        one undo step; the answer then has "also", what each of them answered."""
        vs = [] if value is None else [float(x) for x in (value if isinstance(value, (list, tuple)) else [value])]
        return json.loads(self.command(set_key=cmd.SetKey(target=target, setting=setting, at=int(at), sequence_time=sequence_time, value=vs, interp=interp,
                                                          slope_in=list(slope_in), slope_out=list(slope_out), label=label,
                                                          also=[cmd.KeyOf(target=t, setting=s) for t, s in also])).result_json)

    def move_keys(self, moves, dt=0, label=""):
        """Keyframes moved `dt` flicks later and up by each move's "dv": `moves` a list of
        {"target", "setting", "at": [the keys' own times], "parts": [which numbers dv
        moves; none: all], "dv", "lo", "hi" (a moved value kept between them)}. A key
        moved onto another takes its place. One undo step. {"keys": {"<target>": its
        keys now}, "moved": [{"target", "setting", "from", "to"}]}."""
        ms = [cmd.KeyMove(target=m["target"], setting=m["setting"], at=[int(a) for a in m.get("at", ())], parts=list(m.get("parts", ())), dv=m.get("dv", 0.0),
                          lo=m.get("lo"), hi=m.get("hi")) for m in moves]
        return json.loads(self.command(move_keys=cmd.MoveKeys(moves=ms, dt=int(dt), label=label)).result_json)

    @staticmethod
    def _key_picks(keys):
        return [cmd.KeyPick(target=k[0], setting=k[1] if len(k) > 1 else "", at=[int(a) for a in (k[2] if len(k) > 2 and k[2] is not None else ())]) for k in keys]

    def delete_keys(self, keys, label=""):
        """Keyframes taken off: `keys` a list of (target, setting, [the keys' own times]);
        with no times every key of the setting, with no setting every key the target
        has. One undo step. {"deleted": how many, "keys": {"<target>": its keys now}}."""
        return json.loads(self.command(delete_keys=cmd.DeleteKeys(keys=self._key_picks(keys), label=label)).result_json)

    def set_key_interp(self, keys, interp, label=""):
        """How keyframes move: `keys` as delete_keys takes them, `interp` "linear", "hold",
        "bezier", "auto", "ease_in" or "ease_out". One undo step. {"changed", "keys"}."""
        return json.loads(self.command(set_key_interp=cmd.SetKeyInterp(keys=self._key_picks(keys), interp=interp, label=label)).result_json)

    def set_key_handle(self, target, setting, at, part, side, slope, both=True, label=""):
        """A keyframe's handle: its slope (value a second) for number `part` arriving
        (`side` "in") or leaving ("out"), both sides alike with `both`. The key becomes
        a bezier one. One undo step. {"keys": {"<target>": its keys now}}."""
        return json.loads(self.command(set_key_handle=cmd.SetKeyHandle(target=target, setting=setting, at=int(at), part=part, side=side, slope=slope, both=both,
                                                                       label=label)).result_json)

    def reduce_keys(self, spans, strength=""):
        """Fewer keyframes, the shape kept: `spans` a list of (target, setting, lo, hi), the
        keys from time lo to hi (None: all of them; setting "": each setting the target
        has keys of). `strength` "light", "medium" or "heavy" (else the preference
        "audio.automation_reduce"). One undo step. {"before", "after", "strength", "keys"}."""
        ss = [cmd.KeySpan(target=s[0], setting=s[1] if len(s) > 1 else "", lo=s[2] if len(s) > 2 else None, hi=s[3] if len(s) > 3 else None) for s in spans]
        return json.loads(self.command(reduce_keys=cmd.ReduceKeys(spans=ss, strength=strength)).result_json)

    def key_values(self, curves):
        """What settings are at times: `curves` a list of (target, setting, [times],
        sequence_time), the times the target's own (an item's: its clip's) or, with
        sequence_time, the sequence's. One answer for each, in order: {"target",
        "setting", "keyed", "at": the times as the target's own, "values": [the value at
        each time, a list of its parts, or None], "keys": [{"at", "time" (the sequence
        time it plays at), "v", "i", "in", "out"}]}."""
        asks = [ctl.KeyCurve(target=c[0], setting=c[1], times=[int(t) for t in c[2]], sequence_time=bool(c[3]) if len(c) > 3 else False) for c in curves]
        return json.loads(self.query(key_values=ctl.GetKeyValues(curves=asks)).json)["curves"]

    def key_value(self, target, setting, at, sequence_time=False):
        """A setting's value at one time (key_values): a list of its parts, or None."""
        return self.key_values([(target, setting, [at], sequence_time)])[0]["values"][0]

    def record_automation(self, step, controls=(), sequence=0, at=None):
        """A step of a mixer automation pass on `sequence` (0: the record monitor's):
        "touch" (controls held), "values" (where they are now), "release" (let go; none
        named: all held) or "end" (the pass made). `controls` a list of (track, setting,
        value): setting "level" (dB), "pan", "pan_depth", "pan_center" or "lfe". The
        tracks' modes are the sequence's view value "editbrain.automation". While the
        record monitor plays the engine records at its playhead and makes the pass when
        it stops; with `at` (flicks) the times are the caller's. One undo step. The pass
        as automation_pass gives it, and "refused", "outside"."""
        cs = [cmd.AutomationControl(track=c[0], setting=c[1], value=c[2] if len(c) > 2 else None) for c in controls]
        return json.loads(self.command(record_automation=cmd.RecordAutomation(sequence=sequence, step=step, controls=cs, at=None if at is None else int(at))).result_json)

    def automation_pass(self):
        """The automation pass being recorded: {"pass": False, "said"} with none, else
        {"pass": True, "sequence", "moving", "timed", "held", "latched", "writing": each
        a list of [track, setting], "said"}."""
        return json.loads(self.query(automation=ctl.GetAutomation()).json)

    def set_unpatched(self, how):
        """The project's choice for a source track with nowhere to go: "leave_out", "add"
        or "ask"."""
        return self.set_property(self.project(header=True)["id"], "editbrain.unpatched", how)

    def set_audio_precision(self, precision):
        """The project's default for source edits: "coarse" (frame) or "fine" (sample)."""
        return self.set_property(self.project(header=True)["id"], "editbrain.audio_precision", precision)

    def plan_ingest(self, paths):
        """What ingesting `paths` would do, before asking for it (PlanIngest): {"files",
        "looked_at" (a few are looked at), "as_is" (how many of those the engine plays as
        they are), "kinds" ([{"what", "width", "height", "rate", "count"}]), "in_location"
        (all of those are inside a media location), "outside" (the first few that are
        not), "copied_first" (with cut at once on, how many of those are long-GOP files
        copied before they can be cut all the same) and "copied_first_why" (why, in words
        that follow "because")}."""
        paths = [paths] if isinstance(paths, (str, os.PathLike)) else list(paths)
        return json.loads(self.query(plan_ingest=ctl.PlanIngest(paths=[str(p) for p in paths])).json)

    def outside(self, library):
        """What `library` uses where it is, outside its own folders (GetOutside): {"files",
        "places" ([{"folder", "files", "location"}]), "paths"}. `ingest(library, paths,
        again=True, copy=True)` on its paths brings them into the library as they are."""
        return json.loads(self.query(outside=ctl.GetOutside(library=str(library))).json)

    def ingest(self, library, paths, location="", again=False, transcribe=None, bin="", clip_props=None, copy=False, faces=None, bin_id=0, resume=False, there=""):
        """Ingest files, or every file under folders, into `library` (made if missing), in
        the engine's background workers; library "" is the open project's own, made the
        first time in media location `location` (needed only if there are several).
        Returns the jobs: [{"library", "library_id", "job", "source", "state", "note",
        "seconds", "media", "key"}]; progress is in status().ingest and on the state
        stream. A file the library has already comes back as it is (done), unless
        `again`: then it is ingested again, one done replaced under its media id. One in
        another part of the library (another machine's) comes back as that part's job,
        done, unless `again`. A part another machine writes, named as `library`, means
        this machine's own part of that library. With `transcribe` each file's speech is
        transcribed once it is in (None: as the preference "ingest.transcribe" says, on unless set off); with
        `faces` each picture file's faces are found once it is in, as find_faces does
        (None: as the preference "faces.on_ingest" says, on unless set off). With
        `bin` (a name) each file, once in, becomes a clip in the open project's bin of that
        name (made if missing), with `clip_props` (a dict) on it; `bin_id` names the bin by
        its id instead (held by someone else, the clips go into a new bin of yours, and
        the job's note says so). A file the engine plays
        as it is (DNx, ProRes 422, house-format sound) is used where it is; with `copy` it
        is copied into the library as it is instead, nothing encoded. With `resume`,
        ingest paused is resumed. `there` says what is done with files the library has
        already in place of `again`: "use", "again", or "ask": then, when it has some,
        nothing is ingested and the answer is {"ask": "there", "there": [their files]},
        to ask and send again with "use" or "again"."""
        paths = [paths] if isinstance(paths, (str, os.PathLike)) else list(paths)
        r = self.command(ingest=ctl.Ingest(library=str(library), paths=[str(p) for p in paths], location=location, again=again, transcribe=transcribe, faces=faces,
                                           bin=bin, clip_props_json=json.dumps(clip_props) if clip_props else "", copy=copy, bin_id=bin_id, resume=resume, there=there))
        return json.loads(r.result_json)

    def carry_on_ingest(self, resume=False):
        """The jobs left waiting when an ingest stopped part way (an engine stopped)
        started, in every library that has some (Ingest with waiting). How many were
        waiting."""
        return json.loads(self.command(ingest=ctl.Ingest(waiting=True, resume=resume)).result_json)["waiting"]

    def retry_ingest(self, jobs, resume=False):
        """The files of failed or canceled ingest jobs, [(library, job)] as status lists
        them, ingested again, each into its library (Ingest with retry); one whose file
        is in the library is replaced only if it goes through this time. The new jobs,
        as ingest answers them."""
        refs = [ctl.IngestJobRef(library=str(l), job=int(j)) for l, j in jobs]
        return json.loads(self.command(ingest=ctl.Ingest(retry=refs, resume=resume)).result_json)

    def transcribe(self, media=(), again=False, speakers=False):
        """Transcribe media's speech (keys "<library>#<media id>"; none: every file with
        sound in the open project's libraries that has no transcript yet) in the background, one
        file at a time, into each library's transcripts folder, with who speaks each word;
        progress is in status().transcribing. One with a transcript already is left as it
        is unless `again` (its fixes are then lost), or `speakers`: then only who speaks is
        found, its words and fixes kept. Returns the jobs: [{"key", "state", "note"}]."""
        media = [media] if isinstance(media, str) else list(media)
        return json.loads(self.command(transcribe=ctl.Transcribe(media=media, again=again, speakers=speakers)).result_json)

    PEOPLE = (0x7EA0_0000_0001, "editbrain.people")  # where the open project's people are kept: (view target, key)

    def find_faces(self, media=(), libraries=(), again=False, workers=None):
        """Find who is in picture files, in the background, on this machine: `media`
        (keys "<library>#<media id>"), every picture file not read yet of `libraries`
        (parts by id or folder), or with neither the open project's libraries. Each
        file's faces go into its library and are given one of the open project's people
        (faces_people()); with no project open they wait there for one. Sound-only files are
        left out, and those read already unless `again`. Progress is status().faces
        (wait_faces waits for it); faces_jobs() says which files. Needs the face tools
        set up once (scripts/faces_setup.sh). `workers`: files read at once from now on (1
        to 16) in place of the preference "faces.workers". Returns {"queued": n,
        "libraries": [...]}."""
        media = [media] if isinstance(media, str) else list(media)
        libraries = [libraries] if isinstance(libraries, str) else list(libraries)
        return json.loads(self.command(find_faces=ctl.FindFaces(media=media, libraries=libraries, again=again, workers=workers)).result_json)

    def cancel_faces(self, media=()):
        """Stop finding faces not finished: these media keys (all if none). {"cancelled": n}."""
        media = [media] if isinstance(media, str) else list(media)
        return json.loads(self.command(cancel_faces=ctl.CancelFaces(media=media)).result_json)

    def faces_jobs(self):
        """Each file's state while faces are found: {"queued": [key], "running": [key],
        "naming": [key] (read, being given people), "failed": [[key, why]]}."""
        return json.loads(self.query(faces=ctl.GetFaces()).json)

    def wait_faces(self, timeout=None, every=0.2):
        """Wait until no face is left to find or to give a person; status().faces as it
        is then (done, failed, skipped). TimeoutError past `timeout` seconds."""
        t0 = time.monotonic()
        while True:
            f = self.status().faces
            if not (f.queued or f.running or f.listing) and not self.faces_jobs()["naming"]:
                return f
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"faces still being found after {timeout} s: {f.queued} waiting, {len(f.running)} being read")  # not text
            time.sleep(every)

    def faces_people(self):
        """The open project's people by their faces (find_faces): [{"id", "name", "n" (faces seen),
        "face": {"media", "i"} or None, "media": [key]}], as they are now."""
        return self.characters(people=True)["people"]

    def set_person(self, id, name):
        """Name one of the open project's people. Not an edit: no undo step."""
        self.command(set_person=ctl.SetPerson(id=id, name=name))

    def merge_people(self, keep, gone):
        """Two of the open project's people are one: `gone`'s faces become `keep`'s,
        everywhere `gone` was seen. Not an edit: no undo step."""
        self.command(merge_people=ctl.MergePeople(keep=keep, gone=gone))

    # Dialogue (docs/dialogue-synth-spec.md): a line fixed, a voice-over, the project's
    # voices. Each job answers at once with its id; wait_dialogue waits for what it made.

    def dialogue_line(self, sequence, at, text="", original=False):
        """The line said at `at` (flicks) in `sequence`, from its transcript
        (GetDialogueLine): {"sequence", "item", "track", "media", "path", "name", "words":
        [{"text", "start", "end"}] (seconds in its file), "first", "last", "range": [a, b],
        "base", "start", "frame", "text", "speaker"}; with `text` (the line as it should
        be) also "plan": None when nothing changes, else {"text", "span", "new_span",
        "mode": "replace" | "insert" | "extend_end" | "extend_start", "margin", "gone",
        "new"}; with `original`, "original": a WAV of the line as it is."""
        return json.loads(self.query(dialogue_line=ctl.GetDialogueLine(sequence=sequence, at=at, text=text, original=original)).json)

    def fix_line(self, sequence=0, at=0, text="", voice=None, takes=0, seed=0, made_by="", read="", room_tone=None, loudness=None, fit=False, job=0, put_in=False):
        """Takes of the line said at `at` in `sequence` made to say `text` (the whole line
        as it should be), each joined into the line (FixLine); the job's id. `voice`:
        {"kind": "take"} (the line's own take, the default; "consent": True when the actor
        agreed), {"kind": "project", "clip"}, {"kind": "built-in", "id", "accent"} or
        {"kind": "file", "path"}. `made_by`: "here", or a service of voices()["engines"]
        (only for a voice its speaker agreed to). `read`: a recording of the line read by
        anyone, turned into the voice as the one take. `job`: more takes for that job's
        line. With `put_in` the best take is put in the cut when they are made, as
        put_take_in does. wait_dialogue gives {"line", "plan", "voice", "takes": [{"seed",
        "path", "take", "heard", "match", "missing", "change", "engine"}], "put"?}."""
        r = self.command(fix_line=ctl.FixLine(sequence=sequence, at=at, text=text, voice_json=json.dumps(voice) if voice else "", takes=takes, seed=seed, made_by=made_by,
                                              read=str(read or ""), room_tone=room_tone, loudness=loudness, fit=fit, job=job, put_in=put_in))
        return json.loads(r.result_json)["job"]

    def join_takes(self, job, room_tone=None, loudness=None, fit=False):
        """A fix_line job's takes joined into their line again with other choices
        (JoinTakes); the job's id."""
        return json.loads(self.command(join_takes=ctl.JoinTakes(job=job, room_tone=room_tone, loudness=loudness, fit=fit)).result_json)["job"]

    def put_take_in(self, job, take=0):
        """A fix_line job's take (by its seed; 0 for the best heard) put in the cut: the
        fixed line in the Dialogue bin, laid on the Synth track over the line, the
        original keyed silent under it, one undo step, "Fix a line" (PutTakeIn). The job's
        id; wait_dialogue's answer then has "put": {"clip", "item", "track",
        "annotation"}."""
        return json.loads(self.command(put_take_in=ctl.PutTakeIn(job=job, take=take)).result_json)["job"]

    def make_voice_over(self, sequence, at, script, voice, track=0, sentence_pause_ms=None, paragraph_pause_ms=None, target_lufs=None, seed=0, pace=None, versions=0):
        """`script` spoken in `voice` (as fix_line's, not a take) onto `sequence` from `at`:
        a clip a paragraph on the VO track (or `track`), a marker at each sentence, one
        undo step, "Temp voice-over" (MakeVoiceOver). `pace`: times as fast as it is
        spoken, the pitch kept (0.5 to 2). The job's id; wait_dialogue gives {"clips",
        "items", "track", "paragraphs"}. With `versions` of 2 or more (6 at most) that
        many readings are made and none cut in: wait_dialogue gives {"waiting": True,
        "versions": [{"version", "seed", "seconds", "hear", "clips", "paragraphs"}]},
        and put_voice_over_in cuts the chosen ones in."""
        r = self.command(make_voice_over=ctl.MakeVoiceOver(sequence=sequence, at=at, script=script, voice_json=json.dumps(voice) if voice else "", track=track,
                                                           sentence_pause_ms=sentence_pause_ms, paragraph_pause_ms=paragraph_pause_ms, target_lufs=target_lufs, seed=seed,
                                                           pace=pace, versions=versions))
        return json.loads(r.result_json)["job"]

    def put_voice_over_in(self, job, versions, at=None):
        """The chosen versions of a voice-over made in several cut in (PutVoiceOverIn):
        `versions` their numbers from 1, the first on the VO track and sounding, each one
        after on a VO track of its own ("VO 2", "VO 3"), turned off. From where the
        voice-over was asked for, or `at`. One undo step, "Temp voice-over". Returns
        {"versions": [{"version", "clips", "items", "track", "off"}]}."""
        return json.loads(self.command(put_voice_over_in=ctl.PutVoiceOverIn(job=job, versions=list(versions), at=at)).result_json)

    def say_again(self, sequence, marker, text="", seed=None):
        """A voice-over sentence said again, with another seed or new words (SayAgain):
        `marker` a row of markers(sequence=...) on a voice-over clip (its "item", "clip"
        and "source"). Its paragraph comes back in the old one's place, one undo step,
        "Say it again". The job's id; wait_dialogue gives {"clip", "item", "change",
        "match"}."""
        r = self.command(say_again=ctl.SayAgain(sequence=sequence, item=marker.get("item") or 0, clip=marker.get("clip") or 0, source=marker.get("source") or 0, text=text or "", seed=seed))
        return json.loads(r.result_json)["job"]

    def check_voice(self, path="", clip=0, sequence=0, kind=""):
        """A stretch of sound looked at as a voice (CheckVoice): a file, a clip or a
        sequence between its marks, or with none of them the monitor in use's. The job's
        id; wait_dialogue gives {"path", "seconds", "warnings", "name", "kind", "about"},
        and keep_voice(job=...) keeps it."""
        return json.loads(self.command(check_voice=ctl.CheckVoice(path=str(path or ""), clip=clip, sequence=sequence, kind=kind)).result_json)["job"]

    def keep_voice(self, name, job=0, version=0, path="", kind="", consent=False, about="", seconds=0.0):
        """A voice kept with the project, a clip in the Voices bin (KeepVoice): from a
        check_voice job, a design_voice job (`version`, from 1) or a reference file as it
        is (`path`, with its `kind`, `about` and `seconds`). `consent`: its speaker agreed
        to their voice being used. The job's id; wait_dialogue gives {"clip"}."""
        r = self.command(keep_voice=ctl.KeepVoice(job=job, version=version, path=str(path or ""), name=name, kind=kind, consent=bool(consent), about=about, seconds=seconds or 0.0))
        return json.loads(r.result_json)["job"]

    def design_voice(self, description, accent="", versions=0, seed=0):
        """A new voice made from a description, no one's recording behind it
        (DesignVoice). The job's id; wait_dialogue gives {"versions": [{"path", "seconds",
        "instruct"}]}, and keep_voice(job=..., version=...) keeps one."""
        return json.loads(self.command(design_voice=ctl.DesignVoice(description=description, accent=accent, versions=versions, seed=seed)).result_json)["job"]

    def set_voice_consent(self, clip, agreed):
        """Whether a project voice's speaker agreed to their voice being used: one undo step."""
        self.command(set_voice_consent=ctl.SetVoiceConsent(clip=clip, agreed=bool(agreed)))

    def remove_voice(self, clip):
        """A voice taken off the project's voices; its clip stays in its bin. One undo
        step, "Remove a voice"."""
        self.command(remove_voice=ctl.RemoveVoice(clip=clip))

    def cancel_dialogue(self, job=0):
        """Stop a dialogue job not finished (0: all of them); how many were stopped."""
        return json.loads(self.command(cancel_dialogue=ctl.CancelDialogue(job=job)).result_json)["cancelled"]

    def voices(self):
        """The voices dialogue can speak in (GetVoices): {"voices": the project's own
        [{"clip", "name", "kind", "consent", "about", "seconds", "path"}], "built_in":
        [{"id", "group", "label", "accents": {accent: file}, "made"}], "accents": {accent:
        label}, "engines": the services a key is kept for [{"id", "title", "why_not"}],
        "ready", "why", "design_ready", "design_why", "why_not", "why_not_service"}."""
        return json.loads(self.query(voices=ctl.GetVoices()).json)

    def dialogue_jobs(self, job=0):
        """Dialogue jobs and what they made (GetDialogueJobs): [{"job", "kind", "state",
        "stage", "progress", "error", "result"}], one job's or the last sixteen."""
        return json.loads(self.query(dialogue_jobs=ctl.GetDialogueJobs(job=job)).json)

    def wait_dialogue(self, job, timeout=None, every=0.1, on_progress=None):
        """Wait for a dialogue job to end; what it made (its "result"). One that failed
        raises EngineError with why, as does a take that could not be put in; one stopped
        raises EngineError("cancelled"). `on_progress(stage, progress)` hears how it
        goes. TimeoutError past `timeout` seconds."""
        t0 = time.monotonic()
        while True:
            j = self.dialogue_jobs(job)[0]
            if j["state"] in ("done", "failed", "cancelled"):
                if j["state"] != "done" or j["error"]:
                    raise EngineError(j["error"] or j["state"])
                return j["result"]
            if on_progress:
                on_progress(j["stage"], j["progress"])
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"dialogue job {job} still {j['state']} after {timeout} s ({j['stage']})")  # not text
            time.sleep(every)

    def synthetic_speech(self, sequence):
        """The synthetic speech cut into a sequence (GetSyntheticSpeech): {"rows":
        [{"item", "clip", "name", "track", "start", "end", "in", "out" (timecode), "what"
        ("fix" or "voice-over"), "voice", "agreed", "said", "replaced", "engine", "made"}],
        "unagreed": [{"clip", "name", "voice"}]: what is in a voice whose speaker is not
        marked as agreeing}."""
        return json.loads(self.query(synthetic_speech=ctl.GetSyntheticSpeech(sequence=sequence)).json)

    def write_synthetic_speech(self, sequence, path):
        """The list of a sequence's synthetic speech written as a CSV file at `path`
        (".csv" added to a name without it): {"path", "rows"}."""
        return json.loads(self.command(write_synthetic_speech=ctl.WriteSyntheticSpeech(sequence=sequence, path=str(path))).result_json)

    def voice_over_sentence(self, clip, source):
        """The sentence of a voice-over clip nearest `source` (flicks in the clip's own
        time, a marker's "source"): {"index", "text", "of"}, or None for a clip that is
        not a voice-over paragraph (GetVoiceOverSentence)."""
        return json.loads(self.query(voice_over_sentence=ctl.GetVoiceOverSentence(clip=clip, source=source)).json)

    def script_parts(self, script):
        """A voice-over script as make_voice_over would speak it (GetScriptParts):
        {"paragraphs": [[sentence, ...], ...], "sentences", "words", "seconds_spoken",
        "seconds_to_make"}."""
        return json.loads(self.query(script_parts=ctl.GetScriptParts(script=script)).json)

    def quote_voice(self, made_by, text, takes=0):
        """What takes of `text` made by a service would cost (QuoteVoice): {"usd",
        "credits", "left", "over"}."""
        return json.loads(self.query(quote_voice=ctl.QuoteVoice(made_by=made_by, text=text, takes=takes)).json)

    # Generated shots and stills (docs/generative-ai.md).

    def _generate(self, model, prompt="", seconds=None, seed=None, sequence=0, title="", sound="", agreed_usd=None, from_frame=False, image="", start_frame_file=0,
                  started_from=None, video_where="", video_from=None, cut_in=False, size=None, offsite="", by="", inside=None):
        w, h = size or (0, 0)
        g = ctl.Generate(model=model or "", prompt=prompt or "", sequence=sequence or 0, title=title or "", sound=sound or "", from_frame=bool(from_frame), image=image or "",
                         start_frame_file=int(start_frame_file or 0), started_from_json=json.dumps(started_from) if started_from else "", video_where=video_where or "",
                         video_from_json=json.dumps(video_from) if video_from else "", cut_in=bool(cut_in), width=w, height=h, offsite=offsite or "", by=by or "")
        if seconds is not None:
            g.seconds = float(seconds)
        if seed is not None:
            g.seed = int(seed)
        if agreed_usd is not None:
            g.agreed_usd = float(agreed_usd)
        if inside:
            g.inside.CopyFrom(ctl.GenerateInside(clip=inside["clip"], first=inside["first"], last=inside["last"], plane=inside["plane"], sequence=inside.get("sequence", 0),
                                                 above_track=inside.get("above_track", 0), at=inside.get("at", 0)))
        return g

    def generate(self, model, prompt="", **how):
        """Have `model` (one of generators()'s: this machine's or a service's) make a shot
        or a still of `prompt` and bring it into the project's library and its Generated
        bin, in the format of the sequence being cut (Generate). Answered at once:
        {"job", "name"}; generate_jobs(job) and status().generating follow it. Keywords:
        seconds, seed, sequence, title (the shot's name; else "<shot>_Gen_v001" after the
        shot it is made from, else a shot id), sound ("no_music", "music" or "silent"),
        agreed_usd (a service's price, from quote_generate: one now higher is refused),
        from_frame (start from the record monitor's frame), image (a picture file to
        start from), start_frame_file and started_from (a made clip's kept frame),
        video_where ("record" or "source": the marked piece a model given a video takes),
        video_from (a made clip's piece again), cut_in (overwritten at the record
        playhead on V2 when it is in), size (w, h: this machine's models), by (who asks),
        inside ({"clip", "first", "last", "plane", "sequence", "above_track", "at"}: made
        inside a tracked plane, its mask drawn from the plane's track). Footage going to a service is
        asked about first unless the "gen.ask_offsite" preference is false: without
        offsite="send" (or "always") nothing is made and the answer is {"ask": "offsite",
        "text", "choices"}."""
        return json.loads(self.command(generate=self._generate(model, prompt, **how)).result_json)

    def cancel_generate(self, job=0):
        """Stop a make not finished (0: all of them): one on this machine ends, a
        service's request is canceled if it has not started. How many were told."""
        return json.loads(self.command(cancel_generate=ctl.CancelGenerate(job=job)).result_json)["cancelled"]

    def generators(self, fresh=False):
        """What can make shots and stills (GetGenerators): {"local": {"ok", "why", "card",
        "memory", "floor", "install", "models": [...]}, "services": [...], "vendors",
        "sounds", "limit", "spent", "why_not", "why_not_service"}. fresh: asked of the
        worker again now, not what it said in the last minute."""
        return json.loads(self.query(generators=ctl.GetGenerators(fresh=fresh)).json)

    def refresh_generate_models(self):
        """Higgsfield's model list read again from its documentation (RefreshGenerateModels),
        for models added since: waits for it; {"workflows": how many the list holds}."""
        return json.loads(self.command(refresh_generate_models=cmd.RefreshGenerateModels()).result_json)

    def quote_generate(self, model, seconds=None, sequence=0, prompt="", sound=""):
        """What a service's model would cost now (QuoteGenerate), nothing spent: {"usd",
        "body", "for", "limit", "spent", "over", "worded"}."""
        q = ctl.QuoteGenerate(model=model, sequence=sequence, prompt=prompt or "", sound=sound or "")
        if seconds is not None:
            q.seconds = float(seconds)
        return json.loads(self.query(quote_generate=q).json)

    def generate_plan(self, model, prompt="", **how):
        """What generate() with the same arguments would do, nothing made
        (GetGeneratePlan): {"service", "why_not", "for", "name", "asks", "seconds",
        "about_s", "from_frame", "kept_frame", "started_from", "video", "missing",
        "offsite"}."""
        return json.loads(self.query(generate_plan=ctl.GetGeneratePlan(make=self._generate(model, prompt, **how))).json)

    def generate_jobs(self, job=0):
        """This session's makes, newest first, or one (GetGenerateJobs): [{"job", "name",
        "model", "title", "service", "state" ("making", "made" or "failed"), "stage",
        "started", "seconds", "about_s", "usd", "error", "clip", "format", "cut", "kept",
        "request"}]."""
        return json.loads(self.query(generate_jobs=ctl.GetGenerateJobs(job=job)).json)

    def wait_generate(self, job, timeout=3600.0):
        """A make's row of generate_jobs once it has ended (made or failed)."""
        t0 = time.monotonic()
        while True:
            j = self.generate_jobs(job)[0]
            if j["state"] != "making" or time.monotonic() - t0 > timeout:
                return j
            time.sleep(0.2)

    def generated(self, clip):
        """What made a clip, as generate() takes it (GetGenerated): {"model", "prompt",
        "seed", "seconds", "sound", "from_frame", "start_frame_file", "started_from",
        "video_from", "title" (the clip's name without its version: made again, its next
        version), "made_with" (the model's name), "kind", "service", "where", "made",
        "format", "asked", "cost_usd", "name"}; None for a clip nothing made."""
        return json.loads(self.query(generated=ctl.GetGenerated(clip=clip)).json)

    def characters(self, everyone=False, scenes=False, script_names=False, people=False):
        """The open project's characters (GetCharacters): its people seen three times or
        more, the most seen first, without those marked Not a character unless
        `everyone`: {"characters": [{"id", "name", "n", "face", "media", "actor",
        "hidden"}], "few" (how many more were seen fewer than three times),
        "not_characters", "scenes" (with `scenes`: the scenes the takes are slated with),
        "script_names" (with `script_names`: who speaks in the project's script), "people"
        (with `people`: everyone found by their faces, however few times seen)}."""
        return json.loads(self.query(characters=ctl.GetCharacters(everyone=everyone, scenes=scenes, script_names=script_names, people=people)).json)

    def set_character(self, ids=(), actor=None, hidden=None, fewer_takes=None, only=False, dry_run=False, name=None):
        """A character's actor set, or marked Not a character (`hidden`), for one id or
        several (SetCharacter); what is not given stays. `fewer_takes`, in place of ids:
        every character seen in fewer than that many takes (marked Not a character
        unless `hidden` says otherwise). `only`: these are the characters, every other
        marked Not a character. `name`, with one id: the person named too, in the same
        change. Not an edit: no undo step. How many people changed (with `dry_run`:
        would change, nothing kept)."""
        ids = [ids] if isinstance(ids, int) else list(ids)
        c = cmd.SetCharacter(ids=ids, actor=actor, hidden=hidden, fewer_takes=fewer_takes, only=only, dry_run=dry_run, name=name)
        return json.loads(self.command(set_character=c).result_json)["changed"]

    def set_character_rule(self, share=None, takes=None, dry_run=False):
        """The open project's rule for who is a character and who an occasional face (a
        bit player, crew caught in a shot), kept with its people (SetCharacter's
        rule_share and rule_takes). A character is seen at least `share` percent as
        often as the most seen person (0 to 100) and in at least `takes` takes (counted
        once twice that many have been read for faces); what is not given stays. Someone named,
        or marked a character, is one whatever the rule says; someone marked Not a
        character is not. An occasional face is left out of every list, shot and
        search. Returns {"changed", "characters", "were", "rule"} (the rule as
        characters() gives it); with `dry_run` nothing is kept. Called with nothing, it
        says the rule as it is."""
        if share is None and takes is None:
            share, dry_run = self.characters()["rule"]["share"], True
        c = cmd.SetCharacter(rule_share=share, rule_takes=takes, dry_run=dry_run)
        return json.loads(self.command(set_character=c).result_json)

    def fix_shot(self, media, start, end, shot):
        """The stretch of media key `media` from `start` to `end` (seconds, as take_shots
        gives it) is a `shot`: a size ("ecu", "cu", "mcu", "medium", "wide") or how many
        ("single", "two", "three", "group", "none"). Kept with the project's people
        (FixShot); every search reads it as said. No undo step."""
        self.command(fix_shot=cmd.FixShot(media=media, to=end, shot=shot, **{"from": start}))

    def make_person_picture(self, id):
        """A person's bigger picture made and kept in this machine's cache
        (MakePersonPicture): cut from a frame of one of their takes, the best lit of up
        to six. Waits for it; whether one could be made. person_picture reads it."""
        return json.loads(self.command(make_person_picture=cmd.MakePersonPicture(id=id)).result_json)["made"]

    def person_picture(self, id, small=False):
        """A person's picture as JPEG bytes (GetPersonPicture) and whether it is the
        bigger one (make_person_picture): (bytes, big); else the small one kept with a
        take (only that, with `small`); (None, False) with neither."""
        r = self.query(person_picture=ctl.GetPersonPicture(id=id, small=small))
        return (r.jpeg or None), r.big

    def name_voice(self, id, dry_run=False):
        """A character's voice named (NameVoice): in each take where an unnamed speaker
        talks mostly while the character alone is in the shot, that speaker is named as
        the character is. {"takes": [[media, speaker index]], "named"}; with `dry_run`
        only which takes."""
        return json.loads(self.command(name_voice=cmd.NameVoice(id=id, dry_run=dry_run)).result_json)

    def in_view(self, media="", start=0.0, end=0.0, item=0, item_from=0, item_to=0):
        """Who is seen between two moments of a picture file (GetInView), from the faces
        found in it: `media` with `start` and `end` in seconds into the file, or a
        sequence `item` with sequence times in flicks (neither: the whole item).
        {"media", "from", "to", "scanned", "faces", "people": {id: share}, "on_camera"
        (True, False, or None when its faces were not found), "shot": {"people", "size",
        "count"} or None}."""
        q = ctl.GetInView(media=media, to=end, item=item, item_from=item_from, item_to=item_to, **{"from": start})
        got = json.loads(self.query(in_view=q).json)
        got["people"] = {int(p): share for p, share in got["people"].items()}
        return got

    def take_shots(self, media):
        """Picture files' shots, from the faces found in them (GetTakeShots): {media key:
        {"stretches": [{"t0", "t1", "size", "count", "n", "people", "h"}], "reframes",
        "move", "duration"}}; a file whose faces were not found is left out."""
        return json.loads(self.query(take_shots=ctl.GetTakeShots(media=list(media))).json)

    def find_shots(self, who=(), mode="with", scenes=(), shots=(), reframes=False, camera="", label_only=False):
        """Footage by character, scene and the kind of shot (FindShots), from the faces
        already found. who: characters' names or ids; mode: "with" (all of them
        together) or "any"; scenes: scene numbers as the takes are slated; shots: any of
        ecu, cu, mcu, medium, wide and two, three, group, none, single; reframes: only
        takes whose shot changes; camera: "" (seen), "speaking" or "off". {"label",
        "read", "unread", "takes": [{"clip", "name", "scene", "setup", "take", "media",
        "matches": [{"t0", "t1", "in", "out", "size", "count", "people", "label"}], "in",
        "out", "label", "reframes", "move"}]}. status().looking says how far it has got.
        With `label_only` nothing is looked through: {"label"}, the search in words."""
        q = ctl.FindShots(who=[str(w) for w in who], mode=mode, scenes=[str(s) for s in scenes], shots=list(shots), reframes=reframes, camera=camera, label_only=label_only)
        return json.loads(self.query(find_shots=q).json)

    def keep_shots_as_bin(self, takes, name=""):
        """Takes find_shots found (its "takes", or some of them) kept as a bin
        (KeepShotsAsBin): each with its marks round its first match and a marker at
        every match. One undo step; the bin's id."""
        ts = [cmd.FoundTake(clip=t["clip"], matches=[cmd.FoundMatch(to=m["t1"], size=m.get("size") or "", count=m["count"], people=m.get("people") or [], **{"from": m["t0"]})
                                                     for m in t["matches"]]) for t in takes]
        return self.command(keep_shots_as_bin=cmd.KeepShotsAsBin(name=name, takes=ts)).created

    def lay_out_shots(self, takes, name="", bin=0, unpatched=""):
        """Takes find_shots found (its "takes", or some of them) cut end to end into a
        new sequence of the first one's size and rate, in `bin` (LayOutShots): each from
        its first match's start to its end, and left marked there. One undo step:
        {"sequence", "name", "format", "rate", "bin", "clips", "end", "label"}; or, a source
        track having no record track and nothing saying what to do with it
        (`unpatched`: "add" or "leave_out"), {"ask": "unpatched", ...}, nothing changed."""
        ts = [cmd.FoundTake(clip=t["clip"], matches=[cmd.FoundMatch(to=m["t1"], size=m.get("size") or "", count=m.get("count") or "", people=m.get("people") or [], **{"from": m["t0"]})
                                                     for m in t["matches"][:1]]) for t in takes]
        return json.loads(self.command(lay_out_shots=cmd.LayOutShots(name=name, takes=ts, bin=bin, unpatched=unpatched)).result_json)

    def clip_characters(self, clips):
        """Who is in each of `clips` and its kinds of shot, in words (GetClipCharacters):
        {clip id: {"characters": "Jane, Tom", "shots": "CU, Wide"}}."""
        got = json.loads(self.query(clip_characters=ctl.GetClipCharacters(clips=list(clips))).json)
        return {int(c): v for c, v in got.items()}

    def on_screen(self, sequence, at):
        """Who is on screen at `at` (flicks) of a sequence and in what shot
        (GetOnScreen): {"people": [names], "ids", "size", "count", "clip"}, or None."""
        return json.loads(self.query(on_screen=ctl.GetOnScreen(sequence=sequence, at=at)).json)

    def screen_time(self, sequence):
        """How long each character is on screen in a sequence and how long each speaks
        (GetScreenTime): [{"id", "name", "seen", "speaks"}] in seconds, the most seen
        first."""
        return json.loads(self.query(screen_time=ctl.GetScreenTime(sequence=sequence)).json)

    def find_readings(self, sequence=0, scope="scene", close=True, camera="both", shots=(), who="", marked=None, within=None):
        """Performance search (FindReadings): every reading of the words between
        `sequence`'s marks (0: the record monitor's) in the takes of the marked take's
        "setup", its "scene" or the whole "project" ("none": only the marked words),
        close readings too unless `close` is False; camera ("both", "on", "off"), shots
        and who (a character's name) say which are "kept". {"marked": {...},
        "readings": [{"clip", "name", "setup", "take", "start", "end", "said", "score",
        "status", "n", "media", "t0", "t1", "camera", "people", "kept"}], "unread"}.
        `within`: (from, to) in the sequence's flicks, for the words between those
        places in place of the words between the marks, which stay as they are.
        `marked`: the "marked" of an earlier answer, for readings of those words though
        the marks have moved. An EngineError says what is missing (no marks, no words)."""
        q = ctl.FindReadings(sequence=sequence, scope=scope, close=close, camera=camera, shots=list(shots), who=who, marked_json=json.dumps(marked) if marked else "")
        if within is not None:
            q.within_from, q.within_to = within
        return json.loads(self.query(find_readings=q).json)

    def cut_readings(self, readings, sequence=0, what="both", waveforms=True, head=None, tail=None, marked=None, dry_run=False):
        """Readings find_readings found cut in stacked on tracks of their own above the
        cut, the first lowest, each lined up with the cut's reading by its sound
        (CutReadings); `marked`: find_readings' "marked", so they are placed against the
        words they were found for (else the words between the marks now). One undo
        step. [{"name", "tracks", "by": "waveform" | "words", "match", "slip", "head",
        "tail"}]. With `dry_run` nothing is cut in: only how each lines up."""
        rs = [cmd.CutReading(clip=r["clip"], start=r["start"], end=r["end"]) for r in readings]
        c = cmd.CutReadings(sequence=sequence, readings=rs, what=what, waveforms=waveforms, head=head, tail=tail, marked_json=json.dumps(marked) if marked else "", dry_run=dry_run)
        return json.loads(self.command(cut_readings=c).result_json)["placed"]

    def try_reading(self, reading, sequence=0, what="both", marked=None, waveforms=True, slip=None, start_later=0, end_later=0):
        """A reading find_readings found put in the cut in place of the cut's own, lined
        up by its sound, as a preview (TryReading): commit() keeps it as one undo step,
        abort() drops it. Sent again while the preview is open it is put in anew:
        `start_later` and `end_later` (frames) move its start and its end, and `slip`
        (as answered before) saves comparing its sound again. {"tried" (False: it would
        be shorter than a frame or start before its take, nothing changed), "name",
        "at", "dur", "source_in", "slip", "match", "change", "label"}."""
        t = cmd.TryReading(sequence=sequence, reading=cmd.CutReading(clip=reading["clip"], start=reading["start"], end=reading["end"]), what=what,
                           marked_json=json.dumps(marked) if marked else "", waveforms=waveforms, start_later=start_later, end_later=end_later)
        if slip is not None:
            t.slip = slip
        return json.loads(self.command(try_reading=t).result_json)

    # Scenes in a cut (GetScenes in control.proto).

    @staticmethod
    def _scene_answers(answers):
        return [ctl.SceneAnswer(item=a[0], edge=a[1], how=a[2], track=a[3] if len(a) > 3 else 0) for a in answers]

    def scenes(self, sequence, unit=None, scene="", to=0, answers=()):
        """How a sequence's pieces group into scenes (GetScenes): {"entries" (the lowest
        picture track's pieces and gaps), "groups" (the scenes: "key", "name", "members",
        "start", "end", "takes", "borrowed", "by_hand"), "units" (the scenes and the
        runs of pieces in no scene between them: "group", "start", "end", "pieces"),
        "suggestions", "order", "plan" ("delta", "items", "own", "tabs": the overlaps
        and how each lands)}. With `unit` (its place in the units) or `scene` (its key),
        the plan is the cut with it at place `to` among the others; `answers`
        [(item, edge, how[, track])] say where overlaps with no room go."""
        q = ctl.GetScenes(sequence=sequence, scene=scene, to=to, answers=self._scene_answers(answers))
        if unit is not None:
            q.unit = unit
        return json.loads(self.query(scenes=q).json)

    def name_scene(self, name, items=(), scene="", sequence=0):
        """Give pieces of a cut (`items`, or all of scene `scene`'s) the scene `name` by
        hand (NameScene), one undo step; an empty name puts them back to what their
        takes' slates say."""
        return self.command(name_scene=cmd.NameScene(sequence=sequence, items=list(items), scene=scene, name=name))

    def join_scenes(self, scenes=(), items=(), sequence=0):
        """Make scenes of a cut (their keys) one, with every piece between them and the
        pieces `items` (JoinScenes), one undo step."""
        return self.command(join_scenes=cmd.JoinScenes(sequence=sequence, scenes=list(scenes), items=list(items)))

    def split_scene(self, item, sequence=0):
        """Split a scene at piece `item`: a new scene from it to the scene's end
        (SplitScene), one undo step."""
        return self.command(split_scene=cmd.SplitScene(sequence=sequence, item=item))

    def keep_scene_shots(self, scene, sequence=0):
        """Keep the shots scene `scene` took in from another as their own scene
        (KeepSceneShots), one undo step."""
        return self.command(keep_scene_shots=cmd.KeepSceneShots(sequence=sequence, scene=scene))

    def move_scene(self, to=0, unit=None, scene="", answers=(), sequence=0, at=None, sounds=""):
        """Move a scene (`scene`, its key; or `unit`, its place in scenes()'s units) to
        place `to` among the other units, with everything under it (MoveScene), one
        undo step. An overlap with no room where it lands needs an answer (`answers`:
        [(item, edge, how[, track])], how "track", "over", "straight" or "new"):
        without one nothing changes and the answer is {"moved": False, "ask": [the
        clashes]}; else {"moved": True, "label", "unit"}. With `at` (a time in the cut)
        the scene is cut out whole instead and moved there, the sound that ran over its
        edges cut: {"moved", "label", "by", "cut": [{"track", "label", "item", "edge",
        "by", "at", "now"}], "sounds"}, and with `sounds` "extend" (or the preference
        flow.scene_sounds) they are let run over again at once ("ran_over")."""
        m = cmd.MoveScene(sequence=sequence, scene=scene, to=to, answers=self._scene_answers(answers), cut_through=at is not None, sounds=sounds)
        if unit is not None:
            m.unit = unit
        if at is not None:
            m.at = at
        return json.loads(self.command(move_scene=m).result_json)

    def run_sounds_over(self, cut, sequence=0):
        """Let the sounds a scene's move cut at its edges (move_scene's "cut") run over
        again where their tracks have room (RunSoundsOver), one undo step:
        {"extended": [labels], "kept": [labels]}."""
        sounds = [cmd.CutSound(track=c["track"], at=c["now"], edge=c["edge"], by=c["by"]) for c in cut]
        return json.loads(self.command(run_sounds_over=cmd.RunSoundsOver(sequence=sequence, sounds=sounds)).result_json)

    # Super tracks (GetSuperTracks in control.proto).

    def super_tracks(self, sequence):
        """A sequence's super tracks and how its tracks fold into lanes for you
        (GetSuperTracks): {"groups": [{"id", "name", "tracks", "label", "collapsed",
        "cuts", "partial"}], "collapsed", "hidden", "chosen", "by_kind", "lanes": [each
        collapsed one: {"group", "lead", "tracks", "label", "segments", "beside",
        "same"}]}."""
        return json.loads(self.query(super_tracks=ctl.GetSuperTracks(sequence=sequence)).json)

    def make_super_track(self, tracks=(), name="", sequence=0, collapsed=None, by_kind=False):
        """Make a super track of `tracks` (two or more; none named: those whose selectors
        are on), kept together and collapsed into one lane unless `collapsed` is False
        (MakeSuperTrack), one undo step: {"id", "tracks", "off", "label"}. With
        `by_kind` the tracks are grouped as Picture, Dialogue and Music instead:
        {"made": [{"id", "name", "tracks"}], "label"}."""
        m = cmd.MakeSuperTrack(sequence=sequence, tracks=list(tracks), name=name, by_kind=by_kind)
        if collapsed is not None:
            m.collapsed = collapsed
        return json.loads(self.command(make_super_track=m).result_json)

    def dissolve_super_track(self, track=0, group=0, sequence=0):
        """Dissolve the super track `track` is in (or by its id, `group`): its tracks are
        ordinary tracks again (DissolveSuperTrack), one undo step."""
        return json.loads(self.command(dissolve_super_track=cmd.DissolveSuperTrack(sequence=sequence, track=track, group=group)).result_json)

    def name_super_track(self, name, track=0, group=0, sequence=0):
        """Name the super track `track` is in (or by its id); an empty name shows its
        tracks' own (NameSuperTrack), one undo step."""
        return json.loads(self.command(name_super_track=cmd.NameSuperTrack(sequence=sequence, track=track, group=group, name=name)).result_json)

    def collapse_super_track(self, track=0, group=0, collapsed=None, sequence=0):
        """Collapse the super track `track` is in (or by its id) into one lane, or expand
        it: `collapsed` True or False, None for the other of what it is
        (CollapseSuperTrack). Your view of the sequence, not an undo step.
        {"id", "collapsed", "off"}."""
        c = cmd.CollapseSuperTrack(sequence=sequence, track=track, group=group)
        if collapsed is not None:
            c.collapsed = collapsed
        return json.loads(self.command(collapse_super_track=c).result_json)

    def set_track_color(self, track, color=None, sequence=0):
        """Color a track (a color's name or "#rrggbb"), or take its color off (None), the
        tracks of its collapsed super track with it (SetTrackColor), one undo step:
        {"tracks" (those colored)}."""
        s = cmd.SetTrackColor(sequence=sequence, track=track, color=color or "")
        return json.loads(self.command(set_track_color=s).result_json)

    def set_track_selector(self, track, on=None, sequence=0):
        """Turn a track's selector on or off (None: the other of what it is), the
        selectors of its collapsed super track with it (SetTrackSelector):
        {"off" (the selectors off now), "tracks" (those turned)}."""
        s = cmd.SetTrackSelector(sequence=sequence, track=track)
        if on is not None:
            s.on = on
        return json.loads(self.command(set_track_selector=s).result_json)

    def script_said(self, sequence):
        """A cut beside the script (GetScriptSaid): {"script" (False: the project has
        none), "track", "scenes": [{"scene", "start", "end", "lines": [{"text", "who",
        "said", "first", "first_word"}]}]} for each scene of the cut the script has."""
        return json.loads(self.query(script_said=ctl.GetScriptSaid(sequence=sequence)).json)

    def words(self, clip=0, sequence=0, first=None, last=None, within=None):
        """The words said in a clip or a sequence, in its own time (GetWords): {"track",
        "rate", "words": [{"media", "index", "text", "said", "start", "end", "offset",
        "item"?, "bounds"?, "speaker"?}]}; with first and last (word numbers), "in" and "out" round
        those words as Mark in/out puts them (padded, no word clipped). A sequence's are its
        first transcribed sound track's; with within=(from, to) (flicks), the sound track
        with the most words in that stretch."""
        q = ctl.GetWords(clip=clip, sequence=sequence)
        if within is not None:
            q.within_from, q.within_to = within
        if first is not None:
            q.first, q.last = first, last
        return json.loads(self.query(words=q).json)

    def check_file_name(self, name):
        """Whether a name can be a file's as it is, on every system (CheckFileName):
        {"refused": why not, empty when it can; "made": the name the engine would make
        from it, each reserved character a -}."""
        r = self.query(file_name=ctl.CheckFileName(name=name))
        return {"refused": r.refused, "made": r.made}

    def edit_list(self):
        """The open project's edit list: {"rows": [{"id", "source": {"clip"} or
        {"sequence"}, "in", "out", "rate", "text", "tracks"}], "undo", "redo"}."""
        return json.loads(self.query(edit_list=ctl.GetEditList()).json)

    def _edit_list(self, **op):
        return json.loads(self.command(edit_list=ctl.EditList(**op)).result_json)

    def edit_list_add(self, clip=0, sequence=0, first=None, last=None, mark_in=None, mark_out=None, at=-1, tracks=()):
        """A row of a clip's or sequence's words at `at` (the end by default): words
        first to last (GetWords' numbers), padded as Mark in/out pads; else mark_in to
        mark_out; else its marks. Returns the list, "added" the new row's id."""
        a = ctl.EditListAdd(clip=clip, sequence=sequence, at=at, tracks=list(tracks))
        if first is not None:
            a.first, a.last = first, last
        if mark_in is not None:
            a.mark_in, a.mark_out = mark_in, mark_out
        return self._edit_list(add=a)

    def edit_list_remove(self, ids):
        return self._edit_list(remove=ctl.EditListRows(ids=list(ids)))

    def edit_list_move(self, ids, to=-1):
        """Rows `ids`, in that order, before the row at `to` of the list without them
        (-1: the end); every row's id with to=0 puts the list in that order."""
        return self._edit_list(move=ctl.EditListMove(ids=list(ids), to=to))

    def edit_list_insert(self, rows, at=-1):
        """Rows (as edit_list() gives them) put in at `at`, each a new id: a paste."""
        return self._edit_list(insert=ctl.EditListInsert(rows_json=json.dumps(list(rows)), at=at))

    def edit_list_cut_words(self, id, words):
        """Words of row `id` (numbered among its words) cut out: trimmed at its ends,
        split in two in its middle."""
        return self._edit_list(cut_words=ctl.EditListCutWords(id=id, words=list(words)))

    def edit_list_tracks(self, id, tracks=()):
        """The tracks row `id` brings; none: all its source has."""
        return self._edit_list(tracks=ctl.EditListTracks(id=id, tracks=list(tracks)))

    def edit_list_clear(self):
        return self._edit_list(clear=True)

    def edit_list_undo(self):
        """The last edit list change taken back (its own undo, not the project's)."""
        return self._edit_list(undo=True)

    def edit_list_redo(self):
        return self._edit_list(redo=True)

    def export_interchange(self, sequence, path, format="", start_timecode="", drop_frame=False, tracks=(), sound="", handles=0.0, unagreed_voices=""):
        """Write a sequence for another edit system: "otio", "edl", "xml", "fcpxml", "aaf", or
        "ale" (a log of the clips it uses) (by the path's extension if not given). An AAF's `sound` is "embed" (the default),
        "beside" (WAV files next to it) or "link"; `handles` seconds of media either side
        of each sound clip (0 for 2). Returns {"files": [...], "format", "sequence",
        "report": {"notes": [{"what", "count", "examples"}]}}: what it could not carry. A
        sequence holding synthetic speech in voices whose speakers are not marked as
        agreeing is not written unless `unagreed_voices` is "go": the answer is then
        {"ask": "unagreed_voices", "voices", "text", "choices"}."""
        return json.loads(self.command(export_interchange=cmd.ExportInterchange(
            sequence=sequence, path=path, format=format, start_timecode=start_timecode, drop_frame=drop_frame, tracks=list(tracks),
            sound=sound, handles=handles, unagreed_voices=unagreed_voices)).result_json)

    def render_timeline(self, sequence, start=0, end=0, needing=False):
        """Render a sequence's stretches in [start, end) flicks (end 0: its end) into the
        render cache, those not rendered yet (`needing`: only those the render bar marks
        yellow or red). Returns {"queued", "rendered", "jobs"}."""
        return json.loads(self.command(render_timeline=cmd.RenderTimeline(sequence=sequence, **{"from": start}, to=end, needing=needing)).result_json)

    def render_items(self, sequence, items):
        """Render picture items with their effects, kept with their alpha (item renders),
        to play in their place. Returns {"queued", "rendered", "skipped", "jobs"}."""
        items = [items] if isinstance(items, int) else list(items)
        return json.loads(self.command(render_items=cmd.RenderItems(sequence=sequence, items=items)).result_json)

    def delete_unused_renders(self, confirm=False, recent=False, claim=""):
        """Clean up the render cache by its rules (unclaimed renders, then recent ones while
        over the cap), or everything unclaimed and recent (`recent`), or one claim's
        renders (`claim`). Over renders.ask_gb it waits for `confirm`. Returns {"deleted",
        "bytes", "asked", "would", "lines"}."""
        return json.loads(self.command(delete_unused_renders=cmd.DeleteUnusedRenders(confirm=confirm, recent=recent, claim=claim)).result_json)

    def render_cache(self):
        """The render cache: {"dirs", "used", "cap", "drive_size", "drive_free", "claimed",
        "recent", "unclaimed", "rows": [...], "low_space", "rules", "ask"}."""
        return json.loads(self.command(get_render_cache=cmd.GetRenderCache()).result_json)

    def begin_drag(self, sequence, items=(), clips=(), grab=0, grab_track=0, duplicate=False):
        """A drag on a timeline taking hold: the sequence's `items` (moved, or copied with
        `duplicate`), or `clips` from outside laid end to end, each a clip or sequence id,
        or a dict {"clip", "source_in", "source_out"} or {"clip", "marks": True}. `grab`:
        where the pointer took hold (flicks: sequence time for items; how far into the
        clips for clips), `grab_track` the track it took hold on. Returns {"drag", "dur",
        "pieces"}."""
        cl = []
        for c in clips:
            c = {"clip": c} if isinstance(c, int) else dict(c)
            cl.append(cmd.DragClip(clip=c["clip"], source_in=c.get("source_in", 0), source_out=c.get("source_out", 0), marks=bool(c.get("marks"))))
        q = cmd.BeginDrag(sequence=sequence, items=list(items), clips=cl, grab=int(grab), grab_track=grab_track, duplicate=duplicate)
        return json.loads(self.command(begin_drag=q).result_json)

    def update_drag(self, drag, at, track=0, mode="overwrite", beyond=0, beyond_kind="", hold_time=False, snap=False, snap_reach=0, playhead=None):
        """Where the drag lands with the pointer at `at` flicks over `track` (0: none;
        past the last track of `beyond_kind`, "video" or "audio", by `beyond`), as `mode`
        ("overwrite" or "insert") says: the Proposal, made in the engine's preview."""
        q = cmd.UpdateDrag(drag=drag, at=int(at), track=track, beyond=beyond, beyond_kind=beyond_kind, mode=mode, hold_time=hold_time,
                           snap=snap, snap_reach=int(snap_reach), playhead=int(playhead or 0), has_playhead=playhead is not None)
        return json.loads(self.command(update_drag=q).result_json)

    def commit_drag(self, drag, match_first=""):
        """Let go: the drag's edit kept as one undo step, or nothing if it was refused.
        Returns {"committed", "label", "reason", "proposal"}. Clips dropped into an
        empty sequence whose first clip has another size or rate: the sequence matched
        to it first or kept, as `match_first` ("match" or "keep") says, else the
        preference "shell.match_first_clip" ("matched": the format as said); told to
        ask, nothing is kept, the drag stays under way and the answer is {"committed":
        False, "ask": "match_first", "clip", "sequence", "text", "choices"}. A sequence
        of another frame rate dropped into an empty one asks "match_rate" the same way:
        with `match_first` "match" the empty one takes its rate and size first."""
        return json.loads(self.command(commit_drag=cmd.CommitDrag(drag=drag, match_first=match_first)).result_json)

    def cancel_drag(self):
        """The drag dropped: nothing changes."""
        return json.loads(self.command(cancel_drag=cmd.CancelDrag()).result_json)

    def into_sync(self, items, slip=False, label=""):
        """Pieces out of sync with their linked ones (their editbrain.out_of_sync) put back,
        one undo step: moved by the offset into line, or with `slip` their content slipped
        where they are. Returns {"fixed", "skipped"}."""
        return json.loads(self.command(into_sync=cmd.IntoSync(items=list(items), slip=slip, label=label)).result_json)

    def measure_machine(self, stop=False, forget=False):
        """System analytics: this machine's limits measured on the open project's footage
        (decoding each kind of picture on every thread, the GPU compositing, media
        locations' read speeds), in a thread of the engine's own (status analytics says its
        progress); `stop` stops it; `forget` forgets the results. Returns {"started", "kinds"},
        {"stopping"} or {"forgot"}."""
        return json.loads(self.command(measure_machine=cmd.MeasureMachine(stop=stop, forget=forget)).result_json)

    def analytics(self):
        """What System analytics measured: {"results" (or None; with "machine" and
        "gpu_memory", bytes), "lines" (in plain words, at the open sequence's rate),
        "measuring", "failed", "fps", "other_machine" (where the results, or the speeds
        the engine measured as it played, were measured when not this machine; else ""),
        "this_machine"}."""
        return json.loads(self.command(get_analytics=cmd.GetAnalytics()).result_json)

    def delete_renders(self, sequence, start=0, end=0):
        """Delete the renders of a sequence's stretches in [start, end) flicks. Returns
        {"deleted", "bytes"}."""
        return json.loads(self.command(delete_renders=cmd.DeleteRenders(sequence=sequence, **{"from": start}, to=end)).result_json)

    def render_bar(self, sequence):
        """A sequence's render bar: {"stretches": [{"from", "to", "state", "why"}],
        "version"}; states rendered, rendering, queued, may, will."""
        return json.loads(self.command(get_render_bar=cmd.GetRenderBar(sequence=sequence)).result_json)

    def import_interchange(self, path, format="", rate=None, name="", bin=0):
        """Make an OTIO, EDL, FCP 7 XML or AAF into a new sequence of the project's clips, one undo step;
        an EDL needs its `rate` (num, den). Returns {"sequence", "placed", "missing",
        "format", "report"}."""
        num, den = rate or (0, 0)
        return json.loads(self.command(import_interchange=cmd.ImportInterchange(
            path=path, format=format, rate_num=num, rate_den=den, name=name, bin=bin)).result_json)

    def make_sequence_from_edit_list(self, name, bin=0):
        """A new sequence of the edit list's rows end to end, one undo step, put in bin
        `bin` if given; its id."""
        return self.command(make_sequence_from_edit_list=ctl.MakeSequenceFromEditList(name=name, bin=bin)).created

    def delete_transcript(self, media):
        """Delete these media keys' transcripts, fixes and all; refused for one being
        transcribed. Returns {"deleted": n}."""
        media = [media] if isinstance(media, str) else list(media)
        return json.loads(self.command(delete_transcript=ctl.DeleteTranscript(media=media)).result_json)

    def cancel_transcribe(self, media=()):
        """Stop transcription of these media keys (all if none), queued or running; a
        transcript there was is left as it was. Returns {"cancelled": n}."""
        media = [media] if isinstance(media, str) else list(media)
        return json.loads(self.command(cancel_transcribe=ctl.CancelTranscribe(media=media)).result_json)

    def cancel_ingest(self, library="", jobs=(), of=()):
        """Stop ingest jobs not finished, of `library` ("" every library), those of `jobs`
        (ids; none: all), or with `of` those jobs of whichever libraries, [(library,
        job)]: queued ones leave the queue, running ones stop part way. Returns how many
        were canceled."""
        r = self.command(cancel_ingest=ctl.CancelIngest(library=str(library), jobs=list(jobs), of=[ctl.IngestJobRef(library=str(l), job=int(j)) for l, j in of]))
        return json.loads(r.result_json)["cancelled"]

    def pause_ingest(self, paused=True):
        """Pause ingest (the files ingesting finish, no other starts, in any library), or
        with paused False resume it; status().ingest_paused says which."""
        return self.command(pause_ingest=ctl.PauseIngest(paused=paused))

    def fast_track_ingest(self, on=True):
        """Fast-track ingest ("I'm not editing"): camera files decoded on the graphics
        card, the transcodes at normal priority and more at once while cores are idle,
        transcription, proxies and new thumbnails waiting until they are done; with on
        False (or by itself once the ingest is done) back to normal.
        status().ingest_fast_track says which."""
        return self.command(fast_track_ingest=ctl.FastTrackIngest(on=on))

    def relink_media(self, from_, to, label=""):
        """Move the open project from one media key to another: clips' tracks and items
        placed straight from it play `to` instead, one undo step. Returns {"clips": n,
        "items": n}, how many changed."""
        r = self.command(relink_media=ctl.RelinkMedia(to=to, label=label, **{"from": from_}))
        return json.loads(r.result_json) if r.result_json else {}

    def stop_engine(self):
        """Stop the engine: unfinished ingest, proxies and renders canceled, the project
        closed (every change is saved already), then it exits. Returns what was canceled,
        {"ingest": n, "renders": n}."""
        r = self.command(stop_engine=cmd.StopEngine())
        return json.loads(r.result_json)["cancelled"]

    def remove_library(self, library):
        """An empty library's folder into the Trash, no longer listed; refused while it
        holds files or is being ingested into. Returns where it went."""
        r = self.command(remove_library=cmd.RemoveLibrary(library=library))
        return json.loads(r.result_json)["trashed"]

    def adopt_library(self, library):
        """Make a library (all its parts) the open project's own: what it ingests into from
        now on. Refused while another project found has it as its own, or a part is not
        there. Returns {"library", "was": the library the project had, or None}."""
        r = self.command(adopt_library=cmd.AdoptLibrary(library=library))
        return json.loads(r.result_json)

    def search_words(self, text, limit=0, speaker=""):
        """Where `text` is said in the open project's clips (this machine's word index):
        {"hits": [{"clip", "name", "media", "first", "last" (rows of the clip's words),
        "text", "before", "after", "in", "out" (flicks in the clip), "speaker"}], "more",
        "indexed", "pending"}. The words in order, case and punctuation aside, the last a
        prefix; with `speaker` (a name), only runs that speaker says."""
        return json.loads(self.query(search_words=ctl.SearchWords(text=text, limit=limit, speaker=speaker)).json)

    def titler(self, op, doc=None, clip=0, width=1920, height=1080, frame=0, layer="", anchor=None, fps=0.0, values=None):
        """A Titler document (`doc`, a dict, or title clip `clip`'s) for the Titler
        (docs/titler-spec.md): op "render" -> (json, premultiplied RGBA bytes, width,
        height); "layout" -> each layer's ink box, anchor and units in pixels; "fonts" ->
        [[family, [styles]]]; "check" -> {"ok", "error"?, "notdef"}; "set_anchor" -> the
        document with `layer`'s anchor set to `anchor` ("top_left" or [x, y]), drawing
        where it did; "fill" -> the document with its preset fields `values` set;
        "scripts" -> {"has", "held"}; "hold" -> the document with its scripts held as
        from elsewhere; "script_examples" -> {"text": [[name, code]], "title": [...]}."""
        q = ctl.TitlerQuery(op=op, doc_json=json.dumps(doc) if doc is not None else "", clip=clip, width=width, height=height, frame=frame,
                            layer=layer, anchor_json=json.dumps(anchor) if anchor is not None else "", fps=fps,
                            values_json=json.dumps(values) if values is not None else "")
        r = self.query(titler=q)
        if op == "particles":
            return r.rgba, r.width, r.height
        if op == "render":
            return json.loads(r.json or "{}"), r.rgba, r.width, r.height
        return json.loads(r.json) if r.json else None

    def title_presets(self):
        """The Titler's presets, built-in then saved (GetTitlePresets): [{"name", "title",
        "group", "about", "saved", "fields": [{"key", "type", "label", "default"}]}]."""
        return json.loads(self.query(title_presets=ctl.GetTitlePresets()).json)["presets"]

    def title_preset(self, name, values=None):
        """Preset `name`'s document, its fields `values` ({field: value}) filled, the
        rest at their defaults (GetTitlePresets)."""
        q = ctl.GetTitlePresets(name=name, values_json=json.dumps(values) if values else "")
        return json.loads(self.query(title_presets=q).json)["doc"]

    def save_title_preset(self, name, doc=None, clip=0, group=""):
        """Title document `doc` (else title clip `clip`'s) saved as a preset named `name`
        (made fit for a file), listed after the built-in ones (SaveTitlePreset):
        {"name" ("saved:<name>"), "title", "path"}."""
        r = self.command(save_title_preset=ctl.SaveTitlePreset(name=name, doc_json=json.dumps(doc) if doc is not None else "", clip=clip, group=group))
        return json.loads(r.result_json)

    def remove_title_preset(self, name):
        """A saved preset ("saved:<name>") removed (RemoveTitlePreset)."""
        return json.loads(self.command(remove_title_preset=ctl.RemoveTitlePreset(name=name)).result_json)

    def make_title(self, name="", doc=None, preset="", values=None, content="", bin=0, cut_in=False, length=0, hold_scripts=False):
        """A new Titler title (MakeTitle): a title clip with document `doc` (else preset
        `preset`'s with `values` filled, else one line of text, `content` or its name),
        its own file in the project's library, put at the end of bin `bin` and, with
        `cut_in`, cut in at the record playhead: one undo step. Its scripts are run
        first (held, with `hold_scripts`, until the person runs them). Not inside a
        transaction. {"clip", "name", "cut", "file", "script_errors"}."""
        r = self.command(make_title=ctl.MakeTitle(name=name, doc_json=json.dumps(doc) if doc is not None else "", preset=preset,
                                                  values_json=json.dumps(values) if values else "", content=content, bin=bin, cut_in=cut_in,
                                                  length=length, hold_scripts=hold_scripts))
        return json.loads(r.result_json)

    def cut_title_in(self, clip):
        """Title clip `clip` cut in at the record playhead for its length, on the lowest
        picture track above the first that is free there, one added if none is
        (CutTitleIn): {"track", "at", "dur"}."""
        return json.loads(self.command(cut_title_in=ctl.CutTitleIn(clip=clip)).result_json)

    def keep_title(self, clip, doc):
        """Title clip `clip`'s document set to `doc` where it differs and its file made
        to follow (KeepTitle; a clip with no file is given one). Not inside a
        transaction. What happened to the file, as sync_title_files says it."""
        return json.loads(self.command(keep_title=ctl.KeepTitle(clip=clip, doc_json=json.dumps(doc))).result_json)["file"]

    def sync_title_files(self, clips):
        """The title clips among `clips` and their files brought together
        (SyncTitleFiles): {what: how many}, what being "written", "taken" (a file
        changed elsewhere taken into its clip), "both" (changed in both places: the
        clip's kept, the file's saved beside it), "same", "attached" or "". Not inside
        a transaction."""
        return json.loads(self.command(sync_title_files=ctl.SyncTitleFiles(clips=list(clips))).result_json)

    def import_title_file(self, path, bin=0):
        """A title file (.ebtitle) brought in as a title clip pointing at it, put at the
        end of bin `bin` (ImportTitleFile); its scripts are held. Not inside a
        transaction. {"clip", "name", "file"}."""
        return json.loads(self.command(import_title_file=ctl.ImportTitleFile(path=str(path), bin=bin)).result_json)

    def title_files(self, library=""):
        """The title files of a library (the open project's, if not named), from
        GetTitleFiles: {"library", "files": [{"library", "part", "path", "file", "name",
        "modified", "clips"}]}."""
        return json.loads(self.query(title_files=ctl.GetTitleFiles(library=library)).json)

    def remove_title_file(self, library, part, path):
        """A title file (as title_files lists it) put in the trash (RemoveTitleFile);
        refused while a title of the open project is kept in it."""
        return json.loads(self.command(remove_title_file=ctl.RemoveTitleFile(library=library, part=part, path=path)).result_json)

    def run_title_scripts(self, doc=None, clip=0, length=0, fps=0.0, force=False):
        """A title's Python scripts run over `length` frames where they changed (all of
        them with `force`; never one held as from elsewhere), by RunTitleScripts:
        {"doc": the document with what they worked out, "errors": [{"where", "message",
        "line", "text"}], "ran", "length", "fps"}. With no `length`: the document's
        duration_frames, else title clip `clip`'s length at the record monitor's rate,
        else 240. Nothing in the project changes."""
        q = ctl.RunTitleScripts(doc_json=json.dumps(doc) if doc is not None else "", clip=clip, length=length, fps=fps, force=force)
        return json.loads(self.query(run_title_scripts=q).json)

    def credits_from_file(self, path):
        """Credits text (the lines a preset's "credits" field takes) from a text file,
        or from a CSV or tab-separated one a row at a time (GetCredits)."""
        return self.query(credits=ctl.GetCredits(path=str(path))).text

    def render_roll(self, clip=0, doc=None, path="", size=(0, 0), rate=(0, 0), frames=0, bin="", name="", cut_in=False):
        """Title clip `clip` (or document `doc`; with both, the document is drawn and
        the clip gives its name) written to a movie with its alpha, ProRes 4444
        (RenderRoll): a roll or crawl until its last has gone, or `frames` of any
        title, at `size` and `rate` (else the record monitor's sequence's). To
        `path` (else "<name> roll.mov" in the output folder), or with `bin` brought into
        that bin of the project and, with `cut_in`, cut in at the record playhead.
        Answered at once: {"job", "path"}; roll_jobs(job) and status().rolls follow it."""
        r = self.command(render_roll=ctl.RenderRoll(clip=clip, doc_json=json.dumps(doc) if doc is not None else "", path=str(path), width=size[0], height=size[1],
                                                    rate_num=rate[0], rate_den=rate[1], frames=frames, bin=bin, name=name, cut_in=cut_in))
        return json.loads(r.result_json)

    def cancel_render_roll(self, job=0):
        """Stop a roll render not finished (0: all of them). How many were told."""
        return json.loads(self.command(cancel_render_roll=ctl.CancelRenderRoll(job=job)).result_json)["cancelled"]

    def roll_jobs(self, job=0):
        """This session's roll renders, newest first, or one (GetRollJobs): [{"job",
        "name", "path", "state" ("rendering", "done" or "failed"), "stage", "done",
        "total", "error", "clip", "cut", "seconds"}]."""
        return json.loads(self.query(roll_jobs=ctl.GetRollJobs(job=job)).json)

    def wait_roll(self, job, timeout=3600.0):
        """A roll render's row of roll_jobs once it has ended (done or failed)."""
        t0 = time.monotonic()
        while True:
            row = self.roll_jobs(job)[0]
            if row["state"] != "rendering" or time.monotonic() - t0 > timeout:
                return row
            time.sleep(0.1)

    def make_particles(self, look="snow", name="", seconds=0.0, bin=0, cut_in=False, rate=(0, 0)):
        """A new particle clip (MakeParticles): a clip that plays no file, its particles
        worked out by the engine at every frame from the document on it (the clip
        property "editbrain.particles"). `look` is one particles_looks() lists, `name`
        the clip's (else the look's title), `seconds` its length (else ten), counted in
        frames at `rate` (else the record monitor's sequence's, else 24). Put in bin
        `bin` and, with `cut_in`, cut in at the record playhead as cut_title_in does
        where the record monitor has a sequence and is still. One undo step. Returns
        {"clip", "name", "cut"}."""
        r = self.command(make_particles=ctl.MakeParticles(look=look, name=name, seconds=seconds, bin=bin, cut_in=cut_in, rate_num=rate[0], rate_den=rate[1]))
        return json.loads(r.result_json)

    def particles_looks(self):
        """The looks a particle clip can start from, built-in then the person's own
        (GetParticlesLooks): [{"name" (a saved one's is "mine:<name>"), "title",
        "music" (drawn from a sound: listen_particles first), "mine"}]."""
        return json.loads(self.query(particles_looks=ctl.GetParticlesLooks()).json)["looks"]

    def particles_look(self, name, frames=0, seed=0):
        """A look's document, `frames` long (else 240) and thrown by `seed` (else 1)."""
        return json.loads(self.query(particles_looks=ctl.GetParticlesLooks(name=name, frames=frames, seed=seed)).json)["doc"]

    def set_particles_look(self, clip, look):
        """Particle clip `clip` given another look (SetParticlesLook): its settings the
        look's, its length and seed kept, where its particles come from kept if placed
        or tracked. One undo step. Returns the clip's document."""
        return json.loads(self.command(set_particles_look=ctl.SetParticlesLook(clip=clip, look=look)).result_json)

    def set_particles_sprite(self, clip, kind, path="", size=0, frames=0):
        """What particle clip `clip`'s particles are drawn as (SetParticlesSprite):
        `kind` "dot" (soft dots), "puff", "star", "flake", "leaf" or "ring" (built
        in), "file" (`path`, a PNG with alpha) or "clip" (`path`, a movie: its first
        `frames` frames, else 48, `size` pixels wide, else 128, made into pictures in
        this machine's data folder once and played per particle). One undo step; not
        inside a transaction. Returns the clip's document."""
        r = self.command(set_particles_sprite=ctl.SetParticlesSprite(clip=clip, kind=kind, path=str(path), size=size, frames=frames))
        return json.loads(r.result_json)

    def save_particles_look(self, name, clip=0, doc=None):
        """Particle clip `clip`'s settings (or document `doc`) saved as a look of the
        person's own called `name` (SaveParticlesLook): how it looks, not where or
        when. Returns {"name": "mine:<name>", "title", "path"}."""
        r = self.command(save_particles_look=ctl.SaveParticlesLook(name=name, clip=clip, doc_json=json.dumps(doc) if doc is not None else ""))
        return json.loads(r.result_json)

    def remove_particles_look(self, name):
        """A saved look ("mine:<name>") removed: its file is deleted, and clips made
        with it keep their particles (RemoveParticlesLook)."""
        return json.loads(self.command(remove_particles_look=ctl.RemoveParticlesLook(name=name)).result_json)

    def listen_particles(self, item=0, source="heard"):
        """The sound under a particle clip's item worked out frame by frame and kept on
        the clip (ListenParticles), so any look can follow it and the music looks are
        drawn from it: `item` in the record monitor's sequence (0: the particle clip
        under the record playhead), `source` "heard" (the mix as heard) or "all" (every
        track). Answered at once: the job's id; particles_jobs(job) and
        status().particles follow it. Kept as one undo step."""
        return json.loads(self.command(listen_particles=ctl.ListenParticles(item=item, source=source)).result_json)["job"]

    def bake_particles(self, item=0, form="", folder="", cut_in=False):
        """A particle clip's item written to media at the record monitor's sequence's
        size and rate and brought into the bin "Baked", its recipe kept on the baked
        clip (BakeParticles). `form` "prores": ProRes 4444 with its alpha, made in a
        working folder that is removed once it is in the library; with `cut_in` it
        takes the particle clip's place in the cut (a glowing look keeping the Add
        blend), one undo step. "dnxhr": DNxHR and a DNxHR matte for another editor,
        left in `folder` (else the output folder) with the recipe beside them. With
        `folder`, a ProRes bake is left there too. With no `form` nothing is done:
        {"ask": "form", "text", "choices": [[form, what it is]]}. Else answered at once: {"job", "name"};
        particles_jobs(job) and status().particles follow it."""
        return json.loads(self.command(bake_particles=ctl.BakeParticles(item=item, form=form, folder=str(folder), cut_in=cut_in)).result_json)

    def cancel_particles_job(self, job=0):
        """Stop a listen or a bake not finished (0: all of them). How many were told."""
        return json.loads(self.command(cancel_particles_job=ctl.CancelParticlesJob(job=job)).result_json)["cancelled"]

    def particles_jobs(self, job=0):
        """This session's listens and bakes, newest first, or one (GetParticlesJobs):
        [{"job", "kind" ("listen" or "bake"), "name", "particles", "state" ("working",
        "done" or "failed"), "stage", "done", "total", "error", "seconds"; a listen's
        "frames" and "beats"; a bake's "form", "picture", "matte", "recipe", "clip" and
        "cut"}]."""
        return json.loads(self.query(particles_jobs=ctl.GetParticlesJobs(job=job)).json)

    def wait_particles(self, job, timeout=3600.0, tick=None):
        """A particle job's row of particles_jobs once it has ended (done or failed);
        `tick()` is called while it waits."""
        t0 = time.monotonic()
        while True:
            row = self.particles_jobs(job)[0]
            if row["state"] != "working" or time.monotonic() - t0 > timeout:
                return row
            if tick is not None:
                tick()
            time.sleep(0.05)

    def fix_words(self, words, label=""):
        """Fix words of transcripts (FixWords), one step of the fixes' own undo called
        `label`: `words` is [{"media", "index", and any of "text" (typed over; "" as the
        transcriber heard it), "removed" (taken out, or not), "suspect" (why; "" not
        suspect), "speaker" (its number; negative: no one), "restore" (back as heard:
        not taken out, typed over or suspect), "keep" (no longer suspect)}]. Kept in the
        takes' transcripts; answered once they are written and indexed again.
        {"label" (None: nothing was to change), "words"}."""
        fixes = []
        for w in words:
            f = cmd.WordFix(media=w["media"], index=w["index"], restore=bool(w.get("restore")), keep=bool(w.get("keep")))
            for k in ("text", "removed", "suspect", "speaker"):
                if w.get(k) is not None:
                    setattr(f, k, w[k])
            fixes.append(f)
        return json.loads(self.command(fix_words=cmd.FixWords(words=fixes, label=label)).result_json)

    def mark_suspect_words(self, media=(), clip=0, sequence=0, dry_run=False):
        """Find the words likely not speech (heard unsure, quieter than the clip's
        speech, said over and over) in the transcripts of `media` (keys), or among the
        words a clip or a sequence shows, and point them out (each word's "suspect"), one
        step of the fixes' undo; `dry_run` only finds them. {"label", "words":
        [{"media", "index", "why"}]}."""
        media = [media] if isinstance(media, str) else list(media)
        r = self.command(mark_suspect_words=cmd.MarkSuspectWords(media=media, clip=clip, sequence=sequence, dry_run=dry_run))
        return json.loads(r.result_json)

    def set_word_speaker(self, words, name):
        """Say who speaks words ([(media key, index)]): the speaker called `name` (case
        aside) in each transcript, added where it has none of that name. One step of the
        fixes' undo. {"label", "words", "name"}."""
        refs = [cmd.WordRef(media=m, index=i) for m, i in words]
        return json.loads(self.command(set_word_speaker=cmd.SetWordSpeaker(words=refs, name=name)).result_json)

    def rename_speaker(self, media, index, name):
        """Name speaker `index` of media key `media`'s transcript: kept there, so every
        project using the take has it. One step of the fixes' undo (none when it is the
        name already). {"label", "was", "name"}."""
        return json.loads(self.command(rename_speaker=cmd.RenameSpeaker(media=media, index=index, name=name)).result_json)

    def name_speakers_from_script(self, scene="", clips=(), dry_run=False):
        """Name the speakers of the takes lined up with the script as the script has them
        (NameSpeakersFromScript): scene `scene`'s (every scene's, with ""), or `clips` of
        it. A line's words are its character's; a voice not named yet takes the character
        most of its lines belong to; what was said by hand stays. One step of the fixes'
        undo; `dry_run` only says what would change. The engine does this itself as takes
        are lined up (the preference transcript.speakers_from_script, false: not).
        {"label", "takes": [{"media", "words", "named"}], "words"}."""
        r = self.command(name_speakers_from_script=cmd.NameSpeakersFromScript(scene=str(scene), clips=list(clips), dry_run=dry_run))
        return json.loads(r.result_json)

    def undo_word_fix(self):
        """Undo the last transcript fix, by any client, in any transcript: its label, or
        None if there is none."""
        return json.loads(self.command(undo_word_fix=cmd.UndoWordFix()).result_json)["label"]

    def redo_word_fix(self):
        """Redo the transcript fix last undone: its label, or None."""
        return json.loads(self.command(undo_word_fix=cmd.UndoWordFix(redo=True)).result_json)["label"]

    def word_fixes(self):
        """The transcript fixes that can be undone and redone (GetWordFixes): {"undo":
        [labels, the last the next undone], "redo": [labels]}."""
        return json.loads(self.query(word_fixes=ctl.GetWordFixes()).json)

    def word_pauses(self, clip=0, sequence=0, least=None):
        """The pauses between a clip's or a sequence's words (GetPauses), those of
        `least` flicks or more (0.4 s unless given): {"track", "rate", "least", "pauses":
        [{"row" (the word it comes before, as words() numbers them), "from", "to", "in",
        "out" (what remove_pauses takes out; None when the padding fills it)}]}."""
        return json.loads(self.query(pauses=ctl.GetPauses(clip=clip, sequence=sequence, least=least)).json)

    def remove_pauses(self, rows=(), close=False, sequence=0, least=None):
        """Take pauses out of the record monitor's sequence (or `sequence`), on the tracks
        whose selectors are on: those before the words numbered `rows` (word_pauses'
        "row"), or with none every pause of `least` or more; a hole left, or with `close`
        closed up. The padding round each word is kept. One undo step that also clears
        the marks. {"sequence", "pauses", "flicks", "spans", "tracks"}."""
        r = self.command(remove_pauses=cmd.RemovePauses(sequence=sequence, rows=list(rows), close=close, least=least))
        return json.loads(r.result_json)

    def load_script(self, path="", text="", how="", dry_run=False, pdf_tool="", ocr=True):
        """Load the project's script (LoadScript) from a file (`path`: a PDF, Final Draft
        .fdx, Fountain .fountain or .spmd, or text) or from pasted `text`: read into
        scenes of lines and kept in the project with the file, one undo step. Over a
        script already there it is a new draft, or more of it when the script has
        numbered scenes the file has not (`how` "add" or "replace" says which); each
        scene keeps its takes. Answered once the script is in. `pdf_tool` ("poppler",
        "qt") says what reads a PDF's words; without `ocr` its scanned pages are not
        read from their pictures. {"script", "title", "kind", "scenes",
        "total", "added", "scanned", "label"}; with `dry_run` nothing is kept and it is
        {"read": the script as read}."""
        r = self.command(load_script=cmd.LoadScript(path=str(path) if path else "", text=text or "", how=how, dry_run=dry_run, pdf_tool=pdf_tool, no_ocr=not ocr))
        return json.loads(r.result_json)

    def script(self, scene="", lines=False):
        """The project's script and its scenes (GetScript): {"script" (0: none), "title",
        "kind", "source", "file", "pdf_pages", "scenes": [{"key", "number", "heading",
        "pages", "title", "who", "bin", "from", and with `lines` "lines"}]}; with
        `scene` (a scene's key) also "scene": {"key", "place", "lines", "bin", "takes"}."""
        return json.loads(self.query(script=ctl.GetScript(scene=str(scene), lines=lines)).json)

    def add_scene_takes(self, scene, clips):
        """Make clips a scene's takes (AddSceneTakes), one undo step; those its takes
        already, and anything not a clip, are left out. {"added", "refused": [{"clip",
        "why"}], "bin"}."""
        return json.loads(self.command(add_scene_takes=cmd.AddSceneTakes(scene=str(scene), clips=list(clips))).result_json)

    def remove_scene_takes(self, scene, clips):
        """Take takes off a scene (RemoveSceneTakes), one undo step; the clips stay in
        their bins. {"removed"}."""
        return json.loads(self.command(remove_scene_takes=cmd.RemoveSceneTakes(scene=str(scene), clips=list(clips))).result_json)

    def line_up_takes(self, scene, clips=(), again=False):
        """Line a scene's takes up with its lines in the background (LineUpTakes): those
        not lined up yet, or with `again` all of them (or `clips`). The engine does this
        itself whenever takes are added or their words or the scene's lines change
        (wait_line_up waits for it), so this is for lining up afresh or taking up at once
        what a cancel left. status().line_up says how far it has got, scene_takes reads
        them back, cancel_line_up stops it. {"scene", "takes": how many are being lined
        up}."""
        return json.loads(self.command(line_up_takes=cmd.LineUpTakes(scene=str(scene), clips=list(clips), again=again)).result_json)

    def cancel_line_up(self, scene=""):
        """Stop lining takes up (CancelLineUp), a scene's or every scene's: how many
        takes were left. What was done stays; those left are not taken up by the engine
        until that scene's takes, their words or its lines change again."""
        return json.loads(self.command(cancel_line_up=cmd.CancelLineUp(scene=str(scene))).result_json)["cancelled"]

    def wait_line_up(self, timeout=None, every=0.05):
        """Wait until no take is being lined up, nor any scene waiting to be looked at
        (after takes added, a transcript or the script changed). TimeoutError past
        `timeout` seconds."""
        t0 = time.monotonic()
        while True:
            st = self.status()
            if not st.HasField("line_up"):
                return
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"takes still being lined up after {timeout} s: {st.line_up.left} left")  # not text
            time.sleep(every)

    def scene_takes(self, scene):
        """A scene's takes as they are lined up with its lines (GetSceneTakes): {"scene",
        "bin", "nearly", "lining_up", "takes": [{"clip", "name", "setup", "short",
        "words", "passes" (None until lined up; each {"n", "start", "end", "first",
        "last", "covers", "summary", "lines": {line: {"status", "base", "said", ...}},
        "ad_libs"}), "best": {line: pass}, "pages": the pages it says a speech on (None
        until lined up), "notes": {pass: note}}], "setups": its setups in the order they
        run across, "order": the order every scene follows ("name", "start_left" or
        "start_right": the preference "page.order_setups"), "own_order": whether the
        scene has an order of its own instead}."""
        return json.loads(self.query(scene_takes=ctl.GetSceneTakes(scene=str(scene))).json)

    def show_take_place(self, scene, clip, place, n=None, find_only=False):
        """Load take `clip` of a scene in the source monitor at about the place in it
        that a place on the page comes to (ShowTakePlace). `place` is a line's number in
        the scene (as script() lists them) plus how far down that line: 12.5 is half way
        down line 12, and the line may be action or a heading. The time is worked out
        from where pass `n` (not given: the pass that says the lines nearest either side
        of the place) says the lines before and after. With `find_only` nothing is
        loaded. {"clip", "name", "pass", "at" (flicks in the take), "after", "before"
        (the lines said either side, None where there is none), "said"}."""
        m = cmd.ShowTakePlace(scene=str(scene), clip=clip, place=place, find_only=find_only)
        if n is not None:
            setattr(m, "pass", n)
        return json.loads(self.command(show_take_place=m).result_json)

    def set_pass_note(self, scene, clip, n, note):
        """Note pass `n` of take `clip` in a scene (SetPassNote), one undo step; an empty
        note takes it off."""
        return self.command(set_pass_note=cmd.SetPassNote(**{"scene": str(scene), "clip": clip, "pass": n, "note": note}))

    def suggest_takes(self, scene, limit=0):
        """The clips whose transcripts say a scene's lines and are not its takes yet
        (SuggestTakes): [{"clip", "name", "lines"}], those saying most first."""
        return json.loads(self.query(suggest_takes=ctl.SuggestTakes(scene=str(scene), limit=limit)).json)

    def add_selection(self, scene, clip, first_line, last_line, n=None, add=False):
        """Make lines `first_line` to `last_line` of take `clip` a selection
        (AddSelection), as pass `n` says them (not given: the pass that says most of
        them); added to the scene's list with `add`, else it becomes the list.
        {"selection", "index"}."""
        m = cmd.AddSelection(scene=str(scene), clip=clip, first_line=first_line, last_line=last_line, add=add)
        if n is not None:
            setattr(m, "pass", n)
        return json.loads(self.command(add_selection=m).result_json)

    def change_selection(self, scene, index, first=None, last=None, remove=False):
        """Trim a scene's selection `index` (from 0) to other words of its take (`first`,
        `last`: rows of its words), or take it off the list (`remove`): the list now."""
        r = self.command(change_selection=cmd.ChangeSelection(scene=str(scene), index=index, first=first, last=last, remove=remove))
        return json.loads(r.result_json)["selections"]

    def selections(self, scene):
        """A scene's selections in order (GetSelections): [{"clip", "name", "n", "a",
        "b", "first", "last", "in", "out"}]."""
        return json.loads(self.query(selections=ctl.GetSelections(scene=str(scene))).json)["selections"]

    def splice_selections(self, scene, sequence=0, at=None, unpatched="", match_first="", index=None, kind="", show=False):
        """Splice every selection of a scene, in order (or only the one at `index` of the
        list), into the record monitor's sequence (or `sequence`) at its playhead (or
        `at`), end to end: one undo step. kind "overwrite" overwrites instead. One alone
        goes at the sequence's mark in when it has one; with `show` its take is loaded in
        the source monitor first, marked round it.
        `unpatched` and `match_first` as edit_by_marks, with the same answers to ask.
        {"sequence", "at", "end", "clips", "unpatched", "matched"}."""
        r = self.command(splice_selections=cmd.SpliceSelections(scene=str(scene), sequence=sequence, at=at, unpatched=unpatched, match_first=match_first, index=index, kind=kind, show=show))
        return json.loads(r.result_json)

    def index_words(self, media):
        """These media keys' transcripts changed (words fixed): indexed again now, and
        the scenes they are takes of lined up again."""
        return self.command(index_words=cmd.IndexWords(media=list(media)))

    def measure_location(self, location, file="", mb_s=0.0):
        """Measure how fast a media location reads here, in the background
        (status().location_measuring, then location_read_mb_s): by `file`, else its
        biggest of the first few hundred. mb_s > 0 sets a speed known instead."""
        return self.command(measure_location=cmd.MeasureLocation(location=location, file=file, mb_s=mb_s))

    def render_reads(self, sequence, start=0, end=0):
        """What rendering `sequence` (start..end in flicks; both 0 the whole) reads from
        each media location: {"seconds": of the sequence, "reads": [{"location", "bytes",
        "mb_s", "seconds"}]}, slowest first; mb_s and seconds 0 where not measured."""
        r = self.query(render_reads=ctl.GetRenderReads(sequence=sequence, **{"from": start}, to=end))
        return {"seconds": r.seconds, "reads": [{"location": x.location, "bytes": x.bytes, "mb_s": x.mb_s, "seconds": x.seconds} for x in r.reads]}

    def bin_view(self):
        """Which of the open project's bins you see (GetBinView): {"user", "not_mine",
        "show_all", "hidden" (bins and folders you hid), "bins": {"<id>": {"made_by",
        "hidden_from_others", "why"}}, "count" (bins hidden now)}; "why" is "" for a bin
        that shows, else "Hidden by you", "Not yours" or "Hidden from others by <name>"."""
        return json.loads(self.query(bin_view=ctl.GetBinView()).json)

    def set_bin_view(self, not_mine=None, show_all=None, hide=(), unhide=()):
        """Your view of the open project's bins (SetBinView), kept under your name in the
        project; None leaves a setting as it is. Never an undo step."""
        v = cmd.SetBinView(hide=list(hide), unhide=list(unhide))
        if not_mine is not None:
            v.not_mine = not_mine
        if show_all is not None:
            v.show_all = show_all
        return self.command(set_bin_view=v)

    def hide_from_others(self, ids, on=True):
        """Bins you made hidden from everyone else, or shown again (HideFromOthers); one
        undo step. Refused for a bin someone else made."""
        return self.command(hide_from_others=cmd.HideFromOthers(ids=list(ids), on=on))

    def take_in_media(self, library="", paths=(), dry_run=False):
        """Files put in a library's media folder by hand ("" the open project's own):
        with dry_run, listed, each saying the library it came from if found; else taken
        in, those from a library found under new ids with all that goes with them (their
        projects relinked if moved, not copied), the rest ingested where they are.
        Returns {"files": [{"path", "bytes", "from", "from_library", "moved", "to", "job",
        "refused"}], "projects": [...]}."""
        r = self.command(take_in_media=cmd.TakeInMedia(library=library, paths=list(paths), dry_run=dry_run))
        return json.loads(r.result_json)

    def move_media(self, keys, library="", dry_run=False):
        """Move media into another library ("" the open project's own), done properly:
        files, proxies, waveforms, thumbnails and transcripts under new media ids in this
        machine's part of it, every project found using them relinked, the old library
        left with a note of where each went. All or nothing. Returns {"moved": [{"from",
        "to"}], "projects": [{"name", "path", "open", "clips", "items"}], "refused": [...]};
        with dry_run nothing is done and "refused" says why it would be."""
        keys = [keys] if isinstance(keys, str) else list(keys)
        r = self.command(move_media=cmd.MoveMedia(keys=keys, library=library, dry_run=dry_run))
        return json.loads(r.result_json)

    def rename_library_folders(self, library, dry_run=False):
        """Rename a library's part folders as parts are named now
        (<project>_<id, first 6>_<machine>, _part2 ...): only those this machine writes;
        another machine's are "later", one not there "offline". Refused while playing or
        while ingesting into it. Returns [{"from", "to", "state", "note"}]."""
        r = self.command(rename_library_folders=cmd.RenameLibraryFolders(library=library, dry_run=dry_run))
        return json.loads(r.result_json)["parts"]

    def delete_library(self, library, dry_run=False, password=""):
        """A library no project uses, every part's folder (its media copies with it) into
        the Trash; originals used in place stay. Refused while a project listed uses it,
        and unless you own it (or a project it belongs to) or give the production's
        password. Returns {"parts": [{"path", "files", "bytes"}], "in_place", "trashed":
        [...], "note": why you may}."""
        r = self.command(delete_library=cmd.DeleteLibrary(library=library, dry_run=dry_run, password=password))
        return json.loads(r.result_json)

    def set_drive_access(self, drives=None, clear=False):
        """The media drives (location: "off", "look" or "write") this engine's media
        commands may use; a location not named is off. clear: every drive again."""
        return self.command(set_drive_access=cmd.SetDriveAccess(drives=dict(drives or {}), clear=clear))

    def move_library_part(self, part, location, dry_run=False):
        """A library part copied to media location `location`, checked, then found there
        (a background job: moves()). Returns {"job", "from", "to", "files", "bytes",
        "free", "seconds", "refused"}. Several parts (`part` a list) to the one
        location: a dry run answers for them together, {"bytes", "files", "seconds",
        "free", "refused"}; otherwise each is a job, {"jobs": [each one's answer]}, none
        started when one is refused."""
        if isinstance(part, str):
            r = self.command(move_library_part=cmd.MoveLibraryPart(part=part, location=location, dry_run=dry_run))
        else:
            r = self.command(move_library_part=cmd.MoveLibraryPart(parts=list(part), location=location, dry_run=dry_run))
        return json.loads(r.result_json)

    def copy_project_out(self, to, media=True, travel=True, dry_run=False, used=False, handles=0, renders=False):
        """The open project copied into folder `to`: with `media`, every part of the
        libraries it uses and every file those use where it is (a background job:
        project_copies()); `travel` a copy that goes and comes back, else a replacement.
        The same project and libraries by the same ids. `used`: only what its sequences
        use, a clip played in part going as a piece with `handles` frames each side and
        one nothing plays left out; that needs every bin read, so a dry run asked while
        they are being read answers "reading" True and refused, to be asked again.
        `renders`: a travel copy's timeline renders too (a replacement always takes
        them). Returns {"job", "project", "parts", "pieces", "left_out", "renders" (bytes
        of renders there are), "files", "bytes", "free", "missing", "refused",
        "reading", "there_files", "there_bytes", "update"}. A travel copy of this project
        already in `to` is brought up to date ("update": {"at", "by", "trip"}): its
        project replaced with this one (the one there to the trash), only media that is
        new or changed copied ("there_files" and "there_bytes" are kept as they are);
        refused while it holds work not brought back."""
        r = self.command(copy_project_out=cmd.CopyProjectOut(to=to, media=media, travel=travel, dry_run=dry_run, used=used, handles=handles, renders=renders))
        return json.loads(r.result_json)

    def project_copies(self):
        """The project copies run here: [{"job", "name", "to", "travel", "state", "files",
        "files_done", "bytes", "bytes_done", "note"}]."""
        return json.loads(self.command(get_project_copies=cmd.GetProjectCopies()).result_json)["copies"]

    def stop_project_copy(self, job):
        """Stop a project copy; copying it there again carries on."""
        return self.command(stop_project_copy=cmd.StopProjectCopy(job=job))

    def set_version_up(self, on):
        """The open project's choice to version up a sequence when it is first changed;
        turned on, the sequences there now are its originals."""
        return self.command(set_version_up=cmd.SetVersionUp(on=on))

    def version_up(self):
        """{"version_up": {"on", "originals"} or None, "copied": {"from", "by", "at",
        "travel", "media", "trip"} or None}: the open project's (GetVersionUp)."""
        return json.loads(self.command(get_version_up=cmd.GetVersionUp()).result_json)

    def read_project_back(self, path):
        """Start reading the travel copy of the open project at `path` (its project file),
        on a thread of the engine's: project_back() says when it is read and what it
        would bring. Nothing in the copy is written."""
        return self.command(read_project_back=cmd.ReadProjectBack(path=path))

    def project_back(self):
        """{"path", "state": "none", "reading", "read" or "failed", "note", and once
        read "report" (what bringing it back would do: "versions", "sequences", "bins",
        "clips", "changed", "both", "marks", "moved", "left", "marked", "nothing") and
        "media" (library parts made away: each its "part", "folder", "files" (media files in it) and "renders" (bytes of timeline renders)) and
        "renders_beside" (renders made away beside the travel project of a project with no
        library of its own, those not beside this one: "folder", "to", "files", "bytes")}
        (GetProjectBack)."""
        return json.loads(self.command(get_project_back=cmd.GetProjectBack()).result_json)

    def bring_project_back(self, path, renders=False, move_to=""):
        """What was made and changed in the travel copy read (read_project_back) brought
        into the open project, one undo step: each sequence changed away a new version
        beside the one here, new sequences, bins and clips as they are, clips' changes
        set; nothing here is removed. `renders`: the timeline renders beside the travel
        project (project_back's "renders_beside": a project with no library of its own)
        copied beside this one too, a background job (project_copies) whose number is the
        report's "renders_job". `move_to` (a media location of this machine): each part of
        the library ingested away whose folder is connected is moved home to it, as
        move_library_part moves one; the report's "moves" ([{"part", "job", "from"}]) or
        "moves_error", and moves()'s "home" follows them (a move whose travel drive goes
        away waits for it and carries on). Returns the report."""
        return json.loads(self.command(bring_project_back=cmd.BringProjectBack(path=path, renders=bool(renders), move_to=move_to or "")).result_json)

    def moves(self):
        """Part moves run here and folders moves left behind: {"moves": [...], "left": [...],
        "home": the moves home a bring-back started ({"to", "state": "moving", "waiting",
        "failed" or "done", "moves", "bytes", "bytes_done", "done", "notes"}) or None}."""
        return json.loads(self.command(get_moves=cmd.GetMoves()).result_json)

    def stop_move(self, job):
        """Stop a part move; moving it there again carries on."""
        return self.command(stop_move=cmd.StopMove(job=job))

    def keep_footage(self, keys, library, whole=False, handles=0, ranges=(), dry_run=False):
        """Footage kept from a library that's going, into `library`: whole clips (moved),
        or what is used with `handles` frames each side (pieces cut and taken in, their
        cuts relinked once in). ranges: [(key, start, end)] frames kept as well. Returns
        {"kept": [{"from", "to", "job", "start", "end", "whole"}], "projects", "refused"}."""
        keys = [keys] if isinstance(keys, str) else list(keys)
        rs = [cmd.KeptRange(key=k, start=a, end=b) for k, a, b in ranges]
        r = self.command(keep_footage=cmd.KeepFootage(keys=keys, library=library, whole=whole, handles=handles, ranges=rs, dry_run=dry_run))
        return json.loads(r.result_json)

    def make_library(self, name, location, projects=()):
        """A stock library (no project's own) on media location `location`, associated
        with `projects` (project files). Returns {"library", "path"}."""
        r = self.command(make_library=cmd.MakeLibrary(name=name, location=location, projects=list(projects)))
        return json.loads(r.result_json)

    def set_library_projects(self, library, projects=()):
        """The projects a stock library is associated with."""
        r = self.command(set_library_projects=cmd.SetLibraryProjects(library=library, projects=list(projects)))
        return json.loads(r.result_json)

    def set_project_owner(self, owner, path="", password=""):
        """Hand a project ("" the open one) to another owner."""
        r = self.command(set_project_owner=cmd.SetProjectOwner(path=path, owner=owner, password=password))
        return json.loads(r.result_json)

    def delete_left_behind(self, path, dry_run=False, password=""):
        """The folder a part move left behind into the Trash, once what it moved is
        checked there. Returns {"path", "files", "bytes", "trashed", "commands", "note"}."""
        r = self.command(delete_left_behind=cmd.DeleteLeftBehind(path=path, password=password, dry_run=dry_run))
        return json.loads(r.result_json)

    def clear_ingested(self, jobs=()):
        """Forget finished ingest jobs, so status lists only what is still to do: every
        finished one, or only `jobs` ([(library folder, job id)]: a failed file's row
        taken from its bin)."""
        return self.command(clear_ingested=ctl.ClearIngested(jobs=[ctl.IngestJobRef(library=l, job=j) for l, j in jobs]))

    def waveform(self, start, end, width, track=0, clip=0, clip_track="", exact=False):
        """A sound track's waveform: per pixel across [start, end) (flicks), the least and
        greatest sample. A sequence's audio track (`track`), in timeline time, or a clip's
        sound track (`clip`, `clip_track` "A1"), in its own time. Returns the reply:
        `min`, `max`, `pending` (files whose peaks are still being made) and `micros`."""
        return self.query(waveform=ctl.GetWaveform(track=track, clip=clip, clip_track=clip_track, to=end, width=width, exact=exact,
                                                   **{"from": start}))

    def slips(self, sequence):
        """Every item whose sound sits off its picture: [{"item", "track", "start", "slip"}],
        start in flicks, slip in samples."""
        return json.loads(self.query(slips=st.GetSlips(sequence=sequence)).json)

    def slip(self, item, samples, label=""):
        """Move an audio item's sound against its picture by `samples` (under a frame
        either way)."""
        return self.command(slip=cmd.Slip(item=item, samples=samples, label=label))

    def set_speed(self, items, num, den=1, keep_content=False, ripple=False, frames="", sound="", label=""):
        """Items' speed (docs/speed-spec.md) as a fraction: 1/2 is 50%, 2/1 200%, -1/1
        backwards, 0/1 a freeze, 1/1 takes it off. Keeps their length (more or less of
        the clip plays) or, with `keep_content`, what they play (they grow or shrink, what
        follows moving with `ripple`, else overwritten or left as filler). `frames`: how
        frames between the clip's are made ("nearest", "blend", "flow", "flow_large");
        `sound`: a sound item at a speed ("left_out", the default; "varispeed";
        "pitch_kept"); empty leaves either as it was. Refused if an item would run past its
        media. One undo step."""
        return self.command(set_speed=cmd.SetSpeed(items=list(items), num=num, den=den, keep_content=keep_content, ripple=ripple,
                                                   frames=frames, sound=sound, label=label))

    # Captions and subtitles (docs/compositing-audio-spec.md)

    def make_captions(self, sequence, track=0, frm=0, to=0, rules=None, language="", purpose="", label=""):
        """Caption cues from the transcript's words over [frm, to) flicks (to 0: the end), on
        caption track `track` (0: a new one), kept to a broadcast standard: `rules`
        {"standard": "us_broadcast" (the default) | "uk_broadcast" | "streaming", and to
        change its limits "max_seconds", "min_seconds", "max_chars", "max_lines", "max_cps";
        "speaker": "dash"|"name"|"none", "break_at_cuts"}. One undo step. Returns
        {"track", "cues", "standard", "report"}."""
        r = self.command(make_captions=cmd.MakeCaptions(sequence=sequence, track=track, **{"from": frm}, to=to, rules_json=json.dumps(rules or {}),
                                                        language=language, purpose=purpose, label=label))
        return json.loads(r.result_json)

    def conform_captions(self, track, standard="", label=""):
        """A caption track kept to its broadcast standard ("us_broadcast", "uk_broadcast",
        "streaming"; empty: the track's), as far as can be without losing words. One undo
        step. Returns {"standard", "cues", "changed", "report"}."""
        return json.loads(self.command(conform_captions=cmd.ConformCaptions(track=track, standard=standard, label=label)).result_json)

    def add_caption(self, track, start, dur, text, speaker="", sound=False, label=""):
        """A caption cue (flicks). One undo step. Returns its item id."""
        r = self.command(add_caption=cmd.AddCaption(track=track, start=start, dur=dur, text=text, speaker=speaker, sound=sound, label=label))
        return json.loads(r.result_json)["item"]

    def set_caption(self, item, label="", **fields):
        """A caption cue changed: text, speaker, style, position [x, y] (None: its style's
        place), sound, italic. One undo step."""
        return self.command(set_caption=cmd.SetCaption(item=item, fields_json=json.dumps(fields), label=label))

    def split_caption(self, item, at, label=""):
        """A caption cue cut in two at `at` flicks. Returns the second's id."""
        return json.loads(self.command(split_caption=cmd.SplitCaption(item=item, at=at, label=label)).result_json)["item"]

    def join_captions(self, items, label=""):
        """Caption cues of one track made one. Returns its id."""
        return json.loads(self.command(join_captions=cmd.JoinCaptions(items=list(items), label=label)).result_json)["item"]

    def set_caption_style(self, style=None, remove=False, **fields):
        """One of the project's caption styles set ({"id", "name", "font", "size", ...}; what
        it doesn't say is the default's) or, with remove, taken away."""
        st = dict(style or {}, **fields)
        return self.command(set_caption_style=cmd.SetCaptionStyle(style_json=json.dumps(st), remove=remove))

    def caption_styles(self):
        """The project's caption styles, the default first."""
        return json.loads(self.query(caption_styles=ctl.GetCaptionStyles()).json)

    def captions(self, track):
        """A caption track's cues: {"track", "language", "purpose", "style", "cues": [{"item",
        "start", "end", "text", "speaker", "sound", "italic", "style", "position", "cps",
        "warnings"}]}."""
        return json.loads(self.query(captions=ctl.GetCaptions(track=track)).json)

    def import_captions(self, sequence, path, format="", track=0, offset=0, language="", purpose="", label=""):
        """An SRT, WebVTT, SBV or SCC file read onto a caption track (0: a new one), `offset`
        flicks added. One undo step. Returns {"track", "cues"}."""
        r = self.command(import_captions=cmd.ImportCaptions(sequence=sequence, path=str(path), format=format, track=track, offset=offset,
                                                            language=language, purpose=purpose, label=label))
        return json.loads(r.result_json)

    def export_captions(self, track, path, format="", offset=0, strip_styling=False, speakers=False):
        """A caption track written as SRT, WebVTT, SBV, SCC or TTML. Returns {"path", "cues", "report"}."""
        r = self.command(export_captions=cmd.ExportCaptions(track=track, path=str(path), format=format, offset=offset, strip_styling=strip_styling, speakers=speakers))
        return json.loads(r.result_json)

    # Matte stacks (docs/compositing-audio-spec.md, "Mattes")

    def matte(self, item):
        """A picture item's matte stack: {"sources": [...], "item", "from_mask", "most",
        "kinds", "combines"}."""
        return json.loads(self.query(matte=ctl.GetMatte(item=item)).json)

    def set_matte_stack(self, item, stack, label=""):
        """A picture item's whole matte stack ({"sources": [...]} or the list; None or []
        for none). One undo step. Returns the stack as kept."""
        st = stack if isinstance(stack, dict) else {"sources": list(stack or [])}
        return json.loads(self.command(set_matte_stack=cmd.SetMatteStack(item=item, stack_json=json.dumps(st) if st["sources"] else "", label=label)).result_json)

    def add_matte_source(self, item, source=None, at=-1, label="", **fields):
        """A source put in a picture item's matte stack ({"kind": "rectangle" | "ellipse"
        | "track" | "auto" | "key", ...}; a chroma key brings a despill unless "despill":
        False). One undo step. Returns its id."""
        src = dict(source or {}, **fields)
        return self.command(add_matte_source=cmd.AddMatteSource(item=item, source_json=json.dumps(src), at=at, label=label)).created

    def remove_matte_source(self, item, id, label=""):
        return self.command(remove_matte_source=cmd.RemoveMatteSource(item=item, id=id, label=label))

    def move_matte_source(self, item, id, to, label=""):
        return self.command(move_matte_source=cmd.MoveMatteSource(item=item, id=id, to=to, label=label))

    def set_matte_source(self, item, id, label="", **fields):
        """One source of a picture item's matte stack changed. One undo step."""
        return self.command(set_matte_source=cmd.SetMatteSource(item=item, id=id, fields_json=json.dumps(fields), label=label))

    def set_matte_view(self, item, show="matte", monitor=None):
        """A monitor shows a picture item's matte: "matte", "matte_overlay", or
        "composite" (item 0: none). The monitor only, never a render."""
        return self.command(set_matte_view=cmd.SetMatteView(monitor=_monitor(monitor), item=item, show=show))

    def segment_at(self, item, source, frame, clicks, path="", model="", memory_gb=0, label=""):
        """An automatic mask's clicks on one of its clip's file frames ([[x, y, 1 on the
        object or 0 not], ...], x and y shares of the picture; [] takes the frame's away),
        one undo step, and the model asked for that frame's matte at once (GetMatte's
        "pending" lists it until made). Refused when the production's AI policy is "none".
        With `source` 0 the item is given an automatic mask first, these clicks its first,
        the one undo step. Returns {"frame", "pending", "source"}."""
        params = {k: v for k, v in (("model", model), ("memory_gb", memory_gb)) if v}
        r = self.command(segment_at=cmd.SegmentAt(item=item, source=source, frame=frame, clicks_json=json.dumps(clicks), path=path or "", params_json=json.dumps(params), label=label))
        return json.loads(r.result_json)

    def freeze_matte_source(self, item, source, label=""):
        """An automatic mask frozen: its mattes as they play written to one matte file in
        the background, then the source a rendered matte ("media") reading it, one undo
        step. Returns {"freezing", "frames"}."""
        return json.loads(self.command(freeze_matte_source=cmd.FreezeMatteSource(item=item, source=source, label=label)).result_json)

    def pick_key_colour(self, item, x0, y0, x1=0.0, y1=0.0, source=0, monitor=None, label=""):
        """The eyedropper: the average color of a box of a picture item's picture before
        its key (canvas pixels, (x0, y0) to (x1, y1); a point: 5 by 5 of the picture's
        pixels), on the active monitor. With `source` (a chroma key), its color set to it
        (one undo step). Returns {"colour": [r, g, b], "alpha", "box"}."""
        r = self.command(pick_key_colour=cmd.PickKeyColour(item=item, source=source, monitor=_monitor(monitor), x0=x0, y0=y0, x1=x1, y1=y1, label=label))
        return json.loads(r.result_json)

    def set_reference_frame(self, item, source, monitor=None, label=""):
        """A difference key's clean plate: the item's picture as the active monitor shows it
        now (before the key), kept in its library's mattes folder. One undo step. Returns
        {"frame", "size"}."""
        r = self.command(set_reference_frame=cmd.SetReferenceFrame(item=item, source=source, monitor=_monitor(monitor), label=label))
        return json.loads(r.result_json)

    def begin_stroke(self, item, tool="colour", brush=None, params=None, whole_item=False, continues=0, monitor=None, label=""):
        """A stroke painted on a monitor's picture as a session (tool colour, clone, blur,
        smear, heal, matte or erase; brush {"size", "hardness", "opacity", "spacing",
        "pressure"}; params {"colour", "offset", "subtract", "follows", "group"}): on the
        frame shown unless whole_item; `continues` carries on stroke that id. Returns
        {"stroke"}."""
        r = self.command(begin_stroke=cmd.BeginStroke(item=item, tool=tool, monitor=_monitor(monitor), brush_json=json.dumps(brush or {}), params_json=json.dumps(params or {}),
                                                      whole_item=whole_item, continues=continues, label=label))
        return json.loads(r.result_json)

    def update_stroke(self, points):
        """Points added to the stroke being painted: [[x, y, pressure], ...] in the monitor's
        canvas pixels."""
        return json.loads(self.command(update_stroke=cmd.UpdateStroke(points_json=json.dumps(points))).result_json)

    def commit_stroke(self):
        """The stroke kept: one undo step. Returns {"stroke"}."""
        return json.loads(self.command(commit_stroke=cmd.CommitStroke()).result_json)

    def cancel_stroke(self):
        return json.loads(self.command(cancel_stroke=cmd.CancelStroke()).result_json)

    def paint(self, item, points=False):
        """A picture item's strokes and groups: {"strokes", "groups", "tools", "file", "painting"}."""
        return json.loads(self.query(paint=ctl.GetPaint(item=item, points=points)).json)

    def set_stabilize(self, item, label="", **settings):
        """An item's stabilization changed (SetStabilize): "on", "track" (its stabilize
        pass's: start_pass("stabilize", ...)), "mode" ("smooth" | "lock"), "model",
        "smoothness" (1 to 120 frames), "strength" (0 to 1), "framing" ("crop" | "none"),
        "max_zoom" (1 to 2). One undo step."""
        return self.command(set_stabilize=cmd.SetStabilize(item=item, settings_json=json.dumps(settings), label=label))

    def stabilize_off(self, item, label=""):
        """An item's stabilization taken off (its track kept)."""
        return self.command(set_stabilize=cmd.SetStabilize(item=item, settings_json="null", label=label))

    def stabilize(self, item):
        """An item's stabilization (GetStabilize): {"settings" (None: none), "size",
        "analysed", and once analyzed "first", "motion", "smooth", "correction" ([[x, y,
        degrees, scale] a frame]), "need", "zoom", "over"}."""
        return json.loads(self.query(stabilize=ctl.GetStabilize(item=item)).json)

    def set_stroke(self, item, id, label="", also=(), **fields):
        """One stroke changed (its settings, "from"/"to" or "extend_to" clip time, "hidden",
        "group", "follows"). One undo step. `also`: more strokes changed in the same step,
        [(item, id, {fields})], of this item or others."""
        more = [cmd.SetStroke(item=i, id=k, fields_json=json.dumps(f)) for i, k, f in also]
        return json.loads(self.command(set_stroke=cmd.SetStroke(item=item, id=id, fields_json=json.dumps(fields), label=label, also=more)).result_json or "{}")

    def remove_stroke(self, item, id, label="", also=()):
        """A stroke taken away, one undo step. `also`: more taken away in the same step,
        [(item, id)], of this item or others."""
        more = [cmd.RemoveStroke(item=i, id=k) for i, k in also]
        return self.command(remove_stroke=cmd.RemoveStroke(item=item, id=id, label=label, also=more))

    def move_stroke(self, item, id, to, label=""):
        return self.command(move_stroke=cmd.MoveStroke(item=item, id=id, to=to, label=label))

    def set_paint(self, item, paint, label=""):
        """An item's whole strokes and groups ({"strokes": [...], "groups": [...]} as
        paint(item, points=True) gives them). One undo step."""
        return self.command(set_paint=cmd.SetPaint(item=item, paint_json=json.dumps(paint), label=label))

    def set_stroke_group(self, item, group=0, label="", **fields):
        """A group of strokes made (group 0) or changed ("name", "strokes": ids, "follows":
        a tracker's track, "hidden"). One undo step. Returns its id."""
        return self.command(set_stroke_group=cmd.SetStrokeGroup(item=item, group=group, fields_json=json.dumps(fields), label=label)).created

    def remove_stroke_group(self, item, group, label=""):
        return self.command(remove_stroke_group=cmd.RemoveStrokeGroup(item=item, group=group, label=label))

    def begin_mask_edit(self, item, source=0, kind="spline", monitor=None, auto_key=False, label=""):
        """A mask drawn (source 0: a new "spline", "polygon", "rectangle" or "ellipse") or
        changed on a monitor's picture, as a session: its gestures play as they come, its
        points drawn over the monitor; commit_mask_edit makes it one undo step. Returns
        the reply's JSON ({"edit", "item", "source", "keyed", "at"})."""
        r = self.command(begin_mask_edit=cmd.BeginMaskEdit(item=item, source=source, kind=kind, monitor=_monitor(monitor), auto_key=auto_key, label=label))
        return json.loads(r.result_json)

    def update_mask_edit(self, gesture, x=0.0, y=0.0, index=-1, which="", begin=False, value=0.0, edit=0):
        """One step of a mask gesture, the pointer at x, y on the monitor's canvas
        (sequence pixels): add_point, move_point, move_handle (which "in" or "out"),
        drag_edge, move_whole, rotate, scale, resize, box, feather, set_feather,
        roundness, toggle_smooth, remove_point. Returns the reply's JSON ("index": a point
        added; "drawn": where the mask is on the canvas)."""
        r = self.command(update_mask_edit=cmd.UpdateMaskEdit(edit=edit, gesture=gesture, index=index, which=which, x=x, y=y, begin=begin, value=value))
        return json.loads(r.result_json)

    def commit_mask_edit(self, edit=0):
        """The mask session made one undo step. Returns the reply's JSON."""
        return json.loads(self.command(commit_mask_edit=cmd.CommitMaskEdit(edit=edit)).result_json)

    def cancel_mask_edit(self):
        """The mask session dropped: nothing changes."""
        return json.loads(self.command(cancel_mask_edit=cmd.CancelMaskEdit()).result_json)

    def set_mask_editing(self, item, source=0, monitor=None, onion=False):
        """A mask's outline, points and handles shown over a monitor (item 0: none); with
        onion, its outline at its keyframes either side of the playhead too, dimmed.
        Returns {"drawn": where it is on the canvas}."""
        r = self.command(set_mask_editing=cmd.SetMaskEditing(monitor=_monitor(monitor), item=item, source=source, onion=onion))
        return json.loads(r.result_json) if r.result_json else {}

    # Audio inserts (docs/compositing-audio-spec.md)

    def add_insert(self, target, kind, position=-1, params=None, label="", bus="", replace=""):
        """An audio effect (effect_kinds() lists them) on a sound item's insert chain (its
        clip's sound, in its own time) or a sound track's (its mix, before its fader), at
        `position` (-1 last), with `params` {setting: number} to start; or in the place
        of the insert `replace` (its id), which is taken off. One undo step. Returns the
        insert's id."""
        r = self.command(add_insert=cmd.AddInsert(target=target, kind=kind, position=position, params_json=json.dumps(params or {}), label=label, bus=bus,
                                                  replace=replace))
        return json.loads(r.result_json)["id"]

    def remove_insert(self, target, insert, label="", bus=""):
        """An insert taken off, its keyframes with it. One undo step."""
        return self.command(remove_insert=cmd.RemoveInsert(target=target, insert=insert, label=label, bus=bus))

    def move_insert(self, target, insert, position, label="", bus=""):
        """An insert moved to `position` in its chain (-1 last). One undo step."""
        return self.command(move_insert=cmd.MoveInsert(target=target, insert=insert, position=position, label=label, bus=bus))

    def set_insert(self, target, insert, on=None, params=None, replace=False, label="", bus=""):
        """An insert on or bypassed (`on`), its settings changed (`params` {setting:
        number}; `replace` puts the others back to their defaults). One undo step."""
        return self.command(set_insert=cmd.SetInsert(target=target, insert=insert, set_on=on is not None, on=bool(on), params_json=json.dumps(params or {}),
                                                     replace=replace, label=label, bus=bus))

    def inserts(self, target, bus=""):
        """A sound item's or track's inserts: {"target", "inserts": [{"id", "kind", "name",
        "on", "params", "latency", "keyed", "format", and a plugin's "vendor", "gui",
        "missing", "stopped", "settings"}], "latency"}."""
        return json.loads(self.query(inserts=ctl.GetInserts(target=target, bus=bus)).json)

    def add_bus(self, sequence, name="", layout="", label=""):
        """A submix bus ("mono", "stereo", "5.1", "7.1"), fed by tracks routed to it,
        into the master. One undo step. Returns its id. A bus's inserts are the insert
        calls with the sequence as target and bus= its id (or "master")."""
        r = self.command(add_bus=cmd.AddBus(sequence=sequence, name=name, layout=layout, label=label))
        return json.loads(r.result_json)["id"]

    def remove_bus(self, sequence, bus, label=""):
        """A bus taken away, its tracks back to the master. One undo step."""
        return self.command(remove_bus=cmd.RemoveBus(sequence=sequence, bus=bus, label=label))

    def set_bus(self, sequence, bus, name="", layout="", gain=None, mute=None, solo=None, label=""):
        """A bus or the master ("master"): its name, layout, fader (0 to 16, 1 is 0 dB),
        mute and solo, those given. One undo step."""
        return self.command(set_bus=cmd.SetBus(sequence=sequence, bus=bus, name=name, layout=layout, set_gain=gain is not None, gain=gain or 0.0,
                                               set_mute=mute is not None, mute=bool(mute), set_solo=solo is not None, solo=bool(solo), label=label))

    def set_route(self, track, bus="", label=""):
        """The bus a sound track feeds ("" or "master": the master). One undo step."""
        return self.command(set_route=cmd.SetRoute(track=track, bus=bus, label=label))

    def set_fader(self, target, gain, bus="", label=""):
        """A sound track's fader, or a bus's (target the sequence, bus its id or
        "master"): 0 to 16, 1 is 0 dB. One undo step."""
        return self.command(set_fader=cmd.SetFader(target=target, bus=bus, gain=gain, label=label))

    def set_panner(self, track, pan, label=""):
        """A sound track's pan, -1 left to 1 right. One undo step."""
        return self.command(set_panner=cmd.SetPanner(track=track, pan=pan, label=label))

    def buses(self, sequence):
        """A sequence's buses: {"sequence", "master", "buses", "output"}, each bus {"id",
        "name", "layout", "channels", "gain", "mute", "solo", "inserts", "latency",
        "tracks"}."""
        return json.loads(self.query(buses=ctl.GetBuses(sequence=sequence)).json)

    def store_chain_snapshot(self, target, slot, bus="", label=""):
        """An insert chain kept as it is now in slot "a" or "b", to compare. One undo step."""
        return self.command(store_chain_snapshot=cmd.StoreChainSnapshot(target=target, bus=bus, slot=slot, label=label))

    def recall_chain_snapshot(self, target, slot, bus="", label=""):
        """An insert chain put back as slot "a" or "b" kept it. One undo step."""
        return self.command(recall_chain_snapshot=cmd.RecallChainSnapshot(target=target, bus=bus, slot=slot, label=label))

    def learn_noise(self, target, insert, frm, to, label=""):
        """A denoise insert's floor learned from room tone over [frm, to) flicks
        (sequence time), and set to use it. One undo step. Returns {"bins", "seconds"}."""
        r = self.command(learn_noise=cmd.LearnNoise(target=target, insert=insert, **{"from": frm}, to=to, label=label))
        return json.loads(r.result_json)

    def set_chain_preset(self, name, target=0, bus="", remove=False):
        """A chain kept as preset `name` (kinds and settings), or one of the user's taken away."""
        return self.command(set_chain_preset=cmd.SetChainPreset(name=name, target=target, bus=bus, remove=remove))

    def apply_chain_preset(self, name, target, bus="", label=""):
        """Preset `name` put on a chain in place of its inserts. One undo step."""
        return self.command(apply_chain_preset=cmd.ApplyChainPreset(name=name, target=target, bus=bus, label=label))

    def chain_presets(self):
        """The chain presets: [{"name", "shipped", "inserts": [{"kind", "params"}]}]."""
        return json.loads(self.query(chain_presets=ctl.GetChainPresets()).json)

    def spectrum(self, target, bus=""):
        """What a chain takes in and gives out at the playhead, as it plays: {"freqs",
        "input", "output" (dB), "at"}; the lists empty when nothing was read there yet."""
        return json.loads(self.query(spectrum=ctl.GetSpectrum(target=target, bus=bus)).json)

    def eq_response(self, target, insert, bus="", points=256):
        """An EQ insert's response: [[hertz, dB], ...] from 20 Hz to 20 kHz, log-spaced."""
        return json.loads(self.query(eq_response=ctl.GetEqResponse(target=target, bus=bus, insert=insert, points=points)).json)["points"]

    def effect_kinds(self):
        """The audio effects an insert can be, built-in then plugins ("plugin:<format>:<id>"):
        [{"kind", "name", "category", "format", "latency", "params": [{"id", "name", "min",
        "max", "default", "unit", "log", "choices"}], and a plugin's "vendor", "gui",
        "channels"}]."""
        return json.loads(self.query(effect_kinds=ctl.GetEffectKinds()).json)

    def scan_plugins(self, all=False, file=""):
        """Look through the plugin folders in the background (only files new or changed
        since the last scan, unless `all`; or just `file` again). plugins() says
        "scanning" until it is done. Returns {"started"} (False: one is running)."""
        return json.loads(self.command(scan_plugins=cmd.ScanPlugins(all=all, file=file)).result_json or "{}")

    def plugins(self, brief=False):
        """The plugins on this machine as the last scan found them: {"plugins", "failed",
        "folders", "scanned", "scanning", "last", "stopped"} (GetPlugins). Every plugin's
        settings make it many megabytes: `brief` leaves them out."""
        return json.loads(self.query(plugins=ctl.GetPlugins(brief=brief)).json)

    def wait_for_plugin_scan(self, timeout=120.0):
        """plugins() once no scan is running (or after `timeout` seconds)."""
        import time
        t0 = time.time()
        while True:
            if not self.plugins(brief=True)["scanning"] or time.time() - t0 > timeout:
                return self.plugins()
            time.sleep(0.05)

    def set_plugin_folders(self, format, folders):
        """The user's own folders for plugins of `format` ("clap", "lv2", "vst3"), scanned
        as well as the standard ones."""
        return self.command(set_plugin_folders=cmd.SetPluginFolders(format=format, folders=list(folders)))

    def reload_insert(self, target, insert, bus=""):
        """A plugin insert that stopped started again from its settings and state.
        Returns {"stopped"} (None: running)."""
        return json.loads(self.command(reload_insert=cmd.ReloadInsert(target=target, insert=insert, bus=bus)).result_json or "{}")

    def open_plugin_editor(self, target, insert, bus="", title="", transient_for=0):
        """A plugin insert's own window opened over X11 window `transient_for` (the
        shell's main window; 0 for none). Settings changed in it come back as undo steps."""
        return self.command(open_plugin_editor=cmd.OpenPluginEditor(target=target, insert=insert, bus=bus, title=title, transient_for=transient_for))

    def close_plugin_editor(self, target, insert, bus=""):
        """A plugin insert's own window closed."""
        return self.command(close_plugin_editor=cmd.ClosePluginEditor(target=target, insert=insert, bus=bus))

    def insert_state(self, target, insert, bus=""):
        """What a plugin insert holds beyond its settings, hex (asked of it while it runs)."""
        return json.loads(self.query(insert_state=ctl.GetInsertState(target=target, insert=insert, bus=bus)).json)["hex"]

    def set_insert_state(self, target, insert, hex, bus="", label=""):
        """A plugin insert's state put in (hex; "" takes it away). One undo step."""
        return self.command(set_insert_state=cmd.SetInsertState(target=target, insert=insert, bus=bus, hex=hex, label=label))

    def latency(self, sequence):
        """A sequence's inserts' latency: {"sequence", "tracks": [{"track", "latency",
        "items"}], "total"}."""
        return json.loads(self.query(latency=ctl.GetLatency(sequence=sequence)).json)

    SIDES = {"out": cmd.TRIM_SIDE_OUT, "in": cmd.TRIM_SIDE_IN, "both": cmd.TRIM_SIDE_BOTH}

    def trim(self, points, by, label="", overwrite=False, as_far_as_it_goes=False, asymmetric=False, lanes=False, **rules):
        """Trim edit points by `by` flicks (later if positive), as one edit: points is
        [(track, at, side)], side "out" (A side), "in" (B side) or "both" (a roll).
        overwrite: an overwrite trim, changing only the item on each side. With
        as_far_as_it_goes, where all of `by` is refused the most of it that is not is
        made. asymmetric: `by` is the first point's, and points on the other side of
        their cut move the opposite way (every track changes length alike). lanes: the
        points are a cut of collapsed super tracks, and a trim shortening past a cut
        only some of a lane's tracks have takes the stretch out of them all (unless the
        preference timeline.super_partial_cut says "stop"). Returns the result:
        {"warnings": [...], "by", "stopped"}."""
        pts = [cmd.TrimPoint(track=t, at=at, side=self.SIDES[s]) for t, at, s in points]
        t = cmd.Trim(points=pts, by=by, label=label, rules=self._rules(**rules), overwrite=overwrite, as_far_as_it_goes=as_far_as_it_goes,
                     asymmetric=asymmetric, lanes=lanes)
        return json.loads(self.command(trim=t).result_json)

    def slip_content(self, items, by, label="", as_far_as_it_goes=False, **rules):
        """Show `by` flicks later of the source in each item, where it is."""
        s = cmd.SlipContent(items=list(items), by=by, label=label, rules=self._rules(**rules), as_far_as_it_goes=as_far_as_it_goes)
        return json.loads(self.command(slip_content=s).result_json)

    def slide(self, items, by, label="", as_far_as_it_goes=False, **rules):
        """Move each item by `by` flicks between its neighbors."""
        s = cmd.Slide(items=list(items), by=by, label=label, rules=self._rules(**rules), as_far_as_it_goes=as_far_as_it_goes)
        return json.loads(self.command(slide=s).result_json)

    def move(self, items=(), by=0, mode="safe", to_tracks=None, tracks=(), start=None, label="", **rules):
        """Move items by `by` flicks, keeping their ids: `items`, or everything on `tracks`
        that ends after `start`. mode "safe" (only into filler, as far as it can go),
        "insert" (take the stretch out, open room where it lands) or "overwrite" (lift,
        and replace what is there). to_tracks maps a track to the one its items go to.
        Returns the result: "by" is how far they moved, "warnings", and with preview
        "changes" or "refused"."""
        modes = {"safe": cmd.MOVE_MODE_SAFE, "insert": cmd.MOVE_MODE_INSERT, "overwrite": cmd.MOVE_MODE_OVERWRITE}
        m = cmd.Move(items=list(items), tracks=list(tracks), by=by, mode=modes[mode], to_tracks=dict(to_tracks or {}), label=label, rules=self._rules(**rules))
        if start is not None:
            setattr(m, "from", start)
        r = self.command(move=m)
        return json.loads(r.result_json)

    def play_loop(self, start, end, keep_place=False):
        """Play frames [start, end) over and over, from start (or with keep_place from
        where it is, if inside)."""
        return self.command(play_loop=cmd.PlayLoop(to=end, keep_place=keep_place, **{"from": start}))

    def play_once(self, start, end):
        """Play frames [start, end) once at normal speed and hold on `end`, until another
        transport command."""
        return self.command(play_loop=cmd.PlayLoop(to=end, once=True, **{"from": start}))

    def insert_filler(self, track, at, dur, label=""):
        """Push everything on the track from `at` on later by `dur`, splitting an item that
        spans `at`, so filler opens there."""
        return self.command(insert_filler=cmd.InsertFiller(track=track, at=at, dur=dur, label=label))

    def timeline(self, sequence, start=0, end=0, annotation_kinds=(), tracks=(), preview=False):
        """A sequence's tracks with their properties and the items overlapping [start,
        end) (end 0: to the end; negative: no items), only on `tracks` if given. Each
        track also has "end", where its last item ends. "annotations" lists those of the
        given kinds on its tracks, wherever they are. preview: as an open preview has it."""
        q = st.GetTimeline(sequence=sequence, to=end, annotation_kinds=list(annotation_kinds), tracks=list(tracks), preview=preview, **{"from": start})
        return json.loads(self.query(timeline=q).json)

    def add_annotation(self, target, kind, start, dur=0, props=None, label="", replaces=0):
        """A point (dur 0) or range on any object; on a track it moves with the track's
        edits. With `replaces`, that annotation is taken off in the same undo step, this
        one in its place (a note's text changed). Returns its id."""
        return self.command(add_annotation=cmd.AddAnnotation(target=target, kind=kind, start=start, dur=dur,
                                                             props_json=json.dumps(props or {}), label=label, replaces=replaces)).created

    def attach(self, target, items):
        """Pictures and documents attached to clip `target`, one undo step: each of
        `items` {"name", "data"} (a picture's file name and its bytes, kept in the
        project; 64 MB at most) or {"url"} (a document linked where it is: a file:// URL
        or a web address). Returns the annotations' ids, in order."""
        rows = [cmd.Attachment(name=i.get("name", ""), data=i.get("data", b""), url=i.get("url", "")) for i in items]
        return json.loads(self.command(attach=cmd.Attach(target=target, items=rows)).result_json)["added"]

    def move_bins(self, ids, folder=0, trash=False):
        """Bins and folders moved in the Bins tree, one undo step: into `folder` (0: the
        top), or with `trash` into the project's Trash, made when there is none (undo
        brings them back). A folder into itself is refused. {"moved": ids, "folder": where
        they are now, "inside": how many bins and folders went inside the folders moved}."""
        return json.loads(self.command(move_bins=cmd.MoveBins(ids=list(ids), folder=folder, trash=trash)).result_json)

    def remove_annotation(self, id, label=""):
        """An annotation taken off, or several (`id` a list of ids), one undo step."""
        if isinstance(id, int):
            return self.command(remove_annotation=cmd.RemoveAnnotation(id=id, label=label))
        return self.command(remove_annotation=cmd.RemoveAnnotation(ids=list(id), label=label))

    # Markers (AddMarker in commands.proto): on clips, kept in the clip's own time and
    # shown wherever that part plays; on sequences, keeping sync like a locked track.

    def add_marker(self, target, at, colour="", name="", note="", label=""):
        """A marker on a clip or subclip (`at` in its own time), an item (`at` in sequence
        time; kept on the clip it plays) or a sequence, one undo step. `colour` is one of
        red (the default), green, blue, cyan, magenta, yellow, white, black. Returns its id;
        remove_annotation removes it."""
        return self.command(add_marker=cmd.AddMarker(target=target, at=at, colour=colour, name=name, note=note, label=label)).created

    def set_marker(self, id, colour=None, name=None, note=None, at=None, label=""):
        """Change what is given of a marker, one undo step; `at` in the time it is kept in
        (markers()' "source")."""
        m = cmd.SetMarker(id=id, label=label)
        for key, v in (("colour", colour), ("name", name), ("note", note), ("at", at)):
            if v is not None:
                setattr(m, key, v)
        return self.command(set_marker=m)

    def markers(self, sequence=0, clip=0):
        """A sequence's or a clip's markers by time, and a sequence's relative sync pair:
        {"markers": [{"id", "kind", "at", "item", "track", "clip", "source", "colour", "name",
        "note"}], "pair": None or {"boss", "worker", "boss_item", "boss_track", "boss_at",
        "worker_track", "worker_at", "tracks", "offset"}}."""
        return json.loads(self.query(markers=ctl.GetMarkers(sequence=sequence, clip=clip)).json)

    def compare(self, a, b, base=None):
        """Two versions of a cut compared by what is in them (CompareSequences): `a` and `b`
        each a sequence id or a list of them (reels, compared in order). {"a", "b",
        "changes": [{"id", "kinds", "a", "b" (None or {"sequence", "track", "items",
        "start", "end", "source_in", "source_out"}), "likely", "detail", "block"}],
        "blocks": [{"id", "changes", "kinds", "marker", "sequence", "start", "end"}],
        "tracks": [{"kind", "sequence", "track"}], "pairs": [{"a", "b", "likely",
        "change"}]}. With `base` (what both were made from), three-way: "changes" are the
        base to b, "ours" the base to a, and b's changes to material a changed too have
        "conflicts" (a's keys)."""
        side = lambda s: [] if s is None else [s] if isinstance(s, int) else list(s)
        return json.loads(self.query(compare=ctl.CompareSequences(a=side(a), b=side(b), base=side(base))).json)

    def take_changes(self, into, from_, changes, label="", make_of=(), bin=0, **rules):
        """Take changes compare() found into `into` (a version of one side, a sequence id
        or reels in order) from `from_`, by their keys, one undo step, literally, as
        `from_` has them (cut out, spliced in from `from_`, slipped, filler put in or
        taken out, its properties set): never refused for sync; pieces it puts out of sync
        are flagged after, and compare()'s "sync" lists where sync differs from `from_`.
        With `make_of` (side a's sequence or reels) and no `into`, the result is made
        first in the same undo step, a new version of each as new_versions makes them
        (listed in `bin` after it). Returns {"warnings": [...]}, with "made": the
        result's ids when it was made."""
        side = lambda s: [s] if isinstance(s, int) else list(s or ())
        r = self.command(take_changes=cmd.TakeChanges(into=side(into), changes=list(changes), label=label, rules=self._rules(**rules), make_of=side(make_of), bin=bin,
                                                      **{"from": side(from_)}))
        return json.loads(r.result_json or "{}")

    def set_relative_sync(self, boss_item, boss_at, worker_track, worker_at, with_tracks=(), label=""):
        """Tie a Worker on `worker_track` at `worker_at` to a Boss on `boss_item` at `boss_at`
        (sequence times), `with_tracks` sliding along, one undo step: after every edit the
        Worker's tracks slide whole to keep their distance from the Boss, and are never cut.
        One pair to a sequence."""
        return self.command(set_relative_sync=cmd.SetRelativeSync(boss_item=boss_item, boss_at=boss_at, worker_track=worker_track,
                                                                 worker_at=worker_at, with_tracks=list(with_tracks), label=label))

    def break_relative_sync(self, sequence, label=""):
        """Break a sequence's relative sync pair, one undo step."""
        return self.command(set_relative_sync=cmd.SetRelativeSync(break_in=sequence, label=label))

    # Containers (see docs/engine.md, Containers): clips, bins, folders and any other
    # kind are project objects with their data in properties.

    def make_subclip(self, clip=0, bin=0):
        """A subclip of `clip` (0: the source monitor's) between its marks, an end not
        marked the clip's own, named "<clip>.Sub.<nn>" and listed in `bin` after the clip
        (0: in no bin); a subclip of a subclip plays the first clip. One undo step.
        {"clip": the subclip, "name", "of", "range": [in, length]}."""
        return json.loads(self.command(make_subclip=cmd.MakeSubclip(clip=clip, bin=bin)).result_json)

    def add_object(self, kind, props=None, label=""):
        """A project object of any kind; returns its id."""
        return self.command(add_object=cmd.AddObject(kind=kind, props_json=json.dumps(props or {}), label=label)).created

    def remove_object(self, id, label=""):
        return self.command(remove_object=cmd.RemoveObject(id=id, label=label))

    def remove_sequence(self, sequence, label=""):
        """Delete a sequence (its items, tracks and markers, and it out of every bin) as one
        undo step; refused while another sequence plays it."""
        return self.command(remove_sequence=cmd.RemoveSequence(sequence=sequence, label=label))

    def add_clip(self, name, media, props=None, label=""):
        """A clip from one or more media files (picture and separate sound): their
        pictures become V1, V2..., their sound channels A1, A2.... Returns its id."""
        media = [media] if isinstance(media, str) else list(media)
        return self.command(add_clip=cmd.AddClip(name=name, media=[str(m) for m in media], props_json=json.dumps(props or {}), label=label)).created

    # Sync as data (docs/sync-multicam-spec.md): devices, the sync map, groups.

    def add_device(self, name, kind="camera", serial="", reel="", folder="", label=""):
        """A device (one clock: "camera" or "recorder"), known by its serial, reel or the
        folder it was ingested from. Returns its id."""
        return self.command(add_device=cmd.AddDevice(name=name, kind=kind, serial=serial, reel=reel, folder=folder, label=label)).created

    def set_device(self, clips, device, label=""):
        """Clips given device `device` (0: none)."""
        return self.command(set_device=cmd.SetDevice(clips=list(clips), device=device, label=label))

    def set_sync_role(self, targets, role, label=""):
        """Clips' or devices' sync role: "self", "scratch", "picture", "sound" ("" takes a
        clip's own away)."""
        return self.command(set_sync_role=cmd.SetSyncRole(targets=list(targets), role=role, label=label))

    def slip_source(self, clip, delta, lock=False, label=""):
        """Clip `clip` moved `delta` flicks later on the event clock (every use follows),
        locked if `lock`."""
        return self.command(slip_source=cmd.SlipSource(clip=clip, delta=delta, lock=lock, label=label))

    def lock_source(self, clips, locked=True, label=""):
        """Clips kept as they are by a solve (`locked`), or let go."""
        return self.command(lock_source=cmd.LockSource(clips=list(clips), locked=locked, label=label))

    def add_angle(self, group, device, name="", label=""):
        """Device `device` added to multicam group `group` as an angle; no cut moves."""
        return self.command(add_angle=cmd.AddAngle(group=group, device=device, name=name, label=label))

    def remove_angle(self, group, angle, label=""):
        """Angle `angle` taken out of group `group`; its cuts stay, saying so."""
        return self.command(remove_angle=cmd.RemoveAngle(group=group, angle=angle, label=label))

    def set_event_range(self, group, start, end, label=""):
        """A group's event range, flicks of group time."""
        return self.command(set_event_range=cmd.SetEventRange(group=group, start=start, end=end, label=label))

    def split_group(self, group, at, label=""):
        """Group `group` split at group time `at`. Returns the new group's id."""
        return self.command(split_group=cmd.SplitGroup(group=group, at=at, label=label)).created

    def set_angle_order(self, group, angles, label=""):
        """A group's angles in tile order (every angle's name once)."""
        return self.command(set_angle_order=cmd.SetAngleOrder(group=group, angles=list(angles), label=label))

    def set_audio_policy(self, group, policy, label=""):
        """A group's audio policy: {"scope": "video" | "audio" | "both", "reference": an
        angle's name, "follow": bool}."""
        return self.command(set_audio_policy=cmd.SetAudioPolicy(group=group, policy_json=json.dumps(policy), label=label))

    def sync_map(self, clips=(), sources=False):
        """The sync map: {"clips": [{"id", "name", "device", "role", "sync", "order" (its
        place in take order)}], "devices", "groups"} (GetSyncMap). `sources`: of `clips`
        (none: of every clip) those that play a file of their own, placed or not."""
        return json.loads(self.query(sync_map=ctl.GetSyncMap(clips=list(clips), sources=sources)).json)

    def ingest_check(self, clips=()):
        """The sync report for clips (none: every clip), before anything is synced:
        {"clips", "devices", "roles", "items"} (IngestCheck). Nothing changes."""
        return json.loads(self.query(ingest_check=ctl.IngestCheck(clips=list(clips))).json)

    def apply_sync_report(self, report, devices=True, roles=True, label=""):
        """What a sync report suggests, as one undo step (ApplySyncReport): a device made
        for each of its devices (unless its clips have one already) and its clips given
        it, and each clip's sync role. `report` may be edited first (a device's clips
        moved, a role changed). Returns {device key: device id}. Inside a step already
        begun (begin ... commit) it is part of that step."""
        r = self.command(apply_sync_report=cmd.ApplySyncReport(report_json=json.dumps(report), skip_devices=not devices, skip_roles=not roles, label=label))
        return json.loads(r.result_json)["devices"]

    def sync_and_group(self, clips=(), report=None, name="", max_gap=0.0, label=""):
        """The Sync panel's four steps in one (SyncAndGroup): the clips looked at (or
        `report`, ingest_check's answer, gone by), given devices and roles, placed by
        their sound and made multicam groups, one undo step; it takes as long as the
        sound takes to read and match. Returns {"report", "devices", "solved"
        (solve_sync's answer), "groups": [ids]}."""
        r = self.command(sync_and_group=cmd.SyncAndGroup(clips=list(clips), report_json=json.dumps(report) if report is not None else "", name=name, max_gap=max_gap, label=label))
        return json.loads(r.result_json)

    def solve_sync(self, clips=(), master=None, window=None, all=None, locks=None, place=None, label=""):
        """Every source placed on the event clock by its sound, with drift, as one undo
        step (SolveSync): {"master", "event_clock", "matches", "clips": [...]}. `all`
        True matches self-synced clips too (cameras with their own sound), `locks` False
        matches locked sources afresh, `place` False writes nothing (only the reply)."""
        opts = {k: v for k, v in (("master", master), ("window", window), ("all", all), ("locks", locks), ("place", place)) if v is not None}
        r = self.command(solve_sync=cmd.SolveSync(clips=list(clips), options_json=json.dumps(opts), label=label))
        return json.loads(r.result_json)

    def build_groups(self, clips=(), name="", max_gap=0.0, label=""):
        """Sources on the event clock clustered into multicam groups, one an event
        (BuildGroups): {"groups": [ids]}."""
        r = self.command(build_groups=cmd.BuildGroups(clips=list(clips), name=name, max_gap=max_gap, label=label))
        return json.loads(r.result_json)

    # Multicam editing: cut and switch, ranges, live passes and takes, stepping.

    def cut_and_switch(self, sequence, at, angle, scope="video", label=""):
        """Cut at `at` (flicks) and switch to `angle` from there (CutAndSwitch)."""
        return self.command(cut_and_switch=cmd.CutAndSwitch(sequence=sequence, at=at, angle=angle, scope=scope, label=label))

    def switch_range(self, sequence, frm, to, angle, scope="video", label=""):
        """Every multicam piece from `frm` to `to` switched to `angle` (SwitchRange)."""
        return self.command(switch_range=cmd.SwitchRange(sequence=sequence, to=to, angle=angle, scope=scope, label=label, **{"from": frm}))

    def begin_live_pass(self, sequence, frm=None, punch=None, scope="video", label=""):
        """Start a live pass (BeginLivePass); `punch` (in, out) limits it to a range."""
        kw = {"from": frm} if frm is not None else {}
        if punch:
            kw.update(punch_in=punch[0], punch_out=punch[1])
        return json.loads(self.command(begin_live_pass=cmd.BeginLivePass(sequence=sequence, scope=scope, label=label, **kw)).result_json)

    def record_switch(self, angle, time=None, scope="", sequence=0):
        """One live switch at `time` (flicks; None: the playhead), latency-corrected.
        With `sequence` and no live pass under way, one is begun on it first (as
        begin_live_pass, with `scope`): its answer is then in "pass"."""
        kw = {"time": time} if time is not None else {}
        return json.loads(self.command(record_switch=cmd.RecordSwitch(angle=angle, scope=scope, sequence=sequence, **kw)).result_json)

    def end_live_pass(self, keep=True):
        """End the live pass: kept as a take (its id returned) or dropped."""
        return json.loads(self.command(end_live_pass=cmd.EndLivePass(keep=keep)).result_json)

    def apply_take(self, take, frm=None, to=None, sequence=0, label=""):
        """A take laid down again (ApplyTake), over its range or `frm`..`to`, on its own
        sequence or `sequence` (another cut of the same group)."""
        kw = {k: v for k, v in (("from", frm), ("to", to)) if v is not None}
        return self.command(apply_take=cmd.ApplyTake(take=take, label=label, sequence=sequence, **kw))

    def takes(self, sequence=0, a=0, b=0):
        """Takes of a sequence and where takes `a` and `b` differ (TakesQuery)."""
        return json.loads(self.query(takes=ctl.TakesQuery(sequence=sequence, a=a, b=b)).json)

    def step_angle(self, item, delta=1):
        """A preview of the next (1) or previous (-1) angle with coverage under a piece;
        commit() keeps it, abort() goes back (StepAngle)."""
        return json.loads(self.command(step_angle=cmd.StepAngle(item=item, delta=delta)).result_json)

    def make_synced_clip(self, picture, sound, offset=0, by_marks=False, name="", label=""):
        """A synced clip made by hand: picture's picture, sound's sound lined up so the
        sound's clip time `offset` (flicks) falls at the picture's time 0, or by each clip's
        mark in (by_marks), and the picture's own sound as scratch; both sources put on
        the clock by hand and locked. One undo step; returns the new clip's id."""
        return self.command(make_synced_clip=cmd.MakeSyncedClip(picture=picture, sound=sound, offset=offset, by_marks=by_marks, name=name, label=label)).created

    def set_clip_audio(self, targets, play, label=""):
        """Which sound tracks play, sync untouched: a clip's cuts from now start with the
        tracks not in `play` off; a sound piece is turned off unless its source track is
        in `play` (SetClipAudio)."""
        targets = [targets] if isinstance(targets, int) else list(targets)
        return self.command(set_clip_audio=cmd.SetClipAudio(targets=targets, play=list(play), label=label))

    def open_multicam_grid(self, sequence=0, layout=9, page=0, clip=0):
        """The source monitor shows every angle of the groups `sequence` (0: the record
        monitor's) plays, each in its tile, ganged to the record monitor at no offset; the
        tile of the angle in the cut is outlined as it plays (OpenMulticamGrid). With
        `clip`, a multicam group the source monitor holds: that group's angles in tiles
        there instead of one, in its own time with its sound, not ganged, its default
        angle's tile outlined. Returns what multicam_grid() says."""
        return json.loads(self.command(open_multicam_grid=cmd.OpenMulticamGrid(sequence=sequence, layout=layout, page=page, clip=clip)).result_json)

    def close_multicam_grid(self):
        """The grid let go of: the monitors no longer ganged (OpenMulticamGrid close)."""
        return json.loads(self.command(open_multicam_grid=cmd.OpenMulticamGrid(close=True)).result_json)

    def multicam_grid(self, sequence=0, layout=9, page=0):
        """The grid open on the source monitor, or with `sequence` what one would show:
        its tiles (key, angle, rect as fractions, sound_only), pages, every angle's
        coverage in frames and the cut's angle runs (MulticamGridQuery)."""
        return json.loads(self.query(multicam_grid=ctl.MulticamGridQuery(sequence=sequence, layout=layout, page=page)).json)

    def add_multicam(self, name, angles, sync="timecode", props=None, label=""):
        """A multicam clip from existing clips, one angle each. `angles` is a list of clip
        ids, or of dicts {"clip", "name"?, "mark"?}; names default to A, B, C.... `sync`
        "timecode" lines the angles up by their start timecodes, "in" or "out" by each
        clip's mark in or out (set_marks), "marks" by each angle's "mark" given here (a
        clip time in flicks, such as a clap), "sound" by their sound (matched by the
        engine unless every angle's "mark" is given; one that matches nothing is
        refused, by name). Each clip is an angle of its own, and the multicam is listed
        in the bins its first angle's clip is in, right after it. Returns its id."""
        angles = [{"clip": a} if isinstance(a, int) else dict(a) for a in angles]

        def angle(a):
            return cmd.MulticamAngle(clip=a["clip"], name=a.get("name", ""), mark=a.get("mark", 0), rate=a.get("rate", 0.0))
        how = {"timecode": cmd.MULTICAM_SYNC_TIMECODE, "marks": cmd.MULTICAM_SYNC_MARKS, "sound": cmd.MULTICAM_SYNC_SOUND,
               "in": cmd.MULTICAM_SYNC_IN_POINTS, "out": cmd.MULTICAM_SYNC_OUT_POINTS}[sync]
        return self.command(add_multicam=cmd.AddMulticam(name=name, angles=[angle(a) for a in angles], sync=how, props_json=json.dumps(props or {}), label=label,
                                                         line_up=sync == "sound" and not all("mark" in a for a in angles))).created

    def make_multicam(self, clips, how="sound", name="", label="", check=False):
        """A multicam clip of chosen clips (MakeMulticam): each an angle of its own, those
        with picture first, named for its clip; the multicam named for what the picture
        clips' names share. `how`: "sound" (matched by their sound, which takes a while
        the first time a clip's sound is read), "timecode", "in" or "out" (each clip's
        mark). One undo step. Returns {"id", "name", "angles": [names]}. `check`:
        nothing made, only refused if what is chosen can't be made a multicam."""
        r = self.command(make_multicam=cmd.MakeMulticam(clips=list(clips), how=how, name=name, label=label, check=check))
        return {"id": r.created, **json.loads(r.result_json)}

    def sync_pairs(self, clips, how="sound", label="", check=False):
        """Sound put to picture for chosen clips (SyncPairs): each clip with picture and
        the clip of sound alone that runs with it made a synced clip beside the
        picture's, one undo step. `how`: "sound" (matched by their sound), "timecode",
        or "marks" (two clips, by each one's mark in). Returns {"made": [ids], "names",
        "left": [the picture clips no sound was found for, by name]}. `check`: nothing
        made, only refused if what is chosen can't be paired."""
        return json.loads(self.command(sync_pairs=cmd.SyncPairs(clips=list(clips), how=how, label=label, check=check)).result_json)

    def switch_angle(self, item, angle, at=None, label=""):
        """Switch an item playing a multicam to `angle`, from `at` (flicks) on when it falls
        inside the item, which is split there; else all of it. One undo step. Returns
        the id of the item now playing the angle."""
        return self.command(switch_angle=cmd.SwitchAngle(item=item, angle=angle, at=at, label=label)).created

    def objects(self, kinds=(), ids=()):
        """Project objects, [{"id", "kind", "props"}], by kind and id (all if neither)."""
        kinds = [kinds] if isinstance(kinds, str) else list(kinds)
        return json.loads(self.query(objects=ctl.GetObjects(kinds=kinds, ids=list(ids))).json)

    def clips(self, ids=()):
        """What a bin shows of clips (all if no ids): [{"id", "tracks", "length" (flicks),
        "rate", "start", "timecode", "width", "height", "reel", "created", "online"}], or
        {"id", "error"} for one that cannot be measured. From the catalogs: quick."""
        return json.loads(self.query(clips=ctl.GetClips(ids=list(ids))).json)

    def thumbnails(self, clips, width=0, at=()):
        """Small frames of clips: [{"clip", "at", "width", "height", "rgb" (bytes, 8-bit
        RGB rows), "pending", "error"}], each at `at` (flicks into the clip) or its
        "editbrain.thumbnail" view value, else its first frame; width 0 is 160. One not
        made yet is pending: ask again."""
        r = self.query(thumbnails=ctl.GetThumbnails(clips=list(clips), width=width, at=list(at)))
        return [{"clip": t.clip, "at": t.at, "width": t.width, "height": t.height, "rgb": t.rgb, "pending": t.pending, "error": t.error}
                for t in r.thumbnails]

    def set_thumbnail(self, clip, at):
        """A clip's bin frame, flicks into it: kept in the project, never an undo step."""
        return self.set_view(clip, "editbrain.thumbnail", int(at))

    def object(self, id):
        found = self.objects(ids=[id])
        if not found:
            raise EngineError(f"no object {id}")  # not text
        return found[0]

    def set_view(self, target, key, value=None, remove=False):
        """One view value (how a bin or panel was left): kept in the project, not undone."""
        return self.command(set_view=cmd.SetView(target=target, key=key, value_json=json.dumps(value), remove=remove))

    def view(self, target=0):
        """{target: {key: value}} for one target, or every one with 0."""
        return {int(t): v for t, v in json.loads(self.query(view=ctl.GetView(target=target)).json).items()}

    def folders(self):
        """The folders this machine keeps editbrain's things in, as the engine has them
        (GetFolders): {"config", "data", "cache" (each the system's folder, "editbrain" not
        added), "trash" (where files on the home folder's drive go, None on Windows)}."""
        return json.loads(self.query(folders=ctl.GetFolders()).json)

    def settings_table(self):
        """The settings a settings file carries (GetSettingsTable): {"sections": their
        names in the order an import offers them, "settings": [{"name", "section",
        "machine" (this machine's own: never in a file), "value"}] for the engine's
        settings, "preferences": [{"key", "section", "machine", "value"}] for the
        preferences the engine reads}."""
        return json.loads(self.query(settings_table=ctl.GetSettingsTable()).json)

    def export_settings(self, path=""):
        """The engine's settings into a settings file (.ebsettings) at `path`, to carry to
        another machine: its settings and the preferences it reads that are not this
        machine's own, and the render presets of one's own. With no path nothing is
        written. {"path", "data": the file's contents}."""
        return json.loads(self.command(export_settings=cmd.ExportSettings(path=str(path))).result_json)

    def import_settings(self, path="", data=None, sections=(), dry_run=False, name=""):
        """The engine's part of a settings file put in place: the file at `path`, or its
        contents `data` (a dict). `sections` names those to take (none: every one the
        file holds); the settings as they were go into a backup file first. With dry_run
        nothing changes; `name` is what a refusal calls `data`. {"sections": {name: {"preferences", "engine",
        "render_presets"}}, "order", "made", "machine", "taken", "backup", "problems":
        [[what, why]]}."""
        r = self.command(import_settings=cmd.ImportSettings(path=str(path), json=json.dumps(data) if data is not None else "", sections=list(sections), dry_run=dry_run, name=name))
        return json.loads(r.result_json)

    def set_preference(self, key, value=None, remove=False):
        """A named value kept on this machine for any interface or plugin (a layout),
        across runs and projects; streamed, not undone."""
        return self.command(set_preference=cmd.SetPreference(key=key, value_json=json.dumps(value), remove=remove))

    def preferences(self, prefix=""):
        """{key: value} for the machine's preferences whose keys start with prefix."""
        return {k: json.loads(v) for k, v in self.query(preferences=ctl.GetPreferences(prefix=prefix)).values.items()}

    def set_marks(self, target, mark_in=None, mark_out=None, clear_in=False, clear_out=False):
        """Mark in and out on a clip (or any object), flicks in its own time; a mark not
        given stays as it was. Kept in the project, never an undo step of its own; inside
        a transaction they go with its edits (undo puts them back)."""
        return self.command(set_marks=cmd.SetMarks(target=target, out=mark_out, clear_in=clear_in, clear_out=clear_out,
                                                   **({"in": mark_in} if mark_in is not None else {})))

    def marks(self, target):
        """(mark in, mark out) of an object, flicks or None."""
        v = self.view(target).get(target, {})
        return v.get("editbrain.mark_in"), v.get("editbrain.mark_out")

    def put_file(self, name, data):
        """Copy a file's bytes into the project; returns its id."""
        return self.command(put_file=cmd.PutFile(name=name, data=bytes(data))).created

    def file(self, id):
        """(name, bytes) of a file copied into the project."""
        f = self.query(file=ctl.GetFile(id=id))
        return f.name, f.data

    def apply_changes(self, changes, label=""):
        """Literal timeline changes, as the timeline crate's JSON list. All or nothing."""
        return self.command(apply_changes=cmd.ApplyChanges(label=label, changes_json=json.dumps(changes)))

    def set_property(self, target, key, value=None, remove=False):
        return self.command(set_property=cmd.SetProperty(target=target, key=key, value_json=json.dumps(value), remove=remove))

    def set_properties(self, sets, label=""):
        """Several properties set as one undo step named `label` (inside a transaction
        or a preview: part of it): `sets` a list of (target, key, value), a value of None
        taking the property off. A fourth member, a path (["A1", "gain"]), sets that
        member inside a property that is a map of maps instead, the rest of the map as
        it is; taken off, it leaves no empty map behind. A property already at its
        value is left as it is, and when nothing changes there is no undo step."""
        ps = [cmd.PropertySet(target=s[0], key=s[1], value_json=json.dumps(s[2]), remove=s[2] is None, path=list(s[3]) if len(s) > 3 else [])
              for s in sets]
        return self.command(set_properties=cmd.SetProperties(sets=ps, label=label))

    def set_sync_point(self, track, at, reference=0, label=""):
        """Tie time `at` (flicks) on `track` to the same time on `reference` (0: the
        sequence's first picture track), so the track stays in line with it through
        edits: two "editbrain.sync_point" annotations, the point's "against" naming the
        reference's. One undo step. Returns the point's annotation id."""
        return self.command(set_sync_point=cmd.SetSyncPoint(track=track, at=int(at), reference=reference, label=label)).created

    def remove_sync_point(self, point, label=""):
        """A sync point (its annotation id, as set_sync_point returned it) taken off, its
        reference's annotation with it. One undo step."""
        return self.command(set_sync_point=cmd.SetSyncPoint(remove=point, label=label))

    def sync_by_hand(self, step, clip=0, frames=0, quarters=0):
        """A step of syncing a picture and its sound by eye and ear in the engine's
        "Sync mode" sequence: "picture" (`clip`, one with picture: all of it in from the
        start, its own sound as scratch), "sound" (`clip`, one with sound: below the
        scratch, its mark in at the sequence's mark in), "slip" (the sound moved by
        `frames` and `quarters` of a frame), "make" (a synced clip of the two as they
        are lined up, and the sequence cleared), "clear", "end" (the sequence removed).
        {"sequence", "rate", "picture", "picture_length", "scratch", "sound", "offset",
        "at", "made", "name"}."""
        return json.loads(self.command(sync_by_hand=cmd.SyncByHand(step=step, clip=clip, frames=frames, quarters=quarters)).result_json)

    def set_transition(self, tracks, at, frames=0, kind="", align="", remove=False, label="", curve=""):
        """A transition on the cut nearest `at` (flicks) on each track, `frames` long
        ("dissolve" and "centre" by default), or remove=True to take it off; on sound
        tracks a dissolve, its curve "equal_power" (the default) or "linear". Returns the
        rows GetTransitions gives for those cuts: what plays, and if it was shortened."""
        r = self.command(set_transition=cmd.SetTransition(tracks=list(tracks), at=at, kind=kind, frames=frames, align=align, remove=remove, label=label,
                                                          curve=curve))
        return json.loads(r.result_json) if r.result_json else []

    def transitions(self, sequence):
        """A sequence's transitions as they play: [{"track", "item", "from", "cut", "kind", "curve",
        "align", "frames", "before", "after", "shortened"}]."""
        return json.loads(self.query(transitions=ctl.GetTransitions(sequence=sequence)).json)

    def transitions_so_far(self, sequence):
        """`transitions` answered at once: (rows, opening). Where sound files are still
        being opened (a reel's first time on this machine, over shared storage) the
        transitions against them are left out and `opening` is how many are to come:
        ask again while it is not 0."""
        r = self.query(transitions=ctl.GetTransitions(sequence=sequence, so_far=True))
        return json.loads(r.json), r.opening

    def add_title(self, name, title=None, length=0, rate=(0, 0), props=None, label="", cut_in=False):
        """A title clip: text the engine draws, cut in like any clip (its track V1).
        `title` is any of its fields (as title() gives them; the rest default), `length`
        how long it is cut in for without marks (flicks; 0: 5 seconds) at `rate`. With
        `cut_in` it is also cut in at the record playhead as cut_title_in does, the one
        undo step (or part of the preview it is sent in). Returns its id."""
        return self.command(add_title=cmd.AddTitle(name=name, title_json=json.dumps(title or {}), length=length, rate_num=rate[0], rate_den=rate[1],
                                                   props_json=json.dumps(props or {}), label=label, cut_in=cut_in)).created

    def set_ai_policy(self, level="", unlock="", lock="", keep_locked=False):
        """The production's AI policy (SetAIPolicy, docs/ai-policy.md): `level` "none",
        "local" (this machine only) or "services" ("" as it is); `unlock` its password or
        recovery code when locked; `lock` a new password to lock it with (else unlocked
        after, unless `keep_locked`). Returns {"level", "locked", "recovery"}: the recovery
        code (shown once) when it was just locked. Refused with a wrong password."""
        r = self.command(set_ai_policy=cmd.SetAIPolicy(level=level, unlock=unlock, lock=lock, keep_locked=keep_locked))
        return json.loads(r.result_json)

    def ai_policy(self):
        """The open project's AI policy: {"level": "none" | "local" | "services", "locked",
        "by", "at"} ("services", unlocked, for a project that never chose; the hashes left
        out)."""
        raw = self.status().ai_policy_json
        p = json.loads(raw) if raw else {}
        level = p.get("level") if p.get("level") in ("none", "local", "services") else "services"
        return {"level": level, "locked": bool(p.get("locked")), "by": p.get("by", ""), "at": p.get("at", "")}

    def start_pass(self, kind, clip=0, from_frame=0, to_frame=0, track=0, name="", params=None, path="", item=0, range="", correct=None):
        """A background pass over a clip's frames (StartPass): "point" (track a point),
        "plane" (track a plane), "stabilize", "solve" (the 3D camera), "segment" (an
        automatic mask followed through the shot: params {"item", "source", "seed",
        "model", "memory_gb"}; it writes into the source, not a track), "constant" (a
        test). Frames are the file's; it runs backwards when to_frame is the smaller.
        Writes track annotation `track` (0: a new one named `name`) when it ends. The
        engine finds the clip's picture file. With `item` (a sequence item) in place of
        `clip`: the clip it plays, and with `range` "item" the frames it plays, "clip"
        every frame of the file, "marks" those between the record monitor's marks; a
        "stabilize" pass on an item sets the item to use its track. `correct` [x, y]: a
        point track put right by hand on from_frame (its sample set there, an undo step),
        the pass going on from it; with to_frame the same, only that. Returns the pass's
        id (0 when none was run); passes() follows it."""
        return self.command(start_pass=cmd.StartPass(kind=kind, clip=clip, track=track, name=name, path=path or "", from_frame=from_frame,
                                                     to_frame=to_frame, params_json=json.dumps(params or {}), item=item, range=range,
                                                     correct_json=json.dumps(list(correct)) if correct is not None else "")).created

    def clip_picture(self, clip):
        """A clip's picture file as the engine finds it: (path, its size, rate and
        frames: .width, .height, .rate_num, .rate_den, .frames) (a subclip's: its
        clip's). Raises if it has none."""
        s = self.shot(clip=clip)
        if s is None:
            raise EngineError(f"clip {clip} has no picture")  # not text
        import types
        return s["path"], types.SimpleNamespace(path=s["path"], width=s["size"][0], height=s["size"][1], rate_num=s["rate"][0], rate_den=s["rate"][1], frames=s["frames"])

    def shot(self, monitor=None, item=0, frames=(), clip=0):
        """The shot a monitor is on (GetShot), for tracking, masks and stabilizing: None,
        or {"role", "clip", "item", "sequence", "track", "number", "t", "frame" (the file
        frame under the playhead), "first", "last" (the file frames in play), "frames",
        "path", "size", "rate", "marked" (the frames between the monitor's marks, or
        None), "at" and "monitor_frames" (when each of `frames` plays)}. On the record
        monitor: the highest picture item under the playhead that plays a file; `item`:
        that sequence item's; `clip`: that clip's picture file, whole."""
        return json.loads(self.query(shot=ctl.GetShot(monitor=_monitor(monitor), item=item, frames=[int(f) for f in frames], clip=clip)).json)

    def item_times(self, item, at=(), clip=(), frames=(), start=None, source_in=None):
        """Which clip time plays at moments of a sequence item, through its speed
        (GetItemTimes): {"clip_at": the clip time at each sequence time of `at`,
        "at_clip": the sequence time each clip time of `clip` plays at, "at_frame": when
        each file frame of `frames` starts playing, "frame_at" and "file_at": the file
        frame at each of `at`, "retime": its speed as GetTimeline says it (None at
        100%), "start", "dur", "source_in"}. `start`, `source_in`: the item as drawn
        somewhere else than it is kept."""
        kw = {k: int(v) for k, v in (("start", start), ("source_in", source_in)) if v is not None}
        return json.loads(self.query(item_times=ctl.GetItemTimes(item=item, at=[int(t) for t in at], clip=[int(t) for t in clip], frames=[int(f) for f in frames], **kw)).json)

    def playing(self, sequence=0, at=None, clip=0, item=0):
        """What plays at a time of a sequence, as a clip and its time (GetPlaying): the
        clip item at `at` (None: the monitor's playhead) on the topmost track whose
        selector is on: {"item", "track", "clip", "time", "played": {"clip", "time"} (a
        multicam's angle's clip), "root": {"clip", "time"} (the clip a subclip was made
        from), "in": [{"clip", "name", "bins": [{"id", "name"}]}]}; "clip" 0 with
        nothing there. `sequence` 0: the active monitor's (a clip loaded there answered
        as itself); `clip`: that clip's root and bins; `item`: that sequence item at
        `at` (None: its start)."""
        kw = {} if at is None else {"at": int(at)}
        return json.loads(self.query(playing=ctl.GetPlaying(sequence=sequence, clip=clip, item=item, **kw)).json)

    def match_frame(self, item=0, at=None):
        """Match frame (MatchFrame): the clip under the active monitor's playhead loaded
        in the source monitor at the frame that plays there, marked in at it; from the
        source monitor on a subclip, the clip it was made from. `item`: that sequence
        item's clip at sequence time `at` instead. Returns {"clip", "time", "frame"}."""
        kw = {} if at is None else {"at": int(at)}
        return json.loads(self.command(match_frame=cmd.MatchFrame(item=item, **kw)).result_json)

    def reverse_match_frame(self):
        """Reverse match frame (ReverseMatchFrame): the source monitor's frame found in
        the record monitor's sequence on the tracks whose selectors are on, the record
        playhead put at the next place it plays. Returns {"frame", "frames"}."""
        return json.loads(self.command(reverse_match_frame=cmd.ReverseMatchFrame()).result_json)

    def pin_to_plane(self, track, item=0, label=""):
        """A picture pinned to a tracked plane (PinToPlane): `item`'s corners keyframed to
        plane `track`'s on every frame it is tracked that the item plays, one undo step.
        `item` 0: the picture on the track above the record monitor's shot at the
        playhead. Returns {"item", "keys", "plane"}."""
        return json.loads(self.command(pin_to_plane=cmd.PinToPlane(track=track, item=item, label=label)).result_json)

    def stop_pass(self, pass_id):
        """Stop a pass: what it found so far is written into its track."""
        return self.command(stop_pass=cmd.StopPass(id=pass_id))

    def passes(self):
        """The passes run and running (Status), newest last: [{"id", "kind", "clip",
        "track", "state", "done", "total", "at", "note"}]."""
        return [{"id": p.id, "kind": p.kind, "clip": p.clip, "track": p.track, "state": p.state, "done": p.done, "total": p.total,
                 "at": p.at, "note": p.note} for p in self.status().passes]

    def track(self, track):
        """A track annotation (track.point, track.plane): {"track", "kind", "clip", "name",
        "samples": [[frame, values..., confidence], ...], "pass": the pass writing it or 0},
        what a running pass has found so far included."""
        t = self.query(track=ctl.TrackQuery(track=track))
        return {"track": t.track, "kind": t.kind, "clip": t.clip, "name": t.name, "samples": json.loads(t.samples_json or "[]"), "pass": getattr(t, "pass")}

    def set_title(self, targets, changes, label=""):
        """Change titles (title clips, or items cut in from them: each item keeps its own
        copy) by `changes`, the fields to change nested as title() gives them, as one undo
        step. Refused while a monitor plays. Returns title() of the first target."""
        targets = [targets] if isinstance(targets, int) else list(targets)
        r = self.command(set_title=cmd.SetTitle(targets=targets, changes_json=json.dumps(changes), label=label))
        return json.loads(r.result_json)

    def title(self, target, size=(0, 0), picture=False):
        """A title clip's or item's title, whole, and where its parts land on a canvas of
        `size` (0: its sequence's frame, else 1920x1080): {"title", "canvas", "layout":
        {"block", "box", "anchor", "carets", "lines", "family"}, "clip", "item"}. With picture=True
        also "picture": (x, y, width, height, rgba bytes), the title as drawn there (8-bit
        R'G'B'A, straight alpha)."""
        r = self.query(title=ctl.GetTitle(target=target, width=size[0], height=size[1], picture=picture))
        out = json.loads(r.json)
        if picture:
            out["picture"] = (r.x, r.y, r.width, r.height, r.rgba)
        return out

    def clip_colour(self, clip):
        """What clip `clip`'s picture was recorded as: {"clip", "input" (as set: "auto", a
        space's id, "lut:NAME"), "detected" (what its file and camera say), "plays" (what it
        is converted from), "camera" ({"make", "model", "log"} as known), "luts" (the LUT
        files in its library), "spaces" ([{"id", "label", "log", "hdr"}])}."""
        return json.loads(self.query(clip_colour=ctl.GetClipColour(clip=clip)).json)

    def color_management(self):
        """How the open project's color is managed: {"mode" ("off" or "aces"), "modes"
        ([{"id", "label"}]), "working" ("acescct", or "" for each sequence's own color)}."""
        return json.loads(self.query(color_management=ctl.GetColorManagement()).json)

    def set_color_management(self, mode):
        """The open project's color management, the same for everyone in it: "off", or "aces"
        (every sequence composited in ACEScct, shown and rendered through the ACES output
        transform). Nothing in a sequence is rewritten. One undo step. Returns
        color_management()."""
        return json.loads(self.command(set_color_management=cmd.SetColorManagement(mode=mode)).result_json)

    def set_viewing_lut(self, name=""):
        """The open project's viewing LUT: a LUT in the project's own library
        (import_lut with no clip) that the monitors show every sequence through, and
        nothing else does (not renders, sub-masters, picture files or scopes); "" for
        none. One made for Rec. 709 goes after an ACES project's output transform, one
        made for ACEScct in its place. One undo step. Returns color_management(), whose
        "viewing_lut" says {"name", "on", "luts", "lut_purposes", "problem"}. The
        preference "color.viewing_lut_off" (true) turns it off on this machine."""
        return json.loads(self.command(set_viewing_lut=cmd.SetViewingLut(name=name)).result_json)

    def add_generated(self, kind, name="", channels=0, length=0, rate=(0, 0), props=None, label=""):
        """A generated clip, no media file: "bars" (SMPTE bars and 1 kHz tone at -20 dBFS),
        "leader" (a countdown from 8 with its 2-pop), "silence" or "adjustment" (an adjustment
        layer: a picture track only, its item's correction and effects done to what is below
        it; no sound). `channels` sound tracks
        (0: 2, a stereo pair), `length` flicks (0: its usual), at `rate`. Returns its id."""
        return self.command(add_generated=cmd.AddGenerated(kind=kind, name=name, channels=channels, length=length, rate_num=rate[0], rate_den=rate[1],
                                                           props_json=json.dumps(props or {}), label=label)).created

    def new_generated(self, kind, fill=None, name="", bin=0, cut_in=False, patch=None):
        """A new generated clip listed in `bin` and, with `cut_in` and a sequence in the
        record monitor, cut in at its playhead: one undo step (NewGenerated). `kind`
        "color" (`fill` {"kind": "solid" | "linear" | "radial", "stops": [{"colour",
        "at"}], ...}; none: black; named after its color when `name` is empty; cut in for
        5 seconds on the track V1 is patched to), "bars", "leader", "silence" or
        "adjustment" (cut in whole, each track where `patch` {"V1": track id, ...} says,
        else the track of its name; an adjustment layer on the first free picture track
        above). Returns {"clip", "name", "items", "at", "dur"}."""
        r = self.command(new_generated=cmd.NewGenerated(kind=kind, fill_json=json.dumps(fill) if fill else "", name=name, bin=bin, cut_in=cut_in,
                                                        patch_json=json.dumps(patch) if patch else ""))
        return json.loads(r.result_json)

    def isolate(self, item):
        """A second window to correct (Isolate): an adjustment layer named "Window" cut in
        over picture item `item` for the whole of it, on the first free picture track
        above, with an ellipse in the middle as its mask. One undo step. Returns {"item":
        the layer, "source": the ellipse, "clip", "track"}."""
        return json.loads(self.command(isolate=cmd.Isolate(item=item)).result_json)

    def set_channels(self, targets, layout, label=""):
        """Say how sound channels play, by hand: `layout` "mono", "stereo" (L, R) or "5.1"
        gives roles in order, repeating, or "auto" for the file's again. On clips, their
        sound tracks A1, A2...; on sequence items, the sound items in order of their tracks
        then starts. One undo step. Returns [{"id", "role"}] for items, [{"id", "roles"}]
        for clips."""
        targets = [targets] if isinstance(targets, int) else list(targets)
        r = self.command(set_channels=cmd.SetChannels(targets=targets, layout=layout, label=label))
        return json.loads(r.result_json)

    def set_clip_colour(self, clips, input="", label="", lut_file="", gives="", also=()):
        """Say what clips' pictures were recorded as: a space's id ("slog3-sgamut3cine"),
        "lut:NAME" for a LUT in the clip's library (import_lut), or "auto" for what the file
        says; or `lut_file`, a LUT file copied into each clip's library first and made its
        input. `gives` ("rec709" or "acescct") says what picture the LUT gives, kept with
        it. Converted to the sequence's Rec. 709 wherever cut in. `also`: more clips set
        to other inputs in the same undo step, [(clips, input)]. One undo step. Returns
        clip_colour() of the first clip."""
        clips = [clips] if isinstance(clips, int) else list(clips)
        more = [cmd.SetClipColour(clips=[int(c) for c in cs], input=i) for cs, i in also]
        r = self.command(set_clip_colour=cmd.SetClipColour(clips=clips, input=input, label=label, lut_file=str(lut_file), gives=gives or "", also=more))
        return json.loads(r.result_json)

    def new_title(self, text=None, bin=0, cut_in=True):
        """A new text title named "Title <n>", listed in bin `bin` (0: none) and, with
        `cut_in` and a sequence in the record monitor, cut in at its playhead for 5
        seconds on the picture track above the highest with picture there, one undo step
        (NewTitle). {"clip", "name", "item" (0 when not cut in), "track", "at", "dur"}."""
        return json.loads(self.command(new_title=cmd.NewTitle(text=text, bin=bin, cut_in=cut_in)).result_json)

    def particles_here(self, item=0):
        """The particle clip to change (GetParticlesHere): the topmost under the record
        playhead (or `item`'s), else the source monitor's: {"clip" (0 with none), "item",
        "name", "doc", "frame", "start", "dur", "source_in", "shot": {"item", "clip",
        "tracks": [{"id", "name"}]} or None}."""
        return json.loads(self.query(particles_here=ctl.GetParticlesHere(item=item)).json)

    def change_particles(self, changes, clip=0, item=0):
        """A particle clip's settings changed as its controls set them, one undo step
        (ChangeParticles): `changes` any of "from", "track", "where", a number by its name,
        "kind", "sim", "spin", "tint", "react", "colour", "shape", "blend", "next_seed",
        "burst", "take", "lane". clip 0: the one under the record playhead (or `item`'s).
        {"clip", "doc": the document as kept}."""
        return json.loads(self.command(change_particles=cmd.ChangeParticles(clip=clip, item=item, changes_json=json.dumps(changes))).result_json)

    def follow_on(self, clip=0, sequence=0):
        """Where a clip or a sequence says the lines after the edit list's last row
        (GetFollowOn): {"want": the words looked for, "row": the first word found, its
        number among words()' words for the same clip or sequence, or None}."""
        return json.loads(self.query(follow_on=ctl.GetFollowOn(clip=clip, sequence=sequence)).json)

    def gather_media(self, dry_run=False, resume=False):
        """The open project's media gathered into its own library (GatherMedia): each file
        it plays from another library relinked to the same file in its own (an undo step
        each, "Gather media"), ingested into it first if it is not there (relinked by the
        engine once in: gather() follows those); one whose source is gone is left, and
        named. {"files", "relinked", "ingesting": [{"key", "source", "library", "job"}],
        "missing": [name], "jobs"}; dry_run changes nothing: {"files", "relink": [{"key",
        "to"}], "ingest": [{"key", "source"}], "missing"}. With `resume`, ingest paused
        is resumed when files are to be ingested."""
        return json.loads(self.command(gather_media=cmd.GatherMedia(dry_run=dry_run, resume=resume)).result_json)

    def gather(self):
        """The files gather_media() is still bringing in, and how those of the last one
        ended (GetGather): {"waiting": [{"key", "source", "library", "job"}], "ended":
        [{"key", "source", "state" ("relinked", or how its ingest ended), "to", "note"}]}."""
        return json.loads(self.query(gather=ctl.GetGather()).json)

    def wait_gather(self, timeout=None, every=0.2):
        """Wait until gather_media() has nothing left to bring in: gather()'s "ended" then.
        TimeoutError past `timeout` seconds."""
        t0 = time.monotonic()
        while True:
            got = self.gather()
            if not got["waiting"]:
                return got["ended"]
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"{len(got['waiting'])} files still being gathered after {timeout} s")  # not text
            time.sleep(every)

    def check_files(self, libraries=(), stop=False):
        """Look whether a library's media is where the library keeps it, in the background
        (CheckFiles): `libraries` its parts, by id or folder (or one). stop=True stops the
        check that is going. {"started", "stopping"}; status().file_check says how far it
        has got, file_check() what it found."""
        libraries = [libraries] if isinstance(libraries, str) else list(libraries)
        return json.loads(self.command(check_files=cmd.CheckFiles(libraries=libraries, stop=stop)).result_json)

    def file_check(self, library=""):
        """What the checks of files found (GetFileCheck): {"last": the last check of
        `library` (its id) on this machine, {"at", "files", "folders", "missing": [media
        key]} or None; "going": the check running now or None; "ended": the last that
        ended, {"library", "name", "found", "error"} or None}."""
        return json.loads(self.query(file_check=ctl.GetFileCheck(library=library)).json)

    def wait_check_files(self, timeout=None, every=0.1):
        """Wait until no check of files is going: file_check()'s "ended" then.
        TimeoutError past `timeout` seconds."""
        t0 = time.monotonic()
        while True:
            got = self.file_check()
            if got["going"] is None:
                return got["ended"]
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"the check of files not finished after {timeout} s")  # not text
            time.sleep(every)

    def find_footage(self, text, sequence=0):
        """One search over the footage (FindFootage): the words said, clips' names, people
        and shots, and the markers and notes of `sequence` and its clips. [{"title",
        "rows": [{"label", "clip", "in", "dur"}]}], each row a stretch of a clip."""
        return json.loads(self.query(find_footage=ctl.FindFootage(text=text, sequence=sequence)).json)

    def transcripts(self, media, stamps=(), levels=False):
        """Media files' transcripts as their libraries keep them (GetTranscript), read
        on a thread of the engine's own: for each key of `media`, in order, {"media",
        "stamp", "transcript"}: the transcript {"words": [{"text", "start", "end", "p",
        "speaker", "removed", "was", "suspect"}], "sentences", "pauses", "speakers":
        [{"name"}], "language", "model"}, or None with none. `stamps`, one for each key
        as an earlier answer gave it: where the transcript has not changed since, the
        answer is {"media", "stamp", "same": True} with nothing read. With `levels`,
        its sound's levels too."""
        media = [media] if isinstance(media, str) else list(media)
        return json.loads(self.query(transcript=ctl.GetTranscript(media=media, stamps=list(stamps), levels=levels)).json)

    def transcript(self, media, levels=False):
        """One media key's transcript (transcripts()), or None if it has none."""
        return self.transcripts([media], levels=levels)[0]["transcript"]

    def transcriber(self):
        """Where the transcriber is on this machine (GetTranscriber): {"folder" (None when
        it cannot run), "why", "install_folder", "installed"}."""
        return json.loads(self.query(transcriber=ctl.GetTranscriber()).json)

    def long_gop_helper(self):
        """The long-GOP helper (GetLongGopHelper): {"on" (the preference
        media.long_gop_helper), "program", "available", "running", "version", "protocol",
        "hardware", "why" ("" when it can run)}. Turned on, it is started to say so."""
        return json.loads(self.query(long_gop_helper=ctl.GetLongGopHelper()).json)

    def item_settings(self, item):
        """A sequence item's settings in groups, to paste onto others (GetItemSettings):
        {"item", "kind" ("Video" or "Audio"), "name", "groups": a picture's {"transform",
        "mask", "frame", "effects", "compositing", "correction"} or a sound's {"sound"}}."""
        return json.loads(self.query(item_settings=ctl.GetItemSettings(item=item)).json)

    def paste_settings(self, settings, items, groups=()):
        """Put settings item_settings() gave (its "groups") onto `items`: the picture's
        groups onto the picture items, the sound's onto the sound items, as one undo step
        (PasteSettings). `groups` names which ("transform", "mask", "frame", "effects",
        "compositing", "correction", "sound"); none: all it holds. {"changed": how many
        items, "groups": those pasted, "notes": [what to know]}."""
        return json.loads(self.command(paste_settings=cmd.PasteSettings(settings_json=json.dumps(settings), groups=list(groups), items=list(items))).result_json)

    def delivery_matte(self, aspect="2.39", sequence=0, bin=0):
        """A delivery matte on `sequence` (0: the record monitor's): black bars outside a
        frame of `aspect` ("2.39", "1.85", "4:3", "9:16", "4:5", "1:1"), a title cut in over
        the whole sequence on a new track above the rest, its clip listed in bin `bin`
        (0: none); one there already changes its aspect; aspect "" takes it off. One undo
        step (DeliveryMatte). {"sequence", "item", "clip", "aspect", "made"}."""
        return json.loads(self.command(delivery_matte=cmd.DeliveryMatte(sequence=sequence, aspect=aspect, bin=bin)).result_json)

    def add_key(self, item, keyer="chroma"):
        """A key ("chroma", "luma" or "difference") added to a picture item; a chroma key's
        screen color found from the edges of the picture the active monitor shows (AddKey).
        {"source": the key's id, "colour" (None when none was found), "box", "note"}."""
        return json.loads(self.command(add_key=cmd.AddKey(item=item, keyer=keyer)).result_json)

    def set_despill(self, item, on=None, source=0, label="", **fields):
        """A keyed item's despill on or off (None with no fields: the other of what it is;
        one is added for key `source`'s color, 0 its first key, when it has none), and its
        settings changed (amount, method, channel). One undo step (SetDespill). {"on",
        "added", "despill"}."""
        return json.loads(self.command(set_despill=cmd.SetDespill(item=item, source=source, on=on, fields_json=json.dumps(fields) if fields else "", label=label)).result_json)

    def set_clip_alpha(self, clips, read="", invert=None, label=""):
        """Say how clips' alpha elements (their shots' own transparency) are read: `read`
        "straight", "premultiplied" or "ignore"; `invert` True or False. Either left out
        stays as it is. One undo step. Returns {"alpha", "alpha_read", "alpha_invert"} of
        the first clip."""
        clips = [clips] if isinstance(clips, int) else list(clips)
        inv = "" if invert is None else ("on" if invert else "off")
        r = self.command(set_clip_alpha=cmd.SetClipAlpha(clips=clips, read=read, invert=inv, label=label))
        return json.loads(r.result_json)

    def import_lut(self, path, clip=0, takes="", gives="", viewing=False, look_of=()):
        """Copy a LUT file (.cube or .3dl) into the library of `clip`'s picture, or with
        no clip into the open project's own library (an adjustment layer's look, the
        viewing LUT); its name there, for set_clip_colour(clip, "lut:" + name) or a
        correction's look. `takes` and `gives` say what it is for (set_lut_purpose). With
        `viewing` (and no clip) it is made the project's viewing LUT too, an undo step.
        `look_of`: picture items or tracks whose correction takes it as its look, one
        undo step ("Color look")."""
        r = self.command(import_lut=cmd.ImportLut(path=str(path), clip=clip, takes=takes, gives=gives, viewing=viewing, look_of=list(look_of)))
        return json.loads(r.result_json)["name"]

    def set_lut_purpose(self, name, takes="", gives="", clip=0):
        """What LUT file `name` (in the library of `clip`'s picture; no clip: the
        project's own) is for: the picture it takes (a color space's id: "rec709",
        "acescct", a camera's log) and gives ("rec709" or "acescct"); both empty for
        nothing said. A look is applied through the picture it takes: one made for
        Rec. 709 in an ACES project by way of the output transform and back; one made for
        ACEScct is refused outside ACES. Not an undo step. Returns {"name", "takes",
        "gives"}; clip_colour() and correction() list them as "lut_purposes"."""
        r = self.command(set_lut_purpose=cmd.SetLutPurpose(clip=clip, name=name, takes=takes, gives=gives))
        return json.loads(r.result_json)

    def correction(self, target, histogram=False, pick=()):
        """A picture item's or track's color correction: {"target", "kind" ("item" or
        "track"), "correction" (every control), "set" (any off its default), "track" and
        "track_set" (an item's track, and whether it has one of its own), "luts" (LUT files
        in its media's libraries, for "look"), "solo" (what set_correction_solo has
        soloed of it, or None)}. histogram: also "histogram", 256 counts of the record
        monitor's parked frame by brightness with this correction not applied (None
        while it plays), and "histogram_channels", the same of its red, green and blue
        (three lists of 256). pick ((x, y) or (left, top, right, bottom) in canvas pixels):
        also "picked", {"color", "secondary"}: that frame's color there before the
        correction, and the secondary that picks it (for set_correction's
        "secondaries")."""
        return json.loads(self.query(correction=ctl.GetCorrection(target=target, histogram=histogram, pick=list(pick))).json)

    def set_correction(self, targets, correction=None, replace=False, label=""):
        """Correct picture items (that use only) or tracks (everything on them, after each
        item's own): `correction` a dict of the controls to set, the rest kept, or reset
        with replace=True: "lift", "gamma", "gain", "offset" as [r, g, b]; "contrast",
        "pivot", "saturation", "temperature", "tint"; "look" (a LUT in the library by
        name, import_lut; None for none); "bypass"; "curves" ({"master": [[x, y], ...],
        "red", "green", "blue", "hue_hue", "hue_saturation", "hue_luma",
        "luma_saturation"}); "ranges" with "shadows", "midtones", "highlights" (each
        range's own controls); "secondaries" (up to 4, each what it picks and its
        "controls"): SetCorrection in the API reference says each. One undo step.
        Returns correction() of the first target."""
        targets = [targets] if isinstance(targets, int) else list(targets)
        r = self.command(set_correction=cmd.SetCorrection(targets=targets, correction_json=json.dumps(correction or {}), replace=replace, label=label))
        return json.loads(r.result_json)

    def ofx_plugins(self, brief=False):
        """The OpenFX picture effects on this machine, as the last scan found them:
        {"plugins": [{"id", "path", "label", "group", "version", "generator", "usable",
        "why", "second" (its input given what lies under the clip, "" for none),
        "params"}], "failed", "folders", "scanned", "scanning", "last"}. brief:
        each without its "params"."""
        return json.loads(self.query(ofx=ctl.GetOfx(brief=brief)).json)

    def scan_ofx(self, all=False, folders=None):
        """Look through the OpenFX plugin folders in the background (ofx_plugins() says
        "scanning" until done). folders: the user's own folders, replacing those set."""
        return json.loads(self.command(scan_ofx=cmd.ScanOfx(all=all, folders=list(folders or []), set_folders=folders is not None)).result_json)

    def ofx(self, item):
        """A picture item's OpenFX effects: {"item", "effects": [{"plugin", "label",
        "values", "set", "off", "problem", "second"}], "rendered" (playback shows them),
        "from", "to" (where the item lies, in flicks)}."""
        return json.loads(self.query(ofx=ctl.GetOfx(item=item)).json)

    def set_ofx(self, item, effects, label=""):
        """A picture item's OpenFX effects, replacing those it has: a list of {"plugin",
        "values" ({setting: value}), "off"}, applied in order to its finished picture.
        One undo step. They are in every render; playback shows them from the item's
        render, or from a timeline render where a plugin takes what lies under the item
        as its second picture. Returns ofx(item)."""
        return json.loads(self.command(set_ofx=cmd.SetOfx(item=item, effects_json=json.dumps(list(effects)), label=label)).result_json)

    def speaker_test(self, channel=""):
        """Bursts of noise on one speaker of the active monitor's sound output, over
        whatever plays, until another is chosen or it is turned off: "FL", "FR", "FC",
        "LFE", "BL", "BR", "SL", "SR", or "" for off. Something must be loaded in that
        monitor. Returns {"channel", "output", "channels"}."""
        return json.loads(self.command(set_speaker_test=cmd.SetSpeakerTest(channel=channel)).result_json)

    def send_shot(self, item, target="", handles=None, folder="", name="", plate=""):
        """A picture item's own media out to a compositing app as a shot: its frames,
        copied, with `handles` frames before and after (8 unless given), into
        "<folder>/<name>" (folder "": Shots in the output folder) as plate/<name>_plate.mov,
        with shot.json and, for target "nuke" or "fusion", a script reading the plate and
        writing the result. plate "exr": the plate as an OpenEXR image sequence
        (plate/<name>_plate.1001.exr and on, the picture's own coded values) and the
        result expected as one; "" for the "shots.plate" preference, else a movie. One
        undo step. Returns the shot as shots() lists it. The item's matte, if it has one, goes too, as
        gray frames in "<folder>/<name>/matte" (the shot's "matte")."""
        m = cmd.SendShot(item=item, target=target, folder=folder, name=name, plate=plate)
        if handles is not None:
            m.handles = handles
        return json.loads(self.command(send_shot=m).result_json)

    def shots(self, sequence):
        """A sequence's shots sent out: {"sequence", "shots": [{"item", "track", "name",
        "folder", "target", "plate", "script", "frames", "head", "tail", "first", "state"
        ("making", "out", "back", "taking", "in", "failed"), "problem", "result",
        "versions", "playing"}]}."""
        return json.loads(self.query(shots=ctl.GetShots(sequence=sequence)).json)

    def take_shot(self, item, path="", bin=0):
        """Bring a shot's result back: the movie at `path`, or the folder of an image
        sequence ("" the newest in its result folder; a sequence is read into a movie
        aside first, the reply then saying "reading") into the project's library, the shot's item playing it frame for frame
        where the original was. Its clip goes in the bin the shot's newest version is
        in, else `bin`, else the original clip's (else one named Shots), stacked there
        on the versions before it, newest on top. One undo step once it is in (watch
        shots() for "in"). Returns {"item", "file", "library", "job", "version", "bin"}."""
        return json.loads(self.command(take_shot=cmd.TakeShot(item=item, path=path, bin=bin)).result_json)

    def write_shot_script(self, clip, folder=""):
        """A shot version's script (the Nuke script or Fusion composition as it stood when
        the version's result was taken, kept in the project) written out for its app,
        versioned up: as the shot's next version's script, its result named for that
        version, into `folder`, else the shot's own. One already begun there is left
        ("begun"). Not an undo step. Returns {"clip", "path", "app" ("nuke" or "fusion"),
        "name", "version", "begun"}."""
        return json.loads(self.command(write_shot_script=cmd.WriteShotScript(clip=clip, folder=folder)).result_json)

    def keep_shot_script(self, clip, path=""):
        """The script kept with a shot's version put right: a result taken before the
        script was saved has it as it was sent, with none of the work (its
        "editbrain.shot_script" says "state": "as_sent"). Keeps in its place the copy the
        result's render left beside it, else the script in the shot's folder as it stands
        now, else the file `path`. One undo step. The next version's script, written out
        from the one kept before and not changed since, is removed so it is written again
        from this. Returns {"clip", "from", "name", "app", "state" ("rendered" or
        "saved"), "cleared"}."""
        return json.loads(self.command(keep_shot_script=cmd.KeepShotScript(clip=clip, path=path)).result_json)

    def set_shot_version(self, item, version):
        """Which of a shot's versions its item plays: 0 the original, 1 the first result
        taken, and on. One undo step. Returns the shot as shots() lists it. A version plays without the
        item's mattes and effects (set aside, back with the original); its correction,
        Transform and speed change stay."""
        return json.loads(self.command(set_shot_version=cmd.SetShotVersion(item=item, version=version)).result_json)

    def set_correction_solo(self, target=0, part="", secondary=0):
        """Show, in place of the picture `target` (an item or a track) is on, how much of
        each pixel a part of its correction takes, white all of it and black none:
        `part` "shadows", "midtones" or "highlights", or "secondary" with `secondary`
        counted from 1; "" for nothing soloed (target 0: whatever is). A way of looking:
        not an undo step, not saved, not in renders. Returns correction() of the target,
        whose "solo" says what is soloed."""
        r = self.command(set_correction_solo=cmd.SetCorrectionSolo(target=target, part=part, secondary=secondary))
        return json.loads(r.result_json) if r.result_json else None

    def compositing(self, target):
        """A picture item's Transform and compositing: {"target", "kind": "item",
        "compositing" (every setting), "set" (any off its default), "canvas" ([w, h]),
        "linear" (its sequence's blending)}; for a sequence {"target", "kind":
        "sequence", "linear"}; for a clip its own Transform {"target", "kind": "clip",
        "compositing" (position, scale, rotation, anchor, flip, crop), "set", "canvas"
        (its own frame)}. An item's "corners" are where it plays, its clip's under its own."""
        return json.loads(self.query(compositing=ctl.GetCompositing(target=target)).json)

    def set_compositing(self, targets, settings=None, replace=False, label="", key_at=None, also=(), flip="", add_effect="", no_mask=False):
        """Where picture items go and how they land on what is below: `settings` a dict of
        those to set, the rest kept, or reset with replace=True: "position" [x, y] pixels,
        "scale" a factor or [x, y], "rotation" degrees clockwise, "anchor" [x, y] from the
        picture's center, "flip" [h, v], "crop" [left, right, top, bottom] fractions,
        "opacity" 0 to 1, "blend" a mode's name ("multiply", "screen", ...), "alpha"
        "use", "ignore" or "invert". A sequence takes {"linear": bool}. A clip takes its
        own Transform (position, scale, rotation, anchor, flip, crop, in its own frame's
        pixels): its picture moved everywhere it is used, under each item's own. One undo step.
        `key_at` (a sequence time): each setting named that has keyframes on an item
        playing then gets a key there at its new value, in the same step. In the same
        step too: `also`, [(targets, settings)] given other settings (a pair set by one
        half, each item keeping its other half); `flip` "horizontal" or "vertical", each
        item turned over from how it is; `add_effect`, an effect of that kind at the end
        of each item's effects; `no_mask`, each item's whole mask taken off. Returns
        compositing() of the first target."""
        targets = [targets] if isinstance(targets, int) else list(targets)
        kw = {} if key_at is None else {"key_at": int(key_at)}
        more = [cmd.SetCompositing(targets=[t] if isinstance(t, int) else list(t), compositing_json=json.dumps(v or {})) for t, v in also]
        r = self.command(set_compositing=cmd.SetCompositing(targets=targets, compositing_json=json.dumps(settings or {}), replace=replace, label=label,
                                                            also=more, flip=flip, add_effect=add_effect, no_mask=no_mask, **kw))
        return json.loads(r.result_json)

    def add_edit(self, tracks, at, label=""):
        """Avid's Add Edit: split the item `at` (flicks) falls inside on each of `tracks`,
        one undo step; both halves play on as before (a through edit, "through" on the
        right half in timeline())."""
        tracks = [tracks] if isinstance(tracks, int) else list(tracks)
        self.command(add_edit=cmd.AddEdit(tracks=tracks, at=at, label=label))

    def join_edit(self, tracks=(), at=0, label="", points=()):
        """Join the through edits at `at` (flicks) on `tracks` back into one item each,
        one undo step; or those at each of `points`, a list of (track, at), the whole
        one undo step."""
        tracks = [tracks] if isinstance(tracks, int) else list(tracks)
        self.command(join_edit=cmd.JoinEdit(tracks=tracks, at=at, label=label, points=[cmd.EditAt(track=t, at=a) for t, a in points]))

    def set_scopes(self, windows, values=""):
        """Draw scopes of the record monitor's picture into windows the client owns:
        `windows` a list of (X11 window id, kind), kind "waveform", "parade",
        "vectorscope" or "histogram"; replaces the last list, empty lets go of them all.
        Windows left out may be destroyed once this returns. In an ACES project they
        measure the picture as the monitors show it; values="working" measures what it
        is worked on as (ACEScct)."""
        self.command(set_scopes=cmd.SetScopes(windows=[ctl.ScopeWindow(window=w, kind=k) for w, k in windows], values=values))

    def meters(self):
        """The active monitor's sound as it plays: each track's highest level and the
        mix's since the last call (anyone's), as sample values (1.0 full scale), and the
        mix's loudness (LUFS; -inf for none). Returns the Meters message: tracks (track,
        peak), master_left, master_right, momentary, short_term, integrated, true_peak,
        sounding."""
        return self.query(meters=ctl.GetMeters())

    def fonts(self):
        """The font families on this machine, and the one a missing font is drawn in:
        (families, default)."""
        f = self.query(fonts=ctl.GetFonts())
        return list(f.families), f.default_family

    def begin(self, label="", preview=False):
        """Edits until commit() undo as one step. With preview=True they are tried: the
        playing session plays them and this connection reads them, while every other
        connection sees only the commit; abort() drops them."""
        return self.command(begin=cmd.BeginTransaction(label=label, preview=preview))

    def commit(self):
        return self.command(commit=cmd.CommitTransaction())

    def abort(self, reopen=False):
        """Drop the open transaction. reopen, with a preview open: drop its edits and keep
        it open, what plays staying as it was until the next edit (a drag remade)."""
        return self.command(abort=cmd.AbortTransaction(reopen=reopen))

    def undo(self):
        """Take back your last step; one touching what someone else holds now is skipped
        for the latest one before it that can go. Returns its label, which says what
        was skipped and why."""
        r = self.command(undo=cmd.Undo())
        return json.loads(r.result_json).get("undid", "") if r.result_json else ""

    def redo(self):
        return self.command(redo=cmd.Redo())

    def mark_version(self, name):
        return self.command(mark_version=cmd.MarkVersion(name=name))

    def go_to_version(self, name):
        return self.command(go_to_version=cmd.GoToVersion(name=name))

    def steps(self, limit=0, sequence=0):
        """Your own undo steps in the open project, oldest first: {"head" (the step the
        project is at), "steps": [{"n", "label", "at" (unix seconds, or None), "made"
        (False: undone, Redo brings it back), "touched": [{"id", "kind", "name"}],
        "held_by" (who else holds what it wrote now, or "")}]}. The newest `limit` (200
        by default); with `sequence`, only the steps that wrote it."""
        return json.loads(self.query(steps=ctl.GetSteps(limit=limit, sequence=sequence)).json)

    def go_to_step(self, step):
        """Undo or redo until the project is as it was after step `step` (a step's "n";
        0 is before the first): the steps after it stay for Redo until a new edit."""
        return self.command(go_to_step=cmd.GoToStep(step=step))

    def sequence_names(self):
        """Every sequence of the open project as [{"id", "name"}], by id, from the
        project's index: none is read for it, so it is at once however big the project
        is (project() reads them all)."""
        p = self.query(project=st.GetProject(header=True, sequence_names=True))
        return (json.loads(p.json) if p.json else {}).get("sequence_names") or []

    def project(self, header=False, sequences=(), annotations_of=()):
        """The open project: {"open", "path", "version", "head" (its history step), "undo",
        "redo", "in_transaction", "versions", "props", "sequences", "relationships",
        "annotations"}. With `header`, only what it is ({"open", "path", "version", "id",
        "props", ...}): no sequences read or sent, at once however big the project is; with `sequences`,
        those sequences too (in "sequences"), and with `annotations_of`, the annotations on
        those ids (in "annotations")."""
        p = self.query(project=st.GetProject(header=header or bool(sequences) or bool(annotations_of), sequences=list(sequences), annotations_of=list(annotations_of)))
        out = json.loads(p.json) if p.json else {}
        out.update(open=p.open, path=p.path, version=p.version, undo=p.undo_label or None, redo=p.redo_label or None,
                   in_transaction=p.in_transaction, versions={v.name: v.entry for v in p.versions}, head=p.head)
        return out

    def changes(self, since):
        """Updates after version `since`: (version, [{"version", "label", "changes"}]),
        or (version, None) when too far behind to catch up (read project() instead)."""
        c = self.query(changes=st.GetChanges(since=since))
        return c.version, (None if c.reload else json.loads(c.updates_json))



def test_media(rest="", socket_path=None):
    """A path in the checks' media: the "test-media" media location of the running
    engine, so moving the test media to another drive is one setting. `rest` is written
    with /, and joined with the system's separator (on Windows a path with both kinds in it
    was compared against the same file named by the system, and differed)."""
    root = Engine(socket_path).media_location("test-media")
    return os.path.join(root, *rest.split("/")) if rest else root
