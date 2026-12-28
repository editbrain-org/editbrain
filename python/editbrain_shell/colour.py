"""What clips' pictures were recorded as: the Input color box (Clip ▸ Input color ▸ Input color…, a
timeline item's right-click). Automatic is what the file says (its camera's log, else
its tags); or a space chosen from the list, or a LUT file, copied into the clip's
library. The engine converts each picture to the sequence's Rec. 709 wherever it is cut
in (SetClipColour, GetClipColour, ImportLut). A LUT is asked what picture it gives,
Rec. 709 or ACEScct, and the answer is kept with it (SetLutPurpose)."""

import os

from PySide6 import QtWidgets

from editbrain import text as TX
from .actions import action

AUTO = "auto"
CHOOSE = "choose"  # the list's "Choose a LUT file…"
GIVES = [("rec709", "Rec. 709"), ("acescct", "ACEScct")]


def camera_text(info):
    cam = info.get("camera") or {}
    return " ".join(p for p in (cam.get("make"), cam.get("model")) if p)


class ColourDialog(QtWidgets.QDialog):
    """The input color of `clips`, as the first of them says it is now."""

    def __init__(self, engine, clips, parent=None):
        super().__init__(parent or QtWidgets.QApplication.activeWindow())
        self.engine, self.clips = engine, clips
        self.lut_file = None
        info = engine.clip_colour(clips[0])
        self.labels = {s["id"]: s["label"] for s in info["spaces"]}
        n = len(clips)
        self.setWindowTitle(TX.tr("Input color of {clips} clips", clips=n) if n > 1 else TX.tr("Input color"))
        self.setMinimumWidth(420)
        form = QtWidgets.QFormLayout(self)
        said = self.labels.get(info["detected"], info["detected"])
        cam = camera_text(info)
        form.addRow(TX.tr("The file says"), QtWidgets.QLabel(said + (f"  ({cam})" if cam else "")))
        self.input = QtWidgets.QComboBox()
        self.input.addItem(TX.tr("Automatic: {said}", said=said), AUTO)
        self.input.insertSeparator(self.input.count())
        for kind, pick in (("display", lambda s: not s["log"]), ("log", lambda s: s["log"])):
            for s in info["spaces"]:
                if pick(s):
                    self.input.addItem(s["label"], s["id"])
            self.input.insertSeparator(self.input.count())
        for name in info["luts"]:
            self.input.addItem(f"LUT {name}", "lut:" + name)
        self.input.addItem(TX.tr("Choose a LUT file…"), CHOOSE)
        now = info["input"]
        mixed = n > 1 and any(engine.clip_colour(c)["input"] != now for c in clips[1:])
        self.input.setCurrentIndex(max(0, self.input.findData(now)))
        self.input.activated.connect(self.chosen)
        form.addRow(TX.tr("Recorded as"), self.input)
        # What a LUT gives: asked of one chosen, kept beside it in the library.
        self.said = {name: (said_of or {}).get("gives") or "rec709" for name, said_of in ((n, (info.get("lut_purposes") or {}).get(n)) for n in info["luts"])}
        self.gives = QtWidgets.QComboBox()
        for key, label in GIVES:
            self.gives.addItem(label, key)
        self.gives.setToolTip(TX.tr("The picture this LUT makes of the camera's: Rec. 709, as most camera LUTs do, or ACEScct, for an ACES project"))
        self.gives_label = QtWidgets.QLabel(TX.tr("The LUT gives"))
        form.addRow(self.gives_label, self.gives)
        self.show_gives()
        # In an ACES project a camera LUT's picture has lost what the LUT clipped.
        clipped = next((r.get("colour_note") for r in engine.clips([clips[0]]) if r.get("colour_note")), "")
        self.note = QtWidgets.QLabel(TX.tr("The clips chosen are set differently now: OK sets them all to this.") if mixed else
                                     clipped or TX.tr("Converted to the sequence's working color wherever it is cut in."))
        self.note.setWordWrap(True)
        form.addRow(self.note)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def show_gives(self):
        """The row for what a LUT gives: there for a LUT, saying what is kept of it."""
        data = self.input.currentData() or ""
        lut = data == CHOOSE or data.startswith("lut:")
        self.gives.setVisible(lut)
        self.gives_label.setVisible(lut)
        if data.startswith("lut:"):
            self.gives.setCurrentIndex(max(0, self.gives.findData(self.said.get(data[4:], "rec709"))))

    def chosen(self, _index):
        self.show_gives()
        if self.input.currentData() != CHOOSE:
            self.lut_file = None
            return
        from . import choosers as CH
        path = CH.file(getattr(self, "shell", None), TX.tr("A LUT file"), None, TX.tr("LUTs (*.cube *.3dl);;All files (*)"), over=self)
        if not path:
            self.input.setCurrentIndex(0)
            return
        self.lut_file = path
        self.input.setItemText(self.input.currentIndex(), TX.tr("LUT {file} (copied into the library)", file=path.rsplit("/", 1)[-1]))

    def value(self):
        """What to set: a space's id, "lut:NAME", "auto"; or ("file", path) to copy in."""
        if self.input.currentData() == CHOOSE:
            return ("file", self.lut_file) if self.lut_file else None
        return self.input.currentData()

    def lut_gives(self):
        """What the LUT chosen is said to give, if that is to be kept: a file's always, a
        LUT in the library's when it was changed here. None: nothing to keep."""
        data = self.input.currentData() or ""
        gives = self.gives.currentData()
        if data == CHOOSE or (data.startswith("lut:") and gives != self.said.get(data[4:], "rec709")):
            return gives
        return None


