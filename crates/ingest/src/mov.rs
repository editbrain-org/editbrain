//! Minimal QuickTime reader: just enough of the sample table to list every video
//! frame's byte offset and size. This list is the frame index the engine reads through.
//! `video_index` and `audio_indexes` are what every reader asks, whatever the file: an
//! MXF file is handed to mxf.rs.

use text::tx;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

use anyhow::{Context, Result, bail, ensure};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct VideoIndex {
    /// Media timescale (ticks per second) from `mdhd`.
    pub timescale: u32,
    /// Duration of every frame in ticks. The validation gate requires them all equal.
    pub deltas: Vec<u32>,
    pub offsets: Vec<u64>,
    pub sizes: Vec<u32>,
}

struct Boxes<'a> {
    data: &'a [u8],
    pos: usize,
}

/// Iterate the child boxes of `data` as (type, payload).
fn boxes(data: &[u8]) -> Boxes<'_> {
    Boxes { data, pos: 0 }
}

impl<'a> Iterator for Boxes<'a> {
    type Item = Result<([u8; 4], &'a [u8])>;

    fn next(&mut self) -> Option<Self::Item> {
        let d = &self.data[self.pos..];
        if d.len() < 8 {
            return None;
        }
        let size32 = u32::from_be_bytes(d[0..4].try_into().unwrap()) as usize;
        let kind: [u8; 4] = d[4..8].try_into().unwrap();
        let (header, size) = match size32 {
            0 => (8, d.len()),
            1 if d.len() >= 16 => (16, u64::from_be_bytes(d[8..16].try_into().unwrap()) as usize),
            n => (8, n),
        };
        if size < header || size > d.len() {
            self.pos = self.data.len();
            return Some(Err(anyhow::anyhow!("box {kind} overruns its parent", kind = String::from_utf8_lossy(&kind))));  // not text
        }
        self.pos += size;
        Some(Ok((kind, &d[header..size])))
    }
}

fn child<'a>(data: &'a [u8], kind: &[u8; 4]) -> Result<Option<&'a [u8]>> {
    for b in boxes(data) {
        let (k, payload) = b?;
        if &k == kind {
            return Ok(Some(payload));
        }
    }
    Ok(None)
}

fn need<'a>(data: &'a [u8], kind: &[u8; 4]) -> Result<&'a [u8]> {
    child(data, kind)?.with_context(|| format!("missing {kind} box", kind = String::from_utf8_lossy(kind)))  // not text
}

fn be32(d: &[u8], at: usize) -> Result<u32> {
    Ok(u32::from_be_bytes(d.get(at..at + 4).context("box too short")?.try_into().unwrap()))  // not text
}

fn be64(d: &[u8], at: usize) -> Result<u64> {
    Ok(u64::from_be_bytes(d.get(at..at + 8).context("box too short")?.try_into().unwrap()))  // not text
}

/// Read the top-level `moov` box without loading the media data around it.
fn read_moov(path: &Path) -> Result<Vec<u8>> {
    let mut f = File::open(path).with_context(|| tx!("opening {path}", path = path.display()))?;
    let len = f.metadata()?.len();
    let mut pos = 0u64;
    while pos + 8 <= len {
        f.seek(SeekFrom::Start(pos))?;
        let mut h = [0u8; 16];
        f.read_exact(&mut h[..8])?;
        let size32 = u32::from_be_bytes(h[0..4].try_into().unwrap()) as u64;
        let (header, size) = match size32 {
            0 => (8, len - pos),
            1 => {
                f.read_exact(&mut h[8..16])?;
                (16, u64::from_be_bytes(h[8..16].try_into().unwrap()))
            }
            n => (8, n),
        };
        ensure!(size >= header && pos + size <= len, "top-level box at {pos} overruns the file");  // not text
        if &h[4..8] == b"moov" {
            let mut moov = vec![0u8; (size - header) as usize];
            f.read_exact(&mut moov)?;
            return Ok(moov);
        }
        pos += size;
    }
    bail!(tx!("no moov box: file is unfinished or not QuickTime"))
}

