"""AI ▸ Set up ComfyUI…: look first, then agree the download.

It looks at the card, the driver, the disk and any install already there (editbrain_gen/
setup.py's look), and says what this machine may make (spec.py: nothing on a card under
the floor, 16 GB unless Settings lowers it to 12). The models it may run are listed with
what each would download, the video ones ticked; updating PyTorch in an install already
there is its own tick, off unless chosen (it changes that install). Nothing is downloaded
until Install, whose button says the size; the box can close while it goes on, and opened
again shows how far. What stands in the way (no card, too small a card, an old driver,
too little disk) is said instead, and Install grayed. The test shot at the end uses the
card, so editing waits for it as for any make here.

It runs setup.run (the same steps the AI's setup_comfyui runs) in a thread of its own."""

import os
import threading

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT

from editbrain_shell.actions import action

STATE = {"state": None, "steps": [], "said": ""}  # the setup under way, or the last one


class Steps(QtCore.QObject):
    step = QtCore.Signal(str, object)
    ended = QtCore.Signal(str)


class SetupWindow(QtWidgets.QDialog):
    def __init__(self, shell, plan=None, fits=None):
        super().__init__(shell.windows[0])
        self.shell = shell
        self.setWindowTitle(TX.tr("Set up ComfyUI"))
        self.setMinimumWidth(680)
        self.setModal(False)
        from editbrain_gen import setup as GS
        from editbrain_gen import spec as SP
        floor = shell.engine.preferences(SP.FLOOR_PREF).get(SP.FLOOR_PREF)  # Settings ▸ Generative AI's floor
        self.plan = plan or GS.look(floor=floor)
        self.fits = fits or SP.allowed(floor)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(12)
        head = QtWidgets.QLabel(TX.tr("1 · What it found"))
        CT.strong(head)
        lay.addWidget(head)
        grid = QtWidgets.QGridLayout()
        card = self.plan.get("card")
        mem = self.fits.get("memory")
        rows = [
            (TX.tr("Card"), f"{card['name']}, {card['gb']} GB" if card else TX.tr("no NVIDIA card found")),
            (TX.tr("Memory"), f"{mem} GB" if mem else TX.tr("unknown")),
            (TX.tr("Driver"), str(self.plan.get("driver") or TX.tr("not found"))),
            (TX.tr("Install"), (TX.tr("{folder}, found and kept", folder=self.plan['install']) + (f" · PyTorch {self.plan['torch']}" if self.plan.get("torch") else ""))
             if self.plan.get("install") else TX.tr("none yet: a fresh one in {folder} ({SOFTWARE_GB} GB)", folder=self.plan['folder'], SOFTWARE_GB=GS.SOFTWARE_GB)),
            (TX.tr("Free disk"), f"{self.plan.get('free_gb', 0)} GB"),
            (TX.tr("Makes here"), ", ".join(self.titles(self.fits["workflows"])) if self.fits["ok"] else TX.tr("nothing: {why}", why=self.fits["why"])),
        ]
        for i, (k, v) in enumerate(rows):
            kl = QtWidgets.QLabel(k)
            CT.dim(kl)
            vl = QtWidgets.QLabel(v)
            vl.setWordWrap(True)
            grid.addWidget(kl, i, 0)
            grid.addWidget(vl, i, 1)
        lay.addLayout(grid)
        self.blockers = QtWidgets.QLabel("\n".join(f"• {b}" for b in self.plan.get("blockers", [])))
        self.blockers.setWordWrap(True)
        CT.tone(self.blockers, shell.theme, "record_monitor")
        self.blockers.setVisible(bool(self.plan.get("blockers")))
        lay.addWidget(self.blockers)

        from editbrain_gen import workflows as W
        self.boxes = {}
        best = list(W.CARDS[0][2])
        models = os.path.join(self.plan["folder"], "models")
        for wf in best:
            w = W.WORKFLOWS[wf]
            size = sum(m[3] for m in W.missing(models, wf)) / 1e9
            ok = wf in self.fits["workflows"]
            b = QtWidgets.QCheckBox(f"{w['title']}  ·  " + (TX.tr("{size} GB to download", size=f"{size:.1f}") if size else TX.tr("its models are there")))
            b.setEnabled(ok)
            b.setChecked(ok and w["kind"] == "video")
            if not ok:
                b.setToolTip(self.fits["why"] or TX.tr("this machine doesn't run it"))
            b.toggled.connect(self.explain)
            self.boxes[wf] = b
            lay.addWidget(b)
        self.torch = QtWidgets.QCheckBox(TX.tr("Update PyTorch in the install found (some models need a newer one; it changes your install)"))
        self.torch.setVisible(bool(self.plan.get("install")))
        self.torch.setChecked(False)
        self.torch.toggled.connect(self.explain)
        lay.addWidget(self.torch)

        self.progress_head = QtWidgets.QLabel(TX.tr("2 · Installing (the box can close; it goes on)"))
        CT.strong(self.progress_head)
        self.progress_head.hide()
        lay.addWidget(self.progress_head)
        self.step_text = QtWidgets.QLabel()
        self.step_text.setWordWrap(True)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 1000)
        for w in (self.step_text, self.bar):
            w.hide()
            lay.addWidget(w)

        foot = QtWidgets.QHBoxLayout()
        self.total = QtWidgets.QLabel()
        CT.strong(self.total)
        foot.addWidget(self.total, 1)
        close = QtWidgets.QPushButton(TX.tr("Close"))
        close.clicked.connect(self.close)
        foot.addWidget(close)
        self.install = QtWidgets.QPushButton()
        self.install.setDefault(True)
        self.install.clicked.connect(self.start)
        foot.addWidget(self.install)
        lay.addLayout(foot)
        self.signals = Steps()
        self.signals.step.connect(self.on_step)
        self.signals.ended.connect(self.on_ended)
        self.explain()
        if STATE["state"] == "running":
            self.show_progress()

    @staticmethod
    def titles(names):
        from editbrain_gen import workflows as W
        return [TX.tr(W.WORKFLOWS[n]["title"]).split(":")[0] for n in names]

    def chosen(self):
        return [wf for wf, b in self.boxes.items() if b.isChecked() and b.isEnabled()]

    def explain(self, *_):
        from editbrain_gen import setup as GS
        chosen = self.chosen()
        gb = GS.plan_size(self.plan["folder"], chosen, self.plan.get("install"), self.torch.isChecked())
        free = self.plan.get("free_gb", 0)
        self.total.setText(TX.tr("Downloads {size} GB", size=f"{gb:.1f}") + (" · " + TX.tr("{size} GB free", size=free) if free else ""))
        self.install.setText(TX.tr("Install {size} GB", size=f"{gb:.1f}") if gb else TX.tr("Install"))
        can = not self.plan.get("blockers") and bool(chosen) and STATE["state"] != "running" and (not free or gb + 5 <= free)
        self.install.setEnabled(can)
        self.gb = gb

    def show_progress(self):
        for w in (self.progress_head, self.step_text, self.bar):
            w.show()
        self.install.setEnabled(False)
        if STATE["steps"]:
            name, frac = STATE["steps"][-1]
            self.on_step(name, frac)

    def start(self):
        from editbrain_gen import setup as GS
        chosen = self.chosen()
        if not chosen:
            return
        STATE.update(state="running", steps=[], said="")
        self.show_progress()
        engine_socket = getattr(self.shell.engine, "path", None)  # the shell's engine, whichever socket
        signals = self.signals

        def work():
            from editbrain.client import Engine
            try:
                GS.run(self.plan, chosen, torch_update=self.torch.isChecked(),
                       on_step=lambda name, frac: (STATE["steps"].append((name, frac)), signals.step.emit(name, frac)), engine=Engine(engine_socket))
                STATE.update(state="done", said=TX.tr("ComfyUI is set up: AI ▸ Generate a shot… makes shots on this machine"))
            except Exception as e:  # noqa: BLE001
                STATE.update(state="failed", said=TX.tr("Set up ComfyUI stopped: {problem} (it picks up where it stopped next time)", problem=e))
            signals.ended.emit(STATE["said"])
        threading.Thread(target=work, daemon=True, name="setup comfyui").start()

    def on_step(self, name, frac):
        self.step_text.setText(name)
        if frac is None:
            self.bar.setRange(0, 0)  # busy, length unknown
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * max(0.0, min(1.0, float(frac)))))

    def on_ended(self, said):
        self.step_text.setText(said)
        self.bar.setRange(0, 1000)
        self.bar.setValue(1000 if STATE["state"] == "done" else self.bar.value())
        self.shell.say(said)
        self.explain()


