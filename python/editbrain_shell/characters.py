"""Characters (docs/characters-spec.md): the people the faces in the takes belong to
(faces.py), each one thing with a face, a voice, a name and an actor, and footage asked
for by character, by scene and by the kind of shot.

The engine works all of it out (crates/engine/src/characters.rs) from what Find faces
keeps and from the transcripts' speakers: a take's shots (GetTakeShots), who is in view
(GetInView), footage found (FindShots), who is on screen and for how long (GetOnScreen,
GetScreenTime), a voice named (NameVoice), and what is kept with the people
(SetCharacter, FixShot). Here are the calls the panels make, the shots' names as the
panels show them, and the results panel a search opens.

    find(engine, who=[3], scenes=["36"], shots=["cu"])   # the takes, each match marked
"""

import time

from editbrain import text as TX

F = 705_600_000  # flicks a second

# The shots as the panels name them, tightest first: (key, name, short name).
SIZES = [("ecu", TX.tr_later("Extreme close-up"), TX.tr_later("ECU")), ("cu", TX.tr_later("Close-up"), TX.tr_later("CU")), ("mcu", TX.tr_later("Medium close-up"), TX.tr_later("MCU")), ("medium", TX.tr_later("Medium"), TX.tr_later("Med")), ("wide", TX.tr_later("Wide"), TX.tr_later("Wide"))]
# How many are in the shot.
COUNTS = [("two", TX.tr_later("Two-shot"), TX.tr_later("2-shot")), ("three", TX.tr_later("Three-shot"), TX.tr_later("3-shot")), ("group", TX.tr_later("Group"), TX.tr_later("Group")), ("none", TX.tr_later("No one"), TX.tr_later("No one")), ("single", TX.tr_later("Single"), TX.tr_later("Single"))]
SIZE_KEYS = [k for k, *_ in SIZES]
COUNT_KEYS = [k for k, *_ in COUNTS]
SHOT_NAMES = {k: n for k, n, _ in SIZES + COUNTS}
SHOT_SHORT = {k: s for k, _, s in SIZES + COUNTS}
LIST = SIZE_KEYS + ["two", "three", "group", "none"]  # as the Shot list shows them (two-shot with the sizes)


def aside(engine):
    """An Engine of its own beside `engine`, for a search that reads many takes on a
    thread: the shell's own goes on answering meanwhile. To be closed after."""
    from editbrain.client import Engine
    return Engine(engine.path)


# The project's characters: faces.py's people, with an actor, a voice and Not a character.

def rule_words(rule):
    """The project's rule for who is a character, in words, with what it comes to now
    (GetCharacters' "rule")."""
    if not rule:
        return ""
    share = f"{rule['share']:g}"
    if not rule.get("most"):
        return TX.trn("A character is seen at least {share}% as often as the most seen person and in at least {n} take.",
                      "A character is seen at least {share}% as often as the most seen person and in at least {n} takes.", rule["takes"], share=share)
    seen, most = f"{rule['least_seen']:,}", f"{rule['most']:,}"
    if rule["least_takes"] != rule["takes"]:
        return TX.trn("A character is seen at least {share}% as often as the most seen person and in at least {n} take: now, at least {seen} times (the most seen is seen {most} times); "
                      "the takes aren't counted yet, with {read} read for faces and {needed} needed.",
                      "A character is seen at least {share}% as often as the most seen person and in at least {n} takes: now, at least {seen} times (the most seen is seen {most} times); "
                      "the takes aren't counted yet, with {read} read for faces and {needed} needed.", rule["takes"], share=share, seen=seen, most=most, read=rule["read"], needed=rule["counted_from"])
    # translators: {takes} is "1 take" or "4 takes"
    return TX.trn("A character is seen at least {share}% as often as the most seen person and in at least {n} take: now, at least {seen} times (the most seen is seen {most} times) in at least {takes}.",
                  "A character is seen at least {share}% as often as the most seen person and in at least {n} takes: now, at least {seen} times (the most seen is seen {most} times) in at least {takes}.",
                  rule["takes"], share=share, seen=seen, most=most, takes=TX.trn("{n} take", "{n} takes", rule["least_takes"]))


def characters(engine, everyone=False):
    """The project's characters, most seen first: the people seen often enough, without
    those marked Not a character unless `everyone`."""
    return engine.characters(everyone=everyone)["characters"]


def change(engine, pid, **fields):
    """A character's "name", "actor" or "hidden" set, by one command."""
    name = (fields.get("name") or "").strip() or None
    if name or {"actor", "hidden"} & set(fields):
        engine.set_character(pid, actor=fields.get("actor"), hidden=fields.get("hidden"), name=name)


def set_hidden(engine, pids, hidden):
    """Each of `pids` marked Not a character, or a character again. How many changed."""
    pids = list(pids)
    return engine.set_character(pids, hidden=bool(hidden)) if pids else 0


def fix(engine, media, t0, t1, shot):
    """The stretch of `media` from `t0` to `t1` is a `shot` (a SIZES or COUNTS key): kept
    with the project, never overwritten by a later run."""
    engine.fix_shot(media, t0, t1, shot)


def stretch(engine, media, t0, t1):
    """The stretch of `media` from `t0` to `t1` as the engine has it now ({"size",
    "count", "people", "label"...}), or None."""
    got = engine.take_shots([media]).get(media) or {}
    return next((s for s in got.get("stretches") or [] if (s["t0"], s["t1"]) == (t0, t1)), None)


