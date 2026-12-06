"""The AI connector, driven as an MCP client drives it.

    .venv/bin/python python/ai_connector_check.py --dir /tmp/connector

Offscreen, on the checks engine: a shell runs in this process, and the connector in
its own (`python -m editbrain_ai`), talked to over stdio by the MCP client library:
- Its tools are listed (harness first among them); the debug tools only with --debug.
- harness gives docs/ai-harness.md; status names the monitors and the proxy mode.
- api_reference finds SetProperty's section.
- engine_query by message name (GetPreferences) and engine_command (SetPreference)
  work with their fields as JSON; a name that isn't there is an error naming it.
- actions finds the proxy actions; run_action runs one in the shell (the engine then
  plays originals); selection answers; screenshot gives a PNG.
- write_panel: a panel that fails the checker isn't saved; one that passes is saved
  into the panels folder.
- While connected, "ai.connected" names it with its mode; gone after it quits.
- edit: an AI's change (a track added) comes as a preview, edit coming back at once (another
  edit meanwhile refused; preview_answer says it is open, then the answer). The timeline draws it, with
  a bar over it naming it; the project as committed hasn't it. Keep on the bar keeps it,
  one undo step; Esc drops the next one, leaving nothing. With "ai.keep_previews" on,
  kept at once with no bar. A command that fails drops all of them.
- In debug mode: the engine's log, and the playback statistics.
"""

import argparse
import asyncio
import json
import os
import shutil
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import own_homes  # noqa: E402
from editbrain.client import Engine  # noqa: E402

PANEL_OK = '''"""A panel the connector check writes."""
from PySide6 import QtWidgets
from editbrain import registry


@registry.panel("aicheck.panel", "AI check")
class AiCheck(registry.Panel):
    def build(self):
        return QtWidgets.QLabel("written by the connector check")
'''
PANEL_BAD = "this is not python ("


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def text(r):
    from editbrain_ai.tools import unwrap
    return unwrap("".join(getattr(c, "text", "") for c in r.content))  # the project's words come marked as data


