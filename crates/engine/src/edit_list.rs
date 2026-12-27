//! Editing by transcript: the words of a clip or a sequence in its own time (GetWords),
//! in and out points round words (padded, never into another word), and the edit list,
//! lines gathered by their words and made into a sequence (EditList,
//! MakeSequenceFromEditList).
//!
//! Transcripts are the libraries' (`<library>/transcripts/<media id>.json`, written by
//! python/transcribe.py and fixed by word_fixes.rs); they are read here, cached by mtime.
//! The edit list is kept in the project's view (`editbrain.edit_list` on the project),
//! so it is saved with it and never an undo step of the project: it has an undo of its
//! own, the controller's, for each project while the engine runs.
//!
//! A row: {"id", "source": {"clip": id} or {"sequence": id}, "in", "out" (flicks in the
//! source's own time), "rate" [num, den], "text" (its words), "tracks" (the source tracks
//! it brings, "V1", "A1"...; null: all of them)}. Who says a row's words is not kept in
//! it but read from the transcripts each time (`speakers_of`), so renaming a speaker
//! shows at once.

use text::tx;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use anyhow::{Result, anyhow};
use serde::{Deserialize, Serialize};
use timeline::time::{FLICKS_PER_SAMPLE, FLICKS_PER_SECOND};

/// The project view value holding the rows.
pub const KEY: &str = "editbrain.edit_list";
/// Preferences: frames of pause kept before and after words marked.
pub const PAD_IN: &str = "transcript.pad_in";
pub const PAD_OUT: &str = "transcript.pad_out";
/// Their defaults: the first sound whole, the last's fall away.
pub const PADS: (i64, i64) = (3, 5);

pub struct Word {
    pub text: String,
    pub start: f64,
    pub end: f64,
    /// Not taken out (`removed`).
    pub said: bool,
    /// Who says it: an index into the transcript's speakers, if they were found.
    pub speaker: Option<usize>,
}

pub struct Transcript {
    pub words: Vec<Word>,
    /// pauses[k]: the silence before word k (the last, after the last word), seconds.
    pub pauses: Vec<(f64, f64)>,
    /// The names of the voices found in it ("Speaker 1"... until the user names them).
    pub speakers: Vec<String>,
    /// Each sentence's first and last word (none in a transcript written before they were kept).
    pub sentences: Vec<(usize, usize)>,
}

impl Transcript {
    /// The name of who says word `i`, if speakers were found.
    pub fn speaker(&self, i: usize) -> Option<&str> {
        self.words.get(i)?.speaker.and_then(|k| self.speakers.get(k)).map(String::as_str)
    }
}

/// A transcript as its file has it, read again only when the file changes. Its change
/// time is asked without holding the engine's thread on storage that has stopped
/// answering (platform::fs::modified_soon): meanwhile a transcript read before is given
/// as it was, and one never read is none.
pub fn load(path: &Path) -> Option<Arc<Transcript>> {
    type Seen = HashMap<PathBuf, (std::time::SystemTime, Arc<Transcript>)>;
    static SEEN: Mutex<Option<Seen>> = Mutex::new(None);
    let stamp = platform::fs::modified_soon(path)?;
    if let Some((s, t)) = SEEN.lock().unwrap().get_or_insert_with(HashMap::new).get(path)
        && *s == stamp
    {
        return Some(t.clone());
    }
    let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(shared::local(path)?).ok()?).ok()?;
    let words = v["words"]
        .as_array()?
        .iter()
        .map(|w| Word {
            text: w["text"].as_str().unwrap_or("").to_string(),
            start: w["start"].as_f64().unwrap_or(0.0),
            end: w["end"].as_f64().unwrap_or(0.0),
            said: !w.get("removed").and_then(|r| r.as_bool()).unwrap_or(false),
            speaker: w.get("speaker").and_then(|s| s.as_u64()).map(|s| s as usize),
        })
        .collect();
    let speakers = v["speakers"]
        .as_array()
        .map(|ss| ss.iter().enumerate().map(|(k, s)| s["name"].as_str().filter(|n| !n.trim().is_empty()).map_or_else(|| format!("Speaker {}", k + 1), str::to_owned)).collect())
        .unwrap_or_default();
    let pauses = v["pauses"]
        .as_array()
        .map(|ps| ps.iter().filter_map(|p| Some((p.get(0)?.as_f64()?, p.get(1)?.as_f64()?))).collect())
        .unwrap_or_default();
    let sentences = v["sentences"]
        .as_array()
        .map(|ss| ss.iter().filter_map(|s| Some((s.get(0)?.as_u64()? as usize, s.get(1)?.as_u64()? as usize))).collect())
        .unwrap_or_default();
    let t = Arc::new(Transcript { words, pauses, speakers, sentences });
    SEEN.lock().unwrap().get_or_insert_with(HashMap::new).insert(path.to_path_buf(), (stamp, t.clone()));
    Some(t)
}

