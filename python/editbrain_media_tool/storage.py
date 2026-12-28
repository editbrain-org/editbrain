"""The Storage tab (docs/media-tool.md, "Storage"): what fills each drive the job
may read, by kind, and what could go. Nothing here deletes: each line leads to where
it can be dealt with.

Measuring walks every library part on the drives allowed, so it runs on a thread of
its own (Measure again does it over)."""

import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT

from . import drives as D
from . import libraries as LB

KINDS = (("originals", TX.tr_later("originals"), "clip_video"), ("proxies", TX.tr_later("proxies"), "clip_audio"), ("renders", TX.tr_later("renders"), "warn"),
         ("side", TX.tr_later("waveforms, thumbnails, transcripts, faces"), "waveform"), ("other", TX.tr_later("not editbrain's"), "text_dim"))


def part_kinds(path):
    """A library part's own folder by kind: {"proxies", "side"} (side: its waveforms,
    transcripts, faces, thumbnails and catalog). Originals are counted file by file
    where they are, since one used in place isn't in the folder."""
    out = {"proxies": 0, "side": 0, "folder": 0}  # folder: all of it, its media/ too
    try:
        names = os.listdir(path)
    except OSError:
        return out
    for n in names:
        p = os.path.join(path, n)
        size = LB.tree_size(p) if os.path.isdir(p) else LB.file_size(p)
        out["folder"] += size
        if n != "media":
            out["proxies" if n == "proxies" else "side"] += size
    return out


def drive_of(path, drives):
    """The drive (media location) a path is under, or None."""
    best = None
    for d in drives:
        root = d["path"].rstrip("/\\")
        if path == root or path.startswith(root + os.sep):
            if best is None or len(root) > len(best["path"].rstrip("/\\")):
                best = d
    return best


def measure(e, job):
    """{"drives": [{drive, "kinds": {kind: bytes}}], "could_go": [{"what", "detail",
    "bytes", "library"?, "show"}]} for the drives the job may read."""
    drives = [d for d in D.drives(e) if d["online"] and job.may_read(d["name"])]
    by = {d["name"]: dict(d, kinds={k: 0 for k, _, _ in KINDS}) for d in drives}
    parts = e.libraries(uses=True)
    libs = LB.group(parts, job)
    could = []
    used = set(e.media_use().keys())
    for lib in libs:
        unused_bytes = unused_n = folders = 0
        for p in lib["parts"]:
            d = by.get(p.get("location") or "")
            if d is None or not p.get("online", True):
                continue
            pk = part_kinds(p["path"])
            folders += pk.pop("folder")
            for k, v in pk.items():
                d["kinds"][k] += v
            try:
                for m in e.list_media(p["id"]):
                    od = drive_of(m.path, list(by.values()))
                    if od is not None:  # an original used in place: on the drive it is on
                        od["kinds"]["originals"] += LB.file_size(m.path)
                    if m.key not in used:
                        unused_n += 1
                        # what going would free: an original used in place stays where it is
                        mine = m.path.startswith(os.path.join(p["path"], "media") + os.sep)
                        unused_bytes += (LB.file_size(m.path) if mine else 0) + LB.tree_size(os.path.join(p["path"], "proxies", str(m.id)))
            except Exception:  # noqa: BLE001
                pass
        if not lib["projects"]:
            could.append({"what": lib["name"], "detail": LB.projects_text(lib) + " · " + ", ".join(sorted({p.get("location") or "?" for p in lib["parts"]}))
                          + " · " + TX.tr("its folders (originals used in place stay)"), "bytes": folders, "library": lib["id"], "show": "library"})
        elif unused_n:
            could.append({"what": TX.trn("{count} clip in {library} no sequence or bin uses", "{count} clips in {library} no sequence or bin uses", unused_n, count=f"{unused_n:,}", library=lib["name"]),
                          "detail": TX.tr("their files in the library and proxies"), "bytes": unused_bytes, "library": lib["id"], "show": "unused"})
        try:
            hand = e.take_in_media(library=lib["parts"][0]["id"], dry_run=True).get("files") or []
        except Exception:  # noqa: BLE001
            hand = []
        if hand:
            could.append({"what": TX.trn("{n} file put in {library}'s folder by hand", "{n} files put in {library}'s folder by hand", len(hand), library=lib["name"]),
                          "detail": TX.tr("its catalog doesn't know them: editbrain's Project media tab takes them in"),
                          "bytes": sum(f.get("bytes") or 0 for f in hand), "library": lib["id"], "show": "library"})
    try:
        rc = e.render_cache()
    except Exception:  # noqa: BLE001
        rc = {}
    for path in sorted(set(rc.get("dirs") or [])):
        d = drive_of(path, list(by.values()))
        size = LB.tree_size(path)
        if d is not None:
            d["kinds"]["renders"] += size
        if size:
            could.append({"what": TX.tr("Renders in {path}", path=path), "detail": TX.tr("made again where they are next needed: editbrain's Settings clears them"),
                          "bytes": size, "show": ""})
    for d in by.values():
        used_bytes = d["total"] - d["free"]
        d["kinds"]["other"] = max(0, used_bytes - sum(v for k, v in d["kinds"].items() if k != "other"))
    could.sort(key=lambda c: -c["bytes"])
    return {"drives": sorted(by.values(), key=lambda d: d["name"].lower()), "could_go": could}


