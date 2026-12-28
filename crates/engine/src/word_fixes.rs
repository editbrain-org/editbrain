//! Fixes to transcripts' words: a word taken out, typed over or brought back, one
//! pointed out as suspect, who speaks it, a speaker named (FixWords, MarkSuspectWords,
//! SetWordSpeaker, RenameSpeaker), the speakers named as the script has them
//! (NameSpeakersFromScript), and their undo (UndoWordFix).
//!
//! A fix is kept in the take's transcript (`<library>/transcripts/<media id>.json`), so
//! every project using the take sees it: a word taken out keeps its place with
//! "removed": true, and nothing reads it as said; a word typed over keeps what the
//! transcriber heard as "was"; a suspect word has "suspect": why; who speaks is each
//! word's "speaker", an index into "speakers" ([{"name"}]). A word whose speaker was
//! said by hand has "speaker_by_hand": true, and a speaker the script named has "by":
//! "script": the script never changes the first, and renames only the second and those
//! not named yet. The fixes have an undo of their own, apart from any project's, kept
//! while the engine runs.
//!
//! The files are read and written on a thread of its own, one fix after another: a
//! library may be on shared storage. Each transcript changed is indexed again for
//! SearchWords before its fix is answered.

use text::{tx, txn};
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail, ensure};
use serde_json::{Map, Value, json};

/// The transcriber's probability for a word, under which it is suspect.
pub const SUSPECT_UNSURE: f64 = 0.35;
/// A word this far under the clip's loud speech was never said by the cast.
pub const QUIET_DB: i64 = 30;
/// Nor one never louder than this, whatever the clip.
pub const SILENT_DB: i64 = -60;
/// A run of words said this many times over in a row: the transcriber looping.
pub const REPEATS: usize = 3;
/// How long a fix waits for its transcripts to be indexed again.
const INDEX_WAIT: Duration = Duration::from_secs(3);

/// Changes to one transcript: each word's fields (null takes one back to what the
/// transcriber gave: for "text", what it heard), and speakers named by index (one past
/// the last adds a speaker; None for the last takes it away again).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Changes {
    pub words: BTreeMap<usize, Map<String, Value>>,
    pub speakers: BTreeMap<usize, Option<String>>,
    /// Speakers named by the script (true) or by hand (false): its "by".
    pub speaker_by: BTreeMap<usize, bool>,
}

impl Changes {
    pub fn is_empty(&self) -> bool {
        self.words.is_empty() && self.speakers.is_empty() && self.speaker_by.is_empty()
    }
}

/// On a word: its speaker was said by hand.
pub const BY_HAND: &str = "speaker_by_hand";

/// Whether the script named speaker `s` of a transcript.
fn by_script(s: &Value) -> bool {
    s.get("by").and_then(Value::as_str) == Some("script")
}

/// Whether a value takes a field off a word.
fn gone(v: &Value) -> bool {
    match v {
        Value::Null | Value::Bool(false) => true,
        Value::String(s) => s.is_empty(),
        _ => false,
    }
}

/// Make `ch` in transcript `tr`; the changes that undo them.
pub fn apply(tr: &mut Value, ch: &Changes) -> Result<Changes> {
    let mut back = Changes::default();
    if !ch.speakers.is_empty() || !ch.speaker_by.is_empty() {
        let root = tr.as_object_mut().ok_or_else(|| anyhow!(tx!("not a transcript")))?;
        let sp = root.entry("speakers").or_insert_with(|| json!([])).as_array_mut().ok_or_else(|| anyhow!(tx!("its speakers are not a list")))?;
        for (&k, name) in ch.speakers.iter().rev() {
            if k >= sp.len() {
                continue;
            }
            back.speakers.insert(k, Some(sp[k].get("name").and_then(Value::as_str).unwrap_or("").to_owned()));
            match name {
                Some(n) => {
                    if let Some(o) = sp[k].as_object_mut() {
                        o.insert("name".into(), n.as_str().into());
                    }
                }
                None if k == sp.len() - 1 => {
                    sp.pop();
                }
                None => {}
            }
        }
        for (&k, name) in &ch.speakers {
            if k == sp.len()
                && let Some(n) = name
            {
                sp.push(json!({"name": n}));
                back.speakers.insert(k, None);
            }
        }
        for (&k, &script) in &ch.speaker_by {
            let Some(o) = sp.get_mut(k).and_then(Value::as_object_mut) else { continue };
            // One added above goes whole when undone.
            if back.speakers.get(&k) != Some(&None) {
                back.speaker_by.insert(k, o.get("by").and_then(Value::as_str) == Some("script"));
            }
            if script {
                o.insert("by".into(), "script".into());
            } else {
                o.remove("by");
            }
        }
    }
    if ch.words.is_empty() {
        return Ok(back);
    }
    let words = tr.get_mut("words").and_then(Value::as_array_mut).ok_or_else(|| anyhow!(tx!("a transcript without words")))?;
    for (&i, c) in &ch.words {
        let w = words.get_mut(i).and_then(Value::as_object_mut).ok_or_else(|| anyhow!(tx!("its transcript has no word {i}")))?;
        let mut b = Map::new();
        for (k, v) in c {
            if k == "text" {
                let now = w.get("text").and_then(Value::as_str).unwrap_or("").to_owned();
                let typed = w.contains_key("was");
                let heard = w.get("was").and_then(Value::as_str).map_or_else(|| now.clone(), str::to_owned);
                b.insert(k.clone(), if typed { now.into() } else { Value::Null });
                match v.as_str() {
                    Some(t) if t != heard => {
                        w.insert("was".into(), heard.into());
                        w.insert("text".into(), t.into());
                    }
                    _ => {
                        w.insert("text".into(), heard.into());
                        w.remove("was");
                    }
                }
                continue;
            }
            b.insert(k.clone(), w.get(k).cloned().unwrap_or(Value::Null));
            if if k == "speaker" { v.is_null() } else { gone(v) } {
                w.remove(k);
            } else {
                w.insert(k.clone(), v.clone());
            }
        }
        back.words.insert(i, b);
    }
    Ok(back)
}

