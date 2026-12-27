//! Captions and subtitles (docs/compositing-audio-spec.md): cues built from a transcript's
//! words by the usual rules, and the sidecar formats everyone exchanges: SubRip (SRT),
//! WebVTT, SBV and SCC (CEA-608, pop-on) read and written, TTML/IMSC1 written.
//!
//! Times are flicks (705 600 000 a second) on the sequence's timeline, as everywhere.

use text::tx;
use anyhow::{Result, anyhow, bail};

use crate::Rate;
use crate::timecode;

pub const FLICKS: i64 = 705_600_000;

/// One cue: its time, its text (lines split by "\n"), who speaks it, whether it
/// describes a sound, where it sits (fractions of the frame, from its style's place when
/// None) and whether it is in italics (SCC, VTT's <i>).
#[derive(Clone, Debug, PartialEq)]
pub struct Cue {
    pub start: i64,
    pub end: i64,
    pub text: String,
    pub speaker: Option<String>,
    pub sound: bool,
    pub position: Option<(f32, f32)>,
    pub italic: bool,
}

impl Cue {
    pub fn new(start: i64, end: i64, text: &str) -> Cue {
        Cue { start, end, text: text.to_string(), speaker: None, sound: false, position: None, italic: false }
    }

    /// Characters a second it asks a reader to read.
    pub fn cps(&self) -> f64 {
        let chars = self.text.chars().filter(|c| *c != '\n').count() as f64;
        chars / ((self.end - self.start).max(1) as f64 / FLICKS as f64)
    }
}

/// A word as a transcript has it, on the timeline.
#[derive(Clone, Debug, PartialEq)]
pub struct Word {
    pub start: i64,
    pub end: i64,
    pub text: String,
    pub speaker: Option<String>,
}

/// How a speaker change is said in a cue.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Prefix {
    None,
    #[default]
    Dash,
    Name,
}

/// The rules MakeCaptions builds cues by.
#[derive(Clone, Debug)]
pub struct Rules {
    pub max_dur: i64,
    pub min_dur: i64,
    pub max_chars: usize,
    pub max_lines: usize,
    pub max_cps: f64,
    /// Picture edits a cue doesn't run across (timeline flicks).
    pub cuts: Vec<i64>,
    pub prefix: Prefix,
    /// A pause this long ends a cue.
    pub gap: i64,
}

impl Default for Rules {
    fn default() -> Rules {
        Rules { max_dur: 6 * FLICKS, min_dur: FLICKS, max_chars: 42, max_lines: 2, max_cps: 20.0, cuts: Vec::new(), prefix: Prefix::Dash, gap: FLICKS * 6 / 10 }
    }
}

/// Words a line shouldn't end on (articles, short prepositions and conjunctions).
const WEAK_ENDS: &[&str] = &["a", "an", "the", "of", "to", "in", "on", "at", "for", "with", "by", "from", "and", "but", "or", "nor", "as", "if", "that", "my", "your", "his", "her", "our", "their", "its"];
/// Titles kept on the line with the name after them.
const TITLES: &[&str] = &["Mr.", "Mrs.", "Ms.", "Dr.", "St.", "Prof.", "Sir", "Mr", "Mrs", "Ms", "Dr"];

/// `words` (in order) as lines of at most `max` characters, breaking between words:
/// at punctuation by preference, never splitting a number or a hyphenated word (they are
/// one word); a word longer than a line on a line of its own.
pub fn break_lines(words: &[&str], max: usize) -> Vec<String> {
    let mut lines: Vec<String> = Vec::new();
    let mut cur = String::new();
    for w in words {
        let len = cur.chars().count() + if cur.is_empty() { 0 } else { 1 } + w.chars().count();
        if !cur.is_empty() && len > max {
            lines.push(std::mem::take(&mut cur));
        }
        if !cur.is_empty() {
            cur.push(' ');
        }
        cur.push_str(w);
    }
    if !cur.is_empty() {
        lines.push(cur);
    }
    // Two lines balanced (the break at punctuation nearest the middle if there is one),
    // as readers prefer.
    if lines.len() == 2 {
        let all: Vec<&str> = words.to_vec();
        let total: usize = all.iter().map(|w| w.chars().count() + 1).sum();
        let mut best: Option<(usize, i64)> = None;
        let mut acc = 0;
        for (i, w) in all.iter().enumerate().take(all.len().saturating_sub(1)) {
            acc += w.chars().count() + 1;
            let (a, b) = (acc - 1, total - acc - 1);
            if a > max || b > max {
                continue;
            }
            let punct = w.ends_with([',', '.', '?', '!', ';', ':']);
            // Broadcast practice: never end a line on an article, a short preposition or
            // conjunction, or a title split from its name ("Dr." | "Smith").
            let weak = WEAK_ENDS.contains(&w.trim_matches(|c: char| !c.is_alphanumeric()).to_lowercase().as_str()) || TITLES.contains(w);
            let score = (a as i64 - b as i64).abs() - if punct { 12 } else { 0 } + if weak { 40 } else { 0 };
            if best.is_none_or(|(_, s)| score < s) {
                best = Some((i + 1, score));
            }
        }
        if let Some((k, _)) = best {
            return vec![all[..k].join(" "), all[k..].join(" ")];
        }
    }
    lines
}

