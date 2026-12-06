//! A cataloged media file opened for reading: frame N's bytes come from one `pread`
//! at the offset in the ingest index.
//!
//! An original clip can carry its proxies, each a clip of its own (its own id, so its
//! frames are cached and shown apart from the original's) whose frames come from chunk
//! files of the library's proxy store. Frame N of a proxy is frame N of its original.
//! Which one a layer shows is the shared `ProxyChoice`, asked frame by frame through
//! `Clip::pick`; a proxy frame not made yet comes from the original. An original whose
//! file is missing (offline) plays from its proxies. Proxies made while a clip is open
//! join it chunk by chunk (`Clip::attach`).
//!
//! A shot with its own transparency has an alpha element (an original's beside its file,
//! a proxy's beside each chunk): its frames decode to the picture with the alpha plane
//! after it (`PixelFormat::with_alpha`), read from both files.
//!
//! A still is a picture the engine drew itself (a title): no file, one frame that is
//! shown for every frame asked of it, so it is cached and uploaded once.

use std::fs::File;
use platform::fs::ReadAt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, Ordering};
use std::sync::{Arc, LazyLock, Mutex, OnceLock, RwLock, Weak};
use std::time::Duration;

use anyhow::{Context, Result, ensure};
use ingest::catalog::Indexed;
use ingest::proxy::{CHUNK, Chunk, Spec};
use media::frame::{ColorInfo, FrameDescriptor, PixelFormat};
use media::time::Rate;

pub type ClipId = i64;

static NEXT_LIVE: AtomicI64 = AtomicI64::new(1 << 40);

/// A clip id for a proxy that joins a clip already open: far above any id given out
/// when opening clips.
pub fn live_id() -> ClipId {
    NEXT_LIVE.fetch_add(1, Ordering::Relaxed)
}

/// How layers choose between an original and its proxies.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum ProxyMode {
    /// Originals only (offline originals still play from proxies).
    Off,
    /// The smallest proxy that covers the layer's pixels on screen, and the original
    /// once parked for a moment; but a clip given a proxy to stay within the machine's
    /// budget (`Clip::set_floor`) plays from that or smaller, parked too.
    #[default]
    Auto,
    /// Proxies wherever made: the smallest covering the layer, else the biggest.
    Proxies,
    /// This kind wherever it is made.
    Fixed(Spec),
}

/// How long parked on a frame before Auto shows originals.
pub const REST: Duration = Duration::from_millis(250);

/// Which proxy layers show: shared by every clip of an engine and changed while playing.
pub struct ProxyChoice {
    mode: RwLock<ProxyMode>,
    /// Auto: parked this long, show originals; None stays on proxies.
    rest: RwLock<Option<Duration>>,
    /// Auto: shuttling faster than 1x, show the biggest proxy made even where it does not
    /// cover the layer on screen.
    shuttle_proxies: AtomicBool,
    /// Parked, show originals whatever the mode (for reading pixels).
    force_originals: AtomicBool,
    /// Parked, show originals whatever the mode (asked for, to look at them).
    show_originals: AtomicBool,
    /// Media locations whose clips play by a mode of their own: (folder, mode).
    locations: RwLock<Vec<(PathBuf, ProxyMode)>>,
}

impl Default for ProxyChoice {
    fn default() -> ProxyChoice {
        ProxyChoice {
            mode: RwLock::new(ProxyMode::Auto),
            rest: RwLock::new(Some(REST)),
            shuttle_proxies: AtomicBool::new(true),
            force_originals: AtomicBool::new(false),
            show_originals: AtomicBool::new(false),
            locations: RwLock::new(Vec::new()),
        }
    }
}

impl ProxyChoice {
    pub fn get(&self) -> ProxyMode {
        *self.mode.read().unwrap()
    }

    pub fn set(&self, mode: ProxyMode) {
        *self.mode.write().unwrap() = mode;
    }

    pub fn rest(&self) -> Option<Duration> {
        *self.rest.read().unwrap()
    }

    pub fn set_rest(&self, rest: Option<Duration>) {
        *self.rest.write().unwrap() = rest;
    }

    pub fn shuttle_proxies(&self) -> bool {
        self.shuttle_proxies.load(Ordering::Relaxed)
    }

    pub fn set_shuttle_proxies(&self, on: bool) {
        self.shuttle_proxies.store(on, Ordering::Relaxed);
    }

    pub fn force_originals(&self, on: bool) {
        self.force_originals.store(on, Ordering::Relaxed);
    }

    pub fn show_originals(&self) -> bool {
        self.show_originals.load(Ordering::Relaxed)
    }

    pub fn set_show_originals(&self, on: bool) {
        self.show_originals.store(on, Ordering::Relaxed);
    }

    /// Media locations that play by a mode of their own, in place of this machine's.
    pub fn set_locations(&self, l: Vec<(PathBuf, ProxyMode)>) {
        *self.locations.write().unwrap() = l;
    }

    /// The mode a clip whose file is at `path` plays by: its location's, else the mode.
    pub fn mode_for(&self, path: &Path) -> ProxyMode {
        let l = self.locations.read().unwrap();
        if !l.is_empty()
            && let Some((_, m)) = l.iter().filter(|(at, _)| path.starts_with(at)).max_by_key(|(at, _)| at.as_os_str().len())
        {
            return *m;
        }
        drop(l);
        self.get()
    }

    /// The mode a name gives: "auto", "proxies", "originals" (or "off"), or a kind.
    pub fn parse_mode(name: &str) -> Result<ProxyMode> {
        Ok(match name {
            "auto" => ProxyMode::Auto,
            "proxies" => ProxyMode::Proxies,
            "originals" | "off" => ProxyMode::Off,
            s => ProxyMode::Fixed(s.parse()?),
        })
    }
}

/// What a layer needs of a frame: how many pixels it covers on screen ((0, 0) when not
/// known: originals), and how long the playhead has been parked on it, if it is.
#[derive(Clone, Copy, Debug, Default)]
pub struct Want {
    pub size: (u32, u32),
    pub parked: Option<Duration>,
    /// Shuttling faster than 1x.
    pub fast: bool,
}

