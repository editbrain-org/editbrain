"""The timeline's keyframe drawers: a band under each
track, opened from the triangle in its header (or Alt+K for the tracks chosen), showing
its items' keyframes.

Solo off (as it starts) a drawer shows every setting of its items that has keys, their
lines overlaid, each in its color with its label, and its track's default (opacity on
picture, level on sound) always, keyed or not. Soloing a setting (the Inspector's solo
button, or the drawer's menu) narrows that track's drawer to that line; Solo off on
every track puts them all back.

Keyframes are circles on their line. A click chooses one, Shift or Ctrl+click adds to
the choice, a box dragged across drawers chooses keys on several tracks; Ctrl+click on a
line adds a key there. The chosen keys, on as many tracks as they are on, move together:
dragged left and right in time (by whole frames, snapping to the playhead), up and down in
value, Shift keeping to the way moved most; the up and down keys change their values a
step (Shift ten), Alt+left and right move them a frame (Shift ten), Delete takes them
off. Add keyframe (Alt+Shift+K) puts one at the playhead on each chosen track, on its
soloed setting else its default, at the value it has there. A drag is tried as it goes
(a preview transaction) and kept as one undo step.

These are mixins: KeyDrawers for the Timeline panel, DrawerCanvas for its canvas. They
read the timeline's layout (HEADER_W and the rest) from its module as it is now, since
columns change width."""

import copy
import sys
import time

from PySide6 import QtCore, QtGui

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import keyframes as K
from editbrain_shell import levels as V

DRAWER_H, DRAWER_MIN, DRAWER_MAX = 64, 30, 300
PAD = 6  # pixels above and below a drawer's lines
KEY_R = 3.5  # a keyframe's circle's radius
HIT = 6  # pixels from a circle that take hold of it
LINE_HIT = 5  # pixels from a line that Ctrl+click adds to
DRAG_PX = 4
HANDLE_PX = 36  # a chosen Bezier key's handles: this far from it, along its slope
HANDLE_R = 3  # a handle's square, half its side
# Each sound key's value written by its circle, clicked to type a new one (sound
# only; picture keys are typed in the Inspector). A preference, on unless false.
KEY_VALUES = "timeline.key_values"
SOUND_VALUES = ("level", "pan", "pan_depth", "pan_center", "lfe")
SHARES = ("pan_depth", "pan_center", "lfe")  # a track's place in a surround mix: each a share, 0 to 1


def value_text(name, v):
    """A sound key's value as written by it: "-6.0 dB", "L30"."""
    if name in SHARES:
        return f"{round(v * 100)}%"
    return V.db_text(v) if name == "level" else V.pan_text(v)


def parse_value(name, text):
    """A typed level ("-6", "-6 dB", "-inf") or pan ("L30", "C", "R50", "-30") as kept; None
    if it can't be read."""
    t = text.strip().lower().replace("db", "").replace("−", "-").strip()
    try:
        if name in SHARES:
            return max(0.0, min(1.0, float(t.replace("%", "").strip()) / 100))
        if name == "level":
            return -96.0 if t in ("-inf", "inf", "-∞") else max(-96.0, min(24.0, float(t)))
        if t in ("c", "centre", "center", "0"):
            return 0.0
        if t[:1] in ("l", "r"):
            n = float(t[1:] or 100)
            return max(-1.0, min(1.0, (-n if t[0] == "l" else n) / 100))
        return max(-1.0, min(1.0, float(t) / 100))
    except ValueError:
        return None


def _tl(obj):
    return sys.modules[type(obj).__module__]


