"""Qt widgets the engine's picture is shown in, two ways (EDITBRAIN_DISPLAY):

- "shared": the engine composites into images it shares with this process, and a
  viewer of this process's own (the Rust library editbrain_viewer, a thread per
  monitor) draws each into the widget's native window with GL at the screen's refresh
  (D3D11 on Windows; on macOS the images are IOSurfaces, shown as the contents of a
  layer in the widget's NSView, docs/shared-display.md). The engine makes no swapchain
  (docs/shared-display.md).
- "window": the engine draws into the widget's native window itself, with a swapchain
  of its own, paced to the vsync of the screen it is on. Not on macOS, where one process
  can't present into another's window: there a monitor is shared or not shown.

Either way Qt only gives the window and keeps out of its way."""

import atexit
import ctypes
import json
import os
import sys

from PySide6 import QtCore, QtWidgets

from editbrain import runtime
from editbrain import text as TX

_LIB = None
# The viewers open in this process. Each is a thread drawing through the GPU's driver;
# one still drawing while the process ends crashes in the driver as it unloads, so those
# left open are closed as Python exits, before the driver's own exit handlers.
_OPEN = set()
_MAC = sys.platform == "darwin"
_VIEWER_SOCKET = [""]  # the viewer socket a monitor here last attached through (macOS: where a scope asks)


def _close_viewers():
    while _OPEN:
        viewer_lib().eb_viewer_close(_OPEN.pop())


atexit.register(_close_viewers)


def display_mode():
    """How monitors are shown: "shared" (the default, on Windows too) or "window"
    (EDITBRAIN_DISPLAY), as the engine has it."""
    return "window" if os.environ.get("EDITBRAIN_DISPLAY") == "window" else "shared"


def viewer_lib():
    """The viewer library (crates/viewer), loaded once: EDITBRAIN_VIEWER_LIB, else the
    one beside this copy's engine (runtime.programs)."""
    global _LIB
    if _LIB is None:
        name = "editbrain_viewer.dll" if os.name == "nt" else "libeditbrain_viewer.dylib" if _MAC else "libeditbrain_viewer.so"
        path = os.environ.get("EDITBRAIN_VIEWER_LIB") or os.path.join(runtime.programs(), name)
        lib = ctypes.CDLL(os.path.normpath(path))
        lib.eb_viewer_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_uint32]
        lib.eb_viewer_open.restype = ctypes.c_void_p
        lib.eb_viewer_status.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.eb_viewer_status.restype = ctypes.c_int
        lib.eb_viewer_close.argtypes = [ctypes.c_void_p]
        lib.eb_viewer_close.restype = None
        if _MAC:  # given the widget's NSView, not a window id
            lib.eb_viewer_open_view.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p]
            lib.eb_viewer_open_view.restype = ctypes.c_void_p
            lib.eb_viewer_window.argtypes = [ctypes.c_void_p]
            lib.eb_viewer_window.restype = ctypes.c_uint32
        _LIB = lib
    return _LIB


