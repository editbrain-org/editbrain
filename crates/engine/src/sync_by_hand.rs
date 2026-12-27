//! Sync mode (SyncByHand; docs/engine.md, Synced clips by hand): a picture and its
//! sound synced by eye and ear, one clip after another, in a sequence of the engine's
//! own at the picture's rate. A picture clip goes in whole with its own sound as
//! scratch; the sound clip goes below, its mark in lined up with the sequence's; it is
//! slipped until it is right; a synced clip is made of the two as they are lined up
//! (MakeSyncedClip) and the sequence cleared for the next.
//!
//! Sound pieces sit on whole samples and the sequence's frames both (every fifth frame
//! at 29.97): the step everything here is placed on.

use text::{tx, tx_later};
use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};
use timeline::TrackKind;
use timeline::time::FLICKS_PER_SAMPLE;

use super::Controller;

/// The sequence's name.
pub const NAME: &str = "Sync mode";

/// Sync mode as it stands.
#[derive(Clone, Debug, Default)]
pub(super) struct ByHand {
    sequence: u64,
    rate: (i64, i64),
    picture: u64,
    /// The picture's length in the sequence: whole frames.
    pic_len: i64,
    /// How many sound tracks the picture's own sound has: the sound goes below them.
    scratch: usize,
    sound: u64,
}

fn gcd(a: i64, b: i64) -> i64 {
    if b == 0 { a.abs() } else { gcd(b, a % b) }
}

/// Whole frames and whole samples both.
pub fn step_of(frame: i64) -> i64 {
    frame / gcd(frame, FLICKS_PER_SAMPLE) * FLICKS_PER_SAMPLE
}

/// `t` up to a whole `step`.
fn up_to(t: i64, step: i64) -> i64 {
    -((-t).div_euclid(step)) * step
}

/// `t` (not negative) to the nearest whole sample, a half to the even one.
fn to_sample(t: i64) -> i64 {
    let (q, r) = (t / FLICKS_PER_SAMPLE, t % FLICKS_PER_SAMPLE);
    let up = 2 * r > FLICKS_PER_SAMPLE || (2 * r == FLICKS_PER_SAMPLE && q % 2 == 1);
    (q + up as i64) * FLICKS_PER_SAMPLE
}

/// Where a sound goes so its time `s` falls at the sequence's `r`: (where it starts in
/// the sequence, its in point, its length), from the first whole step where it has
/// sound, its in point on its own samples (off by under a sample), as much as fits
/// under a picture `pic_len` long. None when it doesn't reach under the picture.
pub fn sound_place(r: i64, s: i64, step: i64, length: i64, pic_len: i64) -> Option<(i64, i64, i64)> {
    let at = up_to(r - s, step).max(0);
    let source_in = to_sample(s - r + at);
    let dur = (length - source_in).min(pic_len - at).div_euclid(step) * step;
    (dur > 0).then_some((at, source_in, dur))
}

/// A slip of `quarters` quarter frames from a slip of `now` samples: (whole frames the
/// content moves, the slip then). A slip stays under a frame either way: past a frame,
/// a whole frame of the content and the rest as slip.
pub fn quarter_slip(now: i64, quarters: i64, frame: i64) -> (i64, i64) {
    let samples = (quarters as f64 * frame as f64 / 4.0 / FLICKS_PER_SAMPLE as f64).round() as i64;
    let mut to = now - samples;
    let mut frames = 0;
    if to.abs() >= frame / FLICKS_PER_SAMPLE {
        frames = to.signum();
        to -= frames * (frame as f64 / FLICKS_PER_SAMPLE as f64).round() as i64;
    }
    (frames, to)
}

/// A sequence's sound tracks, A1 first: (id, has items).
fn sound_tracks(p: &timeline::Project, seq: u64) -> Result<Vec<(u64, bool)>> {
    let mut tracks: Vec<_> = p.sequence(seq)?.tracks.iter().filter(|t| t.kind == TrackKind::Audio).map(|t| (t.number, t.id, !t.items.is_empty())).collect();
    tracks.sort();
    Ok(tracks.into_iter().map(|(_, id, full)| (id, full)).collect())
}