/// The names of the voices found in a transcript, by index (none if none were).
pub fn speakers(tr: &Value) -> Vec<String> {
    tr["speakers"]
        .as_array()
        .map(|ss| ss.iter().enumerate().map(|(k, s)| s["name"].as_str().filter(|n| !n.is_empty()).map_or_else(|| format!("Speaker {}", k + 1), str::to_owned)).collect())
        .unwrap_or_default()
}

/// A speaker's name as it came, not given yet: none, or "Speaker 3".
fn unnamed(name: &str) -> bool {
    let n = name.trim();
    n.is_empty() || n.strip_prefix("Speaker ").is_some_and(|k| !k.is_empty() && k.bytes().all(|b| b.is_ascii_digit()))
}

/// The changes that name transcript `tr`'s speakers as the script has them. `stretches`
/// are the words lined up with the script's lines: (first, last, the character whose
/// line they say).
///
/// A word of a line is spoken by the line's character. A voice not named yet, or named
/// by the script before, takes the name of the character most of its lined-up words
/// belong to, and its words that are of no line (asides, a slate) stay with it; two
/// voices that come to the same character become one. Where one voice was heard for two
/// characters, each line's words go to its own character, so the two come apart. A
/// word whose speaker was said by hand is left as it is, and so is the name of a voice
/// named by hand.
pub fn from_script(tr: &Value, stretches: &[(usize, usize, String)]) -> Changes {
    let mut ch = Changes::default();
    let none = Vec::new();
    let ws = tr["words"].as_array().unwrap_or(&none);
    let sp = tr["speakers"].as_array().unwrap_or(&none);
    let mut of_line: BTreeMap<usize, &str> = BTreeMap::new();
    for (a, b, who) in stretches {
        let who = who.trim();
        if who.is_empty() {
            continue;
        }
        for i in *a..=(*b).min(ws.len().saturating_sub(1)) {
            of_line.entry(i).or_insert(who);
        }
    }
    if of_line.is_empty() {
        return ch;
    }
    let by_hand = |i: usize| ws[i].get(BY_HAND).is_some_and(|v| !gone(v));
    let voice = |i: usize| ws[i].get("speaker").and_then(Value::as_u64).map(|k| k as usize).filter(|k| *k < sp.len());
    let name_of = |k: usize| sp[k]["name"].as_str().unwrap_or("").trim().to_string();
    let nameable = |k: usize| unnamed(&name_of(k)) || by_script(&sp[k]);
    // The character most of each such voice's lined-up words belong to.
    let mut tally: BTreeMap<usize, BTreeMap<&str, usize>> = BTreeMap::new();
    for (&i, &who) in &of_line {
        if let Some(k) = voice(i).filter(|k| !by_hand(i) && nameable(*k)) {
            *tally.entry(k).or_default().entry(who).or_default() += 1;
        }
    }
    let target: BTreeMap<usize, &str> = tally.iter().filter_map(|(k, t)| Some((*k, *t.iter().max_by(|a, b| a.1.cmp(b.1).then(b.0.cmp(a.0)))?.0))).collect();
    // The one speaker of each name: one named by hand first, then the first voice that
    // comes to it, then a new one.
    let mut index: BTreeMap<String, usize> = BTreeMap::new();
    for k in (0..sp.len()).filter(|k| !nameable(*k)) {
        index.entry(name_of(k).to_lowercase()).or_insert(k);
    }
    for (&k, &who) in &target {
        if !index.contains_key(&who.to_lowercase()) {
            index.insert(who.to_lowercase(), k);
            if name_of(k) != who {
                ch.speakers.insert(k, Some(who.to_string()));
            }
            if !by_script(&sp[k]) {
                ch.speaker_by.insert(k, true);
            }
        }
    }
    for k in (0..sp.len()).filter(|k| nameable(*k) && !target.contains_key(k) && !unnamed(&name_of(*k))) {
        index.entry(name_of(k).to_lowercase()).or_insert(k);
    }
    let mut next = sp.len();
    for &who in of_line.values() {
        if !index.contains_key(&who.to_lowercase()) {
            index.insert(who.to_lowercase(), next);
            ch.speakers.insert(next, Some(who.to_string()));
            ch.speaker_by.insert(next, true);
            next += 1;
        }
    }
    for i in 0..ws.len() {
        if by_hand(i) {
            continue;
        }
        let now = voice(i);
        let want = match of_line.get(&i) {
            Some(who) => index.get(&who.to_lowercase()).copied(),
            None => now.and_then(|k| target.get(&k)).and_then(|who| index.get(&who.to_lowercase()).copied()).or(now),
        };
        if want != now
            && let Some(k) = want
        {
            ch.words.insert(i, Map::from_iter([("speaker".to_string(), Value::from(k))]));
        }
    }
    // A speaker added that no word came to (every word of its lines said by hand) is not added.
    let used: BTreeSet<usize> = ch.words.values().filter_map(|c| c["speaker"].as_u64()).map(|k| k as usize).collect();
    let mut last = next;
    while last > sp.len() && !used.contains(&(last - 1)) {
        last -= 1;
        ch.speakers.remove(&last);
        ch.speaker_by.remove(&last);
    }
    ch
}

fn said(w: &Value) -> bool {
    !w.get("removed").is_some_and(|r| !gone(r))
}

/// Standard base64, as the transcriber writes the levels.
fn decode64(text: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len() * 3 / 4);
    let (mut acc, mut bits) = (0u32, 0u32);
    for b in text.bytes() {
        let v = match b {
            b'A'..=b'Z' => b - b'A',
            b'a'..=b'z' => b - b'a' + 26,
            b'0'..=b'9' => b - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            b'=' | b'\n' | b'\r' => continue,
            _ => return None,
        };
        acc = (acc << 6) | v as u32;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
            acc &= (1 << bits) - 1;
        }
    }
    Some(out)
}

