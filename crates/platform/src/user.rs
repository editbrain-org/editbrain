//! Who is logged in.

/// The logged-in user's id (Unix); 0 elsewhere.
pub fn uid() -> u32 {
    #[cfg(unix)]
    {
        // SAFETY: getuid has no preconditions.
        unsafe { libc::getuid() }
    }
    #[cfg(not(unix))]
    {
        0
    }
}

/// The logged-in user's full name as the system has it (the first part of its
/// description), else their login name; None if neither is known.
pub fn name() -> Option<String> {
    #[cfg(unix)]
    {
        // SAFETY: getpwuid returns a pointer into static storage (or null), read at once.
        unsafe {
            let pw = libc::getpwuid(libc::getuid());
            if pw.is_null() {
                return None;
            }
            let field = |p: *const libc::c_char| if p.is_null() { String::new() } else { std::ffi::CStr::from_ptr(p).to_string_lossy().into_owned() };
            let full = field((*pw).pw_gecos).split(',').next().unwrap_or_default().trim().to_owned();
            if !full.is_empty() {
                return Some(full);
            }
            let login = field((*pw).pw_name);
            (!login.is_empty()).then_some(login)
        }
    }
    #[cfg(not(unix))]
    {
        std::env::var("USERNAME").ok().filter(|n| !n.is_empty())
    }
}