/// A track's handler type, media timescale and sample table.
struct Track<'a> {
    handler: [u8; 4],
    timescale: u32,
    stbl: &'a [u8],
}

fn tracks(moov: &[u8]) -> Result<Vec<Track<'_>>> {
    let mut out = Vec::new();
    for b in boxes(moov) {
        let (kind, trak) = b?;
        if &kind != b"trak" {
            continue;
        }
        let mdia = need(trak, b"mdia")?;
        let hdlr = need(mdia, b"hdlr")?;
        let handler: [u8; 4] = hdlr.get(8..12).context("short hdlr")?.try_into().unwrap();  // not text
        let mdhd = need(mdia, b"mdhd")?;
        let timescale = if mdhd[0] == 1 { be32(mdhd, 20)? } else { be32(mdhd, 12)? };
        let stbl = need(need(mdia, b"minf")?, b"stbl")?;
        out.push(Track { handler, timescale, stbl });
    }
    Ok(out)
}

/// Index of the first video track.
pub fn video_index(path: &Path) -> Result<VideoIndex> {
    if crate::mxf::is_mxf(path) {
        return crate::mxf::video_index(path);
    }
    let moov = read_moov(path)?;
    for t in tracks(&moov)? {
        if &t.handler == b"vide" {
            return parse_stbl(t.stbl, t.timescale);
        }
    }
    bail!(tx!("no video track"))
}

/// The first video track's codec configuration (its sample entry's `glbl` box), which
/// some codecs need to decode at all (FFV1 version 3); empty if it has none.
pub fn video_extradata(path: &Path) -> Result<Vec<u8>> {
    let moov = read_moov(path)?;
    for t in tracks(&moov)? {
        if &t.handler != b"vide" {
            continue;
        }
        let stsd = need(t.stbl, b"stsd")?;
        ensure!(be32(stsd, 4)? >= 1, "empty stsd");  // not text
        let entry = stsd.get(8..).context("short stsd")?;  // not text
        let entry_size = be32(entry, 0)? as usize;
        let entry = entry.get(..entry_size).context("stsd entry overruns box")?;  // not text
        // A visual sample entry's own fields take 86 bytes; its boxes follow.
        return Ok(child(entry.get(86..).unwrap_or(&[]), b"glbl")?.map(|g| g.to_vec()).unwrap_or_default());
    }
    bail!(tx!("no video track"))
}

/// How a PCM track's samples are written: 16, 24 or 32 bits whole, or 32 bits floating.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Pcm {
    pub bits: u8,
    pub float: bool,
    pub big_endian: bool,
}

impl Pcm {
    /// What the library's own files hold: 24 bits, little-endian.
    pub const HOUSE: Pcm = Pcm { bits: 24, float: false, big_endian: false };

    /// By FFmpeg's name for it ("pcm_s24le"); None for sound that is not PCM read as it is.
    pub fn of_codec(name: &str) -> Option<Pcm> {
        let p = |bits, float, big_endian| Some(Pcm { bits, float, big_endian });
        match name {
            "pcm_s16le" => p(16, false, false),
            "pcm_s16be" => p(16, false, true),
            "pcm_s24le" => p(24, false, false),
            "pcm_s24be" => p(24, false, true),
            "pcm_s32le" => p(32, false, false),
            "pcm_s32be" => p(32, false, true),
            "pcm_f32le" => p(32, true, false),
            "pcm_f32be" => p(32, true, true),
            _ => None,
        }
    }

    /// Bytes of one channel's sample.
    pub fn bytes(&self) -> usize {
        self.bits as usize / 8
    }

    /// One sample's bytes as a whole number, sign extended, in the file's own scale.
    fn whole(&self, b: &[u8]) -> i32 {
        match (self.bits, self.big_endian) {
            (16, false) => i16::from_le_bytes([b[0], b[1]]) as i32,
            (16, true) => i16::from_be_bytes([b[0], b[1]]) as i32,
            (24, false) => i32::from_le_bytes([0, b[0], b[1], b[2]]) >> 8,
            (24, true) => i32::from_be_bytes([b[0], b[1], b[2], 0]) >> 8,
            (_, false) => i32::from_le_bytes([b[0], b[1], b[2], b[3]]),
            (_, true) => i32::from_be_bytes([b[0], b[1], b[2], b[3]]),
        }
    }

