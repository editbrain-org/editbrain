//! Waveform peaks: the least and greatest sample of each block of a media file's sound
//! tracks, at a few block sizes, so a waveform at any zoom is drawn from a few reads and
//! never from the samples themselves (except closer in than the smallest block).
//!
//! Made at ingest (and for media already in a library, when first wanted), kept as
//! `<library>/peaks/<media id>.peaks`, and tied to the file's identity: its size and a
//! hash of its audio chunk index. Copying or relinking the file keeps them; a file whose
//! content changed has them made again.
//!
//! Layout: an 8-byte magic, the identity (size, then the hash as 64 hex bytes), the
//! number of tracks and each one's sample count (little-endian), then for each track
//! each level's blocks as (least, greatest) i16 pairs. A pair holds the 24-bit samples'
//! top 16 bits, rounded outward, so it always contains every sample of its block.

use text::tx;
use std::fs::File;
use std::io::{BufWriter, Write};
use platform::fs::ReadAt;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail, ensure};
use memmap2::Mmap;

use crate::mov::{self, AudioIndex};

/// Samples a smallest block holds: 5 ms at 48 kHz.
pub const BLOCK: u64 = 240;
/// Blocks of one level in a block of the next: 5 ms, 80 ms, 1.28 s.
pub const FACTOR: u64 = 16;
pub const LEVELS: usize = 3;
const MAGIC: &[u8; 8] = b"EBPEAKS1";
/// Samples read at a time while making peaks.
const READ: u64 = 1 << 18;

/// Block size of each level, in samples.
pub const fn block(level: usize) -> u64 {
    BLOCK * FACTOR.pow(level as u32)
}

/// Which file the peaks were made from: its size and a hash of its audio chunk index.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Identity {
    pub size: u64,
    pub hash: String,
}

pub fn identity(path: &Path, tracks: &[AudioIndex]) -> Result<Identity> {
    let mut h = blake3::Hasher::new();
    for t in tracks {
        h.update(&t.samples.to_le_bytes());
        // (A mono 24-bit track's hash is what it was before other PCM was read.)
        if t.pcm != mov::Pcm::HOUSE || t.channels != 1 {
            h.update(&[t.pcm.bits, t.pcm.float as u8, t.pcm.big_endian as u8, t.channels as u8, t.channel as u8]);
        }
        for o in &t.chunk_offsets {
            h.update(&o.to_le_bytes());
        }
    }
    Ok(Identity { size: std::fs::metadata(path)?.len(), hash: h.finalize().to_hex().to_string() })
}

/// Where media `id`'s peaks are kept.
pub fn path(library: &Path, id: i64) -> PathBuf {
    library.join("peaks").join(format!("{id}.peaks"))
}

fn blocks(samples: u64, level: usize) -> u64 {
    samples.div_ceil(block(level))
}

fn header_len(tracks: usize) -> usize {
    8 + 8 + 64 + 4 + 8 * tracks
}

/// Make the peaks of every sound track of the file at `media`, into `out`, whose folder is
/// there already (made by the caller while its library is: catalog::folder_in). Returns how
/// many tracks it had (none: nothing is written).
pub fn make(media: &Path, out: &Path) -> Result<usize> {
    let tracks = mov::audio_indexes(media).with_context(|| tx!("audio index of {media}", media = media.display()))?;
    if tracks.is_empty() {
        return Ok(0);
    }
    let id = identity(media, &tracks)?;
    let file = File::open(media)?;
    let part = out.with_extension("peaks.part");
    let mut w = BufWriter::new(File::create(&part)?);
    w.write_all(MAGIC)?;
    w.write_all(&id.size.to_le_bytes())?;
    w.write_all(id.hash.as_bytes())?;
    w.write_all(&(tracks.len() as u32).to_le_bytes())?;
    for t in &tracks {
        w.write_all(&t.samples.to_le_bytes())?;
    }
    let mut bytes = Vec::new();
    for t in &tracks {
        let levels = track_peaks(&file, t, &mut bytes)?;
        for l in levels {
            for (lo, hi) in l {
                w.write_all(&lo.to_le_bytes())?;
                w.write_all(&hi.to_le_bytes())?;
            }
        }
    }
    w.into_inner().map_err(|e| e.into_error())?.sync_all()?;
    std::fs::rename(&part, out)?;
    Ok(tracks.len())
}

