//! A named pipe read on one thread while another writes to it, and handles given to the
//! process at its other end: the shared display's viewer pipe on Windows
//! (docs/shared-display.md, "Handing handles over").
//!
//! The engine's own pipe (crate::ipc) is opened without overlapped I/O, where Windows
//! serializes a read and a write of the same handle: a thread waiting to read holds up
//! every write. Here each read and write is overlapped, with its own event, so the engine's
//! handoff thread sends while its reader waits, as on a Unix socket. The pipe is made with
//! crate::ipc's access list (only this user and the system), local clients only.
//!
//! Windows has no SCM_RIGHTS: a handle goes to the process at the other end by
//! `DuplicateHandle` into it (`Process::give`), its value in the message, and that process
//! owns it from then (`take`). The process is the pipe's, from the kernel
//! (`Pipe::client_pid`), not from anything it says.

use std::io;
use std::os::windows::io::{AsRawHandle, FromRawHandle, IntoRawHandle, OwnedHandle, RawHandle};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use windows_sys::Win32::Foundation::{
    CloseHandle, DUPLICATE_CLOSE_SOURCE, DUPLICATE_SAME_ACCESS, DuplicateHandle, ERROR_IO_PENDING, GENERIC_READ, GENERIC_WRITE, HANDLE, INVALID_HANDLE_VALUE,
};
use windows_sys::Win32::Storage::FileSystem::{CreateFileW, FILE_FLAG_OVERLAPPED, OPEN_EXISTING, ReadFile, WriteFile};
use windows_sys::Win32::System::IO::{CancelIoEx, GetOverlappedResult, OVERLAPPED};
use windows_sys::Win32::System::Pipes::{ConnectNamedPipe, DisconnectNamedPipe, GetNamedPipeClientProcessId, GetNamedPipeServerProcessId};
use windows_sys::Win32::System::Threading::{CreateEventW, GetCurrentProcess, OpenProcess, PROCESS_DUP_HANDLE};

use crate::ipc::{pipe_name, win};

const ERROR_BROKEN_PIPE: i32 = 109;
const ERROR_NO_DATA: i32 = 232;
const ERROR_PIPE_NOT_CONNECTED: i32 = 233;
const ERROR_OPERATION_ABORTED: i32 = 995;
const ERROR_PIPE_CONNECTED: i32 = 535;

struct Inner {
    h: OwnedHandle,
    /// The engine's end (a pipe instance), not a client's.
    server: bool,
    shut: AtomicBool,
}

/// One end of a viewer pipe; its clones are the same pipe (as a socket's `try_clone`).
#[derive(Clone)]
pub struct Pipe(Arc<Inner>);

/// A manual-reset event for one overlapped call, closed with it.
struct Event(HANDLE);

impl Event {
    fn new() -> io::Result<Event> {
        // SAFETY: no attributes, no name: a new event, ours.
        let e = unsafe { CreateEventW(std::ptr::null(), 1, 0, std::ptr::null()) };
        if e.is_null() { Err(io::Error::last_os_error()) } else { Ok(Event(e)) }
    }
}

impl Drop for Event {
    fn drop(&mut self) {
        // SAFETY: the event made in new, closed once.
        unsafe { CloseHandle(self.0) };
    }
}

/// The end of the pipe as the other side closing it says it: no more to read.
fn ended(e: &io::Error) -> bool {
    matches!(e.raw_os_error(), Some(ERROR_BROKEN_PIPE | ERROR_NO_DATA | ERROR_PIPE_NOT_CONNECTED | ERROR_OPERATION_ABORTED))
}

impl Pipe {
    fn new(h: OwnedHandle, server: bool) -> Pipe {
        Pipe(Arc::new(Inner { h, server, shut: AtomicBool::new(false) }))
    }

    fn raw(&self) -> HANDLE {
        self.0.h.as_raw_handle() as HANDLE
    }

    /// Connect to the pipe a viewer socket path names (`ipc::pipe_name`), waiting a little
    /// while every instance is busy.
    pub fn connect(path: &Path) -> io::Result<Pipe> {
        let name = win::wide(&pipe_name(path));
        let mut tries = 0;
        loop {
            // SAFETY: the name is NUL-terminated; no attributes or template.
            let h = unsafe { CreateFileW(name.as_ptr(), GENERIC_READ | GENERIC_WRITE, 0, std::ptr::null(), OPEN_EXISTING, FILE_FLAG_OVERLAPPED, std::ptr::null_mut()) };
            if h != INVALID_HANDLE_VALUE {
                // SAFETY: a new handle, ours.
                return Ok(Pipe::new(unsafe { OwnedHandle::from_raw_handle(h as RawHandle) }, false));
            }
            let e = io::Error::last_os_error();
            if e.raw_os_error() == Some(win::ERROR_PIPE_BUSY) && tries < 50 {
                tries += 1;
                std::thread::sleep(std::time::Duration::from_millis(20));
                continue;
            }
            return Err(e);
        }
    }

