//! Ingest run by the engine: files and folders added through the API go into their
//! library's queue and are processed by worker threads at the lowest priority (FFmpeg
//! already runs so), each job's progress kept here for status and so the state stream.
//! The catalog stays the record: a job added from the command line is processed too,
//! and an engine stopped part way picks its jobs up again when next asked.
//!
//! The list of jobs is locked only to read or change it, never while a catalog or a file
//! is read: queueing runs on the engine's command thread, and the workers' progress waits
//! on the same lock, so a few hundred files queued with the lock held (a catalog commit
//! each, on the NAS) held every answer for seconds (up to 16 s while 97
//! files were taken in). Many files go into a catalog in one transaction.
//!
//! Fast-tracked (fast_track.rs), the jobs run at normal priority with their pictures
//! decoded on the graphics card, and more of them at once while the processor has
//! cores idle.

use text::tx;
use std::collections::{BTreeSet, HashMap};
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use ingest::catalog::{Catalog, JobRow, JobState};
use ingest::worker::{self, How, Outcome};

use crate::fast_track::{FastTrack, Idle};

/// Fast-tracked, another transcode starts only while this share of the processor or
/// more was idle over the last few seconds, at most one each `EXTRA_EVERY`.
const SPARE: f64 = 0.25;
const EXTRA_EVERY: Duration = Duration::from_secs(10);
/// How long the processor's idle share is measured over.
const IDLE_OVER: Duration = Duration::from_secs(2);

/// One job this engine was asked for, as status shows it.
#[derive(Clone, Debug, PartialEq)]
pub struct JobView {
    pub library: String,
    pub job: i64,
    pub source: String,
    /// waiting (left from an ingest that stopped before, not started until asked: an
    /// Ingest into its library, even of no files, carries on), queued, running, done,
    /// rejected, failed, cancelled.
    pub state: String,
    pub note: String,
    pub seconds: f64,
    /// The media id it became, once done.
    pub media: i64,
    /// How far it has got while running, 0 to 1 (as FFmpeg says; 0 for one indexed in place).
    pub progress: f64,
    /// The time it should take yet, at the speed so far (0 until it has been going a moment).
    pub seconds_left: f64,
    /// State "full" (not begun: no room on its drive): the bytes it was expected to take.
    pub need: u64,
    /// Put into another part of its library when this one's drive was full: that job.
    pub moved_to: Option<(String, i64)>,
    /// Cut at once: its media (`media`) is in, its picture served by the long-GOP helper,
    /// and this job is making its copy (queued or running again), which replaces it.
    pub served: bool,
}

#[derive(Default)]
struct State {
    /// Libraries with work queued.
    libraries: BTreeSet<PathBuf>,
    jobs: Vec<JobView>,
    stop: bool,
    /// Paused: no job is claimed until resumed.
    paused: bool,
    /// Running jobs asked to stop: (library, job).
    stopping: BTreeSet<(String, i64)>,
    /// Media replaced by ingesting again, not yet taken: (library, media).
    replaced: Vec<(String, i64)>,
    /// Workers taking or working on a job now.
    busy: usize,
    /// Fast-tracked: when a worker past the usual ones last started a job, and the
    /// processor's idle share as last measured (and when).
    extra_started: Option<Instant>,
    idle: Option<Idle>,
    idle_share: Option<f64>,
    idle_at: Option<Instant>,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    fast: Arc<FastTrack>,
    /// Workers that always run; the rest only fast-tracked, with cores idle.
    usual: usize,
}

pub struct Ingester {
    shared: Arc<Shared>,
    threads: Vec<JoinHandle<()>>,
}

