"""Start editbrain on Windows and macOS (scripts/editbrain is the same on Linux): the
engine if it isn't running, then the shell. Run by scripts/editbrain.cmd with .venv's
Python; on macOS by scripts/editbrain, which hands over to this.

    scripts\\editbrain            the shell, starting the engine first if need be
    scripts\\editbrain --restart  stop the running engine (the shell first), start new ones
    scripts\\editbrain --default  the default interface, as first installed (fresh each time)
    scripts\\editbrain --detach   the shell in the background, this command returning at once
    scripts\\editbrain --stop     stop the running engine and start nothing; in a release, its shells
                                 quit first (as File ▸ Quit) and nothing of it is left running (an
                                 installer's, before it replaces or removes the programs: Windows
                                 keeps a running one's file)

An installed release (docs/releases.md) runs this with its own Python, with no console
(pythonw): what would be printed is then shown in a box.

The engine's log is %LOCALAPPDATA%\\editbrain\\engine.log; on macOS
~/.local/state/editbrain/engine.log (under $XDG_STATE_HOME/editbrain when that is set),
beside the shell's log, where a bug note looks for it.
The engine runs on after the shell closes, as on Linux; --restart stops it (StopEngine)
and starts another. The engine is found by its socket answering, never by its name
among the processes.

    --app   macOS, from editbrain.app's own program: the shell run in this process (as_app)
"""

import glob
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "python"), os.path.join(ROOT, "python", "editbrain_api")]
MAC = sys.platform == "darwin"
if MAC:
    STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "editbrain")
else:
    STATE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "editbrain")
# An installed release has its programs in bin\ and the Python API made already; a
# checkout has its build and proto\.
RELEASE = os.path.isdir(os.path.join(ROOT, "bin"))
BIN = os.path.join(ROOT, "bin") if RELEASE else os.path.join(ROOT, "target", "release")
ENGINE = os.path.join(BIN, "editbrain-engine" if MAC else "editbrain-engine.exe")
# Started apart from this command, so closing its terminal (or Ctrl+C in it) leaves the
# engine running: Windows' flags, on macOS a session of its own.
DETACHED = dict(start_new_session=True) if MAC else dict(creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def gen_api():
    """The Python API made from proto/ (not kept in git) again when a proto is newer."""
    if not os.path.isdir(os.path.join(ROOT, "proto")):
        return
    gen = os.path.join(ROOT, "python", "editbrain_api", "editbrain", "v1", "control_pb2.py")
    protos = glob.glob(os.path.join(ROOT, "proto", "editbrain", "v1", "*.proto"))
    if os.path.exists(gen) and all(os.path.getmtime(p) <= os.path.getmtime(gen) for p in protos):
        return
    subprocess.run([sys.executable, "-m", "grpc_tools.protoc", "-Iproto", "--python_out=python/editbrain_api",
                    "--pyi_out=python/editbrain_api", *[os.path.relpath(p, ROOT) for p in protos]], cwd=ROOT, check=True)


def engine():
    """The running engine, or None."""
    from editbrain.client import Engine
    try:
        e = Engine()
        e.status()
        return e
    except OSError:
        return None


def pipe_open():
    """Whether an engine still holds its pipe (it stops answering before it lets go)."""
    from editbrain import runtime
    if MAC:  # its socket's file, which it removes as it stops
        return os.path.exists(runtime.default_socket())
    pipes = "\\\\.\\pipe\\"
    name = runtime.pipe_name(runtime.default_socket())[len(pipes):]
    try:
        return name in os.listdir(pipes)
    except OSError:
        return False


def wait_for(cond, secs):
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        if cond():
            return True
        time.sleep(0.1)
    return False


def say(text):
    """An error said: printed, or with no console (pythonw) shown in a box."""
    if sys.stderr is not None or MAC:
        print(text, file=sys.stderr or sys.__stderr__)
    else:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "editbrain", 0x10)


