"""Many clips' input color at once: Camera LUTs back to Automatic… and Clips with no
named color…, in Clip ▸ Input color (docs/aces.md).

A clip set to a camera LUT plays as that LUT's Rec. 709 picture; in an ACES project its
camera's own color space keeps what the LUT clips. The first box sets such clips back to
Automatic where the file names a log curve, and lists the rest (Automatic would take
them as Rec. 709) by camera to be given a color space by hand. The second box is that
list alone, for every clip whose file names no curve and that has nothing set. Each box
is one undo step (SetClipColour)."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from .actions import action

NO_CAMERA = TX.tr_later("No camera named")
# Words in a camera's make, and the start of its log curves' ids, offered first.
MAKERS = (("sony", "slog"), ("arri", "logc"), ("canon", "clog"), ("panasonic", "vlog"), ("red", "log3g10"), ("blackmagic", "bmd"),
          ("fuji", "flog"), ("nikon", "nlog"), ("dji", "dlog"), ("apple", "applelog"), ("gopro", "protune"))


def rows_of(engine, clips=None):
    """What each clip with a picture says of its color: [{"id", "name", "camera",
    "input", "detected", "named" (its file names a log or HDR curve)}], and the color
    spaces there are. `clips`: those alone; none: every clip of the project."""
    info = engine.clips(list(clips) if clips else ())
    with_picture = [r for r in info if r.get("colour_detected")]
    if not with_picture:
        return [], []
    spaces = engine.clip_colour(with_picture[0]["id"])["spaces"]
    curve = {s["id"] for s in spaces if s["log"] or s["hdr"]}
    names = {o["id"]: o["props"].get("editbrain.name", "") for o in engine.objects(["editbrain.clip"], [r["id"] for r in with_picture] if clips else ())}
    return [{"id": r["id"], "name": names.get(r["id"], str(r["id"])), "camera": r.get("camera") or NO_CAMERA, "input": r.get("colour", "auto"),
             "detected": r["colour_detected"], "named": r["colour_detected"] in curve} for r in with_picture], spaces


def spaces_for(camera, spaces):
    """The spaces to offer a camera's clips: its maker's log curves first, then the rest."""
    low = camera.lower()
    starts = [s for word, s in MAKERS if word in low]
    first = [s for s in spaces if s["log"] and any(s["id"].startswith(p) for p in starts)]
    return first + [s for s in spaces if s not in first]


class ListDialog(QtWidgets.QDialog):
    """Clips to set, ticked: `auto` (back to Automatic: their files name a log curve)
    and `by_hand` (by camera, each given a color space with Set color space…)."""

    def __init__(self, title, text, auto, by_hand, spaces, parent=None):
        super().__init__(parent or QtWidgets.QApplication.activeWindow())
        self.setWindowTitle(title)
        self.resize(640, 520)
        self.spaces, self.labels = spaces, {s["id"]: s["label"] for s in spaces}
        self.given = {}  # clip id: the space it will be set to
        lay = QtWidgets.QVBoxLayout(self)
        said = QtWidgets.QLabel(text)
        said.setWordWrap(True)
        lay.addWidget(said)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels([TX.tr("Clip"), TX.tr("Now"), TX.tr("Will be")])
        self.tree.setColumnWidth(0, 280)
        self.tree.setColumnWidth(1, 150)
        lay.addWidget(self.tree, 1)
        tick = QtCore.Qt.ItemFlag.ItemIsUserCheckable | QtCore.Qt.ItemFlag.ItemIsAutoTristate
        self.auto_items, self.hand_items = [], []
        if auto:
            top = QtWidgets.QTreeWidgetItem(self.tree, [TX.tr("Back to Automatic: the file names its curve ({n})", n=len(auto)), "", ""])
            top.setFlags(top.flags() | tick)
            for r in auto:
                it = QtWidgets.QTreeWidgetItem(top, [r["name"], self.now(r), TX.tr("Automatic: {space}", space=self.labels.get(r["detected"], r["detected"]))])
                it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, QtCore.Qt.CheckState.Checked)
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, r)
                self.auto_items.append(it)
            top.setExpanded(len(auto) <= 12)
        cameras = {}
        for r in by_hand:
            cameras.setdefault(r["camera"], []).append(r)
        for camera in sorted(cameras, key=lambda c: (c == NO_CAMERA, c.lower())):
            top = QtWidgets.QTreeWidgetItem(self.tree, [f"{TX.tr(camera) if camera == NO_CAMERA else camera} ({len(cameras[camera])})", "", ""])
            top.setFlags(top.flags() | tick)
            for r in cameras[camera]:
                it = QtWidgets.QTreeWidgetItem(top, [r["name"], self.now(r), ""])
                it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
                it.setData(0, QtCore.Qt.ItemDataRole.UserRole, r)
                self.hand_items.append(it)
            top.setExpanded(len(cameras[camera]) <= 12)
        row = QtWidgets.QHBoxLayout()
        self.set_b = QtWidgets.QPushButton(TX.tr("Set color space…"))
        self.set_b.setToolTip(TX.tr("Give the ticked clips that have no curve named a color space"))
        self.set_b.clicked.connect(self.choose_space)
        self.set_b.setEnabled(bool(self.hand_items))
        row.addWidget(self.set_b)
        row.addStretch(1)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        lay.addLayout(row)

    def now(self, r):
        return TX.tr("Automatic") if r["input"] == "auto" else r["input"].replace("lut:", "LUT ") if r["input"].startswith("lut:") else self.labels.get(r["input"], r["input"])

    def ticked(self, items):
        return [it for it in items if it.checkState(0) == QtCore.Qt.CheckState.Checked]

    def choose_space(self):
        chosen = self.ticked(self.hand_items)
        if not chosen:
            QtWidgets.QToolTip.showText(self.set_b.mapToGlobal(QtCore.QPoint(0, self.set_b.height())), TX.tr("Tick the clips, or a camera's row, first"))
            return
        cameras = {it.data(0, QtCore.Qt.ItemDataRole.UserRole)["camera"] for it in chosen}
        offered = spaces_for(next(iter(cameras)) if len(cameras) == 1 else "", self.spaces)
        menu = QtWidgets.QMenu(self)
        for s in offered:
            menu.addAction(s["label"]).setData(s["id"])
        got = menu.exec(self.set_b.mapToGlobal(QtCore.QPoint(0, self.set_b.height())))
        if got is not None:
            self.give([it.data(0, QtCore.Qt.ItemDataRole.UserRole)["id"] for it in chosen], got.data())

    def give(self, clips, space):
        """Clips `clips` will be set to `space` on OK."""
        for it in self.hand_items:
            r = it.data(0, QtCore.Qt.ItemDataRole.UserRole)
            if r["id"] in clips:
                self.given[r["id"]] = space
                it.setText(2, self.labels.get(space, space))

    def value(self):
        """What OK sets: {"auto": [clip ids], "spaces": {space id: [clip ids]}}."""
        spaces = {}
        for clip, space in self.given.items():
            spaces.setdefault(space, []).append(clip)
        return {"auto": [it.data(0, QtCore.Qt.ItemDataRole.UserRole)["id"] for it in self.ticked(self.auto_items)], "spaces": spaces}


def apply(engine, changes, label):
    """Set what a box gave, as one undo step; how many clips were set."""
    sets = ([("auto", changes.get("auto") or [])] if changes.get("auto") else []) + [(s, c) for s, c in (changes.get("spaces") or {}).items() if c]
    if not sets:
        return 0
    engine.set_clip_colour([int(c) for c in sets[0][1]], sets[0][0], label=label, also=[(clips, space) for space, clips in sets[1:]])
    return sum(len(c) for _, c in sets)


def chosen_in_bin(ctx):
    """The clips chosen in the bin in front, if any: else None, for every clip."""
    sh = ctx.shell
    h = sh.widgets.get(sh.focused) if sh.focused else None
    inst = getattr(h, "instance", None)
    if h is not None and h.panel["kind"] == "bin" and inst is not None:
        clips = [i for i in inst.chosen() if inst.by_id.get(i, {}).get("kind") == "editbrain.clip"]
        return clips or None
    return None


def _run(ctx, title, text, pick, clips, changes, label, none):
    rows, spaces = rows_of(ctx.engine, clips if clips else chosen_in_bin(ctx))
    auto, by_hand = pick(rows)
    if changes is None:
        if not auto and not by_hand:
            ctx.shell.say(none)
            return 0
        d = ListDialog(title, text, auto, by_hand, spaces)
        if not d.exec():
            return 0
        changes = d.value()
    # Only clips the box could have listed are set, whatever is asked.
    listed = {r["id"] for r in auto + by_hand}
    changes = {"auto": [c for c in changes.get("auto") or [] if int(c) in {r["id"] for r in auto}],
               "spaces": {s: [c for c in cs if int(c) in listed] for s, cs in (changes.get("spaces") or {}).items()}}
    n = apply(ctx.engine, changes, label)
    ctx.shell.say(TX.trn("{n} clip set", "{n} clips set", n) if n else TX.tr("Nothing set"))
    return n


@action("clip.camera_luts_auto", "Camera LUTs back to Automatic…")
def camera_luts_auto(ctx, clips=None, changes=None):
    """Clips set to a camera LUT (the chosen clips of the bin in front, else every clip
    of the project; or `clips`) set back to Automatic where the file names a log curve,
    and the rest listed by camera to be given a color space. The LUT files stay in the
    library. `changes` ({"auto": [clips], "spaces": {space: [clips]}}) sets without
    asking. One undo step; returns how many were set."""
    def pick(rows):
        luts = [r for r in rows if r["input"].startswith("lut:")]
        return [r for r in luts if r["named"]], [r for r in luts if not r["named"]]

    return _run(ctx, TX.tr("Camera LUTs back to Automatic"),
                TX.tr("These clips are set to a camera LUT. Those whose file names a log curve are ticked: Automatic converts them from that curve, and in an ACES "
                      "project keeps the highlights the LUT clips. Those below name no curve, so Automatic would take them as Rec. 709: tick them, or a camera's row, "
                      "and give them a color space. The LUT files stay in the library."),
                pick, clips, changes, TX.tr("camera LUTs to automatic"), TX.tr("No clip here is set to a camera LUT"))


@action("clip.no_named_colour", "Clips with no named color…")
def no_named_colour(ctx, clips=None, changes=None):
    """Clips whose file names no log or HDR curve and that have nothing set (the chosen
    clips of the bin in front, else every clip of the project; or `clips`), listed by
    camera to be given a color space: they play as Rec. 709 until told. `changes`
    ({"spaces": {space: [clips]}}) sets without asking. One undo step; returns how
    many were set."""
    def pick(rows):
        return [], [r for r in rows if r["input"] == "auto" and not r["named"]]

    return _run(ctx, TX.tr("Clips with no named color"),
                TX.tr("These clips' files name no log or HDR curve, and nothing is set for them: they play as Rec. 709. If a camera recorded them in a log curve, "
                      "tick them, or the camera's row, and give them its color space."),
                pick, clips, changes, TX.tr("color space"), TX.tr("Every clip here names its color, or has one set"))
