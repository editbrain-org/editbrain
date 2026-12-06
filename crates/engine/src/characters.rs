//! Characters: the people the faces in the takes belong to (faces.rs), each with a
//! name, an actor and a voice, and footage asked for by character, by scene and by the
//! kind of shot.
//!
//! Nothing here reads the footage: every answer is worked out from what FindFaces keeps
//! (each face's time and box, two frames a second, in the library's
//! `faces/<media id>.json`) and from the transcripts' speakers. A character's bigger
//! picture alone reads a frame, with ffmpeg.
//!
//! A take is cut into stretches where the shot's size and how many are in it hold steady
//! for two seconds or more. A shot's size is the largest face's height against the
//! frame's; how many is the faces held with it (a face much smaller than the largest is
//! someone in the background, not in the shot). Over the shoulder is a close-up: the one
//! with their back to camera has no face. Reframes: the size, or who is in the shot,
//! changes within the take; where two or more faces move or grow together it was likely
//! the camera.
//!
//! The files are in libraries, which may be on shared storage: everything that reads
//! them runs on a thread of its own (characters_glue.rs), never the engine's.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Result, anyhow, bail, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::edit_list::Transcript;

pub const F: i64 = timeline::time::FLICKS_PER_SECOND;
/// A person seen fewer times is not listed at all (a face in the crowd, a poster).
pub const SHOWN: i64 = 3;

/// Who is a character and who an occasional face (a bit player, crew caught in a shot):
/// the project's rule, kept with its people ("rule": {"share", "takes"}). A character is
/// seen at least `share` percent as often as the most seen person, and in at least
/// `takes` takes (the takes counted once twice that many have been read for faces: in a
/// project just begun, how often decides alone). Someone named, or
/// marked a character by hand, is one whatever the rule says; someone marked Not a
/// character is not.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rule {
    pub share: f64,
    pub takes: usize,
}

pub const RULE: Rule = Rule { share: 5.0, takes: 5 };

/// The rule as it stands for these people: the numbers a person is held to.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Line {
    pub rule: Rule,
    /// How often the most seen person (not marked Not a character) was seen.
    pub most: i64,
    /// The takes anyone was seen in.
    pub read: usize,
    /// Seen at least this often,
    pub seen: i64,
    /// in at least this many takes: a character.
    pub takes: usize,
}

fn takes_of(p: &Value) -> usize {
    p["media"].as_array().map_or(0, Vec::len)
}

/// Named by a person, not numbered as found ("Person 7").
fn named(p: &Value) -> bool {
    p["name"].as_str().is_some_and(|n| !n.trim().is_empty() && !n.starts_with("Person "))
}

impl Rule {
    pub fn of(people: &Value) -> Rule {
        let r = &people["rule"];
        Rule { share: r["share"].as_f64().filter(|s| (0.0..=100.0).contains(s)).unwrap_or(RULE.share), takes: r["takes"].as_u64().map(|t| t as usize).filter(|t| *t >= 1).unwrap_or(RULE.takes) }
    }

    /// The takes read for faces from which the rule's takes are counted.
    pub fn counted_from(self) -> usize {
        2 * self.takes
    }

    pub fn line(self, people: &Value) -> Line {
        let all = people["people"].as_array().map(Vec::as_slice).unwrap_or_default();
        let most = all.iter().filter(|p| p["hidden"].as_bool() != Some(true)).filter_map(|p| p["n"].as_i64()).max().unwrap_or(0);
        let read = all.iter().flat_map(|p| p["media"].as_array().into_iter().flatten()).filter_map(Value::as_str).collect::<BTreeSet<_>>().len();
        Line { rule: self, most, read, seen: SHOWN.max((most as f64 * self.share / 100.0).ceil() as i64), takes: if read >= self.counted_from() { self.takes } else { 1 } }
    }
}

impl Line {
    pub fn of(people: &Value) -> Line {
        Rule::of(people).line(people)
    }

    /// "character", "occasional" (seen too seldom to be one), or "not" (marked Not a
    /// character by hand).
    pub fn standing(&self, p: &Value) -> &'static str {
        match p["hidden"].as_bool() {
            Some(true) => "not",
            Some(false) => "character",
            None if named(p) || (p["n"].as_i64().unwrap_or(0) >= self.seen && takes_of(p) >= self.takes) => "character",
            None => "occasional",
        }
    }

    pub fn json(&self) -> Value {
        json!({"share": self.rule.share, "takes": self.rule.takes, "most": self.most, "read": self.read, "least_seen": self.seen, "least_takes": self.takes, "counted_from": self.rule.counted_from()})
    }
}

/// The project's rule set: `share` percent and `takes`, either left as it is when None.
/// Whether it changed.
pub fn set_rule(people: &mut Value, share: Option<f64>, takes: Option<u32>) -> Result<bool> {
    let was = Rule::of(people);
    let mut now = was;
    if let Some(s) = share {
        ensure!((0.0..=100.0).contains(&s), "the share is a percentage, 0 to 100");
        now.share = s;
    }
    if let Some(t) = takes {
        ensure!(t >= 1, "the takes are 1 or more");
        now.takes = t as usize;
    }
    if now == was {
        return Ok(false);
    }
    ensure!(people.is_object(), "the project has no people yet");
    people["rule"] = json!({"share": now.share, "takes": now.takes});
    Ok(true)
}

/// The shot sizes, tightest first: (key, name, short name, the least of the frame's
/// height the face fills).
pub const SIZES: [(&str, &str, &str, f64); 5] =
    [("ecu", "Extreme close-up", "ECU", 0.60), ("cu", "Close-up", "CU", 0.35), ("mcu", "Medium close-up", "MCU", 0.22), ("medium", "Medium", "Med", 0.12), ("wide", "Wide", "Wide", 0.0)];
/// How many are in the shot: (key, name, short name, how many faces).
pub const COUNTS: [(&str, &str, &str, usize); 5] = [("two", "Two-shot", "2-shot", 2), ("three", "Three-shot", "3-shot", 3), ("group", "Group", "Group", 4), ("none", "No one", "No one", 0), ("single", "Single", "Single", 1)];
/// The shots as a list shows them: the sizes, then two-shot, three-shot, group, no one.
pub const LIST: [&str; 9] = ["ecu", "cu", "mcu", "medium", "wide", "two", "three", "group", "none"];

/// A face under this share of the largest's height is in the background, not in the shot.
const IN_SHOT: f64 = 0.45;
/// Seconds a size and a count hold to be a stretch; shorter wobbles join their neighbors.
const HOLD: f64 = 2.0;
/// Someone seen in this share of a stretch's frames is in it.
const HELD: f64 = 0.5;
/// Of the frame's width between samples: faces sliding this far together,
const MOVE_SLIDE: f64 = 0.02;
/// or growing this much together,
const MOVE_GROW: f64 = 0.06;
/// this many samples in a row the same way (a second): likely the camera.
const MOVES: usize = 2;
/// A hand fix names a stretch by its ends, each within this many seconds.
const FIX_NEAR: f64 = 0.26;
/// Of an unnamed speaker's talk said while the character alone is in the shot: theirs.
const LONE: f64 = 0.7;

pub fn is_size(key: &str) -> bool {
    SIZES.iter().any(|s| s.0 == key)
}

pub fn is_count(key: &str) -> bool {
    COUNTS.iter().any(|s| s.0 == key)
}

pub fn shot_name(key: &str) -> &'static str {
    SIZES.iter().map(|s| (s.0, s.1)).chain(COUNTS.iter().map(|s| (s.0, s.1))).find(|s| s.0 == key).map_or("", |s| s.1)
}

fn shot_short(key: &str) -> &'static str {
    SIZES.iter().map(|s| (s.0, s.2)).chain(COUNTS.iter().map(|s| (s.0, s.2))).find(|s| s.0 == key).map_or("", |s| s.1)
}

/// The shot size for a face `h` of the frame's height tall.
pub fn size_of(h: f64) -> &'static str {
    SIZES.iter().find(|s| h >= s.3).map_or("wide", |s| s.0)
}

pub fn count_of(n: usize) -> &'static str {
    match n {
        0 => "none",
        1 => "single",
        2 => "two",
        3 => "three",
        _ => "group",
    }
}

fn round3(x: f64) -> f64 {
    (x * 1000.0).round_ties_even() / 1000.0
}

/// A file's faces as FindFaces keeps them, without what only giving people needs.
#[derive(Debug, Default)]
pub struct Take {
    pub fps: f64,
    pub frames: usize,
    /// [t, x, y, w, h, score, i]: seconds; the box as shares of the picture.
    pub faces: Vec<[f64; 7]>,
    /// The person of each face, once given.
    pub people: Vec<i64>,
}

impl Take {
    pub fn from_json(v: &Value) -> Take {
        let faces = v["faces"]
            .as_array()
            .map(|fs| {
                fs.iter()
                    .map(|f| {
                        let mut row = [0.0; 7];
                        for (k, x) in row.iter_mut().enumerate() {
                            *x = f.get(k).and_then(Value::as_f64).unwrap_or(0.0);
                        }
                        row
                    })
                    .collect()
            })
            .unwrap_or_default();
        Take {
            fps: v["fps"].as_f64().filter(|f| *f > 0.0).unwrap_or(2.0),
            frames: v["frames"].as_u64().unwrap_or(0) as usize,
            faces,
            people: v["people"].as_array().map(|p| p.iter().map(|x| x.as_i64().unwrap_or(0)).collect()).unwrap_or_default(),
        }
    }
}

