//! What camera made a file, and what it recorded the picture as when it says so: from
//! the file's own tags and, for Sony, the clip's XML sidecar (C0001.MP4 beside
//! C0001M01.XML). A camera's log curve is only taken from what the file says, never
//! guessed from the camera alone: the same camera records Rec. 709 too.

use std::path::Path;

use color::ColorSpace;
use serde::{Deserialize, Serialize};

use crate::probe::Probe;

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Camera {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub make: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub model: Option<String>,
    /// The log color space it recorded ([`ColorSpace::id`]), when the file says.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub log: Option<String>,
}

impl Camera {
    pub fn is_empty(&self) -> bool {
        *self == Camera::default()
    }
}

const MAKES: [&str; 4] = ["com.apple.quicktime.make", "make", "manufacturer", "com.android.manufacturer"];
const MODELS: [&str; 4] = ["com.apple.quicktime.model", "model", "model_name", "com.android.model"];

pub fn camera(p: &Probe, src: &Path) -> Camera {
    let tag = |keys: &[&str]| keys.iter().find_map(|k| p.tags.iter().find(|(t, v)| t.eq_ignore_ascii_case(k) && !v.trim().is_empty()).map(|(_, v)| v.trim().to_string()));
    let mut c = Camera { make: tag(&MAKES), model: tag(&MODELS), log: None };
    if c.make.is_none() && p.tags.iter().any(|(k, v)| (k == "encoder" || k == "handler_name") && v.starts_with("DJI")) {
        c.make = Some("DJI".into());
    }
    if let Some(xml) = sidecar(src) {
        let attr = |name: &str| xml_item(&xml, name);
        if let Some(gamma) = attr("CaptureGammaEquation") {
            c.log = log_named(&format!("{gamma} {}", attr("CaptureColorPrimaries").unwrap_or_default())).map(|s| s.id().to_string());
        }
        c.make = c.make.or_else(|| xml_attr(&xml, "Device", "manufacturer"));
        c.model = c.model.or_else(|| xml_attr(&xml, "Device", "modelName"));
    }
    if c.log.is_none() {
        c.log = p.tags.values().find_map(|v| log_named(v)).map(|s| s.id().to_string());
    }
    c
}

/// The log space a tag's text names ("S-Log3", "s-log3-cine", "V-Log", "Canon Log 3",
/// "LogC4", "Apple Log", "D-Log", "F-Log2"), if any.
pub fn log_named(text: &str) -> Option<ColorSpace> {
    let t: String = text.chars().filter(|c| c.is_ascii_alphanumeric()).collect::<String>().to_ascii_lowercase();
    let has = |s: &str| t.contains(s);
    Some(if has("slog3") {
        // S-Gamut3.Cine unless the plain S-Gamut3 is named.
        if has("sgamut3") && !has("sgamut3cine") && !has("slog3cine") { ColorSpace::SLog3SGamut3 } else { ColorSpace::SLog3SGamut3Cine }
    } else if has("vlog") {
        ColorSpace::VLogVGamut
    } else if has("canonlog3") || has("clog3") {
        ColorSpace::CLog3CinemaGamut
    } else if has("canonlog2") || has("clog2") {
        ColorSpace::CLog2CinemaGamut
    } else if has("logc4") {
        ColorSpace::LogC4Awg4
    } else if has("logc") {
        ColorSpace::LogC3Awg3
    } else if has("applelog") {
        ColorSpace::AppleLog
    } else if has("dlog") && !has("dlogm") {
        ColorSpace::DLogDGamut
    } else if has("log3g10") {
        ColorSpace::Log3G10RedWideGamut
    } else if has("blackmagicdesignfilm") || has("bmdfilm") {
        ColorSpace::BmdFilm5WideGamut
    } else if has("flog2c") {
        ColorSpace::FLog2CFGamutC
    } else if has("flog2") {
        ColorSpace::FLog2FGamut
    } else if has("flog") {
        ColorSpace::FLogFGamut
    } else {
        return None;
    })
}

