//! The plugins on this machine: what a scan found, kept in plugins.json beside the
//! engine's settings (`init`). The standard folders for each format are scanned, and the
//! user's own; each plugin file (a CLAP file, an LV2 or VST3 bundle) is probed by the
//! plugin host in a process of its own, so one that crashes the probe is listed as
//! failed, with why, and skipped. A scan looks only at files new or changed since the
//! last (by modification time) unless told to look again at all of them.

use text::tx;
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant, UNIX_EPOCH};

use anyhow::{Result, anyhow};
use serde_json::{Value as Json, json};

/// One setting of a plugin, as probed.
#[derive(Clone, Debug)]
pub struct Param {
    /// Its key in editbrain: "p<id>" for CLAP and VST3 (the plugin's number for it), the
    /// port's symbol for LV2.
    pub id: String,
    pub name: String,
    pub min: f64,
    pub max: f64,
    pub default: f64,
    pub stepped: bool,
    /// What the plugin shows after a value ("dB", "Hz"), empty when nothing.
    pub unit: String,
    /// The names of a stepped setting's values, when it has a few.
    pub choices: Vec<String>,
}

/// One plugin, as probed.
#[derive(Clone, Debug)]
pub struct Info {
    /// The insert kind: "plugin:<format>:<id>".
    pub kind: String,
    pub format: String,
    /// The file or bundle it is in.
    pub path: String,
    pub id: String,
    pub name: String,
    pub vendor: String,
    pub version: String,
    /// One of audio-dsp's categories (filter, dynamics, time, ...), from what the plugin
    /// says it is.
    pub category: String,
    /// Its main input's and output's channels.
    pub inputs: usize,
    pub outputs: usize,
    pub params: Vec<Param>,
    pub latency: usize,
    /// Whether it has a window of its own.
    pub gui: bool,
}

impl Info {
    pub fn from_json(v: &Json) -> Option<Info> {
        let s = |k: &str| v[k].as_str().unwrap_or("").to_string();
        let params = v["params"]
            .as_array()?
            .iter()
            .map(|p| Param {
                id: p["id"].as_str().unwrap_or("").to_string(),
                name: p["name"].as_str().unwrap_or("").to_string(),
                min: p["min"].as_f64().unwrap_or(0.0),
                max: p["max"].as_f64().unwrap_or(1.0),
                default: p["default"].as_f64().unwrap_or(0.0),
                stepped: p["stepped"].as_bool().unwrap_or(false),
                unit: p["unit"].as_str().unwrap_or("").to_string(),
                choices: p["choices"].as_array().map(|a| a.iter().filter_map(|c| c.as_str().map(str::to_owned)).collect()).unwrap_or_default(),
            })
            .collect();
        let format = s("format");
        let id = s("id");
        Some(Info {
            kind: format!("{}{format}:{id}", crate::PREFIX),
            format,
            path: s("path"),
            id,
            name: s("name"),
            vendor: s("vendor"),
            version: s("version"),
            category: s("category"),
            inputs: v["inputs"].as_u64().unwrap_or(0) as usize,
            outputs: v["outputs"].as_u64().unwrap_or(0) as usize,
            params,
            latency: v["latency"].as_u64().unwrap_or(0) as usize,
            gui: v["gui"].as_bool().unwrap_or(false),
        })
    }

    /// As GetEffectKinds and GetPlugins give it.
    pub fn to_json(&self) -> Json {
        let mut v = self.brief_json();
        v["params"] = Json::Array(
            self.params
                .iter()
                .map(|p| {
                    json!({
                        "id": p.id, "name": p.name, "min": p.min, "max": p.max, "default": p.default,
                        "stepped": p.stepped, "unit": p.unit, "choices": p.choices,
                    })
                })
                .collect(),
        );
        v
    }

    /// The same without its settings (GetPlugins brief).
    pub fn brief_json(&self) -> Json {
        json!({
            "kind": self.kind, "format": self.format, "path": self.path, "id": self.id, "name": self.name,
            "vendor": self.vendor, "version": self.version, "category": self.category,
            "inputs": self.inputs, "outputs": self.outputs, "latency": self.latency, "gui": self.gui,
        })
    }
}

/// The formats, in the order they are built and listed.
pub const FORMATS: [&str; 3] = ["clap", "lv2", "vst3"];

/// The formats the plugin host can load so far: only these are scanned.
pub const HOSTED: [&str; 3] = ["clap", "lv2", "vst3"];

/// What one file scanned gave: its plugins, or why it failed.
type Got = Result<Vec<Arc<Info>>, String>;

