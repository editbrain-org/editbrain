//! Performance search: the words marked in the cut found in every take that says them,
//! so readings can be chosen and cut in stacked, to be played against each other.
//!
//! It looks in the marked take's setup, its scene or the whole project, close readings
//! too. Each chosen reading goes on tracks of its own above the cut (new picture tracks
//! above, new sound tracks after), the best lowest, lined up with the cut's reading by
//! its sound: the whole marked line compared, a little either side, every 2 ms from the
//! samples themselves, by its loudness twice over: plain (its peaks, as a waveform is
//! drawn) and in dB (every syllable, quiet ones too), the two matches averaged (either
//! alone leaves the other 16 to 20 ms off, both together a median 4 to 6 ms). The
//! reading is moved up to `SLIP_MOST` from where its words put it (their times are often
//! off by a few hundred milliseconds), a far move having to match clearly better than a
//! near one (`FAR_COST` at `SLIP_MOST`: a short line can look like another a second
//! away); under `SURE`, no clear match: the words' place stands.
//!
//! Takes are grouped by their slate names (characters.rs, `slate`).

use std::collections::{BTreeSet, HashMap};

use serde_json::{Value, json};

use crate::characters::{self, Cast, F, Shots};
use crate::edit_list::Transcript;

/// A close reading says at least this share of the words, in order.
pub const CLOSE: f64 = 0.6;
/// The step loudness is compared at: 2 ms.
pub const STEP: i64 = F / 500;
/// Seconds of the cut either side of the marked words compared too.
pub const PAD: f64 = 0.15;
/// The furthest a reading is moved from where its words put it, seconds.
pub const SLIP_MOST: f64 = 0.6;
/// Seconds moved at no cost.
const NEAR_FREE: f64 = 0.15;
const FAR_COST: f64 = 0.15;
/// A match under this is no clear match.
pub const SURE: f64 = 0.55;
/// A reading is at most this many times the cut's length, and seconds more.
const LONGEST: (f64, f64) = (2.0, 1.0);
/// Frames before the first word and after the last, unless said.
pub const HANDLES: (i64, i64) = (3, 3);

/// The blocks two lists have alike, in order: (place in `a`, place in `b`, how many),
/// the longest first found, then those either side of it (as Python's difflib matches,
/// with nothing counted as junk).
pub fn matching_blocks<T: Eq + std::hash::Hash>(a: &[T], b: &[T]) -> Vec<(usize, usize, usize)> {
    let mut b2j: HashMap<&T, Vec<usize>> = HashMap::new();
    for (j, x) in b.iter().enumerate() {
        b2j.entry(x).or_default().push(j);
    }
    let longest = |alo: usize, ahi: usize, blo: usize, bhi: usize| {
        let (mut besti, mut bestj, mut bestsize) = (alo, blo, 0);
        let mut j2len: HashMap<usize, usize> = HashMap::new();
        for (i, x) in a.iter().enumerate().take(ahi).skip(alo) {
            let mut new: HashMap<usize, usize> = HashMap::new();
            for &j in b2j.get(x).into_iter().flatten() {
                if j < blo {
                    continue;
                }
                if j >= bhi {
                    break;
                }
                let k = j.checked_sub(1).and_then(|p| j2len.get(&p)).copied().unwrap_or(0) + 1;
                new.insert(j, k);
                if k > bestsize {
                    (besti, bestj, bestsize) = (i + 1 - k, j + 1 - k, k);
                }
            }
            j2len = new;
        }
        (besti, bestj, bestsize)
    };
    let mut queue = vec![(0, a.len(), 0, b.len())];
    let mut found = Vec::new();
    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = longest(alo, ahi, blo, bhi);
        if k > 0 {
            found.push((i, j, k));
            if alo < i && blo < j {
                queue.push((alo, i, blo, j));
            }
            if i + k < ahi && j + k < bhi {
                queue.push((i + k, ahi, j + k, bhi));
            }
        }
    }
    found.sort();
    // Blocks that touch are one.
    let mut out: Vec<(usize, usize, usize)> = Vec::new();
    for (i, j, k) in found {
        match out.last_mut() {
            Some(l) if l.0 + l.2 == i && l.1 + l.2 == j => l.2 += k,
            _ => out.push((i, j, k)),
        }
    }
    out
}