/// GetTranscript's answer for one media key: its transcript as the file has it (its
/// levels only when asked for), with a stamp that changes when the file does; "same"
/// when `stamp` is the one it has now, nothing read.
pub fn kept(media: &str, stamp: &str, levels: bool) -> serde_json::Value {
    use serde_json::json;
    let none = || json!({"media": media, "stamp": "", "transcript": null});
    let Some((path, _)) = crate::word_fixes::locate(media) else { return none() };
    let Some(now) = platform::fs::modified_soon(&path).and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()) else { return none() };
    let now = format!("{}{}", now.as_nanos(), if levels { "+levels" } else { "" });
    if now == stamp {
        return json!({"media": media, "stamp": now, "same": true});
    }
    let read = shared::local(&path).and_then(|p| std::fs::read_to_string(p).ok()).and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok());
    let Some(mut tr) = read.filter(|t| t["words"].is_array()) else { return none() };
    if !levels && let Some(o) = tr.as_object_mut() {
        o.remove("levels");
    }
    json!({"media": media, "stamp": now, "transcript": tr})
}

/// What the words are in: a clip (its first sound track with a transcript) or a
/// sequence (its first sound track with transcribed items, in cut order).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Of {
    Clip(u64),
    Sequence(u64),
}

impl Of {
    pub fn from_json(v: &serde_json::Value) -> Result<Of> {
        if let Some(c) = v.get("clip").and_then(|c| c.as_u64()) {
            Ok(Of::Clip(c))
        } else if let Some(s) = v.get("sequence").and_then(|s| s.as_u64()) {
            Ok(Of::Sequence(s))
        } else {
            Err(anyhow!(tx!("a source is {{\"clip\": id}} or {{\"sequence\": id}}")))
        }
    }

    pub fn json(self) -> serde_json::Value {
        match self {
            Of::Clip(c) => serde_json::json!({"clip": c}),
            Of::Sequence(s) => serde_json::json!({"sequence": s}),
        }
    }

    pub fn id(self) -> u64 {
        match self {
            Of::Clip(c) | Of::Sequence(c) => c,
        }
    }
}

/// One word as it falls in what it is in.
#[derive(Clone, Debug)]
pub struct Row {
    pub media: String,
    pub index: usize,
    /// Flicks in the clip's or sequence's own time (within its item, in a sequence).
    pub start: i64,
    pub end: i64,
    /// The sequence item it is heard in.
    pub item: Option<u64>,
    /// Where the file's time 0 falls.
    pub offset: i64,
    /// The item's start and end, in a sequence.
    pub bounds: Option<(i64, i64)>,
}

/// The transcripts by media key, as `find` reads them.
pub type Transcripts = HashMap<String, Arc<Transcript>>;

fn secs(s: f64) -> i64 {
    (s * FLICKS_PER_SECOND as f64).round() as i64
}

