//! The audio insert and bus commands and queries (docs/compositing-audio-spec.md):
//! AddInsert, RemoveInsert, MoveInsert, SetInsert, AddBus, RemoveBus, SetBus, SetRoute,
//! SetFader, SetPanner; GetInserts, GetEffectKinds, GetLatency, GetBuses. What they change
//! is worked out in inserts.rs and buses.rs; here each is made as one undo step, and what
//! plays follows as for any edit (the transport starts the sound again from the playhead).
//!
//! A child module of the controller, so it reaches its insides.

use text::{tx, tx_later};
use anyhow::{Result, anyhow, ensure};
use api::v1;
use serde_json::{Value, json};

use super::Controller;
use crate::buses;
use crate::inserts::{self, InsertDef};

/// An item's or track's chain snapshots ({"a": list, "b": list}).
const SNAPSHOTS: &str = "editbrain.audio_fx_snapshots";
/// A sequence's buses' ({"<bus id>/a": list, ...}).
const BUS_SNAPSHOTS: &str = "editbrain.bus_snapshots";

/// Whose insert chain: an item's or track's (its props), or a sequence's bus (None: the
/// master).
enum Owner {
    Props(u64),
    Bus(u64, Option<usize>),
}

impl Controller {
    fn owner(&self, target: u64, bus: &str) -> Result<Owner> {
        let p = self.editing.playing()?;
        if let Ok(seq) = p.sequence(target) {
            let (_, defs) = buses::of(&seq.props);
            return Ok(Owner::Bus(target, buses::find(&defs, bus)?));
        }
        ensure!(bus.is_empty(), tx!("a bus's chain is named with its sequence as the target"));
        inserts::check_target(p, target)?;
        Ok(Owner::Props(target))
    }

    /// The owner's inserts as they are, and the props their keys are in (a bus's: none).
    fn inserts_of(&self, owner: &Owner) -> Result<(Vec<InsertDef>, timeline::Props)> {
        let p = self.editing.playing()?;
        Ok(match owner {
            Owner::Props(t) => {
                let props = p.props(*t).map_err(|e| anyhow!("{t}: {e}"))?.clone();
                (inserts::of(&props), props)
            }
            Owner::Bus(seq, b) => {
                let (master, defs) = buses::of(&p.sequence(*seq)?.props);
                (b.map_or(master.fx, |i| defs[i].fx.clone()), timeline::Props::new())
            }
        })
    }

    /// Changes made as one undo step.
    fn apply(&mut self, changes: Vec<timeline::Change>, label: &str) -> Result<()> {
        let apply = v1::ApplyChanges { label: label.to_string(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok(())
    }

    /// A sequence's master and buses set, as changes.
    fn bus_changes(seq: u64, master: &buses::BusDef, defs: &[buses::BusDef]) -> Vec<timeline::Change> {
        let (m, b) = buses::values(master, defs);
        vec![
            timeline::Change::SetProp { target: seq, key: buses::MASTER.into(), value: m },
            timeline::Change::SetProp { target: seq, key: buses::BUSES.into(), value: b },
        ]
    }

    /// The owner's inserts set to `list` (and, given, its keys to `keys`), as one step.
    fn put_inserts(&mut self, owner: &Owner, list: &[InsertDef], keys: Option<Option<timeline::Value>>, label: &str) -> Result<()> {
        let changes = match owner {
            Owner::Props(target) => {
                let mut c = vec![timeline::Change::SetProp { target: *target, key: inserts::AUDIO_FX.into(), value: inserts::to_value(list) }];
                if let Some(value) = keys {
                    c.push(timeline::Change::SetProp { target: *target, key: timeline::keys::KEYS.into(), value });
                }
                c
            }
            Owner::Bus(seq, b) => {
                let (mut master, mut defs) = buses::of(&self.editing.playing()?.sequence(*seq)?.props);
                match b {
                    Some(i) => defs[*i].fx = list.to_vec(),
                    None => master.fx = list.to_vec(),
                }
                Self::bus_changes(*seq, &master, &defs)
            }
        };
        self.apply(changes, label)
    }

    pub(super) fn add_insert(&mut self, x: &v1::AddInsert) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (list, props) = self.inserts_of(&owner)?;
        if !x.replace.is_empty() {
            // In another's place: that one taken off, its keyframes with it.
            let at = inserts::place(&list, &x.replace)?;
            let (list, id) = inserts::add(&inserts::remove(&list, &x.replace)?, &x.kind, at as i64, &x.params_json)?;
            self.put_inserts(&owner, &list, inserts::keys_without(&props, &x.replace), &crate::editing::step_name(&x.label, tx_later!("replace insert")))?;
            return Ok((0, json!({ "id": id }).to_string()));
        }
        let (list, id) = inserts::add(&list, &x.kind, x.position, &x.params_json)?;
        self.put_inserts(&owner, &list, None, &crate::editing::step_name(&x.label, tx_later!("add insert")))?;
        Ok((0, json!({ "id": id }).to_string()))
    }

    pub(super) fn remove_insert(&mut self, x: &v1::RemoveInsert) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (list, props) = self.inserts_of(&owner)?;
        let list = inserts::remove(&list, &x.insert)?;
        self.put_inserts(&owner, &list, inserts::keys_without(&props, &x.insert), &crate::editing::step_name(&x.label, tx_later!("remove insert")))?;
        Ok((0, String::new()))
    }