/// The words that are likely not speech, each with why: ones the transcriber was unsure
/// of, ones in a stretch quieter than the clip's speech (words made up where nothing was
/// said: a take with no sound, room tone), and runs of words said over and over (the
/// transcriber looping). Words already taken out, or typed over, are left alone.
pub fn suspects(tr: &Value) -> BTreeMap<usize, String> {
    let none = Vec::new();
    let ws = tr["words"].as_array().unwrap_or(&none);
    let num = |w: &Value, k: &str| w.get(k).and_then(Value::as_f64);
    let mut out = BTreeMap::new();
    let step = tr["levels"]["step"].as_f64().filter(|s| *s > 0.0).unwrap_or(0.005);
    if let Some(db) = tr["levels"]["db"].as_str().and_then(decode64).filter(|d| !d.is_empty()) {
        let db: Vec<i8> = db.into_iter().map(|b| b as i8).collect();
        // Its loud speech: the level 5% of it is louder than (takes are recorded at
        // different levels, so each is measured against its own).
        let mut sorted = db.clone();
        sorted.sort_unstable();
        let quiet = (sorted[db.len() * 95 / 100] as i64 - QUIET_DB).max(SILENT_DB);
        for (i, w) in ws.iter().enumerate() {
            let a = (num(w, "start").unwrap_or(0.0) / step) as usize;
            let b = (a + 1).max((num(w, "end").unwrap_or(0.0) / step) as usize).min(db.len());
            if a < db.len() && db[a..b].iter().all(|&d| (d as i64) < quiet) {
                out.insert(i, "nothing as loud as speech there".to_string());
            }
        }
    }
    for (i, w) in ws.iter().enumerate() {
        if num(w, "p").unwrap_or(1.0) < SUSPECT_UNSURE {
            out.entry(i).or_insert_with(|| format!("heard unsure ({}%)", (num(w, "p").unwrap_or(0.0) * 100.0).round_ties_even() as i64));
        }
    }
    let key: Vec<String> = ws.iter().map(|w| w["text"].as_str().unwrap_or("").to_lowercase().trim_matches(|c| ".,?!\"'".contains(c)).to_string()).collect();
    for n in 1..=4 {
        let mut i = 0;
        while i + n * REPEATS <= ws.len() {
            let mut k = 1;
            while i + (k + 1) * n <= ws.len() && key[i + k * n..i + (k + 1) * n] == key[i..i + n] {
                k += 1;
            }
            // One word said five times, or a phrase three.
            if k >= REPEATS + if n == 1 { 2 } else { 0 } {
                for j in i + n..i + k * n {
                    out.entry(j).or_insert_with(|| format!("said {k} times over"));
                }
                i += k * n;
            } else {
                i += 1;
            }
        }
    }
    out.retain(|&i, _| said(&ws[i]) && ws[i].get("was").is_none());
    out
}

/// One word's fix, as FixWords asks it.
#[derive(Clone, Debug, Default)]
pub struct Fix {
    pub media: String,
    pub index: usize,
    /// Typed over; empty: as the transcriber heard it.
    pub text: Option<String>,
    /// Taken out, or not.
    pub removed: Option<bool>,
    /// Why it is suspect; empty: it is not.
    pub suspect: Option<String>,
    /// Who speaks it, an index into the speakers; negative: no one.
    pub speaker: Option<i64>,
    /// Back as the transcriber heard it: not taken out, not typed over, not suspect.
    pub restore: bool,
    /// Speech after all: no longer suspect, if it was.
    pub keep: bool,
}

fn one_line(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// What fix `f` changes in word `w` of a transcript with `voices` speakers. A word taken
/// out or typed over is no longer suspect, unless the fix says it is.
pub fn change_for(w: &Value, f: &Fix, voices: usize) -> Result<Map<String, Value>> {
    let mut c = Map::new();
    if f.restore {
        c.insert("text".into(), Value::Null);
        for k in ["removed", "suspect"] {
            if w.get(k).is_some() {
                c.insert(k.into(), Value::Null);
            }
        }
    }
    if f.keep && w.get("suspect").is_some_and(|s| !gone(s)) {
        c.insert("suspect".into(), Value::Null);
    }
    let mut settles = false;
    if let Some(t) = &f.text {
        let t = one_line(t);
        settles = !t.is_empty();
        c.insert("text".into(), if t.is_empty() { Value::Null } else { t.into() });
    }
    if let Some(r) = f.removed {
        settles |= r;
        c.insert("removed".into(), if r { true.into() } else { Value::Null });
    }
    match &f.suspect {
        Some(s) => {
            c.insert("suspect".into(), if s.is_empty() { Value::Null } else { s.as_str().into() });
        }
        None if settles => {
            c.insert("suspect".into(), Value::Null);
        }
        None => {}
    }
    if let Some(k) = f.speaker {
        ensure!(k < voices as i64, tx!("no such speaker in its transcript"));
        c.insert("speaker".into(), if k < 0 { Value::Null } else { k.into() });
        c.insert(BY_HAND.into(), true.into());
    }
    Ok(c)
}

/// What is asked of the fixes' thread.
#[derive(Debug)]
pub enum Job {
    /// Words fixed, one undo step called `label`.
    Fix { words: Vec<Fix>, label: String },
    /// The suspect words of these media's transcripts (of `only`, (media, index), when
    /// given) found, and marked unless `dry`.
    Suspects { media: Vec<String>, only: Option<BTreeSet<(String, usize)>>, dry: bool },
    /// Words (media, index) all spoken by the speaker called `name`.
    SpokenBy { words: Vec<(String, usize)>, name: String },
    /// Speaker `index` of `media`'s transcript named.
    Rename { media: String, index: usize, name: String },
    /// Each transcript's speakers named as the script has them: (media, its stretches
    /// (first word, last word, the character whose line they say)). Only said, `dry`.
    /// With `step` an undo step; the engine's own naming is none (the takes are named
    /// again whenever they change, so undoing it would only be done over, and it would
    /// stand between a fix and its undo).
    ByScript { takes: Vec<(String, Vec<(usize, usize, String)>)>, dry: bool, step: bool },
    Undo,
    Redo,
}

/// One undo step: each transcript's file and key, what undoes its changes and what makes them.
struct Step {
    label: String,
    done: Vec<(PathBuf, String, Changes, Changes)>,
}

/// Where a media key's transcript is, and the key as the index has it; None when it has
/// none (or one made from another file).
pub type Locate<'a> = &'a dyn Fn(&str) -> Option<(PathBuf, String)>;

/// As the engine finds it: in its library's transcripts folder, made from its own file.
pub fn locate(key: &str) -> Option<(PathBuf, String)> {
    let (lib, id) = key.rsplit_once('#')?;
    let id: i64 = id.parse().ok()?;
    let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib).ok()? } else { PathBuf::from(lib) };
    let kept = format!("{}#{id}", crate::libraries::id_in(&dir).ok()?);
    let path = dir.join("transcripts").join(format!("{id}.json"));
    crate::libraries::source_hash(&kept).is_none_or(|h| crate::transcribing::belongs(&path, &h)).then_some((path, kept))
}

