//! Playing a timeline sequence: turn its tracks into the transport's layers of picture
//! pieces and tracks of sound pieces. Rebuilt whole after every edit; that is a pass
//! over the items, with media opened once and kept.
//!
//! An item's media key is `<library folder>#<media id>`: the clip with that id in that
//! ingest library. Video tracks are stacked V1 at the bottom, in the sequence's order.
//! A track whose items differ in frame size or pixel format gets one compositor layer
//! per format, next to each other, so the GPU textures never change shape mid-play.

use text::tx;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, RwLock, Weak};

use anyhow::{Context, Result, anyhow, bail, ensure};
use audio::source::{AudioFile, AudioPiece, TrackSource};
use cache::clip::{Clip, ProxyChoice, live_id};
use compositor::{LayerSpec, Placement};
use ingest::catalog::Catalog;
use ingest::peaks::Peaks;
use ingest::proxy::{Chunk, Spec};
use media::blend::{Blend, Ramp, Wipe};
use media::composite::Light;
use media::correct::Grade;
use media::frame::{ColorInfo, FrameDescriptor};
use media::time::Rate;
use timeline::time::{FLICKS_PER_SAMPLE, frame_flicks};
use timeline::{Id, Item, Project, Sequence, Track, TrackKind, Value};
use timeline::format::FIT;
use timeline::transition::{self, Room};
use transport::{Layer, Piece, Timed};

use crate::compositing::ItemComposite;
use crate::correction::Correction;

/// What the engine knows of each clip id it gave out, and the originals open now, by
/// media: shared with the proxy maker, which adds proxies to open clips as it makes them.
#[derive(Default)]
pub struct Registry {
    info: RwLock<HashMap<i64, ClipInfo>>,
    open: Mutex<HashMap<String, Vec<Weak<Clip>>>>,
}

#[derive(Clone, Debug)]
pub struct ClipInfo {
    /// The media key; a proxy's is its original's.
    pub key: String,
    /// The kind of proxy, None for an original.
    pub spec: Option<Spec>,
    /// The original's file is missing.
    pub offline: bool,
}

/// The form of a media key the registry files clips under: the library by its id, so
/// a key naming it by id and one naming it by folder are the same media.
fn canonical_key(library: &Path, id: i64) -> String {
    let lib = ingest::catalog::read_id(library).unwrap_or_else(|| library.display().to_string());
    format!("{lib}#{id}")
}

impl Registry {
    pub fn info(&self, clip: i64) -> Option<ClipInfo> {
        self.info.read().unwrap().get(&clip).cloned()
    }

    fn note(&self, clip: &Clip, spec: Option<Spec>, offline: bool) {
        self.info.write().unwrap().insert(clip.id, ClipInfo { key: clip.key.clone(), spec, offline });
    }

    /// File an original just opened, with its proxies.
    pub fn register(&self, library: &Path, media: i64, clip: &Arc<Clip>) {
        let offline = clip.is_offline();
        self.note(clip, None, offline);
        for p in clip.proxies() {
            self.note(&p, p.spec, offline);
        }
        let mut open = self.open.lock().unwrap();
        let list = open.entry(canonical_key(library, media)).or_default();
        list.retain(|w| w.strong_count() > 0);
        list.push(Arc::downgrade(clip));
    }

    /// A chunk just made joins every open original of its media.
    pub fn attach(&self, library: &Path, chunk: &Chunk) {
        let clips: Vec<Arc<Clip>> = self.open.lock().unwrap().get(&canonical_key(library, chunk.media)).map(|l| l.iter().filter_map(|w| w.upgrade()).collect()).unwrap_or_default();
        for c in clips {
            match c.attach(library, chunk, live_id) {
                Ok(Some(p)) => self.note(&p, p.spec, c.is_offline()),
                Ok(None) => {}
                Err(e) => eprintln!("media {}: new {} proxy chunk at {} not attached: {e:#}", chunk.media, chunk.spec, chunk.start),
            }
        }
    }
}

/// Media opened so far, by key. Clip ids stay the same for the engine's life, so decoded
/// frames stay cached across edits and sessions; closing the project lets go of it all
/// (`forget_all`).
#[derive(Default)]
pub struct MediaCache {
    /// By the library's folder: a Path, so one folder is one key however it is spelled.
    catalogs: HashMap<PathBuf, Catalog>,
    clips: HashMap<String, Result<Arc<Clip>, String>>,
    audio: HashMap<String, Result<Arc<AudioFile>, String>>,
    next_clip: i64,
    /// Which proxy every clip shows, shared with sessions of layers.
    pub choice: Arc<ProxyChoice>,
    pub registry: Arc<Registry>,
    /// Samples of fade at each sound join of a sequence (see `TrackSource`).
    pub join_fade: i64,
    /// Each file's sound tracks' roles and names, by media key.
    channels: HashMap<String, Vec<ingest::channels::Channel>>,
    /// Each sound file opened, by its path: its media key, for its peaks.
    audio_keys: HashMap<PathBuf, String>,
    /// Waveform peaks by media key, shared with the threads that make missing ones.
    peaks: Arc<Mutex<HashMap<String, PeakState>>>,
    /// Titles drawn, by what was drawn (see `title`): the still each plays and where it
    /// goes; None for one that covers nothing.
    titles: HashMap<String, std::result::Result<Option<(Arc<Clip>, Placement)>, String>>,
    /// Adjustment layers' frames, one clip for each rate.
    adjustments: Vec<Arc<Clip>>,
    /// What each media file is when nothing is set (colour::detected), and its library.
    colours: HashMap<String, std::result::Result<(PathBuf, color::ColorSpace, ingest::camera::Camera), String>>,
    /// Whether each media's picture is full-range R'G'B' (`colour_lut`).
    full_range: HashMap<String, bool>,
    /// Sound files still being opened aside (`warm_audio`), by media key, and where each
    /// comes back.
    opening: HashMap<String, PathBuf>,
    /// Since when, and how many in all (for the log).
    opening_since: Option<(std::time::Instant, usize)>,
    opened: Option<(std::sync::mpsc::Sender<Opened>, std::sync::mpsc::Receiver<Opened>)>,
    /// While a sequence's program is made for playing: an item whose file is still being
    /// opened is left silent, not waited for (`sequence_program`).
    pub leave_opening: bool,
    /// Set while the engine itself reads the drive for something asked for (a program
    /// being made): the threads opening sound files aside start no new file meanwhile.
    pub hold_opening: Arc<std::sync::atomic::AtomicBool>,
    /// Counted up each time everything is let go of (`forget_all`): work begun on a thread
    /// before (a sound file opened aside, peaks made) that finds it changed opens nothing
    /// more and keeps nothing, so a project closed has no file of its opened again.
    pub epoch: Arc<std::sync::atomic::AtomicU64>,
}

type Opened = (String, PathBuf, Result<AudioFile, String>);

/// Sound files opened at once by `warm_audio`. Two: on shared storage a file's index
/// takes the drive as long however many are asked for at once (57 ms a file one at a
/// time, 52 with 64), and every one in flight is something the engine's own reads (a
/// picture file opened, a frame for the playhead) wait behind: with sixteen, opening a
/// reel's 184 picture files took 10 s of waiting for 0.4 s of work.
const WARM_AUDIO_THREADS: usize = 2;
/// How long opening a sequence waits for its sound files; the rest come in as they open.
pub const WARM_AUDIO_WAIT: std::time::Duration = std::time::Duration::from_millis(250);

/// The media keys of the sound sequence `id` plays: its audio tracks' items, through their
/// clips.
pub fn audio_keys(p: &timeline::Project, id: timeline::Id) -> Vec<String> {
    let Ok(seq) = p.sequence(id) else { return Vec::new() };
    let mut keys: Vec<String> = seq
        .tracks
        .iter()
        .filter(|t| t.kind == TrackKind::Audio)
        .flat_map(|t| &t.items)
        .filter_map(|i| p.resolve(&i.source).ok().flatten().map(|r| r.0))
        .collect();
    keys.sort();
    keys.dedup();
    keys
}

/// Titles kept drawn: past this many, the cache starts again.
const TITLES_KEPT: usize = 256;
/// The frames an animated Titler title is drawn for at most (its last key's): a minute at 24.
const TITLER_FRAMES: i64 = 1440;
/// A drawn title's picture is padded out to a multiple of this, so typing mostly keeps
/// its layer's shape (and textures).
const TITLE_STEP: u32 = 64;

/// A media file's waveform peaks.
#[derive(Clone)]
pub enum PeakState {
    /// Being made, in the background.
    Making,
    Ready(Arc<Peaks>),
    /// It has no sound, or they could not be made (said on stderr once).
    None,
}

/// Made one at a time, so a project of old media does not take every core.
static MAKING_PEAKS: Mutex<()> = Mutex::new(());

/// What opening a file's peaks gave, as their state; with `make`, ones that are missing
/// are made here (on the caller's thread: never the engine's own).
fn open_or_make_peaks(opened: Result<Option<Peaks>>, lib: &Path, id: i64, path: &Path, make: bool) -> PeakState {
    match opened {
        Ok(Some(p)) => PeakState::Ready(Arc::new(p)),
        Ok(None) if make => {
            let _one = MAKING_PEAKS.lock().unwrap();
            platform::thread::set_nice(19);
            match ingest::peaks::ensure(lib, id, path) {
                Ok((Some(p), _)) => PeakState::Ready(Arc::new(p)),
                Ok((None, _)) => PeakState::None,
                Err(e) => {
                    eprintln!("waveform peaks of {}: {e:#}", path.display());
                    PeakState::None
                }
            }
        }
        Ok(None) => PeakState::Making,
        Err(e) => {
            eprintln!("waveform peaks of {}: {e:#}", path.display());
            PeakState::None
        }
    }
}

/// Run `job` on one of two threads kept for opening peaks from shared storage.
fn peaks_aside(job: Box<dyn FnOnce() + Send>) {
    type Job = Box<dyn FnOnce() + Send>;
    static JOBS: std::sync::LazyLock<Mutex<std::sync::mpsc::Sender<Job>>> = std::sync::LazyLock::new(|| {
        let (tx, rx) = std::sync::mpsc::channel::<Job>();
        let rx = Arc::new(Mutex::new(rx));
        for _ in 0..2 {
            let rx = rx.clone();
            let _ = std::thread::Builder::new().name("peaks from the share".into()).spawn(move || {
                loop {
                    let job = rx.lock().unwrap().recv();
                    match job {
                        Ok(job) => job(),
                        Err(_) => break,
                    }
                }
            });
        }
        Mutex::new(tx)
    });
    let _ = JOBS.lock().unwrap().send(job);
}

/// Open media `id` of `library` with every proxy it has, giving out clip ids from
/// `next` (the original's first), and file it in `registry`.
/// Where opening picture files spent its time since last asked, in seconds: the
/// catalog's index of each, its proxies' list, the original, the proxies' pieces; and
/// how many files (for the log of a sequence slow to open).
pub static OPENING_PICTURE: [std::sync::atomic::AtomicU64; 5] = [const { std::sync::atomic::AtomicU64::new(0) }; 5];

pub fn opening_picture_took() -> ([f64; 4], u64) {
    let o = std::sync::atomic::Ordering::Relaxed;
    (std::array::from_fn(|i| OPENING_PICTURE[i].swap(0, o) as f64 / 1e9), OPENING_PICTURE[4].swap(0, o))
}

pub fn open_with_proxies(cat: &Catalog, library: &Path, id: i64, choice: &Arc<ProxyChoice>, registry: &Registry, mut next: impl FnMut() -> i64) -> Result<Arc<Clip>> {
    let o = std::sync::atomic::Ordering::Relaxed;
    let mut t = std::time::Instant::now();
    let mut lap = |i: usize| {
        OPENING_PICTURE[i].fetch_add(t.elapsed().as_nanos() as u64, o);
        t = std::time::Instant::now();
    };
    OPENING_PICTURE[4].fetch_add(1, o);
    let ix = cat.indexed(id).with_context(|| tx!("media {id} in {library}", library = library.display()))?;
    ensure!(!ix.offsets.is_empty(), tx!("media {id} in {library} is sound only: it has no picture", library = library.display()));
    lap(0);
    let chunks = cat.chunks(id).unwrap_or_default();
    lap(1);
    // A long-GOP original cut at once: its frames from the long-GOP helper while its
    // copy is made; with the helper off or failing, offline (its proxies, if any, play).
    let served = cat.served(id);
    let mut clip = match served.as_deref().map(|original| served_clip(&ix, original)) {
        Some(Ok(c)) => c,
        Some(Err(e)) => {
            eprintln!("media {id}: {e:#}");
            Clip::offline(&ix, ColorInfo::from_codes(ix.color))?
        }
        // An original gone from its drive plays from its proxies, if it has any.
        None => match Clip::open(&ix, ColorInfo::from_codes(ix.color)) {
        Err(e) if platform::fs::there_soon(&ix.path) == Some(false) && !chunks.is_empty() => {
            eprintln!("media {id}: {e:#}; playing its proxies");
            Clip::offline(&ix, ColorInfo::from_codes(ix.color))?
        }
        r => r?,
        },
    };
    lap(2);
    clip.id = next();
    clip.key = format!("{}#{id}", cat.id()?);
    let mut specs: Vec<Spec> = chunks.iter().map(|c| c.spec).collect();
    specs.sort();
    specs.dedup();
    let mut proxies = Vec::new();
    for s in specs {
        match Clip::open_proxy(&clip, library, s, &chunks) {
            Ok(mut p) => {
                p.id = next();
                proxies.push(Arc::new(p));
            }
            // A proxy that cannot be read is no reason not to play the original.
            Err(e) => eprintln!("media {id}: {s} proxy skipped: {e:#}"),
        }
    }
    lap(3);
    let clip = Arc::new(clip.with_proxies(proxies, choice.clone()));
    registry.register(library, id, &clip);
    Ok(clip)
}

/// A clip cut at once, its frames served by the long-GOP helper from `original` in the
/// pixel format its copy will have, as many as the catalog says.
fn served_clip(ix: &ingest::catalog::Indexed, original: &Path) -> Result<Clip> {
    let helper = crate::lghelper::helper(crate::lghelper::on())?;
    let f = helper.open(original, None, Some(&ix.pix_fmt))?;
    if f.frames != ix.offsets.len() as i64 || (f.width, f.height) != (ix.width, ix.height) {
        helper.close_soon(f.file);
        bail!(tx!("the long-GOP helper reads {original} as {frames} frames of {width}x{height}, and its catalog says {catalog_frames} of {catalog_width}x{catalog_height}", original = original.display(), frames = f.frames, width = f.width, height = f.height, catalog_frames = ix.offsets.len(), catalog_width = ix.width, catalog_height = ix.height));
    }
    Clip::served(ix, ColorInfo::from_codes(ix.color), helper, f.file)
}

/// A catalog start in flicks from midnight.
pub fn start_flicks(s: &ingest::catalog::Start) -> Result<i64> {
    match s {
        ingest::catalog::Start::Samples(n) => Ok(n * timeline::time::FLICKS_PER_SAMPLE),
        ingest::catalog::Start::Timecode(tc, (num, den), _) => {
            let frames = media::time::timecode_frames(tc, Rate { num: *num, den: *den }).ok_or_else(|| anyhow!(tx!("start timecode {tc:?} does not parse")))?;
            let frame = frame_flicks(*num, *den).ok_or_else(|| anyhow!(tx!("rate {num}/{den} is not a whole number of flicks")))?;
            Ok(frames * frame)
        }
    }
}

pub fn split_key(key: &str) -> Result<(&str, i64)> {
    let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("media key {key:?} is not <library>#<media id>")))?;
    Ok((lib, id.parse().map_err(|_| anyhow!(tx!("media key {key:?} has no media id after #")))?))
}

/// The folder of a key's library on this machine, and its media id.
pub fn locate_key(key: &str) -> Result<(PathBuf, i64)> {
    let (lib, id) = split_key(key)?;
    Ok((crate::libraries::dir(lib)?, id))
}

impl MediaCache {
    fn catalog(&mut self, lib: &Path) -> Result<&Catalog> {
        // An open catalog whose library has gone from its folder is stale.
        if !self.catalogs.get(lib).is_some_and(Catalog::still_here) {
            let c = Catalog::open(lib).with_context(|| tx!("library {library}", library = lib.display()))?;
            self.catalogs.insert(lib.to_path_buf(), c);
        }
        Ok(&self.catalogs[lib])
    }

    /// What media `key` was recorded as when nothing is set: its camera's log, else its
    /// tags'.
    /// Its library and camera too.
    pub fn detected_colour(&mut self, key: &str) -> Result<(PathBuf, color::ColorSpace, ingest::camera::Camera)> {
        if !self.colours.contains_key(key) {
            let r = (|| {
                let (lib, id) = locate_key(key)?;
                let (codes, camera) = self.catalog(&lib)?.colour(id)?;
                Ok::<_, anyhow::Error>((lib, crate::colour::detected(&camera, codes), camera))
            })()
            .map_err(|e| format!("{e:#}"));
            self.colours.insert(key.into(), r);
        }
        self.colours[key].clone().map_err(|e| anyhow!(e))
    }

    /// The compositor LUT an item of media `key` set to `input` plays through (0: none).
    pub fn colour_lut(&mut self, key: &str, input: &crate::colour::Input, working: crate::colour::Working) -> Result<u32> {
        let (lib, detected, _) = self.detected_colour(key)?;
        // By the original's planes, whatever plays: a proxy of an R'G'B' original holds
        // the same values, squeezed into video range and normalized back out of it.
        if !self.full_range.contains_key(key) {
            let (l, id) = locate_key(key)?;
            let full = self.catalog(&l)?.is_rgb(id).unwrap_or(false);
            self.full_range.insert(key.into(), full);
        }
        crate::colour::lut_id(&crate::colour::resolve(input, &lib, detected), working, self.full_range[key])
    }

    /// Let go of all opened of media `key` (it was ingested again): opened afresh when
    /// next wanted, under a new clip id, so no frame decoded from the old file is shown.
    pub fn forget(&mut self, key: &str) {
        self.clips.remove(key);
        self.audio.remove(key);
        self.channels.remove(key);
        self.colours.remove(key);
        self.full_range.remove(key);
        self.audio_keys.retain(|_, k| k != key);
        self.opening.remove(key);
        self.peaks.lock().unwrap().remove(key);
    }

    /// Let go of what could not be opened (a file missing, looked for since): each is
    /// tried afresh when next wanted. Whether there was any.
    pub fn forget_missing(&mut self) -> bool {
        let mut keys: Vec<String> = self.clips.iter().filter(|(_, r)| r.is_err()).map(|(k, _)| k.clone()).collect();
        keys.extend(self.audio.iter().filter(|(_, r)| r.is_err()).map(|(k, _)| k.clone()));
        for k in &keys {
            self.forget(k);
        }
        !keys.is_empty()
    }

