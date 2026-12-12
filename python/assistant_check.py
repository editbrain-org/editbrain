"""The Assistant panel, with a stand-in for Claude (no key, no network, no cost).

    .venv/bin/python python/assistant_check.py --dir /tmp/assistant

A sequence of a camera clip on the record monitor. The shell opens the Assistant from
Window ▸ Panels (window.assistant): docked down the window's right, its model Claude
Opus 5.5 and Helper on. A keyring of the check's own stands in for the system's.
- No key kept: the panel asks for one; typed and kept, it is in the keyring, not in
  editbrain's settings. Forgotten and asked for again, the card shows the terminal
  command that keeps it instead (secret-tool; macOS's security), Copy copies it, and Check again finds a
  key kept that way.
- "What's open?": Claude (scripted) calls status, then answers. A chip names the tool,
  the answer comes into a bubble as it streams; the request was Opus 5.5 with adaptive
  thinking, refusal fallbacks ("default"), prompt caching, the connector's tools (sorted)
  and offer_choice, each streaming its input; the tool's result went back with its id,
  the history only ever added to.
- Claude was told the primer (docs/ai-primer.md), every action and the harness first.
- "Cut at frame 100": Claude calls edit with an AddEdit; it comes back at once, the
  preview open and its card up, and Claude says what it changes while it plays. Show
  each puts the record monitor at the cut; Keep keeps it, one undo step, the panel says
  so, and Claude is told with the next words.
- "Call the camera clip Camera A": a second edit while the preview is open is refused;
  the card lists the rename in words (“cam” → “Camera A”); Show each, with nothing
  changed on the timeline, chooses the clip in its bin; Drop leaves its name as it was.
- Claude runs bin.show itself and the clip is chosen in its bin.
- "Have the timeline scroll with the playhead": change_interface applies it at once, a
  card lists it, Put back puts it back; the interface size is refused.
- "Make an opening shot": Claude asks with offer_choice; the card shows each option with
  its cost and Neither; picking the first tells Claude which.
- A refusal and a cut-off answer are said in the panel, the tool of a cut-off answer not
  run. Debug mode starts a new conversation whose tools include the logs.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["EDITBRAIN_CHECK"] = "1"
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import key_label  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

F = 705_600_000 * 1001 // 24000


class Block:
    """A content block as the SDK gives one: attributes, and to_dict."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def to_dict(self):
        return dict(self.__dict__)


class Message:
    def __init__(self, blocks, stop):
        self.content, self.stop_reason, self.stop_details = blocks, stop, None


class Stream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @property
    def text_stream(self):
        for b in self.msg.content:
            if b.type == "text":
                for i in range(0, len(b.text), 7):  # in pieces, as a stream comes
                    yield b.text[i:i + 7]

    def get_final_message(self):
        return self.msg


class Fake:
    """Claude, scripted: each call takes the next reply; every request is kept."""

    def __init__(self):
        self.replies, self.requests = [], []
        fake = self

        class Messages:
            def stream(self, **params):
                fake.requests.append({**params, "messages": [dict(m) for m in params["messages"]]})
                return Stream(fake.replies.pop(0))

        class Beta:
            messages = Messages()
        self.beta = Beta()


def text(t, stop="end_turn"):
    return Message([Block(type="text", text=t)], stop)


