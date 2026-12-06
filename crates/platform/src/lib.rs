//! What differs between operating systems, in one place (docs/shared-display.md,
//! stage 2: the platform layer).
//!
//! Every system call the engine and its helpers make that isn't the same everywhere goes
//! through here: processes started, paused and stopped, and their priority; threads'
//! priority; files read ahead or let go, drives' space and kind; the local time; who is
//! logged in; the engine's folders. Linux is what editbrain runs on and is unchanged by
//! this layer. On another Unix (macOS) the POSIX calls are kept and Linux's own are left
//! out (a thread's nice level, file advice, a child dying with its parent). On Windows
//! each falls back to doing nothing, or to an error saying it isn't there yet, so the
//! crates that use it build; what Windows needs is filled in stage by stage.

#[cfg(windows)]
pub mod duplex;
pub mod fs;
pub mod ipc;
pub mod paths;
pub mod process;
pub mod random;
pub mod realtime;
#[cfg(target_os = "macos")]
pub mod finder_trash;
#[cfg(windows)]
pub mod recycle;
pub mod system;
pub mod thread;
pub mod time;
pub mod user;
pub mod window;

/// The error for something this system doesn't have yet.
#[cfg_attr(any(unix, windows), allow(dead_code))]
pub(crate) fn unsupported(what: &str) -> std::io::Error {
    std::io::Error::new(std::io::ErrorKind::Unsupported, format!("{what} isn't available on this system yet"))
}
