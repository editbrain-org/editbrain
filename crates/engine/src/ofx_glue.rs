//! An item's OpenFX effects (docs/ofx.md): kept in its `OFX` property, a list of
//! {"plugin" (the plugin's own identifier), "values" ({setting: value}, those off their
//! defaults) and "off"}, applied in order to the item's finished picture (after its
//! correction, effects, mask and Transform, before it lands on what is below).
//!
//! A plugin works on the processor, in a process of its own, far slower than a frame
//! takes to play: its effect is in every render (an item render, a timeline render, an
//! export, a picture file), and playback shows it from the item's render once that is
//! made. Layers carry the effects as a number (`LayerSpec::after`), which `chain` turns
//! back into what they are.

use text::tx;
use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

use anyhow::{Result, anyhow, bail};
use serde_json::{Map, Value as Json, json};
use timeline::{Props, Value};

/// The item property the effects are kept in.
pub const OFX: &str = "editbrain.ofx";

/// One effect as kept: its plugin, the settings set, and whether it is switched off.
#[derive(Clone, Debug, PartialEq)]
pub struct Effect {
    pub plugin: String,
    pub values: Map<String, Json>,
    pub off: bool,
}

/// An item's effects as kept (those that cannot be read left out).
pub fn effects_of(props: &Props) -> Vec<Effect> {
    let Some(Value::List(list)) = props.get(OFX) else { return Vec::new() };
    list.iter()
        .filter_map(|v| serde_json::to_value(v).ok())
        .filter_map(|j| {
            Some(Effect { plugin: j["plugin"].as_str()?.to_string(), values: j["values"].as_object().cloned().unwrap_or_default(), off: j["off"].as_bool().unwrap_or(false) })
        })
        .collect()
}

/// The property's value for `effects` (None: none, the property removed).
pub fn to_value(effects: &[Effect]) -> Option<Value> {
    if effects.is_empty() {
        return None;
    }
    let list: Vec<Json> = effects.iter().map(|e| json!({"plugin": e.plugin, "values": e.values, "off": e.off})).collect();
    serde_json::from_value(Json::Array(list)).ok()
}

/// The effects that are on, as a layer carries them: what each is (its plugin and that
/// plugin's version here, so a new version is a new render) and its settings.
#[derive(Debug)]
pub struct Chain {
    pub effects: Vec<Effect>,
    pub text: String,
}

#[derive(Default)]
struct Registry {
    by_text: HashMap<String, u32>,
    chains: HashMap<u32, Arc<Chain>>,
}

fn registry() -> &'static Mutex<Registry> {
    static R: OnceLock<Mutex<Registry>> = OnceLock::new();
    R.get_or_init(Default::default)
}

/// The number a layer carries for an item's effects (0: none on).
pub fn of(props: &Props) -> u32 {
    let on: Vec<Effect> = effects_of(props).into_iter().filter(|e| !e.off).collect();
    if on.is_empty() {
        return 0;
    }
    let text = Json::Array(on.iter().map(|e| json!({"plugin": e.plugin, "version": ofx::catalogue::info(&e.plugin).map(|i| i.version), "values": e.values})).collect()).to_string();
    let mut r = registry().lock().unwrap();
    if let Some(id) = r.by_text.get(&text) {
        return *id;
    }
    let id = r.chains.len() as u32 + 1;
    r.by_text.insert(text.clone(), id);
    r.chains.insert(id, Arc::new(Chain { effects: on, text }));
    id
}

pub fn chain(id: u32) -> Option<Arc<Chain>> {
    registry().lock().unwrap().chains.get(&id).cloned()
}

/// What a layer's effects are, for a render's name ("" for none).
pub fn text(id: u32) -> String {
    chain(id).map(|c| c.text.clone()).unwrap_or_default()
}

/// A chain's plugins running, each in its host, for pictures of one size.
pub struct Runner {
    sessions: Vec<(ofx::Session, Map<String, Json>, String)>,
}

impl Runner {
    /// Start the plugins of layer number `id` for pictures of `size` at `rate` frames a
    /// second, of an item `frames` long.
    pub fn start(id: u32, size: (u32, u32), rate: f64, frames: f64) -> Result<Runner> {
        let chain = chain(id).ok_or_else(|| anyhow!(tx!("no OpenFX effects {id}")))?;
        let mut sessions = Vec::new();
        for e in &chain.effects {
            let info = ofx::catalogue::usable(&e.plugin)?;
            anyhow::ensure!(!info.generator, tx!("{label} makes a picture of its own: it is not an effect on a clip", label = info.label));
            // Every setting said, the plugin's defaults under the item's own.
            let mut values = info.defaults();
            for (k, v) in &e.values {
                values.insert(k.clone(), v.clone());
            }
            let s = ofx::Session::start(std::path::Path::new(&info.path), &info.id, size.0 as usize, size.1 as usize, rate, frames).map_err(|err| anyhow!("{}: {err:#}", info.label))?;
            sessions.push((s, values, info.label.clone()));
        }
        Ok(Runner { sessions })
    }

