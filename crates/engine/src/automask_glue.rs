//! Automatic masking's commands (docs/compositing-audio-spec.md, step 6; crate::automask):
//! SegmentAt (an automatic mask's clicks on a frame, and a quick look at its matte there),
//! StartPass with kind "segment" (the object followed through the shot), FreezeMatteSource
//! (its mattes written to one file, a rendered matte in its place), and GetMatte's part.
//! The mattes are kept in the mattes folder of the library holding the item's media.

use text::{tx, tx_later};
use anyhow::{Result, anyhow, bail, ensure};
use media::matte::{MatteSource, SourceKind};
use serde_json::{Value, json};

use super::{Controller, v1};
use crate::automask as A;

impl Controller {
    /// Item `item`'s source `source`, an automatic mask: the clip it plays and its entry.
    fn auto_source(&self, item: u64, source: u32) -> Result<(u64, A::Entry, MatteSource)> {
        let (st, _) = self.stack_of(item)?;
        let s = *st.get(source).ok_or_else(|| anyhow!(tx!("item {item} has no matte source {source}")))?;
        ensure!(s.kind == SourceKind::Auto, tx!("matte source {source} is a {name}, not an automatic mask", name = s.kind.name()));
        let p = self.editing.playing()?;
        let it = p.item(item)?.1;
        let clip = match &it.source {
            timeline::Source::Clip { clip, .. } => *clip,
            _ => bail!(tx!("item {item} plays no clip")),
        };
        Ok((clip, A::of(&it.props).remove(&source).unwrap_or_default(), s))
    }

    /// Where item `item`'s mattes are kept: the mattes folder of its media's library.
    fn mattes_root(&self, item: u64) -> Result<std::path::PathBuf> {
        let p = self.editing.playing()?;
        let it = p.item(item)?.1;
        let key = crate::playback::item_media_key(p, it).ok_or_else(|| anyhow!(tx!("item {item} plays no media file")))?;
        A::root_of_key(&key).ok_or_else(|| anyhow!(tx!("the library of item {item}'s media isn't here: its mattes are kept in it")))
    }

    /// Item `item`'s automatic mask entries kept as `pics`: one undo step.
    fn keep_pictures(&mut self, item: u64, pics: &A::Entries, label: &str) -> Result<()> {
        let changes = vec![timeline::Change::SetProp { target: item, key: A::PICTURES.into(), value: A::to_value(pics) }];
        let apply = v1::ApplyChanges { label: label.to_string(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok(())
    }

    /// SegmentAt.
    pub(super) fn segment_at(&mut self, x: &v1::SegmentAt) -> Result<(u64, String)> {
        A::allowed()?;
        let (clip, mut e, _) = self.auto_source(x.item, x.source)?;
        ensure!(x.frame >= 0, tx!("frames start at 0"));
        let clicks: Vec<[f64; 3]> = if x.clicks_json.trim().is_empty() { Vec::new() } else { serde_json::from_str(&x.clicks_json).map_err(|e| anyhow!(tx!("clicks_json is [[x, y, 1 or 0], ...]: {e}")))? };
        for c in &clicks {
            ensure!((0.0..=1.0).contains(&c[0]) && (0.0..=1.0).contains(&c[1]), tx!("a click's x and y are shares of the picture, 0 to 1"));
            ensure!(c[2] == 0.0 || c[2] == 1.0, tx!("a click is 1 (on the object) or 0 (not on it)"));
        }
        ensure!(clicks.len() <= 64, tx!("at most 64 clicks a frame"));
        let params: Value = if x.params_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.params_json).map_err(|e| anyhow!(tx!("params_json: {e}")))? };
        let model = A::model(params.get("model").and_then(Value::as_str).unwrap_or(""))?;
        let memory = params.get("memory_gb").and_then(Value::as_f64).unwrap_or(4.0);
        let root = self.mattes_root(x.item)?;
        e.prompts.retain(|p| p.frame != x.frame);
        let mut asked = None;
        if !clicks.is_empty() {
            let p = A::Prompt { frame: x.frame, clicks: clicks.clone(), n: e.next, model: model.into() };
            e.next += 1;
            let out = root.join(A::prompt_dir(clip, &p)).join(format!("{}.png", x.frame));
            if !out.exists() {
                asked = Some(out);
            }
            e.prompts.push(p);
            e.prompts.sort_by_key(|p| p.frame);
        }
        let mut pics = A::of(&self.editing.playing()?.item(x.item)?.1.props);
        pics.insert(x.source, e);
        self.keep_pictures(x.item, &pics, &crate::editing::step_name(&x.label, tx_later!("Automatic mask")))?;
        let mut pending = false;
        if let Some(out) = asked {
            self.segmenting.pending.retain(|p| !(p.0 == x.item && p.1 == x.source && p.2 == x.frame));
            // The clip's picture file, found from the item unless given.
            let path = if x.path.is_empty() { self.pass_found(&v1::StartPass { item: x.item, kind: "segment".into(), ..Default::default() })?.path } else { x.path.clone() };
            self.segmenting.ask(&path, x.frame, &clicks, &out, model, memory)?;
            self.segmenting.pending.push((x.item, x.source, x.frame, out));
            pending = true;
        }
        Ok((0, json!({"frame": x.frame, "pending": pending, "source": x.source}).to_string()))
    }

