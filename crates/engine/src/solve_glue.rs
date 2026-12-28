//! SolveSync off the controller's thread: a solve reads every source's sound and takes
//! seconds, so it runs on a thread of its own with a copy of the project and a media
//! cache of its own, the engine serving everything else meanwhile (playback, other
//! edits). Its changes are applied as one undo step when it is done and the waiting
//! request answered then. One at a time. The commands that line chosen clips up by their
//! sound (SyncPairs, MakeMulticam, AddMulticam's line_up; sync_pairs.rs) run the same
//! solve, writing nothing of it, and make their clips from what it found.

use text::{tx, tx_later};
use std::sync::mpsc::{Receiver, Sender, TryRecvError, channel};

use anyhow::{Context, Result, anyhow};
use api::v1::{self, command::Kind as K, server_message};
use serde_json::Value;

use super::Controller;

pub struct Solving {
    rx: Receiver<Result<(Vec<timeline::Change>, Value)>>,
    id: u64,
    client: u64,
    label: String,
    reply: Option<Sender<v1::ServerMessage>>,
    after: After,
}

/// What a solve is for.
pub enum After {
    /// SolveSync: its places written.
    Solve,
    /// SyncPairs by sound (a solve) or by timecode (the sync report alone, as the reply):
    /// the chosen clips as they were when it was asked.
    Pairs(v1::SyncPairs, Vec<super::sync_pairs::Chosen>),
    /// AddMulticam with line_up (`true`: asked as MakeMulticam, answered as it).
    Multicam(v1::AddMulticam, bool),
    /// SyncAndGroup: devices and roles, the solve and the groups, on the thread.
    Group(v1::SyncAndGroup),
}

impl After {
    fn name(&self) -> &'static str {
        match self {
            After::Solve => "SolveSync",
            After::Pairs(..) => "SyncPairs",
            After::Multicam(_, true) => "MakeMulticam",
            After::Multicam(_, false) => "AddMulticam",
            After::Group(_) => "SyncAndGroup",
        }
    }
}

impl Controller {
    /// SolveSync started on its thread; false if it was answered at once (refused).
    pub(super) fn start_solve(&mut self, x: &v1::SolveSync, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) -> bool {
        self.start_solve_for(x, After::Solve, id, client, reply)
    }

    /// A solve started for `after`.
    pub(super) fn start_solve_for(&mut self, x: &v1::SolveSync, after: After, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) -> bool {
        let started = (|| -> Result<Receiver<_>> {
            if self.solving.is_some() {
                return Err(anyhow!(tx!("a sync by sound is already running: wait for it")));
            }
            let p = self.editing.model()?.clone();
            let options: Value = if x.options_json.trim().is_empty() { serde_json::json!({}) } else { serde_json::from_str(&x.options_json).context(tx!("options_json must be JSON"))? };
            let clips = x.clips.clone();
            let (tx, rx) = channel();
            // By timecode nothing is matched: where each clip's timecode puts it is the sync report's to say.
            let report_only = matches!(&after, After::Pairs(cmd, _) if cmd.how == "timecode");
            let group = match &after {
                After::Group(g) => Some(g.clone()),
                _ => None,
            };
            std::thread::Builder::new().name("sync solve".into()).spawn(move || {
                let mut media = crate::playback::MediaCache::default();
                let _ = tx.send(if let Some(g) = group {
                    super::sync_pairs::sync_and_group(&p, &mut media, &g)
                } else if report_only {
                    crate::sync_report::check(&p, &mut media, &clips).map(|r| (Vec::new(), r))
                } else {
                    crate::sync_solve::solve(&p, &mut media, &clips, &options)
                });
            })?;
            Ok(rx)
        })();
        match started {
            Ok(rx) => {
                let label = crate::editing::step_name(&x.label, tx_later!("solve sync"));
                self.solving = Some(Solving { rx, id, client, label, reply, after });
                true
            }
            Err(e) => {
                self.answer(reply, client, id, after.name(), Err(e));
                false
            }
        }
    }

    /// A solve done: its changes applied as one undo step and its request answered.
    pub(super) fn finish_solve(&mut self) {
        let Some(s) = &self.solving else { return };
        let got = match s.rx.try_recv() {
            Ok(r) => r,
            Err(TryRecvError::Empty) => return,
            Err(TryRecvError::Disconnected) => Err(anyhow!(tx!("the solve stopped without an answer"))),
        };
        let s = self.solving.take().expect("just seen");
        let name = s.after.name();
        self.client = s.client;
        self.editing.client = s.client;
        let out = got.and_then(|(changes, reply)| match s.after {
            After::Solve => {
                if !changes.is_empty() {
                    self.command_kind(0, 0, K::ApplyChanges(v1::ApplyChanges { label: s.label.clone(), changes_json: serde_json::to_string(&changes)? }))?;
                }
                Ok((0, reply.to_string()))
            }
            After::Pairs(cmd, chosen) => self.pairs_made(&cmd, &chosen, &reply),
            After::Multicam(m, chosen) => self.multicam_lined_up(m, chosen, &reply),
            After::Group(g) => {
                if !changes.is_empty() {
                    let label = crate::editing::step_name(&g.label, tx_later!("Sync by waveform and group"));
                    self.command_kind(0, 0, K::ApplyChanges(v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? }))?;
                }
                Ok((reply["groups"][0].as_u64().unwrap_or(0), reply.to_string()))
            }
        });
        self.publish();
        self.answer(s.reply, s.client, s.id, name, out);
    }

    pub(super) fn answer(&mut self, reply: Option<Sender<v1::ServerMessage>>, client: u64, id: u64, name: &str, r: Result<(u64, String)>) {
        if !self.stream.is_empty() {
            self.stream.command(v1::CommandDone { client, id, name: name.into(), ok: r.is_ok(), error: r.as_ref().err().map(|e| format!("{e:#}")).unwrap_or_default(), error_shown: r.as_ref().err().map(text::shown).unwrap_or_default() });
        }
        let out = server_message::Kind::Reply(v1::CommandReply {
            id,
            ok: r.is_ok(),
            created: r.as_ref().map(|r| r.0).unwrap_or(0),
            result_json: r.as_ref().map(|r| r.1.clone()).unwrap_or_default(),
            refused: false,
            error_shown: r.as_ref().err().map(text::shown).unwrap_or_default(),
            error: r.err().map(|e| format!("{e:#}")).unwrap_or_default(),
            state_version: self.editing.version(),
        });
        if let Some(tx) = reply {
            let _ = tx.send(v1::ServerMessage { kind: Some(out) });
        }
    }
}
