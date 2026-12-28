//! The engine's settings exported to a file and taken from one (ExportSettings,
//! ImportSettings), and the table of them (GetSettingsTable): each setting read from
//! the engine's status as the Settings window shows it, and set by its own command, kept
//! as this machine's default. The file is read and written on a thread of its own
//! (`crate::settings_file` has what a file holds and the table).

use text::tx;
use std::path::{Path, PathBuf};
use std::sync::mpsc::Receiver;

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};

use super::Controller;
use super::titles_glue::{Then, aside, config};
use crate::settings_file as F;

/// The name of a command answered once a thread has read or written its file, as the
/// stream says it.
pub(super) fn aside_name(kind: &K) -> Option<&'static str> {
    match kind {
        K::ExportSettings(_) => Some("export_settings"),
        K::ImportSettings(_) => Some("import_settings"),
        _ => None,
    }
}

const SYNC_RULES: &str = "Editing/Sync rules";
const LOCATION_PROXIES: &str = "Media and ingest/Proxies by media location";
const PROXIES: &str = "Playback/Proxies";
const SHUTTLE_PROXIES: &str = "Playback/Fast shuttle shows proxies";
const SHUTTLE_CAPS: &str = "Playback/Fast shuttle caps";
const JOIN_FADE: &str = "Sound/Fade at sound joins";
const WORKING_SPACE: &str = "Color/Working space";
const TAKEOVER: &str = "Output/Renders take over";
const SOURCE_GUIDES: &str = "Appearance and scale/Source monitor guides";
const RECORD_GUIDES: &str = "Appearance and scale/Record monitor guides";
const WAVEFORM: &str = "Appearance and scale/Source monitor waveform";
const WAVEFORM_SECONDS: &str = "Appearance and scale/Waveform's time across";
const WAVEFORM_HEIGHT: &str = "Appearance and scale/Waveform's height";

fn guides_of(st: &v1::Status, role: v1::MonitorRole) -> Value {
    let mut g = json!({"safe": "", "centre": false, "aspect": "", "mask": ""});
    let kept: Value = st.monitors.iter().find(|m| m.monitor == role as i32).and_then(|m| serde_json::from_str(&m.guides_json).ok()).unwrap_or(Value::Null);
    for (k, v) in kept.as_object().into_iter().flatten() {
        g[k.as_str()] = v.clone();
    }
    g
}

/// The source monitor's waveform: (shown, the seconds across, the share of the height).
fn waveform_of(st: &v1::Status) -> (bool, f64, f64) {
    let w: Value = st.monitors.iter().find(|m| m.monitor == v1::MonitorRole::Source as i32).and_then(|m| serde_json::from_str(&m.waveform_json).ok()).unwrap_or(Value::Null);
    (w["on"].as_bool().unwrap_or(false), w["seconds"].as_f64().unwrap_or(8.0), w["height"].as_f64().unwrap_or(0.3))
}

fn local_now() -> Result<platform::time::Local> {
    let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    platform::time::local(secs).ok_or_else(|| anyhow!(tx!("this machine's clock says no time")))
}

impl Controller {
    /// An engine setting as a file holds it; None for one a file does not carry.
    fn setting_value(st: &v1::Status, name: &str) -> Option<Value> {
        Some(match name {
            SYNC_RULES => json!(st.sync_rules),
            LOCATION_PROXIES => {
                let mut names: Vec<&String> = st.media_locations.keys().collect();
                names.sort();
                json!(
                    names
                        .into_iter()
                        .map(|n| json!([n, st.location_proxy.get(n).cloned().unwrap_or_default(), st.location_ingest_proxy.get(n).cloned().unwrap_or_default(), st.location_read_mb_s.get(n).copied().unwrap_or(0.0), st.location_measuring.contains(n)]))
                        .collect::<Vec<_>>()
                )
            }
            PROXIES => json!(F::proxy_choice(&st.proxy)),
            SHUTTLE_PROXIES => json!(st.shuttle_proxies),
            SHUTTLE_CAPS => json!(F::caps_text(&st.shuttle_caps.iter().map(|c| (c.min_height, c.pictures_per_second)).collect::<Vec<_>>())),
            JOIN_FADE => json!(st.join_fade_ms),
            WORKING_SPACE => json!(if st.working_space == v1::WorkingSpace::Half as i32 { "half" } else { "full" }),
            TAKEOVER => json!(st.render_takeover),
            SOURCE_GUIDES => guides_of(st, v1::MonitorRole::Source),
            RECORD_GUIDES => guides_of(st, v1::MonitorRole::Record),
            WAVEFORM => json!(waveform_of(st).0),
            WAVEFORM_SECONDS => json!(waveform_of(st).1),
            WAVEFORM_HEIGHT => json!((waveform_of(st).2 * 100.0).round()),
            _ => return None,
        })
    }

