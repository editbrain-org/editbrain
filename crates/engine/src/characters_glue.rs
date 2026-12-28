//! Characters and performance search asked of the engine (characters.rs,
//! performances.rs). What they read is in libraries, which may be on shared storage:
//! the engine's thread takes what is needed of the project (the people, the clips, a
//! sequence's items), a thread of its own reads the faces, the transcripts and the
//! sound, and the query or command is answered when it is done, the engine serving
//! everything else meanwhile.

use text::{tx, tx_later, txn};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;
use std::sync::atomic::Ordering;
use std::sync::mpsc::{Receiver, Sender, TryRecvError};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K, query, query_reply, server_message};
use audio::source::TrackSource;
use serde_json::{Value, json};

use super::Controller;
use crate::characters::{self as ch, Cast, F, Looking};
use crate::edit_list::{self as el, Of};
use crate::performances as pf;

const CLIP: &str = "editbrain.clip";
const NAME: &str = "editbrain.name";
const MARKER_COLOUR: &str = "cyan";

/// A query's answer worked out on a thread of its own.
pub(super) type Aside = Box<dyn FnOnce() -> Result<query_reply::Kind> + Send>;

/// Whether a query is answered on a thread of its own (`Controller::aside`).
pub(super) fn is_aside(kind: &query::Kind) -> bool {
    use query::Kind as Q;
    matches!(kind, Q::Transcript(_) | Q::InView(_) | Q::PersonPicture(_) | Q::TakeShots(_) | Q::FindShots(_) | Q::ClipCharacters(_) | Q::OnScreen(_) | Q::ScreenTime(_) | Q::FindReadings(_) | Q::ScriptSaid(_) | Q::DialogueLine(_) | Q::Voices(_) | Q::QuoteVoice(_) | Q::Generators(_) | Q::QuoteGenerate(_) | Q::GeneratePlan(_) | Q::Generated(_) | Q::TitleFiles(_) | Q::RunTitleScripts(_) | Q::Credits(_) | Q::FindFootage(_))
}

/// The name of a command answered once a thread of its own has done its reading, as
/// the stream says it.
pub(super) fn aside_name(kind: &K) -> Option<&'static str> {
    Some(match kind {
        K::MakePersonPicture(_) => "make_person_picture",
        K::RefreshGenerateModels(_) => "refresh_generate_models",
        K::NameVoice(_) => "name_voice",
        K::CutReadings(_) => "cut_readings",
        K::TryReading(_) => "try_reading",
        _ => return None,
    })
}

/// A reading to cut in, as far as the engine's thread can say.
struct Placing {
    clip: u64,
    name: String,
    start: i64,
    end: i64,
    /// The take's length, 0 if not known.
    length: i64,
    /// The source tracks to cut in.
    picture: Vec<String>,
    sound: Vec<String>,
    /// Its sound to compare with the cut's, at its clip gain.
    heard: Option<(TrackSource, f32)>,
}

/// What CutReadings does once the readings' sound is compared.
struct Cut {
    sequence: u64,
    frame: i64,
    /// How many readings were chosen.
    chosen: usize,
    /// Only how each lines up is answered.
    dry: bool,
    /// The cut's first marked word's start.
    t0: i64,
    head: i64,
    tail: i64,
    placings: Vec<Placing>,
}

enum Stage {
    /// MakePersonPicture: the picture being made.
    Answer(Receiver<Result<Value>>),
    /// NameVoice: the takes being found; then their speakers being named.
    Voices(Receiver<Result<Vec<(String, usize)>>>, String, bool),
    Naming(Vec<Receiver<Result<Value>>>, Vec<(String, usize)>, usize),
    /// CutReadings: each reading's (slip, how well it matched) being worked out.
    Slips(Receiver<Vec<(i64, f64)>>, Box<Cut>),
    /// TryReading: the reading's (slip, how well it matched) being worked out.
    Trying(Receiver<Vec<(i64, f64)>>, Box<Try>),
}

/// What TryReading does once the reading's sound is compared.
struct Try {
    sequence: u64,
    frame: i64,
    clip: u64,
    name: String,
    /// The reading's first word's start, in its take.
    start: i64,
    /// The marks round the cut's own reading, and its first word's start.
    mark_in: i64,
    mark_out: i64,
    first: i64,
    /// The take's tracks put in, each onto the record track the cut's reading uses.
    patch: BTreeMap<String, u64>,
    /// Frames its start and its end are moved later.
    start_later: i64,
    end_later: i64,
}

/// A command waiting for a thread of its own.
pub struct AsideAsk {
    id: u64,
    client: u64,
    name: &'static str,
    reply: Option<Sender<v1::ServerMessage>>,
    stage: Stage,
}

/// A sound's loudness across [from, to) (flicks), a column every step, from the samples
/// themselves: of lanes mixed as a track's waveform is, each at its gain.
fn heard(lanes: &[(TrackSource, f32)], from: i64, to: i64) -> Option<(Vec<f64>, Vec<f64>)> {
    use timeline::time::FLICKS_PER_SAMPLE;
    let width = (((to - from) / pf::STEP).max(4)) as usize;
    let to = from + width as i64 * pf::STEP;
    let (a, b) = (from as f64 / FLICKS_PER_SAMPLE as f64, to as f64 / FLICKS_PER_SAMPLE as f64);
    let mut wave = crate::waveform::Wave { min: vec![0.0; width], max: vec![0.0; width], pending: Vec::new() };
    for (src, gain) in lanes {
        wave.merge(crate::waveform::wave_exact(src, a, b, width).ok()?, &vec![*gain; width]);
    }
    pf::loudness(&wave.min, &wave.max)
}