fn read(path: &Path) -> Result<Value> {
    let text = std::fs::read_to_string(path).map_err(|_| anyhow!(tx!("it has no transcript")))?;
    serde_json::from_str(&text).with_context(|| format!("{}", path.display()))
}

fn write(path: &Path, tr: &Value) -> Result<()> {
    shared::write_whole(path, &serde_json::to_vec(tr)?).with_context(|| format!("{}", path.display()))
}

/// The fixes made and those undone, and the work of each job.
#[derive(Default)]
pub struct Fixes {
    past: Vec<Step>,
    future: Vec<Step>,
}

/// A transcript being changed: as given, its file, its key as kept, what it says.
struct Open {
    media: String,
    path: PathBuf,
    kept: String,
    tr: Value,
}

fn open(media: &[String], locate: Locate) -> Result<Vec<Open>> {
    let mut out: Vec<Open> = Vec::new();
    for m in media {
        if out.iter().any(|o| &o.media == m) {
            continue;
        }
        let (path, kept) = locate(m).ok_or_else(|| anyhow!(tx!("it has no transcript")))?;
        let tr = read(&path)?;
        out.push(Open { media: m.clone(), path, kept, tr });
    }
    Ok(out)
}

impl Fixes {
    /// The labels of the fixes that can be undone and redone, the next of each last.
    pub fn labels(&self) -> (Vec<String>, Vec<String>) {
        (self.past.iter().map(|s| s.label.clone()).collect(), self.future.iter().map(|s| s.label.clone()).collect())
    }

    /// Do `job`: its answer, and the transcripts it wrote (key as kept, file).
    pub fn run(&mut self, job: Job, locate: Locate) -> Result<(Value, Vec<(String, PathBuf)>)> {
        match job {
            Job::Fix { words, label } => {
                let media: Vec<String> = words.iter().map(|f| f.media.clone()).collect();
                let open = open(&media, locate)?;
                let mut plan: Vec<Changes> = open.iter().map(|_| Changes::default()).collect();
                for f in &words {
                    let k = open.iter().position(|o| o.media == f.media).expect("opened above");
                    let tr = &open[k].tr;
                    let w = tr["words"].get(f.index).ok_or_else(|| anyhow!(tx!("its transcript has no word {index}", index = f.index)))?;
                    let c = change_for(w, f, speakers(tr).len())?;
                    if !c.is_empty() {
                        plan[k].words.entry(f.index).or_default().extend(c);
                    }
                }
                let n: usize = plan.iter().map(|c| c.words.len()).sum();
                let label = if label.is_empty() { txn!("Fix {n} word", "Fix {n} words", n).shown() } else { label };
                let (label, docs) = self.make(open, plan, label)?;
                Ok((json!({"label": label, "words": n}), docs))
            }
            Job::Suspects { media, only, dry } => {
                let open = open(&media, locate)?;
                let mut found = Vec::new();
                let mut plan = Vec::new();
                for o in &open {
                    let mut ch = Changes::default();
                    for (i, why) in suspects(&o.tr) {
                        if only.as_ref().is_some_and(|s| !s.contains(&(o.media.clone(), i))) {
                            continue;
                        }
                        found.push(json!({"media": o.media, "index": i, "why": why}));
                        ch.words.insert(i, Map::from_iter([("suspect".to_string(), Value::from(why))]));
                    }
                    plan.push(ch);
                }
                if dry {
                    return Ok((json!({"label": null, "words": found}), Vec::new()));
                }
                let (label, docs) = self.make(open, plan, "Find suspect words".into())?;
                Ok((json!({"label": label, "words": found}), docs))
            }
            Job::SpokenBy { words, name } => {
                let name = one_line(&name);
                ensure!(!name.is_empty(), tx!("a speaker needs a name"));
                let media: Vec<String> = words.iter().map(|w| w.0.clone()).collect();
                let open = open(&media, locate)?;
                let mut plan = Vec::new();
                for o in &open {
                    let names = speakers(&o.tr);
                    let mut ch = Changes::default();
                    let k = names.iter().position(|n| n.to_lowercase() == name.to_lowercase()).unwrap_or_else(|| {
                        ch.speakers.insert(names.len(), Some(name.clone()));
                        names.len()
                    });
                    let count = o.tr["words"].as_array().map_or(0, Vec::len);
                    for (_, i) in words.iter().filter(|w| w.0 == o.media) {
                        ensure!(*i < count, tx!("its transcript has no word {i}"));
                        ch.words.insert(*i, Map::from_iter([("speaker".to_string(), Value::from(k)), (BY_HAND.to_string(), true.into())]));
                    }
                    plan.push(ch);
                }
                let n = words.len();
                let (label, docs) = self.make(open, plan, format!("Spoken by {name}"))?;
                Ok((json!({"label": label, "words": n, "name": name}), docs))
            }
            Job::Rename { media, index, name } => {
                let name = one_line(&name);
                ensure!(!name.is_empty(), tx!("a speaker needs a name"));
                let open = open(&[media], locate).map_err(|_| anyhow!(tx!("no such speaker in its transcript")))?;
                let old = speakers(&open[0].tr).get(index).cloned().ok_or_else(|| anyhow!(tx!("no such speaker in its transcript")))?;
                if name == old {
                    return Ok((json!({"label": null, "was": old, "name": name}), Vec::new()));
                }
                let ch = Changes { speakers: BTreeMap::from([(index, Some(name.clone()))]), speaker_by: BTreeMap::from([(index, false)]), ..Default::default() };
                let (label, docs) = self.make(open, vec![ch], format!("Rename {old} to {name}"))?;
                Ok((json!({"label": label, "was": old, "name": name}), docs))
            }
            Job::ByScript { takes, dry, step } => {
                let media: Vec<String> = takes.iter().map(|t| t.0.clone()).collect();
                // A take whose transcript is away is left out, not the whole run refused.
                let open: Vec<Open> = media.iter().filter_map(|m| open(std::slice::from_ref(m), locate).ok()?.pop()).collect();
                let mut plan = Vec::new();
                let mut said = Vec::new();
                let mut words = 0;
                for o in &open {
                    let stretches = takes.iter().filter(|t| t.0 == o.media).flat_map(|t| t.1.iter().cloned()).collect::<Vec<_>>();
                    let ch = from_script(&o.tr, &stretches);
                    if !ch.is_empty() {
                        let named: Vec<&str> = ch.speakers.values().flatten().map(String::as_str).collect();
                        said.push(json!({"media": o.media, "words": ch.words.len(), "named": named}));
                        words += ch.words.len();
                    }
                    plan.push(ch);
                }
                if dry {
                    return Ok((json!({"label": null, "takes": said, "words": words}), Vec::new()));
                }
                let (label, docs) = self.make_step(open, plan, "Name speakers from the script".into(), step)?;
                Ok((json!({"label": label, "takes": said, "words": words}), docs))
            }
            Job::Undo => {
                let Some(step) = self.past.pop() else { return Ok((json!({"label": null}), Vec::new())) };
                for (path, _, back, _) in step.done.iter().rev() {
                    let mut tr = read(path)?;
                    apply(&mut tr, back)?;
                    write(path, &tr)?;
                }
                let docs = step.done.iter().map(|d| (d.1.clone(), d.0.clone())).collect();
                let label = step.label.clone();
                self.future.push(step);
                Ok((json!({"label": label}), docs))
            }
            Job::Redo => {
                let Some(step) = self.future.pop() else { return Ok((json!({"label": null}), Vec::new())) };
                for (path, _, _, ahead) in &step.done {
                    let mut tr = read(path)?;
                    apply(&mut tr, ahead)?;
                    write(path, &tr)?;
                }
                let docs = step.done.iter().map(|d| (d.1.clone(), d.0.clone())).collect();
                let label = step.label.clone();
                self.past.push(step);
                Ok((json!({"label": label}), docs))
            }
        }
    }

