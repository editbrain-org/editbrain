//! A project's media gathered into its own library (GatherMedia): each file the open
//! project plays from another library is played from its own instead. One its library
//! has already (ingested from the same file) is relinked to at once; one it lacks is
//! ingested into it, and relinked by the engine once it is in; one whose source is gone
//! stays where it is, and is named. Each relink is an undo step ("Gather media"); the
//! other library is left as it is.
//!
//! The catalogs are read, and the sources looked for, on a thread of their own: the
//! command is answered once the loop has relinked what could be and queued the rest.

use text::tx;
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, Sender, TryRecvError};

use anyhow::{Result, anyhow, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};

use super::Controller;

const LABEL: &str = "Gather media";

/// What is to be done with one file the project plays from another library.
#[derive(Debug, PartialEq)]
enum Plan {
    /// Its own library has the same file: relinked to that one.
    Relink(String),
    /// Ingested into its own library from this source.
    Ingest(String),
    /// Its source is gone (or its library is not on this machine): left where it is.
    Missing(String),
}

/// A GatherMedia whose catalogs are being read.
pub struct GatherAsk {
    rx: Receiver<Result<Vec<(String, Plan)>>>,
    mine: String,
    dry_run: bool,
    resume: bool,
    id: u64,
    client: u64,
    reply: Option<Sender<v1::ServerMessage>>,
}

/// Files being ingested into the project's library to be relinked once in, and how
/// those of the last gather ended.
#[derive(Default)]
pub struct Gathering {
    /// (the ingest's library, its job, the key played now, the source)
    waiting: Vec<(String, i64, String, String)>,
    /// {"key", "source", "state" ("relinked", or how its ingest ended), "to", "note"}
    ended: Vec<Value>,
}

/// The keys to gather: those of a library's media ("<library>#<id>", not the engine's
/// own generated ones) in a library that is none of the project's own parts.
fn to_gather(used: &BTreeSet<String>, own: &BTreeSet<String>) -> Vec<String> {
    used.iter().filter(|k| !k.starts_with("editbrain:")).filter(|k| k.split_once('#').is_some_and(|(lib, _)| !own.contains(lib))).cloned().collect()
}

/// What to do with each key: `here` the project's own library's files by source,
/// `sources` each key's source as its library keeps it, `exists` whether a source is
/// there now.
fn plan(keys: &[String], here: &BTreeMap<PathBuf, String>, sources: &BTreeMap<String, String>, real: &dyn Fn(&Path) -> PathBuf, exists: &dyn Fn(&Path) -> bool) -> Vec<(String, Plan)> {
    keys.iter()
        .map(|k| {
            let what = match sources.get(k).filter(|s| !s.is_empty()) {
                None => Plan::Missing(k.clone()),
                Some(src) => match here.get(&real(Path::new(src))) {
                    Some(to) => Plan::Relink(to.clone()),
                    None if exists(Path::new(src)) => Plan::Ingest(src.clone()),
                    None => Plan::Missing(Path::new(src).file_name().map_or_else(|| src.clone(), |n| n.to_string_lossy().into_owned())),
                },
            };
            (k.clone(), what)
        })
        .collect()
}

fn real_path(p: &Path) -> PathBuf {
    std::fs::canonicalize(p).unwrap_or_else(|_| p.to_path_buf())
}

/// Each media key's source in the libraries `parts`, from their catalogs alone.
fn sources_of(parts: &[String]) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    for part in parts {
        // A library not found on this machine: its files are left where they are.
        if let Ok(listed) = super::list_media(&v1::ListMedia { library: part.clone(), as_kept: true, ..Default::default() }) {
            out.extend(listed.media.into_iter().map(|m| (m.key, m.source)));
        }
    }
    out
}

