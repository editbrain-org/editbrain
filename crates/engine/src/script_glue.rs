//! The Page: the project's script, each scene's takes lined up with its lines, and the
//! selections made of them.
//!
//! The project keeps one script, an object of kind `editbrain.script`: the scenes read
//! from it (script.rs) in `editbrain.script_scenes`, the file itself copied into the
//! project (`editbrain.script_file`) and where it came from (`editbrain.script_source`).
//! Each scene's takes are a bin of their own, never shown as a bin (`editbrain.scene_of`
//! names the script, `editbrain.scene` the scene; its contents are the takes), so only
//! the scene asked about is read. The script keeps which bin is each scene's
//! (`editbrain.scene_bins`: {scene: bin id}, a scene named by its number, else "#n", the
//! nth scene), so a scene keeps its takes through a new draft.
//!
//! A script file is read on a thread of its own (it may be on shared storage, and a PDF
//! is read by other programs), the command answered when the script is in. Takes are
//! lined up (align.rs) on a thread too, each kept with its scene's bin as it is done.
//!
//! The engine lines a scene's takes up by itself whenever what a line-up is made from
//! changes (`follow_auto_line_up`): takes added, a take's transcript made, fixed or come
//! from another machine (the word index says which media's changed), a new draft of the
//! script, an undo or redo, a project opened (and with it a better way of lining up).
//! Each such change marks the scenes it touches to be looked at; a scene is looked at
//! once things settle, not while the picture moves, and only the takes whose line-up is
//! not of what they now are are lined up, a scene's in one run. A run cancelled stops; it
//! is not started again until something that scene's line-up is made from changes.

use text::{tx, tx_later, txn};
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, Sender, TryRecvError};
use std::time::{Duration, Instant};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Map, Value, json};

use super::Controller;
use crate::align::{self, Said};
use crate::edit_list::{self as el, Of};
use crate::script::{self, PdfTool, Script};

const SCRIPT: &str = "editbrain.script";
const SCENES_PROP: &str = "editbrain.script_scenes";
const FILE_PROP: &str = "editbrain.script_file";
const SOURCE_PROP: &str = "editbrain.script_source";
/// In a scene, when the script is of more than one file: {"file", "kind", "name", "pages"}.
const SCENE_FILE: &str = "from";
const SCENE_BINS: &str = "editbrain.scene_bins";
const SCENE_OF: &str = "editbrain.scene_of";
const SCENE: &str = "editbrain.scene";
const BIN: &str = "editbrain.bin";
const CONTENTS: &str = "editbrain.contents";
const NAME: &str = "editbrain.name";
const CLIP: &str = "editbrain.clip";
const MULTICAM: &str = "editbrain.multicam";
/// On a scene's bin, a view value: {clip: {"sig", "passes"}}.
const PASSES_VIEW: &str = "page.passes";
/// On a scene's bin: {clip: {pass number: note}}.
const NOTES_PROP: &str = "editbrain.pass_notes";
/// On a scene's bin, a view value: the selections, in order.
const SELECTIONS_VIEW: &str = "page.selections";
/// On a scene's bin, a view value: what each take's speakers were when the script last
/// named them, {clip: signature}.
const NAMED_VIEW: &str = "page.named";
/// false: the engine does not name takes' speakers from the script by itself.
const SPEAKERS_PREF: &str = "transcript.speakers_from_script";
/// The share of a speech's words as written that makes it "nearly" (a percent).
const NEARLY_PREF: &str = "page.nearly";
/// The preference: how every scene's setups run across ("name", "start_left",
/// "start_right"), but for a scene with an order of its own.
const ORDER_PREF: &str = "page.order_setups";
/// On a scene's bin: [setup], the order the scene's setups were moved into by hand.
const ORDER_VIEW: &str = "page.setup_order";

/// A script being read: the command waiting for it.
pub struct ScriptAsk {
    rx: Receiver<Result<(Script, Option<Vec<u8>>)>>,
    load: v1::LoadScript,
    id: u64,
    client: u64,
    reply: Option<Sender<v1::ServerMessage>>,
}

/// A scene's takes being lined up on a thread.
pub struct LiningUp {
    scene: String,
    bin: u64,
    project: String,
    rx: Receiver<(u64, String, Vec<Value>)>,
    cancel: Arc<AtomicBool>,
    left: usize,
    /// Started by the engine itself, not asked for: it waits while the picture moves.
    auto: bool,
}

/// A scene's takes having their speakers named from the script, by the engine itself.
pub struct Naming {
    scene: String,
    project: String,
    rx: Receiver<Result<Value>>,
}

/// A take lined up with the script: who the script says speaks its words.
pub(super) struct ScriptedTake {
    bin: u64,
    clip: u64,
    /// Its line-up and its speakers as they are now.
    sig: String,
    /// (media key, [(first word, last word (of its transcript), the character)]).
    pub(super) stretches: Vec<(String, Vec<(usize, usize, String)>)>,
}

/// How long after the last change a scene marked is looked at: many changing at once (an
/// ingest's transcripts, a draft's scenes) are one run a scene.
const SETTLE: Duration = Duration::from_millis(300);
/// How often a scene marked is looked at, one at a time.
const LOOK_GAP: Duration = Duration::from_millis(20);
/// How many scenes the engine lines up at once by itself.
const AUTO_AT_ONCE: usize = 2;

/// What the engine keeps to line takes up by itself, for the project open.
#[derive(Default)]
pub struct AutoLineUp {
    project: String,
    /// Every scene to be looked at whose lines or takes are not as last looked at (a
    /// project opened, a draft loaded, an undo), once the script can be read.
    all: bool,
    /// The scenes to be looked at.
    due: BTreeSet<String>,
    /// When the last was marked, and the last looked at.
    since: Option<Instant>,
    looked: Option<Instant>,
    /// Each scene looked at: its takes' media keys, and its dialogue and takes as they were.
    media: BTreeMap<String, BTreeSet<String>>,
    shapes: BTreeMap<String, String>,
    /// A scene whose run was cancelled: the takes (clip, signature) it had still to do,
    /// started again only when that changes.
    cancelled: BTreeMap<String, BTreeSet<(u64, String)>>,
    /// Whether the picture moves, for the runs the engine started itself.
    moving: Arc<AtomicBool>,
}

/// A take still to be lined up: (clip, the signature of what it is made from, its words).
type Todo = Vec<(u64, String, Vec<Said>)>;

fn todo_marks(todo: &Todo) -> BTreeSet<(u64, String)> {
    todo.iter().map(|(c, sig, _)| (*c, sig.clone())).collect()
}

/// A scene's dialogue and takes, to tell whether they changed.
fn shape_of(lines: &[Value], takes: &[u64]) -> String {
    let dialogue: Vec<&str> = lines.iter().filter(|l| l["kind"] == "dialogue").map(|l| l["text"].as_str().unwrap_or("")).collect();
    blake3::hash(json!([dialogue, takes]).to_string().as_bytes()).to_hex()[..16].to_string()
}

fn scenes_of(obj: &Value) -> &[Value] {
    obj["props"][SCENES_PROP]["scenes"].as_array().map(Vec::as_slice).unwrap_or_default()
}

/// How a scene is named: its number, else "#n" (its place, from 1).
fn scene_key(sc: &Value, i: usize) -> String {
    sc["number"].as_str().filter(|n| !n.is_empty()).map_or_else(|| format!("#{}", i + 1), str::to_owned)
}

fn find_scene<'a>(scenes: &'a [Value], key: &str) -> Option<(usize, &'a Value)> {
    scenes.iter().enumerate().find(|(i, sc)| scene_key(sc, *i) == key)
}

/// The bin of scene `key`'s takes, or 0 if it has none yet.
fn scene_bin(obj: &Value, key: &str) -> u64 {
    obj["props"][SCENE_BINS][key].as_u64().unwrap_or(0)
}

fn lines_of(sc: &Value) -> &[Value] {
    sc["lines"].as_array().map(Vec::as_slice).unwrap_or_default()
}

/// A scene's lines as GetScript answers them: each dialogue line with where its words
/// are in its text ("spans": [[start, end]], in characters), those lining up counts
/// (a reading's "marks" name them by their place among these).
fn lines_with_spans(sc: &Value) -> Value {
    let mut lines = lines_of(sc).to_vec();
    for line in lines.iter_mut().filter(|l| l["kind"] == "dialogue") {
        let text: Vec<char> = line["text"].as_str().unwrap_or("").chars().collect();
        let mut spans = Vec::new();
        let mut k = 0;
        while k < text.len() {
            if text[k].is_whitespace() {
                k += 1;
                continue;
            }
            let start = k;
            while k < text.len() && !text[k].is_whitespace() {
                k += 1;
            }
            if !align::token(&text[start..k].iter().collect::<String>()).is_empty() {
                spans.push([start, k]);
            }
        }
        line["spans"] = json!(spans);
    }
    Value::Array(lines)
}

fn ids(v: &Value) -> Vec<u64> {
    v.as_array().into_iter().flatten().filter_map(Value::as_u64).collect()
}

/// A scene number as it sorts: 4 before 16, 16A after 16.
fn natural(number: &str) -> Vec<(u64, String)> {
    let mut out: Vec<(u64, String)> = Vec::new();
    let mut digits = None;
    for c in number.chars() {
        if digits != Some(c.is_ascii_digit()) {
            digits = Some(c.is_ascii_digit());
            out.push((0, String::new()));
        }
        out.last_mut().unwrap().1.extend(c.to_lowercase());
    }
    for part in &mut out {
        if let Ok(n) = part.1.parse() {
            *part = (n, String::new());
        } else {
            part.0 = u64::MAX;
        }
    }
    out
}

