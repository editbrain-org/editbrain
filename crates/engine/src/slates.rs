//! How a clip's name is read as a slate: its scene, its setup and its take. Productions
//! slate differently, so the reading is the project's own setting (`PROP`), and a
//! project without one goes by this machine's default (`DEFAULT`):
//!
//! - "us": the setup is the scene and a letter. "36A-4b" is scene 36, setup 36A, take 4;
//!   with an episode, "3-12G_2" is scene 3-12, setup 3-12G, take 2.
//! - "uk": slates are numbered on their own. "2A_4_1" is scene 2A, slate 4, take 1, and
//!   its setup, the slate, is "2A_4". A name that is not three parts is read as "us".
//! - "pattern": the production's own, written with {scene}, {setup} (a setup's letters),
//!   {slate} (a slate's number), {take} and {any} (anything, not kept), the rest standing
//!   for itself: "{scene}_{slate}_{take}", "S{scene} T{take}", "{any}-{scene}{setup}-{take}".
//!   A name the pattern does not fit is read as "us".
//!
//! Whatever the style, what follows the slate in brackets ("(synced)") is not read.
//!
//! The reading in use is kept for the whole engine (`current`): the controller sets it
//! from the open project and the machine's default before each command and query, so
//! the places that read a name (the Page's setups, scenes, performances, the sync map)
//! need not each be handed the project.

use text::tx;
use std::sync::{Arc, LazyLock, RwLock};

use anyhow::{Result, bail, ensure};
use regex::Regex;

/// The project's property: {"style": "us" | "uk" | "pattern", "pattern": "…"}.
pub const PROP: &str = "editbrain.slates";
/// The machine's preference: the style of a project that has not set its own.
pub const DEFAULT: &str = "slates.default";
pub const STYLES: [&str; 3] = ["us", "uk", "pattern"];

#[derive(Clone, Debug)]
pub enum Style {
    Us,
    Uk,
    Pattern(Regex),
}

#[derive(Clone, Debug)]
pub struct Slates {
    pub style: Style,
}

impl Default for Slates {
    fn default() -> Self {
        Slates { style: Style::Us }
    }
}

/// A clip's name without what was added after its slate: "2A_4_1 (synced)" is "2A_4_1".
pub fn slated_name(name: &str) -> &str {
    let mut n = name.trim();
    while n.ends_with(')') {
        match n.rfind('(') {
            Some(at) if at > 0 => n = n[..at].trim_end(),
            _ => break,
        }
    }
    n
}

/// A pattern as the regular expression it stands for. Refused, saying why, when it
/// names no {take}, neither {scene} nor {slate}, a part twice, or a part there is not.
pub fn pattern(text: &str) -> Result<Regex> {
    let text = text.trim();
    ensure!(!text.is_empty(), tx!("the pattern is empty: write it with {{scene}}, {{setup}} or {{slate}}, and {{take}}"));
    let (mut out, mut rest, mut seen) = (String::from(r"^\s*"), text, Vec::new());
    while !rest.is_empty() {
        if let Some(after) = rest.strip_prefix('{') {
            let Some(end) = after.find('}') else { bail!(tx!("the pattern has a {{ with no }} after it")) };
            let part = &after[..end];
            out += match part {
                "scene" => r"(?P<scene>[A-Za-z]?\d+[A-Za-z]*?)",
                "setup" => r"(?P<setup>[A-Za-z]*)",
                "slate" => r"(?P<slate>\d+[A-Za-z]?)",
                "take" => r"(?P<take>\d+)(?P<takeletters>[A-Za-z]{0,3})",
                "any" => r".*?",
                other => bail!(tx!("the pattern has {{{other}}}: its parts are {{scene}}, {{setup}}, {{slate}}, {{take}} and {{any}}")),
            };
            if part != "any" {
                ensure!(!seen.contains(&part), tx!("the pattern has {{{part}}} twice"));
                seen.push(part);
            }
            rest = &after[end + 1..];
        } else {
            let c = rest.chars().next().expect("not empty");
            out += &regex::escape(&c.to_string());
            rest = &rest[c.len_utf8()..];
        }
    }
    ensure!(seen.contains(&"take"), tx!("the pattern has no {{take}}"));
    ensure!(seen.contains(&"scene") || seen.contains(&"slate"), tx!("the pattern has neither {{scene}} nor {{slate}}"));
    Ok(Regex::new(&out)?)
}

