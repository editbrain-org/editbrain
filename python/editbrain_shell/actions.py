"""Actions: everything the interface can do, by name. Keys, menus, the command palette and
scripts all run the same actions; the keymap only says which key runs which.

An action runs with a context: the panel that had focus (its kind picks the keymap
section tried first) and the engine. Focus picks the active monitor, as in Avid: a
monitor makes itself active and the timeline makes record active, so the transport
and marking keys always mean the monitor last worked in.

    keymap = {"anywhere": {"j": "editbrain.shuttle_back", ...},
              "timeline": {...}, "monitor": {...}, "bin": {...}}

kept as its changes over the default keys ({"changes": {section: {key: binding or
None}}}: see applied).

A key is its modifiers then its name, joined by "+": "l", "shift+l", "ctrl+space",
"arrowright", "f5" (as the engine's own key map). A binding is an action's name, or
{"action": name, "args": {...}}.

The transport keys (J, K, L, the arrows) go to the engine as KeyInput, pressed and let
go, so they play exactly as its own window's keys do: hold K and tap J or L for a
frame, keep it down for slow play.
"""

import os
import sys
from dataclasses import dataclass, field
from fractions import Fraction

from PySide6 import QtCore

from editbrain import text as TX

from . import trail

K = QtCore.Qt.Key
MODIFIERS = ("ctrl", "alt", "shift", "meta")
# macOS letters a key the Mac way: each modifier its sign, in the order its menus use
# (⌃⌥⇧⌘), no plus between. Qt gives the Command key as Ctrl there and the Control key as
# Meta, so a keymap's "ctrl" is ⌘ and its "meta" ⌃: the keymap itself is written the same
# on every system, and only what is shown differs.
MAC = sys.platform == "darwin"
MAC_SIGNS = (("meta", "⌃"), ("alt", "⌥"), ("shift", "⇧"), ("ctrl", "⌘"))
FLICKS = 705_600_000


@dataclass
class Action:
    name: str
    title_as: object  # as declared: the English, or a function giving it in the language
    fn: object
    doc_as: object = ""
    repeat: bool = False  # held down, it runs again (steps); else once a press
    args: dict = field(default_factory=dict)  # for a palette entry of a named thing
    engine_key: str = ""  # a transport action the engine plays from keys (KeyInput)

    @property
    def title(self):
        """Its title in the language chosen (editbrain.text)."""
        return TX.shown(self.title_as)

    @property
    def doc(self):
        """Its help in the language chosen."""
        return TX.shown(self.doc_as)


ACTIONS = {}


def action(name, title, repeat=False, engine_key=""):
    def reg(fn):
        ACTIONS[name] = Action(name, title, fn, TX.doc_of(fn), repeat, engine_key=engine_key)
        return fn
    return reg


class Context:
    """Where an action runs: the shell, the focused panel (or None) and the engine."""

    def __init__(self, shell, panel=None):
        self.shell, self.panel, self.engine = shell, panel, shell.engine
        self._status = None

    @property
    def theme(self):
        """The shell's theme: what controls built by an action's own window size and
        color themselves with (controls.Button reads ctx.theme)."""
        return self.shell.theme

    def status(self):
        if self._status is None:
            self._status = self.engine.status()
        return self._status

    def monitor(self, role=None):
        """A monitor's state: "source", "record", or the active one."""
        want = {"record": 1, "source": 2}.get(role)
        return next(m for m in self.status().monitors if (m.monitor == want if want else m.active))


def run(ctx, binding):
    """Run a binding (a name or {"action", "args"}); a problem is said, not raised."""
    name, args = (binding, {}) if isinstance(binding, str) else (binding.get("action"), binding.get("args") or {})
    a = ACTIONS.get(name)
    if a is None:
        ctx.shell.say(TX.tr("no action {name}", name=repr(name)))
        return
    trail.did("did", f"{a.title} ({name})" + (f" {args}" if args else ""))  # what led up to a bug note
    from editbrain_shell import generating
    why = generating.held(ctx.shell, name)
    if why:  # a shot being made on this machine: playing and editing wait
        ctx.shell.say(f"{a.title}: {why}")
        return
    from editbrain_shell import ai_policy_ui
    why = ai_policy_ui.held(ctx.shell, name)
    if why:  # the production's AI policy doesn't allow it
        ctx.shell.say(why)
        return
    try:
        a.fn(ctx, **{**a.args, **args})
    except Exception as e:  # noqa: BLE001  (an engine refusal is shown, not fatal)
        ctx.shell.say(f"{a.title}: {e}")


# Keys.

NAMES = {K.Key_Space: "space", K.Key_Left: "arrowleft", K.Key_Right: "arrowright", K.Key_Up: "arrowup", K.Key_Down: "arrowdown",
         K.Key_Home: "home", K.Key_End: "end", K.Key_PageUp: "pageup", K.Key_PageDown: "pagedown", K.Key_Escape: "escape",
         K.Key_Return: "enter", K.Key_Enter: "enter", K.Key_Tab: "tab", K.Key_Backtab: "tab", K.Key_Backspace: "backspace",
         K.Key_Delete: "delete", K.Key_Insert: "insert"}
DIGIT_ROW = {10 + i: str((i + 1) % 10) for i in range(10)}  # X11 key codes of 1 to 0
# X11 key codes of the punctuation keys (US): with Shift, Qt names them by the shifted
# character ("{" for "["), so they are named by their key, as the digits are.
PUNCTUATION_ROW = {49: "`", 20: "-", 21: "=", 34: "[", 35: "]", 51: "\\", 47: ";", 48: "'", 59: ",", 60: ".", 61: "/"}
KEYPAD = {**{getattr(K, f"Key_{i}"): f"num{i}" for i in range(10)}, K.Key_Enter: "numenter", K.Key_Period: "numdot", K.Key_Comma: "numdot",
          K.Key_Plus: "numplus", K.Key_Minus: "numminus", K.Key_Asterisk: "numstar", K.Key_Slash: "numslash"}
BARE = {K.Key_Shift, K.Key_Control, K.Key_Alt, K.Key_Meta, K.Key_AltGr, K.Key_CapsLock, K.Key_NumLock, K.Key_unknown}


def key_name(event):
    """A key press as the keymap names it, or None for a modifier alone."""
    k = K(event.key())
    if k in BARE:
        return None
    if event.modifiers() & QtCore.Qt.KeyboardModifier.KeypadModifier and k in KEYPAD:
        name = KEYPAD[k]  # the number pad's keys are its own: "num1", "numenter"
    elif k in NAMES:
        name = NAMES[k]
    elif K.Key_F1.value <= k.value <= K.Key_F35.value:
        name = f"f{k.value - K.Key_F1.value + 1}"
    elif K.Key_A.value <= k.value <= K.Key_Z.value or K.Key_0.value <= k.value <= K.Key_9.value:
        name = chr(k.value).lower()
    elif DIGIT_ROW.get(event.nativeScanCode()) and event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
        # With Shift, Qt names a digit by what the layout puts over it ("!" for 1):
        # the digit row is named by its digits, whatever the layout, so Shift+Ctrl+1 is
        # "ctrl+shift+1".
        name = DIGIT_ROW[event.nativeScanCode()]
    elif PUNCTUATION_ROW.get(event.nativeScanCode()) and event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
        name = PUNCTUATION_ROW[event.nativeScanCode()]
    elif 0x20 < k.value < 0x110000:  # punctuation: Qt's key is its character
        name = chr(k.value).lower()
    else:
        return None
    m = event.modifiers()
    M = QtCore.Qt.KeyboardModifier
    held = [n for n, f in zip(MODIFIERS, (M.ControlModifier, M.AltModifier, M.ShiftModifier, M.MetaModifier)) if m & f]
    return "+".join(held + [name])


def normal(key):
    """A key as written in a keymap, modifiers put in their order: "Shift+Ctrl+K" is
    "ctrl+shift+k"."""
    parts = key.lower().split("+")
    if key.endswith("++"):  # the plus key itself
        parts = parts[:-2] + ["+"]
    *mods, name = parts
    return "+".join([m for m in MODIFIERS if m in mods] + [name])


def shown(key):
    """A key as a menu or the palette shows it: "Ctrl+Shift+K", "Space", "→"; on macOS
    "⇧⌘K"."""
    *mods, name = normal(key).split("+") if key != "+" else ["+"]
    pretty = {"arrowleft": "←", "arrowright": "→", "arrowup": "↑", "arrowdown": "↓"}.get(name, name.capitalize() if len(name) > 1 else name.upper())
    if MAC:
        return "".join(sign for m, sign in MAC_SIGNS if m in mods) + (pretty or "+")  # ("ctrl++": the plus key)
    return "+".join([m.capitalize() for m in mods] + [pretty])


# Avid's keys. Transport keys are bare; modifiers are for everything else.
DEFAULT = {
    "anywhere": {
        "ctrl+shift+t": "bin.thumbnail_to_in",
        "alt+arrowright": "bin.next_take",
        "alt+arrowleft": "bin.previous_take",
        "alt+s": "bin.subclip",
        "shift+d": "timeline.off_on", "ctrl+shift+d": "timeline.only_this",
        "ctrl+tab": "shell.next_panel", "ctrl+shift+tab": "shell.previous_panel",
        "ctrl+alt+b": "shell.go_to_bin", "ctrl+alt+t": "shell.go_to_timeline",
        "ctrl+alt+s": "shell.go_to_source", "ctrl+alt+r": "shell.go_to_record",
        "ctrl+o": "project.window", "ctrl+n": "project.new", "ctrl+s": "project.save", "ctrl+shift+s": "project.save_as",
        "ctrl+m": "output.window", "ctrl+shift+m": "output.render_again", "ctrl+e": "frames.export_frame", "ctrl+shift+e": "frames.export_marked",
        "j": "editbrain.shuttle_back", "k": "editbrain.stop", "l": "editbrain.shuttle_forward",
        "space": "editbrain.play_stop", "arrowleft": "editbrain.step_back", "arrowright": "editbrain.step_forward",
        "home": "editbrain.go_to_start", "end": "editbrain.go_to_end",
        "i": "editbrain.mark_in", "e": "editbrain.mark_in", "o": "editbrain.mark_out", "r": "editbrain.mark_out",
        "d": "editbrain.clear_in", "f": "editbrain.clear_out", "g": "editbrain.clear_marks",
        "q": "editbrain.go_to_in", "w": "editbrain.go_to_out",
        "a": "editbrain.previous_edit", "s": "editbrain.next_edit",
        "3": "editbrain.step_back", "4": "editbrain.step_forward", "5": "editbrain.play_stop",
        "v": "editbrain.splice_in", "b": "editbrain.overwrite", "z": "editbrain.lift", "x": "editbrain.extract", "h": "editbrain.add_edit",
        "\\": "transition.quick", "shift+\\": "transition.box",
        "ctrl+t": "title.new", "ctrl+shift+g": "monitor.toggle_guides", "ctrl+shift+w": "monitor.toggle_waveform", "alt+]": "monitor.waveform_closer", "alt+[": "monitor.waveform_wider", "alt+=": "audio.wave_taller", "alt+-": "audio.wave_shorter", "alt+0": "audio.wave_actual", "ctrl+shift+c": "colour.layout", "ctrl+shift+l": "colour.viewing_lut", "ctrl+shift+i": "inspector.window", "ctrl+alt+c": "inspector.copy_settings", "ctrl+alt+v": "inspector.paste_settings", "ctrl+shift+a": "audio.mixer", "ctrl+alt+a": "window.assistant", "ctrl+alt+m": "bin.project_media", "ctrl+alt+g": "gen.shot",
        "ctrl+z": "editbrain.undo", "ctrl+r": "editbrain.redo", "ctrl+shift+z": "editbrain.redo",
        "ctrl+q": "shell.quit", "ctrl+k": "shell.palette", "ctrl+shift+f": "shell.full_screen", "ctrl+`": "shell.screening", "`": "shell.expand_panel", "ctrl+g": "editbrain.gang", "ctrl+,": "shell.settings",
        "f1": "help.context", "shift+f1": "help.contents", "f12": "help.note_bug",
        "u": "trim.mode", "shift+u": "trim.shows_next",
        "shift+f": "editbrain.match_frame", "alt+shift+f": "editbrain.reverse_match_frame", "ctrl+alt+f": "editbrain.find_bin",
        **{f"num{i}": {"action": "editbrain.type_timecode", "args": {"text": str(i)}} for i in range(10)},
        "numplus": {"action": "editbrain.type_timecode", "args": {"text": "+"}},
        "numminus": {"action": "editbrain.type_timecode", "args": {"text": "-"}},
        "numenter": "trim.enter",
        "f5": "marker.add", "shift+f5": "marker.add_sequence", "ctrl+f5": "marker.add_note", "f6": "marker.next", "shift+f6": "marker.previous",
    },
    "timeline": {}, "monitor": {}, "bin": {},
}
# macOS: three defaults differ, where the Mac keeps the key for itself under Qt's swap of
# Ctrl and Command (a keymap's "ctrl" is ⌘ there, its "meta" ⌃). ⌘Tab is the system's app
# switcher and never reaches an app; ⌘` is its next-window key; ⌘F5 is VoiceOver's.
# None means the shared default is taken off; the rest of the map is the same everywhere.
MAC_DEFAULT = {
    "anywhere": {
        "ctrl+tab": None, "ctrl+shift+tab": None, "meta+tab": "shell.next_panel", "shift+meta+tab": "shell.previous_panel",
        "ctrl+`": None, "ctrl+meta+f": "shell.screening",
        "ctrl+f5": None, "alt+f5": "marker.add_note",
    },
}
from . import key_presets as _presets  # noqa: E402

