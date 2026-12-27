//! Sync and Multicam on chosen clips (docs/sync-multicam-spec.md, "Sync and Multicam on
//! chosen clips"): SyncPairs pairs each chosen clip with picture with the chosen clip of
//! sound alone that runs with it and makes each pair a synced clip; MakeMulticam makes
//! the chosen clips the angles of a multicam, ordered and named. By sound, the clips are
//! matched on the solve's thread first (solve_glue.rs) and the clips made when it is
//! done; pairs by timecode are looked at there too (the sync report says when each
//! starts).

use text::{tx, tx_later};
use std::collections::BTreeMap;
use std::sync::mpsc::Sender;

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};

use super::Controller;
use super::solve_glue::After;

/// A chosen clip as the pairing reads it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Chosen {
    pub id: u64,
    pub name: String,
    pub picture: bool,
    pub length: i64,
}

/// Each picture clip with the sound clip that runs with it for longest (of two that run
/// as long, the later made), and the offset to sync them by: the sound's clip time at
/// the picture's time 0. `span`: each clip's start and end on one clock. Returns the
/// pairs and the picture clips nothing ran with.
pub fn pairs(pictures: &[u64], sounds: &[u64], span: &BTreeMap<u64, (i64, i64)>) -> (Vec<(u64, u64, i64)>, Vec<u64>) {
    let (mut made, mut left) = (Vec::new(), Vec::new());
    for &p in pictures {
        let best = span.get(&p).and_then(|&(p0, p1)| {
            sounds.iter().filter_map(|&s| span.get(&s).map(|&(s0, s1)| (p1.min(s1) - p0.max(s0), s, p0 - s0))).filter(|x| x.0 > 0).max_by_key(|x| (x.0, x.1))
        });
        match best {
            Some((_, s, offset)) => made.push((p, s, offset)),
            None => left.push(p),
        }
    }
    (made, left)
}

/// What a take's clips are called together: what their names start with alike (three
/// letters or more), else the first's.
pub fn shared_name(names: &[String]) -> String {
    let Some(first) = names.first() else { return String::new() };
    let mut both: Vec<char> = first.chars().collect();
    for n in &names[1..] {
        let alike = both.iter().zip(n.chars()).take_while(|(a, b)| **a == *b).count();
        both.truncate(alike);
    }
    let both: String = both.into_iter().collect();
    let both = both.trim_end_matches([' ', '_', '-', '.', '(']);
    if both.chars().count() >= 3 && names.len() > 1 { both.to_string() } else { first.clone() }
}

/// Each angle's name: its clip's, one used already given " 2", " 3".
pub fn angle_names(names: &[String]) -> Vec<String> {
    let mut used: Vec<String> = Vec::new();
    for name in names {
        let (mut n, mut k) = (name.clone(), 2);
        while used.contains(&n) {
            n = format!("{name} {k}");
            k += 1;
        }
        used.push(n);
    }
    used
}

/// A command that lines chosen clips up on the solve's thread: by their sound, or pairs
/// by timecode (which reads each clip's file for the sync report).
pub(super) fn by_sound(kind: &K) -> bool {
    let sound = |how: &str| how.is_empty() || how == "sound";
    match kind {
        K::SyncPairs(x) => (sound(&x.how) || x.how == "timecode") && !x.check,
        K::MakeMulticam(x) => sound(&x.how) && !x.check,
        K::AddMulticam(m) => m.line_up && m.sync() == v1::MulticamSync::Sound,
        K::SyncAndGroup(_) => true,
        _ => false,
    }
}