impl Ingester {
    /// `workers` run gently; fast-tracked, up to half the processor's threads (at most
    /// four, at least `workers`) run while cores are idle.
    pub fn start(workers: usize, fast: Arc<FastTrack>) -> Result<Ingester> {
        let workers = workers.max(1);
        let cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4);
        let most = (cores / 2).clamp(workers, 4.max(workers));
        let shared = Arc::new(Shared { state: Mutex::new(State::default()), wake: Condvar::new(), fast, usual: workers });
        let ffmpeg_threads = (cores / workers).max(1);
        let mut threads = Vec::new();
        for w in 0..most {
            let s = shared.clone();
            threads.push(std::thread::Builder::new().name(format!("ingest-{w}")).spawn(move || work(&s, w, ffmpeg_threads))?);
        }
        Ok(Ingester { shared, threads })
    }

    /// Queue files, or every file under folders, into `library` (made if missing).
    /// Returns the jobs: new ones queued, files already in the catalog as they stand, or
    /// with `again`, queued to be ingested again (one done is replaced, keeping its id).
    /// A file already in one of `others` (the library's other parts, another machine's
    /// say: the same file, by its name and its contents' hash) is the job done there,
    /// unless `again`.
    pub fn add(&self, library: &Path, paths: &[String], again: bool, others: &[PathBuf], copy: bool) -> Result<Vec<JobView>> {
        std::fs::create_dir_all(library).with_context(|| tx!("library {library}", library = library.display()))?;
        let library = platform::paths::canonical(library)?;
        let cat = Catalog::open(&library)?;
        self.recover(&library, &cat)?;
        let mut files = Vec::new();
        for p in paths {
            let p = platform::paths::canonical(Path::new(p)).with_context(|| format!("{p}"))?;
            worker::collect(&p, &library, &mut files)?;
        }
        self.queue(library, cat, files, again, others, copy)
    }

    /// Which of `paths` (files, or folders taken whole) `library` has already, done, in
    /// this part or one of `others`: what an ingest would use as it is unless told to
    /// ingest it again. Nothing is queued.
    pub fn there(&self, library: &Path, paths: &[String], others: &[PathBuf]) -> Result<Vec<String>> {
        if !library.join("catalog.db").exists() && others.is_empty() {
            return Ok(Vec::new());
        }
        let library = platform::paths::canonical(library).unwrap_or_else(|_| library.to_path_buf());
        let mut files = Vec::new();
        for p in paths {
            let p = platform::paths::canonical(Path::new(p)).with_context(|| format!("{p}"))?;
            worker::collect(&p, &library, &mut files)?;
        }
        let before: HashMap<String, JobRow> = if library.join("catalog.db").exists() { Catalog::open(&library)?.jobs()?.into_iter().map(|j| (j.source.clone(), j)).collect() } else { HashMap::new() };
        let others = if files.is_empty() { Vec::new() } else { OtherPart::read(others) };
        let mut out = Vec::new();
        for f in &files {
            let has = match before.get(f.to_string_lossy().as_ref()) {
                Some(j) => j.state == "done",
                None => elsewhere(f, &others)?.is_some(),
            };
            if has {
                out.push(f.to_string_lossy().into_owned());
            }
        }
        Ok(out)
    }

    /// Files put in `library`'s media folder by hand (TakeInMedia), ingested where they
    /// are: what add leaves out, as inside a library.
    pub fn add_strays(&self, library: &Path, files: &[PathBuf]) -> Result<Vec<JobView>> {
        let library = platform::paths::canonical(library)?;
        let cat = Catalog::open(&library)?;
        self.recover(&library, &cat)?;
        let media = library.join("media");
        let files: Vec<PathBuf> = files.iter().filter_map(|f| platform::paths::canonical(f).ok()).filter(|f| f.parent() == Some(media.as_path())).collect();
        self.queue(library, cat, files, false, &[], false)
    }

    /// Jobs an engine stopped part way left running in `library`'s catalog, queued again;
    /// never while this engine's workers run jobs of it (they would be taken twice).
    fn recover(&self, library: &Path, cat: &Catalog) -> Result<()> {
        let lib = library.display().to_string();
        let working = {
            let st = self.shared.state.lock().unwrap();
            st.libraries.contains(library) || st.jobs.iter().any(|v| v.library == lib && v.state == "running")
        };
        if !working {
            cat.recover()?;
        }
        Ok(())
    }

    fn queue(&self, library: PathBuf, cat: Catalog, files: Vec<PathBuf>, again: bool, others: &[PathBuf], copy: bool) -> Result<Vec<JobView>> {
        let lib = library.display().to_string();
        // The catalogs first, read and written with nothing locked.
        let before: HashMap<String, JobRow> = cat.jobs()?.into_iter().map(|j| (j.source.clone(), j)).collect();
        let others = if again || files.is_empty() { Vec::new() } else { OtherPart::read(others) };
        let mut found: HashMap<PathBuf, JobView> = HashMap::new();
        let mut todo = Vec::new();
        for f in &files {
            if !before.contains_key(f.to_string_lossy().as_ref())
                && let Some(view) = elsewhere(f, &others)?
            {
                found.insert(f.clone(), view);
                continue;
            }
            todo.push((f.clone(), again));
        }
        cat.enqueue_all(&todo)?;
        // Each time it is asked: a file queued before to be used where it is, asked for
        // again as a copy before it has gone in, is copied (and the other way).
        cat.set_copy(&todo.iter().map(|(f, _)| f.clone()).collect::<Vec<_>>(), copy)?;
        let rows = cat.jobs()?;
        let after: HashMap<&str, &JobRow> = rows.iter().map(|j| (j.source.as_str(), j)).collect();
        let mut out = Vec::new();
        for f in &files {
            if let Some(v) = found.remove(f) {
                out.push(v);
                continue;
            }
            let j = after.get(f.to_string_lossy().as_ref()).context("a job just queued")?;  // not text
            let done = j.state == "done"; // in the library already: not ingested again
            out.push(JobView {
                library: lib.clone(),
                job: j.id,
                source: j.source.clone(),
                state: j.state.clone(),
                note: j.note.clone().unwrap_or_default(),
                seconds: j.seconds.unwrap_or(0.0),
                media: j.media.unwrap_or(0),
                progress: if done { 1.0 } else { 0.0 },
                seconds_left: 0.0,
                need: 0,
                moved_to: None,
                served: false,
            });
        }
        // Then the list, briefly.
        let mut st = self.shared.state.lock().unwrap();
        for view in &out {
            // A file canceled or failed before and queued again: its old line goes.
            st.jobs.retain(|v| !(v.library == view.library && v.source == view.source && v.job != view.job && matches!(v.state.as_str(), "cancelled" | "failed")));
            match st.jobs.iter_mut().find(|v| v.library == view.library && v.job == view.job) {
                Some(v) => *v = view.clone(),
                None => st.jobs.push(view.clone()),
            }
        }
        // The library's jobs left from before go too (the catalog is the queue the
        // workers take from): every one listed, so it is seen, paused and canceled like
        // the rest, never ingested out of sight (a shoot's 100 files left
        // from an engine stopped part way ran unlisted behind a generated shot).
        for v in st.jobs.iter_mut().filter(|v| v.library == lib && v.state == "waiting") {
            v.state = "queued".into();
        }
        for j in &rows {
            if (j.state == "queued" || j.state == "running") && !st.jobs.iter().any(|v| v.library == lib && v.job == j.id) {
                st.jobs.push(left_over(&lib, j, "queued"));
            }
        }
        st.libraries.insert(library);
        // Fast-tracked, the proxy maker and the rest wait from the asking, not from a
        // worker's taking the first job: a chunk begun in between ran beside the ingest.
        if st.jobs.iter().any(|v| v.library == lib && v.state == "queued") {
            self.shared.fast.worked();
        }
        self.shared.wake.notify_all();
        Ok(out)
    }

    /// Jobs left in `library`'s catalog by an ingest that stopped part way (an engine
    /// stopped, a crash), listed as waiting and not started: an Ingest into the library
    /// (even of no files) carries them on, CancelIngest takes them out. How many there are.
    pub fn waiting(&self, library: &Path) -> Result<usize> {
        let library = platform::paths::canonical(library)?;
        let lib = library.display().to_string();
        let rows = Catalog::open(&library)?.jobs()?;
        let mut st = self.shared.state.lock().unwrap();
        if st.libraries.contains(&library) {
            return Ok(0); // being worked through already: listed as it goes
        }
        let mut n = 0;
        for j in rows {
            if (j.state == "queued" || j.state == "running") && !st.jobs.iter().any(|v| v.library == lib && v.job == j.id) {
                st.jobs.push(left_over(&lib, &j, "waiting"));
                n += 1;
            }
        }
        Ok(n)
    }

    /// Note that job `job` of `library` was put into another part, as `to`.
    pub fn moved(&self, library: &str, job: i64, to: (String, i64)) {
        let mut st = self.shared.state.lock().unwrap();
        if let Some(v) = st.jobs.iter_mut().find(|v| v.library == library && v.job == job) {
            v.state = "moved".into();
            v.note = format!("moved to {}: its drive was full", Path::new(&to.0).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default());
            v.moved_to = Some(to);
        }
    }

    /// Say more of job `job` of `library`, keeping it as it is but no longer "full", so it is
    /// not tried again: "failed".
    pub fn note(&self, library: &str, job: i64, note: &str) {
        let mut st = self.shared.state.lock().unwrap();
        if let Some(v) = st.jobs.iter_mut().find(|v| v.library == library && v.job == job) {
            v.state = "failed".into();
            v.note = note.into();
        }
    }

    /// Add to job `job` of `library`'s note, keeping its state ("in Generated").
    pub fn add_note(&self, library: &str, job: i64, note: &str) {
        let mut st = self.shared.state.lock().unwrap();
        if let Some(v) = st.jobs.iter_mut().find(|v| v.library == library && v.job == job) {
            v.note = if v.note.is_empty() { note.into() } else { format!("{}; {note}", v.note) };
        }
    }

    /// Whether any job is in one of `states`, without copying the list.
    pub fn any_in(&self, states: &[&str]) -> bool {
        self.shared.state.lock().unwrap().jobs.iter().any(|v| states.contains(&v.state.as_str()))
    }

    /// The jobs this engine was asked for, oldest first.
    pub fn jobs(&self) -> Vec<JobView> {
        self.shared.state.lock().unwrap().jobs.clone()
    }

    /// Cancel jobs of this engine's not finished: those of `library` (every library if
    /// None) whose ids are in `jobs` (all if empty). A queued one is taken out of its
    /// queue at once; a running one stops (FFmpeg killed), nothing kept of it. One
    /// ingesting again keeps the media it was to replace. One whose file is in the library
    /// already says so, and as which clip. How many were canceled.
    pub fn cancel(&self, library: Option<&Path>, jobs: &[i64]) -> Result<usize> {
        let lib = library.map(|l| platform::paths::canonical(l).unwrap_or_else(|_| l.to_path_buf()).display().to_string());
        // Which, from the list; then the catalogs, with nothing locked; then the list.
        let chosen: Vec<(String, i64, String, String)> = {
            let st = self.shared.state.lock().unwrap();
            st.jobs
                .iter()
                .filter(|v| lib.as_ref().is_none_or(|l| *l == v.library) && (jobs.is_empty() || jobs.contains(&v.job)))
                .filter(|v| matches!(v.state.as_str(), "waiting" | "queued" | "running"))
                .map(|v| (v.library.clone(), v.job, v.state.clone(), v.source.clone()))
                .collect()
        };
        let mut gone: Vec<(String, i64, String)> = Vec::new();
        let mut stopping = Vec::new();
        // A library at a time: its catalog opened once, its jobs taken out in one go.
        let mut by_library: BTreeSet<String> = BTreeSet::new();
        by_library.extend(chosen.iter().map(|c| c.0.clone()));
        for library in by_library {
            let mine: Vec<&(String, i64, String, String)> = chosen.iter().filter(|c| c.0 == library).collect();
            let cat = Catalog::open(Path::new(&library))?;
            if mine.iter().any(|c| c.2 == "waiting") {
                cat.recover()?; // one left running by a stopped engine is queued, so it can be taken out
            }
            let out_of_queue: Vec<&&(String, i64, String, String)> = mine.iter().filter(|c| c.2 != "running").collect();
            let took = cat.unqueue_all(&out_of_queue.iter().map(|c| c.1).collect::<Vec<_>>())?;
            let sources: Vec<&Path> = out_of_queue.iter().map(|c| Path::new(c.3.as_str())).collect();
            let made = cat.made_of_each(&sources).unwrap_or_else(|_| vec![None; sources.len()]);
            for ((c, took), made) in out_of_queue.iter().zip(took).zip(made) {
                // One waiting from before is out either way; one queued, unless a worker
                // took it just now (then it stops as it goes).
                if took || c.2 == "waiting" {
                    gone.push((library.clone(), c.1, cancelled_said(made)));
                } else {
                    stopping.push((library.clone(), c.1));
                }
            }
            stopping.extend(mine.iter().filter(|c| c.2 == "running").map(|c| (library.clone(), c.1)));
        }
        let n = gone.len() + stopping.len();
        let mut st = self.shared.state.lock().unwrap();
        for (library, job, note) in gone {
            if let Some(v) = st.jobs.iter_mut().find(|v| v.library == library && v.job == job) {
                v.state = "cancelled".into();
                v.note = note;
            }
        }
        st.stopping.extend(stopping);
        Ok(n)
    }

    /// Pause (no job starts; those running finish) or resume.
    pub fn pause(&self, paused: bool) {
        self.shared.state.lock().unwrap().paused = paused;
        self.shared.wake.notify_all();
    }

    pub fn paused(&self) -> bool {
        self.shared.state.lock().unwrap().paused
    }

    /// Media replaced by ingesting again since the last call: (library, media id).
    pub fn take_replaced(&self) -> Vec<(String, i64)> {
        std::mem::take(&mut self.shared.state.lock().unwrap().replaced)
    }

    /// Forget finished jobs, so status lists only what is still to do and what failed.
    /// Forget finished jobs: all of them, or those of `only` ((library folder, job)).
    pub fn clear_finished(&self, only: &[(String, i64)]) {
        self.shared.state.lock().unwrap().jobs.retain(|j| {
            j.state == "queued" || j.state == "running" || j.state == "waiting" || (!only.is_empty() && !only.iter().any(|(l, n)| *l == j.library && *n == j.job))
        });
    }
}

