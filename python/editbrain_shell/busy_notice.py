"""The busy notice (anything that takes seconds needs a hint of what it is doing): while
the shell doesn't answer for a moment (opening a project, a long engine call, anything),
a small card over its main window, a brain with an arc turning round it and what it is
doing ("Opening Reel 1…", else "Working…"); gone as soon as it answers again.

It is drawn by a small process of its own, started with the shell: a window of the shell
can't be drawn while the shell is stuck, which is when it is wanted. The shell's watchdog
(watchdog.py) sees it stuck and tells it, a line of JSON at a time on its input:
{"show": text, "x", "y" (the center, in the shell's screen points), "colours", "font",
"sizes"} or {"hide": true}. It is an unmanaged window (as a menu or a tooltip is): never
tiled, never focused, where it is put. It goes when its input closes (the shell gone).

The same process draws the splash while editbrain starts (a start with nothing on the
screen, then windows half drawn, looks broken): started first thing (`begin`, from
__main__, before Qt is up in the shell) with `--first "Starting editbrain…"`, the splash
shows at once in the middle of the screen: the mark, the name and version, what is being
done now and a bar of how far the start has got. `say` names each stage and how far it
is (`step` of `STEPS`); it is held up (`Notice.hold`) until the windows are built, the
project is open and they have drawn (`ready`). The watchdog then uses the same process
for the small card. A message without a place or a look keeps the ones before it.

Run alone, `python -m editbrain_shell.busy_notice --try "Opening…"` shows the card for a
look, `--try-splash "Opening MyFilm…"` the splash, and `--shot <file.png>` after either
saves its picture and goes."""

import json
import math
import os
import subprocess
import sys
import threading

TURN_MS = 40


class Notice:
    """The shell's side: the helper process, told to show or hide, from any thread."""

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.shown = False
        self.hold = False  # starting: shown until the shell says it is ready, whatever the watchdog sees

    def start(self, first=None):
        """`first`: shown at once, in the middle of the screen, before anything is sent."""
        try:
            self.proc = subprocess.Popen([sys.executable, "-m", "editbrain_shell.busy_notice", *(["--first", first] if first else [])],
                                         stdin=subprocess.PIPE, text=True, env=os.environ.copy(), cwd=os.getcwd())
            self.shown = bool(first)
        except OSError:
            self.proc = None

    def send(self, msg):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                return
            try:
                self.proc.stdin.write(json.dumps(msg) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.proc = None

    def show(self, text, look):
        """`look`: where and how, as the main thread last saw it (look_of); None while
        starting, before there is a window: where and how it was shown last."""
        if look is None and not self.hold:
            return
        self.send({"show": text, **(look or {})})
        self.shown = True

    def hide(self):
        if self.shown and not self.hold:
            self.send({"hide": True})
            self.shown = False

    def stop(self):
        with self.lock:
            if self.proc is not None:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
                self.proc = None


STARTING = None  # the notice shown while editbrain starts (begin), which the watchdog then uses
# The start's stages, in order, for the splash's bar: `say(text, step=...)` names one.
STEPS = ("start", "inventory", "project", "windows")


def wanted():
    """Not in the checks (a shell on an engine of its own): it would show in their pictures."""
    return not os.environ.get("EDITBRAIN_NO_BUSY_NOTICE") and (not os.environ.get("EDITBRAIN_SOCKET") or os.environ.get("EDITBRAIN_START_NOTICE") == "1")


def begin(text=None):
    """The notice up at once, held until `ready`. From __main__, before the shell is made."""
    global STARTING
    if STARTING is not None or not wanted():
        return STARTING
    n = Notice()
    n.hold = True
    n.start(first=text or TX.tr("Starting editbrain…"))
    STARTING = n
    return n


def say(text, at=None, step=None):
    """What starting is doing now, on the splash; `at` (x, y in the shell's screen points)
    moves it there (the middle of where the main window will be, once the layout is
    read); `step` (one of STEPS) is the stage begun, for the bar."""
    n = STARTING
    if n is not None and n.hold:
        how = {"step": STEPS.index(step) + 1, "steps": len(STEPS) + 1} if step in STEPS else {}
        n.send({"show": text, "splash": True, **how, **({"x": at[0], "y": at[1]} if at else {})})
        n.shown = True


def step_aside():
    """Hidden while something of the shell's own is asked at start (which project?)."""
    n = STARTING
    if n is not None and n.hold:
        n.send({"hide": True})
        n.shown = False


def ready():
    """Started: the notice goes, and is the watchdog's from here."""
    n = STARTING
    if n is not None and n.hold:
        n.hold = False
        n.hide()


def look_of(shell):
    """Where the notice goes and how it looks, read on the main thread (the watchdog's
    heartbeat keeps it): the first window's center, the theme's colors, font and sizes."""
    if not getattr(shell, "windows", None):
        return None
    w = shell.windows[0]
    c = w.mapToGlobal(w.rect().center())
    t = shell.theme
    f = t.font("ui")
    return {
        "x": c.x(), "y": c.y(),
        "colours": {k: t.color(k).name() for k in ("raised", "line_strong", "text", "focus")},
        "font": [f.family(), f.pointSizeF()],
        "sizes": {k: t.size(k) for k in ("space_3", "space_5", "radius_l", "header_h")},
    }


def _mac_send(obj, selector, restype, *args):
    """An Objective-C message with integer arguments (macOS)."""
    import ctypes
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.sel_registerName.restype = ctypes.c_void_p
    send = objc.objc_msgSend
    send.restype = restype
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_long] * len(args)
    return send(obj, objc.sel_registerName(selector), *args)


