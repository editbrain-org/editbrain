"""The timeline: the record monitor's sequence, its tracks and items, a timecode ruler
with the marks shaded, and the playhead through every track.

While the record monitor plays, the timeline follows the playhead, by pages or
scrolling (the "timeline.follow" preference). Scrolling, the playhead goes across from
the start to the center, holds there while the timeline moves under it, and carries on
to the edge at the end. The playhead is worked out for every refresh from the engine's
transport (its frame, speed and when), not only when the engine says where it is.

Zoom: the slider, Ctrl+wheel, and three zooms by key or button: fit (the whole
sequence), medium and close. Medium and close are presets, kept like a car radio's: the
key or button with Shift keeps the span the view shows now ("timeline.zoom_presets").
Every zoom keeps the playhead where it is on screen.

Tracks are made taller or shorter by dragging the bottom of their header, or all at
once by key; their heights are kept with the sequence (the "timeline.heights" view
value). Sound tracks tall enough show waveforms, as Avid draws them, about each item's
center (the "timeline.waveforms" preference turns them off), and a level line across
each item: its own level (+12 dB at the top, silence at the bottom), dragged up or down
(Shift: finely; the chosen items together when it is one of them, by the same dB),
double-clicked back to 0 dB; a level or pan of its own is written on it. A track can have a color
(its "editbrain.color" property; right-click its header), shown in the header and on
its items; with the "timeline.color_by" preference "clip", items take their clip's
color (as a bin sets it) where it has one.

Each track's header is its selector, on or off ("timeline.tracks_off", with the
sequence); saved track selections call them up by kind and number, project-wide. Its M
and S buttons mute and solo it ("editbrain.muted" and "editbrain.soloed", with the
sequence, as the engine plays and renders them: muted tracks are left out, and while
any track of a kind is soloed, the others of that kind); a track left out is drawn
dimmed. A header shows the track's number (V3), and its name if it has one of its own
("A3 Dialog"): the number stays when it is renamed, and patching and track selections
go by it. Double-clicking its name renames it; right-clicking it gives the track's
commands. Ctrl+Y and Ctrl+U add a picture or sound track, Ctrl+Alt+Y and Ctrl+Alt+U one
with the number chosen; deleting one leaves the others' numbers, or closes the gap (the
Track numbers setting). Dragging items past the top picture track or the bottom sound
track makes a new one for them.
Clicking selects an item and its linked pieces on selected tracks. Dragging moves the
selection: plain, a safe move (only into filler); Ctrl, an insert move; Shift, an
overwrite move; up or down, to other tracks. The move is made in the engine's preview
as the mouse goes, so the timeline and a playing record monitor show it as it will be,
and kept as one undo step on letting go (Esc drops it).

Near an edit point the mouse takes hold of one side (the end before it, the start after
it) or the point itself (a roll). Dragging trims: plain, a ripple trim; Shift, an
overwrite trim; each as far as it can go, a tip saying what stops it. Ctrl+Shift-dragging
an item slips it. The trim keys (, . M /) trim the chosen points, or slide the chosen
items, each press an undo step, the record monitor looping round the point.
"""

import collections
import bisect
import html
import json
import math
import threading
import queue
import os
import subprocess
import time

import numpy as np

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry, runtime
from editbrain import text as TX
from editbrain_shell import multicam as MC
from editbrain_shell.multicam import angle_colour
from editbrain_shell import syncmode as SM
from editbrain_shell import shots as SHOTS
from editbrain_shell import sub_master as SUB
from editbrain_shell import super_tracks as ST
from editbrain_shell import speed as SP
from editbrain_shell import transcripts as TRX
from editbrain.client import FLICKS_PER_SECOND
from editbrain_shell import actions as A
from editbrain_shell import alpha as AL
from editbrain_shell import buttons as B
from editbrain_shell import channels
from editbrain_shell import colours as CO
from editbrain_shell import controls as C
from editbrain_shell import help as H
from editbrain_shell import icons as I
from editbrain_shell import key_drawer as KD
from editbrain_shell import stroke_drawer as SD
from editbrain_shell import keyframes as KF
from editbrain_shell import levels as V
from editbrain_shell import marks as MK
from editbrain_shell import markers as MR
from editbrain_shell import menus as M
from editbrain_shell import transitions as TR
from editbrain_shell import trim_sets as TS
from editbrain_shell import trim_view as TV
from editbrain_shell import timeline_scenes as TSC
from editbrain_shell import waves as WV
from editbrain_shell import words as WO

FLICKS = 705_600_000
FOLLOW, PRESETS, HEIGHTS = "timeline.follow", "timeline.zoom_presets", "timeline.heights"
VIEWS = "timeline.views"  # the saved timeline views: name -> {"heights": {V1: px}, "colours": {V1: "#rrggbb"}}
COLOR = "editbrain.color"  # a track's color, a property of the track like a clip's
COLOR_BY = "timeline.color_by"  # items take their track's color, or their clip's
WAVEFORMS = "timeline.waveforms"  # drawn in sound items (true unless set false)
THUMBS = "timeline.thumbnails"  # pictures in picture items: off, head, head_tail, continuous
THUMB_CHOICES = {"off": TX.tr_later("Off"), "head": TX.tr_later("Head"), "head_tail": TX.tr_later("Head and tail"), "continuous": TX.tr_later("Continuous")}
THUMB_MIN_H = 30  # a picture track this tall shows them
WORD_TIPS = "timeline.word_tips"  # hovering a transcribed clip: what is said there (true unless set false)
WAVE_MIN_H = 30  # a sound track this tall or taller shows them
LEVEL_MIN_H = 24  # and its items' level lines
LEVEL_PX = 3  # a press this near a level line takes hold of it
PAN_W, PAN_H = 30, 9  # a sound item's pan mark, at its bottom right
PAN_PX = 100  # pixels dragged from hard left to hard right
THUMBS_KEPT = 1500  # timeline thumbnails kept in memory (about 30 KB each)
TILE = 512  # waveforms are fetched this many pixels at a time, at the zoom in use
TILES_MOST = 128 << 20  # waveform tiles kept in memory, bytes (a tile is TILE x the lane's height x 4)
PLAY_TRIM_MS = 80  # how often a trim by playing is made again in the preview as it plays
SWATCHES = CO.SWATCHES
DEFAULT_PRESETS = {"medium": 30 * FLICKS, "close": 2 * FLICKS}  # the span shown, flicks
SOURCE_W = 26  # the source monitor's clip's tracks, at the headers' left, each beside its record track
HEADER_W = 156  # the source column and the record one (the record tracks' boxes and names)
TIMELINE_COLUMNS, USUAL_COLUMNS = A.TIMELINE_COLUMNS, A.USUAL_COLUMNS  # the columns' widths at 100% text
RULER_HEIGHT, USUAL_RULER = A.RULER_HEIGHT, A.USUAL_RULER  # the time bar's height at 100% text
RULER_PX = A.USUAL_RULER  # the time bar's height in use, at 100% text (dragged by its bottom edge)
COLUMN_LEAST = {"source": 18, "record": 30}
COLUMN_MOST = 400
COLS = dict(USUAL_COLUMNS)  # the widths in use, at 100% text
TEXT_K = 1.0  # the timeline's text size, as a times
COLUMN_PX = 3  # pixels either side of a column's edge that take hold of it
TIME_H, MARK_H = 24, 16  # the ruler's timecode, and the Markers lane under it
RULER_H = TIME_H + MARK_H  # where the tracks begin
USUAL_HEIGHT = {"Caption": 26, "Video": 48, "Audio": 40}
HEIGHT = dict(USUAL_HEIGHT)  # at the timeline's text size
MIN_H, MAX_H = 18, 300
END_H = 40  # the empty room under the last track, to scroll into
TICK_MS = 1000 / 60  # following the playhead
EDGE = 4  # pixels from a header's bottom that drag the height
# Spans the ruler labels, in frames (under a second) or timecode seconds: one is chosen
# so labels are at least LABEL_PX apart.
STEPS_FRAMES = (1, 2, 5, 10)
STEPS_SECONDS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200)
LABEL_PX = 90
# The sizes above that hold text, as at 100% text: the timeline's text size
# ("shell.text_size") scales them, one size for every timeline (sized_to).
TEXT_SIZED = {"END_H": 40, "MARK_H": 16, "BUTTON_W": 14, "BOX_W": 22, "LABEL_PX": 90, "GHOST_H": 20, "PAN_W": 30, "PAN_H": 9}
BOX_W = 22  # a track's box, either side: its number (V1, A3), filled while it is on


def sized_to(k):
    """The text-holding sizes for text k times its usual size, the columns (at the widths
    set) and the tracks' heights but those set by hand."""
    global TEXT_K
    TEXT_K = k
    globals().update({name: round(v * k) for name, v in TEXT_SIZED.items()})
    HEIGHT.update({kind: round(h * k) for kind, h in USUAL_HEIGHT.items()})
    columns(COLS)
    ruler_height(RULER_PX)


def ruler_height(px):
    """The time bar (the ruler's timecode band) this tall at 100% text (kept in range), at
    the text size in use; the Markers lane and the tracks go down with it."""
    global RULER_PX, TIME_H, RULER_H
    RULER_PX = max(A.RULER_LEAST, min(A.RULER_MOST, round(px))) if isinstance(px, (int, float)) else USUAL_RULER
    TIME_H = round(RULER_PX * TEXT_K)
    RULER_H = TIME_H + MARK_H


def columns(widths):
    """The source and record columns at these widths (at 100% text; kept in range), at
    the text size in use."""
    global SOURCE_W, HEADER_W
    for k in USUAL_COLUMNS:
        v = widths.get(k, USUAL_COLUMNS[k])
        COLS[k] = max(COLUMN_LEAST[k], min(COLUMN_MOST, round(v))) if isinstance(v, (int, float)) else USUAL_COLUMNS[k]
    SOURCE_W = round(COLS["source"] * TEXT_K)
    HEADER_W = SOURCE_W + round(COLS["record"] * TEXT_K)

SLIDER_STEPS = 1000
# Choosing tracks and items, and moving them.
TRACKS_OFF = "timeline.tracks_off"  # view value on the sequence: the tracks whose selectors are off (edits read it too)
TRACK_SETS = "timeline.track_sets"  # view value kept project-wide: {"1": {"tracks": ["V1", "A1"], "patch": {"A1": "A3"}, "source_off": []}}
PATCH = "timeline.patch"  # view value on the sequence: {source track: record track id, 0 for none} (edits read it too)
SOURCE_OFF = "timeline.source_off"  # view value on the sequence: the source tracks turned off (edits read it too)
GHOST_H = 20  # a row below the tracks for each source track with nowhere to go
PROJECT_VIEW = 1 << 48  # the view target the shell keeps project-wide values under
SNAP = "timeline.snap"  # preference: a move snaps to edit points, the playhead and marks (true unless false)
CORRECTED = "editbrain.correction"  # on an item: its color correction ({"bypass", ...}); a mark on its clip says so
POINTER = "timeline.pointer_size"  # preference: the mouse pointer over the timeline, small, medium (half as big again) or large (twice it)
POINTER_K = {"small": 1, "medium": 1.5, "large": 2}
PAST_END = "timeline.past_end"  # preference: the playhead may go past the sequence's end; else it stops there
SNAP_DISTANCE = "timeline.snap_px"  # preference: how near, in pixels, a snap takes hold (SNAP_PX if not set)
SNAP_PX = 8
FLASH_MS = 400  # a line shows this long where a snap took hold
TOOLS_SHOWN = "timeline.tools"  # preference: the tools strip at the timeline's left (shown unless false)
RULER_LOCKED = A.RULER_LOCKED  # preference: the time bar's height locked, its bottom edge not dragged (off unless true)
BOTTOM_RULER = "timeline.bottom_ruler"  # preference: a second timecode bar along the timeline's foot (off unless true)
RENDER_BAR = "timeline.render_bar"  # preference: the render bar under the ruler (shown unless false)
BACKGROUND = "renders.background"  # preference: background rendering (on unless false; the engine reads it)
KEEP_RENDERS = "editbrain.keep_renders"  # a sequence property: its renders kept past the render cache's lapse
BAR_H = 4  # the render bar's height, along the ruler's foot
# The render bar's colors, as other systems have taught editors to read them: rendered,
# may drop frames, will drop frames; rendering or queued striped.
BAR_COLOURS = {"rendered": "#3fa34d", "may": "#e2c541", "will": "#d7443e", "rendering": "#3fa34d", "queued": "#3fa34d"}
LINKED = "timeline.linked"  # preference: choosing a piece chooses its linked pieces with it (true unless false)
AUTO_PATCH = "timeline.auto_patch"  # preference: the source's tracks follow the record tracks chosen (false unless true)
COLUMN_TIPS = {  # column: what turns all of it (off, on)
    "source": (TX.tr_later("Turn off all the source tracks"), TX.tr_later("Turn on all the source tracks")),
    "record": (TX.tr_later("Turn off all the record tracks' selectors"), TX.tr_later("Turn on all the record tracks' selectors")),
    "lock": (TX.tr_later("Turn off all the tracks' locks"), TX.tr_later("Turn on all the tracks' locks")),
    "mute": (TX.tr_later("Turn off all the tracks' mutes"), TX.tr_later("Turn on all the tracks' mutes")),
    "solo": (TX.tr_later("Turn off all the tracks' solos"), TX.tr_later("Turn on all the tracks' solos")),
}
# Preference: what a drag does, "overwrite" (unless set) or "insert"; Ctrl held flips it
# for one drag (the drag-and-drop plan).
EDIT_MODE = "timeline.edit_mode"
OUT_OF_SYNC = "editbrain.out_of_sync"  # an item's: flicks it sits out of sync with its linked pieces (the engine's flag)


def sync_offset_text(flicks, frame):
    """An out-of-sync offset as it is shown on the piece: "+12" frames, "-0.5"."""
    n = flicks / frame
    return f"{n:+.0f}" if abs(n - round(n)) < 0.05 else f"{n:+.1f}"
STRIP_W = 34  # the tools strip's width, at 100% text
# The timeline's tools, in the
# strip's order: name -> (title, what it does). Arrow is the smart pointer; each other
# does one job anywhere on a clip. One tool for the whole shell, Arrow when it starts.
TOOLS = {
    "arrow": (TX.tr_later("Arrow"), TX.tr_later("the smart pointer: moves, a ripple near an edit, a roll on it, a box chooses edit points")),
    "select_forward": (TX.tr_later("Track select forward"), TX.tr_later("click: everything from there to the end on that track (Shift: on every selected track); drag to move it")),
    "select_back": (TX.tr_later("Track select back"), TX.tr_later("click: everything from the start to there on that track (Shift: on every selected track); drag to move it")),
    "ripple": (TX.tr_later("Ripple"), TX.tr_later("click or drag anywhere in a clip: its nearer end, trimmed as a ripple")),
    "roll": (TX.tr_later("Roll"), TX.tr_later("click or drag anywhere in a clip: the cut at its nearer end, rolled")),
    "overwrite_trim": (TX.tr_later("Overwrite trim"), TX.tr_later("click or drag anywhere in a clip: its nearer end only, covering or leaving filler, nothing moving")),
    "slip": (TX.tr_later("Slip"), TX.tr_later("drag anywhere in a clip: a later or earlier part of its source, in the same place")),
    "slide": (TX.tr_later("Slide"), TX.tr_later("drag anywhere in a clip: it moves, the clips either side giving and taking")),
    # Speed changes, step 2 (docs/speed-spec.md).
    "rate_stretch": (TX.tr_later("Rate stretch"), TX.tr_later("drag a clip's end: its speed changes so the same stretch of its clip plays in the new length; what follows moves")),
    "blade": (TX.tr_later("Blade"), TX.tr_later("click: a cut there, with its linked pieces (Shift: on every selected track)")),
    "hand": (TX.tr_later("Hand"), TX.tr_later("drag: along the timeline and through the tracks")),
    "zoom": (TX.tr_later("Zoom"), TX.tr_later("click: in, about the click (Alt: out); drag a box: that span fills the timeline")),
}
STRIP_BREAKS = {"select_back", "rate_stretch", "blade"}  # a gap after these in the strip
DRAG_PX = 4  # a press moved this far is a drag
EDGE_SCROLL_MS = 30  # a playhead dragged past an edge of the lanes: the view steps after it this often,
EDGE_SCROLL_GAIN, EDGE_SCROLL_LEAST, EDGE_SCROLL_MOST = 0.5, 6, 0.08  # by this much of the pixels past, no less than these pixels, no more than this much of the lanes
LINK = "editbrain.link"  # pieces placed together by one edit share it
OFF = "editbrain.off"  # an item turned off: kept in place, neither seen nor heard
LOCKED = "editbrain.locked"  # a track locked against edits (the engine refuses them)
COMPOSITE = "editbrain.composite"  # an item's Transform, compositing, mask and effects (engine compositing.rs)
MUTED, SOLOED = "editbrain.muted", "editbrain.soloed"  # view values on the sequence: track ids (playback reads them)
BUTTON_W = 16  # a header's buttons (the drawer's triangle, lock, M, S)
BUTTON_GAP = 3  # between them
TRIM_PX = 8  # pixels either side of an edit point that take hold of one side, to trim it
ROLL_PX = 2  # pixels either side of the point itself that take hold of both: a roll
BAND_MIN_H = 10  # a transition's band is at least this tall, at the foot of its lane
BAND_EDGE_PX = 3  # pixels either side of a band's end that take hold of it, to change its length
TRIMS = {"ripple": TX.tr_later("Trim"), "overwrite": TX.tr_later("Overwrite trim")}
LOOP_AROUND = 2 * FLICKS  # trimming from the keys loops this long either side of the point (Settings: the pre-roll and post-roll)
TRIM_PREROLL = "timeline.trim_preroll"  # seconds
TRIM_POSTROLL = "timeline.trim_postroll"


def label(tracks, track):
    """A track as saved track selections name it: its kind and number (V1, A3), whatever
    it is called."""
    return track["label"]


def header_text(track):
    """What a track's header says: its label, and its name if it has one of its own
    ("A3 Dialog")."""
    return track["label"] if track["name"] == track["label"] else f"{track['label']} {track['name']}"


close_gaps = A.close_gaps


def silent(tracks, muted, soloed):
    """The tracks left out of what plays, as the engine leaves them out: those muted, and
    while any track of a kind is soloed, the others of that kind."""
    solo = {t["kind"] for t in tracks if t["id"] in soloed}
    return {t["id"] for t in tracks if t["id"] in muted or (t["kind"] in solo and t["id"] not in soloed)}


def locked(track):
    """Whether a track is locked against edits (timeline::TRACK_LOCKED)."""
    return (track.get("props") or {}).get(LOCKED) is True


def order(tracks):
    """Top down: caption tracks from the highest, picture tracks from the highest, then
    sound tracks from A1."""
    captions = [t for t in tracks if t["kind"] == "Caption"]
    video = [t for t in tracks if t["kind"] == "Video"]
    audio = [t for t in tracks if t["kind"] not in ("Video", "Caption")]
    return captions[::-1] + video[::-1] + audio


def lane_kind_colour(theme, kind):
    """A track's items' color by its kind: picture, sound, or captions (their own meaning
    color)."""
    return theme.color({"Video": "clip_video", "Caption": "clip_caption"}.get(kind, "clip_audio"))


def moved_point(pt, by, mode, ref=None):
    """Where edit point pt (track, at, side) is after a trim of `by`: a ripple trim of
    the incoming side leaves it where it was (what follows comes to it); every other
    trim moves it. `ref`: an asymmetric trim's side `by` is told for (a point on the
    other side moved the opposite way)."""
    if ref is not None and pt[2] in ("out", "in") and pt[2] != ref:
        by = -by
    return pt[1] if pt[2] == "in" and mode == "ripple" else pt[1] + by


def asymmetric(points):
    """Whether chosen points trim asymmetrically: some on the end before their cut, some
    on the start after, none a roll."""
    sides = {q[2] for q in points}
    return sides == {"out", "in"}


def pointer_size():
    """The desktop's pointer size in points (XCURSOR_SIZE, else Cinnamon's or GNOME's
    setting; 24 if neither says), read once."""
    global _pointer
    if _pointer is None:
        _pointer = 24
        try:
            _pointer = int(os.environ.get("XCURSOR_SIZE") or 0) or _pointer
            if not os.environ.get("XCURSOR_SIZE"):
                for schema in ("org.cinnamon.desktop.interface", "org.gnome.desktop.interface"):
                    out = subprocess.run(["gsettings", "get", schema, "cursor-size"], capture_output=True, text=True, timeout=1)
                    if out.returncode == 0 and out.stdout.strip().isdigit():
                        _pointer = int(out.stdout.strip())
                        break
        except Exception:  # noqa: BLE001  (no gsettings: the default)
            pass
    return _pointer


_pointer = None


def trim_cursor(side, size=None, ratio=None):
    """A cursor for an edit point taken hold of: a bracket on the side it trims ("]" the
    end of what plays before, "[" the start of what plays after), both for a roll, with a
    small chevron each side for the way it drags. In a box as big as the desktop's pointer
    (`size` points) at the screen's pixel ratio, drawn about half its height in a fine white
    line edged in dark, so it shows on any clip's color without standing over it (a
    heavy crosshair is too big)."""
    size = size or pointer_size()
    ratio = ratio or QtGui.QGuiApplication.primaryScreen().devicePixelRatio()
    k = size / 24
    pix = QtGui.QPixmap(round(size * ratio), round(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    path = QtGui.QPainterPath()
    path.moveTo(12, 6.5)
    path.lineTo(12, 17.5)
    for want, dx in (("out", -3), ("in", 3)):
        if side in (want, "both"):
            for y in (6.5, 17.5):
                path.moveTo(12 + dx, y)
                path.lineTo(12, y)
    for x, dx in ((6.5, -2), (17.5, 2)):
        path.moveTo(x, 10)
        path.lineTo(x + dx, 12)
        path.lineTo(x, 14)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.scale(k, k)
    for colour, width in ((QtGui.QColor(0, 0, 0, 200), 3.0), (QtGui.QColor("white"), 1.25)):
        pen = QtGui.QPen(colour, width)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        p.strokePath(path, pen)
    p.end()
    return QtGui.QCursor(pix, round(size / 2), round(size / 2))



def _shape_path(shape):
    """(outline, hot spot) of a standard pointer drawn in a 24-point box, or None for one
    not drawn here. The desktop's own pointers come in one size, so a bigger one is drawn."""
    S, P = QtCore.Qt.CursorShape, QtGui.QPainterPath()
    P.setFillRule(QtCore.Qt.FillRule.WindingFill)

    def poly(pts, turn=False):
        q = QtGui.QPainterPath()
        q.addPolygon(QtGui.QPolygonF([QtCore.QPointF(y, x) if turn else QtCore.QPointF(x, y) for x, y in pts]))
        q.closeSubpath()
        return q

    def bar(x, y, w, h, r=0.0, turn=False):
        q = QtGui.QPainterPath()
        q.addRoundedRect(QtCore.QRectF(y, x, h, w) if turn else QtCore.QRectF(x, y, w, h), r, r)
        return q

    two_way = ((2, 12), (7, 7), (7, 10.5), (17, 10.5), (17, 7), (22, 12), (17, 17), (17, 13.5), (7, 13.5), (7, 17))
    if shape == S.ArrowCursor:
        return poly(((1, 1), (1, 17), (5, 13), (8, 20), (10, 19), (7, 12), (13, 12))), (1, 1)
    if shape in (S.SizeHorCursor, S.SizeVerCursor):
        return poly(two_way, shape == S.SizeVerCursor), (12, 12)
    if shape == S.SizeAllCursor:
        return poly(two_way).united(poly(two_way, True)), (12, 12)
    if shape in (S.SplitHCursor, S.SplitVCursor):
        turn = shape == S.SplitVCursor
        for x in (9.5, 12.5):
            P = P.united(bar(x, 5, 2, 14, turn=turn))
        for pts in (((2, 12), (7, 8), (7, 16)), ((22, 12), (17, 8), (17, 16))):
            P = P.united(poly(pts, turn))
        return P.united(bar(6, 11, 12, 2, turn=turn)), (12, 12)
    if shape == S.ForbiddenCursor:
        ring = QtGui.QPainterPath()
        ring.addEllipse(QtCore.QRectF(3, 3, 18, 18))
        hole = QtGui.QPainterPath()
        hole.addEllipse(QtCore.QRectF(6, 6, 12, 12))
        return ring.subtracted(hole).united(poly(((6.5, 8.5), (8.5, 6.5), (17.5, 15.5), (15.5, 17.5)))), (12, 12)
    if shape == S.PointingHandCursor:
        for x, y, w, h in ((9, 2, 3.4, 13), (12.2, 8, 3.2, 7), (15.2, 9, 3.2, 7), (18.2, 10.5, 2.8, 6), (5, 11.5, 4.4, 6.5)):
            P = P.united(bar(x, y, w, h, 1.6))
        return P.united(bar(7, 12, 14, 10, 3.5)), (10.5, 2)
    if shape in (S.OpenHandCursor, S.ClosedHandCursor):
        for x, y in ((6.5, 4.5), (9.8, 2.5), (13.1, 3), (16.4, 5)):
            P = P.united(bar(x, y, 3.3, 11, 1.6))
        return P.united(bar(3, 10.5, 4.4, 7, 2)).united(bar(6.5, 11, 13.2, 10.5, 4)), (12, 12)
    return None


def big_cursor(shape, size, ratio):
    """A standard pointer `size` points across, white edged in dark as the desktop's is;
    None for a shape that has no drawing here (it stays the desktop's size)."""
    drawn = _shape_path(shape)
    if drawn is None:
        return None
    path, hot = drawn
    k = size / 24
    pix = QtGui.QPixmap(round(size * ratio), round(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.scale(k, k)
    pen = QtGui.QPen(QtGui.QColor("black"), 1.0)
    pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(QtGui.QColor("white"))
    p.drawPath(path.simplified())
    p.end()
    return QtGui.QCursor(pix, round(hot[0] * k), round(hot[1] * k))


class WaveMaker(QtCore.QObject):
    """Waveform tiles asked of the engine and worked out on a thread of its own, on a
    connection of its own (an Engine answers one thread at a time), so the timeline's
    redraws never wait for them. `ask` a run of tiles; `made` gives it back with its mask
    (lh rows by TILE columns a tile, 255 where the waveform is), or None where the engine
    could not say or the run is of a zoom or sound since gone (`live()` says which is
    current)."""

    made = QtCore.Signal(object, object, bool)

    def __init__(self, engine, live):
        super().__init__()
        self.path, self.live = getattr(engine, "path", None), live
        self.jobs = queue.SimpleQueue()
        threading.Thread(target=self.run, daemon=True, name="editbrain-waveforms").start()

    def ask(self, job):
        self.jobs.put(job)

    def stop(self, *_):
        self.jobs.put(None)

    def run(self):
        from editbrain.client import Engine
        engine = None
        while (job := self.jobs.get()) is not None:
            track, a, b, lh, fpp, zoom, _rgba, gen = job
            whole, pending = None, False
            try:
                if (fpp, gen) == self.live():
                    engine = engine or Engine(self.path)
                    k = b - a + 1
                    r = engine.waveform(round(a * TILE * fpp), round((b + 1) * TILE * fpp), TILE * k, track=track)
                    # Each column filled as far either side of the center as it is loud.
                    # Magnified (audio.wave_zoom), to see quiet sound: how it looks only.
                    loud = np.minimum(np.maximum(np.abs(np.asarray(r.min, np.float32)), np.abs(np.asarray(r.max, np.float32))) * zoom, 1.0)
                    reach = np.zeros(TILE * k, np.float32)
                    reach[:len(loud)] = loud[:TILE * k] * (lh / 2 - 3)
                    rows = np.abs(np.arange(lh, dtype=np.float32) + 0.5 - lh / 2)[:, None]
                    whole = np.where(rows <= np.maximum(reach, 0.5)[None, :] * (reach[None, :] > 0), 255, 0).astype(np.uint8)
                    pending = bool(r.pending)
            except Exception:  # noqa: BLE001  (no engine, or gone: connected again at the next ask)
                engine, whole = None, None
            try:
                self.made.emit(job, whole, pending)
            except RuntimeError:  # the timeline is gone
                return

class Canvas(KD.DrawerCanvas, SD.StrokeDrawerCanvas, QtWidgets.QWidget):
    """The ruler, the headers and the lanes, drawn as one."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setMouseTracking(True)
        self.setMinimumSize(200, RULER_H + 40)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        # What a press took hold of: ("seek",), ("height", track id, y0, h0), ("item",
        # where, track id, item id, Shift held, whether it was selected already),
        # ("point", where, edit point, Shift held, whether it was selected already) or
        # ("slip", where, track id).
        self.held = None
        self.seek_x, self.edge_timer = 0, None  # where a dragged playhead is, and the timer scrolling the view after it
        self.snap_held = False  # the key that turns snapping the other way, held
        self.cursors = {side: trim_cursor(side) for side in ("out", "in", "both")}
        self.tool_cursors = {}  # (tool, pixel ratio, pointer size) -> its cursor
        self.big_cursors = {}  # (shape, pixel ratio, pointer size) -> a standard pointer drawn bigger
        self.blade_hover = None  # (flicks, every track, lane id) where the Blade would cut
        self.renaming = None  # a track's name being typed in its header
        self.setAcceptDrops(True)

    # Where things are.

    def lanes(self):
        """[(track, top, height)] in drawing order, scrolled."""
        o = self.owner
        y = RULER_H - o.vscroll
        out = []
        for t in order(o.tracks):
            if t["id"] in o.fold.hidden:  # in a collapsed super track: its top track's lane is its own
                continue
            h = o.height_of(t)
            out.append((t, y, h))
            y += h + o.drawer_of(t) + o.stroke_drawer_of(t)  # its keyframe drawer under it, if open, and its paint drawer
        return out

    def seek_drag(self, x):
        """The playhead dragged to x. Past either edge of the lanes the view scrolls to
        keep up with it, faster the further past, for as long as it is held there."""
        o = self.owner
        self.seek_x = x
        inside = min(max(x, HEADER_W), self.width() - 1)
        if x != inside:
            if self.edge_timer is None:
                self.edge_timer = QtCore.QTimer(self, interval=EDGE_SCROLL_MS)
                self.edge_timer.timeout.connect(self.edge_scroll)
            if not self.edge_timer.isActive():
                self.edge_timer.start()
        elif self.edge_timer is not None:
            self.edge_timer.stop()
        o.seek_to(o.snap_seek(self.flicks_at(inside)) if x == inside else self.flicks_at(inside))

    def edge_scroll(self):
        """One step of the view following a playhead held past an edge of the lanes."""
        o = self.owner
        x = self.seek_x
        inside = min(max(x, HEADER_W), self.width() - 1)
        if not (self.held and self.held[0] == "seek") or x == inside:
            self.edge_timer.stop()
            return
        lanes = max(self.width() - HEADER_W, 1)
        px = min(max(abs(x - inside) * EDGE_SCROLL_GAIN, EDGE_SCROLL_LEAST), lanes * EDGE_SCROLL_MOST)
        o.scroll_by(px * o.fpp * (1 if x > inside else -1))
        o.seek_to(self.flicks_at(inside))

    def x_of(self, flicks):
        o = self.owner
        return HEADER_W + (flicks - o.left) / o.fpp

    def flicks_at(self, x):
        o = self.owner
        return o.left + (x - HEADER_W) * o.fpp

    def lane_at(self, y):
        return next((tr for tr, top, lh in self.lanes() if top <= y < top + lh), None)

    def item_at(self, pos):
        """(track, item) under the mouse in the lanes, or None."""
        track = self.lane_at(pos.y()) if pos.x() >= HEADER_W and pos.y() >= RULER_H else None
        if track is None:
            return None
        t = self.flicks_at(pos.x())
        starts = self.owner.starts.get(track["id"], [])
        n = bisect.bisect_right(starts, t) - 1
        if n >= 0:
            it = track["items"][n]
            if it["start"] <= t < it["start"] + it["dur"]:
                return track, it
        # A collapsed super track's lane shows its other tracks' pieces where its top
        # track has none.
        return self.owner.lane_piece(track["id"], t)

    def level_y(self, db, top, lh):
        return top + 3 + (lh - 8) * (1 - V.frac_of(db))

    def level_at(self, pos):
        """(track, item) whose level line is under the mouse, or None."""
        hit = self.item_at(pos)
        if hit is None or hit[0]["kind"] != "Audio" or "level" in KF.of(hit[1].get("props")):
            return None
        # (A piece of another track of a collapsed super track has no lane of its own,
        # and shows no level line or pan mark in the one lane.)
        lane = next(((top, lh) for tr, top, lh in self.lanes() if tr is hit[0]), None)
        if lane is None or lane[1] < LEVEL_MIN_H or abs(pos.y() - self.level_y(self.owner.level_db(hit[1]), *lane)) > LEVEL_PX:
            return None
        return hit

    def pan_rect(self, a, b, top, lh):
        """Where a sound item between x a and b shows its pan mark, or None (too small)."""
        if lh < LEVEL_MIN_H or b - a < PAN_W + 30:
            return None
        return QtCore.QRectF(b - PAN_W - 5, top + lh - PAN_H - 4, PAN_W, PAN_H)

    def pan_at(self, pos):
        """(track, item) whose pan mark is under the mouse, or None."""
        hit = self.item_at(pos)
        if hit is None or hit[0]["kind"] != "Audio" or "pan" in KF.of(hit[1].get("props")):
            return None
        it = hit[1]
        lane = next(((top, lh) for tr, top, lh in self.lanes() if tr is hit[0]), None)
        if lane is None:
            return None
        top, lh = lane
        r = self.pan_rect(self.x_of(it["start"]), min(self.x_of(it["start"] + it["dur"]), self.width() + 2), top, lh)
        return hit if r is not None and r.adjusted(-2, -2, 2, 2).contains(pos) else None

    def edge_at(self, pos):
        """The edit point near the mouse in the lanes and the side it takes hold of:
        (track id, at, side), side "out" (the end of what plays before it), "in" (the
        start of what plays after it) or "both" (the point itself: a roll); or None. In a
        piece too narrow for both its ends and a middle, its middle third moves it."""
        track = self.lane_at(pos.y()) if pos.x() >= HEADER_W and pos.y() >= RULER_H else None
        if track is None:
            return None
        items, fpp = track["items"], self.owner.fpp
        n = bisect.bisect_right(self.owner.starts.get(track["id"], []), self.flicks_at(pos.x()))
        best = None
        for it in items[max(n - 2, 0):n + 1]:
            for at in (it["start"], it["start"] + it["dur"]):
                dx = pos.x() - self.x_of(at)
                if abs(dx) <= TRIM_PX and (best is None or abs(dx) < abs(best[1])):
                    best = (at, dx)
        if best is None:
            # A cut only the other tracks of its collapsed super track have.
            for at, other in self.owner.lane_cuts(track["id"]):
                dx = pos.x() - self.x_of(at)
                if abs(dx) <= TRIM_PX and (best is None or abs(dx) < abs(best[1])):
                    best, track, items = (at, dx), other, other["items"]
            n = bisect.bisect_right(self.owner.starts.get(track["id"], []), self.flicks_at(pos.x()))
        if best is None:
            return None
        at, dx = best
        if abs(dx) <= ROLL_PX:
            return track["id"], at, "both"
        side = "out" if dx < 0 else "in"
        piece = next((it for it in items[max(n - 2, 0):n + 1] if (it["start"] + it["dur"] if side == "out" else it["start"]) == at), None)
        if piece is not None and abs(dx) > piece["dur"] / fpp / 3:
            return None
        return track["id"], at, side

    # Drawing.

    def hair(self):
        """One device pixel: the timeline's lines (track edges, clip outlines, level and
        keyframe lines) are this fine, sharp at 200% and never under a whole pixel at 100%."""
        return 1 / max(1.0, self.devicePixelRatioF())

    def hair_pen(self, colour, style=QtCore.Qt.PenStyle.SolidLine):
        pen = QtGui.QPen(colour, 0, style)
        pen.setCosmetic(True)
        return pen

    def paintEvent(self, e):
        self.paint_lanes(e)
        o = self.owner
        if o.scene_grouping_showing():  # Scene grouping: its blocks over the tracks not locked
            p = QtGui.QPainter(self)
            o.scene_view.paint(self, p)
            x = self.x_of(o.shown_flicks())
            if o.scene_view.size == "length" and HEADER_W <= x <= self.width():
                p.fillRect(QtCore.QRectF(round(x) - 1, 0, 2, self.height()), o.ctx.theme.color("playhead"))
            p.end()

    def in_lanes(self, pos):
        return pos.x() >= HEADER_W and pos.y() >= RULER_H

    # For Scene grouping (timeline_scenes.py), which may not import this module: the
    # shell loads it under a name of its own, and a second import would be a second copy.
    def header_w(self):
        return HEADER_W

    def ruler_h(self):
        return RULER_H

    def paint_lanes(self, e):
        o, t = self.owner, self.owner.ctx.theme
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        clip = e.rect()
        p.fillRect(clip, t.color("window"))
        lanes = self.lanes()
        font = o.ctx.font("ui")
        p.setFont(font)
        fm = QtGui.QFontMetrics(font)
        lo, hi = self.flicks_at(max(clip.left(), HEADER_W)), self.flicks_at(clip.right() + 1)
        was_hits = {k: getattr(self, k, []) for k in ("marker_hits", "handle_hits", "value_hits", "grade_marks")}
        self.marker_hits = []
        self.grade_marks = []  # (its box, the item, bypassed) of each color-correction mark drawn
        workers = set(o.pair["tracks"]) if o.pair else set()
        mattes = o.matte_tracks()
        for track, top, lh in lanes:
            if top + lh < RULER_H or top > h:
                continue
            p.fillRect(QtCore.QRectF(HEADER_W, top, w - HEADER_W, lh), t.color("lane"))
            hl = self.hair()
            p.fillRect(QtCore.QRectF(HEADER_W, top + lh - hl, w - HEADER_W, hl), t.color("lane_edge"))
            items = track.get("items", [])
            starts = o.starts.get(track["id"], [])
            first = max(0, bisect.bisect_right(starts, lo) - 1)
            lane_colour = o.color_of(track) or lane_kind_colour(t, track["kind"])
            # Waveforms are the track's, in its time: not drawn under pieces a preview moved.
            wave = o.waveforms and track["kind"] == "Audio" and lh >= WAVE_MIN_H and not getattr(self, "previewing", False) and not track.get("clip_view")
            level = track["kind"] == "Audio" and lh >= LEVEL_MIN_H
            warned = o.caption_warned if track["kind"] == "Caption" else ()
            thumbs = o.thumbs != "off" and track["kind"] == "Video" and lh >= THUMB_MIN_H
            for it in items[first:]:
                if it["start"] >= hi:
                    break
                if it["start"] + it["dur"] <= lo:
                    continue
                a, b = self.x_of(it["start"]), self.x_of(it["start"] + it["dur"])
                a, b = max(a, HEADER_W - 2), min(b, w + 2)
                r = QtCore.QRectF(a, top + 1, max(b - a, 1), lh - 3)
                if it.get("ghost"):  # what a drag from the source would cut in here
                    self.paint_ghost(p, t, fm, it, r)
                    continue
                chosen = it["id"] in o.selected
                fill = (o.clip_color(it) if o.color_by == "clip" else None) or lane_colour
                p.fillRect(r, fill.lighter(135) if chosen else fill)
                if thumbs and b - a >= 6:
                    self.paint_thumbs(p, it, r)
                if wave and b - a >= 2:
                    self.paint_wave(p, track["id"], a, b, top, lh, t, o.level_scale(it), o.item_wave_zoom(it, track["id"]))
                keyed = KF.of(it.get("props"))
                if level and b - a >= 6:  # a level or pan with keys is drawn in its drawer instead
                    if "level" not in keyed:
                        self.paint_level(p, t, fm, it, a, b, top, lh)
                    if "pan" not in keyed:
                        self.paint_pan(p, t, fm, it, a, b, top, lh)
                if keyed and not o.drawer_of(track):
                    self.paint_key_marks(p, it, keyed, a, b, top, lh)
                if it.get("props", {}).get(OFF) is True:  # turned off: dimmed and striped, its name still read
                    p.fillRect(r, t.color("lane", 160))
                    p.fillRect(r, QtGui.QBrush(t.color("clip_edge", 200), QtCore.Qt.BrushStyle.BDiagPattern))
                props_ = it.get("props") or {}
                if SUB.PROP in props_:  # a sub-master: its own color; out of date, a broken line round it and a tag
                    stale = o.sub_masters.get(it["id"])
                    if props_.get(OFF) is not True:
                        p.fillRect(r, t.color("sub_master", 215))
                    if b - a >= 3:
                        p.setPen(QtGui.QPen(t.color("sub_master_edge"), 1.5, QtCore.Qt.PenStyle.DashLine if stale else QtCore.Qt.PenStyle.SolidLine))
                        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                        p.drawRect(r.adjusted(1, 1, -2, -2))
                    if stale and b - a > 90 and lh >= fm.height() + 4:
                        mark = TX.tr("out of date")
                        mw = fm.horizontalAdvance(mark) + 6
                        box = QtCore.QRectF(b - mw - 3, top + 3, mw, fm.height())
                        p.fillRect(box, t.color("lane", 170))
                        p.setPen(t.color("clip_text"))
                        p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, mark)
                if SHOTS.PROP in props_ and b - a > 70 and lh >= fm.height() + 4:  # a shot sent out: how it stands, in a tag
                    mark = o.shots.get(it["id"]) or SHOTS.tag_of(props_[SHOTS.PROP])
                    mw = fm.horizontalAdvance(mark) + 6
                    box = QtCore.QRectF(b - mw - 3, top + 3, mw, fm.height())
                    p.fillRect(box, t.color("lane", 170))
                    p.setPen(t.color("clip_text"))
                    p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, mark)
                retimed = SP.SPEED in props_ or "speed" in (props_.get(SP.ITEM_KEYS) or ())  # most items: no speed change, nothing more to look up
                silent = retimed and track["kind"] == "Audio" and SP.silent(it)
                if silent:  # sound left out at a speed: striped, its outline dashed below
                    p.fillRect(r, t.color("lane", 120))
                    p.fillRect(r, QtGui.QBrush(t.color("clip_edge", 150), QtCore.Qt.BrushStyle.FDiagPattern))
                if b - a >= 3:
                    p.setPen(QtGui.QPen(t.color("selected"), 2) if chosen else self.hair_pen(t.color("clip_edge")))
                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)  # an outline only (a waveform leaves its brush)
                    p.drawRect(r.adjusted(1, 1, -1, -1) if chosen else r.adjusted(0, 0, -1, -1))
                    if it["id"] in warned:  # a cue that breaks its track's broadcast standard: a warn outline inside
                        p.setPen(QtGui.QPen(t.color("warn"), 1.5))
                        p.drawRect(r.adjusted(2.5, 2.5, -2.5, -2.5) if chosen else r.adjusted(1, 1, -2, -2))
                if chosen and b - a >= 12:  # a chosen item's trim from the keys: bars outside its ends for a slide, inside for a slip
                    xa, xb = self.x_of(it["start"]), self.x_of(it["start"] + it["dur"])
                    for bx in ((xa + 2, xb - 5) if o.item_trim == "slip" else (xa - 4, xb + 1)):
                        if HEADER_W <= bx <= w:
                            p.fillRect(QtCore.QRectF(bx, top + 1, 3, lh - 3), t.color("selected"))
                if silent and not chosen and b - a >= 3:
                    p.setPen(self.hair_pen(t.color("text_dim"), QtCore.Qt.PenStyle.DashLine))
                    p.drawRect(r.adjusted(1, 1, -2, -2))
                if it.get("through") and not chosen and b - a >= 3:  # a through edit: dotted, plays on
                    left = (o.clip_color(items[items.index(it) - 1]) if o.color_by == "clip" else None) or lane_colour
                    p.fillRect(QtCore.QRectF(a - 1, top + 2, 2, lh - 5), left)
                    p.setPen(self.hair_pen(t.color("clip_edge"), QtCore.Qt.PenStyle.DotLine))
                    p.drawLine(QtCore.QPointF(a, top + 1), QtCore.QPointF(a, top + lh - 3))
                fx = ((it.get("props") or {}).get(COMPOSITE) or {}).get("effects")
                if fx and b - a > 18 and lh >= fm.height() + 4:  # effects on it: an fx mark at its top right
                    mark = "fx" if any(e.get("on", True) for e in fx) else TX.tr("fx off")
                    mw = fm.horizontalAdvance(mark) + 6
                    box = QtCore.QRectF(b - mw - 3, top + 3, mw, fm.height())
                    p.fillRect(box, t.color("lane", 170))
                    p.setPen(t.color("clip_text"))
                    p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, mark)
                    b = b - mw - 4
                graded = (it.get("props") or {}).get(CORRECTED)
                if graded and track["kind"] == "Video" and b - a > 18 and lh >= fm.height() + 4:
                    # A color correction on it: the Color tab's half disc at its top right
                    # (left of an fx mark), struck through while the correction is bypassed.
                    side = fm.height()
                    box = QtCore.QRectF(b - side - 9, top + 3, side + 6, side)
                    p.fillRect(box, t.color("lane", 170))
                    disc = QtCore.QRectF(0, 0, side - 4, side - 4)
                    disc.moveCenter(box.center())
                    ink = t.color("clip_text", 120 if graded.get("bypass") else 255)
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
                    p.setPen(QtGui.QPen(ink, 1.2))
                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                    p.drawEllipse(disc)
                    p.setBrush(ink)
                    p.drawPie(disc, 270 * 16, 180 * 16)
                    if graded.get("bypass"):
                        p.setPen(QtGui.QPen(t.color("clip_text"), 1.4))
                        p.drawLine(box.bottomLeft() + QtCore.QPointF(3, -2), box.topRight() + QtCore.QPointF(-3, 2))
                    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
                    self.grade_marks.append((box, it["id"], bool(graded.get("bypass"))))
                    b = b - side - 10
                off_by = (it.get("props") or {}).get(OUT_OF_SYNC)
                na = a  # where the name starts: after the out-of-sync tag, if there is one
                if off_by and not it.get("ghost") and lh >= fm.height() + 4:
                    # Out of sync with its linked pieces: the offset in red at its visible
                    # left edge (right-click: Move or Slip into sync).
                    tag = sync_offset_text(off_by, o.frame_flicks())
                    tw_ = fm.horizontalAdvance(tag) + 8
                    left = max(a, HEADER_W) + 2
                    if b - left > tw_ + 2:
                        box = QtCore.QRectF(left, top + 3, tw_, fm.height())
                        p.fillRect(box, QtGui.QColor("#c8352e"))
                        p.setPen(QtGui.QColor("white"))
                        p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, tag)
                        na = left + tw_ - 2
                if b - na > 24 and lh >= fm.height() + 4:
                    # A speed change: its label after the name
                    # (50%, a backwards arrow and 100%, Freeze; a sound item's way too).
                    tag = SP.label(it, track["kind"] == "Audio") if retimed else ""
                    tw_ = fm.horizontalAdvance(tag) + 8 if tag else 0
                    room = b - na - 8 - (tw_ + 4 if tw_ and b - na - 8 > tw_ + 28 else 0)
                    p.setPen(t.color("clip_text"))
                    stab = (it.get("props") or {}).get("editbrain.stabilize")
                    name = o.name_of(it) + (" · Stabilized" if isinstance(stab, dict) and stab.get("on", True) and track["kind"] == "Video" else "")
                    text = fm.elidedText(name, QtCore.Qt.TextElideMode.ElideRight, int(room))
                    nr = r if na == a else QtCore.QRectF(na, r.top(), max(r.right() - na, 0), r.height())
                    dy = 6 if o.multicam_of(it) is not None else 2
                    p.drawText(nr.adjusted(4, dy, -4, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop, text)
                    if tw_ and b - na - 8 > tw_ + 28:
                        box = QtCore.QRectF(nr.left() + 4 + fm.horizontalAdvance(text) + 6, nr.top() + dy, tw_, fm.height())
                        if box.left() >= HEADER_W:
                            p.fillRect(box, t.color("window", 220))
                            p.setPen(t.color("text_bright"))
                            p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, tag)
                            retimed = False  # said
                if retimed and not it.get("ghost"):
                    self.paint_speed_mark(p, t, fm, it, track, a, b, top, lh, w)
                mc = o.multicam_of(it)
                if mc is not None and b - a >= 4:  # a multicam piece: its angle's color on top, which angles are live under it below
                    idx, angles, live = mc
                    if idx is None:  # its angle gone from the group: plays nothing
                        p.setPen(QtGui.QPen(QtGui.QColor("#e5484d"), 2))
                        p.drawRect(r.adjusted(1, 1, -1, -1))
                    else:
                        p.fillRect(QtCore.QRectF(a, top + 1, b - a, 5), angle_colour(idx))
                        if track["kind"] == "Audio" and lh >= 16:
                            # Sound from another angle than the picture over it: for as long as
                            # it is, a line in the picture's angle color under its own band,
                            # with a square where that begins, edged so it reads on any color.
                            for s0, s1, over in o.picture_angles_over(it):
                                if over == idx:
                                    continue
                                xa, xb = max(self.x_of(s0), a, HEADER_W), min(self.x_of(s1), b)
                                if xb - xa < 3:
                                    continue
                                p.fillRect(QtCore.QRectF(xa, top + 6, xb - xa, 3), angle_colour(over))
                                if xb - xa >= 14:
                                    sq = QtCore.QRectF(xa + 2, top + 10, 8, 8)
                                    p.fillRect(sq, angle_colour(over))
                                    p.setPen(QtGui.QPen(t.color("text_bright"), 1))
                                    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                                    p.drawRect(sq.adjusted(0, 0, -1, -1))
                    if lh >= 18 and angles:
                        sw = min(18.0, max(3.0, (b - a - 8) / len(angles)))
                        for k, on in enumerate(live):
                            p.fillRect(QtCore.QRectF(a + 4 + k * sw, top + lh - 9, sw - 2, 5), angle_colour(k) if on else t.color("lane", 200))
                if it["start"] < 0 and track["id"] in workers:  # a Worker's music hanging off the front: a dashed left edge
                    p.setPen(QtGui.QPen(MR.pair_colour(o.pair), 2, QtCore.Qt.PenStyle.DashLine))
                    p.drawLine(QtCore.QPointF(HEADER_W + 1, top + 1), QtCore.QPointF(HEADER_W + 1, top + lh - 3))
                if it["id"] in o.markers_on:
                    self.paint_clip_markers(p, t, it, a, b, top, w)
                if it["id"] in o.automasks:
                    self.paint_automask(p, t, it, a, b, top, lh, w)
                if it["id"] in o.stab_conf:
                    self.paint_stab_conf(p, t, it, a, b, top, lh)
                rad = float(t.size("clip_radius"))
                if rad > 0 and b - a > 4:  # round ends: the corners given back to the lane, so each cut shows
                    self.round_ends(p, t, r, min(rad, (b - a) / 2, r.height() / 2), chosen)
            if track["id"] in mattes and not (track.get("props") or {}).get("editbrain.matte_shown"):  # a track matte's, not shown itself: dimmed
                p.fillRect(QtCore.QRectF(HEADER_W, top, w - HEADER_W, lh - 1), t.color("lane", 110))
            if track.get("provisional"):  # a track a drag would make: dashed, said so
                p.setPen(QtGui.QPen(t.color("selected"), 1.5, QtCore.Qt.PenStyle.DashLine))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(QtCore.QRectF(1, top + 1, w - 3, lh - 3))
                p.setPen(t.color("selected"))
                p.drawText(QtCore.QRectF(4, top, HEADER_W - 8, lh), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignRight, "new")
            if locked(track):  # locked: nothing on it changes, a fine hatch says so
                p.fillRect(QtCore.QRectF(HEADER_W, top, w - HEADER_W, lh - 1), QtGui.QBrush(t.color("clip_edge", 70), QtCore.Qt.BrushStyle.BDiagPattern))
            if track["id"] in o.silent:  # muted, or left out by a solo: dimmed
                p.fillRect(QtCore.QRectF(HEADER_W, top, w - HEADER_W, lh - 1), t.color("lane", 150))
            if track["id"] in workers:  # a Worker track: a tint of the pair's color, locked to the Boss
                p.fillRect(QtCore.QRectF(HEADER_W, top, w - HEADER_W, lh - 1), MR.pair_colour(o.pair, 28))
            for r in o.transitions.get(track["id"], []):
                self.paint_transition(p, t, fm, track, r, top, lh)
            for pt in o.points:  # the edit points chosen: a bar on each side taken hold of, the watched one's brightest
                if pt[0] == track["id"]:
                    x = round(self.x_of(o.point_now(pt)))
                    colour = t.color("text_bright") if pt == o.watch and len(o.points) > 1 else t.color("selected")
                    for want, bar in (("out", x - 4), ("in", x + 1)):
                        if pt[2] in (want, "both"):
                            p.fillRect(QtCore.QRectF(bar, top + 1, 3, lh - 3), colour)
                            if o.at_limit:
                                # The trim went as far as it can, or can't go: a bracket in the
                                # error color round each side taken (Avid's at a limit).
                                red, out = t.color("error"), -1 if want == "out" else 1
                                bx = bar - 3 if want == "out" else bar + 4
                                p.fillRect(QtCore.QRectF(bx, top + 1, 2, lh - 3), red)
                                for by in (top + 1, top + lh - 4):
                                    p.fillRect(QtCore.QRectF(min(bx, bx - 4 * out), by, 6, 2), red)
        for track, top, lh in lanes:  # over every lane: a bracket reaches the one below
            if track["kind"] == "Audio" and top + lh >= RULER_H and top <= h:
                self.paint_pairs(p, t, lanes, track, top, lh, lo, hi, w)
        self.paint_drawers(p, t, w, h, lo, hi)
        self.draw_stroke_drawers(p, t, w, h)
        self.paint_marks(p, t, w, h)
        self.paint_pair(p, t, lanes, w)
        if o.flash is not None and time.perf_counter() < o.flash[1]:  # where a snap took hold
            x = round(self.x_of(o.flash[0]))
            if HEADER_W <= x <= w:
                p.fillRect(QtCore.QRectF(x - 1, RULER_H, 2, h - RULER_H), t.color("snap"))
        if self.blade_hover is not None:  # where the Blade would cut
            at, every, lane_id = self.blade_hover
            x = round(self.x_of(at))
            if HEADER_W <= x <= w:
                p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1, QtCore.Qt.PenStyle.DashLine))
                for tr, top, lh in lanes:
                    if (every and tr["id"] not in o.tracks_off) or tr["id"] == lane_id:
                        p.drawLine(QtCore.QPointF(x + 0.5, top + 1), QtCore.QPointF(x + 0.5, top + lh - 1))
        if self.held and self.held[0] == "zoombox" and self.held[3] is not None:
            p.setPen(QtGui.QPen(t.color("selected"), 1, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(t.color("selected", 30))
            p.drawRect(self.held[3])
        if self.held and self.held[0] == "lasso" and self.held[3] is not None:  # the box being drawn
            p.setPen(QtGui.QPen(t.color("selected"), 1, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(t.color("selected", 30))
            p.drawRect(self.held[3])
        self.paint_super_lanes(p, t, lanes, fm, lo, hi)
        if not getattr(o, "past_end", False) and o.sequence:
            # Avid's way: the playhead stops at the sequence's end, so the room after it is
            # shaded and the end drawn, never shown as if it could be reached.
            # With the playhead allowed past the end, it is plain lane.
            ex = self.x_of(o.end_flicks())
            if ex < w:
                ex = max(ex, HEADER_W)
                p.fillRect(QtCore.QRectF(ex, RULER_H, w - ex, h - RULER_H), t.color("window", 175))
                p.fillRect(QtCore.QRectF(round(ex) - 1, RULER_H, 2, h - RULER_H), t.color("lane_edge"))
        self.paint_ruler(p, t, w)
        if clip.left() < HEADER_W:
            # Not for the playhead's strip alone: every track's buttons drawn again each
            # refresh of a play took a third of the canvas's drawing time.
            self.paint_headers(p, t, lanes, fm, h)
        if not clip.contains(self.rect()):
            # Part of the canvas repainted (the playhead's strip while playing): what can
            # be clicked outside it is as it was, only what is inside it is new.
            box = QtCore.QRectF(clip)
            def inside(hit):
                at = hit[0]
                return box.contains(at) if isinstance(at, QtCore.QPointF) else box.intersects(at)
            for k, was in was_hits.items():
                setattr(self, k, [hit for hit in was if not inside(hit)] + [hit for hit in getattr(self, k, []) if inside(hit)])
        x = self.x_of(o.shown_flicks())
        self.playhead_x = x if HEADER_W <= x <= w else None
        if HEADER_W <= x <= w:
            p.fillRect(QtCore.QRectF(round(x) - 1, 0, 2, h), t.color("playhead"))
            p.setBrush(t.color("playhead"))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x - 6, 0), QtCore.QPointF(x + 6, 0), QtCore.QPointF(x, 8)]))
        self.paint_drag(p, t, lanes, w, h)
        self.paint_stretch(p, t, lanes)

    def paint_drag(self, p, t, lanes, w, h):
        """What a drag will do, as the engine's Proposal says (the drag-and-drop plan's
        feedback): the tracks it lands on tinted, a line at its head (white where it
        snapped), with Insert an arrow on every track it pushes, where it would go
        outlined in red when it can't, the mode in a badge (lit while Ctrl flips it), and
        beside the pointer how far and where it lands, or why it can't."""
        o = self.owner
        d = o.drag
        if d is None or d["kind"] not in ("move", "drop") or not d.get("result"):
            return
        r = d["result"]
        frame = o.frame_flicks()
        valid = bool(r.get("valid"))
        sel = t.color("selected")
        landing = {i["track"] for i in r.get("items", []) if isinstance(i.get("track"), int)}
        rows = {tr["id"]: (top, lh) for tr, top, lh in lanes}
        for tid in landing:
            if tid in rows:
                top, lh = rows[tid]
                p.fillRect(QtCore.QRectF(0, top, HEADER_W, lh), t.color("selected", 60))
                p.fillRect(QtCore.QRectF(HEADER_W, top, w - HEADER_W, lh), t.color("selected", 22))
        if not valid:  # where it would have gone
            p.setPen(QtGui.QPen(QtGui.QColor("#d7443e"), 1.5, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            for i in r.get("items", []):
                if i.get("track") in rows:
                    top, lh = rows[i["track"]]
                    a, b = self.x_of(i["start"]), self.x_of(i["start"] + i["dur"])
                    p.drawRect(QtCore.QRectF(a, top + 2, max(b - a, 2), lh - 5))
        if r.get("at") is not None:
            x = self.x_of(r["at"])
            if HEADER_W <= x <= w:
                snapped = bool(r.get("snap"))
                p.fillRect(QtCore.QRectF(round(x) - (1 if snapped else 0), RULER_H, 2 if snapped else 1, h - RULER_H),
                           QtGui.QColor("white") if snapped else sel)
                if r.get("mode") == "insert" and valid:
                    p.setPen(QtCore.Qt.PenStyle.NoPen)
                    p.setBrush(sel)
                    for tid in r.get("ripple", []):
                        if tid in rows:
                            top, lh = rows[tid]
                            cy = top + lh / 2
                            p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x + 2, cy - 5), QtCore.QPointF(x + 9, cy), QtCore.QPointF(x + 2, cy + 5)]))
        fm = p.fontMetrics()
        # The mode badge, top left of the tracks: lit while Ctrl flips it.
        mode = r.get("mode") or ("insert" if o.insert_mode else "overwrite")
        flipped = (mode == "insert") != o.insert_mode
        badge = mode.upper() + (" · COPY" if d.get("duplicate") else "")
        br = QtCore.QRectF(HEADER_W + 6, RULER_H + 4, fm.horizontalAdvance(badge) + 12, fm.height() + 4)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("playhead") if flipped else t.color("button"))
        p.drawRoundedRect(br, 4, 4)
        p.setPen(t.color("window") if flipped else t.color("text"))
        p.drawText(br, QtCore.Qt.AlignmentFlag.AlignCenter, badge)
        # Beside the pointer: how far and where its head lands, or why it can't go.
        if valid:
            by = round((r.get("by") or 0) / frame)
            text = f"{'+' if by >= 0 else '-'}{o._timecode(abs(by))}  →  {o.timecode(round(r['at'] / frame))}"
            if d.get("kind") == "move" and r.get("track_step"):
                text += f"  ({r['track_step']:+d} track{'s' if abs(r['track_step']) != 1 else ''})"
        else:
            text = r.get("reason") or TX.tr("it can't go there")
        tw = min(fm.horizontalAdvance(text) + 14, w - 8)
        px, py = d.get("x", 0) + 16, (d.get("y") or RULER_H + 20) + 18
        tr_ = QtCore.QRectF(min(px, w - tw - 4), min(py, h - fm.height() - 10), tw, fm.height() + 6)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(20, 20, 20, 225))
        p.drawRoundedRect(tr_, 4, 4)
        p.setPen(QtGui.QColor("white") if valid else QtGui.QColor("#ff7a72"))
        p.drawText(tr_.adjusted(7, 0, -7, 0), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, int(tw - 14)))

    def drag_cursor(self, valid, mode, duplicate):
        """The pointer while moving pieces: an arrow with what the drag does beside it
        (a bar: overwrite; arrows apart: insert; a plus: a copy), or not allowed."""
        if not valid:
            return QtGui.QCursor(QtCore.Qt.CursorShape.ForbiddenCursor)
        k = self.owner.pointer_k()
        key = (mode, duplicate, k)
        cache = self.__dict__.setdefault("drag_cursors", {})
        if key not in cache:
            pm = QtGui.QPixmap(round(32 * k), round(32 * k))
            pm.fill(QtCore.Qt.GlobalColor.transparent)
            q = QtGui.QPainter(pm)
            q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            q.scale(k, k)
            arrow = QtGui.QPolygonF([QtCore.QPointF(*xy) for xy in ((1, 1), (1, 17), (5, 13), (8, 20), (10, 19), (7, 12), (13, 12))])
            q.setPen(QtGui.QPen(QtGui.QColor("black"), 1))
            q.setBrush(QtGui.QColor("white"))
            q.drawPolygon(arrow)
            q.setPen(QtGui.QPen(QtGui.QColor("black"), 1))
            q.setBrush(QtGui.QColor("white"))
            if mode == "insert":
                for pts in (((22, 22), (16, 25), (22, 28)), ((25, 22), (31, 25), (25, 28))):
                    q.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*xy) for xy in pts]))
                q.drawRect(QtCore.QRectF(23, 19, 1, 12))
            else:
                q.drawRect(QtCore.QRectF(19, 19, 9, 12))
            if duplicate:
                q.drawRect(QtCore.QRectF(12, 25, 6, 2))
                q.drawRect(QtCore.QRectF(14, 23, 2, 6))
            q.end()
            cache[key] = QtGui.QCursor(pm, round(k), round(k))
        return cache[key]

    def paint_ghost(self, p, t, fm, it, r):
        """The piece a drag from the source would cut in: see-through, a dashed outline,
        its clip's name."""
        p.save()
        p.fillRect(r, t.color("selected", 90))
        pen = QtGui.QPen(t.color("selected"), 1.5, QtCore.Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        if r.width() > 24 and r.height() >= fm.height() + 4:
            p.setPen(t.color("clip_text"))
            p.drawText(r.adjusted(4, 2, -4, 0), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop,
                       fm.elidedText(it.get("ghost_name") or self.owner.name_of(it) or TX.tr("Source"), QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 8)))
        p.restore()

    def band(self, r, top, lh):
        """A transition's band: across what plays of it, in the lower part of its lane
        (clicks above it are the clips')."""
        f = self.owner.frame_flicks()
        before, after = r["before"], r["after"]
        if self.owner.drag_band and self.owner.drag_band["row"] is r:
            before, after = self.owner.drag_band["before"], self.owner.drag_band["after"]
        a, b = self.x_of((r["cut"] - before) * f), self.x_of((r["cut"] + after) * f)
        h = max(BAND_MIN_H, round(lh * 0.4))
        return QtCore.QRectF(a, top + lh - h - 2, max(b - a, 3), h)

    def paint_transition(self, p, t, fm, track, r, top, lh):
        rect = self.band(r, top, lh)
        chosen = self.owner.chosen_transition == (track["id"], r["item"], r.get("edge", ""))
        p.fillRect(rect, t.color("transition", 210))
        p.setPen(QtGui.QPen(t.color("selected"), 2) if chosen else t.color("clip_edge"))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(rect.adjusted(1, 1, -1, -1) if chosen else rect.adjusted(0, 0, -1, -1))
        # A diagonal from corner to corner, as Avid draws one, and the kind's name.
        p.setPen(t.color("transition_text"))
        p.drawLine(rect.bottomLeft(), rect.topRight())
        name = TR.name_of(r, track["kind"] == "Audio")
        if r["shortened"]:
            name += " (short)"
        if rect.width() > 24 and rect.height() >= fm.height():
            text = fm.elidedText(name, QtCore.Qt.TextElideMode.ElideRight, int(rect.width() - 6))
            p.drawText(rect.adjusted(3, 0, -3, 0), QtCore.Qt.AlignmentFlag.AlignCenter, text)
        if r["shortened"]:  # a mark at its top corner: shorter than asked
            p.setBrush(t.color("error"))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            x, y = rect.right(), rect.top()
            p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x - 8, y), QtCore.QPointF(x, y), QtCore.QPointF(x, y + 8)]))

    def transition_at(self, pos):
        """(track, row, where) for a transition's band under the mouse: where is "left" or
        "right" for an edge, "body" for the rest; or None."""
        if pos.x() < HEADER_W or pos.y() < RULER_H:
            return None
        for track, top, lh in self.lanes():
            if not top <= pos.y() < top + lh:
                continue
            for r in self.owner.transitions.get(track["id"], []):
                rect = self.band(r, top, lh)
                if rect.top() <= pos.y() <= rect.bottom() and rect.left() - BAND_EDGE_PX <= pos.x() <= rect.right() + BAND_EDGE_PX:
                    if abs(pos.x() - rect.left()) <= BAND_EDGE_PX:
                        return track, r, "left"
                    if abs(pos.x() - rect.right()) <= BAND_EDGE_PX:
                        return track, r, "right"
                    return track, r, "body"
        return None

    def paint_wave(self, p, track, a, b, top, lh, t, scale=1.0, zoom=None):
        """An item's waveform between x a and b: the louder of each pixel's least and
        greatest sample at its level (the engine's), mirrored about the lane's center.
        Each tile is drawn once into an image at this zoom and height, and placed, clipped
        to the item; while its level is dragged, stretched about the center by `scale`
        until the engine's own is read again."""
        o = self.owner
        shift = o.left / o.fpp - HEADER_W  # pixel index = x + shift
        p0, p1 = math.floor(a + shift), math.ceil(b + shift)
        p.save()
        p.setClipRect(QtCore.QRectF(a, top, b - a, lh))
        if scale != 1.0:
            mid = top + lh / 2
            p.translate(0, mid)
            p.scale(1.0, min(scale, lh / 2))
            p.translate(0, -mid)
        for n, img in o.wave_tiles(track, p0 // TILE, (p1 - 1) // TILE, lh, t.color("waveform"), zoom).items():
            if img.height() == lh:
                p.drawPixmap(QtCore.QPointF(n * TILE - shift, top), img)
            else:  # the lane's height being dragged: the tiles it had, stretched to it
                p.drawPixmap(QtCore.QRectF(n * TILE - shift, top, TILE, lh), img, QtCore.QRectF(img.rect()))
        p.restore()

    def paint_level(self, p, t, fm, it, a, b, top, lh):
        """An item's level line, and its own level written at its top right when it has
        one (or the level is being dragged)."""
        o = self.owner
        db = o.level_db(it)
        y = self.level_y(db, top, lh)
        p.setPen(self.hair_pen(t.color("level")))
        p.drawLine(QtCore.QPointF(a + 1, y), QtCore.QPointF(b - 2, y))
        if (abs(db) >= 0.05 or (o.level_drag and it["id"] in o.level_drag["from"])) and lh >= fm.height() * 2 + 4:
            text = V.db_text(db)
            if fm.horizontalAdvance(text) + 8 <= b - a:
                p.setPen(t.color("level"))
                p.drawText(QtCore.QRectF(a + 4, top + 1, b - a - 8, lh - 4), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignTop, text)

    def paint_pan(self, p, t, fm, it, a, b, top, lh):
        """Where a sound item plays, at its bottom right, in the pan color: a short line
        from left to right with a mark at its pan (its own, else its role's or its
        track's), and before it its role (L, R...) or its own pan written (R50) when it
        has one."""
        r = self.pan_rect(a, b, top, lh)
        if r is None:
            return
        pan = self.owner.pan_of(it)
        y = r.center().y()
        colour = t.color("pan")
        p.setPen(colour)
        p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))
        p.drawLine(QtCore.QPointF(r.center().x(), y - 2), QtCore.QPointF(r.center().x(), y + 2))
        x = r.left() + (pan + 1) / 2 * r.width()
        p.fillRect(QtCore.QRectF(x - 1.5, r.top(), 3, r.height()), colour)
        own = (it.get("props") or {}).get(V.PAN)
        role = it.get("role")
        text = V.pan_text(own) if isinstance(own, (int, float)) else V.ROLE_SHORT.get(role, role) if role else ""
        if text and fm.horizontalAdvance(text) + PAN_W + 16 <= b - a:
            w = fm.horizontalAdvance(text) + 4
            p.drawText(QtCore.QRectF(r.left() - w - 3, r.top() - 4, w, r.height() + 8), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, text)

    def paint_pairs(self, p, t, lanes, track, top, lh, lo, hi, w):
        """A bracket from each piece with a role to the piece placed with it on the next
        sound lane down that has one too (a stereo pair's left to its right), at their
        shared start."""
        o = self.owner
        below = next(((tr, tp, h) for tr, tp, h in lanes if tp > top and tr["kind"] == "Audio"), None)
        if below is None or lh < LEVEL_MIN_H or below[2] < LEVEL_MIN_H:
            return
        theirs = {}
        for it in below[0]["items"]:
            link = (it.get("props") or {}).get(LINK)
            if link is not None and it.get("role"):
                theirs.setdefault(link, []).append(it)
        if not theirs:
            return
        p.setPen(QtGui.QPen(t.color("level"), 1.5))
        for it in track["items"]:
            if it["start"] >= hi or it["start"] + it["dur"] <= lo or not it.get("role"):
                continue
            for other in theirs.get((it.get("props") or {}).get(LINK), []):
                if other["start"] < it["start"] + it["dur"] and it["start"] < other["start"] + other["dur"]:
                    x = max(self.x_of(max(it["start"], other["start"])), HEADER_W) + 4
                    if x > w:
                        continue
                    y0, y1 = top + lh / 2, below[1] + below[2] / 2
                    p.drawLine(QtCore.QPointF(x + 3, y0), QtCore.QPointF(x, y0))
                    p.drawLine(QtCore.QPointF(x, y0), QtCore.QPointF(x, y1))
                    p.drawLine(QtCore.QPointF(x, y1), QtCore.QPointF(x + 3, y1))

    def marked(self, w):
        """(x of the in or None, x of the out or None, the marked stretch's left and
        right on screen): an in alone runs to the end, an out alone from the start."""
        o = self.owner
        mi, mo = o.marks()
        if mi is None and mo is None:
            return None
        a = self.x_of(mi if mi is not None else 0)
        b = self.x_of(mo if mo is not None else o.end_flicks())
        return (a if mi is not None else None, b if mo is not None else None, max(a, HEADER_W), min(b, w))

    def paint_marks(self, p, t, w, h):
        """The marked stretch tinted across the tracks, and a fine line from each mark
        down through every track."""
        m = self.marked(w)
        if m is None:
            return
        xi, xo, a, b = m
        if b > a:
            p.fillRect(QtCore.QRectF(a, RULER_H, b - a, h - RULER_H), t.color("marks", MK.TINT_ALPHA))
        for side, x in (("in", xi), ("out", xo)):
            if x is not None and HEADER_W <= x <= w:
                line = MK.colour(t, side)
                line.setAlpha(MK.LINE_ALPHA)
                p.fillRect(QtCore.QRectF(round(x), RULER_H, 1, h - RULER_H), line)

    def paint_ruler(self, p, t, w):
        o = self.owner
        p.fillRect(QtCore.QRectF(0, 0, w, TIME_H), t.color("ruler"))
        if o.side == "source":  # the Source tab: its ruler edged in the source monitor's color
            p.fillRect(QtCore.QRectF(0, TIME_H - 3, w, 3), t.color("source_monitor"))
        self.mark_flags = []
        m = self.marked(w)
        if m is not None:
            xi, xo, a, b = m
            if b > a:
                p.fillRect(QtCore.QRectF(a, 0, b - a, TIME_H), t.color("marks", MK.RULER_ALPHA))
        frame = o.frame_flicks()
        step = o.ruler_step()
        p.setPen(t.color("ruler_text"))
        p.setFont(self.owner.ctx.font("mono"))
        n0 = max(0, math.floor(self.flicks_at(HEADER_W) / step))
        n1 = math.ceil(self.flicks_at(w) / step) + 1
        minor = step / 5
        # The ticks and the timecodes along the bar's foot; on a low bar the ticks shorten
        # to leave the timecodes room, and on one too low for them only the ticks show.
        ascent = QtGui.QFontMetricsF(p.font()).ascent()
        tick = max(3.0, min(10.0, TIME_H - ascent - 3))
        labels = TIME_H - tick - 2 >= ascent - 1
        for n in range(n0, n1):
            at = n * step
            x = self.x_of(at)
            p.drawLine(QtCore.QPointF(x, TIME_H - tick), QtCore.QPointF(x, TIME_H))
            for k in range(1, 5):
                xm = self.x_of(at + k * minor)
                p.drawLine(QtCore.QPointF(xm, TIME_H - min(4.0, tick)), QtCore.QPointF(xm, TIME_H))
            if labels:
                p.drawText(QtCore.QPointF(x + 3, TIME_H - tick - 2), o.timecode(round(at / frame)))
        self.paint_render_bar(p, w)
        if m is not None:  # over the ticks: the marks, from below the playhead's head
            top = max(min(8, TIME_H // 2), TIME_H - 18)
            for side, x in (("in", xi), ("out", xo)):
                if x is not None and HEADER_W <= x <= w:
                    MK.flag(p, round(x) + (1 if side == "out" else 0), top, TIME_H - top, side, MK.colour(t, side))
                    self.mark_flags.append((side, MK.flag_rect(round(x), top, TIME_H - top, side)))
        hl = self.hair()
        p.fillRect(QtCore.QRectF(0, TIME_H - hl, w, hl), t.color("edge"))
        self.paint_marker_lane(p, t, w)
        p.fillRect(QtCore.QRectF(0, RULER_H - hl, w, hl), t.color("edge"))
        if o.foot():
            # The second timecode bar, along the foot: the same timecodes over the same
            # ticks, turned up toward the tracks.
            y = self.height() - TIME_H
            p.fillRect(QtCore.QRectF(HEADER_W, y, w - HEADER_W, TIME_H), t.color("ruler"))
            p.setPen(t.color("ruler_text"))
            p.setFont(self.owner.ctx.font("mono"))
            for n in range(n0, n1):
                at = n * step
                x = self.x_of(at)
                p.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(x, y + tick))
                for k in range(1, 5):
                    xm = self.x_of(at + k * minor)
                    p.drawLine(QtCore.QPointF(xm, y), QtCore.QPointF(xm, y + min(4.0, tick)))
                if labels:
                    p.drawText(QtCore.QPointF(x + 3, y + tick + ascent), o.timecode(round(at / frame)))
            p.fillRect(QtCore.QRectF(0, y, w, hl), t.color("edge"))

    def paint_render_bar(self, p, w):
        """The render bar along the ruler's foot: green rendered, yellow may drop frames,
        red will; striped while rendering or queued. Nothing where it plays live."""
        o = self.owner
        self.render_hits = []
        if o.side != "record" or not getattr(o, "render_bar_shown", True):
            return
        for s in getattr(o, "render_stretches", []):
            a, b = max(self.x_of(s["from"]), HEADER_W), min(self.x_of(s["to"]), w)
            if b <= a:
                continue
            r = QtCore.QRectF(a, TIME_H - BAR_H, max(b - a, 1.0), BAR_H)
            colour = QtGui.QColor(BAR_COLOURS.get(s["state"], "#888888"))
            if s["state"] in ("rendering", "queued"):
                p.fillRect(r, QtGui.QBrush(colour, QtCore.Qt.BrushStyle.BDiagPattern))
            else:
                p.fillRect(r, colour)
            self.render_hits.append((r.adjusted(0, -3, 0, 2), s))

    def render_tip(self, pos):
        """The render bar's stretch under the mouse, said."""
        for r, s in getattr(self, "render_hits", []):
            if r.contains(QtCore.QPointF(pos)):
                o = self.owner
                f = o.frame_flicks()
                span = f"{o.timecode(round(s['from'] / f))} to {o.timecode(round(s['to'] / f))}"
                return f"<b>{s['why'][:1].upper() + s['why'][1:]}</b><br>{span}<br><span style='color:#8a8a8a'>Right-click the ruler to render or delete renders</span>"
        return None

    def paint_marker_lane(self, p, t, w):
        """The Markers lane under the ruler: the sequence's markers as flags, their names
        beside them where there is room."""
        o = self.owner
        p.fillRect(QtCore.QRectF(HEADER_W, TIME_H, w - HEADER_W, MARK_H), t.color("lane"))
        font = o.ctx.font("ui")
        fm = QtGui.QFontMetrics(font)
        p.setFont(font)
        rows = sorted((r for r in o.marker_rows if r["kind"] == "sequence"), key=lambda r: r["at"])
        for n, row in enumerate(rows):
            at = row["at"]
            if self.held and self.held[0] == "marker" and self.held[1]["id"] == row["id"] and self.held[3] is not None:
                at = self.held[3]
            x = self.x_of(at)
            if not HEADER_W - 8 <= x <= w + 8:
                continue
            r = MR.flag(p, x, TIME_H + 2, MARK_H - 4, MR.colour(row["colour"]))
            self.marker_hits.append((r, row, "flag"))
            if row.get("name"):
                room = (self.x_of(rows[n + 1]["at"]) if n + 1 < len(rows) else w) - r.right() - 6
                if room > fm.horizontalAdvance("Ab…"):
                    p.setPen(t.color("ruler_text"))
                    p.drawText(QtCore.QRectF(r.right() + 1, TIME_H, room, MARK_H), QtCore.Qt.AlignmentFlag.AlignVCenter,
                               fm.elidedText(row["name"], QtCore.Qt.TextElideMode.ElideRight, int(room)))
        p.fillRect(QtCore.QRectF(0, TIME_H, HEADER_W, MARK_H), t.color("header"))
        p.setPen(t.color("text_dim"))
        p.drawText(QtCore.QRectF(SOURCE_W + 6, TIME_H, HEADER_W - SOURCE_W - 8, MARK_H), QtCore.Qt.AlignmentFlag.AlignVCenter, TX.tr("Markers"))

    def paint_thumbs(self, p, it, r):
        """An item's pictures, as Settings > Timeline > Video thumbnails says: one at its
        head, its head and tail, or side by side along it from its head (so scrolling
        never changes which frames), each the lane's height, under its name. Frames not
        made yet are asked for after the redraw."""
        o = self.owner
        src = it.get("source")
        if not (isinstance(src, dict) and "Clip" in src):
            return
        clip, shift = src["Clip"]["clip"], 0
        if clip in o.multicams:  # a multicam piece: the pictures of the clip its angle plays (the engine says which)
            plays = it.get("angle_clip") or {}
            clip, shift = plays.get("clip"), plays.get("offset", 0)
            if not clip:
                return
        th = r.height() - 2
        aspect = o.thumb_aspect.get(clip, 16 / 9)
        tw = max(8.0, th * aspect)
        x0 = self.x_of(it["start"])  # the head, even when scrolled off
        left, right = max(r.left() + 1, HEADER_W), r.right() - 1
        if right - left < 2:
            return
        dpr = self.devicePixelRatioF()
        width = min(640, max(64, int(-(-th * aspect * dpr // 32)) * 32))
        f = o.frame_flicks()
        spots = []  # (x, flicks into the clip)
        if o.thumbs == "continuous":
            k, xs = max(0, int((left - x0) // tw)), []
            while x0 + k * tw < right:
                xs.append((x0 + k * tw, it["start"] + round(k * tw * o.fpp)))
                k += 1
            spots = list(zip([x for x, _ in xs], SP.sources_at(it, [t for _, t in xs])))  # a retimed item's: asked together, and kept
        else:
            spots.append((x0, it["source_in"]))
            if o.thumbs == "head_tail" and (r.right() - x0) >= 2 * tw:
                spots.append((r.right() - 1 - tw, SP.source_at(it, it["start"] + it["dur"] - round(f))))
        p.save()
        p.setClipRect(QtCore.QRectF(left, r.top() + 1, right - left, th))
        for x, at in spots:
            at = int((at + shift) // f * f)  # on a frame, so neighboring redraws share it
            if at < 0:
                continue  # before the angle's clip starts
            img = o.thumb(clip, at, width)
            if img is not None:
                p.drawImage(QtCore.QRectF(x, r.top() + 1, tw, th), img)
        p.restore()
        # The name stays readable over them.
        p.fillRect(QtCore.QRectF(left, r.top() + 1, right - left, min(th, self.fontMetrics().height() + 2)), self.owner.ctx.theme.color("lane", 120))

    def paint_clip_markers(self, p, t, it, a, b, top, w):
        """A clip's markers on an item playing it: a dot on its top edge at each."""
        for row in self.owner.markers_on.get(it["id"], []):
            x = self.x_of(row["at"])
            if a - 1 <= x <= b + 1 and HEADER_W <= x <= w:
                r = MR.dot(p, x, top + 5, max(3, round(3.5 * TEXT_K)), MR.colour(row["colour"]))
                self.marker_hits.append((r, row, "dot"))

    def paint_automask(self, p, t, it, a, b, top, lh, w):
        """An item's automatic masks: a strip along its foot where it has mattes, a tick on
        its top edge at each clicked frame."""
        ticks, spans = self.owner.automasks[it["id"]]
        foot = top + lh - 6
        p.fillRect(QtCore.QRectF(a, foot, b - a, 4), t.color("lane", 200))
        for lo, hi in spans:
            x0, x1 = max(a, self.x_of(lo)), min(b, self.x_of(hi))
            if x1 > x0:
                p.fillRect(QtCore.QRectF(x0, foot, x1 - x0, 4), t.color("info"))
        for f in ticks:
            x = self.x_of(f)
            if a - 1 <= x <= b + 1 and HEADER_W <= x <= w:
                p.fillRect(QtCore.QRectF(x - 1, top + 2, 2, 10), t.color("ok"))

    def paint_stab_conf(self, p, t, it, a, b, top, lh):
        """A stabilized item's analysis: a thin strip along its foot, how sure it was (ok),
        red where it dropped below half."""
        foot = top + lh - 3
        for lo, hi, conf in self.owner.stab_conf[it["id"]]:
            x0, x1 = max(a, self.x_of(lo)), min(b, self.x_of(hi))
            if x1 > x0:
                p.fillRect(QtCore.QRectF(x0, foot, x1 - x0, 2), t.color("ok" if conf >= 0.5 else "danger"))

    def paint_pair(self, p, t, lanes, w):
        """The relative sync pair: ◆B on the Boss's item, ◆W on the Worker's track at
        its hit, a dashed line between, and how far apart they are."""
        pair = self.owner.pair
        if not pair:
            self.paint_waiting_boss(p, t, lanes, w)
            return
        c = MR.pair_colour(pair)
        where = {tr["id"]: (top, lh) for tr, top, lh in lanes}
        ends = []
        for letter, track, at, mid in (("B", pair["boss_track"], pair["boss_at"], pair["boss"]), ("W", pair["worker_track"], pair["worker_at"], pair["worker"])):
            if track not in where:
                continue
            top, lh = where[track]
            x, y = self.x_of(at), top + lh / 2
            ends.append((x, y))
            if HEADER_W <= x <= w and top + lh >= RULER_H:
                r = MR.diamond(p, x, y, max(6, round(7 * TEXT_K)), c, letter, self.owner.ctx.font("ui"))
                self.marker_hits.append((r, {"id": mid, "kind": "boss" if letter == "B" else "worker", "pair": pair}, "pair"))
        if len(ends) == 2:
            (x0, y0), (x1, y1) = ends
            s = max(6, round(7 * TEXT_K))
            p.save()
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.setClipRect(QtCore.QRectF(HEADER_W, RULER_H, w - HEADER_W, self.height() - RULER_H))
            p.setPen(QtGui.QPen(c, 1.5, QtCore.Qt.PenStyle.DashLine))
            down = 1 if y1 > y0 else -1
            p.drawLine(QtCore.QPointF(x0, y0 + down * s), QtCore.QPointF(x1, y1 - down * s))
            apart = round((pair["worker_at"] - pair["boss_at"]) / self.owner.frame_flicks())
            text = TX.trn("hit locked · {n} frame apart", "hit locked · {n} frames apart", abs(apart))
            fm = QtGui.QFontMetrics(self.owner.ctx.font("ui"))
            tag = QtCore.QRectF(max(x0, x1) + s + 4, (y0 + y1) / 2 - fm.height() / 2 - 1, fm.horizontalAdvance(text) + 8, fm.height() + 2)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("window", 220))
            p.drawRoundedRect(tag, 3, 3)
            p.setPen(c)
            p.drawText(tag, QtCore.Qt.AlignmentFlag.AlignCenter, text)
            p.restore()

    def paint_waiting_boss(self, p, t, lanes, w):
        """A Boss set but not yet tied: its ◆B on its item, saying it waits for the Worker."""
        self.waiting_boss = None
        boss = getattr(self.owner.ctx._shell, "pending_boss", None)
        if not boss:
            return
        item, at = boss
        lane = next(((top, lh) for tr, top, lh in lanes if any(i["id"] == item for i in tr.get("items", []))), None)
        if lane is None:
            return
        top, lh = lane
        x, y = self.x_of(at), top + lh / 2
        if not (HEADER_W <= x <= w and top + lh >= RULER_H):
            return
        c = MR.pair_colour(None)
        s = max(6, round(7 * TEXT_K))
        self.waiting_boss = MR.diamond(p, x, y, s, c, "B", self.owner.ctx.font("ui"))
        text = TX.tr("Boss · waiting for the Worker")
        fm = QtGui.QFontMetrics(self.owner.ctx.font("ui"))
        tag = QtCore.QRectF(x + s + 4, y - fm.height() / 2 - 1, fm.horizontalAdvance(text) + 8, fm.height() + 2)
        p.save()
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("window", 220))
        p.drawRoundedRect(tag, 3, 3)
        p.setPen(c)
        p.drawText(tag, QtCore.Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def marker_at(self, pos):
        """(rect, row, what) for the marker drawn under the mouse: what is "flag" (a
        sequence marker), "dot" (a clip marker) or "pair" (the Boss or the Worker)."""
        for hit in reversed(getattr(self, "marker_hits", [])):
            if hit[0].contains(QtCore.QPointF(pos)):
                return hit
        return None

    def marker_tip(self, row):
        o = self.owner
        if row["kind"] in ("boss", "worker"):
            pair = row["pair"]
            at = pair["boss_at"] if row["kind"] == "boss" else pair["worker_at"]
            who = TX.tr("Boss: the picture's action") if row["kind"] == "boss" else TX.tr("Worker: the music's hit, its tracks sliding to keep it there")
            return f"<b>{who}</b> · {o.timecode(round(at / o.frame_flicks()))}<br><span style='color:#8a8a8a'>Right-click for the pair's color, or to break it</span>"
        return MR.tip(row, o.timecode(round(row["at"] / o.frame_flicks())))

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:  # a mark's flag: its timecode; a marker: its name and note
            col = self.column_button_at(QtCore.QPointF(e.pos()))
            if col is not None:
                state = self.owner.column_state(col)
                QtWidgets.QToolTip.showText(e.globalPos(), TX.tr(COLUMN_TIPS[col][0 if state == "all" else 1]), self)
                return True
            said = self.render_tip(e.pos())
            if said:
                QtWidgets.QToolTip.showText(e.globalPos(), said, self)
                return True
            side = MK.at(getattr(self, "mark_flags", []), e.pos())
            if side is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), self.mark_text(side), self)
                return True
            hit = self.marker_at(e.pos())
            if hit is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), self.marker_tip(hit[1]), self)
                return True
            graded = next((g for g in getattr(self, "grade_marks", []) if g[0].contains(QtCore.QPointF(e.pos()))), None)
            if graded is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), TX.tr("Color corrected, the correction bypassed") if graded[2] else TX.tr("Color corrected"), self)
                return True
            said = self.word_tip(e.pos())
            if said:
                self.saying = said
                QtWidgets.QToolTip.showText(e.globalPos(), said, self)
                return True
        elif e.type() == QtCore.QEvent.Type.MouseMove and getattr(self, "saying", None) and QtWidgets.QToolTip.isVisible():
            # A word's tip showing: it follows the mouse from word to word.
            said = self.word_tip(e.position().toPoint())
            if said != self.saying:
                self.saying = said
                if said:
                    QtWidgets.QToolTip.showText(e.globalPosition().toPoint(), said, self)
                else:
                    QtWidgets.QToolTip.hideText()
        return super().event(e)

    def paint_speed_mark(self, p, t, fm, it, track, a, b, top, lh, w):
        """A retimed item whose label isn't showing after its name (its start scrolled
        off the left when zoomed in close, the item too narrow, or the track too low):
        the label at the right edge of what shows of it, cut to fit; where even that has
        no room, a bright corner at its top left. Every retimed item says so at every zoom."""
        left, right = max(a, HEADER_W), min(b, w)
        if right - left < 3:
            return
        r = SP.rate(it)
        if r is not None and r[0] and not SP.ramp(it) and abs(abs(r[0] / r[1]) - 1) < 0.005:
            # Within half a percent of 100% (the 100.1% a sequence converted from Avid
            # gives sound brought in at film speed): said after the name where there is
            # room, never over it (every such effect's name was covered).
            return
        tag = SP.label(it, track["kind"] == "Audio")
        room = right - left - 6
        if lh >= fm.height() + 4 and room >= fm.horizontalAdvance("50%") + 8:
            text = fm.elidedText(tag, QtCore.Qt.TextElideMode.ElideRight, int(room - 8))
            bw = fm.horizontalAdvance(text) + 8
            box = QtCore.QRectF(max(left + 3, right - 3 - bw), top + 2, bw, fm.height())  # at its right: over the end of the name, not its start
            p.fillRect(box, t.color("window", 235))
            p.setPen(t.color("text_bright"))
            p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, text)
            return
        side = min(8.0, right - left, lh - 2)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_bright"))
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(left, top + 1), QtCore.QPointF(left + side, top + 1), QtCore.QPointF(left, top + 1 + side)]))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    def word_at(self, pos):
        """What is said under the mouse, from the clip's transcript: {"track", "item",
        "media", "transcript", "base" (where the file's time 0 falls), "word" (its index, or
        None), "sentence"}; None off a transcribed clip."""
        hit = self.item_at(QtCore.QPointF(pos))
        if hit is None:
            return None
        track, it = hit
        if SP.rate(it) is not None:  # retimed: its words aren't where the transcript puts them
            return None
        media = (it.get("plays") or {}).get("media")
        tr = TRX.glance(self.owner.ctx.engine, media)
        if not tr:
            return None
        base = WO.item_base(it)
        got = TRX.at(tr, (self.flicks_at(pos.x()) - base) / FLICKS_PER_SECOND)
        return dict(got, track=track, item=it, media=media, transcript=tr, base=base)

    def word_tip(self, pos):
        """What is said under the mouse, from the clip's transcript: the sentence, the word
        under the mouse marked, and where; None where nothing is said or Settings ▸
        Timeline ▸ Word tips is off."""
        o = self.owner
        if not o.word_tips:
            return None
        got = self.word_at(pos)
        if got is None or got["sentence"] is None:
            return None
        track, it, tr, base = got["track"], got["item"], got["transcript"], got["base"]
        text = TRX.sentence_text(tr, got["sentence"], got["word"], ("<b><u>", "</u></b>"))
        where = ""
        if got["word"] is not None:
            w = tr["words"][got["word"]]
            at = base + round(w["start"] * FLICKS_PER_SECOND)
            where = f"{html.escape(o.name_of(it))} · {track['name']} · {o.timecode(round(at / o.frame_flicks()))}"
            if w.get("p", 1) < 0.5:
                where += " · " + TX.tr("heard unsure")
        return f"<p style='max-width:520px'>\u201c{text}\u201d</p>" + (f"<span style='color:#8a8a8a'>{where}</span>" if where else "")

    def mark_text(self, side):
        """A mark's timecode, as its flag's tip says it: the out as the last frame in."""
        o = self.owner
        f = o.frame_flicks()
        mi, mo = o.marks()
        return f"IN {o.timecode(round(mi / f))}" if side == "in" else f"OUT {o.timecode(math.ceil(mo / f - 1e-6) - 1)}"

    def paint_super_lanes(self, p, t, lanes, fm, lo, hi):
        """What a collapsed super track's lane shows of its other tracks, over its top
        track's own pieces: a piece of theirs where the top track has none (dimmer, by
        its name), and each cut only some of the tracks have as a short tick at the
        lane's foot, where a cut they all have runs the lane's height."""
        o = self.owner
        for track, top, lh in lanes:
            ln = o.fold.lane(track["id"])
            if ln is None:
                continue
            by_id = {t["id"]: t for t in o.lane_tracks(track["id"])}
            for a, b, tid, item in ln["segments"]:
                if tid == ln["lead"] or b < lo or a > hi or tid not in by_id:
                    continue
                of = by_id[tid]
                it = o.item_in(of, item)
                if it is None:
                    continue
                r = QtCore.QRectF(self.x_of(a), top + 1, max(1.0, (b - a) / o.fpp), lh - 3)
                p.fillRect(r, (o.color_of(of) or lane_kind_colour(t, of["kind"])).darker(140))
                name = o.name_of(it)
                if name and r.width() > 24:
                    p.setPen(t.color("text_dim"))
                    p.drawText(r.adjusted(4, 0, -2, 0), QtCore.Qt.AlignmentFlag.AlignVCenter, fm.elidedText(name, QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 6)))
            p.setPen(QtGui.QPen(t.color("header_text"), 1))
            for at in ln["of"]["partial"]:
                if lo <= at <= hi:
                    x = round(self.x_of(at))
                    p.drawLine(QtCore.QPointF(x, top + lh * 0.6), QtCore.QPointF(x, top + lh - 2))

    def paint_headers(self, p, t, lanes, fm, h):
        p.fillRect(QtCore.QRectF(0, RULER_H, HEADER_W, h - RULER_H), t.color("header"))
        mattes = self.owner.matte_tracks()
        p.setFont(self.owner.ctx.font("ui"))
        for track, top, lh in lanes:
            if top + lh < RULER_H or top > h:
                continue
            p.fillRect(QtCore.QRectF(0, top + lh - self.hair(), HEADER_W, self.hair()), t.color("edge"))
            if self.owner.pair and track["id"] in self.owner.pair["tracks"]:
                self.paint_worker_header(p, t, fm, track, top, lh)
            c = self.owner.color_of(track)
            if c is not None:
                p.fillRect(QtCore.QRectF(SOURCE_W, top, 4, lh - 1), c)
            right = HEADER_W - 4
            two = self.two_lines(track, lh)
            small = QtGui.QFont(p.font())
            small.setPointSizeF(max(6.0, small.pointSizeF() * 0.8))
            for which, r in self.header_buttons(track, top, lh):
                right = min(right, r.left() - 3)
                if which == "mode":  # T: the drawer shows the track's own keys (its mix); C: its clips'
                    mine = KF.track_keys(track, self.owner.drawer_view())
                    ink = self.header_button(p, t, r, False, t.color("header_text", 70))
                    p.save()
                    p.setFont(small)
                    p.setPen(ink)
                    p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, "T" if mine else "C")
                    p.restore()
                    continue
                if which == "paint":
                    on = bool(self.owner.stroke_drawer_of(track))
                    self.paint_brush_mark(p, r, self.header_button(p, t, r, on, t.color("header_text", 70)))
                    continue
                if which == "keys":
                    on = bool(self.owner.drawer_of(track))
                else:
                    on = locked(track) if which == "lock" else track["id"] in (self.owner.muted if which == "mute" else self.owner.soloed)
                fill = t.color("header_text", 70) if which == "keys" else t.color("selected") if which == "lock" else t.color(which)
                ink = self.header_button(p, t, r, on, fill)
                if which == "keys":
                    self.paint_keys_mark(p, r, ink, on)
                elif which == "lock":
                    self.paint_padlock(p, r, ink)
                else:
                    p.save()
                    p.setFont(small)
                    p.setPen(ink)
                    p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, "M" if which == "mute" else "S")
                    p.restore()
            # Its box, as the source side's: filled while its selector is on.
            box = self.track_box(track, top, lh)
            on = track["id"] not in self.owner.tracks_off
            if on:
                p.fillRect(box, t.color("source_on"))
            p.setPen(t.color("header_text") if on else t.color("text_dim"))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(box.adjusted(0, 0, -1, -1))
            lane = self.owner.fold.group(track["id"])  # a collapsed super track: one header for its tracks
            p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, "S" if lane is not None else track["label"])
            # Its name after the box, if it has one of its own and there is room.
            p.setPen(t.color("text_dim") if track["id"] in self.owner.silent else t.color("header_text"))
            x = box.right() + 5
            if track["id"] in mattes and right - x >= fm.horizontalAdvance("matte") + 4:  # something's track matte: not shown itself
                p.setPen(t.color("text_dim"))
                w = fm.horizontalAdvance("matte")
                p.drawText(QtCore.QRectF(right - w, top, w, lh / 2 if two else lh), QtCore.Qt.AlignmentFlag.AlignVCenter, "matte")
                right -= w + 4
                p.setPen(t.color("header_text"))
            lang = (track.get("props") or {}).get("editbrain.language") if track["kind"] == "Caption" else None
            if lang and track["name"] == track["label"] and right - x >= fm.horizontalAdvance(lang) + 2:  # a caption track: its language
                p.setPen(t.color("text_dim"))
                p.drawText(QtCore.QRectF(x, top, right - x, lh), QtCore.Qt.AlignmentFlag.AlignVCenter, lang)
                p.setPen(t.color("header_text"))
            if (lane is not None or track["name"] != track["label"]) and right - x >= fm.horizontalAdvance("Ab…"):
                said = lane["label"] if lane is not None else track["name"]
                name = fm.elidedText(said, QtCore.Qt.TextElideMode.ElideRight, int(right - x))
                p.drawText(QtCore.QRectF(x, top, right - x, lh / 2 if two else lh), QtCore.Qt.AlignmentFlag.AlignVCenter, name)
            if two:  # the track's own pan, under its name and its buttons, the header's width
                p.setPen(t.color("text_dim"))
                pan = fm.elidedText("pan " + V.pan_text(V.number(track.get("props"), V.PAN, 0.0)), QtCore.Qt.TextElideMode.ElideRight, HEADER_W - SOURCE_W - 12)
                p.drawText(QtCore.QRectF(SOURCE_W + 8, top + lh / 2, HEADER_W - SOURCE_W - 12, lh / 2), QtCore.Qt.AlignmentFlag.AlignVCenter, pan)
        self.paint_drawer_headers(p, t, fm, h)
        self.draw_stroke_drawer_headers(p, t, fm, h)
        for name, rect in self.source_buttons():
            self.paint_source(p, t, name, rect, h)
        if self.held and self.held[0] == "source" and self.held[3]:  # being dragged: it follows the mouse
            y = self.held[3]
            self.paint_source(p, t, self.held[1], self.source_rect(y - 9, 18), h)
        hl = self.hair()
        p.fillRect(QtCore.QRectF(SOURCE_W - hl, RULER_H, hl, h - RULER_H), t.color("edge"))
        p.fillRect(QtCore.QRectF(HEADER_W - hl, RULER_H, hl, h - RULER_H), t.color("edge"))
        p.fillRect(QtCore.QRectF(0, 0, HEADER_W, RULER_H), t.color("header"))
        if self.owner.foot():
            p.fillRect(QtCore.QRectF(0, h - TIME_H + hl, HEADER_W, TIME_H - hl), t.color("header"))
        self.paint_column_buttons(p, t)

    def column_buttons(self):
        """[(column, rect)]: a button over each column of the track headers (the source
        tracks, the record selectors, the locks, M and S), in the strip above the first
        track: all on, or all off when all are."""
        o = self.owner
        if o.side == "source" or not o.tracks:
            return []
        y = TIME_H + (MARK_H - BUTTON_W) / 2
        w = min(BOX_W, SOURCE_W - 4)
        out = [("record", QtCore.QRectF(SOURCE_W + 6, y, min(BOX_W, HEADER_W - SOURCE_W - 10), BUTTON_W))]
        if o.source_names:
            out.insert(0, ("source", QtCore.QRectF((SOURCE_W - w) / 2, y, w, BUTTON_W)))
        names = ("mode", "keys", "lock", "mute", "solo")
        for i, n in enumerate(names):
            if n in ("lock", "mute", "solo"):
                out.append((n, QtCore.QRectF(HEADER_W - (len(names) - i) * (BUTTON_W + BUTTON_GAP) - 2, y, BUTTON_W, BUTTON_W)))
        return out

    def column_button_at(self, pos):
        return next((c for c, r in self.column_buttons() if r.adjusted(-1, -1, 1, 1).contains(pos)), None)

    def paint_column_buttons(self, p, t):
        o = self.owner
        small = QtGui.QFont(p.font())
        small.setPointSizeF(max(6.0, small.pointSizeF() * 0.75))
        for col, r in self.column_buttons():
            state = o.column_state(col)
            if col in ("source", "record"):
                if state == "all":
                    p.fillRect(r, t.color("source_on"))
                p.setPen(t.color("header_text") if state != "none" else t.color("text_dim"))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(r.adjusted(0, 0, -1, -1))
                p.save()
                p.setFont(small)
                p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, TX.tr("All"))
                p.restore()
                continue
            fill = t.color("selected") if col == "lock" else t.color(col)
            ink = self.header_button(p, t, r, state == "all", fill)
            if col == "lock":
                self.paint_padlock(p, r, ink)
            else:
                p.save()
                p.setFont(small)
                p.setPen(ink)
                p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, "M" if col == "mute" else "S")
                p.restore()

    def paint_worker_header(self, p, t, fm, track, top, lh):
        """A Worker track's header: striped in the pair's color, a lock and "Worker" at
        its right (it slides with the Boss, never cut)."""
        c = MR.pair_colour(self.owner.pair)
        r = QtCore.QRectF(SOURCE_W, top, HEADER_W - SOURCE_W, lh - 1)
        p.fillRect(r, QtGui.QBrush(MR.pair_colour(self.owner.pair, 70), QtCore.Qt.BrushStyle.BDiagPattern))
        text = TX.tr("Worker")
        tw = fm.horizontalAdvance(text)
        x = HEADER_W - tw - 8
        if lh < fm.height() + 2 or x - 14 < SOURCE_W + BOX_W + 10:
            return
        y = top + lh - fm.height() - 2 if self.two_lines(track, lh) or lh >= 2 * fm.height() + 4 else top + (lh - fm.height()) / 2
        p.setPen(c)
        p.drawText(QtCore.QRectF(x, y, tw + 4, fm.height()), QtCore.Qt.AlignmentFlag.AlignVCenter, text)
        # The lock: a body and a shackle.
        lx, ly = x - 12, y + fm.height() / 2
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(c, 1.3))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawArc(QtCore.QRectF(lx + 1.5, ly - 5.5, 6, 7), 0, 180 * 16)
        p.setBrush(c)
        p.drawRect(QtCore.QRectF(lx, ly - 1.5, 9, 6))
        p.restore()

    def track_box(self, track, top, lh):
        """A record track's box in its header: at the record column's left, after its
        color (on the first line of a sound track's two)."""
        line = lh / 2 if self.two_lines(track, lh) else lh
        hh = min(line - 4, 18 * TEXT_K)
        return QtCore.QRectF(SOURCE_W + 6, top + (line - hh) / 2, min(BOX_W, HEADER_W - SOURCE_W - 10), hh)

    def source_rect(self, top, hh):
        """A source track's box at this height: centered in the source column, as wide as a
        record track's (the column narrower: as wide as it leaves)."""
        w = min(BOX_W, SOURCE_W - 4)
        return QtCore.QRectF((SOURCE_W - w) / 2, top, w, hh)

    def ruler_edge(self, pos):
        """Whether the mouse is on the time bar's bottom edge (the line over the Markers
        lane), to drag its height; never while its height is locked."""
        return not self.owner.ruler_locked and TIME_H - EDGE <= pos.y() <= TIME_H + 1 and not MK.at(getattr(self, "mark_flags", []), pos.toPoint())

    def column_edge(self, pos):
        """"source" or "record" for the edge of the column under the mouse (the line
        between them, or the headers' right edge), to drag its width, or None."""
        x = pos.x()
        if abs(x - SOURCE_W) <= COLUMN_PX:
            return "source"
        if HEADER_W - COLUMN_PX - 1 <= x <= HEADER_W + 1:
            return "record"
        return None

    def two_lines(self, track, lh):
        """Whether a track's header has two lines: a sound track's name and buttons over
        its pan, when tall enough."""
        return track["kind"] == "Audio" and lh >= 2 * max(QtGui.QFontMetrics(self.owner.ctx.font("ui")).height(), BUTTON_W + 2)

    def header_buttons(self, track, top, lh):
        """[("mode"|"keys"|"lock"|"mute"|"solo", rect)] in a track's header, at its right,
        beside its name (none in a lane too short for them): its T or C (its drawer showing the
        track's own keys, or its clips'), its keyframe drawer's
        triangle, its lock, M and S, each as big as the others with room between."""
        if lh < BUTTON_W + 2:
            return []
        line = lh / 2 if self.two_lines(track, lh) else lh
        y = top + (line - BUTTON_W) / 2
        # A track's drawer shows its own keys (a sound track's mix, a picture track's
        # montage) or its clips': T or C says which, and switches.
        # A caption track: its lock, and M (hidden on the monitors).
        names = ("keys",) if track.get("clip_view") else ("lock", "mute") if track["kind"] == "Caption" else ("mode", "keys", "lock", "mute", "solo")
        if self.owner.painted_items(track):  # a picture track with painted items: its paint drawer's brush
            names = names[:2] + ("paint",) + names[2:]
        # As many as fit between the track's box and the header's edge: tighter when there
        # are more than usual (the brush), never over the box.
        bw, gap = BUTTON_W, BUTTON_GAP
        room = HEADER_W - 2 - (SOURCE_W + 6 + min(BOX_W, HEADER_W - SOURCE_W - 10) + 3)
        if len(names) * (bw + gap) - gap > room:
            gap = 2
            bw = min(BUTTON_W, (room - (len(names) - 1) * gap) / len(names))
        y += (BUTTON_W - bw) / 2
        return [(n, QtCore.QRectF(HEADER_W - (len(names) - i) * (bw + gap) - 2 + gap - BUTTON_GAP, y, bw, bw)) for i, n in enumerate(names)]

    def round_ends(self, p, t, r, rad, chosen):
        """A clip's corners rounded (the theme's clip_radius): the lane's color over what
        lies outside the rounded body, and its outline drawn round."""
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        body = QtGui.QPainterPath()
        body.addRoundedRect(r, rad, rad)
        whole = QtGui.QPainterPath()
        whole.addRect(r.adjusted(-0.5, -0.5, 0.5, 0.5))
        p.fillPath(whole.subtracted(body), t.color("lane"))
        p.setPen(QtGui.QPen(t.color("selected"), 2) if chosen else self.hair_pen(t.color("clip_edge")))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1) if chosen else r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        p.restore()

    def paint_padlock(self, p, r, colour):
        """A small padlock in a header button: a body and its shackle."""
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        c = r.center()
        bw, bh = r.width() * 0.4, r.height() * 0.26
        body = QtCore.QRectF(c.x() - bw / 2, c.y() - bh / 2 + r.height() * 0.1, bw, bh)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawRoundedRect(body, 1, 1)
        p.setPen(QtGui.QPen(colour, 1.1))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        sw = bw * 0.6
        p.drawArc(QtCore.QRectF(c.x() - sw / 2, body.top() - sw * 0.85, sw, sw * 1.3), 0, 180 * 16)
        p.restore()

    def header_button(self, p, t, r, on, fill):
        """A header button's face, lean: a rounded outline one device pixel fine, filled
        with `fill` when on. Returns the color to draw its mark in."""
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        box = r.adjusted(0.5, 0.5, -0.5, -0.5)
        # One track-button style, the Mixer's strips' too (controls.Lit): a hairline at
        # rest, filled in its color when on, its mark dark on the fill.
        rad = float(t.size("radius_s"))
        if on:
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(fill)
        else:
            p.setPen(self.hair_pen(t.color("line_strong")))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, rad, rad)
        p.restore()
        return t.color("window") if on and fill.lightness() > 110 else t.color("header_text")

    def paint_keys_mark(self, p, r, colour, open_):
        """The keyframe drawer's button's mark: a small triangle, pointing down while open."""
        p.save()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(colour)
        c, a = r.center(), r.width() * 0.2
        if open_:
            pts = [QtCore.QPointF(c.x() - a, c.y() - a * 0.55), QtCore.QPointF(c.x() + a, c.y() - a * 0.55), QtCore.QPointF(c.x(), c.y() + a * 0.75)]
        else:
            pts = [QtCore.QPointF(c.x() - a * 0.55, c.y() - a), QtCore.QPointF(c.x() - a * 0.55, c.y() + a), QtCore.QPointF(c.x() + a * 0.75, c.y())]
        p.drawPolygon(QtGui.QPolygonF(pts))
        p.restore()

    def header_button_at(self, pos):
        """(track, "mute"|"solo") under the mouse, or None."""
        for track, top, lh in self.lanes():
            if top <= pos.y() < top + lh:
                for which, r in self.header_buttons(track, top, lh):
                    if r.adjusted(-1, -1, 1, 1).contains(pos):
                        return track, which
        return None

    def past_end(self, y, kind):
        """Whether `y` is past the top picture track (for a picture track's items) or the
        bottom sound track (for a sound track's): a move there makes a new track."""
        if kind == "Caption":  # a cue moves only onto caption tracks there are
            return False
        lanes = [(tr, top, lh) for tr, top, lh in self.lanes() if (tr["kind"] == "Video") == (kind == "Video") and tr["kind"] != "Caption"]
        if not lanes:
            return False
        return y < lanes[0][1] if kind == "Video" else y >= lanes[-1][1] + lanes[-1][2]

    def rename(self, track):
        """Rename a track in its header, typed in place: Enter keeps it, Esc does not."""
        lane = next(((top, lh) for tr, top, lh in self.lanes() if tr["id"] == track["id"]), None)
        if lane is None:
            return
        top, lh = lane
        ed = NameEdit(track["name"], self)
        x = int(self.track_box(track, top, lh).right() + 3)
        ed.setGeometry(x, int(top + (lh - 22) / 2), max(HEADER_W - x - 2, 40), 22)
        ed.selectAll()
        self.renaming = ed
        done = []

        def finish(keep):
            if done:
                return
            done.append(1)
            name = ed.text().strip()
            self.renaming = None
            ed.deleteLater()
            if keep and name and name != track["name"]:
                self.owner.rename_track(track["id"], name)
        ed.finished = finish
        ed.returnPressed.connect(lambda: finish(True))
        ed.show()
        ed.setFocus()

    def paint_source(self, p, t, name, r, h):
        """A source track's button: filled when on, outlined when off, dashed with
        nowhere to go."""
        if r.bottom() < RULER_H or r.top() > h:
            return
        o = self.owner
        nowhere = name not in o.plan.get("placed", {})
        if name not in o.source_off and not nowhere:
            p.fillRect(r, t.color("source_on"))
        pen = QtGui.QPen(t.color("text_dim" if name in o.source_off or nowhere else "header_text"))
        if nowhere:
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0, 0, -1, -1))
        p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, name)
        if o.source_angle is not None:  # a multicam there: the color of the angle this track cuts in
            idx = o.source_sound_angle if name.startswith("A") and o.source_sound_angle is not None else o.source_angle
            p.fillRect(QtCore.QRectF(r.left() + 1, r.bottom() - 3, r.width() - 2, 3), angle_colour(idx))

    def source_buttons(self):
        """[(source track, its rect)]: beside the record track each is patched to; those
        with nowhere to go in rows below the tracks."""
        o = self.owner
        if not o.source_names:
            return []
        lanes = self.lanes()
        where = {tr["id"]: (tr, top, lh) for tr, top, lh in lanes}
        bottom = (lanes[-1][1] + lanes[-1][2]) if lanes else RULER_H
        out, k = [], 0
        for name in o.source_names:
            tid = o.plan.get("placed", {}).get(name)
            if tid in where:
                box = self.track_box(*where[tid])  # level with its record track's box
                out.append((name, self.source_rect(box.top(), box.height())))
            else:
                out.append((name, self.source_rect(bottom + k * GHOST_H + 1, GHOST_H - 2)))
                k += 1
        return out

    def source_at(self, pos):
        return next((name for name, r in self.source_buttons() if r.adjusted(-2, -1, 2, 1).contains(pos)), None)

    # Clips dropped from a bin: edited in one after another (storyboard order) where
    # dropped, spliced, or overwritten with Ctrl held.

    DROPS = ("application/x-editbrain-objects", "application/x-editbrain-source")

    # Clips dragged in from a bin or the source monitor's picture: the engine works out
    # where they land (BeginDrag, UpdateDrag) and makes it in its preview, so they show as
    # ghosts as long as they are, on the tracks they go to, what they push moving with
    # them; let go, it is kept (CommitDrag). The pointer decides where: the track under
    # it takes their first track of its kind; the patch and the marks of the sequence
    # never enter. The mode shown (Overwrite or Insert), Ctrl held for the other.

    def dropped_clips(self, md):
        """What a drag brings: [{"clip", "marks": True}], each clip with its own marks
        (none: all of it), in the order dragged; or None."""
        o = self.owner
        if md.hasFormat("application/x-editbrain-source"):
            try:
                src = A.Context(M.shell_of(o.ctx), None).monitor("source")
            except Exception:  # noqa: BLE001
                return None
            got = src.clip or src.sequence
            return [{"clip": got, "marks": True}] if got and got != o.sequence else None
        ids = [int(i) for i in json.loads(bytes(md.data("application/x-editbrain-objects")).decode())]
        obs = {ob["id"]: ob for ob in o.ctx.engine.objects(ids=ids)}
        clips = [i for i in ids if obs.get(i, {}).get("kind") == "editbrain.clip"]
        for i in clips:
            o.names[i] = obs[i]["props"].get("editbrain.name", f"clip {i}")
        return [{"clip": i, "marks": True} for i in clips] or None

    def drop_where(self, e):
        """(lane id under the pointer or None, past the last track: "Video" above the top
        one, "Audio" below the bottom one, or None)."""
        y = e.position().y()
        lane = self.lane_at(y) if y >= RULER_H else None
        lanes = self.lanes()
        if lane is None and lanes and y >= RULER_H:
            video = [ln for ln in lanes if ln[0]["kind"] == "Video"]
            sound = [ln for ln in lanes if ln[0]["kind"] == "Audio"]
            if video and y < video[0][1]:
                return None, "Video"  # not text
            if sound and y >= sound[-1][1] + sound[-1][2]:
                return None, "Audio"  # not text
        return (lane["id"] if lane else None), None

    def dragEnterEvent(self, e):
        o = self.owner
        if not (any(e.mimeData().hasFormat(m) for m in self.DROPS) and o.sequence and o.side != "source"):
            return
        clips = self.dropped_clips(e.mimeData())
        if not clips:
            return
        e.acceptProposedAction()
        o.begin_drop(clips, e.position().x())
        self.dragMoveEvent(e)

    def dragMoveEvent(self, e):
        o = self.owner
        d = o.drag
        if d is None or d["kind"] != "drop":
            return
        e.acceptProposedAction()
        lane, past = self.drop_where(e)
        d["x"] = max(e.position().x(), HEADER_W)
        d["y"] = e.position().y()
        d["lane"], d["past"] = lane, past is not None
        if past is not None:
            d["track_kind"] = past
        o.redrag(e.modifiers(), False)

    def dragLeaveEvent(self, e):
        if self.owner.drag is not None and self.owner.drag["kind"] == "drop":
            self.owner.cancel_move()

    def dropEvent(self, e):
        o = self.owner
        d = o.drag
        if d is None or d["kind"] != "drop":
            return
        e.acceptProposedAction()
        self.dragMoveEvent(e)
        o.end_drop(e.modifiers())

    # The mouse.

    def height_edge(self, pos):
        """The track whose header's bottom edge is under the mouse."""
        if pos.x() >= HEADER_W or pos.y() < RULER_H:
            return None
        for track, top, lh in self.lanes():
            if abs(pos.y() - (top + lh)) <= EDGE:
                return track, lh
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        o = self.owner
        self.pressed_in_trim = (bool(o.points), o.segment())  # as it was before this click: a double-click's first may let go
        if o.scene_grouping_showing() and (self.in_lanes(pos) or o.scene_view.size == "same" and pos.x() >= HEADER_W):
            # Scene grouping: the tracks are for moving scenes
            o.scene_view.press(pos, shift=bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier))
            return
        if o.play_trimming is not None:  # a click while a trim plays: stopped and kept, as K does
            o.stop_play_trim()
            return
        M = QtCore.Qt.KeyboardModifier
        shift = bool(e.modifiers() & M.ShiftModifier)
        slip = e.modifiers() & (M.ControlModifier | M.ShiftModifier) == M.ControlModifier | M.ShiftModifier
        edge = self.height_edge(pos)
        col = self.column_edge(pos)
        if col is None and not edge and not self.ruler_edge(pos) and self.stroke_press(pos, e):  # a paint drawer, or its foot
            return
        if col is None and not edge and not self.ruler_edge(pos) and self.drawer_press(pos, e):  # a keyframe drawer, or a track's triangle
            return
        if o.foot() and pos.y() >= self.height() - TIME_H:  # the timecode bar along the foot: the playhead to it
            if pos.x() >= HEADER_W:
                o.leave_trim()
                self.held = ("seek",)
                o.seek_to(o.snap_seek(self.flicks_at(pos.x())))
            return
        on_ruler = pos.x() >= HEADER_W and pos.y() < RULER_H
        if o.side == "source" and col is None and not edge and not self.ruler_edge(pos) and not on_ruler and not (o.tool() in ("hand", "zoom") and pos.x() >= HEADER_W):
            o.ctx.tip(TX.tr(o.SOURCE_ONLY_LOOKS), self)  # the Source tab: looked at, marked, never changed
            return
        if col is None and not edge and self.ruler_edge(pos):
            self.held = ("ruler", None, pos.y(), RULER_PX)
        elif col is not None:
            self.held = ("column", col, pos.x(), COLS[col])
        elif edge:
            self.held = ("height", edge[0]["id"], pos.y(), edge[1])
        elif o.side != "source" and pos.x() >= HEADER_W and TIME_H <= pos.y() < RULER_H and (mk := self.marker_at(pos)) is not None and mk[2] == "flag":
            self.held = ("marker", mk[1], pos, None)  # a sequence marker: dragged it moves, clicked the playhead goes to it
        elif pos.x() >= HEADER_W and pos.y() < RULER_H:
            o.leave_trim()  # Avid's: a click in the timecode bar leaves trim mode, the playhead to it
            self.held = ("seek",)
            o.seek_to(o.snap_seek(self.flicks_at(pos.x())))
        elif pos.x() < HEADER_W and TIME_H <= pos.y() < RULER_H and (col_all := self.column_button_at(pos)) is not None:
            A.run(A.Context(o.ctx._shell, o.ctx.panel), {"action": "timeline.column_all", "args": {"column": col_all}})
        elif pos.x() < SOURCE_W and pos.y() >= RULER_H:
            name = self.source_at(pos)
            if name is not None:
                self.held = ("source", name, pos, None)
        elif pos.x() < HEADER_W and pos.y() >= RULER_H and (hb := self.header_button_at(pos)) is not None:
            track, which = hb
            if which == "lock":
                o.lock_tracks(track=track["id"])
            elif which == "mode":
                o.key_mode(track=track["id"])
            elif which == "keys":
                o.toggle_drawers(track=track["id"])
            elif which == "paint":
                o.toggle_stroke_drawers(track=track["id"])
            else:
                o.set_monitoring(track["id"], **{"muted" if which == "mute" else "soloed": track["id"] not in (o.muted if which == "mute" else o.soloed)})
        elif pos.x() < HEADER_W and pos.y() >= RULER_H:
            track = self.lane_at(pos.y())
            if track is not None:
                o.toggle_track(track["id"])
        elif o.tool() != "arrow" and pos.x() >= HEADER_W and pos.y() >= RULER_H:
            self.tool_press(pos, e)
        elif (band := self.transition_at(pos)) is not None:
            track, r, where = band
            o.choose_transition(track["id"], r["item"], r.get("edge", ""))
            self.held = ("band", pos, track["id"], r, where)
        elif slip and (hit := self.item_at(pos)):
            track, it = hit
            if it["id"] not in o.selected:
                o.select(o.with_linked(track, it))
            self.held = ("slip", pos, track["id"])
        elif (pt := self.edge_at(pos)) is not None:
            was = pt in o.points
            near = any(q[:2] == pt[:2] for q in o.points)
            if not was and not near and e.modifiers() & M.ControlModifier:
                # Ctrl on a cut not chosen yet: added, as Shift adds it (Ctrl is the
                # modifier often reached for first); this cut alone.
                o.select_points([pt], add=True, watch=pt)
            elif not was and near and e.modifiers() & M.ControlModifier:
                # Ctrl: only this point (and its linked ones) to that side, the others
                # stay: how an asymmetric selection is made.
                o.point_side(pt)
                was = "switched"
            elif not was and not shift and near:
                # Another side of a chosen point: every chosen point switches to that side
                # (Avid's way), ready to drag.
                o.set_side(pt[2], watch=pt)
                was = "switched"
            elif not was:
                o.select_points(o.cut_points(pt), add=shift, watch=pt)
            self.held = ("point", pos, pt, shift, was)
        elif (pn := self.pan_at(pos)) is not None:
            self.held = ("pan", pos.x())
            o.begin_pan(*pn, alone=bool(e.modifiers() & M.AltModifier))
        elif (lv := self.level_at(pos)) is not None:
            self.held = ("level", pos.y())
            o.begin_level(*lv, alone=bool(e.modifiers() & M.AltModifier))
        elif hit := self.item_at(pos):
            track, it = hit
            was = it["id"] in o.selected
            # Alt: a click takes this piece alone (not its linked ones); a drag copies
            # (with its linked pieces): which it is waits for the drag threshold.
            alt = bool(e.modifiers() & M.AltModifier)
            self.alt_press = (track, it, shift, was) if alt else None
            if not was and not alt:
                o.select(o.with_linked(track, it), add=shift)
            # Ctrl: a click (no drag) splits it where clicked; a drag flips the mode.
            split = "split" if e.modifiers() & M.ControlModifier else ""
            self.held = ("item", pos, track["id"], it["id"], shift, was, split)
        elif pos.x() >= HEADER_W and pos.y() >= RULER_H:
            # Nothing here: a click lets go of what is chosen, a drag draws a box that
            # chooses the edit points in it (the lasso).
            if not shift:
                o.select([])
            self.held = ("lasso", pos, shift, None)

    def tool_press(self, pos, e):
        """A press in the lanes with a tool other than Arrow: what it takes hold of."""
        o = self.owner
        tool = o.tool()
        Mo = QtCore.Qt.KeyboardModifier
        shift = bool(e.modifiers() & Mo.ShiftModifier)
        lane = self.lane_at(pos.y())
        hit = self.item_at(pos)
        if tool == "hand":
            self.held = ("hand", pos, o.left, o.vscroll)
        elif tool == "zoom":
            self.held = ("zoombox", pos, bool(e.modifiers() & Mo.AltModifier), None)
        elif tool == "blade":
            self.held = ("blade", self.blade_flicks(pos), shift, lane["id"] if lane else None)
        elif tool in ("select_forward", "select_back"):
            o.track_select(lane, self.flicks_at(pos.x()), tool == "select_forward", every=shift)
            if o.selected and lane is not None:
                self.held = ("item", pos, lane["id"], None, False, False, "")  # dragged, what was chosen moves
        elif hit is None:
            o.select([])
        elif tool in ("ripple", "roll", "overwrite_trim"):
            track, it = hit
            a, b = self.x_of(it["start"]), self.x_of(it["start"] + it["dur"])
            end = pos.x() - a > b - pos.x()
            at = it["start"] + it["dur"] if end else it["start"]
            pt = (track["id"], at, "both" if tool == "roll" else "out" if end else "in")
            o.select_points(o.cut_points(pt), add=shift)
            self.held = ("point", pos, pt, shift, False)
        elif tool in ("slip", "slide"):
            track, it = hit
            if it["id"] not in o.selected:
                o.select(o.with_linked(track, it))
            self.held = (tool, pos, track["id"])
        elif tool == "rate_stretch":
            track, it = hit
            pieces = o.with_linked(track, it)
            o.select(pieces)
            lo, hi = SP.span(it)
            used = int(it["dur"] if SP.rate(it) is None else hi - lo)
            if SP.rate(it) is not None and SP.rate(it)[0] == 0:
                o.ctx.say(TX.tr("a freeze holds one frame: Rate stretch has no stretch of its clip to keep"))
                return
            self.held = ("stretch", pos, track["id"], it, used, it["dur"], [p["id"] for p in pieces])

    def stretch_to(self, pos, e):
        """Rate stretch, dragged: the item's end where the mouse is (on a frame; snapped to
        the playhead, a mark or a cut nearby with snapping on, as any trim; never to set
        speeds), its new speed in a tip."""
        o = self.owner
        _, p0, tid, it, used, _dur, ids = self.held
        f = round(o.frame_flicks())
        at = it["start"] + it["dur"] + (pos.x() - p0.x()) * o.fpp  # the end moved as far as the mouse
        if o.snap != self.snap_held:
            cuts = [x for t in o.tracks for i in t["items"] for x in (i["start"], i["start"] + i["dur"]) if i["id"] not in ids]
            near = [x for x in (o.playhead_flicks(), *o.marks(), *cuts) if x is not None and abs(x - at) <= o.snap_px * o.fpp]
            if near:
                at = min(near, key=lambda x: abs(x - at))
        dur = int(max(f, round((at - it["start"]) / f) * f))
        self.held = ("stretch", p0, tid, it, used, dur, ids)
        pct = used * 100 / dur
        from editbrain_shell import speed_ui as SU
        QtWidgets.QToolTip.showText(e.globalPosition().toPoint(), TX.tr("{percent}% · plays {used} of the clip in {length}", percent=f"{pct:.2f}", used=SU.length_text(used, f), length=SU.length_text(dur, f)), self)
        self.update()

    def stretch_done(self):
        """Rate stretch, let go: the item (and its linked pieces) at the speed that plays
        the same stretch of the clip in the new length, what follows moved; one undo step."""
        o = self.owner
        _, _p0, _tid, it, used, dur, ids = self.held
        self.held = None
        QtWidgets.QToolTip.hideText()
        self.update()
        if dur == it["dur"]:
            return
        from fractions import Fraction
        r = Fraction(used, dur) * (-1 if (SP.rate(it) or (1, 1))[0] < 0 else 1)
        try:
            o.ctx.engine.set_speed(ids, r.numerator, r.denominator, keep_content=True, ripple=True, label=TX.tr("Rate stretch"))
        except Exception as ex:  # noqa: BLE001  (refused: said)
            o.ctx.say(TX.tr("rate stretch: {problem}", problem=ex))

    def paint_stretch(self, p, t, lanes):
        """Rate stretch, being dragged: the item's new length outlined on its lane."""
        if not (self.held and self.held[0] == "stretch"):
            return
        _, _p0, tid, it, _used, dur, _ids = self.held
        for track, top, lh in lanes:
            if track["id"] == tid:
                a, b = self.x_of(it["start"]), self.x_of(it["start"] + dur)
                p.setPen(QtGui.QPen(t.color("selected"), 2, QtCore.Qt.PenStyle.DashLine))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(QtCore.QRectF(a, top + 1, max(b - a, 1), lh - 3))

    def blade_flicks(self, pos):
        """Where a Blade click at pos cuts: the frame edge nearest it, or the playhead or a
        mark within the snap distance (snapping on)."""
        o = self.owner
        f = o.frame_flicks()
        at = self.flicks_at(pos.x())
        if o.snap != self.snap_held:
            near = [x for x in (o.playhead_flicks(), *o.marks()) if x is not None and abs(x - at) <= o.snap_px * o.fpp]
            if near:
                return min(near, key=lambda x: abs(x - at))
        return round(round(at / f) * f)

    def tool_cursor(self, name):
        """A tool's cursor: its drawing 16 points across, in the middle of a 24-point box,
        white with a one-pixel dark edge all round so it shows on anything without
        weighing on it."""
        k = self.owner.pointer_k()
        key = (name, self.devicePixelRatioF(), k)
        cur = self.tool_cursors.get(key)
        if cur is None:
            ratio = self.devicePixelRatioF()
            t = self.owner.ctx.theme
            side = round(16 * k)
            dark, light = I.pixmap(f"timeline.tool_{name}", side, t, ratio, ink="#000000"), I.pixmap(f"timeline.tool_{name}", side, t, ratio, ink="#ffffff")
            pm = QtGui.QPixmap(round(24 * k * ratio), round(24 * k * ratio))
            pm.setDevicePixelRatio(ratio)
            pm.fill(QtCore.Qt.GlobalColor.transparent)
            p = QtGui.QPainter(pm)
            at, px = (24 * k - side) / 2, k / ratio  # where the drawing goes; the edge's width
            p.setOpacity(0.8)
            for dx in (-px, 0, px):
                for dy in (-px, 0, px):
                    if dx or dy:
                        p.drawPixmap(QtCore.QPointF(at + dx, at + dy), dark)
            p.setOpacity(1)
            p.drawPixmap(QtCore.QPointF(at, at), light)
            p.end()
            hot = (round(11 * k), round(11 * k)) if name == "zoom" else (round(12 * k), round(12 * k))  # the lens's middle; else the middle
            cur = self.tool_cursors[key] = QtGui.QCursor(pm, *hot)
        return cur

    def setCursor(self, cursor):
        """Every pointer over the timeline goes through here: at Settings ▸ Appearance and scale ▸
        Timeline's pointer medium or large, a standard one is swapped for its bigger drawing
        (the timeline's own are made at the size already)."""
        k = self.owner.pointer_k()
        shape = cursor.shape() if isinstance(cursor, QtGui.QCursor) else cursor
        if k > 1 and shape != QtCore.Qt.CursorShape.BitmapCursor:
            key = (shape, self.devicePixelRatioF(), k)
            if key not in self.big_cursors:
                self.big_cursors[key] = big_cursor(shape, round(pointer_size() * k), key[1])
            cursor = self.big_cursors[key] or cursor
        super().setCursor(cursor)

    def unsetCursor(self):
        if self.owner.pointer_k() > 1:
            self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        else:
            super().unsetCursor()

    def items_in(self, box):
        """The clips wholly inside the box, on every track it crosses."""
        out = []
        for track, top, lh in self.lanes():
            if top + lh <= box.top() or top >= box.bottom():
                continue
            out += [it["id"] for it in track["items"] if box.left() <= self.x_of(it["start"]) and self.x_of(it["start"] + it["dur"]) <= box.right()]
        return out

    def points_in(self, box):
        """Every edit point inside the box, on every track it crosses, as a roll."""
        out = []
        for track, top, lh in self.lanes():
            if top + lh <= box.top() or top >= box.bottom():
                continue
            for it in track["items"]:
                for at in (it["start"], it["start"] + it["dur"]):
                    if box.left() <= self.x_of(at) <= box.right():
                        out.append((track["id"], at, "both"))
        return list(dict.fromkeys(out))

    def mouseMoveEvent(self, e):
        pos = e.position()
        o = self.owner
        if o.scene_view.moved(pos):
            return
        if o.scene_grouping_showing() and self.in_lanes(pos):
            self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor if o.scene_view.unit_at(pos) is not None else QtCore.Qt.CursorShape.ArrowCursor)
            return
        if self.stroke_move(pos, e) or self.drawer_move(pos, e):
            return
        if self.held and self.held[0] == "ruler":
            _, _, y0, h0 = self.held
            ruler_height(h0 + (pos.y() - y0) / TEXT_K)
            o.columns_changed()
        elif self.held and self.held[0] == "stretch":
            self.stretch_to(pos, e)
        elif self.held and self.held[0] == "column":
            _, col, x0, w0 = self.held
            columns({**COLS, col: w0 + (pos.x() - x0) / TEXT_K})
            o.columns_changed()
        elif self.held and self.held[0] == "height":
            _, tid, y0, h0 = self.held
            o.set_height(tid, h0 + pos.y() - y0, keep=False)
        elif self.held and self.held[0] == "seek":
            self.seek_drag(pos.x())
        elif self.held and self.held[0] == "marker":
            if self.held[3] is not None or abs(pos.x() - self.held[2].x()) >= DRAG_PX:
                f = o.frame_flicks()
                at = o.snap_seek(self.flicks_at(max(pos.x(), HEADER_W)))
                self.held = (*self.held[:3], round(max(0, round(at / f)) * f))
                self.update()
        elif self.held and self.held[0] == "lasso":
            p0 = self.held[1]
            if self.held[3] is not None or (pos - p0).manhattanLength() >= DRAG_PX:
                self.held = (*self.held[:3], QtCore.QRectF(p0, pos).normalized())
                self.update()
        elif self.held and self.held[0] == "source":
            if self.held[3] is not None or abs(pos.y() - self.held[2].y()) >= DRAG_PX:
                self.held = (*self.held[:3], pos.y())
                self.update(0, 0, HEADER_W, self.height())
        elif self.held and self.held[0] == "band":
            _, p0, _, r, where = self.held
            if where != "body":
                o.drag_band_to(r, where, round((pos.x() - p0.x()) * o.fpp / o.frame_flicks()))
        elif self.held and self.held[0] == "level":
            fine = e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier
            o.level_by((self.held[1] - pos.y()) * (V.FINE_DB if fine else V.STEP_DB))
            self.held = ("level", pos.y())
        elif self.held and self.held[0] == "pan":
            fine = e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier
            o.pan_by((pos.x() - self.held[1]) * 2 / PAN_PX / (10 if fine else 1))
            self.held = ("pan", pos.x())
        elif self.held and self.held[0] == "hand":
            _, p0, left0, v0 = self.held
            o.left = left0 - (pos.x() - p0.x()) * o.fpp
            o.vscroll = v0 - (pos.y() - p0.y())
            o.clamp()
            o.sync_bars()
            self.update()
        elif self.held and self.held[0] == "zoombox":
            p0 = self.held[1]
            if self.held[3] is not None or abs(pos.x() - p0.x()) >= DRAG_PX:
                self.held = (*self.held[:3], QtCore.QRectF(QtCore.QPointF(max(min(p0.x(), pos.x()), HEADER_W), RULER_H),
                                                           QtCore.QPointF(max(p0.x(), pos.x()), self.height())))
                self.update()
        elif self.held and self.held[0] == "blade":
            self.held = ("blade", self.blade_flicks(pos), bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier), self.held[3])
            self.blade_hover = self.held[1:]
            self.update()
        elif self.held and self.held[0] in ("item", "point", "slip", "slide"):
            if o.drag is None and (pos - self.held[1]).manhattanLength() >= DRAG_PX:
                kind, x0 = self.held[0], self.held[1].x()
                if kind == "item":
                    ap = getattr(self, "alt_press", None)
                    if ap is not None:  # Alt-drag: copies of the piece and its linked ones
                        track, it, add, was = ap
                        if not was:
                            o.select(o.with_linked(track, it), add=add)
                        self.alt_press = None
                    # With a track-select tool Shift at the press chose every track: it
                    # holds the time only once let go and pressed again.
                    every = o.tool() in ("select_forward", "select_back") and bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
                    o.begin_move(self.held[2], x0, duplicate=ap is not None, shift=every)
                elif kind == "point":
                    o.begin_trim(self.held[2], x0)
                else:
                    (o.begin_slip if kind == "slip" else o.begin_slide)(x0)
            if o.drag is not None:
                o.drag_to(pos.x(), self.lane_at(pos.y()), e.modifiers(), self.snap_held, y=pos.y())
        elif self.ruler_edge(pos):
            self.setCursor(QtCore.Qt.CursorShape.SplitVCursor)
        elif self.column_edge(pos) is not None:
            self.setCursor(QtCore.Qt.CursorShape.SplitHCursor)
        elif self.stroke_cursor(pos):  # a paint drawer: its strokes' ends and middles, its foot
            pass
        elif self.drawer_edge(pos) is not None:  # a keyframe drawer's bottom edge: its height, as a track's
            self.setCursor(QtCore.Qt.CursorShape.SizeVerCursor)
        elif pos.x() >= HEADER_W and self.drawer_at(pos.y()) is not None:  # in a drawer: keys, never the clip tools
            self.setCursor(QtCore.Qt.CursorShape.SizeAllCursor if self.key_at(pos) is not None else QtCore.Qt.CursorShape.ArrowCursor)
        elif pos.x() < HEADER_W and self.triangle_at(pos) is not None:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        elif o.tool() != "arrow" and pos.x() >= HEADER_W and pos.y() >= RULER_H:
            self.setCursor(self.tool_cursor(o.tool()))
            if o.tool() == "blade":
                lane = self.lane_at(pos.y())
                self.blade_hover = (self.blade_flicks(pos), bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier), lane["id"] if lane else None)
                self.update()
        elif self.height_edge(pos):
            self.setCursor(QtCore.Qt.CursorShape.SizeVerCursor)
        elif (band := self.transition_at(pos)) is not None:
            self.setCursor(QtCore.Qt.CursorShape.ArrowCursor if band[2] == "body" else QtCore.Qt.CursorShape.SizeHorCursor)
        elif (pt := self.edge_at(pos)) is not None:
            self.setCursor(self.cursors[pt[2]])
        elif self.pan_at(pos) is not None:
            self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
        elif self.level_at(pos) is not None:
            self.setCursor(QtCore.Qt.CursorShape.SizeVerCursor)
        else:
            self.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        if self.blade_hover is not None and not (self.held and self.held[0] == "blade") and (o.tool() != "blade" or pos.x() < HEADER_W or pos.y() < RULER_H):
            self.blade_hover = None
            self.update()

    def leaveEvent(self, e):
        if self.blade_hover is not None:
            self.blade_hover = None
            self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        o = self.owner
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return  # only the left button takes hold: another let go mid-drag ends nothing
        if o.scene_view.released(e.position()):
            return
        if self.stroke_release(e.position(), e) or self.drawer_release(e.position(), e):
            return
        if self.held and self.held[0] == "marker":
            row, at = self.held[1], self.held[3]
            self.held = None
            try:
                if at is None:
                    o.seek_to(row["at"])
                elif at != row["at"]:
                    o.ctx.engine.set_marker(row["id"], at=at, label=TX.tr("Move marker"))
            except Exception as ex:  # noqa: BLE001
                o.ctx.say(str(ex))
            self.update()
            return
        if self.held and self.held[0] == "ruler":
            o.keep_ruler()
        elif self.held and self.held[0] == "stretch":
            self.stretch_done()
        elif self.held and self.held[0] == "column":
            o.keep_columns()
        elif self.held and self.held[0] == "height":
            o.keep_heights()
        elif self.held and self.held[0] == "source":
            _, name, _, y = self.held
            if y is None:  # clicked: on or off
                o.toggle_source(name)
            else:
                lane = self.lane_at(y) if y >= RULER_H else None
                o.patch_to(name, lane)
        elif self.held and self.held[0] == "lasso":
            if self.held[3] is not None:
                # Drawn right to left round whole clips: a slip, Avid's way (Ctrl or Alt
                # held as it is let go: a slide). Else the edit points in it, as rolls.
                mods = e.modifiers()
                slide = bool(mods & (QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.AltModifier))
                whole = self.items_in(self.held[3]) if e.position().x() < self.held[1].x() and not self.held[2] else []
                if not (whole and o.choose_segment(whole, "slide" if slide else "slip")):
                    o.select_points(self.points_in(self.held[3]), add=self.held[2])
            self.update()
        elif self.held and self.held[0] == "point":
            _, _, pt, shift, was = self.held
            if o.drag is not None:
                o.end_move()
            elif was == "switched":
                pass
            elif shift and was:
                o.select_points([q for q in o.points if q != pt], add=False)
            elif not shift and was:  # clicked one of several: it is watched (a double-click: it alone)
                o.watch = pt
                o.canvas.update()
        elif self.held and self.held[0] == "band":
            if o.drag_band is not None:
                o.end_band()
        elif self.held and self.held[0] == "level":
            o.end_level()
        elif self.held and self.held[0] == "pan":
            o.end_pan()
        elif self.held and self.held[0] in ("slip", "slide"):
            if o.drag is not None:
                o.end_move()
        elif self.held and self.held[0] == "blade":
            _, at, every, lane = self.held
            o.blade(lane, at, every)
            self.blade_hover = None
            self.update()
        elif self.held and self.held[0] == "zoombox":
            _, p0, out, box = self.held
            if box is None:
                o.zoom_by(2.0 if out else 0.5, around=self.flicks_at(p0.x()), at_x=p0.x())
            elif box.width() >= 2:
                o.set_zoom((self.flicks_at(box.right()) - self.flicks_at(box.left())) / o.lane_width(), around=self.flicks_at(box.left()), at_x=HEADER_W)
            self.update()
        elif self.held and self.held[0] == "item":
            ap, self.alt_press = getattr(self, "alt_press", None), None
            if o.drag is not None:
                o.end_move()
            elif ap is not None and not self.held[-1]:  # Alt-clicked: this piece alone
                o.select([ap[1]], add=ap[2])
            elif self.held[3] is None:  # a track select: chosen at the press
                pass
            elif self.held[-1] == "split":
                o.split_at(self.held[2], self.held[3], self.flicks_at(self.held[1].x()))
            elif self.held[4] and self.held[5]:  # Shift-clicked, selected already: let go of it
                o.unselect(self.held[3])
            elif not self.held[4] and self.held[5]:  # clicked one of several: it alone
                hit = self.item_at(e.position())
                if hit:
                    o.select(o.with_linked(*hit))
        self.held = None

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if self.owner.scene_grouping_showing() and self.in_lanes(pos):
            self.owner.scene_view.double_clicked(pos)
            return
        if self.owner.side != "source" and self.stroke_double(pos):
            return
        was_trim, was_seg = getattr(self, "pressed_in_trim", (False, None))
        if self.owner.side != "source" and (self.owner.points or was_trim) and self.edge_at(pos) is None and (hit := self.item_at(pos)) is not None:
            # In trim mode a double-click on a clip slips it; again, or with Ctrl or Alt,
            # slides it (Avid's). The first click of the two may have let the points go.
            self.held = None
            o = self.owner
            seg = o.segment() or was_seg
            again = seg is not None and seg[0] == "slip" and hit[1]["id"] in seg[1]
            slide = again or bool(e.modifiers() & (QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.AltModifier))
            o.choose_segment([it["id"] for it in o.with_linked(*hit)], "slide" if slide else "slip")
            return
        if self.owner.side != "source" and (pt := self.edge_at(pos)) is not None and pt in self.owner.points:
            self.held = None  # a chosen point double-clicked: it (and its linked ones) alone
            self.owner.select_points(self.owner.linked_points(pt), watch=pt)
            return
        if self.owner.side == "source" and self.column_edge(pos) is None and not self.ruler_edge(pos):
            return
        if (mk := self.marker_at(pos)) is not None and mk[2] != "pair":  # a marker: its name, color and note
            self.held = None
            MR.edit(self.owner.ctx.engine, self, mk[1])
            return
        if self.ruler_edge(pos):
            self.held = None
            ruler_height(USUAL_RULER)
            self.owner.columns_changed()
            self.owner.keep_ruler()
            return
        if (col := self.column_edge(pos)) is not None:
            self.held = None
            columns({**COLS, col: USUAL_COLUMNS[col]})
            self.owner.columns_changed()
            self.owner.keep_columns()
            return
        if SOURCE_W <= pos.x() < HEADER_W and pos.y() >= RULER_H and self.header_button_at(pos) is None:
            track = self.lane_at(pos.y())
            if track is not None:
                self.held = None
                self.owner.toggle_track(track["id"])  # the first click's toggle undone
                self.rename(track)
                return
        if (pn := self.pan_at(e.position())) is not None:
            self.held = None
            self.owner.reset_pan(*pn, alone=bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier))
            return
        if (lv := self.level_at(e.position())) is not None:
            self.held = None
            self.owner.reset_level(*lv, alone=bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier))
            return
        band = self.transition_at(e.position())
        if band is None:
            hit = self.item_at(e.position())
            if hit is not None and "editbrain.title" in (hit[1].get("props") or {}):
                self.held = None
                self.owner.ctx.run("title.edit", target=hit[1]["id"])
                return
            return super().mouseDoubleClickEvent(e)
        track, r, _ = band
        self.held = None
        self.owner.ctx.run("transition.box", at=self.owner.cut_flicks(r), track=track["id"])

    def keyPressEvent(self, e):
        o = self.owner
        if (o.scene_view.drag is not None or o.scene_view.asking is not None) and e.key() == QtCore.Qt.Key.Key_Escape:
            o.scene_view.cancel()  # a drag dropped, or the scene put back
            return
        if self.held and self.held[0] == "seek" and e.key() == QtCore.Qt.Key.Key_N:
            self.snap_held = True
            return
        if o.drag is not None and not e.isAutoRepeat():
            if e.key() == QtCore.Qt.Key.Key_Escape:
                o.cancel_move()
                self.held = None
                return
            if e.key() == QtCore.Qt.Key.Key_N:
                self.snap_held = True
            o.redrag(e.modifiers(), self.snap_held)
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        o = self.owner
        if e.key() == QtCore.Qt.Key.Key_N and not e.isAutoRepeat():
            self.snap_held = False
            if self.held and self.held[0] == "seek":
                return
        if o.drag is not None and not e.isAutoRepeat():
            o.redrag(e.modifiers(), self.snap_held)
            return
        super().keyReleaseEvent(e)

    def contextMenuEvent(self, e):
        """Right-click: a menu for what is under the mouse (menus.py's rules)."""
        pos = QtCore.QPointF(e.pos())
        o = self.owner
        if self.held or o.drag is not None or o.scene_view.drag is not None:
            return  # mid-drag: a menu would take the mouse and leave the drag held
        if o.scene_grouping_showing() and self.in_lanes(pos):
            if o.scene_view.asking is None:
                o.scene_view.menu(M.Menu(o.ctx, "timeline.scenes", TX.tr("Scene grouping"), help="panel/timeline", thing={"sequence": o.sequence}), pos).exec(e.globalPos())
            return
        f = o.frame_flicks()
        at = round(max(0, round(self.flicks_at(pos.x()) / f)) * f) if pos.x() >= HEADER_W else 0
        if o.side == "source":  # the Source tab: the ruler's marks, else back to Record and zoom
            if pos.y() < RULER_H and pos.x() >= HEADER_W and o.sequence:
                self.ruler_menu(at).exec(e.globalPos())
                return
            m = M.Menu(o.ctx, "timeline.source", TX.tr("Source sequence"), help="panel/timeline", thing={"sequence": o.sequence})
            m.command("timeline.show_source", TX.tr("Show the record sequence"), on=False)
            m.sep()
            self.zoom_menu(m)
            m.exec(e.globalPos())
            return
        if (sm := self.stroke_menu(pos)) is not None:
            sm.exec(e.globalPos())
            return
        if (dm := self.drawer_menu(pos)) is not None:
            dm.exec(e.globalPos())
            return
        if (mk := self.marker_at(pos)) is not None:
            m = M.Menu(o.ctx, "timeline.marker", help="panel/markers", thing=mk[1])
            if mk[2] == "pair":
                m.section(TX.tr("Boss") if mk[1]["kind"] == "boss" else TX.tr("Worker"))
                MR.pair_menu(m, o.ctx.engine, self, mk[1]["pair"], o.sequence)
            else:
                m.section(mk[1].get("name") or (TX.tr("Sequence marker") if mk[2] == "flag" else TX.tr("Clip marker")))
                MR.marker_menu(m, o.ctx.engine, self, mk[1], go=lambda r=mk[1]: o.seek_to(r["at"]), ctx=o.ctx, sequence=o.sequence)
            m.sep()
            m.command("marker.next")
            m.command("marker.previous")
            m.exec(e.globalPos())
            return
        if pos.x() >= HEADER_W and TIME_H <= pos.y() < RULER_H and o.sequence:  # the Markers lane: a sequence marker here
            m = M.Menu(o.ctx, "timeline.ruler", TX.tr("Markers"), help="panel/markers", thing={"at": at})
            m.command("marker.add", TX.tr("Add sequence marker here"), target=o.sequence, at=at)
            m.command("marker.next")
            m.command("marker.previous")
            m.exec(e.globalPos())
            return
        if pos.y() < RULER_H or (o.foot() and pos.y() >= self.height() - TIME_H and pos.x() >= HEADER_W):
            if pos.x() >= HEADER_W and o.sequence:
                self.ruler_menu(at).exec(e.globalPos())
            elif o.sequence:  # above the track headers: the columns, and the patch
                m = M.Menu(o.ctx, "timeline.columns", TX.tr("Tracks"), help="panel/timeline", thing={"sequence": o.sequence})
                for col in ("source", "record", "lock", "mute", "solo"):
                    if col != "source" or o.source_names:
                        m.command("timeline.column_all", TX.tr(COLUMN_TIPS[col][0 if o.column_state(col) == "all" else 1]), column=col)
                m.sep()
                m.command("timeline.auto_patching", checked=o.auto_patching)
                m.exec(e.globalPos())
            return
        track = next((tr for tr, top, lh in self.lanes() if top <= pos.y() < top + lh), None)
        if track is None:
            # Under the tracks (or with none yet): the place to add one.
            m = M.Menu(o.ctx, "timeline.empty", TX.tr("Timeline"), help="panel/timeline", thing={"sequence": o.sequence})
            if o.sequence:
                m.command("timeline.new_video_track", TX.tr("New picture track"))
                m.command("timeline.new_audio_track", TX.tr("New sound track"))
                m.command("timeline.new_video_track_numbered", TX.tr("New picture track numbered…"))
                m.command("timeline.new_audio_track_numbered", TX.tr("New sound track numbered…"))
                m.sep()
                self.zoom_menu(m)
            else:
                m.command("editbrain.new_sequence")
            m.exec(e.globalPos())
            return
        if pos.x() < HEADER_W:
            m = M.Menu(o.ctx, "timeline.header", help="panel/timeline", thing={"track": track["id"]})
            o.header_menu(m, track)
            m.exec(e.globalPos())
            return
        if (band := self.transition_at(pos)) is not None:
            btrack, r, _ = band
            o.choose_transition(btrack["id"], r["item"], r.get("edge", ""))
            m = M.Menu(o.ctx, "timeline.transition", TX.tr("Transition · {name}", name=TR.name_of(r, btrack["kind"] == "Audio")), help="task/transitions", thing=r)
            m.command("transition.box", TX.tr("Change it…"), at=o.cut_flicks(r), track=btrack["id"])
            m.command("timeline.remove_transition", TX.tr("Remove the transition"))
            m.exec(e.globalPos())
            return
        if (pt := self.edge_at(pos)) is not None and any(q[:2] == pt[:2] for q in o.points):
            self.point_menu(pt).exec(e.globalPos())
            return
        hit = self.item_at(pos)
        if hit is not None:
            self.menu_word = self.word_at(pos.toPoint())
            self.clip_menu(hit, track, at).exec(e.globalPos())
            return
        self.lane_menu(track, at).exec(e.globalPos())

    def clip_menu(self, hit, track, at):
        """A clip's menu (it is chosen first, with its linked pieces)."""
        o = self.owner
        in_trim = bool(o.points)  # as it was: choosing the clip lets the edit points go
        if hit[1]["id"] not in o.selected:
            o.select(o.with_linked(*hit))
        chosen = o.chosen_items()
        off = all(it.get("props", {}).get(OFF) is True for it in chosen)
        name = o.name_of(hit[1]) or TX.tr("Clip")
        one = {it["id"] for it in chosen} <= {it["id"] for it in o.with_linked(*hit)}  # a clip and its own pieces
        m = M.Menu(o.ctx, "timeline.clip", TX.tr("Clip · {name}", name=name) if one else TX.tr("{n} pieces chosen", n=len(chosen)),
                   help="panel/timeline", thing={"items": [it["id"] for it in chosen], "at": at})
        m.command("editbrain.match_frame")
        if in_trim:  # Avid's Select Slip Trim and Select Slide Trim, on a clip in trim mode
            m.command("timeline.slip_trim", TX.tr("Slip"))
            m.command("timeline.slide_trim", TX.tr("Slide"))
        sm = m.sub(TX.tr("Scene"), help="panel/timeline")
        sm.command("timeline.group_scene", TX.tr("Group as a scene…"))
        sm.command("timeline.ungroup_scene", TX.tr("Back to what the slates say"))
        sm.command("timeline.scene_grouping", TX.tr("Scene grouping"), checked=o.scene_view.on)
        m.command("editbrain.find_bin", TX.tr("Find its bin"), clip=hit[1]["source"]["Clip"]["clip"] if "Clip" in (hit[1].get("source") or {}) else 0)
        mc = o.multicams.get(hit[1]["source"]["Clip"]["clip"]) if "Clip" in (hit[1].get("source") or {}) else None
        if mc is not None:  # a multicam piece: the angle it shows, first
            now = (hit[1].get("props") or {}).get("editbrain.angle") or mc[1]
            am = m.sub(TX.tr("Angle"), help="task/multicam")
            for n, angle in enumerate(mc[0]):
                am.command("multicam.piece_angle", f"{n + 1} · {angle}", checked=angle == now,
                           sequence=o.sequence, start=hit[1]["start"], end=hit[1]["start"] + hit[1]["dur"], angle=angle)
            am.sep()
            am.command("multicam.grid", TX.tr("Multicam grid"), checked=MC.state(o.ctx._shell) is not None)
            am.command("multicam.takes")
        said = getattr(self, "menu_word", None)
        self.menu_word = None
        if said is not None and said["word"] is not None:  # the word under the mouse
            w = said["transcript"]["words"][said["word"]]
            ws = m.sub(TX.tr("Word \u201c{word}\u201d", word=w["text"]), help="panel/transcript")
            ws.command("transcript.remove_word", TX.tr("Take it out"), media=said["media"], word=said["word"])
            ws.command("transcript.correct_word", TX.tr("Correct it…"), media=said["media"], word=said["word"])
            ws.command("transcript.restore_word", TX.tr("Bring it back as whisper heard it"), media=said["media"], word=said["word"],
                       why=None if "was" in w else TX.tr("it is as whisper heard it"))
            ws.command("window.transcript", TX.tr("Show the Transcript panel"))
        if one and SUB.is_one(hit[1]):
            sm = m.sub(TX.tr("Sub-master"), help="panel/timeline")
            sm.command("timeline.sub_master_again", TX.tr("Make again"), item=hit[1]["id"])
            sm.command("timeline.sub_master_show", TX.tr("Show what it was made from"), item=hit[1]["id"])
            sm.command("timeline.off_on", TX.tr("Play the sub-master") if off else TX.tr("Play what is under it instead"))
            sm.command("timeline.sub_master_send", TX.tr("Send out by itself…"), item=hit[1]["id"])
            sm.command("timeline.sub_master_take_away", TX.tr("Take away (the layers play again)"), item=hit[1]["id"])
        m.command("timeline.off_on", TX.tr("Turn on") if off else TX.tr("Turn off"))
        m.command("timeline.only_this", TX.tr("Only this one"))
        if (hit[1].get("props") or {}).get(OUT_OF_SYNC):
            m.command("timeline.move_into_sync", TX.tr("Move into sync"))
            m.command("timeline.slip_into_sync", TX.tr("Slip into sync"))
        if o.side == "record" and any(it["id"] in {i["id"] for t in o.tracks if t["kind"] == "Video" for i in t["items"]} for it in chosen):
            m.command("timeline.render_items", TX.tr("Render with its effects") if one else TX.tr("Render them with their effects"))
        if "editbrain.title" in (hit[1].get("props") or {}):
            m.command("title.edit", TX.tr("Edit the title…"), target=hit[1]["id"])
        m.sep()
        m.command("editbrain.lift", TX.tr("Lift the chosen"), chosen=True)
        m.command("editbrain.extract", TX.tr("Extract the chosen"), chosen=True)
        m.command("editbrain.add_edit", TX.tr("Add edit at the playhead"))
        ph = o.playhead_flicks()
        through = any(i["start"] == ph and i.get("through") for t in o.tracks if t["id"] not in o.tracks_off for i in t["items"])
        m.command("editbrain.join_edit", why=None if through else TX.tr("no through edit at the playhead on the selected tracks"))
        m.sep()
        self.speed_menu(m.sub(TX.tr("Speed"), help="task/speed"), chosen)
        t = m.sub(TX.tr("Transition"), help="task/transitions")
        t.command("transition.quick", TX.tr("Quick transition at the nearest cut"))
        t.command("transition.box")
        t.sep()
        for kind, title in TR.KINDS.items():
            t.command(f"transition.{kind}", title)
        t.sep()
        t.command("transition.remove", TX.tr("Remove the transition at the nearest cut"))
        clips = sorted({it["source"]["Clip"]["clip"] for it in chosen if "Clip" in it.get("source", {})})
        # Copy and paste as one submenu, the clip's gain with its sound, its alpha with its
        # picture.
        cp = m.sub(TX.tr("Copy and paste settings"), help="panel/inspector")
        cp.command("inspector.copy_settings", TX.tr("Copy settings"))
        cp.command("inspector.paste_settings", TX.tr("Paste settings"))
        cp.command("inspector.paste_settings_choose", TX.tr("Paste settings…"))
        p = None
        if any(it in tr["items"] for tr in o.tracks if tr["kind"] == "Video" for it in chosen):
            p = m.sub(TX.tr("Picture"), help="panel/inspector")
            p.command("inspector.lock_scale")
            p.command("inspector.window", TX.tr("Show in the Inspector"))
            p.command("inspector.flip_horizontal")
            p.command("inspector.flip_vertical")
            p.command("inspector.reset_transform")
            p.command("inspector.reset_frame")
            p.command("inspector.reset_compositing")
            p.command("inspector.reset_mask")
            p.command("inspector.reset_matte")
            p.command("inspector.show_matte_track")
            # Stabilize in Picture (the menu kept to 20).
            if hit[0]["kind"] == "Video" and "Clip" in (hit[1].get("source") or {}):
                st_ = (hit[1].get("props") or {}).get("editbrain.stabilize")
                p.sep()
                sm = p.sub(TX.tr("Stabilize"), help="task/stabilize")
                sm.command("stabilize.analyse", TX.tr("Analyze again") if st_ else TX.tr("Analyze"))
                sm.command("stabilize.toggle", TX.tr("Off (as it was)") if isinstance(st_, dict) and st_.get("on", True) else TX.tr("On"), why=None if st_ else TX.tr("not analyzed"))
                sm.command("stabilize.lock", TX.tr("Smooth (keep the camera's move)") if isinstance(st_, dict) and st_.get("mode") == "lock" else TX.tr("Lock (as on a tripod)"), why=None if st_ else TX.tr("not analyzed"))
                sm.sep()
                sm.command("stabilize.off", TX.tr("Take it off"), why=None if st_ else TX.tr("not stabilized"))
            if track["kind"] == "Video":  # frames in the picture clips, where the clips are
                p.sep()
                o.thumbs_menu(p)
            fx = m.sub(TX.tr("Effects"), help="panel/inspector")
            for name in ("inspector.add_blur", "inspector.add_sharpen", "inspector.add_vignette", "inspector.add_mosaic"):
                fx.command(name)
            fx.sep()
            fx.command("inspector.remove_effects")
            c = m.sub(TX.tr("Color"), help="task/colour")
            c.command("colour.window", TX.tr("Correct it in the Color tab"))
            c.command("colour.copy")
            c.command("colour.paste", why=None if getattr(self.owner.ctx._shell, "copied_correction", None) else TX.tr("no correction is copied"))
            c.command("colour.copy_to_uses")
            c.command("colour.bypass")
            c.command("colour.reset")
            if clips:
                c.sep()
                c.command("clip.colour", clips=clips)
                AL.add_menu(p, o.ctx.engine.clips(clips))
        sound = [it["id"] for it in chosen if any(it in tr["items"] for tr in o.tracks if tr["kind"] == "Audio")]
        if sound:
            a = m.sub(TX.tr("Sound"), help="task/sound")
            if clips:
                a.command("clip.gain", TX.tr("Clip gain…"), clips=clips)
            channels.add_menu(a, o.ctx, sound)
            a.command("timeline.waveforms", TX.tr("Waveforms"), checked=bool(o.waveforms))
            a.command("audio.mixer", TX.tr("Show the Audio Mixer"))
            a.command("audio.mixer_clips", TX.tr("The Mixer sets the clips"))
        elif clips:
            m.command("clip.gain", clips=clips)
        if "Clip" in (hit[1].get("source") or {}):
            mk = m.sub(TX.tr("Markers"), help="panel/markers")
            mk.command("marker.add", TX.tr("Add marker here"), target=hit[1]["id"], at=at)
            if not o.pair:
                mk.command("marker.set_boss", TX.tr("Set Boss here"), item=hit[1]["id"], at=at)
            else:
                mk.command("marker.break_pair")
        if one and track["kind"] == "Video" and "Clip" in (hit[1].get("source") or {}):
            SHOTS.add_menu(m.sub(TX.tr("Shot"), help="task/shots"), o.ctx, hit[1]["id"], (hit[1].get("props") or {}).get(SHOTS.PROP), o.shots.get(hit[1]["id"]))
        self.track_colour(m.sub(TX.tr("{track}: track color", track=track["name"])), track)
        return m

    def speed_menu(self, m, chosen):
        """A clip's Speed submenu: Speed…, Freeze frame, Backwards, Remove speed effect,
        and how frames and sound go at a speed, each choice ticked."""
        from editbrain_shell import speed_ui as SU
        r = SP.rate(chosen[0]) if chosen else None
        m.command("speed.box", TX.tr("Speed…"))
        m.command("speed.freeze_frame", TX.tr("Freeze frame at the playhead…"))
        m.command("speed.backwards", TX.tr("Backwards"), checked=bool(r and r[0] < 0), why=TX.tr("a freeze has no way round") if r and r[0] == 0 else None)
        m.command("speed.normal", TX.tr("Remove speed effect"), why=None if any(SP.rate(it) for it in chosen) else TX.tr("it plays at 100%"))
        m.command("speed.every_frame", TX.tr("Play every frame (slow motion)"))
        m.command("speed.add_key", TX.tr("Add a speed keyframe at the playhead"))
        m.sep()
        fr = m.sub(TX.tr("Frames between the clip's"), help="task/speed")
        now = SU.setting(chosen, "frames", "nearest")
        for k, title in ((k, TX.tr(t)) for k, t in SU.FRAMES):
            fr.command("speed.frames", TX.tr(title), checked=now == k, frames=k)
        so = m.sub(TX.tr("Sound at a speed"), help="task/speed")
        now = SU.setting(chosen, "sound", "left_out")
        for k, title in ((k, TX.tr(t)) for k, t in SU.SOUNDS):
            so.command("speed.sound", TX.tr(title), checked=now == k, sound=k)

    def point_menu(self, pt):
        """A chosen edit point: its sides, trimming, and the trim selections."""
        o = self.owner
        n = len(o.points)
        m = M.Menu(o.ctx, "timeline.point", TX.trn("{n} edit point chosen", "{n} edit points chosen", n), help="task/trimming", thing={"track": pt[0], "at": pt[1]})
        m.command("timeline.side_out", TX.tr("Take the end before"), checked=all(q[2] == "out" for q in o.points))
        m.command("timeline.side_in", TX.tr("Take the start after"), checked=all(q[2] == "in" for q in o.points))
        m.command("timeline.side_both", TX.tr("Take both sides (a roll)"), checked=all(q[2] == "both" for q in o.points))
        m.sep()
        m.command("timeline.trim_left_1", TX.tr("Trim a frame earlier"))
        m.command("timeline.trim_right_1", TX.tr("Trim a frame later"))
        m.command("timeline.trim_left_10", TX.tr("Trim ten frames earlier"))
        m.command("timeline.trim_right_10", TX.tr("Trim ten frames later"))
        m.command("timeline.let_go", TX.tr("Let go of the edit points"))
        o.trim_sets_menu(m.sub(TX.tr("Trim selections")))
        return m

    def lane_menu(self, track, at):
        """Empty space on a track."""
        o = self.owner
        m = M.Menu(o.ctx, "timeline.lane", TX.tr("{track} · empty", track=track["name"]), help="panel/timeline", thing={"track": track["id"], "at": at})
        m.command("timeline.select_right", TX.tr("Choose everything to the right"))
        m.command("timeline.select_left", TX.tr("Choose everything to the left"))
        m.command("timeline.let_go", TX.tr("Let go of what is chosen"), why=None if o.selected or o.points or o.chosen_transition else TX.tr("nothing is chosen"))
        m.sep()
        m.command("editbrain.mark_in", TX.tr("Mark in at the playhead"))
        m.command("editbrain.mark_out", TX.tr("Mark out at the playhead"))
        m.command("editbrain.clear_marks")
        m.sep()
        m.command("timeline.new_video_track")
        m.command("timeline.new_audio_track")
        self.zoom_menu(m.sub(TX.tr("Zoom")))
        o.views_menu(m.sub(TX.tr("Timeline views")))
        m.command("timeline.waveforms", TX.tr("Waveforms"), checked=bool(o.waveforms))
        m.command("timeline.scene_grouping", TX.tr("Scene grouping"), checked=o.scene_view.on)
        m.command("timeline.snapping", TX.tr("Snapping"), checked=o.snap)
        m.command("timeline.linked", TX.tr("Linked selection"), checked=o.linked)
        m.command("timeline.insert_mode", TX.tr("Drag by insert"), checked=o.insert_mode)
        m.command("timeline.show_tools", TX.tr("Show the tools strip"), checked=o.tools_shown)
        o.thumbs_menu(m)
        m.command("timeline.keyframes", TX.tr("Close the keyframe drawer") if o.drawer_of(track) else TX.tr("Open the keyframe drawer"), track=track["id"])
        self.track_colour(m.sub(TX.tr("{track}: track color", track=track["name"])), track)
        return m

    def ruler_menu(self, at):
        """The time ruler: marks and markers here, the ends, zoom."""
        o = self.owner
        m = M.Menu(o.ctx, "timeline.ruler", TX.tr("Time ruler"), help="panel/timeline", thing={"at": at})
        m.command("timeline.mark_in_here", TX.tr("Mark in here"), at=at)
        m.command("timeline.mark_out_here", TX.tr("Mark out here"), at=at)
        m.command("editbrain.clear_marks")
        m.command("marker.add", TX.tr("Add sequence marker here"), why=o.refuses("marker.add"), target=o.sequence, at=at)
        m.command("timeline.show_bottom_ruler", TX.tr("Timecode along the foot too"), checked=o.bottom_ruler)
        m.command("timeline.lock_ruler", TX.tr("Lock the time bar's height"), checked=o.ruler_locked)
        if o.side == "record":
            m.sep()
            r = m.sub(TX.tr("Render"))
            r.command("timeline.render_in_out")
            r.command("timeline.render_needed")
            r.command("timeline.render_items", why=None if o.selected else TX.tr("choose picture clips first"))
            r.command("timeline.delete_renders_in_out", TX.tr("Delete renders here"), at=at)
            r.command("timeline.delete_renders_in_out")
            r.sep()
            r.command("timeline.keep_renders", TX.tr("Keep this sequence's renders"), checked=o.keeps_renders())
            r.command("renders.cache", TX.tr("Render cache…"))
            r.command("timeline.background_renders", TX.tr("Background rendering"), checked=o.background_rendering())
            r.command("timeline.show_render_bar", TX.tr("Show the render bar"), checked=getattr(o, "render_bar_shown", True))
        m.sep()
        m.command("editbrain.go_to_start")
        m.command("editbrain.go_to_end")
        m.sep()
        self.zoom_menu(m)
        return m

    def zoom_menu(self, m):
        m.command("timeline.zoom_fit")
        m.command("timeline.zoom_in")
        m.command("timeline.zoom_out")
        m.command("timeline.zoom_medium")
        m.command("timeline.zoom_close")

    def track_colour(self, m, track):
        M.swatches(m, None, lambda h: self.owner.set_color(track, h), other=lambda: self.owner.pick_color(track), items=SWATCHES)

    def wheelEvent(self, e):
        if self.stroke_wheel(e):
            return
        d = e.angleDelta()
        if e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            self.owner.zoom_by(0.8 ** (d.y() / 120), around=self.flicks_at(e.position().x()), at_x=e.position().x())
        elif e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier or abs(d.x()) > abs(d.y()):
            self.owner.scroll_by(-(d.x() or d.y()) / 120 * 80 * self.owner.fpp)
        else:
            self.owner.scroll_tracks(-d.y() / 120 * 40)
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.owner.resized()


class NameEdit(QtWidgets.QLineEdit):
    """A track's name typed in its header: Enter or clicking away keeps it, Esc does not
    (`finished(keep)`)."""

    finished = None

    def keyPressEvent(self, e):
        if e.key() == QtCore.Qt.Key.Key_Escape and self.finished:
            self.finished(False)
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if self.finished:
            self.finished(True)


class ToolStrip(QtWidgets.QWidget):
    """The timeline's tool row (docs/design-guide.md: its tool column made a row): TOOL, the
    eleven tools in their groups, one lit, then the toolbars parked here (the side toolbar
    by default: its Put it ▸ Above the timeline), along the top of the lanes. It stands in
    for the toolbar band (kinds/toolband.py) while there is a timeline: hold, let_go, held."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        t = owner.ctx.theme
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(int(t.size("space_3")), int(t.size("space_1")), int(t.size("space_3")), int(t.size("space_1")))
        h.setSpacing(int(t.size("space_1")))
        self.label = QtWidgets.QLabel(TX.tr("Tool"))
        self.label.setFont(t.font("label"))
        self.label.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)
        h.addWidget(self.label)
        h.addSpacing(int(t.size("space_2")))
        self.buttons = {}
        side, icon = int(t.size("icon_button")), int(t.size("icon"))
        for name in TOOLS:
            b = H.tag(QtWidgets.QToolButton(checkable=True, autoRaise=True), f"timeline.tool_{name}")
            b.setFixedSize(side, side)
            b.setIconSize(QtCore.QSize(icon, icon))
            b.clicked.connect(lambda _=False, n=name: (owner.set_tool(n), self.refresh()))
            h.addWidget(b)
            self.buttons[f"timeline.tool_{name}"] = b
            if name in STRIP_BREAKS:
                h.addSpacing(int(t.size("space_3")))
        h.addSpacing(int(t.size("space_4")))
        self.parked = QtWidgets.QHBoxLayout()
        self.parked.setContentsMargins(0, 0, 0, 0)
        self.parked.setSpacing(int(t.size("space_3")))
        h.addLayout(self.parked)
        h.addStretch(1)
        self.held = []
        self.setFixedHeight(side + 2 * int(t.size("space_1")))
        self.refresh()

    def minimumSizeHint(self):
        # Never holding the timeline wide: narrower than its tools, the last of them (and
        # any toolbar parked after) go past its edge, the lanes keeping their room.
        return QtCore.QSize(int(self.owner.ctx.theme.size("icon_button")) * 4, super().minimumSizeHint().height())

    def show_tools(self, on):
        """The tools shown or not (Timeline ▸ Show tools); toolbars parked here stay."""
        self.label.setVisible(on)
        for b in self.buttons.values():
            b.setVisible(on)

    def refresh(self):
        o = self.owner
        sh = M.shell_of(o.ctx)
        t, ratio = o.ctx.theme, self.devicePixelRatioF()
        for action, b in self.buttons.items():
            name = action.removeprefix("timeline.tool_")
            on = name == o.tool()
            b.setChecked(on)
            pm = I.pixmap(action, int(t.size("icon")), t, ratio, on=on)
            if pm is not None:
                b.setIcon(QtGui.QIcon(pm))
            key = sh.key_text(action) if hasattr(sh, "key_text") else ""
            title, what = TOOLS[name]
            tip = f"{title}: {what}"
            b.setToolTip(f"{tip}  ({key})" if key else TX.tr("{tip}  (no key: give it one in the keymap editor)", tip=tip))

    # As the toolbar band (buttons.band): toolbars parked here.

    def hold(self, tb):
        if tb in self.held:
            return
        tb.window_.removeToolBar(tb)
        tb.setOrientation(QtCore.Qt.Orientation.Horizontal)
        tb.setMovable(False)
        self.parked.addWidget(tb)
        self.held.append(tb)
        tb.show()

    def let_go(self, tb):
        if tb in self.held:
            self.held.remove(tb)
            self.parked.removeWidget(tb)

    def give_back(self):
        """The timeline closing: its parked toolbars back to their window's edge."""
        for tb in list(self.held):
            self.parked.removeWidget(tb)
            tb.window_.addToolBar(B.AREAS["top"], tb)
            tb.setMovable(True)
        self.held = []


def documented(fn, doc):
    fn.__doc__ = doc
    return fn


@registry.panel("timeline", "Timeline")
class Timeline(KD.KeyDrawers, SD.StrokeDrawers, registry.Panel):
    """The record monitor's sequence; with a sequence in the source monitor, a Record and
    a Source tab above it, the Source one showing that sequence to look through, mark
    and cut from (never to change: load it in the record monitor for that)."""

    # The menu bar's Timeline menu, grouped (shell.panel_commands): working in the timeline
    # (its tracks, selecting, trimming, keyframes, zoom, what shows). None is a line; the
    # full titles are the items' tooltips, and the palette's. The tools are on the tools
    # strip and the numbered selections on their keys, not here.
    menu_groups = [
        (TX.tr_later("Tracks"), [("timeline.new_video_track", TX.tr_later("New picture track")), ("timeline.new_audio_track", TX.tr_later("New sound track")),
                    ("timeline.new_video_track_numbered", TX.tr_later("New picture track numbered…")),
                    ("timeline.new_audio_track_numbered", TX.tr_later("New sound track numbered…")), ("audio.add_bus", TX.tr_later("New bus")), None,
                    ("timeline.rename_track", TX.tr_later("Rename…")), ("timeline.delete_tracks", TX.tr_later("Delete")), None,
                    ("timeline.mute_tracks", TX.tr_later("Mute or unmute")), ("timeline.solo_tracks", TX.tr_later("Solo or unsolo")), ("timeline.lock_tracks", TX.tr_later("Lock or unlock"))]),
        (TX.tr_later("Super tracks"), [("timeline.super_make", TX.tr_later("Make of the tracks chosen")), ("timeline.super_collapse", TX.tr_later("Collapse or expand")),
                          ("timeline.super_rename", TX.tr_later("Name…")), ("timeline.super_dissolve", TX.tr_later("Dissolve"))]),
        (TX.tr_later("Select"), [("timeline.select_right", TX.tr_later("Everything after the playhead")), ("timeline.select_left", TX.tr_later("Everything before the playhead")),
                    ("timeline.nearest_edit", TX.tr_later("The nearest edit point")), ("timeline.let_go", TX.tr_later("Let go")), None,
                    ("timeline.all_tracks", TX.tr_later("Every track")), ("timeline.invert_tracks", TX.tr_later("Invert the track selection")),
                    ("timeline.save_tracks", TX.tr_later("Save the track selection as…"))]),
        (TX.tr_later("Trim"), [("trim.mode", TX.tr_later("Trim mode")), None,
                  ("timeline.trim_left_1", TX.tr_later("One frame earlier")), ("timeline.trim_right_1", TX.tr_later("One frame later")),
                  ("timeline.trim_left_10", TX.tr_later("Ten frames earlier")), ("timeline.trim_right_10", TX.tr_later("Ten frames later")), None,
                  ("timeline.side_out", TX.tr_later("Take the end before")), ("timeline.side_in", TX.tr_later("Take the start after")),
                  ("timeline.side_both", TX.tr_later("Take both sides (a roll)")), None,
                  ("timeline.last_trim", TX.tr_later("The last trim selection again")), None,
                  ("trim.shows_both", TX.tr_later("Trim shows both sides")), ("trim.shows_this", TX.tr_later("Trim shows this side")), ("trim.shows_off", TX.tr_later("Trim shows off"))]),
        (TX.tr_later("Keyframes"), [("timeline.keyframes", TX.tr_later("Show or hide the drawers")), ("timeline.add_keyframe", TX.tr_later("Add at the playhead")),
                       ("timeline.delete_keyframes", TX.tr_later("Delete the chosen")), ("timeline.reduce_keys", TX.tr_later("Reduce")), None,
                       ("timeline.key_mode", TX.tr_later("Track or clip keyframes")), ("timeline.source_keys", TX.tr_later("The source clip's own"))]),
        (None, [("timeline.snapping", TX.tr_later("Snapping")), ("timeline.linked", TX.tr_later("Linked selection")), ("timeline.insert_mode", TX.tr_later("Drag by insert")),
                ("timeline.auto_patching", TX.tr_later("Auto-patching"))]),
        (None, []),
        (TX.tr_later("Zoom"), [("timeline.zoom_in", TX.tr_later("In")), ("timeline.zoom_out", TX.tr_later("Out")), ("timeline.zoom_fit", TX.tr_later("Whole sequence")),
                  ("timeline.zoom_medium", TX.tr_later("Medium")), ("timeline.zoom_close", TX.tr_later("Close")), None,
                  ("timeline.keep_medium", TX.tr_later("Keep this as medium")), ("timeline.keep_close", TX.tr_later("Keep this as close"))]),
        (TX.tr_later("Show"), [("timeline.waveforms", TX.tr_later("Waveforms")), ("timeline.thumbnails", TX.tr_later("Picture thumbnails, next style")),
                  ("timeline.show_render_bar", TX.tr_later("The render bar")), ("timeline.show_bottom_ruler", TX.tr_later("Timecode along the foot")),
                  ("timeline.lock_ruler", TX.tr_later("Lock the time bar's height")),
                  ("timeline.show_tools", TX.tr_later("The tools strip")),
                  ("timeline.show_source", TX.tr_later("The source sequence")), ("timeline.paint_drawers", TX.tr_later("Paint drawers")), None,
                  ("timeline.taller", TX.tr_later("Taller tracks")), ("timeline.shorter", TX.tr_later("Shorter tracks")), None,
                  ("timeline.save_view", TX.tr_later("Save the view as…")), ("timeline.use_view", TX.tr_later("Use a saved view…"))]),
    ]
    # The rest of the timeline's commands, grouped for its tab's Timeline commands (the full
    # list): each has its home on a key, a right-click or the tools strip.
    menu_more = [
        (TX.tr_later("Track selections"), [("timeline.column_all", TX.tr_later("A whole column on or off")), ("timeline.forget_tracks", TX.tr_later("Delete a saved selection"))]),
        (TX.tr_later("Track selections") + "/" + TX.tr_later("Call up"), [(f"timeline.recall_tracks_{n}", str(n)) for n in range(1, 10)]),
        (TX.tr_later("Track selections") + "/" + TX.tr_later("Keep as"), [(f"timeline.keep_tracks_{n}", str(n)) for n in range(1, 10)]),
        (TX.tr_later("Trim selections"), [("timeline.keep_trim", TX.tr_later("Keep in the next free slot")), ("timeline.rename_trim", TX.tr_later("Name one…")),
                             ("timeline.forget_trim", TX.tr_later("Forget one…")), ("timeline.trim_typed", TX.tr_later("Trim by the number typed"))]),
        (TX.tr_later("Trim selections") + "/" + TX.tr_later("Call up"), [(f"timeline.recall_trim_{n}", str(n)) for n in range(1, 10)]),
        (TX.tr_later("Trim selections") + "/" + TX.tr_later("Keep as"), [(f"timeline.keep_trim_{n}", str(n)) for n in range(1, 10)]),
        (TX.tr_later("Tools"), [(f"timeline.tool_{n}", t) for n, (t, _) in TOOLS.items()]),
        (TX.tr_later("Marks"), [("timeline.mark_in_here", TX.tr_later("Mark in at the playhead")), ("timeline.mark_out_here", TX.tr_later("Mark out at the playhead"))]),
        (TX.tr_later("Clips"), [("timeline.off_on", TX.tr_later("Turn off or on")), ("timeline.only_this", TX.tr_later("Only this one")),
                   ("timeline.delete_chosen", TX.tr_later("Delete the chosen")),
                   ("timeline.remove_transition", TX.tr_later("Remove transition, or join through edits")),
                   ("timeline.move_into_sync", TX.tr_later("Move into sync")), ("timeline.slip_into_sync", TX.tr_later("Slip into sync"))]),
        (TX.tr_later("Chosen keyframes"), [("timeline.keys_up", TX.tr_later("Up a step")), ("timeline.keys_down", TX.tr_later("Down a step")),
                              ("timeline.keys_earlier", TX.tr_later("A frame earlier")), ("timeline.keys_later", TX.tr_later("A frame later")), None,
                              ("timeline.solo_keys", TX.tr_later("Solo off on the chosen tracks")), ("timeline.solo_keys_off", TX.tr_later("Solo off on every track")),
                              ("timeline.key_values", TX.tr_later("Values by sound keys")), None]
                             + [(f"timeline.keys_{w}", KF.INTERP_TITLES[w]) for w in KF.INTERPS]),
        (TX.tr_later("Paint drawers"), [("timeline.paint_drawers_close", TX.tr_later("Close every one")), ("timeline.remove_strokes", TX.tr_later("Remove the chosen strokes"))]),
        (TX.tr_later("Render"), [("timeline.render_in_out", TX.tr_later("In to out (else the whole sequence)")), ("timeline.render_needed", TX.tr_later("Everything that needs it")),
                    ("timeline.render_items", TX.tr_later("The chosen clips, with their effects")), ("timeline.make_sub_master", TX.tr_later("Make sub-master…")),
                    ("timeline.delete_renders_in_out", TX.tr_later("Delete renders in to out")), ("timeline.keep_renders", TX.tr_later("Keep this sequence's renders")),
                    ("renders.cache", TX.tr_later("Render cache…")), ("renders.delete_unused", TX.tr_later("Delete unused renders")), ("timeline.background_renders", TX.tr_later("Background rendering"))]),
    ]

    @staticmethod
    def menu_checked(shell, name):
        """Whether a Timeline menu entry is ticked (None: not a tick box)."""
        if name.startswith("timeline.tool_"):
            return getattr(shell, "timeline_tool", "arrow") == name.removeprefix("timeline.tool_")
        try:
            prefs = shell.engine.preferences("timeline.")
        except Exception:  # noqa: BLE001
            return None
        if name == "timeline.show_tools":
            return prefs.get(TOOLS_SHOWN) is not False
        if name == "timeline.show_source":
            tl = next((h.instance for h in shell.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)
            return tl is not None and tl.side == "source"
        if name == "timeline.linked":
            return prefs.get(LINKED) is not False
        if name == "timeline.insert_mode":
            return prefs.get(EDIT_MODE) == "insert"
        if name == "timeline.show_render_bar":
            return prefs.get(RENDER_BAR) is not False
        if name == "timeline.show_bottom_ruler":
            return prefs.get(BOTTOM_RULER) is True
        if name == "timeline.lock_ruler":
            return prefs.get(RULER_LOCKED) is True
        if name == "timeline.keep_renders":
            tl = next((h.instance for h in shell.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)
            return tl.keeps_renders() if tl is not None else None
        if name == "timeline.background_renders":
            try:
                return shell.engine.preferences(BACKGROUND).get(BACKGROUND) is not False
            except Exception:  # noqa: BLE001
                return None
        if name == "timeline.snapping":
            return prefs.get(SNAP) is not False
        return None

    keys = {
        "ctrl+/": "timeline.zoom_fit",
        "ctrl+]": "timeline.zoom_in", "ctrl+[": "timeline.zoom_out",
        "ctrl+1": "timeline.zoom_medium", "ctrl+2": "timeline.zoom_close",
        "ctrl+shift+1": "timeline.keep_medium", "ctrl+shift+2": "timeline.keep_close",
        "ctrl+arrowup": "timeline.taller", "ctrl+arrowdown": "timeline.shorter",
        "ctrl+shift+arrowright": "timeline.select_right", "ctrl+shift+arrowleft": "timeline.select_left",
        "ctrl+a": "timeline.all_tracks", "n": "timeline.snapping",
        "ctrl+y": "timeline.new_video_track", "ctrl+u": "timeline.new_audio_track",
        "ctrl+alt+y": "timeline.new_video_track_numbered", "ctrl+alt+u": "timeline.new_audio_track_numbered",
        ",": "timeline.trim_left_1", ".": "timeline.trim_right_1", "m": "timeline.trim_left_10", "/": "timeline.trim_right_10",
        "escape": "timeline.let_go",
        "shift+d": "timeline.off_on", "ctrl+shift+d": "timeline.only_this",
        "delete": "timeline.delete_chosen", "backspace": "timeline.delete_chosen",
        "alt+k": "timeline.keyframes", "alt+p": "timeline.paint_drawers", "alt+shift+k": "timeline.add_keyframe", "ctrl+alt+k": "timeline.source_keys",
        "arrowup": "timeline.keys_up", "arrowdown": "timeline.keys_down",
        "shift+arrowup": {"action": "timeline.keys_up", "args": {"steps": 10}}, "shift+arrowdown": {"action": "timeline.keys_down", "args": {"steps": 10}},
        "alt+arrowleft": "timeline.keys_earlier", "alt+arrowright": "timeline.keys_later",
        "alt+shift+arrowleft": {"action": "timeline.keys_earlier", "args": {"frames": 10}}, "alt+shift+arrowright": {"action": "timeline.keys_later", "args": {"frames": 10}},
        **{f"ctrl+alt+{n}": f"timeline.recall_tracks_{n}" for n in range(1, 10)},
        **{f"ctrl+alt+shift+{n}": f"timeline.keep_tracks_{n}" for n in range(1, 10)},
        "p": "timeline.side_out", "]": "timeline.side_in", "[": "timeline.side_both", "alt+u": "timeline.last_trim",
        "enter": "timeline.trim_typed",
        **{f"alt+{n}": f"timeline.recall_trim_{n}" for n in range(1, 10)},
        **{f"alt+shift+{n}": f"timeline.keep_trim_{n}" for n in range(1, 10)},
    }

    def build(self):
        self.size_text()
        self.sequence = 0
        self.side = "record"  # the monitor whose sequence it shows: "record", or "source" (its tab)
        self.source_sequence = 0  # the source monitor's sequence, if it holds one: the Source tab's
        self.tps = {1: None, 2: None}  # each monitor's transport, as self.tp is the shown one's
        self.kept_view = {}  # side -> (sequence, left, fpp, vscroll, fitted): where each tab was
        self.tracks, self.starts, self.names = [], {}, {}
        self.multicams = {}  # a multicam's id: (its angles' names in tile order, its default angle)
        self.source_angle = None  # the source monitor holds a multicam: the tile index of the angle an edit cuts in
        self.source_sound_angle = None  # and of the angle its sound tracks cut in (the same unless the group's sound is set apart)
        self.picture_angles = {}  # a multicam's id: its picture pieces here, [(start, end, angle's tile index)] in order
        self.caption_warned = set()  # caption cues that break their track's broadcast standard
        self.rate = (24000, 1001)
        self.heights = {}  # track id -> pixels, as kept with the sequence
        # Super tracks (super_tracks.py): the sequence's, and which of them this person has
        # collapsed, and how the tracks fold into lanes.
        self.fold = ST.Fold()
        self.init_drawers()  # keyframe drawers (key_drawer.py)
        self.init_stroke_drawers()  # paint drawers (stroke_drawer.py)
        self.clip_view = 0  # the source monitor's clip, shown on the Source tab to key
        self.fpp = FLICKS / 24  # flicks a pixel
        self.left = 0  # flicks at the lanes' left edge
        self.vscroll = 0
        self.bottom_ruler = False
        self.ruler_locked = False
        self.fitted = True  # zoomed to fit: a change of length or width fits again
        self.tp = None  # the record monitor's transport: (frame, at_us, motion, end)
        self.ph = None  # the playhead when the view last followed it
        self.follow = "page"
        self.waveforms = True
        self.word_tips = True
        self.tiles = collections.OrderedDict()  # (track, tile, height, color, zoom) -> its waveform drawn, at self.tiles_fpp; the last used last, no more than TILES_MOST bytes
        self.tile_h = {}  # track -> the height its tiles are made at (one set a track)
        self.wave_again = QtCore.QTimer(singleShot=True, interval=500)  # peaks still being made: looked for again
        self.wave_again.timeout.connect(self.wave_look_again)
        self.shots = {}  # a shot's item: how it stands, as its tag says it
        self.shot_timer = QtCore.QTimer(interval=SHOTS.LOOK_MS)  # while a shot is out: has its result come back?
        self.shot_timer.timeout.connect(self.shots_look_again)
        self.thumbs = "off"
        self.thumb_cache = {}  # (clip, flicks into it, width) -> QImage
        self.thumb_aspect = {}  # clip -> width / height of its frames
        self.thumb_wants = set()
        self.thumb_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.thumb_timer.timeout.connect(self.fetch_thumbs)
        self.thumb_retry = QtCore.QTimer(singleShot=True, interval=200)
        self.thumb_retry.timeout.connect(self.fetch_thumbs)
        self.tiles_fpp = None
        # New waveform tiles are asked of the engine and worked out off this thread
        # (WaveMaker): a redraw draws the tiles it has and never waits on the engine.
        self.wave_asked = set()  # tile keys asked for and not yet answered
        self.wave_partial = set()  # tiles drawn from peaks still being made
        self.wave_retry = set()  # of those, the ones to ask for again
        self.wave_gen = 0  # goes up when the sound may have changed: answers from before are dropped
        self.wave_maker = None
        self.color_by = "track"
        self.clip_colors = {}  # clip id -> its color
        self.presets = dict(DEFAULT_PRESETS)
        self.snap = True
        self.auto_patching = False  # timeline.auto_patch (read with the preferences)
        self.auto_seen = None  # what auto-patching last followed (load_patch)
        self.snap_px = SNAP_PX
        self.linked = True  # choosing a piece chooses its linked pieces
        self.tools_shown = True
        self.tracks_off = set()  # tracks whose selectors are off, as kept with the sequence
        self.muted, self.soloed, self.silent = set(), set(), set()  # as kept with the sequence; silent: left out of what plays
        self.track_sets = {}  # the saved track selections: slot -> [V1, A1...]
        self.transitions = {}  # track id -> [GetTransitions' rows], as they play
        self.marker_rows, self.pair = [], None  # GetMarkers: the sequence's markers and clip markers in it, its relative sync pair
        self.markers_on = {}  # item id -> its clip markers' rows
        self.automasks = {}  # item id -> its automatic masks' (ticks, spans), sequence flicks
        self.stab_conf = {}  # item id -> its stabilize analysis's [(from, to, confidence)], sequence flicks
        self.automask_live = {}  # item id -> a propagation going's spans so far (file frames)
        self.chosen_transition = None  # (track id, incoming item id, edge) chosen on its band
        self.drag_band = None  # a band's end being dragged: {"row", "before", "after"}
        self.selected = set()  # item ids
        self.scene_view = TSC.View(self)  # Scene grouping (timeline_scenes.py)
        self.seq_props = {}  # the record sequence's properties (its scenes grouped by hand)
        self.points = set()  # edit points chosen: (track id, at, side), side "out", "in" or "both"
        self.watch = None  # the watched point among them: the cut the monitors show and the loop plays round
        self.trim_sets, self.trim_recent = {}, []  # the sequence's kept trim selections: slot -> shape; the last eight let go
        self.trim_touched = False  # the trim selection held has been trimmed or had a side changed
        self.recalled = None  # the points as a kept trim selection was called up (unchanged: not kept again)
        self.recent_cursor = None  # the last-trim shape Alt+U called up last, to go back from
        self.trim_counts = {}  # frames each side ("out", "in") has been trimmed since the selection was made
        self.trim_typed = ""  # a trim typed on the keypad, waiting for Enter
        self.item_trim = "slide"  # what the trim keys do to chosen items: "slide" or "slip" ([ switches)
        self.record_back = None  # (the sequence, until when): put back in the record monitor after a trim by playing, the engine's word of it awaited
        self.at_limit = False  # the last trim stopped at a limit or was refused: the points drawn with its bracket
        self.play_trimming = None  # trimming by playing: {"start" frame, "follow" side, "rate"}
        self.trim_rolls = (LOOP_AROUND, LOOP_AROUND)  # the trim loop's pre-roll and post-roll, flicks
        # A loop round the edit points, started by trimming from the keys: None, "asked"
        # (not seen moving yet) or "playing" (until the record monitor stops).
        self.looping = None
        # The source monitor's clip's tracks, and where each goes in this sequence: the
        # patch kept with it (as edits read it) and the engine's plan through it.
        self.source_clip, self.source_names = 0, []
        self.patch, self.source_off = {}, set()
        self.plan = {"placed": {}, "left_out": [], "added": []}
        self.patch_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.patch_timer.timeout.connect(self.load_patch)
        # A move being dragged: what moves, and the edit it makes as the mouse goes, made
        # in a preview the engine plays (and this panel reads) until it is let go.
        self.drag = None
        self.flash = None  # (flicks, until): a line where a snap took hold, for a moment
        self.flash_timer = QtCore.QTimer(singleShot=True, interval=FLASH_MS)
        self.flash_timer.timeout.connect(lambda: self.canvas.update())
        self.drag_timer = QtCore.QTimer(singleShot=True, interval=0)  # mouse moves made once a pass
        self.drag_timer.timeout.connect(self.apply_drag)
        # Trimming by playing: the trim made in the preview as it plays, so the cuts move in
        # the timeline.
        self.play_trim_timer = QtCore.QTimer(interval=PLAY_TRIM_MS)
        self.play_trim_timer.timeout.connect(self.play_trim_tick)
        # A level line being dragged: {"from": {item id: dB at the press}, "by": dB,
        # "open": a preview begun}, sent once a pass.
        self.level_drag = None
        self.level_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.level_timer.timeout.connect(self.apply_level)
        self.pan_drag = None  # {"from": {item: pan}, "by", "open"} while a pan mark is dragged
        self.pan_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.pan_timer.timeout.connect(self.apply_pan)

        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        # Record and Source: shown only while the source monitor holds a sequence.
        self.tabs = QtWidgets.QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.tabs.addTab(TX.tr("Record"))
        self.tabs.addTab(TX.tr("Source"))
        H.tag(self.tabs, "timeline.show_source")
        self.tabs.tabBarClicked.connect(lambda i: self.show_side("source" if i == 1 else "record"))
        self.tabs.hide()
        # The header's Record / Source shows the choice now (docs/design-guide.md); the tab
        # bar is kept, never drawn, as what says whether it is offered and its names.
        self.tabs_holder = QtWidgets.QWidget()
        QtWidgets.QVBoxLayout(self.tabs_holder).addWidget(self.tabs)
        self.tabs_holder.hide()
        v.addWidget(self.tabs_holder)
        self.sync_bar = SM.Bar(self.ctx._shell)  # Sync mode's steps, while it is on
        v.addWidget(self.sync_bar)
        self.tabs_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.tabs_timer.timeout.connect(self.follow_source)
        self.canvas = Canvas(self)
        self.strip = ToolStrip(self)  # the tool row, across the top of the lanes
        v.addWidget(self.strip)
        v.addWidget(self.canvas, 1)
        # A notice over the foot of the tracks: what a trim by playing is doing, and why a
        # trim was refused, staying until the selection changes or it is closed (the status
        # bar's line was gone before it could be read).
        self.notice = C.Banner(self.ctx, "", "", tone="info", closable=True, on_close=self.clear_notice)
        self.notice.setParent(self.canvas)
        for b in self.notice.findChildren(QtWidgets.QAbstractButton):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.notice.hide()
        self.take_parked()
        bar = QtWidgets.QHBoxLayout()
        bar.setContentsMargins(HEADER_W, 2, 4, 2)
        self.bar = bar
        self.hbar = QtWidgets.QScrollBar(QtCore.Qt.Orientation.Horizontal)
        self.hbar.valueChanged.connect(self._hbar)
        bar.addWidget(self.hbar, 1)
        self.buttons = {}
        for name, text, tip in (("fit", TX.tr("Fit"), TX.tr("The whole sequence (Ctrl+/)")),
                                ("medium", TX.tr("Med"), TX.tr("The medium zoom (Ctrl+1); Shift keeps the span shown now as it")),
                                ("close", TX.trc("zoom", "Close"), TX.tr("The close zoom (Ctrl+2); Shift keeps the span shown now as it"))):
            b = H.tag(QtWidgets.QToolButton(text=text, toolTip=tip), f"timeline.zoom_{name}")
            b.clicked.connect(lambda _=False, n=name: self._button(n))
            bar.addWidget(b)
            self.buttons[name] = b
        self.snap_button = H.tag(QtWidgets.QToolButton(text=TX.tr("Snap"), checkable=True, toolTip=TX.tr("Snapping on or off (N): moves, trims and the playhead catch on cuts, marks and the playhead")), "timeline.snapping")
        self.snap_button.clicked.connect(lambda _=False: self.snapping())
        bar.addWidget(self.snap_button)
        # What a drag does: overwrite or insert (Ctrl held while dragging: the other).
        self.mode_button = H.tag(QtWidgets.QToolButton(text=TX.tr("Overwrite"), checkable=True,
                                                       toolTip=TX.tr("What dragging does: Overwrite (what is under is replaced, nothing moves) or Insert "
                                                               "(room opens, what follows moves later). Hold Ctrl while dragging for the other.")),
                                 "timeline.insert_mode")
        self.mode_button.clicked.connect(lambda _=False: self.toggle_insert_mode())
        self.mode_button.setChecked(getattr(self, "insert_mode", False))
        self.mode_button.setText(TX.tr("Insert") if getattr(self, "insert_mode", False) else TX.tr("Overwrite"))
        bar.addWidget(self.mode_button)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal, minimum=0, maximum=SLIDER_STEPS)
        self.slider.setFixedWidth(160)
        self.slider.valueChanged.connect(self._slider)
        bar.addWidget(self.slider)
        v.addLayout(bar)
        # The redesign (docs/design-guide.md): these are in the panel's header now (header()),
        # the bar under the lanes keeping the scroll; the widgets stay, hidden, for scripts.
        for b in list(self.buttons.values()) + [self.snap_button, self.mode_button]:
            b.hide()
        self.hdr = None
        self.widget = w

        self.ticker = QtCore.QTimer(interval=round(TICK_MS), timerType=QtCore.Qt.TimerType.PreciseTimer)
        self.ticker.timeout.connect(self.tick)
        self.reload_timer = QtCore.QTimer(singleShot=True, interval=0)  # a burst of steps is read once
        self.reload_timer.timeout.connect(self.load)
        self.settings()
        self.load()
        return w

    # The engine's state.

    def settings(self):
        try:
            prefs = self.ctx.engine.preferences("timeline.")
        except Exception:  # noqa: BLE001  (the stand-in engine, checking)
            prefs = {}
        self.follow = prefs.get(FOLLOW) if prefs.get(FOLLOW) in ("page", "scroll") else "page"

        def secs(v):
            return round(float(v) * FLICKS) if isinstance(v, (int, float)) and 0 <= v <= 60 else LOOP_AROUND
        self.trim_rolls = (secs(prefs.get(TRIM_PREROLL)), secs(prefs.get(TRIM_POSTROLL)))
        sh = self.ctx._shell
        if prefs.get(TV.SHOWS) in dict(TV.CHOICES) and prefs.get(TV.SHOWS) != getattr(sh, "trim_shows", None) and getattr(sh, "trim_shows", None) is not None:
            sh.trim_shows, sh.trim_followed = prefs[TV.SHOWS], None  # changed elsewhere (Settings, a script)
            if self.points:
                QtCore.QTimer.singleShot(0, lambda: TV.follow(self))
        self.color_by = "clip" if prefs.get(COLOR_BY) == "clip" else "track"
        self.waveforms = prefs.get(WAVEFORMS) is not False
        if hasattr(self, "scene_view"):
            self.scene_view.settings(prefs)
            self.sync_header()
            QtCore.QTimer.singleShot(0, self.scene_view.suggest)
        self.thumbs = prefs.get(THUMBS) if prefs.get(THUMBS) in THUMB_CHOICES else "off"
        self.key_values = prefs.get(KD.KEY_VALUES) is not False
        self.word_tips = prefs.get(WORD_TIPS) is not False
        self.wave_zoom = WV.zoom_of(self.ctx)
        self.snap = prefs.get(SNAP) is not False
        self.past_end = prefs.get(PAST_END) is True
        if POINTER_K.get(prefs.get(POINTER), 1) != getattr(self, "pointer", 1):
            self.pointer = POINTER_K.get(prefs.get(POINTER), 1)
            c = self.canvas
            c.cursors = {side: trim_cursor(side, round(pointer_size() * self.pointer)) for side in ("out", "in", "both")}
            c.unsetCursor()  # the next move over it sets the one for where it is
        self.linked = prefs.get(LINKED) is not False
        auto = prefs.get(AUTO_PATCH) is True
        if auto and not getattr(self, "auto_patching", False):
            self.auto_seen = None  # turned on: the patch follows at once
        self.auto_patching = auto
        self.insert_mode = prefs.get(EDIT_MODE) == "insert"
        if hasattr(self, "mode_button"):
            self.mode_button.setChecked(self.insert_mode)
            self.mode_button.setText(TX.tr("Insert") if self.insert_mode else TX.tr("Overwrite"))
        self.tools_shown = prefs.get(TOOLS_SHOWN) is not False
        self.ruler_locked = prefs.get(RULER_LOCKED) is True
        foot = prefs.get(BOTTOM_RULER) is True
        if foot != getattr(self, "bottom_ruler", False):
            self.bottom_ruler = foot
            if hasattr(self, "canvas"):
                self.clamp()
                self.canvas.update()
        shown = prefs.get(RENDER_BAR) is not False
        if shown != getattr(self, "render_bar_shown", True):
            self.render_bar_shown = shown
            self.fetch_render_bar()
        self.render_bar_shown = shown
        if hasattr(self, "strip"):
            self.strip.show_tools(self.tools_shown)
            self.snap_button.setVisible(False)  # in the header (docs/design-guide.md)
            self.bar_margin()
            self.strip.refresh()
        px = prefs.get(SNAP_DISTANCE)
        self.snap_px = int(px) if isinstance(px, (int, float)) and 2 <= px <= 40 else SNAP_PX
        if hasattr(self, "snap_button"):
            self.snap_button.setChecked(self.snap)
        self.sync_header()
        self.canvas.update() if hasattr(self, "canvas") else None
        self.presets = {**DEFAULT_PRESETS, **{k: v for k, v in (prefs.get(PRESETS) or {}).items() if k in DEFAULT_PRESETS and isinstance(v, (int, float)) and v > 0}}
        want = prefs.get(TIMELINE_COLUMNS) if isinstance(prefs.get(TIMELINE_COLUMNS), dict) else {}
        if {k: want.get(k, v) for k, v in USUAL_COLUMNS.items()} != COLS and not (getattr(self, "canvas", None) and self.canvas.held and self.canvas.held[0] == "column"):
            columns(want)
            if hasattr(self, "canvas"):
                self.canvas.updateGeometry()
                self.canvas.update()
        bar = prefs.get(RULER_HEIGHT, USUAL_RULER)
        if bar != RULER_PX and not (getattr(self, "canvas", None) and self.canvas.held and self.canvas.held[0] == "ruler"):
            ruler_height(bar)
            if hasattr(self, "canvas"):
                self.canvas.updateGeometry()
                self.canvas.update()

    def held_clip(self):
        """The clip the source monitor holds (not a sequence), or 0."""
        m = self.ctx.monitors["source"]
        return m.target if not m.sequence and m.target else 0


    def asked_aside(self):
        """Where this timeline's decorations are asked (aside.py): off the shell's thread."""
        if getattr(self, "aside", None) is None:
            from editbrain_shell.aside import Aside
            self.aside = Aside(self.ctx.engine, getattr(self, "canvas", None), "timeline aside")  # not text
        return self.aside

    def fetch_transitions(self, seq):
        """The sequence's transitions as they play. Asked for at once: while its sound
        files are still being opened (a reel's first time on this machine, over shared
        storage) those against them are left out, and they are asked for again as the
        files come, where waiting for them held the shell for seconds. Asked aside (the
        bands drawn when they come, those before kept until then; waiting held the shell
        for seconds at each edit on a big reel), except over a preview, which only the
        shell's own connection sees."""
        def got(answer):
            if self.sequence != seq:
                return  # another sequence shown since
            rows, opening = ([], 0) if isinstance(answer, Exception) else answer  # no sequence there now
            self.transitions = {}
            for r in rows:
                self.transitions.setdefault(r["track"], []).append(r)
            if self.chosen_transition and not any((r["item"], r.get("edge", "")) == self.chosen_transition[1:] for r in self.transitions.get(self.chosen_transition[0], [])):
                self.chosen_transition = None
            if hasattr(self, "canvas"):
                self.canvas.update()
            if opening and not getattr(self, "transitions_due", False):
                self.transitions_due = True
                QtCore.QTimer.singleShot(500, lambda: self.transitions_again(seq))
        if self.drag is not None or getattr(self.ctx._shell, "ai_preview", None):
            try:
                answer = self.ctx.engine.transitions_so_far(seq)
            except Exception as ex:  # noqa: BLE001  (no sequence there now)
                answer = ex
            got(answer)
            return
        self.asked_aside().ask("transitions", lambda e: e.transitions_so_far(seq), got)

    def transitions_again(self, seq):
        self.transitions_due = False
        if self.sequence != seq:
            return
        self.fetch_transitions(seq)

    def load(self):
        """Read the shown monitor's sequence again (the record monitor's, or the source's
        on its tab; a clip in the source monitor shown as its tracks, to key)."""
        if self.side == "source" and not self.ctx.monitors["source"].sequence:
            if self.held_clip() and (getattr(self, "clip_view", 0) or getattr(self, "want_clip_view", False)):
                self.want_clip_view = False
                self.load_clip_view(self.held_clip())
                return
            self.side = "record"
            self.tp = self.tps[1]
        self.clip_view = 0
        seq = self.sequence if self.trim_plays_record() else self.ctx.monitors[self.side].sequence
        if seq != self.sequence:
            self.letting_go(set())  # the trim selection held is kept as the old sequence's last
            TV.give_back(self.ctx._shell)
            self.sequence, self.fitted, self.vscroll = seq, True, 0
            self.transitions, self.render_stretches = {}, []  # the other sequence's, until this one's come
            self.heights, self.tracks_off, self.selected, self.points = {}, set(), set(), set()
            self.watch, self.trim_sets, self.trim_recent, self.recalled, self.recent_cursor = None, {}, [], None, None
            self.muted, self.soloed = set(), set()
            self.wave_zooms, self.track_wave_zooms = {}, {}
            self.drawer_h, self.key_solo, self.key_chosen = {}, {}, set()
            self.paint_h, self.paint_chosen, self.paint_scroll = {}, set(), {}
            self.patch, self.source_off = {}, set()
            if seq:
                try:
                    views = self.ctx.engine.view(seq).get(seq, {})
                    self.heights = {int(k): v for k, v in (views.get(HEIGHTS) or {}).items()}
                    self.load_drawers(views)
                    self.load_stroke_drawers(views)
                    self.tracks_off = set(views.get(TRACKS_OFF) or [])
                    self.wave_zooms = dict(views.get(WV.ITEM_ZOOMS) or {})
                    self.track_wave_zooms = dict(views.get(WV.TRACK_ZOOMS) or {})
                    self.muted, self.soloed = set(views.get(MUTED) or []), set(views.get(SOLOED) or [])
                    self.patch = {k: int(v) for k, v in (views.get(PATCH) or {}).items()}
                    self.source_off = set(views.get(SOURCE_OFF) or [])
                    self.trim_sets = dict(views.get(TS.TRIM_SETS) or {})
                    self.trim_recent = list(views.get(TS.TRIM_RECENT) or [])
                    self.track_sets = self.ctx.engine.view(PROJECT_VIEW).get(PROJECT_VIEW, {}).get(TRACK_SETS) or {}
                except Exception:  # noqa: BLE001
                    pass
        self.show_tabs()
        if not seq:
            self.tracks, self.starts = [], {}
            self.refit()
            return
        try:
            # Its own drag's preview, or an AI's (kept or dropped from the bar above).
            ai = bool(getattr(self.ctx._shell, "ai_preview", None))
            tl = self.ctx.engine.timeline(seq, preview=self.drag is not None or ai)
        except Exception as e:  # noqa: BLE001  (gone, or no engine)
            self.ctx.say(f"timeline: {e}")
            self.tracks, self.starts = [], {}
            self.refit()
            return
        r = tl.get("rate") or {}
        if isinstance(r, dict) and r.get("num"):
            self.rate = (r["num"], r["den"])
        elif isinstance(r, list) and len(r) == 2:
            self.rate = tuple(r)
        self.tracks = tl.get("tracks", [])
        for t in self.tracks:
            t["items"] = sorted(t.get("items", []), key=lambda it: it["start"])
        self.seq_props = tl.get("props") or {}
        self.scene_view.forget()
        QtCore.QTimer.singleShot(0, self.scene_view.suggest)
        self.refold()
        self.fetch_sub_masters()
        self.fetch_shots()
        self.starts = {t["id"]: [it["start"] for it in t["items"]] for t in self.tracks}
        self.silent = silent(self.tracks, self.muted, self.soloed)
        self.caption_warned = set()
        for t in self.tracks:  # caption cues breaking their standard, outlined
            if t["kind"] == "Caption" and t["items"]:
                try:
                    self.caption_warned |= {c["item"] for c in self.ctx.engine.captions(t["id"])["cues"] if c["warnings"]}
                except Exception:  # noqa: BLE001  (an engine without captions)
                    pass
        self.fetch_transitions(seq)
        got = MR.fetch(self.ctx.engine, sequence=seq)
        self.marker_rows, self.pair = got["markers"], got["pair"]
        self.fetch_render_bar()
        self.markers_on = {}
        for row in self.marker_rows:
            if row["kind"] != "sequence":
                self.markers_on.setdefault(row["item"], []).append(row)
        # Automatic masks: a tick at each clicked frame, a strip where it has frames.
        self.automasks = {}
        for t_ in self.tracks:
            for it_ in t_["items"]:
                if (it_.get("props") or {}).get("editbrain.matte_pictures") or it_["id"] in self.automask_live:
                    self.automasks_for(it_["id"], it_)
        # Stabilized items: how sure their analysis was, frame by frame.
        self.stab_conf = {}
        for t_ in self.tracks:
            for it_ in t_["items"]:
                st_ = (it_.get("props") or {}).get("editbrain.stabilize")
                if isinstance(st_, dict) and st_.get("track") and t_["kind"] == "Video":
                    self.stab_conf_for(it_, st_["track"])
        if self.level_drag is None:  # dragging a level, they stay as it began: stretched (level_scale)
            self.wave_forget()  # an edit may have changed any sound
        here = {it["id"] for t in self.tracks for it in t["items"]}
        self.selected &= here  # an edit or undo may have taken some away
        self.points = {pt for pt in self.points if self.is_point(pt)}
        if self.watch not in self.points:
            self.watch = TS.default_watch(self.tracks, self.points, self.silent)
        if self.points or TV.showing(self.ctx._shell) or TV.mode(self.ctx._shell):
            TV.follow(self)  # trim mode left, too, when an edit or undo took its points away
        self.load_patch()
        clips = {it["source"]["Clip"]["clip"] for t in self.tracks for it in t["items"]
                 if isinstance(it.get("source"), dict) and "Clip" in it["source"]}
        if clips:  # read again each time: a bin may have renamed or recolored one
            try:
                for ob in self.ctx.engine.objects(ids=sorted(clips)):
                    self.names[ob["id"]] = ob["props"].get("editbrain.name", f"clip {ob['id']}")
                    self.clip_colors[ob["id"]] = ob["props"].get(COLOR)
                    if ob["kind"] == "editbrain.multicam":  # its pieces named by their angle, numbered as its tiles
                        angles = [a.get("name", "") for a in ob["props"].get("editbrain.angles") or []]
                        self.multicams[ob["id"]] = (angles, ob["props"].get("editbrain.default_angle") or (angles[0] if angles else ""))
            except Exception:  # noqa: BLE001
                pass
        # Each multicam's picture pieces, so a sound piece playing another angle than the
        # picture over it can say so.
        self.picture_angles = {}
        for t in self.tracks:
            if t["kind"] != "Video":
                continue
            for it in t["items"]:
                mc = self.multicam_of(it) if self.multicams else None
                if mc is not None and mc[0] is not None:
                    self.picture_angles.setdefault(it["source"]["Clip"]["clip"], []).append((it["start"], it["start"] + it["dur"], mc[0]))
        for spans in self.picture_angles.values():
            spans.sort()
        # Each angle's picture over the cut, for the coverage strip under multicam pieces.
        self.coverage = {}
        if self.multicams and self.sequence:
            try:
                self.coverage = self.ctx.engine.multicam_grid(self.sequence).get("coverage") or {}
            except Exception:  # noqa: BLE001  (no group under it any more)
                self.coverage = {}
        self.refit()
        # The Audio Mixer takes its tracks from here: told once they are read, or it
        # showed the tracks as they were before the change (a track's new color reached
        # it only at its next refresh).
        for h in list(getattr(self.ctx._shell, "widgets", {}).values()):
            if (getattr(h, "panel", None) or {}).get("kind") == "mixer" and hasattr(h, "follow_timer"):
                h.follow_timer.start()

    def fetch_render_bar(self):
        """The record sequence's render bar from the engine (GetRenderBar): what is
        rendered, rendering, or would drop frames."""
        if self.side != "record" or not self.sequence or not getattr(self, "render_bar_shown", True):
            self.render_stretches = []
            if hasattr(self, "canvas"):
                self.canvas.update()
            return
        seq = self.sequence

        def got(answer):
            # Asked aside (aside.py): the bar drawn when it comes, as it was until then.
            if self.sequence != seq or self.side != "record" or not getattr(self, "render_bar_shown", True):
                return
            self.render_stretches = [] if isinstance(answer, Exception) else answer.get("stretches") or []  # an engine from before renders, or no project
            if hasattr(self, "canvas"):
                self.canvas.update()
        self.asked_aside().ask(TX.tr("render bar"), lambda e: e.render_bar(seq), got)

    def render_range(self, whole=False):
        """The marks in flicks (from, to), else the whole sequence (0, 0); and which."""
        i, o = self.marks()
        if not whole and i is not None and o is not None and o > i:
            return i, o, TX.tr("in to out")
        return 0, 0, TX.tr("the whole sequence")

    def fetch_shots(self):
        """How each of the sequence's shots stands (GetShots), asked only when it has one;
        while one is out, asked again every few seconds, to say when its result is back."""
        was = self.shots
        self.shots = {}
        if self.side == "record" and self.sequence and any(SHOTS.PROP in (it.get("props") or {}) for t in self.tracks for it in t["items"]):
            try:
                rows = self.ctx.engine.shots(self.sequence)["shots"]
            except Exception:  # noqa: BLE001  (no project)
                rows = []
            self.shots = {r["item"]: SHOTS.tag(r) for r in rows}
            waiting = any(r["state"] in SHOTS.WAITING for r in rows)
        else:
            waiting = False
        if waiting != self.shot_timer.isActive():
            self.shot_timer.start() if waiting else self.shot_timer.stop()
        return self.shots != was

    def shots_look_again(self):
        if self.fetch_shots() and hasattr(self, "canvas"):
            self.canvas.update()

    def fetch_sub_masters(self):
        """Which of the sequence's sub-masters are out of date (GetSubMasters), asked only
        when it has one."""
        self.sub_masters = {}
        if self.side != "record" or not self.sequence or not any(SUB.is_one(it) for t in self.tracks for it in t["items"]):
            return
        try:
            self.sub_masters = {r["item"]: r["out_of_date"] for r in self.ctx.engine.sub_masters(self.sequence)}
        except Exception:  # noqa: BLE001  (no project)
            pass

    def sub_master_item(self, item=None):
        """The sub-master's (track, item) for a command: the one named, else the one chosen."""
        for t in self.tracks:
            for it in t["items"]:
                if SUB.is_one(it) and (it["id"] == item if item else it["id"] in self.selected):
                    return t, it
        raise RuntimeError(TX.tr("choose a sub-master in the timeline"))

    @registry.panel_action("timeline.make_sub_master", "Make sub-master")
    def make_sub_master(self, name=None, sound=None, in_cut=None):
        """Render what is between the marks on the picture tracks turned on into one clip,
        and cut it in on a new track above: the stretch then plays as one file, and what
        it was made from stays under it, as it was. The box asks its name, whether to
        take the sound tracks turned on too (as a stereo mix, in its clip), and whether
        to cut it in or only put its clip in the bin Sub-masters. One undo step once it
        is made; the Output panel shows it rendering."""
        if self.side != "record" or not self.sequence:
            raise RuntimeError(TX.tr("Make sub-master: no sequence in the record monitor"))
        i, o = self.marks()
        if i is None or o is None or o <= i:
            raise RuntimeError(TX.tr("Make sub-master: mark in and out over the stretch first"))
        on = [t for t in self.tracks if t["id"] not in self.tracks_off and not SUB.is_one(next(iter(t["items"]), {}))]
        video = [t for t in on if t["kind"] == "Video"]
        if not video:
            raise RuntimeError(TX.tr("Make sub-master: turn on the picture tracks to take"))
        f = self.frame_flicks()
        if name is None:
            st = self.ctx.monitors[self.side]
            n = sum(1 for t in self.tracks for it in t["items"] if SUB.is_one(it)) + 1
            what = f"{st.timecode(int(i // f))} to {st.timecode(int(o // f))} of {self.title_of_sequence()}"
            got = SUB.ask(self.ctx, self.canvas, f"{self.title_of_sequence()} sub-master {n}", what, ", ".join(t["label"] for t in video[::-1]))
            if got is None:
                return
            name, sound, in_cut = got["name"], got["sound"], got["in_cut"]
        tracks = [t["id"] for t in video] + ([t["id"] for t in on if t["kind"] == "Audio"] if sound else [])
        self.ctx.engine.make_sub_master(self.sequence, int(i // f), int(-(-o // f)), tracks=tracks, name=name or "", in_cut=in_cut is not False)
        self.ctx.say(TX.tr("Making the sub-master {name}: the Output panel shows it", name=name) if name else TX.tr("Making the sub-master: the Output panel shows it"))

    def title_of_sequence(self):
        try:
            return next(s["name"] for s in self.ctx.engine.sequence_names() if s["id"] == self.sequence)
        except Exception:  # noqa: BLE001
            return TX.tr("the sequence")

    @registry.panel_action("timeline.sub_master_again", "Make the sub-master again")
    def sub_master_again(self, item=None):
        """Render the chosen sub-master anew, over the same stretch and from the same
        tracks as they are now; its item then plays the new clip. One undo step."""
        _t, it = self.sub_master_item(item)
        self.ctx.engine.make_sub_master(self.sequence, again=it["id"])
        self.ctx.say(TX.tr("Making {name} again: the Output panel shows it", name=it["props"][SUB.PROP].get("name") or TX.tr("the sub-master")))

    @registry.panel_action("timeline.sub_master_show", "Show what the sub-master was made from")
    def sub_master_show(self, item=None):
        """Mark in and out over the stretch the chosen sub-master was made of, and say
        which tracks it took."""
        _t, it = self.sub_master_item(item)
        made = it["props"][SUB.PROP]
        self.ctx.engine.set_monitor("record")
        self.ctx.engine.set_marks(self.sequence, made["from"], made["to"])
        names = [t["label"] for t in self.tracks if t["id"] in (made.get("tracks") or [])]
        self.ctx.say(TX.tr("Made from {tracks}, between the marks", tracks=", ".join(names) or TX.tr("tracks no longer here")))

    @registry.panel_action("timeline.sub_master_send", "Send the sub-master out by itself")
    def sub_master_send(self, item=None):
        """Mark in and out over the chosen sub-master and show the Output panel, to
        render that stretch to a file."""
        _t, it = self.sub_master_item(item)
        self.ctx.engine.set_monitor("record")
        self.ctx.engine.set_marks(self.sequence, it["start"], it["start"] + it["dur"])
        self.ctx.run("output.window")

    @registry.panel_action("timeline.sub_master_take_away", "Take the sub-master away")
    def sub_master_take_away(self, item=None):
        """Take the chosen sub-master out of the cut (its track too, if nothing else is on
        it): what it was made from plays again. Its clip stays in the bin. One undo step."""
        t, it = self.sub_master_item(item)
        if len(t["items"]) == 1:
            self.ctx.engine.remove_track(self.sequence, t["id"])
        else:
            self.ctx.engine.lift([t["id"]], it["start"], it["start"] + it["dur"], label=TX.tr("Take the sub-master away"))

    @registry.panel_action("timeline.render_in_out", "Render in to out")
    def render_in_out(self):
        """Render what is between the marks (else the whole sequence) into the render
        cache: each stretch from edit point to edit point with more than one picture
        playing, or effects, a transition or keyframes. Rendered stretches play from their
        render; the render bar goes green as each is done."""
        self.render_now(needing=False)

    @registry.panel_action("timeline.render_needed", "Render everything that needs it")
    def render_needed(self):
        """Render each stretch the render bar marks yellow or red (may or will drop
        frames), in the whole sequence."""
        self.render_now(needing=True, whole=True)

    def render_now(self, needing, whole=False):
        if not self.sequence:
            self.ctx.say(TX.tr("Render: no sequence in the record monitor"))
            return
        a, b, what = self.render_range(whole)
        try:
            got = self.ctx.engine.render_timeline(self.sequence, a, b, needing=needing)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(TX.tr("Render: {problem}", problem=e))
            return
        n, done = got.get("queued", 0), got.get("rendered", 0)
        if n:
            self.ctx.say(TX.trn("Rendering {n} stretch of {what} ({done} rendered already): the Output panel shows them", "Rendering {n} stretches of {what} ({done} rendered already): the Output panel shows them", n, what=what, done=done) if done
                         else TX.trn("Rendering {n} stretch of {what}: the Output panel shows them", "Rendering {n} stretches of {what}: the Output panel shows them", n, what=what))
        else:
            self.ctx.say(TX.trn("Nothing to render in {what}: {n} stretch rendered already", "Nothing to render in {what}: {n} stretches rendered already", done, what=what) if done
                         else TX.tr("Nothing to render in {what}: it all plays as it is", what=what))
        self.fetch_render_bar()

    @registry.panel_action("timeline.render_items", "Render the chosen clips")
    def render_items(self):
        """Render each chosen picture clip with its effects, Transform, correction, mask and
        keyframes, kept with its transparency, to play in its place (its blend mode and
        transitions stay live). Kept along the clip's own frames, so trimming or moving it
        keeps the render; changing its settings makes it stale."""
        if not self.sequence:
            return
        video = {t["id"] for t in self.tracks if t["kind"] == "Video"}
        items = sorted(it["id"] for t in self.tracks if t["id"] in video for it in t["items"] if it["id"] in self.selected)
        if not items:
            self.ctx.say(TX.tr("Render the chosen clips: choose picture clips first"))
            return
        try:
            got = self.ctx.engine.render_items(self.sequence, items)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(TX.tr("Render: {problem}", problem=e))
            return
        n, done, skipped = got.get("queued", 0), got.get("rendered", 0), got.get("skipped", 0)
        # translators: {clips} is "1 clip" or "5 clips"
        said = TX.trn("Rendering {n} piece of {clips}", "Rendering {n} pieces of {clips}", n, clips=TX.trn("{n} clip", "{n} clips", len(items))) if n else TX.tr("Nothing to render")
        if done:
            said = TX.tr("{said} ({done} rendered already)", said=said, done=done)
        if skipped:
            said = TX.tr("{said}; {skipped} can't be rendered on their own (titles, stills, adjustment layers, clips at another rate)", said=said, skipped=skipped)
        self.ctx.say(said)
        self.fetch_render_bar()

    @registry.panel_action("timeline.delete_renders_in_out", "Delete renders in to out")
    def delete_renders_in_out(self, at=None):
        """Delete the renders between the marks (else the whole sequence's); with `at`,
        the one stretch there. They play live again (and can be rendered again)."""
        if not self.sequence:
            return
        if at is not None:
            f = self.frame_flicks()
            a, b, what = int(at), int(at) + f, "here"
        else:
            a, b, what = self.render_range()
        try:
            got = self.ctx.engine.delete_renders(self.sequence, a, b)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(TX.tr("Delete renders: {problem}", problem=e))
            return
        n = got.get("deleted", 0)
        size = f"{got.get('bytes', 0) / 1e9:.1f}"
        if what == "here":
            self.ctx.say(TX.trn("Deleted {n} render here ({size} GB)", "Deleted {n} renders here ({size} GB)", n, size=size) if n else TX.tr("No renders here"))
        else:
            self.ctx.say(TX.trn("Deleted {n} render of {what} ({size} GB)", "Deleted {n} renders of {what} ({size} GB)", n, what=what, size=size) if n else TX.tr("No renders in {what}", what=what))
        self.fetch_render_bar()

    def keeps_renders(self):
        try:
            return (self.ctx.engine.object(self.sequence).get("props") or {}).get(KEEP_RENDERS) is True if self.sequence else False
        except Exception:  # noqa: BLE001
            return False

    @registry.panel_action("timeline.keep_renders", "Keep this sequence's renders")
    def keep_renders(self):
        """Keep the record sequence's renders past the lapse (a cut not opened for a month
        lets go of its renders): a finished reel waiting for review keeps them."""
        if not self.sequence:
            return
        try:
            on = not self.keeps_renders()
            self.ctx.engine.set_property(self.sequence, KEEP_RENDERS, True) if on else self.ctx.engine.set_property(self.sequence, KEEP_RENDERS, None, remove=True)
            self.ctx.say(TX.tr("This sequence's renders kept") if on else TX.tr("This sequence's renders no longer kept"))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def background_rendering(self):
        try:
            return self.ctx.engine.preferences(BACKGROUND).get(BACKGROUND) is not False
        except Exception:  # noqa: BLE001
            return True

    @registry.panel_action("timeline.background_renders", "Background rendering on or off")
    def background_renders(self):
        """Background rendering (a setting, on to start): once you stop, the stretches
        that may or will drop frames are rendered by themselves, nearest the playhead
        first, behind any render you ask for; playing holds it."""
        try:
            on = not self.background_rendering()
            self.ctx.engine.set_preference(BACKGROUND, on)
            self.ctx.say(TX.tr("Background rendering on") if on else TX.tr("Background rendering off"))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    @registry.panel_action("timeline.show_bottom_ruler", "Show or hide the timecode along the timeline's foot")
    def show_bottom_ruler(self):
        """A second timecode bar along the timeline's foot, under the last tracks in view:
        shown or hidden, in every timeline (a setting). A click in it moves the playhead,
        as in the one at the top."""
        try:
            self.ctx.engine.set_preference(BOTTOM_RULER, not self.bottom_ruler)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    @registry.panel_action("timeline.lock_ruler", "Lock or unlock the time bar's height")
    def lock_ruler(self):
        """The time bar's height locked, or free again, in every timeline (a setting).
        Locked, its bottom edge is not dragged: a press anywhere on the bar moves the
        playhead. Its height is still set in Settings."""
        try:
            self.ctx.engine.set_preference(RULER_LOCKED, not self.ruler_locked)
            self.ctx.say(TX.tr("The time bar's height is free to drag") if self.ruler_locked else TX.tr("The time bar's height is locked"))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def foot(self):
        """The height the timecode bar along the foot takes from the tracks (0: not shown)."""
        return TIME_H if self.bottom_ruler else 0

    @registry.panel_action("timeline.show_render_bar", "Show or hide the render bar")
    def show_render_bar(self):
        """The render bar along the ruler's foot: shown or hidden, in every timeline (a
        setting). Renders still play with it hidden."""
        try:
            self.ctx.engine.set_preference(RENDER_BAR, not getattr(self, "render_bar_shown", True))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def on_event(self, event):
        if event.HasField("media"):
            # Media ingested again: the pictures and waveforms kept here are of the file
            # as it was. All of them go (which items play it isn't worth working out).
            self.thumb_cache.clear()
            self.wave_forget()
            self.canvas.update()
        if event.HasField("status") and event.status.renders_version != getattr(self, "renders_version", None):
            self.renders_version = event.status.renders_version
            self.fetch_render_bar()
        if event.HasField("status") and getattr(self.ctx._shell, "ai_preview", None):
            # An AI's preview: drawn again as each of its edits comes.
            pv = event.status.preview
            steps = pv.steps if pv.open else -1
            if steps != getattr(self, "ai_steps", None):
                self.ai_steps = steps
                self.reload_timer.start()
        if event.HasField("transport"):
            t = event.transport
            if t.monitor == 2:
                if ((t.clip or -t.sequence) if t.session_open else 0) != self.source_clip:
                    self.patch_timer.start()
                if (t.sequence if t.session_open else 0) != self.source_sequence:
                    self.tabs_timer.start()
            if t.monitor not in (1, 2):
                return
            motion = t.motion_num / t.motion_den if t.session_open and t.motion_den else 0.0
            self.tps[t.monitor] = (t.frame, event.at_us, motion, t.end_frame)
            if t.monitor != self.monitor_number():
                return
            if t.monitor == 1 and self.trim_plays_record():
                return  # the side's clip, not the sequence: the playhead and the sequence stay
            if motion and self.looping == "asked":
                self.looping = "playing"
            elif not motion and self.looping == "playing":
                self.looping = None
            self.tp = self.tps[t.monitor]
            if t.rate_num and t.rate_den:
                self.rate = (t.rate_num, t.rate_den)
            if (t.sequence if t.session_open else 0) != self.sequence:
                self.reload_timer.start()
            if motion and not self.ticker.isActive():
                self.ticker.start()
            self.tick()
        elif event.HasField("project"):
            if self.sequence:
                self.reload_timer.start()
        elif event.HasField("view"):
            v = event.view
            if v.target == self.sequence and v.key in (KF.DRAWERS, KF.LANES, KF.MODES):
                self.drawer_view_changed(v, json)
            elif v.target == self.sequence and v.key == SD.VIEW:
                self.stroke_view_changed(v, json)
            elif v.target == self.sequence and v.key == HEIGHTS:
                kept = {} if v.removed else json.loads(v.value_json) or {}
                self.heights = {int(k): h for k, h in kept.items()}
                self.canvas.update()
            elif v.target == self.sequence and v.key == TRACKS_OFF:
                self.tracks_off = set() if v.removed else set(json.loads(v.value_json) or [])
                self.canvas.update()
            elif v.target == self.sequence and v.key == ST.COLLAPSED:
                self.refold()
                self.canvas.update()
            elif v.target == self.sequence and v.key in (WV.ITEM_ZOOMS, WV.TRACK_ZOOMS):
                kept = {} if v.removed else dict(json.loads(v.value_json) or {})
                if v.key == WV.ITEM_ZOOMS:
                    self.wave_zooms = kept
                else:
                    self.track_wave_zooms = kept
                self.canvas.update()
            elif v.target == self.sequence and v.key in (MUTED, SOLOED):
                ids = set() if v.removed else set(json.loads(v.value_json) or [])
                if v.key == MUTED:
                    self.muted = ids
                else:
                    self.soloed = ids
                self.silent = silent(self.tracks, self.muted, self.soloed)
                self.canvas.update()
            elif v.target == self.sequence and v.key in (PATCH, SOURCE_OFF):
                value = None if v.removed else json.loads(v.value_json)
                if v.key == PATCH:
                    self.patch = {k: int(t) for k, t in (value or {}).items()}
                else:
                    self.source_off = set(value or [])
                self.patch_timer.start()
            elif v.target == self.sequence and v.key == TS.TRIM_SETS:
                self.trim_sets = {} if v.removed else dict(json.loads(v.value_json) or {})
            elif v.target == self.sequence and v.key == TS.TRIM_RECENT:
                self.trim_recent = [] if v.removed else list(json.loads(v.value_json) or [])
            elif v.target == PROJECT_VIEW and v.key == TRACK_SETS:
                self.track_sets = {} if v.removed else json.loads(v.value_json) or {}
            elif v.key.startswith("editbrain.mark"):
                self.canvas.update()
        elif event.HasField("preference") and (event.preference.key.startswith(("timeline.", "scenes.")) or event.preference.key == WV.ZOOM):
            self.settings()
            self.canvas.update()

    # The Record and Source tabs.

    # What the Source tab may do: look, zoom, mark and choose tools; never change it.
    LOOKING = {"timeline.zoom_fit", "timeline.zoom_in", "timeline.zoom_out", "timeline.zoom_medium", "timeline.zoom_close",
               "timeline.keep_medium", "timeline.keep_close", "timeline.taller", "timeline.shorter", "timeline.snapping",
               "timeline.linked", "timeline.show_tools", "timeline.thumbnails", "timeline.keyframes", "timeline.solo_keys", "timeline.solo_keys_off", "timeline.key_values", "timeline.key_mode", "timeline.source_keys", "timeline.tool", "timeline.mark_in_here", "timeline.mark_out_here",
               "timeline.let_go", "timeline.show_source"}
    SOURCE_ONLY_LOOKS = TX.tr_later("The source sequence is here to look through, mark and cut from: load it in the record monitor to change it")

    # A clip on the Source tab: its keyframes are the clip's own, and can be changed.
    CLIP_KEYS = {"timeline.add_keyframe", "timeline.delete_keyframes", "timeline.reduce_keys", "timeline.keys_up", "timeline.keys_down", "timeline.keys_earlier",
                 "timeline.keys_later", "timeline.remove_transition", "timeline.delete_chosen", "timeline.key_values"} | {f"timeline.keys_{w}" for w in KF.INTERPS}

    def refuses(self, action):
        """Why `action` can't run on what is shown (the shell asks before each), else None."""
        if self.side == "source" and getattr(self, "clip_view", 0) and action in self.CLIP_KEYS:
            return None
        if self.side == "source" and action not in self.LOOKING and not action.startswith("timeline.tool_"):
            return TX.tr(self.SOURCE_ONLY_LOOKS)
        return None

    def monitor_number(self):
        return 2 if self.side == "source" else 1

    def sequence_name(self, seq):
        try:
            tl = self.ctx.engine.timeline(seq, end=-1)
        except Exception:  # noqa: BLE001  (gone)
            return ""
        return (tl.get("props") or {}).get("editbrain.name") or tl.get("name") or ""

    def load_clip_view(self, clip):
        """The source monitor's clip on the Source tab: a track for each of its tracks, each
        holding the whole clip in its own time, so its keyframes (the clip's own, which
        every cut made from it from now on starts with) are shown and changed in the
        drawers. Nothing else of it changes here."""
        e = self.ctx.engine
        try:
            info = e.clips([clip])[0]
            props = (e.objects(ids=[clip]) or [{}])[0].get("props") or {}
        except Exception as ex:  # noqa: BLE001  (gone)
            self.ctx.say(f"timeline: {ex}")
            return
        if self.clip_view != clip:
            self.drawer_h, self.key_solo, self.key_chosen = {}, {}, set()
            self.selected, self.points, self.fitted, self.vscroll = set(), set(), True, 0
        self.clip_view, self.sequence = clip, 0
        r = info.get("rate")
        if isinstance(r, dict) and r.get("num"):
            self.rate = (r["num"], r["den"])
        elif isinstance(r, (list, tuple)) and len(r) == 2 and r[0]:
            self.rate = tuple(r)
        length = int(info.get("length") or 0)
        names = list(info.get("tracks") or [])
        self.tracks = []
        self.sub_masters = {}  # a sub-master's item: whether it is out of date
        self.shots = {}
        for i, n in enumerate(names):
            kind = "Video" if n.startswith("V") else "Audio"  # not text
            item = {"id": clip, "start": 0, "dur": length, "source_in": 0, "props": props, "source": {"Clip": {"clip": clip, "track": n}}, "plays": {}}
            self.tracks.append({"id": -(i + 1), "name": n, "label": n, "kind": kind, "number": int(n[1:] or 1) if n[1:].isdigit() else 1,
                                "props": {}, "clip_view": True, "items": [item]})
        self.starts = {t["id"]: [0] for t in self.tracks}
        self.silent, self.transitions, self.tracks_off = set(), {}, set()
        self.show_tabs()
        self.refit()
        self.canvas.update()

    @registry.panel_action("timeline.source_keys", "Adjust the source clip's keyframes")
    def source_keys(self):
        """The source monitor's clip on the timeline's Source tab with its keyframe drawers
        open: its own keys, in its own time, which every cut made from it from now on
        starts with (forward only; cuts already made keep theirs)."""
        if not self.held_clip():
            self.ctx.tip(TX.tr("Load a clip in the source monitor first"), self.canvas)
            return
        self.want_clip_view = True
        if not self.show_side("source"):
            return
        for t in self.tracks:
            self.drawer_h.setdefault(t["id"], KD.DRAWER_H)
        self.canvas.update()

    def show_tabs(self):
        """The panel's tab named for the sequence shown, in its monitor's color; and
        Record and Source above the lanes while the source monitor holds a sequence,
        each named for its sequence and colored as its monitor's outline."""
        # The panel's own tab: the sequence shown, in its monitor's color.
        self.ctx.show_in_tab(self.sequence_name(self.sequence) if self.sequence else "",
                             "source_monitor" if self.side == "source" else "record_monitor")
        src = self.ctx.monitors["source"].sequence
        if TV.showing(self.ctx._shell):
            src = 0  # the source monitor shows the record sequence's other side of a trim: no Source tab
        self.source_sequence = src
        clip = self.held_clip() if not src else 0
        self.tabs.setVisible(bool(src) or (bool(clip) and self.side == "source"))
        if not src and not clip:
            self.sync_header()
            return
        rec = self.ctx.monitors["record"].sequence
        t = self.ctx.theme
        for i, (side, seq) in enumerate((("Record", rec), ("Source", src))):  # not text
            name = self.sequence_name(seq) if seq else ""
            if side == "Source" and clip:
                name = self.clip_name(clip)
            side = TX.tr("Source") if i else TX.tr("Record")
            self.tabs.setTabText(i, f"{side} · {name}" if name else side)
            self.tabs.setTabTextColor(i, t.color("source_monitor" if i else "record_monitor"))
        self.tabs.setTabToolTip(0, TX.tr("The record monitor's sequence: what you cut into"))
        self.tabs.setTabToolTip(1, TX.tr("The source monitor's sequence: look through it, mark it, cut from it"))
        self.tabs.setCurrentIndex(1 if self.side == "source" else 0)
        self.sync_header()

    def header(self):
        """The panel's header (docs/design-guide.md, rule 3): Record / Source (while the
        source monitor holds a sequence), Overwrite / Insert, snapping and linked selection,
        Fit / Med / Close and the zoom slider. Each runs what its button did."""
        ctx = self.ctx
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(int(ctx.theme.size("space_2")))
        hd = self.hdr = type("Header", (), {})()  # not text
        hd.side = C.Segmented(ctx, [("record", TX.tr("Record")), ("source", TX.tr("Source"))], self.side, on_change=lambda s: self.show_side(s) or self.sync_header())
        hd.side.setToolTip(TX.tr("The record monitor's sequence, or the source monitor's: look through it, mark it, cut from it"))
        hd.mode = C.Segmented(ctx, [("overwrite", TX.tr("Overwrite")), ("insert", TX.tr("Insert"))], "insert" if self.insert_mode else "overwrite",
                              on_change=lambda m: self.toggle_insert_mode() if (m == "insert") != self.insert_mode else None)
        hd.mode.setToolTip(TX.tr("What dragging does: Overwrite (what is under is replaced, nothing moves) or Insert (room opens, what follows moves later). "
                           "Hold Ctrl while dragging for the other."))
        hd.snap = C.IconButton(ctx, "timeline.snapping", checkable=True, on_click=lambda _on: self.snapping())
        hd.link = C.IconButton(ctx, "timeline.linked", checkable=True, on_click=lambda _on: self.toggle_linked())
        hd.zoom = C.Segmented(ctx, [("fit", TX.tr("Fit")), ("medium", TX.tr("Med")), ("close", TX.tr("Close"))], None,
                              on_change=lambda n: (self._button(n), hd.zoom.set_value(None)))
        hd.zoom.setToolTip(TX.tr("Fit the whole sequence (Ctrl+/), the medium zoom (Ctrl+1) or the close (Ctrl+2); Shift keeps the span shown now as it"))
        for n in ("fit", "medium", "close"):  # F1 over one: its command's page
            H.tag(hd.zoom.buttons[n], f"timeline.zoom_{n}")
        for b in hd.mode.buttons.values():
            H.tag(b, "timeline.insert_mode")
        self.bar.removeWidget(self.slider)
        self.slider.setFixedWidth(110)
        hd.scenes = C.Segmented(ctx, [("on", TX.tr("Scene grouping"))], None, multi=True, on_change=lambda v: self.set_scene_grouping("on" in v))
        hd.scenes.setToolTip(TX.tr("Each scene's takes, with their sound below, as one block to move; its overlapping sound moves with it. Locked tracks stay where they are."))
        H.tag(hd.scenes.buttons["on"], "timeline.scene_grouping")
        hd.scene_size = C.Segmented(ctx, [(k, TX.tr(t)) for k, t in TSC.SIZES], self.scene_view.size, on_change=lambda v: self.scene_size(v))
        hd.scene_size.setToolTip(TX.tr("Blocks as long as their scenes, or every scene the same size to reorder many at a glance"))
        for x in (hd.side, hd.scenes, hd.scene_size, hd.mode, hd.snap, hd.link, hd.zoom, self.slider):
            h.addWidget(x)
        self.sync_header()
        return w

    def sync_header(self):
        """The header's controls as things are (their set_value tells nothing on)."""
        hd = getattr(self, "hdr", None)
        if hd is None:
            return
        try:
            hd.side.setVisible(not self.tabs.isHidden())
            for i, key in enumerate(("record", "source")):  # its names: the sequences', as the tabs had them
                b = hd.side.buttons[key]
                b.label = self.tabs.tabText(i) or key.title()
                b.setToolTip(self.tabs.tabToolTip(i))
                b.updateGeometry()
            hd.side.set_value(self.side)
            hd.scenes.set_value({"on"} if self.scene_view.on else set())
            hd.scenes.setVisible(self.side == "record")
            hd.scene_size.set_value(self.scene_view.size)
            hd.scene_size.setVisible(self.side == "record" and self.scene_view.on)
            hd.mode.set_value("insert" if self.insert_mode else "overwrite")
            for b, on in ((hd.snap, self.snap), (hd.link, self.linked)):
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)
                b.refresh()
        except RuntimeError:  # the header gone with the panel
            self.hdr = None

    def clip_name(self, clip):
        try:
            ob = self.ctx.engine.objects(ids=[clip])
        except Exception:  # noqa: BLE001
            return ""
        return (ob[0]["props"].get("editbrain.name", "") if ob else "")

    def follow_source(self):
        """The source monitor took or let go of a sequence: the tabs follow, and a Source
        tab shown follows it to the new one (or back to Record)."""
        src = self.ctx.monitors["source"].sequence
        # Showing a clip's keys (asked for, Ctrl+Alt+K): another clip loaded is followed;
        # anything else, and a sequence's Source tab left for a clip, goes back to Record.
        if self.side == "source" and not src and getattr(self, "clip_view", 0) and self.clip_view != self.held_clip():
            self.kept_view.pop("source", None)
            if self.held_clip():
                self.load()
            else:
                self.show_side("record")
            return
        if self.side == "source" and not src and not getattr(self, "clip_view", 0):
            self.kept_view.pop("source", None)
            self.show_side("record")
            return
        if src == self.source_sequence:
            return
        if self.side == "source":
            self.kept_view.pop("source", None)
            if not src:
                self.show_side("record")
                return
            self.load()
            return
        self.show_tabs()

    def show_side(self, side):
        """Show the record monitor's sequence or (side "source") the source monitor's,
        that monitor made active so the keys act on it; each tab keeps where it was."""
        if side == "source" and not self.ctx.monitors["source"].sequence and not (self.held_clip() and (getattr(self, "want_clip_view", False) or getattr(self, "clip_view", 0))):
            self.ctx.tip(TX.tr("Load a sequence in the source monitor first (a sequence's right-click, Alt+double-click, or drag it onto the source monitor)"), self.canvas)
            self.show_tabs()
            return False
        if side != self.side:
            self.cancel_drags()
            self.kept_view[self.side] = (self.sequence, self.left, self.fpp, self.vscroll, self.fitted)
            self.side = side
            self.tp = self.tps[self.monitor_number()]
            self.load()
            k = self.kept_view.get(side)
            if k and k[0] == self.sequence:
                _, self.left, self.fpp, self.vscroll, self.fitted = k
                self.refit()
        try:
            self.ctx.engine.set_monitor(side)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")
        self.show_tabs()
        self.strip.refresh()
        return True

    def cancel_drags(self):
        """Anything held let go before the tab changes."""
        if self.drag is not None:
            self.cancel_move()
        for name, timer in (("level_drag", self.level_timer), ("pan_drag", getattr(self, "pan_timer", None))):
            d = getattr(self, name, None)
            if d is None:
                continue
            if timer is not None:
                timer.stop()
            if d["open"]:  # a level or pan line held: its preview dropped, not left open
                try:
                    self.ctx.engine.abort()
                except Exception as ex:  # noqa: BLE001
                    self.ctx.say(f"timeline: {ex}")
            setattr(self, name, None)
        self.canvas.held = None
        self.selected, self.points = set(), set()

    @registry.panel_action("timeline.show_source", "Show the source sequence in the timeline, or the record's again")
    def show_source(self, on=None):
        """The timeline's Source tab, or Record again (on: True or False, else the other):
        the sequence in the source monitor shown, to look through, mark and cut from."""
        want = (self.side != "source") if on is None else bool(on)
        return self.show_side("source" if want else "record")

    def on_theme(self):
        self.size_text()
        self.canvas.tool_cursors.clear()
        self.strip.refresh()
        self.canvas.update()

    def bar_margin(self):
        """The bar under the tracks starts where the lanes do."""
        self.bar.setContentsMargins(HEADER_W, 2, 4, 2)

    # The tools.

    def tool(self):
        """The tool the timeline's mouse works with: one for the whole shell."""
        return getattr(M.shell_of(self.ctx), "timeline_tool", "arrow")

    def set_tool(self, name):
        """Choose a tool, in every timeline panel."""
        if name not in TOOLS:
            raise ValueError(f"no timeline tool {name!r}: {', '.join(TOOLS)}")  # not text
        sh = M.shell_of(self.ctx)
        sh.timeline_tool = name
        for h in list(getattr(sh, "widgets", {}).values()):
            inst = getattr(h, "instance", None)
            if h.panel.get("kind") == "timeline" and inst is not None:
                inst.tool_changed()
        if hasattr(sh, "widgets"):
            B.repaint(sh)  # a tool's button lit on the bars

    def tool_changed(self):
        self.strip.refresh()
        c = self.canvas
        c.blade_hover = None
        pos = c.mapFromGlobal(QtGui.QCursor.pos())
        if self.tool() != "arrow" and c.rect().contains(pos) and pos.x() >= HEADER_W and pos.y() >= RULER_H:
            c.setCursor(c.tool_cursor(self.tool()))
        else:
            c.setCursor(QtCore.Qt.CursorShape.ArrowCursor)
        c.update()

    for _t, (_title, _what) in TOOLS.items():
        locals()[f"tool_{_t}"] = registry.panel_action(f"timeline.tool_{_t}", lambda title=_title: TX.tr("{tool} tool", tool=TX.tr(title)))(
            documented(lambda self, t=_t: self.set_tool(t),
                       lambda title=_title, what=_what: TX.tr(
                           "The timeline's {tool} tool: {what}. It stays chosen until another is (Esc goes back to "
                           "Arrow); held down, its key gives the tool only until it is let go.", tool=TX.tr(title), what=TX.tr(what))))
    del _t, _title, _what

    @registry.panel_action("timeline.tool", "Choose a timeline tool by name")
    def tool_named(self, name="arrow"):
        """Choose the timeline tool `name` (arrow, select_forward, select_back, ripple, roll,
        overwrite_trim, slip, slide, blade, hand or zoom), as a script would."""
        self.set_tool(name)

    @registry.panel_action("timeline.linked", "Linked selection on or off")
    def toggle_linked(self):
        """Linked selection: on, choosing a clip in the timeline chooses the sound or
        picture placed with it too, and trimming one side trims theirs; off, just the piece
        clicked. Alt-click takes a piece alone either way."""
        try:
            self.ctx.engine.set_preference(LINKED, not self.linked)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def into_sync(self, slip):
        items = sorted(i for i in self.selected if any((it.get("props") or {}).get(OUT_OF_SYNC) for t in self.tracks for it in t["items"] if it["id"] == i))
        if not items:
            self.ctx.say(TX.tr("Choose a piece out of sync (its offset shows in red on it)"))
            return
        try:
            self.ctx.engine.into_sync(items, slip=slip)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))
        self.load()

    @registry.panel_action("timeline.move_into_sync", "Move into sync")
    def move_into_sync(self):
        """The chosen pieces out of sync with their linked ones (their offset in red on
        them) moved by it back into line, replacing what is where they land; one undo step."""
        self.into_sync(slip=False)

    @registry.panel_action("timeline.slip_into_sync", "Slip into sync")
    def slip_into_sync(self):
        """The chosen pieces out of sync with their linked ones slipped back into line
        where they are: they show the part of their source that lines up; one undo step."""
        self.into_sync(slip=True)

    @registry.panel_action("timeline.insert_mode", "Drag by insert, or by overwrite")
    def toggle_insert_mode(self):
        """What dragging pieces, clips from a bin or the source's picture does: overwrite
        (the default: what is under is replaced, nothing moves; a moved piece leaves a gap)
        or insert (room opens where it lands, on its tracks and every sync-locked one; a
        moved piece's gap closes). Ctrl held while dragging does the other, read as you let go."""
        try:
            self.ctx.engine.set_preference(EDIT_MODE, "overwrite" if self.insert_mode else "insert")
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    @registry.panel_action("timeline.thumbnails", "Video thumbnails style")
    def set_thumbnails(self, style=None):
        """Pictures in the clips on picture tracks (Settings > Timeline > Video thumbnails), in
        every timeline: `style` off, head, head_tail or continuous; none given, the next of
        them."""
        if style is None:
            order = list(THUMB_CHOICES)
            style = order[(order.index(self.thumbs) + 1) % len(order)] if self.thumbs in order else "head"
        if style not in THUMB_CHOICES:
            self.ctx.say(TX.tr("timeline: video thumbnails are {choices}, not {style}", choices=", ".join(THUMB_CHOICES), style=repr(style)))
            return
        try:
            self.ctx.engine.set_preference(THUMBS, style)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def thumbs_menu(self, m):
        """The Video thumbnails submenu: the four styles, the one in use ticked."""
        t = m.sub(TX.tr("Video thumbnails"), help="panel/timeline")
        for style, title in THUMB_CHOICES.items():
            t.command("timeline.thumbnails", TX.tr(title), checked=self.thumbs == style, style=style)

    @registry.panel_action("timeline.show_tools", "Show or hide the timeline's tools strip")
    def show_tools(self):
        """The tools strip at the timeline's left, beside the track selectors: shown or
        hidden, in every timeline (a setting). Hidden, the tools are still in the Timeline
        menu's Tools and their keys."""
        try:
            self.ctx.engine.set_preference(TOOLS_SHOWN, not self.tools_shown)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def track_select(self, track, at, forward, every=False):
        """Track select: everything ending after `at` (forward) or starting before it on
        `track`, or with `every` on every track whose selector is on; with their linked
        pieces when linked selection is on."""
        if track is None and not every:
            self.select([])
            return
        tracks = [t for t in self.tracks if (t["id"] not in self.tracks_off if every else t["id"] == track["id"])]
        chosen = {}
        for t in tracks:
            for it in t["items"]:
                if it["start"] + it["dur"] > at if forward else it["start"] < at:
                    for x in self.with_linked(t, it):
                        chosen[x["id"]] = x
        self.select(list(chosen.values()))

    def blade(self, lane, at, every):
        """A Blade click: a cut at `at` in the clip on `lane` and its linked pieces, or with
        `every` in whatever is there on every track whose selector is on; one undo step."""
        if every:
            tracks = [t["id"] for t in self.tracks if t["id"] not in self.tracks_off
                      and any(i["start"] < at < i["start"] + i["dur"] for i in t["items"])]
        else:
            track = next((t for t in self.tracks if t["id"] == lane), None)
            it = next((i for i in track["items"] if i["start"] < at < i["start"] + i["dur"]), None) if track else None
            if it is None:
                return
            pieces = {i["id"] for i in self.with_linked(track, it)}
            tracks = [t["id"] for t in self.tracks if any(i["id"] in pieces and i["start"] < at < i["start"] + i["dur"] for i in t["items"])]
        if not tracks:
            return
        try:
            self.ctx.engine.add_edit(tracks, round(at), label=TX.tr("Blade"))
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"blade: {ex}")

    def size_text(self):
        usual, now = self.ctx.theme.font("ui"), self.ctx.font("ui")
        k = now.pointSizeF() / usual.pointSizeF() if usual.pointSizeF() > 0 else 1.0
        if k != TEXT_K:
            sized_to(k)
            self.canvas.updateGeometry()

    def state(self):
        return {"fpp": self.fpp, "left": self.left, "vscroll": self.vscroll, "fitted": self.fitted}

    def restore(self, s):
        self.fitted = s.get("fitted", True)
        self.fpp, self.left, self.vscroll = s.get("fpp", self.fpp), s.get("left", 0), s.get("vscroll", 0)
        self.refit()

    def close(self):
        self.ticker.stop()
        if getattr(self, "aside", None) is not None:
            self.aside.close()
        if self.drag is not None:
            self.cancel_move()
        self.strip.give_back()

    def take_parked(self):
        """Toolbars parked above the timeline (the side toolbar by default) into the tool row."""
        sh = self.ctx._shell
        win = sh.windows[0] if getattr(sh, "windows", None) else None
        for tb in getattr(win, "toolbars", {}).values():
            if getattr(tb, "parked", False):
                self.strip.hold(tb)

    # Time.

    # Levels: the line across each sound item.

    def level_db(self, it):
        d = self.level_drag
        if d is not None and it["id"] in d["from"]:
            db = d["from"][it["id"]] + d["by"]
            return -math.inf if db <= V.BOTTOM_DB else min(db, V.TOP_DB)
        return V.db_of(V.number(it.get("props"), V.GAIN, 1.0))

    def level_scale(self, it):
        """How much higher an item's waveform is while its level is dragged than the
        engine last drew it (1 when it is not)."""
        d = self.level_drag
        if d is None or it["id"] not in d["from"] or not d["by"]:
            return 1.0
        db = self.level_db(it)
        return 0.0 if db == -math.inf else 10 ** ((db - d["from"][it["id"]]) / 20)

    def level_items(self, track, it, alone=False):
        """What a level line's drag or double-click sets: the chosen sound items when it
        is one of them, else it and its linked sound pieces on the other selected tracks
        (a stereo pair's other side), each by the same dB so their balance is kept; with
        `alone` (Alt held), it alone."""
        if alone:
            return [it]
        if it["id"] not in self.selected:
            sound = {t["id"] for t in self.tracks if t["kind"] == "Audio"}
            linked = {o["id"] for o in self.with_linked(track, it)}
            return [it] + [i for t in self.tracks if t["id"] in sound for i in t["items"] if i["id"] in linked and i["id"] != it["id"]]
        return [i for t in self.tracks if t["kind"] == "Audio" for i in t["items"] if i["id"] in self.selected]

    def begin_level(self, track, it, alone=False):
        start = {i["id"]: max(V.BOTTOM_DB, self.level_db(i)) for i in self.level_items(track, it, alone)}
        self.level_drag = {"from": start, "by": 0.0, "open": False}

    def level_by(self, by):
        d = self.level_drag
        if d is None or by == 0:
            return
        if not d["open"]:
            self.ctx.engine.begin(TX.tr("Level"), preview=True)
            d["open"] = True
        d["by"] += by
        self.level_timer.start()
        self.canvas.update()

    def apply_level(self):
        d = self.level_drag
        if d is None or not d["open"]:
            return
        gains = [(item, V.gain_of(self.level_db({"id": item}))) for item in d["from"]]
        try:
            self.ctx.engine.set_properties([(item, V.GAIN, None if abs(gain - 1.0) < 1e-6 else gain) for item, gain in gains])
        except Exception as ex:  # noqa: BLE001  (refused: said, shown as it is)
            self.ctx.say(f"level: {ex}")

    def end_level(self):
        d = self.level_drag
        if d is None:
            return
        self.level_timer.stop()
        if d["open"]:
            self.apply_level()
            try:
                self.ctx.engine.commit()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"level: {ex}")
        self.level_drag = None
        self.load()

    def reset_level(self, track, it, alone=False):
        """Back to 0 dB: the item, or the chosen sound items with it, or its linked sound
        pieces (Alt: it alone), as one undo step."""
        self.level_drag = None
        V.set_levels(self.ctx.engine, [(i["id"], V.GAIN, None) for i in self.level_items(track, it, alone) if V.GAIN in (i.get("props") or {})], "Level 0 dB")
        self.load()

    def pan_of(self, it):
        """Where a sound item plays, -1 left to 1 right: as dragged, else as the engine
        says (its own pan, its role's or its track's)."""
        d = self.pan_drag
        if d is not None and it["id"] in d["from"]:
            return max(-1.0, min(1.0, d["from"][it["id"]] + d["by"]))
        return float(it.get("pan", 0.0) or 0.0)

    def begin_pan(self, track, it, alone=False):
        """A pan mark taken hold of: it and what its level line would move with it (the
        chosen sound items, or its linked pieces; Alt: it alone), each by the same amount."""
        self.pan_drag = {"from": {i["id"]: self.pan_of(i) for i in self.level_items(track, it, alone)}, "by": 0.0, "open": False}

    def pan_by(self, by):
        d = self.pan_drag
        if d is None or by == 0:
            return
        if not d["open"]:
            self.ctx.engine.begin(TX.tr("Pan"), preview=True)
            d["open"] = True
        d["by"] += by
        self.pan_timer.start()
        self.canvas.update()

    def apply_pan(self):
        d = self.pan_drag
        if d is None or not d["open"]:
            return
        try:
            self.ctx.engine.set_properties([(item, V.PAN, round(self.pan_of({"id": item}), 4)) for item in d["from"]])
        except Exception as ex:  # noqa: BLE001  (refused: said, shown as it is)
            self.ctx.say(f"pan: {ex}")

    def end_pan(self):
        d = self.pan_drag
        if d is None:
            return
        self.pan_timer.stop()
        if d["open"]:
            self.apply_pan()
            try:
                self.ctx.engine.commit()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"pan: {ex}")
        self.pan_drag = None
        self.load()

    def reset_pan(self, track, it, alone=False):
        """Its own pan taken away (with what it moves with; Alt: it alone): it plays where
        its role or its track puts it again, the center for a mono piece. One undo step."""
        self.pan_drag = None
        V.set_levels(self.ctx.engine, [(i["id"], V.PAN, None) for i in self.level_items(track, it, alone) if V.PAN in (i.get("props") or {})], TX.tr("Pan"))
        self.load()

    def frame_flicks(self):
        return FLICKS * self.rate[1] / self.rate[0]

    def cut_flicks(self, r):
        """Where a transition's cut is, in flicks (its row counts frames)."""
        return r["cut"] * FLICKS * self.rate[1] // self.rate[0]

    def end_flicks(self):
        end = max((t.get("end", 0) for t in self.tracks), default=0)
        if self.tp and self.tp[3]:
            end = max(end, self.tp[3] * self.frame_flicks())
        return end

    def timecode(self, frame):
        st = self.ctx.monitors[self.side]
        return st.timecode(frame) if st.rate == self.rate else self._timecode(frame)

    def _timecode(self, n):
        fps = round(self.rate[0] / self.rate[1])
        return f"{n // (fps * 3600) % 24:02d}:{n // (fps * 60) % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"

    def playhead_frame(self):
        """The frame on screen now: where the engine last said, moved on at its speed."""
        if not self.tp:
            return self.ctx.monitors[self.side].frame
        frame, at_us, motion, end = self.tp
        if motion:
            gone = runtime.monotonic() - at_us / 1e6
            frame = frame + gone * motion * self.rate[0] / self.rate[1]
            frame = max(0, min(frame, max(end - 1, 0)))
        return frame

    def pointer_k(self):
        """How many times the desktop's size the pointer over the timeline is (1, 1.5 or 2)."""
        return getattr(self, "pointer", 1)

    def playhead_flicks(self):
        return self.playhead_frame() * self.frame_flicks()

    def shown_flicks(self):
        """The playhead as drawn: while it moves, where it was when the view last
        followed it, so it and the view are of one moment."""
        return self.ph if self.ph is not None and self.tp and self.tp[2] else self.playhead_flicks()

    def marks(self):
        st = self.ctx.monitors[self.side]
        if st.target != self.sequence:
            return None, None
        return st.mark_in, st.mark_out

    def picture_angles_over(self, it):
        """For a multicam piece of sound: the same group's picture pieces over it, each
        (start, end, its angle's tile index), cut to the piece."""
        import bisect
        spans = self.picture_angles.get(it["source"]["Clip"]["clip"]) or []
        start, end = it["start"], it["start"] + it["dur"]
        k = max(bisect.bisect_right(spans, (start, float("inf"), 0)) - 1, 0)
        out = []
        for s0, s1, idx in spans[k:]:
            if s0 >= end:
                break
            if s1 > start:
                out.append((max(s0, start), min(s1, end), idx))
        return out

    def picture_angle_over(self, it):
        """The tile index of the angle the picture plays where a sound piece starts; None
        with no picture of its group there."""
        over = self.picture_angles_over(it)
        return over[0][2] if over and over[0][0] == it["start"] else None

    def multicam_of(self, it):
        """A multicam piece's (its angle's tile index or None if the group lost it, the
        group's angles, which angles have picture under it): None for any other item."""
        src = it.get("source")
        mc = self.multicams.get(src["Clip"]["clip"]) if isinstance(src, dict) and "Clip" in src and hasattr(self, "multicams") else None
        if mc is None:
            return None
        angles, default = mc
        a = (it.get("props") or {}).get("editbrain.angle") or default
        ff = self.frame_flicks()
        f0, f1 = it["start"] // ff, (it["start"] + it["dur"]) // ff
        cov = getattr(self, "coverage", {})
        live = [any(x < f1 and f0 < y for x, y in cov.get(n, [])) for n in angles]
        return (angles.index(a) if a in angles else None, angles, live)

    def stab_conf_for(self, it, track):
        """Item `it`'s stabilize analysis's confidence as sequence spans (stab_conf)."""
        from editbrain_shell import speed as SP
        try:
            samples = self.ctx.engine.track(track)["samples"]
            if not samples:
                return
            # When each analyzed frame of the file plays, and the one after it: asked together.
            at = SP.frame_times(it, [f for s in samples for f in (int(s[0]), int(s[0]) + 1)])
        except Exception:  # noqa: BLE001  (gone, or not analyzed)
            return
        self.stab_conf[it["id"]] = [(at[2 * k], at[2 * k + 1], s[-1]) for k, s in enumerate(samples)]

    def automasks_for(self, item, it=None):
        """Item `item`'s automatic mask ticks and strip worked out again (masking.item_marks)."""
        from editbrain_shell import masking as MS
        if it is None:
            it = next((x for t_ in getattr(self, "tracks", []) for x in t_["items"] if x["id"] == item), None)
        got = MS.item_marks(self.ctx.engine, it, self.automask_live.get(item)) if it is not None else None
        if got is None:
            self.automasks.pop(item, None)
        else:
            self.automasks[item] = got

    def name_of(self, it):
        src = it.get("source")
        if isinstance(src, dict) and "Caption" in src:  # a cue: its text on one line
            return " ".join(str(src["Caption"].get("text") or "").split())
        if isinstance(src, dict) and "Clip" in src:
            mc = self.multicams.get(src["Clip"]["clip"]) if hasattr(self, "multicams") else None
            if mc is not None:
                angles, default = mc
                a = (it.get("props") or {}).get("editbrain.angle") or default
                # The group's name, as the bin has it, then the angle the piece plays.
                group = self.names.get(src["Clip"]["clip"], "")
                return f"{group} · {a}" if a in angles else TX.tr("{group} · {a} (no such angle)", group=group, a=a)
            return self.names.get(src["Clip"]["clip"], "")
        return it.get("props", {}).get("editbrain.name", "")

    def item_wave_zoom(self, it, track=None):
        """An item's waveform magnify: its own (Alt+= with it chosen, its track showing C),
        else its track's (with T), else every waveform's."""
        every = getattr(self, "wave_zoom", 1.0)
        tz = getattr(self, "track_wave_zooms", None) or {}
        if track is None:
            track = next((t["id"] for t in self.tracks if any(x["id"] == it["id"] for x in t.get("items", []))), None)
        base = float(tz.get(str(track), every))
        iz = getattr(self, "wave_zooms", None) or {}
        return float(iz.get(str(it["id"]), base))

    def wave_forget(self):
        """Every waveform tile let go, and any answer on its way with them."""
        self.tiles.clear()
        self.wave_asked.clear()
        self.wave_partial.clear()
        self.wave_retry.clear()
        self.wave_gen += 1

    def wave_look_again(self):
        """Peaks were still being made: the tiles drawn from them are asked for again."""
        self.wave_retry |= self.wave_partial
        self.wave_partial.clear()
        if hasattr(self, "canvas"):
            self.canvas.update()

    def wave_tiles(self, track, n0, n1, lh, colour, zoom=None):
        """Tiles n0..n1 of a sound track's waveform (TILE pixels each at this zoom), each
        drawn into an image lh high: {n: image}, those not made yet left out. The missing
        ones are asked for off this thread (WaveMaker), a run of tiles next to each other
        in one ask, and the timeline is drawn again as they come: a redraw never waits on
        the engine (an ask is 1 to 4 ms while it plays, and inside a redraw after a zoom
        took it to a whole refresh). Kept until the zoom, the sequence or the height
        changes: one height a track (the others dropped), and no more than TILES_MOST
        bytes in all, the longest unused going first. While a track's height is dragged
        its tiles are the ones it had, which the caller stretches, and none are made."""
        if self.tiles_fpp != self.fpp:
            self.wave_forget()
            self.tiles_fpp = self.fpp
        zoom = getattr(self, "wave_zoom", 1.0) if zoom is None else zoom
        rgba = colour.rgba()
        held = getattr(getattr(self, "canvas", None), "held", None)
        sizing = bool(held) and held[0] == "height"
        had = self.tile_h.get(track, lh)
        if not sizing and had != lh:
            for key in [k for k in self.tiles if k[0] == track and k[2] != lh]:
                del self.tiles[key]
        if not sizing:
            self.tile_h[track] = lh
        out, missing = {}, []
        for n in range(n0, n1 + 1):
            key = (track, n, had if sizing else lh, rgba, zoom)
            img = self.tiles.get(key)
            if img is not None:
                self.tiles.move_to_end(key)
                out[n] = img
            if not sizing and key not in self.wave_asked and (img is None or key in self.wave_retry):
                missing.append(n)
        runs = []
        for n in missing:
            if runs and runs[-1][1] == n - 1:
                runs[-1][1] = n
            else:
                runs.append([n, n])
        for a, b in runs:
            keys = [(track, n, lh, rgba, zoom) for n in range(a, b + 1)]
            self.wave_asked.update(keys)
            self.wave_retry.difference_update(keys)
            if self.wave_maker is None:
                self.wave_maker = WaveMaker(self.ctx.engine, lambda: (self.tiles_fpp, self.wave_gen))
                self.wave_maker.made.connect(self.wave_made)
                self.canvas.destroyed.connect(self.wave_maker.stop)
            self.wave_maker.ask((track, a, b, lh, self.fpp, zoom, rgba, self.wave_gen))
        return out

    def wave_made(self, job, whole, pending):
        """A run of tiles the maker worked out (`whole`: its mask, lh rows by TILE a tile;
        None if the engine could not say): drawn into images, kept and shown."""
        track, a, b, lh, fpp, zoom, rgba, gen = job
        if fpp != self.tiles_fpp or gen != self.wave_gen:
            return  # of a zoom or a sound from before: asked for anew since
        keys = [(track, n, lh, rgba, zoom) for n in range(a, b + 1)]
        self.wave_asked.difference_update(keys)
        if whole is None or self.tile_h.get(track) != lh:
            return
        colour = QtGui.QColor.fromRgba(rgba)
        for i, key in enumerate(keys):
            mask = np.ascontiguousarray(whole[:, i * TILE:(i + 1) * TILE])
            alpha = QtGui.QImage(mask.data, TILE, lh, TILE, QtGui.QImage.Format.Format_Alpha8)
            img = QtGui.QPixmap(TILE, lh)
            img.fill(QtCore.Qt.GlobalColor.transparent)
            q = QtGui.QPainter(img)
            q.drawImage(0, 0, alpha)
            q.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceIn)
            q.fillRect(img.rect(), colour)
            q.end()
            self.tiles[key] = img
        if pending:  # peaks still being made: drawn as far as they go, asked for again shortly
            self.wave_partial.update(keys)
            self.wave_again.start()
        most = max(1, TILES_MOST // (TILE * max(lh, 1) * 4))
        while len(self.tiles) > most:
            self.tiles.popitem(last=False)
        if hasattr(self, "canvas"):
            self.canvas.update()

    def thumb(self, clip, at, width):
        """A picture item's frame `at` flicks into its clip, `width` pixels wide, as a
        QImage; None until the engine has made it (asked for after this redraw)."""
        key = (clip, at, width)
        img = self.thumb_cache.get(key)
        if img is None:
            self.thumb_wants.add(key)
            self.thumb_timer.start()
        return img

    def fetch_thumbs(self):
        """The frames the last redraw wanted, in one ask; those still being made asked for
        again shortly. Kept: up to THUMBS_KEPT, the oldest let go."""
        wants, self.thumb_wants = list(self.thumb_wants)[:64], set()
        if not wants:
            return
        got = False
        by_width = {}
        for clip, at, width in wants:
            by_width.setdefault(width, []).append((clip, at))
        for width, pairs in by_width.items():
            try:
                rows = self.ctx.engine.thumbnails([c for c, _ in pairs], width=width, at=[a for _, a in pairs])
            except Exception:  # noqa: BLE001  (no engine, or gone)
                return
            for (clip, at), row in zip(pairs, rows):
                if row.get("pending") or row.get("error") or not row.get("rgb"):
                    if row.get("pending"):
                        self.thumb_wants.add((clip, at, width))
                    continue
                img = QtGui.QImage(row["rgb"], row["width"], row["height"], row["width"] * 3, QtGui.QImage.Format.Format_RGB888).copy()
                self.thumb_cache[(clip, at, width)] = img
                self.thumb_aspect[clip] = row["width"] / max(1, row["height"])
                got = True
        while len(self.thumb_cache) > THUMBS_KEPT:
            self.thumb_cache.pop(next(iter(self.thumb_cache)))
        if self.thumb_wants:
            self.thumb_retry.start()
        if got:
            self.canvas.update()

    def matte_tracks(self):
        """The picture tracks something here takes its track matte from (not shown).
        Worked out once for each timeline read (the tracks are replaced whole, never
        changed in place): it walks every item, and drawing asks twice a refresh."""
        kept = getattr(self, "_mattes", None)
        if kept is not None and kept[0] is self.tracks:
            return kept[1]
        video = {t["id"] for t in self.tracks if t["kind"] == "Video"}
        got = {m for t in self.tracks if t["kind"] == "Video" for it in t["items"]
               if (m := ((it.get("props") or {}).get(COMPOSITE) or {}).get("matte_track")) in video and m != t["id"] and not (it.get("props") or {}).get(OFF)}
        self._mattes = (self.tracks, got)
        return got

    def color_of(self, t):
        c = (t.get("props") or {}).get(COLOR)
        if isinstance(c, str) and QtGui.QColor.isValidColorName(c):
            return QtGui.QColor(c)
        return None

    def clip_color(self, it):
        src = it.get("source")
        c = self.clip_colors.get(src["Clip"]["clip"]) if isinstance(src, dict) and "Clip" in src else None
        return QtGui.QColor(c) if isinstance(c, str) and QtGui.QColor.isValidColorName(c) else None

    def set_color(self, track, color):
        """Color `track`, or take its color off (None). A collapsed super track's tracks
        are colored together, one undo step: the engine colors them."""
        try:
            self.ctx.engine.set_track_color(track["id"], color, sequence=self.sequence)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def pick_color(self, track):
        c = QtWidgets.QColorDialog.getColor(self.color_of(track) or QtGui.QColor("#4a6a9c"), self.widget, f"{track['name']}'s color")
        if c.isValid():
            self.set_color(track, c.name())

    def height_of(self, t):
        return self.heights.get(t["id"], HEIGHT.get(t["kind"], 40))

    # Super tracks.

    def refold(self):
        """How the tracks fold into lanes, as the engine says (GetSuperTracks): asked when
        the sequence is read again or what is collapsed changes, and only of a sequence
        that has super tracks."""
        got = None
        if self.sequence and (getattr(self, "seq_props", None) or {}).get(ST.PROP):
            try:
                got = self.ctx.engine.super_tracks(self.sequence)
            except Exception as e:  # noqa: BLE001  (the sequence gone)
                self.ctx.say(f"timeline: {e}")
        self.fold = ST.Fold(got)

    def lane_tracks(self, track):
        """The tracks of the lane track `track` (an id) is in, top down: its collapsed
        super track's, else itself alone."""
        ids = self.fold.members(track)
        by = {t["id"]: t for t in self.tracks}
        return [by[i] for i in ids if i in by]

    def item_in(self, track, item):
        """The item of a track with this id, or None."""
        return next((it for it in track["items"] if it["id"] == item), None)

    def lane_piece(self, track, at):
        """What a collapsed lane shows at a time where its top track has nothing: (track,
        item) of another of its tracks, or None."""
        hit = self.fold.piece_at(track, at)
        of = next((t for t in self.tracks if hit is not None and t["id"] == hit[0]), None)
        it = self.item_in(of, hit[1]) if of is not None else None
        return (of, it) if it is not None else None

    def lane_cuts(self, track):
        """The cuts of a collapsed lane that its top track has not: [(time, the top-most
        track that has it)]."""
        ln = self.fold.lane(track)
        if ln is None:
            return []
        by = {t["id"]: t for t in self.tracks}
        return [(at, by[have[0]]) for at, have in ln["of"]["cuts"] if ln["lead"] not in have and have[0] in by]

    def selectors_are(self, off):
        """The selectors as the engine has turned them (`off`: those off now)."""
        self.tracks_off = set(off)
        self.canvas.update()
        if self.auto_patching:
            self.load_patch()  # the source's tracks follow the selectors
        MC.refresh(self.ctx._shell)  # the multicam grid's bar says what a switch changes: these

    @registry.panel_action("timeline.super_make", "Make a super track of the chosen tracks")
    def super_make(self, tracks=None, name=""):
        """Make a super track of the tracks whose selectors are on (or `tracks`, ids): two
        or more, picture and sound alike, kept together and collapsed into one lane whose
        edits are made to all of them. A track leaves the super track it was in. One
        undo step; the tracks stay real tracks."""
        got = self.ctx.engine.make_super_track([int(t) for t in tracks or []], name=name, sequence=self.sequence)
        self.ctx.say(got["label"])
        self.selectors_are(got["off"])
        return got["id"]

    @registry.panel_action("timeline.super_collapse", "Collapse or expand a super track")
    def super_collapse(self, track=0, collapsed=None):
        """Collapse the super track `track` is in (else the top chosen track's) into one
        lane, or expand it into its tracks: `collapsed` true or false, none for the other
        of what it is. Collapsed, edits on the lane are made to all its tracks; expanded,
        each is edited alone. Your view of the sequence, not an undo step."""
        got = self.ctx.engine.collapse_super_track(track=int(track or 0), collapsed=None if collapsed is None else bool(collapsed), sequence=self.sequence)
        self.refold()
        self.selectors_are(got["off"])

    @registry.panel_action("timeline.super_dissolve", "Dissolve a super track")
    def super_dissolve(self, track=0):
        """Dissolve the super track `track` is in (else the top chosen track's): its tracks
        are ordinary tracks again, everything on them as it was. One undo step."""
        got = self.ctx.engine.dissolve_super_track(track=int(track or 0), sequence=self.sequence)
        self.ctx.say(got["label"])

    @registry.panel_action("timeline.super_rename", "Name a super track…")
    def super_rename(self, track=0, name=None):
        """Name the super track `track` is in (else the top chosen track's); an empty name
        shows its tracks' own. One undo step."""
        if name is None:
            fold = ST.Fold(self.ctx.engine.super_tracks(self.sequence)) if self.sequence else self.fold
            if (fold.group_of(int(track)) if track else fold.chosen) is None:
                raise RuntimeError(TX.tr("That track is in no super track"))
            name = self.ctx._shell.type_in(TX.tr("Super track"), TX.tr("Its name (empty: its tracks' names):"))
            if name is None:
                return
        got = self.ctx.engine.name_super_track(name.strip(), track=int(track or 0), sequence=self.sequence)
        self.ctx.say(got["label"])

    def ruler_step(self):
        """Flicks between labels on the ruler, at least LABEL_PX apart."""
        frame = self.frame_flicks()
        for n in STEPS_FRAMES:
            if n * frame / self.fpp >= LABEL_PX:
                return n * frame
        # Timecode seconds, which are whole frames (24 of them at 23.976), so labels fall
        # on :00 frames.
        fps = round(self.rate[0] / self.rate[1])
        for s in STEPS_SECONDS:
            if s * fps * frame / self.fpp >= LABEL_PX:
                return s * fps * frame
        return STEPS_SECONDS[-1] * fps * frame

    # The view.

    def lane_width(self):
        return max(self.canvas.width() - HEADER_W, 1)

    def span(self):
        return self.lane_width() * self.fpp

    def fit_fpp(self):
        return max(self.end_flicks(), 10 * FLICKS) * 1.02 / self.lane_width()

    def limits(self):
        """The closest zoom (a frame across 60 px) and the farthest (four times fit)."""
        return self.frame_flicks() / 60, self.fit_fpp() * 4

    def refit(self):
        if self.fitted:
            self.fpp, self.left = self.fit_fpp(), 0
        self.clamp()
        self.sync_bars()
        self.canvas.update()

    def resized(self):
        self.refit()
        self.place_notice()
        self.scene_view.place()

    def place_notice(self):
        n = getattr(self, "notice", None)
        if n is None or not n.isVisible():
            return
        w = max(self.canvas.width() - HEADER_W, 200)
        # As high as its words need at this width (they wrap), and no higher.
        pad = int(self.ctx.theme.size("space_2")) * 2
        room = max(w - n.title.sizeHint().width() - int(self.ctx.theme.size("control_h")) * 2 - pad * 2, 100)
        h = max(n.minimumHeight(), n.text.heightForWidth(room) + pad)
        n.setGeometry(HEADER_W, max(self.canvas.height() - h, 0), w, h)
        n.raise_()

    def say_notice(self, title, text="", tone="info"):
        """The timeline's notice shown (or changed): it stays until the selection changes,
        the next trim goes through, or it is closed. Said in the status bar and the log too,
        once for each new wording."""
        if tone == "warn" and self.points and not self.at_limit:
            self.at_limit = True  # a trim stopped or refused: the chosen points wear the limit's bracket
            self.canvas.update()
        n = self.notice
        if n.title.text() != title or n.text.text() != text or not n.isVisible():
            n.set_text(title, text)
            n.set_tone(tone)
            n.show()
            self.place_notice()
        if tone != "info" and getattr(self, "notice_said", None) != (title, text):
            self.ctx.say(f"{title}: {text}" if text else title)
        self.notice_said = (title, text)

    def clear_notice(self):
        self.notice_said = None
        if getattr(self, "at_limit", False):
            self.at_limit = False
            self.canvas.update()
        if getattr(self, "notice", None) is not None:
            self.notice.hide()

    def why_not(self, text):
        """An engine's refusal of a trim in fewer words, naming the tracks."""
        text = str(text)
        if "by different amounts" in text:
            return TX.tr("The chosen sides would change their tracks' lengths by different amounts and go out of sync. Trim them apart.")
        return text.replace("Instead: trim", "Trim").replace(", or choose cut_through or skip", "")

    def refused(self, text):
        self.say_notice(TX.tr("Not trimmed"), self.why_not(text), "warn")

    def clamp(self):
        lo, hi = self.limits()
        self.fpp = min(max(self.fpp, lo), hi)
        self.left = min(max(self.left, 0), max(self.end_flicks() - self.span() * 0.5, 0))
        total = sum(self.height_of(t) + self.drawer_of(t) + self.stroke_drawer_of(t) for t in self.tracks) + GHOST_H * sum(n not in self.plan.get("placed", {}) for n in self.source_names)
        # Past the last track there is room to scroll into, a track high: the tracks are
        # seen to end, not cut off by the panel's edge.
        self.vscroll = min(max(self.vscroll, 0), max(total + END_H - (self.canvas.height() - RULER_H - self.foot()), 0))

    def sync_bars(self):
        lo, hi = self.limits()
        for widget, value in ((self.slider, round(SLIDER_STEPS * math.log(self.fpp / hi) / math.log(lo / hi)) if hi > lo else 0),):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)
        px = self.frame_flicks()  # the scroll bar counts frames
        self.hbar.blockSignals(True)
        self.hbar.setRange(0, max(round(max(self.end_flicks() - self.span() * 0.5, 0) / px), 0))
        self.hbar.setPageStep(max(round(self.span() / px), 1))
        self.hbar.setValue(round(self.left / px))
        self.hbar.blockSignals(False)

    def set_zoom(self, fpp, around=None, at_x=None):
        """Zoom to fpp, the flicks `around` kept at `at_x` (the playhead where it is, or
        the middle if it is not on screen)."""
        if around is None:
            ph = self.playhead_flicks()
            x = self.canvas.x_of(ph)
            around, at_x = (ph, x) if HEADER_W <= x <= self.canvas.width() else (self.left + self.span() / 2, HEADER_W + self.lane_width() / 2)
        self.fitted = False
        self.fpp = fpp
        lo, hi = self.limits()
        self.fpp = min(max(self.fpp, lo), hi)
        self.left = around - (at_x - HEADER_W) * self.fpp
        self.clamp()
        self.sync_bars()
        self.canvas.update()

    def zoom_by(self, factor, around=None, at_x=None):
        self.set_zoom(self.fpp * factor, around, at_x)

    def scroll_by(self, flicks):
        self.left += flicks
        self.clamp()
        self.sync_bars()
        self.canvas.update()

    def scroll_tracks(self, px):
        self.vscroll += px
        self.clamp()
        self.canvas.update()

    def _hbar(self, value):
        self.left = value * self.frame_flicks()
        self.clamp()
        self.canvas.update()

    def _slider(self, value):
        lo, hi = self.limits()
        self.set_zoom(hi * (lo / hi) ** (value / SLIDER_STEPS))

    def _button(self, name):
        shift = QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier
        if name == "fit":
            self.zoom_fit()
        elif shift:
            self.keep_preset(name)
        else:
            self.zoom_preset(name)

    def zoom_preset(self, name):
        self.set_zoom(self.presets[name] / self.lane_width())

    def keep_preset(self, name):
        """Keep the span shown now as the preset."""
        self.presets[name] = round(self.span())
        try:
            self.ctx.engine.set_preference(PRESETS, self.presets)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")
        across = f"{self.span() / FLICKS:.2f}"
        self.ctx.say(TX.tr("medium zoom kept: {seconds} s across", seconds=across) if name == "medium" else TX.tr("close zoom kept: {seconds} s across", seconds=across) if name == "close"
                     else TX.tr("{name} zoom kept: {seconds} s across", name=name, seconds=across))

    def set_height(self, track, h, keep=True):
        self.heights[track] = round(min(max(h, MIN_H), MAX_H))
        self.clamp()
        self.canvas.update()
        if keep:
            self.keep_heights()

    def columns_changed(self):
        """The columns' widths changed (a drag, or put back): drawn so at once."""
        self.bar_margin()
        self.canvas.updateGeometry()
        self.canvas.update()

    def keep_ruler(self):
        """The time bar's height kept for every timeline, between sessions (the usual one:
        the preference removed)."""
        try:
            if RULER_PX == USUAL_RULER:
                self.ctx.engine.set_preference(RULER_HEIGHT, remove=True)
            else:
                self.ctx.engine.set_preference(RULER_HEIGHT, RULER_PX)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def keep_columns(self):
        """The columns' widths kept for every timeline, between sessions (the usual ones:
        the preference removed)."""
        try:
            if COLS == USUAL_COLUMNS:
                self.ctx.engine.set_preference(TIMELINE_COLUMNS, remove=True)
            else:
                self.ctx.engine.set_preference(TIMELINE_COLUMNS, dict(COLS))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def keep_heights(self):
        if self.sequence:
            try:
                self.ctx.engine.set_view(self.sequence, HEIGHTS, {str(k): v for k, v in self.heights.items()})
            except Exception as e:  # noqa: BLE001
                self.ctx.say(f"timeline: {e}")

    def seek_to(self, flicks):
        if not self.sequence:
            return
        frame = max(0, round(flicks / self.frame_flicks()))
        if not getattr(self, "past_end", False):  # Avid's way: no further than the end (the space after it is shaded)
            frame = min(frame, max(round(self.end_flicks() / self.frame_flicks()) - 1, 0))
        try:
            self.ctx.engine.set_monitor(self.side)
            self.ctx.engine.seek_frame(frame)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def tick(self):
        """Follow the playhead (every refresh while it moves)."""
        moving = bool(self.tp and self.tp[2])
        if not moving:
            self.ticker.stop()
        ph, span = self.playhead_flicks(), self.span()
        left = self.left
        moved, self.ph = ph != self.ph, ph
        if not moving and moved and not self.canvas.held and self.drag is None and not self.left <= ph < self.left + span:
            # Stopped, the playhead sent out of view (a seek, a step): the view goes to it.
            # The view scrolled away by hand, the playhead not moving, is left alone.
            self.left = ph - span * 0.02
            self.clamp()
            self.sync_bars()
        if moving and not self.canvas.held and self.drag is None:
            if self.follow == "page":
                # A page on just before the edge, so a late refresh never draws the
                # playhead past it.
                if ph >= self.left + span * 0.98 or ph < self.left + span * 0.02:
                    self.left = ph - span * 0.02 if self.tp[2] > 0 else ph - span * 0.98
            else:
                # From the start to the middle, held there, then on to the end.
                self.left = min(max(ph - span / 2, 0), max(self.end_flicks() - span, 0))
            self.clamp()
            self.sync_bars()
        c = self.canvas
        was = getattr(c, "playhead_x", None)
        if moving and self.left == left and was is not None and self.drag is None:
            # The view still: only where the playhead was and is now (a whole long
            # sequence redrawn every refresh cost the picture its frames).
            x = c.x_of(self.shown_flicks())
            # Not moved a pixel (a long sequence fitted moves one every second or so): nothing.
            d = c.devicePixelRatioF()
            if round(x * d) != round(was * d):
                for at in {round(was), round(x)}:
                    c.update(QtCore.QRect(at - 8, 0, 16, c.height()))
        else:
            c.update()

    # Actions.

    @registry.panel_action("timeline.zoom_fit", "Zoom to the whole sequence")
    def zoom_fit(self):
        """The whole sequence across the timeline, and kept so as the sequence grows or the
        panel changes size, until you zoom yourself."""
        self.fitted = True
        self.refit()

    @registry.panel_action("timeline.zoom_in", "Zoom in", repeat=True)
    def zoom_in(self):
        """Zoom in, about the playhead if it is on screen, else about the middle. Held down,
        it keeps zooming."""
        self.zoom_by(1 / 1.5)

    @registry.panel_action("timeline.zoom_out", "Zoom out", repeat=True)
    def zoom_out(self):
        """Zoom out, about the playhead if it is on screen, else about the middle. Held
        down, it keeps zooming."""
        self.zoom_by(1.5)

    @registry.panel_action("timeline.zoom_medium", "Zoom to the medium zoom")
    def zoom_medium(self):
        """Zoom to the medium zoom: the span you kept for it (Shift+Ctrl+1), about the
        playhead."""
        self.zoom_preset("medium")

    @registry.panel_action("timeline.zoom_close", "Zoom to the close zoom")
    def zoom_close(self):
        """Zoom to the close zoom: the span you kept for it (Shift+Ctrl+2), about the
        playhead."""
        self.zoom_preset("close")

    @registry.panel_action("timeline.keep_medium", "Keep this zoom as the medium zoom")
    def keep_medium(self):
        """Keep the span shown now as the medium zoom (Ctrl+1 goes back to it). Kept on this
        machine for every sequence."""
        self.keep_preset("medium")

    @registry.panel_action("timeline.keep_close", "Keep this zoom as the close zoom")
    def keep_close(self):
        """Keep the span shown now as the close zoom (Ctrl+2 goes back to it). Kept on this
        machine for every sequence."""
        self.keep_preset("close")

    # Scene grouping (timeline_scenes.py).

    def scene_grouping_showing(self):
        return self.scene_view.on and self.side == "record" and bool(self.sequence)

    @registry.panel_action("timeline.scene_grouping", "Scene grouping: each scene as one block to move, on or off")
    def scene_grouping_on_off(self):
        """Scene grouping on or off: each scene's takes, with their sound below, as one
        block dragged to a new place in the cut, its overlapping sound with it; locked
        tracks stay where they are. Kept on this machine for every sequence."""
        self.set_scene_grouping(not self.scene_view.on)

    def set_scene_grouping(self, on):
        self.scene_view.cancel()
        self.scene_view.on = bool(on)
        if not on:
            self.scene_view.close_banner()
        try:
            self.ctx.engine.set_preference(TSC.ON, bool(on))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")
        self.sync_header()
        self.canvas.unsetCursor()
        self.canvas.update()
        QtCore.QTimer.singleShot(0, self.scene_view.suggest)

    @registry.panel_action("timeline.scene_size", "Scene grouping: blocks by length, or all the same size")
    def scene_size(self, size=""):
        """Scene grouping's blocks as long as their scenes on the timeline, or every scene
        the same size (their order only); with no size given, the other one."""
        size = size if size in dict(TSC.SIZES) else ("length" if self.scene_view.size == "same" else "same")
        self.scene_view.size = size
        try:
            self.ctx.engine.set_preference(TSC.SIZE, size)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")
        self.sync_header()
        self.canvas.update()

    @registry.panel_action("timeline.group_scene", "Group as a scene…")
    def group_scene(self, name=""):
        """The chosen pieces given one scene by hand (footage whose names say none, or a
        scene to bind), by the name typed; the same scenes as Flow's. One undo step."""
        ids = sorted(self.selected)
        if not ids or not self.sequence:
            raise RuntimeError(TX.tr("choose the pieces to group first"))
        name = name or self.ctx._shell.type_in(TX.tr("Group as a scene"), TX.tr("The scene's name:"))
        if not name:
            return
        self.ctx.engine.name_scene(name.strip(), items=ids, sequence=self.sequence)

    @registry.panel_action("timeline.ungroup_scene", "Back to what the slates say")
    def ungroup_scene(self):
        """The chosen pieces back to the scene their names say (none, without a slate)."""
        if self.selected and self.sequence:
            self.ctx.engine.name_scene("", items=sorted(self.selected), sequence=self.sequence)

    @registry.panel_action("timeline.waveforms", "Waveforms in sound clips, on or off")
    def waveforms_on_off(self):
        """Waveforms drawn in the sound clips or not, in every timeline (Settings ▸
        Timeline ▸ Waveforms): a sound track's header, a sound clip and empty track space
        have it on their right-click."""
        try:
            self.ctx.engine.set_preference(WAVEFORMS, not self.waveforms)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    @registry.panel_action("timeline.taller", "Make every track taller", repeat=True)
    def taller(self, track=0):
        """Every track a quarter taller (or `track` alone, from its header's right-click),
        up to the tallest a track goes. Held down, it keeps growing. Drag a header's
        bottom edge for one track."""
        for t in self.tracks:
            if track and t["id"] != track:
                continue
            self.heights[t["id"]] = round(min(self.height_of(t) * 1.25, MAX_H))
        self.clamp()
        self.canvas.update()
        self.keep_heights()

    @registry.panel_action("timeline.shorter", "Make every track shorter", repeat=True)
    def shorter(self, track=0):
        """Every track a quarter shorter (or `track` alone), down to the shortest a track
        goes. Held down, it keeps shrinking."""
        for t in self.tracks:
            if track and t["id"] != track:
                continue
            self.heights[t["id"]] = round(max(self.height_of(t) / 1.25, MIN_H))
        self.clamp()
        self.canvas.update()
        self.keep_heights()

    # Tracks and items chosen.

    def toggle_track(self, track):
        """A track's selector on or off: the tracks moves and selecting left and right
        work on. With a trim selection held, that track's cut at the watched point joins
        it, on the watched point's side, or leaves it (Avid's way)."""
        on = track in self.tracks_off
        # A collapsed super track's selectors go together: the engine turns them.
        try:
            self.selectors_are(self.ctx.engine.set_track_selector(track, sequence=self.sequence)["off"])
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")
            return
        if self.points and self.watch is not None:
            self.track_joins(track, on)

    def track_joins(self, track, on):
        t = next((t for t in self.tracks if t["id"] == track), None)
        _, at, side = self.watch
        if t is None:
            return
        if on and TS.has_side(t, at, side):
            self.select_points({(track, at, side)}, add=True)
            self.trim_touched = True
        elif not on and any(q[0] == track and q[1] == at for q in self.points):
            self.select_points({q for q in self.points if not (q[0] == track and q[1] == at)})
            self.trim_touched = True

    def set_tracks_off(self, off):
        self.tracks_off = set(off)
        self.canvas.update()
        if self.sequence:
            try:
                self.ctx.engine.set_view(self.sequence, TRACKS_OFF, sorted(self.tracks_off))
            except Exception as e:  # noqa: BLE001
                self.ctx.say(f"timeline: {e}")
        if self.auto_patching:
            self.load_patch()  # the source's tracks follow the selectors
        MC.refresh(self.ctx._shell)  # the multicam grid's bar says what a switch changes: these

    # Whole columns of the track headers.

    def column_state(self, column):
        """"all", "some" or "none": how many of a column's buttons are on."""
        if column == "source":
            ons = [n not in self.source_off for n in self.source_names]
        elif column == "record":
            ons = [t["id"] not in self.tracks_off for t in self.tracks]
        elif column == "lock":
            ons = [locked(t) for t in self.tracks]
        else:
            now = self.muted if column == "mute" else self.soloed
            ons = [t["id"] in now for t in self.tracks]
        return "none" if not ons or not any(ons) else "all" if all(ons) else "some"

    @registry.panel_action("timeline.column_all", "Turn a column of the track buttons all on or all off")
    def column_all(self, column="record"):
        """Every button in one column of the track headers on, or off when they all are:
        `column` "source" (the source tracks: which are cut in), "record" (the record
        tracks' selectors), "lock", "mute" or "solo". The buttons over the columns, above
        the first track, do this."""
        ids = [t["id"] for t in self.tracks]
        all_on = self.column_state(column) == "all"
        if column == "record":
            self.set_tracks_off(set(ids) if all_on else set())
        elif column == "source":
            self.set_patch(self.patch, set(self.source_names) if all_on else set())
        elif column == "lock":
            sets = [(t["id"], LOCKED, None if all_on else True) for t in self.tracks if all_on or not locked(t)]
            try:
                if sets:
                    self.ctx.engine.set_properties(sets, TX.tr("Unlock every track") if all_on else TX.tr("Lock every track"))
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"timeline: {ex}")
        elif column in ("mute", "solo") and self.sequence:
            try:
                self.ctx.engine.set_view(self.sequence, MUTED if column == "mute" else SOLOED, [] if all_on else sorted(ids))
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"timeline: {ex}")
        self.canvas.update()

    @registry.panel_action("timeline.auto_patching", "Auto-patching: the source's tracks follow the record tracks chosen")
    def auto_patching_toggle(self):
        """Auto-patching on or off. On, the source's tracks are patched to the record
        tracks whose selectors are on and that aren't locked, picture and sound each in
        order from the lowest (the source's first sound track to the first such record
        sound track, its second to the next), again whenever a record selector, a lock, a
        source track or the source's clip changes; a source track with no such record
        track left is patched to nothing (not cut in). A patch dragged by hand stands
        until one of those changes."""
        try:
            self.ctx.engine.set_preference(AUTO_PATCH, not self.auto_patching)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")

    def auto_targets(self, kind):
        """The record tracks of `kind` auto-patching patches to: selectors on, not locked,
        lowest first."""
        return [t["id"] for t in sorted((t for t in self.tracks if t["kind"] == kind and not t.get("provisional")), key=lambda t: t.get("number", 0))
                if t["id"] not in self.tracks_off and not locked(t)]

    def auto_patch(self):
        """The patch auto-patching makes now (source tracks off keep theirs)."""
        patch = {k: v for k, v in self.patch.items() if k in self.source_off}
        for kind, pre in (("Video", "V"), ("Audio", "A")):  # not text
            dests = self.auto_targets(kind)
            for i, n in enumerate(n for n in self.source_names if n.startswith(pre) and n not in self.source_off):
                patch[n] = dests[i] if i < len(dests) else 0
        return patch

    # The patch.

    def load_patch(self):
        """The source monitor's clip's tracks (or a sequence's there), and where the engine
        would put each in this sequence through the patch."""
        st = self.ctx.monitors["source"]
        clip = st.target if not st.sequence else 0
        key = clip or -st.sequence  # a sequence's, negative
        e = self.ctx.engine
        try:
            if key != self.source_clip:
                self.source_clip = key
                if st.sequence:
                    self.source_names = A.sequence_tracks(e, st.sequence) if st.sequence != self.sequence else []
                else:
                    # GetClips' tracks: a subclip's are the clip it plays (its own props
                    # have none, so a subclip showed no source tracks).
                    info = e.clips([clip]) if clip else []
                    self.source_names = list(info[0].get("tracks") or []) if info else []
                    self.source_multicam = bool(info and info[0].get("multicam"))
            self.source_angle = None
            if clip and not st.sequence and getattr(self, "source_multicam", False):
                # The angle the group plays now is the one every track of an edit cuts in.
                props = (e.objects(ids=[clip]) or [{}])[0].get("props") or {}
                names = [a.get("name", "") for a in props.get("editbrain.angles") or []]
                now = props.get("editbrain.default_angle") or (names[0] if names else "")
                self.source_angle = names.index(now) if now in names else None
                sound = props.get("editbrain.sound_angle")
                self.source_sound_angle = names.index(sound) if sound in names else self.source_angle
            if getattr(self, "auto_patching", False) and self.side != "source" and self.sequence and self.source_names:
                # Auto-patching: again when what it follows has changed (a patch dragged
                # by hand stands till then).
                seen = (self.source_clip, tuple(self.source_names), frozenset(self.source_off), tuple(self.auto_targets("Video")), tuple(self.auto_targets("Audio")))  # not text
                if seen != getattr(self, "auto_seen", None):
                    self.auto_seen = seen
                    want = self.auto_patch()
                    if want != self.patch:
                        self.patch = want
                        e.set_view(self.sequence, PATCH, self.patch)
            here = {t["id"] for t in self.tracks}
            given = {k: v for k, v in self.patch.items() if v == 0 or v in here}  # a track taken away: its default
            self.plan = e.patch_plan(self.sequence, self.source_names, given, "leave_out") if self.sequence and self.source_names else {"placed": {}, "left_out": [], "added": []}
        except Exception as ex:  # noqa: BLE001  (no engine, or the clip gone)
            self.ctx.say(f"timeline: {ex}")
            self.plan = {"placed": {}, "left_out": [], "added": []}
        self.canvas.update()

    def set_patch(self, patch, source_off=None):
        """The patch (and the source tracks off) kept with the sequence: not an undo step."""
        self.patch = dict(patch)
        if source_off is not None:
            self.source_off = set(source_off)
        try:
            self.ctx.engine.set_view(self.sequence, PATCH, self.patch)
            if source_off is not None:
                self.ctx.engine.set_view(self.sequence, SOURCE_OFF, sorted(self.source_off))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")
        self.load_patch()

    def toggle_source(self, name):
        """A source track on or off: whether a splice-in or overwrite cuts it in."""
        self.set_patch(self.patch, self.source_off ^ {name})

    def patch_to(self, name, lane):
        """Source track `name` dropped on a record track (or on none: patched to
        nothing). One source a record track: one already there takes this one's place."""
        picture = name.startswith("V")
        if lane is not None and lane["kind"] != ("Video" if picture else "Audio"):
            self.ctx.tip(TX.tr("{name} is picture: patch it to a picture track", name=name) if picture else TX.tr("{name} is sound: patch it to a sound track", name=name), self.canvas)
            return
        placed = dict(self.plan.get("placed", {}))
        to = lane["id"] if lane is not None else 0
        was = placed.get(name, 0)
        other = next((n for n, t in placed.items() if t == to and n != name), None) if to else None
        patch = {**placed, **{n: 0 for n, t in self.patch.items() if t == 0}}
        patch[name] = to
        if other is not None:
            patch[other] = was
        self.set_patch(patch)

    def with_linked(self, track, it):
        """An item and the pieces placed with it that are beside it on tracks whose
        selectors are on."""
        out = [it]
        # In a collapsed super track: what is beside it on its other tracks, linked or not.
        beside = set(self.fold.beside(track["id"], it["id"]))
        if beside:
            out += [o for t in self.lane_tracks(track["id"]) if t["id"] != track["id"] for o in t["items"] if o["id"] in beside]
        link = it.get("props", {}).get(LINK)
        if link is None or not self.linked:
            return out
        a, b = it["start"], it["start"] + it["dur"]
        for t in self.tracks:
            if t["id"] == track["id"] or t["id"] in self.tracks_off:
                continue
            for o in t["items"]:
                if o.get("props", {}).get(LINK) == link and o["start"] < b and a < o["start"] + o["dur"] and o not in out:
                    out.append(o)
        return out

    def select(self, items, add=False):
        """Items chosen (to move, slip or slide); the edit points let go."""
        ids = {it["id"] for it in items}
        self.selected = self.selected | ids if add else ids
        had = bool(self.points)
        self.letting_go(set())
        self.points, self.watch, self.trim_counts = set(), None, {}
        if had:
            TV.follow(self)
        self.chosen_transition = None
        self.stop_loop()
        self.canvas.update()
        self.tell_chosen()

    def tell_chosen(self):
        """The face in use told what is chosen here (Flow chooses those pieces' cards)."""
        try:
            from editbrain_shell import shells as _faces
            sh = self.ctx._shell
            _faces.current(sh).timeline_chose(sh, set(self.selected))
        except Exception:  # noqa: BLE001  (a face's own view: never the timeline's trouble)
            pass

    def show_stretch(self, a, b):
        """The stretch from `a` to `b` (flicks) in view, scrolled to if it is not."""
        span = self.span()
        if a >= self.left and b <= self.left + span:
            return
        self.left = max(0, a - span * 0.1) if b - a < span * 0.8 else max(0, a)
        self.clamp()
        self.sync_bars()
        self.canvas.update()

    def select_points(self, points, add=False, watch=None):
        """Edit points chosen (to trim); the items let go. `watch`: the point watched (the
        one clicked last), else the one watched stays if still chosen, else the highest
        picture track's."""
        new = self.points | set(points) if add else set(points)
        if new != self.points:
            self.clear_notice()
        if not {q[:2] for q in new} & {q[:2] for q in self.points}:
            self.trim_counts = {}  # another selection: its counters from nothing
        had = bool(self.points)
        self.letting_go(new)
        self.points = new
        if watch in new:
            self.watch = watch
        elif self.watch not in new:
            self.watch = TS.default_watch(self.tracks, new, self.silent)
        self.selected = set()
        self.tell_chosen()
        if new or had:
            TV.follow(self)
        self.chosen_transition = None
        if not self.points:
            self.stop_loop()
        self.canvas.update()

    # Trim selections kept (docs/trim-spec.md, 1): the last eight let go, and nine slots.

    def letting_go(self, new):
        """The chosen points are about to become `new`: if that is another selection (no
        cut of the old one in it), the old one is kept as the sequence's last trim
        selection, when it is worth keeping (more than one point, or trimmed, or a side
        changed) and is not one just called up and left as it was."""
        old = self.points
        if not old or {q[:2] for q in new} & {q[:2] for q in old}:
            return
        touched, self.trim_touched = self.trim_touched, False
        recalled, self.recalled = self.recalled, None
        if not self.sequence or (recalled == frozenset(old) and not touched) or not (len(old) > 1 or touched):
            return
        kept = TS.shape(self.tracks, old, self.watch)
        if not kept["points"]:
            return
        self.trim_recent = [kept] + [r for r in self.trim_recent if not TS.same(r, kept)][:TS.RECENT - 1]
        try:
            self.ctx.engine.set_view(self.sequence, TS.TRIM_RECENT, self.trim_recent)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def trim_name(self, kept):
        return TS.describe(self.tracks, kept, lambda at: self.timecode(round(at / self.frame_flicks())))

    def call_up_trim(self, kept, what):
        """Choose a kept trim selection's points where its cuts are now, with their sides,
        and park the playhead on the watched one. False if none of its cuts is left."""
        points, watched, gone = TS.find(self.tracks, kept)
        total = len(kept.get("points") or [])
        if not points:
            self.ctx.say(TX.tr("{what}'s cuts are gone", what=what))
            return False
        self.select_points(points, watch=watched)
        self.recalled = frozenset(self.points)
        self.trim_touched = False
        if gone:
            self.ctx.say(TX.tr("{what}: {found} of {total} edit points ({gone}'s cut is gone)", what=what, found=len(points), total=total, gone=", ".join(gone)))
        else:
            self.ctx.say(f"{what}: {self.trim_name({**kept, 'name': ''})}")
        self.seek_to(self.watch[1])
        return True

    @registry.panel_action("timeline.last_trim", "The last trim selection again (pressed again: the one before it)")
    def last_trim(self):
        """Choose the trim selection let go last, its points on their sides, the playhead
        parked on its watched point; pressed again, the one before it, back through the
        last eight. Kept with the sequence."""
        recent = list(self.trim_recent)
        if not recent:
            self.ctx.say(TX.tr("No trim selection let go yet in this sequence"))
            return
        at = 0
        if self.recent_cursor is not None and self.recalled == frozenset(self.points):
            i = next((n for n, r in enumerate(recent) if TS.same(r, self.recent_cursor)), None)
            at = 0 if i is None else (i + 1) % len(recent)
        kept = recent[at]
        if self.call_up_trim(kept, TX.tr("Last trim selection {at} of {total}", at=at + 1, total=len(recent)) if at else TX.tr("The last trim selection")):
            self.recent_cursor = kept

    def keep_trim(self, n):
        """Keep the chosen edit points, their sides and the watched one as trim selection n."""
        if not self.points:
            self.ctx.say(TX.tr("Choose the edit points to keep as a trim selection"))
            return
        kept = TS.shape(self.tracks, self.points, self.watch)
        sets = dict(self.trim_sets)
        sets[str(n)] = kept
        self.trim_sets = sets
        self.recalled = frozenset(self.points)
        try:
            self.ctx.engine.set_view(self.sequence, TS.TRIM_SETS, sets)
            self.ctx.say(TX.tr("Trim {slot}: {name}", slot=n, name=self.trim_name(kept)))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def recall_trim(self, n):
        kept = self.trim_sets.get(str(n))
        if kept is None:
            self.ctx.say(TX.tr("No trim selection {slot} kept in this sequence", slot=n))
            return
        self.recent_cursor = None
        self.call_up_trim(kept, TX.tr("Trim {slot}", slot=n))

    def trim_title(self, n):
        """How kept trim selection n is named in menus."""
        kept = self.trim_sets.get(str(n))
        return None if kept is None else self.trim_name(kept)

    @registry.panel_action("timeline.keep_trim", "Keep the chosen edit points as a trim selection, in the first free slot")
    def keep_trim_free(self, slot=0):
        """Keep the chosen edit points as trim selection `slot` (1 to 9), else the first
        free one."""
        if not slot:
            slot = next((n for n in range(1, 10) if str(n) not in self.trim_sets), 0)
            if not slot:
                self.ctx.say(TX.tr("All nine trim selections are kept: forget one first (a chosen edit point's right-click)"))
                return
        self.keep_trim(slot)

    @registry.panel_action("timeline.rename_trim", "Name a kept trim selection…")
    def rename_trim(self, slot=0, name=None):
        """Give kept trim selection `slot` a name of your own (empty: named by its cuts)."""
        slot = slot or self.ask_trim_slot(TX.tr("Name which trim selection?"))
        kept = self.trim_sets.get(str(slot))
        if kept is None:
            if slot:
                self.ctx.say(TX.tr("No trim selection {slot} kept in this sequence", slot=slot))
            return
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.widget, TX.tr("Name trim selection {slot}", slot=slot), TX.tr("Name:"), text=kept.get("name", ""))
            if not ok:
                return
        sets = dict(self.trim_sets)
        sets[str(slot)] = {**kept, "name": name.strip()} if name.strip() else {k: v for k, v in kept.items() if k != "name"}
        self.trim_sets = sets
        try:
            self.ctx.engine.set_view(self.sequence, TS.TRIM_SETS, sets)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    @registry.panel_action("timeline.forget_trim", "Forget a kept trim selection")
    def forget_trim(self, slot=0):
        """Take kept trim selection `slot` (1 to 9) out."""
        slot = slot or self.ask_trim_slot(TX.tr("Forget which trim selection?"))
        if not slot:
            return
        if str(slot) not in self.trim_sets:
            self.ctx.say(TX.tr("No trim selection {slot} kept in this sequence", slot=slot))
            return
        sets = {k: v for k, v in self.trim_sets.items() if k != str(slot)}
        self.trim_sets = sets
        try:
            self.ctx.engine.set_view(self.sequence, TS.TRIM_SETS, sets)
            self.ctx.say(TX.tr("Trim selection {slot} forgotten", slot=slot))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def ask_trim_slot(self, question):
        """A kept trim selection picked from a list (0: none kept, or canceled)."""
        kept = [n for n in range(1, 10) if str(n) in self.trim_sets]
        if not kept:
            self.ctx.say(TX.tr("No trim selection kept in this sequence"))
            return 0
        names = [f"{n}: {self.trim_title(n)}" for n in kept]
        got, ok = QtWidgets.QInputDialog.getItem(self.widget, TX.tr("Trim selections"), question, names, 0, False)
        return kept[names.index(got)] if ok else 0

    def trim_sets_menu(self, m):
        """Timeline's Trim selections entries, built for a menu (the right-click on a chosen
        point; the menu bar has the fixed ones)."""
        m.command("timeline.last_trim", TX.tr("The last trim selection again"), why=None if self.trim_recent else TX.tr("none let go yet"))
        kept = [n for n in range(1, 10) if str(n) in self.trim_sets]
        for n in kept:
            m.command(f"timeline.recall_trim_{n}", f"{n}: {self.trim_title(n)}")
        m.sep()
        free = next((n for n in range(1, 10) if str(n) not in self.trim_sets), 0)
        why = None if self.points else TX.tr("choose edit points first")
        slots = m.sub(TX.tr("Keep as"))
        if free:
            slots.command(f"timeline.keep_trim_{free}", TX.tr("{n} (the next free one)", n=free), why=why)
            slots.sep()
        for n in range(1, 10):
            if n != free:
                slots.command(f"timeline.keep_trim_{n}", f"{n}" + (f": {self.trim_title(n)}" if str(n) in self.trim_sets else ""), why=why)
        if kept:
            names = m.sub(TX.tr("Rename"))
            gone = m.sub(TX.tr("Forget"))
            for n in kept:
                names.command("timeline.rename_trim", f"{n}: {self.trim_title(n)}…", slot=n)
                gone.command("timeline.forget_trim", f"{n}: {self.trim_title(n)}", slot=n)

    for _n in range(1, 10):
        locals()[f"recall_trim_{_n}"] = registry.panel_action(f"timeline.recall_trim_{_n}", lambda n=_n: TX.tr("Call up trim selection {n}", n=n))(
            documented(lambda self, n=_n: self.recall_trim(n), TX.tr_later(
                       "Choose the edit points kept as this trim selection, on their sides, where their cuts are now "
                       "(found by the items either side, so cuts made upstream don't matter), and park the playhead on "
                       "the watched one. Track selectors are left as they are.")))
        locals()[f"keep_trim_{_n}"] = registry.panel_action(f"timeline.keep_trim_{_n}", lambda n=_n: TX.tr("Keep the chosen edit points as trim selection {n}", n=n))(
            documented(lambda self, n=_n: self.keep_trim(n), TX.tr_later(
                       "Keep the chosen edit points, their sides and the watched one as this trim selection of the "
                       "sequence, kept in the project.")))
    del _n

    def is_point(self, pt):
        """Whether there is an edit point at pt's place on its track."""
        track = next((t for t in self.tracks if t["id"] == pt[0]), None)
        return track is not None and any(pt[1] in (it["start"], it["start"] + it["dur"]) for it in track["items"])

    def pieces(self, pt):
        """The items either side of an edit point taken hold of: those it trims."""
        track = next((t for t in self.tracks if t["id"] == pt[0]), None)
        if track is None:
            return []
        out = []
        for it in track["items"]:
            if pt[2] in ("out", "both") and it["start"] + it["dur"] == pt[1]:
                out.append(it)
            if pt[2] in ("in", "both") and it["start"] == pt[1]:
                out.append(it)
        return out

    def linked_points(self, pt):
        """An edit point, and the same side of the points beside it on tracks whose
        selectors are on whose pieces were placed with its own (as with_linked). Sound
        joined to the sample may be cut up to half a frame away. What one point of a
        selection takes with it when its side alone is changed, or it alone is kept."""
        return self.cut_points(pt, every=False)

    def cut_points(self, pt, every=None):
        """An edit point clicked, and the same side of the cuts at the same place on the
        other tracks whose selectors are on: those trimmed with it. Sound joined to the
        sample may be cut up to half a frame away. `every` False: only its linked
        pieces' (linked_points)."""
        links = {it.get("props", {}).get(LINK) for it in self.pieces(pt)} - {None}
        out = [pt]
        near = self.frame_flicks() / 2
        # And the cuts at the same place on the other tracks whose selectors are on,
        # linked or not, when its own track's selector is on: Avid's way, where the
        # selectors say which tracks a trim takes (a click on a
        # cut took one track's, and a sequence converted from Avid has no links). A
        # track whose selector is off gives its cut alone.
        every = pt[0] not in self.tracks_off if every is None else every
        # The other tracks of its collapsed super track give their cut there whatever
        # the selectors and links say: the lane is trimmed as one.
        lane = [(t, at, pt[2]) for t, at in self.fold.same(pt[0], pt[1], pt[2])]
        if not every and (not links or not self.linked):
            return list(dict.fromkeys(out + lane))
        for t in self.tracks:
            if t["id"] == pt[0] or t["id"] in self.tracks_off:
                continue
            for it in t["items"]:
                if not every and (not self.linked or it.get("props", {}).get(LINK) not in links):
                    continue
                for at, side in ((it["start"] + it["dur"], "out"), (it["start"], "in")):
                    if abs(at - pt[1]) < near and pt[2] in (side, "both"):
                        out.append((t["id"], at, pt[2]))
        return list(dict.fromkeys(out + lane))

    def point_now(self, pt):
        """Where an edit point is as the trim being dragged has it."""
        d = self.drag
        if d is None or d["kind"] != "trim" or pt not in d["points"] or not d["made"]:
            return pt[1]
        return moved_point(pt, d["moved"], d["made"][1], d.get("ref"))

    def unselect(self, item):
        self.selected.discard(item)
        self.canvas.update()
        self.tell_chosen()

    def select_side(self, right):
        ph = self.playhead_flicks()
        self.select([it for t in self.tracks if t["id"] not in self.tracks_off for it in t["items"]
                     if (it["start"] + it["dur"] > ph if right else it["start"] < ph)])

    @registry.panel_action("timeline.select_right", "Select everything after the playhead, on the selected tracks")
    def select_right(self):
        """Choose every item that ends after the playhead, on the tracks whose selectors are
        on: to move or delete the rest of a scene at once."""
        self.select_side(True)

    @registry.panel_action("timeline.select_left", "Select everything before the playhead, on the selected tracks")
    def select_left(self):
        """Choose every item that starts before the playhead, on the tracks whose selectors
        are on."""
        self.select_side(False)

    # Tracks: adding, removing, renaming, muting and soloing.

    def set_monitoring(self, track, muted=None, soloed=None):
        """Mute or solo a track (True, False; None leaves it), kept with the sequence."""
        if not self.sequence:
            return
        try:
            self.ctx.engine.set_track_monitoring(self.sequence, track, muted=muted, soloed=soloed)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def rename_track(self, track, name):
        try:
            self.ctx.engine.rename_track(self.sequence, track, name)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def new_track(self, kind, number=0):
        if not self.sequence:
            self.ctx.say(TX.tr("No sequence in the record monitor to add a track to"))
            return
        e = self.ctx.engine
        try:
            tid = e.add_track(self.sequence, "video" if kind == "Video" else "audio", number=number, close_gaps=close_gaps(e))
            made = next((t for t in e.timeline(self.sequence, end=-1)["tracks"] if t["id"] == tid), None)
            self.ctx.say(TX.tr("Track {name} added", name=made["label"] if made else ""))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")

    def numbers_offered(self, kind):
        """The numbers a new track of `kind` can take, and the one offered first (the
        next above the highest): those free, or with gaps closed, any up to that next one
        (one taken makes room)."""
        have = {t["number"] for t in self.tracks if t["kind"] == kind and not t.get("provisional")}
        nxt = max(have, default=0) + 1
        if close_gaps(self.ctx.engine):
            return list(range(1, nxt + 1)), nxt
        return [n for n in range(1, max(nxt, 24) + 1) if n not in have], nxt

    def new_numbered_track(self, kind):
        if not self.sequence:
            self.ctx.say(TX.tr("No sequence in the record monitor to add a track to"))
            return
        letter = "V" if kind == "Video" else "A"
        numbers, nxt = self.numbers_offered(kind)
        items = [f"{letter}{n}" for n in numbers]
        got = self.ctx.pick(TX.tr("New picture track") if kind == "Video" else TX.tr("New sound track"), TX.tr("Its number:"), items, numbers.index(nxt))
        if got in items:
            self.new_track(kind, numbers[items.index(got)])

    @registry.panel_action("timeline.new_video_track", "New picture track")
    def new_video_track(self):
        """Add a picture track above the top one (V2 above V1)."""
        self.new_track("Video")  # not text

    @registry.panel_action("timeline.new_audio_track", "New sound track")
    def new_audio_track(self):
        """Add a sound track below the bottom one."""
        self.new_track("Audio")  # not text

    @registry.panel_action("timeline.new_video_track_numbered", "New picture track numbered…")
    def new_video_track_numbered(self):
        """Add a picture track with the number you choose: any
        number not taken, put in its place among the others; with Track numbers set to
        close the gap, one taken moves those from it up one to make room."""
        self.new_numbered_track("Video")  # not text

    @registry.panel_action("timeline.new_audio_track_numbered", "New sound track numbered…")
    def new_audio_track_numbered(self):
        """Add a sound track with the number you choose: any
        number not taken, put in its place among the others; with Track numbers set to
        close the gap, one taken moves those from it up one to make room."""
        self.new_numbered_track("Audio")  # not text

    @registry.panel_action("timeline.delete_tracks", "Delete tracks")
    def delete_tracks(self, tracks=None):
        """Delete the tracks whose selectors are on (or those given), with everything on
        them, as one undo step; asks first when any has something on it. The other tracks
        keep their numbers (V1, V3), or with Track numbers set to close the gap, those
        above move down one (V3 becomes V2)."""
        ids = list(tracks) if tracks else [t["id"] for t in self.tracks if t["id"] not in self.tracks_off]
        doomed = [t for t in order(self.tracks) if t["id"] in ids]
        if not doomed:
            self.ctx.say(TX.tr("No tracks chosen to delete (their selectors are all off)"))
            return
        full = [t for t in doomed if t.get("items") or t.get("end")]
        names = ", ".join(header_text(t) for t in doomed)
        if full:
            busy = ", ".join(header_text(t) for t in full)
            if self.ctx.ask(TX.tr("Delete {names}? {busy} has clips on it, deleted with it (Undo brings them back).", names=names, busy=busy) if len(full) == 1
                            else TX.tr("Delete {names}? {busy} have clips on them, deleted with them (Undo brings them back).", names=names, busy=busy),
                            {"delete": TX.tr("Delete")}) != "delete":
                return
        e = self.ctx.engine
        try:
            e.remove_track(self.sequence, [t["id"] for t in doomed], close_gaps=close_gaps(e), label=TX.tr("Delete {names}", names=names))
            self.ctx.say(TX.tr("Deleted {names}", names=names))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")

    @registry.panel_action("timeline.rename_track", "Rename track")
    def rename_track_action(self, track=0):
        """Rename a track (the one given, else the top one whose selector is on), typed in
        its header; double-clicking a track's name does the same."""
        t = next((t for t in order(self.tracks) if (t["id"] == track if track else t["id"] not in self.tracks_off)), None)
        if t is None:
            self.ctx.say(TX.tr("No track to rename"))
            return
        self.canvas.rename(t)

    @registry.panel_action("timeline.lock_tracks", "Lock or unlock tracks")
    def lock_tracks(self, track=0):
        """Lock track `track` (else the tracks chosen, their selectors on) against edits, or
        unlock them if all are locked: while locked the engine refuses every edit to what
        is on it. One undo step."""
        tracks = self.lane_tracks(int(track)) if track else [t for t in self.tracks if t["id"] not in self.tracks_off]
        if not tracks:
            return
        lock = not all(locked(t) for t in tracks)
        try:
            self.ctx.engine.set_properties([(t["id"], LOCKED, True if lock else None) for t in tracks], TX.tr("Lock tracks") if lock else TX.tr("Unlock tracks"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")

    @registry.panel_action("timeline.mute_tracks", "Mute or unmute tracks")
    def mute_tracks(self, track=0):
        """Mute the tracks whose selectors are on (or the one given), or unmute them if all
        are muted: muted, a track is neither seen nor heard, in playback and renders."""
        self.flip_monitoring("muted", track)

    @registry.panel_action("timeline.solo_tracks", "Solo or unsolo tracks")
    def solo_tracks(self, track=0):
        """Solo the tracks whose selectors are on (or the one given), or unsolo them if all
        are soloed: while any track of a kind is soloed, the others of that kind are left
        out of playback and renders."""
        self.flip_monitoring("soloed", track)

    def flip_monitoring(self, key, track):
        ids = self.fold.members(track) if track else [t["id"] for t in self.tracks if t["id"] not in self.tracks_off]
        if not ids or not self.sequence:
            return
        now = self.muted if key == "muted" else self.soloed
        on = not all(i in now for i in ids)
        value = sorted((now | set(ids)) if on else (now - set(ids)))
        try:
            self.ctx.engine.set_view(self.sequence, MUTED if key == "muted" else SOLOED, value)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def header_menu(self, m, track):
        """A track header's right-click menu, into `m` (a menus.Menu, or a QMenu)."""
        if not isinstance(m, M.Menu):
            m = M.Menu(self.ctx, "timeline.header", qmenu=m)
        tid = track["id"]
        m.section(header_text(track))
        m.command("timeline.rename_track", TX.tr("Rename…"), track=tid)
        m.command("timeline.mute_tracks", TX.tr("Unmute") if tid in self.muted else TX.tr("Mute"), track=tid)
        m.command("timeline.solo_tracks", TX.tr("Unsolo") if tid in self.soloed else TX.tr("Solo"), track=tid)
        m.command("timeline.lock_tracks", TX.tr("Unlock") if locked(track) else TX.tr("Lock"), track=tid)
        g = self.fold.group_of(tid)
        sup = m.sub(TX.tr("Super track"))
        chosen_now = [t for t in self.tracks if t["id"] not in self.tracks_off]
        sup.command("timeline.super_make", TX.tr("Make of the {n} tracks chosen", n=len(chosen_now)) if len(chosen_now) > 1 else TX.tr("Make of the tracks chosen"),
                    why=None if len(chosen_now) > 1 else TX.tr("turn on the selectors of two or more tracks"))
        none = None if g is not None else TX.tr("this track is in no super track")
        sup.command("timeline.super_collapse", TX.tr("Expand into its tracks") if g is not None and g["collapsed"] else TX.tr("Collapse into one lane"), track=tid, why=none)
        sup.command("timeline.super_rename", TX.tr("Name…"), track=tid, why=none)
        sup.command("timeline.super_dissolve", TX.tr("Dissolve"), track=tid, why=none)
        # What this track shows, and its size: on the track itself (a
        # right-click offers what relates to what was clicked).
        size = m.sub(TX.tr("Height"))
        size.command("timeline.taller", TX.tr("This track taller"), track=tid)
        size.command("timeline.shorter", TX.tr("This track shorter"), track=tid)
        size.sep()
        size.command("timeline.taller", TX.tr("Make every track taller"))
        size.command("timeline.shorter", TX.tr("Make every track shorter"))
        if track["kind"] == "Audio":
            m.command("timeline.waveforms", TX.tr("Waveforms"), checked=bool(self.waveforms))
            # How tall this track's waveforms are drawn: how it looks, never how it sounds.
            now = float((self.track_wave_zooms or {}).get(str(tid), self.wave_zoom))
            wz = m.sub(TX.tr("Waveform scale ({scale}×)", scale=f"{now:g}") if now != 1 else TX.tr("Waveform scale"))
            wz.command("audio.wave_taller", TX.tr("This track's taller"), track=tid, why=None if self.waveforms else TX.tr("waveforms are not shown"))
            wz.command("audio.wave_shorter", TX.tr("This track's shorter"), track=tid, why=None if self.waveforms and now > 1 else TX.tr("as they are already") if self.waveforms else TX.tr("waveforms are not shown"))
            wz.command("audio.wave_actual", TX.tr("This track's as loud as they are"), track=tid, why=None if now != 1 else TX.tr("as they are already"))
        m.command("timeline.auto_patching", checked=getattr(self, "auto_patching", False))
        m.command("timeline.delete_tracks", TX.tr("Delete this track"), tracks=[tid])
        m.section(TX.tr("Tracks"))
        m.command("timeline.new_video_track", TX.tr("New picture track"))
        m.command("timeline.new_audio_track", TX.tr("New sound track"))
        m.command("timeline.new_video_track_numbered", TX.tr("New picture track numbered…"))
        m.command("timeline.new_audio_track_numbered", TX.tr("New sound track numbered…"))
        chosen = [t for t in self.tracks if t["id"] not in self.tracks_off]
        if len(chosen) > 1 or (chosen and chosen[0]["id"] != tid):
            m.command("timeline.delete_tracks", TX.tr("Delete the {n} tracks chosen", n=len(chosen)) if len(chosen) > 1 else TX.tr("Delete {track} (chosen)", track=header_text(chosen[0])))
        m.command("timeline.all_tracks", TX.tr("Select every track"))
        m.command("timeline.invert_tracks", TX.tr("Invert the track selection"))
        if track["kind"] == "Video":
            self.thumbs_menu(m)
        self.views_menu(m.sub(TX.tr("Timeline views")))
        sets = m.sub(TX.tr("Track selections"))
        kept = [n for n in range(1, 10) if str(n) in self.track_sets]
        for n in kept:
            sets.command(f"timeline.recall_tracks_{n}", f"{n}: {self.track_set_title(n)}")
        if not kept:
            sets.none(TX.tr("None saved yet"))
        sets.sep()
        sets.command("timeline.save_tracks", TX.tr("Save the selection as…"))
        slots = sets.sub(TX.tr("Keep the selection in"))
        for n in range(1, 10):
            slots.command(f"timeline.keep_tracks_{n}", f"{n}" + (f": {self.track_set_title(n)}" if str(n) in self.track_sets else ""))
        if kept:
            gone = sets.sub(TX.tr("Delete"))
            for n in kept:
                gone.command("timeline.forget_tracks", f"{n}: {self.track_set_title(n)}", slot=n)
        m.section(TX.tr("Relative sync"))
        if self.pair:
            m.command("marker.break_pair", TX.tr("Break the pair"))
        elif getattr(self.ctx._shell, "pending_boss", None):
            # The Worker on this track at the playhead, the other chosen tracks of its kind sliding with it.
            boss = self.ctx._shell.pending_boss[0]
            with_ = [t["id"] for t in chosen if t["kind"] == track["kind"] and t["id"] != tid and not any(i["id"] == boss for i in t["items"])]
            m.command("marker.set_worker", TX.tr("Set Worker here, at the playhead (with {n} more)", n=len(with_)) if with_ else TX.tr("Set Worker here, at the playhead"), tracks=[tid, *with_])
            m.command("marker.clear_boss", TX.tr("Clear the waiting Boss"))
        else:
            m.command("marker.set_worker", TX.tr("Set Worker here"), why=TX.tr("set the Boss first: right-click a clip ▸ Markers ▸ Set Boss here"))
        m.section(TX.tr("{track}: color", track=track["name"]))
        M.swatches(m, None, lambda h: self.set_color(track, h), other=lambda: self.pick_color(track), items=SWATCHES)

    @registry.panel_action("timeline.all_tracks", "Select every track")
    def all_tracks(self):
        """Turn every track's selector on, so edits and choosing act on all of them."""
        self.set_tracks_off(set())

    @registry.panel_action("timeline.invert_tracks", "Invert the track selection")
    def invert_tracks(self):
        """Every track's selector the other way: those on go off, those off come on."""
        self.set_tracks_off({t["id"] for t in self.tracks} - self.tracks_off)

    @registry.panel_action("timeline.snapping", "Snapping on or off (held while moving: the other way)")
    def snapping(self):
        """Snapping on or off: moves and trims catching on edit points, marks and the
        playhead within 8 px. Held while dragging, the other way until you let go."""
        if self.drag is not None:  # held while moving: the other way until let go
            self.canvas.snap_held = True
            self.redrag(QtWidgets.QApplication.keyboardModifiers(), True)
            return
        try:
            self.ctx.engine.set_preference(SNAP, not self.snap)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def recall_tracks(self, n):
        """Saved track selection n, its tracks by kind and number: those this sequence
        has are selected, the rest not."""
        kept = self.track_sets.get(str(n))
        if kept is None:
            self.ctx.say(TX.tr("No track selection {slot} kept (Ctrl+Alt+Shift+{slot} keeps one)", slot=n))
            return
        if isinstance(kept, list):  # kept before it held the patch
            kept = {"tracks": kept}
        names = kept.get("tracks") or []
        self.set_tracks_off({t["id"] for t in self.tracks if label(self.tracks, t) not in names})
        if "patch" in kept:
            ids = {label(self.tracks, t): t["id"] for t in self.tracks}
            # A record track this sequence lacks: that source track goes back to its default.
            self.set_patch({src: (ids[rec] if rec else 0) for src, rec in kept["patch"].items() if not rec or rec in ids},
                           set(kept.get("source_off") or []))

    def keep_tracks(self, n, name=None):
        """Keep the selection in slot n, with a name (None: the name kept there, if any)."""
        sets = dict(self.track_sets)
        was = sets.get(str(n))
        if name is None:
            name = was.get("name", "") if isinstance(was, dict) else ""
        labels = {t["id"]: label(self.tracks, t) for t in self.tracks}
        tracks = [labels[t["id"]] for t in self.tracks if t["id"] not in self.tracks_off]
        # The patch as it stands, by kind and number: A1 to "A3", or "" for none.
        patch = {src: labels.get(tid, "") for src, tid in self.plan.get("placed", {}).items()}
        patch.update({src: "" for src, tid in self.patch.items() if tid == 0})
        sets[str(n)] = {"tracks": tracks, "patch": patch, "source_off": sorted(self.source_off), **({"name": name} if name else {})}
        self.track_sets = sets
        try:
            self.ctx.engine.set_view(PROJECT_VIEW, TRACK_SETS, sets)
            none = TX.tr("none")
            shown = ", ".join(f"{s_}→{r or none}" for s_, r in sorted(patch.items()))
            v = {"slot": n, "tracks": ", ".join(tracks) or none}
            if name and shown:
                self.ctx.say(TX.tr("Track selection {slot} ({name}): {tracks}; patch {patch}", name=name, patch=shown, **v))
            elif name:
                self.ctx.say(TX.tr("Track selection {slot} ({name}): {tracks}", name=name, **v))
            elif shown:
                self.ctx.say(TX.tr("Track selection {slot}: {tracks}; patch {patch}", patch=shown, **v))
            else:
                self.ctx.say(TX.tr("Track selection {slot}: {tracks}", **v))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    # Timeline views: the tracks' heights and colors kept under a name (set
    # them, save them, call them back). Kept on this machine, by each track's
    # kind and number, so a view made in one sequence suits any other.

    def views(self):
        try:
            v = self.ctx.engine.preferences(VIEWS).get(VIEWS)
        except Exception:  # noqa: BLE001
            v = None
        return v if isinstance(v, dict) else {}

    def view_name(self, title, text):
        """One of the saved views chosen from a list (None: none, or canceled)."""
        names = sorted(self.views())
        if not names:
            self.ctx.say(TX.tr("No timeline view saved yet: Timeline ▸ Show ▸ Save the view as…"))
            return None
        name, ok = QtWidgets.QInputDialog.getItem(self.widget, title, text, names, 0, False)
        return name if ok else None

    @registry.panel_action("timeline.save_view", "Save the timeline view as…")
    def save_view(self, name=None):
        """Keep every track's height and color as they are now, and how the timeline is
        shown (frames in the picture clips, waveforms, clips colored by track or clip),
        under a name (one of that name already kept is replaced): called back from Timeline ▸ Show ▸ Use a saved view…, a right-click
        on empty track space or a track's header. Kept on this machine by each track's
        kind and number (V1, A3), so it suits any sequence."""
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.widget, TX.tr("Save the timeline view"), TX.tr("Name:"))
            if not ok:
                return None
        name = (name or "").strip()
        if not name or not self.sequence:
            return None
        view = {"heights": {label(self.tracks, t): self.height_of(t) for t in self.tracks},
                "colours": {label(self.tracks, t): (t.get("props") or {}).get(COLOR) for t in self.tracks if (t.get("props") or {}).get(COLOR)},
                # And how the timeline is shown: frames in the picture clips, waveforms,
                # clips colored by their track or their own color.
                "show": {"thumbnails": self.thumbs, "waveforms": bool(self.waveforms), "color_by": self.color_by}}
        views = dict(self.views())
        views[name] = view
        self.ctx.engine.set_preference(VIEWS, views)
        self.ctx.say(TX.tr("Timeline view {name} saved: the heights of {tracks} tracks, {colored} colored", name=name, tracks=len(view["heights"]), colored=len(view["colours"])))
        return view

    @registry.panel_action("timeline.use_view", "Use a saved timeline view…")
    def use_view(self, name=None):
        """The tracks' heights and colors as the saved view `name` has them (asked for
        from a list if not given): the tracks this sequence has by kind and number, the
        rest left as they are; a track the view has no color for goes back to its
        kind's. The colors are one undo step; heights are not an edit."""
        if name is None:
            name = self.view_name(TX.tr("Use a timeline view"), TX.tr("View:"))
            if name is None:
                return False
        view = self.views().get(name)
        if view is None or not self.sequence:
            self.ctx.say(TX.tr("No timeline view called {name}", name=name))
            return False
        e = self.ctx.engine
        for t in self.tracks:
            h = (view.get("heights") or {}).get(label(self.tracks, t))
            if h:
                self.heights[t["id"]] = round(min(max(h, MIN_H), MAX_H))
        self.keep_heights()
        colours = view.get("colours") or {}
        change = [(t, colours.get(label(self.tracks, t))) for t in self.tracks
                  if label(self.tracks, t) in (view.get("heights") or {}) and (t.get("props") or {}).get(COLOR) != colours.get(label(self.tracks, t))]
        if change:
            try:
                e.set_properties([(t["id"], COLOR, c) for t, c in change], TX.tr("Timeline view {name}", name=name))
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"timeline: {ex}")
        show = view.get("show") or {}
        for key, pref, now in (("thumbnails", THUMBS, self.thumbs), ("waveforms", WAVEFORMS, bool(self.waveforms)), ("color_by", COLOR_BY, self.color_by)):
            if key in show and show[key] != now:
                try:
                    e.set_preference(pref, show[key])
                except Exception as ex:  # noqa: BLE001
                    self.ctx.say(f"timeline: {ex}")
        self.clamp()
        self.canvas.update()
        self.ctx.say(TX.tr("Timeline view {name}", name=name))
        return True

    @registry.panel_action("timeline.forget_view", "Delete a saved timeline view…")
    def forget_view(self, name=None):
        """Delete the saved timeline view `name` (asked for from a list if not given)."""
        if name is None:
            name = self.view_name(TX.tr("Delete a timeline view"), TX.tr("View:"))
            if name is None:
                return False
        views = dict(self.views())
        if views.pop(name, None) is None:
            self.ctx.say(TX.tr("No timeline view called {name}", name=name))
            return False
        self.ctx.engine.set_preference(VIEWS, views)
        self.ctx.say(TX.tr("Timeline view {name} deleted", name=name))
        return True

    def views_menu(self, m):
        """Timeline views, in a menu: each saved one to use, Save, Delete."""
        names = sorted(self.views())
        for n in names:
            m.command("timeline.use_view", n, name=n)
        if not names:
            m.none(TX.tr("None saved yet"))
        m.sep()
        m.command("timeline.save_view", TX.tr("Save the view as…"))
        if names:
            gone = m.sub(TX.tr("Delete"))
            for n in names:
                gone.command("timeline.forget_view", n, name=n)

    @registry.panel_action("timeline.save_tracks", "Save the track selection as…")
    def save_tracks(self, name=None, slot=0):
        """Keep the tracks selected now, the patch and the source tracks off under a name,
        in the first free slot (or `slot`, 1 to 9): called up by name from a header's
        right-click menu, or by Ctrl+Alt and its number."""
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(self.widget, TX.tr("Save the track selection"), TX.tr("Name:"))
            if not ok:
                return
        name = name.strip()
        if not slot:
            slot = next((n for n in range(1, 10) if str(n) not in self.track_sets), 0)
            if not slot:
                self.ctx.say(TX.tr("All nine track selections are kept: delete one first (a header's right-click ▸ Track selections)"))
                return
        self.keep_tracks(slot, name)

    @registry.panel_action("timeline.forget_tracks", "Delete a track selection")
    def forget_tracks(self, slot=0):
        """Delete the track selection kept in `slot` (1 to 9)."""
        if str(slot) not in self.track_sets:
            self.ctx.say(TX.tr("No track selection {slot} kept", slot=slot))
            return
        sets = {k: v for k, v in self.track_sets.items() if k != str(slot)}
        self.track_sets = sets
        try:
            self.ctx.engine.set_view(PROJECT_VIEW, TRACK_SETS, sets)
            self.ctx.say(TX.tr("Track selection {slot} deleted", slot=slot))
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def track_set_title(self, n):
        """How a kept track selection is named in menus: its name, else its tracks."""
        kept = self.track_sets.get(str(n))
        if kept is None:
            return None
        names = (kept.get("tracks") if isinstance(kept, dict) else kept) or []
        own = kept.get("name") if isinstance(kept, dict) else ""
        return f"{own} ({' '.join(names) or TX.tr('no tracks')})" if own else (" ".join(names) or TX.tr("no tracks"))

    for _n in range(1, 10):
        locals()[f"recall_tracks_{_n}"] = registry.panel_action(f"timeline.recall_tracks_{_n}", lambda n=_n: TX.tr("Call up track selection {n}", n=n))(
            documented(lambda self, n=_n: self.recall_tracks(n), TX.tr_later(
                       "Select the tracks kept as this track selection, and set the patch and the source tracks off as kept with "
                       "them. Tracks are kept by kind and number (V1, A2), so a selection works in any sequence.")))
        locals()[f"keep_tracks_{_n}"] = registry.panel_action(f"timeline.keep_tracks_{_n}", lambda n=_n: TX.tr("Keep the selected tracks as track selection {n}", n=n))(
            documented(lambda self, n=_n: self.keep_tracks(n), TX.tr_later(
                       "Keep the tracks selected now, the patch and the source tracks off as this track selection, for "
                       "Ctrl+Alt and the number to call up. Kept on this machine.")))
    del _n

    # Moving and trimming.

    def begin_move(self, track, x0, duplicate=False, shift=False):
        """A drag of the selected items begins, from the press on `track` at x0 (copies of
        them with `duplicate`). The engine works out where it lands (BeginDrag)."""
        ids = set(self.selected)
        moving = [(t, it) for t in self.tracks for it in t["items"] if it["id"] in ids]
        if not moving:
            return
        frame = self.frame_flicks()
        lo, hi = min(it["start"] for _, it in moving), max(it["start"] + it["dur"] for _, it in moving)
        grab = self.canvas.flicks_at(x0)
        try:
            got = self.ctx.engine.begin_drag(self.sequence, items=sorted(ids), grab=grab, grab_track=track, duplicate=duplicate)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")
            return
        kind = next((t["kind"] for t in self.tracks if t["id"] == track), "Video")  # not text
        self.drag = self.new_drag("move", x0, TX.tr("Duplicate") if duplicate else TX.tr("Move"), items=sorted(ids), track=track, lo=lo, hi=hi,
                                  grab=grab, drag_id=got["drag"], duplicate=duplicate, track_kind=kind, ghosts=set() if duplicate else set(ids),
                                  shift_press=shift,
                                  changed=lambda by: (min(lo, lo + by) - frame, max(hi, hi + by) + frame))

    def new_drag(self, kind, x0, label, **more):
        """A drag beginning: what it works on, and the edit it makes as the mouse goes,
        made in a preview the engine plays (and this panel reads) until it is let go.
        `changed(by)` is the stretch an edit of `by` changes, read again after each."""
        d = {"kind": kind, "x0": x0, "x": x0, "lane": None, "label": label, "frame": self.frame_flicks(),
             "items": [], "edges": [], "ends": [], "want": None, "made": None, "moved": 0, "result": None, "open": False,
             "base": {t["id"]: list(t["items"]) for t in self.tracks}, "still": {}, "read": (0, 0),
             "rules": MR.trim_rules(self.ctx.engine) if kind != "move" else {}}
        d.update({k.rstrip("_"): v for k, v in more.items()})
        return d

    def begin_drop(self, clips, x0):
        """Clips dragged in (from a bin or the source monitor) begin to be placed."""
        try:
            got = self.ctx.engine.begin_drag(self.sequence, clips=clips)
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(str(ex), self.canvas)
            return
        self.drag = self.new_drag("drop", x0, TX.tr("Drop"), items=[], grab=self.canvas.flicks_at(x0), drag_id=got["drag"], clips=clips,
                                  dur=got["dur"], track_kind="Video", ghosts=set(), changed=lambda by: (0, math.inf))  # not text

    def end_drop(self, mods):
        """Let go of clips dragged in: kept as one undo step; the first clip into an empty
        sequence of another format asks first (Match the sequence to the clip?)."""
        kept = self.drag
        self.end_move()
        r = (kept or {}).get("result") or {}
        # The record monitor at the end of what came in, as an edit from the source leaves it.
        if r.get("valid") and r.get("at") is not None:
            try:
                self.ctx.engine.set_monitor("record")
                self.ctx.engine.seek_frame((r["at"] + r.get("dur", 0)) // self.frame_flicks())
            except Exception:  # noqa: BLE001
                pass

    def begin_trim(self, pt, x0):
        """A drag of the chosen edit points begins, taken hold of at pt."""
        if pt not in self.points:
            return
        if (seg := self.segment()):  # a clip chosen by its two cuts: the drag slips or slides it
            (self.begin_slip if seg[0] == "slip" else self.begin_slide)(x0, items=seg[1])
            if self.drag is not None:
                self.drag["seg"] = seg[0]
            return
        points = [pt] + sorted(q for q in self.points if q != pt)  # the one taken hold of first: an asymmetric trim is told for it
        ats = {q[1] for q in points}
        frame = self.frame_flicks()
        edges = {0.0, *(m for m in self.marks() if m is not None)}
        # The playhead where it is as the drag begins; not where a trim left it showing a
        # point (within a frame of one), or it would hold the next trim where it starts.
        ph = self.playhead_flicks()
        if all(abs(ph - a) > frame for a in ats):
            edges.add(ph)
        for t in self.tracks:
            for it in t["items"]:
                edges.update(x for x in (it["start"], it["start"] + it["dur"]) if x not in ats)
        lo, hi = min(ats), max(ats)

        def changed(by):
            # A ripple trim moves everything after the point; the others, only what
            # is between where it was and where it is.
            ripple = self.drag["made"] and self.drag["made"][1] == "ripple" and any(q[2] != "both" for q in points)
            return min(lo, lo + by) - frame, math.inf if ripple else max(hi, hi + by) + frame
        self.drag = self.new_drag("trim", x0, TX.tr("Trim"), points=points, press=pt, edges=sorted(edges), changed=changed,
                                  force="overwrite" if self.tool() == "overwrite_trim" else None,
                                  ref=pt[2] if asymmetric(points) else None)

    def begin_slip(self, x0, items=None):
        """A drag slipping the chosen items (or `items`) begins."""
        ids = set(self.selected if items is None else items)
        moving = [it for t in self.tracks for it in t["items"] if it["id"] in ids]
        if not moving:
            return
        lo, hi = min(it["start"] for it in moving), max(it["start"] + it["dur"] for it in moving)
        self.drag = self.new_drag("slip", x0, TX.tr("Slip"), items=sorted(ids), changed=lambda by: (lo, hi))

    def begin_slide(self, x0, items=None):
        """A drag sliding the chosen items (or `items`) begins: they move, the clips either
        side give and take."""
        ids = set(self.selected if items is None else items)
        moving = [it for t in self.tracks for it in t["items"] if it["id"] in ids]
        if not moving:
            return
        frame = self.frame_flicks()
        lo, hi = min(it["start"] for it in moving), max(it["start"] + it["dur"] for it in moving)
        edges = {0.0, self.playhead_flicks(), *(m for m in self.marks() if m is not None)}
        for t in self.tracks:
            for it in t["items"]:
                if it["id"] not in ids:
                    edges.update((it["start"], it["start"] + it["dur"]))
        self.drag = self.new_drag("slide", x0, TX.tr("Slide"), items=sorted(ids), edges=sorted(edges), ends=[lo, hi],
                                  changed=lambda by: (min(lo, lo + by) - frame - LOOP_AROUND, max(hi, hi + by) + frame + LOOP_AROUND))

    def drag_to(self, x, lane, mods, snap_held, y=None):
        d = self.drag
        d["x"] = x
        if y is not None:
            d["y"] = y
        if lane is not None:
            d["lane"] = lane["id"]
        if d["kind"] == "move" and y is not None:
            press = next((t for t in self.tracks if t["id"] == d["track"]), None)
            d["past"] = press is not None and self.canvas.past_end(y, press["kind"])
        self.redrag(mods, snap_held)

    def redrag(self, mods, snap_held):
        """Work out the edit the mouse and the keys held say, and make it next pass."""
        d = self.drag
        M = QtCore.Qt.KeyboardModifier
        by = (d["x"] - d["x0"]) * self.fpp
        if d["kind"] in ("move", "drop"):
            # The mode shown, flipped while Ctrl is held; Shift holds a move's time; N
            # held, snapping the other way. The engine snaps (within snap_px at this zoom).
            insert = self.insert_mode != bool(mods & M.ControlModifier)
            shift = bool(mods & M.ShiftModifier)
            if d.get("shift_press") and not shift:
                d["shift_press"] = False
            d["want"] = (round(by), d["lane"], d.get("past", False), "insert" if insert else "overwrite",
                         d["kind"] == "move" and shift and not d.get("shift_press"), self.snap != snap_held)
        elif d["kind"] == "trim":
            mode = "overwrite" if mods & M.ShiftModifier or d.get("force") == "overwrite" else "ripple"
            pt = d["press"]
            moves = moved_point(pt, 1, mode) != pt[1]  # the point taken hold of moves with the mouse
            d["want"] = (round(self.snapped(by, [pt[1]] if moves else [], snap_held)), mode)
        elif d["kind"] == "slide":
            d["want"] = (round(self.snapped(by, d["ends"], snap_held)),)
        else:  # a slip: what the item shows goes with the mouse, so later in the source is to the left
            d["want"] = (-round(round(by / d["frame"]) * d["frame"]),)
        self.drag_timer.start()

    def snapped(self, by, ends, snap_held):
        """`by` in whole frames, snapped (unless snapping is off) so one of `ends` moved by
        it lands on an edge near it."""
        d = self.drag
        if self.snap != snap_held:
            reach = self.snap_px * self.fpp
            best, caught = None, None
            for end in ends:
                n = bisect.bisect_left(d["edges"], end + by)
                for e in d["edges"][max(n - 1, 0):n + 1]:
                    if abs(e - (end + by)) <= reach and (best is None or abs(e - (end + by)) < abs(best)):
                        best, caught = e - (end + by), e
            if best is not None:
                by += best
                if caught != d.get("caught"):
                    self.flash_at(caught)
            d["caught"] = caught
        return round(by / d["frame"]) * d["frame"]

    def flash_at(self, flicks):
        """A line where a snap took hold, for a moment."""
        self.flash = (flicks, time.perf_counter() + FLASH_MS / 1000)
        self.flash_timer.start()
        self.canvas.update()

    def snap_seek(self, flicks):
        """Where the playhead goes for a press or drag on the ruler at `flicks`: with
        snapping on (N held: the other way), onto a cut on the selected tracks (the first
        frame after it, as Avid parks), a mark or the sequence's start or end within 8 px."""
        if self.snap == self.canvas.snap_held:
            return flicks
        edges = {0, self.end_flicks(), *(m for m in self.marks() if m is not None)}
        for t in self.tracks:
            if t["id"] not in self.tracks_off:
                for it in t["items"]:
                    edges.update((it["start"], it["start"] + it["dur"]))
        reach = self.snap_px * self.fpp
        near = min(edges, key=lambda e_: abs(e_ - flicks))
        if abs(near - flicks) > reach:
            return flicks
        self.flash_at(near)
        return near

    def apply_drag(self):
        """Make the edit wanted, in place of the one made: the preview taken back and
        tried again. A trim or slip goes as far as it can, saying why it stops."""
        d = self.drag
        if d is None or d["want"] is None or d["want"] == d["made"]:
            return
        want, e = d["want"], self.ctx.engine
        if d["kind"] in ("move", "drop"):
            self.apply_engine_drag(d, want)
            return
        try:
            if d["open"]:
                e.abort(reopen=True)
            else:
                e.begin(d["label"], preview=True)
                d["open"] = True
            if d["kind"] == "trim":
                self.show_trim_ahead(d, want)
                d["result"] = e.trim(d["points"], want[0], label=TX.tr(TRIMS[want[1]]), overwrite=want[1] == "overwrite", as_far_as_it_goes=True,
                                     **({"asymmetric": True} if d.get("ref") else {}), **d["rules"])
            elif d["kind"] == "slide":
                d["result"] = e.slide(d["items"], want[0], label=TX.tr("Slide"), as_far_as_it_goes=True, **d["rules"])
            elif d.get("seg"):  # in trim mode: dragged right, an earlier part shows (Avid's)
                r = e.slip_content(d["items"], -want[0], label=TX.tr("Slip"), as_far_as_it_goes=True, **d["rules"])
                d["result"] = {**r, "by": -r["by"] if r.get("by") is not None else want[0]}
            else:
                d["result"] = e.slip_content(d["items"], want[0], label=TX.tr("Slip"), as_far_as_it_goes=True, **d["rules"])
        except Exception as ex:  # noqa: BLE001  (refused: shown as it was)
            d["result"] = {"refused": str(ex)}
        d["made"] = want
        r = d["result"]
        d["moved"] = 0 if r.get("refused") else r["by"] if r.get("by") is not None else want[0]
        if self.points and d["kind"] in ("trim", "slip", "slide"):
            self.at_limit = bool(r.get("refused") or r.get("stopped"))  # the limit's bracket on the points while it is against it
        if d.get("played"):
            pass  # said in the timeline's notice (play_trim_tick), and the source monitor stays the one playing
        elif r.get("refused") or r.get("stopped"):
            self.ctx.tip(r.get("refused") or r["stopped"], self.canvas)
        self.load_view()
        if d["kind"] == "trim" and not d.get("played") and not (self.tp and self.tp[2]):
            self.show_trim(d)

    def apply_engine_drag(self, d, want):
        """A move or a drop as the engine works it out (UpdateDrag): it makes it in its
        preview, which is read back here; a refusal is said at the pointer."""
        by, lane, past, mode, hold, snap = want
        kind = d.get("track_kind", "Video")
        try:
            p = self.ctx.engine.update_drag(d["drag_id"], d["grab"] + by, track=0 if past else (lane or 0), mode=mode,
                                            beyond=1 if past else 0, beyond_kind=("video" if kind == "Video" else "audio") if past else "",
                                            hold_time=hold, snap=snap, snap_reach=self.snap_px * self.fpp, playhead=self.playhead_flicks())
        except Exception as ex:  # noqa: BLE001
            p = {"valid": False, "reason": str(ex), "by": 0, "snap": None, "items": [], "placed": []}
        d["result"], d["made"] = p, want
        d["moved"] = p.get("by") or 0
        caught = (p.get("snap") or {}).get("at")
        if caught is not None and caught != d.get("caught"):
            self.flash_at(caught)
        d["caught"] = caught
        if d["kind"] == "drop":
            d["ghosts"] = {pl["item"] for pl in p.get("placed", []) if pl.get("item")}
        else:
            self.canvas.setCursor(self.canvas.drag_cursor(bool(p.get("valid")), p.get("mode", "overwrite"), d.get("duplicate", False)))
        if not p.get("valid"):
            self.ctx.tip(p.get("reason") or TX.tr("it can't go there"), self.canvas)
        self.load_view()

    def count_trim(self, points, moved, ref):
        """The counters of a trim of `moved` flicks: frames each side has been trimmed
        since the selection was made (Avid's), the other side of an asymmetric trim the
        opposite way."""
        frames = round(moved / self.frame_flicks())
        sides = {q[2] for q in points}
        for which in ("out", "in"):
            if which in sides:
                m = -frames if ref is not None and which != ref else frames
            elif "both" in sides:
                m = frames
            else:
                continue
            self.trim_counts[which] = self.trim_counts.get(which, 0) + m

    def show_trim(self, d):
        """The record monitor sent to the frame the trim shows (made active once a drag);
        with Trim shows on Both sides, both monitors either side of the watched point as
        it moves; Off, neither."""
        shows = TV.shows(self.ctx._shell)
        if shows == "off":
            return
        if shows == "both" and TV.showing(self.ctx._shell) and self.watch in d["points"]:
            TV.follow(self, at=moved_point(self.watch, d["moved"], d["made"][1], d.get("ref")))
            return
        self.show_trim_frame(d, max(round(self.shown_frame(d["press"], d["moved"], d["made"][1]) / d["frame"]), 0))

    def show_trim_frame(self, d, frame):
        if d.get("shown") == frame:
            return
        try:
            if not d.get("on_record"):
                self.ctx.engine.set_monitor("record")
                d["on_record"] = True
            self.ctx.engine.seek_frame(frame)
            d["shown"] = frame
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"timeline: {e}")

    def show_trim_ahead(self, d, want):
        """Before a step of a dragged trim is made: the record monitor sent to the frame
        the step will show, where that frame is already the right picture as the
        sequence stands (the point moving into the clip shown). Made first and shown
        after, the monitor showed the clip on the point's other side for a refresh at
        each step: a flicker. A step the other way is shown after it is made, as the
        frame it shows is only then that clip's."""
        if d.get("played") or (self.tp and self.tp[2]) or d.get("shown") is None:
            return
        shows = TV.shows(self.ctx._shell)
        if shows == "off" or (shows == "both" and TV.showing(self.ctx._shell) and self.watch in d["points"]):
            return
        frame = max(round(self.shown_frame(d["press"], want[0], want[1]) / d["frame"]), 0)
        into = frame < d["shown"] if d["press"][2] == "out" else frame > d["shown"]
        if into:
            self.show_trim_frame(d, frame)

    def shown_frame(self, pt, by, mode):
        """Where the record monitor shows a trim: the last frame before the point when
        its outgoing side is trimmed, else the first after it."""
        at = moved_point(pt, by, mode)
        return at - self.frame_flicks() if pt[2] == "out" else at

    def load_view(self):
        """While dragging: what the move changed, read as the preview has it, over the
        sequence as it was when the drag began. A move changes only the stretch from
        where its items were to where they land, on any track (after it, even an insert
        move leaves everything where it was), and only what is in view is drawn: that
        much is read. Reading all of a long sequence takes 10 ms or more."""
        d, span = self.drag, self.span()
        lo, hi = d["changed"](max(d["moved"], d["made"][0], key=abs) if d["made"] else 0)
        a = max(self.left - span * 0.05, lo, 0)
        b = min(self.left + span * 1.05, hi)
        tl = {"tracks": []}
        if b > a:
            try:
                tl = self.ctx.engine.timeline(self.sequence, start=int(a), end=int(b), preview=True)
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"timeline: {ex}")
                return
        fresh = {t["id"]: t for t in tl.get("tracks", [])}
        # A track the move made (dragged past the last): shown while it lasts.
        self.tracks = [t for t in self.tracks if not t.get("provisional") or t["id"] in fresh]
        known = {t["id"] for t in self.tracks}
        for tid, t in fresh.items():
            if tid not in known and tl:
                self.tracks.append({**t, "items": [], "provisional": True})
                self.starts[tid] = []
                d["base"].setdefault(tid, [])
        shape = lambda it: (it["id"], it["start"], it["dur"], it.get("source_in"))  # noqa: E731
        changed = []  # (track, from, to) where what plays changed, for the waveforms
        # Compared over this stretch and the last one read: what that one changed and
        # this one does not is back as it was.
        lo, hi = min(a, d["read"][0]), max(b, d["read"][1])
        d["read"] = (a, b)
        def inside(items, starts):
            n = max(bisect.bisect_right(starts, lo) - 1, 0)
            return {shape(it) for it in items[n:bisect.bisect_left(starts, hi)] if it["start"] + it["dur"] > lo}
        for t in self.tracks:
            f = fresh.get(t["id"], {"items": [], "end": t.get("end", 0)})
            was = inside(t["items"], self.starts.get(t["id"], []))
            before, after = self.outside(t["id"], a, b)
            read = f.get("items", [])
            ghosts = d.get("ghosts")
            if ghosts:  # what the drag carries: drawn as ghosts, as long as they are
                read = [{**it, "ghost": True} if it["id"] in ghosts else it for it in read]
            if read and (before or after):  # a trim moves what it moves into the stretch read
                ids = {it["id"] for it in read}
                before, after = [it for it in before if it["id"] not in ids], [it for it in after if it["id"] not in ids]
            t["items"] = before + sorted(read, key=lambda it: it["start"]) + after
            t["end"] = f.get("end", t.get("end", 0))
            self.starts[t["id"]] = [it["start"] for it in t["items"]]
            changed += [(t["id"], k[1], k[1] + k[2]) for k in was ^ inside(t["items"], self.starts[t["id"]])]
        # Each track's changed spans merged, so each tile is looked up, not compared with each.
        spans = {}
        for tr, x, y in sorted(changed):
            m = spans.setdefault(tr, [])
            if m and x <= m[-1][1]:
                m[-1][1] = max(m[-1][1], y)
            else:
                m.append([x, y])
        width = TILE * self.fpp
        for key in list(self.tiles):
            m = spans.get(key[0])
            if m:
                n = bisect.bisect_left(m, [(key[1] + 1) * width]) - 1  # the last span starting before its end
                if n >= 0 and m[n][1] > key[1] * width:
                    del self.tiles[key]
        self.wave_gen += 1  # an answer on its way may be of the sound as it was
        self.wave_asked.clear()
        self.canvas.update()

    def outside(self, track, a, b):
        """The items on a track as the drag began, not moving and outside [a, b), those
        not read again: (before it, after it)."""
        d = self.drag
        if track not in d["still"]:
            moving = set() if d.get("duplicate") else set(d["items"])
            still = [it for it in d["base"].get(track, []) if it["id"] not in moving]
            d["still"][track] = (still, [it["start"] for it in still])
        still, starts = d["still"][track]
        i = bisect.bisect_right(starts, a)
        if i and still[i - 1]["start"] + still[i - 1]["dur"] > a:  # reaches into it
            i -= 1
        return still[:i], still[bisect.bisect_left(starts, b):]

    def end_move(self):
        """Let go: the move made is kept as one undo step, or nothing if it was refused."""
        d = self.drag
        self.drag_timer.stop()
        e = self.ctx.engine
        if d["kind"] in ("move", "drop"):
            # The engine's drag: where it was let go, then kept (CommitDrag). The first clip
            # into an empty sequence of another format is asked about, and it is sent again.
            if d["want"] is not None and d["want"] != d["made"]:
                self.apply_engine_drag(d, d["want"])
            refused = None
            try:
                sh = M.shell_of(self.ctx)
                r = A.asked(A.Context(sh, sh.focused_panel()), lambda **choices: e.commit_drag(d["drag_id"], match_first=choices.get("match_first", "")))
                if r is None:  # the question put away: nothing is cut
                    e.cancel_drag()
                elif r.get("committed"):
                    d["result"] = r.get("proposal") or d.get("result")
                else:
                    refused = r.get("reason") or TX.tr("it can't go there")
            except Exception as ex:  # noqa: BLE001
                refused = str(ex)
            d["open"] = False
        else:
            self.apply_drag()
            refused = (d.get("result") or {}).get("refused")
            try:
                if d["open"]:
                    (e.abort if refused else e.commit)()
            except Exception as ex:  # noqa: BLE001
                refused = refused or str(ex)
        self.drag = None
        self.canvas.unsetCursor()
        if refused:
            self.ctx.say(refused)
        elif d["kind"] == "trim" and d["made"]:
            moved = {q: (q[0], moved_point(q, d["moved"], d["made"][1], d.get("ref")), q[2]) for q in d["points"]}
            self.points = set(moved.values())
            self.watch = moved.get(self.watch, self.watch)
            self.trim_touched = True
            self.count_trim(d["points"], d["moved"], d.get("ref"))
            TV.follow(self)
        elif d.get("seg") and d["made"]:
            self.segment_moved(d["seg"], d["moved"])
        self.load()

    def cancel_move(self):
        """Esc while dragging: the edit dropped."""
        d, self.drag = self.drag, None
        self.drag_timer.stop()
        self.canvas.unsetCursor()
        self.canvas.update()
        try:
            if d and d["kind"] in ("move", "drop"):
                self.ctx.engine.cancel_drag()
            elif d and d["open"]:
                self.ctx.engine.abort()
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")
        self.load()

    # Trimming from the keys.

    def trim_by(self, frames):
        """The chosen edit points trimmed by `frames` (later if positive), each press one
        undo step, a loop playing round them; with none chosen, the chosen items slid or
        slipped (as `[` last chose: a slide to start)."""
        if self.drag is not None:
            return
        by, e = round(frames * self.frame_flicks()), self.ctx.engine
        try:
            if self.points and (seg := self.segment()):
                # A clip chosen by its two cuts: slipped (later is to the right, so an
                # earlier part of its source shows, as Avid's Slip Right) or slid.
                kind, items = seg
                if kind == "slip":
                    r = e.slip_content(items, -by, label=TX.tr("Slip"), as_far_as_it_goes=True, **MR.trim_rules(e))
                    moved = -r["by"] if r.get("by") is not None else by
                else:
                    r = e.slide(items, by, label=TX.tr("Slide"), as_far_as_it_goes=True, **MR.trim_rules(e))
                    moved = r.get("by", by)
                self.segment_moved(kind, moved)
                self.loop_round(self.watch[1])
            elif self.points:
                # The watched point first: an asymmetric trim is told for it.
                first = self.watch if self.watch in self.points else min(self.points)
                points = [first] + sorted(q for q in self.points if q != first)
                ref = first[2] if asymmetric(points) else None
                # A collapsed super track's cut is trimmed as one lane (Trim's lanes).
                r = e.trim(points, by, label=TX.tr("Trim"), as_far_as_it_goes=True, lanes=ref is None, **({"asymmetric": True} if ref else {}), **MR.trim_rules(e))
                moved = r.get("by", by)
                now = {q: (q[0], moved_point(q, moved, "ripple", ref), q[2]) for q in points}
                self.points = set(now.values())
                self.watch = now.get(self.watch, self.watch)
                self.trim_touched = True
                self.count_trim(points, moved, ref)
                TV.follow(self)
                self.loop_round(self.watch[1] if self.watch in self.points else min(q[1] for q in self.points))
            elif self.selected and self.item_trim == "slip":
                r = e.slip_content(sorted(self.selected), by, label=TX.tr("Slip"), as_far_as_it_goes=True, **MR.trim_rules(e))
            elif self.selected:
                r = e.slide(sorted(self.selected), by, label=TX.tr("Slide"), as_far_as_it_goes=True, **MR.trim_rules(e))
            else:
                self.ctx.say(TX.tr("Choose an edit point to trim, or items to slide"))
                return
        except Exception as ex:  # noqa: BLE001  (refused: not a frame of it goes)
            if self.points:
                self.refused(ex)
            else:
                self.ctx.tip(str(ex), self.canvas)
            return
        if self.points:
            self.clear_notice()
        if r.get("stopped"):
            if self.points:
                self.say_notice(TX.tr("Trimmed as far as it goes"), self.why_not(r["stopped"]), "warn")
            else:
                self.ctx.tip(r["stopped"], self.canvas)

    def segment(self):
        """The clip chosen for a slip or a slide by the edit points held (TS.segment)."""
        return TS.segment(self.tracks, self.points) if self.points else None

    def segment_moved(self, kind, moved):
        """A slip or a slide of `moved` flicks made: a slid clip's points go with it, both
        counters count it (Avid's show the same number)."""
        if kind == "slide":
            now = {q: (q[0], q[1] + moved, q[2]) for q in self.points}
            self.points = set(now.values())
            self.watch = now.get(self.watch, self.watch)
        self.trim_touched = True
        frames = round(moved / self.frame_flicks())
        for which in ("out", "in"):
            self.trim_counts[which] = self.trim_counts.get(which, 0) + frames
        TV.follow(self)

    def choose_segment(self, items, kind="slip"):
        """Into trim mode with those clips chosen for a slip (their inner sides) or a
        slide (their outer). False if they can't be (said why)."""
        ids = set(items)
        points = TS.segment_points(self.tracks, ids, kind)
        if not points or TS.segment(self.tracks, points) is None:
            self.ctx.tip(TX.tr("A slide needs a clip either side to give and take, and clips in a row with nothing between them") if kind == "slide" and points
                         else TX.tr("Choose a clip, or clips in a row with nothing between them, on each track to slip or slide"), self.canvas)
            return False
        self.select_points(points, watch=min(points))
        self.ctx.say(TX.tr("Slip: the trim keys, a typed number or a drag on its cuts") if kind == "slip" else TX.tr("Slide: the trim keys, a typed number or a drag on its cuts"))
        return True

    @registry.panel_action("timeline.slip_trim", "Slip the chosen clip in trim mode (its two cuts taken on their inner sides)")
    def slip_trim(self, items=None):
        """Into trim mode with the chosen clips ready to slip, as Avid's Select Slip Trim:
        the trim keys, a number typed on the keypad or a drag on either cut show an earlier
        or later part of each clip's source, where it is. `items`: those instead."""
        return self.choose_segment(items if items is not None else self.segment_or_chosen(), "slip")

    @registry.panel_action("timeline.slide_trim", "Slide the chosen clip in trim mode (its two cuts taken on their outer sides)")
    def slide_trim(self, items=None):
        """Into trim mode with the chosen clips ready to slide, as Avid's Select Slide Trim:
        the trim keys, a number typed on the keypad or a drag on either cut move each clip
        between its neighbors, which get longer and shorter to suit. `items`: those instead."""
        return self.choose_segment(items if items is not None else self.segment_or_chosen(), "slide")

    def segment_or_chosen(self):
        seg = self.segment()
        return seg[1] if seg else sorted(self.selected)

    def loop_round(self, at):
        """The record monitor loops round `at` (a slipped or slid clip: from before it to
        after it), unless it is playing already."""
        if self.looping or (self.tp and self.tp[2]):
            return
        f = self.frame_flicks()
        try:
            self.ctx.engine.set_monitor("record")
            if self.segment() and self.watch is not None:
                ats = [q[1] for q in self.points if q[0] == self.watch[0]]
                self.ctx.engine.play_loop(max(round((min(ats) - self.trim_rolls[0]) / f), 0), round((max(ats) + self.trim_rolls[1]) / f))
                self.looping = "asked"
                return
            self.ctx.engine.play_loop(max(round((at - self.trim_rolls[0]) / f), 0), max(round((at + self.trim_rolls[1]) / f), round(at / f) + 1))
            self.looping = "asked"
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"timeline: {ex}")

    def stop_loop(self):
        if self.looping:
            self.looping = None
            try:
                self.ctx.engine.pause()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"timeline: {ex}")

    @registry.panel_action("timeline.trim_left_1", "Trim the chosen edit points a frame earlier (or slide or slip the chosen items)", repeat=True)
    def trim_left_1(self):
        """The chosen edit points a frame earlier, as a ripple or a roll as chosen; with
        items chosen instead, they slide a frame earlier. Each press is one undo step,
        and a loop plays round the point."""
        self.trim_by(-1)

    @registry.panel_action("timeline.trim_right_1", "Trim the chosen edit points a frame later (or slide or slip the chosen items)", repeat=True)
    def trim_right_1(self):
        """The chosen edit points a frame later, as a ripple or a roll as chosen; with items
        chosen instead, they slide a frame later. Each press is one undo step, and a loop
        plays round the point."""
        self.trim_by(1)

    @registry.panel_action("timeline.trim_left_10", "Trim the chosen edit points 10 frames earlier (or slide or slip the chosen items)", repeat=True)
    def trim_left_10(self):
        """As a frame earlier (,), by 10 frames."""
        self.trim_by(-10)

    @registry.panel_action("timeline.trim_right_10", "Trim the chosen edit points 10 frames later (or slide or slip the chosen items)", repeat=True)
    def trim_right_10(self):
        """As a frame later (.), by 10 frames."""
        self.trim_by(10)

    def trim_mode(self):
        """Trim mode in, or out (the action trim.mode: U, the Trim mode buttons)."""
        if self.points:
            self.leave_trim()
        else:
            self.nearest_edit()

    def leave_trim(self):
        """Out of trim mode: a trim being played dropped, the loop stopped, the edit points
        let go (kept as the last trim selection: Alt+U brings them back). False if not in it."""
        if not self.points:
            return False
        if self.play_trimming is not None:
            self.stop_play_trim(keep=False)
        self.stop_loop()
        self.select([])
        return True

    @registry.panel_action("timeline.nearest_edit", "Choose the edit point nearest the playhead on the selected tracks, to roll or trim from the keys")
    def nearest_edit(self, side="both"):
        """The cuts nearest the playhead, on every selected track that has one
        there, chosen as a roll (or on `side`); , . M / trim them."""
        at = self.shown_flicks()
        cuts = {}  # time -> tracks with a cut there
        for t in self.tracks:
            if t["id"] in self.tracks_off:
                continue
            for it in t["items"]:
                for x in (it["start"], it["start"] + it["dur"]):
                    if TS.has_side(t, x, side):
                        cuts.setdefault(x, set()).add(t["id"])
        if not cuts:
            self.ctx.say(TX.tr("No edit on the selected tracks"))
            return
        x = min(cuts, key=lambda c: (abs(c - at), c))
        self.select_points([(tid, x, side) for tid in sorted(cuts[x])])

    # Sides from the keys (docs/trim-spec.md, 1): every chosen point to one side; with
    # none chosen, the nearest cut on the selected tracks on that side.

    def set_side(self, side, watch=None):
        """Every chosen point to `side` (filler counts as a side: a track ending at the cut
        takes the filler's start after it)."""
        tracks = {t["id"]: t for t in self.tracks}
        now = {q: (q[0], q[1], side if q[0] in tracks and TS.has_side(tracks[q[0]], q[1], side) else q[2]) for q in self.points}
        if set(now.values()) != self.points:
            self.trim_touched = True
        self.select_points(set(now.values()), watch=watch if watch is not None else now.get(self.watch))

    def point_side(self, pt):
        """Only `pt` and its linked points to its side; the other chosen points stay."""
        linked = self.linked_points(pt)
        places = {q[:2] for q in linked}
        self.select_points({q for q in self.points if q[:2] not in places} | set(linked), watch=pt)
        self.trim_touched = True

    def side_key(self, side):
        if self.points:
            self.set_side(side)
        elif self.selected and side == "both":
            # Chosen items: [ switches what the trim keys do to them, a slide or a slip.
            self.item_trim = "slip" if self.item_trim == "slide" else "slide"
            self.canvas.update()
            self.ctx.say(TX.tr("The trim keys slip the chosen items") if self.item_trim == "slip" else TX.tr("The trim keys slide the chosen items"))
        elif self.selected:
            self.ctx.say(TX.tr("Choose edit points to take a side of; with items chosen, [ switches between slide and slip"))
        else:
            self.nearest_edit(side)

    @registry.panel_action("timeline.side_out", "Take the end before every chosen edit point (with none chosen, the nearest cut's)")
    def side_out(self):
        """Every chosen edit point to the end before it (Avid's A side), ready to trim; with
        none chosen, the cuts nearest the playhead on the selected tracks, so."""
        self.side_key("out")

    @registry.panel_action("timeline.side_in", "Take the start after every chosen edit point (with none chosen, the nearest cut's)")
    def side_in(self):
        """Every chosen edit point to the start after it (Avid's B side), ready to trim; with
        none chosen, the cuts nearest the playhead on the selected tracks, so."""
        self.side_key("in")

    @registry.panel_action("timeline.side_both", "Take both sides of every chosen edit point, a roll (with none chosen, the nearest cut's)")
    def side_both(self):
        """Every chosen edit point to both sides, a roll; with none chosen, the cuts nearest
        the playhead on the selected tracks, so (as U)."""
        self.side_key("both")

    def step_cut(self, direction):
        """With a trim selection held, A and S take it to the previous or next cut: the same
        tracks and sides where those tracks have a cut there, the rest left out. False with
        none held (the playhead moves as ever)."""
        if not self.points or self.side != "record" or self.watch is None:
            return False
        shape = {(q[0], q[2]) for q in self.points}
        tracks = {t["id"]: t for t in self.tracks}
        at0 = self.watch[1]
        times = set()
        for tid, side in shape:
            t = tracks.get(tid)
            for it in t["items"] if t else []:
                for x in (it["start"], it["start"] + it["dur"]):
                    if (x - at0) * direction > 0 and TS.has_side(t, x, side):
                        times.add(x)
        if not times:
            self.ctx.say(TX.tr("No cut after this one on these tracks") if direction > 0 else TX.tr("No cut before this one on these tracks"))
            return True
        x = min(times) if direction > 0 else max(times)
        new = {(tid, x, side) for tid, side in shape if tid in tracks and TS.has_side(tracks[tid], x, side)}
        self.select_points(new, watch=(self.watch[0], x, self.watch[2]))
        self.seek_to(x)
        return True

    # Trimming by number and by playing (docs/trim-spec.md, 3).

    def type_trim(self, text):
        """The keypad with edit points chosen: + or - and a number, Enter trims by it."""
        typed = self.trim_typed + text
        if typed and typed[0] not in "+-":
            typed = "+" + typed
        if typed[1:].count("+") or typed[1:].count("-"):
            typed = typed[-1] if typed[-1] in "+-" else typed  # a new sign starts it again
        self.trim_typed = typed
        self.ctx.say(TX.tr("Trim by {typed}: Enter trims, Esc drops", typed=typed))

    def typed_frames(self, typed):
        """Frames a typed trim means (Avid's rule): up to 99, frames; more, a timecode
        (+102 is 1 second and 2 frames); a number ending in f, frames however many."""
        sign = -1 if typed.startswith("-") else 1
        body = typed.lstrip("+-")
        if body.endswith("f") and body[:-1].isdigit():
            return sign * int(body[:-1])
        if not body.isdigit():
            raise ValueError(TX.tr("{typed} is not a trim: + or - and a number", typed=repr(typed)))
        n = int(body)
        if n <= 99:
            return sign * n
        fps = round(self.rate[0] / self.rate[1])
        digits = body.rjust(8, "0")[-8:]
        h, m, sec, ff = (int(digits[i:i + 2]) for i in range(0, 8, 2))
        return sign * (((h * 60 + m) * 60 + sec) * fps + ff)

    @registry.panel_action("timeline.trim_typed", "Trim the chosen edit points by the number typed on the keypad")
    def trim_typed_now(self, text=None):
        """Trim the chosen edit points by what was typed on the keypad (`text` instead:
        "+12", "-102", "+200f"), as one undo step, as far as it goes."""
        typed = text if text is not None else self.trim_typed
        self.trim_typed = ""
        if not typed:
            self.ctx.say(TX.tr("Type + or - and a number on the keypad first, with edit points chosen"))
            return
        try:
            frames = self.typed_frames(typed)
        except ValueError as ex:
            self.ctx.say(str(ex))
            return
        if frames:
            self.trim_by(frames)

    def play_trim(self, speed):
        """J or L with edit points chosen: the followed side's clip plays in the source
        monitor from the watched point (the end before it plays on past the cut; the start
        after it from before the cut); K stops it and trims by how far it went. True if
        taken."""
        got = self.begin_play_trim()
        if got is None:
            return False
        if got:
            self.ctx.engine.shuttle(speed)
        return True

    def begin_play_trim(self):
        """Trimming by playing made ready, nothing playing yet: the followed side's clip
        in the source monitor at the watched point. True when it is (or was already);
        False when it can't be here (said why); None with no trim selection to play.
        What a J or L key press does first: the key then goes to the engine as ever, so
        K held with J or L steps a frame or plays slowly, as outside a trim."""
        e, sh = self.ctx.engine, self.ctx._shell
        if self.play_trimming is None:
            if not self.points or self.watch is None or self.side != "record" or self.drag is not None:
                return None
            seg = self.segment()
            tid, at, side = self.watch
            follow = TV.watched(sh) if side == "both" or seg else side
            track = next((t for t in self.tracks if t["id"] == tid), None)
            f = self.frame_flicks()
            items = (track or {}).get("items", [])
            ends = sorted(q[1] for q in self.points if q[0] == tid)

            def piece(which):
                """The piece that side's picture is of, and the frame of its clip shown: at a
                cut, its last frame before the cut or its first after; a slipped clip's own
                first frame (left) or last (right); a slid clip's neighbor's last frame
                before it or first after it. None if it is not a clip's."""
                left = which == "out"
                if seg and seg[0] == "slip":  # (several in a row: the first one's first frame, the last one's last)
                    it = next((i for i in items if (i["start"] == ends[0] if left else i["start"] + i["dur"] == ends[-1])), None)
                    into = 0 if left else (it["dur"] - f if it else 0)
                else:
                    cut = at if not seg else ends[0] if left else ends[-1]
                    it = next((i for i in items if (i["start"] + i["dur"] if left else i["start"]) == cut), None)
                    into = (it["dur"] - f if it else 0) if left else 0
                src = (it or {}).get("source")
                if it is None or not isinstance(src, dict) or "Clip" not in src:
                    return None
                return it, src["Clip"]["clip"], max(round(it["source_in"] + into), 0)
            led = piece(follow)
            if led is None:
                self.ctx.tip(TX.tr("Nothing to play on that side of the cut: trim it from the keys or by dragging"), self.canvas)
                return False
            if SP.rate(led[0]) is not None:
                self.ctx.tip(TX.tr("A piece with a speed change is trimmed from the keys or by dragging, not by playing"), self.canvas)
                return False
            # Dual Image Play: in a roll the other side plays too, in its own monitor, in
            # step (the engine's gang) and silent. Not a side with no clip or a speed change.
            other = "in" if follow == "out" else "out"
            both = piece(other) if (side == "both" or seg) and TV.dual(sh) else None
            if both is not None and SP.rate(both[0]) is not None:
                both = None
            self.stop_loop()
            # Avid's two pictures: the end before the cut plays in the left (source)
            # monitor, the start after it in the right (record) monitor. Either plays the
            # side's clip for as long as the trim plays; the sequence comes back to the
            # record monitor (and the source monitor's own to it) when it stops.
            mons = {"out": "source", "in": "record"}
            mon = mons[follow]
            try:
                if mon == "source" or both is not None:
                    TV.borrow_source(sh)
                # A slip played forward shows a later part of the clip: the other way to
                # the trim keys' later (Avid's Slip Right shows an earlier part).
                what = (TX.tr("the end before the cut") if follow == "out" else TX.tr("the start after the cut")) if not seg else \
                    (TX.tr("the clip's first frame") if follow == "out" else TX.tr("the clip's last frame")) if seg[0] == "slip" else \
                    (TX.tr("the frame before the clip") if follow == "out" else TX.tr("the frame after the clip"))
                self.play_trimming = {"start": 0, "follow": follow, "rate": (0, 1), "monitor": mon, "sequence": self.sequence, "cut": at,
                                      "dual": both is not None, "clip_in_record": mon == "record" or both is not None,
                                      "sign": -1 if seg and seg[0] == "slip" else 1, "what": what, "seg": seg[0] if seg else None}
                if both is not None:
                    e.set_monitor(mons[other])
                    e.play_clip(both[1], start_at=both[2])
                e.set_monitor(mon)
                e.play_clip(led[1], start_at=led[2])
                if both is not None:
                    e.set_gang(True)
                st = e.status()
                self.play_trimming.update(start=st.frame, rate=(st.rate_num, st.rate_den))
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"trim: {ex}")
                d, self.play_trimming = self.play_trimming, None
                self.end_play_monitor(d, at)
                return False
            # The trim is a drag's, made in the preview as it plays: the timeline shows the
            # cuts where they would be, and a refusal is said while it plays.
            self.begin_trim(self.watch if self.watch in self.points else min(self.points), 0)
            if self.drag is not None:
                self.drag["played"] = True
                self.play_trim_timer.start()
            self.ctx.say(TX.tr("Trimming by playing {what}: K keeps it, Esc drops it", what=what) if not seg else TX.tr("Slipping by playing {what}: K keeps it, Esc drops it", what=what) if seg[0] == "slip"
                         else TX.tr("Sliding by playing {what}: K keeps it, Esc drops it", what=what))
            self.say_play_trim(0)
        return True

    def played_frames(self, d, frame):
        """How many of the sequence's frames a trim by playing has gone, at source frame `frame`."""
        return round((frame - d["start"]) * FLICKS * d["rate"][1] / d["rate"][0] / self.frame_flicks()) if d["rate"][0] else 0

    def say_play_trim(self, frames):
        d = self.play_trimming
        side = (d or {}).get("what") or (TX.tr("the end before the cut") if d and d["follow"] == "out" else TX.tr("the start after the cut"))
        drag = self.drag or {}
        r = drag.get("result") or {}
        if r.get("refused"):
            self.say_notice(TX.tr("This trim can't be made"), self.why_not(r["refused"]), "warn")
            return
        went = round(drag.get("moved", 0) / self.frame_flicks()) if drag.get("made") else 0
        left = bool(d and d.get("monitor") == "source")
        if d and d.get("dual"):
            plays = TX.tr("Both monitors play, the left one heard") if left else TX.tr("Both monitors play, the right one heard")
        else:
            plays = TX.tr("The left monitor plays {side}", side=side) if left else TX.tr("The right monitor plays {side}", side=side)
        text = TX.tr("{plays}; the cuts follow it here. {frames} frames. K keeps the trim, Esc drops it.", plays=plays, frames=f"{went:+d}")
        if r.get("stopped"):
            text = TX.tr("{frames} frames, as far as it goes: {why} K keeps the trim, Esc drops it.", frames=f"{went:+d}", why=self.why_not(r["stopped"]))
        self.say_notice(TX.tr("Trimming by playing"), text, "warn" if r.get("stopped") else "info")

    def play_trim_tick(self):
        """While a trim plays: made again in the preview wherever the source monitor has got to."""
        d, drag = self.play_trimming, self.drag
        if d is None or drag is None or not drag.get("played"):
            self.play_trim_timer.stop()
            return
        try:
            frames = self.played_frames(d, self.ctx.engine.status().frame) * d.get("sign", 1)
        except Exception:  # noqa: BLE001  (the engine busy or gone: next time)
            return
        want = (round(frames * self.frame_flicks()), "ripple")
        if want == drag["made"] or (drag["made"] is None and not frames):
            return
        drag["want"] = want
        self.apply_drag()
        self.say_play_trim(frames)

    def stop_play_trim(self, keep=True):
        """K (or Space) while trimming by playing: stopped, and the chosen points trimmed by
        how far it went, as one undo step (Esc: dropped). False if not trimming so."""
        d = self.play_trimming
        if d is None or d.get("stopping"):
            return False
        d["stopping"] = True
        self.play_trim_timer.stop()
        e = self.ctx.engine
        try:
            e.shuttle(0)
            frame = e.status().frame
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"trim: {ex}")
            frame = d["start"]
        moved = self.played_frames(d, frame) * d.get("sign", 1)
        try:
            self.keep_play_trim(moved, keep)
        finally:
            # The monitors back last: the trim is made while the record monitor still
            # plays the side's clip (this panel keeps the sequence meanwhile).
            self.play_trimming = None
            self.end_play_monitor(d, self.point_now(self.watch) if self.watch in self.points else d["cut"])
        return True

    def keep_play_trim(self, moved, keep):
        drag = self.drag if self.drag is not None and self.drag.get("played") else None
        if drag is None:  # no preview was begun (the points gone meanwhile): trimmed at the end, as it was
            if keep and moved:
                self.trim_by(moved)
            return
        if not keep:
            self.cancel_move()
            self.clear_notice()
            self.ctx.say(TX.tr("Trim by playing dropped"))
            return
        if moved or drag["made"]:
            drag["want"] = (round(moved * self.frame_flicks()), "ripple")
        self.end_move()  # made where it stopped, and kept as one undo step (or nothing, refused)
        r = drag.get("result") or {}
        went = round(drag.get("moved", 0) / self.frame_flicks()) if drag.get("made") else 0
        if r.get("refused"):
            self.refused(r["refused"])
        elif r.get("stopped"):
            self.say_notice(TX.tr("Trimmed as far as it goes"), TX.tr("{frames} frames: {why}", frames=f"{went:+d}", why=self.why_not(r["stopped"])), "warn")
        elif went:
            self.clear_notice()
            self.ctx.say(TX.tr("Trimmed {frames} frames", frames=f"{went:+d}"))
        else:
            self.clear_notice()
            self.ctx.say(TX.tr("Not a frame played: nothing trimmed"))

    def end_play_monitor(self, d, at):
        """The monitors back after a trim by playing: the sequence in the record monitor
        again at `at` (if it played the side's clip), the source monitor as Trim shows
        has it."""
        e = self.ctx.engine
        try:
            if d and d.get("dual"):
                e.set_gang(False)
            e.set_monitor("record")
            if d and d.get("clip_in_record"):
                self.record_back = (d["sequence"], time.monotonic() + 3.0)
                e.play_sequence(d["sequence"], start_at=max(int(at), 0))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("trim: putting the sequence back: {problem}", problem=ex))
        TV.end_borrow(self.ctx._shell, self)

    def trim_plays_record(self):
        """Whether the record monitor is playing a side's clip for a trim by playing (the
        sequence is still this panel's: its status is not the sequence's meanwhile)."""
        d = self.play_trimming
        if d is not None and d.get("clip_in_record"):
            return True
        # The sequence just put back there: until the engine's word of it has come. What
        # it said before (the side's clip, no sequence) may still be on its way, and read
        # as the sequence closed it let the trim selection go.
        back = self.record_back
        if back is not None:
            if self.ctx.monitors["record"].sequence == back[0] or time.monotonic() > back[1]:
                self.record_back = None
                return False
            return True
        return False

    def space_in_trim(self):
        """Space with edit points chosen: the loop round the watched point, or stopped; while
        trimming by playing, it stops and keeps the trim. False if no trim selection."""
        if self.play_trimming is not None:
            return self.stop_play_trim()
        if not self.points or self.watch is None or self.side != "record":
            return False
        if self.looping or (self.tp and self.tp[2]):
            self.stop_loop()
            if self.tp and self.tp[2]:
                self.ctx.engine.pause()
        else:
            self.loop_round(self.watch[1])
        return True

    # Transitions.

    def choose_transition(self, track, item, edge=""):
        """Choose a transition by its band (letting go of items and edit points): at the
        cut before `item`, or at its "start" or "end" edge with nothing against it."""
        self.select([])
        self.chosen_transition = (track, item, edge)
        self.canvas.update()

    def drag_band_to(self, r, where, by):
        """A band's end moved `by` frames: its length as it would be, shown as the mouse
        goes and made on letting go. Centered, both ends move; at an item's edge with
        nothing against it, only the end inside the item."""
        before, after = r["before"], r["after"]
        if (r.get("edge"), where) in (("start", "left"), ("end", "right")):
            return
        grow = by if where == "right" else -by
        both = r["align"] == "centre"
        if where == "right" or both:
            after = max(0, r["after"] + grow)
        if where == "left" or both:
            before = max(0, r["before"] + grow)
        if before + after < 1:
            return
        self.drag_band = {"row": r, "before": before, "after": after}
        self.canvas.update()

    def end_band(self):
        d, self.drag_band = self.drag_band, None
        r = d["row"]
        frames = d["before"] + d["after"]
        if frames == r["before"] + r["after"]:
            self.canvas.update()
            return
        try:
            rows = self.ctx.engine.set_transition([r["track"]], self.cut_flicks(r), frames=frames, kind=r["kind"], align=r["align"], curve=r.get("curve", ""),
                                                  label=f"{TR.KINDS.get(r['kind'], r['kind'])} length")
        except Exception as err:  # noqa: BLE001
            self.ctx.say(f"transition: {err}")
            self.canvas.update()
            return
        got = rows[0] if rows else None
        if got and got["shortened"]:
            why = TX.tr("the item leaves no more room for it") if got.get("edge") else TX.tr("the clips have no more handle for it")
            self.ctx.tip(TX.tr("Held at {length}: {why}", length=TR.length_label(got["before"] + got["after"], self.rate), why=why), self.canvas)

    def split_at(self, track_id, item_id, at):
        """Ctrl+click: split the item clicked, and its linked pieces on selected tracks, at
        the frame edge nearest the click, as one undo step."""
        at = round(at / self.frame_flicks()) * FLICKS * self.rate[1] // self.rate[0]
        track = next((t for t in self.tracks if t["id"] == track_id), None)
        it = next((i for i in track["items"] if i["id"] == item_id), None) if track else None
        if it is None:
            return
        if not it["start"] < at < it["start"] + it["dur"]:
            self.ctx.say(TX.tr("That is the item's edge already: nothing to split"))
            return
        pieces = {i["id"] for i in self.with_linked(track, it)}
        tracks = [t["id"] for t in self.tracks if any(i["id"] in pieces for i in t["items"])]
        try:
            self.ctx.engine.add_edit(tracks, at, label=TX.tr("Add edit"))
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(TX.tr("add edit: {problem}", problem=ex))

    def through_points(self):
        """The chosen edit points that are through edits: (track, at)."""
        out = set()
        for track_id, at, _side in self.points:
            t = next((t for t in self.tracks if t["id"] == track_id), None)
            if t and any(i["start"] == at and i.get("through") for i in t["items"]):
                out.add((track_id, at))
        return out

    @registry.panel_action("timeline.remove_transition", "Remove the chosen transition, or join the chosen through edits")
    def remove_transition(self):
        """Take the transition chosen on its band off its cut, as one undo step; or, with
        through edits chosen (the dotted ones Add Edit leaves), join each back into one
        item. Keyframes chosen in a drawer go first."""
        if self.key_chosen and self.delete_keyframes():
            return
        if self.paint_chosen and self.remove_strokes():
            return
        joins = self.through_points()
        if joins and self.chosen_transition is None:
            self.ctx.engine.join_edit(points=sorted(joins), label=TX.tr("Join edit"))
            self.points = set()
            return
        if self.chosen_transition is None:
            self.ctx.say(TX.tr("Choose a transition by clicking its band, to remove it"))
            return
        track, item, edge = self.chosen_transition
        r = next((r for r in self.transitions.get(track, []) if r["item"] == item and r.get("edge", "") == edge), None)
        if r is None:
            return
        self.ctx.engine.set_transition([track], self.cut_flicks(r), remove=True, label=TX.tr("Remove transition"))
        self.chosen_transition = None

    @registry.panel_action("timeline.delete_chosen", "Delete what is chosen (clips are lifted)")
    def delete_chosen(self):
        """What is chosen, removed as one undo step: keyframes or strokes chosen in a
        drawer first; else the transition chosen on its band, or the chosen through edits
        joined; else the chosen clips lifted, each leaving its hole (nothing closes up,
        and the clips stay in their bins)."""
        if self.key_chosen or self.paint_chosen or self.chosen_transition is not None or self.through_points():
            return self.remove_transition()
        if self.chosen_items() and not getattr(self, "clip_view", 0):
            return self.remove_chosen(False)
        self.ctx.say(TX.tr("Choose clips, a transition, keyframes or strokes to delete"))

    def chosen_items(self):
        return [it for t in self.tracks for it in t["items"] if it["id"] in self.selected]

    def set_off(self, off, on, label):
        """Turn items `off` off and `on` on, as one undo step."""
        sets = [(it["id"], OFF, True) for it in off if it.get("props", {}).get(OFF) is not True]
        sets += [(it["id"], OFF, None) for it in on if it.get("props", {}).get(OFF) is True]
        try:
            if sets:
                self.ctx.engine.set_properties(sets, label)
        except Exception as err:  # noqa: BLE001
            self.ctx.say(f"{label}: {err}")

    @registry.panel_action("timeline.mark_in_here", "Mark in here (the frame clicked on the ruler, else the playhead)")
    def mark_in_here(self, at=None):
        """Mark in at a frame of the sequence (flicks; else the playhead's)."""
        if self.sequence:
            self.ctx.engine.set_marks(self.sequence, mark_in=round(self.playhead_flicks()) if at is None else int(at))

    @registry.panel_action("timeline.mark_out_here", "Mark out here (the frame clicked on the ruler, else the playhead)")
    def mark_out_here(self, at=None):
        """Mark out after a frame of the sequence (flicks; else the playhead's), so the
        frame is in."""
        if self.sequence:
            self.ctx.engine.set_marks(self.sequence, mark_out=(round(self.playhead_flicks()) if at is None else int(at)) + round(self.frame_flicks()))

    def remove_chosen(self, close):
        """Lift (close=False) or extract the chosen pieces, as Avid's Z and X do with
        segments chosen: each one's range out of its track, one undo step."""
        items = [it["id"] for it in self.chosen_items()]
        if not items:
            return
        e = self.ctx.engine
        if close:
            e.cut(items=items, label=TX.tr("Extract"))
        else:
            e.lift(items=items, label=TX.tr("Lift"))
        self.select([])

    @registry.panel_action("timeline.off_on", "Turn the chosen clips off, or on again")
    def off_on(self):
        """Off, unless every one chosen is off already: then on."""
        items = self.chosen_items()
        if not items:
            self.ctx.say(TX.tr("Choose the clips to turn off"))
            return
        if all(it.get("props", {}).get(OFF) is True for it in items):
            self.set_off([], items, TX.trn("Turn on {n} piece", "Turn on {n} pieces", len(items)))
        else:
            self.set_off(items, [], TX.trn("Turn off {n} piece", "Turn off {n} pieces", len(items)))

    @registry.panel_action("timeline.only_this", "Only this one: the chosen clip on, what overlaps it on the other selected tracks off")
    def only_this(self):
        """The chosen pieces on, and every piece overlapping them on the other tracks of the
        same kind whose selectors are on turned off: one line reading of a stack heard."""
        items = self.chosen_items()
        if not items:
            self.ctx.say(TX.tr("Choose the clip to hear alone"))
            return
        mine = {it["id"] for it in items}
        kind_of = {it["id"]: t["kind"] for t in self.tracks for it in t["items"]}
        track_of = {it["id"]: t["id"] for t in self.tracks for it in t["items"]}
        off = []
        for t in self.tracks:
            if t["id"] in self.tracks_off:
                continue
            for o in t["items"]:
                if o["id"] in mine:
                    continue
                if any(kind_of[it["id"]] == t["kind"] and track_of[it["id"]] != t["id"] and o["start"] < it["start"] + it["dur"] and it["start"] < o["start"] + o["dur"]
                       for it in items):
                    off.append(o)
        self.set_off(off, items, TX.tr("Only this one"))

    @registry.panel_action("timeline.let_go", "Drop the edit being dragged, or let go of what is chosen")
    def let_go(self):
        """While dragging, drop the move or trim (or keyframes, or a Bezier handle) and
        put everything back as it was. Otherwise, let go of the chosen items and edit
        points, stop the trim loop, and go back to the Arrow tool."""
        if self.play_trimming is not None:
            self.stop_play_trim(keep=False)
            return
        if self.trim_typed:
            self.trim_typed = ""
            self.ctx.say(TX.tr("Trim by number dropped"))
            return
        h = self.canvas.held
        if h and h[0] in ("keys", "handle"):
            self.canvas.held = None
            if h[0] == "keys" and h[4] is not None:
                self.end_key_drag(*h[4], keep=False)
            elif h[0] == "handle" and h[4] is not None:
                self.end_handle_drag(h[4], keep=False)
            self.canvas.update()
        elif self.drag is not None:
            self.cancel_move()
            self.canvas.held = None
        else:
            self.select([])
            if self.tool() != "arrow":
                self.set_tool("arrow")
