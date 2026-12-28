//! Raised (but not real-time) priority for the threads the picture waits on, from RtKit;
//! on macOS, a quality-of-service class each takes itself (user-interactive for the render
//! thread, user-initiated for the upload threads).
//!
//! The render thread and the upload threads feeding it run above everything else that
//! is not real-time, so other programs, and the engine's own decoders, can't hold them
//! off the CPU when every core is busy. A raised nice level rather than real-time: a
//! real-time thread that runs past RtKit's CPU limit without blocking gets the whole
//! engine killed, and the render thread now and then does long pieces of work (new
//! pipelines, a new GPU device).

#[cfg(not(target_os = "macos"))]
use std::time::Duration;

/// The render thread: RtKit's floor.
pub const RENDER_NICE: i32 = -15;
/// The upload threads: above the decoders and everything else, below the render thread.
pub const UPLOAD_NICE: i32 = -10;

/// The calling thread's id, as RtKit and /proc name it.
pub fn this_thread() -> u64 {
    platform::thread::id()
}

#[cfg(not(target_os = "macos"))]
fn raise_thread(tid: u64, nice: i32) -> Result<(), String> {
    platform::realtime::raise_thread(tid, nice)
}

/// How long a refused request is tried again for, and how often. RtKit grants about 25
/// requests in 20 s for each user and refuses the rest as busy, so new upload threads made
/// in a burst (layouts changing, monitors made again) wait their turn rather than staying
/// at normal priority for good.
#[cfg(not(target_os = "macos"))]
const RETRY_FOR: Duration = Duration::from_secs(60);
#[cfg(not(target_os = "macos"))]
const RETRY_EVERY: Duration = Duration::from_secs(2);

/// Ask RtKit, from a helper thread, to give thread `tid` of this process nice level
/// `nice`, trying again while it says busy and the thread is still there. Doesn't wait,
/// so the thread asking for it starts work at once. `what` names it in the log.
pub fn raise_thread_later(tid: u64, nice: i32, what: String) {
    // macOS: a thread takes its class itself, at once (there is no RtKit to ask, and no
    // other thread can do it for it). Every caller asks for itself.
    #[cfg(target_os = "macos")]
    {
        if tid != this_thread() {
            eprintln!("{what} left at the priority it started with: on macOS a thread raises itself");
            return;
        }
        match platform::thread::raise_self(nice) {
            Ok(class) if what == "render thread" => eprintln!("render thread in the {class} class"),
            Ok(_) => {}
            Err(e) => eprintln!("{what} left at the priority it started with: {e}"),
        }
    }
    #[cfg(not(target_os = "macos"))]
    raise_thread_asked(tid, nice, what);
}

#[cfg(not(target_os = "macos"))]
fn raise_thread_asked(tid: u64, nice: i32, what: String) {
    use std::sync::{Mutex, OnceLock, mpsc};
    static ASKS: OnceLock<Mutex<mpsc::Sender<(u64, i32, String)>>> = OnceLock::new();
    let tx = ASKS.get_or_init(|| {
        let (tx, rx) = mpsc::channel::<(u64, i32, String)>();
        std::thread::Builder::new()
            .name("priority".into())
            .spawn(move || asker(rx))
            .expect("spawning the priority thread");
        Mutex::new(tx)
    });
    let _ = tx.lock().unwrap().send((tid, nice, what));
}

/// Whether a refusal is one that passes: RtKit busy (its limit on requests in a burst),
/// or gone while it was asked (the system starts it again, and it answers the next
/// request). A thread refused so is asked for again; one refused for good is not.
#[cfg(not(target_os = "macos"))]
fn passing(refusal: &str) -> bool {
    ["busy", "disconnected", "NoReply", "not receive a reply", "timed out"].iter().any(|w| refusal.contains(w))
}

#[cfg(not(target_os = "macos"))]
fn asker(rx: std::sync::mpsc::Receiver<(u64, i32, String)>) {
    use std::time::Instant;
    // Waiting: (tid, nice, what, first asked, refusals so far).
    let mut waiting: Vec<(u64, i32, String, Instant, u32)> = Vec::new();
    loop {
        let got = if waiting.is_empty() { rx.recv().ok() } else { rx.recv_timeout(RETRY_EVERY).ok() };
        if let Some((tid, nice, what)) = got {
            waiting.push((tid, nice, what, Instant::now(), 0));
        } else if waiting.is_empty() {
            return; // every sender gone
        }
        waiting.retain_mut(|(tid, nice, what, since, refused)| {
            if !platform::thread::exists(*tid) {
                return false; // it ended meanwhile
            }
            match raise_thread(*tid, *nice) {
                Ok(()) => {
                    if *refused > 0 {
                        eprintln!("{what} at nice {nice}, after {refused} refusals over {:.0} s", since.elapsed().as_secs_f64());
                    } else if what == "render thread" {
                        eprintln!("render thread at nice {nice}");
                    }
                    false
                }
                Err(e) if passing(&e) && since.elapsed() < RETRY_FOR => {
                    *refused += 1;
                    true
                }
                Err(e) => {
                    eprintln!("{what} left at the priority it started with: {e}");
                    false
                }
            }
        });
    }
}