/// What a canceled job says: why, when its file is in the library already (and as which
/// clip), else only that it was canceled.
fn cancelled_note(cat: &Catalog, source: &Path) -> String {
    cancelled_said(cat.made_of(source).ok().flatten())
}

fn cancelled_said(made: Option<(i64, String)>) -> String {
    match made {
        Some((_, name)) => format!("canceled: already in the library as {name}"),
        None => "canceled".into(),
    }
}

impl Drop for Ingester {
    fn drop(&mut self) {
        self.shared.state.lock().unwrap().stop = true;
        self.shared.wake.notify_all();
        for t in self.threads.drain(..) {
            let _ = t.join();
        }
    }
}

/// A job found in the catalog that no one asked this engine for (left from before, or
/// queued from the command line), as status lists it.
fn left_over(library: &str, j: &ingest::catalog::JobRow, state: &str) -> JobView {
    JobView {
        library: library.to_string(),
        job: j.id,
        source: j.source.clone(),
        state: state.into(),
        note: "left from an ingest that stopped before".into(),
        seconds: 0.0,
        media: 0,
        progress: 0.0,
        seconds_left: 0.0,
        need: 0,
        moved_to: None,
        served: false,
    }
}

fn set(shared: &Shared, library: &Path, job: i64, f: impl FnOnce(&mut JobView)) {
    let lib = library.display().to_string();
    let mut st = shared.state.lock().unwrap();
    if let Some(v) = st.jobs.iter_mut().find(|v| v.library == lib && v.job == job) {
        f(v);
    }
}

