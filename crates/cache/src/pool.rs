//! Decode thread pool. Two queues: `Now` for frames someone is waiting on (a seek, a
//! scrub, the frame due on screen) and `Ahead` for prefetch. Workers always drain `Now`
//! first. Decoded frames go into the shared RAM cache.

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Condvar, Mutex, MutexGuard, TryLockError};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use decode::{AlphaDecoder, DnxhrDecoder};
use media::codec::{Decoder, Packet, ResolutionLevel};
use media::frame::FrameDescriptor;

use crate::clip::{Clip, ClipId};
use crate::frames::{Frame, FrameCache, Key};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Priority {
    Now,
    Ahead,
}

struct Request {
    clip: Arc<Clip>,
    n: i64,
    queued: Instant,
}

struct State {
    now: VecDeque<Request>,
    ahead: VecDeque<Request>,
    /// Queued or being decoded.
    pending: HashSet<Key>,
    /// Those that couldn't be decoded: why, and when (asked for again, tried again only
    /// after FAILED_REST).
    failed: HashMap<Key, (String, Instant)>,
    cache: FrameCache,
    shutdown: bool,
    /// `Now` requests being decoded.
    urgent_in_flight: usize,
    /// Frames being decoded, by frame and whether urgently: when they were queued and
    /// started. A frame needed while it decodes as prefetch is decoded urgently as well,
    /// and the first to finish is kept.
    decoding: HashMap<(Key, bool), (Instant, Instant)>,
    /// Frames someone was told were missing: their decode is reported when it ends.
    watched: HashSet<Key>,
    /// The frames wanted now, as last asked: an urgent decode of any other is one the
    /// picture has moved on from.
    wanted: HashSet<Key>,
}

struct Shared {
    state: Mutex<State>,
    /// Wakes the workers that take any request; `urgent_work` the urgent-only ones.
    work: Condvar,
    urgent_work: Condvar,
    finished: Condvar,
    /// How many of each kind of worker there are.
    workers: usize,
    urgent_workers: usize,
    decoded: AtomicU64,
    /// Longest wait from asking for an urgent frame to having it, and the longest decode
    /// itself, in microseconds.
    max_urgent_us: AtomicU64,
    max_urgent_decode_us: AtomicU64,
    max_urgent_read_us: AtomicU64,
    /// Workers yet to finish warming up.
    warming: AtomicU64,
    /// Clips every worker should have decoders ready for, and a generation number
    /// bumped each time the list changes.
    warm: Mutex<(u64, Vec<Arc<Clip>>)>,
}

pub struct DecodePool {
    shared: Arc<Shared>,
    workers: Vec<JoinHandle<()>>,
    /// Read-ahead hints, issued off the caller's thread (fadvise can block on a busy disk).
    hints: Mutex<Option<mpsc::Sender<Vec<(Arc<Clip>, i64)>>>>,
    hint_thread: Option<JoinHandle<()>>,
}

/// How many prefetch frames per `want` get a read-ahead hint.
const HINT_AHEAD: usize = 40;

#[derive(Clone, Copy, Debug)]
pub struct PoolConfig {
    pub workers: usize,
    /// Slice threads per frame for prefetch. 1 gives the most throughput.
    pub slice_threads: usize,
    /// Slice threads for a frame someone is waiting on (a `Now` request): more cuts its
    /// latency at some cost in throughput. 0 means one per hardware thread.
    pub urgent_threads: usize,
    /// Extra workers that take only `Now` requests, at normal priority, so a frame
    /// someone is waiting on never queues behind prefetch already being decoded.
    pub urgent_workers: usize,
    pub cache_bytes: u64,
}