    /// Let go of everything opened from the library part `part` (id), and its catalog at
    /// `dir`: its folder was renamed, so each is opened afresh from where it is now.
    pub fn forget_part(&mut self, part: &str, dir: &Path) {
        let mine = |k: &String| k.rsplit_once('#').is_some_and(|(l, _)| l == part);
        let keys: Vec<String> = self.clips.keys().chain(self.audio.keys()).filter(|k| mine(k)).cloned().collect();
        for k in keys {
            self.forget(&k);
        }
        self.catalogs.remove(dir);
    }

    /// Let go of everything opened, and every catalog: no project is open (CloseProject),
    /// so none is wanted until one is, and a file held open can't be moved or renamed on
    /// Windows (a library's folder, its media). Opened afresh when next wanted.
    pub fn forget_all(&mut self) {
        self.epoch.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        let keys: Vec<String> = self.clips.keys().chain(self.audio.keys()).cloned().collect();
        for k in keys {
            self.forget(&k);
        }
        self.catalogs.clear();
        self.titles.clear();
        self.adjustments.clear();
        // Files opened aside and not taken in yet go with the channel; the threads still
        // opening find it gone (and the epoch changed) and stop.
        self.opened = None;
        self.opening.clear();
        self.opening_since = None;
        self.peaks.lock().unwrap().clear();
    }

    /// Whether anything was opened from the library folder `dir`.
    pub fn has_open_from(&self, dir: &Path) -> bool {
        self.catalogs.contains_key(dir)
    }

    /// A clip id not used yet (a render's clip, opened elsewhere).
    pub fn next_id(&mut self) -> i64 {
        self.next_clip += 1;
        self.next_clip
    }

    /// Media `key` if this cache has it open already.
    pub fn open_clip(&self, key: &str) -> Option<Arc<Clip>> {
        self.clips.get(key).and_then(|r| r.as_ref().ok().cloned())
    }

    /// Something that opens media `key` on another thread, not kept here: for thumbnails,
    /// so the command loop doesn't wait for files to open. Its clips' ids are from a range
    /// of their own.
    pub fn opener(&self, key: &str) -> Box<dyn FnOnce() -> Result<Arc<Clip>> + Send> {
        static NEXT: std::sync::atomic::AtomicI64 = std::sync::atomic::AtomicI64::new(1 << 48);
        let (key, choice) = (key.to_string(), self.choice.clone());
        Box::new(move || {
            let (lib, id) = locate_key(&key)?;
            let cat = Catalog::open(&lib).with_context(|| tx!("library {library}", library = lib.display()))?;
            // Filed in a registry of its own, gone with it: in the engine's, each
            // thumbnail's clips (their ids never used again) stayed for its life.
            open_with_proxies(&cat, &lib, id, &choice, &Registry::default(), || NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed) + 1)
        })
    }

    pub fn clip(&mut self, key: &str) -> Result<Arc<Clip>> {
        if !self.clips.contains_key(key) {
            let r = (|| {
                let (lib, id) = locate_key(key)?;
                let (choice, registry) = (self.choice.clone(), self.registry.clone());
                let mut next = self.next_clip;
                let got = open_with_proxies(self.catalog(&lib)?, &lib, id, &choice, &registry, || {
                    next += 1;
                    next
                })?;
                self.next_clip = next;
                Ok::<_, anyhow::Error>(got)
            })()
            .map_err(|e| format!("{e:#}"));
            self.clips.insert(key.into(), r);
        }
        self.clips[key].clone().map_err(|e| anyhow!(e))
    }

    /// When media `key` starts, in flicks from midnight: to the sample for sound with a
    /// time reference, else by its start timecode.
    pub fn start(&mut self, key: &str) -> Result<i64> {
        let (lib, id) = locate_key(key)?;
        let s = self.catalog(&lib)?.start(id).with_context(|| tx!("media {id} in {library}", library = lib.display()))?;
        start_flicks(&s).with_context(|| tx!("{key}'s start"))
    }

    /// The waveform peaks of a sound file opened through `audio`. Peaks made at ingest
    /// are opened at once; ones missing (media from before peaks were made at ingest, or
    /// whose file changed) are made in the background, `Making` till then.
    pub fn peaks(&mut self, file: &AudioFile) -> PeakState {
        let Some(key) = self.audio_keys.get(&file.path).cloned() else { return PeakState::None };
        if let Some(s) = self.peaks.lock().unwrap().get(&key) {
            return s.clone();
        }
        let Ok((lib, id)) = locate_key(&key) else { return PeakState::None };
        let at = ingest::peaks::path(&lib, id);
        let identity = ingest::peaks::identity(&file.path, &file.tracks);
        // On shared storage they are opened aside: bringing a file's peaks to this
        // machine's copy took a tenth to six tenths of a second a file the first time,
        // on the engine's own thread, for each sound track of a reel just opened (the
        // shell, asking for the timeline's waveforms as it started, did not answer for
        // over a second). `Making` until they are in, as for ones being made.
        if shared::is_shared(&at) {
            let (peaks, path, key2) = (self.peaks.clone(), file.path.clone(), key.clone());
            let (epoch, began) = (self.epoch.clone(), self.epoch.load(std::sync::atomic::Ordering::SeqCst));
            peaks_aside(Box::new(move || {
                let still = || epoch.load(std::sync::atomic::Ordering::SeqCst) == began;
                if !still() {
                    return;
                }
                let read = shared::local(&at).unwrap_or_else(|| at.clone());
                let state = open_or_make_peaks(identity.and_then(|i| ingest::peaks::Peaks::open(&read, &i)), &lib, id, &path, true);
                let mut held = peaks.lock().unwrap();
                if still() {
                    held.insert(key2, state);
                }
            }));
            return self.peaks.lock().unwrap().entry(key).or_insert(PeakState::Making).clone();
        }
        let opened = identity.and_then(|i| ingest::peaks::Peaks::open(&at, &i));
        let state = match opened {
            Ok(None) => {
                let (peaks, path, key) = (self.peaks.clone(), file.path.clone(), key.clone());
                let (epoch, began) = (self.epoch.clone(), self.epoch.load(std::sync::atomic::Ordering::SeqCst));
                std::thread::Builder::new()
                    .name("peaks".into())
                    .spawn(move || {
                        let still = || epoch.load(std::sync::atomic::Ordering::SeqCst) == began;
                        if !still() {
                            return;
                        }
                        let made = open_or_make_peaks(Ok(None), &lib, id, &path, true);
                        let mut held = peaks.lock().unwrap();
                        if still() {
                            held.insert(key, made);
                        }
                    })
                    .expect("peaks thread");
                PeakState::Making
            }
            opened => open_or_make_peaks(opened, &lib, id, &file.path, false),
        };
        self.peaks.lock().unwrap().entry(key).or_insert(state).clone()
    }

    /// How many files' peaks are being made.
    pub fn peaks_making(&self) -> usize {
        self.peaks.lock().unwrap().values().filter(|s| matches!(s, PeakState::Making)).count()
    }

    /// Each sound track's channel role and name, as cataloged; empty if unknown.
    pub fn channels(&mut self, key: &str) -> Vec<ingest::channels::Channel> {
        if !self.channels.contains_key(key) {
            let got = locate_key(key).ok().and_then(|(lib, id)| self.catalog(&lib).ok()?.channels(id).ok()).unwrap_or_default();
            self.channels.insert(key.into(), got);
        }
        self.channels[key].clone()
    }

    /// What a bin shows of each media file, and its start (flicks from midnight), from
    /// the catalogs: no file opened, and each library found once for them all.
    pub fn summaries(&mut self, keys: &[&str]) -> HashMap<String, Result<(ingest::catalog::Summary, i64), String>> {
        let mut by_lib: HashMap<&str, Vec<(&str, i64)>> = HashMap::new();
        let mut out = HashMap::new();
        for &key in keys {
            match split_key(key) {
                Ok((lib, id)) => by_lib.entry(lib).or_default().push((key, id)),
                Err(e) => drop(out.insert(key.to_string(), Err(format!("{e:#}")))),
            }
        }
        for (lib, media) in by_lib {
            // Each file once (a clip's sound tracks share one), all of them in one read.
            let cat = crate::libraries::dir(lib).and_then(|dir| {
                let cat = self.catalog(&dir)?;
                let ids: Vec<i64> = media.iter().map(|(_, id)| *id).collect();
                Ok((cat.summaries(&ids)?, dir))
            });
            for (key, id) in media {
                if out.contains_key(key) {
                    continue;
                }
                let r = match &cat {
                    Ok((found, dir)) => match &found[&id] {
                        Ok((s, start)) => start_flicks(start).with_context(|| tx!("{key}'s start")).map(|st| (s.clone(), st)).map_err(|e| format!("{e:#}")),
                        Err(e) => Err(format!("{:#}", anyhow!(tx!("media {id} in {folder}: {e:#}", folder = dir.display())))),
                    },
                    Err(e) => Err(format!("{e:#}")),
                };
                out.insert(key.to_string(), r);
            }
        }
        out
    }

    /// Sound files' lengths (each track's samples, by media key) kept in their catalogs.
    pub fn record_samples(&mut self, measured: &std::collections::BTreeMap<String, Vec<i64>>) {
        let mut by_lib: HashMap<PathBuf, Vec<(i64, Vec<i64>)>> = HashMap::new();
        for (key, n) in measured {
            if let Ok((dir, id)) = locate_key(key) {
                by_lib.entry(dir).or_default().push((id, n.clone()));
            }
        }
        for (dir, rows) in by_lib {
            if let Err(e) = self.catalog(&dir).and_then(|c| c.set_samples(&rows)) {
                eprintln!("keeping sound lengths in {}: {e:#}", dir.display());
            }
        }
    }

    /// Title `spec` drawn for a canvas of `canvas` pixels at `rate`: a still, placed
    /// where it lands; None if it covers nothing. Drawn once and kept.
    /// An adjustment layer's frames at `rate`: one texel, the same for every one (the
    /// compositor makes its picture from what is below it).
    pub fn adjustment(&mut self, rate: Rate) -> Arc<Clip> {
        if let Some(c) = self.adjustments.iter().find(|c| c.rate == rate) {
            return c.clone();
        }
        let descriptor = FrameDescriptor { width: 1, height: 1, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
        self.next_clip += 1;
        let clip = Arc::new(Clip::still(self.next_clip, timeline::clip::ADJUST_MEDIA, descriptor, rate, Arc::new(vec![0, 0, 0, 255])).expect("a texel is a still"));
        self.adjustments.push(clip.clone());
        clip
    }

    pub fn title(&mut self, spec: &serde_json::Value, canvas: (u32, u32), rate: Rate) -> std::result::Result<Option<(Arc<Clip>, Placement)>, String> {
        let key = format!("{}x{}@{}/{}:{spec}", canvas.0, canvas.1, rate.num, rate.den);
        if let Some(r) = self.titles.get(&key) {
            return r.clone();
        }
        if self.titles.len() >= TITLES_KEPT {
            self.titles.clear();
        }
        let r = (|| {
            let t = title::Title::from_json(spec)?;
            if let Some(l) = t.leader {
                return self.leader(&t, &l, canvas, rate).map(Some);
            }
            let d = title::draw(&t, canvas)?;
            if d.width == 0 || d.height == 0 {
                return Ok(None);
            }
            let (w, h) = (d.width.next_multiple_of(TITLE_STEP), d.height.next_multiple_of(TITLE_STEP));
            let mut data = vec![0u8; (w * h * 4) as usize];
            for (row, src) in data.chunks_exact_mut((w * 4) as usize).zip(d.rgba.chunks_exact((d.width * 4) as usize)) {
                row[..src.len()].copy_from_slice(src);
            }
            let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
            self.next_clip += 1;
            let clip = Clip::still(self.next_clip, timeline::clip::TITLE_MEDIA, descriptor, rate, Arc::new(data)).map_err(|e| format!("{e:#}"))?;
            Ok(Some((Arc::new(clip), Placement::At(d.x, d.y))))
        })();
        self.titles.insert(key, r.clone());
        r
    }

    /// A Titler document (docs/titler-spec.md) as a still: drawn at the canvas's size by
    /// the titler crate (premultiplied RGBA), cropped to what it covers. Kept by the
    /// document and the size, as titles are.
    pub fn titler(&mut self, doc: &serde_json::Value, canvas: (u32, u32), rate: Rate) -> std::result::Result<Option<(Arc<Clip>, Placement)>, String> {
        // By what draws it: the document and its pictures' files as they are now (a logo
        // changed on disk draws it again).
        let parsed: std::result::Result<titler::TitleDoc, String> = serde_json::from_value(doc.clone()).map_err(|e| format!("not a title document: {e}"));
        let key = match &parsed {
            Ok(d) => format!("titler {}x{}@{}/{}:{:016x}", canvas.0, canvas.1, rate.num, rate.den, titler::doc_hash(d)),
            Err(_) => format!("titler {}x{}@{}/{}:{doc}", canvas.0, canvas.1, rate.num, rate.den),
        };
        if let Some(r) = self.titles.get(&key) {
            return r.clone();
        }
        if self.titles.len() >= TITLES_KEPT {
            self.titles.clear();
        }
        let r = (|| {
            let d = parsed?;
            if titler::scroll::has_scroll(&d) {
                return Ok(self.titler_drawn(d, canvas, rate));
            }
            if titler::keys::animated(&d) {
                return self.titler_frames(&d, canvas, rate);
            }
            let f = titler::render_cached(&d, 0, canvas.0, canvas.1);
            // What it covers: the rows and columns with any alpha.
            let (cw, ch) = (f.width as usize, f.height as usize);
            let (mut x0, mut y0, mut x1, mut y1) = (cw, ch, 0usize, 0usize);
            for y in 0..ch {
                let row = &f.rgba[y * cw * 4..(y + 1) * cw * 4];
                if let Some(first) = row.chunks_exact(4).position(|p| p[3] != 0) {
                    let last = cw - 1 - row.chunks_exact(4).rev().position(|p| p[3] != 0).unwrap_or(0);
                    x0 = x0.min(first);
                    x1 = x1.max(last + 1);
                    y0 = y0.min(y);
                    y1 = y + 1;
                }
            }
            if x1 <= x0 || y1 <= y0 {
                return Ok(None);
            }
            let (w, h) = (((x1 - x0) as u32).next_multiple_of(TITLE_STEP), ((y1 - y0) as u32).next_multiple_of(TITLE_STEP));
            let mut data = vec![0u8; (w * h * 4) as usize];
            for (k, row) in data.chunks_exact_mut((w * 4) as usize).enumerate().take(y1 - y0) {
                let src = &f.rgba[((y0 + k) * cw + x0) * 4..((y0 + k) * cw + x1) * 4];
                row[..src.len()].copy_from_slice(src);
            }
            let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
            self.next_clip += 1;
            let clip = Clip::still(self.next_clip, timeline::clip::TITLE_MEDIA, descriptor, rate, Arc::new(data)).map_err(|e| format!("{e:#}"))?;
            Ok(Some((Arc::new(clip), Placement::At(x0 as i32, y0 as i32))))
        })();
        self.titles.insert(key, r.clone());
        r
    }

    /// An animated Titler document as stills, frame by frame from its start to its last
    /// key (after which it holds), each cropped to what any of its frames covers, a frame
    /// the same as the one before kept once.
    fn titler_frames(&mut self, d: &titler::TitleDoc, canvas: (u32, u32), rate: Rate) -> std::result::Result<Option<(Arc<Clip>, Placement)>, String> {
        let n = (titler::keys::last_key(d) + 1).clamp(1, TITLER_FRAMES);
        let frames: Vec<_> = (0..n).map(|f| titler::render_cached(d, f, canvas.0, canvas.1)).collect();
        let (cw, ch) = (canvas.0 as usize, canvas.1 as usize);
        let (mut x0, mut y0, mut x1, mut y1) = (cw, ch, 0usize, 0usize);
        for f in &frames {
            for y in 0..ch {
                let row = &f.rgba[y * cw * 4..(y + 1) * cw * 4];
                if let Some(first) = row.chunks_exact(4).position(|p| p[3] != 0) {
                    let last = cw - 1 - row.chunks_exact(4).rev().position(|p| p[3] != 0).unwrap_or(0);
                    x0 = x0.min(first);
                    x1 = x1.max(last + 1);
                    y0 = y0.min(y);
                    y1 = y1.max(y + 1);
                }
            }
        }
        if x1 <= x0 || y1 <= y0 {
            return Ok(None);
        }
        let (w, h) = (((x1 - x0) as u32).next_multiple_of(TITLE_STEP), ((y1 - y0) as u32).next_multiple_of(TITLE_STEP));
        let mut stills: Vec<Arc<Vec<u8>>> = Vec::new();
        let mut index = Vec::with_capacity(n as usize);
        for f in &frames {
            let mut data = vec![0u8; (w * h * 4) as usize];
            for (k, row) in data.chunks_exact_mut((w * 4) as usize).enumerate().take(y1 - y0) {
                let src = &f.rgba[((y0 + k) * cw + x0) * 4..((y0 + k) * cw + x1) * 4];
                row[..src.len()].copy_from_slice(src);
            }
            if stills.last().is_none_or(|l| **l != data) {
                stills.push(Arc::new(data));
            }
            index.push((stills.len() - 1) as u16);
        }
        let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
        self.next_clip += 1;
        let clip = Clip::stills(self.next_clip, timeline::clip::TITLE_MEDIA, descriptor, rate, stills, index).map_err(|e| format!("{e:#}"))?;
        Ok(Some((Arc::new(clip), Placement::At(x0 as i32, y0 as i32))))
    }

    /// A particle clip as pictures drawn as they play (particles: each frame worked out
    /// from the document directly), the whole frame each time, as long as its document says
    /// ("frames", else ten minutes).
    pub fn particles(&mut self, doc: &serde_json::Value, canvas: (u32, u32), rate: Rate) -> Option<(Arc<Clip>, Placement)> {
        let (cw, ch) = canvas;
        let frames = doc.get("frames").and_then(serde_json::Value::as_i64).filter(|f| *f > 0).unwrap_or(24 * 600);
        let (w, h) = (cw.next_multiple_of(TITLE_STEP), ch.next_multiple_of(TITLE_STEP));
        let ident = {
            use std::hash::{Hash, Hasher};
            let mut hs = std::collections::hash_map::DefaultHasher::new();
            doc.to_string().hash(&mut hs);
            format!("particles {:016x} {cw}x{ch}", hs.finish())
        };
        let fps = rate.num as f64 / rate.den.max(1) as f64;
        let doc = doc.clone();
        let draw = move |n: i64| {
            let f = particles::render(&doc, n, fps, cw, ch);
            if (w, h) == (cw, ch) {
                return f.rgba;
            }
            let mut data = vec![0u8; (w * h * 4) as usize];
            for (row, src) in data.chunks_exact_mut((w * 4) as usize).zip(f.rgba.chunks_exact((cw * 4) as usize)) {
                row[..src.len()].copy_from_slice(src);
            }
            data
        };
        let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
        self.next_clip += 1;
        let clip = Clip::drawn(self.next_clip, timeline::clip::TITLE_MEDIA, descriptor, rate, cache::clip::Drawn::new(frames, ident, draw));
        Some((Arc::new(clip), Placement::At(0, 0)))
    }

    /// A title with a roll or crawl in it as pictures drawn as they play (too many frames to
    /// keep): the whole frame each time, from its start until its last roll has gone (and
    /// any keys are done), after which it holds.
    fn titler_drawn(&mut self, d: titler::TitleDoc, canvas: (u32, u32), rate: Rate) -> Option<(Arc<Clip>, Placement)> {
        let (cw, ch) = canvas;
        let rolls = titler::scroll::plans(&d, cw, ch).into_iter().map(|(_, p)| p.frames).max().unwrap_or(0);
        let frames = rolls.max(titler::keys::last_key(&d)) + 1;
        let (w, h) = (cw.next_multiple_of(TITLE_STEP), ch.next_multiple_of(TITLE_STEP));
        let ident = format!("titler {:016x} {cw}x{ch}", titler::doc_hash(&d));
        let draw = move |n: i64| {
            let f = titler::render(&d, n, cw, ch).0;
            if (w, h) == (cw, ch) {
                return f.rgba;
            }
            let mut data = vec![0u8; (w * h * 4) as usize];
            for (row, src) in data.chunks_exact_mut((w * 4) as usize).zip(f.rgba.chunks_exact((cw * 4) as usize)) {
                row[..src.len()].copy_from_slice(src);
            }
            data
        };
        let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
        self.next_clip += 1;
        let clip = Clip::drawn(self.next_clip, timeline::clip::TITLE_MEDIA, descriptor, rate, cache::clip::Drawn::new(frames, ident, draw));
        Some((Arc::new(clip), Placement::At(0, 0)))
    }

    /// A countdown leader as stills: one for each number, then black, frame by frame as
    /// `Leader::plan` has them at `rate` (whole frames a second, rounded).
    fn leader(&mut self, t: &title::Title, l: &title::Leader, canvas: (u32, u32), rate: Rate) -> std::result::Result<(Arc<Clip>, Placement), String> {
        let fps = (rate.num as f64 / rate.den as f64).round() as i64;
        let (w, h) = (canvas.0.next_multiple_of(TITLE_STEP), canvas.1.next_multiple_of(TITLE_STEP));
        let mut stills = Vec::new();
        let mut index = Vec::new();
        for (shown, frames) in l.plan(fps) {
            let d = title::generated::leader(t, canvas, shown)?;
            let mut data = vec![0u8; (w * h * 4) as usize];
            for (row, src) in data.chunks_exact_mut((w * 4) as usize).zip(d.rgba.chunks_exact((d.width * 4) as usize)) {
                row[..src.len()].copy_from_slice(src);
            }
            stills.push(Arc::new(data));
            index.extend(std::iter::repeat_n((stills.len() - 1) as u16, frames as usize));
        }
        let descriptor = FrameDescriptor { width: w, height: h, format: media::frame::PixelFormat::Rgba8, color: ColorInfo::REC709 };
        self.next_clip += 1;
        let clip = Clip::stills(self.next_clip, timeline::clip::TITLE_MEDIA, descriptor, rate, stills, index).map_err(|e| format!("{e:#}"))?;
        Ok((Arc::new(clip), Placement::At(0, 0)))
    }

    /// The sound files of `keys` not open yet, opened at once on threads of their own:
    /// opening one reads its index over the network on shared storage (26 ms a file on a
    /// NAS when this machine has read it before, 40 when not, however many are read at
    /// once), and a reel of a feature project has 400. All of them are waited for, or
    /// with `wait` only that long: the rest go on opening aside and are taken in by
    /// `take_opened`, and until then `audio` waits for one asked for and a program made
    /// with `leave_opening` plays without it.
    pub fn warm_audio(&mut self, keys: &[String], wait: Option<std::time::Duration>) {
        let mut todo: Vec<(String, PathBuf)> = Vec::new();
        for k in keys {
            if self.audio.contains_key(k) || self.opening.contains_key(k) || k.starts_with(audio::source::GENERATED) || todo.iter().any(|(t, _)| t == k) {
                continue;
            }
            let Ok((lib, id)) = locate_key(k) else { continue };
            let Ok(path) = self.catalog(&lib).and_then(|c| c.indexed(id).map(|ix| ix.path).map_err(anyhow::Error::from)) else { continue };
            todo.push((k.clone(), path));
        }
        self.open_aside(todo, keys, wait, |path| AudioFile::open(path).map_err(|e| format!("{e:#}")));
    }

    /// `todo` opened by `open` on threads of their own, and those of `keys` waited for
    /// (`warm_audio`).
    fn open_aside(&mut self, todo: Vec<(String, PathBuf)>, keys: &[String], wait: Option<std::time::Duration>, open: fn(&Path) -> Result<AudioFile, String>) {
        let t0 = std::time::Instant::now();
        if todo.len() >= 2 {
            let tx = self.opened.get_or_insert_with(std::sync::mpsc::channel).0.clone();
            for (k, path) in &todo {
                self.opening.insert(k.clone(), path.clone());
            }
            let since = self.opening_since.get_or_insert((t0, 0));
            since.1 += todo.len();
            let n = todo.len();
            let todo = Arc::new(todo);
            let next = Arc::new(std::sync::atomic::AtomicUsize::new(0));
            for _ in 0..WARM_AUDIO_THREADS.min(n) {
                let (todo, next, tx, hold) = (todo.clone(), next.clone(), tx.clone(), self.hold_opening.clone());
                let (epoch, began) = (self.epoch.clone(), self.epoch.load(std::sync::atomic::Ordering::SeqCst));
                let _ = std::thread::Builder::new().name("sound files".into()).spawn(move || {
                    loop {
                        while hold.load(std::sync::atomic::Ordering::Relaxed) {
                            std::thread::sleep(std::time::Duration::from_millis(2));
                        }
                        if epoch.load(std::sync::atomic::Ordering::SeqCst) != began {
                            break; // everything let go of since: nothing more opened
                        }
                        let i = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                        let Some((k, path)) = todo.get(i) else { break };
                        let r = open(path);
                        if tx.send((k.clone(), path.clone(), r)).is_err() {
                            break;
                        }
                    }
                });
            }
        }
        // Those asked for now, among any still opening from before.
        let mine = |m: &MediaCache| keys.iter().any(|k| m.opening.contains_key(k));
        while mine(self) {
            let left = match wait {
                Some(w) => match w.checked_sub(t0.elapsed()) {
                    Some(l) => Some(l),
                    None => break,
                },
                None => None,
            };
            if !self.take_one(left) {
                break;
            }
        }
    }

    /// One file opened aside taken in, waited for up to `wait` (None: until it comes).
    /// False if none came.
    fn take_one(&mut self, wait: Option<std::time::Duration>) -> bool {
        let Some((_, rx)) = &self.opened else { return false };
        let got = match wait {
            None => rx.recv().ok(),
            Some(w) => rx.recv_timeout(w).ok(),
        };
        let Some((k, path, r)) = got else { return false };
        // Not one let go of since (ingested again), nor one opened here meanwhile.
        if self.opening.get(&k) == Some(&path) {
            self.opening.remove(&k);
            if self.opening.is_empty()
                && let Some((t, n)) = self.opening_since.take()
                && t.elapsed().as_secs_f64() > 0.3
            {
                eprintln!("opened {n} sound files in {:.2} s (aside)", t.elapsed().as_secs_f64());
            }
            self.audio_keys.insert(path, k.clone());
            self.audio.entry(k).or_insert(r.map(Arc::new));
        }
        true
    }

    /// The files opened aside since last asked, taken in: how many, and how many are
    /// still to come.
    pub fn take_opened(&mut self) -> (usize, usize) {
        let mut n = 0;
        while !self.opening.is_empty() && self.take_one(Some(std::time::Duration::ZERO)) {
            n += 1;
        }
        (n, self.opening.len())
    }

    /// How many sound files are still being opened aside.
    pub fn opening_left(&self) -> usize {
        self.opening.len()
    }

    /// Whether `key`'s sound file is still being opened aside.
    pub fn is_opening(&self, key: &str) -> bool {
        self.opening.contains_key(key)
    }

    pub fn audio(&mut self, key: &str) -> Result<Arc<AudioFile>> {
        // Being opened aside: waited for (an export, a query; a program for playing
        // asks is_opening first and does without).
        while self.opening.contains_key(key) {
            if !self.take_one(None) {
                self.opening.remove(key);
            }
        }
        if !self.audio.contains_key(key) {
            let r = (|| {
                if key.starts_with(audio::source::GENERATED) {
                    return Ok(Arc::new(AudioFile::generated(key)?));
                }
                let (lib, id) = locate_key(key)?;
                let path = self.catalog(&lib)?.indexed(id).with_context(|| tx!("media {id} in {library}", library = lib.display()))?.path;
                self.audio_keys.insert(path.clone(), key.to_string());
                Ok::<_, anyhow::Error>(Arc::new(AudioFile::open(&path)?))
            })()
            .map_err(|e| format!("{e:#}"));
            self.audio.insert(key.into(), r);
        }
        self.audio[key].clone().map_err(|e| anyhow!(e))
    }

    /// A sound file open already, or where it is for someone else to open (on a thread
    /// of their own: opening one reads its index over the network on shared storage).
    pub fn audio_or_path(&mut self, key: &str) -> Result<std::result::Result<Arc<AudioFile>, PathBuf>> {
        if self.audio.contains_key(key) || key.starts_with(audio::source::GENERATED) {
            return self.audio(key).map(Ok);
        }
        let (lib, id) = locate_key(key)?;
        Ok(Err(self.catalog(&lib)?.indexed(id).with_context(|| tx!("media {id} in {library}", library = lib.display()))?.path))
    }
}