/// Cues from a transcript's words by `rules`: a cue ends at a sentence's end when it can,
/// at a speaker change, at a pause, at a picture edit, and before it would be too long
/// (lines, characters, seconds, reading speed); a speaker change after the first is said
/// by a dash or the name. What can't keep to the rules (a word longer than a line) is
/// said in the report.
pub fn make(words: &[Word], rules: &Rules) -> (Vec<Cue>, Vec<String>) {
    let mut cues = Vec::new();
    let mut report = Vec::new();
    let mut i = 0;
    while i < words.len() {
        let first = &words[i];
        let mut j = i;
        let mut chosen = i; // the last word it may end on
        let mut best_end = None; // a sentence's end within it
        while j < words.len() {
            let w = &words[j];
            if j > i {
                let prev = &words[j - 1];
                // A shot change ends a cue, unless it would leave it too short to read: then
                // it runs on over it (reading comes first).
                let at_cut = rules.cuts.iter().any(|c| prev.end <= *c && *c <= w.start) && prev.end - first.start >= rules.min_dur;
                if w.speaker != prev.speaker || w.start - prev.end >= rules.gap || at_cut {
                    break;
                }
            }
            let texts: Vec<&str> = words[i..=j].iter().map(|w| w.text.as_str()).collect();
            let lines = break_lines(&texts, rules.max_chars);
            let dur = w.end - first.start;
            let chars: usize = texts.iter().map(|t| t.chars().count() + 1).sum::<usize>().saturating_sub(1);
            let cps = chars as f64 / (dur.max(rules.min_dur) as f64 / FLICKS as f64);
            let fits = lines.len() <= rules.max_lines && dur <= rules.max_dur && (cps <= rules.max_cps || j == i);
            if !fits && j > i {
                break;
            }
            chosen = j;
            if w.text.ends_with(['.', '?', '!']) {
                best_end = Some(j);
            }
            j += 1;
        }
        // Ending at a sentence's end, if one is past halfway through what fits.
        let end = match best_end {
            Some(b) if b >= i + (chosen - i) / 2 => b,
            _ => chosen,
        };
        let texts: Vec<&str> = words[i..=end].iter().map(|w| w.text.as_str()).collect();
        let mut lines = break_lines(&texts, rules.max_chars);
        if lines.iter().any(|l| l.chars().count() > rules.max_chars) {
            report.push(format!("\"{}\" is longer than a line ({} characters)", texts.iter().find(|t| t.chars().count() > rules.max_chars).unwrap_or(&""), rules.max_chars));
        }
        let speaker = first.speaker.clone();
        let changed = cues.last().is_some_and(|c: &Cue| c.speaker != speaker) && speaker.is_some();
        if changed {
            match rules.prefix {
                Prefix::Dash => lines[0] = format!("- {}", lines[0]),
                Prefix::Name => lines[0] = format!("{}: {}", speaker.as_deref().unwrap_or(""), lines[0]),
                Prefix::None => {}
            }
        }
        let start = first.start;
        let mut stop = words[end].end.max(start + rules.min_dur).min(start + rules.max_dur);
        // Never over the next word's start, nor a cut.
        if let Some(next) = words.get(end + 1) {
            stop = stop.min(next.start);
        }
        if let Some(c) = rules.cuts.iter().copied().filter(|c| *c > start).min() {
            stop = stop.min(c);
        }
        cues.push(Cue { speaker, ..Cue::new(start, stop.max(start + 1), &lines.join("\n")) });
        i = end + 1;
    }
    (cues, report)
}

// Broadcast standards.

/// A captioning standard's rules: what a cue must keep to for a delivery. The values are
/// the published guidance's as commonly applied (a broadcaster's own deliverables spec
/// may tighten them; every value can be set on a track's standard).
#[derive(Clone, Debug, PartialEq)]
pub struct Standard {
    pub id: &'static str,
    pub name: &'static str,
    pub max_chars: usize,
    pub max_lines: usize,
    /// Characters a second at most (with spaces), if the standard counts so.
    pub max_cps: Option<f64>,
    /// Words a minute at most, if the standard counts so.
    pub max_wpm: Option<f64>,
    pub min_dur: i64,
    pub max_dur: i64,
    /// Frames between one cue's end and the next's start, at least (unless they touch on a
    /// shot change: the next starts on it).
    pub min_gap_frames: i64,
    /// A cue's start or end this many frames or fewer from a shot change goes onto it
    /// (its end two frames before it, by the gap).
    pub snap_frames: i64,
    /// The share of the frame kept clear at each edge (the title-safe area).
    pub safe: f64,
    /// Kept to CEA-608's grid (32 columns, 15 rows) for SCC.
    pub cea608: bool,
}

/// The standards editbrain knows: US broadcast (FCC caption quality rules, CEA-608), UK
/// broadcast (Ofcom's subtitling guidance), and streaming (common timed-text style guides).
pub fn standards() -> Vec<Standard> {
    let s = |x: f64| (x * FLICKS as f64) as i64;
    vec![
        Standard { id: "us_broadcast", name: "US broadcast (FCC, CEA-608)", max_chars: 32, max_lines: 2, max_cps: Some(20.0), max_wpm: None, min_dur: s(1.0), max_dur: s(6.0), min_gap_frames: 2, snap_frames: 12, safe: 0.1, cea608: true },
        Standard { id: "uk_broadcast", name: "UK broadcast (Ofcom)", max_chars: 37, max_lines: 2, max_cps: None, max_wpm: Some(180.0), min_dur: s(1.0), max_dur: s(7.0), min_gap_frames: 2, snap_frames: 12, safe: 0.1, cea608: false },
        Standard { id: "streaming", name: "Streaming", max_chars: 42, max_lines: 2, max_cps: Some(20.0), max_wpm: None, min_dur: s(5.0 / 6.0), max_dur: s(7.0), min_gap_frames: 2, snap_frames: 12, safe: 0.1, cea608: false },
    ]
}

/// A standard by id (the default, US broadcast, for one not known).
pub fn standard(id: &str) -> Standard {
    let all = standards();
    all.iter().find(|s| s.id == id).cloned().unwrap_or_else(|| all[0].clone())
}

impl Standard {
    /// The rules MakeCaptions builds by, for this standard.
    pub fn rules(&self, cuts: Vec<i64>) -> Rules {
        // Words a minute as characters a second, at English's mean (5.5 a word, with its space).
        let cps = self.max_cps.unwrap_or_else(|| self.max_wpm.unwrap_or(180.0) * 5.5 / 60.0);
        Rules { max_dur: self.max_dur, min_dur: self.min_dur, max_chars: self.max_chars, max_lines: self.max_lines, max_cps: cps, cuts, ..Rules::default() }
    }

