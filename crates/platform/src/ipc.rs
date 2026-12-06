//! The engine's socket, and the plugin host's connection to it.
//!
//! On Unix: a stream socket at a path (`$XDG_RUNTIME_DIR/editbrain/engine.sock`, or
//! `$EDITBRAIN_SOCKET`), length-prefixed protobuf over it (crates/engine/src/server.rs,
//! python/editbrain_api/editbrain/client.py).
//!
//! On Windows: a named pipe, the same bytes over it. Its
//! name is the socket path's (`pipe_name`, which the Python client works out the same):
//! byte mode, local clients only, and only this user and the system may open it (its own
//! access list; Windows' default lets everyone read). The first instance is made with
//! FILE_FLAG_FIRST_PIPE_INSTANCE, so a second engine on the same name is refused. A
//! connection is read and written in turn, never at once (a pipe opened without
//! overlapped I/O serializes them), as the server and the clients do. Elsewhere
//! `Listener::bind` and `connect` say it isn't available yet.

use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

/// The Windows pipe an engine's socket path names: `\\.\pipe\editbrain-` and the path,
/// its separators and colons as `_`, the last 200 characters of it if longer. The
/// Python client's runtime.pipe_name is the same.
pub fn pipe_name(path: &Path) -> String {
    let p: String = path.to_string_lossy().chars().map(|c| if matches!(c, '\\' | '/' | ':') { '_' } else { c }).collect();
    let n = p.chars().count();
    let tail: String = p.chars().skip(n.saturating_sub(200)).collect();
    format!(r"\\.\pipe\editbrain-{tail}")
}

/// A client's connection to the engine: read and written as a byte stream.
pub struct Stream {
    #[cfg(unix)]
    inner: std::os::unix::net::UnixStream,
    #[cfg(windows)]
    inner: std::fs::File,
}

impl Read for Stream {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        #[cfg(any(unix, windows))]
        return match self.inner.read(buf) {
            // The other end closed: the end of the stream, as a socket says it.
            #[cfg(windows)]
            Err(e) if e.raw_os_error() == Some(win::ERROR_BROKEN_PIPE) => Ok(0),
            r => r,
        };
        #[cfg(not(any(unix, windows)))]
        {
            let _ = buf;
            Err(crate::unsupported("the engine's socket"))
        }
    }
}

impl Write for Stream {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        #[cfg(any(unix, windows))]
        return self.inner.write(buf);
        #[cfg(not(any(unix, windows)))]
        {
            let _ = buf;
            Err(crate::unsupported("the engine's socket"))
        }
    }

    fn flush(&mut self) -> io::Result<()> {
        #[cfg(any(unix, windows))]
        return self.inner.flush();
        #[cfg(not(any(unix, windows)))]
        Ok(())
    }
}

/// Connect to the engine listening at `path`.
pub fn connect(path: &Path) -> io::Result<Stream> {
    #[cfg(unix)]
    return Ok(Stream { inner: std::os::unix::net::UnixStream::connect(path)? });
    #[cfg(windows)]
    return win::connect(&pipe_name(path)).map(|inner| Stream { inner });
    #[cfg(not(any(unix, windows)))]
    {
        let _ = path;
        Err(crate::unsupported("the engine's socket"))
    }
}

/// The engine's end: where clients connect.
pub struct Listener {
    #[cfg(unix)]
    inner: std::os::unix::net::UnixListener,
    /// The instance the next client connects to (made before the last one was handed
    /// out, so there is always one waiting).
    #[cfg(windows)]
    next: std::sync::Mutex<Option<std::os::windows::io::OwnedHandle>>,
    #[cfg(windows)]
    closed: std::sync::Arc<std::sync::atomic::AtomicBool>,
    path: PathBuf,
}

/// Shuts a `Listener` from another thread (`Listener::closer`).
pub struct Closer {
    #[cfg(unix)]
    fd: std::os::fd::RawFd,
    #[cfg(windows)]
    closed: std::sync::Arc<std::sync::atomic::AtomicBool>,
    path: PathBuf,
}

