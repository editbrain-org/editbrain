//! A Timeline as an AAF file, for Pro Tools, Media Composer and Resolve.
//!
//! The sequence is a CompositionMob ("Usage_TopLevel") with a timecode slot, a slot for
//! each track (a Sequence of SourceClips, Fillers and Transitions) and an event slot of
//! markers. Each clip refers to a MasterMob, which refers to a file SourceMob (its
//! descriptor says what and where the media is), which refers to a tape SourceMob
//! holding the media's timecode, as Media Composer lays them out.
//!
//! Sound is carried as media, the way a mixer needs it: each sound clip's part of its
//! file, with handles either side, written out as 24-bit 48 kHz mono, either inside the
//! AAF (embedded, one file to send) or as WAV files in a folder beside it (Broadcast
//! WAVs stamped with their time of day). Its level and pan go with it, as Audio Gain and
//! Audio Pan effects on the clip, the track's mixed in. Picture is referred to, its
//! files by path and reel and timecode, for the other system to link to its own copies.

use text::tx;
use std::collections::HashMap;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use serde_json::{Value, json};

use super::ids::*;
use super::store::{self, Auid, MobId, Obj, StreamData, Table, Val, new_mob_id, utf16z};
use crate::{Clip, Flicks, Kind, Rate, Report, Timeline, Transition, place, timecode};

pub const SAMPLE_RATE: i64 = 48_000;
const FLICKS_PER_SAMPLE: Flicks = crate::FLICKS / SAMPLE_RATE;
/// The most JSON one tagged value holds (a property is at most 64 KB): longer is split.
const CHUNK: usize = 30_000;

/// Where sound clips' media goes.
#[derive(Clone, Debug, PartialEq)]
pub enum SoundMedia {
    /// Inside the AAF.
    Embed,
    /// WAV files in this folder.
    Beside(PathBuf),
    /// None: sound refers to its files as picture does.
    Link,
}

pub struct Options<'a> {
    pub sound: SoundMedia,
    /// Media either side of each sound clip (the other system's room to trim and fade).
    pub handles: Flicks,
    /// A name made safe as a file name (the engine's names rule).
    pub file_stem: &'a dyn Fn(&str) -> String,
}

/// Each sound clip's samples, from the engine.
pub trait SoundSource {
    /// The samples of clip `clip` of track `track` (48 kHz, -1 to 1) from `first`,
    /// counted from the first sample the clip plays (negative: before it, in its
    /// handle) into `out`. False if its media can't be read.
    fn read(&mut self, track: usize, clip: usize, first: i64, out: &mut [f32]) -> Result<bool>;
    /// How much of its media there is before its first sample and after its last.
    fn room(&mut self, track: usize, clip: usize) -> Option<(i64, i64)>;
}

/// The weak reference table's entries: the MetaDictionary's two (metadict.bin points
/// through them), then the Dictionary's sets as used.
const TABLE_DATA: [u16; 3] = [0x0002, 0x3b04, 0x2605];
const TABLE_CONTAINERS: [u16; 3] = [0x0002, 0x3b04, 0x2608];
const TABLE_OPERATIONS: [u16; 3] = [0x0002, 0x3b04, 0x2603];
const TABLE_PARAMETERS: [u16; 3] = [0x0002, 0x3b04, 0x2604];
const TABLE_INTERPOLATIONS: [u16; 3] = [0x0002, 0x3b04, 0x2609];

static METADICT: &[u8] = include_bytes!("metadict.bin");

// Values as stored.
pub fn i64b(v: i64) -> Vec<u8> {
    v.to_le_bytes().to_vec()
}
pub fn u32b(v: u32) -> Vec<u8> {
    v.to_le_bytes().to_vec()
}
pub fn i32b(v: i32) -> Vec<u8> {
    v.to_le_bytes().to_vec()
}
pub fn rational(num: i64, den: i64) -> Vec<u8> {
    let mut d = (num as i32).to_le_bytes().to_vec();
    d.extend_from_slice(&(den as i32).to_le_bytes());
    d
}
fn rate_b(r: Rate) -> Vec<u8> {
    rational(r.num, r.den)
}
/// A number as a Rational: a millionth's precision.
fn fraction(v: f64) -> (i64, i64) {
    let den = 1_000_000i64;
    ((v * den as f64).round().clamp(i32::MIN as f64, i32::MAX as f64) as i64, den)
}
fn indirect(t: Auid, data: &[u8]) -> Vec<u8> {
    let mut d = vec![0x4c];
    d.extend_from_slice(&t);
    d.extend_from_slice(data);
    d
}
fn indirect_rational(v: f64) -> Vec<u8> {
    let (n, d) = fraction(v);
    indirect(T_RATIONAL, &rational(n, d))
}

/// Now, as AAF's TimeStamp: year, month, day, hour, minute, second, hundredths (UTC).
fn timestamp() -> Vec<u8> {
    let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
    let (days, rem) = (secs.div_euclid(86_400), secs.rem_euclid(86_400));
    // Howard Hinnant's days-to-civil.
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    let mut d = (year as i16).to_le_bytes().to_vec();
    d.extend_from_slice(&[month as u8, day as u8, (rem / 3600) as u8, (rem / 60 % 60) as u8, (rem % 60) as u8, 0]);
    d
}

/// Text as JSON chunks in tagged values named "editbrain", "editbrain 2"...
fn tagged_json(v: &Value) -> Vec<Obj> {
    let text = v.to_string();
    let chars: Vec<char> = text.chars().collect();
    chars
        .chunks(CHUNK)
        .enumerate()
        .map(|(i, c)| {
            let s: String = c.iter().collect();
            let name = if i == 0 { "editbrain".to_string() } else { format!("editbrain {}", i + 1) };
            Obj::new(TAGGED_VALUE).data(P_TAG_NAME.0, P_TAG_NAME.1, utf16z(&name)).data(P_TAG_VALUE.0, P_TAG_VALUE.1, indirect(T_STRING, &utf16z(&s)))
        })
        .collect()
}

struct Writer<'a> {
    tl: &'a Timeline,
    rate: Rate,
    table: Table,
    report: Report,
    mobs: Vec<(MobId, Obj)>,
    essence: Vec<(MobId, Obj)>,
    data_defs: Vec<Auid>,
    containers: Vec<Auid>,
    operations: Vec<Auid>,
    parameters: Vec<Auid>,
    interpolations: Vec<Auid>,
    /// Tape mobs by (media, kind): its id.
    tapes: HashMap<(String, bool), MobId>,
    /// Picture (and linked sound) master mobs by (media, kind, its track).
    masters: HashMap<(String, bool, String), MobId>,
    /// WAV files written beside, and temporary files to remove.
    files: Vec<PathBuf>,
    temps: Vec<PathBuf>,
    names: HashMap<String, usize>,
}

impl<'a> Writer<'a> {
    fn weak(&mut self, path: &[u16], key_pid: u16, key: &Auid) -> Val {
        Val::Weak { table: self.table.index(path), key_pid, key: key.to_vec() }
    }

    fn data_def(&mut self, d: Auid) -> Val {
        if !self.data_defs.contains(&d) {
            self.data_defs.push(d);
        }
        self.weak(&TABLE_DATA, P_DEF_ID.0, &d)
    }

