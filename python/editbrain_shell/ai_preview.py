"""An AI's edit shown as a preview: kept or dropped by the user.

The connector makes its edits in a preview transaction (BeginTransaction with
preview): the record monitor plays them and the timeline draws them, nothing kept
yet. It says so in the preference "ai.preview" ({"id", "label", "edits", "from"}), and
waits for "ai.preview_answer.<id>": "keep" or "drop". Here, a bar across the top of each
timeline names the edit with Keep and Drop; Enter keeps and Esc drops while it shows
(the playing keys work on, so it can be watched first). "ai.keep_previews" true keeps
them at once, unasked (Settings ▸ General)."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as C

PREVIEW, ANSWER, KEEP = "ai.preview", "ai.preview_answer.", "ai.keep_previews"
# An AI's change to the interface, applied and waiting to be kept or put back:
# {"id", "label", "from", "changes": [{"key", "was", "now"}]} (editbrain_ai/tools.py).
INTERFACE = "ai.interface_change"


class Bar(C.Banner):
    """Across the top of a timeline while an AI's preview is open: a banner
    (docs/design-guide.md, rule 7), its keys in chips."""

    def __init__(self, shell):
        super().__init__(C.ShellCtx(shell), "", "", tone="info",
                         buttons=[(TX.tr("Keep"), lambda: answer(self.shell, "keep"), "primary", TX.tr("Enter")), (TX.tr("Drop"), lambda: answer(self.shell, "drop"), "secondary", TX.tr("Esc"))])
        self.shell = shell
        self.setObjectName("aiPreviewBar")
        self.keep, self.drop = self.buttons
        self.hide()

    def follow(self, value):
        if not value:
            self.hide()
            return
        n = value.get("edits", 0)
        who = value.get("from") or "AI"
        self.title.setText(f"{who} preview")
        self.title.show()
        label = value.get('label') or TX.tr("edits")
        self.text.setText(TX.trn("“{label}” ({n} edit) — playing on the record monitor, not kept yet", "“{label}” ({n} edits) — playing on the record monitor, not kept yet", n, label=label) if n
                          else TX.tr("“{label}” — playing on the record monitor, not kept yet", label=label))
        self.show()


def follow(shell, value):
    """The preference changed: show or take away the bars, and have the timelines draw
    the preview (or the project as it is now)."""
    shell.ai_preview = value or None
    for h in list(shell.widgets.values()):
        inst = getattr(h, "instance", None)
        if inst is None or h.panel.get("kind") != "timeline":
            continue
        bar = getattr(inst, "ai_bar", None)
        if bar is None:
            bar = inst.ai_bar = Bar(shell)
            inst.widget.layout().insertWidget(0, bar)
        bar.follow(shell.ai_preview)
        inst.reload_timer.start()


def answer(shell, choice):
    """Keep or drop the preview showing: the connector, waiting, does it."""
    p = getattr(shell, "ai_preview", None)
    if not p:
        return False
    shell.engine.set_preference(ANSWER + str(p.get("id")), choice)
    shell.say(TX.tr("Keeping the AI's “{label}”", label=p.get('label') or TX.tr("edits")) if choice == "keep" else TX.tr("Dropping the AI's “{label}”", label=p.get('label') or TX.tr("edits")))
    return True


def key(shell, name):
    """Enter keeps and Esc drops while a preview shows; other keys go on as ever."""
    if getattr(shell, "ai_preview", None) and name in ("enter", "numenter", "escape"):
        return answer(shell, "drop" if name == "escape" else "keep")
    return False
