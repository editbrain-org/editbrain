//! Media ingested away moved home after a project is brought back (BringProjectBack with
//! move_to): each part of the library made away is moved to a media location of this
//! machine as MoveLibraryPart moves one, and followed here. A move that failed because
//! its travel drive went away waits for the drive, and carries on from what it had
//! checked once the drive is back. Whether the drive is there is looked at on a thread of
//! its own, never on the engine's.

use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, TryRecvError};
use std::time::{Duration, Instant};

use anyhow::Result;
use api::v1;
use serde_json::{Value, json};

use super::Controller;

/// How often a failed move's drive is looked for.
const LOOK_EVERY: Duration = Duration::from_secs(2);

struct HomeMove {
    part: String,
    job: u64,
    from: PathBuf,
    /// Its travel drive went away: it carries on when the drive is back.
    waiting: bool,
    /// Whether its folder was there when last looked for (None: not looked for yet).
    there: Option<bool>,
}

/// The moves home a bring-back started.
pub(super) struct MediaHome {
    to: String,
    moves: Vec<HomeMove>,
    looked: Instant,
    look: Option<Receiver<Vec<(String, bool)>>>,
}

/// What one move is doing, from its job's state: "done" (a job the engine no longer
/// lists is done too), "moving", "waiting" for its drive, or "failed".
fn state_of(job: Option<&str>, waiting: bool, there: Option<bool>) -> &'static str {
    match job {
        None | Some("done") => "done",
        Some("failed") if waiting || there == Some(false) => "waiting",
        // Not looked for yet: said once it is known whether its drive is there.
        Some("failed") if there.is_none() => "moving",
        Some("failed" | "stopped") => "failed",
        _ => "moving",
    }
}

/// The moves' states as one: failed before waiting before moving; done when all are.
fn whole_state(states: &[&str]) -> &'static str {
    ["failed", "waiting", "moving"].into_iter().find(|s| states.contains(s)).unwrap_or("done")
}

impl Controller {
    /// BringProjectBack: the work brought, then what was ingested away moved home when
    /// asked for.
    pub(super) fn bring_project_back(&mut self, x: &v1::BringProjectBack) -> Result<(u64, String)> {
        let path = Path::new(&x.path);
        let mut parts: Vec<String> = Vec::new();
        if !x.move_to.is_empty() {
            let read: Value = serde_json::from_str(&self.project_back(Some(path), false, false)?.1)?;
            parts = read["media"].as_array().into_iter().flatten().filter(|m| m["folder"].is_string()).filter_map(|m| m["part"].as_str().map(str::to_owned)).collect();
        }
        let (_, said) = self.project_back(Some(path), true, x.renders)?;
        let mut report: Value = serde_json::from_str(&said)?;
        if parts.is_empty() || report["nothing"].as_bool() == Some(true) {
            return Ok((0, said));
        }
        match self.start_home(&parts, &x.move_to) {
            Ok(moves) => report["moves"] = moves,
            Err(e) => report["moves_error"] = format!("{e:#}").into(),
        }
        Ok((0, report.to_string()))
    }

    fn start_move_home(&mut self, part: &str, to: &str) -> Result<(u64, PathBuf)> {
        let said: Value = serde_json::from_str(&self.move_library_part(&v1::MoveLibraryPart { part: part.into(), location: to.into(), dry_run: false, parts: Vec::new() })?.1)?;
        Ok((said["job"].as_u64().unwrap_or(0), PathBuf::from(said["from"].as_str().unwrap_or_default())))
    }

    /// Each part's move home started: what GetMoves' "home" follows.
    fn start_home(&mut self, parts: &[String], to: &str) -> Result<Value> {
        let mut moves = Vec::new();
        for part in parts {
            let (job, from) = self.start_move_home(part, to)?;
            moves.push(HomeMove { part: part.clone(), job, from, waiting: false, there: None });
        }
        let said = moves.iter().map(|m| json!({"part": m.part, "job": m.job, "from": m.from.display().to_string()})).collect();
        self.media_home = Some(MediaHome { to: to.into(), moves, looked: Instant::now(), look: None });
        Ok(said)
    }

