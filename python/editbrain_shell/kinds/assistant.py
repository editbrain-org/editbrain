"""The Assistant panel: talk to an AI model about the project, and have it do things.

Docked
down the window's right (AI ▸ Assistant, Ctrl+Alt+A: Ctrl+Shift+A was the
Audio Mixer's already). At the top the model (Claude's, OpenAI's, Gemini's or Grok's, each
with the user's own API key for that service; the machine's preference "assistant.model") and
Helper or Debug: Helper reads anything and edits only through previews; Debug adds the
engine's and the shell's logs and playback statistics (the status bar says so). Below,
the conversation: what was asked, what the model said, small chips naming what it read
and did; an edit arrives as a preview, playing on the record monitor and drawn on the
timeline, with a card offering Keep (one undo step), Drop and Show each (the record
monitor to each place it changes, in turn); a choice that costs money comes as buttons,
each with its cost. At the foot, the box to type in; Enter sends, and while the model is
working the button stops it.

The conversation is editbrain_ai/assistant.py's, over the connector's own tools (the
same Claude Code gets). The key is kept in the system keyring, asked for here the first
time (right-click ▸ Set API key… or Forget API key later), or kept by the user from a
terminal with the command the card shows (secret-tool; on macOS the system's security),
editbrain never seeing it typed."""

import json
import re
import threading

from PySide6 import QtCore, QtGui, QtWidgets
import shiboken6

from editbrain_shell import controls as CT

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import ai_preview as P
from editbrain_shell import preview_changes as PC
from editbrain_shell import layout as L
from editbrain_shell import menus as M
from editbrain_shell.overflow import FlowLayout

NAME = TX.tr_later("Assistant")  # as the connector's previews and the status bar name it
FLICKS = 705_600_000
WIDTH = 420  # docked, as the board has it


class Events(QtCore.QObject):
    """The conversation's steps, from its thread to the panel's (Qt's queued signal)."""
    step = QtCore.Signal(str, object)


ZWSP = "\u200b"


def breakable(text, longest=24):
    """`text` with places to wrap put into words too long for the chat's width (a path,
    an id, a URL): after / \\ _ . - : , and else every `longest` letters (a zero-width
    space, taken out again when copied)."""
    def brk(m):
        word = m.group(0)
        if len(word) <= longest:
            return word
        word = re.sub(r"([/\\_.\-:,=&?])", "\\1" + ZWSP, word)
        return ZWSP.join(part if len(part) <= longest else ZWSP.join(part[k:k + longest] for k in range(0, len(part), longest))
                         for part in word.split(ZWSP))
    return re.sub(r"\S+", brk, text)


def narrowable(label):
    """A label that wraps and never holds the chat wider than the panel."""
    label.setWordWrap(True)
    label.setMinimumWidth(1)
    return label


class OnResize(QtCore.QObject):
    """Calls `fn` each time `widget` changes size."""

    def __init__(self, widget, fn):
        super().__init__(widget)
        self.fn = fn
        widget.installEventFilter(self)

    def eventFilter(self, obj, e):
        if e.type() == QtCore.QEvent.Type.Resize:
            self.fn()
        return False


class Bubble(QtWidgets.QLabel):
    """A message: its words wrapped to the chat's width, long words broken where they
    can be; copied as written."""

    def __init__(self, text, mine, theme, ctx=None):
        super().__init__()
        self.ctx = ctx  # the panel's, for its right-click
        self.raw = ""
        narrowable(self)
        self.set_raw(text)
        self.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        bg = theme.color("button_on") if mine else theme.color("base")
        self.setStyleSheet(f"background: {bg.name()}; color: {theme.color('text_bright').name()}; border-radius: 8px; padding: 8px 10px;")

    def set_raw(self, text):
        self.raw = text
        self.setText(breakable(text))

    def fit(self, most):
        """At most `most` wide, and as wide as its words on one line up to that: a wrapping
        label asks for little, so beside a stretch a long question became a thin column,
        hard to read back."""
        fm = self.fontMetrics()
        one_line = max((fm.horizontalAdvance(line) for line in self.text().split("\n")), default=0)
        m = self.contentsMargins()
        pad = 2 * 10 + m.left() + m.right() + 4  # the style's padding, either side
        self.setMaximumWidth(most)
        self.setMinimumWidth(min(one_line + pad, most))

    def append(self, text):
        self.set_raw(self.raw + text)

    def copy(self):
        got = self.selectedText() or self.raw
        QtWidgets.QApplication.clipboard().setText(got.replace(ZWSP, ""))

    def keyPressEvent(self, e):
        if e.matches(QtGui.QKeySequence.StandardKey.Copy):
            self.copy()
            return e.accept()
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        if self.ctx is None:
            return e.ignore()
        m = M.Menu(self.ctx, "assistant", TX.tr("Message"), help="panel/assistant", parent=self, own=True)
        m.do(TX.tr("Copy"), self.copy, key=QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Copy).toString(QtGui.QKeySequence.SequenceFormat.NativeText))
        m.exec(e.globalPos())