@action("gen.setup", "Set up ComfyUI…")
def setup_comfyui(ctx):
    """Set up ComfyUI on this machine, to make shots here: it looks at the card,
    the driver, the disk and any install first, says what it would download, and downloads
    only after Install. On a card under the floor (16 GB, or 12 if Settings says) it says so."""
    sh = ctx.shell
    w = getattr(sh, "setup_window", None)
    if w is None or not w.isVisible():
        w = sh.setup_window = SetupWindow(sh)
    w.show()
    w.raise_()
    from editbrain_shell import hyprland
    hyprland.bring(w)
    return "open"


@action("gen.settings", "Generative AI settings…")
def generative_settings(ctx):
    """Settings ▸ Generative AI: what this machine may make, its ComfyUI, the card floor."""
    ctx.shell.show_settings(area="Generative AI")  # not text
    return "open"


def describe_key(key, problem):
    """What was pasted, without showing it: its length and shape, or what is wrong."""
    key = key.strip()
    if not key:
        return "", None
    why = problem(key)
    shape = TX.trn("{n} character", "{n} characters", len(key))
    if ":" in key:
        a, _, b = key.partition(":")
        shape += " · " + TX.tr("two parts ({first} and {second})", first=len(a), second=len(b))
    shape += " · " + TX.tr("starts {start}… ends …{end}", start=key[:4], end=key[-3:]) if len(key) >= 12 else ""
    return (f"{shape} · {why}" if why else shape + " · " + TX.tr("looks right")), not why


