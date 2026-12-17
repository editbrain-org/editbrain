"""The check suite on Windows and on macOS (scripts/all_checks.sh is Linux's), on an engine
and settings of its own, so a run never touches the user's settings, projects or media:

    .venv\\Scripts\\python.exe scripts\\windows_checks.py <folder for logs and work>
    .venv\\Scripts\\python.exe scripts\\windows_checks.py <folder> --only m5b api_reference

The checks and their arguments are all_checks.sh's own `run` lines, read from it, so the
two suites are one list; those that can't run on Windows yet are skipped, each with why
(SKIP below; SKIP_MAC for macOS). As all_checks.sh does, this:

- refuses to start on an engine older than this worktree's code (stale: cargo test does
  not build it), saying how to build it, and in a folder holding another run's files;
- runs one at a time on the machine (a lock), and refuses to start while any editbrain
  engine is running that isn't the checks' own (the user's, another worktree's), naming it;
- gives the checks their own settings folder, cache and engine (EDITBRAIN_CONFIG and
  EDITBRAIN_CACHE under %LOCALAPPDATA%\\editbrain-checks, EDITBRAIN_SOCKET beside them),
  the engine started from this worktree's target\\release and never the user's, background renders off,
  transcribing and finding faces at ingest off, and the face worker, the voice services,
  generation's services and ComfyUI stood in for (scripts/checks_setup.py, which
  all_checks.sh reads too: what every run sets up is there once);
- holds the machine and screen awake while it runs (SetThreadExecutionState), and lets
  them sleep again after, however it ends;
- logs each check to <folder>\\reg_<name>.log, with the engine's log of a check that
  fails beside it (reg_<name>.engine.log), and starts the engine again if a check left it
  dead, or left one of its own serving in its place, or left its speech worker running
  (about 10 GB, kept 12 idle minutes, which the engine has no command to cut short);
- notices a check that leaves the checks' saved settings changed (engine.conf,
  preferences.json): said in its log and the summary, and put back as they were (the
  library list too) before the next check, the engine started again on them. What the
  engine and the shell write of their own accord (OWN_CONF, OWN_PREFERENCES: recent
  projects, measured speeds, the shell's published keys and layout, the version it last
  started) is not a change the check is held to.

Windows' Python reads and prints cp1252 unless told otherwise: the checks run with
PYTHONUTF8=1, and Qt's offscreen platform with the system's fonts (QT_QPA_FONTDIR). Run it
with the screen on, and with editbrain quit: the shell's checks put windows on the screen.

On macOS: `.venv/bin/python scripts/windows_checks.py <folder> --only <checks>`. The
checks' settings are in ~/Library/Application Support/editbrain-checks, their engine's
socket /tmp/editbrain-checks/engine.sock (a socket's path is short), the test media
~/editbrain-test as on Linux; the machine is kept awake by caffeinate.
"""

import argparse
import csv
import ctypes
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = os.path.join(ROOT, "python", "editbrain_api")
sys.path.insert(0, API)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import checks_setup  # noqa: E402
sys.path.insert(1, os.path.join(ROOT, "python"))
import checks_trash  # noqa: E402  (the standard library only)
MAC = sys.platform == "darwin"
if MAC:
    VENV_PY = os.path.join(ROOT, ".venv", "bin", "python")
    ENGINE = os.path.join(ROOT, "target", "release", "editbrain-engine")
    CHECKS_HOME = os.path.expanduser("~/Library/Application Support/editbrain-checks")
    SOCKET = os.environ.get("EDITBRAIN_SOCKET") or "/tmp/editbrain-checks/engine.sock"
else:
    VENV_PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
    ENGINE = os.path.join(ROOT, "target", "release", "editbrain-engine.exe")
    CHECKS_HOME = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "editbrain-checks")
    SOCKET = os.environ.get("EDITBRAIN_SOCKET") or os.path.join(CHECKS_HOME, "run", "engine.sock")
CONFIG = os.environ.get("EDITBRAIN_CONFIG") or os.path.join(CHECKS_HOME, "config")
# The checks' cache (the engine's logs of its workers, read copies, made renders), as
# all_checks.sh keeps its own: never the user's. Kept from run to run, as a person's is.
CACHE = os.environ.get("EDITBRAIN_CACHE") or os.path.join(CHECKS_HOME, "cache")
SETTINGS = ("engine.conf", "preferences.json", "libraries.json")
TIMEOUT = 2400
# What every check run sets up, on every system (the stand-ins for the engine's workers and
# services, the preferences set on the checks' engine): scripts/checks_setup.py, which
# all_checks.sh reads too. One of the stand-ins set already is kept.
STAND_INS = checks_setup.stand_ins(VENV_PY)
CHECK_PREFERENCES = checks_setup.PREFERENCES