/// A compositor layer made from (part of) a video track.
#[derive(Clone, Debug, PartialEq)]
pub struct LayerInfo {
    pub track: Id,
    pub spec: LayerSpec,
}

/// What a sequence plays.
pub struct Built {
    pub layers: Vec<Layer>,
    pub info: Vec<LayerInfo>,
    pub tracks: Vec<TrackSource>,
    /// Per entry of `tracks` (a lane of a sequence track, see `audio_lanes`): the track's
    /// id, gain and pan, and the items in it.
    pub mix: Vec<(Id, f32, f32)>,
    /// Each lane's items, with the level each piece of theirs carries (heard at the lane's
    /// gains times it).
    pub lanes: Vec<Vec<(Id, f32)>>,
    /// The lanes that take their track's pan keyframes when the mix is made in a surround
    /// bus (lanes_split): by their place in `tracks`. Others keep the pan they have.
    pub follows: std::collections::BTreeSet<usize>,
    /// Items that cannot play, and why. They show nothing and are silent.
    pub problems: Vec<(Id, String)>,
    /// Items playing from their optical flow file, or waiting for it (flow.rs).
    pub flow: Vec<crate::flow::Use>,
    /// A sequence with buses: the levels its graph logs as it is read, for its meters.
    pub meters: Option<std::sync::Arc<audio::graph::MeterLog>>,
}

fn fit_prop(v: Option<&Value>) -> Placement {
    match v {
        Some(Value::Text(t)) if t == "fill" => Placement::Fill,
        Some(Value::Text(t)) if t == "1:1" => Placement::OneToOne,
        _ => Placement::Fit,
    }
}

fn number(v: Option<&Value>, default: f32) -> f32 {
    match v {
        Some(Value::Float(f)) => *f as f32,
        Some(Value::Int(i)) => *i as f32,
        _ => default,
    }
}

/// What an item plays: its file's key, channel, and where the item's source time 0 is
/// in the file; a problem to report if it cannot be said.
fn resolve(project: &Project, item: &Item) -> std::result::Result<(String, u32, i64), String> {
    match project.resolve_item(item) {
        Ok(Some(r)) => Ok(r),
        Ok(None) => Err("nested sequences do not play yet".into()),
        Err(e) => Err(e.to_string()),
    }
}

/// Room at the cut before item `i` of a sound track, in frames of `frame` flicks.
fn sound_room(pieces: &[Option<AudioPiece>], i: usize, frame: i64) -> Option<Room> {
    let (Some(o), Some(n)) = (&pieces[i - 1], &pieces[i]) else { return None };
    // Whole frames of samples: a part frame of handle is not counted.
    let frames = |samples: i64| (samples.max(0) * FLICKS_PER_SAMPLE).div_euclid(frame);
    let out_handle = o.file.tracks[o.track].samples as i64 - (o.source_in + o.len);
    Some(Room { out_handle: frames(out_handle), in_handle: frames(n.source_in), out_free: frames(o.len), in_free: frames(n.len) })
}

/// The dissolves on a sound track that play, as (incoming item's index, its spec,
/// frames before the cut, frames after), fitted as picture's are.
fn sound_transitions(t: &Track, pieces: &[Option<AudioPiece>], frame: i64) -> Vec<(usize, transition::Spec, i64, i64)> {
    let mut cuts = Vec::new();
    for i in 1..t.items.len() {
        let (Some(spec), Some(room)) = (transition::at_cut(t, i), sound_room(pieces, i, frame)) else { continue };
        let (before, after) = transition::fit(spec.frames, spec.align, room);
        if before + after > 0 {
            cuts.push((i, spec, before, after));
        }
    }
    let lens = sound_lens(pieces, frame);
    share_items(&mut cuts, |i| lens[i]);
    cuts
}

/// Each sound piece's length in whole frames of `frame` flicks, by item (0 for none).
fn sound_lens(pieces: &[Option<AudioPiece>], frame: i64) -> Vec<i64> {
    pieces.iter().map(|p| p.as_ref().map(|p| (p.len * FLICKS_PER_SAMPLE).div_euclid(frame)).unwrap_or(0)).collect()
}

/// The track's dissolves laid in: across each, the outgoing piece plays on into its
/// handle, fading out, and the incoming one starts early from its handle, fading in,
/// over the same samples. At an item's start or end with nothing against it, the piece
/// fades in from silence or out to it over its own samples.
fn lay_dissolves(t: &Track, frame: i64, pieces: &mut [Option<AudioPiece>]) -> Vec<(usize, transition::Spec, i64, i64)> {
    let cuts = sound_transitions(t, pieces, frame);
    let lens = sound_lens(pieces, frame);
    for (i, spec, edge, n) in edges(t, &lens, &cuts) {
        let Some(p) = &mut pieces[i] else { continue };
        let curve = match spec.curve {
            transition::Curve::EqualPower => audio::source::Curve::EqualPower,
            transition::Curve::Linear => audio::source::Curve::Linear,
        };
        let fade = Some(audio::source::Fade { len: ((n * frame).div_euclid(FLICKS_PER_SAMPLE)).min(p.len), curve });
        match edge {
            Edge::Start => p.fade_in = fade,
            Edge::End => p.fade_out = fade,
        }
    }
    for &(i, spec, before, after) in &cuts {
        let cut = t.items[i].start / frame;
        let (s0, s1) = (((cut - before) * frame).div_euclid(FLICKS_PER_SAMPLE), ((cut + after) * frame).div_euclid(FLICKS_PER_SAMPLE));
        let curve = match spec.curve {
            transition::Curve::EqualPower => audio::source::Curve::EqualPower,
            transition::Curve::Linear => audio::source::Curve::Linear,
        };
        let fade = Some(audio::source::Fade { len: s1 - s0, curve });
        if let Some(o) = &mut pieces[i - 1] {
            o.len = s1 - o.at;
            o.fade_out = fade;
        }
        if let Some(n) = &mut pieces[i] {
            let early = n.at - s0;
            n.at = s0;
            n.len += early;
            n.source_in -= early;
            n.fade_in = fade;
        }
    }
    cuts
}

/// Clips' tracks as read while building a track: a track is mostly pieces of a few
/// clips, and reading a clip's tracks from its properties costs a microsecond or so.
type ClipTracks = HashMap<Id, std::result::Result<Vec<timeline::ClipTrack>, String>>;

/// The clip track an item plays, read once per clip; None for a multicam or a file
/// played directly, which go the long way.
fn clip_track<'a>(project: &Project, item: &Item, clips: &'a mut ClipTracks) -> Option<std::result::Result<&'a timeline::ClipTrack, String>> {
    let timeline::Source::Clip { clip, track } = &item.source else { return None };
    if project.is_multicam(*clip) {
        return None;
    }
    let tracks = clips.entry(*clip).or_insert_with(|| project.clip_tracks(*clip).map_err(|e| e.to_string()));
    Some(match tracks {
        Ok(ts) => ts.iter().find(|t| t.name == *track).ok_or_else(|| format!("clip {clip} has no track {track}")),
        Err(e) => Err(e.clone()),
    })
}

/// An item as a piece of its file; None (and a problem) if it cannot play.
fn audio_piece(project: &Project, item: &Item, media: &mut MediaCache, clips: &mut ClipTracks, problems: &mut Vec<(Id, String)>) -> Option<AudioPiece> {
    let found = match clip_track(project, item, clips) {
        Some(t) => t.map(|t| (t.media.clone(), t.channel, t.offset)),
        None => resolve(project, item),
    };
    let (key, channel, offset) = match found {
        Ok(r) => r,
        Err(e) => {
            problems.push((item.id, e));
            return None;
        }
    };
    if media.leave_opening && media.is_opening(&key) {
        return None; // silent until its file is open: the program is made again then
    }
    let file = match media.audio(&key) {
        Ok(f) => f,
        Err(e) => {
            problems.push((item.id, format!("{e:#}")));
            return None;
        }
    };
    if channel as usize >= file.tracks.len() {
        problems.push((item.id, format!("{key} has {} audio tracks, not {}", file.tracks.len(), channel + 1)));
        return None;
    }
    // A speed change (docs/speed-spec.md): the sound left out unless the item says
    // varispeed or pitch kept (time stretched); a freeze is silent.
    let speed = item.speed();
    if let Some(s) = &speed
        && (s.is_freeze() || s.sound == timeline::speed::Sound::LeftOut)
    {
        return None;
    }
    let mut piece = AudioPiece::new(
        file,
        channel as usize,
        item.start / FLICKS_PER_SAMPLE,
        // To the sample its end falls in, not its length rounded down by itself: at
        // 29.97 a frame is 1,601.6 samples, and an item's start and length each rounded
        // down left a sample of silence before the item after it now and then.
        (item.start + item.dur) / FLICKS_PER_SAMPLE - item.start / FLICKS_PER_SAMPLE,
        // A fine edit's slip: the sound sits that many samples off its picture.
        (item.source_in + offset).div_euclid(FLICKS_PER_SAMPLE) + item.slip,
    );
    if let Some(s) = speed {
        piece.rate = (s.num, s.den);
        // A variable speed: followed sample by sample, as varispeed or time stretched.
        if let Some(r) = s.ramp {
            piece.map = Some(std::sync::Arc::new(RampSamples { ramp: r, from: item.source_in }));
        }
        if s.sound == timeline::speed::Sound::PitchKept {
            piece.pitch_kept = Some(audio::source::Stretching::new());
        }
    }
    Some(piece)
}

