"""Masks: a rectangle added from the Inspector's Mask section, the matte views, its feather,
auto-key and onion for keying it over time, then an automatic mask (docs/tutorials.md;
help: task/masks)."""

from . import Click, Drag, Find, Focus, Key, Run, SCENE16, Say, Seek, Wait, WaitFor, take

ORDER = 12
TITLE = "Masks"
HELP = "task/masks"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16
F = 1 / 24  # a frame, as a Seek's seconds

# The cap's close-up (to frame 38), then five seconds of the wide shot (38 to 158), the
# shot masked: the woman stands in its middle.
SETUP = [*take("Cap CU 3", 956, 993), *take("Wide 2", 2420, 2540), Run("timeline.zoom_fit")]
WOMAN, HEAD = (0.55, 0.8), (0.56, 0.45)  # her blouse and her face, as parts of the wide shot's picture

NEEDS = [
    "Automatic masks set up on the recording machine (Settings ▸ Generative AI), and its graphics card free.",
]

LINES = [
    Say("In this tutorial you'll mask a shot: a rectangle, its feather, keyed over time, and an automatic mask."),
    Say("A mask keeps part of a picture item and drops the rest."),
    Say("Park the record monitor on the shot, and open the Inspector with Control Shift I. Its Mask section holds the mask.",
        Focus("record"), Seek(60 * F), Key("ctrl+shift+i"), Find("inspector", "Mask"), after=1.0),
    Say("Add gives you a rectangle, half the picture, in the middle.", Run("inspector.add_mask_rectangle"), after=1.2),
    Say("On the record monitor, its outline is blue, and its feather's edges fainter. The mask tools are in the monitor's header."),
    Say("Matte view shows the mask in black and white, what it keeps white. Over tints what it takes away red.",
        Run("mask.view_matte"), Run("mask.view_matte_overlay"), after=1.2),
    Say("Its edge fades over its feather. With the Feather tool, drag from an edge outwards to widen it.",
        Run("mask.tool_feather"), Drag("record", (0.75, 0.5), (0.84, 0.5)), after=1.0),
    Say("To key it over time, turn on Auto-key. A change at the playhead keys what it moves there.",
        Run("mask.tool_select"), Run("mask.auto_key", {"on": True})),
    Say("Go to another frame and move the shape, and it moves between its keys. Onion draws it at the keys either side.",
        Seek(130 * F), Drag("record", (0.5, 0.5), (0.4, 0.5)), Run("mask.onion", {"on": True}), after=1.0),
    Say("The section's reset takes the whole mask off.", Run("inspector.reset_mask")),
    Say("An automatic mask is made by a model from your clicks. It runs on this machine, and nothing is sent anywhere.", Seek(60 * F)),
    Say("Choose Add, Automatic mask, and click the object on the record monitor. Its matte on that frame comes at once.",
        Run("inspector.add_mask_auto"), Click("record", WOMAN), Wait(1.0), Click("record", HEAD), after=2.0),
    Say("Use Over in the matte view to see what it keeps. Alt-click what isn't it.", Run("mask.view_matte_overlay"), after=1.0),
    Say("Choose Item, and press Propagate. It follows the object through the item's frames, in the background.",
        Run("mask.propagate", {"range": "item"}), WaitFor("passes", say="Once it has followed her")),
    Say("Play it, and the mask stays on her.", Seek(40 * F), Key("space"), Wait(3.5), Key("space")),
    Say("Refine it in the Inspector: grow or shrink it, soften its edge, and steady it where the edge flickers."),
    Say("That's masks."),
]