# The starting keys there are to choose from, by name: Avid's (above, the one in use
# unless another is chosen), and Premiere's and Resolve's as near as the commands here
# allow (key_presets.py). A preset's None takes a panel's own key off.
PRESETS = {"avid": DEFAULT, "premiere": _presets.premiere(DEFAULT), "resolve": _presets.resolve(DEFAULT)}
PRESET_TITLES = {"avid": TX.tr_later("Avid-style keys"), "premiere": TX.tr_later("Premiere-style keys"), "resolve": TX.tr_later("Resolve-style keys")}
BASE = "avid"  # the preset the keys in use start from (the shell sets it as it takes a keymap)
if MAC:
    for _preset in PRESETS.values():
        for _section, _keys in MAC_DEFAULT.items():
            for _key, _name in _keys.items():
                if _name is None:  # the Mac keeps the key for itself, whatever a preset has on it
                    _preset[_section].pop(_key, None)
                else:
                    _preset[_section].setdefault(_key, _name)


# A keymap as kept: only the changes over the default keys, so keys added to the
# default later reach everyone who has not changed that key.
#
#     {"changes": {section: {key: binding, or None to unbind it}}}
#
# with "base", the preset the changes are over, when it is not Avid's
# ({"base": "premiere", "changes": {...}}).
#
# A whole keymap (sections of keys, as kept before) is still taken: what differs from
# the default is its changes; a default key it lacks is not taken away.

def base_of(keymap):
    """The preset a kept keymap starts from: Avid's unless it names another."""
    base = keymap.get("base") if isinstance(keymap, dict) and "changes" in keymap else None
    return base if base in PRESETS else "avid"


def kept(changes, base=None):
    """A keymap as kept: its changes, and the preset they are over when not Avid's."""
    base = BASE if base is None else base
    return {"changes": changes} if base == "avid" else {"base": base, "changes": changes}


def use_base(base):
    """The preset `defaults` gives from now on."""
    global BASE
    BASE = base if base in PRESETS else "avid"


def defaults(base=None):
    """Every default key: the preset's (the one in use, Avid's unless another is
    chosen), and the keys each kind of panel binds itself (its own section) where the
    preset has not put that key to another use or taken it off."""
    from editbrain import registry

    out = {s: dict(keys) for s, keys in PRESETS[base or BASE].items()}
    for kind, k in registry.panels.items():
        for key, b in (getattr(k.cls, "keys", None) or {}).items():
            out.setdefault(kind, {}).setdefault(key, b)
    for keys in out.values():
        for key in [key for key, b in keys.items() if b is None]:
            del keys[key]
    return out


def changes_of(keymap, base=None):
    """A kept keymap's changes: its own, or a whole keymap's differences from `base`."""
    if isinstance(keymap, dict) and "changes" in keymap:
        return {s: dict(keys) for s, keys in (keymap["changes"] or {}).items()}
    base = defaults() if base is None else base
    out = {}
    for section, keys in (keymap or {}).items():
        for k, b in keys.items():
            if (base.get(section) or {}).get(k) != b:
                out.setdefault(section, {})[k] = b
    return out


def applied(changes, base=None):
    """The keys in use: `base` (the defaults) with `changes` made. A key the person has
    put Anywhere is that everywhere: a panel's default for the same key gives way to it
    (a panel tries its own keys first, so the default would otherwise still run there),
    unless the person has set that key for the panel too."""
    out = {s: dict(keys) for s, keys in (defaults() if base is None else base).items()}
    for section, keys in changes.items():
        for k, b in keys.items():
            if b is None:
                out.get(section, {}).pop(k, None)
            else:
                out.setdefault(section, {})[k] = b
    for k, _ in given_way(changes, base):
        for section, keys in out.items():
            if section != "anywhere" and k not in (changes.get(section) or {}):
                keys.pop(k, None)
    return out


def given_way(changes, base=None):
    """[(key, [(section, its default action)])]: each key `changes` puts Anywhere that a
    panel's default map has too, with the panels' defaults that give way to it."""
    base = defaults() if base is None else base
    out = []
    for k, b in (changes.get("anywhere") or {}).items():
        if b is None:
            continue
        lost = [(s, keys[k]) for s, keys in base.items() if s != "anywhere" and k in keys and k not in (changes.get(s) or {})]
        if lost:
            out.append((k, lost))
    return out


def binding(keymap, kind, key):
    """What `key` runs with a `kind` panel focused: its own section first, then anywhere."""
    for section in (kind, "anywhere"):
        b = (keymap.get(section) or {}).get(key) if section else None
        if b:
            return b
    return None


_KEYS_OF = (None, {})  # the keymap last asked about, and its keys by action


def keys_for(keymap, name):
    """Every key bound to action `name`, anywhere first. A keymap's keys are gone through
    once and kept by action while that keymap is the one asked about (a keymap is made
    anew when it changes, never altered): a menu of a panel's every command asks for each
    one's key, and going through every binding for each took the timeline's 57 ms."""
    global _KEYS_OF
    if _KEYS_OF[0] is not keymap:
        by = {}
        for section, keys in keymap.items():
            for k, b in keys.items():
                by.setdefault(b if isinstance(b, str) else b.get("action"), []).append((section, k))
        for found in by.values():
            found.sort(key=lambda sk: (sk[0] != "anywhere", len(sk[1]), sk[1]))
        _KEYS_OF = (keymap, by)
    return list(_KEYS_OF[1].get(name, ()))


def check(keymap):
    """What is wrong with a keymap (its changes, or a whole one), or None."""
    if not isinstance(keymap, dict):
        return TX.tr("a keymap is an object of sections, or {form}", form='{"changes": sections}')
    changes = "changes" in keymap
    if changes and keymap.get("base") not in (None, *PRESETS):
        return TX.tr("base {name} is not one of {names}", name=repr(keymap.get("base")), names=", ".join(PRESETS))
    sections = keymap["changes"] if changes else keymap
    if not isinstance(sections, dict):
        return TX.tr("changes is an object of sections")
    for section, keys in sections.items():
        if not isinstance(keys, dict):
            return TX.tr("section {section} is not an object of keys", section=repr(section))
        for k, b in keys.items():
            if b is None and changes:
                continue  # unbound
            name = b if isinstance(b, str) else (b.get("action") if isinstance(b, dict) else None)
            if not isinstance(name, str):
                return TX.tr("{section} {key}: a binding is an action's name or {form}", section=section, key=k, form='{"action", "args"}')
    return None


# Built-in actions: the engine's commands, on the active monitor.

def _frame_flicks(m):
    return FLICKS * m.rate_den // m.rate_num


TRACKS_OFF = "timeline.tracks_off"  # the sequence's tracks whose selectors are off (a view value)
PATCH = "timeline.patch"  # view value on the sequence: {source track: record track id, 0 for none}
SOURCE_OFF = "timeline.source_off"  # view value on the sequence: the source tracks turned off
UNPATCHED = "shell.unpatched"  # preference: a source track with nowhere to go: "leave_out", "add" or "ask"
UNPATCHED_CHOICES = {"leave_out": TX.tr_later("Leave them out"), "add": TX.tr_later("Add tracks for them"), "ask": TX.tr_later("Ask each time")}


TRACK_NUMBERS = "timeline.track_numbers"  # preference: a track deleted leaves the others' numbers ("keep") or closes the gap ("close")
TIMELINE_COLUMNS = "timeline.columns"  # preference: {"source": px, "record": px}, the timeline's track columns at 100% text
USUAL_COLUMNS = {"source": 26, "record": 130}
RULER_HEIGHT = "timeline.ruler_height"  # preference: the timeline's time bar (the ruler's timecode band) in px at 100% text
USUAL_RULER, RULER_LEAST, RULER_MOST = 24, 14, 120
RULER_LOCKED = "timeline.ruler_locked"  # preference: the time bar's height locked against dragging
TRACK_NUMBER_CHOICES = {"keep": TX.tr_later("Keep their numbers (V1, V3)"), "close": TX.tr_later("Close the gap (V3 becomes V2)")}


def close_gaps(e):
    """Whether track numbers close up when one is deleted (the Track numbers setting)."""
    try:
        return e.preferences(TRACK_NUMBERS).get(TRACK_NUMBERS) == "close"
    except Exception:  # noqa: BLE001
        return False


def _selected_tracks(e, sequence):
    """A sequence's tracks whose selectors are on: those an edit works on."""
    off = set(e.view(sequence).get(sequence, {}).get(TRACKS_OFF) or [])
    return [t for t in e.timeline(sequence, end=-1)["tracks"] if t["id"] not in off]


def _target(m):
    """What a monitor's marks are kept on: its clip or its sequence."""
    t = m.clip or m.sequence
    if not t:
        raise RuntimeError(TX.tr("nothing is loaded in the monitor"))
    return t