impl DecodePool {
    pub fn new(cfg: PoolConfig) -> DecodePool {
        let shared = Arc::new(Shared {
            state: Mutex::new(State {
                now: VecDeque::new(),
                ahead: VecDeque::new(),
                pending: HashSet::new(),
                failed: HashMap::new(),
                cache: FrameCache::new(cfg.cache_bytes),
                shutdown: false,
                urgent_in_flight: 0,
                decoding: HashMap::new(),
                watched: HashSet::new(),
                wanted: HashSet::new(),
            }),
            work: Condvar::new(),
            urgent_work: Condvar::new(),
            finished: Condvar::new(),
            workers: cfg.workers.max(1),
            urgent_workers: cfg.urgent_workers,
            decoded: AtomicU64::new(0),
            max_urgent_us: AtomicU64::new(0),
            max_urgent_decode_us: AtomicU64::new(0),
            max_urgent_read_us: AtomicU64::new(0),
            warming: AtomicU64::new(0),
            warm: Mutex::new((0, Vec::new())),
        });
        let urgent = if cfg.urgent_threads > 0 {
            cfg.urgent_threads
        } else {
            std::thread::available_parallelism().map_or(4, |n| n.get())
        }
        .min(MAX_SLICE_THREADS);
        let mut workers: Vec<JoinHandle<()>> = (0..cfg.workers.max(1))
            .map(|i| {
                let shared = shared.clone();
                std::thread::Builder::new()
                    .name(format!("decode-{i}"))
                    .spawn(move || worker(&shared, cfg.slice_threads.max(1), urgent, false))
                    .expect("spawning decode thread")
            })
            .collect();
        for i in 0..cfg.urgent_workers {
            let shared = shared.clone();
            workers.push(
                std::thread::Builder::new()
                    .name(format!("decode-urgent-{i}"))
                    .spawn(move || worker(&shared, cfg.slice_threads.max(1), urgent, true))
                    .expect("spawning decode thread"),
            );
        }
        let (tx, rx) = mpsc::channel::<Vec<(Arc<Clip>, i64)>>();
        let hint_thread = std::thread::Builder::new()
            .name("read-hints".into())
            .spawn(move || {
                let mut hinted: HashSet<Key> = HashSet::new();
                while let Ok(mut batch) = rx.recv() {
                    // Only the newest want matters.
                    while let Ok(b) = rx.try_recv() {
                        batch = b;
                    }
                    if hinted.len() > 4096 {
                        hinted.clear();
                    }
                    for (c, n) in batch {
                        if hinted.insert((c.id, n)) {
                            c.hint(n);
                        }
                    }
                }
            })
            .expect("spawning hint thread");
        DecodePool { shared, workers, hints: Mutex::new(Some(tx)), hint_thread: Some(hint_thread) }
    }

    /// Ask for frame `n` of `clip` without waiting. A `Now` request for a frame already
    /// queued as `Ahead` moves it to the front.
    pub fn request(&self, clip: &Arc<Clip>, n: i64, priority: Priority) {
        let mut st = self.shared.state.lock().unwrap();
        enqueue(&mut st, clip, n, priority);
        drop(st);
        self.shared.wake_all();
    }

    /// Have every worker make and run its decoders for these clips now, in the
    /// background: a decoder's first frame costs up to twice a normal one (buffers,
    /// threads), which a jump should not pay.
    /// Whether workers are still warming decoders up.
    pub fn warming(&self) -> bool {
        self.shared.warming.load(Ordering::Relaxed) > 0
    }

    pub fn warm(&self, clips: &[Arc<Clip>]) {
        let mut w = self.shared.warm.lock().unwrap();
        self.shared.warming.store(self.workers.len() as u64, Ordering::Relaxed);
        w.0 += 1;
        // A few: each worker warms each one (a decoder made, a frame read). Every clip of
        // a sequence is too many: a feature project's rough cuts (about 1,400 clips) on a machine
        // with 80 workers made a decoder of 80 threads for each clip in each worker and
        // read a frame of each from a NAS in each, past the system's limit on threads.
        w.1 = clips.iter().take(WARM_CLIPS).cloned().collect();
        drop(w);
        self.shared.wake_all();
    }

    /// Ask for several frames at once, so workers see the whole burst together.
    pub fn request_many(&self, frames: &[(&Arc<Clip>, i64)], priority: Priority) {
        let mut st = self.shared.state.lock().unwrap();
        for &(clip, n) in frames {
            enqueue(&mut st, clip, n, priority);
        }
        drop(st);
        self.shared.wake_all();
    }

    /// The frame if it's already decoded.
    pub fn poll(&self, clip: ClipId, n: i64) -> Option<Arc<Frame>> {
        self.shared.state.lock().unwrap().cache.get((clip, n))
    }

    /// The frame if it's already decoded and the pool can be asked by `by`.
    pub fn poll_by(&self, clip: ClipId, n: i64, by: Instant) -> Option<Arc<Frame>> {
        self.lock_by(by)?.cache.get((clip, n))
    }