    /// StartPass with kind "segment".
    pub(crate) fn start_segment_pass(&mut self, x: &v1::StartPass) -> Result<(u64, String)> {
        A::allowed()?;
        let params: Value = if x.params_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.params_json).map_err(|e| anyhow!(tx!("params_json must be JSON: {e}")))? };
        let item = params.get("item").and_then(Value::as_u64).ok_or_else(|| anyhow!(tx!("a segment pass's params name its \"item\"")))?;
        let source = params.get("source").and_then(Value::as_u64).ok_or_else(|| anyhow!(tx!("a segment pass's params name its \"source\"")))? as u32;
        let (clip, e, _) = self.auto_source(item, source)?;
        ensure!(x.clip == 0 || x.clip == clip, tx!("item {item} plays clip {clip}, not {asked}", asked = x.clip));
        ensure!(x.item == 0 || x.item == item, tx!("the pass names item {named}, its params item {item}", named = x.item));
        // The picture file and, by a range, the frames: found from the item.
        let found = self.pass_found(&v1::StartPass { item, clip: 0, ..x.clone() })?;
        let x = &v1::StartPass { clip, ..found };
        ensure!(x.from_frame >= 0 && x.to_frame >= 0, tx!("frames start at 0"));
        ensure!(self.segment_pass(item, source).is_none(), tx!("that automatic mask is being followed already: stop it first"));
        ensure!(!e.prompts.is_empty(), tx!("click the object first (SegmentAt): there is nothing to follow"));
        let (lo, hi) = (x.from_frame.min(x.to_frame), x.from_frame.max(x.to_frame));
        let seed = match params.get("seed").and_then(Value::as_i64) {
            Some(f) => f,
            None => e.prompts.iter().max_by_key(|p| p.n).map(|p| p.frame).unwrap_or(lo),
        };
        ensure!(e.prompt(seed).is_some(), tx!("frame {seed} has no clicks to go from"));
        ensure!((lo..=hi).contains(&seed), tx!("frame {seed} isn't in {lo} to {hi}"));
        let model = A::model(params.get("model").and_then(Value::as_str).unwrap_or(""))?;
        let memory = params.get("memory_gb").and_then(Value::as_f64).unwrap_or(4.0);
        // From the seed to the clicks either side (each its own), inside lo..hi; the model
        // sees those clicked frames too.
        let (before, after) = e.around(seed);
        let a = before.map_or(lo, |b| (b + 1).max(lo)).min(seed);
        let b = after.map_or(hi, |n| (n - 1).min(hi)).max(seed);
        let (la, lb) = (before.map_or(a, |f| f.min(a)), after.map_or(b, |f| f.max(b)));
        let told: Vec<A::Prompt> = e.prompts.iter().filter(|p| (la..=lb).contains(&p.frame)).cloned().collect();
        let dir = A::run_dir(clip, &told, seed, a, b, model);
        let out = self.mattes_root(item)?.join(&dir);
        let prompts: Vec<Value> = told.iter().map(|p| json!({"frame": p.frame, "clicks": p.clicks})).collect();
        let hello = json!({"kind": "segment", "path": x.path, "from": la, "to": lb, "params": {"seed": seed, "write": [a, b], "prompts": prompts, "out": out, "model": model, "memory_gb": memory}});
        let recipe = json!({"kind": "segment", "item": item, "source": source, "from": a, "to": b, "seed": seed, "model": model});
        let run = A::Run { from: a, to: b, seed, dir, n: 0, model: model.into() };
        let id = self.spawn_pass("segment", clip, 0, a, b, recipe, &hello, Some(A::SegmentJob { item, source, run }))?;
        Ok((id, json!({"from": a, "to": b, "seed": seed}).to_string()))
    }

    /// A propagation ended: its run kept in its source (one undo step), if it made frames.
    pub(crate) fn finish_segment(&mut self, seg: &A::SegmentJob, done: i64, secs: f64) -> Result<()> {
        if done <= 0 {
            return Ok(());
        }
        if let Some(i) = A::MODELS.iter().position(|m| *m == seg.run.model)
            && secs > 0.0
            && done >= 24
        {
            self.segmenting.fps[i] = Some(done as f64 / secs);
        }
        let Ok((_, mut e, _)) = self.auto_source(seg.item, seg.source) else { return Ok(()) };
        let mut run = seg.run.clone();
        run.n = e.next;
        e.next += 1;
        e.runs.retain(|r| r.dir != run.dir);
        e.runs.push(run);
        let mut pics = A::of(&self.editing.playing()?.item(seg.item)?.1.props);
        pics.insert(seg.source, e);
        self.keep_pictures(seg.item, &pics, &text::tr(tx_later!("Automatic mask followed")))
    }

    /// FreezeMatteSource.
    pub(super) fn freeze_matte_source(&mut self, x: &v1::FreezeMatteSource) -> Result<(u64, String)> {
        let (clip, e, _) = self.auto_source(x.item, x.source)?;
        ensure!(self.segment_pass(x.item, x.source).is_none(), tx!("that automatic mask is being followed: let it finish or stop it first"));
        let root = self.mattes_root(x.item)?;
        let look = A::Lookup::of(&root, clip, &e, false);
        let done = look.done();
        let (Some(first), Some(last)) = (done.first().copied(), done.last().copied()) else { bail!(tx!("matte source {source} has no mattes yet to freeze", source = x.source)) };
        let n = last - first + 1;
        let p = self.editing.playing()?;
        let it = p.item(x.item)?.1.clone();
        let rate = crate::playback::item_rate(p, &it, &mut self.media).unwrap_or((24, 1));
        let ids: Vec<String> = (first..=last).map(|f| look.recipe_at(f).to_string()).collect();
        let name = format!("{}.mov", blake3::hash(format!("freeze1|{clip}|{first}|{n}|{}", ids.join(",")).as_bytes()).to_hex().get(..24).unwrap_or_default());
        let file = root.join("frozen").join(&name);
        self.segmenting.freeze(x.item, x.source, look, first, n, file, rate)?;
        self.segmenting.labels.insert((x.item, x.source), crate::editing::step_name(&x.label, tx_later!("Freeze automatic mask")));
        Ok((0, json!({"freezing": true, "frames": n}).to_string()))
    }

    /// Each tick: quick looks that came (what plays built again) and mattes frozen (each
    /// source made a rendered matte, one undo step).
    pub(super) fn follow_segmenting(&mut self) {
        let (mut came, ended) = self.segmenting.follow();
        for (fz, r) in ended {
            let label = self.segmenting.labels.remove(&(fz.item, fz.source)).unwrap_or_else(|| text::tr(tx_later!("Freeze automatic mask")));
            let kept = r.and_then(|(w, h)| {
                let (st, _) = self.stack_of(fz.item)?;
                ensure!(st.get(fz.source).is_some_and(|s| s.kind == SourceKind::Auto), tx!("the source changed while it was frozen"));
                let list: Vec<MatteSource> = st.sources().map(|s| if s.id == fz.source { MatteSource { kind: SourceKind::Media, shape: 0, ..*s } } else { *s }).collect();
                let st = media::matte::MatteStack::from_slice(&list);
                let mut pics = A::of(&self.editing.playing()?.item(fz.item)?.1.props);
                let name = fz.file.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
                pics.insert(fz.source, A::Entry { file: name, first: fz.first, frames: fz.frames, width: w, height: h, ..A::Entry::default() });
                self.keep_stack_with(fz.item, &st, &label, Some(pics))
            });
            match kept {
                Ok(()) => came = true,
                Err(e) => self.segmenting.problem = format!("freezing: {e:#}"),
            }
        }
        if came && let Err(e) = self.follow_timeline() {
            eprintln!("automatic masks: {e:#}");
        }
    }

    /// GetMatte's part: each automatic mask's and rendered matte's own ("auto" in its
    /// source's row), the models' speeds here, what is being frozen, the last problem.
    pub(super) fn show_pictures(&self, item: u64, clip: u64, st: &media::matte::MatteStack, j: &mut Value) -> Result<()> {
        let pics = A::of(&self.editing.playing()?.item(item)?.1.props);
        let root = self.mattes_root(item).ok();
        if let Some(rows) = j.get_mut("sources").and_then(Value::as_array_mut) {
            for row in rows.iter_mut() {
                let Some(id) = row.get("id").and_then(Value::as_u64) else { continue };
                let Some(s) = st.get(id as u32).filter(|s| s.kind.is_image()) else { continue };
                let e = pics.get(&s.id).cloned().unwrap_or_default();
                let frozen = s.kind == SourceKind::Media;
                let look = root.as_ref().map(|r| A::Lookup::of(r, clip, &e, frozen)).unwrap_or_default();
                let pending: Vec<i64> = self.segmenting.pending.iter().filter(|p| p.0 == item && p.1 == s.id).map(|p| p.2).collect();
                let mut shown = A::shown(&e, &look, frozen, &pending);
                let job = self.segment_pass(item, s.id);
                shown["pass"] = json!(job.map_or(0, |p| p.id));
                if let Some(j) = job {
                    let seed = j.segment.as_ref().map_or(j.from, |g| g.run.seed);
                    shown["going"] = json!({"from": j.from, "to": j.to, "seed": seed, "done": j.done, "at": j.at});
                }
                shown["freezing"] = json!(self.segmenting.freezing.iter().any(|f| f.item == item && f.source == s.id));
                row["auto"] = shown;
            }
        }
        j["models"] = json!(A::MODELS.iter().map(|m| json!({"model": m, "fps": (self.segmenting.fps(m) * 10.0).round() / 10.0})).collect::<Vec<_>>());
        j["ai"] = json!(crate::ai_policy::level_now() != "none");
        j["problem"] = json!(self.segmenting.problem);
        Ok(())
    }
}
