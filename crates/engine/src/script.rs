//! Scripts read in for the Page (LoadScript): Fountain, Final Draft (.fdx), PDF (its
//! text, or read from the page pictures when it was scanned) and pasted or typed text,
//! each made into the same thing, scenes of lines:
//!
//!     {"title", "kind": "fountain" | "fdx" | "pdf" | "text",
//!      "scenes": [{"number": "36", "heading": "INT. KITCHEN - NIGHT", "pages": ["41", "42"],
//!                  "lines": [{"kind", "text", "page", "who"?, "dual"?}]}]}
//!
//! A line's kind is heading, action, character, dialogue, parenthetical, transition or
//! note (a note written in a PDF's margin, kept where it was, never taken for the
//! script); a dialogue or parenthetical line says who speaks it ("who", the character's
//! name without (V.O.), (CONT'D) and the like), and a dialogue line split across a page
//! break is one line, on the page it starts. Pages are the script's own where it has
//! them (a PDF's printed numbers, Final Draft's), else counted as a page of 55 lines
//! would run. A PDF's also has "scanned" (pages read from their pictures) and
//! "pdf_pages" ({page label: its place in the file}).
//!
//! A PDF's words are read by poppler's pdftotext where it is installed (it puts back
//! together words placed letter by letter), else, or where that fails, by the Qt worker
//! (python/pdf_words.py, QtPdf); scanned pages by the tesseract program, if installed, from pictures poppler's
//! pdftoppm or the Qt worker makes. All of it runs on the thread that asked (never the
//! engine's own: the file may be on shared storage).

use text::tx;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::LazyLock;

use anyhow::{Result, anyhow, bail};
use regex::Regex;
use serde_json::{Value, json};

/// A page holds this many lines where the script gives no pages.
const LINES_A_PAGE: usize = 55;

fn re(p: &str) -> Regex {
    Regex::new(p).expect("a pattern of script.rs")
}