/// Words written differently and said the same: a title, a number, a short form.
const SAME: &[&[&str]] = &[
    &["ms", "miss", "miz"],
    &["mr", "mister"],
    &["mrs", "missus", "misses"],
    &["dr", "doctor"],
    &["st", "saint"],
    &["ok", "okay"],
    &["alright", "allright"],
    &["gonna", "going"],
    &["cause", "'cause", "because", "cos", "cuz"],
    &["yeah", "yes", "yep", "yup"],
    &["0", "zero"],
    &["1", "one"],
    &["2", "two"],
    &["3", "three"],
    &["4", "four"],
    &["5", "five"],
    &["6", "six"],
    &["7", "seven"],
    &["8", "eight"],
    &["9", "nine"],
    &["10", "ten"],
    &["11", "eleven"],
    &["12", "twelve"],
];

/// A word as it sounds, roughly, whatever its spelling: letters that sound alike made
/// one (c, k and q; s and z; ph and f), silent ones dropped, doubled ones single, every
/// vowel the same. `vowels` false leaves the vowels out but a leading one.
fn sound(token: &str, vowels: bool) -> String {
    let t: String = token.chars().filter(|c| c.is_alphanumeric()).collect();
    let t = t.replace("ph", "f").replace("gh", "").replace("ck", "k").replace("wh", "w");
    let t = match t.get(..2) {
        Some("wr") | Some("kn") | Some("gn") => t[1..].to_owned(),
        _ => t,
    };
    let cs: Vec<char> = t.chars().collect();
    let mut out = String::new();
    let push = |c: char, out: &mut String| {
        let c = if "aeiouy".contains(c) { 'a' } else { c };
        if out.ends_with(c) || (c == 'a' && !vowels && !out.is_empty()) {
            return;
        }
        out.push(c);
    };
    for (i, &c) in cs.iter().enumerate() {
        match c {
            'c' if matches!(cs.get(i + 1), Some('e' | 'i' | 'y')) => push('s', &mut out),
            'c' | 'q' => push('k', &mut out),
            'z' => push('s', &mut out),
            'x' => {
                push('k', &mut out);
                push('s', &mut out);
            }
            c => push(c, &mut out),
        }
    }
    out
}

/// A word with what is written and not said left out: a doubled letter's second, an h
/// that is no part of ch, sh, th, ph or gh nor the first letter, a long word's last e.
fn plain(token: &str) -> String {
    let cs: Vec<char> = token.chars().filter(|c| c.is_alphanumeric()).collect();
    let mut out = String::new();
    for (i, &c) in cs.iter().enumerate() {
        if out.ends_with(c) || (c == 'h' && i > 0 && !matches!(cs[i - 1], 'c' | 's' | 't' | 'p' | 'g')) {
            continue;
        }
        out.push(c);
    }
    if cs.len() >= 5 && out.ends_with('e') {
        out.pop();
    }
    out
}

/// How many letters put in, left out or changed make `a` into `b`.
fn distance(a: &str, b: &str) -> usize {
    let (a, b): (Vec<char>, Vec<char>) = (a.chars().collect(), b.chars().collect());
    let mut row: Vec<usize> = (0..=b.len()).collect();
    for (i, x) in a.iter().enumerate() {
        let mut last = row[0];
        row[0] = i + 1;
        for (j, y) in b.iter().enumerate() {
            let now = (last + usize::from(x != y)).min(row[j] + 1).min(row[j + 1] + 1);
            last = row[j + 1];
            row[j + 1] = now;
        }
    }
    row[b.len()]
}

/// Whether two words (tokens) are the same word as far as a search for a line goes:
/// the same, written two ways (`SAME`), or sounding alike, as a transcriber spells a
/// name it does not know a different way each time ("Catwood", "Ketwood", "Ketward",
/// "Catterwood"). Sounding alike: the same but for letters not said ("Jon", "John"),
/// the same consonants in order (three or more), or,
/// in a word of five sounds or more starting with the same one, no more than a
/// quarter of them different. Short words are alike only when the same: "the" is
/// not "they".
pub fn alike(a: &str, b: &str) -> bool {
    if a == b {
        return true;
    }
    if SAME.iter().any(|set| set.contains(&a) && set.contains(&b)) {
        return true;
    }
    if a.chars().any(|c| c.is_numeric()) || b.chars().any(|c| c.is_numeric()) {
        return false;
    }
    if plain(a) == plain(b) {
        return true;
    }
    let (ka, kb) = (sound(a, false), sound(b, false));
    if ka == kb && ka.chars().count() >= 3 {
        return true;
    }
    let (fa, fb) = (sound(a, true), sound(b, true));
    let longest = fa.chars().count().max(fb.chars().count());
    longest >= 5 && fa.chars().next() == fb.chars().next() && distance(&fa, &fb) <= longest / 4
}