/// What a sync report suggests, done to `p`: a device made for each of its devices whose
/// clips have none yet and those clips given it (`devices`), and each clip's sync role
/// (`roles`). Returns the changes made and {the report's device key: the device's id}.
pub fn apply_report(p: &mut timeline::Project, report: &Value, devices: bool, roles: bool) -> Result<(Vec<timeline::Change>, Value)> {
    let mut changes = Vec::new();
    let mut made = serde_json::Map::new();
    if devices {
        for d in report["devices"].as_array().into_iter().flatten() {
            let clips: Vec<u64> = d["clips"].as_array().into_iter().flatten().filter_map(Value::as_u64).filter(|c| p.device_of(*c).is_none()).collect();
            if clips.is_empty() {
                continue;
            }
            let ident = &d["identity"];
            let mut identity = timeline::Props::new();
            for k in ["serial", "reel", "folder"] {
                if let Some(v) = ident[k].as_str().filter(|v| !v.is_empty()) {
                    identity.insert(format!("editbrain.{k}"), timeline::Value::Text(v.into()));
                }
            }
            let (id, applied) = p.add_device(d["name"].as_str().unwrap_or(""), ident["kind"].as_str().unwrap_or("camera"), identity)?;
            changes.extend(applied.changes);
            changes.extend(p.set_device(&clips, id)?.changes);
            made.insert(d["key"].as_str().unwrap_or("").to_string(), id.into());
        }
    }
    if roles {
        let mut by_role: BTreeMap<String, Vec<u64>> = BTreeMap::new();
        for (clip, role) in report["roles"].as_object().into_iter().flatten() {
            let clip = clip.parse().map_err(|_| anyhow!(tx!("the report's roles are by clip id, not {clip:?}")))?;
            by_role.entry(role.as_str().unwrap_or("").to_string()).or_default().push(clip);
        }
        for (role, mut clips) in by_role {
            // One that has the role already is left: applied again, nothing changes.
            clips.retain(|c| match p.objects.get(c).and_then(|o| o.props.get(timeline::syncmap::ROLE)) {
                Some(timeline::Value::Text(r)) => *r != role,
                _ => !role.is_empty(),
            });
            if !clips.is_empty() {
                changes.extend(p.set_sync_role(&clips, &role)?.changes);
            }
        }
    }
    Ok((changes, Value::Object(made)))
}

/// SyncAndGroup's work, on a copy of the project: the report (made here unless given),
/// devices and roles, the solve, the groups. Returns every change to make, in order,
/// and the reply.
pub fn sync_and_group(p: &timeline::Project, media: &mut crate::playback::MediaCache, x: &v1::SyncAndGroup) -> Result<(Vec<timeline::Change>, Value)> {
    let report: Value = if x.report_json.trim().is_empty() { crate::sync_report::check(p, media, &x.clips)? } else { serde_json::from_str(&x.report_json).map_err(|e| anyhow!(tx!("report_json: {e}")))? };
    let mut p = p.clone();
    let (mut changes, devices) = apply_report(&mut p, &report, true, true)?;
    let (placed, solved) = crate::sync_solve::solve(&p, media, &x.clips, &json!({}))?;
    p.apply_changes(&placed)?;
    changes.extend(placed);
    let ids = if x.clips.is_empty() { crate::sync_solve::placed(&p) } else { x.clips.clone() };
    let lengths = crate::sync_solve::lengths(&p, media, &ids);
    let (groups, grouped) = crate::sync_solve::build_groups(&mut p, &lengths, if x.name.is_empty() { "Event" } else { &x.name }, if x.max_gap > 0.0 { x.max_gap } else { 300.0 })?;
    changes.extend(grouped);
    Ok((changes, json!({"report": report, "devices": devices, "solved": solved, "groups": groups})))
}

