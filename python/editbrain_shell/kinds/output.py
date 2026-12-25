"""The Output panel: render the record monitor's sequence through a preset, and follow the
render queue. A tab beside Bins (File ▸ Output…, Ctrl+M).

Top, the sequence and its range: between the marks when both are set, else the whole
(or the whole, chosen); and its tracks: every track as cut, or as muted and soloed
(leaving out what playback leaves out). Left, the presets: Masters, Uploads (each platform's size and
bitrate) and Mine. Right, the chosen preset's settings: its size (the preset's, the
sequence's, half or one's own), how a frame of another shape is reframed (crop with an
offset, fit, or fit over a blurred fill: shown only when the shape differs), the file
name (the sequence's and the preset's until another is typed over it) and the output
folder, and any platform limit the render would pass (said, never refused). Render
(Enter) runs output.render; Ctrl+Shift+M renders again as last time from anywhere.

Below, the queue: Background (lowest priority, held while the picture moves) or Take
over (full speed), each job's progress and time left; Delete cancels the one chosen
(in the presets, Delete removes one of one's own). A finished render's clip is put in
the project's Renders bin; Show opens its folder."""

import json
import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import output as O

PRESET = QtCore.Qt.ItemDataRole.UserRole
JOB = QtCore.Qt.ItemDataRole.UserRole
SIZES = [("preset", TX.tr_later("The preset's")), ("sequence", TX.tr_later("The sequence's")), ("half", TX.tr_later("Half")), ("own", TX.tr_later("My own"))]
REFRAMES = [("crop", TX.tr_later("Crop to fill")), ("fit", TX.tr_later("Fit, black bars")), ("blur", TX.tr_later("Fit over a blurred fill"))]


def bar(done, width=12):
    n = int(round(done * width))
    return "█" * n + "░" * (width - n)


