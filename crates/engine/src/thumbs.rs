//! Small frames of clips, for bins: decoded off the command loop by threads of their own
//! at a low priority, from the smallest proxy that has the frame (else the original),
//! shrunk and made RGB on the CPU (a frame 160 wide is cheap), and kept in memory and
//! on disk in the media's library (`thumbs/<media id>/<frame>-<width>.rgb`), so a bin
//! opened again has its pictures at once. Asked for, one not made yet is queued and
//! said to be pending: the client asks again. One kept on disk is read at once; making
//! new ones waits while a fast-tracked ingest wants the processor (fast_track.rs).

use text::tx;
use std::collections::{HashMap, HashSet, VecDeque};
use std::path::PathBuf;
use std::sync::{Arc, Condvar, Mutex};

use anyhow::{Result, anyhow, bail};
use cache::clip::Clip;
use media::frame::{FrameDescriptor, PixelFormat};

/// Nice level of the thumbnail threads: below decoding for playback.
const THUMB_NICE: i32 = 15;
/// Thumbnails kept in memory (about 43 KB each at 160x90).
const KEEP: usize = 4000;
/// How long a thumbnail that couldn't be made stays so before it is tried again when
/// asked for (its drive was away, its file not all there yet).
const RETRY: std::time::Duration = std::time::Duration::from_secs(10);
/// The widest thumbnail made.
pub const MAX_WIDTH: u32 = 640;

/// A media file's frame at a width.
pub type Key = (String, i64, u32);

pub struct Thumb {
    pub width: u32,
    pub height: u32,
    /// 8-bit RGB, row after row.
    pub rgb: Vec<u8>,
}

/// Opens a thumbnail's media, on a thumbnail thread.
pub type Opener = Box<dyn FnOnce() -> Result<Arc<Clip>> + Send>;

struct Job {
    key: Key,
    clip: Opener,
    disk: Option<Disk>,
}

/// Where a thumbnail is kept: `file` in media's folder `dir`, once that is made sure to be
/// of the file whose source hashes as `hash` (folder_for), on a thumbnail thread: making
/// sure wrote and synced the folder's `source` mark, about 7 ms for each new clip on the
/// command loop (a bin's frame view waited for it).
#[derive(Clone)]
pub struct Disk {
    pub dir: PathBuf,
    pub hash: String,
    pub file: String,
}

impl Disk {
    /// Kept already, its folder already marked as this file's: read even while held.
    fn kept(&self) -> bool {
        let mark = self.dir.join("source");
        self.dir.join(&self.file).exists() && std::fs::read_to_string(shared::local(&mark).unwrap_or(mark)).ok().as_deref() == Some(self.hash.as_str())
    }
}

#[derive(Default)]
struct State {
    queue: VecDeque<Job>,
    queued: HashSet<Key>,
    made: HashMap<Key, Result<Arc<Thumb>, String>>,
    /// When each that couldn't be made failed.
    failed: HashMap<Key, std::time::Instant>,
    order: VecDeque<Key>,
    shutdown: bool,
}

struct Shared {
    state: Mutex<State>,
    work: Condvar,
    fast: Arc<crate::fast_track::FastTrack>,
}

pub struct Thumbs {
    shared: Arc<Shared>,
    workers: Vec<std::thread::JoinHandle<()>>,
}

impl Thumbs {
    pub fn new(workers: usize, fast: Arc<crate::fast_track::FastTrack>) -> Thumbs {
        let shared = Arc::new(Shared { state: Mutex::new(State::default()), work: Condvar::new(), fast });
        let workers = (0..workers.max(1))
            .map(|i| {
                let s = shared.clone();
                std::thread::Builder::new().name(format!("thumbs-{i}")).spawn(move || worker(&s)).expect("spawning thumbnail thread")
            })
            .collect();
        Thumbs { shared, workers }
    }

    /// The thumbnail if it is made (or could not be), else None, having queued it: `clip`
    /// opens the media, on a thumbnail thread and only if `disk` (where it is kept) has
    /// none: opening a file took about 10 ms, and a bin's first look at new clips waited
    /// that long for each on the command loop.
    pub fn get(&self, key: &Key, clip: Opener, disk: Option<Disk>) -> Option<Result<Arc<Thumb>, String>> {
        let mut st = self.shared.state.lock().unwrap();
        // One that couldn't be made is tried again after a while: said once, it was never
        // made again, though its media came back.
        if st.made.get(key).is_some_and(|r| r.is_err()) && st.failed.get(key).is_none_or(|t| t.elapsed() >= RETRY) {
            st.made.remove(key);
            st.failed.remove(key);
            st.order.retain(|k| k != key);
        }
        if let Some(r) = st.made.get(key) {
            return Some(r.clone());
        }
        if st.queued.contains(key) {
            return None;
        }
        st.queued.insert(key.clone());
        st.queue.push_back(Job { key: key.clone(), clip, disk });
        drop(st);
        self.shared.work.notify_one();
        None
    }