/// A file to read frames from: an original's, held open while its clip is; or a proxy
/// piece's, opened when first read and closed again when many others have been read
/// since. A proxy is a file per CHUNK frames, so a cut using thousands of proxied clips
/// would otherwise hold hundreds of thousands of files open.
enum Src {
    Piece(Arc<Piece>),
    /// An original (or its alpha element), opened by the first read of it and kept open.
    Later(Later),
}

/// A file opened when it is first read, not when its clip is made: a clip is made on
/// the engine's own thread as a sequence loads, and an open on shared storage waits as
/// long as the storage does (a server took 70 s for each of some files, and the engine
/// answered nothing until every one of a sequence's had opened). The read that opens
/// it is a decode thread's, so only that clip's frames wait.
struct Later {
    path: PathBuf,
    file: OnceLock<File>,
}

impl Later {
    fn new(path: &Path) -> Src {
        Src::Later(Later { path: path.to_path_buf(), file: OnceLock::new() })
    }

    fn file(&self) -> std::io::Result<&File> {
        if let Some(f) = self.file.get() {
            return Ok(f);
        }
        // Opened with nothing held: two reads may both open it, and one's file is kept.
        let f = File::open(&self.path)?;
        advise_random(&f);
        Ok(self.file.get_or_init(|| f))
    }
}

/// A proxy piece's file, by its path, open or not.
struct Piece {
    path: PathBuf,
    file: Mutex<Option<Arc<File>>>,
    /// When it was last read, in reads of any piece (the pool's clock).
    used: AtomicU64,
}

/// At most this many proxy pieces are open at once; the least recently read close first.
/// 2048 pieces of 96 frames are over an hour and a half of picture.
pub const OPEN_PIECES: usize = 2048;

/// Proxy pieces open now.
static OPEN: LazyLock<Mutex<Vec<Weak<Piece>>>> = LazyLock::new(|| Mutex::new(Vec::new()));
static CLOCK: AtomicU64 = AtomicU64::new(0);

/// For the checks: with EDITBRAIN_SLOW_READS_MS set when the engine starts, every frame
/// read first waits that long, one read at a time, as a drive that serves its reads in
/// turn and takes that long for each (a network share with nothing read ahead). What a
/// slow drive does to the picture can then be checked on any drive.
fn slow_drive() {
    static SLOW: LazyLock<Option<Duration>> = LazyLock::new(|| std::env::var("EDITBRAIN_SLOW_READS_MS").ok()?.trim().parse().ok().filter(|ms| *ms > 0).map(Duration::from_millis));
    static TURN: Mutex<()> = Mutex::new(());
    if let Some(each) = *SLOW {
        let _turn = TURN.lock().unwrap();
        std::thread::sleep(each);
    }
}

/// How many proxy pieces are open now.
pub fn open_pieces() -> usize {
    // Counted with the list let go of: a piece no clip holds any more closes its file as
    // it is dropped here, and a close on shared storage waits as long as the storage does.
    let pieces: Vec<Arc<Piece>> = OPEN.lock().unwrap().iter().filter_map(Weak::upgrade).collect();
    pieces.iter().filter(|p| p.file.lock().unwrap().is_some()).count()
}

impl Piece {
    fn new(path: PathBuf) -> Result<Arc<Piece>> {
        // Made pieces are checked now, as an open would have: one missing stays unmade.
        // (Asked without waiting long on storage that has stopped answering: clips are
        // made on the engine's own thread.)
        ensure!(platform::fs::there_soon(&path) != Some(false), "opening {}: there is no such file", path.display());
        Ok(Arc::new(Piece { path, file: Mutex::new(None), used: AtomicU64::new(0) }))
    }

    /// Its file, opened if it is not open; a read in hand keeps it open even if the pool
    /// closes it meanwhile.
    fn file(self: &Arc<Piece>) -> std::io::Result<Arc<File>> {
        self.used.store(CLOCK.fetch_add(1, Ordering::Relaxed), Ordering::Relaxed);
        if let Some(f) = self.file.lock().unwrap().as_ref() {
            return Ok(f.clone());
        }
        // Opened, and the pieces past the cap closed, with no lock held: on shared storage
        // that has stopped answering an open or a close waits until it answers again, and
        // Status counts the open pieces through these locks (the engine answered nothing
        // for the minute a server took to come back).
        let f = Arc::new(File::open(&self.path)?);
        advise_random(&f);
        {
            let mut slot = self.file.lock().unwrap();
            // Another read opened it meanwhile: its file is the one kept.
            if let Some(have) = slot.as_ref() {
                return Ok(have.clone());
            }
            *slot = Some(f.clone());
        }
        let mut closed: Vec<(Arc<Piece>, Option<Arc<File>>)> = Vec::new();
        {
            let mut open = OPEN.lock().unwrap();
            open.retain(|w| w.strong_count() > 0);
            open.push(Arc::downgrade(self));
            while open.len() > OPEN_PIECES {
                let oldest = (0..open.len())
                    .filter_map(|i| open[i].upgrade().map(|p| (i, p)))
                    .filter(|(_, p)| !Arc::ptr_eq(p, self))
                    .min_by_key(|(_, p)| p.used.load(Ordering::Relaxed));
                let Some((i, p)) = oldest else { break };
                let file = p.file.lock().unwrap().take();
                closed.push((p, file));
                open.swap_remove(i);
            }
        }
        drop(closed);
        Ok(f)
    }
}

impl Src {
    fn with<R>(&self, f: impl FnOnce(&File) -> R) -> std::io::Result<R> {
        match self {
            Src::Piece(p) => Ok(f(p.file()?.as_ref())),
            Src::Later(l) => Ok(f(l.file()?)),
        }
    }

    /// Only if open now: nothing is opened to do it.
    fn if_open(&self, f: impl FnOnce(&File)) {
        match self {
            Src::Piece(p) => {
                if let Some(file) = p.file.lock().unwrap().clone() {
                    f(&file)
                }
            }
            Src::Later(l) => {
                if let Some(file) = l.file.get() {
                    f(file)
                }
            }
        }
    }
}

/// Where a frame's bytes are read from.
enum Loc<'a> {
    Src(&'a Src),
}

impl Loc<'_> {
    fn with<R>(&self, f: impl FnOnce(&File) -> R) -> std::io::Result<R> {
        match self {
            Loc::Src(s) => s.with(f),
        }
    }
}