def _cocoa():
    """Whether Qt draws through Cocoa here: only then is there an NSApplication of Qt's, and
    is a widget's winId an NSView. Under the offscreen platform (checks, tools) neither is,
    and a message sent to that id crashed the process."""
    from PySide6 import QtGui
    return QtGui.QGuiApplication.platformName() == "cocoa"


def _mac_view(widget):
    """The widget's NSView, or None: only on Cocoa, and only if the id is a view."""
    import ctypes
    if not _cocoa():
        return None
    view = ctypes.c_void_p(int(widget.winId()))
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = ctypes.c_void_p
    ns_view = objc.objc_getClass(b"NSView")
    if not view.value or not ns_view or not _mac_send(view, b"isKindOfClass:", ctypes.c_bool, ns_view):
        return None
    return view


def _mac_accessory():
    """macOS: this process is an accessory to the shell, not an application of its own. It
    has no icon in the Dock and never becomes the active application, so its notice
    showing leaves the shell in front with the keys, and the shell's Space on screen."""
    import ctypes
    if not _cocoa():
        return
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = ctypes.c_void_p
    ns_app = _mac_send(objc.objc_getClass(b"NSApplication"), b"sharedApplication", ctypes.c_void_p)
    _mac_send(ns_app, b"setActivationPolicy:", ctypes.c_bool, 1)  # NSApplicationActivationPolicyAccessory


def _mac_everywhere(widget, front=False):
    """macOS: the notice's window is in every Space and over a full-screen window (the
    shell full screen is a Space of its own, where another process's window isn't
    otherwise shown), and stays up though its process is never the active application
    (a window of Qt's hides when its application isn't). `front`: put in front, the
    process left as it is (raising it through Qt makes the process active)."""
    import ctypes
    view = _mac_view(widget)
    if view is None:
        return
    window = _mac_send(view, b"window", ctypes.c_void_p)
    if not window:
        return
    if front:
        _mac_send(window, b"orderFrontRegardless", None)
        return
    # NSWindowCollectionBehavior: CanJoinAllSpaces | Stationary | FullScreenAuxiliary
    _mac_send(window, b"setCollectionBehavior:", None, 1 | 16 | 256)
    _mac_send(window, b"setHidesOnDeactivate:", None, 0)


