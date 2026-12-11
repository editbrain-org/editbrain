"""The theme: the interface's colors, fonts and sizes by name, and nothing else.

The shell builds Qt's palette and style sheet from these values, and every panel draws
with them (ctx.theme), so a theme changes all panels alike, a third party's too, and
cannot break a layout. A theme names only the values it changes; the rest are the
built-in "dark" theme's.

    {"name": "warm", "colors": {"window": "#201c18", "focus": "#d89a5a"}, "sizes": {"divider": 6}}

The "shell.theme" preference picks it: the name of a file in ~/.config/editbrain/themes
(<name>.json), or a theme object itself; none or "dark" is the built-in one. A theme
file edited while the shell runs is used at once.
"""

import json
import os

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import runtime

COLORS = {
    "window": ("#141518", "behind everything"),
    "base": ("#1b1c20", "lists, fields and other places for content"),
    "base_alt": ("#1f2025", "every other row of a list (a bin's list view, say)"),
    "button": ("#222328", "buttons"),
    "button_edge": ("#3a3c43", "a button's outline"),
    "text": ("#d3d4d8", "text"),
    "text_dim": ("#979aa3", "text that matters less, and things not set"),
    "text_bright": ("#f2f3f5", "text that matters most"),
    "highlight": ("#343945", "what is selected"),
    "edge": ("#101113", "the lines between things"),
    "bar": ("#1b1c20", "the strips behind tabs, the status bar and readouts"),
    "tab": ("#141518", "a panel's tab"),
    "tab_text": ("#979aa3", "a panel's tab's title"),
    "tab_selected": ("#222328", "the panel's tab showing"),
    "tab_selected_text": ("#f2f3f5", "its title"),
    "tab_hover": ("#1f2025", "a tab under the mouse"),
    "page": ("#17181a", "a page's tab"),
    "page_text": ("#8a8a90", "a page's title"),
    "page_selected": ("#2c2c33", "the page showing"),
    "page_selected_text": ("#f2f2f4", "its title"),
    "page_hover": ("#212126", "a page tab under the mouse"),
    "menu_bar": ("#17181a", "the menu bar"),
    "focus": ("#e8e9ec", "the focused panel's tab and the page showing"),
    "link": ("#f29a74", "a link, as in Help's pages"),
    "divider": ("#101113", "a divider between panels"),
    "divider_hover": ("#5a5a62", "a divider under the mouse"),
    "drop": ("#e8743d", "where a dragged panel will land"),
    "track": ("#17181a", "behind a monitor's position bar"),
    "track_line": ("#34343a", "the bar's length"),
    "playhead": ("#e64b3d", "the playhead"),
    "marks": ("#5a9ad8", "the stretch between the in and out marks"),
    "mark_in": ("#5a9ad8", "the in mark: its line and arrow"),
    "mark_out": ("#5a9ad8", "the out mark: its line and arrow"),
    "thread": ("#ffb86b", "Flow's thread: the cut's order through its cards, and the part of a clip a card uses"),
    "playing": ("#5fd47e", "Flow: the ring round the card the record monitor's playhead is in"),
    "progress": ("#5a9ad8", "the dial at the foot of the tool strip, filling as background work goes (bins read, proxies made)"),
    "marks_text": ("#7ab4ea", "the in and out timecode"),
    "lane": ("#1f1f24", "a timeline track's lane"),
    "lane_edge": ("#17181a", "the line between lanes"),
    "header": ("#26262c", "a timeline track's header"),
    "header_text": ("#c8c8cc", "a track's name in its header"),
    "ruler": ("#212126", "the timeline's timecode ruler"),
    "ruler_text": ("#9a9aa0", "the ruler's timecode and ticks"),
    "clip_video": ("#4e7395", "a picture item in the timeline"),
    "clip_audio": ("#3f7a5a", "a sound item"),
    "clip_caption": ("#2f6268", "a caption cue (its own color: not taken for a clip or a title)"),
    "sub_master": ("#8a5a2b", "a sub-master in the timeline (its own color: one clip standing for the layers under it)"),
    "sub_master_edge": ("#e0b070", "a sub-master's outline: whole when current, broken when out of date"),
    "clip_text": ("#e8e8e8", "an item's name"),
    "waveform": ("#b8e0c0", "a sound item's waveform"),
    "level": ("#ff8c3a", "a sound item's level line"),
    "pan": ("#c88cf0", "a sound item's pan mark and its pan written, at its bottom right"),
    "meter": ("#4cc06a", "a sound meter, up to -6 dBFS"),
    "meter_warn": ("#e0c040", "from -6 to -1 dBFS"),
    "meter_over": ("#e05040", "above -1 dBFS, and a peak held there"),
    "selected": ("#ededf0", "a selected item's outline"),
    "yours": ("#5fd47e", "green: a bin or sequence you hold, yours to change"),
    "yours_back": ("#1f3a28", "behind a bin or sequence you hold"),
    "locked": ("#ff6b6f", "red: a bin or sequence someone else holds (and only that)"),
    "locked_back": ("#3a1f22", "behind a bin or sequence someone else holds"),
    "stack": ("#5ec8b8", "a stack's outline in a bin, and the frames showing behind it"),
    "snap": ("#7ae0ff", "the line that flashes where a snap took hold"),
    "header_on": ("#363a48", "a track header with its selector on"),
    "mute": ("#c05a50", "a track's M button, muted"),
    "solo": ("#d0b040", "a track's S button, soloed"),
    "source_on": ("#6a5a32", "a source track turned on, beside the record track it is patched to"),
    "clip_edge": ("#0e0e10", "an item's outline"),
    "transition": ("#c8a8e8", "a transition's band across its cut"),
    "transition_text": ("#1a1a1a", "a transition's name on its band"),
    "error": ("#e06060", "a panel's error"),
    "key": ("#28282e", "a key on the Keyboard panel's picture, with nothing on it"),
    "key_transport": ("#3e6650", "a key that plays, stops or moves the playhead"),
    "key_marks": ("#3e5a80", "a key that marks or goes to marks and edits"),
    "key_editing": ("#7a4a3e", "a key that edits: splice, overwrite, lift, undo"),
    "key_bins": ("#6a5e30", "a key for bins and clips"),
    "key_timeline": ("#58467a", "a key for the timeline"),
    "key_shell": ("#3e5a5e", "a key for windows, layouts and the palette"),
    "key_other": ("#44444c", "a key for anything else"),
    "icon": ("#c8c8cc", "a button's icon"),
    "splice": ("#e0c040", "splice-in, in its icon"),
    "overwrite": ("#e05040", "overwrite, in its icon"),
    "trim": ("#f0d080", "trims and edit points, in their icons"),
    "marker": ("#4cc06a", "a marker, in its icon"),
    "source_monitor": ("#e0a040", "the source monitor's color: its letter on a bar, its outline while active, the monitor buttons' outlines then"),
    "record_monitor": ("#5a9ad8", "the record monitor's color: its letter on a bar, its outline while active, the monitor buttons' outlines then"),
    "monitor_outline": ("#2e2e34", "the outline of a monitor that is not active"),
    "proxy_warning": ("#c8783c", "under a monitor, a proxy size picked but not made (\"1/8 not made\")"),
    "button_on": ("#363941", "a button that is on (Snapping, Follow on, Cadence)"),
    "compare_removed": ("#e05040", "on the Compare page, a shot taken out, and the frames a trim took off (striped)"),
    "compare_added": ("#4cc06a", "a shot put in, and the frames a trim added (striped)"),
    "compare_moved": ("#e0a040", "a shot moved"),
    "compare_trimmed": ("#5a9ad8", "a shot trimmed"),
    "compare_replaced": ("#b47ad8", "a shot put in another's place"),
    "compare_changed": ("#d8c850", "a shot changed in place: its sound, transition, slip, color or effects"),
    "compare_conflict": ("#ff70c0", "three-way, the dashed outline of a change both versions made to the same piece"),
    "word_suspect": ("#e0a040", "in the Transcript panel, a word Find suspect words points out (underlined)"),
    "word_fixed": ("#5ec8b8", "in the Transcript panel, a word typed over"),
    "word_playing": ("#f0d080", "in the Transcript panel, the word the monitor is playing (underlined)"),
    "word_found": ("#4a3a24", "in the Transcript panel, behind the words the search box finds"),
    "speaker_1": ("#6cb4ee", "in the Transcript panel, the first speaker's name at each turn (the others by the next colors, in the order they speak)"),
    "speaker_2": ("#f0a05a", "the second speaker's"),
    "speaker_3": ("#8ed37a", "the third speaker's"),
    "speaker_4": ("#d88ad8", "the fourth speaker's"),
    "speaker_5": ("#e8d36a", "the fifth speaker's"),
    "speaker_6": ("#6ad8c8", "the sixth speaker's (a seventh takes the first color again)"),
    "paint_colour": ("#e8a35a", "in the timeline's paint drawer, a Color stroke's bar"),
    "paint_clone": ("#7ab4ea", "a Clone stroke's"),
    "paint_blur": ("#8fc8c0", "a Blur stroke's"),
    "paint_smear": ("#d8b070", "a Smear stroke's"),
    "paint_heal": ("#9ad48a", "a Heal stroke's"),
    "paint_matte": ("#c79bea", "a Matte stroke's"),
    "paint_erase": ("#b0b2b8", "an Erase stroke's"),
    "paint_group": ("#c9a24a", "a stroke group's bracket and name in the paint drawer"),
    # The redesign's roles (docs/design-guide.md): chrome is gray, color means something.
    "surface": ("#1b1c20", "a panel's body"),
    "raised": ("#222328", "a control standing on it: a button, a card"),
    "sunken": ("#101113", "a well: a field, a picture's surround"),
    "line": ("#2a2c31", "a line between parts of a panel"),
    "line_strong": ("#3a3c43", "a control's outline"),
    "on": ("#363941", "a control switched on: its fill (a light line under it says on)"),
    "primary": ("#e6e7ea", "the one main button of a form, card or dialog: its fill"),
    "primary_text": ("#141518", "its text"),
    "danger": ("#ff8f80", "an action that deletes or can't be undone: its text"),
    "warn": ("#e8b24a", "a warning: a banner's stripe, a note"),
    "ok": ("#5fd47e", "done, well: a banner's stripe, a note"),
    "info": ("#7ab4ea", "for information: a banner's stripe, a note"),
    "in_use": ("#5a9ad8", "a section header's dot: something in the section is set (seen while it is folded)"),
}
SPEAKER_COLOURS = 6  # speaker_1 to speaker_6
FONTS = {
    "ui": (("Inter", 0), "the interface's text (size 0: the desktop's; Inter ships with editbrain, so every system looks alike)"),
    "mono": (("JetBrains Mono", 9), "timecode and code"),
    "small": (("", 0), "small text: what matters less (size 0: 85% of the interface's)"),
    "label": (("", 0), "a section's label, upper case and semibold (size 0: 80% of the interface's)"),
    "heading": (("", 0), "a heading (size 0: 125% of the interface's, semibold)"),
}
# Fonts made from the interface's when a theme gives them no size of their own: (scale, weight, upper case).
DERIVED = {"small": (0.85, None, False), "label": (0.8, QtGui.QFont.Weight.DemiBold, True), "heading": (1.25, QtGui.QFont.Weight.DemiBold, False)}
FONT_FILES = {"Inter": "Inter.ttf", "Inter Italic": "Inter-Italic.ttf", "JetBrains Mono": "JetBrainsMono.ttf"}  # shipped (OFL), in crates/titler/fonts
SIZES = {
    "divider": (4, "a divider's thickness, in pixels"),
    "tab_radius": (6, "the corner of a panel's tab"),
    "page_radius": (8, "the corner of a page's tab"),
    "tab_corners": (1, "a panel's tab's round corners: 1 its top right (a folder's tab), 2 both at its top"),
    "tab_outline": (1, "a line round a panel's tab and under those not showing: 1 drawn, 0 none (the tab joined to its panel by its fill)"),
    "page_pill": (0, "a page's tab: 0 a tab over the window's panels, 1 a button on its own, round at both ends"),
    "drop_guides": (0, "while a panel is dragged: 0 where it lands is tinted; 1 also buttons to drop it on, in the middle of the panel under it and along the page's edges"),
    "bar_height": (32, "a monitor's position bar, where the playhead is dragged and the marks show"),
    "readout_height": (20, "the timecode under it"),
    # The redesign's tokens (docs/design-guide.md): every size a panel uses comes from here.
    "space_1": (2, "the least space: between a control and its own label"),
    "space_2": (4, "between controls in a group"),
    "space_3": (8, "between groups, and a panel's inner margin"),
    "space_4": (12, "between sections"),
    "space_5": (16, "around a dialog's content"),
    "control_h": (24, "a button's, field's or other control's height"),
    "icon_button": (26, "an icon button's side"),
    "icon": (16, "an icon's side"),
    "header_h": (30, "a panel header's height: its tabs, context and view controls"),
    "row_h": (24, "a row's height in a list or a section"),
    "radius_s": (3, "a small corner: fields, chips"),
    "radius_m": (5, "a button's corner"),
    "radius_l": (8, "a card's or dialog's corner"),
    "clip_radius": (0, "the ends of a clip in the timeline: 0 square, more for round ends that make each cut stand out"),
}
# The shell's faces' own looks (docs/second-shells.md), laid over the theme chosen:
# each a theme's changes, by face.
FACE_LOOKS = {
    "workspace": {  # panels as tiles on a dark ground, round-topped tabs with no outlines, pages as buttons
        "sizes": {"divider": 8, "tab_radius": 8, "page_radius": 13, "tab_corners": 2, "tab_outline": 0, "page_pill": 1, "drop_guides": 1,
                  "radius_m": 6, "radius_l": 10},
        "colors": {"window": "#1c1d23", "base": "#1c1d23", "base_alt": "#202128", "button": "#22242b", "button_edge": "#30323b",
                   "bar": "#0d0e11", "menu_bar": "#0d0e11", "edge": "#0d0e11", "tab": "#0d0e11", "tab_hover": "#15161b",
                   "tab_selected": "#1c1d23", "tab_text": "#8a8fa3", "focus": "#4f8cff", "divider": "#0d0e11",
                   "divider_hover": "#2c2f39", "page": "#0d0e11", "page_hover": "#1c1e25", "page_selected": "#4f8cff",
                   "page_text": "#8a8fa3", "page_selected_text": "#ffffff", "drop": "#4f8cff", "header": "#22242b", "lane": "#191a20", "lane_edge": "#141519"},
    },
    "modern": {  # rounder corners everywhere, round ends on clips, panels as tiles on a darker ground
        "sizes": {"radius_s": 5, "radius_m": 8, "radius_l": 12, "tab_radius": 10, "page_radius": 12, "clip_radius": 7, "divider": 6},
        "colors": {"window": "#16171c", "base": "#16171c", "base_alt": "#191a20", "button": "#1c1d23", "button_edge": "#2b2c35", "bar": "#16171c", "menu_bar": "#0b0c0f", "tab": "#16171c", "tab_selected": "#1c1d23", "divider": "#0b0c0f", "edge": "#0b0c0f", "page": "#0b0c0f", "page_selected": "#1c1d23", "header": "#1c1d23", "lane": "#121318", "lane_edge": "#0e0f13"},
    },
}

