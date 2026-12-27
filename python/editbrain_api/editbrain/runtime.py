"""Where the engine listens, and connecting to it, as each system has it (the engine's
side: crates/platform, its paths and ipc modules).

On Unix the engine's socket is $EDITBRAIN_SOCKET, else $XDG_RUNTIME_DIR/editbrain/
engine.sock (an XDG_RUNTIME_DIR that isn't an absolute path ignored), else the same in
the temporary folder ($TMPDIR, else /tmp), as the engine finds it.

On Windows the engine listens on a named pipe named from that path (pipe_name, the same
as crates/platform's ipc::pipe_name), opened here as a file: connect() gives an object
with the few socket calls the client makes (sendall, recv, shutdown, close). A
connection is written and read in turn, never at once from two threads, as the client
does: Windows serializes the two on a pipe opened this way.
"""

import io
import os
import socket
import sys
import tempfile
import time


def runtime_dir():
    """This login's folder for sockets: $XDG_RUNTIME_DIR, else the temporary folder."""
    d = os.environ.get("XDG_RUNTIME_DIR", "")
    return d if os.path.isabs(d) else tempfile.gettempdir()


def default_socket():
    """$EDITBRAIN_SOCKET if set (the checks' own engine), else the user's engine's."""
    if os.environ.get("EDITBRAIN_SOCKET"):
        return os.environ["EDITBRAIN_SOCKET"]
    return os.path.join(runtime_dir(), "editbrain", "engine.sock")


def users_socket():
    """The user's own engine's socket: where it listens when EDITBRAIN_SOCKET isn't set."""
    return os.path.join(runtime_dir(), "editbrain", "engine.sock")


def guard_checks(path):
    """A check (a script named *_check.py) may reach an engine only when a check runner
    started it (scripts/all_checks.sh, scripts/windows_checks.py): with EDITBRAIN_CHECKS=1
    and the run's own EDITBRAIN_SOCKET, and never the user's own engine's socket. Started
    any other way it stops here, saying why, before it can open, close or change anything
    of the user's (a run by hand would close the project they have open)."""
    import sys
    script = os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if not script.endswith("_check.py"):
        return
    why = None
    if os.environ.get("EDITBRAIN_CHECKS") != "1" or not os.environ.get("EDITBRAIN_SOCKET"):
        why = "checks run only from a check runner (scripts/all_checks.sh, or scripts\\windows_checks.py on Windows), on an engine of their own"  # not text
    elif os.path.normcase(os.path.abspath(str(path))) == os.path.normcase(os.path.abspath(users_socket())):
        why = "that is the user's own engine's socket; checks use the run's own"  # not text
    if why:
        raise SystemExit(f"{script}: not run: {why}")  # not text


def monotonic():
    """Seconds on the engine's clock (its events' at_us / 1e6): the system's monotonic
    clock, which every process reads the same. On Linux that is time.monotonic; on Windows
    the performance counter (time.perf_counter), as the engine reads it (platform::time::
    monotonic_us). Windows' time.monotonic is another clock (GetTickCount64, in 15.6 ms
    steps), seconds apart from it on a machine that has slept: a playhead moved on from an
    event's time by it stood at the timeline's start, then ran behind the picture. On macOS
    it is clock_gettime's CLOCK_MONOTONIC, as the engine reads it: macOS's time.monotonic
    is another clock (mach_absolute_time), seconds apart from it and drifting, and a
    playhead moved on by it ran that far ahead of the picture while playing."""
    if os.name == "nt":
        return time.perf_counter()
    if sys.platform == "darwin":
        return time.clock_gettime(time.CLOCK_MONOTONIC)
    return time.monotonic()


def pipe_name(path):
    """The Windows pipe the engine's socket path names: \\\\.\\pipe\\editbrain- and the
    path, its separators and colons as _, the last 200 characters of it if longer."""
    p = "".join("_" if c in "\\/:" else c for c in str(path))
    return r"\\.\pipe\editbrain-" + p[-200:]


