//! Audio inserts on items and tracks (docs/compositing-audio-spec.md, the audio effects
//! architecture): kept in their `editbrain.audio_fx` property as a list, each with an id
//! of its own (so moving one keeps its keyframes), its effect (audio-dsp's registry), on
//! or bypassed, and its settings. A setting with keyframes has them in the owner's
//! `editbrain.keys` as "insert.<id>.<setting>": in the clip's time on an item, as its
//! level keys are, in the sequence's on a track.
//!
//! The edits (AddInsert, RemoveInsert, MoveInsert, SetInsert) are worked out here as the
//! property they leave, and made by the controller as one undo step; playback builds the
//! chains (audio::graph) from the same lists.

use text::tx;
use std::collections::BTreeMap;
use std::sync::Arc;

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value as Json, json};
use timeline::{Props, Value};

/// The property an item's or a track's inserts are kept in.
pub const AUDIO_FX: &str = "editbrain.audio_fx";

/// One insert as kept.
#[derive(Clone, Debug, PartialEq)]
pub struct InsertDef {
    pub id: String,
    pub kind: String,
    pub on: bool,
    pub params: BTreeMap<String, f64>,
    /// What the effect holds beyond its settings (a learned noise profile), hex.
    pub state: Option<String>,
}

/// The inserts in `props`, in order (none: empty).
pub fn of(props: &Props) -> Vec<InsertDef> {
    list_of(props.get(AUDIO_FX))
}

/// The inserts in a kept list (a bus's "fx" too).
pub fn list_of(v: Option<&Value>) -> Vec<InsertDef> {
    let Some(Value::List(list)) = v else { return Vec::new() };
    list.iter()
        .filter_map(|v| {
            let Value::Map(m) = v else { return None };
            let text = |k: &str| match m.get(k) {
                Some(Value::Text(t)) => Some(t.clone()),
                _ => None,
            };
            let params = match m.get("params") {
                Some(Value::Map(p)) => p
                    .iter()
                    .filter_map(|(k, v)| match v {
                        Value::Float(f) => Some((k.clone(), *f)),
                        Value::Int(i) => Some((k.clone(), *i as f64)),
                        _ => None,
                    })
                    .collect(),
                _ => BTreeMap::new(),
            };
            Some(InsertDef { id: text("id")?, kind: text("kind")?, on: !matches!(m.get("on"), Some(Value::Bool(false))), params, state: text("state") })
        })
        .collect()
}

/// The property value a list leaves (none for an empty list).
pub fn to_value(list: &[InsertDef]) -> Option<Value> {
    (!list.is_empty()).then(|| {
        Value::List(
            list.iter()
                .map(|i| {
                    let mut m = BTreeMap::new();
                    m.insert("id".into(), Value::Text(i.id.clone()));
                    m.insert("kind".into(), Value::Text(i.kind.clone()));
                    m.insert("on".into(), Value::Bool(i.on));
                    m.insert("params".into(), Value::Map(i.params.iter().map(|(k, v)| (k.clone(), Value::Float(*v))).collect()));
                    if let Some(st) = &i.state {
                        m.insert("state".into(), Value::Text(st.clone()));
                    }
                    Value::Map(m)
                })
                .collect(),
        )
    })
}

/// An effect's settings: a built-in effect's, or a plugin's as the catalog has them;
/// None for a kind not on this machine.
pub fn kind_params(kind: &str) -> Option<&'static [audio_dsp::ParamSpec]> {
    if plugins::is_plugin(kind) { plugins::params(kind) } else { audio_dsp::effects::effect_info(kind).map(|e| e.params) }
}

/// Whether an effect is on this machine.
pub fn kind_known(kind: &str) -> bool {
    kind_params(kind).is_some()
}

/// An effect's name (a missing plugin's from its id).
pub fn kind_name(kind: &str) -> String {
    if plugins::is_plugin(kind) {
        plugins::catalogue::name_of(kind)
    } else {
        audio_dsp::effects::effect_info(kind).map_or_else(|| kind.to_string(), |e| e.name.to_string())
    }
}

