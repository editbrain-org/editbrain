//! Titler titles beyond their drawing (docs/titler-spec.md): the presets and their
//! fields, credits made into a roll's lines, a title's file as text and its digest, what
//! a title and its file do when they differ, and which of a title's scripts are to run.
//! Nothing here touches a drive but `saved`, which reads the presets folder of the
//! configuration folder; titles_glue.rs has the commands.

use text::tx;
use std::path::Path;
use std::sync::OnceLock;

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Map, Value, json};

/// The clip property naming a title's file: {"library", "part", "path"}.
pub const FILE_PROP: &str = "editbrain.titler_file";
/// The folder of a library part's media folder title files are kept in.
pub const FOLDER: &str = "titles";
pub const EXT: &str = ".ebtitle";
/// The engine plays at most this many frames of a title, and a script runs over no more.
pub const MAX_FRAMES: i64 = 1440;

const SANS: &str = "Inter";
const SERIF: &str = "Source Serif 4";

// JSON as the title files and their digests have it.

fn float_text(f: f64) -> String {
    let s = format!("{f:?}");
    match s.split_once('e') {
        None => s,
        Some((m, e)) => {
            let (sign, digits) = match e.strip_prefix('-') {
                Some(d) => ("-", d),
                None => ("+", e),
            };
            format!("{m}e{sign}{digits:0>2}")
        }
    }
}

fn text_json(s: &str, ascii: bool, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 || (ascii && (c as u32) > 0x7e) => {
                let mut units = [0u16; 2];
                for u in c.encode_utf16(&mut units) {
                    out.push_str(&format!("\\u{u:04x}"));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn write_json(v: &Value, indent: Option<usize>, ascii: bool, depth: usize, out: &mut String) {
    let line = |out: &mut String, depth: usize| {
        if let Some(n) = indent {
            out.push('\n');
            out.push_str(&" ".repeat(n * depth));
        }
    };
    let between = if indent.is_some() { "," } else { ", " };
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) if n.is_f64() => out.push_str(&float_text(n.as_f64().unwrap_or(0.0))),
        Value::Number(n) => out.push_str(&n.to_string()),
        Value::String(s) => text_json(s, ascii, out),
        Value::Array(a) if a.is_empty() => out.push_str("[]"),
        Value::Array(a) => {
            out.push('[');
            for (k, x) in a.iter().enumerate() {
                if k > 0 {
                    out.push_str(between);
                }
                line(out, depth + 1);
                write_json(x, indent, ascii, depth + 1, out);
            }
            line(out, depth);
            out.push(']');
        }
        Value::Object(o) if o.is_empty() => out.push_str("{}"),
        Value::Object(o) => {
            let mut keys: Vec<&String> = o.keys().collect();
            keys.sort();
            out.push('{');
            for (k, key) in keys.into_iter().enumerate() {
                if k > 0 {
                    out.push_str(between);
                }
                line(out, depth + 1);
                text_json(key, ascii, out);
                out.push_str(": ");
                write_json(&o[key], indent, ascii, depth + 1, out);
            }
            line(out, depth);
            out.push('}');
        }
    }
}

/// A value as JSON with its keys sorted: on one line with every character past ASCII
/// escaped (what a digest is taken of), or indented by `indent` with the characters as
/// they are (what a file holds). Numbers are written as title files have always had
/// them ("1e-05", "1e+16"), so a digest kept by an earlier version still matches.
pub fn sorted_json(v: &Value, indent: Option<usize>) -> String {
    let mut out = String::new();
    write_json(v, indent, indent.is_none(), 0, &mut out);
    out
}

/// SHA-1, in hex.
pub fn sha1(data: &[u8]) -> String {
    let mut h: [u32; 5] = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0];
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&((data.len() as u64) * 8).to_be_bytes());
    for block in msg.chunks(64) {
        let mut w = [0u32; 80];
        for (k, word) in block.chunks(4).enumerate() {
            w[k] = u32::from_be_bytes([word[0], word[1], word[2], word[3]]);
        }
        for k in 16..80 {
            w[k] = (w[k - 3] ^ w[k - 8] ^ w[k - 14] ^ w[k - 16]).rotate_left(1);
        }
        let [mut a, mut b, mut c, mut d, mut e] = h;
        for (k, word) in w.iter().enumerate() {
            let (f, key) = match k / 20 {
                0 => ((b & c) | (!b & d), 0x5A827999),
                1 => (b ^ c ^ d, 0x6ED9EBA1),
                2 => ((b & c) | (b & d) | (c & d), 0x8F1BBCDC),
                _ => (b ^ c ^ d, 0xCA62C1D6u32),
            };
            let t = a.rotate_left(5).wrapping_add(f).wrapping_add(e).wrapping_add(key).wrapping_add(*word);
            (e, d, c, b, a) = (d, c, b.rotate_left(30), a, t);
        }
        for (x, y) in h.iter_mut().zip([a, b, c, d, e]) {
            *x = x.wrapping_add(y);
        }
    }
    h.iter().map(|x| format!("{x:08x}")).collect()
}