/// Whether a file loaded over a script adds to it or is a new draft of it. A new draft
/// has the scenes the script has (every numbered one, by number); a file of other
/// scenes, or of some of them (a scene's pages on their own, a reel) is more of the
/// same script.
fn adds_to(old: &[Value], new: &[Value]) -> bool {
    let numbers = |scenes: &[Value]| -> BTreeSet<String> { scenes.iter().filter_map(|s| s["number"].as_str()).filter(|n| !n.is_empty()).map(str::to_owned).collect() };
    let (have, come) = (numbers(old), numbers(new));
    !have.is_empty() && !come.is_empty() && !have.is_subset(&come)
}

/// On a clip: which of its name and its sound file its slate is read from, once chosen
/// (SetSlateFrom): {"from": "name"}, or {"from": "sound", "scene", "take"} with what
/// the file said then.
const SLATE_FROM: &str = "editbrain.slate_from";

/// Whether a name's reading (scene, setup, take; its setup as the Page has it) agrees
/// with what the recorder was told. The recorder's scene may be the scene, the setup or
/// the slate's number, written its own way ("2A/5" for "2A_5"), and a part it was not
/// told does not disagree; takes agree as numbers ("03" is 3), the name's take as its
/// slate reads it or as the Page has it (the number it ends with).
fn slate_agrees(read: &(String, String, String), page_setup: &str, page_take: &str, scene: &str, take: &str) -> bool {
    let plain = |t: &str| t.chars().filter(|c| c.is_ascii_alphanumeric()).collect::<String>().to_uppercase();
    let number = |t: &str| t.chars().skip_while(|c| !c.is_ascii_digit()).take_while(char::is_ascii_digit).collect::<String>().parse::<u64>().ok();
    let (said_scene, said_setup, said_take) = read;
    let slate = page_setup.rsplit(['_', '-', ' ', '/']).next().unwrap_or("");
    let scene_ok = scene.is_empty() || [said_scene.as_str(), said_setup.as_str(), page_setup, slate].iter().any(|n| plain(n) == plain(scene));
    let take_ok = take.is_empty() || [said_take.as_str(), page_take].iter().any(|t| !t.is_empty() && number(t) == number(take));
    scene_ok && take_ok
}

/// (setup, take) from a take's name, for the Page's columns. Where the project's slates
/// read it their own way (slates.rs: a slate's number, the production's pattern), by
/// that. Else the take is the number the name ends with: "36A-2" is ("36A", "2"), and
/// "2A_4_3PU (synced)" ("2A_4", "3PU"), what follows in brackets not read. No take's
/// number: (name, "1").
fn setup_of(name: &str) -> (String, String) {
    static SETUP: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| regex::Regex::new(r"^(.*\S)\s*[-_ ]\s*(\d+[A-Za-z]{0,3})$").expect("the setup pattern"));
    if let Some(own) = crate::slates::current().page(name) {
        return own;
    }
    let name = crate::slates::slated_name(name);
    match SETUP.captures(name) {
        Some(m) => (m[1].to_string(), m[2].to_string()),
        None => (if name.is_empty() { "?".to_string() } else { name.to_string() }, "1".to_string()),
    }
}

/// The first line a pass says (said, changed or stopped in; where it says none, the
/// first it covers).
fn pass_start(p: &Value) -> Option<u64> {
    let said = p["lines"].as_object().and_then(|ls| ls.iter().filter(|(_, r)| r["status"] != "skipped").filter_map(|(n, _)| n.parse::<u64>().ok()).min());
    said.or_else(|| p["covers"][0].as_u64().filter(|n| *n > 0))
}

/// A scene's setups in the order they run across: `own` (moved into by hand) first when
/// the scene has one, the rest after; else, and for the rest, by name ("name": 1A, 1B …
/// 2A), or by the first line any take of the setup says, the earliest first
/// ("start_left") or last ("start_right"). Setups starting at the same line are in name
/// order either way, and one that says no line yet is at the end away from the earliest.
fn setups_in_order(takes: &[Value], by: &str, own: &[String]) -> Vec<String> {
    let mut start: std::collections::BTreeMap<String, Option<u64>> = std::collections::BTreeMap::new();
    for t in takes {
        let Some(setup) = t["setup"].as_str() else { continue };
        let first = t["passes"].as_array().and_then(|ps| ps.iter().filter_map(pass_start).min());
        let at = start.entry(setup.to_string()).or_default();
        *at = match (*at, first) {
            (Some(a), Some(b)) => Some(a.min(b)),
            (a, b) => a.or(b),
        };
    }
    let mut order: Vec<String> = start.keys().cloned().collect();
    order.sort_by_key(|s| natural(s));
    if by != "name" {
        let late = by == "start_right";
        // Stable: setups level with each other keep their name order.
        order.sort_by_key(|s| {
            let at = start[s].unwrap_or(u64::MAX);
            if late { u64::MAX - at } else { at }
        });
    }
    let mut out: Vec<String> = own.iter().filter(|s| start.contains_key(*s)).cloned().collect();
    out.dedup();
    let had: std::collections::HashSet<String> = out.iter().cloned().collect();
    out.extend(order.into_iter().filter(|s| !had.contains(s)));
    out
}

/// What a kept line-up was made from: the take's words, the scene's dialogue (a new
/// draft of the script lines it up again) and the aligner's version.
fn words_sig(words: &[(String, bool, i64)], lines: &[Value]) -> String {
    let dialogue: Vec<&str> = lines.iter().filter(|l| l["kind"] == "dialogue").map(|l| l["text"].as_str().unwrap_or("")).collect();
    let made_from = json!([align::VERSION, dialogue, words]).to_string();
    blake3::hash(made_from.as_bytes()).to_hex()[..16].to_string()
}

/// A take's words: all of them as the signature takes them, and those said as lining up
/// does.
struct TakeWords {
    all: Vec<(String, bool, i64)>,
    said: Vec<Said>,
    /// Each row's word in its transcript: (media key, index).
    at: Vec<(String, usize)>,
    /// Who speaks each row, by name, as its transcript has it now.
    voices: Vec<Option<String>>,
}

impl Controller {
    fn set_prop(&mut self, target: u64, key: &str, value: Option<Value>) -> Result<()> {
        self.sub(K::SetProperty(v1::SetProperty { target, key: key.into(), remove: value.is_none(), value_json: value.map(|v| v.to_string()).unwrap_or_default() }))?;
        Ok(())
    }

    fn objects_json(&mut self, kinds: &[&str], ids: &[u64]) -> Result<Vec<Value>> {
        if kinds.is_empty() && ids.is_empty() {
            return Ok(Vec::new());
        }
        let kinds: Vec<String> = kinds.iter().map(|k| k.to_string()).collect();
        Ok(serde_json::from_str(&self.editing.objects(&kinds, ids)?.json)?)
    }

    /// The project's script object, the newest if there were ever two.
    fn the_script(&mut self) -> Result<Option<Value>> {
        Ok(self.objects_json(&[SCRIPT], &[])?.into_iter().max_by_key(|o| o["id"].as_u64()))
    }

    /// The script's scenes as read from it; None: the project has no script.
    pub(super) fn script_scenes(&mut self) -> Result<Option<Vec<Value>>> {
        Ok(self.the_script()?.map(|obj| scenes_of(&obj).to_vec()))
    }

    /// The script and scene `key` of it: (the script, the scene's place, the scene).
    fn script_scene(&mut self, key: &str) -> Result<(Value, usize, Value)> {
        let obj = self.the_script()?.ok_or_else(|| anyhow!(tx!("load the script first")))?;
        let (place, sc) = find_scene(scenes_of(&obj), key).map(|(i, sc)| (i, sc.clone())).ok_or_else(|| anyhow!(tx!("the script has no scene {key}")))?;
        Ok((obj, place, sc))
    }

    /// A bin's object, read or not.
    fn bin_object(&mut self, bin: u64) -> Result<Option<Value>> {
        Ok(if bin == 0 { None } else { self.objects_json(&[], &[bin])?.into_iter().next() })
    }

    /// Scene `key`'s takes (clip ids), its bin read for them: only the scene asked for.
    fn takes_of(&mut self, obj: &Value, key: &str) -> Result<Vec<u64>> {
        Ok(self.bin_object(scene_bin(obj, key))?.map(|b| ids(&b["props"][CONTENTS])).unwrap_or_default())
    }

    fn names_of(&mut self, clips: &[u64]) -> Result<BTreeMap<u64, String>> {
        Ok(self.objects_json(&[], clips)?.iter().filter_map(|o| Some((o["id"].as_u64()?, o["props"][NAME].as_str().filter(|n| !n.is_empty())?.to_string()))).collect())
    }

    // The script.

    /// Whether finding the project's script waits for bins not read (the background's
    /// reading of every bin).
    pub(super) fn script_needs_bins(&mut self) -> bool {
        self.the_script().is_err_and(|e| e.is::<crate::editing::NeedsAllBins>())
    }

    /// LoadScript given to a thread that reads it (finish_scripts answers it), or
    /// answered at once when it is refused.
    pub(super) fn start_script(&mut self, l: &v1::LoadScript, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) {
        let asked = (|| {
            ensure!(l.path.is_empty() != l.text.trim().is_empty(), tx!("name a script file, or give the script's text"));
            ensure!(matches!(l.how.as_str(), "" | "add" | "replace"), tx!("how is \"add\" or \"replace\", not \"{how}\"", how = l.how));
            let tool = PdfTool::named(&l.pdf_tool)?;
            if !l.dry_run {
                self.editing.model()?;
            }
            let (tx, rx) = std::sync::mpsc::channel();
            let (path, text) = (l.path.clone(), l.text.clone());
            let ocr = !l.no_ocr;
            std::thread::Builder::new().name("read script".into()).spawn(move || {
                let got = if path.is_empty() { script::read_text(&text).map(|s| (s, None)) } else { script::read_file(Path::new(&path), ocr, tool).map(|(s, data)| (s, Some(data))) };
                let _ = tx.send(got);
            })?;
            Ok(rx)
        })();
        match asked {
            Ok(rx) => self.script_asks.push(ScriptAsk { rx, load: l.clone(), id, client, reply }),
            Err(e) => self.answer(reply, client, id, "load_script", Err(e)),
        }
    }

