"""Paper's gutter (docs/second-shells.md, Paper): between the source page and the cut
page, what an edit is: Picture and Sound (the record sequence's track selectors, so an
edit is picture, sound or both), then Insert and Overwrite (the source's marked stretch
into the cut), Take out and Lift (the chosen words out of it). Each button is the
command it names, with its key."""

from PySide6 import QtCore, QtWidgets

from editbrain import registry
from editbrain import text as TX

from ... import controls as C

KIND = "paper.gutter"
TRACKS_OFF = "timeline.tracks_off"  # the record sequence's view value the timeline keeps its selectors in


@registry.panel(KIND, "Edit")
class Gutter(registry.Panel):
    """Picture / Sound, Insert, Overwrite, Take out, Lift."""

    def build(self):
        ctx = self.ctx
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        m = int(ctx.theme.size("space_3"))
        v.setContentsMargins(m, m, m, m)
        v.setSpacing(int(ctx.theme.size("space_2")))
        self.what = C.Segmented(ctx, [("picture", TX.tr("Picture")), ("sound", TX.tr("Sound"))], {"picture", "sound"}, multi=True, on_change=self.set_what)
        self.what.setToolTip(TX.tr("What an edit takes: the record tracks of picture, of sound, or both (the timeline's track selectors)"))
        v.addWidget(self.what)
        v.addSpacing(int(ctx.theme.size("space_3")))
        for text, command in ((TX.tr("Insert"), "editbrain.splice_in"), (TX.tr("Overwrite"), "editbrain.overwrite")):
            v.addWidget(C.Button(ctx, text, command=command))
        v.addSpacing(int(ctx.theme.size("space_3")))
        for text, command in ((TX.tr("Take out"), "paper.take_out"), (TX.tr("Lift"), "paper.lift")):
            v.addWidget(C.Button(ctx, text, command=command))
        v.addStretch(1)
        self.seq = 0
        QtCore.QTimer.singleShot(0, self.sync)
        return w

    def tracks(self):
        try:
            return self.ctx.engine.timeline(self.seq).get("tracks") or [] if self.seq else []
        except Exception:  # noqa: BLE001
            return []

    def sync(self):
        """Picture and Sound as the record sequence's selectors are: on while any of that
        kind is on."""
        self.seq = self.ctx.monitors["record"].sequence or 0
        if not self.seq:
            return
        try:
            off = set((self.ctx.engine.view(self.seq).get(self.seq) or {}).get(TRACKS_OFF) or [])
        except Exception:  # noqa: BLE001
            return
        on = set()
        for t in self.tracks():
            if t["id"] not in off:
                on.add("picture" if t.get("kind") == "Video" else "sound" if t.get("kind") == "Audio" else "")
        self.what.set_value(on & {"picture", "sound"})

    def set_what(self, on):
        if not self.seq:
            return
        off = [t["id"] for t in self.tracks()
               if (t.get("kind") == "Video" and "picture" not in on) or (t.get("kind") == "Audio" and "sound" not in on)]
        self.ctx.engine.set_view(self.seq, TRACKS_OFF, sorted(off))

    def on_event(self, event):
        if event.HasField("view") and event.view.key == TRACKS_OFF:
            self.sync()
        elif event.HasField("transport") and (self.ctx.monitors["record"].sequence or 0) != self.seq:
            self.sync()
