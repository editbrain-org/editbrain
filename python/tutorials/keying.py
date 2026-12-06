"""Keying: a chroma key on a green screen shot, its matte, despill, a garbage matte
(docs/tutorials.md; help: panel/keyer).

The footage, in ~/editbrain-tutorials/media/greenscreen/ (to find: a CC-BY or public
domain green screen shot):

- "Green screen": a person in front of a green screen, 5 to 8 s, 24 fps, 1920x1080 (or
  1920x800), the screen lit a little unevenly (so Tolerance and the matte have something
  to show), some hair or a moving hand at the edge (soft edges), green spill on the
  shoulders (for Despill), and a light stand or the screen's edge in a corner of the
  frame (for the garbage matte to take away).
"""

from . import Focus, Key, Load, Run, Say, Seek, Wait

ORDER = 13
TITLE = "Keying"
HELP = "panel/keyer"
MEDIA = "greenscreen"
BIN = "Green screen"
SEQUENCE = {"name": "Keying", "size": (1920, 1080), "rate": (24, 1)}

# The shot cut in whole, the record monitor parked on it.
SETUP = [Load("Green screen"), Key("v"), Focus("record"), Seek(2.0)]

NEEDS = """Footage: a green screen shot (MEDIA "greenscreen", clip "Green screen": see the
module's docstring). Over black: the runner can't put the shot on V2 over a background
(the source's patch to a new track takes a track id, not a name), so what the key takes
away shows black.

Pick (the eyedropper) and the Tolerance and Softness sliders need the mouse on the record
monitor and on the panel: they are said, not shown."""

LINES = [
    Say("A key takes part of the picture away, by its color, its brightness, or how it differs from a clean plate. "
        "Here, a green screen."),
    Say("Park the record monitor on the shot, and open the Keyer, from Sequence, Picture, Key.",
        Focus("record"), Seek(2.0), Run("keyer.window"), after=1.0),
    Say("Add a chroma key. Its color is picked from the picture's edges by itself, and a despill comes with it.",
        Run("keyer.add_chroma"), after=1.5),
    Say("In the header, Matte shows the item's matte in black and white. What the key keeps is white.",
        Run("keyer.view_matte"), after=1.5),
    Say("Tolerance says how far from the key color a pixel can be and still go. Softness, how wide the edge between "
        "gone and kept is, so hair and motion blur stay soft."),
    Say("Over shows what the key takes away, tinted red.", Run("keyer.view_matte_overlay"), after=1.5),
    Say("If a shade of the screen is left, press Pick, and click the screen on the record monitor, or drag a box over it."),
    Say("Back to the picture as it lands.", Run("keyer.view_composite"), after=1.0),
    Say("Despill takes the screen's color out of the edges, and the spill on the subject. Here it is off.",
        Run("keyer.despill"), after=1.5),
    Say("And on again.", Run("keyer.despill"), after=1.5),
    Say("Lights and stands outside the screen don't key. Add a garbage matte: a rectangle the key is kept inside.",
        Run("keyer.add_garbage"), after=1.5),
    Say("It opens the mask tools on the record monitor, to place it round the subject."),
    Say("On, across the top, turns the key off to compare, and on again.",
        Run("keyer.toggle"), Wait(1.5), Run("keyer.toggle"), after=1.0),
    Say("Play it with the space bar.", Key("space"), Wait(5.0), Key("space"), after=0.5),
    Say("Each setting has its keyframe buttons, so a key can change over the shot."),
]