async def session(c, args, socket, work):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([os.path.join(HERE), os.path.join(HERE, "editbrain_api")])}
    if socket:
        env["EDITBRAIN_SOCKET"] = socket
    params = StdioServerParameters(command=sys.executable, args=["-m", "editbrain_ai", *args], env=env, cwd=HERE)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            await work(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    own_homes(config=os.path.join(d, "config"))  # the panels folder written to
    c = Check()
    from PySide6 import QtWidgets

    from editbrain_shell import layout as L
    from editbrain_shell import proxies as PX
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    e = Engine(a.socket)
    was = PX.mode_of(e.status())
    sh = None
    try:
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference("shell.layout", L.default())
        e.set_proxy(mode="auto", save_as_default=True)
        sh = Shell(e)
        sh.windows[0].show()
        settle(1.5)

        # The session's thread has its own connection: one client is never used from two
        # threads (the shell's, here, uses e), or their replies cross and one waits forever.
        ee = Engine(a.socket)
        jobs = []  # Qt work the session's thread asks for, done here: [(fn, done event, [result])]

        async def on_main(fn):
            """fn() run in the shell's thread; its result."""
            ev, out = threading.Event(), []
            jobs.append((fn, ev, out))
            while not ev.is_set():
                await asyncio.sleep(0.01)
            return out[0]

        asked = []  # what the sessions asked the person
        answered = set()  # their ids: an ask stays on the shell until the engine says it is answered

        def run(args, work):
            """The connector session in a thread, the shell running here meanwhile."""
            err = []

            def go():
                try:
                    asyncio.run(session(c, args, a.socket, work))
                except BaseException as ex:  # noqa: BLE001
                    import traceback
                    traceback.print_exception(ex)
                    err.append(ex)
            th = threading.Thread(target=go)
            th.start()
            from editbrain_shell import ai_consent as AC
            while th.is_alive():
                settle(0.01)
                ask = getattr(sh, "ai_consent", None)
                if ask and ask.get("id") not in answered:  # the person, allowing what the session asks (assistant_security_check refuses)
                    answered.add(ask.get("id"))
                    asked.append(ask.get("what", ""))
                    AC.answer(sh, "allow")
                while jobs:
                    fn, ev, out = jobs.pop(0)
                    out.append(fn())
                    ev.set()
            c.expect(not err, f"the session ran to its end ({err[0] if err else 'yes'})")

        async def shown():
            """The status bar's AI label as it settles: (text, color name), or None."""
            from editbrain_shell import theme as T  # noqa: F401
            def look():  # on the shell's thread: Qt's widgets are read there only
                lab = getattr(sh, "ai_label", None)
                if lab is None or not lab.isVisible() or not lab.text():
                    return None
                colour = next((n for n in ("error", "text_dim") if sh.theme.color(n).name() in lab.styleSheet()), "?")
                return lab.text(), colour
            for _ in range(100):
                got = await on_main(look)
                if got:
                    return got
                await asyncio.sleep(0.02)
            return None

        async def helper(s):
            print("== helper mode")
            names = [t.name for t in (await s.list_tools()).tools]
            c.expect("harness" in names and "status" in names and "run_action" in names and "log" not in names,
                     f"its tools, no debug ones: {', '.join(names)}")
            connected = ee.preferences("ai.connected").get("ai.connected") or {}
            c.expect(connected.get("connector", {}).get("mode") == "helper", f"the shell is told it's connected, in helper mode ({connected})")
            lab = await shown()
            c.expect(lab == ("AI: connector (helper)", "text_dim"), f"the status bar says so: {lab}")
            h = text(await s.call_tool("harness", {}))
            c.expect(h.startswith("# For an AI working on a running editbrain"), "harness gives the rules")
            st = json.loads(text(await s.call_tool("status", {})))
            c.expect({m["monitor"] for m in st["monitors"]} == {"record", "source"} and st["proxy_mode"] == "auto" and st["connector_mode"] == "helper",
                     f"status: the monitors, proxies {st['proxy_mode']}")
            ref = text(await s.call_tool("api_reference", {"topic": "SetProperty"}))
            c.expect(ref.startswith("### `SetProperty`"), "api_reference finds SetProperty")
            await s.call_tool("engine_command", {"name": "SetPreference", "fields": {"key": "aicheck.value", "value_json": "42"}})
            got = json.loads(text(await s.call_tool("engine_query", {"name": "GetPreferences", "fields": {"prefix": "aicheck."}})))
            c.expect("42" in json.dumps(got), f"engine_command and engine_query by name, with their fields ({json.dumps(got)[:120]})")
            r = await s.call_tool("edit", {"label": "bin frames", "commands": [{"name": "SetView", "fields": {"target": 1, "key": "editbrain.thumbnail", "value_json": "0"}}]})
            c.expect(r.is_error and "not an edit" in text(r) and "bin.thumbnails_to_middle" in text(r), f"edit refuses SetView (not an edit: Drop wouldn't undo it), saying what to use: {text(r)[:90]}")
            r = await s.call_tool("engine_query", {"name": "NoSuchThing"})
            c.expect(r.is_error and "NoSuchThing" in text(r), f"a name that isn't there: {text(r)[:100]}")
            acts = json.loads(text(await s.call_tool("actions", {"search": "proxies"})))
            c.expect(any(x["name"] == "playback.originals" for x in acts), f"actions finds the proxy ones ({len(acts)})")
            r = json.loads(text(await s.call_tool("run_action", {"name": "playback.originals"})))
            c.expect(r == "originals" and PX.mode_of(ee.status()) == "originals", f"run_action runs it in the shell: {r}, the engine plays {PX.mode_of(ee.status())}")
            gens = json.loads(text(await s.call_tool("generators", {})))
            c.expect(set(gens) >= {"card", "comfyui", "running", "workflows"} and all("takes" in w for w in gens["workflows"]),
                     f"generators: the card ({(gens.get('card') or {}).get('name')}) and the workflows it runs ({[w['name'] for w in gens['workflows']]})")
            look = json.loads(text(await s.call_tool("setup_look", {})))
            c.expect({"blockers", "fresh_gb", "models_gb", "free_gb", "first"} <= set(look), f"setup_look says what setting up takes ({look.get('blockers') or 'nothing in the way'})")
            r = await s.call_tool("setup_comfyui", {"agreed_gb": 0, "folder": os.path.join(a.dir, "no-comfy-here"), "workflow": "wan22_5b"})
            c.expect(r.is_error and ("agreed to 0" in text(r) or "can't be set up" in text(r)), f"setup_comfyui won't take more than the user agreed to: {text(r)[:110]}")
            r = await s.call_tool("generate", {"workflow": "no_such_workflow", "prompt": "x"})
            c.expect(r.is_error and "generators()" in text(r), f"generate refuses a workflow this card doesn't run: {text(r)[:90]}")
            svc = json.loads(text(await s.call_tool("services", {})))
            c.expect({"vendors", "models", "spent_this_month_usd", "limit_usd"} <= set(svc) and svc["editing_waits"] is False,
                     f"services: the services elsewhere and this month's spending ({[x['name'] for x in svc['vendors']]})")
            r = await s.call_tool("generate_elsewhere", {"model": "no_such_model", "prompt": "x", "agreed_usd": 0})
            c.expect(r.is_error and "services()" in text(r), f"generate_elsewhere refuses a model there isn't: {text(r)[:90]}")
            sel = json.loads(text(await s.call_tool("selection", {})))
            c.expect(set(sel) >= {"timeline", "bins"}, f"selection: {sel}")
            shot = await s.call_tool("screenshot", {})
            img = [x for x in shot.content if getattr(x, "type", "") == "image"]
            c.expect(img and img[0].mime_type == "image/png" and len(img[0].data) > 1000, "screenshot gives a PNG")
            bad = json.loads(text(await s.call_tool("write_panel", {"filename": "ai_check_bad.py", "code": PANEL_BAD})))
            folder = os.path.join(d, "config", "editbrain", "panels")
            c.expect(not bad["saved"] and not os.path.exists(os.path.join(folder, "ai_check_bad.py")), f"a panel failing the checker isn't saved ({bad['report'].count('FAIL')} failures reported)")
            good = json.loads(text(await s.call_tool("write_panel", {"filename": "ai_check_panel.py", "code": PANEL_OK})))
            c.expect(good["saved"] and os.path.exists(os.path.join(folder, "ai_check_panel.py")), f"one that passes is saved into the panels folder ({good.get('report', '')[:100]})")

        async def previews(s):
            print("== edits as previews")
            from PySide6 import QtCore
            from PySide6.QtTest import QTest
            tl = next(h.instance for h in sh.widgets.values() if getattr(h, "instance", None) is not None and h.panel.get("kind") == "timeline")

            def names():
                return sorted(t["name"] for t in ee.timeline(seq)["tracks"])

            async def until(fn, secs=5):
                for _ in range(int(secs / 0.02)):
                    if await on_main(fn):
                        return True
                    await asyncio.sleep(0.02)
                return False

            add = {"name": "AddTrack", "fields": {"sequence": seq, "kind": "TRACK_KIND_AUDIO", "name": "A2"}}
            call = asyncio.create_task(s.call_tool("edit", {"label": "Add a track", "commands": [add], "wait_s": 30}))
            shown_bar = await until(lambda: getattr(tl, "ai_bar", None) is not None and tl.ai_bar.isVisible())
            c.expect(shown_bar, "a bar over the timeline while it waits")
            said = await on_main(lambda: tl.ai_bar.text.text()) if shown_bar else ""
            c.expect("Add a track" in said, f"naming the edit: {said}")
            drawn = await until(lambda: "A2" in [t["name"] for t in tl.tracks])
            c.expect(drawn, f"the timeline draws the preview ({await on_main(lambda: [t['name'] for t in tl.tracks])})")
            c.expect(names() == ["A1", "V1"], f"the project as committed hasn't it ({names()})")
            r0 = json.loads(text(await call))
            c.expect(r0.get("open") and r0.get("label") == "Add a track", f"edit comes back at once, the preview open: {r0}")
            busy = await s.call_tool("edit", {"label": "Meanwhile", "commands": [add]})
            c.expect(busy.is_error and "a preview is open already" in text(busy), f"another edit meanwhile is refused: {text(busy)[:80]}")
            waiting = json.loads(text(await s.call_tool("preview_answer", {"wait_s": 0})))
            c.expect(waiting.get("open"), f"preview_answer says it is still open: {waiting}")
            await on_main(lambda: tl.ai_bar.keep.click())
            r = json.loads(text(await s.call_tool("preview_answer", {"wait_s": 10})))
            c.expect(r["kept"] and names() == ["A1", "A2", "V1"], f"Keep keeps it, preview_answer says so: {r}, {names()}")
            c.expect(await until(lambda: not tl.ai_bar.isVisible()), "the bar goes")
            undid = ee.undo()
            c.expect("Add a track" in undid and names() == ["A1", "V1"], f"one undo step, named: undo took back {undid!r}")
            ee.redo()

            add3 = {"name": "AddTrack", "fields": {"sequence": seq, "kind": "TRACK_KIND_AUDIO", "name": "A3"}}
            call = asyncio.create_task(s.call_tool("edit", {"label": "Another track", "commands": [add3], "wait_s": 30}))
            await until(lambda: tl.ai_bar.isVisible() and "A3" in [t["name"] for t in tl.tracks])
            await call
            await on_main(lambda: QTest.keyClick(sh.windows[0], QtCore.Qt.Key.Key_Escape))
            r = json.loads(text(await s.call_tool("preview_answer", {"wait_s": 10})))
            c.expect(not r["kept"] and names() == ["A1", "A2", "V1"], f"Esc drops it, leaving nothing: {r}, {names()}")
            c.expect(await until(lambda: "A3" not in [t["name"] for t in tl.tracks]), "and the timeline draws it gone")

            bad = {"name": "AddTrack", "fields": {"sequence": seq}}  # no kind: refused
            r = await s.call_tool("edit", {"label": "Two tracks", "commands": [add3, bad]})
            c.expect(r.is_error and "nothing changed" in text(r) and names() == ["A1", "A2", "V1"], f"a failing command drops them all: {text(r)[:110]}")

            ee.set_preference("ai.keep_previews", True)
            r = json.loads(text(await s.call_tool("edit", {"label": "Kept at once", "commands": [add3]})))
            c.expect(r["kept"] and "A3" in names() and not await on_main(lambda: tl.ai_bar.isVisible()), f"ai.keep_previews keeps it at once, no bar: {r}")
            ee.set_preference("ai.keep_previews", remove=True)

        run([], helper)
        c.expect(any("SetPreference" in w for w in asked) and sum("write and load the panel" in w for w in asked) == 2,
                 f"the engine command and the two panels waited for the person's yes ({asked})")
        path = os.path.join(d, "ai.ebp")
        e.open_project(path)
        seq = e.add_sequence("ai", (24, 1))
        e.add_track(seq, "video", "V1")
        e.add_track(seq, "audio", "A1")
        e.play_sequence(seq)
        settle(1.0)
        run([], previews)
        settle(0.3)
        c.expect("connector" not in (e.preferences("ai.connected").get("ai.connected") or {}), "gone from ai.connected once it quits")
        c.expect(not sh.ai_label.isVisible(), "and from the status bar")

        async def debug(s):
            print("== debug mode")
            lab = await shown()
            c.expect(lab == ("AI: debugger (debug)", "error"), f"the status bar says so, in the error color: {lab}")
            names = [t.name for t in (await s.list_tools()).tools]
            c.expect("log" in names and "playback_stats" in names, "the log and playback statistics are there")
            log = text(await s.call_tool("log", {"which": "engine", "lines": 5}))
            c.expect(bool(log.strip()), f"the engine's log: {log.splitlines()[-1][:80] if log.strip() else '(empty)'}")
            stats = json.loads(text(await s.call_tool("playback_stats", {})))
            c.expect("render" in stats, f"playback statistics ({list(stats)})")

        run(["--debug", "--name", "debugger"], debug)
        e.set_preference("aicheck.value", remove=True)
    finally:
        e.set_proxy(mode=was, save_as_default=True)
        e.set_preference("ai.keep_previews", remove=True)
        if sh is not None:
            sh.quit()
    print("AI connector check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
