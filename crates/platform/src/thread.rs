//! Threads: their ids and priority.

/// The calling thread's id as the system names it (Linux: its tid, as RtKit and
/// /proc/self/task name it; Windows: its thread id); 0 where there's no such number yet.
pub fn id() -> u64 {
    #[cfg(target_os = "linux")]
    {
        // SAFETY: gettid has no preconditions.
        unsafe { libc::syscall(libc::SYS_gettid) as u64 }
    }
    #[cfg(target_os = "macos")]
    {
        let mut t = 0u64;
        // SAFETY: a null thread is the calling one; t is written.
        unsafe { libc::pthread_threadid_np(0, &mut t) };
        t
    }
    #[cfg(windows)]
    {
        // SAFETY: GetCurrentThreadId has no preconditions.
        unsafe { windows_sys::Win32::System::Threading::GetCurrentThreadId() as u64 }
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
    {
        0
    }
}

/// The Windows thread priority standing for nice level `nice` (Linux's, -20 to 19): a
/// thread's own priority within the process's class, which needs no privilege.
#[cfg(windows)]
pub(crate) fn windows_priority(nice: i32) -> i32 {
    use windows_sys::Win32::System::Threading::{
        THREAD_PRIORITY_ABOVE_NORMAL, THREAD_PRIORITY_BELOW_NORMAL, THREAD_PRIORITY_HIGHEST, THREAD_PRIORITY_LOWEST, THREAD_PRIORITY_NORMAL,
    };
    match nice {
        ..=-11 => THREAD_PRIORITY_HIGHEST,
        -10..=-1 => THREAD_PRIORITY_ABOVE_NORMAL,
        0..=4 => THREAD_PRIORITY_NORMAL,
        5..=14 => THREAD_PRIORITY_BELOW_NORMAL,
        _ => THREAD_PRIORITY_LOWEST,
    }
}

/// Have the calling thread join MMCSS's "Pro Audio" task (Windows' scheduling for audio
/// threads, which needs no privilege): Ok(true) joined, Ok(false) already in a task (an
/// audio library's stream thread joins one itself), Err why not. Elsewhere Err.
pub fn pro_audio() -> Result<bool, String> {
    #[cfg(windows)]
    {
        use windows_sys::Win32::System::Threading::AvSetMmThreadCharacteristicsW;
        const ERROR_ALREADY_IN_TASK: i32 = 1552; // "The specified thread is already joining a task."
        let name: Vec<u16> = "Pro Audio".encode_utf16().chain([0]).collect();
        let mut index = 0u32;
        // SAFETY: the name is NUL-terminated; index is written. The handle is kept for the
        // thread's life (it leaves the task when it ends).
        let h = unsafe { AvSetMmThreadCharacteristicsW(name.as_ptr(), &mut index) };
        if !h.is_null() {
            return Ok(true);
        }
        let e = std::io::Error::last_os_error();
        if e.raw_os_error() == Some(ERROR_ALREADY_IN_TASK) { Ok(false) } else { Err(format!("MMCSS refused: {e}")) }
    }
    #[cfg(not(windows))]
    {
        Err("MMCSS is Windows'".into())
    }
}

/// macOS: the calling thread put in the quality-of-service class that stands for nice
/// level `nice` there: user-interactive for the levels the render thread asks for (-15
/// and below), user-initiated for other raised levels. A class is a thread's own to take,
/// with no privilege and no limit on how long it runs, and the system schedules it above
/// every thread of the default class and below (a process run with nice is among those).
/// Only a thread itself can take one.
#[cfg(target_os = "macos")]
pub fn raise_self(nice: i32) -> Result<&'static str, String> {
    let (class, name) = if nice <= -15 {
        (libc::qos_class_t::QOS_CLASS_USER_INTERACTIVE, "user-interactive")
    } else {
        (libc::qos_class_t::QOS_CLASS_USER_INITIATED, "user-initiated")
    };
    // SAFETY: the call changes only the calling thread's scheduling.
    match unsafe { libc::pthread_set_qos_class_self_np(class, 0) } {
        0 => Ok(name),
        e => Err(format!("the {name} class was refused: {}", std::io::Error::from_raw_os_error(e))),
    }
}