# Checks that can't run on Windows yet, and why (docs/windows.md, "Not working yet").
SKIP = {
    "hyprland_place": "Hyprland's",
}
# The same for macOS: each check that can't run there yet, by name, with why.
SKIP_MAC = {
    "hyprland_place": "Hyprland's",
    "gen_comfy": "makes its shot on an NVIDIA card here, and a Mac has none",
    "m7_picture": "its subject is a window given to the engine by id, the engine's own window and xrandr's rates, and macOS has a viewer in their place",
    "m7_api": "its bare client shows a monitor in a window given by id (SetViewer), which macOS refuses: a client there shows it through the viewer library",
    "plugins": "audio plugins aren't hosted on macOS yet: CLAP and VST3 are bundles there (Contents/MacOS), and LV2 is Linux's",
    "plugins_shell": "the plugins check's audio plugins, in the shell: not hosted on macOS yet (as plugins)",
    "shared_display": "its subjects are X11's and Vulkan's (pixels read back from X, a window given by id, the engine's own window, semaphores), as m7_picture's are; macOS's viewers are mac_viewers'",
}
# macOS's own checks, which all_checks.sh (Linux's, running every line it has) does not
# list: run after its checks.
MAC_ONLY = [("mac_viewers", ["python/mac_viewers_check.py", "--dir", "$S/mac_viewers"]),
            ("mac_nap", ["python/mac_nap_check.py"])]
# Run only when --only names them, never in the whole suite (all_checks.sh's ONLY): they
# crash the checks' engine on purpose, to see the run notice it, fail it and go on.
ONLY_NAMED = ("crash_engine", "crash_engine_after")
# What a crashed engine's exit code says (Windows' exception codes; a Rust panic exits 101).
CRASHES = {0xC0000005: "an access violation", 0xC0000409: "a fail-fast (stack buffer overrun or abort)",
           0xC00000FD: "a stack overflow", 0xC000001D: "an illegal instruction", 0xC0000374: "a corrupted heap",
           0x80000003: "a breakpoint", 101: "a panic", 3: "an abort"}
# Checks that need the test media (scripts/test_media.py), skipped without it.
NEEDS_MEDIA = ("$D", "$T")

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002


def mins(secs):
    return f"{int(secs) // 60}m {int(secs) % 60:02d}s"


def checks():
    """all_checks.sh's checks: [(name, [arguments, $S $SOCK $D $T unexpanded])]."""
    out = []
    with open(os.path.join(ROOT, "scripts", "all_checks.sh"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("[ -n \"${ONLY:-}\" ] && run "):
                line = line.split("&& ", 1)[1]
            if not line.startswith("run ") or line.startswith("run()"):
                continue
            words = shlex.split(line)
            # Only a check's line: its name a plain word. The lanes' runner inside
            # all_checks.sh calls run again with a queued job ("${job[@]//$base/$SOCK}"),
            # which is no check of its own.
            if not re.fullmatch(r"[A-Za-z0-9_]+", words[1]):
                continue
            out.append((words[1], words[2:]))
    return out + (MAC_ONLY if MAC else [])


# ---- The engine built ----

BUILD = "cargo build --release --workspace --exclude gpu-share --exclude display-share" + (" --exclude display-share-win" if MAC else "")


def stale(engine):
    """Why `engine` isn't built from this worktree's code as it is now, or "". cargo's own
    list of the files it was built from (beside it, <name>.d) is read: refused when one is
    in another worktree (a target folder shared), is gone, or is newer than the engine, or
    when a .proto file or Cargo.lock is. A commit checked out writes the files it changes,
    so an engine built before it is older than they are. (`cargo test` builds the tests,
    not the engine, so a run's cargo test leaves it as it was.) Not by the time of the
    newest commit: code built and then committed is older than its commit, and cargo,
    finding nothing changed, would not build it again."""
    dep = os.path.splitext(engine)[0] + ".d"
    try:
        with open(dep, encoding="utf-8") as f:
            line = f.readline()
    except OSError:
        return f"cargo's list of what {engine} was built from ({dep}) isn't there"
    built = os.path.getmtime(engine)
    target = os.path.normcase(os.path.realpath(os.path.dirname(os.path.dirname(engine)))) + os.sep
    here = os.path.normcase(os.path.realpath(ROOT)) + os.sep
    words = re.split(r"(?<!\\) ", line.split(": ", 1)[1].strip()) if ": " in line else []
    sources = [os.path.realpath(w.replace("\\ ", " ")) for w in words if w]
    elsewhere = [s for s in sources if not os.path.normcase(s).startswith((here, target))]
    if elsewhere:
        return f"the engine was built from another worktree's code ({elsewhere[0]})"
    proto = os.path.join(ROOT, "proto")
    sources += [os.path.join(d, n) for d, _, names in os.walk(proto) for n in names if n.endswith(".proto")]
    sources.append(os.path.join(ROOT, "Cargo.lock"))
    for s in sources:
        if not os.path.exists(s):
            return f"{s}, which the engine was built from, has gone"
    newest = max(sources, key=os.path.getmtime)
    if os.path.getmtime(newest) > built:
        at = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))  # noqa: E731
        return f"the engine ({engine}, built {at(built)}) is older than {os.path.relpath(newest, ROOT)} ({at(os.path.getmtime(newest))})"
    return ""


