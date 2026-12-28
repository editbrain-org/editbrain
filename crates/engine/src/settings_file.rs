//! Settings in a file (.ebsettings), to carry to another machine: which settings a file
//! holds, which are a machine's own and never in one, and the section of an import each
//! is in (`settings_table.json`, GetSettingsTable). The engine's part of a file is its
//! settings, the preferences it reads and the render presets of one's own; an interface
//! adds its own parts to the same file, and the engine leaves those as they are.
//!
//! A file is JSON: {"format", "version", "made", "machine", "engine": {name: value},
//! "preferences": {key: value}, "render_presets": [...]}. An engine setting's value is
//! as the Settings window shows it (a choice's name, a number, the shuttle caps as
//! "2160:12, 1080:24").

use text::tx;
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use anyhow::{Context, Result, anyhow, ensure};
use serde::Deserialize;
use serde_json::{Value, json};

pub const FORMAT: &str = "editbrain settings";
pub const VERSION: i64 = 1;
pub const EXT: &str = ".ebsettings";
const BACKUPS: &str = "settings-backups";

#[derive(Deserialize)]
pub struct Setting {
    /// As a file names it: its area and title in the Settings window.
    pub name: String,
    pub section: String,
    /// This machine's own: never in a file.
    pub machine: bool,
}

#[derive(Deserialize)]
pub struct Preference {
    pub key: String,
    pub section: String,
    pub machine: bool,
}

#[derive(Deserialize)]
pub struct Table {
    /// The sections in the order an import offers them.
    pub sections: Vec<String>,
    pub settings: Vec<Setting>,
    pub preferences: Vec<Preference>,
}

pub fn table() -> &'static Table {
    static TABLE: OnceLock<Table> = OnceLock::new();
    TABLE.get_or_init(|| serde_json::from_str(include_str!("settings_table.json")).expect("settings_table.json"))
}

/// A settings file's contents; refused if it is not one this engine reads. `name` is
/// what the refusal calls it.
pub fn read(text: &str, name: &str) -> Result<Value> {
    let data: Value = serde_json::from_str(text).map_err(|e| anyhow!(tx!("{name} is not a settings file: {e}")))?;
    ensure!(data.is_object() && data["format"] == FORMAT, tx!("{name} is not an editbrain settings file"));
    let version = data["version"].as_i64().unwrap_or(0);
    ensure!(version <= VERSION, tx!("{name} was made by a newer editbrain (version {version})"));
    Ok(data)
}

/// What a file's sections hold of the engine's: {section: {"preferences", "engine",
/// "render_presets"}}, only sections holding something. A machine's own setting named
/// in a file made by hand is in none.
pub fn sections(data: &Value) -> BTreeMap<String, Value> {
    let t = table();
    let mut out: BTreeMap<String, (Vec<String>, Vec<String>, bool)> = BTreeMap::new();
    for p in t.preferences.iter().filter(|p| !p.machine) {
        if data["preferences"].get(&p.key).is_some() {
            out.entry(p.section.clone()).or_default().0.push(p.key.clone());
        }
    }
    for s in t.settings.iter().filter(|s| !s.machine) {
        if data["engine"].get(&s.name).is_some() {
            out.entry(s.section.clone()).or_default().1.push(s.name.clone());
        }
    }
    if data["render_presets"].as_array().is_some_and(|p| !p.is_empty()) {
        out.entry(PRESETS_SECTION.into()).or_default().2 = true;
    }
    out.into_iter().map(|(k, (prefs, engine, presets))| (k, json!({"preferences": prefs, "engine": engine, "render_presets": presets}))).collect()
}

/// The section the render presets of one's own are in.
pub const PRESETS_SECTION: &str = "Output and render presets";

/// The sections of `have` in the order offered.
pub fn order(have: &BTreeMap<String, Value>) -> Vec<String> {
    table().sections.iter().filter(|s| have.contains_key(*s)).cloned().collect()
}

/// The sections to take: those asked for that the file's engine part has, or all it has.
pub fn chosen(have: &BTreeMap<String, Value>, asked: &[String]) -> Vec<String> {
    let asked: BTreeSet<&String> = asked.iter().collect();
    order(have).into_iter().filter(|s| asked.is_empty() || asked.contains(s)).collect()
}

/// The shuttle caps as a file holds them: "2160:12, 1080:24".
pub fn caps_text(caps: &[(u32, u32)]) -> String {
    caps.iter().map(|(h, n)| format!("{h}:{n}")).collect::<Vec<_>>().join(", ")
}

/// The caps of a text, each height once (the last said).
pub fn parse_caps(text: &str) -> Result<Vec<(u32, u32)>> {
    let mut caps: BTreeMap<u32, u32> = BTreeMap::new();
    for part in text.replace(';', ",").split(',').map(str::trim).filter(|p| !p.is_empty()) {
        let (h, n) = part.split_once(':').unwrap_or((part, ""));
        let (Ok(h), Ok(n)) = (h.trim().parse::<u32>(), n.trim().parse::<u32>()) else {
            anyhow::bail!(tx!("{part:?}: a cap is height:pictures a second, as 2160:12"));
        };
        caps.insert(h, n);
    }
    Ok(caps.into_iter().collect())
}

/// The proxy mode as the Settings window's choice names it.
pub fn proxy_choice(mode: &str) -> String {
    match mode {
        "off" | "originals" => "originals".into(),
        m => m.strip_suffix("-lb").unwrap_or(m).into(),
    }
}

/// "2026-01-31 14:05": when a file was made.
pub fn made(t: &platform::time::Local) -> String {
    format!("{:04}-{:02}-{:02} {:02}:{:02}", t.year, t.month, t.day, t.hour, t.minute)
}

