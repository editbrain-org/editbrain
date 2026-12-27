//! Dialogue (docs/dialogue-synth-spec.md): what is worked out of words and times when a
//! line of the cut is fixed, a script is spoken as a voice-over, and synthetic speech is
//! listed. A line said in the cut is found from its transcript; new words are spoken in a
//! voice (speech.rs runs the worker) and joined into it; the fixed line is laid on a Synth
//! track over the original, which is keyed silent beneath it. Nothing is cut.
//!
//! Times: a line's words are in seconds of its file's sound (as the transcript has them);
//! its "base" is where that file's time 0 falls in the sequence, in flicks.

use text::tx;
use std::collections::HashMap;

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value, json};

use crate::edit_list::Transcript;

pub const FLICKS: i64 = 705_600_000;
/// The sound track fixed lines go on, and the one a voice-over goes on.
pub const TRACK: &str = "Synth";
pub const VO_TRACK: &str = "VO";
/// A voice-over's pace, times as fast as it is spoken: the least and the most asked for.
pub const PACE_LEAST: f64 = 0.5;
pub const PACE_MOST: f64 = 2.0;
/// The most versions of a voice-over made at once.
pub const VERSIONS_MOST: u32 = 6;
/// The bin fixed lines and voice-overs come into, and the one voices are kept in.
pub const BIN: &str = "Dialogue";
pub const VOICES_BIN: &str = "Voices";
/// The annotation over each piece of synthetic speech on the Synth track.
pub const KIND: &str = "synthetic-speech";
/// A level key that silences, dB.
pub const SILENT: f64 = -96.0;
/// The original fades out and back in over this, under the crossfades: seconds.
const RAMP: f64 = 0.01;
/// Seconds of the file either side of a line's words, at most.
const PAD: f64 = 0.3;
/// A voice taken from the take itself: this long, its speaker's words.
const VOICE_SECONDS: (f64, f64) = (5.0, 15.0);
/// A sentence longer than this many characters is split at its commas for a voice-over.
pub const SENTENCE_MOST: usize = 300;

const SMALL: [&str; 21] = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
];
const TENS: [&str; 7] = ["thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];

/// A word as compared: lower case, no punctuation, a number word as its digits (whisper
/// writes "7" for "seven").
pub fn plain(word: &str) -> String {
    let w: String = word.to_lowercase().chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '\'').collect();
    if let Some(n) = SMALL.iter().position(|s| *s == w) {
        return n.to_string();
    }
    if let Some(n) = TENS.iter().position(|s| *s == w) {
        return ((n + 3) * 10).to_string();
    }
    w
}

/// The longest run alike in a[alo..ahi] and b[blo..bhi]: (start in a, start in b, length),
/// the earliest in a, then in b, of those as long.
fn longest(a: &[String], b2j: &HashMap<&str, Vec<usize>>, alo: usize, ahi: usize, blo: usize, bhi: usize) -> (usize, usize, usize) {
    let (mut besti, mut bestj, mut best) = (alo, blo, 0);
    let mut runs: HashMap<usize, usize> = HashMap::new();
    for (i, word) in a.iter().enumerate().take(ahi).skip(alo) {
        let mut now = HashMap::new();
        for &j in b2j.get(word.as_str()).map(Vec::as_slice).unwrap_or_default() {
            if j < blo {
                continue;
            }
            if j >= bhi {
                break;
            }
            let k = j.checked_sub(1).and_then(|p| runs.get(&p)).copied().unwrap_or(0) + 1;
            now.insert(j, k);
            if k > best {
                (besti, bestj, best) = (i + 1 - k, j + 1 - k, k);
            }
        }
        runs = now;
    }
    (besti, bestj, best)
}

