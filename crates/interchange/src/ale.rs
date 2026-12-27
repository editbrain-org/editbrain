//! Avid Log Exchange (.ale): a table of clips, one a row, that Avid, Resolve and others
//! read to make or to describe master clips. Sent beside an EDL, it gives the clips of
//! a cut their names, tapes, whole lengths and source files.
//!
//! Three parts, each headed by its name on a line: Heading (FIELD_DELIM TABS, the
//! video format, the audio format, FPS), Column (the columns' names, tab between) and
//! Data (a row a clip, tab between). Name, Tape, Start, End, Duration and Tracks are the
//! columns every reader knows; any others are carried as they are.

use text::tx;
use std::collections::BTreeMap;

use anyhow::{Result, bail, ensure};

use crate::timecode;
use crate::{Kind, Rate, Report, Timeline};

/// A log: its heading's fields in order, its columns, and a row a clip.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Ale {
    pub heading: Vec<(String, String)>,
    pub columns: Vec<String>,
    pub rows: Vec<Vec<String>>,
}

impl Ale {
    /// Row `row`'s value in column `name` (as readers match them: any case).
    pub fn value(&self, row: usize, name: &str) -> Option<&str> {
        let i = self.columns.iter().position(|c| c.eq_ignore_ascii_case(name))?;
        self.rows.get(row)?.get(i).map(String::as_str)
    }

    /// Its FPS as a rate, if it says one.
    pub fn rate(&self) -> Option<Rate> {
        let v = &self.heading.iter().find(|(k, _)| k.eq_ignore_ascii_case("FPS"))?.1;
        v.trim().parse::<f64>().ok().filter(|r| *r > 0.0).map(Rate::from_f64)
    }
}

/// FPS as an ALE writes it: "23.976", "29.97", "24".
fn fps_text(rate: Rate) -> String {
    if rate.den == 1 {
        return rate.num.to_string();
    }
    let f = rate.fps();
    let three = format!("{f:.3}");
    // 29.970 and 59.940 are written with two places.
    three.strip_suffix('0').map(String::from).unwrap_or(three)
}

/// The video format Avid's heading names for a frame height.
fn video_format(height: Option<i64>) -> &'static str {
    match height {
        Some(h) if h <= 486 => "NTSC",
        Some(576) => "PAL",
        Some(720) => "720",
        Some(1080) | None => "1080",
        Some(_) => "CUSTOM",
    }
}

/// A cell: tabs and line ends cannot be in one.
fn cell(s: &str) -> String {
    s.replace(['\t', '\r', '\n'], " ")
}

pub fn write(ale: &Ale) -> String {
    let mut out = String::from("Heading\r\n");
    for (k, v) in &ale.heading {
        out.push_str(&format!("{}\t{}\r\n", cell(k), cell(v)));
    }
    out.push_str("\r\nColumn\r\n");
    out.push_str(&ale.columns.iter().map(|c| cell(c)).collect::<Vec<_>>().join("\t"));
    out.push_str("\r\n\r\nData\r\n");
    for r in &ale.rows {
        out.push_str(&r.iter().map(|c| cell(c)).collect::<Vec<_>>().join("\t"));
        out.push_str("\r\n");
    }
    out
}

pub fn read(text: &str) -> Result<Ale> {
    let mut ale = Ale::default();
    let mut part = "";
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    for line in text.lines() {
        let line = line.trim_end_matches('\r');
        match line.trim() {
            "Heading" | "Column" | "Data" if part != "Data" || line.trim() != "Data" => {
                // A part's name alone on a line starts it (a data row is never one word
                // that is a part's name, but only after Data could it be mistaken).
                if part != "Data" {
                    part = match line.trim() {
                        "Heading" => "Heading",
                        "Column" => "Column",
                        _ => "Data",
                    };
                    continue;
                }
            }
            _ => {}
        }
        match part {
            "Heading" if !line.trim().is_empty() => {
                let (k, v) = line.split_once('\t').unwrap_or((line, ""));
                ale.heading.push((k.trim().to_string(), v.trim().to_string()));
            }
            "Column" if !line.trim().is_empty() && ale.columns.is_empty() => {
                ale.columns = line.split('\t').map(|c| c.trim().to_string()).collect();
                // A tab after the last name is common: no column of no name at the end.
                while ale.columns.last().is_some_and(String::is_empty) {
                    ale.columns.pop();
                }
            }
            "Data" if !line.trim().is_empty() => {
                let mut row: Vec<String> = line.split('\t').map(|c| c.trim().to_string()).collect();
                row.resize(ale.columns.len().max(row.len()), String::new());
                row.truncate(ale.columns.len());
                ale.rows.push(row);
            }
            "" if !line.trim().is_empty() => bail!(tx!("not an ALE: it starts with {start:?}, not Heading", start = line.chars().take(40).collect::<String>())),
            _ => {}
        }
    }
    ensure!(part == "Data", tx!("not an ALE: no Data part"));
    ensure!(!ale.columns.is_empty(), tx!("not an ALE: no columns"));
    if let Some(d) = ale.heading.iter().find(|(k, _)| k.eq_ignore_ascii_case("FIELD_DELIM")) {
        ensure!(d.1.eq_ignore_ascii_case("TABS"), tx!("an ALE delimited by {delimiter:?}: only TABS is read", delimiter = d.1));
    }
    Ok(ale)
}