    fn words_a_minute(c: &Cue) -> f64 {
        c.text.split_whitespace().count() as f64 / ((c.end - c.start).max(1) as f64 / FLICKS as f64 / 60.0)
    }

    /// What each of `cues` (in time order) breaks of the standard; `cuts` the shot changes,
    /// `frame` the sequence's frame (flicks).
    pub fn check(&self, cues: &[Cue], cuts: &[i64], frame: i64) -> Vec<Vec<String>> {
        let gap = self.min_gap_frames * frame;
        let snap = self.snap_frames * frame;
        cues.iter()
            .enumerate()
            .map(|(i, c)| {
                let mut w = Vec::new();
                let lines: Vec<&str> = c.text.lines().collect();
                if lines.len() > self.max_lines {
                    w.push(format!("{} lines (at most {})", lines.len(), self.max_lines));
                }
                if let Some(l) = lines.iter().find(|l| l.chars().count() > self.max_chars) {
                    w.push(format!("a line of {} characters (at most {})", l.chars().count(), self.max_chars));
                }
                if let Some(m) = self.max_cps
                    && c.cps() > m + 0.05
                {
                    w.push(format!("{:.1} characters a second (at most {m:.0})", c.cps()));
                }
                if let Some(m) = self.max_wpm
                    && Self::words_a_minute(c) > m + 0.5
                {
                    w.push(format!("{:.0} words a minute (at most {m:.0})", Self::words_a_minute(c)));
                }
                let dur = c.end - c.start;
                if dur < self.min_dur {
                    w.push(format!("on screen {:.2} s (at least {:.2})", dur as f64 / FLICKS as f64, self.min_dur as f64 / FLICKS as f64));
                }
                if dur > self.max_dur {
                    w.push(format!("on screen {:.1} s (at most {:.1})", dur as f64 / FLICKS as f64, self.max_dur as f64 / FLICKS as f64));
                }
                if let Some(n) = cues.get(i + 1) {
                    let g = n.start - c.end;
                    if g > 0 && g < gap && !cuts.contains(&n.start) {
                        w.push(format!("{} frame{} before the next (at least {})", g / frame, if g / frame == 1 { "" } else { "s" }, self.min_gap_frames));
                    }
                }
                for &k in cuts {
                    if c.start < k && k < c.end - frame {
                        w.push("runs over a shot change".into());
                    }
                    let (ds, de) = ((c.start - k).abs(), (k - c.end).abs());
                    if ds > 0 && ds <= snap && c.start != k {
                        w.push(format!("starts {} frames from a shot change (on it, or {} or more away)", ds / frame, self.snap_frames + 1));
                    }
                    if de > 0 && de <= snap && c.end != k - gap && c.end != k {
                        w.push(format!("ends {} frames from a shot change ({} before it, or {} or more away)", de / frame, self.min_gap_frames, self.snap_frames + 1));
                    }
                }
                if let Some((x, y)) = c.position
                    && (x < self.safe as f32 || x > 1.0 - self.safe as f32 || y < self.safe as f32 || y > 1.0 - self.safe as f32)
                {
                    w.push("outside the title-safe area".into());
                }
                w.dedup();
                w
            })
            .collect()
    }

