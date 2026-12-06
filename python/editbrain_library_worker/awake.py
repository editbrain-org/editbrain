"""macOS: the worker kept out of App Nap while it works. Minimized to the tray, its window
shows nothing and it plays no sound, so macOS may nap it: its threads in the background
band, its timers late and its reads and writes throttled, and a night's work paced by them
goes slower. An activity held from Start until the work ends (user initiated, the Mac still
free to sleep when idle) keeps it from that; the engine it drives holds one of its own for
its life (platform::process::never_napped). Elsewhere nothing: only macOS naps processes so."""

import ctypes
import sys

# NSActivityUserInitiatedAllowingIdleSystemSleep: NSActivityUserInitiated (0x00FFFFFF)
# without NSActivityIdleSystemSleepDisabled (1 << 20).
USER_INITIATED_ALLOWING_IDLE_SYSTEM_SLEEP = 0x00FFFFFF & ~(1 << 20)


def _objc():
    ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    return objc


def _send(objc, obj, selector, restype, argtypes=(), *args):
    send = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(("objc_msgSend", objc))
    return send(obj, objc.sel_registerName(selector), *args)


class Activity:
    """Held from begin() to end(); either again does nothing. Off macOS, nothing at all."""

    def __init__(self, reason):
        self.reason = reason
        self.token = None

    def begin(self):
        if sys.platform != "darwin" or self.token is not None:
            return
        try:
            objc = _objc()
            info = _send(objc, objc.objc_getClass(b"NSProcessInfo"), b"processInfo", ctypes.c_void_p)
            why = _send(objc, objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", ctypes.c_void_p, (ctypes.c_char_p,), self.reason.encode())
            token = _send(objc, info, b"beginActivityWithOptions:reason:", ctypes.c_void_p, (ctypes.c_uint64, ctypes.c_void_p),
                          USER_INITIATED_ALLOWING_IDLE_SYSTEM_SLEEP, why)
            if token:
                self.token = _send(objc, token, b"retain", ctypes.c_void_p)
        except (OSError, AttributeError):  # no Foundation (not macOS after all): nothing held
            self.token = None

    def end(self):
        if self.token is None:
            return
        objc = _objc()
        info = _send(objc, objc.objc_getClass(b"NSProcessInfo"), b"processInfo", ctypes.c_void_p)
        _send(objc, info, b"endActivity:", None, (ctypes.c_void_p,), self.token)
        _send(objc, self.token, b"release", None)
        self.token = None

    @property
    def held(self):
        return self.token is not None