    /// The state lock, if had by `by`. A refresh must not wait on a worker put off the
    /// CPU while it holds the lock: workers run at a raised nice level, and Linux lends
    /// no ordinary lock's holder the priority of a thread waiting for it.
    fn lock_by(&self, by: Instant) -> Option<MutexGuard<'_, State>> {
        let mut tries = 0;
        loop {
            match self.shared.state.try_lock() {
                Ok(st) => return Some(st),
                Err(TryLockError::Poisoned(e)) => panic!("{e}"),
                Err(TryLockError::WouldBlock) => {}
            }
            if Instant::now() >= by {
                return None;
            }
            // Held for microseconds as a rule; longer only when its holder was put off.
            tries += 1;
            if tries < 50 {
                std::thread::yield_now();
            } else {
                std::thread::sleep(Duration::from_micros(50));
            }
        }
    }

    /// Decode frame `n` now if needed and wait for it.
    pub fn get(&self, clip: &Arc<Clip>, n: i64) -> Result<Arc<Frame>, String> {
        let key = (clip.id, n);
        let mut st = self.shared.state.lock().unwrap();
        st.failed.remove(&key);
        st.wanted.insert(key);
        enqueue(&mut st, clip, n, Priority::Now);
        self.shared.wake_all();
        loop {
            if let Some(f) = st.cache.get(key) {
                return Ok(f);
            }
            if let Some((e, _)) = st.failed.get(&key) {
                return Err(e.clone());
            }
            st = self.shared.finished.wait(st).unwrap();
        }
    }

    /// Decode frame `n` now if needed and wait for it, but no longer than `timeout`.
    /// The request stays queued if the wait runs out, so a later `poll` can pick it up;
    /// the pool not to be had in that time, nothing is asked.
    pub fn wait_for(&self, clip: &Arc<Clip>, n: i64, timeout: Duration) -> Option<Arc<Frame>> {
        let key = (clip.id, n);
        let deadline = Instant::now() + timeout;
        let mut st = self.lock_by(deadline)?;
        st.wanted.insert(key);
        enqueue(&mut st, clip, n, Priority::Now);
        self.shared.wake_all();
        loop {
            if let Some(f) = st.cache.get(key) {
                return Some(f);
            }
            if st.failed.contains_key(&key) {
                return None;
            }
            let now = Instant::now();
            if now >= deadline {
                return None;
            }
            st = self.shared.finished.wait_timeout(st, deadline - now).unwrap().0;
        }
    }

    /// Wait for frame `n` to be decoded, without asking for it (it should already be
    /// queued), up to `timeout`.
    pub fn wait_ready(&self, clip: &Arc<Clip>, n: i64, timeout: Duration) -> Option<Arc<Frame>> {
        let key = (clip.id, n);
        let deadline = Instant::now() + timeout;
        let mut st = self.lock_by(deadline)?;
        loop {
            if let Some(f) = st.cache.get(key) {
                return Some(f);
            }
            if st.failed.contains_key(&key) {
                return None;
            }
            let now = Instant::now();
            if now >= deadline {
                return None;
            }
            st = self.shared.finished.wait_timeout(st, deadline - now).unwrap().0;
        }
    }

    /// Where frame `n` of `clip` stands, in words, for reporting a late frame. Its decode
    /// time is reported to stderr when it ends.
    pub fn describe(&self, clip: ClipId, n: i64) -> String {
        let key = (clip, n);
        let mut st = self.shared.state.lock().unwrap();
        let ms = |t: Instant| t.elapsed().as_secs_f64() * 1e3;
        let place = |q: &VecDeque<Request>| q.iter().position(|r| r.clip.id == clip && r.n == n).map(|i| (i, ms(q[i].queued)));
        let busy = st.decoding.len();
        let decoding = |urgent: bool| st.decoding.get(&(key, urgent)).map(|&(queued, started)| (queued, started, urgent));
        let state = if st.cache.contains(key) {
            "decoded".to_string()
        } else if let Some((queued, started, urgent)) = decoding(true).or_else(|| decoding(false)) {
            let kind = if urgent { "urgently" } else { "as prefetch" };
            let also = if urgent && decoding(false).is_some() { " (and as prefetch)" } else { "" };
            format!("decoding {kind}{also} for {:.1} ms after {:.1} ms queued", ms(started), ms(queued) - ms(started))
        } else if let Some((i, age)) = place(&st.now) {
            format!("queued urgent #{i} of {} for {age:.1} ms", st.now.len())
        } else if let Some((i, age)) = place(&st.ahead) {
            format!("queued prefetch #{i} of {} for {age:.1} ms", st.ahead.len())
        } else if st.failed.contains_key(&key) {
            "failed".to_string()
        } else {
            "not requested".to_string()
        };
        if !st.cache.contains(key) {
            st.watched.insert(key);
        }
        format!("{state}; {busy} decoding, {} urgent", st.urgent_in_flight)
    }

    /// Forget queued prefetch, for when the playhead jumps.
    pub fn cancel_ahead(&self) {
        let mut st = self.shared.state.lock().unwrap();
        let dropped: Vec<Key> = st.ahead.drain(..).map(|r| (r.clip.id, r.n)).collect();
        for k in dropped {
            st.pending.remove(&k);
        }
    }

    /// Replace everything queued with exactly these requests: `now` first, then `ahead`
    /// in order. Frames already being decoded carry on. A caller that states its whole
    /// want every refresh never leaves stale requests queued, so a decoder that falls
    /// behind skips frames that have gone by instead of decoding them anyway.
    /// `hint`: also ask the kernel to start reading the first prefetch frames. Worth it
    /// during playback; when parked or scrubbing it would queue disk reads ahead of the
    /// next jump's.
    ///
    /// Called every refresh with mostly the same frames, so only work that is new wakes
    /// workers, one each: waking them all every refresh, on a busy machine, hands them the
    /// caller's CPU and the caller (the render thread) waits its turn behind them.
    ///
    /// The lock not had by `by`, nothing is asked and false is said: the next refresh
    /// states it all again.
    pub fn want(&self, now: &[(&Arc<Clip>, i64)], ahead: &[(&Arc<Clip>, i64)], hint: bool, by: Instant) -> bool {
        let Some(mut guard) = self.lock_by(by) else { return false };
        let st = &mut *guard;
        let was_now: HashSet<Key> = st.now.iter().map(|r| (r.clip.id, r.n)).collect();
        let was_queued: HashSet<Key> = st.ahead.iter().map(|r| (r.clip.id, r.n)).chain(was_now.iter().copied()).collect();
        for r in st.now.drain(..).chain(st.ahead.drain(..)) {
            let key = (r.clip.id, r.n);
            if !in_flight(&st.decoding, key) {
                st.pending.remove(&key);
            }
        }
        st.wanted = now.iter().map(|&(c, n)| (c.id, n)).collect();
        for &(c, n) in now {
            enqueue(st, c, n, Priority::Now);
        }
        for &(c, n) in ahead {
            enqueue(st, c, n, Priority::Ahead);
        }
        let hint: Vec<(Arc<Clip>, i64)> = if !hint {
            Vec::new()
        } else {
            ahead
                .iter().filter(|&&(c, n)| !st.cache.contains((c.id, n))).take(HINT_AHEAD).map(|&(c, n)| (c.clone(), n)).collect()
        };
        let new_now = st.now.iter().filter(|r| !was_now.contains(&(r.clip.id, r.n))).count();
        let new_ahead = st.ahead.iter().filter(|r| !was_queued.contains(&(r.clip.id, r.n))).count();
        drop(guard);
        // Urgent frames go to whichever kind of worker is free first; prefetch only to the
        // workers that take it.
        for _ in 0..new_now.min(self.shared.urgent_workers) {
            self.shared.urgent_work.notify_one();
        }
        for _ in 0..(new_now + new_ahead).min(self.shared.workers) {
            self.shared.work.notify_one();
        }
        if !hint.is_empty()
            && let Some(tx) = &*self.hints.lock().unwrap()
        {
            let _ = tx.send(hint);
        }
        true
    }

    /// Forget queued prefetch and every decoded frame, so the next requests start cold.
    pub fn clear_cache(&self) {
        let mut st = self.shared.state.lock().unwrap();
        let dropped: Vec<Key> = st.ahead.drain(..).map(|r| (r.clip.id, r.n)).collect();
        for k in dropped {
            st.pending.remove(&k);
        }
        st.failed.clear();
        let frames = st.cache.clear();
        // Every frame freed takes a while, and the render thread wants this lock each
        // refresh: they go after it is let go.
        drop(st);
        drop(frames);
    }

    pub fn frames_decoded(&self) -> u64 {
        self.shared.decoded.load(Ordering::Relaxed)
    }

    /// (longest request-to-decoded wait, longest decode) for urgent frames, microseconds.
    pub fn urgent_stats(&self) -> (u64, u64, u64) {
        (
            self.shared.max_urgent_us.load(Ordering::Relaxed),
            self.shared.max_urgent_decode_us.load(Ordering::Relaxed),
            self.shared.max_urgent_read_us.load(Ordering::Relaxed),
        )
    }

    pub fn reset_stats(&self) {
        self.shared.max_urgent_us.store(0, Ordering::Relaxed);
        self.shared.max_urgent_decode_us.store(0, Ordering::Relaxed);
        self.shared.max_urgent_read_us.store(0, Ordering::Relaxed);
    }

    pub fn cache_bytes(&self) -> u64 {
        self.shared.state.lock().unwrap().cache.bytes()
    }
}

