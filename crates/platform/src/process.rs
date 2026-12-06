//! Processes: helpers started (FFmpeg, the plugin host, the Python workers), signaled,
//! looked for; this process's own limits.

use std::process::Command;

/// What a helper process is started with (`helper`).
#[derive(Clone, Copy, Debug, Default)]
pub struct Helper {
    /// At the lowest priority (nice 19): it gives way to everything the user does.
    pub low_priority: bool,
    /// In a process group of its own, so it and anything it starts can be paused, resumed
    /// or stopped together (`signal_group`, with the child's pid as the group).
    pub own_group: bool,
    /// Killed when the engine ends, however it ends (Linux: PR_SET_PDEATHSIG; Windows: in
    /// the engine's job object from its first instruction, by `spawn`).
    pub die_with_parent: bool,
    /// This file descriptor of ours given to it as its fd 3 (Unix only): a pipe or a
    /// socket end it reads or talks on.
    pub fd3: Option<i32>,
}

/// The first argument of this program started as a helper's first stage (`helper_stage`).
#[cfg(target_os = "linux")]
const STAGE: &str = "--editbrain-helper-stage";

/// The niceness a staged helper sets on itself, passed to its first stage by `spawn`.
#[cfg(target_os = "linux")]
const NICE_VAR: &str = "EDITBRAIN_HELPER_NICE";

/// Whether this program answers to STAGE (it called `helper_stage`).
#[cfg(target_os = "linux")]
static STAGED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// The first thing a program's main calls if it starts helpers from a process holding much
/// memory (the engine). Started as a helper's first stage (by `helper`), this sets up what
/// the helper was asked to be and becomes it, never returning; otherwise it notes that
/// helpers can be started this way.
///
/// Why: set up between fork and exec (as `helper` does without this), a helper needs a
/// true fork, which copies the starter's page tables with its memory map locked: every
/// thread that touches new memory waits. Measured in an engine holding 5 GB:
/// the picture thread held 70 to 100 ms at each of a sequence's sixteen plugin hosts (53
/// missed refreshes; 8 s of sound rendered in 3.6 s against 1.4 s in a fresh engine). A
/// program started with nothing to do in between is spawned without that copy.
pub fn helper_stage() {
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::process::CommandExt;
        let mut args = std::env::args_os();
        let _ = args.next();
        if args.next().as_deref() != Some(std::ffi::OsStr::new(STAGE)) {
            STAGED.store(true, std::sync::atomic::Ordering::Relaxed);
            // Made now, from the main thread: at the process's own niceness, not that of
            // whichever thread (perhaps one lowered to 19) would first ask for a helper.
            let _ = lasting_thread();
            return;
        }
        let spec = args.next().and_then(|s| s.into_string().ok()).unwrap_or_default();
        let Some(program) = args.next() else { std::process::exit(127) };
        let mut keep = 3;
        // SAFETY: plain system calls on this new process, which has one thread.
        unsafe {
            for part in spec.split(',') {
                match part.split_once('=').unwrap_or((part, "")) {
                    ("nice", _) => {
                        libc::setpriority(libc::PRIO_PROCESS, 0, 19);
                    }
                    ("group", _) => {
                        libc::setpgid(0, 0);
                    }
                    ("die", _) => {
                        libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL);
                    }
                    ("fd3", n) => {
                        let fd: i32 = n.parse().unwrap_or(-1);
                        // dup2 to itself keeps close-on-exec: clear it either way.
                        if libc::dup2(fd, 3) < 0 || libc::fcntl(3, libc::F_SETFD, 0) < 0 {
                            eprintln!("starting {}: its fd 3: {}", program.to_string_lossy(), std::io::Error::last_os_error());
                            std::process::exit(127);
                        }
                        keep = 4;
                    }
                    _ => {}
                }
            }
            // The niceness of the thread that asked for it (`spawn`), 19 at least if asked.
            if let Some(n) = std::env::var(NICE_VAR).ok().and_then(|n| n.parse::<i32>().ok()) {
                libc::setpriority(libc::PRIO_PROCESS, 0, n);
            }
            // Nothing else of the starter's comes along (what was open for it to inherit
            // while another helper started).
            libc::syscall(libc::SYS_close_range, keep as libc::c_uint, libc::c_uint::MAX, 0 as libc::c_uint);
        }
        let e = Command::new(&program).args(args).env_remove(NICE_VAR).exec();
        eprintln!("starting {}: {e}", program.to_string_lossy());
        std::process::exit(127);
    }
}