/// Whether worker `w` takes a job now: the usual ones always; the rest only
/// fast-tracked, while the processor has had cores idle, one more at a time.
fn may_take(shared: &Shared, st: &mut State, w: usize) -> bool {
    if w < shared.usual {
        return true;
    }
    if !shared.fast.on() {
        return false;
    }
    let now = Instant::now();
    if st.idle_at.is_none_or(|t| now - t >= IDLE_OVER) {
        st.idle_share = st.idle.get_or_insert_with(Idle::new).sample();
        st.idle_at = Some(now);
    }
    let spare = st.idle_share.is_some_and(|x| x >= SPARE);
    if spare && st.extra_started.is_none_or(|t| now - t >= EXTRA_EVERY) {
        st.extra_started = Some(now);
        // Measured afresh before another starts: this one takes its share first.
        st.idle_share = None;
        st.idle_at = None;
        return true;
    }
    false
}

/// Whether `e` is a catalog busy with another's work (SQLite's busy or locked), not one
/// gone or unreadable.
fn held_up(e: &anyhow::Error) -> bool {
    use rusqlite::ErrorCode::{DatabaseBusy, DatabaseLocked};
    e.chain().any(|c| c.downcast_ref::<rusqlite::Error>().is_some_and(|r| matches!(r.sqlite_error_code(), Some(DatabaseBusy | DatabaseLocked))))
}

