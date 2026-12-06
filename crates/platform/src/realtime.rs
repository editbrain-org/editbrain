//! Priority above the ordinary for the threads playback waits on: on Linux from RtKit, over
//! D-Bus; on Windows the thread's own priority (SetThreadPriority, no privilege needed). On
//! macOS a thread takes a quality-of-service class itself (`thread::raise_self`): nothing
//! there raises another thread by its id.

use std::sync::atomic::{AtomicU64, Ordering};

/// Ask RtKit to run thread `tid` of this process at nice level `nice` (raised, not
/// real-time). Its refusal is said in words; "busy" in them means try again later (RtKit
/// grants about 25 requests in 20 s for each user).
pub fn raise_thread(tid: u64, nice: i32) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    {
        use dbus::{BusType, Connection, Message};
        let pid = std::process::id() as u64;
        let mut m = Message::new_method_call(
            "org.freedesktop.RealtimeKit1",
            "/org/freedesktop/RealtimeKit1",
            "org.freedesktop.RealtimeKit1",
            "MakeThreadHighPriorityWithPID",
        )
        .map_err(|e| e.to_string())?;
        m.append_items(&[pid.into(), tid.into(), nice.into()]);
        let c = Connection::get_private(BusType::System).map_err(|e| format!("no system bus: {e}"))?;
        c.send_with_reply_and_block(m, 1000).map_err(|e| format!("RtKit refused: {e}"))?;
        Ok(())
    }
    #[cfg(windows)]
    {
        use windows_sys::Win32::Foundation::CloseHandle;
        use windows_sys::Win32::System::Threading::{OpenThread, SetThreadPriority, THREAD_SET_LIMITED_INFORMATION};
        // SAFETY: the handle is checked, used and closed.
        unsafe {
            let h = OpenThread(THREAD_SET_LIMITED_INFORMATION, 0, tid as u32);
            if h.is_null() {
                return Err(format!("no thread {tid}: {}", std::io::Error::last_os_error()));
            }
            let ok = SetThreadPriority(h, crate::thread::windows_priority(nice)) != 0;
            let e = std::io::Error::last_os_error();
            CloseHandle(h);
            if ok { Ok(()) } else { Err(format!("refused: {e}")) }
        }
    }
    #[cfg(not(any(target_os = "linux", windows)))]
    {
        let _ = (tid, nice);
        Err(if cfg!(target_os = "macos") { "on macOS a thread raises itself (thread::raise_self), not another by its id" } else { "raised priority isn't available on this system yet" }.into())
    }
}

static OVERRUNS: AtomicU64 = AtomicU64::new(0);

/// How many times a real-time thread ran past its CPU limit and was put back to normal
/// priority (`guard_cpu_limit`), since the process started.
pub fn overruns() -> u64 {
    OVERRUNS.load(Ordering::Relaxed)
}

/// RtKit grants real-time priority only with RLIMIT_RTTIME set: a real-time thread running
/// that long without blocking is sent SIGXCPU, which by default kills the process. With
/// this, the thread that overran goes back to normal priority instead, and it is counted
/// (`overruns`). Once for the process; nothing where there's no such limit.
pub fn guard_cpu_limit() {
    #[cfg(target_os = "linux")]
    {
        extern "C" fn overran(_: libc::c_int) {
            // Async-signal-safe: one system call and an atomic. The kernel delivers it to
            // the thread that overran, which 0 names.
            let p = libc::sched_param { sched_priority: 0 };
            unsafe { libc::sched_setscheduler(0, libc::SCHED_OTHER, &p) };
            OVERRUNS.fetch_add(1, Ordering::Relaxed);
        }
        static ONCE: std::sync::Once = std::sync::Once::new();
        // SAFETY: the handler is async-signal-safe; sigaction only reads what it is given.
        ONCE.call_once(|| unsafe {
            let mut sa: libc::sigaction = std::mem::zeroed();
            sa.sa_sigaction = overran as extern "C" fn(libc::c_int) as libc::sighandler_t;
            sa.sa_flags = libc::SA_RESTART;
            libc::sigemptyset(&mut sa.sa_mask);
            libc::sigaction(libc::SIGXCPU, &sa, std::ptr::null_mut());
        });
    }
}