/// A document as its file holds it: indented, keys sorted (reads and compares well).
pub fn text_of(doc: &Value) -> String {
    sorted_json(doc, Some(2)) + "\n"
}

/// What a document is known by, to tell whether it or its file changed.
pub fn digest(doc: &Value) -> String {
    sha1(sorted_json(doc, None).as_bytes())
}

/// What a title and its file do when brought together.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Together {
    /// The file is not there, or is as this machine left it: the clip's goes out.
    Write,
    /// They say the same (`remember`: the digest kept is not theirs yet).
    Same { remember: bool },
    /// Only the file changed (elsewhere): taken into the clip.
    Take,
    /// Changed here and elsewhere, or never seen here and different: the clip's is
    /// kept, the file's saved beside it.
    Both,
}

/// `mine` the clip's digest, `theirs` the file's (None: no file, or not a title),
/// `known` what this machine last wrote or read.
pub fn together(mine: &str, theirs: Option<&str>, known: Option<&str>) -> Together {
    match theirs {
        None => Together::Write,
        Some(t) if t == mine => Together::Same { remember: known != Some(mine) },
        Some(t) if Some(t) == known => Together::Write,
        Some(_) if Some(mine) == known => Together::Take,
        Some(_) => Together::Both,
    }
}

/// What Together says, as SyncTitleFiles answers it.
pub fn together_word(t: Together) -> &'static str {
    match t {
        Together::Write => "written",
        Together::Same { .. } => "same",
        Together::Take => "taken",
        Together::Both => "both",
    }
}

/// The first of "<stem>.ebtitle", "<stem> 2.ebtitle"... that `taken` does not have.
pub fn free_name(stem: &str, taken: &dyn Fn(&str) -> bool) -> String {
    let mut made = stem.to_string();
    let mut n = 2;
    while taken(&format!("{made}{EXT}")) {
        made = format!("{stem} {n}");
        n += 1;
    }
    made + EXT
}

/// The first of "Title 1", "Title 2"... that no clip is named.
pub fn untitled(names: &std::collections::HashSet<String>) -> String {
    (1..).map(|n| tx!("Title {n}").shown()).find(|n| !names.contains(n)).expect("a number not taken")
}

/// A new title's document: one line of text, centered.
pub fn new_doc(name: &str, content: &str) -> Value {
    json!({"version": 1, "name": name, "canvas": {"aspect": [16, 9]}, "layers": [{
        "type": "text", "id": "text1", "content": if content.is_empty() { name } else { content },
        "style": {"font_family": SANS, "font_weight": 700, "size": 0.08},
        "transform": {"anchor": "center", "position": [0.0, 0.0]}, "fill": "#ffffff",
        "shadow": {"offset": [0.003, -0.003], "blur": 0.006, "opacity": 0.5}}]})
}

// Presets.

/// The built-in presets, in the order they are listed: each one's fields in order, and
/// its document with the fields at their defaults.
fn built_in() -> &'static Vec<(Vec<String>, Value)> {
    static BUILT: OnceLock<Vec<(Vec<String>, Value)>> = OnceLock::new();
    BUILT.get_or_init(|| {
        let all: Vec<Value> = serde_json::from_str(include_str!("title_presets.json")).expect("the built-in presets are JSON");
        all.into_iter().map(|p| (p["fields"].as_array().into_iter().flatten().filter_map(|f| f.as_str().map(str::to_owned)).collect(), p["doc"].clone())).collect()
    })
}

/// The text and title script examples the script editor starts from: {"text": [[name,
/// code]], "title": [[name, code]]}.
pub fn script_examples() -> &'static Value {
    static EXAMPLES: OnceLock<Value> = OnceLock::new();
    EXAMPLES.get_or_init(|| serde_json::from_str(include_str!("title_script_examples.json")).expect("the script examples are JSON"))
}

/// The saved presets in `folder` (.ebtitle files), by file name: ("saved:<name>", its
/// document).
pub fn saved(folder: &Path) -> Vec<(String, Value)> {
    let mut names: Vec<String> = std::fs::read_dir(folder).into_iter().flatten().flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(EXT)).collect();
    names.sort();
    let mut out = Vec::new();
    for n in names {
        let Some(mut d) = std::fs::read_to_string(folder.join(&n)).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()).filter(Value::is_object) else { continue };
        let stem = &n[..n.len() - EXT.len()];
        let key = format!("saved:{stem}");
        if !d["preset"].is_object() {
            d["preset"] = json!({});
        }
        let p = &mut d["preset"];
        p["name"] = key.clone().into();
        if p["group"].as_str().is_none_or(str::is_empty) {
            p["group"] = "Saved".into();
        }
        if p.get("title").is_none() {
            p["title"] = stem.into();
        }
        out.push((key, d));
    }
    out
}

fn fields_of(doc: &Value, order: Option<&[String]>) -> Vec<Value> {
    let Some(params) = doc["params"].as_object() else { return Vec::new() };
    let keys: Vec<&String> = match order {
        Some(o) => o.iter().filter(|k| params.contains_key(*k)).collect(),
        None => params.keys().collect(),
    };
    keys.into_iter()
        .map(|k| {
            let p = &params[k];
            json!({"key": k, "type": p["type"], "label": p.get("label").cloned().unwrap_or_else(|| k.clone().into()), "default": p["default"]})
        })
        .collect()
}

