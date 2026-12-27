"""AI ▸ Generate a shot…: making media by hand, without an AI.

The Make box: what to make (the words), what it is made with (the models this machine
may run itself and those of the services a key is kept for: the engine's GetGenerators),
its length and seed, a frame to start from (the record monitor's, as it stands), and what
will happen: the sequence it is made for, the size and rate the model makes and what it
is delivered as, about how long, and where it comes in (the project's library, its
Generated bin). All of that is the engine's to say (GetGeneratePlan, QuoteGenerate); the
box shows it. Making here, editing waits (generating.py) until the shot is in and ComfyUI
has stopped: the box says so on its button.

Make asks the engine (Generate), which answers with the job; its end is said in the
status bar. Make it again makes the last one again with another seed.

A service's price is asked when its model is chosen and said on the button ("Make for
$0.42"), with this month's spending and its limit; editing goes on while a service makes
it, so it is followed in Show jobs (with Stop, which cancels a request still queued)."""

import threading
import time

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import generating as G
from editbrain_shell.actions import action

LAST = {}  # the last make's settings, for Make it again
SHELL = {}  # {"shell": the shell}, for the right-click's test (it is given only what was clicked)


class Priced(QtCore.QObject):
    said = QtCore.Signal(str, object)  # model, quote (or the error said)


KINDS = {"still": "image"}  # a model's kind as the box's What to make has it


def generators(engine, fresh=False):
    """What can make shots (the engine's GetGenerators), with "models": every model the
    box may offer by name."""
    g = engine.generators(fresh=fresh)
    g["models"] = {m["name"]: m for m in g["local"]["models"] + g["services"]}
    return g


def settings_of(request):
    """A make's settings as the box keeps them, from a Generate as the engine has it (a
    job's "request", a clip's GetGenerated)."""
    r = request or {}
    return {"workflow": r.get("model"), "prompt": r.get("prompt", ""), "seconds": r.get("seconds"), "seed": r.get("seed"), "from_frame": bool(r.get("from_frame")),
            "cut_in": bool(r.get("cut_in")), "title": r.get("title") or "", "sound": r.get("sound") or None, "start_frame_file": r.get("start_frame_file") or None,
            "started_from": r.get("started_from") or None, "video_from": r.get("video_from") or None, "video_where": r.get("video_where") or None,
            **({"usd": r["agreed_usd"]} if r.get("agreed_usd") is not None else {})}


def to_generate(s):
    """Settings `s` as the engine's Generate takes them."""
    return {"model": s.get("workflow"), "prompt": s.get("prompt", ""), "seconds": s.get("seconds"), "seed": s.get("seed"), "title": s.get("title") or "",
            "sound": s.get("sound") or "", "agreed_usd": s.get("usd"), "from_frame": bool(s.get("from_frame")), "start_frame_file": s.get("start_frame_file") or 0,
            "started_from": s.get("started_from"), "video_where": s.get("video_where") or "", "video_from": s.get("video_from"), "cut_in": bool(s.get("cut_in"))}