/// An insert as JSON, with its effect's settings described (GetInserts); `owner_key` is
/// its chain's owner (an item's or track's id, "<sequence>/<bus>"), for a plugin's slot.
pub fn to_json(i: &InsertDef, keys: &timeline::keys::Keys, owner_key: &str) -> Json {
    let plugin = plugins::is_plugin(&i.kind);
    let p = plugin.then(|| plugins::catalogue::info(&i.kind)).flatten();
    let mut v = json!({
        "id": i.id,
        "kind": i.kind,
        "name": kind_name(&i.kind),
        "on": i.on,
        "params": i.params,
        "latency": kind_latency(&i.kind),
        "state": i.state.as_ref().map_or(0, |s| s.len() / 2),
        "keyed": keys.keys().filter_map(|k| k.strip_prefix(&format!("insert.{}.", i.id)).map(str::to_owned)).collect::<Vec<_>>(),
        "format": if plugin { p.as_ref().map_or_else(|| i.kind.split(':').nth(1).unwrap_or("").to_string(), |p| p.format.clone()) } else { "native".to_string() },
    });
    if plugin {
        let slot = format!("{owner_key}/{}", i.id);
        v["vendor"] = json!(p.as_ref().map_or("", |p| p.vendor.as_str()));
        v["missing"] = json!(p.is_none());
        v["gui"] = json!(p.as_ref().is_some_and(|p| p.gui));
        v["stopped"] = json!(plugins::stopped(&slot));
        v["editor"] = json!(plugins::editor_open(&slot));
        // A missing plugin's settings are shown as kept, read-only: described as far as
        // they can be (their keys).
        if let Some(p) = &p {
            v["settings"] = json!(p.params.iter().map(|q| param_json(&plugins::param_spec(q))).collect::<Vec<_>>());
        }
    }
    v
}

/// Every effect there is, with its settings (GetEffectKinds): the built-in ones, then the
/// plugins the catalog has.
pub fn kinds_json() -> Json {
    let mut out: Vec<Json> = audio_dsp::effects::effects()
        .iter()
        .map(|e| {
            let fx = (e.create)(media::time::SAMPLE_RATE as f32, 2);
            json!({
                "kind": e.id,
                "name": e.name,
                "category": format!("{:?}", e.category).to_lowercase(),
                "format": "native",
                "latency": fx.latency(),
                "params": e.params.iter().map(param_json).collect::<Vec<_>>(),
            })
        })
        .collect();
    for p in plugins::catalogue::plugins().iter() {
        out.push(json!({
            "kind": p.kind,
            "name": p.name,
            "vendor": p.vendor,
            "category": p.category,
            "format": p.format,
            "latency": p.latency,
            "gui": p.gui,
            "channels": [p.inputs, p.outputs],
            "params": p.params.iter().map(|q| param_json(&plugins::param_spec(q))).collect::<Vec<_>>(),
        }));
    }
    Json::Array(out)
}

fn param_json(p: &audio_dsp::ParamSpec) -> Json {
    json!({
        "id": p.id, "name": p.name, "min": p.min, "max": p.max, "default": p.default,
        "unit": format!("{:?}", p.unit).to_lowercase(), "log": p.log_scale, "choices": p.choices,
    })
}

/// A new id, not one of `list`'s.
fn new_id(list: &[InsertDef]) -> String {
    (1..).map(|n| format!("fx{n}")).find(|id| list.iter().all(|i| &i.id != id)).expect("an id")
}

/// `params` (JSON: {setting: number}) checked against `kind`'s settings.
fn checked(kind: &str, params: &Json) -> Result<BTreeMap<String, f64>> {
    let specs = kind_params(kind).ok_or_else(|| {
        if plugins::is_plugin(kind) { anyhow!(tx!("{kind} isn't on this machine: ScanPlugins looks for plugins, GetEffectKinds lists them", kind = kind_name(kind))) } else { anyhow!(tx!("no audio effect {kind:?}: GetEffectKinds lists them")) }
    })?;
    let mut out = BTreeMap::new();
    let Some(m) = params.as_object() else {
        ensure!(params.is_null(), tx!("an insert's params are {{setting: number}}"));
        return Ok(out);
    };
    for (k, v) in m {
        let p = specs.iter().find(|p| p.id == k).ok_or_else(|| anyhow!(tx!("{kind} has no setting {k:?}: {settings}", kind = kind_name(kind), settings = specs.iter().map(|p| format!("{} ({})", p.id, p.name)).collect::<Vec<_>>().join(", "))))?;
        let x = v.as_f64().ok_or_else(|| anyhow!(tx!("{kind}'s {k} is a number")))?;
        ensure!(x.is_finite(), tx!("{kind}'s {k} is a finite number"));
        out.insert(k.clone(), x.clamp(p.min as f64, p.max as f64));
    }
    Ok(out)
}