/// Every preset, built-in then saved: [{"name", "title", "group", "about", "saved",
/// "fields": [{"key", "type", "label", "default"}]}].
pub fn presets(folder: &Path) -> Vec<Value> {
    let row = |d: &Value, order: Option<&[String]>, saved: bool| {
        let p = &d["preset"];
        let s = |k: &str| p[k].as_str().unwrap_or("").to_string();
        json!({"name": s("name"), "title": s("title"), "group": s("group"), "about": s("about"), "saved": saved, "fields": fields_of(d, order)})
    };
    built_in().iter().map(|(order, d)| row(d, Some(order), false)).chain(saved(folder).iter().map(|(_, d)| row(d, None, true))).collect()
}

/// A preset's document, its fields at their defaults.
pub fn document(name: &str, folder: &Path) -> Result<Value> {
    if let Some((_, d)) = built_in().iter().find(|(_, d)| d["preset"]["name"] == name) {
        return Ok(d.clone());
    }
    let mut kept = saved(folder);
    match kept.iter().position(|(k, _)| k == name) {
        Some(k) => Ok(kept.swap_remove(k).1),
        None => {
            let all: Vec<String> = built_in().iter().map(|(_, d)| d["preset"]["name"].as_str().unwrap_or("").to_string()).chain(kept.into_iter().map(|(k, _)| k)).collect();
            bail!(tx!("no preset {name:?} (presets: {presets})", presets = all.join(", ")))
        }
    }
}

/// A title as the preset `name` (a file's name already) keeps it: its fields, if it has
/// any, kept.
pub fn as_preset(doc: &Value, name: &str, group: &str) -> Value {
    let mut d = doc.clone();
    d["preset"] = json!({"name": format!("saved:{name}"), "title": name, "group": if group.is_empty() { "Saved" } else { group }, "about": doc["preset"]["about"].as_str().unwrap_or("")});
    d
}

fn layer_mut<'a>(layers: &'a mut Value, id: &str) -> Option<&'a mut Value> {
    for l in layers.as_array_mut()? {
        if l["id"] == id {
            return Some(l);
        }
        if l.get("children").is_some()
            && let Some(got) = layer_mut(&mut l["children"], id)
        {
            return Some(got);
        }
    }
    None
}

fn set_bound(doc: &mut Value, path: &str, value: Value) -> Result<()> {
    let parts: Vec<&str> = path.split('.').collect();
    ensure!(parts[0] == "layers" && parts.len() >= 2, tx!("a field binds to layers.<id>..., not {path:?}"));
    let mut cur = layer_mut(&mut doc["layers"], parts[1]).ok_or_else(|| anyhow!(tx!("no layer {parts:?} for {path:?}", parts = parts[1])))?;
    if parts.len() == 2 {
        return Ok(());
    }
    for p in &parts[2..parts.len() - 1] {
        if !cur.is_object() {
            bail!(tx!("{path:?} goes through something that holds no fields"));
        }
        if !cur[*p].is_object() {
            cur[*p] = json!({});
        }
        cur = &mut cur[*p];
    }
    ensure!(cur.is_object(), tx!("{path:?} goes through something that holds no fields"));
    cur[parts[parts.len() - 1]] = value;
    Ok(())
}

fn round3(x: f64) -> f64 {
    format!("{x:.3}").parse().unwrap_or(x)
}

/// Every keyframe and animator key's frame times `factor`.
fn stretch(layers: &mut Value, factor: f64) {
    fn keys(m: &mut Value, factor: f64) {
        for (_, arr) in m.as_object_mut().into_iter().flatten() {
            for k in arr.as_array_mut().into_iter().flatten() {
                if let Some(t) = k.get("t").and_then(Value::as_f64) {
                    k["t"] = round3(t * factor).into();
                }
            }
        }
    }
    for l in layers.as_array_mut().into_iter().flatten() {
        if l.get("keyframes").is_some() {
            keys(&mut l["keyframes"], factor);
        }
        if l.get("animators").is_some() {
            for an in l["animators"].as_array_mut().into_iter().flatten() {
                if an.get("keyframes").is_some() {
                    keys(&mut an["keyframes"], factor);
                }
            }
        }
        if l.get("children").is_some() {
            stretch(&mut l["children"], factor);
        }
    }
}

fn plain(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::Number(n) if n.is_f64() => float_text(n.as_f64().unwrap_or(0.0)),
        other => other.to_string(),
    }
}

fn number(v: &Value) -> Option<f64> {
    v.as_f64().or_else(|| v.as_str().and_then(|s| s.trim().parse().ok()))
}

fn is_color(v: &Value) -> bool {
    v.as_str().is_some_and(|s| s.starts_with('#') && matches!(s.len(), 7 | 9) && s[1..].chars().all(|c| c.is_ascii_hexdigit()))
}