THEME, THEMES_DIR = "shell.theme", "themes"


_FONTS_LOADED = []


_HAS_FAMILY = {}


def has_family(family):
    """Whether a font family is on the machine (or shipped), asked of Qt once a family:
    the list is long and fonts are asked for many times a refresh."""
    if family not in _HAS_FAMILY:
        _HAS_FAMILY[family] = family in QtGui.QFontDatabase.families()
    return _HAS_FAMILY[family]


def load_fonts():
    """The fonts editbrain ships (FONT_FILES) put in the application's font database, once."""
    if _FONTS_LOADED or QtGui.QGuiApplication.instance() is None:
        return
    _FONTS_LOADED.append(True)
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(here, "fonts"), os.path.join(here, "..", "..", "crates", "titler", "fonts")):
        for fam, file in FONT_FILES.items():
            path = os.path.join(d, file)
            if os.path.exists(path) and fam not in QtGui.QFontDatabase.families():
                QtGui.QFontDatabase.addApplicationFont(path)
    _HAS_FAMILY.clear()


def themes_dir():
    base = runtime.config_home()
    return os.path.join(base, "editbrain", THEMES_DIR)


def check(theme):
    """What is wrong with a theme, or None."""
    if not isinstance(theme, dict):
        return "a theme is an object of colors, fonts and sizes"
    for k in theme:
        if k not in ("name", "colors", "fonts", "sizes"):
            return f"a theme has name, colors, fonts and sizes, not {k!r}"
    for name, v in (theme.get("colors") or {}).items():
        if name not in COLORS:
            return f"no color {name!r}; the colors are {', '.join(COLORS)}"
        if not isinstance(v, str) or not QtGui.QColor.isValidColorName(v):
            return f"color {name}: {v!r} is not a color"
    for name, v in (theme.get("fonts") or {}).items():
        if name not in FONTS:
            return f"no font {name!r}; the fonts are {', '.join(FONTS)}"
        if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and isinstance(v[1], (int, float)) and v[1] >= 0):
            return f"font {name}: [family, size in points], not {v!r}"
    for name, v in (theme.get("sizes") or {}).items():
        if name not in SIZES:
            return f"no size {name!r}; the sizes are {', '.join(SIZES)}"
        if not isinstance(v, (int, float)) or not 0 <= v <= 200:
            return f"size {name}: {v!r} is not 0 to 200 pixels"
    return None