struct Chunked {
    file: Src,
    offsets: Vec<u64>,
    sizes: Vec<u32>,
    /// The chunk's alpha element, for a proxy of a shot with one.
    alpha: Option<Box<Chunked>>,
    /// An alpha element's codec configuration, which its decoder needs.
    extra: Arc<Vec<u8>>,
}

enum Store {
    /// One file holding every frame: an original (and its alpha element, if it has one).
    Whole { file: Src, offsets: Vec<u64>, sizes: Vec<u32>, alpha: Option<Box<Chunked>> },
    /// An original whose file is missing.
    Offline,
    /// A proxy: chunk k holds frames [k * CHUNK, (k + 1) * CHUNK), once it is made.
    Chunks(Vec<OnceLock<Chunked>>),
    /// A still: its one frame's planes, as a decoder would hand them over.
    Still(Arc<Vec<u8>>),
    /// Stills, frame `n` showing `stills[index[n]]` (the last past the end): generated
    /// pictures that change now and then (a leader's numbers).
    Stills { stills: Vec<Arc<Vec<u8>>>, index: Vec<u16> },
    /// Pictures drawn as they are asked for (a credit roll): too many to keep, each made
    /// when shown, the last few kept.
    Drawn(Arc<Drawn>),
    /// An original in a long-GOP format, its frames served uncompressed by the long-GOP
    /// helper (`file`, as it opened it), counted by the frame index made at ingest.
    Served(ServedFile),
}

/// A file the long-GOP helper has open for a clip, closed when the clip goes.
struct ServedFile {
    helper: Arc<lgproto::Helper>,
    file: u64,
}

impl Drop for ServedFile {
    fn drop(&mut self) {
        self.helper.close_soon(self.file);
    }
}

/// A picture made frame by frame when asked (Clip::drawn): `draw(n)` gives frame n's
/// planes, n within 0..frames (before it the first, after it the last).
pub struct Drawn {
    pub frames: i64,
    /// What it is, lasting past this run (a document's hash and size): with the frame
    /// number, a frame's identity for the render cache, without drawing it.
    pub ident: String,
    draw: Box<dyn Fn(i64) -> Vec<u8> + Send + Sync>,
    recent: Mutex<std::collections::VecDeque<(i64, Arc<Vec<u8>>)>>,
}

/// How many drawn frames a drawn clip keeps.
const DRAWN_KEPT: usize = 6;

impl Drawn {
    pub fn new(frames: i64, ident: String, draw: impl Fn(i64) -> Vec<u8> + Send + Sync + 'static) -> Drawn {
        Drawn { frames: frames.max(1), ident, draw: Box::new(draw), recent: Mutex::new(Default::default()) }
    }

    /// Frame `n`, drawn now unless it was lately.
    pub fn frame(&self, n: i64) -> Arc<Vec<u8>> {
        let n = n.clamp(0, self.frames - 1);
        if let Ok(r) = self.recent.lock()
            && let Some((_, d)) = r.iter().find(|(k, _)| *k == n)
        {
            return d.clone();
        }
        let d = Arc::new((self.draw)(n));
        if let Ok(mut r) = self.recent.lock() {
            if r.len() >= DRAWN_KEPT {
                r.pop_front();
            }
            r.push_back((n, d.clone()));
        }
        d
    }
}

/// How many frames a still has: far more than any timeline, so its handles never end,
/// and few enough that frames times flicks a frame stays well inside an i64.
pub const STILL_FRAMES: i64 = 1 << 32;

pub struct Clip {
    pub id: ClipId,
    /// The media key ("<library>#<id>") it plays, a proxy its original's; "" if not known.
    pub key: String,
    pub path: PathBuf,
    pub descriptor: FrameDescriptor,
    /// The codec its picture is in: an original's own (DNx, or ProRes cut where it is); a proxy's is DNx.
    pub codec: decode::PictureCodec,
    pub rate: Rate,
    /// The proxy kind, for a proxy; None for an original.
    pub spec: Option<Spec>,
    /// An original's proxies, one per kind made; more join while it is open.
    proxies: RwLock<Vec<Arc<Clip>>>,
    choice: Option<Arc<ProxyChoice>>,
    /// Auto: the proxy this original plays from at most, so playback stays within the
    /// machine's budget; None when its original fits.
    floor: RwLock<Option<Spec>>,
    frames: i64,
    store: Store,
    /// A still read from a file (a photo): its one frame shows whatever frame is asked,
    /// for as many frames as a drawn still has.
    held: bool,
    /// Its file is a piece of the whole: no proxies are made of it.
    partial: bool,
    /// What its pictures are wherever its file is (the catalog's, for an original); ""
    /// if not known.
    pub ident: String,
}

fn advise_random(file: &File) {
    // Reads are whole frames chosen by the decode pool's own prefetch, often not in
    // file order (reverse, shuttle strides, scrubbing); kernel readahead would only
    // read frames nobody asked for.
    platform::fs::advise(file, 0, 0, platform::fs::Advice::Random);
}

impl Clip {
    /// An original: its file is opened by the first read of a frame (`Later`), so making
    /// the clip waits on its storage no longer than `platform::fs::SOON`. A file its
    /// storage says is not there is refused, as an open would refuse it; storage that
    /// does not answer leaves that for the read to find.
    pub fn open(ix: &Indexed, color: ColorInfo) -> Result<Clip> {
        ensure!(platform::fs::there_soon(&ix.path) != Some(false), "opening {}: there is no such file", ix.path.display());
        let file = Later::new(&ix.path);
        let alpha = match &ix.alpha {
            Some(a) => {
                ensure!(a.offsets.len() == ix.offsets.len() && a.sizes.len() == ix.sizes.len(), "its alpha element has {} frames, the picture {}", a.offsets.len(), ix.offsets.len());
                ensure!(platform::fs::there_soon(&a.path) != Some(false), "its alpha element {} is missing", a.path.display());
                let f = Later::new(&a.path);
                Some(Box::new(Chunked { file: f, offsets: a.offsets.clone(), sizes: a.sizes.clone(), alpha: None, extra: Arc::new(a.extradata.clone()) }))
            }
            None => None,
        };
        Clip::with_store(ix, color, Store::Whole { file, offsets: ix.offsets.clone(), sizes: ix.sizes.clone(), alpha })
    }