/// How long a frame that couldn't be decoded is left before it is tried again (`get`
/// tries at once).
const FAILED_REST: Duration = Duration::from_secs(1);

/// How many urgent decodes of frames no longer wanted may be going when another urgent
/// one starts.
const LEFT_BEHIND: usize = 2;

/// Whether another urgent decode may start. A playhead dragged across frames not yet
/// read asks for a new one every refresh, and a read begun can't be taken back: on a
/// drive that takes a tenth of a second for each (a network share read backward, where
/// nothing is read ahead), two dozen went at once, each slowing the rest, and the frame
/// under the pointer came half a second late or more. Past LEFT_BEHIND of them still
/// going, the next waits for one to end, and is then whichever frame is wanted by then.
fn may_start_urgent(decoding: &HashMap<(Key, bool), (Instant, Instant)>, wanted: &HashSet<Key>) -> bool {
    decoding.keys().filter(|(key, urgent)| *urgent && !wanted.contains(key)).count() < LEFT_BEHIND
}

/// Whether frame `key` is being decoded, urgently or as prefetch.
fn in_flight(decoding: &HashMap<(Key, bool), (Instant, Instant)>, key: Key) -> bool {
    decoding.contains_key(&(key, true)) || decoding.contains_key(&(key, false))
}

fn enqueue(st: &mut State, clip: &Arc<Clip>, n: i64, priority: Priority) {
    let key = (clip.id, n);
    if n < 0 || n >= clip.frames() || st.cache.contains(key) {
        return;
    }
    // One that failed is left a while: parked on it, the picture asked for it again every
    // refresh, and it was read and decoded urgently, on every thread, each time.
    if st.failed.get(&key).is_some_and(|(_, at)| at.elapsed() < FAILED_REST) {
        return;
    }
    if st.pending.contains(&key) {
        if priority == Priority::Now {
            if let Some(i) = st.ahead.iter().position(|r| r.clip.id == key.0 && r.n == key.1) {
                let r = st.ahead.remove(i).unwrap();
                st.now.push_back(r);
            } else if st.decoding.contains_key(&(key, false))
                && !st.decoding.contains_key(&(key, true))
                && !st.now.iter().any(|r| r.clip.id == key.0 && r.n == key.1)
            {
                // Needed while it decodes as prefetch, on one slice thread below normal
                // priority: decode it urgently too, on every thread; the first done is kept.
                st.now.push_back(Request { clip: clip.clone(), n, queued: Instant::now() });
            }
        }
        return;
    }
    st.pending.insert(key);
    let r = Request { clip: clip.clone(), n, queued: Instant::now() };
    match priority {
        Priority::Now => st.now.push_back(r),
        Priority::Ahead => st.ahead.push_back(r),
    }
}