fn how_of(how: &str, among: &[&'static str]) -> Result<&'static str> {
    let how = if how.is_empty() { "sound" } else { how };
    among.iter().copied().find(|h| *h == how).ok_or_else(|| anyhow!(tx!("how is {choices}, not {how:?}", choices = among.iter().map(|h| format!("\"{h}\"")).collect::<Vec<_>>().join(", "))))
}

const PAIR_WAYS: [&str; 3] = ["sound", "timecode", "marks"];
const MULTICAM_WAYS: [&str; 4] = ["sound", "timecode", "in", "out"];
/// The options of a solve that matches chosen clips to each other and writes nothing.
const MATCH_ONLY: &str = r#"{"all": true, "locks": false, "place": false}"#;

fn multicam_title(how: &str) -> &'static str {
    match how {
        "timecode" => tx_later!("Multicam by timecode"),
        "in" => tx_later!("Multicam by in marks"),
        "out" => tx_later!("Multicam by out marks"),
        _ => tx_later!("Multicam by waveform"),
    }
}

fn unique(clips: &[u64]) -> Vec<u64> {
    let mut out = Vec::new();
    for &c in clips {
        if !out.contains(&c) {
            out.push(c);
        }
    }
    out
}

impl Controller {
    /// The chosen clips as the pairing reads them.
    fn chosen(&mut self, clips: &[u64]) -> Result<Vec<Chosen>> {
        if clips.is_empty() {
            return Ok(Vec::new());
        }
        let info = self.clips_info(clips)?;
        let p = self.editing.model()?;
        Ok(clips
            .iter()
            .zip(info)
            .map(|(&id, i)| Chosen {
                id,
                name: p.object(id).ok().and_then(|o| match o.props.get("editbrain.name") {
                    Some(timeline::Value::Text(t)) if !t.is_empty() => Some(t.clone()),
                    _ => None,
                }).unwrap_or_else(|| format!("clip {id}")),
                picture: i["tracks"].as_array().is_some_and(|t| t.iter().any(|n| n.as_str().is_some_and(|n| n.starts_with('V')))),
                length: i["length"].as_i64().unwrap_or(0),
            })
            .collect())
    }

    /// SyncPairs and MakeMulticam (and AddMulticam's line_up) by sound, outside a
    /// transaction: started on the solve's thread and answered when it is done.
    pub(super) fn start_chosen(&mut self, kind: &K, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) {
        let (name, started): (&str, Result<(Vec<u64>, After)>) = match kind {
            K::SyncPairs(x) => ("SyncPairs", (|| {
                let clips = unique(&x.clips);
                let chosen = self.chosen(&clips)?;
                split(&chosen)?;
                Ok((clips, After::Pairs(x.clone(), chosen)))
            })()),
            K::MakeMulticam(x) => ("MakeMulticam", self.multicam_of(x).map(|m| (m.angles.iter().map(|a| a.clip).collect(), After::Multicam(m, true)))),
            K::AddMulticam(m) => ("AddMulticam", Ok((m.angles.iter().map(|a| a.clip).collect(), After::Multicam(m.clone(), false)))),
            K::SyncAndGroup(g) => ("SyncAndGroup", Ok((g.clips.clone(), After::Group(g.clone())))),
            _ => return,
        };
        match started {
            Ok((clips, after)) => {
                self.start_solve_for(&v1::SolveSync { clips, options_json: MATCH_ONLY.into(), label: String::new() }, after, id, client, reply);
            }
            Err(e) => self.answer(reply, client, id, name, Err(e)),
        }
    }

    /// ApplySyncReport.
    pub(super) fn apply_sync_report(&mut self, x: &v1::ApplySyncReport) -> Result<(u64, String)> {
        let report: Value = serde_json::from_str(&x.report_json).map_err(|e| anyhow!(tx!("report_json: {e}")))?;
        let mut p = self.editing.model()?.clone();
        let (changes, devices) = apply_report(&mut p, &report, !x.skip_devices, !x.skip_roles)?;
        if !changes.is_empty() {
            let label = crate::editing::step_name(&x.label, tx_later!("Apply the sync report"));
            self.sub(K::ApplyChanges(v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? }))?;
        }
        Ok((0, json!({"devices": devices}).to_string()))
    }

    /// SyncPairs where it is answered at once (by marks; asked only whether the clips can be paired).
    pub(super) fn sync_pairs(&mut self, x: &v1::SyncPairs) -> Result<(u64, String)> {
        let how = how_of(&x.how, &PAIR_WAYS)?;
        let clips = unique(&x.clips);
        let chosen = self.chosen(&clips)?;
        if how == "marks" && !x.check {
            ensure!(chosen.len() == 2, tx!("choose two clips: one with picture, one with sound, each with a mark in at the sync point"));
            let pictures: Vec<&Chosen> = chosen.iter().filter(|c| c.picture).collect();
            // Two cameras: which is the sound is not for guessing.
            ensure!(pictures.len() < 2, tx!("both clips have picture. Sync puts a clip of sound to a clip of picture; for two cameras, Clip ▸ Multicam ▸ By in marks"));
            let Some(picture) = pictures.first() else { bail!(tx!("neither clip has picture")) };
            let sound = chosen.iter().find(|c| c.id != picture.id).expect("two clips");
            let (made, _) = self.sub(K::MakeSyncedClip(v1::MakeSyncedClip { picture: picture.id, sound: sound.id, by_marks: true, label: x.label.clone(), ..Default::default() }))?;
            return Ok((made, json!({"made": [made], "names": [self.name_of(made)], "left": []}).to_string()));
        }
        if x.check {
            split(&chosen)?;
            return Ok((0, "{}".into()));
        }
        bail!(tx!("not inside a transaction: it is answered once its thread has looked at the clips"))
    }

    fn name_of(&self, id: u64) -> String {
        self.editing.model().ok().and_then(|p| p.object(id).ok()).and_then(|o| match o.props.get("editbrain.name") {
            Some(timeline::Value::Text(t)) => Some(t.clone()),
            _ => None,
        }).unwrap_or_default()
    }

    /// The pairs made synced clips, one undo step: by where a solve put each clip
    /// (`found`, its reply), or by timecode where the sync report says each starts
    /// (`found`, the report: a picture's timecode as the time of day it says, a sound
    /// file's time reference).
    pub(super) fn pairs_made(&mut self, x: &v1::SyncPairs, chosen: &[Chosen], found: &Value) -> Result<(u64, String)> {
        let (pictures, sounds) = split(chosen)?;
        let by_timecode = x.how == "timecode";
        let length: BTreeMap<u64, i64> = chosen.iter().map(|c| (c.id, c.length)).collect();
        let span: BTreeMap<u64, (i64, i64)> = found["clips"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|c| by_timecode || c["placed"].as_bool() == Some(true))
            .filter_map(|c| {
                let (id, at) = (c["id"].as_u64()?, c[if by_timecode { "start" } else { "offset" }].as_i64()?);
                Some((id, (at, at + length.get(&id)?)))
            })
            .collect();
        let (found, left) = pairs(&pictures, &sounds, &span);
        let names: BTreeMap<u64, &str> = chosen.iter().map(|c| (c.id, c.name.as_str())).collect();
        let left: Vec<&str> = left.iter().map(|c| names[c]).collect();
        let none = if left.is_empty() { String::new() } else { format!("no sound found for {}{}", left.iter().take(4).copied().collect::<Vec<_>>().join(", "), if left.len() > 4 { " and more" } else { "" }) };
        ensure!(!found.is_empty(), "{}", if none.is_empty() { "no clip of sound runs with a clip of picture" } else { &none });
        let title = crate::editing::step_name(&x.label, if by_timecode { tx_later!("Sync by timecode") } else { tx_later!("Sync by waveform") });
        let made = self.one_step(&title, |c| found.iter().map(|&(picture, sound, offset)| Ok(c.sub(K::MakeSyncedClip(v1::MakeSyncedClip { picture, sound, offset, ..Default::default() }))?.0)).collect::<Result<Vec<u64>>>())?;
        let made_names: Vec<String> = made.iter().map(|&m| self.name_of(m)).collect();
        Ok((made[0], json!({"made": made, "names": made_names, "left": left}).to_string()))
    }

    /// MakeMulticam's AddMulticam: the angles ordered and named, the multicam named.
    fn multicam_of(&mut self, x: &v1::MakeMulticam) -> Result<v1::AddMulticam> {
        let how = how_of(&x.how, &MULTICAM_WAYS)?;
        let clips = unique(&x.clips);
        ensure!(clips.len() >= 2, tx!("choose two or more clips in a bin (each becomes an angle)"));
        let chosen = self.chosen(&clips)?;
        let pictures: Vec<&Chosen> = chosen.iter().filter(|c| c.picture).collect();
        ensure!(!pictures.is_empty(), tx!("none of the chosen clips has picture (Clip ▸ Sync puts sound to picture)"));
        let order: Vec<&Chosen> = pictures.iter().copied().chain(chosen.iter().filter(|c| !c.picture)).collect();
        let names = angle_names(&order.iter().map(|c| c.name.clone()).collect::<Vec<_>>());
        let name = if x.name.is_empty() { format!("{} (mc)", shared_name(&pictures.iter().map(|c| c.name.clone()).collect::<Vec<_>>())) } else { x.name.clone() };
        Ok(v1::AddMulticam {
            name,
            angles: order.iter().zip(names).map(|(c, name)| v1::MulticamAngle { clip: c.id, name, mark: 0, rate: 0.0 }).collect(),
            sync: match how {
                "timecode" => v1::MulticamSync::Timecode,
                "in" => v1::MulticamSync::InPoints,
                "out" => v1::MulticamSync::OutPoints,
                _ => v1::MulticamSync::Sound,
            } as i32,
            props_json: String::new(),
            label: crate::editing::step_name(&x.label, multicam_title(how)),
            line_up: how == "sound",
        })
    }

    /// MakeMulticam where it can be answered at once (by timecode, by marks).
    pub(super) fn make_multicam(&mut self, x: &v1::MakeMulticam) -> Result<(u64, String)> {
        let m = self.multicam_of(x)?;
        if x.check {
            return Ok((0, "{}".into()));
        }
        ensure!(!m.line_up, tx!("not inside a transaction: by sound it is answered once its thread has matched the clips"));
        let said = json!({"name": m.name, "angles": m.angles.iter().map(|a| a.name.clone()).collect::<Vec<_>>()}).to_string();
        Ok((self.sub(K::AddMulticam(m))?.0, said))
    }

    /// A multicam's angles put where a solve found them (`solved`, its reply) and the
    /// multicam made; an angle that matched nothing: none made, each named with why.
    pub(super) fn multicam_lined_up(&mut self, mut m: v1::AddMulticam, chosen: bool, solved: &Value) -> Result<(u64, String)> {
        let found: BTreeMap<u64, &Value> = solved["clips"].as_array().into_iter().flatten().filter_map(|c| Some((c["id"].as_u64()?, c))).collect();
        let lost: Vec<String> = m
            .angles
            .iter()
            .filter(|a| found.get(&a.clip).is_none_or(|c| c["placed"].as_bool() != Some(true)))
            .map(|a| {
                let c = found.get(&a.clip);
                format!("{}: {}", c.and_then(|c| c["name"].as_str()).filter(|n| !n.is_empty()).unwrap_or("a clip"), c.and_then(|c| c["why"].as_str()).filter(|w| !w.is_empty()).unwrap_or("its sound matched nothing"))
            })
            .collect();
        if !lost.is_empty() {
            let other = if chosen { "\n\nTo line them up another way: Clip ▸ Multicam ▸ By in marks (mark in at a clap or a word on each), or By timecode." } else { "" };
            bail!("{}{other}", lost.join(if chosen { "\n" } else { "; " }));
        }
        for a in &mut m.angles {
            let c = found[&a.clip];
            a.mark = -c["offset"].as_i64().unwrap_or(0);
            a.rate = c["rate"].as_f64().unwrap_or(1.0);
        }
        m.line_up = false;
        let said = json!({"name": m.name, "angles": m.angles.iter().map(|a| a.name.clone()).collect::<Vec<_>>()}).to_string();
        Ok((self.sub(K::AddMulticam(m))?.0, said))
    }
}