def clips_here(ctx):
    """The clips to set: the bin's chosen ones, the timeline's chosen items' clips, else
    the source monitor's clip."""
    sh = ctx.shell
    h = sh.widgets.get(sh.focused) if sh.focused else None
    kind = h.panel["kind"] if h is not None else ""
    inst = getattr(h, "instance", None)
    if kind == "bin" and inst is not None:
        clips = [i for i in inst.chosen() if inst.by_id.get(i, {}).get("kind") == "editbrain.clip"]
        if clips:
            return clips
    if kind == "timeline" and inst is not None:
        clips = [it["source"]["Clip"]["clip"] for it in inst.chosen_items() if "Clip" in it.get("source", {})]
        if clips:
            return sorted(set(clips))
    src = ctx.monitor("source")
    if src is not None and src.clip:
        return [src.clip]
    raise RuntimeError(TX.tr("choose clips in a bin, or items in the timeline"))


@action("clip.colour", "Input color…")
def set_colour(ctx, clips=None, input=None, gives=None):
    """What the chosen clips' pictures were recorded as (`clips`, else the bin's chosen
    clips, the timeline's chosen items' clips or the source monitor's clip): `input` a
    color space's id, "lut:NAME" of a LUT in the library, a LUT file's path to copy in,
    or "auto"; none asks with the Input color box. `gives` says what picture a LUT
    gives, "rec709" or "acescct", kept with it. One undo step."""
    e = ctx.engine
    clips = [int(c) for c in clips] if clips else clips_here(ctx)
    if input is None:
        d = ColourDialog(e, clips)
        if not d.exec():
            return None
        input = d.value()
        if input is None:
            return None
        gives = d.lut_gives()
    elif ("/" in input or os.sep in input) and not input.startswith("lut:"):  # a file's path, on either system
        input = ("file", input)
    if isinstance(input, tuple):
        info = e.set_clip_colour(clips, lut_file=input[1], gives=gives or "")
    else:
        info = e.set_clip_colour(clips, input, gives=gives or "")
    label = next((s["label"] for s in info["spaces"] if s["id"] == info["plays"]), info["plays"].replace("lut:", "LUT "))
    n = len(clips)
    ctx.shell.say(f"{n} clip{'s' if n != 1 else ''}: {'automatic, ' if info['input'] == AUTO else ''}{label}")
    return info