/// Set up `cmd` to start as `h` asks. Call before saying where its stdin, stdout and stderr
/// go: in a program that called `helper_stage`, `cmd` is made again as that first stage
/// (its program, arguments, environment and folder kept). Start it with `spawn` or `output`
/// and the same `h`, never `Command::spawn`: on Windows a helper that dies with the engine
/// is created suspended, and only `spawn` puts it in the engine's job object and lets it run.
pub fn helper(cmd: &mut Command, h: Helper) {
    #[cfg(target_os = "linux")]
    if STAGED.load(std::sync::atomic::Ordering::Relaxed) {
        let mut spec: Vec<String> = Vec::new();
        if h.low_priority {
            spec.push("nice".into());
        }
        if h.own_group {
            spec.push("group".into());
        }
        if h.die_with_parent {
            spec.push("die".into());
        }
        if let Some(fd) = h.fd3 {
            // Inherited by the first stage, which makes it fd 3 and closes this one; the
            // caller closes its own as soon as the helper is started.
            // SAFETY: fcntl on a descriptor the caller holds.
            unsafe { libc::fcntl(fd, libc::F_SETFD, 0) };
            spec.push(format!("fd3={fd}"));
        }
        let mut staged = Command::new("/proc/self/exe");
        staged.arg(STAGE).arg(spec.join(",")).arg(cmd.get_program()).args(cmd.get_args());
        for (k, v) in cmd.get_envs() {
            match v {
                Some(v) => staged.env(k, v),
                None => staged.env_remove(k),
            };
        }
        if let Some(dir) = cmd.get_current_dir() {
            staged.current_dir(dir);
        }
        *cmd = staged;
        return;
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        // SAFETY: only async-signal-safe calls run between fork and exec.
        unsafe {
            cmd.pre_exec(move || {
                if h.low_priority {
                    libc::setpriority(libc::PRIO_PROCESS, 0, 19);
                }
                if h.own_group {
                    libc::setpgid(0, 0);
                }
                #[cfg(target_os = "linux")]
                if h.die_with_parent {
                    libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL);
                }
                if let Some(fd) = h.fd3 {
                    // dup2 to itself keeps close-on-exec: clear it either way.
                    if libc::dup2(fd, 3) < 0 || libc::fcntl(3, libc::F_SETFD, 0) < 0 {
                        return Err(std::io::Error::last_os_error());
                    }
                }
                Ok(())
            });
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        const IDLE_PRIORITY_CLASS: u32 = 0x0000_0040;
        const CREATE_SUSPENDED: u32 = 0x0000_0004;
        let mut flags = 0;
        if h.own_group {
            flags |= CREATE_NEW_PROCESS_GROUP;
        }
        if h.low_priority {
            flags |= IDLE_PRIORITY_CLASS;
        }
        // A job object takes a process, not a command: made suspended, so it runs nothing
        // (and starts nothing of its own) before `spawn` has put it in the engine's job.
        if h.die_with_parent {
            flags |= CREATE_SUSPENDED;
        }
        cmd.creation_flags(flags);
    }
}

/// Start `cmd`, set up by `helper` with this same `h`. On Windows a helper that dies with
/// the engine is put in the engine's job object before it runs, then let run; what it
/// starts itself is in the job too. On Linux one is started from a thread kept for the
/// engine's life, at the niceness of the thread asking (19 at least with `low_priority`),
/// as a helper started from the asking thread would have been.
pub fn spawn(cmd: &mut Command, h: Helper) -> std::io::Result<std::process::Child> {
    #[cfg(target_os = "linux")]
    if h.die_with_parent {
        if let Some(n) = crate::thread::nice() {
            let n = if h.low_priority { n.max(19) } else { n };
            if STAGED.load(std::sync::atomic::Ordering::Relaxed) {
                cmd.env(NICE_VAR, n.to_string());
            } else {
                use std::os::unix::process::CommandExt;
                // SAFETY: setpriority is async-signal-safe; it runs between fork and exec.
                unsafe {
                    cmd.pre_exec(move || {
                        libc::setpriority(libc::PRIO_PROCESS, 0, n);
                        Ok(())
                    });
                }
            }
        }
        return from_lasting_thread(cmd);
    }
    let child = cmd.spawn()?;
    #[cfg(windows)]
    if h.die_with_parent {
        adopt(&child);
        if let Err(e) = win::run_suspended(&child) {
            let mut child = child;
            let _ = child.kill();
            let _ = child.wait();
            return Err(e);
        }
    }
    #[cfg(not(windows))]
    let _ = h;
    Ok(child)
}

/// Linux: `cmd` spawned from a thread kept for the engine's life. PR_SET_PDEATHSIG fires
/// when the thread that started a helper ends, not its process: a worker kept between jobs,
/// started from a job's thread, was killed as that thread ended.
#[cfg(target_os = "linux")]
fn from_lasting_thread(cmd: &mut Command) -> std::io::Result<std::process::Child> {
    use std::sync::mpsc::channel;
    let gone = || std::io::Error::other("the thread helpers are started from is gone");
    let (back, got) = channel();
    let asked = std::mem::replace(cmd, Command::new(""));
    lasting_thread().lock().unwrap_or_else(|e| e.into_inner()).send((asked, back)).map_err(|_| gone())?;
    let (c, child) = got.recv().map_err(|_| gone())?;
    *cmd = c;
    child
}

/// What the lasting thread is asked: a command to start, and where its child goes back.
#[cfg(target_os = "linux")]
type Asked = (Command, std::sync::mpsc::Sender<(Command, std::io::Result<std::process::Child>)>);

/// The thread helpers that die with the engine are started from, made the first time it
/// is wanted (`helper_stage` wants it at once, from the main thread) and never ending.
#[cfg(target_os = "linux")]
fn lasting_thread() -> &'static std::sync::Mutex<std::sync::mpsc::Sender<Asked>> {
    use std::sync::{Mutex, OnceLock, mpsc::channel};
    static TO: OnceLock<Mutex<std::sync::mpsc::Sender<Asked>>> = OnceLock::new();
    TO.get_or_init(|| {
        let (tx, rx) = channel::<Asked>();
        // Never ends: TO keeps its sender for the life of the process.
        let _ = std::thread::Builder::new().name("helpers".into()).spawn(move || {
            for (mut c, back) in rx {
                let got = c.spawn();
                let _ = back.send((c, got));
            }
        });
        Mutex::new(tx)
    })
}

