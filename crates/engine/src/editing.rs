//! Timeline editing commands and project queries: the open project file and the
//! commands that change it. Timeline content crosses the API as the timeline crate's
//! own JSON, so new kinds of object or property need no API change.

use text::{tx, tx_later};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command};
use project::Document;
use timeline::{Change, Place, Props, Source, SourceEdit, TrackKind, Value};


/// View values holding an object's marks: never undone, kept in the project.
pub const MARK_IN: &str = "editbrain.mark_in";
pub const MARK_OUT: &str = "editbrain.mark_out";
/// View value of an object whose marks an edit changed: {"<undo step>": [in before, out
/// before, in after, out after]}, so undoing that step puts its marks back and redo
/// takes them again. Only marks changed inside a transaction (with its edits) are kept.
pub const MARKS_UNDO: &str = "editbrain.marks_undo";
/// Steps kept per object.
const MARKS_UNDO_KEEP: usize = 200;

type Marks = (Option<i64>, Option<i64>);

pub struct Editing {
    open: Option<(PathBuf, Document)>,
    /// The engine's sync rules setting: on unless switched off.
    pub rules: bool,
    /// View changes waiting for the state stream.
    views: Vec<v1::ViewUpdate>,
    /// The connection whose request is being handled, and the one that opened the
    /// preview: it alone reads the project with the preview in it.
    pub client: u64,
    owner: u64,
    /// Marks as they were before the open transaction or preview changed them.
    held_marks: std::collections::BTreeMap<u64, Marks>,
    /// Objects with MARKS_UNDO, found when the project opened.
    marked: std::collections::BTreeSet<u64>,
    /// The bins and sequences this engine holds in the open project.
    pub holding: crate::locks::Shared,
    /// Whole-project work finding bins not read says so (NeedsAllBins), for the
    /// controller to read them in the background and run it again; off, they are read
    /// there and then.
    pub in_background: bool,
}

impl Default for Editing {
    fn default() -> Self {
        Editing { open: None, rules: true, views: Vec::new(), client: 0, owner: 0, held_marks: Default::default(), marked: Default::default(), holding: Default::default(), in_background: false }
    }
}

/// Whole-project work needs bins and sequences not read yet: nothing was done; the
/// controller reads them in the background and runs it again.
#[derive(Debug)]
pub struct NeedsAllBins;

impl std::fmt::Display for NeedsAllBins {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("every bin is to be read first")
    }
}

impl std::error::Error for NeedsAllBins {}

/// A project opened as this machine and login: whose history (undo steps and view) it
/// keeps. The login's number, not the user's name, which may change.
fn open_doc(path: &Path) -> Result<Document> {
    let me = crate::machine::this();
    let uid = platform::user::uid();
    let who = format!("{}-{uid}", me.id.get(..12).unwrap_or(&me.id));
    Document::open_as(path, &who).with_context(|| tx!("opening {path}", path = path.display()))
}

/// Whether what an edit made plays within its media; a refusal saying why not if it
/// does not. Trims, slips, slides and speed changes are checked, so none puts a piece
/// further past what it plays; source edits are, so nothing is cut in longer than its
/// source.
pub type Check<'a> = &'a mut dyn FnMut(&timeline::Project, &timeline::Applied, Held) -> std::result::Result<(), String>;

/// What a check holds an edit to.
#[derive(Clone, Copy, Debug)]
pub enum Held<'a> {
    /// A trim, slip, slide or speed change: no piece it places plays further outside its
    /// media than it did.
    Moved,
    /// A source edit: these items, the ones it cut in, play media that is there.
    CutIn(&'a [u64]),
}

/// One of a setting's choices, by its name in JSON ("flow", "left_out").
fn choice<T: serde::de::DeserializeOwned>(name: &str, v: &str) -> Result<T> {
    serde_json::from_value(serde_json::Value::String(v.into())).with_context(|| tx!("{name} {v:?} is not one of the choices"))
}

/// A sync rule would not make an edit; nothing changed.
#[derive(Debug)]
pub struct Refused(pub String);

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Refused {}

fn refused(e: project::Error) -> anyhow::Error {
    match e {
        project::Error::Timeline(timeline::Error::Refused(why)) => Refused(why).into(),
        e => e.into(),
    }
}

fn props(json: &str) -> Result<Props> {
    if json.trim().is_empty() {
        return Ok(Props::new());
    }
    serde_json::from_str(json).context(tx!("props_json must be a JSON object"))
}

fn place(p: Option<v1::Placed>) -> Result<Place> {
    let p = p.ok_or_else(|| anyhow!(tx!("nothing to place")))?;
    let source = match p.clip {
        0 => Source::Media { media: crate::libraries::canonical_or_given(p.media), channel: p.channel },
        clip => Source::Clip { clip, track: p.clip_track },
    };
    Ok(Place { source, source_in: p.source_in, dur: p.dur, slip: 0, props: props(&p.props_json)? })
}

fn plays_clip(p: &timeline::Project, sequence: u64, clip: u64) -> bool {
    p.sequence(sequence)
        .is_ok_and(|s| s.tracks.iter().flat_map(|t| &t.items).any(|i| matches!(&i.source, Source::Clip { clip: c, .. } if *c == clip)))
}

/// A SequenceFormat as the timeline's change: what it leaves out is left.
fn format_change(f: Option<&v1::SequenceFormat>) -> Result<timeline::format::FormatChange> {
    let Some(f) = f else { return Ok(Default::default()) };
    let both = |a: Option<i64>, b: Option<i64>, what: &str| match (a, b) {
        (Some(a), Some(b)) => Ok(Some((a, b))),
        (None, None) => Ok(None),
        _ => Err(anyhow!(tx!("a sequence's {what} is set as both its numbers"))),
    };
    Ok(timeline::format::FormatChange {
        size: both(f.width.map(i64::from), f.height.map(i64::from), "size")?.map(|(w, h)| (w as u32, h as u32)),
        rate: both(f.rate_num, f.rate_den, "rate")?,
        aspect: both(f.aspect_num, f.aspect_den, "pixel aspect")?,
        fit: f.fit.clone(),
        color: f.color.clone(),
    })
}

/// An undo step's name: the one the command gave, else `default` (a `tx_later!` text)
/// in the engine's language. A step is named as it is made and keeps that name.
pub(crate) fn step_name(l: &str, default: &str) -> String {
    if l.is_empty() { text::tr(default) } else { l.into() }
}

fn label(l: &str, default: &str) -> String {
    step_name(l, default)
}

/// As `label`, for a default with values in it.
fn label_or(l: &str, default: text::Text) -> String {
    if l.is_empty() { default.shown() } else { l.into() }
}

impl Editing {
    /// The open project's file.
    pub fn path(&self) -> Option<&Path> {
        self.open.as_ref().map(|(p, _)| p.as_path())
    }

    /// The document opened as this engine's: what it holds starts empty, and every edit
    /// takes the bins and sequences it changes, or is refused.
    fn opened(&mut self, path: &Path, mut doc: Document) {
        self.close_for_good();
        {
            let mut h = self.holding.lock().unwrap();
            h.project = Some(path.to_path_buf());
            h.units.clear();
        }
        // A locked track refuses every edit to what is on it (timeline::locked_by), before
        // the bins held elsewhere are asked about.
        let mut bins = crate::locks::guard(self.holding.clone());
        doc.set_guard(Some(Box::new(move |p, changes, units| {
            if let Some(why) = timeline::locked_by(p, changes) {
                return Err(why);
            }
            // The production's AI policy: made media it doesn't allow (ai_policy.rs).
            if let Some(why) = crate::ai_policy::refuse_made(changes) {
                return Err(why);
            }
            bins(p, changes, units)
        })));
        doc.set_maker(Some(crate::machine::this().user));
        crate::ai_policy::hold(&crate::ai_policy::read(&doc));
        self.open = Some((path.to_path_buf(), doc));
        crate::colour::set_project(self.uid());
    }

    /// SetAIPolicy: the production's AI policy changed (unlocked with its password or
    /// recovery code if locked); result {"level", "locked", "recovery"}.
    pub fn set_ai_policy(&mut self, x: &v1::SetAiPolicy) -> Result<(u64, String)> {
        let now = crate::ai_policy::read(self.doc()?);
        let who = crate::machine::this().user;
        let (policy, code) = crate::ai_policy::next(&now, x, &who, &crate::trash::now_local())?;
        self.doc()?.set_setting(crate::ai_policy::POLICY, Some(policy.clone())).map_err(refused)?;
        crate::ai_policy::hold(&policy);
        let out = serde_json::json!({"level": crate::ai_policy::level(&policy), "locked": crate::ai_policy::locked(&policy), "recovery": code});
        Ok((0, out.to_string()))
    }

    /// The open project's AI policy as anyone may read it (ai_policy::shown).
    pub fn ai_policy(&self) -> serde_json::Value {
        let p = self.open.as_ref().map(|(_, d)| crate::ai_policy::read(d)).unwrap_or_else(|| serde_json::json!({}));
        crate::ai_policy::shown(&p)
    }

    /// The user named again (SetUserName): new bins are theirs under the new name.
    pub fn renamed_user(&mut self) {
        if let Some((_, d)) = self.open.as_mut() {
            d.set_maker(Some(crate::machine::this().user));
        }
    }

    /// The user's bin view as kept: (not_mine, show_all, hidden).
    fn bin_view_kept(&self) -> (bool, bool, Vec<u64>) {
        let user = crate::machine::this().user;
        let Some((path, _)) = self.open.as_ref() else { return (false, false, Vec::new()) };
        let v: serde_json::Value = match project::bin_view(path, &user) {
            Ok(v) => v.and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default(),
            Err(e) => {
                eprintln!("reading the bin view: {e:#}");
                serde_json::Value::Null
            }
        };
        let hidden = v["hidden"].as_array().map(|a| a.iter().filter_map(|i| i.as_u64()).collect()).unwrap_or_default();
        (v["not_mine"].as_bool().unwrap_or(false), v["show_all"].as_bool().unwrap_or(false), hidden)
    }