/// A take's words as a search for `want` hears them: one that is a wanted word said or
/// spelled another way becomes that word, so spelling keeps no reading from being found.
pub fn heard(want: &[String], said: &[String]) -> Vec<String> {
    let wanted: BTreeSet<&String> = want.iter().collect();
    let mut known: HashMap<&String, Option<&String>> = HashMap::new();
    said.iter()
        .map(|t| {
            if wanted.contains(t) {
                return t.clone();
            }
            known.entry(t).or_insert_with(|| want.iter().find(|w| alike(w, t))).map_or_else(|| t.clone(), |w| w.clone())
        })
        .collect()
}

/// One place the wanted words are said in a take.
#[derive(Clone, Debug, PartialEq)]
pub struct Reading {
    /// Places among the take's words said.
    pub first: usize,
    pub last: usize,
    pub exact: usize,
    pub extra: usize,
    pub score: f64,
    /// Every word, in order, nothing between.
    pub as_written: bool,
}

/// Where `want` (tokens) is said in `said` (a take's words said, as tokens, in order):
/// best first, none overlapping. As written: every word, in order, nothing between;
/// close (with `close`): at least `CLOSE` of the words, in order, the extra words
/// between counting against it.
pub fn readings(want: &[String], said: &[String], close: bool) -> Vec<Reading> {
    let n = want.len();
    if n == 0 || said.is_empty() {
        return Vec::new();
    }
    let starts: BTreeSet<&String> = want.iter().take(3).collect();
    let span = n + (n / 3).max(3);
    let mut found = Vec::new();
    for (k, t) in said.iter().enumerate() {
        if !starts.contains(t) {
            continue;
        }
        let blocks = matching_blocks(want, &said[k..(k + span).min(said.len())]);
        let (Some(head), Some(tail)) = (blocks.first(), blocks.last()) else { continue };
        let exact: usize = blocks.iter().map(|b| b.2).sum();
        // The stretch said, first matched to last.
        let (a, b) = (head.1, tail.1 + tail.2 - 1);
        let extra = (b - a + 1) - exact;
        let whole = exact == n && extra == 0;
        if !whole && (!close || (exact as f64 / n as f64) < CLOSE) {
            continue;
        }
        let score = (exact as f64 / (n + extra) as f64 * 1000.0).round_ties_even() / 1000.0;
        found.push(Reading { first: k + a, last: k + b, exact, extra, score, as_written: whole });
    }
    found.sort_by(|x, y| y.score.total_cmp(&x.score).then(x.first.cmp(&y.first)));
    let mut kept: Vec<Reading> = Vec::new();
    for r in found {
        if kept.iter().all(|q| r.last < q.first || r.first > q.last) {
            kept.push(r);
        }
    }
    kept
}

/// A clip to look in: its sound tracks' files, in order, each with where its time 0 is
/// against the clip's (flicks).
#[derive(Clone, Debug)]
pub struct Sounded {
    pub clip: u64,
    pub name: String,
    pub sound: Vec<(String, i64)>,
}

/// What the cut has between the marks, as a search needs it.
#[derive(Clone, Debug)]
pub struct Wanted {
    pub tokens: Vec<String>,
    /// The first word's start and the last's end, sequence flicks.
    pub start: i64,
    pub end: i64,
    /// The take the cut uses, and its words there: (media, index).
    pub clip: u64,
    pub in_cut: BTreeSet<(String, usize)>,
}

fn secs(s: f64) -> i64 {
    (s * F as f64).round() as i64
}