impl Controller {
    pub(super) fn people_value(&self) -> Value {
        self.editing.view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY).unwrap_or_else(crate::faces::no_people)
    }

    fn keep_people(&mut self, people: Value) -> Result<()> {
        self.editing.set_view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY, people)
    }

    /// The open project's file, which its caches on this machine are named by.
    /// What this machine's caches keep of the open project under (a person's bigger
    /// picture, the takes' shots): its id, so a new project made where another was has
    /// none of the other's.
    fn open_key(&self) -> Result<String> {
        ensure!(self.editing.path().is_some(), tx!("no project is open"));
        Ok(self.editing.uid().unwrap_or_else(|| self.project_key()))
    }

    // The people's own fields.

    /// SetCharacter.
    pub(super) fn set_character(&mut self, c: &v1::SetCharacter) -> Result<(u64, String)> {
        self.editing.model()?;
        let mut people = self.people_value();
        let characters = || -> Vec<Value> { ch::characters(&people, false) };
        let id = |p: &Value| p["id"].as_i64();
        let mut n = 0;
        match c.fewer_takes {
            Some(takes) => {
                ensure!(c.ids.is_empty() && !c.only, tx!("fewer_takes is in place of ids"));
                let few: Vec<i64> = characters().iter().filter(|p| (p["media"].as_array().map_or(0, Vec::len) as u32) < takes).filter_map(id).collect();
                n += ch::change(&mut people, &few, c.actor.as_deref(), Some(c.hidden.unwrap_or(true)))?;
            }
            None if c.only => {
                ensure!(c.hidden != Some(true), tx!("only keeps these as characters: hidden is false"));
                let rest: Vec<i64> = characters().iter().filter_map(id).filter(|p| !c.ids.contains(p)).collect();
                n += ch::change(&mut people, &c.ids, c.actor.as_deref(), Some(false))?;
                n += ch::change(&mut people, &rest, None, Some(true))?;
            }
            None => n += ch::change(&mut people, &c.ids, c.actor.as_deref(), c.hidden)?,
        }
        if let Some(name) = c.name.as_deref().map(str::trim).filter(|n| !n.is_empty()) {
            ensure!(c.ids.len() == 1 && c.fewer_takes.is_none() && !c.only, tx!("a name is one person's: one id"));
            ensure!(crate::faces::rename(&mut people, c.ids[0], name), tx!("the project has no person {id}", id = c.ids[0]));
            n += 1;
        }
        if c.rule_share.is_some() || c.rule_takes.is_some() {
            ensure!(c.ids.is_empty() && c.fewer_takes.is_none() && !c.only && c.hidden.is_none() && c.actor.is_none(), tx!("the rule is set by itself"));
            let was = ch::characters(&people, false).len();
            if ch::set_rule(&mut people, c.rule_share, c.rule_takes)? {
                n += 1;
            }
            let now = ch::characters(&people, false).len();
            if n > 0 && !c.dry_run {
                self.keep_people(people.clone())?;
            }
            return Ok((0, json!({"changed": n, "characters": now, "were": was, "rule": ch::Line::of(&people).json()}).to_string()));
        }
        if n > 0 && !c.dry_run {
            self.keep_people(people)?;
        }
        Ok((0, json!({"changed": n}).to_string()))
    }

    /// FixShot.
    pub(super) fn fix_shot(&mut self, f: &v1::FixShot) -> Result<(u64, String)> {
        self.editing.model()?;
        ensure!(f.media.contains('#'), tx!("{media}: not a media key", media = f.media));
        let mut people = self.people_value();
        ch::fix(&mut people, &f.media, f.from, f.to, &f.shot)?;
        self.keep_people(people)?;
        Ok((0, String::new()))
    }

    /// KeepShotsAsBin.
    pub(super) fn keep_shots_as_bin(&mut self, k: &v1::KeepShotsAsBin) -> Result<(u64, String)> {
        ensure!(!k.takes.is_empty(), tx!("no takes to keep"));
        let name = if k.name.trim().is_empty() { "Found" } else { k.name.trim() }.to_string();
        let flicks = |secs: f64| (secs * F as f64).round_ties_even() as i64;
        let cast = Cast::of(&self.people_value());
        for m in k.takes.iter().flat_map(|t| &t.matches) {
            ensure!(m.size.is_empty() || ch::is_size(&m.size), tx!("no size called {size}", size = m.size));
            ensure!(ch::is_count(&m.count), tx!("no count called {count}", count = m.count));
        }
        let bin = self.one_step(&tx!("Keep {name} as a bin").shown(), |c| {
            let props = json!({NAME: name, "editbrain.contents": k.takes.iter().map(|t| t.clip).collect::<Vec<_>>()});
            let bin = c.sub(K::AddObject(v1::AddObject { kind: "editbrain.bin".into(), props_json: props.to_string(), label: String::new() }))?.0;
            for t in &k.takes {
                let Some(first) = t.matches.first() else { continue };
                c.sub(K::SetMarks(v1::SetMarks { target: t.clip, r#in: Some(flicks(first.from)), out: Some(flicks(first.to)), clear_in: false, clear_out: false }))?;
                let there: BTreeSet<i64> = c.markers(0, t.clip).map(|m| m["markers"].as_array().into_iter().flatten().map(|m| m["at"].as_i64().unwrap_or(0)).collect()).unwrap_or_default();
                for m in &t.matches {
                    let at = flicks(m.from);
                    if !there.contains(&at) {
                        let name = ch::match_label(&m.people, Some(m.size.as_str()).filter(|z| !z.is_empty()), &m.count, m.from, m.to, &cast);
                        c.sub(K::AddMarker(v1::AddMarker { target: t.clip, at, colour: MARKER_COLOUR.into(), name, note: String::new(), label: String::new() }))?;
                    }
                }
            }
            Ok(bin)
        })?;
        Ok((bin, String::new()))
    }

    // Commands answered once a thread has done their reading.

    /// A command given to a thread of its own (finish_asides answers it), or answered
    /// at once when it is refused.
    pub(super) fn start_aside_command(&mut self, kind: &K, name: &'static str, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) {
        let stage = match kind {
            K::MakePersonPicture(m) => self.start_picture(m),
            K::RefreshGenerateModels(_) => self.start_models(),
            K::NameVoice(n) => self.start_voice(n),
            K::CutReadings(c) => self.start_cut(c),
            K::TryReading(t) => self.start_try(t),
            _ => Err(anyhow!(tx!("not a command of this kind"))),
        };
        match stage {
            Ok(stage) => self.aside_asks.push(AsideAsk { id, client, name, reply, stage }),
            Err(e) => self.answer(reply, client, id, name, Err(e)),
        }
    }

    fn start_picture(&mut self, m: &v1::MakePersonPicture) -> Result<Stage> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        let medias = cast.media.get(&m.id).cloned().ok_or_else(|| anyhow!(tx!("the project has no person {id}", id = m.id)))?;
        let id = m.id;
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::Builder::new().name("person picture".into()).spawn(move || {
            let _ = tx.send(ch::make_picture(&project, id, &medias).map(|made| json!({"made": made})));
        })?;
        Ok(Stage::Answer(rx))
    }

    /// RefreshGenerateModels: the worker reads the list again, on a thread of its own.
    fn start_models(&mut self) -> Result<Stage> {
        let facts = self.generation_facts();
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::Builder::new().name("generate models".into()).spawn(move || {
            let _ = tx.send(facts.refresh_models());
        })?;
        Ok(Stage::Answer(rx))
    }

    fn start_voice(&mut self, n: &v1::NameVoice) -> Result<Stage> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        let name = cast.names.get(&n.id).cloned().ok_or_else(|| anyhow!(tx!("the project has no person {id}", id = n.id)))?;
        let id = n.id;
        let (tx, rx) = std::sync::mpsc::channel();
        // Someone not yet named names no voice.
        let numbered = name.starts_with("Person ");
        std::thread::Builder::new().name("name voice".into()).spawn(move || {
            let _ = tx.send(Ok(if numbered { Vec::new() } else { ch::voice_takes(&project, &cast, id) }));
        })?;
        Ok(Stage::Voices(rx, name, n.dry_run))
    }

    /// The commands whose threads are done: each carried on with, or answered.
    pub(super) fn finish_asides(&mut self) {
        let mut k = 0;
        while k < self.aside_asks.len() {
            let gone = || anyhow!(tx!("the work was not done"));
            let next: Option<std::result::Result<Stage, Result<(u64, String)>>> = match &mut self.aside_asks[k].stage {
                Stage::Answer(rx) => match rx.try_recv() {
                    Ok(r) => Some(Err(r.map(|v| (0, v.to_string())))),
                    Err(TryRecvError::Empty) => None,
                    Err(TryRecvError::Disconnected) => Some(Err(Err(gone()))),
                },
                Stage::Voices(rx, name, dry) => match rx.try_recv() {
                    Ok(Ok(takes)) if *dry || takes.is_empty() => Some(Err(Ok((0, json!({"takes": takes, "named": 0}).to_string())))),
                    Ok(Ok(takes)) => Some(match &self.fixer {
                        None => Err(Err(anyhow!(tx!("transcripts cannot be fixed: the engine's log says why")))),
                        Some(fixer) => {
                            let asked: Vec<_> = takes.iter().filter_map(|(media, index)| fixer.ask(crate::word_fixes::Job::Rename { media: media.clone(), index: *index, name: name.clone() }).ok()).collect();
                            Ok(Stage::Naming(asked, takes, 0))
                        }
                    }),
                    Ok(Err(e)) => Some(Err(Err(e))),
                    Err(TryRecvError::Empty) => None,
                    Err(TryRecvError::Disconnected) => Some(Err(Err(gone()))),
                },
                Stage::Naming(asked, takes, named) => {
                    // A transcript that changed meanwhile is not named, and not counted.
                    asked.retain(|rx| match rx.try_recv() {
                        Ok(r) => {
                            *named += r.is_ok() as usize;
                            false
                        }
                        Err(TryRecvError::Empty) => true,
                        Err(TryRecvError::Disconnected) => false,
                    });
                    asked.is_empty().then(|| Err(Ok((0, json!({"takes": takes, "named": named}).to_string()))))
                }
                Stage::Slips(rx, _) => match rx.try_recv() {
                    Ok(slips) => {
                        let a = self.aside_asks.remove(k);
                        let Stage::Slips(_, cut) = a.stage else { unreachable!("just matched") };
                        self.client = a.client;
                        self.editing.client = a.client;
                        let out = self.place_readings(*cut, &slips);
                        self.publish();
                        self.answer(a.reply, a.client, a.id, a.name, out);
                        continue;
                    }
                    Err(TryRecvError::Empty) => None,
                    Err(TryRecvError::Disconnected) => Some(Err(Err(gone()))),
                },
                Stage::Trying(rx, _) => match rx.try_recv() {
                    Ok(slips) => {
                        let a = self.aside_asks.remove(k);
                        let Stage::Trying(_, tried) = a.stage else { unreachable!("just matched") };
                        self.client = a.client;
                        self.editing.client = a.client;
                        let out = self.place_try(*tried, slips.first().copied().unwrap_or((0, 0.0)));
                        self.publish();
                        self.answer(a.reply, a.client, a.id, a.name, out);
                        continue;
                    }
                    Err(TryRecvError::Empty) => None,
                    Err(TryRecvError::Disconnected) => Some(Err(Err(gone()))),
                },
            };
            match next {
                None => k += 1,
                Some(Ok(stage)) => self.aside_asks[k].stage = stage,
                Some(Err(out)) => {
                    let a = self.aside_asks.remove(k);
                    self.answer(a.reply, a.client, a.id, a.name, out);
                }
            }
        }
    }

    // Queries answered on a thread of their own.

    /// `job` run on a thread of its own, the query answered with what it gives.
    pub(super) fn run_aside(&mut self, id: u64, reply: Option<Sender<v1::ServerMessage>>, job: Aside) {
        let send = move |r: Result<query_reply::Kind>| {
            let (kind, error) = match r {
                Ok(k) => (Some(k), Default::default()),
                Err(e) => (None, crate::controller::both(&e)),
            };
            if let Some(tx) = reply {
                let _ = tx.send(v1::ServerMessage { kind: Some(server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })) });
            }
        };
        // The thread's own copy of the answer's way back, so one that cannot start still answers.
        let send = Arc::new(std::sync::Mutex::new(Some(send)));
        let theirs = send.clone();
        let started = std::thread::Builder::new().name("look aside".into()).spawn(move || {
            let r = job();
            if let Some(send) = theirs.lock().unwrap().take() {
                send(r);
            }
        });
        if let Err(e) = started
            && let Some(send) = send.lock().unwrap().take()
        {
            send(Err(anyhow!("no thread for it: {e}")));  // not text
        }
    }

    /// A look that reads many takes, told in status until it is over.
    fn look(&mut self, what: &'static str) -> Arc<Looking> {
        let l = Looking::new(what);
        self.looks.push(l.clone());
        l
    }

    /// Status's looking: the first of the looks still going.
    pub(super) fn looking(&mut self) -> Option<v1::LookProgress> {
        self.looks.retain(|l| !l.over.load(Ordering::Relaxed));
        let l = self.looks.first()?;
        Some(v1::LookProgress { what: l.what.into(), done: l.done.load(Ordering::Relaxed), total: l.total.load(Ordering::Relaxed) })
    }

    /// Every clip of the project, as GetObjects gives them.
    pub(super) fn every_clip(&mut self) -> Result<Vec<Value>> {
        Ok(serde_json::from_str(&self.editing.objects(&[CLIP.to_string()], &[])?.json)?)
    }

    fn clips_by_id(&mut self, ids: &[u64]) -> Result<Vec<Value>> {
        if ids.is_empty() {
            return Ok(Vec::new());
        }
        Ok(serde_json::from_str(&self.editing.objects(&[], ids)?.json)?)
    }

    /// GetCharacters' answer: nothing of it is read from a library.
    pub(super) fn characters_json(&mut self, q: &v1::GetCharacters) -> Result<Value> {
        self.editing.model()?;
        let people = self.people_value();
        let all = people["people"].as_array().map(Vec::as_slice).unwrap_or_default();
        let seen = |p: &Value| p["n"].as_i64().unwrap_or(0) >= ch::SHOWN;
        let line = ch::Line::of(&people);
        let mut out = json!({"characters": ch::characters(&people, q.everyone), "seen_least": ch::SHOWN, "few": all.iter().filter(|p| !seen(p)).count(),
                             "not_characters": all.iter().filter(|p| seen(p) && line.standing(p) == "not").count(),
                             "occasional": all.iter().filter(|p| seen(p) && line.standing(p) == "occasional").count(), "rule": line.json()});
        if q.people {
            out["people"] = all.iter().map(|p| json!({"id": p["id"], "name": p["name"], "n": p["n"], "face": p["face"], "media": p["media"]})).collect();
        }
        if q.scenes {
            out["scenes"] = json!(ch::scenes(&ch::pool(&self.every_clip()?, &[])));
        }
        if q.script_names {
            let script = self.script_json(&v1::GetScript { scene: String::new(), lines: true })?;
            out["script_names"] = json!(ch::script_names(script["scenes"].as_array().map(Vec::as_slice).unwrap_or_default()));
        }
        Ok(out)
    }

    /// GetInView: (the file, from and to in seconds into it).
    fn view_span(&mut self, q: &v1::GetInView) -> Result<(String, f64, f64)> {
        if q.item == 0 {
            ensure!(q.media.contains('#'), tx!("name a media key or a sequence item"));
            return Ok((q.media.clone(), q.from, q.to));
        }
        let p = self.editing.model()?;
        let (_, it) = p.item(q.item)?;
        let (media, _, offset) = p.resolve_item(it)?.ok_or_else(|| anyhow!(tx!("item {item} plays no file", item = q.item)))?;
        let (a, b) = if q.item_from == 0 && q.item_to == 0 { (it.start, it.end()) } else { (q.item_from, q.item_to) };
        let secs = |t: i64| (t - it.start + it.source_in + offset) as f64 / F as f64;
        Ok((media, secs(a), secs(b)))
    }

    pub(super) fn in_view_job(&mut self, q: &v1::GetInView) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        let (media, from, to) = self.view_span(q)?;
        let cast = Cast::of(&self.people_value());
        Ok(move || {
            let take = ch::load(&media);
            let mut v = ch::in_view(take.as_deref(), from, to);
            let shot = if take.is_some() { ch::shots_of(&project, std::slice::from_ref(&media), &cast.hidden, None).get(&media).and_then(|sh| ch::in_take(sh, &cast.fixed[&media], from, to)) } else { None };
            v["shot"] = shot.as_ref().map_or(Value::Null, ch::shot_json);
            v["media"] = json!(media);
            v["from"] = json!(from);
            v["to"] = json!(to);
            Ok(v)
        })
    }

    pub(super) fn person_picture_job(&mut self, q: &v1::GetPersonPicture) -> Result<impl FnOnce() -> Result<v1::PersonPicture> + Send + use<>> {
        let project = self.open_key()?;
        let people = self.people_value();
        let face = people["people"].as_array().into_iter().flatten().find(|p| p["id"].as_i64() == Some(q.id)).map(|p| p["face"].clone()).ok_or_else(|| anyhow!(tx!("the project has no person {id}", id = q.id)))?;
        let (id, small) = (q.id, q.small);
        Ok(move || {
            let got = if small { ch::crop(&face).map(|b| (b, false)) } else { ch::picture(&project, id, &face) };
            Ok(got.map_or_else(v1::PersonPicture::default, |(jpeg, big)| v1::PersonPicture { jpeg, big }))
        })
    }

    pub(super) fn take_shots_job(&mut self, q: &v1::GetTakeShots) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        let medias = q.media.clone();
        let looking = self.look("shots");
        Ok(move || {
            let got = ch::shots_of(&project, &medias, &cast.hidden, Some(&looking));
            looking.over.store(true, Ordering::Relaxed);
            let out: BTreeMap<String, Value> = got
                .into_iter()
                .map(|(m, sh)| {
                    let stretches: Vec<Value> = ch::fixed(&sh.stretches, &cast.fixed[&m])
                        .iter()
                        .map(|s| {
                            let mut v = json!(s);
                            v["label"] = json!(ch::match_label(&s.people, s.size.as_deref(), &s.count, s.t0, s.t1, &cast));
                            v
                        })
                        .collect();
                    (m, json!({"stretches": stretches, "reframes": sh.reframes, "move": sh.moves, "duration": sh.duration}))
                })
                .collect();
            Ok(json!(out))
        })
    }

    pub(super) fn find_shots_job(&mut self, q: &v1::FindShots) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        ch::check_shots(&q.shots)?;
        ensure!(matches!(q.mode.as_str(), "" | "with" | "any"), tx!("mode is \"with\" or \"any\", not \"{mode}\"", mode = q.mode));
        ensure!(matches!(q.camera.as_str(), "" | "on" | "speaking" | "off"), tx!("camera is \"\", \"speaking\" or \"off\", not \"{camera}\"", camera = q.camera));
        let who = q.who.iter().map(|w| cast.character(w)).collect::<Result<Vec<_>>>()?;
        let ask = ch::Ask { who, mode: if q.mode.is_empty() { "with".into() } else { q.mode.clone() }, scenes: q.scenes.clone(), shots: q.shots.clone(), reframes: q.reframes, camera: q.camera.clone() };
        let (pool, looking) = if q.label_only { (Vec::new(), None) } else { (ch::pool(&self.every_clip()?, &q.scenes), Some(self.look("shots"))) };
        Ok(move || {
            let Some(looking) = looking else { return Ok(json!({"label": ch::label(&ask, &cast)})) };
            let got = ch::find(&project, &pool, &cast, &ask, Some(&looking));
            looking.over.store(true, Ordering::Relaxed);
            Ok(got)
        })
    }

    pub(super) fn clip_characters_job(&mut self, q: &v1::GetClipCharacters) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        let clips: Vec<Value> = self.clips_by_id(&q.clips)?.into_iter().filter(|o| o["kind"] == CLIP).collect();
        let parent = |o: &Value| o["props"]["editbrain.subclip_of"].as_u64().filter(|p| *p != 0);
        let parents: Vec<u64> = clips.iter().filter_map(parent).collect::<BTreeSet<_>>().into_iter().collect();
        let of: BTreeMap<u64, Value> = self.clips_by_id(&parents)?.into_iter().filter_map(|o| Some((o["id"].as_u64()?, o["props"].clone()))).collect();
        // (clip, its picture's file, the part of it the clip plays in seconds)
        let mut rows: Vec<(u64, Option<String>, f64, f64)> = Vec::new();
        for o in &clips {
            let Some(id) = o["id"].as_u64() else { continue };
            match parent(o) {
                Some(p) => {
                    let range = &o["props"]["editbrain.range"];
                    let (start, dur) = (range[0].as_i64().unwrap_or(0), range[1].as_i64().unwrap_or(0));
                    rows.push((id, of.get(&p).and_then(ch::picture_media), start as f64 / F as f64, (start + dur) as f64 / F as f64));
                }
                None => rows.push((id, ch::picture_media(&o["props"]), 0.0, f64::INFINITY)),
            }
        }
        Ok(move || {
            let medias: Vec<String> = rows.iter().filter_map(|r| r.1.clone()).collect();
            let got = ch::shots_of(&project, &medias, &cast.hidden, None);
            let mut out = BTreeMap::new();
            for (id, media, a, b) in rows {
                let (who, shots) = match media.as_ref().and_then(|m| got.get(m).map(|sh| (m, sh))) {
                    Some((m, sh)) => {
                        let inside: Vec<ch::Stretch> = ch::fixed(&sh.stretches, &cast.fixed[m]).into_iter().filter(|s| s.t1.min(b) - s.t0.max(a) > 0.0).collect();
                        ch::said(&inside, &cast)
                    }
                    None => (String::new(), String::new()),
                };
                out.insert(id.to_string(), json!({"characters": who, "shots": shots}));
            }
            Ok(json!(out))
        })
    }

    /// A sequence's items as a look needs them.
    fn played(&mut self, sequence: u64) -> Result<(Vec<Vec<ch::Played>>, Vec<Vec<ch::Played>>)> {
        let tl: Value = serde_json::from_str(&self.editing.timeline(sequence, 0, 0, &[], &[], false)?.json)?;
        let (mut pics, sound) = ch::played(&tl);
        for it in pics.iter_mut().flatten().filter(|it| it.clip != 0) {
            it.name = self.clip_name(it.clip);
        }
        Ok((pics, sound))
    }

    pub(super) fn on_screen_job(&mut self, q: &v1::GetOnScreen) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        let (pics, _) = self.played(q.sequence)?;
        let at = q.at;
        Ok(move || Ok(ch::on_screen(&project, &pics, at, &cast)))
    }

    pub(super) fn screen_time_job(&mut self, q: &v1::GetScreenTime) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        let cast = Cast::of(&self.people_value());
        let (pics, sound) = self.played(q.sequence)?;
        let looking = self.look("shots");
        Ok(move || {
            let got = ch::screen_time(&project, &pics, &sound, &cast, Some(&looking));
            looking.over.store(true, Ordering::Relaxed);
            Ok(got)
        })
    }

    // Performance search.

    /// The words between a sequence's marks (or between `within`'s two places, the marks
    /// left alone), from the sound track with the most words there: FindReadings'
    /// "marked". An error says what is missing.
    fn marked(&mut self, sequence: u64, within: Option<(i64, i64)>) -> Result<Value> {
        let (mi, mo) = match within {
            Some((a, b)) => {
                ensure!(b > a, tx!("within_to is after within_from"));
                (a, b)
            }
            None => {
                let (mi, mo) = self.editing.marks(sequence)?;
                let (Some(mi), Some(mo)) = (mi, mo) else { bail!(tx!("Mark in and out round the words in the cut first")) };
                ensure!(mo > mi, tx!("Mark in and out round the words in the cut first"));
                (mi, mo)
            }
        };
        let place = if within.is_some() { "there" } else { "between the marks" };
        let find = self.find_transcript();
        let p = self.editing.model()?;
        let (track, rows, trs) = el::words(p, &find, Of::Sequence(sequence), Some((mi, mo)))?;
        let Some(track) = track else {
            if el::words(p, &find, Of::Sequence(sequence), None)?.0.is_none() {
                bail!(tx!("Nothing in this sequence is transcribed"));
            }
            bail!(if place == "there" { tx!("No words are said there") } else { tx!("No words are said between the marks") });
        };
        let inside: Vec<&el::Row> = rows
            .iter()
            .filter(|r| (mi..mo).contains(&((r.start + r.end) / 2)))
            .filter(|r| {
                let w = &trs[&r.media].words[r.index];
                w.said && !crate::word_index::token(&w.text).is_empty()
            })
            .collect();
        let (Some(first), Some(last)) = (inside.first(), inside.last()) else { bail!(if place == "there" { tx!("No words are said there") } else { tx!("No words are said between the marks") }) };
        let clip = first.item.and_then(|i| p.item(i).ok()).and_then(|(_, it)| match &it.source {
            timeline::Source::Clip { clip, .. } => Some(*clip),
            _ => None,
        });
        let Some(clip) = clip.filter(|c| *c != 0) else { bail!(if place == "there" { tx!("The words there aren't from a take") } else { tx!("The words between the marks aren't from a take") }) };
        let name = self.clip_name(clip);
        // The take's tracks the cut uses where the words are: so do the takes cut in.
        let mut used = Vec::new();
        for t in &p.sequence(sequence)?.tracks {
            for x in &t.items {
                if let timeline::Source::Clip { clip: c, track: source_track } = &x.source
                    && *c == clip
                    && x.start <= first.start
                    && first.start < x.end()
                {
                    used.push(json!({"kind": t.kind, "track": t.id, "source_track": source_track}));
                }
            }
        }
        let text = |r: &el::Row| trs[&r.media].words[r.index].text.clone();
        let said = inside.iter().map(|r| text(r)).collect::<Vec<_>>().join(" ");
        let (scene, setup, _) = ch::slate(&name);
        Ok(json!({
            "sequence": sequence, "in": mi, "out": mo, "text": said, "tokens": crate::word_index::tokens(&said), "start": first.start, "end": last.end,
            "clip": clip, "name": name, "scene": scene, "setup": setup, "track": track, "source_tracks": used,
            "speaker": trs[&first.media].speaker(first.index).unwrap_or(""),
            "rows": inside.iter().map(|r| json!({"media": r.media, "index": r.index, "start": r.start, "end": r.end, "item": r.item, "text": text(r)})).collect::<Vec<_>>(),
        }))
    }

    pub(super) fn find_readings_job(&mut self, q: &v1::FindReadings) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let project = self.open_key()?;
        ensure!(matches!(q.scope.as_str(), "" | "setup" | "scene" | "project" | "none"), tx!("scope is \"setup\", \"scene\" or \"project\", not \"{scope}\"", scope = q.scope));
        ensure!(matches!(q.camera.as_str(), "" | "both" | "on" | "off"), tx!("camera is \"both\", \"on\" or \"off\", not \"{camera}\"", camera = q.camera));
        ch::check_shots(&q.shots)?;
        let sequence = if q.sequence != 0 { q.sequence } else { self.record_monitor_sequence() };
        ensure!(sequence != 0, tx!("Load a sequence in the record monitor first"));
        ensure!(q.within_from.is_some() == q.within_to.is_some(), tx!("within_from and within_to go together"));
        let within = q.within_from.zip(q.within_to);
        let marked: Value = if q.marked_json.trim().is_empty() { self.marked(sequence, within)? } else { serde_json::from_str(&q.marked_json).map_err(|e| anyhow!(tx!("marked_json: {e}")))? };
        let scope = if q.scope.is_empty() { "scene" } else { q.scope.as_str() };
        // The clips to look in: those of the marked take's setup, its scene, or all.
        let mut pool = Vec::new();
        if scope != "none" {
            let (scene, setup) = (marked["scene"].as_str().unwrap_or("").to_owned(), marked["setup"].as_str().unwrap_or("").to_owned());
            let clips = self.every_clip()?;
            let looked: Vec<(u64, &str)> = clips
                .iter()
                .filter_map(|o| Some((o["id"].as_u64()?, o["props"][NAME].as_str().unwrap_or(""))))
                .filter(|(_, name)| {
                    let (sc, su, _) = ch::slate(name);
                    scope == "project" || (scope == "setup" && su == setup) || (scope == "scene" && sc == scene)
                })
                .collect();
            // Those in bins not read too, from the index rows: no bin is read for it.
            let p = self.editing.model_with(&looked.iter().map(|(clip, _)| *clip).collect::<Vec<_>>())?;
            for (clip, name) in looked {
                // One that plays no sound (or is offline) has no words.
                if let Ok(sound) = el::clip_sound(&p, clip) {
                    pool.push(pf::Sounded { clip, name: name.to_owned(), sound });
                }
            }
        }
        let want = pf::Wanted {
            tokens: marked["tokens"].as_array().into_iter().flatten().filter_map(|t| t.as_str().map(str::to_owned)).collect(),
            start: marked["start"].as_i64().unwrap_or(0),
            end: marked["end"].as_i64().unwrap_or(0),
            clip: marked["clip"].as_u64().unwrap_or(0),
            in_cut: marked["rows"].as_array().into_iter().flatten().filter_map(|r| Some((r["media"].as_str()?.to_owned(), r["index"].as_u64()? as usize))).collect(),
        };
        let cast = Cast::of(&self.people_value());
        let scripted = self.script_speakers();
        let filters = pf::Filters { camera: if q.camera.is_empty() { "both".into() } else { q.camera.clone() }, shots: q.shots.clone(), who: q.who.clone() };
        let close = q.close.unwrap_or(true);
        let looking = self.look("readings");
        Ok(move || {
            let mut found = pf::search(&want, &pool, close, &ch::transcript, &|done, total| looking.at(done, total));
            let (unread, unsaid) = pf::filter(&mut found, &filters, &cast, &scripted, &|medias| ch::shots_of(&project, medias, &cast.hidden, None));
            looking.over.store(true, Ordering::Relaxed);
            Ok(json!({"marked": marked, "readings": found, "unread": unread, "unread_speaker": unsaid}))
        })
    }

    /// CutReadings: what is to place taken from the project, the readings' sound given
    /// to a thread to compare with the cut's.
    fn start_cut(&mut self, c: &v1::CutReadings) -> Result<Stage> {
        ensure!(!c.readings.is_empty(), tx!("Choose the takes to cut in"));
        ensure!(matches!(c.what.as_str(), "" | "both" | "picture" | "sound"), tx!("what is \"both\", \"picture\" or \"sound\", not \"{what}\"", what = c.what));
        let sequence = if c.sequence != 0 { c.sequence } else { self.record_monitor_sequence() };
        ensure!(sequence != 0, tx!("Load a sequence in the record monitor to cut into"));
        self.editing.ensure_named(&format!("{:?} {sequence}", c.readings), false)?;
        let marked: Value = if c.marked_json.trim().is_empty() { self.marked(sequence, None)? } else { serde_json::from_str(&c.marked_json).map_err(|e| anyhow!(tx!("marked_json: {e}")))? };
        let (t0, t1, track) = (marked["start"].as_i64().unwrap_or(0), marked["end"].as_i64().unwrap_or(0), marked["track"].as_u64().unwrap_or(0));
        ensure!(t1 > t0, tx!("marked_json names no words"));
        let frame = self.editing.model()?.sequence(sequence)?.frame();
        let used = |kind: &str, least: &str| -> Vec<String> {
            let got: BTreeSet<String> = marked["source_tracks"].as_array().into_iter().flatten().filter(|u| u["kind"] == kind).filter_map(|u| u["source_track"].as_str().filter(|t| !t.is_empty()).map(str::to_owned)).collect();
            if got.is_empty() { vec![least.to_owned()] } else { got.into_iter().collect() }
        };
        let (v_src, a_src) = (used("Video", "V1"), used("Audio", "A1"));
        let waveforms = c.waveforms.unwrap_or(true);
        let mut placings = Vec::new();
        for rd in &c.readings {
            let info = self.clips_info(&[rd.clip])?.into_iter().next().ok_or_else(|| anyhow!(tx!("no clip {clip}", clip = rd.clip)))?;
            let have: BTreeSet<&str> = info["tracks"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
            let of = |src: &[String], on: bool| -> Vec<String> { if on { src.iter().filter(|n| have.contains(n.as_str())).cloned().collect() } else { Vec::new() } };
            let picture = of(&v_src, matches!(c.what.as_str(), "" | "both" | "picture"));
            let sound = of(&a_src, matches!(c.what.as_str(), "" | "both" | "sound"));
            if picture.is_empty() && sound.is_empty() {
                continue;
            }
            // Lined up by its sound: its first sound track the cut uses, whatever is cut in.
            let heard = match a_src.iter().find(|n| have.contains(n.as_str())) {
                Some(n) if waveforms => self.reading_sound(rd.clip, n, rd.start).ok(),
                _ => None,
            };
            let name = self.clip_name(rd.clip);
            placings.push(Placing { clip: rd.clip, name, start: rd.start, end: rd.end, length: info["length"].as_i64().unwrap_or(0), picture, sound, heard });
        }
        // The cut's own sound there, as its track's waveform is drawn.
        let lanes: Vec<(TrackSource, f32)> = if track != 0 && placings.iter().any(|p| p.heard.is_some()) {
            let p = self.editing.model()?;
            let t = p.track(track)?;
            let frame = p.track_sequence(t.id).and_then(|s| p.sequence(s)).ok().map(|s| s.frame());
            crate::playback::wave_lanes(p, t, frame, &mut self.media).into_iter().map(|(src, gain, _, _)| (src, gain)).collect()
        } else {
            Vec::new()
        };
        let (pad, most) = ((pf::PAD * F as f64) as i64, (pf::SLIP_MOST * F as f64) as i64 / pf::STEP * pf::STEP);
        let (a0, a1) = (t0 - pad, t1 + pad);
        let sounds: Vec<Option<(TrackSource, f32, i64)>> = placings.iter_mut().map(|p| p.heard.take().map(|(src, gain)| (src, gain, p.start))).collect();
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::Builder::new().name("line up readings".into()).spawn(move || {
            let cut = if lanes.is_empty() { None } else { heard(&lanes, a0, a1) };
            let slips = sounds
                .into_iter()
                .map(|s| match (s, &cut) {
                    (Some((src, gain, start)), Some(_)) => pf::line_up(cut.as_ref(), heard(&[(src, gain)], start - pad - most, start + (a1 - t0) + most).as_ref()),
                    _ => (0, 0.0),
                })
                .collect();
            let _ = tx.send(slips);
        })?;
        let (head, tail) = (c.head.map_or(pf::HANDLES.0, i64::from), c.tail.map_or(pf::HANDLES.1, i64::from));
        Ok(Stage::Slips(rx, Box::new(Cut { sequence, frame, chosen: c.readings.len(), dry: c.dry_run, t0, head, tail, placings })))
    }

    /// TryReading: what is to put in taken from the project, the reading's sound given
    /// to a thread to compare with the cut's (unless its slip is said).
    fn start_try(&mut self, t: &v1::TryReading) -> Result<Stage> {
        let rd = t.reading.as_ref().ok_or_else(|| anyhow!(tx!("name the reading to try")))?;
        ensure!(matches!(t.what.as_str(), "" | "both" | "picture" | "sound"), tx!("what is \"both\", \"picture\" or \"sound\", not \"{what}\"", what = t.what));
        let sequence = if t.sequence != 0 { t.sequence } else { self.record_monitor_sequence() };
        ensure!(sequence != 0, tx!("Load a sequence in the record monitor to try it in"));
        self.editing.ensure_named(&format!("{} {sequence}", rd.clip), false)?;
        ensure!(self.editing.in_preview() || !self.editing.in_transaction(), tx!("not inside a transaction: a reading is tried as a preview of its own"));
        let marked: Value = if t.marked_json.trim().is_empty() { self.marked(sequence, None)? } else { serde_json::from_str(&t.marked_json).map_err(|e| anyhow!(tx!("marked_json: {e}")))? };
        let (mark_in, mark_out, first) = (marked["in"].as_i64().unwrap_or(0), marked["out"].as_i64().unwrap_or(0), marked["start"].as_i64().unwrap_or(0));
        ensure!(mark_out > mark_in, tx!("marked_json names no words"));
        let frame = self.editing.model()?.sequence(sequence)?.frame();
        let info = self.clips_info(&[rd.clip])?.into_iter().next().ok_or_else(|| anyhow!(tx!("no clip {clip}", clip = rd.clip)))?;
        let have: BTreeSet<&str> = info["tracks"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
        let on = |kind: &str| matches!((kind, t.what.as_str()), ("Video", "" | "both" | "picture") | ("Audio", "" | "both" | "sound"));
        let patch: BTreeMap<String, u64> = marked["source_tracks"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|u| on(u["kind"].as_str().unwrap_or("")))
            .filter_map(|u| Some((u["source_track"].as_str().filter(|n| have.contains(n))?.to_string(), u["track"].as_u64()?)))
            .collect();
        ensure!(!patch.is_empty(), tx!("nothing to change: the take has none of the picture or sound the cut uses there"));
        let tried = Box::new(Try { sequence, frame, clip: rd.clip, name: self.clip_name(rd.clip), start: rd.start, mark_in, mark_out, first, patch, start_later: i64::from(t.start_later), end_later: i64::from(t.end_later) });
        // Lined up by its sound when its sound goes in, unless how far is said already.
        let sound = tried.patch.keys().any(|n| n.starts_with('A'));
        let rx = match (t.slip, sound) {
            (None, true) => {
                let dry = v1::CutReadings { sequence, readings: vec![*rd], what: String::new(), waveforms: t.waveforms, head: None, tail: None, marked_json: marked.to_string(), dry_run: true };
                match self.start_cut(&dry)? {
                    Stage::Slips(rx, _) => rx,
                    _ => bail!(tx!("the reading's sound was not compared")),
                }
            }
            (slip, _) => {
                let (tx, rx) = std::sync::mpsc::channel();
                let _ = tx.send(vec![(slip.filter(|_| sound).unwrap_or(0), 0.0)]);
                rx
            }
        };
        Ok(Stage::Trying(rx, tried))
    }

    /// The reading put in as a preview: the cut's own stretch taken out of every picture
    /// and sound track not locked and room as long as the reading opened on each, so the
    /// cut ripples by the change, then the reading over that room on the tracks the
    /// cut's reading used. A preview this connection has open is begun again.
    fn place_try(&mut self, t: Try, (slip, how): (i64, f64)) -> Result<(u64, String)> {
        let f = t.frame;
        let source_in = ((t.start - slip - (t.first - t.mark_in)) as f64 / f as f64).round_ties_even() as i64 * f + t.start_later * f;
        let dur = (t.mark_out - t.mark_in) + (t.end_later - t.start_later) * f;
        let label = tx!("Try {name}", name = t.name).shown();
        let said = |tried: bool| json!({"tried": tried, "name": t.name, "at": t.mark_in, "dur": dur, "source_in": source_in, "slip": slip, "match": (how * 100.0).round_ties_even() / 100.0,
                                        "change": dur - (t.mark_out - t.mark_in), "label": label});
        if dur < f || source_in < 0 {
            return Ok((0, said(false).to_string()));
        }
        let free: Vec<u64> = {
            let s = self.editing.playing()?.sequence(t.sequence)?;
            s.tracks.iter().filter(|x| x.kind != timeline::TrackKind::Caption && x.props.get(timeline::TRACK_LOCKED) != Some(&timeline::Value::Bool(true))).map(|x| x.id).collect()
        };
        if self.editing.in_preview() {
            self.sub(K::Abort(v1::AbortTransaction { reopen: true }))?;
        } else {
            self.sub(K::Begin(v1::BeginTransaction { label: label.clone(), preview: true }))?;
        }
        let put = |c: &mut Self| -> Result<()> {
            c.sub(K::Cut(v1::Cut { tracks: free.clone(), from: t.mark_in, to: t.mark_out, ..Default::default() }))?;
            for track in &free {
                c.sub(K::InsertFiller(v1::InsertFiller { track: *track, at: t.mark_in, dur, label: String::new() }))?;
            }
            let edit = json!({"kind": "overwrite", "sequence": t.sequence, "clip": t.clip, "tracks": t.patch.keys().collect::<Vec<_>>(), "source_in": source_in, "dur": dur, "at": t.mark_in,
                              "patch": t.patch, "precision": null, "props": {}, "unpatched": null});
            c.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: None }))?;
            Ok(())
        };
        if let Err(e) = put(self) {
            let _ = self.sub(K::Abort(v1::AbortTransaction::default()));
            return Err(e);
        }
        Ok((0, said(true).to_string()))
    }

    /// LayOutShots: takes cut end to end into a new sequence, each from its first match's
    /// start to its end and marked there, as one undo step.
    pub(super) fn lay_out_shots(&mut self, l: &v1::LayOutShots) -> Result<(u64, String)> {
        ensure!(!l.takes.is_empty(), tx!("no takes to lay out"));
        ensure!(!self.editing.in_transaction() && !self.editing.in_preview(), tx!("not inside a transaction: laying takes out is a step of its own"));
        let name = l.name.trim().to_string();
        let flicks = |secs: f64| (secs * F as f64).round_ties_even() as i64;
        let first = l.takes[0].clip;
        let info = self.clips_info(&[first])?.into_iter().next().ok_or_else(|| anyhow!(tx!("no clip {first}")))?;
        let size = |k: &str, or: u32| info[k].as_u64().filter(|v| *v > 0).map_or(or, |v| v as u32);
        let (rate_num, rate_den) = (info["rate"][0].as_i64().unwrap_or(24000), info["rate"][1].as_i64().unwrap_or(1001));
        let format = v1::SequenceFormat { width: Some(size("width", 1920)), height: Some(size("height", 1080)), fit: Some("fit".into()), ..Default::default() };
        let label = if name.is_empty() { text::tr(tx_later!("Lay out in a sequence")) } else { tx!("Lay out {name} in a sequence").shown() };
        self.sub(K::Begin(v1::BeginTransaction { label: label.clone(), preview: false }))?;
        let made = (|| -> Result<std::result::Result<(u64, Value), String>> {
            let mut clips = Vec::new();
            for t in &l.takes {
                let (i, o) = match t.matches.first() {
                    Some(m) => {
                        self.sub(K::SetMarks(v1::SetMarks { target: t.clip, r#in: Some(flicks(m.from)), out: Some(flicks(m.to)), clear_in: false, clear_out: false }))?;
                        (Some(flicks(m.from)), Some(flicks(m.to)))
                    }
                    None => (None, None),
                };
                clips.push(v1::StoryboardClip { clip: t.clip, source_in: i, source_out: o });
            }
            let (seq, said) = self.new_sequence(&v1::NewSequence { name: name.clone(), rate_num, rate_den, format: Some(format), tracks: Vec::new(), bin: l.bin })?;
            let said: Value = serde_json::from_str(&said)?;
            let n = clips.len();
            let (_, cut) = self.storyboard(&v1::Storyboard { kind: "overwrite".into(), sequence: seq, clips, at: Some(0), dropped: false, unpatched: l.unpatched.clone(), match_first: "keep".into(), label: String::new(), keep_marks: true })?;
            let cut: Value = serde_json::from_str(&cut)?;
            if cut.get("ask").is_some() {
                return Ok(Err(cut.to_string()));
            }
            Ok(Ok((seq, json!({"sequence": seq, "name": said["name"], "format": said["format"], "bin": l.bin, "clips": n, "end": cut["end"], "rate": [rate_num, rate_den], "label": label}))))
        })();
        match made {
            Ok(Ok((seq, said))) => {
                self.sub(K::Commit(v1::CommitTransaction {}))?;
                Ok((seq, said.to_string()))
            }
            // A question to put first: nothing changed.
            Ok(Err(ask)) => {
                self.sub(K::Abort(v1::AbortTransaction::default()))?;
                Ok((0, ask))
            }
            Err(e) => {
                let _ = self.sub(K::Abort(v1::AbortTransaction::default()));
                Err(e)
            }
        }
    }

    fn clip_name(&self, clip: u64) -> String {
        match self.editing.model().ok().and_then(|p| p.object(clip).ok()).and_then(|o| o.props.get(NAME)) {
            Some(timeline::Value::Text(t)) if !t.is_empty() => t.clone(),
            _ => format!("clip {clip}"),
        }
    }

    /// A take's sound track as its waveform reads it, in the take's own time (a
    /// multicam's: its sound's clip), and its clip gain.
    fn reading_sound(&mut self, clip: u64, track: &str, at: i64) -> Result<(TrackSource, f32)> {
        use timeline::time::FLICKS_PER_SAMPLE;
        let p = self.editing.model()?;
        let (of, shift) = if p.is_multicam(clip) {
            let (c, offset) = super::sound_angle_clip(p, clip, at)?;
            (c, offset.div_euclid(FLICKS_PER_SAMPLE))
        } else {
            (clip, 0)
        };
        let gain = crate::playback::clip_gain(p, of);
        let mut src = self.clip_track_source(of, track)?;
        // The group's time 0 is `shift` samples into its sound's clip.
        for piece in &mut src.pieces {
            piece.at -= shift;
        }
        Ok((src, gain))
    }

    /// A track of `kind` a reading can go on without a new one: nothing on it, not
    /// locked, not one of `taken`, and above every track of its kind with something
    /// between `start` and `start + dur` (a picture there would cover it); the lowest.
    fn spare_track(&self, sequence: u64, kind: v1::TrackKind, start: i64, dur: i64, taken: &[u64]) -> Result<Option<u64>> {
        let kind = match kind {
            v1::TrackKind::Video => timeline::TrackKind::Video,
            v1::TrackKind::Audio => timeline::TrackKind::Audio,
            _ => return Ok(None),
        };
        let s = self.editing.playing()?.sequence(sequence)?;
        let of_kind = || s.tracks.iter().filter(|t| t.kind == kind);
        let above = of_kind().filter(|t| t.items.iter().any(|i| i.start < start + dur && i.end() > start)).map(|t| t.number).max().unwrap_or(0);
        Ok(of_kind()
            .filter(|t| t.items.is_empty() && t.number > above && !taken.contains(&t.id) && t.props.get(timeline::TRACK_LOCKED) != Some(&timeline::Value::Bool(true)))
            .min_by_key(|t| t.number)
            .map(|t| t.id))
    }

    /// The readings cut in, each where its sound (or its first word) puts it: one undo step.
    fn place_readings(&mut self, cut: Cut, slips: &[(i64, f64)]) -> Result<(u64, String)> {
        let f = cut.frame;
        ensure!(!cut.placings.is_empty(), tx!("none of the takes has the tracks the cut uses there"));
        let n = cut.chosen;
        // The picture's place: the frame nearest the cut's first word.
        let at = (cut.t0 as f64 / f as f64).round_ties_even() as i64 * f;
        let label = txn!("Cut {n} performance in, stacked", "Cut {n} performances in, stacked", n).shown();
        let place = |c: &mut Self| {
            let mut placed = Vec::new();
            for (p, (slip, how)) in cut.placings.iter().zip(slips.iter().copied().chain(std::iter::repeat((0, 0.0)))) {
                // The source time that meets the cut's first word; its words from there
                // to the last's end, and its handles.
                let mut s_in = p.start - slip - (cut.t0 - at);
                let words = f.max((p.end - slip - s_in).div_euclid(f) * f + if (p.end - slip - s_in).rem_euclid(f) != 0 { f } else { 0 });
                let h = cut.head.min(s_in.max(0) / f).min(at / f).max(0);
                let mut t = cut.tail.max(0);
                if p.length != 0 {
                    t = t.min((p.length - (s_in + words)).div_euclid(f)).max(0);
                }
                s_in -= h * f;
                let dur = words + (h + t) * f;
                let start = at - h * f;
                let mut tracks = Vec::new();
                let mut edit = |c: &mut Self, names: &[String], kind: v1::TrackKind, source_in: i64, precision: Value| -> Result<()> {
                    let mut patch = serde_json::Map::new();
                    for n in names {
                        // An empty track above the cut there before a new one.
                        let tid = match c.spare_track(cut.sequence, kind, start, dur, &tracks)? {
                            Some(tid) => tid,
                            None => c.sub(K::AddTrack(v1::AddTrack { sequence: cut.sequence, kind: kind as i32, name: String::new(), number: 0, close_gaps: false, ..Default::default() }))?.0,
                        };
                        patch.insert(n.clone(), json!(tid));
                        tracks.push(tid);
                    }
                    let edit = json!({"kind": "overwrite", "sequence": cut.sequence, "clip": p.clip, "tracks": names, "source_in": source_in, "dur": dur, "at": start,
                                      "patch": patch, "precision": precision, "props": {}, "unpatched": null});
                    c.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: None }))?;
                    Ok(())
                };
                if !cut.dry && !p.picture.is_empty() {
                    edit(c, &p.picture, v1::TrackKind::Video, (s_in as f64 / f as f64).round_ties_even() as i64 * f, Value::Null)?;
                }
                if !cut.dry && !p.sound.is_empty() {
                    edit(c, &p.sound, v1::TrackKind::Audio, s_in.max(0), json!("fine"))?;
                }
                placed.push(json!({"name": p.name, "tracks": tracks, "by": if slip != 0 || how >= pf::SURE { "waveform" } else { "words" }, "match": (how * 100.0).round_ties_even() / 100.0, "slip": slip, "head": h, "tail": t}));
            }
            Ok(placed)
        };
        let placed = if cut.dry { place(self)? } else { self.one_step(&label, place)? };
        Ok((0, json!({"placed": placed, "label": label}).to_string()))
    }
}