fn work(shared: &Shared, w: usize, ffmpeg_threads: usize) {
    loop {
        let libraries: Vec<PathBuf> = {
            let mut st = shared.state.lock().unwrap();
            loop {
                while (st.libraries.is_empty() || st.paused) && !st.stop {
                    st = shared.wake.wait(st).unwrap();
                }
                if st.stop {
                    return;
                }
                if may_take(shared, &mut st, w) {
                    break;
                }
                // A worker past the usual ones: asked again in a while.
                st = shared.wake.wait_timeout(st, Duration::from_millis(500)).unwrap().0;
            }
            st.libraries.iter().cloned().collect()
        };
        let mut did = false;
        for lib in libraries {
            if shared.state.lock().unwrap().paused {
                break;
            }
            // Counted busy before it claims, so no other finds the queues empty and
            // nothing running while this one is about to start the last job.
            shared.state.lock().unwrap().busy += 1;
            // Only where the library still is: moved or deleted since its last job, it is
            // not made again, empty, where it was.
            let claimed = Catalog::open_existing(&lib).and_then(|cat| Ok((cat.claim()?, cat)));
            let (job, cat) = match claimed {
                Ok((Some(j), cat)) => (j, cat),
                Ok((None, _)) => {
                    let mut st = shared.state.lock().unwrap();
                    st.busy -= 1;
                    st.libraries.remove(&lib);
                    continue;
                }
                Err(e) => {
                    eprintln!("ingest into {}: {e:#}", lib.display());
                    let mut st = shared.state.lock().unwrap();
                    st.busy -= 1;
                    // A catalog busy for longer than it is waited for (its drive held up by
                    // other work, say) keeps its jobs: it is asked again.
                    if !held_up(&e) {
                        st.libraries.remove(&lib);
                    }
                    continue;
                }
            };
            did = true;
            shared.fast.worked();
            {
                // Taken from the catalog with no listing (queued from the command line, say):
                // listed now, so it is seen and can be stopped.
                let l = lib.display().to_string();
                let mut st = shared.state.lock().unwrap();
                if !st.jobs.iter().any(|v| v.library == l && v.job == job.id) {
                    let row = ingest::catalog::JobRow { id: job.id, state: "running".into(), source: job.source.display().to_string(), note: None, seconds: None, media: None };
                    let mut v = left_over(&l, &row, "running");
                    v.note = String::new();
                    st.jobs.push(v);
                }
            }
            set(shared, &lib, job.id, |v| v.state = "running".into());
            let t0 = Instant::now();
            let progress = |p: f64| {
                let gone = t0.elapsed().as_secs_f64();
                set(shared, &lib, job.id, |v| {
                    v.progress = p;
                    v.seconds_left = if p > 0.01 && gone > 1.0 { gone * (1.0 - p) / p } else { 0.0 };
                });
            };
            let me = (lib.display().to_string(), job.id);
            let stop = || shared.state.lock().unwrap().stopping.contains(&me);
            let how = How { threads: ffmpeg_threads, fast: shared.fast.on() };
            // On a thread of its own: gently, at the lowest priority (and so FFmpeg and
            // everything it starts); fast-tracked, at the engine's own. A thread's
            // priority can be lowered but never raised again, so each job starts afresh.
            let (outcome, cat) = std::thread::scope(|s| {
                let (lib, job, progress, stop) = (&lib, &job, &progress, &stop);
                s.spawn(move || {
                    if !how.fast {
                        platform::thread::set_nice(19);
                    }
                    let o = worker::process(&cat, lib, job, how, progress, stop);
                    (o, Some(cat))
                })
                .join()
                .unwrap_or_else(|_| (Outcome::Failed("the ingest worker stopped unexpectedly".into()), None))
            });
            let cat = match cat.map(Ok).unwrap_or_else(|| Catalog::open_existing(&lib)) {
                Ok(c) => c,
                Err(e) => {
                    eprintln!("ingest job {}: {e:#}", job.id);
                    let mut st = shared.state.lock().unwrap();
                    st.busy -= 1;
                    st.stopping.remove(&me);
                    continue;
                }
            };
            let secs = t0.elapsed().as_secs_f64();
            if matches!(outcome, Outcome::Cancelled) {
                if let Err(e) = cat.stopped(job.id) {
                    eprintln!("ingest job {}: {e:#}", job.id);
                }
                let note = if job.replaces.is_some() { "ingesting again canceled: the one there kept".into() } else { cancelled_note(&cat, &job.source) };
                let mut st = shared.state.lock().unwrap();
                st.stopping.remove(&me);
                st.busy -= 1;
                if let Some(v) = st.jobs.iter_mut().find(|v| v.library == me.0 && v.job == job.id) {
                    v.state = "cancelled".into();
                    v.note = note;
                    v.seconds = secs;
                    v.seconds_left = 0.0;
                }
                continue;
            }
            let failed_again = job.replaces.is_some() && !matches!(outcome, Outcome::Done { .. });
            let full = match &outcome {
                Outcome::Full { need, .. } => Some(*need),
                _ => None,
            };
            let (state, note, media) = worker::ending(&job, outcome);
            if let Err(e) = cat.finish(job.id, state, note.as_deref(), media, secs) {
                eprintln!("ingest job {}: {e:#}", job.id);
            }
            // Cut at once: in the bin, its picture served; queued again to make its copy,
            // which replaces it under the same id.
            let copy_next = job.replaces.is_none() && media.is_some_and(|m| cat.served(m).is_some());
            if copy_next {
                match cat.requeue(&job.source) {
                    // Looked at again: another worker may have found its queue empty meanwhile.
                    Ok(_) => {
                        shared.state.lock().unwrap().libraries.insert(lib.clone());
                        shared.wake.notify_all();
                    }
                    Err(e) => eprintln!("ingest job {}: queuing its copy: {e:#}", job.id),
                }
            }
            {
                let mut st = shared.state.lock().unwrap();
                st.stopping.remove(&me);
                st.busy -= 1;
                if let (Some(m), Some(_), false) = (media, job.replaces, failed_again) {
                    st.replaced.push((me.0.clone(), m));
                }
            }
            set(shared, &lib, job.id, |v| {
                // Ingesting again that failed: the catalog keeps the one there, done; it
                // is said here as failed.
                v.state = if full.is_some() && !failed_again { "full".into() } else if failed_again { "failed".into() } else { state.as_str().into() };
                v.need = full.unwrap_or(0);
                v.note = note.unwrap_or_default();
                v.seconds = secs;
                v.media = media.unwrap_or(0);
                v.progress = if state == JobState::Done { 1.0 } else { v.progress };
                v.seconds_left = 0.0;
                // Queued again for its copy: in, and said so till the copy is done.
                v.served = copy_next;
                if copy_next {
                    v.state = "queued".into();
                    v.progress = 0.0;
                }
            });
        }
        // Every queue empty and nothing running: a fast-tracked ingest is done.
        let all_done = {
            let st = shared.state.lock().unwrap();
            st.libraries.is_empty() && st.busy == 0
        };
        if all_done && shared.fast.idle() {
            shared.wake.notify_all();
        }
        if !did {
            // Every library's queue is empty (or taken by the other workers).
            let st = shared.state.lock().unwrap();
            if !st.stop && !st.libraries.is_empty() {
                drop(shared.wake.wait_timeout(st, std::time::Duration::from_millis(200)).unwrap());
            }
        }
    }
}