    /// The scripts read since last looked: each kept in the project, its command answered.
    pub(super) fn finish_scripts(&mut self) {
        let mut k = 0;
        while k < self.script_asks.len() {
            let got = match self.script_asks[k].rx.try_recv() {
                Ok(r) => r,
                Err(TryRecvError::Empty) => {
                    k += 1;
                    continue;
                }
                Err(TryRecvError::Disconnected) => Err(anyhow!(tx!("the script was not read"))),
            };
            let a = self.script_asks.remove(k);
            let out = got.and_then(|(read, data)| {
                if a.load.dry_run {
                    return Ok((0, json!({"read": read.json()}).to_string()));
                }
                self.client = a.client;
                self.editing.client = a.client;
                self.keep_script(&a.load, &read, data)
            });
            self.publish();
            self.answer(a.reply, a.client, a.id, "load_script", out);
        }
    }

    /// A script as read made the project's: one undo step.
    fn keep_script(&mut self, l: &v1::LoadScript, read: &Script, data: Option<Vec<u8>>) -> Result<(u64, String)> {
        let got = read.json();
        let old = self.the_script()?;
        let name = if l.path.is_empty() { "pasted".to_string() } else { Path::new(&l.path).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default() };
        let was: Vec<Value> = old.as_ref().map(|o| scenes_of(o).to_vec()).unwrap_or_default();
        let new: Vec<Value> = got["scenes"].as_array().cloned().unwrap_or_default();
        let add = old.is_some() && (l.how == "add" || (l.how != "replace" && adds_to(&was, &new)));
        let label = &text::tr(if add {
            tx_later!("Add to the script")
        } else if old.is_some() {
            tx_later!("New draft of the script")
        } else {
            tx_later!("Load the script")
        });
        let title = got["title"].as_str().filter(|t| !t.is_empty()).unwrap_or(&name).to_string();
        let (oid, total) = self.one_step(label, |c| {
            let fid = match data {
                Some(data) => Some(c.sub(K::PutFile(v1::PutFile { name: name.clone(), data }))?.0),
                None => None,
            };
            match (&old, add) {
                (Some(old), true) => {
                    let before = &old["props"][SCENES_PROP];
                    let tag = |kind: &Value, file: Value, name: &Value, pages: &Value| json!({"kind": kind.as_str().unwrap_or(""), "file": file, "name": name.as_str().unwrap_or(""), "pages": if pages.is_object() { pages.clone() } else { json!({}) }});
                    let theirs = tag(&before["kind"], old["props"][FILE_PROP].clone(), &old["props"][SOURCE_PROP]["name"], &before["pdf_pages"]);
                    let mine = tag(&got["kind"], json!(fid), &json!(name), &got["pdf_pages"]);
                    let mut scenes = was.clone();
                    for s in &mut scenes {
                        if !s[SCENE_FILE].is_object() {
                            s[SCENE_FILE] = theirs.clone();
                        }
                    }
                    for mut s in new.clone() {
                        s[SCENE_FILE] = mine.clone();
                        let number = s["number"].as_str().unwrap_or("").to_string();
                        match scenes.iter().position(|x| !number.is_empty() && x["number"].as_str() == Some(&number)) {
                            Some(at) => scenes[at] = s,
                            None => scenes.push(s),
                        }
                    }
                    // In the script's order (one with no number is named by its place: left where it is).
                    if scenes.iter().all(|s| s["number"].as_str().is_some_and(|n| !n.is_empty())) {
                        scenes.sort_by_key(|s| natural(s["number"].as_str().unwrap_or("")));
                    }
                    let total = scenes.len();
                    let mut all = if before.is_object() { before.clone() } else { json!({}) };
                    all["scenes"] = json!(scenes);
                    let oid = old["id"].as_u64().unwrap_or(0);
                    c.set_prop(oid, SCENES_PROP, Some(all))?;
                    Ok((oid, total))
                }
                _ => {
                    let mut props = Map::new();
                    props.insert(NAME.into(), json!(title));
                    props.insert(SCENES_PROP.into(), got.clone());
                    props.insert(SOURCE_PROP.into(), json!({"name": name, "kind": got["kind"]}));
                    let oid = match &old {
                        None => {
                            if let Some(f) = fid {
                                props.insert(FILE_PROP.into(), json!(f));
                            }
                            props.insert(SCENE_BINS.into(), json!({}));
                            c.sub(K::AddObject(v1::AddObject { kind: SCRIPT.into(), props_json: Value::Object(props).to_string(), label: label.into() }))?.0
                        }
                        Some(old) => {
                            let oid = old["id"].as_u64().unwrap_or(0);
                            for (k, v) in props {
                                c.set_prop(oid, &k, Some(v))?;
                            }
                            c.set_prop(oid, FILE_PROP, fid.map(|f| json!(f)))?;
                            oid
                        }
                    };
                    Ok((oid, new.len()))
                }
            }
        })?;
        // A scene whose lines changed is lined up again.
        self.line_up_due(&[]);
        if self.line_up_changed_scenes() {
            self.auto_line_up.all = false;
        }
        let reply = json!({"script": oid, "title": got["title"], "kind": got["kind"], "scenes": new.len(), "total": total, "added": add, "scanned": got["scanned"].as_u64().unwrap_or(0), "label": label});
        Ok((oid, reply.to_string()))
    }

    /// GetScript's answer.
    pub(super) fn script_json(&mut self, q: &v1::GetScript) -> Result<Value> {
        self.editing.model()?;
        let Some(obj) = self.the_script()? else {
            ensure!(q.scene.is_empty(), tx!("load the script first"));
            return Ok(json!({"script": 0, "scenes": []}));
        };
        let props = &obj["props"];
        let scenes: Vec<Value> = scenes_of(&obj)
            .iter()
            .enumerate()
            .map(|(i, sc)| {
                let key = scene_key(sc, i);
                let who: BTreeSet<&str> = lines_of(sc).iter().filter_map(|l| l["who"].as_str()).filter(|w| !w.is_empty()).collect();
                let mut v = json!({"key": key, "number": sc["number"], "heading": sc["heading"], "pages": sc["pages"], "title": script::scene_title(sc), "who": who, "bin": scene_bin(&obj, &key)});
                if sc[SCENE_FILE].is_object() {
                    v[SCENE_FILE] = sc[SCENE_FILE].clone();
                }
                if q.lines {
                    v["lines"] = lines_with_spans(sc);
                }
                v
            })
            .collect();
        let mut out = json!({"script": obj["id"], "title": props[NAME], "kind": props[SCENES_PROP]["kind"], "source": props[SOURCE_PROP], "file": props[FILE_PROP], "pdf_pages": props[SCENES_PROP]["pdf_pages"], "scenes": scenes});
        if !q.scene.is_empty() {
            let (place, sc) = find_scene(scenes_of(&obj), &q.scene).ok_or_else(|| anyhow!(tx!("the script has no scene {scene}", scene = q.scene)))?;
            let (bin, lines) = (scene_bin(&obj, &q.scene), lines_with_spans(sc));
            out["scene"] = json!({"key": q.scene, "place": place, "lines": lines, "bin": bin, "takes": self.takes_of(&obj, &q.scene)?});
        }
        Ok(out)
    }

    // A scene's takes.

    /// AddSceneTakes.
    pub(super) fn add_scene_takes(&mut self, a: &v1::AddSceneTakes) -> Result<(u64, String)> {
        let (obj, _, _) = self.script_scene(&a.scene)?;
        let key = a.scene.as_str();
        let kinds: BTreeMap<u64, String> = self.objects_json(&[], &a.clips)?.iter().filter_map(|o| Some((o["id"].as_u64()?, o["kind"].as_str()?.to_string()))).collect();
        let have = self.takes_of(&obj, key)?;
        let (mut added, mut refused) = (Vec::new(), Vec::new());
        for i in &a.clips {
            if !kinds.get(i).is_some_and(|k| k == CLIP || k == MULTICAM) {
                refused.push(json!({"clip": i, "why": "the Page takes clips and multicam clips (takes), not sequences or bins"}));
            } else if !have.contains(i) && !added.contains(i) {
                added.push(*i);
            }
        }
        let mut bin = scene_bin(&obj, key);
        if !added.is_empty() {
            let script = obj["id"].as_u64().unwrap_or(0);
            bin = self.one_step(&txn!("Add {n} take to scene {key}", "Add {n} takes to scene {key}", added.len()).shown(), |c| {
                let mut bin = bin;
                if bin == 0 {
                    let props = json!({NAME: format!("Scene {key} takes"), CONTENTS: [], SCENE_OF: script, SCENE: key});
                    bin = c.sub(K::AddObject(v1::AddObject { kind: BIN.into(), props_json: props.to_string(), label: text::tr(tx_later!("Scene takes")) }))?.0;
                    let mut bins = obj["props"][SCENE_BINS].as_object().cloned().unwrap_or_default();
                    bins.insert(key.to_string(), json!(bin));
                    c.set_prop(script, SCENE_BINS, Some(Value::Object(bins)))?;
                }
                let all: Vec<u64> = have.iter().chain(&added).copied().collect();
                c.set_prop(bin, CONTENTS, Some(json!(all)))?;
                Ok(bin)
            })?;
            // Lined up at once, by the engine.
            self.auto_line_up.due.remove(key);
            self.look_at_scene(key);
        }
        Ok((0, json!({"added": added, "refused": refused, "bin": bin}).to_string()))
    }