    /// An original in a long-GOP format, its frames served by `helper`, which has it open
    /// as `file` (docs/media-resolution-spec.md, The long-GOP helper).
    pub fn served(ix: &Indexed, color: ColorInfo, helper: Arc<lgproto::Helper>, file: u64) -> Result<Clip> {
        Clip::with_store(ix, color, Store::Served(ServedFile { helper, file }))
    }

    /// Frame `n`, uncompressed, from the helper serving this clip, into `data` (its
    /// descriptor's size); false for a clip the helper doesn't serve.
    pub fn serve(&self, n: i64, buf: &mut Vec<u8>, data: &mut [u8]) -> Result<bool> {
        let Store::Served(s) = &self.store else { return Ok(false) };
        ensure!(n >= 0 && n < self.frames, "clip {} has no frame {n}", self.id);
        let got = s.helper.frame(s.file, n, buf)?;
        let d = self.descriptor;
        ensure!(got.width == d.width && got.height == d.height && buf.len() == data.len(), "the helper sent frame {n} at {}x{} in {} bytes, and the clip is {}x{} in {} bytes", got.width, got.height, buf.len(), d.width, d.height, data.len());
        data.copy_from_slice(buf);
        Ok(true)
    }

    /// Whether its frames are served by the long-GOP helper.
    pub fn is_served(&self) -> bool {
        matches!(self.store, Store::Served(_))
    }

    /// An original whose file is missing: it plays only from proxies.
    pub fn offline(ix: &Indexed, color: ColorInfo) -> Result<Clip> {
        Clip::with_store(ix, color, Store::Offline)
    }

    fn with_store(ix: &Indexed, color: ColorInfo, store: Store) -> Result<Clip> {
        let mut format = PixelFormat::from_ffmpeg(&ix.pix_fmt).with_context(|| format!("pixel format {}", ix.pix_fmt))?;
        if ix.alpha.is_some() {
            format = format.with_alpha().with_context(|| format!("{} has no alpha form", ix.pix_fmt))?;
        }
        ensure!(ix.offsets.len() == ix.sizes.len() && !ix.offsets.is_empty(), "empty or damaged frame index");
        Ok(Clip {
            id: ix.id,
            key: String::new(),
            path: ix.path.clone(),
            descriptor: FrameDescriptor { width: ix.width, height: ix.height, format, color },
            codec: ix.codec,
            rate: Rate { num: ix.rate.0, den: ix.rate.1 },
            spec: None,
            proxies: RwLock::new(Vec::new()),
            choice: None,
            floor: RwLock::new(None),
            frames: if ix.still { STILL_FRAMES } else { ix.offsets.len() as i64 },
            store,
            held: ix.still,
            partial: ix.piece.is_some(),
            ident: ix.ident.clone(),
        })
    }

    /// A proxy of `parent` from its made chunks (all of one spec), in `library`.
    pub fn open_proxy(parent: &Clip, library: &Path, spec: Spec, chunks: &[Chunk]) -> Result<Clip> {
        let first = chunks.iter().find(|c| c.spec == spec).with_context(|| format!("no {spec} chunks"))?;
        let mut format = PixelFormat::from_ffmpeg(&first.pix_fmt).with_context(|| format!("pixel format {}", first.pix_fmt))?;
        // A shot with alpha: its proxies' chunks each have theirs.
        if parent.descriptor.format.has_alpha_plane() {
            format = format.with_alpha().with_context(|| format!("{} has no alpha form", first.pix_fmt))?;
        }
        // A still's proxy is its one picture, held as the still is: by the still's
        // nominal length it had 45 million places for chunks (gigabytes, and a count of
        // the made ones that took a quarter second, ten times a second), and showed
        // only its first 96 frames.
        let frames = if parent.held { 1 } else { parent.frames };
        let store: Vec<OnceLock<Chunked>> = (0..(frames + CHUNK - 1) / CHUNK).map(|_| OnceLock::new()).collect();
        let clip = Clip {
            id: 0,
            key: parent.key.clone(),
            codec: decode::PictureCodec::Dnx,
            path: library.join("proxies").join(spec.to_string()),
            descriptor: FrameDescriptor { width: first.width, height: first.height, format, color: parent.descriptor.color },
            rate: parent.rate,
            spec: Some(spec),
            proxies: RwLock::new(Vec::new()),
            choice: None,
            floor: RwLock::new(None),
            frames: parent.frames,
            store: Store::Chunks(store),
            held: parent.held,
            partial: false,
            ident: String::new(),
        };
        for c in chunks.iter().filter(|c| c.spec == spec) {
            clip.add_chunk(library, c)?;
        }
        Ok(clip)
    }

    /// Put a made chunk in this proxy's place for it. A shot with alpha needs the chunk's
    /// alpha element too: one made without stays unmade.
    fn add_chunk(&self, library: &Path, c: &Chunk) -> Result<()> {
        let Store::Chunks(slots) = &self.store else { return Ok(()) };
        let file = Src::Piece(Piece::new(library.join(&c.path))?);
        let alpha = match (&c.alpha, self.descriptor.format.has_alpha_plane()) {
            (Some(a), true) => {
                let f = Src::Piece(Piece::new(library.join(&a.path))?);
                Some(Box::new(Chunked { file: f, offsets: a.offsets.clone(), sizes: a.sizes.clone(), alpha: None, extra: Arc::new(a.extradata.clone()) }))
            }
            (None, true) => return Ok(()),
            (_, false) => None,
        };
        if let Some(slot) = slots.get((c.start / CHUNK) as usize) {
            let _ = slot.set(Chunked { file, offsets: c.offsets.clone(), sizes: c.sizes.clone(), alpha, extra: Arc::default() });
        }
        Ok(())
    }

    /// A still of `descriptor`'s shape at `rate`, its planes `data`: shown as frame 0
    /// whatever frame is asked.
    pub fn still(id: ClipId, key: &str, descriptor: FrameDescriptor, rate: Rate, data: Arc<Vec<u8>>) -> Result<Clip> {
        ensure!(data.len() as u64 == descriptor.bytes(), "a still of {}x{} {:?} is {} bytes, not {}", descriptor.width, descriptor.height, descriptor.format, descriptor.bytes(), data.len());
        Ok(Clip {
            id,
            key: key.into(),
            codec: decode::PictureCodec::Dnx,
            path: PathBuf::new(),
            descriptor,
            rate,
            spec: None,
            proxies: RwLock::new(Vec::new()),
            choice: None,
            floor: RwLock::new(None),
            frames: STILL_FRAMES,
            store: Store::Still(data),
            held: false,
            partial: false,
            ident: String::new(),
        })
    }