/// Another part of a library, read once for a whole ingest: its media by the name of the
/// file each was ingested from (with the hash of that file), and the job done that made
/// each.
struct OtherPart {
    dir: PathBuf,
    said: String,
    by_name: HashMap<OsString, Vec<(i64, String)>>,
    done: HashMap<i64, JobRow>,
}

impl OtherPart {
    fn read(dirs: &[PathBuf]) -> Vec<OtherPart> {
        dirs.iter()
            .filter_map(|o| {
                let dir = platform::paths::canonical(o).ok()?;
                let cat = Catalog::open(o).ok()?;
                let mut by_name: HashMap<OsString, Vec<(i64, String)>> = HashMap::new();
                for (id, src, hash) in cat.sources().ok()? {
                    // Its name as either system writes it: "already in another part"
                    // across Windows and Linux.
                    if let Some(n) = ingest::locations::source_name(&src) {
                        by_name.entry(n).or_default().push((id, hash));
                    }
                }
                let done = cat.jobs().ok()?.into_iter().filter(|j| j.state == "done").filter_map(|j| Some((j.media?, j))).collect();
                let by = cat.info("machine").ok().flatten().map(|m| format!(", ingested on {m}")).unwrap_or_default();
                let part = dir.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                Some(OtherPart { dir, said: format!("already in {part}{by}"), by_name, done })
            })
            .collect()
    }
}

