//! CMX 3600 edit decision lists (.edl): the oldest door, and still the one every
//! system opens. One picture track to a list (with up to four sound tracks, A to A4,
//! beside it), events in record order, dissolves as a cut to the outgoing source then a
//! D event to the incoming one, and the comments Avid, Premiere and Resolve read: "*
//! FROM CLIP NAME:", "* TO CLIP NAME:", "* SOURCE FILE:" and "* LOC:" for markers. An
//! EDL carries no rate, so reading one is told it.
//!
//! What a list cannot say: a dissolve is always from its cut on (the transition sits
//! after the cut, the outgoing side playing on into its handle), so a centered one is
//! written with its cut moved earlier by its first half, the same frames playing; reels
//! are 8 characters; there are no levels, keyframes or effects.

use text::tx;
use anyhow::{Result, anyhow, bail};
use serde_json::json;

use crate::timecode;
use crate::{Clip, Flicks, Kind, Marker, Media, Rate, Report, Timeline, Track, Transition, place};

/// What goes in one list.
#[derive(Clone, Debug, Default)]
pub struct Options {
    /// Its picture track, by index into the timeline's tracks; None for sound alone.
    pub video: Option<usize>,
    /// Its sound tracks, by index, in order: the first is A, then A2, A3, A4.
    pub audio: Vec<usize>,
    /// Timecodes counted drop-frame (29.97 and 59.94 only).
    pub drop: bool,
}

/// The longest reel name a list carries.
pub const REEL_CHARS: usize = 8;

/// A reel name as a list can carry it: no spaces, at most 8 characters.
pub fn reel_of(name: &str) -> String {
    let r: String = name.chars().map(|c| if c.is_ascii_alphanumeric() || c == '_' || c == '-' { c } else { '_' }).take(REEL_CHARS).collect();
    if r.is_empty() { "AX".into() } else { r }
}

struct Line {
    reel: String,
    channel: String,
    transition: String, // "C", "D"
    dur: i64,            // frames, D only
    src: (i64, i64),     // frames from midnight
    rec: (i64, i64),
    comments: Vec<String>,
}

fn channel_of(n: usize) -> Option<String> {
    match n {
        1 => Some("A".into()),
        2..=4 => Some(format!("A{n}")),
        _ => None,
    }
}

