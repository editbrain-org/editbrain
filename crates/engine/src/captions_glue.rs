//! Captions and subtitles in the engine (docs/compositing-audio-spec.md, step 3): caption
//! tracks (a track kind of their own, items of cued text), cues made from the transcript
//! (MakeCaptions), cues edited (AddCaption, SetCaption, SplitCaption, JoinCaptions; Trim,
//! Move, Lift work on them as on clips), the project's caption styles, and the sidecar
//! files in and out (ImportCaptions, ExportCaptions). The rules and the formats are in
//! interchange::captions.
//!
//! A caption track's props: "editbrain.language" (BCP 47), "editbrain.purpose"
//! ("captions", "subtitles", "forced") and "editbrain.caption_style" (a style's id). A cue
//! moved from its style's place keeps "editbrain.position" [x, y] (fractions of the frame).
//!
//! A child module of the controller, so it reaches its insides.

use text::{tx, tx_later};
use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1;
use interchange::captions::{self as cap, Cue, Rules};
use serde_json::{Value, json};
use timeline::{Change, Item, Source, TrackKind};

use super::Controller;

pub const LANGUAGE: &str = "editbrain.language";
pub const PURPOSE: &str = "editbrain.purpose";
pub const TRACK_STYLE: &str = "editbrain.caption_style";
pub const POSITION: &str = "editbrain.position";
/// A caption track's broadcast standard (interchange::captions::standards; none: US broadcast).
pub const STANDARD: &str = "editbrain.caption_standard";
/// The project's caption styles (its settings, not undone).
pub const STYLES: &str = "caption_styles";

/// The style every project has, unless it changes it.
pub fn default_style() -> Value {
    json!({"id": "default", "name": "Default", "font": "Noto Sans", "size": 0.045, "colour": "#ffffff", "outline": 0.0, "shadow": 0.6,
           "box": true, "box_colour": "#000000", "box_opacity": 0.6, "align": "center", "margin": 0.1})
}

fn label(l: &str, d: &str) -> String {
    if l.is_empty() { text::tr(d) } else { l.to_string() }
}

/// A cue of an item, as interchange has it.
fn cue_of(it: &Item) -> Option<Cue> {
    let Source::Caption { text, speaker, sound, .. } = &it.source else { return None };
    let position = match it.props.get(POSITION) {
        Some(timeline::Value::List(v)) if v.len() == 2 => match (&v[0], &v[1]) {
            (timeline::Value::Float(x), timeline::Value::Float(y)) => Some((*x as f32, *y as f32)),
            _ => None,
        },
        _ => None,
    };
    Some(Cue { start: it.start, end: it.end(), text: text.clone(), speaker: speaker.clone(), sound: *sound, position, italic: it.props.get("editbrain.italic").is_some_and(|v| matches!(v, timeline::Value::Bool(true))) })
}

impl Controller {
    /// A caption track's standard.
    fn standard_of(&self, track: u64) -> cap::Standard {
        let id = self.editing.playing().ok().and_then(|p| p.track(track).ok().and_then(|t| match t.props.get(STANDARD) {
            Some(timeline::Value::Text(s)) => Some(s.clone()),
            _ => None,
        }));
        cap::standard(id.as_deref().unwrap_or("us_broadcast"))
    }

    /// The shot changes of the sequence a track is on (its picture items' starts), and its frame.
    fn shot_changes(&self, track: u64) -> Result<(Vec<i64>, i64)> {
        let p = self.editing.playing()?;
        let seq = p.sequence(p.track_sequence(track)?)?;
        let mut cuts: Vec<i64> = seq.tracks.iter().filter(|t| t.kind == TrackKind::Video).flat_map(|t| t.items.iter().map(|i| i.start)).filter(|c| *c > 0).collect();
        cuts.sort();
        cuts.dedup();
        Ok((cuts, seq.frame()))
    }

    /// The project's caption styles: the default and its own.
    pub(super) fn caption_styles(&self) -> Vec<Value> {
        let mut out = vec![default_style()];
        if let Some(Value::Array(own)) = self.editing.setting(STYLES) {
            for s in own {
                match out.iter_mut().find(|x| x["id"] == s["id"]) {
                    Some(x) => *x = s.clone(),
                    None => out.push(s.clone()),
                }
            }
        }
        out
    }