fn parse(json: &str) -> Result<Json> {
    Ok(if json.trim().is_empty() { Json::Null } else { serde_json::from_str(json).map_err(|e| anyhow!(tx!("params_json: {e}")))? })
}

/// AddInsert: `kind` put in at `position` (past the end, or negative: last); the list
/// it leaves and the new one's id.
pub fn add(list: &[InsertDef], kind: &str, position: i64, params_json: &str) -> Result<(Vec<InsertDef>, String)> {
    ensure!(list.len() < audio::graph::MAX_INSERTS, tx!("a chain has at most {most} inserts", most = audio::graph::MAX_INSERTS));
    let params = checked(kind, &parse(params_json)?)?;
    let id = new_id(list);
    let mut out = list.to_vec();
    let at = if position < 0 { out.len() } else { (position as usize).min(out.len()) };
    out.insert(at, InsertDef { id: id.clone(), kind: kind.to_string(), on: true, params, state: None });
    Ok((out, id))
}

fn find(list: &[InsertDef], id: &str) -> Result<usize> {
    list.iter().position(|i| i.id == id).ok_or_else(|| anyhow!(tx!("no insert {id:?} here: {inserts}", inserts = list.iter().map(|i| i.id.as_str()).collect::<Vec<_>>().join(", "))))
}

/// Where an insert is in its chain.
pub fn place(list: &[InsertDef], id: &str) -> Result<usize> {
    find(list, id)
}

/// RemoveInsert.
pub fn remove(list: &[InsertDef], id: &str) -> Result<Vec<InsertDef>> {
    let at = find(list, id)?;
    let mut out = list.to_vec();
    out.remove(at);
    Ok(out)
}

/// MoveInsert: to `position` in the list as it is without it.
pub fn moved(list: &[InsertDef], id: &str, position: i64) -> Result<Vec<InsertDef>> {
    let at = find(list, id)?;
    let mut out = list.to_vec();
    let i = out.remove(at);
    let to = if position < 0 { out.len() } else { (position as usize).min(out.len()) };
    out.insert(to, i);
    Ok(out)
}

/// SetInsert: on or bypassed, and settings changed (those not named kept; `replace` puts
/// every other back to its default).
pub fn set(list: &[InsertDef], id: &str, on: Option<bool>, params_json: &str, replace: bool) -> Result<Vec<InsertDef>> {
    let at = find(list, id)?;
    let mut out = list.to_vec();
    let i = &mut out[at];
    let params = checked(&i.kind, &parse(params_json)?)?;
    if replace {
        i.params = params;
    } else {
        i.params.extend(params);
    }
    if let Some(on) = on {
        i.on = on;
    }
    Ok(out)
}

/// The keys of an insert taken away (its "insert.<id>.*" ones), for RemoveInsert: the
/// owner's `editbrain.keys` without them, None if it had none.
pub fn keys_without(props: &Props, id: &str) -> Option<Option<Value>> {
    let Some(Value::Map(m)) = props.get(timeline::keys::KEYS) else { return None };
    let prefix = format!("insert.{id}.");
    if !m.keys().any(|k| k.starts_with(&prefix)) {
        return None;
    }
    let left: BTreeMap<String, Value> = m.iter().filter(|(k, _)| !k.starts_with(&prefix)).map(|(k, v)| (k.clone(), v.clone())).collect();
    Some((!left.is_empty()).then_some(Value::Map(left)))
}

/// Bytes as hex, and back.
pub fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

pub fn unhex(s: &str) -> Option<Vec<u8>> {
    (s.len() % 2 == 0 && s.is_ascii()).then(|| (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).ok()).collect::<Option<Vec<u8>>>()).flatten()
}

/// An EQ's (or any filter's) response in dB at `points` frequencies spaced evenly on a
/// log scale from 20 Hz to 20 kHz, at an insert's settings (GetEqResponse); None for an
/// effect with no response curve.
pub fn response(i: &InsertDef, points: usize) -> Option<Vec<(f64, f64)>> {
    let mut fx = audio_dsp::effects::create_effect(&i.kind, media::time::SAMPLE_RATE as f32, 2)?;
    for (k, v) in &i.params {
        fx.set_param(k, *v as f32);
    }
    let n = points.clamp(2, 4096);
    (0..n)
        .map(|j| {
            let f = 20.0 * 1000f64.powf(j as f64 / (n - 1) as f64);
            fx.response_db(f).map(|db| (f, db))
        })
        .collect()
}