class Bar(QtWidgets.QWidget):
    """A drive's space, each kind its color, the free part empty."""

    def __init__(self, ctx, drive):
        super().__init__()
        self.ctx, self.d = ctx, drive
        self.setFixedHeight(int(ctx.theme.size("control_h")) // 2)
        self.setToolTip("\n".join(f"{TX.tr(label)}: {D.size_text(drive['kinds'][k])}" for k, label, _ in KINDS) + "\n" + TX.tr("free: {size}", size=D.size_text(drive["free"])))

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, t.color("lane"))
        total = max(1, self.d["total"])
        x = 0.0
        for k, _, colour in KINDS:
            dx = self.d["kinds"][k] / total * w
            if dx > 0:
                p.fillRect(QtCore.QRectF(x, 0, max(dx, 1), h), t.color(colour))
            x += dx
        p.end()


class StorageTab(QtWidgets.QWidget):
    def __init__(self, tool):
        super().__init__()
        self.tool, self.ctx = tool, tool.ctx
        t = self.ctx.theme
        sp = int(t.size("space_3"))
        self.result = None
        self.loader = LB.Loader()
        self.loader.done.connect(self.measured)
        self.threads = []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(sp * 2, sp * 2, sp * 2, sp * 2)
        lay.setSpacing(sp)
        row = QtWidgets.QHBoxLayout()
        head = QtWidgets.QLabel(TX.tr("What fills each drive"))
        head.setFont(t.font("heading"))
        row.addWidget(head)
        for k, label, colour in KINDS:
            sw = QtWidgets.QLabel()
            sw.setFixedSize(sp, sp)
            sw.setAutoFillBackground(True)
            pal = sw.palette()
            pal.setColor(QtGui.QPalette.ColorRole.Window, t.color(colour))
            sw.setPalette(pal)
            row.addWidget(sw)
            row.addWidget(CT.dim(QtWidgets.QLabel(TX.tr(label))))
        row.addStretch(1)
        self.again = CT.Button(self.ctx, TX.tr("Measure again"), key=False, on_click=self.measure)
        row.addWidget(self.again)
        lay.addLayout(row)
        self.drives_box = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(self.drives_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setColumnStretch(1, 1)
        self.grid.setHorizontalSpacing(sp * 2)
        lay.addWidget(self.drives_box)
        row = QtWidgets.QHBoxLayout()
        head = QtWidgets.QLabel(TX.tr("What could go"))
        head.setFont(t.font("heading"))
        row.addWidget(head)
        row.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Nothing here deletes: each leads to where it can be dealt with."))))
        row.addStretch(1)
        lay.addLayout(row)
        self.could = QtWidgets.QTreeWidget()
        self.could.setRootIsDecorated(False)
        self.could.setHeaderLabels([TX.tr("What"), TX.tr("Size"), "", ""])
        self.could.itemActivated.connect(lambda it, _c: self.show_it(it))
        lay.addWidget(self.could, 1)
        self.line = CT.dim(QtWidgets.QLabel())
        lay.addWidget(self.line)

    def measure(self):
        if not self.tool.job.choices:
            self.line.setText(TX.tr("No drives chosen for this job: choose them in the Drives tab"))
            return
        self.line.setText(TX.tr("Measuring the libraries on the drives allowed…"))
        self.again.setEnabled(False)
        job = self.tool.job
        self.threads.append(self.loader.run(self.tool.engine.path, "storage", lambda e: measure(e, job)))

    def job_changed(self):
        self.result = None
        if self.tool.tabs.currentWidget() is self:
            self.measure()

    def measured(self, _what, out):
        self.again.setEnabled(True)
        if isinstance(out, Exception):
            self.line.setText(f"Couldn't measure: {out}")
            return
        self.result = out
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for r, d in enumerate(out["drives"]):
            self.grid.addWidget(QtWidgets.QLabel(d["name"]), r, 0)
            self.grid.addWidget(Bar(self.ctx, d), r, 1)
            full = 1 - d["free"] / max(1, d["total"])
            lab = QtWidgets.QLabel(TX.tr("{free} free of {total}", free=D.size_text(d["free"]), total=D.size_text(d["total"])) + (" · " + TX.tr("{percent} full", percent=f"{full:.0%}") if full > 0.8 else ""))
            if full > 0.8:
                CT.tone(lab, self.ctx.theme, "warn")
            self.grid.addWidget(lab, r, 2)
        self.could.clear()
        for c in out["could_go"]:
            it = QtWidgets.QTreeWidgetItem([c["what"], D.size_text(c["bytes"]), c["detail"], ""])
            it.setData(0, LB.ROLE, c)
            self.could.addTopLevelItem(it)
            if c.get("show"):
                b = CT.Button(self.ctx, TX.tr("Show it"), key=False, on_click=lambda c=c: self.show_it_for(c))
                self.could.setItemWidget(it, 3, b)
        for col in range(3):
            self.could.resizeColumnToContents(col)
        hd = self.could.header()
        hd.setStretchLastSection(False)
        hd.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        hd.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.line.setText(TX.trn("{n} drive measured", "{n} drives measured", len(out["drives"])) + " · "
                          + TX.trn("{n} thing that could go", "{n} things that could go", len(out["could_go"])))

    def show_it(self, it):
        self.show_it_for(it.data(0, LB.ROLE))

    def show_it_for(self, c):
        """The library in the Libraries tab: its clips no sequence or bin uses, for those."""
        lt = self.tool.libraries
        if not c.get("library"):
            return
        self.tool.tabs.setCurrentWidget(lt)
        lt.search.setText("")
        for i in range(lt.list.topLevelItemCount()):
            it = lt.list.topLevelItem(i)
            if it.data(0, LB.ROLE) == c["library"]:
                lt.list.setCurrentItem(it)
                break
        if c["show"] == "unused":
            lt.used_filter.setCurrentIndex(2)
            lt.open_clips()