/// Title `doc` (made from a preset) with fields `values` ({field: value}) set where
/// they bind, all else as it is; an unknown field is refused.
pub fn fill(doc: &mut Value, values: &Value) -> Result<()> {
    let Some(values) = values.as_object() else {
        ensure!(values.is_null(), tx!("the fields are {{field: value}}"));
        return Ok(());
    };
    for (key, v) in values {
        let p = doc["params"].get(key).cloned().ok_or_else(|| anyhow!(tx!("no field {key:?} (fields: {fields})", fields = doc["params"].as_object().map(|m| m.keys().cloned().collect::<Vec<_>>().join(", ")).unwrap_or_default())))?;
        let kind = p["type"].as_str().unwrap_or("");
        let label = p["label"].as_str().unwrap_or(key);
        let binds: Vec<String> = match &p["bind"] {
            Value::Array(a) => a.iter().filter_map(|b| b.as_str().map(str::to_owned)).collect(),
            b => b.as_str().map(str::to_owned).into_iter().collect(),
        };
        let truthy = |v: &Value| number(v).filter(|x| *x != 0.0);
        let kept = match kind {
            "speed" => {
                let old = truthy(&p["value"]).or_else(|| truthy(&p["default"])).unwrap_or(1.0);
                let new = number(v).ok_or_else(|| anyhow!(tx!("{label}: a number of frames, not {v}")))?.max(1.0);
                stretch(&mut doc["layers"], new / old);
                json!(new)
            }
            "credits" => {
                let text = plain(v);
                let style = if doc["preset"]["name"] == "single_roll" { "stacked" } else { "columns" };
                for b in &binds {
                    if let Some(roll) = b.split('.').nth(1).and_then(|id| layer_mut(&mut doc["layers"], id)) {
                        roll["children"] = credits_layers(&text, style).into();
                    }
                }
                text.into()
            }
            _ => {
                ensure!(kind != "color" || is_color(v), tx!("{label}: a color like \"#2e6fd9\", not {v}"));
                for b in &binds {
                    set_bound(doc, b, if kind == "text" { plain(v).into() } else { v.clone() })?;
                }
                v.clone()
            }
        };
        doc["params"][key]["value"] = kept;
    }
    Ok(())
}

// Credits.

/// The lines of a text as they are counted: ended by any line end, a form feed or a
/// separator among them.
fn lines_of(src: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut chars = src.char_indices().peekable();
    while let Some((k, c)) = chars.next() {
        if matches!(c, '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}') {
            out.push(&src[start..k]);
            let mut next = k + c.len_utf8();
            if c == '\r' && chars.peek().is_some_and(|(_, n)| *n == '\n') {
                chars.next();
                next += 1;
            }
            start = next;
        }
    }
    if start < src.len() {
        out.push(&src[start..]);
    }
    out
}

struct Line<'a> {
    family: &'a str,
    size: f64,
    weight: u32,
    at: [f64; 2],
    anchor: &'a str,
    fill: &'a str,
    tracking: Option<f64>,
    upper: bool,
    align: Option<&'a str>,
}

fn text_layer(id: String, content: &str, l: Line) -> Value {
    let mut style = json!({"font_family": l.family, "font_weight": l.weight, "size": l.size});
    if let Some(t) = l.tracking {
        style["tracking"] = t.into();
    }
    if l.upper {
        style["case"] = "upper".into();
    }
    let mut layer = json!({"type": "text", "id": id, "content": content, "style": style, "transform": {"anchor": l.anchor, "position": l.at}, "fill": l.fill});
    if let Some(a) = l.align {
        layer["paragraph"] = json!({"align": a});
    }
    layer
}