class Monitor(QtWidgets.QWidget):
    """A native window for the engine's picture. Call `attach(engine, "record")` once it
    is shown; resize it like any widget and the engine follows. Closing its window
    lets the engine go first: a window destroyed under the engine's swapchain costs
    the engine its GPU device, which it then makes again (status render.device_resets)."""

    # macOS: why its viewer failed after starting, for the panel to say (there is no
    # presenting by the engine to fall back on).
    said = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        # A window of its own that Qt never paints, so the engine's frames stay.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_PaintOnScreen)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAutoFillBackground(False)

    def paintEngine(self):
        return None

    def paintEvent(self, event):
        pass

    def window_id(self):
        if _MAC:
            return self._scope_id()
        return int(self.winId())

    def _scope_id(self):
        """macOS: what stands for this widget's window in SetScopes. The engine can't put a
        scope into another process's view, so a viewer of this process's own shows it (the
        viewer library, as a monitor's; its role a scope's), and the id that viewer says
        hello with names it. Opened when first asked for; let go with detach(). It asks at
        the viewer socket a monitor here last attached through, else the default engine's."""
        v = getattr(self, "_viewer", None)
        if not v:
            path = _VIEWER_SOCKET[0]
            if not path:
                from editbrain import runtime
                path = runtime.default_socket() + ".viewer"  # (frameshare::viewer_socket)
            v = viewer_lib().eb_viewer_open_view(path.encode(), 2, ctypes.c_void_p(int(self.winId())))
            if not v:
                raise RuntimeError(TX.tr("the scope's viewer could not start"))
            self._viewer = v
            _OPEN.add(v)
        return viewer_lib().eb_viewer_window(v)

    def attach(self, engine, monitor=None):
        """Show `monitor`'s picture here ("source", "record", or the active one)."""
        # The engine draws into X11 windows (or on Windows HWNDs): on a Wayland desktop Qt
        # has to be on XWayland (QT_QPA_PLATFORM=xcb, before the QApplication is made), or
        # the engine is given a window id it cannot find and the picture never comes.
        platform = QtWidgets.QApplication.platformName()
        if _MAC:
            if platform != "cocoa":
                raise RuntimeError(f"the engine's picture is shown in Cocoa views on macOS, and Qt is on {platform!r}")  # not text
            if display_mode() == "window":
                raise RuntimeError("EDITBRAIN_DISPLAY=window is not built on macOS: one process can't present into another's window there")  # not text
            self.detach()
            self._engine, self._monitor = engine, monitor
            v = self._open_viewer(engine, monitor)
            self._viewer = v
            _OPEN.add(v)
            self._watch_viewer(0)
            self.window().installEventFilter(self)
            return
        if platform not in ("xcb", "windows"):
            raise RuntimeError(f"the engine draws into X11 windows, and Qt is on {platform!r}: run on XWayland (QT_QPA_PLATFORM=xcb)")  # not text
        self.detach()
        self._engine, self._monitor = engine, monitor
        try:
            v = self._open_viewer(engine, monitor) if display_mode() == "shared" else None
        except Exception as ex:  # noqa: BLE001  (any viewer trouble: the engine presents instead)
            print(f"editbrain: no viewer for the monitor ({ex!r}); the engine presents into it itself", flush=True)
            v = None
        if v:
            self._viewer = v
            _OPEN.add(v)
            self._watch_viewer(0)
        else:
            engine.show_in(self.window_id(), monitor)
        self.window().installEventFilter(self)

    def _open_viewer(self, engine, monitor):
        """This window's viewer of `monitor` (shared images), or None, said why, to have the
        engine present into it itself: an engine from before shared display (no viewer
        socket, or a generated API from before it: the field missing), or no viewer library
        built."""
        from editbrain.v1 import control_pb2 as ctl
        st = engine.status()
        path = getattr(st.viewer, "viewer_socket", "")
        if not path:
            if _MAC:
                raise RuntimeError(TX.tr("the engine has no viewer socket, and on macOS it can't present into the monitor itself"))
            print("editbrain: the engine has no viewer socket; it presents into the monitor itself", flush=True)
            return None
        try:
            lib = viewer_lib()
        except OSError as ex:
            if _MAC:
                raise RuntimeError(TX.tr("no viewer library ({problem})", problem=ex)) from ex
            print(f"editbrain: no viewer library ({ex}); the engine presents into the monitor itself", flush=True)
            return None
        _VIEWER_SOCKET[0] = path
        role = monitor or next((("source" if m.monitor == ctl.SOURCE else "record") for m in st.monitors if m.active), "record")
        if _MAC:
            v = lib.eb_viewer_open_view(path.encode(), 1 if role == "source" else 0, ctypes.c_void_p(int(self.winId())))
            if not v:
                raise RuntimeError(TX.tr("the viewer could not start for the monitor's view"))
            return v
        v = lib.eb_viewer_open(path.encode(), 1 if role == "source" else 0, self.window_id())
        if not v:
            raise RuntimeError(TX.tr("the viewer could not start for window {window}", window=f"{self.window_id():#x}"))
        return v

    def _watch_viewer(self, tries):
        """A viewer that fails before drawing anything (the shell's GL on another GPU than
        the engine's, no GL_EXT_memory_object_fd, a remote display): the engine presents
        into the window itself instead. Looked at every 50 ms for 3 s, off Qt's events."""
        st = self.viewer_status()
        if st is None:
            return
        if st["state"] == "failed" and _MAC:
            self.detach()
            self.said.emit(TX.tr("its viewer failed: {problem}", problem=st['error']))
            return
        if st["state"] == "failed" and st["frames"] == 0:
            engine, monitor = self._engine, self._monitor
            print(f"editbrain: the monitor's viewer failed ({st['error']}); the engine presents into it itself", flush=True)
            self.detach()
            self._engine, self._monitor = engine, monitor
            try:
                engine.show_in(self.window_id(), monitor)
            except Exception as ex:  # noqa: BLE001  (a QTimer's call: not to raise through Qt)
                print(f"editbrain: nor could the engine present into it ({ex})", flush=True)
            return
        if st["frames"] == 0 and tries < 60:
            QtCore.QTimer.singleShot(50, lambda: self._watch_viewer(tries + 1))

    def viewer_status(self):
        """The shared viewer's own account (frames drawn, its state, an error), or None."""
        v = getattr(self, "_viewer", None)
        if not v:
            return None
        buf = ctypes.create_string_buffer(4096)
        n = viewer_lib().eb_viewer_status(v, buf, len(buf))
        try:
            return json.loads(buf.raw[:n].decode())
        except ValueError:
            return None

    def detach(self, window_stays=False):
        """Have the engine let go of this window; it answers once it has, or at once
        with window_stays, when the window is only hidden (not closed or destroyed).
        A shared viewer is closed (its thread ended) before this returns."""
        v = getattr(self, "_viewer", None)
        if v:
            self._viewer = None
            self._engine = None
            if v in _OPEN:  # not one closed already as Python exits
                _OPEN.discard(v)
                viewer_lib().eb_viewer_close(v)
            return
        engine = getattr(self, "_engine", None)
        if engine is not None:
            self._engine = None
            try:
                engine.show_in(0, self._monitor, window_stays=window_stays)
            except Exception:  # noqa: BLE001
                # Called from Qt's own events (hide, close, deletion): an engine that
                # has gone, or is slow to answer, must not raise through them.
                pass

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Type.Close:
            self.detach()
        return False

    def hideEvent(self, event):
        # Hidden (itself or with an ancestor), the engine lets go first: what hides it
        # may be about to destroy it, and a widget deleted, or whose parent is deleted,
        # is told nothing beforehand (so a panel hides its contents before deleting
        # them). Shown again, the panel attaches again.
        self.detach()
        super().hideEvent(event)

    def event(self, event):
        if event.type() == QtCore.QEvent.Type.DeferredDelete:
            self.detach()
        return super().event(event)