pub fn backups_dir(config: &Path) -> PathBuf {
    config.join(BACKUPS)
}

/// A backup's file for the settings as they are at `t`: one that is not there yet.
pub fn backup_path(config: &Path, t: &platform::time::Local) -> PathBuf {
    let stem = format!("before import {:04}-{:02}-{:02} {:02}-{:02}-{:02}", t.year, t.month, t.day, t.hour, t.minute, t.second);
    let dir = backups_dir(config);
    let mut path = dir.join(format!("{stem}{EXT}"));
    let mut n = 2;
    while path.exists() {
        path = dir.join(format!("{stem} ({n}){EXT}"));
        n += 1;
    }
    path
}

/// The file written whole: beside it first, then in its place.
pub fn write(path: &Path, data: &Value) -> Result<()> {
    if let Some(dir) = path.parent().filter(|d| !d.as_os_str().is_empty()) {
        std::fs::create_dir_all(dir).with_context(|| tx!("making {folder}", folder = dir.display()))?;
    }
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(".part");
    let tmp = PathBuf::from(tmp);
    std::fs::write(&tmp, serde_json::to_string_pretty(data)?).with_context(|| tx!("writing {file}", file = tmp.display()))?;
    std::fs::rename(&tmp, path).with_context(|| tx!("writing {path}", path = path.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_table_reads_and_names_each_once() {
        let t = table();
        let names: BTreeSet<&String> = t.settings.iter().map(|s| &s.name).collect();
        let keys: BTreeSet<&String> = t.preferences.iter().map(|p| &p.key).collect();
        assert_eq!(names.len(), t.settings.len());
        assert_eq!(keys.len(), t.preferences.len());
        for s in t.settings.iter().map(|s| &s.section).chain(t.preferences.iter().map(|p| &p.section)) {
            assert!(t.sections.contains(s), "{s} is a section");
        }
        assert!(t.sections.iter().any(|s| s == PRESETS_SECTION));
        // Where this machine's renders go and its screen's latency stay its own.
        assert!(t.settings.iter().any(|s| s.name == "Output/Renders go to" && s.machine));
        assert!(t.settings.iter().any(|s| s.name == "Sound/Fade at sound joins" && !s.machine));
    }

    #[test]
    fn a_file_is_read_or_refused() {
        assert!(read("{\"hello\": 1}", "x").unwrap_err().to_string().contains("not an editbrain settings file"));
        assert!(read("nonsense", "x").unwrap_err().to_string().contains("is not a settings file"));
        let newer = json!({"format": FORMAT, "version": VERSION + 1}).to_string();
        assert!(read(&newer, "x").unwrap_err().to_string().contains("newer editbrain (version 2)"));
        assert!(read(&json!({"format": FORMAT, "version": 1}).to_string(), "x").is_ok());
    }

    #[test]
    fn sections_hold_the_engines_part_only() {
        let data = json!({"format": FORMAT, "version": 1,
            "preferences": {"renders.background": false, "shell.layout": {}, "transcribe.tools": "/x"},
            "engine": {"Sound/Fade at sound joins": 7.0, "Output/Renders go to": "/y", "Nothing/At all": 1},
            "render_presets": [{"name": "Mine"}]});
        let s = sections(&data);
        assert_eq!(s["Playback"]["preferences"], json!(["renders.background"]));
        assert_eq!(s["Sound"]["engine"], json!(["Sound/Fade at sound joins"]));
        assert_eq!(s[PRESETS_SECTION]["render_presets"], json!(true));
        // An interface's own preference, this machine's tools and where its renders go: in none.
        assert!(!s.values().any(|v| v.to_string().contains("shell.layout") || v.to_string().contains("transcribe.tools") || v.to_string().contains("Renders go to")));
        assert_eq!(order(&s), vec!["Playback", "Sound", PRESETS_SECTION]);
        assert_eq!(chosen(&s, &["Sound".into(), "Keyboard".into()]), vec!["Sound"]);
        assert_eq!(chosen(&s, &[]).len(), 3);
    }

    #[test]
    fn caps_there_and_back() {
        assert_eq!(caps_text(&[(2160, 12), (1080, 24)]), "2160:12, 1080:24");
        assert_eq!(parse_caps("2160:12; 1080:24,").unwrap(), vec![(1080, 24), (2160, 12)]);
        assert_eq!(parse_caps("").unwrap(), vec![]);
        assert!(parse_caps("tall:12").unwrap_err().to_string().contains("height:pictures a second"));
    }

    #[test]
    fn proxy_modes_as_the_choice_names_them() {
        assert_eq!(proxy_choice("off"), "originals");
        assert_eq!(proxy_choice("half-lb"), "half");
        assert_eq!(proxy_choice("auto"), "auto");
    }

    #[test]
    fn a_backup_is_a_file_not_there_yet() {
        let dir = std::env::temp_dir().join(format!("editbrain-settings-file-{}", std::process::id()));
        let t = platform::time::Local { year: 2026, month: 1, day: 31, hour: 14, minute: 5, second: 9, zone: String::new() };
        assert_eq!(made(&t), "2026-01-31 14:05");
        let first = backup_path(&dir, &t);
        assert_eq!(first.file_name().unwrap().to_str().unwrap(), "before import 2026-01-31 14-05-09.ebsettings");
        write(&first, &json!({"format": FORMAT})).unwrap();
        assert_eq!(backup_path(&dir, &t).file_name().unwrap().to_str().unwrap(), "before import 2026-01-31 14-05-09 (2).ebsettings");
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