/// A roll's lines from credits text: "Role | Name" (or "Role: Name") a credit,
/// "# Heading" a heading, a name alone on its line centered, an empty line a gap,
/// "[path/to/logo.png]" a picture ("[logo.svg 0.15]" sets its height, a part of the
/// frame's, else 0.12). `style`: "columns" (role left of the middle, name right) or
/// "stacked" (role small above its name, centered).
pub fn credits_layers(src: &str, style: &str) -> Vec<Value> {
    static PICTURE: OnceLock<regex::Regex> = OnceLock::new();
    static CREDIT: OnceLock<regex::Regex> = OnceLock::new();
    let picture = PICTURE.get_or_init(|| regex::Regex::new(r"(?i)^\[(.+?\.(?:png|jpe?g|svgz?))(?:\s+(\d*\.?\d+))?\]$").expect("a pattern"));
    let credit = CREDIT.get_or_init(|| regex::Regex::new(r"^(.*?)\s*(?:\||:)\s*(.+)$").expect("a pattern"));
    let white = "#ffffff";
    let base = Line { family: SANS, size: 0.04, weight: 600, at: [0.0, 0.0], anchor: "top", fill: white, tracking: None, upper: false, align: None };
    let (mut out, mut y) = (Vec::new(), 0.0f64);
    for (k, raw) in lines_of(src).into_iter().enumerate() {
        let (line, n) = (raw.trim(), k + 1);
        if line.is_empty() {
            y -= 0.05;
            continue;
        }
        if let Some(pic) = picture.captures(line) {
            let h = pic.get(2).and_then(|m| m.as_str().parse::<f64>().ok()).unwrap_or(0.12);
            y -= 0.02;
            out.push(json!({"type": "image", "id": format!("c{n}p"), "src": pic[1].trim(), "height": h, "transform": {"anchor": "top", "position": [0.0, y]}}));
            y -= h + 0.05;
            continue;
        }
        if line.starts_with('#') {
            y -= 0.03;
            out.push(text_layer(format!("c{n}h"), line.trim_start_matches('#').trim(), Line { family: SERIF, size: 0.05, weight: 500, at: [0.0, y], ..base }));
            y -= 0.1;
            continue;
        }
        match credit.captures(line).filter(|m| !m[1].is_empty()) {
            Some(m) if style == "stacked" => {
                out.push(text_layer(format!("c{n}r"), &m[1], Line { size: 0.026, weight: 400, at: [0.0, y], fill: "#cfcfcf", tracking: Some(0.12), upper: true, ..base }));
                out.push(text_layer(format!("c{n}n"), &m[2], Line { at: [0.0, y - 0.035], ..base }));
                y -= 0.11;
            }
            Some(m) => {
                out.push(text_layer(format!("c{n}r"), &m[1], Line { size: 0.03, weight: 400, at: [-0.02, y], anchor: "top_right", fill: "#cfcfcf", align: Some("right"), ..base }));
                out.push(text_layer(format!("c{n}n"), &m[2], Line { size: 0.034, at: [0.02, y], anchor: "top_left", ..base }));
                y -= 0.058;
            }
            None => {
                out.push(text_layer(format!("c{n}n"), line, Line { at: [0.0, y], ..base }));
                y -= 0.07;
            }
        }
    }
    out
}

/// A table's rows: cells apart by `sep`, a cell in double quotes holding anything (a
/// quote in it doubled).
fn rows_of(raw: &str, sep: char) -> Vec<Vec<String>> {
    let (mut rows, mut row, mut cell) = (Vec::new(), Vec::new(), String::new());
    let (mut quoted, mut any) = (false, false);
    let mut chars = raw.chars().peekable();
    while let Some(c) = chars.next() {
        if quoted {
            match c {
                '"' if chars.peek() == Some(&'"') => {
                    chars.next();
                    cell.push('"');
                }
                '"' => quoted = false,
                c => cell.push(c),
            }
            continue;
        }
        match c {
            '"' if cell.is_empty() => {
                quoted = true;
                any = true;
            }
            c if c == sep => {
                row.push(std::mem::take(&mut cell));
                any = true;
            }
            '\n' | '\r' => {
                if c == '\r' && chars.peek() == Some(&'\n') {
                    chars.next();
                }
                if any || !cell.is_empty() {
                    row.push(std::mem::take(&mut cell));
                }
                rows.push(std::mem::take(&mut row));
                any = false;
            }
            c => cell.push(c),
        }
    }
    if any || !cell.is_empty() {
        row.push(cell);
    }
    if !row.is_empty() {
        rows.push(row);
    }
    rows
}

/// Credits text (the lines a "credits" field takes) from a file's text: a text file as
/// it is; a table (a .csv or .tsv name, or a comma or tab in most of its lines) a row
/// at a time: two cells or more a credit ("Role | Name", the rest of the cells
/// joined), one cell a name or a "# Heading", an empty row a gap.
pub fn credits_text(raw: &str, file_name: &str) -> String {
    let raw = raw.strip_prefix('\u{feff}').unwrap_or(raw);
    let lines = lines_of(raw);
    let sep = if lines.iter().filter(|l| l.contains('\t')).count() * 2 > lines.len() { '\t' } else { ',' };
    let lower = file_name.to_lowercase();
    let filled = lines.iter().filter(|l| !l.trim().is_empty()).count().max(1);
    let tabular = lower.ends_with(".csv") || lower.ends_with(".tsv") || lines.iter().filter(|l| l.contains(sep)).count() * 2 > filled;
    if !tabular {
        return lines.iter().map(|l| l.trim_end()).collect::<Vec<_>>().join("\n").trim_matches('\n').to_string();
    }
    let mut out = Vec::new();
    for row in rows_of(raw, sep) {
        let mut cells: Vec<&str> = row.iter().map(|c| c.trim()).collect();
        while cells.last().is_some_and(|c| c.is_empty()) {
            cells.pop();
        }
        out.push(match cells.as_slice() {
            [] => String::new(),
            [one] => one.to_string(),
            [first, rest @ ..] => {
                let names = rest.iter().filter(|c| !c.is_empty()).copied().collect::<Vec<_>>().join(", ");
                if first.is_empty() { names } else { format!("{first} | {names}") }
            }
        });
    }
    out.join("\n").trim_matches('\n').to_string()
}

// Scripts (python/title_script_worker.py runs them; what it worked out is kept in the
// title, and only that is read when the title is drawn).

fn walk<'a>(layers: &'a Value, at: String, f: &mut dyn FnMut(&'a Value, &str)) {
    for (k, l) in layers.as_array().into_iter().flatten().enumerate() {
        let here = format!("{at}/{k}");
        f(l, &here);
        walk(&l["children"], format!("{here}/children"), f);
    }
}

