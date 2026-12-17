//! Broadcast WAV: where a sound recorder's file starts, from its `bext` chunk's time
//! reference (samples since midnight), and from its iXML the timecode rate and count the
//! recorder ran at and the name of each track. FFmpeg reads none of the iXML, so the
//! RIFF chunks are read here.

use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

use anyhow::Result;
use media::time::Rate;

/// Where a recording starts.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Start {
    /// Samples since midnight, at the file's own sample rate.
    pub samples: u64,
    pub sample_rate: u32,
    /// The timecode rate the recorder ran at, and whether it counted drop-frame.
    pub rate: Option<(Rate, bool)>,
}

impl Start {
    /// The start in 48 kHz samples since midnight, rounded to the nearest.
    pub fn samples_48k(&self) -> i64 {
        ((self.samples as u128 * 48_000 + self.sample_rate as u128 / 2) / self.sample_rate as u128) as i64
    }
}

/// What a WAV file's chunks say about it.
#[derive(Default)]
struct Chunks {
    sample_rate: Option<u32>,
    reference: Option<u64>,
    ixml: Option<String>,
    description: Option<String>,
}

/// The start of a WAV (RIFF, RF64 or BW64) file; None if it is not one or has no
/// time reference.
pub fn start(path: &Path) -> Result<Option<Start>> {
    let Some(c) = chunks(path)? else { return Ok(None) };
    Ok(match (c.reference, c.sample_rate) {
        (Some(samples), Some(sr)) if sr > 0 => Some(Start { samples, sample_rate: sr, rate: c.ixml.as_deref().and_then(ixml_rate) }),
        _ => None,
    })
}

/// Each track's name as the recorder gave it in its iXML track list, by channel from 0;
/// empty if it gave none or this is not a WAV file.
pub fn track_names(path: &Path) -> Result<Vec<(u32, String)>> {
    let Some(xml) = chunks(path)?.and_then(|c| c.ixml) else { return Ok(Vec::new()) };
    let mut out = Vec::new();
    for t in xml.split("<TRACK>").skip(1) {
        let t = &t[..t.find("</TRACK>").unwrap_or(t.len())];
        let (Some(i), Some(name)) = (tag(t, "CHANNEL_INDEX").and_then(|i| i.parse::<u32>().ok()), tag(t, "NAME")) else { continue };
        if i >= 1 && !name.is_empty() {
            out.push((i - 1, name));
        }
    }
    Ok(out)
}

/// The scene and the take the recorder was told as it rolled: (scene, take), either
/// empty when not given; None if the file says neither or is not a WAV file. From its
/// iXML (SCENE, TAKE), else from the lines of its description some recorders write
/// ("sSCENE=36A", "sTAKE=2").
pub fn slate(path: &Path) -> Result<Option<(String, String)>> {
    let Some(c) = chunks(path)? else { return Ok(None) };
    Ok(slate_of(c.ixml.as_deref(), c.description.as_deref()))
}

fn slate_of(ixml: Option<&str>, description: Option<&str>) -> Option<(String, String)> {
    let said = |k: &str| {
        ixml.and_then(|x| tag(x, k)).filter(|v| !v.is_empty()).or_else(|| {
            let key = format!("s{k}=");
            description?.lines().find_map(|l| l.trim().strip_prefix(key.as_str()).map(|v| v.trim().to_string())).filter(|v| !v.is_empty())
        })
    };
    let (scene, take) = (said("SCENE").unwrap_or_default(), said("TAKE").unwrap_or_default());
    (!scene.is_empty() || !take.is_empty()).then_some((scene, take))
}

fn tag(xml: &str, name: &str) -> Option<String> {
    let open = format!("<{name}>");
    let i = xml.find(&open)? + open.len();
    Some(xml[i..i + xml[i..].find('<')?].trim().to_string())
}