/// The timeline's tracks chosen in `opts` as a list.
pub fn write(tl: &Timeline, opts: &Options) -> (String, Report) {
    let mut report = Report::default();
    let rate = tl.rate;
    let drop = opts.drop && timecode::can_drop(rate);
    let fr = |t: Flicks| rate.frames(t);
    // (record in, order, event lines)
    let mut events: Vec<(i64, usize, Vec<Line>)> = Vec::new();
    let mut chosen: Vec<(usize, String)> = Vec::new();
    if let Some(v) = opts.video {
        chosen.push((v, "V".into()));
    }
    for (k, &a) in opts.audio.iter().enumerate() {
        match channel_of(k + 1) {
            Some(ch) => chosen.push((a, ch)),
            None => report.add("Sound tracks past the fourth left out (a list carries A to A4)", tl.tracks[a].name.clone()),
        }
    }
    for (order, (ti, ch)) in chosen.iter().enumerate() {
        let track = &tl.tracks[*ti];
        let clips = &track.clips;
        for (i, c) in clips.iter().enumerate() {
            let reel = reel_for(&c.media, &mut report, &place(tl, &track.name, c.start));
            let prev = i.checked_sub(1).map(|p| &clips[p]).filter(|p| p.start + p.dur == c.start);
            let mut comments = Vec::new();
            if let Some(s) = c.speed.filter(|s| (s - 1.0).abs() > 1e-9) {
                report.add("Speed changes left out (the clip written at its own speed)", format!("{} at {} ({s}×)", c.name, place(tl, &track.name, c.start)));
            }
            if c.transition_out.is_some() {
                report.add("Fades to nothing at a clip's end written as cuts", place(tl, &track.name, c.start + c.dur));
            }
            let rec = (fr(tl.start + c.start), fr(tl.start + c.start + c.dur));
            let src_in = fr(c.source_in);
            match &c.transition {
                Some(tr) => {
                    if tr.kind != "dissolve" {
                        report.add("Dips and wipes written as dissolves", format!("{} at {}", tr.kind, place(tl, &track.name, c.start)));
                    }
                    let before = fr(tr.before);
                    let len = before + fr(tr.after);
                    let at = rec.0 - before; // where the list's dissolve starts: its cut
                    let (out_reel, out_src, from) = match prev {
                        Some(p) => (reel_for(&p.media, &mut Report::default(), ""), fr(p.source_in) + (at - fr(tl.start + p.start)), p.name.clone()),
                        None => ("BL".to_string(), 0, "BLACK".to_string()),
                    };
                    comments.push(format!("* FROM CLIP NAME: {from}"));
                    comments.push(format!("* TO CLIP NAME: {}", c.name));
                    if let Some(p) = &c.media.path {
                        comments.push(format!("* SOURCE FILE: {p}"));
                    }
                    // Synthetic speech said so (its clip marker's words): an EDL's notes
                    // are the one place every system shows.
                    for m in c.markers.iter().filter(|m| m.name == "SYNTHETIC SPEECH") {
                        comments.push(format!("* SYNTHETIC SPEECH: {}", m.comment));
                    }
                    let lines = vec![
                        Line { reel: out_reel, channel: ch.clone(), transition: "C".into(), dur: 0, src: (out_src, out_src), rec: (at, at), comments: vec![] },
                        Line { reel, channel: ch.clone(), transition: "D".into(), dur: len, src: (src_in - before, src_in + (rec.1 - rec.0)), rec: (at, rec.1), comments },
                    ];
                    events.push((at, order, lines));
                }
                None => {
                    comments.push(format!("* FROM CLIP NAME: {}", c.name));
                    if let Some(p) = &c.media.path {
                        comments.push(format!("* SOURCE FILE: {p}"));
                    }
                    // Synthetic speech said so (its clip marker's words): an EDL's notes
                    // are the one place every system shows.
                    for m in c.markers.iter().filter(|m| m.name == "SYNTHETIC SPEECH") {
                        comments.push(format!("* SYNTHETIC SPEECH: {}", m.comment));
                    }
                    events.push((rec.0, order, vec![Line { reel, channel: ch.clone(), transition: "C".into(), dur: 0, src: (src_in, src_in + rec.1 - rec.0), rec, comments }]));
                }
            }
        }
    }
    // An event that a dissolve after it starts inside ends where the dissolve starts.
    events.sort_by_key(|e| (e.0, e.1));
    for k in 0..events.len() {
        let (order, start) = (events[k].1, events[k].0);
        if events[k].2.len() == 2 {
            if let Some(j) = (0..k).rev().find(|&j| events[j].1 == order) {
                let last = events[j].2.last_mut().expect("a line");
                if last.rec.1 > start {
                    let cut = last.rec.1 - start;
                    last.rec.1 -= cut;
                    last.src.1 -= cut;
                }
            }
        }
    }
    let mut out = format!("TITLE: {}\nFCM: {}\n", tl.name, if drop { "DROP FRAME" } else { "NON-DROP FRAME" });
    let tc = |n: i64| timecode::format(n, rate, drop);
    let mut markers: Vec<&Marker> = tl.markers.iter().collect();
    markers.sort_by_key(|m| m.at);
    let mut next_marker = 0;
    for (n, (_, _, lines)) in events.iter().enumerate() {
        for l in lines {
            let dur = if l.transition == "C" { "   ".to_string() } else { format!("{:03}", l.dur) };
            out.push_str(&format!("\n{:03}  {:<8} {:<5} {:<4} {} {} {} {} {}", n + 1, l.reel, l.channel, l.transition, dur, tc(l.src.0), tc(l.src.1), tc(l.rec.0), tc(l.rec.1)));
            for c in &l.comments {
                out.push('\n');
                out.push_str(c);
            }
        }
        // Markers inside this event, after it (the event's record range).
        let rec = lines.last().map(|l| l.rec).unwrap_or_default();
        while next_marker < markers.len() && fr(tl.start + markers[next_marker].at) < rec.1 {
            let m = markers[next_marker];
            out.push_str(&format!("\n* LOC: {} {:<7} {}", tc(fr(tl.start + m.at)), m.colour, m.name));
            next_marker += 1;
        }
        out.push('\n');
    }
    for m in &markers[next_marker..] {
        report.add("Markers past the last event left out", m.name.clone());
    }
    (out, report)
}

