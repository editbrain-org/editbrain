"""The Libraries tab (docs/media-tool.md, "Seeing"; looking only): the libraries
on the drives the job may read, their parts, projects and sizes; a library's clips,
where each is used and what each takes on disk.

Reading every project's summary (GetLibraries with uses) and measuring a library's
files can take seconds over a network, so both are done on a thread of their own with
an engine connection of its own; the tab says so meanwhile."""

import os
import threading

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT

from . import drives as D
from . import moves as MV
from . import viewer as VW

ROLE = QtCore.Qt.ItemDataRole.UserRole


def group(parts, job):
    """GetLibraries' parts as libraries: [{"id", "name", "parts", "media", "bytes",
    "projects": [{"name", "path", "own", "owner"}], "made_for", "hidden": parts on drives the job
    may not read}], only those with a part the job may read, by name."""
    out = {}
    for x in parts:
        whole = x.get("library") or x["id"]
        lib = out.setdefault(whole, {"id": whole, "name": None, "parts": [], "media": 0, "bytes": 0,
                                     "projects": {}, "made_for": None, "hidden": 0})
        if not job.may_read(x.get("location") or ""):
            lib["hidden"] += 1
            continue
        lib["parts"].append(x)
        lib["media"] += x.get("media") or 0
        lib["bytes"] += x.get("bytes") or 0
        for u in x.get("used_by") or []:
            p = lib["projects"].setdefault(u["path"], {"name": u["name"], "path": u["path"], "own": False, "owner": u.get("owner")})
            p["own"] = p["own"] or bool(u.get("own"))
        made = (x.get("project") or {}).get("name")
        if made and (lib["made_for"] is None or x.get("part", 1) == 1):
            lib["made_for"] = made
        if lib["name"] is None or x.get("part", 1) == 1:
            lib["name"] = made or os.path.basename(x["path"].rstrip("/\\"))
    libs = [dict(l, projects=sorted(l["projects"].values(), key=lambda p: (not p["own"], p["name"].lower())))
            for l in out.values() if l["parts"]]
    return sorted(libs, key=lambda l: l["name"].lower())


def projects_text(lib):
    """Who a library is for: its own project first, then those using it, else that none
    was found."""
    if not lib["projects"]:
        return TX.tr("no project found: made for {name}", name=lib['made_for']) if lib["made_for"] else TX.tr("no project found")
    return ", ".join(TX.tr("{name} (its own)", name=p["name"]) if p["own"] else p["name"] for p in lib["projects"])


def tree_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def clip_use(part_dir, m):
    """What a media file takes on disk: {"original", "proxies", "side"} in bytes (side:
    waveform, transcript, faces and thumbnails)."""
    side = (file_size(os.path.join(part_dir, "peaks", f"{m.id}.peaks"))
            + file_size(os.path.join(part_dir, "transcripts", f"{m.id}.json"))
            + file_size(os.path.join(part_dir, "faces", f"{m.id}.json"))
            + tree_size(os.path.join(part_dir, "thumbs", str(m.id))))
    return {"original": file_size(m.path), "proxies": tree_size(os.path.join(part_dir, "proxies", str(m.id))), "side": side}


def kind_text(m):
    if not m.width:
        return TX.tr("sound") + " · " + TX.trn("{n} track", "{n} tracks", m.audio_tracks)
    return " · ".join([f"{m.width}×{m.height}"] + ([TX.tr("transcribed")] if m.transcribed else []) + ([TX.tr("faces found")] if m.faces_found else []))


def length_text(m):
    if m.frames and m.rate_num:
        secs = m.frames * m.rate_den / m.rate_num
    else:
        return ""
    secs = int(secs)
    return f"{secs // 3600}:{secs // 60 % 60:02d}:{secs % 60:02d}" if secs >= 3600 else f"{secs // 60}:{secs % 60:02d}"


class Loader(QtCore.QObject):
    """Work on a thread of its own, its answer back on the window's."""
    done = QtCore.Signal(object, object)  # (what was asked, the answer or an Exception)

    def run(self, path, what, fn):
        def go():
            from editbrain.client import Engine
            e = None
            try:
                e = Engine(path)
                out = fn(e)
            except Exception as ex:  # noqa: BLE001
                out = ex
            finally:
                if e is not None:
                    try:
                        e.close()
                    except Exception:  # noqa: BLE001
                        pass
            try:
                self.done.emit(what, out)
            except RuntimeError:  # the window closed while this was read: no one to tell
                pass
        t = threading.Thread(target=go, daemon=True)
        t.start()
        return t


