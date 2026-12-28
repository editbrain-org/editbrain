//! Follow on (GetFollowOn): where a clip or a sequence says the lines that come after the
//! edit list's last row. The six words said right after that row's out, in its own
//! source, are looked for in what is asked about as a take may say them a little
//! differently: the stretch that says the most of them in order, if it says at least
//! six in ten of them.

use text::tx;
use anyhow::{Result, bail};
use api::v1;
use serde_json::{Value, json};

use super::Controller;
use crate::edit_list::{self as el, Of};

/// The words after the last row that are looked for.
const WORDS: usize = 6;
/// The share of them a stretch must say.
const LEAST: f64 = 0.6;

/// A word as searching compares it: lower case, no punctuation.
fn token(text: &str) -> String {
    let t: String = text.to_lowercase().chars().filter(|c| c.is_alphanumeric() || *c == '\'').collect();
    t.trim_matches('\'').to_string()
}

/// The words said in `rows`, as (row, token), in order.
fn said(trs: &el::Transcripts, rows: &[el::Row]) -> Vec<(usize, String)> {
    rows.iter()
        .enumerate()
        .filter_map(|(n, r)| {
            let w = trs.get(&r.media)?.words.get(r.index)?;
            let t = token(&w.text);
            (w.said && !t.is_empty()).then_some((n, t))
        })
        .collect()
}

/// The first `n` tokens of the words said from `out` on (a word counts by its middle).
fn next_words(trs: &el::Transcripts, rows: &[el::Row], out: i64, n: usize) -> Vec<String> {
    let mut by_time: Vec<&el::Row> = rows.iter().collect();
    by_time.sort_by_key(|r| r.start);
    by_time
        .into_iter()
        .filter(|r| (r.start + r.end) / 2 >= out)
        .filter_map(|r| {
            let w = trs.get(&r.media)?.words.get(r.index)?;
            let t = token(&w.text);
            (w.said && !t.is_empty()).then_some(t)
        })
        .take(n)
        .collect()
}

/// The longest stretch `a` and `b` share within the bounds given: (where in a, where in
/// b, how long); of several as long, the earliest in `a`, then the earliest in `b`.
fn longest(a: &[String], b: &[String], (alo, ahi): (usize, usize), (blo, bhi): (usize, usize)) -> (usize, usize, usize) {
    let mut best = (alo, blo, 0);
    for i in alo..ahi {
        for j in blo..bhi {
            let mut k = 0;
            while i + k < ahi && j + k < bhi && a[i + k] == b[j + k] {
                k += 1;
            }
            if k > best.2 {
                best = (i, j, k);
            }
        }
    }
    best
}

/// The stretches `a` and `b` share, in order: the longest, then the longest either side
/// of it, and so on (Ratcliff and Obershelp's matching).
fn blocks(a: &[String], b: &[String]) -> Vec<(usize, usize, usize)> {
    fn go(a: &[String], b: &[String], ar: (usize, usize), br: (usize, usize), out: &mut Vec<(usize, usize, usize)>) {
        let (i, j, k) = longest(a, b, ar, br);
        if k == 0 {
            return;
        }
        go(a, b, (ar.0, i), (br.0, j), out);
        out.push((i, j, k));
        go(a, b, (i + k, ar.1), (j + k, br.1), out);
    }
    let mut out = Vec::new();
    go(a, b, (0, a.len()), (0, b.len()), &mut out);
    out
}

/// The row where the words `want` are said most nearly in `said`: the first word
/// matched of the best stretch, if at least `least` of them are.
fn find_loose(said: &[(usize, String)], want: &[String], least: f64) -> Option<usize> {
    if want.is_empty() {
        return None;
    }
    let texts: Vec<String> = said.iter().map(|s| s.1.clone()).collect();
    let span = want.len() + 2;
    let (mut best, mut at) = (0.0, None);
    for k in 0..said.len() {
        // A stretch begins at one of its first words.
        if !want.iter().take(3).any(|w| *w == texts[k]) {
            continue;
        }
        let found = blocks(want, &texts[k..(k + span).min(texts.len())]);
        let score = found.iter().map(|b| b.2).sum::<usize>() as f64 / want.len() as f64;
        if score > best + 1e-9 {
            best = score;
            at = found.first().map(|b| said[k + b.1].0);
        }
    }
    if best >= least { at } else { None }
}

impl Controller {
    /// GetFollowOn's answer.
    pub(super) fn follow_on(&mut self, q: &v1::GetFollowOn) -> Result<Value> {
        let shown = match (q.clip, q.sequence) {
            (0, 0) => bail!(tx!("GetFollowOn takes a clip or a sequence")),
            (c, 0) => Of::Clip(c),
            (_, s) => Of::Sequence(s),
        };
        self.read_edit_list_sources()?;
        let Some(last) = self.edit_list_rows()?.pop() else { return Ok(json!({"want": [], "row": null})) };
        let find = self.find_transcript();
        let p = self.editing.model()?;
        let (_, rows, trs) = el::words(p, &find, last.of()?, None)?;
        let want = next_words(&trs, &rows, last.mark_out, WORDS);
        if want.is_empty() {
            return Ok(json!({"want": [], "row": null}));
        }
        let (_, rows, trs) = el::words(p, &find, shown, None)?;
        Ok(json!({"want": want, "row": find_loose(&said(&trs, &rows), &want, LEAST)}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn words(text: &str) -> Vec<String> {
        text.split_whitespace().map(token).collect()
    }

    fn rows(text: &str) -> Vec<(usize, String)> {
        words(text).into_iter().enumerate().map(|(n, t)| (10 + n, t)).collect()
    }

    #[test]
    fn a_word_as_searching_compares_it() {
        assert_eq!(token("Hello,"), "hello");
        assert_eq!(token("'don't'"), "don't");
        assert_eq!(token("—"), "");
    }

    #[test]
    fn the_stretches_two_readings_share() {
        let (a, b) = (words("how are you today my friend"), words("well how are you my old friend"));
        assert_eq!(blocks(&a, &b), [(0, 1, 3), (4, 4, 1), (5, 6, 1)]);
        assert_eq!(blocks(&a, &words("nothing alike")), []);
        // Of two stretches as long, the earlier.
        assert_eq!(longest(&words("a b x a b"), &words("a b"), (0, 5), (0, 2)), (0, 0, 2));
    }

    #[test]
    fn the_lines_found_as_a_take_says_them() {
        let want = words("how are you today my friend");
        // Said as written: its first word.
        assert_eq!(find_loose(&rows("hello there how are you today my friend goodbye"), &want, LEAST), Some(12));
        // A little differently: still found, at the first word matched.
        assert_eq!(find_loose(&rows("so um how are you my old friend"), &want, LEAST), Some(12));
        // Too little of it: not found.
        assert_eq!(find_loose(&rows("how odd that is"), &want, LEAST), None);
        assert_eq!(find_loose(&rows("nothing of it here"), &want, LEAST), None);
        assert_eq!(find_loose(&rows("how are you"), &[], LEAST), None);
        // Two places: the one that says more of it.
        assert_eq!(find_loose(&rows("how are things and how are you today my friend"), &want, LEAST), Some(14));
    }
}
