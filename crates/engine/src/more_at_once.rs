//! More that one command does whole, one undo step: bins and folders moved in the tree or
//! into the Trash (MoveBins), pictures and documents attached to a clip (Attach), new
//! versions named and put in a bin (NewVersion with sequences, bin or new_bin), a
//! comparison's result made with its first take (TakeChanges with make_of), annotations
//! taken off or one put in another's place, clips given several inputs (SetClipColour
//! with also), a sequence named with its format (SetSequenceFormat with name), several
//! library parts moved (MoveLibraryPart with parts), and ingest carried on or tried
//! again (Ingest with waiting or retry).

use text::{tx, tx_later};
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};

use super::Controller;

const BIN: &str = "editbrain.bin";
const FOLDER: &str = "editbrain.folder";
const NAME: &str = "editbrain.name";
const PARENT: &str = "editbrain.parent";
const TRASH: &str = "editbrain.trash";
const CONTENTS: &str = "editbrain.contents";
const IMAGE: &str = "editbrain.image";
const DOCUMENT: &str = "editbrain.document";
/// The most a picture attached to a clip may be: bigger is linked as a document.
const PICTURE_MOST: usize = 64 << 20;

/// A bin or a folder of the Bins tree.
#[derive(Clone, Debug, PartialEq)]
pub struct Node {
    pub folder: bool,
    pub parent: u64,
    pub trash: bool,
    pub name: String,
}

/// Every bin and folder inside `folder`, at any depth.
pub fn under(tree: &BTreeMap<u64, Node>, folder: u64) -> BTreeSet<u64> {
    let (mut out, mut todo) = (BTreeSet::new(), vec![folder]);
    while let Some(f) = todo.pop() {
        for (id, n) in tree {
            if n.parent == f && out.insert(*id) {
                todo.push(*id);
            }
        }
    }
    out
}

/// Which of `ids` move when they are put into `folder` (0: the top; None: a folder made
/// for them, which nothing is in yet): each once, the Trash never, one there already
/// passed over. A folder into itself or into one inside it is refused, as is anything
/// that is not a bin or a folder.
pub fn moving(tree: &BTreeMap<u64, Node>, ids: &[u64], folder: Option<u64>) -> Result<Vec<u64>> {
    if let Some(f) = folder.filter(|f| *f != 0) {
        ensure!(tree.get(&f).is_some_and(|n| n.folder), tx!("{f} is not a folder"));
    }
    let mut out = Vec::new();
    for id in ids {
        let n = tree.get(id).ok_or_else(|| anyhow!(tx!("{id} is not a bin or a folder")))?;
        if n.trash || out.contains(id) {
            continue;
        }
        if n.folder && folder.is_some_and(|f| *id == f || under(tree, *id).contains(&f)) {
            bail!(tx!("{name} cannot go inside itself", name = n.name));
        }
        if Some(n.parent) != folder {
            out.push(*id);
        }
    }
    Ok(out)
}

/// `name` with the next version number not taken: "Reel 2" gives "Reel 2 v2", "Reel 2
/// v2" gives "Reel 2 v3".
pub fn next_version_name(name: &str, taken: &BTreeSet<String>) -> String {
    let (base, mut n) = match name.rsplit_once(" v") {
        Some((head, tail)) if !head.is_empty() && !tail.is_empty() && tail.chars().all(|c| c.is_ascii_digit()) => (head, tail.parse::<u64>().unwrap_or(1)),
        _ => (name, 1),
    };
    n += 1;
    while taken.contains(&format!("{base} v{n}")) {
        n += 1;
    }
    format!("{base} v{n}")
}

/// What a linked document is called: a file's name, a web link's last part, else its
/// host, else the link itself.
pub fn document_name(url: &str) -> String {
    let rest = url.split_once("://").map_or(url, |(_, r)| r);
    let rest = rest.split(['?', '#']).next().unwrap_or(rest);
    let (host, path) = rest.split_once('/').unwrap_or((rest, ""));
    let last = path.rsplit('/').next().unwrap_or("");
    let said = if !last.is_empty() { percent_decoded(last) } else { host.to_string() };
    if said.is_empty() { url.to_string() } else { said }
}