/// Where word lists `old` and `new` differ, as one stretch: (i, j, k, l), old[i..j]
/// becoming new[k..l] (i == j an insertion; the words compared without case or
/// punctuation). None when they are the same. The runs alike are found longest first,
/// then either side of each, so a word said twice is matched as a reader would.
pub fn changed(old: &[&str], new: &[&str]) -> Option<(usize, usize, usize, usize)> {
    let a: Vec<String> = old.iter().map(|w| plain(w)).collect();
    let b: Vec<String> = new.iter().map(|w| plain(w)).collect();
    let mut b2j: HashMap<&str, Vec<usize>> = HashMap::new();
    for (j, w) in b.iter().enumerate() {
        b2j.entry(w.as_str()).or_default().push(j);
    }
    let mut blocks = Vec::new();
    let mut todo = vec![(0, a.len(), 0, b.len())];
    while let Some((alo, ahi, blo, bhi)) = todo.pop() {
        let (i, j, k) = longest(&a, &b2j, alo, ahi, blo, bhi);
        if k == 0 {
            continue;
        }
        blocks.push((i, j, k));
        if alo < i && blo < j {
            todo.push((alo, i, blo, j));
        }
        if i + k < ahi && j + k < bhi {
            todo.push((i + k, ahi, j + k, bhi));
        }
    }
    blocks.sort();
    blocks.push((a.len(), b.len(), 0));
    let (mut i, mut j) = (0, 0);
    let mut span: Option<(usize, usize, usize, usize)> = None;
    for (ai, bj, size) in blocks {
        if i < ai || j < bj {
            span = Some(match span {
                None => (i, ai, j, bj),
                Some((i0, _, j0, _)) => (i0, ai, j0, bj),
            });
        }
        (i, j) = (ai + size, bj + size);
    }
    span
}

/// The share of `said`'s words heard, in order: a word said twice counts against it too.
pub fn heard_match(said: &[&str], heard: &[&str]) -> f64 {
    let a: Vec<String> = said.iter().map(|w| plain(w)).filter(|w| !w.is_empty()).collect();
    let b: Vec<String> = heard.iter().map(|w| plain(w)).filter(|w| !w.is_empty()).collect();
    if a.is_empty() {
        return 1.0;
    }
    let mut prev = vec![0usize; b.len() + 1];
    for x in &a {
        let mut cur = vec![0usize];
        for (k, y) in b.iter().enumerate() {
            cur.push(if x == y { prev[k] + 1 } else { prev[k + 1].max(cur[k]) });
        }
        prev = cur;
    }
    let got = prev[b.len()] as f64 - b.len().saturating_sub(a.len()) as f64;
    ((got / a.len() as f64).max(0.0) * 1000.0).round() / 1000.0
}

/// The words of `text` a take left out, as heard back.
pub fn left_out(text: &str, heard: &str) -> Vec<String> {
    let said: std::collections::HashSet<String> = heard.split_whitespace().map(plain).collect();
    text.split_whitespace().filter(|w| !plain(w).is_empty() && !said.contains(&plain(w))).map(str::to_owned).collect()
}

/// `span` with `margin` unchanged words either side taken too, where there are some: the
/// take's own way into and out of the new words is kept, and the cuts fall in the quiet
/// around words that are the same in both.
pub fn widened(span: (usize, usize, usize, usize), n_old: usize, n_new: usize, margin: usize) -> (usize, usize, usize, usize) {
    let (i, j, k, l) = span;
    let m0 = margin.min(i).min(k);
    let m1 = margin.min(n_old - j).min(n_new - l);
    (i - m0, j + m1, k - m0, l + m1)
}

/// The word spoken at `seconds` in a file's sound (or within a quarter second of it), and
/// the sentence it is in or nearest.
pub fn word_at(tr: &Transcript, seconds: f64) -> (Option<usize>, Option<(usize, usize)>) {
    const NEAR: f64 = 0.25;
    let ws = &tr.words;
    if ws.is_empty() {
        return (None, None);
    }
    let n = ws.partition_point(|w| w.start <= seconds) as i64 - 1;
    let mid = |k: usize| (ws[k].start + ws[k].end) / 2.0;
    let mut word: Option<usize> = None;
    for k in [n, n + 1] {
        if k < 0 || k as usize >= ws.len() {
            continue;
        }
        let k = k as usize;
        if ws[k].said && ws[k].start - NEAR <= seconds && seconds <= ws[k].end + NEAR && word.is_none_or(|w| (mid(k) - seconds).abs() < (mid(w) - seconds).abs()) {
            word = Some(k);
        }
    }
    let pivot = word.unwrap_or(n.max(0) as usize);
    if word.is_none() && !ws[pivot].said {
        return (None, None);
    }
    let whole = [(0, ws.len() - 1)];
    let sentences: &[(usize, usize)] = if tr.sentences.is_empty() { &whole } else { &tr.sentences };
    let mut sentence = sentences.iter().copied().find(|s| s.0 <= pivot && pivot <= s.1);
    if let (None, Some((a, b))) = (word, sentence)
        && !(ws[a].start - NEAR <= seconds && seconds <= ws[b.min(ws.len() - 1)].end + NEAR)
    {
        sentence = None;
    }
    (word, sentence)
}

fn floor_to(t: i64, frame: i64) -> i64 {
    t.div_euclid(frame) * frame
}

