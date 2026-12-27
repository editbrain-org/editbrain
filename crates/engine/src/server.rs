//! The socket clients talk to: length-prefixed protobuf over a stream socket (a Unix
//! socket; `platform::ipc`).
//! Each connection gets a thread; requests go to the controller in arrival order. A
//! connection whose first message is Subscribe carries the state stream instead.

use text::tx;
use std::io::{Read, Write};
use std::path::Path;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{Sender, channel};

use anyhow::Result;
use platform::ipc::{Closer, Listener, Stream};
use api::v1::{self, client_message};
use prost::Message;

use crate::controller::Request;
use crate::stream;

/// Largest message accepted, to keep a broken client from exhausting memory.
const MAX_MESSAGE: usize = 256 << 20;

/// Connection numbers, from 1; 0 is the engine's own viewer window.
static NEXT_CLIENT: AtomicU64 = AtomicU64::new(1);

/// What shuts the socket listened on, when the engine is asked to stop; and whether it
/// has been.
static LISTENING: Mutex<Option<Closer>> = Mutex::new(None);
static STOPPING: AtomicBool = AtomicBool::new(false);

/// Take no more connections: the socket's file removed and its listener shut, so a
/// client (or a new engine) never reaches an engine that is going. Its threads can take
/// seconds to end in the GPU driver while the process already looks gone; a connection
/// made meanwhile waited on the dying listener and was reset when it closed.
pub fn stop_listening() {
    STOPPING.store(true, Ordering::SeqCst);
    if let Some(closer) = LISTENING.lock().unwrap().take() {
        // The listener is still open: the server thread keeps it.
        closer.close();
    }
}

/// The engine's socket, claimed: refused if another engine is answering on it. main()
/// claims it before anything else starts, so an engine that can't have it exits at once
/// with nothing running. (It once found out only in its server thread, after the GPU
/// devices and render threads had started, and exited from there with them running in
/// the driver: the process's exit took the driver away under them and one crashed, a
/// segfault in render-source. Found starting a second engine on a socket in
/// use.) On Windows an engine still stopping holds its pipe until its process exits:
/// waited for (`claim_within`), where one serving is refused at once.
pub fn bind(path: &Path) -> Result<Listener> {
    // A socket left by an engine that died is taken over; one still answering refused.
    let listener = claim(path).map_err(|e| {
        if e.kind() == std::io::ErrorKind::AddrInUse { anyhow::anyhow!("{e}") } else { anyhow::Error::new(e).context(tx!("binding {path}", path = path.display())) }
    })?;
    *LISTENING.lock().unwrap() = Some(listener.closer());
    Ok(listener)
}

#[cfg(not(windows))]
fn claim(path: &Path) -> std::io::Result<Listener> {
    Listener::bind(path)
}

/// How long a start waits on Windows for an engine on its way out to let go of the pipe.
/// Its pipe lasts until its process has exited, about 0.4 s after StopEngine is
/// answered, while its connections' instances are still open.
#[cfg(windows)]
const STOPPING_WAIT: std::time::Duration = std::time::Duration::from_secs(5);

#[cfg(windows)]
fn claim(path: &Path) -> std::io::Result<Listener> {
    let (listener, waited) = claim_within(path, STOPPING_WAIT)?;
    if let Some(w) = waited {
        eprintln!("editbrain engine: waited {:.2} s for the engine before on {} to finish stopping", w.as_secs_f64(), platform::ipc::pipe_name(path));
    }
    Ok(listener)
}

/// The pipe claimed on Windows, where it is refused while any instance of it is open: an
/// engine serving on it is refused at once; one stopping (it takes no more connections,
/// its open ones going with its process) is waited for, up to `wait`. How long it waited,
/// if it did.
#[cfg(windows)]
fn claim_within(path: &Path, wait: std::time::Duration) -> std::io::Result<(Listener, Option<std::time::Duration>)> {
    let t0 = std::time::Instant::now();
    let mut refused = false;
    loop {
        match Listener::bind(path) {
            Ok(l) => return Ok((l, refused.then(|| t0.elapsed()))),
            Err(e) if e.kind() == std::io::ErrorKind::AddrInUse => {
                // A serving engine keeps an instance waiting for its next client, so it takes
                // this one (and lets it go); a stopping one has none.
                if serving(path) {
                    return Err(e);
                }
                if t0.elapsed() >= wait {
                    return Err(std::io::Error::new(e.kind(), format!("{e}: it took no connection, and had not finished stopping after {} s", wait.as_secs())));
                }
                refused = true;
                std::thread::sleep(std::time::Duration::from_millis(20));
            }
            Err(e) => return Err(e),
        }
    }
}