    /// Stills of `descriptor`'s shape at `rate`: frame `n` shows `stills[index[n]]`, the
    /// last still past the end of `index` and before 0 the first.
    pub fn stills(id: ClipId, key: &str, descriptor: FrameDescriptor, rate: Rate, stills: Vec<Arc<Vec<u8>>>, index: Vec<u16>) -> Result<Clip> {
        ensure!(!stills.is_empty() && !index.is_empty(), "stills need one at least");
        for d in &stills {
            ensure!(d.len() as u64 == descriptor.bytes(), "a still of {}x{} {:?} is {} bytes, not {}", descriptor.width, descriptor.height, descriptor.format, descriptor.bytes(), d.len());
        }
        ensure!(index.iter().all(|&i| (i as usize) < stills.len()), "an index past the stills");
        Ok(Clip {
            id,
            key: key.into(),
            codec: decode::PictureCodec::Dnx,
            path: PathBuf::new(),
            descriptor,
            rate,
            spec: None,
            proxies: RwLock::new(Vec::new()),
            choice: None,
            floor: RwLock::new(None),
            frames: STILL_FRAMES,
            store: Store::Stills { stills, index },
            held: false,
            partial: false,
            ident: String::new(),
        })
    }

    /// Pictures drawn as they are asked for, `drawn.frames` of them, of `descriptor`'s
    /// shape at `rate` (a credit roll).
    pub fn drawn(id: ClipId, key: &str, descriptor: FrameDescriptor, rate: Rate, drawn: Drawn) -> Clip {
        Clip {
            id,
            key: key.into(),
            codec: decode::PictureCodec::Dnx,
            path: PathBuf::new(),
            descriptor,
            rate,
            spec: None,
            proxies: RwLock::new(Vec::new()),
            choice: None,
            floor: RwLock::new(None),
            frames: STILL_FRAMES,
            store: Store::Drawn(Arc::new(drawn)),
            held: false,
            partial: false,
            ident: String::new(),
        }
    }

    /// A drawn clip's frame `n` identity for the render cache, without drawing it; None
    /// for any other.
    pub fn drawn_ident(&self, n: i64) -> Option<String> {
        match &self.store {
            Store::Drawn(d) => Some(format!("drawn {} {}", d.ident, n.clamp(0, d.frames - 1))),
            _ => None,
        }
    }

    /// A still's planes, or those frame `n` of stills or a drawn clip shows; None for
    /// media read from a file.
    pub fn still_data(&self, n: i64) -> Option<Arc<Vec<u8>>> {
        match &self.store {
            Store::Still(d) => Some(d.clone()),
            Store::Stills { stills, index } => {
                let k = index[n.clamp(0, index.len() as i64 - 1) as usize];
                Some(stills[k as usize].clone())
            }
            Store::Drawn(d) => Some(d.frame(n)),
            _ => None,
        }
    }

    /// Whether it is drawn, not read: a still, or stills.
    pub fn is_drawn(&self) -> bool {
        matches!(self.store, Store::Still(_) | Store::Stills { .. } | Store::Drawn(_))
    }

    /// Whether it shows one frame however long it runs: drawn, or read from a file.
    pub fn is_still(&self) -> bool {
        self.held || matches!(self.store, Store::Still(_))
    }

    /// Give an original its proxies and the choice that picks between them.
    pub fn with_proxies(self, proxies: Vec<Arc<Clip>>, choice: Arc<ProxyChoice>) -> Clip {
        *self.proxies.write().unwrap() = proxies;
        Clip { choice: Some(choice), ..self }
    }

    /// An original's proxies.
    pub fn proxies(&self) -> Vec<Arc<Clip>> {
        self.proxies.read().unwrap().clone()
    }

    /// A chunk just made of this original's media joins it: into its proxy of that kind,
    /// or a new proxy (given `id`) if it has none. Returns the new proxy, if one was made.
    pub fn attach(&self, library: &Path, chunk: &Chunk, id: impl FnOnce() -> ClipId) -> Result<Option<Arc<Clip>>> {
        if let Some(p) = self.proxies.read().unwrap().iter().find(|p| p.spec == Some(chunk.spec)) {
            p.add_chunk(library, chunk)?;
            return Ok(None);
        }
        let mut p = Clip::open_proxy(self, library, chunk.spec, std::slice::from_ref(chunk))?;
        p.id = id();
        let p = Arc::new(p);
        self.proxies.write().unwrap().push(p.clone());
        Ok(Some(p))
    }

    pub fn frames(&self) -> i64 {
        self.frames
    }

    /// The proxy this original plays from at most in auto, for the machine's budget.
    pub fn floor(&self) -> Option<Spec> {
        *self.floor.read().unwrap()
    }

    /// The file's bytes for one frame, on average (an original's; 0 for others).
    pub fn file_bytes_per_frame(&self) -> f64 {
        match &self.store {
            Store::Whole { sizes, .. } if !sizes.is_empty() => sizes.iter().map(|&s| s as f64).sum::<f64>() / sizes.len() as f64,
            _ => 0.0,
        }
    }

    pub fn set_floor(&self, spec: Option<Spec>) {
        *self.floor.write().unwrap() = spec;
    }

    /// Where frame `n` is: file, offset, size. None for a proxy frame not made yet.
    fn locate(&self, n: i64) -> Option<(Loc<'_>, u64, u32)> {
        if n < 0 || n >= self.frames {
            return None;
        }
        let n = if self.held { 0 } else { n };
        match &self.store {
            // A piece of its whole holds only some frames: the rest have no size.
            Store::Whole { file, offsets, sizes, .. } => (sizes[n as usize] != 0).then(|| (Loc::Src(file), offsets[n as usize], sizes[n as usize])),
            Store::Offline | Store::Still(_) | Store::Stills { .. } | Store::Drawn(_) | Store::Served(_) => None,
            Store::Chunks(chunks) => {
                let c = chunks.get((n / CHUNK) as usize)?.get()?;
                let k = (n % CHUNK) as usize;
                Some((Loc::Src(&c.file), *c.offsets.get(k)?, *c.sizes.get(k)?))
            }
        }
    }