class Pipe:
    """A named pipe opened as a file, with the socket calls the client makes."""

    def __init__(self, f):
        self.f = f
        self.timeout = None
        self.closing = False
        self.reading = 0  # reads under way, on any thread

    def sendall(self, data):
        view = memoryview(data)
        while view:
            n = self.f.write(view)
            view = view[n:]

    def recv(self, n, flags=0):
        """Up to `n` bytes (all `n` with socket.MSG_WAITALL, unless the pipe ends), b"" at
        the end; with a timeout set (settimeout), socket.timeout when nothing comes in it."""
        out = b""
        while len(out) < n:
            if self.timeout is not None:
                self._wait_readable(self.timeout)
            self.reading += 1
            try:
                # Closing on another thread: the end, not a read it would have to wait for.
                got = b"" if self.closing else (self.f.read(n - len(out)) or b"")
            except BrokenPipeError:  # the engine closed it: the end, as a socket says it
                got = b""
            except ValueError:  # closed on this side (another thread let it go): the end too
                got = b""
            finally:
                self.reading -= 1
            if not got:
                break
            out += got
            if not flags & getattr(socket, "MSG_WAITALL", 0):
                break
        return out

    def settimeout(self, seconds):
        """As a socket's: reads wait at most `seconds` (None: as long as it takes)."""
        self.timeout = seconds

    def _wait_readable(self, seconds):
        import ctypes
        import msvcrt
        from ctypes import wintypes
        handle = msvcrt.get_osfhandle(self.f.fileno())
        peek = ctypes.windll.kernel32.PeekNamedPipe
        peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        deadline = time.monotonic() + seconds
        while True:
            have = wintypes.DWORD()
            if not peek(handle, None, 0, None, ctypes.byref(have), None) or have.value:
                return  # data, or the pipe ended (the read says which)
            if time.monotonic() >= deadline:
                raise socket.timeout("timed out")  # not text
            time.sleep(0.002)

    def shutdown(self, how):
        """As a socket's: a read waiting on another thread ends (with an OSError) now."""
        self._cancel()

    def close(self):
        # A read still waiting on another thread is ended first: Windows holds the closing of
        # a pipe until its synchronous read returns, which is when the engine next writes
        # (the shell's quit waited on its state stream's reader for up to half an hour).
        # Canceled until no read is left, not once: a reader between two reads when the one
        # cancel came then waited in its next, and the close behind it (stop_engine's shell,
        # 30 minutes in a whole run). A read begun once closing is set doesn't
        # wait (recv), so this ends.
        self.closing = True
        t0 = time.monotonic()
        while self.reading and time.monotonic() - t0 < 2:
            self._cancel()
            time.sleep(0.002)
        self.f.close()

    def _cancel(self):
        """Every read and write waiting on this pipe, on any thread, ended (CancelIoEx).
        Windows' only: elsewhere a Pipe is a check's stand-in, closed as any file is."""
        if os.name != "nt":
            return
        import ctypes
        import msvcrt
        from ctypes import wintypes
        try:
            handle = msvcrt.get_osfhandle(self.f.fileno())
        except (OSError, ValueError):
            return  # closed already
        cancel = ctypes.windll.kernel32.CancelIoEx
        cancel.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        cancel(handle, None)


ERROR_PIPE_BUSY = 231