/// Where each script of `doc` is: a text layer's animator (a JSON pointer to it), or
/// the title's own ("/script" is where that one is kept).
fn scripts_at(doc: &Value) -> Vec<String> {
    let mut out = Vec::new();
    walk(&doc["layers"], "/layers".into(), &mut |l, at| {
        if l["type"] == "text" {
            for (k, an) in l["animators"].as_array().into_iter().flatten().enumerate() {
                if an["script"]["code"].as_str().is_some_and(|c| !c.is_empty()) {
                    out.push(format!("{at}/animators/{k}"));
                }
            }
        }
    });
    if doc["script"]["code"].as_str().is_some_and(|c| !c.is_empty()) {
        out.push(String::new());
    }
    out
}

pub fn has_scripts(doc: &Value) -> bool {
    !scripts_at(doc).is_empty()
}

/// Every script in `doc` marked as from elsewhere: not run until the person runs it.
/// How many.
pub fn hold_scripts(doc: &mut Value) -> usize {
    let at = scripts_at(doc);
    for p in &at {
        if let Some(holder) = doc.pointer_mut(p) {
            holder["script"]["trusted"] = false.into();
        }
    }
    at.len()
}

/// How many of `doc`'s scripts wait for the person to run them.
pub fn held(doc: &Value) -> usize {
    let mut n = 0;
    walk(&doc["layers"], "/layers".into(), &mut |l, _| {
        if l["type"] == "text" {
            n += l["animators"].as_array().into_iter().flatten().filter(|an| an["script"]["trusted"] == false).count();
        }
    });
    n + (doc["script"]["trusted"] == false) as usize
}

/// A script to run.
pub struct Run {
    /// Where its holder is in the document (a JSON pointer; "" the document itself).
    pub at: String,
    /// What the worker is given.
    pub job: Value,
    /// What it is known by once run: its code, the text it runs over and the length.
    pub hash: String,
}

fn hash_of(parts: Value) -> String {
    sha1(sorted_json(&parts, None).as_bytes())[..16].to_string()
}

/// The scripts of `doc` to run over `length` frames at `fps`: those whose code, the
/// text they run over or the length changed since they last ran (all of them if
/// `force`), but never one held as from elsewhere. `units`: each text layer's
/// characters, words and lines by layer id (titler::units).
pub fn to_run(doc: &Value, units: &Value, length: i64, fps: f64, force: bool) -> Vec<Run> {
    let mut out = Vec::new();
    for at in scripts_at(doc) {
        if at.is_empty() {
            let script = &doc["script"];
            if script["trusted"] == false {
                continue;
            }
            let mut shape = Vec::new();
            walk(&doc["layers"], "/layers".into(), &mut |l, _| shape.push(json!([l["id"], l["type"]])));
            let hash = hash_of(json!([script["code"], script["seed"], shape, length, fps]));
            let baked = script["baked"].as_object().is_some_and(|b| !b.is_empty());
            if force || script["hash"] != hash.as_str() || !baked {
                out.push(Run { at, job: json!({"kind": "title", "code": script["code"], "seed": script["seed"], "doc": doc}), hash });
            }
            continue;
        }
        let Some(an) = doc.pointer(&at) else { continue };
        if an["script"]["trusted"] == false {
            continue;
        }
        let layer = at.rsplit_once("/animators/").and_then(|(l, _)| doc.pointer(l)).unwrap_or(&Value::Null);
        let lu = match &units[layer["id"].as_str().unwrap_or("")] {
            Value::Null => json!({}),
            u => u.clone(),
        };
        let hash = hash_of(json!([an["script"]["code"], an["unit"], an["seed"], lu, length, fps]));
        let baked = an["baked"].as_object().is_some_and(|b| !b.is_empty());
        if !force && an["script"]["hash"] == hash.as_str() && baked {
            continue;
        }
        out.push(Run { at, job: json!({"kind": "text", "code": an["script"]["code"], "name": an["name"], "layer": layer["id"], "unit": an["unit"], "seed": an["seed"], "units": lu}), hash });
    }
    out
}

/// What the worker said of a script taken into the document: what it worked out kept
/// with its hash, or why it failed (what it last worked out stays). The failure, if any:
/// {"where", "message", "line", "text"}.
pub fn ran(doc: &mut Value, run: &Run, said: &Value) -> Option<Value> {
    let holder = if run.at.is_empty() { Some(&mut *doc) } else { doc.pointer_mut(&run.at) }?;
    let script = holder["script"].as_object_mut()?;
    match said["error"].as_object() {
        Some(e) => {
            script.insert("error".into(), e.get("text").cloned().unwrap_or(Value::Null));
            Some(said["error"].clone())
        }
        None => {
            script.insert("hash".into(), run.hash.clone().into());
            script.remove("error");
            if run.at.is_empty() {
                script.insert("baked".into(), said["baked"].clone());
            } else {
                holder["baked"] = said["baked"].clone();
            }
            None
        }
    }
}

// Render roll.

