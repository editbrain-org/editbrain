//! A sequence's buses (docs/compositing-audio-spec.md, the audio effects architecture):
//! up to 15 submix buses and the master, each with a layout (mono, stereo, 5.1, 7.1), a
//! fader, mute, solo (submixes) and an insert chain. Every sound track feeds one bus
//! (`editbrain.bus` on the track, the master when none); buses feed the master; the
//! master feeds the output (stereo for now: a 5.1 master is folded down to it).
//!
//! Kept on the sequence: `editbrain.buses` (a list of {id, name, layout, gain, mute, solo,
//! fx}) and `editbrain.master` ({layout, gain, fx}); fx lists as inserts.rs keeps them.
//! While a sequence has neither (and no track is routed), it plays as it always did: its
//! tracks' lanes straight to the mixer.

use text::tx;
use std::collections::BTreeMap;

use anyhow::{Result, anyhow, bail, ensure};
use audio::graph::Layout;
use serde_json::{Value as Json, json};
use timeline::{Props, Value};

use crate::inserts::{self, InsertDef};

pub const BUSES: &str = "editbrain.buses";
pub const MASTER: &str = "editbrain.master";
/// A sound track's bus (its id; none: the master).
pub const ROUTE: &str = "editbrain.bus";
/// The most submix buses.
pub const MAX_BUSES: usize = 15;
/// The master's name where a bus is named.
pub const MASTER_ID: &str = "master";

/// A bus as kept.
#[derive(Clone, Debug, PartialEq)]
pub struct BusDef {
    pub id: String,
    pub name: String,
    pub layout: Layout,
    pub gain: f64,
    pub mute: bool,
    pub solo: bool,
    pub fx: Vec<InsertDef>,
}

impl BusDef {
    fn master() -> BusDef {
        BusDef { id: MASTER_ID.into(), name: "Master".into(), layout: Layout::Stereo, gain: 1.0, mute: false, solo: false, fx: Vec::new() }
    }
}

fn bus_of(v: &Value, master: bool) -> Option<BusDef> {
    let Value::Map(m) = v else { return None };
    let text = |k: &str| match m.get(k) {
        Some(Value::Text(t)) => Some(t.clone()),
        _ => None,
    };
    let num = |k: &str, d: f64| match m.get(k) {
        Some(Value::Float(f)) => *f,
        Some(Value::Int(i)) => *i as f64,
        _ => d,
    };
    let flag = |k: &str| matches!(m.get(k), Some(Value::Bool(true)));
    Some(BusDef {
        id: if master { MASTER_ID.into() } else { text("id")? },
        name: if master { "Master".into() } else { text("name").unwrap_or_default() },
        layout: text("layout").and_then(|l| Layout::parse(&l)).unwrap_or_default(),
        gain: num("gain", 1.0),
        mute: flag("mute"),
        solo: flag("solo"),
        fx: inserts::list_of(m.get("fx")),
    })
}

fn bus_value(b: &BusDef, master: bool) -> Value {
    let mut m = BTreeMap::new();
    if !master {
        m.insert("id".into(), Value::Text(b.id.clone()));
        m.insert("name".into(), Value::Text(b.name.clone()));
        m.insert("mute".into(), Value::Bool(b.mute));
        m.insert("solo".into(), Value::Bool(b.solo));
    }
    m.insert("layout".into(), Value::Text(b.layout.name().into()));
    m.insert("gain".into(), Value::Float(b.gain));
    if let Some(fx) = inserts::to_value(&b.fx) {
        m.insert("fx".into(), fx);
    }
    Value::Map(m)
}

/// A sequence's master and submix buses as kept.
pub fn of(props: &Props) -> (BusDef, Vec<BusDef>) {
    let master = props.get(MASTER).and_then(|v| bus_of(v, true)).unwrap_or_else(BusDef::master);
    let buses = match props.get(BUSES) {
        Some(Value::List(l)) => l.iter().filter_map(|v| bus_of(v, false)).collect(),
        _ => Vec::new(),
    };
    (master, buses)
}

/// The props a master and buses leave: (master, buses), None where they are as new.
pub fn values(master: &BusDef, buses: &[BusDef]) -> (Option<Value>, Option<Value>) {
    let m = (master != &BusDef::master()).then(|| bus_value(master, true));
    let b = (!buses.is_empty()).then(|| Value::List(buses.iter().map(|b| bus_value(b, false)).collect()));
    (m, b)
}

/// The output's layout on this machine (the preference `OUTPUT`): what the mix is made
/// in for the device, 0 stereo, 1 5.1, 2 7.1. And why it is not what was asked for.
static OUTPUT_NOW: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);
static OUTPUT_PROBLEM: std::sync::Mutex<String> = std::sync::Mutex::new(String::new());

/// The preference: "stereo" (or unset), "5.1" or "7.1". It is this machine's: what is
/// plugged into it. A sequence's own mix is its master bus's layout, folded down or
/// spread out to this.
pub const OUTPUT: &str = "audio.output";