class KeyDrawers:
    """The Timeline panel's side: which drawers are open and soloed, the keys chosen, and
    the actions."""

    def init_drawers(self):
        self.drawer_h = {}  # track id -> its drawer's height (open), as kept with the sequence
        self.key_solo = {}  # str(track id) -> the setting its drawer is soloed on
        self.key_modes = {}  # str(track id) -> "clip": a sound track's drawer showing its clips' keys
        self.key_chosen = set()  # (item id, setting, at, part)
        self.key_open = False  # a drag's preview transaction is open
        self.key_base = None  # a drag's items' keys as they were when it began, {item id: keys}
        self.key_shown = {}  # keys just written, {item id: (keys, until)}: shown till the timeline has them
        self.key_ghost = None  # while dragging: ({item id: its keys as the engine has them tried}, the chosen keys as they will be)
        self.curves = None  # the lines' values, asked of the engine (K.Curves)
        self.key_values = True  # sound keys' values written by them (KEY_VALUES)

    def keys_of(self, it):
        """An item's keys as the drawer shows them: as a drag began (while it goes on),
        else as just written (till the timeline reads them back, or a moment passes), else
        as the timeline has them. So a key let go stays where it was dropped."""
        if self.key_base is not None and it["id"] in self.key_base:
            return copy.deepcopy(self.key_base[it["id"]])
        held = self.key_shown.get(it["id"])
        if held is not None:
            keys, until = held
            if K.of(it.get("props")) == keys or time.monotonic() > until:
                self.key_shown.pop(it["id"], None)
            else:
                return copy.deepcopy(keys)
        return K.of(it.get("props"))

    def show_written(self, by_item):
        until = time.monotonic() + 3
        for iid, keys in by_item.items():
            self.key_shown[iid] = (copy.deepcopy(keys or {}), until)

    def load_drawers(self, views):
        self.drawer_h = {int(k): int(v) for k, v in (views.get(K.DRAWERS) or {}).items()}
        self.key_solo = dict(views.get(K.LANES) or {})
        self.key_modes = dict(views.get(K.MODES) or {})
        self.key_chosen = set()

    def drawer_view_changed(self, v, json_mod):
        """A view value of the sequence's that is the drawers': taken; True if it was."""
        if v.key == K.DRAWERS:
            self.drawer_h = {int(k): int(h) for k, h in ({} if v.removed else json_mod.loads(v.value_json) or {}).items()}
        elif v.key == K.LANES:
            self.key_solo = {} if v.removed else dict(json_mod.loads(v.value_json) or {})
        elif v.key == K.MODES:
            self.key_modes = {} if v.removed else dict(json_mod.loads(v.value_json) or {})
        else:
            return False
        self.canvas.update()
        return True

    def drawer_of(self, track):
        return self.drawer_h.get(track["id"], 0)

    def drawer_view(self):
        return {K.LANES: self.key_solo, K.MODES: self.key_modes}

    def items_by_id(self):
        """Everything keys are kept on, by id: each item, and each track (its own keys,
        a sound track's mix), as (track, owner)."""
        out = {it["id"]: (t, it) for t in self.tracks for it in t["items"]}
        out.update({t["id"]: (t, t) for t in self.tracks})
        return out

    def owners(self, track):
        """What a track's drawer shows the keys of: the track itself (a sound track's own
        keys, its mix), else its items."""
        return [track] if K.track_keys(track, self.drawer_view()) else track.get("items", [])

    @registry.panel_action("timeline.key_mode", "Show a track's own keyframes or its clips'")
    def key_mode(self, track=0):
        """A track's drawer (else those of the chosen tracks): its own keys (a sound track's
        mix, a picture track's montage, connected across its cuts) or its clips'
        keyframes, the other of the two."""
        tracks = self.drawer_tracks(track or None)
        if not tracks:
            return
        modes = dict(self.key_modes)
        to = "clip" if K.track_keys(tracks[0], self.drawer_view()) else "track"
        for t in tracks:
            if to == K.MODE_DEFAULT.get(t["kind"]):
                modes.pop(str(t["id"]), None)
            else:
                modes[str(t["id"])] = to
            self.drawer_h.setdefault(t["id"], DRAWER_H)
        self.key_modes = modes
        self.key_chosen = set()
        self.keep_drawers()
        self.canvas.update()
        if self.sequence:
            self.ctx.engine.set_view(self.sequence, K.MODES, modes or None)

    def keep_drawers(self):
        if self.sequence:
            self.ctx.engine.set_view(self.sequence, K.DRAWERS, {str(k): v for k, v in self.drawer_h.items()} or None)

    def set_drawer_height(self, tid, h, keep=True):
        self.drawer_h[tid] = int(min(DRAWER_MAX, max(DRAWER_MIN, h)))
        self.canvas.update()
        if keep:
            self.keep_drawers()

    def drawer_tracks(self, track=None):
        """The tracks a drawer command acts on: `track` (an id), else those whose
        selectors are on, else every track."""
        if track:
            return [t for t in self.tracks if t["id"] == int(track)]
        on = [t for t in self.tracks if t["id"] not in self.tracks_off]
        return on or list(self.tracks)

    @registry.panel_action("timeline.keyframes", "Show or hide the keyframe drawers")
    def toggle_drawers(self, track=None):
        """The keyframe drawers under the tracks chosen (their selectors on; or `track`):
        opened if any is closed, else closed."""
        tracks = self.drawer_tracks(track)
        opening = any(not self.drawer_of(t) for t in tracks)
        for t in tracks:
            if opening:
                self.drawer_h.setdefault(t["id"], DRAWER_H)
            else:
                self.drawer_h.pop(t["id"], None)
        self.canvas.update()
        self.keep_drawers()

    @registry.panel_action("timeline.solo_keys", "Solo a setting in keyframe drawers")
    def solo_keys(self, track=0, setting=""):
        """Narrow track `track`'s keyframe drawer (else those of the tracks chosen) to
        `setting` ("opacity", "level"...), or with none put them back to every line."""
        solo = dict(self.key_solo)
        for t in self.drawer_tracks(track or None):
            tid = t["id"]
            if setting:
                solo[str(tid)] = setting
                if not self.drawer_h.get(tid):
                    self.drawer_h[tid] = DRAWER_H
                    self.keep_drawers()
            else:
                solo.pop(str(tid), None)
        self.key_solo = solo
        self.canvas.update()
        if self.sequence:
            self.ctx.engine.set_view(self.sequence, K.LANES, solo or None)

    @registry.panel_action("timeline.solo_keys_off", "Solo off on every track's keyframe drawer")
    def solo_keys_off(self):
        """Every keyframe drawer back to all its lines: no setting soloed on any track."""
        self.key_solo = {}
        self.canvas.update()
        if self.sequence:
            self.ctx.engine.set_view(self.sequence, K.LANES, None)

    def key_curves(self):
        if self.curves is None:
            self.curves = K.Curves(self.ctx.engine)
        return self.curves

    def key_sig(self, it, keys):
        """What a line's values depend on, as the drawer knows it: where the item is, what
        it has set, and its keys as shown."""
        return repr((it.get("start"), it.get("dur"), it.get("source_in"), it.get("props"), keys))

    def key_step(self):
        """The lines are asked at times this far apart: two pixels."""
        return max(1, round(2 * self.fpp))

    def value_now(self, it, name, t):
        """`name` of `it` at timeline time `t`, as stored (parts): from what its line was
        drawn with, else asked of the engine. None if it has no value there."""
        step = self.key_step()
        v = self.key_curves().value(it["id"], name, round(t / step) * step)
        if v is None:
            try:
                v = self.ctx.engine.key_value(it["id"], name, t, sequence_time=True)
            except Exception:  # noqa: BLE001  (gone)
                return None
        return v

    def key_edit(self, fn):
        """A change to keys asked of the engine (`fn`, given it): its reply, or None if it
        was refused (said). One undo step, or part of a drag's preview. The keys it gives
        back are shown until the timeline has them."""
        try:
            got = fn(self.ctx.engine)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"keyframes: {ex}")
            return None
        if not self.key_open:
            self.show_written(self.keys_given(got))
        return got

    @staticmethod
    def keys_given(got):
        return {int(t): keys for t, keys in (got.get("keys") or {}).items()}

    def chosen_by_item(self):
        """The chosen keys, {item id: [(setting, at, part)]}, of items still there."""
        items = self.items_by_id()
        out = {}
        for iid, name, at, part in self.key_chosen:
            if iid in items:
                out.setdefault(iid, []).append((name, at, part))
        return out

    def key_moves(self, dv=0.0):
        """The chosen keys as MoveKeys takes them: each setting's, their chosen parts `dv`
        (in what is shown) up, kept inside the setting's drawer range."""
        out = []
        for iid, picks in self.chosen_by_item().items():
            for name in sorted({n for n, _, _ in picks}):
                lo, hi = K.info(name)[3]
                out.append({"target": iid, "setting": name, "at": sorted({at for n, at, _ in picks if n == name}), "parts": sorted({p for n, _, p in picks if n == name}),
                            "dv": K.stored(name, dv), "lo": K.stored(name, lo), "hi": K.stored(name, hi)})
        return out

    @staticmethod
    def chosen_after(moves, got):
        """The chosen keys as they are after a MoveKeys of `moves` (`got`, its reply)."""
        to = {(m["target"], m["setting"], m["from"]): m["to"] for m in got["moved"]}
        return {(m["target"], m["setting"], to[(m["target"], m["setting"], at)], p) for m in moves for at in m["at"] for p in m["parts"] if (m["target"], m["setting"], at) in to}

    def nudge_keys(self, dt=0, dv=0.0, label=None):
        if not self.key_chosen:
            self.ctx.tip(TX.tr("No keyframes are chosen: click one in a keyframe drawer (Alt+K opens them)"), self.canvas)
            return
        moves = self.key_moves(dv)
        got = self.key_edit(lambda e: e.move_keys(moves, dt, label or TX.tr("Move keyframes")))
        if got is not None:
            self.key_chosen = self.chosen_after(moves, got)
            self.canvas.update()

    @registry.panel_action("timeline.keys_up", "Raise the chosen keyframes' values a step")
    def keys_up(self, steps=1):
        """The chosen keyframes' values up `steps` steps (a step: 1% of opacity, 1 dB of
        level, a pixel of position...)."""
        self.nudge_keys(dv=self.value_step() * steps, label=TX.tr("Keyframes up"))

    @registry.panel_action("timeline.keys_down", "Lower the chosen keyframes' values a step")
    def keys_down(self, steps=1):
        """The chosen keyframes' values down `steps` steps."""
        self.nudge_keys(dv=-self.value_step() * steps, label=TX.tr("Keyframes down"))

    def value_step(self):
        names = {n for _, n, _, _ in self.key_chosen}
        return min((K.step(n) for n in names), default=1)

    @registry.panel_action("timeline.keys_earlier", "Move the chosen keyframes a frame earlier")
    def keys_earlier(self, frames=1):
        """The chosen keyframes `frames` frames earlier."""
        self.nudge_keys(dt=-self.frame_flicks() * frames, label=TX.tr("Keyframes earlier"))

    @registry.panel_action("timeline.keys_later", "Move the chosen keyframes a frame later")
    def keys_later(self, frames=1):
        """The chosen keyframes `frames` frames later."""
        self.nudge_keys(dt=self.frame_flicks() * frames, label=TX.tr("Keyframes later"))

    @registry.panel_action("timeline.reduce_keys", "Reduce keyframes")
    def reduce_keys(self, strength="", track=None):
        """Fewer keyframes, the shape kept: the chosen ones (between the first and last
        chosen of each line), else every keyframe on the chosen tracks' drawers (selectors
        on; or `track`). `strength` Light, Medium or Heavy (else as Settings ▸ Sound says);
        level allowed more error the quieter it is. One undo step."""
        from editbrain_shell import automation as AU
        items = self.items_by_id()
        spans = {}  # (owner id, setting) -> (lo, hi), or setting "" for every key it has
        if self.key_chosen:
            for iid, name, at, _ in self.key_chosen:
                lo, hi = spans.get((iid, name)) or (at, at)
                spans[(iid, name)] = (min(lo, at), max(hi, at))
        else:
            for t in self.drawer_tracks(track):
                for owner in self.owners(t):
                    spans[(owner["id"], "")] = (None, None)
        asked = [(iid, name, lo, hi) for (iid, name), (lo, hi) in spans.items() if iid in items]
        if not asked:
            self.ctx.say(TX.tr("Reduce keyframes: no keyframes here"))
            return False
        got = self.key_edit(lambda e: e.reduce_keys(asked, strength if strength in AU.STRENGTHS else ""))
        if got is None:
            return False
        before, after = got["before"], got["after"]
        if before == after:
            self.ctx.say(TX.tr("Reduce keyframes: nothing to take away") if before else TX.tr("Reduce keyframes: no keyframes here"))
            return False
        kept = {(iid, n, k["at"]) for iid, keys in self.keys_given(got).items() for n, ks in keys.items() for k in ks}
        self.key_chosen = {c for c in self.key_chosen if c[:3] in kept}
        self.canvas.update()
        self.ctx.say(TX.tr("Reduce keyframes ({strength}): {before} → {after} keys", strength=TX.tr(AU.STRENGTH_TITLES[got["strength"]]), before=before, after=after))
        return True

    @registry.panel_action("timeline.delete_keyframes", "Delete the chosen keyframes")
    def delete_keyframes(self):
        """The chosen keyframes taken off, on every track they are on, as one undo step."""
        if not self.key_chosen:
            return False
        picks = {}
        for iid, by in self.chosen_by_item().items():
            for name, at, _ in by:
                picks.setdefault((iid, name), set()).add(at)
        n = sum(len(ats) for ats in picks.values())
        asked = [(iid, name, sorted(ats)) for (iid, name), ats in picks.items()]
        if asked and self.key_edit(lambda e: e.delete_keys(asked, "Delete keyframes" if n > 1 else "Delete keyframe")) is not None:
            self.key_chosen = set()
            self.canvas.update()
        return True

    @registry.panel_action("timeline.add_keyframe", "Add a keyframe at the playhead on the chosen tracks")
    def add_keyframe(self, track=None):
        """A keyframe at the playhead on each chosen track (selector on; or `track`), on its
        soloed setting else its default (opacity, level), at the value it has there: on
        the item under the playhead."""
        at = self.playhead_flicks()
        asked = {}  # (owner id, setting): one key each (a clip's tracks share its keys)
        for t in self.drawer_tracks(track):
            it = next((i for i in self.owners(t) if K.covers(i, at)), None)
            if it is None:
                continue
            asked[(it["id"], K.target(t, self.drawer_view()))] = True
            self.drawer_h.setdefault(t["id"], DRAWER_H)
        if not asked:
            self.ctx.tip(TX.tr("Nothing under the playhead on the chosen tracks to key"), self.canvas)
            return
        self.keep_drawers()
        (iid, name), also = next(iter(asked)), list(asked)[1:]
        chosen, shown = set(), {}
        try:
            got = self.ctx.engine.set_key(iid, name, at, sequence_time=True, label=TX.tr("Add keyframes") if also else TX.tr("Add keyframe"), also=also)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"keyframes: {ex}")
            return
        for g in [got] + got.get("also", []):
            chosen |= {(g["target"], g["setting"], g["at"], p) for p in range(len(K.info(g["setting"])[1]))}
            shown.update(self.keys_given(g))
        self.show_written(shown)
        self.key_chosen = chosen
        self.canvas.update()

    def add_key_at(self, track, it, name, t):
        """Ctrl+click on a line: a key on `it`'s `name` at timeline time `t` (a frame), at
        the line's value there."""
        got = self.key_edit(lambda e: e.set_key(it["id"], name, t, sequence_time=True, label=TX.tr("Add keyframe")))
        if got is not None:
            self.key_chosen = {(it["id"], name, got["at"], p) for p in range(len(K.info(name)[1]))}
            self.canvas.update()

    @registry.panel_action("timeline.key_values", "Show or hide sound keyframes' values")
    def toggle_key_values(self):
        """Each level and pan keyframe's value written by it in the sound tracks' drawers,
        clicked to type a new one; or not (Settings > Timeline > Keyframe values)."""
        try:
            self.ctx.engine.set_preference(KEY_VALUES, not self.key_values)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")

    def set_key_value(self, it, name, at, value):
        """Key `at` of `it`'s `name` given `value` (as kept), one undo step."""
        if K.key_index(self.keys_of(it).get(name, []), at) is None:
            return
        self.key_edit(lambda e: e.set_key(it["id"], name, at, value=value, label=f"{K.label(name)} keyframe"))
        self.canvas.update()

    def begin_key_drag(self):
        items = self.items_by_id()
        self.key_base = {iid: self.keys_of(items[iid][1]) for iid in self.chosen_by_item()}
        try:
            self.ctx.engine.begin(TX.tr("Move keyframes"), preview=True)
            self.key_open = True
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"keyframes: {ex}")

    def key_drag_to(self, dt, dv):
        """While dragging: the chosen keys tried moved by (dt, dv) from where they were."""
        if not self.key_open:
            return
        try:
            self.ctx.engine.abort(reopen=True)
        except Exception:  # noqa: BLE001
            pass
        moves = self.key_moves(dv)
        got = self.key_edit(lambda e: e.move_keys(moves, dt, TX.tr("Move keyframes")))
        if got is not None:
            self.key_ghost = (self.keys_given(got), self.chosen_after(moves, got))

    def end_key_drag(self, dt, dv, keep):
        ghost, self.key_ghost = self.key_ghost, None
        if not self.key_open:
            self.key_base = None
            return
        try:
            if keep and (dt or dv) and ghost is not None:
                self.ctx.engine.commit()
                self.key_chosen = ghost[1]
                self.show_written(ghost[0])  # where it was let go, till the timeline has it
            else:
                self.ctx.engine.abort()
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"keyframes: {ex}")
        self.key_open = False
        self.key_base = None

    def begin_handle_drag(self):
        try:
            self.ctx.engine.begin(TX.tr("Bezier handle"), preview=True)
            self.key_open = True
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"keyframes: {ex}")

    def handle_drag_to(self, it, name, at, part, side, slope, both):
        """While dragging a handle: the key of `name` at `at` tried Bezier with its slope
        for `part` leaving (`side` "out") or arriving ("in") set to `slope` (value a
        second), both sides alike with `both`. {item id: its keys so}, or None if the key
        is gone."""
        if not self.key_open:
            return None
        try:
            self.ctx.engine.abort(reopen=True)
            return self.keys_given(self.ctx.engine.set_key_handle(it["id"], name, at, part, side, slope, both=both, label=TX.tr("Bezier handle")))
        except Exception:  # noqa: BLE001  (the key is gone: the drag does nothing)
            return None

    def end_handle_drag(self, by_item, keep):
        if not self.key_open:
            return
        try:
            if keep and by_item:
                self.ctx.engine.commit()
                self.show_written(by_item)
            else:
                self.ctx.engine.abort()
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"keyframes: {ex}")
        self.key_open = False

    def keys_interp(self, interp="linear"):
        """The chosen keyframes' way: linear, hold, bezier, auto, ease_in or ease_out."""
        if interp not in K.INTERPS:
            self.ctx.say(TX.tr("keyframes move {ways}, not {way}", ways=", ".join(K.INTERPS), way=repr(interp)))
            return
        if not self.key_chosen:
            self.ctx.tip(TX.tr("No keyframes are chosen: click one in a keyframe drawer (Alt+K opens them)"), self.canvas)
            return
        picks = {}
        for iid, by in self.chosen_by_item().items():
            for name, at, _ in by:
                picks.setdefault((iid, name), set()).add(at)
        asked = [(iid, name, sorted(ats)) for (iid, name), ats in picks.items()]
        if asked:
            self.key_edit(lambda e: e.set_key_interp(asked, interp, K.INTERP_TITLES[interp]))

    @registry.panel_action("timeline.keys_linear", "Chosen keyframes: linear")
    def keys_linear(self):
        """The chosen keyframes move in straight lines to the next."""
        self.keys_interp("linear")

    @registry.panel_action("timeline.keys_hold", "Chosen keyframes: hold")
    def keys_hold(self):
        """The chosen keyframes hold their value until the next."""
        self.keys_interp("hold")

    @registry.panel_action("timeline.keys_bezier", "Chosen keyframes: Bezier")
    def keys_bezier(self):
        """The chosen keyframes smooth, by their own slopes (from their neighbors until set)."""
        self.keys_interp("bezier")

    @registry.panel_action("timeline.keys_auto", "Chosen keyframes: Auto Bezier")
    def keys_auto(self):
        """The chosen keyframes smooth, their slopes made from their neighbors."""
        self.keys_interp("auto")

    @registry.panel_action("timeline.keys_ease_in", "Chosen keyframes: ease in")
    def keys_ease_in(self):
        """The chosen keyframes arrived at slowly."""
        self.keys_interp("ease_in")

    @registry.panel_action("timeline.keys_ease_out", "Chosen keyframes: ease out")
    def keys_ease_out(self):
        """The chosen keyframes left slowly."""
        self.keys_interp("ease_out")