    /// One sample in [-1, 1).
    pub fn float(&self, b: &[u8]) -> f32 {
        if self.float {
            return f32::from_bits(self.whole(b) as u32);
        }
        self.whole(b) as f32 * (1.0 / (1u64 << (self.bits - 1)) as f32)
    }

    /// One sample as 24 bits whole (what waveform peaks are made from).
    pub fn i24(&self, b: &[u8]) -> i32 {
        if self.float {
            return (self.float(b).clamp(-1.0, 1.0) * 8_388_607.0) as i32;
        }
        match self.bits {
            16 => self.whole(b) << 8,
            24 => self.whole(b),
            _ => self.whole(b) >> 8,
        }
    }
}

/// Where one channel of a PCM audio track is, in file order: a sound track as the engine
/// plays one. A track of several channels in the file gives an index for each, its
/// frames (a sample of every channel) read together and its own channel picked out.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AudioIndex {
    pub sample_rate: u32,
    /// Bytes of one frame: a sample of every channel of its track in the file.
    pub bytes_per_sample: u32,
    pub samples: u64,
    /// Byte offset of each chunk.
    pub chunk_offsets: Vec<u64>,
    /// Runs of chunks with the same sample count: (first chunk, samples per chunk, first sample).
    runs: Vec<(usize, u64, u64)>,
    pub pcm: Pcm,
    /// How many channels its track in the file holds, and which of them this is.
    pub channels: u16,
    pub channel: u16,
    /// A piece standing in for its whole file (`placed`): how many samples of the whole
    /// come before its first. They and those after its last are not there to read.
    pub lead: u64,
}

impl AudioIndex {
    /// This track as a piece of a whole one, its first sample the whole's sample `lead`:
    /// samples are then asked for by their place in the whole.
    pub fn placed(mut self, lead: u64) -> AudioIndex {
        self.samples += lead - self.lead;
        self.lead = lead;
        self
    }

    /// A track of `samples` 48 kHz samples that no file holds (generated sound).
    pub fn generated(samples: u64) -> AudioIndex {
        AudioIndex { sample_rate: 48_000, bytes_per_sample: 3, samples, chunk_offsets: Vec::new(), runs: Vec::new(), pcm: Pcm::HOUSE, channels: 1, channel: 0, lead: 0 }
    }

    /// One channel of a track whose frames lie in `chunks`, each (its byte offset, how
    /// many frames it holds), in order.
    pub fn of_chunks(sample_rate: u32, pcm: Pcm, channels: u16, channel: u16, chunks: &[(u64, u64)]) -> AudioIndex {
        let mut runs: Vec<(usize, u64, u64)> = Vec::new();
        let mut samples = 0u64;
        for (i, &(_, n)) in chunks.iter().enumerate() {
            if runs.last().is_none_or(|r| r.1 != n) {
                runs.push((i, n, samples));
            }
            samples += n;
        }
        AudioIndex { sample_rate, bytes_per_sample: pcm.bytes() as u32 * channels as u32, samples, chunk_offsets: chunks.iter().map(|c| c.0).collect(), runs, pcm, channels, channel, lead: 0 }
    }

    /// Byte offset of `sample`'s frame and how many frames follow it contiguously in its
    /// chunk. None past the end of the track.
    pub fn locate(&self, sample: u64) -> Option<(u64, u64)> {
        if sample >= self.samples || sample < self.lead {
            return None;
        }
        let held = sample - self.lead;
        let r = self.runs.partition_point(|&(_, _, first)| first <= held) - 1;
        let (first_chunk, per, first_sample) = self.runs[r];
        let rel = held - first_sample;
        let chunk = first_chunk + (rel / per) as usize;
        let within = rel % per;
        let offset = self.chunk_offsets[chunk] + within * self.bytes_per_sample as u64;
        let left = (per - within).min(self.samples - sample);
        Some((offset, left))
    }