/// Every reading of the wanted words in `pool`: [{"clip", "name", "setup", "take",
/// "first", "last" (the transcript's words), "start", "end" (clip flicks), "said",
/// "exact", "extra", "score", "status", "n" (its reading in that take, from 1), "media",
/// "t0", "t1" (seconds into the file), "speaker": who says most of it as the transcript
/// names them, "" when it names no one}], best first. The reading the cut uses is left
/// out; another reading in the same take is not. `find` gives a media key's transcript.
pub fn search(want: &Wanted, pool: &[Sounded], close: bool, find: &dyn Fn(&str) -> Option<std::sync::Arc<Transcript>>, at: &dyn Fn(usize, usize)) -> Vec<Value> {
    let longest = (LONGEST.0 * (want.end - want.start) as f64 + LONGEST.1 * F as f64) as i64;
    let wanted: BTreeSet<&String> = want.tokens.iter().collect();
    let least = ((wanted.len() as f64 * if close { CLOSE } else { 1.0 }) as usize).saturating_sub(1).max(1);
    let mut out: Vec<(f64, String, usize, Value)> = Vec::new();
    for (k, c) in pool.iter().enumerate() {
        at(k, pool.len());
        // Its words: its first sound track's with a transcript, in the clip's time.
        let Some((media, shift, tr)) = c.sound.iter().find_map(|(m, shift)| find(m).map(|tr| (m, *shift, tr))) else { continue };
        // (index in the transcript, token, start, end) of each word said.
        let said: Vec<(usize, String, i64, i64)> = tr
            .words
            .iter()
            .enumerate()
            .filter(|(_, w)| w.said && secs(w.end) - shift > 0)
            .map(|(i, w)| (i, crate::word_index::token(&w.text), secs(w.start) - shift, secs(w.end) - shift))
            .filter(|w| !w.1.is_empty())
            .collect();
        let toks: Vec<String> = heard(&want.tokens, &said.iter().map(|w| w.1.clone()).collect::<Vec<_>>());
        if toks.iter().collect::<BTreeSet<_>>().intersection(&wanted).count() < least {
            continue; // hardly any of the words: not worth lining up
        }
        let (_, setup, take) = characters::slate(&c.name);
        let mut found = readings(&want.tokens, &toks, close);
        found.sort_by_key(|r| r.first);
        let mut n = 0;
        for rd in found {
            let (a, b) = (&said[rd.first], &said[rd.last]);
            if b.3 - a.2 > longest {
                continue; // its words strung out far longer than the line: not a reading of it
            }
            if c.clip == want.clip && said[rd.first..=rd.last].iter().any(|w| want.in_cut.contains(&(media.clone(), w.0))) {
                continue; // the reading the cut has (another take of the same file keeps its own)
            }
            n += 1;
            let text = said[rd.first..=rd.last].iter().map(|w| tr.words[w.0].text.as_str()).collect::<Vec<_>>().join(" ");
            let mut says: std::collections::BTreeMap<&str, usize> = Default::default();
            for w in &said[rd.first..=rd.last] {
                if let Some(who) = tr.speaker(w.0) {
                    *says.entry(who).or_default() += 1;
                }
            }
            let speaker = says.iter().max_by_key(|(name, n)| (**n, std::cmp::Reverse(**name))).map_or("", |(name, _)| *name);
            out.push((
                rd.score,
                c.name.clone(),
                n,
                json!({"clip": c.clip, "name": c.name, "setup": setup, "take": take, "first": a.0, "last": b.0, "start": a.2, "end": b.3, "said": text,
                       "exact": rd.exact, "extra": rd.extra, "score": rd.score, "status": if rd.as_written { "as written" } else { "close" }, "n": n,
                       "media": media, "t0": tr.words[a.0].start, "t1": tr.words[b.0].end, "speaker": speaker}),
            ));
        }
    }
    at(pool.len(), pool.len());
    out.sort_by(|x, y| y.0.total_cmp(&x.0).then(x.1.cmp(&y.1)).then(x.2.cmp(&y.2)));
    out.into_iter().map(|r| r.3).collect()
}

/// Who the script says speaks in the takes lined up with it: {media key: [(first word,
/// last word (of its transcript), the character as the script names them)]}.
pub type Scripted = std::collections::BTreeMap<String, Vec<(usize, usize, String)>>;

/// Who the script says speaks most of words `first` to `last` of `media`'s transcript;
/// None when the take is not lined up there.
pub fn scripted<'a>(by: &'a Scripted, media: &str, first: usize, last: usize) -> Option<&'a str> {
    by.get(media)?.iter().map(|(a, b, who)| ((*b.min(&last) as i64 - *a.max(&first) as i64 + 1), who.as_str())).filter(|x| x.0 > 0).max_by_key(|x| x.0).map(|x| x.1)
}

/// The filters readings are kept by.
#[derive(Clone, Debug, Default)]
pub struct Filters {
    /// "both", "on" (a face seen most of the reading) or "off".
    pub camera: String,
    /// Only readings in these kinds of shot; none: any.
    pub shots: Vec<String>,
    /// Only readings with this character in the shot (their name); "": anyone.
    pub who: String,
}