/// `spawn`, then run to its end, as `Command::output`: its stdout and stderr as it was told
/// (piped to be read).
pub fn output(cmd: &mut Command, h: Helper) -> std::io::Result<std::process::Output> {
    spawn(cmd, h)?.wait_with_output()
}

/// A Windows helper put in the engine's job object, made once and set to end its processes
/// when the engine ends (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: the engine holds its only
/// handle, which Windows closes however the engine ends). Linux's is set as it starts.
#[cfg(windows)]
fn adopt(child: &std::process::Child) {
    {
        use std::os::windows::io::AsRawHandle;
        use std::sync::OnceLock;
        use windows_sys::Win32::System::JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation, SetInformationJobObject,
        };
        /// The job's handle, as a number (a raw handle isn't Sync); 0 if it couldn't be made.
        static JOB: OnceLock<usize> = OnceLock::new();
        let job = *JOB.get_or_init(|| {
            // SAFETY: a new unnamed job object; its limits set from a zeroed structure.
            unsafe {
                let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if job.is_null() {
                    return 0;
                }
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info as *const _ as *const _, std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32);
                job as usize
            }
        });
        if job != 0 {
            // SAFETY: the job made above, kept for the engine's life; the child's own handle.
            unsafe { AssignProcessToJobObject(job as _, child.as_raw_handle() as _) };
        }
    }
}

/// Whether a helper can be given one of our files as its fd 3 here.
pub fn can_pass_fd3() -> bool {
    cfg!(unix)
}

/// What a process can be told.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Signal {
    /// Held still (paused), until `Continue`.
    Stop,
    Continue,
    /// Asked to end.
    Terminate,
    /// Ended at once.
    Kill,
}

#[cfg(unix)]
fn raw(s: Signal) -> libc::c_int {
    match s {
        Signal::Stop => libc::SIGSTOP,
        Signal::Continue => libc::SIGCONT,
        Signal::Terminate => libc::SIGTERM,
        Signal::Kill => libc::SIGKILL,
    }
}

/// Send `s` to process `pid`.
///
/// On Windows, which has no signals: `Stop` suspends every thread of the process
/// (NtSuspendProcess) and `Continue` resumes them (NtResumeProcess). As with SIGSTOP, a
/// process stopped twice needs one `Continue` (which processes are stopped is kept here,
/// each by its pid and its start, so a pid used again isn't taken for the old one), and a
/// `Continue` to one not stopped does nothing. `Terminate` and `Kill` both end it at once
/// (TerminateProcess): a console helper has no gentler way that reaches it from here.
pub fn signal(pid: u32, s: Signal) -> std::io::Result<()> {
    #[cfg(unix)]
    {
        // SAFETY: kill has no memory effects.
        if unsafe { libc::kill(pid as libc::pid_t, raw(s)) } == 0 { Ok(()) } else { Err(std::io::Error::last_os_error()) }
    }
    #[cfg(windows)]
    {
        win::signal(pid, s)
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = (pid, s);
        Err(crate::unsupported("signaling a process"))
    }
}