struct Cat {
    file: PathBuf,
    /// The user's folders, scanned as well as the standard ones: (format, folder).
    folders: Vec<(String, String)>,
    /// What each file scanned gave, by its path: (format, mtime, its plugins or why it
    /// failed). Kept as read once, never as JSON: a few hundred plugins hold about 100,000
    /// settings, and JSON values of them took ten times the memory.
    files: BTreeMap<String, (String, u64, Got)>,
    scanned: u64,
    /// Every plugin in name order, and by kind: made again when files change, shared, never
    /// copied (an insert's plugin is looked up each time what plays is built).
    all: Arc<Vec<Arc<Info>>>,
    by_kind: HashMap<String, Arc<Info>>,
}

impl Cat {
    fn files_changed(&mut self) {
        let mut all: Vec<Arc<Info>> = self.files.values().filter_map(|(_, _, g)| g.as_ref().ok()).flatten().cloned().collect();
        all.sort_by(|a, b| a.name.to_lowercase().cmp(&b.name.to_lowercase()).then(a.format.cmp(&b.format)));
        self.by_kind = all.iter().map(|i| (i.kind.clone(), i.clone())).collect();
        self.all = Arc::new(all);
    }
}

/// Plugins as a probe gives them (JSON), read once.
fn infos(v: &[Json]) -> Vec<Arc<Info>> {
    v.iter().filter_map(Info::from_json).map(Arc::new).collect()
}

/// Memory let go of given back to the system: a scan or a load frees a great many small
/// pieces, which the allocator otherwise keeps.
fn give_back() {
    platform::process::trim_heap();
}

static CAT: Mutex<Option<Cat>> = Mutex::new(None);
static FOLDER: OnceLock<PathBuf> = OnceLock::new();

/// Where the catalog is kept (a folder: plugins.json goes in it); read at once.
pub fn init(folder: &Path) {
    let _ = FOLDER.set(folder.to_path_buf());
    let mut c = CAT.lock().unwrap_or_else(|e| e.into_inner());
    *c = Some(load(&folder.join("plugins.json")));
}

fn load(file: &Path) -> Cat {
    let mut cat = Cat { file: file.to_path_buf(), folders: Vec::new(), files: BTreeMap::new(), scanned: 0, all: Arc::new(Vec::new()), by_kind: HashMap::new() };
    let Some(v) = std::fs::read(file).ok().and_then(|b| serde_json::from_slice::<Json>(&b).ok()) else { return cat };
    cat.scanned = v["scanned"].as_u64().unwrap_or(0);
    for f in v["folders"].as_array().into_iter().flatten() {
        if let (Some(fmt), Some(dir)) = (f["format"].as_str(), f["folder"].as_str()) {
            cat.folders.push((fmt.to_string(), dir.to_string()));
        }
    }
    for f in v["files"].as_array().into_iter().flatten() {
        let (Some(path), Some(fmt)) = (f["path"].as_str(), f["format"].as_str()) else { continue };
        let got = match f["error"].as_str() {
            Some(e) => Err(e.to_string()),
            None => Ok(infos(f["plugins"].as_array().map_or(&[], |a| a.as_slice()))),
        };
        cat.files.insert(path.to_string(), (fmt.to_string(), f["mtime"].as_u64().unwrap_or(0), got));
    }
    drop(v);
    cat.files_changed();
    give_back();
    cat
}

/// Written a file at a time (never the whole catalog as JSON at once), compact.
fn save(c: &Cat) {
    use std::io::Write;
    if let Some(d) = c.file.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let tmp = c.file.with_extension("json.new");
    let write = || -> std::io::Result<()> {
        let mut w = std::io::BufWriter::new(std::fs::File::create(&tmp)?);
        let folders: Vec<Json> = c.folders.iter().map(|(f, d)| json!({"format": f, "folder": d})).collect();
        write!(w, "{{\"scanned\":{},\"folders\":{},\"files\":[", c.scanned, Json::Array(folders))?;
        for (n, (path, (fmt, mtime, got))) in c.files.iter().enumerate() {
            let one = match got {
                Ok(p) => json!({"path": path, "format": fmt, "mtime": mtime, "plugins": p.iter().map(|i| i.to_json()).collect::<Vec<_>>()}),
                Err(e) => json!({"path": path, "format": fmt, "mtime": mtime, "error": e}),
            };
            if n > 0 {
                w.write_all(b",")?;
            }
            serde_json::to_writer(&mut w, &one)?;
        }
        w.write_all(b"]}\n")?;
        w.into_inner().map_err(|e| e.into_error())?.sync_all()
    };
    if write().is_ok() {
        let _ = std::fs::rename(&tmp, &c.file);
    }
}

fn with<T>(f: impl FnOnce(&mut Cat) -> T) -> T {
    let mut c = CAT.lock().unwrap_or_else(|e| e.into_inner());
    let c = c.get_or_insert_with(|| load(&FOLDER.get().cloned().unwrap_or_default().join("plugins.json")));
    f(c)
}

