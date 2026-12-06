//! The wire between a client (the engine; later other tools) and editbrain-lghelper, the
//! program of its own that serves frames of long-GOP files (H.264, HEVC and the like)
//! uncompressed, as the engine reads an intraframe file's: docs/media-resolution-spec.md,
//! The long-GOP helper. The helper only serves frames: it never writes a file.
//!
//! The helper is started by its client and talks on its stdin and stdout (its stderr is its
//! log). Each message is a little-endian u32 length (of what follows), a tag byte and its
//! payload:
//!
//! - `J`: a JSON request or reply.
//! - `F`: a frame: a u32 length, a JSON header of that length, then the frame's planes,
//!   packed tight one after another, as the engine's own decoder hands them over.
//!
//! Requests ("op"), each with an "id" its reply carries back, and replies may come in any
//! order:
//!
//! - `hello` {protocol, client} → {protocol, helper, version, hardware: [decoders]}
//! - `open` {path, index?, format?} → {file, frames, rate: [num, den], width, height,
//!   format, gop}: `index` is the frame index ingest wrote, so frame N is the same picture
//!   to the helper and to the copy; without it the helper counts the file's frames itself.
//!   `format` is the pixel format the frames are wanted in (the engine's names, as
//!   `media::frame::PixelFormat` prints them in FFmpeg's terms, `yuv422p10le` and the
//!   like); without it, the file's own.
//! - `frame` {file, n} → an `F` message, its header {file, n, width, height, format}.
//! - `close` {file} → {}.
//! - `quit` → the helper ends.
//!
//! Optional, with no reply, and a helper may ignore them: `hint` {file, at, direction,
//! speed} (where a stream's playhead is and how it moves, to decode ahead), `moving` {on}
//! (the picture is moving: background work holds off).
//!
//! Every reply has "ok", and "error" when it is false.

use std::collections::HashMap;
use std::io::{self, BufReader, BufWriter, Read, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{Sender, channel};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail};
use serde_json::{Value, json};

/// The protocol's version: the helper and its client must say the same.
pub const PROTOCOL: u64 = 1;

pub const JSON: u8 = b'J';
pub const FRAME: u8 = b'F';

/// The most one message may hold: a frame of 8K at 16 bits a sample, 4:4:4, with room.
pub const MAX_MESSAGE: usize = 512 << 20;

pub fn write_msg(w: &mut impl Write, tag: u8, payload: &[&[u8]]) -> io::Result<()> {
    let len: usize = payload.iter().map(|p| p.len()).sum::<usize>() + 1;
    if len > MAX_MESSAGE {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, format!("a message of {len} bytes")));
    }
    w.write_all(&(len as u32).to_le_bytes())?;
    w.write_all(&[tag])?;
    for p in payload {
        w.write_all(p)?;
    }
    w.flush()
}

/// One message: its tag and payload, read into `buf` (kept from message to message).
pub fn read_msg(r: &mut impl Read, buf: &mut Vec<u8>) -> io::Result<u8> {
    let mut len = [0u8; 4];
    r.read_exact(&mut len)?;
    let len = u32::from_le_bytes(len) as usize;
    if len == 0 || len > MAX_MESSAGE {
        return Err(io::Error::new(io::ErrorKind::InvalidData, format!("a message of {len} bytes")));
    }
    let mut tag = [0u8; 1];
    r.read_exact(&mut tag)?;
    buf.resize(len - 1, 0);
    r.read_exact(buf)?;
    Ok(tag[0])
}

pub fn write_json(w: &mut impl Write, v: &Value) -> io::Result<()> {
    write_msg(w, JSON, &[v.to_string().as_bytes()])
}

pub fn write_frame(w: &mut impl Write, header: &Value, planes: &[u8]) -> io::Result<()> {
    let h = header.to_string();
    write_msg(w, FRAME, &[&(h.len() as u32).to_le_bytes(), h.as_bytes(), planes])
}

