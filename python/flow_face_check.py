"""Flow's canvas (docs/second-shells.md, shells/flow/).

    .venv/bin/python python/flow_face_check.py --dir /tmp/flow_face

- Switched to Flow: the source over the record monitor down a side column, the canvas
  beside them showing the record monitor's sequence as cards, one a piece, numbered in
  cut order, a gap an empty card with its length.
- The first time, the cards wrap into rows in cut order, within the canvas's width.
- Each card's band: its clip's length, the stretch this piece uses lit.
- A plain drag only places a card: the cut is as it was, the place kept with the
  sequence (its view value) and there again after a switch away and back.
- A plain drag let go on the thread still only places it.
- Alt+dragged, a card comes out of the flow (its wires let go, the cards either side
  joined, the place nearest it lit); let go, it moves there in the cut with the sound cut
  with it, one undo step; Esc during the drag puts it back. Let go far from the thread,
  it goes to the place nearest.
- Re-tying: a card's knot let go on the thread between two others moves it there in
  the cut, the card staying where it is; let go elsewhere, nothing changes.
- A click puts the record monitor on the piece's first frame.
- Cards by length: each as wide as its piece is long.
- Scenes: from a take's name, or grouped by hand; each outlined; folded into one stack
  on the thread and opened again; a scene moved as one undo step, a sound running over
  its edge cut there and said.
- Billboards: a closed scene's card shows a color or one of its own shots' pictures with
  text in place of its first shot's picture; every scene given one at once, a scene's own
  kept over it; undone on the canvas; removed one by one and all together.
- Cards cut from one clip are joined by faint links. A card says "N layers" with pictures
  over it on tracks above, and "sound" with its sound cut with it. A chosen card's source
  opens under it: its clip's uses in this cut at once, and in another sequence when they
  are read (asked aside, a dim row meanwhile).
- Layers as threads: a picture on V2 is a card above the piece it lies on, tied to it,
  following it; stacked again, only the badge.
- A card's sound badge opens its sound under it (a row a track, with its waveform), and
  closes it again.
- Find: a clip by its name (Bins), a marker by its name and note, results grouped by
  kind under the header's field; a result dropped on the canvas is a loose card.
- The shelf: a clip dropped on it goes onto it; it stays at the canvas's foot as the
  canvas scrolls; a card dragged off it is loose.
- A join chosen on the thread: the record monitor on its cut, a band round the two
  cards; trimmed in trim mode, the timeline's (on a page of its own), and out again.
- Clips taken into the working set are loose cards (their marked stretch), kept with the
  sequence. Let go on a gap's card, one fills the gap; on a card in the cut, it replaces
  that piece at the same length from its own in; on the thread between two cards, it is
  inserted there. Each is one undo step.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, F, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.", "flow.map")
    sh = None
    try:
        from PySide6 import QtCore, QtGui, QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import shells as S
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        from editbrain_shell.shells.flow import canvas as FC
        from editbrain_shell.shells.flow import map as MAPS

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.003)

        def until(f, secs=5):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if f():
                    return True
                time.sleep(0.005)
            return False

        seq, clip = cut(e, a.dir)
        tl = e.timeline(seq)
        v1 = next(t for t in tl["tracks"] if t["label"] == "V1")
        end = v1["end"]
        # Five more pieces, one after a gap of 24 frames.
        lengths = [48, 24, 72, 36, 60]
        at = end
        for i, n in enumerate(lengths):
            if i == 3:
                at += 24 * F
            e.edit_source("overwrite", seq, clip, ["V1", "A1"], (200 + i * 150) * F, n * F, at)
            at += n * F
        # A picture over the second piece, on V2, and another sequence using the clip.
        e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, clip, ["V1"], 900 * F, 12 * F, 2400 * F + 6 * F, patch={"V1": next(
            t["id"] for t in e.timeline(seq)["tracks"] if t["label"] == "V2")})
        other = e.add_sequence("other cut", (24000, 1001))
        e.add_track(other, "video", "V1")
        e.edit_source("overwrite", other, clip, ["V1"], 1500 * F, 40 * F, 0)
        e.set_preference(S.FACE_LAYOUTS, remove=True)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.5)

        def order():
            t = e.timeline(seq)
            return [it["id"] for it in sorted(next(x for x in t["tracks"] if x["label"] == "V1")["items"], key=lambda it: it["start"])]

        print("== to Flow")
        A.run(A.Context(sh, None), {"action": "shell.use_face", "args": {"name": "flow"}})
        settle(1.0)
        h = sh.widgets.get("flow")
        cv = h.instance if h is not None else None
        until(lambda: cv is not None and len(cv.cards) >= 7)
        src, rec = sh.widgets["source"], sh.widgets["record"]
        c.expect(cv is not None and src.mapTo(sh.windows[0], src.rect().topLeft()).y() < rec.mapTo(sh.windows[0], rec.rect().topLeft()).y()
                 and h.mapTo(sh.windows[0], h.rect().topLeft()).x() > rec.mapTo(sh.windows[0], rec.rect().topLeft()).x(),
                 "the source over the record monitor down the side, the canvas beside them")
        drawn = []
        real_moved = cv.thread_moved
        cv.thread_moved = lambda *a, **k: drawn.append(1) or real_moved(*a, **k)
        try:
            cv.read()
        finally:
            del cv.thread_moved
        c.expect(len(cv.cards) == 7 and 1 <= len(drawn) <= 3, f"read again, its cards are laid as one: the thread drawn after, not at each card ({len(drawn)} times for {len(cv.cards)} cards)")
        kinds = [x.entry["kind"] for x in cv.cards]
        c.expect(len(cv.cards) == 7 and kinds.count("gap") == 1 and kinds[4] == "gap" and [x.entry["no"] for x in cv.cards] == list(range(1, 8)),
                 f"a card a piece, numbered in cut order, the gap an empty card ({kinds})")
        gap = cv.cards[4]
        c.expect(gap.entry["dur"] == 24 * F and cv.length_text(gap.entry["dur"]) == "1:00", f"with its length ({cv.length_text(gap.entry['dur'])})")
        room = cv.view.viewport().width()
        rows = {round(x.y()) for x in cv.cards}
        c.expect(all(x.x() + x.width() <= room for x in cv.cards) and all(
            (b.y() > a_.y()) or (b.y() == a_.y() and b.x() > a_.x()) for a_, b in zip(cv.cards, cv.cards[1:])),
            f"wrapped into rows in cut order within the canvas ({len(rows)} rows, {room} wide)")
        first = cv.cards[0].entry
        c.expect(first["clip_length"] > 0 and first["source_in"] + first["dur"] <= first["clip_length"],
                 "each card's band: its clip's length and the stretch it uses")

        print("== the bin column")
        from editbrain_shell import shells as S2
        strip = sh.windows[0].tool_strip
        col = next((st for st in sh.stacks() if st.isAncestorOf(sh.widgets["bins"])), None) if "bins" in sh.widgets else None
        c.expect(col is not None and not col.isHidden() and sh.widgets["bins"].mapTo(sh.windows[0], QtCore.QPoint(0, 0)).x() > h.mapTo(sh.windows[0], QtCore.QPoint(0, 0)).x(),
                 "the bins in a column on the right of the canvas")
        c.expect(strip.buttons["bins"].isChecked(), "Bins lit on the tool strip")
        wide = h.width()
        strip.clicked("history", "window.history")
        settle(0.3)
        c.expect(strip.showing() == "history" and strip.buttons["history"].isChecked() and strip.buttons["history"].isVisible(),
                 "Undo history over the bins in the column, its button lit and staying on the strip")
        strip.clicked("history", "window.history")
        settle(0.3)
        c.expect(col.isHidden() and h.width() > wide and not strip.buttons["history"].isChecked() and not strip.buttons["bins"].isChecked(),
                 f"clicked again: the column closed, the canvas wider ({wide} → {h.width()})")
        strip.bins_clicked()
        settle(0.3)
        c.expect(not col.isHidden() and col.currentIndex() == 0 and strip.buttons["bins"].isChecked(), "Bins: the column open on the bins")
        c.expect(abs(h.width() - wide) <= 2, f"open again, the canvas is as wide as it was ({wide} → {h.width()})")
        strip.bins_clicked()
        settle(0.3)
        c.expect(col.isHidden(), "Bins lit, clicked again: closed")
        A.run(A.Context(sh, None), "window.history")
        settle(0.3)
        c.expect(not col.isHidden() and strip.showing() == "history", "a tool asked for by a key or a menu opens the column")
        strip.clicked("history", "window.history")
        settle(0.2)
        closed = [n for w in sh.snapshot()["windows"] for pg in w["pages"] for n in [pg["root"]] if '"closed": true' in __import__("json").dumps(n)]
        c.expect(bool(closed), "a closed column is kept closed in the layout")
        strip.bins_clicked()
        settle(0.3)
        old = {"face": "flow", "windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "maximized", "page": 0, "pages": [
            {"title": "Flow", "root": L.split("h", [L.tabs(L.panel("record", "monitor", "Record", monitor="record")),
                                                  L.tabs(L.panel("flow", FC.KIND, "Flow"), L.panel("projects", "projects", "Projects"))], [700, 2300])}]}]}
        fit = L.lasting(S2.FACES["flow"].fitted(old))
        where = {t["kind"]: path for _, root in [(0, fit["windows"][0]["pages"][0]["root"])] for path, g in L.groups(root) for t in g["tabs"]}
        c.expect("bins" in where and "projects" not in where and "flow.canvas" in where,
                 f"a Flow layout kept from before, with no bins and the old Projects tool docked: the column added, the tool gone ({where})")
        b = e.add_object("editbrain.bin", {"editbrain.name": "Flow bin", "editbrain.contents": [clip]})
        settle(0.3)
        strip.clicked("history", "window.history")
        settle(0.2)
        strip.clicked("history", "window.history")  # closed
        settle(0.2)
        A.run(A.Context(sh, None), {"action": "editbrain.find_bin", "args": {"clip": clip}})
        settle(0.6)
        bid = next((pid for pid, x in sh.widgets.items() if x.panel["kind"] == "bin" and x.panel["args"].get("bin") == b), None)
        c.expect(bid is not None and not col.isHidden() and col.isAncestorOf(sh.widgets[bid]), "Find in bin: the column open, the clip's bin open in it")

        print("== the timeline under the canvas")
        A.run(A.Context(sh, None), {"action": "flow.timeline_under", "args": {"on": True}})
        settle(0.8)
        h = sh.widgets["flow"]
        cv = h.instance
        tlh = next((x for x in sh.widgets.values() if x.panel["kind"] == "timeline"), None)
        lay = sh.snapshot()
        same = tlh is not None and L.find(lay, tlh.panel["id"])[:2] == L.find(lay, "flow")[:2]
        below = tlh is not None and tlh.isVisible() and tlh.mapTo(sh.windows[0], QtCore.QPoint(0, 0)).y() > h.mapTo(sh.windows[0], QtCore.QPoint(0, 0)).y()
        c.expect(same and below and cv.timeline_toggle.isChecked(), "Timeline on: under the canvas on its page, the switch lit")
        A.run(A.Context(sh, None), {"action": "flow.timeline_under", "args": {"on": False}})
        settle(0.8)
        cv = sh.widgets["flow"].instance
        lay = sh.snapshot()
        apart = tlh is not None and L.find(lay, tlh.panel["id"])[:2] != L.find(lay, "flow")[:2]
        c.expect(apart and not cv.timeline_toggle.isChecked(), "off: on a page of its own again")
        c.expect(sh.widgets["flow"].isVisible() and L.find(lay, "flow")[1] == lay["windows"][L.find(lay, "flow")[0]].get("page", 0),
                 f"and the window still on the canvas's page (page {lay['windows'][0].get('page')}, the canvas on {L.find(lay, 'flow')[1]})")
        until(lambda: len(cv.cards) >= 7)

        print("== how footage is used")
        items_ = [x for x in cv.cards if x.entry["kind"] == "item"]
        c.expect(len(cv.links) == len(items_) - 1, f"cards of one clip joined by links ({len(cv.links)} for {len(items_)} cards of one clip)")
        c.expect(all(x.entry["sound"] for x in items_) and cv.cards[1].entry["layers"] == 1 and cv.cards[0].entry["layers"] == 0,
                 f"badges: sound on each, 1 layer over the second ({[x.entry['layers'] for x in items_]})")
        real_use = Engine.media_use

        def slow_use(self, *args, **kw):  # a busy engine: the other sequences' uses take a second
            time.sleep(1.0)
            return real_use(self, *args, **kw)
        Engine.media_use = slow_use
        try:
            t0 = time.perf_counter()
            cv.cards[1].setSelected(True)
            until(lambda: cv.uses is not None, 3)
            ms = (time.perf_counter() - t0) * 1000
            looking = cv.uses is not None and cv.uses.looking and len(cv.uses.rows) == 1
            c.expect(ms < 500 and looking, f"chosen while the other sequences' uses take a second: open at once ({ms:.0f} ms), this cut's row, a dim row looking for the rest")
            until(lambda: cv.uses is not None and not cv.uses.looking, 5)
        finally:
            Engine.media_use = real_use
        settle(0.2)
        rows = cv.uses.rows if cv.uses is not None else []
        c.expect(len(rows) == 2 and rows[0]["here"] and len(rows[0]["ranges"]) == len(items_) and rows[1]["name"] == "other cut",
                 f"its source opens: this cut's uses and another sequence's ({[(r['name'], len(r['ranges'])) for r in rows]})")
        cv.scene.clearSelection()
        settle(0.2)
        c.expect(cv.uses is None, "and closes when it is no longer chosen")

        print("== layers as threads")
        cv.set_layers("threads")
        settle(0.3)
        lay = cv.layer_cards
        second = cv.cards[1]
        c.expect(len(lay) == 1 and lay[0].y() < second.y() and lay[0].entry["name"].startswith("V2"),
                 f"the picture on V2 a card above the piece it lies on ({[(x.entry['name'], round(x.y())) for x in lay]})")
        c.expect(lay and cv.view.mapFromScene(lay[0].mapToScene(QtCore.QPointF(0, 0))).y() >= 0,
                 f"and it is whole in view, not cut off by the canvas's top ({cv.view.mapFromScene(lay[0].mapToScene(QtCore.QPointF(0, 0))).y() if lay else None})")
        ties = [x for x in cv.layer_lines if isinstance(x, QtWidgets.QGraphicsLineItem)]
        c.expect(len(ties) == 1, f"a dotted tie down to it ({len(ties)})")
        second.setPos(second.x() + 30, second.y())
        settle(0.2)
        c.expect(cv.layer_cards and abs(cv.layer_cards[0].x() - (second.x() + 12)) < 1, "and it follows the piece's card")
        second.setPos(second.x() - 30, second.y())
        cv.set_layers("stacked")
        settle(0.2)
        c.expect(not cv.layer_cards, "Stacked again: only the badge")

        print("== a card's sound")
        sc = cv.cards[0]
        r = sc.chip_rects.get("sound") if hasattr(sc, "chip_rects") else None
        cv.toggle_sound(sc)
        settle(0.3)
        snd = cv.sounds.get(sc.entry["key"])
        c.expect(r is not None and snd is not None and [row[0] for row in snd.rows] == ["A1"] and any(abs(v) > 0.001 for v in snd.rows[0][2]),
                 f"its sound badge opens its sound under it, each track with its waveform ({[row[0] for row in snd.rows] if snd else None})")
        knot = next((k for k in cv.knots if k.card is sc), None)
        c.expect(snd is not None and knot is not None and snd.scenePos().y() >= knot.sceneBoundingRect().bottom() - 1.5,
                 f"under the card's knot, not over it ({snd.scenePos().y() if snd else None} from {knot.sceneBoundingRect().bottom() if knot else None})")
        cv.toggle_sound(sc)
        settle(0.2)
        c.expect(sc.entry["key"] not in cv.sounds, "and closes it again")

        print("== a plain drag places it")
        before = order()
        card = cv.cards[2]
        card.setPos(card.x(), card.y() + 400)
        cv.released(card, True)
        settle(0.5)
        kept = (e.view(seq).get(seq) or {}).get(FC.PLACES) or {}
        c.expect(order() == before and kept.get(card.entry["key"]) == [round(card.x()), round(card.y())],
                 "the cut as it was, its place kept with the sequence")
        A.run(A.Context(sh, None), {"action": "shell.use_face", "args": {"name": "classic"}})
        settle(0.6)
        A.run(A.Context(sh, None), {"action": "shell.use_face", "args": {"name": "flow"}})
        settle(0.6)
        cv = sh.widgets["flow"].instance
        until(lambda: len(cv.cards) >= 7)
        back = next((x for x in cv.cards if x.entry["key"] == card.entry["key"]), None)
        c.expect(back is not None and [round(back.x()), round(back.y())] == kept.get(card.entry["key"]), "there again after a switch away and back")

        print("== a plain drag onto the thread only places it")
        before = order()
        mover = cv.cards[5]
        a_, b = cv.cards[0].anchor(), cv.cards[1].anchor()
        mover.setPos(mover.pos() + ((a_ + b) / 2 - mover.anchor()))
        cv.released(mover, True)
        settle(0.6)
        c.expect(order() == before, "let go on the thread without Alt, the cut as it was")

        print("== Alt+drag: out of the flow, into the cut where lit")
        until(lambda: len(cv.cards) >= 7)
        before = order()
        mover = cv.cards[5]
        mover.pressed_at = mover.pos()
        cv.alt_drag = True
        a_, b = cv.cards[0].anchor(), cv.cards[1].anchor()
        mover.setPos(mover.pos() + ((a_ + b) / 2 - mover.anchor()) + QtCore.QPointF(0, 30))
        cv.dragging(mover)
        joined = any(sg[0] is cv.cards[4] and sg[1] is cv.cards[6] for sg in cv.segs)
        c.expect(cv.lifting is mover and joined and not any(mover in sg[:2] for sg in cv.segs),
                 "lifted out: its wires let go, the cards either side joined")
        c.expect(cv.lit_slot == 1 and not cv.lit.path().isEmpty(), f"the place nearest it lit (between 1 and 2: {cv.lit_slot})")
        cv.released(mover, True)
        cv.alt_drag = False
        settle(0.8)
        after = order()
        want = [before[0], mover.entry["id"]] + [i for i in before[1:] if i != mover.entry["id"]]
        c.expect(after == want and cv.lifting is None, f"let go, it is second in the cut ({len(after)} pieces)")
        t = e.timeline(seq)
        a1 = next(x for x in t["tracks"] if x["label"] == "A1")
        moved = next(it for it in next(x for x in t["tracks"] if x["label"] == "V1")["items"] if it["id"] == mover.entry["id"])
        c.expect(any(it["start"] == moved["start"] and it["dur"] == moved["dur"] for it in a1["items"]), "its sound moved with it")
        e.undo()
        settle(0.6)
        c.expect(order() == before, "one undo step puts the cut back")

        print("== Esc puts it back")
        until(lambda: len(cv.cards) >= 7)
        before = order()
        mover = cv.cards[3]
        mover.pressed_at = home = mover.pos()
        cv.alt_drag = True
        mover.setPos(mover.pos() + QtCore.QPointF(300, 200))
        cv.dragging(mover)
        cv.cancel_lift()
        cv.alt_drag = False
        settle(0.3)
        c.expect(cv.lifting is None and mover.pos() == home and order() == before and cv.lit.path().isEmpty(), "Esc during the drag: back where it was, the cut as it was")

        print("== the move key, let go far from the thread")
        until(lambda: len(cv.cards) >= 7)
        before = order()
        mover = cv.cards[5]
        first = cv.cards[0]
        mover.pressed_at = mover.pos()
        # Let go well left of the first card, level with it: nearest the place before it.
        mover.setPos(first.x() - mover.width() - 160, first.y())
        cv.alt_drag = True
        cv.released(mover, True)
        cv.alt_drag = False
        settle(0.8)
        c.expect(order()[0] == mover.entry["id"], "Alt+dragged, it moves in the cut to the place nearest where it is let go (first)")
        e.undo()
        settle(0.6)
        c.expect(order() == before, "undone, the cut as it was")

        print("== re-tying the thread")
        until(lambda: len(cv.cards) >= 7)
        before = order()
        mover = cv.cards[5]
        place = (mover.x(), mover.y())
        knot = next(k for k in cv.knots if k.card is mover)
        a_, b = cv.cards[0].anchor(), cv.cards[1].anchor()
        spot = next(p for p in (a_ + (b - a_) * (k / 40) for k in range(1, 40))
                    if not any(x.body().contains(x.mapFromScene(p)) for x in cv.cards))
        cv.retie(knot.card, spot)
        settle(0.8)
        after = order()
        back = next((x for x in cv.cards if x.entry["key"] == mover.entry["key"]), None)
        c.expect(after[1] == mover.entry["id"] and back is not None and (round(back.x()), round(back.y())) == (round(place[0]), round(place[1])),
                 "its knot let go on the thread between 1 and 2: second in the cut, the card where it was")
        e.undo()
        settle(0.6)
        cv.retie(cv.cards[2], QtCore.QPointF(-5000, -5000))
        settle(0.3)
        c.expect(order() == before, "let go off the thread, nothing changes")

        print("== a click")
        until(lambda: len(cv.cards) >= 7)
        target = cv.cards[3]
        cv.released(target, False)
        num, den = cv.rate
        want_f = round(target.entry["start"] * num / (FC.F * den))
        until(lambda: sh.monitor_states["record"].frame == want_f, secs=3)
        c.expect(sh.monitor_states["record"].frame == want_f, f"puts the record monitor on the piece ({sh.monitor_states['record'].frame} of {want_f})")

        print("== the working set")
        e.set_marks(clip, mark_in=500 * F, mark_out=530 * F)
        until(lambda: len(cv.cards) >= 7)
        cv.put_in_rows()  # the cards back in rows: those dragged above are out of the way
        settle(0.3)

        def loose_in(at_x, at_y):
            cv.take_in([clip], QtCore.QPointF(at_x, at_y))
            until(lambda: len(cv.loose) >= 1)
            settle(0.3)
            return cv.loose[-1]
        lc = loose_in(40, 900)
        kept_w = (e.view(seq).get(seq) or {}).get(FC.WORKING) or []
        c.expect(lc.entry["kind"] == "loose" and lc.entry["source_in"] == 500 * F and lc.entry["dur"] == 30 * F and len(kept_w) == 1,
                 "a clip taken in is a loose card, its marked stretch, kept with the sequence")
        gapc = next(x for x in cv.cards if x.entry["kind"] == "gap")
        lc.setPos(lc.pos() + (gapc.anchor() - lc.anchor()))
        cv.released(lc, True)
        settle(0.8)
        until(lambda: len(cv.cards) >= 7)
        c.expect(not any(x.entry["kind"] == "gap" for x in cv.cards) and not cv.loose, "let go on the gap's card, it fills the gap")
        e.undo()
        settle(0.6)
        lc = loose_in(40, 900)
        until(lambda: len(cv.cards) >= 7)
        victim = next(x for x in cv.cards if x.entry["kind"] == "item" and x.entry["no"] == 3)
        vstart, vdur = victim.entry["start"], victim.entry["dur"]
        lc.setPos(lc.pos() + (victim.anchor() - lc.anchor()))
        cv.released(lc, True)
        settle(0.8)
        t = e.timeline(seq)
        now = next(it for it in next(x for x in t["tracks"] if x["label"] == "V1")["items"] if it["start"] == vstart)
        c.expect(now["dur"] == vdur and now["source_in"] == 500 * F, f"let go on a card, it replaces that piece at its length, from its own in ({now['dur'] == vdur}, {now['source_in'] // F})")
        e.undo()
        settle(0.6)
        lc = loose_in(40, 900)
        until(lambda: len(cv.cards) >= 7)
        n0 = len([x for x in cv.cards if x.entry["kind"] == "item"])
        a_, b = cv.cards[0].anchor(), cv.cards[1].anchor()
        # A point on the thread between 1 and 2 with no card under it (a card there takes the drop).
        spot = next(p for p in (a_ + (b - a_) * (k / 40) for k in range(1, 40))
                    if not any(x.body().contains(x.mapFromScene(p)) for x in cv.cards))
        lc.setPos(lc.pos() + (spot - lc.anchor()))
        cv.released(lc, True)
        settle(0.8)
        until(lambda: len([x for x in cv.cards if x.entry["kind"] == "item"]) == n0 + 1)
        second = cv.cards[1].entry
        c.expect(len([x for x in cv.cards if x.entry["kind"] == "item"]) == n0 + 1 and second["source_in"] == 500 * F and second["dur"] == 30 * F,
                 f"let go on the thread between 1 and 2, it is inserted there ({n0} → {len([x for x in cv.cards if x.entry['kind'] == 'item'])}, "
                 f"second {second['source_in'] // F}+{second['dur'] // F}, loose left {len(cv.loose)}, said {getattr(sh, 'last_said', '')})")
        e.undo()
        settle(0.6)

        print("== Find")
        from editbrain_shell.shells.flow import find as FIND
        e.add_marker(clip, 1000 * F, name="harbor light", note="best of the morning")
        groups = dict(FIND.search(e, "cam", seq))
        c.expect(any(r["clip"] == clip for r in groups.get("Bins", [])), f"a clip found by its name, under Bins ({list(groups)})")
        groups = dict(FIND.search(e, "harbor morning", seq))
        hit = (groups.get("Markers and notes") or [None])[0]
        c.expect(hit is not None and hit["clip"] == clip and hit["in"] == 1000 * F - FIND.AROUND,
                 f"a marker found by its name and note, round the marker ({list(groups)})")
        n0 = len(cv.loose)
        cv.take_found([hit], QtCore.QPointF(60, 1200))
        until(lambda: len(cv.loose) == n0 + 1)
        lc = cv.loose[-1] if cv.loose else None
        c.expect(lc is not None and lc.entry["source_in"] == hit["in"] and lc.entry["dur"] == hit["dur"], "a result dropped on the canvas is a loose card of its stretch")
        cv.find.setText("harbor")
        cv.run_find()
        settle(0.3)
        pop = cv.found_popup
        rows = [pop.topLevelItem(i).text(0) for i in range(pop.topLevelItemCount())]
        c.expect(rows == ["Markers and notes · 1"], f"Enter in the header's Find shows the results grouped by kind ({rows})")
        md = pop.mimeData([pop.topLevelItem(0).child(0)])
        c.expect(md.hasFormat(FIND.FLOW_TAKE), "a result drags as a stretch of its clip")
        pop.close()

        print("== the shelf")
        sr = cv.shelf_rect()
        n0 = len(cv.loose)
        cv.take_in([clip], sr.center())
        until(lambda: len(cv.loose) == n0 + 1)
        settle(0.3)
        sc = next((x for x in cv.loose if x.entry.get("shelf")), None)
        c.expect(sc is not None and cv.on_shelf(sc), "a clip dropped on the shelf goes onto it, in its row")
        cv.view.verticalScrollBar().setValue(cv.view.verticalScrollBar().maximum())
        cv.view.horizontalScrollBar().setValue(cv.view.horizontalScrollBar().maximum())
        settle(0.2)
        c.expect(sc is not None and cv.on_shelf(sc) and cv.shelf_rect().bottom() >= cv.view.mapToScene(cv.view.viewport().rect().bottomLeft()).y() - 1,
                 "the shelf stays at the foot of the canvas as it scrolls")
        if sc is not None:
            sc.setPos(sc.x(), cv.shelf_rect().top() - 500)
            cv.released(sc, True)
            settle(0.3)
            kept_w = {w["key"]: w for w in (e.view(seq).get(seq) or {}).get(FC.WORKING) or []}
            c.expect(not sc.entry.get("shelf") and not kept_w[sc.entry["key"]].get("shelf"), "dragged off it, it is loose on the canvas")
            beside = next((x for x in cv.loose if x is not sc and not x.entry.get("shelf")), None)
            if beside is not None:  # let go right on another loose card: given room beside it
                if cv.on_shelf(beside):  # on a small screen the shelf is over it: brought out from under first
                    beside.setPos(beside.x() + 300, cv.shelf_rect().top() - 300)
                    cv.released(beside, True)
                    settle(0.3)
                sc.setPos(beside.x() + 20, beside.y() + 12)
                cv.released(sc, True)
                settle(0.3)
                c.expect(not sc.mapRectToScene(sc.body()).intersects(beside.mapRectToScene(beside.body())) and not cv.crowds(sc.mapRectToScene(sc.body()), sc),
                         "let go on another loose card, it is given room beside it, not left over it")

        print("== trimming a join")
        from editbrain_shell import trim_view as TV
        until(lambda: len(cv.cards) >= 7)
        cv.choose_join(3)
        num, den = cv.rate
        cut_f = round(cv.cards[3].entry["start"] * num / (FC.F * den))
        until(lambda: sh.monitor_states["record"].frame == cut_f, secs=3)
        c.expect(cv.join == 3 and sh.monitor_states["record"].frame == cut_f and not cv.band.path().isEmpty(),
                 "a join chosen: the record monitor on its cut, a band round its two cards")
        both = cv.cards[2].mapRectToScene(cv.cards[2].body()).united(cv.cards[3].mapRectToScene(cv.cards[3].body()))
        band = cv.band.path().boundingRect()
        c.expect(band.top() > both.top() - 8 and band.bottom() > both.bottom() + 2 * FC.Knot.R, f"the band under a scene's name and round the knots ({round(both.top() - band.top())} over, {round(band.bottom() - both.bottom())} under)")
        cv.cards[3].setPos(cv.cards[3].x(), cv.cards[3].y() + 40)
        settle(0.1)
        c.expect(abs(cv.band.path().boundingRect().bottom() - band.bottom() - 40) < 2, "and it follows its cards")
        cv.cards[3].setPos(cv.cards[3].x(), cv.cards[3].y() - 40)
        cv.trim_join()
        until(lambda: TV.mode(sh), secs=3)
        tl = TV.timeline_of(sh)
        c.expect(TV.mode(sh) and tl is not None and tl.points, "a double-click there: trim mode, the timeline's, on that cut")
        A.run(A.Context(sh, None), "trim.mode")
        until(lambda: not TV.mode(sh), secs=3)
        c.expect(not TV.mode(sh), "and out again with the same key's action")

        print("== by length")
        cv.set_size("length")
        settle(0.3)
        w = {x.entry["key"]: x.width() for x in cv.cards}
        items = [x for x in cv.cards if x.entry["kind"] == "item"]
        ratio = [round(x.width() / (x.entry["dur"] / FC.F), 1) for x in items if 48 < x.width() < 640]
        c.expect(ratio and len(set(ratio)) == 1, f"each card as wide as its piece is long ({sorted(set(ratio))}, {len(w)} cards)")
        places = {x.entry["key"]: (round(x.x()), round(x.y())) for x in cv.cards}
        crowded = [u.entry["no"] for u in cv.units() if cv.crowds(u.mapRectToScene(u.body()), u)]
        c.expect(not crowded, f"and none under another: a card that grew pushed those after it along ({crowded})")
        cv.set_size("same")
        settle(0.3)
        crowded = [u.entry["no"] for u in cv.units() if cv.crowds(u.mapRectToScene(u.body()), u)]
        c.expect(not crowded, f"Same size again: none crowding another ({crowded})")

        print("== scenes")
        from editbrain_shell.shells.flow import scenes as SCN
        until(lambda: len(cv.cards) >= 7)
        ids = [x.entry["id"] for x in cv.cards if x.entry["kind"] == "item"]
        cv.group_named(ids[:3], "12")
        cv.group_named(ids[3:], "13")
        settle(0.8)
        names = sorted(g["name"] for g in cv.groups)
        g13 = next((g for g in cv.groups if g["name"] == "13"), None)
        c.expect(names == ["12", "13"] and len(cv.outlines) == 2, f"grouped by hand: two scenes, each outlined ({names}, {len(cv.outlines)} outlines)")
        cv.fold("12", True)
        settle(0.8)
        st = cv.stacks.get("12")
        hidden = [x for x in cv.cards if not x.isVisible()]
        c.expect(st is not None and st.isVisible() and len(hidden) == 3 and len(cv.units()) == len(cv.cards) - 2,
                 f"folded: one stack on the thread for its 3 cards ({len(cv.units())} on the thread)")
        cv.fold("12", False)
        settle(0.8)
        c.expect(not cv.stacks and all(x.isVisible() for x in cv.cards), "opened again: its cards back")

        print("== closing scenes, Shots | Scenes")
        ol = cv.outlines.get("12")
        c.expect(ol is not None and ol.label.text().startswith("\u25be") and ol.on_name(ol.label.sceneBoundingRect().center()),
                 f"a scene's name carries its ▾, clicked to close it ({ol.label.text() if ol else None})")
        cv.ctx.run("flow.close_scene", key="scene:12")
        settle(0.8)
        st = cv.stacks.get("12")
        c.expect(st is not None and st.width() == FC.CARD_W and st.body().height() == FC.card_height(),
                 f"closed: one card the size of a card ({(st.width(), st.body().height()) if st else None} vs {(FC.CARD_W, FC.card_height())})")
        cv.ctx.run("flow.open_scene", key="scene:12")
        settle(0.8)
        c.expect(not cv.stacks, "Open the scene: its cards back")
        cv.ctx.run("flow.scenes", how="scenes")
        settle(0.8)
        st_rows = sorted({round(st.y()) for st in cv.stacks.values()})
        c.expect(all(not cv.crowds(st.mapRectToScene(st.body()), st) for st in cv.stacks.values()),
                 f"Scenes: the closed scenes tidied, none crowding another (rows at {st_rows})")
        c.expect(cv.band.path().isEmpty(), "the chosen join's band gone with its cards into a closed scene")
        c.expect(set(cv.stacks) == {"12", "13"} and cv.scope_choice.value() == "scenes" and len(cv.units()) == len(cv.cards) - sum(len(g["members"]) for g in cv.groups) + 2,
                 f"Scenes: every scene closed, the header saying so ({sorted(cv.stacks)}, {cv.scope_choice.value()})")
        cv.ctx.run("flow.scenes", how="shots")
        settle(0.8)
        c.expect(not cv.stacks and cv.scope_choice.value() == "shots", "Shots: every scene open again")
        under = [sg for sg in cv.segs if cv.blocked(sg[2], sg[0], sg[1])]
        crowded = [u for u in cv.units() if cv.crowds(u.mapRectToScene(u.body()), u)]
        c.expect(not under and not crowded, f"Scenes and Shots tidy the cut: no card crowding another, no wire under a card ({len(crowded)}, {len(under)})")

        print("== billboards on closed scenes")

        def shows(st):
            """The color at a corner of a closed scene's picture, clear of its text."""
            img = QtGui.QImage(int(st.W), int(st.H), QtGui.QImage.Format.Format_RGB32)
            img.fill(0)
            p = QtGui.QPainter(img)
            st.paint(p, None)
            p.end()
            return img.pixelColor(12, 12).name()

        def kept_boards():
            return (e.view(cv.seq).get(cv.seq) or {}).get(SCN.BOARDS) or {}

        cv.ctx.run("flow.scenes", how="scenes")
        settle(0.8)
        g12 = cv.group_by_key("12")
        c.expect(cv.board_look(g12) is None, "a scene has no billboard until it is given one")
        cv.ctx.run("flow.billboard", key="scene:12", color="#336699")
        settle(0.3)
        look = cv.board_look(g12)
        c.expect(kept_boards() == {"12": {"color": "#336699"}} and shows(cv.stacks["12"]) == "#336699" and look["text"] == "12",
                 f"a billboard of a color: the closed scene's card shows it, its text the scene's name, kept with the sequence ({kept_boards()}, {shows(cv.stacks['12'])})")
        c.expect(shows(cv.stacks["13"]) != "#336699", "the other scene's card as it was")
        cv.ctx.run("flow.billboards", color="#804020")
        settle(0.3)
        c.expect(shows(cv.stacks["13"]) == "#804020" and cv.board_look(cv.group_by_key("13"))["text"] == "13" and shows(cv.stacks["12"]) == "#336699",
                 f"Billboards for every scene: each its own name on the one color, a scene's own billboard kept ({shows(cv.stacks['13'])}, {shows(cv.stacks['12'])})")
        shot = cv.scene_ids(g12)[1]
        sh.answers.append({"text": "Kitchen", "clip": shot})
        cv.ctx.run("flow.billboard", key="scene:12")
        settle(0.3)
        look = cv.board_look(g12)
        c.expect(kept_boards().get("12") == {"clip": shot, "text": "Kitchen"} and look["color"] is None and look["text"] == "Kitchen"
                 and look["picture"] is next(x for x in cv.cards if x.entry.get("id") == shot).thumb and shows(cv.stacks["12"]) != "#336699",
                 f"asked in its window: one of the scene's own shots as its picture, with text typed ({kept_boards().get('12')})")
        cv.ctx.run("flow.billboard", key="scene:12", clip=cv.scene_ids(cv.group_by_key("13"))[0])
        settle(0.3)
        c.expect(kept_boards().get("12") == {"clip": shot, "text": "Kitchen"}, "a shot of another scene is refused: the billboard as it was")
        cv.ctx.run("flow.undo")
        settle(0.8)
        c.expect(kept_boards().get("12") == {"color": "#336699"}, f"undone on the canvas: the billboard it had ({kept_boards().get('12')})")
        cv.ctx.run("flow.remove_billboard", key="scene:12")
        settle(0.3)
        c.expect("12" not in kept_boards() and shows(cv.stacks["12"]) == "#804020", "Remove billboard: the scene's own gone, every scene's showing")
        cv.ctx.run("flow.remove_billboards")
        settle(0.3)
        c.expect(kept_boards() == {} and cv.board_look(g12) is None and shows(cv.stacks["13"]) != "#804020", "Remove every billboard: each card its picture again")
        cv.ctx.run("flow.scenes", how="shots")
        settle(0.8)

        print("== the card the playhead is in; a scene opened where other cards lie; a card's room between cards")
        num, den = cv.rate
        pieces = [x for x in cv.cards if x.entry["kind"] == "item"]
        first, last = pieces[0], pieces[-1]
        e.set_monitor("record")
        e.seek_frame(round((first.entry["start"] + first.entry["dur"] // 2) * num / (FC.F * den)))
        until(lambda: cv.now is first)
        c.expect(cv.now is first, f"the card the record monitor's playhead is in is ringed ({cv.now.entry['key'] if cv.now else None})")
        e.seek_frame(round(last.entry["start"] * num / (FC.F * den)) + 1)
        until(lambda: cv.now is last)
        c.expect(cv.now is last, "and the ring goes with the playhead")
        cv.fold("13", True)
        settle(0.8)
        until(lambda: cv.now is not None and cv.now is cv.stacks.get("13"))
        c.expect(cv.now is not None and cv.now is cv.stacks.get("13"), "a closed scene's card is ringed while the playhead is in the scene")
        cv.untidy()
        g13 = next(g for g in cv.groups if g["key"] == "13")
        g12 = next(g for g in cv.groups if g["key"] == "12")
        cv.placing = True
        for o, m in zip([cv.cards[i] for i in g12["members"]], [cv.cards[i] for i in g13["members"]][1:]):
            o.setPos(m.pos())  # other cards put where the closed scene's were kept
        cv.placing = False
        cv.thread_moved()
        cv.keep_places()
        cv.fold("13", False)
        settle(0.8)
        mine = [cv.cards[i] for i in g13["members"]]
        under = [m.entry["key"] for m in mine if cv.crowds(m.mapRectToScene(m.body()), m)]
        c.expect("13" not in cv.stacks and all(m.isVisible() for m in mine) and not under,
                 f"opened by hand where other cards have been put: its cards given room, none under another ({under})")
        cv.ctx.run("flow.set_roomy", on=True)
        settle(0.5)

        def gaps():
            us = cv.units()
            row = [u for u in us if round(u.y()) == round(us[0].y())]
            return [round(b.x() - (a.x() + a.width())) for a, b in zip(row, row[1:])]
        c.expect(len(gaps()) >= 1 and set(gaps()) == {FC.CARD_W + 2 * FC.GAP}, f"Leave room for a card between cards: a card's width and a lane each side ({gaps()[:4]})")
        cv.ctx.run("flow.set_roomy", on=False)
        settle(0.5)
        c.expect(len(gaps()) >= 1 and set(gaps()) == {FC.GAP}, f"off: a lane ({gaps()[:4]})")
        e.set_preference(FC.ROOMY, remove=True)
        cv.ctx.run("flow.scenes", how="shots")
        settle(0.8)

        print("== chosen in Flow, chosen in the timeline")
        tlp = next(x.instance for x in sh.widgets.values() if x.panel["kind"] == "timeline" and x.instance is not None)
        pick = next(x for x in cv.cards if x.entry["kind"] == "item" and x.entry.get("linked"))
        cv.scene.clearSelection()
        pick.setSelected(True)
        settle(0.2)
        c.expect(tlp.selected == {pick.entry["id"], *pick.entry["linked"]}, f"a card chosen: its piece and its sound chosen in the timeline ({len(tlp.selected)})")
        cv.ctx.run("flow.close_scene", key="scene:12")
        settle(0.8)
        st12 = cv.stacks["12"]
        cv.scene.clearSelection()
        st12.setSelected(True)
        settle(0.3)
        g12 = st12.group
        inside = {it["id"] for t in e.timeline(seq)["tracks"] for it in t["items"] if it["start"] >= g12["start"] and it["start"] + it["dur"] <= g12["end"]}
        c.expect(inside and tlp.selected == inside, f"a closed scene chosen: everything inside it chosen in the timeline ({len(tlp.selected)} of {len(inside)})")
        elsewhere = next(x for x in cv.cards if x.entry["kind"] == "item" and x.isVisible() and cv.group_of(cv.cards.index(x)) is not g12)
        tlp.select([{"id": elsewhere.entry["id"]}])
        settle(0.3)
        c.expect([u.entry["key"] for u in cv.units() if u.isSelected()] == [elsewhere.entry["key"]], "a piece chosen in the timeline: its card chosen in Flow")
        inner = cv.cards[g12["members"][0]]
        tlp.select([{"id": inner.entry["id"]}])
        settle(0.3)
        c.expect(st12.isSelected(), "a piece in a closed scene chosen in the timeline: the scene's card chosen")
        cv.ctx.run("flow.mark_scene", key="scene:12")
        settle(0.2)
        mk = e.marks(seq)
        c.expect(tuple(mk[:2]) == (g12["start"], g12["end"]), f"Mark the scene: in and out round it ({mk[:2]} vs {(g12['start'], g12['end'])})")
        e.set_marks(seq, clear_in=True, clear_out=True)
        cv.ctx.run("flow.open_scene", key="scene:12")
        settle(0.8)

        print("== match frame on a card")
        card = next(x for x in cv.cards if x.entry["kind"] == "item" and x.entry["no"] >= 2)
        rate = cv.rate
        ff = FC.F * rate[1] // rate[0]
        e.set_monitor("record")
        e.seek_frame(round((card.entry["start"] + 5 * ff) * rate[0] / (FC.F * rate[1])))
        settle(0.4)
        cv.ctx.run("flow.match_frame", key=card.entry["key"])
        settle(0.6)
        src = cv.ctx.monitors["source"]
        want = card.entry["source_in"] + 5 * ff
        got = src.frame * src.frame_flicks() if src.target else None
        c.expect(src.target == card.entry["clip"] and got is not None and abs(got - want) <= ff,
                 f"its clip in the source monitor at the record monitor's frame on it ({src.target}, {got} vs {want})")
        e.set_monitor("record")

        print("== arranging")
        before_cut = order()
        units = [u for u in cv.units() if u.entry["kind"] in ("item", "gap")]
        three = [u.entry["key"] for u in units[1:4]]
        cv.ctx.run("flow.arrange_row", keys=three)
        settle(0.3)
        us = [cv.unit(k) for k in three]
        c.expect(len({round(u.y()) for u in us}) == 1 and all(a.x() < b.x() for a, b in zip(us, us[1:])),
                 f"In a row, in cut order ({[(round(u.x()), round(u.y())) for u in us]})")
        c.expect(order() == before_cut, "arranging leaves the cut as it was")
        cv.ctx.run("flow.arrange_column", keys=three)
        settle(0.3)
        c.expect(len({round(u.x()) for u in us}) == 1 and all(a.y() < b.y() for a, b in zip(us, us[1:])), "In a column, in cut order")
        was = {k: (round(cv.unit(k).x()), round(cv.unit(k).y())) for k in three}
        cv.ctx.run("flow.arrange_grid", keys=three)
        settle(0.3)
        cv.ctx.run("flow.arrange_back")
        settle(0.3)
        c.expect({k: (round(cv.unit(k).x()), round(cv.unit(k).y())) for k in three} == was, "Put back as they were: where the last arrange found them")
        cv.unit(three[0]).setPos(cv.unit(three[0]).x() + 7, cv.unit(three[0]).y() + 9)
        cv.ctx.run("flow.straighten", keys=[])
        settle(0.3)
        pitch = FC.card_height() + FC.GAP * 2
        rows = {}
        for u in cv.units():
            rows.setdefault(round(u.y()), []).append((u.x(), u.x() + u.width()))
        clear = all(b0 <= a1 for spans in rows.values() for (a0, b0), (a1, b1) in zip(sorted(spans), sorted(spans)[1:]))
        c.expect(all((y - FC.GAP) % pitch == 0 for y in rows) and clear, f"Straighten: every card on a row, none on another ({sorted(rows)})")
        cv.ctx.run("flow.rows")
        settle(0.3)
        c.expect(order() == before_cut, "Tidy the whole cut: the cut still as it was")

        print("== direction, wrapping, joints, the map")
        cv.ctx.run("flow.set_direction", how="rtl")
        settle(0.3)
        us = [u for u in cv.units()]
        c.expect(us[0].x() > us[1].x() and order() == before_cut, f"Right to left: the second card left of the first, the cut as it was ({round(us[0].x())}, {round(us[1].x())})")
        cv.ctx.run("flow.set_direction", how="ttb")
        settle(0.3)
        c.expect(us[1].y() > us[0].y() and abs(us[1].x() - us[0].x()) < 1, "Top to bottom: the second card under the first")
        cv.ctx.run("flow.set_direction", how="ltr")
        cv.ctx.run("flow.set_wrap", on=False)
        settle(0.3)
        c.expect(len({round(u.y()) for u in cv.units()}) == 1 and cv.wrap_toggle.isChecked() is False,
                 f"Wrap off: one long row ({len({round(u.y()) for u in cv.units()})} rows)")
        cv.ctx.run("flow.set_wrap", on=True)
        settle(0.3)
        kept_v = e.view(seq).get(seq) or {}
        c.expect(kept_v.get(FC.DIRECTION) == "ltr" and kept_v.get(FC.WRAP) is True, f"both kept with the sequence ({kept_v.get(FC.DIRECTION)}, {kept_v.get(FC.WRAP)})")
        a0, b0, seg0 = cv.segs[0]
        r0 = a0.mapRectToScene(a0.body())
        p0 = seg0.pointAtPercent(0.0)
        c.expect(abs(p0.x() - r0.right()) < 1 or abs(p0.x() - r0.left()) < 1 or abs(p0.y() - r0.top()) < 1 or abs(p0.y() - r0.bottom()) < 1,
                 f"the thread leaves a card from a side, not its middle ({round(p0.x())}, {round(p0.y())} on {r0.getRect()})")
        mid = seg0.pointAtPercent(0.5)
        bend = QtCore.QPointF(mid.x(), mid.y() + 90)
        cv.add_joint(mid)
        settle(0.2)
        key = FC.pair(a0, b0)
        jt = next((j for j in cv.joint_items if j.key == key), None)
        c.expect(jt is not None and cv.joints.get(key), "a joint put in the thread")
        jt.setPos(bend)
        settle(0.2)
        cv.keep_joints()
        seg1 = next(sg[2] for sg in cv.segs if sg[1] is b0)
        c.expect(FC.near(seg1, bend, 3) and (e.view(seq).get(seq) or {}).get(FC.JOINTS, {}).get(key) == [[round(bend.x()), round(bend.y())]],
                 "dragged, the wire goes through it, kept with the sequence")
        c.expect(cv.join_at(bend) == cv.cards.index(b0), "the bent wire is still that join's to click")
        cv.remove_joint(key, 0)
        settle(0.2)
        # That join's alone: where the cards wrap to a second row (wider in another system's
        # font), the wire between the rows has joints of its own.
        c.expect(not cv.joints.get(key) and not any(j.key == key for j in cv.joint_items), f"taken away again (joints {cv.joints}, handles {[j.key for j in cv.joint_items]})")
        a4, b4, seg4 = next(sg for sg in cv.segs if sg[1].entry.get("no") == 4)  # nothing over it on V2: free to move
        key = FC.pair(a4, b4)
        cv.add_joint(seg4.pointAtPercent(0.5))
        settle(0.2)
        c.expect(bool(cv.joints.get(key)), "a joint between two cards")
        cut_was = order()
        b0 = b4
        cv.move_to(b4, cv.cards[0].entry["start"])  # to the front: the two no longer side by side
        settle(0.9)
        c.expect(key not in cv.joints and order() != cut_was,
                 f"one moved elsewhere in the cut: the joint between them goes with the join (joints {list(cv.joints)}, moved {order() != cut_was}, "
                 f"{cut_was.index(b0.entry['id']) if b0.entry.get('id') in cut_was else '?'} → {order().index(b0.entry['id']) if b0.entry.get('id') in order() else '?'})")
        c.expect(cv.join is None or cv.cards[cv.join].entry["key"] == cv.join_key, f"the join chosen is still the one before the same card ({cv.join})")
        over = [(a.entry["no"], b.entry["no"]) for i, a in enumerate(cv.cards) for b in cv.cards[i + 1:]
                if a.isVisible() and b.isVisible() and a.mapRectToScene(a.body()).intersects(b.mapRectToScene(b.body()))]
        c.expect(not over, f"and no card the edit made (a gap, say) lies over another ({over})")
        e.undo()
        settle(0.8)
        print("== room between cards, tidy wires")
        crowd, neighbour = cv.cards[2], cv.cards[3]
        crowd.pressed_at = crowd.pos()
        crowd.setPos(neighbour.pos() + QtCore.QPointF(10, 10))
        cv.released(crowd, True)
        settle(0.2)
        c.expect(not cv.crowds(crowd.mapRectToScene(crowd.body()), crowd) and order() == before_cut,
                 "let go over another card, it slides to the nearest place with a lane all round, the cut as it was")
        u0, u1, u3 = cv.units()[0], cv.units()[1], cv.units()[3]
        cv.placing = True
        u0.setPos(28, 28)
        u1.setPos(28 + 3 * (FC.CARD_W + FC.GAP), 28)
        u3.setPos(28 + 1.5 * (FC.CARD_W + FC.GAP), 28)
        cv.placing = False
        cv.thread_moved()
        seg = next(sg for sg in cv.segs if sg[0] is u0 and sg[1] is u1)
        c.expect(u3 in cv.blocked(seg[2], u0, u1), "a wire passing under a card")
        cv.ctx.run("flow.tidy_wires")
        settle(0.3)
        seg = next(sg for sg in cv.segs if sg[0] is u0 and sg[1] is u1)
        under = [sg for sg in cv.segs if cv.blocked(sg[2], sg[0], sg[1])]
        c.expect(not cv.blocked(seg[2], u0, u1) and cv.joints.get(FC.pair(u0, u1)) and order() == before_cut,
                 f"Tidy the wires: routed round it with joints ({cv.joints.get(FC.pair(u0, u1))}), the cut as it was")
        c.expect(not under, f"no wire under a card ({len(under)} left)")
        cv.ctx.run("flow.arrange_back")
        settle(0.2)
        c.expect(not cv.joints.get(FC.pair(u0, u1)), "Put back as they were: the wires as they were")
        cv.placing = True
        u3.setPos(28 + 1.5 * (FC.CARD_W + FC.GAP), 28)  # a card under a wire again
        cv.placing = False
        cv.thread_moved()
        cv.ctx.run("flow.rows")
        settle(0.3)
        under = [sg for sg in cv.segs if cv.blocked(sg[2], sg[0], sg[1])]
        c.expect(not under, f"Tidy the whole cut tidies the wires too: none under a card ({len(under)})")
        if cv.links:
            tip = cv.links[0].toolTip()
            c.expect(tip.startswith("Cards ") and "both cut from" in tip, f"a dashed line says why it is there ({tip[:70]}…)")
        on0 = MAPS.map_pref(e)["on"]
        cv.ctx.run("flow.toggle_map")
        settle(0.3)
        c.expect(cv.map.isVisible() != on0 or MAPS.map_pref(e)["on"] != on0, "Map: the canvas map shown")
        if cv.map.isVisible():
            cv.ctx.run("flow.set_wrap", on=False)
            settle(0.3)
            far = max(cv.units(), key=lambda u: u.x())
            k, w0, o = cv.map.scale()
            spot = (far.anchor() - w0) * k + o
            cv.map.look_at(spot)
            settle(0.2)
            c.expect(cv.view.mapToScene(cv.view.viewport().rect()).boundingRect().contains(far.anchor()), "clicked in the map, the view goes there")
            cv.ctx.run("flow.set_wrap", on=True)
            settle(0.2)
        cv.ctx.run("flow.toggle_map")
        settle(0.2)
        c.expect(MAPS.map_pref(e)["on"] == on0, "and hidden again")
        c.expect(cv.keys.get("alt+m") == "flow.toggle_map", "Alt+M, as in bins")

        print("== Ctrl+Z on the canvas")
        c.expect(cv.keys.get("ctrl+z") == "flow.undo" and cv.keys.get("ctrl+r") == "flow.redo", "Ctrl+Z and Ctrl+R on the canvas are its own")
        until(lambda: len(cv.cards) >= 7)
        undo0 = e.project()["undo"]
        st0 = cv.state()
        cv.ctx.run("flow.set_wrap", on=False)
        settle(0.3)
        st1 = cv.state()
        c.expect(st1 != st0 and e.project()["undo"] == undo0, "a canvas change: no step of the project")
        cv.ctx.run("flow.undo")
        settle(0.4)
        c.expect(cv.state() == st0 and e.project()["undo"] == undo0, "Ctrl+Z: the canvas as it was, the project untouched")
        cv.ctx.run("flow.redo")
        settle(0.4)
        c.expect(cv.state() == st1, "Ctrl+R: the canvas change again")
        cut0 = order()
        mover = next(x for x in cv.cards if x.entry["kind"] == "item" and x.entry["no"] == 4)
        cv.move_to(mover, cv.cards[0].entry["start"])
        settle(0.8)
        cut1 = order()
        c.expect(cut1 != cut0, "then an edit to the cut, a step of the project")
        cv.ctx.run("flow.undo")
        settle(0.8)
        c.expect(order() == cut0 and not cv.wrap, f"Ctrl+Z: the edit undone first, it being newer (wrap still off: {not cv.wrap})")
        cv.ctx.run("flow.undo")
        settle(0.5)
        c.expect(cv.wrap and order() == cut0, "Ctrl+Z again: then the canvas change")
        cv.ctx.run("flow.redo")
        settle(0.5)
        c.expect(not cv.wrap and order() == cut0, "Ctrl+R: the canvas change, it came first")
        cv.ctx.run("flow.redo")
        settle(0.8)
        c.expect(order() == cut1, "Ctrl+R again: then the edit")
        e.undo()
        settle(0.6)
        cv.ctx.run("flow.set_wrap", on=True)
        settle(0.3)

        print("== right-clicks")
        from editbrain_shell import menus as MM
        seen = []
        real_exec = MM.Menu.exec
        MM.Menu.exec = lambda self, at: seen.append([q.text().split("\t")[0] for q in self.q.actions() if q.text()])
        try:
            cv.item_menu(card, QtCore.QPoint(0, 0), card.anchor())
            cv.item_menu(cv.outlines["12"], QtCore.QPoint(0, 0), cv.outlines["12"].label.sceneBoundingRect().center())
            cv.more_menu(QtCore.QPoint(0, 0))
        finally:
            MM.Menu.exec = real_exec
        c.expect(len(seen) == 3 and {"Match frame", "Play from here", "Find in bin", "Arrange"} <= set(seen[0]),
                 f"a card's: Match frame, Play from here, Find in bin, Arrange ({seen[0] if seen else None})")
        c.expect(len(seen) == 3 and {"Close the scene into one card", "Rename the scene…", "Join with the next scene", "Arrange"} <= set(seen[1]),
                 f"a scene's: close, rename, join, arrange ({seen[1] if len(seen) > 1 else None})")
        c.expect(len(seen) == 3 and {"Close every scene", "Open every scene", "Arrange"} <= set(seen[2]),
                 f"the canvas's: every scene closed or open, arrange ({seen[2] if len(seen) > 2 else None})")
        whole = {"Rename the scene…", "Join with the previous scene", "Join with the next scene", "Split the scene at this card", "Group as a scene", "Ungroup the scene"}
        c.expect(len(seen) == 3 and whole <= set(seen[0]) and whole <= set(seen[1]),
                 f"the scene commands all on a card's and on a scene's ({sorted(whole - set(seen[0]))}, {sorted(whole - set(seen[1]))} missing)")

        print("== joins: a card in no scene, and with the previous scene; what was moved kept in view")
        ids = [x.entry["id"] for x in cv.cards if x.entry["kind"] == "item"]
        cv.scene.clearSelection()
        cv.unit(str(ids[0])).setSelected(True)
        cv.ctx.run("flow.ungroup_scene")
        settle(0.8)
        lone = cv.unit(str(ids[0]))
        c.expect(cv.group_of(cv.cards.index(lone)) is None, "a card ungrouped is in no scene")
        able = {}
        MM.Menu.exec = lambda self, at: able.update({q.text().split("\t")[0]: q.isEnabled() for q in self.q.actions() if q.text()})
        try:
            cv.item_menu(lone, QtCore.QPoint(0, 0), lone.anchor())
        finally:
            MM.Menu.exec = real_exec
        c.expect(able.get("Join with the next scene") is True and able.get("Join with the previous scene") is False and able.get("Rename the scene…") is False,
                 f"its right-click: Join with the next scene, the previous gray (none before it) ({ {k: v for k, v in able.items() if 'scene' in k.lower()} })")
        cv.ctx.run("flow.join_next_scene", key=str(ids[0]))
        settle(0.8)
        g = cv.group_of(cv.cards.index(cv.unit(str(ids[0]))))
        c.expect(g is not None and g["name"] == "12" and len(cv.scene_ids(g)) == 3, f"joined with the next scene: part of it ({g['name'] if g else None})")
        cv.ctx.run("flow.join_prev_scene", key="scene:13")
        settle(0.8)
        c.expect(len(cv.groups) == 1 and len(cv.scene_ids(cv.groups[0])) == len(ids), f"Join with the previous scene: the two one scene ({[g['name'] for g in cv.groups]})")
        e.undo()
        settle(0.8)
        c.expect(sorted(g["name"] for g in cv.groups) == ["12", "13"], "undone: two scenes again")
        cv.scene.clearSelection()
        cv.follow = (ids[-1], QtCore.QPoint(300, 200))
        cv.read()
        settle(0.3)
        u = cv.unit(str(ids[-1]))
        seen_at = cv.view.mapFromScene(u.mapRectToScene(u.body()).center())
        c.expect(u.isSelected() and cv.follow is None and cv.view.viewport().rect().contains(seen_at),
                 f"what was just moved in the cut is chosen and in view once the cut is read again ({seen_at.x()}, {seen_at.y()})")
        print("== Scenes kept, a tidy canvas kept tidy, through an edit")
        cv.ctx.run("flow.scenes", how="scenes")
        settle(0.8)
        until(lambda: set(cv.stacks) == {"12", "13"})
        cut_was = order()
        g13 = next(g for g in cv.groups if g["name"] == "13")
        cv.move_scene(g13, cv.groups[0]["start"])
        settle(1.2)
        units = cv.units()
        in_order = all((b.y() > a_.y()) or (b.y() == a_.y() and b.x() > a_.x()) for a_, b in zip(units, units[1:]))
        under = [sg for sg in cv.segs if cv.blocked(sg[2], sg[0], sg[1])]
        c.expect(order() != cut_was and cv.scope == "scenes" and cv.folded == {g["key"] for g in cv.groups} and cv.scope_choice.value() == "scenes",
                 f"a scene moved in Scenes: every scene still closed ({sorted(cv.folded)} of {sorted(g['key'] for g in cv.groups)})")
        c.expect(in_order and not under, f"and the canvas laid out again in cut order, no wire under a card ({len(under)})")
        moved_by_hand = cv.units()[-1]
        moved_by_hand.pressed_at = moved_by_hand.pos()
        moved_by_hand.setPos(moved_by_hand.pos() + QtCore.QPointF(0, 400))
        cv.stack_released(moved_by_hand, True) if moved_by_hand.entry["kind"] == "stack" else cv.released(moved_by_hand, True)
        settle(0.3)
        where = (round(moved_by_hand.x()), round(moved_by_hand.y()))
        e.undo()
        settle(1.0)
        back = next(u for u in cv.units() if u.entry["key"] == moved_by_hand.entry["key"])
        c.expect(not cv.tidied and order() == cut_was and (round(back.x()), round(back.y())) == where,
                 "placed by hand, it stays where put through the next edit (the undo)")
        cv.ctx.run("flow.scenes", how="shots")
        settle(0.8)
        until(lambda: len(cv.cards) >= 7)
        # A sound leading scene 13 by 12 frames, on A2: a split edit over its first cut.
        g13 = next(g for g in cv.groups if g["name"] == "13")
        e.add_track(seq, "audio", "A2")
        a2 = next(t["id"] for t in e.timeline(seq)["tracks"] if t["label"] == "A2")
        e.edit_source("overwrite", seq, clip, ["A1"], 300 * F, 36 * F, g13["start"] - 12 * F, patch={"A1": a2})
        settle(0.6)
        until(lambda: len(cv.cards) >= 7)
        before = order()
        g13 = next(g for g in cv.groups if g["name"] == "13")
        cv.move_scene(g13, cv.cards[1].entry["start"])
        settle(1.0)
        after = order()
        ids13 = ids[3:]
        want = before[:1] + ids13 + [i for i in before[1:] if i not in ids13]
        c.expect(after == want, f"scene 13 moved to second in the cut, its gap with it ({len(after)} pieces)")
        c.expect(cv.notice is not None and "1 sound" in cv.notice.title.text(), f"its split edit cut, and said ({cv.notice.title.text() if cv.notice else None})")
        t = e.timeline(seq)
        a2_items = sorted(next(x for x in t["tracks"] if x["id"] == a2)["items"], key=lambda it: it["start"])
        new0 = cv.last_cut[0]["now"] if getattr(cv, "last_cut", None) else None
        c.expect(new0 is not None and any(it["start"] == new0 for it in a2_items), f"the moved part of the sound starts with the scene ({[it['start'] // F for it in a2_items]})")
        cv.run_over(cv.last_cut)
        settle(0.6)
        t = e.timeline(seq)
        a2_items = next(x for x in t["tracks"] if x["id"] == a2)["items"]
        c.expect(any(it["start"] == new0 - 12 * F for it in a2_items), f"Let them run over again: it leads the scene by its 12 frames again ({sorted(it['start'] // F for it in a2_items)})")
        e.undo()
        settle(0.4)
        e.undo()
        settle(0.6)
        c.expect(order() == before, "undone (two steps: the run-over, the move), the cut as it was")
        c.expect(cv.notice is None, "and the notice of the sound it cut gone with the cut")

        print("== another sequence opened while the engine is busy")

        class Busy:  # a status event, as the engine sends every 20 ms while a job runs
            def HasField(self, name):
                return name == "status"
        e.set_monitor("record")
        e.play_sequence(other)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.5 and cv.seq != other:
            cv.on_event(Busy())
            settle(0.02)
        c.expect(cv.seq == other, f"the canvas shows it within a second and a half, status events coming every 20 ms ({cv.seq} vs {other})")
        e.play_sequence(seq)
        until(lambda: cv.seq == seq, 3)

        print("== a sequence gone")
        rec_state = cv.ctx.monitors["record"]
        was = rec_state.sequence
        rec_state.sequence = 987654321  # no such object: deleted, or another project's
        try:
            cv.read()
            c.expect(cv.seq == 0 and cv.empty.isVisible() and not cv.cards, "the canvas says to open one, not an error")
        except Exception as ex:  # noqa: BLE001
            c.expect(False, f"the canvas says to open one, not an error ({type(ex).__name__}: {ex})")
        rec_state.sequence = was
        cv.read()
        until(lambda: len(cv.cards) >= 7, 3)

        A.run(A.Context(sh, None), {"action": "shell.use_face", "args": {"name": "classic"}})
        settle(0.5)
    finally:
        if sh is not None:
            sh.close()
        prefs_back.put_back()
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