# ---- Processes ----

def engines():
    """Every editbrain engine running: [(pid, its program)]."""
    if MAC:
        r = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True)
        rows = (l.strip().split(None, 1) for l in r.stdout.splitlines())
        return [(int(row[0]), row[1]) for row in rows if len(row) == 2 and os.path.basename(row[1]) == "editbrain-engine"]
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq editbrain-engine.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    out = []
    for row in csv.reader(io.StringIO(r.stdout)):
        if len(row) > 1 and row[1].isdigit():
            out.append((int(row[1]), program_of(int(row[1]))))
    return out


def program_of(pid):
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.c_uint32(len(buf))
        return buf.value if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(n)) else "?"
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def pipe_open():
    """Whether an engine holds the checks' pipe (on macOS: its socket's file is there)."""
    from editbrain import runtime
    if MAC:
        return os.path.exists(SOCKET)
    pipes = "\\\\.\\pipe\\"
    try:
        return runtime.pipe_name(SOCKET)[len(pipes):] in os.listdir(pipes)
    except OSError:
        return False


def answers():
    from editbrain.client import Engine, EngineError
    try:
        Engine(SOCKET).status()
        return True
    except (OSError, EngineError):
        # Not there, or one still on its way out (it took the connection and closed it).
        return False


PIDFILE = os.path.join(os.path.dirname(SOCKET), "engine.pid")


def serving():
    """The process serving the checks' socket, or None: on Windows the pipe's server, asked
    of a connection to it (GetNamedPipeServerProcessId; one that is stopping takes none);
    on macOS the engine holding the socket (check_media.checks_engine_pid)."""
    if MAC:
        from check_media import checks_engine_pid
        return checks_engine_pid()
    from editbrain import runtime
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    name = runtime.pipe_name(SOCKET)
    for _ in range(20):
        h = k32.CreateFileW(name, 0xC0000000, 0, None, 3, 0, None)  # read and write, OPEN_EXISTING
        if h is not None and h != ctypes.c_void_p(-1).value:
            break
        if ctypes.get_last_error() != 231:  # ERROR_PIPE_BUSY: its next instance is coming
            return None
        k32.WaitNamedPipeW(name, 100)
    else:
        return None
    try:
        pid = ctypes.c_ulong()
        return pid.value if k32.GetNamedPipeServerProcessId(ctypes.c_void_p(h), ctypes.byref(pid)) else None
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def ours():
    """The checks' engine, as [pid] (none if it isn't running): the one this runner started
    last (its pid kept beside the socket), while it holds the checks' pipe."""
    try:
        pid = int(open(PIDFILE).read().split()[0])
    except (OSError, ValueError, IndexError):
        return []
    return [pid] if pipe_open() and any(p == pid for p, _ in engines()) else []


class _Entry(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("usage", ctypes.c_uint32), ("pid", ctypes.c_uint32), ("heap", ctypes.c_size_t),
                ("module", ctypes.c_uint32), ("threads", ctypes.c_uint32), ("parent", ctypes.c_uint32), ("base", ctypes.c_long),
                ("flags", ctypes.c_uint32), ("exe", ctypes.c_wchar * 260)]