/// Decode workers run below normal priority, so when decoding saturates the CPU the
/// threads that must never wait (render, audio, control) still get it.
const WORKER_NICE: i32 = 10;
/// Urgent-only workers sit just below normal: above prefetch, but each urgent frame runs
/// on every hardware thread, and the render and upload threads must still win.
const URGENT_NICE: i32 = 3;

fn worker(shared: &Shared, slice_threads: usize, urgent_threads: usize, urgent_only: bool) {
    // Failure only leaves the default. Slice threads the decoders start later inherit it.
    platform::thread::set_nice(if urgent_only { URGENT_NICE } else { WORKER_NICE });
    let mut decoders = Decoders::default();
    let mut packet = Vec::new();
    let mut warmed = 0u64;
    loop {
        let warm = {
            let w = shared.warm.lock().unwrap();
            (w.0 != warmed).then(|| (w.0, w.1.clone()))
        };
        if let Some((generation, clips)) = warm {
            warmed = generation;
            // Only the urgent decoders, in the urgent workers: prefetch decoders warm up on
            // their own, and nobody is waiting on their first frame. Every worker warming
            // made a decoder of urgent_threads slice threads per clip in each
            // (2,500 threads with 24 workers).
            let threads: &[usize] = if urgent_only { &[urgent_threads] } else { &[] };
            for clip in &clips {
                for &t in threads {
                    let req = Request { clip: clip.clone(), n: clip.frames() / 2, queued: Instant::now() };
                    let _ = decode_one(&mut decoders, &mut packet, &req, t, false);
                }
            }
            let _ = shared.warming.try_update(Ordering::Relaxed, Ordering::Relaxed, |w| w.checked_sub(1));
        }
        let req = {
            let mut st = shared.state.lock().unwrap();
            loop {
                if st.shutdown {
                    return;
                }
                // Every worker takes `Now` requests first. Urgent-only workers exist so one
                // is free even while the others are mid-way through prefetch decodes.
                if may_start_urgent(&st.decoding, &st.wanted)
                    && let Some(r) = st.now.pop_front()
                {
                    if st.cache.contains((r.clip.id, r.n)) || st.decoding.contains_key(&((r.clip.id, r.n), true)) {
                        continue; // done meanwhile, by the prefetch it raced
                    }
                    st.urgent_in_flight += 1;
                    st.decoding.insert(((r.clip.id, r.n), true), (r.queued, Instant::now()));
                    break Some((r, urgent_threads, true));
                }
                // Prefetch waits while a frame someone is waiting on decodes, so that frame
                // gets the whole CPU (hyperthread siblings make priorities alone too weak).
                if !urgent_only
                    && st.urgent_in_flight == 0
                    && st.now.is_empty()
                    && let Some(r) = st.ahead.pop_front()
                {
                    st.decoding.insert(((r.clip.id, r.n), false), (r.queued, Instant::now()));
                    break Some((r, slice_threads, false));
                }
                if shared.warm.lock().unwrap().0 != warmed {
                    break None; // new clips to warm up
                }
                st = if urgent_only { shared.urgent_work.wait(st) } else { shared.work.wait(st) }.unwrap();
            }
        };
        let Some((req, threads, urgent)) = req else { continue };
        let key = (req.clip.id, req.n);
        let started = Instant::now();
        let result = decode_one(&mut decoders, &mut packet, &req, threads, urgent);
        if urgent {
            shared.max_urgent_us.fetch_max(req.queued.elapsed().as_micros() as u64, Ordering::Relaxed);
            shared.max_urgent_decode_us.fetch_max(started.elapsed().as_micros() as u64, Ordering::Relaxed);
            shared.max_urgent_read_us.fetch_max(READ_US.with(|r| r.get()), Ordering::Relaxed);
        }
        // Short, with nothing slow under the lock: the render thread takes it every
        // refresh, and a worker put off the CPU while holding it holds the picture up.
        let mut st = shared.state.lock().unwrap();
        st.decoding.remove(&(key, urgent));
        let raced = in_flight(&st.decoding, key); // the other decode of it still going
        if !raced {
            st.pending.remove(&key);
        }
        let first = !st.cache.contains(key);
        let watched = if first { st.watched.remove(&key) } else { false };
        let mut free_prefetch = false;
        let mut held_back = false;
        if urgent {
            st.urgent_in_flight -= 1;
            free_prefetch = st.urgent_in_flight == 0;
            // One held back for those left behind may start now.
            held_back = !st.now.is_empty();
        }
        if !raced {
            st.wanted.remove(&key);
        }
        let evicted = match result {
            Ok(frame) if first => {
                st.failed.remove(&key);
                shared.decoded.fetch_add(1, Ordering::Relaxed);
                st.cache.insert(Arc::new(frame))
            }
            Ok(_) => Vec::new(), // the other decode of it was first
            Err(_) if raced || !first => Vec::new(), // the other may yet give it
            Err(e) => {
                st.failed.insert(key, (e, Instant::now()));
                Vec::new()
            }
        };
        drop(st);
        shared.finished.notify_all();
        if free_prefetch {
            // Prefetch held back for it may go on: only the workers that take it.
            shared.work.notify_all();
        }
        if held_back {
            shared.urgent_work.notify_one();
            shared.work.notify_one();
        }
        drop(evicted);
        if watched {
            eprintln!(
                "late frame {} of clip {} decoded: queued {:.1} ms, decode {:.1} ms (read {:.1} ms, {:.1} ms of it in the kernel with {} page faults: the rest waiting for the drive), {} slice threads, {}",
                req.n,
                req.clip.id,
                started.duration_since(req.queued).as_secs_f64() * 1e3,
                started.elapsed().as_secs_f64() * 1e3,
                READ_US.with(|r| r.get()) as f64 / 1e3,
                READ_KERNEL.with(|r| r.get()).0 as f64 / 1e3,
                READ_KERNEL.with(|r| r.get()).1,
                threads,
                if urgent { "urgent" } else { "prefetch" },
            );
        }
    }
}