fn stamp_of(path: &Path) -> Option<u64> {
    let t = std::fs::metadata(path).and_then(|m| m.modified()).ok()?;
    Some(t.duration_since(std::time::UNIX_EPOCH).ok()?.as_nanos() as u64)
}

/// A media key's faces, read again only when their file changes; None if they were not
/// found yet.
pub fn load(media: &str) -> Option<Arc<Take>> {
    type Seen = HashMap<PathBuf, (u64, Arc<Take>)>;
    static SEEN: Mutex<Option<Seen>> = Mutex::new(None);
    let (path, _) = crate::faces::path_of(media).ok()?;
    let stamp = stamp_of(&path)?;
    if let Some((s, t)) = SEEN.lock().unwrap().get_or_insert_with(HashMap::new).get(&path)
        && *s == stamp
    {
        return Some(t.clone());
    }
    let v: Value = serde_json::from_slice(&std::fs::read(&path).ok()?).ok()?;
    let t = Arc::new(Take::from_json(&v));
    SEEN.lock().unwrap().get_or_insert_with(HashMap::new).insert(path, (stamp, t.clone()));
    Some(t)
}

/// One stretch of a take: a shot that holds.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Stretch {
    /// Seconds into the file.
    pub t0: f64,
    pub t1: f64,
    /// A `SIZES` key; None with no one in it.
    pub size: Option<String>,
    /// A `COUNTS` key.
    pub count: String,
    pub n: usize,
    /// The people held in it, by id.
    pub people: Vec<i64>,
    /// The largest face's height, of the frame's.
    pub h: f64,
}

/// A take's shots.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Shots {
    pub stretches: Vec<Stretch>,
    /// The size or who is in it changes.
    pub reframes: bool,
    /// Likely the camera moving.
    #[serde(rename = "move")]
    pub moves: bool,
    pub duration: f64,
}

/// (person, x center, height, width), as shares of the frame.
type Sample = (i64, f64, f64, f64);

/// A take's faces by the frame read, in time order, the people in `hidden` left out,
/// and the seconds between samples.
fn samples(d: &Take, hidden: &BTreeSet<i64>) -> (Vec<Vec<Sample>>, f64) {
    let fps = d.fps;
    let mut n = d.frames;
    if let Some(last) = d.faces.iter().map(|f| f[0]).reduce(f64::max) {
        n = n.max((last * fps).round_ties_even() as usize + 1);
    }
    let mut rows = vec![Vec::new(); n];
    for (k, f) in d.faces.iter().enumerate() {
        let pid = d.people.get(k).copied().unwrap_or(0);
        if hidden.contains(&pid) {
            continue;
        }
        let i = (f[0] * fps).round_ties_even();
        if i >= 0.0 && (i as usize) < n {
            rows[i as usize].push((pid, f[1] + f[3] / 2.0, f[4], f[3]));
        }
    }
    (rows, 1.0 / fps)
}

/// The faces of a sample that are in the shot: the largest and those near its size.
fn in_shot(row: &[Sample]) -> Vec<Sample> {
    let Some(top) = row.iter().map(|r| r.2).reduce(f64::max) else { return Vec::new() };
    row.iter().copied().filter(|r| r.2 >= top * IN_SHOT).collect()
}

fn median(xs: &mut [f64]) -> f64 {
    xs.sort_by(f64::total_cmp);
    let n = xs.len();
    if n % 2 == 1 { xs[n / 2] } else { (xs[n / 2 - 1] + xs[n / 2]) / 2.0 }
}

/// A take's stretches from its faces, the people in `hidden` left out.
pub fn shots(d: &Take, hidden: &BTreeSet<i64>) -> Shots {
    let (rows, dt) = samples(d, hidden);
    let kept: Vec<Vec<Sample>> = rows.iter().map(|r| in_shot(r)).collect();
    type Label = (Option<&'static str>, usize);
    let top = |r: &[Sample]| r.iter().map(|x| x.2).fold(f64::MIN, f64::max);
    let labels: Vec<Label> = kept.iter().map(|r| (if r.is_empty() { None } else { Some(size_of(top(r))) }, r.len().min(4))).collect();
    // Wobbles smoothed: each sample takes what most of those within a second of it say.
    let half = ((HOLD / dt / 2.0).round_ties_even() as usize).max(1);
    let smooth: Vec<Label> = (0..labels.len())
        .map(|i| {
            let near = &labels[i.saturating_sub(half)..(i + half + 1).min(labels.len())];
            let mut best: Option<(Label, (usize, bool))> = None;
            for l in near {
                let key = (near.iter().filter(|x| *x == l).count(), *l == labels[i]);
                if best.is_none_or(|b| key > b.1) {
                    best = Some((*l, key));
                }
            }
            best.expect("a sample is near itself").0
        })
        .collect();
    // [first sample, one past the last, label]
    let mut runs: Vec<(usize, usize, Label)> = Vec::new();
    for (i, l) in smooth.iter().enumerate() {
        match runs.last_mut() {
            Some(r) if r.2 == *l => r.1 = i + 1,
            _ => runs.push((i, i + 1, *l)),
        }
    }
    // A run shorter than HOLD joins the longer of its neighbors, the shortest first.
    let least = ((HOLD / dt).round_ties_even() as usize).max(1);
    while runs.len() > 1 {
        let k = (0..runs.len()).min_by_key(|j| runs[*j].1 - runs[*j].0).expect("not empty");
        if runs[k].1 - runs[k].0 >= least {
            break;
        }
        let len = |r: &(usize, usize, Label)| r.1 - r.0;
        let left = k.checked_sub(1);
        let right = (k + 1 < runs.len()).then_some(k + 1);
        let into = match (left, right) {
            (Some(l), None) => l,
            (Some(l), Some(r)) if len(&runs[l]) >= len(&runs[r]) => l,
            (_, Some(r)) => r,
            (None, None) => unreachable!("more than one run"),
        };
        runs[into].0 = runs[into].0.min(runs[k].0);
        runs[into].1 = runs[into].1.max(runs[k].1);
        runs.remove(k);
        // Neighbors now alike are one.
        let mut merged: Vec<(usize, usize, Label)> = Vec::new();
        for r in runs {
            match merged.last_mut() {
                Some(m) if m.2 == r.2 => m.1 = r.1,
                _ => merged.push(r),
            }
        }
        runs = merged;
    }
    let mut out = Vec::new();
    for (a, b, (size, n)) in &runs {
        let mut seen: BTreeMap<i64, usize> = BTreeMap::new();
        for r in &kept[*a..*b] {
            for pid in r.iter().map(|x| x.0).collect::<BTreeSet<_>>() {
                *seen.entry(pid).or_default() += 1;
            }
        }
        let people = seen.iter().filter(|(p, c)| **p != 0 && **c as f64 >= HELD * (b - a) as f64).map(|(p, _)| *p).collect();
        let mut tops: Vec<f64> = kept[*a..*b].iter().filter(|r| !r.is_empty()).map(|r| top(r)).collect();
        out.push(Stretch {
            t0: round3(*a as f64 * dt),
            t1: round3(*b as f64 * dt),
            size: size.map(str::to_owned),
            count: count_of(*n).to_owned(),
            n: *n,
            people,
            h: if tops.is_empty() { 0.0 } else { round3(median(&mut tops)) },
        });
    }
    let with_faces: Vec<&Stretch> = out.iter().filter(|s| s.n > 0).collect();
    let reframes = with_faces.windows(2).any(|w| w[0].size != w[1].size || w[0].n != w[1].n || w[0].people != w[1].people);
    Shots { reframes, moves: moves(&kept) >= MOVES, duration: round3(rows.len() as f64 * dt), stretches: out }
}

/// The longest run of samples in which two or more faces slide or grow together, the
/// same way each time: actors rarely move in step, the camera moves them all. (A run,
/// not a count: a face's box wobbles, and two wobbling the same way once is chance.)
fn moves(kept: &[Vec<Sample>]) -> usize {
    let (mut best, mut run) = (0, 0);
    let mut way: Option<(u8, bool)> = None;
    for w in kept.windows(2) {
        let by = |r: &[Sample]| -> BTreeMap<i64, (f64, f64)> { r.iter().filter(|x| x.0 != 0).map(|x| (x.0, (x.1, x.2))).collect() };
        let (was, now) = (by(&w[0]), by(&w[1]));
        let both: Vec<i64> = was.keys().filter(|p| now.contains_key(p)).copied().collect();
        let mut found = None;
        if both.len() >= 2 {
            let slides: Vec<f64> = both.iter().map(|p| now[p].0 - was[p].0).collect();
            let grows: Vec<f64> = both.iter().filter(|p| was[p].1 > 0.0).map(|p| now[p].1 / was[p].1 - 1.0).collect();
            for (kind, vs, least) in [(0u8, &slides, MOVE_SLIDE), (1u8, &grows, MOVE_GROW)] {
                if vs.len() < 2 {
                    continue;
                }
                let lo = vs.iter().map(|v| v.abs()).fold(f64::MAX, f64::min);
                let hi = vs.iter().map(|v| v.abs()).fold(0.0, f64::max);
                if lo >= least && (vs.iter().all(|v| *v > 0.0) || vs.iter().all(|v| *v < 0.0)) && hi <= 3.0 * lo {
                    found = Some((kind, vs[0] > 0.0));
                    break;
                }
            }
        }
        run = match found {
            Some(_) if found == way => run + 1,
            Some(_) => 1,
            None => 0,
        };
        way = found;
        best = best.max(run);
    }
    best
}

/// The share of the frames read between `start` and `end` (seconds into the take) with
/// the face of someone not in `left`.
pub fn seen_share(d: &Take, start: f64, end: f64, left: &BTreeSet<i64>) -> f64 {
    let fps = d.fps;
    let frames = (((end - start) * fps).round_ties_even() as i64).max(1) as f64;
    let mut seen = BTreeSet::new();
    for (k, f) in d.faces.iter().enumerate() {
        if start - 0.5 / fps <= f[0] && f[0] <= end + 0.5 / fps && d.people.get(k).is_some_and(|p| !left.contains(p)) {
            seen.insert(f[0].to_bits());
        }
    }
    (seen.len() as f64 / frames).min(1.0)
}

/// Who is seen in a file between `start` and `end` (seconds into it): {"scanned",
/// "faces": the share of the frames read there with any face, "people": {id: share},
/// "on_camera": a face seen in half of it or more (null: its faces were not found)}.
pub fn in_view(d: Option<&Take>, start: f64, end: f64) -> Value {
    let Some(d) = d else { return json!({"scanned": false, "faces": 0.0, "people": {}, "on_camera": null}) };
    let fps = d.fps;
    let frames = (((end - start) * fps).round_ties_even() as i64).max(1) as f64;
    let mut seen = BTreeSet::new();
    let mut who: BTreeMap<i64, BTreeSet<u64>> = BTreeMap::new();
    for (k, f) in d.faces.iter().enumerate() {
        if start - 0.5 / fps <= f[0] && f[0] <= end + 0.5 / fps {
            seen.insert(f[0].to_bits());
            if let Some(p) = d.people.get(k) {
                who.entry(*p).or_default().insert(f[0].to_bits());
            }
        }
    }
    let share = (seen.len() as f64 / frames).min(1.0);
    let people: BTreeMap<String, f64> = who.iter().map(|(p, ts)| (p.to_string(), (ts.len() as f64 / frames).min(1.0))).collect();
    json!({"scanned": true, "faces": share, "people": people, "on_camera": share >= 0.5})
}

/// The people as characters read them: names, who is not a character, the shots fixed
/// by hand.
#[derive(Clone, Debug, Default)]
pub struct Cast {
    pub names: BTreeMap<i64, String>,
    /// Those left out of every shot, list and search: marked Not a character, or an
    /// occasional face by the project's rule.
    pub hidden: BTreeSet<i64>,
    /// {media: [[t0, t1, shot]]}.
    pub fixed: Value,
    /// The media each person was seen in.
    pub media: BTreeMap<i64, Vec<String>>,
    /// How often each was seen.
    pub seen: BTreeMap<i64, i64>,
}

impl Cast {
    pub fn of(people: &Value) -> Cast {
        let mut c = Cast { fixed: people.get("fixed").cloned().unwrap_or_else(|| json!({})), ..Default::default() };
        let line = Line::of(people);
        for p in people["people"].as_array().into_iter().flatten() {
            let Some(id) = p["id"].as_i64() else { continue };
            c.names.insert(id, p["name"].as_str().unwrap_or("").to_owned());
            if line.standing(p) != "character" {
                c.hidden.insert(id);
            }
            c.media.insert(id, p["media"].as_array().map(|m| m.iter().filter_map(|x| x.as_str().map(str::to_owned)).collect()).unwrap_or_default());
            c.seen.insert(id, p["n"].as_i64().unwrap_or(0));
        }
        c
    }

    pub fn name(&self, id: i64) -> String {
        self.names.get(&id).cloned().unwrap_or_else(|| format!("Person {id}"))
    }

    /// The characters: by the project's rule, or named or marked one by hand.
    fn characters(&self) -> impl Iterator<Item = i64> + '_ {
        self.names.keys().copied().filter(|p| !self.hidden.contains(p))
    }

    /// The character called `name` (whatever its capitals), the most seen of those.
    pub fn by_name(&self, name: &str) -> Option<i64> {
        let want = name.trim().to_lowercase();
        self.characters().filter(|p| self.names[p].trim().to_lowercase() == want).max_by_key(|p| (self.seen[p], std::cmp::Reverse(*p)))
    }

    /// A character named, or any of the people by id; an error names the characters there are.
    pub fn character(&self, who: &str) -> Result<i64> {
        let w = who.trim();
        let found = if !w.is_empty() && w.bytes().all(|b| b.is_ascii_digit()) { w.parse().ok().filter(|p| self.names.contains_key(p)) } else { self.by_name(w) };
        found.ok_or_else(|| {
            let mut all: Vec<i64> = self.characters().collect();
            all.sort_by_key(|p| std::cmp::Reverse(self.seen[p]));
            let names: Vec<&str> = all.iter().map(|p| self.names[p].as_str()).collect();
            anyhow!("no character called {w}: {}", if names.is_empty() { "none found yet (Find faces)".to_string() } else { names.join(", ") })
        })
    }
}

