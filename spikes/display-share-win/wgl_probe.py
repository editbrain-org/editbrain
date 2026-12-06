r"""Route A's main risk (docs/shared-display.md, Windows): which GPU an OpenGL context made in
the shell's own process (the venv's python.exe, through Qt, as a monitor's would be) lands on,
and whether it has the interop extensions. Offscreen: no window is shown.

    .venv\Scripts\python.exe spikes\display-share-win\wgl_probe.py
"""

import ctypes
import os
import sys

os.environ.setdefault("QT_OPENGL", "desktop")  # WGL, not ANGLE or software
from PySide6 import QtGui  # noqa: E402

app = QtGui.QGuiApplication(sys.argv)
surface = QtGui.QOffscreenSurface()
surface.create()
ctx = QtGui.QOpenGLContext()
if not ctx.create() or not ctx.makeCurrent(surface):
    sys.exit("no OpenGL context")
gl = ctypes.WinDLL("opengl32")
gl.glGetString.restype = ctypes.c_char_p
GL_VENDOR, GL_RENDERER, GL_VERSION = 0x1F00, 0x1F01, 0x1F02
print("vendor:  ", gl.glGetString(GL_VENDOR).decode())
print("renderer:", gl.glGetString(GL_RENDERER).decode())
print("version: ", gl.glGetString(GL_VERSION).decode())
exts = {bytes(e).decode() for e in ctx.extensions()}
for e in ("GL_EXT_memory_object", "GL_EXT_memory_object_win32", "GL_EXT_semaphore", "GL_EXT_semaphore_win32", "GL_EXT_win32_keyed_mutex", "GL_NV_draw_vulkan_image"):
    print(f"{e:30} {'yes' if e in exts else 'no'}")
get = ctx.getProcAddress(b"glGetUnsignedBytevEXT")
if get:
    f = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.POINTER(ctypes.c_ubyte))(int(get))
    luid = (ctypes.c_ubyte * 8)()
    f(0x9599, luid)  # GL_DEVICE_LUID_EXT
    print("LUID:    ", bytes(luid).hex())
else:
    print("LUID:     (no glGetUnsignedBytevEXT)")