/// A clip's sound tracks' files, in order, each with where the clip's time 0 falls in
/// it (flicks): its words are those of the first with a transcript. A multicam's are its
/// sound's: the clip its sound comes from (its sound angle, else the angle it shows), in
/// the group's time.
pub fn clip_sound(p: &timeline::Project, clip: u64) -> Result<Vec<(String, i64)>> {
    let (clip, group) = if p.is_multicam(clip) {
        let a = match p.sound_angle(clip) {
            Some(n) => p.angle(clip, Some(&n)),
            None => {
                let wanted = match p.object(clip).map_err(|e| anyhow!("{e}"))?.props.get(timeline::multicam::DEFAULT_ANGLE) {
                    Some(timeline::Value::Text(t)) => Some(t.clone()),
                    _ => None,
                };
                p.angle(clip, wanted.as_deref()).or_else(|_| p.angle(clip, None))
            }
        }
        .map_err(|e| anyhow!("{e}"))?;
        p.angle_at(clip, &a, 0).map_err(|e| anyhow!("{e}"))?
    } else {
        (clip, 0)
    };
    Ok(p.clip_tracks(clip).map_err(|e| anyhow!("{e}"))?.into_iter().filter(|t| t.name.starts_with('A')).map(|t| (t.media, t.offset + group)).collect())
}

/// The words of `of`: (the sound track they are from, in a sequence; the rows, in time
/// order; their transcripts). `find` gives a media key's transcript. A sequence's are its
/// first sound track's with transcribed items; with `within` (from, to), the sound
/// track's with the most words whose middle is in it (a reel with many sound tracks
/// has its dialogue on any of them: "no words between the marks" when there were).
pub fn words(p: &timeline::Project, find: &dyn Fn(&str) -> Option<Arc<Transcript>>, of: Of, within: Option<(i64, i64)>) -> Result<(Option<u64>, Vec<Row>, Transcripts)> {
    let mut trs = Transcripts::new();
    match of {
        Of::Clip(clip) => {
            for (media, shift) in clip_sound(p, clip)? {
                let Some(tr) = find(&media) else { continue };
                let rows = tr
                    .words
                    .iter()
                    .enumerate()
                    .map(|(i, w)| Row { media: media.clone(), index: i, start: secs(w.start) - shift, end: secs(w.end) - shift, item: None, offset: -shift, bounds: None })
                    .filter(|r| r.end > 0)
                    .collect();
                trs.insert(media, tr);
                return Ok((None, rows, trs));
            }
            Ok((None, Vec::new(), trs))
        }
        Of::Sequence(seq) => Ok(words_heard(&heard(p, seq)?, find, within)),
    }
}

/// A sound item of a sequence that plays a file's sound as it was said: where it is, and
/// where its file's time 0 falls.
#[derive(Clone, Debug)]
pub struct HeardItem {
    pub id: u64,
    pub start: i64,
    pub end: i64,
    pub base: i64,
    pub media: String,
}

/// A sequence's sound tracks as their words are found: (track, its items). A retimed
/// item's words (docs/speed-spec.md) are not where its clip's transcript puts them, nor
/// heard as said: it is left out.
pub fn heard(p: &timeline::Project, seq: u64) -> Result<Vec<(u64, Vec<HeardItem>)>> {
    let s = p.sequence(seq).map_err(|e| anyhow!("{e}"))?;
    Ok(s.tracks
        .iter()
        .filter(|t| t.kind == timeline::TrackKind::Audio)
        .map(|t| {
            let items = t
                .items
                .iter()
                .filter(|it| it.speed().is_none())
                .filter_map(|it| {
                    let (media, _, offset) = p.resolve_item(it).ok().flatten()?;
                    Some(HeardItem { id: it.id, start: it.start, end: it.end(), base: it.start - it.source_in - offset - it.slip * FLICKS_PER_SAMPLE, media })
                })
                .collect();
            (t.id, items)
        })
        .collect())
}