/// The whole frames `t` of sound holds, for laying it: never more than there is, and at
/// least one frame.
pub fn whole_frames_of(t: i64, frame: i64) -> i64 {
    (t.div_euclid(frame) * frame).max(frame)
}

fn ceil_to(t: i64, frame: i64) -> i64 {
    -(-t).div_euclid(frame) * frame
}

fn flicks(seconds: f64) -> i64 {
    (seconds * FLICKS as f64).round() as i64
}

/// The line said at `at` (flicks) among a sequence's words (GetWords' rows): the sentence
/// of the word there or nearest, only its words in that word's item. `find` reads a
/// file's transcript. The line lacks its track and its file's path, which the caller
/// adds: {"item", "media", "words": the sentence's words (seconds in the file), "first",
/// "last" (their numbers in the transcript), "all_words" (every word said in the file),
/// "range": [a, b] seconds of the file the line takes in, on the sequence's frames,
/// "base", "start" (flicks), "frame", "text", "speaker"}.
pub fn line_at(rows: &[Value], rate: (i64, i64), find: &dyn Fn(&str) -> Option<std::sync::Arc<Transcript>>, at: i64) -> Result<Value> {
    ensure!(!rows.is_empty(), tx!("nothing in this sequence has been transcribed"));
    let far = |r: &Value| {
        let (s, e) = (r["start"].as_i64().unwrap_or(0), r["end"].as_i64().unwrap_or(0));
        if s <= at && at <= e { 0 } else { (s - at).abs().min((e - at).abs()) }
    };
    let row = rows.iter().min_by_key(|r| far(r)).expect("rows");
    let media = row["media"].as_str().unwrap_or_default();
    let tr = find(media).ok_or_else(|| anyhow!(tx!("its transcript can't be read")))?;
    let ws = &tr.words;
    let index = row["index"].as_u64().unwrap_or(0) as usize;
    let tw = ws.get(index).ok_or_else(|| anyhow!(tx!("its transcript can't be read")))?;
    let base = row["start"].as_i64().unwrap_or(0) - flicks(tw.start);
    let sent = word_at(&tr, tw.start).1.unwrap_or((index, index));
    // Only words in this item: a line runs on past a cut into another take of the scene.
    let here: std::collections::HashSet<usize> = rows
        .iter()
        .filter(|r| r.get("item") == row.get("item") && r["media"] == row["media"])
        .filter_map(|r| r["index"].as_u64().map(|i| i as usize))
        .collect();
    let mine = |i: &usize| here.contains(i) && ws.get(*i).is_some_and(|w| w.said);
    let first = (sent.0..=sent.1).find(mine).ok_or_else(|| anyhow!(tx!("no word of the line is said here")))?;
    let last = (sent.0..=sent.1).rev().find(mine).unwrap_or(first);
    let word = |w: &crate::edit_list::Word| json!({"text": w.text, "start": w.start, "end": w.end});
    let words: Vec<&crate::edit_list::Word> = ws[first..=last].iter().filter(|w| w.said).collect();
    let said: Vec<&crate::edit_list::Word> = ws.iter().filter(|w| w.said).collect();
    let (w0, wl) = (words[0], words[words.len() - 1]);
    let prev_end = said.iter().filter(|w| w.end <= w0.start).map(|w| w.end).fold(0.0, f64::max);
    let next_start = said.iter().filter(|w| w.start >= wl.end).map(|w| w.start).fold(f64::INFINITY, f64::min);
    let next_start = if next_start.is_finite() { next_start } else { wl.end + PAD };
    let mut a = (prev_end + (w0.start - prev_end) / 2.0).max(w0.start - PAD).max(0.0);
    let mut b = (wl.end + (next_start - wl.end) / 2.0).min(wl.end + PAD);
    let bounds = row.get("bounds").and_then(|b| Some((b.get(0)?.as_i64()?, b.get(1)?.as_i64()?)));
    if let Some((lo, hi)) = bounds {
        // Not past the item's ends.
        a = a.max((lo - base) as f64 / FLICKS as f64);
        b = b.min((hi - base) as f64 / FLICKS as f64);
    }
    // On frames, as edits are: widened outwards (into the quiet either side) to whole frames.
    let (num, den) = if rate.0 > 0 && rate.1 > 0 { rate } else { (24000, 1001) };
    let frame = FLICKS * den / num;
    let mut fa = floor_to(base + flicks(a), frame);
    if fa < base {
        fa += frame;
    }
    let mut fb = ceil_to(base + flicks(b), frame);
    if bounds.is_some_and(|(_, hi)| fb > hi) {
        fb -= frame;
    }
    let (a, b) = ((fa - base) as f64 / FLICKS as f64, (fb - base) as f64 / FLICKS as f64);
    Ok(json!({
        "item": row.get("item").cloned().unwrap_or(Value::Null),
        "media": media,
        "words": words.iter().map(|w| word(w)).collect::<Vec<_>>(),
        "first": first,
        "last": last,
        "all_words": said.iter().map(|w| word(w)).collect::<Vec<_>>(),
        "range": [a, b],
        "base": base,
        "text": words.iter().map(|w| w.text.as_str()).collect::<Vec<_>>().join(" "),
        "speaker": ws[first].speaker,
        "frame": frame,
        "start": fa,
    }))
}

