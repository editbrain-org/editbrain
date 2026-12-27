//! Minimal MXF reader: where every picture frame and every PCM sample lies in a file, so
//! DNx picture and PCM sound are played from an MXF where it is (an Avid media file: one
//! track a file, its essence one run; or a file with a frame of each track in turn).
//!
//! An MXF file is a run of KLV triplets (a 16-byte key, a length, a value). This reads
//! three kinds: the essence elements (where the pictures and samples are), the
//! descriptors in the header metadata (frame rate, and how sound is written), and an
//! index table segment (the size of a frame, where one element holds them all). Ingest
//! proves what it finds against FFmpeg's own reading of the file before it is used.

use text::tx;
use std::fs::File;
use std::path::Path;

use anyhow::{Context, Result, bail, ensure};
use platform::fs::ReadAt;

use crate::mov::{AudioIndex, Pcm, VideoIndex};

/// Every key starts so (SMPTE's label for a universal key).
const UL: [u8; 4] = [0x06, 0x0e, 0x2b, 0x34];
/// An essence element of the generic container, and of Avid's own: byte 12 says picture
/// (0x05, 0x15) or sound (0x06, 0x16), bytes 12 to 15 are its track's number.
const ELEMENT: [u8; 12] = [0x06, 0x0e, 0x2b, 0x34, 0x01, 0x02, 0x01, 0x01, 0x0d, 0x01, 0x03, 0x01];
const AVID_ELEMENT: [u8; 12] = [0x06, 0x0e, 0x2b, 0x34, 0x01, 0x02, 0x01, 0x01, 0x0e, 0x04, 0x03, 0x01];
/// A header metadata set (byte 13 and 14 say which), and an index table segment.
const SET: [u8; 13] = [0x06, 0x0e, 0x2b, 0x34, 0x02, 0x53, 0x01, 0x01, 0x0d, 0x01, 0x01, 0x01, 0x01];
const INDEX: [u8; 14] = [0x06, 0x0e, 0x2b, 0x34, 0x02, 0x53, 0x01, 0x01, 0x0d, 0x01, 0x02, 0x01, 0x01, 0x10];
/// The longest value read whole (sets and index segments; essence is never read here).
const WHOLE: u64 = 64 << 20;

/// Whether the file at `path` is MXF, by its first bytes.
pub fn is_mxf(path: &Path) -> bool {
    let mut b = [0u8; 4];
    File::open(path).and_then(|f| f.read_exact_at(&mut b, 0)).is_ok() && b == UL
}

/// One essence element: its track's number, and where its value lies.
struct Element {
    track: [u8; 4],
    at: u64,
    len: u64,
}

#[derive(Default)]
struct Scan {
    elements: Vec<Element>,
    /// The picture's frame rate (its descriptor's sample rate).
    rate: Option<(u32, u32)>,
    /// Each sound descriptor: (bits, channels, sampling rate), in the file's order.
    sound: Vec<(u32, u32, u32)>,
    /// From an index table segment: every frame's size where they are all one size, or
    /// where each starts in the essence.
    unit_bytes: u32,
    entries: Vec<u64>,
}

fn be(b: &[u8]) -> u64 {
    b.iter().fold(0, |v, &x| v << 8 | x as u64)
}

/// The items of a local set: (tag, value).
fn items(set: &[u8]) -> impl Iterator<Item = (u16, &[u8])> {
    let mut r = set;
    std::iter::from_fn(move || {
        let (h, t) = r.split_first_chunk::<4>()?;
        let n = u16::from_be_bytes([h[2], h[3]]) as usize;
        let v = t.get(..n)?;
        r = &t[n..];
        Some((u16::from_be_bytes([h[0], h[1]]), v))
    })
}

