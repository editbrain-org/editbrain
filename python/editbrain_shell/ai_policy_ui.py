"""The production's AI policy in the shell (docs/ai-policy.md): AI ▸ AI in this
production… (choose the level, lock it behind a password, unlock it with the password
or the recovery code), its badge at the foot of the window, a new project asked which it
is, and the commands that make things held (refused, and grayed on the menus, saying
why) where the policy doesn't allow them. The engine keeps the policy and refuses for
itself; this only says so before anyone tries.
"""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import ai_policy as AP
from editbrain import text as TX

from . import controls as C
from . import help as H
from .actions import action

# Commands that make something by synthetic generation, by what they need at least: a
# model on this machine ("local") or a service ("service"). Panels hold their own
# buttons (Generate's Make, Dialogue's, the Assistant's Send).
GATED = {"gen.shot": ("local", TX.tr_later("Generating a shot")), "gen.still": ("local", TX.tr_later("Generating a still")), "gen.shot_from_frame": ("local", TX.tr_later("Generating a shot")),
         "gen.again": ("local", TX.tr_later("Generating it again")), "gen.again_clip": ("local", TX.tr_later("Generating it again")), "gen.edit_prompt": ("local", TX.tr_later("Generating it again")),
         "gen.setup": ("local", TX.tr_later("Setting up ComfyUI (it makes a test shot)")), "window.assistant": ("service", TX.tr_later("The Assistant (it talks to Claude, a service)"))}
ABOUT = {"none": TX.tr_later("Nothing is made by a model: no generated shots, stills or voices, no dialogue synthesis, no Assistant."),
         "local": TX.tr_later("Models that run on this machine only: shots made by ComfyUI here, voices and dialogue made here. Nothing is sent to a service: no footage, voice or words leave."),
         "services": TX.tr_later("Everything on this machine, and services with your keys (Higgsfield, fal.ai, ElevenLabs) and the Assistant (Claude).")}
TOOLS = TX.tr_later("Transcribing, finding speakers, lining up words and finding faces are tools, not generation: every level has them.")


def held(shell, name):
    """Why command `name` is refused under the open project's policy, or None."""
    g = GATED.get(name)
    if g is None:
        return None
    return AP.why_not(shell.engine, g[0], TX.tr(g[1])) or None


def follow_menu(menu, q, name, shell):
    """A gated command on `menu`: grayed as the menu opens when the policy doesn't allow
    it, the reason its tooltip."""
    def look():
        try:
            why = held(shell, name)
            q.setEnabled(not why)
            q.setToolTip(why or "")
        except RuntimeError:  # gone
            pass
    menu.aboutToShow.connect(look)


def badge_text(p):
    words = TX.tr("No AI") if p["level"] == "none" else TX.tr("AI: {level}", level=TX.tr(AP.SHORT[p["level"]]).lower())
    return ("🔒 " if p["locked"] else "") + words


class Badge(QtWidgets.QToolButton):
    """At the foot of the window: the open project's AI policy (and its lock); a click
    opens AI ▸ AI in this production."""

    def __init__(self, shell, parent):
        # Made in its status bar: shown with no parent it would be a window of its own.
        super().__init__(parent)
        self.shell = shell
        self.setAutoRaise(True)
        C.dim(self)
        self.clicked.connect(lambda: open_box(shell))
        H.tag(self, "project.ai_policy")

    def refresh(self):
        if not getattr(self.shell, "project_path", None):
            self.hide()
            return
        p = AP.policy(self.shell.engine)
        self.setText(badge_text(p))
        has = TX.tr(AP.SAY[p["level"]])
        self.setToolTip(TX.tr("This production: {level} — locked by {who}, {when}. Click to see or change it.", level=has, who=p["by"], when=p["at"].replace("T", " ")) if p["locked"]
                        else TX.tr("This production: {level}. Click to see or change it.", level=has))
        self.show()


def refresh_badges(shell):
    for w in getattr(shell, "windows", []):
        b = getattr(w, "ai_badge", None)
        if b is not None:
            try:
                b.refresh()
            except RuntimeError:
                pass