/// Every plugin the catalog has, in name order.
pub fn plugins() -> Arc<Vec<Arc<Info>>> {
    with(|c| c.all.clone())
}

/// The plugin of insert kind `kind`, if this machine has it.
pub fn info(kind: &str) -> Option<Arc<Info>> {
    with(|c| c.by_kind.get(kind).cloned())
}

/// A plugin's name for a kind that may not be on this machine: its id's last part.
pub fn name_of(kind: &str) -> String {
    if let Some(i) = info(kind) {
        return i.name.clone();
    }
    let rest = kind.strip_prefix(crate::PREFIX).unwrap_or(kind);
    let (fmt, id) = rest.split_once(':').unwrap_or(("", rest));
    let short = id.rsplit(['/', '#', '.']).find(|s| !s.is_empty()).unwrap_or(id);
    format!("{short} ({})", fmt.to_uppercase())
}

/// The files that failed their scan: [{format, path, error}].
pub fn failed() -> Vec<Json> {
    with(|c| c.files.iter().filter_map(|(p, (f, _, g))| g.as_ref().err().map(|e| json!({"format": f, "path": p, "error": e}))).collect())
}

/// The folders scanned for `format`: the standard ones, the format's environment
/// variable's, and the user's.
pub fn folders(format: &str) -> Vec<(String, bool)> {
    // Windows: each format's folder under Common Files (%CommonProgramFiles%), and the
    // user's under %LOCALAPPDATA%\Programs\Common, as the formats say.
    #[cfg(windows)]
    let (std_dirs, var): (Vec<String>, &str) = {
        let common = std::env::var("CommonProgramFiles").unwrap_or_else(|_| r"C:\Program Files\Common Files".into());
        let local = platform::paths::data_home().join(r"Programs\Common").display().to_string();
        match format {
            "clap" => (vec![format!(r"{common}\CLAP"), format!(r"{local}\CLAP")], "CLAP_PATH"),
            "lv2" => (vec![format!(r"{common}\LV2"), format!(r"{local}\LV2")], "LV2_PATH"),
            _ => (vec![format!(r"{common}\VST3"), format!(r"{local}\VST3")], "VST3_PATH"),
        }
    };
    #[cfg(not(windows))]
    let (std_dirs, var): (Vec<String>, &str) = {
        let home = platform::paths::home().display().to_string();
        let dirs: (&[&str], &str) = match format {
            "clap" => (&["~/.clap", "/usr/lib/clap", "/usr/local/lib/clap"], "CLAP_PATH"),
            "lv2" => (&["~/.lv2", "/usr/lib/lv2", "/usr/local/lib/lv2"], "LV2_PATH"),
            _ => (&["~/.vst3", "/usr/lib/vst3", "/usr/local/lib/vst3"], "VST3_PATH"),
        };
        (dirs.0.iter().map(|d| d.replacen('~', &home, 1)).collect(), dirs.1)
    };
    let mut out: Vec<(String, bool)> = std_dirs.into_iter().map(|d| (d, true)).collect();
    if let Some(v) = std::env::var_os(var) {
        // Split as PATH is (; on Windows).
        out.extend(std::env::split_paths(&v).filter(|p| !p.as_os_str().is_empty()).map(|p| (p.display().to_string(), true)));
    }
    with(|c| out.extend(c.folders.iter().filter(|(f, _)| f == format).map(|(_, d)| (d.clone(), false))));
    out.dedup_by(|a, b| a.0 == b.0);
    out
}

/// SetPluginFolders: the user's own folders for `format` (the standard ones are always
/// scanned).
pub fn set_folders(format: &str, dirs: &[String]) -> Result<()> {
    if !FORMATS.contains(&format) {
        return Err(anyhow!(tx!("a plugin format is clap, lv2 or vst3, not {format:?}")));
    }
    with(|c| {
        c.folders.retain(|(f, _)| f != format);
        c.folders.extend(dirs.iter().filter(|d| !d.trim().is_empty()).map(|d| (format.to_string(), d.trim().to_string())));
        save(c);
    });
    Ok(())
}

fn mtime(p: &Path) -> u64 {
    let m = |p: &Path| std::fs::metadata(p).and_then(|m| m.modified()).ok().and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs());
    // A bundle changes when what is in it does: its newest file, a level down.
    let mut t = m(p);
    if p.is_dir()
        && let Ok(rd) = std::fs::read_dir(p)
    {
        for e in rd.flatten() {
            t = t.max(m(&e.path()));
        }
    }
    t
}

/// The plugin files (and bundles) in a folder for a format.
fn files_in(format: &str, dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    let mut names: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
    names.sort();
    for p in names {
        let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("");
        match (format, ext) {
            ("clap", "clap") | ("lv2", "lv2") | ("vst3", "vst3") => out.push(p),
            _ if p.is_dir() && depth > 0 => files_in(format, &p, depth - 1, out),
            _ => {}
        }
    }
}