impl Controller {
    /// SyncByHand: a step of Sync mode.
    pub(super) fn sync_by_hand(&mut self, x: &v1::SyncByHand) -> Result<(u64, String)> {
        // A sequence that is gone (undone, deleted, another project): Sync mode starts over.
        if self.by_hand.as_ref().is_some_and(|m| m.sequence != 0 && self.editing.playing().map_or(true, |p| p.sequence(m.sequence).is_err())) {
            self.by_hand = None;
        }
        let mut said = json!({});
        let mut made = 0;
        match x.step.as_str() {
            "picture" => self.by_hand_picture(x.clip)?,
            "sound" => said["at"] = self.by_hand_sound(x.clip)?.into(),
            "slip" => self.by_hand_slip(x.frames as i64, x.quarters as i64)?,
            "make" => {
                let m = self.by_hand.clone().filter(|m| m.sound != 0).ok_or_else(|| anyhow!(tx!("drop the sound in first")))?;
                let offset = self.by_hand_offset(&m)?;
                made = self.sub(K::MakeSyncedClip(v1::MakeSyncedClip { picture: m.picture, sound: m.sound, offset, ..Default::default() }))?.0;
                let name = match self.editing.model()?.object(made)?.props.get("editbrain.name") {
                    Some(timeline::Value::Text(t)) => t.clone(),
                    _ => "the synced clip".into(),
                };
                (said["made"], said["name"]) = (made.into(), name.into());
                self.by_hand_clear()?;
            }
            "clear" => self.by_hand_clear()?,
            "end" => {
                if let Some(m) = self.by_hand.take().filter(|m| m.sequence != 0) {
                    self.sub(K::RemoveSequence(v1::RemoveSequence { sequence: m.sequence, label: String::new() }))?;
                }
            }
            s => bail!(tx!("step is \"picture\", \"sound\", \"slip\", \"make\", \"clear\" or \"end\", not {s:?}")),
        }
        let m = self.by_hand.clone().unwrap_or_default();
        said["sequence"] = m.sequence.into();
        said["rate"] = json!([m.rate.0, m.rate.1]);
        said["picture"] = m.picture.into();
        said["picture_length"] = m.pic_len.into();
        said["scratch"] = m.scratch.into();
        said["sound"] = m.sound.into();
        if m.sound != 0 {
            said["offset"] = self.by_hand_offset(&m)?.into();
        }
        Ok((made, said.to_string()))
    }

    /// A clip as GetClips tells it: (its tracks' names, its length, its rate).
    fn by_hand_clip(&mut self, clip: u64) -> Result<(Vec<String>, i64, (i64, i64))> {
        ensure!(clip != 0, tx!("name the clip"));
        let info = self.clips_info(&[clip])?.into_iter().next().ok_or_else(|| anyhow!(tx!("no clip {clip}")))?;
        if let Some(e) = info["error"].as_str() {
            bail!(tx!("clip {clip}: {e}"));
        }
        let names = info["tracks"].as_array().map(|a| a.iter().filter_map(|t| t.as_str().map(String::from)).collect()).unwrap_or_default();
        let rate = match (info["rate"][0].as_i64(), info["rate"][1].as_i64()) {
            (Some(n), Some(d)) if n > 0 && d > 0 => (n, d),
            _ => (24000, 1001),
        };
        Ok((names, info["length"].as_i64().unwrap_or(0), rate))
    }

    fn by_hand_frame(m: &ByHand) -> Result<i64> {
        timeline::time::frame_flicks(m.rate.0, m.rate.1).ok_or_else(|| anyhow!(tx!("the picture's rate is not one editbrain plays")))
    }