impl Listener {
    /// Listen at `path` (its folder made). A socket file left there by an engine that died
    /// is taken over; one still answering is refused, with `ErrorKind::AddrInUse`.
    pub fn bind(path: &Path) -> io::Result<Listener> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        #[cfg(unix)]
        {
            use std::os::unix::net::{UnixListener, UnixStream};
            if path.exists() {
                if UnixStream::connect(path).is_ok() {
                    return Err(io::Error::new(io::ErrorKind::AddrInUse, format!("another engine is already listening on {}", path.display())));
                }
                std::fs::remove_file(path)?;
            }
            Ok(Listener { inner: UnixListener::bind(path)?, path: path.to_path_buf() })
        }
        #[cfg(windows)]
        {
            let first = win::instance(&pipe_name(path), true).map_err(|e| {
                if e.raw_os_error() == Some(win::ERROR_ACCESS_DENIED) {
                    io::Error::new(io::ErrorKind::AddrInUse, format!("another engine is already listening on {}", pipe_name(path)))
                } else {
                    e
                }
            })?;
            Ok(Listener {
                next: std::sync::Mutex::new(Some(first)),
                closed: std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false)),
                path: path.to_path_buf(),
            })
        }
        #[cfg(not(any(unix, windows)))]
        Err(crate::unsupported("the engine's socket"))
    }

    /// Each client as it connects (an error for one that failed to).
    pub fn incoming(&self) -> impl Iterator<Item = io::Result<Stream>> + '_ {
        #[cfg(unix)]
        return self.inner.incoming().map(|s| s.map(|inner| Stream { inner }));
        #[cfg(windows)]
        return std::iter::from_fn(move || {
            use std::sync::atomic::Ordering;
            if self.closed.load(Ordering::SeqCst) {
                return None;
            }
            let name = pipe_name(&self.path);
            let pending = self.next.lock().unwrap().take();
            let h = match pending.map_or_else(|| win::instance(&name, false), Ok) {
                Ok(h) => h,
                Err(e) => return Some(Err(e)),
            };
            let accepted = win::accept(&h);
            // Woken by the closer's own connection: no more.
            if self.closed.load(Ordering::SeqCst) {
                return None;
            }
            // The next instance before this one is handed out, so a client never finds none.
            match win::instance(&name, false) {
                Ok(n) => *self.next.lock().unwrap() = Some(n),
                Err(e) => return Some(Err(e)),
            }
            Some(accepted.map(|()| Stream { inner: std::fs::File::from(h) }))
        });
        #[cfg(not(any(unix, windows)))]
        std::iter::empty()
    }

    /// What shuts this listener from another thread: its socket file removed, and the
    /// listener shut so no connection waits on it.
    pub fn closer(&self) -> Closer {
        #[cfg(unix)]
        {
            use std::os::fd::AsRawFd;
            Closer { fd: self.inner.as_raw_fd(), path: self.path.clone() }
        }
        #[cfg(windows)]
        return Closer { closed: self.closed.clone(), path: self.path.clone() };
        #[cfg(not(any(unix, windows)))]
        Closer { path: self.path.clone() }
    }
}

impl Closer {
    /// Shut it: no more connections. Only while the `Listener` is still open (the thread
    /// listening on it keeps it).
    pub fn close(&self) {
        #[cfg(unix)]
        {
            let _ = std::fs::remove_file(&self.path);
            // SAFETY: the listener's own descriptor, still open while its Listener is.
            unsafe {
                libc::shutdown(self.fd, libc::SHUT_RDWR);
            }
        }
        #[cfg(windows)]
        {
            // Marked closed, then woken: the listening thread waits in ConnectNamedPipe
            // until a client comes, so one does, and is let go of at once.
            self.closed.store(true, std::sync::atomic::Ordering::SeqCst);
            let _ = win::connect(&pipe_name(&self.path));
        }
        #[cfg(not(any(unix, windows)))]
        let _ = &self.path;
    }
}

/// How many bytes, up to `buf.len()`, have come on `fd` (a socket) without taking them
/// or waiting: Some(0) when the other end has closed it, None when nothing has come (or
/// on an error). Unix only: the plugin host's connection.
#[cfg(unix)]
pub fn peek_now(fd: std::os::fd::RawFd, buf: &mut [u8]) -> Option<usize> {
    // SAFETY: recv writes at most buf.len() bytes into buf.
    let n = unsafe { libc::recv(fd, buf.as_mut_ptr() as *mut libc::c_void, buf.len(), libc::MSG_PEEK | libc::MSG_DONTWAIT) };
    (n >= 0).then_some(n as usize)
}

/// Wait until one of `fds` has something to read, or `timeout` passes (None: no end).
/// Which are readable, in order (an interrupted wait comes back with none). Unix only:
/// the plugin host's loop.
#[cfg(unix)]
pub fn wait_readable(fds: &[std::os::fd::RawFd], timeout: Option<std::time::Duration>) -> io::Result<Vec<bool>> {
    let mut polls: Vec<libc::pollfd> = fds.iter().map(|&fd| libc::pollfd { fd, events: libc::POLLIN, revents: 0 }).collect();
    let ms = timeout.map_or(-1, |t| t.as_millis().min(i32::MAX as u128) as i32);
    // SAFETY: poll reads and writes only the pollfds given.
    let n = unsafe { libc::poll(polls.as_mut_ptr(), polls.len() as libc::nfds_t, ms) };
    if n < 0 {
        let e = io::Error::last_os_error();
        if e.kind() != io::ErrorKind::Interrupted {
            return Err(e);
        }
    }
    Ok(polls.iter().map(|p| p.revents != 0).collect())
}

/// The named pipe's calls (windows-sys).
#[cfg(windows)]
pub(crate) mod win {
    use std::io;
    use std::os::windows::ffi::OsStrExt;
    use std::os::windows::io::{FromRawHandle, OwnedHandle};