/// The people's rows as GetCharacters lists them: the characters, most seen first, and
/// with `everyone` the occasional faces (seen `SHOWN` times or more) and those marked
/// Not a character too. A row is as the people keep it, without the numbers faces are
/// told apart by, and with "standing": "character", "occasional" or "not".
pub fn characters(people: &Value, everyone: bool) -> Vec<Value> {
    let line = Line::of(people);
    let mut ps: Vec<Value> = people["people"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|p| line.standing(p) == "character" || (everyone && p["n"].as_i64().unwrap_or(0) >= SHOWN))
        .map(|p| {
            let mut p = p.clone();
            p["standing"] = json!(line.standing(&p));
            if let Some(o) = p.as_object_mut() {
                o.remove("centroid");
            }
            p
        })
        .collect();
    ps.sort_by_key(|p| std::cmp::Reverse(p["n"].as_i64().unwrap_or(0)));
    ps
}

/// A character's actor set, and whether they are Not a character: how many of `ids`
/// changed. An error for one who is not there.
pub fn change(people: &mut Value, ids: &[i64], actor: Option<&str>, hidden: Option<bool>) -> Result<usize> {
    let line = Line::of(people);
    let ps = people.get_mut("people").and_then(Value::as_array_mut).ok_or_else(|| anyhow!("the project has no people yet"))?;
    for id in ids {
        ensure!(ps.iter().any(|p| p["id"].as_i64() == Some(*id)), "the project has no person {id}");
    }
    let mut n = 0;
    for p in ps.iter_mut().filter(|p| p["id"].as_i64().is_some_and(|id| ids.contains(&id))) {
        let mut changed = false;
        if let Some(a) = actor
            && p["actor"].as_str().unwrap_or("") != a.trim()
        {
            p["actor"] = json!(a.trim());
            changed = true;
        }
        // Marked only where it changes what they are: an occasional face marked a
        // character is kept as one, whatever the rule comes to say.
        if let Some(h) = hidden
            && (line.standing(p) == "character") == h
        {
            p["hidden"] = json!(h);
            changed = true;
        }
        n += changed as usize;
    }
    Ok(n)
}

/// The stretch of `media` from `t0` to `t1` (seconds) is a `shot` (a size or a count),
/// said by hand: kept with the people, in place of an earlier say of the same kind for
/// that stretch.
pub fn fix(people: &mut Value, media: &str, t0: f64, t1: f64, shot: &str) -> Result<()> {
    ensure!(is_size(shot) || is_count(shot), "no shot called {shot}: {}", SIZES.iter().map(|s| s.0).chain(COUNTS.iter().map(|s| s.0)).collect::<Vec<_>>().join(", "));
    ensure!(t1 > t0, "a stretch ends after it starts");
    if !people.is_object() {
        *people = crate::faces::no_people();
    }
    if !people["fixed"].is_object() {
        people["fixed"] = json!({});
    }
    let mut rows: Vec<Value> = people["fixed"][media].as_array().cloned().unwrap_or_default();
    rows.retain(|r| {
        let near = (r[0].as_f64().unwrap_or(0.0) - t0).abs() < FIX_NEAR && (r[1].as_f64().unwrap_or(0.0) - t1).abs() < FIX_NEAR;
        !(near && is_size(r[2].as_str().unwrap_or("")) == is_size(shot))
    });
    rows.push(json!([round3(t0), round3(t1), shot]));
    people["fixed"][media] = Value::Array(rows);
    Ok(())
}

/// Stretches as they are with what was said by hand of them (`rows`: [[t0, t1, shot]]).
pub fn fixed(stretches: &[Stretch], rows: &Value) -> Vec<Stretch> {
    let mut out = stretches.to_vec();
    for s in &mut out {
        for r in rows.as_array().into_iter().flatten() {
            let (Some(t0), Some(t1), Some(shot)) = (r[0].as_f64(), r[1].as_f64(), r[2].as_str()) else { continue };
            if (s.t0 - t0).abs() < FIX_NEAR && (s.t1 - t1).abs() < FIX_NEAR {
                if is_size(shot) {
                    s.size = Some(shot.to_owned());
                } else if let Some(c) = COUNTS.iter().find(|c| c.0 == shot) {
                    s.count = shot.to_owned();
                    s.n = c.3;
                    if shot == "none" {
                        s.size = None;
                    }
                }
            }
        }
    }
    out
}