impl Shared {
    fn wake_all(&self) {
        self.work.notify_all();
        self.urgent_work.notify_all();
    }
}

thread_local! {
    /// How long this thread's last frame read took.
    static READ_US: std::cell::Cell<u64> = const { std::cell::Cell::new(0) };
    /// Of the read: the thread's time in the kernel (us) and the page faults it took. Little
    /// of either in a long read is the drive being waited for; much is the kernel's own work.
    static READ_KERNEL: std::cell::Cell<(u64, i64)> = const { std::cell::Cell::new((0, 0)) };
}

/// How many reads for frames nobody waits on yet are at the drive at once.
const AHEAD_READS: usize = 4;

/// The drive, shared out. A drive serves what it was asked in turn, so a frame someone
/// waits on, read behind two dozen read ahead, waited for them all (50 ms on a SATA
/// drive: a seek landing two refreshes late). Reads ahead go a few at a time, and none
/// starts while a waited-on frame is being read.
struct ReadGate {
    /// Reads at the drive now: ahead, and waited on.
    reading: Mutex<(usize, usize)>,
    turn: Condvar,
}

static READ_GATE: ReadGate = ReadGate { reading: Mutex::new((0, 0)), turn: Condvar::new() };

/// A read's turn at the drive, given back when dropped.
struct ReadTurn(bool);

