"""Tutorials: short videos of editbrain doing what a help page describes, made from a
script so they can be made again whenever editbrain changes (docs/tutorials.md).

A tutorial is a module here with ORDER (its place in the list, docs/tutorials.md), TITLE,
HELP (the help page it teaches), MEDIA (the folder of clips it brings in, under
~/editbrain-tutorials/media), BIN (the bin they come into), SEQUENCE (the sequence made
and loaded in the record monitor at the start, {"name", "size", "rate"}; None for none),
SETUP (steps done before the recording starts: a cut already made, a panel open), NEEDS
(what it needs that the runner or footage doesn't have yet, in words) and LINES: each a
Say, a sentence spoken by the narrator and what is done once it has been said.

    Say("Press I to mark in.", Key("i"))

scripts/make_tutorial.py speaks every line first (so each knows its length), runs
editbrain doing the steps on an engine of its own while the screen is recorded, and puts
the recording and the lines together.
"""

from __future__ import annotations

import dataclasses
import importlib
import pkgutil


@dataclasses.dataclass
class Key:
    """A key pressed as a person presses it (its name as the keymap writes it: "i",
    "ctrl+z", "space"); the caption at the foot of the window shows it and what it does."""
    key: str
    caption: str = ""  # else the command's own title


@dataclasses.dataclass
class Hold:
    """A key held down for `seconds` (J, K, L played for a while), then K."""
    key: str
    seconds: float


@dataclasses.dataclass
class Load:
    """A clip in the open bin chosen and loaded into the source monitor (as a double-click
    does), by its name."""
    clip: str


@dataclasses.dataclass
class Choose:
    """Several clips (or sequences, or stacks by their top frame) chosen in the open bin by
    name, as Ctrl-clicks choose them."""
    names: tuple

    def __init__(self, *names):
        self.names = names


@dataclasses.dataclass
class Focus:
    """A panel clicked, so it has the focus (its monitor the active one): "source",
    "record", "timeline", "bins" (the Bins panel), "bin" (the bin open)."""
    panel: str


@dataclasses.dataclass
class Seek:
    """The active monitor's playhead put at `seconds` into what it shows."""
    seconds: float


@dataclasses.dataclass
class Wait:
    seconds: float


@dataclasses.dataclass
class Run:
    """A command run by name, with its arguments, shown in the caption by its title. An
    argument "@Name" is the id of the bin, clip or sequence of that name."""
    action: str
    args: dict = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class WaitFor:
    """Background work waited out ("transcribing", "ingest", "renders", "generating",
    "assistant", "dialogue"): the wait is cut
    from the video, so the tutorial goes on as if it were quick; `say` is the caption
    shown over the cut. Run arguments "@media" (every clip's media key) and
    "@media:Name" (that clip's) name what such work is done to; "@track:A1" is a track of
    the record monitor's sequence, "@item:A1" its item under the record playhead."""
    work: str
    timeout: float = 900.0
    say: str = "A little later"


@dataclasses.dataclass
class Press:
    """A button pressed by its words, in the panel of that kind ("dialogue", "sync",
    "generate"), as a click: for a panel's buttons that have no command."""
    panel: str
    label: str


@dataclasses.dataclass
class Tick:
    """A tick box or toggle, by its words, in the panel of that kind, set on or off."""
    panel: str
    label: str
    on: bool = True


@dataclasses.dataclass
class Fill:
    """A field filled in the panel of that kind: the one whose label (the words left of
    it) or placeholder is `label`; Enter after it if `enter`."""
    panel: str
    label: str
    text: str
    enter: bool = False


@dataclasses.dataclass
class Pick:
    """A choice made in a drop-down list that is on the screen, by its words: the list
    clicked open, the choice clicked in it."""
    choice: str


@dataclasses.dataclass
class Click:
    """A click with the mouse at a place on the screen. `where` and `at` name the place:
    "record" or "source" with (x, y), parts of that monitor's picture; "title" with
    "inside" or "corner" (the title being edited on the record monitor); "timeline" with
    (track, frame, y) (an item's lane at a frame of the sequence, y a part of the lane's
    height); "panel:<kind>" with the words of a button, label or row in that panel, or
    (words, x, y) for a place in the widget beside a label, or ("#Class", n, x, y) for
    the n-th widget of a class; "divider" with (kind, pixels): the divider at the right of
    the panel of that kind, and so far right of it; "timeline" also with (track, frame, y,
    pixels) (so far right of the frame: one side of a cut) and ("level", track, frame) (the
    level line of the sound item there), ("cut", track, n, y, pixels) (the track's n-th
    cut, the start of its item n, and so far right of it) and ("item", track, n, y) (the
    middle of its item n); "header" with (track, "mute") (or "solo", "lock",
    "keys": a button in the track's header); "bin" with a clip's name (its frame or row in
    the open bin) or (name, "count") (a stack's count). `mods`: "ctrl", "alt", "shift".
    `menu`: the click opens a menu, walked by these entries' words, the last chosen (only
    pointed at, and the menu closed, when `point`)."""
    where: str
    at: object = (0.5, 0.5)
    mods: str = ""
    double: bool = False
    button: str = "left"
    caption: str = ""
    menu: tuple = ()
    point: bool = False