def connect_pipe(path):
    """The engine's named pipe for `path`, waiting a while every instance is busy (the
    engine makes the next one as it takes a client, so one connecting just then finds none).
    Opened with CreateFileW, which says why it couldn't (the C runtime's open, under
    io.FileIO, says "Invalid argument" for a busy pipe, so the wait never came)."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    GENERIC_READ, GENERIC_WRITE, OPEN_EXISTING = 0x80000000, 0x40000000, 3
    invalid = wintypes.HANDLE(-1).value
    until = time.monotonic() + 5
    while True:
        h = k32.CreateFileW(name := pipe_name(path), GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
        if h != invalid:
            fd = msvcrt.open_osfhandle(h, os.O_RDWR | getattr(os, "O_BINARY", 0))
            return Pipe(io.FileIO(fd, "r+b"))
        err = ctypes.get_last_error()
        if err != ERROR_PIPE_BUSY or time.monotonic() >= until:
            # As io.FileIO would say it (FileNotFoundError for no pipe there, and so on).
            raise ctypes.WinError(err)
        k32.WaitNamedPipeW(name, 200)


def connect(path):
    """A connection to the engine listening at `path`: a socket, or on Windows its pipe.
    A check reaches only the engine its check runner gave it (guard_checks)."""
    guard_checks(path)
    if os.name == "nt":
        return connect_pipe(path)
    if not hasattr(socket, "AF_UNIX"):
        raise OSError("the engine's socket isn't available on this system yet")  # not text
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(path)
    except BaseException:
        s.close()
        raise
    return s


# Processes, as crates/platform's process module has them. On Windows os.kill(pid, 0)
# isn't a question: it ends the process (TerminateProcess), so whether one is running is
# asked of the system, and a group is ended by taskkill, Windows having no signals.

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5


def alive(pid):
    """Whether process `pid` is running (one that isn't ours to look at counts as running)."""
    pid = int(pid)
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return True
        return code.value == STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def started_at(pid):
    """When process `pid` started, as a number that tells it from a later process given
    its pid again, on Windows (its creation time); None if it can't be read, or elsewhere."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *(ctypes.byref(t) for t in times)):
            return None
        return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
    finally:
        k32.CloseHandle(h)


def new_group():
    """Popen's arguments that start a process in a group of its own, for end_group."""
    if os.name == "nt":
        import subprocess
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def end_group(pid, force=False):
    """End the group process `pid` leads (started with new_group): asked to, or made to."""
    if os.name == "nt":
        import subprocess
        subprocess.run(["taskkill", "/T", *(["/F"] if force else []), "/PID", str(int(pid))],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    import signal
    os.killpg(int(pid), signal.SIGKILL if force else signal.SIGTERM)


def exec_again(argv):
    """This process replaced by `argv`. On Windows, where exec starts a new process and
    the old one's parent sees it end, the new one is started and this one exits."""
    if os.name == "nt":
        import subprocess
        subprocess.Popen(argv)
        os._exit(0)
    # macOS, in editbrain.app: the shell is the application's own program, not the Python
    # inside it, and starts again as that (packaging/macos/launcher.c names itself here).
    app = os.environ.get("EDITBRAIN_APP")
    if app and list(argv[1:3]) == ["-m", "editbrain_shell"]:
        argv = [app, *argv[3:]]
    os.execv(argv[0], argv)


MAC = sys.platform == "darwin"


def _xdg(var):
    """$`var` where it names an absolute folder, else None: as crates/platform's paths takes
    the XDG folders (a relative one is not used)."""
    v = os.environ.get(var, "")
    return v if os.path.isabs(v) else None


def config_home():
    """Where settings are kept, as the engine has it (crates/platform's paths::config_home):
    %APPDATA% on Windows, else $XDG_CONFIG_HOME, else ~/Library/Application Support on
    macOS and ~/.config elsewhere. Callers add "editbrain". (folders_check holds this and
    the engine's answer, GetFolders, the same.)"""
    if os.name == "nt" and os.environ.get("APPDATA"):
        return os.environ["APPDATA"]
    return _xdg("XDG_CONFIG_HOME") or os.path.expanduser("~/Library/Application Support" if MAC else "~/.config")  # not text


def plain_output(utf8=True):
    """Make what a program prints safe to print: called first by each program's main.
    Started with no console (Windows' pythonw, as an installed release's shortcut does)
    there is nowhere to print, and writing to nothing would raise: printed to nothing.
    Printing to a file or a pipe on Windows uses the system's code page, which has no
    "▸" or "→": a status line holding one raised and ended the action that said it.
    With `utf8` the text is written as UTF-8 (a log's); without, in the encoding the
    reader expects (a parent reading this program's lines), what it lacks as "?"."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            continue
        try:
            if utf8:
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):  # not a text stream of Python's own
            pass


def state_home():
    """Where logs and what is carried on from a run are kept: %LOCALAPPDATA% on Windows,
    else $XDG_STATE_HOME, else ~/.local/state. Callers add "editbrain". The same on macOS:
    this folder is the interface's and the launcher's own (the engine has none to agree
    with), and the bug notes already kept in it stay found."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return os.environ["LOCALAPPDATA"]
    return os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")


def cache_home():
    """Where what can be made again is kept, as the engine has it (paths::cache_home):
    %LOCALAPPDATA% on Windows, else $XDG_CACHE_HOME, else ~/Library/Caches on macOS and
    ~/.cache elsewhere. Callers add "editbrain"."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return os.environ["LOCALAPPDATA"]
    return _xdg("XDG_CACHE_HOME") or os.path.expanduser("~/Library/Caches" if MAC else "~/.cache")


def cache_dir():
    """editbrain's own cache folder, as the engine has it (shared::cache_root):
    $EDITBRAIN_CACHE, else cache_home()'s "editbrain"."""
    return os.environ.get("EDITBRAIN_CACHE") or os.path.join(cache_home(), "editbrain")


def data_home():
    """Where editbrain's data that isn't settings is kept (tools' environments, models), as
    the engine has it (crates/platform's paths::data_home): %LOCALAPPDATA% on Windows, else
    $XDG_DATA_HOME, else ~/Library/Application Support on macOS and ~/.local/share
    elsewhere. Callers add "editbrain"."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return os.environ["LOCALAPPDATA"]
    return _xdg("XDG_DATA_HOME") or os.path.expanduser("~/Library/Application Support" if MAC else "~/.local/share")  # not text


def memory_bytes():
    """The machine's memory, bytes, or None if it can't be read: Linux's /proc/meminfo
    (MemTotal), macOS's sysctl hw.memsize, Windows' GlobalMemoryStatusEx."""
    import sys
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        return None
    import ctypes
    if sys.platform == "darwin":
        size, n = ctypes.c_uint64(0), ctypes.c_size_t(8)
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        if libc.sysctlbyname(b"hw.memsize", ctypes.byref(size), ctypes.byref(n), None, ctypes.c_size_t(0)) == 0:
            return size.value
        return None
    if os.name == "nt":
        class Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32), ("ullTotalPhys", ctypes.c_uint64),
                        ("ullAvailPhys", ctypes.c_uint64), ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64), ("ullAvailExtendedVirtual", ctypes.c_uint64)]
        st = Status(dwLength=ctypes.sizeof(Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return st.ullTotalPhys
    return None


def _registry(key, name):
    """A text value of Windows' registry under HKEY_LOCAL_MACHINE, or ""."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            return str(winreg.QueryValueEx(k, name)[0]).strip()
    except Exception:  # noqa: BLE001  (not there, or not Windows)
        return ""


def _sysctl(name):
    """A text value of macOS's sysctl, or ""."""
    import subprocess
    try:
        return subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def processor():
    """The processor's name as its maker gives it ("" if it can't be read), for saying
    what a machine is: a bug note's, never anything decided by it."""
    import sys
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    if line.lower().startswith(("model name", "hardware")):
                        return " ".join(line.split(":", 1)[1].split())
        except (OSError, IndexError):
            pass
        return ""
    if sys.platform == "darwin":
        return _sysctl("machdep.cpu.brand_string")
    return _registry(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")


def machine_model():
    """The computer's maker and model as its firmware gives them ("" if it gives none or
    a filler): never its name on the network, which is its owner's."""
    import sys
    if sys.platform.startswith("linux"):
        parts = []
        for name in ("sys_vendor", "product_name"):
            try:
                with open(f"/sys/class/dmi/id/{name}", encoding="utf-8") as f:
                    parts.append(f.read().strip())
            except OSError:
                parts.append("")
    elif sys.platform == "darwin":
        parts = ["Apple", _sysctl("hw.model")]  # not text
    else:
        parts = [_registry(r"HARDWARE\DESCRIPTION\System\BIOS", n) for n in ("SystemManufacturer", "SystemProductName")]
    filler = ("", "to be filled by o.e.m.", "system manufacturer", "system product name", "default string", "unknown")  # not text
    parts = [p for p in parts if p.lower() not in filler]
    return " ".join(parts) if len(parts) > 1 or (parts and parts[0] != "Apple") else ""


def root():
    """This copy of editbrain's folder: a checkout, or an installed release."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def programs():
    """Where this copy's own programs are (the engine, its helpers, the viewer library): a
    release's bin folder, else a checkout's build (target/release). docs/releases.md."""
    bin_ = os.path.join(root(), "bin")
    return bin_ if os.path.isdir(bin_) else os.path.join(root(), "target", "release")


def program(name):
    """One of editbrain's own programs by name (a release's or a checkout's build, a debug
    build after that), else that name on the PATH, else None."""
    import shutil
    exe = name + (".exe" if os.name == "nt" else "")
    for d in (programs(), os.path.join(root(), "target", "debug")):
        if os.path.exists(os.path.join(d, exe)):
            return os.path.join(d, exe)
    return shutil.which(name)


def venv_python(venv):
    """A Python environment's interpreter in folder `venv`: venv/bin/python, or on Windows
    venv/Scripts/python.exe (as crates/platform's paths::venv_python)."""
    return venv_program(venv, "python")


def venv_program(venv, name):
    """A program a Python environment in folder `venv` installs (pip, piper): venv/bin/<name>,
    or on Windows venv/Scripts/<name>.exe."""
    if os.name == "nt":
        return os.path.join(venv, "Scripts", name + ".exe")
    return os.path.join(venv, "bin", name)


# PyPI's torch for Windows is built for the CPU only, where Linux's is CUDA 12.8's: there the
# torch packages a requirements file pins are installed first from PyTorch's own index for
# that CUDA, and the file then finds them (torch==2.10.0 is met by 2.10.0+cu128).
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
TORCH_PACKAGES = ("torch", "torchvision", "torchaudio")


def cuda_torch(requirements):
    """[pip's arguments] that install the torch packages `requirements` pins as CUDA's builds
    (--index-url ... torch==2.10.0+cu128 ...) before the file itself, or [] where PyPI's are
    CUDA's already (Linux) or it pins none. Asked for by name, so a CPU build already there
    is replaced."""
    if os.name != "nt":
        return []
    pins = []
    with open(requirements, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if "==" in line and line.split("==", 1)[0].strip().lower() in TORCH_PACKAGES:
                pins.append(line + "+" + TORCH_INDEX.rsplit("/", 1)[1])
    return ["--index-url", TORCH_INDEX] + pins if pins else []


def close_windows(pid):
    """Ask process `pid` to close as its user would, by closing its windows (WM_CLOSE to
    each visible top-level one), on Windows, where there is no SIGTERM to send: whether it
    had any. Elsewhere nothing is done (False): send it SIGTERM."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    WM_CLOSE = 0x0010
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    # The process and those it started: a venv's python.exe is a launcher, the program's
    # windows its child's.
    family = {int(pid)} | descendants(pid)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in family and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):  # GW_OWNER: top-level only
            found.append(hwnd)
        return True

    user32.EnumWindows(proc(each), 0)
    for hwnd in found:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return bool(found)


def descendants(pid):
    """The processes process `pid` started, and theirs, on Windows (a snapshot of every
    process's parent); elsewhere none."""
    if os.name != "nt":
        return set()
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return set()
    parents = {}
    try:
        e = Entry()
        e.dwSize = ctypes.sizeof(Entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            parents[e.th32ProcessID] = e.th32ParentProcessID
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    out, frontier = set(), {int(pid)}
    while frontier:
        frontier = {c for c, p in parents.items() if p in frontier and c not in out and c != int(pid)}
        out |= frontier
    return out