/// "%20" and the like read back, as a file's name in a URL is written.
fn percent_decoded(text: &str) -> String {
    let b = text.as_bytes();
    let (mut out, mut k) = (Vec::with_capacity(b.len()), 0);
    while k < b.len() {
        let hex = if b[k] == b'%' { b.get(k + 1..k + 3).and_then(|h| std::str::from_utf8(h).ok()).and_then(|h| u8::from_str_radix(h, 16).ok()) } else { None };
        match hex {
            Some(byte) => {
                out.push(byte);
                k += 3;
            }
            None => {
                out.push(b[k]);
                k += 1;
            }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// A picture's name without its extension.
fn stem(name: &str) -> String {
    std::path::Path::new(name).file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| name.to_string())
}

/// Several parts' dry runs as one answer: sizes, files and time summed, the room at the
/// drive they go to, each refusal once, and that they do not all fit.
pub fn plans_together(plans: &[Result<Value, String>], location: &str) -> Value {
    let (mut bytes, mut files, mut seconds, mut free) = (0u64, 0u64, 0f64, 0u64);
    let mut refused: Vec<String> = Vec::new();
    for p in plans {
        match p {
            Err(why) => {
                if !refused.contains(why) {
                    refused.push(why.clone());
                }
            }
            Ok(p) => {
                bytes += p["bytes"].as_u64().unwrap_or(0);
                files += p["files"].as_u64().unwrap_or(0);
                seconds += p["seconds"].as_f64().unwrap_or(0.0);
                free = p["free"].as_u64().unwrap_or(0);
                for r in p["refused"].as_array().into_iter().flatten().filter_map(Value::as_str) {
                    if !refused.iter().any(|x| x == r) {
                        refused.push(r.to_string());
                    }
                }
            }
        }
    }
    if refused.is_empty() && bytes > free {
        refused.push(format!("{location} has {} free, {} needed", crate::media_moves::size_text(free), crate::media_moves::size_text(bytes)));
    }
    json!({"bytes": bytes, "files": files, "free": free, "seconds": seconds, "refused": refused})
}

impl Controller {
    /// The Bins tree: every bin and folder with where it is.
    fn bins_tree(&mut self) -> Result<BTreeMap<u64, Node>> {
        let all: Vec<Value> = serde_json::from_str(&self.editing.objects(&[BIN.to_string(), FOLDER.to_string()], &[])?.json)?;
        Ok(all
            .iter()
            .filter_map(|o| {
                let (id, kind) = (o["id"].as_u64()?, o["kind"].as_str()?);
                let name = o["props"][NAME].as_str().filter(|n| !n.is_empty()).map(str::to_owned).unwrap_or_else(|| format!("{} {id}", kind.rsplit('.').next().unwrap_or(kind)));
                Some((id, Node { folder: kind == FOLDER, parent: o["props"][PARENT].as_u64().unwrap_or(0), trash: o["props"][TRASH].as_bool().unwrap_or(false), name }))
            })
            .collect())
    }

    /// MoveBins.
    pub(super) fn move_bins(&mut self, m: &v1::MoveBins) -> Result<(u64, String)> {
        self.editing.model()?;
        ensure!(!m.ids.is_empty(), tx!("name the bins and folders to move"));
        ensure!(!m.trash || m.folder == 0, tx!("into the Trash, or into a folder: not both"));
        let tree = self.bins_tree()?;
        let trash = tree.iter().find(|(_, n)| n.trash).map(|(id, _)| *id);
        let to = if m.trash { trash.unwrap_or(0) } else { m.folder };
        let ids = moving(&tree, &m.ids, if m.trash { trash } else { Some(to) })?;
        let inside: usize = ids.iter().filter(|i| tree[i].folder).map(|i| under(&tree, *i).len()).sum();
        if ids.is_empty() {
            return Ok((0, json!({"moved": [], "folder": to, "inside": 0}).to_string()));
        }
        let label = match (m.trash, ids.len()) {
            (true, 1) => tx!("Delete {name}", name = tree[&ids[0]].name).shown(),
            (true, _) => text::tr(tx_later!("Delete")),
            (false, _) if to == 0 => text::tr(tx_later!("Move into the top")),
            (false, _) => tx!("Move into {folder}", folder = tree[&to].name).shown(),
        };
        let make_trash = m.trash && trash.is_none();
        let moved = ids.clone();
        let folder = self.one_step(&label, |c| {
            let to = if make_trash { c.sub(K::AddObject(v1::AddObject { kind: FOLDER.into(), props_json: json!({NAME: text::tr(tx_later!("Trash")), TRASH: true}).to_string(), label: text::tr(tx_later!("Trash")) }))?.0 } else { to };
            for id in ids {
                c.sub(K::SetProperty(v1::SetProperty { target: id, key: PARENT.into(), value_json: if to == 0 { String::new() } else { to.to_string() }, remove: to == 0 }))?;
            }
            Ok(to)
        })?;
        Ok((0, json!({"moved": moved, "folder": folder, "inside": inside}).to_string()))
    }

    /// Attach.
    pub(super) fn attach(&mut self, a: &v1::Attach) -> Result<(u64, String)> {
        ensure!(!a.items.is_empty(), tx!("name what to attach"));
        self.editing.ensure_named(&a.target.to_string(), false)?;
        let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &[a.target])?.json)?;
        let clip = got.first().ok_or_else(|| anyhow!(tx!("{target} is not a clip of the project", target = a.target)))?;
        let name = clip["props"][NAME].as_str().unwrap_or("the clip").to_string();
        for i in &a.items {
            ensure!(!i.data.is_empty() || !i.url.is_empty(), tx!("each thing attached is a picture (name and data) or a document (url)"));
            ensure!(i.data.len() <= PICTURE_MOST, tx!("{name} is over 64 MB: link it as a document instead", name = i.name));
            ensure!(i.data.is_empty() || !i.name.is_empty(), tx!("a picture has its file's name"));
        }
        let (target, items) = (a.target, a.items.clone());
        let added = self.one_step(&tx!("Attach {items} to {name}", items = items.len()).shown(), |c| {
            let mut added = Vec::new();
            for i in items {
                let (kind, props) = if i.data.is_empty() {
                    (DOCUMENT, json!({"editbrain.url": i.url, NAME: document_name(&i.url)}))
                } else {
                    let file = c.sub(K::PutFile(v1::PutFile { name: i.name.clone(), data: i.data }))?.0;
                    (IMAGE, json!({"editbrain.file": file, NAME: stem(&i.name)}))
                };
                added.push(c.sub(K::AddAnnotation(v1::AddAnnotation { target, kind: kind.into(), props_json: props.to_string(), ..Default::default() }))?.0);
            }
            Ok(added)
        })?;
        Ok((0, json!({"added": added}).to_string()))
    }

    /// NewVersion with sequences, a bin, a new bin or no name.
    pub(super) fn new_versions(&mut self, v: &v1::NewVersion) -> Result<(u64, String)> {
        self.editing.model()?;
        ensure!(v.sequence == 0 || v.sequences.is_empty(), tx!("sequence, or sequences: not both"));
        ensure!(v.bin == 0 || v.new_bin.trim().is_empty(), tx!("bin, or new_bin: not both"));
        let of: Vec<u64> = if v.sequences.is_empty() { vec![v.sequence] } else { v.sequences.clone() };
        ensure!(v.sequences.is_empty() || (v.name.trim().is_empty() && v.at == 0 && v.as_of.is_empty()), tx!("several versions are each named with the next version number, of the sequences as they are"));
        let ids: BTreeSet<u64> = self.editing.sequence_ids().into_iter().collect();
        let name_of = |c: &Self, id: u64| c.editing.unit_name(timeline::units::Unit::Sequence(id));
        let mut taken: BTreeSet<String> = ids.iter().map(|id| name_of(self, *id)).collect();
        let mut names = Vec::new();
        for s in &of {
            ensure!(ids.contains(s), tx!("no sequence {s}"));
            let name = match v.name.trim() {
                "" => next_version_name(&name_of(self, *s), &taken),
                n => n.to_string(),
            };
            taken.insert(name.clone());
            names.push(name);
        }
        if v.bin != 0 {
            self.bin_must_be(v.bin)?;
        }
        let label = match (v.label.as_str(), v.sequences.len()) {
            ("", 0) => tx!("new version {name}", name = names[0]).shown(),
            ("", 1) => tx!("Duplicate {name}", name = name_of(self, of[0])).shown(),
            ("", n) => tx!("Duplicate {n} sequences").shown(),
            (l, _) => l.to_string(),
        };
        let (bin, new_bin, at, as_of, called) = (v.bin, v.new_bin.trim().to_string(), v.at, v.as_of.clone(), names.clone());
        let (made, bin) = self.one_step(&label, |c| {
            let mut made = Vec::new();
            for (s, name) in of.iter().zip(&called) {
                made.push(c.sub(K::NewVersion(v1::NewVersion { sequence: *s, name: name.clone(), at, as_of: as_of.clone(), ..Default::default() }))?.0);
            }
            let bin = if new_bin.is_empty() {
                for (s, m) in of.iter().zip(&made) {
                    if bin != 0 {
                        c.sub(K::PutInBin(v1::PutInBin { bin, ids: vec![*m], after: *s, media: Vec::new() }))?;
                    }
                }
                bin
            } else {
                c.sub(K::AddObject(v1::AddObject { kind: BIN.into(), props_json: json!({NAME: new_bin, CONTENTS: made}).to_string(), label: text::tr(tx_later!("new bin")) }))?.0
            };
            Ok((made, bin))
        })?;
        Ok((made[0], json!({"made": made, "names": names, "bin": bin}).to_string()))
    }

    /// TakeChanges with make_of: the result made, and the changes taken into it.
    pub(super) fn take_into_new(&mut self, t: &v1::TakeChanges) -> Result<(u64, String)> {
        ensure!(t.into.is_empty(), tx!("into, or make_of for a result made now: not both"));
        let label = &crate::editing::step_name(&t.label, tx_later!("take changes"));
        let (make_of, bin, take) = (t.make_of.clone(), t.bin, t.clone());
        self.one_step(label, |c| {
            let made: Value = serde_json::from_str(&c.new_versions(&v1::NewVersion { sequences: make_of, bin, ..Default::default() })?.1)?;
            let into: Vec<u64> = made["made"].as_array().into_iter().flatten().filter_map(Value::as_u64).collect();
            let mut said: Value = serde_json::from_str(&c.sub(K::TakeChanges(v1::TakeChanges { into: into.clone(), make_of: Vec::new(), bin: 0, ..take }))?.1)?;
            said["made"] = json!(into);
            Ok((0, said.to_string()))
        })
    }

    /// RemoveAnnotation with ids.
    pub(super) fn remove_annotations(&mut self, r: &v1::RemoveAnnotation) -> Result<(u64, String)> {
        ensure!(r.id == 0, tx!("id, or ids: not both"));
        let label = &crate::editing::step_name(&r.label, tx_later!("remove annotations"));
        let ids = r.ids.clone();
        self.one_step(label, |c| {
            for id in ids {
                c.sub(K::RemoveAnnotation(v1::RemoveAnnotation { id, ..Default::default() }))?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// AddAnnotation with replaces: the other taken off, this one put on.
    pub(super) fn replace_annotation(&mut self, a: &v1::AddAnnotation) -> Result<(u64, String)> {
        let label = if a.label.is_empty() { tx!("add {kind}", kind = a.kind).shown() } else { a.label.clone() };
        let add = v1::AddAnnotation { replaces: 0, label: String::new(), ..a.clone() };
        let gone = a.replaces;
        self.one_step(&label, |c| {
            c.sub(K::RemoveAnnotation(v1::RemoveAnnotation { id: gone, ..Default::default() }))?;
            c.sub(K::AddAnnotation(add))
        })
    }

    /// SetClipColour with also: each set of clips its input.
    pub(super) fn set_clip_colours(&mut self, s: &v1::SetClipColour) -> Result<(u64, String)> {
        let label = &crate::editing::step_name(&s.label, tx_later!("color"));
        let first = v1::SetClipColour { also: Vec::new(), label: String::new(), ..s.clone() };
        let also = s.also.clone();
        self.one_step(label, |c| {
            let said = c.sub(K::SetClipColour(first))?;
            for a in also {
                c.sub(K::SetClipColour(v1::SetClipColour { clips: a.clips, input: a.input, ..Default::default() }))?;
            }
            Ok(said)
        })
    }

    /// SetSequenceFormat with name.
    pub(super) fn sequence_settings(&mut self, s: &v1::SetSequenceFormat) -> Result<(u64, String)> {
        let name = s.name.trim().to_string();
        ensure!(!name.is_empty(), tx!("a sequence has a name"));
        let (sequence, format) = (s.sequence, s.format.clone());
        self.one_step(&text::tr(tx_later!("Sequence settings")), |c| {
            c.sub(K::SetProperty(v1::SetProperty { target: sequence, key: NAME.into(), value_json: json!(name).to_string(), remove: false }))?;
            if format.is_some() {
                c.sub(K::SetSequenceFormat(v1::SetSequenceFormat { sequence, format, name: String::new() }))?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// MoveLibraryPart with parts.
    pub(super) fn move_library_parts(&mut self, m: &v1::MoveLibraryPart) -> Result<(u64, String)> {
        ensure!(m.part.is_empty(), tx!("part, or parts: not both"));
        let one = |part: &String, dry_run: bool| K::MoveLibraryPart(v1::MoveLibraryPart { part: part.clone(), location: m.location.clone(), dry_run, parts: Vec::new() });
        let mut plans = Vec::new();
        for part in &m.parts {
            plans.push(self.sub(one(part, true)).map_err(|e| format!("{e:#}")).and_then(|(_, j)| serde_json::from_str::<Value>(&j).map_err(|e| e.to_string())));
        }
        let together = plans_together(&plans, &m.location);
        if m.dry_run {
            return Ok((0, together.to_string()));
        }
        let refused: Vec<&str> = together["refused"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
        if !refused.is_empty() {
            return Err(crate::editing::Refused(refused.join("; ")).into());
        }
        let mut jobs = Vec::new();
        for part in &m.parts {
            jobs.push(serde_json::from_str::<Value>(&self.sub(one(part, false))?.1)?);
        }
        Ok((0, json!({"jobs": jobs}).to_string()))
    }

    /// Ingest with waiting: every library's jobs left waiting carried on.
    pub(super) fn ingest_waiting(&mut self, i: &v1::Ingest) -> Result<(u64, String)> {
        let waiting: Vec<String> = self.ingester.jobs().into_iter().filter(|j| j.state == "waiting").map(|j| j.library).collect();
        if i.resume {
            self.ingester.pause(false);
        }
        let libraries: BTreeSet<&String> = waiting.iter().collect();
        for library in &libraries {
            self.sub(K::Ingest(v1::Ingest { library: (*library).clone(), ..Default::default() }))?;
        }
        Ok((0, json!({"waiting": waiting.len(), "libraries": libraries}).to_string()))
    }

    /// Ingest with retry: each job's file ingested again in its library.
    pub(super) fn ingest_retry(&mut self, i: &v1::Ingest) -> Result<(u64, String)> {
        let jobs = self.ingester.jobs();
        // (library, again, the bin it was going into, files, the jobs they were)
        #[allow(clippy::type_complexity)]
        let mut asks: Vec<(String, bool, u64, Vec<String>, Vec<(String, i64)>)> = Vec::new();
        for r in &i.retry {
            let j = jobs.iter().find(|j| j.library == r.library && j.job == r.job).ok_or_else(|| anyhow!(tx!("no ingest job {job} in {library}", job = r.job, library = r.library)))?;
            ensure!(j.state == "failed" || j.state == "cancelled", tx!("{source} is {state}: only a failed or canceled job is tried again", source = j.source, state = j.state));
            let again = j.media > 0;
            // Into the bin it was going into, which its row is shown in.
            let bin = self.shown_bins.get(&(j.library.clone(), j.job)).copied().unwrap_or(0);
            let was = (j.library.clone(), j.job);
            match asks.iter_mut().find(|a| a.0 == j.library && a.1 == again && a.2 == bin) {
                Some(a) => {
                    a.3.push(j.source.clone());
                    a.4.push(was);
                }
                None => asks.push((j.library.clone(), again, bin, vec![j.source.clone()], vec![was])),
            }
        }
        if i.resume {
            self.ingester.pause(false);
        }
        let mut out = Vec::new();
        for (library, again, bin_id, paths, were) in asks {
            let got: Value = serde_json::from_str(&self.sub(K::Ingest(v1::Ingest { library, paths, again, bin_id, ..Default::default() }))?.1)?;
            out.extend(got.as_array().cloned().unwrap_or_default());
            // The jobs tried again are forgotten: their new ones stand for them.
            for w in &were {
                self.shown_bins.remove(w);
            }
            self.ingester.clear_finished(&were);
        }
        Ok((0, Value::Array(out).to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tree() -> BTreeMap<u64, Node> {
        let n = |folder: bool, parent: u64, trash: bool, name: &str| Node { folder, parent, trash, name: name.into() };
        BTreeMap::from([
            (1, n(true, 0, false, "Day 1")),
            (2, n(true, 1, false, "Scene 4")),
            (3, n(false, 2, false, "4A")),
            (4, n(false, 0, false, "Selects")),
            (9, n(true, 0, true, "Trash")),
        ])
    }

    #[test]
    fn a_folder_holds_what_is_under_it() {
        assert_eq!(under(&tree(), 1), BTreeSet::from([2, 3]));
        assert!(under(&tree(), 4).is_empty());
    }

    #[test]
    fn bins_move_into_a_folder_but_never_a_folder_into_itself() {
        let t = tree();
        assert_eq!(moving(&t, &[4, 3, 4], Some(1)).unwrap(), vec![4, 3]);
        assert_eq!(moving(&t, &[2, 4], Some(1)).unwrap(), vec![4], "one there already is passed over");
        assert_eq!(moving(&t, &[3, 9], Some(0)).unwrap(), vec![3], "the Trash is never moved");
        assert_eq!(moving(&t, &[1], Some(2)).unwrap_err().to_string(), "Day 1 cannot go inside itself");
        assert_eq!(moving(&t, &[1], Some(1)).unwrap_err().to_string(), "Day 1 cannot go inside itself");
        assert!(moving(&t, &[4], Some(3)).is_err(), "a bin is not a folder to move into");
        assert!(moving(&t, &[77], Some(0)).is_err());
        assert_eq!(moving(&t, &[1, 4], Some(9)).unwrap(), vec![1, 4]);
        assert_eq!(moving(&t, &[1, 4, 9], None).unwrap(), vec![1, 4], "into a Trash made for them");
    }

    #[test]
    fn a_version_takes_the_next_number_free() {
        let taken = |names: &[&str]| names.iter().map(|n| n.to_string()).collect::<BTreeSet<_>>();
        assert_eq!(next_version_name("Reel 2", &taken(&[])), "Reel 2 v2");
        assert_eq!(next_version_name("Reel 2 v2", &taken(&[])), "Reel 2 v3");
        assert_eq!(next_version_name("cut", &taken(&["cut v2"])), "cut v3");
        assert_eq!(next_version_name("Reel 2 v4", &taken(&[])), "Reel 2 v5");
        assert_eq!(next_version_name("Take vX", &taken(&[])), "Take vX v2");
        assert_eq!(next_version_name(" v3", &taken(&[])), " v3 v2");
    }

    #[test]
    fn a_document_is_called_by_its_file_or_its_host() {
        assert_eq!(document_name("file:///home/me/Call%20sheet.pdf"), "Call sheet.pdf");
        assert_eq!(document_name("https://example.com/notes/day1.html?x=1"), "day1.html");
        assert_eq!(document_name("https://example.com/"), "example.com");
        assert_eq!(document_name("https://example.com"), "example.com");
        assert_eq!(document_name("notes"), "notes");
        assert_eq!(stem("still.final.png"), "still.final");
    }

    #[test]
    fn several_parts_answer_together() {
        let a = json!({"bytes": 100, "files": 2, "seconds": 1.0, "free": 150, "refused": []});
        let b = json!({"bytes": 100, "files": 3, "seconds": 2.0, "free": 150, "refused": []});
        let t = plans_together(&[Ok(a.clone()), Ok(b.clone())], "edit2");
        assert_eq!((t["bytes"].as_u64(), t["files"].as_u64(), t["seconds"].as_f64()), (Some(200), Some(5), Some(3.0)));
        assert_eq!(t["refused"].as_array().unwrap().len(), 1, "each fits, the two together do not");
        assert!(t["refused"][0].as_str().unwrap().starts_with("edit2 has "));
        let c = json!({"bytes": 1, "files": 1, "seconds": 0.0, "free": 150, "refused": ["it is on edit2 already"]});
        let t = plans_together(&[Ok(c.clone()), Ok(c), Err("no part x".into()), Err("no part x".into())], "edit2");
        assert_eq!(t["refused"], json!(["it is on edit2 already", "no part x"]));
    }
}