/// Each of `found` (search's) given "camera", "camera_why", "people" (the names of the
/// characters seen in most of it) and "kept" (whether the filters keep it). How many
/// could not be judged.
///
/// "camera" is whether who says the reading is seen saying it: true when the speaker is
/// a character whose face is seen in half of it or more, false when it is not, or when
/// no character at all is seen in half of it, whoever speaks. Who says it ("says", the
/// character's name, and "says_by"): the character the script gives the line to, where
/// the take is lined up with the script (`by`; "script"); else the transcript's speaker,
/// when named as a character is ("voice"). null, not known: the take was not read for
/// faces ("camera_why": "faces"), or a character is seen and neither says which
/// character speaks ("camera_why": "speaker"). An occasional face, or one marked Not a
/// character, is no one's. Returns how many could not be judged, and how many of those for want of
/// knowing who speaks.
pub fn filter(found: &mut [Value], f: &Filters, cast: &Cast, by: &Scripted, shots: &dyn Fn(&[String]) -> std::collections::BTreeMap<String, Shots>) -> (usize, usize) {
    let sizes: BTreeSet<&str> = f.shots.iter().map(String::as_str).filter(|s| characters::is_size(s)).collect();
    let counts: BTreeSet<&str> = f.shots.iter().map(String::as_str).filter(|s| characters::is_count(s)).collect();
    // A character since renamed or gone: no reading is theirs.
    let want: Option<i64> = if f.who.is_empty() { None } else { Some(cast.by_name(&f.who).unwrap_or(-1)) };
    let by_shot = !sizes.is_empty() || !counts.is_empty() || want.is_some();
    let medias: Vec<String> = found.iter().filter_map(|rd| rd["media"].as_str().map(str::to_owned)).collect::<BTreeSet<_>>().into_iter().collect();
    let got = if by_shot { shots(&medias) } else { Default::default() };
    let (mut unread, mut unsaid) = (0, 0);
    for rd in found.iter_mut() {
        let media = rd["media"].as_str().unwrap_or("").to_owned();
        let (t0, t1) = (rd["t0"].as_f64().unwrap_or(0.0), rd["t1"].as_f64().unwrap_or(0.0));
        let take = characters::load(&media);
        let v = characters::in_view(take.as_deref(), t0, t1);
        let all: Vec<(i64, f64)> = v["people"].as_object().into_iter().flatten().filter_map(|(p, s)| Some((p.parse().ok()?, s.as_f64()?))).filter(|x| !cast.hidden.contains(&x.0)).collect();
        let written = scripted(by, &media, rd["first"].as_u64().unwrap_or(0) as usize, rd["last"].as_u64().unwrap_or(0) as usize).unwrap_or("");
        let voice = rd["speaker"].as_str().unwrap_or("").to_owned();
        let (says, says_by) = match (cast.by_name(written), cast.by_name(&voice)) {
            (Some(p), _) => (Some(p), "script"),
            (None, Some(p)) => (Some(p), "voice"),
            (None, None) => (None, ""),
        };
        let (camera, why) = camera(take.as_deref(), t0, t1, says, cast);
        rd["says"] = json!(says.map(|p| cast.name(p)).unwrap_or_default());
        rd["says_by"] = json!(says_by);
        let mut shares: Vec<(i64, f64)> = all.into_iter().filter(|x| x.1 >= 0.3).collect();
        shares.sort_by(|a, b| b.1.total_cmp(&a.1));
        rd["camera"] = json!(camera);
        rd["camera_why"] = json!(why);
        rd["people"] = json!(shares.iter().map(|(p, _)| cast.name(*p)).collect::<Vec<_>>());
        rd["kept"] = json!(false);
        if f.camera == "on" || f.camera == "off" {
            match camera {
                None => {
                    unread += 1;
                    unsaid += (why == "speaker") as usize;
                    continue;
                }
                Some(on) if on != (f.camera == "on") => continue,
                _ => {}
            }
        }
        if by_shot {
            let Some(s) = got.get(&media).and_then(|sh| characters::in_take(sh, &cast.fixed[&media], t0, t1)) else {
                if !(f.camera == "on" || f.camera == "off") || camera.is_some() {
                    unread += 1;
                }
                continue;
            };
            if !shot_chosen(&sizes, &counts, s.size.as_deref(), s.count.as_str()) || want.is_some_and(|w| !s.people.contains(&w)) {
                continue;
            }
        }
        rd["kept"] = json!(true);
    }
    (unread, unsaid)
}

/// Whether a shot of `size` (none: no one is in it) and `count` is one of the kinds
/// chosen. Each kind chosen adds its shots: a shot is in when its size is chosen or its
/// count is, so every size chosen is every shot (one with no one in it too), 2-shot
/// alone only two-shots, and CU with 2-shot the close-ups and the two-shots. None
/// chosen: any.
fn shot_chosen(sizes: &BTreeSet<&str>, counts: &BTreeSet<&str>, size: Option<&str>, count: &str) -> bool {
    (sizes.is_empty() && counts.is_empty()) || sizes.len() == characters::SIZES.len() || size.is_some_and(|z| sizes.contains(z)) || counts.contains(count)
}