def ours():
    """{pid: program} of the processes running a program of this release (in bin\\ or
    runtime\\), this one aside. The uninstaller's own first part, waiting in the folder
    while it runs, is not one."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    pids = (wintypes.DWORD * 4096)()
    got = wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got))
    inside = tuple(os.path.normcase(os.path.join(ROOT, d)) + os.sep for d in ("bin", "runtime"))
    found = {}
    for pid in pids[:got.value // ctypes.sizeof(wintypes.DWORD)]:
        if pid in (0, os.getpid()):
            continue
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        buf, n = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) and os.path.normcase(buf.value).startswith(inside):
            found[pid] = buf.value
        k32.CloseHandle(h)
    return found


def close_shells():
    """Each shell of this release asked to quit, as closing its main window does (it
    saves, and stops the engine): its main window marked (shell.py, Window.showEvent)
    and sent WM_CLOSE."""
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32")
    u32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    u32.GetPropW.restype = wintypes.HANDLE
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    mine = ours()
    mains = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in mine and u32.GetPropW(hwnd, "editbrain.main"):
            mains.append(hwnd)
        return True

    u32.EnumWindows(each, 0)
    for hwnd in mains:
        u32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


def stop():
    """Stop the running engine; whether none is left. In a release, its shells quit
    first, and nothing of its own may be left running (Windows will not replace a running
    program's files): an installer runs this before it replaces or removes them."""
    if RELEASE and MAC:
        say("editbrain: stopping an installed release's shells is not built on macOS yet; quit the shell (File ▸ Quit)")
        return False
    if RELEASE:
        close_shells()
        # A shell asks before it quits while a render or an ingest is going: the
        # answer is waited for a while.
        if not wait_for(lambda: not any(p.lower().endswith(("pythonw.exe", "python.exe")) for p in ours().values()), 60):
            say("editbrain: the shell is still open; quit it (File ▸ Quit)")
            return False
    if e := engine():
        try:
            e.stop_engine()
        except Exception as ex:  # noqa: BLE001  (it may go before it answers)
            say(f"editbrain: stopping the engine: {ex}")
    if not wait_for(lambda: not pipe_open(), 15):
        return False
    if RELEASE and not wait_for(lambda: not ours(), 15):
        say("editbrain: still running: " + ", ".join(sorted({os.path.basename(p) for p in ours().values()})))
        return False
    return True


def as_app(env, args):
    """macOS, from editbrain.app's own program (packaging/macos/launcher.c), which this
    runs inside: the shell run here, in this process, so it is the application the Dock
    and the menu bar show. What it prints goes to shell.out, Finder giving it nowhere."""
    import runpy
    os.environ.update(env)
    sys.path[:0] = env["PYTHONPATH"].split(os.pathsep)
    os.chdir(ROOT)
    if not sys.stdout.isatty():
        out = os.open(os.path.join(STATE, "shell.out"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        os.dup2(out, 1)
        os.dup2(out, 2)
    sys.argv = [os.path.join(ROOT, "python", "editbrain_shell", "__main__.py"), *args]
    runpy.run_module("editbrain_shell", run_name="__main__", alter_sys=True)
    return 0


def main(args):
    unknown = [a for a in args if a not in ("--restart", "--detach", "--default", "--stop", "--app")]
    if unknown:
        say(f"editbrain: unknown option {unknown[0]}")
        return 2
    if "--stop" in args:
        return 0 if stop() else 1
    os.makedirs(STATE, exist_ok=True)
    gen_api()
    # The release's own ffmpeg and ffprobe, and uv for the tools' environments, found first.
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(ROOT, "python"), os.path.join(ROOT, "python", "editbrain_api")]),
               PATH=os.pathsep.join([BIN, os.environ.get("PATH", "")]) if RELEASE else os.environ.get("PATH", ""))
    if MAC and not RELEASE:
        # The FFmpeg the programs were built against ($FFMPEG_DIR, else the place the build
        # wrote beside them: crates/decode/build.rs), its ffmpeg and ffprobe found first,
        # as Windows finds its own beside the programs.
        ffmpeg = os.environ.get("FFMPEG_DIR", "")
        try:
            ffmpeg = ffmpeg or open(os.path.join(BIN, "ffmpeg-dir"), encoding="utf-8").read().strip()
        except OSError:
            pass
        if ffmpeg and os.path.exists(os.path.join(ffmpeg, "bin", "ffmpeg")):
            env["PATH"] = os.pathsep.join([os.path.join(ffmpeg, "bin"), env["PATH"]])
    if "--restart" in args and engine() and not stop():
        say("editbrain: the engine won't stop")
        return 1
    if not engine():
        if not os.path.exists(ENGINE):
            say("editbrain: no engine built; run: cargo build --release")
            return 1
        log = open(os.path.join(STATE, "engine.log"), "ab")
        subprocess.Popen([ENGINE], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **DETACHED)
        if not wait_for(lambda: engine() is not None, 15):
            say(f"editbrain: the engine isn't answering; see {os.path.join(STATE, 'engine.log')}")
            return 1
    if "--app" in args:
        return as_app(env, ["--default"] if "--default" in args else [])
    shell = [sys.executable, "-m", "editbrain_shell", *(["--default"] if "--default" in args else [])]
    if "--detach" in args:
        out = open(os.path.join(STATE, "shell.out"), "ab")
        subprocess.Popen(shell, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **DETACHED)
        if sys.stdout is not None:
            print(f"editbrain: the shell is starting (its output goes to {os.path.join(STATE, 'shell.out')})")
        return 0
    if sys.stderr is None:
        # No console (an installed release's shortcut): the shell's own output goes to its
        # file, and a shell that would not start says so.
        with open(os.path.join(STATE, "shell.out"), "ab") as out:
            code = subprocess.call(shell, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        return code
    return subprocess.call(shell, cwd=ROOT, env=env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
