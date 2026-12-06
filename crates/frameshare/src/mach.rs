//! macOS: the Mach ports a pool's IOSurfaces go by (docs/shared-display.md, macOS). A Mach
//! port can't go along a Unix socket as a file descriptor can, so beside the viewer socket
//! the engine has a Mach service of its own, named for that socket (`service_name`) in the
//! user's bootstrap namespace. A viewer looks it up and sends it a port of its own with the
//! window it said in its Hello (`Inbox::connect`); the engine then sends each image's
//! surface port to that port, with the image's generation and index (`send_port`).
//!
//! Who sent each message is the kernel's word (its audit token), not the message's: the
//! engine takes a viewer's port only from the process at the other end of its socket, of
//! the same user, and a viewer takes surfaces only from the engine's process.

use std::ffi::CString;
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::time::Duration;

use mach2::bootstrap::{bootstrap_look_up, bootstrap_port, bootstrap_register};
use mach2::kern_return::KERN_SUCCESS;
use mach2::mach_port::{mach_port_allocate, mach_port_deallocate, mach_port_destroy, mach_port_insert_right};
use mach2::message::{
    MACH_MSG_PORT_DESCRIPTOR, MACH_MSG_TYPE_MAKE_SEND, MACH_MSG_TYPE_MOVE_SEND, MACH_MSGH_BITS, MACH_MSGH_BITS_COMPLEX, MACH_RCV_MSG, MACH_RCV_TIMED_OUT, MACH_RCV_TIMEOUT,
    MACH_RCV_TRAILER_AUDIT, MACH_SEND_MSG, MACH_SEND_TIMEOUT, mach_msg, mach_msg_audit_trailer_t, mach_msg_body_t, mach_msg_destroy, mach_msg_header_t, mach_msg_port_descriptor_t,
};
use mach2::port::{MACH_PORT_NULL, MACH_PORT_RIGHT_RECEIVE, mach_port_t};
use mach2::traps::mach_task_self;

/// The ids of the two messages: a viewer's hello (its port) and an image's surface.
const HELLO: i32 = 0x6562_7601;
const SURFACE: i32 = 0x6562_7602;

/// How long a send waits for room in the other side's queue.
const SEND_WAIT: Duration = Duration::from_secs(2);

/// What bootstrap_register answers while another live process holds the name (launchd
/// says BOOTSTRAP_NOT_PRIVILEGED, 1100, not BOOTSTRAP_NAME_IN_USE): an engine on the same
/// socket that has not let go of its service yet.
const HELD_ELSEWHERE: i32 = 1100;
/// How long `Service::register` waits for that engine to let go, and how often it asks.
const HELD_WAIT: Duration = Duration::from_secs(5);
const HELD_STEP: Duration = Duration::from_millis(100);

/// The engine's service for the viewer socket at `socket`: the same for every process that
/// names the same socket, within bootstrap's 128 bytes.
pub fn service_name(socket: &Path) -> String {
    // FNV-1a of the path: short, and the same in every process.
    let mut h: u64 = 0xcbf2_9ce4_8422_2325;
    for b in socket.as_os_str().as_encoded_bytes() {
        h = (h ^ *b as u64).wrapping_mul(0x0100_0000_01b3);
    }
    format!("org.editbrain.viewer.{h:016x}")
}