def children(pid):
    """Windows: the programs of process `pid`'s children (a snapshot of the processes)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = k32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    out, e = [], _Entry()
    e.size = ctypes.sizeof(_Entry)
    try:
        ok = k32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(e))
        while ok:
            if e.parent == pid:
                out.append(e.exe)
            ok = k32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(e))
    finally:
        k32.CloseHandle(ctypes.c_void_p(snap))
    return out


def speech_worker(pid):
    """Whether engine `pid` has its speech worker running (python/speech.py --serve: about
    10 GB with its models loaded, kept until it has been idle 12 minutes, which the engine
    has no command to cut short). A check that left one had it overlapping the checks after
    it, renders' among them, near the machine's commit limit."""
    if pid is None:
        return False
    if MAC:
        out = subprocess.run(["ps", "-axo", "ppid=,command="], capture_output=True, text=True).stdout.splitlines()
        lines = [l.strip().split(None, 1) for l in out]
        said = "\n".join(l[1] for l in lines if len(l) == 2 and l[0] == str(pid))
    elif not any(p.lower().startswith("python") for p in children(pid)):
        return False
    else:
        # Its command line is asked only of a Python child (a second, against a snapshot's
        # few milliseconds).
        said = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={int(pid)}').CommandLine"],
                              capture_output=True, text=True).stdout
    return re.search(r"[\\/]speech\.py\b", said) is not None


class Engine:
    """The checks' engine, started here with its output to CONFIG\\engine.log."""

    def __init__(self, env):
        self.env = env
        self.log = os.path.join(CONFIG, "engine.log")
        self.proc = None

    def start(self):
        out = open(self.log, "ab")
        apart = dict(start_new_session=True) if MAC else dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
        self.proc = subprocess.Popen([ENGINE], cwd=ROOT, env=self.env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **apart)
        with open(PIDFILE, "w") as f:
            f.write(f"{self.proc.pid}\n")
        for _ in range(150):
            if answers():
                break
            time.sleep(0.1)
        else:
            # Never answered: said with the end of its log (why it exited, as a rule),
            # not left to a refused connection below.
            try:
                with open(self.log, encoding="utf-8", errors="replace") as f:
                    last = f.read().splitlines()[-12:]
            except OSError:
                last = []
            state = "exited" if self.proc.poll() is not None else "still running"
            raise SystemExit("the checks' engine did not answer within 15 s (" + state + "); the end of its log, " + self.log + ":\n"
                             + "\n".join("  " + line for line in last))
        from editbrain.client import Engine as E
        # What every checks' engine is set to (scripts/checks_setup.py).
        e = E(SOCKET)
        for k, v in CHECK_PREFERENCES.items():
            e.set_preference(k, v)
        # The engine writes preferences.json on a thread of its own: waited for, so the
        # settings a check starts from are the ones it finds.
        for _ in range(100):
            try:
                with open(os.path.join(CONFIG, "preferences.json"), encoding="utf-8") as f:
                    kept = json.load(f)
            except (OSError, ValueError):
                kept = {}
            if all(kept.get(k) == v for k, v in CHECK_PREFERENCES.items()):
                break
            time.sleep(0.05)

    def stop(self):
        from editbrain.client import Engine as E
        try:
            E(SOCKET).stop_engine()
        except Exception:  # noqa: BLE001  (gone already, or going)
            pass
        for _ in range(150):
            if not pipe_open():
                break
            time.sleep(0.1)
        # Gone, not only going: its viewer pipe goes with the process.
        if self.proc is not None:
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                pass

    def crashed(self):
        """Why this runner's engine ended, if it crashed: "the engine crashed (exit
        0xC0000005, an access violation; its dump: ...)", else "" (still running, stopped
        when asked, or one a check started in its place)."""
        if self.proc is None:
            return ""
        try:
            # Its end waited for a moment: one just ended can read as gone (its pipe closed,
            # its exit code there) before its handle says so.
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            return ""
        if self.proc.returncode == 0:
            return ""
        if MAC:
            # Ended by a signal (a negative code), or a Rust panic's 101.
            import signal
            rc = self.proc.returncode
            what = f"signal {signal.Signals(-rc).name}" if rc < 0 else {101: "exit 101, a panic"}.get(rc, f"exit {rc}")
            return f"the engine crashed ({what}; macOS keeps its report in ~/Library/Logs/DiagnosticReports)"
        code = self.proc.returncode & 0xFFFFFFFF
        what = CRASHES.get(code)
        said = f"exit 0x{code:08X}" if code > 0xFFFF else f"exit {code}"
        # A dump Windows Error Reporting wrote, where its LocalDumps are kept by default.
        dumps = os.path.join(os.environ.get("LOCALAPPDATA", ""), "CrashDumps")
        try:
            mine = sorted((e for e in os.scandir(dumps) if e.name.startswith(f"editbrain-engine.exe.{self.proc.pid}.")), key=lambda e: e.stat().st_mtime)
        except OSError:
            mine = []
        dump = f"; its dump: {mine[-1].path}" if mine else "; no dump (Windows Error Reporting keeps one only when LocalDumps is set)"
        return f"the engine crashed ({said}{', ' + what if what else ''}{dump})"

    def size(self):
        try:
            return os.path.getsize(self.log)
        except OSError:
            return 0

    def since(self, offset):
        with open(self.log, "rb") as f:
            f.seek(offset)
            return f.read()


# ---- Settings ----

def snapshot():
    out = {}
    for n in SETTINGS:
        out[n] = None
        for _ in range(20):
            try:
                with open(os.path.join(CONFIG, n), "rb") as f:
                    out[n] = f.read()
                break
            except FileNotFoundError:
                break
            except OSError:  # being replaced by the engine this moment: read again
                time.sleep(0.05)
    return out


def settled():
    """The settings once the engine's writes of them have landed (it writes on threads of
    its own): read until two readings a moment apart agree, 3 s at most."""
    now = snapshot()
    for _ in range(15):
        time.sleep(0.2)
        again = snapshot()
        if again == now:
            break
        now = again
    return now


