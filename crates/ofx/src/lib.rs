//! OpenFX picture effects (docs/ofx.md). A plugin runs in a process of its own
//! (editbrain-ofxhost, crates/ofxhost), so one that crashes or hangs takes only itself
//! down; the engine never loads a plugin's code.
//!
//! - **The catalog** (`catalogue`): what a scan of the standard OpenFX folders (and the
//!   user's) found, each plugin file probed by the host in a process of its own, kept
//!   in ofx.json beside the engine's settings.
//! - **A session** (`Session`): one plugin loaded in its host for pictures of one size,
//!   asked for a frame at a time.

pub mod catalogue;

use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::OnceLock;
use std::sync::mpsc::{Receiver, channel};
use std::time::Duration;

use anyhow::{Result, anyhow, bail};
use serde_json::{Value as Json, json};

pub use catalogue::Info;

static HOST: OnceLock<PathBuf> = OnceLock::new();

/// Where the host program is: said once (the engine's own folder), else beside this
/// program.
pub fn set_host_program(path: PathBuf) {
    let _ = HOST.set(path);
}

pub fn host_program() -> PathBuf {
    if let Some(p) = HOST.get() {
        return p.clone();
    }
    let name = if cfg!(windows) { "editbrain-ofxhost.exe" } else { "editbrain-ofxhost" };
    std::env::current_exe().ok().and_then(|e| e.parent().map(|d| d.join(name))).unwrap_or_else(|| PathBuf::from(name))
}

/// How long a plugin has to answer before it is taken to have hung: to load, and to
/// render a frame.
pub const LOAD_WAIT: Duration = Duration::from_secs(60);
pub const RENDER_WAIT: Duration = Duration::from_secs(120);

fn send(w: &mut impl Write, tag: u8, body: &[u8]) -> std::io::Result<()> {
    w.write_all(&[tag])?;
    w.write_all(&(body.len() as u64).to_le_bytes())?;
    w.write_all(body)?;
    w.flush()
}

fn recv(r: &mut impl Read) -> std::io::Result<(u8, Vec<u8>)> {
    let mut head = [0u8; 9];
    r.read_exact(&mut head)?;
    let mut body = vec![0u8; u64::from_le_bytes(head[1..].try_into().unwrap()) as usize];
    r.read_exact(&mut body)?;
    Ok((head[0], body))
}

/// One plugin in its host process, for pictures of one size.
pub struct Session {
    child: Child,
    to: ChildStdin,
    from: Receiver<(u8, Vec<u8>)>,
    pub width: usize,
    pub height: usize,
    /// The plugin as loaded (catalogue::Info's JSON).
    pub info: Json,
}

impl Session {
    /// Start a host and load plugin `id` of the file at `path` for pictures `width` by
    /// `height` at `rate` frames a second, of an item `frames` long.
    pub fn start(path: &Path, id: &str, width: usize, height: usize, rate: f64, frames: f64) -> Result<Session> {
        let mut child = Command::new(host_program())
            .current_dir(platform::process::plugin_folder())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| anyhow!("the OpenFX host {} could not start: {e}", host_program().display()))?;
        let to = child.stdin.take().unwrap();
        let mut out = child.stdout.take().unwrap();
        // Its answers read on a thread, so one that never comes is waited for only so long.
        let (tx, from) = channel();
        std::thread::Builder::new().name("ofx-host".into()).spawn(move || {
            while let Ok(m) = recv(&mut out) {
                if tx.send(m).is_err() {
                    break;
                }
            }
        })?;
        let mut s = Session { child, to, from, width, height, info: Json::Null };
        let r = s.ask(&json!({"op": "load", "path": path, "id": id, "width": width, "height": height, "rate": rate, "frames": frames}), &[], LOAD_WAIT)?;
        s.info = r["info"].clone();
        Ok(s)
    }

    fn ask(&mut self, req: &Json, pictures: &[&[f32]], wait: Duration) -> Result<Json> {
        let gone = |e: std::io::Error| anyhow!("the plugin's host stopped: {e}");
        send(&mut self.to, b'J', req.to_string().as_bytes()).map_err(gone)?;
        for px in pictures {
            let mut bytes = Vec::with_capacity(px.len() * 4);
            for v in px.iter() {
                bytes.extend_from_slice(&v.to_le_bytes());
            }
            send(&mut self.to, b'F', &bytes).map_err(gone)?;
        }
        let (tag, body) = self.answer(wait)?;
        anyhow::ensure!(tag == b'J', "the plugin's host answered out of turn");
        let r: Json = serde_json::from_slice(&body)?;
        if r["ok"] != true {
            bail!("{}", r["error"].as_str().unwrap_or("the plugin failed"));
        }
        Ok(r)
    }

    fn answer(&mut self, wait: Duration) -> Result<(u8, Vec<u8>)> {
        match self.from.recv_timeout(wait) {
            Ok(m) => Ok(m),
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => {
                let _ = self.child.kill();
                bail!("the plugin did not answer in {} seconds: stopped", wait.as_secs())
            }
            Err(_) => {
                let how = self.child.wait().map(|s| s.to_string()).unwrap_or_default();
                bail!("the plugin crashed ({how})")
            }
        }
    }

    /// The frame at `time` (frames from the item's start) with the settings `values`
    /// ({name: value}), from `source` (RGBA float, premultiplied, rows from the top;
    /// none for a generator): the picture the same way. `under` is the second picture,
    /// for a plugin that takes one (`second`).
    pub fn render(&mut self, time: f64, values: &serde_json::Map<String, Json>, source: Option<&[f32]>, under: Option<&[f32]>) -> Result<Vec<f32>> {
        for s in source.iter().chain(under.iter()) {
            anyhow::ensure!(s.len() == self.width * self.height * 4, "a picture of {} values for {} by {}", s.len(), self.width, self.height);
        }
        let under = under.filter(|_| self.second());
        let pictures: Vec<&[f32]> = source.into_iter().chain(under).collect();
        self.ask(&json!({"op": "render", "time": time, "values": values, "source": source.is_some(), "under": under.is_some()}), &pictures, RENDER_WAIT)?;
        let (tag, body) = self.answer(RENDER_WAIT)?;
        anyhow::ensure!(tag == b'F' && body.len() == self.width * self.height * 16, "the plugin's host sent no picture");
        Ok(body.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect())
    }

    /// Whether the plugin takes a second picture.
    pub fn second(&self) -> bool {
        self.info["second"].as_str().is_some_and(|s| !s.is_empty())
    }

    /// Whether its host is still running.
    pub fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = send(&mut self.to, b'J', br#"{"op":"quit"}"#);
        // A moment to end by itself (a plugin's unload), then it is stopped.
        for _ in 0..20 {
            if !matches!(self.child.try_wait(), Ok(None)) {
                return;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