/// The folder chain presets are kept in: beside the engine's settings.
pub fn presets_dir() -> std::path::PathBuf {
    crate::settings::path().parent().map(|p| p.to_path_buf()).unwrap_or_default().join("audio_chains")
}

/// The presets editbrain ships: (name, inserts as JSON).
fn shipped() -> Vec<(&'static str, Json)> {
    vec![
        ("Dialogue clean-up", json!([
            {"kind": "click_remover", "params": {}},
            {"kind": "dehum", "params": {}},
            {"kind": "denoise", "params": {"reduction": 12.0}},
            {"kind": "parametric_eq", "params": {"b1.on": 1.0, "b1.freq": 80.0}},
        ])),
        ("Hum and hiss", json!([{"kind": "dehum", "params": {}}, {"kind": "denoise", "params": {"reduction": 9.0}}])),
        ("Voice for broadcast", json!([
            {"kind": "parametric_eq", "params": {"b1.on": 1.0, "b1.freq": 90.0}},
            {"kind": "compressor", "params": {}},
            {"kind": "limiter", "params": {}},
        ])),
    ]
}

/// A preset's inserts (as kept: kinds and settings) checked.
fn preset_list(v: &Json) -> Result<Vec<(String, BTreeMap<String, f64>)>> {
    let Some(a) = v.as_array() else { bail!(tx!("a chain preset is a list of {{\"kind\", \"params\"}}")) };
    ensure!(a.len() <= audio::graph::MAX_INSERTS, tx!("a chain has at most {most} inserts", most = audio::graph::MAX_INSERTS));
    a.iter()
        .map(|x| {
            let kind = x.get("kind").and_then(|k| k.as_str()).ok_or_else(|| anyhow!(tx!("each insert of a preset has a kind")))?;
            Ok((kind.to_string(), checked(kind, x.get("params").unwrap_or(&Json::Null))?))
        })
        .collect()
}

/// Every chain preset: those shipped, then the user's (a user's of the same name in
/// place of a shipped one). [{"name", "shipped", "inserts": [{"kind", "params"}]}].
pub fn presets() -> Json {
    let mut out: Vec<Json> = Vec::new();
    let mut theirs: Vec<(String, Json)> = Vec::new();
    if let Ok(rd) = std::fs::read_dir(presets_dir()) {
        for f in rd.flatten() {
            let p = f.path();
            if p.extension().is_some_and(|e| e == "json")
                && let Some(v) = std::fs::read_to_string(&p).ok().and_then(|t| serde_json::from_str::<Json>(&t).ok())
                && let Some(name) = v.get("name").and_then(|n| n.as_str())
                && let Some(list) = v.get("inserts")
                && preset_list(list).is_ok()
            {
                theirs.push((name.to_string(), list.clone()));
            }
        }
    }
    theirs.sort_by(|a, b| a.0.cmp(&b.0));
    for (name, list) in shipped() {
        if !theirs.iter().any(|t| t.0 == name) {
            out.push(json!({ "name": name, "shipped": true, "inserts": list }));
        }
    }
    for (name, list) in theirs {
        out.push(json!({ "name": name, "shipped": false, "inserts": list }));
    }
    Json::Array(out)
}

/// A preset's file name for `name`.
fn preset_file(name: &str) -> std::path::PathBuf {
    presets_dir().join(format!("{}.json", ingest::names::file_stem(name, "preset")))
}

/// SetChainPreset: `list` (kinds and settings) kept as preset `name`, or removed.
pub fn save_preset(name: &str, list: &[InsertDef], remove: bool) -> Result<()> {
    ensure!(!name.trim().is_empty(), tx!("a chain preset needs a name"));
    let path = preset_file(name);
    if remove {
        ensure!(path.exists(), tx!("no chain preset of yours called {name:?} (a shipped one can't be removed)"));
        std::fs::remove_file(&path)?;
        return Ok(());
    }
    std::fs::create_dir_all(presets_dir())?;
    let inserts: Vec<Json> = list.iter().map(|i| json!({ "kind": i.kind, "params": i.params })).collect();
    shared::write_whole(&path, &serde_json::to_vec_pretty(&json!({ "name": name, "inserts": inserts }))?)?;
    Ok(())
}

