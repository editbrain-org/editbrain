//! editbrain-lghelper: serves frames of long-GOP files (H.264, HEVC and the like)
//! uncompressed, so the engine can cut them as it cuts intraframe files: frame N of a file
//! on asking, in the pixel format its copy will have, counted in presentation order. It
//! only serves frames: it never writes a file. The wire is lgproto's, on stdin and stdout;
//! stderr is its log (docs/media-resolution-spec.md, The long-GOP helper).
//!
//! Each open file has a thread of its own with its decoder, so files decode side by side;
//! a file's requests are taken in the order that decodes least: the nearest frame ahead of
//! where its decoder is first, so frames asked out of order by several of the engine's
//! threads at once are still decoded once each, going forward.

use std::collections::HashMap;
use std::ffi::{CStr, CString, c_char, c_int, c_long};
use std::io::{self, BufReader, BufWriter, Stdout};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex};

use anyhow::{Result, bail};
use lgproto::{JSON, read_msg, write_frame, write_json};
use serde_json::{Value, json};

#[repr(C)]
struct LgFile {
    _private: [u8; 0],
}

#[repr(C)]
struct LgInfo {
    frames: i64,
    rate_num: c_int,
    rate_den: c_int,
    width: c_int,
    height: c_int,
    pix_fmt: *const c_char,
    gop: i64,
}

unsafe extern "C" {
    fn lg_open(path: *const c_char, want: *const c_char, info: *mut LgInfo, err: *mut c_char, errlen: c_int) -> *mut LgFile;
    fn lg_close(f: *mut LgFile);
    fn lg_frame(f: *mut LgFile, n: i64, out: *mut u8, outlen: c_long, err: *mut c_char, errlen: c_int) -> c_long;
    fn lg_frame_bytes(f: *const LgFile) -> c_long;
}

/// One file's decoder, used by its own thread only.
struct Decoder(*mut LgFile);

unsafe impl Send for Decoder {}

impl Drop for Decoder {
    fn drop(&mut self) {
        unsafe { lg_close(self.0) }
    }
}

fn err_text(buf: &[c_char]) -> String {
    unsafe { CStr::from_ptr(buf.as_ptr()) }.to_string_lossy().into_owned()
}

impl Decoder {
    fn open(path: &str, want: Option<&str>) -> Result<(Decoder, Value)> {
        let p = CString::new(path)?;
        let w = want.map(CString::new).transpose()?;
        let mut info = LgInfo { frames: 0, rate_num: 0, rate_den: 1, width: 0, height: 0, pix_fmt: std::ptr::null(), gop: 0 };
        let mut err = [0 as c_char; 256];
        let f = unsafe { lg_open(p.as_ptr(), w.as_ref().map_or(std::ptr::null(), |w| w.as_ptr()), &mut info, err.as_mut_ptr(), err.len() as c_int) };
        if f.is_null() {
            bail!("{path}: {}", err_text(&err));
        }
        let format = unsafe { CStr::from_ptr(info.pix_fmt) }.to_string_lossy().into_owned();
        let about = json!({"frames": info.frames, "rate": [info.rate_num, info.rate_den], "width": info.width, "height": info.height, "format": format, "gop": info.gop});
        Ok((Decoder(f), about))
    }

    fn frame(&mut self, n: i64, out: &mut Vec<u8>) -> Result<()> {
        out.resize(unsafe { lg_frame_bytes(self.0) } as usize, 0);
        let mut err = [0 as c_char; 256];
        let got = unsafe { lg_frame(self.0, n, out.as_mut_ptr(), out.len() as c_long, err.as_mut_ptr(), err.len() as c_int) };
        if got < 0 {
            bail!("frame {n}: {}", err_text(&err));
        }
        out.truncate(got as usize);
        Ok(())
    }
}

type Out = Arc<Mutex<BufWriter<Stdout>>>;

fn reply(out: &Out, id: &Value, mut v: Value) {
    v["id"] = id.clone();
    if write_json(&mut *out.lock().unwrap(), &v).is_err() {
        // The client is gone.
        std::process::exit(0);
    }
}

fn refuse(out: &Out, id: &Value, why: impl std::fmt::Display) {
    reply(out, id, json!({"ok": false, "error": why.to_string()}));
}