impl Controller {
    /// GatherMedia begun: what the project uses taken here, the catalogs read on a thread
    /// (finish_gathers goes on from there).
    pub(super) fn start_gather(&mut self, g: &v1::GatherMedia, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) {
        let begun = (|| -> Result<(String, Vec<String>, Vec<String>)> {
            ensure!(self.editing.uid().is_some(), tx!("no project is open"));
            ensure!(g.dry_run || (!self.editing.in_transaction() && !self.editing.sees_preview()), tx!("not inside a transaction or a preview: each relink is an undo step of its own"));
            let mine = self.own_library().ok_or_else(|| anyhow!(tx!("This project has no library yet: ingest something first")))?;
            self.editing.load_all()?;
            let own: Vec<String> = crate::libraries::parts_of(&mine).into_iter().map(|p| p.id).chain([mine.clone()]).collect();
            let keys = to_gather(&self.editing.media_keys(), &own.iter().cloned().collect());
            Ok((mine, own, keys))
        })();
        let (mine, own, keys) = match begun {
            Ok(b) => b,
            Err(e) => return self.answer(reply, client, id, "gather_media", Err(e)),
        };
        let (tx, rx) = std::sync::mpsc::channel();
        let read = move || {
            let here: BTreeMap<PathBuf, String> = sources_of(&own).into_iter().filter(|(_, src)| !src.is_empty()).map(|(key, src)| (real_path(Path::new(&src)), key)).collect();
            let others: BTreeSet<String> = keys.iter().filter_map(|k| k.split_once('#').map(|(lib, _)| lib.to_string())).collect();
            let sources = sources_of(&others.into_iter().collect::<Vec<_>>());
            let _ = tx.send(Ok(plan(&keys, &here, &sources, &real_path, &|p| p.exists())));
        };
        match std::thread::Builder::new().name("gather media".into()).spawn(read) {
            Ok(_) => self.gather_asks.push(GatherAsk { rx, mine, dry_run: g.dry_run, resume: g.resume, id, client, reply }),
            Err(e) => self.answer(reply, client, id, "gather_media", Err(e.into())),
        }
    }

    /// Gathers whose catalogs are read: what can be relinked is, the rest queued for
    /// ingest, and each command answered.
    pub(super) fn finish_gathers(&mut self) {
        let mut k = 0;
        while k < self.gather_asks.len() {
            let got = match self.gather_asks[k].rx.try_recv() {
                Ok(r) => r,
                Err(TryRecvError::Empty) => {
                    k += 1;
                    continue;
                }
                Err(TryRecvError::Disconnected) => Err(anyhow!(tx!("the libraries were not read"))),
            };
            let a = self.gather_asks.remove(k);
            self.client = a.client;
            self.editing.client = a.client;
            let done = got.and_then(|plans| self.gather(&a.mine, plans, a.dry_run, a.resume));
            self.answer(a.reply, a.client, a.id, "gather_media", done.map(|v| (0, v.to_string())));
        }
    }

    fn relink_gathered(&mut self, from: &str, to: &str) -> Result<()> {
        self.relink_media(&v1::RelinkMedia { from: from.into(), to: to.into(), label: LABEL.into() }).map(|_| ())
    }

    fn gather(&mut self, mine: &str, plans: Vec<(String, Plan)>, dry_run: bool, resume: bool) -> Result<Value> {
        let missing: Vec<&String> = plans.iter().filter_map(|(_, p)| if let Plan::Missing(name) = p { Some(name) } else { None }).collect();
        let ingest: Vec<(&String, &String)> = plans.iter().filter_map(|(k, p)| if let Plan::Ingest(src) = p { Some((k, src)) } else { None }).collect();
        let relink: Vec<(&String, &String)> = plans.iter().filter_map(|(k, p)| if let Plan::Relink(to) = p { Some((k, to)) } else { None }).collect();
        if dry_run {
            let rows = |l: &[(&String, &String)], other: &str| l.iter().map(|(k, v)| json!({"key": k, other: v})).collect::<Vec<_>>();
            return Ok(json!({"files": plans.len(), "relink": rows(&relink, "to"), "ingest": rows(&ingest, "source"), "missing": missing}));
        }
        self.gathering.ended.clear();
        let mut relinked = 0;
        for (from, to) in &relink {
            self.relink_gathered(from, to)?;
            relinked += 1;
        }
        let (mut ingesting, mut jobs) = (Vec::new(), Value::Array(Vec::new()));
        if !ingest.is_empty() {
            let ask = v1::Ingest { library: mine.into(), paths: ingest.iter().map(|(_, src)| (*src).clone()).collect(), resume, ..Default::default() };
            jobs = serde_json::from_str(&self.sub(K::Ingest(ask))?.1)?;
            for ((key, src), j) in ingest.iter().zip(jobs.as_array().into_iter().flatten()) {
                match (j["state"].as_str(), j["key"].as_str().filter(|k| !k.is_empty())) {
                    (Some("done"), Some(to)) => {
                        self.relink_gathered(key, to)?;
                        relinked += 1;
                    }
                    _ => {
                        let (library, job) = (j["library"].as_str().unwrap_or_default().to_string(), j["job"].as_i64().unwrap_or(0));
                        ingesting.push(json!({"key": key, "source": src, "library": library, "job": job}));
                        self.gathering.waiting.push((library, job, (*key).clone(), (*src).clone()));
                    }
                }
            }
        }
        Ok(json!({"files": plans.len(), "relinked": relinked, "ingesting": ingesting, "missing": missing, "jobs": jobs}))
    }