    /// Sound tracks added until the sequence has `n`; they all, A1 first.
    fn by_hand_tracks(&mut self, seq: u64, n: usize) -> Result<Vec<(u64, bool)>> {
        for k in sound_tracks(self.editing.playing()?, seq)?.len()..n {
            self.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: v1::TrackKind::Audio as i32, name: format!("A{}", k + 1), ..Default::default() }))?;
        }
        sound_tracks(self.editing.playing()?, seq)
    }

    fn by_hand_edit(&mut self, seq: u64, clip: u64, tracks: &[String], source_in: i64, dur: i64, at: i64, patch: Value, label: &str) -> Result<()> {
        let edit = json!({"kind": "overwrite", "sequence": seq, "clip": clip, "tracks": tracks, "source_in": source_in, "dur": dur, "at": at, "patch": patch, "props": {}});
        self.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: label.into(), rules: None }))?;
        Ok(())
    }

    /// The sequence emptied (its edits only: the picture and the sound are as they were said).
    fn by_hand_empty(&mut self, m: &ByHand) -> Result<()> {
        let step = step_of(Self::by_hand_frame(m)?);
        let (tracks, end) = {
            let s = self.editing.playing()?.sequence(m.sequence)?;
            (s.tracks.iter().filter(|t| !t.items.is_empty()).map(|t| t.id).collect::<Vec<_>>(), s.tracks.iter().map(|t| t.end()).max().unwrap_or(0))
        };
        if !tracks.is_empty() {
            self.sub(K::Lift(v1::Lift { tracks, from: 0, to: up_to(end, step), label: text::tr(tx_later!("Sync mode: clear")), ..Default::default() }))?;
        }
        self.sub(K::SetMarks(v1::SetMarks { target: m.sequence, clear_in: true, clear_out: true, ..Default::default() }))?;
        Ok(())
    }

    /// The sequence emptied for the next clip.
    fn by_hand_clear(&mut self) -> Result<()> {
        let Some(mut m) = self.by_hand.clone().filter(|m| m.sequence != 0) else { return Ok(()) };
        self.one_step(&text::tr(tx_later!("Sync mode: clear")), |c| c.by_hand_empty(&m))?;
        (m.picture, m.pic_len, m.sound) = (0, 0, 0);
        self.by_hand = Some(m);
        Ok(())
    }

    /// A clip with picture, all of it from the sequence's start, its own sound with it.
    fn by_hand_picture(&mut self, clip: u64) -> Result<()> {
        let (names, length, rate) = self.by_hand_clip(clip)?;
        ensure!(names.iter().any(|n| n.starts_with('V')), tx!("that clip has no picture: Sync mode begins with a clip with picture"));
        let scratch: Vec<String> = names.into_iter().filter(|n| n.starts_with('A')).collect();
        let mut m = self.by_hand.clone().unwrap_or_default();
        self.one_step(&text::tr(tx_later!("Sync mode: the picture and its scratch sound")), |c| {
            if m.sequence != 0 && m.picture != 0 {
                c.by_hand_empty(&m)?;
            }
            if m.sequence != 0 && m.rate != rate {
                // A sequence at each picture's own rate.
                c.sub(K::RemoveSequence(v1::RemoveSequence { sequence: m.sequence, label: String::new() }))?;
                m.sequence = 0;
            }
            if m.sequence == 0 {
                m.sequence = c.sub(K::AddSequence(v1::AddSequence { name: NAME.into(), rate_num: rate.0, rate_den: rate.1, format: None }))?.0;
                m.rate = rate;
                c.sub(K::AddTrack(v1::AddTrack { sequence: m.sequence, kind: v1::TrackKind::Video as i32, name: "V1".into(), ..Default::default() }))?;
            }
            let frame = Self::by_hand_frame(&m)?;
            // The picture's whole frames; its sound to the last whole sample on the shared step.
            let step = if scratch.is_empty() { frame } else { step_of(frame) };
            let pic_len = length / frame * frame;
            let tracks = c.by_hand_tracks(m.sequence, scratch.len())?;
            let patch: serde_json::Map<String, Value> = scratch.iter().zip(&tracks).map(|(n, t)| (n.clone(), t.0.into())).collect();
            c.by_hand_edit(m.sequence, clip, &["V1".into()], 0, pic_len, 0, json!({}), "")?;
            if !scratch.is_empty() {
                c.by_hand_edit(m.sequence, clip, &scratch, 0, length / step * step, 0, patch.into(), "")?;
            }
            (m.picture, m.pic_len, m.scratch, m.sound) = (clip, pic_len, scratch.len(), 0);
            Ok(())
        })?;
        self.by_hand = Some(m);
        Ok(())
    }

    /// A clip with sound, below the scratch, its mark in at the sequence's mark in.
    /// Returns the sequence's mark in.
    fn by_hand_sound(&mut self, clip: u64) -> Result<i64> {
        let mut m = self.by_hand.clone().filter(|m| m.picture != 0).ok_or_else(|| anyhow!(tx!("double-click a clip with picture first")))?;
        let r = self.editing.marks(m.sequence)?.0.ok_or_else(|| anyhow!(tx!("mark in on the record monitor at the picture's sync point first")))?;
        let (names, length, _) = self.by_hand_clip(clip)?;
        let sound: Vec<String> = names.into_iter().filter(|n| n.starts_with('A')).collect();
        ensure!(!sound.is_empty(), tx!("that clip has no sound"));
        let s = self.editing.marks(clip)?.0.ok_or_else(|| anyhow!(tx!("mark in at the sound's sync point first")))?;
        let step = step_of(Self::by_hand_frame(&m)?);
        let (at, source_in, dur) = sound_place(r, s, step, length, m.pic_len).ok_or_else(|| anyhow!(tx!("the sound doesn't reach under the picture there")))?;
        self.one_step(&text::tr(tx_later!("Sync mode: the sound")), |c| {
            let tracks = c.by_hand_tracks(m.sequence, m.scratch + sound.len())?;
            if m.sound != 0 {
                // Another sound dropped: the last one goes.
                let full: Vec<u64> = tracks[m.scratch..].iter().filter(|t| t.1).map(|t| t.0).collect();
                if !full.is_empty() {
                    c.sub(K::Lift(v1::Lift { tracks: full, from: 0, to: up_to(m.pic_len, step), label: text::tr(tx_later!("Sync mode: the sound again")), ..Default::default() }))?;
                }
            }
            let patch: serde_json::Map<String, Value> = sound.iter().zip(&tracks[m.scratch..]).map(|(n, t)| (n.clone(), t.0.into())).collect();
            c.by_hand_edit(m.sequence, clip, &sound, source_in, dur, at, patch.into(), &text::tr(tx_later!("Sync mode: the sound")))
        })?;
        m.sound = clip;
        self.by_hand = Some(m);
        Ok(r)
    }

    /// The placed sound's items: (id, slip), below the picture's scratch tracks.
    fn by_hand_items(&self, m: &ByHand) -> Result<Vec<(u64, i64)>> {
        let p = self.editing.playing()?;
        let below: Vec<u64> = sound_tracks(p, m.sequence)?.into_iter().skip(m.scratch).map(|t| t.0).collect();
        let mut out = Vec::new();
        for t in below {
            out.extend(p.track(t)?.items.iter().map(|i| (i.id, i.slip)));
        }
        Ok(out)
    }

    /// The sound's clip time at the picture's time 0, as the sequence has them now.
    fn by_hand_offset(&self, m: &ByHand) -> Result<i64> {
        let p = self.editing.playing()?;
        let s = p.sequence(m.sequence)?;
        let pic = s.tracks.iter().filter(|t| t.kind == TrackKind::Video).flat_map(|t| t.items.iter()).next().ok_or_else(|| anyhow!(tx!("the picture is no longer in the Sync mode sequence")))?;
        let below: Vec<u64> = sound_tracks(p, m.sequence)?.into_iter().skip(m.scratch).map(|t| t.0).collect();
        let snd = below.iter().filter_map(|&t| p.track(t).ok()).flat_map(|t| t.items.iter()).next().ok_or_else(|| anyhow!(tx!("the sound is no longer in the Sync mode sequence")))?;
        Ok(snd.source_in - snd.start + pic.start - pic.source_in + snd.slip * FLICKS_PER_SAMPLE)
    }

    /// The sound moved against the picture: whole frames, and quarters of a frame.
    fn by_hand_slip(&mut self, frames: i64, quarters: i64) -> Result<()> {
        let m = self.by_hand.clone().filter(|m| m.sound != 0).ok_or_else(|| anyhow!(tx!("drop the sound in first")))?;
        let frame = Self::by_hand_frame(&m)?;
        let items = self.by_hand_items(&m)?;
        let label = &text::tr(tx_later!("Sync mode: slip"));
        self.one_step(label, |c| {
            if frames != 0 {
                let ids = items.iter().map(|i| i.0).collect();
                c.sub(K::SlipContent(v1::SlipContent { items: ids, by: -frames * frame, label: label.into(), ..Default::default() }))?;
            }
            if quarters != 0 {
                for &(item, now) in &items {
                    let (whole, to) = quarter_slip(now, quarters, frame);
                    if whole != 0 {
                        c.sub(K::SlipContent(v1::SlipContent { items: vec![item], by: whole * frame, label: label.into(), ..Default::default() }))?;
                    }
                    c.sub(K::Slip(v1::Slip { item, samples: to, label: label.into() }))?;
                }
            }
            Ok(())
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SEC: i64 = 705_600_000;

    #[test]
    fn the_step_is_whole_frames_and_whole_samples() {
        assert_eq!(step_of(SEC / 24), SEC / 24); // 2000 samples a frame
        let f = SEC * 1001 / 30000; // 29.97: 1601.6 samples a frame
        assert_eq!(step_of(f), 5 * f);
        assert_eq!(step_of(f) % FLICKS_PER_SAMPLE, 0);
    }

    #[test]
    fn a_sound_goes_where_its_mark_meets_the_pictures() {
        let f = SEC / 24;
        // The recorder started 30 s before the camera: the sound's 30 s + 5 s at the picture's 5 s.
        assert_eq!(sound_place(5 * SEC, 35 * SEC, f, 120 * SEC, 60 * SEC), Some((0, 30 * SEC, 60 * SEC)));
        // The sound started 2 s after the picture: it begins 2 s in, from its own start.
        assert_eq!(sound_place(5 * SEC, 3 * SEC, f, 20 * SEC, 60 * SEC), Some((2 * SEC, 0, 20 * SEC)));
        // An in point between samples: on the nearest, the start on a whole frame.
        let (at, source_in, dur) = sound_place(5 * SEC, 3 * SEC + 7, f, 20 * SEC, 60 * SEC).unwrap();
        assert_eq!((at, source_in % FLICKS_PER_SAMPLE, dur % f), (2 * SEC, 0, 0));
        // It ends before the picture's mark: nothing of it is under the picture.
        assert_eq!(sound_place(50 * SEC, 0, f, 10 * SEC, 40 * SEC), None);
    }

    #[test]
    fn a_quarter_frame_slips_by_samples_and_a_whole_frame_moves_the_content() {
        let f = SEC / 24;
        assert_eq!(quarter_slip(0, 1, f), (0, -500));
        assert_eq!(quarter_slip(-500, -1, f), (0, 0));
        // Four quarters are a frame: the content moves one, and no slip is left.
        assert_eq!(quarter_slip(-1500, 1, f), (-1, 0));
        assert_eq!(quarter_slip(1500, -1, f), (1, 0));
    }
}