    /// This channel's samples out of whole frames read at `locate`'s offset, in [-1, 1).
    pub fn floats(&self, frames: &[u8], out: &mut [f32]) {
        if self.pcm == Pcm::HOUSE && self.channels == 1 {
            const SCALE: f32 = 1.0 / (1 << 23) as f32;
            for (o, b) in out.iter_mut().zip(frames.as_chunks::<3>().0) {
                *o = (i32::from_le_bytes([0, b[0], b[1], b[2]]) >> 8) as f32 * SCALE;
            }
            return;
        }
        let at = self.channel as usize * self.pcm.bytes();
        for (o, f) in out.iter_mut().zip(frames.chunks_exact(self.bytes_per_sample as usize)) {
            *o = self.pcm.float(&f[at..]);
        }
    }

    /// The same as 24 bits whole, each given to `each`.
    pub fn each_i24(&self, frames: &[u8], mut each: impl FnMut(i32)) {
        let at = self.channel as usize * self.pcm.bytes();
        for f in frames.chunks_exact(self.bytes_per_sample as usize) {
            each(self.pcm.i24(&f[at..]));
        }
    }
}

/// `audio_indexes`, kept in this machine's cache for a file on shared storage, by its
/// path, size and change time: reading a file's index over the network took 26 ms, and a
/// reel of a feature project plays 400 sound files. A file changed is read again.
pub fn audio_indexes_kept(path: &Path) -> Result<Vec<AudioIndex>> {
    let lead = PLACED.read().unwrap().get(path).copied();
    let v = audio_indexes_as_held(path)?;
    Ok(match lead {
        Some(lead) => v.into_iter().map(|t| t.placed(lead)).collect(),
        None => v,
    })
}

/// The files known to be pieces of a whole (`place`), and the whole's sample each starts at.
static PLACED: std::sync::RwLock<std::collections::BTreeMap<std::path::PathBuf, u64>> = std::sync::RwLock::new(std::collections::BTreeMap::new());

/// The file at `path` is a piece of a whole, its first sample the whole's sample `lead`
/// (its catalog says so): its sound is from then on played by the whole's samples.
pub fn place(path: &Path, lead: u64) {
    if PLACED.read().unwrap().get(path) != Some(&lead) {
        PLACED.write().unwrap().insert(path.to_path_buf(), lead);
    }
}

fn audio_indexes_as_held(path: &Path) -> Result<Vec<AudioIndex>> {
    if !shared::is_shared(path) {
        return audio_indexes(path);
    }
    let Some((size, mtime)) = shared::stamp(path) else { return audio_indexes(path) };
    let key = format!("{}\0{size}\0{mtime}", path.display());
    let file = shared::cache_root().join("audio-index").join(format!("{:016x}.idx", shared::fnv(key.as_bytes())));
    if let Some(v) = kept::read(&file, &key) {
        return Ok(v);
    }
    let v = audio_indexes(path)?;
    kept::write(&file, &key, &v);
    Ok(v)
}

/// The kept indexes' file: a heading and its key (a file whose name a different key
/// shares is not taken), then each track's numbers, little-endian.
mod kept {
    use super::AudioIndex;
    use std::path::Path;

    const MAGIC: &[u8] = b"editbrain audio index 2\n";

    pub fn write(file: &Path, key: &str, v: &[AudioIndex]) {
        let mut b = Vec::with_capacity(64 + v.iter().map(|t| t.chunk_offsets.len() * 8 + t.runs.len() * 24).sum::<usize>());
        b.extend_from_slice(MAGIC);
        put(&mut b, key.len() as u64);
        b.extend_from_slice(key.as_bytes());
        put(&mut b, v.len() as u64);
        for t in v {
            put(&mut b, t.sample_rate as u64);
            put(&mut b, t.bytes_per_sample as u64);
            put(&mut b, t.samples);
            put(&mut b, t.pcm.bits as u64 | (t.pcm.float as u64) << 8 | (t.pcm.big_endian as u64) << 9);
            put(&mut b, t.channels as u64 | (t.channel as u64) << 16);
            put(&mut b, t.chunk_offsets.len() as u64);
            for o in &t.chunk_offsets {
                put(&mut b, *o);
            }
            put(&mut b, t.runs.len() as u64);
            for (a, n, f) in &t.runs {
                put(&mut b, *a as u64);
                put(&mut b, *n);
                put(&mut b, *f);
            }
        }
        // Not synced: one lost is read again from its file.
        let Some(dir) = file.parent() else { return };
        let _ = std::fs::create_dir_all(dir);
        let tmp = file.with_extension(format!("{}.part", std::process::id()));
        if std::fs::write(&tmp, &b).is_ok() && std::fs::rename(&tmp, file).is_err() {
            let _ = std::fs::remove_file(&tmp);
        }
    }