fn scan(path: &Path) -> Result<Scan> {
    let f = File::open(path)?;
    let size = f.metadata()?.len();
    let mut s = Scan::default();
    let mut at = 0u64;
    let mut head = [0u8; 25];
    while at + 17 <= size {
        let n = (size - at).min(25) as usize;
        f.read_exact_at(&mut head[..n], at)?;
        let key: [u8; 16] = head[..16].try_into().unwrap();
        // Every triplet is a key, a length and a value, whoever's key it is (Avid writes
        // blocks under keys of its own): one not read here is stepped over. The file
        // must begin as MXF, and each value must lie inside it.
        ensure!(at > 0 || key[..4] == UL, tx!("not MXF"));
        // The length: one byte, or a count of the bytes that hold it.
        let (len, used) = match head[16] {
            b if b & 0x80 == 0 => (b as u64, 1),
            b => {
                let k = (b & 0x7f) as usize;
                ensure!((1..=8).contains(&k) && 17 + k <= n, "a length of {k} bytes at byte {at}");  // not text
                (be(&head[17..17 + k]), 1 + k)
            }
        };
        let value = at + 16 + used as u64;
        ensure!(value + len <= size, "a value runs past the file's end at byte {at}");  // not text
        if key[..12] == ELEMENT || key[..12] == AVID_ELEMENT {
            s.elements.push(Element { track: key[12..16].try_into().unwrap(), at: value, len });
        } else if (key[..13] == SET || key[..14] == INDEX) && len <= WHOLE {
            let mut v = vec![0u8; len as usize];
            f.read_exact_at(&mut v, value)?;
            if key[..14] == INDEX {
                for (tag, x) in items(&v) {
                    match tag {
                        0x3f05 if x.len() == 4 => s.unit_bytes = s.unit_bytes.max(be(x) as u32),
                        // An array: how many, each one's bytes, then each (its stream
                        // offset is its last eight bytes but for the slices after it).
                        0x3f0a if x.len() >= 8 => {
                            let (count, each) = (be(&x[..4]) as usize, be(&x[4..8]) as usize);
                            if each >= 11 {
                                s.entries.extend(x[8..].chunks_exact(each).take(count).map(|e| be(&e[3..11])));
                            }
                        }
                        _ => {}
                    }
                }
            } else {
                // Descriptors: picture (generic, CDCI, RGBA) and sound (generic, AES3, wave).
                match key[14] {
                    0x27 | 0x28 | 0x29 => {
                        if let Some((_, x)) = items(&v).find(|(t, x)| *t == 0x3001 && x.len() == 8) {
                            s.rate = Some((be(&x[..4]) as u32, be(&x[4..]) as u32));
                        }
                    }
                    0x42 | 0x47 | 0x48 => {
                        let get = |tag: u16| items(&v).find(|(t, _)| *t == tag).map(|(_, x)| x);
                        let bits = get(0x3d01).map_or(0, |x| be(x) as u32);
                        let channels = get(0x3d07).map_or(0, |x| be(x) as u32);
                        let rate = get(0x3d03).filter(|x| x.len() == 8).map_or(0, |x| (be(&x[..4]) / be(&x[4..]).max(1)) as u32);
                        s.sound.push((bits, channels, rate));
                    }
                    _ => {}
                }
            }
        }
        at = value + len;
    }
    Ok(s)
}

fn is_picture(e: &Element) -> bool {
    matches!(e.track[0], 0x05 | 0x15)
}

fn is_sound(e: &Element) -> bool {
    matches!(e.track[0], 0x06 | 0x16)
}

