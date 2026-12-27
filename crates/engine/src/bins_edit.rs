//! What a bin lists, changed by one command: clips and sequences put in (PutInBin),
//! taken out (TakeOutOfBin) and deleted from the project (DeleteFromBin). A bin's list
//! is its `editbrain.contents` property, ids in the order they are shown.

use text::{tx, tx_later};
use std::collections::BTreeSet;

use anyhow::{Result, anyhow, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};

use super::Controller;

const BIN: &str = "editbrain.bin";
const CONTENTS: &str = "editbrain.contents";

/// `contents` with `new` listed after `after` (at the end when it holds no `after`),
/// each once and none it holds already: the list, and what went in.
fn placed(contents: &[u64], new: &[u64], after: u64) -> (Vec<u64>, Vec<u64>) {
    let mut added: Vec<u64> = Vec::new();
    for i in new {
        if !contents.contains(i) && !added.contains(i) {
            added.push(*i);
        }
    }
    let at = contents.iter().position(|i| *i == after && after != 0).map_or(contents.len(), |k| k + 1);
    let mut list = contents[..at].to_vec();
    list.extend(&added);
    list.extend(&contents[at..]);
    (list, added)
}

/// A subclip's range in the clip it plays: the marks of `clip` (an end not marked is its
/// own), moved by `within`, the range `clip` itself plays when it is a subclip. None
/// when the out is not after the in.
fn subclip_range(marks: (Option<i64>, Option<i64>), length: i64, within: Option<i64>) -> Option<(i64, i64)> {
    let (start, end) = (marks.0.unwrap_or(0), marks.1.unwrap_or(length));
    (end > start).then(|| (start + within.unwrap_or(0), end - start))
}

/// "<clip>.Sub.<nn>": the next subclip of a clip that has `have` already.
fn subclip_name(clip: &str, have: usize) -> String {
    format!("{clip}.Sub.{:02}", have + 1)
}

/// "2 clips and 1 sequence", as a delete is named.
fn what(clips: usize, sequences: usize) -> String {
    let count = |n: usize, one: &str| (n > 0).then(|| format!("{n} {one}{}", if n == 1 { "" } else { "s" }));
    [count(clips, "clip"), count(sequences, "sequence")].into_iter().flatten().collect::<Vec<_>>().join(" and ")
}

/// What a delete does with each id: (deleted, only taken out). One another bin lists
/// is only taken out of this one.
fn sorted_out(ids: &[u64], elsewhere: &BTreeSet<u64>) -> (Vec<u64>, Vec<u64>) {
    let mut seen = BTreeSet::new();
    let ids: Vec<u64> = ids.iter().copied().filter(|i| seen.insert(*i)).collect();
    ids.into_iter().partition(|i| !elsewhere.contains(i))
}