class PolicyBox(QtWidgets.QDialog):
    """AI ▸ AI in this production: the level, and its lock."""

    def __init__(self, shell):
        super().__init__(getattr(shell, "window", None))
        self.shell = shell
        ctx = self.ctx = C.ShellCtx(shell)
        t = ctx.theme
        self.setWindowTitle(TX.tr("AI in this production"))
        pad = int(t.size("space_5"))
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(pad, pad, pad, pad)
        v.setSpacing(int(t.size("space_3")))
        self.policy = AP.policy(shell.engine)
        intro = QtWidgets.QLabel(TX.tr("Chosen once for the whole production: everyone who opens this project, on any machine, works within it, and so do scripts and the Assistant."))
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.level = C.Segmented(ctx, [(k, AP.SHORT[k]) for k in AP.LEVELS], self.policy["level"], on_change=self.chosen)
        v.addWidget(self.level)
        self.about = QtWidgets.QLabel()
        self.about.setWordWrap(True)
        v.addWidget(self.about)
        tools = QtWidgets.QLabel(TX.tr(TOOLS))
        tools.setWordWrap(True)
        C.dim(tools)
        v.addWidget(tools)
        head = QtWidgets.QLabel(TX.tr("Lock"))
        C.heading(head, t)
        v.addWidget(head)
        form = QtWidgets.QFormLayout()
        self.lock_note = QtWidgets.QLabel()
        self.lock_note.setWordWrap(True)
        v.addWidget(self.lock_note)
        self.secret = QtWidgets.QLineEdit()
        self.secret.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.secret.setPlaceholderText(TX.tr("its password, or the recovery code"))
        self.keep = C.Toggle(ctx, TX.tr("Keep it locked"), True)
        self.lock = C.Toggle(ctx, TX.tr("Lock it with a password"), False, on_change=lambda _=False: self.show_fields())
        self.pw1 = QtWidgets.QLineEdit()
        self.pw2 = QtWidgets.QLineEdit()
        for w in (self.pw1, self.pw2):
            w.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.pw1.setPlaceholderText(TX.tr("at least 4 characters"))
        form.addRow(TX.tr("Unlock with"), self.secret)
        form.addRow("", self.keep)
        form.addRow("", self.lock)
        form.addRow(TX.tr("Password"), self.pw1)
        form.addRow(TX.tr("Again"), self.pw2)
        self.form = form
        v.addLayout(form)
        # Shown once, after locking: the recovery code.
        self.code_box = QtWidgets.QWidget()
        cb = QtWidgets.QVBoxLayout(self.code_box)
        cb.setContentsMargins(0, 0, 0, 0)
        self.code_note = QtWidgets.QLabel(TX.tr("Keep this recovery code somewhere safe, away from the password. It unlocks the choice if the password is lost, and it is shown only now."))
        self.code_note.setWordWrap(True)
        C.tone(self.code_note, t, "warn")
        cb.addWidget(self.code_note)
        row = QtWidgets.QHBoxLayout()
        self.code = QtWidgets.QLabel()
        self.code.setFont(t.font("mono"))
        self.code.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.code)
        copy = C.Button(ctx, TX.tr("Copy"), kind="ghost", on_click=lambda: QtGui.QGuiApplication.clipboard().setText(self.code.text()), key=False)
        row.addWidget(copy)
        row.addStretch(1)
        cb.addLayout(row)
        self.code_box.hide()
        v.addWidget(self.code_box)
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        C.tone(self.error, t, "error")
        self.error.hide()
        v.addWidget(self.error)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel = C.Button(ctx, TX.tr("Cancel"), kind="secondary", on_click=self.reject, key=False)
        self.apply_button = C.Button(ctx, TX.tr("Apply"), kind="primary", on_click=self.apply, key=False)
        self.apply_button.setDefault(True)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.apply_button)
        v.addLayout(buttons)
        self.setMinimumWidth(560)
        self.chosen(self.policy["level"])
        self.show_fields()

    def chosen(self, level):
        self.about.setText(TX.tr(ABOUT[level]) if level in ABOUT else "")

    def show_fields(self):
        locked = self.policy["locked"]
        when = self.policy["at"].replace("T", " ")
        self.lock_note.setText(TX.tr("Locked by {who}, {when}: changing it needs its password, or the recovery code given when it was locked.", who=self.policy["by"] or TX.tr("someone"), when=when)
                               if locked else TX.tr("Unlocked: anyone who opens the project can change it. Lock it so changing it needs a password."))
        for w, show in ((self.secret, locked), (self.keep, locked), (self.lock, not locked), (self.pw1, not locked and self.lock.isChecked()),
                        (self.pw2, not locked and self.lock.isChecked())):
            w.setVisible(show)
            lab = self.form.labelForField(w)
            if lab is not None:
                lab.setVisible(show)
        self.adjustSize()

    def apply(self):
        if self.code_box.isVisible():  # Done, after the recovery code
            self.accept()
            return
        level = self.level.value()
        locked = self.policy["locked"]
        lock = ""
        if not locked and self.lock.isChecked():
            if self.pw1.text() != self.pw2.text():
                return self.say(TX.tr("The two passwords aren't the same"))
            lock = self.pw1.text()
        try:
            r = self.shell.engine.set_ai_policy(level=level, unlock=self.secret.text() if locked else "", lock=lock, keep_locked=locked and self.keep.isChecked())
        except Exception as ex:  # noqa: BLE001 (a wrong password, too short)
            return self.say(str(ex))
        refresh_badges(self.shell)
        has = TX.tr(AP.SAY[r["level"]])
        self.shell.say(TX.tr("This production now has {level}, locked", level=has) if r["locked"] else TX.tr("This production now has {level}", level=has))
        if r.get("recovery"):
            self.code.setText(r["recovery"])
            self.code_box.show()
            for w in (self.lock, self.pw1, self.pw2, self.cancel):
                w.hide()
            self.apply_button.setText(TX.tr("Done"))
            self.error.hide()
            self.adjustSize()
            return
        self.accept()

    def say(self, text):
        self.error.setText(text)
        self.error.show()