/// The job of the library's other parts that made `file` already, as done there: one
/// whose source had the same name and the same contents (hashed only when a name
/// matches, once).
fn elsewhere(file: &Path, others: &[OtherPart]) -> Result<Option<JobView>> {
    let Some(name) = file.file_name() else { return Ok(None) };
    let mut hashed: Option<String> = None;
    for o in others {
        let Some(named) = o.by_name.get(name) else { continue };
        if hashed.is_none() {
            hashed = Some(ingest::worker::hash_file(file)?);
        }
        let h = hashed.as_deref().unwrap_or_default();
        let Some(j) = named.iter().filter(|(_, mh)| mh == h).find_map(|(id, _)| o.done.get(id)) else { continue };
        return Ok(Some(JobView {
            library: o.dir.display().to_string(),
            job: j.id,
            source: file.display().to_string(),
            state: "done".into(),
            note: o.said.clone(),
            seconds: j.seconds.unwrap_or(0.0),
            media: j.media.unwrap_or(0),
            progress: 1.0,
            seconds_left: 0.0,
            need: 0,
            moved_to: None,
            served: false,
        }));
    }
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_busy_catalog_is_held_up_and_a_missing_one_is_not() {
        let dir = std::env::temp_dir().join(format!("editbrain-held-up-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let at = dir.join("c.db");
        let a = rusqlite::Connection::open(&at).unwrap();
        a.execute_batch("CREATE TABLE t (n INTEGER); BEGIN IMMEDIATE; INSERT INTO t VALUES (1);").unwrap();
        let b = rusqlite::Connection::open(&at).unwrap();
        b.busy_timeout(Duration::ZERO).unwrap();
        let busy = b.execute("INSERT INTO t VALUES (2)", []).map_err(anyhow::Error::from).map_err(|e| e.context("claiming")).unwrap_err();
        assert!(held_up(&busy), "{busy:#}");
        let gone = Catalog::open_existing(&dir.join("none")).err().unwrap();
        assert!(!held_up(&gone), "{gone:#}");
        drop((a, b));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
