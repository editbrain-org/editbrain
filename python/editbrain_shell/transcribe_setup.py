"""Setting the transcriber up on this machine, from editbrain or by the user's own command.

With transcription wanted and no transcriber, editbrain
installs it, or gives the command to run and says what to do, rather than ingesting
without transcripts and only logging it. It goes in FOLDER (its own Python environment
with whisper and torch, scripts/requirements-transcribe.txt: about 6 GB, then whisper's
model on first use), which editbrain finds by itself afterwards (words.transcription_tools
sets the preference once it is there). The Python is found as Set up ComfyUI finds one
(editbrain_gen/setup.py: 3.10 to 3.13, else one uv installs)."""

import os
import shlex
import shutil
import threading

from PySide6 import QtCore, QtWidgets

from editbrain import runtime
from editbrain import text as TX

FOLDER = os.path.join(runtime.data_home(), "editbrain", "transcription")
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REQUIREMENTS = os.path.join(HERE, "scripts", "requirements-transcribe.txt")
NEEDS_GB = 10  # the environment and whisper's model, with room to spare
STATE = {"state": None, "step": ""}


def ready(folder=FOLDER):
    return os.path.exists(runtime.venv_python(os.path.join(folder, "venv"))) and os.path.exists(os.path.join(folder, "venv", ".editbrain-installed"))


def blockers(folder=FOLDER):
    """What stands in the way of installing here, said plainly."""
    from editbrain_gen import setup as GS
    out = []
    if not GS.python_or_uv():
        out.append(TX.tr("there is no Python 3.10 to 3.13 with venv (on Mint: sudo apt install python3-venv; elsewhere install uv, which brings one)"))
    base = folder
    while not os.path.exists(base):
        base = os.path.dirname(base)
    free = shutil.disk_usage(base).free / 1e9
    if free < NEEDS_GB:
        out.append(TX.tr("{free} GB free where it goes ({base}); it needs about {needs}", free=f"{free:.0f}", base=base, needs=NEEDS_GB))
    return out


def command(folder=FOLDER):
    """The command that installs it by hand: what Set it up runs, as one line to paste."""
    from editbrain_gen import setup as GS
    py = GS.python()
    q = shlex.quote
    venv, pip = os.path.join(folder, "venv"), runtime.venv_program(os.path.join(folder, "venv"), "pip")
    if os.name == "nt":
        # PowerShell's: Windows' terminal has no mkdir -p, touch or $(...).
        def pq(s):
            return "'" + str(s).replace("'", "''") + "'"
        make = f"& {pq(py)} -m venv {pq(venv)}" if py else f"uv python install 3.12; & (uv python find 3.12) -m venv {pq(venv)}"  # not text
        extra = runtime.cuda_torch(REQUIREMENTS)  # CUDA's torch first, as Linux's PyPI gives
        torch = f"; & {pq(pip)} install " + " ".join(pq(a) for a in extra) if extra else ""
        return (f"New-Item -ItemType Directory -Force {pq(folder)} | Out-Null; {make}; & {pq(pip)} install --upgrade pip{torch}; & {pq(pip)} install -r {pq(REQUIREMENTS)};"  # not text
                f" New-Item -ItemType File -Force {pq(os.path.join(venv, '.editbrain-installed'))} | Out-Null; 'editbrain transcription: installed'")  # not text
    make = (f"{q(py)} -m venv {q(venv)}" if py else f"uv python install 3.12 && \"$(uv python find 3.12)\" -m venv {q(venv)}")  # not text
    return (f"mkdir -p {q(folder)} && {make} && {q(pip)} install --upgrade pip && {q(pip)} install -r {q(REQUIREMENTS)}"  # not text
            f" && touch {q(os.path.join(venv, '.editbrain-installed'))} && echo 'editbrain transcription: installed'")  # not text