    pub fn read(file: &Path, key: &str) -> Option<Vec<AudioIndex>> {
        let b = std::fs::read(file).ok()?;
        let mut r = b.strip_prefix(MAGIC)?;
        let n = take(&mut r)? as usize;
        if r.get(..n)? != key.as_bytes() {
            return None;
        }
        r = &r[n..];
        let tracks = take(&mut r)? as usize;
        let mut out = Vec::with_capacity(tracks.min(64));
        for _ in 0..tracks {
            let sample_rate = take(&mut r)? as u32;
            let bytes_per_sample = take(&mut r)? as u32;
            let samples = take(&mut r)?;
            let how = take(&mut r)?;
            let pcm = super::Pcm { bits: how as u8, float: how >> 8 & 1 == 1, big_endian: how >> 9 & 1 == 1 };
            let ch = take(&mut r)?;
            let n = take(&mut r)? as usize;
            let chunk_offsets = (0..n).map(|_| take(&mut r)).collect::<Option<Vec<u64>>>()?;
            let n = take(&mut r)? as usize;
            let runs = (0..n).map(|_| Some((take(&mut r)? as usize, take(&mut r)?, take(&mut r)?))).collect::<Option<Vec<_>>>()?;
            out.push(AudioIndex { sample_rate, bytes_per_sample, samples, chunk_offsets, runs, pcm, channels: ch as u16, channel: (ch >> 16) as u16, lead: 0 });
        }
        r.is_empty().then_some(out)
    }

    fn put(b: &mut Vec<u8>, v: u64) {
        b.extend_from_slice(&v.to_le_bytes());
    }

    fn take(r: &mut &[u8]) -> Option<u64> {
        let (h, t) = r.split_first_chunk::<8>()?;
        *r = t;
        Some(u64::from_le_bytes(*h))
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn kept_indexes_read_back_as_written_and_only_for_their_key() {
            let d = std::env::temp_dir().join(format!("audio-index-kept-{}", std::process::id()));
            let f = d.join("x.idx");
            let v = vec![
                AudioIndex { sample_rate: 48_000, bytes_per_sample: 4, samples: 4800, chunk_offsets: vec![48, 9_000], runs: vec![(0, 2400, 0)], pcm: super::super::Pcm { bits: 16, float: false, big_endian: true }, channels: 2, channel: 1, lead: 0 },
                AudioIndex::generated(10),
            ];
            write(&f, "a\01\02", &v);
            assert_eq!(read(&f, "a\01\02"), Some(v));
            assert_eq!(read(&f, "a\01\03"), None, "another file's key");
            std::fs::write(&f, b"editbrain audio index 2\n\x05").unwrap();
            assert_eq!(read(&f, "a\01\02"), None, "a short file");
            let _ = std::fs::remove_dir_all(&d);
        }
    }
}

/// Every sound track the engine plays, in file order: each channel of each of the file's
/// PCM tracks (16, 24 or 32 bits whole, or 32 floating, either byte order).
pub fn audio_indexes(path: &Path) -> Result<Vec<AudioIndex>> {
    if crate::mxf::is_mxf(path) {
        return crate::mxf::audio_indexes(path);
    }
    let moov = read_moov(path)?;
    let mut out = Vec::new();
    for t in tracks(&moov)? {
        if &t.handler == b"soun" {
            out.extend(parse_audio_stbl(t.stbl, t.timescale)?);
        }
    }
    Ok(out)
}