/// A line's words as text.
pub fn texts(words: &Value) -> Vec<&str> {
    words.as_array().into_iter().flatten().filter_map(|w| w["text"].as_str()).collect()
}

/// What changes in a line of `old` words for it to say `new_text` (the whole line as it
/// should be): {"text", "span": [i, j] of the line's words replaced, "new_span": [k, l] of
/// the new text's words that replace them, "mode": "replace" | "insert" | "extend_end" |
/// "extend_start", "margin", "gone": [a, b] (the words that go, the margin left out),
/// "new": the words that come}. None if nothing changes.
pub fn plan(old: &[&str], new_text: &str) -> Option<Value> {
    let new: Vec<&str> = new_text.split_whitespace().collect();
    let (i, j, k, l) = changed(old, &new)?;
    let mode = if i == j && j == old.len() {
        "extend_end"
    } else if i == j && j == 0 {
        "extend_start"
    } else if i == j {
        "insert"
    } else {
        "replace"
    };
    // A word either side from the take too, for its own way in and out of the new words;
    // an extension joins at the original's last (first) word instead.
    let margin = if mode.starts_with("extend") { 0 } else { 1 };
    let (wi, wj, wk, wl) = widened((i, j, k, l), old.len(), new.len(), margin);
    Some(json!({"text": new_text, "span": [wi, wj], "new_span": [wk, wl], "mode": mode, "margin": margin, "gone": [i, j], "new": new[k..l]}))
}

/// The stretch of a line's file to take its speaker's voice from: the words round the
/// line, 5 to 15 seconds of them, grown outwards a word at a time.
pub fn voice_stretch(line: &Value) -> Result<(f64, f64)> {
    let time = |w: &Value, k: &str| w[k].as_f64().unwrap_or(0.0);
    let own = line["words"].as_array().filter(|w| !w.is_empty()).ok_or_else(|| anyhow!(tx!("the line has no words")))?;
    let (mut lo, mut hi) = (time(&own[0], "start"), time(&own[own.len() - 1], "end"));
    let middle = (lo + hi) / 2.0;
    let mut near: Vec<&Value> = line["all_words"].as_array().into_iter().flatten().collect();
    near.sort_by(|x, y| ((time(x, "start") + time(x, "end")) / 2.0 - middle).abs().total_cmp(&((time(y, "start") + time(y, "end")) / 2.0 - middle).abs()));
    for w in near {
        if hi.max(time(w, "end")) - lo.min(time(w, "start")) > VOICE_SECONDS.1 {
            break;
        }
        (lo, hi) = (lo.min(time(w, "start")), hi.max(time(w, "end")));
        if hi - lo >= VOICE_SECONDS.1 - 1.0 {
            break;
        }
    }
    if hi - lo < 3.0 {
        bail!(tx!("the take has only {secs:.1} s of speech round the line: a voice needs 3 at least (choose one in Voices)", secs = hi - lo));
    }
    Ok(((lo - 0.1).max(0.0), hi + 0.1))
}

