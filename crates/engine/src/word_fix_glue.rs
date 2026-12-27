//! Transcript fixes asked of their thread (word_fixes.rs): a fix reads and writes
//! transcripts in libraries, which may be on shared storage, so the engine serves
//! everything else meanwhile and the waiting command is answered when the files are
//! written.

use text::tx;
use std::sync::mpsc::{Receiver, Sender, TryRecvError};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::Value;

use super::Controller;
use crate::word_fixes::{Fix, Job};

/// A fix being made: the command waiting for it.
pub struct FixAsk {
    rx: Receiver<Result<Value>>,
    id: u64,
    client: u64,
    name: &'static str,
    reply: Option<Sender<v1::ServerMessage>>,
}

/// The name of a command that fixes transcripts, as the stream says it.
pub(super) fn fix_name(kind: &K) -> Option<&'static str> {
    Some(match kind {
        K::FixWords(_) => "fix_words",
        K::MarkSuspectWords(_) => "mark_suspect_words",
        K::SetWordSpeaker(_) => "set_word_speaker",
        K::RenameSpeaker(_) => "rename_speaker",
        K::NameSpeakersFromScript(_) => "name_speakers_from_script",
        K::UndoWordFix(_) => "undo_word_fix",
        _ => return None,
    })
}

fn index(i: i32) -> Result<usize> {
    usize::try_from(i).map_err(|_| anyhow!(tx!("{i} is not a word of a transcript")))
}

impl Controller {
    /// What a fixing command asks of the fixes' thread.
    fn word_fix_job(&mut self, kind: &K) -> Result<Job> {
        Ok(match kind {
            K::FixWords(f) => {
                ensure!(!f.words.is_empty(), tx!("name the words to fix"));
                let words = f
                    .words
                    .iter()
                    .map(|w| {
                        ensure!(!w.media.is_empty(), tx!("a word's media key is required"));
                        Ok(Fix {
                            media: w.media.clone(),
                            index: index(w.index)?,
                            text: w.text.clone(),
                            removed: w.removed,
                            suspect: w.suspect.clone(),
                            speaker: w.speaker.map(i64::from),
                            restore: w.restore,
                            keep: w.keep,
                        })
                    })
                    .collect::<Result<Vec<_>>>()?;
                Job::Fix { words, label: f.label.clone() }
            }
            K::MarkSuspectWords(m) => {
                if m.clip == 0 && m.sequence == 0 {
                    ensure!(!m.media.is_empty(), tx!("name media, a clip or a sequence"));
                    Job::Suspects { media: m.media.clone(), only: None, dry: m.dry_run }
                } else {
                    use crate::edit_list::{self as el, Of};
                    let of = if m.sequence != 0 { Of::Sequence(m.sequence) } else { Of::Clip(m.clip) };
                    let find = self.find_transcript();
                    let (_, rows, _) = el::words(self.editing.model()?, &find, of, None)?;
                    let mut media: Vec<String> = Vec::new();
                    for r in &rows {
                        if !media.contains(&r.media) {
                            media.push(r.media.clone());
                        }
                    }
                    Job::Suspects { media, only: Some(rows.into_iter().map(|r| (r.media, r.index)).collect()), dry: m.dry_run }
                }
            }
            K::SetWordSpeaker(s) => {
                ensure!(!s.words.is_empty(), tx!("name the words"));
                Job::SpokenBy { words: s.words.iter().map(|w| Ok((w.media.clone(), index(w.index)?))).collect::<Result<_>>()?, name: s.name.clone() }
            }
            K::RenameSpeaker(r) => Job::Rename { media: r.media.clone(), index: usize::try_from(r.index).map_err(|_| anyhow!(tx!("no such speaker in its transcript")))?, name: r.name.clone() },
            K::NameSpeakersFromScript(n) => {
                let takes = self.scripted_takes(&n.scene, &n.clips)?;
                ensure!(!takes.is_empty(), tx!("no take is lined up with the script: its speakers are named once it is"));
                Job::ByScript { takes: takes.into_iter().flat_map(|t| t.stretches).collect(), dry: n.dry_run, step: true }
            }
            K::UndoWordFix(u) => {
                if u.redo {
                    Job::Redo
                } else {
                    Job::Undo
                }
            }
            _ => bail!(tx!("not a transcript fix")),
        })
    }

    /// A fixing command given to the fixes' thread (finish_word_fixes answers it), or
    /// answered at once when it is refused.
    pub(super) fn start_word_fix(&mut self, kind: &K, name: &'static str, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) {
        let asked = self.word_fix_job(kind).and_then(|job| self.fixer.as_ref().ok_or_else(|| anyhow!(tx!("transcripts cannot be fixed: the engine's log says why")))?.ask(job));
        match asked {
            Ok(rx) => self.fix_asks.push(FixAsk { rx, id, client, name, reply }),
            Err(e) => self.answer(reply, client, id, name, Err(e)),
        }
    }

    /// The fixes made since last looked: each command answered.
    pub(super) fn finish_word_fixes(&mut self) {
        let mut k = 0;
        while k < self.fix_asks.len() {
            let got = match self.fix_asks[k].rx.try_recv() {
                Ok(r) => r,
                Err(TryRecvError::Empty) => {
                    k += 1;
                    continue;
                }
                Err(TryRecvError::Disconnected) => Err(anyhow!(tx!("the fix was not made"))),
            };
            let a = self.fix_asks.remove(k);
            // The fix waited for its transcripts to be indexed again: the scenes with a
            // take of them are marked before it is answered.
            if let Some(changed) = self.word_index.as_ref().map(|ix| ix.take_changed())
                && !changed.is_empty()
            {
                self.line_up_media_changed(&changed);
            }
            self.answer(a.reply, a.client, a.id, a.name, got.map(|v| (0, v.to_string())));
        }
    }

    /// GetWordFixes' answer.
    pub(super) fn word_fixes_json(&self) -> Value {
        let (undo, redo) = self.fixer.as_ref().map(|f| f.labels()).unwrap_or_default();
        serde_json::json!({"undo": undo, "redo": redo})
    }
}