/// Premultiplied 8-bit RGBA made straight in place: each color times 255 over its
/// alpha, rounded.
pub fn straight(rgba: &mut [u8]) {
    for px in rgba.chunks_exact_mut(4) {
        let a = px[3] as u32;
        if a == 0 {
            px[..3].fill(0);
        } else if a < 255 {
            for c in &mut px[..3] {
                *c = ((*c as u32 * 255 + a / 2) / a).min(255) as u8;
            }
        }
    }
}

/// Where title files' digests are remembered: {file path: digest}, as a map.
pub fn remembered(text: &str) -> Map<String, Value> {
    serde_json::from_str::<Value>(text).ok().and_then(|v| v.as_object().cloned()).unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn json_and_digest_as_title_files_have_them() {
        let doc: Value = serde_json::from_str(r#"{"a": 1.0, "b": [1e-05, 1.5e-07, 1e16, 123456789.125, 0.1, -0.0, 3, true, null], "z": {}, "é": "naïve   \"q\" \\ \n \u007f 😀"}"#).unwrap();
        let line = sorted_json(&doc, None);
        let u = |hex: &str| format!("\\u{hex}");
        assert_eq!(line, format!(r#"{{"a": 1.0, "b": [1e-05, 1.5e-07, 1e+16, 123456789.125, 0.1, -0.0, 3, true, null], "z": {{}}, "{}": "na{}ve {} \"q\" \\ \n {} {}{}"}}"#, u("00e9"), u("00ef"), u("2028"), u("007f"), u("d83d"), u("de00")));
        assert_eq!(digest(&doc), "30f1b27f6549e7dc0b768ec17631954b1809fad0");
        assert_eq!(
            sorted_json(&doc, Some(2)),
            "{\n  \"a\": 1.0,\n  \"b\": [\n    1e-05,\n    1.5e-07,\n    1e+16,\n    123456789.125,\n    0.1,\n    -0.0,\n    3,\n    true,\n    null\n  ],\n  \"z\": {},\n  \"é\": \"naïve \u{2028} \\\"q\\\" \\\\ \\n \u{7f} 😀\"\n}"
        );
        assert!(text_of(&doc).ends_with("}\n"));
        assert_eq!(serde_json::from_str::<Value>(&text_of(&doc)).unwrap(), doc);
    }

    #[test]
    fn sha1_known() {
        assert_eq!(sha1(b""), "da39a3ee5e6b4b0d3255bfef95601890afd80709");
        assert_eq!(sha1(b"abc"), "a9993e364706816aba3e25717850c26c9cd0d89d");
        assert_eq!(sha1(b"The quick brown fox jumps over the lazy dog"), "2fd4e1c67a2d28fced849ee1bb76e7391b93eb12");
    }

    #[test]
    fn a_title_and_its_file() {
        assert_eq!(together("m", None, Some("m")), Together::Write);
        assert_eq!(together("m", Some("m"), Some("m")), Together::Same { remember: false });
        assert_eq!(together("m", Some("m"), None), Together::Same { remember: true });
        assert_eq!(together("m2", Some("m"), Some("m")), Together::Write);
        assert_eq!(together("m", Some("t"), Some("m")), Together::Take);
        assert_eq!(together("m2", Some("t"), Some("m")), Together::Both);
        assert_eq!(together("m", Some("t"), None), Together::Both);
        let taken = |n: &str| n == "Lower third.ebtitle" || n == "Lower third 2.ebtitle";
        assert_eq!(free_name("Lower third", &taken), "Lower third 3.ebtitle");
        assert_eq!(free_name("Card", &taken), "Card.ebtitle");
        assert_eq!(untitled(&["Title 1".to_string(), "Title 3".to_string()].into_iter().collect()), "Title 2");
    }

    #[test]
    fn presets_listed_and_filled() {
        let none = Path::new("/nonexistent/title_presets");
        let all = presets(none);
        assert_eq!(all.len(), 13);
        assert_eq!(all[0]["name"], "lower_third_bar");
        assert_eq!(all[0]["fields"].as_array().unwrap().iter().map(|f| f["key"].as_str().unwrap()).collect::<Vec<_>>(), ["name", "role", "accent", "speed"]);
        assert_eq!(all[0]["fields"][3], json!({"key": "speed", "type": "speed", "label": "Frames to come in", "default": 20}));
        let mut d = document("lower_third_bar", none).unwrap();
        fill(&mut d, &json!({"name": "Dr Ana Ruiz", "accent": "#112233", "speed": 40})).unwrap();
        assert_eq!(d["layers"][1]["content"], "Dr Ana Ruiz");
        assert_eq!(d["layers"][0]["fill"], "#112233");
        assert_eq!(sorted_json(&d["layers"][0]["keyframes"], None), r#"{"transform.scale": [{"ease": "ease_out", "t": 0.0, "v": [0.0, 1.0]}, {"ease": "ease_out", "t": 24.0, "v": [1.0, 1.0]}]}"#);
        assert_eq!(sorted_json(&d["params"]["speed"]["value"], None), "40.0");
        assert_eq!(d["params"]["name"]["value"], "Dr Ana Ruiz");
        assert!(fill(&mut d, &json!({"accent": "blue"})).unwrap_err().to_string().contains("a color like"));
        assert!(fill(&mut d, &json!({"nope": 1})).unwrap_err().to_string().contains("no field"));
        assert!(document("nope", none).unwrap_err().to_string().contains("lower_third_bar"));
        // Two binds, one field.
        let mut two = document("interview_two", none).unwrap();
        fill(&mut two, &json!({"accent": "#00ff00"})).unwrap();
        assert_eq!((two["layers"][0]["fill"].as_str(), two["layers"][3]["fill"].as_str()), (Some("#00ff00"), Some("#00ff00")));
    }

    #[test]
    fn credits_as_the_built_in_rolls_have_them() {
        let none = Path::new("/nonexistent/title_presets");
        for name in ["end_credits", "single_roll"] {
            let was = document(name, none).unwrap();
            let example = was["params"]["credits"]["default"].clone();
            let mut d = was.clone();
            d["layers"][0]["children"] = json!([]);
            fill(&mut d, &json!({"credits": example})).unwrap();
            assert_eq!(sorted_json(&d["layers"][0]["children"], None), sorted_json(&was["layers"][0]["children"], None), "{name}");
        }
        let got = credits_layers("[logos/a b.PNG 0.2]\n\nA: B", "columns");
        assert_eq!(got[0]["src"], "logos/a b.PNG");
        assert_eq!(got[0]["height"], 0.2);
        assert_eq!((got[1]["id"].as_str(), got[1]["content"].as_str(), got[2]["content"].as_str()), (Some("c3r"), Some("A"), Some("B")));
    }

    #[test]
    fn credits_from_files() {
        assert_eq!(credits_text("\u{feff}# Cast  \nMara | Lena\n\n", "credits.txt"), "# Cast\nMara | Lena");
        assert_eq!(credits_text("Role,Name\n\"Director, of\",\"Jo \"\"JP\"\" Park\",Sam,\n\n# Crew\n,Alone\n", "c.csv"), "Role | Name\nDirector, of | Jo \"JP\" Park, Sam\n\n# Crew\nAlone");
        assert_eq!(credits_text("Editor\tRobin\nMusic\tChoir", "list.txt"), "Editor | Robin\nMusic | Choir");
    }

    #[test]
    fn scripts_held_and_chosen() {
        let mut d = json!({"layers": [{"type": "text", "id": "a", "content": "Hi", "animators": [{"name": "Wave", "unit": "chars", "script": {"code": "def animate(u, t): return None"}}]},
                                      {"type": "scroll", "id": "r", "children": [{"type": "text", "id": "b", "animators": [{"name": "plain"}]}]}],
                           "script": {"code": "def frame(t, title): return {}"}});
        assert!(has_scripts(&d) && held(&d) == 0);
        let units = json!({"a": {"chars": [{"index": 0, "text": "H", "bounds": [0.0, 0.0, 0.1, 0.1]}]}});
        let runs = to_run(&d, &units, 48, 24.0, false);
        assert_eq!(runs.iter().map(|r| r.at.as_str()).collect::<Vec<_>>(), ["/layers/0/animators/0", ""]);
        assert_eq!(runs[0].job["layer"], "a");
        assert!(ran(&mut d, &runs[0], &json!({"baked": {"unit": "chars", "from": 0, "values": {"opacity": [[1.0]]}}})).is_none());
        let failed = ran(&mut d, &runs[1], &json!({"error": {"where": "title script", "message": "boom", "line": 1, "text": "title script: line 1: boom"}})).unwrap();
        assert_eq!(failed["line"], 1);
        assert_eq!(d["script"]["error"], "title script: line 1: boom");
        // Run once, the text one is not run again; the failed one is; forced, both.
        assert_eq!(to_run(&d, &units, 48, 24.0, false).len(), 1);
        assert_eq!(to_run(&d, &units, 48, 24.0, true).len(), 2);
        assert_eq!(to_run(&d, &units, 60, 24.0, false).len(), 2);
        assert_eq!(hold_scripts(&mut d), 2);
        assert_eq!(held(&d), 2);
        assert!(to_run(&d, &units, 48, 24.0, true).is_empty());
        assert!(!has_scripts(&new_doc("Title 1", "")));
    }

    #[test]
    fn a_script_is_known_as_it_always_was() {
        // What title_scripts.bake kept for this script, text and length.
        let units = json!({"chars": [{"index": 0, "text": "H", "bounds": [0.0, 0.5, 0.25, 1.0]}]});
        assert_eq!(hash_of(json!(["code", "chars", null, units, 48, 24.0])), sha1(br#"["code", "chars", null, {"chars": [{"bounds": [0.0, 0.5, 0.25, 1.0], "index": 0, "text": "H"}]}, 48, 24.0]"#)[..16]);
    }

    #[test]
    fn premultiplied_made_straight() {
        let mut px = [100, 50, 0, 128, 9, 9, 9, 0, 7, 8, 9, 255];
        straight(&mut px);
        assert_eq!(px, [199, 100, 0, 128, 0, 0, 0, 0, 7, 8, 9, 255]);
    }
}
