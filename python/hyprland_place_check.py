"""Under Hyprland, a layout's windows go back on the screens it names.

    .venv/bin/python python/hyprland_place_check.py --dir /tmp/hyprland-place

Hyprland ignores where a program asks to put a window: it places each by workspace,
a new window on the workspace in front. So a layout with a window on each screen came
back with both on one; the shell now moves each window placed to
the workspace its screen is showing (editbrain_shell/hyprland.py). With two screens:
- Started on a layout with the main window full screen on one screen and a second
  window full screen on the other: each window on its screen, as Hyprland has it, and
  the shell saving the same.
- The same layout with the screens swapped, started again: each on its new screen.
- Quit and started again: each comes back on its screen.

Anywhere else (X11, another Wayland desktop, one screen) it passes, saying it was
skipped: nothing there is changed, and Qt's own placement is what the other checks
judge. It puts windows on the screens in front, so run it with nobody at the machine.
"""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["EDITBRAIN_CHECK"] = "1"
# A shell on the checks' engine leaves window placing alone unless asked (hyprland.py).
os.environ["EDITBRAIN_HYPRLAND_PLACE"] = "1"
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402


def hypr(what):
    try:
        return json.loads(subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True, timeout=3).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


CLASS = "editbrain-checks"  # a shell on the checks' engine names its windows so


def shells_windows():
    return {c["address"] for c in hypr("clients") or [] if c.get("class") == CLASS}


def screens_of(pid, before):
    """The screens the shell's windows are on, as Hyprland has them: by its process id,
    or by class for a window that wasn't there before it started and whose process id
    no program has (Hyprland can give an X11 window a gone program's process id). A
    window of a running process is another shell's (a check alongside, in another lane)."""
    names = {m["id"]: m["name"] for m in hypr("monitors") or []}
    return sorted(names.get(c["monitor"], "?") for c in hypr("clients") or []
                  if (c.get("pid") == pid or (c.get("class") == CLASS and c["address"] not in before and not running(c.get("pid"))))
                  and c.get("mapped", True))


def running(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def two(a, b):
    x = L.move(L.default(), "timeline", {"window": "new", "screen": b, "geometry": [100, 100, 1600, 900]})
    for w, screen in zip(x["windows"], (a, b)):
        w.update(screen=screen, state="full_screen", geometry=[100, 100, 1600, 900])
    return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    monitors = hypr("monitors") if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else None
    if not monitors or len(monitors) < 2:
        why = "not Hyprland" if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else "fewer than two screens"
        print(f"Hyprland placement check: PASS (skipped: {why})")
        return 0
    # Not imported until needed: it asks the engine for the test media.
    from m7_shell_check import LAYOUT, Check, ShellProcess, built
    left, right = sorted(monitors, key=lambda m: m["x"])[:2]
    A, B = left["name"], right["name"]
    c = Check()
    e = Engine(a.socket)
    e.set_preference("shell.layouts", remove=True)
    s = e.subscribe(topics=["preferences"])
    log = os.path.join(a.dir, "shell.log")
    sh = None
    try:
        # A shell started on a layout places its windows (a running shell moves them
        # only when a layout is chosen in it, not when one is set from outside).
        for first, second, what in ((A, B, "started on it"), (B, A, "the screens swapped, started again"), (B, A, "quit and started again")):
            if what != "quit and started again":
                e.set_preference(LAYOUT, two(first, second))
            before = shells_windows()
            sh = ShellProcess(a.socket, log)
            got = built(s)
            # Hyprland places a window once it is mapped, after the layout is saved: waited
            # for as long as the shell waits to place one (hyprland.WAIT_MS), and more.
            want = sorted([first, second])
            t0 = time.monotonic()
            while (on := screens_of(sh.p.pid, before)) != want and time.monotonic() - t0 < 5:
                time.sleep(0.1)
            saved = [w["screen"] for w in got["windows"]] if got else None
            c.expect(on == sorted([first, second]) and saved == [first, second],
                     f"{what}: the main window on {first}, the second on {second} (Hyprland has them on {on}, the shell saves {saved})")
            sh.stop()
            sh = None
        with open(log, encoding="utf-8") as f:
            notes = [l.strip() for l in f if "not put on" in l]
        c.expect(not notes, f"no window left where Hyprland put it ({notes})")
    finally:
        if sh is not None:
            sh.stop()
        e.set_preference(LAYOUT, remove=True)
    print(f"Hyprland placement check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