/// (scene, setup, take) from a take's name, as an assistant reads a slate: "36A-4b" is
/// ("36", "36A", "4"); "A36-2" is ("A36", "A36", "2"); with an episode, "3-12G_2" is
/// ("3-12", "3-12G", "2"); no slate: the name for each, take "".
pub fn slate(name: &str) -> (String, String, String) {
    use std::sync::LazyLock;
    // An episode's first: "3-12G_2" is episode 3, scene 12, setup G, take 2. Read as a
    // scene alone, every take of episode 3 would be in "this scene".
    static EPISODE: LazyLock<regex::Regex> = LazyLock::new(|| regex::Regex::new(r"^\s*(\d+)-([A-Za-z]?\d+)([A-Za-z]*)\s*[-_ ]\s*(\d+)").expect("the slate pattern"));
    static PLAIN: LazyLock<regex::Regex> = LazyLock::new(|| regex::Regex::new(r"^\s*([A-Za-z]?\d+)([A-Za-z]*)\s*[-_ ]\s*(\d+)").expect("the slate pattern"));
    if let Some(m) = EPISODE.captures(name) {
        let scene = format!("{}-{}", &m[1], m[2].to_uppercase());
        return (scene.clone(), scene + &m[3].to_uppercase(), m[4].to_string());
    }
    if let Some(m) = PLAIN.captures(name) {
        let scene = m[1].to_uppercase();
        return (scene.clone(), scene + &m[2].to_uppercase(), m[3].to_string());
    }
    let n = name.trim().to_string();
    (n.clone(), n, String::new())
}

/// A scene as it sorts: by its number, then as written.
fn scene_order(scene: &str) -> (u64, String) {
    let digits: String = scene.chars().filter(char::is_ascii_digit).collect();
    (digits.parse().unwrap_or(1 << 30), scene.to_owned())
}

/// A take to look in: a whole clip with a picture.
#[derive(Clone, Debug)]
pub struct Pooled {
    pub clip: u64,
    pub name: String,
    pub scene: String,
    pub setup: String,
    pub take: String,
    pub media: String,
}

/// The picture media of a clip's props, if it plays a file.
pub fn picture_media(props: &Value) -> Option<String> {
    props["editbrain.tracks"].as_array()?.iter().find(|t| t["name"].as_str().is_some_and(|n| n.starts_with('V')) && t["media"].as_str().is_some_and(|m| m.contains('#'))).and_then(|t| t["media"].as_str().map(str::to_owned))
}

/// The takes to look in among the project's clips (objects as GetObjects gives them), in
/// `scenes` (every scene with none given): whole clips with a picture (a subclip is a
/// part of one already here).
pub fn pool(clips: &[Value], scenes: &[String]) -> Vec<Pooled> {
    let want: BTreeSet<String> = scenes.iter().map(|s| s.trim().to_uppercase()).filter(|s| !s.is_empty()).collect();
    let mut out = Vec::new();
    for o in clips {
        let props = &o["props"];
        if props.get("editbrain.subclip_of").is_some_and(|v| !v.is_null() && v.as_u64() != Some(0)) {
            continue;
        }
        let name = props["editbrain.name"].as_str().unwrap_or("");
        let (scene, setup, take) = slate(name);
        if !want.is_empty() && !want.contains(&scene.to_uppercase()) {
            continue;
        }
        if let (Some(media), Some(clip)) = (picture_media(props), o["id"].as_u64()) {
            out.push(Pooled { clip, name: name.to_owned(), scene, setup, take, media });
        }
    }
    out
}

/// Every scene the takes are slated with, in order.
pub fn scenes(pool: &[Pooled]) -> Vec<String> {
    let mut all: Vec<String> = pool.iter().filter(|t| !t.take.is_empty()).map(|t| t.scene.clone()).collect::<BTreeSet<_>>().into_iter().collect();
    all.sort_by_key(|s| scene_order(s));
    all
}

/// The characters a script names (its scenes as LoadScript keeps them), as it writes
/// them, those with the most speeches first.
pub fn script_names(scenes: &[Value]) -> Vec<String> {
    let mut n: BTreeMap<String, usize> = BTreeMap::new();
    for sc in scenes {
        let lines = sc["lines"].as_array().map(Vec::as_slice).unwrap_or_default();
        for (k, line) in lines.iter().enumerate() {
            if line["kind"] == "character" {
                // Who the speech under it is said by, as the script was read.
                if let Some(who) = lines[k + 1..(k + 3).min(lines.len())].iter().find_map(|x| x["who"].as_str().filter(|w| !w.is_empty())) {
                    *n.entry(who.to_owned()).or_default() += 1;
                }
            }
        }
    }
    let mut names: Vec<(&String, &usize)> = n.iter().collect();
    names.sort_by(|a, b| b.1.cmp(a.1).then(a.0.cmp(b.0)));
    // JANE as Jane; McKay left alone.
    names.into_iter().map(|(w, _)| if w.to_uppercase() == *w { title_case(w) } else { w.clone() }).collect()
}

fn title_case(w: &str) -> String {
    let mut out = String::with_capacity(w.len());
    let mut start = true;
    for c in w.chars() {
        if c.is_alphabetic() {
            if start {
                out.extend(c.to_uppercase());
            } else {
                out.extend(c.to_lowercase());
            }
            start = false;
        } else {
            out.push(c);
            start = true;
        }
    }
    out
}

/// How far a look that reads many takes has got, for status.
#[derive(Debug, Default)]
pub struct Looking {
    pub what: &'static str,
    pub done: AtomicU64,
    pub total: AtomicU64,
    pub over: AtomicBool,
}

impl Looking {
    pub fn new(what: &'static str) -> Arc<Looking> {
        Arc::new(Looking { what, ..Default::default() })
    }

    pub fn at(&self, done: usize, total: usize) {
        self.done.store(done as u64, Ordering::Relaxed);
        self.total.store(total as u64, Ordering::Relaxed);
    }
}

/// Each take's shots, worked out once and kept on this machine between runs.
#[derive(Default, Serialize, Deserialize)]
struct Kept {
    hidden: Vec<i64>,
    /// media: (when its faces were written, its shots).
    takes: BTreeMap<String, (u64, Shots)>,
}

fn kept_shots() -> &'static Mutex<HashMap<PathBuf, Kept>> {
    static ALL: std::sync::LazyLock<Mutex<HashMap<PathBuf, Kept>>> = std::sync::LazyLock::new(|| Mutex::new(HashMap::new()));
    &ALL
}

/// A project's own folder name in this machine's cache: a hash of its id.
pub fn project_hash(project: &str) -> String {
    blake3::hash(project.as_bytes()).to_hex()[..16].to_string()
}

fn shots_cache(project: &str) -> PathBuf {
    shared::cache_root().join("shots").join(project_hash(project)).with_extension("json")
}

/// When each of `medias`' faces were last written, each library's faces folder listed
/// once: asking file by file takes minutes on shared storage.
fn stamps(medias: &[String]) -> BTreeMap<String, u64> {
    let mut folders: HashMap<String, HashMap<String, u64>> = HashMap::new();
    let mut out = BTreeMap::new();
    for m in medias {
        let Some((lib, id)) = m.rsplit_once('#') else { continue };
        let listed = folders.entry(lib.to_owned()).or_insert_with(|| {
            let Ok((path, _)) = crate::faces::path_of(&format!("{lib}#0")) else { return HashMap::new() };
            let Some(dir) = path.parent() else { return HashMap::new() };
            std::fs::read_dir(dir)
                .map(|d| {
                    d.flatten()
                        .filter_map(|e| {
                            let name = e.file_name().to_str()?.strip_suffix(".json")?.to_owned();
                            let t = e.metadata().and_then(|m| m.modified()).ok()?.duration_since(std::time::UNIX_EPOCH).ok()?.as_nanos() as u64;
                            Some((name, t))
                        })
                        .collect()
                })
                .unwrap_or_default()
        });
        if let Some(s) = listed.get(id) {
            out.insert(m.clone(), *s);
        }
    }
    out
}

/// The shots of each of `medias` whose faces were found. Worked out again only for a
/// take whose faces changed since, or when who is Not a character changed; kept in this
/// machine's cache between runs (by `project`, its file's path).
pub fn shots_of(project: &str, medias: &[String], hidden: &BTreeSet<i64>, looking: Option<&Looking>) -> BTreeMap<String, Shots> {
    let medias: Vec<String> = medias.iter().cloned().collect::<BTreeSet<_>>().into_iter().collect();
    let path = shots_cache(project);
    let hid: Vec<i64> = hidden.iter().copied().collect();
    let stamps = stamps(&medias);
    // What is kept, taken while the takes are read: two looks at once each read what
    // they lack, and the later one's is kept.
    let mut kept = {
        let mut all = kept_shots().lock().unwrap();
        all.remove(&path).unwrap_or_else(|| std::fs::read(&path).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default())
    };
    if kept.hidden != hid {
        kept.hidden = hid;
        kept.takes.clear();
    }
    let todo: Vec<&String> = medias.iter().filter(|m| stamps.get(*m).is_some_and(|s| kept.takes.get(*m).is_none_or(|k| k.0 != *s))).collect();
    let mut wrote = false;
    for (k, m) in todo.iter().enumerate() {
        if let Some(l) = looking {
            l.at(k, todo.len());
        }
        let Some(d) = load(m) else { continue };
        kept.takes.insert((*m).clone(), (stamps[*m], shots(&d, hidden)));
        wrote = true;
    }
    if let Some(l) = looking {
        l.at(todo.len(), todo.len());
    }
    let out = medias.iter().filter(|m| stamps.contains_key(*m)).filter_map(|m| kept.takes.get(m).map(|k| (m.clone(), k.1.clone()))).collect();
    if wrote
        && let Some(dir) = path.parent()
        && std::fs::create_dir_all(dir).is_ok()
        && let Ok(bytes) = serde_json::to_vec(&kept)
    {
        let tmp = path.with_extension(format!("{}.part", std::process::id()));
        if std::fs::write(&tmp, bytes).is_ok() {
            let _ = std::fs::rename(&tmp, &path);
        }
    }
    kept_shots().lock().unwrap().insert(path, kept);
    out
}