/// The chosen clips with picture and those of sound alone, or why nothing can be paired.
fn split(chosen: &[Chosen]) -> Result<(Vec<u64>, Vec<u64>)> {
    let pictures: Vec<u64> = chosen.iter().filter(|c| c.picture).map(|c| c.id).collect();
    let sounds: Vec<u64> = chosen.iter().filter(|c| !c.picture).map(|c| c.id).collect();
    ensure!(
        !pictures.is_empty() && !sounds.is_empty(),
        if pictures.len() > 1 && sounds.is_empty() { tx!("choose clips with picture and the clips of sound alone recorded with them (for a multicam of cameras: Clip ▸ Multicam)") } else { tx!("choose clips with picture and the clips of sound alone recorded with them") });
    Ok((pictures, sounds))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn each_picture_takes_the_sound_that_runs_with_it_longest() {
        let span: BTreeMap<u64, (i64, i64)> = [(1, (100, 200)), (2, (300, 400)), (3, (500, 600)), (10, (90, 150)), (11, (140, 420)), (12, (0, 50))].into();
        let (made, left) = pairs(&[1, 2, 3, 4], &[10, 11, 12, 13], &span);
        // Clip 1 runs 50 with 10 and 60 with 11; 2 only with 11; 3 with none; 4 has no place.
        assert_eq!(made, vec![(1, 11, -40), (2, 11, 160)]);
        assert_eq!(left, vec![3, 4]);
        // Of two that run as long with it, the later made.
        let span: BTreeMap<u64, (i64, i64)> = [(1, (0, 100)), (10, (0, 100)), (11, (0, 100))].into();
        assert_eq!(pairs(&[1], &[10, 11], &span).0, vec![(1, 11, 0)]);
        // Touching is not running together.
        let span: BTreeMap<u64, (i64, i64)> = [(1, (0, 100)), (10, (100, 200))].into();
        assert_eq!(pairs(&[1], &[10], &span), (vec![], vec![1]));
    }

    #[test]
    fn a_sync_report_applied_makes_devices_and_sets_roles() {
        let mut p = timeline::Project::default();
        p.add_object("editbrain.bin", Default::default()).unwrap();
        let clip = |p: &mut timeline::Project| p.add_object(timeline::clip::CLIP, Default::default()).unwrap().0;
        let (a, b, r) = (clip(&mut p), clip(&mut p), clip(&mut p));
        let report = json!({"devices": [{"key": "serial:FX6", "name": "Cam A", "identity": {"serial": "FX6", "reel": "", "folder": "cam-a"}, "clips": [a, b]},
                                        {"key": "folder:rec", "name": "Recorder", "identity": {"folder": "rec"}, "clips": [r]}],
                            "roles": {a.to_string(): "scratch", b.to_string(): "scratch", r.to_string(): "sound"}});
        let mut copy = p.clone();
        let (changes, made) = apply_report(&mut copy, &report, true, true).unwrap();
        p.apply_changes(&changes).unwrap();
        let cam = made["serial:FX6"].as_u64().unwrap();
        assert!(p.is_device(cam) && p.device_of(a) == Some(cam) && p.device_of(b) == Some(cam) && p.device_of(r) == made["folder:rec"].as_u64());
        assert_eq!((p.sync_role(a), p.sync_role(r)), (Some("scratch".into()), Some("sound".into())));
        // Again: its clips have their devices and their roles, so nothing is made or set.
        let (again, made) = apply_report(&mut p.clone(), &report, true, true).unwrap();
        assert!(again.is_empty() && made.as_object().unwrap().is_empty());
        assert!(apply_report(&mut p.clone(), &json!({"roles": {"x": "sound"}}), true, true).is_err());
    }

    #[test]
    fn a_multicam_is_named_for_what_its_cameras_names_share() {
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        assert_eq!(shared_name(&s(&["16B-3 (A cam)", "16B-3 (B cam)"])), "16B-3");
        assert_eq!(shared_name(&s(&["a_1", "b"])), "a_1");
        assert_eq!(shared_name(&s(&["ab_1", "ab_2"])), "ab_1"); // "ab": too short to be a name
        assert_eq!(shared_name(&s(&["only"])), "only");
        assert_eq!(angle_names(&s(&["cam", "cam", "rec", "cam", "cam 2"])), s(&["cam", "cam 2", "rec", "cam 3", "cam 2 2"]));
    }
}