/// A sound sample description's PCM and channel count. QuickTime's first two versions
/// say the byte order by the tag (`sowt` little, `twos` big) or, for `in24`, `in32` and
/// `fl32`, an `enda` box (big without one); its third says everything in flags.
fn pcm_of(entry: &[u8]) -> Result<(Pcm, u16)> {
    ensure!(entry.len() >= 36, "short sound sample description");  // not text
    let tag = &entry[4..8];
    let version = u16::from_be_bytes(entry[16..18].try_into().unwrap());
    let enda = |children: usize| -> Result<bool> {
        let wave = child(entry.get(children..).unwrap_or(&[]), b"wave")?;
        Ok(wave.and_then(|w| child(w, b"enda").ok().flatten()).map(|e| e.get(1) == Some(&1)).unwrap_or(false))
    };
    let (channels, bits, flags, children) = match version {
        0 | 1 => (u16::from_be_bytes(entry[24..26].try_into().unwrap()) as u32, u16::from_be_bytes(entry[26..28].try_into().unwrap()) as u32, None, if version == 1 { 52 } else { 36 }),
        2 => (be32(entry, 48)?, be32(entry, 56)?, Some(be32(entry, 60)?), 72),
        v => bail!("sound sample description version {v}"),  // not text
    };
    let pcm = match (tag, flags) {
        (b"lpcm", Some(f)) => {
            ensure!(f & 1 == 1 || f & 4 == 4, "lpcm that is neither floating nor signed");  // not text
            Pcm { bits: bits as u8, float: f & 1 == 1, big_endian: f & 2 == 2 }
        }
        (b"sowt", _) => Pcm { bits: 16, float: false, big_endian: false },
        (b"twos", _) => Pcm { bits: bits as u8, float: false, big_endian: true },
        (b"in24", _) => Pcm { bits: 24, float: false, big_endian: !enda(children)? },
        (b"in32", _) => Pcm { bits: 32, float: false, big_endian: !enda(children)? },
        (b"fl32", _) => Pcm { bits: 32, float: true, big_endian: !enda(children)? },
        _ => bail!(tx!("audio sample description {tag} v{version} isn't PCM read as it is", tag = String::from_utf8_lossy(tag))),
    };
    ensure!(matches!((pcm.bits, pcm.float), (16 | 24 | 32, false) | (32, true)), if pcm.float { tx!("{bits}-bit floating PCM isn't read as it is", bits = pcm.bits) } else { tx!("{bits}-bit PCM isn't read as it is", bits = pcm.bits) });
    ensure!((1..=64).contains(&channels), tx!("a sound track of {channels} channels"));
    Ok((pcm, channels as u16))
}

fn parse_audio_stbl(stbl: &[u8], timescale: u32) -> Result<Vec<AudioIndex>> {
    let stsd = need(stbl, b"stsd")?;
    ensure!(be32(stsd, 4)? >= 1, "empty stsd");  // not text
    let entry = stsd.get(8..).context("short stsd")?;  // not text
    let entry_size = be32(entry, 0)? as usize;
    let entry = entry.get(..entry_size).context("stsd entry overruns box")?;  // not text
    let (pcm, channels) = pcm_of(entry)?;

    let stsz = need(stbl, b"stsz")?;
    // The table's own sample size is one channel's bytes in some files and a frame's in
    // others: a frame is what the description says it is.
    let bytes_per_sample = pcm.bytes() as u32 * channels as u32;

    let samples = be32(stsz, 8)? as u64;

    let chunk_offsets: Vec<u64> = if let Some(stco) = child(stbl, b"stco")? {
        let n = be32(stco, 4)? as usize;
        (0..n).map(|i| be32(stco, 8 + 4 * i).map(u64::from)).collect::<Result<_>>()?
    } else {
        let co64 = need(stbl, b"co64")?;
        let n = be32(co64, 4)? as usize;
        (0..n).map(|i| be64(co64, 8 + 8 * i)).collect::<Result<_>>()?
    };

    let stsc = need(stbl, b"stsc")?;
    let n_runs = be32(stsc, 4)? as usize;
    ensure!(n_runs > 0, "empty stsc");  // not text
    let mut runs = Vec::with_capacity(n_runs);
    let mut first_sample = 0u64;
    for i in 0..n_runs {
        let first_chunk = be32(stsc, 8 + 12 * i)? as usize - 1;
        let per = be32(stsc, 12 + 12 * i)? as u64;
        ensure!(per > 0 && first_chunk < chunk_offsets.len(), "bad stsc entry {i}");  // not text
        if let Some(&(prev_chunk, prev_per, prev_first)) = runs.last() {
            ensure!(first_chunk > prev_chunk, "stsc chunks out of order");  // not text
            first_sample = prev_first + (first_chunk - prev_chunk) as u64 * prev_per;
        }
        runs.push((first_chunk, per, first_sample));
    }
    let (last_chunk, last_per, last_first) = *runs.last().unwrap();
    let covered = last_first + (chunk_offsets.len() - last_chunk) as u64 * last_per;
    ensure!(covered >= samples, "chunks hold {covered} samples, stsz lists {samples}");  // not text

    Ok((0..channels).map(|channel| AudioIndex { sample_rate: timescale, bytes_per_sample, samples, chunk_offsets: chunk_offsets.clone(), runs: runs.clone(), pcm, channels, channel, lead: 0 }).collect())
}