static HEADING: LazyLock<Regex> = LazyLock::new(|| re(r"(?i)^(INT|EXT|EST|INT\.?/EXT|EXT\.?/INT|I/E|E/I)[\. ]"));
/// INT. or EXT. anywhere in a line ("16. HARBOR. FISHERMEN WALK. EXT. DAY"): with the
/// line all capitals, a heading that names its place first.
static HEADING_WITHIN: LazyLock<Regex> = LazyLock::new(|| re(r"(^|[\s.,-])(INT|EXT|INT\.?/EXT|EXT\.?/INT|I/E|E/I)(\.|[\s,/-]|$)"));
static SCENE_NO: LazyLock<Regex> = LazyLock::new(|| re(r"\s*#([^#\s]+)#\s*$"));
static EXTENSION: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?i)\s*\((V\.?O\.?|O\.?S\.?|O\.?C\.?|CONT['’]?D|CONT\.?|CONTINUING|PRE-?LAP|FILTERED|INTO PHONE|ON PHONE)\)"));
static MORE: LazyLock<Regex> = LazyLock::new(|| re(r"(?i)^\(?(MORE|CONTINUED)\)?:?$|^CONTINUED:?(\s*\(\d+\))?$"));
static SCENE_NUMBER: LazyLock<Regex> = LazyLock::new(|| re(r"^[0-9]+[A-Z]{0,2}\.?$"));
static LAST_BRACKETS: LazyLock<Regex> = LazyLock::new(|| re(r"\s*\(.*?\)\s*$"));
static CONTD: LazyLock<Regex> = LazyLock::new(|| re(r"(?i)\(CONT['’]?D\)"));
static PAGE_NUMBER: LazyLock<Regex> = LazyLock::new(|| re(r"^\d+[A-Z]?\.?$"));

/// One line of a scene.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Line {
    pub kind: &'static str,
    pub text: String,
    pub page: Option<String>,
    pub who: Option<String>,
    pub dual: bool,
    /// A new page was asked for before it (Fountain's ===), until pages are counted.
    brk: bool,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Scene {
    pub number: String,
    pub heading: String,
    pub lines: Vec<Line>,
    pub pages: Vec<String>,
}

/// A script as read.
#[derive(Clone, Debug, Default)]
pub struct Script {
    pub title: String,
    pub kind: &'static str,
    pub scenes: Vec<Scene>,
    /// A PDF's pages read from their pictures.
    pub scanned: Option<usize>,
    /// A PDF's printed pages' places in the file.
    pub pdf_pages: Option<BTreeMap<String, usize>>,
}

impl Script {
    /// As it is kept in the project (`editbrain.script_scenes`).
    pub fn json(&self) -> Value {
        let scenes: Vec<Value> = self
            .scenes
            .iter()
            .map(|s| {
                let lines: Vec<Value> = s
                    .lines
                    .iter()
                    .map(|l| {
                        let mut v = json!({"kind": l.kind, "text": l.text, "page": l.page.clone().unwrap_or_default()});
                        if let Some(w) = &l.who {
                            v["who"] = json!(w);
                        }
                        if l.dual {
                            v["dual"] = json!(true);
                        }
                        v
                    })
                    .collect();
                json!({"number": s.number, "heading": s.heading, "lines": lines, "pages": s.pages})
            })
            .collect();
        let mut v = json!({"title": self.title, "kind": self.kind, "scenes": scenes});
        if let Some(n) = self.scanned {
            v["scanned"] = json!(n);
        }
        if let Some(p) = &self.pdf_pages {
            v["pdf_pages"] = json!(p);
        }
        v
    }
}

fn has_lower(t: &str) -> bool {
    t.chars().any(|c| c.is_lowercase())
}

/// All capitals, with a letter in it.
fn is_upper(t: &str) -> bool {
    !has_lower(t) && t.chars().any(|c| c.is_uppercase())
}

/// Whether a laid-out line reads as a scene heading: INT. or EXT. first, in either case
/// as typed; or all capitals with INT. or EXT. anywhere in it.
pub fn is_heading(t: &str) -> bool {
    let t = t.trim();
    !t.is_empty() && !has_lower(t) && (HEADING.is_match(&format!("{t} ")) || HEADING_WITHIN.is_match(t))
}

/// A character line's name, without its extensions or a dual-dialogue mark.
pub fn who_of(character: &str) -> String {
    let name = EXTENSION.replace_all(character, "").replace('^', "");
    LAST_BRACKETS.replace(name.trim(), "").trim().to_string()
}

/// One kind of emphasis mark taken out: a run of up to `most` of `mark`, then text, then
/// another run; a mark after a backslash is no mark.
fn unmark(text: &str, mark: char, most: usize) -> String {
    let c: Vec<char> = text.chars().collect();
    let free = |i: usize| c[i] == mark && (i == 0 || c[i - 1] != '\\');
    let run = |i: usize| (i..c.len()).take_while(|&k| c[k] == mark).count().min(most);
    let mut out = String::new();
    let mut i = 0;
    'scan: while i < c.len() {
        if free(i) {
            for open in (1..=run(i)).rev() {
                let start = i + open;
                if let Some(j) = (start + 1..c.len()).find(|&j| free(j)) {
                    out.extend(&c[start..j]);
                    i = j + run(j);
                    continue 'scan;
                }
            }
        }
        out.push(c[i]);
        i += 1;
    }
    out
}

/// Fountain's emphasis marks taken out (*italic*, **bold**, _underline_, \ escapes).
fn plain(text: &str) -> String {
    unmark(&unmark(text, '*', 3), '_', 1).replace("\\*", "*").replace("\\_", "_").trim().to_string()
}

/// How many printed lines a line takes, with the blank before it.
fn rows(line: &Line) -> usize {
    let width = match line.kind {
        "dialogue" => 35,
        "parenthetical" => 25,
        "character" => 38,
        "transition" => 20,
        _ => 61,
    };
    let rows = line.text.chars().count().div_ceil(width).max(1);
    rows + usize::from(!matches!(line.kind, "dialogue" | "parenthetical"))
}

/// Each line's page where the script gives none: as many as a page of LINES_A_PAGE lines
/// would hold, from page `first`, a new page wherever one was asked for.
fn count_pages(scenes: &mut [Scene], first: usize) {
    let (mut page, mut used) = (first, 0);
    for sc in scenes {
        for line in &mut sc.lines {
            if std::mem::take(&mut line.brk) {
                page += 1;
                used = 0;
            }
            let r = rows(line);
            if used > 0 && used + r > LINES_A_PAGE {
                page += 1;
                used = 0;
            }
            used += r;
            line.page.get_or_insert_with(|| page.to_string());
        }
    }
}

/// Each scene's pages.
fn finish(mut scenes: Vec<Scene>) -> Vec<Scene> {
    for sc in &mut scenes {
        let mut pages: Vec<String> = Vec::new();
        for p in sc.lines.iter().filter_map(|l| l.page.as_ref()) {
            if !pages.contains(p) {
                pages.push(p.clone());
            }
        }
        sc.pages = pages;
    }
    scenes
}

/// A line added to the last scene; a heading begins a scene (`number` its number).
fn add(scenes: &mut Vec<Scene>, line: Line, number: &str) {
    if scenes.is_empty() {
        scenes.push(Scene::default());
    }
    if line.kind == "heading" {
        scenes.push(Scene { number: number.to_string(), heading: line.text.clone(), ..Default::default() });
    }
    scenes.last_mut().unwrap().lines.push(line);
}

/// A title page's lines go; an opening scene with nothing but title matter (no heading,
/// no dialogue) goes.
fn tidy(mut scenes: Vec<Scene>) -> Vec<Scene> {
    for sc in &mut scenes {
        sc.lines.retain(|l| l.page.as_deref() != Some("title"));
    }
    scenes.retain(|sc| !sc.lines.is_empty() || !sc.heading.is_empty());
    if scenes.first().is_some_and(|s| s.heading.is_empty() && !s.lines.iter().any(|l| l.kind == "dialogue")) {
        scenes.remove(0);
    }
    scenes
}

fn line(kind: &'static str, text: String) -> Line {
    Line { kind, text, ..Default::default() }
}

// Fountain.

static TITLE_START: LazyLock<Regex> = LazyLock::new(|| re(r"^[A-Za-z][A-Za-z ]*:"));
static TITLE_KEY: LazyLock<Regex> = LazyLock::new(|| re(r"^([A-Za-z][A-Za-z ]*):\s*(.*)$"));
static BONEYARD: LazyLock<Regex> = LazyLock::new(|| re(r"(?s)/\*.*?\*/"));
static NOTES: LazyLock<Regex> = LazyLock::new(|| re(r"(?s)\[\[.*?\]\]"));
static BRACKETS: LazyLock<Regex> = LazyLock::new(|| re(r"\(.*?\)"));

fn unix_lines(text: &str) -> String {
    text.replace("\r\n", "\n").replace('\r', "\n").replace('\t', "    ")
}

/// A Fountain script (fountain.io): title page, scene headings (and forced .),
/// #numbers#, characters (and forced @, ^ dual dialogue), parentheticals, dialogue,
/// transitions (TO:, forced >), centered text, === page breaks; notes, boneyard,
/// sections and synopses left out.
pub fn read_fountain(text: &str) -> Script {
    let text = unix_lines(text);
    let text = NOTES.replace_all(&BONEYARD.replace_all(&text, ""), "").to_string();
    let mut lines: Vec<&str> = text.split('\n').collect();
    let mut title = String::new();
    // A title page: key: value lines at the very start, up to the first blank line.
    if lines.first().is_some_and(|l| TITLE_START.is_match(l)) {
        let mut k = 0;
        let mut key: Option<String> = None;
        while k < lines.len() && !lines[k].trim().is_empty() {
            if let Some(m) = TITLE_KEY.captures(lines[k]) {
                key = Some(m[1].trim().to_lowercase());
                if key.as_deref() == Some("title") && !m[2].trim().is_empty() {
                    title = plain(&m[2]);
                }
            } else if key.as_deref() == Some("title") && title.is_empty() {
                title = plain(lines[k]);
            }
            k += 1;
        }
        lines.drain(..k);
    }
    let n = lines.len();
    let blank = |j: isize| j < 0 || j as usize >= n || lines[j as usize].trim().is_empty();
    let mut scenes = Vec::new();
    let mut broke = false;
    let mut i = 0;
    while i < n {
        let s = lines[i].trim();
        let at = i as isize;
        if s.is_empty() {
            i += 1;
            continue;
        }
        if s.starts_with("===") && s.chars().all(|c| c == '=') {
            broke = true;
            i += 1;
            continue;
        }
        if s.starts_with('#') || (s.starts_with('=') && !s.starts_with("==")) {
            i += 1;
            continue;
        }
        let brk = std::mem::take(&mut broke);
        let made = |kind: &'static str, text: String| Line { kind, text, brk, ..Default::default() };
        // Scene heading.
        let forced = s.starts_with('.') && !s.starts_with("..");
        if blank(at - 1) && (forced || HEADING.is_match(s)) {
            let h = if forced { &s[1..] } else { s };
            let number = SCENE_NO.captures(h).map(|m| m[1].to_string()).unwrap_or_default();
            let h = SCENE_NO.replace(h, "");
            let h = plain(h.trim());
            add(&mut scenes, made("heading", if forced { h } else { h.to_uppercase() }), &number);
            i += 1;
            continue;
        }
        // Transition.
        if let Some(rest) = s.strip_prefix('>') {
            match rest.strip_suffix('<') {
                Some(centered) => add(&mut scenes, made("action", plain(centered)), ""),
                None => add(&mut scenes, made("transition", plain(rest)), ""),
            }
            i += 1;
            continue;
        }
        if blank(at - 1) && blank(at + 1) && is_upper(s) && s.ends_with("TO:") {
            add(&mut scenes, made("transition", plain(s)), "");
            i += 1;
            continue;
        }
        // A character and their dialogue.
        let forced = s.starts_with('@');
        let name = if forced { &s[1..] } else { s };
        let letters = BRACKETS.replace_all(name, "");
        if blank(at - 1) && !blank(at + 1) && !s.starts_with('!') && (forced || (!has_lower(&letters) && letters.chars().any(|c| c.is_ascii_uppercase()))) {
            let dual = name.trim_end().ends_with('^');
            let name = name.trim_end().trim_end_matches('^').trim();
            let who = who_of(name);
            add(&mut scenes, Line { dual, ..made("character", plain(name)) }, "");
            i += 1;
            let mut speech: Vec<&str> = Vec::new();
            let said = |scenes: &mut Vec<Scene>, speech: &mut Vec<&str>| {
                if !speech.is_empty() {
                    add(scenes, Line { who: Some(who.clone()), ..line("dialogue", plain(&speech.join(" "))) }, "");
                    speech.clear();
                }
            };
            while i < n && !lines[i].trim().is_empty() {
                let t = lines[i].trim();
                if t.starts_with('(') && t.ends_with(')') {
                    said(&mut scenes, &mut speech);
                    add(&mut scenes, Line { who: Some(who.clone()), ..line("parenthetical", plain(t)) }, "");
                } else {
                    speech.push(t);
                }
                i += 1;
            }
            said(&mut scenes, &mut speech);
            continue;
        }
        // Action: up to the next blank line, one paragraph.
        let mut para = vec![s.strip_prefix('!').unwrap_or(s)];
        i += 1;
        while i < n && !lines[i].trim().is_empty() && !lines[i].trim().starts_with("===") {
            para.push(lines[i].trim());
            i += 1;
        }
        add(&mut scenes, made("action", plain(&para.join(" "))), "");
    }
    let mut scenes = tidy(scenes);
    count_pages(&mut scenes, 1);
    Script { title, kind: "fountain", scenes: finish(scenes), ..Default::default() }
}

// Final Draft.

fn fdx_kind(t: &str) -> Option<&'static str> {
    Some(match t.to_lowercase().as_str() {
        "scene heading" | "shot" => "heading",
        "action" | "general" => "action",
        "character" => "character",
        "dialogue" => "dialogue",
        "parenthetical" => "parenthetical",
        "transition" => "transition",
        _ => return None,
    })
}

/// A paragraph's text: its runs joined.
fn fdx_text(p: roxmltree::Node<'_, '_>) -> String {
    let parts: Vec<&str> = p.descendants().filter(|t| t.has_tag_name("Text")).map(|t| t.first_child().filter(|c| c.is_text()).and_then(|c| c.text()).unwrap_or("")).collect();
    parts.concat().trim().to_string()
}

/// A Final Draft file (.fdx, its XML): each paragraph by its type, scene numbers and the
/// pages Final Draft gives scenes.
pub fn read_fdx(data: &str) -> Result<Script> {
    let doc = roxmltree::Document::parse(data.trim_start_matches('\u{feff}')).map_err(|e| anyhow!(tx!("this isn't a Final Draft file Final Draft wrote ({e})")))?;
    let root = doc.root_element();
    let content = root.children().find(|c| c.has_tag_name("Content")).ok_or_else(|| anyhow!(tx!("this Final Draft file has no script in it")))?;
    let title = root
        .children()
        .find(|c| c.has_tag_name("TitlePage"))
        .and_then(|tp| tp.descendants().filter(|p| p.has_tag_name("Paragraph")).map(fdx_text).find(|t| !t.is_empty()))
        .unwrap_or_default();
    let mut scenes = Vec::new();
    let mut who = String::new();
    let mut page_given = false;
    for p in content.descendants().filter(|p| p.has_tag_name("Paragraph")) {
        let Some(kind) = fdx_kind(p.attribute("Type").unwrap_or("")) else { continue };
        let text = fdx_text(p);
        if text.is_empty() {
            continue;
        }
        let mut l = line(kind, text);
        let mut number = "";
        match kind {
            "heading" => {
                number = p.attribute("Number").unwrap_or("");
                if let Some(page) = p.children().find(|c| c.has_tag_name("SceneProperties")).and_then(|sp| sp.attribute("Page")).filter(|pg| !pg.is_empty()) {
                    l.page = Some(page.to_string());
                    page_given = true;
                }
            }
            "character" => who = who_of(&l.text),
            "dialogue" | "parenthetical" => l.who = Some(who.clone()),
            _ => {}
        }
        add(&mut scenes, l, number);
    }
    let mut scenes = tidy(scenes);
    if page_given {
        // Final Draft gives each scene's first page: the rest counted on from it.
        let mut page = 1;
        for sc in &mut scenes {
            if let Some(n) = sc.lines.first().and_then(|l| l.page.as_ref()).filter(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_digit())).and_then(|p| p.parse().ok()) {
                page = n;
            }
            for l in &mut sc.lines {
                l.page = None;
            }
            count_pages(std::slice::from_mut(sc), page);
        }
    } else {
        count_pages(&mut scenes, 1);
    }
    Ok(Script { title, kind: "fdx", scenes: finish(scenes), ..Default::default() })
}

