//! Takes lined up against the script (LineUpTakes): a take's words matched to a scene's
//! dialogue, line by line, the take split into passes where it goes back over the page
//! (a restart, a line done again).
//!
//! `lines` are the scene's lines (script.rs's); only dialogue is matched. The words are
//! the take's, as GetWords gives them, in order, a word taken out of the transcript left
//! out; each word's `index` is its row there. Each pass:
//!
//!     {"n": 1, "start": flicks, "end": flicks (the clip's time, its first word's start to
//!      its last's end), "first": the first word's row, "last": the last's,
//!      "lines": {line number: {"status", "said", "start", "end", "first", "last"}},
//!      "covers": [first line number, last line number],
//!      "ad_libs": [{"after": the line it follows, "said", "start", "end", "first", "last"}]}
//!
//! A line's status in a pass: "as written" (every word said, nothing more), "different"
//! (said with words changed, added or left out), "skipped" (in the pass's stretch of the
//! page but not said) or "stopped" (the pass ended part way through it). Lines outside a
//! pass's stretch aren't in it. "said" is what the take says for the line; start and end
//! where (flicks), first and last the words (their rows). A line said has its words
//! counted too: "written" (the script's), "exact" (said as written), "score" (exact over
//! written plus added: 1.0 as written), "diffs", what differs, in order: {"kind":
//! "left out" | "changed" | "added", "script": the script's words, "said": the take's},
//! and "marks": {"left out": [k], "changed": [k]}, the printed words (k-th of the line's)
//! to mark on the page.
//!
//! `regrade` shows a "different" line as "nearly" (as written) when its score is at
//! least the Nearly setting (the preference "page.nearly", a percent, 80 unless set); it
//! changes nothing kept, so the setting can change at any time with nothing lined up
//! again.
//!
//! How: one table over the take's words and the dialogue's words (the scene's lines run
//! together), the cheapest way through: a word said as written costs nothing, a word near
//! enough (a slip, a plural) a little, a word changed more, a word added or left out 1;
//! going back to any earlier place (or on to a later one) starts a new pass, at a cost,
//! so a restart of a few words is worth it and one stray word is not. Outside the passes
//! (before the first, between, after the last) words cost little: the slate, "action",
//! "sorry, from the top", talk after "cut".

use std::collections::{BTreeMap, BTreeSet, HashMap};

use serde_json::{Map, Value, json};

// What each step through the table costs: a word said as written counts for the pass it
// is in (so a false start of a few words is worth a pass of its own), a slip a little
// less, a changed word, an added one or one left out against it. A word added (an ad
// lib) costs little, so a pass goes on through an ad lib; only going back on the page (a
// reset) starts a new one.
const SAME: f64 = -1.0;
const NEAR: f64 = -0.5;
const CHANGED: f64 = 1.0;
const ADDED: f64 = 0.4;
const LEFT_OUT: f64 = 1.0;
/// Going back on the page (a restart, a line again): a new pass.
const NEW_PASS: f64 = 2.5;
/// On ahead past lines not said, the pass going on.
const SKIP_AHEAD: f64 = 2.0;
/// A word outside every pass: the slate, "action", "sorry, from the top", after "cut".
const LOOSE: f64 = 0.3;
/// A pass says at least this many of the page's words.
const MIN_WORDS: usize = 3;
/// What `align` gives: kept line-ups made by another are made again.
pub const VERSION: u32 = 3;
/// A line said differently with at least this share of its words as written: "nearly".
pub const NEARLY: f64 = 0.8;
/// Words added in a row, this many or more: an ad lib of its own, not part of a line.
const AD_LIB: usize = 3;
const INF: f64 = 1e18;

/// A take's word, said (not taken out).
#[derive(Clone, Debug)]
pub struct Said {
    pub text: String,
    pub start: i64,
    pub end: i64,
    /// Its row among the take's words (GetWords').
    pub index: usize,
}

/// A word as compared: lower case, letters, digits and apostrophes only.
pub fn token(text: &str) -> String {
    let t: String = text.to_lowercase().replace('’', "'").chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '\'').collect();
    t.trim_matches('\'').to_string()
}

pub fn tokens(text: &str) -> Vec<String> {
    text.split_whitespace().map(token).filter(|t| !t.is_empty()).collect()
}

/// How much of two words is the same, 0 to 1: twice the letters in the blocks they
/// share (the longest first, then those either side of it) over the letters of both.
fn alike(a: &[u8], b: &[u8]) -> f64 {
    fn shared(a: &[u8], b: &[u8]) -> usize {
        // The longest block in both: of those as long, the earliest in `a`, then in `b`.
        let (mut at_a, mut at_b, mut size) = (0, 0, 0);
        let mut runs = vec![0usize; b.len() + 1];
        for (i, x) in a.iter().enumerate() {
            let mut next = vec![0usize; b.len() + 1];
            for (j, y) in b.iter().enumerate() {
                if x == y {
                    let k = runs[j] + 1;
                    next[j + 1] = k;
                    if k > size {
                        (at_a, at_b, size) = (i + 1 - k, j + 1 - k, k);
                    }
                }
            }
            runs = next;
        }
        if size == 0 {
            return 0;
        }
        size + shared(&a[..at_a], &b[..at_b]) + shared(&a[at_a + size..], &b[at_b + size..])
    }
    if a.is_empty() && b.is_empty() {
        return 1.0;
    }
    2.0 * shared(a, b) as f64 / (a.len() + b.len()) as f64
}

fn cost(a: &str, b: &str) -> f64 {
    if a == b {
        SAME
    } else if a.len() > 3 && b.len() > 3 && alike(a.as_bytes(), b.as_bytes()) >= 0.8 {
        NEAR
    } else {
        CHANGED
    }
}

/// A word of the page's dialogue: as compared, its line and its place in the line.
struct Written {
    token: String,
    line: usize,
    k: usize,
}