impl ReadTurn {
    fn take(urgent: bool) -> ReadTurn {
        let mut r = READ_GATE.reading.lock().unwrap();
        if urgent {
            r.1 += 1;
        } else {
            while r.1 > 0 || r.0 >= AHEAD_READS {
                r = READ_GATE.turn.wait(r).unwrap();
            }
            r.0 += 1;
        }
        ReadTurn(urgent)
    }
}

impl Drop for ReadTurn {
    fn drop(&mut self) {
        let mut r = READ_GATE.reading.lock().unwrap();
        if self.0 { r.1 -= 1 } else { r.0 -= 1 }
        drop(r);
        READ_GATE.turn.notify_all();
    }
}

fn decode_one(decoders: &mut Decoders, packet: &mut Vec<u8>, req: &Request, slice_threads: usize, urgent: bool) -> Result<Frame, String> {
    let clip = &req.clip;
    if let Some(still) = clip.still_data(req.n) {
        let mut data = crate::frames::take_buffer(still.len());
        data.copy_from_slice(&still);
        return Ok(Frame { clip: clip.id, n: req.n, descriptor: clip.descriptor, data, decoded: Instant::now() });
    }
    let mut data = crate::frames::take_buffer(clip.descriptor.bytes() as usize);
    let descriptor = decoders.decode_in_turn(clip, req.n, slice_threads, packet, &mut data, Some(urgent))?;
    Ok(Frame { clip: clip.id, n: req.n, descriptor, data, decoded: Instant::now() })
}

/// A thread's decoders, kept from frame to frame: one per clip and slice count for its
/// picture, and for its alpha element if it has one.
#[derive(Default)]
pub struct Decoders {
    pictures: HashMap<(ClipId, usize), DnxhrDecoder>,
    alphas: HashMap<(ClipId, usize), (AlphaDecoder, Arc<Vec<u8>>)>,
    /// When each was last used (a count), so the least lately used goes past the limit.
    used: HashMap<(ClipId, usize), u64>,
    uses: u64,
}

/// The decoders a worker keeps open: its slice threads stay with each, so one kept for
/// every clip a long sequence plays ran the engine out of threads.
const KEEP_DECODERS: usize = 6;
/// FFmpeg's advice for its slice threads; DNx has no more slices to share among.
pub const MAX_SLICE_THREADS: usize = 16;
/// The clips a pool warms when a program opens or changes.
const WARM_CLIPS: usize = 8;

impl Decoders {
    /// Decode frame `n` of `clip` (its picture, then its alpha element's plane after it)
    /// into `data`, `clip.descriptor.bytes()` long, reading through `packet`.
    pub fn decode(&mut self, clip: &Clip, n: i64, slice_threads: usize, packet: &mut Vec<u8>, data: &mut [u8]) -> Result<FrameDescriptor, String> {
        self.decode_in_turn(clip, n, slice_threads, packet, data, None)
    }

