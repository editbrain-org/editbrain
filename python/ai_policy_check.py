"""The production's AI policy (docs/ai-policy.md).

    .venv/bin/python python/ai_policy_check.py --dir /tmp/aipolicy

- A new project (File ▸ New project…) asks which AI it allows; the answer is its level,
  This machine and services (all of it) if the question is left.
- The engine: a project that never chose is "services"; SetAIPolicy sets the level;
  locked with a password it gives a recovery code (once); locked, a change without the
  password or with a wrong one is refused, and the password or the recovery code (in
  any case, dashes or not) unlocks it; keep_locked changes the level and keeps the lock.
  It is no undo step: undo after it takes back the edit before it, the policy as it was;
  reopened, it is as set. Status says it with no password hashes.
- The engine's backstop: under "local" a clip made here comes in and one made by a
  service (gen.where elsewhere, synthetic speech by ElevenLabs) is refused; under "none"
  every made clip is; a plain clip always comes in.
- Under "none", before anything runs: the engine refuses a line fixed, a voice-over, a
  voice designed, a voice service's price and a voice by a service, each with the reason;
  the Python chokepoints refuse a shot service's price and a shot made here; every
  connector tool is refused; the Assistant says why and stops. Under "local" the engine
  makes speech here and still refuses a voice by a service.
- The shell: File ▸ AI in this production… opens its box; the badge at the window's
  foot says the level (and the lock); choosing a level and locking it there shows the
  recovery code; a wrong password is said in the box. Under "none", Generate ▸ Shot is
  grayed on its menu with the reason and refused if run; under "local", Dialogue's Made
  by lists the services grayed, "not in this production".
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets

    from editbrain import ai_policy as AP
    from editbrain_shell import actions as A
    from editbrain_shell import ai_policy_ui as U
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    before = e.project().get("path") if e.project().get("open") else None
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def add(props):
        try:
            e.add_object("editbrain.clip", props)
            return "in"
        except Exception as ex:  # noqa: BLE001
            return f"refused: {ex}"

    try:
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        ctx = A.Context(sh, None)

        print("== a new project asks")
        folder = os.path.join(a.dir, "projects")
        os.makedirs(folder, exist_ok=True)
        sh.answers = ["none"]
        A.ACTIONS["project.new"].fn(ctx, name=f"Policy {time.time_ns()}", folder=folder)
        settle(0.5)
        c.expect(e.ai_policy()["level"] == "none" and not sh.answers, f"File ▸ New project… asks which AI it allows: No AI ({e.ai_policy()})")
        path = e.project()["path"]
        sh.answers = [None]
        A.ACTIONS["project.new"].fn(ctx, name=f"Policy left {time.time_ns()}", folder=folder)
        settle(0.5)
        c.expect(e.ai_policy()["level"] == "services", f"the question left: This machine and services, all of it ({e.ai_policy()})")
        e.close_project()
        e.open_project(path)
        settle(0.5)

        print("== the engine")
        r = e.set_ai_policy(level="services")
        c.expect(r == {"level": "services", "locked": False, "recovery": None}, f"SetAIPolicy sets the level ({r})")
        raw = e.status().ai_policy_json
        c.expect(json.loads(raw)["level"] == "services" and "salt" not in raw and "password" not in raw, f"Status says it ({raw})")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Policy check", "editbrain.contents": []})
        r = e.set_ai_policy(level="local", lock="pass-word")
        code = r["recovery"] or ""
        c.expect(r["locked"] and len(code.replace("-", "")) == 20, f"locked with a password: a recovery code given ({code})")
        raw = e.status().ai_policy_json
        c.expect("salt" not in raw and "password" not in raw and json.loads(raw)["locked"], "Status still shows no hashes")
        for unlock, said in (("", "no password"), ("wrong", "a wrong password")):
            try:
                e.set_ai_policy(level="services", unlock=unlock)
                c.expect(False, f"{said}: refused")
            except Exception as ex:  # noqa: BLE001
                c.expect(e.ai_policy()["level"] == "local", f"{said}: refused ({ex})")
        r = e.set_ai_policy(level="none", unlock=code.lower().replace("-", " "), keep_locked=True)
        c.expect(r["level"] == "none" and r["locked"], f"the recovery code (lower case, spaced) unlocks it; keep_locked keeps the lock ({r})")
        undo = e.undo()
        c.expect(not any(o["id"] == b for o in e.project()["objects"]) and e.ai_policy()["level"] == "none", f"no undo step: undo takes back the edit before it ({undo!r}), the policy as it was")
        e.close_project()
        e.open_project(path)
        settle(0.5)
        c.expect(e.ai_policy()["level"] == "none" and e.ai_policy()["locked"], f"reopened, as set ({e.ai_policy()})")
        e.set_ai_policy(level="local", unlock="pass-word", keep_locked=True)

        print("== the engine's backstop")
        c.expect(add({"gen.where": "local", "editbrain.name": "made here"}) == "in", "local: a clip made here comes in")
        got = add({"gen.where": "elsewhere"})
        c.expect(got.startswith("refused") and "service" in got, f"local: a clip made by a service is refused ({got[:90]})")
        got = add({"synth.recipe": {"engine": "elevenlabs"}})
        c.expect(got.startswith("refused"), f"local: speech made by ElevenLabs is refused ({got[:60]})")
        e.set_ai_policy(level="none", unlock="pass-word", keep_locked=True)
        got = add({"gen.where": "local"})
        c.expect(got.startswith("refused") and "no AI" in got, f"none: a clip made here too ({got[:60]})")
        c.expect(add({"editbrain.name": "a plain clip"}) == "in", "a plain clip always comes in")

        print("== the engine's dialogue commands, under none and local")
        from editbrain.client import EngineError
        for what, fn in (("a line fixed", lambda: e.fix_line(1, 0, "hi")),
                         ("a voice-over", lambda: e.make_voice_over(1, 0, "hi", {"kind": "built-in", "id": "f1"})),
                         ("a voice designed", lambda: e.design_voice("a low voice")),
                         ("a voice service's price", lambda: e.quote_voice("elevenlabs", "hi")),
                         ("a voice by a service", lambda: e.fix_line(1, 0, "hi", made_by="elevenlabs"))):
            try:
                fn()
                c.expect(False, f"{what}: refused")
            except EngineError as ex:
                c.expect("no AI" in str(ex), f"{what}: refused by the engine, saying why ({str(ex)[:70]})")
        c.expect("no AI" in e.voices()["why_not"], "voices says why no speech is made here")
        e.set_ai_policy(level="local", unlock="pass-word", keep_locked=True)
        try:
            e.fix_line(1, 0, "hi", made_by="elevenlabs")
            c.expect(False, "local: a voice by a service refused")
        except EngineError as ex:
            c.expect("uses a service" in str(ex), f"local: a voice by a service refused ({str(ex)[:70]})")
        try:
            e.fix_line(1, 0, "hi")
            c.expect(False, "local: a line fixed here gets past the policy (and stops at the sequence, there being none)")
        except EngineError as ex:
            c.expect("AI" not in str(ex), f"local: a line fixed here gets past the policy ({str(ex)[:70]})")
        c.expect(e.voices()["why_not"] == "", "local: voices says speech is made here")
        e.set_ai_policy(level="none", unlock="pass-word", keep_locked=True)

        print("== generation, under none")
        for what, fn in (("a service's price", lambda: e.quote_generate("anything")),
                         ("a shot made here", lambda: e.generate("anything", "a road"))):
            try:
                fn()
                c.expect(False, f"{what}: refused")
            except EngineError as ex:
                c.expect("no AI" in str(ex), f"{what}: refused, saying why ({str(ex)[:70]})")
            except Exception as ex:  # noqa: BLE001
                c.expect(False, f"{what}: refused by the policy, not {type(ex).__name__}: {ex}")
        from editbrain_ai import __main__ as M
        from editbrain_ai import tools as TT
        server = M.build(TT.Tools(e))
        import asyncio
        try:
            asyncio.run(server.call_tool("harness", {}))
            c.expect(False, "every connector tool refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("no AI" in str(ex), f"every connector tool refused ({str(ex)[:70]})")
        from editbrain_ai import assistant as AS
        told = []
        convo = AS.Conversation(server, lambda kind, **kw: told.append((kind, kw)), make_client=lambda: None)
        convo.send("make me a shot")
        c.expect(told and told[0][0] == "error" and "no AI" in told[0][1].get("message", ""), f"the Assistant says why and stops ({told[:1]})")

        print("== the shell")
        settle(0.3)
        U.refresh_badges(sh)
        badge = sh.windows[0].ai_badge
        c.expect(badge.isVisible() and badge.text() == "🔒 No AI", f"the badge at the foot says it, and the lock ({badge.text()!r})")
        names = [n for _q, n in sh.menu_items]
        c.expect("project.ai_policy" in names, "AI ▸ AI in this production… is on the menu")
        q = next(q for q, n in sh.menu_items if n == "gen.shot")
        q.parent().aboutToShow.emit()
        c.expect(not q.isEnabled() and "no AI" in q.toolTip(), f"AI ▸ Generate a shot… grayed on its menu, saying why ({q.toolTip()[:60]})")
        said = []
        real_say = sh.say
        sh.say = lambda t: said.append(t)
        A.run(ctx, "gen.shot")
        sh.say = real_say
        c.expect(said and "no AI" in said[0] and getattr(sh, "make_box", None) is None, f"and refused if run ({said[:1]})")
        box = A.ACTIONS["project.ai_policy"].fn(ctx)
        settle(0.3)
        c.expect(box is not None and box.isVisible() and box.secret.isVisible() and not box.pw1.isVisible(), "its box opens: locked, it asks for the password")
        box.level.set_value("services")
        box.secret.setText("not it")
        box.apply()
        settle(0.1)
        c.expect(box.error.isVisible() and e.ai_policy()["level"] == "none", f"a wrong password: said in the box ({box.error.text()[:60]})")
        box.secret.setText("pass-word")
        box.keep.setChecked(False)
        box.apply()
        settle(0.2)
        c.expect(not box.isVisible() and e.ai_policy() == {**e.ai_policy(), "level": "services", "locked": False} and badge.text() == "AI: this machine and services",
                 f"the password, Keep it locked off: This machine and services, unlocked ({e.ai_policy()}, {badge.text()!r})")
        box = A.ACTIONS["project.ai_policy"].fn(ctx)
        settle(0.2)
        box.level.set_value("local")
        box.lock.setChecked(True)
        box.pw1.setText("abcd")
        box.pw2.setText("abcd")
        box.apply()
        settle(0.2)
        c.expect(box.isVisible() and box.code_box.isVisible() and len(box.code.text()) == 24 and box.apply_button.text() == "Done" and e.ai_policy()["locked"],
                 f"Lock it with a password: the recovery code shown once, Done ({box.code.text()})")
        box.apply()
        settle(0.1)
        c.expect(not box.isVisible(), "Done closes it")
        A.run(ctx, "window.dialogue")
        settle(0.8)
        host = sh.widgets.get("dialogue")
        d = host.instance if host is not None else None
        if d is not None:
            d.fill_voices()
            items = [(d.engine_box.itemText(i), d.engine_box.model().item(i).isEnabled()) for i in range(d.engine_box.count())]
            services = [t for t, on in items if not t.startswith("This machine")]
            c.expect(items and items[0] == ("This machine", True) and all(not on and "not in this production" in t for t, on in items[1:]),
                     f"under local, Dialogue's Made by lists the services grayed ({items})")
            _ = services
        else:
            c.expect(False, "Dialogue opens")
    finally:
        if sh is not None:
            try:
                sh.quit()
            except Exception:  # noqa: BLE001
                pass
        try:
            e.close_project()
            if before:
                e.open_project(before)
        except Exception:  # noqa: BLE001
            pass
        if saved.get(LAYOUT) is not None:
            e.set_preference(LAYOUT, saved[LAYOUT])
    print(f"AI policy check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
