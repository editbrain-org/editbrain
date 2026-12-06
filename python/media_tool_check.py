"""editbrain-media-tool (python/editbrain_media_tool, docs/media-tool.md): the
app, its Drives tab and the library worker as its Work tab.

    .venv/bin/python python/media_tool_check.py --dir /tmp/mt

On three media locations made for it (one this machine can write to, one read-only, one
not there):
- Its own engine on its own socket; a second refused, naming the tool.
- Every drive Off at first, nothing chosen along the top.
- A read-only drive can't be Can write; a drive not there can only be Off.
- Chosen and Use these drives: said along the top, kept for the next job.
- Opened again: all Off, Same as the last job brings the choices back.
- The Work tab is the library worker's window, embedded: no tray of its own; editbrain
  starting while it isn't working leaves the tool open.

Step 2, on a library of two files on the writable drive (the picture cut into a
project's sequence, the sound in nothing):
- Libraries: none till drives are chosen; the library, its project and size on a drive
  allowed; gone when its drive is off; found by its project's name.
- Its clips: both, where each is used, what each takes on disk; Not used finds the
  sound alone.
- The Work tab offers only libraries on drives the job may write to, once in use.

Step 3, the viewer:
- Choosing the picture starts the viewer's engine (an ordinary one, its own socket and
  settings) and loads it; Play plays (the frame moves), Pause stops.
- Marked in at 10 and out at 30, Keep this range keeps it; said under the clips.
- The viewer's own project is never listed as using the library.
- Back to the libraries: its engine stopped, its folder gone.

Step 4, Storage, with a file put in the library's media folder by hand:
- The writable drive's bar: originals and side files measured, the rest not editbrain's.
- What could go: the clip no sequence or bin uses, and the hand-put file.
- Show it on the unused clip: the Libraries tab, its clips, Not used.

Steps 5-7, moves, keeping and deleting (the engine's side in media_moves_check):
- The engine checks the job's drives: before Use these drives a move is refused; with
  no drive Can write to move to, the dialog says so and won't go.
- With a second drive Can write, Move to a drive's dry run says what goes; moved, the
  Moves tab follows it to done and lists the folder it left behind.
- Its library has a project: Delete library is grayed.
- Keep footage's dry run on the cut picture: one piece, frames 0 to 55 (24 cut, the
  viewer's kept 10 to 30, and 24 handles); Whole clips says the whole clip moves.
"""

import argparse
import os
import shutil
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402


