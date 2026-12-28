"""The dialog for a sequence's name and format: a new sequence's, or the record
monitor's (Sequence settings). The engine's presets (GetSequencePresets) and their
rates, or a size of one's own; how media of another size is placed; the color it is
composited and rendered in. The rate is fixed once the sequence has items."""

from fractions import Fraction

from PySide6 import QtWidgets

from editbrain import text as TX
from .actions import fps

CUSTOM = TX.tr_later("Custom")
FITS = {"fit": TX.tr_later("Fit inside, bars round it"), "fill": TX.tr_later("Fill, cropping the overflow"), "1:1": TX.tr_later("1:1, pixel for pixel")}
COLORS = {"rec709": TX.tr_later("Rec. 709"), "rec2100-pq": TX.tr_later("HDR: Rec. 2100 PQ"), "rec2100-hlg": TX.tr_later("HDR: Rec. 2100 HLG")}
DEFAULT = ((1920, 1080), (24000, 1001))


class FormatDialog(QtWidgets.QDialog):
    def __init__(self, engine, title, name, size=None, rate=None, fit="fit", rate_fixed=False, parent=None, color="rec709"):
        super().__init__(parent or QtWidgets.QApplication.activeWindow())
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.presets = engine.sequence_presets()
        self.all_rates = sorted({tuple(r) for p in self.presets for r in p["rates"]}, key=lambda r: Fraction(*r))
        size = tuple(size) if size else DEFAULT[0]
        rate = tuple(rate) if rate else DEFAULT[1]
        self.rate_fixed = rate_fixed

        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(name)
        self.name.selectAll()
        form.addRow(TX.tr("Name"), self.name)
        self.preset = QtWidgets.QComboBox()
        for p in self.presets:
            self.preset.addItem(f"{p['name']}  {p['size'][0]}×{p['size'][1]}", p["name"])
        self.preset.addItem(TX.tr(CUSTOM), CUSTOM)
        form.addRow(TX.tr("Format"), self.preset)
        sizes = QtWidgets.QHBoxLayout()
        self.width, self.height = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for b in (self.width, self.height):
            b.setRange(2, 16384)
            b.setSingleStep(2)
        sizes.addWidget(self.width)
        sizes.addWidget(QtWidgets.QLabel("×"))
        sizes.addWidget(self.height)
        sizes.addStretch(1)
        form.addRow(TX.tr("Size"), sizes)
        self.rate = QtWidgets.QComboBox()
        form.addRow(TX.tr("Frame rate"), self.rate)
        if rate_fixed:
            self.rate.setToolTip(TX.tr("The sequence has items: its rate changes only while it is empty"))
        self.fit = QtWidgets.QComboBox()
        for k, label in FITS.items():
            self.fit.addItem(TX.tr(label), k)
        self.fit.setCurrentIndex(max(0, self.fit.findData(fit)))
        form.addRow(TX.tr("Other sizes"), self.fit)
        self.color = QtWidgets.QComboBox()
        for k, label in COLORS.items():
            self.color.addItem(TX.tr(label), k)
        self.color.setCurrentIndex(max(0, self.color.findData(color)))
        self.color.setToolTip(TX.tr("What the sequence is composited and rendered in. HDR keeps HDR footage's range; on an ordinary screen the monitors show it tone mapped"))
        form.addRow(TX.tr("Color"), self.color)
        self.problem = QtWidgets.QLabel()
        self.problem.setWordWrap(True)
        form.addRow(self.problem)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        form.addRow(buttons)

        match = next((p["name"] for p in self.presets if tuple(p["size"]) == size), CUSTOM)
        self.width.setValue(size[0])
        self.height.setValue(size[1])
        self.preset.currentIndexChanged.connect(self.preset_chosen)
        self.width.valueChanged.connect(self.check)
        self.height.valueChanged.connect(self.check)
        self.name.textChanged.connect(self.check)
        self.preset.setCurrentIndex(self.preset.findData(match))
        self.preset_chosen(rate)

    def preset_chosen(self, keep=None):
        """A preset's size and rates; the rate chosen stays if the preset has it, else
        the preset's usual one. (From the signal, `keep` is the index: not a rate.)"""
        keep = tuple(keep) if isinstance(keep, (tuple, list)) else self.chosen_rate()
        name = self.preset.currentData()
        p = next((p for p in self.presets if p["name"] == name), None)
        if p is not None:
            self.width.setValue(p["size"][0])
            self.height.setValue(p["size"][1])
        for b in (self.width, self.height):
            b.setEnabled(p is None)
        rates = [tuple(r) for r in p["rates"]] if p else list(self.all_rates)
        if keep and keep not in rates and (self.rate_fixed or p is None):
            rates.append(keep)
        self.rate.blockSignals(True)
        self.rate.clear()
        self.rates = rates  # by index: Qt keeps a tuple as item data in a form findData cannot match
        for r in rates:
            self.rate.addItem(f"{fps(r)} fps")
        want = keep if keep in rates else tuple(p["rate"]) if p else rates[0]
        self.rate.setCurrentIndex(rates.index(want))
        self.rate.blockSignals(False)
        self.rate.setEnabled(not self.rate_fixed)
        self.check()

    def chosen_rate(self):
        i = self.rate.currentIndex()
        return self.rates[i] if 0 <= i < len(getattr(self, "rates", [])) else None

    def check(self):
        w, h = self.width.value(), self.height.value()
        bad = TX.tr("The size is whole pairs of pixels: even on both sides.") if w % 2 or h % 2 else ""
        self.problem.setText(bad)
        self.problem.setVisible(bool(bad))
        self.ok.setEnabled(not bad and bool(self.name.text().strip()))

    def values(self):
        """(name, (w, h), (num, den), fit)."""
        return self.name.text().strip(), (self.width.value(), self.height.value()), self.chosen_rate(), self.fit.currentData()

    def chosen_color(self):
        return self.color.currentData()