    /// Forget the thumbnails made of media `key` (it was ingested again).
    pub fn forget(&self, media: &str) {
        let mut st = self.shared.state.lock().unwrap();
        st.made.retain(|k, _| k.0 != media);
        st.failed.retain(|k, _| k.0 != media);
        st.order.retain(|k| k.0 != media);
    }
}

impl Drop for Thumbs {
    fn drop(&mut self) {
        self.shared.state.lock().unwrap().shutdown = true;
        self.shared.work.notify_all();
        for w in self.workers.drain(..) {
            let _ = w.join();
        }
    }
}

fn worker(shared: &Shared) {
    platform::thread::set_nice(THUMB_NICE); // failure only leaves the default
    let mut decoders = cache::pool::Decoders::default();
    // While held: those this thread has looked for on disk and not found (looked for once
    // each, not at every turn).
    let mut not_kept: HashSet<Key> = HashSet::new();
    loop {
        let job = {
            let mut st = shared.state.lock().unwrap();
            loop {
                if st.shutdown {
                    return;
                }
                if !shared.fast.holds() {
                    not_kept.clear();
                    match st.queue.pop_front() {
                        Some(j) => break j,
                        None => st = shared.work.wait(st).unwrap(),
                    }
                    continue;
                }
                // Held for a fast-tracked ingest, only those kept on disk are read. Which
                // are is looked up with the queue let go: it read files (on a share, even)
                // for the whole queue while GetThumbnails waited to add to it.
                let look: Vec<(Key, Disk)> = st.queue.iter().filter(|j| !not_kept.contains(&j.key)).filter_map(|j| Some((j.key.clone(), j.disk.clone()?))).take(64).collect();
                if look.is_empty() {
                    st = shared.work.wait_timeout(st, std::time::Duration::from_millis(250)).unwrap().0;
                    continue;
                }
                drop(st);
                let found = look.iter().find(|(_, d)| d.kept()).map(|(k, _)| k.clone());
                let upto = found.as_ref().and_then(|k| look.iter().position(|(l, _)| l == k)).unwrap_or(look.len());
                not_kept.extend(look.into_iter().take(upto).map(|(k, _)| k));
                st = shared.state.lock().unwrap();
                // Another thread may have taken it meanwhile.
                if let Some(j) = found.and_then(|k| st.queue.iter().position(|j| j.key == k)).and_then(|i| st.queue.remove(i)) {
                    break j;
                }
            }
        };
        let key = job.key.clone();
        let r = make(job, &mut decoders).map(Arc::new).map_err(|e| format!("{e:#}"));
        let mut st = shared.state.lock().unwrap();
        st.queued.remove(&key);
        if r.is_err() {
            st.failed.insert(key.clone(), std::time::Instant::now());
        } else {
            st.failed.remove(&key);
        }
        st.made.insert(key.clone(), r);
        st.order.push_back(key);
        while st.order.len() > KEEP {
            if let Some(k) = st.order.pop_front() {
                st.made.remove(&k);
            }
        }
    }
}

fn make(job: Job, decoders: &mut cache::pool::Decoders) -> Result<Thumb> {
    let disk = job.disk.map(|d| folder_for(&d.dir, &d.hash).join(d.file));
    if let Some(t) = disk.as_deref().and_then(read_kept) {
        return Ok(t);
    }
    let (_, n, width) = job.key;
    let original = (job.clip)()?;
    let clip = pick(&original, n, width).ok_or_else(|| anyhow!(tx!("frame {n} is not in the media (it has {frames})", frames = original.frames())))?;
    let mut packet = Vec::new();
    let mut data = vec![0u8; clip.descriptor.bytes() as usize];
    let d = decoders.decode(&clip, n, 1, &mut packet, &mut data).map_err(|e| anyhow!("{e}"))?;
    let t = shrink(&d, &data, width)?;
    if let Some(p) = &disk {
        keep(p, &t);
    }
    Ok(t)
}

/// The smallest of the original and its proxies at least `width` wide (else the widest
/// smaller) that has frame `n`.
fn pick(original: &Arc<Clip>, n: i64, width: u32) -> Option<Arc<Clip>> {
    let mut all: Vec<Arc<Clip>> = original.proxies().into_iter().filter(|p| p.has(n)).collect();
    if !original.is_offline() && n >= 0 && n < original.frames() {
        all.push(original.clone());
    }
    let big = all.iter().filter(|c| c.descriptor.width >= width).min_by_key(|c| c.descriptor.width).cloned();
    big.or_else(|| all.into_iter().max_by_key(|c| c.descriptor.width))
}