/// The process at the other end of a Unix socket (the kernel's answer).
pub fn peer_pid(s: &UnixStream) -> io::Result<u32> {
    use nix::libc;
    let mut pid: libc::pid_t = 0;
    let mut len = size_of::<libc::pid_t>() as libc::socklen_t;
    // SAFETY: an int-sized option read into an int of this frame.
    if unsafe { libc::getsockopt(s.as_raw_fd(), libc::SOL_LOCAL, libc::LOCAL_PEERPID, (&mut pid as *mut libc::pid_t).cast(), &mut len) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(pid as u32)
}

fn kern(what: &str, r: i32) -> io::Result<()> {
    if r == KERN_SUCCESS { Ok(()) } else { Err(io::Error::other(format!("{what}: Mach error {r:#x}"))) }
}

/// A send right this process holds, given up when dropped.
#[derive(Debug)]
pub struct SendRight(mach_port_t);

impl SendRight {
    /// Takes ownership of a send right (a surface's port, say) this process holds.
    pub fn from_raw(port: mach_port_t) -> SendRight {
        SendRight(port)
    }

    pub fn as_raw(&self) -> mach_port_t {
        self.0
    }

    fn into_raw(self) -> mach_port_t {
        let p = self.0;
        std::mem::forget(self);
        p
    }
}

impl Drop for SendRight {
    fn drop(&mut self) {
        // SAFETY: a send right this process holds, given up once.
        unsafe { mach_port_deallocate(mach_task_self(), self.0) };
    }
}

/// A receive right of this process's own, with a send right made beside it.
struct ReceiveRight(mach_port_t);

impl ReceiveRight {
    fn new() -> io::Result<ReceiveRight> {
        let mut port = MACH_PORT_NULL;
        // SAFETY: a new port in this task's space, its name written to `port`.
        kern("a Mach port", unsafe { mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &mut port) })?;
        Ok(ReceiveRight(port))
    }

    /// The next message on it: (its id, its words, the port it carried, the sender's pid and
    /// effective uid). None once `wait` has passed with none.
    fn receive(&self, wait: Option<Duration>) -> io::Result<Option<(i32, [u32; 3], SendRight, u32, u32)>> {
        let mut buf = Received::default();
        let size = size_of::<Received>() as u32;
        // The audit trailer (format 0), with the sender's pid and uid.
        let trailer = (MACH_RCV_TRAILER_AUDIT as i32 & 0xf) << 24;
        let timeout = wait.map(|w| w.as_millis().min(u32::MAX as u128) as u32);
        let options = MACH_RCV_MSG | trailer | if timeout.is_some() { MACH_RCV_TIMEOUT } else { 0 };
        // SAFETY: a receive into a buffer of `size` bytes this frame owns.
        let r = unsafe { mach_msg(&mut buf.message.header, options, 0, size, self.0, timeout.unwrap_or(0), MACH_PORT_NULL) };
        if r == MACH_RCV_TIMED_OUT {
            return Ok(None);
        }
        kern("receiving a Mach message", r)?;
        let m = &buf.message;
        let whole = m.header.msgh_bits & MACH_MSGH_BITS_COMPLEX != 0
            && m.header.msgh_size as usize == size_of::<Message>()
            && m.body.msgh_descriptor_count == 1
            && m.port.type_ == MACH_MSG_PORT_DESCRIPTOR as u8
            && m.port.disposition == MACH_MSG_TYPE_MOVE_SEND as u8;
        if !whole {
            // SAFETY: the message just received, its rights given up.
            unsafe { mach_msg_destroy(&mut buf.message.header) };
            return Err(io::Error::new(io::ErrorKind::InvalidData, "a Mach message of another shape"));
        }
        let audit = buf.trailer.msgh_audit.val;
        // audit_token_t: [1] is the effective uid, [5] the pid.
        Ok(Some((m.header.msgh_id, m.words, SendRight(m.port.name), audit[5], audit[1])))
    }
}

impl Drop for ReceiveRight {
    fn drop(&mut self) {
        // SAFETY: this process's own port, destroyed once (its send rights become dead names).
        unsafe { mach_port_destroy(mach_task_self(), self.0) };
    }
}

/// A message carrying one port and three words.
#[repr(C)]
#[derive(Default)]
struct Message {
    header: mach_msg_header_t,
    body: mach_msg_body_t,
    port: mach_msg_port_descriptor_t,
    words: [u32; 3],
}

#[repr(C)]
#[derive(Default)]
struct Received {
    message: Message,
    trailer: mach_msg_audit_trailer_t,
}

/// Send `port` to `to` with `words`: `make` makes a send right from a receive right of this
/// process's, else the send right `port` is moved (given up here, sent or not).
fn send(to: mach_port_t, id: i32, port: mach_port_t, make: bool, words: [u32; 3]) -> io::Result<()> {
    let mut m = Message {
        header: mach_msg_header_t {
            msgh_bits: MACH_MSGH_BITS(mach2::message::MACH_MSG_TYPE_COPY_SEND, 0) | MACH_MSGH_BITS_COMPLEX,
            msgh_size: size_of::<Message>() as u32,
            msgh_remote_port: to,
            msgh_local_port: MACH_PORT_NULL,
            msgh_voucher_port: MACH_PORT_NULL,
            msgh_id: id,
        },
        body: mach_msg_body_t { msgh_descriptor_count: 1 },
        port: mach_msg_port_descriptor_t::new(port, if make { MACH_MSG_TYPE_MAKE_SEND } else { MACH_MSG_TYPE_MOVE_SEND }),
        words,
    };
    // SAFETY: a whole message of this frame's, sent to a send right this process holds.
    let r = unsafe { mach_msg(&mut m.header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, m.header.msgh_size, 0, MACH_PORT_NULL, SEND_WAIT.as_millis() as u32, MACH_PORT_NULL) };
    if r != KERN_SUCCESS && !make {
        // Not sent: the moved right is still this process's, and is given up.
        // SAFETY: the send right `port` names, held until now.
        unsafe { mach_port_deallocate(mach_task_self(), port) };
    }
    kern("sending a Mach message", r)
}

/// The engine's side: its service, and the viewers' ports as each says hello.
pub struct Service {
    port: ReceiveRight,
}

/// A viewer's port, said by the kernel to be from `pid`, for the window it named.
#[derive(Debug)]
pub struct Hello {
    pub pid: u32,
    pub window: u32,
    pub port: SendRight,
}