/// Whether an engine takes a connection on the pipe: one attempt, not waiting while every
/// instance is busy (a serving engine's is so only between one client and its next
/// instance, and the next attempt finds it).
#[cfg(windows)]
fn serving(path: &Path) -> bool {
    std::fs::OpenOptions::new().read(true).write(true).open(platform::ipc::pipe_name(path)).is_ok()
}

/// Answer clients on the socket bind() claimed, each on a thread of its own.
pub fn listen(listener: Listener, controller: Sender<Request>) -> Result<()> {
    for stream in listener.incoming() {
        if STOPPING.load(Ordering::SeqCst) {
            break;
        }
        let Ok(stream) = stream else { continue };
        let tx = controller.clone();
        std::thread::Builder::new().name("client".into()).spawn(move || {
            let _ = serve(stream, tx);
        })?;
    }
    Ok(())
}

fn read_message(stream: &mut Stream, buf: &mut Vec<u8>) -> Result<Option<v1::ClientMessage>> {
    let mut len = [0u8; 4];
    if stream.read_exact(&mut len).is_err() {
        return Ok(None); // client went away
    }
    let n = u32::from_le_bytes(len) as usize;
    anyhow::ensure!(n <= MAX_MESSAGE, "message of {n} bytes is too large");  // not text
    buf.resize(n, 0);
    stream.read_exact(buf)?;
    Ok(Some(v1::ClientMessage::decode(buf.as_slice())?))
}

fn write_message(stream: &mut Stream, out: &v1::ServerMessage) -> Result<()> {
    let bytes = out.encode_to_vec();
    stream.write_all(&(bytes.len() as u32).to_le_bytes())?;
    stream.write_all(&bytes)?;
    Ok(())
}

fn serve(mut stream: Stream, controller: Sender<Request>) -> Result<()> {
    let client = NEXT_CLIENT.fetch_add(1, Ordering::Relaxed);
    let (reply_tx, reply_rx) = channel();
    let mut buf = Vec::new();
    let mut first = true;
    while let Some(msg) = read_message(&mut stream, &mut buf)? {
        if first && matches!(msg.kind, Some(client_message::Kind::Subscribe(_))) {
            let (tx, rx) = stream::channel();
            controller.send(Request { msg, reply: None, client, events: Some(tx) })?;
            // Nothing more is read from a stream connection; it ends when the client
            // closes it and a write fails, or the engine stops.
            for out in rx {
                write_message(&mut stream, &out)?;
            }
            return Ok(());
        }
        first = false;
        controller.send(Request { msg, reply: Some(reply_tx.clone()), client, events: None })?;
        let out: v1::ServerMessage = reply_rx.recv()?;
        write_message(&mut stream, &out)?;
    }
    Ok(())
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    fn socket(name: &str) -> std::path::PathBuf {
        std::env::temp_dir().join(format!("editbrain-claim-{}-{name}", std::process::id())).join("engine.sock")
    }

    /// An engine serving on the pipe (an instance waiting for its next client): a second
    /// engine started beside it is refused at once, not after the wait for a stopping one.
    #[test]
    fn a_second_engine_beside_a_serving_one_is_refused_at_once() {
        let p = socket("serving");
        let _serving = Listener::bind(&p).unwrap();
        let t0 = Instant::now();
        let e = claim_within(&p, Duration::from_secs(5)).err().expect("refused");
        assert_eq!(e.kind(), std::io::ErrorKind::AddrInUse);
        assert!(t0.elapsed() < Duration::from_secs(1), "refused after {:?}", t0.elapsed());
    }

    /// An engine stopping (no instance waiting, a connection's still open until its process
    /// exits): the next engine waits for it, and takes the pipe once it has gone.
    #[test]
    fn the_next_engine_waits_for_a_stopping_one_to_let_go() {
        let p = socket("stopping");
        let stopping = Listener::bind(&p).unwrap();
        let client = platform::ipc::connect(&p).unwrap();
        let gone = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(300));
            drop(client);
            drop(stopping);
        });
        let (_next, waited) = claim_within(&p, Duration::from_secs(5)).unwrap();
        gone.join().unwrap();
        let waited = waited.expect("it waited");
        assert!(waited >= Duration::from_millis(250) && waited < Duration::from_secs(2), "waited {waited:?}");
    }

    /// One that has not let go within the wait: refused, saying so.
    #[test]
    fn a_stopping_engine_that_does_not_let_go_is_refused_after_the_wait() {
        let p = socket("stuck");
        let _stopping = Listener::bind(&p).unwrap();
        let _client = platform::ipc::connect(&p).unwrap();
        let t0 = Instant::now();
        let e = claim_within(&p, Duration::from_millis(200)).err().expect("refused");
        assert!(e.to_string().contains("had not finished stopping"), "{e}");
        assert!(t0.elapsed() >= Duration::from_millis(200) && t0.elapsed() < Duration::from_secs(2), "after {:?}", t0.elapsed());
    }
}