/// A frame message's payload split: its header, and the offset its planes start at.
pub fn split_frame(payload: &[u8]) -> io::Result<(Value, usize)> {
    let bad = |why: &str| io::Error::new(io::ErrorKind::InvalidData, format!("a frame message {why}"));
    let n = u32::from_le_bytes(payload.get(..4).ok_or_else(|| bad("too short"))?.try_into().unwrap()) as usize;
    let h = payload.get(4..4 + n).ok_or_else(|| bad("shorter than its header"))?;
    let v = serde_json::from_slice(h).map_err(|e| bad(&format!("with a header that isn't JSON: {e}")))?;
    Ok((v, 4 + n))
}

/// A file the helper has open.
#[derive(Clone, Debug, PartialEq)]
pub struct Opened {
    pub file: u64,
    pub frames: i64,
    pub rate: (i64, i64),
    pub width: u32,
    pub height: u32,
    /// The pixel format its frames come in, in FFmpeg's terms.
    pub format: String,
    /// The longest run from a keyframe to the next, in frames.
    pub gop: i64,
}

/// What a frame came as.
#[derive(Clone, Debug, PartialEq)]
pub struct Frame {
    pub n: i64,
    pub width: u32,
    pub height: u32,
    pub format: String,
}

enum Answer {
    Json(Value),
    Frame(Value, Vec<u8>),
    Gone(String),
}

/// A running helper, asked from any thread: each request waits for its own reply.
pub struct Helper {
    /// None for one served in this process (the fake, for checks).
    child: Option<Mutex<Child>>,
    out: Mutex<BufWriter<Box<dyn Write + Send>>>,
    waiting: Arc<Mutex<Waiting>>,
    next: AtomicU64,
    /// What it said of itself at hello.
    pub about: Value,
}

#[derive(Default)]
struct Waiting {
    replies: HashMap<u64, Sender<Answer>>,
    /// Why it is gone, once it is.
    gone: Option<String>,
}

const OPEN_WAIT: Duration = Duration::from_secs(300);
const FRAME_WAIT: Duration = Duration::from_secs(30);
const HELLO_WAIT: Duration = Duration::from_secs(10);

impl Helper {
    /// Start `program` and greet it; refused if it speaks another protocol.
    pub fn start(program: &Path, client: &str) -> Result<Helper> {
        let mut child = Command::new(program)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .with_context(|| format!("starting {}", program.display()))?;
        let stdin: ChildStdin = child.stdin.take().unwrap();
        let stdout = child.stdout.take().unwrap();
        Helper::over(Box::new(stdin), stdout, client, Some(child))
    }

    /// Greet a helper that reads `out` and answers on `inp`.
    fn over(out: Box<dyn Write + Send>, inp: impl Read + Send + 'static, client: &str, child: Option<Child>) -> Result<Helper> {
        let waiting = Arc::new(Mutex::new(Waiting::default()));
        let w = waiting.clone();
        std::thread::Builder::new().name("lghelper-replies".into()).spawn(move || replies(BufReader::with_capacity(1 << 20, inp), w))?;
        let mut h = Helper { child: child.map(Mutex::new), out: Mutex::new(BufWriter::new(out)), waiting, next: AtomicU64::new(1), about: Value::Null };
        let about = h.ask(json!({"op": "hello", "protocol": PROTOCOL, "client": client}), HELLO_WAIT)?;
        if about["protocol"].as_u64() != Some(PROTOCOL) {
            bail!("the helper speaks protocol {}, and this needs {PROTOCOL}", about["protocol"]);
        }
        h.about = about;
        Ok(h)
    }

    fn send(&self, mut req: Value) -> Result<(u64, std::sync::mpsc::Receiver<Answer>)> {
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        req["id"] = json!(id);
        let (tx, rx) = channel();
        {
            let mut w = self.waiting.lock().unwrap();
            if let Some(why) = &w.gone {
                bail!("the helper is gone: {why}");
            }
            w.replies.insert(id, tx);
        }
        if let Err(e) = write_json(&mut *self.out.lock().unwrap(), &req) {
            let mut w = self.waiting.lock().unwrap();
            w.replies.remove(&id);
            // A message too big is refused before a byte is written: the helper is there.
            if e.kind() == io::ErrorKind::InvalidInput {
                bail!("writing to the helper: {e}");
            }
            // Any other: its end of the pipe is closed (a broken pipe; on Windows "the pipe
            // is being closed"), or the message went part way. Gone, as the reader says when
            // it reads its end, which may come after this.
            let why = w.gone.get_or_insert_with(|| format!("writing to it: {e}")).clone();
            bail!("the helper is gone: {why}");
        }
        Ok((id, rx))
    }