impl Controller {
    /// A bin's list, read from the bin itself.
    fn bin_list(&mut self, bin: u64) -> Result<Vec<u64>> {
        ensure!(bin != 0, tx!("name the bin"));
        self.editing.ensure_named(&bin.to_string(), true)?;
        let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &[bin])?.json)?;
        let o = got.first().filter(|o| o["kind"] == BIN);
        ensure!(o.is_some(), tx!("{bin} is not a bin"));
        Ok(o.map(|o| o["props"][CONTENTS].as_array().into_iter().flatten().filter_map(Value::as_u64).collect()).unwrap_or_default())
    }

    /// Refused unless `bin` is a bin.
    pub(super) fn bin_must_be(&mut self, bin: u64) -> Result<()> {
        self.bin_list(bin).map(|_| ())
    }

    fn set_bin_list(&mut self, bin: u64, list: &[u64]) -> Result<()> {
        self.sub(K::SetProperty(v1::SetProperty { target: bin, key: CONTENTS.into(), value_json: json!(list).to_string(), remove: false }))?;
        Ok(())
    }

    /// Which of `ids` are sequences; one that is neither a sequence nor an object of the
    /// project is refused.
    fn sequences_among(&mut self, ids: &[u64]) -> Result<BTreeSet<u64>> {
        let sequences: BTreeSet<u64> = self.editing.sequence_ids().into_iter().collect();
        let objects: Vec<u64> = ids.iter().copied().filter(|i| !sequences.contains(i)).collect();
        if !objects.is_empty() {
            self.editing.ensure_named(&objects.iter().map(u64::to_string).collect::<Vec<_>>().join(" "), false)?;
            let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &objects)?.json)?;
            let found: BTreeSet<u64> = got.iter().filter_map(|o| o["id"].as_u64()).collect();
            if let Some(missing) = objects.iter().find(|i| !found.contains(i)) {
                anyhow::bail!(tx!("{missing} is not a clip or a sequence of the project"));
            }
        }
        Ok(ids.iter().copied().filter(|i| sequences.contains(i)).collect())
    }

    /// MakeSubclip.
    pub(super) fn make_subclip(&mut self, m: &v1::MakeSubclip) -> Result<(u64, String)> {
        let clip = if m.clip != 0 { m.clip } else { self.source_clip().ok_or_else(|| anyhow!(tx!("Load a clip in the source monitor, or name one")))? };
        let row = self.clip_row(clip)?;
        if let Some(why) = row.get("error").and_then(Value::as_str) {
            anyhow::bail!(tx!("clip {clip}: {why}"));
        }
        if m.bin != 0 {
            self.bin_must_be(m.bin)?;
        }
        // Counted over the whole project: every bin read first.
        self.editing.need_all_bins()?;
        let clips: Vec<Value> = serde_json::from_str(&self.editing.objects(&[timeline::clip::CLIP.into()], &[])?.json)?;
        let me = clips.iter().find(|o| o["id"].as_u64() == Some(clip)).ok_or_else(|| anyhow!(tx!("{clip} is not a clip")))?;
        // A subclip of a subclip plays the first clip.
        let (of, within) = match me["props"][timeline::clip::SUBCLIP_OF].as_u64() {
            Some(base) => (base, Some(me["props"][timeline::clip::RANGE][0].as_i64().unwrap_or(0))),
            None => (clip, None),
        };
        let (start, length) = subclip_range(self.editing.marks(clip)?, row["length"].as_i64().unwrap_or(0), within).ok_or_else(|| anyhow!(tx!("The out is not after the in")))?;
        let base = clips.iter().find(|o| o["id"].as_u64() == Some(of)).ok_or_else(|| anyhow!(tx!("the clip it plays ({of}) is gone")))?;
        let called = base["props"]["editbrain.name"].as_str().map(str::to_string).unwrap_or_else(|| format!("{} {of}", base["kind"].as_str().and_then(|k| k.rsplit('.').next()).unwrap_or("clip")));
        let name = subclip_name(&called, clips.iter().filter(|o| o["props"][timeline::clip::SUBCLIP_OF].as_u64() == Some(of)).count());
        let bin = m.bin;
        self.one_step(&tx!("Subclip of {called}").shown(), |c| {
            let props = json!({"editbrain.name": name, timeline::clip::SUBCLIP_OF: of, timeline::clip::RANGE: [start, length]});
            let made = c.sub(K::AddObject(v1::AddObject { kind: timeline::clip::CLIP.into(), props_json: props.to_string(), label: String::new() }))?.0;
            if bin != 0 {
                c.put_in_bin(&v1::PutInBin { bin, ids: vec![made], after: clip, media: Vec::new() })?;
            }
            Ok((made, json!({"clip": made, "name": name, "of": of, "range": [start, length]}).to_string()))
        })
    }

    /// PutInBin.
    pub(super) fn put_in_bin(&mut self, p: &v1::PutInBin) -> Result<(u64, String)> {
        let contents = self.bin_list(p.bin)?;
        self.sequences_among(&p.ids)?;
        for m in &p.media {
            ensure!(!m.key.is_empty(), tx!("a file's media key is required"));
        }
        if p.media.is_empty() {
            let (list, added) = placed(&contents, &p.ids, p.after);
            if !added.is_empty() {
                self.set_bin_list(p.bin, &list)?;
            }
            return Ok((0, json!({"bin": p.bin, "added": added, "made": []}).to_string()));
        }
        let n = p.media.len();
        let (bin, ids, after, media) = (p.bin, p.ids.clone(), p.after, p.media.clone());
        self.one_step(&tx!("Make {n} clip{n2}", n2 = if n == 1 { "" } else { "s" }).shown(), |c| {
            let mut made = Vec::new();
            for m in &media {
                made.push(c.sub(K::AddClip(v1::AddClip { name: m.name.clone(), media: vec![m.key.clone()], props_json: String::new(), label: String::new() }))?.0);
            }
            let new: Vec<u64> = ids.iter().chain(&made).copied().collect();
            let (list, added) = placed(&contents, &new, after);
            c.set_bin_list(bin, &list)?;
            Ok((0, json!({"bin": bin, "added": added, "made": made}).to_string()))
        })
    }

    /// TakeOutOfBin.
    pub(super) fn take_out_of_bin(&mut self, t: &v1::TakeOutOfBin) -> Result<(u64, String)> {
        let contents = self.bin_list(t.bin)?;
        let out: Vec<u64> = contents.iter().copied().filter(|i| t.ids.contains(i)).collect();
        if !out.is_empty() {
            let left: Vec<u64> = contents.iter().copied().filter(|i| !t.ids.contains(i)).collect();
            self.set_bin_list(t.bin, &left)?;
        }
        Ok((0, json!({"bin": t.bin, "taken_out": out}).to_string()))
    }

    /// DeleteFromBin.
    pub(super) fn delete_from_bin(&mut self, d: &v1::DeleteFromBin) -> Result<(u64, String)> {
        let had = self.bin_list(d.bin)?;
        ensure!(!d.ids.is_empty(), tx!("name what to delete"));
        let sequences = self.sequences_among(&d.ids)?;
        let bins: Vec<u64> = serde_json::from_str::<Vec<Value>>(&self.editing.objects(&[BIN.to_string()], &[])?.json)?.iter().filter_map(|o| o["id"].as_u64()).filter(|b| *b != d.bin).collect();
        let mut elsewhere = BTreeSet::new();
        for b in bins {
            elsewhere.extend(self.bin_list(b)?);
        }
        let (go, out_only) = sorted_out(&d.ids, &elsewhere);
        let (seqs, clips): (Vec<u64>, Vec<u64>) = go.iter().partition(|i| sequences.contains(i));
        let what = what(clips.len(), seqs.len());
        let said = json!({"deleted": go, "taken_out": out_only, "clips": clips.len(), "sequences": seqs.len(), "what": what, "had": had});
        if d.dry_run {
            return Ok((0, said.to_string()));
        }
        let label = if go.is_empty() { text::tr(tx_later!("Take out of the bin")) } else { tx!("Delete {what}").shown() };
        let (bin, ids) = (d.bin, d.ids.clone());
        self.one_step(&label, |c| {
            for s in &seqs {
                c.sub(K::RemoveSequence(v1::RemoveSequence { sequence: *s, label: String::new() }))?;
            }
            for o in &clips {
                c.sub(K::RemoveObject(v1::RemoveObject { id: *o, label: String::new() }))?;
            }
            // A sequence deleted is out of every bin already.
            let left: Vec<u64> = c.bin_list(bin)?.into_iter().filter(|i| !ids.contains(i)).collect();
            c.set_bin_list(bin, &left)
        })?;
        Ok((0, said.to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_subclip_by_the_marks() {
        assert_eq!(subclip_range((Some(10), Some(40)), 100, None), Some((10, 30)));
        assert_eq!(subclip_range((None, None), 100, None), Some((0, 100)), "unmarked ends are the clip's own");
        assert_eq!(subclip_range((Some(10), None), 100, Some(500)), Some((510, 90)), "a subclip's marks are in its own time: moved to the clip it plays");
        assert_eq!(subclip_range((Some(40), Some(40)), 100, None), None);
        assert_eq!(subclip_range((Some(50), Some(40)), 100, None), None);
        assert_eq!(subclip_name("A001", 0), "A001.Sub.01");
        assert_eq!(subclip_name("A001", 11), "A001.Sub.12");
    }

    #[test]
    fn put_in_each_once_after_the_one_named() {
        assert_eq!(placed(&[1, 2, 3], &[4, 2, 4, 5], 0), (vec![1, 2, 3, 4, 5], vec![4, 5]));
        assert_eq!(placed(&[1, 2, 3], &[4, 5], 1), (vec![1, 4, 5, 2, 3], vec![4, 5]));
        assert_eq!(placed(&[1, 2, 3], &[4], 9), (vec![1, 2, 3, 4], vec![4]));
        assert_eq!(placed(&[1, 2], &[2, 1], 1), (vec![1, 2], vec![]));
        assert_eq!(placed(&[], &[7], 0), (vec![7], vec![7]));
    }

    #[test]
    fn a_delete_named_by_what_goes() {
        assert_eq!(what(2, 1), "2 clips and 1 sequence");
        assert_eq!(what(1, 0), "1 clip");
        assert_eq!(what(0, 3), "3 sequences");
        assert_eq!(what(0, 0), "");
    }

    #[test]
    fn one_in_another_bin_is_only_taken_out() {
        let elsewhere: BTreeSet<u64> = [2, 9].into();
        assert_eq!(sorted_out(&[1, 2, 3, 1], &elsewhere), (vec![1, 3], vec![2]));
        assert_eq!(sorted_out(&[2], &elsewhere), (vec![], vec![2]));
    }
}