class LibrariesTab(QtWidgets.QWidget):
    """The libraries on the job's drives, one chosen in the panel at the right; its clips
    on a page of their own."""

    def __init__(self, tool):
        super().__init__()
        self.tool, self.ctx = tool, tool.ctx
        t = self.ctx.theme
        sp = int(t.size("space_3"))
        self.parts, self.libs, self.clips = None, [], []
        self.loader = Loader()
        self.loader.done.connect(self.loaded)
        self.threads = []
        self.pages = QtWidgets.QStackedLayout(self)

        # The list.
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(sp, sp, sp, sp)
        row = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText(TX.tr("Search libraries and projects"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.show_list)
        row.addWidget(self.search, 1)
        self.drive_filter = QtWidgets.QComboBox()
        self.drive_filter.currentIndexChanged.connect(self.show_list)
        row.addWidget(self.drive_filter)
        self.again = CT.Button(self.ctx, TX.tr("Look again"), key=False, on_click=self.reload)
        row.addWidget(self.again)
        self.stock = CT.Button(self.ctx, TX.tr("Make a stock library…"), key=False, on_click=self.make_stock)
        row.addWidget(self.stock)
        lay.addLayout(row)
        body = QtWidgets.QHBoxLayout()
        self.list = QtWidgets.QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setHeaderLabels([TX.tr("Library"), TX.tr("Projects"), "Parts · drives", TX.tr("Clips"), TX.tr("Size")])
        self.list.setSortingEnabled(True)
        self.list.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.list.currentItemChanged.connect(lambda *_: self.show_chosen())
        self.list.itemActivated.connect(lambda *_: self.open_clips())  # Enter or a double-click
        body.addWidget(self.list, 1)
        side = QtWidgets.QWidget()
        side.setFixedWidth(360)
        sl = QtWidgets.QVBoxLayout(side)
        sl.setContentsMargins(sp, 0, 0, 0)
        self.side_name = QtWidgets.QLabel()
        self.side_name.setFont(t.font("heading"))
        sl.addWidget(self.side_name)
        self.side_sub = CT.dim(QtWidgets.QLabel())
        self.side_sub.setWordWrap(True)
        sl.addWidget(self.side_sub)
        sl.addWidget(CT.heading(QtWidgets.QLabel("PARTS"), t))
        self.side_parts = QtWidgets.QLabel()
        self.side_parts.setWordWrap(True)
        sl.addWidget(self.side_parts)
        sl.addWidget(CT.heading(QtWidgets.QLabel("PROJECTS"), t))
        self.side_projects = QtWidgets.QLabel()
        self.side_projects.setWordWrap(True)
        sl.addWidget(self.side_projects)
        sl.addStretch(1)
        acts = QtWidgets.QHBoxLayout()
        self.move_btn = CT.Button(self.ctx, TX.tr("Move to a drive…"), key=False, on_click=self.move_part)
        acts.addWidget(self.move_btn)
        self.delete_btn = CT.Button(self.ctx, TX.tr("Delete library…"), kind="danger", key=False, on_click=self.delete_lib)
        acts.addWidget(self.delete_btn)
        sl.addLayout(acts)
        self.show_clips = CT.Button(self.ctx, TX.tr("Show its clips"), kind="primary", key="Enter", on_click=self.open_clips)
        sl.addWidget(self.show_clips)
        body.addWidget(side)
        lay.addLayout(body, 1)
        self.line = CT.dim(QtWidgets.QLabel())
        lay.addWidget(self.line)
        self.pages.addWidget(page)

        # A library's clips.
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(sp, sp, sp, sp)
        row = QtWidgets.QHBoxLayout()
        back = CT.Button(self.ctx, "‹ Libraries", kind="ghost", key=False, on_click=self.close_clips)
        row.addWidget(back)
        self.clips_name = QtWidgets.QLabel()
        self.clips_name.setFont(t.font("heading"))
        row.addWidget(self.clips_name)
        self.clips_sub = CT.dim(QtWidgets.QLabel())
        row.addWidget(self.clips_sub, 1)
        self.clip_search = QtWidgets.QLineEdit()
        self.clip_search.setPlaceholderText(TX.tr("Search clips"))
        self.clip_search.setClearButtonEnabled(True)
        self.clip_search.textChanged.connect(self.show_clips_list)
        row.addWidget(self.clip_search)
        self.used_filter = QtWidgets.QComboBox()
        self.used_filter.addItems([TX.tr("Used or not"), TX.tr("Used"), TX.tr("Not used")])
        self.used_filter.currentIndexChanged.connect(self.show_clips_list)
        row.addWidget(self.used_filter)
        self.into_btn = CT.Button(self.ctx, TX.tr("Into another library…"), key=False, on_click=self.into_library)
        row.addWidget(self.into_btn)
        self.keep_btn = CT.Button(self.ctx, TX.tr("Keep footage…"), kind="primary", key=False, on_click=self.keep_footage)
        row.addWidget(self.keep_btn)
        lay.addLayout(row)
        self.clip_list = QtWidgets.QTreeWidget()
        self.clip_list.setRootIsDecorated(False)
        self.clip_list.setUniformRowHeights(True)
        self.clip_list.setHeaderLabels([TX.tr("Clip"), TX.tr("Kind"), TX.tr("Length"), TX.tr("Used in"), TX.tr("Original"), TX.tr("Proxies"), TX.tr("Waveform, transcript, faces, thumbnails")])
        self.clip_list.setSortingEnabled(True)
        self.clip_list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.clip_list.currentItemChanged.connect(lambda *_: self.play_chosen())
        body = QtWidgets.QHBoxLayout()
        body.addWidget(self.clip_list, 1)
        self.viewer = VW.Viewer(tool)
        self.viewer.setFixedWidth(480)
        self.viewer.kept.connect(self.show_clips_line)
        body.addWidget(self.viewer)
        lay.addLayout(body, 1)
        self.clips_line = CT.dim(QtWidgets.QLabel())
        lay.addWidget(self.clips_line)
        self.pages.addWidget(page)

    # The libraries.

    def reload(self):
        self.line.setText(TX.tr("Reading the libraries and the projects that use them…"))
        self.again.setEnabled(False)
        self.threads.append(self.loader.run(self.tool.engine.path, "libraries", lambda e: e.libraries(uses=True)))

    def loaded(self, what, out):
        if isinstance(out, Exception):
            (self.line if what == "libraries" else self.clips_line).setText(TX.tr("Couldn't read them: {out}", out=out))
            self.again.setEnabled(True)
            return
        if what == "libraries":
            self.parts = out
            self.again.setEnabled(True)
            self.job_changed()
        elif what[0] == "clips" and self.chosen_clips_lib is not None and what[1] == self.chosen_clips_lib["id"]:
            self.clips = out
            self.show_clips_list()

    def job_changed(self):
        """The drives chosen changed: the libraries on them again."""
        if self.parts is None:
            return
        self.libs = group(self.parts, self.tool.job)
        names = sorted({p.get("location") or "" for l in self.libs for p in l["parts"]} - {""}, key=str.lower)
        keep = self.drive_filter.currentData()
        self.drive_filter.blockSignals(True)
        self.drive_filter.clear()
        self.drive_filter.addItem(TX.tr("All drives"), "")
        for n in names:
            self.drive_filter.addItem(n, n)
        i = self.drive_filter.findData(keep)
        self.drive_filter.setCurrentIndex(max(0, i))
        self.drive_filter.blockSignals(False)
        self.show_list()

    def show_list(self):
        text = self.search.text().strip().lower()
        drive = self.drive_filter.currentData() or ""
        keep = self.chosen()
        self.list.setSortingEnabled(False)
        self.list.clear()
        shown = 0
        for lib in self.libs:
            if drive and not any(p.get("location") == drive for p in lib["parts"]):
                continue
            if text and text not in lib["name"].lower() and not any(text in p["name"].lower() for p in lib["projects"]):
                continue
            drives = sorted({p.get("location") or "?" for p in lib["parts"]}, key=str.lower)
            it = QtWidgets.QTreeWidgetItem([lib["name"], projects_text(lib),
                                           f"{len(lib['parts'])} · {', '.join(drives)}", f"{lib['media']:,}", D.size_text(lib["bytes"])])
            it.setData(0, ROLE, lib["id"])
            it.setData(3, QtCore.Qt.ItemDataRole.DisplayRole, lib["media"])
            if not lib["projects"]:
                it.setForeground(1, self.ctx.theme.color("warn"))
            self.list.addTopLevelItem(it)
            if keep is not None and lib["id"] == keep["id"]:
                self.list.setCurrentItem(it)
            shown += 1
        self.list.setSortingEnabled(True)
        for c in range(self.list.columnCount()):
            self.list.resizeColumnToContents(c)
        off = [d["name"] for d in D.drives(self.tool.engine) if not self.tool.job.may_read(d["name"])] if self.tool.job.choices else []
        if not self.tool.job.choices:
            self.line.setText(TX.tr("No drives chosen for this job: choose them in the Drives tab"))
        else:
            self.line.setText(TX.trn("{n} library on the drives allowed", "{n} libraries on the drives allowed", shown)
                              + (" · " + TX.tr("off: {drives} (their libraries aren't listed)", drives=', '.join(off)) if off else ""))
        if self.list.currentItem() is None and self.list.topLevelItemCount():
            self.list.setCurrentItem(self.list.topLevelItem(0))
        self.show_chosen()

    def chosen(self):
        it = self.list.currentItem()
        lid = it.data(0, ROLE) if it is not None else None
        return next((l for l in self.libs if l["id"] == lid), None)

    def show_chosen(self):
        lib = self.chosen()
        self.show_clips.setEnabled(lib is not None)
        self.move_btn.setEnabled(lib is not None)
        self.delete_btn.setEnabled(lib is not None and not lib["projects"])
        self.delete_btn.setToolTip(TX.tr("Only a library no project uses is deleted here") if lib is not None and lib["projects"] else "")
        if lib is None:
            for w in (self.side_name, self.side_sub, self.side_parts, self.side_projects):
                w.setText("")
            return
        self.side_name.setText(lib["name"])
        self.side_sub.setText(" · ".join([TX.tr("library {id}…", id=lib['id'][:6]), TX.tr("{count} clips", count=f"{lib['media']:,}"), D.size_text(lib['bytes'])]
                                         + ([TX.trn("{n} part on drives this job can't read", "{n} parts on drives this job can't read", lib['hidden'])] if lib["hidden"] else [])))
        lines = []
        for p in sorted(lib["parts"], key=lambda p: (p.get("machine") or "", p.get("part") or 0)):
            name = os.path.basename(p["path"].rstrip("/\\"))
            bits = [p.get("location") or "?", D.size_text(p.get("bytes") or 0)]
            if p.get("machine"):
                bits.append(TX.tr("{machine} writes it", machine=p['machine']))
            if not p.get("online", True):
                bits.append(TX.tr("not there now"))
            lines.append(f"{name}  ·  {' · '.join(bits)}")
        note = MV.outside_note(self.tool.engine, lib["id"], "Bring them in on editbrain's Project media tab.").strip()
        self.side_parts.setText("\n".join(lines) + (f"\n\n{note}" if note else ""))
        self.side_projects.setText("\n".join(p["name"] + (" (its own)" if p["own"] else " (uses its clips)") + (f", owner {p['owner']}" if p.get("owner") else ", no owner") for p in lib["projects"])
                                   or projects_text(lib))

    # A library's clips.

    chosen_clips_lib = None

    def open_clips(self):
        lib = self.chosen()
        if lib is None:
            return
        self.chosen_clips_lib = lib
        self.clips = []
        self.clips_name.setText(lib["name"])
        self.clips_sub.setText(f"{lib['media']:,} clips · {D.size_text(lib['bytes'])}")
        self.clip_list.clear()
        self.clips_line.setText(TX.tr("Reading its clips, where each is used, and measuring them…"))
        self.pages.setCurrentIndex(1)
        parts = [p for p in lib["parts"] if p.get("online", True)]

        def read(e):
            rows = []
            for p in parts:
                for m in e.list_media(p["id"]):
                    rows.append({"m": m, "part": p, "use": clip_use(p["path"], m)})
            uses = e.media_use([r["m"].key for r in rows]) if rows else {}
            for r in rows:
                r["used"] = uses.get(r["m"].key) or []
            return rows
        self.threads.append(self.loader.run(self.tool.engine.path, ("clips", lib["id"]), read))

    def show_clips_list(self):
        from editbrain_shell.libraries import use_text
        text = self.clip_search.text().strip().lower()
        want = self.used_filter.currentIndex()  # 0 either, 1 used, 2 not
        self.clip_list.setSortingEnabled(False)
        self.clip_list.clear()
        total = shown = 0
        for r in self.clips:
            m = r["m"]
            used = use_text(r["used"])
            if want == 1 and not used or want == 2 and used:
                continue
            name = os.path.basename(m.source or m.path)
            if text and text not in name.lower() and text not in used.lower():
                continue
            u = r["use"]
            it = QtWidgets.QTreeWidgetItem([name, kind_text(m), length_text(m), used or TX.tr("not used"),
                                            D.size_text(u["original"]), D.size_text(u["proxies"]) if u["proxies"] else "—", D.size_text(u["side"])])
            for c, v in ((4, u["original"]), (5, u["proxies"]), (6, u["side"])):
                it.setData(c, ROLE, v)
            it.setData(0, ROLE, m.key)
            it.setData(1, ROLE, self.clips.index(r))
            it.setToolTip(0, m.path)
            if not used:
                it.setForeground(3, self.ctx.theme.color("text_dim"))
            self.clip_list.addTopLevelItem(it)
            total += sum(u.values())
            shown += 1
        self.clip_list.setSortingEnabled(True)
        for c in range(self.clip_list.columnCount() - 1):
            self.clip_list.resizeColumnToContents(c)
        self.shown_text = TX.tr("{shown} of {total} clips", shown=f"{shown:,}", total=f"{len(self.clips):,}") + " · " + TX.tr("{size} on disk, their side files with them", size=D.size_text(total))
        self.show_clips_line()

    def show_clips_line(self):
        n = len(self.tool.kept_ranges)
        self.clips_line.setText(getattr(self, "shown_text", "") + (" · " + TX.trn("{n} range marked to keep", "{n} ranges marked to keep", n) if n else ""))

    def play_chosen(self):
        it = self.clip_list.currentItem()
        if it is None:
            return
        r = self.clips[it.data(1, ROLE)]
        self.viewer.load(r["m"], it.text(0))

    def close_clips(self):
        """Back to the libraries: the viewer's engine stopped."""
        self.viewer.stop_engine()
        self.pages.setCurrentIndex(0)


    # Moves, keeping and deleting (steps 5-7): each a dialog with its dry run.

    def after(self, dlg, moved=False):
        if dlg.exec():
            if moved:
                self.tool.tabs.setCurrentWidget(self.tool.moves)
                self.tool.moves.watch()
            self.tool.parts_now = None
            self.reload()
            return True
        return False

    def move_part(self):
        lib = self.chosen()
        if lib is not None:
            self.after(MV.MovePartDialog(self.tool, lib), moved=True)

    def delete_lib(self):
        lib = self.chosen()
        if lib is not None:
            self.after(MV.DeleteLibraryDialog(self.tool, lib))

    def make_stock(self):
        drives = MV.writable_drives(self.tool)
        if not drives:
            QtWidgets.QMessageBox.information(self, MV.TITLE, TX.tr("No drive this job may write to: set one to Can write in the Drives tab, then Use these drives."))
            return
        name, ok = QtWidgets.QInputDialog.getText(self, TX.tr("Make a stock library"), TX.tr("Its name (a library no project owns: B-roll, stock):"))
        if not ok or not name.strip():
            return
        where, ok = QtWidgets.QInputDialog.getItem(self, TX.tr("Make a stock library"), "On", [d["name"] for d in drives], 0, False)
        if not ok:
            return
        try:
            self.tool.engine.make_library(name.strip(), where)
        except Exception as ex:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, MV.TITLE, str(ex))
            return
        self.reload()

    def chosen_keys(self):
        """The clips chosen in the list: (keys, {key: name})."""
        items = self.clip_list.selectedItems() or ([self.clip_list.currentItem()] if self.clip_list.currentItem() else [])
        keys = [it.data(0, ROLE) for it in items]
        return keys, {it.data(0, ROLE): it.text(0) for it in items}

    def into_library(self):
        keys, _ = self.chosen_keys()
        if keys and self.chosen_clips_lib is not None:
            if self.after(MV.IntoLibraryDialog(self.tool, keys, self.libs, self.chosen_clips_lib["id"])):
                self.open_clips()

    def keep_footage(self):
        keys, names = self.chosen_keys()
        lib = self.chosen_clips_lib
        if not keys or lib is None:
            return
        dlg = MV.KeepDialog(self.tool, lib, keys, names, self.libs)
        if dlg.exec():
            r = dlg.result_value or {}
            pieces = [k for k in r.get("kept", []) if not k.get("whole")]
            self.clips_line.setText(TX.tr("Kept: {count} clip(s)", count=len(r.get('kept', []))) + ("; " + TX.tr("{count} piece(s) being taken in, their cuts relinked once in", count=len(pieces)) if pieces else ""))
            self.tool.parts_now = None
