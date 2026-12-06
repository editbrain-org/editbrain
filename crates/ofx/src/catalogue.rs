//! The OpenFX plugins on this machine: what a scan found, kept in ofx.json beside the
//! engine's settings (`init`). The standard OpenFX folders are scanned (OFX_PLUGIN_PATH,
//! then the system's), and the user's own; each plugin file is probed by the host in a
//! process of its own, so one that crashes the probe is listed as failed, with why, and
//! skipped. A scan looks only at files new or changed since the last (by modification
//! time) unless told to look again at all of them.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant, UNIX_EPOCH};

use anyhow::{Result, anyhow};
use serde_json::{Value as Json, json};

/// One plugin, as probed.
#[derive(Clone, Debug)]
pub struct Info {
    /// The plugin's own identifier ("net.sf.openfx.GradePlugin"): what an item's effect names.
    pub id: String,
    /// The plugin file (inside its bundle).
    pub path: String,
    pub label: String,
    /// Where the plugin says it belongs in a menu ("Color", "Filter/Blur").
    pub group: String,
    pub version: (u32, u32),
    /// Makes a picture of its own, with no source.
    pub generator: bool,
    /// Whether this host can run it, and why not.
    pub usable: bool,
    pub why: String,
    /// Its settings, as the host describes them (ofxhost's `param_json`).
    pub params: Vec<Json>,
    /// The input that takes a second picture ("B", "Fg"; "" for none): given what lies
    /// under the clip.
    pub second: String,
}

/// What the host says of a plugin, as a number: a catalog kept by another is probed again.
const HOST: u64 = 3;

impl Info {
    pub fn from_json(v: &Json, path: &str) -> Option<Info> {
        let s = |k: &str| v[k].as_str().unwrap_or("").to_string();
        let id = s("id");
        (!id.is_empty()).then(|| Info {
            path: v["path"].as_str().unwrap_or(path).to_string(),
            label: if s("label").is_empty() { id.clone() } else { s("label") },
            group: s("group"),
            version: (v["version"][0].as_u64().unwrap_or(0) as u32, v["version"][1].as_u64().unwrap_or(0) as u32),
            generator: v["generator"].as_bool().unwrap_or(false),
            usable: v["usable"].as_bool().unwrap_or(false),
            why: s("why"),
            params: v["params"].as_array().cloned().unwrap_or_default(),
            second: s("second"),
            id,
        })
    }

    /// As GetOfxPlugins gives it.
    pub fn to_json(&self) -> Json {
        let mut v = self.brief_json();
        v["params"] = Json::Array(self.params.clone());
        v
    }

    /// The same without its settings.
    pub fn brief_json(&self) -> Json {
        json!({"id": self.id, "path": self.path, "label": self.label, "group": self.group, "version": [self.version.0, self.version.1],
            "generator": self.generator, "usable": self.usable, "why": self.why, "second": self.second})
    }

    /// The settings that hold a value, by name: {name: its default}.
    pub fn defaults(&self) -> serde_json::Map<String, Json> {
        self.params.iter().filter(|p| !p["default"].is_null()).filter_map(|p| Some((p["name"].as_str()?.to_string(), p["default"].clone()))).collect()
    }
}

type Got = Result<Vec<Arc<Info>>, String>;

#[derive(Default)]
struct Cat {
    file: PathBuf,
    /// The user's folders, scanned as well as the standard ones.
    folders: Vec<String>,
    /// What each file scanned gave, by its path: (mtime, its plugins or why it failed).
    files: BTreeMap<String, (u64, Got)>,
    scanned: u64,
}

fn cat() -> &'static Mutex<Cat> {
    static C: OnceLock<Mutex<Cat>> = OnceLock::new();
    C.get_or_init(Default::default)
}

/// Read the catalog kept in `folder` (the engine's settings folder): nothing is scanned.
pub fn init(folder: &Path) {
    let mut c = cat().lock().unwrap();
    c.file = folder.join("ofx.json");
    c.files.clear();
    c.folders.clear();
    let Ok(text) = std::fs::read_to_string(&c.file) else { return };
    let Ok(v) = serde_json::from_str::<Json>(&text) else { return };
    c.folders = v["folders"].as_array().map(|a| a.iter().filter_map(|f| f.as_str().map(str::to_owned)).collect()).unwrap_or_default();
    c.scanned = v["scanned"].as_u64().unwrap_or(0);
    for (path, f) in v["files"].as_object().into_iter().flatten() {
        let got: Got = match f["error"].as_str() {
            Some(e) => Err(e.to_string()),
            None => Ok(f["plugins"].as_array().into_iter().flatten().filter_map(|p| Info::from_json(p, path).map(Arc::new)).collect()),
        };
        // A catalog an older host made: every file is looked at again by the next scan.
        let mtime = if v["host"].as_u64() == Some(HOST) { f["mtime"].as_u64().unwrap_or(0) } else { 0 };
        c.files.insert(path.clone(), (mtime, got));
    }
}