    pub(super) fn move_insert(&mut self, x: &v1::MoveInsert) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (list, _) = self.inserts_of(&owner)?;
        let list = inserts::moved(&list, &x.insert, x.position)?;
        self.put_inserts(&owner, &list, None, &crate::editing::step_name(&x.label, tx_later!("move insert")))?;
        Ok((0, String::new()))
    }

    pub(super) fn set_insert(&mut self, x: &v1::SetInsert) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (list, _) = self.inserts_of(&owner)?;
        let list = inserts::set(&list, &x.insert, x.set_on.then_some(x.on), &x.params_json, x.replace)?;
        self.put_inserts(&owner, &list, None, &crate::editing::step_name(&x.label, tx_later!("insert settings")))?;
        Ok((0, String::new()))
    }

    /// GetInserts.
    pub(super) fn get_inserts(&self, target: u64, bus: &str) -> Result<Value> {
        let owner = self.owner(target, bus)?;
        let (list, props) = self.inserts_of(&owner)?;
        let keys = timeline::keys::of(&props);
        let key = Self::owner_key(&owner, bus);
        Ok(json!({
            "target": target,
            "bus": bus,
            "inserts": list.iter().map(|i| inserts::to_json(i, &keys, &key)).collect::<Vec<_>>(),
            "latency": list.iter().filter(|i| i.on).map(|i| inserts::kind_latency(&i.kind)).sum::<usize>(),
        }))
    }

    /// GetLatency: each sound track's inserts' latency and the most of its items', and
    /// each bus's. All of it is made up by reading ahead, so playback holds nothing back.
    pub(super) fn get_latency(&self, sequence: u64) -> Result<Value> {
        ensure!(sequence != 0, tx!("GetLatency needs a sequence"));
        let p = self.editing.playing()?;
        let seq = p.sequence(sequence)?;
        let tracks: Vec<Value> = seq
            .tracks
            .iter()
            .filter(|t| t.kind == timeline::TrackKind::Audio)
            .map(|t| json!({ "track": t.id, "latency": inserts::latency(&t.props), "items": t.items.iter().map(|i| inserts::latency(&i.props)).max().unwrap_or(0) }))
            .collect();
        let (master, defs) = buses::of(&seq.props);
        let lat = |b: &buses::BusDef| b.fx.iter().filter(|i| i.on).map(|i| inserts::kind_latency(&i.kind)).sum::<usize>();
        let bus_rows: Vec<Value> = std::iter::once(&master).chain(defs.iter()).map(|b| json!({ "bus": b.id, "latency": lat(b) })).collect();
        Ok(json!({ "sequence": sequence, "tracks": tracks, "buses": bus_rows, "total": 0 }))
    }

    /// Where an owner's snapshots are kept: (the object, the property, the key in it); a
    /// bus's by its id, so they stay with it whatever else is taken away.
    fn snapshot_place(owner: &Owner, bus: &str, slot: &str) -> Result<(u64, &'static str, String)> {
        ensure!(matches!(slot, "a" | "b"), tx!("a snapshot's slot is \"a\" or \"b\""));
        Ok(match owner {
            Owner::Props(t) => (*t, SNAPSHOTS, slot.to_string()),
            Owner::Bus(seq, _) => (*seq, BUS_SNAPSHOTS, format!("{}/{slot}", if bus.is_empty() { buses::MASTER_ID } else { bus })),
        })
    }

    pub(super) fn store_chain_snapshot(&mut self, x: &v1::StoreChainSnapshot) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (list, _) = self.inserts_of(&owner)?;
        let (obj, key, slot) = Self::snapshot_place(&owner, &x.bus, &x.slot)?;
        let mut m = match self.editing.playing()?.props(obj).ok().and_then(|p| p.get(key).cloned()) {
            Some(timeline::Value::Map(m)) => m,
            _ => Default::default(),
        };
        m.insert(slot, inserts::to_value(&list).unwrap_or(timeline::Value::List(Vec::new())));
        let label = if x.label.is_empty() { tx!("store {to_uppercase}", to_uppercase = x.slot.to_uppercase()).shown() } else { x.label.clone() };
        self.apply(vec![timeline::Change::SetProp { target: obj, key: key.into(), value: Some(timeline::Value::Map(m)) }], &label)?;
        Ok((0, String::new()))
    }

    pub(super) fn recall_chain_snapshot(&mut self, x: &v1::RecallChainSnapshot) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (obj, key, slot) = Self::snapshot_place(&owner, &x.bus, &x.slot)?;
        let kept = match self.editing.playing()?.props(obj).ok().and_then(|p| p.get(key).cloned()) {
            Some(timeline::Value::Map(m)) => m.get(&slot).cloned(),
            _ => None,
        };
        let kept = kept.ok_or_else(|| anyhow!(tx!("nothing kept as {slot}: StoreChainSnapshot first", slot = x.slot.to_uppercase())))?;
        let list = inserts::list_of(Some(&kept));
        let label = if x.label.is_empty() { tx!("recall {to_uppercase}", to_uppercase = x.slot.to_uppercase()).shown() } else { x.label.clone() };
        self.put_inserts(&owner, &list, None, &label)?;
        Ok((0, String::new()))
    }

    pub(super) fn learn_noise(&mut self, x: &v1::LearnNoise) -> Result<(u64, String)> {
        let owner = self.owner(x.target, "")?;
        let (list, _) = self.inserts_of(&owner)?;
        let i = list.iter().position(|i| i.id == x.insert).ok_or_else(|| anyhow!(tx!("no insert {insert:?} here", insert = x.insert)))?;
        ensure!(list[i].kind == "denoise", tx!("insert {insert} is {kind}: noise is learned by a denoise insert", insert = x.insert, kind = list[i].kind));
        ensure!(x.to > x.from, tx!("LearnNoise needs a stretch: to after from"));
        let fps = timeline::time::FLICKS_PER_SAMPLE;
        let (a, b) = (x.from.div_euclid(fps), x.to.div_euclid(fps));
        ensure!(b - a >= 4096, tx!("a stretch of room tone a tenth of a second or more is needed to learn from"));
        let p = self.editing.playing()?.clone();
        let input = crate::playback::insert_input(&p, x.target, a, (b - a) as usize, &mut self.media).ok_or_else(|| anyhow!(tx!("{target} has no sound to learn from", target = x.target)))?;
        let mut d = audio_dsp::effects::DeNoise::new(media::time::SAMPLE_RATE as f32, 1);
        d.learn(&input);
        ensure!(!d.profile().is_empty(), tx!("too short to learn from"));
        let mut list = list;
        list[i].state = Some(inserts::hex(&audio_dsp::AudioEffect::state(&d)));
        list[i].params.insert("mode".into(), 1.0);
        self.put_inserts(&owner, &list, None, &crate::editing::step_name(&x.label, tx_later!("learn noise")))?;
        Ok((0, json!({ "bins": d.profile().len(), "seconds": (b - a) as f64 / media::time::SAMPLE_RATE as f64 }).to_string()))
    }

    pub(super) fn scan_plugins(&mut self, x: &v1::ScanPlugins) -> Result<(u64, String)> {
        let started = crate::plugin_glue::start_scan(x.all, (!x.file.is_empty()).then(|| x.file.clone()));
        Ok((0, json!({ "started": started }).to_string()))
    }

    pub(super) fn set_plugin_folders(&mut self, x: &v1::SetPluginFolders) -> Result<(u64, String)> {
        plugins::catalogue::set_folders(&x.format, &x.folders)?;
        Ok((0, String::new()))
    }

    /// A plugin insert of an owner's: its definition and its slot.
    fn plugin_insert(&self, target: u64, bus: &str, insert: &str) -> Result<(InsertDef, String)> {
        let owner = self.owner(target, bus)?;
        let (list, _) = self.inserts_of(&owner)?;
        let i = list.into_iter().find(|i| i.id == insert).ok_or_else(|| anyhow!(tx!("no insert {insert:?} here")))?;
        ensure!(plugins::is_plugin(&i.kind), tx!("insert {insert} is {kind}: a built-in effect, not a plugin", kind = i.kind));
        let slot = format!("{}/{insert}", Self::owner_key(&owner, bus));
        Ok((i, slot))
    }

    pub(super) fn reload_insert(&mut self, x: &v1::ReloadInsert) -> Result<(u64, String)> {
        let (_, slot) = self.plugin_insert(x.target, &x.bus, &x.insert)?;
        plugins::reload(&slot);
        self.follow_timeline()?;
        Ok((0, json!({ "stopped": plugins::stopped(&slot) }).to_string()))
    }

    pub(super) fn get_insert_state(&self, q: &v1::GetInsertState) -> Result<Value> {
        let (i, slot) = self.plugin_insert(q.target, &q.bus, &q.insert)?;
        let hex = match plugins::state_of(&slot) {
            Some(b) => inserts::hex(&b),
            // Not running: started a moment to be asked, from the insert's settings and
            // its kept state (a missing plugin's kept state as it is).
            None => match plugins::create(&i.kind, media::time::SAMPLE_RATE as f32, 2, &format!("{slot}#asked")) {
                Ok(mut fx) => {
                    if let Some(st) = i.state.as_deref().and_then(inserts::unhex) {
                        fx.set_state(&st);
                    }
                    for (k, v) in &i.params {
                        fx.set_param(k, *v as f32);
                    }
                    let (mut l, mut r) = ([0.0f32; 1], [0.0f32; 1]);
                    fx.process(&mut [&mut l, &mut r]);
                    inserts::hex(&fx.state())
                }
                Err(_) => i.state.unwrap_or_default(),
            },
        };
        Ok(json!({ "hex": hex }))
    }

    pub(super) fn set_insert_state(&mut self, x: &v1::SetInsertState) -> Result<(u64, String)> {
        self.plugin_insert(x.target, &x.bus, &x.insert)?;
        ensure!(x.hex.is_empty() || inserts::unhex(&x.hex).is_some(), tx!("a plugin's state is hex"));
        let owner = self.owner(x.target, &x.bus)?;
        let (mut list, _) = self.inserts_of(&owner)?;
        let i = list.iter_mut().find(|i| i.id == x.insert).expect("found above");
        i.state = (!x.hex.is_empty()).then(|| x.hex.to_lowercase());
        self.put_inserts(&owner, &list, None, &crate::editing::step_name(&x.label, tx_later!("plugin state")))?;
        Ok((0, String::new()))
    }

    pub(super) fn open_plugin_editor(&mut self, x: &v1::OpenPluginEditor) -> Result<(u64, String)> {
        let (i, slot) = self.plugin_insert(x.target, &x.bus, &x.insert)?;
        let info = plugins::catalogue::info(&i.kind).ok_or_else(|| anyhow!(tx!("{kind} isn't on this machine", kind = inserts::kind_name(&i.kind))))?;
        ensure!(info.gui, tx!("{name} has no window of its own: Edit shows its settings", name = info.name));
        let params: Vec<(String, f32)> = i.params.iter().map(|(k, v)| (k.clone(), *v as f32)).collect();
        let state = i.state.as_deref().and_then(inserts::unhex);
        let title = if x.title.is_empty() { info.name.clone() } else { x.title.clone() };
        plugins::open_editor(&slot, &i.kind, &params, state.as_deref(), &title, x.transient_for)?;
        Ok((0, String::new()))
    }

    pub(super) fn close_plugin_editor(&mut self, x: &v1::ClosePluginEditor) -> Result<(u64, String)> {
        let (_, slot) = self.plugin_insert(x.target, &x.bus, &x.insert)?;
        plugins::close_editor(&slot);
        Ok((0, String::new()))
    }

    /// An edit finished in a plugin's own window: its settings (and its state, when that
    /// changed) kept with its insert, one undo step named for what changed.
    pub(super) fn plugin_editor_event(&mut self, ev: plugins::EditorEvent) {
        let plugins::EditorEvent::Edit { slot, kind, params, names, state } = ev else { return };
        // The slot: "<owner>/<insert>", the owner an item's or track's id or "<sequence>/<bus>".
        let Some((owner_key, insert)) = slot.rsplit_once('/') else { return };
        let (target, bus) = match owner_key.split_once('/') {
            Some((seq, bus)) => (seq.parse::<u64>().unwrap_or(0), bus.to_string()),
            None => (owner_key.parse::<u64>().unwrap_or(0), String::new()),
        };
        let r = (|| -> Result<()> {
            let owner = self.owner(target, &bus)?;
            let (mut list, _) = self.inserts_of(&owner)?;
            let i = list.iter_mut().find(|i| i.id == insert).ok_or_else(|| anyhow!(tx!("its insert is gone")))?;
            ensure!(i.kind == kind, tx!("its insert is another effect now"));
            for (k, v) in &params {
                i.params.insert(k.clone(), *v as f64);
            }
            if let Some(st) = &state {
                i.state = (!st.is_empty()).then(|| inserts::hex(st));
            }
            let what = match names.as_slice() {
                [one] => format!("{} {one}", inserts::kind_name(&kind)),
                _ if state.is_some() => format!("{} settings", inserts::kind_name(&kind)),
                _ => format!("{} settings", inserts::kind_name(&kind)),
            };
            self.put_inserts(&owner, &list, None, &what)
        })();
        if let Err(e) = r {
            eprintln!("plugin window {slot}: its edit not kept: {e:#}");
        }
    }

    pub(super) fn set_chain_preset(&mut self, x: &v1::SetChainPreset) -> Result<(u64, String)> {
        let list = if x.remove { Vec::new() } else { self.inserts_of(&self.owner(x.target, &x.bus)?)?.0 };
        inserts::save_preset(&x.name, &list, x.remove)?;
        Ok((0, String::new()))
    }

    pub(super) fn apply_chain_preset(&mut self, x: &v1::ApplyChainPreset) -> Result<(u64, String)> {
        let owner = self.owner(x.target, &x.bus)?;
        let (old, props) = self.inserts_of(&owner)?;
        let list = inserts::from_preset(&x.name)?;
        // The keyframes of the inserts it replaces go with them.
        let mut keys = None;
        let mut left = props.clone();
        for i in &old {
            if let Some(k) = inserts::keys_without(&left, &i.id) {
                match &k {
                    Some(v) => {
                        left.insert(timeline::keys::KEYS.into(), v.clone());
                    }
                    None => {
                        left.remove(timeline::keys::KEYS);
                    }
                }
                keys = Some(k);
            }
        }
        self.put_inserts(&owner, &list, keys, if x.label.is_empty() { &x.name } else { &x.label })?;
        Ok((0, String::new()))
    }

    pub(super) fn get_eq_response(&self, q: &v1::GetEqResponse) -> Result<Value> {
        let owner = self.owner(q.target, &q.bus)?;
        let (list, _) = self.inserts_of(&owner)?;
        let i = list.iter().find(|i| i.id == q.insert).ok_or_else(|| anyhow!(tx!("no insert {insert:?} here", insert = q.insert)))?;
        let pts = inserts::response(i, if q.points == 0 { 256 } else { q.points as usize }).ok_or_else(|| anyhow!(tx!("{kind} has no response curve (an EQ or filter has)", kind = i.kind)))?;
        Ok(json!({ "insert": i.id, "points": pts.iter().map(|(f, d)| json!([f, d])).collect::<Vec<_>>() }))
    }

    /// The key an owner's chain is known by (its taps', its plugins' slots): an item's or
    /// track's id, "<sequence>/<bus id>" for a bus's.
    fn owner_key(owner: &Owner, bus: &str) -> String {
        match owner {
            Owner::Props(t) => t.to_string(),
            Owner::Bus(seq, _) => format!("{seq}/{}", if bus.is_empty() { buses::MASTER_ID } else { bus }),
        }
    }

    /// GetSpectrum: around the active monitor's playhead.
    pub(super) fn get_spectrum(&mut self, q: &v1::GetSpectrum) -> Result<Value> {
        let key = Self::owner_key(&self.owner(q.target, &q.bus)?, &q.bus);
        let at = self.session.as_mut().map(|s| s.transport.audio().clock().rendered_position()).unwrap_or(0);
        Ok(match inserts::spectrum(&key, at) {
            Some((f, i, o)) => json!({ "freqs": f, "input": i, "output": o, "at": at }),
            None => json!({ "freqs": [], "input": [], "output": [], "at": at }),
        })
    }

    pub(super) fn get_buses(&self, sequence: u64) -> Result<Value> {
        ensure!(sequence != 0, tx!("GetBuses needs a sequence"));
        Ok(buses::to_json(self.editing.playing()?.sequence(sequence)?))
    }

    pub(super) fn add_bus(&mut self, x: &v1::AddBus) -> Result<(u64, String)> {
        let (master, defs) = buses::of(&self.editing.playing()?.sequence(x.sequence)?.props);
        let (defs, id) = buses::add(&defs, &x.name, &x.layout)?;
        self.apply(Self::bus_changes(x.sequence, &master, &defs), &crate::editing::step_name(&x.label, tx_later!("add bus")))?;
        Ok((0, json!({ "id": id }).to_string()))
    }

    pub(super) fn remove_bus(&mut self, x: &v1::RemoveBus) -> Result<(u64, String)> {
        let p = self.editing.playing()?;
        let seq = p.sequence(x.sequence)?;
        let (master, mut defs) = buses::of(&seq.props);
        let i = buses::find(&defs, &x.bus)?.ok_or_else(|| anyhow!(tx!("the master can't be taken away")))?;
        let id = defs.remove(i).id;
        let mut changes = Self::bus_changes(x.sequence, &master, &defs);
        // Its tracks back to the master.
        for t in seq.tracks.iter().filter(|t| matches!(t.props.get(buses::ROUTE), Some(timeline::Value::Text(b)) if *b == id)) {
            changes.push(timeline::Change::SetProp { target: t.id, key: buses::ROUTE.into(), value: None });
        }
        self.apply(changes, &crate::editing::step_name(&x.label, tx_later!("remove bus")))?;
        Ok((0, String::new()))
    }

    pub(super) fn set_bus(&mut self, x: &v1::SetBus) -> Result<(u64, String)> {
        let (mut master, mut defs) = buses::of(&self.editing.playing()?.sequence(x.sequence)?.props);
        let c = buses::BusChange { name: &x.name, layout: &x.layout, gain: x.set_gain.then_some(x.gain), mute: x.set_mute.then_some(x.mute), solo: x.set_solo.then_some(x.solo) };
        match buses::find(&defs, &x.bus)? {
            Some(i) => buses::change(&mut defs[i], false, &c)?,
            None => buses::change(&mut master, true, &c)?,
        }
        self.apply(Self::bus_changes(x.sequence, &master, &defs), &crate::editing::step_name(&x.label, tx_later!("bus")))?;
        Ok((0, String::new()))
    }

    pub(super) fn set_route(&mut self, x: &v1::SetRoute) -> Result<(u64, String)> {
        let p = self.editing.playing()?;
        let t = p.track(x.track).map_err(|_| anyhow!(tx!("{track} is not a track", track = x.track)))?;
        ensure!(t.kind == timeline::TrackKind::Audio, tx!("track {track} is a picture track: sound tracks feed buses", track = x.track));
        let seq = p.sequence(p.track_sequence(x.track)?)?;
        let (_, defs) = buses::of(&seq.props);
        let value = buses::find(&defs, &x.bus)?.map(|i| timeline::Value::Text(defs[i].id.clone()));
        self.apply(vec![timeline::Change::SetProp { target: x.track, key: buses::ROUTE.into(), value }], &crate::editing::step_name(&x.label, tx_later!("route")))?;
        Ok((0, String::new()))
    }

    pub(super) fn set_fader(&mut self, x: &v1::SetFader) -> Result<(u64, String)> {
        ensure!(x.gain.is_finite() && (0.0..=16.0).contains(&x.gain), tx!("a fader's gain runs from 0 to 16 (+24 dB)"));
        let label = &crate::editing::step_name(&x.label, tx_later!("fader"));
        if self.editing.playing()?.sequence(x.target).is_ok() {
            let set = v1::SetBus { sequence: x.target, bus: x.bus.clone(), set_gain: true, gain: x.gain, label: label.to_string(), ..Default::default() };
            return self.set_bus(&set);
        }
        let t = self.editing.playing()?.track(x.target).map_err(|_| anyhow!(tx!("{target} is not a sound track or a sequence", target = x.target)))?;
        ensure!(t.kind == timeline::TrackKind::Audio, tx!("track {target} is a picture track", target = x.target));
        let value = (x.gain != 1.0).then_some(timeline::Value::Float(x.gain));
        self.apply(vec![timeline::Change::SetProp { target: x.target, key: "editbrain.gain".into(), value }], label)?;
        Ok((0, String::new()))
    }

    pub(super) fn set_panner(&mut self, x: &v1::SetPanner) -> Result<(u64, String)> {
        ensure!(x.pan.is_finite() && (-1.0..=1.0).contains(&x.pan), tx!("a pan runs from -1 (left) to 1 (right)"));
        let t = self.editing.playing()?.track(x.track).map_err(|_| anyhow!(tx!("{track} is not a track", track = x.track)))?;
        ensure!(t.kind == timeline::TrackKind::Audio, tx!("track {track} is a picture track", track = x.track));
        let value = (x.pan != 0.0).then_some(timeline::Value::Float(x.pan));
        self.apply(vec![timeline::Change::SetProp { target: x.track, key: "editbrain.pan".into(), value }], &crate::editing::step_name(&x.label, tx_later!("pan")))?;
        Ok((0, String::new()))
    }
}