def install(folder=FOLDER, on_step=None):
    """Install it in `folder`, each step said through on_step(text); steps done are skipped."""
    from editbrain_gen import local as L
    from editbrain_gen import setup as GS
    os.makedirs(folder, exist_ok=True)
    os.makedirs(L.STATE, exist_ok=True)
    log = os.path.join(L.STATE, "transcription-setup.log")
    say = (lambda what, frac=None: on_step(what)) if on_step else None
    py = runtime.venv_python(os.path.join(folder, "venv"))
    if not os.path.exists(py):
        made = GS.python()
        if made is None and shutil.which("uv"):
            GS._run(["uv", "python", "install", "3.12"], folder, log, TX.tr("getting a Python for it"), say)
            made = GS.python()
        if made is None:
            raise RuntimeError(TX.tr("there is no Python 3.10 to 3.13 to make its environment with"))
        GS._run([made, "-m", "venv", "venv"], folder, log, TX.tr("making its Python environment"), say)
    if not ready(folder):
        GS._run([py, "-m", "pip", "install", "--upgrade", "pip"], folder, log, TX.tr("updating pip"), say)
        torch = runtime.cuda_torch(REQUIREMENTS)  # Windows: CUDA's torch first, as Linux's PyPI gives
        if torch:
            GS._run([py, "-m", "pip", "install"] + torch, folder, log, TX.tr("installing PyTorch for CUDA"), say)
        GS._run([py, "-m", "pip", "install", "-r", REQUIREMENTS], folder, log, TX.tr("installing whisper and PyTorch (about 6 GB)"), say)
        open(os.path.join(folder, "venv", ".editbrain-installed"), "w", encoding="utf-8").write("ok\n")
    return folder


class Said(QtCore.QObject):
    said = QtCore.Signal(str)
    done = QtCore.Signal(str)


def start(shell, then=None):
    """Install it in the background, saying each step in the status bar; when it is in, the
    preference set and `then()` called (transcribing what came in meanwhile)."""
    if STATE["state"] == "running":
        shell.say(TX.tr("The transcriber is being set up already: {step}", step=STATE['step']))
        return
    sig = getattr(shell, "transcribe_setup_signals", None)
    if sig is None:
        sig = shell.transcribe_setup_signals = Said()
        sig.said.connect(lambda t: shell.say(TX.tr("Setting up transcription: {t}", t=t)))

        def finished(err):
            if err:
                shell.say(TX.tr("Transcription wasn't set up: {problem}", problem=err))
                return
            from editbrain_shell import words as W
            shell.engine.set_preference(W.TOOLS, FOLDER)
            shell.say(TX.tr("Transcription is set up: files are transcribed as they come in"))
            if callable(getattr(sig, "then", None)):
                sig.then()
        sig.done.connect(finished)
    sig.then = then
    STATE.update(state="running", step="starting")

    def work():
        try:
            install(FOLDER, on_step=lambda t: (STATE.update(step=t), sig.said.emit(t)))
            STATE.update(state="done")
            sig.done.emit("")
        except Exception as e:  # noqa: BLE001
            STATE.update(state="failed")
            sig.done.emit(str(e))
    threading.Thread(target=work, daemon=True, name="transcription setup").start()


def show_command(shell):
    """The command to install it by hand, with what to do: copy, paste in a terminal, wait
    for "installed"; editbrain finds it by itself after."""
    box = QtWidgets.QDialog(shell.windows[0])
    box.setWindowTitle(TX.tr("Set up transcription yourself"))
    box.setMinimumWidth(720)
    lay = QtWidgets.QVBoxLayout(box)
    steps = QtWidgets.QLabel(
        TX.tr("1. Copy the command below.\n"
        "2. Paste it into a terminal and press Enter. It downloads about 6 GB and takes a few minutes.\n"
        "3. When it says \"editbrain transcription: installed\", you're done: editbrain finds it by itself, "
        "and transcribes files as they come in (whisper fetches its model, about 3 GB, the first time)."))
    steps.setWordWrap(True)
    lay.addWidget(steps)
    text = QtWidgets.QPlainTextEdit(command())
    text.setReadOnly(True)
    text.setFixedHeight(110)
    lay.addWidget(text)
    row = QtWidgets.QHBoxLayout()
    row.addStretch(1)
    copy = QtWidgets.QPushButton(TX.tr("Copy the command"))
    copy.clicked.connect(lambda: (QtWidgets.QApplication.clipboard().setText(command()), shell.say(TX.tr("The command is copied: paste it into a terminal"))))
    row.addWidget(copy)
    close = QtWidgets.QPushButton(TX.tr("Close"))
    close.clicked.connect(box.accept)
    row.addWidget(close)
    lay.addLayout(row)
    box.show()
    shell.transcribe_command_box = box
    return box