fn reel_for(m: &Media, report: &mut Report, at: &str) -> String {
    let name = m.reel.clone().unwrap_or_else(|| m.name.clone());
    let r = reel_of(&name);
    if r != name && !at.is_empty() {
        report.add("Reel names cut to 8 characters, or their spaces and signs made _ (the clip's name is in each event's comments)", format!("{name} → {r}"));
    }
    r
}

#[derive(Debug)]
struct Event {
    num: String,
    reel: String,
    channel: String,
    transition: String,
    dur: i64,
    src: (i64, i64),
    rec: (i64, i64),
    from: Option<String>,
    to: Option<String>,
    file: Option<String>,
    speed: Option<f64>,
}

/// Which tracks a channel field reaches: picture, and sound track numbers.
fn reaches(ch: &str) -> (bool, Vec<usize>) {
    let ch = ch.to_ascii_uppercase();
    let mut video = false;
    let mut audio = Vec::new();
    for part in ch.split('/') {
        match part {
            "V" => video = true,
            "B" => {
                video = true;
                audio.push(1);
            }
            "A" | "A1" => audio.push(1),
            "AA" => audio.extend([1, 2]),
            "NONE" => {}
            p if p.starts_with('A') => {
                if let Ok(n) = p[1..].parse::<usize>() {
                    audio.push(n);
                }
            }
            _ => {}
        }
    }
    (video, audio)
}