class MakeBox(QtWidgets.QWidget):
    """The form that makes a shot or a still: in the Generate panel (kinds/generate.py),
    never a dialog over the work. Make makes it
    (on_make(settings), else run()) and the form stays, to change and make again."""

    def __init__(self, shell, kind="video", from_frame=False, gens=None, on_make=None):
        """`gens`: what can make shots (generators(); a check gives its own)."""
        super().__init__()
        self.shell = shell
        self.on_make = on_make
        self.kind = kind
        self.take(gens or generators(shell.engine))
        if not self.offered:
            self.offered = list(self.all_offered)
        self.quotes = {}  # model -> the service's quote, or the error said
        self.kept_start = None  # (file id, where) of the frame a shot made again started from
        self.kept_video = None  # {"clip", "in_s", "out_s"...} of the video a shot made again came from
        self.video_where_set = False  # Video from chosen for this model already (else from the marks)
        self.priced = Priced()
        self.priced.said.connect(self.on_price)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel(TX.tr("What to make")), 1)
        self.kinds = QtWidgets.QComboBox()
        self.kinds.addItem(TX.tr("A shot"), "video")
        self.kinds.addItem(TX.tr("A still"), "image")
        self.kinds.setCurrentIndex(0 if kind == "video" else 1)
        self.kinds.currentIndexChanged.connect(lambda _i: self.set_kind(self.kinds.currentData()))
        top.addWidget(self.kinds)
        lay.addLayout(top)
        trow = QtWidgets.QHBoxLayout()
        trow.addWidget(QtWidgets.QLabel(TX.tr("Shot title")))
        self.title = QtWidgets.QLineEdit()
        self.title.setToolTip(TX.tr("The made shot's name. Empty: the shot it is made from with _Gen_v001 (versioned up), else a unique shot id. Never the prompt."))
        self.title.textChanged.connect(lambda _t: self.explain())
        trow.addWidget(self.title, 1)
        lay.addLayout(trow)
        self.prompt = QtWidgets.QPlainTextEdit()
        self.prompt.setPlaceholderText(TX.tr("A narrow forest road winding into fog at dawn, slow push in."))
        self.prompt.setFixedHeight(84)
        lay.addWidget(self.prompt)
        grid = QtWidgets.QGridLayout()
        grid.addWidget(QtWidgets.QLabel(TX.tr("Made with")), 0, 0)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Length")), 0, 1)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Seed")), 0, 2)
        self.model = QtWidgets.QComboBox()
        self.fill_models()
        grid.addWidget(self.model, 1, 0)
        self.length = QtWidgets.QSpinBox()
        self.length.setRange(1, 20)
        self.length.setValue(4)
        self.length.setSuffix(" s")
        grid.addWidget(self.length, 1, 1)
        self.seed = QtWidgets.QLineEdit()
        self.seed.setPlaceholderText(TX.tr("Any (a new throw)"))
        grid.addWidget(self.seed, 1, 2)
        lay.addLayout(grid)
        sound_row = QtWidgets.QHBoxLayout()
        self.sound_label = QtWidgets.QLabel(TX.tr("Sound"))
        sound_row.addWidget(self.sound_label)
        self.sound = QtWidgets.QComboBox()
        for value, label in self.gens.get("sounds") or []:
            self.sound.addItem(label, value)
        self.sound.setToolTip(TX.tr("Sound made with the shot. \"No music\" asks the model for natural sound only: "
                              "no score, song or background music (it goes in the model's negative prompt where it has one)"))
        sound_row.addWidget(self.sound, 1)
        vrow = QtWidgets.QHBoxLayout()
        vrow.setContentsMargins(0, 0, 0, 0)
        vrow.addWidget(QtWidgets.QLabel(TX.tr("Video from")))
        self.video_where = QtWidgets.QComboBox()
        self.video_where.addItem(TX.tr("the record monitor's marks (your cut)"), "record")
        self.video_where.addItem(TX.tr("the source monitor's marks (a clip)"), "source")
        self.video_where.setToolTip(TX.tr("The piece of footage a video model is given: what is marked in and out on that monitor"))
        vrow.addWidget(self.video_where, 1)
        self.video_box = QtWidgets.QWidget()
        self.video_box.setLayout(vrow)
        self.video_box.hide()
        lay.addWidget(self.video_box)
        self.video_where.currentIndexChanged.connect(lambda _i: self.explain())
        self.sound_box = QtWidgets.QWidget()
        self.sound_box.setLayout(sound_row)
        sound_row.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.sound_box)
        self.from_frame = QtWidgets.QCheckBox(TX.tr("Start from the record monitor's frame, as it stands"))
        self.from_frame.setChecked(from_frame)
        lay.addWidget(self.from_frame)
        self.cut_in = QtWidgets.QCheckBox(TX.tr("Cut it in at the record playhead when it's in (on V2)"))
        lay.addWidget(self.cut_in)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.info.setObjectName("makeInfo")
        self.info.setStyleSheet(f"#makeInfo {{ background: {shell.theme.color('base').name()}; border: 1px solid {shell.theme.color('edge').name()}; border-radius: 6px; padding: 10px; }}")
        lay.addWidget(self.info)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.make = QtWidgets.QPushButton(TX.tr("Make (editing waits)"))
        self.make.setProperty("kind", "primary")  # the form's one primary (docs/design-guide.md)
        self.make.setDefault(True)
        self.make.clicked.connect(self.do_make)
        row.addWidget(self.make)
        lay.addLayout(row)
        lay.addStretch(1)  # packed at the top, whatever the panel's height
        for w in (self.model, self.length, self.from_frame):
            (w.currentIndexChanged if w is self.model else w.valueChanged if w is self.length else w.toggled).connect(self.explain)
        self.sound.currentIndexChanged.connect(self.explain)
        self.explain()

    def take(self, gens):
        """What can make shots, as the engine says: the models of the kind chosen."""
        self.gens = gens
        if "models" not in gens:
            gens["models"] = {m["name"]: m for m in gens["local"]["models"] + gens["services"]}
        self.fits = gens["local"]
        rows = lambda ms: [(m["name"], m["title"], KINDS.get(m["kind"], m["kind"])) for m in ms]
        self.all_offered, self.all_services = rows(gens["local"]["models"]), rows(gens["services"])
        self.offered = [o for o in self.all_offered if o[2] == self.kind]
        self.services = [o for o in self.all_services if o[2] == self.kind]

    def row(self, name):
        """What the engine says of model `name` ({} for none)."""
        return self.gens["models"].get(name) or {}

    def fill_models(self):
        """The models for the kind chosen: this machine's, then the services' with a key."""
        keep = self.model.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        for n, title, k in self.offered:
            self.model.addItem(TX.tr("{title} · this machine", title=title), n)
        for n, title, k in self.services:
            self.model.addItem(title, n)
        if not self.services:
            self.model.addItem(TX.tr("Services elsewhere: keep a key in Settings ▸ Generative AI"), None)
            self.model.model().item(self.model.count() - 1).setEnabled(False)
        i = self.model.findData(keep) if keep else -1
        self.model.setCurrentIndex(i if i >= 0 else 0)
        self.model.blockSignals(False)

    def set_kind(self, kind):
        """A shot or a still: its models offered."""
        self.kind = kind
        i = self.kinds.findData(kind)
        if i >= 0 and self.kinds.currentIndex() != i:
            self.kinds.blockSignals(True)
            self.kinds.setCurrentIndex(i)
            self.kinds.blockSignals(False)
        self.take(self.gens)
        self.fill_models()
        self.explain()

    def refresh_options(self):
        """What this machine and the services offer, asked again (a key kept, ComfyUI set up)."""
        self.gens = generators(self.shell.engine, fresh=True)
        self.set_kind(self.kind)

    def do_make(self):
        s = self.settings()
        if not s["prompt"] and self.row(s.get("workflow")).get("needs_prompt", True):
            self.shell.say(TX.tr("Say what to make first"))
            self.prompt.setFocus()
            return
        try:
            (self.on_make or (lambda x: run(self.shell, x)))(s)
        except Exception as e:  # noqa: BLE001
            self.shell.say(TX.tr("Not made: {problem}", problem=e))

    def workflow(self):
        return self.model.currentData()

    def plan(self):
        """What making it now would do, as the engine says (GetGeneratePlan)."""
        return self.shell.engine.generate_plan(**to_generate(self.settings(_plain=True)))

    def explain(self, *_):
        wf = self.workflow()
        m = self.row(wf)
        service = bool(m.get("service"))
        # The production's AI policy (docs/ai-policy.md): said here, Make grayed, before a
        # service is even asked its price.
        why = self.gens.get("why_not_service" if service else "why_not")
        if why:
            self.info.setText(why)
            self.make.setEnabled(False)
            return
        if wf and service:
            return self.explain_service(wf)
        self.sound_box.hide()
        self.length.setRange(1, 20)
        if not self.fits["ok"] or not wf:
            self.info.setText(TX.tr("This machine doesn't make shots itself: {why}.", why=self.fits["why"] or TX.tr("nothing it runs fits")))
            self.make.setEnabled(False)
            return
        video = m["kind"] == "video"
        self.length.setEnabled(video)
        needs_frame, takes_frame = m.get("needs_frame"), m.get("takes_frame")
        self.from_frame.setEnabled(bool(takes_frame and not needs_frame))
        if needs_frame:
            self.from_frame.setChecked(True)
        if not takes_frame:
            self.from_frame.setChecked(False)
        try:
            p = self.plan()
        except Exception as ex:  # noqa: BLE001
            self.info.setText(str(ex))
            self.make.setEnabled(False)
            return
        if p.get("why_not"):
            self.info.setText(p["why_not"])
            self.make.setEnabled(False)
            return
        to, ask = p.get("for"), p.get("asks")
        lines = []
        if to:
            size, rate = to["size"], to["rate"]
            lines.append(for_line(to))
            if ask:
                made = dict(width=ask.get("width"), height=ask.get("height"))
                if video and ask.get("fps") and size:
                    lines.append(TX.tr("Model makes: {width}×{height} at {fps} fps, delivered at {to_width}×{to_height}", fps=ask.get("fps"), to_width=size[0], to_height=size[1], **made))
                elif video and ask.get("fps"):
                    lines.append(TX.tr("Model makes: {width}×{height} at {fps} fps", fps=ask.get("fps"), **made))
                elif size:
                    lines.append(TX.tr("Model makes: {width}×{height}, delivered at {to_width}×{to_height}", to_width=size[0], to_height=size[1], **made))
                else:
                    lines.append(TX.tr("Model makes: {width}×{height}", **made))
        else:
            lines.append(TX.tr("For: no sequence yet (kept as the model makes it)"))
        lines.append(TX.tr("Takes about: {minutes} min on this machine · free", minutes=max(1, round((p.get("about_s") or 60) / 60))))
        lines.append(TX.tr("Called: {name}", name=p.get("name", "")))
        lines.append(TX.tr("Comes in to: the project's library, its Generated bin"))
        lines.append(TX.tr("While it's made, editing waits: playback is held until the shot is in the bin and ComfyUI has stopped, giving the card back."))
        self.info.setText("\n".join(lines))
        self.make.setEnabled(True)

    def explain_service(self, name):
        """A model of a service elsewhere: what it asks, its price, the month's spending."""
        m = self.row(name)
        video = m["kind"] == "video" and bool(m["seconds"])  # an edit is as long as the video given: no length
        self.length.setEnabled(video)
        if video:
            self.length.setRange(1, max(m["seconds"]))
        self.sound_box.setVisible(bool(m.get("sound")))
        sound = self.sound.currentData() if m.get("sound") else None
        # A model "from a frame" starts from the record monitor's frame, always; a model
        # from words alone can't take one.
        starts = bool(m.get("from_frame"))
        self.from_frame.setChecked(starts)
        self.from_frame.setEnabled(False)
        self.video_box.setVisible(bool(m.get("video")) and not self.kept_video)
        try:
            p = self.plan()
            if m.get("video") and not self.video_where_set:
                # Where the engine took the video from, not said: the monitor with marks.
                i = self.video_where.findData(p.get("video_where") or "record")
                self.video_where.blockSignals(True)
                self.video_where.setCurrentIndex(max(0, i))
                self.video_where.blockSignals(False)
                self.video_where_set = True
        except Exception as ex:  # noqa: BLE001
            self.info.setText(str(ex))
            self.make.setEnabled(False)
            return
        missing = p.get("missing") or ""
        vline = ""
        r = p.get("video")
        if r:
            lo, hi = r["limits"]
            cut = r["dur_s"] >= hi - 0.01
            uses = dict(seconds=f"{r['dur_s']:.1f}", name=r["name"], low=f"{lo:g}", high=f"{hi:g}")
            if self.kept_video:
                vline = (TX.tr("Uses: {seconds} s of {name} (as when it was made); it takes {low} to {high} s, so cut to {high} s", **uses) if cut
                         else TX.tr("Uses: {seconds} s of {name} (as when it was made); it takes {low} to {high} s", **uses))
            elif r.get("sequence"):
                vline = (TX.tr("Uses: {seconds} s of {name} (the record monitor's marked piece of the cut); it takes {low} to {high} s, so cut to {high} s", **uses) if cut
                         else TX.tr("Uses: {seconds} s of {name} (the record monitor's marked piece of the cut); it takes {low} to {high} s", **uses))
            else:
                vline = (TX.tr("Uses: {seconds} s of {name} (the source monitor's marked range); it takes {low} to {high} s, so cut to {high} s", **uses) if cut
                         else TX.tr("Uses: {seconds} s of {name} (the source monitor's marked range); it takes {low} to {high} s", **uses))
        to, body = p.get("for"), p.get("asks") or {}
        lines = []
        if to:
            size, rate = to["size"], to["rate"]
            lines.append(for_line(to))
        else:
            lines.append(TX.tr("For: no sequence yet (kept as the service makes it)"))
        asks = [str(body.get(k)) for k in ("aspect_ratio", "resolution") if body.get(k)]
        if video and body.get("duration") is not None:
            seconds = str(body["duration"]).rstrip("s")
            asks.append(TX.tr("{seconds} s (trimmed to your length)", seconds=seconds) if float(seconds) > self.length.value() else TX.tr("{seconds} s", seconds=seconds))
        if m.get("sound"):
            asks.append(dict(map(tuple, self.gens.get("sounds") or [])).get(sound or "no_music", "").lower())
        title = m["vendor_title"]
        if to and to["size"]:
            lines.append(TX.tr("Asks {service} for: {asks}; delivered at {width}×{height}", service=title, asks=", ".join(asks), width=to["size"][0], height=to["size"][1]))
        else:
            lines.append(TX.tr("Asks {service} for: {asks}", service=title, asks=", ".join(asks)))
        key = (name, self.length.value(), sound)
        q = self.quotes.get(key)
        self.make.setEnabled(False)
        if q is None:
            lines.append(TX.tr("Costs: asking the service…"))
            self.make.setText(TX.tr("Make"))
            self.ask_price(name, self.length.value() if video else None, sound)
        elif isinstance(q, str):
            lines.append(TX.tr("Costs: the service didn't say ({why})", why=q))
            self.make.setText(TX.tr("Make"))
        else:
            lim = q["limit"]
            about = "about " if q.get("worded") and q["usd"] is not None else ""
            if q.get("worded"):
                self.info.setToolTip(TX.tr("{service} gives this model's price in words, so the price is worked out from them:\n\n{worded}", service=title, worded=q["worded"]))
            else:
                self.info.setToolTip("")
            if about:
                costs = TX.tr("Costs: about ${usd} (worked out from its rate, before any discount), on your account", usd=f"{q['usd']:.2f}")
            elif q["usd"] is not None:
                costs = TX.tr("Costs: ${usd}, on your account", usd=f"{q['usd']:.2f}")
            else:
                costs = TX.tr("Costs: not said by the service ({worded}), on your account", worded=q.get("worded") or TX.tr("no price given"))
            lines.append(costs + " · " + (TX.tr("this month ${spent} of ${limit}", spent=f"{q['spent']:.2f}", limit=f"{lim:.0f}") if lim is not None
                                          else TX.tr("this month ${spent}, no limit", spent=f"{q['spent']:.2f}")))
            if q["over"]:
                lines.append(TX.tr("Not sent: {why}", why=q["over"]))
            else:
                self.make.setEnabled(not missing)
            self.make.setText((TX.tr("Make for about ${usd}", usd=f"{q['usd']:.2f}") if q.get("worded") else TX.tr("Make for ${usd}", usd=f"{q['usd']:.2f}")) if q["usd"] is not None
                              else TX.tr("Make (price not said)"))
        if vline:
            lines.append(vline)
        task = {"extend": TX.tr("Continues the video past its end"), "edit": TX.tr("Changes the video as your words say, as long as it is"),
                "motion": TX.tr("Gives the frame's subject the video's movement"), "reference": TX.tr("A new shot, guided by the video")}.get(m.get("task"))
        if task:
            lines.append(task)
        if starts and self.kept_start:
            where = self.kept_start[1] or {}
            lines.append(TX.tr("Starts from: the frame it started from before ({name}, {timecode}), kept with its clip", name=where.get("name") or TX.tr("a sequence"), timecode=where.get("timecode") or ""))
        elif starts:
            lines.append(TX.tr("Starts from: the record monitor's frame as it stands"))
            lines.append(TX.tr("Goes off this machine: your words and that frame and the video, to {service} (asked before your footage is sent)", service=title) if vline
                         else TX.tr("Goes off this machine: your words and that frame, to {service} (asked before your footage is sent)", service=title))
        elif vline:
            lines.append(TX.tr("Goes off this machine: your words and the video, to {service} (asked before your footage is sent)", service=title))
        else:
            lines.append(TX.tr("Goes off this machine: your words, to {service}", service=title))
        if missing:
            lines.append(TX.tr("Can't make it yet: {missing}", missing=missing))
        lines.append(TX.tr("Called: {name}", name=p.get("name", "")))
        lines.append(TX.tr("Comes in to: the project's library, its Generated bin"))
        lines.append(TX.tr("Editing goes on while it's made: AI ▸ Show jobs follows it."))
        self.info.setText("\n".join(lines))

    def ask_price(self, name, seconds, sound=None):
        from editbrain.client import Engine
        signals, sock = self.priced, getattr(self.shell.engine, "path", None)

        def work():
            # The price is the engine's to ask (QuoteGenerate), on a connection of its own:
            # the service takes a moment to answer.
            try:
                q = (Engine(sock) if sock else Engine()).quote_generate(name, seconds, sound=sound or "no_music")
            except Exception as e:  # noqa: BLE001
                q = str(e)
            try:
                signals.said.emit(name, (seconds, sound, q))
            except RuntimeError:
                pass  # the box has gone
        threading.Thread(target=work, daemon=True, name="price").start()

    def on_price(self, name, got):
        seconds, sound, q = got
        self.quotes[(name, seconds if seconds is not None else self.length.value(), sound)] = q
        if self.workflow() == name:
            self.explain()

    def settings(self, _plain=False):
        """The make as set. `_plain`: without the price (for what the engine plans)."""
        seed = self.seed.text().strip()
        wf = self.workflow()
        sound = self.sound.currentData() if not self.sound_box.isHidden() else None
        s = {"workflow": wf, "prompt": self.prompt.toPlainText().strip(), "seconds": self.length.value() if self.length.isEnabled() else None,
             "seed": int(seed) if seed.isdigit() else None, "from_frame": self.from_frame.isChecked(), "cut_in": self.cut_in.isChecked(),
             "title": self.title.text().strip(), "sound": sound,
             **({"video_from": self.kept_video} if self.kept_video else {}),
             "video_where": self.video_where.currentData() if not self.video_box.isHidden() and self.video_where_set else None,
             **({"start_frame_file": self.kept_start[0], "started_from": self.kept_start[1]} if self.kept_start and self.row(wf).get("from_frame") else {})}
        if not _plain:
            q = self.quotes.get((wf, self.length.value(), sound))
            s["usd"] = q.get("usd") if isinstance(q, dict) else None
        return s

    def fill(self, s):
        """Filled in from settings `s` (Edit prompt…: a made clip's recipe)."""
        self.kept_start = (s["start_frame_file"], s.get("started_from")) if s.get("start_frame_file") else None
        self.title.setText(s.get("title") or "")
        self.kept_video = s.get("video_from") or None
        self.prompt.setPlainText(s.get("prompt", ""))
        i = self.model.findData(s.get("workflow"))
        if i >= 0:
            self.model.setCurrentIndex(i)
        if s.get("seconds"):
            self.length.setValue(int(round(float(s["seconds"]))))
        if s.get("seed") is not None:
            self.seed.setText(str(s["seed"]))
        i = self.sound.findData(s.get("sound") or "no_music")
        if i >= 0:
            self.sound.setCurrentIndex(i)
        self.explain()