class Card(QtWidgets.QFrame):
    """A card in the conversation: a heading line and buttons."""

    def __init__(self, heading, theme, accent):
        super().__init__()
        self.setObjectName("assistantCard")
        self.setStyleSheet(f"#assistantCard {{ border: 1px solid {accent}; border-radius: 6px; background: {theme.color('base').name()}; }}")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        self.heading = narrowable(QtWidgets.QLabel(breakable(heading)))
        self.heading.setStyleSheet(f"color: {accent}; font-weight: 600; border: none;")
        lay.addWidget(self.heading)
        self.row = FlowLayout(spacing=8)  # its buttons go on to another line when narrow
        lay.addLayout(self.row)
        self.buttons = []

    def button(self, text, fn, main=False):
        b = QtWidgets.QPushButton(text)
        b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the keys stay where they were
        if main:
            b.setDefault(True)
            f = b.font()
            f.setBold(True)
            b.setFont(f)
        b.clicked.connect(fn)
        self.row.addWidget(b)
        self.buttons.append(b)
        return b

    def done(self, text):
        for b in self.buttons:
            b.setEnabled(False)
        self.heading.setText(text)


class PromptBox(QtWidgets.QPlainTextEdit):
    """What one asks the Assistant: three lines tall, growing with what is typed to eight,
    then scrolling. Enter sends (returnPressed), Shift+Enter starts a new line. text(),
    setText() and clear() as a one-line field has them."""

    returnPressed = QtCore.Signal()
    LINES, MOST = 3, 8

    def __init__(self, theme=None):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.line_h = self.fontMetrics().lineSpacing()
        self.document().contentsChanged.connect(self.fit)
        self.fit()

    def fit(self):
        lines = max(self.LINES, min(self.MOST, int(self.document().size().height())))
        m = self.contentsMargins()
        h = lines * self.line_h + int(self.document().documentMargin() * 2) + m.top() + m.bottom() + 4
        if self.height() != h:
            self.setFixedHeight(h)

    def keyPressEvent(self, e):
        if e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and not e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
            self.returnPressed.emit()
            return
        super().keyPressEvent(e)

    def text(self):
        return self.toPlainText()

    def setText(self, text):
        self.setPlainText(text)