/// A Sony clip's metadata file beside it, if there is one.
fn sidecar(src: &Path) -> Option<String> {
    let stem = src.file_stem()?.to_str()?;
    let dir = src.parent()?;
    ["M01.XML", "M01.xml"].iter().find_map(|end| std::fs::read_to_string(dir.join(format!("{stem}{end}"))).ok())
}

/// `<Item name="NAME" value="..."/>`'s value.
fn xml_item(xml: &str, name: &str) -> Option<String> {
    let at = xml.find(&format!("name=\"{name}\""))?;
    let start = xml[..at].rfind('<')?;
    let end = at + xml[at..].find('>')?;
    attr_in(&xml[start..end], "value")
}

/// `<TAG ... NAME="..."`'s value.
fn xml_attr(xml: &str, tag: &str, name: &str) -> Option<String> {
    let start = xml.find(&format!("<{tag} "))?;
    let end = start + xml[start..].find('>')?;
    attr_in(&xml[start..end], name)
}

fn attr_in(element: &str, name: &str) -> Option<String> {
    let key = format!("{name}=\"");
    let at = element.find(&key)? + key.len();
    let len = element[at..].find('"')?;
    Some(element[at..at + len].to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn log_curves_by_their_names() {
        let id = |s: &str| log_named(s).map(|c| c.id());
        assert_eq!(id("s-log3-cine"), Some("slog3-sgamut3cine"));
        assert_eq!(id("s-log3 s-gamut3"), Some("slog3-sgamut3"));
        assert_eq!(id("s-log3 s-gamut3-cine"), Some("slog3-sgamut3cine"));
        assert_eq!(id("V-Log"), Some("vlog-vgamut"));
        assert_eq!(id("Canon Log 3"), Some("clog3-cinemagamut"));
        assert_eq!(id("LogC4"), Some("logc4-awg4"));
        assert_eq!(id("Log C"), Some("logc3-awg3"));
        assert_eq!(id("Apple Log"), Some("applelog"));
        assert_eq!(id("D-Log"), Some("dlog-dgamut"));
        assert_eq!(id("D-Log M"), None);
        assert_eq!(id("F-Log2"), Some("flog2-fgamut"));
        assert_eq!(id("Lavf61.7.100"), None);
        assert_eq!(id("rec709"), None);
    }

    #[test]
    fn a_sony_sidecar_says_its_gamma_and_camera() {
        let dir = std::env::temp_dir().join(format!("camera-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let clip = dir.join("C0001.MP4");
        std::fs::write(
            dir.join("C0001M01.XML"),
            r#"<NonRealTimeMeta><Device manufacturer="Sony" modelName="ILME-FX3" serialNo="1"/>
<AcquisitionRecord><Group name="CameraUnitMetadataSet"><Item name="CaptureGammaEquation" value="s-log3-cine"/>
<Item name="CaptureColorPrimaries" value="s-gamut3-cine"/></Group></AcquisitionRecord></NonRealTimeMeta>"#,
        )
        .unwrap();
        let p = Probe { format: String::new(), video: None, audio: Vec::new(), timecode: None, reel: None, tags: Default::default(), duration: None };
        let c = camera(&p, &clip);
        std::fs::remove_dir_all(&dir).unwrap();
        assert_eq!(c, Camera { make: Some("Sony".into()), model: Some("ILME-FX3".into()), log: Some("slog3-sgamut3cine".into()) });
        let mut p = p;
        p.tags.insert("com.apple.quicktime.make".into(), "Apple".into());
        p.tags.insert("com.apple.quicktime.model".into(), "iPhone 15 Pro".into());
        assert_eq!(camera(&p, &clip), Camera { make: Some("Apple".into()), model: Some("iPhone 15 Pro".into()), log: None });
    }
}