    /// The picture `px` (RGBA float, premultiplied, rows from the top) at `time` (frames
    /// from the clip's start) through each plugin in turn. `under` is what lies under the
    /// clip, the same way: the second picture of each plugin that takes one.
    pub fn run(&mut self, time: f64, mut px: Vec<f32>, under: Option<&[f32]>) -> Result<Vec<f32>> {
        for (s, values, label) in &mut self.sessions {
            px = s.render(time, values, Some(&px), under).map_err(|e| anyhow!(tx!("OpenFX effect {label}: {e:#}")))?;
        }
        Ok(px)
    }

    /// Whether one of its plugins takes a second picture.
    pub fn second(&self) -> bool {
        self.sessions.iter().any(|(s, _, _)| s.second())
    }
}

/// Whether layer number `id`'s effects take a second picture (what lies under the clip):
/// such a clip's picture is not its own alone, so it is made only where the whole picture
/// is (a timeline render, an export, a picture file), never as an item render.
pub fn takes_under(id: u32) -> bool {
    id != 0 && chain(id).is_some_and(|c| c.effects.iter().any(|e| ofx::catalogue::info(&e.plugin).is_some_and(|i| !i.second.is_empty())))
}

/// `effects` as SetOfx gave them, checked against the plugins on this machine: each a
/// plugin that can be used as an effect, its settings ones it has, of the right shape.
pub fn checked(list: &Json) -> Result<Vec<Effect>> {
    let Some(list) = list.as_array() else { bail!(tx!("effects is a list of {{\"plugin\", \"values\", \"off\"}}")) };
    let mut out = Vec::new();
    for j in list {
        let Some(o) = j.as_object() else { bail!(tx!("an effect is {{\"plugin\", \"values\", \"off\"}}")) };
        for k in o.keys() {
            anyhow::ensure!(matches!(k.as_str(), "plugin" | "values" | "off"), tx!("an effect has plugin, values and off, not {k:?}"));
        }
        let id = j["plugin"].as_str().ok_or_else(|| anyhow!(tx!("an effect names its plugin")))?;
        let info = ofx::catalogue::usable(id)?;
        anyhow::ensure!(!info.generator, tx!("{label} makes a picture of its own: it is not an effect on a clip", label = info.label));
        let values = match &j["values"] {
            Json::Null => Map::new(),
            Json::Object(m) => m.clone(),
            _ => bail!(tx!("an effect's values are {{setting: value}}")),
        };
        for (name, v) in &values {
            let p = info.params.iter().find(|p| p["name"] == name.as_str()).ok_or_else(|| anyhow!(tx!("{label} has no setting {name:?}", label = info.label)))?;
            let count = p["count"].as_u64().unwrap_or(0) as usize;
            let kind = p["kind"].as_str().unwrap_or("");
            let fits = match kind {
                "string" | "custom" => v.is_string(),
                "boolean" => v.is_boolean() || v.is_number(),
                "group" | "page" | "pushbutton" | "parametric" => false,
                _ if count == 1 => v.is_number(),
                _ => v.as_array().is_some_and(|a| a.len() == count && a.iter().all(Json::is_number)),
            };
            anyhow::ensure!(fits, match (kind, count) { ("string" | "custom", _) => tx!("{label}'s {name} is text, not {v}", label = info.label), ("boolean", _) => tx!("{label}'s {name} is true or false, not {v}", label = info.label), (_, 0) => tx!("{label}'s {name} is not a value, not {v}", label = info.label), (_, 1) => tx!("{label}'s {name} is a number, not {v}", label = info.label), (_, n) => tx!("{label}'s {name} is {n} numbers, not {v}", label = info.label) });
            if kind == "choice" {
                let n = p["choices"].as_array().map_or(0, |c| c.len()) as f64;
                anyhow::ensure!(v.as_f64().is_some_and(|x| x >= 0.0 && x < n.max(1.0) && x.fract() == 0.0), tx!("{label}'s {name} is one of its {n} choices, counted from 0", label = info.label));
            }
        }
        let off = match &j["off"] {
            Json::Null => false,
            Json::Bool(b) => *b,
            _ => bail!(tx!("an effect's off is true or false")),
        };
        out.push(Effect { plugin: id.to_string(), values, off });
    }
    Ok(out)
}