@registry.panel("assistant", "Assistant")
class Assistant(registry.Panel):
    keys = {"escape": "assistant.stop"}

    def build(self):
        self.shell = self.ctx._shell
        self.convo = None
        self.thread = None
        self.reply = None  # the bubble Claude's words are going into
        self.chips = None
        self.preview_card = None
        self.choice_cards = []
        self.places, self.place_i = [], -1  # Show each: the record frames the preview changes
        self.pending = {}  # what the edit being made changes, in words and object ids (describe)
        self.targets = []  # Show each with no timeline change: the objects changed, in turn
        self.events = Events()
        self.events.step.connect(self.on_step)
        t = self.ctx.theme

        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QtWidgets.QWidget()
        hl = QtWidgets.QVBoxLayout(head)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(8)
        top = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(TX.tr(NAME))
        f = title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.15)
        title.setFont(f)
        top.addWidget(title)
        top.addStretch(1)
        # Clearing the conversation in sight, not only on the ⋯ menu (bug note, Dec 8).
        self.new_button = QtWidgets.QPushButton(TX.tr("New conversation"))
        self.new_button.setToolTip(TX.tr("Forget this conversation and start a new one (also on the ⋯ menu)"))
        self.new_button.clicked.connect(self.new_clicked)
        top.addWidget(self.new_button)
        self.key_hint = QtWidgets.QLabel(self.shell.key_text("window.assistant"))
        CT.dim(self.key_hint)
        top.addWidget(self.key_hint)
        hl.addLayout(top)
        row = QtWidgets.QHBoxLayout()
        from editbrain_ai import assistant as AI
        self.AI = AI
        from editbrain_ai import services as SV
        self.SV = SV
        # The service, then its models: what the service itself lists, asked as the
        # panel opens and when its key is kept (services.refresh).
        self.service_box = QtWidgets.QComboBox()
        self.service_box.setToolTip(TX.tr("The service the Assistant talks to, each with your own API key"))
        for sid, d in SV.SERVICES.items():
            self.service_box.addItem(TX.tr(d["name"]), sid)
        self.model = QtWidgets.QComboBox()
        self.model.setToolTip(TX.tr("The model: the service's own list, asked with your key"))
        self.asking = set()
        self.show_model(AI.saved_model(self.ctx.engine))
        self.service_box.currentIndexChanged.connect(self.service_changed)
        self.model.currentIndexChanged.connect(self.model_changed)
        row.addWidget(self.service_box)
        row.addWidget(self.model, 1)
        self.ask_models(quiet=True)  # as the panel opens: a service not reached is no news
        # Helper / Debug in the header (docs/design-guide.md).
        self.mode_seg = CT.Segmented(self.ctx, [("helper", TX.tr("Helper")), ("debug", TX.tr("Debug"))], "debug" if self.ctx.args.get("mode") == "debug" else "helper",
                                     on_change=lambda _m: self.mode_changed(None))
        self.helper, self.debug = self.mode_seg.buttons["helper"], self.mode_seg.buttons["debug"]
        self.helper.setToolTip(TX.tr("Helper: reads anything, changes your project only through previews you keep or drop"))
        self.debug.setToolTip(TX.tr("Debug: also the engine's and the shell's logs and playback statistics"))
        hl.addLayout(row)
        lay.addWidget(head)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        # Never wider than the panel: everything in it wraps (chips, buttons, words).
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.right_bubbles = []  # yours, kept to 86% of the width as the panel changes
        self.resized = OnResize(self.scroll.viewport(), self.fit_bubbles)
        body = QtWidgets.QWidget()
        self.list = QtWidgets.QVBoxLayout(body)
        self.list.setContentsMargins(14, 12, 14, 12)
        self.list.setSpacing(12)
        self.list.addStretch(1)
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().rangeChanged.connect(lambda _a, b: self.scroll.verticalScrollBar().setValue(b))
        lay.addWidget(self.scroll, 1)

        # The box to type in: a few lines tall, growing as one types, off the window's
        # bottom edge, with Send as tall as a line and level with its foot (a small
        # field pressed against the bottom is hard to type in).
        foot = QtWidgets.QWidget()
        fl = QtWidgets.QHBoxLayout(foot)
        fl.setContentsMargins(14, 10, 14, 20)
        fl.setSpacing(10)
        self.box = PromptBox(t)
        self.box.setPlaceholderText(TX.tr("Ask, or tell it what to do…   (Shift+Enter for a new line)"))
        self.box.returnPressed.connect(self.send)
        fl.addWidget(self.box, 1, QtCore.Qt.AlignmentFlag.AlignBottom)
        self.send_button = QtWidgets.QPushButton(TX.tr("Send"))
        self.send_button.setProperty("kind", "primary")  # the one primary here (docs/design-guide.md)
        self.send_button.setMinimumHeight(self.box.line_h + 18)
        self.send_button.setMinimumWidth(72)
        self.send_button.clicked.connect(self.send_or_stop)
        fl.addWidget(self.send_button, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        lay.addWidget(foot)

        self.key_card = None
        if not self.has_key():
            self.ask_key()
        # Its right-click.
        root.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        root.customContextMenuRequested.connect(lambda pos: self.ctx.panel_menu(root.mapToGlobal(pos)))
        return root

    # Credentials.

    def service(self):
        """The service chosen."""
        return self.service_box.currentData()

    def has_key(self, service=None):
        return self.SV.has_key(service or self.service())

    def show_model(self, model):
        """The pickers on `model`: its service, that service's models, and `model` among
        them (added, when the service's list doesn't have it: one named by hand)."""
        service = self.SV.service_of(model)
        boxes = (self.service_box, self.model)
        was = [b.blockSignals(True) for b in boxes]
        self.service_box.setCurrentIndex(self.service_box.findData(service))
        self.model.clear()
        for mid, name in self.SV.offered(service):
            self.model.addItem(name, mid)
        i = self.model.findData(model)
        if i < 0:
            self.model.addItem(self.SV.model_name(model), model)
            i = self.model.count() - 1
        self.model.setCurrentIndex(i)
        for b, w in zip(boxes, was):
            b.blockSignals(w)

    def service_changed(self, _i):
        """Another service chosen: on to the model of its last used here, else its first."""
        service = self.service()
        last = self.ctx.args.get("last_model", {}).get(service)
        first = next((m for m, _ in self.SV.offered(service)), None)
        model = last if last in [m for m, _ in self.SV.offered(service)] else first
        if model is None:  # a service of the user's own with no model named and none listed yet
            self.model.clear()
            self.ask_models()
            return
        self.use_model(model)
        self.ask_models(quiet=True)

    @registry.panel_action("assistant.refresh_models", "Ask the service for its models again")
    def ask_models(self, service=None, base=None, quiet=False):
        """Ask the chosen service what models it has now (with your key), and show them
        in the list. Without a key, or with the service not reached, the list stays as it was."""
        service = service or self.service()
        if service in self.asking or not self.SV.has_key(service):
            return False
        base = base or self.SV.bases(self.ctx.engine).get(service)
        self.asking.add(service)

        def work():
            try:
                self.SV.refresh(service, base)
                self.events.step.emit("models", {"service": service})
            except Exception as e:  # noqa: BLE001  (not reached, refused: the list stays)
                self.events.step.emit("models", {"service": service, "problem": "" if quiet else str(e)})
        threading.Thread(target=work, daemon=True, name="assistant-models").start()
        return True

    def ask_key(self, why=""):
        if self.key_card is not None:
            return
        t = self.ctx.theme
        service = self.service()
        who, starts = TX.tr(self.SV.SERVICES[service]["name"]), self.SV.SERVICES[service]["starts"]
        store = self.SV.store_command(service)
        card = Card(why or TX.tr("Your {who} API key: {who} is used with your own key, billed to your account. "
                                 "It is kept in this machine's keyring, never in a file.", who=who), t, t.color("record_monitor").name())
        from editbrain_shell.gen_setup import key_field

        def problem(k):
            return self.SV.key_problem(k, service)
        field, said = key_field(t, f"{starts}…" if starts else TX.tr("the key"), problem)
        card.layout().insertLayout(1, field.row)
        card.layout().insertWidget(2, said)
        # Or kept with the system's own tool, editbrain never seeing it typed.
        how = QtWidgets.QLabel(TX.tr("Or keep it yourself from a terminal: run this, and paste the key when it asks "
                               "(it isn't saved in your shell's history). Then Check again."))
        how.setWordWrap(True)
        CT.dim(how)
        card.layout().insertWidget(3, how)
        line = QtWidgets.QHBoxLayout()
        command = QtWidgets.QLineEdit(store)
        command.setReadOnly(True)
        command.setCursorPosition(0)
        command.setObjectName("assistantCommand")
        line.addWidget(command, 1)
        copy = QtWidgets.QPushButton(TX.tr("Copy"))
        copy.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        copy.clicked.connect(lambda: (QtWidgets.QApplication.clipboard().setText(store), self.ctx.say(TX.tr("The command is copied: run it in a terminal"))))
        line.addWidget(copy)
        card.layout().insertLayout(4, line)
        card.command = command

        def check():
            if self.AI.api_key(service):
                self.ask_models(service)
                card.done(TX.tr("Key found in the keyring."))
                self.key_card = None
                self.convo = None
            else:
                card.heading.setText(TX.tr("No key in the keyring yet: run the command, paste the key at its prompt, then Check again."))

        def save():
            key = field.text().strip()
            if not key:
                return
            if problem(key):
                card.heading.setText(TX.tr("Not kept: {problem}.", problem=problem(key)))
                return
            try:
                self.AI.set_api_key(key, service)
                self.ask_models(service)
            except Exception as e:  # noqa: BLE001  (no keyring on this machine)
                card.heading.setText(TX.tr("It couldn't be kept: {problem}", problem=e))
                return
            field.clear()
            card.done(TX.tr("Key kept in the keyring."))
            self.key_card = None
            self.convo = None  # a new client with it
        field.returnPressed.connect(save)
        card.button(TX.tr("Keep it"), save, main=True)
        card.button(TX.tr("Check again"), check)
        self.key_card = card
        self.add(card)

    @registry.panel_action("assistant.set_key", "Set the API key the Assistant uses")
    def set_key(self):
        """Ask for the chosen model's service's key again (kept in the system keyring)."""
        self.drop_key_card()
        self.ask_key()

    def drop_key_card(self):
        """The card asking for a key, taken away unanswered."""
        card, self.key_card = self.key_card, None
        if card is not None and shiboken6.isValid(card):
            card.setParent(None)
            card.deleteLater()

    @registry.panel_action("assistant.forget_key", "Forget the API key")
    def forget_key(self):
        """Take the chosen model's service's key out of the keyring (from a terminal:
        secret-tool clear service editbrain username anthropic_api_key, or the service's)."""
        try:
            self.AI.set_api_key("", self.service())
            self.ctx.say(TX.tr("The {name} API key is forgotten", name=self.SV.SERVICES[self.service()]['name']))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(TX.tr("The key couldn't be taken out of the keyring: {problem}", problem=e))
        self.convo = None

    # The conversation.

    def mode(self):
        return "debug" if self.debug.isChecked() else "helper"

    def conversation(self):
        if self.convo is None:
            from editbrain_ai.__main__ import build
            from editbrain_ai.tools import Tools
            engine = None
            if self.shell.default_view is not None:
                # In the default interface, its interface changes stay its own (interface.py).
                from editbrain.client import Engine
                from editbrain_shell import interface as I
                engine = I.DefaultView(Engine(getattr(self.ctx.engine, "path", None)))
            if engine is None:  # the shell's own engine, whichever socket it was started on
                from editbrain.client import Engine
                engine = Engine(getattr(self.ctx.engine, "path", None))
            self.tools = Tools(engine=engine, mode=self.mode(), name=NAME)
            try:
                self.tools.hello()  # the status bar says the Assistant is connected, and how
            except Exception:  # noqa: BLE001
                pass
            self.tools.on_settled.append(lambda rid, res: self.events.step.emit("settled", res))
            self.convo = self.AI.Conversation(build(self.tools), lambda kind, **d: self.events.step.emit(kind, d),
                                              model=self.model.currentData(), make_client=self.make_client(), describe=self.describe, bases=self.SV.bases(self.ctx.engine),
                                              system_extra=self.system_text())
        return self.convo

    def system_text(self):
        """What Claude is told first, fixed for the conversation: the primer, the harness
        and every action this editbrain has (its name and title), in a fixed order so the
        prompt cache keeps it."""
        tools = self.tools
        listed = "\n".join(f"- `{n}`: {a.title}" for n, a in sorted(A.ACTIONS.items()))
        return "\n\n".join([tools.primer(), "## The actions\n\n" + listed, "# The harness\n\n" + tools.harness()])

    def make_client(self):
        """The Anthropic client maker (a check stands its own in)."""
        return self.AI.client

    def model_changed(self, _i):
        if self.model.currentData():
            self.use_model(self.model.currentData())

    @registry.panel_action("assistant.use_model", "Choose the model the Assistant uses")
    def use_model(self, model):
        """The model the Assistant talks to, by its id ("claude-opus-5-5", "gemini-4-carbon",
        or a service and a model, "openai:model-id"): kept as the machine's preference
        "assistant.model". The conversation goes on with it; a service with no key kept
        asks for one."""
        self.SV.service_of(model)  # one no service has is refused
        self.ctx.engine.set_preference(self.SV.MODEL_PREFERENCE, model)
        self.ctx.set_args(last_model={**self.ctx.args.get("last_model", {}), self.SV.service_of(model): model})
        self.follow_model(model)

    def follow_model(self, model):
        """The panel on to `model`, as the preference now has it."""
        self.show_model(model)
        if self.convo is not None:
            self.convo.model = model  # the same conversation, on to the new model
        self.drop_key_card()
        if not self.has_key():
            self.ask_key()

    def header(self):
        return self.mode_seg

    def mode_changed(self, _b):
        self.ctx.set_args(mode=self.mode())
        if self.convo is not None and not self.busy():
            self.goodbye()
            self.convo = None
            self.note(TX.tr("Debug mode: logs and playback statistics too. A new conversation.") if self.mode() == "debug"
                      else TX.tr("Helper mode. A new conversation."))

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def send_or_stop(self):
        if self.busy():
            self.stop()
        else:
            self.send()

    def send(self, text=None):
        text = (text if isinstance(text, str) else self.box.text()).strip()
        if not text or self.busy():
            return False
        # The production's AI policy (docs/ai-policy.md): the Assistant is a service.
        from editbrain import ai_policy as AP
        # The model as the preference has it now: a script may have chosen another.
        saved = self.AI.saved_model(self.ctx.engine)
        if saved != self.model.currentData():
            self.follow_model(saved)
        bases = self.SV.bases(self.ctx.engine)
        if self.convo is not None:
            self.convo.bases.update(bases)
        why = AP.why_not(self.ctx.engine, *self.AI.where(saved, bases))
        if why:
            self.ctx.tip(why, self.send_button)
            self.ctx.say(why)
            return False
        self.box.clear()
        self.add(Bubble(text, True, self.ctx.theme, self.ctx), right=True)
        self.reply, self.chips = None, None
        convo = self.conversation()
        self.thread = threading.Thread(target=convo.send, args=(text,), daemon=True, name="assistant")
        self.thread.start()
        self.send_button.setText(TX.tr("Stop"))
        return True

    @registry.panel_action("assistant.stop", "Stop the Assistant's answer")
    def stop(self):
        """Stop what the model is doing (a tool already running finishes)."""
        if self.convo is not None and self.busy():
            self.convo.stop()

    def on_step(self, kind, d):
        if getattr(self, "closed", False):
            return
        t = self.ctx.theme
        if kind == "models":
            self.asking.discard(d["service"])
            if d.get("problem"):
                self.ctx.say(TX.tr("The Assistant's list of models stays as it was: {problem}", problem=d['problem']))
            elif d["service"] == self.service():
                chosen = self.model.currentData()
                if chosen:
                    self.show_model(chosen)
                else:
                    self.service_changed(0)
            return
        if kind == "text":
            if self.reply is None:
                self.reply = Bubble("", False, t, self.ctx)
                self.add(self.reply)
                self.chips = None
            self.reply.append(d["text"])
        elif kind == "tool":
            self.reply = None
            self.chip(self.AI.summary_of(d["name"], d.get("input")))
            if d["name"] == "edit":
                self.pending = {"lines": d.get("lines") or [], "targets": d.get("targets") or [],
                                "others": d.get("others") or [], "sequences": d.get("sequences") or []}
        elif kind == "tool_done":
            if not d.get("ok") and self.chips is not None:
                self.chip(f"{d['name'].replace('_', ' ')} failed", error=True)
        elif kind == "choice":
            self.offer(d["question"], d["options"], d["answer"])
        elif kind == "warning":  # data it read with words in it that read like instructions
            self.reply = None
            self.note("⚠ " + d.get("message", ""), error=True)
        elif kind == "error":
            self.note(d["message"], error=True)
            if d.get("key"):
                self.key_card = None
                self.drop_key_card()
                self.ask_key(TX.tr("{who} needs your API key: {message}", who=TX.tr(self.SV.SERVICES[self.service()]["name"]), message=d["message"]))
            self.finished()
        elif kind == "done":
            self.finished()
        elif kind == "settled":
            # Kept or dropped: said here, and told to Claude with the next words (unless it
            # asked preview_answer itself meanwhile).
            label = d.get("label") or TX.tr("the preview")
            self.note(TX.tr("Kept “{label}”: one undo step.", label=label) if d.get("kept") else TX.tr("Dropped “{label}”: nothing changed.", label=label))
            told = any(p.get("told") and p.get("settled") is d for p in getattr(self.tools, "previews", {}).values())
            if self.convo is not None and not told:
                self.convo.notes.append(f"The person {'kept' if d.get('kept') else 'dropped'} your preview “{label}” ({d.get('why', '')})")  # not text

    def finished(self):
        self.send_button.setText(TX.tr("Send"))
        self.reply = None

    # What goes in the conversation.

    def fit_bubbles(self):
        """Your messages at most 86% of the chat's width, now."""
        w = int(self.scroll.viewport().width() * 0.86) or 360
        self.right_bubbles = [b for b in self.right_bubbles if shiboken6.isValid(b)]
        for b in self.right_bubbles:
            if isinstance(b, Bubble):
                b.fit(w)
            else:
                b.setMaximumWidth(w)

    def add(self, w, right=False):
        row = QtWidgets.QHBoxLayout()
        if right:
            row.addStretch(1)
            self.right_bubbles.append(w)
            most = int(self.scroll.viewport().width() * 0.86) or 360
            if isinstance(w, Bubble):
                w.fit(most)
            else:
                w.setMaximumWidth(most)
        row.addWidget(w, 0 if right else 1)
        self.list.insertLayout(self.list.count() - 1, row)
        return w

    def chip(self, text, error=False):
        t = self.ctx.theme
        if self.chips is None:
            holder = QtWidgets.QWidget()
            self.chips = FlowLayout(holder, spacing=6)  # on to another line when there are many
            self.add(holder)
        c = QtWidgets.QLabel(text)
        c.setObjectName("assistantChip")
        colour = t.color("record_monitor").name() if error else t.color("text_dim").name()
        c.setStyleSheet(f"#assistantChip {{ border: 1px solid {t.color('edge').name()}; border-radius: 10px; padding: 2px 8px; color: {colour}; }}")
        self.chips.addWidget(c)

    def note(self, text, error=False):
        n = narrowable(QtWidgets.QLabel(breakable(text)))
        t = self.ctx.theme
        n.setStyleSheet(f"color: {(t.color('record_monitor') if error else t.color('text_dim')).name()};")
        self.add(n)

    def offer(self, question, options, answer):
        t = self.ctx.theme
        card = Card(question, t, t.color("text_bright").name())

        def pick(label):
            answer(label)
            card.done(f"{question}  {label}")
        for o in options:
            label = o["label"]
            card.button(f"{label} · {o['cost']}" if o.get("cost") else label, lambda _=False, lb=label: pick(lb))
        card.button(TX.tr("Neither"), lambda: (answer(None), card.done(f"{question}  (neither)")))
        self.choice_cards.append(card)
        self.add(card)

    # The preview: an edit of the Assistant's, playing, kept or dropped here (or on the
    # timeline's bar).

    def on_event(self, ev):
        if ev.HasField("preference") and ev.preference.key == P.INTERFACE:
            ch = None if ev.preference.removed else json.loads(ev.preference.value_json or "null")
            if ch and ch.get("from") == NAME:
                self.show_interface_change(ch)
            elif getattr(self, "interface_card", None) is not None:
                self.interface_card.done(self.interface_card.property("ended") or TX.tr("Kept."))
                self.interface_card = None
            return
        if ev.HasField("preference") and ev.preference.key == P.PREVIEW:
            p = None if ev.preference.removed else json.loads(ev.preference.value_json or "null")
            if p and p.get("from") == NAME:
                self.show_preview(p)
            elif self.preview_card is not None:
                self.preview_card.done(self.preview_card.property("ended") or TX.tr("The preview is closed."))
                self.preview_card = None

    def describe(self, name, args):
        """What an edit will change, in words, read from the project before it runs (from
        the conversation's thread, on the connector's own connection): a rename as its old
        and new name, any other property as its new value; any other edit is told on the
        card by what it changes in the sequence (preview_changes)."""
        if name != "edit" or not isinstance(args, dict):
            return {}
        e = self.tools.engine
        cmds = [c for c in args.get("commands") or [] if isinstance(c, dict)]
        ids = set()
        for c in cmds:
            f = c.get("fields") or {}
            if str(f.get("target", "")).isdigit():
                ids.add(int(f["target"]))
        names = {}
        if ids:
            for o in e.objects(ids=tuple(ids)):
                names[o["id"]] = (o.get("props") or {}).get("editbrain.name") or f"{o.get('kind', 'object').split('.')[-1]} {o['id']}"
        lines, targets, others, sequences = [], [], [], []
        for c in cmds:
            f = c.get("fields") or {}
            kind = str(c.get("name", "")).replace("_", "").lower()
            if kind == "setproperty" and str(f.get("target", "")).isdigit():
                oid = int(f["target"])
                was = names.get(oid, f"object {oid}")
                if f.get("remove"):
                    lines.append(TX.tr("“{name}”: {key} taken off", name=was, key=f.get("key", "")))
                else:
                    try:
                        value = json.loads(f.get("value_json", "null"))
                    except (TypeError, ValueError):
                        value = f.get("value_json")
                    lines.append(f"“{was}” → “{value}”" if f.get("key") == "editbrain.name" else f"“{was}”: {str(f.get('key', '')).split('.')[-1]} → {value}")
                targets.append(oid)
            else:
                # Any other edit is told by what it changes, the sequence as kept against
                # the preview (preview_changes, when the card shows); its name kept in case
                # it changes no sequence.
                others.append(str(c.get("name", "?")))
                if str(f.get("sequence", "")).isdigit():
                    sequences.append(int(f["sequence"]))
        return {"lines": lines, "targets": list(dict.fromkeys(targets)), "others": others, "sequences": sequences}

    def show_preview(self, p):
        t = self.ctx.theme
        n = p.get("edits", 0)
        card = Card(TX.trn("Preview: {label} ({n} change)", "Preview: {label} ({n} changes)", n, label=p.get("label") or TX.tr("edits")) if n
                    else TX.tr("Preview: {label}", label=p.get("label") or TX.tr("edits")), t, t.color("button_on").lighter(170).name())
        # What it changes, each line in words, so it can be judged before it is kept: a
        # property set as its new value, and every other edit by what it did to the
        # sequence (the record monitor's, and any it named), kept against the preview.
        lines = list(self.pending.get("lines") or [])
        if self.pending.get("others"):
            rec = next((m.sequence for m in self.ctx.engine.status().monitors if m.monitor == 1), 0)
            done = PC.describe(self.ctx.engine, [rec, *self.pending.get("sequences", [])], told=self.pending.get("targets") or [])
            lines += done or [", ".join(dict.fromkeys(n.replace("_", " ") for n in self.pending["others"]))]
        if lines:
            shown = lines[:12] + ([f"and {len(lines) - 12} more"] if len(lines) > 12 else [])
            listing = narrowable(QtWidgets.QLabel(breakable("\n".join(shown))))
            listing.setObjectName("assistantChanges")
            listing.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            CT.tone(listing, t, "text_bright")
            card.layout().insertWidget(1, listing)
            card.listing = listing
        card.button(TX.tr("Keep (one undo)"), lambda: self.answer("keep"), main=True)
        card.button(TX.tr("Drop"), lambda: self.answer("drop"))
        card.button(TX.tr("Show each"), self.show_each)
        self.preview_card = card
        self.places, self.place_i = self.changed_places(), -1
        self.targets = list(self.pending.get("targets") or [])
        self.pending = {}
        self.add(card)

    def show_interface_change(self, ch):
        """A card for an interface change: each preference, what it was and is now, with
        Keep and Put back."""
        t = self.ctx.theme
        card = Card(TX.tr("Changed: {label}", label=ch.get("label") or TX.tr("the interface")), t, t.color("button_on").lighter(170).name())

        def brief(v):
            text = json.dumps(v) if not isinstance(v, str) else v
            return "(none)" if v is None else (text if len(text) <= 60 else text[:57] + "…")
        lines = [f"{d['key']}: {brief(d.get('was'))} → {brief(d.get('now'))}" for d in ch.get("changes", [])]
        listing = narrowable(QtWidgets.QLabel(breakable("\n".join(lines))))
        listing.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        CT.tone(listing, t, "text_bright")
        card.layout().insertWidget(1, listing)
        card.listing = listing
        e = self.ctx.engine

        def keep():
            card.setProperty("ended", "Kept.")
            e.set_preference(P.INTERFACE, remove=True)

        def put_back():
            card.setProperty("ended", "Put back as it was.")
            for d in reversed(ch.get("changes", [])):
                if d.get("was") is None:
                    e.set_preference(d["key"], remove=True)
                else:
                    e.set_preference(d["key"], d["was"])
            e.set_preference(P.INTERFACE, remove=True)
            if self.convo is not None:
                self.convo.notes.append(f"The person put back your interface change “{ch.get('label', '')}”")  # not text
        card.button(TX.tr("Keep"), keep, main=True)
        card.button(TX.tr("Put back"), put_back)
        self.interface_card = card
        self.add(card)

    def answer(self, choice):
        if self.preview_card is not None:
            self.preview_card.setProperty("ended", "Kept: one undo step." if choice == "keep" else "Dropped.")
        P.answer(self.shell, choice)

    def changed_places(self):
        """The record frames where the preview's edit points differ from the sequence as
        kept (a cut made, moved or taken away), in order."""
        e = self.ctx.engine
        st = e.status()
        seq = next((m.sequence for m in st.monitors if m.monitor == 1), 0)  # the record monitor's
        if not seq:
            return []
        try:
            kept, shown = e.timeline(seq), e.timeline(seq, preview=True)
        except Exception:  # noqa: BLE001
            return []

        def points(tl):
            """Each track's edit points: where its pieces start and end."""
            out = set()
            for tr in tl.get("tracks", []):
                for it in tr.get("items", []):
                    if it.get("start") is not None:
                        out.add((tr.get("id"), it["start"]))
                        out.add((tr.get("id"), it["start"] + (it.get("dur") or 0)))
            return out
        rate = (st.rate_num or 24000, st.rate_den or 1001)
        at = sorted({t for _tr, t in points(kept) ^ points(shown)})
        return [t * rate[0] // (rate[1] * FLICKS) for t in at]

    @registry.panel_action("assistant.show_each", "Show each place the Assistant's preview changes, in turn")
    def show_each(self):
        """The record monitor to the next place the preview changes; with no change on the
        timeline (a rename, a property), the next clip or sequence it changes, chosen in
        its bin."""
        if not self.places:
            if self.targets:
                self.place_i = (self.place_i + 1) % len(self.targets)
                oid = self.targets[self.place_i]
                where = self.reveal(oid)
                self.ctx.say(TX.tr("Change {n} of {total}", n=self.place_i + 1, total=len(self.targets)) if where
                             else TX.tr("Change {n} of {total}: not in a bin to show it in", n=self.place_i + 1, total=len(self.targets)))
                return
            self.ctx.say(TX.tr("This preview changes nothing on the timeline or in a bin to show: the card lists what it changes"))
            return
        self.place_i = (self.place_i + 1) % len(self.places)
        e = self.ctx.engine
        e.set_monitor("record")
        e.seek_frame(self.places[self.place_i])
        self.ctx.say(TX.tr("Change {n} of {total}", n=self.place_i + 1, total=len(self.places)))

    def reveal(self, oid):
        """Choose object `oid` in its bin (the action bin.show, which an AI can run too);
        the bin it is in, or None if none holds it."""
        shown = A.ACTIONS["bin.show"].fn(A.Context(self.shell, self.shell.focused_panel()), ids=[oid])
        return (shown or {}).get(oid)

    # The panel's own.

    def more_menu(self, at):
        self.panel_menu(at)
        return True

    def panel_menu(self, at):
        m = M.Menu(self.ctx, "assistant", TX.tr(NAME), help="panel/assistant", parent=self.ctx._host)
        m.command("assistant.stop", TX.tr("Stop the answer"), why=None if self.busy() else TX.tr("not working"))
        m.command("assistant.show_each", TX.tr("Show each change"), why=None if self.preview_card is not None else TX.tr("no preview open"))
        m.command("assistant.new", TX.tr("New conversation"), why=TX.tr("working") if self.busy() else None)
        m.sep()
        m.command("assistant.refresh_models", TX.tr("Refresh the model list"), why=None if self.has_key() else TX.tr("no key kept"))
        m.command("assistant.set_key", TX.tr("Set API key…"), why=None if self.SV.needs_key(self.service()) else TX.tr("it needs none"))
        m.command("assistant.forget_key", TX.tr("Forget API key"), why=None if self.AI.api_key(self.service()) else TX.tr("none kept"))
        m.exec(at)

    def new_clicked(self):
        if self.busy():
            self.ctx.say(TX.tr("The Assistant is answering: stop it first"))
            return
        self.new()

    @registry.panel_action("assistant.new", "Start a new conversation with the Assistant")
    def new(self):
        """Forget this conversation and start again."""
        if self.busy():
            return
        self.goodbye()
        self.convo = None
        while self.list.count() > 1:
            item = self.list.takeAt(0)
            lay = item.layout()
            while lay is not None and lay.count():
                w = lay.takeAt(0).widget()
                if w is not None:
                    w.deleteLater()
        # Nothing kept of the cards just deleted: a preview still open closes without one.
        self.reply, self.chips = None, None
        self.preview_card = self.interface_card = None
        self.choice_cards = []
        self.note(TX.tr("A new conversation."))

    def goodbye(self):
        tools = getattr(self, "tools", None)
        if tools is not None:
            try:
                tools.goodbye()
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        self.closed = True  # the conversation's thread may still say a step: not shown
        self.stop()
        self.goodbye()


@A.action("window.assistant", "Assistant")
def show_assistant(ctx):
    """Show the Assistant panel, docked down the window's right if the layout has none."""
    sh = ctx.shell
    pid = next((i for i, h in sh.widgets.items() if h.panel["kind"] == "assistant"), None)
    if pid is None:
        layout = sh.snapshot()
        win = layout["windows"][0]
        page = win["pages"][win["page"]]
        width = max(1, sum(page["root"].get("sizes") or [1600]))
        page["root"] = L.split("h", [page["root"], L.tabs(L.panel("assistant", "assistant", NAME))], [max(400, width - WIDTH), WIDTH])
        sh.apply(layout)
        pid = "assistant"
    sh.show_panel(pid)
    h = sh.widgets.get(pid)
    if h is not None and getattr(h, "instance", None) is not None:
        h.instance.box.setFocus()
