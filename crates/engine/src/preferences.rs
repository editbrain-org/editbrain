//! Named values kept on this machine for interfaces and plugins (a layout, a panel's
//! settings), in `$XDG_CONFIG_HOME/editbrain/preferences.json`. The engine keeps them
//! and never reads what they mean. A thread of their own writes the file, so no
//! command waits for the disk.

use text::tx;
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::sync::mpsc::{Sender, channel};

use anyhow::{Context, Result, ensure};

/// The largest value kept, so one bad client cannot fill the file.
const MAX_VALUE: usize = 4 << 20;

pub struct Preferences {
    /// Key to the value's JSON, as given.
    values: BTreeMap<String, String>,
    writer: Sender<String>,
}

pub fn path() -> PathBuf {
    crate::settings::path().with_file_name("preferences.json")
}

impl Preferences {
    pub fn load() -> Preferences {
        let mut values = BTreeMap::new();
        if let Ok(text) = std::fs::read_to_string(path()) {
            match serde_json::from_str::<BTreeMap<String, serde_json::Value>>(&text) {
                Ok(map) => values = map.into_iter().map(|(k, v)| (k, v.to_string())).collect(),
                Err(e) => eprintln!("preferences: ignoring {}: {e}", path().display()),
            }
        }
        let (writer, rx) = channel::<String>();
        std::thread::Builder::new()
            .name("preferences".into())
            .spawn(move || {
                while let Ok(mut text) = rx.recv() {
                    // Only the latest matters.
                    while let Ok(t) = rx.try_recv() {
                        text = t;
                    }
                    if let Err(e) = write(&text) {
                        eprintln!("preferences: writing {}: {e:#}", path().display());
                    }
                }
            })
            .expect("preferences thread");
        Preferences { values, writer }
    }

    /// Set (or with `remove`, remove) a value; returns the JSON as kept.
    pub fn set(&mut self, key: &str, value_json: &str, remove: bool) -> Result<String> {
        ensure!(!key.is_empty(), tx!("a preference needs a key"));
        if remove {
            self.values.remove(key);
            self.save();
            return Ok(String::new());
        }
        ensure!(value_json.len() <= MAX_VALUE, tx!("preference {key:?} is {value_json} bytes; the most is {MAX_VALUE}", value_json = value_json.len()));
        let v: serde_json::Value = serde_json::from_str(value_json).with_context(|| tx!("preference {key:?} is not JSON"))?;
        let json = v.to_string();
        self.values.insert(key.into(), json.clone());
        self.save();
        Ok(json)
    }

    /// Those whose keys start with `prefix`.
    pub fn get(&self, prefix: &str) -> std::collections::HashMap<String, String> {
        self.values.range(prefix.to_string()..).take_while(|(k, _)| k.starts_with(prefix)).map(|(k, v)| (k.clone(), v.clone())).collect()
    }

    fn save(&self) {
        let map: serde_json::Map<String, serde_json::Value> =
            self.values.iter().map(|(k, v)| (k.clone(), serde_json::from_str(v).unwrap_or(serde_json::Value::Null))).collect();
        let text = serde_json::to_string_pretty(&map).unwrap_or_default();
        let _ = self.writer.send(text);
    }
}

fn write(text: &str) -> Result<()> {
    let p = path();
    if let Some(dir) = p.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let tmp = p.with_extension("json.new");
    std::fs::write(&tmp, text)?;
    std::fs::rename(&tmp, &p)?;
    Ok(())
}