    /// Where frame `n`'s alpha is, for a shot with an alpha element, and its element's
    /// codec configuration.
    fn locate_alpha(&self, n: i64) -> Option<(&Src, u64, u32, &Arc<Vec<u8>>)> {
        if n < 0 || n >= self.frames {
            return None;
        }
        let n = if self.held { 0 } else { n };
        let (a, k) = match &self.store {
            Store::Whole { alpha, .. } => (alpha.as_deref()?, n as usize),
            Store::Chunks(chunks) => (chunks.get((n / CHUNK) as usize)?.get()?.alpha.as_deref()?, (n % CHUNK) as usize),
            _ => return None,
        };
        Some((&a.file, *a.offsets.get(k)?, *a.sizes.get(k)?, &a.extra))
    }

    /// Read frame `n`'s alpha (its alpha element's compressed bytes) into `buf`; that
    /// element's codec configuration, for its decoder.
    pub fn read_alpha(&self, n: i64, buf: &mut Vec<u8>) -> std::io::Result<Arc<Vec<u8>>> {
        let (file, offset, size, extra) = self.locate_alpha(n).ok_or_else(|| std::io::Error::new(std::io::ErrorKind::NotFound, format!("clip {} has no alpha for frame {n}", self.id)))?;
        buf.resize(size as usize, 0);
        file.with(|f| f.read_exact_at(buf, offset))??;
        Ok(extra.clone())
    }

    /// Whether frame `n` can be read: always for an original or a still, once made for a
    /// proxy.
    pub fn has(&self, n: i64) -> bool {
        self.is_drawn() || (self.is_served() && n >= 0 && n < self.frames) || self.locate(n).is_some()
    }

    /// Whether every frame of this proxy is made (always true of an original).
    pub fn is_complete(&self) -> bool {
        match &self.store {
            Store::Chunks(slots) => slots.iter().all(|s| s.get().is_some()) || self.frames == 0,
            _ => true,
        }
    }

    /// How many of a proxy's chunks are made (an original: 1).
    pub fn made_chunks(&self) -> usize {
        match &self.store {
            Store::Chunks(slots) => slots.iter().filter(|s| s.get().is_some()).count(),
            _ => 1,
        }
    }

    /// Whether this is an original whose file is missing.
    pub fn is_offline(&self) -> bool {
        matches!(self.store, Store::Offline)
    }

    /// The clip to show frame `n` from, for a layer wanting `want`: the chosen proxy if
    /// it has that frame made, else this one; None if nothing has it (an offline
    /// original with no proxy of that frame).
    pub fn pick(self: &Arc<Clip>, n: i64, want: Want) -> Option<Arc<Clip>> {
        let proxies = self.proxies.read().unwrap();
        let made = |p: &&Arc<Clip>| p.has(n);
        let forced = want.parked.is_some() && self.choice.as_ref().is_some_and(|c| c.force_originals.load(Ordering::Relaxed) || c.show_originals());
        let chosen = match self.choice.as_ref().map_or(ProxyMode::Off, |c| c.mode_for(&self.path)) {
            _ if forced => None,
            ProxyMode::Off => None,
            // Forced and not made: the original shows, and the layer says its proxy isn't
            // made (not_made), for the monitor's "No Proxy".
            ProxyMode::Fixed(spec) => proxies.iter().filter(made).find(|p| p.spec == Some(spec)),
            mode @ (ProxyMode::Auto | ProxyMode::Proxies) => {
                let floor = self.floor();
                let rest = self.choice.as_ref().and_then(|c| c.rest());
                // Parked a moment, originals show, unless the budget or the mode keeps
                // this clip on proxies.
                let rested = mode == ProxyMode::Auto && floor.is_none() && matches!((want.parked, rest), (Some(p), Some(r)) if p >= r);
                let (w, h) = want.size;
                // A proxy covers the layer when it has at least its pixels on screen
                // (a hair less, for rounding).
                let covers = |p: &&Arc<Clip>| w > 0 && h > 0 && p.descriptor.width as f64 >= w as f64 * 0.98 && p.descriptor.height as f64 >= h as f64 * 0.98;
                let area = |p: &&Arc<Clip>| p.descriptor.width as u64 * p.descriptor.height as u64;
                let shuttle = want.fast && self.choice.as_ref().is_some_and(|c| c.shuttle_proxies());
                let covering = proxies.iter().filter(made).filter(covers).min_by_key(area);
                // The budget's proxy, or a smaller one that still covers the layer.
                let floored = floor.and_then(|f| proxies.iter().filter(made).find(|p| p.spec == Some(f))).map(|f| match covering {
                    Some(c) if area(&c) <= area(&f) => c,
                    _ => f,
                });
                let any = mode == ProxyMode::Proxies || shuttle;
                (!rested)
                    .then(|| floored.or(covering).or_else(|| any.then(|| proxies.iter().filter(made).max_by_key(area)).flatten()))
                    .flatten()
            }
        };
        match chosen {
            Some(p) => Some(p.clone()),
            None if self.has(n) => Some(self.clone()),
            // Offline: the biggest proxy that has the frame.
            None => proxies.iter().filter(made).max_by_key(|p| p.descriptor.width as u64 * p.descriptor.height as u64).cloned(),
        }
    }

    /// Whether a proxy of this kind can be made of this original (DNxHR has a least size).
    pub fn can_have(&self, spec: Spec) -> bool {
        self.spec.is_none() && self.frames > 1 && !self.held && !self.partial && spec.size.dims((self.descriptor.width, self.descriptor.height)).is_ok()
    }

    /// The proxy kind frame `n` should show from and doesn't, a size being forced: the
    /// original shows and the monitor says "No Proxy" (None: it shows, or isn't forced).
    pub fn not_made(&self, n: i64, parked: bool) -> Option<Spec> {
        let c = self.choice.as_ref()?;
        let ProxyMode::Fixed(spec) = c.mode_for(&self.path) else { return None };
        if parked && (c.force_originals.load(Ordering::Relaxed) || c.show_originals()) {
            return None;
        }
        let made = self.proxies.read().unwrap().iter().any(|p| p.spec == Some(spec) && p.has(n));
        (!made && self.can_have(spec) && !self.is_offline()).then_some(spec)
    }