    fn wait(&self, id: u64, rx: std::sync::mpsc::Receiver<Answer>, wait: Duration) -> Result<Answer> {
        match rx.recv_timeout(wait) {
            Ok(Answer::Gone(why)) => bail!("the helper is gone: {why}"),
            Ok(a) => Ok(a),
            Err(_) => {
                self.waiting.lock().unwrap().replies.remove(&id);
                bail!("the helper didn't answer in {} s", wait.as_secs())
            }
        }
    }

    fn ask(&self, req: Value, wait: Duration) -> Result<Value> {
        let (id, rx) = self.send(req)?;
        match self.wait(id, rx, wait)? {
            Answer::Json(v) if v["ok"].as_bool() == Some(true) => Ok(v),
            Answer::Json(v) => Err(anyhow!("{}", v["error"].as_str().unwrap_or("the helper refused, saying nothing"))),
            Answer::Frame(..) => bail!("the helper sent a frame for a request that wasn't one"),
            Answer::Gone(_) => unreachable!(),
        }
    }

    /// Open `path`, its frames wanted in `format` (FFmpeg's name), counted by `index`.
    pub fn open(&self, path: &Path, index: Option<&Path>, format: Option<&str>) -> Result<Opened> {
        let v = self.ask(json!({"op": "open", "path": path, "index": index, "format": format}), OPEN_WAIT)?;
        let u = |k: &str| v[k].as_u64().ok_or_else(|| anyhow!("the helper's open has no {k}"));
        Ok(Opened {
            file: u("file")?,
            frames: u("frames")? as i64,
            rate: (v["rate"][0].as_i64().unwrap_or(0), v["rate"][1].as_i64().unwrap_or(1)),
            width: u("width")? as u32,
            height: u("height")? as u32,
            format: v["format"].as_str().unwrap_or("").to_string(),
            gop: v["gop"].as_i64().unwrap_or(0),
        })
    }

    /// Frame `n` of `file`, its planes into `out`.
    pub fn frame(&self, file: u64, n: i64, out: &mut Vec<u8>) -> Result<Frame> {
        let (id, rx) = self.send(json!({"op": "frame", "file": file, "n": n}))?;
        match self.wait(id, rx, FRAME_WAIT)? {
            Answer::Frame(h, planes) => {
                *out = planes;
                Ok(Frame {
                    n: h["n"].as_i64().unwrap_or(n),
                    width: h["width"].as_u64().unwrap_or(0) as u32,
                    height: h["height"].as_u64().unwrap_or(0) as u32,
                    format: h["format"].as_str().unwrap_or("").to_string(),
                })
            }
            Answer::Json(v) => Err(anyhow!("frame {n}: {}", v["error"].as_str().unwrap_or("the helper sent no frame"))),
            Answer::Gone(_) => unreachable!(),
        }
    }

    pub fn close(&self, file: u64) -> Result<()> {
        self.ask(json!({"op": "close", "file": file}), HELLO_WAIT).map(|_| ())
    }

    /// Close `file` without waiting for the answer (a clip let go of).
    pub fn close_soon(&self, file: u64) {
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        let _ = write_json(&mut *self.out.lock().unwrap(), &json!({"op": "close", "file": file, "id": id}));
    }

    /// Where a stream's playhead is and how it moves; nothing comes back.
    pub fn hint(&self, file: u64, at: i64, direction: i8, speed: f32) {
        let _ = write_json(&mut *self.out.lock().unwrap(), &json!({"op": "hint", "file": file, "at": at, "direction": direction, "speed": speed}));
    }

    /// Whether the picture is moving; nothing comes back.
    pub fn moving(&self, on: bool) {
        let _ = write_json(&mut *self.out.lock().unwrap(), &json!({"op": "moving", "on": on}));
    }

