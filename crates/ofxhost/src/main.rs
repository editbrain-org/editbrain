//! editbrain-ofxhost: one OpenFX picture effect in a process of its own, so a plugin
//! that crashes or hangs takes only itself down (docs/ofx.md). The engine never loads a
//! plugin's code.
//!
//! It is spoken to on its standard input and answers on its standard output, in
//! messages of a tag byte, a little-endian u64 length and that many bytes: `J` a JSON
//! request or its reply, `F` a picture (RGBA, 32-bit float, premultiplied, rows from
//! the top). What a plugin prints goes to standard error.
//!
//! Requests ("op"):
//! - `probe` {path}: every picture effect in the file, described: → {plugins: [...]},
//!   each as `host::Plugin::info` says, one that cannot be described with "error".
//! - `load` {path, id, width, height, rate, frames}: an instance of one, for pictures
//!   of that size → {info}.
//! - `render` {time, values, source}: the frame at `time` with the settings `values`
//!   ({name: value}); `source` true if a picture follows (`F`) → {ok} and the picture.
//! - `quit`.
//!
//! Every reply has "ok", and "error" when it is false; "said" holds what the plugin
//! said meanwhile. `editbrain-ofxhost probe <file>` prints a probe's reply and ends.

mod host;

use std::io::{Read, Write};
use std::path::Path;

use anyhow::{Result, anyhow, bail};
use serde_json::{Value as Json, json};

fn read(r: &mut impl Read) -> Result<Option<(u8, Vec<u8>)>> {
    let mut head = [0u8; 9];
    match r.read_exact(&mut head) {
        Ok(()) => {}
        Err(e) if e.kind() == std::io::ErrorKind::UnexpectedEof => return Ok(None),
        Err(e) => return Err(e.into()),
    }
    let len = u64::from_le_bytes(head[1..].try_into().unwrap()) as usize;
    anyhow::ensure!(len <= 4 << 30, "a message of {len} bytes");  // not text
    let mut body = vec![0u8; len];
    r.read_exact(&mut body)?;
    Ok(Some((head[0], body)))
}

fn write(w: &mut impl Write, tag: u8, body: &[u8]) -> Result<()> {
    w.write_all(&[tag])?;
    w.write_all(&(body.len() as u64).to_le_bytes())?;
    w.write_all(body)?;
    Ok(w.flush()?)
}

fn probe(path: &Path) -> Json {
    let list = match host::list(path) {
        Ok(l) => l,
        Err(e) => return json!({"ok": false, "error": format!("{e:#}")}),
    };
    // Each identifier once, its highest version.
    let mut ids: Vec<String> = list.iter().map(|p| p.0.clone()).collect();
    ids.sort();
    ids.dedup();
    let plugins: Vec<Json> = ids
        .iter()
        .map(|id| match host::Plugin::load(path, id).and_then(|mut p| p.describe().map(|_| p)) {
            Ok(p) => p.info(),
            Err(e) => json!({"id": id, "usable": false, "why": format!("{e:#}"), "error": format!("{e:#}")}),
        })
        .collect();
    json!({"ok": true, "plugins": plugins})
}

fn serve(mut input: impl Read, mut output: impl Write) -> Result<()> {
    let mut plugin: Option<host::Plugin> = None;
    while let Some((tag, body)) = read(&mut input)? {
        anyhow::ensure!(tag == b'J', "a request is JSON, not {tag:?}", tag = tag as char);  // not text
        let req: Json = serde_json::from_slice(&body)?;
        let mut picture: Option<Vec<f32>> = None;
        let answer = (|| -> Result<Json> {
            match req["op"].as_str().unwrap_or("") {
                "probe" => Ok(probe(Path::new(req["path"].as_str().ok_or_else(|| anyhow!("probe needs a path"))?))),  // not text
                "load" => {
                    plugin = None;
                    let path = Path::new(req["path"].as_str().ok_or_else(|| anyhow!("load needs a path"))?);  // not text
                    let mut p = host::Plugin::load(path, req["id"].as_str().unwrap_or(""))?;
                    let (w, h) = (req["width"].as_u64().unwrap_or(0) as usize, req["height"].as_u64().unwrap_or(0) as usize);
                    anyhow::ensure!(w > 0 && h > 0 && w <= 16384 && h <= 16384, "pictures of {w} by {h}");  // not text
                    p.instantiate(w, h, req["rate"].as_f64().unwrap_or(24.0), req["frames"].as_f64().unwrap_or(1.0).max(1.0))?;
                    let info = p.info();
                    plugin = Some(p);
                    Ok(json!({"ok": true, "info": info}))
                }
                "render" => {
                    let source = if req["source"].as_bool().unwrap_or(false) {
                        let Some((b'F', bytes)) = read(&mut input)? else { bail!("the source picture did not follow") };  // not text
                        Some(bytes.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect::<Vec<f32>>())
                    } else {
                        None
                    };
                    let under = if req["under"].as_bool().unwrap_or(false) {
                        let Some((b'F', bytes)) = read(&mut input)? else { bail!("the second picture did not follow") };  // not text
                        Some(bytes.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect::<Vec<f32>>())
                    } else {
                        None
                    };
                    let p = plugin.as_mut().ok_or_else(|| anyhow!("no plugin is loaded"))?;  // not text
                    if let Some(values) = req["values"].as_object() {
                        p.set(values)?;
                    }
                    picture = Some(p.render(req["time"].as_f64().unwrap_or(0.0), source.as_deref(), under.as_deref())?);
                    Ok(json!({"ok": true}))
                }
                "quit" => Ok(json!({"ok": true, "quit": true})),
                other => bail!("no op {other:?}"),  // not text
            }
        })();
        let mut reply = answer.unwrap_or_else(|e| json!({"ok": false, "error": format!("{e:#}")}));
        reply["said"] = json!(std::mem::take(&mut *host::SAID.lock().unwrap()));
        write(&mut output, b'J', reply.to_string().as_bytes())?;
        if let Some(px) = picture {
            let mut bytes = Vec::with_capacity(px.len() * 4);
            for v in &px {
                bytes.extend_from_slice(&v.to_le_bytes());
            }
            write(&mut output, b'F', &bytes)?;
        }
        if reply["quit"] == true {
            break;
        }
    }
    Ok(())
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    // The answers go where standard output went; whatever a plugin prints there goes
    // to standard error instead, so it cannot break a reply.
    #[cfg(unix)]
    let output = {
        use std::os::fd::{AsFd, AsRawFd};
        let out = std::io::stdout().as_fd().try_clone_to_owned().expect("standard output");
        unsafe { libc::dup2(2, 1) };
        let _ = out.as_raw_fd();
        std::fs::File::from(out)
    };
    #[cfg(not(unix))]
    let output = std::io::stdout();
    let mut output = output;
    if args.len() == 3 && args[1] == "probe" {
        let reply = probe(Path::new(&args[2]));
        let _ = writeln!(output, "{reply}");
        std::process::exit(if reply["ok"] == true { 0 } else { 1 });
    }
    if let Err(e) = serve(std::io::stdin().lock(), output) {
        eprintln!("editbrain-ofxhost: {e:#}");
        std::process::exit(1);
    }
}