/// An item property setting the channel role it plays by hand, over its clip's
/// (FFmpeg's names: "FL", "FR", "FC", "LFE"...; "mono" for none: its own or its track's
/// pan).
pub const ROLE: &str = "editbrain.role";
/// A role meaning none, set by hand: on a clip's track or an item, it plays mono.
pub const MONO: &str = "mono";

/// The roles a layout gives sound tracks in order, repeating: "mono", "stereo" (L, R)
/// or "5.1" (L, R, C, LFE, Ls, Rs as FFmpeg's 5.1 has them).
pub fn layout_roles(layout: &str) -> Option<&'static [&'static str]> {
    match layout {
        "mono" => Some(&[MONO]),
        "stereo" => Some(&["FL", "FR"]),
        "5.1" => Some(&["FL", "FR", "FC", "LFE", "BL", "BR"]),
        _ => None,
    }
}

/// What a clip's sound channels are, said shortly for a bin's Channels column: "Stereo",
/// "5.1", "Mono", "2 mono" (none with a role), else the roles ("FL FR FC"); "" for none.
pub fn channels_label(roles: &[Option<String>]) -> String {
    let named: Vec<&str> = roles.iter().map(|r| r.as_deref().unwrap_or("-")).collect();
    match named.as_slice() {
        [] => String::new(),
        ["FL", "FR"] => "Stereo".into(),
        ["FL", "FR", "FC", "LFE", "BL" | "SL", "BR" | "SR"] => "5.1".into(),
        ["-"] => "Mono".into(),
        n if n.iter().all(|r| *r == "-") => format!("{} mono", n.len()),
        n => n.join(" "),
    }
}

/// The role a clip's track plays by: None for none (or "mono" set by hand).
pub fn track_role(t: &timeline::ClipTrack) -> Option<String> {
    named(t.role.clone())
}

/// A role as set: None for none, or "mono" set by hand.
fn named(role: Option<String>) -> Option<String> {
    role.filter(|r| r != MONO && !r.is_empty())
}

/// The role an item sets by hand, if it does: Some(None) for mono.
fn own_role(item: &Item) -> Option<Option<String>> {
    match item.props.get(ROLE) {
        Some(Value::Text(r)) => Some(named(Some(r.clone()))),
        _ => None,
    }
}

/// The role of the channel an item plays: its own, set by hand; else a clip's track
/// says it; a file played directly, its catalog.
fn item_role(project: &Project, item: &Item, media: &mut MediaCache, clips: &mut ClipTracks) -> Option<String> {
    if let Some(r) = own_role(item) {
        return r;
    }
    if let Some(Ok(t)) = clip_track(project, item, clips) {
        return named(t.role.clone());
    }
    match project.item_track(item) {
        Ok(Some(t)) => named(t.role),
        _ => {
            let (key, channel, _) = resolve(project, item).ok()?;
            named(media.channels(&key).get(channel as usize).and_then(|c| c.role.clone()))
        }
    }
}

/// The role an item plays from the project alone (its own, else its clip track's): what
/// the timeline shows. A file played directly says none here.
pub fn project_role(project: &Project, item: &Item) -> Option<String> {
    if let Some(r) = own_role(item) {
        return r;
    }
    named(project.item_track(item).ok().flatten().and_then(|t| t.role))
}

/// How roles mix down in this project: the defaults (`role_mix`) as ROLE_MIX overrides
/// them.
pub fn role_overrides(project: &Project) -> std::collections::BTreeMap<String, (f32, f32)> {
    match project.props.get(ROLE_MIX) {
        Some(Value::Map(m)) => m
            .iter()
            .filter_map(|(k, v)| match v {
                Value::Map(v) => Some((k.clone(), (number(v.get("gain"), 1.0), number(v.get("pan"), 0.0)))),
                _ => None,
            })
            .collect(),
        _ => Default::default(),
    }
}

/// An item's (gain, pan) on track `t` as the mixer plays it: panned by its own
/// `editbrain.pan`, else where its channel's role puts it (the center with no role)
/// moved by its track's pan, so a track's pan moves a left channel off its side as it
/// moves a mono piece off the center; its gain the track's times its own
/// `editbrain.gain` times its role's.
pub fn item_mix(t: &Track, item: &Item, role: Option<&str>, overrides: &std::collections::BTreeMap<String, (f32, f32)>) -> (f32, f32) {
    let (track_gain, track_pan) = (number(t.props.get("editbrain.gain"), 1.0), number(t.props.get("editbrain.pan"), 0.0));
    let by_role = role.and_then(|r| overrides.get(r).copied().or_else(|| role_mix(r)));
    let pan = match item.props.get("editbrain.pan") {
        Some(v @ (Value::Float(_) | Value::Int(_))) => number(Some(v), 0.0),
        _ => (by_role.map_or(0.0, |(_, p)| p) + track_pan).clamp(-1.0, 1.0),
    };
    (track_gain * number(item.props.get("editbrain.gain"), 1.0) * by_role.map(|(g, _)| g).unwrap_or(1.0), pan)
}

/// A clip's gain (CLIP_GAIN), times its parent's for a subclip: 1 when none is set.
pub fn clip_gain(project: &Project, mut clip: Id) -> f32 {
    let mut gain = 1.0;
    for _ in 0..8 {
        let Ok(o) = project.object(clip) else { break };
        gain *= number(o.props.get(timeline::clip::CLIP_GAIN), 1.0);
        match o.props.get(timeline::clip::SUBCLIP_OF) {
            Some(Value::Int(of)) if *of > 0 => clip = *of as Id,
            _ => break,
        }
    }
    gain
}

/// An item's clip's gain: 1 for media cut in directly.
pub fn item_clip_gain(project: &Project, item: &Item) -> f32 {
    match &item.source {
        timeline::Source::Clip { clip, .. } => clip_gain(project, *clip),
        _ => 1.0,
    }
}

/// Project property overriding how roles mix down: {"FC": {"gain": 1.0, "pan": 0.0}}.
pub const ROLE_MIX: &str = "editbrain.role_mix";
/// An item property: true turns the item off. It keeps its place and is neither seen
/// nor heard; what is on the tracks below shows and plays as if it were not there.
pub const OFF: &str = "editbrain.off";

pub fn is_off(item: &Item) -> bool {
    matches!(item.props.get(OFF), Some(Value::Bool(true)))
}

/// How a channel role folds down to stereo by default, as (gain, pan): left and right
/// channels hard to their side; centers in the middle (constant-power pan puts them
/// 3 dB down on each side); surrounds, rears, heights and wides to their side 3 dB down
/// (ITU-R BS.775); LFE left out. None for a name this does not know.
pub fn role_mix(role: &str) -> Option<(f32, f32)> {
    const DOWN: f32 = std::f32::consts::FRAC_1_SQRT_2;
    if role.starts_with("LFE") {
        return Some((0.0, 0.0));
    }
    let front = matches!(role, "FL" | "FR" | "FC" | "FLC" | "FRC" | "DL" | "DR");
    let pan = match role {
        "FLC" => -1.0,
        "FRC" => 1.0,
        r if r.ends_with('L') => -1.0,
        r if r.ends_with('R') => 1.0,
        r if r.ends_with('C') => 0.0,
        _ => return None,
    };
    Some((if front { 1.0 } else { DOWN }, pan))
}

/// A sequence's audio track as lanes for the mixer, one for each gain and pan its
/// items need, each holding only its items (in the order first met). An item is
/// panned by its own `editbrain.pan`, else its channel's role, else its track's; its
/// gain is its clip's times the track's times its own `editbrain.gain` times its
/// role's. A join between
/// items in different lanes is the same crossfade as within one: each side's fade is
/// centered on the edge and they sum to one.
/// The sound an insert on `target` takes in, over timeline samples [from, from + len),
/// as one mono signal (LearnNoise): an item's own sound as its clip has it, or a sound
/// track's lanes at their gains (what its own inserts are given). None for neither.
pub fn insert_input(project: &Project, target: Id, from: i64, len: usize, media: &mut MediaCache) -> Option<Vec<f32>> {
    let mut out = vec![0.0f32; len];
    let mut scratch = Vec::new();
    if let Ok((_, item)) = project.item(target) {
        let piece = audio_piece(project, item, media, &mut ClipTracks::new(), &mut Vec::new())?;
        piece.read_plain(from, &mut out, &mut scratch).ok()?;
        return Some(out);
    }
    let t = project.track(target).ok()?;
    let mut inner = t.clone();
    inner.props.remove(crate::inserts::AUDIO_FX);
    let mut lane = vec![0.0f32; len];
    for (src, gain, _, _) in lanes_of(project, &inner, None, media, &mut Vec::new(), true) {
        src.read(from, &mut lane, &mut scratch).ok()?;
        for (o, v) in out.iter_mut().zip(&lane) {
            *o += v * gain;
        }
    }
    Some(out)
}

pub fn audio_lanes(project: &Project, t: &Track, frame: Option<i64>, media: &mut MediaCache, problems: &mut Vec<(Id, String)>) -> Vec<(TrackSource, f32, f32, Vec<(Id, f32)>)> {
    lanes_of(project, t, frame, media, problems, true)
}

/// A sound track's lanes as its waveform draws them: as `audio_lanes`, each piece's gain
/// following its level keys (and its track's), but not its pan's, so a panned stretch
/// is drawn as loud as it is, not as one side hears it.
pub fn wave_lanes(project: &Project, t: &Track, frame: Option<i64>, media: &mut MediaCache) -> Vec<(TrackSource, f32, f32, Vec<(Id, f32)>)> {
    lanes_of(project, t, frame, media, &mut Vec::new(), false)
}

fn lanes_of(project: &Project, t: &Track, frame: Option<i64>, media: &mut MediaCache, problems: &mut Vec<(Id, String)>, panned: bool) -> Vec<(TrackSource, f32, f32, Vec<(Id, f32)>)> {
    // Inserts on the track (docs/compositing-audio-spec.md): its lanes, without its own
    // gain and level keys, mixed into its layout and through them; its gain and level
    // keys after, as its fader.
    if panned && crate::inserts::of(&t.props).iter().any(|i| i.on) {
        let mut inner = t.clone();
        inner.props.remove("editbrain.gain");
        inner.props.remove(crate::inserts::AUDIO_FX);
        let level = timeline::keys::of(&t.props).get("level").cloned();
        if let Some(Value::Map(m)) = inner.props.get_mut(timeline::keys::KEYS) {
            m.remove("level");
        }
        let lanes = lanes_of(project, &inner, frame, media, problems, true);
        let layout = audio::graph::Layout::Stereo;
        let time: std::sync::Arc<dyn Fn(i64) -> i64 + Send + Sync> = std::sync::Arc::new(|n| n * FLICKS_PER_SAMPLE);
        if let Some(chain) = crate::inserts::chain(t.id, &t.props, layout.channels(), time, problems) {
            let items: Vec<(Id, f32)> = lanes.iter().flat_map(|l| l.3.clone()).collect();
            let post: Option<audio::source::GainAt> = level.map(|c| std::sync::Arc::new(move |n: i64| c.value_at(n * FLICKS_PER_SAMPLE).map_or(1.0, |v| db_gain(v[0]))) as audio::source::GainAt);
            let placed = lanes.into_iter().map(|(src, gain, pan, _)| (src, layout.place(pan, None).map(|g| g * gain))).collect();
            let m = std::sync::Arc::new(audio::graph::Mixdown::new(placed, layout, chain, post));
            let gain = if timeline::keys::of(&t.props).contains_key("level") { 1.0 } else { number(t.props.get("editbrain.gain"), 1.0) };
            // Each channel a lane of its own, hard to its side, at the track's fader.
            return (0..layout.channels())
                .map(|ch| (TrackSource { pieces: Vec::new(), fade: media.join_fade, mix: Some((m.clone(), ch)), graph: None }, gain, if ch == 0 { -1.0 } else { 1.0 }, items.clone()))
                .collect();
        }
    }
    let (track_gain, track_pan) = (number(t.props.get("editbrain.gain"), 1.0), number(t.props.get("editbrain.pan"), 0.0));
    let overrides = role_overrides(project);
    let mut clips = ClipTracks::new();
    let mut placed: Vec<(AudioPiece, f32, f32, Id)> = Vec::new();
    let mut pieces: Vec<Option<AudioPiece>> =
        t.items.iter().map(|item| if is_off(item) { None } else { audio_piece(project, item, media, &mut clips, problems) }).collect();
    if let Some(frame) = frame {
        lay_dissolves(t, frame, &mut pieces);
    }
    for (item, piece) in t.items.iter().zip(pieces) {
        let Some(mut piece) = piece else { continue };
        // Its clip's inserts, in its clip's time (as its level keys are).
        if panned {
            let (start, source_in, speed) = (item.start, item.source_in, item.speed());
            let time: std::sync::Arc<dyn Fn(i64) -> i64 + Send + Sync> = std::sync::Arc::new(move |n: i64| {
                let u = n * FLICKS_PER_SAMPLE - start;
                source_in + speed.as_ref().map_or(u, |s| s.offset(source_in, u))
            });
            piece.fx = crate::inserts::chain(item.id, &item.props, 1, time, problems).map(std::sync::Arc::new);
        }
        let role = item_role(project, item, media, &mut clips);
        for (piece, gain, pan) in keyed_sound(t, item, piece, role.as_deref(), &overrides, item_clip_gain(project, item), panned) {
            placed.push((piece, gain, pan, item.id));
        }
    }
    let mut lanes = into_lanes(placed, panned, media.join_fade);
    if lanes.is_empty() {
        // An empty track keeps a place in the mix, at its own setting.
        lanes.push((TrackSource { fade: media.join_fade, ..TrackSource::default() }, track_gain, track_pan, Vec::new()));
    }
    lanes
}

/// A track's lanes for a surround bus when its pan has keyframes: as `audio_lanes`, but
/// the track's pan and its pan keys are left out of the sound (the bus places each lane
/// by them, buses::moving_place), and the lanes of the pieces that take their pan from
/// the track (no pan or channel role of their own) are apart from the rest and marked.
fn lanes_split(project: &Project, t: &Track, frame: i64, media: &mut MediaCache, problems: &mut Vec<(Id, String)>) -> Vec<(TrackSource, f32, f32, Vec<(Id, f32)>, bool)> {
    let track_pan = number(t.props.get("editbrain.pan"), 0.0);
    let mut inner = t.clone();
    if let Some(Value::Map(m)) = inner.props.get_mut(timeline::keys::KEYS) {
        m.remove("pan");
    }
    let overrides = role_overrides(project);
    let mut clips = ClipTracks::new();
    let (mut led, mut own): (Vec<(AudioPiece, f32, f32, Id)>, Vec<(AudioPiece, f32, f32, Id)>) = (Vec::new(), Vec::new());
    let mut pieces: Vec<Option<AudioPiece>> =
        t.items.iter().map(|item| if is_off(item) { None } else { audio_piece(project, item, media, &mut clips, problems) }).collect();
    lay_dissolves(t, frame, &mut pieces);
    for (item, piece) in t.items.iter().zip(pieces) {
        let Some(mut piece) = piece else { continue };
        let (start, source_in, speed) = (item.start, item.source_in, item.speed());
        let time: std::sync::Arc<dyn Fn(i64) -> i64 + Send + Sync> = std::sync::Arc::new(move |n: i64| {
            let u = n * FLICKS_PER_SAMPLE - start;
            source_in + speed.as_ref().map_or(u, |s| s.offset(source_in, u))
        });
        piece.fx = crate::inserts::chain(item.id, &item.props, 1, time, problems).map(std::sync::Arc::new);
        let role = item_role(project, item, media, &mut clips);
        let by_role = role.as_deref().and_then(|r| overrides.get(r).copied().or_else(|| role_mix(r)));
        let own_pan = matches!(item.props.get("editbrain.pan"), Some(Value::Float(_) | Value::Int(_)));
        let follows = !own_pan && by_role.is_none() && !timeline::keys::of(&item.props).contains_key("pan");
        for (piece, gain, pan) in keyed_sound(&inner, item, piece, role.as_deref(), &overrides, item_clip_gain(project, item), true) {
            if follows { &mut led } else { &mut own }.push((piece, gain, pan, item.id));
        }
    }
    let mut lanes: Vec<(TrackSource, f32, f32, Vec<(Id, f32)>, bool)> = Vec::new();
    lanes.extend(into_lanes(led, true, media.join_fade).into_iter().map(|(a, b, c, d)| (a, b, c, d, true)));
    lanes.extend(into_lanes(own, true, media.join_fade).into_iter().map(|(a, b, c, d)| (a, b, c, d, false)));
    if lanes.is_empty() {
        lanes.push((TrackSource { fade: media.join_fade, ..TrackSource::default() }, number(t.props.get("editbrain.gain"), 1.0), track_pan, Vec::new(), true));
    }
    lanes
}