class Theme:
    """A theme's every value: what it names, else the built-in one's."""

    def __init__(self, theme=None, source="dark"):
        theme = theme or {}
        self.source = source  # where it came from: "dark", a file, or "preference"
        self.name = theme.get("name", "dark")
        self.colors = {k: v for k, (v, _) in COLORS.items()} | (theme.get("colors") or {})
        self.fonts = {k: list(v) for k, (v, _) in FONTS.items()} | (theme.get("fonts") or {})
        self.sizes = {k: v for k, (v, _) in SIZES.items()} | (theme.get("sizes") or {})

    def color(self, name, alpha=None):
        """A named color. One not known (a panel file reloaded while the shell runs,
        newer than the theme it started with) is the text color, so drawing goes on."""
        c = QtGui.QColor(self.colors.get(name) or self.colors["text"])
        if alpha is not None:
            c.setAlpha(alpha)
        return c

    def font(self, name):
        """A named font. "small", "label" and "heading" with no size of their own are the
        interface's, scaled (DERIVED); a family not on the machine falls back to the
        desktop's."""
        family, size = self.fonts[name]
        if name in DERIVED and not size:
            base = self.font("ui")
            scale, weight, upper = DERIVED[name]
            f = QtGui.QFont(base)
            if family:
                f.setFamily(family)
            f.setPointSizeF(max(5.0, base.pointSizeF() * scale))
            if weight is not None:
                f.setWeight(weight)
            if upper:
                f.setCapitalization(QtGui.QFont.Capitalization.AllUppercase)
                f.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, 106)
            return f
        load_fonts()
        f = QtGui.QFont(family) if family and has_family(family) else QtGui.QFont()
        if name == "mono":
            f.setStyleHint(QtGui.QFont.StyleHint.Monospace)
            if not (family and has_family(family)):
                f.setFamily("monospace")
        if size:
            f.setPointSizeF(size)
        elif name == "ui":
            f.setPointSizeF(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.GeneralFont).pointSizeF())
        return f

    def size(self, name):
        return self.sizes[name]

    def palette(self):
        p = QtGui.QPalette()
        R = QtGui.QPalette.ColorRole
        # Every role, not some: one left out is Qt's light default (links in pure blue, a
        # list's every other row near white) on a dark theme.
        for role, name in ((R.Window, "window"), (R.Base, "base"), (R.AlternateBase, "base_alt"), (R.Button, "button"),
                           (R.Text, "text"), (R.WindowText, "text"), (R.ButtonText, "text"), (R.BrightText, "text_bright"),
                           (R.Highlight, "highlight"), (R.HighlightedText, "text_bright"), (R.Link, "link"),
                           (R.LinkVisited, "link"), (R.PlaceholderText, "text_dim"), (R.ToolTipBase, "bar"),
                           (R.ToolTipText, "text_bright"), (R.Light, "tab_selected"), (R.Midlight, "tab_hover"),
                           (R.Mid, "button_edge"), (R.Dark, "page"), (R.Shadow, "edge")):
            p.setColor(role, self.color(name))
        G = QtGui.QPalette.ColorGroup.Disabled
        for role in (R.Text, R.WindowText, R.ButtonText):
            p.setColor(G, role, self.color("text_dim"))
        return p

    def apply(self, app):
        """Use it in the application: the palette, the font, and the shell's own
        drawing of tabs, dividers and bars (ThemeStyle), which reads the values as it
        draws. No style sheet: a change of one restyles every widget there is (a third
        of a second), where this is a palette and a repaint."""
        style = app.style()
        if not isinstance(style, ThemeStyle):
            style = ThemeStyle(self)
            app.setStyle(style)
        style.theme = self
        load_fonts()
        palette, font = self.palette(), self.font("ui")
        if app.palette() != palette:
            app.setPalette(palette)
        if app.font() != font:
            app.setFont(font)
        for w in app.allWidgets():
            if isinstance(w, QtWidgets.QMenuBar):
                style.polish(w)
        for w in app.topLevelWidgets():
            w.update()