    /// Files being ingested to be gathered, each turn of the loop: one that is in is
    /// relinked to; one that did not go in stays where it was.
    pub(super) fn follow_gather(&mut self) {
        if self.gathering.waiting.is_empty() || self.editing.in_transaction() || self.editing.in_preview() {
            return;
        }
        let jobs = self.ingester.jobs();
        for (library, job, key, source) in std::mem::take(&mut self.gathering.waiting) {
            let Some(j) = jobs.iter().find(|j| j.library == library && j.job == job) else {
                self.gathering.ended.push(json!({"key": key, "source": source, "state": "cleared", "to": null, "note": "its ingest was cleared"}));
                continue;
            };
            if let Some((to_library, to_job)) = &j.moved_to {
                self.gathering.waiting.push((to_library.clone(), *to_job, key, source));
                continue;
            }
            match j.state.as_str() {
                "done" if j.media > 0 => {
                    let to = crate::libraries::key_at(&library, j.media);
                    let (state, note) = match self.relink_gathered(&key, &to) {
                        Ok(()) => ("relinked", String::new()),
                        Err(e) => ("failed", format!("{e:#}")),
                    };
                    self.gathering.ended.push(json!({"key": key, "source": source, "state": state, "to": to, "note": note}));
                }
                "done" | "rejected" | "failed" | "cancelled" => self.gathering.ended.push(json!({"key": key, "source": source, "state": j.state, "to": null, "note": j.note})),
                _ => self.gathering.waiting.push((library, job, key, source)),
            }
        }
    }

    /// GetGather's answer.
    pub(super) fn gather_json(&self) -> Value {
        let waiting: Vec<Value> = self.gathering.waiting.iter().map(|(library, job, key, source)| json!({"key": key, "source": source, "library": library, "job": job})).collect();
        json!({"waiting": waiting, "ended": self.gathering.ended})
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_files_of_other_libraries_are_gathered() {
        let used: BTreeSet<String> = ["mine#1", "part2#4", "other#7", "editbrain:bars", "far#2", "nokey"].map(String::from).into();
        let own: BTreeSet<String> = ["mine", "part2"].map(String::from).into();
        assert_eq!(to_gather(&used, &own), ["far#2", "other#7"]);
    }

    #[test]
    fn each_file_relinked_ingested_or_left() {
        let keys: Vec<String> = ["other#1", "other#2", "other#3", "gone#9"].map(String::from).into();
        let here: BTreeMap<PathBuf, String> = [(PathBuf::from("/real/a.mov"), "mine#5".to_string())].into();
        let sources: BTreeMap<String, String> = [("other#1", "/link/a.mov"), ("other#2", "/shoot/b.mov"), ("other#3", "/shoot/c.mov")].map(|(k, s)| (k.to_string(), s.to_string())).into();
        let real = |p: &Path| if p == Path::new("/link/a.mov") { PathBuf::from("/real/a.mov") } else { p.to_path_buf() };
        let got = plan(&keys, &here, &sources, &real, &|p| p == Path::new("/shoot/b.mov"));
        assert_eq!(
            got,
            [
                // The same file under another name: its own library has it.
                ("other#1".to_string(), Plan::Relink("mine#5".into())),
                ("other#2".to_string(), Plan::Ingest("/shoot/b.mov".into())),
                // Its source gone: named by its file.
                ("other#3".to_string(), Plan::Missing("c.mov".into())),
                // Its library not here: named by its key.
                ("gone#9".to_string(), Plan::Missing("gone#9".into())),
            ]
        );
    }
}