@dataclasses.dataclass
class Drag:
    """The mouse pressed at one place and let go at another (places as Click's; `to` in
    the same `where`), moving over `seconds`. `real`: by the window system's own mouse,
    for a drag the toolkit carries itself (a bin dragged onto a folder in the Bins panel)."""
    where: str
    at: object
    to: object
    mods: str = ""
    seconds: float = 1.2
    caption: str = ""
    real: bool = False


@dataclasses.dataclass
class Context:
    """A right-click at a place (as Click's), and its menu walked by its entries' words
    to the last, which is chosen; with no entries the menu is shown a moment and closed."""
    where: str
    at: object = (0.5, 0.5)
    path: tuple = ()
    hold: float = 1.0


@dataclasses.dataclass
class Row:
    """A row of a list or table in the panel of that kind clicked (double-clicked), by
    words it shows."""
    panel: str
    text: str
    double: bool = False


@dataclasses.dataclass
class Find:
    """Something in a panel scrolled into view and pointed at, by its words (a section's
    heading in the Inspector, which is clicked open if its section is folded)."""
    panel: str
    words: str


@dataclasses.dataclass
class With:
    """A step that opens a box that waits for its answer (a dialog), and what is done in
    it: Press, Tick, Fill, Pick and Row with the panel "dialog" work in the box."""
    step: object
    inner: tuple

    def __init__(self, step, *inner):
        self.step, self.inner = step, inner


@dataclasses.dataclass
class Answer:
    """The answer the next question editbrain asks is given (its choice's key: "services",
    "yes"), as a person clicking it; the caption shows it. Put it before the step that asks."""
    key: str
    caption: str = ""


@dataclasses.dataclass
class Track:
    """A track's box in the timeline clicked, turning it off (or on again): a source
    track's, in the column left of the headers, when `source` (whether a splice or an
    overwrite cuts that track of the clip in), else a record track's selector. By its
    name as the box shows it: "V1", "A1"."""
    name: str
    source: bool = False


@dataclasses.dataclass
class OpenBin:
    """A bin opened by its name (as a double-click in the Bins panel); Load then chooses
    from it."""
    name: str


@dataclasses.dataclass
class Engine:
    """An engine call made directly, where the shell's way asks with a chooser the runner
    can't fill (a folder for a media location): `caption` says what a person would choose."""
    call: str
    args: dict = dataclasses.field(default_factory=dict)
    caption: str = ""


@dataclasses.dataclass
class Say:
    """A sentence the narrator says, then what is done (in order), then `after` seconds
    of the picture alone."""
    text: str
    do: list = dataclasses.field(default_factory=list)
    after: float = 0.6

    def __init__(self, text, *do, after=0.6):
        self.text, self.do, self.after = text, list(do), after


@dataclasses.dataclass
class Type:
    """Text typed into what has the focus (a title being edited, a name), then Enter if
    `enter`."""
    text: str
    enter: bool = False


@dataclasses.dataclass
class Other:
    """Someone else in the project, on another machine (Sam, on edit-2: a second engine
    of the runner's, with settings of its own): "open" the project, make a "bin" (name,
    with `clips`, by name) or a "sequence" (name, cut from `clips`) and hold it, "let_go"
    of one, "give" what is asked for, "close" the project."""
    op: str
    name: str = ""
    clips: list = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class Scene:
    """In an explainer (KIND = "explainer": diagrams, no screen recorded): the diagram
    shown from here on, by its name in SCENES, with nothing of it brought in yet."""
    name: str


@dataclasses.dataclass
class Show:
    """In an explainer: parts of the scene's diagram brought in, by their ids."""
    ids: tuple

    def __init__(self, *ids):
        self.ids = ids


WORDS_PER_S = 2.6  # the narrator, f1, about 156 words a minute