    fn kind_def(&mut self, picture: bool) -> Val {
        self.data_def(if picture { DD_PICTURE } else { DD_SOUND })
    }

    fn container(&mut self, c: Auid) -> Val {
        if !self.containers.contains(&c) {
            self.containers.push(c);
        }
        self.weak(&TABLE_CONTAINERS, P_DEF_ID.0, &c)
    }

    fn operation(&mut self, op: Auid) -> Val {
        if !self.operations.contains(&op) {
            self.operations.push(op);
            for p in op_params(&op) {
                if !self.parameters.contains(p) {
                    self.parameters.push(*p);
                }
            }
            let dd = op_data_def(&op);
            if !self.data_defs.contains(&dd) {
                self.data_defs.push(dd);
            }
        }
        self.weak(&TABLE_OPERATIONS, P_DEF_ID.0, &op)
    }

    fn interpolation(&mut self, i: Auid) -> Val {
        if !self.interpolations.contains(&i) {
            self.interpolations.push(i);
        }
        self.weak(&TABLE_INTERPOLATIONS, P_DEF_ID.0, &i)
    }

    fn frames(&self, t: Flicks) -> i64 {
        self.rate.frames(t)
    }

    fn mob(&mut self, class: Auid, name: &str, slots: Vec<Obj>, extra: Vec<(u16, &'static str, Val)>) -> MobId {
        let id = new_mob_id();
        let now = timestamp();
        let mut m = Obj::new(class)
            .data(P_MOB_ID.0, P_MOB_ID.1, id.to_vec())
            .data(P_MOB_NAME.0, P_MOB_NAME.1, utf16z(name))
            .with(P_SLOTS.0, P_SLOTS.1, Val::Vector(slots))
            .data(P_MOB_MODIFIED.0, P_MOB_MODIFIED.1, now.clone())
            .data(P_MOB_CREATED.0, P_MOB_CREATED.1, now);
        for (pid, n, v) in extra {
            m.set(pid, n, v);
        }
        self.mobs.push((id, m));
        id
    }

    fn timeline_slot(&self, id: u32, name: &str, segment: Obj, track_number: Option<u32>, rate: Rate) -> Obj {
        let mut s = Obj::new(TIMELINE_MOB_SLOT)
            .data(P_SLOT_ID.0, P_SLOT_ID.1, u32b(id))
            .data(P_SLOT_NAME.0, P_SLOT_NAME.1, utf16z(name))
            .with(P_SEGMENT.0, P_SEGMENT.1, Val::Strong(Box::new(segment)))
            .data(P_EDIT_RATE.0, P_EDIT_RATE.1, rate_b(rate))
            .data(P_ORIGIN.0, P_ORIGIN.1, i64b(0));
        if let Some(n) = track_number {
            s.set(P_TRACK_NUMBER.0, P_TRACK_NUMBER.1, Val::Data(u32b(n)));
        }
        s
    }

    fn source_clip(&mut self, picture: bool, length: i64, mob: Option<(MobId, u32, i64)>) -> Obj {
        let dd = self.kind_def(picture);
        let (id, slot, start) = mob.unwrap_or(([0; 32], 0, 0));
        Obj::new(SOURCE_CLIP)
            .with(P_DATADEF.0, P_DATADEF.1, dd)
            .data(P_LENGTH.0, P_LENGTH.1, i64b(length))
            .data(P_SOURCE_ID.0, P_SOURCE_ID.1, id.to_vec())
            .data(P_SOURCE_SLOT_ID.0, P_SOURCE_SLOT_ID.1, u32b(slot))
            .data(P_START_TIME.0, P_START_TIME.1, i64b(start))
    }

    fn filler(&mut self, picture: bool, length: i64) -> Obj {
        let dd = self.kind_def(picture);
        Obj::new(FILLER).with(P_DATADEF.0, P_DATADEF.1, dd).data(P_LENGTH.0, P_LENGTH.1, i64b(length))
    }

    fn timecode(&mut self, start: i64, length: i64, drop: bool) -> Obj {
        let dd = self.data_def(DD_TIMECODE);
        Obj::new(TIMECODE)
            .with(P_DATADEF.0, P_DATADEF.1, dd)
            .data(P_LENGTH.0, P_LENGTH.1, i64b(length))
            .data(P_TC_START.0, P_TC_START.1, i64b(start))
            .data(P_TC_FPS.0, P_TC_FPS.1, (timecode::fps(self.rate) as u16).to_le_bytes().to_vec())
            .data(P_TC_DROP.0, P_TC_DROP.1, vec![u8::from(drop)])
    }

    /// A media's tape mob: its name (the reel), its timecode from its start, and where
    /// its file is.
    fn tape(&mut self, c: &Clip, picture: bool) -> MobId {
        let key = (media_key(c), picture);
        if let Some(id) = self.tapes.get(&key) {
            return *id;
        }
        let (start, len) = c.media.available.unwrap_or((0, 0));
        let (start, len) = (self.frames(start), self.frames(len).max(self.frames(crate::FLICKS * 3600 * 12)));
        let content = self.source_clip(picture, len, None);
        let tc = self.timecode(start, len, false);
        let slots = vec![self.timeline_slot(1, if picture { "V1" } else { "A1" }, content, Some(1), self.rate), self.timeline_slot(2, "TC1", tc, Some(1), self.rate)];
        let mut desc = Obj::new(IMPORT_DESCRIPTOR);
        if let Some(p) = &c.media.path {
            desc.set(P_LOCATOR.0, P_LOCATOR.1, Val::Vector(vec![network_locator(p)]));
        }
        let name = c.media.reel.clone().unwrap_or_else(|| c.media.name.clone());
        let id = self.mob(SOURCE_MOB, &name, slots, vec![(P_ESSENCE_DESCRIPTION.0, P_ESSENCE_DESCRIPTION.1, Val::Strong(Box::new(desc)))]);
        self.tapes.insert(key, id);
        id
    }

    /// Where clip `c`'s source time `src` (from midnight) is in its tape: frames from
    /// the tape's start.
    fn tape_frames(&self, c: &Clip, src: Flicks) -> i64 {
        self.frames(src - c.media.available.map_or(0, |a| a.0))
    }

    /// A clip whose media is referred to, not carried: a master mob for its media (and
    /// track), a file mob saying where the file is, its tape. The master's slot and where
    /// in it `c` starts.
    fn linked_master(&mut self, c: &Clip, picture: bool) -> (MobId, i64) {
        let key = (media_key(c), picture, c.media.track.clone().unwrap_or_default());
        let start = self.tape_frames(c, c.source_in);
        if let Some(id) = self.masters.get(&key) {
            return (*id, start);
        }
        let tape = self.tape(c, picture);
        let len = c.media.available.map_or_else(|| self.frames(crate::FLICKS * 3600 * 12), |a| self.frames(a.1).max(1));
        let into_tape = self.source_clip(picture, len, Some((tape, 1, 0)));
        let mut desc = if picture {
            Obj::new(CDCI_DESCRIPTOR)
                .data(P_STORED_WIDTH.0, P_STORED_WIDTH.1, u32b(1920))
                .data(P_STORED_HEIGHT.0, P_STORED_HEIGHT.1, u32b(1080))
                .data(P_FRAME_LAYOUT.0, P_FRAME_LAYOUT.1, vec![0])
                .data(P_VIDEO_LINE_MAP.0, P_VIDEO_LINE_MAP.1, [i32b(42), i32b(0)].concat())
                .data(P_ASPECT.0, P_ASPECT.1, rational(16, 9))
                .data(P_COMPONENT_WIDTH.0, P_COMPONENT_WIDTH.1, u32b(8))
                .data(P_H_SUBSAMPLING.0, P_H_SUBSAMPLING.1, u32b(2))
                .data(P_SAMPLE_RATE.0, P_SAMPLE_RATE.1, rate_b(c.media.rate))
                .data(P_FD_LENGTH.0, P_FD_LENGTH.1, i64b(len))
        } else {
            pcm_descriptor(0)
        };
        let cf = self.container(CD_EXTERNAL);
        desc.set(P_CONTAINER_FORMAT.0, P_CONTAINER_FORMAT.1, cf);
        if let Some(p) = &c.media.path {
            desc.set(P_LOCATOR.0, P_LOCATOR.1, Val::Vector(vec![network_locator(p)]));
        }
        let fslot = self.timeline_slot(1, "", into_tape, None, self.rate);
        let file = self.mob(SOURCE_MOB, &c.media.name, vec![fslot], vec![(P_ESSENCE_DESCRIPTION.0, P_ESSENCE_DESCRIPTION.1, Val::Strong(Box::new(desc)))]);
        let into_file = self.source_clip(picture, len, Some((file, 1, 0)));
        let track_number = track_number(c.media.track.as_deref());
        let mslot = self.timeline_slot(1, c.media.track.as_deref().unwrap_or(""), into_file, Some(track_number), self.rate);
        let master = self.mob(MASTER_MOB, &c.media.name, vec![mslot], vec![]);
        self.masters.insert(key, master);
        (master, start)
    }

    /// A sound clip carried as media: `range` frames of it (from where the clip starts
    /// in it, maybe before), its handles added as its media allows, written out. Its
    /// master mob and where in that the clip starts.
    fn carried_master(&mut self, ti: usize, ci: usize, c: &Clip, from: i64, len: i64, opts: &Options, sound: &mut dyn SoundSource) -> Result<Option<(MobId, i64)>> {
        let frame = self.rate.frame();
        let samples = |frames: i64| (frames * frame).div_euclid(FLICKS_PER_SAMPLE);
        let (mut before, mut after) = sound.room(ti, ci).unwrap_or((0, 0));
        // No more than the media's own extent says, where it says.
        if let Some((start, length)) = c.media.available.filter(|a| a.1 > 0) {
            let end_used = c.source_in + c.dur;
            before = before.min((c.source_in - start).max(0) / FLICKS_PER_SAMPLE);
            after = after.min((start + length - end_used).max(0) / FLICKS_PER_SAMPLE);
        }
        let handle = self.frames(opts.handles);
        // The handles, in whole frames that are there.
        let h_before = handle.min(((before - samples(-from).max(0)).max(0) * FLICKS_PER_SAMPLE) / frame);
        let used_after = from + len - self.frames(c.dur);
        let h_after = handle.min(((after - samples(used_after).max(0)).max(0) * FLICKS_PER_SAMPLE) / frame);
        let first = from - h_before;
        let frames = len + h_before + h_after;
        let (s0, n) = (samples(first), samples(first + frames) - samples(first));
        let stem = (opts.file_stem)(&format!("{} {}", c.name, c.media.track.as_deref().unwrap_or("")));
        let count = self.names.entry(stem.clone()).or_insert(0);
        *count += 1;
        let stem = if *count == 1 { stem } else { format!("{stem} {count}") };
        let tc = c.source_in + first * frame;
        let (path, offset, temp) = match &opts.sound {
            SoundMedia::Beside(dir) => (dir.join(format!("{stem}.wav")), 0, false),
            _ => (self.temp_dir(opts)?.join(format!("{stem}.pcm")), 0, true),
        };
        let wrote = write_sound(&path, ti, ci, s0, n, temp, tc.div_euclid(FLICKS_PER_SAMPLE), &c.name, sound)?;
        let Some(header) = wrote else {
            let _ = std::fs::remove_file(&path);
            return Ok(None);
        };
        if temp {
            self.temps.push(path.clone());
        } else {
            self.files.push(path.clone());
        }
        let tape = self.tape(c, false);
        let into_tape = self.source_clip(false, frames, Some((tape, 1, self.tape_frames(c, tc))));
        let mut desc = match &opts.sound {
            SoundMedia::Beside(_) => {
                let cf = self.container(CD_EXTERNAL);
                Obj::new(WAVE_DESCRIPTOR)
                    .data(P_SAMPLE_RATE.0, P_SAMPLE_RATE.1, rational(SAMPLE_RATE, 1))
                    .data(P_FD_LENGTH.0, P_FD_LENGTH.1, i64b(n))
                    .data(P_WAVE_SUMMARY.0, P_WAVE_SUMMARY.1, header)
                    .with(P_CONTAINER_FORMAT.0, P_CONTAINER_FORMAT.1, cf)
                    .with(P_LOCATOR.0, P_LOCATOR.1, Val::Vector(vec![network_locator(&path.to_string_lossy())]))
            }
            _ => {
                let cf = self.container(CD_AAF);
                pcm_descriptor(n).with(P_CONTAINER_FORMAT.0, P_CONTAINER_FORMAT.1, cf)
            }
        };
        let fslot = self.timeline_slot(1, "", into_tape, None, self.rate);
        let fname = match &opts.sound {
            SoundMedia::Beside(_) => path.file_name().map_or_else(|| stem.clone(), |f| f.to_string_lossy().into_owned()),
            _ => stem.clone(),
        };
        if let Some(p) = &c.media.path
            && opts.sound == SoundMedia::Embed
        {
            // Where it came from, for a system that wants to go back to it.
            desc.set(P_LOCATOR.0, P_LOCATOR.1, Val::Vector(vec![network_locator(p)]));
        }
        let file = self.mob(SOURCE_MOB, &fname, vec![fslot], vec![(P_ESSENCE_DESCRIPTION.0, P_ESSENCE_DESCRIPTION.1, Val::Strong(Box::new(desc)))]);
        if !matches!(opts.sound, SoundMedia::Beside(_)) {
            let ed = Obj::new(ESSENCE_DATA).data(P_ED_MOB_ID.0, P_ED_MOB_ID.1, file.to_vec()).with(P_ED_DATA.0, P_ED_DATA.1, Val::Stream(StreamData::File(path, offset)));
            self.essence.push((file, ed));
        }
        let into_file = self.source_clip(false, frames, Some((file, 1, 0)));
        let track_number = track_number(c.media.track.as_deref());
        let mslot = self.timeline_slot(1, c.media.track.as_deref().unwrap_or("A1"), into_file, Some(track_number), self.rate);
        let master = self.mob(MASTER_MOB, &c.name, vec![mslot], vec![]);
        Ok(Some((master, h_before)))
    }

    fn temp_dir(&mut self, _opts: &Options) -> Result<PathBuf> {
        // Next to the AAF (not /tmp, often memory): set by write().
        Ok(self.temps.first().cloned().expect("the temporary folder is made first"))
    }

    fn transition(&mut self, picture: bool, tr: &Transition, b: i64, a: i64, at: &str) -> Obj {
        let op = if picture { OP_VIDEO_DISSOLVE } else { OP_MONO_AUDIO_DISSOLVE };
        if picture && tr.kind != "dissolve" {
            self.report.add("Wipes, dips and the rest written as dissolves (AAF's own transitions are dissolves)", format!("{} ({at})", tr.kind));
        }
        let opv = self.operation(op);
        let dd = self.kind_def(picture);
        let dd2 = self.kind_def(picture);
        let group = Obj::new(OPERATION_GROUP).with(P_DATADEF.0, P_DATADEF.1, dd).data(P_LENGTH.0, P_LENGTH.1, i64b(a + b)).with(P_OPERATION.0, P_OPERATION.1, opv);
        Obj::new(TRANSITION)
            .with(P_DATADEF.0, P_DATADEF.1, dd2)
            .data(P_LENGTH.0, P_LENGTH.1, i64b(a + b))
            .with(P_TRANSITION_OPGROUP.0, P_TRANSITION_OPGROUP.1, Val::Strong(Box::new(group)))
            .data(P_CUT_POINT.0, P_CUT_POINT.1, i64b(b))
    }

    /// `inner` in an effect with one parameter: a constant, or points (time as a
    /// fraction of its length, value).
    fn effect(&mut self, op: Auid, param: Auid, length: i64, inner: Obj, value: &Level) -> Obj {
        let opv = self.operation(op);
        let dd = self.kind_def(false);
        let p = match value {
            Level::Constant(v) => Obj::new(CONSTANT_VALUE).data(P_PARAM_DEFINITION.0, P_PARAM_DEFINITION.1, param.to_vec()).data(P_CONSTANT_VALUE.0, P_CONSTANT_VALUE.1, indirect_rational(*v)),
            Level::Points(points) => {
                let interp = self.interpolation(ID_LINEAR);
                let list = points
                    .iter()
                    .map(|(t, v)| {
                        let (n, d) = fraction(*t);
                        Obj::new(CONTROL_POINT).data(P_CP_TIME.0, P_CP_TIME.1, rational(n, d)).data(P_CP_VALUE.0, P_CP_VALUE.1, indirect_rational(*v))
                    })
                    .collect();
                Obj::new(VARYING_VALUE).data(P_PARAM_DEFINITION.0, P_PARAM_DEFINITION.1, param.to_vec()).with(P_INTERPOLATION.0, P_INTERPOLATION.1, interp).with(P_POINT_LIST.0, P_POINT_LIST.1, Val::Vector(list))
            }
        };
        Obj::new(OPERATION_GROUP)
            .with(P_DATADEF.0, P_DATADEF.1, dd)
            .data(P_LENGTH.0, P_LENGTH.1, i64b(length))
            .with(P_OPERATION.0, P_OPERATION.1, opv)
            .with(P_INPUT_SEGMENTS.0, P_INPUT_SEGMENTS.1, Val::Vector(vec![inner]))
            .with(P_PARAMETERS.0, P_PARAMETERS.1, Val::Vector(vec![p]))
    }

    /// One clip's segment: its source clip, its speed, its sound's level and pan, and
    /// what editbrain keeps of it. `from` is where it starts in its source, in frames from
    /// the clip's own start (negative: in its handle, for a transition).
    fn clip_segment(&mut self, ti: usize, ci: usize, c: &Clip, from: i64, len: i64, opts: &Options, sound: &mut Option<&mut dyn SoundSource>) -> Result<Obj> {
        let picture = self.tl.tracks[ti].kind == Kind::Video;
        let at = place(self.tl, &self.tl.tracks[ti].name, c.start);
        let offline = c.media.path.is_none() && c.media.available.is_none();
        let mut src_len = len;
        if let Some(s) = c.speed.filter(|s| (*s - 1.0).abs() > 1e-9) {
            src_len = ((len as f64) * s).round() as i64;
        }
        let mut seg = if !picture && opts.sound != SoundMedia::Link && sound.is_some() {
            let s = sound.as_deref_mut().unwrap();
            match self.carried_master(ti, ci, c, from, src_len, opts, s)? {
                Some((master, start)) => self.source_clip(false, src_len, Some((master, 1, start))),
                None => {
                    self.report.add("Sound whose media couldn't be read, referred to by its file instead", format!("{} ({at})", c.name));
                    let (m, start) = self.linked_master(c, false);
                    self.source_clip(false, src_len, Some((m, 1, start + from)))
                }
            }
        } else if offline {
            self.report.add("Clips with no media written offline", format!("{} ({at})", c.name));
            self.source_clip(picture, src_len, None)
        } else {
            let (m, start) = self.linked_master(c, picture);
            self.source_clip(picture, src_len, Some((m, 1, start + from)))
        };
        if src_len != len {
            let s = src_len as f64 / len.max(1) as f64;
            if picture {
                seg = self.speed(seg, len, s);
            } else {
                self.report.add("Speed changes on sound left out (the sound plays at its own speed)", format!("{} ({at})", c.name));
                seg.set(P_LENGTH.0, P_LENGTH.1, Val::Data(i64b(len)));
            }
        }
        if !picture {
            let (gain, pan) = mix_of(c, from, len, self.rate);
            if let Some(g) = gain {
                seg = self.effect(OP_MONO_AUDIO_GAIN, PD_AMPLITUDE, len, seg, &g);
            }
            if let Some(p) = pan {
                seg = self.effect(OP_MONO_AUDIO_PAN, PD_PAN, len, seg, &p);
            }
        }
        let keep = json!({"name": c.name, "enabled": c.enabled, "metadata": c.metadata, "media": c.media, "transition": c.transition, "transition_out": c.transition_out, "markers": c.markers, "speed": c.speed});
        seg.set(P_COMP_ATTRIBUTES.0, P_COMP_ATTRIBUTES.1, Val::Vector(tagged_json(&keep)));
        Ok(seg)
    }

    fn speed(&mut self, inner: Obj, len: i64, s: f64) -> Obj {
        let opv = self.operation(OP_SPEED_CONTROL);
        let dd = self.kind_def(true);
        // AAF's SpeedRatio is record time over source time: a clip at twice speed is 1/2.
        let p = Obj::new(CONSTANT_VALUE).data(P_PARAM_DEFINITION.0, P_PARAM_DEFINITION.1, PD_SPEED_RATIO.to_vec()).data(P_CONSTANT_VALUE.0, P_CONSTANT_VALUE.1, indirect_rational(1.0 / s));
        Obj::new(OPERATION_GROUP)
            .with(P_DATADEF.0, P_DATADEF.1, dd)
            .data(P_LENGTH.0, P_LENGTH.1, i64b(len))
            .with(P_OPERATION.0, P_OPERATION.1, opv)
            .with(P_INPUT_SEGMENTS.0, P_INPUT_SEGMENTS.1, Val::Vector(vec![inner]))
            .with(P_PARAMETERS.0, P_PARAMETERS.1, Val::Vector(vec![p]))
    }

    /// A track as a Sequence: fillers in its gaps, its transitions overlapping the clips
    /// either side as AAF has them (the outgoing clip runs on past the cut, the incoming
    /// starts before it).
    fn track(&mut self, ti: usize, opts: &Options, sound: &mut Option<&mut dyn SoundSource>) -> Result<(Obj, i64)> {
        let t = &self.tl.tracks[ti];
        let picture = t.kind == Kind::Video;
        let mut comps: Vec<Obj> = Vec::new();
        // The sequence's position after what is in `comps`, and whether the last is a
        // clip ending there (for an incoming transition to extend).
        let mut pos = 0i64;
        let mut last_clip_end: Option<i64> = None;
        let total = self.frames(self.tl.length());
        let n = t.clips.len();
        for ci in 0..n {
            let c = &self.tl.tracks[ti].clips[ci];
            let (s, e) = (self.frames(c.start), self.frames(c.start + c.dur));
            if e <= s {
                continue;
            }
            let at = place(self.tl, &self.tl.tracks[ti].name, c.start);
            let mut tb = 0;
            let mut tr_obj = None;
            if let Some((b, a)) = self.incoming(ti, ci, pos, last_clip_end) {
                if last_clip_end != Some(s) {
                    let f = self.filler(picture, s + a - pos);
                    comps.push(f);
                }
                let tr = c.transition.clone().expect("a transition");
                tr_obj = Some(self.transition(picture, &tr, b, a, &at));
                tb = b;
                pos = s - b;
            }
            if let Some(tr) = tr_obj {
                comps.push(tr);
            } else if pos < s {
                let f = self.filler(picture, s - pos);
                comps.push(f);
            }
            // The next clip's dissolve from this one: this runs on past its end under it.
            let next_after = match self.tl.tracks[ti].clips.get(ci + 1) {
                Some(n) if self.frames(n.start) == e => self.incoming(ti, ci + 1, e, Some(e)).map_or(0, |(_, a)| a),
                _ => 0,
            };
            // Its fade out, if there is room after it.
            let next_start = self.tl.tracks[ti].clips.get(ci + 1).map(|n| self.frames(n.start));
            let out = c.transition_out.as_ref().and_then(|tr| {
                let (b, a) = (self.frames(tr.before), self.frames(tr.after));
                let room = next_start.map_or(i64::MAX, |n| n - e);
                if b + a <= 0 {
                    None
                } else if a > room || next_start == Some(e) {
                    Some(Err(()))
                } else {
                    Some(Ok((tr.clone(), b, a)))
                }
            });
            let ta = match &out {
                Some(Ok((_, _, a))) => *a,
                Some(Err(())) => {
                    self.report.add("Fade outs with the next clip right after them left out (AAF has no room for them there)", at.clone());
                    next_after
                }
                None => next_after,
            };
            let len = e - s + tb + ta;
            let seg = self.clip_segment(ti, ci, c, -tb, len, opts, sound)?;
            comps.push(seg);
            pos = e + ta;
            last_clip_end = Some(e);
            if let Some(Ok((tr, b, a))) = out {
                let tobj = self.transition(picture, &tr, b, a, &at);
                comps.push(tobj);
                pos = e - b;
                let f = self.filler(picture, b + a);
                comps.push(f);
                pos += b + a;
                last_clip_end = None;
            }
        }
        if pos < total {
            let f = self.filler(picture, total - pos);
            comps.push(f);
        }
        let dd = self.kind_def(picture);
        let len = total.max(pos);
        Ok((Obj::new(SEQUENCE).with(P_DATADEF.0, P_DATADEF.1, dd).data(P_LENGTH.0, P_LENGTH.1, i64b(len)).with(P_COMPONENTS.0, P_COMPONENTS.1, Val::Vector(comps)), len))
    }

    /// Clip `ci`'s dissolve in as (frames before its cut, after), fitted: from nothing it
    /// can only run back over the gap before it (the sequence is at `pos`).
    fn incoming(&self, ti: usize, ci: usize, pos: i64, last_clip_end: Option<i64>) -> Option<(i64, i64)> {
        let c = &self.tl.tracks[ti].clips[ci];
        let tr = c.transition.as_ref()?;
        let s = self.frames(c.start);
        let (mut b, a) = (self.frames(tr.before), self.frames(tr.after));
        if last_clip_end != Some(s) {
            b = b.min(s - pos).max(0);
        }
        (b + a > 0).then_some((b, a))
    }

    fn markers(&mut self, picture_slots: &[u32]) -> Option<Obj> {
        let mut all: Vec<(Flicks, &crate::Marker)> = self.tl.markers.iter().map(|m| (m.at, m)).collect();
        for t in &self.tl.tracks {
            for c in &t.clips {
                all.extend(c.markers.iter().map(|m| (c.start + m.at, m)));
            }
        }
        if all.is_empty() {
            return None;
        }
        all.sort_by_key(|m| m.0);
        if all.iter().any(|(_, m)| !m.colour.is_empty() && m.colour != "RED") {
            self.report.add("Marker colors left out (Avid keeps them in its own extension; markers come in red)", "");
        }
        let mut comps = Vec::new();
        for (at, m) in all {
            let dd = self.data_def(DD_DESCRIPTIVE);
            let text = if m.comment.is_empty() { m.name.clone() } else if m.name.is_empty() { m.comment.clone() } else { format!("{}: {}", m.name, m.comment) };
            let mut d = Obj::new(DESCRIPTIVE_MARKER)
                .with(P_DATADEF.0, P_DATADEF.1, dd)
                .data(P_LENGTH.0, P_LENGTH.1, i64b(self.frames(m.dur).max(1)))
                .data(P_POSITION.0, P_POSITION.1, i64b(self.frames(at)))
                .data(P_COMMENT.0, P_COMMENT.1, utf16z(&text));
            // The track it's on (Avid's markers belong to one): the first picture track's,
            // else the first track's.
            let on = picture_slots.first().copied().unwrap_or(2);
            d.set(P_DESCRIBED_SLOTS.0, P_DESCRIBED_SLOTS.1, Val::Data(on.to_le_bytes().to_vec()));
            comps.push(d);
        }
        let dd = self.data_def(DD_DESCRIPTIVE);
        let seq = Obj::new(SEQUENCE).with(P_DATADEF.0, P_DATADEF.1, dd).with(P_COMPONENTS.0, P_COMPONENTS.1, Val::Vector(comps));
        Some(
            Obj::new(EVENT_MOB_SLOT)
                .data(P_SLOT_ID.0, P_SLOT_ID.1, u32b(1000))
                .data(P_SLOT_NAME.0, P_SLOT_NAME.1, utf16z("Markers"))
                .with(P_SEGMENT.0, P_SEGMENT.1, Val::Strong(Box::new(seq)))
                .data(P_TRACK_NUMBER.0, P_TRACK_NUMBER.1, u32b(1))
                .data(P_EVENT_EDIT_RATE.0, P_EVENT_EDIT_RATE.1, rate_b(self.rate)),
        )
    }

    fn dictionary(&mut self) -> Obj {
        let def = |class: Auid, id: &Auid, name: &str| {
            Obj::new(class).data(P_DEF_ID.0, P_DEF_ID.1, id.to_vec()).data(P_DEF_NAME.0, P_DEF_NAME.1, utf16z(name)).data(P_DEF_DESCRIPTION.0, P_DEF_DESCRIPTION.1, utf16z(""))
        };
        let set = |items: Vec<(Vec<u8>, Obj)>| Val::Set { key_pid: P_DEF_ID.0, key_size: 16, items };
        let mut d = Obj::new(DICTIONARY);
        let data: Vec<_> = self.data_defs.iter().map(|id| (id.to_vec(), def(DATA_DEFINITION, id, data_def_name(id)))).collect();
        let containers: Vec<_> = self.containers.iter().map(|id| (id.to_vec(), def(CONTAINER_DEFINITION, id, if *id == CD_AAF { "AAF" } else { "External" }))).collect();
        let mut ops = Vec::new();
        for op in self.operations.clone() {
            let dd = self.weak(&TABLE_DATA, P_DEF_ID.0, &op_data_def(&op));
            let params: Vec<Vec<u8>> = op_params(&op).iter().map(|p| p.to_vec()).collect();
            let table = self.table.index(&TABLE_PARAMETERS);
            let mut o = def(OPERATION_DEFINITION, &op, op_name(&op))
                .with(P_OPDEF_DATADEF.0, P_OPDEF_DATADEF.1, dd)
                .data(P_OPDEF_TIMEWARP.0, P_OPDEF_TIMEWARP.1, vec![u8::from(op == OP_SPEED_CONTROL)])
                .data(P_OPDEF_CATEGORY.0, P_OPDEF_CATEGORY.1, OPERATION_CATEGORY_EFFECT.to_vec())
                .data(P_OPDEF_INPUTS.0, P_OPDEF_INPUTS.1, i32b(op_inputs(&op)));
            if !params.is_empty() {
                o.set(P_OPDEF_PARAMS.0, P_OPDEF_PARAMS.1, Val::WeakSet { table, key_pid: P_DEF_ID.0, keys: params });
            }
            if op_inputs(&op) == 1 {
                o.set(P_OPDEF_BYPASS.0, P_OPDEF_BYPASS.1, Val::Data(u32b(1)));
            }
            ops.push((op.to_vec(), o));
        }
        let params: Vec<_> = self
            .parameters
            .clone()
            .iter()
            .map(|p| {
                let ty = Val::Weak { table: 1, key_pid: PID_TYPEDEF_ID, key: T_RATIONAL.to_vec() };
                (p.to_vec(), def(PARAMETER_DEFINITION, p, param_name(p)).with(P_PARAMDEF_TYPE.0, P_PARAMDEF_TYPE.1, ty))
            })
            .collect();
        let interps: Vec<_> = self.interpolations.iter().map(|i| (i.to_vec(), def(INTERPOLATION_DEFINITION, i, if *i == ID_LINEAR { "LinearInterp" } else { "ConstantInterp" }))).collect();
        d.set(P_DATA_DEFS.0, P_DATA_DEFS.1, set(data));
        if !containers.is_empty() {
            d.set(P_CONTAINER_DEFS.0, P_CONTAINER_DEFS.1, set(containers));
        }
        if !ops.is_empty() {
            d.set(P_OPERATION_DEFS.0, P_OPERATION_DEFS.1, set(ops));
        }
        if !params.is_empty() {
            d.set(P_PARAMETER_DEFS.0, P_PARAMETER_DEFS.1, set(params));
        }
        if !interps.is_empty() {
            d.set(P_INTERPOLATION_DEFS.0, P_INTERPOLATION_DEFS.1, set(interps));
        }
        d
    }
}

fn media_key(c: &Clip) -> String {
    c.media.path.clone().unwrap_or_else(|| format!("{}\u{0}{}", c.media.name, c.media.reel.clone().unwrap_or_default()))
}

fn track_number(track: Option<&str>) -> u32 {
    track.and_then(|t| t.trim_start_matches(|c: char| !c.is_ascii_digit()).parse().ok()).unwrap_or(1)
}

fn network_locator(path: &str) -> Obj {
    Obj::new(NETWORK_LOCATOR).data(P_URL.0, P_URL.1, utf16z(&crate::otio::file_url(path)))
}

fn pcm_descriptor(samples: i64) -> Obj {
    Obj::new(PCM_DESCRIPTOR)
        .data(P_SAMPLE_RATE.0, P_SAMPLE_RATE.1, rational(SAMPLE_RATE, 1))
        .data(P_FD_LENGTH.0, P_FD_LENGTH.1, i64b(samples))
        .data(P_AUDIO_RATE.0, P_AUDIO_RATE.1, rational(SAMPLE_RATE, 1))
        .data(P_CHANNELS.0, P_CHANNELS.1, u32b(1))
        .data(P_QUANTIZATION.0, P_QUANTIZATION.1, u32b(24))
        .data(P_BLOCK_ALIGN.0, P_BLOCK_ALIGN.1, 3u16.to_le_bytes().to_vec())
        .data(P_AVERAGE_BPS.0, P_AVERAGE_BPS.1, u32b((SAMPLE_RATE * 3) as u32))
}

fn op_data_def(op: &Auid) -> Auid {
    if [OP_VIDEO_DISSOLVE, OP_SPEED_CONTROL].contains(op) { DD_PICTURE } else { DD_SOUND }
}

fn op_params(op: &Auid) -> &'static [Auid] {
    match *op {
        OP_MONO_AUDIO_GAIN => &[PD_AMPLITUDE],
        OP_MONO_AUDIO_PAN => &[PD_PAN],
        OP_SPEED_CONTROL => &[PD_SPEED_RATIO],
        _ => &[],
    }
}