    // A take's slate as its sound file has it (the recorder's own scene and take), against
    // its name.

    /// The takes of `clips` chosen to go by their sound files: clip -> (scene, take).
    fn slates_from_sound(&mut self, clips: &[u64]) -> Result<BTreeMap<u64, (String, String)>> {
        Ok(self
            .objects_json(&[], clips)?
            .iter()
            .filter_map(|o| {
                let f = &o["props"][SLATE_FROM];
                (f["from"] == "sound").then(|| Some((o["id"].as_u64()?, (f["scene"].as_str().unwrap_or("").to_string(), f["take"].as_str().unwrap_or("").to_string()))))?
            })
            .collect())
    }

    /// What the recorder was told for a clip, from the first of its sound tracks' files
    /// that says; None when none does or none can be read now.
    fn recorded_slate(props: &Value) -> Option<(String, String)> {
        let mut seen = BTreeSet::new();
        for t in props["editbrain.tracks"].as_array()? {
            let (Some(name), Some(key)) = (t["name"].as_str(), t["media"].as_str()) else { continue };
            if !name.starts_with('A') || !key.contains('#') || !seen.insert(key.to_string()) {
                continue;
            }
            let read = || -> Result<Option<(String, String)>> {
                let (lib, id) = crate::playback::locate_key(key)?;
                let cat = ingest::catalog::Catalog::open(&lib)?;
                let source: String = cat.conn.query_row("SELECT source FROM media WHERE id = ?1", [id], |r| r.get(0))?;
                ingest::bwf::slate(std::path::Path::new(&source))
            };
            if let Ok(Some(said)) = read() {
                return Some(said);
            }
        }
        None
    }

    /// GetSlateDifferences' answer.
    pub(super) fn slate_differences_json(&mut self, q: &v1::GetSlateDifferences) -> Result<Value> {
        let slates = crate::slates::current();
        let (mut differ, mut agree, mut silent, mut chosen) = (Vec::new(), 0, 0, 0);
        for o in self.objects_json(&[], &q.clips)? {
            let (Some(clip), props) = (o["id"].as_u64(), &o["props"]) else { continue };
            if !q.again && !props[SLATE_FROM].is_null() {
                chosen += 1;
                continue;
            }
            let Some((scene, take)) = Self::recorded_slate(props) else {
                silent += 1;
                continue;
            };
            let name = props[NAME].as_str().unwrap_or("");
            let (setup, short) = setup_of(name);
            if slate_agrees(&slates.read(name), &setup, &short, &scene, &take) {
                agree += 1;
            } else {
                differ.push(json!({"clip": clip, "name": name, "name_says": {"setup": setup, "take": short}, "sound_says": {"scene": scene, "take": take}}));
            }
        }
        Ok(json!({"differ": differ, "agree": agree, "silent": silent, "chosen": chosen}))
    }

    /// SetSlateFrom.
    pub(super) fn set_slate_from(&mut self, r: &v1::SetSlateFrom) -> Result<(u64, String)> {
        ensure!(matches!(r.from.as_str(), "" | "name" | "sound"), tx!("from is \"name\", \"sound\" or nothing, not \"{from}\"", from = r.from));
        ensure!(!r.clips.is_empty(), tx!("name the clips"));
        let mut sets = Vec::new();
        for o in self.objects_json(&[], &r.clips)? {
            let Some(clip) = o["id"].as_u64() else { continue };
            let value = match r.from.as_str() {
                "" => None,
                "name" => Some(json!({"from": "name"})),
                _ => {
                    let Some((scene, take)) = Self::recorded_slate(&o["props"]) else { continue }; // its file says nothing: left as it is
                    Some(json!({"from": "sound", "scene": scene, "take": take}))
                }
            };
            if value.as_ref() != Some(&o["props"][SLATE_FROM]) && !(value.is_none() && o["props"][SLATE_FROM].is_null()) {
                sets.push((clip, value));
            }
        }
        let set: Vec<u64> = sets.iter().map(|(c, _)| *c).collect();
        if !sets.is_empty() {
            let label = match r.from.as_str() {
                "sound" => txn!("Slate from the sound file for {n} take", "Slate from the sound file for {n} takes", sets.len()),
                "name" => txn!("Slate from the name for {n} take", "Slate from the name for {n} takes", sets.len()),
                _ => txn!("Slate not chosen for {n} take", "Slate not chosen for {n} takes", sets.len()),
            }
            .shown();
            self.one_step(&label, |c| {
                for (clip, value) in sets {
                    c.set_prop(clip, SLATE_FROM, value)?;
                }
                Ok(())
            })?;
        }
        Ok((0, json!({"set": set}).to_string()))
    }

    /// RemoveSceneTakes.
    pub(super) fn remove_scene_takes(&mut self, r: &v1::RemoveSceneTakes) -> Result<(u64, String)> {
        let (obj, _, _) = self.script_scene(&r.scene)?;
        let bin = scene_bin(&obj, &r.scene);
        let have = self.takes_of(&obj, &r.scene)?;
        let gone: Vec<u64> = have.iter().copied().filter(|i| r.clips.contains(i)).collect();
        if bin != 0 && !gone.is_empty() {
            let left: Vec<u64> = have.iter().copied().filter(|i| !gone.contains(i)).collect();
            self.one_step(&txn!("Remove {n} take from scene {scene}", "Remove {n} takes from scene {scene}", gone.len(), scene = r.scene).shown(), |c| c.set_prop(bin, CONTENTS, Some(json!(left))))?;
        }
        Ok((0, json!({"removed": gone}).to_string()))
    }

    /// A take's words as GetWords gives them; None if it has none (not transcribed, or
    /// no such clip).
    fn take_words(&mut self, clip: u64) -> Option<TakeWords> {
        self.editing.ensure_named(&clip.to_string(), false).ok()?;
        let find = self.find_transcript();
        let (_, rows, trs) = el::words(self.editing.model().ok()?, &find, Of::Clip(clip), None).ok()?;
        if rows.is_empty() {
            return None;
        }
        let word = |r: &el::Row| &trs[&r.media].words[r.index];
        let all = rows.iter().map(|r| (word(r).text.clone(), word(r).said, r.start)).collect();
        let said = rows.iter().enumerate().filter(|(_, r)| word(r).said).map(|(k, r)| Said { text: word(r).text.clone(), start: r.start, end: r.end, index: k }).collect();
        let at = rows.iter().map(|r| (r.media.clone(), r.index)).collect();
        let voices = rows.iter().map(|r| trs[&r.media].speaker(r.index).map(str::to_owned)).collect();
        Some(TakeWords { all, said, at, voices })
    }

    /// Who the script says speaks, in the takes lined up with it: {media key: [(first
    /// word, last word (of its transcript), the character as the script names them)]},
    /// a stretch for each line a pass says. A take whose line-up is not of what it now
    /// is has none.
    pub(super) fn script_speakers(&mut self) -> crate::performances::Scripted {
        let mut out = crate::performances::Scripted::new();
        for t in self.scripted_takes("", &[]).unwrap_or_default() {
            for (media, stretches) in t.stretches {
                out.entry(media).or_default().extend(stretches);
            }
        }
        out
    }

    /// The takes of scene `scene` (every scene's, with ""; of `clips` only, when given)
    /// lined up with the script as they now are, each with who the script says speaks.
    pub(super) fn scripted_takes(&mut self, scene: &str, clips: &[u64]) -> Result<Vec<ScriptedTake>> {
        let mut out = Vec::new();
        let Some(obj) = self.the_script()? else { return Ok(out) };
        ensure!(scene.is_empty() || find_scene(scenes_of(&obj), scene).is_some(), tx!("the script has no scene {scene}"));
        for (i, sc) in scenes_of(&obj).iter().enumerate() {
            let key = scene_key(sc, i);
            if !scene.is_empty() && key != scene {
                continue;
            }
            let bin = scene_bin(&obj, &key);
            let Ok(Some(bin_obj)) = self.bin_object(bin) else { continue };
            let kept = self.kept_passes(bin);
            let lines = lines_of(sc);
            for clip in ids(&bin_obj["props"][CONTENTS]).into_iter().filter(|c| clips.is_empty() || clips.contains(c)) {
                let Some(words) = self.take_words(clip) else { continue };
                let lined = words_sig(&words.all, lines);
                let Some(passes) = kept.get(&clip.to_string()).filter(|k| k["sig"] == lined.as_str()).and_then(|k| k["passes"].as_array()) else { continue };
                let mut stretches: Vec<(String, Vec<(usize, usize, String)>)> = Vec::new();
                for (ln, r) in passes.iter().flat_map(|p| p["lines"].as_object().into_iter().flatten()).filter(|(_, r)| r["status"] != "skipped") {
                    let who = ln.parse::<usize>().ok().and_then(|n| lines.get(n)).and_then(|l| l["who"].as_str()).map(script::who_of).unwrap_or_default();
                    let ends = (r["first"].as_u64().and_then(|k| words.at.get(k as usize)), r["last"].as_u64().and_then(|k| words.at.get(k as usize)));
                    if let (false, (Some(a), Some(b))) = (who.is_empty(), ends)
                        && a.0 == b.0
                    {
                        match stretches.iter_mut().find(|s| s.0 == a.0) {
                            Some(s) => s.1.push((a.1, b.1, who)),
                            None => stretches.push((a.0.clone(), vec![(a.1, b.1, who)])),
                        }
                    }
                }
                let sig = blake3::hash(json!([lined, words.voices]).to_string().as_bytes()).to_hex()[..16].to_string();
                out.push(ScriptedTake { bin, clip, sig, stretches });
            }
        }
        Ok(out)
    }