@registry.panel("output", "Output")
class Output(registry.Panel):

    scrolls = True
    keys = {"enter": "output.render_chosen", "numenter": "output.render_chosen", "delete": "output.delete_chosen"}

    def build(self):
        self.presets_by_name = {}
        self.seq = None  # sequence_info of the record monitor's sequence
        self.output_folder = ""
        self.built = False  # widgets made: changed() has everything
        self.default_name = ""  # the file name a render gets with none typed, as the box shows it
        self.name_ext = ""  # the chosen preset's extension
        self.following = True  # the box holds the default, and follows the sequence and the preset
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(6, 6, 6, 6)

        top = QtWidgets.QHBoxLayout()
        self.seq_label = QtWidgets.QLabel()
        top.addWidget(self.seq_label, 1)
        self.range = QtWidgets.QComboBox()
        self.range.addItem(TX.tr("Marks, else whole"), "auto")
        self.range.addItem(TX.tr("Whole sequence"), "whole")
        self.range.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.range.currentIndexChanged.connect(self.changed)
        top.addWidget(self.range)
        self.tracks = QtWidgets.QComboBox(toolTip=TX.tr("Every track as cut, or leaving out the muted tracks and those a solo leaves out, as you hear it"))
        self.tracks.addItem(TX.tr("Every track"), "all")
        self.tracks.addItem(TX.tr("As muted and soloed"), "as_heard")
        self.tracks.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.tracks.currentIndexChanged.connect(self.changed)
        top.addWidget(self.tracks)
        lay.addLayout(top)

        split = QtWidgets.QHBoxLayout()
        self.presets = QtWidgets.QTreeWidget()
        self.presets.setHeaderHidden(True)
        self.presets.setRootIsDecorated(False)
        self.presets.setUniformRowHeights(True)
        self.presets.currentItemChanged.connect(lambda *_: self.changed())
        self.presets.itemDoubleClicked.connect(lambda it, _c: it.data(0, PRESET) and self.render_chosen())
        split.addWidget(self.presets, 2)

        form = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(form)
        f.setContentsMargins(6, 0, 0, 0)
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        f.addRow(self.what)
        self.size = QtWidgets.QComboBox()
        self.size.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        for k, t in SIZES:
            self.size.addItem(TX.tr(t), k)
        self.size.currentIndexChanged.connect(self.changed)
        self.own_w, self.own_h = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for s in (self.own_w, self.own_h):
            s.setRange(2, 16384)
            s.setSingleStep(2)
            s.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
            s.valueChanged.connect(self.changed)
        self.own_w.setValue(1920)
        self.own_h.setValue(1080)
        sz = QtWidgets.QHBoxLayout()
        sz.addWidget(self.size, 1)
        sz.addWidget(self.own_w)
        sz.addWidget(QtWidgets.QLabel("×"))
        sz.addWidget(self.own_h)
        self.size_row = QtWidgets.QWidget()
        self.size_row.setLayout(sz)
        sz.setContentsMargins(0, 0, 0, 0)
        f.addRow(TX.tr("Size"), self.size_row)
        self.reframe = QtWidgets.QComboBox()
        self.reframe.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        for k, t in REFRAMES:
            self.reframe.addItem(TX.tr(t), k)
        self.reframe.currentIndexChanged.connect(self.changed)
        self.offset = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.offset.setRange(-100, 100)
        self.offset.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.offset.setToolTip(TX.tr("Where the crop sits: left or top, center, right or bottom"))
        self.offset.valueChanged.connect(self.changed)
        rf = QtWidgets.QHBoxLayout()
        rf.setContentsMargins(0, 0, 0, 0)
        rf.addWidget(self.reframe, 1)
        rf.addWidget(self.offset, 1)
        self.reframe_row = QtWidgets.QWidget()
        self.reframe_row.setLayout(rf)
        f.addRow(TX.tr("Reframe"), self.reframe_row)
        self.reframe_label = f.labelForField(self.reframe_row)
        # Captions: left out, burned in, or an
        # SCC beside the file; which caption track.
        cap = QtWidgets.QHBoxLayout()
        cap.setContentsMargins(0, 0, 0, 0)
        self.captions = H.tag(CT.Segmented(self.ctx, [("none", TX.tr("None")), ("burn", TX.tr("Burn in")), ("beside", TX.tr("Beside it"))], "none",
                                           on_change=lambda _k: self.changed()), "output.render")
        self.captions.setToolTip(TX.tr("Caption tracks are left out unless burned onto the picture, or written beside the file as SCC"))
        cap.addWidget(self.captions)
        self.caption_track = CT.Button(self.ctx, "", key=False, on_click=self.caption_menu)
        self.caption_track.value = ""
        cap.addWidget(self.caption_track)
        cap.addStretch(1)
        self.captions_row = QtWidgets.QWidget()
        self.captions_row.setLayout(cap)
        f.addRow(TX.tr("Captions"), self.captions_row)
        self.captions_label = f.labelForField(self.captions_row)
        # The file name: the default as text, to be typed over. It follows the sequence
        # and the preset until it is changed, and again once it is emptied or rendered.
        self.name = H.tag(QtWidgets.QLineEdit(), "output.render")
        self.name.setToolTip(TX.tr("The file the render makes, in the output folder. Type over it to name the render; emptied, it is named after the sequence and the preset again"))
        # Clicked to type in: the keys go to the presets when the panel is shown.
        self.name.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.name.returnPressed.connect(self.render_chosen)
        self.name.textChanged.connect(self.name_changed)
        self.name.editingFinished.connect(self.name_done)
        f.addRow(TX.tr("File name"), self.name)
        fold = QtWidgets.QHBoxLayout()
        fold.setContentsMargins(0, 0, 0, 0)
        self.folder = QtWidgets.QLabel()
        self.folder.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        fold.addWidget(self.folder, 1)
        fb = QtWidgets.QPushButton("…")
        fb.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        fb.setToolTip(TX.tr("Choose the output folder"))
        fb.clicked.connect(self.choose_folder)
        fold.addWidget(fb)
        f.addRow(TX.tr("Folder"), fold)
        self.warn = QtWidgets.QLabel()
        self.warn.setWordWrap(True)
        f.addRow(self.warn)
        buttons = QtWidgets.QHBoxLayout()
        self.save_b = H.tag(QtWidgets.QPushButton(TX.tr("Save as my preset…")), "output.save_preset")
        self.save_b.clicked.connect(lambda: self.ctx.run("output.save_preset", **self.save_args()) or self.fill_presets())
        self.delete_b = H.tag(QtWidgets.QPushButton(TX.tr("Delete")), "output.delete_chosen")
        self.delete_b.clicked.connect(self.delete_preset)
        self.render_b = H.tag(QtWidgets.QPushButton(TX.tr("Render")), "output.render_chosen")
        self.render_b.setProperty("kind", "primary")  # the one primary (docs/design-guide.md)
        self.delete_b.setProperty("kind", "ghost")
        self.render_b.setDefault(True)
        self.render_b.clicked.connect(self.render_chosen)
        for b in (self.save_b, self.delete_b, self.render_b):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            buttons.addWidget(b)
        buttons.insertStretch(2, 1)
        f.addRow(buttons)
        split.addWidget(form, 3)
        lay.addLayout(split, 3)

        q = QtWidgets.QHBoxLayout()
        q.addWidget(QtWidgets.QLabel(TX.tr("Queue")))
        # Background / Take over: segmented (docs/design-guide.md).
        self.queue_mode = CT.Segmented(self.ctx, [("background", TX.tr("Background")), ("takeover", TX.tr("Take over"))], "background",
                                       on_change=lambda m: self.set_takeover(m == "takeover"))
        self.background, self.takeover = self.queue_mode.buttons["background"], self.queue_mode.buttons["takeover"]
        self.background.setToolTip(TX.tr("Lowest priority, held still while the picture moves"))
        self.takeover.setToolTip(TX.tr("Full speed, never held; editing goes on"))
        q.addWidget(self.queue_mode)
        q.addStretch(1)
        for text, fn, name in ((TX.tr("Cancel"), self.cancel_chosen, "output.cancel_render"), (TX.tr("Show"), self.show_chosen, "output.show_render"),
                               (TX.tr("Clear finished"), self.clear_finished, "output.clear_finished")):
            b = H.tag(QtWidgets.QPushButton(text), name)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(fn)
            q.addWidget(b)
        lay.addLayout(q)
        self.queue = QtWidgets.QTreeWidget()
        self.queue.setHeaderLabels([TX.tr("Render"), TX.tr("Progress"), TX.tr("Note")])
        self.queue.setRootIsDecorated(False)
        self.queue.setUniformRowHeights(True)
        self.queue.header().setStretchLastSection(True)
        self.queue.itemDoubleClicked.connect(lambda *_: self.show_chosen())
        self.queue.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue.customContextMenuRequested.connect(self.job_menu)
        self.presets.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.presets.customContextMenuRequested.connect(self.preset_menu)
        lay.addWidget(self.queue, 2)

        try:
            self.on_status(self.ctx.engine.status())
            last = O.last(self.ctx.engine)
        except Exception as ex:  # noqa: BLE001  (the engine gone: shown empty)
            self.ctx.say(f"output: {ex}")
            last = O.DEFAULTS
        self.seq = self.sequence_info()
        self.built = True
        self.apply(last)
        return root

    def focus(self):
        self.presets.setFocus()

    # What the panel shows.

    def fill_presets(self, choose=None):
        try:
            presets = self.ctx.engine.render_presets()
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("render presets: {problem}", problem=ex))
            return
        self.presets_by_name = {p["name"]: p for p in presets}
        choose = choose or (self.chosen_preset() or {}).get("name") or O.last(self.ctx.engine)["preset"]
        self.presets.blockSignals(True)
        self.presets.clear()
        pick = None
        bold = self.presets.font()
        bold.setBold(True)
        for group, ps in O.groups(presets):
            g = QtWidgets.QTreeWidgetItem([TX.tr(group)])
            g.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            g.setFont(0, bold)
            self.presets.addTopLevelItem(g)
            if not ps:
                none = QtWidgets.QTreeWidgetItem([TX.tr("   (none yet: Save as my preset…)") if group == "Mine" else "   (none)"])
                none.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
                self.presets.addTopLevelItem(none)
            for p in ps:
                it = QtWidgets.QTreeWidgetItem(["   " + p["name"]])
                it.setData(0, PRESET, p["name"])
                it.setToolTip(0, p.get("note", ""))
                self.presets.addTopLevelItem(it)
                if p["name"] == choose or pick is None and choose not in self.presets_by_name:
                    pick = it
        self.presets.blockSignals(False)
        if pick is not None:
            self.presets.setCurrentItem(pick)
        self.changed()

    def chosen_preset(self):
        it = self.presets.currentItem()
        return self.presets_by_name.get(it.data(0, PRESET)) if it is not None and it.data(0, PRESET) else None

    def sequence_info(self):
        seq = self.ctx.monitors["record"].sequence
        try:
            return O.sequence_info(self.ctx.engine, seq) if seq else None
        except Exception:  # noqa: BLE001  (closed, being opened)
            return None

    def follow_sequence(self):
        self.seq = self.sequence_info()
        self.reads_key = None  # what a render reads, asked again
        self.changed()

    def current(self):
        """The settings as the panel has them."""
        size = self.size.currentData()
        if size == "own":
            size = [self.own_w.value(), self.own_h.value()]
        p = self.chosen_preset()
        return {"preset": p["name"] if p else None, "size": size, "reframe": self.reframe.currentData(),
                "offset": self.offset.value() / 100, "range": self.range.currentData(),
                "tracks": self.tracks.currentData(), "captions": self.captions.value() or "none", "caption_track": self.caption_track.value}

    def caption_labels(self):
        """The record sequence's caption tracks' labels, the highest first."""
        from editbrain_shell import captions_ui as CU
        try:
            return [(t["label"], CU.track_title(t)) for t in CU.caption_tracks(self.ctx.engine, self.ctx.monitors["record"].sequence)]
        except Exception:  # noqa: BLE001
            return []

    def caption_menu(self):
        m = M.Menu(self.ctx, "output.preset", TX.tr("Caption track"), help="panel/output")
        labels = self.caption_labels()
        for label, title in labels:
            m.do(title, lambda label=label: (setattr(self.caption_track, "value", label), self.changed()), checked=label == self.caption_track.value)
        if not labels:
            m.none(TX.tr("No caption track in the sequence"))
        m.exec(self.caption_track.mapToGlobal(QtCore.QPoint(0, self.caption_track.height())))

    # The file name.

    def typed_name(self):
        """The name typed for the render; empty while the box holds the default, which the
        engine makes and numbers."""
        return "" if self.following else self.name.text()

    def set_name(self, text):
        """`text` into the box, as the panel's own doing."""
        self.name.blockSignals(True)
        self.name.setText(text)
        if not self.name.hasFocus():
            self.name.setCursorPosition(0)  # a long name shows from its start
        self.name.blockSignals(False)
        self.following = not text.strip() or text == self.default_name

    def name_changed(self, text):
        self.following = not text.strip() or text == self.default_name
        self.changed()

    def name_done(self):
        """Typing is over: a box left empty holds the default again."""
        if self.following and self.name.text() != self.default_name:
            self.set_name(self.default_name)

    def follow_name(self, p, seq):
        """The default name for this sequence and preset, into the box while it follows. A
        box emptied to type in stays empty (the default dim in it) until typing is over.
        A typed name ending in the last preset's extension takes this one's."""
        ext = p["ext"] if p else ""
        try:
            default = f"{self.ctx.engine.check_file_name(seq['name'] + ' ' + p['name'])['made']}.{ext}" if p and seq else ""
        except Exception:  # noqa: BLE001  (closed, being opened)
            default = ""
        was, self.default_name, self.name_ext = self.name_ext, default, ext
        self.name.setPlaceholderText(default)
        text = self.name.text()
        if self.following:
            if text != default and (text or not self.name.hasFocus()):
                self.set_name(default)
        elif was and ext and was != ext and text.strip().endswith("." + was):
            self.set_name(text.strip()[: -len(was)] + ext)

    def changed(self, *_):
        if not self.built:
            return
        p, seq = self.chosen_preset(), self.seq
        self.follow_name(p, seq)
        if seq is None:
            self.seq_label.setText(TX.tr("No sequence in the record monitor"))
        else:
            w = f"{seq['size'][0]}×{seq['size'][1]}" if seq["size"] else TX.tr("no size of its own")
            fps = seq["rate"][0] / seq["rate"][1]
            self.seq_label.setText(TX.tr("Sequence: {name}   {size}  {rate} fps", name=seq["name"], size=w, rate=f"{fps:.3f}".rstrip("0").rstrip(".")))
        labels = self.caption_labels() if self.built else []
        if labels and self.caption_track.value not in dict(labels):
            self.caption_track.value = labels[0][0]
        self.caption_track.setText((dict(labels).get(self.caption_track.value) or TX.tr("No caption track")) + "  ▾")
        self.caption_track.setVisible(self.captions.value() != "none")
        self.captions_row.setVisible(bool(labels))
        if self.captions_label is not None:
            self.captions_label.setVisible(bool(labels))
        self.delete_b.setEnabled(bool(p and not p["builtin"]))
        self.save_b.setEnabled(p is not None)
        self.render_b.setEnabled(bool(p and seq))
        if p is None:
            self.what.setText(TX.tr("Choose a preset"))
            return
        v = p.get("video")
        codec = (v["codec"] if v else TX.tr("no picture")) + ", " + p["audio"]["codec"] + (f" {p['audio']['bitrate']}" if p["audio"].get("bitrate") else "")
        self.what.setText(f"<b>{p['name']}</b>: {p.get('note', '')}<br>.{p['ext']}, {codec}")
        self.size_row.setVisible(bool(v))
        own = self.size.currentData() == "own"
        self.own_w.setVisible(own)
        self.own_h.setVisible(own)
        if seq is None:
            self.reframe_row.setVisible(False)
            self.warn.setText("")
            return
        labels = {"preset": TX.tr("The preset's {size}", size=f"{p['size'][0]}×{p['size'][1]}") if p.get("size") else TX.tr("The preset's (the sequence's)"),
                  "sequence": TX.tr("The sequence's {size}", size=f"{seq['size'][0]}×{seq['size'][1]}") if seq["size"] else TX.tr("The sequence's"),
                  "half": TX.tr("Half {size}", size=f"{O.even(seq['size'][0] / 2)}×{O.even(seq['size'][1] / 2)}") if seq["size"] else TX.tr("Half"), "own": TX.tr("My own")}
        for i, (k, _t) in enumerate(SIZES):
            self.size.setItemText(i, labels[k])
        typed = self.typed_name().strip()
        why = self.ctx.engine.check_file_name(typed)["refused"] if typed else ""
        if why:
            self.warn.setText(f"⚠ {why[:1].upper() + why[1:]}.")
            return
        try:
            pl = O.plan(seq, p, self.current(), self.typed_name(), self.output_folder)
        except Exception as ex:  # noqa: BLE001
            self.warn.setText(f"⚠ {ex}")
            return
        self.reframe_row.setVisible(pl["reshape"])
        if self.reframe_label is not None:
            self.reframe_label.setVisible(pl["reshape"])
        self.offset.setVisible(self.reframe.currentData() == "crop")
        num, den = seq["rate"]
        rng = "marks" if self.range.currentData() == "auto" and seq["marks"] else "whole"
        say = f"{O.clock(pl['frames'] * den / num)} ({'between the marks' if rng == 'marks' else 'the whole sequence'})"
        slow = self.slow_reads(seq, rng)
        self.warn.setText(say + "".join(f"<br>⚠ {w}" for w in pl["warnings"] + slow))

    def slow_reads(self, seq, rng):
        """A warning for each media location a render would read slower than real time
        (rendering reads originals), with the time reading it takes. Asked once for each
        sequence and range, and again when the sequence changes."""
        marks = seq["marks"] if rng == "marks" else None
        key = (seq["id"], tuple(marks) if marks else None)
        if getattr(self, "reads_key", None) != key:
            self.reads_key = key
            try:
                frame = 705_600_000 * seq["rate"][1] // seq["rate"][0]
                a, b = (marks[0] * frame, marks[1] * frame) if marks else (0, 0)
                self.reads = self.ctx.engine.render_reads(seq["id"], a, b)
            except Exception:  # noqa: BLE001  (closed, being opened)
                self.reads = None
        r = self.reads
        if not r:
            return []
        out = []
        for x in r["reads"]:
            if x["seconds"] > r["seconds"] > 0:
                out.append(TX.tr("Reading {size} GB from {where} at {speed} MB/s takes about {time}, slower than real time: rendering reads originals",
                                 size=f"{x['bytes'] / 1e9:.1f}", where=x["location"] or TX.tr("outside the media locations"), speed=f"{x['mb_s']:,.0f}", time=O.clock(x["seconds"])))
        return out

    def on_status(self, st):
        self.output_folder = st.output_folder
        self.folder.setText(st.output_folder)
        self.queue_mode.set_value("takeover" if st.render_takeover else "background")
        keep = self.chosen_job()
        self.queue.clear()
        pick = None
        for j in st.renders:
            if j.state in ("rendering", "held"):
                left = "  " + TX.tr("{time} left", time=O.clock(j.seconds_left)) if j.seconds_left else ""
                prog = f"{bar(j.done)}  {j.done * 100:.0f}%{left}" + ("  " + TX.tr("held while playing") if j.state == "held" else "")
            elif j.state == "done":
                prog = TX.tr("done in {time}", time=O.clock(j.seconds))
            else:
                prog = "canceled" if j.state == "cancelled" else j.state  # the state's name is the engine's; shown spelled as the rest is
            it = QtWidgets.QTreeWidgetItem([f"{j.sequence} · {j.preset}", prog, j.note])
            it.setData(0, JOB, j.id)
            it.setToolTip(0, j.path)
            self.queue.addTopLevelItem(it)
            if j.id == keep:
                pick = it
        if pick is not None:
            self.queue.setCurrentItem(pick)
        for c in (0, 1):
            self.queue.resizeColumnToContents(c)

    def on_event(self, event):
        if event.HasField("project"):
            self.reads_key = None  # an edit may change what a render reads
        if event.HasField("status"):
            self.on_status(event.status)
        elif event.HasField("transport") or event.HasField("project") and (event.project.reload or not event.project.updates_json):
            seq = self.ctx.monitors["record"].sequence
            if (self.seq or {}).get("id") != seq or event.HasField("project"):
                self.follow_sequence()
        elif event.HasField("view") and self.seq and event.view.target == self.seq["id"] and event.view.key.startswith("editbrain.mark_"):
            self.follow_sequence()
        elif event.HasField("project") and self.seq and self.renamed(event.project.updates_json):
            self.follow_sequence()

    def renamed(self, updates_json):
        """Whether these project updates set a property of the sequence itself (its name,
        which the default file name has)."""
        try:
            steps = json.loads(updates_json)
        except ValueError:
            return False
        return any(isinstance(ch, dict) and isinstance(ch.get("SetProp"), dict) and ch["SetProp"].get("target") == self.seq["id"]
                   for step in steps if isinstance(step, dict) for ch in step.get("changes") or [])

    # Doing.

    @registry.panel_action("output.render_chosen", "Render with the chosen preset")
    def render_chosen(self):
        """Render the record monitor's sequence with the preset and settings chosen here."""
        s = self.current()
        if not s["preset"]:
            self.ctx.tip(TX.tr("Choose a preset"), self.presets)
            return
        self.ctx.run("output.render", name=self.typed_name(), **s)
        self.set_name(self.default_name)  # the next render's name is the default again
        self.changed()

    @registry.panel_action("output.delete_chosen", "Cancel the chosen render, or delete the chosen preset of one's own")
    def delete_chosen(self):
        """In the queue, cancel the chosen render; in the presets, delete the chosen preset
        of one's own."""
        if self.presets.hasFocus():
            self.delete_preset()
        else:
            self.cancel_chosen()

    def delete_preset(self):
        p = self.chosen_preset()
        if p and not p["builtin"]:
            self.ctx.run("output.delete_preset", name=p["name"])
            self.fill_presets()

    def save_args(self):
        s = self.current()
        p = self.chosen_preset()
        size = s["size"] if isinstance(s["size"], list) else None
        if s["size"] in ("sequence", "half") and self.seq and self.seq["size"]:
            w, h = self.seq["size"]
            size = [w, h] if s["size"] == "sequence" else [O.even(w / 2), O.even(h / 2)]
        return {"preset": p["name"] if p else None, "size": size}

    def chosen_job(self):
        it = self.queue.currentItem()
        return it.data(0, JOB) if it is not None else None

    def job(self, id):
        return next((j for j in self.ctx.engine.status().renders if j.id == id), None)

    def more_menu(self, at):
        """⋯, and a right-click off the queue and the presets: render, and the queue's own."""
        m = M.Menu(self.ctx, "output.job", TX.tr("Output"), help="panel/output", thing={"job": None}, parent=self.ctx._host, own=True)
        m.command("output.render_chosen")
        m.command("output.save_preset")
        m.sep()
        m.command("output.clear_finished", TX.tr("Clear the finished renders"))
        m.exec(at)
        return True

    def job_menu(self, at):
        """A render's right-click (it chosen first): show, again, cancel; clear the finished."""
        it = self.queue.itemAt(at)
        if it is not None:
            self.queue.setCurrentItem(it)
        j = self.job(self.chosen_job()) if it is not None else None
        m = M.Menu(self.ctx, "output.job", TX.tr("Render · {name}", name=it.text(0)) if j else TX.tr("Renders"), help="panel/output", thing={"job": j.id if j else None},
                   parent=self.queue, own=True)
        if j is not None:
            m.command("output.show_render", TX.tr("Show the file"), why=None if j.state == "done" else TX.tr("not finished"))
            m.command("output.render_again", TX.tr("Render again as last time"))
            m.command("output.cancel_render", TX.tr("Cancel"), why=TX.tr("finished already") if j.state in ("done", "failed", "cancelled") else None)
            m.sep()
        m.command("output.clear_finished", TX.tr("Clear the finished"))
        m.exec(self.queue.viewport().mapToGlobal(at))

    def preset_menu(self, at):
        """A preset's right-click (it chosen first): render with it, save as one's own, delete."""
        it = self.presets.itemAt(at)
        if it is None or not it.data(0, PRESET):
            return self.ctx.panel_menu(self.presets.viewport().mapToGlobal(at))  # a heading, or below the last
        self.presets.setCurrentItem(it)
        p = self.chosen_preset()
        m = M.Menu(self.ctx, "output.preset", TX.tr("Preset · {name}", name=p["name"]), help="panel/output", thing={"preset": p["name"]}, parent=self.presets)
        m.command("output.render_chosen", TX.tr("Render with it"))
        m.command("output.save_preset", TX.tr("Save as my preset…"))
        m.command("output.delete_preset", TX.tr("Delete"), why=TX.tr("a built-in preset stays") if p["builtin"] else None, name=p["name"])
        m.exec(self.presets.viewport().mapToGlobal(at))

    @registry.panel_action("output.cancel_render", "Cancel the render chosen in the queue")
    def cancel_chosen(self):
        """Cancel the render chosen in the queue."""
        j = self.chosen_job()
        if j is None:
            self.ctx.tip(TX.tr("Choose a render in the queue"), self.queue)
            return
        try:
            self.ctx.engine.cancel_render(j)
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(str(ex), self.queue)

    @registry.panel_action("output.show_render", "Show the chosen render's file")
    def show_chosen(self):
        """Open the folder holding the render chosen in the queue."""
        j = self.job(self.chosen_job())
        if j is None:
            return
        where = j.path if os.path.exists(j.path) else os.path.dirname(j.path)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(where) if os.path.isfile(where) else where))

    @registry.panel_action("output.clear_finished", "Clear the finished renders from the queue")
    def clear_finished(self):
        """Take the finished, failed and canceled renders off the queue."""
        self.ctx.engine.clear_rendered()

    def set_takeover(self, on):
        self.ctx.engine.set_output(takeover=on)

    def choose_folder(self):
        from editbrain_shell import choosers as CH
        d = CH.folder(self.ctx._shell, TX.tr("Where renders go"), self.output_folder, over=self.folder)
        if d:
            self.ctx.engine.set_output(folder=d)

    def state(self):
        return {"settings": self.current(), "name": self.typed_name()}  # a typed name; the default is not kept

    def restore(self, s):
        st = s.get("settings") or {}
        self.apply(st)
        self.set_name(s.get("name", ""))
        self.changed()

    def apply(self, st):
        """Settings into the widgets: those last rendered with, or carried across a reload."""
        self.fill_presets(st.get("preset"))
        size = st.get("size", "preset")
        if isinstance(size, list):
            self.own_w.setValue(size[0])
            self.own_h.setValue(size[1])
            size = "own"
        for combo, value in ((self.size, size), (self.reframe, st.get("reframe", "crop")), (self.range, st.get("range", "auto")),
                             (self.tracks, st.get("tracks", "all"))):
            i = combo.findData(value)
            if i >= 0:
                combo.setCurrentIndex(i)
        self.offset.setValue(int(round(float(st.get("offset", 0)) * 100)))
        self.captions.set_value(st.get("captions", "none"))
        self.caption_track.value = st.get("caption_track", "")
        self.changed()
