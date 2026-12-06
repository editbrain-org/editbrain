//! The engine's side of third-party audio plugins (crates/plugins; docs/compositing-audio-
//! spec.md, "Third-party audio plugins"): the catalog kept beside the engine's settings,
//! scans run in the background (one at a time), and GetPlugins. A scan that finds plugins
//! a sequence's inserts were missing has what plays built again (`take_changed`).

use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

use serde_json::{Value as Json, json};

static SCANNING: AtomicBool = AtomicBool::new(false);
static CHANGED: AtomicBool = AtomicBool::new(false);
static LAST: Mutex<Option<Json>> = Mutex::new(None);

/// The catalog read, from beside the engine's settings.
pub fn init() {
    let dir = crate::settings::path().parent().map(|p| p.to_path_buf()).unwrap_or_default();
    plugins::catalogue::init(&dir);
}

/// A scan started in the background (every file again with `all`, else only new and
/// changed ones; or just `file`); false when one is running already.
pub fn start_scan(all: bool, file: Option<String>) -> bool {
    if SCANNING.swap(true, Ordering::SeqCst) {
        return false;
    }
    std::thread::Builder::new()
        .name("plugin scan".into())
        .spawn(move || {
            let before: Vec<String> = plugins::catalogue::plugins().iter().map(|p| p.kind.clone()).collect();
            let got = match file {
                Some(f) => plugins::catalogue::rescan_file(&f).unwrap_or_else(|e| json!({"ok": false, "error": format!("{e:#}")})),
                None => plugins::catalogue::scan(all),
            };
            let after: Vec<String> = plugins::catalogue::plugins().iter().map(|p| p.kind.clone()).collect();
            if before != after {
                CHANGED.store(true, Ordering::SeqCst);
            }
            eprintln!("plugins: scanned: {got}");
            *LAST.lock().unwrap_or_else(|e| e.into_inner()) = Some(got);
            SCANNING.store(false, Ordering::SeqCst);
        })
        .is_ok()
}

/// Whether a scan changed the plugins there are since last asked (what plays is built
/// again then: a missing plugin may have come).
pub fn take_changed() -> bool {
    CHANGED.swap(false, Ordering::SeqCst)
}

/// GetPlugins; `brief`, each plugin without its settings.
pub fn get_plugins(brief: bool) -> Json {
    let folders: serde_json::Map<String, Json> = plugins::catalogue::FORMATS
        .iter()
        .map(|f| (f.to_string(), Json::Array(plugins::catalogue::folders(f).into_iter().map(|(d, std)| json!({"folder": d, "standard": std})).collect())))
        .collect();
    json!({
        "plugins": plugins::catalogue::plugins().iter().map(|p| if brief { p.brief_json() } else { p.to_json() }).collect::<Vec<_>>(),
        "failed": plugins::catalogue::failed(),
        "folders": folders,
        "scanned": plugins::catalogue::scanned(),
        "scanning": SCANNING.load(Ordering::SeqCst),
        "last": LAST.lock().unwrap_or_else(|e| e.into_inner()).clone(),
        "stopped": plugins::all_stopped().into_iter().map(|(slot, kind, why)| json!({"slot": slot, "kind": kind, "why": why})).collect::<Vec<_>>(),
    })
}