/// The words of a sequence's sound tracks (`heard`'s): of the first with transcribed
/// clips, or with `within` of the one with the most words there. A word is on a track
/// if its middle is inside an item. Reads the transcripts `find` finds.
pub fn words_heard(tracks: &[(u64, Vec<HeardItem>)], find: &dyn Fn(&str) -> Option<Arc<Transcript>>, within: Option<(i64, i64)>) -> (Option<u64>, Vec<Row>, Transcripts) {
    let mut trs = Transcripts::new();
    let mut best: Option<(usize, u64, Vec<Row>)> = None;
    for (track, items) in tracks {
        let mut rows = Vec::new();
        for it in items {
            let tr = match trs.get(&it.media) {
                Some(tr) => tr.clone(),
                None => match find(&it.media) {
                    Some(tr) => {
                        trs.insert(it.media.clone(), tr.clone());
                        tr
                    }
                    None => continue,
                },
            };
            let (lo, hi) = (it.start, it.end);
            for (i, w) in tr.words.iter().enumerate() {
                let (a, b) = (it.base + secs(w.start), it.base + secs(w.end));
                if lo <= (a + b) / 2 && (a + b) / 2 < hi {
                    rows.push(Row { media: it.media.clone(), index: i, start: a.max(lo), end: b.min(hi), item: Some(it.id), offset: it.base, bounds: Some((lo, hi)) });
                }
            }
        }
        if rows.is_empty() {
            continue;
        }
        let Some((from, to)) = within else {
            trs.retain(|m, _| rows.iter().any(|r| &r.media == m));
            return (Some(*track), rows, trs);
        };
        let n = rows.iter().filter(|r| (from..to).contains(&((r.start + r.end) / 2))).count();
        if n > 0 && best.as_ref().is_none_or(|b| n > b.0) {
            best = Some((n, *track, rows));
        }
    }
    match best {
        Some((_, track, rows)) => {
            trs.retain(|m, _| rows.iter().any(|r| &r.media == m));
            (Some(track), rows, trs)
        }
        None => (None, Vec::new(), Transcripts::new()),
    }
}

fn word<'a>(trs: &'a Transcripts, r: &Row) -> &'a Word {
    &trs[&r.media].words[r.index]
}

fn floor_to(x: i64, f: i64) -> i64 {
    x.div_euclid(f) * f
}

fn ceil_to(x: i64, f: i64) -> i64 {
    -(-x).div_euclid(f) * f
}

/// In and out (flicks, the rows' own time) for the words of rows a to b: `pad` frames
/// (before, after) out from them, each stopping at the next word's sound if that comes
/// first (the pause beside them), on a frame boundary, so no word of theirs or their
/// neighbors' is clipped; where the pause holds no frame boundary, the one just outside
/// the words.
pub fn bounds(trs: &Transcripts, rows: &[Row], a: usize, b: usize, frame: i64, pad: (i64, i64)) -> (i64, i64) {
    let pause = |r: &Row, k: usize| -> Option<(i64, i64)> {
        let (x, y) = *trs[&r.media].pauses.get(k)?;
        let (mut x, mut y) = (secs(x) + r.offset, secs(y) + r.offset);
        if let Some((lo, hi)) = r.bounds {
            x = x.max(lo);
            y = y.min(hi);
        }
        Some((x, y))
    };
    let (ra, rb) = (&rows[a], &rows[b]);
    let (start, end) = (ra.start, rb.end);
    let lo = pause(ra, ra.index).map_or(start, |p| p.0);
    let x = lo.max(start - pad.0 * frame);
    let mut i = floor_to(x, frame);
    if i < lo {
        i = ceil_to(x, frame);
    }
    if i > start {
        i = floor_to(start, frame);
    }
    let hi = pause(rb, rb.index + 1).map_or(end, |p| p.1);
    let x = hi.min(end + pad.1 * frame);
    let mut o = ceil_to(x, frame);
    if o > hi {
        o = floor_to(x, frame);
    }
    if o < end {
        o = ceil_to(end, frame);
    }
    (i.max(0), o.max(i + frame))
}