def main():
    # On XWayland as the shell is (its screen points are X11's), whatever the desktop says.
    if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    if sys.platform == "darwin":
        # Never a foreground application, from its first moment (see _mac_accessory).
        os.environ["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] = "1"
    from PySide6 import QtCore, QtGui, QtWidgets

    class Card(QtWidgets.QWidget):
        def __init__(self):
            flags = (QtCore.Qt.WindowType.ToolTip | QtCore.Qt.WindowType.FramelessWindowHint | QtCore.Qt.WindowType.WindowStaysOnTopHint
                     | QtCore.Qt.WindowType.X11BypassWindowManagerHint | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
            super().__init__(None, flags)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.text, self.look, self.angle = "", None, 0.0
            self.timer = QtCore.QTimer(self, interval=TURN_MS)
            self.timer.timeout.connect(self.turn)

        def turn(self):
            self.angle = (self.angle + 9.0) % 360.0
            self.update()

        def show_as(self, text, look):
            # A message without a place or a look keeps those before it (the first: the
            # built-in theme, the middle of the first screen).
            self.text, self.look = text, merged(self.look or default_look(), look)
            look = self.look
            s = look["sizes"]
            fam, pt = look["font"]
            f = QtGui.QFont(fam)
            if pt > 0:
                f.setPointSizeF(pt * 1.15)
            self.setFont(f)
            icon = s["header_h"] * 2
            pad = s["space_5"]
            # Measured as it is drawn (the window's own font, on its screen), room to spare.
            w = pad * 4 + icon + self.fontMetrics().boundingRect(text).width()
            h = pad * 2 + icon
            self.resize(w, h)
            self.move(int(look["x"] - w / 2), int(look["y"] - h / 2))
            if sys.platform == "darwin":
                _mac_everywhere(self)
            self.show()
            if sys.platform == "darwin":
                _mac_everywhere(self, front=True)
            else:
                self.raise_()
            self.timer.start()

        def hide_now(self):
            self.timer.stop()
            self.hide()

        def paintEvent(self, _e):
            if not self.look:
                return
            c, s = self.look["colours"], self.look["sizes"]
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
            p.setPen(QtGui.QPen(QtGui.QColor(c["line_strong"]), 1))
            p.setBrush(QtGui.QColor(c["raised"]))
            p.drawRoundedRect(r, s["radius_l"], s["radius_l"])
            pad, icon = s["space_5"], s["header_h"] * 2
            box = QtCore.QRectF(pad, (self.height() - icon) / 2, icon, icon)
            brain(p, box.adjusted(icon * 0.2, icon * 0.2, -icon * 0.2, -icon * 0.2), QtGui.QColor(c["text"]))
            # The arc turning round it.
            pen = QtGui.QPen(QtGui.QColor(c["focus"]), max(2.0, icon / 16))
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            ring = box.adjusted(pen.widthF(), pen.widthF(), -pen.widthF(), -pen.widthF())
            p.drawArc(ring, int(-self.angle * 16), 100 * 16)
            p.drawArc(ring, int((180 - self.angle) * 16), 100 * 16)
            p.setPen(QtGui.QColor(c["text"]))
            p.setFont(self.font())
            tr = QtCore.QRectF(pad * 2 + icon, 0, self.width() - pad * 2 - icon, self.height())
            p.drawText(tr, int(QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft), self.text)
            p.end()

    class Splash(QtWidgets.QWidget):
        """While editbrain starts: the mark, the name and its version, what is being done
        and a bar of how far the start has got, on a card in the theme's own colors."""

        W, H = 520, 260

        def __init__(self):
            flags = (QtCore.Qt.WindowType.SplashScreen | QtCore.Qt.WindowType.FramelessWindowHint | QtCore.Qt.WindowType.WindowStaysOnTopHint
                     | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
            super().__init__(None, flags)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.text, self.look = "", None
            self.want, self.at, self.sweep = 0.0, 0.0, 0.0  # the bar: where it is going, where it is, the light along it
            self.timer = QtCore.QTimer(self, interval=16)
            self.timer.timeout.connect(self.turn)

        def turn(self):
            # The bar eases to where the start has got, and creeps on a little while a
            # stage lasts, so it is never seen standing still.
            self.at += (self.want - self.at) * 0.12
            if self.want < 0.97:
                self.want += (1.0 - self.want) * 0.0006
            self.sweep = (self.sweep + 0.012) % 1.4
            self.update()

        def show_as(self, text, look):
            self.text = text
            self.look = merged(self.look or default_look(), look)
            if look.get("steps"):
                self.want = max(self.want, min(1.0, look.get("step", 0) / look["steps"]))
            self.resize(self.W, self.H)
            self.move(int(self.look["x"] - self.W / 2), int(self.look["y"] - self.H / 2))
            if sys.platform == "darwin":
                _mac_everywhere(self)
            self.show()
            if sys.platform == "darwin":
                _mac_everywhere(self, front=True)
            else:
                self.raise_()
            self.timer.start()

        def hide_now(self):
            self.timer.stop()
            self.hide()

        def paintEvent(self, _e):
            if not self.look:
                return
            c, s = self.look["colours"], self.look["sizes"]
            fam, pt = self.look["font"]
            pt = pt if pt > 0 else 10.0
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            card = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
            shape = QtGui.QPainterPath()
            shape.addRoundedRect(card, s["radius_l"], s["radius_l"])
            p.fillPath(shape, QtGui.QColor(c["surface"]))
            pad = s["space_5"] * 2
            # The mark and the name, a little above the middle.
            mark = 68.0
            name_f = QtGui.QFont(fam)
            name_f.setPointSizeF(pt * 2.9)
            name_f.setWeight(QtGui.QFont.Weight.DemiBold)
            name_f.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, 98)
            fm = QtGui.QFontMetricsF(name_f)
            gap = s["space_5"]
            total = mark + gap + fm.horizontalAdvance("editbrain")
            x0 = (self.width() - total) / 2
            y0 = self.height() * 0.40 - mark / 2
            brain(p, QtCore.QRectF(x0, y0, mark, mark), QtGui.QColor(c["text"]))
            p.setFont(name_f)
            p.setPen(QtGui.QColor(c["text_bright"]))
            name_r = QtCore.QRectF(x0 + mark + gap, y0 - 6, fm.horizontalAdvance("editbrain") + 4, mark * 0.74)
            p.drawText(name_r, int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignBottom), "editbrain")
            small = QtGui.QFont(fam)
            small.setPointSizeF(pt * 0.95)
            p.setFont(small)
            p.setPen(QtGui.QColor(c["text_dim"]))
            p.drawText(QtCore.QRectF(name_r.x() + 2, name_r.bottom() + 2, name_r.width(), 20), int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop), self.look.get("version", ""))
            # What is being done, over the bar along the card's foot.
            line_f = QtGui.QFont(fam)
            line_f.setPointSizeF(pt)
            p.setFont(line_f)
            p.setPen(QtGui.QColor(c["text"]))
            tr = QtCore.QRectF(pad, self.height() - pad - 30, self.width() - pad * 2, 20)
            p.drawText(tr, int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter),
                       QtGui.QFontMetricsF(line_f).elidedText(self.text, QtCore.Qt.TextElideMode.ElideMiddle, tr.width()))
            bar = QtCore.QRectF(pad, self.height() - pad - 4, self.width() - pad * 2, 3)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(c["line_strong"]))
            p.drawRoundedRect(bar, 1.5, 1.5)
            done = QtCore.QRectF(bar.x(), bar.y(), bar.width() * max(0.02, min(1.0, self.at)), bar.height())
            p.setBrush(QtGui.QColor(c["text_bright"]))
            p.drawRoundedRect(done, 1.5, 1.5)
            # A light passing along what is done: it is working, not stuck.
            glow = QtGui.QLinearGradient(done.x() + done.width() * (self.sweep - 0.4), 0, done.x() + done.width() * self.sweep, 0)
            hi = QtGui.QColor(c["focus"])
            clear = QtGui.QColor(hi)
            clear.setAlpha(0)
            glow.setColorAt(0.0, clear)
            glow.setColorAt(0.5, hi)
            glow.setColorAt(1.0, clear)
            p.setBrush(glow)
            p.drawRoundedRect(done, 1.5, 1.5)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.setPen(QtGui.QPen(QtGui.QColor(c["line_strong"]), 1))
            p.drawPath(shape)
            p.end()

    def merged(was, look):
        """`was` with what `look` says laid over it: its colors and sizes one by one, so a
        look that names a few keeps the rest."""
        out = dict(was)
        for k, v in look.items():
            if k in ("show", "splash", "step", "steps"):
                continue
            out[k] = {**was.get(k, {}), **v} if isinstance(v, dict) else v
        return out

    def brain(p, r, colour):
        """A brain seen from the side: two lobes' outline, the fold between them and a
        few folds in each, drawn in lines."""
        pen = QtGui.QPen(colour, max(1.5, r.width() / 18))
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        x, y, w, h = r.x(), r.y(), r.width(), r.height()
        out = QtGui.QPainterPath()
        # Bumps round the top, a flatter base, the stem below.
        bumps = [(0.10, 0.62), (0.05, 0.40), (0.18, 0.18), (0.38, 0.06), (0.62, 0.06), (0.82, 0.18), (0.95, 0.40), (0.90, 0.62)]
        out.moveTo(x + w * 0.22, y + h * 0.80)
        for i, (bx, by) in enumerate(bumps):
            nx, ny = bumps[i + 1] if i + 1 < len(bumps) else (0.78, 0.80)
            mx, my = (bx + nx) / 2, (by + ny) / 2
            # Each bump bulging out from the center.
            ox, oy = mx - 0.5, my - 0.45
            d = math.hypot(ox, oy) or 1
            out.quadTo(x + w * (bx + ox / d * 0.06), y + h * (by + oy / d * 0.06), x + w * mx, y + h * my)
        out.lineTo(x + w * 0.78, y + h * 0.80)
        out.quadTo(x + w * 0.5, y + h * 0.88, x + w * 0.22, y + h * 0.80)
        p.drawPath(out)
        folds = QtGui.QPainterPath()
        folds.moveTo(x + w * 0.5, y + h * 0.10)
        folds.cubicTo(x + w * 0.42, y + h * 0.35, x + w * 0.58, y + h * 0.55, x + w * 0.5, y + h * 0.84)
        for (ax, ay, bx, by, cx, cy) in ((0.22, 0.35, 0.32, 0.30, 0.36, 0.45), (0.20, 0.58, 0.30, 0.50, 0.38, 0.66),
                                         (0.78, 0.35, 0.68, 0.30, 0.64, 0.45), (0.80, 0.58, 0.70, 0.50, 0.62, 0.66)):
            folds.moveTo(x + w * ax, y + h * ay)
            folds.quadTo(x + w * bx, y + h * by, x + w * cx, y + h * cy)
        p.drawPath(folds)
        p.drawLine(QtCore.QPointF(x + w * 0.5, y + h * 0.86), QtCore.QPointF(x + w * 0.56, y + h * 0.98))

    app = QtWidgets.QApplication(["editbrain-busy"])
    if sys.platform == "darwin":
        _mac_accessory()

    def default_look():
        from editbrain_shell import theme as T
        t = T.Theme()
        scr = app.primaryScreen().geometry().center()
        f = t.font("ui")
        from editbrain_shell import about
        from editbrain import text as TX
        return {"x": scr.x(), "y": scr.y(),
                "colours": {k: t.color(k).name() for k in ("raised", "surface", "line_strong", "text", "text_bright", "text_dim", "focus")},
                "font": [f.family(), f.pointSizeF()], "sizes": {k: t.size(k) for k in ("space_3", "space_5", "radius_l", "header_h")},
                "version": TX.tr("Version {version}", version=about.VERSION)}

    card, splash = Card(), Splash()

    def arg(flag, default=None):
        return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv and len(sys.argv) > sys.argv.index(flag) + 1 else default

    for flag, w in (("--try", card), ("--try-splash", splash)):
        if flag in sys.argv:
            w.show_as(arg(flag, "Working…"),  # not text
                      {"step": 2, "steps": len(STEPS) + 1})
            shot = arg("--shot")
            if shot:
                def save(w=w):
                    w.at = w.want if hasattr(w, "want") else 0
                    w.grab().save(shot)
                    app.quit()
                QtCore.QTimer.singleShot(400, save)
            else:
                QtCore.QTimer.singleShot(4000, app.quit)
            return app.exec()
    if arg("--first") and sys.platform == "darwin":
        # Once the application has started: a window shown before that makes it the one in front.
        QtCore.QTimer.singleShot(50, lambda: splash.isVisible() or card.isVisible() or splash.show_as(arg("--first"), {"step": 1, "steps": len(STEPS) + 1}))
    elif arg("--first"):
        splash.show_as(arg("--first"), {"step": 1, "steps": len(STEPS) + 1})

    class Reader(QtCore.QObject):
        line = QtCore.Signal(str)

    reader = Reader()

    def on_line(text):
        try:
            msg = json.loads(text)
        except ValueError:
            return
        if msg.get("show") and msg.get("splash"):
            card.hide_now()
            splash.show_as(msg["show"], msg)
        elif msg.get("show"):
            splash.hide_now()
            card.show_as(msg["show"], msg)
        else:
            card.hide_now()
            splash.hide_now()

    reader.line.connect(on_line)

    def read():
        for line in sys.stdin:
            reader.line.emit(line)
        QtCore.QMetaObject.invokeMethod(app, "quit", QtCore.Qt.ConnectionType.QueuedConnection)

    threading.Thread(target=read, daemon=True).start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