def for_line(to):
    """The line saying which sequence a shot is made for."""
    size, rate = to["size"], to["rate"]
    name, fps = to["name"] or TX.tr("the sequence"), f"{rate[0] / rate[1]:.3f}"
    if size:
        return TX.tr("For: {name} · {width}×{height} · {fps} fps", name=name, width=size[0], height=size[1], fps=fps)
    return TX.tr("For: {name} · its size not set yet · {fps} fps", name=name, fps=fps)


def clock(secs):
    secs = int(secs)
    return f"{secs // 60}:{secs % 60:02d}"


def _redraw_jobs(shell):
    for h in list(getattr(shell, "widgets", {}).values()):
        if h.panel.get("kind") == "generate" and getattr(h, "instance", None) is not None:
            h.instance.jobs.fill()


def run(shell, s):
    """Make settings `s`: the engine is asked (Generate) and answers with the job, whose
    end is said in the status bar (follow). Footage that would go to a service is asked
    about first, as the engine says to. The job's id, or None if nothing was sent."""
    e = shell.engine
    if not s.get("workflow"):
        raise RuntimeError(TX.tr("nothing to make it with on this machine"))
    service = bool(generators(e)["models"].get(s["workflow"], {}).get("service"))
    if service and "usd" not in s:
        raise RuntimeError(TX.tr("a service's shot is made from the Make box, its price said first"))
    LAST.clear()
    LAST.update(s)
    ask = dict(to_generate(s), by="the Generate panel")  # not text
    r = e.generate(**ask)
    if r.get("ask") == "offsite":
        # Footage going off site is theirs to allow (some productions forbid it): a
        # warning that blocks.
        choice = shell.ask(r["text"], r["choices"])
        if choice not in ("send", "always"):
            shell.say(TX.tr("Nothing sent: your footage stays on this machine"))
            return None
        if choice == "always":
            shell.say(TX.tr("Frames go to services without asking now: Settings ▸ Generative AI asks again"))
        r = e.generate(**ask, offsite=choice)
    following(shell).add(r["job"])
    _redraw_jobs(shell)
    return r["job"]