    /// Scene `key`'s takes whose speakers are not as the script last named them, named
    /// now on the fixes' thread (follow_naming keeps what they then are).
    fn name_from_script(&mut self, key: &str) {
        if self.preferences.get(SPEAKERS_PREF).get(SPEAKERS_PREF).is_some_and(|v| v.trim() == "false") || self.naming.iter().any(|n| n.scene == key) {
            return;
        }
        let Ok(takes) = self.scripted_takes(key, &[]) else { return };
        let Some(bin) = takes.first().map(|t| t.bin) else { return };
        let named = match self.editing.view_value(bin, NAMED_VIEW) {
            Some(Value::Object(m)) => m,
            _ => Map::new(),
        };
        let due: Vec<(String, Vec<(usize, usize, String)>)> = takes.into_iter().filter(|t| named.get(&t.clip.to_string()).and_then(Value::as_str) != Some(t.sig.as_str())).flat_map(|t| t.stretches).collect();
        if due.is_empty() {
            return;
        }
        let asked = self.fixer.as_ref().ok_or_else(|| anyhow!(tx!("transcripts cannot be fixed"))).and_then(|f| f.ask(crate::word_fixes::Job::ByScript { takes: due, dry: false, step: false }));
        match asked {
            Ok(rx) => self.naming.push(Naming { scene: key.to_string(), project: self.project_key(), rx }),
            Err(e) => eprintln!("naming scene {key}'s speakers from the script: {e:#}"),
        }
    }

    /// The engine's own naming from the script, at each turn of its loop: a scene whose
    /// takes are named keeps what their speakers now are, so they are named again only
    /// when their line-up or their speakers change.
    pub(super) fn follow_naming(&mut self) {
        let project = self.project_key();
        let mut k = 0;
        while k < self.naming.len() {
            let got = match self.naming[k].rx.try_recv() {
                Ok(r) => r,
                Err(TryRecvError::Empty) => {
                    k += 1;
                    continue;
                }
                Err(TryRecvError::Disconnected) => Err(anyhow!(tx!("the fix was not made"))),
            };
            let n = self.naming.remove(k);
            if n.project != project {
                continue;
            }
            match got {
                Ok(v) => {
                    if v["words"].as_u64().unwrap_or(0) > 0 {
                        eprintln!("scene {}: speakers named from the script in {} takes ({} words)", n.scene, v["takes"].as_array().map_or(0, Vec::len), v["words"]);
                    }
                    // The transcripts written are read again here: their speakers as they are now.
                    let Ok(takes) = self.scripted_takes(&n.scene, &[]) else { continue };
                    let Some(bin) = takes.first().map(|t| t.bin) else { continue };
                    let named: Map<String, Value> = takes.iter().map(|t| (t.clip.to_string(), Value::from(t.sig.as_str()))).collect();
                    if self.editing.view_value(bin, NAMED_VIEW) != Some(Value::Object(named.clone()))
                        && let Err(e) = self.editing.set_view_value(bin, NAMED_VIEW, Value::Object(named))
                    {
                        eprintln!("keeping scene {}'s speakers as named: {e:#}", n.scene);
                    }
                }
                Err(e) => eprintln!("naming scene {}'s speakers from the script: {e:#}", n.scene),
            }
        }
    }

    /// The Nearly setting as a share (0.8): a speech said differently with at least this
    /// much of it as written shows as nearly as written.
    fn nearly(&self) -> f64 {
        let pct = self.preferences.get(NEARLY_PREF).get(NEARLY_PREF).and_then(|v| v.trim().parse::<f64>().ok()).unwrap_or(align::NEARLY * 100.0);
        (pct / 100.0).clamp(0.5, 1.0)
    }

    fn kept_passes(&self, bin: u64) -> Map<String, Value> {
        match self.editing.view_value(bin, PASSES_VIEW) {
            Some(Value::Object(m)) => m,
            _ => Map::new(),
        }
    }

    /// The takes of `takes` (of `only`, when given) whose line-up kept is not of what they
    /// now are (all those with words, `again`).
    fn stale_takes(&mut self, bin: u64, takes: &[u64], lines: &[Value], only: &[u64], again: bool) -> Todo {
        let kept = self.kept_passes(bin);
        let mut todo = Vec::new();
        for clip in takes.iter().filter(|c| only.is_empty() || only.contains(c)) {
            let Some(words) = self.take_words(*clip) else { continue };
            let sig = words_sig(&words.all, lines);
            if !again && kept.get(&clip.to_string()).is_some_and(|k| k["sig"] == sig.as_str()) {
                continue;
            }
            todo.push((*clip, sig, words.said));
        }
        todo
    }

    /// LineUpTakes: the takes not lined up yet (or all, `again`) given to a thread.
    pub(super) fn line_up_takes(&mut self, l: &v1::LineUpTakes) -> Result<(u64, String)> {
        let (obj, _, sc) = self.script_scene(&l.scene)?;
        let bin = scene_bin(&obj, &l.scene);
        let takes = self.takes_of(&obj, &l.scene)?;
        for c in &l.clips {
            ensure!(takes.contains(c), tx!("clip {c} is not a take of scene {scene}", scene = l.scene));
        }
        let lines = lines_of(&sc).to_vec();
        let todo = self.stale_takes(bin, &takes, &lines, &l.clips, l.again);
        if l.again {
            // What was kept of them forgotten: they read as not lined up until they are.
            let mut kept = self.kept_passes(bin);
            let before = kept.len();
            kept.retain(|c, _| !todo.iter().any(|t| t.0.to_string() == *c));
            if kept.len() != before {
                self.editing.set_view_value(bin, PASSES_VIEW, Value::Object(kept))?;
            }
        }
        // Asked for: a run cancelled before is no longer held back.
        self.auto_line_up.cancelled.remove(&l.scene);
        self.auto_line_up.due.remove(&l.scene);
        let n = self.start_lining(&l.scene, bin, lines, todo, false)?;
        Ok((0, json!({"scene": l.scene, "takes": n}).to_string()))
    }

    /// `todo` of scene `scene` lined up on a thread, in place of any run of the scene going:
    /// how many takes.
    fn start_lining(&mut self, scene: &str, bin: u64, lines: Vec<Value>, todo: Todo, auto: bool) -> Result<usize> {
        // One job a scene: asked again, the one going is replaced.
        self.stop_lining(scene);
        let n = todo.len();
        if n > 0 {
            let (tx, rx) = std::sync::mpsc::channel();
            let cancel = Arc::new(AtomicBool::new(false));
            let stop = cancel.clone();
            let moving = auto.then(|| self.auto_line_up.moving.clone());
            std::thread::Builder::new().name(format!("line up scene {scene}")).spawn(move || {
                for (clip, sig, words) in todo {
                    // The engine's own run waits while the picture moves.
                    while moving.as_ref().is_some_and(|m| m.load(Ordering::Relaxed)) && !stop.load(Ordering::Relaxed) {
                        std::thread::sleep(Duration::from_millis(100));
                    }
                    if stop.load(Ordering::Relaxed) {
                        break;
                    }
                    let passes = align::align(&lines, &words);
                    if tx.send((clip, sig, passes)).is_err() {
                        break;
                    }
                }
            })?;
            self.lining.push(LiningUp { scene: scene.to_string(), bin, project: self.project_key(), rx, cancel, left: n, auto });
            self.lining_total += n;
        }
        Ok(n)
    }

    /// Scene `key` looked at: its takes whose line-up is not of what they now are lined up
    /// by the engine, unless a run of just those was cancelled. How many takes.
    fn look_at_scene(&mut self, key: &str) -> usize {
        let Ok((obj, _, sc)) = self.script_scene(key) else {
            self.auto_line_up.media.remove(key);
            self.auto_line_up.shapes.remove(key);
            self.auto_line_up.cancelled.remove(key);
            return 0;
        };
        let bin = scene_bin(&obj, key);
        let takes = self.takes_of(&obj, key).unwrap_or_default();
        let lines = lines_of(&sc).to_vec();
        let media: BTreeSet<String> = match self.editing.model() {
            Ok(p) => takes.iter().flat_map(|c| el::clip_sound(p, *c).unwrap_or_default().into_iter().map(|(m, _)| m)).collect(),
            Err(_) => BTreeSet::new(),
        };
        self.auto_line_up.media.insert(key.to_string(), media);
        self.auto_line_up.shapes.insert(key.to_string(), shape_of(&lines, &takes));
        let todo = if bin == 0 { Vec::new() } else { self.stale_takes(bin, &takes, &lines, &[], false) };
        // Those lined up as they now are have their speakers named as the script has them.
        if bin != 0 {
            self.name_from_script(key);
        }
        if todo.is_empty() {
            self.auto_line_up.cancelled.remove(key);
            return 0;
        }
        if self.auto_line_up.cancelled.get(key) == Some(&todo_marks(&todo)) {
            return 0;
        }
        self.auto_line_up.cancelled.remove(key);
        self.start_lining(key, bin, lines, todo, true).unwrap_or_else(|e| {
            eprintln!("lining up scene {key}: {e:#}");
            0
        })
    }

    /// Scenes to be looked at: these, or (with none) every scene whose lines or takes
    /// are not as last looked at.
    pub(super) fn line_up_due(&mut self, scenes: &[&str]) {
        let a = &mut self.auto_line_up;
        if scenes.is_empty() {
            a.all = true;
        }
        a.due.extend(scenes.iter().map(|s| s.to_string()));
        a.since = Some(Instant::now());
    }

