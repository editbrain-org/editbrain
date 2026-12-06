"""A window held at its size in the display's own pixels.

Qt tells the window manager a window's smallest and largest size in its own pixels
times the interface size, rounded: at 150% a window 2068 pixels high is 1378.67 of Qt's,
held at 1379, and told 2069. The window manager made it 2069 each time play started,
and the display stalled the monitors' pictures 5 to 9 refreshes while it caught up.
So Qt is given the nearest of its sizes either side of the real one (1378 and 1379,
2067 and 2069 told, which the real size is within: nothing moves), and then what it
told is put right: smallest and largest both the real size, read from the display.
Corrected alone, the window manager sometimes acted on Qt's first. Only on X (where
the engine's pictures are); elsewhere Qt's own size held is all."""

import ctypes
import ctypes.util
import math

from PySide6 import QtGui

WM_NORMAL_HINTS = 40  # predefined atoms
WM_SIZE_HINTS = 41
P_MIN_SIZE, P_MAX_SIZE = 1 << 4, 1 << 5
FIELDS = 18  # the hints are 18 numbers: flags, x, y, w, h, min w, h, max w, h, ...


class _Cookie(ctypes.Structure):
    _fields_ = [("sequence", ctypes.c_uint)]


class _Geometry(ctypes.Structure):
    _fields_ = [("response_type", ctypes.c_uint8), ("depth", ctypes.c_uint8), ("sequence", ctypes.c_uint16),
                ("length", ctypes.c_uint32), ("root", ctypes.c_uint32), ("x", ctypes.c_int16), ("y", ctypes.c_int16),
                ("width", ctypes.c_uint16), ("height", ctypes.c_uint16), ("border_width", ctypes.c_uint16)]


_xcb = None


def _lib():
    global _xcb
    if _xcb is None:
        name = ctypes.util.find_library("xcb")
        x = ctypes.CDLL(name) if name else False
        if x:
            vp, u8, u32 = ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32
            for f, args, res in [
                ("xcb_get_geometry", [vp, u32], _Cookie),
                ("xcb_get_geometry_reply", [vp, _Cookie, vp], ctypes.POINTER(_Geometry)),
                ("xcb_get_property", [vp, u8, u32, u32, u32, u32, u32], _Cookie),
                ("xcb_get_property_reply", [vp, _Cookie, vp], vp),
                ("xcb_get_property_value", [vp], vp),
                ("xcb_get_property_value_length", [vp], ctypes.c_int),
                ("xcb_change_property", [vp, u8, u32, u32, u32, u8, u32, vp], _Cookie),
                ("xcb_flush", [vp], ctypes.c_int),
            ]:
                getattr(x, f).argtypes, getattr(x, f).restype = args, res
        _xcb = x
    return _xcb


def _connection():
    app = QtGui.QGuiApplication.instance()
    if app is None or app.platformName() != "xcb":
        return None
    native = app.nativeInterface()
    return native.connection() if native is not None and hasattr(native, "connection") else None


def _told(n, scale):
    """What Qt tells the window manager for n of its pixels: rounded, halves up."""
    return math.floor(n * scale + 0.5)


def _either_side(real, scale):
    """The nearest of Qt's sizes told at or under the real size, and at or over it."""
    low = math.floor(real / scale) + 1
    while _told(low, scale) > real:
        low -= 1
    high = max(math.ceil(real / scale) - 1, 0)
    while _told(high, scale) < real:
        high += 1
    return low, high


def _free(p):
    libc = ctypes.CDLL(None)
    libc.free.argtypes = [ctypes.c_void_p]
    libc.free(p)


def real_size(widget):
    """A native widget's size in the display's own pixels, as the display has it (what
    the engine presents a monitor's picture at), or None off X."""
    x, conn = _lib(), _connection()
    win = int(widget.internalWinId() or 0)
    if not x or not conn or not win:
        return None
    conn = ctypes.c_void_p(int(conn))
    g = x.xcb_get_geometry_reply(conn, x.xcb_get_geometry(conn, win), None)
    if not g:
        return None
    size = (g.contents.width, g.contents.height)
    _free(ctypes.cast(g, ctypes.c_void_p))
    return size


def hold(window):
    """Hold the window at its size: the window manager told its smallest and largest are
    its real size now. Its sizes before are the caller's to put back."""
    real = real_size(window)
    if real is None:
        window.setFixedSize(window.size())
        return
    x, conn, win = _lib(), ctypes.c_void_p(int(_connection())), int(window.internalWinId())
    w, h = real
    scale = window.devicePixelRatioF()
    (w0, w1), (h0, h1) = _either_side(w, scale), _either_side(h, scale)
    window.setMinimumSize(w0, h0)
    window.setMaximumSize(w1, h1)
    r = x.xcb_get_property_reply(conn, x.xcb_get_property(conn, 0, win, WM_NORMAL_HINTS, WM_SIZE_HINTS, 0, FIELDS), None)
    hints = (ctypes.c_uint32 * FIELDS)()
    if r:
        n = min(x.xcb_get_property_value_length(r), ctypes.sizeof(hints))
        ctypes.memmove(hints, x.xcb_get_property_value(r), n)
        _free(r)
    hints[0] |= P_MIN_SIZE | P_MAX_SIZE
    hints[5:9] = [w, h, w, h]
    x.xcb_change_property(conn, 0, win, WM_NORMAL_HINTS, WM_SIZE_HINTS, 32, FIELDS, hints)
    x.xcb_flush(conn)