def following(shell):
    """The makes this shell says the end of."""
    if getattr(shell, "gen_following", None) is None:
        shell.gen_following = set()
    return shell.gen_following


def follow(shell, status):
    """The engine's status: a make this shell follows that is no longer being made has
    ended, and how is said."""
    mine = following(shell)
    going = {g.job for g in status.generating}
    ended = mine - going
    if getattr(shell, "gen_going", None) != going:
        shell.gen_going = going
        if not ended:
            _redraw_jobs(shell)
    if not ended:
        return
    mine -= ended
    for job in sorted(ended):
        try:
            j = shell.engine.generate_jobs(job)[0]
        except Exception:  # noqa: BLE001
            continue
        if j["state"] == "making":
            mine.add(job)  # asked before the engine had it in its status
            continue
        if j["state"] == "made":
            took = f"{j['seconds']:.0f}"
            said = (TX.tr("Made in {seconds} s for ${usd}: it's in the Generated bin", seconds=took, usd=f"{j['usd']:.2f}") if j.get("usd") is not None
                    else TX.tr("Made in {seconds} s: it's in the Generated bin", seconds=took))
            shell.say(said + (f"; {j['cut']}" if j.get("cut") else ""))
        elif j["error"].startswith("made, but"):
            shell.say("M" + j["error"][1:])
        else:
            shell.say(TX.tr("Not made: {error}", error=j['error']))
    _redraw_jobs(shell)