def open_box(shell):
    box = getattr(shell, "ai_policy_box", None)
    if box is not None and box.isVisible():
        box.raise_()
        box.activateWindow()
        return box
    box = PolicyBox(shell)
    box.setModal(False)  # a window of settings, not a question: it can stay beside the work
    shell.ai_policy_box = box
    box.show()
    box.raise_()
    box.activateWindow()
    return box


@action("project.ai_policy", "AI in this production…")
def ai_policy(ctx):
    """Which AI the open project allows, for everyone who opens it: No AI, This machine
    only (models on this machine; nothing sent to a service), or This machine and
    services (the Assistant too). Lock it with a password (with a recovery code, shown
    once) so changing it needs one. Transcribing, finding speakers, lining up words and
    finding faces are tools every level has."""
    if not getattr(ctx.shell, "project_path", None):
        ctx.shell.say(TX.tr("Open a project first: the choice is the project's"))
        return None
    return open_box(ctx.shell)


def ask_new(ctx):
    """A new project asked which AI it allows (This machine and services, all of it, if
    the question is left); the level set."""
    key = ctx.shell.ask(TX.tr("Which AI does this production allow? (AI ▸ AI in this production… changes it later, and can lock it.)") + "\n\n"
                        + "\n\n".join(f"{title} — {TX.tr(ABOUT[level])}" for level, title in (("none", TX.tr("No AI")), ("local", TX.tr("This machine only")),
                                                                                             ("services", TX.tr("This machine and services")))),
                        {"services": TX.tr("This machine and services"), "local": TX.tr("This machine only"), "none": TX.tr("No AI")})
    level = key if key in AP.LEVELS else "services"
    try:
        ctx.engine.set_ai_policy(level=level)
    except Exception as ex:  # noqa: BLE001
        ctx.shell.say(TX.tr("AI in this production: {problem}", problem=ex))
    refresh_badges(ctx.shell)
    return level
