"""Layouts and keys: the tool strip, a panel maximized, a layout saved and used again, a
key changed in the keymap and put back (docs/tutorials.md; help: task/layouts-and-keys)."""

from . import Focus, Key, Run, SCENE16, Say, Seek, take

ORDER = 22
TITLE = "Layouts and keys"
HELP = "task/layouts-and-keys"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = SCENE16

# A shot in the sequence, for the changed key to cut.
SETUP = [*take("Wide 2", 2420, 2540)]
NEEDS = [
    "Dragging a panel's tab, a divider or a strip button isn't shown (the runner has no mouse drags yet): said only.",
    "The tool strip's buttons are clicked by running their commands (the caption names the tool); the chevron likewise.",
    "The key is changed with Set the keymap's changes, as the Keyboard panel does when a command is dropped on a key "
    "(no drag, no double-click on a row yet); the Keyboard panel is shown while it changes.",
    "The tutorial engine's keymap is put back at the end (Default keymap); a run stopped part way leaves E on Add edit "
    "in ~/editbrain-tutorials/config until Default keymap is run.",
    "The layout Roomy is kept in the tutorial engine's settings (saved again, the same, each run).",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll arrange the window your way, and change a key."),
    Say("Every panel can go anywhere. Drag a panel's tab onto a tab group, onto a window's page tabs, or off every window, "
        "into a window of its own."),
    Say("Down the window's left is the tool strip. Click a tool, and it shows over the bin area, in the same place, so nothing else moves.",
        Run("inspector.window"), after=1.2),
    Say("A tool's own key shows it there too. Control Shift A shows the Mixer.", Key("ctrl+shift+a"), after=1.2),
    Say("Click Bins at the top of the strip, and the bins come back.", Run("shell.show_bins"), after=1.0),
    Say("To make room, close the strip with the chevron at its top. It shrinks to the chevron, with Tools written down under it.",
        Run("shell.tool_strip"), after=1.2),
    Say("Window, Layouts, Save layout as, keeps the panels as a named layout.",
        Run("shell.save_layout_as", {"name": "Roomy"}), after=0.8),
    Say("The chevron opens the strip again.", Run("shell.tool_strip"), after=1.0),
    Say("Window, Layouts, Saved layouts, brings one back, just as it was saved.", Run("shell.use_layout", {"name": "Roomy"}), after=1.2),
    Say("To give one panel the whole window, maximize it: press the back quote key with the mouse over it, or double-click its tab.",
        Run("shell.expand_panel", {"panel": "timeline"}), after=1.5),
    Say("Press it again, and everything is back as it was.", Run("shell.expand_panel"), after=1.0),
    Say("Window, Keymaps, Keymap editor, opens the Keyboard panel.", Run("shell.keyboard"), after=1.2),
    Say("Drag a command onto a key to put it there, or double-click a row of the list and press the new key. "
        "Here, E, which marks in as I does, is given Add edit instead.",
        Run("shell.set_keymap", {"changes": {"anywhere": {"e": "editbrain.add_edit"}}}), after=1.2),
    Say("Now E adds an edit at the playhead.", Focus("record"), Seek(2.0), Key("e", "Add edit"), after=1.2),
    Say("Window, Keymaps, Save keymap as, keeps your keys under a name, to use again.",
        Run("shell.save_keymap_as", {"name": "My keys"}), after=0.8),
    Say("Default keymap puts every key back as it started. That's layouts and keys.", Run("shell.default_keymap"), after=1.0),
]
