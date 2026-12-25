"""Workspace (docs/second-shells.md): Classic's panels and layout in a lighter frame.

Each group of panels is a tile on a dark ground, with room between tiles; a panel's tabs
are round at both top corners with no outlines, the one showing joined to its panel by
its fill, and the focused panel's tab carries the focus color along its top. A window's
pages are buttons of their own, the one showing filled: switching page is switching
workspace. Everything else is Classic's: the same panels, layout, tool strip, keys and
menus, so a layout moves between the two as it is.
"""

from editbrain import text as TX

from .. import Face, register
from ... import theme as T

# Its look: theme.FACE_LOOKS["workspace"], laid over the theme chosen in Settings.
LOOK = T.FACE_LOOKS["workspace"]


@register
class Workspace(Face):
    name, title = "workspace", TX.tr_later("Workspace")
    theme = LOOK
