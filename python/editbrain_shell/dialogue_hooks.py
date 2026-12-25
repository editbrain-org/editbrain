"""What other panels ask of the Dialogue panel (kinds/dialogue.py), which shows the
engine's dialogue jobs as they go: kept apart so they needn't import a panel kind (kinds
load as plugins)."""

from PySide6 import QtWidgets

from editbrain import text as TX
from editbrain_shell import actions as A


def panel(ctx):
    """The Dialogue panel, opened (beside the transcript or the bins) if it isn't."""
    sh = ctx._shell if hasattr(ctx, "_shell") else ctx.shell
    A.reveal(sh, *next((p[1], p[2], p[3], p[4], p[5]) for p in A.PANELS if p[0] == "window.dialogue"))
    h = sh.widgets.get("dialogue") or next((h for h in sh.widgets.values() if h.panel["kind"] == "dialogue"), None)
    return getattr(h, "instance", None)


def say_again(ctx, sequence, row, ask=False, now=""):
    """A voice-over sentence (its marker) said again; with `ask`, in words asked for."""
    text = None
    if ask:
        text, ok = QtWidgets.QInputDialog.getText(None, TX.tr("Change the words"), TX.tr("Say instead:"), text=now)
        if not ok or not text.strip():
            return
    p = panel(ctx)
    if p is not None:
        p.say_again(sequence, row, text)


def go_anyway(ctx, answer, doing="Export"):  # not text
    """What a render or an export answered: when the engine asks about synthetic speech
    in voices whose speakers aren't marked as agreeing (it has done nothing yet), the
    person is asked. True: send it again with the choice stated; False: they canceled.
    None: the engine asked nothing, `answer` is what was made."""
    if not (isinstance(answer, dict) and answer.get("ask") == "unagreed_voices"):
        return None
    sh = ctx._shell if hasattr(ctx, "_shell") else ctx.shell
    go = {"Export": TX.tr("Export anyway"), "Send it": TX.tr("Send it anyway"), "Render": TX.tr("Render anyway")}.get(doing) or TX.tr("{doing} anyway", doing=doing)
    return sh.ask(answer["text"], {"go": go}) == "go"