# What the engine and the shell write of their own accord, as a person's use does. The
# engine: its recent projects, the library list, the speeds it measures (copying and
# decoding here, and each media location's read speed, measured once parked; the
# decode_us lines of before decode_busy_us it lets go of, to measure again), and the
# locations it makes for files ingested from outside every one (location_linked), with
# such a location marked read-only when the Avid converter finds it is an Avid folder. The
# shell: its keys, actions and theme values published for anyone reading, its layout as it
# was left, Trim shows' choice written as its default the first time it is asked, Help
# marked as seen the first time it opens, the found panel's view written each time that
# panel is built, and the version it last started (What's changed, whats_new.py, shown
# once after an update). Generation: how long each service took, recorded by the engine.
OWN_CONF = (b"recent_project ", b"copy_mb_s ", b"decode_busy_us ", b"decode_us ", b"measured_on ", b"location_read_mb_s ")
OWN_PREFERENCES = {"shell.keys", "shell.actions", "shell.theme_values", "shell.layout", "timeline.trim_shows", "shell.help", "found.view", "gen.took", "shell.version_seen"}


def held_to(snap):
    """What a check is held to leaving as it was: the settings without what the engine and
    the shell write of their own accord (OWN_CONF, OWN_PREFERENCES, the library list)."""
    out = {n: v for n, v in snap.items() if n != "libraries.json"}
    if out.get("engine.conf") is not None:
        lines = out["engine.conf"].splitlines()
        # A location the engine made itself for a file ingested from outside every one.
        linked = {l.split(None, 1)[1].strip() for l in lines if l.startswith(b"location_linked ")}
        out["engine.conf"] = b"\n".join(l for l in lines if not l.startswith(OWN_CONF) and not l.startswith(b"location_linked ")
                                       and not (l.startswith(b"location ") and l[len(b"location "):].split(b"=")[0].strip() in linked)
                                       and not (l.startswith(b"location_read_only ") and l.split(None, 1)[1].strip() in linked))
    if out.get("preferences.json") is not None:
        try:
            prefs = json.loads(out["preferences.json"])
            out["preferences.json"] = {k: v for k, v in prefs.items() if k not in OWN_PREFERENCES}
        except ValueError:
            pass
    return out


def put_back(before):
    for n, data in before.items():
        p = os.path.join(CONFIG, n)
        if data is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            with open(p, "wb") as f:
                f.write(data)


def test_media_folder():
    """The checks' test media: $EDITBRAIN_TEST_MEDIA, else the folder the checks' settings
    name already (while it is there), else editbrain-test-media at the top of the system
    drive (C:\\editbrain-test-media; made by scripts/test_media.py). Not in %LOCALAPPDATA%:
    run from a packaged app (the Claude desktop app's terminal), Windows keeps what is
    written there in the app's own folder (AppData\\Local\\Packages\\<app>\\LocalCache),
    which goes with the app and which nothing outside it sees. Named where it really is
    (realpath), as the engine names it, which a check comparing with the path it gave
    would otherwise miss."""
    return os.path.realpath(_test_media_folder())