fn op_inputs(op: &Auid) -> i32 {
    if [OP_VIDEO_DISSOLVE, OP_MONO_AUDIO_DISSOLVE].contains(op) { 2 } else { 1 }
}

fn op_name(op: &Auid) -> &'static str {
    match *op {
        OP_VIDEO_DISSOLVE => "Video Dissolve",
        OP_MONO_AUDIO_DISSOLVE => "Mono Audio Dissolve",
        OP_MONO_AUDIO_GAIN => "Mono Audio Gain",
        OP_MONO_AUDIO_PAN => "Mono Audio Pan",
        OP_SPEED_CONTROL => "Video Speed Control",
        _ => "Effect",
    }
}

fn param_name(p: &Auid) -> &'static str {
    match *p {
        PD_AMPLITUDE => "Amplitude",
        PD_PAN => "Pan",
        PD_SPEED_RATIO => "SpeedRatio",
        _ => "Level",
    }
}

fn data_def_name(d: &Auid) -> &'static str {
    match *d {
        DD_PICTURE => "Picture",
        DD_SOUND => "Sound",
        DD_TIMECODE => "Timecode",
        DD_DESCRIPTIVE => "DescriptiveMetadata",
        _ => "Data",
    }
}

/// A sound clip's level or pan: one value or points (a fraction of its length, value).
#[derive(Clone, Debug, PartialEq)]
pub enum Level {
    Constant(f64),
    Points(Vec<(f64, f64)>),
}