/// An item's sound piece in the mix, as (piece, lane gain, lane pan): as it is, at its
/// gain and pan, without keyframes. With the item's "level" keys (dB, in its clip's time)
/// its gain follows them sample by sample, in place of its own gain; with its track's
/// "level" keys (dB, in the sequence's time: the track's mix, connected across its cuts)
/// the track's gain follows those, in place of the track's own, on top of the item's.
/// Its pan follows its own "pan" keys, else, where it takes its pan from its track (no
/// pan or channel role of its own), the track's "pan" keys; a moving pan plays the piece
/// as two, one hard left and one hard right, each at its side's share of the pan law
/// there. Timeline sample n is clip time `source_in + (n * FLICKS_PER_SAMPLE - start)`,
/// and sequence time `n * FLICKS_PER_SAMPLE`.
fn keyed_sound(t: &Track, item: &Item, piece: AudioPiece, role: Option<&str>, overrides: &std::collections::BTreeMap<String, (f32, f32)>, clip_gain: f32, panned: bool) -> Vec<(AudioPiece, f32, f32)> {
    let (gain, pan) = item_mix(t, item, role, overrides);
    let keys = timeline::keys::of(&item.props);
    let track_keys = timeline::keys::of(&t.props);
    let (level, pan_keys) = (keys.get("level").cloned(), keys.get("pan").cloned());
    let (track_level, track_pan) = (track_keys.get("level").cloned(), track_keys.get("pan").cloned());
    // Where its pan comes from, as item_mix has it: its own, else its role's moved by its
    // track's. A track's pan keys move only the pieces with no role.
    let by_role = role.and_then(|r| overrides.get(r).copied().or_else(|| role_mix(r)));
    let own_pan = matches!(item.props.get("editbrain.pan"), Some(Value::Float(_) | Value::Int(_)));
    let pan_keys = pan_keys.or(if own_pan || by_role.is_some() { None } else { track_pan }).filter(|_| panned);
    if level.is_none() && pan_keys.is_none() && track_level.is_none() {
        return vec![(piece, gain * clip_gain, pan)];
    }
    // The lane's gain: the role's and the clip's, the item's own unless its level has
    // keys, the track's own unless the track's level has keys.
    let item_gain = if level.is_some() { 1.0 } else { number(item.props.get("editbrain.gain"), 1.0) };
    let track_gain = if track_level.is_some() { 1.0 } else { number(t.props.get("editbrain.gain"), 1.0) };
    let base = track_gain * item_gain * by_role.map(|(g, _)| g).unwrap_or(1.0) * clip_gain;
    let (start, source_in, speed) = (item.start, item.source_in, item.speed());
    // The item's own keys are in its clip's time: at a speed change, where its sound is.
    let clip_time = std::sync::Arc::new(move |n: i64| {
        let u = n * FLICKS_PER_SAMPLE - start;
        source_in + speed.as_ref().map_or(u, |s| s.offset(source_in, u))
    });
    let clip_time_pan = clip_time.clone();
    let level_at = move |n: i64| -> f32 {
        let own = level.as_ref().and_then(|c| c.value_at(clip_time(n))).map_or(1.0, |v| db_gain(v[0]));
        let mix = track_level.as_ref().and_then(|c| c.value_at(n * FLICKS_PER_SAMPLE)).map_or(1.0, |v| db_gain(v[0]));
        own * mix
    };
    let Some(pan_keys) = pan_keys else {
        return vec![(AudioPiece { gain: Some(std::sync::Arc::new(level_at)), ..piece }, base, pan)];
    };
    // The item's own pan keys are in its clip's time, the track's in the sequence's.
    let item_time = keys.contains_key("pan");
    let level_at = std::sync::Arc::new(level_at);
    let side = |right: bool| -> audio::source::GainAt {
        let (level_at, pan_keys, clip_time) = (level_at.clone(), pan_keys.clone(), clip_time_pan.clone());
        std::sync::Arc::new(move |n: i64| {
            let at = if item_time { clip_time(n) } else { n * FLICKS_PER_SAMPLE };
            let p = pan_keys.value_at(at).map_or(0.0, |v| v[0]) as f32;
            let (l, r) = audio::engine::pan_gains(1.0, p);
            level_at(n) * if right { r } else { l }
        })
    };
    vec![(AudioPiece { gain: Some(side(false)), ..piece.clone() }, base, -1.0), (AudioPiece { gain: Some(side(true)), ..piece }, base, 1.0)]
}

/// A track's pieces (each with its gain and pan, and its item) into the mixer's lanes.
fn into_lanes(mut placed: Vec<(AudioPiece, f32, f32, Id)>, panned: bool, fade: i64) -> Vec<(TrackSource, f32, f32, Vec<(Id, f32)>)> {
    let mut lanes: Vec<(TrackSource, f32, f32, Vec<(Id, f32)>)> = Vec::new();
    // To play, each piece's gain is its own (a fixed level on it), so a track's lanes are
    // one per pan; past two pans, a piece off the track's most used pan plays as two, hard
    // left and hard right, each at its side's share of the pan law: what one lane at its
    // pan would give. A track is so at most three lanes, however many levels and pans
    // its items have. The waveform (not panned) keeps a lane per gain, as it draws them.
    if panned {
        for (piece, gain, _, _) in placed.iter_mut() {
            piece.level *= *gain;
            *gain = 1.0;
        }
        let mut pans: Vec<(f32, usize)> = Vec::new();
        for (_, _, pan, _) in &placed {
            match pans.iter_mut().find(|(p, _)| p == pan) {
                Some((_, n)) => *n += 1,
                None => pans.push((*pan, 1)),
            }
        }
        if pans.len() > 2 {
            let most = pans.iter().max_by_key(|(_, n)| *n).map(|(p, _)| *p).unwrap_or(0.0);
            placed = placed
                .into_iter()
                .flat_map(|(piece, gain, pan, id)| {
                    // A piece with state of its own (a pitch-kept stretch, inserts) isn't
                    // read twice: it keeps a lane at its pan.
                    if pan == most || pan.abs() == 1.0 || piece.pitch_kept.is_some() || piece.fx.is_some() {
                        return vec![(piece, gain, pan, id)];
                    }
                    let (l, r) = audio::engine::pan_gains(1.0, pan);
                    vec![(AudioPiece { level: piece.level * l, ..piece.clone() }, gain, -1.0, id), (AudioPiece { level: piece.level * r, ..piece }, gain, 1.0, id)]
                })
                .collect();
        }
    }
    for (piece, gain, pan, id) in placed {
        let level = piece.level;
        match lanes.iter_mut().find(|l| l.1 == gain && l.2 == pan) {
            Some(l) => {
                l.0.pieces.push(piece);
                // An item once a lane, at its loudest piece there (pieces of one item
                // in a lane are its stretches, not heard at once).
                match l.3.iter_mut().find(|(i, _)| *i == id) {
                    Some((_, lv)) => *lv = lv.max(level),
                    None => l.3.push((id, level)),
                }
            }
            None => lanes.push((TrackSource { pieces: vec![piece], fade, mix: None, graph: None }, gain, pan, vec![(id, level)])),
        }
    }
    lanes
}

/// A level in dB as a gain: silent at -96 dB and below, at most +24 dB.
pub fn db_gain(db: f64) -> f32 {
    if db <= -96.0 { 0.0 } else { 10f64.powf(db.min(24.0) / 20.0) as f32 }
}

/// Where a piece goes on the canvas, the color LUT it goes through (0: none), and its
/// corrections (its item's, then its track's).
#[derive(Clone, Copy, Debug, PartialEq)]
struct Place {
    fit: Placement,
    lut: u32,
    grades: [Grade; 2],
    /// Each correction's ranges, secondaries and solo, and its curves' number.
    finer: [media::curves::Finer; 2],
    curves: [u32; 2],
    /// Its item's OpenFX effects (ofx_glue's number for them; 0 none).
    after: u32,
    transform: media::composite::Transform,
    comp: media::composite::Compositing,
    frame: media::composite::Frame,
    effects: media::effects::Effects,
    mask: media::matte::MatteStack,
    linear: Light,
    /// An adjustment layer: what is below it, not a picture of its own.
    adjust: bool,
    /// The track its matte is from (0 none) and how it is read.
    matte_from: (Id, media::effects::MatteMode),
    /// Its alpha element's picture is premultiplied (its clip's setting).
    premultiplied: bool,
    /// Its correction kept to a window: the matte source, the grade outside it.
    isolate: Option<(u32, Grade)>,
}

/// The grades of an item's and its track's corrections, their look LUTs found in
/// `libraries` (none: a title). A look that cannot be used is said in `problems`.
fn grades(item: &Item, track: &Correction, libraries: &[PathBuf], aces: bool, problems: &mut Vec<(Id, String)>) -> [Grade; 2] {
    [Correction::of(&item.props), track.clone()].map(|c| {
        let (g, problem) = c.resolve(libraries, aces);
        if let Some(p) = problem {
            problems.push((item.id, p));
        }
        g
    })
}

/// What an item's and its track's corrections have past their basic controls: their
/// ranges, secondaries and solo, and their curves by number.
fn fine(item: &Item, track: (Id, &Correction)) -> ([media::curves::Finer; 2], [u32; 2]) {
    let own = Correction::of(&item.props);
    ([own.finer(item.id), track.1.finer(track.0)], [own.curves_id(item.id), track.1.curves_id(track.0)])
}

/// Each item's piece on a video track, by its place on the track (None: off, or not
/// playable, with the problem said in `problems`), and where it is placed.
fn video_pieces(project: &Project, t: &Track, seq: &Sequence, canvas: (u32, u32), clips: &mut ClipTracks, media: &mut MediaCache, problems: &mut Vec<(Id, String)>) -> Vec<Option<(Piece, Place)>> {
    let rate = Rate { num: seq.rate.0, den: seq.rate.1 };
    let frame = seq.frame();
    // Fit by the item, else its track, else the sequence's own default.
    let track_fit = t.props.get(FIT).or(seq.props.get(FIT));
    let track_correction = Correction::of(&t.props);
    // An ACES project blends as light, always. Else it is the sequence's setting, worked
    // out on Rec. 709's curve: an HDR sequence blends on its encoded values.
    let working = crate::colour::working(project, seq);
    let linear = if working.aces {
        Light::Aces
    } else if crate::compositing::linear(&seq.props) && !working.is_hdr() {
        Light::Display
    } else {
        Light::Encoded
    };
    // Each item's piece, by its place on the track (None: off, or not playable).
    let mut pieces: Vec<Option<(Piece, Place)>> = Vec::with_capacity(t.items.len());
    for item in &t.items {
        if is_off(item) {
            pieces.push(None);
            continue;
        }
        let found = match clip_track(project, item, clips) {
            Some(t) => t.map(|t| (t.media.clone(), t.channel, t.offset)),
            None => resolve(project, item),
        };
        let (key, _, offset) = match found {
            Ok(r) => r,
            Err(e) => {
                problems.push((item.id, e));
                pieces.push(None);
                continue;
            }
        };
        if key == timeline::clip::ADJUST_MEDIA {
            // An adjustment layer has no media: its look is the project's own.
            let has_look = Correction::of(&item.props).look.is_some() || track_correction.look.is_some();
            let libraries = if has_look { crate::colour::project_libraries() } else { Vec::new() };
            let grades = grades(item, &track_correction, &libraries, working.aces, problems);
            let ic = ItemComposite::of(&item.props);
            let clip = media.adjustment(rate);
            let piece = Piece { at: item.start / frame, len: item.dur / frame, source_in: cache::clip::STILL_FRAMES / 2, clip, timed: None, ramp: None, keyed: keyed_at(&ic, item, frame, t, canvas, (canvas.0 as f32 / 2.0, canvas.1 as f32 / 2.0), None, None) };
            pieces.push(Some((piece, Place { fit: Placement::OneToOne, lut: 0, grades, finer: fine(item, (t.id, &track_correction)).0, curves: fine(item, (t.id, &track_correction)).1, after: crate::ofx_glue::of(&item.props), transform: ic.transform, comp: ic.comp, frame: ic.frame, effects: ic.effects, mask: ic.matte_stack(), linear, adjust: true, matte_from: (ic.matte_track, ic.matte), premultiplied: false, isolate: Correction::of(&item.props).isolate() })));
            continue;
        }
        if key == timeline::clip::TITLE_MEDIA {
            let grades = grades(item, &track_correction, &[], working.aces, problems);
            // What is drawn is sRGB: an HDR sequence takes it as it takes any ordinary picture.
            let drawn_lut = crate::colour::lut_id(&crate::colour::Resolved::Space(color::ColorSpace::Srgb), crate::colour::working(project, seq), false).unwrap_or(0);
            // A Titler document (on the title clip, never copied: one edit, every use)
            // drawn premultiplied; else the clip's (or the item's own) title spec.
            let doc = titler_doc(project, item);
            let parts = particles_doc(project, item);
            let premultiplied = doc.is_some() || parts.is_some();
            // Glowing particles add to the picture (the Add blend), unless the item has a
            // blend of its own.
            let glow = parts.as_ref().is_some_and(|p| p.get("blend").and_then(serde_json::Value::as_str) != Some("over"));
            let drawn = match (&parts, &doc) {
                (Some(p), _) => Ok(media.particles(p, canvas, rate)),
                (None, Some(d)) => media.titler(d, canvas, rate),
                (None, None) => media.title(&title_spec(project, item), canvas, rate),
            };
            let piece = match drawn {
                // A still from the middle of its frames, so it has handles either side;
                // stills (a leader) from the item's own place in its clip.
                Ok(still) => still.map(|(clip, at)| {
                    let source_in = if clip.is_still() { cache::clip::STILL_FRAMES / 2 } else { item.source_in / frame };
                    let mut ic = ItemComposite::of(&item.props);
                    if glow && ic.comp.blend == media::composite::BlendMode::Normal {
                        ic.comp.blend = media::composite::BlendMode::Add;
                    }
                    let centre = centre_of(at.rect((clip.descriptor.width, clip.descriptor.height), canvas));
                    (Piece { at: item.start / frame, len: item.dur / frame, source_in, clip, timed: None, ramp: None, keyed: keyed_at(&ic, item, frame, t, canvas, centre, None, None) }, Place { fit: at, lut: drawn_lut, grades, finer: fine(item, (t.id, &track_correction)).0, curves: fine(item, (t.id, &track_correction)).1, after: crate::ofx_glue::of(&item.props), transform: ic.transform, comp: ic.comp, frame: ic.frame, effects: ic.effects, mask: ic.matte_stack(), linear, adjust: false, matte_from: (ic.matte_track, ic.matte), premultiplied, isolate: Correction::of(&item.props).isolate() })
                }),
                Err(e) => {
                    problems.push((item.id, e));
                    None
                }
            };
            pieces.push(piece);
            continue;
        }
        let key = &key;
        let clip = match media.clip(key) {
            Ok(c) => c,
            Err(e) => {
                problems.push((item.id, format!("{e:#}")));
                pieces.push(None);
                continue;
            }
        };
        // Another rate plays at its own speed: its frames are chosen by time. A still
        // shows its one frame at any rate.
        // A multicam piece of a camera whose clock runs fast or slow (its sync map rate):
        // its frames chosen by the event clock's time, so its picture keeps with the
        // reference sound the whole length of the piece, not only at its cut.
        let drift = drift_rate(project, item);
        // A speed change (docs/speed-spec.md): its frames chosen by time too, the clip's
        // time going by at the item's rate.
        let sp = item.speed();
        let speed = sp.as_ref().map_or((1, 1), |s| (s.num, s.den));
        // A variable speed (step 6): the clip's time from its keyframes, by the clip's
        // own time (`offset` is where the clip's track starts in its media).
        let ramp: Option<std::sync::Arc<dyn transport::pacer::ClipTime>> =
            sp.and_then(|s| s.ramp).map(|r| std::sync::Arc::new(ItemRamp { ramp: r, shift: offset }) as std::sync::Arc<dyn transport::pacer::ClipTime>);
        let timed = if let (Some(r), false) = (drift, clip.is_still()) {
            match frame_flicks(clip.rate.num, clip.rate.den) {
                Some(clip_frame) => Some(Timed { start: item.source_in + offset, frame: (frame as f64 / r).round() as i64, clip_frame, rate: speed, ramp: ramp.clone() }),
                None => None,
            }
        } else if clip.is_still() || (clip.rate.reduced() == rate.reduced() && speed == (1, 1) && ramp.is_none()) {
            None
        } else {
            match frame_flicks(clip.rate.num, clip.rate.den) {
                Some(clip_frame) => Some(Timed { start: item.source_in + offset, frame, clip_frame, rate: speed, ramp: ramp.clone() }),
                None => {
                    problems.push((item.id, format!("{key} is {}/{} fps, not a whole number of flicks a frame", clip.rate.num, clip.rate.den)));
                    pieces.push(None);
                    continue;
                }
            }
        };
        let fit = fit_prop(item.props.get(FIT).or(track_fit));
        // A LUT that cannot be read leaves the picture as decoded, the problem said.
        let lut = media.colour_lut(key, &crate::colour::of_item(project, item), crate::colour::working(project, seq)).unwrap_or_else(|e| {
            problems.push((item.id, format!("{e:#}")));
            0
        });
        // A still from the middle of its frames, as a drawn one, so it has handles either side.
        let source_in = if clip.is_still() { cache::clip::STILL_FRAMES / 2 } else { (item.source_in + offset).div_euclid(frame) };
        let mut piece = Piece { at: item.start / frame, len: item.dur / frame, source_in, clip: clip.clone(), timed, ramp: None, keyed: None };
        let library = media.detected_colour(key).ok().map(|(lib, ..)| lib);
        let grades = grades(item, &track_correction, library.as_slice(), working.aces, problems);
        let mut ic = ItemComposite::of(&item.props);
        // Its difference keys' clean plates.
        if ic.stack.sources().any(|s| s.kind == media::matte::SourceKind::Key && s.key.keyer == media::key::Keyer::Difference) {
            let root = item_media_key(project, item).and_then(|k| crate::automask::root_of_key(&k));
            crate::controller::key_glue::plates_for(&mut ic.stack, &crate::automask::of(&item.props), root.as_deref());
        }
        // A shot with an alpha element: read as its clip says, with the item's own mode.
        let mut premultiplied = false;
        if clip.descriptor.format.has_alpha_plane() {
            let read = crate::alpha::of_item(project, item);
            premultiplied = read.0 == crate::alpha::Read::Premultiplied;
            ic.comp.alpha = crate::alpha::mode(read, ic.comp.alpha);
        }
        let rect = fit.rect((clip.descriptor.width, clip.descriptor.height), canvas);
        let follow = frame_flicks(clip.rate.num, clip.rate.den).and_then(|cf| follow_at(project, item, &ic, offset, cf, [rect[2], rect[3]]));
        // Its clip's own Transform under its own: in what is kept for a still setting, and
        // at each frame where its keys move it.
        let under = Under::of(project, item, rect, (clip.descriptor.width, clip.descriptor.height));
        piece.keyed = keyed_at(&ic, item, frame, t, canvas, centre_of(rect), follow, under);
        if let Some(u) = &under {
            ic.transform = u.over(ic.transform);
        }
        pieces.push(Some((piece, Place { fit, lut, grades, finer: fine(item, (t.id, &track_correction)).0, curves: fine(item, (t.id, &track_correction)).1, after: crate::ofx_glue::of(&item.props), transform: ic.transform, comp: ic.comp, frame: ic.frame, effects: ic.effects, mask: ic.matte_stack(), linear, adjust: false, matte_from: (ic.matte_track, ic.matte), premultiplied, isolate: Correction::of(&item.props).isolate() })));
    }
    pieces
}