def _test_media_folder():
    if os.environ.get("EDITBRAIN_TEST_MEDIA"):
        return os.environ["EDITBRAIN_TEST_MEDIA"]
    try:
        with open(os.path.join(CONFIG, "engine.conf"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("location test-media = "):
                    named = line.split(" = ", 1)[1].strip()
                    if os.path.isdir(named):
                        return named
    except OSError:
        pass
    if MAC:
        return os.path.expanduser("~/editbrain-test")
    return os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "editbrain-test-media")


def left_over(lines, run_folder):
    """engine.conf's lines without the media locations an earlier run left, as
    all_checks.sh takes them out: one the engine made for a check's own folder (media used
    where it lay, or read-only) whose folder has gone or isn't in this run's folder; one
    copy_project_check sets (copyproject-*) whose folder has gone, as a run stopped in it
    leaves them (a third place for a library makes ingesting into a bin ask where); and an
    output folder that has gone."""
    here = os.path.normcase(os.path.realpath(run_folder)) + os.sep
    made = {l.split(None, 1)[1].strip() for l in lines if l.startswith(("location_linked ", "location_read_only "))}
    at = {l.split("=", 1)[0].split(None, 1)[1].strip(): l.split("=", 1)[1].strip() for l in lines if l.startswith("location ") and "=" in l}
    gone = {n for n in made if not os.path.isdir(at.get(n, "")) or not (os.path.normcase(os.path.realpath(at[n])) + os.sep).startswith(here)}
    gone |= {n for n, p in at.items() if n.startswith("copyproject-") and not os.path.isdir(p)}
    return [l for l in lines
            if not ((l.startswith(("location_linked ", "location_read_only ")) and l.split(None, 1)[1].strip() in gone)
                    or (l.startswith(("location ", "location_was ")) and "=" in l and l.split("=", 1)[0].split(None, 1)[1].strip() in gone)
                    or (l.startswith("output_folder") and "=" in l and not os.path.isdir(l.split("=", 1)[1].strip())))]


def first_settings(test_media, run_folder):
    """The checks' engine.conf, made once: the machine's measured speeds from the user's
    settings, and the test media's location (kept to `test_media` in one made before);
    in one made before, the locations an earlier run left taken out (left_over)."""
    os.makedirs(CONFIG, exist_ok=True)
    conf = os.path.join(CONFIG, "engine.conf")
    if os.path.exists(conf):
        with open(conf, encoding="utf-8") as f:
            had = f.read().splitlines()
        now = left_over([f"location test-media = {test_media}" if l.startswith("location test-media = ") else l for l in had], run_folder)
        if now != had:
            with open(conf, "w", encoding="utf-8") as f:
                f.write("\n".join(now) + "\n")
        return
    lines = ["# editbrain engine defaults (the checks')"]
    try:
        users = os.path.expanduser("~/Library/Application Support") if MAC else os.environ.get("APPDATA", "")
        with open(os.path.join(users, "editbrain", "engine.conf"), encoding="utf-8") as f:
            lines += [l.rstrip("\n") for l in f if l.split(" ", 1)[0] in ("working_space", "copy_mb_s", "decode_busy_us")]
    except OSError:
        pass
    lines.append(f"location test-media = {test_media}")
    with open(conf, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---- The run ----

def lock():
    """One run at a time on this machine: a file held locked while it runs."""
    os.makedirs(CHECKS_HOME, exist_ok=True)
    f = open(os.path.join(CHECKS_HOME, "run.lock"), "a+")
    said = False
    while True:
        try:
            if MAC:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f
        except OSError:
            if not said:
                print("== waiting for the check run already going", flush=True)
                said = True
            time.sleep(5)


def main():
    # Its own output as UTF-8, as the checks' is (PYTHONUTF8): a check's line with an arrow in
    # it stopped the run when its output was a file (Windows' code page, cp1252, for one).
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", help="where the logs and the checks' work go")
    ap.add_argument("--only", nargs="*", default=os.environ.get("ONLY", "").split() or None, help="just these checks (and no cargo test)")
    ap.add_argument("--no-cargo", action="store_true", help="skip cargo test")
    a = ap.parse_args()
    if os.name != "nt" and not MAC:
        sys.exit("this is Windows' and macOS's check runner: on Linux, scripts/all_checks.sh")
    S = os.path.abspath(a.folder)
    os.makedirs(S, exist_ok=True)
    # A run starts in a folder of its own: what another run left there (a run killed in a
    # check leaves its work half done) is found by the checks as theirs.
    there = sorted(os.listdir(S))
    if there:
        print(f"not starting: {S} holds another run's files ({len(there)}: {', '.join(there[:3])}{', ...' if len(there) > 3 else ''}): give a new folder, or empty this one")
        return 2
    held = lock()
    if MAC:
        # The machine and its screen kept awake while this process lives (caffeinate ends with it).
        awake = subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(os.getpid())])
        try:
            return run(a, S)
        finally:
            awake.terminate()
            held.close()
    kernel32 = ctypes.windll.kernel32
    kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
    try:
        return run(a, S)
    finally:
        kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        held.close()


def tool_folders():
    """{variable: folder} for the tool environments (scripts/tool_setup.py) found at the top
    of the system drive, C:\\editbrain-tools\\<tool>, whose variable isn't set already:
    made there for the reason the test media is (test_media_folder), and the checks' engine
    and shell find a tool by its variable (EDITBRAIN_FACES, ...)."""
    if MAC:  # none are set up on macOS yet: a tool is found only by a variable set already
        return {}
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import tool_setup
    top = os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "editbrain-tools")
    out = {}
    for name, t in tool_setup.TOOLS.items():
        folder = os.path.join(top, name)
        if not os.environ.get(t["var"]) and os.path.isdir(os.path.join(folder, "venv")):
            out[t["var"]] = folder
    # The models they fetch on first use (whisper's, the voices'), beside them: in
    # %LOCALAPPDATA% a packaged app's copy has Hugging Face's snapshot links pointing
    # outside it, so a model read through one is "not found" (voice design's config).
    if out and not os.environ.get("EDITBRAIN_MODELS"):
        out["EDITBRAIN_MODELS"] = os.path.join(top, "models")
        os.makedirs(out["EDITBRAIN_MODELS"], exist_ok=True)
    return out