/// One track's levels, from its samples read in file order.
fn track_peaks(file: &File, t: &AudioIndex, bytes: &mut Vec<u8>) -> Result<Vec<Vec<(i16, i16)>>> {
    let mut first: Vec<(i16, i16)> = Vec::with_capacity(blocks(t.samples, 0) as usize);
    let (mut lo, mut hi, mut n) = (i32::MAX, i32::MIN, 0u64);
    let mut s = 0u64;
    while s < t.samples {
        let want = READ.min(t.samples - s);
        let mut got = 0u64;
        while got < want {
            let (offset, left) = t.locate(s + got).context("sample past the track's end")?;  // not text
            let k = left.min(want - got);
            bytes.resize((k * t.bytes_per_sample as u64) as usize, 0);
            file.read_exact_at(bytes, offset)?;
            t.each_i24(bytes, |v| {
                lo = lo.min(v);
                hi = hi.max(v);
                n += 1;
                if n == BLOCK {
                    first.push(pair(lo, hi));
                    (lo, hi, n) = (i32::MAX, i32::MIN, 0);
                }
            });
            got += k;
        }
        s += want;
    }
    if n > 0 {
        first.push(pair(lo, hi));
    }
    let mut levels = vec![first];
    for _ in 1..LEVELS {
        let below = levels.last().expect("a level");
        let next = below.chunks(FACTOR as usize).map(|c| c.iter().fold((i16::MAX, i16::MIN), |(a, b), &(l, h)| (a.min(l), b.max(h)))).collect();
        levels.push(next);
    }
    Ok(levels)
}

/// A 24-bit block's least and greatest samples as 16 bits, rounded outward.
fn pair(lo: i32, hi: i32) -> (i16, i16) {
    ((lo >> 8) as i16, (-((-hi) >> 8)).min(i16::MAX as i32) as i16)
}

/// Media `id`'s peaks, made first if it has none of its file as it is now. None for a
/// file with no sound. Returns too whether they were made. Made only while its library is
/// there: one away is said so, and nothing is made where it was.
pub fn ensure(library: &Path, id: i64, media: &Path) -> Result<(Option<Peaks>, bool)> {
    let tracks = mov::audio_indexes(media).with_context(|| tx!("audio index of {media}", media = media.display()))?;
    if tracks.is_empty() {
        return Ok((None, false));
    }
    let id_now = identity(media, &tracks)?;
    let at = path(library, id);
    if let Some(p) = Peaks::open(&at, &id_now)? {
        return Ok((Some(p), false));
    }
    crate::catalog::folder_in(library, &library.join("peaks"))?;
    make(media, &at)?;
    Ok((Peaks::open(&at, &id_now)?, true))
}

/// A media file's peaks, mapped from disk.
pub struct Peaks {
    map: Mmap,
    /// Per track: its sample count and where each level's pairs start.
    tracks: Vec<(u64, [usize; LEVELS])>,
}

impl Peaks {
    /// The peaks at `path` if they were made from the file `identity` names; None if
    /// there are none or they are of another file.
    pub fn open(path: &Path, identity: &Identity) -> Result<Option<Peaks>> {
        let file = match File::open(path) {
            Ok(f) => f,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(e) => return Err(e.into()),
        };
        let map = unsafe { Mmap::map(&file)? };
        let u64_at = |i: usize| u64::from_le_bytes(map[i..i + 8].try_into().expect("8 bytes"));
        if map.len() < header_len(0) || &map[..8] != MAGIC {
            bail!("{path} is not a peaks file", path = path.display());  // not text
        }
        if u64_at(8) != identity.size || &map[16..80] != identity.hash.as_bytes() {
            return Ok(None);
        }
        let n = u32::from_le_bytes(map[80..84].try_into().expect("4 bytes")) as usize;
        ensure!(map.len() >= header_len(n), "{path} is cut short", path = path.display());  // not text
        let mut at = header_len(n);
        let mut tracks = Vec::with_capacity(n);
        for t in 0..n {
            let samples = u64_at(84 + 8 * t);
            let mut starts = [0; LEVELS];
            for (l, s) in starts.iter_mut().enumerate() {
                *s = at;
                at += blocks(samples, l) as usize * 4;
            }
            tracks.push((samples, starts));
        }
        ensure!(map.len() == at, "{path} is {map} bytes, not {at}", path = path.display(), map = map.len());  // not text
        Ok(Some(Peaks { map, tracks }))
    }

    pub fn tracks(&self) -> usize {
        self.tracks.len()
    }

    pub fn samples(&self, track: usize) -> u64 {
        self.tracks[track].0
    }

    /// The least and greatest sample (in [-1, 1)) of `track` over every block touching
    /// file samples `[a, b)`, from the coarsest level whose blocks still fit in the range;
    /// None where the range holds no samples of the track.
    pub fn range(&self, track: usize, a: i64, b: i64) -> Option<(f32, f32)> {
        let (samples, starts) = self.tracks[track];
        let (a, b) = (a.max(0) as u64, (b.max(0) as u64).min(samples));
        if a >= b {
            return None;
        }
        let level = (0..LEVELS).rev().find(|&l| block(l) <= b - a).unwrap_or(0);
        let size = block(level);
        let (i0, i1) = ((a / size) as usize, b.div_ceil(size) as usize);
        let (mut lo, mut hi) = (i16::MAX, i16::MIN);
        // One pass over the level's pairs (min, max as little-endian i16s): no bounds
        // checks inside, so the whole clip at a wide view is tens of microseconds.
        for c in self.map[starts[level] + i0 * 4..starts[level] + i1 * 4].chunks_exact(4) {
            lo = lo.min(i16::from_le_bytes([c[0], c[1]]));
            hi = hi.max(i16::from_le_bytes([c[2], c[3]]));
        }
        Some((lo as f32 / 32768.0, hi as f32 / 32768.0))
    }
}