/// A clip's gain (a multiple) and pan (0 left, 1/2 center, 1 right) as AAF has them,
/// from the engine's mix for it (`metadata["mix"]`: "gain" a number or [[flicks from
/// the clip's start, gain]...], "pan" -1 to 1 likewise), for its segment starting
/// `from` frames into it; None where they are unity and center.
fn mix_of(c: &Clip, from: i64, len: i64, rate: Rate) -> (Option<Level>, Option<Level>) {
    let mix = &c.metadata["mix"];
    let span = (len as f64 * rate.frame() as f64).max(1.0);
    let offset = (from * rate.frame()) as f64;
    let read = |v: &Value, map: &dyn Fn(f64) -> f64, unity: f64| -> Option<Level> {
        if let Some(x) = v.as_f64() {
            return ((x - unity).abs() > 1e-6).then(|| Level::Constant(map(x)));
        }
        let all: Vec<(f64, f64)> = v.as_array()?.iter().filter_map(|p| Some(((p[0].as_f64()? - offset) / span, map(p[1].as_f64()?)))).collect();
        let pts = window(&all);
        match pts.len() {
            0 => None,
            1 => ((pts[0].1 - map(unity)).abs() > 1e-6).then(|| Level::Constant(pts[0].1)),
            _ => Some(Level::Points(pts)),
        }
    };
    (read(&mix["gain"], &|g| g, 1.0), read(&mix["pan"], &|p| (p.clamp(-1.0, 1.0) + 1.0) / 2.0, 0.0))
}