fn save(c: &Cat) {
    if c.file.as_os_str().is_empty() {
        return;
    }
    let files: serde_json::Map<String, Json> = c
        .files
        .iter()
        .map(|(path, (mtime, got))| {
            let v = match got {
                Ok(list) => json!({"mtime": mtime, "plugins": list.iter().map(|i| i.to_json()).collect::<Vec<_>>()}),
                Err(e) => json!({"mtime": mtime, "error": e}),
            };
            (path.clone(), v)
        })
        .collect();
    let v = json!({"folders": c.folders, "scanned": c.scanned, "host": HOST, "files": files});
    let part = c.file.with_extension("json.part");
    if std::fs::write(&part, serde_json::to_string_pretty(&v).unwrap_or_default()).is_ok() {
        let _ = std::fs::rename(&part, &c.file);
    }
}

/// Every plugin found, by label; of one identifier in two files, the higher version.
pub fn plugins() -> Vec<Arc<Info>> {
    let c = cat().lock().unwrap();
    let mut by_id: BTreeMap<String, Arc<Info>> = BTreeMap::new();
    for (_, got) in c.files.values() {
        for i in got.iter().flatten() {
            if by_id.get(&i.id).is_none_or(|have| have.version < i.version) {
                by_id.insert(i.id.clone(), i.clone());
            }
        }
    }
    let mut all: Vec<Arc<Info>> = by_id.into_values().collect();
    all.sort_by(|a, b| a.label.to_lowercase().cmp(&b.label.to_lowercase()).then(a.id.cmp(&b.id)));
    all
}

pub fn info(id: &str) -> Option<Arc<Info>> {
    plugins().into_iter().find(|i| i.id == id)
}

/// The files that could not be probed: [{"path", "error"}].
pub fn failed() -> Vec<Json> {
    cat().lock().unwrap().files.iter().filter_map(|(p, (_, got))| got.as_ref().err().map(|e| json!({"path": p, "error": e}))).collect()
}

/// The standard folders on this system, OFX_PLUGIN_PATH's first.
pub fn standard_folders() -> Vec<String> {
    let mut out: Vec<String> = std::env::var_os("OFX_PLUGIN_PATH").map(|v| std::env::split_paths(&v).map(|p| p.to_string_lossy().into_owned()).collect()).unwrap_or_default();
    if cfg!(windows) {
        out.push(format!("{}\\OFX\\Plugins", std::env::var("CommonProgramFiles").unwrap_or_else(|_| "C:\\Program Files\\Common Files".into())));
    } else if cfg!(target_os = "macos") {
        out.push("/Library/OFX/Plugins".into());
    } else {
        out.push("/usr/OFX/Plugins".into());
    }
    out.retain(|f| !f.is_empty());
    out.dedup();
    out
}

/// The folders scanned: [(folder, true if the user's own)].
pub fn folders() -> Vec<(String, bool)> {
    let own = cat().lock().unwrap().folders.clone();
    standard_folders().into_iter().map(|f| (f, false)).chain(own.into_iter().map(|f| (f, true))).collect()
}

/// The user's own folders, replacing those set before.
pub fn set_folders(dirs: &[String]) -> Result<()> {
    for d in dirs {
        anyhow::ensure!(Path::new(d).is_absolute(), "{d} is not a whole path");
    }
    let mut c = cat().lock().unwrap();
    c.folders = dirs.to_vec();
    c.folders.dedup();
    save(&c);
    Ok(())
}

/// The part of a bundle's Contents that holds this system's plugin file.
fn arch_folder() -> &'static str {
    if cfg!(windows) {
        "Win64"
    } else if cfg!(target_os = "macos") {
        "MacOS"
    } else if cfg!(target_arch = "aarch64") {
        "Linux-aarch64"
    } else {
        "Linux-x86-64"
    }
}