def key_field(theme, hint, problem):
    """A hidden key field with Show and Paste, saying as it is typed or pasted what it
    holds (its length and shape, and whether that looks right), never the key unless Show."""
    t = theme
    field = QtWidgets.QLineEdit(placeholderText=hint)
    field.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
    row = QtWidgets.QHBoxLayout()
    row.addWidget(field, 1)
    show = QtWidgets.QPushButton(TX.tr("Show"))
    show.setCheckable(True)
    show.toggled.connect(lambda on: (field.setEchoMode(QtWidgets.QLineEdit.EchoMode.Normal if on else QtWidgets.QLineEdit.EchoMode.Password),
                                     show.setText(TX.tr("Hide") if on else TX.tr("Show"))))
    row.addWidget(show)
    paste = QtWidgets.QPushButton(TX.tr("Paste"))
    paste.setToolTip(TX.tr("Puts in what is on the clipboard"))
    paste.clicked.connect(lambda: field.setText(QtWidgets.QApplication.clipboard().text().strip()))
    row.addWidget(paste)
    said = QtWidgets.QLabel()
    said.setWordWrap(True)

    def follow(text):
        line, ok = describe_key(text, problem)
        said.setText(line or TX.tr("Nothing pasted yet"))
        colour = t.color("text_dim") if ok is None else (t.color("text_bright") if ok else t.color("record_monitor"))
        said.setStyleSheet(f"color: {colour.name()};")
    field.textChanged.connect(follow)
    follow("")
    field.row, field.show_button = row, show
    return field, said


