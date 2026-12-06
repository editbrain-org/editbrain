//! The handoff between the engine and a viewer (docs/shared-display.md).
//!
//! The engine composites each monitor's picture into one of a small pool of images in
//! GPU memory it shares with the viewer, and says which (`Ready`); the viewer draws it
//! into its window at the screen's refresh and gives the image back (`Free`). The
//! picture never passes through the CPU. On Linux the images are Vulkan memory exported
//! as file descriptors (OPAQUE_FD), passed over the viewer's Unix socket.
//!
//! A conversation, on the engine's viewer socket:
//!
//! ```text
//! viewer -> engine   Hello { role, window, size }       which monitor, into what
//! engine -> viewer   Pool { generation, size, count, uuid }
//! engine -> viewer   Semaphore { generation, index } + its fd   (each image's, if `sync`)
//! engine -> viewer   Image { generation, index, bytes } + its fd, `count` times
//! engine -> viewer   Ready { generation, index, frame }  one per refresh
//! viewer -> engine   Free { generation, index }          the image drawn and done with
//! viewer -> engine   Size { size }                       the window's new size: a new pool
//! ```
//!
//! With `sync` (the viewer can wait on a semaphore in GL, GL_EXT_semaphore_fd, and the
//! engine's device can export one), each image comes with a semaphore the engine
//! signals as it hands a frame drawn into it over (the image released to the outside
//! world, as the Vulkan standard asks): the viewer waits on it, saying the image's layout,
//! before reading the image. Each Ready is one signal, and the viewer waits on each
//! Ready of the pool it draws exactly once. Without `sync` the engine's having finished
//! the frame on the GPU before Ready is all there is (enough on NVIDIA's driver).
//!
//! Either side closing the socket ends it; the engine then lets the monitor's viewer go
//! as if the window had been let go of. Every message is `WORDS` little-endian u32s.
//!
//! On Windows (docs/shared-display.md, route B) the socket is a named pipe
//! (`platform::duplex::Pipe`) and nothing goes alongside a message: the pool's images are
//! D3D11 textures (`Pool`'s `kind`, KIND_D3D11) and its sync one D3D11 fence (`Fence`), each
//! a handle the engine duplicated into the viewer's process (the pid the pipe says, which
//! `Hello` also says), its value in the message's own words (`handle`). Each `Ready` says
//! the fence's `value` once the image holds the frame. On Linux those words are 0, as they
//! were: the same bytes as before.

#![cfg(any(unix, windows))]

use std::io;
#[cfg(unix)]
use std::io::{IoSlice, IoSliceMut};
#[cfg(unix)]
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
#[cfg(unix)]
use std::os::unix::net::UnixStream;

#[cfg(unix)]
use nix::sys::socket::{ControlMessage, ControlMessageOwned, MsgFlags, recvmsg, sendmsg};
#[cfg(windows)]
pub use platform::duplex::Pipe;

/// Bumped when a message changes; a viewer of another version is refused. Windows' words
/// (pid, kind, handle, value) are in words Linux sends as 0, and a Windows engine never met
/// a viewer of an older protocol, so they didn't need one. 3: Screen, which a Windows
/// viewer sends and an engine of 2 would not know.
pub const VERSION: u32 = 3;
const WORDS: usize = 8;
const BYTES: usize = WORDS * 4;

/// Images in a pool: one drawn, one waiting, one being composited. On macOS one more: a
/// replaced image comes back part way into the next refresh (the viewer's give-back
/// point), and with three the engine had nothing to draw into until then, so a frame
/// that took the GPU more than the rest of that refresh missed the next one.
pub const POOL: u32 = if cfg!(target_os = "macos") { 4 } else { 3 };

/// The pool's pixel format: 8-bit RGBA, already display-encoded, rows from the top.
pub const FORMAT_RGBA8: u32 = 1;
/// The same in BGRA order (macOS's IOSurfaces, the order Core Animation shows).
pub const FORMAT_BGRA8: u32 = 2;

/// What a pool's images and sync are: Vulkan memory and semaphores as file descriptors
/// (Linux), D3D11 textures and one D3D11 fence as NT handles (Windows' route B), or
/// IOSurfaces by Mach port (macOS: `mach`), with no sync of their own.
pub const KIND_OPAQUE_FD: u32 = 0;
pub const KIND_D3D11: u32 = 1;
pub const KIND_IOSURFACE: u32 = 2;