    /// Media whose transcripts changed: the scenes with a take of them to be looked at.
    pub(super) fn line_up_media_changed(&mut self, keys: &[String]) {
        let keys: BTreeSet<&str> = keys.iter().map(String::as_str).collect();
        let hit: Vec<String> = self.auto_line_up.media.iter().filter(|(_, m)| m.iter().any(|k| keys.contains(k.as_str()))).map(|(s, _)| s.clone()).collect();
        if !hit.is_empty() {
            let hit: Vec<&str> = hit.iter().map(String::as_str).collect();
            self.line_up_due(&hit);
        }
    }

    /// Every scene of the script whose dialogue or takes are not as last looked at,
    /// marked: false while the script can't be read yet (bins still being read).
    fn line_up_changed_scenes(&mut self) -> bool {
        let obj = match self.the_script() {
            Ok(Some(o)) => o,
            Err(e) if e.is::<crate::editing::NeedsAllBins>() => return false,
            _ => {
                self.auto_line_up.media.clear();
                self.auto_line_up.shapes.clear();
                return true;
            }
        };
        let scenes: Vec<(String, u64, Vec<Value>)> = scenes_of(&obj)
            .iter()
            .enumerate()
            .map(|(i, sc)| {
                let key = scene_key(sc, i);
                let bin = scene_bin(&obj, &key);
                (key, bin, lines_of(sc).to_vec())
            })
            .collect();
        let bins: Vec<u64> = scenes.iter().map(|s| s.1).filter(|b| *b != 0).collect();
        let Ok(objs) = self.objects_json(&[], &bins) else { return false };
        let contents: BTreeMap<u64, Vec<u64>> = objs.iter().filter_map(|o| Some((o["id"].as_u64()?, ids(&o["props"][CONTENTS])))).collect();
        let keys: BTreeSet<&str> = scenes.iter().map(|s| s.0.as_str()).collect();
        let a = &mut self.auto_line_up;
        a.media.retain(|k, _| keys.contains(k.as_str()));
        a.shapes.retain(|k, _| keys.contains(k.as_str()));
        for (key, bin, lines) in &scenes {
            let takes = contents.get(bin).cloned().unwrap_or_default();
            let shape = shape_of(lines, &takes);
            if a.shapes.get(key) != Some(&shape) {
                if takes.is_empty() {
                    a.shapes.insert(key.clone(), shape);
                    a.media.insert(key.clone(), BTreeSet::new());
                } else {
                    a.due.insert(key.clone());
                }
            }
        }
        true
    }

    /// The engine's own lining up, at each turn of its loop: a project opened marks every
    /// scene, the word index's changes the scenes of their media; a scene marked is looked
    /// at once things settle, never while the picture moves.
    pub(super) fn follow_auto_line_up(&mut self) {
        let project = self.project_key();
        if project != self.auto_line_up.project {
            let moving = self.auto_line_up.moving.clone();
            self.auto_line_up = AutoLineUp { project: project.clone(), all: !project.is_empty(), moving, ..Default::default() };
        }
        if project.is_empty() {
            return;
        }
        let moving = self.picture_moving();
        self.auto_line_up.moving.store(moving, Ordering::Relaxed);
        if let Some(changed) = self.word_index.as_ref().map(|ix| ix.take_changed())
            && !changed.is_empty()
        {
            self.line_up_media_changed(&changed);
        }
        if moving {
            return;
        }
        if self.auto_line_up.all && self.line_up_changed_scenes() {
            self.auto_line_up.all = false;
        }
        let a = &self.auto_line_up;
        if a.due.is_empty() || a.since.is_some_and(|t| t.elapsed() < SETTLE) || a.looked.is_some_and(|t| t.elapsed() < LOOK_GAP) {
            return;
        }
        if self.lining.iter().filter(|j| j.auto).count() >= AUTO_AT_ONCE {
            return;
        }
        // A scene being lined up is looked at again when its run ends.
        let Some(key) = a.due.iter().find(|k| !self.lining.iter().any(|j| &j.scene == *k)).cloned() else { return };
        self.auto_line_up.due.remove(&key);
        self.auto_line_up.looked = Some(Instant::now());
        self.look_at_scene(&key);
    }

    /// Lining up of `scene` (every scene's, with "") stopped: how many takes were left.
    fn stop_lining(&mut self, scene: &str) -> usize {
        let mut left = 0;
        self.lining.retain(|j| {
            let mine = scene.is_empty() || j.scene == scene;
            if mine {
                j.cancel.store(true, Ordering::Relaxed);
                left += j.left;
            }
            !mine
        });
        self.lining_total = if self.lining.is_empty() { 0 } else { self.lining_total.saturating_sub(left) };
        left
    }

    /// CancelLineUp: the runs going (or about to start) stopped, what each had still to
    /// do held back until something its scene's line-up is made from changes.
    pub(super) fn cancel_line_up(&mut self, c: &v1::CancelLineUp) -> Result<(u64, String)> {
        let mine = |s: &String| c.scene.is_empty() || *s == c.scene;
        let mut scenes: BTreeSet<String> = self.lining.iter().map(|j| j.scene.clone()).filter(mine).collect();
        scenes.extend(self.auto_line_up.due.iter().filter(|s| mine(s)).cloned());
        self.stop_lining(&c.scene);
        self.auto_line_up.due.retain(|s| !mine(s));
        let mut left = 0;
        for key in scenes {
            let Ok((obj, _, sc)) = self.script_scene(&key) else { continue };
            let bin = scene_bin(&obj, &key);
            let takes = self.takes_of(&obj, &key).unwrap_or_default();
            let todo = if bin == 0 { Vec::new() } else { self.stale_takes(bin, &takes, lines_of(&sc), &[], false) };
            left += todo.len();
            if !todo.is_empty() {
                self.auto_line_up.cancelled.insert(key, todo_marks(&todo));
            }
        }
        Ok((0, json!({"cancelled": left}).to_string()))
    }

    /// The takes lined up since last looked: each kept with its scene's bin.
    pub(super) fn follow_line_up(&mut self) {
        if self.lining.is_empty() {
            return;
        }
        let project = self.project_key();
        let mut kept_any = false;
        let mut k = 0;
        while k < self.lining.len() {
            let mut done = self.lining[k].project != project;
            while !done {
                match self.lining[k].rx.try_recv() {
                    Ok((clip, sig, passes)) => {
                        let bin = self.lining[k].bin;
                        let mut kept = self.kept_passes(bin);
                        kept.insert(clip.to_string(), json!({"sig": sig, "passes": passes}));
                        if let Err(e) = self.editing.set_view_value(bin, PASSES_VIEW, Value::Object(kept)) {
                            eprintln!("keeping a take's line-up: {e:#}");
                        }
                        self.lining[k].left = self.lining[k].left.saturating_sub(1);
                        kept_any = true;
                    }
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => done = true,
                }
            }
            if done {
                self.lining[k].cancel.store(true, Ordering::Relaxed);
                // Looked at again: the takes just lined up have their speakers named.
                if self.lining[k].project == project {
                    let scene = self.lining[k].scene.clone();
                    self.line_up_due(&[scene.as_str()]);
                }
                self.lining.remove(k);
            } else {
                k += 1;
            }
        }
        if self.lining.is_empty() {
            self.lining_total = 0;
        }
        if kept_any {
            self.publish();
        }
    }

    /// Status's line_up: runs going, scenes marked to be looked at, or a transcription
    /// done that a take of a scene may be waiting for.
    pub(super) fn line_up_progress(&self) -> Option<v1::LineUpProgress> {
        let left = self.lining.iter().map(|j| j.left).sum::<usize>() as u32;
        let scene = match (self.lining.first(), self.auto_line_up.due.first()) {
            (Some(j), _) => j.scene.clone(),
            (None, Some(s)) => s.clone(),
            // Takes lined up, their speakers still being named from the script.
            (None, None) if !self.naming.is_empty() => self.naming[0].scene.clone(),
            (None, None) => {
                let waiting = !self.auto_line_up.media.is_empty() && self.transcriber.jobs().iter().any(|j| j.state == "done" && !self.words_transcribed.contains(&j.key));
                if !waiting {
                    return None;
                }
                String::new()
            }
        };
        Some(v1::LineUpProgress { scene, left, total: self.lining_total as u32 })
    }

    /// A take's passes as kept, if its words and the scene's dialogue are still what
    /// they were made from.
    fn passes_kept(&mut self, kept: &Map<String, Value>, clip: u64, lines: &[Value]) -> (bool, Option<Vec<Value>>) {
        let Some(words) = self.take_words(clip) else { return (false, None) };
        let mine = kept.get(&clip.to_string()).filter(|k| k["sig"] == words_sig(&words.all, lines).as_str());
        (true, mine.and_then(|k| k["passes"].as_array().cloned()))
    }