@action("bin.thumbnails_to_middle", "Set clips' bin frames to their middle")
def thumbnails_to_middle(ctx, bin=0, clips=None):
    """Each clip's bin frame (its thumbnail) becomes the frame in its middle: the clips
    `clips` (ids), else every clip in bin `bin` (an id), else the clips chosen in the bin
    used last. Kept in the project; a view value, never an undo step. Gives {"set": how
    many, "clips": their ids}."""
    e = ctx.engine
    if clips:
        ids = [int(c) for c in clips]
    elif bin:
        contents = e.object(int(bin))["props"].get("editbrain.contents") or []
        ids = [int(c) for c in contents]
    else:
        sh = ctx.shell
        host = sh.widgets.get(ctx.panel["id"]) if ctx.panel and ctx.panel.get("kind") == "bin" else None
        host = host or sh.widgets.get(sh.last_focused.get("bin"))
        inst = getattr(host, "instance", None)
        ids = [int(c) for c in inst.chosen()] if inst is not None and hasattr(inst, "chosen") else []
        if not ids:
            raise RuntimeError(TX.tr("choose clips in a bin first"))
    kinds = {o["id"]: o["kind"] for o in e.objects(ids=ids)} if ids else {}
    ids = [i for i in ids if kinds.get(i) == "editbrain.clip"]  # sequences and sub-bins keep theirs
    done = []
    for c in e.clips(ids) if ids else []:
        length, rate = c.get("length"), c.get("rate") or [0, 1]
        if not length or "error" in c:
            continue
        frame = 705_600_000 * rate[1] // rate[0] if rate[0] else 1
        middle = (length // 2) // frame * frame  # a whole frame
        e.set_thumbnail(c["id"], middle)
        done.append(c["id"])
    ctx.shell.say(TX.trn("Bin frame set to the middle for {n} clip", "Bin frame set to the middle for {n} clips", len(done)))
    return {"set": len(done), "clips": done}


@action("editbrain.play_stop", "Play / stop")
def play_stop(ctx):
    """Play forward, or stop if playing. With edit points chosen in the timeline, the loop
    round the watched point, or stopped (Avid's play in trim)."""
    tl = _trim_held(ctx)
    if tl is not None and tl.space_in_trim():
        return
    ctx.engine.pause() if ctx.monitor().playing else ctx.engine.play()


@action("editbrain.shuttle_forward", "Shuttle forward", engine_key="SHUTTLE_FORWARD")
def shuttle_forward(ctx):
    """Play forward, or faster if already playing forward. With edit points chosen in the
    timeline, trim by playing: the followed side plays on, K keeps the trim."""
    tl = _trim_held(ctx)
    if tl is not None and tl.play_trim(1):
        return
    ctx.engine.shuttle(1)


@action("editbrain.shuttle_back", "Shuttle back", engine_key="SHUTTLE_BACK")
def shuttle_back(ctx):
    """Play backward, or faster if already playing backward. With edit points chosen in the
    timeline, trim by playing (back), K keeps the trim."""
    tl = _trim_held(ctx)
    if tl is not None and tl.play_trim(-1):
        return
    ctx.engine.shuttle(-1)


@action("editbrain.stop", "Stop", engine_key="STOP")
def stop(ctx):
    """Stop playing. Hold K and tap J or L to step a frame back or forward; hold K with J or
    L down to play slowly. Trimming by playing, it stops and trims by how far it went."""
    tl = _trim_held(ctx)
    if tl is not None and tl.stop_play_trim():
        return
    ctx.engine.shuttle(0)


@action("editbrain.step_forward", "Step forward a frame", repeat=True, engine_key="STEP_FORWARD")
def step_forward(ctx, frames=1):
    """Show the next frame on the active monitor. Held down, it keeps stepping."""
    ctx.engine.step(frames)


@action("editbrain.step_back", "Step back a frame", repeat=True, engine_key="STEP_BACK")
def step_back(ctx, frames=1):
    """Show the frame before on the active monitor. Held down, it keeps stepping."""
    ctx.engine.step(-frames)


@action("editbrain.go_to_start", "Go to start")
def go_to_start(ctx):
    """Go to the first frame of the active monitor's clip or sequence."""
    ctx.engine.seek_frame(0)


@action("editbrain.go_to_end", "Go to end")
def go_to_end(ctx):
    """The end, one past the last frame (black): an edit there goes after everything."""
    ctx.engine.seek_frame(ctx.status().end_frame)


@action("editbrain.mark_in", "Mark in")
def mark_in(ctx):
    """At the frame on the active monitor."""
    m = ctx.monitor()
    ctx.engine.set_marks(_target(m), mark_in=m.frame * _frame_flicks(m))


@action("editbrain.mark_out", "Mark out")
def mark_out(ctx):
    """After the frame on the active monitor, so the frame is in; at the end, past the
    last frame, the end itself."""
    m = ctx.monitor()
    end = ctx.status().end_frame if m.active else None
    f = m.frame if end is None or m.frame < end else end - 1
    ctx.engine.set_marks(_target(m), mark_out=(f + 1) * _frame_flicks(m))


@action("editbrain.clear_in", "Clear in")
def clear_in(ctx):
    """Clear the active monitor's mark in."""
    ctx.engine.set_marks(_target(ctx.monitor()), clear_in=True)


@action("editbrain.clear_out", "Clear out")
def clear_out(ctx):
    """Clear the active monitor's mark out."""
    ctx.engine.set_marks(_target(ctx.monitor()), clear_out=True)


@action("editbrain.clear_marks", "Clear in and out")
def clear_marks(ctx):
    """Clear the active monitor's mark in and mark out."""
    ctx.engine.set_marks(_target(ctx.monitor()), clear_in=True, clear_out=True)


@action("editbrain.gang", "Gang the monitors")
def gang(ctx, on=None):
    """Gang the source and record monitors, or let them go: moving either playhead
    (playing, J K L, stepping, its bar, going to a mark or an edit) moves the other by the
    same amount from where each was, playing in step, the active one heard. Let go by
    itself when either monitor loads something else."""
    from . import buttons as B
    ctx.engine.set_gang(not B.STATES.ganged if on is None else bool(on))


@action("editbrain.go_to_in", "Go to in")
def go_to_in(ctx):
    """Go to the active monitor's mark in."""
    m = ctx.monitor()
    i, _ = ctx.engine.marks(_target(m))
    if i is None:
        raise RuntimeError(TX.tr("no in mark"))
    ctx.engine.seek_frame(i // _frame_flicks(m))


@action("editbrain.go_to_out", "Go to out")
def go_to_out(ctx):
    """The last frame in: the out mark is after it."""
    m = ctx.monitor()
    _, o = ctx.engine.marks(_target(m))
    if o is None:
        raise RuntimeError(TX.tr("no out mark"))
    ctx.engine.seek_frame(max(-(-o // _frame_flicks(m)) - 1, 0))


@action("editbrain.go_to_timecode", "Go to a timecode")
def go_to_timecode(ctx, to, monitor=None):
    """Move a monitor's playhead (the active one if not given) to a timecode as typed:
    "01:00:10:00" or "1001000"; fewer digits keep the higher ones of where it is ("1000"
    is ten seconds into this minute); "+1:00" or "-12" go that far from here; "+48f" or
    "1200f" count frames. Returns the frame it went to."""
    role = monitor or ("source" if ctx.monitor().monitor == 2 else "record")
    st = ctx.shell.monitor_states[role]
    if not st.end:
        raise RuntimeError(TX.tr("nothing in the source monitor") if role == "source" else TX.tr("nothing in the record monitor"))
    frame = st.frame_of(to)
    if monitor and ctx.monitor().monitor != {"record": 1, "source": 2}[role]:
        ctx.engine.set_monitor(role)
    ctx.engine.seek_frame(frame)
    return frame


@action("editbrain.type_timecode", "Type a timecode…")
def type_timecode(ctx, text="", monitor=None):
    """Open the active monitor's timecode (under its picture) as a field to type in, with
    `text` typed (the number pad's digits, + and - open it so): Enter goes there, as Go to
    a timecode reads it; Esc or clicking away leaves it. With edit points chosen in the
    timeline, + or - and a number is a trim by that many frames instead (Enter trims)."""
    tl = _trim_held(ctx)
    if tl is not None and monitor is None:
        tl.type_trim(text)
        return
    role = monitor or ("source" if ctx.monitor().monitor == 2 else "record")
    host = next((h for h in ctx.shell.widgets.values() if h.panel["kind"] == "monitor" and h.panel.get("args", {}).get("monitor", "record") == role
                 and h.instance is not None and h.instance.readout.isVisible()), None)
    if host is None:
        raise RuntimeError(TX.tr("the source monitor is not shown") if role == "source" else TX.tr("the record monitor is not shown"))
    host.instance.type_timecode(text)


EDITS_EVERY_TRACK = "timeline.edits_every_track"  # preference: Go to previous/next edit stops at every track's edits, whatever the selectors say


@action("editbrain.edits_every_track", "Go to edit stops on every track")
def edits_every_track(ctx, on=None):
    """Go to previous edit and Go to next edit stop at the edits of every track, whatever
    the track selectors say; off, at those of the tracks whose selectors are on. `on`
    sets it; without it, it turns the other way."""
    now = ctx.engine.preferences(EDITS_EVERY_TRACK).get(EDITS_EVERY_TRACK) is True
    on = (not now) if on is None else bool(on)
    ctx.engine.set_preference(EDITS_EVERY_TRACK, on)
    ctx.shell.say(TX.tr("Go to edit stops on every track") if on else TX.tr("Go to edit stops on the tracks whose selectors are on"))


def _edits(ctx, m):
    """Every frame where an item starts or ends in the record monitor's sequence, on the
    tracks whose selectors are on (every track, with none on, or with Go to edit set to
    stop on every track)."""
    if not m.sequence:
        raise RuntimeError(TX.tr("edits are in a sequence: the record monitor has none"))
    f = _frame_flicks(m)
    points = set()
    # On the tracks whose selectors are on; with none on, on every track (Go to
    # next edit honors the track selectors, as Avid's does).
    every = ctx.engine.preferences(EDITS_EVERY_TRACK).get(EDITS_EVERY_TRACK) is True
    off = set() if every else set(ctx.engine.view(m.sequence).get(m.sequence, {}).get(TRACKS_OFF) or [])
    tracks = ctx.engine.timeline(m.sequence)["tracks"]
    for t in [t for t in tracks if t["id"] not in off] or tracks:
        for i in t["items"]:
            points.update((i["start"] // f, (i["start"] + i["dur"]) // f))
    return sorted(points)


def _trim_held(ctx):
    """The timeline holding a trim selection (chosen edit points), else None."""
    return next((h.instance for h in ctx.shell.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None
                 and getattr(h.instance, "points", None)), None)


@action("editbrain.previous_edit", "Go to previous edit")
def previous_edit(ctx):
    """Go to the edit before the playhead: the nearest frame where something starts or ends
    in the record monitor's sequence, on the tracks whose selectors are on (on any track,
    with none on, or with Go to edit set to stop on every track; else the start). With edit points
    chosen in the timeline, they go to the previous cut on their tracks, on their sides."""
    tl = _trim_held(ctx)
    if tl is not None and tl.step_cut(-1):
        return
    m = ctx.monitor()
    before = [p for p in _edits(ctx, m) if p < m.frame]
    ctx.engine.seek_frame(before[-1] if before else 0)


@action("editbrain.next_edit", "Go to next edit")
def next_edit(ctx):
    """Go to the next edit after the playhead: the nearest frame where something starts or
    ends in the record monitor's sequence, on the tracks whose selectors are on (on any
    track, with none on, or with Go to edit set to stop on every track). With edit points chosen in the
    timeline, they go to the next cut on their tracks, on their sides."""
    tl = _trim_held(ctx)
    if tl is not None and tl.step_cut(1):
        return
    m = ctx.monitor()
    after = [p for p in _edits(ctx, m) if p > m.frame]
    if after:
        ctx.engine.seek_frame(after[0])


def asked(ctx, send):
    """An engine command that may answer with a question (its "ask"), sent by
    `send(**choices)`: the person is asked and it is sent again with the choice, until it
    is done. Its answer, or None if a question was put away (nothing changed)."""
    choices = {}
    while True:
        r = send(**choices)
        what = r.get("ask")
        if what == "unpatched":
            how = ctx.shell.ask(r["text"], r["choices"])
        elif what == "match_first":
            how = ctx.shell.ask(r["text"], {**r["choices"], "always_match": TX.tr("Always match"), "always_keep": TX.tr("Always keep")})
            if how and how.startswith("always_"):
                how = how[len("always_"):]
                ctx.engine.set_preference(MATCH_FIRST, how)
        elif what == "match_rate":
            # A source sequence of another frame rate, the record sequence empty: one
            # button makes it that rate and cuts (the answer goes back as match_first).
            how = ctx.shell.ask(r["text"], r["choices"], default="match")
            what = "match_first"
        else:
            if r.get("matched"):
                ctx.shell.say(TX.tr("the sequence is now {format}", format=r["matched"]))
            return r
        if how is None:
            return None
        choices[what] = how


def _three_point(ctx, kind, at=None, track=0, dropped=False):
    """Splice or overwrite the source monitor's clip into the record monitor's sequence
    by their marks (the engine's EditByMarks: any three marks, the tracks through the
    patch, the selectors and the locks). Dropped from the source monitor: at `at`, onto
    record track `track`. Its answer, or None if a question was put away."""
    return asked(ctx, lambda **choices: ctx.engine.edit_by_marks(kind, at=at, track=track, dropped=dropped, **choices))


def sequence_tracks(e, sequence):
    """A sequence's tracks as a source edit names them: "V1", "V2", "A1" ... by number."""
    return [t["label"] for t in e.timeline(sequence, end=-1)["tracks"] if t["kind"] != "Caption"]


# Sequence formats.

WARN_SCALED = "shell.warn_desktop_scaled"  # preference: warn at start when the desktop is scaled to a fractional size
MATCH_FIRST = "shell.match_first_clip"  # preference: the first clip into an empty sequence of another format
MATCH_CHOICES = {"ask": TX.tr_later("Ask"), "match": TX.tr_later("Always match the sequence"), "keep": TX.tr_later("Always keep the sequence's format")}
# Preference: a Splice-in or Overwrite with no out marked (on the source, or the record
# with an in): refused, or the source from its in (else its playhead) to its end (a setting,
# either).
UNMARKED = "shell.unmarked_edit"
UNMARKED_CHOICES = {"refuse": TX.tr_later("Refuse: mark an out first"), "playhead": TX.tr_later("From the source's in or playhead to its end")}
NEW_SEQUENCE = "shell.new_sequence"  # preference: the format a new sequence was last made in


def fps(rate):
    """23.976, 25, 29.97..."""
    return f"{rate[0] / rate[1]:.3f}".rstrip("0").rstrip(".")


def sequence_frame(e, sequence):
    num, den = e.sequence_format(sequence)["rate"]
    return FLICKS * den // num


def is_empty(e, sequence):
    return all(not t["items"] for t in e.timeline(sequence)["tracks"])


def match_first(ctx, sequence, clip):
    """Before the first clip goes into an empty sequence of another format: the sequence
    matched to it, kept, or asked about, as the engine's MatchSequence rules. False if
    the question was put away (nothing is to be cut)."""
    return asked(ctx, lambda **choices: ctx.engine.match_sequence(clip, sequence, first=True, choice=choices.get("match_first", ""))) is not None


def _chosen_clip(ctx):
    """The source monitor's clip, else the first clip chosen in the bin used last."""
    src = ctx.monitor("source")
    if src.clip:
        return src.clip
    sh = ctx.shell
    host = sh.widgets.get(sh.last_focused.get("bin"))
    ids = host.instance.storyboard_order() if host is not None and host.instance is not None else []
    if not ids:
        raise RuntimeError(TX.tr("load a clip in the source monitor, or choose one in a bin"))
    return ids[0]


@action("editbrain.match_sequence_to_clip", "Match sequence to clip")
def match_sequence_to_clip(ctx, clip=0):
    """The record monitor's sequence takes the size and rate of `clip` (else the source
    monitor's clip, else the one chosen in the bin used last); the rate only while
    the sequence is empty."""
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    ctx.shell.say(TX.tr("the sequence is {format}", format=ctx.engine.match_sequence(int(clip) or _chosen_clip(ctx), rec.sequence)["matched"]))


@action("editbrain.new_sequence", "New sequence…")
def new_sequence(ctx, name=None, size=None, rate=None, fit=None, tracks=("V1", "A1", "A2"), color=None):
    """A sequence in the bin used last, with tracks V1, A1 and A2, loaded into the
    record monitor: one undo step. Without a size and rate the dialog asks, starting at
    the engine's format for a new sequence (that of the sequence in the record monitor,
    else the source's, else the one used last); given them (a script, a check) it does not."""
    e = ctx.engine
    sh = ctx.shell
    host = sh.widgets.get(sh.last_focused.get("bin")) or next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)
    if host is None or host.instance is None:
        raise RuntimeError(TX.tr("open a bin to make the sequence in"))
    if size is None or rate is None:
        from .sequence_format import FormatDialog
        last = e.new_sequence_format()
        d = FormatDialog(e, TX.tr("New sequence"), name or e.new_sequence_name(), last.get("size"), last.get("rate"), last.get("fit", "fit"), color=last.get("color", "rec709"))
        if not d.exec():
            return None
        name, size, rate, fit = d.values()
        color = d.chosen_color()
        e.set_preference(NEW_SEQUENCE, {"size": list(size), "rate": list(rate), "fit": fit, "color": color})
    made = e.new_sequence(name or "", rate=tuple(rate), size=tuple(size), fit=fit, color=color, tracks=list(tracks), bin=host.instance.bin)
    seq = made["sequence"]
    e.set_monitor("record")
    e.play_sequence(seq)
    sh.say(f"{made['name']}: {made['format']}, in {host.panel['title']}")
    return seq


@action("editbrain.sequence_settings", "Sequence settings…")
def sequence_settings(ctx, name=None, size=None, rate=None, fit=None, color=None):
    """The record monitor's sequence: its name and format, as one undo step. Its rate
    only while it is empty. `color` is "rec709", "rec2100-pq" or "rec2100-hlg". Given
    nothing, the dialog asks."""
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    e, seq = ctx.engine, rec.sequence
    f = e.sequence_format(seq)
    s = e.sequence(seq)
    was = s["props"].get("editbrain.name") or s["name"]
    if name is None and size is None and rate is None and fit is None and color is None:
        from .sequence_format import FormatDialog
        d = FormatDialog(e, TX.tr("Sequence settings"), was, f["size"], f["rate"], f["fit"], rate_fixed=not is_empty(e, seq), color=f["color"])
        if not d.exec():
            return
        name, size, rate, fit = d.values()
        color = d.chosen_color()
    rate = tuple(rate) if rate and Fraction(*rate) != Fraction(*f["rate"]) else None
    size = tuple(size) if size and tuple(size) != f["size"] else None
    fit = fit if fit and fit != f["fit"] else None
    name = name if name and name != was else None
    color = color if color and color != f["color"] else None
    if not (name or size or rate or fit or color):
        return
    e.set_sequence_format(seq, size=size, rate=rate, fit=fit, color=color, name=name or "")


def storyboard(ctx, clips, kind, at=None, dropped=False):
    """Clips into the record monitor's sequence one after another, in the order given
    (the engine's Storyboard). Where the last ends, or None if a question was put away."""
    if not ctx.monitor("record").sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    if not clips:
        raise RuntimeError(TX.tr("choose clips in a bin"))
    r = asked(ctx, lambda **choices: ctx.engine.storyboard(clips, kind=kind, at=at, dropped=dropped, **choices))
    return r and r["end"]


@action("editbrain.source_drop", "Cut in from the source, dropped")
def source_drop(ctx, at=0, kind="overwrite", track=0):
    """What dragging the source monitor's picture onto the timeline does, as a script
    does it: the engine's drag (BeginDrag, UpdateDrag, CommitDrag) with the pointer at
    `at` flicks over record track `track`. The source's clip, its own marks (none: all of
    it), its first track of that track's kind onto it and the rest as many tracks on;
    kind "overwrite" (the default) or "insert". The patch and the record marks never
    enter; one undo step; refused (raised, saying why) where a drop would be."""
    src, rec = ctx.monitor("source"), ctx.monitor("record")
    got = src.clip or src.sequence
    if not got:
        raise RuntimeError(TX.tr("load a clip or a sequence in the source monitor"))
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    if got == rec.sequence:
        raise RuntimeError(TX.tr("the source monitor has the record monitor's own sequence: load another"))
    e = ctx.engine
    if src.clip and not match_first(ctx, rec.sequence, src.clip):
        return None
    d = e.begin_drag(rec.sequence, clips=[{"clip": got, "marks": True}])
    p = e.update_drag(d["drag"], at, track=track, mode=kind)
    # A sequence of another frame rate into an empty one is asked about, as Overwrite asks.
    r = asked(ctx, lambda **choices: e.commit_drag(d["drag"], match_first=choices.get("match_first", "")))
    if r is None:
        e.cancel_drag()
        return None
    if not r.get("committed"):
        raise RuntimeError(r.get("reason") or TX.tr("it can't go there"))
    e.set_monitor("record")
    e.seek_frame((p["at"] + p["dur"]) // sequence_frame(e, rec.sequence))
    return p


@action("editbrain.storyboard", "Storyboard: clips into the sequence one after another")
def storyboard_action(ctx, clips=(), kind="insert", at=None, dropped=False):
    """args: clips (ids, in order), kind ("insert" or "overwrite"), at (flicks; else the
    record in, else the playhead), dropped (dragged onto the timeline: lands on the
    tracks that are on, whatever the patch says)."""
    storyboard(ctx, [int(c) for c in clips], kind, at, dropped=bool(dropped))


@action("editbrain.splice_in", "Splice-in (insert)")
def splice_in(ctx):
    """Splice the source monitor's clip into the record monitor's sequence by the marks,
    moving what follows later: from the source in to its out, at the record in. With no
    source out, as long as the record in to out; with only a record out, it ends there. A
    missing in is the playhead. Each source track that is on goes to the record track it
    is patched to, if that track's selector is on."""
    _three_point(ctx, "insert")


@action("editbrain.overwrite", "Overwrite")
def overwrite(ctx):
    """Overwrite the source monitor's clip into the record monitor's sequence by the marks,
    replacing what was there: the same marks and tracks as splicing in, nothing moving."""
    _three_point(ctx, "overwrite")


@action("editbrain.sync_point_overwrite", "Sync point overwrite")
def sync_point_overwrite(ctx):
    """Overwrite the source monitor's clip into the record monitor's sequence with the two
    playheads lined up: the source playhead's frame lands on the record playhead's. Each
    end of what is replaced is the record mark there, else the source mark there, else
    the edit on that side of the record playhead on the tracks whose selectors are on.
    The same tracks as Overwrite; one undo step."""
    got = asked(ctx, lambda **choices: ctx.engine.edit_by_marks("sync", **choices))
    if got and got.get("short"):
        ctx.shell.say(TX.tr("Sync point overwrite: the source ran out before the whole of it was filled"))
    return got


def _remove(ctx, close, chosen=None):
    """The record marks' range out of the sequence's selected tracks: a hole (lift) or
    closed up (extract), by the engine's RemoveByMarks."""
    sh = ctx.shell
    h = sh.widgets.get(sh.focused) if sh.focused else None
    inst = getattr(h, "instance", None)
    if h is not None and h.panel["kind"] == "timeline" and inst is not None and inst.selected and chosen is not False:
        # Clips chosen in the timeline, as Avid does with segments: when asked (a clip's
        # right-click), or with no range marked, so marking and Z never change.
        i, o = ctx.engine.marks(inst.sequence) if inst.sequence else (None, None)
        if chosen or i is None or o is None:
            inst.remove_chosen(close)
            return
    ctx.engine.remove_by_marks(close=close)


@action("editbrain.lift", "Lift")
def lift(ctx, chosen=None):
    """Lift the record monitor's marked range out of the selected tracks, leaving a gap
    (filler) where it was. With no range marked and clips chosen in the focused timeline
    (or chosen=True), those clips."""
    _remove(ctx, close=False, chosen=chosen)


@action("editbrain.extract", "Extract")
def extract(ctx, chosen=None):
    """Extract the record monitor's marked range out of the selected tracks and close the
    gap, what follows moving earlier. The other tracks with sync locks keep in step, or
    the extract is refused. With no range marked and clips chosen in the focused
    timeline (or chosen=True), those clips."""
    _remove(ctx, close=True, chosen=chosen)


@action("editbrain.add_edit", "Add edit")
def add_edit(ctx):
    """Split what plays at the record monitor's playhead on the selected tracks into two
    items, one undo step. Both halves play on as before; the cut is
    drawn dotted (a through edit) until either half changes, and choosing it and pressing
    Delete in the timeline joins it back. Ctrl+click an item in the timeline splits it
    where you click."""
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    e = ctx.engine
    tracks = [t["id"] for t in _selected_tracks(e, rec.sequence)]
    if not tracks:
        raise RuntimeError(TX.tr("select the tracks to add an edit to"))
    e.add_edit(tracks, rec.frame * _frame_flicks(rec), label=TX.tr("Add edit"))


@action("editbrain.join_edit", "Join the through edit at the playhead")
def join_edit(ctx):
    """Join the through edits (dotted: what Add Edit left, both halves unchanged) at the
    record monitor's playhead on the selected tracks back into one item each."""
    rec = ctx.monitor("record")
    if not rec.sequence:
        raise RuntimeError(TX.tr("load a sequence in the record monitor"))
    e = ctx.engine
    tracks = [t["id"] for t in _selected_tracks(e, rec.sequence)]
    e.join_edit(tracks, rec.frame * _frame_flicks(rec), label=TX.tr("Join edit"))


class TidySteps:
    """A bin's tidies (Arrange, Sort, Sort and tidy, Straighten) as undo steps. The frames'
    places are the bin's view, kept in the project but never in its history, so the shell
    keeps these steps itself, each with the project's history step (head) when it was made:
    Undo takes back the latest tidy while the project stands where it stood then, else the
    project's own last step; Redo the same way round. So tidies and edits undo in the order
    they were made. One set for the shell, across its bins."""

    def __init__(self):
        self.undo, self.redo = [], []

    @staticmethod
    def of(shell):
        if getattr(shell, "tidy_steps", None) is None:
            shell.tidy_steps = TidySteps()
        return shell.tidy_steps

    @staticmethod
    def head(engine):
        try:
            p = engine.project(header=True)
            return (p.get("path"), p.get("head"))
        except Exception:  # noqa: BLE001  (no project open)
            return None

    def made(self, engine, bin_id, key, before, after, what):
        """A tidy of bin `bin_id` made: its view value `key` was `before` and is `after`."""
        self.undo.append({"bin": bin_id, "key": key, "before": before, "after": after, "what": what, "head": self.head(engine)})
        del self.undo[:-100]
        self.redo.clear()

    def take_back(self, step, engine):
        """`step` undone (by Undo or Put back as they were): Redo makes it again."""
        self.undo.remove(step)
        step["head"] = self.head(engine)
        self.redo.append(step)

    def step(self, ctx, back):
        """Undo (`back`) or redo the latest tidy if it is the step to take now; whether it was."""
        mine, other = (self.undo, self.redo) if back else (self.redo, self.undo)
        if not mine or mine[-1]["head"] != self.head(ctx.engine):
            return False
        s = mine.pop()
        other.append(s)
        places = s["before"] if back else s["after"]
        sh = ctx.shell
        b = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == s["bin"]), None)
        if b is not None:
            b.put_places(places)
        else:
            ctx.engine.set_view(s["bin"], s["key"], places)
        sh.say(f"{'Undid' if back else 'Redid'} {s['what'].lower()}")
        return True


def _drop_shown_keys(shell):
    """Keyframes a drawer holds on screen just after writing them (till the timeline reads
    them back) let go: an undo or redo changes them, and what is held would be stale."""
    for w in shell.widgets.values():
        shown = getattr(getattr(w, "instance", None), "key_shown", None)
        if isinstance(shown, dict):
            shown.clear()


@action("editbrain.undo", "Undo")
def undo(ctx):
    """Undo the last change to the project: an edit, a trim, a bin change, or a tidy of a
    bin's frames (Arrange, Sort, Straighten), in the order they were made. Marks are not
    undone. A change to a bin or sequence someone else holds now is skipped: the change
    before it is undone, and the status line says what was skipped."""
    if TidySteps.of(ctx.shell).step(ctx, back=True):
        return
    _drop_shown_keys(ctx.shell)
    said = ctx.engine.undo()
    if "(skipping " in said:
        ctx.shell.say(TX.tr("Undid {what}", what=said))


@action("editbrain.redo", "Redo")
def redo(ctx):
    """Redo the change last undone (an edit, or a tidy of a bin's frames)."""
    if TidySteps.of(ctx.shell).step(ctx, back=False):
        return
    _drop_shown_keys(ctx.shell)
    ctx.engine.redo()


# The interface's own.

def _set_unpatched(ctx, how):
    ctx.engine.set_preference(UNPATCHED, how)
    ctx.shell.say(TX.tr("Source tracks with nowhere to go: {choice}", choice=TX.tr(UNPATCHED_CHOICES[how]).lower()))


@action("shell.unpatched_leave_out", "Source tracks with nowhere to go: leave them out")
def unpatched_leave_out(ctx):
    """When a splice or overwrite has source tracks patched to no record track: leave them
    out of the edit."""
    _set_unpatched(ctx, "leave_out")


@action("shell.unpatched_add", "Source tracks with nowhere to go: add tracks for them")
def unpatched_add(ctx):
    """When a splice or overwrite has source tracks patched to no record track: add record
    tracks for them."""
    _set_unpatched(ctx, "add")


@action("shell.unpatched_ask", "Source tracks with nowhere to go: ask each time")
def unpatched_ask(ctx):
    """When a splice or overwrite has source tracks patched to no record track: ask each
    time what to do."""
    _set_unpatched(ctx, "ask")


def _set_match_first(ctx, how):
    ctx.engine.set_preference(MATCH_FIRST, how)
    ctx.shell.say(TX.tr("The first clip of another format into an empty sequence: {choice}", choice=TX.tr(MATCH_CHOICES[how]).lower()))


@action("shell.match_first_ask", "First clip of another format into an empty sequence: ask")
def match_first_ask(ctx):
    """When the first clip cut into an empty sequence has another size or frame rate: ask
    whether the sequence should take the clip's format."""
    _set_match_first(ctx, "ask")


@action("shell.match_first_match", "First clip of another format into an empty sequence: always match the sequence")
def match_first_match(ctx):
    """When the first clip cut into an empty sequence has another size or frame rate: the
    sequence always takes the clip's format, without asking."""
    _set_match_first(ctx, "match")


@action("shell.match_first_keep", "First clip of another format into an empty sequence: always keep the sequence's format")
def match_first_keep(ctx):
    """When the first clip cut into an empty sequence has another size or frame rate: the
    sequence always keeps its own format, without asking."""
    _set_match_first(ctx, "keep")


@action("shell.palette", "Command palette")
def palette(ctx):
    """Find any action by name and run it."""
    ctx.shell.palette(ctx.panel)


@action("shell.expand_panel", "Maximize a panel, or put it back")
def expand_panel(ctx, panel=None):
    """The panel under the mouse (else the focused one) fills its window, every other
    part folded into a strip where it was with its panels' names (click one to maximize
    it instead); with one maximized, the window put back as it was. A tab's double-click
    and its right-click do the same. Playing, refused if it would resize a monitor."""
    ctx.shell.expand(panel)


@action("shell.full_screen", "Full screen")
def full_screen(ctx):
    """The window full screen, or back to how it was."""
    ctx.shell.full_screen()


def _scale_action(s):
    def scale(ctx):
        ctx.engine.set_preference("shell.scale", s)
    scale.__doc__ = lambda: TX.tr("The whole interface at {size}% (\"shell.scale\"): text, controls, track heights, icons and the mouse "
                                  "pointer; the monitors' pictures stay at the screen's own pixels. The shell starts again at the new size "
                                  "(Qt sets it at start), the engine, the project and the layout carrying on; while playing, once play stops. "
                                  "Kept for this machine.", size=s)
    action(f"shell.scale_{s}", lambda: TX.tr("Interface size {size}%", size=s))(scale)


for _s in (100, 125, 150, 175, 200, 250, 300):
    _scale_action(_s)


def _text_size(ctx, step):
    from . import panels as P

    if ctx.panel is None:
        raise RuntimeError(TX.tr("focus a panel to size its text"))
    key = P.text_key(ctx.panel["kind"])
    sizes = dict(ctx.engine.preferences(P.TEXT_SIZE).get(P.TEXT_SIZE) or {})
    now = sizes.get(key, 100)
    if step == 0:
        want = 100
    else:
        later = [s for s in P.TEXT_SIZES if (s > now if step > 0 else s < now)]
        if not later:
            raise RuntimeError(TX.tr("the text in this panel is as large as it goes ({size}%)", size=now) if step > 0
                               else TX.tr("the text in this panel is as small as it goes ({size}%)", size=now))
        want = later[0] if step > 0 else later[-1]
    sizes.pop(key, None)
    if want != 100:
        sizes[key] = want
    ctx.engine.set_preference(P.TEXT_SIZE, sizes)
    ctx.shell.say(TX.tr("text in the {kind} panels at {size}%", kind=key, size=want))


@action("shell.text_larger", "Larger text")
def text_larger(ctx):
    """The focused panel's text a step larger, in every panel of its kind (the bins all
    alike): \"shell.text_size\" {kind: percent of the interface's text}, from 70 to 200%.
    Kept for this machine, used at once."""
    _text_size(ctx, 1)


@action("shell.text_smaller", "Smaller text")
def text_smaller(ctx):
    """The focused panel's text a step smaller, in every panel of its kind, as
    shell.text_larger."""
    _text_size(ctx, -1)


@action("shell.text_normal", "Normal text")
def text_normal(ctx):
    """The focused panel's text back to the interface's size, in every panel of its kind."""
    _text_size(ctx, 0)


@action("shell.default_layout", "Default layout")
def default_layout(ctx):
    """Put the panels back as the default layout has them: your own, if you made one
    (Make this my default layout), else the factory one."""
    ctx.shell.default_layout()


@action("shell.make_default_layout", "Make this my default layout")
def make_default_layout(ctx, forget=False):
    """Keep the panels, toolbars and buttons as they are now as your default layout:
    Default layout goes back to it, and a new start with no layout opens with it.
    args: forget, true to go back to the factory default."""
    ctx.shell.make_default_layout(bool(forget))


@action("shell.factory_layout", "Factory layout")
def factory_layout(ctx):
    """Put the panels as editbrain first had them: Bins, the two monitors, their buttons
    and the timeline (your own default layout kept)."""
    ctx.shell.factory_layout()


@action("shell.forget_default_layout", "Forget my default layout")
def forget_default_layout(ctx):
    """Default layout goes back to the factory one again."""
    ctx.shell.make_default_layout(forget=True)


@action("shell.save_layout_as", "Save layout as…")
def save_layout_as(ctx, name=None):
    """Keep the panels, pages and windows as they are now as a named layout, to use again
    (Window ▸ Layouts, or the palette)."""
    ctx.shell.save_as(name)


@action("shell.use_layout", "Use layout")
def use_layout(ctx, name):
    """Put the panels as the named layout has them."""
    ctx.shell.use_layout(name)


@action("shell.default_keymap", "Default keymap")
def default_keymap(ctx):
    """The starting keys: every change made to them undone."""
    ctx.shell.set_keymap(kept({}))


@action("shell.set_keymap", "Set the keymap's changes")
def set_keymap(ctx, changes=None, base=None):
    """args: changes, {section: {key: action, or null to take a default off}}: the keys
    in use at once, and kept (the engine streams them to everyone else). base: the
    preset they are over ("avid", "premiere", "resolve"), else the one in use."""
    ctx.shell.set_keymap(kept(changes or {}, base))


def _use_preset(ctx, base):
    """Start from a preset's keys. Changes made over the one in use are kept first as a
    named keymap, so nothing set by hand is lost."""
    sh = ctx.shell
    if base == BASE and not sh.changes:
        return
    if sh.changes:
        name = f"My {PRESET_TITLES[BASE].split('-')[0]} keys"
        sh.save_keymap_as(name)
        sh.say(TX.tr("The keys you had changed are kept as “{name}” (Edit ▸ Keymap ▸ Saved keymaps)", name=name))
    sh.set_keymap(kept({}, base))


@action("shell.keys_avid", PRESET_TITLES["avid"])
def keys_avid(ctx):
    """Start from Avid's keys: the keys editbrain starts with."""
    _use_preset(ctx, "avid")


@action("shell.keys_premiere", PRESET_TITLES["premiere"])
def keys_premiere(ctx):
    """Start from Premiere's keys, as near as the commands here allow (docs/keys-and-mouse.md
    lists them). Keys changed by hand are kept first as a named keymap."""
    _use_preset(ctx, "premiere")


@action("shell.keys_resolve", PRESET_TITLES["resolve"])
def keys_resolve(ctx):
    """Start from Resolve's keys, as near as the commands here allow (docs/keys-and-mouse.md
    lists them). Keys changed by hand are kept first as a named keymap."""
    _use_preset(ctx, "resolve")


KEYS_EXT = ".editbrain-keys"


@action("shell.export_keymap", "Export keys…")
def export_keymap(ctx, path=None):
    """Save the keys into a small file to take to another machine or give to someone: the
    preset in use, the changes made over it, and the keymaps saved by name. path: the
    file (else asked)."""
    import json
    sh = ctx.shell
    if path is None:
        from . import choosers as CH
        path = CH.file(ctx, TX.tr("Export keys"), os.path.join(os.path.expanduser("~"), f"editbrain keys{KEYS_EXT}"), TX.tr("editbrain keys (*{ext})", ext=KEYS_EXT), save=True)
        if not path:
            return None
        if not path.endswith(KEYS_EXT):
            path += KEYS_EXT
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"editbrain": "keys", "version": 1, **kept(sh.changes), "saved": sh.named(sh.KEYMAPS)}, f, indent=1, sort_keys=True)
    sh.say(TX.tr("Keys exported to {path}", path=path))
    return path


@action("shell.import_keymap", "Import keys…")
def import_keymap(ctx, path=None):
    """Use the keys in a file exported from editbrain: they take the place of the keys in
    use, and its saved keymaps are added to this machine's (one of the same name is
    replaced). The keys in use are kept first as the named keymap "Before import".
    path: the file (else asked)."""
    import json
    sh = ctx.shell
    if path is None:
        from . import choosers as CH
        path = CH.file(ctx, TX.tr("Import keys"), os.path.expanduser("~"), TX.tr("editbrain keys (*{ext});;All files (*)", ext=KEYS_EXT))
        if not path:
            return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("editbrain") != "keys" or "changes" not in data:
        raise ValueError(TX.tr("{file} is not a file of editbrain keys", file=os.path.basename(path)))
    km = {k: data[k] for k in ("base", "changes") if k in data}
    saved = data.get("saved") if isinstance(data.get("saved"), dict) else {}
    for name, one in [(TX.tr("the keys"), km), *saved.items()]:
        problem = check(one)
        if problem:
            raise ValueError(TX.tr("{file}, {keymap}: {problem}", file=os.path.basename(path), keymap=name, problem=problem))
    named = sh.named(sh.KEYMAPS)
    named["Before import"] = kept(sh.changes)
    named.update(saved)
    sh.engine.set_preference(sh.KEYMAPS, named)
    sh.set_keymap(km)
    sh.say(TX.tr("Keys imported from {path}", path=path))
    return path


@action("shell.next_panel", "Focus the next panel")
def next_panel(ctx):
    """Focus the next panel showing: window by window, then top to bottom and left to right."""
    ctx.shell.next_panel(1)


@action("shell.previous_panel", "Focus the previous panel")
def previous_panel(ctx):
    """Focus the panel before, the other way round from Ctrl+Tab."""
    ctx.shell.next_panel(-1)


@action("shell.go_to_bin", "Focus the bin used last")
def go_to_bin(ctx):
    """Focus the bin used last, or else the Bins panel."""
    ctx.shell.go_to_kind("bin")


@action("shell.go_to_timeline", "Focus the timeline")
def go_to_timeline(ctx, keep_monitor=False):
    """keep_monitor: the active monitor stays as it is (a clip just loaded stays the one
    marked), where focusing the timeline otherwise makes record active."""
    ctx.shell.go_to_kind("timeline", keep_monitor=keep_monitor)


@action("shell.go_to_source", "Focus the source monitor")
def go_to_source(ctx):
    """Focus the source monitor: it becomes the active monitor, the one the transport and
    marking keys act on."""
    ctx.shell.go_to_kind("monitor", "source")


@action("shell.go_to_record", "Focus the record monitor")
def go_to_record(ctx):
    """Focus the record monitor: it becomes the active monitor, the one the transport and
    marking keys act on."""
    ctx.shell.go_to_kind("monitor", "record")


# Actions in no menu, each for a reason: they take what only a script gives, or a menu
# of their own sets the same thing. Every other action is in a menu (help_check).
# Every command has a home. The menu bar holds what an editor would look for there
# (shell.menus); a panel kind's own commands are in its tab's right-click, under "<Panel>
# commands"; every other command is here, with where it lives: name -> (kind, where,
# words). help_check looks each home up:
#   "menu"      where: a place in menus.PLACES whose right-click or ⋯ menu offers it
#   "control"   where: the file (under editbrain_shell) whose button, switch or key runs it
#   "settings"  where: a row of the Settings window (a preference it reaches, or its
#               title), or "" for a button of the window itself
#   "keys"      the default keymap has a key for it
#   "args"      it takes an argument a menu cannot give: scripts run it, and the form the
#               words name
#   "scripts"   for scripts and the Assistant only, the words saying why
# The words say it to a person (a command's help page shows them).
NOT_IN_BAR = {  # not text: where each command is offered, for the check
    "analytics.measure": ("settings", "System analytics", "buttons in Settings ▸ System analytics"),
    "analytics.show": ("settings", "System analytics", "buttons in Settings ▸ System analytics"),
    "audio.add_insert": ("menu", "inserts", "takes a chain and an effect: + Insert on a Mixer strip and + Add insert in the Inspector are its form"),
    "audio.apply_chain_preset": ("menu", "inserts", "takes a chain and a preset: the chain presets at the top of Add insert are its form"),
    "audio.edit_insert": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.insert_on": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.move_insert": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.plugin_window": ("menu", "inserts", "takes a plugin insert: its row's Window, and its right-click"),
    "audio.recall_chain": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.reload_insert": ("menu", "inserts", "takes a plugin insert: its stopped banner's Reload, and its right-click"),
    "audio.remove_insert": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.replace_insert": ("menu", "inserts", "takes an insert: a missing plugin's banner's Replace…, and its right-click"),
    "audio.save_chain_preset": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.store_chain": ("menu", "inserts", "takes a chain (a clip, a track or a bus): an insert's row in the Mixer's strips or the Inspector, and its right-click, are its form"),
    "audio.learn_noise": ("control", "kinds/insert_panels.py", "takes a noise reducer: the Noise Reduction panel's Learn from the marks is its form"),
    "audio.bus_layout": ("menu", "mixer.strip", "takes a bus and a layout: a bus strip's layout button and right-click in the Mixer are its form"),
    "audio.remove_bus": ("menu", "mixer.strip", "takes a bus: a bus strip's right-click in the Mixer is its form"),
    "audio.speaker_test": ("settings", "Speaker test", "takes a speaker: the picture of the speakers in Settings ▸ Sound is its form"),
    "audio.route": ("menu", "mixer.strip", "takes a track and a bus: the chooser at the foot of a track's strip in the Mixer is its form"),
    "audio.mixer_tracks": ("menu", "mixer.strip", "Tracks or Clips on the Audio Mixer itself, and a strip's right-click"),
    "audio.mixer_clips": ("menu", "mixer.strip", "Tracks or Clips on the Audio Mixer itself, and a strip's right-click"),
    "audio.wave_zoom": ("settings", "Waveforms' magnify", "takes a number; Settings sets it, Waveforms taller, shorter and as they are are in the menus"),
    "bin.show": ("args", "", "takes the clips to show (ids), for the Assistant and scripts to point at things: a bin's own click chooses"),
    "bin.thumbnails_to_middle": ("menu", "bin.row", "a clip's right-click in a bin"),
    "project_media.others": ("menu", "project_media", "a tick in the Project media tab's ⋯ menu"),
    "project_media.read_again": ("menu", "project_media", "the Project media tab's ⋯ menu"),
    "project_media.make_clips": ("menu", "project_media", "a file's right-click on the Project media tab; Enter and a double-click there"),
    "library.adopt": ("menu", "projects.window", "an unused library's right-click in the Projects and libraries window"),
    "library.delete": ("menu", "projects.window", "an unused library's right-click in the Projects and libraries window"),
    "projects.read_again": ("menu", "projects.window", "the Projects and libraries window's ⋯"),
    "ingest.pause": ("control", "jobs.py", "the jobs pop-up's Pause and Resume (the activity indicator, Window ▸ Jobs)"),
    "ingest.cancel": ("control", "jobs.py", "the jobs pop-up's Cancel (the activity indicator, Window ▸ Jobs)"),
    "ingest.carry_on": ("control", "jobs.py", "the jobs pop-up's Carry on, shown while files are left waiting from before"),
    "ingest.fast_track": ("control", "jobs.py", "the jobs pop-up's Fast-track switch (the activity indicator, Window ▸ Jobs)"),
    "bin.cancel_incoming": ("menu", "bin.incoming", "a file's row coming into a bin, at the bin's foot: its right-click"),
    "bin.retry_incoming": ("menu", "bin.incoming", "a file's row that didn't come into a bin: its right-click"),
    "bin.remove_incoming": ("menu", "bin.incoming", "a file's row that didn't come into a bin: its right-click"),
    "captions.edit_text": ("menu", "captions", "a cue's right-click in the Captions panel (Enter or a double-click edits its text)"),
    "captions.remove": ("menu", "captions", "a cue's right-click in the Captions panel (Enter or a double-click edits its text)"),
    "captions.in_earlier": ("menu", "captions", "a cue's right-click ▸ Nudge in the Captions panel"),
    "captions.in_later": ("menu", "captions", "a cue's right-click ▸ Nudge in the Captions panel"),
    "captions.out_earlier": ("menu", "captions", "a cue's right-click ▸ Nudge in the Captions panel"),
    "captions.out_later": ("menu", "captions", "a cue's right-click ▸ Nudge in the Captions panel"),
    "captions.set": ("menu", "captions", "changes a cue's text, speaker, sound, italics or place: the Captions panel's row and its right-click are its form"),
    "captions.standard": ("menu", "captions", "takes a standard: the Captions panel's footer and its ⋯ menu choose it"),
    "captions.track_style": ("menu", "captions", "takes a style: the Captions panel's footer chooses it"),
    "captions.language": ("menu", "captions", "takes a language: the Captions panel's track chooser sets it"),
    "ofx.add": ("menu", "inspector", "Add effect… in the Inspector's OpenFX section"),
    "ofx.remove": ("menu", "inspector", "Remove beside an effect in the Inspector's OpenFX section"),
    "ofx.render": ("menu", "inspector", "Render now in the Inspector's OpenFX section, while its effects are not rendered"),
    "ofx.scan": ("menu", "inspector", "Scan for plugins in the Inspector's OpenFX section"),
    "colour.target_item": ("menu", "colour", "This use or Track at the top of the Color tab, and its ⋯ menu"),
    "colour.target_track": ("menu", "colour", "This use or Track at the top of the Color tab, and its ⋯ menu"),
    "colour.reset_curve": ("menu", "colour", "Reset this curve in the Color tab's Curves section, and its ⋯ menu"),
    "colour.pick_secondary": ("menu", "colour", "Pick in the Color tab's Secondaries section, and its ⋯ menu ▸ Secondaries"),
    "colour.add_secondary": ("menu", "colour", "Add in the Color tab's Secondaries section, and its ⋯ menu ▸ Secondaries"),
    "colour.remove_secondary": ("menu", "colour", "Remove in the Color tab's Secondaries section, and its ⋯ menu ▸ Secondaries"),
    "colour.solo_shadows": ("menu", "colour", "S beside Shadows in the Color tab's Ranges section, and its ⋯ menu ▸ Solo"),
    "colour.solo_midtones": ("menu", "colour", "S beside Midtones in the Color tab's Ranges section, and its ⋯ menu ▸ Solo"),
    "colour.solo_highlights": ("menu", "colour", "S beside Highlights in the Color tab's Ranges section, and its ⋯ menu ▸ Solo"),
    "colour.solo_secondary": ("menu", "colour", "S in the Color tab's Secondaries section, and its ⋯ menu ▸ Solo"),
    "colour.solo_off": ("menu", "colour", "The Color tab's ⋯ menu ▸ Solo ▸ Nothing"),
    "compare.done": ("control", "kinds/compare.py", "Done, the Compare page's main button, and Esc there"),
    "compare.open": ("args", "", "takes sequences; a bin's Compare… on their right-click is its menu form"),
    "editbrain.go_to_timecode": ("args", "", "takes the timecode, for scripts: Type a timecode… is the one in the Mark menu"),
    "editbrain.match_frame_by_monitor": ("control", "buttons.py", "the monitor buttons' Match frame button: Match frame and Reverse match frame are the Mark menu's"),
    "editbrain.source_drop": ("args", "", "what a drop of the source's picture on the timeline does (a place and a track); Splice in and Overwrite are its menu forms"),
    "editbrain.storyboard": ("args", "", "takes clips; the Bin menu's storyboard commands are its menu forms"),
    "editlist.add": ("menu", "transcript.words", "the Transcript panel's right-click on chosen words, and its button"),
    "editlist.make_sequence": ("menu", "editlist.rows", "the Edit list panel's right-click, and its button"),
    "gen.again_clip": ("menu", "bin.row", "in a made clip's right-click in a bin (registry.menu_entry), on the clip clicked"),
    "gen.edit_prompt": ("menu", "bin.row", "in a made clip's right-click in a bin (registry.menu_entry), on the clip clicked"),
    "gen.show_recipe": ("menu", "bin.row", "in a made clip's right-click in a bin (registry.menu_entry), on the clip clicked"),
    "gen.key_higgsfield": ("settings", "Higgsfield key", "goes to its row in Settings ▸ Generative AI"),
    "gen.key_fal": ("settings", "fal.ai key", "goes to its row in Settings ▸ Generative AI"),
    "gen.key_elevenlabs": ("settings", "ElevenLabs key", "goes to its row in Settings ▸ Generative AI"),
    "gen.status": ("scripts", "", "for scripts and the AI: what the shots being made are doing (Show jobs is the menu's)"),
    "help.show": ("args", "", "takes a page; Help's own links and search go to pages"),
    "inspector.clear_mask_clicks": ("control", "kinds/mask_stack.py", "the Inspector's automatic mask settings (Clear, Freeze to a matte)"),
    "inspector.freeze_mask": ("control", "kinds/mask_stack.py", "the Inspector's automatic mask settings (Clear, Freeze to a matte)"),
    "inspector.linear_blend": ("menu", "inspector", "a switch in the Inspector, and its ⋯ menu"),
    "inspector.lock_scale": ("menu", "inspector", "a switch in the Inspector, and its ⋯ menu"),
    "inspector.show_matte_track": ("menu", "inspector", "a switch in the Inspector, and its ⋯ menu"),
    "inspector.reset_transform": ("menu", "inspector", "Reset on its section's heading in the Inspector, and its ⋯ menu"),
    "inspector.reset_frame": ("menu", "inspector", "Reset on its section's heading in the Inspector, and its ⋯ menu"),
    "inspector.reset_compositing": ("menu", "inspector", "Reset on its section's heading in the Inspector, and its ⋯ menu"),
    "interchange.export": ("args", "", "takes a sequence and a file; the Interchange panel (File ▸ Export ▸ Cut) is its form"),
    "interchange.import": ("args", "", "takes a file; the Interchange panel (File ▸ Import ▸ Cut) is its form"),
    "keyer.despill": ("menu", "keyer", "the Keyer panel, and its ⋯ menu"),
    "keyer.pick": ("menu", "keyer", "the Keyer panel, and its ⋯ menu"),
    "keyer.use_this_frame": ("menu", "keyer", "the Keyer panel, and its ⋯ menu"),
    "keyer.keyer_chroma": ("control", "kinds/keyer.py", "Chroma, Luma or Difference at the top of the Keyer panel"),
    "keyer.keyer_luma": ("control", "kinds/keyer.py", "Chroma, Luma or Difference at the top of the Keyer panel"),
    "keyer.keyer_difference": ("control", "kinds/keyer.py", "Chroma, Luma or Difference at the top of the Keyer panel"),
    "keyer.view_composite": ("control", "kinds/keyer.py", "Picture, Matte or Matte over picture in the Keyer panel"),
    "keyer.view_matte": ("control", "kinds/keyer.py", "Picture, Matte or Matte over picture in the Keyer panel"),
    "keyer.view_matte_overlay": ("control", "kinds/keyer.py", "Picture, Matte or Matte over picture in the Keyer panel"),
    "mask.tool_select": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.tool_add": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.tool_pen": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.tool_rectangle": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.tool_ellipse": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.tool_feather": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.tool_auto": ("control", "kinds/monitor.py", "the mask tools in the record monitor's header while a mask is shown"),
    "mask.auto_key": ("control", "kinds/monitor.py", "a switch in the record monitor's mask tools"),
    "mask.onion": ("control", "kinds/monitor.py", "a switch in the record monitor's mask tools"),
    "mask.propagate": ("control", "kinds/monitor.py", "Propagate and Stop in the record monitor's mask tools while Auto is chosen"),
    "mask.stop_propagating": ("control", "kinds/monitor.py", "Propagate and Stop in the record monitor's mask tools while Auto is chosen"),
    "mask.range_marks": ("control", "kinds/monitor.py", "the Propagate range in the record monitor's mask tools"),
    "mask.range_item": ("control", "kinds/monitor.py", "the Propagate range in the record monitor's mask tools"),
    "mask.range_shot": ("control", "kinds/monitor.py", "the Propagate range in the record monitor's mask tools"),
    "mask.view_composite": ("menu", "monitor.picture", "the matte view in the record monitor's mask tools, and its right-click"),
    "mask.view_matte": ("menu", "monitor.picture", "the matte view in the record monitor's mask tools, and its right-click"),
    "mask.view_matte_overlay": ("menu", "monitor.picture", "the matte view in the record monitor's mask tools, and its right-click"),
    "mask.close": ("menu", "monitor.picture", "Enter on the record monitor while the pen draws, and its right-click"),
    "mask.done": ("menu", "monitor.picture", "Esc on the record monitor, and its right-click"),
    "media.bring_in": ("menu", "project_media", "the Project media tab's right-click and ⋯, and a project's right-click in the Projects and libraries window"),
    "media.take_in": ("menu", "project_media", "the Project media tab's right-click and ⋯"),
    "media.transcribe_on_ingest": ("settings", "Transcribe when ingesting", "Settings ▸ Media and ingest"),
    "media.gather": ("menu", "project_media", "the Project media tab's ⋯"),
    "library.rename_folders": ("menu", "project_media", "the Project media tab's ⋯, and an unused library's right-click in the Projects and libraries window"),
    "bin.paste_files": ("keys", "", "Ctrl+V in a bin, with files copied in the file manager"),
    "monitor.guides": ("control", "titles.py", "the monitor's right-click Guides menu sets each guide"),
    "monitor.waveform": ("settings", "Source monitor waveform", "Settings sets each part; Show or hide the waveform, Closer and Wider are in the menus"),
    "multicam.latency": ("settings", "multicam.latency_frames", "Latency… on the multicam grid, and Settings ▸ Editing"),
    "multicam.layout_1": ("control", "multicam.py", "the 1, 4, 9 and 16 buttons on the multicam grid"),
    "multicam.layout_4": ("control", "multicam.py", "the 1, 4, 9 and 16 buttons on the multicam grid"),
    "multicam.layout_9": ("control", "multicam.py", "the 1, 4, 9 and 16 buttons on the multicam grid"),
    "multicam.layout_16": ("control", "multicam.py", "the 1, 4, 9 and 16 buttons on the multicam grid"),
    "multicam.next_page": ("control", "multicam.py", "the page arrows on the multicam grid"),
    "multicam.previous_page": ("control", "multicam.py", "the page arrows on the multicam grid"),
    "multicam.piece_angle": ("menu", "timeline.clip", "takes the piece's span and the angle: a multicam piece's right-click ▸ Angle in the timeline"),
    "multicam.release_keeps": ("settings", "multicam.release_keeps", "Settings ▸ Editing"),
    "multicam.source_angle": ("menu", "monitor.picture", "takes the angle: the source monitor's right-click ▸ Angle"),
    "multicam.source_sound": ("menu", "monitor.angles", "takes the angle: the source monitor's Sound list, there while it holds a multicam"),
    "multicam.source_next": ("menu", "monitor.picture", "the source monitor's right-click ▸ Angle, and Up and Down there"),
    "multicam.source_previous": ("menu", "monitor.picture", "the source monitor's right-click ▸ Angle, and Up and Down there"),
    "multicam.switch": ("args", "", "the multicam grid's number keys and clicks on its tiles"),
    "multicam.switch_marked": ("args", "", "the multicam grid's Shift and a number"),
    "output.save_preset": ("menu", "output.preset", "the Output panel's presets, and their right-click"),
    "output.delete_preset": ("menu", "output.preset", "the Output panel's presets, and their right-click"),
    "output.render": ("control", "kinds/output.py", "Render in the Output panel"),
    "paint.bigger": ("menu", "monitor.picture", "[ and ] on the record monitor while painting, and its right-click"),
    "paint.smaller": ("menu", "monitor.picture", "[ and ] on the record monitor while painting, and its right-click"),
    "paint.done": ("menu", "monitor.picture", "the record monitor's right-click while painting"),
    "paint.extend_here": ("menu", "timeline.paint", "Extend to here in the record monitor's paint tools, and a paint drawer's right-click"),
    "paint.hold": ("control", "kinds/monitor.py", "Hold in the record monitor's paint tools"),
    "paint.tool_colour": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "paint.tool_clone": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "paint.tool_blur": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "paint.tool_smear": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "paint.tool_heal": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "paint.tool_matte": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "paint.tool_erase": ("control", "kinds/monitor.py", "the paint tools in the record monitor's header while painting"),
    "plugins.scan_all": ("settings", "Plugins", "buttons in Settings ▸ Plugins"),
    "plugins.retry_failed": ("settings", "Plugins", "buttons in Settings ▸ Plugins"),
    "project.add_folder": ("menu", "projects.folders", "Folders in the Projects and libraries window"),
    "project.remove_folder": ("menu", "projects.folders", "takes a folder's name: Folders in the Projects and libraries window"),
    "script.add_takes": ("args", "", "takes a scene and clips; dropping clips on the Page is its form"),
    "script.remove_takes": ("args", "", "takes a scene and clips; right-clicking a take's column on the Page is its form"),
    "script.pass_note": ("args", "", "takes a scene, a take and a pass; the Note beside a pass on the Page is its form"),
    "script.show_scene": ("args", "", "takes a scene; the list at the top of the Page is its form"),
    "script.show_take_place": ("args", "", "takes a scene, a take and a place on the page; a double-click on a take's column or lane on the Page, where it says no line, is its form"),
    "script.suggest_takes": ("args", "", "takes a scene; the Page's Find takes button is its form"),
    "titler.from_preset": ("args", "", "takes a preset and its fields; the Titler's New from preset list is its form"),
    "shell.icons_use_builtin": ("args", "", "acts on the icons chosen in the Icons window, its button"),
    "shell.set_keymap": ("args", "", "the Keyboard panel and scripts set keymap changes"),
    "shell.use_layout": ("args", "", "takes a name; Window ▸ Layouts ▸ Saved layouts lists each"),
    "window.plugin_panel": ("args", "", "takes a panel kind; Window ▸ Other panels ▸ Plugin panels lists each"),
    "shell.use_keymap": ("args", "", "takes a name; Edit ▸ Keymap ▸ Saved keymaps lists each"),
    "settings.export": ("settings", "", "Export… and Import… in the Settings window"),
    "settings.import": ("settings", "", "Export… and Import… in the Settings window"),
    "shell.icons_folder": ("settings", "Icons", "buttons in Settings, and in the Icons window"),
    "shell.icons_save_builtin": ("settings", "Icons", "buttons in Settings, and in the Icons window"),
    "shell.match_first_ask": ("settings", "shell.match_first_clip", "Settings ▸ Editing: the first clip of another format"),
    "shell.match_first_match": ("settings", "shell.match_first_clip", "Settings ▸ Editing: the first clip of another format"),
    "shell.match_first_keep": ("settings", "shell.match_first_clip", "Settings ▸ Editing: the first clip of another format"),
    "shell.unpatched_ask": ("settings", "shell.unpatched", "Settings ▸ Editing: source tracks with nowhere to go"),
    "shell.unpatched_add": ("settings", "shell.unpatched", "Settings ▸ Editing: source tracks with nowhere to go"),
    "shell.unpatched_leave_out": ("settings", "shell.unpatched", "Settings ▸ Editing: source tracks with nowhere to go"),
    "shell.quit_and_stop": ("scripts", "", "the same as Quit, which stops the engine too: kept for scripts and the Assistant that name it"),
    "shell.scale_100": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.scale_125": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.scale_150": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.scale_175": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.scale_200": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.scale_250": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.scale_300": ("settings", "shell.scale", "Settings: Interface size"),
    "shell.screening_screen": ("menu", "screening", "full-screen playback's right-click, and Settings"),
    "shell.screening_timecode": ("menu", "screening", "full-screen playback's right-click, and Settings"),
    "shell.screening_play_state": ("menu", "screening", "full-screen playback's right-click, and Settings"),
    "shell.selection": ("scripts", "", "answers scripts and the AI connector: nothing to see on screen"),
    "shell.text_larger": ("menu", "panel.tab", "a panel's tab right-click ▸ Text size"),
    "shell.text_smaller": ("menu", "panel.tab", "a panel's tab right-click ▸ Text size"),
    "shell.text_normal": ("menu", "panel.tab", "a panel's tab right-click ▸ Text size"),
    "shell.toolbar_area": ("menu", "toolbar.slot", "takes a toolbar and a place: a toolbar's right-click ▸ Put it"),
    "shot.play_version": ("control", "shots.py", "takes which version: a shot's clip's right-click ▸ Shot in the timeline, each version it has, the one playing ticked"),
    "speed.frames": ("menu", "timeline.clip", "a clip's right-click Speed submenu and the Inspector's Speed section, each way of making frames ticked"),
    "speed.sound": ("menu", "timeline.clip", "a clip's right-click Speed submenu and the Inspector's Speed section, each way of making frames ticked"),
    "title.done": ("menu", "title", "Esc while a title is edited, and Done on the Title tab"),
    "transcript.remove_word": ("menu", "timeline.clip", "takes a word; a clip's right-click in the timeline has it in its Word submenu, over a word"),
    "transcript.correct_word": ("menu", "timeline.clip", "takes a word; a clip's right-click in the timeline has it in its Word submenu, over a word"),
    "transcript.restore_word": ("menu", "timeline.clip", "takes a word; a clip's right-click in the timeline has it in its Word submenu, over a word"),
    "transition.default_length": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.picture_length_1s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.picture_length_1_5s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.picture_length_2s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.picture_length_3s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.picture_length_5s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_length_6fr": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_length_1s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_length_2s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_length_3s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_length_5s": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_curve_equal_power": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "transition.sound_curve_linear": ("settings", "transitions.defaults", "Settings ▸ Editing: a new transition's length and curve, and the Transition… box"),
    "trim.enter": ("keys", "", "the keypad's Enter while a trim is typed"),
    "timeline.slip_trim": ("menu", "timeline.clip", "a clip's right-click in trim mode; a double-click on a clip there, or a lasso drawn right to left round it"),
    "timeline.slide_trim": ("menu", "timeline.clip", "a clip's right-click in trim mode; a second double-click on a slipped clip, or Ctrl held"),
    "trim.dual": ("menu", "monitor.picture", "a monitor's right-click, under Trim shows; and Settings ▸ Timeline ▸ Trim plays both pictures"),
    "trim.watch_other": ("menu", "monitor.picture", "a monitor's right-click, under Trim shows; the pointer over a picture chooses it too"),
    "trim.shows_next": ("keys", "", "steps through the three choices in Timeline ▸ Trim"),
}

# The panels the Window menu lists, each opened where it fits best if the layout has none:
# (action, id, kind, title, args, beside the first of these that is open).
PANELS = [
    ("window.bins", "bins", "bins", TX.tr_later("Bins"), {}, ()),
    ("window.source", "source", "monitor", TX.tr_later("Source"), {"monitor": "source"}, ("record", "bins")),
    ("window.record", "record", "monitor", TX.tr_later("Record"), {"monitor": "record"}, ("source", "timeline")),
    ("window.timeline", "timeline", "timeline", TX.tr_later("Timeline"), {}, ("record", "source")),
    ("window.scopes", "scopes", "scopes", TX.tr_later("Scopes"), {}, ("colour", "record")),
    ("window.markers", "markers", "markers", TX.tr_later("Markers"), {}, ("bins",)),
    ("window.find", "find", "find", TX.tr_later("Find"), {}, ("markers", "bins")),
    ("window.history", "history", "history", TX.tr_later("Undo history"), {}, ("inspector", "markers", "bins")),
    ("window.transcript", "transcript", "transcript", TX.tr_later("Transcript"), {}, ("markers", "bins")),
    ("window.editlist", "editlist", "editlist", TX.tr_later("Edit list"), {}, ("transcript", "markers", "bins")),
    ("window.interchange", "interchange", "interchange", TX.tr_later("Interchange"), {}, ("output", "markers", "bins")),
    ("window.page", "pages", "pages", TX.tr_later("Page"), {}, ("editlist", "transcript", "markers", "bins")),
    ("window.sync", "sync", "sync", TX.tr_later("Sync"), {}, ("interchange", "markers", "bins")),
    ("window.dialogue", "dialogue", "dialogue", TX.tr_later("Dialogue"), {}, ("transcript", "editlist", "markers", "bins")),
    ("window.generate", "generate", "generate", TX.tr_later("Generate"), {}, ("bins",)),
    ("window.performances", "performances", "performances", TX.tr_later("Performances"), {}, ("transcript", "editlist", "markers", "bins")),
    ("window.people", "people", "people", TX.tr_later("Characters"), {}, ("performances", "transcript", "markers", "bins")),
    ("window.tracking", "tracking", "tracking", TX.tr_later("Tracking"), {}, ("people", "performances", "markers", "bins")),
    ("window.particles", "particles", "particles", TX.tr_later("Particles"), {}, ("tracking", "titler", "inspector", "bins")),
]


def reveal(shell, panel_id, kind, title, args, beside):
    """Bring the panel forward, opening it beside the first of `beside` that is open (else
    in the first window) if the layout has none: the same id, so it is the one closed."""
    pid = next((i for i, h in shell.widgets.items() if i == panel_id or (h.panel["kind"] == kind and kind != "monitor")), None)
    if pid is None and kind == "monitor":
        pid = next((i for i, h in shell.widgets.items() if h.panel["kind"] == kind and h.panel["args"].get("monitor") == args["monitor"]), None)
    if pid is None:
        shell.open_panel({"id": panel_id, "kind": kind, "title": title, "args": args}, next_to=next((b for b in beside if b in shell.widgets), None))
        pid = panel_id
    shell.show_panel(pid)


def _window_action(name, panel_id, kind, title, args, beside):
    def show(ctx):
        reveal(ctx.shell, panel_id, kind, title, args, beside)
    show.__doc__ = lambda: TX.tr("Show the {panel} panel, opening it if the layout has none.", panel=TX.tr(title))
    return action(name, title)(show)


for _p in PANELS:
    _window_action(*_p)


def plugin_panels():
    """The panel kinds that panel files outside the shell's own kinds/ registered (those in
    ~/.config/editbrain/panels and the folders "shell.panel_paths" lists), as [(kind,
    title)] by title. Kinds the shell registers itself (its kinds/ folder, the faces' own)
    are not among them."""
    from editbrain import registry
    from .panels import BUILT_IN
    own = os.path.join(os.path.abspath(BUILT_IN), "")
    found = [(k, p.shown) for k, p in registry.panels.items() if p.file and not os.path.abspath(p.file).startswith(own)]
    return sorted(found, key=lambda kt: (kt[1].lower(), kt[0]))


@action("window.plugin_panel", "Show a plugin's panel")
def show_plugin_panel(ctx, kind):
    """Show the panel of kind `kind` that a panel file of one's own registered (a file in
    ~/.config/editbrain/panels or in a folder Settings ▸ General ▸ Panel folders lists),
    opening it beside the bins if the layout has none. Window ▸ Other panels ▸ Plugin
    panels lists each one loaded."""
    kinds = dict(plugin_panels())
    if kind not in kinds:
        raise ValueError(TX.tr("no panel of kind {kind} from a panel file is loaded", kind=repr(kind)))
    reveal(ctx.shell, kind, kind, kinds[kind], {}, ("bins",))


@action("performances.find_marked", "Find performances of the marked words")
def find_performances(ctx):
    """The Performances panel, finding every take that says the words between the record
    monitor's marks (in the setup, the scene or the whole project, as it was left)."""
    reveal(ctx.shell, "performances", "performances", TX.tr_later("Performances"), {}, ("transcript", "editlist", "markers", "bins"))
    h = next((h for h in ctx.shell.widgets.values() if h.panel["kind"] == "performances" and h.instance is not None), None)
    if h is None:
        raise RuntimeError(TX.tr("the Performances panel didn't open"))
    return h.instance.find()


@action("shell.quit", "Quit")
def quit_(ctx):
    """Quit editbrain, its engine too: the layout is kept for next time, the project as it
    is (every change is saved as it is made). A render or an ingest still going is asked
    about first: stop once they finish, or cancel them and quit. To start the interface
    afresh and leave the engine running, Restart the shell."""
    ctx.shell.quit(stop_engine=True)


@action("shell.quit_and_stop", "Quit and stop the engine")
def quit_and_stop(ctx):
    """The same as Quit (which stops the engine too): kept for scripts
    and the Assistant that name it."""
    ctx.shell.quit(stop_engine=True)


@action("shell.keyboard", "Keymap editor…")
def keyboard(ctx, action=None):
    """The Keyboard panel, to see and change the keys; with `action`, waiting for a key
    for that command."""
    h = ctx.shell.open_panel({"id": "keyboard", "kind": "keyboard", "title": TX.tr_later("Keyboard")}, next_to=ctx.panel["id"] if ctx.panel else None)
    if action and h is not None and h.instance is not None:
        h.instance.key_for(action)


@action("shell.save_keymap_as", "Save keymap as…")
def save_keymap_as(ctx, name=None):
    """Keep the keys as they are now as a named keymap, to use again (Edit ▸ Keymap, or
    the palette)."""
    ctx.shell.save_keymap_as(name)


@action("shell.use_keymap", "Use keymap")
def use_keymap(ctx, name):
    """Use the named keymap's keys in place of the keys now."""
    ctx.shell.use_keymap(name)