/// Media's thumbnail folder `dir`, made sure to be of the file whose source hashes as
/// `hash`: its `source` file says so, else (moved in by hand from another library, or
/// kept before folders said) what is in it is let go and it is made the folder of this
/// file. Looked at again whenever the folder changes (files put in by hand, say).
pub fn folder_for(dir: &std::path::Path, hash: &str) -> std::path::PathBuf {
    use std::collections::HashMap;
    type Checked = HashMap<std::path::PathBuf, (String, Option<std::time::SystemTime>)>;
    static CHECKED: Mutex<Option<Checked>> = Mutex::new(None);
    let changed = || std::fs::metadata(dir).and_then(|m| m.modified()).ok();
    let now = changed();
    if CHECKED.lock().unwrap().get_or_insert_with(HashMap::new).get(dir).is_some_and(|(h, t)| h == hash && *t == now) {
        return dir.to_path_buf();
    }
    // One thread at a time from here: two making a new clip's first thumbnails both found
    // no mark, and the second let go of the thumbnail and mark the first had just written.
    static MARKING: Mutex<()> = Mutex::new(());
    let _one = MARKING.lock().unwrap();
    let mark = dir.join("source");
    if std::fs::read_to_string(shared::local(&mark).unwrap_or_else(|| mark.clone())).ok().as_deref() != Some(hash) {
        for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
            let _ = std::fs::remove_file(e.path());
        }
        if std::fs::create_dir_all(dir).is_ok() {
            let _ = shared::write_whole(&mark, hash.as_bytes());
        }
    }
    CHECKED.lock().unwrap().get_or_insert_with(HashMap::new).insert(dir.to_path_buf(), (hash.to_string(), changed()));
    dir.to_path_buf()
}

fn read_kept(p: &std::path::Path) -> Option<Thumb> {
    let b = std::fs::read(shared::local(p)?).ok()?;
    let (w, h) = (u32::from_le_bytes(b.get(0..4)?.try_into().ok()?), u32::from_le_bytes(b.get(4..8)?.try_into().ok()?));
    (b.len() == 8 + (w * h * 3) as usize).then(|| Thumb { width: w, height: h, rgb: b[8..].to_vec() })
}

fn keep(p: &std::path::Path, t: &Thumb) {
    let mut b = Vec::with_capacity(8 + t.rgb.len());
    b.extend_from_slice(&t.width.to_le_bytes());
    b.extend_from_slice(&t.height.to_le_bytes());
    b.extend_from_slice(&t.rgb);
    // Written aside and moved, so a reader never sees half of one; a failure only means
    // it is made again next time.
    let tmp = p.with_extension("part");
    if p.parent().is_some_and(|d| std::fs::create_dir_all(d).is_ok()) && std::fs::write(&tmp, &b).is_ok() {
        let _ = std::fs::rename(&tmp, p);
    }
}