    /// The planned changes made in each transcript and written, as one undo step: its
    /// label (None when nothing was to change) and the transcripts written. Every
    /// transcript is changed before any is written, so one refused leaves all as they were.
    fn make(&mut self, open: Vec<Open>, plan: Vec<Changes>, label: String) -> Result<(Option<String>, Vec<(String, PathBuf)>)> {
        self.make_step(open, plan, label, true)
    }

    /// As `make`; without `step` the changes are written and no undo step is kept (the
    /// steps there are stay: each undoes its own words' fields).
    fn make_step(&mut self, mut open: Vec<Open>, plan: Vec<Changes>, label: String, step: bool) -> Result<(Option<String>, Vec<(String, PathBuf)>)> {
        let mut done = Vec::new();
        for (o, ch) in open.iter_mut().zip(plan) {
            if !ch.is_empty() {
                let back = apply(&mut o.tr, &ch)?;
                done.push((o.path.clone(), o.kept.clone(), back, ch));
            }
        }
        if done.is_empty() {
            return Ok((None, Vec::new()));
        }
        for o in open.iter().filter(|o| done.iter().any(|d| d.0 == o.path)) {
            write(&o.path, &o.tr)?;
        }
        let docs = done.iter().map(|d| (d.1.clone(), d.0.clone())).collect();
        if step {
            self.past.push(Step { label: label.clone(), done });
            self.future.clear();
        }
        Ok((Some(label), docs))
    }
}

type Ask = (Job, Sender<Result<Value>>);

/// The fixes' thread.
pub struct Fixer {
    jobs: Sender<Ask>,
    labels: Arc<Mutex<(Vec<String>, Vec<String>)>>,
}

impl Fixer {
    /// Its thread started; what it writes is indexed again through `index`.
    pub fn start(index: Option<crate::word_index::Handle>) -> Result<Fixer> {
        let (jobs, rx) = channel::<Ask>();
        let labels = Arc::new(Mutex::new((Vec::new(), Vec::new())));
        let shown = labels.clone();
        std::thread::Builder::new().name("word fixes".into()).spawn(move || {
            let mut fixes = Fixes::default();
            while let Ok((job, answer)) = rx.recv() {
                let got = fixes.run(job, &locate).map(|(v, docs)| {
                    if let (Some(ix), false) = (&index, docs.is_empty()) {
                        ix.refresh(docs);
                        ix.flush(INDEX_WAIT);
                    }
                    v
                });
                *shown.lock().unwrap() = fixes.labels();
                let _ = answer.send(got);
            }
        })?;
        Ok(Fixer { jobs, labels })
    }

    /// `job` asked of the thread: where its answer comes.
    pub fn ask(&self, job: Job) -> Result<Receiver<Result<Value>>> {
        let (tx, rx) = channel();
        if self.jobs.send((job, tx)).is_err() {
            bail!("the transcript fixes' thread has stopped");  // not text
        }
        Ok(rx)
    }