/// Whether who says a stretch of a take is seen saying it, and when that is not known,
/// why ("faces" or "speaker"): filter's "camera" and "camera_why". `says`: the character
/// who says it, when that is known.
pub fn camera(take: Option<&characters::Take>, t0: f64, t1: f64, says: Option<i64>, cast: &Cast) -> (Option<bool>, &'static str) {
    let Some(d) = take else { return (None, "faces") };
    match says {
        Some(p) => {
            let others: std::collections::BTreeSet<i64> = cast.names.keys().copied().filter(|x| *x != p).collect();
            (Some(characters::seen_share(d, t0, t1, &others) >= 0.5), "")
        }
        None if characters::seen_share(d, t0, t1, &cast.hidden) < 0.5 => (Some(false), ""),
        None => (None, "speaker"),
    }
}

/// A sound's loudness from its waveform, a column every `STEP` (the least and greatest
/// sample of each): (plain, the peak to peak; in dB, floored 45 dB under its loudest so
/// room tone is all one), each smoothed over 10 ms. None if there is nothing to hear.
pub fn loudness(min: &[f32], max: &[f32]) -> Option<(Vec<f64>, Vec<f64>)> {
    let pp: Vec<f64> = max.iter().zip(min).map(|(a, b)| (*a - *b) as f64).collect();
    if pp.len() < 4 || pp.iter().all(|v| *v == 0.0) {
        return None;
    }
    let db: Vec<f64> = pp.iter().map(|v| 20.0 * (v + 1e-4).log10()).collect();
    let floor = db.iter().copied().fold(f64::MIN, f64::max) - 45.0;
    let db: Vec<f64> = db.into_iter().map(|v| v.max(floor)).collect();
    let smooth = |xs: &[f64]| -> Vec<f64> { (0..xs.len()).map(|i| xs[i.saturating_sub(2)..(i + 3).min(xs.len())].iter().sum::<f64>() / 5.0).collect() };
    Some((smooth(&pp), smooth(&db)))
}

/// How well `a` matches `b` at each step along it (`b` the longer): correlations.
fn matches(a: &[f64], b: &[f64]) -> Vec<f64> {
    let n = a.len();
    let norm = |xs: &[f64]| -> Vec<f64> {
        let mean = xs.iter().sum::<f64>() / xs.len() as f64;
        let std = (xs.iter().map(|v| (v - mean) * (v - mean)).sum::<f64>() / xs.len() as f64).sqrt();
        let std = if std == 0.0 { 1.0 } else { std };
        xs.iter().map(|v| (v - mean) / std).collect()
    };
    let a = norm(a);
    (0..=b.len() - n).map(|s| a.iter().zip(norm(&b[s..s + n])).map(|(x, y)| x * y).sum::<f64>() / n as f64).collect()
}

/// (steps to move `b` later to line up with `a`, to a fraction of a step; how well it
/// matches, 0 to 1): `a` and `b` are loudness pairs, `b` `most` steps longer than `a`
/// either side; the plain and dB matches averaged. A move past `NEAR_FREE` costs, up to
/// `FAR_COST` at `most`.
pub fn best_lag(a: &(Vec<f64>, Vec<f64>), b: &(Vec<f64>, Vec<f64>), most: usize) -> (f64, f64) {
    if a.0.len() < 4 || b.0.len() < a.0.len() {
        return (0.0, 0.0);
    }
    let cs: Vec<f64> = matches(&a.0, &b.0).into_iter().zip(matches(&a.1, &b.1)).map(|(x, y)| (x + y) / 2.0).collect();
    let most = most as f64;
    let free = NEAR_FREE / SLIP_MOST * most;
    let score = |s: usize| cs[s] - FAR_COST * ((s as f64 - most).abs() - free).max(0.0) / (most - free).max(1.0);
    let mut i = 0;
    for s in 1..cs.len() {
        if score(s) > score(i) {
            i = s;
        }
    }
    let mut frac = 0.0;
    if 0 < i && i < cs.len() - 1 {
        let d = cs[i - 1] - 2.0 * cs[i] + cs[i + 1];
        if d != 0.0 {
            frac = (0.5 * (cs[i - 1] - cs[i + 1]) / d).clamp(-0.5, 0.5);
        }
    }
    (-(i as f64 + frac - most), cs[i])
}