    /// Whether it is still there to ask.
    pub fn alive(&self) -> bool {
        self.waiting.lock().unwrap().gone.is_none()
    }
}

impl Drop for Helper {
    fn drop(&mut self) {
        let _ = write_json(&mut *self.out.lock().unwrap(), &json!({"op": "quit", "id": 0}));
        let Some(child) = &self.child else { return };
        let mut child = child.lock().unwrap();
        for _ in 0..50 {
            if matches!(child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

fn replies(mut r: impl Read, waiting: Arc<Mutex<Waiting>>) {
    let mut buf = Vec::new();
    let why = loop {
        let tag = match read_msg(&mut r, &mut buf) {
            Ok(t) => t,
            Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => break "it stopped".to_string(),
            Err(e) => break format!("reading from it: {e}"),
        };
        let answer = match tag {
            JSON => match serde_json::from_slice::<Value>(&buf) {
                Ok(v) => Answer::Json(v),
                Err(e) => break format!("it sent a reply that isn't JSON: {e}"),
            },
            FRAME => match split_frame(&buf) {
                Ok((h, at)) => Answer::Frame(h, buf.split_off(at)),
                Err(e) => break e.to_string(),
            },
            t => break format!("it sent a message tagged {t}"),
        };
        let id = match &answer {
            Answer::Json(v) | Answer::Frame(v, _) => v["id"].as_u64(),
            Answer::Gone(_) => None,
        };
        if let Some(tx) = id.and_then(|id| waiting.lock().unwrap().replies.remove(&id)) {
            let _ = tx.send(answer);
        }
    };
    let mut w = waiting.lock().unwrap();
    for (_, tx) in w.replies.drain() {
        let _ = tx.send(Answer::Gone(why.clone()));
    }
    w.gone = Some(why);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn messages_round_trip() {
        let mut wire = Vec::new();
        write_json(&mut wire, &json!({"op": "hello", "id": 1})).unwrap();
        write_frame(&mut wire, &json!({"id": 2, "n": 7}), &[1, 2, 3, 4]).unwrap();
        let mut r = &wire[..];
        let mut buf = Vec::new();
        assert_eq!(read_msg(&mut r, &mut buf).unwrap(), JSON);
        assert_eq!(serde_json::from_slice::<Value>(&buf).unwrap()["op"], "hello");
        assert_eq!(read_msg(&mut r, &mut buf).unwrap(), FRAME);
        let (h, at) = split_frame(&buf).unwrap();
        assert_eq!(h["n"], 7);
        assert_eq!(&buf[at..], &[1, 2, 3, 4]);
        assert_eq!(read_msg(&mut r, &mut buf).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
    }

    #[test]
    fn the_client_asks_the_fake_from_many_threads() {
        let h = Arc::new(fake::start().unwrap());
        assert_eq!(h.about["helper"], "fake");
        let f = h.open(Path::new("fake:64x32:100"), None, None).unwrap();
        assert_eq!((f.frames, f.width, f.height, f.format.as_str()), (100, 64, 32, "yuv422p"));
        let threads: Vec<_> = (0..4)
            .map(|t| {
                let h = h.clone();
                std::thread::spawn(move || {
                    let mut out = Vec::new();
                    for n in (t..100).step_by(4) {
                        let got = h.frame(f.file, n, &mut out).unwrap();
                        assert_eq!(got.n, n);
                        assert_eq!(out.len(), 64 * 32 * 2);
                        assert!(out.iter().all(|&b| b == fake::byte(n)), "frame {n} came with another's bytes");
                    }
                })
            })
            .collect();
        threads.into_iter().for_each(|t| t.join().unwrap());
        let e = h.frame(f.file, 100, &mut Vec::new()).unwrap_err();
        assert!(e.to_string().contains("no frame 100"), "{e}");
        assert!(h.open(Path::new("/nowhere/real.mp4"), None, None).is_err());
        h.close(f.file).unwrap();
    }

    #[test]
    fn a_helper_gone_fails_what_waits_and_what_comes() {
        let (to_r, to_w) = io::pipe().unwrap();
        let (from_r, mut from_w) = io::pipe().unwrap();
        // It answers hello, then ends.
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            read_msg(&mut BufReader::new(to_r), &mut buf).unwrap();
            write_json(&mut from_w, &json!({"ok": true, "id": 1, "protocol": PROTOCOL})).unwrap();
        });
        let h = Helper::over(Box::new(to_w), from_r, "check", None).unwrap();
        let e = h.frame(1, 0, &mut Vec::new()).unwrap_err();
        assert!(e.to_string().contains("gone"), "{e}");
        assert!(!h.alive());
    }

    #[test]
    fn a_message_too_big_is_refused() {
        let mut wire = Vec::new();
        wire.extend_from_slice(&((MAX_MESSAGE + 1) as u32).to_le_bytes());
        wire.push(JSON);
        assert_eq!(read_msg(&mut &wire[..], &mut Vec::new()).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }
}

/// A helper that serves made-up frames, for checks of its clients (feature `fake`).
#[cfg(any(test, feature = "fake"))]
pub mod fake {
    use super::*;

    /// The frame `n` of a fake file serves: every byte `n` mod 251.
    pub fn byte(n: i64) -> u8 {
        (n % 251) as u8
    }

    /// The fake helper, served by a thread of this process over a pipe each way.
    pub fn start() -> Result<Helper> {
        let (to_r, to_w) = io::pipe()?;
        let (from_r, from_w) = io::pipe()?;
        std::thread::Builder::new().name("lghelper-fake".into()).spawn(move || {
            let _ = serve(&mut BufReader::new(to_r), &mut BufWriter::new(from_w));
        })?;
        Helper::over(Box::new(to_w), from_r, "check", None)
    }

    fn serve(r: &mut impl Read, w: &mut impl Write) -> io::Result<()> {
        let mut buf = Vec::new();
        let mut files: HashMap<u64, (u32, u32, i64)> = HashMap::new();
        let mut next = 1;
        loop {
            if read_msg(r, &mut buf)? != JSON {
                continue;
            }
            let v: Value = serde_json::from_slice(&buf).map_err(io::Error::other)?;
            let id = v["id"].clone();
            let reply = match v["op"].as_str().unwrap_or("") {
                "hello" => json!({"ok": true, "protocol": PROTOCOL, "helper": "fake", "version": "0", "hardware": []}),
                "open" => {
                    let path = v["path"].as_str().unwrap_or("");
                    let parse = || -> Option<(u32, u32, i64)> {
                        let rest = Path::new(path).file_name()?.to_str()?.strip_prefix("fake:")?;
                        let (size, frames) = rest.split_once(':')?;
                        let (w, h) = size.split_once('x')?;
                        Some((w.parse().ok()?, h.parse().ok()?, frames.parse().ok()?))
                    };
                    match parse() {
                        Some((wd, ht, frames)) => {
                            files.insert(next, (wd, ht, frames));
                            next += 1;
                            json!({"ok": true, "file": next - 1, "frames": frames, "rate": [25, 1], "width": wd, "height": ht, "format": "yuv422p", "gop": 12})
                        }
                        None => json!({"ok": false, "error": format!("{path} isn't a fake file")}),
                    }
                }
                "frame" => {
                    let n = v["n"].as_i64().unwrap_or(-1);
                    match files.get(&v["file"].as_u64().unwrap_or(0)) {
                        Some(&(wd, ht, frames)) if (0..frames).contains(&n) => {
                            let planes = vec![byte(n); wd as usize * ht as usize * 2];
                            write_frame(w, &json!({"ok": true, "id": id, "file": v["file"], "n": n, "width": wd, "height": ht, "format": "yuv422p"}), &planes)?;
                            continue;
                        }
                        _ => json!({"ok": false, "error": format!("no frame {n}")}),
                    }
                }
                "close" => json!({"ok": files.remove(&v["file"].as_u64().unwrap_or(0)).is_some()}),
                "quit" => return Ok(()),
                _ => continue,
            };
            let mut reply = reply;
            reply["id"] = id;
            write_json(w, &reply)?;
        }
    }
}
