//! The long-GOP helper, as the engine has it (docs/media-resolution-spec.md, The long-GOP
//! helper): editbrain-lghelper, a program of its own beside the engine that serves frames
//! of long-GOP files uncompressed, started when it is first needed and only while the
//! preference turns it on. The engine knows only its protocol (lgproto); without it, or
//! with it off, long-GOP files are copied before they are cut, as with no helper at all.

use text::tx;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use anyhow::{Result, bail};
use lgproto::Helper;
use serde_json::{Value, json};

/// The preference that turns it on: true or false, off unless set.
pub const ON: &str = "media.long_gop_helper";

/// Whether the preference turns it on, as last set.
static ON_NOW: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// The preference as set: on, and ingest is given the helper (a long-GOP file cut at
/// once); off, and the helper is let go of (what plays from it keeps it till closed).
pub fn set_on(on: bool) {
    ON_NOW.store(on, std::sync::atomic::Ordering::Relaxed);
    if !on {
        *RUNNING.lock().unwrap() = None;
    }
    ingest::worker::serve_with(|| self::on().then(|| helper(true).ok()).flatten());
}

/// Whether the preference turns it on.
pub fn on() -> bool {
    ON_NOW.load(std::sync::atomic::Ordering::Relaxed)
}

/// The helper running, if one is.
static RUNNING: Mutex<Option<Arc<Helper>>> = Mutex::new(None);
/// Why it could not start, when it last could not.
static WHY: Mutex<String> = Mutex::new(String::new());

/// The helper program: $EDITBRAIN_LGHELPER, else beside the engine.
pub fn program() -> PathBuf {
    if let Some(p) = std::env::var_os("EDITBRAIN_LGHELPER") {
        return PathBuf::from(p);
    }
    let name = format!("editbrain-lghelper{}", std::env::consts::EXE_SUFFIX);
    std::env::current_exe().ok().and_then(|e| e.parent().map(|d| d.join(&name))).unwrap_or_else(|| PathBuf::from(name))
}

/// The helper, started if it isn't running (again, if the one running has gone); refused
/// while `on` is false.
pub fn helper(on: bool) -> Result<Arc<Helper>> {
    let mut running = RUNNING.lock().unwrap();
    if !on {
        *running = None;
        bail!(tx!("the long-GOP helper is turned off (Settings, the preference {ON})"));
    }
    if let Some(h) = running.as_ref().filter(|h| h.alive()) {
        return Ok(h.clone());
    }
    let p = program();
    match Helper::start(&p, "editbrain-engine") {
        Ok(h) => {
            let h = Arc::new(h);
            eprintln!("long-GOP helper: {} {} started", p.display(), h.about["version"].as_str().unwrap_or(""));
            WHY.lock().unwrap().clear();
            *running = Some(h.clone());
            Ok(h)
        }
        Err(e) => {
            let why = if p.exists() { format!("{e:#}") } else { format!("{} is not there", p.display()) };
            *WHY.lock().unwrap() = why.clone();
            *running = None;
            bail!(tx!("the long-GOP helper can't start: {why}"))
        }
    }
}

/// GetLongGopHelper's answer: whether it is on, where its program is, whether it runs, its
/// version and protocol, and why it can't run ("" when it can). Turned on, it is started to
/// say so.
pub fn state(on: bool) -> Value {
    let p = program();
    let h = helper(on).ok();
    let why = match (&h, on) {
        (Some(_), _) => String::new(),
        (None, false) => if p.exists() { String::new() } else { format!("{} is not there", p.display()) },
        (None, true) => WHY.lock().unwrap().clone(),
    };
    json!({
        "on": on,
        "program": p,
        "available": p.exists(),
        "running": h.is_some(),
        "version": h.as_ref().map(|h| h.about["version"].clone()),
        "protocol": lgproto::PROTOCOL,
        "hardware": h.as_ref().map_or(json!([]), |h| h.about["hardware"].clone()),
        "why": why,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The helper as cargo builds it, beside the test program's folder.
    fn built() -> Option<PathBuf> {
        let exe = std::env::current_exe().ok()?;
        let p = exe.parent()?.parent()?.join(format!("editbrain-lghelper{}", std::env::consts::EXE_SUFFIX));
        p.exists().then_some(p)
    }

    #[test]
    fn off_it_does_not_run_and_on_it_starts_and_says_so() {
        let Some(p) = built() else {
            eprintln!("skipped: editbrain-lghelper isn't built (cargo build -p lghelper)");
            return;
        };
        // SAFETY: this is the only test here that sets it.
        unsafe { std::env::set_var("EDITBRAIN_LGHELPER", &p) };
        let off = state(false);
        assert_eq!((off["on"].as_bool(), off["running"].as_bool(), off["available"].as_bool()), (Some(false), Some(false), Some(true)), "{off}");
        assert!(helper(false).is_err());
        let on = state(true);
        assert_eq!(on["running"].as_bool(), Some(true), "{on}");
        assert_eq!(on["why"], "");
        let a = helper(true).unwrap();
        let b = helper(true).unwrap();
        assert!(Arc::ptr_eq(&a, &b), "one helper, kept");
        drop((a, b));
        assert_eq!(state(false)["running"].as_bool(), Some(false), "turned off, let go of");
        unsafe { std::env::set_var("EDITBRAIN_LGHELPER", p.with_file_name("no-such-helper")) };
        let missing = state(true);
        assert_eq!(missing["running"].as_bool(), Some(false));
        assert!(missing["why"].as_str().unwrap().contains("is not there"), "{missing}");
        unsafe { std::env::remove_var("EDITBRAIN_LGHELPER") };
    }
}