    /// The same, its reads taking their turn at the drive: `Some(true)` for a frame
    /// someone waits on, `Some(false)` for one read ahead.
    fn decode_in_turn(&mut self, clip: &Clip, n: i64, slice_threads: usize, packet: &mut Vec<u8>, data: &mut [u8], turn: Option<bool>) -> Result<FrameDescriptor, String> {
        // A long-GOP original: the helper decodes it and hands the frame over as it is.
        if clip.is_served() {
            let t = Instant::now();
            clip.serve(n, packet, data).map_err(|e| format!("frame {n} from the long-GOP helper: {e:#}"))?;
            READ_US.with(|r| r.set(t.elapsed().as_micros() as u64));
            return Ok(clip.descriptor);
        }
        let slice_threads = slice_threads.min(MAX_SLICE_THREADS);
        let key = (clip.id, slice_threads);
        self.uses += 1;
        self.used.insert(key, self.uses);
        if !self.pictures.contains_key(&key) && self.pictures.len() >= KEEP_DECODERS {
            // The least lately used goes, and its threads with it.
            if let Some(old) = self.pictures.keys().filter(|k| **k != key).min_by_key(|k| self.used.get(k).copied().unwrap_or(0)).copied() {
                self.pictures.remove(&old);
                self.alphas.remove(&old);
                self.used.remove(&old);
            }
        }
        let dec = match self.pictures.entry(key) {
            std::collections::hash_map::Entry::Occupied(e) => e.into_mut(),
            std::collections::hash_map::Entry::Vacant(v) => {
                // The picture alone: an alpha element's plane is decoded after it.
                let picture = FrameDescriptor { format: clip.descriptor.format.picture(), ..clip.descriptor };
                v.insert(DnxhrDecoder::for_codec(clip.codec, picture, slice_threads).map_err(|e| e.to_string())?)
            }
        };
        let at_drive = turn.map(ReadTurn::take);
        let t = Instant::now();
        let k = platform::thread::kernel_stats();
        let read = clip.read(n, packet);
        drop(at_drive);
        read.map_err(|e| format!("reading frame {n}: {e}"))?;
        READ_US.with(|r| r.set(t.elapsed().as_micros() as u64));
        let k1 = platform::thread::kernel_stats();
        READ_KERNEL.with(|r| r.set((k1.0.saturating_sub(k.0) / 1000, k1.1 - k.1)));
        let picture = dec.decode(Packet { frame: n, data: packet }, ResolutionLevel::FULL, data).map_err(|e| e.to_string())?;
        let format = clip.descriptor.format;
        if !format.has_alpha_plane() {
            return Ok(picture);
        }
        let d = clip.descriptor;
        let at_drive = turn.map(ReadTurn::take);
        let extra = clip.read_alpha(n, packet);
        drop(at_drive);
        let extra = extra.map_err(|e| format!("reading frame {n}'s alpha: {e}"))?;
        // Made again for a proxy chunk configured otherwise.
        if self.alphas.get(&key).is_none_or(|(_, e)| e != &extra) {
            let dec = AlphaDecoder::new(d.width, d.height, format.alpha_ffmpeg(), &extra, slice_threads).map_err(|e| e.to_string())?;
            self.alphas.insert(key, (dec, extra));
        }
        let at = format.picture().frame_bytes(d.width, d.height) as usize;
        self.alphas.get_mut(&key).unwrap().0.decode(n, packet, &mut data[at..]).map_err(|e| e.to_string())?;
        Ok(FrameDescriptor { format, ..picture })
    }
}

impl Drop for DecodePool {
    fn drop(&mut self) {
        self.hints.lock().unwrap().take();
        if let Some(t) = self.hint_thread.take() {
            let _ = t.join();
        }
        self.shared.state.lock().unwrap().shutdown = true;
        self.shared.wake_all();
        for w in self.workers.drain(..) {
            let _ = w.join();
        }
    }
}

#[cfg(test)]
mod left_behind_tests {
    use super::*;

    #[test]
    fn an_urgent_decode_waits_while_two_the_picture_left_are_still_going() {
        let t = Instant::now();
        let mut decoding: HashMap<(Key, bool), (Instant, Instant)> = HashMap::new();
        let wanted: HashSet<Key> = HashSet::from([(7, 100)]);
        assert!(may_start_urgent(&decoding, &wanted), "nothing going");
        // The frame wanted itself, and prefetch, never hold another back.
        decoding.insert(((7, 100), true), (t, t));
        decoding.insert(((7, 90), false), (t, t));
        decoding.insert(((7, 91), false), (t, t));
        decoding.insert(((7, 92), false), (t, t));
        assert!(may_start_urgent(&decoding, &wanted));
        decoding.insert(((7, 120), true), (t, t));
        assert!(may_start_urgent(&decoding, &wanted), "one left behind");
        decoding.insert(((7, 110), true), (t, t));
        assert!(!may_start_urgent(&decoding, &wanted), "two left behind: the next waits");
        decoding.remove(&((7, 120), true));
        assert!(may_start_urgent(&decoding, &wanted), "one ended: it may start");
    }
}
