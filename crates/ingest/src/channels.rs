//! Each sound track's channel role: which speaker its channel was meant for, by FFmpeg's
//! channel names (FL, FR, FC, LFE, SL, SR...), from its stream's channel layout, and
//! the name a sound recorder gave it. Tracks stay mono, as Avid keeps them; the role
//! only says how a track is panned by default. A mono stream has no role: it is panned
//! where its track is. Nor do a production recorder's tracks (a file with an iXML track
//! list): they are microphones, whatever channel mask the file carries, named but not
//! placed; a stereo pair among them is given its roles on the clip.

use std::collections::HashMap;
use std::process::Command;
use std::sync::OnceLock;

use serde::{Deserialize, Serialize};

use crate::probe::Probe;

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Channel {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub role: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
}

/// FFmpeg's layouts by name, as `ffmpeg -layouts` lists them ("5.1(side)" ->
/// FL FR FC LFE SL SR), and its single channel names.
fn layouts() -> &'static (HashMap<String, Vec<String>>, Vec<String>) {
    static L: OnceLock<(HashMap<String, Vec<String>>, Vec<String>)> = OnceLock::new();
    L.get_or_init(|| {
        let out = Command::new("ffmpeg").args(["-hide_banner", "-layouts"]).output().map(|o| String::from_utf8_lossy(&o.stdout).into_owned()).unwrap_or_default();
        let (mut named, mut single) = (HashMap::new(), Vec::new());
        let mut in_layouts = false;
        for l in out.lines() {
            if l.starts_with("Standard channel layouts") {
                in_layouts = true;
                continue;
            }
            let mut w = l.split_whitespace();
            let (Some(name), Some(rest)) = (w.next(), w.next()) else { continue };
            if name == "NAME" {
                continue;
            }
            if in_layouts {
                named.insert(name.to_string(), rest.split('+').map(String::from).collect());
            } else if name.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit()) {
                single.push(name.to_string());
            }
        }
        (named, single)
    })
}

/// The channels a layout holds, in order; None for a mono stream, or a layout that does
/// not say (an unnamed count of channels) or does not match the stream's count.
pub fn decompose(layout: &str, channels: u32) -> Option<Vec<String>> {
    if layout.is_empty() || layout == "mono" {
        return None;
    }
    let (named, single) = layouts();
    let got: Vec<String> = if let Some(l) = named.get(layout) {
        l.clone()
    } else if layout.split('+').all(|c| single.iter().any(|s| s == c)) {
        layout.split('+').map(String::from).collect()
    } else {
        return None;
    };
    (got.len() == channels as usize).then_some(got)
}

/// The role and name of each output track, made from (stream, channel) of `p` in turn;
/// `names` are a recorder's names by channel of its one stream, and with them no
/// track gets a role.
pub fn of(p: &Probe, audio: &[(u32, u32)], names: &[(u32, String)]) -> Vec<Channel> {
    let one_stream = p.audio.len() == 1;
    let recorder = one_stream && !names.is_empty();
    audio
        .iter()
        .map(|&(s, ch)| {
            let stream = p.audio.iter().find(|a| a.index == s);
            let role = (!recorder).then(|| stream.and_then(|a| decompose(&a.layout, a.channels)).and_then(|r| r.get(ch as usize).cloned())).flatten();
            let name = one_stream.then(|| names.iter().find(|(c, _)| *c == ch).map(|(_, n)| n.clone())).flatten();
            Channel { role, name }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn layouts_decompose() {
        assert_eq!(decompose("stereo", 2), Some(vec!["FL".into(), "FR".into()]));
        assert_eq!(decompose("5.1(side)", 6).map(|r| r.join(" ")), Some("FL FR FC LFE SL SR".into()));
        assert_eq!(decompose("FL", 1), Some(vec!["FL".into()]));
        assert_eq!(decompose("mono", 1), None);
        assert_eq!(decompose("6 channels", 6), None);
        assert_eq!(decompose("stereo", 6), None);
    }
}