def run(a, S):
    # EDITBRAIN_CHECKS: the checks run only from a runner, on its engine (editbrain.runtime.guard_checks).
    env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=API, EDITBRAIN_CONFIG=CONFIG, EDITBRAIN_CACHE=CACHE, EDITBRAIN_SOCKET=SOCKET, EDITBRAIN_CHECKS="1", EDITBRAIN_SHOW_FACES="paper", RESOURCE_NAME="editbrain-checks")
    # Qt's offscreen platform, which many checks use, reads fonts from a folder of Qt's own
    # on Windows (none with PySide6): pointed at the system's, it has the faces the checks draw
    # in (the script checks' typewriter face, without which a PDF's text can't be read back).
    if not MAC:
        env.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    env.pop("QT_QPA_PLATFORM", None)
    if MAC:
        # The FFmpeg the programs were built against, found first (as scripts/launch.py does).
        ffmpeg = os.environ.get("FFMPEG_DIR", "")
        try:
            ffmpeg = ffmpeg or open(os.path.join(os.path.dirname(ENGINE), "ffmpeg-dir"), encoding="utf-8").read().strip()
        except OSError:
            pass
        if ffmpeg and os.path.exists(os.path.join(ffmpeg, "bin", "ffmpeg")):
            env["PATH"] = os.environ["PATH"] = os.pathsep.join([os.path.join(ffmpeg, "bin"), os.environ.get("PATH", "")])
    tools = tool_folders()
    env.update(tools)
    stand_ins = {k: v for k, v in STAND_INS.items() if not os.environ.get(k)}
    env.update(stand_ins)
    os.environ.update(EDITBRAIN_CONFIG=CONFIG, EDITBRAIN_CACHE=CACHE, EDITBRAIN_SOCKET=SOCKET, **tools, **stand_ins)  # the engine too
    os.makedirs(os.path.dirname(SOCKET), exist_ok=True)
    # The checks run against the Python API made from proto/ as it is now.
    protos = [os.path.join("proto", "editbrain", "v1", n) for n in os.listdir(os.path.join(ROOT, "proto", "editbrain", "v1")) if n.endswith(".proto")]
    subprocess.run([VENV_PY, "-m", "grpc_tools.protoc", "-Iproto", "--python_out=python/editbrain_api", "--pyi_out=python/editbrain_api", *protos],
                   cwd=ROOT, check=True)
    if not os.path.exists(ENGINE):
        print("no engine built: cargo build --release")
        return 2
    why = stale(ENGINE)
    if why:
        print(f"not starting: {why}; build it first: {BUILD}")
        return 2
    # Any engine but the checks' own (the user's, another worktree's, a tutorial's) shares
    # the GPU, the decoders and the screen: refused, named.
    mine = ours()
    others = [(pid, prog) for pid, prog in engines() if pid not in mine]
    if others:
        for pid, prog in others:
            print(f"another engine is running: pid {pid}, {prog}: quit editbrain (or stop it) first")
        return 2
    T = test_media_folder()
    first_settings(T, S)
    # Named for the checks that look for their tools in it (speech, dialogue, voice_engines:
    # $EDITBRAIN_TEST_MEDIA/tools), else Linux's ~/editbrain-test.
    env.setdefault("EDITBRAIN_TEST_MEDIA", T)
    # Python's compiled files kept, and made once now, as a user's runs have them: started
    # with PYTHONDONTWRITEBYTECODE (as from an assistant's shell) every check compiled each
    # module it imported from source, inside what it timed (the Inspector's opening: 22 ms
    # of its 136 compiling three modules).
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    subprocess.run([VENV_PY, "-m", "compileall", "-q", os.path.join(ROOT, "python")], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    D = os.path.join(T, "m5")
    have_media = os.path.exists(os.path.join(D, "lib", "catalog.db"))
    start = time.monotonic()
    if not a.only and not a.no_cargo:
        print("== cargo test", flush=True)
        t = time.monotonic()
        r = subprocess.run(["cargo", "test", "--release", "-q", "--workspace", "--exclude", "gpu-share", "--exclude", "display-share", *(["--exclude", "display-share-win"] if MAC else [])],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        bad = [l for l in (r.stdout + r.stderr).splitlines() if any(w in l for w in ("FAILED", "panicked", "test result: F", "error"))]
        print("\n".join(bad[:40]) if bad or r.returncode else "cargo test: ok")
        print(f"  (cargo test {mins(time.monotonic() - t)})", flush=True)
    eng = Engine(env)
    # One kept from an earlier run is started again, so it is this build's.
    if mine:
        print("== the checks' engine from before: started again on this build")
        eng.stop()
    eng.start()
    values = {"$S": S, "$SOCK": SOCKET, "$D": D, "$T": T}
    results, times, skipped = [], [], []
    for name, args in checks():
        if a.only and name not in a.only:
            continue
        if name in ONLY_NAMED and not a.only:
            continue
        cant = SKIP_MAC if MAC else SKIP
        if name in cant:
            skipped.append((name, cant[name]))
            continue
        if not have_media and any(any(v in w for v in NEEDS_MEDIA) for w in args):
            skipped.append((name, f"no test media at {T} (scripts/test_media.py {T})"))
            continue
        argv = []
        for w in args:
            was = w
            for k in sorted(values, key=len, reverse=True):
                w = w.replace(k, values[k])
            # A path made from one ($S/m7del) given with Windows' separators throughout, as
            # the engine says it back: m7c_deletes matched its jobs by the path it gave
            # (C:\...\eb/m7del\cam.mp4) to the engine's C:\...\eb\m7del\cam.mp4, and none.
            if w != was and any(was.startswith(k + "/") for k in values):
                w = os.path.normpath(w)
            argv.append(w)
        argv = [os.path.join(ROOT, *argv[0].split("/"))] + argv[1:]
        print(f"== {name}", flush=True)
        if not answers():
            print(f"== {time.strftime('%H:%M:%S')} the engine wasn't running: started")
            eng.start()
        before, at, t = snapshot(), eng.size(), time.monotonic()
        log = os.path.join(S, f"reg_{name}.log")
        with open(log, "wb") as out:
            try:
                rc = subprocess.run([VENV_PY, *argv], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=TIMEOUT).returncode
            except subprocess.TimeoutExpired:
                rc = 124
                out.write(f"\nFAIL: timed out after {TIMEOUT} s\n".encode())
        took = time.monotonic() - t
        times.append((took, name))
        notes = []
        if not answers():
            crash = eng.crashed()
            if crash:
                # As all_checks.sh says it: the check failed, the engine started again.
                print(f"== {time.strftime('%H:%M:%S')} {crash} in {name}: started again", flush=True)
                with open(log, "ab") as out:
                    out.write(f"\nFAIL: {crash}\n".encode())
                rc = 1
            notes.append(crash or "the engine stopped in it")
            rc = rc or 1
        else:
            # One a check started in place of the run's (m7_shell starts it again): stopped,
            # and the run's own started, so the pid kept beside the socket, the engine's log
            # and how it ends are the run's again for the checks after it.
            who = serving()
            if who is not None and eng.proc is not None and who != eng.proc.pid:
                notes.append(f"it left an engine of its own serving (pid {who}): stopped, and the run's started again")
            elif speech_worker(who):
                notes.append("it left the engine's speech worker running, its models loaded: the engine started again, to let it go")
        # What the check's engine put in the Trash, taken out again (python/checks_trash.py:
        # only what lies inside a Trash; anything else listed is refused and said).
        removed, refused, _ = checks_trash.empty(CONFIG, say=lambda t: None)
        if removed:
            notes.append(f"took {len(removed)} out of the Trash that it put there")
        if refused:
            notes.append(f"REFUSED to remove {len(refused)} listed as trashed but not inside a Trash: {'; '.join(refused)}")
            rc = rc or 1
        after = held_to(settled())
        if after != held_to(before):
            changed = [n for n, v in after.items() if v != held_to(before)[n]]
            notes.append(f"it left the checks' settings changed ({', '.join(changed)}): put back")
        with open(log, "ab") as out:
            for n in notes:
                out.write(f"\nRUNNER: {n}\n".encode())
        if rc != 0:
            with open(os.path.join(S, f"reg_{name}.engine.log"), "wb") as f:
                f.write(eng.since(at))
        if any("settings changed" in n or "of its own serving" in n or "speech worker" in n for n in notes) or not answers():
            eng.stop()
            put_back(before)
            eng.start()
        with open(log, encoding="utf-8", errors="replace") as f:
            said = [l.rstrip() for l in f if "PASS" in l or "FAIL" in l][-4:]
        print(f"exit {rc} ({mins(took)})")
        for l in said:
            print(l)
        for n in notes:
            print(f"== {n}")
        if rc != 0:
            print(f"engine log of the check: {os.path.join(S, f'reg_{name}.engine.log')}")
        results.append((name, rc, notes))
        sys.stdout.flush()
    eng.stop()
    removed, refused, _ = checks_trash.empty(CONFIG)  # the end of the run: what is still listed
    if removed or refused:
        print(f"== the run's end: took {len(removed)} out of the Trash, refused {len(refused)}")
    failed = [n for n, rc, _ in results if rc != 0]
    print(f"== all done in {mins(time.monotonic() - start)} ({len(results)} checks, {len(failed)} failed, {len(skipped)} skipped)")
    if times:
        print("  longest: " + ", ".join(f"{n} {mins(s)}" for s, n in sorted(times, reverse=True)[:5]))
    if failed:
        print("  failed: " + " ".join(failed))
    changed = [n for n, _, notes in results if any("settings changed" in x for x in notes)]
    if changed:
        print("  left settings changed (put back): " + " ".join(changed))
    for n, why in skipped:
        print(f"  skipped {n}: {why}")
    with open(os.path.join(S, "summary.txt"), "w", encoding="utf-8") as f:
        for n, rc, notes in results:
            f.write(f"{'PASS' if rc == 0 else 'FAIL'} {n}{'; ' + '; '.join(notes) if notes else ''}\n")
        for n, why in skipped:
            f.write(f"SKIP {n}: {why}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