/// The reading a project's property and the machine's default make. A style or a
/// pattern that cannot be read is refused: `of` falls back, `set` says why.
pub fn parse(prop: Option<&serde_json::Value>, default: &str) -> Result<Slates> {
    let style = prop.and_then(|p| p["style"].as_str()).filter(|s| !s.is_empty()).unwrap_or(default);
    Ok(Slates {
        style: match style {
            "" | "us" => Style::Us,
            "uk" => Style::Uk,
            "pattern" => Style::Pattern(pattern(prop.and_then(|p| p["pattern"].as_str()).unwrap_or(""))?),
            other => bail!(tx!("slates are \"us\", \"uk\" or \"pattern\", not \"{other}\"")),
        },
    })
}

impl Slates {
    /// (scene, setup, take) of a clip's name; with no slate read: the name for scene
    /// and setup, take "". The take is its number alone ("4b" is "4").
    pub fn read(&self, name: &str) -> (String, String, String) {
        let name = slated_name(name);
        match self.own(name) {
            Some((scene, setup, take, _)) => (scene, setup, take),
            None => us(name),
        }
    }

    /// (setup, take as written) for the Page's columns ("3PU" stays "3PU"), where this
    /// style reads the name its own way; None for a name read as "us".
    pub fn page(&self, name: &str) -> Option<(String, String)> {
        self.own(slated_name(name)).map(|(_, setup, take, letters)| (setup, take + &letters))
    }

    /// (scene, setup, take, the take's letters) where the style's own reading fits.
    fn own(&self, name: &str) -> Option<(String, String, String, String)> {
        static UK: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^\s*([A-Za-z]?\d+[A-Za-z]*)[-_ ](\d+[A-Za-z]?)[-_ ](\d+)([A-Za-z]{0,3})").expect("the slate pattern"));
        match &self.style {
            Style::Us => None,
            Style::Uk => {
                let m = UK.captures(name)?;
                let scene = m[1].to_uppercase();
                Some((scene.clone(), format!("{scene}_{}", m[2].to_uppercase()), m[3].to_string(), m[4].to_string()))
            }
            Style::Pattern(p) => {
                let m = p.captures(name)?;
                let part = |k: &str| m.name(k).map(|x| x.as_str().to_uppercase()).unwrap_or_default();
                let (scene, letters, slate) = (part("scene"), part("setup"), part("slate"));
                let setup = match (scene.is_empty(), slate.is_empty()) {
                    (_, true) => format!("{scene}{letters}"),
                    (true, false) => slate,
                    (false, false) => format!("{scene}{letters}_{slate}"),
                };
                let scene = if scene.is_empty() { setup.clone() } else { scene };
                Some((scene, setup, m["take"].to_string(), m.name("takeletters").map(|x| x.as_str().to_string()).unwrap_or_default()))
            }
        }
    }
}

/// The "us" reading.
fn us(name: &str) -> (String, String, String) {
    // An episode's first: "3-12G_2" is episode 3, scene 12, setup G, take 2. Read as a
    // scene alone, every take of episode 3 would be in "this scene".
    static EPISODE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^\s*(\d+)-([A-Za-z]?\d+)([A-Za-z]*)\s*[-_ ]\s*(\d+)").expect("the slate pattern"));
    static PLAIN: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^\s*([A-Za-z]?\d+)([A-Za-z]*)\s*[-_ ]\s*(\d+)").expect("the slate pattern"));
    if let Some(m) = EPISODE.captures(name) {
        let scene = format!("{}-{}", &m[1], m[2].to_uppercase());
        return (scene.clone(), scene + &m[3].to_uppercase(), m[4].to_string());
    }
    if let Some(m) = PLAIN.captures(name) {
        let scene = m[1].to_uppercase();
        return (scene.clone(), scene + &m[2].to_uppercase(), m[3].to_string());
    }
    let n = name.trim().to_string();
    (n.clone(), n, String::new())
}