/// A decoded frame shrunk to `width` (its height kept in proportion), each pixel the
/// mean of a 4x4 grid of samples over the source pixels it covers, made 8-bit RGB with
/// the frame's matrix and range (its transfer left as it is: the picture as recorded).
pub fn shrink(d: &FrameDescriptor, data: &[u8], width: u32) -> Result<Thumb> {
    let (sw, sh) = (d.width as usize, d.height as usize);
    if sw == 0 || sh == 0 {
        bail!(tx!("an empty frame"));
    }
    let tw = (width as usize).clamp(1, sw);
    let th = ((sh * tw + sw / 2) / sw).max(1);
    // A shot's own alpha (after its picture planes) is left out: the picture as recorded.
    let f = d.format.picture();
    let rgb_planes = matches!(f, PixelFormat::Gbrp10 | PixelFormat::Gbrp12);
    if matches!(f, PixelFormat::RgbaF16 | PixelFormat::RgbaF32 | PixelFormat::Rgba8) {
        bail!(tx!("no thumbnails from {f:?} frames yet"));
    }
    let bytes = f.sample_bytes() as usize;
    let max = ((1u32 << f.bit_depth()) - 1) as f32;
    let planes = f.planes();
    let mut offsets = [0usize; 3];
    let mut at = 0;
    for (i, &(dx, dy)) in planes.iter().enumerate() {
        offsets[i] = at;
        at += (sw / dx as usize) * (sh / dy as usize) * bytes;
    }
    if data.len() < at {
        bail!("the frame is {data} bytes, not {at}", data = data.len());  // not text
    }
    let sample = |plane: usize, x: usize, y: usize| -> f32 {
        let (dx, dy) = planes[plane];
        let pw = sw / dx as usize;
        let i = offsets[plane] + ((y / dy as usize) * pw + x / dx as usize) * bytes;
        if bytes == 1 { data[i] as f32 } else { u16::from_le_bytes([data[i], data[i + 1]]) as f32 }
    };
    // Limited range at this depth: black at 16, white at 235, chroma 16 to 240, each
    // scaled by 2^(bits - 8) (64 and 940 for 10-bit), exactly as BT.709 gives them.
    let step = (1u32 << (f.bit_depth() - 8)) as f32;
    // Y'CbCr to R'G'B' by H.273 matrix: 5 and 6 are BT.601, 9 BT.2020, anything else 709.
    let (kr, kb) = match d.color.matrix {
        5 | 6 => (0.299, 0.114),
        9 | 10 => (0.2627, 0.0593),
        _ => (0.2126, 0.0722),
    };
    let kg = 1.0 - kr - kb;
    let full = d.color.full_range;
    let mut rgb = vec![0u8; tw * th * 3];
    for ty in 0..th {
        for tx in 0..tw {
            let (x0, x1) = (tx * sw / tw, ((tx + 1) * sw / tw).max(tx * sw / tw + 1));
            let (y0, y1) = (ty * sh / th, ((ty + 1) * sh / th).max(ty * sh / th + 1));
            let mut acc = [0f32; 3];
            let mut count = 0f32;
            for gy in 0..4 {
                let y = y0 + (y1 - y0) * gy / 4;
                for gx in 0..4 {
                    let x = x0 + (x1 - x0) * gx / 4;
                    for (p, a) in acc.iter_mut().enumerate() {
                        *a += sample(p, x, y);
                    }
                    count += 1.0;
                }
            }
            let [a, b, c] = acc.map(|v| v / count);
            let (r, g, bl) = if rgb_planes {
                (c / max, a / max, b / max) // G, B, R planes
            } else {
                let mid = 128.0 * step;
                let (y, cb, cr) = if full {
                    (a / max, (b - mid) / max, (c - mid) / max)
                } else {
                    ((a - 16.0 * step) / (219.0 * step), (b - mid) / (224.0 * step), (c - mid) / (224.0 * step))
                };
                let r = y + 2.0 * (1.0 - kr) * cr;
                let bl = y + 2.0 * (1.0 - kb) * cb;
                let g = (y - kr * r - kb * bl) / kg;
                (r, g, bl)
            };
            let o = (ty * tw + tx) * 3;
            rgb[o] = (r.clamp(0.0, 1.0) * 255.0 + 0.5) as u8;
            rgb[o + 1] = (g.clamp(0.0, 1.0) * 255.0 + 0.5) as u8;
            rgb[o + 2] = (bl.clamp(0.0, 1.0) * 255.0 + 0.5) as u8;
        }
    }
    Ok(Thumb { width: tw as u32, height: th as u32, rgb })
}

#[cfg(test)]
mod tests {
    use super::*;
    use media::frame::ColorInfo;

    /// A 10-bit 4:2:2 frame of one limited-range 709 color.
    fn flat(w: u32, h: u32, y: u16, cb: u16, cr: u16) -> (FrameDescriptor, Vec<u8>) {
        let d = FrameDescriptor { width: w, height: h, format: PixelFormat::Yuv422p10, color: ColorInfo::REC709 };
        let mut data = Vec::new();
        for (v, n) in [(y, w * h), (cb, w / 2 * h), (cr, w / 2 * h)] {
            for _ in 0..n {
                data.extend_from_slice(&v.to_le_bytes());
            }
        }
        (d, data)
    }

    #[test]
    fn a_frame_shrinks_in_proportion_with_its_colours() {
        let (d, data) = flat(1920, 1080, 64, 512, 512); // black
        let t = shrink(&d, &data, 160).unwrap();
        assert_eq!((t.width, t.height, t.rgb.len()), (160, 90, 160 * 90 * 3));
        assert!(t.rgb.iter().all(|&v| v == 0), "limited-range black is black");
        let (d, data) = flat(1920, 1080, 940, 512, 512); // white
        assert!(shrink(&d, &data, 160).unwrap().rgb.iter().all(|&v| v == 255));
        // 709 red: Y' 250, Cb 409, Cr 960 (10-bit).
        let (d, data) = flat(64, 36, 250, 409, 960);
        let t = shrink(&d, &data, 16).unwrap();
        let px = &t.rgb[0..3];
        assert!(px[0] > 245 && px[1] < 10 && px[2] < 10, "red stays red: {px:?}");
    }
}