    /// The same pipe, for another thread.
    pub fn try_clone(&self) -> io::Result<Pipe> {
        Ok(self.clone())
    }

    /// One overlapped call `f` on the pipe, waited for: the bytes it moved.
    fn call(&self, f: impl FnOnce(HANDLE, *mut OVERLAPPED) -> i32) -> io::Result<usize> {
        if self.0.shut.load(Ordering::SeqCst) {
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        let ev = Event::new()?;
        // SAFETY: OVERLAPPED is plain data, all zero but its event.
        let mut ov: OVERLAPPED = unsafe { std::mem::zeroed() };
        ov.hEvent = ev.0;
        if f(self.raw(), &mut ov) == 0 {
            let e = io::Error::last_os_error();
            if e.raw_os_error() != Some(ERROR_IO_PENDING as i32) {
                return Err(e);
            }
        }
        // Shut while this was starting: the shutter's cancel may have come before it.
        if self.0.shut.load(Ordering::SeqCst) {
            // SAFETY: this call's own OVERLAPPED, still alive.
            unsafe { CancelIoEx(self.raw(), &ov) };
        }
        let mut n = 0u32;
        // SAFETY: waits for the call ov started; ov and its event outlive it.
        if unsafe { GetOverlappedResult(self.raw(), &ov, &mut n, 1) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(n as usize)
    }

    /// Read exactly `buf.len()` bytes; `UnexpectedEof` once the other end has gone (or
    /// this end was shut), as a socket's end of stream.
    pub fn read_exact(&self, buf: &mut [u8]) -> io::Result<()> {
        let mut got = 0;
        while got < buf.len() {
            let rest = &mut buf[got..];
            let n = match self.call(|h, ov| {
                // SAFETY: rest is valid for its length until the call has finished (call waits).
                unsafe { ReadFile(h, rest.as_mut_ptr(), rest.len() as u32, std::ptr::null_mut(), ov) }
            }) {
                Ok(n) => n,
                Err(e) if ended(&e) || e.kind() == io::ErrorKind::BrokenPipe => return Err(io::ErrorKind::UnexpectedEof.into()),
                Err(e) => return Err(e),
            };
            if n == 0 {
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
            got += n;
        }
        Ok(())
    }

    /// Write all of `buf`; `BrokenPipe` once the other end has gone.
    pub fn write_all(&self, buf: &[u8]) -> io::Result<()> {
        let mut sent = 0;
        while sent < buf.len() {
            let rest = &buf[sent..];
            let n = match self.call(|h, ov| {
                // SAFETY: rest is valid for its length until the call has finished (call waits).
                unsafe { WriteFile(h, rest.as_ptr(), rest.len() as u32, std::ptr::null_mut(), ov) }
            }) {
                Ok(n) => n,
                Err(e) if ended(&e) => return Err(io::ErrorKind::BrokenPipe.into()),
                Err(e) => return Err(e),
            };
            if n == 0 {
                return Err(io::ErrorKind::WriteZero.into());
            }
            sent += n;
        }
        Ok(())
    }

    /// The process at the client's end, as the kernel has it (on the engine's end).
    pub fn client_pid(&self) -> io::Result<u32> {
        let mut pid = 0u32;
        // SAFETY: the pipe's own handle; pid is written.
        if unsafe { GetNamedPipeClientProcessId(self.raw(), &mut pid) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(pid)
    }

    /// The process at the server's end (on a client's end).
    pub fn server_pid(&self) -> io::Result<u32> {
        let mut pid = 0u32;
        // SAFETY: the pipe's own handle; pid is written.
        if unsafe { GetNamedPipeServerProcessId(self.raw(), &mut pid) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(pid)
    }

    /// End it from this side: every read and write here, waiting or to come, ends, and on
    /// the engine's end the client is let go of, so its reads end too.
    pub fn shutdown(&self) {
        self.0.shut.store(true, Ordering::SeqCst);
        // SAFETY: the pipe's own handle: every call on it canceled.
        unsafe { CancelIoEx(self.raw(), std::ptr::null()) };
        if self.0.server {
            // SAFETY: the pipe instance's own handle.
            unsafe { DisconnectNamedPipe(self.raw()) };
        }
    }
}

/// The engine's end of a viewer pipe: where viewers connect.
pub struct Listener {
    name: String,
    /// The instance the next client connects to.
    next: Mutex<Option<OwnedHandle>>,
    closed: Arc<AtomicBool>,
}

/// Shuts a `Listener` from another thread.
pub struct Closer {
    name: String,
    closed: Arc<AtomicBool>,
}

impl Listener {
    /// Listen on the pipe `path` names; refused (`AddrInUse`) if it exists already.
    pub fn bind(path: &Path) -> io::Result<Listener> {
        let name = pipe_name(path);
        let first = win::instance_with(&name, true, FILE_FLAG_OVERLAPPED).map_err(|e| {
            if e.raw_os_error() == Some(win::ERROR_ACCESS_DENIED) {
                io::Error::new(io::ErrorKind::AddrInUse, format!("another engine is already listening on {name}"))
            } else {
                e
            }
        })?;
        Ok(Listener { name, next: Mutex::new(Some(first)), closed: Arc::new(AtomicBool::new(false)) })
    }

    /// The next client as it connects; None once closed.
    pub fn accept(&self) -> Option<io::Result<Pipe>> {
        if self.closed.load(Ordering::SeqCst) {
            return None;
        }
        let pending = self.next.lock().unwrap().take();
        let h = match pending.map_or_else(|| win::instance_with(&self.name, false, FILE_FLAG_OVERLAPPED), Ok) {
            Ok(h) => h,
            Err(e) => return Some(Err(e)),
        };
        let accepted = (|| {
            let ev = Event::new()?;
            // SAFETY: plain data, all zero but its event.
            let mut ov: OVERLAPPED = unsafe { std::mem::zeroed() };
            ov.hEvent = ev.0;
            // SAFETY: the instance's own handle; ov and its event outlive the wait below.
            if unsafe { ConnectNamedPipe(h.as_raw_handle() as HANDLE, &mut ov) } == 0 {
                let e = io::Error::last_os_error();
                match e.raw_os_error() {
                    Some(ERROR_PIPE_CONNECTED) => return Ok(()),
                    Some(c) if c == ERROR_IO_PENDING as i32 => {}
                    _ => return Err(e),
                }
            }
            let mut n = 0u32;
            // SAFETY: waits for the connect ov started.
            if unsafe { GetOverlappedResult(h.as_raw_handle() as HANDLE, &ov, &mut n, 1) } == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        })();
        // Woken by the closer's own connection: no more.
        if self.closed.load(Ordering::SeqCst) {
            return None;
        }
        // The next instance before this one is handed out, so a client never finds none.
        match win::instance_with(&self.name, false, FILE_FLAG_OVERLAPPED) {
            Ok(n) => *self.next.lock().unwrap() = Some(n),
            Err(e) => return Some(Err(e)),
        }
        Some(accepted.map(|()| Pipe::new(h, true)))
    }

    /// What shuts this listener from another thread.
    pub fn closer(&self) -> Closer {
        Closer { name: self.name.clone(), closed: self.closed.clone() }
    }
}

impl Closer {
    /// No more connections: the listening thread, waiting for a client, is woken by one
    /// that is let go of at once.
    pub fn close(&self) {
        self.closed.store(true, Ordering::SeqCst);
        let _ = win::connect(&self.name);
    }
}

/// A process handles can be given to: the one at a pipe's other end.
pub struct Process(OwnedHandle);

impl Process {
    /// Process `pid`, opened to duplicate handles into (any process of the same user may).
    pub fn open(pid: u32) -> io::Result<Process> {
        // SAFETY: a plain open; the handle is ours.
        let h = unsafe { OpenProcess(PROCESS_DUP_HANDLE, 0, pid) };
        if h.is_null() {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: a new handle, ours.
        Ok(Process(unsafe { OwnedHandle::from_raw_handle(h as RawHandle) }))
    }

    /// Give `h` to the process: duplicated into it with the same access, this side's copy
    /// closed by the same call (even if it fails). The handle's value there, which only the
    /// message says.
    pub fn give(&self, h: OwnedHandle) -> io::Result<u64> {
        let mut theirs: HANDLE = std::ptr::null_mut();
        // SAFETY: h is ours and given up here (DUPLICATE_CLOSE_SOURCE closes it whatever
        // happens); theirs is written.
        let ok = unsafe {
            DuplicateHandle(GetCurrentProcess(), h.into_raw_handle() as HANDLE, self.0.as_raw_handle() as HANDLE, &mut theirs, 0, 0, DUPLICATE_SAME_ACCESS | DUPLICATE_CLOSE_SOURCE)
        };
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(theirs as usize as u64)
    }
}

/// The handle another process gave this one (`Process::give`), by the value a message said.
///
/// # Safety
/// `value` must be a handle given to this process, taken once.
pub unsafe fn take(value: u64) -> OwnedHandle {
    // SAFETY: the caller's promise: a handle of this process, owned by nobody else.
    unsafe { OwnedHandle::from_raw_handle(value as usize as RawHandle) }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn path(what: &str) -> std::path::PathBuf {
        std::env::temp_dir().join(format!("eb-duplex-{what}-{}.viewer", std::process::id()))
    }

    /// A read waiting on one thread doesn't hold up a write on another, both ways; the end
    /// of the other side reads as the end of the stream.
    #[test]
    fn read_and_write_at_once() {
        let p = path("rw");
        let l = Listener::bind(&p).unwrap();
        let client = std::thread::spawn(move || {
            let c = Pipe::connect(&p).unwrap();
            let reader = c.try_clone().unwrap();
            let r = std::thread::spawn(move || {
                let mut b = [0u8; 4];
                reader.read_exact(&mut b).unwrap();
                b
            });
            // The reader is waiting; this write must still go.
            std::thread::sleep(std::time::Duration::from_millis(50));
            c.write_all(b"ping").unwrap();
            let got = r.join().unwrap();
            assert_eq!(&got, b"pong");
            c.server_pid().unwrap()
        });
        let s = l.accept().unwrap().unwrap();
        assert_eq!(s.client_pid().unwrap(), std::process::id());
        let mut b = [0u8; 4];
        s.read_exact(&mut b).unwrap();
        assert_eq!(&b, b"ping");
        s.write_all(b"pong").unwrap();
        assert_eq!(client.join().unwrap(), std::process::id());
        // The client has gone (dropped): the end of the stream.
        assert_eq!(s.read_exact(&mut b).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        l.closer().close();
        assert!(l.accept().is_none());
    }

    /// Shutting one end ends a read waiting on it, and the other end's.
    #[test]
    fn shutdown_ends_reads_on_both_sides() {
        let p = path("shut");
        let l = Listener::bind(&p).unwrap();
        let p2 = p.clone();
        let client = std::thread::spawn(move || {
            let c = Pipe::connect(&p2).unwrap();
            let mut b = [0u8; 1];
            c.read_exact(&mut b).unwrap_err().kind()
        });
        let s = l.accept().unwrap().unwrap();
        let reader = s.try_clone().unwrap();
        let r = std::thread::spawn(move || {
            let mut b = [0u8; 1];
            reader.read_exact(&mut b).unwrap_err().kind()
        });
        std::thread::sleep(std::time::Duration::from_millis(50));
        s.shutdown();
        assert_eq!(r.join().unwrap(), io::ErrorKind::UnexpectedEof);
        assert_eq!(client.join().unwrap(), io::ErrorKind::UnexpectedEof);
        // A second listener on the same pipe is refused while this one lives.
        assert_eq!(Listener::bind(&p).err().unwrap().kind(), io::ErrorKind::AddrInUse);
    }

    /// A handle given to a process (here this one) comes back usable by its value.
    #[test]
    fn a_given_handle_is_usable() {
        let ev = Event::new().unwrap();
        // Our own copy to give, the event left to be checked through it.
        let mut copy: HANDLE = std::ptr::null_mut();
        // SAFETY: duplicating our own event within this process.
        assert!(unsafe { DuplicateHandle(GetCurrentProcess(), ev.0, GetCurrentProcess(), &mut copy, 0, 0, DUPLICATE_SAME_ACCESS) } != 0);
        // SAFETY: the copy just made, ours.
        let mine = unsafe { OwnedHandle::from_raw_handle(copy as RawHandle) };
        let value = Process::open(std::process::id()).unwrap().give(mine).unwrap();
        // SAFETY: given to this process just now, taken once.
        let theirs = unsafe { take(value) };
        // Signaled through the handle given: the original sees it.
        use windows_sys::Win32::System::Threading::{SetEvent, WaitForSingleObject};
        // SAFETY: an event handle of ours; a zero wait.
        unsafe {
            assert!(SetEvent(theirs.as_raw_handle() as HANDLE) != 0);
            assert_eq!(WaitForSingleObject(ev.0, 0), 0);
        }
    }
}