/// The shortest pause GetPauses lists unless told: one long enough to hear, 0.4 s.
pub const PAUSE: i64 = FLICKS_PER_SECOND * 2 / 5;

/// The rows with a pause of `least` or more before them: each begins that long after
/// the row before it ends, both in the same item (a clip's rows are all in one).
pub fn pause_rows(rows: &[Row], least: i64) -> Vec<usize> {
    (1..rows.len()).filter(|&n| rows[n - 1].item == rows[n].item && rows[n].start - rows[n - 1].end >= least).collect()
}

/// What taking the pause before row `n` out removes: from the padded out of the word
/// before to the padded in of row `n` (as `bounds` pads them); None when the padding
/// fills the pause.
pub fn pause_span(trs: &Transcripts, rows: &[Row], n: usize, frame: i64, pad: (i64, i64)) -> Option<(i64, i64)> {
    let from = bounds(trs, rows, n - 1, n - 1, frame, pad).1;
    let to = bounds(trs, rows, n, n, frame, pad).0;
    (to > from).then_some((from, to))
}

/// The said words of rows a to b, as text.
pub fn text(trs: &Transcripts, rows: &[Row], a: usize, b: usize) -> String {
    rows[a..=b].iter().map(|r| word(trs, r)).filter(|w| w.said).map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ")
}

/// The rows as GetWords answers them, with their words.
pub fn rows_json(trs: &Transcripts, rows: &[Row]) -> Vec<serde_json::Value> {
    rows.iter()
        .map(|r| {
            let w = word(trs, r);
            let mut v = serde_json::json!({"media": r.media, "index": r.index, "text": w.text, "said": w.said, "start": r.start, "end": r.end, "offset": r.offset});
            if let Some(i) = r.item {
                v["item"] = i.into();
            }
            if let Some((lo, hi)) = r.bounds {
                v["bounds"] = serde_json::json!([lo, hi]);
            }
            if let Some(s) = trs[&r.media].speaker(r.index) {
                v["speaker"] = s.into();
            }
            v
        })
        .collect()
}

/// Who says the said words of `rows`, by name, in the order they first speak.
pub fn speakers_of(trs: &Transcripts, rows: &[Row]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for r in rows {
        let t = &trs[&r.media];
        if let Some(s) = t.words[r.index].said.then(|| t.speaker(r.index)).flatten()
            && !out.iter().any(|x| x == s)
        {
            out.push(s.to_owned());
        }
    }
    out
}

/// Whether `name` says every said word of `rows` (case aside); a run with no said word
/// is no one's.
pub fn all_said_by(trs: &Transcripts, rows: &[Row], name: &str) -> bool {
    let mut any = false;
    for r in rows {
        let t = &trs[&r.media];
        if !t.words[r.index].said {
            continue;
        }
        any = true;
        if !t.speaker(r.index).is_some_and(|s| s.eq_ignore_ascii_case(name.trim())) {
            return false;
        }
    }
    any
}

/// A row of the edit list.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Entry {
    pub id: String,
    pub source: serde_json::Value,
    #[serde(rename = "in")]
    pub mark_in: i64,
    #[serde(rename = "out")]
    pub mark_out: i64,
    pub rate: [i64; 2],
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub tracks: Option<Vec<String>>,
}

impl Entry {
    pub fn frame(&self) -> Result<i64> {
        timeline::time::frame_flicks(self.rate[0], self.rate[1]).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = self.rate[0], den = self.rate[1])))
    }

    pub fn of(&self) -> Result<Of> {
        Of::from_json(&self.source)
    }
}

