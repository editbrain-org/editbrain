//! The render cache's keeping (timeline renders, step 4): which
//! renders are kept and which go, so the cache never fills a drive and never takes a
//! render someone's open cut is using.
//!
//! - Claims: each sequence claims the renders its current cut uses (its project, the
//!   sequence, the editor), renewed each time it is built to play. A claim is a small
//!   file in the render folder's `claims` (one per project, sequence and machine), so
//!   every editor's claims count on shared storage. Not opened for `lapse_days` (30), a
//!   claim lapses, unless the sequence keeps its renders (its "editbrain.keep_renders").
//! - Three states: claimed (never deleted by itself); recent (only undo history or a
//!   just-changed cut needs it: let go of by a claim, or made, within `recent_days`, 14);
//!   unclaimed (deleted at the next clean-up).
//! - Clean-up: while stopped (every few minutes), when a project closes, and by hand
//!   (DeleteUnusedRenders). Unclaimed first; over the cap (`cap_pct` of the drive, 10%),
//!   recent oldest first; claimed never. More than `ask_gb` (50 GB) at once asks first.
//!   A render being deleted is moved into the folder's `deleting` first and removed a
//!   little later, so one playing elsewhere is not cut off.
//! - Rendering stops below `stop_pct` free on the drive (10%), said in the bar.

use text::tx;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

pub const CLAIMS: &str = "claims";
pub const DELETING: &str = "deleting";
/// How long a render marked for deleting stays before it goes.
pub const GRACE: Duration = Duration::from_secs(600);

/// The rules, each a setting (preferences "renders.*").
#[derive(Clone, Copy, Debug)]
pub struct Rules {
    pub cap_pct: f64,
    pub recent_days: f64,
    pub lapse_days: f64,
    pub stop_pct: f64,
    pub ask_gb: f64,
}

impl Default for Rules {
    fn default() -> Rules {
        Rules { cap_pct: 10.0, recent_days: 14.0, lapse_days: 30.0, stop_pct: 10.0, ask_gb: 50.0 }
    }
}

/// One sequence's claim, as kept in its file.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Claim {
    pub project: String,
    pub sequence: u64,
    pub name: String,
    pub editor: String,
    pub machine: String,
    /// When it was last opened (built to play), unix seconds.
    pub opened: i64,
    /// Its renders kept past the lapse (the sequence's "editbrain.keep_renders").
    pub kept: bool,
    pub hashes: Vec<String>,
    /// Renders it let go of (an edit made them stale), and when: recent, for undo.
    pub released: HashMap<String, i64>,
}

pub fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

/// A claim's file in render folder `dir`.
pub fn claim_path(dir: &Path, project: &str, sequence: u64, machine: &str) -> PathBuf {
    let key = blake3::hash(project.as_bytes()).to_hex();
    dir.join(CLAIMS).join(format!("{}-{sequence}-{}.json", &key[..16], ingest::names::file_stem(machine, "machine")))
}

/// Every claim in `dirs`.
pub fn read_claims(dirs: &[PathBuf]) -> Vec<(PathBuf, Claim)> {
    let mut out = Vec::new();
    for d in dirs {
        let Ok(rd) = std::fs::read_dir(d.join(CLAIMS)) else { continue };
        for f in rd.flatten() {
            let p = f.path();
            if let Some(c) = std::fs::read_to_string(&p).ok().and_then(|t| serde_json::from_str::<Claim>(&t).ok()) {
                out.push((p, c));
            }
        }
    }
    out
}

/// Writes a claim (whole, then put in place).
pub fn write_claim(path: &Path, c: &Claim) -> Result<()> {
    if let Some(d) = path.parent() {
        std::fs::create_dir_all(d).with_context(|| tx!("making {folder}", folder = d.display()))?;
    }
    let part = path.with_extension("json.part");
    std::fs::write(&part, serde_json::to_vec_pretty(c)?).with_context(|| tx!("writing {part}", part = part.display()))?;
    std::fs::rename(&part, path).with_context(|| tx!("putting {path} in place", path = path.display()))?;
    Ok(())
}

/// What a render is to the cache.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum State {
    Claimed,
    Recent,
    Unclaimed,
}