/// An item's camera clock rate against the event clock, set where it is not a multicam
/// piece itself (the multicam grid's tiles).
pub const CLOCK_RATE: &str = "editbrain.clock_rate";

/// A multicam piece's camera clock rate against the event clock (its clip's sync map
/// rate), when it is not exactly 1; None for any other item.
fn drift_rate(project: &Project, item: &Item) -> Option<f64> {
    // The multicam grid's tiles say theirs (they play the angle's clip itself).
    if let Some(timeline::Value::Float(r)) = item.props.get(CLOCK_RATE) {
        return Some(*r);
    }
    let (clip, _, _) = project.item_angle_clip(item).ok()??;
    let r = project.sync_entry(clip).ok()??.rate;
    ((r - 1.0).abs() > 1e-9 && r > 0.0).then_some(r)
}

/// Picture item `item`'s settings at each timeline frame from its keyframes, over `ic`
/// (its own), and then its track's keys on top (a montage moving as one): None if neither
/// has keys for its picture. Frame n is at the item's clip time `source_in + (n * frame -
/// start)` (its keys are held in its clip's time) and at the sequence's time `n * frame`
/// (its track's). `centre` is where its picture is placed, before its own Transform.
fn keyed_at(ic: &ItemComposite, item: &Item, frame: timeline::Flicks, t: &Track, canvas: (u32, u32), centre: (f32, f32), follow: Option<FollowAt>, under: Option<Under>) -> Option<transport::pacer::KeyedAt> {
    let keys: timeline::keys::Keys = timeline::keys::of(&item.props).into_iter().filter(|(n, _)| n != "level" && n != "pan" && n != "speed").collect();
    let track_keys = timeline::keys::of(&t.props);
    if keys.is_empty() && track_keys.is_empty() && follow.is_none() {
        return None;
    }
    let (base, start, source_in) = (*ic, item.start, item.source_in);
    let stab_strength = crate::stabilize::Settings::of(&item.props).map_or(1.0, |s| s.strength);
    let speed = item.speed();
    Some(std::sync::Arc::new(move |n: i64| {
        let u = n * frame - start;
        let st = source_in + speed.as_ref().map_or(u, |s| s.offset(source_in, u));
        let mut own = base.keyed(&keys, st);
        if let Some(u) = &under {
            own.transform = u.over(own.transform);
        }
        if let Some(f) = &follow {
            f.apply(&mut own.stack, st);
            own.transform = f.stabilized(own.transform, st, &keys, stab_strength, centre);
        }
        let c = crate::compositing::on_track(own, &track_keys, n * frame, canvas, centre);
        media::blend::Keyed { transform: c.transform, comp: c.comp, frame: c.frame, effects: c.effects, mask: c.matte_stack() }
    }))
}

/// An item's clip's own Transform (crate::compositing: SOURCE_TRANSFORM), which goes under
/// the item's: with where the picture is placed and the clip's frame, which its position
/// is in pixels of.
#[derive(Clone, Copy)]
pub struct Under {
    pub source: media::composite::Transform,
    pub rect: [f32; 4],
    pub size: (u32, u32),
}

impl Under {
    /// Item `item`'s, its picture of `size` placed at `rect`: None if its clip has none.
    pub fn of(project: &Project, item: &Item, rect: [f32; 4], size: (u32, u32)) -> Option<Under> {
        crate::compositing::item_source(project, item).map(|source| Under { source, rect, size })
    }

    /// The item's Transform `own` with the clip's under it.
    pub fn over(&self, own: media::composite::Transform) -> media::composite::Transform {
        crate::compositing::over_source(own, &self.source, self.rect, self.size)
    }
}

/// The tracker's tracks an item's mask shapes follow, its automatic masks' and rendered
/// mattes' frames, and how its clip's time is its file's frames (their samples and mattes
/// are in those): for keyed_at.
pub struct FollowAt {
    follows: Vec<(u32, crate::matte::Follow)>,
    pictures: Vec<(u32, crate::automask::Lookup)>,
    /// Its strokes (painting): the set on each frame.
    paint: Option<crate::paint::PaintAt>,
    /// Its stabilization (crate::stabilize), worked out for the placed picture's size.
    stabilize: Option<std::sync::Arc<crate::stabilize::Correction>>,
    /// Where the clip's picture track starts in its media, and a frame of its file.
    offset: timeline::Flicks,
    clip_frame: timeline::Flicks,
    /// The placed picture's size, pixels.
    size: [f32; 2],
}

/// Frames ahead of the one shown whose automatic mask pictures are made in the background.
const AHEAD_MATTES: i64 = 10;

impl FollowAt {
    /// Transform `tr` (the item's own at clip time `t`) stabilized, when the item is
    /// (crate::stabilize): the correction before it, its strength `keys`' there else
    /// `strength`; the picture placed with its center at `centre`.
    pub fn stabilized(&self, tr: media::composite::Transform, t: timeline::Flicks, keys: &timeline::keys::Keys, strength: f64, centre: (f32, f32)) -> media::composite::Transform {
        let Some(c) = &self.stabilize else { return tr };
        let strength = keys.get(crate::stabilize::STRENGTH_KEY).and_then(|k| k.value_at(t)).map_or(strength, |v| v[0].clamp(0.0, 1.0));
        let fr = (t + self.offset) as f64 / self.clip_frame as f64;
        let rect = [centre.0 - self.size[0] / 2.0, centre.1 - self.size[1] / 2.0, self.size[0], self.size[1]];
        crate::stabilize::transformed(tr, &c.at(fr, strength), c.zoom, rect, c.size)
    }

    /// `stack` at clip time `t`: each following shape moved as its track says there.
    pub fn apply(&self, stack: &mut media::matte::MatteStack, t: timeline::Flicks) {
        let f = (t + self.offset) as f64 / self.clip_frame as f64;
        for (id, fo) in &self.follows {
            if let (Some(s), Some(m)) = (stack.get_mut(*id), fo.matrix(f)) {
                *s = crate::matte::followed(s, &m, self.size);
            }
        }
        if let Some(p) = &self.paint {
            stack.paint = p.at(t, f);
        }
        // The nearest frame's matte (a fraction of a frame under a speed change).
        let n = (f + 1e-6).floor() as i64;
        for (id, look) in &self.pictures {
            if let Some(s) = stack.get_mut(*id) {
                s.shape = look.recipe_at(n);
                // The frames either side made ahead (forward the most), so each is ready
                // when due: a refined UHD matte takes tens of ms.
                let near: Vec<u64> = (1..=AHEAD_MATTES).map(|d| n + d).chain([n - 1, n - 2]).map(|k| look.recipe_at(k)).collect();
                media::matte::images::ahead(&near);
            }
        }
    }

    /// The homography source `id` is moved by at clip time `t` (None: it follows nothing).
    pub fn matrix(&self, id: u32, t: timeline::Flicks) -> Option<[f64; 9]> {
        let f = (t + self.offset) as f64 / self.clip_frame as f64;
        self.follows.iter().find(|x| x.0 == id).and_then(|(_, fo)| fo.matrix(f))
    }
}

/// What item `item`'s mask shapes follow (None: none follows a track there is).
pub fn follow_at(project: &Project, item: &Item, ic: &ItemComposite, offset: timeline::Flicks, clip_frame: timeline::Flicks, size: [f32; 2]) -> Option<FollowAt> {
    let timeline::Source::Clip { clip, .. } = &item.source else { return None };
    let follows: Vec<(u32, crate::matte::Follow)> = ic.stack.sources().filter(|s| s.follows != 0).filter_map(|s| crate::matte::Follow::of(project, s.follows, *clip, s.follow_frame).map(|f| (s.id, f))).collect();
    // Automatic masks play only where the AI policy allows the model; frozen ones always.
    let ai = crate::automask::allowed().is_ok();
    let entries = crate::automask::of(&item.props);
    let root = if entries.is_empty() { None } else { item_media_key(project, item).and_then(|k| crate::automask::root_of_key(&k)) };
    let pictures: Vec<(u32, crate::automask::Lookup)> = match &root {
        None => Vec::new(),
        Some(root) => ic
            .stack
            .sources()
            .filter(|s| s.kind == media::matte::SourceKind::Media || (s.kind == media::matte::SourceKind::Auto && ai))
            .filter_map(|s| entries.get(&s.id).map(|e| (s.id, crate::automask::Lookup::of(root, *clip, e, s.kind == media::matte::SourceKind::Media))))
            .collect(),
    };
    let paint = crate::paint::PaintAt::of(project, item, *clip);
    let stabilize = crate::stabilize::Settings::of(&item.props).and_then(|s| crate::stabilize::correction(project, &s, [size[0] as f64, size[1] as f64]));
    (!(follows.is_empty() && pictures.is_empty() && paint.is_none() && stabilize.is_none()) && clip_frame > 0).then_some(FollowAt { follows, pictures, paint, stabilize, offset, clip_frame, size })
}

/// Item `item`'s FollowAt, its picture placed `size` pixels (None: nothing of its follows
/// a track).
pub fn item_follow(project: &Project, item: &Item, size: [f32; 2], media: &mut MediaCache) -> Option<FollowAt> {
    let ic = ItemComposite::of(&item.props);
    if !ic.stack.sources().any(|s| s.follows != 0 || s.kind.is_image()) && !crate::paint::has_paint(item) && !item.props.contains_key(crate::stabilize::PROP) {
        return None;
    }
    let mut clips = ClipTracks::new();
    let (key, offset) = match clip_track(project, item, &mut clips)? {
        Ok(t) => (t.media.clone(), t.offset),
        Err(_) => return None,
    };
    let clip = media.clip(&key).ok()?;
    follow_at(project, item, &ic, offset, frame_flicks(clip.rate.num, clip.rate.den)?, size)
}

/// The frame of the file item `item` plays at its clip time `t` (as a tracker's samples
/// and an automatic mask's clicks count them); None if it plays none.
pub fn item_file_frame(project: &Project, item: &Item, t: timeline::Flicks, media: &mut MediaCache) -> Option<i64> {
    let (key, offset) = item_file(project, item)?;
    let clip = media.clip(&key).ok()?;
    let cf = frame_flicks(clip.rate.num, clip.rate.den)?;
    Some(((t + offset) as f64 / cf as f64 + 1e-6).floor() as i64)
}

/// The media key ("<library>#<media>") of the file item `item` plays (None: it plays none).
pub fn item_media_key(project: &Project, item: &Item) -> Option<String> {
    item_file(project, item).map(|(key, _)| key)
}

/// The file `item` plays and the offset from the item's source time to the file's: a
/// clip's track, or for a multicam the track of the clip its angle plays at its in point.
pub(crate) fn item_file(project: &Project, item: &Item) -> Option<(String, i64)> {
    if let timeline::Source::Clip { clip, .. } = &item.source
        && project.is_multicam(*clip)
    {
        return project.resolve_item(item).ok().flatten().map(|(key, _, offset)| (key, offset));
    }
    let mut clips = ClipTracks::new();
    match clip_track(project, item, &mut clips)? {
        Ok(t) => Some((t.media.clone(), t.offset)),
        Err(_) => None,
    }
}

/// The picture size of the file item `item` plays (None: it plays none).
pub fn item_picture_size(project: &Project, item: &Item, media: &mut MediaCache) -> Option<(u32, u32)> {
    let (key, _) = item_file(project, item)?;
    let clip = media.clip(&key).ok()?;
    Some((clip.descriptor.width, clip.descriptor.height))
}

/// The frame rate of the file item `item` plays (None: it plays none).
pub fn item_rate(project: &Project, item: &Item, media: &mut MediaCache) -> Option<(i64, i64)> {
    let (key, _) = item_file(project, item)?;
    let clip = media.clip(&key).ok()?;
    Some((clip.rate.num as i64, clip.rate.den as i64))
}

/// The middle of a placed picture's rectangle (x, y, width, height).
fn centre_of(r: [f32; 4]) -> (f32, f32) {
    (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0)
}

/// Where picture item `item` on track `track` of `seq` is placed on a `canvas`, before
/// its Transform: x, y, width, height in canvas pixels. None if it doesn't play.
pub fn placed(project: &Project, seq: &Sequence, track: Id, item: Id, canvas: (u32, u32), media: &mut MediaCache) -> Option<[f32; 4]> {
    let t = seq.tracks.iter().find(|t| t.id == track && t.kind == TrackKind::Video)?;
    let i = t.items.iter().position(|it| it.id == item)?;
    let mut clips = ClipTracks::new();
    let mut problems = Vec::new();
    let pieces = video_pieces(project, t, seq, canvas, &mut clips, media, &mut problems);
    let (piece, place) = pieces.get(i)?.as_ref()?;
    if place.adjust {
        return Some([0.0, 0.0, canvas.0 as f32, canvas.1 as f32]);
    }
    Some(place.fit.rect((piece.clip.descriptor.width, piece.clip.descriptor.height), canvas))
}

/// Item `item`'s clip's own Transform as it goes under the item's, on a `canvas` (None:
/// its clip has none, or the item plays no picture there).
pub fn placed_under(project: &Project, seq: &Sequence, track: Id, item: Id, canvas: (u32, u32), media: &mut MediaCache) -> Option<Under> {
    let t = seq.tracks.iter().find(|t| t.id == track && t.kind == TrackKind::Video)?;
    let i = t.items.iter().position(|it| it.id == item)?;
    crate::compositing::item_source(project, &t.items[i])?;
    let mut clips = ClipTracks::new();
    let mut problems = Vec::new();
    let pieces = video_pieces(project, t, seq, canvas, &mut clips, media, &mut problems);
    let (piece, place) = pieces.get(i)?.as_ref()?;
    if place.adjust {
        return None;
    }
    let size = (piece.clip.descriptor.width, piece.clip.descriptor.height);
    Under::of(project, &t.items[i], place.fit.rect(size, canvas), size)
}

/// An item's particle document (its particle clip's editbrain.particles), a tracked
/// emitter's samples put in from its track as it is now, or None.
pub fn particles_doc(project: &Project, item: &Item) -> Option<serde_json::Value> {
    let timeline::Source::Clip { clip, .. } = &item.source else { return None };
    let mut doc = project.object(*clip).ok()?.props.get(particles::PROP).and_then(|v| serde_json::to_value(v).ok())?;
    let track = doc.pointer("/emitter/track").and_then(serde_json::Value::as_u64).unwrap_or(0);
    if track != 0 {
        let samples = project.annotations.get(&track).and_then(|a| a.props.get(timeline::tracks::SAMPLES)).and_then(|v| serde_json::to_value(v).ok()).unwrap_or(serde_json::json!([]));
        doc["emitter"]["samples"] = samples;
    }
    Some(doc)
}

/// The title an item plays: its own copy, else its clip's (else the default).
/// An item's Titler document: its title clip's (editbrain.titler), or None.
pub fn titler_doc(project: &Project, item: &Item) -> Option<serde_json::Value> {
    match &item.source {
        timeline::Source::Clip { clip, .. } => project.object(*clip).ok()?.props.get(titler::PROP).and_then(|v| serde_json::to_value(v).ok()),
        _ => None,
    }
}

pub fn title_spec(project: &Project, item: &Item) -> serde_json::Value {
    let own = item.props.get(timeline::clip::TITLE).cloned().or_else(|| match &item.source {
        timeline::Source::Clip { clip, .. } => project.object(*clip).ok()?.props.get(timeline::clip::TITLE).cloned(),
        _ => None,
    });
    own.and_then(|v| serde_json::to_value(v).ok()).unwrap_or_else(|| serde_json::json!({}))
}

/// The transitions on a video track that play, as (incoming item's index, its spec,
/// frames before the cut, frames after): each fitted to the handles of the pieces either
/// side, and two at the ends of one item sharing its length.
fn transitions(t: &Track, pieces: &[Option<(Piece, Place)>]) -> Vec<(usize, transition::Spec, i64, i64)> {
    let mut cuts: Vec<(usize, transition::Spec, i64, i64)> = Vec::new();
    for i in 1..t.items.len() {
        let (Some(spec), Some((o, _)), Some((n, _))) = (transition::at_cut(t, i), &pieces[i - 1], &pieces[i]) else { continue };
        let room = Room { out_handle: handle_after(o), in_handle: handle_before(n), out_free: o.len, in_free: n.len };
        let (before, after) = transition::fit(spec.frames, spec.align, room);
        if before + after > 0 {
            cuts.push((i, spec, before, after));
        }
    }
    share_items(&mut cuts, |i| pieces[i].as_ref().map(|(p, _)| p.len).unwrap_or(0));
    cuts
}

/// Which edge of an item a transition with nothing against it is at.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Edge {
    Start,
    End,
}

/// The transitions to or from nothing at items' edges on a track, as (item's index, its
/// spec, the edge, frames that play): inside the item, so needing no handles, in what
/// its length (`lens`, in frames by index) leaves after transitions at cuts (`cuts`, as
/// `transitions` gives them); two on one item each get up to half of what is left, and
/// either may have what the other does not use.
fn edges(t: &Track, lens: &[i64], cuts: &[(usize, transition::Spec, i64, i64)]) -> Vec<(usize, transition::Spec, Edge, i64)> {
    let mut out = Vec::new();
    for i in 0..t.items.len() {
        let (start, end) = (transition::at_start(t, i), transition::at_end(t, i));
        if start.is_none() && end.is_none() {
            continue;
        }
        let taken = cuts.iter().filter(|c| c.0 == i).map(|c| c.3).sum::<i64>() + cuts.iter().filter(|c| c.0 == i + 1).map(|c| c.2).sum::<i64>();
        let free = (lens.get(i).copied().unwrap_or(0) - taken).max(0);
        let (a, b) = (start.map_or(0, |s| s.frames), end.map_or(0, |s| s.frames));
        let a = a.min((free / 2).max(free - b));
        let b = b.min(free - a);
        if let Some(s) = start.filter(|_| a > 0) {
            out.push((i, s, Edge::Start, a));
        }
        if let Some(s) = end.filter(|_| b > 0) {
            out.push((i, s, Edge::End, b));
        }
    }
    out
}