def use(name, args, uid, stop="tool_use"):
    return Message([Block(type="text", text="One moment."), Block(type="tool_use", id=uid, name=name, input=args)], stop)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    import keyring
    import keyring.backend
    from PySide6 import QtWidgets

    class Kept(keyring.backend.KeyringBackend):
        priority = 1
        store = {}

        def get_password(self, service, user):
            return self.store.get((service, user))

        def set_password(self, service, user, password):
            self.store[(service, user)] = password

        def delete_password(self, service, user):
            self.store.pop((service, user), None)
    keyring.set_keyring(Kept())
    # macOS: the key goes through the login keychain's `security`, not keyring
    # (editbrain.mac_keychain): the same stand-in takes its place, so the user's own keychain
    # (and a key of theirs kept in it under editbrain's name) is never written or read.
    from editbrain import mac_keychain
    mac_keychain.get = lambda service, account: Kept.store.get((service, account))
    mac_keychain.put = lambda service, account, key, label: Kept.store.__setitem__((service, account), key.strip())
    mac_keychain.forget = lambda service, account: Kept.store.pop((service, account), None)
    # No service is asked for its models by this check: the lists stay as the code has them.
    from editbrain_ai import services as _SV

    def _none(service, base=None, key=None):
        raise OSError("not asked in a check")
    _SV.list_models = _none
    if os.path.exists(_SV.kept_file()):
        os.remove(_SV.kept_file())
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        os.environ.pop(k, None)

    from editbrain_ai import assistant as AI
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=10.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            v = test()
            if v:
                return v
            time.sleep(0.01)
        return None

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        seq, clip = cut(e, a.dir)
        dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": [clip]}, label="Dailies")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.0)

        print("== opened")
        A.run(A.Context(sh, sh.focused_panel()), "window.assistant")
        settle(1.0)
        h = sh.widgets.get("assistant")
        p = h.instance if h is not None else None
        c.expect(p is not None and p.model.currentData() == "claude-opus-5-5" and p.helper.isChecked(),
                 "Window ▸ Panels ▸ Assistant opens it, Claude Opus 5.5 and Helper chosen")
        win = sh.windows[0]
        right = h.mapTo(win, h.rect().topRight()).x() if h is not None else 0
        c.expect(h is not None and abs(right - win.centralWidget().width()) < 40, f"docked down the window's right (its right edge at {right} of {win.centralWidget().width()})")
        c.expect(sh.key_text("window.assistant") == key_label("Ctrl+Alt+A"), f"on Ctrl+Alt+A ({sh.key_text('window.assistant')!r})")

        print("== the key")
        c.expect(p.key_card is not None, "with no key kept, it asks for one")
        field = p.key_card.findChild(QtWidgets.QLineEdit)
        field.setText("sk-ant-check")
        p.key_card.buttons[0].click()
        settle(0.2)
        c.expect(AI.api_key() is None and "only 12 characters" in p.key_card.heading.text(), f"a paste come in short is refused, saying so ({p.key_card.heading.text()[:80]})")
        CHECK_KEY = "sk-ant-check-" + "0" * 40
        field.setText(CHECK_KEY)
        p.key_card.buttons[0].click()
        settle(0.2)
        prefs = str(e.preferences(""))
        c.expect(AI.api_key() == CHECK_KEY and CHECK_KEY not in prefs, "kept in the keyring, not in editbrain's settings")
        # Or kept from a terminal with the system's own tool, editbrain never seeing it typed.
        p.forget_key()
        p.set_key()
        settle(0.2)
        card = p.key_card
        shown = card.command.text() if card is not None else ""
        c.expect(shown == AI.STORE_COMMAND and ("security add-generic-password" in shown if sys.platform == "darwin" else shown.startswith("secret-tool store ")) and AI.api_key() is None,
                 f"forgotten, the card shows the terminal command that keeps it instead ({shown!r})")
        copy = next((b for b in card.findChildren(QtWidgets.QPushButton) if b.text() == "Copy"), None) if card else None
        if copy is not None:
            copy.click()
        c.expect(QtWidgets.QApplication.clipboard().text() == shown, "Copy puts it on the clipboard")
        again = next((b for b in card.buttons if b.text() == "Check again"), None) if card else None
        again.click()
        c.expect(p.key_card is card and "No key in the keyring yet" in card.heading.text(), "Check again with none kept says so")
        Kept.store[("editbrain", "anthropic_api_key")] = "sk-ant-terminal"  # as secret-tool keeps it
        again.click()
        c.expect(p.key_card is None and AI.api_key() == "sk-ant-terminal" and "found" in card.heading.text(), "kept from the terminal, Check again finds it")

        fake = Fake()
        p.make_client = lambda: (lambda: fake)
        p.convo = None

        def turn(words, replies, secs=20):
            fake.replies.extend(replies)
            n = len(fake.requests)
            p.box.setText(words)
            p.send()
            got = until(lambda: not p.busy() and len(fake.requests) >= n + len(replies), secs)
            settle(0.3)  # the thread's last steps come through the panel's queue
            return got

        def texts():
            out = []
            for i in range(p.list.count()):
                lay = p.list.itemAt(i).layout()
                for j in range(lay.count() if lay is not None else 0):
                    w = lay.itemAt(j).widget()
                    if isinstance(w, QtWidgets.QLabel):
                        out.append(w.text())
                    elif w is not None:
                        out += [x.text() for x in w.findChildren(QtWidgets.QLabel)]
            return out

        print("== a question")
        done = turn("What's open?", [use("status", {}, "t1"), text("A sequence on the record monitor, cut from the camera clip.")])
        c.expect(done is not None, "answered")
        r = fake.requests[0] if fake.requests else {}
        names = [t["name"] for t in r.get("tools", [])]
        c.expect(r.get("model") == "claude-opus-5-5" and r.get("thinking") == {"type": "adaptive"} and r.get("fallbacks") == "default"
                 and r.get("betas") == ["server-side-fallback-2026-07-01"] and r.get("cache_control") == {"type": "ephemeral"},
                 f"Opus 5.5, adaptive thinking, refusal fallbacks, prompt caching ({r.get('model')}, {r.get('thinking')}, {r.get('fallbacks')}, {r.get('betas')})")
        c.expect("status" in names and "edit" in names and names[-1] == "offer_choice" and names[:-1] == sorted(names[:-1])
                 and all(t.get("eager_input_streaming") for t in r.get("tools", [])),
                 f"the connector's tools, sorted, and offer_choice, each streaming its input ({len(names)})")
        r2 = fake.requests[1] if len(fake.requests) > 1 else {"messages": []}
        last = r2["messages"][-1] if r2["messages"] else {}
        c.expect(last.get("role") == "user" and last["content"][0]["type"] == "tool_result" and last["content"][0]["tool_use_id"] == "t1",
                 "the tool's result went back with its id")
        c.expect(r2["messages"][:len(r["messages"])] == r["messages"], "the history only added to")
        shown = texts()
        c.expect("status" in shown and any(s.startswith("A sequence on the record monitor") for s in shown),
                 f"a chip names the tool; the answer streamed into a bubble ({shown[-3:]})")

        # Your question as wide as its words, up to 86% of the chat: a wrapping label
        # beside a stretch shrank to a thin column. (Long enough to wrap in any system's font:
        # in Windows' the first sentence alone fits on one line.)
        Bubble = sys.modules[type(p).__module__].Bubble  # the panel's own (imported again, it registers twice)
        long_q = ("Could you find every take where she looks at the window before the line, and put them in a new bin for me please? "
                  "Then mark the ones where she says it twice, and leave out the takes from the second camera.")
        turn(long_q, [text("Looking.")])
        mine = [b for b in p.right_bubbles if isinstance(b, Bubble) and b.raw == long_q]
        most = int(p.scroll.viewport().width() * 0.86)
        c.expect(mine and mine[0].width() >= most - 4,
                 f"a long question fills the chat's width before wrapping ({mine[0].width() if mine else None} of {most} px)")
        short = [b for b in p.right_bubbles if isinstance(b, Bubble) and b.raw == "What's open?"]
        c.expect(short and short[0].height() < 2.2 * short[0].fontMetrics().height() + 24, f"a short one stays one line ({short[0].height() if short else None} px high)")

        system = r.get("system", [{}])[0].get("text", "") if r else ""
        c.expect("# editbrain, for an AI working beside an editor" in system and "## The actions" in system and "`bin.show`" in system
                 and "# For an AI working on a running editbrain" in system,
                 f"told the primer, every action and the harness first ({len(system)} characters)")

        print("== an edit, as a preview, Claude talking while it plays")
        tl = e.timeline(seq)
        v1, a1 = tl["tracks"][0]["id"], tl["tracks"][1]["id"]
        pieces = len(tl["tracks"][0]["items"])
        done = turn("Cut at frame 100", [use("edit", {"label": "Cut at 100", "commands": [{"name": "AddEdit", "fields": {"tracks": [v1, a1], "at": 100 * F}}]}, "t2"),
                                         text("That cuts V1 and A1 at frame 100: it's playing now, keep or drop it.")])
        card = p.preview_card
        res = fake.requests[-1]["messages"][-1]["content"][0] if fake.requests else {}
        c.expect(done is not None and card is not None and e.status().preview.open and '"open": true' in res["content"][0]["text"],
                 f"edit comes back at once, the preview open and its card up ({card and card.heading.text()})")
        c.expect(any(s.startswith("That cuts V1 and A1") for s in texts()), "so Claude says what it changes while it plays")
        if card is not None:
            p.show_each()
            settle(0.4)
            c.expect(p.places == [100] and e.status().frame == 100, f"Show each puts the record monitor at the cut ({p.places}, frame {e.status().frame})")
            card.buttons[0].click()
            until(lambda: not e.status().preview.open, 10)
            settle(0.4)
            c.expect(e.project()["undo"] == "Cut at 100" and len(e.timeline(seq)["tracks"][0]["items"]) == pieces + 1 and any(s.startswith("Kept “Cut at 100”") for s in texts()),
                     f"Keep keeps it, one undo step named for it, and the panel says so ({e.project()['undo']!r})")
            turn("Thanks", [text("You're welcome.")])
            said = fake.requests[-1]["messages"][-1]["content"] if fake.requests else ""
            c.expect(isinstance(said, str) and said.startswith("[The person kept your preview “Cut at 100”"), f"Claude is told it was kept with the next words ({str(said)[:70]!r})")

        print("== a rename, listed; one preview at a time")
        name_was = (e.objects(ids=(clip,))[0].get("props") or {}).get("editbrain.name")
        rename = {"label": "Rename the camera clip", "commands": [{"name": "SetProperty", "fields": {"target": clip, "key": "editbrain.name", "value_json": "\"Camera A\""}}]}
        turn("Call the camera clip Camera A", [use("edit", rename, "t5"), use("edit", {"label": "And another", "commands": [{"name": "AddEdit", "fields": {"tracks": [v1], "at": 50 * F}}]}, "t6"),
                                              text(f"That renames “{name_was}” to “Camera A”.")])
        second = fake.requests[-1]["messages"][-1]["content"][0] if fake.requests else {}
        c.expect(second.get("is_error") and "a preview is open already" in second["content"][0]["text"], "a second edit while one is open is refused")
        card = p.preview_card
        listing = getattr(card, "listing", None)
        c.expect(listing is not None and listing.text() == f"“{name_was}” → “Camera A”", f"the card lists the change in words ({listing.text() if listing else None!r})")
        if card is not None:
            p.show_each()
            settle(0.5)
            pane = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == dailies), None)
            c.expect(pane is not None and pane.chosen() == [clip], f"Show each, with nothing changed on the timeline, chooses the clip in its bin ({pane and pane.chosen()})")
            card.buttons[1].click()
            until(lambda: not e.status().preview.open, 10)
            settle(0.4)
            now = (e.objects(ids=(clip,))[0].get("props") or {}).get("editbrain.name")
            c.expect(now == name_was and any(s.startswith("Dropped “Rename the camera clip”") for s in texts()), f"Drop leaves its name as it was ({now!r})")

        print("== bin.show, for Claude to point")
        turn("Which clip is that?", [use("run_action", {"name": "bin.show", "args": {"ids": [clip]}}, "t7"), text("That one, chosen in Dailies.")])
        res = fake.requests[-1]["messages"][-1]["content"][0] if fake.requests else {}
        pane = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == dailies), None)
        c.expect(not res.get("is_error") and pane is not None and pane.chosen() == [clip], f"Claude can choose the clip in its bin itself ({res.get('content', [{}])[0].get('text', '')[:60]})")

        print("== an interface change, kept or put back")
        e.set_preference("timeline.follow", remove=True)
        turn("Have the timeline scroll with the playhead", [use("change_interface", {"label": "Timeline scrolls with play", "changes": [{"key": "timeline.follow", "value": "scroll"}]}, "t8"),
                                                            text("The timeline now scrolls with the playhead.")])
        ic = getattr(p, "interface_card", None)
        lines = ic.listing.text() if ic is not None else ""
        c.expect(ic is not None and e.preferences("timeline.follow").get("timeline.follow") == "scroll" and lines == 'timeline.follow: (none) → scroll',
                 f"applied at once, a card listing it ({lines!r})")
        if ic is not None:
            ic.buttons[1].click()
            settle(0.4)
            c.expect("timeline.follow" not in e.preferences("timeline.follow") and getattr(p, "interface_card", None) is None, "Put back puts it back")
        turn("Change the interface size", [use("change_interface", {"label": "bigger", "changes": [{"key": "shell.scale", "value": 150}]}, "t9"), text("I can't change that one.")])
        res = fake.requests[-1]["messages"][-1]["content"][0] if fake.requests else {}
        c.expect(res.get("is_error") and "not an interface setting an AI may change" in res["content"][0]["text"], "the interface size, which restarts the interface, is refused")

        print("== a choice with a cost")
        fake.replies.append(use("offer_choice", {"question": "Where should it be made?", "options": [{"label": "This machine", "cost": "free, about 4 min"},
                                                                                                    {"label": "Kling", "cost": "about $0.45"}]}, "t3"))
        p.box.setText("Make an opening shot")
        p.send()
        cc = until(lambda: p.choice_cards[-1] if p.choice_cards else None, 10)
        labels = [b.text() for b in cc.buttons] if cc else []
        c.expect(labels == ["This machine · free, about 4 min", "Kling · about $0.45", "Neither"], f"each option with its cost, and Neither ({labels})")
        if cc:
            fake.replies.append(text("Making it on this machine."))
            cc.buttons[0].click()
            until(lambda: not p.busy(), 10)
            settle(0.3)
            told = fake.requests[-1]["messages"][-1]["content"][0]["content"][0]["text"] if fake.requests else ""
            c.expect(told == "The person chose: This machine", f"picking one tells Claude ({told!r})")

        print("== a refusal, a cut-off answer, Debug")
        turn("Something it won't do", [text("", stop="refusal")])
        c.expect(any(s.startswith("Claude declined") for s in texts()), "a refusal is said")
        turn("Something long", [use("edit", {"label": "half", "commands": []}, "t4", stop="max_tokens")])
        c.expect(any("nothing was run" in s for s in texts()) and not e.status().preview.open, "a cut-off answer is said, its tool not run")
        turn("Go on", [text("Shorter this time.")])
        answered = [b.get("tool_use_id") for m in fake.requests[-1]["messages"] if isinstance(m["content"], list)
                    for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
        c.expect("t4" in answered, f"the cut-off tool call was answered (not run), so the conversation goes on ({answered[-3:]})")
        p.debug.click()
        settle(0.2)
        turn("Why did that frame drop?", [text("Let me look.")])
        names = [t["name"] for t in fake.requests[-1]["tools"]] if fake.requests else []
        c.expect(p.mode() == "debug" and "log" in names and len(fake.requests[-1]["messages"]) == 1, f"Debug: a new conversation, its tools with the logs ({'log' in names})")
        # New conversation, a button in the panel's header: the conversation forgotten,
        # only its note left, and the next question starts afresh.
        p.new_button.click()
        settle(0.2)
        rows = p.list.count() - 1  # (the stretch at the foot)
        turn("Hello again", [text("Hello.")])
        c.expect(rows == 1 and p.convo is not None and len(fake.requests[-1]["messages"]) == 1,
                 f"New conversation clears the panel ({rows} rows) and starts afresh")

        print("== the other services' models")
        from editbrain_ai import services as SV
        services = [p.service_box.itemData(i) for i in range(p.service_box.count())]
        ids = [p.model.itemData(i) for i in range(p.model.count())]
        c.expect(services == list(SV.SERVICES) and p.service() == "claude" and ids[:3] == [m for m, _ in SV.SERVICES["claude"]["models"]],
                 f"a list of the services, and beside it the chosen one's models ({services}, {ids})")
        os.environ.pop("GEMINI_API_KEY", None)
        p.service_box.setCurrentIndex(services.index("gemini"))
        settle(0.3)
        ids = [p.model.itemData(i) for i in range(p.model.count())]
        c.expect(ids == [m for m, _ in SV.offered("gemini")] and p.model.currentData() == "gemini-4-carbon", f"choosing a service lists its models, the first chosen ({ids})")
        card = p.key_card
        c.expect(e.preferences("assistant.model").get("assistant.model") == "gemini-4-carbon" and p.convo.model == "gemini-4-carbon",
                 "choosing one keeps it as the machine's preference, and the conversation goes on with it")
        c.expect(card is not None and "Gemini API key" in card.heading.text() and "gemini_api_key" in card.command.text(),
                 f"with no key kept for its service, it asks for that one ({card.heading.text()[:60] if card else None})")
        if card is not None:
            card.findChild(QtWidgets.QLineEdit).setText("gemini-check-" + "0" * 30)
            card.buttons[0].click()
            settle(0.2)
        c.expect(AI.api_key("gemini") == "gemini-check-" + "0" * 30 and AI.api_key() == "sk-ant-terminal" and p.key_card is None,
                 "its key is kept under its own name, Claude's untouched")
        # Chosen by script, as SetPreference does it: the panel follows at the next words.
        e.set_preference("assistant.model", "claude-sonnet-5-5")
        turn("Still there?", [text("Yes.")])
        c.expect(p.model.currentData() == "claude-sonnet-5-5" and fake.requests[-1]["model"] == "claude-sonnet-5-5",
                 f"a model chosen by script is the one the next words go to ({p.model.currentData()}, {fake.requests[-1]['model']})")
        try:
            p.use_model("nobody:x")
            c.expect(False, "a model no service has is refused")
        except ValueError:
            c.expect(e.preferences("assistant.model").get("assistant.model") == "claude-sonnet-5-5", "a model no service has is refused, the choice left as it was")
        # The service's own list, asked with its key: the picker follows it.
        real = SV.list_models
        SV.list_models = lambda service, base=None, key=None: ([("gemini-4-carbon", "gemini-4-carbon"), ("gemini-5-neon", "gemini-5-neon")], False)
        try:
            p.use_model("gemini-4-carbon")
            asked = p.ask_models()
            until(lambda: not p.asking, 5)
            settle(0.2)
            ids = [p.model.itemData(i) for i in range(p.model.count())]
            c.expect(asked and ids == ["gemini-4-carbon", "gemini:gemini-5-neon"] and p.model.currentData() == "gemini-4-carbon",
                     f"asked for its models, the picker shows the service's own list, the choice kept ({ids})")
            p.model.setCurrentIndex(1)
            settle(0.2)
            c.expect(e.preferences("assistant.model").get("assistant.model") == "gemini:gemini-5-neon" and p.convo.model == "gemini:gemini-5-neon",
                     "a model only the service lists is chosen as any other")
            p.service_box.setCurrentIndex(services.index("claude"))
            settle(0.2)
            p.service_box.setCurrentIndex(services.index("gemini"))
            settle(0.2)
            c.expect(p.model.currentData() == "gemini:gemini-5-neon", "back to a service, its model is the one last used with it")
        finally:
            SV.list_models = real
        e.set_preference("assistant.model", "claude-opus-5-5")
        p.follow_model("claude-opus-5-5")
        os.remove(SV.kept_file())
        e.set_preference("assistant.model", remove=True)
    finally:
        if sh is not None:
            sh.quit()
            settle(0.3)
    print(f"Assistant check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