/// A file's thread: open it, then answer its requests until it is closed.
fn file_thread(file: u64, path: String, want: Option<String>, open_id: Value, rx: Receiver<Value>, out: Out) {
    let (mut dec, mut about) = match Decoder::open(&path, want.as_deref()) {
        Ok(d) => d,
        Err(e) => return refuse(&out, &open_id, format!("{e:#}")),
    };
    let width = about["width"].clone();
    let height = about["height"].clone();
    let format = about["format"].clone();
    about["ok"] = json!(true);
    about["file"] = json!(file);
    reply(&out, &open_id, about);
    let mut waiting: Vec<Value> = Vec::new();
    let mut at = -1i64;
    let mut planes = Vec::new();
    loop {
        if waiting.is_empty() {
            match rx.recv() {
                Ok(r) => waiting.push(r),
                Err(_) => return,
            }
        }
        waiting.extend(rx.try_iter());
        // A close goes when everything asked before it is answered.
        let pick = (0..waiting.len())
            .filter(|&i| waiting[i]["op"] == "frame")
            .min_by_key(|&i| {
                let n = waiting[i]["n"].as_i64().unwrap_or(-1);
                (n <= at, n)
            });
        let Some(i) = pick else {
            for r in waiting.drain(..) {
                reply(&out, &r["id"], json!({"ok": true}));
            }
            return;
        };
        let r = waiting.remove(i);
        let n = r["n"].as_i64().unwrap_or(-1);
        match dec.frame(n, &mut planes) {
            Ok(()) => {
                at = n;
                let head = json!({"ok": true, "id": r["id"], "file": file, "n": n, "width": width, "height": height, "format": format});
                if write_frame(&mut *out.lock().unwrap(), &head, &planes).is_err() {
                    std::process::exit(0);
                }
            }
            Err(e) => {
                at = -1;
                refuse(&out, &r["id"], format!("{e:#}"));
            }
        }
    }
}

fn main() -> Result<()> {
    let out: Out = Arc::new(Mutex::new(BufWriter::with_capacity(1 << 20, io::stdout())));
    let mut inp = BufReader::new(io::stdin().lock());
    let mut files: HashMap<u64, Sender<Value>> = HashMap::new();
    let mut next = 1u64;
    let mut buf = Vec::new();
    loop {
        let tag = match read_msg(&mut inp, &mut buf) {
            Ok(t) => t,
            Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(e) => bail!("reading a request: {e}"),
        };
        if tag != JSON {
            continue;
        }
        let r: Value = match serde_json::from_slice(&buf) {
            Ok(v) => v,
            Err(e) => {
                eprintln!("editbrain-lghelper: a request that isn't JSON: {e}");
                continue;
            }
        };
        let id = r["id"].clone();
        match r["op"].as_str().unwrap_or("") {
            "hello" => reply(&out, &id, json!({"ok": true, "protocol": lgproto::PROTOCOL, "helper": "editbrain-lghelper", "version": env!("CARGO_PKG_VERSION"), "hardware": []})),
            "open" => {
                let Some(path) = r["path"].as_str().map(str::to_string) else {
                    refuse(&out, &id, "open: no path");
                    continue;
                };
                let want = r["format"].as_str().map(str::to_string);
                let (tx, rx) = channel();
                let (file, o) = (next, out.clone());
                next += 1;
                files.insert(file, tx);
                std::thread::Builder::new().name(format!("file {file}")).spawn(move || file_thread(file, path, want, id, rx, o))?;
            }
            op @ ("frame" | "close") => {
                let file = r["file"].as_u64().unwrap_or(0);
                let sent = match files.get(&file) {
                    Some(tx) => tx.send(r.clone()).is_ok(),
                    None => false,
                };
                if !sent {
                    files.remove(&file);
                    refuse(&out, &id, format!("{op}: no file {file} is open"));
                } else if op == "close" {
                    files.remove(&file);
                }
            }
            "quit" => return Ok(()),
            // Hints are for a helper that decodes ahead; this one decodes on asking.
            "hint" | "moving" => {}
            op => refuse(&out, &id, format!("no such request: {op}")),
        }
    }
}