    /// A caption track of `sequence`: `track` if it is one, else a new one ("C<n>") with
    /// its language and purpose, made in the same edit.
    fn caption_track(&mut self, sequence: u64, track: u64, language: &str, purpose: &str) -> Result<u64> {
        let p = self.editing.playing()?;
        if track != 0 {
            let t = p.track(track).map_err(|_| anyhow!(tx!("{track} is not a track")))?;
            ensure!(t.kind == TrackKind::Caption, tx!("track {track} is not a caption track"));
            return Ok(track);
        }
        let seq = p.sequence(sequence)?;
        let n = seq.tracks.iter().filter(|t| t.kind == TrackKind::Caption).map(|t| t.number).max().unwrap_or(0) + 1;
        let id = self.editing.add_track_kind(sequence, TrackKind::Caption, &format!("C{n}"))?;
        let mut changes = Vec::new();
        for (k, v) in [(LANGUAGE, language), (PURPOSE, if purpose.is_empty() { "captions" } else { purpose })] {
            if !v.is_empty() {
                changes.push(Change::SetProp { target: id, key: k.into(), value: Some(timeline::Value::Text(v.into())) });
            }
        }
        if !changes.is_empty() {
            self.apply_caption_changes(changes, &text::tr(tx_later!("caption track")))?;
        }
        Ok(id)
    }