fn parse_stbl(stbl: &[u8], timescale: u32) -> Result<VideoIndex> {
    // Sample sizes.
    let stsz = need(stbl, b"stsz")?;
    let fixed = be32(stsz, 4)?;
    let count = be32(stsz, 8)? as usize;
    let sizes: Vec<u32> = if fixed != 0 {
        vec![fixed; count]
    } else {
        (0..count).map(|i| be32(stsz, 12 + 4 * i)).collect::<Result<_>>()?
    };

    // Chunk offsets, 32- or 64-bit.
    let chunk_offsets: Vec<u64> = if let Some(stco) = child(stbl, b"stco")? {
        let n = be32(stco, 4)? as usize;
        (0..n).map(|i| be32(stco, 8 + 4 * i).map(u64::from)).collect::<Result<_>>()?
    } else {
        let co64 = need(stbl, b"co64")?;
        let n = be32(co64, 4)? as usize;
        (0..n).map(|i| be64(co64, 8 + 8 * i)).collect::<Result<_>>()?
    };

    // Samples per chunk, as runs starting at a 1-based chunk number.
    let stsc = need(stbl, b"stsc")?;
    let runs: Vec<(u32, u32)> = (0..be32(stsc, 4)? as usize)
        .map(|i| Ok((be32(stsc, 8 + 12 * i)?, be32(stsc, 12 + 12 * i)?)))
        .collect::<Result<_>>()?;
    ensure!(!runs.is_empty(), "empty stsc");  // not text

    let mut offsets = Vec::with_capacity(count);
    let mut sample = 0usize;
    for (ci, &chunk_start) in chunk_offsets.iter().enumerate() {
        let chunk = ci as u32 + 1;
        let per = runs.iter().rev().find(|r| r.0 <= chunk).context("stsc doesn't cover chunk")?.1;  // not text
        let mut at = chunk_start;
        for _ in 0..per {
            ensure!(sample < count, "stsc lists more samples than stsz");  // not text
            offsets.push(at);
            at += sizes[sample] as u64;
            sample += 1;
        }
    }
    ensure!(sample == count, "chunks hold {sample} samples, stsz lists {count}");  // not text

    // Frame durations, run-length coded.
    let stts = need(stbl, b"stts")?;
    let mut deltas = Vec::with_capacity(count);
    for i in 0..be32(stts, 4)? as usize {
        let (n, d) = (be32(stts, 8 + 8 * i)?, be32(stts, 12 + 8 * i)?);
        deltas.extend(std::iter::repeat_n(d, n as usize));
    }
    ensure!(deltas.len() == count, "stts covers {deltas} samples, stsz lists {count}", deltas = deltas.len());  // not text

    Ok(VideoIndex { timescale, deltas, offsets, sizes })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mkbox(kind: &[u8; 4], words: &[u32]) -> Vec<u8> {
        let mut v = ((words.len() * 4 + 8) as u32).to_be_bytes().to_vec();
        v.extend_from_slice(kind);
        words.iter().for_each(|w| v.extend_from_slice(&w.to_be_bytes()));
        v
    }

    #[test]
    fn offsets_follow_chunks() {
        // Three frames: two in a chunk at 1000, one in a chunk at 5000.
        let stbl = [
            mkbox(b"stsz", &[0, 0, 3, 100, 200, 300]),
            mkbox(b"stco", &[0, 2, 1000, 5000]),
            mkbox(b"stsc", &[0, 2, 1, 2, 1, 2, 1, 1]),
            mkbox(b"stts", &[0, 1, 3, 1001]),
        ]
        .concat();
        let idx = parse_stbl(&stbl, 24000).unwrap();
        assert_eq!(idx.offsets, vec![1000, 1100, 5000]);
        assert_eq!(idx.sizes, vec![100, 200, 300]);
        assert_eq!(idx.deltas, vec![1001; 3]);
    }

    #[test]
    fn audio_locate_walks_chunk_runs() {
        let idx = AudioIndex {
            sample_rate: 48000,
            bytes_per_sample: 3,
            samples: 2500,
            chunk_offsets: vec![100, 5000, 9000],
            runs: vec![(0, 1024, 0), (2, 452, 2048)],
            pcm: Pcm::HOUSE,
            channels: 1,
            channel: 0,
            lead: 0,
        };
        assert_eq!(idx.locate(0), Some((100, 1024)));
        assert_eq!(idx.locate(1030), Some((5000 + 6 * 3, 1018)));
        // As a piece of a whole: asked for by the whole's samples, nothing before its first.
        let piece = idx.clone().placed(10_000);
        assert_eq!(piece.samples, 12_500);
        assert_eq!(piece.locate(9_999), None);
        assert_eq!(piece.locate(10_000), Some((100, 1024)));
        assert_eq!(piece.locate(11_030), Some((5000 + 6 * 3, 1018)));
        assert_eq!(piece.locate(12_500), None);
        assert_eq!(idx.locate(2048), Some((9000, 452)));
        assert_eq!(idx.locate(2499), Some((9000 + 451 * 3, 1)));
        assert_eq!(idx.locate(2500), None);
    }

    #[test]
    fn a_channel_is_picked_out_of_frames_in_any_pcm() {
        // Two frames of 16-bit big-endian stereo: the right channel is 0.5 then -1.
        let mut idx = AudioIndex { sample_rate: 48000, bytes_per_sample: 4, samples: 2, chunk_offsets: vec![0], runs: vec![(0, 2, 0)], pcm: Pcm::of_codec("pcm_s16be").unwrap(), channels: 2, channel: 1, lead: 0 };
        let frames = [0x12, 0x34, 0x40, 0x00, 0x00, 0x01, 0x80, 0x00];
        let mut out = [0f32; 2];
        idx.floats(&frames, &mut out);
        assert_eq!(out, [0.5, -1.0]);
        let mut whole = Vec::new();
        idx.each_i24(&frames, |v| whole.push(v));
        assert_eq!(whole, [0x40_0000, -0x80_0000]);
        // Floating, little-endian, mono.
        idx = AudioIndex { bytes_per_sample: 4, pcm: Pcm::of_codec("pcm_f32le").unwrap(), channels: 1, channel: 0, ..idx };
        idx.floats(&0.25f32.to_le_bytes(), &mut out[..1]);
        assert_eq!(out[0], 0.25);
        // 24 bits big-endian, and 32 whole.
        assert_eq!(Pcm::of_codec("pcm_s24be").unwrap().float(&[0xC0, 0, 0]), -0.5);
        assert_eq!(Pcm::of_codec("pcm_s32le").unwrap().i24(&[0, 0, 0, 0x40]), 0x40_0000);
    }

    #[test]
    fn rejects_mismatched_counts() {
        let stbl = [
            mkbox(b"stsz", &[0, 0, 2, 100, 200]),
            mkbox(b"stco", &[0, 1, 1000]),
            mkbox(b"stsc", &[0, 1, 1, 3, 1]),
            mkbox(b"stts", &[0, 1, 2, 1001]),
        ]
        .concat();
        assert!(parse_stbl(&stbl, 24000).is_err());
    }
}