// Laid-out lines: a PDF's, a scan's, or text pasted from one.

/// A word placed on a page: inches from its top left, and its height.
#[derive(Clone, Debug, PartialEq)]
pub struct Placed {
    pub x: f64,
    pub y: f64,
    pub text: String,
    pub h: f64,
}

/// A page's line: where it starts, its words, the scene number taken off it, and whether
/// it is a note written in.
#[derive(Clone, Debug)]
struct Row {
    x: f64,
    y: f64,
    text: String,
    number: String,
    note: bool,
}

fn round1(x: f64) -> i64 {
    (x * 10.0).round() as i64
}

/// The commonest of `xs` (tenths of an inch); of those as common, the leftmost.
fn commonest(xs: &[i64]) -> Option<i64> {
    let mut count: BTreeMap<i64, usize> = BTreeMap::new();
    for x in xs {
        *count.entry(*x).or_default() += 1;
    }
    let most = count.values().copied().max()?;
    count.into_iter().find(|(_, n)| *n == most).map(|(x, _)| x)
}

fn by_x(ws: &mut [Placed]) {
    ws.sort_by(|a, b| a.x.total_cmp(&b.x).then(a.y.total_cmp(&b.y)));
}

fn joined(ws: &[Placed]) -> String {
    ws.iter().map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ")
}