/// A new row id: 12 hex digits, never the same twice in a run.
pub fn new_id() -> String {
    use std::sync::atomic::{AtomicU64, Ordering};
    static N: AtomicU64 = AtomicU64::new(0);
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos() as u64);
    let n = N.fetch_add(1, Ordering::Relaxed);
    format!("{:012x}", (t ^ n.wrapping_mul(0x9e37_79b9_7f4a_7c15)) & 0xffff_ffff_ffff)
}

/// The words of `of` whose middle is between in and out.
pub fn within(rows: &[Row], mark_in: i64, mark_out: i64) -> Vec<Row> {
    rows.iter().filter(|r| mark_in <= (r.start + r.end) / 2 && (r.start + r.end) / 2 < mark_out).cloned().collect()
}

/// The row with its words numbered `cut` (of those `within` it) taken out: what is left,
/// as rows. Words cut at its start or end trim it; words cut from its middle split it in
/// two round them. Each new end is padded as `bounds` pads.
pub fn cut_words(trs: &Transcripts, found: &[Row], row: &Entry, cut: &[usize], pad: (i64, i64)) -> Result<Vec<Entry>> {
    let f = row.frame()?;
    let keep: Vec<usize> = (0..found.len()).filter(|n| !cut.contains(n)).collect();
    let mut runs: Vec<(usize, usize)> = Vec::new();
    for n in keep {
        match runs.last_mut() {
            Some(r) if r.1 + 1 == n => r.1 = n,
            _ => runs.push((n, n)),
        }
    }
    let mut out = Vec::new();
    for (k, (a, b)) in runs.into_iter().enumerate() {
        let (mut i, mut o) = bounds(trs, found, a, b, f, pad);
        if a == 0 {
            i = row.mark_in; // its first word kept: its in as it was
        }
        if b == found.len() - 1 {
            o = row.mark_out;
        }
        let text = found[a..=b].iter().map(|r| word(trs, r).text.as_str()).collect::<Vec<_>>().join(" ");
        out.push(Entry { id: if k == 0 { row.id.clone() } else { new_id() }, mark_in: i, mark_out: o.max(i + f), text, ..row.clone() });
    }
    Ok(out)
}