PANEL_WIDTH = 440  # docked down the right, as the Assistant is


def panel(shell, focus=True):
    """The Generate panel (kinds/generate.py), brought forward: a tab beside the Assistant
    if it is open, else docked down the window's right. Its instance."""
    from editbrain_shell import layout as L
    pid = next((i for i, h in shell.widgets.items() if h.panel["kind"] == "generate"), None)
    if pid is None:
        beside = next((i for i, h in shell.widgets.items() if h.panel["kind"] == "assistant"), None)
        if beside is not None:
            shell.open_panel({"id": "generate", "kind": "generate", "title": TX.tr_later("Generate")}, next_to=beside)
        else:
            layout = shell.snapshot()
            win = layout["windows"][0]
            page = win["pages"][win["page"]]
            width = max(1, sum(page["root"].get("sizes") or [1600]))
            page["root"] = L.split("h", [page["root"], L.tabs(L.panel("generate", "generate", TX.tr_later("Generate")))], [max(400, width - PANEL_WIDTH), PANEL_WIDTH])
            shell.apply(layout)
        pid = "generate"
    shell.show_panel(pid)
    h = shell.widgets.get(pid)
    inst = getattr(h, "instance", None)
    if inst is not None and focus:
        inst.form.prompt.setFocus()
    return inst