/// Words placed on a page made into its lines: words at one height (within 0.06") are
/// one line, left to right. A scene number either side of a heading (apart from the
/// words) is taken off and given as the row's number, the line's x the first word's
/// after it; a revision mark (*) at the right edge goes. Words of another size than the
/// page's script (a note written in, often in a hand-written face), and given the page's
/// `margin` (where headings and action start) words well left of it, are a note: a line
/// of their own.
fn rows_of(words: &[Placed], margin: Option<f64>) -> Vec<Row> {
    let mut words = words.to_vec();
    words.sort_by(|a, b| a.y.total_cmp(&b.y).then(a.x.total_cmp(&b.x)));
    let mut hs: Vec<f64> = words.iter().map(|w| w.h).collect();
    hs.sort_by(f64::total_cmp);
    let usual = hs.get(hs.len() / 2).copied().unwrap_or(0.0);
    let other = |w: &Placed| usual != 0.0 && !(0.6 * usual <= w.h && w.h <= 1.55 * usual);
    let (odd, words): (Vec<Placed>, Vec<Placed>) = words.into_iter().partition(other);
    let group = |ws: Vec<Placed>, within: f64| {
        let mut lines: Vec<(f64, Vec<Placed>)> = Vec::new();
        for w in ws {
            match lines.last_mut() {
                Some((y, l)) if (w.y - *y).abs() < within => l.push(w),
                _ => lines.push((w.y, vec![w])),
            }
        }
        lines
    };
    let mut out = Vec::new();
    for (y, mut ws) in group(odd, 0.12) {
        by_x(&mut ws);
        out.push(Row { x: ws[0].x, y, text: joined(&ws), number: String::new(), note: true });
    }
    let numbered = |w: &Placed| SCENE_NUMBER.is_match(&w.text);
    let heads = |w: &Placed| HEADING.is_match(&format!("{} ", w.text));
    for (y, mut ws) in group(words, 0.06) {
        by_x(&mut ws);
        while ws.len() > 1 && ws.last().is_some_and(|w| w.text == "*" && w.x > 6.5) {
            ws.pop();
        }
        if ws.len() == 1 && ws[0].text == "*" {
            continue;
        }
        let mut number = String::new();
        let mut at = None;
        let n = ws.len();
        let same = n > 2 && numbered(&ws[0]) && ws[n - 1].text == ws[0].text;
        if n > 1 && numbered(&ws[0]) && ws[1].x - ws[0].x > 0.3 && (same || heads(&ws[1])) {
            number = ws[0].text.trim_end_matches('.').to_string();
            ws.remove(0);
            if same {
                ws.pop();
            }
        } else if n > 1 && numbered(&ws[n - 1]) && ws[n - 1].x - ws[n - 2].x > 0.6 && heads(&ws[0]) {
            number = ws[n - 1].text.trim_end_matches('.').to_string();
            ws.pop();
        } else if n > 2 && numbered(&ws[0]) && ws[0].text.ends_with('.') && is_heading(&joined(&ws[1..])) {
            // Written as the heading's first word ("16. HARBOR. EXT. DAY"): the line
            // starts where its number does, at the margin.
            number = ws[0].text.trim_end_matches('.').to_string();
            at = Some(ws[0].x);
            ws.remove(0);
        }
        if let (Some(m), true) = (margin, number.is_empty()) {
            let (note, rest): (Vec<Placed>, Vec<Placed>) = ws.into_iter().partition(|w| w.x < m - 0.25);
            if !note.is_empty() {
                out.push(Row { x: note[0].x, y, text: joined(&note), number: String::new(), note: true });
            }
            ws = rest;
            if ws.is_empty() {
                continue;
            }
        }
        out.push(Row { x: at.unwrap_or(ws[0].x), y, text: joined(&ws), number, note: false });
    }
    out.sort_by(|a, b| a.y.total_cmp(&b.y));
    out
}

/// Where headings start, across a script's pages (from its numbered headings, else its
/// INT. and EXT. lines).
fn margin_of(pages: &[Vec<Placed>]) -> Option<f64> {
    let xs: Vec<i64> = pages.iter().flat_map(|w| rows_of(w, None)).filter(|r| !r.note && (!r.number.is_empty() || is_heading(&r.text))).map(|r| round1(r.x)).collect();
    commonest(&xs).map(|x| x as f64 / 10.0)
}

/// The left margin from where lines start: the leftmost place a fair share of them do
/// (one in twenty, and two at least). Not the place most start: in a scene that is
/// mostly talk that is the dialogue's, an inch and more in.
fn leftmost_used(xs: &[i64]) -> Option<i64> {
    let need = (xs.len() / 20).max(2);
    let mut count: BTreeMap<i64, usize> = BTreeMap::new();
    for x in xs {
        *count.entry(*x).or_default() += 1;
    }
    count.iter().find(|(_, n)| **n >= need).map(|(x, _)| *x).or_else(|| commonest(xs))
}