/// Points (time, value) cut to the segment, times 0 to 1: the values at its ends
/// interpolated from those either side, none twice at a time, none on a straight line
/// between its neighbors.
fn window(all: &[(f64, f64)]) -> Vec<(f64, f64)> {
    let at = |t: f64| -> Option<f64> {
        let after = all.iter().position(|p| p.0 >= t)?;
        if after == 0 || all[after].0 == t {
            return Some(all[after].1);
        }
        let (a, b) = (all[after - 1], all[after]);
        Some(a.1 + (b.1 - a.1) * (t - a.0) / (b.0 - a.0))
    };
    let mut out: Vec<(f64, f64)> = Vec::new();
    let first = at(0.0).or(all.last().map(|p| p.1));
    let last = at(1.0).or(all.last().map(|p| p.1));
    if let Some(v) = first {
        out.push((0.0, v));
    }
    for p in all.iter().filter(|p| p.0 > 0.0 && p.0 < 1.0) {
        out.push(*p);
    }
    if let Some(v) = last {
        out.push((1.0, v));
    }
    out.dedup_by(|b, a| (b.0 - a.0).abs() < 1e-9);
    // Straight-line points add nothing.
    let mut kept: Vec<(f64, f64)> = Vec::new();
    for (i, p) in out.iter().enumerate() {
        if let (Some(a), Some(b)) = (kept.last(), out.get(i + 1)) {
            let line = a.1 + (b.1 - a.1) * (p.0 - a.0) / (b.0 - a.0);
            if (line - p.1).abs() < 1e-6 {
                continue;
            }
        }
        kept.push(*p);
    }
    kept
}