/// An item's effects as GetOfx says them: each with its plugin's label, every setting's
/// value (its own, else the plugin's default), the input that takes a second picture
/// ("" for none) and, if the plugin cannot be used here, the problem.
pub fn described(props: &Props) -> Json {
    Json::Array(
        effects_of(props)
            .iter()
            .map(|e| match ofx::catalogue::info(&e.plugin) {
                Some(info) => {
                    let mut values = info.defaults();
                    for (k, v) in &e.values {
                        values.insert(k.clone(), v.clone());
                    }
                    json!({"plugin": e.plugin, "label": info.label, "values": values, "set": e.values, "off": e.off, "problem": if info.usable { Json::Null } else { json!(info.why) }, "second": info.second})
                }
                None => json!({"plugin": e.plugin, "label": e.plugin, "values": e.values, "set": e.values, "off": e.off, "problem": "this plugin is not on this machine"}),
            })
            .collect(),
    )
}

static SCANNING: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
static CHANGED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
static LAST: Mutex<Option<Json>> = Mutex::new(None);

/// The catalog read, from beside the engine's settings; the host beside the engine.
pub fn init() {
    let dir = crate::settings::path().parent().map(|p| p.to_path_buf()).unwrap_or_default();
    ofx::catalogue::init(&dir);
}

/// A scan started in the background (every file again with `all`, else only new and
/// changed ones); false when one is running already.
pub fn start_scan(all: bool) -> bool {
    use std::sync::atomic::Ordering;
    if SCANNING.swap(true, Ordering::SeqCst) {
        return false;
    }
    std::thread::Builder::new()
        .name("ofx scan".into())
        .spawn(move || {
            let before: Vec<(String, (u32, u32), bool)> = ofx::catalogue::plugins().iter().map(|p| (p.id.clone(), p.version, p.usable)).collect();
            let got = ofx::catalogue::scan(all);
            let after: Vec<(String, (u32, u32), bool)> = ofx::catalogue::plugins().iter().map(|p| (p.id.clone(), p.version, p.usable)).collect();
            if before != after {
                CHANGED.store(true, Ordering::SeqCst);
            }
            eprintln!("OpenFX plugins: scanned: {got}");
            *LAST.lock().unwrap_or_else(|e| e.into_inner()) = Some(got);
            SCANNING.store(false, Ordering::SeqCst);
        })
        .is_ok()
}

/// Whether a scan changed the plugins there are since last asked (what plays is built
/// again then: a plugin's version is part of what an effect is).
pub fn take_changed() -> bool {
    CHANGED.swap(false, std::sync::atomic::Ordering::SeqCst)
}

/// GetOfx with no item; `brief`, each plugin without its settings.
pub fn get_plugins(brief: bool) -> Json {
    json!({
        "plugins": ofx::catalogue::plugins().iter().map(|p| if brief { p.brief_json() } else { p.to_json() }).collect::<Vec<_>>(),
        "failed": ofx::catalogue::failed(),
        "folders": ofx::catalogue::folders().into_iter().map(|(d, own)| json!({"folder": d, "standard": !own})).collect::<Vec<_>>(),
        "scanned": ofx::catalogue::scanned(),
        "scanning": SCANNING.load(std::sync::atomic::Ordering::SeqCst),
        "last": LAST.lock().unwrap_or_else(|e| e.into_inner()).clone(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn effects_are_kept_and_numbered_by_what_they_are() {
        let a = Effect { plugin: "com.example.blur".into(), values: serde_json::from_value(json!({"size": 4.0})).unwrap(), off: false };
        let b = Effect { plugin: "com.example.glow".into(), values: Map::new(), off: true };
        let mut props = Props::new();
        assert_eq!(of(&props), 0, "none");
        props.insert(OFX.into(), to_value(&[a.clone(), b.clone()]).unwrap());
        assert_eq!(effects_of(&props), vec![a.clone(), b.clone()], "read back as kept");
        let id = of(&props);
        assert!(id != 0 && of(&props) == id, "the same effects, the same number");
        assert_eq!(chain(id).unwrap().effects, vec![a.clone()], "the one switched off is not in it");
        assert!(text(id).contains("com.example.blur") && !text(id).contains("glow"));
        let mut other = Props::new();
        other.insert(OFX.into(), to_value(&[Effect { values: serde_json::from_value(json!({"size": 5.0})).unwrap(), ..a.clone() }]).unwrap());
        assert_ne!(of(&other), id, "another setting, another number");
        let mut off = Props::new();
        off.insert(OFX.into(), to_value(&[b]).unwrap());
        assert_eq!(of(&off), 0, "all switched off: none");
        assert!(to_value(&[]).is_none());
    }
}