fn kind_of(line: &Value) -> &str {
    line["kind"].as_str().unwrap_or("")
}

fn text_of(line: &Value) -> &str {
    line["text"].as_str().unwrap_or("")
}

/// The dialogue's words run together.
fn script_words(lines: &[Value]) -> Vec<Written> {
    let mut out = Vec::new();
    for (n, line) in lines.iter().enumerate() {
        if kind_of(line) == "dialogue" {
            out.extend(tokens(text_of(line)).into_iter().enumerate().map(|(k, token)| Written { token, line: n, k }));
        }
    }
    out
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Kind {
    Word,
    Added,
    LeftOut,
}

/// A step through the table: the take's word and the page's it deals with.
type Step = (Kind, Option<usize>, Option<usize>);

/// A take's passes over a scene (see the module), numbered from 1: none if it says none
/// of it.
pub fn align(lines: &[Value], words: &[Said]) -> Vec<Value> {
    let script = script_words(lines);
    let said: Vec<(String, &Said)> = words.iter().map(|w| (token(&w.text), w)).filter(|(t, _)| !t.is_empty()).collect();
    if script.is_empty() || said.is_empty() {
        return Vec::new();
    }
    let (m, n) = (said.len(), script.len());
    // Each take word's costs against every page word, worked out once for each different
    // word: the same word, near (a slip), or changed.
    let mut kinds: Vec<&str> = script.iter().map(|w| w.token.as_str()).collect::<BTreeSet<_>>().into_iter().collect();
    kinds.sort();
    let kid: HashMap<&str, usize> = kinds.iter().enumerate().map(|(k, t)| (*t, k)).collect();
    let page_ids: Vec<usize> = script.iter().map(|w| kid[w.token.as_str()]).collect();
    let mut rows: HashMap<&str, Vec<f64>> = HashMap::new();
    // Columns: 0 before any pass, 1..n the page's words (the last one reached), n + 1
    // between passes (or after the last). d[i][c]: the cheapest way to have dealt with
    // the take's first i words ending in column c.
    let (b, a) = (0, n + 1);
    let wide = n + 2;
    let mut d = vec![INF; (m + 1) * wide];
    d[b] = 0.0;
    // moves: 1 next page word (said or changed), 2 a word added, 10 page words left out
    // (back: where the run began), 3 on ahead past lines not said (back: the page word
    // before), 4 a new pass going back (back: the page word it went back from), 5 still
    // before, 6 the first pass begins, 7 still between, 8 a pass ends (back: its last
    // page word), 9 a new pass after talk between
    let mut moves = vec![0u8; (m + 1) * wide];
    let mut back = vec![0u32; (m + 1) * wide];
    // Beginning part way into a line costs the words of it passed over, as left out.
    let into: Vec<f64> = script.iter().map(|w| w.k as f64 * LEFT_OUT).collect();
    let mut cand = vec![INF; n];
    let mut mv = vec![0u8; n];
    let mut bk = vec![0u32; n];
    for i in 1..=m {
        let t = said[i - 1].0.as_str();
        let per_kind = rows.entry(t).or_insert_with(|| kinds.iter().map(|u| if u.len().abs_diff(t.len()) <= 3 { cost(t, u) } else { CHANGED }).collect());
        let sub = |j: usize| per_kind[page_ids[j]];
        let (before, now) = d.split_at_mut(i * wide);
        let prev = &before[(i - 1) * wide..];
        let page_prev = &prev[1..a];
        cand.fill(INF);
        mv.fill(0);
        bk.fill(0);
        let mut take = |j: usize, value: f64, code: u8, at: usize| {
            if value < cand[j] {
                cand[j] = value;
                mv[j] = code;
                bk[j] = at as u32;
            }
        };
        // The best page word before each, and the last place it is found.
        let (mut low, mut low_at) = (INF, 0);
        for j in 0..n {
            take(j, if j == 0 { INF } else { page_prev[j - 1] } + sub(j), 1, 0);
            take(j, page_prev[j] + ADDED, 2, 0);
            take(j, prev[b] + sub(j) + into[j], 6, 0);
            // On ahead in the same pass, past lines not said: from the best page word before.
            take(j, if j == 0 { INF } else { low } + SKIP_AHEAD + sub(j) + into[j], 3, if j == 0 { 0 } else { low_at + 1 });
            if page_prev[j] <= low {
                (low, low_at) = (page_prev[j], j);
            }
        }
        // Back to this word or before it: a new pass (a restart, a line again), from the
        // best page word at or after it, the first place that is found.
        let (mut low, mut low_at) = (INF, n - 1);
        for j in (0..n).rev() {
            if page_prev[j] <= low {
                (low, low_at) = (page_prev[j], j);
            }
            take(j, low + NEW_PASS + sub(j) + into[j], 4, low_at + 1);
            take(j, prev[a] + NEW_PASS + sub(j) + into[j], 9, 0);
        }
        // Page words left out, a run of them each LEFT_OUT: cand[k] + (j - k) * LEFT_OUT.
        let (mut run, mut arg) = (INF, 0);
        for j in 0..n {
            let shifted = cand[j] - j as f64 * LEFT_OUT;
            if shifted <= run {
                (run, arg) = (shifted, j);
            }
            let left = run + j as f64 * LEFT_OUT;
            let at = i * wide + 1 + j;
            if arg != j && left < cand[j] {
                (now[1 + j], moves[at], back[at]) = (left, 10, arg as u32 + 1);
            } else {
                (now[1 + j], moves[at], back[at]) = (cand[j], mv[j], bk[j]);
            }
        }
        now[b] = prev[b] + LOOSE;
        moves[i * wide + b] = 5;
        let end_from = first_least(page_prev);
        if prev[a] <= page_prev[end_from] {
            now[a] = prev[a] + LOOSE;
            moves[i * wide + a] = 7;
        } else {
            now[a] = page_prev[end_from] + LOOSE;
            moves[i * wide + a] = 8;
            back[i * wide + a] = end_from as u32 + 1;
        }
    }
    // Back through the table: None between passes.
    let mut steps: Vec<Option<Step>> = Vec::new();
    let (mut i, mut c) = (m, first_least(&d[m * wide..]));
    while i > 0 {
        let at = i * wide + c;
        let from = back[at] as usize;
        let word = Some((Kind::Word, Some(i - 1), c.checked_sub(1)));
        match moves[at] {
            7 => i -= 1,
            8 => {
                steps.push(None);
                (i, c) = (i - 1, from);
            }
            1 => {
                steps.push(word);
                (i, c) = (i - 1, c - 1);
            }
            2 => {
                steps.push(Some((Kind::Added, Some(i - 1), None)));
                i -= 1;
            }
            10 => {
                steps.extend((from + 1..=c).rev().map(|jj| Some((Kind::LeftOut, None, Some(jj - 1)))));
                c = from;
            }
            3 => {
                steps.push(word);
                steps.extend((from + 1..c).rev().map(|jj| Some((Kind::LeftOut, None, Some(jj - 1)))));
                (i, c) = (i - 1, from);
            }
            4 => {
                steps.push(word);
                steps.push(None);
                (i, c) = (i - 1, from);
            }
            6 => {
                steps.push(word);
                break;
            }
            9 => {
                steps.push(word);
                steps.push(None);
                (i, c) = (i - 1, a);
            }
            _ => break,
        }
    }
    steps.reverse();
    let mut passes = Vec::new();
    for group in steps.split(|s| s.is_none()) {
        let group: Vec<Step> = group.iter().flatten().copied().collect();
        if group.is_empty() {
            continue;
        }
        if let Some(mut p) = make_pass(&group, &said, &script, lines) {
            p["n"] = json!(passes.len() + 1);
            passes.push(p);
        }
    }
    passes
}

/// Where the least of `xs` is, the first of those as low.
fn first_least(xs: &[f64]) -> usize {
    let mut at = 0;
    for (k, x) in xs.iter().enumerate() {
        if *x < xs[at] {
            at = k;
        }
    }
    at
}

fn said_text(ws: &[&Said]) -> String {
    ws.iter().map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ").trim().to_string()
}

/// A pass from its steps through the table (see align), or None if it says nothing of
/// the page.
fn make_pass(steps: &[Step], said: &[(String, &Said)], script: &[Written], lines: &[Value]) -> Option<Value> {
    let same = |s: &Step| matches!(s, (Kind::Word, Some(i), Some(j)) if said[*i].0 == script[*j].token);
    let matched = steps.iter().filter(|s| matches!(s, (Kind::Word, Some(i), Some(j)) if cost(&said[*i].0, &script[*j].token) < 0.0)).count();
    let spoken = steps.iter().filter(|s| s.1.is_some()).count();
    // At least MIN_WORDS of the page's words said as written one after another: common
    // words matched here and there ("the ... on the") are no pass.
    let (mut run, mut best) = (0, 0);
    let mut prev_j: Option<usize> = None;
    for s in steps {
        run = match (same(s), prev_j, s.2) {
            (true, None, _) => run + 1,
            (true, Some(p), Some(j)) if j == p + 1 => run + 1,
            (true, _, _) => 1,
            _ => 0,
        };
        prev_j = if s.0 == Kind::Word { s.2 } else { None };
        best = best.max(run);
    }
    if best < MIN_WORDS || (matched as f64) < 0.3 * spoken as f64 {
        return None; // words that happen to be in the script, here and there: no pass
    }
    let ws: Vec<&Said> = steps.iter().filter_map(|s| s.1).map(|i| said[i].1).collect();
    let page: Vec<usize> = steps.iter().filter_map(|s| s.2).collect();
    let end_page = *page.iter().max()?;
    let (first_line, last_line) = (script[*page.iter().min()?].line, script[end_page].line);
    // Runs of AD_LIB or more added words: ad libs, each after the line last reached.
    let mut adlib = BTreeSet::new();
    let mut k = 0;
    while k < steps.len() {
        if steps[k].0 == Kind::Added {
            let e = (k..steps.len()).find(|e| steps[*e].0 != Kind::Added).unwrap_or(steps.len());
            if e - k >= AD_LIB {
                adlib.extend(k..e);
            }
            k = e;
        } else {
            k += 1;
        }
    }
    // Each line of its stretch: what was said for it, and how.
    let mut ad_libs: Vec<(i64, Vec<&Said>)> = Vec::new();
    let mut per: BTreeMap<usize, Vec<Step>> = BTreeMap::new();
    let mut reached: Option<usize> = None;
    for (k, s) in steps.iter().enumerate() {
        if let Some(j) = s.2 {
            reached = Some(script[j].line);
        }
        if adlib.contains(&k) {
            if k == 0 || !adlib.contains(&(k - 1)) || ad_libs.is_empty() {
                ad_libs.push((reached.map_or(first_line as i64 - 1, |l| l as i64), Vec::new()));
            }
            if let (Some(lib), Some(i)) = (ad_libs.last_mut(), s.1) {
                lib.1.push(said[i].1);
            }
            continue;
        }
        per.entry(reached.unwrap_or(first_line)).or_default().push(*s);
    }
    let span = |ws: &[&Said]| json!({"start": ws[0].start, "end": ws[ws.len() - 1].end, "first": ws[0].index, "last": ws[ws.len() - 1].index});
    let merge = |into: &mut Value, from: Value| {
        if let (Some(a), Value::Object(b)) = (into.as_object_mut(), from) {
            a.extend(b);
        }
    };
    let mut out = Map::new();
    let none = Vec::new();
    for ln in first_line..=last_line {
        if kind_of(&lines[ln]) != "dialogue" {
            continue;
        }
        let st = per.get(&ln).unwrap_or(&none);
        let got: Vec<&Said> = st.iter().filter_map(|s| s.1).map(|i| said[i].1).collect();
        let written = script.iter().filter(|w| w.line == ln).count();
        let hit = st.iter().filter(|s| s.0 == Kind::Word).count();
        let exact = st.iter().all(same) && hit == written;
        let status = if hit == 0 {
            "skipped"
        } else if exact {
            "as written"
        } else if ln == last_line && script[end_page].k + 1 < written {
            "stopped"
        } else {
            "different"
        };
        let mut row = json!({"status": status, "said": said_text(&got)});
        if hit > 0 {
            merge(&mut row, word_counts(st, said, script, text_of(&lines[ln]))); // (ad libs are not among its steps)
        }
        if !got.is_empty() {
            merge(&mut row, span(&got));
        }
        out.insert(ln.to_string(), row);
    }
    let libs: Vec<Value> = ad_libs
        .iter()
        .filter(|(_, ws)| !ws.is_empty())
        .map(|(after, ws)| {
            let mut v = json!({"after": after, "said": ws.iter().map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ")});
            merge(&mut v, span(ws));
            v
        })
        .collect();
    let mut p = json!({"lines": out, "covers": [first_line, last_line], "ad_libs": libs});
    merge(&mut p, span(&ws));
    Some(p)
}

/// A line's words as printed (punctuation kept), those align counts.
pub fn script_words_of(text: &str) -> Vec<&str> {
    text.split_whitespace().filter(|w| !token(w).is_empty()).collect()
}

/// A line's words counted from its steps (see make_pass): written, exact, score, diffs
/// and marks.
fn word_counts(st: &[Step], said: &[(String, &Said)], script: &[Written], text: &str) -> Value {
    let printed = script_words_of(text);
    let written = printed.len();
    let (mut exact, mut added) = (0usize, 0usize);
    // What differs, runs of one kind together; None ends a run: the next difference is apart.
    let mut diffs: Vec<Option<(&str, String, String)>> = Vec::new();
    let (mut left_out, mut changed) = (Vec::new(), Vec::new());
    fn add<'a>(diffs: &mut Vec<Option<(&'a str, String, String)>>, kind: &'a str, script: &str, said: &str) {
        match diffs.last_mut() {
            Some(Some(d)) if d.0 == kind => {
                d.1 = format!("{} {script}", d.1).trim().to_string();
                d.2 = format!("{} {said}", d.2).trim().to_string();
            }
            _ => diffs.push(Some((kind, script.to_string(), said.to_string()))),
        }
    }
    for (kind, i, j) in st {
        let sw = j.map(|j| script[j].k).and_then(|k| printed.get(k)).copied().unwrap_or("");
        let tw = i.map_or("", |i| said[i].1.text.as_str());
        match (kind, i, j) {
            (Kind::Word, Some(i), Some(j)) if said[*i].0 == script[*j].token => {
                exact += 1;
                if !diffs.is_empty() {
                    diffs.push(None);
                }
            }
            (Kind::Word, _, Some(j)) => {
                add(&mut diffs, "changed", sw, tw);
                changed.push(script[*j].k);
            }
            (Kind::LeftOut, _, Some(j)) => {
                add(&mut diffs, "left out", sw, "");
                left_out.push(script[*j].k);
            }
            (Kind::Added, _, _) => {
                added += 1;
                add(&mut diffs, "added", "", tw);
            }
            _ => {}
        }
    }
    let diffs: Vec<Value> = diffs.into_iter().flatten().map(|(kind, script, said)| json!({"kind": kind, "script": script, "said": said})).collect();
    let score = exact as f64 / (written + added).max(1) as f64;
    json!({"written": written, "exact": exact, "score": (score * 1000.0).round() / 1000.0, "diffs": diffs, "marks": {"left out": left_out, "changed": changed}})
}

/// Each line of `passes` shown "nearly" if said differently with a score of at least
/// `nearly`, else as lined up (its "base"); each pass said in a few words ("summary").
pub fn regrade(passes: &mut [Value], nearly: f64, lines: &[Value]) {
    for p in passes.iter_mut() {
        for r in p["lines"].as_object_mut().into_iter().flat_map(|m| m.values_mut()) {
            let base = r.get("base").and_then(|b| b.as_str()).or(r["status"].as_str()).unwrap_or("").to_string();
            let nearly_so = base == "different" && r["score"].as_f64().unwrap_or(0.0) >= nearly;
            r["status"] = json!(if nearly_so { "nearly" } else { base.as_str() });
            r["base"] = json!(base);
        }
        p["summary"] = json!(summary(p, lines));
    }
}

fn rank(status: &str) -> Option<usize> {
    ["as written", "nearly", "different", "stopped"].iter().position(|s| *s == status)
}

/// For each line said, the number of the pass that says it best (as written over nearly
/// over different over stopped; of those as good, the latest): {line: n}.
pub fn best_readings(passes: &[Value]) -> Value {
    let mut best: BTreeMap<String, (usize, u64)> = BTreeMap::new();
    for p in passes {
        let n = p["n"].as_u64().unwrap_or(0);
        for (ln, r) in p["lines"].as_object().into_iter().flatten() {
            let Some(rank) = r["status"].as_str().and_then(rank) else { continue };
            let now = best.entry(ln.clone()).or_insert((rank, n));
            if rank < now.0 || (rank == now.0 && n > now.1) {
                *now = (rank, n);
            }
        }
    }
    Value::Object(best.into_iter().map(|(ln, (_, n))| (ln, json!(n))).collect())
}

/// A pass in a few words: "lines 3–9, 2 different, 1 skipped".
pub fn summary(p: &Value, lines: &[Value]) -> String {
    let said: Vec<usize> = p["lines"].as_object().into_iter().flat_map(|m| m.keys()).filter_map(|k| k.parse().ok()).collect();
    let cover = |k: usize| p["covers"][k].as_u64().unwrap_or(0) as usize;
    let first = said.iter().copied().min().unwrap_or_else(|| cover(0));
    let last = said.iter().copied().max().unwrap_or_else(|| cover(1));
    let mut count: BTreeMap<&str, usize> = BTreeMap::new();
    for r in p["lines"].as_object().into_iter().flat_map(|m| m.values()) {
        *count.entry(r["status"].as_str().unwrap_or("")).or_default() += 1;
    }
    let dialogue: Vec<usize> = (0..lines.len()).filter(|n| kind_of(&lines[*n]) == "dialogue").collect();
    let num = |ln: usize| dialogue.iter().position(|d| *d == ln).unwrap_or(ln) + 1;
    let mut parts = vec![if first == last { format!("line {}", num(first)) } else { format!("lines {}–{}", num(first), num(last)) }];
    for k in ["nearly", "different", "skipped", "stopped"] {
        if let Some(n) = count.get(k) {
            parts.push(format!("{n} {k}"));
        }
    }
    let libs = p["ad_libs"].as_array().map_or(0, Vec::len);
    if libs > 0 {
        parts.push(format!("{libs} ad lib{}", if libs == 1 { "" } else { "s" }));
    }
    parts.join(", ")
}

/// What a line stands for of a take's time where nothing says how long it took: its
/// words, for action, dialogue and a parenthetical; a heading, a character's name, a
/// transition and a note written in the margin take none.
fn weight(line: &Value) -> f64 {
    match kind_of(line) {
        "action" | "dialogue" | "parenthetical" => script_words_of(text_of(line)).len().max(1) as f64,
        _ => 0.0,
    }
}

/// The lines a pass says, in the page's order: (line, start, end), flicks.
fn said_lines(p: &Value) -> Vec<(usize, i64, i64)> {
    let mut out: Vec<(usize, i64, i64)> = p["lines"].as_object().into_iter().flatten().filter_map(|(ln, r)| Some((ln.parse().ok()?, r["start"].as_i64()?, r["end"].as_i64()?))).collect();
    out.sort();
    out
}

/// Where in a take a place on the page comes to (ShowTakePlace). `place` is a line's
/// number plus how far down that line (12.5: half way down line 12); `pass` the pass to
/// go by, or None for the one that says the lines nearest either side of the place (of
/// those as near, the last). A line the pass says is where the pass says it. Between two
/// lines it says, the place is as far from the end of the one to the start of the other
/// as it is through the words written between them (`weight`, a heading, a character's
/// name and a transition counting as a word there). Before the first line it says, or after its last, it is reckoned at the pace the pass says its
/// lines, no further than the pass before or after it, or the take's ends (`length`,
/// flicks, when known). {"pass", "at" (flicks), "after": the line said before the place or null,
/// "before": the line said after it or null, "said": whether the place's own line is
/// said}; None when no pass (or not `pass`) says a line.
pub fn place_in_take(lines: &[Value], passes: &[Value], pass: Option<u64>, place: f64, length: Option<i64>) -> Option<Value> {
    if lines.is_empty() {
        return None;
    }
    let place = if place.is_finite() { place.clamp(0.0, lines.len() as f64) } else { 0.0 };
    let k = (place.floor() as usize).min(lines.len() - 1);
    let within = (place - k as f64).clamp(0.0, 1.0);
    // Each pass's lines said either side of the place, and how near they are to it.
    let sides = |said: &[(usize, i64, i64)]| {
        let on = said.iter().find(|s| s.0 == k).copied();
        let before = said.iter().rev().find(|s| s.0 < k).copied();
        let after = said.iter().find(|s| s.0 > k).copied();
        let near = match (on, before, after) {
            (Some(_), _, _) => (0, 0),
            (None, Some(b), Some(a)) => (1, a.0 - b.0),
            (None, Some(b), None) => (2, k - b.0),
            (None, None, Some(a)) => (2, a.0 - k),
            (None, None, None) => (3, 0),
        };
        (on, before, after, near)
    };
    let number = |p: &Value| p["n"].as_u64().unwrap_or(0);
    let mine = passes
        .iter()
        .filter(|p| pass.is_none_or(|n| number(p) == n))
        .map(|p| (p, said_lines(p)))
        .filter(|(_, said)| !said.is_empty())
        .min_by_key(|(p, said)| (sides(said).3, std::cmp::Reverse(number(p))))?;
    let (p, said) = mine;
    let n = number(p);
    let (on, before, after, _) = sides(&said);
    let written = |from: usize, to: usize| -> f64 { (from..to).map(|ln| weight(&lines[ln])).sum() }; // lines from..to
    let own = weight(&lines[k]);
    let at = match (on, before, after) {
        (Some((_, start, end)), _, _) => start + ((end - start) as f64 * within) as i64,
        (None, Some(b), Some(a)) => {
            // Here a heading, a name or a transition counts as a word, so the pause before
            // a speech runs on down to it; a note in the margin takes none.
            let gap = |ln: usize| match kind_of(&lines[ln]) {
                "heading" | "character" | "transition" => 1.0,
                _ => weight(&lines[ln]),
            };
            let (gone, all) = ((b.0 + 1..k).map(gap).sum::<f64>() + gap(k) * within, (b.0 + 1..a.0).map(gap).sum::<f64>());
            let share = if all > 0.0 { (gone / all).clamp(0.0, 1.0) } else { 1.0 };
            b.2 + ((a.1 - b.2).max(0) as f64 * share) as i64
        }
        (None, b, a) => {
            // No line said on one side: at the pace the pass says its lines.
            let spoken: i64 = said.iter().map(|s| (s.2 - s.1).max(0)).sum();
            let words: f64 = said.iter().map(|s| weight(&lines[s.0]).max(1.0)).sum();
            let pace = spoken as f64 / words;
            match (b, a) {
                (Some(b), _) => {
                    let next = passes.iter().filter(|q| number(q) > n).min_by_key(|q| number(q)).and_then(|q| q["start"].as_i64());
                    let end = next.or(length).unwrap_or(i64::MAX).max(b.2);
                    (b.2 + ((written(b.0 + 1, k) + own * within) * pace) as i64).min(end)
                }
                (None, Some(a)) => {
                    let last = passes.iter().filter(|q| number(q) < n).max_by_key(|q| number(q)).and_then(|q| q["end"].as_i64());
                    let start = last.unwrap_or(0).min(a.1);
                    (a.1 - ((own * (1.0 - within) + written(k + 1, a.0)) * pace) as i64).max(start)
                }
                (None, None) => return None,
            }
        }
    };
    let line = |s: Option<(usize, i64, i64)>| s.map(|s| s.0);
    Some(json!({"pass": n, "at": at.max(0), "after": line(on.or(before)), "before": line(on.or(after)), "said": on.is_some()}))
}

/// The pages a take says a speech on: those of the dialogue lines one of its passes
/// says (in any way but skipped), each once, in the lines' order.
pub fn pages_said(lines: &[Value], passes: &[Value]) -> Vec<Value> {
    let said: BTreeSet<usize> = passes.iter().flat_map(|p| p["lines"].as_object().into_iter().flatten()).filter(|(_, r)| r["status"] != "skipped").filter_map(|(ln, _)| ln.parse().ok()).collect();
    let mut out: Vec<Value> = Vec::new();
    for ln in said {
        if let Some(page) = lines.get(ln).map(|l| &l["page"]).filter(|p| !p.is_null() && !out.contains(p)) {
            out.push(page.clone());
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const F: i64 = 705_600_000;
    const WHOLE: &str = "You said you'd be home by nine. The traffic on the bridge was terrible tonight. It is always the bridge with you. Then come with me next time and see.";

    fn scene() -> Vec<Value> {
        vec![
            json!({"kind": "heading", "text": "INT. KITCHEN - NIGHT"}),
            json!({"kind": "action", "text": "Rain on the window."}),
            json!({"kind": "character", "text": "JANE"}),
            json!({"kind": "dialogue", "who": "JANE", "text": "You said you'd be home by nine."}), // 3
            json!({"kind": "character", "text": "TOM"}),
            json!({"kind": "dialogue", "who": "TOM", "text": "The traffic on the bridge was terrible tonight."}), // 5
            json!({"kind": "character", "text": "JANE"}),
            json!({"kind": "dialogue", "who": "JANE", "text": "It is always the bridge with you."}), // 7
            json!({"kind": "character", "text": "TOM"}),
            json!({"kind": "dialogue", "who": "TOM", "text": "Then come with me next time and see."}), // 9
        ]
    }

    /// Words as GetWords gives them, a third of a second each, those `removed` left out.
    fn take(text: &str, removed: &[usize]) -> Vec<Said> {
        text.split_whitespace()
            .enumerate()
            .filter(|(k, _)| !removed.contains(k))
            .map(|(k, w)| Said { text: w.to_string(), index: k, start: k as i64 * F / 3, end: (k as i64 + 1) * F / 3 })
            .collect()
    }

    fn statuses(p: &Value) -> Vec<(usize, String)> {
        let mut out: Vec<(usize, String)> = p["lines"].as_object().unwrap().iter().map(|(k, r)| (k.parse().unwrap(), r["status"].as_str().unwrap().to_string())).collect();
        out.sort();
        out
    }

    fn all(status: &str) -> Vec<(usize, String)> {
        [3, 5, 7, 9].iter().map(|n| (*n, status.to_string())).collect()
    }

    #[test]
    fn words_alike() {
        assert_eq!(token("Nine.”"), "nine");
        assert_eq!(token("you’d"), "you'd");
        assert!((alike(b"bridge", b"bridges") - 12.0 / 13.0).abs() < 1e-9);
        assert_eq!(cost("bridge", "bridges"), NEAR);
        assert_eq!(cost("the", "then"), CHANGED);
        assert_eq!(cost("nine", "nine"), SAME);
    }

    #[test]
    fn as_written_after_the_slate() {
        let ps = align(&scene(), &take(&format!("scene thirty six take one action {WHOLE}"), &[]));
        assert_eq!(ps.len(), 1);
        assert_eq!(statuses(&ps[0]), all("as written"));
        assert_eq!((ps[0]["first"].as_i64(), ps[0]["start"].as_i64()), (Some(6), Some(6 * F / 3)));
        assert_eq!(ps[0]["lines"]["5"]["said"], "The traffic on the bridge was terrible tonight.");
    }

    #[test]
    fn a_restart() {
        let ps = align(&scene(), &take(&format!("You said you'd be sorry sorry {WHOLE}"), &[]));
        assert_eq!(ps.len(), 2);
        assert_eq!(ps[0]["lines"]["3"]["status"], "stopped");
        assert_eq!(statuses(&ps[1]), all("as written"));
        assert_eq!(ps[1]["first"], 6);
    }

    #[test]
    fn differently_and_skipped() {
        let ps = align(&scene(), &take("You told me you'd be home by nine. The traffic on that bridge was really terrible. Then come with me next time and see.", &[]));
        assert_eq!(ps.len(), 1);
        assert_eq!(statuses(&ps[0]), [(3, "different".to_string()), (5, "different".to_string()), (7, "skipped".to_string()), (9, "as written".to_string())]);
        let r3 = &ps[0]["lines"]["3"];
        assert_eq!(r3["said"], "You told me you'd be home by nine.");
        assert_eq!(r3["written"], 7);
        assert!(r3["diffs"].as_array().unwrap().iter().any(|d| d["kind"] == "changed") && !r3["marks"]["changed"].as_array().unwrap().is_empty());
        assert!(ps[0]["lines"]["5"]["diffs"].as_array().unwrap().iter().any(|d| d["kind"] == "added" && d["said"] == "really"));
    }

    #[test]
    fn nearly_as_written() {
        let speech = "You know what? I think we all just need to take a deep breath here. We're playing right into the voice's hands. Sure there's been a surprising amount of infidelity in this town.";
        let lines = vec![json!({"kind": "character", "text": "GUNFIGHTER"}), json!({"kind": "dialogue", "who": "GUNFIGHTER", "text": speech})];
        let mut ps = align(&lines, &take("You know what? I think we all just need to take a deep breath. Sure there's been a surprising amount of infidelity in this town.", &[]));
        let r = ps[0]["lines"]["1"].clone();
        assert_eq!((r["status"].as_str(), r["written"].as_u64(), r["exact"].as_u64()), (Some("different"), Some(33), Some(25)));
        assert!((r["score"].as_f64().unwrap() - 25.0 / 33.0).abs() < 0.002);
        assert_eq!(r["diffs"], json!([{"kind": "left out", "script": "here. We're playing right into the voice's hands.", "said": ""}]));
        assert_eq!(r["marks"]["left out"], json!((14..22).collect::<Vec<_>>()));
        regrade(&mut ps, 0.75, &lines);
        assert_eq!(ps[0]["lines"]["1"]["status"], "nearly");
        assert_eq!(ps[0]["lines"]["1"]["base"], "different");
        assert!(ps[0]["summary"].as_str().unwrap().contains("1 nearly"));
        regrade(&mut ps, 0.95, &lines);
        assert_eq!(ps[0]["lines"]["1"]["status"], "different");
        regrade(&mut ps, 0.75, &lines);
        let mut worse = align(&lines, &take("You know what? I think we need a breath. Sure there's been a lot of cheating in this town.", &[]));
        regrade(&mut worse, 0.75, &lines);
        assert!(["different", "stopped"].contains(&worse[0]["lines"]["1"]["status"].as_str().unwrap()));
        // Nearly is a better reading than different.
        worse[0]["n"] = json!(1);
        ps[0]["n"] = json!(2);
        let both = [worse[0].clone(), ps[0].clone()];
        assert_eq!(best_readings(&both)["1"], 2);
        ps[0]["n"] = json!(1);
        let both = [ps[0].clone(), { worse[0]["n"] = json!(2); worse[0].clone() }];
        assert_eq!(best_readings(&both)["1"], 1);
    }

    #[test]
    fn a_pick_up() {
        let ps = align(&scene(), &take("pick up from it is, action. It is always the bridge with you. Then come with me next time and see.", &[]));
        assert_eq!(ps.len(), 1);
        assert_eq!(statuses(&ps[0]).iter().map(|s| s.0).collect::<Vec<_>>(), [7, 9]);
        assert_eq!(ps[0]["covers"], json!([7, 9]));
    }

    #[test]
    fn a_line_again_and_again() {
        let l2 = "The traffic on the bridge was terrible tonight.";
        let ps = align(&scene(), &take(&format!("{l2} {l2} again from the top {l2}"), &[]));
        assert_eq!(ps.len(), 3);
        assert!(ps.iter().all(|p| statuses(p) == [(5, "as written".to_string())]));
    }

    #[test]
    fn ad_libs() {
        let said = "You said you'd be home by nine. oh come on you always do this to me every single time The traffic on the bridge was terrible tonight. It is always the bridge with you. Then come with me next time and see.";
        let ps = align(&scene(), &take(said, &[]));
        assert_eq!(ps.len(), 1);
        assert_eq!(statuses(&ps[0]), all("as written"));
        let libs = ps[0]["ad_libs"].as_array().unwrap();
        assert_eq!((libs[0]["after"].as_i64(), libs[0]["said"].as_str()), (Some(3), Some("oh come on you always do this to me every single time")));
        assert!(summary(&ps[0], &scene()).contains("1 ad lib"));
    }

    #[test]
    fn resets() {
        let said = "You said you'd be sorry You said you'd be home by nine. The traffic on the oh hang on The traffic on the bridge was terrible tonight. It is always the bridge with you. let me go again It is always the bridge with you. Then come with me next time and see.";
        let ps = align(&scene(), &take(said, &[]));
        assert_eq!(ps.len(), 4, "{:?}", ps.iter().map(statuses).collect::<Vec<_>>());
        assert_eq!(ps[3]["lines"]["9"]["status"], "as written");
    }

    #[test]
    fn another_scene() {
        assert!(align(&scene(), &take("Where did you put the keys? I left them on the table by the door, you know that.", &[])).is_empty());
    }

    #[test]
    fn taken_out_and_the_best_reading() {
        let ps = align(&scene(), &take("You said you'd be um home by nine.", &[4]));
        assert_eq!(ps[0]["lines"]["3"]["status"], "as written");
        let ps = align(&scene(), &take(&format!("You said you would be home by nine. sorry {WHOLE}"), &[]));
        let best = best_readings(&ps)["3"].as_u64().unwrap();
        assert_eq!(ps[best as usize - 1]["lines"]["3"]["status"], "as written");
        assert_eq!(summary(ps.last().unwrap(), &scene()), "lines 1–4");
    }

    #[test]
    fn a_big_scene() {
        let mut big = Vec::new();
        for k in 0..600 {
            big.push(json!({"kind": "character", "text": "A"}));
            big.push(json!({"kind": "dialogue", "who": "A", "text": format!("line {k} says something about the number {k} here")}));
        }
        let words: Vec<String> = (200..240).map(|k| format!("line {k} says something about the number {k} here")).collect();
        let t0 = std::time::Instant::now();
        let ps = align(&big, &take(&words.join(" "), &[]));
        assert_eq!(ps.len(), 1);
        assert!(t0.elapsed().as_secs_f64() < 3.0);
    }

    #[test]
    fn a_place_between_the_lines() {
        // Lines 3 and 5 said a second apart, each a second long; then 7 and 9.
        let mut lines = scene();
        lines.insert(4, json!({"kind": "action", "text": "He hangs his wet coat up."})); // 4: six words; TOM's cue 5, his line 6
        let row = |a: i64, b: i64| json!({"status": "as written", "start": a * F, "end": b * F});
        let p1 = json!({"n": 1, "start": 10 * F, "end": 14 * F, "covers": [3, 6], "lines": {"3": row(10, 11), "6": row(13, 14)}});
        let p2 = json!({"n": 2, "start": 30 * F, "end": 40 * F, "covers": [3, 10], "lines": {"3": row(30, 31), "6": row(34, 35), "8": {"status": "skipped", "said": ""}, "10": row(38, 40)}});
        let ps = [p1, p2];
        let at = |pass: Option<u64>, place: f64| place_in_take(&lines, &ps, pass, place, Some(60 * F)).unwrap();
        // Half way down the action between the two lines: three words of the seven
        // between them (six of action, TOM's name one) through the gap.
        let through = |from: i64, to: i64, share: f64| from * F + ((to - from) as f64 * F as f64 * share) as i64;
        let got = at(Some(1), 4.5);
        assert_eq!((got["pass"].as_u64(), got["at"].as_i64(), &got["after"], &got["before"], &got["said"]), (Some(1), Some(through(11, 13, 3.0 / 7.0)), &json!(3), &json!(6), &json!(false)));
        // Half way down TOM's name: half its word left before his line.
        assert_eq!(at(Some(1), 5.5)["at"].as_i64(), Some(through(11, 13, 6.5 / 7.0)));
        // No pass named: the last of those that say the lines either side.
        let got = at(None, 4.0);
        assert_eq!((got["pass"].as_u64(), got["at"].as_i64()), (Some(2), Some(31 * F)));
        // A line the pass says: where it says it.
        let got = at(Some(2), 6.5);
        assert_eq!((got["at"].as_i64(), &got["said"], &got["after"], &got["before"]), (Some(34 * F + F / 2), &json!(true), &json!(6), &json!(6)));
        // A speech skipped counts by its words, the names beside it one each: line 8 is
        // seven words of the nine between lines 6 and 10.
        assert_eq!(at(Some(2), 8.0)["at"].as_i64(), Some(through(35, 38, 1.0 / 9.0)));
        assert_eq!(at(Some(2), 9.0)["at"].as_i64(), Some(through(35, 38, 8.0 / 9.0)));
        // Before the first line said: back at the pass's pace (4 s for 23 words in pass
        // 2), never into the pass before; the heading takes no time.
        let pace = 4.0 * F as f64 / 23.0;
        assert_eq!(at(Some(2), 1.0)["at"].as_i64(), Some(30 * F - (4.0 * pace) as i64));
        assert_eq!(at(Some(2), 0.0)["at"].as_i64(), at(Some(2), 1.0)["at"].as_i64());
        let got = at(Some(1), 1.0);
        assert!(got["at"].as_i64().unwrap() >= 0 && got["after"].is_null() && got["before"] == 3);
        // After the last: on at the pace, no further than the pass after, or the take's end.
        let got = at(Some(1), 8.5);
        assert_eq!((got["at"].as_i64(), &got["after"], got["before"].is_null()), (Some(14 * F + (3.5 * (2.0 * F as f64 / 15.0)) as i64), &json!(6), true));
        assert_eq!(at(Some(1), 11.0)["at"].as_i64(), Some(14 * F + (15.0 * (2.0 * F as f64 / 15.0)) as i64));
        assert_eq!(place_in_take(&lines, &ps[..1], Some(1), 11.0, Some(15 * F)).unwrap()["at"].as_i64(), Some(15 * F));
        let early = [ps[0].clone(), json!({"n": 2, "start": 15 * F, "end": 16 * F, "lines": {"3": row(15, 16)}})];
        assert_eq!(place_in_take(&lines, &early, Some(1), 11.0, None).unwrap()["at"].as_i64(), Some(15 * F));
        // Only a name between two lines said: as far through the pause as down the name.
        // With a note in the margin beside it too, the same: the note takes none.
        let plain = scene();
        let p = [json!({"n": 1, "start": 10 * F, "end": 15 * F, "lines": {"3": row(10, 11), "5": row(13, 14)}})];
        let between = |place: f64| place_in_take(&plain, &p, Some(1), place, None).unwrap()["at"].as_i64();
        assert_eq!([between(4.0), between(4.25), between(4.5), between(4.75)], [Some(11 * F), Some(11 * F + F / 2), Some(12 * F), Some(12 * F + F / 2)]);
        let mut noted = scene();
        noted.insert(4, json!({"kind": "note", "text": "Louder."}));
        let p = [json!({"n": 1, "start": 10 * F, "end": 15 * F, "lines": {"3": row(10, 11), "6": row(13, 14)}})];
        assert_eq!(place_in_take(&noted, &p, Some(1), 5.5, None).unwrap()["at"].as_i64(), Some(12 * F));
        // A pass that says nothing, or none: no place.
        assert!(place_in_take(&lines, &[json!({"n": 1, "lines": {"3": {"status": "skipped"}}})], None, 4.0, None).is_none());
        assert!(place_in_take(&lines, &ps, Some(3), 4.0, None).is_none());
    }

    #[test]
    fn the_pages_a_take_says() {
        let mut lines = scene();
        for (k, l) in lines.iter_mut().enumerate() {
            l["page"] = json!(if k < 6 { "1" } else { "2" });
        }
        let p = |rows: Value| json!({"n": 1, "lines": rows});
        assert_eq!(pages_said(&lines, &[p(json!({"3": {"status": "as written"}, "7": {"status": "skipped"}}))]), vec![json!("1")]);
        assert_eq!(pages_said(&lines, &[p(json!({"3": {"status": "stopped"}})), p(json!({"9": {"status": "different"}}))]), vec![json!("1"), json!("2")]);
        assert!(pages_said(&lines, &[p(json!({"7": {"status": "skipped"}}))]).is_empty());
    }
}