/// A piece with a transition from nothing at its start (its kind and frames) or to
/// nothing at its end: split so each stretch is a piece of its own with its ramp, in
/// time order.
fn edged(p: Piece, start: Option<(transition::Kind, i64)>, end: Option<(transition::Kind, i64)>) -> Vec<Piece> {
    let mut out = Vec::new();
    let mut rest = p;
    if let Some((kind, a)) = start
        && rest.len > 0
    {
        let a = a.min(rest.len);
        let mut head = rest.clone();
        head.len = a;
        head.ramp = Some(Ramp { first: head.at, len: a, blend: blend_of(kind), incoming: true, reverse: false });
        rest = rest.starting_later(a);
        out.push(head);
    }
    let mut tail = None;
    if let Some((kind, b)) = end
        && rest.len > 0
    {
        let b = b.min(rest.len);
        let mut t = rest.starting_later(rest.len - b);
        t.ramp = Some(Ramp { first: t.at, len: b, blend: blend_of(kind), incoming: true, reverse: true });
        rest.len -= b;
        tail = Some(t);
    }
    out.push(rest);
    out.extend(tail);
    out
}

/// An item with a transition at each end: if together they want more than its length,
/// each gets its share of it. `len` is an item's length in frames, by its index.
fn share_items<T>(cuts: &mut [(usize, T, i64, i64)], len: impl Fn(usize) -> i64) {
    for k in 1..cuts.len() {
        let (prev, next) = ((cuts[k - 1].0, cuts[k - 1].3), (cuts[k].0, cuts[k].2));
        if next.0 != prev.0 + 1 {
            continue;
        }
        let (a, b, len) = (prev.1, next.1, len(prev.0));
        if a + b > len {
            let a2 = a * len / (a + b);
            cuts[k - 1].3 = a2;
            cuts[k].2 = (len - a2).min(b);
        }
    }
}

/// A transition as it plays: at the cut before `item` on `track` (a frame of the
/// sequence), `before` and `after` frames either side of it, as `asked` fits the handles.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Playing {
    pub track: Id,
    pub item: Id,
    pub cut: i64,
    /// At an item's edge with nothing against it (`cut` that edge's frame, the frames
    /// that play all `after` at its start, all `before` at its end); None at a cut.
    pub edge: Option<Edge>,
    pub asked: transition::Spec,
    pub before: i64,
    pub after: i64,
}

/// Every transition on a sequence's tracks, as it plays.
pub fn playing_transitions(project: &Project, seq: &Sequence, canvas: (u32, u32), media: &mut MediaCache) -> Vec<Playing> {
    let mut clips = ClipTracks::new();
    let mut problems = Vec::new();
    let frame = seq.frame();
    let mut all = Vec::new();
    for t in &seq.tracks {
        // Only the pieces a transition is on or against are looked at: a piece's file is
        // opened to know its handles, and a reel's hundreds of sound files, most with no
        // transition near them, were all opened for this (six seconds of waiting where
        // they were still coming from a share, a machine's first time with the reel).
        let mut near = vec![false; t.items.len()];
        for (i, item) in t.items.iter().enumerate() {
            if item.props.contains_key(transition::TRANSITION) {
                near[i] = true;
                if i > 0 {
                    near[i - 1] = true;
                }
            }
            if item.props.contains_key(transition::TRANSITION_OUT) {
                near[i] = true;
            }
        }
        if !near.contains(&true) {
            continue;
        }
        let (cuts, lens) = match t.kind {
            TrackKind::Video => {
                let pieces = video_pieces(project, t, seq, canvas, &mut clips, media, &mut problems);
                (transitions(t, &pieces), pieces.iter().map(|p| p.as_ref().map_or(0, |(p, _)| p.len)).collect::<Vec<_>>())
            }
            TrackKind::Audio => {
                let pieces: Vec<Option<AudioPiece>> = t
                    .items
                    .iter()
                    .zip(&near)
                    .map(|(item, near)| if is_off(item) || !near { None } else { audio_piece(project, item, media, &mut clips, &mut problems) })
                    .collect();
                (sound_transitions(t, &pieces, frame), sound_lens(&pieces, frame))
            }
            // Captions have no transitions.
            TrackKind::Caption => continue,
        };
        for &(i, asked, before, after) in &cuts {
            all.push(Playing { track: t.id, item: t.items[i].id, cut: t.items[i].start / frame, edge: None, asked, before, after });
        }
        for (i, asked, edge, n) in edges(t, &lens, &cuts) {
            let item = &t.items[i];
            let (at, before, after) = match edge {
                Edge::Start => (item.start, 0, n),
                Edge::End => (item.end(), n, 0),
            };
            all.push(Playing { track: t.id, item: item.id, cut: at / frame, edge: Some(edge), asked, before, after });
        }
    }
    all
}

fn blend_of(kind: transition::Kind) -> Blend {
    use transition::Kind as K;
    match kind {
        K::Dissolve => Blend::Dissolve,
        K::DipBlack => Blend::Dip([0.0; 3]),
        K::DipWhite => Blend::Dip([1.0; 3]),
        K::WipeLeft => Blend::Wipe(Wipe::Left),
        K::WipeRight => Blend::Wipe(Wipe::Right),
        K::WipeUp => Blend::Wipe(Wipe::Up),
        K::WipeDown => Blend::Wipe(Wipe::Down),
    }
}

/// An item's variable speed for its sound (audio::source::SourceMap): the file samples
/// after its first that each timeline sample into it reaches.
struct RampSamples {
    ramp: std::sync::Arc<timeline::speed::Ramp>,
    from: i64,
}

impl audio::source::SourceMap for RampSamples {
    fn at(&self, u: i64) -> f64 {
        self.ramp.offset(self.from, u * FLICKS_PER_SAMPLE) as f64 / FLICKS_PER_SAMPLE as f64
    }
}

/// An item's variable speed for the transport (transport::pacer::ClipTime): its ramp,
/// read in the clip's own time (`shift`: where the clip's track starts in its media).
#[derive(Debug)]
struct ItemRamp {
    ramp: std::sync::Arc<timeline::speed::Ramp>,
    shift: i64,
}

impl transport::pacer::ClipTime for ItemRamp {
    fn offset(&self, from: i64, t: i64) -> i64 {
        self.ramp.offset(from - self.shift, t)
    }
    fn id(&self) -> u64 {
        self.ramp.id ^ (self.shift as u64).rotate_left(17)
    }
}

/// A blended speed change's upper piece (docs/speed-spec.md, step 4): the same clip one of
/// its frames on, at an opacity each timeline frame of how far the moment is past the
/// frame below it (0 on a frame of its own: nothing over it), so the two either side mix
/// as a cross-fade. None for a piece not timed.
fn blend_over(p: &Piece, place: &Place) -> Option<(Piece, Place)> {
    let t = p.timed.clone()?;
    let mut up = p.clone();
    let mut tu = t.clone();
    tu.start += t.clip_frame;
    up.timed = Some(tu);
    let base = p.keyed.clone();
    let fixed = media::blend::Keyed { transform: place.transform, comp: place.comp, frame: place.frame, effects: place.effects, mask: place.mask };
    let at = p.at;
    up.keyed = Some(std::sync::Arc::new(move |n: i64| {
        let mut k = base.as_ref().map_or(fixed, |f| f(n));
        k.comp.opacity *= past_frame(&t, at, n);
        k
    }));
    Some((up, *place))
}

/// How far timeline frame `n` of a timed piece is past the clip frame below it, 0 to 1.
fn past_frame(t: &transport::pacer::Timed, at: i64, n: i64) -> f32 {
    let x = t.start + t.offset((n - at) * t.frame);
    x.rem_euclid(t.clip_frame) as f32 / t.clip_frame as f32
}

/// The blended pieces of a group with their blend layers (blend_over), apart: those it
/// lays over them. A piece in a transition gives its ramp to its blend layer too, and
/// where the ramp lays it at an opacity (a dissolve coming in) its own is lowered to match:
/// the piece at a·(1 − w)/(1 − a·w) under its blend layer at a·w (a the ramp's, w the
/// blend's) shows the two frames mixed w of the way, at a over what is below, exactly.
fn with_blends(group: Vec<(Piece, Place, bool)>) -> (Vec<(Piece, Place)>, Vec<(Piece, Place)>) {
    let mut base = Vec::new();
    let mut ups = Vec::new();
    for (mut p, place, blend) in group {
        if blend && let Some(up) = blend_over(&p, &place) {
            if let (Some(ramp), Some(t)) = (p.ramp, p.timed.clone()) {
                let own = p.keyed.clone();
                let fixed = media::blend::Keyed { transform: place.transform, comp: place.comp, frame: place.frame, effects: place.effects, mask: place.mask };
                let at = p.at;
                p.keyed = Some(std::sync::Arc::new(move |n: i64| {
                    let mut k = own.as_ref().map_or(fixed, |f| f(n));
                    let (a, w) = (ramp.look_at(n).alpha, past_frame(&t, at, n));
                    if a < 1.0 && w > 0.0 {
                        k.comp.opacity *= (1.0 - w) / (1.0 - a * w);
                    }
                    k
                }));
            }
            ups.push(up);
        }
        base.push((p, place));
    }
    (base, ups)
}

/// Timeline frames that `clip` flicks of a clip last at a timed piece's speed (a freeze
/// lasts as long as wanted).
fn timeline_frames(t: &transport::pacer::Timed, clip: i64) -> i64 {
    let (num, den) = t.rate;
    if num == 0 {
        return 1 << 40;
    }
    (clip.max(0) as i128 * den as i128).div_euclid(num.unsigned_abs() as i128 * t.frame.max(1) as i128) as i64
}

/// Timeline frames of a piece's clip after its last frame (its out handle): the clip
/// past its end, or before its last frame for a piece played backwards.
fn handle_after(p: &Piece) -> i64 {
    match &p.timed {
        None => p.clip.frames() - (p.source_in + p.len),
        Some(t) => {
            let end = t.start + t.offset(p.len * t.frame);
            timeline_frames(t, if t.rate.0 >= 0 { p.clip.frames() * t.clip_frame - end } else { end })
        }
    }
    .max(0)
}

/// Timeline frames of a piece's clip before its first frame (its in handle): the clip
/// before its start, or after its first frame for a piece played backwards.
fn handle_before(p: &Piece) -> i64 {
    match &p.timed {
        None => p.source_in,
        Some(t) => timeline_frames(t, if t.rate.0 >= 0 { t.start } else { p.clip.frames() * t.clip_frame - (t.start + t.clip_frame) }),
    }
    .max(0)
}

/// A sequence's view values for its tracks muted and soloed (lists of track ids).
pub const MUTED: &str = "editbrain.muted";
pub const SOLOED: &str = "editbrain.soloed";

/// A sequence's view value for its sound tracks' automation modes (the mixer's), by
/// track id; a track whose mode is "off" plays without its own keys.
pub const AUTOMATION: &str = "editbrain.automation";

/// `p` with the keyframes of `tracks` left off, for playing tracks whose automation is
/// Off. A copy: the project itself keeps them.
pub fn without_track_keys(p: &Project, tracks: &std::collections::BTreeSet<u64>) -> Project {
    let mut p = p.clone();
    let changes: Vec<_> = tracks
        .iter()
        .filter(|&&t| p.props(t).is_ok_and(|props| props.contains_key(timeline::keys::KEYS)))
        .map(|&t| timeline::Change::SetProp { target: t, key: timeline::keys::KEYS.into(), value: None })
        .collect();
    if !changes.is_empty() {
        let _ = p.apply_changes(&changes);
    }
    p
}

/// The tracks of `seq` left out of what plays: those muted, and while any track of a
/// kind is soloed, every other of that kind.
pub fn silent(seq: &Sequence, muted: &[u64], soloed: &[u64]) -> std::collections::BTreeSet<Id> {
    let solo_kinds: Vec<TrackKind> = seq.tracks.iter().filter(|t| soloed.contains(&t.id)).map(|t| t.kind).collect();
    seq.tracks
        .iter()
        .filter(|t| muted.contains(&t.id) || (solo_kinds.contains(&t.kind) && !soloed.contains(&t.id)))
        .map(|t| t.id)
        .collect()
}

/// The picture tracks of `seq` that items take their track mattes from, numbered 1 up
/// in track order (not shown themselves): at most media::effects::MAX_MATTES, an item
/// asking for one past them said in `problems`. A matte track left out (muted) is still
/// one: with nothing on it, it keeps nothing.
fn matte_groups(seq: &Sequence, silent: &std::collections::BTreeSet<Id>, problems: &mut Vec<(Id, String)>) -> std::collections::HashMap<Id, u8> {
    let video: Vec<Id> = seq.tracks.iter().filter(|t| t.kind == TrackKind::Video).map(|t| t.id).collect();
    let mut asked: Vec<(Id, Id)> = Vec::new();
    for t in seq.tracks.iter().filter(|t| t.kind == TrackKind::Video && !silent.contains(&t.id)) {
        for item in t.items.iter().filter(|i| !is_off(i)) {
            let m = ItemComposite::of(&item.props).matte_track;
            if m != 0 && m != t.id && video.contains(&m) {
                asked.push((item.id, m));
            }
        }
    }
    let mut groups = std::collections::HashMap::new();
    for &track in video.iter().filter(|v| asked.iter().any(|a| a.1 == **v)) {
        if groups.len() < media::effects::MAX_MATTES {
            groups.insert(track, groups.len() as u8 + 1);
        }
    }
    for (item, m) in asked {
        if !groups.contains_key(&m) {
            problems.push((item, format!("a sequence has at most {} track mattes: this one is left off", media::effects::MAX_MATTES)));
        }
    }
    groups
}

/// What `seq` plays, its titles drawn for a canvas of `canvas` pixels, the tracks in
/// `silent` left out.
pub fn build(project: &Project, seq: &Sequence, canvas: (u32, u32), media: &mut MediaCache, silent: &std::collections::BTreeSet<Id>) -> Result<Built> {
    build_for(project, seq, canvas, media, silent, crate::buses::output())
}