    use windows_sys::Win32::Foundation::{INVALID_HANDLE_VALUE, LocalFree};
    use windows_sys::Win32::Security::Authorization::{ConvertStringSecurityDescriptorToSecurityDescriptorW, SDDL_REVISION_1};
    use windows_sys::Win32::Security::{PSECURITY_DESCRIPTOR, SECURITY_ATTRIBUTES};
    use windows_sys::Win32::Storage::FileSystem::{FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_ACCESS_DUPLEX};
    use windows_sys::Win32::System::Pipes::{ConnectNamedPipe, CreateNamedPipeW, PIPE_READMODE_BYTE, PIPE_REJECT_REMOTE_CLIENTS, PIPE_TYPE_BYTE, PIPE_UNLIMITED_INSTANCES, PIPE_WAIT};

    pub const ERROR_ACCESS_DENIED: i32 = 5;
    pub const ERROR_BROKEN_PIPE: i32 = 109;
    pub const ERROR_PIPE_BUSY: i32 = 231;
    const ERROR_PIPE_CONNECTED: i32 = 535;
    /// Full access for the pipe's owner (this user, OW) and the system (SY), nobody else.
    const ACCESS: &str = "D:P(A;;GA;;;OW)(A;;GA;;;SY)";
    const BUFFER: u32 = 64 << 10;

    pub fn wide(s: &str) -> Vec<u16> {
        std::ffi::OsStr::new(s).encode_wide().chain(Some(0)).collect()
    }

    /// An instance of pipe `name` for one client; `first`: refused if the pipe exists.
    pub fn instance(name: &str, first: bool) -> io::Result<OwnedHandle> {
        instance_with(name, first, 0)
    }

    /// The same, opened with `flags` too (FILE_FLAG_OVERLAPPED: crate::duplex).
    pub fn instance_with(name: &str, first: bool, flags: u32) -> io::Result<OwnedHandle> {
        let mut sd: PSECURITY_DESCRIPTOR = std::ptr::null_mut();
        // SAFETY: a constant SDDL string in, a descriptor out that LocalFree frees.
        if unsafe { ConvertStringSecurityDescriptorToSecurityDescriptorW(wide(ACCESS).as_ptr(), SDDL_REVISION_1, &mut sd, std::ptr::null_mut()) } == 0 {
            return Err(io::Error::last_os_error());
        }
        let sa = SECURITY_ATTRIBUTES { nLength: std::mem::size_of::<SECURITY_ATTRIBUTES>() as u32, lpSecurityDescriptor: sd, bInheritHandle: 0 };
        let open = PIPE_ACCESS_DUPLEX | flags | if first { FILE_FLAG_FIRST_PIPE_INSTANCE } else { 0 };
        let mode = PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS;
        // SAFETY: the name is NUL-terminated; the attributes live for the call.
        let h = unsafe { CreateNamedPipeW(wide(name).as_ptr(), open, mode, PIPE_UNLIMITED_INSTANCES, BUFFER, BUFFER, 0, &sa) };
        let err = io::Error::last_os_error();
        // SAFETY: the descriptor ConvertString... made, no longer needed.
        unsafe { LocalFree(sd as _) };
        if h == INVALID_HANDLE_VALUE {
            return Err(err);
        }
        // SAFETY: a new handle, ours.
        Ok(unsafe { OwnedHandle::from_raw_handle(h as _) })
    }

    /// Wait for a client on instance `h`.
    pub fn accept(h: &OwnedHandle) -> io::Result<()> {
        use std::os::windows::io::AsRawHandle;
        // SAFETY: a pipe instance's own handle; no overlapped I/O.
        if unsafe { ConnectNamedPipe(h.as_raw_handle() as _, std::ptr::null_mut()) } == 0 {
            let e = io::Error::last_os_error();
            // A client that came between the instance and the wait.
            if e.raw_os_error() != Some(ERROR_PIPE_CONNECTED) {
                return Err(e);
            }
        }
        Ok(())
    }

    /// Open pipe `name` as a client, waiting a little while every instance is busy.
    pub fn connect(name: &str) -> io::Result<std::fs::File> {
        let mut tries = 0;
        loop {
            match std::fs::OpenOptions::new().read(true).write(true).open(name) {
                Err(e) if e.raw_os_error() == Some(ERROR_PIPE_BUSY) && tries < 50 => {
                    tries += 1;
                    std::thread::sleep(std::time::Duration::from_millis(20));
                }
                r => return r,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The pipe's name from a socket path, as python/editbrain_api/editbrain/runtime.py's
    /// pipe_name has it (the same cases in tests there).
    #[test]
    fn a_pipe_is_named_from_the_socket_path() {
        assert_eq!(pipe_name(Path::new(r"C:\Users\ann\AppData\Local\Temp\editbrain\engine.sock")), r"\\.\pipe\editbrain-C__Users_ann_AppData_Local_Temp_editbrain_engine.sock");
        assert_eq!(pipe_name(Path::new("/run/user/1000/editbrain/engine.sock")), r"\\.\pipe\editbrain-_run_user_1000_editbrain_engine.sock");
        let long = format!("C:\\{}\\engine.sock", "x".repeat(300));
        let name = pipe_name(Path::new(&long));
        assert!(name.ends_with("x\\engine.sock".replace('\\', "_").as_str()) && name.len() == r"\\.\pipe\editbrain-".len() + 200, "{name}");
    }
}