/// Run the calling thread, and only it, at nice level `nice` (Linux keeps one for each
/// thread: 19 lowest, below 0 needs RtKit or privilege; on Windows the thread priority
/// standing for it). Elsewhere a nice level is the whole process's, so nothing is done.
pub fn set_nice(nice: i32) {
    #[cfg(target_os = "linux")]
    // SAFETY: setpriority has no memory effects.
    unsafe {
        libc::setpriority(libc::PRIO_PROCESS, id() as libc::id_t, nice);
    }
    #[cfg(windows)]
    // SAFETY: the pseudo-handle names the calling thread; no memory effects.
    unsafe {
        use windows_sys::Win32::System::Threading::{GetCurrentThread, SetThreadPriority};
        SetThreadPriority(GetCurrentThread(), windows_priority(nice));
    }
    #[cfg(not(any(target_os = "linux", windows)))]
    let _ = nice;
}

/// The calling thread's own nice level, where each thread has one (Linux: a new thread
/// starts with that of the thread that made it); None elsewhere.
pub fn nice() -> Option<i32> {
    #[cfg(target_os = "linux")]
    {
        // The 19th field of the thread's stat line, after its name (which may hold spaces).
        let stat = std::fs::read_to_string("/proc/thread-self/stat").ok()?;
        stat.rsplit_once(')')?.1.split_whitespace().nth(16)?.parse().ok()
    }
    #[cfg(not(target_os = "linux"))]
    {
        None
    }
}

/// Whether thread `tid` of this process is still running; true where that can't be known.
pub fn exists(tid: u64) -> bool {
    #[cfg(windows)]
    {
        use windows_sys::Win32::Foundation::{CloseHandle, STILL_ACTIVE};
        use windows_sys::Win32::System::Threading::{GetExitCodeThread, OpenThread, THREAD_QUERY_LIMITED_INFORMATION};
        // SAFETY: the handle is checked, read and closed.
        unsafe {
            let h = OpenThread(THREAD_QUERY_LIMITED_INFORMATION, 0, tid as u32);
            if h.is_null() {
                return false;
            }
            let mut code = 0u32;
            let ok = GetExitCodeThread(h, &mut code) != 0;
            CloseHandle(h);
            !ok || code == STILL_ACTIVE as u32
        }
    }
    #[cfg(not(windows))]
    if cfg!(target_os = "linux") { std::path::Path::new(&format!("/proc/self/task/{tid}")).exists() } else { true }
}

/// What this thread has spent inside the kernel by now, and the page faults it has taken
/// that needed no reading: (ns in the kernel, faults). Across a stall they tell work of
/// the thread's own from the kernel's on its behalf (memory moved between the machine's
/// two sockets, pages given or taken back): both count as running.
pub fn kernel_stats() -> (u64, i64) {
    #[cfg(target_os = "linux")]
    {
        // SAFETY: getrusage fills the struct it is given.
        unsafe {
            let mut u: libc::rusage = std::mem::zeroed();
            libc::getrusage(libc::RUSAGE_THREAD, &mut u);
            (u.ru_stime.tv_sec as u64 * 1_000_000_000 + u.ru_stime.tv_usec as u64 * 1_000, u.ru_minflt)
        }
    }
    #[cfg(not(target_os = "linux"))]
    {
        (0, 0)
    }
}

/// What the calling thread has had from the system by now: (ns run, ns waiting to run,
/// times taken off the processor against its will), for comparing across a gap (a missed
/// refresh). Linux's scheduler statistics; zeros where there are none yet.
pub fn schedule_stats() -> (u64, u64, i64) {
    #[cfg(target_os = "linux")]
    {
        let st = std::fs::read_to_string("/proc/thread-self/schedstat").unwrap_or_default();
        let mut f = st.split_whitespace().map(|x| x.parse::<u64>().unwrap_or(0));
        let (run, wait) = (f.next().unwrap_or(0), f.next().unwrap_or(0));
        // SAFETY: getrusage fills the struct it is given.
        let nivcsw = unsafe {
            let mut u: libc::rusage = std::mem::zeroed();
            libc::getrusage(libc::RUSAGE_THREAD, &mut u);
            u.ru_nivcsw
        };
        (run, wait, nivcsw)
    }
    #[cfg(not(target_os = "linux"))]
    {
        (0, 0, 0)
    }
}