    /// A preference as it is kept; None when it is not set.
    fn preference_value(&self, key: &str) -> Option<Value> {
        self.preferences.get(key).get(key).and_then(|v| serde_json::from_str(v).ok())
    }

    /// GetSettingsTable's answer.
    pub(super) fn settings_table(&mut self) -> Value {
        let (t, st) = (F::table(), self.status());
        let settings: Vec<Value> = t.settings.iter().map(|s| json!({"name": s.name, "section": s.section, "machine": s.machine, "value": Self::setting_value(&st, &s.name)})).collect();
        let preferences: Vec<Value> = t.preferences.iter().map(|p| json!({"key": p.key, "section": p.section, "machine": p.machine, "value": self.preference_value(&p.key)})).collect();
        json!({"sections": t.sections, "settings": settings, "preferences": preferences})
    }

    /// The engine's part of a settings file, as it is now.
    fn settings_data(&mut self) -> Result<Value> {
        let (t, st) = (F::table(), self.status());
        let mut engine = serde_json::Map::new();
        for s in t.settings.iter().filter(|s| !s.machine) {
            if let Some(v) = Self::setting_value(&st, &s.name) {
                engine.insert(s.name.clone(), v);
            }
        }
        let mut preferences = serde_json::Map::new();
        for p in t.preferences.iter().filter(|p| !p.machine) {
            if let Some(v) = self.preference_value(&p.key) {
                preferences.insert(p.key.clone(), v);
            }
        }
        let presets: Vec<_> = crate::output::presets().into_iter().filter(|p| !p.builtin).collect();
        Ok(json!({"format": F::FORMAT, "version": F::VERSION, "made": F::made(&local_now()?), "machine": st.machine, "preferences": preferences, "engine": engine, "render_presets": presets}))
    }

    /// One engine setting set from a file's value, by its own command.
    fn take_setting(&mut self, name: &str, v: &Value) -> Result<()> {
        let flag = || v.as_bool().ok_or_else(|| anyhow!(tx!("true or false, not {v}")));
        let number = || v.as_f64().ok_or_else(|| anyhow!(tx!("a number, not {v}")));
        let text = || v.as_str().map(str::to_string).ok_or_else(|| anyhow!(tx!("text, not {v}")));
        let st = self.status();
        match name {
            SYNC_RULES => self.sub(K::SetSyncRules(v1::SetSyncRules { enabled: flag()?, save_as_default: true })).map(|_| ()),
            LOCATION_PROXIES => {
                // Each location this machine has; how fast one reads is its own.
                for row in v.as_array().ok_or_else(|| anyhow!(tx!("a list of locations, not {v}")))? {
                    let Some(location) = row[0].as_str().filter(|n| st.media_locations.contains_key(*n)) else { continue };
                    self.sub(K::SetLocationProxy(v1::SetLocationProxy { location: location.into(), mode: row[1].as_str().map(str::to_string), ingest: row[2].as_str().map(str::to_string) }))?;
                }
                Ok(())
            }
            PROXIES => self.sub(K::SetProxy(v1::SetProxy { mode: Some(text()?), save_as_default: true, ..Default::default() })).map(|_| ()),
            SHUTTLE_PROXIES => self.sub(K::SetShuttle(v1::SetShuttle { proxies: Some(flag()?), save_as_default: true, ..Default::default() })).map(|_| ()),
            SHUTTLE_CAPS => {
                let caps = F::parse_caps(&text()?)?.into_iter().map(|(min_height, pictures_per_second)| v1::ShuttleCap { min_height, pictures_per_second }).collect();
                self.sub(K::SetShuttle(v1::SetShuttle { set_caps: true, caps, save_as_default: true, ..Default::default() })).map(|_| ())
            }
            JOIN_FADE => self.sub(K::SetSoundJoins(v1::SetSoundJoins { fade_ms: Some(number()?), save_as_default: true })).map(|_| ()),
            WORKING_SPACE => {
                let space = match text()?.as_str() {
                    "half" => v1::WorkingSpace::Half,
                    "full" => v1::WorkingSpace::Full,
                    s => bail!(tx!("\"half\" or \"full\", not {s:?}")),
                };
                self.sub(K::SetWorkingSpace(v1::SetWorkingSpace { space: space as i32, save_as_default: true })).map(|_| ())
            }
            TAKEOVER => self.sub(K::SetOutput(v1::SetOutput { folder: None, takeover: Some(flag()?) })).map(|_| ()),
            SOURCE_GUIDES | RECORD_GUIDES => {
                let role = if name == SOURCE_GUIDES { v1::MonitorRole::Source } else { v1::MonitorRole::Record };
                let mut g = guides_of(&st, role);
                for (k, x) in v.as_object().ok_or_else(|| anyhow!(tx!("guides, not {v}")))? {
                    g[k.as_str()] = x.clone();
                }
                let word = |k: &str| g[k].as_str().unwrap_or("").to_string();
                self.sub(K::SetMonitorGuides(v1::SetMonitorGuides { monitor: role as i32, safe: word("safe"), centre: g["centre"].as_bool().unwrap_or(false), aspect: word("aspect"), mask: word("mask") })).map(|_| ())
            }
            WAVEFORM | WAVEFORM_SECONDS | WAVEFORM_HEIGHT => {
                let (mut on, mut seconds, mut height) = waveform_of(&st);
                match name {
                    WAVEFORM => on = flag()?,
                    WAVEFORM_SECONDS => seconds = number()?,
                    _ => height = number()? / 100.0,
                }
                self.sub(K::SetMonitorWaveform(v1::SetMonitorWaveform { monitor: v1::MonitorRole::Source as i32, on, seconds, height })).map(|_| ())
            }
            _ => bail!(tx!("not a setting a file carries")),
        }
    }