/// (flicks to move a reading's sound later so it lines up with the cut's, how well it
/// matched 0 to 1) from the two loudnesses (the cut's, the reading's `SLIP_MOST` longer
/// either side); 0 and how well when there is no clear match: the words' place stands.
pub fn line_up(cut: Option<&(Vec<f64>, Vec<f64>)>, reading: Option<&(Vec<f64>, Vec<f64>)>) -> (i64, f64) {
    let (Some(a), Some(b)) = (cut, reading) else { return (0, 0.0) };
    let most = (SLIP_MOST * F as f64) as i64 / STEP;
    let (steps, how) = best_lag(a, b, most as usize);
    if how < SURE { (0, how) } else { ((steps * STEP as f64).round_ties_even() as i64, how) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn each_kind_of_shot_chosen_adds_its_shots() {
        let set = |ks: &[&'static str]| ks.iter().copied().collect::<BTreeSet<&str>>();
        let all = set(&["ecu", "cu", "mcu", "medium", "wide"]);
        // None chosen: any.
        assert!(shot_chosen(&set(&[]), &set(&[]), Some("cu"), "single") && shot_chosen(&set(&[]), &set(&[]), None, "none"));
        // Every size, with 2-shot or without: every shot, a single and an empty room too.
        assert!(shot_chosen(&all, &set(&["two"]), Some("mcu"), "single") && shot_chosen(&all, &set(&["two"]), None, "none") && shot_chosen(&all, &set(&[]), Some("wide"), "group"));
        // 2-shot alone: only two-shots.
        assert!(shot_chosen(&set(&[]), &set(&["two"]), Some("wide"), "two") && !shot_chosen(&set(&[]), &set(&["two"]), Some("cu"), "single"));
        // CU and 2-shot: the close-ups and the two-shots.
        let (cu, two) = (set(&["cu"]), set(&["two"]));
        assert!(shot_chosen(&cu, &two, Some("cu"), "single") && shot_chosen(&cu, &two, Some("wide"), "two") && !shot_chosen(&cu, &two, Some("wide"), "single") && !shot_chosen(&cu, &two, None, "none"));
    }

    fn toks(s: &str) -> Vec<String> {
        s.split_whitespace().map(str::to_owned).collect()
    }

    #[test]
    fn blocks_as_difflib() {
        // difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
        assert_eq!(matching_blocks(&toks("a b c d"), &toks("x a b y c d")), vec![(0, 1, 2), (2, 4, 2)]);
        assert_eq!(matching_blocks(&toks("a b c"), &toks("a b c")), vec![(0, 0, 3)]);
        assert_eq!(matching_blocks(&toks("a b a b"), &toks("b a b a")), vec![(0, 1, 3)]);
        assert!(matching_blocks(&toks("a b"), &toks("c d")).is_empty());
    }

    #[test]
    fn a_word_spelled_another_way_is_the_same_word() {
        for other in ["ketwood", "ketward", "catterwood", "cattwood", "katwood"] {
            assert!(alike("catwood", other), "{other}");
        }
        for (a, b) in [("ms", "miss"), ("7", "seven"), ("allendale", "alandale"), ("philip", "fillip"), ("jon", "john"), ("sara", "sarah"), ("clark", "clarke"), ("okay", "ok")] {
            assert!(alike(a, b) && alike(b, a), "{a} {b}");
        }
        for (a, b) in [("the", "they"), ("cat", "dog"), ("seven", "eleven"), ("lady", "allendale"), ("i", "a"), ("you", "your"), ("7", "17"), ("catwood", "allendale"), ("back", "be"), ("told", "tall"), ("cat", "cut"), ("her", "here"), ("to", "toe"), ("on", "one")] {
            assert!(!alike(a, b) && !alike(b, a), "{a} {b}");
        }
        // The line found as written in a take whose transcript spells the name its own way.
        let said = heard(&toks("ms catwood lady allendale"), &toks("and miss ketward lady allendale may i"));
        assert_eq!(said, toks("and ms catwood lady allendale may i"));
        let found = readings(&toks("ms catwood lady allendale"), &said, false);
        assert_eq!(found.len(), 1);
        assert!(found[0].as_written && (found[0].first, found[0].last) == (1, 4));
    }

    #[test]
    fn on_camera_is_the_speakers_face() {
        // Jane (1) and Tom (2) in a two-shot from 0 to 4 s; Tom alone from 4 to 8; a
        // grip (3, seen once in the project) alone from 8 to 12; no one after.
        let mut d = characters::Take { fps: 2.0, frames: 32, faces: Vec::new(), people: Vec::new() };
        for k in 0..24 {
            let t = k as f64 * 0.5;
            for p in if t < 4.0 { vec![1, 2] } else if t < 8.0 { vec![2] } else { vec![3] } {
                d.faces.push([t, 0.4, 0.3, 0.1, 0.2, 0.9, 0.0]);
                d.people.push(p);
            }
        }
        let people = json!({"people": [{"id": 1, "name": "Jane", "n": 400, "media": ["a#1", "a#2"]}, {"id": 2, "name": "Tom", "n": 300, "media": ["a#1", "a#2"]},
                                       {"id": 3, "name": "Person 3", "n": 8, "media": ["a#1"]}]});
        let cast = Cast::of(&people);
        assert!(cast.hidden.contains(&3), "seen 8 times against 400: an occasional face");
        let jane = cast.by_name("jane ");
        assert_eq!(jane, Some(1), "a name is its character's whatever its capitals");
        assert_eq!(camera(Some(&d), 0.0, 3.5, jane, &cast), (Some(true), ""), "Jane says it in the two-shot");
        assert_eq!(camera(Some(&d), 4.0, 7.5, jane, &cast), (Some(false), ""), "Jane says it while only Tom is seen: off camera, though a face is there");
        assert_eq!(camera(Some(&d), 0.0, 3.5, cast.by_name("Speaker 2"), &cast), (None, "speaker"), "characters are seen and the speaker is not named: not known");
        assert_eq!(camera(Some(&d), 8.0, 11.5, None, &cast), (Some(false), ""), "only an occasional face is seen: off camera, whoever speaks");
        assert_eq!(camera(Some(&d), 13.0, 15.0, None, &cast), (Some(false), ""), "no one is seen: off camera");
        assert_eq!(camera(None, 0.0, 3.5, jane, &cast), (None, "faces"), "the take was not read for faces");
        // The script says who speaks, in a take lined up with it: words 4 to 9 are JANE's, 10 to 14 TOM's.
        let by = Scripted::from([("a#1".to_string(), vec![(4, 9, "JANE".to_string()), (10, 14, "TOM".to_string())])]);
        assert_eq!(scripted(&by, "a#1", 5, 9), Some("JANE"));
        assert_eq!(scripted(&by, "a#1", 8, 14), Some("TOM"), "who says most of it");
        assert_eq!((scripted(&by, "a#1", 0, 3), scripted(&by, "a#2", 5, 9)), (None, None), "not lined up there");
        assert_eq!(cast.by_name(scripted(&by, "a#1", 5, 9).unwrap()), Some(1), "JANE in the script is the face named Jane");
    }

    #[test]
    fn readings_found() {
        let want = toks("i never said that to her");
        let said = toks("well i never said that to her and i never ever said it to her you know i never said that to her");
        let got = readings(&want, &said, true);
        assert_eq!(got.iter().map(|r| (r.first, r.last, r.as_written)).collect::<Vec<_>>(), vec![(1, 6, true), (17, 22, true), (8, 14, false)]);
        assert_eq!((got[2].exact, got[2].extra), (5, 2));
        assert_eq!(readings(&want, &said, false).len(), 2);
        assert!(readings(&want, &toks("nothing like it"), true).is_empty());
        let line = toks("i told you i'd be back before dark");
        let take = toks("scene thirty six take two action i told you i'd be back before dark sorry from the top i told you i'd be back before it got dark cut");
        let got = readings(&line, &take, true);
        assert_eq!(got.iter().map(|r| (r.first, r.as_written, r.extra)).collect::<Vec<_>>(), vec![(6, true, 0), (18, false, 2)]);
        assert_eq!(readings(&line, &take, false).len(), 1);
    }

    #[test]
    fn sound_lined_up() {
        // A line's loudness: bursts of words. The reading is the same sound 40 steps late.
        let line = |n: usize, shift: i64| -> (Vec<f32>, Vec<f32>) {
            let max: Vec<f32> = (0..n as i64).map(|k| k - shift).map(|k| if k < 0 { 0.001 } else { [0.5, 0.05, 0.3, 0.02, 0.7, 0.1, 0.4][(k / 37 % 7) as usize] * (1.0 + 0.3 * ((k as f32) * 0.21).sin()) }).collect();
            (max.iter().map(|v| -v).collect(), max)
        };
        let most = (SLIP_MOST * F as f64) as i64 / STEP;
        let a = line(600, 0);
        let b = line(600 + 2 * most as usize, most + 40);
        let (a, b) = (loudness(&a.0, &a.1).unwrap(), loudness(&b.0, &b.1).unwrap());
        let (slip, how) = line_up(Some(&a), Some(&b));
        assert!(how > 0.9 && (slip + 40 * STEP).abs() <= STEP, "moved 40 steps earlier, surely ({slip}, {how})");
        assert_eq!(line_up(None, Some(&b)), (0, 0.0));
        assert!(loudness(&[0.0; 8], &[0.0; 8]).is_none());
    }
}