    fn apply_caption_changes(&mut self, changes: Vec<Change>, label: &str) -> Result<()> {
        let apply = v1::ApplyChanges { label: label.to_string(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok(())
    }

    /// What puts `cues` on `track` (each a new item), those already on it over their times
    /// taken off first when `replace`: (removes, adds) for Editing::caption_edit.
    #[allow(clippy::type_complexity)]
    fn cue_changes(&mut self, track: u64, cues: &[Cue], replace: Option<(i64, i64)>) -> Result<(Vec<(u64, Item)>, Vec<(u64, Item)>)> {
        let frame = {
            let p = self.editing.playing()?;
            p.sequence(p.track_sequence(track)?)?.frame()
        };
        let snap = |t: i64| (t + frame / 2).div_euclid(frame) * frame;
        let (mut removes, mut adds) = (Vec::new(), Vec::new());
        let p = self.editing.playing()?.clone();
        let t = p.track(track)?;
        if let Some((a, b)) = replace {
            for it in t.items.iter().filter(|it| it.start < b && it.end() > a) {
                removes.push((track, it.clone()));
            }
        }
        let mut last_end = i64::MIN;
        for c in cues {
            let start = snap(c.start).max(last_end);
            let end = snap(c.end).max(start + frame);
            // Never over what stays on the track.
            if replace.is_none() && t.items.iter().any(|it| it.start < end && it.end() > start) {
                bail!(tx!("a cue at {start} would overlap one already on the track"));
            }
            let mut props = timeline::Props::new();
            if let Some((x, y)) = c.position {
                props.insert(POSITION.into(), timeline::Value::List(vec![timeline::Value::Float(x as f64), timeline::Value::Float(y as f64)]));
            }
            if c.italic {
                props.insert("editbrain.italic".into(), timeline::Value::Bool(true));
            }
            let item = Item { id: 0, start, dur: end - start, source: Source::Caption { text: c.text.clone(), speaker: c.speaker.clone(), style: None, sound: c.sound }, source_in: 0, slip: 0, props };
            adds.push((track, item));
            last_end = end;
        }
        Ok((removes, adds))
    }

    /// MakeCaptions: cues from the transcript's words over [from, to) by the rules.
    pub(super) fn make_captions(&mut self, x: &v1::MakeCaptions) -> Result<(u64, String)> {
        ensure!(x.sequence != 0, tx!("MakeCaptions needs a sequence"));
        let rules_json: Value = if x.rules_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.rules_json).context(tx!("rules_json"))? };
        // The broadcast standard's rules (the track's, or one named), then any given.
        let named = rules_json.get("standard").and_then(|v| v.as_str()).map(str::to_owned);
        if let Some(n) = &named {
            ensure!(cap::standards().iter().any(|s| s.id == n.as_str()), tx!("no caption standard {n:?}: {standards}", standards = cap::standards().iter().map(|s| s.id).collect::<Vec<_>>().join(", ")));
        }
        let std = match (&named, x.track) {
            (Some(n), _) => cap::standard(n),
            (None, 0) => cap::standard("us_broadcast"),
            (None, t) => self.standard_of(t),
        };
        let mut rules: Rules = std.rules(Vec::new());
        let f = |k: &str| rules_json.get(k).and_then(|v| v.as_f64());
        if let Some(v) = f("max_seconds") {
            rules.max_dur = (v * cap::FLICKS as f64) as i64;
        }
        if let Some(v) = f("min_seconds") {
            rules.min_dur = (v * cap::FLICKS as f64) as i64;
        }
        if let Some(v) = f("max_chars") {
            rules.max_chars = v as usize;
        }
        if let Some(v) = f("max_lines") {
            rules.max_lines = v as usize;
        }
        if let Some(v) = f("max_cps") {
            rules.max_cps = v;
        }
        rules.prefix = match rules_json.get("speaker").and_then(|v| v.as_str()).unwrap_or("dash") {
            "name" => cap::Prefix::Name,
            "none" => cap::Prefix::None,
            _ => cap::Prefix::Dash,
        };
        let break_at_cuts = rules_json.get("break_at_cuts").and_then(|v| v.as_bool()).unwrap_or(true);
        // The words said in the range, on the sequence's timeline.
        let (a, b) = (x.from, if x.to <= 0 { i64::MAX } else { x.to });
        let mut words = Vec::new();
        {
            let find = self.find_transcript();
            let (_, rows, trs) = crate::edit_list::words(self.editing.model()?, &find, crate::edit_list::Of::Sequence(x.sequence), None)?;
            for r in crate::edit_list::rows_json(&trs, &rows) {
                if !r["said"].as_bool().unwrap_or(true) {
                    continue;
                }
                let (s, e) = (r["start"].as_i64().unwrap_or(0), r["end"].as_i64().unwrap_or(0));
                if s < a || e > b || e <= s {
                    continue;
                }
                words.push(cap::Word { start: s, end: e, text: r["text"].as_str().unwrap_or("").trim().to_string(), speaker: r["speaker"].as_str().map(str::to_owned) });
            }
        }
        ensure!(!words.is_empty(), tx!("no transcribed words there: transcribe its clips first"));
        words.sort_by_key(|w| w.start);
        if break_at_cuts {
            let p = self.editing.playing()?;
            rules.cuts = p.sequence(x.sequence)?.tracks.iter().filter(|t| t.kind == TrackKind::Video).flat_map(|t| t.items.iter().map(|i| i.start)).filter(|c| *c > a && *c < b).collect();
        }
        let (cues, mut report) = cap::make(&words, &rules);
        let frame = self.editing.playing()?.sequence(x.sequence)?.frame();
        let mut cuts = rules.cuts.clone();
        if !break_at_cuts {
            let p = self.editing.playing()?;
            cuts = p.sequence(x.sequence)?.tracks.iter().filter(|t| t.kind == TrackKind::Video).flat_map(|t| t.items.iter().map(|i| i.start)).filter(|c| *c > 0).collect();
        }
        // Kept to the standard: shot changes, gaps, least and most times.
        let (cues, conformed) = std.conform(&cues, &cuts, frame);
        report.extend(conformed);
        let track = self.caption_track(x.sequence, x.track, &x.language, &x.purpose)?;
        if x.track == 0 || named.is_some() {
            self.apply_caption_changes(vec![Change::SetProp { target: track, key: STANDARD.into(), value: Some(timeline::Value::Text(std.id.into())) }], &text::tr(tx_later!("caption standard")))?;
        }
        let lo = cues.first().map_or(a, |c| c.start);
        let hi = cues.last().map_or(a, |c| c.end);
        let (removes, adds) = self.cue_changes(track, &cues, Some((lo, hi)))?;
        self.editing.caption_edit(&label(&x.label, tx_later!("make captions")), removes, adds)?;
        Ok((track, json!({"track": track, "cues": cues.len(), "standard": std.id, "report": report}).to_string()))
    }