/// Every picture frame's offset and size. One element a frame is a frame each; one
/// element holding them all is cut by the index table's frame size (or its entries).
pub fn video_index(path: &Path) -> Result<VideoIndex> {
    let s = scan(path).with_context(|| tx!("reading {path}", path = path.display()))?;
    let (num, den) = s.rate.filter(|r| r.0 > 0 && r.1 > 0).context(tx!("no picture descriptor with a frame rate"))?;
    let pictures: Vec<&Element> = s.elements.iter().filter(|e| is_picture(e)).collect();
    ensure!(!pictures.is_empty(), tx!("no picture essence"));
    ensure!(pictures.iter().all(|e| e.track == pictures[0].track), tx!("more than one picture track"));
    let (offsets, sizes): (Vec<u64>, Vec<u32>) = if pictures.len() > 1 {
        pictures.iter().map(|e| (e.at, e.len as u32)).unzip()
    } else {
        let e = pictures[0];
        if s.unit_bytes > 0 {
            let unit = s.unit_bytes as u64;
            (0..e.len / unit).map(|i| (e.at + i * unit, unit as u32)).unzip()
        } else if !s.entries.is_empty() {
            // Counted from the first frame (some writers count the element's own key in).
            let first = s.entries[0];
            let rel: Vec<u64> = s.entries.iter().map(|&x| x.wrapping_sub(first)).collect();
            ensure!(rel.windows(2).all(|w| w[0] < w[1]) && *rel.last().unwrap() < e.len, "the index table's entries are not in order");  // not text
            let ends = rel.iter().skip(1).copied().chain([e.len]);
            rel.iter().zip(ends).map(|(&a, b)| (e.at + a, (b - a) as u32)).unzip()
        } else {
            // One frame, or no index table to cut the run by.
            bail!(tx!("its pictures are one run with no index table saying where each starts"))
        }
    };
    ensure!(!offsets.is_empty(), tx!("no picture frames"));
    Ok(VideoIndex { timescale: num, deltas: vec![den; offsets.len()], offsets, sizes })
}