    /// The sections `taken` of a file put in place: the preferences, then the engine's
    /// settings and the render presets. What could not be set, as [what, why].
    fn take_settings(&mut self, data: &Value, have: &std::collections::BTreeMap<String, Value>, taken: &[String]) -> Vec<Value> {
        let mut problems = Vec::new();
        let names = |section: &String, kind: &str| -> Vec<String> { have[section][kind].as_array().into_iter().flatten().filter_map(|v| v.as_str().map(str::to_string)).collect() };
        for section in taken {
            for key in names(section, "preferences") {
                if let Err(e) = self.sub(K::SetPreference(v1::SetPreference { key: key.clone(), value_json: data["preferences"][&key].to_string(), remove: false })) {
                    problems.push(json!([key, format!("{e:#}")]));
                }
            }
        }
        for section in taken {
            for name in names(section, "engine") {
                if let Err(e) = self.take_setting(&name, &data["engine"][&name]) {
                    problems.push(json!([name, format!("{e:#}")]));
                }
            }
            if have[section]["render_presets"] == true {
                for p in data["render_presets"].as_array().into_iter().flatten() {
                    let name = p["name"].as_str().unwrap_or("").to_string();
                    let mut preset = p.clone();
                    if let Some(o) = preset.as_object_mut() {
                        o.remove("builtin");
                    }
                    if let Err(e) = self.sub(K::SetRenderPreset(v1::SetRenderPreset { name: name.clone(), json: preset.to_string(), remove: false })) {
                        problems.push(json!([format!("render preset {name}"), format!("{e:#}")]));
                    }
                }
            }
        }
        problems
    }

    /// ExportSettings or ImportSettings started: what its thread hands back, and what
    /// the loop does then.
    pub(super) fn start_settings(&mut self, kind: &K) -> Result<(Receiver<Result<Value>>, Then)> {
        ensure!(!self.editing.in_transaction() && !self.editing.sees_preview(), tx!("not inside a transaction or a preview: it is answered once its thread has read or written the file"));
        match kind {
            K::ExportSettings(x) => {
                let (data, path) = (self.settings_data()?, x.path.clone());
                let rx = aside("settings file", move || {
                    if !path.is_empty() {
                        F::write(Path::new(&path), &data)?;
                    }
                    Ok(json!({"path": path, "data": data}))
                })?;
                Ok((rx, Box::new(|_: &mut Controller, out: Value| Ok((0, out.to_string())))))
            }
            K::ImportSettings(x) => {
                ensure!(x.path.is_empty() != x.json.is_empty(), tx!("name a settings file (path), or give its contents (json)"));
                let (before, now, folder) = (self.settings_data()?, local_now()?, config());
                let (path, text, dry, asked) = (PathBuf::from(&x.path), x.json.clone(), x.dry_run, x.sections.clone());
                let called = if x.name.is_empty() { "what was given".to_string() } else { x.name.clone() };
                let rx = aside("settings file", move || {
                    let data = if text.is_empty() {
                        let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                        F::read(&std::fs::read_to_string(&path).with_context(|| tx!("reading {path}", path = path.display()))?, &name)?
                    } else {
                        F::read(&text, &called)?
                    };
                    // The settings as they are, kept before anything changes.
                    let backup = if dry {
                        Value::Null
                    } else {
                        let backup = F::backup_path(&folder, &now);
                        F::write(&backup, &before)?;
                        json!(backup)
                    };
                    Ok(json!({"data": data, "backup": backup}))
                })?;
                Ok((
                    rx,
                    Box::new(move |s: &mut Controller, out: Value| {
                        let data = &out["data"];
                        let have = F::sections(data);
                        let mut reply = json!({"sections": have, "order": F::order(&have), "made": data["made"], "machine": data["machine"]});
                        if !dry {
                            let taken = F::chosen(&have, &asked);
                            reply["problems"] = json!(s.take_settings(data, &have, &taken));
                            reply["taken"] = json!(taken);
                            reply["backup"] = out["backup"].clone();
                        }
                        Ok((0, reply.to_string()))
                    }),
                ))
            }
            _ => bail!(tx!("not a command of this kind")),
        }
    }
}