/// Pages of laid-out lines made into scenes by where the lines sit, as a screenplay is
/// laid out: action and headings at the left margin, dialogue an inch in, parentheticals
/// 1.6, characters 2.2, transitions far right. (MORE) and CONTINUED go; a speech broken
/// by a page joins up again.
fn classify(pages: &[(String, Vec<Row>)]) -> Vec<Scene> {
    let all: Vec<(&str, &Row)> = pages.iter().flat_map(|(label, rows)| rows.iter().map(move |r| (label.as_str(), r))).collect();
    if all.is_empty() {
        return Vec::new();
    }
    // The left margin: where the headings start, else the leftmost place lines start.
    let heads: Vec<i64> = all.iter().filter(|(_, r)| !r.note && (!r.number.is_empty() || is_heading(&r.text))).map(|(_, r)| round1(r.x)).collect();
    let margin = match commonest(&heads) {
        Some(m) => m,
        None => {
            let mut xs: Vec<i64> = all.iter().filter(|(_, r)| !r.note && !is_upper(&r.text)).map(|(_, r)| round1(r.x)).collect();
            if xs.is_empty() {
                xs = all.iter().map(|(_, r)| round1(r.x)).collect();
            }
            leftmost_used(&xs).unwrap_or(0)
        }
    } as f64
        / 10.0;
    let mut scenes: Vec<Scene> = Vec::new();
    let mut last: Option<(&'static str, &str, f64, bool)> = None; // (kind, page, y, carried) of the line before
    let mut who = String::new();
    let mut note: Option<(&str, f64)> = None; // where the last margin note's line was
    for (page, r) in all {
        let t = r.text.trim();
        if t.is_empty() || MORE.is_match(t) {
            continue;
        }
        if r.note {
            // A note in the margin: its lines one note, in its place; what it sits
            // beside goes on as if it weren't there.
            let goes_on = note.is_some_and(|(p, y)| p == page && r.y - y < 0.5);
            let has_lines = scenes.last().is_some_and(|s| !s.lines.is_empty());
            let kept = if goes_on { scenes.last_mut().and_then(|s| s.lines.iter_mut().rev().find(|l| l.kind == "note")) } else { None };
            match kept {
                Some(n) => {
                    n.text.push(' ');
                    n.text.push_str(t);
                }
                None if goes_on && has_lines => {}
                None => add(&mut scenes, Line { page: Some(page.to_string()), ..line("note", t.to_string()) }, ""),
            }
            note = Some((page, r.y));
            continue;
        }
        let d = r.x - margin;
        let upper = !has_lower(t);
        let last_text_open = || scenes.last().and_then(|s| s.lines.last()).is_some_and(|l| !l.text.ends_with(')'));
        let kind = if d < 0.6 {
            if !r.number.is_empty() || is_heading(t) { "heading" } else { "action" }
        } else if d < 1.35 {
            "dialogue"
        } else if d < 1.9 {
            if t.starts_with('(') || (last.is_some_and(|l| l.0 == "parenthetical") && last_text_open()) { "parenthetical" } else { "dialogue" }
        } else if d < 3.5 {
            if upper { "character" } else { "dialogue" }
        } else if upper {
            "transition"
        } else {
            "action"
        };
        if let Some(l) = last
            && kind == "character"
            && CONTD.is_match(t)
            && matches!(l.0, "dialogue" | "parenthetical")
            && l.1 != page
            && who_of(t) == who
        {
            // The same speaker carried over a page break: their speech goes on.
            last = Some((l.0, page, r.y, true));
            continue;
        }
        let mut joins = last.is_some_and(|l| kind == l.0 && matches!(kind, "action" | "dialogue" | "parenthetical") && ((page == l.1 && r.y - l.2 < 0.25) || l.3));
        let prev = scenes.last_mut().and_then(|s| s.lines.iter_mut().rev().find(|l| l.kind != "note"));
        if kind == "parenthetical" && joins && prev.as_ref().is_some_and(|p| p.text.ends_with(')')) {
            joins = false;
        }
        match prev {
            Some(p) if joins => p.text = format!("{} {t}", p.text).trim().to_string(),
            _ => {
                let mut l = Line { page: Some(page.to_string()), ..line(kind, t.to_string()) };
                if kind == "character" {
                    who = who_of(t);
                }
                if matches!(kind, "dialogue" | "parenthetical") {
                    l.who = Some(who.clone());
                }
                add(&mut scenes, l, &r.number);
            }
        }
        last = Some((kind, page, r.y, false));
    }
    finish(tidy(scenes))
}

/// A page's printed number (near its top, "41." or "41") and its lines without it; else
/// its place in the file ("#n", until number_pages sees what is printed).
fn page_of(rows: Vec<Row>, n: usize) -> (String, Vec<Row>) {
    let mut label = format!("#{}", n + 1);
    let mut kept = Vec::new();
    for r in rows {
        if r.y < 0.9 && r.number.is_empty() && !r.note && PAGE_NUMBER.is_match(r.text.trim()) && r.x > 4.0 {
            label = r.text.trim().trim_end_matches('.').to_string();
            continue;
        }
        kept.push(r);
    }
    (label, kept)
}

/// Pages with no printed number numbered back from the next page that has one (a
/// script's first page is seldom numbered); any before page 1 (a title page) are "title".
fn number_pages(pages: Vec<(String, Vec<Row>)>) -> Vec<(String, Vec<Row>)> {
    let printed: Vec<Option<i64>> = pages.iter().map(|(l, _)| if l.starts_with('#') { None } else { l.parse::<i64>().ok().filter(|_| l.chars().all(|c| c.is_ascii_digit())) }).collect();
    let has: Vec<bool> = pages.iter().map(|(l, _)| !l.starts_with('#')).collect();
    pages
        .into_iter()
        .enumerate()
        .map(|(k, (label, rows))| {
            if has[k] {
                return (label, rows);
            }
            let n = match (k + 1..printed.len()).find_map(|j| printed[j].map(|p| (j, p))) {
                Some((j, p)) => p - (j - k) as i64,
                None => k as i64 + 1,
            };
            (if n >= 1 { n.to_string() } else { "title".to_string() }, rows)
        })
        .collect()
}

/// Pasted or typed text: laid out with spaces as a script is (copied from a PDF), read by
/// where its words start (Courier: ten letters an inch, six lines); else read as Fountain.
pub fn read_text(text: &str) -> Result<Script> {
    let text = unix_lines(text);
    let lines: Vec<&str> = text.split('\n').collect();
    let indent = |l: &str| l.chars().take_while(|c| *c == ' ').count();
    let indents: std::collections::BTreeSet<usize> = lines.iter().filter(|l| !l.trim().is_empty()).map(|l| indent(l)).collect();
    let got = if indents.len() >= 3 && indents.last().is_some_and(|m| *m >= 15) {
        let mut pages = Vec::new();
        let mut words: Vec<Placed> = Vec::new();
        let (mut y, mut n) = (0.0, 0);
        for l in lines {
            let mut l = l.to_string();
            if l.contains('\x0c') {
                // A form feed: a new page.
                pages.push(page_of(rows_of(&words, None), n));
                words.clear();
                y = 0.0;
                n += 1;
                l = l.replace('\x0c', "");
            }
            y += 1.0 / 6.0;
            let cs: Vec<char> = l.chars().collect();
            let mut k = 0;
            while k < cs.len() {
                if cs[k].is_whitespace() {
                    k += 1;
                    continue;
                }
                let start = k;
                while k < cs.len() && !cs[k].is_whitespace() {
                    k += 1;
                }
                words.push(Placed { x: start as f64 / 10.0, y, text: cs[start..k].iter().collect(), h: 1.0 / 6.0 });
            }
        }
        pages.push(page_of(rows_of(&words, None), n));
        Script { kind: "text", scenes: classify(&number_pages(pages)), ..Default::default() }
    } else {
        Script { kind: "text", ..read_fountain(&text) }
    };
    if got.scenes.is_empty() {
        bail!(tx!("no script was found in that text"));
    }
    Ok(got)
}

// A PDF's words: poppler's programs, the Qt worker, tesseract.

/// Which program reads a PDF's words.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PdfTool {
    /// pdftotext where it is installed, else the Qt worker.
    Best,
    Poppler,
    Qt,
}

impl PdfTool {
    pub fn named(name: &str) -> Result<PdfTool> {
        Ok(match name {
            "" => PdfTool::Best,
            "poppler" => PdfTool::Poppler,
            "qt" => PdfTool::Qt,
            other => bail!(tx!("pdf_tool is \"poppler\" or \"qt\", not \"{other}\"")),
        })
    }
}

/// A program on the PATH.
fn which(name: &str) -> Option<PathBuf> {
    let exe = if cfg!(windows) { format!("{name}.exe") } else { name.to_string() };
    std::env::split_paths(&std::env::var_os("PATH")?).map(|d| d.join(&exe)).find(|p| p.is_file())
}

/// How the Qt worker is run: $EDITBRAIN_PDF_WORKER (a command line), else
/// python/pdf_words.py beside the engine with this copy's own Python (a checkout's .venv,
/// a release's runtime).
fn qt_worker() -> Result<Vec<String>> {
    if let Some(given) = std::env::var("EDITBRAIN_PDF_WORKER").ok().filter(|v| !v.trim().is_empty()) {
        return Ok(given.split_whitespace().map(String::from).collect());
    }
    let exe = std::env::current_exe()?;
    let home = exe.ancestors().find(|a| a.join("python/pdf_words.py").exists()).ok_or_else(|| anyhow!(tx!("python/pdf_words.py not found beside the engine")))?;
    let python = platform::paths::own_python(home);
    if !python.exists() {
        bail!(tx!("{python} is missing (the Python that reads PDFs where poppler's pdftotext is not installed)", python = python.display()));
    }
    Ok(vec![python.display().to_string(), home.join("python/pdf_words.py").display().to_string()])
}

fn unescape(t: &str) -> String {
    static ENTITY: LazyLock<Regex> = LazyLock::new(|| re(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[a-zA-Z]+);"));
    ENTITY
        .replace_all(t, |m: &regex::Captures<'_>| {
            let e = &m[1];
            let code = match e {
                "amp" => Some('&'),
                "lt" => Some('<'),
                "gt" => Some('>'),
                "quot" => Some('"'),
                "apos" => Some('\''),
                _ if e.starts_with("#x") || e.starts_with("#X") => u32::from_str_radix(&e[2..], 16).ok().and_then(char::from_u32),
                _ if e.starts_with('#') => e[1..].parse().ok().and_then(char::from_u32),
                _ => None,
            };
            code.map_or_else(|| m[0].to_string(), String::from)
        })
        .to_string()
}