/// Every sound track the engine plays: each channel of each PCM track, in the file's
/// order. A track's elements (one, or one a frame) are its chunks.
pub fn audio_indexes(path: &Path) -> Result<Vec<AudioIndex>> {
    let s = scan(path).with_context(|| tx!("reading {path}", path = path.display()))?;
    let mut tracks: Vec<[u8; 4]> = Vec::new();
    for e in s.elements.iter().filter(|e| is_sound(e)) {
        if !tracks.contains(&e.track) {
            tracks.push(e.track);
        }
    }
    if tracks.is_empty() {
        return Ok(Vec::new());
    }
    ensure!(tracks.len() == s.sound.len(), "{tracks} sound tracks of essence, {sound} sound descriptors", tracks = tracks.len(), sound = s.sound.len());  // not text
    let mut out = Vec::new();
    for (track, &(bits, channels, rate)) in tracks.iter().zip(&s.sound) {
        ensure!(matches!(bits, 16 | 24 | 32) && (1..=64).contains(&channels) && rate > 0, tx!("sound of {bits} bits, {channels} channels at {rate} Hz"));
        // PCM in MXF is whole numbers, little-endian (ingest proves it against FFmpeg).
        let pcm = Pcm { bits: bits as u8, float: false, big_endian: false };
        let frame = pcm.bytes() as u64 * channels as u64;
        let chunks: Vec<(u64, u64)> = s.elements.iter().filter(|e| e.track == *track).map(|e| (e.at, e.len / frame)).filter(|c| c.1 > 0).collect();
        ensure!(!chunks.is_empty(), tx!("a sound track with no samples"));
        for channel in 0..channels as u16 {
            out.push(AudioIndex::of_chunks(rate, pcm, channels as u16, channel, &chunks));
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn klv(key: &[u8], value: &[u8]) -> Vec<u8> {
        let mut v = key.to_vec();
        v.resize(16, 0);
        v.push(0x84);
        v.extend_from_slice(&(value.len() as u32).to_be_bytes());
        v.extend_from_slice(value);
        v
    }

    fn item(tag: u16, value: &[u8]) -> Vec<u8> {
        [&tag.to_be_bytes()[..], &(value.len() as u16).to_be_bytes(), value].concat()
    }

    fn set(kind: u8, items: &[Vec<u8>]) -> Vec<u8> {
        let mut key = SET.to_vec();
        key.extend_from_slice(&[0x01, kind, 0x00]);
        klv(&key, &items.concat())
    }

    fn write(name: &str, parts: &[Vec<u8>]) -> std::path::PathBuf {
        let p = std::env::temp_dir().join(format!("mxf-{name}-{}.mxf", std::process::id()));
        std::fs::write(&p, parts.concat()).unwrap();
        p
    }

    #[test]
    fn one_run_of_pictures_is_cut_by_the_index_tables_frame_size() {
        let picture = set(0x28, &[item(0x3001, &[0, 0, 0x5d, 0xc0, 0, 0, 0x03, 0xe9])]);
        let essence = klv(&[&ELEMENT[..], &[0x15, 0x01, 0x06, 0x00]].concat(), &[7u8; 300]);
        let index = klv(&[&INDEX[..], &[0x01, 0x00]].concat(), &item(0x3f05, &100u32.to_be_bytes()));
        let p = write("run", &[picture.clone(), essence.clone(), index]);
        let ix = video_index(&p).unwrap();
        let at = (picture.len() + 21) as u64;
        assert_eq!((ix.timescale, ix.deltas.clone()), (24000, vec![1001; 3]));
        assert_eq!(ix.offsets, vec![at, at + 100, at + 200]);
        assert_eq!(ix.sizes, vec![100; 3]);
        assert!(is_mxf(&p));
        let _ = std::fs::remove_file(&p);
        // A block under a key that is not SMPTE's (Avid writes its own) is stepped over.
        let own = klv(&[0x80, 0x53, 0x08, 0x00, 0x36, 0x21], &[9u8; 96]);
        let index = klv(&[&INDEX[..], &[0x01, 0x00]].concat(), &item(0x3f05, &100u32.to_be_bytes()));
        let p = write("own", &[picture.clone(), own.clone(), essence.clone(), index]);
        assert_eq!(video_index(&p).unwrap().offsets[0], at + own.len() as u64);
        let _ = std::fs::remove_file(&p);
        // With no index table there is no telling where each frame starts.
        let p = write("bare", &[picture, essence]);
        assert!(video_index(&p).is_err());
        let _ = std::fs::remove_file(&p);
    }

    #[test]
    fn a_frame_of_each_track_in_turn_gives_frames_and_sound_chunks() {
        let picture = set(0x28, &[item(0x3001, &[0, 0, 0, 25, 0, 0, 0, 1])]);
        let sound = set(0x48, &[item(0x3d01, &16u32.to_be_bytes()), item(0x3d07, &2u32.to_be_bytes()), item(0x3d03, &[0, 0, 0xbb, 0x80, 0, 0, 0, 1])]);
        let v = |n: usize| klv(&[&ELEMENT[..], &[0x15, 0x01, 0x05, 0x01]].concat(), &vec![1u8; n]);
        let a = |n: usize| klv(&[&ELEMENT[..], &[0x16, 0x01, 0x01, 0x01]].concat(), &vec![2u8; n]);
        let parts = [picture, sound, v(50), a(8), v(60), a(8)];
        let p = write("turns", &parts);
        let start: usize = parts[..2].iter().map(Vec::len).sum();
        let ix = video_index(&p).unwrap();
        assert_eq!(ix.sizes, vec![50, 60]);
        assert_eq!(ix.offsets, vec![(start + 21) as u64, (start + 21 + 50 + 21 + 8 + 21) as u64]);
        let au = audio_indexes(&p).unwrap();
        assert_eq!(au.len(), 2, "each channel a track");
        assert_eq!((au[1].channels, au[1].channel, au[1].bytes_per_sample, au[1].samples), (2, 1, 4, 4));
        assert_eq!(au[0].locate(0), Some(((start + 21 + 50 + 21) as u64, 2)));
        assert_eq!(au[0].locate(3).map(|l| l.1), Some(1));
        let _ = std::fs::remove_file(&p);
    }
}