static CURRENT: LazyLock<RwLock<(String, Arc<Slates>)>> = LazyLock::new(|| RwLock::new((String::new(), Arc::new(Slates::default()))));

/// The reading in use.
pub fn current() -> Arc<Slates> {
    CURRENT.read().expect("the slates").1.clone()
}

/// The reading in use set from the open project's property (as JSON text, "" for none
/// or no project) and the machine's default. One that cannot be read (a property
/// written by hand) leaves the default's.
pub fn of(prop: &str, default: &str) {
    let key = format!("{default}\n{prop}");
    if CURRENT.read().expect("the slates").0 == key {
        return;
    }
    let value: Option<serde_json::Value> = serde_json::from_str(prop).ok();
    let read = parse(value.as_ref(), default).or_else(|_| parse(None, default)).unwrap_or_default();
    *CURRENT.write().expect("the slates") = (key, Arc::new(read));
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn three(a: &str, b: &str, c: &str) -> (String, String, String) {
        (a.into(), b.into(), c.into())
    }

    #[test]
    fn styles() {
        let us = Slates::default();
        assert_eq!(us.read("36A-4b"), three("36", "36A", "4"));
        assert_eq!(us.read("36A-2 (synced) (1)"), three("36", "36A", "2"));
        assert_eq!(us.read("3-12G_2"), three("3-12", "3-12G", "2"));
        assert_eq!(us.page("36A-2"), None);
        assert_eq!(slated_name("(untitled)"), "(untitled)");

        let uk = parse(None, "uk").unwrap();
        assert_eq!(uk.read("2A_4_1 (synced)"), three("2A", "2A_4", "1"));
        assert_eq!(uk.read("2A_4_3PU"), three("2A", "2A_4", "3"));
        assert_eq!(uk.page("2A_4_3PU (synced)"), Some(("2A_4".into(), "3PU".into())));
        assert_eq!(uk.read("12 3 2"), three("12", "12_3", "2"));
        assert_eq!(uk.read("36A-2"), three("36", "36A", "2")); // two parts: as "us"
        assert_eq!(uk.page("wild track"), None);

        // The project's own over the machine's default.
        assert!(matches!(parse(Some(&json!({"style": "us"})), "uk").unwrap().style, Style::Us));
        assert!(matches!(parse(Some(&json!({})), "uk").unwrap().style, Style::Uk));
        assert!(parse(Some(&json!({"style": "french"})), "us").is_err());
    }

    #[test]
    fn patterns() {
        let p = |text: &str| parse(Some(&json!({"style": "pattern", "pattern": text})), "us").unwrap();
        assert_eq!(p("{scene}_{slate}_{take}").read("2a_4_1 (synced)"), three("2A", "2A_4", "1"));
        assert_eq!(p("S{scene} T{take}").read("S12 T3b"), three("12", "12", "3"));
        assert_eq!(p("S{scene} T{take}").page("S12 T3b"), Some(("12".into(), "3b".into())));
        assert_eq!(p("{any}-{scene}{setup}-{take}").read("KF-36A-2"), three("36", "36A", "2"));
        assert_eq!(p("Slate {slate} Take {take}").read("Slate 41 Take 2"), three("41", "41", "2"));
        assert_eq!(p("{scene}.{take}").read("12x3"), three("12x3", "12x3", "")); // the dot is a dot
        assert_eq!(p("{scene}_{slate}_{take}").read("36A-2"), three("36", "36A", "2")); // does not fit: as "us"
        for bad in ["", "{scene}", "{take}", "{scene}{take}{take}", "{scene}_{tk}", "{scene}_{take"] {
            assert!(pattern(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn in_use() {
        // Other tests read the default; this one alone sets it, and sets it back.
        of(r#"{"style": "pattern", "pattern": "{nothing}"}"#, "us");
        assert!(matches!(current().style, Style::Us));
        of("", "us");
        assert!(matches!(current().style, Style::Us));
    }
}