#[cfg(target_os = "macos")]
pub mod mach;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    Record,
    Source,
    /// A scope's picture, not a monitor's (macOS, where the engine can't put a scope into a
    /// client's window itself: docs/shared-display.md). The hello's `window` is the id
    /// SetScopes names it by.
    Scope,
}

impl Role {
    /// The role's word in a hello: 0 and 1 as they always were.
    fn word(self) -> u32 {
        match self {
            Role::Record => 0,
            Role::Source => 1,
            Role::Scope => 2,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Msg {
    /// `pid`: the viewer's process, on Windows (checked against the pipe's); 0 on Linux.
    Hello { version: u32, role: Role, window: u32, size: (u32, u32), sync: bool, pid: u32 },
    /// `uuid`: the GPU's (Linux), or its LUID in the first 8 bytes (Windows).
    Pool { generation: u32, size: (u32, u32), count: u32, format: u32, uuid: [u8; 16], kind: u32 },
    /// `handle`: the image's, given to the viewer (Windows); 0 where it goes alongside (Linux).
    Image { generation: u32, index: u32, bytes: u64, handle: u64 },
    Semaphore { generation: u32, index: u32 },
    /// The pool's one fence (Windows), its handle given to the viewer: before the images.
    Fence { generation: u32, handle: u64 },
    /// `value`: the pool's fence reaches it once the image holds the frame (Windows); 0 on Linux.
    Ready { generation: u32, index: u32, frame: u32, value: u64 },
    Free { generation: u32, index: u32 },
    Size { size: (u32, u32) },
    /// What the screen did (Windows: DXGI's frame statistics, read after each present):
    /// the images, by their Ready's `frame`, shown up to `through`; `repeats` refreshes
    /// that showed the image before `late` again before `late` was shown; `unshown`
    /// presents, from `late` on, replaced before they were shown. `readable` 0: the
    /// statistics can't be read on this window, and nothing more is said of it.
    Screen { through: u32, late: u32, repeats: u32, unshown: u32, readable: bool },
}

impl Msg {
    fn words(&self) -> [u32; WORDS] {
        let mut w = [0u32; WORDS];
        match *self {
            Msg::Hello { version, role, window, size, sync, pid } => {
                w.copy_from_slice(&[1, version, role.word(), window, size.0, size.1, sync as u32, pid]);
            }
            Msg::Pool { generation, size, count, format, uuid, kind } => {
                // Too long for one message's words with the uuid: the uuid goes in a
                // second message's (see `send`).
                let _ = uuid;
                w[..7].copy_from_slice(&[2, generation, size.0, size.1, count, format, kind]);
            }
            Msg::Image { generation, index, bytes, handle } => {
                w[..7].copy_from_slice(&[3, generation, index, bytes as u32, (bytes >> 32) as u32, handle as u32, (handle >> 32) as u32]);
            }
            Msg::Ready { generation, index, frame, value } => w[..6].copy_from_slice(&[4, generation, index, frame, value as u32, (value >> 32) as u32]),
            Msg::Free { generation, index } => w[..3].copy_from_slice(&[5, generation, index]),
            Msg::Size { size } => w[..3].copy_from_slice(&[6, size.0, size.1]),
            Msg::Semaphore { generation, index } => w[..3].copy_from_slice(&[8, generation, index]),
            Msg::Fence { generation, handle } => w[..4].copy_from_slice(&[9, generation, handle as u32, (handle >> 32) as u32]),
            Msg::Screen { through, late, repeats, unshown, readable } => w[..6].copy_from_slice(&[10, through, late, repeats, unshown, readable as u32]),
        }
        w
    }

    /// The message these words say; a Pool's uuid from `next`, the words after it.
    fn from_words(w: &[u32; WORDS], next: impl FnOnce() -> io::Result<[u32; WORDS]>) -> io::Result<Msg> {
        let join = |lo: u32, hi: u32| lo as u64 | (hi as u64) << 32;
        Ok(match w[0] {
            1 => Msg::Hello { version: w[1], role: match w[2] {
                    1 => Role::Source,
                    2 => Role::Scope,
                    _ => Role::Record,
                },
                window: w[3], size: (w[4], w[5]), sync: w[6] == 1, pid: w[7] },
            2 => {
                let u = next()?;
                if u[0] != 7 {
                    return Err(bad(format!("a pool's uuid expected, got message {}", u[0])));
                }
                let mut uuid = [0u8; 16];
                for i in 0..4 {
                    uuid[i * 4..][..4].copy_from_slice(&u[1 + i].to_le_bytes());
                }
                Msg::Pool { generation: w[1], size: (w[2], w[3]), count: w[4], format: w[5], uuid, kind: w[6] }
            }
            3 => Msg::Image { generation: w[1], index: w[2], bytes: join(w[3], w[4]), handle: join(w[5], w[6]) },
            4 => Msg::Ready { generation: w[1], index: w[2], frame: w[3], value: join(w[4], w[5]) },
            5 => Msg::Free { generation: w[1], index: w[2] },
            6 => Msg::Size { size: (w[1], w[2]) },
            8 => Msg::Semaphore { generation: w[1], index: w[2] },
            9 => Msg::Fence { generation: w[1], handle: join(w[2], w[3]) },
            10 => Msg::Screen { through: w[1], late: w[2], repeats: w[3], unshown: w[4], readable: w[5] == 1 },
            k => return Err(bad(format!("no message {k}"))),
        })
    }
}

/// A Pool's uuid, the words of the message after it.
fn uuid_words(uuid: &[u8; 16]) -> [u32; WORDS] {
    let mut w = [0u32; WORDS];
    w[0] = 7;
    for i in 0..4 {
        w[1 + i] = u32::from_le_bytes(uuid[i * 4..][..4].try_into().unwrap());
    }
    w
}

fn words_of(b: &[u8; BYTES]) -> [u32; WORDS] {
    std::array::from_fn(|i| u32::from_le_bytes(b[i * 4..][..4].try_into().unwrap()))
}

fn bytes(w: &[u32; WORDS]) -> [u8; BYTES] {
    let mut b = [0u8; BYTES];
    for (i, v) in w.iter().enumerate() {
        b[i * 4..][..4].copy_from_slice(&v.to_le_bytes());
    }
    b
}

/// A send to a viewer that has gone returns EPIPE rather than raising SIGPIPE: Linux asks
/// it of each send, macOS (which has no MSG_NOSIGNAL) of the socket (SO_NOSIGPIPE).
#[cfg(all(unix, not(target_os = "macos")))]
fn no_sigpipe(_s: &UnixStream) -> io::Result<MsgFlags> {
    Ok(MsgFlags::MSG_NOSIGNAL)
}

#[cfg(target_os = "macos")]
fn no_sigpipe(s: &UnixStream) -> io::Result<MsgFlags> {
    use nix::libc;
    let on: libc::c_int = 1;
    // SAFETY: a socket option set on the stream's own fd, from a c_int that outlives the call.
    let r = unsafe { libc::setsockopt(s.as_raw_fd(), libc::SOL_SOCKET, libc::SO_NOSIGPIPE, (&on as *const libc::c_int).cast(), size_of::<libc::c_int>() as libc::socklen_t) };
    if r != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(MsgFlags::empty())
}

#[cfg(unix)]
fn send_words(s: &UnixStream, w: &[u32; WORDS], fd: Option<RawFd>) -> io::Result<()> {
    let flags = no_sigpipe(s)?;
    let b = bytes(w);
    let fds = fd.map(|f| [f]);
    let cmsgs: Vec<ControlMessage> = fds.as_ref().map(|f| ControlMessage::ScmRights(f)).into_iter().collect();
    let mut sent = 0;
    while sent < BYTES {
        let n = match sendmsg::<()>(s.as_raw_fd(), &[IoSlice::new(&b[sent..])], if sent == 0 { &cmsgs } else { &[] }, flags, None) {
            // A signal before anything was sent: again (its fds with it).
            Err(nix::errno::Errno::EINTR) => continue,
            r => r.map_err(io::Error::from)?,
        };
        if n == 0 {
            return Err(io::ErrorKind::WriteZero.into());
        }
        sent += n;
    }
    Ok(())
}

/// Send `msg`, with `fd` (an Image's or a Semaphore's) passed alongside.
#[cfg(unix)]
pub fn send(s: &UnixStream, msg: &Msg, fd: Option<RawFd>) -> io::Result<()> {
    send_words(s, &msg.words(), fd)?;
    if let Msg::Pool { uuid, .. } = msg {
        send_words(s, &uuid_words(uuid), None)?;
    }
    Ok(())
}

/// Send `msg`; its handles, given to the viewer already, are in its words.
#[cfg(windows)]
pub fn send(s: &Pipe, msg: &Msg) -> io::Result<()> {
    let mut b = bytes(&msg.words()).to_vec();
    if let Msg::Pool { uuid, .. } = msg {
        b.extend_from_slice(&bytes(&uuid_words(uuid)));
    }
    // One write, so a Pool and its uuid go together whoever else writes.
    s.write_all(&b)
}

/// The next message.
#[cfg(windows)]
pub fn recv(s: &Pipe) -> io::Result<Msg> {
    let read = || -> io::Result<[u32; WORDS]> {
        let mut b = [0u8; BYTES];
        s.read_exact(&mut b)?;
        Ok(words_of(&b))
    };
    Msg::from_words(&read()?, read)
}

#[cfg(unix)]
fn recv_words(s: &UnixStream) -> io::Result<([u32; WORDS], Option<OwnedFd>)> {
    let mut b = [0u8; BYTES];
    let mut got = 0;
    let mut fd = None;
    while got < BYTES {
        let mut cmsg = nix::cmsg_space!([RawFd; 4]);
        let mut iov = [IoSliceMut::new(&mut b[got..])];
        // Received fds are close-on-exec, so no helper the engine starts inherits them:
        // asked of the receive on Linux; on macOS, which has no MSG_CMSG_CLOEXEC, set on
        // each fd as it comes (close_on_exec).
        #[cfg(not(target_os = "macos"))]
        let flags = MsgFlags::MSG_CMSG_CLOEXEC;
        #[cfg(target_os = "macos")]
        let flags = MsgFlags::empty();
        let msg = match recvmsg::<()>(s.as_raw_fd(), &mut iov, Some(&mut cmsg), flags) {
            Err(nix::errno::Errno::EINTR) => continue,
            r => r.map_err(io::Error::from)?,
        };
        if msg.bytes == 0 {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
        for c in msg.cmsgs().map_err(io::Error::from)? {
            if let ControlMessageOwned::ScmRights(fds) = c {
                for f in fds {
                    // SAFETY: just received, owned by nobody else; extra ones are closed.
                    let f = unsafe { OwnedFd::from_raw_fd(f) };
                    #[cfg(target_os = "macos")]
                    close_on_exec(&f)?;
                    if fd.is_none() {
                        fd = Some(f);
                    }
                }
            }
        }
        got += msg.bytes;
    }
    Ok((words_of(&b), fd))
}

/// Mark a received fd close-on-exec (macOS: what MSG_CMSG_CLOEXEC does on Linux).
#[cfg(target_os = "macos")]
fn close_on_exec(f: &OwnedFd) -> io::Result<()> {
    use nix::libc;
    // SAFETY: fcntl on an fd this process owns; FD_CLOEXEC is its only descriptor flag.
    if unsafe { libc::fcntl(f.as_raw_fd(), libc::F_SETFD, libc::FD_CLOEXEC) } == -1 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

fn bad(what: String) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, what)
}

/// The next message, with the fd an Image or a Semaphore carries.
#[cfg(unix)]
pub fn recv(s: &UnixStream) -> io::Result<(Msg, Option<OwnedFd>)> {
    let (w, fd) = recv_words(s)?;
    let msg = Msg::from_words(&w, || recv_words(s).map(|(u, _)| u))?;
    Ok((msg, fd))
}

/// The viewer socket beside the engine's: `engine.sock` has `engine.sock.viewer`.
pub fn viewer_socket(engine_socket: &std::path::Path) -> std::path::PathBuf {
    let mut p = engine_socket.as_os_str().to_owned();
    p.push(".viewer");
    p.into()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every message, with Windows' words set (as Linux's are 0, below).
    fn every_message() -> Vec<Msg> {
        vec![
            Msg::Hello { version: VERSION, role: Role::Source, window: 0xe0_0065, size: (1483, 932), sync: true, pid: 4242 },
            Msg::Hello { version: VERSION, role: Role::Record, window: 7, size: (8, 9), sync: false, pid: 0 },
            Msg::Semaphore { generation: 3, index: 2 },
            Msg::Pool { generation: 3, size: (1920, 1080), count: POOL, format: FORMAT_RGBA8, uuid: std::array::from_fn(|i| i as u8 * 7), kind: KIND_D3D11 },
            Msg::Fence { generation: 3, handle: (1 << 33) + 0x2f4 },
            Msg::Image { generation: 3, index: 2, bytes: (5 << 32) + 12345, handle: 0x1a8 },
            Msg::Ready { generation: 3, index: 1, frame: 99, value: (7 << 32) + 99 },
            Msg::Free { generation: 3, index: 1 },
            Msg::Size { size: (800, 450) },
            Msg::Screen { through: 1441, late: 1440, repeats: 1, unshown: 0, readable: true },
            Msg::Screen { through: 0, late: 0, repeats: 0, unshown: 0, readable: false },
        ]
    }

    /// Linux's messages are the bytes they were before Windows' words: those are 0.
    #[test]
    fn linux_words_are_as_they_were() {
        let hello = Msg::Hello { version: VERSION, role: Role::Source, window: 9, size: (4, 5), sync: true, pid: 0 };
        assert_eq!(hello.words(), [1, VERSION, 1, 9, 4, 5, 1, 0]);
        let pool = Msg::Pool { generation: 3, size: (4, 5), count: POOL, format: FORMAT_RGBA8, uuid: [0; 16], kind: KIND_OPAQUE_FD };
        assert_eq!(pool.words(), [2, 3, 4, 5, POOL, FORMAT_RGBA8, 0, 0]);
        assert_eq!(Msg::Image { generation: 3, index: 2, bytes: 64, handle: 0 }.words(), [3, 3, 2, 64, 0, 0, 0, 0]);
        assert_eq!(Msg::Ready { generation: 3, index: 1, frame: 99, value: 0 }.words(), [4, 3, 1, 99, 0, 0, 0, 0]);
    }

    #[cfg(unix)]
    #[test]
    fn every_message_comes_back_as_sent() {
        let (a, b) = UnixStream::pair().unwrap();
        let msgs = every_message();
        for m in &msgs {
            send(&a, m, None).unwrap();
        }
        for m in &msgs {
            assert_eq!(&recv(&b).unwrap().0, m);
        }
    }

    /// Over the viewer pipe, with the engine's thread sending while the viewer's reads.
    #[cfg(windows)]
    #[test]
    fn every_message_comes_back_as_sent() {
        let path = std::env::temp_dir().join(format!("eb-frameshare-{}.viewer", std::process::id()));
        let l = platform::duplex::Listener::bind(&path).unwrap();
        let viewer = std::thread::spawn(move || {
            let p = Pipe::connect(&path).unwrap();
            (0..every_message().len()).map(|_| recv(&p).unwrap()).collect::<Vec<_>>()
        });
        let engine = l.accept().unwrap().unwrap();
        for m in &every_message() {
            send(&engine, m).unwrap();
        }
        assert_eq!(viewer.join().unwrap(), every_message());
    }

    /// An image's handle, given to the viewer's process by the pid the pipe says, opens
    /// there: here a file, read through the handle the message carried.
    #[cfg(windows)]
    #[test]
    fn an_image_brings_its_handle() {
        use std::io::Read;
        let dir = std::env::temp_dir().join(format!("eb-frameshare-h-{}", std::process::id()));
        std::fs::write(&dir, b"the image").unwrap();
        let path = std::env::temp_dir().join(format!("eb-frameshare-h-{}.viewer", std::process::id()));
        let l = platform::duplex::Listener::bind(&path).unwrap();
        let viewer = std::thread::spawn(move || {
            let p = Pipe::connect(&path).unwrap();
            send(&p, &Msg::Hello { version: VERSION, role: Role::Source, window: 1, size: (2, 2), sync: true, pid: std::process::id() }).unwrap();
            let Msg::Image { handle, .. } = recv(&p).unwrap() else { panic!("an image expected") };
            // SAFETY: given to this process by the engine's end, taken once.
            let mut f = std::fs::File::from(unsafe { platform::duplex::take(handle) });
            let mut s = String::new();
            f.read_to_string(&mut s).unwrap();
            s
        });
        let engine = l.accept().unwrap().unwrap();
        let Msg::Hello { pid, .. } = recv(&engine).unwrap() else { panic!("a hello expected") };
        assert_eq!(pid, engine.client_pid().unwrap());
        let file = std::fs::File::open(&dir).unwrap();
        let handle = platform::duplex::Process::open(pid).unwrap().give(file.into()).unwrap();
        send(&engine, &Msg::Image { generation: 1, index: 0, bytes: 64, handle }).unwrap();
        assert_eq!(viewer.join().unwrap(), "the image");
        let _ = std::fs::remove_file(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn an_image_brings_its_fd() {
        let (a, b) = UnixStream::pair().unwrap();
        let file = std::fs::File::open("/dev/null").unwrap();
        send(&a, &Msg::Image { generation: 1, index: 0, bytes: 64, handle: 0 }, Some(file.as_raw_fd())).unwrap();
        let (m, fd) = recv(&b).unwrap();
        assert_eq!(m, Msg::Image { generation: 1, index: 0, bytes: 64, handle: 0 });
        assert!(fd.is_some());
    }
}