/// Level keys `keys` ([{"at", "v"}], source flicks) with the stretch a to b (flicks)
/// silenced, ramping over 10 ms either side; keys inside it taken out, the level just
/// outside kept as it was (`gain`, dB, where there were no keys).
pub fn level_keys(keys: &[Value], a: i64, b: i64, gain: f64) -> Vec<Value> {
    let ramp = flicks(RAMP);
    let mut ks: Vec<(i64, f64)> = keys.iter().map(|k| (k["at"].as_i64().unwrap_or(0), k["v"].as_f64().unwrap_or(0.0))).collect();
    ks.sort_by_key(|k| k.0);
    let value = |t: i64| -> f64 {
        let (Some(first), Some(last)) = (ks.first(), ks.last()) else { return gain };
        if t <= first.0 {
            return first.1;
        }
        for w in ks.windows(2) {
            if w[0].0 <= t && t <= w[1].0 {
                return w[0].1 + (w[1].1 - w[0].1) * (t - w[0].0) as f64 / (w[1].0 - w[0].0).max(1) as f64;
            }
        }
        last.1
    };
    let (before, after) = (value(a - ramp), value(b + ramp));
    let mut out: Vec<(i64, f64)> = ks.iter().copied().filter(|k| k.0 < a - ramp || k.0 > b + ramp).collect();
    out.extend([(a - ramp, before), (a, SILENT), (b, SILENT), (b + ramp, after)]);
    out.sort_by_key(|k| k.0);
    out.into_iter().map(|(at, v)| json!({"at": at, "v": v})).collect()
}

/// A script as paragraphs (blank lines between) of sentences, a sentence longer than
/// `most` characters split at its commas (the model loses its way on long ones).
pub fn split_script(text: &str, most: usize) -> Vec<Vec<String>> {
    let mut paragraphs: Vec<String> = vec![String::new()];
    for line in text.trim().lines() {
        if line.trim().is_empty() {
            paragraphs.push(String::new());
        } else {
            let p = paragraphs.last_mut().expect("one");
            p.push(' ');
            p.push_str(line);
        }
    }
    let mut out = Vec::new();
    for para in paragraphs {
        let para = para.split_whitespace().collect::<Vec<_>>().join(" ");
        if para.is_empty() {
            continue;
        }
        // Sentences: split at the space after a full stop, a question or an exclamation mark.
        let mut sentences = vec![String::new()];
        let mut ended = false;
        for c in para.chars() {
            if c == ' ' && ended {
                sentences.push(String::new());
            } else {
                sentences.last_mut().expect("one").push(c);
            }
            ended = matches!(c, '.' | '!' | '?');
        }
        let mut made = Vec::new();
        for sentence in sentences {
            let mut sent: Vec<char> = sentence.chars().collect();
            while sent.len() > most {
                let Some(comma) = sent[..most].iter().rposition(|c| *c == ',') else { break };
                made.push(sent[..=comma].iter().collect::<String>().trim().to_string());
                sent = sent[comma + 1..].iter().collect::<String>().trim().chars().collect();
            }
            if !sent.is_empty() {
                made.push(sent.into_iter().collect());
            }
        }
        out.push(made);
    }
    out
}

/// Whether a recipe's voice is one its speaker agreed to: a built-in voice is no one's; a
/// project voice (`mine`: the project's voices), its consent as it is now; one from a
/// take or a file, as the fix said.
pub fn agreed(voice: &Value, mine: &[Value]) -> bool {
    match voice["kind"].as_str() {
        Some("built-in") => true,
        Some("project") => mine
            .iter()
            .find(|x| (voice["clip"].is_u64() && x["clip"] == voice["clip"]) || (voice["name"].is_string() && x["name"] == voice["name"]))
            .is_some_and(|x| x["consent"] == true),
        _ => voice["consent"] == true,
    }
}

/// A row of the list of a sequence's synthetic speech, from a piece of it: {"item",
/// "clip", "name", "track", "start", "dur", "recipe"}.
pub fn report_row(x: &Value, mine: &[Value]) -> Value {
    let r = &x["recipe"];
    let v = &r["voice"];
    let said = match r["generated_text"].as_str() {
        Some(t) if !t.is_empty() => t.to_string(),
        _ => texts_of(&r["text"]).join(" "),
    };
    let (start, dur) = (x["start"].as_i64().unwrap_or(0), x["dur"].as_i64().unwrap_or(0));
    json!({
        "item": x["item"], "clip": x["clip"], "name": x["name"], "track": x["track"], "start": start, "end": start + dur,
        "what": if r["mode"] == "voice_over" { "voice-over" } else { "fix" },
        "voice": v["name"].as_str().unwrap_or(""),
        "agreed": agreed(v, mine),
        "said": said,
        "replaced": texts_of(&r["replaced_words"]).join(" "),
        "engine": r["engine"].as_str().unwrap_or(""),
        "made": r["created"].as_str().unwrap_or(""),
    })
}

fn texts_of(list: &Value) -> Vec<&str> {
    list.as_array().into_iter().flatten().filter_map(Value::as_str).collect()
}