/// The output asked for (`name`, the preference's value; empty: stereo), where the
/// device takes that many channels; else stereo, and why is kept. Refused: a name that
/// is not a layout with at least two channels.
pub fn set_output(name: &str) -> Result<()> {
    let want = if name.is_empty() { Layout::Stereo } else { Layout::parse(name).filter(|l| l.channels() >= 2).ok_or_else(|| anyhow!(tx!("{OUTPUT} is stereo, 5.1 or 7.1, not {name:?}")))? };
    let has = audio::engine::device_channels() as usize;
    let (now, problem) = if want.channels() <= has.max(2) { (want, String::new()) } else { (Layout::Stereo, format!("the sound device takes {has} channels: {} needs {}; playing in stereo", want.name(), want.channels())) };
    OUTPUT_NOW.store(match now { Layout::Surround51 => 1, Layout::Surround71 => 2, _ => 0 }, std::sync::atomic::Ordering::SeqCst);
    *OUTPUT_PROBLEM.lock().unwrap() = problem;
    Ok(())
}

pub fn output() -> Layout {
    match OUTPUT_NOW.load(std::sync::atomic::Ordering::SeqCst) {
        1 => Layout::Surround51,
        2 => Layout::Surround71,
        _ => Layout::Stereo,
    }
}

pub fn output_problem() -> String {
    OUTPUT_PROBLEM.lock().unwrap().clone()
}

/// A track's surround panner past its pan: how far back, how much from the center
/// speaker, how much to the LFE (each 0 to 1, 0 unless set).
pub const DEPTH: &str = "editbrain.pan_depth";
pub const CENTER: &str = "editbrain.pan_center";
pub const LFE: &str = "editbrain.lfe";

/// Where a track's sound sits, `pan` as its lane has it (its own and its item's).
pub fn place_of(track: Option<&timeline::Track>, pan: f32) -> audio::graph::Place {
    let n = |key: &str| match track.and_then(|t| t.props.get(key)) {
        Some(Value::Float(v)) => (*v as f32).clamp(0.0, 1.0),
        Some(Value::Int(v)) => (*v as f32).clamp(0.0, 1.0),
        _ => 0.0,
    };
    audio::graph::Place { pan, depth: n(DEPTH), center: n(CENTER), lfe: n(LFE) }
}

/// The keyframe names of a track's place in a surround mix beside "pan": how far back,
/// how much from the center speaker, how much to the LFE (each 0 to 1), in the
/// sequence's time as a track's keys are.
pub const PLACE_KEYS: [(&str, &str); 3] = [("pan_depth", DEPTH), ("pan_center", CENTER), ("lfe", LFE)];

/// The layout of the bus a track feeds.
pub fn layout_fed(track: &timeline::Track, master: &BusDef, buses: &[BusDef]) -> Layout {
    match route_of(track, buses) {
        0 => master.layout,
        i => buses[i - 1].layout,
    }
}

/// A lane's gains into a surround bus of `layout` at a timeline sample, for a track
/// with keyframes on its place: each setting from its keys at that time, else as it
/// is set. `pan` is the lane's own; with `follows` it takes the track's pan keys in its
/// place (a piece with a pan or a channel role of its own keeps it). None: nothing of
/// its place moves, or the bus is not surround.
pub fn moving_place(track: &timeline::Track, pan: f32, follows: bool, layout: Layout, gain: f32) -> Option<audio::graph::GainsAt> {
    if !matches!(layout, Layout::Surround51 | Layout::Surround71) {
        return None;
    }
    let keys = timeline::keys::of(&track.props);
    let pan_keys = keys.get("pan").filter(|_| follows).cloned();
    let [depth, center, lfe] = PLACE_KEYS.map(|(k, _)| keys.get(k).cloned());
    if pan_keys.is_none() && depth.is_none() && center.is_none() && lfe.is_none() {
        return None;
    }
    let still = place_of(Some(track), pan);
    Some(std::sync::Arc::new(move |n: i64| {
        let t = n * timeline::time::FLICKS_PER_SAMPLE;
        let at = |c: &Option<timeline::keys::Curve>, was: f32, lo: f32| c.as_ref().and_then(|c| c.value_at(t)).map_or(was, |v| (v[0] as f32).clamp(lo, 1.0));
        let place = audio::graph::Place { pan: at(&pan_keys, still.pan, -1.0), depth: at(&depth, still.depth, 0.0), center: at(&center, still.center, 0.0), lfe: at(&lfe, still.lfe, 0.0) };
        layout.place_at(place).map(|g| g * gain)
    }))
}

/// Whether a sequence plays through the graph: it has buses, a master that isn't plain,
/// or a track routed.
pub fn used(seq: &timeline::Sequence) -> bool {
    let (master, buses) = of(&seq.props);
    !buses.is_empty() || master != BusDef::master() || seq.tracks.iter().any(|t| t.props.contains_key(ROUTE))
}

/// The bus a track feeds: its index in [master, buses...] (0 the master, also for a bus
/// no longer there).
pub fn route_of(track: &timeline::Track, buses: &[BusDef]) -> usize {
    match track.props.get(ROUTE) {
        Some(Value::Text(id)) => buses.iter().position(|b| &b.id == id).map_or(0, |i| i + 1),
        _ => 0,
    }
}