def read_only(path, on):
    """The folder `path` made read-only for this user (`on`), or writable again: its mode on
    Linux and macOS; on Windows, where a folder's mode isn't its access, writing denied
    to this user in its access list (icacls), and the denial taken out again."""
    if os.name != "nt":
        os.chmod(path, stat.S_IRUSR | stat.S_IXUSR if on else 0o755)
        return
    user = os.environ.get("USERNAME", "")
    how = ["/deny", f"{user}:(W)"] if on else ["/remove:d", user]
    subprocess.run(["icacls", path, *how], check=on, capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.environ["XDG_STATE_HOME"] = os.path.join(a.dir, "state")  # the logs here, not the user's
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from editbrain import runtime
    from editbrain_library_worker import work as W
    from editbrain_media_tool import __main__ as MT
    from editbrain_media_tool import drives as D
    from editbrain_shell.theme import Theme
    Theme().apply(app)

    c = Check()
    e = Engine()
    editor = os.path.join(runtime.runtime_dir(), "editbrain", f"mt-editor-{os.getpid()}.sock")  # stands in for editbrain's engine
    os.environ["EDITBRAIN_LW_EDITOR_SOCKET"] = editor
    names = {"mtc_write": os.path.join(a.dir, "write"), "mtc_ro": os.path.join(a.dir, "ro"), "mtc_gone": os.path.join(a.dir, "gone")}
    for k in names:
        if os.path.isdir(names[k]):
            read_only(names[k], False)
        os.makedirs(names[k], exist_ok=True)
    kept = D.kept_path()
    kept_before = open(kept).read() if os.path.exists(kept) else None
    if os.path.exists(kept):
        os.remove(kept)
    private = tool = listener = None
    try:
        for k, p in names.items():
            e.set_media_location(k, p)
        os.rmdir(names["mtc_gone"])  # unplugged since it was set
        # A library on the writable drive: a picture cut into a project, a sound in nothing.
        libdir = os.path.join(names["mtc_write"], "mtc_lib")
        shutil.rmtree(libdir, ignore_errors=True)
        wav = os.path.join(a.dir, "mtc_sound.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-ar", "48000", wav], check=True)
        e.close_project()  # a project left open by the check before would take the new library as its own
        jobs = e.ingest(libdir, [test_media("m7s/src/cam.mov"), wav])
        t0 = time.time()
        while time.time() - t0 < 300:
            mine = [j for j in e.status().ingest if (j.library, j.job) in {(x["library"], x["job"]) for x in jobs}]
            if len(mine) == 2 and all(j.state in ("done", "failed", "rejected") for j in mine):
                break
            time.sleep(0.3)
        c.expect(all(j.state == "done" for j in mine), f"the check's library ingested ({[j.state for j in mine]})")
        lib_part = next(p for p in e.libraries() if p["path"].rstrip("/") == libdir)
        media = e.list_media(lib_part["id"])
        pic = next(m for m in media if m.width)
        e.close_project()
        proj = os.path.join(a.dir, "mtcproj.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(proj + ext):
                os.remove(proj + ext)
        shutil.rmtree(os.path.join(a.dir, "mtcproj Bins"), ignore_errors=True)
        e.open_project(proj)
        clip = e.add_clip("cam", pic.key)
        seq = e.add_sequence("cut", (24, 1))
        e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 705_600_000, 0)
        e.save_project()
        e.close_project()
        read_only(names["mtc_ro"], True)  # as a mount the system won't write

        print("== its own engine")
        sock = os.path.join(runtime.runtime_dir(), "editbrain", f"mt-check-{os.getpid()}.sock")
        private = W.PrivateEngine(sock, name=MT.TITLE)
        pe = private.start()
        try:
            W.PrivateEngine(sock, name=MT.TITLE).start()
            said = ""
        except RuntimeError as ex:
            said = str(ex)
        c.expect(said == f"{MT.TITLE} is running already", f"a second refused, naming the tool ({said!r})")

        print("== the Drives tab")
        tool = MT.Tool(pe, private)
        tab = tool.drives
        mine = [d for d in tab.list if d["name"] in names]
        c.expect(sorted(d["name"] for d in mine) == sorted(names), f"the media locations listed ({[d['name'] for d in mine]})")
        c.expect(all(tab.segs[n].value() == D.OFF for n in names), "every drive Off at first")
        c.expect(tool.strip.text() == "No drives chosen for this job yet", f"nothing chosen along the top ({tool.strip.text()!r})")
        ro, gone = tab.segs["mtc_ro"], tab.segs["mtc_gone"]
        c.expect(ro.buttons[D.LOOK].isEnabled() and not ro.buttons[D.WRITE].isEnabled(), "a read-only drive: Look only, never Can write")
        c.expect(not gone.buttons[D.LOOK].isEnabled() and not gone.buttons[D.WRITE].isEnabled(), "a drive not there: only Off")
        tab.segs["mtc_write"].buttons[D.WRITE].click()
        ro.buttons[D.LOOK].click()
        c.expect(tool.job.mode("mtc_write") == D.WRITE and tool.job.mode("mtc_ro") == D.LOOK and not tool.job.started,
                 f"chosen, not in use yet ({tool.job.choices})")
        c.expect("Can write: mtc_write" in tool.strip.text() and "Look only: mtc_ro" in tool.strip.text() and "not in use" in tool.strip.text(),
                 f"said along the top ({tool.strip.text()!r})")
        tab.use.click()
        c.expect(tool.job.started and D.last_job() == {"mtc_write": D.WRITE, "mtc_ro": D.LOOK} and "not in use" not in tool.strip.text(),
                 f"Use these drives: in use and kept for the next job ({D.last_job()})")
        c.expect(tool.job.may_write("mtc_write") and not tool.job.may_write("mtc_ro") and tool.job.may_read("mtc_ro")
                 and not tool.job.may_read("mtc_gone"), "what the job may read and write")
        tool.close()
        tool = MT.Tool(pe, private)
        tab = tool.drives
        c.expect(all(tab.segs[n].value() == D.OFF for n in names) and tab.same.isEnabled(), "opened again: all Off, the last job offered")
        tab.same.click()
        c.expect(tool.job.choices == {"mtc_write": D.WRITE, "mtc_ro": D.LOOK} and tab.segs["mtc_write"].value() == D.WRITE
                 and not tab.same.isEnabled(), f"Same as the last job brings them back ({tool.job.choices})")

        print("== libraries")

        def until(cond, secs=60):
            t_end = time.time() + secs
            while time.time() < t_end:
                app.processEvents()
                if cond():
                    return True
                time.sleep(0.02)
            return False
        lt = tool.libraries
        tool.drives.set_choices({})
        tool.tabs.setCurrentWidget(lt)
        until(lambda: lt.parts is not None)
        c.expect(lt.list.topLevelItemCount() == 0 and "No drives chosen" in lt.line.text(), f"none till drives are chosen ({lt.line.text()!r})")
        tool.drives.set_choices({"mtc_write": D.LOOK})
        rows = {lt.list.topLevelItem(i).text(0): lt.list.topLevelItem(i) for i in range(lt.list.topLevelItemCount())}
        row = next((r for r in rows.values() if r.data(0, MT.LB.ROLE) == (lib_part.get("library") or lib_part["id"])), None)
        c.expect(row is not None and "mtcproj" in row.text(1) and row.text(3) == "2" and row.text(2).startswith("1 · mtc_write"),
                 f"the library on a drive allowed, its project, clips and drive ({[row.text(i) for i in range(5)] if row else sorted(rows)})")
        lt.search.setText("mtcproj")
        c.expect(lt.list.topLevelItemCount() == 1, "found by its project's name")
        lt.search.setText("")
        tool.drives.set_choices({"mtc_ro": D.LOOK})
        c.expect(not any(lt.list.topLevelItem(i).data(0, MT.LB.ROLE) == row.data(0, MT.LB.ROLE) for i in range(lt.list.topLevelItemCount())),
                 "its drive off: not listed")
        tool.drives.set_choices({"mtc_write": D.LOOK})
        lt.list.setCurrentItem(next(lt.list.topLevelItem(i) for i in range(lt.list.topLevelItemCount())
                                    if lt.list.topLevelItem(i).data(0, MT.LB.ROLE) == (lib_part.get("library") or lib_part["id"])))
        c.expect("mtc_lib" in lt.side_parts.text() and "mtcproj" in lt.side_projects.text(), f"its parts and projects at the side ({lt.side_parts.text()!r})")
        lt.show_clips.click()
        until(lambda: lt.clip_list.topLevelItemCount() == 2)
        got = {lt.clip_list.topLevelItem(i).text(0): lt.clip_list.topLevelItem(i) for i in range(lt.clip_list.topLevelItemCount())}
        cam = next((r for n, r in got.items() if n.startswith("cam")), None)
        snd = next((r for n, r in got.items() if n.startswith("mtc_sound")), None)
        c.expect(cam is not None and snd is not None, f"its two clips ({sorted(got)})")
        if cam is not None and snd is not None:
            c.expect("mtcproj" in cam.text(3) and "cut" in cam.text(3) and snd.text(3) == "not used", f"where each is used ({cam.text(3)!r}, {snd.text(3)!r})")
            c.expect(cam.data(4, MT.LB.ROLE) > 0 and snd.data(6, MT.LB.ROLE) > 0, "what each takes on disk: the picture's file, the sound's waveform")
        lt.used_filter.setCurrentIndex(2)
        c.expect(lt.clip_list.topLevelItemCount() == 1 and lt.clip_list.topLevelItem(0).text(0).startswith("mtc_sound"), "Not used: the sound alone")
        lt.used_filter.setCurrentIndex(0)

        print("== the viewer")
        from editbrain_media_tool import viewer as VW
        v = lt.viewer
        lt.clip_list.setCurrentItem(next(lt.clip_list.topLevelItem(i) for i in range(lt.clip_list.topLevelItemCount())
                                         if lt.clip_list.topLevelItem(i).text(0).startswith("cam")))
        until(lambda: v.key is not None, 60)
        c.expect(v.key is not None and v.ve.running() and os.path.isdir(VW.viewer_dir()), f"the picture loaded, the viewer's engine started ({v.tc.text()!r})")
        if v.key is not None:
            f0 = v.frame
            v.toggle()
            until(lambda: v.frame > f0 + 5, 20)
            c.expect(v.frame > f0 + 5 and v.play_b.text() == "Pause", f"Play plays ({f0} → {v.frame})")
            v.toggle()
            until(lambda: v.play_b.text() == "Play", 5)
            c.expect(v.play_b.text() == "Play", "Pause stops")
            v.seek(10)
            v.mark_in_here()
            v.seek(30)
            v.mark_out_here()
            c.expect(v.keep_b.isEnabled() and "IN " in v.range_text.text(), f"marked in and out ({v.range_text.text()!r})")
            v.keep_b.click()
            got = tool.kept_ranges
            c.expect(len(got) == 1 and got[0]["in"] == 10 and got[0]["out"] == 30 and got[0]["key"] == pic.key and "1 range" in lt.clips_line.text(),
                     f"Keep this range keeps it, said under the clips ({got}, {lt.clips_line.text()!r})")
            users = {u["name"] for p_ in e.libraries(uses=True) if p_["path"].rstrip("/") == libdir for u in p_.get("used_by") or []}
            c.expect(users == {"mtcproj"}, f"the viewer's own project isn't listed as using it ({users})")
        proc = v.ve.proc
        lt.close_clips()
        c.expect(proc is not None and proc.poll() is not None and not os.path.isdir(VW.viewer_dir()) and lt.pages.currentIndex() == 0,
                 "back to the libraries: its engine stopped, its folder gone")

        print("== storage")
        hand = os.path.join(libdir, "media", "mtc_by_hand.wav")
        shutil.copy(wav, hand)
        tool.drives.set_choices({"mtc_write": D.LOOK})
        st = tool.storage
        tool.tabs.setCurrentWidget(st)
        until(lambda: st.result is not None, 120)
        res = st.result or {"drives": [], "could_go": []}
        dw = next((d for d in res["drives"] if d["name"] == "mtc_write"), None)
        c.expect(dw is not None and dw["kinds"]["originals"] > 0 and dw["kinds"]["side"] > 0 and [d["name"] for d in res["drives"]] == ["mtc_write"],
                 f"the drive allowed measured by kind ({dw and dw['kinds']})")
        whats = [x["what"] for x in res["could_go"]]
        unused = next((x for x in res["could_go"] if "no sequence or bin uses" in x["what"] and "mtc_lib" in x["what"]), None)
        c.expect(unused is not None and unused["what"].startswith("1 clip"), f"the clip nothing uses could go ({whats})")
        c.expect(any("by hand" in w and "mtc_lib" in w for w in whats), "the file put in by hand is said")
        if unused is not None:
            st.show_it_for(unused)
            until(lambda: lt.clip_list.topLevelItemCount() == 1, 60)
            c.expect(tool.tabs.currentWidget() is lt and lt.pages.currentIndex() == 1 and lt.used_filter.currentIndex() == 2
                     and lt.clip_list.topLevelItemCount() == 1 and lt.clip_list.topLevelItem(0).text(0).startswith("mtc_sound"),
                     "Show it: the library's clips, Not used")
            lt.close_clips()
            lt.used_filter.setCurrentIndex(0)
        os.remove(hand)

        print("== moves, keeping and deleting")
        names2 = os.path.join(a.dir, "write2")
        os.makedirs(names2, exist_ok=True)
        e.set_media_location("mtc_write2", names2)
        pe.set_media_location("mtc_write2", names2)  # the tool's engine read its settings at start
        whole = lib_part.get("library") or lib_part["id"]
        tool.drives.fill()
        tool.drives.set_choices({"mtc_write": D.WRITE})
        tool.job.started = False
        why = ""
        try:
            pe.move_library_part(lib_part["id"], "mtc_write2", dry_run=False)
        except Exception as ex:  # noqa: BLE001
            why = str(ex)
        c.expect("Off" in why, f"before Use these drives the engine refuses a move ({why!r})")
        tool.drives.use.click()
        lt.reload()
        until(lambda: lt.libs and any(l["id"] == whole for l in lt.libs))
        lib = next(l for l in lt.libs if l["id"] == whole)
        dlg = MT.MV.MovePartDialog(tool, lib)
        c.expect(not dlg.go.isEnabled() and "No other drive" in dlg.plan.text(), f"nowhere Can write to move it to: said, won't go ({dlg.plan.text()[:60]!r})")
        dlg.deleteLater()
        tool.drives.fill()
        tool.drives.set_choices({"mtc_write": D.WRITE, "mtc_write2": D.WRITE})
        tool.drives.use.click()
        dlg = MT.MV.MovePartDialog(tool, lib)
        c.expect(dlg.go.isEnabled() and "files" in dlg.plan.text() and "Refused" not in dlg.plan.text(), f"a second drive Can write: the dry run ({dlg.plan.text()[:80]!r})")
        dlg.do()
        tool.tabs.setCurrentWidget(tool.moves)
        tool.moves.watch()
        until(lambda: tool.moves.list.topLevelItemCount() and tool.moves.list.topLevelItem(0).text(2).startswith("done"), 60)
        row = tool.moves.list.topLevelItem(0) if tool.moves.list.topLevelItemCount() else None
        c.expect(row is not None and row.text(2) == "done" and row.text(1).startswith(names2), f"the Moves tab follows it to done ({row and [row.text(i) for i in range(4)]})")
        c.expect(any(tool.moves.left_list.topLevelItem(i).text(0) == os.path.join(names["mtc_write"], "mtc_lib") for i in range(tool.moves.left_list.topLevelItemCount())),
                 "and lists the folder it left behind")
        tool.tabs.setCurrentWidget(lt)
        lt.reload()
        until(lambda: lt.libs and any(l["id"] == whole and l["parts"][0]["path"].startswith(names2) for l in lt.libs))
        lib = next(l for l in lt.libs if l["id"] == whole)
        for i in range(lt.list.topLevelItemCount()):
            if lt.list.topLevelItem(i).data(0, MT.LB.ROLE) == whole:
                lt.list.setCurrentItem(lt.list.topLevelItem(i))
        c.expect(lib["parts"][0]["path"].startswith(names2) and not lt.delete_btn.isEnabled(), f"listed on the new drive; it has a project, so Delete library is grayed ({lib['parts'][0]['path']})")
        dlg = MT.MV.KeepDialog(tool, lib, [pic.key], {pic.key: "cam"}, lt.libs)
        dlg.into.setCurrentIndex(0)
        dlg.handles.setValue(24)
        dlg.refresh()
        c.expect("frames 0 to 55" in dlg.plan.text() and dlg.go.isEnabled(), f"Keep footage: one piece, the 24 frames cut and the viewer's kept 10-30, 24 handles ({dlg.plan.text()[-80:]!r})")
        dlg.how.set_value("whole")
        dlg.refresh()
        c.expect("whole clip" in dlg.plan.text(), f"Whole clips: the whole clip moves ({dlg.plan.text()[:60]!r})")
        dlg.deleteLater()
        tool.drives.set_choices({"mtc_write": D.WRITE})
        tool.drives.use.click()

        print("== the Work tab")
        offered = lambda: [tool.work.library.itemData(i) for i in range(tool.work.library.count())]  # noqa: E731
        whole = lib_part.get("library") or lib_part["id"]
        tool.job.started = False
        tool.drives.set_choices({"mtc_write": D.WRITE})
        c.expect(whole not in offered(), "drives not in use yet: nothing offered to work on")
        tool.drives.use.click()
        c.expect(whole in offered() and len(offered()) == 1, f"in use: only the library on the drive it may write to ({len(offered())} offered)")
        tool.drives.set_choices({"mtc_write": D.LOOK})
        c.expect(whole not in offered(), "its drive Look only: not offered")

        w = tool.work
        c.expect(tool.tabs.indexOf(w) >= 0 and w.embedded and w.tray is None and w.host is tool,
                 "the library worker's window as a tab, with no tray of its own")
        listener = CM.EngineStandIn(editor)
        quit_called = []
        w.quit_app = lambda: quit_called.append(True)
        w.watch_editbrain()
        c.expect(not quit_called and not w.stepping_aside,
                 "editbrain starting while it isn't working: the tool stays open")
        w.watch_editbrain()
        c.expect(w.runner is None and "editbrain is open, so it does the work" in w.line.text() and not w.shutdown.isEnabled(),
                 f"beside editbrain: Start hands the work to it, Shut down when done grayed ({w.line.text()!r})")
        tool2 = MT.Tool(pe, private, open_work=True)
        c.expect(tool2.tabs.currentWidget() is tool2.work, "--work (the old name) opens on the Work tab")
        tool2.deleteLater()
    finally:
        if listener is not None:
            listener.close()
        if tool is not None:
            tool.deleteLater()
        if private is not None:
            private.stop()
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(os.path.join(names["mtc_write"], "mtc_lib"), ignore_errors=True)
        shutil.rmtree(os.path.join(a.dir, "write2"), ignore_errors=True)
        try:
            e.set_media_location("mtc_write2", "")
        except Exception:  # noqa: BLE001
            pass
        for k in names:
            try:
                e.set_media_location(k, "")
            except Exception:  # noqa: BLE001  (never set)
                pass
        read_only(names["mtc_ro"], False)
        if kept_before is None:
            if os.path.exists(kept):
                os.remove(kept)
        else:
            with open(kept, "w") as f:
                f.write(kept_before)
    print(f"media tool check: {'PASS' if not c.failures else 'FAIL'} ({len(c.failures)} failed)")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