/// The tracks a source has to bring, "V1", "A1"...: a clip's, a sequence's by number.
pub fn source_tracks(p: &timeline::Project, of: Of) -> Result<Vec<String>> {
    Ok(match of {
        Of::Clip(c) => p.clip_tracks(c).map_err(|e| anyhow!("{e}"))?.into_iter().map(|t| t.name).collect(),
        Of::Sequence(s) => p.sequence(s).map_err(|e| anyhow!("{e}"))?.tracks.iter().map(|t| t.label()).collect(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tr() -> Transcripts {
        let words = [("Hello", 5.0, 5.4), ("there.", 5.5, 5.9), ("How", 7.0, 7.2), ("are", 7.3, 7.45), ("you?", 7.5, 7.9)]
            .iter()
            .enumerate()
            .map(|(i, (t, s, e))| Word { text: t.to_string(), start: *s, end: *e, said: true, speaker: Some(usize::from(i >= 2)) })
            .collect();
        let pauses = vec![(0.0, 5.0), (5.4, 5.5), (5.9, 7.0), (7.2, 7.3), (7.45, 7.5), (7.9, 12.0)];
        HashMap::from([("m".to_string(), Arc::new(Transcript { words, pauses, speakers: vec!["Speaker 1".into(), "Ann".into()], sentences: vec![] }))])
    }

    fn rows(trs: &Transcripts) -> Vec<Row> {
        trs["m"].words.iter().enumerate().map(|(i, w)| Row { media: "m".into(), index: i, start: secs(w.start), end: secs(w.end), item: None, offset: 0, bounds: None }).collect()
    }

    const F: i64 = FLICKS_PER_SECOND * 1001 / 24000;

    #[test]
    fn pads_stop_at_the_next_word() {
        let trs = tr();
        let r = rows(&trs);
        // 2 frames each side of How: inside its pauses.
        let (i, o) = bounds(&trs, &r, 2, 2, F, (2, 2));
        assert!(i % F == 0 && o % F == 0);
        assert!(r[2].start - 3 * F < i && i <= r[2].start - F, "{i}");
        assert!(r[2].end + F <= o && o < r[2].end + 3 * F, "{o}");
        // 48 frames: stopped at there. before and are after.
        let (i, o) = bounds(&trs, &r, 2, 2, F, (48, 48));
        assert!(r[1].end <= i && i < r[1].end + F, "{i}");
        assert!(r[3].start - F < o && o <= r[3].start, "{o}");
    }

    #[test]
    fn pauses_between_words_and_what_taking_one_out_removes() {
        let trs = tr();
        let mut rows = rows(&trs);
        let f = FLICKS_PER_SECOND / 24;
        // The 1.1 s before How is the one pause long enough to hear.
        assert_eq!(pause_rows(&rows, PAUSE), [2]);
        assert_eq!(pause_rows(&rows, 0).len(), rows.len() - 1, "every gap, asked for any length");
        let (from, to) = pause_span(&trs, &rows, 2, f, (2, 2)).expect("room left between the pads");
        assert!(rows[1].end + 2 * f <= from && from < rows[1].end + 3 * f && from % f == 0, "{from}");
        assert!(rows[2].start - 3 * f < to && to <= rows[2].start - 2 * f && to % f == 0, "{to}");
        assert!(pause_span(&trs, &rows, 2, f, (480, 480)).is_none(), "pads as long as the pause fill it");
        // Across two items of a sequence it is a cut, not a pause.
        for r in &mut rows[2..] {
            r.item = Some(2);
        }
        assert!(pause_rows(&rows, PAUSE).is_empty());
    }

    #[test]
    fn who_says_the_words() {
        let trs = tr();
        let r = rows(&trs);
        assert_eq!(speakers_of(&trs, &r), ["Speaker 1", "Ann"]);
        assert_eq!(speakers_of(&trs, &r[2..]), ["Ann"]);
        assert!(all_said_by(&trs, &r[2..], "ann"), "case aside");
        assert!(!all_said_by(&trs, &r[1..], "Ann"), "there. is Speaker 1's");
        assert_eq!(rows_json(&trs, &r[..1])[0]["speaker"], "Speaker 1");
        // A transcript with no speakers found: nobody's.
        let mut plain = Transcripts::new();
        plain.insert("m".into(), Arc::new(Transcript { words: vec![Word { text: "Hi".into(), start: 0.0, end: 0.2, said: true, speaker: None }], pauses: vec![], speakers: vec![], sentences: vec![] }));
        let pr = rows(&plain);
        assert!(speakers_of(&plain, &pr).is_empty());
        assert!(!all_said_by(&plain, &pr, "Speaker 1"));
        assert!(rows_json(&plain, &pr)[0].get("speaker").is_none());
    }

    #[test]
    fn cutting_words_trims_and_splits() {
        let trs = tr();
        let r = rows(&trs);
        let (i, o) = bounds(&trs, &r, 2, 4, F, PADS);
        let row = Entry { id: "a".into(), source: serde_json::json!({"clip": 1}), mark_in: i, mark_out: o, rate: [24000, 1001], text: String::new(), tracks: None };
        let found = within(&r, i, o);
        assert_eq!(found.len(), 3);
        let split = cut_words(&trs, &found, &row, &[1], PADS).unwrap();
        assert_eq!(split.iter().map(|e| e.text.as_str()).collect::<Vec<_>>(), ["How", "you?"]);
        assert_eq!((split[0].mark_in, split[1].mark_out), (i, o));
        assert!(split[0].mark_out <= split[1].mark_in);
        let trimmed = cut_words(&trs, &found, &row, &[0], PADS).unwrap();
        assert_eq!(trimmed.len(), 1);
        assert!(trimmed[0].mark_in > i && trimmed[0].mark_out == o && trimmed[0].text == "are you?");
    }
}