/// AddBus: a new submix bus, its id.
pub fn add(buses: &[BusDef], name: &str, layout: &str) -> Result<(Vec<BusDef>, String)> {
    ensure!(buses.len() < MAX_BUSES, tx!("a sequence has at most {MAX_BUSES} buses besides the master"));
    let layout = if layout.is_empty() { Layout::Stereo } else { Layout::parse(layout).ok_or_else(|| anyhow!(tx!("no layout {layout:?}: mono, stereo, 5.1 or 7.1")))? };
    let id = (1..).map(|n| format!("bus{n}")).find(|id| buses.iter().all(|b| &b.id != id)).expect("an id");
    let name = if name.is_empty() { format!("Bus {}", buses.len() + 1) } else { name.to_string() };
    let mut out = buses.to_vec();
    out.push(BusDef { id: id.clone(), name, layout, gain: 1.0, mute: false, solo: false, fx: Vec::new() });
    Ok((out, id))
}

/// Which bus `id` is: None for the master, else its index; refused for one not there.
pub fn find(buses: &[BusDef], id: &str) -> Result<Option<usize>> {
    if id.is_empty() || id == MASTER_ID {
        return Ok(None);
    }
    buses.iter().position(|b| b.id == id).map(Some).ok_or_else(|| anyhow!(tx!("no bus {id:?}: {buses}", buses = std::iter::once(MASTER_ID).chain(buses.iter().map(|b| b.id.as_str())).collect::<Vec<_>>().join(", "))))
}

/// What GetBuses says.
pub fn to_json(seq: &timeline::Sequence) -> Json {
    let (master, buses) = of(&seq.props);
    let row = |b: &BusDef, master: bool| {
        let tracks: Vec<u64> = seq.tracks.iter().filter(|t| t.kind == timeline::TrackKind::Audio && route_of(t, &buses) == if master { 0 } else { buses.iter().position(|x| x.id == b.id).map_or(usize::MAX, |i| i + 1) }).map(|t| t.id).collect();
        json!({
            "id": b.id, "name": b.name, "layout": b.layout.name(), "channels": b.layout.channels(), "gain": b.gain, "mute": b.mute, "solo": b.solo,
            "inserts": b.fx.iter().map(|i| inserts::to_json(i, &Default::default(), &format!("{}/{}", seq.id, b.id))).collect::<Vec<_>>(),
            "latency": b.fx.iter().filter(|i| i.on).map(|i| inserts::kind_latency(&i.kind)).sum::<usize>(),
            "tracks": tracks,
        })
    };
    json!({ "sequence": seq.id, "master": row(&master, true), "buses": buses.iter().map(|b| row(b, false)).collect::<Vec<_>>(), "output": "stereo" })
}

/// The bus of a SetBus checked and changed.
pub struct BusChange<'a> {
    pub name: &'a str,
    pub layout: &'a str,
    pub gain: Option<f64>,
    pub mute: Option<bool>,
    pub solo: Option<bool>,
}

pub fn change(b: &mut BusDef, master: bool, c: &BusChange) -> Result<()> {
    if !c.name.is_empty() {
        ensure!(!master, tx!("the master's name is Master"));
        b.name = c.name.to_string();
    }
    if !c.layout.is_empty() {
        b.layout = Layout::parse(c.layout).ok_or_else(|| anyhow!(tx!("no layout {layout:?}: mono, stereo, 5.1 or 7.1", layout = c.layout)))?;
    }
    if let Some(g) = c.gain {
        ensure!(g.is_finite() && (0.0..=16.0).contains(&g), tx!("a fader's gain runs from 0 to 16 (+24 dB)"));
        b.gain = g;
    }
    if let Some(m) = c.mute {
        ensure!(!master || !m, tx!("the master isn't muted: mute the buses or tracks"));
        b.mute = m;
    }
    if let Some(s) = c.solo {
        if master && s {
            bail!(tx!("the master isn't soloed: solo a bus"));
        }
        b.solo = s;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buses_are_added_kept_and_read_back() {
        let (buses, id) = add(&[], "Dialogue", "5.1").unwrap();
        let (buses, id2) = add(&buses, "", "").unwrap();
        assert_eq!((id.as_str(), id2.as_str()), ("bus1", "bus2"));
        assert_eq!(buses[1].name, "Bus 2");
        let mut master = BusDef::master();
        change(&mut master, true, &BusChange { name: "", layout: "", gain: Some(0.5), mute: None, solo: None }).unwrap();
        assert!(change(&mut master, true, &BusChange { name: "", layout: "", gain: None, mute: Some(true), solo: None }).is_err());
        let (m, b) = values(&master, &buses);
        let mut props = Props::new();
        props.insert(MASTER.into(), m.unwrap());
        props.insert(BUSES.into(), b.unwrap());
        let (m2, b2) = of(&props);
        assert_eq!((m2, b2), (master, buses.clone()));
        assert_eq!(find(&buses, "master").unwrap(), None);
        assert_eq!(find(&buses, "bus2").unwrap(), Some(1));
        assert!(find(&buses, "bus9").is_err());
        assert!(add(&buses, "", "quad").is_err());
    }
}