/// A media key's transcript, as the engine finds it.
pub fn transcript(media: &str) -> Option<Arc<Transcript>> {
    crate::word_fixes::locate(media).and_then(|(p, _)| crate::edit_list::load(&p))
}

/// When any of the speakers called `names` (lower case) talks in `media`: [(start, end)]
/// in seconds; None with no transcript or no such speaker.
fn voice(media: &str, names: &BTreeSet<String>) -> Option<Vec<(f64, f64)>> {
    let tr = transcript(media)?;
    let who: BTreeSet<usize> = tr.speakers.iter().enumerate().filter(|(_, n)| names.contains(&n.trim().to_lowercase())).map(|(k, _)| k).collect();
    if who.is_empty() {
        return None;
    }
    Some(tr.words.iter().filter(|w| w.said && w.speaker.is_some_and(|s| who.contains(&s))).map(|w| (w.start, w.end)).collect())
}

/// Seconds of `spans` inside t0..t1.
fn talks(spans: &[(f64, f64)], t0: f64, t1: f64) -> f64 {
    spans.iter().map(|(a, b)| (b.min(t1) - a.max(t0)).max(0.0)).sum()
}

/// A search in a few words, as its results are named: "Jane · Close-up · sc 36".
pub fn describe(who: &[String], shots: &[&str], scenes: &[String], reframes: bool, camera: &str, mode: &str) -> String {
    let mut parts = Vec::new();
    if !who.is_empty() {
        parts.push(who.join(if mode == "with" { " + " } else { " or " }));
    }
    parts.extend(shots.iter().map(|s| shot_name(s).to_owned()));
    if reframes {
        parts.push("Reframes".into());
    }
    match camera {
        "speaking" => parts.push("Speaking".into()),
        "off" => parts.push("Off camera".into()),
        "on" => parts.push("On camera".into()),
        _ => {}
    }
    if !scenes.is_empty() {
        parts.push(format!("sc {}", scenes.join(", ")));
    }
    if parts.is_empty() { "Every take".into() } else { parts.join(" · ") }
}

/// A match in words, as its marker says: "Jane, Tom · Close-up · Two-shot · 0:12 for 28 s".
pub fn match_label(people: &[i64], size: Option<&str>, count: &str, t0: f64, t1: f64, cast: &Cast) -> String {
    let who = people.iter().map(|p| cast.name(*p)).collect::<Vec<_>>().join(", ");
    let mut parts = Vec::new();
    if !who.is_empty() {
        parts.push(who);
    }
    if let Some(s) = size {
        parts.push(shot_name(s).to_owned());
    }
    if count != "single" || size.is_none() {
        parts.push(shot_name(count).to_owned());
    }
    let secs = t0 as i64;
    parts.push(format!("{}:{:02} for {} s", secs / 60, secs % 60, ((t1 - t0).round_ties_even() as i64).max(1)));
    parts.join(" · ")
}

fn flicks(secs: f64) -> i64 {
    (secs * F as f64).round_ties_even() as i64
}

/// What FindShots asks.
#[derive(Clone, Debug, Default)]
pub struct Ask {
    /// Characters, by id.
    pub who: Vec<i64>,
    /// "with": all of them held in the shot; else any.
    pub mode: String,
    pub scenes: Vec<String>,
    pub shots: Vec<String>,
    pub reframes: bool,
    /// "" (seen), "speaking" or "off".
    pub camera: String,
}

/// What is asked, in a few words.
pub fn label(ask: &Ask, cast: &Cast) -> String {
    let asked: Vec<&str> = LIST.iter().copied().filter(|s| ask.shots.iter().any(|x| x == s)).collect();
    describe(&ask.who.iter().map(|w| cast.name(*w)).collect::<Vec<_>>(), &asked, &ask.scenes, ask.reframes, &ask.camera, &ask.mode)
}

/// The takes of `pool` that match, each whole, with every stretch of it that matches,
/// by scene, setup and take: FindShots' answer.
pub fn find(project: &str, pool: &[Pooled], cast: &Cast, ask: &Ask, looking: Option<&Looking>) -> Value {
    let sizes: BTreeSet<&str> = ask.shots.iter().map(String::as_str).filter(|s| is_size(s)).collect();
    let counts: BTreeSet<&str> = ask.shots.iter().map(String::as_str).filter(|s| is_count(s)).collect();
    let medias: Vec<String> = pool.iter().map(|t| t.media.clone()).collect();
    let got = shots_of(project, &medias, &cast.hidden, looking);
    let voices: BTreeSet<String> = ask.who.iter().filter_map(|w| cast.names.get(w)).map(|n| n.trim().to_lowercase()).collect();
    let by_voice = matches!(ask.camera.as_str(), "speaking" | "off");
    let mut out: Vec<(&Pooled, Value)> = Vec::new();
    for t in pool {
        let Some(sh) = got.get(&t.media) else { continue };
        if ask.reframes && !sh.reframes {
            continue;
        }
        let spans = if by_voice && !voices.is_empty() { voice(&t.media, &voices) } else { None };
        if by_voice && spans.as_ref().is_none_or(Vec::is_empty) {
            continue;
        }
        let spans = spans.unwrap_or_default();
        let mut matches = Vec::new();
        for s in fixed(&sh.stretches, &cast.fixed[&t.media]) {
            if !sizes.is_empty() && !s.size.as_deref().is_some_and(|z| sizes.contains(z)) {
                continue;
            }
            if !counts.is_empty() && !counts.contains(s.count.as_str()) {
                continue;
            }
            if ask.camera == "off" {
                if ask.who.iter().any(|w| s.people.contains(w)) || talks(&spans, s.t0, s.t1) < 0.5 {
                    continue;
                }
            } else if !ask.who.is_empty() {
                if ask.mode == "with" && !ask.who.iter().all(|w| s.people.contains(w)) {
                    continue;
                }
                if ask.mode != "with" && !ask.who.iter().any(|w| s.people.contains(w)) {
                    continue;
                }
                if ask.camera == "speaking" && talks(&spans, s.t0, s.t1) < 0.5 {
                    continue;
                }
            } else if sizes.is_empty() && counts.is_empty() && !ask.reframes && s.n == 0 {
                continue; // nothing asked for: every stretch with someone in it
            }
            matches.push(json!({"t0": s.t0, "t1": s.t1, "size": s.size, "count": s.count, "people": s.people,
                                "in": flicks(s.t0), "out": flicks(s.t1), "label": match_label(&s.people, s.size.as_deref(), &s.count, s.t0, s.t1, cast)}));
        }
        let Some(first) = matches.first().cloned() else { continue };
        out.push((
            t,
            json!({"clip": t.clip, "name": t.name, "scene": t.scene, "setup": t.setup, "take": t.take, "media": t.media, "matches": matches,
                   "reframes": sh.reframes, "move": sh.moves, "label": first["label"], "in": first["in"], "out": first["out"]}),
        ));
    }
    out.sort_by_key(|(t, _)| (scene_order(&t.scene).0, t.setup.clone(), t.take.parse::<u64>().unwrap_or(0), t.name.clone()));
    let label = label(ask, cast);
    let read = pool.iter().filter(|t| got.contains_key(&t.media)).count();
    json!({"takes": out.into_iter().map(|(_, v)| v).collect::<Vec<_>>(), "read": read, "unread": pool.len() - read, "label": label})
}

/// The stretch that covers most of t0..t1 of a take, with what was said by hand; None
/// when none does.
pub fn in_take(sh: &Shots, rows: &Value, t0: f64, t1: f64) -> Option<Stretch> {
    let cover = |s: &Stretch| s.t1.min(t1) - s.t0.max(t0);
    let mut best: Option<Stretch> = None;
    for s in fixed(&sh.stretches, rows) {
        if best.as_ref().is_none_or(|b| cover(&s) > cover(b)) {
            best = Some(s);
        }
    }
    best.filter(|b| cover(b) > 0.0)
}

/// A stretch as GetInView's "shot" says it.
pub fn shot_json(s: &Stretch) -> Value {
    json!({"people": s.people, "size": s.size, "count": s.count})
}

/// Who is in some stretches and their kinds of shot, in words: ("Jane, Tom", "CU, Wide,
/// 2-shot"), the most seen first, the shots as the list has them.
pub fn said(stretches: &[Stretch], cast: &Cast) -> (String, String) {
    let mut secs: BTreeMap<i64, f64> = BTreeMap::new();
    let mut kinds = BTreeSet::new();
    for s in stretches {
        for p in &s.people {
            *secs.entry(*p).or_default() += s.t1 - s.t0;
        }
        if let Some(z) = &s.size {
            kinds.insert(z.as_str());
        }
        if s.count != "single" && s.count != "none" {
            kinds.insert(s.count.as_str());
        }
    }
    let mut who: Vec<i64> = secs.keys().copied().collect();
    who.sort_by(|a, b| secs[b].total_cmp(&secs[a]));
    (who.iter().map(|p| cast.name(*p)).collect::<Vec<_>>().join(", "), LIST.iter().filter(|k| kinds.contains(*k)).map(|k| shot_short(k)).collect::<Vec<_>>().join(", "))
}