    /// Which bins the user sees (GetBinView).
    /// Every bin and folder, read or not (from the index rows: a bin is read only when it
    /// is opened).
    pub fn bin_view(&mut self) -> Result<serde_json::Value> {
        use timeline::media_use::BIN;
        use timeline::units::FOLDER;
        let user = crate::machine::this().user;
        let (not_mine, show_all, hidden) = self.bin_view_kept();
        let all = self.every_object(&|o| o.kind == BIN || o.kind == FOLDER)?;
        let by_id: std::collections::HashMap<u64, &timeline::Object> = all.iter().map(|o| (o.id, o)).collect();
        let text = |o: &timeline::Object, k: &str| match o.props.get(k) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => String::new(),
        };
        let mut bins = serde_json::Map::new();
        let mut count = 0;
        for o in &all {
            let made_by = text(o, project::MADE_BY);
            let from_others = matches!(o.props.get(project::HIDE_FROM_OTHERS), Some(timeline::Value::Bool(true)));
            // Hidden by you: it, or a folder it is in.
            let mut by_you = false;
            let mut at = Some(o.id);
            let mut steps = 0;
            while let Some(id) = at {
                if hidden.contains(&id) {
                    by_you = true;
                    break;
                }
                at = by_id.get(&id).and_then(|o| match o.props.get("editbrain.parent") {
                    Some(timeline::Value::Int(i)) => u64::try_from(*i).ok(),
                    _ => None,
                });
                steps += 1;
                if steps > 64 {
                    break;
                }
            }
            let theirs = !made_by.is_empty() && made_by != user;
            let why = if theirs && from_others {
                format!("Hidden from others by {made_by}")
            } else if by_you {
                "Hidden by you".into()
            } else if theirs && not_mine && o.kind == BIN {
                "Not yours".into()
            } else {
                String::new()
            };
            if !why.is_empty() && !show_all && o.kind == BIN {
                count += 1;
            }
            bins.insert(o.id.to_string(), serde_json::json!({"made_by": made_by, "hidden_from_others": from_others, "why": why}));
        }
        Ok(serde_json::json!({"user": user, "not_mine": not_mine, "show_all": show_all, "hidden": hidden, "bins": bins, "count": count}))
    }

    /// Change the user's bin view (SetBinView).
    pub fn set_bin_view(&mut self, v: &v1::SetBinView) -> Result<()> {
        use timeline::media_use::BIN;
        use timeline::units::FOLDER;
        let (mut not_mine, mut show_all, mut hidden) = self.bin_view_kept();
        {
            let p = self.model()?;
            for id in v.hide.iter().chain(&v.unhide) {
                ensure!(p.objects.get(id).is_some_and(|o| o.kind == BIN || o.kind == FOLDER), tx!("{id} is not a bin or folder of the open project"));
            }
        }
        not_mine = v.not_mine.unwrap_or(not_mine);
        show_all = v.show_all.unwrap_or(show_all);
        hidden.retain(|id| !v.unhide.contains(id));
        for id in &v.hide {
            if !hidden.contains(id) {
                hidden.push(*id);
            }
        }
        // Gone bins forgotten.
        let p = self.model()?;
        hidden.retain(|id| p.objects.contains_key(id));
        let user = crate::machine::this().user;
        let path = self.path().ok_or_else(|| anyhow!(tx!("no project is open")))?.to_path_buf();
        project::set_bin_view(&path, &user, &serde_json::json!({"not_mine": not_mine, "show_all": show_all, "hidden": hidden}).to_string())?;
        Ok(())
    }

    /// Bins the user made hidden from everyone else, or shown again (HideFromOthers).
    pub fn hide_from_others(&mut self, h: &v1::HideFromOthers) -> Result<()> {
        use timeline::media_use::BIN;
        ensure!(!h.ids.is_empty(), tx!("name the bins to hide from others"));
        let user = crate::machine::this().user;
        let mut changes = Vec::new();
        {
            let p = self.model()?;
            for id in &h.ids {
                let o = p.objects.get(id).filter(|o| o.kind == BIN).ok_or_else(|| anyhow!(tx!("{id} is not a bin of the open project")))?;
                let name = p.name_of(*id);
                match o.props.get(project::MADE_BY) {
                    Some(timeline::Value::Text(m)) if *m == user => {}
                    Some(timeline::Value::Text(m)) if !m.is_empty() => return Err(Refused(format!("{name} was made by {m}: only they can hide it from others")).into()),
                    _ => return Err(Refused(format!("{name} is from before bins recorded who made them: it's everyone's, so nobody can hide it from others")).into()),
                }
                changes.push(Change::SetProp { target: *id, key: project::HIDE_FROM_OTHERS.into(), value: h.on.then_some(timeline::Value::Bool(true)) });
            }
        }
        let label = match (h.ids.len(), h.on) {
            (1, true) => text::tr(tx_later!("Hide a bin from others")),
            (1, false) => text::tr(tx_later!("Show a bin to others")),
            (n, true) => tx!("Hide {n} bins from others").shown(),
            (n, false) => tx!("Show {n} bins to others").shown(),
        };
        self.doc()?.apply(&label, &changes)?;
        Ok(())
    }

    /// The bin or sequence `id` is (None: it is neither).
    pub fn unit_of(&self, id: u64) -> Option<timeline::units::Unit> {
        use timeline::units::Unit;
        let (_, d) = self.open.as_ref()?;
        let p = d.project();
        if p.sequences.contains_key(&id) || d.unit_of(id) == Some(Unit::Sequence(id)) {
            Some(Unit::Sequence(id))
        } else if p.objects.get(&id).is_some_and(|o| o.kind == timeline::media_use::BIN) {
            Some(Unit::Bin(id))
        } else {
            None
        }
    }

    /// Whether the open project has bin or sequence `u`, read or not.
    pub fn has_unit(&self, u: timeline::units::Unit) -> bool {
        match u {
            timeline::units::Unit::Bin(id) | timeline::units::Unit::Sequence(id) => self.unit_of(id) == Some(u),
            timeline::units::Unit::Project => self.open.is_some(),
        }
    }

    /// A bin's or sequence's name, for a person to read, read or not.
    pub fn unit_name(&self, u: timeline::units::Unit) -> String {
        let Some((_, d)) = self.open.as_ref() else { return "a sequence".into() };
        if let timeline::units::Unit::Sequence(id) = u
            && !d.project().sequences.contains_key(&id)
            && let Some(n) = d.indexed_name(u)
        {
            return n.to_string();
        }
        crate::locks::name_of(d.project(), u)
    }

    /// The bin or sequence `id` is in (a clip's bin; an item's sequence).
    pub fn home_of(&self, id: u64) -> Option<timeline::units::Unit> {
        self.open.as_ref().and_then(|(_, d)| d.unit_of(id))
    }

    /// Read back what someone else wrote to the open project's files: whether anything
    /// changed here.
    pub fn follow_with(&mut self, look: project::Look) -> Result<bool> {
        let Some((_, d)) = &mut self.open else { return Ok(false) };
        Ok(!d.follow_with(look)?.is_empty())
    }

    /// What reads the open project's files for `follow_with`, on a thread of its own.
    pub fn looker(&self) -> Option<project::Looker> {
        self.open.as_ref().map(|(_, d)| d.looker())
    }

    /// Why the open project can't be changed, if it is open read-only.
    pub fn read_only(&self) -> Option<&str> {
        self.open.as_ref().and_then(|(_, d)| d.read_only())
    }

    /// The open project's own id.
    pub fn uid(&self) -> Option<String> {
        self.open.as_ref().map(|(_, d)| d.uid())
    }

    /// What a list of projects shows of the open one.
    /// The open project's summary, with or without its "media".
    pub fn summary_with(&self, media: bool) -> Option<serde_json::Value> {
        self.open.as_ref().map(|(_, d)| d.summary_with(media))
    }

    /// Wait until every edit made so far is in the project's files. Called before a bin
    /// or sequence is let go of: whoever takes it next reads its file, and the writer
    /// is a thread behind the edits (an engine that opened the project just after
    /// another let go of a new bin did not find the bin).
    pub fn written(&self) {
        if let Some((_, d)) = self.open.as_ref() {
            if let Err(e) = d.flush() {
                eprintln!("waiting for the project's files before letting go: {e:#}");
            }
        }
    }

    /// Save now (see project::Document::save).
    pub fn save(&self) -> Result<()> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        Ok(d.save()?)
    }

    /// A copy of the open project, as committed, at `to`.
    pub fn copy_to(&self, to: &Path) -> Result<()> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        ensure!(!d.in_transaction() && !d.in_preview(), tx!("commit or abort the open transaction or preview first"));
        Ok(d.copy_to(to)?)
    }

    /// What a travel copy read (`a`) would bring into the open project, or with `apply`
    /// bring it, as one undo step (project::bring_back).
    pub fn bring_back(&mut self, a: &project::bring_back::Away, mark: timeline::Value, apply: bool) -> Result<serde_json::Value> {
        let d = self.doc()?;
        ensure!(!d.in_transaction() && !d.in_preview(), tx!("commit or abort the open transaction or preview first"));
        Ok(d.bring_back(a, mark, apply)?)
    }

    /// The open project's sequences, by id.
    pub fn sequence_ids(&self) -> Vec<timeline::Id> {
        self.open.as_ref().map_or_else(Vec::new, |(_, d)| {
            d.sequence_units().into_iter().filter_map(|u| match u {
                timeline::units::Unit::Sequence(id) => Some(id),
                _ => None,
            }).collect()
        })
    }

    /// One of the open project's settings (not undone).
    pub fn setting(&self, key: &str) -> Option<&serde_json::Value> {
        self.open.as_ref().and_then(|(_, d)| d.setting(key))
    }

    /// Set (None: remove) one of the open project's settings.
    pub fn set_setting(&mut self, key: &str, value: Option<serde_json::Value>) -> Result<()> {
        Ok(self.doc()?.set_setting(key, value)?)
    }

    /// A new track of `kind` on `sequence`, one undo step; its id.
    pub fn add_track_kind(&mut self, sequence: u64, kind: TrackKind, name: &str) -> Result<u64> {
        Ok(self.doc()?.edit(&tx!("new track {name}").shown(), |p| p.add_track(sequence, kind, name))?)
    }

    /// Captions edited as one undo step (captions_glue): `removes` taken off, then `adds`
    /// put on, each (track, item); an added item with id 0 is given a new one. The ids of
    /// those added, in order.
    pub fn caption_edit(&mut self, label: &str, removes: Vec<(u64, timeline::Item)>, adds: Vec<(u64, timeline::Item)>) -> Result<Vec<u64>> {
        let mut ids = Vec::new();
        self.doc()?.edit(label, |p| {
            let mut changes: Vec<timeline::Change> = removes.into_iter().map(|(track, item)| timeline::Change::RemoveItem { track, item }).collect();
            for (track, mut item) in adds {
                if item.id == 0 {
                    item.id = p.alloc();
                }
                ids.push(item.id);
                changes.push(timeline::Change::AddItem { track, item });
            }
            p.apply_changes(&changes)
        })?;
        Ok(ids)
    }

    fn doc(&mut self) -> Result<&mut Document> {
        self.open.as_mut().map(|(_, d)| d).ok_or_else(|| anyhow!(tx!("no project is open")))
    }

    /// The open project's timeline as this request's connection sees it: with the
    /// preview in it for the connection that opened the preview, else as committed.
    pub fn model(&self) -> Result<&timeline::Project> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        Ok(if d.in_preview() && self.client == self.owner { d.working() } else { d.project() })
    }

    /// The open project's timeline as it plays: with any preview in it.
    pub fn playing(&self) -> Result<&timeline::Project> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        Ok(d.working())
    }

    pub fn in_preview(&self) -> bool {
        self.open.as_ref().is_some_and(|(_, d)| d.in_preview())
    }

    /// What playback plays: the committed version, and the edits made in an open
    /// preview so far (0 with none).
    /// Whether the asking client sees an open preview's working copy (it is the preview's own).
    pub fn sees_preview(&self) -> bool {
        self.open.as_ref().is_some_and(|(_, d)| d.in_preview()) && self.client == self.owner
    }

    pub fn working(&self) -> (u64, u32) {
        (self.version(), self.open.as_ref().map_or(0, |(_, d)| d.preview_steps()))
    }

    /// An open preview as status reports it.
    pub fn preview_state(&self) -> Option<v1::PreviewState> {
        let (_, d) = self.open.as_ref()?;
        let (label, _) = d.preview_state()?;
        Some(v1::PreviewState { open: true, label: label.into(), client: self.owner, steps: d.preview_steps() })
    }

    /// View changes not yet sent on the state stream.
    /// Close the project, dropping an open transaction or preview: every change made
    /// is in the file already (the writer finishes what it has before the file closes).
    pub fn close_for_good(&mut self) {
        self.written();
        crate::locks::leave(&self.holding);
        crate::ai_policy::hold(&serde_json::json!({}));
        self.open = None;
        crate::colour::set_project(None);
        self.views.clear();
    }

    pub fn take_views(&mut self) -> Vec<v1::ViewUpdate> {
        std::mem::take(&mut self.views)
    }

    pub fn objects(&mut self, kinds: &[String], ids: &[u64]) -> Result<v1::Objects> {
        // Asked for by kind (not just bins and folders, which the tree holds): those of bins
        // not read from the index rows, which keep each bin's objects; no bin is read for
        // it (a bin is read only when it is opened).
        let tree = |k: &String| k == timeline::media_use::BIN || k == timeline::units::FOLDER;
        let found: Vec<timeline::Object> = if ids.is_empty() && !kinds.iter().all(tree) {
            self.every_object(&|o| kinds.is_empty() || kinds.contains(&o.kind))?
        } else {
            if ids.is_empty()
                && let Some((_, d)) = self.open.as_mut()
            {
                // Bins listed from the index: those whose rows may be behind their files read
                // first, so no bin is listed with less than it holds.
                d.read_suspect(true)?;
            }
            let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
            let p = self.model()?;
            let mut found: Vec<timeline::Object> = p.objects.values().filter(|o| (kinds.is_empty() || kinds.contains(&o.kind)) && (ids.is_empty() || ids.contains(&o.id))).cloned().collect();
            // Those in bins not read (asked for by id: a bin's clips kept in another bin).
            if !ids.is_empty() {
                found.extend(d.objects_from_rows(ids).into_iter().filter(|o| kinds.is_empty() || kinds.contains(&o.kind)));
            }
            found
        };
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        let list: Vec<serde_json::Value> = found
            .iter()
            .map(|o| {
                let mut v = serde_json::to_value(o).unwrap_or_default();
                // A bin not read: its contents list from the index.
                if let Some(c) = d.unread_contents(o.id) {
                    v["props"][timeline::media_use::CONTENTS] = serde_json::json!(c);
                }
                v
            })
            .collect();
        Ok(v1::Objects { json: serde_json::to_string(&list)? })
    }

    /// Every object `want` takes, read or not (from the index rows for bins not read).
    /// A few bins whose rows can't answer (changed by someone else) are read here.
    pub fn every_object(&mut self, want: &dyn Fn(&timeline::Object) -> bool) -> Result<Vec<timeline::Object>> {
        let (_, d) = self.open.as_mut().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        // Many to read first (a project whose rows an older engine wrote, once): in the
        // background as every bin was, answered once they are in.
        if self.in_background && d.unanswered().len() > READ_HERE {
            return Err(NeedsAllBins.into());
        }
        Ok(d.every_object(want)?)
    }

    /// The project with `ids`' objects from the index rows of bins not read added (a copy,
    /// to answer questions about clips from; nothing is read).
    pub fn model_with(&self, ids: &[u64]) -> Result<std::borrow::Cow<'_, timeline::Project>> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        // Every one read already: the model as it is (a copy of a feature's is 15 to 40 ms,
        // at every asking for a bin's clips or their pictures).
        if d.objects_from_rows(ids).is_empty() {
            return Ok(std::borrow::Cow::Borrowed(self.model()?));
        }
        let mut p = self.model()?.clone();
        // A subclip's clip with it, and that one's, as deep as they go.
        let mut todo: Vec<u64> = ids.to_vec();
        for _ in 0..8 {
            let got = d.objects_from_rows(&todo);
            if got.is_empty() {
                break;
            }
            todo = got.iter().filter_map(|o| match o.props.get(timeline::clip::SUBCLIP_OF) {
                Some(timeline::Value::Int(of)) => u64::try_from(*of).ok(),
                _ => None,
            }).collect();
            for o in got {
                p.objects.entry(o.id).or_insert(o);
            }
        }
        Ok(std::borrow::Cow::Owned(p))
    }

    /// `ensure_named`, to look (not change): ids answered from the index rows aren't read.
    /// `sequences`: whether a sequence named is read (not for objects: a sequence isn't one).
    pub fn ensure_to_look(&mut self, text: &str, sequences: bool) -> Result<usize> {
        let ids = ids_in(text);
        let Some((_, d)) = self.open.as_mut() else { return Ok(0) };
        Ok(d.ensure_to_look(&ids, sequences)?)
    }

    /// Read what the ids in `text` (a command's or query's, as Debug shows it) need:
    /// the bins and sequences holding them. With `edit`, an id held as a copy has its own
    /// bin read. Only ids the project's index knows count, so a number that isn't one
    /// costs a lookup.
    pub fn ensure_named(&mut self, text: &str, edit: bool) -> Result<usize> {
        let ids = ids_in(text);
        let Some((_, d)) = self.open.as_mut() else { return Ok(0) };
        Ok(d.ensure(&ids, edit)?)
    }

    /// Read every bin and sequence (a whole-project job), one at a time; in the
    /// background, NeedsAllBins instead while any isn't read.
    pub fn load_all(&mut self) -> Result<usize> {
        let Some((_, d)) = self.open.as_mut() else { return Ok(0) };
        if d.all_loaded() {
            return Ok(0);
        }
        if self.in_background && !d.unread_files().is_empty() {
            return Err(NeedsAllBins.into());
        }
        Ok(d.load_all(&mut || std::thread::yield_now())?)
    }

    /// Before whole-project work does anything: NeedsAllBins while a bin isn't read (in
    /// the background), so it is run again once they are.
    pub fn need_all_bins(&self) -> Result<()> {
        match &self.open {
            Some((_, d)) if self.in_background && !d.unread_files().is_empty() => Err(NeedsAllBins.into()),
            _ => Ok(()),
        }
    }

    /// The bins and sequences not read yet that can be, with their files.
    pub fn unread_files(&self) -> Vec<(timeline::units::Unit, PathBuf)> {
        self.open.as_ref().map(|(_, d)| d.unread_files()).unwrap_or_default()
    }

    /// Bins read on the reading thread, made part of the project.
    pub fn merge_parsed(&mut self, parsed: Vec<project::Parsed>) -> Result<usize> {
        let Some((_, d)) = self.open.as_mut() else { return Ok(0) };
        Ok(d.merge_parsed(parsed)?)
    }

    /// The newest `most` of this person's steps (project::Document::history), and the step
    /// the project is at.
    pub fn steps(&self, most: usize) -> Result<(u64, Vec<project::Step>)> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        Ok((d.head(), d.history(most)?))
    }

    /// Let go of bins and sequences not needed for `idle`, but those in `keep`.
    pub fn let_go_idle(&mut self, idle: std::time::Duration, keep: &[timeline::units::Unit], most: usize) -> usize {
        let Some((_, d)) = self.open.as_mut() else { return 0 };
        match d.let_go_some(idle, keep, most) {
            Ok(n) => n,
            Err(e) => {
                eprintln!("letting go of bins: {e:#}");
                0
            }
        }
    }

    /// The picture media a sequence plays (through its items' clips) or a bin's clips
    /// use, read first if need be.
    pub fn picture_media(&mut self, sequence: u64, bin: u64) -> Result<Vec<String>> {
        let ids: Vec<u64> = [sequence, bin].into_iter().filter(|&i| i != 0).collect();
        if let Some((_, d)) = self.open.as_mut() {
            d.ensure(&ids, false)?;
        }
        let p = self.model()?;
        let mut keys = std::collections::BTreeSet::new();
        if sequence != 0 {
            let s = p.sequences.get(&sequence).ok_or_else(|| anyhow!(tx!("{sequence} is not a sequence of the open project")))?;
            for t in s.tracks.iter().filter(|t| t.kind == TrackKind::Video) {
                for i in &t.items {
                    match &i.source {
                        Source::Media { media, .. } => {
                            keys.insert(media.clone());
                        }
                        Source::Clip { clip, .. } => keys.extend(p.media_of(*clip)),
                        Source::Sequence { .. } | Source::Caption { .. } => {}
                    }
                }
            }
        }
        if bin != 0 {
            let b = p.objects.get(&bin).filter(|o| o.kind == timeline::media_use::BIN).ok_or_else(|| anyhow!(tx!("{bin} is not a bin of the open project")))?;
            for id in timeline::units::contents_of(b) {
                keys.extend(p.media_of(id));
            }
        }
        Ok(keys.into_iter().filter(|k| !timeline::clip::is_generated_media(k)).collect())
    }

    /// The picture a sequence plays between `from` and `to` (flicks; both 0 the whole):
    /// each video item's media key with how long of it plays there.
    pub fn picture_spans(&mut self, sequence: u64, from: i64, to: i64) -> Result<Vec<(String, i64)>> {
        if let Some((_, d)) = self.open.as_mut() {
            d.ensure(&[sequence], false)?;
        }
        let p = self.model()?;
        let s = p.sequences.get(&sequence).ok_or_else(|| anyhow!(tx!("{sequence} is not a sequence of the open project")))?;
        let mut out = Vec::new();
        for t in s.tracks.iter().filter(|t| t.kind == TrackKind::Video) {
            for i in &t.items {
                let (a, b) = if from == 0 && to == 0 { (i.start, i.start + i.dur) } else { (i.start.max(from), (i.start + i.dur).min(to)) };
                if b <= a {
                    continue;
                }
                let keys = match &i.source {
                    Source::Media { media, .. } => vec![media.clone()],
                    Source::Clip { clip, .. } => p.media_of(*clip).into_iter().collect(),
                    Source::Sequence { .. } | Source::Caption { .. } => Vec::new(),
                };
                out.extend(keys.into_iter().filter(|k| !timeline::clip::is_generated_media(k)).map(|k| (k, b - a)));
            }
        }
        Ok(out)
    }

    /// Seconds of a sequence between `from` and `to` (both 0: its length).
    pub fn span_seconds(&mut self, sequence: u64, from: i64, to: i64) -> Result<f64> {
        let p = self.model()?;
        let s = p.sequences.get(&sequence).ok_or_else(|| anyhow!(tx!("{sequence} is not a sequence of the open project")))?;
        let len = if from == 0 && to == 0 { s.tracks.iter().flat_map(|t| t.items.iter().map(|i| i.start + i.dur)).max().unwrap_or(0) } else { to - from };
        Ok(len.max(0) as f64 / timeline::time::FLICKS_PER_SECOND as f64)
    }

    /// The open project's clips playing each of `keys`, (id, name): the bins using one
    /// read first, and only those.
    pub fn clips_with_media(&mut self, keys: &[String]) -> Result<std::collections::BTreeMap<String, Vec<(u64, String)>>> {
        if let Some((_, d)) = self.open.as_mut() {
            let bins: Vec<u64> = keys.iter().flat_map(|k| d.bins_using(k)).collect::<std::collections::BTreeSet<_>>().into_iter().collect();
            d.ensure(&bins, false)?;
        }
        let p = self.model()?;
        let want: std::collections::BTreeSet<&str> = keys.iter().map(String::as_str).collect();
        let mut out: std::collections::BTreeMap<String, Vec<(u64, String)>> = Default::default();
        for o in p.objects.values().filter(|o| o.kind == timeline::clip::CLIP) {
            for m in p.media_of(o.id) {
                if want.contains(m.as_str()) {
                    let name = match o.props.get("editbrain.name") {
                        Some(timeline::Value::Text(t)) => t.clone(),
                        _ => String::new(),
                    };
                    out.entry(m).or_default().push((o.id, name));
                }
            }
        }
        Ok(out)
    }

    /// The bins and sequences read now.
    pub fn loaded(&self) -> Vec<timeline::units::Unit> {
        self.open.as_ref().map(|(_, d)| d.loaded()).unwrap_or_default()
    }

    /// The media keys the open project uses.
    pub fn media_keys(&self) -> std::collections::BTreeSet<String> {
        self.open.as_ref().map(|(_, d)| d.media_keys()).unwrap_or_default()
    }

    /// An object's marks (SetMarks): in and out, flicks in its own time.
    pub fn marks(&self, target: u64) -> Result<(Option<i64>, Option<i64>)> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        let v = d.view(Some(target));
        let get = |k: &str| v.get(&target).and_then(|m| m.get(k)).and_then(|v| v.as_i64());
        Ok((get(MARK_IN), get(MARK_OUT)))
    }

    pub fn view(&self, target: u64) -> Result<v1::View> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        let v = d.view((target != 0).then_some(target));
        Ok(v1::View { json: serde_json::to_string(&v)? })
    }

    /// The tracks of a sequence muted or left out by a solo, as playback leaves them out.
    pub fn silent_tracks(&self, sequence: u64) -> std::collections::BTreeSet<u64> {
        let ids = |key| self.view_value(sequence, key).and_then(|v| serde_json::from_value::<Vec<u64>>(v).ok()).unwrap_or_default();
        let Some((_, d)) = self.open.as_ref() else { return Default::default() };
        match d.working().sequence(sequence) {
            Ok(seq) => crate::playback::silent(seq, &ids(crate::playback::MUTED), &ids(crate::playback::SOLOED)),
            Err(_) => Default::default(),
        }
    }

    /// The sound tracks of a sequence whose automation is Off (the mixer's mode, a view
    /// value as mute is: {"<track id>": "off" | "read" | "touch" | "latch" | "write"},
    /// read when absent): their own level and pan keys are left out of what plays, and
    /// their fader's one level plays instead.
    pub fn automation_off(&self, sequence: u64) -> std::collections::BTreeSet<u64> {
        let Some(serde_json::Value::Object(m)) = self.view_value(sequence, crate::playback::AUTOMATION) else { return Default::default() };
        m.iter().filter(|(_, v)| v.as_str() == Some("off")).filter_map(|(k, _)| k.parse().ok()).collect()
    }

    /// One view value of a target, if it has it.
    pub fn view_value(&self, target: u64, key: &str) -> Option<serde_json::Value> {
        let (_, d) = self.open.as_ref()?;
        d.view(Some(target)).remove(&target)?.remove(key)
    }

    /// Set one view value (as SetView does), streamed to every client.
    pub fn set_view_value(&mut self, target: u64, key: &str, value: serde_json::Value) -> Result<()> {
        self.doc()?.set_view(target, key, Some(value.clone()))?;
        self.views.push(v1::ViewUpdate { target, key: key.into(), value_json: value.to_string(), removed: false });
        Ok(())
    }

    /// Where a clip's source tracks would go in a sequence (the GetPatch query).
    pub fn patch(&self, q: v1::GetPatch) -> Result<v1::PatchPlan> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        let given: std::collections::BTreeMap<String, u64> =
            if q.patch_json.trim().is_empty() { Default::default() } else { serde_json::from_str(&q.patch_json).context(tx!("patch_json must be {{\"A1\": track id}}"))? };
        let unpatched = match q.unpatched.as_str() {
            "" => None,
            u => Some(serde_json::from_value::<timeline::Unpatched>(serde_json::Value::String(u.into())).map_err(|_| anyhow!(tx!("unpatched must be leave_out, add, ask or refuse")))?),
        };
        let plan = d.project().plan_patch(q.sequence, &q.tracks, &given, unpatched)?;
        Ok(v1::PatchPlan { json: serde_json::to_string(&plan)? })
    }

    pub fn file(&self, id: u64) -> Result<v1::File> {
        let (_, d) = self.open.as_ref().ok_or_else(|| anyhow!(tx!("no project is open")))?;
        let (name, data) = d.file(id)?;
        Ok(v1::File { name, data })
    }

    /// Whether the picture is moving: the project file is tidied only while it is not.
    pub fn set_moving(&self, moving: bool) {
        if let Some((_, d)) = &self.open {
            d.set_moving(moving);
        }
    }

    pub fn version(&self) -> u64 {
        self.open.as_ref().map(|(_, d)| d.version()).unwrap_or(0)
    }

    /// An edit through the sync rules (unless they are off or it is literal), or a
    /// preview of one.
    fn rule_edit(&mut self, label: &str, intent: sync::Intent, r: Option<v1::EditRules>, check: Option<Check>) -> Result<(u64, String)> {
        self.rule_edit_upto(label, intent, r, check, false)
    }

    /// The same, made as far as it goes when `limit` (a trim, slip or slide): see
    /// `sync::as_far_as_it_goes`.
    fn rule_edit_upto(&mut self, label: &str, intent: sync::Intent, r: Option<v1::EditRules>, check: Option<Check>, limit: bool) -> Result<(u64, String)> {
        let r = r.unwrap_or_default();
        let setting = self.rules;
        let doc = self.doc()?;
        // Read from what the edit is made on: in a preview, a track or item made earlier
        // in it is there (a move dragged past the last track onto one made for it).
        let seq = sync::sequence_of(doc.working(), &intent)?;
        let rules = !r.literal && sync::rules_on(doc.working(), seq, setting);
        let on_conflict = if r.on_conflict.is_empty() { None } else { Some(sync::Conflict::parse(&r.on_conflict)?) };
        let opts = sync::Options { rules, on_conflict, trim_hides_markers: r.trim_hides_markers };
        let frame = doc.working().sequence(seq)?.frame();
        let mut check = check;
        let edit = |p: &mut timeline::Project| {
            let mut once = |p: &mut timeline::Project, intent| {
                let (out, applied) = sync::edit(p, intent, &opts)?;
                let cut_in: Vec<u64> = out.source.iter().flat_map(|s| s.placed.iter().map(|p| p.item)).collect();
                let held = if out.source.is_some() { Held::CutIn(&cut_in) } else { Held::Moved };
                if let Some(c) = check.as_mut()
                    && let Err(why) = c(p, &applied, held)
                {
                    p.apply_changes(&applied.undo).expect("undo of an edit just made applies");
                    return Err(timeline::Error::Refused(why));
                }
                Ok((out, applied))
            };
            if limit { sync::as_far_as_it_goes(p, intent, frame, once) } else { once(p, intent) }
        };
        if r.preview {
            let json = match doc.preview(edit) {
                Ok((out, applied)) => serde_json::json!({"warnings": out.warnings, "changes": applied.changes, "source": out.source, "created": out.created, "by": out.moved, "stopped": out.stopped}),
                Err(project::Error::Timeline(timeline::Error::Refused(why))) => serde_json::json!({"warnings": [], "changes": [], "refused": why}),
                Err(e) => return Err(e.into()),
            };
            return Ok((0, json.to_string()));
        }
        let out = doc.edit(label, edit).map_err(refused)?;
        Ok((out.created, serde_json::json!({"warnings": out.warnings, "source": out.source, "by": out.moved, "stopped": out.stopped}).to_string()))
    }

    /// Handle an editing command; returns the id of what it created (or 0), and any
    /// more it has to say as JSON. Marks never make an undo step of their own, but marks
    /// changed inside a transaction go with its edits: undone and redone with them.
    pub fn command(&mut self, kind: command::Kind, check: Check) -> Result<(u64, String)> {
        use command::Kind as K;
        enum History {
            Other,
            Commit,
            Abort,
            Moves,
        }
        let history = match &kind {
            K::Commit(_) => History::Commit,
            K::Abort(a) if !a.reopen => History::Abort,
            K::Undo(_) | K::Redo(_) | K::GoToVersion(_) | K::GoToStep(_) => History::Moves,
            _ => History::Other,
        };
        let opening = matches!(kind, K::OpenProject(_) | K::CloseProject(_));
        if !opening {
            // What it names, read first: the bins and sequences holding those ids.
            self.ensure_named(&format!("{kind:?}"), true)?;
        }
        if let K::SetMarks(m) = &kind
            && self.open.as_ref().is_some_and(|(_, d)| d.in_transaction() || d.in_preview())
            && !self.held_marks.contains_key(&m.target)
        {
            let before = self.marks(m.target)?;
            self.held_marks.insert(m.target, before);
        }
        let h0 = self.open.as_ref().map(|(_, d)| d.head());
        let out = self.edit_command(kind, check)?;
        let h1 = self.open.as_ref().map(|(_, d)| d.head());
        if let (Some(h0), Some(h1), false) = (h0, h1, opening) {
            match history {
                History::Moves => self.marks_follow(h0, h1)?,
                History::Abort => {
                    for (target, (i, o)) in std::mem::take(&mut self.held_marks) {
                        self.put_marks(target, i, o)?;
                    }
                }
                History::Commit | History::Other => {
                    if h1 == h0 + 1 {
                        // A new step: what was undone past it can never be redone.
                        self.forget_marks_from(h1)?;
                        if matches!(history, History::Commit) {
                            for (target, before) in std::mem::take(&mut self.held_marks) {
                                let after = self.marks(target)?;
                                if after != before {
                                    self.remember_marks(target, h1, before, after)?;
                                }
                            }
                        }
                    }
                }
            }
        }
        if !self.open.as_ref().is_some_and(|(_, d)| d.in_transaction() || d.in_preview()) {
            self.held_marks.clear();
        }
        if opening {
            // Another project (or none): its own objects with marks kept for undo.
            self.find_marked();
        }
        Ok(out)
    }

    /// The objects that keep marks for undo, looked for once as a project opens.
    fn find_marked(&mut self) {
        self.marked = match &self.open {
            Some((_, d)) => d.view(None).into_iter().filter(|(_, v)| v.contains_key(MARKS_UNDO)).map(|(t, _)| t).collect(),
            None => Default::default(),
        };
    }

    fn marks_kept(&self, target: u64) -> serde_json::Map<String, serde_json::Value> {
        self.view_value(target, MARKS_UNDO).and_then(|v| v.as_object().cloned()).unwrap_or_default()
    }

    fn remember_marks(&mut self, target: u64, step: u64, before: Marks, after: Marks) -> Result<()> {
        let mut kept = self.marks_kept(target);
        kept.insert(step.to_string(), serde_json::json!([before.0, before.1, after.0, after.1]));
        while kept.len() > MARKS_UNDO_KEEP {
            let oldest = kept.keys().min_by_key(|k| k.parse::<u64>().unwrap_or(0)).cloned().expect("not empty");
            kept.remove(&oldest);
        }
        self.doc()?.set_view(target, MARKS_UNDO, Some(serde_json::Value::Object(kept)))?;
        self.marked.insert(target);
        Ok(())
    }

    /// Steps from `step` on were replaced: their marks are forgotten.
    fn forget_marks_from(&mut self, step: u64) -> Result<()> {
        for target in self.marked.clone() {
            let mut kept = self.marks_kept(target);
            let n = kept.len();
            kept.retain(|k, _| k.parse::<u64>().is_ok_and(|s| s < step));
            if kept.len() != n {
                let value = (!kept.is_empty()).then_some(serde_json::Value::Object(kept));
                if value.is_none() {
                    self.marked.remove(&target);
                }
                self.doc()?.set_view(target, MARKS_UNDO, value)?;
            }
        }
        Ok(())
    }

    /// Undo or redo moved the history from step `from` to `to`: each step crossed puts
    /// the marks it changed back (undone) or takes them again (redone).
    fn marks_follow(&mut self, from: u64, to: u64) -> Result<()> {
        if self.marked.is_empty() {
            return Ok(());
        }
        let steps: Vec<(u64, bool)> = if to < from { (to + 1..=from).rev().map(|s| (s, true)).collect() } else { (from + 1..=to).map(|s| (s, false)).collect() };
        for (step, undone) in steps {
            for target in self.marked.clone() {
                if let Some(v) = self.marks_kept(target).get(&step.to_string()).and_then(|v| v.as_array().cloned()) {
                    let at = |i: usize| v.get(i).and_then(|x| x.as_i64());
                    let (i, o) = if undone { (at(0), at(1)) } else { (at(2), at(3)) };
                    self.put_marks(target, i, o)?;
                }
            }
        }
        Ok(())
    }

    /// Set an object's marks as given, streamed.
    fn put_marks(&mut self, target: u64, mark_in: Option<i64>, mark_out: Option<i64>) -> Result<()> {
        for (key, value) in [(MARK_IN, mark_in), (MARK_OUT, mark_out)] {
            let value = value.map(serde_json::Value::from);
            self.doc()?.set_view(target, key, value.clone())?;
            self.views.push(v1::ViewUpdate { target, key: key.into(), value_json: value.as_ref().map(|v| v.to_string()).unwrap_or_default(), removed: value.is_none() });
        }
        Ok(())
    }

    fn edit_command(&mut self, kind: command::Kind, check: Check) -> Result<(u64, String)> {
        use command::Kind as K;
        // Another connection's edit, undo or redo commits a preview first: everyone sees
        // the same project before it changes. Views, marks and files touch no history.
        if self.in_preview() && self.client != self.owner && !matches!(kind, K::Commit(_) | K::Abort(_) | K::SetView(_) | K::SetMarks(_) | K::PutFile(_)) {
            self.doc()?.commit()?;
        }
        fn sound(from: Option<i64>, to: Option<i64>) -> Option<(i64, i64)> {
            from.zip(to)
        }
        fn tracks(one: u64, many: Vec<u64>) -> Vec<u64> {
            if many.is_empty() { vec![one] } else { many }
        }
        match kind {
            K::EditSource(e) => {
                let edit: SourceEdit = serde_json::from_str(&e.edit_json).context(tx!("edit_json must be a SourceEdit"))?;
                let default = match edit.kind {
                    timeline::EditKind::Insert => "insert from source",
                    timeline::EditKind::Overwrite => "overwrite from source",
                };
                // What is cut in from a clip plays media that is there. Pieces brought from
                // a sequence come as they are in it.
                let check = edit.from_sequence.is_none().then_some(check);
                return self.rule_edit(&label(&e.label, default), sync::Intent::Source(edit), e.rules, check);
            }
            K::Insert(e) => {
                let what = place(e.what)?;
                return self.rule_edit(&label(&e.label, tx_later!("insert")), sync::Intent::Insert { track: e.track, at: e.at, what }, e.rules, None);
            }
            K::Overwrite(e) => {
                let what = place(e.what)?;
                return self.rule_edit(&label(&e.label, tx_later!("overwrite")), sync::Intent::Overwrite { track: e.track, at: e.at, what }, e.rules, None);
            }
            K::Lift(e) => {
                let intent = sync::Intent::Lift { tracks: tracks(e.track, e.tracks), from: e.from, to: e.to, sound: sound(e.sound_from, e.sound_to) };
                return self.rule_edit(&label(&e.label, tx_later!("lift")), intent, e.rules, None);
            }
            K::Cut(e) => {
                let intent = sync::Intent::Cut { tracks: tracks(e.track, e.tracks), from: e.from, to: e.to, sound: sound(e.sound_from, e.sound_to) };
                return self.rule_edit(&label(&e.label, tx_later!("cut")), intent, e.rules, None);
            }
            K::Trim(t) => {
                let points = t
                    .points
                    .iter()
                    .map(|p| {
                        let side = match v1::TrimSide::try_from(p.side).unwrap_or(v1::TrimSide::Unspecified) {
                            v1::TrimSide::Out => timeline::Side::Out,
                            v1::TrimSide::In => timeline::Side::In,
                            v1::TrimSide::Both => timeline::Side::Both,
                            v1::TrimSide::Unspecified => bail!(tx!("a trim point needs a side")),
                        };
                        Ok((p.track, p.at, side))
                    })
                    .collect::<Result<Vec<_>>>()?;
                ensure!(!points.is_empty(), tx!("a trim needs at least one edit point"));
                let asymmetric = match (t.asymmetric, points[0].2) {
                    (false, _) => None,
                    (true, timeline::Side::Both) => bail!(tx!("an asymmetric trim is told for its first point, which must be the end before a cut or the start after it, not a roll")),
                    (true, side) => Some(side),
                };
                let intent = sync::Intent::Trim { points, by: t.by, overwrite: t.overwrite, asymmetric };
                return self.rule_edit_upto(&label(&t.label, tx_later!("trim")), intent, t.rules, Some(check), t.as_far_as_it_goes);
            }
            K::SetSpeed(s) => {
                ensure!(!s.items.is_empty(), tx!("a speed change needs at least one item"));
                ensure!(s.den != 0, tx!("a speed's denominator can't be 0"));
                let mut speed = timeline::Speed::rate(s.num, s.den).ok_or_else(|| anyhow!(tx!("a speed of {num}/{den} is out of range", num = s.num, den = s.den)))?;
                let doc = self.doc()?;
                let (frames, sound) = {
                    let p = doc.working();
                    let (_, first) = p.item(s.items[0])?;
                    let was = first.speed().unwrap_or_default();
                        let frames = if s.frames.is_empty() { was.frames } else { choice("frames", &s.frames)? };
                    let sound = if s.sound.is_empty() { was.sound } else { choice("sound", &s.sound)? };
                    (frames, sound)
                };
                (speed.frames, speed.sound) = (frames, sound);
                let p = doc.working();
                let (t, _) = p.item(s.items[0])?;
                let seq = p.track_sequence(t.id)?;
                let frame = p.sequence(seq)?.frame();
                let keep = if s.keep_content { timeline::speed::Keep::Content { ripple: s.ripple } } else { timeline::speed::Keep::Length };
                // 100% with no way of making frames or sound given: the speed change taken off,
                // all of it; given (a ramp's keys to come), they are kept at 100%.
                let given = !s.frames.is_empty() || !s.sound.is_empty();
                let speed = (!speed.is_normal() || (given && (frames != Default::default() || sound != Default::default()))).then_some(speed);
                let items = s.items.clone();
                doc.edit(&label(&s.label, tx_later!("speed")), |p| {
                    let applied = p.set_speed(&items, speed, keep, frame)?;
                    if let Err(why) = check(p, &applied, Held::Moved) {
                        p.apply_changes(&applied.undo).expect("undo of an edit just made applies");
                        return Err(timeline::Error::Refused(why));
                    }
                    Ok(applied)
                })
                .map_err(refused)?;
                return Ok((0, String::new()));
            }
            K::SlipContent(s) => {
                ensure!(!s.items.is_empty(), tx!("a slip needs at least one item"));
                return self.rule_edit_upto(&label(&s.label, tx_later!("slip")), sync::Intent::SlipContent { items: s.items, by: s.by }, s.rules, Some(check), s.as_far_as_it_goes);
            }
            K::Slide(s) => {
                ensure!(!s.items.is_empty(), tx!("a slide needs at least one item"));
                return self.rule_edit_upto(&label(&s.label, tx_later!("slide")), sync::Intent::Slide { items: s.items, by: s.by }, s.rules, Some(check), s.as_far_as_it_goes);
            }
            K::Move(m) => {
                let mode = match v1::MoveMode::try_from(m.mode).unwrap_or(v1::MoveMode::Safe) {
                    v1::MoveMode::Safe => sync::MoveMode::Safe,
                    v1::MoveMode::Insert => sync::MoveMode::Insert,
                    v1::MoveMode::Overwrite => sync::MoveMode::Overwrite,
                };
                let mut items = m.items;
                if !m.tracks.is_empty() {
                    let p = self.doc()?.working();
                    for &t in &m.tracks {
                        let track = p.track(t)?;
                        items.extend(track.items[track.first_from(m.from).saturating_sub(1)..].iter().filter(|i| i.end() > m.from).map(|i| i.id));
                    }
                }
                ensure!(!items.is_empty(), tx!("nothing to move"));
                let intent = sync::Intent::Move { items, by: m.by, to_tracks: m.to_tracks.into_iter().collect(), mode, copy: m.copy };
                return self.rule_edit(&label(&m.label, tx_later!("move")), intent, m.rules, None);
            }
            K::TakeChanges(t) => {
                ensure!(!t.into.is_empty() && !t.from.is_empty(), tx!("TakeChanges needs a sequence on each side"));
                let r = t.rules.unwrap_or_default();
                let setting = self.rules;
                let doc = self.doc()?;
                let rules = !r.literal && sync::rules_on(doc.working(), t.into[0], setting);
                let on_conflict = if r.on_conflict.is_empty() { None } else { Some(sync::Conflict::parse(&r.on_conflict)?) };
                let opts = sync::Options { rules, on_conflict, trim_hides_markers: r.trim_hides_markers };
                let out = doc.edit(&label(&t.label, tx_later!("take changes")), |p| sync::merge::take(p, &t.into, &t.from, &t.changes, &opts)).map_err(refused)?;
                return Ok((0, serde_json::json!({"warnings": out.warnings}).to_string()));
            }
            kind => self.plain(kind),
        }
    }

    fn plain(&mut self, kind: command::Kind) -> Result<(u64, String)> {
        use command::Kind as K;
        Ok((match kind {
            K::OpenProject(o) => {
                ensure!(!o.path.is_empty(), tx!("OpenProject needs a path"));
                if let Some((_, d)) = &self.open {
                    ensure!(!d.in_transaction() && !d.in_preview(), tx!("the open project has a transaction or preview open"));
                }
                // A project made by opening it: named as every system allows.
                if !Path::new(&o.path).exists() {
                    let name = Path::new(&o.path).file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
                    if let Some(why) = ingest::names::check(&name) {
                        bail!("{why}");
                    }
                }
                let t0 = std::time::Instant::now();
                let doc = open_doc(Path::new(&o.path))?;
                let t_doc = t0.elapsed().as_secs_f64();
                self.opened(Path::new(&o.path), doc);
                if t0.elapsed().as_secs_f64() > 1.0 {
                    eprintln!("opening {}: the file read {t_doc:.2} s, then set up {:.2} s", o.path, t0.elapsed().as_secs_f64() - t_doc);
                }
                0
            }
            K::CloseProject(_) => {
                if let Some((_, d)) = &self.open {
                    ensure!(!d.in_transaction() && !d.in_preview(), tx!("commit or abort the open transaction or preview first"));
                }
                self.close_for_good();
                0
            }
            K::AddSequence(s) => {
                let f = format_change(s.format.as_ref())?;
                self.doc()?.edit(&tx!("new sequence {name}", name = s.name).shown(), |p| p.add_sequence_as(&s.name, (s.rate_num, s.rate_den), &f))?
            }
            K::NewVersion(v) => {
                ensure!(!v.name.trim().is_empty(), tx!("NewVersion needs a name"));
                let d = self.doc()?;
                let then = if v.as_of.is_empty() { v.at } else { d.version_step(&v.as_of)? };
                if then > 0 {
                    // As it was then: its parent is the sequence at that step.
                    let past = d.project_at(then)?;
                    ensure!(past.sequence(v.sequence).is_ok(), tx!("the sequence was not there at step {then}"));
                    d.edit(&tx!("new version {name}", name = v.name.trim()).shown(), |p| p.new_version_from(&past, v.sequence, v.name.trim(), then + 1))?
                } else {
                    let at = d.head() + 1;  // the step this makes: the base a merge goes back to
                    d.edit(&tx!("new version {name}", name = v.name.trim()).shown(), |p| p.new_version(v.sequence, v.name.trim(), at))?
                }
            }
            K::SetSequenceFormat(s) => {
                let f = format_change(s.format.as_ref())?;
                self.doc()?.edit(&text::tr(tx_later!("sequence format")), |p| p.set_format(s.sequence, &f))?;
                0
            }
            K::AddTrack(t) => {
                let kind = match v1::TrackKind::try_from(t.kind).unwrap_or(v1::TrackKind::Unspecified) {
                    v1::TrackKind::Video => TrackKind::Video,
                    v1::TrackKind::Audio => TrackKind::Audio,
                    v1::TrackKind::Caption => TrackKind::Caption,
                    v1::TrackKind::Unspecified => bail!(tx!("AddTrack needs a kind")),
                };
                let label = if t.name.trim().is_empty() { text::tr(tx_later!("new track")) } else { tx!("new track {name}", name = t.name.trim()).shown() };
                if t.number == 0 && !t.close_gaps {
                    self.doc()?.edit(&label, |p| p.add_track(t.sequence, kind, &t.name))?
                } else {
                    self.doc()?.edit(&label, |p| p.add_track_numbered(t.sequence, kind, &t.name, t.number, t.close_gaps))?
                }
            }
            K::RemoveTrack(t) => {
                let name = self.doc()?.working().track(t.track).map(|x| x.name.clone()).unwrap_or_default();
                self.doc()?.edit(&tx!("remove track {name}").shown(), |p| p.remove_track(t.sequence, t.track, t.close_gaps).map(|a| (0u64, a)))?
            }
            K::RenameTrack(t) => self.doc()?.edit(&tx!("rename track {name}", name = t.name.trim()).shown(), |p| p.rename_track(t.sequence, t.track, &t.name).map(|a| (0u64, a)))?,
            K::AddAnnotation(a) => {
                let props = props(&a.props_json)?;
                self.doc()?.edit(&label_or(&a.label, tx!("add {kind}", kind = a.kind)), |p| p.add_annotation(a.target, &a.kind, a.start, a.dur, props))?
            }
            K::AddObject(o) => {
                ensure!(!o.kind.is_empty(), tx!("AddObject needs a kind"));
                let props = props(&crate::libraries::canonical_props(&o.props_json))?;
                self.doc()?.edit(&label_or(&o.label, tx!("add {kind}", kind = o.kind)), |p| p.add_object(&o.kind, props))?
            }
            K::RemoveObject(r) => {
                self.doc()?.edit(&label(&r.label, tx_later!("remove object")), |p| p.remove_object(r.id))?;
                0
            }
            K::RemoveSequence(r) => {
                let name = self.doc()?.working().sequence(r.sequence).map(|s| s.name.clone()).unwrap_or_default();
                self.doc()?.edit(&label_or(&r.label, tx!("delete {name}")), |p| p.remove_sequence(r.sequence))?;
                0
            }
            K::SetView(v) => {
                let value = if v.remove { None } else { Some(serde_json::from_str(&v.value_json).context(tx!("value_json must be JSON"))?) };
                self.doc()?.set_view(v.target, &v.key, value)?;
                self.views.push(v1::ViewUpdate { target: v.target, key: v.key, value_json: if v.remove { String::new() } else { v.value_json }, removed: v.remove });
                0
            }
            K::SetMarks(m) => {
                for (key, set, clear) in [(MARK_IN, m.r#in, m.clear_in), (MARK_OUT, m.out, m.clear_out)] {
                    if !clear && set.is_none() {
                        continue;
                    }
                    let value = (!clear).then(|| serde_json::Value::from(set.expect("set unless cleared")));
                    self.doc()?.set_view(m.target, key, value.clone())?;
                    self.views.push(v1::ViewUpdate {
                        target: m.target,
                        key: key.into(),
                        value_json: value.map(|v| v.to_string()).unwrap_or_default(),
                        removed: clear,
                    });
                }
                0
            }
            K::PutFile(f) => self.doc()?.put_file(&f.name, f.data)?,
            K::RemoveAnnotation(r) => {
                self.doc()?.edit(&label(&r.label, tx_later!("remove annotation")), |p| p.remove_annotation(r.id))?;
                0
            }
            K::AddMulticam(m) => {
                // Lined up by the controller: each angle's mark is its clip's event time at
                // its time 0, how in its props.
                let mut props: timeline::Props =
                    if m.props_json.trim().is_empty() { Default::default() } else { serde_json::from_str(&m.props_json).context(tx!("props_json must be a JSON object"))? };
                let method = match props.remove(crate::controller::LINED_UP_BY) {
                    Some(timeline::Value::Text(t)) => t,
                    _ => "marks".into(),
                };
                props.insert(crate::controller::LINED_UP_BY.into(), timeline::Value::Text(method.clone()));
                let angles: Vec<(u64, String, i64)> = m.angles.iter().map(|a| (a.clip, a.name.clone(), a.mark)).collect();
                let lbl = if m.label.is_empty() { tx!("new multicam {name}", name = m.name).shown() } else { m.label.clone() };
                let rates: Vec<f64> = m.angles.iter().map(|a| a.rate).collect();
                self.doc()?.edit(&lbl, |p| p.add_multicam_rated(&m.name, &angles, &rates, &method, props))?
            }
            K::SetClipAudio(a) => {
                self.doc()?.edit(&label(&a.label, tx_later!("sound tracks that play")), |p| p.set_clip_audio(&a.targets, &a.play))?;
                0
            }
            K::MakeSyncedClip(m) => {
                let name = if m.name.is_empty() {
                    let p = self.model()?;
                    let base = p.object(m.picture).ok().and_then(|o| match o.props.get("editbrain.name") {
                        Some(timeline::Value::Text(t)) => Some(t.clone()),
                        _ => None,
                    });
                    format!("{} (synced)", base.unwrap_or_else(|| format!("clip {}", m.picture)))
                } else {
                    m.name.clone()
                };
                self.doc()?.edit(&label_or(&m.label, tx!("Sync {name}")), |p| p.make_synced_clip(m.picture, m.sound, m.offset, &name, m.event_at))?
            }
            K::AddDevice(d) => {
                let mut id = timeline::Props::new();
                for (k, v) in [("editbrain.serial", &d.serial), ("editbrain.reel", &d.reel), ("editbrain.folder", &d.folder)] {
                    if !v.is_empty() {
                        id.insert(k.into(), timeline::Value::Text(v.clone()));
                    }
                }
                self.doc()?.edit(&label_or(&d.label, tx!("new device {name}", name = d.name)), |p| p.add_device(&d.name, &d.kind, id))?
            }
            K::SetDevice(d) => {
                self.doc()?.edit(&label(&d.label, tx_later!("set device")), |p| p.set_device(&d.clips, d.device))?;
                0
            }
            K::SetSyncRole(r) => {
                self.doc()?.edit(&label(&r.label, tx_later!("set sync role")), |p| p.set_sync_role(&r.targets, &r.role))?;
                0
            }
            K::SlipSource(s) => {
                self.doc()?.edit(&label(&s.label, tx_later!("slip source")), |p| p.slip_source(s.clip, s.delta, s.lock))?;
                0
            }
            K::LockSource(l) => {
                self.doc()?.edit(&label(&l.label, if l.locked { "lock source" } else { "unlock source" }), |p| p.lock_source(&l.clips, l.locked))?;
                0
            }
            K::AddAngle(a) => {
                self.doc()?.edit(&label(&a.label, tx_later!("add angle")), |p| p.add_angle(a.group, a.device, &a.name))?;
                0
            }
            K::RemoveAngle(a) => {
                self.doc()?.edit(&label_or(&a.label, tx!("remove angle {angle}", angle = a.angle)), |p| p.remove_angle(a.group, &a.angle))?;
                0
            }
            K::SetEventRange(r) => {
                self.doc()?.edit(&label(&r.label, tx_later!("set event range")), |p| p.set_event_range(r.group, r.start, r.end))?;
                0
            }
            K::SplitGroup(g) => self.doc()?.edit(&label(&g.label, tx_later!("split group")), |p| p.split_group(g.group, g.at))?,
            K::SetAngleOrder(o) => {
                self.doc()?.edit(&label(&o.label, tx_later!("set angle order")), |p| p.set_angle_order(o.group, &o.angles))?;
                0
            }
            K::SetAudioPolicy(a) => {
                let v: serde_json::Value = serde_json::from_str(&a.policy_json).context(tx!("policy_json must be JSON"))?;
                let v: timeline::Value = serde_json::from_value(v).context(tx!("policy_json"))?;
                self.doc()?.edit(&label(&a.label, tx_later!("set audio policy")), |p| p.set_audio_policy(a.group, v))?;
                0
            }
            K::CutAndSwitch(c) => {
                let scope = if c.scope.is_empty() { "video" } else { c.scope.as_str() };
                self.doc()?.edit(&label_or(&c.label, tx!("cut and switch to {angle}", angle = c.angle)), |p| p.cut_and_switch(c.sequence, c.at, &c.angle, scope))?;
                0
            }
            K::SwitchRange(r) => {
                let scope = if r.scope.is_empty() { "video" } else { r.scope.as_str() };
                self.doc()?.edit(&label_or(&r.label, tx!("switch range to {angle}", angle = r.angle)), |p| p.switch_range(r.sequence, r.from, Some(r.to), &r.angle, scope))?;
                0
            }
            K::CutMulticam(c) => {
                let scope = if c.scope.is_empty() { "video" } else { c.scope.as_str() };
                self.doc()?.edit(&label(&c.label, tx_later!("cut multicam")), |p| p.cut_multicam(c.sequence, c.at, scope))?;
                0
            }
            K::ApplyTake(x) => {
                let o = self.model()?.object(x.take)?.clone();
                ensure!(o.kind == crate::controller::live_glue::TAKE, tx!("{take} is not a take", take = x.take));
                let j = serde_json::to_value(&o.props)?;
                let seq = if x.sequence != 0 { x.sequence } else { j["editbrain.take_of"].as_u64().context(tx!("a take names its sequence"))? };
                let events: Vec<(i64, String, String)> = j["editbrain.events"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|e| Some((e["t"].as_i64()?, e["angle"].as_str()?.to_string(), e["scope"].as_str().unwrap_or("video").to_string())))
                    .collect();
                // What the take laid down: from its start (or `from`) to where it stopped (or `to`).
                let t_from = j["editbrain.from"].as_i64().unwrap_or(0);
                let t_stop = j["editbrain.stop"].as_i64().unwrap_or(i64::MAX / 2);
                let runs = crate::controller::live_glue::take_runs(&events, x.from.unwrap_or(t_from).max(t_from), x.to.unwrap_or(t_stop).min(t_stop));
                let lbl = label_or(&x.label, tx!("apply {unwrap_or}", unwrap_or = j["editbrain.name"].as_str().unwrap_or("take")));
                self.doc()?.edit(&lbl, |p| {
                    let mut changes = Vec::new();
                    let mut undo: Vec<timeline::Change> = Vec::new();
                    for (a, b, angle, sc) in &runs {
                        let ap = p.switch_range(seq, *a, Some(*b), angle, sc)?;
                        changes.extend(ap.changes);
                        let mut u = ap.undo;
                        u.extend(std::mem::take(&mut undo));
                        undo = u;
                    }
                    Ok(timeline::Applied { changes, undo })
                })?;
                0
            }
            K::SwitchAngle(s) => self.doc()?.edit(&label_or(&s.label, tx!("switch to angle {angle}", angle = s.angle)), |p| p.switch_angle(s.item, &s.angle, s.at))?,
            K::Slip(s) => {
                self.doc()?.edit(&label(&s.label, tx_later!("slip")), |p| p.slip(s.item, s.samples))?;
                0
            }
            K::AddMarker(m) => self.doc()?.edit(&label(&m.label, tx_later!("add marker")), |p| p.add_marker(m.target, m.at, &m.colour, &m.name, &m.note))?,
            K::SetMarker(m) => {
                self.doc()?.edit(&label(&m.label, tx_later!("change marker")), |p| {
                    p.set_marker(m.id, m.colour.as_deref(), m.name.as_deref(), m.note.as_deref(), m.at).map(|a| (0u64, a))
                })?;
                0
            }
            K::SetRelativeSync(r) => {
                if r.break_in != 0 {
                    self.doc()?.edit(&label(&r.label, tx_later!("break relative sync")), |p| p.break_relative_sync(r.break_in).map(|a| (0u64, a)))?;
                } else {
                    self.doc()?.edit(&label(&r.label, tx_later!("relative sync")), |p| {
                        p.set_relative_sync(r.boss_item, r.boss_at, r.worker_track, r.worker_at, &r.with_tracks).map(|a| (0u64, a))
                    })
                    .map_err(refused)?;
                }
                0
            }
            K::AddEdit(a) => {
                ensure!(!a.tracks.is_empty(), tx!("an add edit needs at least one track"));
                // A Worker's tracks are never cut: left out, refused if they are all.
                let mut a = a;
                {
                    let p = self.doc()?.working();
                    let worker = |t: u64| p.track_sequence(t).ok().and_then(|s| p.worker_of(s)).is_some_and(|w| timeline::Project::worker_tracks(w).contains(&t));
                    let first = a.tracks[0];
                    a.tracks.retain(|&t| !worker(t));
                    if a.tracks.is_empty() {
                        let why = format!("{} is a Worker track, locked to its Boss: it only slides, and is never cut. Instead: break the relative sync pair to cut it", p.track(first)?.name);
                        return Err(Refused(why).into());
                    }
                }
                self.doc()?.edit(&label(&a.label, tx_later!("add edit")), |p| p.add_edit(&a.tracks, a.at))?;
                0
            }
            K::JoinEdit(j) => {
                ensure!(!j.tracks.is_empty(), tx!("joining needs at least one track"));
                self.doc()?.edit(&label(&j.label, tx_later!("join edit")), |p| p.join_edit(&j.tracks, j.at))?;
                0
            }
            K::InsertFiller(f) => {
                self.doc()?.edit(&label(&f.label, tx_later!("insert filler")), |p| p.insert_filler(f.track, f.at, f.dur))?;
                0
            }
            K::ApplyChanges(a) => {
                let changes: Vec<Change> = serde_json::from_str(&a.changes_json).context(tx!("changes_json must be a list of timeline changes"))?;
                self.doc()?.apply(&label(&a.label, tx_later!("changes")), &changes)?;
                0
            }
            K::SetProperty(s) => {
                let mut json: serde_json::Value = if s.remove { serde_json::Value::Null } else { serde_json::from_str(&s.value_json).context(tx!("value_json must be JSON"))? };
                if s.key == timeline::clip::TRACKS {
                    crate::libraries::canonical_tracks(&mut json);
                }
                // Keyframes: checked, and kept as they read back (none left: the property goes).
                if s.key == timeline::keys::KEYS && !s.remove {
                    let keys = timeline::keys::parse(&json)?;
                    crate::compositing::check_keys(&keys)?;
                    // A track's keys act on the whole track, in the sequence's time: a sound
                    // track's level and pan (its mix); a picture track's opacity, position,
                    // scale (one number) and rotation (its montage).
                    let on_track = self.doc()?.project().track(s.target).is_ok();
                    if let Some(name) = keys.keys().find(|n| crate::buses::PLACE_KEYS.iter().any(|(k, _)| k == n)).filter(|_| !on_track) {
                        bail!(tx!("{name} is a sound track's place in a surround mix: a clip has a pan alone"));
                    }
                    if let Ok(t) = self.doc()?.project().track(s.target) {
                        if t.kind == timeline::TrackKind::Audio {
                            let place = |n: &str| crate::buses::PLACE_KEYS.iter().any(|(k, _)| *k == n);
                            if let Some(name) = keys.keys().find(|n| *n != "level" && *n != "pan" && !place(n)) {
                                bail!(tx!("a sound track's keyframes are its level, its pan and its place in a surround mix (pan_depth, pan_center, lfe), not {name}"));
                            }
                        } else {
                            let allowed = crate::compositing::TRACK_PICTURE_KEYS;
                            if let Some(name) = keys.keys().find(|n| !allowed.contains(&n.as_str())) {
                                bail!(tx!("a picture track's keyframes are its {settings}, not {name}", settings = allowed.join(", ")));
                            }
                            ensure!(keys.get("scale").is_none_or(|c| c.keys.iter().all(|k| k.value.len() == 1)), tx!("a picture track's scale is one number, the same both ways"));
                        }
                    }
                    json = timeline::keys::to_value(&keys).map(|v| serde_json::to_value(v).unwrap_or_default()).unwrap_or(serde_json::Value::Null);
                }
                let gone = s.remove || (s.key == timeline::keys::KEYS && json.is_null());
                let value: Option<Value> = if gone { None } else { Some(serde_json::from_value(json).context(tx!("value_json must be JSON"))?) };
                let change = Change::SetProp { target: s.target, key: s.key.clone(), value };
                self.doc()?.apply(&tx!("set {key}", key = s.key).shown(), &[change])?;
                0
            }
            K::Begin(b) if b.preview => {
                self.doc()?.begin_preview(&label(&b.label, tx_later!("trim")))?;
                self.owner = self.client;
                0
            }
            K::Begin(b) => {
                self.doc()?.begin(&label(&b.label, tx_later!("edits")))?;
                0
            }
            K::Commit(_) => {
                self.doc()?.commit()?;
                0
            }
            K::Abort(a) if a.reopen => {
                self.doc()?.reopen_preview()?;
                0
            }
            K::Abort(_) => {
                self.doc()?.abort()?;
                0
            }
            K::Undo(_) => {
                let label = self.doc()?.undo()?;
                return Ok((0, serde_json::json!({ "undid": label }).to_string()));
            }
            K::Redo(_) => {
                self.doc()?.redo()?;
                0
            }
            K::MarkVersion(m) => {
                self.doc()?.mark_version(&m.name)?;
                0
            }
            K::GoToVersion(g) => {
                self.doc()?.go_to_version(&g.name)?;
                0
            }
            K::GoToStep(g) => {
                self.doc()?.go_to_step(g.step)?;
                0
            }
            _ => bail!(tx!("not an editing command")),
        }, String::new()))
    }

    pub fn in_transaction(&self) -> bool {
        self.open.as_ref().is_some_and(|(_, d)| d.in_transaction())
    }

    pub fn timeline(&self, sequence: u64, from: i64, to: i64, kinds: &[String], only: &[u64], preview: bool) -> Result<v1::TimelineRange> {
        let p = if preview { self.playing()? } else { self.model()? };
        let seq = p.sequence(sequence)?;
        let frame = seq.frame();
        // 0 runs to the end; a negative end asks for no items at all.
        let to = if to == 0 { i64::MAX } else { to };
        // What each source plays, worked out once: the pieces of a clip all play its tracks.
        let mut plays: std::collections::HashMap<(u64, &str, Option<&str>), serde_json::Value> = std::collections::HashMap::new();
        let overrides = crate::playback::role_overrides(p);
        let tracks: Vec<serde_json::Value> = seq
            .tracks
            .iter()
            .map(|t| {
                let items = if to > from && (only.is_empty() || only.contains(&t.id)) { t.items_in(from, to) } else { &[] };
                // Each item with what it plays, through its clip if it has one.
                let items: Vec<serde_json::Value> = items
                    .iter()
                    .map(|i| {
                        let mut v = serde_json::to_value(i).expect("items serialize");
                        // A through edit at its start: it plays on from the item before.
                        let k = t.items.partition_point(|x| x.start < i.start);
                        if k > 0 && timeline::edit::through(&t.items[k - 1], i) {
                            v["through"] = serde_json::Value::Bool(true);
                        }
                        let resolve = || {
                            p.resolve_item(i)
                                .ok()
                                .flatten()
                                .map(|(media, channel, offset)| serde_json::json!({"media": media, "channel": channel, "offset": offset}))
                                .unwrap_or(serde_json::Value::Null)
                        };
                        v["plays"] = match &i.source {
                            timeline::Source::Clip { clip, track } => {
                                let angle = match i.props.get(timeline::multicam::ANGLE) {
                                    Some(timeline::Value::Text(a)) => Some(a.as_str()),
                                    _ => None,
                                };
                                plays.entry((*clip, track.as_str(), angle)).or_insert_with(resolve).clone()
                            }
                            _ => resolve(),
                        };
                        // A speed change: what it says and the clip it uses.
                        if let Some(r) = crate::controller::item_times::retime(&i.props, i.source_in, i.dur, frame) {
                            v["retime"] = r;
                        }
                        // A multicam piece: the clip its angle plays at its in point, and the
                        // offset from the piece's (group) time to that clip's, for its pictures.
                        if let Ok(Some((clip, offset, _))) = p.item_angle_clip(i) {
                            v["angle_clip"] = serde_json::json!({"clip": clip, "offset": offset});
                        }
                        // A sound item's channel role and the pan it plays at.
                        if t.kind == timeline::TrackKind::Audio {
                            let role = crate::playback::project_role(p, i);
                            let (_, pan) = crate::playback::item_mix(t, i, role.as_deref(), &overrides);
                            v["role"] = role.map_or(serde_json::Value::Null, serde_json::Value::from);
                            v["pan"] = serde_json::json!(pan);
                        }
                        v
                    })
                    .collect();
                serde_json::json!({"id": t.id, "kind": t.kind, "name": t.name, "number": t.number, "label": t.label(), "props": t.props, "end": t.end(), "items": items})
            })
            .collect();
        let annotations: Vec<&timeline::Annotation> = if kinds.is_empty() {
            Vec::new()
        } else {
            p.annotations.values().filter(|a| kinds.contains(&a.kind) && seq.tracks.iter().any(|t| t.id == a.target)).collect()
        };
        let json = serde_json::json!({"id": seq.id, "name": seq.name, "rate": seq.rate, "props": seq.props, "tracks": tracks, "annotations": annotations});
        Ok(v1::TimelineRange { json: json.to_string() })
    }

    pub fn slips(&self, sequence: u64) -> Result<v1::Slips> {
        let p = self.model()?;
        let seq = p.sequence(sequence)?;
        let list: Vec<serde_json::Value> = seq
            .tracks
            .iter()
            .flat_map(|t| t.items.iter().filter(|i| i.slip != 0).map(move |i| serde_json::json!({"item": i.id, "track": t.id, "start": i.start, "slip": i.slip})))
            .collect();
        Ok(v1::Slips { json: serde_json::Value::Array(list).to_string() })
    }

    /// GetProject: the whole of it, or (`header`) only what it is, nothing read for it.
    pub fn project(&mut self, q: &v1::GetProject) -> Result<v1::ProjectState> {
        let header = q.header;
        // Every sequence, read for the list (or with header, those asked for); bins only
        // as they are needed.
        if let Some((_, d)) = self.open.as_mut() {
            let seqs: Vec<_> = if header {
                let all = d.sequence_units();
                q.sequences.iter().map(|&id| timeline::units::Unit::Sequence(id)).filter(|u| all.contains(u)).collect()
            } else {
                d.sequence_units()
            };
            if !seqs.is_empty() {
                d.load(&seqs)?;
            }
        }
        let Some((path, d)) = &self.open else { return Ok(v1::ProjectState::default()) };
        let p = self.model()?;
        let json = if header {
            let mut j = serde_json::json!({"id": p.id, "props": p.props,
                "read": {"bins": d.loaded().iter().filter(|u| matches!(u, timeline::units::Unit::Bin(_))).count(),
                         "sequences": d.loaded().iter().filter(|u| matches!(u, timeline::units::Unit::Sequence(_))).count()}});
            if !q.sequences.is_empty() {
                j["sequences"] = serde_json::json!(q.sequences.iter().filter_map(|id| p.sequences.get(id)).collect::<Vec<_>>());
            }
            if !q.annotations_of.is_empty() {
                let of: std::collections::HashSet<u64> = q.annotations_of.iter().copied().collect();
                j["annotations"] = serde_json::json!(p.annotations.values().filter(|a| of.contains(&a.target)).collect::<Vec<_>>());
            }
            if q.sequence_names {
                // Read or not: one not read is named by the index's row.
                let mut ids: Vec<u64> = d.sequence_units().into_iter().filter_map(|u| if let timeline::units::Unit::Sequence(id) = u { Some(id) } else { None }).collect();
                ids.sort_unstable();
                j["sequence_names"] = serde_json::json!(ids.iter().map(|&id| serde_json::json!({"id": id, "name": self.unit_name(timeline::units::Unit::Sequence(id))})).collect::<Vec<_>>());
            }
            j
        } else { serde_json::json!({
            "id": p.id,
            "props": p.props,
            "sequences": p.sequences.values().collect::<Vec<_>>(),
            "relationships": p.relationships.values().collect::<Vec<_>>(),
            "annotations": p.annotations.values().collect::<Vec<_>>(),
            "objects": p.objects.values().collect::<Vec<_>>(),
            // What is read now: the rest is read as it is needed.
            "read": {"bins": d.loaded().iter().filter(|u| matches!(u, timeline::units::Unit::Bin(_))).count(),
                     "sequences": d.loaded().iter().filter(|u| matches!(u, timeline::units::Unit::Sequence(_))).count()},
        }) };
        let (undo, redo) = d.undo_redo_labels()?;
        Ok(v1::ProjectState {
            open: true,
            path: path.display().to_string(),
            version: d.version(),
            json: json.to_string(),
            undo_label: undo.unwrap_or_default(),
            redo_label: redo.unwrap_or_default(),
            in_transaction: d.in_transaction(),
            versions: d.versions()?.into_iter().map(|(name, entry)| v1::NamedVersion { name, entry }).collect(),
            head: d.head(),
        })
    }

    /// Which project is open and its version: what tells the state stream it changed.
    pub fn key(&self) -> (bool, String, u64) {
        match &self.open {
            Some((path, d)) => (true, path.display().to_string(), d.version()),
            None => (false, String::new(), 0),
        }
    }

    /// The open project as the state stream reports it, without its content.
    pub fn update(&self) -> Result<v1::ProjectUpdate> {
        let Some((path, d)) = &self.open else { return Ok(v1::ProjectUpdate::default()) };
        let (undo, redo) = d.undo_redo_labels()?;
        Ok(v1::ProjectUpdate {
            open: true,
            path: path.display().to_string(),
            version: d.version(),
            undo_label: undo.unwrap_or_default(),
            redo_label: redo.unwrap_or_default(),
            in_transaction: d.in_transaction(),
            ..Default::default()
        })
    }

    /// Whether anything changed after version `since` that playing `sequence` reads: its
    /// tracks, items and their properties. Unsure counts as yes.
    pub fn touches(&self, since: u64, sequence: u64) -> bool {
        use timeline::Change as C;
        let Some((_, d)) = &self.open else { return true };
        let Some(updates) = d.changes_since(since) else { return true };
        let p = d.working();
        let on = |id: u64| p.sequence_of(id).is_none_or(|s| s == sequence);
        updates.iter().flat_map(|u| &u.changes).any(|c| match c {
            C::AddSequence(s) | C::RemoveSequence(s) => s.id == sequence,
            C::AddTrack { sequence: s, .. } | C::RemoveTrack { sequence: s, .. } | C::RenameTrack { sequence: s, .. } | C::RenumberTrack { sequence: s, .. } | C::SetRate { sequence: s, .. } => *s == sequence,
            C::AddItem { track, .. } | C::RemoveItem { track, .. } | C::Shift { track, .. } => on(*track),
            // How roles mix down, for the whole project.
            C::SetProp { key, .. } if key == crate::playback::ROLE_MIX => true,
            // The color every sequence is composited in.
            C::SetProp { key, .. } if key == crate::colour::MANAGEMENT || key == crate::colour::VIEWING_LUT => true,
            C::SetProp { target, .. } => match p.sequence_of(*target) {
                Some(s) => s == sequence,
                // A clip's (a relink, a role) matters where the sequence plays it; the
                // project's (but how roles mix), a relationship's or an annotation's
                // playback reads none of.
                None if p.objects.contains_key(target) => plays_clip(p, sequence, *target),
                None => !p.contains(*target),
            },
            C::AddRelationship(_) | C::RemoveRelationship(_) | C::AddAnnotation(_) | C::RemoveAnnotation(_) | C::AddObject(_) | C::RemoveObject(_) => false,
        })
    }

    /// Whether the edits since `since` set a property of object `id` (a clip's source
    /// levels, say), or are no longer kept to tell.
    pub fn sets_prop_of(&self, since: u64, id: u64) -> bool {
        let Some((_, d)) = &self.open else { return false };
        let Some(updates) = d.changes_since(since) else { return true };
        updates.iter().flat_map(|u| &u.changes).any(|c| matches!(c, timeline::Change::SetProp { target, .. } if *target == id))
    }

    /// The updates after `since` as JSON, or None if they are no longer kept.
    pub fn updates_json(&self, since: u64) -> Option<String> {
        let (_, d) = self.open.as_ref()?;
        d.changes_since(since).and_then(|u| serde_json::to_string(&u).ok())
    }

    pub fn changes(&self, since: u64) -> Result<v1::Changes> {
        let Some((_, d)) = &self.open else { bail!(tx!("no project is open")) };
        Ok(match d.changes_since(since) {
            Some(ups) => v1::Changes { version: d.version(), reload: false, updates_json: serde_json::to_string(&ups)? },
            None => v1::Changes { version: d.version(), reload: true, updates_json: "[]".into() },
        })
    }
}

/// Bins `every_object` reads at once before answering; more are read in the background.
const READ_HERE: usize = 8;

/// The numbers in `text` (a command's or query's, as Debug shows it), each once.
fn ids_in(text: &str) -> Vec<u64> {
    let b = text.as_bytes();
    let mut ids = Vec::new();
    let mut i = 0;
    while i < b.len() {
        if b[i].is_ascii_digit() {
            let start = i;
            while i < b.len() && b[i].is_ascii_digit() {
                i += 1;
            }
            if let Ok(n) = text[start..i].parse::<u64>() {
                ids.push(n);
            }
        } else {
            i += 1;
        }
    }
    ids.sort_unstable();
    ids.dedup();
    ids
}