/// The synthetic speech among `rows` (report_row's) in a voice not agreed to, once a
/// clip: [{"clip", "name", "voice"}].
pub fn unagreed(rows: &[Value]) -> Vec<Value> {
    let mut seen = Vec::new();
    let mut out = Vec::new();
    for r in rows.iter().filter(|r| r["agreed"] != true) {
        if seen.contains(&&r["clip"]) {
            continue;
        }
        seen.push(&r["clip"]);
        out.push(json!({"clip": r["clip"], "name": r["name"], "voice": r["voice"].as_str().filter(|v| !v.is_empty()).unwrap_or("a voice")}));
    }
    out
}

/// What is asked before a render or an export of a sequence with synthetic speech in
/// voices not agreed to (`doing`: "Render", "Send it").
pub fn unagreed_question(bad: &[Value], doing: &str) -> String {
    let mut names: Vec<String> = bad.iter().take(8).map(|b| format!("  {}: {}", b["name"].as_str().unwrap_or(""), b["voice"].as_str().unwrap_or(""))).collect();
    if bad.len() > 8 {
        names.push(format!("  and {} more", bad.len() - 8));
    }
    format!(
        "This sequence holds synthetic speech in voices whose speakers aren't marked as agreeing to it:\n\n{}\n\nTick Agreed on the voice (Dialogue ▸ Voices) once they have. {doing} anyway?",
        names.join("\n")
    )
}

/// A moment of a sequence as timecode counted from its start, by whole frames a second:
/// "00:00:12:05".
pub fn timecode(t: i64, rate: (i64, i64)) -> String {
    let (num, den) = if rate.0 > 0 && rate.1 > 0 { rate } else { (24000, 1001) };
    let frame = (FLICKS * den / num).max(1);
    let fps = ((num as f64 / den as f64).round() as i64).max(1);
    let fr = t.div_euclid(frame);
    format!("{:02}:{:02}:{:02}:{:02}", fr / (fps * 3600), fr / (fps * 60) % 60, fr / fps % 60, fr % fps)
}

/// The list of a sequence's synthetic speech (report_row's rows, with "in" and "out") as
/// a CSV file's text: a heading, then a line a piece.
pub fn report_csv(rows: &[Value]) -> String {
    let field = |s: &str| if s.contains([',', '"', '\n', '\r']) { format!("\"{}\"", s.replace('"', "\"\"")) } else { s.to_string() };
    let mut out = String::from("Track,In,Out,What,Voice,Agreed,Says,Replaced,Made by\r\n");
    for r in rows {
        let text = |k: &str| field(r[k].as_str().unwrap_or(""));
        let line = [text("track"), text("in"), text("out"), text("what"), text("voice"), if r["agreed"] == true { "yes".into() } else { "no".into() }, text("said"), text("replaced"), text("engine")];
        out.push_str(&line.join(","));
        out.push_str("\r\n");
    }
    out
}

/// The sentence of a voice-over's recipe nearest `source` (flicks in its clip's time).
pub fn sentence_near(recipe: &Value, source: i64) -> Option<usize> {
    let sentences = recipe["sentences"].as_array().filter(|s| !s.is_empty())?;
    if recipe["mode"] != "voice_over" {
        return None;
    }
    let sec = source as f64 / FLICKS as f64;
    (0..sentences.len()).min_by(|a, b| (sentences[*a]["start"].as_f64().unwrap_or(0.0) - sec).abs().total_cmp(&(sentences[*b]["start"].as_f64().unwrap_or(0.0) - sec).abs()))
}