impl Service {
    /// The service for the viewer socket at `socket`, in this user's bootstrap namespace.
    /// While another process still holds the name (an engine on the same socket, stopping
    /// as this one starts) it is asked for again every 100 ms for up to 5 s. An engine
    /// lets go of its service before it says it is stopping (the engine's
    /// `shared_out::stop_listening`), which closes that race; this is the backstop for
    /// one that ended without doing so.
    pub fn register(socket: &Path) -> io::Result<Service> {
        let port = ReceiveRight::new()?;
        // SAFETY: a send right beside the receive right, for bootstrap to hand out.
        kern("a send right for the service", unsafe { mach_port_insert_right(mach_task_self(), port.0, port.0, MACH_MSG_TYPE_MAKE_SEND) })?;
        let name = CString::new(service_name(socket)).unwrap();
        let until = std::time::Instant::now() + HELD_WAIT;
        let r = loop {
            // SAFETY: the service's name and its send right, which bootstrap takes a reference to.
            let r = unsafe { bootstrap_register(bootstrap_port, name.as_ptr() as *mut _, port.0) };
            if r != HELD_ELSEWHERE || std::time::Instant::now() >= until {
                break r;
            }
            std::thread::sleep(HELD_STEP);
        };
        if r == HELD_ELSEWHERE {
            return Err(io::Error::other(format!("registering {name:?}: another engine on this socket is still running (it held the name for {} s)", HELD_WAIT.as_secs())));
        }
        kern(&format!("registering {name:?}"), r)?;
        // Bootstrap holds its own reference now.
        // SAFETY: the send right made above, given up once.
        unsafe { mach_port_deallocate(mach_task_self(), port.0) };
        Ok(Service { port })
    }

    /// The next viewer's hello, from a process of this user's; None once `wait` has passed.
    pub fn hello(&self, wait: Option<Duration>) -> io::Result<Option<Hello>> {
        loop {
            let Some((id, words, port, pid, uid)) = self.port.receive(wait)? else { return Ok(None) };
            // SAFETY: geteuid has no failure.
            if id != HELLO || uid != unsafe { nix::libc::geteuid() } {
                continue; // dropped: another user's, or not a hello
            }
            return Ok(Some(Hello { pid, window: words[0], port }));
        }
    }
}

/// Send an image's surface port (`surface`, a send right, given up here) to a viewer.
pub fn send_port(to: &SendRight, generation: u32, index: u32, surface: SendRight) -> io::Result<()> {
    send(to.as_raw(), SURFACE, surface.into_raw(), false, [generation, index, 0])
}

/// The viewer's side: its own port, given to the engine's service, which surfaces come to.
pub struct Inbox {
    port: ReceiveRight,
}

impl Inbox {
    /// Say hello to the engine's service for the socket at `socket`, for `window`.
    pub fn connect(socket: &Path, window: u32) -> io::Result<Inbox> {
        let name = CString::new(service_name(socket)).unwrap();
        let mut service = MACH_PORT_NULL;
        // SAFETY: the name, and a send right written to `service`.
        kern(&format!("looking up {name:?}"), unsafe { bootstrap_look_up(bootstrap_port, name.as_ptr(), &mut service) })?;
        let service = SendRight(service);
        let port = ReceiveRight::new()?;
        send(service.as_raw(), HELLO, port.0, true, [window, 0, 0])?;
        Ok(Inbox { port })
    }

    /// The next surface: (generation, index, its port), from process `from` only (others'
    /// are dropped). None once `wait` has passed.
    pub fn surface(&self, from: u32, wait: Option<Duration>) -> io::Result<Option<(u32, u32, SendRight)>> {
        loop {
            let Some((id, words, port, pid, _)) = self.port.receive(wait)? else { return Ok(None) };
            if id == SURFACE && pid == from {
                return Ok(Some((words[0], words[1], port)));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A viewer's hello reaches the engine's service with the window it named and the
    /// kernel's pid, and a port sent back reaches the viewer as a right to the same port.
    #[test]
    fn ports_go_both_ways() {
        let socket = std::env::temp_dir().join(format!("frameshare-mach-{}.sock", std::process::id()));
        let service = Service::register(&socket).unwrap();
        let inbox = Inbox::connect(&socket, 0x51).unwrap();
        let hello = service.hello(Some(Duration::from_secs(2))).unwrap().expect("a hello");
        assert_eq!((hello.pid, hello.window), (std::process::id(), 0x51));

        // A port of this process's to send: a receive right with a send right made from it.
        let target = ReceiveRight::new().unwrap();
        unsafe { mach_port_insert_right(mach_task_self(), target.0, target.0, MACH_MSG_TYPE_MAKE_SEND) };
        send_port(&hello.port, 7, 2, SendRight(target.0)).unwrap();
        let (generation, index, got) = inbox.surface(std::process::id(), Some(Duration::from_secs(2))).unwrap().expect("a surface");
        assert_eq!((generation, index), (7, 2));
        // Within one task a right to a port comes back under the same name.
        assert_eq!(got.as_raw(), target.0);
        assert!(inbox.surface(std::process::id(), Some(Duration::from_millis(50))).unwrap().is_none());
    }

    #[test]
    fn the_service_is_named_for_its_socket() {
        let a = service_name(Path::new("/tmp/a/engine.sock.viewer"));
        assert_eq!(a, service_name(Path::new("/tmp/a/engine.sock.viewer")));
        assert_ne!(a, service_name(Path::new("/tmp/b/engine.sock.viewer")));
        assert!(a.len() < 128);
    }
}
