"""The suite going on after the checks' engine crashes (scripts/all_checks.sh).

    ONLY="crash_engine crash_engine_after" DISPLAY=:0 setsid --wait bash scripts/all_checks.sh /tmp/crash
    .venv/Scripts/python.exe scripts/windows_checks.py %TEMP%/crash --only crash_engine crash_engine_after

Not part of the whole suite. Run alone this checks nothing in editbrain: it crashes the
checks' engine on purpose, with SIGABRT, as a real crash would end it (a core dump
written); on Windows, which has no signals, it ends it with an access violation's exit
code (0xC0000005), as a crash there ends a process. The runner should then say the
engine crashed (with its core dump, or the exit code's meaning and any dump Windows
Error Reporting kept), mark this check FAIL ("the engine crashed"), and start the engine
again; with --after, the next check finds an engine that answers, a new one.

It refuses to run without $EDITBRAIN_SOCKET (the checks' own engine): never the user's.
"""

import argparse
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import alive  # noqa: E402
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine  # noqa: E402

MARK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "editbrain-checks", "crashed-pid")
ACCESS_VIOLATION = 0xC0000005


def checks_engine():
    """The pid of the engine started with $EDITBRAIN_SOCKET, or None."""
    if os.name == "nt":
        # windows_checks.py keeps the pid of the engine it started beside the socket.
        try:
            pid = int(open(os.path.join(os.path.dirname(os.environ["EDITBRAIN_SOCKET"]), "engine.pid")).read().split()[0])
        except (OSError, ValueError, IndexError):
            return None
        return pid if runtime.alive(pid) else None
    from check_media import serves
    name = "editbrain-engin" if sys.platform.startswith("linux") else "editbrain-engine"  # Linux's 15 characters
    found = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True).stdout.split()
    return next((int(pid) for pid in found if serves(pid, os.environ["EDITBRAIN_SOCKET"])), None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--after", action="store_true", help="the check after the crash: the engine answers, a new one")
    a = ap.parse_args()
    if not os.environ.get("EDITBRAIN_SOCKET"):
        sys.exit("needs $EDITBRAIN_SOCKET (the checks' engine): run it from scripts/all_checks.sh")
    if a.after:
        old = int(open(MARK, encoding="utf-8").read()) if os.path.exists(MARK) else None
        pid = checks_engine()
        ok = pid is not None and pid != old and Engine().status() is not None
        print(f"the engine answers after the crash: pid {old} then {pid}")
        print(f"Crash engine (after) check: {'PASS' if ok else 'FAIL'}")
        sys.exit(0 if ok else 1)
    pid = checks_engine()
    if pid is None:
        sys.exit("no checks engine running")
    Engine().status()  # it answers first
    os.makedirs(os.path.dirname(MARK), exist_ok=True)
    open(MARK, "w", encoding="utf-8").write(str(pid))
    if os.name == "nt":
        crash_windows(pid)
    else:
        os.kill(pid, signal.SIGABRT)  # SIGSEGV sent from outside is caught by a library and ignored
    t0 = time.time()
    while alive(pid) and time.time() - t0 < 120:  # a core dump of a gigabyte takes a while
        time.sleep(0.1)
    print(f"crashed the checks' engine (pid {pid}) on purpose; the run should mark this check FAIL")
    print("Crash engine check: PASS (the run marks it FAIL)")


def crash_windows(pid):
    """Engine `pid` ended as an access violation ends a process on Windows (its exit code
    0xC0000005). Not a real fault made in it from outside (a thread started at address 0):
    Windows Error Reporting may then hold it open behind a dialog nobody answers."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
    if not h:
        sys.exit(f"can't open the checks' engine (pid {pid}): error {ctypes.get_last_error()}")
    try:
        if not k32.TerminateProcess(ctypes.c_void_p(h), ctypes.c_uint(ACCESS_VIOLATION)):
            sys.exit(f"can't end the checks' engine (pid {pid}): error {ctypes.get_last_error()}")
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


if __name__ == "__main__":
    main()