/// Text cut to `most` characters.
pub fn cut(text: &str, most: usize) -> String {
    text.chars().take(most).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::edit_list::Word;

    fn words(text: &str) -> Vec<&str> {
        text.split_whitespace().collect()
    }

    #[test]
    fn sound_is_laid_for_the_whole_frames_it_holds() {
        let frame = FLICKS / 24;
        // 87.048 frames of sound: 87 laid, not 88.
        assert_eq!(whole_frames_of(87 * frame + frame / 20, frame), 87 * frame);
        assert_eq!(whole_frames_of(87 * frame, frame), 87 * frame);
        assert_eq!(whole_frames_of(88 * frame - 1, frame), 87 * frame);
        // Never nothing.
        assert_eq!(whole_frames_of(frame / 2, frame), frame);
        assert_eq!(whole_frames_of(0, frame), frame);
    }

    #[test]
    fn words_are_compared_without_case_punctuation_or_number_spelling() {
        assert_eq!(plain("Trees,"), "trees");
        assert_eq!(plain("Seven."), "7");
        assert_eq!(plain("ninety"), "90");
        assert_eq!(plain("Miller's"), "miller's");
    }

    #[test]
    fn a_change_is_one_stretch() {
        let old = words("Crews worked through the night to clear the fallen trees, and the first cars came through");
        assert_eq!(changed(&old, &old), None);
        let new = words("Crews worked through the night to clear the fallen branches, and the first cars came through");
        assert_eq!(changed(&old, &new), Some((9, 10, 9, 10)));
        let put = words("Crews worked through the night to clear the fallen trees, and the first two cars came through");
        assert_eq!(changed(&old, &put), Some((13, 13, 13, 14)));
        let more = words("Crews worked through the night to clear the fallen trees, and the first cars came through again today");
        assert_eq!(changed(&old, &more), Some((16, 16, 16, 18)));
        // The longest run alike is matched first, as a reader would: "x z" is kept.
        assert_eq!(changed(&words("x y x z"), &words("x z")), Some((0, 2, 0, 0)));
    }

    #[test]
    fn a_plan_says_how_the_line_changes() {
        let old = words("clear the fallen trees, and the first cars");
        let p = plan(&old, "clear the fallen branches, and the first cars").unwrap();
        assert_eq!((p["mode"].as_str(), &p["span"], &p["new_span"], &p["gone"]), (Some("replace"), &json!([2, 5]), &json!([2, 5]), &json!([3, 4])));
        assert_eq!(p["new"], json!(["branches,"]));
        let p = plan(&old, "clear the fallen trees, and the first cars today").unwrap();
        assert_eq!((p["mode"].as_str(), &p["span"], &p["margin"]), (Some("extend_end"), &json!([8, 8]), &json!(0)));
        let p = plan(&old, "Now clear the fallen trees, and the first cars").unwrap();
        assert_eq!(p["mode"], "extend_start");
        let p = plan(&old, "clear the fallen trees, and the first two cars").unwrap();
        assert_eq!((p["mode"].as_str(), &p["span"], &p["new_span"]), (Some("insert"), &json!([6, 8]), &json!([6, 9])));
        assert!(plan(&old, "Clear the fallen trees and the first cars").is_none());
    }

    #[test]
    fn a_take_is_measured_by_the_words_heard_in_order() {
        assert_eq!(heard_match(&words("the fallen branches and seven cars"), &words("The fallen branches, and 7 cars.")), 1.0);
        assert_eq!(heard_match(&words("the fallen branches"), &words("the branches")), 0.667);
        assert_eq!(heard_match(&words("the fallen branches"), &words("the the fallen branches")), 0.667);
        assert_eq!(left_out("the fallen branches", "the branches"), vec!["fallen"]);
    }

    fn transcript() -> Transcript {
        let said = "The road reopened this morning. Crews cleared the fallen trees, and cars came through.";
        let words: Vec<Word> = said
            .split_whitespace()
            .enumerate()
            .map(|(i, w)| Word {
                text: w.into(),
                start: 1.0 + i as f64 * 0.5,
                end: 1.4 + i as f64 * 0.5,
                said: true,
                speaker: None,
            })
            .collect();
        Transcript {
            words,
            pauses: Vec::new(),
            speakers: Vec::new(),
            sentences: vec![(0, 4), (5, 13)],
        }
    }

    #[test]
    fn the_line_at_a_moment_is_its_sentence_on_frames() {
        let tr = std::sync::Arc::new(transcript());
        let rows: Vec<Value> = tr
            .words
            .iter()
            .enumerate()
            .map(|(i, w)| json!({"media": "lib#1", "index": i, "start": flicks(w.start), "end": flicks(w.end), "item": 7, "bounds": [0, 20 * FLICKS]}))
            .collect();
        let find = |_: &str| Some(tr.clone());
        let line = line_at(&rows, (24, 1), &find, flicks(5.1)).unwrap();
        assert_eq!(line["text"], "Crews cleared the fallen trees, and cars came through.");
        assert_eq!((line["first"].as_u64(), line["last"].as_u64(), line["item"].as_u64()), (Some(5), Some(13), Some(7)));
        let frame = FLICKS / 24;
        let (a, b) = (line["range"][0].as_f64().unwrap(), line["range"][1].as_f64().unwrap());
        // Half way back to the word before, and half a pad after the last; out to whole frames.
        assert!(a <= 3.45 && a > 3.45 - 1.0 / 24.0 && b >= 8.05 && b < 8.05 + 1.0 / 24.0, "{a} {b}");
        assert_eq!(line["start"].as_i64().unwrap() % frame, 0);
        assert_eq!(line["start"].as_i64().unwrap(), flicks(a));
        let (lo, hi) = voice_stretch(&line).unwrap();
        assert!(lo < 1.0 && hi > 7.5 && hi - lo <= 15.3, "{lo} {hi}");
    }

    #[test]
    fn the_original_is_keyed_silent_under_the_line() {
        let keys = level_keys(&[], FLICKS, 2 * FLICKS, -6.0);
        let v: Vec<f64> = keys.iter().map(|k| k["v"].as_f64().unwrap()).collect();
        assert_eq!(v, vec![-6.0, SILENT, SILENT, -6.0]);
        assert_eq!(keys[0]["at"].as_i64().unwrap(), FLICKS - flicks(0.01));
        // Keys inside go; those outside stay, the level at the edges as it was.
        let had = [json!({"at": 0, "v": 0.0}), json!({"at": 3 * FLICKS / 2, "v": -3.0}), json!({"at": 4 * FLICKS, "v": -12.0})];
        let keys = level_keys(&had, FLICKS, 2 * FLICKS, 0.0);
        assert_eq!(keys.len(), 6);
        assert!(!keys.iter().any(|k| k["at"].as_i64() == Some(3 * FLICKS / 2)));
    }

    #[test]
    fn a_script_is_paragraphs_of_sentences() {
        let got = split_script("One road in. One road out!\nFor three days, it had neither.\n\n  \nWhen the storm came?  It took the bridge.", 300);
        assert_eq!(got, vec![vec!["One road in.", "One road out!", "For three days, it had neither."], vec!["When the storm came?", "It took the bridge."]]);
        let long = split_script("aaaa bbbb, cccc dddd, eeee ffff.", 12);
        assert_eq!(long, vec![vec!["aaaa bbbb,", "cccc dddd,", "eeee ffff."]]);
        assert!(split_script("  \n ", 300).is_empty());
    }

    #[test]
    fn a_voice_is_agreed_by_its_kind() {
        let mine = [json!({"clip": 5, "name": "Ann", "consent": true}), json!({"clip": 6, "name": "Bo", "consent": false})];
        assert!(agreed(&json!({"kind": "built-in"}), &mine));
        assert!(agreed(&json!({"kind": "project", "clip": 5}), &mine));
        assert!(!agreed(&json!({"kind": "project", "name": "Bo"}), &mine));
        assert!(!agreed(&json!({"kind": "take", "name": "from the line's own take"}), &mine));
        assert!(agreed(&json!({"kind": "take", "consent": true}), &mine));
        let rows = [
            report_row(
                &json!({"item": 1, "clip": 9, "name": "Fix: a", "track": "Synth", "start": 10, "dur": 5, "recipe": {"mode": "replace", "generated_text": "a b", "replaced_words": ["c"], "voice": {"kind": "take", "name": "from the line's own take"}, "engine": "chatterbox"}}),
                &mine,
            ),
            report_row(&json!({"item": 2, "clip": 9, "name": "Fix: a", "track": "Synth", "start": 30, "dur": 5, "recipe": {"voice": {"kind": "take"}}}), &mine),
            report_row(
                &json!({"item": 3, "clip": 10, "name": "VO 1", "track": "VO", "start": 50, "dur": 5, "recipe": {"mode": "voice_over", "text": ["One.", "Two."], "voice": {"kind": "project", "clip": 5, "name": "Ann"}}}),
                &mine,
            ),
        ];
        assert_eq!((rows[0]["what"].as_str(), rows[0]["said"].as_str(), rows[0]["end"].as_i64()), (Some("fix"), Some("a b"), Some(15)));
        assert_eq!((rows[2]["what"].as_str(), rows[2]["said"].as_str(), rows[2]["agreed"].as_bool()), (Some("voice-over"), Some("One. Two."), Some(true)));
        let bad = unagreed(&rows);
        assert_eq!(bad, vec![json!({"clip": 9, "name": "Fix: a", "voice": "from the line's own take"})]);
        assert!(unagreed_question(&bad, "Render").ends_with("Render anyway?"));
        let mut listed = rows[2].clone();
        (listed["in"], listed["out"]) = (timecode(50, (24, 1)).into(), timecode(FLICKS * 3725 + FLICKS / 4, (24000, 1001)).into());
        listed["said"] = "One, \"two\".".into();
        assert_eq!(report_csv(&[listed]), "Track,In,Out,What,Voice,Agreed,Says,Replaced,Made by\r\nVO,00:00:00:00,01:02:01:12,voice-over,Ann,yes,\"One, \"\"two\"\".\",,\r\n");
    }
}