    /// The moves home, each turn of the loop: a failed one's drive looked for now and
    /// then, and the move started again once it is back.
    pub(super) fn follow_media_home(&mut self) {
        let Some(mut home) = self.media_home.take() else { return };
        let jobs = crate::media_moves::moves_json();
        let state = |job: u64| jobs.iter().find(|j| j["job"].as_u64() == Some(job)).and_then(|j| j["state"].as_str());
        match home.look.as_ref().map(Receiver::try_recv) {
            Some(Ok(seen)) => {
                home.look = None;
                for (part, there) in seen {
                    let Some(k) = home.moves.iter().position(|m| m.part == part) else { continue };
                    home.moves[k].there = Some(there);
                    if state(home.moves[k].job) != Some("failed") || !(home.moves[k].waiting || !there) {
                        continue;
                    }
                    home.moves[k].waiting = true;
                    // Not all of it back yet: tried again at the next look.
                    if there && let Ok((job, from)) = self.start_move_home(&part, &home.to) {
                        home.moves[k] = HomeMove { part, job, from, waiting: false, there: None };
                    }
                }
            }
            Some(Err(TryRecvError::Disconnected)) => home.look = None,
            Some(Err(TryRecvError::Empty)) => {}
            None if home.looked.elapsed() >= LOOK_EVERY => {
                home.looked = Instant::now();
                let failed: Vec<(String, PathBuf)> = home.moves.iter().filter(|m| state(m.job) == Some("failed")).map(|m| (m.part.clone(), m.from.clone())).collect();
                if !failed.is_empty() {
                    let (tx, rx) = std::sync::mpsc::channel();
                    let look = move || {
                        let _ = tx.send(failed.into_iter().map(|(part, from)| (part, from.is_dir())).collect());
                    };
                    if std::thread::Builder::new().name("travel drive".into()).spawn(look).is_ok() {
                        home.look = Some(rx);
                    }
                }
            }
            None => {}
        }
        self.media_home = Some(home);
    }

    /// GetMoves' "home".
    pub(super) fn media_home_json(&self) -> Value {
        let Some(home) = &self.media_home else { return Value::Null };
        let jobs = crate::media_moves::moves_json();
        let (mut bytes, mut bytes_done, mut done) = (0, 0, 0);
        let (mut states, mut notes) = (Vec::new(), Vec::new());
        for m in &home.moves {
            let job = jobs.iter().find(|j| j["job"].as_u64() == Some(m.job));
            let state = state_of(job.and_then(|j| j["state"].as_str()), m.waiting, m.there);
            if let Some(j) = job {
                bytes += j["bytes"].as_u64().unwrap_or(0);
                bytes_done += j["bytes_done"].as_u64().unwrap_or(0);
                if state == "failed" {
                    notes.push(j["note"].clone());
                }
            }
            done += usize::from(state == "done");
            states.push(state);
        }
        let moves: Vec<Value> = home.moves.iter().zip(&states).map(|(m, s)| json!({"part": m.part, "job": m.job, "from": m.from.display().to_string(), "waiting": *s == "waiting"})).collect();
        json!({"to": home.to, "state": whole_state(&states), "moves": moves, "bytes": bytes, "bytes_done": bytes_done, "done": done, "notes": notes})
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_move_whose_drive_went_away_waits() {
        assert_eq!(state_of(Some("copying"), false, None), "moving");
        assert_eq!(state_of(Some("done"), false, None), "done");
        assert_eq!(state_of(None, false, None), "done");
        // Failed with its folder gone: its drive went away.
        assert_eq!(state_of(Some("failed"), false, Some(false)), "waiting");
        // Back, and not started again yet (not all of it is there): still waiting.
        assert_eq!(state_of(Some("failed"), true, Some(true)), "waiting");
        // Failed with its folder there: it failed.
        assert_eq!(state_of(Some("failed"), false, Some(true)), "failed");
        assert_eq!(state_of(Some("failed"), false, None), "moving");
        assert_eq!(state_of(Some("stopped"), false, None), "failed");
    }

    #[test]
    fn the_moves_as_one() {
        assert_eq!(whole_state(&["done", "moving", "waiting"]), "waiting");
        assert_eq!(whole_state(&["done", "failed", "waiting"]), "failed");
        assert_eq!(whole_state(&["done", "done"]), "done");
        assert_eq!(whole_state(&["moving", "done"]), "moving");
    }
}