def open_box(ctx, kind, from_frame=False):
    """The Generate panel forward, set for a shot or a still (from the frame as it stands)."""
    inst = panel(ctx.shell)
    if inst is None:
        raise RuntimeError(TX.tr("the Generate panel didn't open"))
    inst.form.refresh_options()
    inst.form.kept_start = None  # a fresh shot starts from the frame as it stands
    inst.form.kept_video = None
    inst.form.video_where_set = False
    inst.form.set_kind(kind)
    if from_frame:
        inst.form.from_frame.setChecked(True)
        f = inst.form
        # A model that starts from a frame, if the one chosen doesn't: this machine's
        # that takes one, else a service's "from a frame".
        def takes(n):
            m = f.row(n)
            return bool(m.get("from_frame") if m.get("service") else m.get("takes_frame"))
        if not takes(f.workflow()):
            for i in range(f.model.count()):
                if f.model.itemData(i) and takes(f.model.itemData(i)):
                    f.model.setCurrentIndex(i)
                    break
    return "open"


@action("gen.shot", "Make a shot…")
def make_shot(ctx):
    """Make a shot of video from words (the AI menu): the Generate panel, with
    this machine's models and those of any service elsewhere with a key kept. Made here,
    editing waits; by a service, it goes on and the price is said first."""
    return open_box(ctx, "video")


@action("gen.still", "Make a still…")
def make_still(ctx):
    """Make a still picture from words, on this machine."""
    return open_box(ctx, "image")


@action("gen.shot_from_frame", "Make a shot from this frame…")
def make_from_frame(ctx):
    """Make a shot starting from the record monitor's frame as it stands."""
    return open_box(ctx, "video", from_frame=True)


@action("gen.again", "Make it again (another seed)")
def make_again(ctx):
    """The last shot made again, with another seed."""
    if not LAST:
        raise RuntimeError(TX.tr("nothing made yet to make again"))
    return again(ctx.shell, {**LAST, "seed": None})