    /// Compressed size of frame `n`.
    pub fn size(&self, n: i64) -> usize {
        self.locate(n).map_or(0, |l| l.2 as usize)
    }

    /// Read frame `n`'s compressed bytes into `buf`, replacing its contents.
    pub fn read(&self, n: i64, buf: &mut Vec<u8>) -> std::io::Result<()> {
        let (file, offset, size) = self.locate(n).ok_or_else(|| std::io::Error::new(std::io::ErrorKind::NotFound, format!("clip {} has no frame {n}", self.id)))?;
        buf.resize(size as usize, 0);
        slow_drive();
        file.with(|f| f.read_exact_at(buf, offset))?
    }

    /// Ask the kernel to start reading frame `n` into the page cache, without waiting.
    pub fn hint(&self, n: i64) {
        if let Some((file, offset, size)) = self.locate(n) {
            let _ = file.with(|f| platform::fs::advise(f, offset as u64, size as u64, platform::fs::Advice::WillNeed));
        }
    }

    /// Drop this file, and its proxies' files, from the OS page cache, so the next reads
    /// come from the drive. Used by cold-cache tests; needs no special permissions.
    pub fn evict_page_cache(&self) {
        let drop = |f: &File| platform::fs::advise(f, 0, 0, platform::fs::Advice::DontNeed);
        match &self.store {
            Store::Whole { file, alpha, .. } => {
                file.if_open(drop);
                if let Some(a) = alpha {
                    a.file.if_open(drop);
                }
            }
            Store::Offline | Store::Still(_) | Store::Stills { .. } | Store::Drawn(_) | Store::Served(_) => {}
            // A closed piece is opened to do it: what matters is that its pages go.
            Store::Chunks(chunks) => chunks.iter().filter_map(|c| c.get()).for_each(|c| {
                let _ = c.file.with(drop);
                if let Some(a) = &c.alpha {
                    let _ = a.file.with(drop);
                }
            }),
        }
        for p in self.proxies.read().unwrap().iter() {
            p.evict_page_cache();
        }
    }
}

#[cfg(test)]
mod tests {