/// The plugin files under `folder`: each bundle's (Name.ofx.bundle/Contents/<system>/
/// Name.ofx), and a .ofx file lying by itself. Folders are looked into two deep, as
/// plugin sets keep their bundles in a folder of their own.
fn files_in(folder: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    let Ok(entries) = std::fs::read_dir(folder) else { return };
    for e in entries.flatten() {
        let path = e.path();
        let name = e.file_name().to_string_lossy().into_owned();
        if name.starts_with('.') || name.starts_with('@') {
            continue; // OpenFX's own rule: a name starting with @ is skipped
        }
        if path.is_dir() {
            if let Some(stem) = name.strip_suffix(".ofx.bundle") {
                let file = path.join("Contents").join(arch_folder()).join(format!("{stem}.ofx"));
                if file.is_file() {
                    out.push(file);
                }
            } else if depth > 0 {
                files_in(&path, depth - 1, out);
            }
        } else if name.ends_with(".ofx") {
            out.push(path);
        }
    }
}

/// How long a probe has before its host is stopped.
const PROBE_WAIT: Duration = Duration::from_secs(60);

/// Probe one plugin file in a host of its own: its plugins, or why it failed.
pub fn probe(path: &Path) -> Result<Vec<Json>, String> {
    let mut child = Command::new(crate::host_program())
        .arg("probe")
        .arg(path)
        .current_dir(platform::process::plugin_folder())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("the OpenFX host {} could not start: {e}", crate::host_program().display()))?;
    let mut out = child.stdout.take().unwrap();
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut text = String::new();
        let _ = std::io::Read::read_to_string(&mut out, &mut text);
        let _ = tx.send(text);
    });
    let text = match rx.recv_timeout(PROBE_WAIT) {
        Ok(t) => t,
        Err(_) => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(format!("it did not answer in {} seconds", PROBE_WAIT.as_secs()));
        }
    };
    let status = child.wait().map_err(|e| e.to_string())?;
    let v: Json = serde_json::from_str(text.trim()).map_err(|_| if status.success() { "the host's answer could not be read".to_string() } else { format!("it crashed the probe ({status})") })?;
    if v["ok"] != true {
        return Err(v["error"].as_str().unwrap_or("it could not be probed").to_string());
    }
    Ok(v["plugins"].as_array().cloned().unwrap_or_default())
}

fn mtime(path: &Path) -> u64 {
    std::fs::metadata(path).and_then(|m| m.modified()).ok().and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs())
}

/// Scan the folders: files new or changed since the last scan are probed (`all`: every
/// file), files gone are forgotten. → {"plugins", "usable", "failed", "probed", "seconds"}.
pub fn scan(all: bool) -> Json {
    let started = Instant::now();
    let mut found = Vec::new();
    for (folder, _) in folders() {
        files_in(Path::new(&folder), 2, &mut found);
    }
    found.sort();
    found.dedup();
    let known: BTreeMap<String, u64> = cat().lock().unwrap().files.iter().map(|(p, (m, _))| (p.clone(), *m)).collect();
    let mut probed = 0;
    let mut fresh: Vec<(String, u64, Got)> = Vec::new();
    for file in &found {
        let key = file.to_string_lossy().into_owned();
        let m = mtime(file);
        if !all && known.get(&key) == Some(&m) {
            continue;
        }
        probed += 1;
        let got: Got = probe(file).map(|list| list.iter().filter_map(|p| Info::from_json(p, &key).map(Arc::new)).collect());
        fresh.push((key, m, got));
    }
    let mut c = cat().lock().unwrap();
    let here: std::collections::BTreeSet<String> = found.iter().map(|f| f.to_string_lossy().into_owned()).collect();
    c.files.retain(|p, _| here.contains(p));
    for (key, m, got) in fresh {
        c.files.insert(key, (m, got));
    }
    c.scanned = std::time::SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs());
    save(&c);
    drop(c);
    let list = plugins();
    json!({"plugins": list.len(), "usable": list.iter().filter(|i| i.usable).count(), "failed": failed().len(), "probed": probed, "seconds": started.elapsed().as_secs_f64()})
}

/// When the folders were last scanned (seconds since 1970; 0: never).
pub fn scanned() -> u64 {
    cat().lock().unwrap().scanned
}

/// The plugin an effect names, or why it cannot be used.
pub fn usable(id: &str) -> Result<Arc<Info>> {
    let i = info(id).ok_or_else(|| anyhow!("no OpenFX plugin {id} on this machine"))?;
    anyhow::ensure!(i.usable, "{} cannot be used here: {}", i.label, i.why);
    Ok(i)
}
