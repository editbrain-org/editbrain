//! Making proxies in the background while the engine runs.
//!
//! One worker thread makes chunks, one at a time, each in one FFmpeg pass at the lowest
//! CPU priority (`ingest::proxy::make_chunk`). Of a clip's missing chunks it makes the
//! one under the playhead first, then those just ahead of it, then the rest. Every chunk
//! made joins the clips already open at once (`Registry::attach`), so a clip being played
//! moves onto its proxy chunk by chunk.
//!
//! While the picture moves (playing, shuttling), FFmpeg is held still with SIGSTOP and
//! nothing new starts; parked or scrubbing, it carries on. Either is a setting. A
//! fast-tracked ingest (fast_track.rs) holds it the same way until the ingest is done.
//!
//! Starting a clip's job, it clears the part files a maker that died left in that clip's
//! proxy folders (`ingest::proxy::clear_parts`): a day old and not one of its own chunk's.

use text::tx;
use std::collections::{HashMap, HashSet, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::Ordering;
use std::sync::{Arc, Condvar, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use ingest::catalog::Catalog;
use cache::clip::Clip;
use decode::DnxhrDecoder;
use ingest::proxy::{self, CHUNK, Gate, Profile, Size, Spec};
use media::codec::{Decoder, Packet, ResolutionLevel};
use transport::Watch;

use crate::playback::Registry;

/// Clips of one media to make, in these kinds.
#[derive(Clone, Debug, PartialEq)]
pub struct Job {
    /// The library's folder on this machine.
    pub library: String,
    pub media: i64,
    pub specs: Vec<Spec>,
}

impl Job {
    pub fn key(&self) -> String {
        format!("{}#{}", library_id(&self.library), self.media)
    }
}

/// The id of the library in folder `library` (else the folder as given), remembered: read
/// from its catalog only when that file has changed, looked at no more than once a second.
/// A job's key read it, opening the catalog, for every queued job at each turn of the maker
/// and with the queue held: a long queue kept the command loop out of it.
fn library_id(library: &str) -> String {
    type Known = HashMap<String, (String, Option<(u64, std::time::SystemTime)>, Instant)>;
    static KNOWN: Mutex<Option<Known>> = Mutex::new(None);
    let mut g = KNOWN.lock().unwrap();
    let known = g.get_or_insert_with(HashMap::new);
    if let Some((id, _, at)) = known.get(library)
        && at.elapsed() < Duration::from_secs(1)
    {
        return id.clone();
    }
    let stamp = std::fs::metadata(Path::new(library).join("catalog.db")).ok().and_then(|m| Some((m.len(), m.modified().ok()?)));
    if let Some(e) = known.get_mut(library)
        && e.1 == stamp
        && stamp.is_some()
    {
        e.2 = Instant::now();
        return e.0.clone();
    }
    let id = ingest::catalog::read_id(Path::new(library)).unwrap_or_else(|| library.to_string());
    known.insert(library.to_string(), (id.clone(), stamp, Instant::now()));
    id
}

/// What the maker is doing, for status.
#[derive(Clone, Debug, Default)]
pub struct MakerStatus {
    pub queued: Vec<Job>,
    /// The chunk being made: (job, parent frame it starts at).
    pub making: Option<(Job, i64)>,
    pub paused: bool,
    pub chunks_made: u64,
    pub frames_made: u64,
    /// Seconds of media made per second spent, over everything made.
    pub speed: f64,
    pub errors: Vec<String>,
    pub pause_while_playing: bool,
    pub threads: usize,
    /// This batch (since the queue was last empty): chunks made, of those it needs.
    pub batch_done: u64,
    pub batch_total: u64,
}

struct State {
    queue: VecDeque<Job>,
    making: Option<(Job, i64)>,
    chunks: u64,
    frames: u64,
    media_seconds: f64,
    seconds: f64,
    errors: Vec<String>,
    pause_while_playing: bool,
    threads: usize,
    watch: Option<Arc<Watch>>,
    stop: bool,
    /// This batch's chunks made and needed, and each queued job's still to make (by its
    /// key; a job not in it is still to be counted).
    batch_done: u64,
    batch_total: u64,
    left: HashMap<String, u64>,
    /// A fast-tracked ingest: held while it is on.
    fast: Arc<crate::fast_track::FastTrack>,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    gate: Gate,
    registry: Arc<Registry>,
}

pub struct Maker {
    shared: Arc<Shared>,
    threads: Vec<JoinHandle<()>>,
}

impl Maker {
    pub fn start(registry: Arc<Registry>, fast: Arc<crate::fast_track::FastTrack>) -> Result<Maker> {
        let shared = Arc::new(Shared {
            state: Mutex::new(State {
                queue: VecDeque::new(),
                making: None,
                chunks: 0,
                frames: 0,
                media_seconds: 0.0,
                seconds: 0.0,
                errors: Vec::new(),
                pause_while_playing: true,
                threads: 4,
                watch: None,
                stop: false,
                batch_done: 0,
                batch_total: 0,
                left: HashMap::new(),
                fast,
            }),
            wake: Condvar::new(),
            gate: Gate::default(),
            registry,
        });
        let (s1, s2) = (shared.clone(), shared.clone());
        let threads = vec![
            std::thread::Builder::new().name("proxy-maker".into()).spawn(move || work(&s1))?,
            std::thread::Builder::new().name("proxy-gate".into()).spawn(move || govern(&s2))?,
        ];
        Ok(Maker { shared, threads })
    }

    /// Queue clips to make; a clip already queued gets the new kinds added.
    pub fn add(&self, jobs: Vec<Job>) {
        let mut st = self.shared.state.lock().unwrap();
        for j in jobs {
            match st.queue.iter_mut().find(|q| q.library == j.library && q.media == j.media) {
                Some(q) => {
                    let key = q.key();
                    let mut more = false;
                    for s in j.specs {
                        if !q.specs.contains(&s) {
                            q.specs.push(s);
                            more = true;
                        }
                    }
                    // Counted again with its new kinds.
                    if more && let Some(n) = st.left.remove(&key) {
                        st.batch_total -= n;
                    }
                }
                None => st.queue.push_back(j),
            }
        }
        self.shared.wake.notify_all();
    }

    /// Drop queued work for these media keys (all of it if none), stopping the chunk
    /// being made if it is one of them.
    pub fn cancel(&self, keys: &[String]) {
        let mut st = self.shared.state.lock().unwrap();
        let hit = |j: &Job| keys.is_empty() || keys.contains(&j.key());
        let gone: Vec<String> = st.queue.iter().filter(|j| hit(j)).map(Job::key).collect();
        for k in gone {
            if let Some(n) = st.left.remove(&k) {
                st.batch_total -= n;
            }
        }
        st.queue.retain(|j| !hit(j));
        if st.making.as_ref().is_some_and(|(j, _)| hit(j)) {
            self.shared.gate.cancel();
        }
    }

    /// Follow this session's playback: pause for it and make its chunks first.
    pub fn watch(&self, watch: Option<Arc<Watch>>) {
        self.shared.state.lock().unwrap().watch = watch;
        self.shared.wake.notify_all();
    }

    pub fn configure(&self, pause_while_playing: Option<bool>, threads: Option<usize>) {
        let mut st = self.shared.state.lock().unwrap();
        if let Some(p) = pause_while_playing {
            st.pause_while_playing = p;
        }
        if let Some(t) = threads {
            st.threads = t.max(1);
        }
        self.shared.wake.notify_all();
    }

    pub fn status(&self) -> MakerStatus {
        let st = self.shared.state.lock().unwrap();
        MakerStatus {
            queued: st.queue.iter().cloned().collect(),
            making: st.making.clone(),
            paused: self.shared.gate.is_paused(),
            chunks_made: st.chunks,
            frames_made: st.frames,
            speed: if st.seconds > 0.0 { st.media_seconds / st.seconds } else { 0.0 },
            errors: st.errors.clone(),
            pause_while_playing: st.pause_while_playing,
            threads: st.threads,
            batch_done: st.batch_done,
            batch_total: st.batch_total.max(st.batch_done),
        }
    }
}

impl Drop for Maker {
    fn drop(&mut self) {
        self.shared.state.lock().unwrap().stop = true;
        self.shared.gate.cancel();
        self.shared.wake.notify_all();
        for t in self.threads.drain(..) {
            let _ = t.join();
        }
    }
}

/// Whether making should hold off: the picture is moving and that is a reason to, or a
/// fast-tracked ingest wants the processor.
fn held(st: &State) -> bool {
    st.fast.holds() || st.pause_while_playing && st.watch.as_ref().is_some_and(|w| w.moving.load(Ordering::Relaxed))
}

/// Hold FFmpeg still while playback needs the machine, within a few milliseconds of it
/// starting to move.
fn govern(sh: &Shared) {
    loop {
        let st = sh.state.lock().unwrap();
        if st.stop {
            return;
        }
        let hold = held(&st);
        drop(st);
        if hold {
            sh.gate.pause();
        } else if sh.gate.is_paused() {
            sh.gate.resume();
            sh.wake.notify_all();
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// The playhead's frame in each clip of this media playing now.
fn focus(st: &State, job: &Job) -> Vec<i64> {
    let Some(w) = &st.watch else { return Vec::new() };
    let key = job.key();
    w.at.lock().unwrap().iter().filter(|(c, _)| c.key == key).map(|&(_, f)| f).collect()
}

/// Of the chunks missing, the one to make next: under a playhead, then just ahead of it
/// (ahead counts half as far as behind), else the first.
fn next_chunk(missing: &[i64], focus: &[i64]) -> Option<i64> {
    if focus.is_empty() {
        return missing.first().copied();
    }
    missing.iter().copied().min_by_key(|&s| {
        focus
            .iter()
            .map(|&f| {
                if f >= s && f < s + CHUNK {
                    0
                } else if s > f {
                    s - f
                } else {
                    2 * (f - s)
                }
            })
            .min()
            .unwrap_or(i64::MAX)
    })
}

fn work(sh: &Shared) {
    let mut catalogs: HashMap<String, Catalog> = HashMap::new();
    // The clips whose leftover part files were looked for, since the queue was last empty.
    let mut swept: HashSet<String> = HashSet::new();
    loop {
        // Wait for work, and for playback to leave the machine free.
        let (job, focus, threads) = {
            let mut st = sh.state.lock().unwrap();
            loop {
                if st.stop {
                    return;
                }
                if !st.queue.is_empty() && !held(&st) {
                    break;
                }
                // Nothing to make: no library's catalog held open meanwhile (on Windows its
                // folder couldn't be moved); opened again with the next job.
                if st.queue.is_empty() {
                    catalogs.clear();
                    swept.clear();
                }
                st = sh.wake.wait_timeout(st, Duration::from_millis(50)).unwrap().0;
            }
            let job = st.queue[0].clone();
            (job.clone(), focus(&st, &job), st.threads)
        };
        // Every queued job not counted yet: its chunks still to make, added to the batch.
        let uncounted: Vec<Job> = {
            let st = sh.state.lock().unwrap();
            st.queue.iter().filter(|j| !st.left.contains_key(&j.key())).cloned().collect()
        };
        for j in uncounted {
            let n = (|| -> Result<u64> {
                if !catalogs.get(&j.library).is_some_and(Catalog::still_here) {
                    let c = Catalog::open_existing(Path::new(&j.library))?;
                    c.ensure_proxies()?;
                    catalogs.insert(j.library.clone(), c);
                }
                let cat = &catalogs[&j.library];
                let total = cat.indexed(j.media)?.offsets.len() as i64;
                let made: Vec<(Spec, i64)> = cat.chunks(j.media)?.iter().map(|c| (c.spec, c.start)).collect();
                Ok(proxy::chunk_starts(0, total).filter(|&s| j.specs.iter().any(|&p| !made.contains(&(p, s)))).count() as u64)
            })()
            .unwrap_or(0);
            let mut st = sh.state.lock().unwrap();
            let key = j.key();
            if st.queue.iter().any(|q| q.key() == key) && !st.left.contains_key(&key) {
                st.left.insert(key, n);
                st.batch_total += n;
            }
        }
        let step = (|| -> Result<Option<i64>> {
            if !catalogs.get(&job.library).is_some_and(Catalog::still_here) {
                let c = Catalog::open_existing(Path::new(&job.library)).with_context(|| tx!("library {library}", library = job.library))?;
                c.ensure_proxies()?;
                catalogs.insert(job.library.clone(), c);
            }
            if swept.insert(job.key()) {
                // Never a chunk being made (held still while the picture plays, its part file
                // doesn't change, however long).
                let held: Vec<PathBuf> = sh.state.lock().unwrap().making.iter().flat_map(|(j, s)| j.specs.iter().flat_map(|&p| proxy::part_paths(Path::new(&j.library), j.media, p, *s))).collect();
                let n = proxy::clear_parts(Path::new(&job.library), job.media, None, &held, proxy::PART_AGE);
                if n > 0 {
                    eprintln!("proxies: {n} part files left by a maker that stopped removed, of {}", job.key());
                }
            }
            let cat = &catalogs[&job.library];
            let total = cat.indexed(job.media)?.offsets.len() as i64;
            let made: Vec<(Spec, i64)> = cat.chunks(job.media)?.iter().map(|c| (c.spec, c.start)).collect();
            let missing: Vec<i64> = proxy::chunk_starts(0, total).filter(|&s| job.specs.iter().any(|&p| !made.contains(&(p, s)))).collect();
            let Some(start) = next_chunk(&missing, &focus) else { return Ok(None) };
            sh.state.lock().unwrap().making = Some((job.clone(), start));
            let t0 = Instant::now();
            let m = proxy::make_chunk(cat, Path::new(&job.library), job.media, start, &job.specs, threads, Some(&sh.gate))?;
            let spent = t0.elapsed().as_secs_f64();
            if let Some(m) = m {
                let ix = cat.indexed(job.media)?;
                let fps = ix.rate.0 as f64 / ix.rate.1 as f64;
                for c in cat.chunks(job.media)?.iter().filter(|c| c.start == start && m.specs.contains(&c.spec)) {
                    sh.registry.attach(Path::new(&job.library), c);
                }
                let mut st = sh.state.lock().unwrap();
                st.batch_done += 1;
                if let Some(n) = st.left.get_mut(&job.key()) {
                    *n = n.saturating_sub(1);
                }
                st.chunks += 1;
                st.frames += m.frames as u64;
                st.media_seconds += m.frames as f64 / fps;
                st.seconds += spent;
            }
            Ok(Some(start))
        })();
        let mut st = sh.state.lock().unwrap();
        let cancelled = st.making.as_ref().is_some_and(|(j, _)| !st.queue.iter().any(|q| q.key() == j.key()));
        st.making = None;
        match step {
            Ok(Some(_)) => {}
            // Nothing left of it to make.
            Ok(None) => {
                if st.queue.front() == Some(&job) {
                    st.queue.pop_front();
                    if let Some(n) = st.left.remove(&job.key()) {
                        st.batch_total -= n;
                    }
                }
            }
            Err(_) if cancelled || st.stop => {}
            Err(e) => {
                st.errors.push(format!("{}: {e:#}", job.key()));
                if st.errors.len() > 20 {
                    st.errors.remove(0);
                }
                st.queue.retain(|q| q.key() != job.key());
                if let Some(n) = st.left.remove(&job.key()) {
                    st.batch_total -= n;
                }
            }
        }
        // The batch over: counted afresh from the next.
        if st.queue.is_empty() {
            st.batch_done = 0;
            st.batch_total = 0;
            st.left.clear();
        }
    }
}

/// How long a decode thread takes over one frame of `clip` with `workers` of them
/// decoding at once, as they do playing, in microseconds: the threads' time in decoding
/// over the frames they made. One thread alone, decoding into one buffer again and again,
/// is several times quicker than a thread is beside the others: each has its own frames
/// to write, more than the processor's cache holds between them, and two hardware
/// threads of one core do less than twice one's work. Four cores of eight threads took
/// 8 ms for an HD frame alone and 25 together, and a timeline costed at a quarter of the
/// machine took nearly all of it.
pub fn measure_decode(clip: &Clip, workers: usize) -> Result<f64> {
    let n = clip.frames();
    // Frames spread over the clip; a proxy only where it is made.
    let made: Vec<i64> = (0..n).step_by((n as usize / 64).max(1)).filter(|&f| clip.has(f)).collect();
    anyhow::ensure!(!made.is_empty(), tx!("no frames to measure decoding with"));
    let workers = workers.max(1);
    let together = std::sync::Barrier::new(workers);
    let (made, together) = (&made, &together);
    let each: Vec<Result<(Duration, u32)>> = std::thread::scope(|s| {
        let threads: Vec<_> = (0..workers)
            .map(|t| {
                s.spawn(move || {
                    // The picture alone, an alpha element's decoding not counted.
                    let picture = media::frame::FrameDescriptor { format: clip.descriptor.format.picture(), ..clip.descriptor };
                    let mut packet = Vec::new();
                    let mut out = vec![0u8; clip.descriptor.bytes() as usize];
                    let mut frame = |dec: &mut DnxhrDecoder, k: usize| -> Result<Duration> {
                        let f = made[(made.len() * t / workers + k) % made.len()];
                        clip.read(f, &mut packet)?;
                        let at = Instant::now();
                        dec.decode(Packet { frame: f, data: &packet }, ResolutionLevel::FULL, &mut out)?;
                        Ok(at.elapsed())
                    };
                    // The first decode warms the decoder up; it is not counted. Every
                    // thread comes to the start, a failed one too, or the rest would wait.
                    let warm = DnxhrDecoder::for_codec(clip.codec, picture, 1).map_err(anyhow::Error::from).and_then(|mut dec| frame(&mut dec, 0).map(|_| dec));
                    together.wait();
                    let mut dec = warm?;
                    let (start, mut took, mut frames) = (Instant::now(), Duration::ZERO, 0u32);
                    while frames < MEASURE_FRAMES || start.elapsed() < MEASURE_FOR {
                        took += frame(&mut dec, 1 + frames as usize)?;
                        frames += 1;
                    }
                    Ok((took, frames))
                })
            })
            .collect();
        threads.into_iter().map(|t| t.join().unwrap_or_else(|_| Err(anyhow::anyhow!("a measuring thread stopped")))).collect()  // not text
    });
    let (mut took, mut frames) = (Duration::ZERO, 0u32);
    for r in each {
        let (t, f) = r?;
        took += t;
        frames += f;
    }
    Ok(took.as_secs_f64() * 1e6 / frames as f64)
}

/// A decode measurement lasts this long, and each thread decodes at least this many
/// frames (the largest pictures take longer).
const MEASURE_FOR: Duration = Duration::from_millis(250);
const MEASURE_FRAMES: u32 = 3;

/// One layer as the advice sees it.
#[derive(Clone, Debug)]
pub struct LayerLoad {
    /// The original's size.
    pub original: (u32, u32),
    /// The layer's size on screen now.
    pub screen: (u32, u32),
    /// Its size filling the screen the canvas is shown on: the size one proxy should
    /// cover, so it stays good if the layer is made bigger.
    pub fill: (u32, u32),
    /// One thread's time to decode one frame of the original, microseconds.
    pub cost_us: f64,
    /// Kinds of proxy already made of it, all of its frames.
    pub made: Vec<Spec>,
}

/// What to make for one layer.
#[derive(Clone, Debug, PartialEq)]
pub struct LayerAdvice {
    /// The kind to make, or None: the original plays well enough, or a proxy made covers it.
    pub make: Option<Spec>,
    /// The kind playback would use, None for the original.
    pub plays: Option<Spec>,
    pub reason: String,
}

/// The smallest size of proxy (LB) covering `target` pixels of a `parent`-sized clip:
/// never full size, which saves no decoding.
fn covering(parent: (u32, u32), target: (u32, u32)) -> Option<Spec> {
    Size::ALL
        .iter()
        .rev()
        .filter(|&&s| s != Size::Full)
        .filter_map(|&s| s.dims(parent).ok().map(|d| (s, d)))
        .find(|&(_, (w, h))| w as f64 >= target.0 as f64 * 0.98 && h as f64 >= target.1 as f64 * 0.98)
        .map(|(size, _)| Spec { size, ..Spec::default() })
}

fn pixels(d: (u32, u32)) -> f64 {
    d.0 as f64 * d.1 as f64
}

/// Advice for playing `layers` together on `workers` decode threads at `frame_us` per
/// frame, keeping decoding within `budget` of the threads' time. Nothing when originals
/// fit. Otherwise one size per clip, covering it filling the screen; a smaller one only
/// for a layer shown small, while that is still too much. Returns the advice per layer and the share of
/// the decode threads used with originals and with the advice followed.
pub fn advise(layers: &[LayerLoad], workers: usize, frame_us: f64, budget: f64) -> (Vec<LayerAdvice>, f64, f64) {
    let capacity = workers.max(1) as f64 * frame_us;
    // The cost of a frame of a layer playing `spec`, by pixels; a proxy's LB frames
    // decode a little faster per pixel than most originals, which this leaves as margin.
    let cost = |l: &LayerLoad, spec: Option<Spec>| match spec.and_then(|s| s.size.dims(l.original).ok()) {
        Some(d) => l.cost_us * pixels(d) / pixels(l.original),
        None => l.cost_us,
    };
    // What auto playback would show with what is already made.
    let covers = |l: &LayerLoad, s: Spec| s.size.dims(l.original).is_ok_and(|d| d.0 as f64 >= l.screen.0 as f64 * 0.98 && d.1 as f64 >= l.screen.1 as f64 * 0.98);
    let mut plays: Vec<Option<Spec>> = layers.iter().map(|l| l.made.iter().copied().filter(|&s| covers(l, s)).min_by_key(|s| s.size.divisor() as i64 * -1)).collect();
    let load = |plays: &[Option<Spec>]| layers.iter().zip(plays).map(|(l, &p)| cost(l, p)).sum::<f64>() / capacity;
    let originals = layers.iter().map(|l| l.cost_us).sum::<f64>() / capacity;
    let mut make: Vec<Option<Spec>> = vec![None; layers.len()];
    let mut reasons: Vec<String> = vec![String::new(); layers.len()];
    // Heaviest layers first.
    let mut order: Vec<usize> = (0..layers.len()).collect();
    order.sort_by(|&a, &b| cost(&layers[b], plays[b]).total_cmp(&cost(&layers[a], plays[a])));
    // Over budget, every layer gets the default size where it saves decoding: it covers
    // the layer filling the screen, so it costs nothing seen. Then a smaller size, layer by
    // layer, only while still over.
    let over = load(&plays) > budget;
    for pass in 0..2 {
        for &i in &order {
            if !over || (pass == 1 && load(&plays) <= budget) {
                break;
            }
            let l = &layers[i];
            let target = if pass == 0 { l.fill } else { l.screen };
            let Some(spec) = covering(l.original, target) else { continue };
            if cost(l, Some(spec)) >= cost(l, plays[i]) {
                continue;
            }
            if !l.made.contains(&spec) {
                make[i] = Some(spec);
            }
            plays[i] = Some(spec);
            reasons[i] = if pass == 0 {
                format!("{spec} covers it filling the screen ({}x{})", target.0, target.1)
            } else {
                format!("shown at {}x{}, {spec} is enough and the default size was still too much", target.0, target.1)
            };
        }
    }
    let after = load(&plays);
    let advice = layers
        .iter()
        .enumerate()
        .map(|(i, l)| LayerAdvice {
            make: make[i],
            plays: plays[i],
            reason: if !reasons[i].is_empty() {
                reasons[i].clone()
            } else if plays[i].is_some() {
                format!("{} made already covers it", plays[i].unwrap())
            } else if after > budget {
                format!("too much to decode, but at {}x{} on screen only a full-size proxy would cover it, which decodes no faster", l.screen.0, l.screen.1)
            } else {
                format!("the original plays: {:.0} ms of a decode thread a frame", l.cost_us / 1000.0)
            },
        })
        .collect();
    (advice, originals, after)
}

/// What playback may use of this machine, for auto's choice of proxies.
#[derive(Clone, Copy, Debug)]
pub struct Budget {
    pub workers: usize,
    /// One frame interval of the sequence, microseconds.
    pub frame_us: f64,
    /// The share of the decode threads' time.
    pub decode: f64,
    /// Copying frames to the GPU: bytes a microsecond (MB/s), as measured while playing.
    pub copy_bytes_per_us: f64,
    /// The share of a frame interval one layer's copy may take (each layer has its own
    /// upload thread), and all layers' copies together (they share memory bandwidth).
    pub copy_layer: f64,
    pub copy_total: f64,
}

/// One layer of a moment of the timeline as the budget sees it.
#[derive(Clone, Debug)]
pub struct Shown {
    pub original: (u32, u32),
    /// One decoded frame of the original, bytes.
    pub bytes: u64,
    /// One thread's time to decode one frame of the original, microseconds.
    pub cost_us: f64,
    /// The layer's size on screen, and filling the screen.
    pub screen: (u32, u32),
    pub fill: (u32, u32),
    /// Proxies made of it.
    pub made: Vec<Made>,
}

/// One kind of proxy made of a layer's original.
#[derive(Clone, Debug)]
pub struct Made {
    pub spec: Spec,
    pub size: (u32, u32),
    /// One decoded frame, bytes.
    pub bytes: u64,
    /// One thread's time to decode one frame, microseconds: measured, since LB decodes
    /// several times faster per pixel than most originals.
    pub cost_us: f64,
}

/// Auto's choice for one moment: per layer the proxy it must play from at most (None:
/// whatever coverage picks, originals when parked), and a kind to make where none made
/// is small enough; with the loads before and after.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Needs {
    pub floor: Vec<Option<Spec>>,
    pub make: Vec<Option<Spec>>,
    /// Share of the decode threads, the worst layer's copy and all copies, playing
    /// originals (`before`) and with the floors (`after`).
    pub before: [f64; 3],
    pub after: [f64; 3],
}

impl Needs {
    pub fn fits(load: [f64; 3], b: &Budget) -> bool {
        load[0] <= b.decode && load[1] <= b.copy_layer && load[2] <= b.copy_total
    }
}

/// Which proxies keep one moment of the timeline within `b`. If its originals fit,
/// nothing. Otherwise layers start from what covers them on screen (a proxy made, else
/// the original), a layer whose own copy is too slow moves down, then the heaviest layer
/// that can go smaller does, until the moment fits; the proxies chosen are held when
/// parked too. A layer still too heavy with nothing smaller made gets a kind to make.
pub fn needs(layers: &[Shown], b: &Budget) -> Needs {
    let n = layers.len();
    let capacity = b.workers.max(1) as f64 * b.frame_us;
    // A choice is an index into `made`, or None for the original.
    let decode = |l: &Shown, c: Option<usize>| c.map_or(l.cost_us, |k| l.made[k].cost_us);
    let copy = |l: &Shown, c: Option<usize>| c.map_or(l.bytes, |k| l.made[k].bytes) as f64 / b.copy_bytes_per_us / b.frame_us;
    let load = |cs: &[Option<usize>]| {
        let d = layers.iter().zip(cs).map(|(l, &c)| decode(l, c)).sum::<f64>() / capacity;
        let worst = layers.iter().zip(cs).map(|(l, &c)| copy(l, c)).fold(0.0, f64::max);
        let total = layers.iter().zip(cs).map(|(l, &c)| copy(l, c)).sum::<f64>();
        [d, worst, total]
    };
    let originals = vec![None; n];
    let before = load(&originals);
    if Needs::fits(before, b) {
        return Needs { floor: vec![None; n], make: vec![None; n], before, after: before };
    }
    let covers = |l: &Shown, d: (u32, u32)| d.0 as f64 >= l.screen.0 as f64 * 0.98 && d.1 as f64 >= l.screen.1 as f64 * 0.98;
    // Smaller made proxies than choice `c`, biggest first.
    let smaller = |l: &Shown, c: Option<usize>| {
        let limit = c.map_or(pixels(l.original), |k| pixels(l.made[k].size));
        let mut ks: Vec<usize> = (0..l.made.len()).filter(|&k| pixels(l.made[k].size) < limit).collect();
        ks.sort_by(|&a, &b2| pixels(l.made[b2].size).total_cmp(&pixels(l.made[a].size)));
        ks
    };
    // What coverage shows: the smallest proxy covering the layer, else the original.
    let mut cs: Vec<Option<usize>> = layers.iter().map(|l| smaller(l, None).into_iter().filter(|&k| covers(l, l.made[k].size)).last()).collect();
    let mut make: Vec<Option<Spec>> = vec![None; n];
    // A layer whose own copy is too slow moves down until it fits.
    for (i, l) in layers.iter().enumerate() {
        while copy(l, cs[i]) > b.copy_layer {
            match smaller(l, cs[i]).first() {
                Some(&k) => cs[i] = Some(k),
                None => break,
            }
        }
    }
    // Then the heaviest layer that can go smaller, until the whole moment fits.
    while !Needs::fits(load(&cs), b) {
        let share = |i: usize| decode(&layers[i], cs[i]) / capacity + copy(&layers[i], cs[i]);
        let Some(i) = (0..n).filter(|&i| !smaller(&layers[i], cs[i]).is_empty()).max_by(|&a, &c| share(a).total_cmp(&share(c))) else { break };
        cs[i] = smaller(&layers[i], cs[i]).first().copied();
    }
    let after = load(&cs);
    // Still over: what to make for the layers with nothing smaller made, or one whose
    // own copy is still too slow.
    for (i, l) in layers.iter().enumerate() {
        if smaller(l, cs[i]).is_empty() && (!Needs::fits(after, b) || copy(l, cs[i]) > b.copy_layer) {
            let have = cs[i].map(|k| l.made[k].spec.size.divisor()).unwrap_or(1);
            make[i] = covering(l.original, l.fill)
                .filter(|s| s.size.divisor() > have)
                .or_else(|| Size::ALL.into_iter().filter(|z| z.divisor() > have && z.dims(l.original).is_ok()).map(|size| Spec { size, ..Spec::default() }).next());
        }
    }
    Needs { floor: layers.iter().zip(&cs).map(|(l, c)| c.map(|k| l.made[k].spec)).collect(), make, before, after }
}

/// One layer of a moment as the read rule sees it: where its original is read from,
/// how much it reads a frame, whether it plays from it as the budget leaves it, and the
/// proxies made of it (kind, pixels).
#[derive(Clone, Debug)]
pub struct Read {
    pub location: Option<usize>,
    pub file_bytes: f64,
    pub on_original: bool,
    pub made: Vec<(Spec, u64)>,
}

/// Share of a location's read speed the originals read from it may take.
pub const READ_BUDGET: f64 = 0.8;

/// Which layers of one moment go to a proxy because their location can't read their
/// originals fast enough: per location (`bytes_per_us`, its measured speed), the layers
/// reading originals there, heaviest first, move to their biggest proxy made until what
/// is left fits; one with no proxy made gets half to make. Floors, then kinds to make.
pub fn read_needs(layers: &[Read], bytes_per_us: &[Option<f64>], frame_us: f64) -> (Vec<Option<Spec>>, Vec<Option<Spec>>) {
    let n = layers.len();
    let (mut floor, mut make) = (vec![None; n], vec![None; n]);
    for (loc, speed) in bytes_per_us.iter().enumerate() {
        let Some(speed) = *speed else { continue };
        let mut on: Vec<usize> = (0..n).filter(|&i| layers[i].on_original && layers[i].location == Some(loc)).collect();
        let mut need: f64 = on.iter().map(|&i| layers[i].file_bytes).sum::<f64>() / frame_us;
        on.sort_by(|&a, &b| layers[b].file_bytes.total_cmp(&layers[a].file_bytes));
        for i in on {
            if need <= speed * READ_BUDGET {
                break;
            }
            match layers[i].made.iter().max_by_key(|m| m.1) {
                Some(m) => {
                    floor[i] = Some(m.0);
                    need -= layers[i].file_bytes / frame_us;
                }
                None => make[i] = Some(Spec { size: Size::Half, profile: Profile::Lb }),
            }
        }
    }
    (floor, make)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_slow_location_moves_its_heaviest_originals_to_proxies() {
        let q: Spec = "quarter".parse().unwrap();
        let h: Spec = "half".parse().unwrap();
        // 24 fps; a 1 MB and a 4 MB frame from location 0 (100 MB/s: 120 MB/s needed),
        // and a 4 MB frame from fast location 1.
        let frame_us = 41_666.0;
        let l = |loc, mb: f64, made: Vec<(Spec, u64)>| Read { location: Some(loc), file_bytes: mb * 1e6, on_original: true, made };
        let layers = [l(0, 1.0, vec![(q, 100)]), l(0, 4.0, vec![(q, 100), (h, 400)]), l(1, 4.0, vec![(q, 100)])];
        let (floor, make) = read_needs(&layers, &[Some(100.0), Some(2000.0)], frame_us);
        assert_eq!(floor, vec![None, Some(h), None], "the heavier one goes to its biggest proxy, enough on its own");
        assert!(make.iter().all(Option::is_none));
        let (floor, make) = read_needs(&[l(0, 4.0, vec![])], &[Some(100.0)], frame_us);
        assert_eq!((floor, make), (vec![None], vec![Some(h)]), "none made: half is asked for");
        let (floor, _) = read_needs(&layers, &[None, None], frame_us);
        assert!(floor.iter().all(Option::is_none), "unmeasured locations hold nothing");
    }

    #[test]
    fn playhead_chunk_first_then_ahead() {
        let missing: Vec<i64> = (0..10).map(|k| k * CHUNK).collect();
        assert_eq!(next_chunk(&missing, &[]), Some(0));
        assert_eq!(next_chunk(&missing, &[5 * CHUNK + 3]), Some(5 * CHUNK));
        let rest: Vec<i64> = missing.iter().copied().filter(|&s| s != 5 * CHUNK).collect();
        // Just ahead beats just behind.
        assert_eq!(next_chunk(&rest, &[5 * CHUNK + 3]), Some(6 * CHUNK));
    }

    fn layer(original: (u32, u32), screen: (u32, u32), fill: (u32, u32), cost_us: f64) -> LayerLoad {
        LayerLoad { original, screen, fill, cost_us, made: Vec::new() }
    }

    const F: f64 = 41_708.0;

    #[test]
    fn hd_alone_needs_nothing() {
        let (a, before, after) = advise(&[layer((1920, 1080), (1920, 1080), (1920, 1080), 12_000.0)], 8, F, 0.6);
        assert_eq!(a[0].make, None);
        assert_eq!(before, after);
    }

    #[test]
    fn uhd_in_an_hd_viewer_gets_half() {
        // Five UHD layers, too much for eight threads; shown in a 1920 viewer.
        let ls: Vec<LayerLoad> = (0..5).map(|_| layer((3840, 2160), (1920, 1080), (1920, 1080), 70_000.0)).collect();
        let (a, before, after) = advise(&ls, 8, F, 0.6);
        assert!(before > 1.0);
        assert!(a.iter().all(|x| x.make.map(|s| s.to_string()) == Some("half-lb".into())), "{a:?}");
        assert!(after <= 0.6, "{after}");
    }

    #[test]
    fn small_layers_get_a_smaller_size_only_when_needed() {
        // Sixteen HD layers in a multicam grid, too much as originals. Filling the screen
        // they would need full size, which saves nothing; shown at 480 wide, quarter does.
        let ls: Vec<LayerLoad> = (0..16).map(|_| layer((1920, 1080), (480, 270), (1920, 1080), 20_000.0)).collect();
        let (a, _, after) = advise(&ls, 8, F, 0.6);
        assert!(a.iter().any(|x| x.make.map(|s| s.to_string()) == Some("quarter-lb".into())), "{a:?}");
        assert!(after <= 0.6, "{after}");
    }

    fn hd(made: &[Size]) -> Shown {
        shown((1920, 1080), 21_000.0, made)
    }

    fn uhd(made: &[Size]) -> Shown {
        shown((3840, 2160), 88_000.0, made)
    }

    /// 10-bit 4:2:2 originals and 8-bit 4:2:2 LB proxies, decoding as measured on an
    /// 8-thread workstation: a UHD half proxy in 6.0 ms, quarter in 1.6 ms.
    fn shown(original: (u32, u32), cost_us: f64, made: &[Size]) -> Shown {
        let bytes = |d: (u32, u32), b: u64| d.0 as u64 * d.1 as u64 * b;
        let lb_us = |d: (u32, u32)| 6_000.0 * pixels(d) / pixels((1920, 1080));
        Shown {
            original,
            bytes: bytes(original, 4),
            cost_us,
            screen: original,
            fill: original,
            made: made
                .iter()
                .map(|&size| {
                    let d = size.dims(original).unwrap();
                    Made { spec: Spec { size, ..Spec::default() }, size: d, bytes: bytes(d, 2), cost_us: lb_us(d) }
                })
                .collect(),
        }
    }

    const TITAN: Budget = Budget { workers: 8, frame_us: 41_708.0, decode: 0.5, copy_bytes_per_us: 1100.0, copy_layer: 0.5, copy_total: 1.0 };

    #[test]
    fn originals_that_fit_keep_playing() {
        let n = needs(&[hd(&[Size::Half]), hd(&[Size::Half])], &TITAN);
        assert_eq!(n.floor, vec![None, None]);
        assert_eq!(n.make, vec![None, None]);
        assert!(Needs::fits(n.after, &TITAN));
    }

    #[test]
    fn one_uhd_layer_is_held_on_a_proxy_by_its_copy() {
        // It decodes within budget (0.26) but its 33 MB copy takes 30 ms of 42.
        let n = needs(&[uhd(&[Size::Half, Size::Quarter])], &TITAN);
        assert!(n.before[0] < TITAN.decode && n.before[1] > TITAN.copy_layer);
        assert_eq!(n.floor, vec![Some(Spec { size: Size::Half, ..Spec::default() })]);
        assert!(Needs::fits(n.after, &TITAN));
    }

    #[test]
    fn a_layer_with_nothing_made_is_told_what_to_make() {
        let n = needs(&[uhd(&[])], &TITAN);
        assert_eq!(n.floor, vec![None]);
        assert_eq!(n.make, vec![Some(Spec { size: Size::Half, ..Spec::default() })]);
    }

    #[test]
    fn eight_uhd_layers_fit_on_half_proxies() {
        let layers: Vec<Shown> = (0..8).map(|_| uhd(&[Size::Half, Size::Quarter])).collect();
        let n = needs(&layers, &TITAN);
        assert!(Needs::fits(n.after, &TITAN), "{:?}", n.after);
        assert!(n.floor.iter().all(|f| f.is_some_and(|f| f.size == Size::Half)), "{:?}", n.floor);
    }

    #[test]
    fn eight_hd_originals_move_only_the_layers_needed() {
        let layers: Vec<Shown> = (0..8).map(|_| hd(&[Size::Half])).collect();
        let n = needs(&layers, &TITAN);
        assert!(Needs::fits(n.after, &TITAN), "{:?}", n.after);
        // Each move takes a layer from 8.3 MB to 1.0 MB a frame to copy: the fewest
        // that bring all copies within one frame interval.
        let moved = n.floor.iter().filter(|f| f.is_some()).count();
        let copy = |m: usize| ((8 - m) as f64 * 8_294_400.0 + m as f64 * 1_036_800.0) / TITAN.copy_bytes_per_us / TITAN.frame_us;
        assert!(copy(moved) <= TITAN.copy_total && copy(moved - 1) > TITAN.copy_total, "{moved}: {:?}", n.floor);
    }
}
