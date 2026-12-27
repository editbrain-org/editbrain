//! A project brought back from a travel copy (project::bring_back): the copy and the
//! project as it left are read whole on a thread of their own, then what differs is
//! worked out against the open project and brought into it as one undo step. Nothing in
//! the travel copy is written, so it can be read from a drive that is read-only.

use text::tx;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use anyhow::{Result, anyhow};
use project::bring_back::{self, Away};

/// One travel copy being read, or read.
pub struct Read {
    pub path: PathBuf,
    /// "reading", "read", or "failed" (why in `note`).
    pub state: String,
    pub note: String,
    pub uid: String,
    pub away: Option<Arc<Away>>,
    /// The library parts used away that the project did not use as it left.
    pub parts: Vec<String>,
    /// The parts the project's library had as the copy left (None: a copy from before
    /// that was kept).
    pub left: Option<Vec<String>>,
}

static READ: Mutex<Option<Arc<Mutex<Read>>>> = Mutex::new(None);

/// The library parts `a`'s clips made away play from, that nothing played from as it left.
fn parts_made_away(a: &Away) -> Vec<String> {
    let part = |key: &String| key.split_once('#').map(|(p, _)| p.to_string());
    let was: std::collections::BTreeSet<String> = a.base.objects.keys().flat_map(|id| a.base.media_of(*id)).filter_map(|k| part(&k)).collect();
    let mut out = std::collections::BTreeSet::new();
    for id in a.away.objects.keys().filter(|id| !a.base.objects.contains_key(id)) {
        out.extend(a.away.media_of(*id).iter().filter_map(part).filter(|p| !was.contains(p)));
    }
    out.into_iter().collect()
}

/// Start reading the travel copy at `path` (the one read before is let go).
pub fn start(path: &Path) -> Result<()> {
    if !path.is_file() {
        return Err(crate::editing::Refused(format!("{} is not there", path.display())).into());
    }
    let kept = bring_back::as_copied(path);
    if !kept.is_file() {
        return Err(crate::editing::Refused(format!(
            "{} was not made as a travel project by Copy project and media (nothing beside it keeps the project as it left), so what was changed in it can't be told",
            path.display()
        ))
        .into());
    }
    let r = Arc::new(Mutex::new(Read { path: path.into(), state: "reading".into(), note: String::new(), uid: String::new(), away: None, parts: Vec::new(), left: None }));
    *READ.lock().unwrap() = Some(r.clone());
    let path = path.to_path_buf();
    std::thread::Builder::new().name("project-back".into()).spawn(move || {
        let read = || -> Result<(String, Option<Vec<String>>, Away)> {
            let now = bring_back::read_whole(&path)?;
            let was = bring_back::read_whole(&kept)?;
            if now.uid != was.uid {
                return Err(anyhow!(tx!("{copy} is not the project {path} was copied from", copy = kept.display(), path = path.display())));
            }
            let left = now.settings.get("copied").and_then(|c| c.get("parts")).and_then(|p| p.as_array()).map(|l| l.iter().filter_map(|v| v.as_str().map(str::to_owned)).collect());
            let trip = now.settings.get("copied").and_then(|c| c.get("trip")).and_then(|t| t.as_u64()).unwrap_or(0);
            Ok((now.uid, left, Away::of_trip(was.project, now.project, trip)))
        };
        let got = read();
        let mut g = r.lock().unwrap();
        match got {
            Ok((uid, left, a)) => {
                g.parts = parts_made_away(&a);
                g.left = left;
                g.uid = uid;
                g.away = Some(Arc::new(a));
                g.state = "read".into();
            }
            Err(e) => {
                g.state = "failed".into();
                g.note = format!("{e:#}");
            }
        }
    })?;
    Ok(())
}

/// The read of `path` (any, with None), if there is one.
pub fn of(path: Option<&Path>) -> Option<Arc<Mutex<Read>>> {
    READ.lock().unwrap().clone().filter(|r| path.is_none_or(|p| r.lock().unwrap().path == p))
}

/// Let the read go (it has been brought).
pub fn done() {
    *READ.lock().unwrap() = None;
}