    /// GetSceneTakes' answer.
    pub(super) fn scene_takes_json(&mut self, q: &v1::GetSceneTakes) -> Result<Value> {
        let (obj, _, sc) = self.script_scene(&q.scene)?;
        let bin = scene_bin(&obj, &q.scene);
        let bin_obj = self.bin_object(bin)?;
        let takes = bin_obj.as_ref().map(|b| ids(&b["props"][CONTENTS])).unwrap_or_default();
        let notes = bin_obj.as_ref().map(|b| b["props"][NOTES_PROP].clone()).unwrap_or_default();
        let names = self.names_of(&takes)?;
        let from_sound = self.slates_from_sound(&takes)?;
        let kept = self.kept_passes(bin);
        let nearly = self.nearly();
        let lines = lines_of(&sc);
        let mut out = Vec::new();
        for clip in &takes {
            let name = names.get(clip).cloned().unwrap_or_else(|| format!("clip {clip}"));
            let (mut setup, mut short) = setup_of(&name);
            // Chosen for this take: what its sound file says, not its name (SetSlateFrom).
            if let Some((scene, take)) = from_sound.get(clip) {
                if !scene.is_empty() {
                    setup = scene.to_uppercase();
                }
                if !take.is_empty() {
                    short = take.clone();
                }
            }
            let (words, mut passes) = self.passes_kept(&kept, *clip, lines);
            let mut best = json!({});
            if let Some(ps) = &mut passes {
                align::regrade(ps, nearly, lines);
                best = align::best_readings(ps);
            }
            let noted = &notes[clip.to_string()];
            let pages = passes.as_ref().map(|ps| align::pages_said(lines, ps));
            out.push(json!({"clip": clip, "name": name, "setup": setup, "short": short, "words": words, "passes": passes, "best": best, "pages": pages,
                            "notes": if noted.is_object() { noted.clone() } else { json!({}) }}));
        }
        // Read with a take not lined up as it now is (its transcript changed where the
        // engine was not told): lined up now, unless just that was cancelled.
        if out.iter().any(|t| t["words"] == true && t["passes"].is_null()) && !self.lining.iter().any(|j| j.scene == q.scene) {
            self.auto_line_up.due.remove(&q.scene);
            self.look_at_scene(&q.scene);
        }
        let lining: usize = self.lining.iter().filter(|j| j.scene == q.scene).map(|j| j.left).sum();
        let by = self.preferences.get(ORDER_PREF).get(ORDER_PREF).map(|v| v.trim().trim_matches('"').to_string()).filter(|v| v == "start_left" || v == "start_right").unwrap_or_else(|| "name".into());
        let own: Vec<String> = match self.editing.view_value(bin, ORDER_VIEW) {
            Some(Value::Array(a)) => a.iter().filter_map(|s| s.as_str().map(str::to_string)).collect(),
            _ => Vec::new(),
        };
        let setups = setups_in_order(&out, &by, &own);
        Ok(json!({"scene": q.scene, "bin": bin, "nearly": nearly, "lining_up": lining, "takes": out, "setups": setups, "order": by, "own_order": !own.is_empty()}))
    }

    /// ShowTakePlace: where in a take a place on the scene's page comes to
    /// (align::place_in_take), the take loaded in the source monitor and parked there.
    pub(super) fn show_take_place(&mut self, s: &v1::ShowTakePlace) -> Result<(u64, String)> {
        let (obj, _, sc) = self.script_scene(&s.scene)?;
        let bin = scene_bin(&obj, &s.scene);
        ensure!(bin != 0 && self.takes_of(&obj, &s.scene)?.contains(&s.clip), tx!("clip {clip} is not a take of scene {scene}", clip = s.clip, scene = s.scene));
        ensure!(s.place.is_finite() && s.place >= 0.0, tx!("place is a line's number and how far down it (12.5), not {place}", place = s.place));
        let name = self.names_of(&[s.clip])?.remove(&s.clip).unwrap_or_else(|| format!("clip {}", s.clip));
        let lines = lines_of(&sc);
        let kept = self.kept_passes(bin);
        let (_, passes) = self.passes_kept(&kept, s.clip, lines);
        let passes = passes.ok_or_else(|| anyhow!(tx!("{name} is not lined up with the scene yet")))?;
        if let Some(n) = s.pass {
            ensure!(passes.iter().any(|p| p["n"] == n), tx!("{name} has no pass {n}"));
        }
        let length = self.clips_info(&[s.clip]).ok().and_then(|i| i.first().and_then(|c| c["length"].as_i64())).filter(|l| *l > 0);
        let Some(mut got) = align::place_in_take(lines, &passes, s.pass.map(u64::from), s.place, length) else {
            match s.pass {
                Some(n) => bail!(tx!("pass {n} of {name} says none of the scene's lines")),
                None => bail!(tx!("{name} says none of the scene's lines")),
            }
        };
        got["clip"] = json!(s.clip);
        got["name"] = json!(name);
        if !s.find_only {
            self.sub(K::SetMonitor(v1::SetMonitor { monitor: v1::MonitorRole::Source as i32 }))?;
            self.sub(K::OpenSession(v1::OpenSession { clip: s.clip, start_at: got["at"].as_i64().unwrap_or(0), ..Default::default() }))?;
        }
        Ok((0, got.to_string()))
    }

    /// SetPassNote.
    pub(super) fn set_pass_note(&mut self, n: &v1::SetPassNote) -> Result<(u64, String)> {
        let (obj, _, _) = self.script_scene(&n.scene)?;
        let bin = scene_bin(&obj, &n.scene);
        let bin_obj = self.bin_object(bin)?.ok_or_else(|| anyhow!(tx!("scene {scene} has no takes", scene = n.scene)))?;
        let mut all = bin_obj["props"][NOTES_PROP].as_object().cloned().unwrap_or_default();
        let mut mine = all.get(&n.clip.to_string()).and_then(Value::as_object).cloned().unwrap_or_default();
        match n.note.trim() {
            "" => {
                mine.remove(&n.pass.to_string());
            }
            note => {
                mine.insert(n.pass.to_string(), json!(note));
            }
        }
        if mine.is_empty() {
            all.remove(&n.clip.to_string());
        } else {
            all.insert(n.clip.to_string(), Value::Object(mine));
        }
        self.set_prop(bin, NOTES_PROP, Some(Value::Object(all)))?;
        Ok((0, String::new()))
    }