/// `build`, its sound mixed for an output of layout `output`: this machine's for
/// playback, stereo for a render (a file's sound is stereo whatever is plugged in here).
pub fn build_for(project: &Project, seq: &Sequence, canvas: (u32, u32), media: &mut MediaCache, silent: &std::collections::BTreeSet<Id>, output: audio::graph::Layout) -> Result<Built> {
    let Some(frame) = frame_flicks(seq.rate.0, seq.rate.1) else { bail!(tx!("sequence rate {num}/{den} is not a whole number of flicks", num = seq.rate.0, den = seq.rate.1)) };
    let mut out = Built { layers: Vec::new(), info: Vec::new(), tracks: Vec::new(), mix: Vec::new(), lanes: Vec::new(), follows: Default::default(), problems: Vec::new(), flow: Vec::new(), meters: None };
    let bus_defs = crate::buses::of(&seq.props);
    let mut clips = ClipTracks::new();
    let groups = matte_groups(seq, silent, &mut out.problems);
    // Caption tracks last, so their layers are over every picture track's.
    let mut ordered: Vec<&Track> = seq.tracks.iter().filter(|t| !silent.contains(&t.id)).collect();
    ordered.sort_by_key(|t| t.kind == TrackKind::Caption);
    for t in ordered {
        match t.kind {
            TrackKind::Video => {
                let matte_group = groups.get(&t.id).copied().unwrap_or(0);
                let mut pieces = video_pieces(project, t, seq, canvas, &mut clips, media, &mut out.problems);
                // The transitions that play: the incoming item's index, its blend, and the
                // frames before and after the cut that its handles and lengths allow.
                let cuts = transitions(t, &pieces);
                // Blended speed changes (docs/speed-spec.md, step 4): which items (their
                // blend layers are laid once the pieces are final, transitions and all).
                let blends: Vec<bool> = (0..pieces.len()).map(|i| t.items[i].speed().is_some_and(|s| s.frames == timeline::speed::Frames::Blend && !s.is_freeze())).collect();
                // Optical flow (docs/speed-spec.md, step 5): a retimed item plays from the
                // file of its frames once it is made (flow.rs), else the nearest frame and
                // the file is asked for. The file holds the handles a transition plays into
                // too (before the incoming item's first frame, after the outgoing one's
                // last); one played backwards is made forwards and plays it backwards.
                let mut handles = vec![(0i64, 0i64); pieces.len()];
                for &(i, _, before, after) in &cuts {
                    handles[i].0 = before;
                    handles[i - 1].1 = after;
                }
                for (i, p) in pieces.iter_mut().enumerate() {
                    let Some((piece, _)) = p.as_mut() else { continue };
                    let Some(s) = t.items[i].speed() else { continue };
                    let (Some(m), Some(tm)) = (crate::flow::method(s.frames), piece.timed.clone()) else { continue };
                    if s.is_freeze() {
                        continue;
                    }
                    let (pre, post) = handles[i];
                    let mut at = crate::flow::places(&tm, -pre, piece.len + post);
                    let back = s.num < 0 && s.ramp.is_none();
                    if back {
                        at.reverse();
                    }
                    let n = at.len() as i64;
                    let name = crate::flow::name(&piece.clip, &at, m, seq.rate);
                    let size = (piece.clip.descriptor.width, piece.clip.descriptor.height);
                    let made = crate::flow::made(&name, size, media::time::Rate { num: seq.rate.0, den: seq.rate.1 }, || media.next_id());
                    out.flow.push(crate::flow::Use { name: name.clone(), track: t.id, from: piece.at - pre, to: piece.at + piece.len + post, made: made.is_some() });
                    match made {
                        Some(c) => {
                            piece.clip = c;
                            if back {
                                // File frame n - 1 - pre at the item's first frame, then down.
                                piece.source_in = n - 1 - pre;
                                piece.timed = Some(Timed { start: piece.source_in * frame, frame, clip_frame: frame, rate: (-1, 1), ramp: None });
                            } else {
                                piece.source_in = pre;
                                piece.timed = None;
                            }
                        }
                        None => crate::flow::want(crate::flow::Wanted { name, path: piece.clip.path.clone(), at, rate: seq.rate, method: m }),
                    }
                }
                let lens: Vec<i64> = pieces.iter().map(|p| p.as_ref().map_or(0, |(p, _)| p.len)).collect();
                let edge = edges(t, &lens, &cuts);
                // The outgoing pieces play on into their handles under each transition, the
                // incoming ones start after it; over it, the incoming piece is laid in.
                let mut over: Vec<(Piece, Place, bool)> = Vec::new();
                for &(i, spec, before, after) in &cuts {
                    let blend = blend_of(spec.kind);
                    let cut = t.items[i].start / frame;
                    let ramp = Ramp { first: cut - before, len: before + after, blend, incoming: true, reverse: false };
                    if let Some((p, place)) = &pieces[i] {
                        let mut laid = p.starting_later(-before);
                        laid.len = before + after;
                        laid.ramp = Some(ramp);
                        over.push((laid, *place, blends[i]));
                    }
                    if let Some((p, _)) = &mut pieces[i - 1] {
                        p.len += after;
                        if matches!(blend, Blend::Dip(_)) {
                            p.ramp = Some(Ramp { incoming: false, ..ramp });
                        }
                    }
                    if let Some((p, _)) = &mut pieces[i] {
                        *p = p.starting_later(after);
                    }
                }
                // An item's start or end with nothing against it: that stretch a piece of its
                // own, coming in or going out over what is below (black on the bottom track).
                let mut ends: Vec<(Option<(transition::Kind, i64)>, Option<(transition::Kind, i64)>)> = vec![(None, None); t.items.len()];
                for (i, spec, side, n) in edge {
                    match side {
                        Edge::Start => ends[i].0 = Some((spec.kind, n)),
                        Edge::End => ends[i].1 = Some((spec.kind, n)),
                    }
                }
                let laid: Vec<(Piece, Place, bool)> = pieces
                    .into_iter()
                    .zip(ends)
                    .zip(blends)
                    .filter_map(|((p, (a, b)), blend)| p.map(|(p, place)| (p, place, a, b, blend)))
                    .flat_map(|(p, place, a, b, blend)| edged(p, a, b).into_iter().map(move |p| (p, place, blend)))
                    .collect();
                // Each blended piece's blend layer just above its own group: those of the
                // pieces below the transitions under the transitions, those of the pieces
                // they lay in over them.
                let (laid, laid_up) = with_blends(laid);
                let (over, over_up) = with_blends(over);
                // One layer per frame shape, fit and LUT on this track, in order of first use;
                // then, above them, one for each shape the transitions lay in.
                for group in [laid, laid_up, over, over_up] {
                    let mut shapes: Vec<(FrameDescriptor, Place, Layer)> = Vec::new();
                    for (piece, placement) in group.into_iter().filter(|(p, _)| p.len > 0) {
                        let d = piece.clip.descriptor;
                        match shapes.iter_mut().find(|(sd, f, _)| *sd == d && *f == placement) {
                            Some((_, _, l)) => l.pieces.push(piece),
                            None => shapes.push((d, placement, Layer { pieces: vec![piece] })),
                        }
                    }
                    for (descriptor, place, layer) in shapes {
                        let spec = LayerSpec { descriptor, placement: place.fit, lut: place.lut, grades: place.grades, finer: place.finer, curves: place.curves, after: place.after, transform: place.transform, comp: place.comp, frame: place.frame, linear: place.linear, effects: place.effects, mask: place.mask, adjust: place.adjust,
                            // A matte track's own pictures take no matte.
                            group: matte_group,
                            matte: groups.get(&place.matte_from.0).filter(|_| matte_group == 0).map(|&g| (g, place.matte_from.1)),
                            premultiplied: place.premultiplied,
                            show: 0,
                            isolate: place.isolate,
                        };
                        // A matte track shown too: its layers again, on the canvas.
                        if matte_group != 0 && crate::compositing::matte_shown(&t.props) {
                            out.info.push(LayerInfo { track: t.id, spec: LayerSpec { group: 0, ..spec } });
                            out.layers.push(layer.clone());
                        }
                        out.info.push(LayerInfo { track: t.id, spec });
                        out.layers.push(layer);
                    }
                }
            }
            TrackKind::Audio => {
                // Into a surround bus, a track's pan keyframes move it about the room with
                // its depth and the rest (buses::moving_place), not between a left and a
                // right lane: its lanes come whole, those that follow its pan marked.
                let fed = crate::buses::layout_fed(t, &bus_defs.0, &bus_defs.1);
                let room = matches!(fed, audio::graph::Layout::Surround51 | audio::graph::Layout::Surround71);
                let split = room && timeline::keys::of(&t.props).contains_key("pan") && !crate::inserts::of(&t.props).iter().any(|i| i.on);
                let lanes = if split { lanes_split(project, t, frame, media, &mut out.problems) } else { audio_lanes(project, t, Some(frame), media, &mut out.problems).into_iter().map(|(a, b, c, d)| (a, b, c, d, false)).collect() };
                for (src, gain, pan, items, follows) in lanes {
                    if follows {
                        out.follows.insert(out.tracks.len());
                    }
                    out.mix.push((t.id, gain, pan));
                    out.tracks.push(src);
                    out.lanes.push(items);
                }
            }

            // Captions over the picture below (caption_draw): one layer, a piece a cue. Left
            // out of a render unless it burns them in (the track is then not silent).
            TrackKind::Caption => {
                let rate = media::time::Rate { num: seq.rate.0, den: seq.rate.1 };
                let id = media.next_id() as u64;
                if let Some((clip, spans)) = crate::caption_draw::track_clip(t, frame, canvas, rate, id, TITLE_STEP) {
                    let pieces: Vec<Piece> = spans.iter().map(|&(a, b)| Piece { at: a, len: b - a, source_in: a, clip: clip.clone(), timed: None, ramp: None, keyed: None }).collect();
                    let ic = ItemComposite::of(&timeline::Props::new());
                    let spec = LayerSpec {
                        descriptor: clip.descriptor, placement: Placement::At(0, 0), lut: crate::colour::lut_id(&crate::colour::Resolved::Space(color::ColorSpace::Srgb), crate::colour::working(project, seq), false).unwrap_or(0),
                        grades: Default::default(), finer: Default::default(), curves: [0; 2], after: 0, transform: ic.transform, comp: ic.comp, frame: ic.frame,
                        linear: if crate::colour::aces(project) { Light::Aces } else { Light::Encoded }, effects: ic.effects, mask: ic.matte_stack(), adjust: false, group: 0, matte: None, premultiplied: false, show: 0, isolate: None,
                    };
                    out.info.push(LayerInfo { track: t.id, spec });
                    out.layers.push(Layer { pieces });
                }
            }
        }
    }
    // A surround output is made by the graph too: a stereo master spread into it, a
    // surround one's channels each to their own.
    if crate::buses::used(seq) || output != audio::graph::Layout::Stereo {
        through_buses(seq, &mut out, output);
    }
    Ok(out)
}

/// A sequence with buses (buses.rs): its tracks' lanes put through them (audio::graph),
/// the output's channels played in their place, each a lane hard to its side; the levels
/// on the way logged for its meters.
fn through_buses(seq: &Sequence, out: &mut Built, output: audio::graph::Layout) {
    use audio::graph::{Bus, GraphLane, MixGraph};
    let (master, defs) = crate::buses::of(&seq.props);
    let soloed = defs.iter().any(|b| b.solo);
    let all: Vec<&crate::buses::BusDef> = std::iter::once(&master).chain(defs.iter()).collect();
    let time: std::sync::Arc<dyn Fn(i64) -> i64 + Send + Sync> = std::sync::Arc::new(|n| n * FLICKS_PER_SAMPLE);
    let keys = timeline::keys::Keys::new();
    let buses: Vec<Bus> = all
        .iter()
        .enumerate()
        .map(|(i, b)| Bus {
            id: b.id.clone(),
            layout: b.layout,
            chain: crate::inserts::chain_of(seq.id, &format!("{}/{}", seq.id, b.id), &b.fx, &keys, b.layout.channels(), time.clone(), &mut out.problems),
            gain: b.gain as f32,
            post: None,
            // A solo on any bus leaves out the others (the master still plays them).
            mute: b.mute || (i > 0 && soloed && !b.solo),
        })
        .collect();
    let mut lanes = Vec::new();
    let follows = std::mem::take(&mut out.follows);
    for (i, ((src, (track, gain, pan)), _)) in std::mem::take(&mut out.tracks).into_iter().zip(std::mem::take(&mut out.mix)).zip(std::mem::take(&mut out.lanes)).enumerate() {
        let of = seq.tracks.iter().find(|t| t.id == track);
        let bus = of.map_or(0, |t| crate::buses::route_of(t, &defs));
        if soloed && bus == 0 {
            continue;
        }
        let at = crate::buses::place_of(of, pan);
        let gains = buses[bus].layout.place_at(at).map(|g| g * gain);
        let moving = of.and_then(|t| crate::buses::moving_place(t, pan, follows.contains(&i), buses[bus].layout, gain));
        lanes.push(GraphLane { src, gains, bus, track, moving });
    }
    let meters = std::sync::Arc::new(audio::graph::MeterLog::default());
    // The output's channels, each a lane: a stereo output's hard to its side, a surround
    // one's sent to its own channel of the device (the controller's set_route).
    let g = std::sync::Arc::new(MixGraph::new(lanes, buses, output, Some(meters.clone())));
    for ch in 0..output.channels() {
        out.tracks.push(TrackSource { pieces: Vec::new(), fade: 0, mix: None, graph: Some((g.clone(), ch)) });
        out.mix.push((0, 1.0, if ch == 0 { -1.0 } else { 1.0 }));
        out.lanes.push(Vec::new());
    }
    out.meters = Some(meters);
}

#[cfg(test)]
mod tests {

    use super::*;

    #[test]
    fn two_transitions_on_one_short_item_share_it() {
        // Item 1 is 20 frames: 12 after the cut before it and 16 before the cut after
        // it would overlap, so they get 20 between them, in proportion.
        let mut cuts = vec![(1, (), 12, 12), (2, (), 16, 16)];
        share_items(&mut cuts, |i| [100, 20, 100][i]);
        assert_eq!(cuts, vec![(1, (), 12, 8), (2, (), 12, 16)]);
        // Room enough, or not neighbors: as they were.
        let mut cuts = vec![(1, (), 12, 4), (2, (), 6, 16), (4, (), 30, 1)];
        share_items(&mut cuts, |i| [100, 20, 100, 10, 100][i]);
        assert_eq!(cuts, vec![(1, (), 12, 4), (2, (), 6, 16), (4, (), 30, 1)]);
    }

    #[test]
    fn a_track_whose_automation_is_off_plays_without_its_keys() {
        let mut p = Project::new();
        let (seq, _) = p.add_sequence("cut", (24, 1)).unwrap();
        let (a1, _) = p.add_track(seq, TrackKind::Audio, "A1").unwrap();
        let (a2, _) = p.add_track(seq, TrackKind::Audio, "A2").unwrap();
        let keys: Value = serde_json::from_value(serde_json::json!({"level": [{"at": 0, "v": -6.0}]})).unwrap();
        let set = |t| timeline::Change::SetProp { target: t, key: timeline::keys::KEYS.into(), value: Some(keys.clone()) };
        p.apply_changes(&[set(a1), set(a2)]).unwrap();
        let off = without_track_keys(&p, &[a1].into_iter().collect());
        assert!(timeline::keys::of(&off.props(a1).unwrap()).is_empty(), "A1's keys left off");
        assert!(!timeline::keys::of(&off.props(a2).unwrap()).is_empty(), "A2 keeps its own");
        assert!(!timeline::keys::of(&p.props(a1).unwrap()).is_empty(), "the project itself keeps them");
    }

    #[test]
    fn a_track_of_many_levels_and_pans_plays_in_three_lanes_as_it_sounded() {
        // As an Avid reel's sound tracks are: every item its own level and pan (175 between
        // 16 tracks, past the mixer's lanes).
        use audio::source::{AudioFile, Gen};
        let file = std::sync::Arc::new(AudioFile::generated(&Gen::Tone { hz: 440.0, dbfs: -12.0 }.key()).unwrap());
        let n = 4800i64;
        let mixes = [(1.0, 0.0), (0.5, 0.0), (0.8, -0.3), (1.2, 0.6), (0.7, -1.0), (0.9, 1.0), (0.25, 0.0), (1.0, 0.2), (0.6, -0.3)];
        let placed: Vec<(AudioPiece, f32, f32, Id)> =
            mixes.iter().enumerate().map(|(i, &(g, p))| (AudioPiece::new(file.clone(), 0, i as i64 * n, n, 0), g, p, i as Id + 1)).collect();
        // Each piece heard alone at its gain and pan, as one lane each would play it.
        let stereo = |lanes: &[(TrackSource, f32, f32, Vec<(Id, f32)>)]| {
            let len = (mixes.len() as i64 * n) as usize;
            let (mut l, mut r) = (vec![0f32; len], vec![0f32; len]);
            for (src, gain, pan, _) in lanes {
                let mut buf = vec![0f32; len];
                src.read(0, &mut buf, &mut Vec::new()).unwrap();
                let (gl, gr) = audio::engine::pan_gains(*gain, *pan);
                for (k, v) in buf.iter().enumerate() {
                    l[k] += v * gl;
                    r[k] += v * gr;
                }
            }
            (l, r)
        };
        let before = into_lanes(placed.clone(), false, 0);
        assert_eq!(before.len(), 9, "a lane for each gain and pan, as it was");
        let lanes = into_lanes(placed, true, 0);
        assert_eq!(lanes.len(), 3, "the most used pan, hard left and hard right: {:?}", lanes.iter().map(|l| l.2).collect::<Vec<_>>());
        assert!(lanes.iter().all(|l| l.1 == 1.0), "each piece carries its own level");
        let ((l0, r0), (l1, r1)) = (stereo(&before), stereo(&lanes));
        let worst = l0.iter().zip(&l1).chain(r0.iter().zip(&r1)).map(|(a, b)| (a - b).abs()).fold(0f32, f32::max);
        assert!(worst < 1e-5, "the same sound to the sample: {worst}");
        // Two pans or fewer: a lane each, nothing read twice.
        let two: Vec<(AudioPiece, f32, f32, Id)> = (0..4).map(|i| (AudioPiece::new(file.clone(), 0, i * n, n, 0), 0.5 + i as f32 * 0.1, if i % 2 == 0 { 0.0 } else { -0.4 }, i as Id + 1)).collect();
        assert_eq!(into_lanes(two, true, 0).len(), 2);
    }
}

#[cfg(test)]
mod opening_aside {
    use super::*;
    use std::time::Duration;

    fn slow(_: &Path) -> Result<AudioFile, String> {
        std::thread::sleep(Duration::from_millis(20));
        AudioFile::generated(&format!("{}silence", audio::source::GENERATED)).map_err(|e| format!("{e:#}"))
    }

    fn files(n: usize) -> (Vec<(String, PathBuf)>, Vec<String>) {
        let todo: Vec<_> = (0..n).map(|i| (format!("lib#{i}"), PathBuf::from(format!("/nowhere/{i}.mov")))).collect();
        let keys = todo.iter().map(|(k, _)| k.clone()).collect();
        (todo, keys)
    }

    /// Everything let go of: what is still being opened aside is dropped with its channel,
    /// titles drawn and adjustment layers go, and the epoch moves on so the threads
    /// still at work open nothing more.
    #[test]
    fn forget_all_lets_go_of_everything() {
        let mut m = MediaCache::default();
        let (todo, keys) = files(20);
        m.open_aside(todo, &keys, Some(Duration::from_millis(1)), slow);
        m.titles.insert("a title".into(), Err("not drawn".into()));
        assert!(m.opened.is_some() && m.opening_left() > 0 && !m.titles.is_empty());
        let before = m.epoch.load(std::sync::atomic::Ordering::SeqCst);
        m.forget_all();
        assert!(m.opened.is_none() && m.opening_left() == 0 && m.opening_since.is_none());
        assert!(m.titles.is_empty() && m.adjustments.is_empty() && m.clips.is_empty() && m.audio.is_empty() && m.catalogs.is_empty());
        assert_eq!(m.epoch.load(std::sync::atomic::Ordering::SeqCst), before + 1);
        assert_eq!(m.take_opened(), (0, 0), "nothing comes in after");
    }

    /// Files slow to open: the wait is short, the rest come in after, and one asked for
    /// by name is waited for.
    #[test]
    fn the_rest_come_in_after_the_wait() {
        let mut m = MediaCache::default();
        let (todo, keys) = files(20);
        m.open_aside(todo, &keys, Some(Duration::from_millis(50)), slow);
        let left = m.opening_left();
        assert!(left > 0 && left < 20, "{left} of 20 still opening after the wait");
        // The last is the last to open: asked for, it is waited for.
        assert!(m.is_opening("lib#19"));
        assert!(m.audio.get("lib#19").is_none());
        while m.is_opening("lib#19") {
            assert!(m.take_one(None));
        }
        assert!(m.audio["lib#19"].is_ok());
        let mut came = 0;
        let t0 = std::time::Instant::now();
        while m.opening_left() > 0 && t0.elapsed() < Duration::from_secs(5) {
            came += m.take_opened().0;
            std::thread::sleep(Duration::from_millis(5));
        }
        assert_eq!(m.opening_left(), 0);
        assert!(keys.iter().all(|k| m.audio.get(k).is_some_and(|r| r.is_ok())), "every file is open ({came} came in after)");
    }

    /// A piece whose file is still opening: left out at once for whoever says so (a
    /// program for playing, the transitions asked for so far), waited for otherwise.
    #[test]
    fn a_piece_still_opening_is_left_out_or_waited_for() {
        let mut m = MediaCache::default();
        let (todo, keys) = files(20);
        m.open_aside(todo, &keys, Some(Duration::ZERO), slow);
        let item = Item { id: 1, start: 0, dur: FLICKS_PER_SAMPLE * 480, source: timeline::Source::Media { media: "lib#19".into(), channel: 0 }, source_in: 0, slip: 0, props: Default::default() };
        let project = Project::default();
        m.leave_opening = true;
        let t0 = std::time::Instant::now();
        let mut problems = Vec::new();
        assert!(audio_piece(&project, &item, &mut m, &mut ClipTracks::new(), &mut problems).is_none());
        assert!(t0.elapsed() < Duration::from_millis(15) && m.is_opening("lib#19") && problems.is_empty(), "left out at once ({:?}), nothing wrong said: {problems:?}", t0.elapsed());
        m.leave_opening = false;
        assert!(audio_piece(&project, &item, &mut m, &mut ClipTracks::new(), &mut problems).is_some(), "waited for: {problems:?}");
        assert!(!m.is_opening("lib#19"));
    }

    /// One let go of while it is opening (ingested again) is not taken in when it comes,
    /// and none is started while the engine holds them.
    #[test]
    fn let_go_of_and_held() {
        let mut m = MediaCache::default();
        m.hold_opening.store(true, std::sync::atomic::Ordering::Relaxed);
        let (todo, keys) = files(6);
        m.open_aside(todo, &keys, Some(Duration::from_millis(80)), slow);
        assert_eq!(m.opening_left(), 6, "none is started while held");
        m.forget("lib#3");
        m.hold_opening.store(false, std::sync::atomic::Ordering::Relaxed);
        let t0 = std::time::Instant::now();
        while m.opening_left() > 0 && t0.elapsed() < Duration::from_secs(5) {
            m.take_opened();
            std::thread::sleep(Duration::from_millis(5));
        }
        // The one let go of comes back on the channel after the rest are counted in.
        std::thread::sleep(Duration::from_millis(100));
        m.take_one(Some(Duration::ZERO));
        assert!(m.audio.get("lib#3").is_none() && m.audio.len() == 5, "{} open", m.audio.len());
    }
}