/// The log of a cut's clips: each piece of media the cut uses, once, with what there
/// is of it (its whole length where that is known, else from the first frame used to
/// the last) and which tracks it has.
pub fn from_timeline(tl: &Timeline, drop: bool) -> (Ale, Report) {
    let mut report = Report::default();
    struct Row {
        name: String,
        tape: String,
        file: String,
        rate: Rate,
        from: i64,
        to: i64,
        video: bool,
        audio: std::collections::BTreeSet<usize>,
    }
    let mut rows: Vec<Row> = Vec::new();
    let mut by: BTreeMap<String, usize> = BTreeMap::new();
    for t in &tl.tracks {
        for c in &t.clips {
            let m = &c.media;
            let Some(file) = m.path.clone().or_else(|| m.reel.clone()).or_else(|| (!m.name.is_empty()).then(|| m.name.clone())) else {
                report.add("Clips with no media left out of the log", crate::place(tl, &t.name, c.start));
                continue;
            };
            let speed = c.speed.unwrap_or(1.0).abs().max(1e-6);
            let used = (c.source_in, c.source_in + (c.dur as f64 * speed).round() as i64);
            let (from, to) = match m.available {
                Some((start, len)) if len > 0 => (start, start + len),
                _ => used,
            };
            let i = *by.entry(file.clone()).or_insert_with(|| {
                rows.push(Row { name: m.name.clone(), tape: m.reel.clone().unwrap_or_default(), file: m.path.clone().unwrap_or_default(), rate: m.rate, from, to, video: false, audio: Default::default() });
                rows.len() - 1
            });
            let r = &mut rows[i];
            (r.from, r.to) = (r.from.min(from), r.to.max(to));
            // "A2" of the media's own tracks; a sound clip that does not say is its first.
            let n = m.track.as_deref().and_then(|t| t.trim_start_matches(|ch: char| !ch.is_ascii_digit()).parse::<usize>().ok()).unwrap_or(1);
            match (t.kind, m.track.as_deref()) {
                (Kind::Video, _) => r.video = true,
                (Kind::Audio, _) => {
                    r.audio.insert(n);
                }
            }
        }
    }
    let height = tl.metadata["editbrain"]["size"][1].as_i64();
    let mut ale = Ale {
        heading: vec![
            ("FIELD_DELIM".into(), "TABS".into()),
            ("VIDEO_FORMAT".into(), video_format(height).into()),
            ("AUDIO_FORMAT".into(), "48khz".into()),
            ("FPS".into(), fps_text(tl.rate)),
        ],
        columns: ["Name", "Tape", "Start", "End", "Duration", "Tracks", "FPS", "Source File"].map(String::from).to_vec(),
        rows: Vec::new(),
    };
    for r in rows {
        if r.rate != tl.rate {
            report.add(format!("Clips at another rate than the cut's {} are logged at their own (the FPS column says which)", fps_text(tl.rate)), r.name.clone());
        }
        let drop = drop && timecode::can_drop(r.rate);
        let (a, b) = (r.rate.frames(r.from), r.rate.frames(r.to));
        let mut tracks = String::new();
        if r.video {
            tracks.push('V');
        }
        for n in &r.audio {
            tracks.push_str(&format!("A{n}"));
        }
        let name = std::path::Path::new(&r.file).file_name().map(|f| f.to_string_lossy().into_owned()).unwrap_or_default();
        ale.rows.push(vec![r.name, r.tape, timecode::format(a, r.rate, drop), timecode::format(b, r.rate, drop), timecode::format(b - a, r.rate, false), tracks, fps_text(r.rate), name]);
    }
    (ale, report)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Clip, FLICKS, Media, Track};
    use serde_json::json;

    fn clip(name: &str, start: i64, dur: i64, source_in: i64, track: Option<&str>, rate: Rate) -> Clip {
        Clip {
            name: name.into(),
            start,
            dur,
            source_in,
            media: Media { name: name.into(), path: Some(format!("/media/{name}.mov")), reel: Some(format!("{name}_TAPE")), track: track.map(String::from), rate, available: Some((rate.flicks(86400), rate.flicks(480))), metadata: json!({}) },
            transition: None,
            transition_out: None,
            markers: vec![],
            enabled: true,
            speed: None,
            metadata: json!({}),
        }
    }

    #[test]
    fn a_cuts_clips_are_logged_once_each_with_their_tracks() {
        let r = Rate::new(24000, 1001);
        let tl = Timeline {
            name: "cut".into(),
            rate: r,
            start: 3600 * FLICKS,
            tracks: vec![
                Track { name: "V1".into(), kind: Kind::Video, clips: vec![clip("A001", 0, 2 * FLICKS, 3602 * FLICKS, Some("V1"), r), clip("B002", 2 * FLICKS, FLICKS, 3601 * FLICKS, Some("V1"), r), clip("A001", 3 * FLICKS, FLICKS, 3610 * FLICKS, Some("V1"), r)], metadata: json!({}) },
                Track { name: "A1".into(), kind: Kind::Audio, clips: vec![clip("A001", 0, 2 * FLICKS, 3602 * FLICKS, Some("A1"), r)], metadata: json!({}) },
                Track { name: "A2".into(), kind: Kind::Audio, clips: vec![clip("A001", 0, 2 * FLICKS, 3602 * FLICKS, Some("A2"), r)], metadata: json!({}) },
            ],
            markers: vec![],
            metadata: json!({"editbrain": {"size": [1920, 1080]}}),
        };
        let (ale, report) = from_timeline(&tl, false);
        assert!(report.is_empty(), "{report:?}");
        assert_eq!(ale.rows.len(), 2);
        assert_eq!(ale.value(0, "name"), Some("A001"));
        assert_eq!(ale.value(0, "Tape"), Some("A001_TAPE"));
        assert_eq!(ale.value(0, "Tracks"), Some("VA1A2"));
        assert_eq!(ale.value(1, "Tracks"), Some("V"));
        assert_eq!(ale.value(0, "Source File"), Some("A001.mov"));
        // The whole of what there is, not the stretches used: 480 frames from 01:00:00:00.
        assert_eq!(ale.value(0, "Start"), Some("01:00:00:00"));
        assert_eq!(ale.value(0, "End"), Some("01:00:20:00"));
        assert_eq!(ale.value(0, "Duration"), Some("00:00:20:00"));
        assert_eq!(ale.rate(), Some(r));
        let text = write(&ale);
        assert!(text.starts_with("Heading\r\nFIELD_DELIM\tTABS\r\nVIDEO_FORMAT\t1080\r\nAUDIO_FORMAT\t48khz\r\nFPS\t23.976\r\n\r\nColumn\r\nName\tTape\tStart\tEnd\tDuration\tTracks\tFPS\tSource File\r\n\r\nData\r\nA001\t"), "{text}");
        assert_eq!(read(&text).unwrap(), ale);
    }

    #[test]
    fn reads_what_other_systems_write() {
        // Avid's: a tab after the last column, blank lines, columns of its own, a row short of cells.
        let text = "Heading\nFIELD_DELIM\tTABS\nVIDEO_FORMAT\t1080\nAUDIO_FORMAT\t48khz\nFPS\t29.97\n\nColumn\nName\tTracks\tStart\tEnd\tTape\tScene\tTake\t\n\nData\nA001C003\tVA1A2\t01:00:10;00\t01:00:20;00\tA001\t12\t3\t\nData\tV\t00:00:00;00\t00:00:01;00\tT\n\n";
        let ale = read(text).unwrap();
        assert_eq!(ale.columns, ["Name", "Tracks", "Start", "End", "Tape", "Scene", "Take"]);
        assert_eq!(ale.rows.len(), 2);
        assert_eq!(ale.value(0, "scene"), Some("12"));
        assert_eq!(ale.value(1, "Name"), Some("Data"), "a clip named Data is a row, not a part");
        assert_eq!(ale.value(1, "Take"), Some(""));
        assert_eq!(ale.rate(), Some(Rate::new(30000, 1001)));
        assert_eq!(fps_text(Rate::new(30000, 1001)), "29.97");
        assert_eq!(fps_text(Rate::new(60000, 1001)), "59.94");
        assert_eq!(fps_text(Rate::new(25, 1)), "25");
        assert!(read("TITLE: an EDL\n001  AX V C\n").is_err());
        assert!(read("Heading\nFIELD_DELIM\tCOMMAS\n\nColumn\nName\n\nData\nx\n").is_err());
    }
}