/// A preset's inserts as a chain to put on (each with an id of its own).
pub fn from_preset(name: &str) -> Result<Vec<InsertDef>> {
    let all = presets();
    let p = all.as_array().into_iter().flatten().find(|p| p["name"] == name).ok_or_else(|| anyhow!(tx!("no chain preset {name:?}")))?;
    let mut out: Vec<InsertDef> = Vec::new();
    for (kind, params) in preset_list(&p["inserts"])? {
        let id = new_id(&out);
        out.push(InsertDef { id, kind, on: true, params, state: None });
    }
    Ok(out)
}

/// A keyframe name of an insert's setting checked: "insert.<id>.<setting>".
pub fn key_name_ok(name: &str) -> bool {
    // A setting's own name may have dots in it (an EQ's "b3.gain").
    let parts: Vec<&str> = name.splitn(3, '.').collect();
    parts.len() == 3 && parts[0] == "insert" && !parts[1].is_empty() && !parts[2].is_empty()
}

/// The chain `props`' inserts make for `channels` channels, its keyed settings read at
/// the flicks `time` gives for a timeline sample; None with none on. An insert that can't
/// be made is said in `problems` and left out.
pub fn chain(owner: u64, props: &Props, channels: usize, time: Arc<dyn Fn(i64) -> i64 + Send + Sync>, problems: &mut Vec<(u64, String)>) -> Option<audio::graph::Chain> {
    chain_of(owner, &owner.to_string(), &of(props), &timeline::keys::of(props), channels, time, problems)
}

/// Every chain's tap built, by its owner's key (an item's or track's id; "<sequence>/<bus
/// id>" for a bus's): weakly, so those of a render or an old build go with them.
static TAPS: std::sync::Mutex<Vec<(String, std::sync::Weak<audio::graph::Tap>)>> = std::sync::Mutex::new(Vec::new());

fn tap_register(key: &str, tap: &Arc<audio::graph::Tap>) {
    let mut t = TAPS.lock().unwrap_or_else(|e| e.into_inner());
    t.retain(|(_, w)| w.strong_count() > 0);
    t.push((key.to_string(), Arc::downgrade(tap)));
}

/// The spectrum (dB, 256 log-spaced points from 20 Hz to 20 kHz, 4096-point Hann FFT) of
/// what an owner's chain took in and gave out around timeline sample `at` (GetSpectrum):
/// from the tap with sound read there, None when none was.
pub fn spectrum(key: &str, at: i64) -> Option<(Vec<f64>, Vec<f64>, Vec<f64>)> {
    const N: usize = 4096;
    let taps: Vec<Arc<audio::graph::Tap>> = TAPS.lock().unwrap_or_else(|e| e.into_inner()).iter().filter(|(k, _)| k == key).filter_map(|(_, w)| w.upgrade()).collect();
    let from = at - N as i64 / 2;
    let (inp, out) = taps.iter().find_map(|t| Some((t.window(from, N, false)?, t.window(from, N, true)?)))?;
    let fft = audio_dsp::fft::Fft::new(N);
    let spec = |v: &[f32]| -> Vec<f32> {
        let mut re: Vec<f32> = v.iter().enumerate().map(|(i, x)| x * (0.5 - 0.5 * (std::f32::consts::TAU * i as f32 / N as f32).cos())).collect();
        let mut im = vec![0.0f32; N];
        fft.forward(&mut re, &mut im);
        (0..=N / 2).map(|k| (re[k] * re[k] + im[k] * im[k]).sqrt() * 4.0 / N as f32).collect()
    };
    let (si, so) = (spec(&inp), spec(&out));
    let sr = media::time::SAMPLE_RATE as f64;
    let freqs: Vec<f64> = (0..256).map(|j| 20.0 * 1000f64.powf(j as f64 / 255.0)).collect();
    let at_f = |s: &[f32], f: f64| -> f64 {
        let k = ((f / sr * N as f64).round() as usize).min(N / 2);
        let lo = k.saturating_sub(1);
        let peak = s[lo..=(k + 1).min(N / 2)].iter().cloned().fold(0.0f32, f32::max);
        20.0 * (peak.max(1e-9) as f64).log10()
    };
    Some((freqs.clone(), freqs.iter().map(|f| at_f(&si, *f)).collect(), freqs.iter().map(|f| at_f(&so, *f)).collect()))
}