    /// `cues` made to keep to the standard where that can be done without losing words:
    /// lines broken again within its limits, starts and ends put on shot changes within
    /// reach, short cues held longer into the space after them, gaps opened to the least,
    /// long cues ended at the most. What still breaks it is reported.
    pub fn conform(&self, cues: &[Cue], cuts: &[i64], frame: i64) -> (Vec<Cue>, Vec<String>) {
        let gap = self.min_gap_frames * frame;
        let snap = self.snap_frames * frame;
        let mut sorted: Vec<Cue> = cues.to_vec();
        sorted.sort_by_key(|c| c.start);
        let on = |t: i64| (t + frame / 2).div_euclid(frame) * frame;
        // A cue whose words need more lines than the standard allows: split into cues of
        // its lines, the time shared by their characters.
        let mut out: Vec<Cue> = Vec::new();
        let limit_cps = self.max_cps.unwrap_or_else(|| self.max_wpm.unwrap_or(180.0) * 5.5 / 60.0);
        let starts: Vec<i64> = sorted.iter().map(|c| c.start).collect();
        for (ci, c) in sorted.into_iter().enumerate() {
            let words: Vec<&str> = c.text.split_whitespace().collect();
            let lines = break_lines(&words, self.max_chars);
            if lines.len() <= self.max_lines {
                out.push(c);
                continue;
            }
            // As few cues as fit, the words shared evenly between them by characters.
            let mut n = lines.len().div_ceil(self.max_lines);
            let parts: Vec<String> = loop {
                let total: usize = words.iter().map(|w| w.chars().count() + 1).sum();
                let mut parts: Vec<Vec<&str>> = vec![Vec::new()];
                let mut acc = 0;
                for w in &words {
                    let share = total * parts.len() / n;
                    if acc >= share && parts.len() < n && !parts.last().is_some_and(Vec::is_empty) {
                        parts.push(Vec::new());
                    }
                    parts.last_mut().expect("a part").push(w);
                    acc += w.chars().count() + 1;
                }
                let broken: Vec<Vec<String>> = parts.iter().map(|p| break_lines(p, self.max_chars)).collect();
                if broken.iter().all(|b| b.len() <= self.max_lines) || n >= words.len() {
                    break broken.into_iter().map(|b| b.join("\n")).collect();
                }
                n += 1;
            };
            // Laid out over the space it has, the free time after it too, each part as
            // long as it needs to be read (its least time, its characters at the speed).
            let needs: Vec<i64> = parts.iter().map(|p| self.min_dur.max((p.chars().filter(|ch| *ch != '\n').count() as f64 / limit_cps * FLICKS as f64).ceil() as i64)).collect();
            let free = starts.get(ci + 1).map_or(i64::MAX, |n| n - gap);
            let span = (c.end - c.start).max((needs.iter().sum::<i64>() + gap * (parts.len() as i64 - 1)).min(free.saturating_sub(c.start)));
            let total: i64 = needs.iter().sum::<i64>().max(1);
            let mut at = c.start;
            for (k, p) in parts.iter().enumerate() {
                let end = if k + 1 == parts.len() { c.start + span } else { on(at + span * needs[k] / total) };
                out.push(Cue { start: at, end: if k + 1 == parts.len() { end } else { end - gap }, text: p.clone(), ..c.clone() });
                at = end;
            }
        }
        // First every cue's lines and start: lines within the limits (the words kept), the
        // start onto a shot change within reach (not back before the cue before's start).
        for i in 0..out.len() {
            let too_long = out[i].text.lines().count() > self.max_lines || out[i].text.lines().any(|l| l.chars().count() > self.max_chars);
            if too_long {
                let words: Vec<String> = out[i].text.split_whitespace().map(str::to_owned).collect();
                out[i].text = break_lines(&words.iter().map(String::as_str).collect::<Vec<_>>(), self.max_chars).join("\n");
            }
            let prev_start = if i > 0 { out[i - 1].start } else { i64::MIN };
            if let Some(&k) = cuts.iter().filter(|&&k| (k - out[i].start).abs() <= snap && k > prev_start && k < out[i].end).min_by_key(|&&k| (k - out[i].start).abs()) {
                out[i].start = k;
            }
        }
        // Then each one's end: its least time, slower to read into the space after it, its
        // most time, onto a shot change within reach, the gap to the next opened.
        for i in 0..out.len() {
            let next_start = out.get(i + 1).map(|n| n.start).unwrap_or(i64::MAX);
            let room = next_start.saturating_sub(gap).min(out[i].start + self.max_dur);
            if out[i].end - out[i].start < self.min_dur {
                out[i].end = (out[i].start + self.min_dur).min(room).max(out[i].end);
            }
            let limit_cps = self.max_cps.unwrap_or_else(|| self.max_wpm.unwrap_or(180.0) * 5.5 / 60.0);
            let chars = out[i].text.chars().filter(|c| *c != '\n').count() as f64;
            let needs = out[i].start + (chars / limit_cps * FLICKS as f64).ceil() as i64;
            if out[i].cps() > limit_cps && needs > out[i].end {
                out[i].end = needs.min(room).max(out[i].end);
            }
            if out[i].end - out[i].start > self.max_dur {
                out[i].end = out[i].start + self.max_dur;
            }
            if let Some(&k) = cuts.iter().filter(|&&k| (k - out[i].end).abs() <= snap && k - gap > out[i].start).min_by_key(|&&k| (k - out[i].end).abs()) {
                let to = k - gap;
                if to <= next_start && to - out[i].start <= self.max_dur {
                    out[i].end = to;
                }
            }
            if next_start != i64::MAX && next_start - out[i].end < gap && !cuts.contains(&next_start) {
                out[i].end = (next_start - gap).max(out[i].start + frame);
            }
            out[i].start = on(out[i].start);
            out[i].end = on(out[i].end).max(out[i].start + frame);
        }
        let report: Vec<String> = self
            .check(&out, cuts, frame)
            .iter()
            .enumerate()
            .filter(|(_, w)| !w.is_empty())
            .map(|(i, w)| format!("cue {} ({}): {}", i + 1, out[i].text.lines().next().unwrap_or(""), w.join("; ")))
            .collect();
        (out, report)
    }
}

// SubRip.