/// Each render's state, by the claims and the rules: claimed by a claim not lapsed (or
/// kept); recent if let go of or made within the rules' days; else unclaimed.
pub fn states(have: &HashMap<String, PathBuf>, claims: &[Claim], rules: &Rules) -> HashMap<String, State> {
    let t = now();
    let lapse = (rules.lapse_days * 86400.0) as i64;
    let recent = (rules.recent_days * 86400.0) as i64;
    let mut claimed: HashSet<&str> = HashSet::new();
    let mut released: HashMap<&str, i64> = HashMap::new();
    for c in claims {
        if c.kept || t - c.opened <= lapse {
            claimed.extend(c.hashes.iter().map(String::as_str));
        }
        for (h, at) in &c.released {
            let e = released.entry(h.as_str()).or_insert(*at);
            *e = (*e).max(*at);
        }
    }
    have.iter()
        .map(|(h, p)| {
            let made = std::fs::metadata(p).ok().and_then(|m| m.modified().ok()).and_then(|m| m.duration_since(UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs() as i64);
            let s = if claimed.contains(h.as_str()) {
                State::Claimed
            } else if t - made <= recent || released.get(h.as_str()).is_some_and(|at| t - at <= recent) {
                State::Recent
            } else {
                State::Unclaimed
            };
            (h.clone(), s)
        })
        .collect()
}

/// A render's bytes, its alpha element's too.
pub fn bytes(p: &Path) -> u64 {
    [p.to_path_buf(), p.with_extension("alpha.mov")].iter().map(|f| std::fs::metadata(f).map_or(0, |m| m.len())).sum()
}

/// The drive a folder is on: its size and free bytes.
pub fn drive(dir: &Path) -> Option<(u64, u64)> {
    let mut at = dir.to_path_buf();
    while !at.exists() {
        at = at.parent()?.to_path_buf();
    }
    Some((platform::fs::total_bytes(&at)?, platform::fs::free_bytes(&at)?))
}

/// Which renders a clean-up deletes: every unclaimed one, then, while the cache is over
/// `cap` bytes, recent ones oldest first. Claimed never.
pub fn to_delete(have: &HashMap<String, PathBuf>, states: &HashMap<String, State>, cap: u64) -> Vec<String> {
    let mut sizes: Vec<(String, u64, SystemTime, State)> = have
        .iter()
        .map(|(h, p)| (h.clone(), bytes(p), std::fs::metadata(p).ok().and_then(|m| m.modified().ok()).unwrap_or(UNIX_EPOCH), states.get(h).copied().unwrap_or(State::Unclaimed)))
        .collect();
    let mut total: u64 = sizes.iter().map(|s| s.1).sum();
    let mut out = Vec::new();
    for s in sizes.iter().filter(|s| s.3 == State::Unclaimed) {
        out.push(s.0.clone());
        total -= s.1;
    }
    sizes.sort_by_key(|s| s.2);
    for s in sizes.iter().filter(|s| s.3 == State::Recent) {
        if total <= cap {
            break;
        }
        out.push(s.0.clone());
        total -= s.1;
    }
    out
}

/// Marks renders for deleting: moved into their folder's `deleting`, named with when
/// ("<name>.<unix seconds>"), gone after GRACE.
pub fn mark(paths: &[PathBuf]) {
    let t = now();
    for p in paths {
        let Some(dir) = p.parent().and_then(Path::parent) else { continue };
        let d = dir.join(DELETING);
        let _ = std::fs::create_dir_all(&d);
        for f in [p.clone(), p.with_extension("alpha.mov")] {
            if let Some(name) = f.file_name().and_then(|n| n.to_str())
                && f.exists()
            {
                let _ = std::fs::rename(&f, d.join(format!("{name}.{t}")));
            }
        }
    }
}

/// Removes what was marked more than GRACE ago in `dirs`.
pub fn sweep(dirs: &[PathBuf]) {
    let t = now();
    for d in dirs {
        let Ok(rd) = std::fs::read_dir(d.join(DELETING)) else { continue };
        for f in rd.flatten() {
            let name = f.file_name().to_string_lossy().into_owned();
            let at = name.rsplit('.').next().and_then(|s| s.parse::<i64>().ok());
            if at.is_none_or(|at| t - at >= GRACE.as_secs() as i64) {
                let _ = std::fs::remove_file(f.path());
            }
        }
    }
}