    /// The labels of the fixes that can be undone and redone, the next of each last.
    pub fn labels(&self) -> (Vec<String>, Vec<String>) {
        self.labels.lock().unwrap().clone()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn transcript() -> Value {
        // 12 s of sound, a level every 5 ms: loud under the first five words, near
        // silence under the sixth.
        let step = 0.005;
        let words = [("Hello", 5.0, 5.4), ("there.", 5.5, 5.9), ("How", 7.0, 7.2), ("are", 7.3, 7.45), ("you?", 7.5, 7.9), ("Thanks", 8.5, 8.8)];
        let mut db = vec![(-90i8) as u8; (12.0 / step) as usize];
        for (_, s, e) in &words[..5] {
            for d in &mut db[(s / step) as usize..(e / step) as usize] {
                *d = (-20i8) as u8;
            }
        }
        json!({
            "words": words.iter().enumerate().map(|(k, (t, s, e))| json!({"text": t, "start": s, "end": e, "p": 0.9, "speaker": if k < 2 { 0 } else { 1 }})).collect::<Vec<_>>(),
            "speakers": [{"name": "Speaker 1"}, {"name": "Speaker 2"}],
            "levels": {"step": step, "db": encode64(&db)},
        })
    }

    fn encode64(data: &[u8]) -> String {
        const A: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        let mut out = String::new();
        for c in data.chunks(3) {
            let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
            for k in 0..4 {
                out.push(if k <= c.len() { A[(n >> (18 - 6 * k) & 63) as usize] as char } else { '=' });
            }
        }
        out
    }

    fn word(i: usize, fields: Value) -> Changes {
        Changes { words: BTreeMap::from([(i, fields.as_object().unwrap().clone())]), ..Default::default() }
    }

    #[test]
    fn a_word_taken_out_typed_over_and_brought_back_each_undone_by_what_apply_gives() {
        let mut tr = transcript();
        let first = tr.clone();
        let back = apply(&mut tr, &word(3, json!({"removed": true}))).unwrap();
        assert_eq!(tr["words"][3]["removed"], true);
        apply(&mut tr, &back).unwrap();
        assert_eq!(tr, first, "undone: the word as it was, no field left behind");

        let back = apply(&mut tr, &word(0, json!({"text": "Hi"}))).unwrap();
        assert_eq!((tr["words"][0]["text"].as_str(), tr["words"][0]["was"].as_str()), (Some("Hi"), Some("Hello")));
        // Typed over again: what was heard is kept, and undoing gives the first typing back.
        let again = apply(&mut tr, &word(0, json!({"text": "Hey"}))).unwrap();
        assert_eq!((tr["words"][0]["text"].as_str(), tr["words"][0]["was"].as_str()), (Some("Hey"), Some("Hello")));
        apply(&mut tr, &again).unwrap();
        assert_eq!((tr["words"][0]["text"].as_str(), tr["words"][0]["was"].as_str()), (Some("Hi"), Some("Hello")));
        // Typed as heard: no longer typed over.
        apply(&mut tr, &word(0, json!({"text": "Hello"}))).unwrap();
        assert_eq!(tr, first);
        apply(&mut tr, &word(0, json!({"text": "Hi"}))).unwrap();
        apply(&mut tr, &back).unwrap();
        assert_eq!(tr, first);
        assert!(apply(&mut tr, &word(9, json!({"removed": true}))).is_err(), "no such word");
    }

    /// Eight words: two voices heard, the first for two characters' lines.
    fn scene() -> Value {
        let heard = [0, 0, 0, 0, 0, 1, 1, 1];
        json!({
            "words": heard.iter().enumerate().map(|(k, v)| json!({"text": format!("w{k}"), "start": k as f64, "end": k as f64 + 0.5, "speaker": v})).collect::<Vec<_>>(),
            "speakers": [{"name": "Speaker 1"}, {"name": "Speaker 2"}],
        })
    }

    fn who(tr: &Value) -> Vec<String> {
        let names = speakers(tr);
        tr["words"].as_array().unwrap().iter().map(|w| w["speaker"].as_u64().map_or("-".to_string(), |k| names[k as usize].clone())).collect()
    }

    #[test]
    fn the_script_names_the_voices_and_parts_two_characters_heard_as_one() {
        let mut tr = scene();
        let first = tr.clone();
        // Words 0 to 2 are ANN's line, 3 and 4 BELINDA's (heard as the same voice), 5 an
        // aside of no line, 6 and 7 VERITY's.
        let lines = [(0, 2, "ANN".to_string()), (3, 4, "BELINDA".to_string()), (6, 7, "VERITY".to_string())];
        let ch = from_script(&tr, &lines);
        let back = apply(&mut tr, &ch).unwrap();
        assert_eq!(who(&tr), ["ANN", "ANN", "ANN", "BELINDA", "BELINDA", "VERITY", "VERITY", "VERITY"], "each line its character's; the aside stays with its voice, now named");
        assert_eq!(speakers(&tr), ["ANN", "VERITY", "BELINDA"]);
        assert!(tr["speakers"].as_array().unwrap().iter().all(by_script));
        assert!(from_script(&tr, &lines).is_empty(), "named already: nothing to change");
        apply(&mut tr, &back).unwrap();
        assert_eq!(tr, first, "undone: as heard, the speaker added gone");
    }

    #[test]
    fn the_script_leaves_what_was_said_by_hand() {
        let mut tr = scene();
        // Word 1 said by hand to be Walter's; the second voice named by hand.
        apply(&mut tr, &Changes { words: BTreeMap::from([(1, Map::from_iter([("speaker".to_string(), json!(2)), (BY_HAND.to_string(), json!(true))]))]), speakers: BTreeMap::from([(1, Some("Vee".to_string())), (2, Some("Walter".to_string()))]), ..Default::default() }).unwrap();
        let lines = [(0, 2, "ANN".to_string()), (3, 4, "BELINDA".to_string()), (6, 7, "VERITY".to_string())];
        let ch = from_script(&tr, &lines);
        apply(&mut tr, &ch).unwrap();
        assert_eq!(who(&tr), ["ANN", "Walter", "ANN", "BELINDA", "BELINDA", "Vee", "VERITY", "VERITY"], "the word said by hand kept; a voice named by hand keeps its name and its asides, its lines go to their character");
        assert!(!by_script(&tr["speakers"][1]) && by_script(&tr["speakers"][0]));
        assert!(from_script(&tr, &lines).is_empty());
    }

    #[test]
    fn two_voices_heard_for_one_character_become_one_and_a_new_draft_renames() {
        let mut tr = scene();
        let lines = [(0, 3, "ANN".to_string()), (5, 7, "Ann".to_string())];
        let ch = from_script(&tr, &lines);
        apply(&mut tr, &ch).unwrap();
        assert_eq!(who(&tr), ["ANN"; 8], "one speaker, the word of no line with its voice");
        // The character renamed in a new draft: the voice the script named follows.
        let ch = from_script(&tr, &[(0, 7, "ANNE".to_string())]);
        apply(&mut tr, &ch).unwrap();
        assert_eq!((who(&tr)[0].as_str(), speakers(&tr)[0].as_str()), ("ANNE", "ANNE"));
        // With no speakers found at all, the lines' words are named and the rest left.
        let mut bare = json!({"words": [{"text": "a"}, {"text": "b"}, {"text": "c"}]});
        let ch = from_script(&bare, &[(0, 1, "ANN".to_string())]);
        apply(&mut bare, &ch).unwrap();
        assert_eq!(who(&bare), ["ANN", "ANN", "-"]);
        assert!(from_script(&bare, &[]).is_empty() && from_script(&bare, &[(0, 1, "ANN".to_string())]).is_empty());
    }

    #[test]
    fn speakers_named_added_and_taken_away_again() {
        let mut tr = transcript();
        let first = tr.clone();
        let rename = Changes { speakers: BTreeMap::from([(1, Some("Ann".to_string()))]), ..Default::default() };
        let back = apply(&mut tr, &rename).unwrap();
        assert_eq!(speakers(&tr), ["Speaker 1", "Ann"]);
        apply(&mut tr, &back).unwrap();
        assert_eq!(tr, first);
        // One past the last adds a speaker, the word given to them; undone, both go.
        let mut add = word(1, json!({"speaker": 2}));
        add.speakers.insert(2, Some("Walter".into()));
        let back = apply(&mut tr, &add).unwrap();
        assert_eq!((speakers(&tr).len(), tr["words"][1]["speaker"].as_i64()), (3, Some(2)));
        apply(&mut tr, &back).unwrap();
        assert_eq!(tr, first);
        // A speaker with no name is called by its number; speaker 0 is a speaker.
        tr["speakers"][0]["name"] = "".into();
        assert_eq!(speakers(&tr)[0], "Speaker 1");
        apply(&mut tr, &word(4, json!({"speaker": 0}))).unwrap();
        assert_eq!(tr["words"][4]["speaker"], 0);
        apply(&mut tr, &word(4, json!({"speaker": null}))).unwrap();
        assert!(tr["words"][4].get("speaker").is_none());
    }

    #[test]
    fn suspects_are_the_quiet_the_unsure_and_the_looped() {
        let mut tr = transcript();
        assert_eq!(suspects(&tr), BTreeMap::from([(5, "nothing as loud as speech there".to_string())]));
        tr["words"][1]["p"] = 0.125.into();
        tr["words"][2]["p"] = 0.2.into();
        tr["words"][2]["was"] = "Who".into();
        let got = suspects(&tr);
        assert_eq!(got.get(&1).map(String::as_str), Some("heard unsure (12%)"), "half a percent rounds to the even one");
        assert!(!got.contains_key(&2), "one typed over is left alone");
        tr["words"][5]["removed"] = true.into();
        assert!(!suspects(&tr).contains_key(&5), "and one taken out");

        // A phrase said three times over, a word five times; four times is speech.
        let said = |texts: &[&str]| json!({"words": texts.iter().enumerate().map(|(k, t)| json!({"text": t, "start": k, "end": k as f64 + 0.5})).collect::<Vec<_>>()});
        let got = suspects(&said(&["Thank", "you.", "thank", "you", "Thank", "you!", "Bye"]));
        assert_eq!(got.keys().copied().collect::<Vec<_>>(), [2, 3, 4, 5]);
        assert_eq!(got[&2], "said 3 times over");
        assert!(suspects(&said(&["no", "no", "no", "no"])).is_empty());
        assert_eq!(suspects(&said(&["no", "no", "no", "no", "No."])).len(), 4);
    }

    #[test]
    fn what_a_fix_changes_in_a_word() {
        let w = json!({"text": "Hi", "was": "Hello", "suspect": "heard unsure (20%)", "removed": true});
        let plain = json!({"text": "Hello"});
        let c = change_for(&w, &Fix { restore: true, ..Default::default() }, 2).unwrap();
        assert_eq!(Value::Object(c), json!({"text": null, "removed": null, "suspect": null}));
        let c = change_for(&plain, &Fix { restore: true, ..Default::default() }, 2).unwrap();
        assert_eq!(Value::Object(c), json!({"text": null}));
        assert!(change_for(&plain, &Fix { keep: true, ..Default::default() }, 2).unwrap().is_empty(), "keeping one not suspect changes nothing");
        let c = change_for(&plain, &Fix { removed: Some(true), ..Default::default() }, 2).unwrap();
        assert_eq!(Value::Object(c), json!({"removed": true, "suspect": null}), "taken out: no longer suspect");
        let c = change_for(&plain, &Fix { text: Some("  going   to ".into()), ..Default::default() }, 2).unwrap();
        assert_eq!(Value::Object(c), json!({"text": "going to", "suspect": null}));
        let c = change_for(&plain, &Fix { suspect: Some("too quiet".into()), ..Default::default() }, 2).unwrap();
        assert_eq!(Value::Object(c), json!({"suspect": "too quiet"}));
        assert!(change_for(&plain, &Fix { speaker: Some(2), ..Default::default() }, 2).is_err(), "no such speaker");
        let c = change_for(&plain, &Fix { speaker: Some(-1), ..Default::default() }, 2).unwrap();
        assert_eq!(Value::Object(c), json!({"speaker": null, "speaker_by_hand": true}));
    }

    #[test]
    fn fixes_are_written_and_undone_a_step_at_a_time() {
        let dir = std::env::temp_dir().join(format!("editbrain-word-fixes-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        for k in [1, 2] {
            std::fs::write(dir.join(format!("{k}.json")), serde_json::to_vec(&transcript()).unwrap()).unwrap();
        }
        let at = dir.clone();
        let locate = move |key: &str| {
            let id = key.rsplit_once('#')?.1;
            let path = at.join(format!("{id}.json"));
            path.exists().then(|| (path, format!("kept#{id}")))
        };
        let now = |k: i32| read(&dir.join(format!("{k}.json"))).unwrap();
        let fix = |media: &str, index: usize| Fix { media: media.into(), index, ..Default::default() };
        let mut f = Fixes::default();

        // Words of two transcripts taken out: one step, both written and to be indexed.
        let words = vec![Fix { removed: Some(true), ..fix("lib#1", 3) }, Fix { removed: Some(true), ..fix("lib#2", 0) }];
        let (got, docs) = f.run(Job::Fix { words, label: "Take 2 words out".into() }, &locate).unwrap();
        assert_eq!((got["label"].as_str(), got["words"].as_u64(), docs.len()), (Some("Take 2 words out"), Some(2), 2));
        assert_eq!(docs[0].0, "kept#1");
        assert!(now(1)["words"][3]["removed"] == true && now(2)["words"][0]["removed"] == true);

        // The suspects of what is shown, marked; found only, nothing is.
        let only = BTreeSet::from([("lib#1".to_string(), 5)]);
        let (got, docs) = f.run(Job::Suspects { media: vec!["lib#1".into(), "lib#2".into()], only: Some(only), dry: false }, &locate).unwrap();
        assert_eq!((got["words"].as_array().map(Vec::len), docs.len()), (Some(1), 1));
        assert!(now(1)["words"][5]["suspect"].is_string() && now(2)["words"][5].get("suspect").is_none());
        let (got, docs) = f.run(Job::Suspects { media: vec!["lib#2".into()], only: None, dry: true }, &locate).unwrap();
        assert_eq!((got["words"][0]["index"].as_u64(), got["label"].is_null(), docs.len()), (Some(5), true, 0));
        assert_eq!(f.labels().0, ["Take 2 words out", "Find suspect words"]);

        // Who speaks: an existing speaker by name, case aside; a new name adds one.
        let (got, _) = f.run(Job::SpokenBy { words: vec![("lib#1".into(), 0)], name: " speaker  2 ".into() }, &locate).unwrap();
        assert_eq!((got["label"].as_str(), now(1)["words"][0]["speaker"].as_u64(), speakers(&now(1)).len()), (Some("Spoken by speaker 2"), Some(1), 2));
        f.run(Job::SpokenBy { words: vec![("lib#1".into(), 1)], name: "Walter".into() }, &locate).unwrap();
        assert_eq!((now(1)["words"][1]["speaker"].as_u64(), speakers(&now(1))), (Some(2), vec!["Speaker 1".to_string(), "Speaker 2".into(), "Walter".into()]));

        // A speaker named; the same name again is no step.
        let (got, _) = f.run(Job::Rename { media: "lib#1".into(), index: 1, name: "Ann".into() }, &locate).unwrap();
        assert_eq!((got["was"].as_str(), got["label"].as_str()), (Some("Speaker 2"), Some("Rename Speaker 2 to Ann")));
        let (got, _) = f.run(Job::Rename { media: "lib#1".into(), index: 1, name: "Ann".into() }, &locate).unwrap();
        assert!(got["label"].is_null());
        assert!(f.run(Job::Rename { media: "lib#1".into(), index: 7, name: "Bea".into() }, &locate).unwrap_err().to_string().contains("no such speaker"));
        assert!(f.run(Job::Rename { media: "lib#1".into(), index: 0, name: " ".into() }, &locate).unwrap_err().to_string().contains("needs a name"));
        assert_eq!(f.labels().0.len(), 5);

        // Undone back to the start, a step each; redone; a new fix forgets what was undone.
        let mut undone = Vec::new();
        loop {
            let (got, _) = f.run(Job::Undo, &locate).unwrap();
            match got["label"].as_str() {
                Some(l) => undone.push(l.to_string()),
                None => break,
            }
        }
        assert_eq!(undone, ["Rename Speaker 2 to Ann", "Spoken by Walter", "Spoken by speaker 2", "Find suspect words", "Take 2 words out"]);
        assert_eq!((now(1), now(2)), (transcript(), transcript()));
        let (got, docs) = f.run(Job::Redo, &locate).unwrap();
        assert_eq!((got["label"].as_str(), docs.len()), (Some("Take 2 words out"), 2));
        assert!(now(2)["words"][0]["removed"] == true);
        f.run(Job::Fix { words: vec![Fix { text: Some("Hi".into()), ..fix("lib#1", 0) }], label: String::new() }, &locate).unwrap();
        assert_eq!(f.labels(), (vec!["Take 2 words out".to_string(), "Fix 1 word".into()], vec![]));

        // Refused whole: a word that is not there leaves the other transcript as it was.
        let before = now(1);
        let words = vec![Fix { removed: Some(true), ..fix("lib#1", 1) }, Fix { removed: Some(true), ..fix("lib#2", 99) }];
        assert!(f.run(Job::Fix { words, label: String::new() }, &locate).is_err());
        assert_eq!(now(1), before);
        let err = f.run(Job::Fix { words: vec![fix("lib#3", 0)], label: String::new() }, &locate).unwrap_err();
        assert_eq!(err.to_string(), "it has no transcript");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