/// Send `s` to a helper started as one program: process `pid`, and on Windows every
/// process under it too. On Unix that is `signal`: a Python environment's `python` is
/// the interpreter itself. On Windows it can be a launcher that starts the interpreter as
/// its child (uv's `Scripts\python.exe`), so stopping the launcher alone left the helper
/// running (a pass held while a monitor played went on finding frames). The helper's own
/// failure is the error.
pub fn signal_tree(pid: u32, s: Signal) -> std::io::Result<()> {
    #[cfg(windows)]
    {
        let below = win::descendants(pid);
        win::signal(pid, s)?;
        for p in below {
            let _ = win::signal(p, s);
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        signal(pid, s)
    }
}

/// Send `s` to every process in group `group` (a helper started with `own_group`: its
/// pid).
pub fn signal_group(group: u32, s: Signal) -> std::io::Result<()> {
    #[cfg(unix)]
    {
        // SAFETY: killpg has no memory effects.
        if unsafe { libc::killpg(group as libc::pid_t, raw(s)) } == 0 { Ok(()) } else { Err(std::io::Error::last_os_error()) }
    }
    #[cfg(windows)]
    {
        // The helper and every process under it, as its group is on Unix (Windows' process
        // groups carry console events, not this).
        signal_tree(group, s)
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = (group, s);
        Err(crate::unsupported("signaling a process group"))
    }
}

/// Windows' half of `signal` and `signal_group`.
#[cfg(windows)]
mod win {
    use std::collections::{HashMap, HashSet};
    use std::io;
    use std::sync::Mutex;

    use windows_sys::Win32::Foundation::{CloseHandle, FILETIME, HANDLE, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::System::Diagnostics::ToolHelp::{CreateToolhelp32Snapshot, PROCESSENTRY32W, Process32FirstW, Process32NextW, TH32CS_SNAPPROCESS};
    use windows_sys::Win32::System::Threading::{GetProcessTimes, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SUSPEND_RESUME, PROCESS_TERMINATE, TerminateProcess};

    use super::Signal;

    #[link(name = "ntdll")]
    unsafe extern "system" {
        fn NtSuspendProcess(process: HANDLE) -> i32;
        fn NtResumeProcess(process: HANDLE) -> i32;
    }

    /// Processes stopped by us: (pid, when it started).
    static STOPPED: Mutex<Option<HashSet<(u32, u64)>>> = Mutex::new(None);

    struct Opened(HANDLE);

    impl Drop for Opened {
        fn drop(&mut self) {
            // SAFETY: a handle we opened, closed once.
            unsafe { CloseHandle(self.0) };
        }
    }

    fn open(pid: u32, access: u32) -> io::Result<Opened> {
        // SAFETY: a plain open; the handle is closed by Opened.
        let h = unsafe { OpenProcess(access | PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
        if h.is_null() { Err(io::Error::last_os_error()) } else { Ok(Opened(h)) }
    }

    /// When the process started (its creation time): it tells it from a later one with its pid.
    fn started(h: &Opened) -> u64 {
        let z = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
        let (mut c, mut e, mut k, mut u) = (z, z, z, z);
        // SAFETY: the process's own handle; the times are written.
        unsafe { GetProcessTimes(h.0, &mut c, &mut e, &mut k, &mut u) };
        (c.dwHighDateTime as u64) << 32 | c.dwLowDateTime as u64
    }

    fn nt(status: i32) -> io::Result<()> {
        if status >= 0 { Ok(()) } else { Err(io::Error::other(format!("NTSTATUS {status:#x}"))) }
    }

    /// Let a child made suspended (CREATE_SUSPENDED) run: its first thread resumed.
    pub fn run_suspended(child: &std::process::Child) -> io::Result<()> {
        use std::os::windows::io::AsRawHandle;
        // SAFETY: the child's own handle, held by `child`, which CreateProcess gave every right.
        nt(unsafe { NtResumeProcess(child.as_raw_handle() as HANDLE) })
    }

    pub fn signal(pid: u32, s: Signal) -> io::Result<()> {
        let access = match s {
            Signal::Stop | Signal::Continue => PROCESS_SUSPEND_RESUME,
            Signal::Terminate | Signal::Kill => PROCESS_TERMINATE,
        };
        let h = open(pid, access)?;
        let key = (pid, started(&h));
        let mut stopped = STOPPED.lock().unwrap();
        let stopped = stopped.get_or_insert_with(HashSet::new);
        match s {
            Signal::Stop => {
                if stopped.contains(&key) {
                    return Ok(());
                }
                // SAFETY: the process's own handle, opened to suspend it.
                nt(unsafe { NtSuspendProcess(h.0) })?;
                stopped.insert(key);
            }
            Signal::Continue => {
                if stopped.remove(&key) {
                    // SAFETY: as above, to resume it.
                    nt(unsafe { NtResumeProcess(h.0) })?;
                }
            }
            Signal::Terminate | Signal::Kill => {
                stopped.remove(&key);
                // SAFETY: the process's own handle, opened to end it.
                if unsafe { TerminateProcess(h.0, 1) } == 0 {
                    return Err(io::Error::last_os_error());
                }
            }
        }
        Ok(())
    }

    /// Every process started (directly or not) by `pid` and still running, parents first.
    pub fn descendants(pid: u32) -> Vec<u32> {
        // SAFETY: a snapshot of the processes, read and closed here.
        let snap = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
        if snap == INVALID_HANDLE_VALUE {
            return Vec::new();
        }
        let snap = Opened(snap);
        let mut children: HashMap<u32, Vec<u32>> = HashMap::new();
        // SAFETY: PROCESSENTRY32W is plain data; its size set as the call asks.
        let mut e: PROCESSENTRY32W = unsafe { std::mem::zeroed() };
        e.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
        // SAFETY: the snapshot's own handle; e is written.
        let mut more = unsafe { Process32FirstW(snap.0, &mut e) } != 0;
        while more {
            if e.th32ProcessID != e.th32ParentProcessID {
                children.entry(e.th32ParentProcessID).or_default().push(e.th32ProcessID);
            }
            // SAFETY: as above.
            more = unsafe { Process32NextW(snap.0, &mut e) } != 0;
        }
        // A parent's pid can belong to a process started after it ended: only processes
        // started after `pid` count as its own.
        let since = open(pid, 0).map(|h| started(&h)).unwrap_or(0);
        let mut out = Vec::new();
        let mut todo = vec![pid];
        while let Some(p) = todo.pop() {
            for &c in children.get(&p).map_or(&[][..], Vec::as_slice) {
                if out.contains(&c) || c == pid {
                    continue;
                }
                if open(c, 0).is_ok_and(|h| started(&h) >= since) {
                    out.push(c);
                    todo.push(c);
                }
            }
        }
        out
    }
}

/// The folder plugin hosts run in: a throwaway one of this process's own in the
/// system's temporary folder, so whatever a plugin writes beside itself (logs, mostly)
/// lands there and not where editbrain was started. Made at the first asking, when the
/// ones left by processes no longer running are removed. The temporary folder itself
/// if it cannot be made.
pub fn plugin_folder() -> std::path::PathBuf {
    static FOLDER: std::sync::OnceLock<std::path::PathBuf> = std::sync::OnceLock::new();
    FOLDER
        .get_or_init(|| {
            const START: &str = "editbrain-plugins-";
            let temp = std::env::temp_dir();
            if let Ok(dir) = std::fs::read_dir(&temp) {
                for e in dir.flatten() {
                    let name = e.file_name();
                    if let Some(pid) = name.to_str().and_then(|n| n.strip_prefix(START)).and_then(|p| p.parse::<u32>().ok()) {
                        if !alive(pid) {
                            let _ = std::fs::remove_dir_all(e.path());
                        }
                    }
                }
            }
            let mine = temp.join(format!("{START}{}", std::process::id()));
            if std::fs::create_dir_all(&mine).is_ok() { mine } else { temp }
        })
        .clone()
}

/// Whether process `pid` is there (one of another user's counts).
pub fn alive(pid: u32) -> bool {
    #[cfg(unix)]
    {
        // SAFETY: signal 0 only checks.
        unsafe { libc::kill(pid as libc::pid_t, 0) == 0 || std::io::Error::last_os_error().raw_os_error() == Some(libc::EPERM) }
    }
    #[cfg(windows)]
    {
        use windows_sys::Win32::Foundation::{CloseHandle, ERROR_ACCESS_DENIED, GetLastError, STILL_ACTIVE};
        use windows_sys::Win32::System::Threading::{GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};
        // SAFETY: the handle is checked, read and closed.
        unsafe {
            let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if h.is_null() {
                // One this user may not look at is there.
                return GetLastError() == ERROR_ACCESS_DENIED;
            }
            let mut code = 0u32;
            let read = GetExitCodeProcess(h, &mut code) != 0;
            CloseHandle(h);
            !read || code == STILL_ACTIVE as u32
        }
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = pid;
        true // not known: taken as there, so nothing it holds is taken from it
    }
}

/// On a machine with more than one socket, keep the kernel from moving this process's
/// memory between them by itself (Linux's automatic NUMA balancing): it unmaps pages to
/// see who touches them and copies them across, on the threads that touch them. Measured
/// on two Xeon 6230s, five layers playing: up to 1.6 million such faults a
/// run and a frame's copy to the GPU's staging taking 8 to 14 ms in five runs of eight,
/// against 4.4 ms at most in eight with this; one dropped frame in a suite. Memory is
/// still given from the socket of the thread that first touches it. Called before any
/// thread starts (threads inherit it); true where it was set.
pub fn keep_memory_where_it_is() -> bool {
    #[cfg(target_os = "linux")]
    {
        const MPOL_LOCAL: libc::c_long = 4;
        // SAFETY: no pointers are read with an empty node mask.
        unsafe { libc::syscall(libc::SYS_set_mempolicy, MPOL_LOCAL, std::ptr::null::<libc::c_ulong>(), 0 as libc::c_ulong) == 0 }
    }
    #[cfg(not(target_os = "linux"))]
    {
        false
    }
}

/// As many open files as this process may have, raised to the most allowed (children
/// inherit it): (the limit now, the most allowed); None where there's no such limit.
pub fn raise_open_files() -> Option<(u64, u64)> {
    #[cfg(unix)]
    {
        // SAFETY: getrlimit and setrlimit only read and write the structs given.
        unsafe {
            let mut lim = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
            if libc::getrlimit(libc::RLIMIT_NOFILE, &mut lim) != 0 {
                return None;
            }
            if lim.rlim_cur < lim.rlim_max {
                let want = libc::rlimit { rlim_cur: lim.rlim_max, rlim_max: lim.rlim_max };
                if libc::setrlimit(libc::RLIMIT_NOFILE, &want) == 0 {
                    lim = want;
                }
            }
            Some((lim.rlim_cur as u64, lim.rlim_max as u64))
        }
    }
    #[cfg(not(unix))]
    {
        None
    }
}

/// End this process at once with `code`, running no destructors or exit handlers.
pub fn exit_now(code: i32) -> ! {
    #[cfg(unix)]
    {
        // SAFETY: _exit never returns.
        unsafe { libc::_exit(code) }
    }
    #[cfg(not(unix))]
    {
        std::process::exit(code)
    }
}

/// Give memory freed back to the system (glibc keeps it otherwise); nothing elsewhere.
pub fn trim_heap() {
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    // SAFETY: malloc_trim has no preconditions.
    unsafe {
        libc::malloc_trim(0);
    }
}

/// No core dump (and no desktop notice of one) if this process crashes: the plugin host,
/// whose crashes the engine reports itself. Nothing elsewhere.
pub fn not_dumpable() {
    #[cfg(target_os = "linux")]
    // SAFETY: prctl with these arguments has no memory effects.
    unsafe {
        libc::prctl(libc::PR_SET_DUMPABLE, 0);
    }
}

#[cfg(test)]
mod source_tests {
    /// Every helper that dies with the engine is started by `spawn` or `output`: on Windows
    /// one started by `Command::spawn` would never run (made suspended) nor be in the job.
    /// In a file that sets one up, a command is started only through them, but for one made
    /// and started in the same statement (never set up as a helper).
    #[test]
    fn helpers_that_die_with_the_engine_are_started_by_spawn() {
        let crates = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let mut bad = Vec::new();
        let mut files = 0;
        let mut dirs = vec![crates.to_path_buf()];
        while let Some(d) = dirs.pop() {
            for e in std::fs::read_dir(&d).unwrap().flatten() {
                let p = e.path();
                if p.is_dir() {
                    if p.file_name().is_some_and(|n| n != "target") {
                        dirs.push(p);
                    }
                    continue;
                }
                if p.extension().is_none_or(|x| x != "rs") || p.ends_with("platform/src/process.rs") {
                    continue;
                }
                let text = std::fs::read_to_string(&p).unwrap();
                if !text.contains("die_with_parent: true") {
                    continue;
                }
                files += 1;
                let lines: Vec<&str> = text.lines().collect();
                for (n, line) in lines.iter().enumerate() {
                    if ![".spawn()", ".output()", ".status()"].iter().any(|s| line.contains(s)) {
                        continue;
                    }
                    // The statement it ends: back to the line after the one before it ended.
                    let mut first = n;
                    while first > 0 && !lines[first - 1].trim_end().ends_with([';', '{', '}']) {
                        first -= 1;
                    }
                    if !lines[first..=n].iter().any(|l| l.contains("Command::new(")) {
                        bad.push(format!("{}:{}: {}", p.display(), n + 1, line.trim()));
                    }
                }
            }
        }
        assert!(files >= 5, "the files that start helpers found ({files})");
        assert!(bad.is_empty(), "started without platform::process::spawn or output:\n{}", bad.join("\n"));
    }
}

#[cfg(all(test, target_os = "linux"))]
mod linux_tests {
    use super::{Helper, helper, spawn};
    use std::time::Duration;

    /// A helper that dies with the engine outlives the thread that started it (a worker kept
    /// between jobs, started from a job's thread).
    #[test]
    fn a_helper_outlives_the_thread_that_started_it() {
        let h = Helper { die_with_parent: true, ..Default::default() };
        let mut child = std::thread::spawn(move || {
            let mut cmd = std::process::Command::new("sleep");
            cmd.arg("30");
            helper(&mut cmd, h);
            spawn(&mut cmd, h).unwrap()
        })
        .join()
        .unwrap();
        std::thread::sleep(Duration::from_millis(300));
        assert!(child.try_wait().unwrap().is_none(), "still running after its starting thread ended");
        child.kill().unwrap();
        child.wait().unwrap();
    }

    /// A process's niceness, from its stat line.
    fn nice_of(pid: u32) -> i32 {
        let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).unwrap();
        stat.rsplit_once(')').unwrap().1.split_whitespace().nth(16).unwrap().parse().unwrap()
    }

    /// `sleep 30` started as a helper that dies with the engine, from a new thread at `nice`;
    /// the helper's own niceness.
    fn started_from_nice(nice: i32, low_priority: bool) -> i32 {
        let h = Helper { die_with_parent: true, low_priority, ..Default::default() };
        let mut child = std::thread::spawn(move || {
            crate::thread::set_nice(nice);
            let mut cmd = std::process::Command::new("sleep");
            cmd.arg("30");
            helper(&mut cmd, h);
            spawn(&mut cmd, h).unwrap()
        })
        .join()
        .unwrap();
        let n = nice_of(child.id());
        child.kill().unwrap();
        child.wait().unwrap();
        n
    }

    /// A helper runs at the niceness of the thread that asked for it, as one started from
    /// that thread would: a nice-19 thread's (a background render's) at 19 even as the
    /// first helper asked for, and a nice-0 thread's after it still at 0, the thread they
    /// are started from being at the process's own (made by `helper_stage`, from main).
    /// `low_priority` is 19 whatever the thread.
    #[test]
    fn a_helper_runs_at_the_niceness_of_the_thread_asking() {
        let _ = super::lasting_thread(); // as helper_stage makes it, from a thread at the process's niceness
        assert_eq!(started_from_nice(19, false), 19, "asked for from a nice-19 thread");
        assert_eq!(started_from_nice(0, false), 0, "asked for from a nice-0 thread after it");
        assert_eq!(started_from_nice(0, true), 19, "low_priority from a nice-0 thread");
    }
}

#[cfg(all(test, windows))]
mod windows_tests {
    #[test]
    fn this_process_is_alive_and_a_finished_one_is_not() {
        assert!(super::alive(std::process::id()));
        let mut c = std::process::Command::new("cmd").args(["/c", "exit"]).spawn().unwrap();
        let pid = c.id();
        c.wait().unwrap();
        // Its pid not yet reused, almost surely, a moment after it ended.
        assert!(!super::alive(pid));
    }

    use super::{Helper, Signal, helper, signal, signal_group};
    use std::path::{Path, PathBuf};
    use std::time::Duration;

    /// A file a helper writes a new number into every 20 ms, for as long as it runs.
    fn ticking(dir: &Path, name: &str) -> PathBuf {
        let f = dir.join(name);
        let _ = std::fs::remove_file(&f);
        f
    }

    /// The helper itself: this test binary run as `ticking_helper` (below), which writes a
    /// count every 20 ms into the file EB_TICK_FILE names. It starts in milliseconds wherever the tests run, where
    /// PowerShell took over 10 s to on GitHub's runner.
    fn ticker() -> Vec<String> {
        let me = std::env::current_exe().unwrap().to_string_lossy().into_owned();
        vec![me, "--exact".into(), "process::windows_tests::ticking_helper".into(), "--ignored".into(), "--nocapture".into(), "--test-threads=1".into()]
    }

    /// Run as a helper only (`ticker`): with EB_TICK_FILE set, a count written there every
    /// 20 ms until it is stopped; otherwise nothing.
    #[test]
    #[ignore]
    fn ticking_helper() {
        let Some(f) = std::env::var_os("EB_TICK_FILE") else { return };
        let mut n = 0u64;
        loop {
            n += 1;
            let _ = std::fs::write(&f, n.to_string());
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn read(f: &Path) -> u64 {
        std::fs::read_to_string(f).ok().and_then(|s| s.trim().parse().ok()).unwrap_or(0)
    }

    /// Whether the helper's number moves on over half a second.
    fn moving(f: &Path) -> bool {
        let a = read(f);
        std::thread::sleep(Duration::from_millis(500));
        read(f) > a
    }

    fn wait_moving(f: &Path) {
        for _ in 0..300 {
            if read(f) > 0 {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        panic!("the helper never started writing {}", f.display());
    }

    /// Stopped, a helper does nothing; continued, it goes on; stopped twice, one Continue
    /// wakes it (as SIGSTOP); a Continue to one not stopped does nothing; Kill ends it.
    #[test]
    fn a_helper_is_stopped_and_continued() {
        let dir = std::env::temp_dir().join(format!("eb-pause-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let f = ticking(&dir, "one");
        let t = ticker();
        let mut c = std::process::Command::new(&t[0]).args(&t[1..]).env("EB_TICK_FILE", &f).spawn().unwrap();
        let pid = c.id();
        wait_moving(&f);
        assert!(moving(&f));
        signal(pid, Signal::Continue).unwrap();
        assert!(moving(&f), "a Continue to one not stopped leaves it going");
        signal(pid, Signal::Stop).unwrap();
        std::thread::sleep(Duration::from_millis(100));
        assert!(!moving(&f), "stopped");
        signal(pid, Signal::Stop).unwrap();
        signal(pid, Signal::Continue).unwrap();
        assert!(moving(&f), "stopped twice, one Continue wakes it");
        signal(pid, Signal::Kill).unwrap();
        c.wait().unwrap();
        assert!(!super::alive(pid));
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// A helper started in a group of its own is stopped with what it started (here cmd and
    /// the ticking helper under it), and continued with it, and ended with it.
    #[test]
    fn a_helpers_group_is_stopped_with_it() {
        let dir = std::env::temp_dir().join(format!("eb-pause-group-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let f = ticking(&dir, "below");
        let mut cmd = std::process::Command::new("cmd");
        cmd.arg("/c").args(ticker()).env("EB_TICK_FILE", &f);
        helper(&mut cmd, Helper { own_group: true, ..Default::default() });
        let mut c = cmd.spawn().unwrap();
        let group = c.id();
        wait_moving(&f);
        let below = super::win::descendants(group);
        assert!(!below.is_empty(), "the helper under cmd found");
        signal_group(group, Signal::Stop).unwrap();
        std::thread::sleep(Duration::from_millis(100));
        assert!(!moving(&f), "what it started stopped with it");
        signal_group(group, Signal::Continue).unwrap();
        assert!(moving(&f), "and continued");
        signal_group(group, Signal::Kill).unwrap();
        c.wait().unwrap();
        for p in below {
            assert!(gone(p), "{p} ended with its group");
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// Whether `pid` has ended, waiting up to 2.5 s.
    fn gone(pid: u32) -> bool {
        for _ in 0..50 {
            if !super::alive(pid) {
                return true;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        false
    }

    /// Run as a parent only (`a_helper_dies_with_its_parent`): with EB_PIDS_FILE set, two
    /// helpers started to die with it, one through cmd (so a process it starts too) and one
    /// then stopped; their pids written there; then it waits to be killed.
    #[test]
    #[ignore]
    fn adopting_parent() {
        let Some(out) = std::env::var_os("EB_PIDS_FILE") else { return };
        let dir = Path::new(&out).parent().unwrap().to_path_buf();
        let h = Helper { own_group: true, die_with_parent: true, ..Default::default() };
        let mut a = std::process::Command::new("cmd");
        a.arg("/c").args(ticker()).env("EB_TICK_FILE", dir.join("a"));
        helper(&mut a, h);
        let a = super::spawn(&mut a, h).unwrap();
        let mut b = std::process::Command::new(&ticker()[0]);
        b.args(&ticker()[1..]).env("EB_TICK_FILE", dir.join("b"));
        helper(&mut b, h);
        let b = super::spawn(&mut b, h).unwrap();
        wait_moving(&dir.join("a"));
        wait_moving(&dir.join("b"));
        signal(b.id(), Signal::Stop).unwrap();
        let below = super::win::descendants(a.id());
        let pids: Vec<String> = [a.id(), b.id()].into_iter().chain(below).map(|p| p.to_string()).collect();
        std::fs::write(&out, pids.join(" ")).unwrap();
        loop {
            std::thread::sleep(Duration::from_secs(1));
        }
    }

    /// Helpers started to die with the engine end when it is killed: one running, what it
    /// started itself, and one held stopped at that moment.
    #[test]
    fn a_helper_dies_with_its_parent() {
        let dir = std::env::temp_dir().join(format!("eb-die-with-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let out = dir.join("pids");
        let me = std::env::current_exe().unwrap();
        let mut parent = std::process::Command::new(me)
            .args(["--exact", "process::windows_tests::adopting_parent", "--ignored", "--nocapture", "--test-threads=1"])
            .env("EB_PIDS_FILE", &out)
            .stdout(std::process::Stdio::null())
            .spawn()
            .unwrap();
        let mut pids = Vec::new();
        for _ in 0..300 {
            if let Ok(s) = std::fs::read_to_string(&out) {
                pids = s.split_whitespace().map(|p| p.parse::<u32>().unwrap()).collect();
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        assert!(pids.len() >= 3, "the parent's helpers and the one under cmd: {pids:?}");
        assert!(pids.iter().all(|&p| super::alive(p)), "all running before the parent is killed");
        assert!(!moving(&dir.join("b")), "the second helper held stopped");
        parent.kill().unwrap();
        parent.wait().unwrap();
        for p in pids {
            assert!(gone(p), "{p} ended with the parent");
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}

/// macOS: this process is no application of its own, though it draws with the graphics
/// card and so is known to the window server. A program inside an application's folder
/// (the engine in editbrain.app) is otherwise listed as that application a second time,
/// with a second icon in the Dock. Called first thing by a program with no windows.
/// Elsewhere nothing: only macOS lists processes so.
pub fn not_an_application() {
    #[cfg(target_os = "macos")]
    {
        use std::ffi::{c_char, c_long, c_void};
        #[link(name = "AppKit", kind = "framework")]
        unsafe extern "C" {}
        #[link(name = "objc")]
        unsafe extern "C" {
            fn objc_getClass(name: *const c_char) -> *mut c_void;
            fn sel_registerName(name: *const c_char) -> *mut c_void;
            fn objc_msgSend();
        }
        // SAFETY: two messages with the signatures AppKit declares: +[NSApplication
        // sharedApplication] returns the application object, and -setActivationPolicy:
        // takes an integer (NSApplicationActivationPolicyProhibited is 2) and returns a BOOL.
        unsafe {
            let class = objc_getClass(c"NSApplication".as_ptr());
            if class.is_null() {
                return;
            }
            let shared: unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void = std::mem::transmute(objc_msgSend as unsafe extern "C" fn());
            let set: unsafe extern "C" fn(*mut c_void, *mut c_void, c_long) -> bool = std::mem::transmute(objc_msgSend as unsafe extern "C" fn());
            let app = shared(class, sel_registerName(c"sharedApplication".as_ptr()));
            if !app.is_null() {
                set(app, sel_registerName(c"setActivationPolicy:".as_ptr()), 2);
            }
        }
    }
}

/// macOS: this process is never napped. A program that makes an NSApplication (as
/// `not_an_application` does) is one macOS may put in App Nap when none of its windows
/// shows and it plays no sound: every thread then runs in the background band, its timers
/// late and its reads and writes throttled, so a catalog opened for an edit took twice as
/// long a while after playing stopped. An activity held for the process's life (user
/// initiated, the Mac still free to sleep when idle) keeps it from that. Called once, at
/// startup. Elsewhere nothing: only macOS naps processes so.
pub fn never_napped(reason: &str) {
    #[cfg(target_os = "macos")]
    {
        use std::ffi::{CString, c_char, c_void};
        #[link(name = "Foundation", kind = "framework")]
        unsafe extern "C" {}
        #[link(name = "objc")]
        unsafe extern "C" {
            fn objc_getClass(name: *const c_char) -> *mut c_void;
            fn sel_registerName(name: *const c_char) -> *mut c_void;
            fn objc_msgSend();
        }
        // NSActivityUserInitiatedAllowingIdleSystemSleep: NSActivityUserInitiated
        // (0x00FFFFFF) without NSActivityIdleSystemSleepDisabled (1 << 20).
        const USER_INITIATED_ALLOWING_IDLE_SYSTEM_SLEEP: u64 = 0x00FF_FFFF & !(1 << 20);
        let Ok(reason) = CString::new(reason) else { return };
        // SAFETY: messages with the signatures Foundation declares: +[NSProcessInfo
        // processInfo] and +[NSString stringWithUTF8String:] return objects;
        // -beginActivityWithOptions:reason: takes an NSActivityOptions (a 64-bit integer)
        // and an NSString and returns the activity, retained here and never released, so
        // it is held until the process ends.
        unsafe {
            let (info_class, string_class) = (objc_getClass(c"NSProcessInfo".as_ptr()), objc_getClass(c"NSString".as_ptr()));
            if info_class.is_null() || string_class.is_null() {
                return;
            }
            let get: unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void = std::mem::transmute(objc_msgSend as unsafe extern "C" fn());
            let string: unsafe extern "C" fn(*mut c_void, *mut c_void, *const c_char) -> *mut c_void = std::mem::transmute(objc_msgSend as unsafe extern "C" fn());
            let begin: unsafe extern "C" fn(*mut c_void, *mut c_void, u64, *mut c_void) -> *mut c_void = std::mem::transmute(objc_msgSend as unsafe extern "C" fn());
            let info = get(info_class, sel_registerName(c"processInfo".as_ptr()));
            let why = string(string_class, sel_registerName(c"stringWithUTF8String:".as_ptr()), reason.as_ptr());
            if info.is_null() || why.is_null() {
                return;
            }
            let activity = begin(info, sel_registerName(c"beginActivityWithOptions:reason:".as_ptr()), USER_INITIATED_ALLOWING_IDLE_SYSTEM_SLEEP, why);
            if !activity.is_null() {
                get(activity, sel_registerName(c"retain".as_ptr()));
            }
        }
    }
    #[cfg(not(target_os = "macos"))]
    let _ = reason;
}