# Finding footage.

def describe(engine, who=(), shots=(), scenes=(), reframes=False, camera="", mode="with"):
    """A search in a few words, as its results panel is named: "Jane · Close-up · sc 36"."""
    return engine.find_shots(who=who, mode=mode, scenes=scenes, shots=shots, reframes=reframes, camera=camera, label_only=True)["label"]


def find(engine, who=(), mode="with", scenes=(), shots=(), reframes=False, camera=""):
    """The takes that match (FindShots), each whole, with every stretch of it that
    matches: {"takes": [{"clip", "name", "scene", "setup", "take", "media", "matches":
    [{"t0", "t1", "in", "out", "size", "count", "people", "label"}], "in", "out",
    "reframes", "move", "label"}], "read", "unread", "label"}, by scene, setup and take.
    who: characters' names or ids."""
    return engine.find_shots(who=who, mode=mode, scenes=scenes, shots=shots, reframes=reframes, camera=camera)


def script_names(engine):
    """The characters the project's script names, as it writes them, those with the most
    speeches first: the names to offer."""
    return engine.characters(script_names=True)["script_names"]


# In bins and in the cut.

def bin_rows(engine, rows):
    """Each clip among a bin's `rows` given "characters" (who is in it) and "shots" (its
    kinds of shot); "" for one whose faces weren't found."""
    clips = [r for r in rows if r.get("kind") == "editbrain.clip"]
    got = engine.clip_characters([r["id"] for r in clips]) if clips else {}
    for r in clips:
        said = got.get(r["id"]) or {}
        r["characters"], r["shots"] = said.get("characters", ""), said.get("shots", "")


def on_screen(engine, sequence, at):
    """Who is on screen in `sequence` at `at` (flicks) and in what shot: {"people":
    [names], "size", "count", "clip"}, or None."""
    return engine.on_screen(sequence, at)


def screen_time(engine, sequence):
    """How long each character is on screen in `sequence` and how long each speaks, in
    seconds: [{"id", "name", "seen", "speaks"}], the most seen first."""
    return engine.screen_time(sequence)


# A character's voice: a transcript's speaker with the character's name. Naming it for them.

def voice_takes(engine, pid):
    """The takes where an unnamed speaker talks mostly while character `pid` alone is in
    the shot: [(media, speaker index)], to be named as the character is."""
    return [tuple(t) for t in engine.name_voice(pid, dry_run=True)["takes"]]


def name_voice(engine, pid):
    """Each of voice_takes' speakers named as character `pid` is: how many takes."""
    n = engine.name_voice(pid)["named"]
    if n:
        from . import words as W
        W.changed()
    return n


# What a search found, shown: a panel of its own that lasts while it is open (kinds/found.py).

FOUND = {}  # search number -> find()'s result, while its panel is open
_next = [int(time.time()) % 1_000_000 * 100]  # never a number a layout kept from an earlier run could hold


def show(shell, got, next_to=None):
    """A find's result opened as a results panel beside `next_to`; its panel id."""
    n = _next[0]
    _next[0] += 1
    FOUND[n] = got
    pid = f"found-{n}"
    shell.open_panel({"id": pid, "kind": "found", "title": got["label"], "args": {"search": n}}, next_to=next_to)
    return pid


def forget(n):
    FOUND.pop(n, None)


def mark(engine, take, k=0):
    """A take's marks set round its match `k`: (in, out) in flicks."""
    m = take["matches"][k % len(take["matches"])]
    engine.set_marks(take["clip"], m["in"], m["out"])
    return m["in"], m["out"]


def keep_as_bin(engine, got, name=None):
    """A search's takes kept as an ordinary bin (KeepShotsAsBin): each whole take with
    its marks round its first match and a marker at every match, saying what matched.
    One undo step; the new bin's id."""
    return engine.keep_shots_as_bin(got["takes"], (name or got["label"]).strip() or TX.tr("Found"))


from .actions import ACTIONS, action  # noqa: E402


@action("characters.search", "Find footage by character, scene and shot…")
def search(ctx, who=(), scenes=(), shots=(), reframes=False, camera="", mode="with", show_them=True):
    """Footage found by character, scene and the kind of shot, from the faces already
    found (nothing is read from the footage). who: characters' names (or ids); scenes:
    scene numbers as the takes are slated, none for the whole project; shots: any of ecu,
    cu, mcu, medium, wide (sizes) and two, three, group, none, single (how many in shot),
    a size and a count together meaning both; reframes: only takes whose shot changes
    part way; camera: "" (seen), "speaking" or "off" (their voice while they aren't
    seen); mode: "with" (all of who together) or "any". The takes open as a results panel
    that lasts while it is open (show_them False: only the answer). Gives {"label",
    "takes": [{"clip", "name", "scene", "in", "out", "matches", "label"}], "read",
    "unread", "panel"}. Without arguments, from a menu, it shows the Characters panel."""
    e = ctx.engine
    if not (who or scenes or shots or reframes):
        ACTIONS["window.people"].fn(ctx)
        return None
    try:
        got = find(e, who=list(who), mode=mode, scenes=[str(s) for s in scenes], shots=list(shots), reframes=bool(reframes), camera=camera)
    except Exception as ex:  # noqa: BLE001  (no such character, no such shot: the engine says which there are)
        raise RuntimeError(str(ex)) from ex
    panel = show(ctx.shell, got) if show_them and got["takes"] else None
    return dict(got, panel=panel)