/// `chain` for a list and the keys its settings follow (a bus's: none yet).
pub fn chain_of(owner: u64, owner_key: &str, list: &[InsertDef], keys: &timeline::keys::Keys, channels: usize, time: Arc<dyn Fn(i64) -> i64 + Send + Sync>, problems: &mut Vec<(u64, String)>) -> Option<audio::graph::Chain> {
    if !list.iter().any(|i| i.on) {
        return None;
    }
    let mut inserts = Vec::new();
    for i in list.iter().filter(|i| i.on) {
        if !kind_known(&i.kind) {
            problems.push((owner, if plugins::is_plugin(&i.kind) { format!("{} isn't on this machine: left out", kind_name(&i.kind)) } else { format!("no audio effect {:?} on this machine: left out", i.kind) }));
            continue;
        }
        let keyed = keys
            .iter()
            .filter_map(|(name, curve)| {
                let setting = name.strip_prefix(&format!("insert.{}.", i.id))?;
                let (curve, time) = (curve.clone(), time.clone());
                let at: audio::graph::ParamAt = Arc::new(move |n| curve.value_at(time(n)).map_or(0.0, |v| v[0] as f32));
                Some((setting.to_string(), at))
            })
            .collect();
        inserts.push(audio::graph::Insert { kind: i.kind.clone(), on: true, params: i.params.iter().map(|(k, v)| (k.clone(), *v as f32)).collect(), keyed, state: i.state.as_deref().and_then(unhex), slot: format!("{owner_key}/{}", i.id) });
    }
    match audio::graph::Chain::new(inserts, channels) {
        Ok(c) => {
            problems.extend(c.left_out().iter().map(|w| (owner, w.clone())));
            (!c.is_empty()).then(|| {
                tap_register(owner_key, &c.tap);
                c
            })
        }
        Err(e) => {
            problems.push((owner, format!("its inserts: {e:#}")));
            None
        }
    }
}

/// The latency of `props`' inserts (those on), samples.
pub fn latency(props: &Props) -> usize {
    of(props).iter().filter(|i| i.on).map(|i| kind_latency(&i.kind)).sum()
}

/// An effect's latency, samples (0 for one not there; a plugin's as its scan found it).
pub fn kind_latency(kind: &str) -> usize {
    if plugins::is_plugin(kind) {
        return plugins::catalogue::info(kind).map_or(0, |p| p.latency);
    }
    audio_dsp::effects::create_effect(kind, media::time::SAMPLE_RATE as f32, 2).map_or(0, |f| f.latency())
}

/// What a target is to the insert commands: an item (its clip's inserts, on a sound
/// track) or a sound track.
pub fn check_target(p: &timeline::Project, target: u64) -> Result<()> {
    if let Ok(t) = p.track(target) {
        ensure!(t.kind == timeline::TrackKind::Audio, tx!("track {target} is a picture track: inserts are on sound tracks and sound items"));
        return Ok(());
    }
    let Ok((t, _)) = p.item(target) else { bail!(tx!("{target} is not a sound track or a sound item")) };
    ensure!(t.kind == timeline::TrackKind::Audio, tx!("item {target} is on a picture track: inserts are on sound tracks and sound items"));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_list_is_added_to_moved_set_and_taken_from_by_id() {
        let (l, a) = add(&[], "parametric_eq", -1, "").unwrap();
        let (l, b) = add(&l, "denoise", 0, r#"{"reduction": 99}"#).unwrap();
        assert_eq!((a.as_str(), b.as_str()), ("fx1", "fx2"));
        assert_eq!(l.iter().map(|i| i.kind.as_str()).collect::<Vec<_>>(), ["denoise", "parametric_eq"]);
        assert_eq!(l[0].params["reduction"], 40.0, "clamped to its range");
        let l = moved(&l, "fx2", 5).unwrap();
        assert_eq!(l[1].id, "fx2");
        let l = set(&l, "fx2", Some(false), r#"{"threshold": 3}"#, false).unwrap();
        assert!(!l[1].on && l[1].params.len() == 2);
        let mut props = Props::new();
        props.insert(AUDIO_FX.into(), to_value(&l).unwrap());
        assert_eq!(of(&props), l, "kept and read back");
        let l = remove(&l, "fx1").unwrap();
        assert_eq!(l.len(), 1);
        assert!(add(&l, "nope", -1, "").is_err());
        assert!(set(&l, "fx2", None, r#"{"nope": 1}"#, false).is_err());
        assert!(key_name_ok("insert.fx2.threshold") && key_name_ok("insert.fx1.b3.gain") && !key_name_ok("insert.fx2") && !key_name_ok("fx.a.b"));
    }
}