    /// ConformCaptions: a caption track kept to its standard (or one named, which becomes
    /// its standard), as far as can be without losing words; one undo step.
    pub(super) fn conform_captions(&mut self, x: &v1::ConformCaptions) -> Result<(u64, String)> {
        let (cues, _) = self.cues_of(x.track)?;
        if !x.standard.is_empty() {
            ensure!(cap::standards().iter().any(|s| s.id == x.standard), tx!("no caption standard {standard:?}: {standards}", standard = x.standard, standards = cap::standards().iter().map(|s| s.id).collect::<Vec<_>>().join(", ")));
            self.apply_caption_changes(vec![Change::SetProp { target: x.track, key: STANDARD.into(), value: Some(timeline::Value::Text(x.standard.clone())) }], &text::tr(tx_later!("caption standard")))?;
        }
        let std = self.standard_of(x.track);
        let (cuts, frame) = self.shot_changes(x.track)?;
        let old: Vec<Cue> = cues.iter().map(|(_, c)| c.clone()).collect();
        let (fixed, report) = std.conform(&old, &cuts, frame);
        let p = self.editing.playing()?.clone();
        let t = p.track(x.track)?;
        // The items in place, each cue's speaker, style and sound kept by its start.
        let removes: Vec<(u64, Item)> = t.items.iter().map(|it| (x.track, it.clone())).collect();
        let mut adds = Vec::new();
        for c in &fixed {
            let was = t.items.iter().filter(|it| it.start <= c.start.max(it.start)).min_by_key(|it| (it.start - c.start).abs()).cloned();
            let (speaker, style, sound, props) = match was.as_ref().map(|w| (&w.source, &w.props)) {
                Some((Source::Caption { speaker, style, sound, .. }, props)) => (speaker.clone(), style.clone(), *sound, props.clone()),
                _ => (c.speaker.clone(), None, c.sound, timeline::Props::new()),
            };
            adds.push((x.track, Item { id: 0, start: c.start, dur: c.end - c.start, source: Source::Caption { text: c.text.clone(), speaker, style, sound }, source_in: 0, slip: 0, props }));
        }
        let changed = fixed.len() != old.len() || fixed.iter().zip(&old).any(|(a, b)| (a.start, a.end, &a.text) != (b.start, b.end, &b.text));
        if changed {
            self.editing.caption_edit(&if x.label.is_empty() { tx!("conform to {standard}", standard = std.name).shown() } else { x.label.clone() }, removes, adds)?;
        }
        Ok((0, json!({"standard": std.id, "cues": fixed.len(), "changed": changed, "report": report}).to_string()))
    }

    pub(super) fn add_caption(&mut self, x: &v1::AddCaption) -> Result<(u64, String)> {
        ensure!(x.dur > 0, tx!("a caption needs a length"));
        let c = Cue { speaker: (!x.speaker.is_empty()).then(|| x.speaker.clone()), sound: x.sound, ..Cue::new(x.start, x.start + x.dur, &x.text) };
        let (removes, adds) = self.cue_changes(x.track, &[c], None)?;
        let id = self.editing.caption_edit(&label(&x.label, tx_later!("add caption")), removes, adds)?.first().copied().unwrap_or(0);
        Ok((id, json!({"item": id}).to_string()))
    }

    /// The caption item `id` and its track.
    fn caption_item(&self, id: u64) -> Result<(u64, Item)> {
        let p = self.editing.playing()?;
        let (t, it) = p.item(id).map_err(|_| anyhow!(tx!("{id} is not an item")))?;
        ensure!(matches!(it.source, Source::Caption { .. }), tx!("item {id} is not a caption"));
        Ok((t.id, it.clone()))
    }