/// A sequence item as a look needs it: where it is and what file it plays.
#[derive(Clone, Debug)]
pub struct Played {
    pub start: i64,
    pub dur: i64,
    /// The clip it plays (0: none), and that clip's name.
    pub clip: u64,
    pub name: String,
    pub media: Option<String>,
    /// Where the file's own time 0 falls in the sequence.
    pub base: i64,
}

/// A sequence's tracks as a look needs them (GetTimeline's json): (picture tracks, the
/// topmost first; sound tracks).
pub fn played(timeline: &Value) -> (Vec<Vec<Played>>, Vec<Vec<Played>>) {
    let mut pics: Vec<(i64, Vec<Played>)> = Vec::new();
    let mut sound = Vec::new();
    for t in timeline["tracks"].as_array().into_iter().flatten() {
        let items: Vec<Played> = t["items"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|it| {
                let (start, dur) = (it["start"].as_i64().unwrap_or(0), it["dur"].as_i64().unwrap_or(0));
                Played {
                    start,
                    dur,
                    clip: it["source"]["Clip"]["clip"].as_u64().unwrap_or(0),
                    name: String::new(),
                    media: it["plays"]["media"].as_str().map(str::to_owned),
                    base: start - it["source_in"].as_i64().unwrap_or(0) - it["plays"]["offset"].as_i64().unwrap_or(0),
                }
            })
            .collect();
        if t["kind"] == "Video" {
            pics.push((t["number"].as_i64().unwrap_or(0), items));
        } else {
            sound.push(items);
        }
    }
    pics.sort_by_key(|t| std::cmp::Reverse(t.0));
    (pics.into_iter().map(|t| t.1).collect(), sound)
}

/// Who is on screen at `at` (flicks) and in what shot, from the topmost picture track
/// playing a take whose faces were found: {"people": [names], "ids", "size", "count",
/// "clip": the take's name}, or null.
pub fn on_screen(project: &str, pics: &[Vec<Played>], at: i64, cast: &Cast) -> Value {
    for t in pics {
        for it in t.iter().filter(|it| it.start <= at && at < it.start + it.dur) {
            let Some(media) = &it.media else { continue };
            let secs = (at - it.base) as f64 / F as f64;
            let got = shots_of(project, std::slice::from_ref(media), &cast.hidden, None);
            let Some(s) = got.get(media).and_then(|sh| in_take(sh, &cast.fixed[media], secs, secs + 0.5)) else { continue };
            return json!({"people": s.people.iter().map(|p| cast.name(*p)).collect::<Vec<_>>(), "ids": s.people, "size": s.size, "count": s.count, "clip": it.name});
        }
    }
    Value::Null
}

fn joined(mut spans: Vec<(i64, i64)>) -> Vec<(i64, i64)> {
    spans.sort();
    let mut out: Vec<(i64, i64)> = Vec::new();
    for (a, b) in spans {
        match out.last_mut() {
            Some(l) if a <= l.1 => l.1 = l.1.max(b),
            _ => out.push((a, b)),
        }
    }
    out
}

fn round2(x: f64) -> f64 {
    (x * 100.0).round_ties_even() / 100.0
}

/// How long each character is on screen in a sequence and how long each speaks, in
/// seconds: [{"id", "name", "seen", "speaks"}], the most seen first. Seen: held in the
/// shot of a picture item not covered by one above it. Speaks: their voice (a speaker of
/// their name) talking in a sound item's part of its take.
pub fn screen_time(project: &str, pics: &[Vec<Played>], sound: &[Vec<Played>], cast: &Cast, looking: Option<&Looking>) -> Value {
    let medias: Vec<String> = pics.iter().flatten().filter_map(|it| it.media.clone()).collect();
    let got = shots_of(project, &medias, &cast.hidden, looking);
    let mut seen: BTreeMap<i64, i64> = BTreeMap::new();
    let mut speaks: BTreeMap<i64, f64> = BTreeMap::new();
    // The sequence already shown by a track above.
    let mut covered: Vec<(i64, i64)> = Vec::new();
    for t in pics {
        let mut mine = Vec::new();
        for it in t {
            let (a, b) = (it.start, it.start + it.dur);
            mine.push((a, b));
            let Some(media) = &it.media else { continue };
            let Some(sh) = got.get(media) else { continue };
            for s in fixed(&sh.stretches, &cast.fixed[media]) {
                let (lo, hi) = (a.max(it.base + (s.t0 * F as f64) as i64), b.min(it.base + (s.t1 * F as f64) as i64));
                if hi <= lo || s.people.is_empty() {
                    continue;
                }
                let shown = (hi - lo) - covered.iter().map(|(c0, c1)| (hi.min(*c1) - lo.max(*c0)).max(0)).sum::<i64>();
                for p in &s.people {
                    *seen.entry(*p).or_default() += shown.max(0);
                }
            }
        }
        covered.extend(mine);
        covered = joined(covered);
    }
    let by_voice: BTreeMap<String, i64> = cast.names.iter().filter(|(p, _)| !cast.hidden.contains(p)).map(|(p, n)| (n.trim().to_lowercase(), *p)).collect();
    let mut done = BTreeSet::new();
    for it in sound.iter().flatten() {
        let Some(media) = &it.media else { continue };
        let (a, b) = ((it.start - it.base) as f64 / F as f64, (it.start + it.dur - it.base) as f64 / F as f64);
        // The same sound on a second track (a stereo pair) is counted once.
        if !done.insert((media.clone(), (a * 100.0).round_ties_even() as i64, (b * 100.0).round_ties_even() as i64)) {
            continue;
        }
        let Some(tr) = transcript(media) else { continue };
        for w in tr.words.iter().filter(|w| w.said) {
            let Some(p) = w.speaker.and_then(|k| tr.speakers.get(k)).and_then(|n| by_voice.get(&n.trim().to_lowercase())) else { continue };
            *speaks.entry(*p).or_default() += (b.min(w.end) - a.max(w.start)).max(0.0);
        }
    }
    let ids: BTreeSet<i64> = seen.keys().chain(speaks.keys()).copied().filter(|p| !cast.hidden.contains(p)).collect();
    let mut out: Vec<(f64, f64, String, i64)> = ids.into_iter().map(|p| (round2(seen.get(&p).copied().unwrap_or(0) as f64 / F as f64), round2(speaks.get(&p).copied().unwrap_or(0.0)), cast.name(p), p)).collect();
    out.sort_by(|x, y| y.0.total_cmp(&x.0).then(y.1.total_cmp(&x.1)).then(x.2.cmp(&y.2)));
    Value::Array(out.into_iter().map(|(seen, speaks, name, id)| json!({"id": id, "name": name, "seen": seen, "speaks": speaks})).collect())
}

/// The takes where an unnamed speaker ("Speaker 2") talks mostly while character `id`
/// alone is in the shot: (media, speaker index), to be named as the character is.
pub fn voice_takes(project: &str, cast: &Cast, id: i64) -> Vec<(String, usize)> {
    let Some(medias) = cast.media.get(&id) else { return Vec::new() };
    let got = shots_of(project, medias, &cast.hidden, None);
    let mut out = Vec::new();
    for m in medias {
        let (Some(sh), Some(tr)) = (got.get(m), transcript(m)) else { continue };
        let alone: Vec<(f64, f64)> = sh.stretches.iter().filter(|s| s.people == [id]).map(|s| (s.t0, s.t1)).collect();
        if alone.is_empty() {
            continue;
        }
        for (k, name) in tr.speakers.iter().enumerate() {
            if !name.starts_with("Speaker ") {
                continue;
            }
            let spans: Vec<(f64, f64)> = tr.words.iter().filter(|w| w.said && w.speaker == Some(k)).map(|w| (w.start, w.end)).collect();
            let total: f64 = spans.iter().map(|(a, b)| b - a).sum();
            if total >= 1.0 && alone.iter().map(|(a, b)| talks(&spans, *a, *b)).sum::<f64>() >= LONE * total {
                out.push((m.clone(), k));
                break;
            }
        }
    }
    out
}

// A character's picture: bigger and closer than the small ones kept with each take.

/// Pixels a side.
const PICTURE_SIDE: u32 = 256;
/// Of a person's takes looked through for their closest, clearest face.
const PICTURE_TAKES: usize = 24;
/// The picture's side against the face's: the head and a little round it.
const PICTURE_ROOM: f64 = 1.7;
/// Takes a picture is cut from, the best lit kept.
const PICTURE_TRIES: usize = 6;
/// The longest a frame is waited for.
const FRAME_WAIT: Duration = Duration::from_secs(60);
/// The side of the small gray copy a picture is judged by.
const LIT_SIDE: usize = 64;

/// Where a person's picture is kept on this machine (made again whenever wanted).
pub fn picture_path(project: &str, id: i64) -> PathBuf {
    shared::cache_root().join("face-pictures").join(project_hash(project)).join(id.to_string()).with_extension("jpg")
}

/// A person's small picture, as kept with the take their face was first found in
/// ({"media", "i"}): JPEG bytes.
pub fn crop(face: &Value) -> Option<Vec<u8>> {
    let (path, _) = crate::faces::path_of(face["media"].as_str()?).ok()?;
    let file: Value = serde_json::from_slice(&std::fs::read(path).ok()?).ok()?;
    crate::faces::bytes_of(file["crops"][face["i"].as_i64()?.to_string()].as_str()?).ok()
}

/// A program run to its end, or stopped after `wait`: its output if it succeeded.
fn run(cmd: &mut Command, wait: Duration) -> Option<Vec<u8>> {
    use std::io::Read;
    let mut child = cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
    let mut out = child.stdout.take()?;
    let reader = std::thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = out.read_to_end(&mut buf);
        buf
    });
    let t0 = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                let buf = reader.join().ok()?;
                return status.success().then_some(buf);
            }
            Ok(None) if t0.elapsed() < wait => std::thread::sleep(Duration::from_millis(20)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return None;
            }
        }
    }
}