class DrawerCanvas:
    """The canvas's side: where the drawers are, drawing them, and the mouse in them."""

    def drawers(self):
        """[(track, top, height)] of the open drawers, under their lanes, scrolled."""
        o = self.owner
        return [(t, top + lh, o.drawer_of(t)) for t, top, lh in self.lanes() if o.drawer_of(t)]

    def drawer_at(self, y):
        """The drawer at `y`: none under the ruler, where a scrolled drawer is hidden."""
        if y < _tl(self).RULER_H:
            return None
        return next(((t, top, dh) for t, top, dh in self.drawers() if top <= y < top + dh), None)

    def value_y(self, name, v, top, dh):
        """Where value `v` (stored) of `name` is in a drawer at `top`, `dh` tall."""
        if name == "level":
            f = V.frac_of(v)
        else:
            lo, hi = K.info(name)[3]
            f = (K.shown(name, v) - lo) / ((hi - lo) or 1)
        return top + PAD + (dh - 2 * PAD) * (1 - min(1.0, max(0.0, f)))

    def shown_per_px(self, name, dh):
        """How much of what is shown a pixel of height is, in a drawer `dh` tall."""
        lo, hi = (V.BOTTOM_DB, V.TOP_DB) if name == "level" else K.info(name)[3]
        return (hi - lo) / max(1, dh - 2 * PAD)

    def drawn_keys(self):
        """While dragging keys or a handle: each item's keys as they will be; else None."""
        h = self.held
        if h and h[0] == "keys" and h[4] is not None and self.owner.key_ghost is not None:
            return self.owner.key_ghost[0]
        if h and h[0] == "handle" and h[-1] is not None:
            return h[-1]
        return None

    def dy_dv(self, name, v, top, dh):
        """Pixels down a drawer per unit up of `name` (stored) at `v`: negative, the
        drawer's scale there (level's is the faders', not straight)."""
        lo, hi = (V.BOTTOM_DB, V.TOP_DB) if name == "level" else K.info(name)[3]
        eps = K.stored(name, (hi - lo) / 2000)
        d = (self.value_y(name, v + eps, top, dh) - self.value_y(name, v - eps, top, dh)) / (2 * eps)
        if abs(d) < 1e-9:  # at an end of the range, where the line is held: its straight scale
            d = -(dh - 2 * PAD) / (K.stored(name, hi - lo) or 1)
        return d

    def handle_points(self, name, key, part, kx, ky, top, dh):
        """A key's handles, (arriving, leaving) points, HANDLE_PX from it along its slopes
        as drawn. `key` as the engine gave it, with the slopes it moves with."""
        pxps = K.FLICKS / self.owner.fpp  # pixels a second
        dydv = self.dy_dv(name, key["v"][part], top, dh)
        out = []
        for incoming in (True, False):
            sl = key["in" if incoming else "out"][part]
            m = sl * dydv / pxps  # pixels down per pixel along
            n = (1 + m * m) ** 0.5
            sx = -1 if incoming else 1
            out.append(QtCore.QPointF(kx + sx * HANDLE_PX / n, ky + sx * m * HANDLE_PX / n))
        return out

    def slope_at(self, name, v, kx, ky, pos, side, top, dh):
        """The slope (value a second) a handle dragged to `pos` gives, the handle kept on
        its side of the key."""
        dx = pos.x() - kx
        dx = max(dx, 2.0) if side == "out" else min(dx, -2.0)
        m = (pos.y() - ky) / dx
        return m * (K.FLICKS / self.owner.fpp) / self.dy_dv(name, v, top, dh)

    def paint_drawers(self, p, t, w, h, lo, hi):
        o = self.owner
        TL = _tl(self)
        ghost = self.drawn_keys()
        chosen = o.key_chosen if ghost is None or self.held[0] == "handle" else o.key_ghost[1]
        self.handle_hits = []  # (point, side, item, setting, at, part, key x, key y, top, height)
        handles = ghost is None or self.held[0] == "handle"
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        fm = QtGui.QFontMetrics(p.font())
        self.value_hits = []  # (rect, item, setting, at): a sound key's value written by it
        # Every line in view, then their values asked of the engine in one query (those
        # not already known), at times two pixels apart on a grid that scrolling keeps.
        cv, step = o.key_curves(), o.key_step()
        lines, wants, believed = {}, [], {}
        for track, top, dh in self.drawers():
            if top + dh < TL.RULER_H or top > h:
                continue
            items = [it for it in o.owners(track) if "source_in" not in it or (it["start"] < hi and it["start"] + it["dur"] > lo)]
            for it in items:
                shown = ghost.get(it["id"]) if ghost and it["id"] in ghost else o.keys_of(it)
                if "source_in" in it:
                    a, b = max(self.x_of(it["start"]), TL.HEADER_W), min(self.x_of(it["start"] + it["dur"]), w)
                    first, last = it["start"] // step - 1, (it["start"] + it["dur"]) // step + 1
                else:
                    a, b = max(self.x_of(0), TL.HEADER_W), w
                    first, last = -1, None
                if b <= a:
                    continue
                k0, k1 = int(self.flicks_at(a) // step), int(-(-self.flicks_at(b) // step))
                n = k1 - k0 + 1
                times = [k * step for k in range(k0, k1 + 1)]
                more = [k * step for k in range(max(first, k0 - n), min(k1 + n, k1 + n if last is None else last) + 1)]
                sig = o.key_sig(it, shown)
                for name in K.drawn(track, o.drawer_view()):
                    keys = shown.get(name)
                    if not keys and name != K.DEFAULT.get(track["kind"]):
                        continue
                    lines[(track["id"], it["id"], name)] = (keys, a, b, times)
                    wants.append((it["id"], name, sig, step, times, more))
                    believed[(it["id"], name)] = keys or []
        cv.fill(wants, believed)
        for track, top, dh in self.drawers():
            if top + dh < TL.RULER_H or top > h:
                continue
            p.fillRect(QtCore.QRectF(TL.HEADER_W, top, w - TL.HEADER_W, dh), t.color("window"))
            hl = self.hair()
            p.fillRect(QtCore.QRectF(TL.HEADER_W, top + dh - hl, w - TL.HEADER_W, hl), t.color("lane_edge"))
            # The track's own keys (its mix) across its whole width, else each item's.
            items = [it for it in o.owners(track) if "source_in" not in it or (it["start"] < hi and it["start"] + it["dur"] > lo)]
            names = K.drawn(track, o.drawer_view())
            for name in names:
                col = QtGui.QColor(K.colour(name))
                for it in items:
                    if (track["id"], it["id"], name) not in lines:
                        continue
                    keys, a, b, times = lines[(track["id"], it["id"], name)]
                    # Unkeyed, the default's line is dimmer: a line to add keys to.
                    pen = QtGui.QPen(col if keys else QtGui.QColor(col.red(), col.green(), col.blue(), 110), 0)
                    pen.setCosmetic(True)
                    p.setPen(pen)
                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)  # a line, never filled (a key's circle leaves its brush)
                    known = [(tt, v) for tt in times if (v := cv.value(it["id"], name, tt)) is not None]
                    if known:
                        p.save()
                        p.setClipRect(QtCore.QRectF(a, top, b - a, dh), QtCore.Qt.ClipOperation.IntersectClip)
                        for part in range(len(known[0][1])):
                            path = QtGui.QPainterPath()
                            if len(known) == 1:
                                y = self.value_y(name, known[0][1][part], top, dh)
                                path.moveTo(a, y)
                                path.lineTo(b, y)
                            for n, (tt, v) in enumerate(known if len(known) > 1 else []):
                                y = self.value_y(name, v[part], top, dh)
                                if n == 0:
                                    path.moveTo(self.x_of(tt), y)
                                else:
                                    path.lineTo(self.x_of(tt), y)
                            p.drawPath(path)
                        p.restore()
                    for k in keys or []:
                        kx = self.x_of(K.timeline_time(it, k["at"]))
                        if kx < a - 1 or kx > b + 1:
                            continue
                        for part, v in enumerate(K.parts(k["v"])):
                            ky = self.value_y(name, v, top, dh)
                            on = (it["id"], name, k["at"], part) in chosen
                            if on and handles and k.get("i") in ("bezier", "auto") and (moves := cv.key(it["id"], name, k["at"])) is not None and part < len(moves["in"]):
                                # A chosen smooth key's handles, along its slopes as drawn.
                                for side, hp in zip(("in", "out"), self.handle_points(name, moves, part, kx, ky, top, dh)):
                                    p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1))
                                    p.drawLine(QtCore.QPointF(kx, ky), hp)
                                    p.setBrush(col)
                                    p.drawRect(QtCore.QRectF(hp.x() - HANDLE_R, hp.y() - HANDLE_R, 2 * HANDLE_R, 2 * HANDLE_R))
                                    self.handle_hits.append((hp, side, it, name, k["at"], part, kx, ky, top, dh))
                            r = KEY_R + (1 if on else 0)
                            p.setPen(QtGui.QPen(QtGui.QColor("#ffffff") if on else col.darker(250), 1))
                            p.setBrush(QtGui.QColor("#ffffff") if on else col)
                            p.drawEllipse(QtCore.QPointF(kx, ky), r, r)
                            if o.key_values and track["kind"] == "Audio" and name in SOUND_VALUES:
                                text = value_text(name, v)
                                tw = fm.horizontalAdvance(text) + 4
                                ty = ky - fm.height() - 2 if ky - fm.height() - 2 >= top else ky + 3
                                box = QtCore.QRectF(kx + 5, ty, tw, fm.height())
                                p.fillRect(box, t.color("window", 200))
                                p.setPen(col)
                                p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, text)
                                self.value_hits.append((box, it, name, k["at"]))
        if self.held and self.held[0] == "keybox" and self.held[3] is not None:
            p.setPen(QtGui.QPen(t.color("selected"), 1, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(t.color("selected", 30))
            p.drawRect(self.held[3])
        p.restore()

    def paint_drawer_headers(self, p, t, fm, h):
        """Each open drawer's header: its lines' labels in their colors (solo said), over
        the header column."""
        o = self.owner
        TL = _tl(self)
        for track, top, dh in self.drawers():
            if top + dh < TL.RULER_H or top > h:
                continue
            p.fillRect(QtCore.QRectF(0, top, TL.HEADER_W, dh), t.color("window"))
            p.fillRect(QtCore.QRectF(0, top + dh - self.hair(), TL.HEADER_W, self.hair()), t.color("edge"))
            solo = K.solo_of(o.drawer_view(), track)
            y = top + 2
            names = K.drawn(track, o.drawer_view())
            for name in names:
                if y + fm.height() > top + dh:
                    break
                p.setPen(QtGui.QColor(K.colour(name)))
                kind = "  · track" if K.track_keys(track, o.drawer_view()) else "  · clips"
                text = K.label(name) + kind + ("  · solo" if solo == name else "")
                p.drawText(QtCore.QRectF(TL.SOURCE_W + 6, y, TL.HEADER_W - TL.SOURCE_W - 10, fm.height()), QtCore.Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, int(TL.HEADER_W - TL.SOURCE_W - 10)))
                y += fm.height()

    def paint_key_marks(self, p, it, keyed, a, b, top, lh):
        """A clip whose drawer is closed: a small mark along its bottom edge at each of its
        keyframes, of any setting, so keys are never hidden."""
        ats = sorted({k["at"] for keys in keyed.values() for k in keys})
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        for at in ats:
            x = self.x_of(K.timeline_time(it, at))
            if a <= x <= b:
                p.setBrush(QtGui.QColor("#ffffff"))
                p.drawEllipse(QtCore.QPointF(x, top + lh - 5), 2.5, 2.5)
        p.restore()

    def triangle(self, track, top, lh):
        """The button in a track's header that opens its drawer (the timeline's header
        buttons: the triangle, lock, M, S), or None in a lane too short for them."""
        return next((r for which, r in self.header_buttons(track, top, lh) if which == "keys"), None)

    def triangle_at(self, pos):
        if pos.y() < _tl(self).RULER_H:
            return None
        for track, top, lh in self.lanes():
            r = self.triangle(track, top, lh)
            if r is not None and r.adjusted(-1, -1, 1, 1).contains(pos):
                return track
        return None

    def drawer_edge(self, pos):
        """The drawer whose bottom edge is under the mouse in the header column: (track, height)."""
        TL = _tl(self)
        if pos.x() >= TL.HEADER_W or pos.y() < TL.RULER_H:
            return None
        for track, top, dh in self.drawers():
            if abs(pos.y() - (top + dh)) <= TL.EDGE:
                return track, dh
        return None

    def key_at(self, pos):
        """The keyframe under the mouse in a drawer: (track, item, setting, at, part), or None."""
        d = self.drawer_at(pos.y())
        if d is None or pos.x() < _tl(self).HEADER_W:
            return None
        track, top, dh = d
        best = None
        for name in K.drawn(track, self.owner.drawer_view()):
            for it in self.owner.owners(track):
                for k in self.owner.keys_of(it).get(name, []):
                    kx = self.x_of(K.timeline_time(it, k["at"]))
                    if abs(kx - pos.x()) > HIT:
                        continue
                    for part, v in enumerate(K.parts(k["v"])):
                        dd = (kx - pos.x()) ** 2 + (self.value_y(name, v, top, dh) - pos.y()) ** 2
                        if dd <= HIT * HIT and (best is None or dd <= best[0]):
                            best = (dd, (track, it, name, k["at"], part))
        return best[1] if best else None

    def line_at(self, pos):
        """The line under the mouse in a drawer: (track, item, setting), the nearest within
        LINE_HIT pixels (else the drawer's soloed or default setting), or None off any item."""
        d = self.drawer_at(pos.y())
        if d is None:
            return None
        track, top, dh = d
        t = self.flicks_at(pos.x())
        it = next((i for i in self.owner.owners(track) if K.covers(i, t)), None)
        if it is None:
            return None
        best = None
        for name in K.drawn(track, self.owner.drawer_view()):
            all_keys = self.owner.keys_of(it)
            keys = all_keys.get(name)
            if not keys and name != K.DEFAULT.get(track["kind"]):
                continue
            for v in self.owner.value_now(it, name, t) or []:
                dd = abs(self.value_y(name, v, top, dh) - pos.y())
                if dd <= LINE_HIT and (best is None or dd < best[0]):
                    best = (dd, name)
        name = best[1] if best else K.target(track, self.owner.drawer_view())
        return track, it, name

    def keys_in(self, box):
        """The keyframes inside `box` on every drawer it crosses."""
        out = set()
        for track, top, dh in self.drawers():
            if top + dh < box.top() or top > box.bottom():
                continue
            for name in K.drawn(track, self.owner.drawer_view()):
                for it in self.owner.owners(track):
                    for k in self.owner.keys_of(it).get(name, []):
                        kx = self.x_of(K.timeline_time(it, k["at"]))
                        for part, v in enumerate(K.parts(k["v"])):
                            if box.contains(QtCore.QPointF(kx, self.value_y(name, v, top, dh))):
                                out.add((it["id"], name, k["at"], part))
        return out

    def drawer_press(self, pos, e):
        """A press in a drawer, its header or a track's triangle: taken (True), or not."""
        o = self.owner
        TL = _tl(self)
        mods = e.modifiers()
        Mod = QtCore.Qt.KeyboardModifier
        add = bool(mods & (Mod.ShiftModifier | Mod.ControlModifier))
        if pos.x() < TL.HEADER_W and (tr := self.triangle_at(pos)) is not None:
            o.toggle_drawers(track=tr["id"])
            return True
        if (edge := self.drawer_edge(pos)) is not None:
            self.held = ("drawer_h", edge[0]["id"], pos.y(), edge[1])
            return True
        d = self.drawer_at(pos.y())
        if d is None:
            return False
        if pos.x() < TL.HEADER_W:
            return True  # its labels: the menu is on the right button
        if o.side == "source" and not getattr(o, "clip_view", 0):
            o.ctx.tip(TX.tr(o.SOURCE_ONLY_LOOKS), self)
            return True
        label = next((v for v in getattr(self, "value_hits", []) if v[0].contains(pos)), None)
        if label is not None and not mods:
            self.edit_key_value(*label)
            return True
        grip = next((g for g in getattr(self, "handle_hits", []) if abs(g[0].x() - pos.x()) <= HIT and abs(g[0].y() - pos.y()) <= HIT), None)
        if grip is not None:
            # A handle: dragged, it sets the key's slope there, both sides alike (Ctrl:
            # that side alone); the key becomes Bezier.
            _, side, it, name, at, part, kx, ky, top, dh = grip
            self.held = ("handle", pos, (it, name, at, part, side, kx, ky, top, dh), bool(mods & Mod.ControlModifier), None)
            return True
        hit = self.key_at(pos)
        if hit is not None:
            track, it, name, at, part = hit
            k = (it["id"], name, at, part)
            if mods & Mod.ControlModifier and k in o.key_chosen:
                o.key_chosen.discard(k)
                self.held = None
                self.update()
                return True
            if k not in o.key_chosen:
                o.key_chosen = (o.key_chosen | {k}) if add else {k}
            self.held = ("keys", pos, bool(mods & Mod.ShiftModifier), name, None, d[2])
            self.update()
            return True
        if mods & Mod.ControlModifier and (ln := self.line_at(pos)) is not None:
            track, it, name = ln
            f = o.frame_flicks()
            t = round(self.flicks_at(pos.x()) / f) * f
            o.add_key_at(track, it, name, t)
            return True
        if not add:
            o.key_chosen = set()
        self.held = ("keybox", pos, add, None)
        self.update()
        return True

    def edit_key_value(self, box, it, name, at):
        """A sound key's value typed where it is written: Enter keeps it, Esc does not."""
        o = self.owner
        TL = _tl(self)
        k = next((k for k in o.keys_of(it).get(name, []) if k["at"] == at), None)
        if k is None:
            return
        ed = TL.NameEdit(value_text(name, K.parts(k["v"])[0]), self)
        ed.setGeometry(int(box.left()), int(box.top()) - 3, max(int(box.width()) + 24, 64), int(box.height()) + 6)
        ed.selectAll()
        done = []

        def finish(keep):
            if done:
                return
            done.append(1)
            text = ed.text()
            ed.deleteLater()
            if not keep:
                return
            v = parse_value(name, text)
            if v is None:
                o.ctx.tip(TX.tr("{what} is a number: -6 or -6 dB for level, L30, C or R50 for pan", what=K.label(name)), self)
                return
            o.set_key_value(it, name, at, v)
        ed.finished = finish
        ed.returnPressed.connect(lambda: finish(True))
        ed.show()
        ed.setFocus()
        self.value_editor = ed

    def drawer_move(self, pos, e):
        """The mouse moved holding something of a drawer's: True if it was."""
        o = self.owner
        h = self.held
        if not h:
            return False
        if h[0] == "drawer_h":
            _, tid, y0, h0 = h
            o.set_drawer_height(tid, h0 + pos.y() - y0, keep=False)
            return True
        if h[0] == "keybox":
            p0 = h[1]
            if h[3] is None and (pos - p0).manhattanLength() < DRAG_PX:
                return True
            self.held = (*h[:3], QtCore.QRectF(p0, pos).normalized())
            self.update()
            return True
        if h[0] == "handle":
            p0, (it, name, at, part, side, kx, ky, top, dh), alone, made = h[1], h[2], h[3], h[4]
            if made is None and (pos - p0).manhattanLength() < DRAG_PX:
                return True
            if made is None:
                o.begin_handle_drag()
            k = next((k for k in o.keys_of(it).get(name, []) if k["at"] == at), None)
            if k is None:
                return True
            slope = self.slope_at(name, K.parts(k["v"])[part], kx, ky, pos, side, top, dh)
            by_item = o.handle_drag_to(it, name, at, part, side, slope, not (alone or e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)) or made
            self.held = (h[0], p0, h[2], alone, by_item)
            self.update()
            return True
        if h[0] == "keys":
            p0, _, name, _, dh = h[1], h[2], h[3], h[4], h[5]
            dx, dy = pos.x() - p0.x(), pos.y() - p0.y()
            if h[4] is None and abs(dx) + abs(dy) < DRAG_PX:
                return True
            if h[4] is None:
                o.begin_key_drag()
            if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:  # only the way moved most
                if abs(dx) >= abs(dy):
                    dy = 0
                else:
                    dx = 0
            f = o.frame_flicks()
            dt = round(dx * o.fpp / f) * f
            dv = -dy * self.shown_per_px(name, dh)
            self.held = (h[0], p0, h[2], name, (dt, dv), dh)
            o.key_drag_to(dt, dv)
            self.update()
            return True
        return False

    def drawer_release(self, pos, e):
        o = self.owner
        h = self.held
        if not h or h[0] not in ("drawer_h", "keybox", "keys", "handle"):
            return False
        self.held = None
        if h[0] == "handle":
            if h[4] is not None:
                o.end_handle_drag(h[4], keep=True)
        if h[0] == "drawer_h":
            o.keep_drawers()
        elif h[0] == "keybox":
            if h[3] is not None:
                found = self.keys_in(h[3])
                o.key_chosen = (o.key_chosen | found) if h[2] else found
        elif h[0] == "keys":
            if h[4] is not None:
                o.end_key_drag(*h[4], keep=True)
        self.update()
        return True

    def drawer_menu(self, pos):
        """The right-click menu of a drawer (or its header): solo each line, solo off,
        the chosen keys' way of moving, add and delete."""
        o = self.owner
        d = self.drawer_at(pos.y())
        if d is None:
            return None
        track = d[0]
        M = _tl(self).M
        f = o.frame_flicks()
        at = round(self.flicks_at(pos.x()) / f) * f
        m = M.Menu(o.ctx, "timeline.keys", TX.tr("Keyframes"), help="panel/timeline", thing={"track": track["id"], "at": at})
        names = K.drawn(track, {})  # every line it has, soloed or not
        solo = K.solo_of(o.drawer_view(), track)
        s = m.sub(TX.tr("Solo"))
        for name in names:
            s.command("timeline.solo_keys", K.label(name), checked=solo == name, track=track["id"], setting="" if solo == name else name)
        s.sep()
        s.command("timeline.solo_keys", TX.tr("Off on this track"), track=track["id"], setting="", why=None if solo else TX.tr("nothing is soloed here"))
        m.command("timeline.solo_keys_off", why=None if o.key_solo else TX.tr("nothing is soloed"))
        m.sep()
        m.command("timeline.add_keyframe", TX.tr("Add keyframe at the playhead"), track=track["id"])
        m.command("timeline.delete_keyframes", why=None if o.key_chosen else TX.tr("no keyframes are chosen"))
        from editbrain_shell import automation as AU
        red = m.sub(TX.tr("Reduce keyframes"))
        for st in AU.STRENGTHS:
            red.command("timeline.reduce_keys", (TX.tr("{strength} (the chosen)", strength=TX.tr(AU.STRENGTH_TITLES[st])) if o.key_chosen else TX.tr("{strength} (this track)", strength=TX.tr(AU.STRENGTH_TITLES[st]))), strength=st,
                        **({} if o.key_chosen else {"track": track["id"]}))
        if o.key_chosen:
            way = m.sub(TX.tr("How the chosen keys move"))
            for interp in K.INTERPS:
                way.command(f"timeline.keys_{interp}", TX.tr(K.INTERP_TITLES[interp]))
        m.sep()
        mine = K.track_keys(track, o.drawer_view())
        whole = TX.tr("Show the track's keyframes (its mix)") if track["kind"] == "Audio" else TX.tr("Show the track's keyframes (its montage)")
        m.command("timeline.key_mode", TX.tr("Show the clips' keyframes") if mine else whole, track=track["id"])
        if track["kind"] == "Audio":
            m.command("timeline.key_values", TX.tr("Values by the keys"), checked=o.key_values)
        m.command("timeline.keyframes", TX.tr("Close this drawer"), track=track["id"])
        return m