/// What probing one file gave: its plugins (JSON, each with its format and path) or why
/// it failed.
pub fn probe(format: &str, path: &Path) -> Result<Vec<Json>, String> {
    let mut child = Command::new(crate::host_program())
        .args(["probe", format])
        .arg(path)
        .current_dir(platform::process::plugin_folder())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("the plugin host couldn't start: {e}"))?;
    let out = child.stdout.take().map(|o| std::thread::spawn(move || crate::read_all(o)));
    let err = child.stderr.take().map(|o| std::thread::spawn(move || crate::read_all(o)));
    let t0 = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break st,
            Ok(None) if t0.elapsed() > Duration::from_secs(120) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err("took more than 2 minutes to load".into());
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(10)),
            Err(e) => return Err(format!("{e}")),
        }
    };
    let out = out.and_then(|h| h.join().ok()).unwrap_or_default();
    let err = String::from_utf8_lossy(&err.and_then(|h| h.join().ok()).unwrap_or_default()).trim().to_string();
    let last = err.lines().last().unwrap_or("").to_string();
    if status.code().is_none() {
        return Err(format!("crashed while loading ({status})"));
    }
    if !status.success() {
        return Err(if last.is_empty() { format!("its probe failed ({status})") } else { last });
    }
    let v: Json = serde_json::from_slice(&out).map_err(|e| format!("its probe said something unreadable: {e}"))?;
    Ok(v["plugins"].as_array().cloned().unwrap_or_default())
}

/// ScanPlugins: every folder looked through, new and changed files probed (all of them
/// when `all`), files gone dropped; a summary back.
pub fn scan(all: bool) -> Json {
    let t0 = Instant::now();
    let mut seen: Vec<(String, PathBuf)> = Vec::new();
    for f in HOSTED {
        for (dir, _) in folders(f) {
            let mut files = Vec::new();
            files_in(f, Path::new(&dir), 3, &mut files);
            seen.extend(files.into_iter().map(|p| (f.to_string(), p)));
        }
    }
    seen.dedup_by(|a, b| a.1 == b.1);
    let todo: Vec<(String, PathBuf, u64)> = seen
        .iter()
        .map(|(f, p)| (f.clone(), p.clone(), mtime(p)))
        .filter(|(_, p, t)| all || with(|c| c.files.get(&p.to_string_lossy().to_string()).is_none_or(|x| x.1 != *t)))
        .collect();
    // A few at a time: each is a process of its own.
    let results: Mutex<Vec<(String, String, u64, Got)>> = Mutex::new(Vec::new());
    let next = Mutex::new(0usize);
    std::thread::scope(|s| {
        for _ in 0..4 {
            s.spawn(|| {
                loop {
                    let i = {
                        let mut n = next.lock().unwrap();
                        let i = *n;
                        *n += 1;
                        i
                    };
                    let Some((f, p, t)) = todo.get(i) else { break };
                    let got = probe(f, p).map(|v| infos(&v));
                    results.lock().unwrap().push((p.to_string_lossy().to_string(), f.clone(), *t, got));
                }
            });
        }
    });
    let results = results.into_inner().unwrap_or_default();
    let probed = results.len();
    with(|c| {
        let keep: std::collections::HashSet<String> = seen.iter().map(|(_, p)| p.to_string_lossy().to_string()).collect();
        c.files.retain(|p, _| keep.contains(p));
        for (p, f, t, got) in results {
            c.files.insert(p, (f, t, got));
        }
        c.scanned = std::time::SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs());
        c.files_changed();
        save(c);
    });
    give_back();
    let ps = plugins();
    json!({
        "plugins": ps.len(),
        "by_format": FORMATS.iter().map(|f| (f.to_string(), json!(ps.iter().filter(|p| p.format == *f).count()))).collect::<serde_json::Map<_, _>>(),
        "probed": probed,
        "failed": failed(),
        "seconds": t0.elapsed().as_secs_f64(),
    })
}

/// When the last scan was (seconds since 1970; 0: never).
pub fn scanned() -> u64 {
    with(|c| c.scanned)
}

/// One failed file probed again (Try again).
pub fn rescan_file(path: &str) -> Result<Json> {
    let fmt = with(|c| c.files.get(path).map(|x| x.0.clone())).ok_or_else(|| anyhow!(tx!("{path} isn't a file the scan has seen")))?;
    let p = PathBuf::from(path);
    let got = probe(&fmt, &p).map(|v| infos(&v));
    let ok = got.is_ok();
    let why = got.as_ref().err().cloned();
    with(|c| {
        c.files.insert(path.to_string(), (fmt, mtime(&p), got));
        c.files_changed();
        save(c);
    });
    give_back();
    Ok(json!({"ok": ok, "error": why}))
}