/// Writes `n` samples of a sound clip from sample `s0` (from its first): a Broadcast WAV
/// stamped `time_ref` samples after midnight, or (`raw`) its samples alone. The WAV
/// header for a WAVEDescriptor's Summary; None if the media couldn't be read.
fn write_sound(path: &Path, ti: usize, ci: usize, s0: i64, n: i64, raw: bool, time_ref: i64, name: &str, sound: &mut dyn SoundSource) -> Result<Option<Vec<u8>>> {
    let data_len = (n * 3) as u32;
    let mut header = Vec::new();
    let mut fmt = Vec::new();
    fmt.extend_from_slice(&1u16.to_le_bytes()); // PCM
    fmt.extend_from_slice(&1u16.to_le_bytes()); // mono
    fmt.extend_from_slice(&(SAMPLE_RATE as u32).to_le_bytes());
    fmt.extend_from_slice(&((SAMPLE_RATE * 3) as u32).to_le_bytes());
    fmt.extend_from_slice(&3u16.to_le_bytes());
    fmt.extend_from_slice(&24u16.to_le_bytes());
    let mut bext = vec![0u8; 602];
    let desc = name.as_bytes();
    bext[..desc.len().min(255)].copy_from_slice(&desc[..desc.len().min(255)]);
    bext[256..265].copy_from_slice(b"editbrain");
    bext[338..346].copy_from_slice(&(time_ref.max(0) as u64).to_le_bytes());
    bext[346..348].copy_from_slice(&1u16.to_le_bytes());
    let riff_len = 4 + (8 + bext.len()) + (8 + fmt.len()) + 8 + data_len as usize;
    header.extend_from_slice(b"RIFF");
    header.extend_from_slice(&(riff_len as u32).to_le_bytes());
    header.extend_from_slice(b"WAVE");
    let mut summary = header.clone();
    header.extend_from_slice(b"bext");
    header.extend_from_slice(&(bext.len() as u32).to_le_bytes());
    header.extend_from_slice(&bext);
    for h in [&mut header, &mut summary] {
        h.extend_from_slice(b"fmt ");
        h.extend_from_slice(&(fmt.len() as u32).to_le_bytes());
        h.extend_from_slice(&fmt);
    }
    header.extend_from_slice(b"data");
    header.extend_from_slice(&data_len.to_le_bytes());
    let mut out = BufWriter::new(File::create(path).with_context(|| tx!("creating {path}", path = path.display()))?);
    if !raw {
        out.write_all(&header)?;
    }
    let mut buf = vec![0f32; 48_000];
    let mut bytes = Vec::with_capacity(buf.len() * 3);
    let mut done = 0i64;
    while done < n {
        let k = ((n - done) as usize).min(buf.len());
        if !sound.read(ti, ci, s0 + done, &mut buf[..k])? {
            return Ok(None);
        }
        bytes.clear();
        for &v in &buf[..k] {
            let i = (v.clamp(-1.0, 1.0) as f64 * 8_388_607.0).round() as i32;
            bytes.extend_from_slice(&i.to_le_bytes()[..3]);
        }
        out.write_all(&bytes)?;
        done += k as i64;
    }
    out.flush()?;
    Ok(Some(summary))
}