# The cut a tutorial that plays its sequence starts from: the bridge scene's three lines,
# each whole, spliced as Basic edits makes them (110, 85 and 162 frames: cuts at 4.58 s and
# 8.13 s, 14.875 s long), so no line is heard cut off. media/bridge has these clips beside
# the scene's single shots (the shots' lines run across their cuts: any part of them heard
# is a line cut off).
LINE_CUT = [
    Load("Thom passions"), Seek(0), Key("i"), Seek(109 / 24), Key("o"), Key("v"),
    Load("Celia robot hand"), Seek(0), Key("i"), Seek(3.5), Key("o"), Key("v"),
    Load("Thom I was young"), Seek(0), Key("i"), Seek(6.7), Key("o"), Key("v"),
]

# The same for the tutorials whose footage is scene 16's dailies (MEDIA "scene16": whole
# takes, slate to cut, at 23.976 frames a second). Three lines of take 3, each whole, from
# the two close-ups: "No, I should go first. I'm the oldest." (38 frames), "Oh no, you're
# not playing that card again. Besides, she looked at me first." (80) and "You're out of
# your mind." (25): cuts at frames 38 and 118, 143 frames long. A Seek's seconds are
# frames over 24, whatever the footage's rate.
def take(clip, first, last):
    """`clip` marked from frame `first` to `last` of its take and spliced in."""
    return [Load(clip), Seek(first / 24), Key("i"), Seek(last / 24), Key("o"), Key("v")]


SCENE16_CUT = [*take("Cap CU 3", 956, 993), *take("Jacket CU 3", 1009, 1088), *take("Cap CU 3", 1074, 1098)]


def whole(clip, frames):
    """A clip of `frames` frames (24 fps) marked from its first frame to its last and spliced
    in: a splice wants an out, so a clip isn't cut in whole without its marks."""
    return [Load(clip), Seek(0), Key("i"), Seek((frames - 1) / 24), Key("o"), Key("v")]


# A tutorial about the picture, or one that needs media past each cut (a roll, a dissolve),
# cuts the single shots in picture only instead: Track("A1", source=True) once its first
# clip is loaded (PICTURE_ONLY), so no line is heard cut off.
PICTURE_ONLY = Track("A1", source=True)

# Scene 16's three shots in picture only, each with seconds of its take past its marks
# (cuts at frames 61 and 122, about 2.5 s and 5.1 s): what Trimming and Transitions start
# from. The dailies' sound is on two tracks, so both source boxes are turned off.
SCENE16_SHOTS = [
    Load("Cap CU 3"), Track("A1", source=True), Track("A2", source=True), Seek(960 / 24), Key("i"), Seek(1020 / 24), Key("o"), Key("v"),
    *take("Wide 2", 2420, 2480), *take("Jacket CU 3", 1010, 1075),
]
SCENE16 = {"name": "Scene 16", "size": (1920, 1080), "rate": (24000, 1001)}


def said(t):
    """A tutorial's lines (an explainer's Scene markers between them left out)."""
    return [ln for ln in t.LINES if isinstance(ln, Say)]


def estimate(t):
    """About how long a tutorial runs, in seconds: its lines said, then what each does."""
    secs = 0.0
    for ln in said(t):
        secs += len(ln.text.split()) / WORDS_PER_S + 0.25 + ln.after
        for s in ln.do:
            secs += {Key: 0.35, Load: 1.0, Focus: 0.3, Seek: 0.4, Type: 0.05 * len(getattr(s, "text", "")) + 0.4,
                     Run: 0.6, Other: 1.0, OpenBin: 1.0, Engine: 0.8, WaitFor: 2.0, Choose: 0.8, Track: 0.6, Press: 0.8, Tick: 0.6, Fill: 1.0, Pick: 1.6, Click: 0.9, Drag: 1.0, Context: 2.0, Row: 0.9, With: 1.0, Find: 0.8}.get(type(s), 0.0) + (0.0 if isinstance(s, Seek) else getattr(s, "seconds", 0.0))
    return secs


def all_tutorials():
    """Every tutorial module here, by name, in the order of their ORDER."""
    out = {}
    for m in pkgutil.iter_modules(__path__):
        if not m.name.startswith("_"):
            mod = importlib.import_module(f"{__name__}.{m.name}")
            if hasattr(mod, "LINES"):  # a tutorial (not a helper such as diagrams)
                out[m.name] = mod
    return dict(sorted(out.items(), key=lambda kv: getattr(kv[1], "ORDER", 99)))