@action("gen.stop", "Stop making")
def stop_making(ctx):
    """Stop the shot being made on this machine: ComfyUI stops and editing goes on."""
    if not getattr(ctx.shell, "generating", None):
        raise RuntimeError(TX.tr("nothing is being made"))
    G.stop(ctx.shell)
    return "stopping"


def recipe_of(engine, clip):
    """A made clip's settings, from what made it (the engine's GetGenerated), for the Make box."""
    return settings_of(engine.generated(int(clip)))


def _made_ids(engine, ids):
    out = []
    for o in engine.objects(ids=tuple(int(i) for i in ids or ())):
        if (o.get("props") or {}).get("gen.workflow"):
            out.append(o["id"])
    return out


@action("gen.again_clip", "Make the chosen made clip again (another seed)")
def again_clip(ctx, ids=()):
    """The chosen clip made again from its recipe, with another seed."""
    made = _made_ids(ctx.engine, ids or _chosen(ctx))
    if not made:
        raise RuntimeError(TX.tr("choose a clip made here (it keeps what made it)"))
    return again(ctx.shell, {**recipe_of(ctx.engine, made[0]), "seed": None})


def again(shell, s):
    """Settings `s` made again: here at once; by a service in the Generate panel, filled in,
    its price said there and Make pressed by the user (a paid make is never sent unseen)."""
    if generators(shell.engine)["models"].get(s.get("workflow"), {}).get("service"):
        s = {k: v for k, v in s.items() if k != "usd"}
        inst = panel(shell)
        inst.form.refresh_options()
        inst.form.fill(s)
        shell.say(TX.tr("In the Generate panel: check its price and press Make"))
        return "open"
    if getattr(shell, "generating", None):
        raise RuntimeError(TX.tr("a shot is being made on this machine already"))
    run(shell, s)
    return "making"


@action("gen.edit_prompt", "Edit the chosen made clip's prompt…")
def edit_prompt(ctx, ids=()):
    """The Make box, filled in from the chosen clip's recipe, to change and make again."""
    made = _made_ids(ctx.engine, ids or _chosen(ctx))
    if not made:
        raise RuntimeError(TX.tr("choose a clip made here (it keeps what made it)"))
    got = ctx.engine.generated(made[0])
    inst = panel(ctx.shell)
    inst.form.refresh_options()
    inst.form.set_kind(KINDS.get(got.get("kind"), got.get("kind") or "video"))
    inst.form.fill(settings_of(got))
    return "open"


@action("gen.show_recipe", "Show what made the chosen clip")
def show_recipe(ctx, ids=()):
    """What made the chosen clip: its prompt, seed, model, where and when, and the format
    made and delivered (its gen.* properties, kept on the clip)."""
    made = _made_ids(ctx.engine, ids or _chosen(ctx))
    if not made:
        raise RuntimeError(TX.tr("choose a clip made here (it keeps what made it)"))
    o = (ctx.engine.objects(ids=(made[0],)) or [{}])[0]
    p = o.get("props") or {}
    lines = [TX.tr("Name: {name}", name=p.get("editbrain.name", "")),
             TX.tr("Made with: {model} ({where})", model=(ctx.engine.generated(made[0]) or {}).get("made_with") or p.get("gen.workflow"), where=p.get("gen.where", "")),
             TX.tr("Prompt: {prompt}", prompt=p.get("gen.prompt", "")), TX.tr("Seed: {seed}", seed=p.get("gen.seed")), TX.tr("Made: {when}", when=p.get("gen.made", "")),
             TX.tr("Format: {format}", format=p.get("gen.format", ""))]
    asked = p.get("gen.asked") or {}
    if asked:
        lines.append(TX.tr("Asked for: {asked}", asked=", ".join(f"{k} {v}" for k, v in asked.items() if k not in ("image",))))
    started = p.get("gen.started_from") or {}
    if started:
        lines.append(TX.tr("Started from: {name}, {timecode} (the frame is kept with the clip)", name=started.get("name") or TX.tr("a sequence"),
                           timecode=started.get("timecode") or TX.tr("frame {frame}", frame=started.get("frame"))))
    vf = p.get("gen.video_from") or {}
    if vf:
        lines.append(TX.tr("From the video: {name}, {start} s to {end} s", name=vf.get("name"), start=vf.get("in_s"), end=vf.get("out_s")))
    if p.get("gen.cost_usd") is not None:
        lines.append(TX.tr("Cost: ${usd}", usd=f"{float(p['gen.cost_usd']):.2f}"))
    QtWidgets.QMessageBox.information(ctx.shell.windows[0], TX.tr("What made it"), "\n".join(lines))
    return lines


def _chosen(ctx):
    """The clips and sequences chosen in the bins (shell.selection)."""
    from editbrain_shell import actions as A
    sel = A.ACTIONS["shell.selection"].fn(ctx) or {}
    ids = []
    for b in sel.get("bins", []):
        ids += b.get("chosen", []) if isinstance(b, dict) else []
    return ids