/// Writes `tl` as an AAF at `path`. The report, and the files written beside it.
pub fn write(tl: &Timeline, path: &Path, opts: &Options, mut sound: Option<&mut dyn SoundSource>) -> Result<(Report, Vec<PathBuf>)> {
    let mut w = Writer {
        tl,
        rate: tl.rate,
        table: Table::default(),
        report: Report::default(),
        mobs: Vec::new(),
        essence: Vec::new(),
        data_defs: Vec::new(),
        containers: Vec::new(),
        operations: Vec::new(),
        parameters: Vec::new(),
        interpolations: Vec::new(),
        tapes: HashMap::new(),
        masters: HashMap::new(),
        files: Vec::new(),
        temps: Vec::new(),
        names: HashMap::new(),
    };
    // The MetaDictionary's own entries first (metadict.bin's weak references use them).
    w.table.index(&[0x0001, 0x0003]);
    w.table.index(&[0x0001, 0x0004]);
    w.table.index(&TABLE_DATA);
    let carry = sound.is_some() && opts.sound != SoundMedia::Link && tl.tracks.iter().any(|t| t.kind == Kind::Audio && !t.clips.is_empty());
    if carry {
        let stem = path.file_stem().map_or_else(|| "cut".into(), |s| s.to_string_lossy().into_owned());
        let dir = path.with_file_name(format!(".{} sound being written", (opts.file_stem)(&stem)));
        std::fs::create_dir_all(&dir).with_context(|| tx!("making {dir}", dir = dir.display()))?;
        w.temps.push(dir);
        if let SoundMedia::Beside(d) = &opts.sound {
            std::fs::create_dir_all(d).with_context(|| tx!("making {dir}", dir = d.display()))?;
        }
    }
    let result = (|| -> Result<()> {
        let rate = tl.rate;
        let length = w.frames(tl.length());
        let mut slots = Vec::new();
        let drop = tl.metadata["drop_frame"].as_bool().unwrap_or(false) && timecode::can_drop(rate);
        let tc = w.timecode(w.frames(tl.start), length, drop);
        slots.push(w.timeline_slot(1, "TC1", tc, Some(1), rate));
        let mut picture_slots = Vec::new();
        let (mut v, mut a) = (0u32, 0u32);
        for ti in 0..tl.tracks.len() {
            let t = &tl.tracks[ti];
            let picture = t.kind == Kind::Video;
            let number = if picture {
                v += 1;
                v
            } else {
                a += 1;
                a
            };
            let (seq, _) = w.track(ti, opts, &mut sound)?;
            let id = 2 + ti as u32;
            if picture {
                picture_slots.push(id);
            }
            let name = if t.name.is_empty() { format!("{}{number}", if picture { "V" } else { "A" }) } else { t.name.clone() };
            slots.push(w.timeline_slot(id, &name, seq, Some(number), rate));
        }
        if let Some(m) = w.markers(&picture_slots) {
            slots.push(m);
        }
        let keep = json!({
            "timeline": tl.metadata,
            "start": tl.start,
            "tracks": tl.tracks.iter().map(|t| json!({"name": t.name, "metadata": t.metadata})).collect::<Vec<_>>(),
            "markers": tl.markers,
        });
        w.mob(
            COMPOSITION_MOB,
            &tl.name,
            slots,
            vec![(P_USAGE.0, P_USAGE.1, Val::Data(USAGE_TOP_LEVEL.to_vec())), (P_MOB_ATTRIBUTES.0, P_MOB_ATTRIBUTES.1, Val::Vector(tagged_json(&keep)))],
        );
        // The composition first, as other writers put it.
        let comp = w.mobs.pop().unwrap();
        w.mobs.insert(0, comp);
        Ok(())
    })();
    if let Err(e) = result {
        cleanup(&w.temps);
        for f in &w.files {
            let _ = std::fs::remove_file(f);
        }
        return Err(e);
    }
    let dictionary = w.dictionary();
    let mut content = Obj::new(CONTENT_STORAGE);
    let mobs: Vec<(Vec<u8>, Obj)> = std::mem::take(&mut w.mobs).into_iter().map(|(id, m)| (id.to_vec(), m)).collect();
    content.set(P_MOBS.0, P_MOBS.1, Val::Set { key_pid: P_MOB_ID.0, key_size: 32, items: mobs });
    if !w.essence.is_empty() {
        let ed: Vec<(Vec<u8>, Obj)> = std::mem::take(&mut w.essence).into_iter().map(|(id, m)| (id.to_vec(), m)).collect();
        content.set(P_ESSENCE_DATA.0, P_ESSENCE_DATA.1, Val::Set { key_pid: P_ED_MOB_ID.0, key_size: 32, items: ed });
    }
    let ident = Obj::new(IDENTIFICATION)
        .data(P_COMPANY.0, P_COMPANY.1, utf16z("editbrain"))
        .data(P_PRODUCT.0, P_PRODUCT.1, utf16z("editbrain"))
        .data(P_PRODUCT_VERSION_STRING.0, P_PRODUCT_VERSION_STRING.1, utf16z(env!("CARGO_PKG_VERSION")))
        .data(P_PRODUCT_ID.0, P_PRODUCT_ID.1, PRODUCT_ID.to_vec())
        .data(P_ID_DATE.0, P_ID_DATE.1, timestamp())
        .data(P_PLATFORM.0, P_PLATFORM.1, utf16z("Linux"))
        .data(P_GENERATION.0, P_GENERATION.1, store::fresh_bits().to_vec());
    let header = Obj::new(HEADER)
        .data(P_BYTE_ORDER.0, P_BYTE_ORDER.1, 0x4949i16.to_le_bytes().to_vec())
        .data(P_HEADER_MODIFIED.0, P_HEADER_MODIFIED.1, timestamp())
        .with(P_CONTENT.0, P_CONTENT.1, Val::Strong(Box::new(content)))
        .with(P_DICTIONARY.0, P_DICTIONARY.1, Val::Strong(Box::new(dictionary)))
        .data(P_VERSION.0, P_VERSION.1, vec![1, 1])
        .with(P_IDENTIFICATION_LIST.0, P_IDENTIFICATION_LIST.1, Val::Vector(vec![ident]))
        .data(P_OBJECT_MODEL_VERSION.0, P_OBJECT_MODEL_VERSION.1, u32b(1))
        .data(P_OPERATIONAL_PATTERN.0, P_OPERATIONAL_PATTERN.1, OPERATIONAL_PATTERN_EDIT.to_vec());
    let root = vec![(P_ROOT_HEADER.0, P_ROOT_HEADER.1, Val::Strong(Box::new(header)))];
    let wrote = store::write_file(path, ROOT, root, METADICT, &w.table);
    cleanup(&w.temps);
    if let Err(e) = wrote {
        let _ = std::fs::remove_file(path);
        for f in &w.files {
            let _ = std::fs::remove_file(f);
        }
        return Err(e);
    }
    match &opts.sound {
        SoundMedia::Embed if carry => w.report.add(format!("Sound carried inside the AAF, with {} handles", handle_text(opts.handles)), ""),
        SoundMedia::Beside(d) if carry => w.report.add(format!("Sound written as WAV files beside it, with {} handles", handle_text(opts.handles)), d.to_string_lossy()),
        _ => {}
    }
    if tl.tracks.iter().any(|t| t.kind == Kind::Video && !t.clips.is_empty()) {
        w.report.add("Picture referred to by its files, reels and timecode, for the other system to link to its own copies", "");
    }
    Ok((w.report, w.files))
}

fn handle_text(h: Flicks) -> String {
    let s = h as f64 / crate::FLICKS as f64;
    if (s - s.round()).abs() < 1e-9 { format!("{}-second", s.round() as i64) } else { format!("{s:.2}-second") }
}

fn cleanup(temps: &[PathBuf]) {
    // The folder first in the list holds the rest.
    if let Some(dir) = temps.first() {
        let _ = std::fs::remove_dir_all(dir);
    }
}

#[cfg(test)]
pub(crate) fn tests_window(all: &[(f64, f64)]) -> Vec<(f64, f64)> {
    window(all)
}