/// How good a picture of a face this is, more the better, from a small gray copy of it
/// (`LIT_SIDE` square, 0 to 1): how sharp its middle is (a face out of focus scores low
/// however well lit), less where it is nearly all dark or all bright.
pub fn lit(gray: &[f64]) -> f64 {
    let n = LIT_SIDE;
    if gray.len() != n * n {
        return 0.0;
    }
    let (lo, hi) = (n / 5, n - n.div_ceil(5));
    let at = |x: usize, y: usize| gray[y * n + x];
    let side = hi - lo;
    let mut all = Vec::with_capacity(side * side);
    let (mut dy, mut dx) = (0.0, 0.0);
    for y in lo..hi {
        for x in lo..hi {
            all.push(at(x, y));
            if y + 1 < hi {
                dy += (at(x, y + 1) - at(x, y)).abs();
            }
            if x + 1 < hi {
                dx += (at(x + 1, y) - at(x, y)).abs();
            }
        }
    }
    let between = (side * (side - 1)) as f64;
    let mean = all.iter().sum::<f64>() / all.len() as f64;
    let std = (all.iter().map(|v| (v - mean) * (v - mean)).sum::<f64>() / all.len() as f64).sqrt();
    // Edges against contrast: a soft picture has contrast and few edges, whatever its
    // light; then how much of it can be seen at all.
    let sharp = (dy / between + dx / between) / (std + 0.02);
    sharp * (mean / 0.12).min(1.0) * if mean < 0.8 { 1.0 } else { 0.5 }
}

/// A person's picture made and kept: of the faces found as theirs in up to
/// `PICTURE_TAKES` of their takes (`medias`), the clear ones nearest a close-up are tried
/// (the best of each of up to `PICTURE_TRIES` takes: a face 25 to 50% of the frame's
/// height, so the head fits with room round it), each cut from its frame, and the best
/// lit kept: a night scene's is passed over when a day's is there. One frame is read
/// from each take tried. Whether one was made.
pub fn make_picture(project: &str, id: i64, medias: &[String]) -> Result<bool> {
    let mut found: Vec<(f64, &String, [f64; 7])> = Vec::new();
    for media in medias.iter().take(PICTURE_TAKES) {
        let Some(d) = load(media) else { continue };
        let mut best: Option<(f64, [f64; 7])> = None;
        for (k, f) in d.faces.iter().enumerate() {
            if d.people.get(k) == Some(&id) {
                let score = f[5] * if f[4] <= 0.5 { f[4] } else { (1.0 - f[4]).max(0.05) };
                if best.is_none_or(|b| score > b.0) {
                    best = Some((score, *f));
                }
            }
        }
        if let Some((score, f)) = best {
            found.push((score, media, f));
        }
    }
    if found.is_empty() {
        return Ok(false);
    }
    found.sort_by(|a, b| b.0.total_cmp(&a.0));
    let out = picture_path(project, id);
    std::fs::create_dir_all(out.parent().ok_or_else(|| anyhow!("no folder for pictures"))?)?;
    // (how well lit, its file)
    let mut made: Vec<(f64, PathBuf)> = Vec::new();
    for (n, (_, media, f)) in found.iter().take(PICTURE_TRIES).enumerate() {
        let Some(file) = media_file(media) else { continue };
        let (cx, cy) = (f[1] + f[3] / 2.0, f[2] + f[4] / 2.0);
        let side = format!("min(min(iw\\,ih)\\,max(iw*{:.5}\\,ih*{:.5})*{PICTURE_ROOM})", f[3], f[4]);
        let cut = format!("crop={side}:{side}:max(0\\,min(iw-ow\\,iw*{cx:.5}-ow/2)):max(0\\,min(ih-oh\\,ih*{cy:.5}-oh/2)),scale={PICTURE_SIDE}:{PICTURE_SIDE}:flags=lanczos");
        let tmp = out.with_extension(format!("try{n}.jpg"));
        let got = run(Command::new("ffmpeg").args(["-v", "error", "-y", "-ss", &format!("{:.3}", f[0].max(0.0)), "-i"]).arg(&file).args(["-frames:v", "1", "-vf", &cut, "-q:v", "3"]).arg(&tmp), FRAME_WAIT);
        if got.is_none() || std::fs::metadata(&tmp).map_or(0, |m| m.len()) < 200 {
            let _ = std::fs::remove_file(&tmp);
            continue;
        }
        let gray = run(Command::new("ffmpeg").args(["-v", "error", "-i"]).arg(&tmp).args(["-frames:v", "1", "-vf", &format!("scale={LIT_SIDE}:{LIT_SIDE}:flags=area,format=gray"), "-f", "rawvideo", "-"]), FRAME_WAIT).unwrap_or_default();
        made.push((lit(&gray.iter().map(|b| *b as f64 / 255.0).collect::<Vec<_>>()), tmp));
    }
    let Some(keep) = made.iter().max_by(|a, b| a.0.total_cmp(&b.0)).map(|m| m.1.clone()) else { return Ok(false) };
    std::fs::rename(&keep, &out)?;
    for (_, tmp) in made.iter().filter(|m| m.1 != keep) {
        let _ = std::fs::remove_file(tmp);
    }
    Ok(true)
}

/// The file a media key plays, if it is there.
fn media_file(media: &str) -> Option<PathBuf> {
    let (lib, id) = media.rsplit_once('#')?;
    let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib).ok()? } else { PathBuf::from(lib) };
    let path = ingest::catalog::Catalog::open_existing(&dir).ok()?.indexed(id.parse().ok()?).ok()?.path;
    path.exists().then_some(path)
}

/// A person's picture as JPEG bytes: the bigger one if it has been made (`true`), else
/// the small one kept with a take; None with neither.
pub fn picture(project: &str, id: i64, face: &Value) -> Option<(Vec<u8>, bool)> {
    match std::fs::read(picture_path(project, id)) {
        Ok(b) => Some((b, true)),
        Err(_) => crop(face).map(|b| (b, false)),
    }
}