class ThemeStyle(QtWidgets.QProxyStyle):
    """Fusion, with the shell's tabs, page tabs, dividers, menu bar and status bar drawn
    in the theme's colors and sizes. A tab bar named "pages" is a window's page tabs;
    one whose "focused" property is true holds the focused panel."""

    def __init__(self, theme):
        super().__init__(QtWidgets.QStyleFactory.create("Fusion"))
        self.theme = theme

    def polish(self, w):
        if isinstance(w, QtWidgets.QMenuBar):  # it fills its background (and the gaps) with this
            pal = w.palette()
            pal.setColor(QtGui.QPalette.ColorRole.Window, self.theme.color("menu_bar"))
            w.setPalette(pal)
            return None
        if not isinstance(w, (QtWidgets.QWidget, QtWidgets.QApplication, QtGui.QPalette)):
            return None  # (PySide can hand over something else as a widget is deleted)
        return super().polish(w)

    def _pages(self, w):
        return w is not None and w.objectName() == "pages"

    def pixelMetric(self, m, opt=None, w=None):
        S = QtWidgets.QStyle.PixelMetric
        if m == S.PM_SplitterWidth:
            return int(self.theme.size("divider"))
        if m in (S.PM_TabBarTabShiftVertical, S.PM_TabBarTabShiftHorizontal, S.PM_TabBarBaseOverlap):
            return 0
        if m in (S.PM_ButtonIconSize, S.PM_SmallIconSize):
            return int(self.theme.size("icon"))
        return super().pixelMetric(m, opt, w)

    def sizeFromContents(self, ct, opt, size, w=None):
        if ct == QtWidgets.QStyle.ContentsType.CT_TabBarTab and hasattr(opt, "text"):
            pad_h, pad_v, edges = (18, 6, 4) if self._pages(w) else (12, 3, 2)
            fm = opt.fontMetrics
            h = fm.height() + 2 * pad_v + edges
            if not self._pages(w):
                h = max(h, int(self.theme.size("header_h")))  # a panel's header strip: its tabs, context and controls
            return QtCore.QSize(fm.horizontalAdvance(opt.text) + 2 * pad_h + 2, h)
        return super().sizeFromContents(ct, opt, size, w)

    def drawControl(self, el, opt, p, w=None):
        E, St = QtWidgets.QStyle.ControlElement, QtWidgets.QStyle.StateFlag
        t = self.theme
        if el == E.CE_TabBarTabShape:
            selected, hover = bool(opt.state & St.State_Selected), bool(opt.state & St.State_MouseOver)
            r = QtCore.QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5)
            pages = self._pages(w)
            pre = "page" if pages else "tab"
            fill = t.color(f"{pre}_selected" if selected else f"{pre}_hover" if hover else pre)
            radius = t.size("page_radius" if pages else "tab_radius")
            p.save()
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if pages and t.size("page_pill"):
                # A page as a button of its own (a face's look): round at both ends, the
                # page showing filled with the focus color.
                pill = r.adjusted(3, 4, -3, -4)
                rr = min(radius, pill.height() / 2)
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(pill, rr, rr)
                p.restore()
                return
            both = t.size("tab_corners") >= 2 and not pages
            path = QtGui.QPainterPath()
            path.moveTo(r.left(), r.bottom())
            if both:
                path.lineTo(r.left(), r.top() + radius)
                path.quadTo(r.left(), r.top(), r.left() + radius, r.top())
            else:
                path.lineTo(r.left(), r.top())
            path.lineTo(r.right() - radius, r.top())
            path.quadTo(r.right(), r.top(), r.right(), r.top() + radius)
            path.lineTo(r.right(), r.bottom())
            p.fillPath(path, fill)
            outline = pages or t.size("tab_outline")
            if outline:
                p.setPen(QtGui.QPen(t.color("edge"), 1))
                p.drawPath(path)
                if not pages and not selected:
                    p.drawLine(QtCore.QPointF(r.left(), r.bottom()), QtCore.QPointF(r.right(), r.bottom()))
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
            top = opt.rect.adjusted(1, 1, -int(radius) // 2, 0)
            if pages:
                p.fillRect(QtCore.QRect(top.left(), top.top(), top.width(), 2), t.color("focus" if selected else pre))
                p.fillRect(QtCore.QRect(opt.rect.left(), opt.rect.bottom() - 1, opt.rect.width(), 2), t.color("edge"))
            elif selected and w is not None and w.property("focused"):
                if both:  # the line along the top, inside the round corners
                    inset = int(radius)
                    p.fillRect(QtCore.QRect(opt.rect.left() + inset, opt.rect.top(), opt.rect.width() - 2 * inset, 2), t.color("focus"))
                else:
                    p.fillRect(QtCore.QRect(top.left(), top.top(), top.width(), 2), t.color("focus"))
            p.restore()
            return
        if el == E.CE_TabBarTabLabel:
            o = QtWidgets.QStyleOptionTab(opt)
            pre = "page" if self._pages(w) else "tab"
            c = t.color(f"{pre}_selected_text" if opt.state & St.State_Selected else f"{pre}_text")
            for role in (QtGui.QPalette.ColorRole.WindowText, QtGui.QPalette.ColorRole.ButtonText):
                o.palette.setColor(role, c)
            return super().drawControl(el, o, p, w)
        if el == E.CE_PushButtonLabel and w is not None and w.property("kind") in ("primary", "danger"):
            o = QtWidgets.QStyleOptionButton(opt)
            c = t.color("primary_text" if w.property("kind") == "primary" else "danger")
            if not opt.state & St.State_Enabled:
                c = t.color("text_dim")
            o.palette.setColor(QtGui.QPalette.ColorRole.ButtonText, c)
            return super().drawControl(el, o, p, w)
        if el == E.CE_Splitter:
            p.fillRect(opt.rect, t.color("divider_hover" if opt.state & St.State_MouseOver else "divider"))
            return
        if el == E.CE_MenuBarEmptyArea:
            p.fillRect(opt.rect, t.color("menu_bar"))
            p.fillRect(QtCore.QRect(opt.rect.left(), opt.rect.bottom(), opt.rect.width(), 1), t.color("edge"))
            return
        if el == E.CE_MenuBarItem:
            p.fillRect(opt.rect, t.color("highlight") if opt.state & St.State_Selected else t.color("menu_bar"))
            o = QtWidgets.QStyleOptionMenuItem(opt)
            o.state &= ~St.State_Selected
            o.palette.setColor(QtGui.QPalette.ColorRole.ButtonText, t.color("text"))
            o.palette.setColor(QtGui.QPalette.ColorRole.WindowText, t.color("text"))
            o.palette.setColor(QtGui.QPalette.ColorRole.Window, t.color("menu_bar"))
            o.palette.setColor(QtGui.QPalette.ColorRole.Button, t.color("menu_bar"))
            return self.drawItemText(p, o.rect, int(QtCore.Qt.AlignmentFlag.AlignCenter | QtCore.Qt.TextFlag.TextShowMnemonic),
                                     o.palette, bool(o.state & St.State_Enabled), o.text, QtGui.QPalette.ColorRole.ButtonText)
        return super().drawControl(el, opt, p, w)

    def drawPrimitive(self, el, opt, p, w=None):
        P = QtWidgets.QStyle.PrimitiveElement
        if el == P.PE_FrameTabBarBase or el == P.PE_FrameTabWidget:
            return
        if el == P.PE_PanelMenuBar:
            p.fillRect(opt.rect, self.theme.color("menu_bar"))
            p.fillRect(QtCore.QRect(opt.rect.left(), opt.rect.bottom(), opt.rect.width(), 1), self.theme.color("edge"))
            return
        St = QtWidgets.QStyle.StateFlag
        on, down = bool(opt.state & St.State_On), bool(opt.state & St.State_Sunken)
        kind = (w.property("kind") if w is not None else None) or ""
        hover = bool(opt.state & St.State_MouseOver) and bool(opt.state & St.State_Enabled)
        if el == P.PE_PanelButtonCommand or (el == P.PE_PanelButtonTool and (on or down or hover or kind)):
            # One face for every button (docs/design-guide.md, rule 2): one radius; on is a
            # lifted fill with a light line under it, never a hue, so it can't be read as a
            # monitor's or a clip's color. Its kind: primary (light filled, one to an
            # area), ghost (no face until under the mouse), danger (its text red).
            t = self.theme
            enabled = bool(opt.state & St.State_Enabled)
            r = QtCore.QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = float(t.size("radius_m"))
            if kind == "primary" and enabled:
                fill, edge = t.color("primary"), t.color("primary")
                if down:
                    fill = fill.darker(115)
                elif hover:
                    fill = fill.lighter(104)
            elif kind == "ghost" or (el == P.PE_PanelButtonTool and not (on or down)):
                fill = t.color("highlight") if down else t.color("raised") if hover else QtGui.QColor(0, 0, 0, 0)
                edge = QtGui.QColor(0, 0, 0, 0) if not (hover or down) else t.color("line_strong")
            else:
                fill = t.color("highlight" if down else "on" if on else "tab_hover" if hover else "raised")
                edge = t.color("line_strong")
            if not enabled:
                edge = t.color("line")
                if kind == "primary":
                    fill = t.color("raised")
            p.save()
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.setPen(QtGui.QPen(edge, 1) if edge.alpha() else QtCore.Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, radius, radius)
            if on and kind != "primary":
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
                line = QtCore.QRect(opt.rect.left() + int(radius), opt.rect.bottom() - 2, max(1, opt.rect.width() - 2 * int(radius)), 2)
                p.fillRect(line, t.color("focus"))
            p.restore()
            return
        if el in (P.PE_FrameLineEdit, P.PE_PanelLineEdit) and w is not None and not isinstance(w.parent(), (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
            # A field: sunken, a small corner, its outline the focus color while typed in.
            t = self.theme
            if el == P.PE_PanelLineEdit and not (opt.state & St.State_HasFocus) and getattr(opt, "lineWidth", 1) == 0:
                return super().drawPrimitive(el, opt, p, w)
            r = QtCore.QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5)
            p.save()
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if el == P.PE_PanelLineEdit:
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("base"))
                p.drawRoundedRect(r, t.size("radius_s"), t.size("radius_s"))
            focus = bool(opt.state & St.State_HasFocus)
            p.setPen(QtGui.QPen(t.color("focus" if focus else "line_strong"), 1))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, t.size("radius_s"), t.size("radius_s"))
            p.restore()
            return
        if el == P.PE_PanelStatusBar:
            p.fillRect(opt.rect, self.theme.color("bar"))
            p.fillRect(QtCore.QRect(opt.rect.left(), opt.rect.top(), opt.rect.width(), 1), self.theme.color("edge"))
            return
        return super().drawPrimitive(el, opt, p, w)