    #[test]
    fn a_drawn_clip_draws_each_frame_when_asked_and_keeps_the_last_few() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        let drawn = Arc::new(AtomicUsize::new(0));
        let count = drawn.clone();
        let desc = FrameDescriptor { width: 2, height: 2, format: PixelFormat::Rgba8, color: ColorInfo::REC709 };
        let clip = Clip::drawn(9, "title", desc, media::time::Rate::R24, Drawn::new(100, "doc 2x2".into(), move |n| {
            count.fetch_add(1, Ordering::SeqCst);
            vec![n as u8; 16]
        }));
        assert!(clip.is_drawn() && !clip.is_still());
        assert_eq!(clip.still_data(5).unwrap()[0], 5);
        assert_eq!(clip.still_data(5).unwrap()[0], 5);
        assert_eq!(drawn.load(Ordering::SeqCst), 1, "asked again: kept, not drawn again");
        assert_eq!(clip.still_data(500).unwrap()[0], 99, "past its end: its last frame");
        assert_eq!(clip.still_data(-3).unwrap()[0], 0, "before its start: its first");
        assert_eq!(clip.drawn_ident(7).as_deref(), Some("drawn doc 2x2 7"));
        assert_eq!(drawn.load(Ordering::SeqCst), 3, "an identity needs no drawing");
    }

    use super::*;

    #[test]
    fn proxy_pieces_open_when_read_and_no_more_than_the_cap_stay_open() {
        let dir = std::env::temp_dir().join(format!("editbrain-pieces-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        // As the engine does at start: the usual soft limit (1024) is below the cap, and
        // this test holds the cap open at once.
        platform::process::raise_open_files();
        let n = OPEN_PIECES + 300;
        let pieces: Vec<Arc<Piece>> = (0..n)
            .map(|i| {
                let path = dir.join(format!("{i:07}.bin"));
                std::fs::write(&path, (i as u32).to_le_bytes()).unwrap();
                Piece::new(path).unwrap()
            })
            .collect();
        assert!(pieces.iter().all(|p| p.file.lock().unwrap().is_none()), "nothing is opened until read");
        let read = |p: &Arc<Piece>| {
            let mut b = [0u8; 4];
            let f = p.file().unwrap_or_else(|e| panic!("{}: {e} ({} open)", p.path.display(), open_pieces()));
            f.read_exact_at(&mut b, 0).unwrap();
            u32::from_le_bytes(b)
        };
        for (i, p) in pieces.iter().enumerate() {
            assert_eq!(read(p), i as u32);
        }
        assert!(open_pieces() <= OPEN_PIECES, "{} open", open_pieces());
        assert!(pieces[0].file.lock().unwrap().is_none(), "the least recently read closed first");
        assert!(pieces[n - 1].file.lock().unwrap().is_some(), "the last read is open");
        assert_eq!(read(&pieces[0]), 0, "a closed piece opens again when read");
        assert!(Piece::new(dir.join("missing.bin")).is_err(), "a missing piece is refused when added");
        drop(pieces);
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// A piece's open that does not return (storage that has stopped answering; here a
    /// pipe no one writes to yet) holds up neither the count Status takes nor another
    /// piece's read.
    #[cfg(unix)]
    #[test]
    fn a_piece_open_that_waits_holds_up_no_one_else() {
        let dir = std::env::temp_dir().join(format!("editbrain-piece-waits-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let pipe = dir.join("waits.bin");
        assert!(std::process::Command::new("mkfifo").arg(&pipe).status().unwrap().success());
        let other = dir.join("other.bin");
        std::fs::write(&other, 7u32.to_le_bytes()).unwrap();
        let (waits, other) = (Piece::new(pipe.clone()).unwrap(), Piece::new(other).unwrap());
        let w = waits.clone();
        let opening = std::thread::spawn(move || w.file().map(|_| ()));
        std::thread::sleep(Duration::from_millis(200));
        assert!(!opening.is_finished(), "the open is waiting");
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let mut b = [0u8; 4];
            other.file().unwrap().read_exact_at(&mut b, 0).unwrap();
            let _ = tx.send((open_pieces(), u32::from_le_bytes(b)));
        });
        let (open, read) = rx.recv_timeout(Duration::from_secs(5)).expect("the count and another piece's read answer while one open waits");
        assert!(open >= 1);
        assert_eq!(read, 7);
        // A writer lets the open through.
        let _writer = std::fs::OpenOptions::new().write(true).open(&pipe).unwrap();
        opening.join().unwrap().unwrap();
        assert!(waits.file.lock().unwrap().is_some());
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// An original whose open does not return (a pipe no one writes to yet, as storage
    /// that sits on an open): the clip is made at once, its first read is what waits,
    /// and another clip reads meanwhile. One whose storage says it is not there is
    /// refused, as an open refused it.
    #[cfg(unix)]
    #[test]
    fn a_clip_is_made_at_once_and_its_first_read_opens_its_file() {
        let dir = std::env::temp_dir().join(format!("editbrain-clip-later-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let ix = |name: &str| Indexed {
            id: 1,
            path: dir.join(name),
            width: 4,
            height: 4,
            pix_fmt: "yuv422p10le".into(),
            codec: decode::PictureCodec::Dnx,
            rate: (24, 1),
            color: (1, 1, 1),
            camera: Default::default(),
            offsets: vec![0, 4],
            sizes: vec![4, 4],
            alpha: None,
            still: false,
            piece: None,
            ident: String::new(),
        };
        assert!(std::process::Command::new("mkfifo").arg(dir.join("waits.mov")).status().unwrap().success());
        std::fs::write(dir.join("other.mov"), [1u8, 2, 3, 4, 5, 6, 7, 8]).unwrap();
        let t0 = std::time::Instant::now();
        let waits = Arc::new(Clip::open(&ix("waits.mov"), ColorInfo::REC709).unwrap());
        let other = Clip::open(&ix("other.mov"), ColorInfo::REC709).unwrap();
        assert!(t0.elapsed() < Duration::from_secs(2), "both made without waiting for an open ({:?})", t0.elapsed());
        let Store::Whole { file: Src::Later(l), .. } = &other.store else { panic!("an original's file is opened later") };
        assert!(l.file.get().is_none(), "nothing opened until read");
        let w = waits.clone();
        let reading = std::thread::spawn(move || w.read(0, &mut Vec::new()).map(|_| ()));
        std::thread::sleep(Duration::from_millis(200));
        assert!(!reading.is_finished(), "its first read waits for the open");
        let mut buf = Vec::new();
        other.read(1, &mut buf).unwrap();
        assert_eq!(buf, [5, 6, 7, 8], "another clip reads meanwhile");
        assert!(l.file.get().is_some(), "and its file is open from then on");
        // A writer lets the open through; the pipe has nothing to read, so the read ends.
        drop(std::fs::OpenOptions::new().write(true).open(dir.join("waits.mov")).unwrap());
        let _ = reading.join().unwrap();
        let none = Clip::open(&ix("none.mov"), ColorInfo::REC709);
        assert!(none.is_err_and(|e| format!("{e:#}").contains("no such file")), "a file its storage says is not there is refused");
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// A still's proxy is its one picture, shown at every frame the still is: it has one
    /// place for a chunk, not one for each 96 frames of a still's nominal length.
    #[test]
    fn a_stills_proxy_is_one_chunk_held() {
        let dir = std::env::temp_dir().join(format!("editbrain-still-proxy-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("chunk.mov"), [0u8; 8]).unwrap();
        let ix = Indexed {
            id: 1,
            path: dir.join("still.mov"),
            width: 4,
            height: 4,
            pix_fmt: "yuv422p10le".into(),
            codec: decode::PictureCodec::Dnx,
            rate: (24, 1),
            color: (1, 1, 1),
            camera: Default::default(),
            offsets: vec![0],
            sizes: vec![8],
            alpha: None,
            still: true,
            piece: None,
            ident: String::new(),
        };
        let parent = Clip::offline(&ix, ColorInfo::REC709).unwrap();
        assert_eq!(parent.frames(), STILL_FRAMES);
        let spec = Spec::default();
        let chunk = Chunk { media: 1, spec, start: 0, frames: 1, path: PathBuf::from("chunk.mov"), width: 2, height: 2, pix_fmt: "yuv422p10le".into(), offsets: vec![0], sizes: vec![8], bytes: 8, alpha: None };
        let p = Clip::open_proxy(&parent, &dir, spec, std::slice::from_ref(&chunk)).unwrap();
        let Store::Chunks(slots) = &p.store else { panic!("a proxy keeps chunks") };
        assert_eq!(slots.len(), 1, "one place for its one chunk");
        assert!(p.is_complete() && p.made_chunks() == 1);
        assert!(p.has(0) && p.has(5000) && p.has(STILL_FRAMES - 1), "its picture at every frame the still has");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_served_clip_gives_the_helpers_frames_through_the_decoders() {
        let helper = Arc::new(lgproto::fake::start().unwrap());
        let opened = helper.open(Path::new("fake:64x32:40"), None, None).unwrap();
        let ix = Indexed {
            id: 1,
            path: PathBuf::from("fake:64x32:40"),
            width: 64,
            height: 32,
            pix_fmt: "yuv422p".into(),
            codec: decode::PictureCodec::Dnx,
            rate: (25, 1),
            color: (1, 1, 1),
            camera: Default::default(),
            offsets: vec![0; 40],
            sizes: vec![0; 40],
            alpha: None,
            still: false,
            piece: None,
            ident: String::new(),
        };
        let clip = Clip::served(&ix, ColorInfo::REC709, helper, opened.file).unwrap();
        assert!(clip.is_served() && !clip.is_drawn() && !clip.is_offline());
        assert!(clip.has(0) && clip.has(39) && !clip.has(40) && !clip.has(-1));
        let mut dec = crate::pool::Decoders::default();
        let (mut packet, mut data) = (Vec::new(), vec![0u8; clip.descriptor.bytes() as usize]);
        for n in [0, 39, 7, 6, 20] {
            let d = dec.decode(&clip, n, 4, &mut packet, &mut data).unwrap();
            assert_eq!((d.width, d.height), (64, 32));
            assert!(data.iter().all(|&b| b == lgproto::fake::byte(n)), "frame {n}");
        }
        assert!(dec.decode(&clip, 40, 4, &mut packet, &mut data).is_err(), "past its end");
    }
}