/// Refused with the reason when a shot key is not one.
pub fn check_shots(shots: &[String]) -> Result<()> {
    if let Some(bad) = shots.iter().find(|s| !is_size(s) && !is_count(s)) {
        bail!("no shot called {bad}: {}", SIZES.iter().map(|s| s.0).chain(COUNTS.iter().map(|s| s.0)).collect::<Vec<_>>().join(", "));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A take of spans (from, to, [(person, x center, height)]) at two frames a second.
    fn take(spans: &[(f64, f64, Vec<(i64, f64, f64)>)]) -> Take {
        let mut d = Take { fps: 2.0, ..Default::default() };
        let end = spans.iter().map(|s| s.1).fold(0.0, f64::max);
        d.frames = (end * 2.0) as usize;
        for k in 0..d.frames {
            let t = k as f64 / 2.0;
            for (a, b, faces) in spans {
                if *a <= t && t < *b {
                    for (p, x, h) in faces {
                        d.faces.push([t, x - h * 0.3, 0.2, h * 0.6, *h, 0.9, d.faces.len() as f64]);
                        d.people.push(*p);
                    }
                }
            }
        }
        d
    }

    fn shape(s: &Shots) -> Vec<(f64, f64, Option<&str>, &str, Vec<i64>)> {
        s.stretches.iter().map(|x| (x.t0, x.t1, x.size.as_deref(), x.count.as_str(), x.people.clone())).collect()
    }

    #[test]
    fn stretches() {
        let none = BTreeSet::new();
        let d = take(&[(0.0, 10.0, vec![(1, 0.3, 0.10), (2, 0.7, 0.09)]), (10.0, 14.0, vec![(1, 0.5, 0.45)]), (14.0, 14.5, vec![(1, 0.5, 0.30)]), (14.5, 20.0, vec![(1, 0.5, 0.45)]), (20.0, 26.0, vec![])]);
        let r = shots(&d, &none);
        assert_eq!(shape(&r), vec![(0.0, 10.0, Some("wide"), "two", vec![1, 2]), (10.0, 20.0, Some("cu"), "single", vec![1]), (20.0, 26.0, None, "none", vec![])]);
        assert!(r.reframes && !r.moves);
        assert_eq!(r.duration, 26.0);
        let sizes: Vec<&str> = [0.7, 0.6, 0.5, 0.35, 0.3, 0.22, 0.15, 0.12, 0.05].iter().map(|h| size_of(*h)).collect();
        assert_eq!(sizes, ["ecu", "ecu", "cu", "cu", "mcu", "mcu", "medium", "medium", "wide"]);
        // A small face behind is not in the shot.
        let r = shots(&take(&[(0.0, 8.0, vec![(1, 0.5, 0.45), (9, 0.9, 0.08)])]), &none);
        assert_eq!(shape(&r), vec![(0.0, 8.0, Some("cu"), "single", vec![1])]);
        // Someone marked Not a character leaves the shot.
        let d2 = take(&[(0.0, 8.0, vec![(1, 0.3, 0.2), (2, 0.7, 0.2)])]);
        assert_eq!(shape(&shots(&d2, &none))[0].3, "two");
        assert_eq!(shape(&shots(&d2, &BTreeSet::from([2])))[0].3, "single");
    }

    #[test]
    fn camera_moves() {
        let none = BTreeSet::new();
        let mut d = Take { fps: 2.0, frames: 16, ..Default::default() };
        for k in 0..16 {
            let t = k as f64 / 2.0;
            for (p, x) in [(1, 0.2 + 0.04 * t), (2, 0.5 + 0.04 * t)] {
                d.faces.push([t, x - 0.06, 0.2, 0.12, 0.2, 0.9, 0.0]);
                d.people.push(p);
            }
        }
        assert!(shots(&d, &none).moves, "two faces sliding together: the camera");
        let mut still = Take { fps: 2.0, frames: 16, ..Default::default() };
        for k in 0..16 {
            let t = k as f64 / 2.0;
            for (p, x) in [(1, 0.2 + 0.04 * t), (2, 0.7)] {
                still.faces.push([t, x - 0.06, 0.2, 0.12, 0.2, 0.9, 0.0]);
                still.people.push(p);
            }
        }
        assert!(!shots(&still, &none).moves, "one walking, one still: not the camera");
        let mut push = Take { fps: 2.0, frames: 16, ..Default::default() };
        for k in 0..16 {
            let t = k as f64 / 2.0;
            for (p, x, h) in [(1, 0.5, 0.2 * 1.15f64.powf(t)), (2, 0.8, 0.18 * 1.15f64.powf(t))] {
                push.faces.push([t, x - h * 0.35, 0.3, h * 0.7, h, 0.95, 0.0]);
                push.people.push(p);
            }
        }
        assert!(shots(&push, &none).moves, "two faces growing together: the camera (a push-in)");
    }

    #[test]
    fn who_is_a_character() {
        let m = |n: usize| (0..n).map(|k| format!("a#{k}")).collect::<Vec<_>>();
        let mut people = json!({"people": [
            {"id": 1, "name": "Person 1", "n": 3000, "media": m(40)}, {"id": 2, "name": "Person 2", "n": 2000, "media": m(30)},
            {"id": 3, "name": "Person 3", "n": 149, "media": m(12)},  // under 5% of 3000
            {"id": 4, "name": "Person 4", "n": 400, "media": m(4)},   // often, in too few takes
            {"id": 5, "name": "The Grip", "n": 6, "media": m(2)},     // named: a character whatever the rule says
            {"id": 6, "name": "Person 6", "n": 2, "media": m(1)},     // a face in the crowd
        ]});
        let line = Line::of(&people);
        assert_eq!((line.most, line.read, line.seen, line.takes), (3000, 40, 150, 5));
        let ids = |v: Vec<Value>| v.iter().map(|p| p["id"].as_i64().unwrap()).collect::<Vec<_>>();
        assert_eq!(ids(characters(&people, false)), [1, 2, 5]);
        assert_eq!(ids(characters(&people, true)), [1, 2, 4, 3, 5], "with everyone: the occasional faces too, never a face in the crowd");
        assert_eq!(characters(&people, true)[2]["standing"], "occasional");
        assert_eq!(Cast::of(&people).hidden, BTreeSet::from([3, 4, 6]));
        // Marked by hand either way, whatever the rule says.
        assert_eq!(change(&mut people, &[3], None, Some(false)).unwrap(), 1);
        assert_eq!(change(&mut people, &[3], None, Some(false)).unwrap(), 0, "already a character");
        assert_eq!(change(&mut people, &[1], None, Some(true)).unwrap(), 1);
        assert_eq!(ids(characters(&people, false)), [2, 3, 5]);
        assert_eq!(Line::of(&people).most, 2000, "one marked Not a character is not who the rest are held to");
        // The rule set: kept with the people, each number alone or both.
        assert!(set_rule(&mut people, Some(25.0), None).unwrap());
        assert!(!set_rule(&mut people, Some(25.0), Some(5)).unwrap(), "as it is: nothing changed");
        assert_eq!(Line::of(&people).seen, 500);
        assert!(set_rule(&mut people, None, Some(2)).unwrap());
        assert_eq!(Rule::of(&people), Rule { share: 25.0, takes: 2 });
        assert!(set_rule(&mut people, Some(101.0), None).is_err() && set_rule(&mut people, None, Some(0)).is_err());
        // Few takes read yet (fewer than twice the rule's): how often decides alone.
        let early = json!({"people": [{"id": 1, "name": "Person 1", "n": 90, "media": m(9)}, {"id": 2, "name": "Person 2", "n": 40, "media": m(1)}, {"id": 3, "name": "Person 3", "n": 4, "media": m(1)}]});
        assert_eq!((Line::of(&early).takes, ids(characters(&early, false))), (1, vec![1, 2]));
    }

    #[test]
    fn views_and_fixes() {
        let d = take(&[(8.0, 11.0, vec![(1, 0.5, 0.4)])]);
        let v = in_view(Some(&d), 8.0, 10.6);
        assert_eq!(v["on_camera"], true);
        assert_eq!(v["people"]["1"], 1.0);
        assert_eq!(in_view(Some(&d), 12.0, 15.3)["on_camera"], false);
        assert_eq!(in_view(None, 0.0, 5.0)["on_camera"], Value::Null);
        let mut people = json!({"people": [{"id": 1, "name": "Jane", "n": 9}, {"id": 2, "name": "Tom", "n": 5}, {"id": 3, "name": "Person 3", "n": 1}], "next": 4});
        assert_eq!(change(&mut people, &[1], Some(" Ann Actor "), None).unwrap(), 1);
        assert_eq!(change(&mut people, &[1, 2], None, Some(true)).unwrap(), 2);
        assert_eq!(change(&mut people, &[1, 2], None, Some(true)).unwrap(), 0);
        assert!(change(&mut people, &[9], None, Some(true)).is_err());
        assert_eq!(people["people"][0]["actor"], "Ann Actor");
        assert_eq!(characters(&people, false).len(), 0);
        assert_eq!(characters(&people, true).len(), 2);
        change(&mut people, &[1, 2], None, Some(false)).unwrap();
        let cast = Cast::of(&people);
        assert_eq!(cast.character("jane").unwrap(), 1);
        assert_eq!(cast.character("2").unwrap(), 2);
        assert!(cast.character("Nobody").unwrap_err().to_string().contains("no character called Nobody: Jane, Tom"));
        fix(&mut people, "lib#1", 8.0, 14.0, "mcu").unwrap();
        fix(&mut people, "lib#1", 8.1, 14.1, "cu").unwrap();
        fix(&mut people, "lib#1", 8.0, 14.0, "two").unwrap();
        assert_eq!(people["fixed"]["lib#1"], json!([[8.1, 14.1, "cu"], [8.0, 14.0, "two"]]));
        assert!(fix(&mut people, "lib#1", 8.0, 14.0, "huge").is_err());
        let s = Stretch { t0: 8.0, t1: 14.0, size: Some("wide".into()), count: "single".into(), n: 1, people: vec![1], h: 0.1 };
        let f = fixed(&[s], &people["fixed"]["lib#1"]);
        assert_eq!((f[0].size.as_deref(), f[0].count.as_str(), f[0].n), (Some("cu"), "two", 2));
    }

    #[test]
    fn words() {
        assert_eq!(slate("36A-4b"), ("36".into(), "36A".into(), "4".into()));
        assert_eq!(slate("A36-2"), ("A36".into(), "A36".into(), "2".into()));
        assert_eq!(slate("3-12G_2"), ("3-12".into(), "3-12G".into(), "2".into()));
        assert_eq!(slate("3-V83A_2_a*"), ("3-V83".into(), "3-V83A".into(), "2".into()));
        assert_eq!(slate("1AB-2"), ("1".into(), "1AB".into(), "2".into()));
        assert_eq!(slate("A36-2a"), ("A36".into(), "A36".into(), "2".into()));
        assert_eq!(slate(" wild track "), ("wild track".into(), "wild track".into(), String::new()));
        assert_eq!(describe(&["Jane".into()], &["cu"], &["36".into()], false, "", "with"), "Jane · Close-up · sc 36");
        assert_eq!(describe(&["Jane".into(), "Tom".into()], &["two"], &[], false, "", "with"), "Jane + Tom · Two-shot");
        assert_eq!(describe(&[], &[], &[], false, "", "with"), "Every take");
        let cast = Cast::of(&json!({"people": [{"id": 1, "name": "Jane", "n": 9}]}));
        assert_eq!(match_label(&[1, 7], Some("cu"), "two", 72.0, 100.4, &cast), "Jane, Person 7 · Close-up · Two-shot · 1:12 for 28 s");
        assert_eq!(match_label(&[], None, "none", 3.0, 3.2, &cast), "No one · 0:03 for 1 s");
        let scenes = [json!({"lines": [{"kind": "character", "text": "JANE"}, {"kind": "dialogue", "who": "JANE"}, {"kind": "character", "text": "McKay (O.S.)"}, {"kind": "parenthetical"}, {"kind": "dialogue", "who": "McKay"},
                                        {"kind": "character", "text": "JANE"}, {"kind": "dialogue", "who": "JANE"}]})];
        assert_eq!(script_names(&scenes), ["Jane", "McKay"]);
        let mut flat = vec![0.5; LIT_SIDE * LIT_SIDE];
        assert!(lit(&flat) < 1e-9, "nothing to see in a flat picture");
        for (k, v) in flat.iter_mut().enumerate() {
            *v = if (k / 4 + k / LIT_SIDE / 4) % 2 == 0 { 0.3 } else { 0.7 };
        }
        let dark: Vec<f64> = flat.iter().map(|v| v * 0.1).collect();
        assert!(lit(&flat) > lit(&dark) && lit(&dark) > 0.0, "the same picture too dark scores lower");
    }
}