fn chunks(path: &Path) -> Result<Option<Chunks>> {
    let mut f = File::open(path)?;
    let mut head = [0u8; 12];
    if f.read_exact(&mut head).is_err() || !matches!(&head[..4], b"RIFF" | b"RF64" | b"BW64") || &head[8..12] != b"WAVE" {
        return Ok(None);
    }
    let len = f.metadata()?.len();
    let mut c = Chunks::default();
    let mut at = 12u64;
    while at + 8 <= len {
        f.seek(SeekFrom::Start(at))?;
        let mut h = [0u8; 8];
        f.read_exact(&mut h)?;
        let size = u32::from_le_bytes(h[4..8].try_into().expect("4 bytes")) as u64;
        let body = at + 8;
        match &h[..4] {
            b"fmt " if size >= 8 => {
                let mut b = [0u8; 8];
                f.read_exact(&mut b)?;
                c.sample_rate = Some(u32::from_le_bytes(b[4..8].try_into().expect("4 bytes")));
            }
            // Description 256, originator 32, reference 32, date 10, time 8: then the
            // time reference, low word first.
            b"bext" if size >= 346 => {
                let mut d = [0u8; 256];
                f.read_exact(&mut d)?;
                c.description = Some(String::from_utf8_lossy(&d).trim_end_matches('\0').to_string());
                f.seek(SeekFrom::Start(body + 338))?;
                let mut b = [0u8; 8];
                f.read_exact(&mut b)?;
                c.reference = Some(u64::from_le_bytes(b));
            }
            b"iXML" if size < 1 << 20 => {
                let mut b = vec![0u8; size as usize];
                f.read_exact(&mut b)?;
                c.ixml = Some(String::from_utf8_lossy(&b).into_owned());
            }
            // RF64's data size is in its ds64 chunk; the data chunk says 0xFFFFFFFF.
            b"data" if size == 0xFFFF_FFFF => break,
            _ => {}
        }
        at = body + size + (size & 1);
    }
    Ok(Some(c))
}

/// `<TIMECODE_RATE>24000/1001</TIMECODE_RATE>` and `<TIMECODE_FLAG>NDF</TIMECODE_FLAG>`.
fn ixml_rate(xml: &str) -> Option<(Rate, bool)> {
    let tag = |name: &str| tag(xml, name);
    let r = tag("TIMECODE_RATE")?;
    let (n, d) = r.split_once('/').unwrap_or((&r, "1"));
    let rate = Rate { num: n.trim().parse().ok()?, den: d.trim().parse().ok()? };
    (rate.num > 0 && rate.den > 0).then(|| (rate.reduced(), tag("TIMECODE_FLAG").is_some_and(|f| f.eq_ignore_ascii_case("DF"))))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_ixml_rate() {
        let x = "<BWFXML><SPEED><TIMECODE_RATE>30000/1001</TIMECODE_RATE><TIMECODE_FLAG>DF</TIMECODE_FLAG></SPEED></BWFXML>";
        assert_eq!(ixml_rate(x), Some((Rate { num: 30000, den: 1001 }, true)));
        assert_eq!(ixml_rate("<TIMECODE_RATE>25</TIMECODE_RATE>"), Some((Rate { num: 25, den: 1 }, false)));
        assert_eq!(ixml_rate("<BWFXML/>"), None);
    }

    #[test]
    fn reads_track_names() {
        let x = "<TRACK_LIST><TRACK_COUNT>2</TRACK_COUNT><TRACK><CHANNEL_INDEX>1</CHANNEL_INDEX><INTERLEAVE_INDEX>1</INTERLEAVE_INDEX>\
                 <NAME>Boom</NAME></TRACK><TRACK><CHANNEL_INDEX>2</CHANNEL_INDEX><NAME>Lav 1</NAME></TRACK></TRACK_LIST>";
        let names: Vec<(u32, String)> = x
            .split("<TRACK>")
            .skip(1)
            .filter_map(|t| Some((tag(t, "CHANNEL_INDEX")?.parse::<u32>().ok()? - 1, tag(t, "NAME")?)))
            .collect();
        assert_eq!(names, vec![(0, "Boom".into()), (1, "Lav 1".into())]);
    }

    #[test]
    fn reads_the_slate() {
        let x = "<BWFXML><PROJECT>Kin</PROJECT><SCENE>2A/5</SCENE><TAKE>3</TAKE></BWFXML>";
        assert_eq!(slate_of(Some(x), None), Some(("2A/5".into(), "3".into())));
        assert_eq!(slate_of(Some("<BWFXML><SCENE></SCENE></BWFXML>"), Some("sSCENE=36A\r\nsTAKE=2\r\nsNOTE=good")), Some(("36A".into(), "2".into())));
        assert_eq!(slate_of(Some("<BWFXML><TAKE>4</TAKE></BWFXML>"), None), Some((String::new(), "4".into())));
        assert_eq!(slate_of(Some("<BWFXML/>"), Some("a note")), None);
        assert_eq!(slate_of(None, None), None);
    }

    #[test]
    fn converts_to_48k() {
        let s = Start { samples: 96_001, sample_rate: 96_000, rate: None };
        assert_eq!(s.samples_48k(), 48_001);
        let s = Start { samples: 44_100 * 3600, sample_rate: 44_100, rate: None };
        assert_eq!(s.samples_48k(), 48_000 * 3600);
    }
}