class KeyRow(QtWidgets.QWidget):
    """A service's key, in its row of Settings ▸ Generative AI: whether one is kept and
    taken, the field to paste it into (hidden, with Show, Paste and a line saying what
    was pasted), Keep it, Test and Forget, and the secret-tool command for keeping it
    from a terminal instead (editbrain never seeing it typed). Only in the system keyring."""

    def __init__(self, shell, vendor):
        super().__init__()
        from editbrain_gen import services as SV
        self.shell, self.v = shell, SV.VENDORS[vendor]
        v, t = self.v, shell.theme
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.field, self.said = key_field(t, TX.tr(v.key_hint), v.key_problem)
        self.field.returnPressed.connect(self.keep)
        lay.addLayout(self.field.row)
        lay.addWidget(self.said)
        row = QtWidgets.QHBoxLayout()
        keep = QtWidgets.QPushButton(TX.tr("Keep it"))
        keep.clicked.connect(self.keep)
        row.addWidget(keep)
        self.test_b = QtWidgets.QPushButton(TX.tr("Test"))
        self.test_b.setToolTip(TX.tr("Asks {title} whether it takes the key kept (its price list: free)", title=v.title))
        self.test_b.clicked.connect(self.test)
        row.addWidget(self.test_b)
        self.forget_b = QtWidgets.QPushButton(TX.tr("Forget"))
        self.forget_b.clicked.connect(self.forget)
        row.addWidget(self.forget_b)
        row.addStretch(1)
        lay.addLayout(row)
        how = QtWidgets.QLabel(TX.tr("Get a key at {key_help}. Or keep it from a terminal: run this and paste the key when it asks (not saved in your shell's history), then Test.", key_help=TX.tr(v.key_help)))
        how.setWordWrap(True)
        CT.dim(how)
        lay.addWidget(how)
        line = QtWidgets.QHBoxLayout()
        self.command = QtWidgets.QLineEdit(v.store_command())
        self.command.setReadOnly(True)
        self.command.setCursorPosition(0)
        self.command.setMinimumWidth(80)
        line.addWidget(self.command, 1)
        copy = QtWidgets.QPushButton(TX.tr("Copy"))
        copy.clicked.connect(lambda: (QtWidgets.QApplication.clipboard().setText(v.store_command()), shell.say(TX.tr("The command is copied: run it in a terminal"))))
        line.addWidget(copy)
        lay.addLayout(line)
        self.verdict = None  # what Test said last
        self.show_state()

    def show_state(self):
        key = self.v.key()
        why = self.v.key_problem(key) if key else ""
        if not key:
            text = TX.tr("No {title} key kept yet.", title=self.v.title)
        elif why:
            text = TX.tr("The {title} key kept won't work: {why}. Paste it again and Keep it.", title=self.v.title, why=why)
        elif self.verdict is not None:
            text = (TX.tr("✓ {title} takes the key: its models are in AI ▸ Generate a shot…", title=self.v.title) if not self.verdict else TX.tr("Not taken: {why}", why=self.verdict))
        else:
            text = TX.tr("A {title} key is kept ({count} characters). Test asks {title} whether it takes it.", title=self.v.title, count=len(key))
        self.head.setText(text)
        self.forget_b.setEnabled(bool(key))
        self.test_b.setEnabled(bool(key) and not why)

    def test(self):
        key = self.v.key()
        if not key:
            return self.show_state()
        self.head.setText(TX.tr("Asking {title}…", title=self.v.title))
        QtWidgets.QApplication.processEvents()
        self.verdict = self.v.test(key)
        self.show_state()

    def keep(self):
        key = self.field.text().strip()
        if not key:
            return
        why = self.v.key_problem(key)
        if why:
            self.head.setText(TX.tr("Not kept: {why}.", why=why))
            return
        try:
            self.v.set_key(key)
        except Exception as e:  # noqa: BLE001  (no keyring on this machine)
            self.head.setText(TX.tr("It couldn't be kept: {problem}", problem=e))
            return
        self.field.clear()
        self.field.show_button.setChecked(False)
        self.shell.say(TX.tr("The {title} key is kept", title=self.v.title))
        self.test()

    def forget(self):
        try:
            self.v.set_key("")
        except Exception as e:  # noqa: BLE001
            self.head.setText(TX.tr("It couldn't be taken out: {problem}", problem=e))
            return
        self.verdict = None
        self.show_state()
        self.shell.say(TX.tr("The {title} key is forgotten", title=self.v.title))


def key_box(shell, vendor):
    """Settings ▸ Generative AI, at the vendor's key, its field ready to paste into."""
    shell.show_settings(area="Generative AI")  # not text
    w = getattr(shell, "settings_window", None)
    row = next((r for r in getattr(w, "rows", []) if getattr(r.s, "vendor", "") == vendor), None)
    if row is not None:
        w.scroll.ensureWidgetVisible(row)
        row.w.field.setFocus()
    return "open"


@action("gen.key_higgsfield", "Set the Higgsfield API key…")
def key_higgsfield(ctx):
    """Settings ▸ Generative AI at the Higgsfield key (a key id and secret, kept as
    KEY_ID:KEY_SECRET in the system keyring)."""
    return key_box(ctx.shell, "higgsfield")


@action("gen.key_fal", "Set the fal.ai API key…")
def key_fal(ctx):
    """Settings ▸ Generative AI at the fal.ai key (kept in the system keyring)."""
    return key_box(ctx.shell, "fal")


@action("gen.key_elevenlabs", "Set the ElevenLabs API key…")
def key_elevenlabs(ctx):
    """Settings ▸ Generative AI at the ElevenLabs key (Dialogue's voices made there; kept
    in the system keyring)."""
    return key_box(ctx.shell, "elevenlabs")
