"""Stacks: takes kept together in a bin, added to, stepped through, opened, unstacked
(help: panel/bin)."""

from . import Choose, Click, Context, Drag, Focus, Key, OpenBin, Run, Say, Type, Wait

ORDER = 1.6
TITLE = "Stacks"
HELP = "panel/bin"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies (CC BY-NC-SA 3.0, Riot Cinema Collective)
BIN = "Scene 16"
SEQUENCE = None
# The bin as frames, wide enough for a few across, in a grid.
SETUP = [OpenBin("Scene 16"), Run("bin.show_frames"), Drag("divider", ("bin", 0), ("bin", 620)), Focus("bin"), Key("ctrl+a"), Run("bin.arrange_grid")]

LINES = [
    Say("A stack keeps takes together: several frames in a bin, shown as one."),
    Say("Choose the takes to stack, and press Control G.",
        Focus("bin"), Choose("Wide 1", "Wide 2"), Key("ctrl+g"), after=1.0),
    Say("A stack has rounded corners and an outline, and the count on it says how many takes it holds."),
    Say("To add a take to a stack, drop its frame on the stack.", Drag("bin", "Wide 3", "Wide 1"), after=0.8),
    Say("Or choose the stack and the take, and press Control G again. The take goes under the stack's top frame.",
        Choose("Wide 1", "Wide 4"), Key("ctrl+g"), after=1.0),
    Say("Several takes stack at once the same way: choose them all, and press Control G.",
        Choose("Jacket CU 1", "Jacket CU 2", "Jacket CU 3"), Key("ctrl+g"), after=1.0),
    Say("Alt right arrow loads the stack's next take into the source monitor, without opening the stack.",
        Choose("Wide 1"), Key("alt+arrowright"), Wait(1.0), Key("alt+arrowright"), after=0.8),
    Say("Alt left arrow goes back a take.", Key("alt+arrowleft"), after=0.8),
    Say("Click the count to open the stack and see every take in it.", Click("bin", ("Wide 1", "count")), after=1.0),
    Say("The top frame is the one the stack shows. Put on top, in a take's right-click under Stack, makes that take the top.",
        Context("bin", "Wide 2", ("Stack", "Put on top")), after=0.8),
    Say("F2 on a closed stack names the stack itself.", Key("escape"), Choose("Wide 2"), Key("f2"), Type("Wide shot", enter=True), after=0.8),
    Say("And Control Shift G unstacks it, every take back on its own.", Choose("Wide 2"), Key("ctrl+shift+g"), after=1.0),
    Say("Sequences stack too. Duplicate makes a new version of a sequence, and a stack keeps the versions together."),
]
