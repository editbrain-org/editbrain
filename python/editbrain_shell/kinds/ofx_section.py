"""The Inspector's OpenFX section (docs/ofx.md): the item's OpenFX effects in the order
they are applied, each with its plugin's settings as rows made from what the plugin says
of them (a number with its range, a switch, a choice, text, a color or a pair of numbers).
Add effect… lists the plugins on this machine by the group each names. A plugin's effect
is in every render and shows in playback once the item is rendered: the section says
which, with Render now. The work is the engine's (SetOfx, GetOfx)."""

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M

SHOWN = ("double", "integer", "boolean", "choice", "string", "rgb", "rgba", "double2d", "double3d", "integer2d", "integer3d")


class OfxSection(QtWidgets.QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner, self.ctx = owner, owner.ctx
        self.item = 0
        self.data = {}
        self.plugins = {}  # id: the plugin, with its settings
        self.filling = False
        t = self.ctx.theme
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(int(t.size("space_1")))
        top = QtWidgets.QHBoxLayout()
        self.add_b = CT.Button(self.ctx, TX.tr("Add effect…"), on_click=self.choose, key=False)
        H.tag(self.add_b, "ofx.add")
        top.addWidget(self.add_b)
        top.addStretch(1)
        self.scan_b = CT.Button(self.ctx, TX.tr("Scan for plugins"), kind="ghost", command="ofx.scan", key=False)
        top.addWidget(self.scan_b)
        self.lay.addLayout(top)
        self.state = CT.Banner(self.ctx, TX.tr("Shows once rendered"), TX.tr("A plugin's effect is in every render and export. Playback shows it once this clip is rendered."), tone="info",
                               buttons=[(TX.tr("Render now"), "ofx.render", "secondary", False)])
        self.state.hide()
        self.lay.addWidget(self.state)
        self.note = CT.dim(QtWidgets.QLabel())
        self.note.setWordWrap(True)
        self.lay.addWidget(self.note)
        self.body = QtWidgets.QWidget()
        self.rows = QtWidgets.QVBoxLayout(self.body)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(int(t.size("space_1")))
        self.lay.addWidget(self.body)
        self.watch = QtCore.QTimer(interval=1000)
        self.watch.timeout.connect(self.poll)

    # What it shows.

    def show_item(self, items):
        self.item = items[0] if len(items) == 1 else 0
        self.refresh()

    def catalogue(self):
        if not self.plugins:
            try:
                self.plugins = {p["id"]: p for p in self.ctx.engine.ofx_plugins()["plugins"]}
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(TX.tr("OpenFX: {problem}", problem=ex))
        return self.plugins

    def effects(self):
        """The item's effects as SetOfx takes them."""
        return [{"plugin": e["plugin"], "values": dict(e.get("set") or {}), "off": bool(e.get("off"))} for e in self.data.get("effects") or []]

    def refresh(self):
        self.data = {}
        if self.item:
            try:
                self.data = self.ctx.engine.ofx(self.item)
            except Exception:  # noqa: BLE001  (not a picture item)
                self.data = {}
        self.fill()

    def fill(self):
        self.filling = True
        try:
            while self.rows.count():
                w = self.rows.takeAt(0).widget()
                if w is not None:
                    w.deleteLater()
            fx = self.data.get("effects") or []
            self.add_b.setEnabled(bool(self.item))
            self.note.setVisible(not fx)
            self.note.setText(TX.tr("Choose one picture clip.") if not self.item else TX.tr("No OpenFX effects on this clip."))
            waiting = bool(fx) and any(not e.get("off") for e in fx) and self.data.get("rendered") is False
            self.state.setVisible(waiting)
            (self.watch.start if waiting else self.watch.stop)()
            cat = self.catalogue() if fx else {}
            for n, e in enumerate(fx):
                self.rows.addWidget(self.effect_rows(n, e, cat.get(e["plugin"])))
        finally:
            self.filling = False

    def poll(self):
        """While its render is being made: once it is, the banner goes."""
        if not self.item or not self.isVisible():
            self.watch.stop()
            return
        try:
            if self.ctx.engine.ofx(self.item).get("rendered") is not False:
                self.refresh()
        except Exception:  # noqa: BLE001
            self.watch.stop()

    def effect_rows(self, n, e, plugin):
        t = self.ctx.theme
        box = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(box)
        lay.setContentsMargins(0, int(t.size("space_2")), 0, 0)
        lay.setSpacing(int(t.size("space_1")))
        head = QtWidgets.QHBoxLayout()
        name = CT.strong(QtWidgets.QLabel(e.get("label") or e["plugin"]))
        name.setToolTip(e["plugin"])
        head.addWidget(name)
        head.addStretch(1)
        on = CT.Toggle(self.ctx, "On", not e.get("off"), on_change=lambda v, n=n: self.change(n, off=not v))
        head.addWidget(on)
        up = CT.Button(self.ctx, TX.tr("Earlier"), kind="ghost", on_click=lambda n=n: self.move(n, -1), key=False)
        up.setEnabled(n > 0)
        up.setToolTip(TX.tr("Apply this effect before the one above it"))
        head.addWidget(up)
        head.addWidget(CT.Button(self.ctx, TX.tr("Remove"), kind="danger", on_click=lambda n=n: self.remove(n), key=False))
        lay.addLayout(head)
        if e.get("second"):
            # The plugin's own name for the input, and what editbrain gives it.
            under = CT.dim(QtWidgets.QLabel(TX.tr("Its second picture ({second}) is what lies under this clip.", second=e['second'])))
            under.setWordWrap(True)
            lay.addWidget(under)
        if e.get("problem"):
            lay.addWidget(CT.Banner(self.ctx, TX.tr("This effect is left out"), e["problem"], tone="warn"))
        hidden = 0
        for p in (plugin or {}).get("params") or []:
            if p["kind"] not in SHOWN or p.get("hidden"):
                hidden += p["kind"] in ("custom", "parametric", "pushbutton")
                continue
            w = self.setting(n, p, (e.get("values") or {}).get(p["name"], p.get("default")))
            if w is not None:
                w.setEnabled(bool(p.get("enabled", True)))
                if p.get("hint"):
                    w.setToolTip(p["hint"])
                H.tag(w, "panel/inspector")
                lay.addWidget(w)
        if hidden:
            more = CT.dim(QtWidgets.QLabel(TX.trn("{n} setting of a kind not shown here (set at the plugin's defaults)", "{n} settings of a kind not shown here (set at the plugin's defaults)", hidden)))
            more.setWordWrap(True)
            lay.addWidget(more)
        return box

    def setting(self, n, p, value):
        """One setting's row, from what the plugin says of it."""
        name, label, kind = p["name"], p.get("label") or p["name"], p["kind"]
        put = lambda v: self.change(n, values={name: v})  # noqa: E731
        if kind in ("double", "integer"):
            whole = kind == "integer"
            lo, hi = p.get("min"), p.get("max")
            ranged = lo is not None and hi is not None and hi > lo
            return CT.ParamRow(self.ctx, label, lo if ranged else -1e9, hi if ranged else 1e9, float(value or 0), p.get("default"), decimals=0 if whole else 3, slider=ranged,
                               on_change=lambda v, final: final and put(int(round(v)) if whole else round(float(v), 6)))
        row = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(self.ctx.theme.size("space_3")))
        lab = CT.dim(QtWidgets.QLabel(label))
        lab.setMinimumWidth(96)
        lay.addWidget(lab)
        if kind == "boolean":
            lay.addWidget(CT.Toggle(self.ctx, "", bool(value), on_change=lambda v: put(bool(v))))
            lay.addStretch(1)
        elif kind == "choice":
            box = QtWidgets.QComboBox()
            box.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
            box.addItems(p.get("choices") or [])
            box.setCurrentIndex(int(value or 0))
            box.activated.connect(lambda i: put(int(i)))
            lay.addWidget(box, 1)
        elif kind == "string":
            field = QtWidgets.QLineEdit(str(value or ""))
            field.editingFinished.connect(lambda f=field: f.text() != str(value or "") and put(f.text()))
            lay.addWidget(field, 1)
        else:  # a color or a few numbers: a number each
            vals = list(value or [0.0] * p["count"])
            whole = kind.startswith("integer")
            fields = []

            def changed(_v=None, _final=True):
                if _final:
                    put([int(round(f.value())) if whole else round(float(f.value()), 6) for f in fields])
            for k in range(p["count"]):
                f = CT.NumberField(self.ctx, float(vals[k]), None, None, 0 if whole else 3, on_change=changed, width=58)
                f.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
                fields.append(f)
                lay.addWidget(f)
            lay.addStretch(1)
        return row

    # Changing it.

    def put(self, effects, label):
        if self.filling or not self.item:
            return
        try:
            self.data = self.ctx.engine.set_ofx(self.item, effects, label=label)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(TX.tr("OpenFX: {problem}", problem=ex))
            self.refresh()
            return
        # Rows are made again only when the effects themselves change, not at each value.
        self.owner.show_folds(["ofx"])

    def change(self, n, values=None, off=None):
        fx = self.effects()
        if n >= len(fx):
            return
        if values:
            fx[n]["values"].update(values)
        if off is not None:
            fx[n]["off"] = bool(off)
        self.put(fx, TX.tr("OpenFX setting") if values else (TX.tr("OpenFX effect off") if off else TX.tr("OpenFX effect on")))
        self.fill_state()

    def fill_state(self):
        fx = self.data.get("effects") or []
        waiting = bool(fx) and any(not e.get("off") for e in fx) and self.data.get("rendered") is False
        self.state.setVisible(waiting)
        (self.watch.start if waiting else self.watch.stop)()

    def add(self, plugin):
        """Add plugin `plugin` (its identifier) after the item's other effects."""
        if not self.item:
            raise RuntimeError(TX.tr("Choose one picture clip to add an OpenFX effect to"))
        self.put(self.effects() + [{"plugin": plugin}], TX.tr("Add an OpenFX effect"))
        self.fill()

    def remove(self, n):
        fx = self.effects()
        if n < len(fx):
            del fx[n]
            self.put(fx, TX.tr("Remove an OpenFX effect"))
            self.fill()

    def move(self, n, by):
        fx = self.effects()
        if 0 <= n + by < len(fx):
            fx[n], fx[n + by] = fx[n + by], fx[n]
            self.put(fx, TX.tr("Reorder OpenFX effects"))
            self.fill()

    def choose(self):
        """Add effect…: the plugins on this machine, by the group each names; one the
        host cannot run is grayed, with why."""
        self.plugins = {}
        cat = self.catalogue()
        m = M.Menu(self.ctx, "ofx", TX.tr("OpenFX effects"), help="panel/inspector", parent=self.ctx._host, own=True)
        groups = {}
        for p in cat.values():
            if not p.get("generator"):
                groups.setdefault((p.get("group") or "Other").split("/")[0], []).append(p)
        if not groups:
            m.command("ofx.scan", TX.tr("No OpenFX plugins found: scan for them"))
        for g in sorted(groups, key=str.lower):
            sub = m.sub(g)
            for p in sorted(groups[g], key=lambda q: q["label"].lower()):
                sub.command("ofx.add", p["label"], plugin=p["id"], why=None if p["usable"] else p.get("why") or TX.tr("this host cannot run it"))
        m.exec(self.add_b.mapToGlobal(QtCore.QPoint(0, self.add_b.height())))