class JobsBox(QtWidgets.QWidget):
    """This session's makes, made or failed with why, Try again: under the form in the
    Generate panel (AI ▸ Show jobs brings it forward)."""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 12)
        head = QtWidgets.QLabel(TX.tr("This session"))
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([TX.tr("Name"), TX.tr("Made with"), TX.tr("Cost"), TX.tr("State"), ""])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)  # the name takes the room
        for c in (1, 2, 3, 4):
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        lay.addWidget(self.table)
        self.shown_making = False  # the list as drawn shows one still making
        self.stopped = set()  # the makes Stop was pressed for
        self.timer = QtCore.QTimer(self, interval=2000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.fill()

    def tick(self):
        """Redrawn while anything is making (how long so far); a make that starts or ends
        redraws it at once (follow)."""
        if self.shown_making or getattr(self.shell, "gen_going", None):
            self.fill()

    def fill(self):
        try:
            jobs = self.shell.engine.generate_jobs()
        except Exception:  # noqa: BLE001  (no engine for a moment: as it was)
            return
        self.table.setRowCount(len(jobs))
        for i, j in enumerate(jobs):
            so_far = time.time() - j["started"]
            about = j.get("about_s")
            step = {"queued": TX.tr("queued at the service"), "running": TX.tr("being made")}.get(j.get("stage"), j.get("stage") or "")
            making = (TX.tr("Making · {so_far} of about {whole}", so_far=clock(so_far), whole=clock(about)) if about else TX.tr("Making · {so_far}", so_far=clock(so_far))) + (f" · {step}" if step else "")
            state = {"making": making, "made": TX.tr("Ready ({seconds} s)", seconds=f"{j['seconds']:.0f}") if j.get("seconds") else TX.tr("Ready"),
                     "failed": TX.tr("Failed: {problem}", problem=j["error"])}.get(j["state"], j["state"])
            made_with = j["title"] if j["service"] else j["title"].split(":")[0] + " · " + TX.tr("this machine")
            cost = (f"${j['usd']:.2f}" if j.get("usd") is not None else TX.tr("not said")) if j["service"] else TX.tr("free")
            for col, text in enumerate((j["name"], made_with, cost, state)):
                self.table.setItem(i, col, QtWidgets.QTableWidgetItem(text))
            self.table.removeCellWidget(i, 4)
            if j["state"] == "failed":
                b = QtWidgets.QPushButton(TX.tr("Try again…") if j["service"] else TX.tr("Try again"))
                b.clicked.connect(lambda _=False, j=j: self.again(j))
                self.table.setCellWidget(i, 4, b)
            elif j["state"] == "making" and j["service"] and j["job"] not in self.stopped:
                b = QtWidgets.QPushButton(TX.tr("Stop"))
                b.setToolTip(TX.tr("Cancels it if the service hasn't started it (then it isn't charged)"))
                b.clicked.connect(lambda _=False, j=j: self.stop(j))
                self.table.setCellWidget(i, 4, b)
        self.shown_making = any(j["state"] == "making" for j in jobs)
        if not jobs:
            self.table.setRowCount(1)
            self.table.setItem(0, 0, QtWidgets.QTableWidgetItem(TX.tr("Nothing made yet this session")))

    def stop(self, j):
        self.stopped.add(j["job"])
        self.shell.engine.cancel_generate(j["job"])
        self.fill()

    def again(self, j):
        """A failed one again: here at once; a paid one through the Make box, its price said first."""
        again(self.shell, settings_of(j["request"]))
        self.fill()


@action("gen.status", "What the shots being made are doing")
def gen_status(ctx):
    """This session's makes as they stand, for a script or an AI to follow (nothing shown):
    each one's name, model, state (making, made, failed), step (queued at the service,
    being made, uploading...), seconds so far, about how long it usually takes, cost, why
    one failed. A service says only queued, being made or done, never a percentage, so
    "about" is this machine's own median of that model's last makes."""
    out = []
    for j in ctx.engine.generate_jobs():
        so_far = (j.get("seconds") if j["state"] != "making" else time.time() - j["started"]) or 0
        out.append({"label": j["name"], "workflow": j["model"], "state": j["state"], "step": j.get("stage", ""), "seconds_so_far": round(so_far),
                    "about_seconds": j.get("about_s"), "usd": j.get("usd"), "why": j.get("error", "")})
    return out


@action("gen.jobs", "Show jobs")
def show_jobs(ctx):
    """This session's makes, here and by services elsewhere: made, or failed with why (the
    service's own words), what each cost, with Try again; a service's still making, Stop."""
    inst = panel(ctx.shell, focus=False)
    if inst is not None:
        inst.jobs.fill()
    return [{k: v for k, v in j.items() if k != "request"} for j in ctx.engine.generate_jobs()]


def _register_menu():
    from editbrain import registry

    def made(thing):
        """Shown on a clip made here (one keeping what made it), asking the engine."""
        ids = (thing or {}).get("ids") or []
        sh = SHELL.get("shell")
        if not ids or sh is None:
            return False
        try:
            return bool(_made_ids(sh.engine, ids))
        except Exception:  # noqa: BLE001
            return False
    for name, title in (("gen.again_clip", TX.tr_later("Make again (another seed)")), ("gen.edit_prompt", TX.tr_later("Edit prompt…")), ("gen.show_recipe", TX.tr_later("Show what made it"))):
        registry.menu_entry("bin.row", name, title, when=made)


_register_menu()