    pub(super) fn set_caption(&mut self, x: &v1::SetCaption) -> Result<(u64, String)> {
        let (track, it) = self.caption_item(x.item)?;
        let v: Value = if x.fields_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.fields_json).context(tx!("fields_json"))? };
        let Source::Caption { mut text, mut speaker, mut style, mut sound } = it.source.clone() else { unreachable!() };
        if let Some(t) = v.get("text").and_then(|t| t.as_str()) {
            text = t.to_string();
        }
        if let Some(s) = v.get("speaker") {
            speaker = s.as_str().filter(|s| !s.is_empty()).map(str::to_owned);
        }
        if let Some(s) = v.get("style") {
            style = s.as_str().filter(|s| !s.is_empty()).map(str::to_owned);
            if let Some(id) = &style {
                ensure!(self.caption_styles().iter().any(|x| x["id"] == id.as_str()), tx!("no caption style {id:?}"));
            }
        }
        if let Some(s) = v.get("sound").and_then(|s| s.as_bool()) {
            sound = s;
        }
        let mut new = it.clone();
        new.source = Source::Caption { text, speaker, style, sound };
        if let Some(pos) = v.get("position") {
            match pos.as_array() {
                Some(a) if a.len() == 2 => {
                    let (px, py) = (a[0].as_f64().unwrap_or(0.5), a[1].as_f64().unwrap_or(0.9));
                    ensure!((0.0..=1.0).contains(&px) && (0.0..=1.0).contains(&py), tx!("a caption's position is [x, y], each 0 to 1"));
                    new.props.insert(POSITION.into(), timeline::Value::List(vec![timeline::Value::Float(px), timeline::Value::Float(py)]));
                }
                _ => {
                    new.props.remove(POSITION);
                }
            }
        }
        if let Some(i) = v.get("italic").and_then(|i| i.as_bool()) {
            if i {
                new.props.insert("editbrain.italic".into(), timeline::Value::Bool(true));
            } else {
                new.props.remove("editbrain.italic");
            }
        }
        self.editing.caption_edit(&label(&x.label, tx_later!("caption")), vec![(track, it)], vec![(track, new)])?;
        Ok((0, String::new()))
    }

    pub(super) fn split_caption(&mut self, x: &v1::SplitCaption) -> Result<(u64, String)> {
        let (track, it) = self.caption_item(x.item)?;
        let frame = {
            let p = self.editing.playing()?;
            p.sequence(p.track_sequence(track)?)?.frame()
        };
        let at = (x.at + frame / 2).div_euclid(frame) * frame;
        ensure!(at > it.start && at < it.end(), tx!("split a caption within it"));
        let Source::Caption { text, speaker, style, sound } = it.source.clone() else { unreachable!() };
        // The words shared by time: those before the split's share of the cue go first.
        let words: Vec<&str> = text.split_whitespace().collect();
        let k = ((at - it.start) as f64 / it.dur as f64 * words.len() as f64).round().clamp(1.0, (words.len().max(2) - 1) as f64) as usize;
        let (a, b) = (words[..k.min(words.len())].join(" "), words[k.min(words.len())..].join(" "));
        let left = Item { dur: at - it.start, source: Source::Caption { text: cap::break_lines(&a.split(' ').collect::<Vec<_>>(), 42).join("\n"), speaker: speaker.clone(), style: style.clone(), sound }, ..it.clone() };
        let right = Item { id: 0, start: at, dur: it.end() - at, source: Source::Caption { text: cap::break_lines(&b.split(' ').collect::<Vec<_>>(), 42).join("\n"), speaker, style, sound }, ..it.clone() };
        let ids = self.editing.caption_edit(&label(&x.label, tx_later!("split caption")), vec![(track, it)], vec![(track, left), (track, right)])?;
        let rid = ids.get(1).copied().unwrap_or(0);
        Ok((rid, json!({"item": rid}).to_string()))
    }

    pub(super) fn join_captions(&mut self, x: &v1::JoinCaptions) -> Result<(u64, String)> {
        ensure!(x.items.len() >= 2, tx!("join two captions or more"));
        let mut got: Vec<(u64, Item)> = x.items.iter().map(|i| self.caption_item(*i)).collect::<Result<_>>()?;
        got.sort_by_key(|(_, it)| it.start);
        let track = got[0].0;
        ensure!(got.iter().all(|(t, _)| *t == track), tx!("join captions on one track"));
        let first = got[0].1.clone();
        let end = got.iter().map(|(_, it)| it.end()).max().unwrap_or(first.end());
        let text: Vec<String> = got.iter().filter_map(|(_, it)| cue_of(it).map(|c| c.text.replace('\n', " "))).collect();
        let words: Vec<String> = text.join(" ").split_whitespace().map(str::to_owned).collect();
        let joined = cap::break_lines(&words.iter().map(String::as_str).collect::<Vec<_>>(), 42).join("\n");
        let Source::Caption { speaker, style, sound, .. } = first.source.clone() else { unreachable!() };
        let removes: Vec<(u64, Item)> = got.iter().map(|(t, it)| (*t, it.clone())).collect();
        let joined_item = Item { dur: end - first.start, source: Source::Caption { text: joined, speaker, style, sound }, ..first.clone() };
        self.editing.caption_edit(&label(&x.label, tx_later!("join captions")), removes, vec![(track, joined_item)])?;
        Ok((first.id, json!({"item": first.id}).to_string()))
    }

    pub(super) fn set_caption_style(&mut self, x: &v1::SetCaptionStyle) -> Result<(u64, String)> {
        let v: Value = serde_json::from_str(&x.style_json).context(tx!("style_json"))?;
        let id = v.get("id").and_then(|i| i.as_str()).filter(|i| !i.is_empty()).ok_or_else(|| anyhow!(tx!("a caption style needs an \"id\"")))?.to_string();
        let mut own: Vec<Value> = match self.editing.setting(STYLES) {
            Some(Value::Array(a)) => a.clone(),
            _ => Vec::new(),
        };
        own.retain(|s| s["id"] != id.as_str());
        if !x.remove {
            // What it doesn't say, the default's.
            let mut s = default_style();
            for (k, val) in v.as_object().into_iter().flatten() {
                s[k] = val.clone();
            }
            ensure!(s["size"].as_f64().is_some_and(|z| z > 0.0 && z < 0.5), tx!("a style's size is a fraction of the frame's height, 0 to 0.5"));
            own.push(s);
        } else {
            ensure!(id != "default", tx!("the default style can be changed, not taken away"));
        }
        self.editing.set_setting(STYLES, Some(Value::Array(own)))?;
        crate::caption_draw::set_styles(self.caption_styles());
        let _ = self.follow_timeline();
        Ok((0, String::new()))
    }

    pub(super) fn import_captions(&mut self, x: &v1::ImportCaptions) -> Result<(u64, String)> {
        ensure!(x.sequence != 0, tx!("ImportCaptions needs a sequence"));
        let format = if x.format.is_empty() { cap::format_of(&x.path).ok_or_else(|| anyhow!(tx!("{path}: say its format (srt, vtt, sbv, scc)", path = x.path)))? } else { x.format.as_str() };
        let text = std::fs::read_to_string(&x.path).with_context(|| tx!("reading {path}", path = x.path))?;
        let mut cues = cap::read(format, &text)?;
        for c in cues.iter_mut() {
            c.start += x.offset;
            c.end += x.offset;
        }
        cues.retain(|c| c.end > 0);
        ensure!(!cues.is_empty(), tx!("{path}: no cues in it", path = x.path));
        let track = self.caption_track(x.sequence, x.track, &x.language, &x.purpose)?;
        let (lo, hi) = (cues.first().map_or(0, |c| c.start), cues.last().map_or(0, |c| c.end));
        let (removes, adds) = self.cue_changes(track, &cues, Some((lo, hi)))?;
        self.editing.caption_edit(&label(&x.label, tx_later!("import captions")), removes, adds)?;
        Ok((track, json!({"track": track, "cues": cues.len()}).to_string()))
    }

    /// A caption track's cues, in order.
    fn cues_of(&self, track: u64) -> Result<(Vec<(u64, Cue)>, timeline::Props)> {
        let p = self.editing.playing()?;
        let t = p.track(track).map_err(|_| anyhow!(tx!("{track} is not a track")))?;
        ensure!(t.kind == TrackKind::Caption, tx!("track {track} is not a caption track"));
        Ok((t.items.iter().filter_map(|it| cue_of(it).map(|c| (it.id, c))).collect(), t.props.clone()))
    }

    pub(super) fn export_captions(&mut self, x: &v1::ExportCaptions) -> Result<(u64, String)> {
        let (cues, props) = self.cues_of(x.track)?;
        let format = if x.format.is_empty() { cap::format_of(&x.path).ok_or_else(|| anyhow!(tx!("{path}: say its format (srt, vtt, sbv, scc, ttml)", path = x.path)))? } else { x.format.as_str() };
        let mut cues: Vec<Cue> = cues.into_iter().map(|(_, c)| c).collect();
        for c in cues.iter_mut() {
            c.start += x.offset;
            c.end += x.offset;
            if x.strip_styling {
                c.italic = false;
                c.position = None;
            }
        }
        let lang = match props.get(LANGUAGE) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => String::new(),
        };
        let (text, report) = match format {
            "srt" => (cap::write_srt(&cues, x.speakers), Vec::new()),
            "vtt" => (cap::write_vtt(&cues, x.speakers), Vec::new()),
            "sbv" => (cap::write_sbv(&cues, x.speakers), Vec::new()),
            "scc" => cap::write_scc(&cues, x.speakers),
            "ttml" => (cap::write_ttml(&cues, &lang, x.speakers), Vec::new()),
            f => bail!(tx!("no caption format {f:?}: srt, vtt, sbv, scc, ttml")),
        };
        std::fs::write(&x.path, text).with_context(|| tx!("writing {path}", path = x.path))?;
        Ok((0, json!({"path": x.path, "cues": cues.len(), "report": report}).to_string()))
    }

    /// GetCaptions: a track's cues, with their reading speed and what breaks the limits.
    pub(super) fn get_captions(&self, track: u64) -> Result<Value> {
        let (cues, props) = self.cues_of(track)?;
        let text = |k: &str| match props.get(k) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => String::new(),
        };
        let style_id = text(TRACK_STYLE);
        let std = self.standard_of(track);
        let (cuts, frame) = self.shot_changes(track)?;
        let plain: Vec<Cue> = cues.iter().map(|(_, c)| c.clone()).collect();
        let warnings = std.check(&plain, &cuts, frame);
        let p = self.editing.playing()?;
        let rows: Vec<Value> = cues
            .iter()
            .zip(warnings)
            .map(|((id, c), warn)| {
                let style = p.item(*id).ok().and_then(|(_, it)| match &it.source {
                    Source::Caption { style, .. } => style.clone(),
                    _ => None,
                });
                json!({"item": id, "start": c.start, "end": c.end, "text": c.text, "speaker": c.speaker, "sound": c.sound, "italic": c.italic,
                       "style": style, "position": c.position.map(|(x, y)| json!([(x as f64 * 1e4).round() / 1e4, (y as f64 * 1e4).round() / 1e4])), "cps": (c.cps() * 10.0).round() / 10.0, "warnings": warn})
            })
            .collect();
        Ok(json!({"track": track, "language": text(LANGUAGE), "purpose": if text(PURPOSE).is_empty() { "captions".into() } else { text(PURPOSE) }, "style": if style_id.is_empty() { "default".into() } else { style_id }, "standard": std.id,
            "standards": cap::standards().iter().map(|s| json!({"id": s.id, "name": s.name, "max_chars": s.max_chars, "max_lines": s.max_lines, "max_cps": s.max_cps, "max_wpm": s.max_wpm,
                "min_seconds": s.min_dur as f64 / cap::FLICKS as f64, "max_seconds": s.max_dur as f64 / cap::FLICKS as f64, "min_gap_frames": s.min_gap_frames, "snap_frames": s.snap_frames, "safe": s.safe})).collect::<Vec<_>>(), "cues": rows}))
    }
}