def load(value):
    """The theme a "shell.theme" preference names (None: the built-in), and its file
    (None if it is not from one). Raises saying what is wrong."""
    if value is None or value == "dark":
        return Theme(), None
    if isinstance(value, dict):
        problem = check(value)
        if problem:
            raise ValueError(problem)
        return Theme(value, "preference"), None
    if not isinstance(value, str) or not value or "/" in value or os.sep in value:
        raise ValueError("shell.theme is a theme's name or a theme object")
    path = os.path.join(themes_dir(), f"{value}.json")
    try:
        with open(path, encoding="utf-8") as f:
            theme = json.load(f)
    except FileNotFoundError:
        raise ValueError(f"no theme {value!r} (looked for {path})") from None
    except json.JSONDecodeError as e:
        raise ValueError(f"theme {value}: {e}") from None
    problem = check(theme)
    if problem:
        raise ValueError(f"theme {value}: {problem}")
    return Theme(theme | {"name": theme.get("name", value)}, path), path


def described():
    """Every value a theme can set, with its default and what it colors, for scripts and
    theme editors (the shell keeps it in the "shell.theme_values" preference)."""
    return {"colors": {k: {"default": v, "doc": d} for k, (v, d) in COLORS.items()},
            "fonts": {k: {"default": list(v), "doc": d} for k, (v, d) in FONTS.items()},
            "sizes": {k: {"default": v, "doc": d} for k, (v, d) in SIZES.items()}}