fn srt_time(t: i64, sep: char) -> String {
    let ms = (t.max(0) as i128 * 1000 / FLICKS as i128) as i64;
    format!("{:02}:{:02}:{:02}{sep}{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000)
}

fn parse_clock(s: &str) -> Result<i64> {
    // "HH:MM:SS,mmm", "HH:MM:SS.mmm", "MM:SS.mmm", "H:MM:SS.mmm"
    let s = s.trim();
    let (hms, frac) = s.split_once([',', '.']).ok_or_else(|| anyhow!(tx!("{s:?} is not a time")))?;
    let parts: Vec<i64> = hms.split(':').map(|p| p.trim().parse::<i64>().map_err(|_| anyhow!(tx!("{s:?} is not a time")))).collect::<Result<_>>()?;
    let secs = match parts.as_slice() {
        [h, m, sec] => (h * 60 + m) * 60 + sec,
        [m, sec] => m * 60 + sec,
        _ => bail!(tx!("{s:?} is not a time")),
    };
    let digits = frac.trim();
    let ms: i64 = format!("{digits:0<3}")[..3].parse().map_err(|_| anyhow!(tx!("{s:?} is not a time")))?;
    Ok(secs * FLICKS + ms * FLICKS / 1000)
}

fn strip_tags(s: &str) -> (String, bool) {
    let italic = s.contains("<i>");
    let mut out = String::new();
    let mut tag = false;
    for c in s.chars() {
        match c {
            '<' => tag = true,
            '>' if tag => tag = false,
            _ if !tag => out.push(c),
            _ => {}
        }
    }
    (out, italic)
}

pub fn write_srt(cues: &[Cue], speakers: bool) -> String {
    let mut out = String::new();
    for (n, c) in cues.iter().enumerate() {
        let text = with_speaker(c, speakers);
        let text = if c.italic { format!("<i>{text}</i>") } else { text };
        out.push_str(&format!("{}\n{} --> {}\n{}\n\n", n + 1, srt_time(c.start, ','), srt_time(c.end, ','), text));
    }
    out
}

fn with_speaker(c: &Cue, speakers: bool) -> String {
    match (&c.speaker, speakers) {
        (Some(s), true) if !c.text.starts_with('-') && !c.text.starts_with(&format!("{s}:")) => format!("{s}: {}", c.text),
        _ => c.text.clone(),
    }
}

pub fn read_srt(text: &str) -> Result<Vec<Cue>> {
    let text = text.trim_start_matches('\u{feff}').replace("\r\n", "\n");
    let mut cues = Vec::new();
    for block in text.split("\n\n").map(str::trim).filter(|b| !b.is_empty()) {
        let mut lines = block.lines();
        let mut first = lines.next().unwrap_or("");
        if !first.contains("-->") {
            first = lines.next().unwrap_or("");
        }
        let (a, b) = first.split_once("-->").ok_or_else(|| anyhow!(tx!("an SRT cue without its times: {first:?}")))?;
        let b = b.split_whitespace().next().unwrap_or("");
        let body: Vec<&str> = lines.collect();
        let (t, italic) = strip_tags(&body.join("\n"));
        cues.push(Cue { italic, ..Cue::new(parse_clock(a)?, parse_clock(b)?, &t) });
    }
    Ok(cues)
}

// WebVTT.

pub fn write_vtt(cues: &[Cue], speakers: bool) -> String {
    let mut out = String::from("WEBVTT\n\n");
    for c in cues {
        let mut settings = String::new();
        if let Some((x, y)) = c.position {
            settings = format!(" position:{:.0}% line:{:.0}%", x * 100.0, y * 100.0);
        }
        let mut text = with_speaker(c, false);
        if speakers && let Some(s) = &c.speaker {
            text = format!("<v {s}>{text}");
        }
        if c.italic {
            text = format!("<i>{text}</i>");
        }
        out.push_str(&format!("{} --> {}{settings}\n{text}\n\n", srt_time(c.start, '.'), srt_time(c.end, '.')));
    }
    out
}

pub fn read_vtt(text: &str) -> Result<Vec<Cue>> {
    let text = text.trim_start_matches('\u{feff}').replace("\r\n", "\n");
    if !text.starts_with("WEBVTT") {
        bail!(tx!("not a WebVTT file (it starts WEBVTT)"));
    }
    let mut cues = Vec::new();
    for block in text.split("\n\n").skip(1).map(str::trim).filter(|b| !b.is_empty()) {
        if block.starts_with("NOTE") || block.starts_with("STYLE") || block.starts_with("REGION") {
            continue;
        }
        let mut lines = block.lines();
        let mut first = lines.next().unwrap_or("");
        if !first.contains("-->") {
            first = lines.next().unwrap_or("");
        }
        let Some((a, rest)) = first.split_once("-->") else { continue };
        let mut it = rest.split_whitespace();
        let b = it.next().unwrap_or("");
        let mut pos = (None, None);
        for s in it {
            if let Some(v) = s.strip_prefix("position:") {
                pos.0 = v.trim_end_matches('%').split(',').next().and_then(|v| v.parse::<f32>().ok()).map(|v| v / 100.0);
            }
            if let Some(v) = s.strip_prefix("line:") {
                pos.1 = v.trim_end_matches('%').split(',').next().and_then(|v| v.trim_end_matches('%').parse::<f32>().ok()).map(|v| v / 100.0);
            }
        }
        let raw = lines.collect::<Vec<_>>().join("\n");
        let speaker = raw.split_once("<v ").and_then(|(_, r)| r.split_once('>')).map(|(s, _)| s.trim().to_string());
        let (t, italic) = strip_tags(&raw);
        let position = match pos {
            (Some(x), Some(y)) => Some((x, y)),
            _ => None,
        };
        cues.push(Cue { speaker, italic, position, ..Cue::new(parse_clock(a)?, parse_clock(b)?, &t) });
    }
    Ok(cues)
}

// SBV.

fn sbv_time(t: i64) -> String {
    let ms = (t.max(0) as i128 * 1000 / FLICKS as i128) as i64;
    format!("{}:{:02}:{:02}.{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000)
}

pub fn write_sbv(cues: &[Cue], speakers: bool) -> String {
    cues.iter().map(|c| format!("{},{}\n{}\n\n", sbv_time(c.start), sbv_time(c.end), with_speaker(c, speakers))).collect()
}

pub fn read_sbv(text: &str) -> Result<Vec<Cue>> {
    let text = text.trim_start_matches('\u{feff}').replace("\r\n", "\n");
    let mut cues = Vec::new();
    for block in text.split("\n\n").map(str::trim).filter(|b| !b.is_empty()) {
        let mut lines = block.lines();
        let first = lines.next().unwrap_or("");
        let (a, b) = first.split_once(',').ok_or_else(|| anyhow!(tx!("an SBV cue without its times: {first:?}")))?;
        cues.push(Cue::new(parse_clock(a)?, parse_clock(b)?, &lines.collect::<Vec<_>>().join("\n")));
    }
    Ok(cues)
}

// SCC: CEA-608 pop-on captions, field 1, channel 1.

const SCC_RATE: Rate = Rate { num: 30000, den: 1001 };
/// 608's limits: 32 columns, 4 rows.
pub const SCC_COLUMNS: usize = 32;
pub const SCC_ROWS: usize = 4;

fn parity(b: u8) -> u8 {
    let b = b & 0x7f;
    if b.count_ones() % 2 == 0 { b | 0x80 } else { b }
}

fn pair(a: u8, b: u8) -> String {
    format!("{:02x}{:02x}", parity(a), parity(b))
}

/// The 608 code for a character, with what it was given as (characters 608 lacks become
/// their nearest, said in the report).
fn char608(c: char) -> (u8, bool) {
    match c {
        ' '..='&' | '('..=')' | '+'..='Z' | '[' | ']' | 'a'..='z' | '\'' => (c as u8, true),
        '*' => (b'*', true),
        '‘' | '’' => (b'\'', true),
        '“' | '”' => (b'"', true),
        '—' | '–' => (b'-', false),
        'é' => (0x5c, true),
        'í' => (0x5e, true),
        'ó' => (0x5f, true),
        'ú' => (0x60, true),
        'á' => (0x2a, true),
        'ç' => (0x7b, true),
        '÷' => (0x7c, true),
        'Ñ' => (0x7d, true),
        'ñ' => (0x7e, true),
        _ if c.is_ascii() => (c as u8, true),
        _ => (b'?', false),
    }
}

fn from608(b: u8) -> char {
    match b {
        0x2a => 'á',
        0x5c => 'é',
        0x5e => 'í',
        0x5f => 'ó',
        0x60 => 'ú',
        0x7b => 'ç',
        0x7c => '÷',
        0x7d => 'Ñ',
        0x7e => 'ñ',
        _ => b as char,
    }
}

/// Preamble address code for row `row` (1..=15), column 0, italics or not.
fn pac(row: usize, italic: bool) -> (u8, u8) {
    let first = [0x11, 0x11, 0x12, 0x12, 0x15, 0x15, 0x16, 0x16, 0x17, 0x17, 0x10, 0x13, 0x13, 0x14, 0x14][row - 1];
    let even_in_pair = matches!(row, 2 | 4 | 6 | 8 | 10 | 13 | 15);
    let second = if even_in_pair { 0x60 } else { 0x40 } + if italic { 0x0e } else { 0 };
    (first, second)
}

fn pac_row(a: u8, b: u8) -> Option<(usize, bool)> {
    let a = a & 0x7f;
    let b = b & 0x7f;
    if !(0x10..=0x17).contains(&a) || !(0x40..=0x7f).contains(&b) {
        return None;
    }
    let low = b < 0x60;
    let row = match (a, low) {
        (0x11, true) => 1,
        (0x11, false) => 2,
        (0x12, true) => 3,
        (0x12, false) => 4,
        (0x15, true) => 5,
        (0x15, false) => 6,
        (0x16, true) => 7,
        (0x16, false) => 8,
        (0x17, true) => 9,
        (0x17, false) => 10,
        (0x10, true) => 11,
        (0x13, true) => 12,
        (0x13, false) => 13,
        (0x14, true) => 14,
        (0x14, false) => 15,
        _ => return None,
    };
    Some((row, (b & 0x1f) == 0x0e))
}

/// The cues as SCC (29.97 drop-frame timecode, pop-on: each caption loaded off screen
/// and shown at its start by End of Caption, cleared at its end), each to 608's 32
/// columns and 4 rows (re-broken where longer, said in the report).
pub fn write_scc(cues: &[Cue], speakers: bool) -> (String, Vec<String>) {
    let mut out = String::from("Scenarist_SCC V1.0\n\n");
    let mut report = Vec::new();
    // To the nearest 29.97 frame, so a cue read back and snapped to its sequence's grid
    // comes back where it was (within half of either frame).
    let tc = |t: i64| {
        let d = SCC_RATE.den as i128 * FLICKS as i128;
        timecode::format(((t as i128 * SCC_RATE.num as i128 + d / 2) / d) as i64, SCC_RATE, true)
    };
    let frame = FLICKS * SCC_RATE.den / SCC_RATE.num;
    for (n, c) in cues.iter().enumerate() {
        let text = with_speaker(c, speakers);
        let mut lines: Vec<String> = text.lines().map(str::to_string).collect();
        if lines.len() > SCC_ROWS || lines.iter().any(|l| l.chars().count() > SCC_COLUMNS) {
            let words: Vec<&str> = text.split_whitespace().collect();
            lines = break_lines(&words, SCC_COLUMNS);
            report.push(format!("cue {} re-broken to 32 columns", n + 1));
            if lines.len() > SCC_ROWS {
                lines.truncate(SCC_ROWS);
                report.push(format!("cue {} cut to 4 rows", n + 1));
            }
        }
        let mut codes = vec![pair(0x14, 0x20), pair(0x14, 0x20), pair(0x14, 0x2e), pair(0x14, 0x2e)];
        let first_row = 16 - lines.len();
        let mut lossy = false;
        for (k, line) in lines.iter().enumerate() {
            let (a, b) = pac(first_row + k, c.italic);
            codes.push(pair(a, b));
            codes.push(pair(a, b));
            let bytes: Vec<u8> = line
                .chars()
                .map(|ch| {
                    let (b, ok) = char608(ch);
                    lossy |= !ok;
                    b
                })
                .collect();
            for ch in bytes.chunks(2) {
                codes.push(pair(ch[0], *ch.get(1).unwrap_or(&0x00)));
            }
        }
        if lossy {
            report.push(format!("cue {}: characters 608 lacks written as their nearest", n + 1));
        }
        codes.push(pair(0x14, 0x2f));
        codes.push(pair(0x14, 0x2f));
        // Sent so End of Caption (the first of its pair, as a decoder acts on it) lands on
        // the cue's start, a code a frame.
        let sent = c.start - (codes.len() as i64 - 2) * frame;
        out.push_str(&format!("{}\t{}\n\n", tc(sent.max(0)), codes.join(" ")));
        let next = cues.get(n + 1).map(|x| x.start - frame * 30);
        if next.is_none_or(|nx| c.end < nx) {
            out.push_str(&format!("{}\t{} {}\n\n", tc(c.end), pair(0x14, 0x2c), pair(0x14, 0x2c)));
        }
    }
    (out, report)
}

/// An SCC file's pop-on captions as cues: shown at End of Caption, cleared at Erase
/// Displayed Memory (or the next caption shown).
pub fn read_scc(text: &str) -> Result<Vec<Cue>> {
    let text = text.trim_start_matches('\u{feff}').replace("\r\n", "\n");
    let mut lines = text.lines();
    if !lines.next().unwrap_or("").starts_with("Scenarist_SCC") {
        bail!(tx!("not an SCC file (it starts Scenarist_SCC V1.0)"));
    }
    let frame = FLICKS * SCC_RATE.den / SCC_RATE.num;
    let at = |n: i64| (n as i128 * SCC_RATE.den as i128 * FLICKS as i128 / SCC_RATE.num as i128) as i64;
    let mut cues: Vec<Cue> = Vec::new();
    let mut buffer: Vec<(usize, String)> = Vec::new();
    let mut italic = false;
    let mut shown: Option<usize> = None;
    let mut last: Option<(u8, u8)> = None;
    for line in lines.map(str::trim).filter(|l| !l.is_empty()) {
        let (tc, codes) = line.split_once(char::is_whitespace).ok_or_else(|| anyhow!(tx!("an SCC line without codes: {line:?}")))?;
        let (n, _) = timecode::parse(tc, SCC_RATE)?;
        let t0 = at(n);
        for (k, code) in codes.split_whitespace().enumerate() {
            let v = u16::from_str_radix(code, 16).map_err(|_| anyhow!(tx!("{code:?} is not an SCC code")))?;
            let (a, b) = ((v >> 8) as u8 & 0x7f, (v & 0xff) as u8 & 0x7f);
            let t = t0 + k as i64 * frame;
            if (0x10..=0x1f).contains(&a) {
                // Control codes are sent twice: the second ignored.
                if last == Some((a, b)) {
                    last = None;
                    continue;
                }
                last = Some((a, b));
                match (a, b) {
                    (0x14, 0x20) => {
                        buffer.clear();
                        italic = false;
                    }
                    (0x14, 0x2e) => buffer.clear(),
                    (0x14, 0x2f) => {
                        if let Some(i) = shown.take() {
                            cues[i].end = cues[i].end.min(t);
                        }
                        let text = buffer.iter().map(|(_, s)| s.trim_end().to_string()).collect::<Vec<_>>().join("\n");
                        cues.push(Cue { italic, ..Cue::new(t, i64::MAX, &text) });
                        shown = Some(cues.len() - 1);
                        buffer.clear();
                    }
                    (0x14, 0x2c) => {
                        if let Some(i) = shown.take() {
                            cues[i].end = t;
                        }
                    }
                    _ => {
                        if let Some((row, it)) = pac_row(a, b) {
                            italic |= it;
                            buffer.push((row, String::new()));
                        }
                    }
                }
                continue;
            }
            last = None;
            if buffer.is_empty() {
                buffer.push((15, String::new()));
            }
            let row = buffer.last_mut().expect("a row");
            for ch in [a, b] {
                if ch >= 0x20 {
                    row.1.push(from608(ch));
                }
            }
        }
    }
    for c in cues.iter_mut().filter(|c| c.end == i64::MAX) {
        c.end = c.start + 4 * FLICKS;
    }
    Ok(cues)
}

// TTML (IMSC1 text profile).

fn xml(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn ttml_time(t: i64) -> String {
    let ms = (t.max(0) as i128 * 1000 / FLICKS as i128) as i64;
    format!("{:02}:{:02}:{:02}.{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000)
}

pub fn write_ttml(cues: &[Cue], language: &str, speakers: bool) -> String {
    let mut out = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<tt xmlns=\"http://www.w3.org/ns/ttml\" xmlns:tts=\"http://www.w3.org/ns/ttml#styling\" xmlns:ttp=\"http://www.w3.org/ns/ttml#parameter\" xmlns:ittp=\"http://www.w3.org/ns/ttml/profile/imsc1#parameter\" ttp:profile=\"http://www.w3.org/ns/ttml/profile/imsc1/text\" xml:lang=\"{}\">\n<head>\n<styling>\n<style xml:id=\"s1\" tts:color=\"white\" tts:backgroundColor=\"black\" tts:fontSize=\"100%\" tts:textAlign=\"center\"/>\n</styling>\n<layout>\n<region xml:id=\"bottom\" tts:origin=\"10% 80%\" tts:extent=\"80% 15%\" tts:displayAlign=\"after\"/>\n</layout>\n</head>\n<body style=\"s1\">\n<div region=\"bottom\">\n",
        xml(if language.is_empty() { "en" } else { language })
    );
    for c in cues {
        let text = xml(&with_speaker(c, speakers)).replace('\n', "<br/>");
        let text = if c.italic { format!("<span tts:fontStyle=\"italic\">{text}</span>") } else { text };
        out.push_str(&format!("<p begin=\"{}\" end=\"{}\">{}</p>\n", ttml_time(c.start), ttml_time(c.end), text));
    }
    out.push_str("</div>\n</body>\n</tt>\n");
    out
}

/// A caption file's format from its name ("srt", "vtt", "sbv", "scc", "ttml").
pub fn format_of(path: &str) -> Option<&'static str> {
    let ext = path.rsplit('.').next()?.to_ascii_lowercase();
    Some(match ext.as_str() {
        "srt" => "srt",
        "vtt" | "webvtt" => "vtt",
        "sbv" => "sbv",
        "scc" => "scc",
        "ttml" | "dfxp" | "xml" => "ttml",
        _ => return None,
    })
}

/// A caption file read, by its format.
pub fn read(format: &str, text: &str) -> Result<Vec<Cue>> {
    match format {
        "srt" => read_srt(text),
        "vtt" => read_vtt(text),
        "sbv" => read_sbv(text),
        "scc" => read_scc(text),
        "ttml" => bail!(tx!("TTML is written, not read: bring in SRT, WebVTT, SBV or SCC")),
        _ => bail!(tx!("no caption format {format:?}: srt, vtt, sbv, scc")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn w(start_s: f64, end_s: f64, text: &str, who: &str) -> Word {
        Word { start: (start_s * FLICKS as f64) as i64, end: (end_s * FLICKS as f64) as i64, text: text.into(), speaker: Some(who.into()) }
    }

    #[test]
    fn cues_keep_to_the_rules() {
        let mut words = Vec::new();
        let mut t = 0.0;
        for (i, word) in "Well I never thought we would get here so soon. But here we are, at the end of a very long road and nobody knew.".split(' ').enumerate() {
            words.push(w(t, t + 0.3, word, if i < 22 { "Ann" } else { "Bo" }));
            t += 0.35;
        }
        let (cues, report) = make(&words, &Rules::default());
        assert!(report.is_empty(), "{report:?}");
        for c in &cues {
            assert!(c.text.lines().count() <= 2 && c.text.lines().all(|l| l.chars().count() <= 42), "{c:?}");
            assert!(c.end - c.start <= 6 * FLICKS && c.cps() <= 20.5, "{c:?} {}", c.cps());
        }
        assert!(cues[0].text.replace('\n', " ").ends_with("soon."), "a sentence's end ends a cue: {:?}", cues[0].text);
        assert!(cues.iter().any(|c| c.text.starts_with("- ")), "a speaker change is said with a dash");
        let cut = Rules { cuts: vec![(2.0 * FLICKS as f64) as i64], ..Rules::default() };
        let (cues, _) = make(&words, &cut);
        assert!(cues.iter().all(|c| !(c.start < cut.cuts[0] && c.end > cut.cuts[0])), "no cue runs over a cut");
    }

    #[test]
    fn srt_vtt_and_sbv_go_round() {
        let cues = vec![Cue::new(FLICKS, FLICKS * 3, "Hello there.\nGeneral."), Cue { italic: true, ..Cue::new(FLICKS * 4, FLICKS * 6 + FLICKS / 2, "Off screen") }];
        let srt = write_srt(&cues, false);
        assert_eq!(read_srt(&srt).unwrap(), cues);
        assert_eq!(write_srt(&read_srt(&srt).unwrap(), false), srt, "byte for byte");
        let vtt = write_vtt(&cues, false);
        assert_eq!(read_vtt(&vtt).unwrap(), cues);
        let sbv = write_sbv(&cues, false);
        let back = read_sbv(&sbv).unwrap();
        assert_eq!(back.iter().map(|c| (c.start, c.end, c.text.clone())).collect::<Vec<_>>(), cues.iter().map(|c| (c.start, c.end, c.text.clone())).collect::<Vec<_>>());
    }

    #[test]
    fn scc_goes_round_and_keeps_to_608() {
        let frame = FLICKS * 1001 / 30000;
        let cues = vec![Cue::new(frame * 120, frame * 200, "Hello there,\ngeneral."), Cue { italic: true, ..Cue::new(frame * 300, frame * 390, "(music playing)") }];
        let (scc, report) = write_scc(&cues, false);
        assert!(report.is_empty(), "{report:?}");
        let back = read_scc(&scc).unwrap();
        assert_eq!(back.len(), 2);
        for (a, b) in back.iter().zip(&cues) {
            assert!((a.start - b.start).abs() <= frame && (a.end - b.end).abs() <= frame && a.text == b.text && a.italic == b.italic, "{a:?} against {b:?}");
        }
        let (again, _) = write_scc(&back, false);
        assert_eq!(again, scc, "read and written again, byte for byte");
        let (_, report) = write_scc(&[Cue::new(frame * 30, frame * 90, "This line of text is far longer than thirty-two columns allow")], false);
        assert!(report.iter().any(|r| r.contains("re-broken")), "{report:?}");
    }

    #[test]
    fn standards_check_and_conform() {
        let frame = FLICKS / 25;
        let us = standard("us_broadcast");
        assert_eq!((us.max_chars, us.max_lines, us.cea608), (32, 2, true));
        assert_eq!(standard("nope").id, "us_broadcast", "the default");
        let cut = 100 * frame;
        let cues = vec![
            Cue::new(10 * frame, 14 * frame, "Short."),
            Cue::new(40 * frame, 95 * frame, "This first line is far too long for a broadcast caption line here, and so it goes on and on"),
            Cue::new(96 * frame, 140 * frame, "It runs over the shot change."),
        ];
        let w = us.check(&cues, &[cut], frame);
        assert!(w[0].iter().any(|x| x.contains("on screen")), "{:?}", w[0]);
        assert!(w[1].iter().any(|x| x.contains("characters (at most 32)")) && w[1].iter().any(|x| x.contains("before the next")), "{:?}", w[1]);
        assert!(w[2].iter().any(|x| x.contains("shot change")), "{:?}", w[2]);
        let (fixed, report) = us.conform(&cues, &[cut], frame);
        let w2 = us.check(&fixed, &[cut], frame);
        assert_eq!(fixed.len(), 4, "the cue too long for two lines split in two: {fixed:?}");
        // Lines within the limits and the gaps open; too many words for the time, which
        // can't be fixed without losing some, is reported.
        assert!(w2[1..3].iter().all(|w| w.iter().all(|x| x.contains("characters a second"))), "lines broken, the gaps opened: {:?} {:?}", fixed[1..3].to_vec(), &w2[1..3]);
        assert!(report.iter().any(|r| r.contains("characters a second")), "what can't be fixed is reported: {report:?}");
        assert_eq!(fixed[3].start, cut, "a start 4 frames from a shot change goes onto it");
        assert!(fixed[0].end - fixed[0].start >= us.min_dur, "a short cue held to its least");
        let lines = break_lines(&"So we went down to the old river and sat by the mill".split(' ').collect::<Vec<_>>(), 32);
        assert!(lines.len() == 2 && lines.iter().all(|l| !l.ends_with(" the") && !l.ends_with(" and") && !l.ends_with(" to")), "no line ends on a weak word: {lines:?}");
        let lines = break_lines(&"I asked Dr. Smith about it after lunch".split(' ').collect::<Vec<_>>(), 20);
        assert!(lines.iter().all(|l| !l.ends_with("Dr.")), "a title stays with its name: {lines:?}");
    }

    #[test]
    fn ttml_is_written() {
        let t = write_ttml(&[Cue::new(FLICKS, FLICKS * 2, "A & B\nC")], "en-GB", false);
        assert!(t.contains("xml:lang=\"en-GB\"") && t.contains("begin=\"00:00:01.000\"") && t.contains("A &amp; B<br/>C"));
    }
}