/// pdftotext -bbox's answer made into each page's words.
fn poppler_pages(out: &str) -> Vec<Vec<Placed>> {
    static PAGE: LazyLock<Regex> = LazyLock::new(|| re(r"(?s)<page[^>]*>(.*?)</page>"));
    static WORD: LazyLock<Regex> = LazyLock::new(|| re(r#"(?s)<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="[\d.]+" yMax="([\d.]+)"[^>]*>(.*?)</word>"#));
    PAGE.captures_iter(out)
        .map(|p| {
            WORD.captures_iter(&p[1])
                .filter_map(|w| {
                    let (x, y, y1): (f64, f64, f64) = (w[1].parse().ok()?, w[2].parse().ok()?, w[3].parse().ok()?);
                    Some(Placed { x: x / 72.0, y: y / 72.0, text: unescape(&w[4]), h: (y1 - y) / 72.0 })
                })
                .collect()
        })
        .collect()
}

/// Each page's words where they sit, by poppler's pdftotext: None without it, an error
/// when it cannot open the file.
fn words_poppler(path: &Path) -> Option<Result<Vec<Vec<Placed>>>> {
    let tool = which("pdftotext")?;
    let out = Command::new(tool).arg("-bbox").arg(path).arg("-").output().ok()?;
    Some(if out.status.success() { Ok(poppler_pages(&String::from_utf8_lossy(&out.stdout))) } else { Err(cannot_open()) })
}

fn cannot_open() -> anyhow::Error {
    anyhow!(tx!("this PDF couldn't be opened (it may be damaged, or locked with a password)"))
}

/// Each page's words by the Qt worker.
fn words_qt(path: &Path) -> Result<Vec<Vec<Placed>>> {
    let cmd = qt_worker()?;
    let out = Command::new(&cmd[0]).args(&cmd[1..]).arg("words").arg(path).env("QT_QPA_PLATFORM", "offscreen").output().map_err(|e| anyhow!(tx!("the PDF reader ({cmd}) did not start: {e}", cmd = cmd[0])))?;
    let v: Value = serde_json::from_slice(&out.stdout).map_err(|_| anyhow!(tx!("the PDF reader gave no answer: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim())))?;
    if v.get("error").is_some() {
        return Err(cannot_open());
    }
    let pages = v["pages"].as_array().ok_or_else(|| anyhow!(tx!("the PDF reader's answer has no pages")))?;
    Ok(pages
        .iter()
        .map(|p| {
            let words = p.as_array().map(Vec::as_slice).unwrap_or_default();
            words.iter().filter_map(|w| Some(Placed { x: w.get(0)?.as_f64()?, y: w.get(1)?.as_f64()?, text: w.get(2)?.as_str()?.to_string(), h: w.get(3)?.as_f64()? })).collect()
        })
        .collect())
}

/// Page `n`'s picture written to `png`, by poppler's pdftoppm, else the Qt worker.
fn picture(path: &Path, n: usize, dpi: u32, png: &Path, tool: PdfTool) -> bool {
    if tool != PdfTool::Qt
        && let Some(ppm) = which("pdftoppm")
    {
        let page = (n + 1).to_string();
        let made = Command::new(ppm).args(["-r", &dpi.to_string(), "-f", &page, "-l", &page, "-png", "-singlefile"]).arg(path).arg(png.with_extension("")).output();
        if made.is_ok_and(|o| o.status.success()) && png.exists() {
            return true;
        }
    }
    let Ok(cmd) = qt_worker() else { return false };
    let made = Command::new(&cmd[0]).args(&cmd[1..]).arg("picture").arg(path).arg(n.to_string()).arg(dpi.to_string()).arg(png).env("QT_QPA_PLATFORM", "offscreen").output();
    made.is_ok_and(|o| o.status.success()) && png.exists()
}

/// A scanned page's words, read from its picture by tesseract.
fn ocr_page(path: &Path, n: usize, tool: PdfTool) -> Vec<Placed> {
    const DPI: u32 = 300;
    let Some(tesseract) = which("tesseract") else { return Vec::new() };
    let png = std::env::temp_dir().join(format!("editbrain-script-{}-{n}.png", std::process::id()));
    let mut words = Vec::new();
    if picture(path, n, DPI, &png, tool)
        && let Ok(out) = Command::new(tesseract).arg(&png).args(["stdout", "--psm", "4", "tsv"]).output()
    {
        let dpi = f64::from(DPI);
        for row in String::from_utf8_lossy(&out.stdout).lines().skip(1) {
            let f: Vec<&str> = row.split('\t').collect();
            if f.len() < 12 || f[0] != "5" || f[11].trim().is_empty() {
                continue;
            }
            let (Ok(left), Ok(top), Ok(height)) = (f[6].parse::<f64>(), f[7].parse::<f64>(), f[9].parse::<f64>()) else { continue };
            words.push(Placed { x: left / dpi, y: (top + height) / dpi - 0.12, text: f[11].to_string(), h: height / dpi });
        }
    }
    let _ = std::fs::remove_file(&png);
    words
}

fn stem(path: &Path) -> String {
    path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default()
}

/// A PDF script: each page's words where they sit, or, for a page with no text (a scan),
/// read from its picture with tesseract if `ocr` and it is installed.
pub fn read_pdf(path: &Path, ocr: bool, tool: PdfTool) -> Result<Script> {
    let poppler = if tool == PdfTool::Qt { None } else { words_poppler(path) };
    let mut all = match (poppler, tool) {
        // Another program of that name (Xpdf's has no -bbox) fails on every file: the Qt
        // worker reads it then, and the file is the one at fault only if neither can.
        (Some(Err(_)), PdfTool::Best) => words_qt(path).map_err(|_| cannot_open())?,
        (Some(pages), _) => pages?,
        (None, PdfTool::Poppler) => bail!(tx!("poppler's pdftotext is not installed")),
        (None, _) => words_qt(path)?,
    };
    let mut scanned = 0;
    for (n, words) in all.iter_mut().enumerate() {
        if words.is_empty() {
            scanned += 1;
            if ocr {
                *words = ocr_page(path, n, tool);
            }
        }
    }
    let margin = margin_of(&all);
    let kept: Vec<usize> = (0..all.len()).filter(|n| !all[*n].is_empty()).collect();
    let pages = number_pages(kept.iter().map(|n| page_of(rows_of(&all[*n], margin), *n)).collect());
    if pages.is_empty() {
        if scanned > 0 && ocr && which("tesseract").is_none() {
            bail!(tx!("this PDF is scanned pages with no text in them: to read them, install tesseract (the OCR program), then bring it in again"));
        }
        bail!(if scanned > 0 { tx!("no text was found in this PDF: its pages are pictures (scanned)") } else { tx!("no text was found in this PDF") });
    }
    let pdf_pages: BTreeMap<String, usize> = pages.iter().zip(&kept).map(|((label, _), n)| (label.clone(), *n)).collect();
    let title = pages.iter().find(|(label, rows)| label == "title" && !rows.is_empty()).map(|(_, rows)| rows[0].text.clone()).filter(|t| !t.is_empty()).unwrap_or_else(|| stem(path));
    Ok(Script { title: title.trim().to_string(), kind: "pdf", scenes: classify(&pages), scanned: Some(scanned), pdf_pages: Some(pdf_pages) })
}

/// Any script file, by what it is (.fountain/.spmd/.txt, .fdx, .pdf), and the file's
/// bytes, to be kept in the project.
pub fn read_file(path: &Path, ocr: bool, tool: PdfTool) -> Result<(Script, Vec<u8>)> {
    let ext = path.extension().map(|e| e.to_string_lossy().to_lowercase()).unwrap_or_default();
    let data = std::fs::read(path).map_err(|e| anyhow!(tx!("couldn't read it: {why}", why = plain_error(&e))))?;
    if ext == "pdf" {
        return Ok((read_pdf(path, ocr, tool)?, data));
    }
    let head = &data[..data.len().min(2000)];
    let has = |hay: &[u8], needle: &[u8]| hay.windows(needle.len()).any(|w| w == needle);
    let trimmed = data.trim_ascii_start();
    let text = String::from_utf8(data.clone()).unwrap_or_else(|_| data.iter().map(|b| *b as char).collect());
    let mut got = if ext == "fdx" || (trimmed.starts_with(b"<?xml") && has(head, b"FinalDraft")) {
        read_fdx(&text)?
    } else if ext == "fountain" || ext == "spmd" {
        read_fountain(&text)
    } else {
        read_text(&text)?
    };
    if got.scenes.is_empty() {
        bail!(tx!("no scenes were found in it"));
    }
    if got.title.is_empty() {
        got.title = stem(path);
    }
    Ok((got, data))
}

/// An I/O error as its words alone ("No such file or directory").
fn plain_error(e: &std::io::Error) -> String {
    let s = e.to_string();
    s.split(" (os error").next().unwrap_or(&s).to_string()
}

/// How a scene is named: "Scene 36 · INT. KITCHEN - NIGHT · page 41".
pub fn scene_title(sc: &Value) -> String {
    let mut parts = Vec::new();
    if let Some(n) = sc["number"].as_str().filter(|n| !n.is_empty()) {
        parts.push(format!("Scene {n}"));
    }
    parts.push(sc["heading"].as_str().filter(|h| !h.is_empty()).unwrap_or("(before the first scene)").to_string());
    let pages: Vec<&str> = sc["pages"].as_array().into_iter().flatten().filter_map(|p| p.as_str()).collect();
    match pages.as_slice() {
        [] => {}
        [one] => parts.push(format!("page {one}")),
        [first, .., last] => parts.push(format!("pages {first}–{last}")),
    }
    parts.join(" · ")
}

#[cfg(test)]
mod tests {
    use super::*;

    const FOUNTAIN: &str = "Title: The Kitchen\nAuthor: A. Writer\n\nINT. KITCHEN - NIGHT #36#\n\nRain on the window. JANE (40s) stirs a pot that has long since boiled dry.\n\n[[a note that is left out]]\n/* and the boneyard\n   left out too */\n\nTOM (V.O.)\nI'm on my way.\n\nJANE\n(not turning)\nYou said you'd be home\nby nine.\n\nTOM ^\nTraffic.\n\nCUT TO:\n\n===\n\nEXT. STREET - CONTINUOUS #37#\n\nTom runs through the rain.\n";

    fn kinds(sc: &Scene) -> Vec<&str> {
        sc.lines.iter().map(|l| l.kind).collect()
    }

    #[test]
    fn fountain() {
        let got = read_fountain(FOUNTAIN);
        let scs = &got.scenes;
        assert_eq!(got.title, "The Kitchen");
        assert_eq!(scs.iter().map(|s| s.number.as_str()).collect::<Vec<_>>(), ["36", "37"]);
        assert_eq!(scs[0].heading, "INT. KITCHEN - NIGHT");
        assert_eq!(kinds(&scs[0]), ["heading", "action", "character", "dialogue", "character", "parenthetical", "dialogue", "character", "dialogue", "transition"]);
        let jane = &scs[0].lines[6];
        assert_eq!((jane.who.as_deref(), jane.text.as_str()), (Some("JANE"), "You said you'd be home by nine."));
        assert_eq!(scs[0].lines[3].who.as_deref(), Some("TOM"));
        assert!(scs[0].lines[7].dual && scs[0].lines[7].text == "TOM");
        assert_eq!((scs[0].pages.clone(), scs[1].pages.clone()), (vec!["1".to_string()], vec!["2".to_string()]));
        assert_eq!(scene_title(&got.json()["scenes"][0]), "Scene 36 · INT. KITCHEN - NIGHT · page 1");
    }

    #[test]
    fn emphasis() {
        assert_eq!(plain("a *b* **c** ***d*** _e_ \\*f\\* g_h"), "a b c d e *f* g_h");
        assert_eq!(who_of("TOM (V.O.) (CONT'D) ^"), "TOM");
        assert_eq!(who_of("JUNE (OFF)"), "JUNE");
    }

    #[test]
    fn final_draft() {
        let fdx = r#"<?xml version="1.0" encoding="UTF-8" standalone="no" ?>
<FinalDraft DocumentType="Script" Template="No" Version="5">
<Content>
<Paragraph Number="36" Type="Scene Heading"><SceneProperties Length="1" Page="41" Title=""/><Text>INT. KITCHEN - NIGHT</Text></Paragraph>
<Paragraph Type="Action"><Text>Rain on the window.</Text></Paragraph>
<Paragraph Type="Character"><Text>JANE</Text></Paragraph>
<Paragraph Type="Parenthetical"><Text>(not turning)</Text></Paragraph>
<Paragraph Type="Dialogue"><Text>You said you'd be </Text><Text Style="Italic">home</Text><Text> by nine.</Text></Paragraph>
<Paragraph Number="37" Type="Scene Heading"><SceneProperties Page="42"/><Text>EXT. STREET - CONTINUOUS</Text></Paragraph>
<Paragraph Type="Action"><Text>Tom runs through the rain.</Text></Paragraph>
</Content>
<TitlePage><Content><Paragraph Type="Title"><Text>The Kitchen</Text></Paragraph></Content></TitlePage>
</FinalDraft>"#;
        let got = read_fdx(fdx).unwrap();
        assert_eq!(got.title, "The Kitchen");
        assert_eq!(got.scenes.iter().map(|s| (s.number.as_str(), s.pages.join(","))).collect::<Vec<_>>(), [("36", "41".to_string()), ("37", "42".to_string())]);
        assert_eq!(kinds(&got.scenes[0]), ["heading", "action", "character", "parenthetical", "dialogue"]);
        assert_eq!(got.scenes[0].lines[4].text, "You said you'd be home by nine.");
        assert_eq!(got.scenes[0].lines[4].who.as_deref(), Some("JANE"));
        assert!(read_fdx("<FinalDraft>").unwrap_err().to_string().contains("isn't a Final Draft file"));
        assert!(read_fdx("<FinalDraft/>").unwrap_err().to_string().contains("no script in it"));
    }

    #[test]
    fn pasted() {
        let pad = |n: usize| " ".repeat(n);
        let laid = [
            format!("{}41.", pad(50)),
            String::new(),
            format!("36   INT. KITCHEN - NIGHT{}36", pad(30)),
            String::new(),
            "     Rain on the window.".to_string(),
            String::new(),
            format!("{}JANE", pad(27)),
            format!("{}(not turning)", pad(21)),
            format!("{}You said you'd be home", pad(15)),
            format!("{}by nine.", pad(15)),
            String::new(),
            format!("{}CUT TO:", pad(50)),
        ]
        .join("\n");
        let got = read_text(&laid).unwrap();
        let sc = &got.scenes[0];
        assert_eq!(sc.number, "36");
        assert_eq!(kinds(sc), ["heading", "action", "character", "parenthetical", "dialogue", "transition"]);
        assert_eq!(sc.lines[4].text, "You said you'd be home by nine.");
        assert_eq!(sc.pages, ["41"]);
        let got = read_text(FOUNTAIN).unwrap();
        assert_eq!((got.scenes.len(), got.kind), (2, "text"));
        assert!(read_text("   \n\n").is_err());
    }

    /// A screenplay page as a PDF gives it: (inches from the left, text) a line, None a
    /// blank line; a scene number is drawn either side of the heading after it.
    fn page(n: usize, rows: &[Option<(f64, &str)>]) -> Vec<Placed> {
        let mut out = Vec::new();
        let put = |out: &mut Vec<Placed>, x: f64, y: f64, t: &str| {
            let mut at = x;
            for w in t.split(' ') {
                out.push(Placed { x: at, y, text: w.to_string(), h: 0.15 });
                at += (w.chars().count() + 1) as f64 * 0.1;
            }
        };
        if n > 0 {
            put(&mut out, 7.0, 0.4, &format!("{}.", n + 1));
        }
        let mut y = 1.0;
        let mut k = 0;
        while k < rows.len() {
            if let Some((x, t)) = rows[k] {
                if x == 1.0 && rows.get(k + 1).copied().flatten().is_some_and(|r| r.0 == 1.5) {
                    put(&mut out, 1.0, y, t);
                    put(&mut out, 1.5, y, rows[k + 1].unwrap().1);
                    put(&mut out, 7.3, y, t);
                    k += 1;
                } else {
                    put(&mut out, x, y, t);
                }
            }
            y += 1.0 / 6.0;
            k += 1;
        }
        out
    }

    fn laid_out(pages: &[Vec<Placed>]) -> Vec<Scene> {
        let margin = margin_of(pages);
        classify(&number_pages(pages.iter().enumerate().map(|(n, w)| page_of(rows_of(w, margin), n)).collect()))
    }

    #[test]
    fn a_screenplay_laid_out() {
        let p1 = [
            Some((1.0, "36")),
            Some((1.5, "INT. KITCHEN - NIGHT")),
            None,
            Some((1.5, "Rain on the window. JANE (40s) stirs a pot that has")),
            Some((1.5, "long since boiled dry.")),
            None,
            Some((3.7, "TOM (V.O.)")),
            Some((2.5, "I'm on my way.")),
            None,
            Some((3.7, "JANE")),
            Some((3.1, "(not turning)")),
            Some((2.5, "You said you'd be home by nine. You")),
            Some((2.5, "always say nine.")),
            Some((3.7, "(MORE)")),
        ];
        let p2 = [Some((3.7, "JANE (CONT'D)")), Some((2.5, "And it's always ten.")), None, Some((6.0, "CUT TO:")), None, Some((1.0, "37")), Some((1.5, "EXT. STREET - CONTINUOUS")), None, Some((1.5, "Tom runs through the rain."))];
        let scs = laid_out(&[page(0, &p1), page(1, &p2)]);
        assert_eq!(scs.iter().map(|s| (s.number.as_str(), s.heading.as_str())).collect::<Vec<_>>(), [("36", "INT. KITCHEN - NIGHT"), ("37", "EXT. STREET - CONTINUOUS")]);
        assert_eq!(kinds(&scs[0]), ["heading", "action", "character", "dialogue", "character", "parenthetical", "dialogue", "transition"]);
        let sp = &scs[0].lines[6];
        assert_eq!(sp.text, "You said you'd be home by nine. You always say nine. And it's always ten.");
        assert_eq!((sp.who.as_deref(), sp.page.as_deref()), (Some("JANE"), Some("1")));
        assert_eq!(scs[0].lines[1].text, "Rain on the window. JANE (40s) stirs a pot that has long since boiled dry.");
        assert_eq!((scs[0].pages.join(","), scs[1].pages.join(",")), ("1,2".to_string(), "2".to_string()));
    }

    #[test]
    fn mostly_talk() {
        let mut talk: Vec<Option<(f64, &str)>> =
            vec![Some((1.27, "16. HARBOR (OLD TOWN). FISHERMEN WALK. EXT. DAY")), None, Some((1.27, "Tom and Ben talk to each other a few steps along the quay")), Some((1.27, "from her.")), None];
        let speeches: [(&str, &[&str]); 5] = [
            ("BEN", &["I was here before you."]),
            ("TOM", &["Oh... No. You don't get to say", "that again. Besides, she waved", "at me first."]),
            ("BEN", &["Sure, sure... That was a gull. You", "were dozing."]),
            ("TOM", &["Fine, fine. Let's toss a coin."]),
            ("JUNE (OFF)", &["So they both tried. After a week of", "getting in each other's way, they ended", "up sharing the boat."]),
        ];
        for (who, said) in speeches {
            talk.push(Some((4.1, who)));
            talk.extend(said.iter().map(|l| Some((2.65, *l))));
            talk.push(None);
        }
        for rows in [&talk[..], &talk[2..]] {
            let scs = laid_out(&[page(0, rows)]);
            let said: Vec<(&str, &str)> = scs.iter().flat_map(|s| &s.lines).filter(|l| l.kind == "dialogue").map(|l| (l.who.as_deref().unwrap_or(""), l.text.as_str())).collect();
            assert_eq!(said.len(), 5);
            assert_eq!(said[1], ("TOM", "Oh... No. You don't get to say that again. Besides, she waved at me first."));
            assert_eq!(said[4].0, "JUNE");
            let action: Vec<&str> = scs.iter().flat_map(|s| &s.lines).filter(|l| l.kind == "action").map(|l| l.text.as_str()).collect();
            assert_eq!(action, ["Tom and Ben talk to each other a few steps along the quay from her."]);
        }
        let scs = laid_out(&[page(0, &talk)]);
        assert_eq!((scs.len(), scs[0].number.as_str(), scs[0].heading.as_str()), (1, "16", "HARBOR (OLD TOWN). FISHERMEN WALK. EXT. DAY"));
    }

    #[test]
    fn poppler_answer() {
        let out = "<doc>\n<page width=\"612\" height=\"792\">\n<word xMin=\"108.0\" yMin=\"72.0\" xMax=\"130.0\" yMax=\"84.0\">INT.</word>\n<word xMin=\"140.0\" yMin=\"72.0\" xMax=\"190.0\" yMax=\"84.0\">Tom&amp;Ben&#39;s</word>\n</page>\n<page width=\"612\" height=\"792\">\n</page>\n</doc>";
        let pages = poppler_pages(out);
        assert_eq!(pages.len(), 2);
        assert_eq!(pages[0][1].text, "Tom&Ben's");
        assert!((pages[0][0].x - 1.5).abs() < 1e-9 && (pages[0][0].h - 1.0 / 6.0).abs() < 1e-9);
        assert!(pages[1].is_empty());
    }
}