/// A list as a timeline, its timecodes counted at `rate`.
pub fn read(text: &str, rate: Rate) -> Result<(Timeline, Report)> {
    let mut report = Report::default();
    let mut title = String::from("Imported EDL");
    let mut events: Vec<Event> = Vec::new();
    let mut markers: Vec<(i64, String, String)> = Vec::new();
    let mut drop = false;
    // How the list says it counts from here on (FCM): its timecodes are read that way
    // even when written with colons alone.
    let mut fcm_drop = false;
    let mut speeds: Vec<(String, f64)> = Vec::new();
    for raw in text.lines() {
        let line = raw.trim_end();
        let t = line.trim_start();
        if t.is_empty() {
            continue;
        }
        if let Some(rest) = t.strip_prefix("TITLE:") {
            title = rest.trim().to_string();
            continue;
        }
        if let Some(rest) = t.strip_prefix("FCM:") {
            fcm_drop = rest.trim().to_ascii_uppercase().starts_with("DROP");
            drop |= fcm_drop;
            continue;
        }
        if t.starts_with('*') {
            let c = t.trim_start_matches('*').trim();
            let Some(e) = events.last_mut() else { continue };
            if let Some(v) = c.strip_prefix("FROM CLIP NAME:") {
                e.from = Some(v.trim().into());
            } else if let Some(v) = c.strip_prefix("TO CLIP NAME:") {
                e.to = Some(v.trim().into());
            } else if let Some(v) = c.strip_prefix("SOURCE FILE:") {
                e.file = Some(v.trim().into());
            } else if let Some(v) = c.strip_prefix("LOC:") {
                let mut it = v.split_whitespace();
                if let Some(tc) = it.next() {
                    let colour = it.next().unwrap_or("RED").to_string();
                    let name = it.collect::<Vec<_>>().join(" ");
                    if let Ok((n, _)) = timecode::parse_in(tc, rate, fcm_drop) {
                        markers.push((n, colour, name));
                    }
                }
            }
            continue;
        }
        if let Some(rest) = t.strip_prefix("M2") {
            // M2   REEL       048.0                01:00:00:00
            let f: Vec<&str> = rest.split_whitespace().collect();
            if f.len() >= 2 {
                if let Ok(v) = f[1].parse::<f64>() {
                    speeds.push((f[0].to_string(), v / rate.fps()));
                }
            }
            continue;
        }
        let f: Vec<&str> = t.split_whitespace().collect();
        if f.is_empty() || !f[0].chars().all(|c| c.is_ascii_digit()) {
            if !t.starts_with("SPLIT") && !t.starts_with("AUD") {
                report.add("Lines the list reader didn't understand, skipped", t.chars().take(60).collect::<String>());
            }
            continue;
        }
        let (transition, dur, tcs) = match f.get(3) {
            Some(&"C") if f.len() >= 8 => ("C".to_string(), 0, &f[4..8]),
            Some(tr) if f.len() >= 9 => (tr.to_string(), f[4].parse::<i64>().unwrap_or(0), &f[5..9]),
            _ => {
                report.add("Event lines the list reader didn't understand, skipped", t.chars().take(60).collect::<String>());
                continue;
            }
        };
        let mut tc = [0i64; 4];
        for (k, s) in tcs.iter().enumerate() {
            let (n, d) = timecode::parse_in(s, rate, fcm_drop).map_err(|e| anyhow!(tx!("event {event}: {e}", event = f[0])))?;
            drop |= d;
            tc[k] = n;
        }
        events.push(Event {
            num: f[0].into(),
            reel: f[1].into(),
            channel: f[2].into(),
            transition,
            dur,
            src: (tc[0], tc[1]),
            rec: (tc[2], tc[3]),
            from: None,
            to: None,
            file: None,
            speed: None,
        });
    }
    if events.is_empty() {
        bail!(tx!("no events in this list"));
    }
    for (reel, s) in speeds {
        if let Some(e) = events.iter_mut().rev().find(|e| e.reel == reel) {
            e.speed = Some(s);
        }
    }
    let f = rate.frame();
    // Where it starts: the hour its first event is in.
    let first = events.iter().map(|e| e.rec.0).min().unwrap_or(0);
    let per_hour = timecode::fps(rate) * 3600;
    let start_frames = first - first.rem_euclid(per_hour);
    let mut tl = Timeline {
        name: title,
        rate,
        start: start_frames * f,
        tracks: Vec::new(),
        markers: markers
            .into_iter()
            .map(|(n, colour, name)| Marker { at: (n - start_frames) * f, dur: 0, name, colour, comment: String::new(), metadata: json!({}) })
            .collect(),
        metadata: json!({"edl": {"drop_frame": drop}}),
    };
    let mut video: Vec<Clip> = Vec::new();
    let mut audio: std::collections::BTreeMap<usize, Vec<Clip>> = Default::default();
    for (k, e) in events.iter().enumerate() {
        let len = e.rec.1 - e.rec.0;
        if len <= 0 {
            continue; // a dissolve's outgoing side: the clip before it says it
        }
        if e.reel == "BL" || e.reel == "BLK" || e.reel == "BLACK" {
            continue; // black
        }
        let transition = match e.transition.as_str() {
            "C" => None,
            "D" => Some(Transition { kind: "dissolve".into(), before: 0, after: e.dur * f }),
            w if w.starts_with('W') => {
                report.add("Wipes brought in as dissolves", format!("event {}", e.num));
                Some(Transition { kind: "dissolve".into(), before: 0, after: e.dur * f })
            }
            other => {
                report.add(format!("Keys and other effects ({other}) brought in as cuts"), format!("event {}", e.num));
                None
            }
        };
        if transition.is_some() && events.get(k.wrapping_sub(1)).is_some_and(|p| p.num == e.num && p.rec.1 == p.rec.0) {
            report.add("Dissolves placed starting at their cut (a list can't say they were centered)", format!("event {}", e.num));
        }
        let name = if e.transition == "C" { e.from.clone() } else { e.to.clone().or(e.from.clone()) }.unwrap_or_else(|| e.reel.clone());
        let clip = |track: String| Clip {
            name: name.clone(),
            start: (e.rec.0 - start_frames) * f,
            dur: len * f,
            source_in: e.src.0 * f,
            media: Media { name: name.clone(), path: e.file.clone(), reel: Some(e.reel.clone()), track: Some(track), rate, available: None, metadata: json!({}) },
            transition: transition.clone(),
            transition_out: None,
            markers: vec![],
            enabled: true,
            // An M2 line's speed (docs/speed-spec.md): its picture played at it, from the
            // event's source in.
            speed: e.speed.filter(|s| (s - 1.0).abs() > 1e-9),
            metadata: json!({"edl": {"event": e.num}}),
        };
        let (v, a) = reaches(&e.channel);
        if v {
            video.push(clip("V1".into()));
        }
        for n in a {
            audio.entry(n).or_default().push(clip(format!("A{n}")));
        }
    }
    let settle = |mut clips: Vec<Clip>, name: &str, report: &mut Report| {
        clips.sort_by_key(|c| c.start);
        let mut out: Vec<Clip> = Vec::new();
        for c in clips {
            if let Some(last) = out.last_mut() {
                if last.start + last.dur > c.start {
                    report.add("Events over one another on a track: the later one kept", format!("{name} at {}", c.name));
                    last.dur = c.start - last.start;
                    if last.dur <= 0 {
                        out.pop();
                    }
                }
            }
            out.push(c);
        }
        out
    };
    if !video.is_empty() {
        let clips = settle(video, "V1", &mut report);
        tl.tracks.push(Track { name: "V1".into(), kind: Kind::Video, clips, metadata: json!({}) });
    }
    for (n, clips) in audio {
        let name = format!("A{n}");
        let clips = settle(clips, &name, &mut report);
        tl.tracks.push(Track { name, kind: Kind::Audio, clips, metadata: json!({}) });
    }
    Ok((tl, report))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tl() -> Timeline {
        crate::otio::tests_sample()
    }

    #[test]
    fn writes_cuts_and_a_centred_dissolve() {
        let t = tl();
        let (text, report) = write(&t, &Options { video: Some(0), audio: vec![1], drop: false });
        // A at 0..48 then B dissolving in, centered 6+6 at frame 48: the list's cut at 42.
        assert!(text.contains("001  A        V     C        01:00:00:10 01:00:02:04 01:00:00:00 01:00:01:18"), "{text}");
        assert!(text.contains("003  A        V     C        01:00:02:04 01:00:02:04 01:00:01:18 01:00:01:18"), "{text}");
        assert!(text.contains("003  B_2      V     D    012 01:00:03:22 01:00:05:04 01:00:01:18 01:00:03:00"), "{text}");
        assert!(text.contains("* TO CLIP NAME: B 2"));
        assert!(text.contains("* SOURCE FILE: /media/B 2#.mov"));
        assert!(text.contains("* LOC: 01:00:01:06 RED     look"), "{text}");
        assert!(text.contains(" A     C "), "sound on A: {text}");
        assert!(report.notes.iter().any(|n| n.what.contains("Fades to nothing")), "{report:?}");
    }

    #[test]
    fn reads_what_it_writes() {
        let t = tl();
        let (text, _) = write(&t, &Options { video: Some(0), audio: vec![1], drop: false });
        let (back, report) = read(&text, t.rate).unwrap();
        assert_eq!(back.start, t.start);
        let v = &back.tracks[0].clips;
        assert_eq!(v.len(), 2);
        let f = t.rate.frame();
        // The dissolve now starts at its cut: A to 42, B from 42 with 12 frames after.
        assert_eq!((v[0].start, v[0].dur), (0, 42 * f));
        assert_eq!((v[1].start, v[1].dur, v[1].source_in), (42 * f, 30 * f, t.tracks[0].clips[1].source_in - 6 * f));
        assert_eq!(v[1].transition, Some(Transition { kind: "dissolve".into(), before: 0, after: 12 * f }));
        assert_eq!(v[1].media.path.as_deref(), Some("/media/B 2#.mov"));
        assert_eq!(v[1].name, "B 2");
        assert_eq!(back.tracks[1].name, "A1");
        assert_eq!(back.markers.len(), 1);
        assert!(report.notes.iter().any(|n| n.what.contains("starting at their cut")), "{report:?}");
    }

    #[test]
    fn reads_avid_channels_drop_frame_and_speed() {
        let text = "TITLE: X\nFCM: DROP FRAME\n\n001  TAPE1    AA/V  C        00:59:59;28 01:00:00;04 01:00:00;00 01:00:00;06\n* FROM CLIP NAME: one\nM2   TAPE1       059.9                00:59:59;28\n002  TAPE2    A2    W001 010 01:00:00;00 01:00:01;00 01:00:00;06 01:00:01;06\nhello there\n";
        let rate = Rate::new(30000, 1001);
        let (t, report) = read(text, rate).unwrap();
        assert_eq!(t.tracks.iter().map(|t| t.name.as_str()).collect::<Vec<_>>(), ["V1", "A1", "A2"]);
        assert_eq!(t.tracks[2].clips.len(), 2);
        let whats: Vec<&str> = report.notes.iter().map(|n| n.what.as_str()).collect();
        assert!(whats.iter().any(|w| w.contains("Wipes")), "{whats:?}");
        // The M2 line's speed is kept on the clip (docs/speed-spec.md), not reported left
        // out: 59.9 fps of a 29.97 list is twice speed.
        assert!(!whats.iter().any(|w| w.contains("Speed")), "{whats:?}");
        let v = &t.tracks[0].clips[0];
        assert!(v.speed.is_some_and(|s| (s - 2.0).abs() < 0.01), "{:?}", v.speed);
        assert!(whats.iter().any(|w| w.contains("didn't understand")), "{whats:?}");
        assert_eq!(t.metadata["edl"]["drop_frame"], true);
    }
}