    /// SuggestTakes' answer.
    pub(super) fn suggest_takes(&mut self, q: &v1::SuggestTakes) -> Result<Value> {
        let (obj, _, sc) = self.script_scene(&q.scene)?;
        let have = self.takes_of(&obj, &q.scene)?;
        let dialogue: Vec<&Value> = lines_of(&sc).iter().filter(|l| l["kind"] == "dialogue").collect();
        let limit = if q.limit == 0 { 40 } else { q.limit };
        let mut by_clip: BTreeMap<u64, BTreeSet<usize>> = BTreeMap::new();
        let mut names: BTreeMap<u64, String> = BTreeMap::new();
        for (n, line) in dialogue.iter().enumerate() {
            let toks = align::tokens(line["text"].as_str().unwrap_or(""));
            if toks.len() < 3 {
                continue;
            }
            let Ok(got) = self.search_words(&v1::SearchWords { text: toks[..toks.len().min(5)].join(" "), limit, speaker: String::new() }) else { continue };
            for h in got["hits"].as_array().into_iter().flatten() {
                let Some(c) = h["clip"].as_u64().filter(|c| *c != 0 && !have.contains(c)) else { continue };
                by_clip.entry(c).or_default().insert(n + 1);
                names.insert(c, h["name"].as_str().filter(|n| !n.is_empty()).map_or_else(|| format!("clip {c}"), str::to_owned));
            }
        }
        let least = if dialogue.len() <= 2 { 1 } else { 2 };
        let mut out: Vec<(usize, String, Value)> = by_clip.iter().filter(|(_, ls)| ls.len() >= least).map(|(c, ls)| (ls.len(), names[c].to_lowercase(), json!({"clip": c, "name": names[c], "lines": ls}))).collect();
        out.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)));
        Ok(Value::Array(out.into_iter().map(|r| r.2).collect()))
    }

    // Selections.

    fn kept_selections(&self, bin: u64) -> Vec<Value> {
        match self.editing.view_value(bin, SELECTIONS_VIEW) {
            Some(Value::Array(a)) => a,
            _ => Vec::new(),
        }
    }

    /// AddSelection.
    pub(super) fn add_selection(&mut self, a: &v1::AddSelection) -> Result<(u64, String)> {
        let (obj, _, sc) = self.script_scene(&a.scene)?;
        let bin = scene_bin(&obj, &a.scene);
        ensure!(bin != 0 && self.takes_of(&obj, &a.scene)?.contains(&a.clip), tx!("clip {clip} is not a take of scene {scene}", clip = a.clip, scene = a.scene));
        ensure!(a.first_line <= a.last_line, tx!("the last line is before the first"));
        let name = self.names_of(&[a.clip])?.remove(&a.clip).unwrap_or_else(|| format!("clip {}", a.clip));
        let kept = self.kept_passes(bin);
        let (_, passes) = self.passes_kept(&kept, a.clip, lines_of(&sc));
        let passes = passes.ok_or_else(|| anyhow!(tx!("{name} is not lined up with the scene yet")))?;
        let said = |p: &Value| -> Vec<(u64, u64)> { (a.first_line..=a.last_line).filter_map(|ln| Some((p["lines"][ln.to_string()]["first"].as_u64()?, p["lines"][ln.to_string()]["last"].as_u64()?))).collect() };
        let pass = match a.pass {
            Some(n) => passes.iter().find(|p| p["n"] == n),
            // The pass that says most of them; of those saying as many, the last.
            None => passes.iter().max_by_key(|p| (said(p).len(), p["n"].as_u64())),
        };
        let rows = pass.map(said).unwrap_or_default();
        ensure!(!rows.is_empty(), tx!("{name} doesn't say those lines"));
        let sel = json!({"clip": a.clip, "name": name, "n": pass.map(|p| p["n"].clone()), "a": a.first_line, "b": a.last_line,
                         "first": rows.iter().map(|r| r.0).min(), "last": rows.iter().map(|r| r.1).max()});
        let mut all = if a.add { self.kept_selections(bin) } else { Vec::new() };
        all.push(sel.clone());
        let index = all.len() - 1;
        self.editing.set_view_value(bin, SELECTIONS_VIEW, Value::Array(all))?;
        Ok((0, json!({"selection": sel, "index": index}).to_string()))
    }

    /// ChangeSelection.
    pub(super) fn change_selection(&mut self, c: &v1::ChangeSelection) -> Result<(u64, String)> {
        let (obj, _, _) = self.script_scene(&c.scene)?;
        let bin = scene_bin(&obj, &c.scene);
        let mut all = self.kept_selections(bin);
        let k = c.index as usize;
        ensure!(k < all.len(), tx!("scene {scene} has no selection {index}", scene = c.scene, index = c.index + 1));
        if c.remove {
            all.remove(k);
        } else {
            let sel = &mut all[k];
            if let Some(first) = c.first {
                sel["first"] = json!(u64::from(first).min(sel["last"].as_u64().unwrap_or(0)));
            }
            if let Some(last) = c.last {
                sel["last"] = json!(u64::from(last).max(sel["first"].as_u64().unwrap_or(0)));
            }
        }
        self.editing.set_view_value(bin, SELECTIONS_VIEW, Value::Array(all.clone()))?;
        Ok((0, json!({"selections": all}).to_string()))
    }

    /// A selection's in and out in its take (flicks), as GetWords marks round its words;
    /// None when the take no longer has those words.
    fn selection_bounds(&mut self, sel: &Value) -> Option<(i64, i64)> {
        let clip = sel["clip"].as_u64()?;
        let (a, b) = (sel["first"].as_u64()? as usize, sel["last"].as_u64()? as usize);
        self.editing.ensure_named(&clip.to_string(), false).ok()?;
        let rate = self.source_rate(Of::Clip(clip)).ok()?;
        let pads = self.word_pads();
        let find = self.find_transcript();
        let (_, rows, trs) = el::words(self.editing.model().ok()?, &find, Of::Clip(clip), None).ok()?;
        if a > b || b >= rows.len() {
            return None;
        }
        let frame = timeline::time::frame_flicks(rate[0], rate[1])?;
        Some(el::bounds(&trs, &rows, a, b, frame, pads))
    }

    /// GetSelections' answer.
    pub(super) fn selections_json(&mut self, q: &v1::GetSelections) -> Result<Value> {
        let (obj, _, _) = self.script_scene(&q.scene)?;
        let mut all = self.kept_selections(scene_bin(&obj, &q.scene));
        for sel in &mut all {
            let span = self.selection_bounds(sel);
            sel["in"] = json!(span.map(|s| s.0));
            sel["out"] = json!(span.map(|s| s.1));
        }
        Ok(json!({"scene": q.scene, "selections": all}))
    }

    /// SpliceSelections: Storyboard of the selections, at the record playhead.
    pub(super) fn splice_selections(&mut self, s: &v1::SpliceSelections) -> Result<(u64, String)> {
        let (obj, _, _) = self.script_scene(&s.scene)?;
        let all = self.kept_selections(scene_bin(&obj, &s.scene));
        ensure!(!all.is_empty(), tx!("scene {scene} has no selections", scene = s.scene));
        ensure!(matches!(s.kind.as_str(), "" | "insert" | "overwrite"), tx!("kind is \"insert\" or \"overwrite\", not {kind:?}", kind = s.kind));
        let first = match s.index {
            Some(k) => {
                ensure!((k as usize) < all.len(), txn!("scene {scene} has {n} selection: no selection {k}", "scene {scene} has {n} selections: no selection {k}", all.len(), scene = s.scene));
                k as usize
            }
            None => 0,
        };
        let all = if s.index.is_some() { &all[first..=first] } else { &all[..] };
        let seq = if s.sequence != 0 { s.sequence } else { self.record_monitor_sequence() };
        ensure!(seq != 0, tx!("Load a sequence in the record monitor to splice into"));
        let mut clips = Vec::new();
        for (k, sel) in all.iter().enumerate() {
            let Some((i, o)) = self.selection_bounds(sel) else { bail!(tx!("selection {key}: its take no longer has those words", key = first + k + 1)) };
            clips.push(v1::StoryboardClip { clip: sel["clip"].as_u64().unwrap_or(0), source_in: Some(i), source_out: Some(o) });
        }
        if let (true, Some(_), [one]) = (s.show, s.index, &clips[..]) {
            let (clip, i, o) = (one.clip, one.source_in.unwrap_or(0), one.source_out.unwrap_or(0));
            self.sub(K::SetMonitor(v1::SetMonitor { monitor: v1::MonitorRole::Source as i32 }))?;
            self.sub(K::OpenSession(v1::OpenSession { clip, start_at: i, ..Default::default() }))?;
            self.sub(K::SetMarks(v1::SetMarks { target: clip, r#in: Some(i), out: Some(o), ..Default::default() }))?;
            self.sub(K::SetMonitor(v1::SetMonitor { monitor: v1::MonitorRole::Record as i32 }))?;
        }
        // One alone is cut in as a three-point edit is: at the sequence's mark in when it has
        // one, the record marks then cleared with the edit.
        let marked = if s.index.is_some() { self.editing.marks(seq)?.0 } else { None };
        let at = s.at.or(marked).unwrap_or_else(|| self.record_playhead(seq));
        let overwrite = s.kind == "overwrite";
        let label = if overwrite { txn!("Overwrite {n} selection", "Overwrite {n} selections", clips.len()) } else { txn!("Splice in {n} selection", "Splice in {n} selections", clips.len()) }.shown();
        self.storyboard(&v1::Storyboard { kind: if overwrite { "overwrite" } else { "insert" }.into(), sequence: seq, clips, at: Some(at), dropped: false, unpatched: s.unpatched.clone(), match_first: s.match_first.clone(), label, keep_marks: marked.is_none() })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn setups_run_by_name_or_by_where_they_start() {
        let take = |setup: &str, lines: &[(&str, &str)]| {
            let ls: Map<String, Value> = lines.iter().map(|(n, st)| (n.to_string(), json!({"status": st}))).collect();
            json!({"setup": setup, "passes": if lines.is_empty() { Value::Null } else { json!([{"lines": ls, "covers": [1, 9]}]) }})
        };
        let takes = vec![
            take("2B", &[("7", "as written")]),
            take("10A", &[("1", "skipped"), ("3", "different")]),
            take("2A", &[("7", "as written")]),
            take("2A", &[("5", "stopped")]),
            take("1C", &[]),
            take("1A", &[("7", "as written")]),
        ];
        let order = |by: &str, own: &[&str]| setups_in_order(&takes, by, &own.iter().map(|s| s.to_string()).collect::<Vec<_>>());
        assert_eq!(order("name", &[]), ["1A", "1C", "2A", "2B", "10A"]);
        // 10A starts at line 3 (its line 1 skipped), 2A at 5, 1A and 2B at 7, 1C nowhere yet.
        assert_eq!(order("start_left", &[]), ["10A", "2A", "1A", "2B", "1C"]);
        assert_eq!(order("start_right", &[]), ["1C", "1A", "2B", "2A", "10A"]);
        // An order of the scene's own comes first; a setup it does not name follows, one gone is left out.
        assert_eq!(order("start_left", &["2B", "9Z", "1C"]), ["2B", "1C", "10A", "2A", "1A"]);
    }

    #[test]
    fn scenes_and_setups() {
        let old = [json!({"number": "4"}), json!({"number": "16"})];
        assert!(adds_to(&old, &[json!({"number": "17"})]));
        assert!(adds_to(&old, &[json!({"number": "16"})]));
        assert!(!adds_to(&old, &[json!({"number": "4"}), json!({"number": "16"}), json!({"number": "17"})]));
        assert!(!adds_to(&[json!({"number": ""})], &[json!({"number": "1"})]));
        let mut numbers = vec!["16A", "4", "16", "A2", "100"];
        numbers.sort_by_key(|n| natural(n));
        assert_eq!(numbers, ["4", "16", "16A", "100", "A2"]);
        assert_eq!(setup_of("36A-2"), ("36A".to_string(), "2".to_string()));
        assert_eq!(setup_of("36 B 12a"), ("36 B".to_string(), "12a".to_string()));
        assert_eq!(setup_of("2A_4_1 (synced)"), ("2A_4".to_string(), "1".to_string()));
        assert_eq!(setup_of("2A_4_3PU"), ("2A_4".to_string(), "3PU".to_string()));
        assert_eq!(setup_of("wild track (synced)"), ("wild track".to_string(), "1".to_string()));
        let agrees = |name: &str, scene: &str, take: &str| slate_agrees(&crate::slates::Slates::default().read(name), &setup_of(name).0, &setup_of(name).1, scene, take);
        assert!(agrees("36A-2", "36A", "2") && agrees("36A-2", "36a", "02") && agrees("36A-2", "", "2") && agrees("36A-2", "36", ""));
        assert!(agrees("2A_5_3 (synced)", "2A/5", "3") && agrees("2A_5_3", "5", "3"));
        assert!(!agrees("36A-2", "36B", "2") && !agrees("36A-2", "36A", "3") && !agrees("wild track", "36A", "1"));
        assert_eq!(setup_of("wild track"), ("wild track".to_string(), "1".to_string()));
        assert_eq!(setup_of(""), ("?".to_string(), "1".to_string()));
        assert_eq!(scene_key(&json!({"number": ""}), 2), "#3");
        let sc = json!({"lines": [{"kind": "action", "text": "Rain."}, {"kind": "dialogue", "text": "Well — you’d  know."}]});
        let lines = lines_with_spans(&sc);
        assert_eq!(lines[1]["spans"], json!([[0, 4], [7, 12], [14, 19]]));
        assert!(lines[0].get("spans").is_none());
    }

    #[test]
    fn signature() {
        let lines = [json!({"kind": "dialogue", "text": "Hello there."}), json!({"kind": "action", "text": "She waves."})];
        let words = vec![("Hello".to_string(), true, 0i64), ("there.".to_string(), true, 100)];
        let sig = words_sig(&words, &lines);
        assert_eq!(sig.len(), 16);
        assert_eq!(sig, words_sig(&words, &lines));
        let mut other = words.clone();
        other[1].1 = false;
        assert_ne!(sig, words_sig(&other, &lines));
        assert_ne!(sig, words_sig(&words, &[json!({"kind": "dialogue", "text": "Hello."})]));
    }
}
