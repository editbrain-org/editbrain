//! The controller thread owns the session and applies every command in order. Socket
//! connections and the viewer's keys all send requests here, so there is one place
//! where engine state changes.

use text::{tx, tx_later};
use std::collections::HashMap;

/// The edit list's undo for a project: (before each change, before each undone), named.
type EditListUndo = (Vec<(String, serde_json::Value)>, Vec<(String, serde_json::Value)>);
use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, SyncSender, channel};
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, client_message, command, query, query_reply, server_message};
use audio::engine::EngineConfig;
use audio::source::{AudioFile, TrackSource};
use cache::clip::{Clip, ProxyChoice, ProxyMode};
use ingest::proxy::Spec;
use cache::pool::PoolConfig;
use compositor::overlay::{self, ASPECTS, Guides, Mark, Mask, Safe, Waves};
use compositor::{LayerSpec, Placement, WorkingSpace};
use ingest::catalog::Catalog;
use media::time::{Rate, SAMPLE_RATE, Time};
use transport::{Layer, Limit, Motion, PacerConfig, Transport, TransportConfig};

use crate::editing::{Editing, Held};

#[path = "interchange.rs"]
mod interchange_glue;
#[path = "renders_glue.rs"]
mod renders_glue;
#[path = "insert_commands.rs"]
mod insert_commands;
#[path = "matte_glue.rs"]
mod matte_glue;
#[path = "mask_edit.rs"]
mod mask_edit;
#[path = "automask_glue.rs"]
mod automask_glue;
#[path = "key_glue.rs"]
pub(crate) mod key_glue;
#[path = "paint_glue.rs"]
mod paint_glue;
#[path = "stabilize_glue.rs"]
mod stabilize_glue;
pub(crate) use passes_glue::segment_worker;
#[path = "captions_glue.rs"]
mod captions_glue;
#[path = "shots_glue.rs"]
mod shots_glue;
#[path = "passes.rs"]
mod passes_glue;
#[path = "analytics_glue.rs"]
mod analytics_glue;
#[path = "drag_glue.rs"]
mod drag_glue;
#[path = "marks_edit.rs"]
mod marks_edit;
#[path = "bins_edit.rs"]
mod bins_edit;
#[path = "small_edits.rs"]
mod small_edits;
#[path = "several.rs"]
mod several;
#[path = "more_at_once.rs"]
mod more_at_once;
#[path = "in_one.rs"]
mod in_one;
#[path = "sync_by_hand.rs"]
mod sync_by_hand;
#[path = "file_checks.rs"]
mod file_checks;
#[path = "project_media.rs"]
mod project_media;
#[path = "home_moves.rs"]
mod home_moves;
#[path = "find_footage.rs"]
mod find_footage;
#[path = "gather.rs"]
mod gather;
#[path = "follow_on.rs"]
mod follow_on;
#[path = "particle_settings.rs"]
mod particle_settings;
#[path = "key_edit.rs"]
mod key_edit;
#[path = "automation.rs"]
mod automation;
#[path = "live_glue.rs"]
pub(crate) mod live_glue;
#[path = "grid_glue.rs"]
mod grid_glue;
#[path = "solve_glue.rs"]
mod solve_glue;
#[path = "sync_pairs.rs"]
mod sync_pairs;
#[path = "item_times.rs"]
pub(crate) mod item_times;
#[path = "word_fix_glue.rs"]
mod word_fix_glue;
#[path = "script_glue.rs"]
mod script_glue;
#[path = "characters_glue.rs"]
mod characters_glue;
#[path = "scenes_glue.rs"]
mod scenes_glue;
#[path = "super_tracks_glue.rs"]
mod super_tracks_glue;
#[path = "dialogue_glue.rs"]
mod dialogue_glue;
#[path = "generate_glue.rs"]
mod generate_glue;
#[path = "titles_glue.rs"]
mod titles_glue;
#[path = "particle_glue.rs"]
mod particle_glue;
#[path = "settings_file_glue.rs"]
mod settings_file_glue;
use crate::playback::{self, LayerInfo, MediaCache};
use crate::proxies::{self, Job, LayerLoad, Maker};
use crate::keymap::{self, Action, KeyMap};
use crate::render::{RenderMsg, RenderStatus};
use crate::preferences::Preferences;
use crate::settings::Settings;
use crate::stream::Hub;

/// A request from a socket connection or the viewer, with somewhere to send the answer.
/// A TakeInMedia dry run being answered: its library's folders looked through on a thread.
struct StrayAsk {
    rx: std::sync::mpsc::Receiver<Result<Vec<(PathBuf, PathBuf, serde_json::Value)>>>,
    id: u64,
    client: u64,
    reply: Option<Sender<v1::ServerMessage>>,
}

pub struct Request {
    pub msg: v1::ClientMessage,
    pub reply: Option<Sender<v1::ServerMessage>>,
    /// The connection's number; 0 for the viewer window.
    pub client: u64,
    /// For Subscribe: where the connection's events go.
    pub events: Option<SyncSender<v1::ServerMessage>>,
}

/// Whole-project work waiting for bins read in the background: what it is, the reading
/// thread's job size, how many of its files it has read, and the requests to answer.
struct BinsJob {
    what: String,
    total: usize,
    received: usize,
    paused: bool,
    project: Option<PathBuf>,
    waiting: Vec<Request>,
    started: Instant,
}

/// At most this long merging bins read in the background, each time round.
/// Preference: the playhead may park past the sequence's end ("true"); else it stops
/// on the end (both, a setting).
const PAST_END: &str = "timeline.past_end";
const BINS_MERGE_EACH: Duration = Duration::from_millis(4);

/// The whole-project work a request is, as the interface names it, if it may need every
/// bin read (it waits for them, read in the background).
fn bins_work(msg: &v1::ClientMessage) -> Option<&'static str> {
    use crate::v1::{command::Kind as K, query::Kind as Q};
    match msg.kind.as_ref()? {
        client_message::Kind::Command(c) => match c.kind.as_ref()? {
            K::MoveMedia(m) if !m.dry_run => Some("Moving media"),
            K::TakeInMedia(t) if !t.dry_run => Some("Taking in media"),
            K::KeepFootage(k) if !k.dry_run => Some("Keeping footage"),
            K::CopyProjectOut(m) if m.used && m.media && !m.dry_run => Some("Finding what the sequences use"),
            K::RelinkMedia(_) => Some("Relinking media"),
            K::GatherMedia(_) => Some("Gathering media"),
            K::LoadScript(_) | K::AddSceneTakes(_) | K::RemoveSceneTakes(_) | K::LineUpTakes(_) | K::SetPassNote(_) | K::AddSelection(_) | K::ChangeSelection(_) | K::SpliceSelections(_) | K::ShowTakePlace(_) => Some("Finding the script"),
            // A made shot's name is one no clip has.
            K::Generate(_) => Some("Finding every clip"),
            // A title's name is one no clip has; its file goes where most of the clips' media is.
            K::MakeTitle(_) | K::KeepTitle(_) | K::SyncTitleFiles(_) | K::ImportTitleFile(_) | K::RemoveTitleFile(_) | K::NewTitle(_) => Some("Finding every clip"),
            // A color clip with no name given takes one no clip has.
            K::NewGenerated(g) if g.kind == "color" && g.name.trim().is_empty() => Some("Finding every clip"),
            _ => None,
        },
        client_message::Kind::Query(q) => match q.kind.as_ref()? {
            Q::Objects(o) if o.ids.is_empty() && !o.kinds.iter().all(|k| k == timeline::media_use::BIN || k == timeline::units::FOLDER) => Some("Finding every clip"),
            Q::Clips(c) if c.ids.is_empty() => Some("Finding every clip"),
            Q::Script(_) | Q::SceneTakes(_) | Q::Selections(_) | Q::SuggestTakes(_) | Q::ScriptSaid(_) => Some("Finding the script"),
            Q::FindShots(_) | Q::FindReadings(_) | Q::Voices(_) | Q::GeneratePlan(_) | Q::TitleFiles(_) => Some("Finding every clip"),
            Q::FindFootage(f) if !f.text.trim().is_empty() => Some("Finding every clip"),
            Q::Characters(c) if c.scenes || c.script_names => Some("Finding every clip"),
            _ => None,
        },
        _ => None,
    }
}

/// How often the controller looks for changes no request made (playback reaching the
/// end, proxies being made) and sends positions to the state stream.
const TICK: Duration = Duration::from_millis(10);

/// Asks the main thread to open, resize or close the viewer window.
pub enum ViewerEvent {
    /// Open the engine's own window (or change it): its size (0 keeps it), full screen
    /// or not, and the screen to put it on ("" for where it is).
    Open { width: u32, height: u32, full_screen: bool, screen: String },
    Close,
    Quit,
}

/// The engine's own window as the main thread last left it.
#[derive(Clone, Debug, Default)]
pub struct ViewerInfo {
    pub full_screen: bool,
    pub screen: String,
    /// Each screen's name, size and refresh rate.
    pub screens: Vec<(String, u32, u32, f64)>,
}

pub trait ViewerControl: Send {
    fn send(&self, e: ViewerEvent) -> Result<()>;
    fn info(&self) -> ViewerInfo;
}

struct LayerMeta {
    media_id: i64,
    path: PathBuf,
    fit: Placement,
    /// The timeline track, when playing a sequence.
    track: u64,
}

struct Session {
    /// Which session this is, counting from the engine's start: clips' live ids and the
    /// transport's generation start again in each, so auto's budget tells them apart by it.
    serial: u64,
    transport: Transport,
    rate: Rate,
    canvas: (u32, u32),
    /// The size OpenSession asked for: a sequence without a size of its own shows at it.
    asked: (u32, u32),
    layers: Vec<LayerMeta>,
    decode: PoolConfig,
    /// The open project's sequence being played, if any, and the layers it was built
    /// into: an edit that keeps those is swapped in as it plays.
    sequence: Option<u64>,
    /// The color its picture is composited in: a sequence's (timeline::format::COLORS).
    color: &'static str,
    /// The clip being played, for a source monitor's clip.
    clip: Option<u64>,
    /// That clip's own Transform as this session shows it (follow_edit: shown again when it changes).
    clip_source: Option<media::composite::Transform>,
    /// The time of day (flicks) its timecode gives frame 0: a clip's from its media's
    /// start timecode; 0 for a sequence.
    timecode_start: i64,
    shape: Vec<LayerInfo>,
    problems: Vec<(u64, String)>,
    /// Per audio track of the mix: the sequence track and items it plays.
    lanes: Vec<(u64, Vec<(u64, f32)>)>,
    /// A sequence with buses: the levels its graph logged, and the timeline sample the
    /// last GetMeters reached.
    meters: Option<(Arc<audio::graph::MeterLog>, i64)>,
    /// The tallest layer's original, which picks the shuttle cap.
    tallest: u32,
    shuttle_step: i64,
}

/// Everything a session plays, however it was described.
struct Program {
    rate: Rate,
    canvas: (u32, u32),
    asked: (u32, u32),
    layers: Vec<Layer>,
    specs: Vec<LayerSpec>,
    meta: Vec<LayerMeta>,
    tracks: Vec<TrackSource>,
    /// Gain and pan per audio track.
    mix: Vec<(f32, f32)>,
    decode: PoolConfig,
    sequence: Option<u64>,
    shape: Vec<LayerInfo>,
    problems: Vec<(u64, String)>,
    lanes: Vec<(u64, Vec<(u64, f32)>)>,
    /// The sequence's length in frames, every piece counted, those that do not play too.
    length: Option<i64>,
    /// Items playing from their optical flow file, or waiting for it (flow.rs).
    flow: Vec<crate::flow::Use>,
    /// A sequence with buses: its meters' log.
    meters: Option<Arc<audio::graph::MeterLog>>,
    /// The LUT its picture is shown through (an HDR sequence's, tone mapped); 0: none.
    view_lut: u32,
    /// The project's viewing LUT, as the monitors alone show it (`colour::monitor_lut`).
    monitor_lut: Option<(u32, bool)>,
    /// The color it is composited in.
    color: &'static str,
}

/// Lanes kept spare in a sequence's mix beyond those it plays now.
const SPARE_LANES: usize = 8;

/// Fill the mix up to `to` lanes with silent ones (track 0, no items).
fn pad_lanes(p: &mut Program, to: usize) {
    while p.tracks.len() < to {
        p.tracks.push(TrackSource::default());
        p.mix.push((0.0, 0.0));
        p.lanes.push((0, Vec::new()));
    }
}

/// Each monitor's frame when they were ganged (SetGang).
#[derive(Clone, Copy)]
struct Gang {
    source: i64,
    record: i64,
}

/// The monitor that is not active: what the active one has in the controller's own
/// fields, kept as it was left. Swapped in to make it active.
struct Parked {
    session: Option<Session>,
    render: Sender<RenderMsg>,
    status: Arc<Mutex<RenderStatus>>,
    followed: (u64, u32),
    budget: BudgetState,
}

pub struct Controller {
    /// Sound files opened aside and not yet played with, and when the sequences playing
    /// were last made again for them (follow_sound_files).
    sound_came: usize,
    sound_made: Option<Instant>,
    /// The title being edited on a monitor's picture (SetTitleEditing).
    title_edit: Option<TitleEdit>,
    /// A monitor showing an item's matte (SetMatteView): its monitor, the item, how
    /// (compositor::layer::SHOW_*).
    matte_view: Vec<(v1::MonitorRole, u64, u32)>,
    /// A mask being drawn or changed (BeginMaskEdit), and the mask shown on a monitor
    /// (its points and handles: SetMaskEditing, or the session's).
    mask_edit: Option<mask_edit::MaskEdit>,
    mask_shown: Option<(v1::MonitorRole, u64, u32)>,
    /// The shown mask's outline at its keys either side too (SetMaskEditing onion).
    mask_onion: bool,
    /// Mask sessions begun, for their ids.
    edits_made: u64,
    /// Marks the shell draws over each monitor's picture (SetMonitorMarks).
    shell_marks: Vec<(v1::MonitorRole, Vec<compositor::overlay::Mark>)>,
    /// A multicam live pass under way (live_glue.rs).
    live: Option<live_glue::LivePass>,
    /// Sync mode as it stands (sync_by_hand.rs).
    by_hand: Option<sync_by_hand::ByHand>,
    /// The multicam grid on the source monitor (grid_glue.rs).
    grid: Option<grid_glue::GridView>,
    /// A SolveSync running on its own thread (solve_glue.rs).
    solving: Option<solve_glue::Solving>,
    /// TakeInMedia dry runs whose folders are being looked through on threads.
    stray_asks: Vec<StrayAsk>,
    /// The thread that fixes transcripts' words, and the commands waiting on it
    /// (word_fix_glue.rs).
    fixer: Option<crate::word_fixes::Fixer>,
    fix_asks: Vec<word_fix_glue::FixAsk>,
    /// LoadScript commands whose files are being read on threads, and the scenes whose
    /// takes are being lined up, with how many takes were asked for (script_glue.rs).
    script_asks: Vec<script_glue::ScriptAsk>,
    /// Commands waiting for a thread of their own, and the looks that read many takes,
    /// told in status while they go (characters_glue.rs).
    aside_asks: Vec<characters_glue::AsideAsk>,
    /// Title commands waiting for the thread that reads or writes their files, and the
    /// titles being written to movies (titles_glue.rs).
    title_asks: Vec<titles_glue::TitleAsk>,
    /// The titles brought together with their files since the project was opened, each
    /// with its document then: one an undo or redo changes has its file follow.
    titles_seen: titles_glue::Seen,
    rolls: titles_glue::Rolls,
    particle_jobs: particle_glue::ParticleJobs,
    /// What was ingested away being moved home after a project was brought back.
    media_home: Option<home_moves::MediaHome>,
    gather_asks: Vec<gather::GatherAsk>,
    gathering: gather::Gathering,
    looks: Vec<std::sync::Arc<crate::characters::Looking>>,
    lining: Vec<script_glue::LiningUp>,
    naming: Vec<script_glue::Naming>,
    lining_total: usize,
    auto_line_up: script_glue::AutoLineUp,
    /// The picture item whose Transform is shown on a monitor (SetTransformEditing).
    transform_edit: Option<(v1::MonitorRole, u64)>,
    /// What each monitor's render thread was last sent of its waveform (source, record).
    waves_sent: [Option<WavesSent>; 2],
    settings: Settings,
    /// Interfaces' and plugins' named values on this machine (layouts).
    preferences: Preferences,
    /// Each client's keys held down (KeyInput), by its connection.
    held: HashMap<u64, crate::keymap::Hold<String>>,
    /// Files relinked since the engine started, as status lists them.
    relinked: Vec<String>,
    /// Libraries whose parts' ABOUT files are to be written once their ingest is done.
    about_due: std::collections::BTreeSet<String>,
    /// When ingest was first seen with nothing to do while ABOUT files were due, and
    /// whether a thread is writing some now.
    about_quiet: Option<Instant>,
    about_writing: Arc<std::sync::atomic::AtomicBool>,
    /// The open project's lock: when its heartbeat was last counted (held), or when it
    /// was last looked at (read-only), what was seen of it then, and a save to it seen
    /// (its stamp and when) waiting to be still before it is copied again.
    lock: LockWatch,
    /// Each finished ingest job's media key, made once (status lists them often).
    ingested_keys: HashMap<(String, i64), String>,
    space: WorkingSpace,
    /// The scopes thread, and what it says.
    scopes: (Sender<crate::scope::ScopeMsg>, Arc<Mutex<crate::scope::ScopeStatus>>),
    /// The mix's loudness, fed from the audio tap at each GetMeters.
    loudness: audio_dsp::loudness::LoudnessMeter,
    tap: Vec<f32>,
    /// The active monitor's session; its render thread and status are `render` and
    /// `status`. The other monitor's are in `parked`.
    session: Option<Session>,
    active: v1::MonitorRole,
    parked: Parked,
    /// The monitors ganged: each one's frame when they were.
    gang: Option<Gang>,
    render: Sender<RenderMsg>,
    status: Arc<Mutex<RenderStatus>>,
    viewer: Option<Box<dyn ViewerControl>>,
    /// In shared display, the viewers drawing clients' windows given by SetViewer
    /// {window}, record's then source's: the engine draws them with GL through the
    /// shared images as a client's own viewer would, making no swapchain.
    window_viewers: [Option<crate::shared_out::Viewer>; 2],
    /// The viewer window's key bindings, read by the main thread on each key press.
    keys: Arc<RwLock<KeyMap>>,
    commands: u64,
    started: Instant,
    editing: Editing,
    media: MediaCache,
    /// Small frames of clips for bins (GetThumbnails).
    thumbs: crate::thumbs::Thumbs,
    maker: Maker,
    renderer: crate::output::Renderer,
    /// The open project's render cache (timeline renders), the renders being made, and
    /// the renders' clips opened.
    renders: crate::renders::Cache,
    making: renders_glue::Making,
    /// Passes run and running (StartPass): trackers and the like.
    passes: passes_glue::Passes,
    /// Automatic masks' quick looks and freezing.
    segmenting: crate::automask::Segmenting,
    /// The stroke being painted (BeginStroke), if any.
    painting: Option<paint_glue::Painting>,
    system: analytics_glue::Analytics,
    drags: drag_glue::Drags,
    render_clips: HashMap<PathBuf, Arc<Clip>>,
    /// Renders asked into a bin (Render.bin), until their clip is there.
    into_bins: Vec<IntoBin>,
    /// The bins of jobs whose clip is no longer on its way but which a bin still shows, said
    /// in status (IngestJob.bin): a file cut at once while its copy is made, and a file
    /// that failed or was canceled until the job is forgotten (ClearIngested) or tried
    /// again. (library folder, job) to the bin.
    shown_bins: HashMap<(String, i64), u64>,
    /// A bin someone else holds, and the bin of this engine's own that files ingested
    /// into it go to instead, while any is still on its way.
    overflow_bins: HashMap<u64, u64>,
    /// Each sound track's waveform lanes as last worked out (GetWaveform), with what they
    /// were worked out from: the project's state, whose it is, the join fade, the frame.
    #[allow(clippy::type_complexity)]
    wave_lanes: HashMap<u64, (((u64, u32), bool, u64, i64), std::sync::Arc<Vec<(audio::source::TrackSource, f32, f32, Vec<(u64, f32)>)>>)>,
    /// The look for new plugins at start begun (plugin_glue).
    plugins_scan_started: bool,
    ofx_scan_started: bool,
    ingester: crate::ingesting::Ingester,
    transcriber: crate::transcribing::Transcriber,
    /// Fast-track ingest (FastTrackIngest), shared with the ingest workers, the
    /// transcriber, the proxy maker and the thumbnails, which follow it themselves.
    fast_track: Arc<crate::fast_track::FastTrack>,
    /// Ingest jobs to transcribe once in (Ingest.transcribe): (library folder, job).
    transcribe_ingested: Vec<(String, i64)>,
    /// The mixer automation pass being recorded (RecordAutomation).
    automation: Option<automation::Pass>,
    /// Why the last pass stopped by itself, if it failed: said once (GetAutomation).
    automation_said: String,
    /// Faces found by the engine (FindFaces).
    faces: crate::faces::Finder,
    /// Dialogue jobs (FixLine and the rest).
    dialogue: dialogue_glue::Dialogue,
    /// Shots and stills being made (Generate).
    generation: generate_glue::Generation,
    /// Ingest jobs whose faces are found once in (Ingest.faces): (library folder, job).
    faces_ingested: Vec<(String, i64)>,
    /// The project the faces finder was last told had opened.
    faces_project: Option<PathBuf>,
    /// What was left to read when the engine last stopped has been taken up.
    faces_resumed: bool,
    /// Pieces of clips being taken in for KeepFootage.
    kept_pending: Vec<KeptPiece>,
    /// When the catalogs were last asked about kept pieces whose ingests aren't listed (left from an earlier run).
    kept_looked: Option<Instant>,
    /// Ingest jobs whose location makes a proxy kind of them once in: (library, job, kind).
    proxy_ingested: Vec<(String, i64, Spec)>,
    /// Media locations' read speeds being measured.
    read_speeds: crate::read_speed::ReadSpeeds,
    /// This machine's index of transcripts' words, and when the open project's were last
    /// looked at, and the transcriptions seen finished.
    word_index: Option<crate::word_index::WordIndex>,
    words_looked: Option<Instant>,
    words_transcribed: std::collections::HashSet<String>,
    /// Bins read in the background for whole-project work, the work waiting for them,
    /// and that work once they are in, to run again.
    bin_reader: crate::bin_reader::BinReader,
    bins: Option<BinsJob>,
    bins_ready: Vec<Request>,
    relink_after_bins: bool,
    /// The edit list's own undo, each project's (by its file): (the list before each
    /// change, the list before each undone), with the change's name.
    edit_list_undo: HashMap<String, EditListUndo>,
    stream: Hub,
    /// The connection whose request is being handled.
    client: u64,
    /// What playback last caught up with: the project version, and the steps of an
    /// open preview (Editing::working).
    followed: (u64, u32),
    budget: BudgetState,
    /// Measured values as the state stream last sent them, held until they move by a
    /// real amount: each monitor's refresh (by role, 0 for the status's own viewer) and
    /// the copy speed.
    streamed: (HashMap<i32, f64>, Option<f64>),
}

/// `now` as the stream sends it, given what it sent last: unchanged unless it moved by
/// at least `by` (a measured value's wander is not a change).
/// A measured refresh as the rate of the screen it is near (as render believes it), the
/// nearest when several are; as measured when none is.
fn screen_rate(hz: f64, screens: &[v1::Screen]) -> f64 {
    screens
        .iter()
        .map(|s| s.refresh_hz)
        .filter(|&r| r > 0.0 && (hz - r).abs() <= r * crate::render::SCREEN_HZ_MATCH)
        .min_by(|a, b| (a - hz).abs().total_cmp(&(b - hz).abs()))
        .unwrap_or(hz)
}

fn held(last: &mut Option<f64>, now: f64, by: f64) -> f64 {
    match *last {
        Some(l) if (now - l).abs() < by => l,
        _ => *last.insert(now),
    }
}

/// The clip a multicam's default angle plays at the start of the group's time, and the
/// offset from the group's time to that clip's (clip time = group time + offset).
/// The clip a multicam's sound comes from at group time `g` (its sound angle, else the
/// angle it shows), and the offset from the group's time to that clip's.
fn sound_angle_clip(p: &timeline::Project, mc: u64, g: i64) -> Result<(u64, i64)> {
    let a = match p.sound_angle(mc) {
        Some(n) => p.angle(mc, Some(&n))?,
        None => {
            let wanted = match p.object(mc)?.props.get(timeline::multicam::DEFAULT_ANGLE) {
                Some(timeline::Value::Text(t)) => Some(t.clone()),
                _ => None,
            };
            p.angle(mc, wanted.as_deref()).or_else(|_| p.angle(mc, None))?
        }
    };
    Ok(p.angle_at(mc, &a, g.max(0))?)
}

fn default_angle_clip(p: &timeline::Project, mc: u64) -> Result<(u64, i64)> {
    let angles = p.angles(mc)?;
    let wanted = match p.object(mc)?.props.get(timeline::multicam::DEFAULT_ANGLE) {
        Some(timeline::Value::Text(t)) => Some(t.clone()),
        _ => None,
    };
    let a = angles.iter().find(|a| Some(&a.name) == wanted.as_ref()).or_else(|| angles.first()).ok_or_else(|| anyhow!(tx!("multicam {mc} has no angles")))?;
    Ok(p.angle_at(mc, a, 0)?)
}

/// PlanIngest: what a batch is, from a few of its files looked at side by side (each a
/// read of its streams, about a twentieth of a second), so the answer comes in a fraction
/// of a second however many files there are.
fn plan_ingest(paths: &[String]) -> Result<serde_json::Value> {
    const LOOK_AT: usize = 16;
    let mut files = Vec::new();
    for p in paths {
        let p = platform::paths::canonical(Path::new(p)).with_context(|| p.to_string())?;
        ingest::worker::collect(&p, Path::new("/nonexistent library"), &mut files)?;
    }
    // Spread through the batch, so a folder of two kinds shows both.
    let step = files.len().div_ceil(LOOK_AT).max(1);
    let sample: Vec<&PathBuf> = files.iter().step_by(step).take(LOOK_AT).collect();
    let probes: Vec<Option<ingest::probe::Probe>> = std::thread::scope(|s| {
        let hs: Vec<_> = sample.iter().map(|f| s.spawn(move || ingest::probe::probe(f).ok())).collect();
        hs.into_iter().map(|h| h.join().ok().flatten()).collect()
    });
    let mut kinds: Vec<(String, u32, u32, (i64, i64), usize)> = Vec::new();
    let (mut as_is, mut outside) = (0, Vec::new());
    // With cut at once on, the long-GOP files among them that are copied before they can
    // be cut all the same, and why (the first one's reason).
    let mut copied_first: (usize, &str) = (0, "");
    for (f, p) in sample.iter().zip(&probes) {
        let Some(p) = p else { continue };
        if !ingest::plan::plays_as_it_is(p) {
            // Planned as a file whose frames come at the rate it declares: reading every
            // frame's time is ingest's own work, so one whose rate is conformed is not
            // counted here, and its job's note says so.
            if crate::lghelper::on()
                && let Some(v) = &p.video
                && let ingest::plan::Plan::Transcode(t) = ingest::plan::plan(p, Some(ingest::probe::Timing { frames: 2, constant: true, fps: v.r_rate.as_f64() }))
                && let Some(why) = ingest::plan::copied_first(&t, v)
            {
                copied_first = (copied_first.0 + 1, if copied_first.0 == 0 { why } else { copied_first.1 });
            }
            continue;
        }
        as_is += 1;
        if !ingest::locations::in_location(f) && outside.len() < 3 {
            outside.push(f.display().to_string());
        }
        let k = match &p.video {
            Some(v) => (decode::PictureCodec::of_ffmpeg(&v.codec).map_or_else(|| v.profile.clone(), |c| c.catalog_profile(&v.profile, &v.pix_fmt)), v.width, v.height, (v.r_rate.num, v.r_rate.den)),
            None => ("sound".to_string(), 0, 0, (0, 0)),
        };
        match kinds.iter_mut().find(|x| (&x.0, x.1, x.2, x.3) == (&k.0, k.1, k.2, k.3)) {
            Some(x) => x.4 += 1,
            None => kinds.push((k.0, k.1, k.2, k.3, 1)),
        }
    }
    kinds.sort_by_key(|k| std::cmp::Reverse(k.4));
    Ok(serde_json::json!({
        "files": files.len(), "looked_at": sample.len(), "as_is": as_is,
        "kinds": kinds.iter().map(|(what, w, h, r, n)| serde_json::json!({"what": what, "width": w, "height": h, "rate": [r.0, r.1], "count": n})).collect::<Vec<_>>(),
        "in_location": as_is > 0 && outside.is_empty(), "outside": outside,
        "copied_first": copied_first.0, "copied_first_why": copied_first.1,
    }))
}

/// A query's name, as command_name spells a command's.
fn query_name(q: &v1::Query) -> String {
    let Some(kind) = &q.kind else { return String::new() };
    let debug = format!("{kind:?}");
    let mut name = String::new();
    for (i, ch) in debug.chars().take_while(|ch| ch.is_alphanumeric()).enumerate() {
        if ch.is_uppercase() && i > 0 {
            name.push('_');
        }
        name.push(ch.to_ascii_lowercase());
    }
    name
}

/// A command's name as commands.proto spells it: `SetSoundJoins` as "set_sound_joins".
/// Only the name is formatted: the writing stops where the command's fields begin, so it
/// costs the same for a command of thousands of edits.
fn command_name(c: &v1::Command) -> String {
    struct Name(String);
    impl std::fmt::Write for Name {
        fn write_str(&mut self, s: &str) -> std::fmt::Result {
            let n = s.find(|ch: char| !ch.is_alphanumeric()).unwrap_or(s.len());
            self.0.push_str(&s[..n]);
            if n < s.len() { Err(std::fmt::Error) } else { Ok(()) }
        }
    }
    let Some(kind) = &c.kind else { return String::new() };
    let mut debug = Name(String::new());
    let _ = std::fmt::Write::write_fmt(&mut debug, format_args!("{kind:?}"));
    let mut name = String::new();
    for (i, ch) in debug.0.chars().enumerate() {
        if ch.is_uppercase() && i > 0 {
            name.push('_');
        }
        name.push(ch.to_ascii_lowercase());
    }
    name
}

/// The default name of angle `i`: A, B... Z, then AA, AB...
/// How AddMulticam lined a multicam's angles up, on the group: "timecode", "marks" or
/// "audio" (by their sound).
pub const LINED_UP_BY: &str = "editbrain.lined_up_by";

fn angle_letter(i: usize) -> String {
    let letter = |n: usize| char::from(b'A' + n as u8);
    if i < 26 { letter(i).to_string() } else { format!("{}{}", letter(i / 26 - 1), letter(i % 26)) }
}

/// A join fade in milliseconds as samples, within what the audio sources allow.
fn fade_samples(ms: f64) -> i64 {
    ((ms.max(0.0) * SAMPLE_RATE as f64 / 1000.0).round() as i64).min(audio::source::MAX_FADE)
}

/// How far a placed item plays outside its media, in flicks: (before its first sample,
/// past its last), each 0 or more. None where nothing is held: a multicam item (its
/// angles start and end where they do, and it shows nothing where its angle has
/// nothing), a still (it runs as long as it is cut in, from wherever), a caption, and
/// media that cannot be opened (it shows as a playback problem). `frame` is the
/// sequence's frame.
fn overrun(media: &mut MediaCache, p: &timeline::Project, kind: timeline::TrackKind, item: &timeline::Item, frame: i64) -> Option<(i64, i64)> {
    use timeline::time::FLICKS_PER_SAMPLE;
    if matches!(&item.source, timeline::Source::Clip { clip, .. } if p.is_multicam(*clip)) {
        return None;
    }
    let (key, channel, offset) = p.resolve_item(item).ok()??;
    // The source it uses, at its speed (docs/speed-spec.md): forward from its
    // source_in, backwards to it, or the one frame of a freeze.
    let (lo, hi) = item.source_span(frame);
    let (shift, len) = match kind {
        timeline::TrackKind::Video => {
            let clip = media.clip(&key).ok()?;
            if clip.is_still() {
                return None;
            }
            // A clip of another rate plays at its own speed: its length is its own frames'.
            (offset, clip.frames() * timeline::time::frame_flicks(clip.rate.num, clip.rate.den).unwrap_or(frame))
        }
        timeline::TrackKind::Audio => {
            let samples = media.audio(&key).ok().and_then(|f| f.tracks.get(channel as usize).map(|t| t.samples))?;
            (offset + item.slip * FLICKS_PER_SAMPLE, samples as i64 * FLICKS_PER_SAMPLE)
        }
        timeline::TrackKind::Caption => return None,
    };
    Some(((-(lo + shift)).max(0), (hi + shift - len).max(0)))
}

/// Which end of a piece an edit puts further outside its media than it was, and by how
/// much (flicks): `was` and `now` are its overruns (before its start, past its end)
/// before the edit and after. An end already outside that the edit leaves alone or
/// brings in passes; a piece that was not there before is held at both ends.
fn worse(was: Option<(i64, i64)>, now: (i64, i64)) -> Option<(bool, i64)> {
    let was = was.unwrap_or((0, 0));
    if now.0 > was.0 {
        Some((false, now.0))
    } else if now.1 > was.1 {
        Some((true, now.1))
    } else {
        None
    }
}

/// How many whole frames of source a cut-in has from its in, `over` flicks short of the
/// `asked` (flicks) it was to play.
fn frames_there(asked: i64, over: i64, frame: i64) -> i64 {
    (asked - over).max(0) / frame.max(1)
}

/// The check of an edit that places items against their media. A trim, slip, slide or
/// speed change (`Held::Moved`) is held to what it makes worse: each piece it leaves
/// placed, as it is once the edit is made, may play no further outside its media at
/// either end than it did before the edit (the same piece, or for a piece split off
/// another, the pieces of the same source the edit took from that track). A source edit
/// (`Held::CutIn`) is held for the items it cuts in: none asks for a frame or more of
/// source its media does not have. An edit is in whole frames of the sequence, so its
/// last frame may be partly past the media (a clip of another rate, a sound file that
/// ends inside a frame); and a clip's sound is held to the clip's length, not its own.
fn within_media(media: &mut MediaCache, p: &timeline::Project, applied: &timeline::Applied, held: Held) -> std::result::Result<(), String> {
    use timeline::Change;
    let frames = |n: i64, frame: i64| (n + frame - 1) / frame;
    let frame_of = |track: u64| p.track_sequence(track).ok().and_then(|s| p.sequence(s).ok()).map(|s| s.frame());
    if let Held::CutIn(items) = held {
        let mut over = Vec::new();
        for &id in items {
            let Ok((t, item)) = p.item(id) else { continue };
            let Some(frame) = frame_of(t.id) else { continue };
            if let Some(o) = overrun(media, p, t.kind, item, frame) {
                over.push((t, item, frame, o));
            }
        }
        for (t, item, frame, (before, past)) in over {
            // A clip's sound goes as far as the clip does (its longest track, what its
            // monitor plays): sound that stops short of its picture cuts in with it, or
            // alone under it, and is silent past its own end.
            let past = match (&item.source, t.kind) {
                (timeline::Source::Clip { clip, .. }, timeline::TrackKind::Audio) => match clip_media_length(media, p, *clip, frame) {
                    Some(len) => past.min((item.source_span(frame).1 - len).max(0)),
                    None => past,
                },
                _ => past,
            };
            if before >= frame {
                return Err(format!("{} would start {} frames before the start of its media", t.name, before / frame));
            }
            if past >= frame {
                return Err(match item.speed() {
                    None => format!(
                        "the source has {} frames on {} from its in; the edit asks for {}",
                        frames_there(item.dur, past, frame),
                        source_track(item).unwrap_or(&t.name),
                        item.dur / frame
                    ),
                    Some(_) => format!("{} would run {} frames past the end of its media", t.name, past / frame),
                });
            }
        }
        return Ok(());
    }
    // Each piece the edit placed, once, and what it was before the edit: the first the
    // change list says of it, if that takes it away.
    let mut was: HashMap<u64, Option<(u64, &timeline::Item)>> = HashMap::new();
    let mut placed = Vec::new();
    for c in &applied.changes {
        match c {
            Change::RemoveItem { track, item } => {
                was.entry(item.id).or_insert(Some((*track, item)));
            }
            Change::AddItem { item, .. } => {
                was.entry(item.id).or_insert(None);
                if !placed.contains(&item.id) {
                    placed.push(item.id);
                }
            }
            _ => {}
        }
    }
    for id in placed {
        // As it is now: a property set after it was placed (out of sync, a speed) is its own.
        let Ok((t, now)) = p.item(id) else { continue };
        let Some(frame) = frame_of(t.id) else { continue };
        let Some(over) = overrun(media, p, t.kind, now, frame) else { continue };
        if over == (0, 0) {
            continue;
        }
        let before = match was[&id] {
            Some((_, item)) => overrun(media, p, t.kind, item, frame),
            // A piece split off another: no further out than the pieces of its source
            // the edit took from its track.
            None => applied
                .changes
                .iter()
                .filter_map(|c| match c {
                    Change::RemoveItem { track, item } if *track == t.id && item.source == now.source => overrun(media, p, t.kind, item, frame),
                    _ => None,
                })
                .reduce(|a, b| (a.0.max(b.0), a.1.max(b.1))),
        };
        match worse(before, over) {
            Some((false, by)) => return Err(format!("{} would start {} frames before the start of its media", t.name, frames(by, frame))),
            Some((true, by)) => return Err(format!("{} would run {} frames past the end of its media", t.name, frames(by, frame))),
            None => {}
        }
    }
    Ok(())
}

/// How long a clip's media is, in the clip's time: to the end of its longest track, each
/// measured as `overrun` measures it. None where it has a still, or nothing that opens.
fn clip_media_length(media: &mut MediaCache, p: &timeline::Project, clip: u64, frame: i64) -> Option<i64> {
    use timeline::time::FLICKS_PER_SAMPLE;
    let mut len = None;
    for t in p.clip_tracks(clip).ok()? {
        let l = if t.name.starts_with('V') {
            let Ok(c) = media.clip(&t.media) else { continue };
            if c.is_still() {
                return None;
            }
            c.frames() * timeline::time::frame_flicks(c.rate.num, c.rate.den).unwrap_or(frame)
        } else {
            let Some(samples) = media.audio(&t.media).ok().and_then(|f| f.tracks.get(t.channel as usize).map(|c| c.samples)) else { continue };
            samples as i64 * FLICKS_PER_SAMPLE
        };
        len = len.max(Some(l - t.offset));
    }
    len
}

/// The clip track an item plays ("A2"), where it plays a clip.
fn source_track(item: &timeline::Item) -> Option<&str> {
    match &item.source {
        timeline::Source::Clip { track, .. } => Some(track),
        _ => None,
    }
}

/// On a clip made of a render (Render.bin): a project deleted with its media offers to
/// keep these files.
const RENDERED: &str = "editbrain.rendered";

/// Where some media is cut in, said so it can be found: each sequence with the bins
/// holding it, then its project ("the sequence test in the bin Edits, in the project
/// MyFilm"). `uses`: media_use's rows, with `sequences` and `sequence_bins`.
fn cut_where(uses: &[serde_json::Value]) -> String {
    let list = |names: &[String]| match names {
        [] => String::new(),
        [one] => one.clone(),
        [rest @ .., last] => format!("{} and {last}", rest.join(", ")),
    };
    uses.iter()
        .map(|u| {
            let seqs: Vec<String> = u["sequences"].as_array().into_iter().flatten().filter_map(|n| n.as_str()).map(str::to_owned).collect();
            let each: Vec<String> = seqs
                .iter()
                .map(|s| {
                    let bins: Vec<String> = u["sequence_bins"][s.as_str()].as_array().into_iter().flatten().filter_map(|b| b.as_str()).map(str::to_owned).collect();
                    match bins.len() {
                        0 => format!("{s} (in no bin)"),
                        1 => format!("{s} in the bin {}", bins[0]),
                        _ => format!("{s} in the bins {}", list(&bins)),
                    }
                })
                .collect();
            let what = if seqs.len() == 1 { "the sequence" } else { "the sequences" };
            format!("{what} {}, in the project {}", each.join("; "), u["name"].as_str().unwrap_or("?"))
        })
        .collect::<Vec<_>>()
        .join("; and ")
}

/// The bins holding some media, said so they can be found: "the bins Dailies and
/// Selects, in the project MyFilm".
fn bins_where(uses: &[serde_json::Value]) -> String {
    uses.iter()
        .map(|u| {
            let bins: Vec<&str> = u["bins"].as_array().into_iter().flatten().filter_map(|n| n.as_str()).collect();
            let named = match bins.as_slice() {
                [one] => format!("the bin {one}"),
                [rest @ .., last] => format!("the bins {} and {last}", rest.join(", ")),
                [] => "no bin".into(),
            };
            format!("{named}, in the project {}", u["name"].as_str().unwrap_or("?"))
        })
        .collect::<Vec<_>>()
        .join("; and ")
}

/// A render or an ingest on its way into a bin as a clip (Render.bin, Ingest.bin).
struct IntoBin {
    /// The render making the file; None for a file ingested as it is.
    render: Option<u64>,
    bin: String,
    /// The bin by its id instead (IngestIntoBin): `bin` is then empty.
    bin_id: Option<u64>,
    /// The project open when it was queued: the clip goes there or nowhere.
    project: Option<String>,
    /// Once the file is made: its ingest, (library folder, job).
    ingest: Option<(String, i64)>,
    /// The clip's properties, and its name (None: the file's).
    props: serde_json::Map<String, serde_json::Value>,
    name: Option<String>,
    /// A sub-master (Render.sub_master): copied into the library, and cut in.
    sub: Option<SubMasterJob>,
    /// A shot's result (TakeShot): the shot's item plays its clip.
    shot: Option<shots_glue::ShotJob>,
    /// A dialogue job waits for its clip (dialogue_glue's `brought`, by this token).
    made: Option<u64>,
}

/// A sub-master on its way: what it is made of, and where it goes once made.
struct SubMasterJob {
    sequence: u64,
    /// The stretch, flicks.
    from: i64,
    to: i64,
    tracks: Vec<u64>,
    in_cut: bool,
    /// The item to play it (made again), or 0.
    again: u64,
    /// What it was made of, as `made_of` names it.
    made_of: String,
}

/// The bin sub-masters' clips go in.
const SUB_MASTERS: &str = "Sub-masters";
/// On a sub-master's item: {"name", "from", "to", "tracks", "made_of"}.
const SUB_MASTER: &str = "editbrain.sub_master";

/// What a stretch of some of a sequence's tracks is made of, as a name that changes when
/// anything on them in it does: each track's properties and its items there, whole.
/// What is said of the LUT files `luts` found in `libraries`: {name: {"takes", "gives"}},
/// those with nothing said left out.
fn lut_purposes(libraries: &[PathBuf], luts: &[String]) -> serde_json::Value {
    let mut said = serde_json::Map::new();
    for name in luts {
        let Some(path) = libraries.iter().map(|l| l.join(crate::colour::LUTS).join(name)).find(|f| f.is_file()) else { continue };
        let p = crate::colour::Purpose::of(&path);
        if p != Default::default() {
            said.insert(name.clone(), serde_json::json!({"takes": p.takes, "gives": p.gives}));
        }
    }
    said.into()
}

fn made_of(seq: &timeline::Sequence, tracks: &[u64], from: i64, to: i64, aces: bool) -> String {
    let mut h: u64 = 0xcbf29ce484222325;
    let mut eat = |text: &str| {
        for b in text.bytes() {
            h = (h ^ b as u64).wrapping_mul(0x100000001b3);
        }
    };
    for t in seq.tracks.iter().filter(|t| tracks.contains(&t.id)) {
        eat(&serde_json::to_string(&(t.id, &t.props)).unwrap_or_default());
        for i in t.items.iter().filter(|i| i.start < to && i.end() > from) {
            eat(&serde_json::to_string(i).unwrap_or_default());
        }
    }
    // What it holds: an ACES project's is ACEScct, any other's as it is delivered.
    if aces {
        eat("aces");
    }
    format!("{h:016x}")
}

/// Files ingested at once through the API, each FFmpeg sharing the cores.
const INGEST_WORKERS: usize = 2;
/// Preference: transcribe what is ingested, once it is in (Ingest.transcribe unset); on unless set off.
const INGEST_TRANSCRIBE: &str = "ingest.transcribe";
/// Preference: the tools folder python/transcribe.py runs from (its venv/bin/python).
const TRANSCRIBE_TOOLS: &str = "transcribe.tools";
/// Preference: the language the transcriber hears, a code whisper knows ("en", "fr"), or
/// "auto" for whisper to guess. English when unset: guessing, whisper took a 3 s English
/// line for Nynorsk and heard no words in it.
const TRANSCRIBE_LANGUAGE: &str = "transcribe.language";

/// The share of the decode threads' time proxy advice keeps playback within, a frame
/// costed as a thread takes over it with every decode thread at work
/// (`proxies::measure_decode`). The rest is room to catch up in: after a reversal out of
/// fast shuttle or a cold jump nothing behind the playhead is decoded. Eight HD layers
/// on originals at 0.48, on four cores, played at 1x and dropped frames for seconds
/// after such a reversal; with two of them on proxies, at 0.35, none.
const DECODE_BUDGET: f64 = 0.4;

/// Auto's budget for copying frames to the GPU: the share of a frame interval one
/// layer's copy may take (each layer has its own upload thread), and all layers'.
const COPY_LAYER_BUDGET: f64 = 0.5;
const COPY_TOTAL_BUDGET: f64 = 1.0;
/// The copy speed assumed until one is measured, MB/s: a UHD 10-bit frame (33 MB) took
/// about 30 ms to stage on an 8-thread workstation with the CPU fully loaded.
const COPY_MB_S: f64 = 1100.0;
/// Copied while playing before a copy speed is taken from it.
const COPY_SAMPLE_BYTES: u64 = 256 << 20;
/// How often the open project's transcripts are looked at for the word index.
/// ListMedia asked for this many media or fewer looks at each one's files itself; more,
/// it lists their folders once.
const FEW_MEDIA: usize = 64;
/// What `list_projects` needs of the engine (`Controller::projects_ask`).
struct ProjectsAsk {
    folders: std::collections::BTreeMap<String, PathBuf>,
    recent: Vec<PathBuf>,
    open: Option<PathBuf>,
    open_summary: Option<serde_json::Value>,
    open_owner: Option<String>,
}

/// The projects in the project folders and the recent ones, as GetProjects lists them.
/// It looks at each one's file (and its folder, its locks) and nothing of the engine's
/// but what `ask` carries, so a client's listing is made on a thread of its own
/// (`Controller::serve`): with projects on shared storage it took 0.6 s, and GetLibraries
/// with uses 1.2 s, the engine answering nothing else meanwhile.
/// How long ingest has nothing to do before the libraries' ABOUT files are written.
const ABOUT_QUIET: Duration = Duration::from_secs(3);

/// Write every part of `library` its ABOUT file, naming the projects that use it (`own`:
/// the open project's library, which it uses before any of its clips do).
fn write_about(ask: &ProjectsAsk, own: Option<&str>, library: &str, parts: &[crate::libraries::Part]) -> Result<()> {
    let ids: Vec<&str> = parts.iter().map(|p| p.id.as_str()).collect();
    let mut projects = Vec::new();
    let mut known = HashMap::new();
    let listed = list_projects(ask)?;
    let open = listed["open"].as_str().map(str::to_owned);
    for p in listed["projects"].as_array().into_iter().flatten() {
        let uses = p["summary"]["media"].as_object().is_some_and(|m| m.keys().any(|k| key_by_id(&mut known, k).rsplit_once('#').is_some_and(|(l, _)| ids.contains(&l))));
        let owns = open.as_deref() == p["path"].as_str() && own == Some(library);
        if uses || owns {
            projects.push((p["name"].as_str().unwrap_or_default().to_owned(), p["path"].as_str().unwrap_or_default().to_owned(), crate::about::date(p["modified"].as_i64().unwrap_or(0))));
        }
    }
    for part in parts.iter().filter(|p| p.online) {
        crate::about::write(&part.dir, library, parts, &projects)?;
    }
    Ok(())
}

/// GetProjects with recent_only: the open project and the recent ones whose file is there,
/// no project's file read.
fn recent_projects(ask: &ProjectsAsk) -> serde_json::Value {
    serde_json::json!({
        "open": ask.open.as_ref().map(|p| p.display().to_string()),
        "recent": ask.recent.iter().filter(|p| p.is_file()).map(|p| p.display().to_string()).collect::<Vec<_>>(),
    })
}

fn list_projects(ask: &ProjectsAsk) -> Result<serde_json::Value> {
    list_projects_as(ask, true)
}

/// `list_projects`, each summary with or without its "media" (which of its bins and
/// sequences use each file): a feature's is megabytes, and a list of projects to choose
/// from has no use for it (sent for every project at each listing, it is most of the
/// time a listing takes beside a feature).
fn list_projects_as(ask: &ProjectsAsk, media: bool) -> Result<serde_json::Value> {
    let mut seen = std::collections::BTreeMap::new();
    for (name, dir) in &ask.folders {
        let mut found = Vec::new();
        find_projects(dir, 0, &mut found);
        for p in found {
            seen.entry(p).or_insert_with(|| Some(name.clone()));
        }
    }
    for p in &ask.recent {
        if p.is_file() {
            seen.entry(p.clone()).or_insert(None);
        }
    }
    let open = ask.open.clone();
    let projects: Vec<serde_json::Value> = seen
        .into_iter()
        .map(|(p, folder)| {
            let meta = std::fs::metadata(&p).ok();
            let log = std::fs::metadata(format!("{}-wal", p.display())).map(|m| m.len()).unwrap_or(0);
            let modified = meta.as_ref().and_then(|m| m.modified().ok()).and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs());
            // The open project's summary is read from memory, the rest from their files.
            let (summary, error) = if open.as_deref() == Some(p.as_path()) {
                (ask.open_summary.clone(), None)
            } else {
                match summary_of(&p, &meta, log, media) {
                    Ok(s) => (s, None),
                    Err(e) => (None, Some(e)),
                }
            };
            // Open on another machine (or another engine here), as "open on" says.
            let lock = crate::locks::project_locks(&p)
                .into_iter()
                .find_map(|(_, st)| match st {
                    crate::locks::State::Held { holder, stale } => Some(serde_json::json!({"machine": holder.machine, "user": holder.user, "since": holder.since, "stale": stale})),
                    _ => None,
                })
                .unwrap_or(serde_json::Value::Null);
            let owner = if open.as_deref() == Some(p.as_path()) { ask.open_owner.clone() } else { owner_of(&p) };
            serde_json::json!({
                "path": p.display().to_string(),
                "name": p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(),
                "folder": folder,
                "lock": lock,
                "modified": modified,
                "size": meta.map_or(0, |m| m.len()) + log,
                "summary": summary,
                "error": error,
                "backup_of": project::backup_of(&p),
                "owner": owner,
            })
        })
        .collect();
    Ok(serde_json::json!({
        "folders": ask.folders.iter().map(|(n, p)| (n.clone(), p.display().to_string())).collect::<std::collections::BTreeMap<_, _>>(),
        "open": open.map(|p| p.display().to_string()),
        "recent": ask.recent.iter().map(|p| p.display().to_string()).collect::<Vec<_>>(),
        "projects": projects,
    }))
}


/// A library's media, as ListMedia answers. It reads only the library (its catalog and
/// folders), nothing of the engine's, so a whole library is listed on a thread of its own
/// (`Controller::handle`): a feature project's 23,297 files on a NAS took 2 s listed warm and
/// 28 s cold, and nothing else was answered meanwhile (the shell's start held).
fn list_media(l: &v1::ListMedia) -> Result<v1::MediaList> {
        // A big library on shared storage (a feature project, 23,298 files on a NAS)
        // took over a minute a file at a time: a dozen queries, its
        // frame index, a round trip to see it is there and its transcript read,
        // each. Now one query for the catalog's rows, each folder the files are in
        // listed once, and the transcripts' summaries kept (transcribing::summaries).
        let dir = crate::libraries::dir(&l.library)?;
        let cat = Catalog::open(&dir)?;
        let lib = cat.id()?;
        struct Row {
            kept: String,
            width: u32,
            height: u32,
            pix_fmt: String,
            rate: (i64, i64),
            frames: i64,
            audio_tracks: u32,
            timecode: String,
            source: String,
            source_hash: String,
            channels: Option<String>,
            start_sample: Option<i64>,
            drop_frame: bool,
            added: String,
        }
        let mut rows: std::collections::BTreeMap<i64, Row> = std::collections::BTreeMap::new();
        {
            // A few asked for: those rows by their ids; else the whole table.
            let few = !l.ids.is_empty() && l.ids.len() <= FEW_MEDIA;
            let only = if few { format!(" WHERE id IN ({})", l.ids.iter().map(|i| i.to_string()).collect::<Vec<_>>().join(",")) } else { String::new() };
            let mut st = cat.conn.prepare(&format!(
                "SELECT id, path, width, height, pix_fmt, rate_num, rate_den, COALESCE(length(frame_offsets), 0) / 8, audio_tracks, timecode, source,
                   source_hash, channels, start_sample, drop_frame, created FROM media{only}"
            ))?;
            let want: std::collections::HashSet<i64> = l.ids.iter().copied().collect();
            let mut q = st.query([])?;
            while let Some(r) = q.next()? {
                let id: i64 = r.get(0)?;
                if !want.is_empty() && !want.contains(&id) {
                    continue;
                }
                rows.insert(
                    id,
                    Row {
                        kept: r.get(1)?,
                        width: r.get(2)?,
                        height: r.get(3)?,
                        pix_fmt: r.get(4)?,
                        rate: (r.get(5)?, r.get(6)?),
                        frames: r.get(7)?,
                        audio_tracks: r.get(8)?,
                        timecode: r.get(9)?,
                        source: r.get(10)?,
                        source_hash: r.get(11)?,
                        channels: r.get(12)?,
                        start_sample: r.get(13)?,
                        drop_frame: r.get(14)?,
                        added: r.get(15)?,
                    },
                );
            }
        }
        // A few: each file looked at itself (listing a folder of thousands costs more).
        let few = rows.len() <= FEW_MEDIA && !l.ids.is_empty();
        let summaries: std::collections::BTreeMap<i64, crate::transcribing::Summary> = if few {
            rows.iter().filter_map(|(id, r)| Some((*id, crate::transcribing::summary(&dir.join("transcripts").join(format!("{id}.json")), &r.source_hash)?))).collect()
        } else {
            let wanted: Vec<(i64, String)> = rows.iter().map(|(id, r)| (*id, r.source_hash.clone())).collect();
            crate::transcribing::summaries(&dir.join("transcripts"), &wanted)
        };
        // Whose faces were found (the shell's Find faces keeps them in the library's
        // faces folder, <id>.json): that folder listed once, or each looked at for a few.
        let faces_dir = dir.join("faces");
        let faces: std::collections::HashSet<i64> = if few {
            rows.keys().copied().filter(|id| faces_dir.join(format!("{id}.json")).exists()).collect()
        } else {
            std::fs::read_dir(&faces_dir)
                .map(|rd| rd.flatten().filter_map(|e| e.file_name().to_str()?.strip_suffix(".json")?.parse().ok()).collect())
                .unwrap_or_default()
        };
        // Whose waveform peaks are made (peaks/<id>.peaks) and which have any proxy:
        // for the library worker's "to do".
        let peaks_dir = dir.join("peaks");
        let peaks: std::collections::HashSet<i64> = if few {
            rows.keys().copied().filter(|id| ingest::peaks::path(&dir, *id).exists()).collect()
        } else {
            std::fs::read_dir(&peaks_dir)
                .map(|rd| rd.flatten().filter_map(|e| e.file_name().to_str()?.strip_suffix(".peaks")?.parse().ok()).collect())
                .unwrap_or_default()
        };
        let proxied: std::collections::HashSet<i64> = cat
            .conn
            .prepare("SELECT DISTINCT media_id FROM proxies")
            .and_then(|mut st| st.query_map([], |r| r.get::<_, i64>(0))?.collect::<rusqlite::Result<_>>())
            .unwrap_or_default();
        // Each folder's names, listed once: a file in its listing is there.
        let mut listed: HashMap<PathBuf, Option<std::collections::HashSet<std::ffi::OsString>>> = HashMap::new();
        let mut media = Vec::new();
        for (id, r) in rows {
            let here = ingest::locations::resolve(&r.kept, &dir).filter(|p| {
                if l.as_kept {
                    return true; // as the library keeps it: not looked for
                }
                if few {
                    return p.exists();
                }
                let (Some(parent), Some(name)) = (p.parent(), p.file_name()) else { return false };
                listed
                    .entry(parent.to_path_buf())
                    .or_insert_with(|| std::fs::read_dir(parent).ok().map(|rd| rd.flatten().map(|e| e.file_name()).collect()))
                    .as_ref()
                    .is_some_and(|names| names.contains(name))
            });
            // Not where it was kept: the catalog's own look (it searches the media
            // locations and keeps where it found it).
            let path = match here {
                Some(p) => p,
                None if l.as_kept => PathBuf::from(&r.kept),
                None => cat.indexed(id)?.path,
            };
            let start = match r.start_sample {
                Some(s) => ingest::catalog::Start::Samples(s),
                None => ingest::catalog::Start::Timecode(r.timecode.clone(), r.rate, r.drop_frame),
            };
            let channels: Vec<ingest::channels::Channel> = match &r.channels {
                Some(j) => serde_json::from_str(j)?,
                None => Vec::new(),
            };
            let summary = summaries.get(&id);
            media.push(v1::MediaInfo {
                id,
                path: path.display().to_string(),
                width: r.width,
                height: r.height,
                pix_fmt: r.pix_fmt,
                rate_num: r.rate.0,
                rate_den: r.rate.1,
                frames: r.frames,
                audio_tracks: r.audio_tracks,
                timecode: r.timecode,
                start: playback::start_flicks(&start).unwrap_or(0),
                channels_json: serde_json::to_string(&channels)?,
                key: format!("{lib}#{id}"),
                source: r.source,
                transcribed: summary.is_some(),
                transcript_words: summary.map_or(0, |s| s.words),
                transcript_fixed: summary.map_or(0, |s| s.fixed),
                transcript_speakers: summary.map_or(0, |s| s.speakers as i32),
                source_hash: r.source_hash,
                added: r.added,
                faces_found: faces.contains(&id),
                peaks_made: peaks.contains(&id),
                proxies_made: proxied.contains(&id),
            });
        }
        Ok(v1::MediaList { media })
}

/// A project's summary as GetProjects lists it, read from its file once and kept while
/// the file and its log are unchanged (size and time): a feature project's is 3.5 MB, read over
/// SMB at each listing, and the Projects panel's listing held the shell 11.5 s at startup.
fn summary_of(p: &Path, meta: &Option<std::fs::Metadata>, log: u64, media: bool) -> std::result::Result<Option<serde_json::Value>, String> {
    type Stamp = (u64, Option<std::time::SystemTime>, u64, Option<std::time::SystemTime>);
    // Whole, and without its "media".
    type Kept = HashMap<PathBuf, (Stamp, Option<serde_json::Value>, Option<serde_json::Value>)>;
    static KEPT: std::sync::Mutex<Option<Kept>> = std::sync::Mutex::new(None);
    let wal = std::fs::metadata(format!("{}-wal", p.display())).ok().and_then(|m| m.modified().ok());
    let stamp = (meta.as_ref().map_or(0, |m| m.len()), meta.as_ref().and_then(|m| m.modified().ok()), log, wal);
    if let Some((s, v, brief)) = KEPT.lock().unwrap().get_or_insert_with(HashMap::new).get(p)
        && *s == stamp
    {
        return Ok(if media { v.clone() } else { brief.clone() });
    }
    let v = project::read_summary(p).map_err(|e| e.to_string())?;
    let brief = v.as_ref().map(|v| {
        let mut b = serde_json::Map::new();
        for (k, x) in v.as_object().into_iter().flatten().filter(|(k, _)| k.as_str() != "media") {
            b.insert(k.clone(), x.clone());
        }
        serde_json::Value::Object(b)
    });
    KEPT.lock().unwrap().get_or_insert_with(HashMap::new).insert(p.to_path_buf(), (stamp, v.clone(), brief.clone()));
    Ok(if media { v } else { brief })
}

/// A project file's owner's name (None: it has none, or can't be read), read again only
/// when the file, its log or its WAL changed, as its summary is.
fn owner_of(p: &Path) -> Option<String> {
    type Stamp = (u64, Option<std::time::SystemTime>, Option<std::time::SystemTime>);
    static KEPT: std::sync::Mutex<Option<HashMap<PathBuf, (Stamp, Option<String>)>>> = std::sync::Mutex::new(None);
    let meta = std::fs::metadata(p).ok();
    let wal = std::fs::metadata(format!("{}-wal", p.display())).ok().and_then(|m| m.modified().ok());
    let stamp = (meta.as_ref().map_or(0, |m| m.len()), meta.as_ref().and_then(|m| m.modified().ok()), wal);
    if let Some((s, v)) = KEPT.lock().unwrap().get_or_insert_with(HashMap::new).get(p)
        && *s == stamp
    {
        return v.clone();
    }
    let v = project::read_setting(p, PROJECT_OWNER).ok().flatten().and_then(|o| o["name"].as_str().map(str::to_owned));
    KEPT.lock().unwrap().get_or_insert_with(HashMap::new).insert(p.to_path_buf(), (stamp, v.clone()));
    v
}

/// The most decode workers a session's pool has unless told otherwise.
const MAX_DECODE_WORKERS: usize = 24;
const WORDS_EVERY: Duration = Duration::from_secs(300);

/// How often auto's budget looks for a change in what it depends on.
const BUDGET_EVERY: Duration = Duration::from_millis(100);

/// Auto's budget as last worked out for the session.
#[derive(Default)]
struct BudgetState {
    /// What the last decision depended on; None to decide again.
    key: Option<u64>,
    checked: Option<Instant>,
    /// Clips given a floor, so it can be lifted.
    floored: Vec<Arc<Clip>>,
    before: [f64; 3],
    after: [f64; 3],
    needed: Vec<String>,
    /// Proxies already sent to the maker.
    asked: std::collections::HashSet<(String, Spec)>,
    /// The stager's totals when last read, for the copy speed.
    copied: (u64, u64),
    /// The open project's proxy mode (PROXY_MODE) as last applied.
    project_mode: Option<String>,
    /// Kinds of clip whose decoding could not be measured, and when: not tried again
    /// for a while (each try makes a decoder), said once.
    unmeasured: HashMap<String, Instant>,
    /// Media locations auto has measured the read speed of, this run.
    measured: std::collections::HashSet<String>,
    /// A decision put off because a clip's decoding is not measured and cannot be now:
    /// what it depended on, whether the picture moved, and when. Not worked out again
    /// until one of those changes or a few seconds pass: working out a long reel's
    /// moments ten times a second held the engine a quarter of every second.
    put_off: Option<(u64, bool, Instant)>,
}

/// How long a budget decision put off waits before it is tried again as it was.
const BUDGET_PUT_OFF: Duration = Duration::from_secs(5);

/// How long a kind of clip whose decoding could not be measured waits to be tried again.
const MEASURE_AGAIN: Duration = Duration::from_secs(60);

/// How long the render thread's answer is waited for: past the GPU driver's longest
/// stall (`render_answer`).
const RENDER_ANSWER: Duration = Duration::from_secs(30);

/// A project property naming the project's proxy mode, as SetProxy names modes; without
/// it the machine's default applies.
const PROXY_MODE: &str = "editbrain.proxy_mode";

fn action_from(a: i32) -> Option<Action> {
    Some(match v1::KeyAction::try_from(a).unwrap_or(v1::KeyAction::None) {
        v1::KeyAction::None => return None,
        v1::KeyAction::ShuttleForward => Action::ShuttleForward,
        v1::KeyAction::ShuttleBack => Action::ShuttleBack,
        v1::KeyAction::Stop => Action::Stop,
        v1::KeyAction::Play => Action::Play,
        v1::KeyAction::StepForward => Action::StepForward,
        v1::KeyAction::StepBack => Action::StepBack,
        v1::KeyAction::ShowOriginals => Action::ShowOriginals,
        v1::KeyAction::FullScreen => Action::FullScreen,
    })
}

fn action_to(a: Action) -> v1::KeyAction {
    match a {
        Action::ShuttleForward => v1::KeyAction::ShuttleForward,
        Action::ShuttleBack => v1::KeyAction::ShuttleBack,
        Action::Stop => v1::KeyAction::Stop,
        Action::Play => v1::KeyAction::Play,
        Action::StepForward => v1::KeyAction::StepForward,
        Action::StepBack => v1::KeyAction::StepBack,
        Action::ShowOriginals => v1::KeyAction::ShowOriginals,
        Action::FullScreen => v1::KeyAction::FullScreen,
    }
}

/// A layer's size filling the screen the canvas is shown on (never above its own size),
/// from its size on screen `sc` and its rectangle on the canvas.
fn fill_size(canvas: (u32, u32), sc: (u32, u32), rect: [f32; 4], original: (u32, u32)) -> (u32, u32) {
    let scale = if rect[2] > 0.0 { sc.0 as f64 / rect[2] as f64 } else { 1.0 };
    let shown = (canvas.0 as f64 * scale, canvas.1 as f64 * scale);
    let fit = (shown.0 / original.0 as f64).min(shown.1 / original.1 as f64).min(1.0);
    ((original.0 as f64 * fit).round() as u32, (original.1 as f64 * fit).round() as u32)
}

/// The canvas of a sequence with no frame size, when nothing says another.
const DEFAULT_CANVAS: (u32, u32) = (1920, 1080);
/// A title clip's length when AddTitle gives none: five seconds.
const TITLE_SECONDS: i64 = 5;

/// The properties holding a clip's own length: its own, else (a subclip) those of the
/// clip it plays; None if none has one.
fn measured_props(p: &timeline::Project, clip: u64) -> Option<&timeline::Props> {
    let mut id = clip;
    loop {
        let o = p.object(id).ok()?;
        if o.props.contains_key(timeline::clip::LENGTH) {
            return Some(&o.props);
        }
        match p.subclip(id).ok().flatten() {
            Some((of, _, _)) if of != id => id = of,
            _ => return None,
        }
    }
}

/// A still clip's length in flicks: as long as it was made (AddClip gives it the
/// still length set then), else STILL_SECONDS.
fn still_length(p: &timeline::Project, clip: u64) -> i64 {
    match measured_props(p, clip).and_then(|p| p.get(timeline::clip::LENGTH)) {
        Some(timeline::Value::Int(l)) if *l > 0 => *l,
        _ => STILL_SECONDS * timeline::time::FLICKS_PER_SECOND,
    }
}

/// A still's length in a bin when it comes in, unless the preference says another.
const STILL_SECONDS: i64 = 5;
/// The preference: a new still clip's length in seconds (a number).
const STILL_LENGTH: &str = "editing.still_seconds";

/// A title clip's rate and length in flicks, from its properties (a subclip's from the
/// clip it plays); None for a clip that is not a title.
fn title_measure(p: &timeline::Project, clip: u64) -> Option<((i64, i64), i64)> {
    if !p.is_generated(clip) {
        return None;
    }
    let props = measured_props(p, clip);
    let rate = match props.and_then(|p| p.get(timeline::clip::RATE)) {
        Some(timeline::Value::List(l)) => match l.as_slice() {
            [timeline::Value::Int(n), timeline::Value::Int(d)] if *n > 0 && *d > 0 => (*n, *d),
            _ => (24000, 1001),
        },
        _ => (24000, 1001),
    };
    let length = match props.and_then(|p| p.get(timeline::clip::LENGTH)) {
        Some(timeline::Value::Int(l)) if *l > 0 => *l,
        _ => TITLE_SECONDS * timeline::time::FLICKS_PER_SECOND,
    };
    Some((rate, length))
}

/// A title clip's thumbnail: its title on black (a matte on gray, to show its bars),
/// 16:9, `width` wide.
fn title_thumbnail(p: &timeline::Project, clip: u64, width: u32) -> std::result::Result<(u32, u32, Vec<u8>), String> {
    // A Titler document: drawn by the titler crate (premultiplied) over black.
    if let Some(v) = p.object(clip).ok().and_then(|o| o.props.get(titler::PROP)) {
        let doc: titler::TitleDoc = serde_json::from_value(serde_json::to_value(v).map_err(|e| e.to_string())?).map_err(|e| format!("not a title document: {e}"))?;
        let (w, h) = (width.max(2), (width * 9 / 16).max(2));
        let f = titler::render_cached(&doc, 0, w, h);
        let rgb = f.rgba.chunks_exact(4).flat_map(|px| [px[0], px[1], px[2]]).collect();
        return Ok((w, h, rgb));
    }
    let spec = p.object(clip).ok().and_then(|o| o.props.get(timeline::clip::TITLE)).and_then(|v| serde_json::to_value(v).ok()).unwrap_or_else(|| serde_json::json!({}));
    let t = title::Title::from_json(&spec)?;
    let (w, h) = (width.max(2), (width * 9 / 16).max(2));
    let d = title::draw(&t, (w, h))?;
    let ground: u32 = if t.matte.is_some() { 96 } else { 0 };
    let mut rgb = vec![ground as u8; (w * h * 3) as usize];
    for y in 0..d.height {
        for x in 0..d.width {
            let px = &d.rgba[((y * d.width + x) * 4) as usize..][..4];
            let (cx, cy) = (d.x as u32 + x, d.y as u32 + y);
            let o = ((cy * w + cx) * 3) as usize;
            let a = px[3] as u32;
            for c in 0..3 {
                rgb[o + c] = ((px[c] as u32 * a + ground * (255 - a) + 127) / 255) as u8;
            }
        }
    }
    Ok((w, h, rgb))
}

/// A title being edited on a monitor's picture.
#[derive(Clone, Debug)]
struct TitleEdit {
    monitor: v1::MonitorRole,
    target: u64,
    cursor: i32,
    selection_from: i32,
}

fn role_name(r: v1::MonitorRole) -> &'static str {
    if r == v1::MonitorRole::Source { "source" } else { "record" }
}

/// A monitor's waveform as SetMonitorWaveform sets it.
#[derive(Clone, Copy, Debug, PartialEq)]
struct WaveSetting {
    on: bool,
    seconds: f64,
    height: f64,
}

impl Default for WaveSetting {
    fn default() -> Self {
        WaveSetting { on: false, seconds: 8.0, height: 0.3 }
    }
}

impl WaveSetting {
    fn json(&self) -> serde_json::Value {
        serde_json::json!({"on": self.on, "seconds": self.seconds, "height": self.height})
    }
}

/// A monitor's waveform as its render thread has it: for which clip and setting, the
/// frames its columns cover, and when, if some peaks were still being made.
#[derive(Clone, Debug, PartialEq)]
struct WavesSent {
    clip: u64,
    /// The clip whose sound was drawn and its offset: the clip itself, or for a multicam
    /// the clip its sound comes from (another once its Sound list is turned).
    of: (u64, i64),
    setting: WaveSetting,
    /// The clip's gain and the waveforms' magnify it was drawn at.
    scale: (f32, f32),
    first: f64,
    last: f64,
    end: i64,
    pending: Option<Instant>,
}

/// The preference magnifying every waveform drawn, the timeline's and the monitors':
/// a number from 1 to 16 (absent: 1). How they look only, never how they sound.
pub const WAVE_ZOOM: &str = "audio.wave_zoom";
/// The local cache's size, in GB: copies of waveforms, thumbnails and transcripts read
/// from shared storage.
pub const CACHE_GB: &str = "media.cache_gb";
pub const CACHE_GB_DEFAULT: f64 = 20.0;

/// How often a waveform whose peaks were being made is asked for again.
const WAVES_PENDING_EVERY: Duration = Duration::from_millis(500);

fn role_index(r: v1::MonitorRole) -> usize {
    if r == v1::MonitorRole::Source { 0 } else { 1 }
}

fn guides_json(g: &Guides) -> serde_json::Value {
    serde_json::json!({"safe": g.safe.name(), "centre": g.centre, "aspect": g.aspect, "mask": g.mask.name()})
}

const EDGE: [f32; 4] = [0.25, 0.65, 1.0, 1.0];
const SELECTED: [f32; 4] = [0.25, 0.65, 1.0, 0.35];

/// A title's marks while it is edited: its block's frame, a handle at each corner, its
/// anchor, the selection and the text cursor; shown only while the picture is still.
fn title_marks(l: &title::Layout, cursor: i32, selection_from: i32) -> Vec<Mark> {
    let f = |p: [f64; 2]| [p[0] as f32, p[1] as f32];
    let block: Vec<[f32; 2]> = l.block.iter().map(|&p| f(p)).collect();
    let mut out = Vec::new();
    if cursor >= 0 && selection_from >= 0 && cursor != selection_from {
        let (a, b) = (cursor.min(selection_from) as usize, cursor.max(selection_from) as usize);
        for i in a..b.min(l.carets.len().saturating_sub(1)) {
            // A newline's own place spans two lines: nothing to fill.
            if l.lines.contains(&(i + 1)) {
                continue;
            }
            let (c0, c1) = (l.carets[i], l.carets[i + 1]);
            out.push(Mark::fill(vec![f(c0[0]), f(c1[0]), f(c1[1]), f(c0[1])], SELECTED).still());
        }
    }
    out.extend(overlay::polygon(&block, 1.5, EDGE).into_iter().map(Mark::still));
    for &c in &block {
        out.push(Mark::square(c, 11.0, [0.0, 0.0, 0.0, 0.8]).still());
        out.push(Mark::square(c, 8.0, [1.0, 1.0, 1.0, 1.0]).still());
    }
    let a = f(l.anchor);
    let arm = (((block[1][0] - block[0][0]).powi(2) + (block[1][1] - block[0][1]).powi(2)).sqrt() * 0.04).clamp(4.0, 30.0);
    out.push(Mark::line([a[0] - arm, a[1]], [a[0] + arm, a[1]], 1.5, EDGE).still());
    out.push(Mark::line([a[0], a[1] - arm], [a[0], a[1] + arm], 1.5, EDGE).still());
    out.push(Mark::square(a, 5.0, [1.0, 1.0, 1.0, 1.0]).still());
    if let Some(c) = usize::try_from(cursor).ok().and_then(|i| l.carets.get(i)) {
        out.push(Mark::line(f(c[0]), f(c[1]), 2.0, [1.0, 1.0, 1.0, 1.0]).still());
    }
    out
}

/// A picture item's Transform over a monitor: the cropped picture's outline, its corner
/// handles, a crop mark at each edge's middle (amber) and its anchor.
fn transform_marks(t: &media::composite::Transform, a: [f32; 2], rect: [f32; 4]) -> Vec<Mark> {
    let corners = t.corners(rect);
    let mut out: Vec<Mark> = overlay::polygon(&corners, 1.5, EDGE).into_iter().map(Mark::still).collect();
    for &c in &corners {
        out.push(Mark::square(c, 11.0, [0.0, 0.0, 0.0, 0.8]).still());
        out.push(Mark::square(c, 8.0, [1.0, 1.0, 1.0, 1.0]).still());
    }
    for i in 0..4 {
        let (a, b) = (corners[i], corners[(i + 1) % 4]);
        let m = [(a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0];
        out.push(Mark::square(m, 9.0, [0.0, 0.0, 0.0, 0.8]).still());
        out.push(Mark::square(m, 6.0, CROP).still());
    }
    let side = ((corners[1][0] - corners[0][0]).powi(2) + (corners[1][1] - corners[0][1]).powi(2)).sqrt();
    let arm = (side * 0.04).clamp(4.0, 30.0);
    out.push(Mark::line([a[0] - arm, a[1]], [a[0] + arm, a[1]], 1.5, EDGE).still());
    out.push(Mark::line([a[0], a[1] - arm], [a[0], a[1] + arm], 1.5, EDGE).still());
    out.push(Mark::square(a, 5.0, [1.0, 1.0, 1.0, 1.0]).still());
    out
}

/// A crop mark's color: amber, as the trim colors are.
const CROP: [f32; 4] = [0.95, 0.68, 0.25, 1.0];

/// Where an install of the transcriber of editbrain's own goes.
fn transcriber_install_folder() -> PathBuf {
    platform::paths::data_home().join("editbrain").join("transcription")
}

/// Whether the transcriber is installed there, whole.
fn transcriber_installed() -> bool {
    let venv = transcriber_install_folder().join("venv");
    platform::paths::venv_python(&venv).exists() && venv.join(".editbrain-installed").exists()
}

/// AddTitle as the object it makes: a clip whose one track plays its title.
fn title_object(t: v1::AddTitle) -> Result<v1::AddObject> {
    let spec: serde_json::Value = if t.title_json.trim().is_empty() { serde_json::json!({}) } else { serde_json::from_str(&t.title_json).context(tx!("title_json must be JSON"))? };
    let title = title::Title::from_json(&spec).map_err(|e| anyhow!("{e}"))?;
    let rate = if t.rate_num > 0 && t.rate_den > 0 { (t.rate_num, t.rate_den) } else { (24000, 1001) };
    ensure!(timeline::time::frame_flicks(rate.0, rate.1).is_some(), tx!("{num}/{den} is not a supported frame rate", num = rate.0, den = rate.1));
    ensure!(t.length >= 0, tx!("a title's length is not negative"));
    let length = if t.length > 0 { t.length } else { TITLE_SECONDS * timeline::time::FLICKS_PER_SECOND };
    let mut props: serde_json::Map<String, serde_json::Value> =
        if t.props_json.trim().is_empty() { Default::default() } else { serde_json::from_str(&t.props_json).context(tx!("props_json must be a JSON object"))? };
    props.insert("editbrain.name".into(), t.name.clone().into());
    let tracks = [timeline::ClipTrack { name: "V1".into(), media: timeline::clip::TITLE_MEDIA.into(), ..Default::default() }];
    props.insert(timeline::clip::TRACKS.into(), serde_json::to_value(tracks)?);
    props.insert(timeline::clip::TITLE.into(), title.to_json());
    props.insert(timeline::clip::LENGTH.into(), length.into());
    props.insert(timeline::clip::RATE.into(), serde_json::json!([rate.0, rate.1]));
    Ok(v1::AddObject { kind: timeline::clip::CLIP.into(), props_json: serde_json::Value::Object(props).to_string(), label: if t.label.is_empty() { tx!("new title {name}", name = t.name).shown() } else { t.label } })
}

/// A generated clip (AddGenerated): bars and tone, a leader, silence.
fn generated_object(g: v1::AddGenerated) -> Result<v1::AddObject> {
    use audio::source::Gen;
    let rate = if g.rate_num > 0 && g.rate_den > 0 { (g.rate_num, g.rate_den) } else { (24000, 1001) };
    let frame = timeline::time::frame_flicks(rate.0, rate.1).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate.0, den = rate.1)))?;
    ensure!(g.length >= 0, tx!("a generated clip's length is not negative"));
    ensure!(g.channels <= 8, tx!("a generated clip has at most 8 sound tracks"));
    let channels = if g.channels == 0 { 2 } else { g.channels };
    let sec = timeline::time::FLICKS_PER_SECOND;
    let leader = title::Leader::default();
    let fps = (rate.0 as f64 / rate.1 as f64).round() as i64;
    let (picture, sound, usual) = match g.kind.as_str() {
        "bars" => (Some(serde_json::json!({"bars": {}})), Gen::Tone { hz: 1000.0, dbfs: -20.0 }, 60 * sec),
        "leader" => {
            // The pop: one frame of tone, on the 2's frame.
            let at = leader.pop_frame(fps) * frame / timeline::time::FLICKS_PER_SAMPLE;
            (Some(serde_json::json!({"leader": leader})), Gen::Pop { hz: 1000.0, dbfs: -20.0, at, len: frame / timeline::time::FLICKS_PER_SAMPLE }, leader.from as i64 * fps * frame)
        }
        "silence" => (None, Gen::Silence, 5 * sec),
        "adjustment" => (None, Gen::Silence, 10 * sec),
        k => bail!(tx!("no generated clip {k:?}: bars, leader, silence or adjustment")),
    };
    let length = if g.length > 0 { g.length } else { usual };
    let mut props: serde_json::Map<String, serde_json::Value> =
        if g.props_json.trim().is_empty() { Default::default() } else { serde_json::from_str(&g.props_json).context(tx!("props_json must be a JSON object"))? };
    let name = if g.name.is_empty() { match g.kind.as_str() { "bars" => "Bars and tone", "leader" => "Leader", "adjustment" => "Adjustment layer", _ => "Silence" }.to_string() } else { g.name.clone() };
    props.insert("editbrain.name".into(), name.clone().into());
    let mut tracks = Vec::new();
    if let Some(spec) = &picture {
        let t = title::Title::from_json(spec).map_err(|e| anyhow!("{e}"))?;
        tracks.push(timeline::ClipTrack { name: "V1".into(), media: timeline::clip::TITLE_MEDIA.into(), ..Default::default() });
        props.insert(timeline::clip::TITLE.into(), t.to_json());
    }
    // An adjustment layer: a picture track only, which the compositor makes from below.
    let channels = if g.kind == "adjustment" {
        tracks.push(timeline::ClipTrack { name: "V1".into(), media: timeline::clip::ADJUST_MEDIA.into(), ..Default::default() });
        0
    } else {
        channels
    };
    for k in 0..channels {
        let role = (channels == 2).then(|| ["FL", "FR"][k as usize].to_string());
        tracks.push(timeline::ClipTrack { name: format!("A{}", k + 1), media: sound.key(), role, ..Default::default() });
    }
    props.insert(timeline::clip::TRACKS.into(), serde_json::to_value(tracks)?);
    props.insert(timeline::clip::LENGTH.into(), length.into());
    props.insert(timeline::clip::RATE.into(), serde_json::json!([rate.0, rate.1]));
    let label = if g.label.is_empty() { tx!("new {kind} {name}", kind = g.kind).shown() } else { g.label };
    Ok(v1::AddObject { kind: timeline::clip::CLIP.into(), props_json: serde_json::Value::Object(props).to_string(), label })
}

/// What a title clip draws, for a bin: "colour" (one color), "gradient", "matte" or
/// "" for text; or "bars", "leader", "silence", "adjustment" for the others made.
fn generated_kind(p: &timeline::Project, clip: u64) -> &'static str {
    let mut root = clip;
    while let Ok(Some((of, ..))) = p.subclip(root) {
        root = of;
    }
    let spec = p.object(root).ok().and_then(|o| o.props.get(timeline::clip::TITLE)).and_then(|v| serde_json::to_value(v).ok());
    if p.is_adjustment(root) {
        return "adjustment";
    }
    if spec.is_none() && p.is_generated(root) {
        return "silence";
    }
    match spec.and_then(|v| title::Title::from_json(&v).ok()) {
        Some(t) if t.bars.is_some() => "bars",
        Some(t) if t.leader.is_some() => "leader",
        Some(t) if t.fill.as_ref().is_some_and(|f| f.kind == title::FillKind::Solid) => "colour",
        Some(t) if t.fill.is_some() => "gradient",
        Some(t) if t.matte.is_some() => "matte",
        _ => "",
    }
}

/// The title of a title clip or of an item cut in from one, with (clip, item) (item 0
/// for a clip).
fn title_of(p: &timeline::Project, id: u64) -> Result<(title::Title, (u64, u64))> {
    let (spec, clip, item) = match p.item(id) {
        Ok((_, item)) => {
            let timeline::Source::Clip { clip, .. } = item.source else { bail!(tx!("item {id} is not a title")) };
            ensure!(p.is_title(clip), tx!("item {id} is not a title"));
            (playback::title_spec(p, item), clip, id)
        }
        Err(_) => {
            ensure!(p.is_title(id), tx!("{id} is not a title clip or item"));
            let o = p.object(id)?;
            (o.props.get(timeline::clip::TITLE).and_then(|v| serde_json::to_value(v).ok()).unwrap_or_else(|| serde_json::json!({})), id, 0)
        }
    };
    Ok((title::Title::from_json(&spec).map_err(|e| anyhow!("{e}"))?, (clip, item)))
}

fn fit_from(f: i32) -> Placement {
    match v1::Fit::try_from(f).unwrap_or(v1::Fit::Unspecified) {
        v1::Fit::Fill => Placement::Fill,
        v1::Fit::OneToOne => Placement::OneToOne,
        _ => Placement::Fit,
    }
}

fn fit_to(p: Placement) -> i32 {
    (match p {
        Placement::Fit => v1::Fit::Fit,
        Placement::Fill => v1::Fit::Fill,
        Placement::OneToOne | Placement::At(..) => v1::Fit::OneToOne,
    }) as i32
}

fn decode_config(d: v1::DecodeSettings) -> PoolConfig {
    PoolConfig {
        // One a hardware thread, up to MAX_DECODE_WORKERS: a machine's 80 each kept their
        // own decoders, each its own slice threads.
        workers: if d.workers > 0 { d.workers as usize } else { std::thread::available_parallelism().map_or(6, |n| n.get()).min(MAX_DECODE_WORKERS) },
        slice_threads: if d.slice_threads > 0 { d.slice_threads as usize } else { 1 },
        urgent_threads: d.urgent_threads as usize,
        urgent_workers: 2,
        cache_bytes: if d.cache_mb > 0 { d.cache_mb << 20 } else { 2048 << 20 },
    }
}

fn space_to(w: WorkingSpace) -> i32 {
    (match w {
        WorkingSpace::Half => v1::WorkingSpace::Half,
        WorkingSpace::Full => v1::WorkingSpace::Full,
    }) as i32
}

/// A library's own record that it is project `uid`'s own library (ingested into as the
/// project's, or adopted), so another person or machine can find it: "project_id" alone
/// is only the project a library was first filled for, which a library named for itself
/// can be too.
pub(crate) const OWN_OF: &str = "own_of";

/// Project `uid`'s own library (its catalogs say so), among those this machine knows:
/// the whole library's id, the one with the most media if there are several.
impl Controller {
    /// The open project's own library, if it has one that is here: the one ingest and
    /// renders go into.
    fn own_library(&self) -> Option<String> {
        self.editing
            .view_value(PROJECT_VIEW, PROJECT_LIBRARY)
            .and_then(|v| v.as_str().map(str::to_owned))
            .filter(|id| crate::libraries::dir(id).is_ok())
            .or_else(|| self.editing.uid().and_then(|uid| project_library_known(&uid)))
    }
}

fn project_library_known(uid: &str) -> Option<String> {
    let mut found: Vec<(usize, String)> = crate::libraries::all()
        .into_iter()
        .filter_map(|(id, _, g)| {
            let g = g?;
            (g.info.get(OWN_OF).map(String::as_str) == Some(uid)).then(|| (g.files, g.info.get("part_of").cloned().unwrap_or(id)))
        })
        .collect();
    found.sort();
    found.pop().map(|(_, library)| library)
}

/// A media key with its library by id (the form kept), each library looked up once:
/// "is it used" compares keys, and an older project may name a library by its folder.
fn key_by_id(known: &mut HashMap<String, String>, key: &str) -> String {
    let Some((lib, media)) = key.rsplit_once('#') else { return key.to_string() };
    let id = known.entry(lib.to_string()).or_insert_with(|| crate::libraries::id(lib).unwrap_or_else(|_| lib.to_string()));
    format!("{id}#{media}")
}

/// Why nothing may be deleted on the word of the projects' lists of their media: some
/// project found (GetProjects' listing `listed`, `but` one left out) has no list that can
/// be read, so what it cuts isn't known. None when every one can.
fn projects_unread(listed: &serde_json::Value, but: Option<&Path>) -> Option<String> {
    let names: Vec<String> = listed["projects"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|p| p["summary"]["media"].as_object().is_none() && p["path"].as_str().map(Path::new) != but)
        .map(|p| p["path"].as_str().unwrap_or_default().to_string())
        .collect();
    match names.as_slice() {
        [] => None,
        [one] => Some(format!("{one} can't be read to see what media it uses: open and close it, or take it out of the project folders, first")),
        many => Some(format!("{} and {} more can't be read to see what media they use: open and close each, or take them out of the project folders, first", many[0], many.len() - 1)),
    }
}

/// What playing sequence `id` of `p` takes; `follow` to follow its edits.
/// Whether a bin still shows an ingest job once its clip is no longer on its way: one cut at
/// once while its copy is made, and one that failed or was canceled.
fn shown_after(j: &crate::ingesting::JobView) -> bool {
    j.served || matches!(j.state.as_str(), "failed" | "rejected" | "cancelled")
}

/// GetLibraries: every library known, what it holds and the project it was made for;
/// with `projects` (as GetProjects lists them), which of them use each.
fn libraries_info(projects: Option<&serde_json::Value>) -> serde_json::Value {
    let uses = projects.is_some();
    let locations = ingest::locations::get();
    let projects: Vec<&serde_json::Value> = projects.and_then(|p| p["projects"].as_array()).into_iter().flatten().collect();
    let all = crate::libraries::all();
    let by_library = crate::libraries::parts_by_library_among(&all);
    let held = |library: &str| by_library.get(library).and_then(|ps| crate::media_moves::held_among(ps, library));
    // Each project's media counted by library id, once (a key may name its library by folder).
    let mut known = HashMap::new();
    let counts: Vec<HashMap<String, usize>> = projects
        .iter()
        .map(|p| {
            let mut c: HashMap<String, usize> = HashMap::new();
            for k in p["summary"]["media"].as_object().into_iter().flat_map(|m| m.keys()) {
                if let Some((lib, _)) = key_by_id(&mut known, k).rsplit_once('#') {
                    *c.entry(lib.to_string()).or_default() += 1;
                }
            }
            c
        })
        .collect();
    let rows: Vec<serde_json::Value> = all
        .into_iter()
        .map(|(id, dir, g)| {
            let location = crate::read_speed::location_of(&locations, &dir).map(str::to_string);
            let project = g.as_ref().and_then(|g| {
                let pid = g.info.get("project_id")?;
                Some(serde_json::json!({"id": pid, "name": g.info.get("project_name").cloned().unwrap_or_default()}))
            });
            let info = |k: &str| g.as_ref().and_then(|g| g.info.get(k).cloned());
            serde_json::json!({"id": id, "path": dir.display().to_string(), "online": g.is_some(), "location": location,
                               "media": g.as_ref().map_or(0, |g| g.files), "bytes": g.as_ref().map_or(0, |g| g.bytes), "project": project,
                               "library": info("part_of").unwrap_or_else(|| id.clone()), "machine": info("machine"),
                               "part": info("part").and_then(|n| n.parse::<u32>().ok()).unwrap_or(1),
                               "stock": info("stock").as_deref() == Some("1"), "name": info("name"), "owner": info("owner"),
                               "projects": info("projects").and_then(|t| serde_json::from_str::<Vec<String>>(&t).ok()).unwrap_or_default(),
                               "held_by": held(&info("part_of").unwrap_or_else(|| id.clone())), "copy": info(crate::libraries::COPY).is_some(),
                               "outside": g.as_ref().map_or_else(Vec::new, |g| g.outside.iter().map(|(place, files)| serde_json::json!({"place": place, "files": files})).collect())})
        })
        .map(|mut row: serde_json::Value| {
            if !uses {
                return row;
            }
            let (id, own) = (row["id"].as_str().unwrap_or_default().to_owned(), row["project"]["id"].as_str().map(str::to_owned));
            let used: Vec<serde_json::Value> = projects
                .iter()
                .zip(&counts)
                .filter_map(|(p, c)| {
                    let media = c.get(&id).copied().unwrap_or(0);
                    let is_own = own.is_some() && p["summary"]["id"].as_str() == own.as_deref();
                    (media > 0 || is_own).then(|| serde_json::json!({"path": p["path"], "name": p["name"], "own": is_own, "media": media, "owner": p["owner"]}))
                })
                .collect();
            row["used_by"] = serde_json::Value::Array(used);
            row
        })
        .collect();
    serde_json::Value::Array(rows)
}

#[derive(Default)]
struct LockWatch {
    /// The thread writing this engine's heartbeats.
    beater: Option<crate::locks::Beater>,
    /// The last look for bins and sequences to let go of.
    let_go: Option<Instant>,
    /// The last look at the project's files for what someone else wrote, and its locks.
    looked: Option<Instant>,
    /// Who holds what, who is working in it, and asks, as last looked at (Status).
    holds: Vec<v1::Held>,
    working: Vec<v1::Working>,
    asks: Vec<v1::Ask>,
    /// When each ask for something held here was first seen, by this machine's clock.
    asked: HashMap<PathBuf, Instant>,
    /// The last command a client sent: idle release counts from it.
    touched: Option<Instant>,
    /// What this engine held was let go of for being idle.
    idle: bool,
    /// The open project's lock folder, read on a thread of its own.
    scan: Option<crate::locks::Scanner>,
    /// The open project's files, looked at on a thread of its own for what others wrote.
    looks: Option<crate::locks::Looks>,
    /// When the last reading of it made on the control loop began.
    read_now: Option<Instant>,
}

/// How often the open project's files are looked at for what someone else wrote, and
/// its locks.
const READ_ONLY_LOOK: Duration = Duration::from_millis(500);
/// An ask with no answer for 3 minutes, while the holder's machine has been idle for 1,
/// is given by itself.
const ASK_WAIT_MINUTES: u32 = 3;
const IDLE_ASKED_MINUTES: u32 = 1;
/// The project prop idle release is kept in.
const IDLE_RELEASE: &str = "editbrain.idle_release";

/// The project's own view (its id is always 1), and the key its library is kept under.
const PROJECT_VIEW: u64 = 1;
const PROJECT_LIBRARY: &str = "editbrain.library";
/// A project's setting: whether a sequence is versioned up when it is first changed, and
/// the sequences that were there when it was turned on ({"on", "originals"}).
const VERSION_UP: &str = project::VERSION_UP;
/// A project's setting: where CopyProjectOut copied it from ({"from", "by", "at", "travel", "media"}).
const COPIED: &str = "copied";
/// A library part's mark (in its catalog's info) that it was made with a travel copy open.
const MADE_AWAY: &str = "made_away";

/// Refused while anyone else has the project at `path` open (their engine not stopped).
fn held_elsewhere(path: &Path) -> Result<()> {
    for (u, _, st) in crate::locks::all(path) {
        if u.is_none()
            && let crate::locks::State::Held { holder, stale: false } = st
        {
            return Err(crate::editing::Refused(format!("{} is open on {}", path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), holder.said())).into());
        }
    }
    Ok(())
}

/// The open project's idle release: (on, minutes, by, at). On at 30 minutes until set.
fn idle_release(p: &timeline::Project) -> (bool, u32, String, i64) {
    use timeline::Value;
    let m = match p.props.get(IDLE_RELEASE) {
        Some(Value::Map(m)) => m.clone(),
        _ => Default::default(),
    };
    let on = !matches!(m.get("on"), Some(Value::Bool(false)));
    let minutes = match m.get("minutes") {
        Some(Value::Int(n)) if (1..=1440).contains(n) => *n as u32,
        _ => 30,
    };
    let text = |k: &str| match m.get(k) {
        Some(Value::Text(t)) => t.clone(),
        _ => String::new(),
    };
    let at = match m.get("at") {
        Some(Value::Int(n)) => *n,
        _ => 0,
    };
    (on, minutes, text("by"), at)
}

/// This engine as a lock says it.
fn self_holder() -> crate::locks::Holder {
    let me = crate::machine::this();
    crate::locks::Holder { machine_id: me.id, machine: me.name, user: me.user, pid: std::process::id(), since: unix_now(), beat: 0 }
}

fn unix_now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

/// Project files are named by `.ebp`.
pub const PROJECT_EXT: &str = "ebp";

/// A project path from a client: whole, in a folder that is there.
fn project_path(p: &str) -> Result<PathBuf> {
    let at = PathBuf::from(p);
    ensure!(at.is_absolute(), tx!("a project path is whole, from /: not {p:?}"));
    ensure!(at.parent().is_some_and(Path::is_dir), tx!("{folder} is not a folder", folder = at.parent().unwrap_or(Path::new("/")).display()));
    Ok(at)
}

/// Refused if `path` is in a read-only media location: the engine writes nothing there.
fn writable(path: &Path) -> Result<()> {
    ingest::locations::ensure_writable(path)
}

/// A path for a project file about to be made: whole, in a folder, and named as every
/// system allows (`ingest::names::check`), so the name typed is the one kept.
fn new_project_path(p: &str) -> Result<PathBuf> {
    let at = project_path(p)?;
    writable(&at)?;
    let name = at.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    if let Some(why) = ingest::names::check(name.strip_suffix(".ebp").unwrap_or(&name)) {
        bail!("{why}");
    }
    Ok(at)
}

/// The project's Bins folder (`<name> Bins`, beside `<name>.<ext>`) that `dir` is, or
/// lies inside, with that project's file.
fn bins_folder_holding(dir: &Path) -> Option<(PathBuf, PathBuf)> {
    dir.ancestors().find_map(|d| {
        let stem = d.file_name()?.to_string_lossy().strip_suffix(" Bins")?.to_string();
        let project = d.with_file_name(format!("{stem}.{PROJECT_EXT}"));
        project.is_file().then(|| (d.to_path_buf(), project))
    })
}

/// Project files under `dir`, a few folders deep, leaving out hidden folders (a drive's
/// Trash among them) and a NAS's own (`nas_folder`).
fn find_projects(dir: &Path, depth: u32, out: &mut Vec<PathBuf>) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    for e in entries.flatten() {
        let p = e.path();
        let name = e.file_name();
        let name = name.to_string_lossy();
        let hidden = name.starts_with('.') || nas_folder(&name);
        match e.file_type() {
            Ok(t) if t.is_dir() && !hidden && depth < 4 && !holds_no_projects(dir, &name, &p) => find_projects(&p, depth + 1, out),
            Ok(t) if t.is_file() && !hidden && p.extension().is_some_and(|x| x == PROJECT_EXT) => out.push(p),
            _ => {}
        }
    }
}

/// A folder editbrain keeps that never holds a project: a library (its catalog.db; its
/// media and transcripts folders tens of thousands of files each), or a project's bins
/// ("<name> Bins" beside "<name>.ebp"). Walked, a feature project's library on a NAS cost each
/// GetProjects 2.5 s over SMB.
fn holds_no_projects(parent: &Path, name: &str, dir: &Path) -> bool {
    if dir.join("catalog.db").is_file() {
        return true;
    }
    name.strip_suffix(" Bins").is_some_and(|stem| parent.join(format!("{stem}.{PROJECT_EXT}")).is_file())
}

/// A folder a NAS or a drive keeps for itself: snapshots, a recycle bin, thumbnails.
/// A QNAP share as a project folder holds @Recently-Snapshot, a copy of the
/// share each night; walking it took GetProjects 9 to 17 s over SMB (51,555 entries) and
/// listed each night's copy of a project as a project of its own. QNAP's and Synology's
/// begin with "@" (@Recycle, @Recently-Snapshot, @__thumb, @eaDir); Synology's and
/// Windows' others are named.
fn nas_folder(name: &str) -> bool {
    name.starts_with('@') || matches!(name.to_ascii_lowercase().as_str(), "#recycle" | "#snapshot" | "$recycle.bin" | "system volume information")
}

#[cfg(test)]
mod within_media_tests {
    use super::{frames_there, worse};

    const F: i64 = 29_400_000;

    #[test]
    fn a_piece_within_its_media_passes() {
        assert_eq!(worse(None, (0, 0)), None);
        assert_eq!(worse(Some((0, 0)), (0, 0)), None);
    }

    #[test]
    fn an_end_already_outside_passes_left_alone_or_brought_in() {
        assert_eq!(worse(Some((0, 69 * F)), (0, 69 * F)), None);
        assert_eq!(worse(Some((0, 69 * F)), (0, 60 * F)), None);
        assert_eq!(worse(Some((5 * F, 0)), (2 * F, 0)), None);
        assert_eq!(worse(Some((5 * F, 69 * F)), (0, 0)), None);
    }

    #[test]
    fn an_end_pushed_further_out_or_newly_out_is_refused() {
        assert_eq!(worse(Some((0, 69 * F)), (0, 70 * F)), Some((true, 70 * F)));
        assert_eq!(worse(Some((0, 0)), (0, 1)), Some((true, 1)));
        assert_eq!(worse(Some((0, 0)), (3 * F, 0)), Some((false, 3 * F)));
        // The other end brought in does not pay for it.
        assert_eq!(worse(Some((0, 69 * F)), (F, 60 * F)), Some((false, F)));
        assert_eq!(worse(Some((5 * F, 0)), (0, F)), Some((true, F)));
    }

    #[test]
    fn a_new_piece_is_held_at_both_ends() {
        assert_eq!(worse(None, (0, 2 * F)), Some((true, 2 * F)));
        assert_eq!(worse(None, (F, 0)), Some((false, F)));
    }

    #[test]
    fn a_cut_in_is_told_the_whole_frames_its_source_has() {
        // 87.048 frames of sound, 89 asked: 87 are there.
        assert_eq!(frames_there(89 * F, 89 * F - (87 * F + F / 20), F), 87);
        assert_eq!(frames_there(100 * F, 10 * F, F), 90);
        assert_eq!(frames_there(5 * F, 9 * F, F), 0);
    }
}

#[cfg(test)]
mod command_name_tests {
    use super::*;

    #[test]
    fn a_command_is_named_as_commands_proto_spells_it() {
        let c = |kind| v1::Command { kind: Some(kind), ..Default::default() };
        assert_eq!(command_name(&c(command::Kind::SetMediaLocation(v1::SetMediaLocation { name: "x".into(), path: "/a b(c)".into(), ..Default::default() }))), "set_media_location");
        assert_eq!(command_name(&c(command::Kind::Undo(Default::default()))), "undo");
        assert_eq!(command_name(&v1::Command::default()), "");
    }
}

#[cfg(test)]
mod find_projects_tests {
    use super::*;

    #[test]
    fn libraries_and_bins_folders_are_passed_over() {
        let d = std::env::temp_dir().join(format!("find-projects-lib-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(d.join("lib/media")).unwrap();
        std::fs::write(d.join("lib/catalog.db"), b"").unwrap();
        std::fs::write(d.join("lib/media/inside.ebp"), b"").unwrap();
        std::fs::create_dir_all(d.join("Show Bins")).unwrap();
        std::fs::write(d.join("Show.ebp"), b"").unwrap();
        std::fs::write(d.join("Show Bins/inside.ebp"), b"").unwrap();
        std::fs::create_dir_all(d.join("Other Bins")).unwrap();  // no Other.ebp beside it: looked in
        std::fs::write(d.join("Other Bins/kept.ebp"), b"").unwrap();
        let mut out = Vec::new();
        find_projects(&d, 0, &mut out);
        out.sort();
        assert_eq!(out, vec![d.join("Other Bins/kept.ebp"), d.join("Show.ebp")]);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn nas_folders_are_passed_over() {
        let d = std::env::temp_dir().join(format!("find-projects-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        for sub in ["", "work", "@Recently-Snapshot/GMT-05_2026-11-10_0100", "@Recycle", "#recycle", "$RECYCLE.BIN", ".Trash"] {
            std::fs::create_dir_all(d.join(sub)).unwrap();
            std::fs::write(d.join(sub).join(format!("p.{PROJECT_EXT}")), b"").unwrap();
        }
        let mut found = Vec::new();
        find_projects(&d, 0, &mut found);
        found.sort();
        assert_eq!(found, vec![d.join(format!("p.{PROJECT_EXT}")), d.join("work").join(format!("p.{PROJECT_EXT}"))]);
        let _ = std::fs::remove_dir_all(&d);
    }
}

#[allow(clippy::too_many_arguments)]
fn program(p: &timeline::Project, id: u64, media: &mut MediaCache, canvas: (u32, u32), decode: PoolConfig, follow: bool, silent: &std::collections::BTreeSet<u64>) -> Result<Program> {
    let seq = p.sequence(id)?;
    let asked = canvas;
    let canvas = seq.format().size.unwrap_or(canvas);
    let b = playback::build(p, seq, canvas, media, silent)?;
    let meta = b.info.iter().map(|l| LayerMeta { media_id: 0, path: PathBuf::new(), fit: l.spec.placement, track: l.track }).collect();
    Ok(Program {
        rate: Rate { num: seq.rate.0, den: seq.rate.1 },
        canvas,
        asked,
        layers: b.layers,
        specs: b.info.iter().map(|l| l.spec).collect(),
        meta,
        tracks: b.tracks,
        mix: b.mix.iter().map(|&(_, g, p)| (g, p)).collect(),
        decode,
        sequence: follow.then_some(id),
        shape: b.info,
        problems: b.problems,
        lanes: b.mix.iter().zip(b.lanes).map(|(&(t, _, _), items)| (t, items)).collect(),
        flow: b.flow,
        meters: b.meters,
        view_lut: crate::colour::view_lut(crate::colour::working(p, seq)),
        monitor_lut: crate::colour::monitor_lut(p, crate::colour::working(p, seq)).0,
        color: seq.color(),
        length: timeline::time::frame_flicks(seq.rate.0, seq.rate.1).and_then(|f| {
            let end = seq.tracks.iter().flat_map(|t| &t.items).map(|i| i.start + i.dur).max()?;
            Some((end + f - 1).div_euclid(f))
        }),
    })
}

impl Controller {
    pub fn new(
        settings: Settings,
        render: Sender<RenderMsg>,
        status: Arc<Mutex<RenderStatus>>,
        source: (Sender<RenderMsg>, Arc<Mutex<RenderStatus>>),
        scopes: (Sender<crate::scope::ScopeMsg>, Arc<Mutex<crate::scope::ScopeStatus>>),
        viewer: Option<Box<dyn ViewerControl>>,
        keys: Arc<RwLock<KeyMap>>,
    ) -> Controller {
        let space = settings.working_space;
        *keys.write().unwrap() = settings.keys.clone();
        let preferences = Preferences::load();
        follow_language(&preferences);
        crate::colour::set_viewing_off(preferences.get(crate::colour::VIEWING_LUT_OFF).get(crate::colour::VIEWING_LUT_OFF).is_some_and(|v| v.trim() == "true"));
        let mut editing = Editing::default();
        editing.in_background = true;
        editing.rules = settings.sync_rules;
        let mut media = MediaCache::default();
        media.join_fade = fade_samples(settings.join_fade_ms);
        media.choice.set_shuttle_proxies(settings.shuttle_proxies);
        match ProxyChoice::parse_mode(&settings.proxy_mode) {
            Ok(m) => media.choice.set(m),
            Err(e) => eprintln!("engine settings: proxy_mode {:?}: {e:#}", settings.proxy_mode),
        }
        ingest::locations::set(settings.media_locations.clone());
        ingest::locations::set_adopting(true);
        ingest::worker::set_keep_free(settings.storage().into_iter().map(|(_, p, gb)| (p, gb)).collect());
        // The libraries looked at once, quietly, so the first list of them is quick.
        if let Err(e) = std::thread::Builder::new().name("library-glance".into()).spawn(|| {
            crate::libraries::all();
        }) {
            eprintln!("engine: no thread to look at the libraries: {e}");
        }
        // The machine's fonts found once, quietly, so the first title draws at once.
        title::fonts::warm();
        let fast_track = Arc::new(crate::fast_track::FastTrack::default());
        let maker = Maker::start(media.registry.clone(), fast_track.clone()).expect("starting the proxy maker");
        let ingester = crate::ingesting::Ingester::start(INGEST_WORKERS, fast_track.clone()).expect("starting the ingest workers");
        let transcriber = crate::transcribing::Transcriber::start(fast_track.clone()).expect("starting the transcriber");
        let faces = crate::faces::Finder::start(fast_track.clone()).expect("starting the faces finder");
        let renderer = crate::output::Renderer::new(settings.render_takeover).expect("starting the render queue");
        let parked = Parked { session: None, render: source.0, status: source.1, followed: (0, 0), budget: BudgetState::default() };
        let mut c = Controller {
            title_edit: None,
            matte_view: Vec::new(),
            sound_came: 0,
            sound_made: None,
            mask_edit: None,
            mask_shown: None,
            mask_onion: false,
            edits_made: 0,
            shell_marks: Vec::new(),
            live: None,
            by_hand: None,
            grid: None,
            solving: None,
            stray_asks: Vec::new(),
            fixer: None,
            fix_asks: Vec::new(),
            aside_asks: Vec::new(),
            title_asks: Vec::new(),
            titles_seen: Default::default(),
            rolls: Default::default(),
            particle_jobs: Default::default(),
            media_home: None,
            gather_asks: Vec::new(),
            gathering: Default::default(),
            looks: Vec::new(),
            script_asks: Vec::new(),
            lining: Vec::new(),
            naming: Vec::new(),
            lining_total: 0,
            auto_line_up: Default::default(),
            transform_edit: None,
            waves_sent: [None, None],
            settings,
            preferences,
            held: HashMap::new(),
            relinked: Vec::new(),
            about_due: Default::default(),
            about_quiet: None,
            about_writing: Default::default(),
            lock: LockWatch::default(),
            ingested_keys: HashMap::new(),
            space,
            scopes,
            loudness: audio_dsp::loudness::LoudnessMeter::new(SAMPLE_RATE as f64, 2),
            tap: Vec::new(),
            session: None,
            active: v1::MonitorRole::Record,
            parked,
            gang: None,
            render,
            status,
            viewer,
            window_viewers: [None, None],
            keys,
            commands: 0,
            started: Instant::now(),
            editing,
            media,
            thumbs: crate::thumbs::Thumbs::new(2, fast_track.clone()),
            maker,
            renderer,
            renders: Default::default(),
            making: Default::default(),
            passes: Default::default(),
            segmenting: Default::default(),
            painting: None,
            system: Default::default(),
            drags: Default::default(),
            render_clips: HashMap::new(),
            into_bins: Vec::new(),
            shown_bins: HashMap::new(),
            overflow_bins: HashMap::new(),
            dialogue: dialogue_glue::Dialogue::default(),
            generation: generate_glue::Generation::default(),
            wave_lanes: HashMap::new(),
            plugins_scan_started: false,
            ofx_scan_started: false,
            ingester,
            transcriber,
            fast_track,
            transcribe_ingested: Vec::new(),
            automation: None,
            automation_said: String::new(),
            faces,
            faces_ingested: Vec::new(),
            faces_project: None,
            faces_resumed: false,
            kept_pending: kept_read(),
            kept_looked: None,
            proxy_ingested: Vec::new(),
            read_speeds: Default::default(),
            word_index: crate::word_index::WordIndex::start().map_err(|e| eprintln!("the word index: {e:#}")).ok(),
            words_looked: None,
            words_transcribed: Default::default(),
            bin_reader: crate::bin_reader::BinReader::start(),
            bins: None,
            bins_ready: Vec::new(),
            relink_after_bins: false,
            edit_list_undo: HashMap::new(),
            stream: Hub::default(),
            client: 0,
            followed: (0, 0),
            budget: BudgetState::default(),
            streamed: Default::default(),
        };
        c.follow_cache_size();
        c.location_modes();
        crate::lghelper::set_on(c.preference_bool(crate::lghelper::ON));
        c.fixer = crate::word_fixes::Fixer::start(c.word_index.as_ref().map(|w| w.handle())).map_err(|e| eprintln!("the transcript fixes' thread: {e:#}")).ok();
        c
    }

    /// Swap the parked monitor in for the active one; with `watch`, proxy making and
    /// background renders watch the one now active.
    fn swap_monitors(&mut self, watch: bool) {
        let p = &mut self.parked;
        std::mem::swap(&mut self.session, &mut p.session);
        std::mem::swap(&mut self.render, &mut p.render);
        std::mem::swap(&mut self.status, &mut p.status);
        std::mem::swap(&mut self.followed, &mut p.followed);
        std::mem::swap(&mut self.budget, &mut p.budget);
        self.active = self.other();
        // Proxy making and background renders keep out of the active monitor's way. A
        // session opened while the other was swapped in for a moment must not leave them
        // watching that one; nor may the moment itself: every status swaps the parked
        // monitor in to read it, and watching its still transport even that long let
        // FFmpeg run while the active one played.
        if watch {
            self.maker.watch(self.session.as_ref().map(|s| s.transport.watch()));
            self.renderer.watch(self.session.as_ref().map(|s| s.transport.watch()));
        }
    }

    /// The monitor that is not active.
    fn other(&self) -> v1::MonitorRole {
        if self.active == v1::MonitorRole::Source { v1::MonitorRole::Record } else { v1::MonitorRole::Source }
    }

    /// A command's monitor as the role it names: the active one if it names none.
    fn role(&self, m: i32) -> v1::MonitorRole {
        match v1::MonitorRole::try_from(m).unwrap_or(v1::MonitorRole::MonitorActive) {
            v1::MonitorRole::MonitorActive => self.active,
            r => r,
        }
    }

    /// Run `f` with monitor `role` active, then put back the one that was.
    fn on_monitor<T>(&mut self, role: v1::MonitorRole, f: impl FnOnce(&mut Self) -> T) -> T {
        let swap = role != self.active;
        if swap {
            self.swap_monitors(false);
        }
        let out = f(self);
        if swap {
            self.swap_monitors(true);
        }
        out
    }

    pub fn run(mut self, rx: Receiver<Request>) {
        let mut published = Instant::now();
        loop {
            // Publish at least every tick, even while requests keep coming.
            let wait = TICK.saturating_sub(published.elapsed());
            let req = match rx.recv_timeout(wait) {
                Ok(req) => req,
                Err(RecvTimeoutError::Timeout) => {
                    self.publish();
                    published = Instant::now();
                    self.serve_after_bins(&mut published);
                    self.serve_generates(&mut published);
                    self.finish_solve();
                    self.finish_strays();
                    self.finish_gathers();
                    self.finish_word_fixes();
                    self.finish_scripts();
                    self.finish_asides();
                    self.finish_titles();
                    self.follow_line_up();
                    self.follow_naming();
                    self.follow_auto_line_up();
                    continue;
                }
                Err(RecvTimeoutError::Disconnected) => break,
            };
            self.serve(req, &mut published);
            self.serve_after_bins(&mut published);
            self.serve_generates(&mut published);
            self.finish_solve();
            self.finish_strays();
            self.finish_gathers();
            self.finish_word_fixes();
            self.finish_scripts();
            self.finish_asides();
            self.finish_titles();
            self.follow_line_up();
            self.follow_naming();
            self.follow_auto_line_up();
        }
        self.editing.close_for_good();
        self.session = None;
        self.parked.session = None;
        let _ = self.render.send(RenderMsg::Stop);
        let _ = self.parked.render.send(RenderMsg::Stop);
        if let Some(v) = &self.viewer {
            let _ = v.send(ViewerEvent::Quit);
        }
    }

    /// Whole-project work whose bins are now in, run again: each read there and then if
    /// any is still not (one that couldn't be read says why).
    fn serve_after_bins(&mut self, published: &mut Instant) {
        if self.bins_ready.is_empty() && !self.relink_after_bins {
            return;
        }
        self.editing.in_background = false;
        for req in std::mem::take(&mut self.bins_ready) {
            self.serve(req, published);
        }
        if std::mem::take(&mut self.relink_after_bins)
            && let Err(e) = self.follow_moved()
        {
            eprintln!("relinking moved media: {e:#}");
        }
        self.editing.in_background = true;
    }

    /// One request answered; whole-project work finding bins not read waits for them
    /// (read in the background), answered once they are in.
    fn serve(&mut self, req: Request, published: &mut Instant) {
        {
            let again = bins_work(&req.msg).map(|what| (what, req.msg.clone()));
            self.client = req.client;
            self.editing.client = req.client;
            let out = match req.msg.kind {
                Some(client_message::Kind::Subscribe(sub)) => {
                    if let Some(tx) = req.events {
                        // Anything not yet published goes out first, so the new
                        // subscriber's starting state is where everyone else stands.
                        self.publish();
                        let (st, tr) = (self.stream_status(), self.transport_state());
                        let mut p = self.editing.update().unwrap_or_default();
                        p.reload = true;
                        self.stream.add(tx, &sub, st, tr, p);
                    }
                    return;
                }
                Some(client_message::Kind::Command(c)) => {
                    let id = c.id;
                    // A sync by sound runs on its own thread, answered when it is done.
                    if let (Some(command::Kind::SolveSync(x)), 0) = (&c.kind, c.transaction) {
                        self.start_solve(x, id, req.client, req.reply);
                        return;
                    }
                    // Chosen clips lined up by their sound: the same thread, the clips
                    // made when it is done.
                    if let (Some(kind), 0) = (&c.kind, c.transaction)
                        && sync_pairs::by_sound(kind)
                    {
                        self.start_chosen(kind, id, req.client, req.reply);
                        return;
                    }
                    // What taking in would find (a dry run): the library's folders looked
                    // through on a thread of its own, answered when it has.
                    if let (Some(command::Kind::TakeInMedia(t)), 0) = (&c.kind, c.transaction)
                        && t.dry_run
                    {
                        self.start_strays(t, id, req.client, req.reply);
                        return;
                    }
                    // A project's media gathered: the catalogs read on a thread of their
                    // own, the relinks made and the command answered when they are (every
                    // bin read first: a clip of one not read would be passed over).
                    if let (Some(command::Kind::GatherMedia(g)), 0) = (&c.kind, c.transaction) {
                        if let (Some((what, msg)), true) = (again, self.editing.need_all_bins().is_err()) {
                            self.wait_for_bins(Some(Request { msg, reply: req.reply, client: req.client, events: None }), what);
                            return;
                        }
                        self.start_gather(g, id, req.client, req.reply);
                        return;
                    }
                    // A shot made waits for what the worker says of the models, asked for
                    // the first time (and again for this machine's, said a while ago).
                    if let (Some(command::Kind::Generate(x)), 0) = (&c.kind, c.transaction)
                        && self.generate_waits(x)
                    {
                        self.generation.wait(Request { msg: v1::ClientMessage { kind: Some(client_message::Kind::Command(c)) }, reply: req.reply, client: req.client, events: None });
                        return;
                    }
                    // A title's file is read or written on a thread of its own, the edit
                    // that follows made and the command answered when it has; a particle
                    // clip's sprite likewise.
                    if let (Some(kind), 0) = (&c.kind, c.transaction)
                        && let Some(name) = titles_glue::aside_name(kind).or_else(|| particle_glue::aside_name(kind)).or_else(|| settings_file_glue::aside_name(kind))
                    {
                        self.client = req.client;
                        self.editing.client = req.client;
                        let started = if particle_glue::aside_name(kind).is_some() {
                            self.start_particles(kind)
                        } else if settings_file_glue::aside_name(kind).is_some() {
                            self.start_settings(kind)
                        } else {
                            self.start_title(kind)
                        };
                        match started {
                            Ok((rx, then)) => {
                                self.publish();
                                self.wait_for_title(id, req.client, name, req.reply, rx, then);
                            }
                            Err(e) => match (e.is::<crate::editing::NeedsAllBins>(), again) {
                                (true, Some((what, msg))) => self.wait_for_bins(Some(titles_glue::again(msg, req.reply, req.client)), what),
                                _ => self.answer(req.reply, req.client, id, name, Err(e)),
                            },
                        }
                        return;
                    }
                    // A transcript fix is written on the fixes' thread, answered when it is.
                    if let (Some(kind), 0) = (&c.kind, c.transaction)
                        && let Some(name) = word_fix_glue::fix_name(kind)
                    {
                        self.start_word_fix(kind, name, id, req.client, req.reply);
                        return;
                    }
                    // A script is read on a thread of its own, answered when it is in the
                    // project (the script there is found first: that may need every bin).
                    if let (Some(command::Kind::LoadScript(l)), 0) = (&c.kind, c.transaction) {
                        if let (false, Some((what, msg))) = (l.dry_run, again)
                            && self.script_needs_bins()
                        {
                            self.wait_for_bins(Some(Request { msg, reply: req.reply, client: req.client, events: None }), what);
                            return;
                        }
                        self.start_script(l, id, req.client, req.reply);
                        return;
                    }
                    // A picture cut from a frame, a voice named and readings lined up by
                    // their sound read libraries on a thread of their own, answered after.
                    if let (Some(kind), 0) = (&c.kind, c.transaction)
                        && let Some(name) = characters_glue::aside_name(kind)
                    {
                        self.start_aside_command(kind, name, id, req.client, req.reply);
                        return;
                    }
                    let name = command_name(&c);
                    let t0 = Instant::now();
                    let had = self.editing.loaded().len();
                    let moves = matches!(c.kind, Some(command::Kind::Undo(_) | command::Kind::Redo(_) | command::Kind::GoToVersion(_) | command::Kind::GoToStep(_)));
                    let r = self.command(c);
                    if moves && r.is_ok() {
                        self.titles_follow(req.client);
                    }
                    self.say_read_many(had, &name);
                    if t0.elapsed() >= SLOW_STEP {
                        // (Named by command_name, which formats the name alone.)
                        eprintln!("slow: command {} took {:.2} s", if name.is_empty() { "?" } else { &name }, t0.elapsed().as_secs_f64());
                    }
                    if let (Err(e), Some((what, msg))) = (&r, again)
                        && e.is::<crate::editing::NeedsAllBins>()
                    {
                        self.wait_for_bins(Some(Request { msg, reply: req.reply, client: req.client, events: None }), what);
                        return;
                    }
                    self.commands += 1;
                    self.publish();
                    *published = Instant::now();
                    if !self.stream.is_empty() {
                        self.stream.command(v1::CommandDone {
                            client: req.client,
                            id,
                            name,
                            ok: r.is_ok(),
                            error: r.as_ref().err().map(|e| format!("{e:#}")).unwrap_or_default(),
                            error_shown: r.as_ref().err().map(text::shown).unwrap_or_default(),
                        });
                    }
                    server_message::Kind::Reply(v1::CommandReply {
                        id,
                        ok: r.is_ok(),
                        created: r.as_ref().map(|r| r.0).unwrap_or(0),
                        result_json: r.as_ref().map(|r| r.1.clone()).unwrap_or_default(),
                        refused: r.as_ref().err().is_some_and(|e| e.chain().any(|c| c.is::<crate::editing::Refused>())),
                        error_shown: r.as_ref().err().map(text::shown).unwrap_or_default(),
                        error: r.err().map(|e| format!("{e:#}")).unwrap_or_default(),
                        state_version: self.editing.version(),
                    })
                }
                Some(client_message::Kind::Query(v1::Query { id, kind: Some(query::Kind::ListMedia(l)) })) if l.ids.len() > FEW_MEDIA || l.ids.is_empty() => {
                    // A whole library: listed off this thread, answered when it is. Asked for by
                    // its id, it is looked for patiently (libraries::patiently), as other commands
                    // on a library by name are: a library just moved or copied was refused while a
                    // search of the media locations was still walking.
                    let reply = req.reply;
                    let listing = std::thread::Builder::new().name("list media".into()).spawn(move || {
                        use query_reply::Kind as Reply; // not spelled out: the API reference pairs queries and replies by reading this file
                        let t0 = Instant::now();
                        let (kind, error) = match crate::libraries::patiently(|| list_media(&l)) {
                            Ok(k) => (Some(Reply::Media(k)), Default::default()),
                            Err(e) => (None, crate::controller::both(&e)),
                        };
                        if t0.elapsed() >= SLOW_STEP {
                            eprintln!("slow: listing library {} took {:.2} s (on its own thread)", l.library, t0.elapsed().as_secs_f64());
                        }
                        if let Some(tx) = reply {
                            let _ = tx.send(v1::ServerMessage { kind: Some(server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })) });
                        }
                    });
                    if let Err(e) = listing {
                        eprintln!("list media: no thread for it: {e}");
                    }
                    return;
                }
                Some(client_message::Kind::Query(v1::Query { id, kind: Some(query::Kind::Outside(q)) })) => {
                    // What a library uses outside its folders: its catalogs read off this thread.
                    let reply = req.reply;
                    let asked = std::thread::Builder::new().name("library outside".into()).spawn(move || {
                        use query_reply::Kind as Reply; // not spelled out: the API reference pairs queries and replies by reading this file
                        let (kind, error) = match outside_json(&q.library) {
                            Ok(json) => (Some(Reply::Outside(v1::Outside { json })), Default::default()),
                            Err(e) => (None, crate::controller::both(&e)),
                        };
                        if let Some(tx) = reply {
                            let _ = tx.send(v1::ServerMessage { kind: Some(server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })) });
                        }
                    });
                    if let Err(e) = asked {
                        eprintln!("library outside: no thread for it: {e}");
                    }
                    return;
                }
                Some(client_message::Kind::Query(v1::Query { id, kind: Some(kind @ (query::Kind::Projects(_) | query::Kind::Libraries(_) | query::Kind::ProjectsAndLibraries(_))) })) => {
                    // The projects listed (and, from them, what uses each library): off
                    // this thread, with what it needs of the engine taken here.
                    // The projects to choose from are listed without each one's media.
                    let media = !matches!(&kind, query::Kind::Projects(q) if !q.media);
                    let (ask, reply) = (self.projects_ask_with(media), req.reply);
                    let open_own = if matches!(&kind, query::Kind::ProjectsAndLibraries(_)) { self.own_library() } else { None };
                    let listing = std::thread::Builder::new().name("list projects".into()).spawn(move || {
                        use query_reply::Kind as Reply; // not spelled out: the API reference pairs queries and replies by reading this file
                        let t0 = Instant::now();
                        // The libraries alone (their first listing after a start looks at
                        // each one's catalog: 0.8 s with one on shared storage), or with
                        // what uses each, which the projects say.
                        let (kind, error, what) = match &kind {
                            query::Kind::Libraries(q) if !q.uses => (Some(Reply::Libraries(v1::LibraryList { json: libraries_info(None).to_string() })), Default::default(), "the libraries"),
                            query::Kind::ProjectsAndLibraries(_) => match list_projects(&ask) {
                                Ok(p) => (
                                    Some(Reply::ProjectsAndLibraries(v1::ProjectsAndLibraries { json: project_media::projects_and_libraries(&p, &libraries_info(Some(&p)), open_own.as_deref()).to_string() })),
                                    Default::default(),
                                    "the projects and libraries",
                                ),
                                Err(e) => (None, crate::controller::both(&e), "the projects and libraries"),
                            },
                            query::Kind::Libraries(_) => match list_projects(&ask) {
                                Ok(p) => (Some(Reply::Libraries(v1::LibraryList { json: libraries_info(Some(&p)).to_string() })), Default::default(), "the libraries and what uses each"),
                                Err(e) => (None, crate::controller::both(&e), "the libraries"),
                            },
                            query::Kind::Projects(q) if q.recent_only => (Some(Reply::Projects(v1::ProjectList { json: recent_projects(&ask).to_string() })), Default::default(), "the recent projects"),
                            _ => match list_projects_as(&ask, media) {
                                Ok(p) => (Some(Reply::Projects(v1::ProjectList { json: p.to_string() })), Default::default(), "the projects"),
                                Err(e) => (None, crate::controller::both(&e), "the projects"),
                            },
                        };
                        if t0.elapsed() >= SLOW_STEP {
                            eprintln!("slow: listing {what} took {:.2} s (on its own thread)", t0.elapsed().as_secs_f64());
                        }
                        if let Some(tx) = reply {
                            let _ = tx.send(v1::ServerMessage { kind: Some(server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })) });
                        }
                    });
                    if let Err(e) = listing {
                        eprintln!("list projects: no thread for it: {e}");
                    }
                    return;
                }
                Some(client_message::Kind::Query(v1::Query { id, kind: Some(query::Kind::ProjectMedia(q)) })) => {
                    // The project's media read from its catalogs on a thread of its own: a
                    // library of thousands on shared storage takes seconds.
                    let ask = self.project_media_ask(q.others);
                    let reply = req.reply;
                    let reading = std::thread::Builder::new().name("project media".into()).spawn(move || {
                        use query_reply::Kind as Reply; // not spelled out: the API reference pairs queries and replies by reading this file
                        let t0 = Instant::now();
                        let (kind, error) = match project_media::answer(&ask) {
                            Ok(m) => (Some(Reply::ProjectMedia(m)), Default::default()),
                            Err(e) => (None, crate::controller::both(&e)),
                        };
                        if t0.elapsed() >= SLOW_STEP {
                            eprintln!("slow: the project's media took {:.2} s (on its own thread)", t0.elapsed().as_secs_f64());
                        }
                        if let Some(tx) = reply {
                            let _ = tx.send(v1::ServerMessage { kind: Some(server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })) });
                        }
                    });
                    if let Err(e) = reading {
                        eprintln!("project media: no thread for it: {e}");
                    }
                    return;
                }
                Some(client_message::Kind::Query(v1::Query { id, kind: Some(query::Kind::IngestCheck(q)) })) if q.clips.len() == 1 => {
                    // One clip looked at for the sync report: what it needs of the
                    // project and the media taken here, the looking (its file probed,
                    // its sound read) on a thread of its own. The Sync panel asks a clip
                    // at a time, several at once, then for the report of them all.
                    use query_reply::Kind as Reply; // not spelled out: the API reference pairs queries and replies by reading this file
                    let reply = req.reply;
                    let send = move |r: Result<serde_json::Value>| {
                        let (kind, error) = match r {
                            Ok(j) => (Some(Reply::SyncReport(v1::SyncReport { json: j.to_string() })), Default::default()),
                            Err(e) => (None, crate::controller::both(&e)),
                        };
                        if let Some(tx) = reply {
                            let _ = tx.send(v1::ServerMessage { kind: Some(server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })) });
                        }
                    };
                    let t0 = Instant::now();
                    let named = self.editing.ensure_named(&format!("{q:?}"), false);
                    let t1 = t0.elapsed();
                    let prepared = match named.and_then(|_| self.editing.model()) {
                        Ok(p) => crate::sync_report::prepare(p, &mut self.media, q.clips[0]),
                        Err(e) => Err(e),
                    };
                    if t0.elapsed() >= Duration::from_millis(50) {
                        eprintln!("slow: a clip made ready for the sync look took {:.0} ms on the engine's thread (its bin read {:.0})", t0.elapsed().as_secs_f64() * 1e3, t1.as_secs_f64() * 1e3);
                    }
                    match prepared {
                        Ok(crate::sync_report::Looked::Seen(s)) => send(Ok(crate::sync_report::report_of_one(*s))),
                        Ok(crate::sync_report::Looked::Todo(prep)) => {
                            let looking = std::thread::Builder::new().name("sync look".into()).spawn(move || send(crate::sync_report::finish(*prep).map(crate::sync_report::report_of_one)));
                            if let Err(e) = looking {
                                eprintln!("sync look: no thread for it: {e}");
                            }
                        }
                        Err(e) => send(Err(e)),
                    }
                    return;
                }
                Some(client_message::Kind::Query(v1::Query { id, kind: Some(kind) })) if characters_glue::is_aside(&kind) => {
                    // What reads the takes' faces, words or sound: what it needs of the
                    // project taken here, the reading on a thread of its own.
                    match self.aside(kind) {
                        Ok(job) => {
                            self.run_aside(id, req.reply, job);
                            return;
                        }
                        Err(e) => {
                            if let (true, Some((what, msg))) = (e.is::<crate::editing::NeedsAllBins>(), again) {
                                self.wait_for_bins(Some(Request { msg, reply: req.reply, client: req.client, events: None }), what);
                                return;
                            }
                            server_message::Kind::QueryReply(v1::QueryReply { id, error: format!("{e:#}"), error_shown: text::shown(&e), kind: None })
                        }
                    }
                }
                Some(client_message::Kind::Query(q)) => {
                    let id = q.id;
                    // Named when anyone is subscribed (the shell always is).
                    let name = if self.stream.is_empty() { String::new() } else { query_name(&q) };
                    let (t0, had) = (Instant::now(), self.editing.loaded().len());
                    let r = self.query(q);
                    if t0.elapsed() >= SLOW_STEP {
                        eprintln!("slow: query {} took {:.2} s", if name.is_empty() { "?" } else { &name }, t0.elapsed().as_secs_f64());
                    }
                    self.say_read_many(had, &name);
                    if let (Err(e), Some((what, msg))) = (&r, again)
                        && e.is::<crate::editing::NeedsAllBins>()
                    {
                        self.wait_for_bins(Some(Request { msg, reply: req.reply, client: req.client, events: None }), what);
                        return;
                    }
                    let (kind, error) = match r {
                        Ok(k) => (Some(k), Default::default()),
                        Err(e) => (None, crate::controller::both(&e)),
                    };
                    server_message::Kind::QueryReply(v1::QueryReply { id, error: error.0, error_shown: error.1, kind })
                }
                None => server_message::Kind::Reply(v1::CommandReply { id: 0, ok: false, error: "empty message".into(), error_shown: String::new(), state_version: self.editing.version(), created: 0, result_json: String::new(), refused: false }),
            };
            if let Some(tx) = req.reply {
                let _ = tx.send(v1::ServerMessage { kind: Some(out) });
            }
        }
    }

    /// Whole-project work `what` waiting for every bin: the bins not read yet read on
    /// the reading thread (one job for all the work waiting), `req` answered once
    /// they are in (none: moved media to relink then).
    fn wait_for_bins(&mut self, req: Option<Request>, what: &str) {
        match &mut self.bins {
            Some(j) => {
                if !j.what.contains(what) {
                    j.what = format!("{}; {what}", j.what);
                }
            }
            None => {
                let files = self.editing.unread_files();
                let total = files.len();
                // Waiting from the first file if the picture moves now.
                let moving = self.picture_moving();
                self.bin_reader.set_paused(moving);
                self.bin_reader.read(files);
                eprintln!("{what}: reading {total} bin{} and sequences in the background", if total == 1 { "" } else { "s" });
                self.bins = Some(BinsJob { what: what.to_owned(), total, received: 0, paused: moving, project: self.editing.path().map(Path::to_path_buf), waiting: Vec::new(), started: Instant::now() });
            }
        }
        let j = self.bins.as_mut().expect("just made");
        match req {
            Some(r) => j.waiting.push(r),
            None => self.relink_after_bins = true,
        }
    }

    /// What the reading thread has read for whole-project work, merged a few at a time
    /// while the picture is still (it waits too while the picture moves); once every
    /// bin is in, or the project changed, the work waiting runs again.
    fn follow_bin_reading(&mut self, moving: bool) {
        let Some(j) = &mut self.bins else { return };
        self.bin_reader.set_paused(moving);
        j.paused = moving;
        let project = self.editing.path().map(Path::to_path_buf);
        let mut over = project != j.project;
        if !moving && !over {
            // A few at a time: the controller answers other requests between.
            let t0 = Instant::now();
            while t0.elapsed() < BINS_MERGE_EACH {
                let got = self.bin_reader.take(4);
                if got.is_empty() {
                    break;
                }
                j.received += got.len();
                let parsed: Vec<project::Parsed> = got
                    .into_iter()
                    .filter_map(|(_, u, r)| r.map_err(|e| eprintln!("reading {u:?} in the background: {e}")).ok())
                    .collect();
                if let Err(e) = self.editing.merge_parsed(parsed) {
                    eprintln!("merging bins read in the background: {e:#}");
                }
            }
            over = j.received >= j.total || self.editing.unread_files().is_empty();
        }
        if over {
            let j = self.bins.take().expect("there");
            self.bin_reader.cancel();
            eprintln!("{}: {} read in the background in {} ms", j.what, j.received, j.started.elapsed().as_millis());
            if project != j.project {
                // Asked of a project no longer the one open: refused, never run on another.
                let why = format!("the project was closed before {} could run: ask again", j.what);
                for req in j.waiting {
                    let out = match req.msg.kind {
                        Some(client_message::Kind::Command(c)) => server_message::Kind::Reply(v1::CommandReply { id: c.id, ok: false, error: why.clone(), error_shown: String::new(), state_version: self.editing.version(), created: 0, result_json: String::new(), refused: true }),
                        Some(client_message::Kind::Query(q)) => server_message::Kind::QueryReply(v1::QueryReply { id: q.id, error: why.clone(), error_shown: String::new(), kind: None }),
                        _ => continue,
                    };
                    if let Some(tx) = req.reply {
                        let _ = tx.send(v1::ServerMessage { kind: Some(out) });
                    }
                }
                return;
            }
            self.bins_ready.extend(j.waiting);
        }
    }

    /// The active monitor plays (not paused, nor held at a limit).
    fn picture_moving(&self) -> bool {
        self.session.as_ref().is_some_and(|s| matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0) && s.transport.limit() == Limit::None)
    }

    /// Send the state stream whatever changed, and tell the project file whether the
    /// picture moves.
    fn publish(&mut self) {
        // Each step timed: one that holds the engine past SLOW_STEP is logged by name, so
        // a stall (the shell waiting on an answer) can be traced to what caused it.
        let mut clock = Clock::new();
        let moving = self.picture_moving();
        self.editing.set_moving(moving);
        file_checks::set_moving(moving);
        crate::waveforms::set_moving(moving);
        self.measure_copy(moving);
        clock.lap("measure_copy");
        self.follow_project_mode();
        // Locations made for media used where it lies (`locations::adopt`): kept.
        let adopted = ingest::locations::take_adopted();
        if !adopted.is_empty() {
            for a in adopted {
                eprintln!("media location {} made at {}{}, for media used where it lies", a.name, a.at.display(), if a.read_only { ": read-only (a network share)" } else { "" });
                self.settings.media_locations.put(&a.name, a.at);
                self.settings.media_locations.linked.insert(a.name.clone());
                if a.read_only {
                    self.settings.media_locations.read_only.insert(a.name);
                }
            }
            if let Err(e) = self.settings.save() {
                eprintln!("saving engine settings: {e:#}");
            }
        }
        // A walk of a read-only location for missing files waits while the picture moves.
        ingest::locations::set_busy(self.picture_moving());
        // A search for missing files found some: what plays is built again with them, and
        // background rendering plans again (what it planned had them missing).
        if ingest::locations::take_found() && self.media.forget_missing() {
            self.replay_all();
            self.making.planned = None;
        }
        self.follow_into_bins();
        clock.lap("follow_into_bins");
        if let Some(s) = &mut self.session
            && let Err(e) = s.transport.stop_if_reached()
        {
            eprintln!("stopping at the end of a play once: {e:#}");
        }
        self.follow_dialogue();
        clock.lap("follow_dialogue");
        self.follow_generate();
        clock.lap("follow_generate");
        self.follow_rolls();
        clock.lap("follow_rolls");
        self.follow_particles();
        clock.lap("follow_particles");
        if !self.plugins_scan_started {
            // This machine's sound output, as its preference says (stereo unless set).
            let name = self.preferences.get(crate::buses::OUTPUT).get(crate::buses::OUTPUT).and_then(|v| serde_json::from_str::<String>(v).ok()).unwrap_or_default();
            if let Err(e) = crate::buses::set_output(&name) {
                eprintln!("{e:#}");
            }
            if crate::buses::output() != audio::graph::Layout::Stereo {
                self.replay_all();
            }
            // A look for new or changed plugins at start, unless turned off.
            self.plugins_scan_started = true;
            if !self.preference_bool("plugins.no_scan_at_start") {
                crate::plugin_glue::start_scan(false, None);
            }
        }
        // Edits made in plugins' own windows: each finished one an undo step.
        for ev in plugins::poll_editors() {
            self.plugin_editor_event(ev);
        }
        if !self.ofx_scan_started {
            self.ofx_scan_started = true;
            if !self.preference_bool("ofx.no_scan_at_start") {
                crate::ofx_glue::start_scan(false);
            }
        }
        self.shots_tick();
        if crate::ofx_glue::take_changed() {
            // A plugin came, went or changed version: an effect of it is another effect.
            let _ = self.follow_timeline();
        }
        if crate::plugin_glue::take_changed() {
            // Plugins came or went: what plays built again (a missing one may be here now).
            let _ = self.follow_timeline();
        }
        self.follow_full();
        self.follow_about();
        clock.lap("follow_about");
        self.follow_lock();
        clock.lap("follow_lock");
        self.follow_transcribe_ingested();
        self.follow_faces(moving);
        self.follow_automation();
        self.follow_moves();
        self.follow_media_home();
        self.follow_gather();
        self.follow_kept();
        clock.lap("follow_transcribe_ingested");
        self.follow_proxy_ingested();
        clock.lap("follow_proxy_ingested");
        self.follow_read_speeds();
        clock.lap("follow_read_speeds");
        self.follow_word_index();
        clock.lap("follow_word_index");
        self.follow_bin_reading(moving);
        clock.lap("follow_bin_reading");
        self.follow_replaced();
        clock.lap("follow_replaced");
        for role in [v1::MonitorRole::Source, v1::MonitorRole::Record] {
            self.follow_waves(role);
        }
        clock.lap("follow_waves");
        if self.budget.checked.is_none_or(|t| t.elapsed() >= BUDGET_EVERY) {
            self.budget.checked = Some(Instant::now());
            if let Err(e) = self.follow_budget(moving) {
                eprintln!("proxy budget: {e:#}");
            }
        }
        clock.lap("follow_budget");
        // Each timed apart (a 10.7 s hold under one name at
        // a feature project's opening did not say which of these it was).
        self.follow_renders();
        clock.lap("follow_renders");
        self.follow_background(moving);
        clock.lap("follow_background");
        self.follow_passes(moving);
        clock.lap("follow_passes");
        self.follow_flow(moving);
        clock.lap("follow_flow");
        self.follow_segmenting();
        clock.lap("follow_segmenting");
        crate::paint::set_project(self.editing.path());
        self.follow_analytics();
        clock.lap("follow_analytics");
        self.follow_cache(moving);
        clock.lap("follow_cache");
        self.follow_sound_files();
        clock.lap("follow_sound_files");
        // Taken every tick: with no one subscribed they are dropped, not kept for the
        // next subscriber (who is sent the state as it is then).
        let views = self.editing.take_views();
        if self.stream.is_empty() {
            return;
        }
        self.stream.catch_up();
        clock.lap("catch_up");
        let st = self.stream_status();
        clock.lap("stream_status");
        self.stream.status(st);
        let tr = self.transport_state();
        self.stream.transport(tr);
        let editing = &self.editing;
        self.stream.project(editing.key(), || editing.update().unwrap_or_default(), |since| editing.updates_json(since));
        for v in views {
            self.stream.view(v);
        }
        clock.lap("stream_project");
    }

    /// Status as the state stream sends it: settings and state, without the counters
    /// and the playhead (which the transport events carry).
    fn stream_status(&mut self) -> v1::Status {
        let mut st = self.status();
        st.commands = 0;
        st.position = 0;
        st.frame = 0;
        st.motion_num = 0;
        st.motion_den = 0;
        st.limit = 0;
        st.pacer = None;
        st.audio = None;
        st.render = None;
        st.decode = None;
        if let Some(m) = &mut st.proxy_maker {
            m.speed = 0.0;
        }
        // Progress to a tenth of a percent and whole seconds: not a status every tick.
        for r in &mut st.renders {
            r.done = (r.done * 1000.0).floor() / 1000.0;
            r.seconds = r.seconds.floor();
            r.seconds_left = r.seconds_left.ceil();
        }
        for l in &mut st.layers {
            l.shown_frame = 0;
        }
        for d in &mut st.dialogue {
            d.progress = (d.progress * 100.0).floor() / 100.0;
        }
        if let Some(s) = &mut st.scopes {
            s.frames = 0;
            s.max_us = 0;
        }
        // The playhead is Transport's: here it would make a status every frame. The
        // refresh, measured, wanders (59.4 one moment, 60.1 the next, more on a monitor
        // parked while the other plays: past the hertz held): the rate of
        // the screen it is within reach of, as the screen reports it, else a whole number
        // changed only by a hertz or more, as a change of screen does. The copy speed,
        // measured as proxies copy, only by a tenth.
        let (hz, copy) = &mut self.streamed;
        for m in &mut st.monitors {
            m.frame = 0;
            if let Some(v) = &mut m.viewer {
                let mut last = hz.get(&m.monitor).copied();
                v.display_hz = held(&mut last, screen_rate(v.display_hz, &v.screens), 1.0).round();
                hz.insert(m.monitor, last.unwrap_or_default());
            }
        }
        if let Some(v) = &mut st.viewer {
            let mut last = hz.get(&0).copied();
            v.display_hz = held(&mut last, screen_rate(v.display_hz, &v.screens), 1.0).round();
            hz.insert(0, last.unwrap_or_default());
        }
        if let Some(b) = &mut st.proxy_budget {
            b.copy_mb_s = held(copy, b.copy_mb_s, b.copy_mb_s * 0.1);
        }
        st
    }

    fn transport_state(&self) -> v1::Transport {
        let Some(s) = &self.session else { return v1::Transport { monitor: self.active as i32, ..Default::default() } };
        let limit = s.transport.limit();
        let (motion_num, motion_den) = match s.transport.motion() {
            Motion::Playing { num, den } if limit == Limit::None => (num as i64, den as i64),
            _ => (0, 1),
        };
        v1::Transport {
            session_open: true,
            sequence: s.sequence.unwrap_or(0),
            rate_num: s.rate.num as i64,
            rate_den: s.rate.den as i64,
            frame: s.transport.frame(),
            position: s.transport.position(),
            motion_num,
            motion_den,
            limit: match limit {
                Limit::None => v1::TimelineLimit::None,
                Limit::Start => v1::TimelineLimit::Start,
                Limit::End => v1::TimelineLimit::End,
            } as i32,
            end_frame: s.transport.end().unwrap_or(0),
            monitor: self.active as i32,
            clip: s.clip.unwrap_or(0),
            timecode_start: s.timecode_start,
        }
    }

    /// The render thread's answer to a message. It is slow only when the GPU is: after
    /// a window is destroyed under a swapchain the driver can hold it 16 s or so before
    /// it says the device is lost, and making a new one can take as long. That is waited
    /// out, for an answer given up on would still be acted on later: a client told "no"
    /// would find it done.
    fn render_answer<T>(&self, rx: Receiver<Result<T>>) -> Result<T> {
        rx.recv_timeout(RENDER_ANSWER).map_err(|_| anyhow!("the render thread did not answer in {} s", RENDER_ANSWER.as_secs()))?  // not text
    }

    fn session(&mut self) -> Result<&mut Session> {
        self.session.as_mut().ok_or_else(|| anyhow!(tx!("no session is open")))
    }

    /// Apply a command; returns the id of what it created (editing commands) or 0, and
    /// any result it reports as JSON.
    /// The slates in use set from the open project and this machine's default
    /// (slates.rs), before anything reads a clip's name.
    fn sync_slates(&self) {
        let default = self.preferences.get(crate::slates::DEFAULT).get(crate::slates::DEFAULT).map(|v| v.trim().trim_matches('"').to_string()).unwrap_or_default();
        let prop = self.editing.model().ok().and_then(|p| p.props.get(crate::slates::PROP)).and_then(|v| serde_json::to_string(v).ok()).unwrap_or_default();
        crate::slates::of(&prop, &default);
    }

    fn command(&mut self, c: v1::Command) -> Result<(u64, String)> {
        use command::Kind as K;
        let kind = c.kind.ok_or_else(|| anyhow!("command has no kind"))?;  // not text
        self.sync_slates();
        // Someone at work here: idle release counts from now, and what was let go of for
        // being idle is taken back by the next change.
        self.lock.touched = Some(Instant::now());
        self.lock.idle = false;
        // Ganged, a move of the active monitor's playhead moves the other's with it.
        let moves = self.gang.is_some()
            && matches!(kind, K::Play(_) | K::Pause(_) | K::SetRate(_) | K::Shuttle(_) | K::Seek(_) | K::SeekFrame(_) | K::Step(_) | K::ScrubTo(_));
        let stops = matches!(&kind, K::Pause(_)) || matches!(&kind, K::Shuttle(s) if s.direction == 0);
        let history = matches!(kind, K::Undo(_) | K::Redo(_) | K::GoToVersion(_) | K::GoToStep(_) | K::Abort(_));
        let out = self.command_kind(c.id, c.transaction, kind);
        // Takes or a scene's lines may have come back or gone: each scene changed is lined
        // up again.
        if history && out.is_ok() {
            self.line_up_due(&[]);
        }
        // An edit took a bin or sequence (or let one go): Status says so at once.
        if std::mem::take(&mut self.editing.holding.lock().unwrap().changed)
            && let Some(path) = self.editing.path().map(Path::to_path_buf)
        {
            self.look_at_locks(&path, true);
        }
        if moves && out.is_ok() {
            if stops {
                // A pause lands at the next audio block, a moment after this: the playhead
                // can still cross into the next frame. Ganged, hold it on the frame the
                // other monitor is placed from, so the two stop exactly as far apart.
                let t = &mut self.session()?.transport;
                let f = t.frame();
                t.seek(f)?;
            }
            self.follow_gang()?;
        }
        out
    }

    /// Where the parked monitor's playhead goes for the active one's, ganged: as far
    /// from where it was when ganged as the active one is, in time.
    fn gang_target(&self) -> Option<i64> {
        let g = self.gang?;
        let (a, p) = (self.session.as_ref()?, self.parked.session.as_ref()?);
        let (a0, p0) = if self.active == v1::MonitorRole::Source { (g.source, g.record) } else { (g.record, g.source) };
        let d = a.rate.frame_to_time(a.transport.frame() - a0);
        Some(p0 + p.rate.time_to_frame(d))
    }

    /// The parked monitor brought to the active one's place and motion, ganged.
    fn follow_gang(&mut self) -> Result<()> {
        let Some(to) = self.gang_target() else { return Ok(()) };
        let motion = self.session()?.transport.motion();
        let started = self.on_monitor(self.other(), |c| {
            let t = &mut c.session()?.transport;
            match motion {
                Motion::Playing { num, den } if num != 0 => {
                    t.seek(to)?;
                    t.play_speed(num, den).map(Some)
                }
                _ => {
                    t.pause()?;
                    t.step_to(to)?;
                    Ok(None)
                }
            }
        })?;
        if let Some(id) = started {
            self.level_gang(id)?;
        }
        Ok(())
    }

    /// Ganged and playing, the parked monitor brought level with the active one. It was
    /// started after the active one, by however long its start took (its first frame
    /// decoded, this thread kept off a CPU), and would play on that far behind: more than
    /// a frame on a busy machine. Once both are heard, it carries on from where the
    /// active one's place puts it; the time that takes to be heard is measured by the
    /// first try and allowed for by the next. `id` is the parked monitor's play.
    fn level_gang(&mut self, mut id: u64) -> Result<()> {
        // As near as it is brought (2 ms), and as long as either is waited for.
        const NEAR: i64 = media::time::SAMPLE_RATE as i64 / 500;
        const HEARD: Duration = Duration::from_millis(400);
        let Some(g) = self.gang else { return Ok(()) };
        let (a0, p0) = if self.active == v1::MonitorRole::Source { (g.source, g.record) } else { (g.record, g.source) };
        let (Some(a), Some(p)) = (self.session.as_ref(), self.parked.session.as_mut()) else { return Ok(()) };
        let (a, p) = (&a.transport, &mut p.transport);
        let (a0, p0) = (a.rate().frame_to_sample(a0), p.rate().frame_to_sample(p0));
        let mut lead: Option<i64> = None;
        for _ in 0..4 {
            let until = Instant::now() + HEARD;
            while !(a.heard_moving(0) && p.heard_moving(id)) {
                // One of them stopped (the end of what it plays), or never started.
                if Instant::now() > until {
                    return Ok(());
                }
                std::thread::sleep(Duration::from_millis(1));
            }
            let at = p.position();
            let behind = p0 + (a.position() - a0) - at;
            if behind.abs() <= NEAR {
                break;
            }
            let ahead = lead.map_or(0, |l| l + behind);
            lead = Some(ahead);
            match p.carry_on_from(at + behind + ahead)? {
                Some(next) => id = next,
                None => break,
            }
        }
        Ok(())
    }

    /// Gang the monitors (SetGang) or let them go; let go too when either loads
    /// something else. Only the active monitor is heard.
    fn set_gang(&mut self, on: bool) -> Result<()> {
        if on == self.gang.is_some() {
            return Ok(());
        }
        if on {
            ensure!(self.session.is_some() && self.parked.session.is_some(), tx!("both monitors need something loaded to gang them"));
            let a = self.session()?.transport.frame();
            let p = self.on_monitor(self.other(), |c| c.session().map(|s| s.transport.frame()))?;
            let (source, record) = if self.active == v1::MonitorRole::Source { (a, p) } else { (p, a) };
            self.gang = Some(Gang { source, record });
            self.on_monitor(self.other(), |c| c.session().map(|s| s.transport.audio().set_silent(true)))?;
            self.follow_gang()?;
        } else {
            self.gang = None;
            if self.parked.session.is_some() {
                self.on_monitor(self.other(), |c| {
                    let t = &mut c.session()?.transport;
                    t.pause()?;
                    t.audio().set_silent(false);
                    Ok::<_, anyhow::Error>(())
                })?;
            }
        }
        Ok(())
    }

    fn command_kind(&mut self, id: u64, transaction: u64, kind: command::Kind) -> Result<(u64, String)> {
        use command::Kind as K;
        let c = v1::Command { id, transaction, kind: None };
        match kind {
            // One command for several things (several.rs): each is the one-thing command, in one undo step.
            K::RemoveTrack(t) if !t.tracks.is_empty() => return self.remove_tracks(&t),
            K::JoinEdit(j) if !j.points.is_empty() => return self.join_edits(&j),
            K::AddTrack(t) if !t.props_json.is_empty() => return self.add_track_with(&t),
            // (more_at_once.rs)
            K::NewVersion(v) if !v.sequences.is_empty() || v.bin != 0 || !v.new_bin.trim().is_empty() || v.name.trim().is_empty() => return self.new_versions(&v),
            K::TakeChanges(t) if !t.make_of.is_empty() => return self.take_into_new(&t),
            K::RemoveAnnotation(r) if !r.ids.is_empty() => return self.remove_annotations(&r),
            K::AddAnnotation(a) if a.replaces != 0 => return self.replace_annotation(&a),
            K::SetSequenceFormat(s) if !s.name.is_empty() => return self.sequence_settings(&s),
            // (in_one.rs)
            K::SetCompositing(x) if !x.also.is_empty() || !x.flip.is_empty() || !x.add_effect.is_empty() || x.no_mask => return self.set_compositing_more(&x),
            K::SetStroke(x) if !x.also.is_empty() => return self.set_strokes(&x),
            K::RemoveStroke(x) if !x.also.is_empty() => return self.remove_strokes(&x),
            K::ImportLut(x) if !x.look_of.is_empty() => return self.import_look(&x),
            K::AddTitle(x) if x.cut_in => return self.add_title_cut_in(&x),
            K::SegmentAt(x) if x.source == 0 => return self.segment_new(&x),
            K::NewGenerated(x) => return self.new_generated(&x),
            K::Isolate(x) => return self.isolate(&x),
            K::Lift(l) if !l.items.is_empty() => return self.remove_items(&l.items, false, &l.label, l.rules.clone()),
            K::Cut(x) if !x.items.is_empty() => return self.remove_items(&x.items, true, &x.label, x.rules.clone()),
            K::Begin(_)
            | K::Commit(_)
            | K::Abort(_)
            | K::Undo(_)
            | K::Redo(_)
            | K::Insert(_)
            | K::Overwrite(_)
            | K::Lift(_)
            | K::Cut(_)
            | K::OpenProject(_)
            | K::CloseProject(_)
            | K::AddSequence(_)
            | K::NewVersion(_)
            | K::TakeChanges(_)
            | K::SetSequenceFormat(_)
            | K::AddTrack(_)
            | K::RemoveTrack(_)
            | K::RenameTrack(_)
            | K::ApplyChanges(_)
            | K::SetProperty(_)
            | K::MarkVersion(_)
            | K::GoToVersion(_)
            | K::GoToStep(_)
            | K::EditSource(_)
            | K::InsertFiller(_)
            | K::AddAnnotation(_)
            | K::RemoveAnnotation(_)
            | K::AddObject(_)
            | K::RemoveObject(_)
            | K::RemoveSequence(_)
            | K::SetView(_)
            | K::SetMarks(_)
            | K::PutFile(_)
            | K::AddMulticam(_)
            | K::SwitchAngle(_)
            | K::AddClip(_)
            | K::AddTitle(_)
            | K::AddGenerated(_)
            | K::Trim(_)
            | K::SlipContent(_)
            | K::Slide(_)
            | K::Move(_)
            | K::AddEdit(_)
            | K::JoinEdit(_)
            | K::AddMarker(_)
            | K::SetMarker(_)
            | K::SetRelativeSync(_)
            | K::AddDevice(_)
            | K::MakeSyncedClip(_)
            | K::SetClipAudio(_)
            | K::SetDevice(_)
            | K::SetSyncRole(_)
            | K::SlipSource(_)
            | K::LockSource(_)
            | K::AddAngle(_)
            | K::RemoveAngle(_)
            | K::SetEventRange(_)
            | K::SplitGroup(_)
            | K::SetAngleOrder(_)
            | K::SetAudioPolicy(_)
            | K::CutAndSwitch(_)
            | K::SwitchRange(_)
            | K::CutMulticam(_)
            | K::ApplyTake(_)
            | K::SetSpeed(_)
            | K::Slip(_) => {
                let mut lane_by = None;
                let mut kind = match kind {
                    K::AddClip(c) => K::AddObject(self.clip_object(c)?),
                    K::AddTitle(t) => K::AddObject(title_object(t)?),
                    K::AddGenerated(g) => K::AddObject(generated_object(g)?),
                    K::AddMulticam(m) => K::AddMulticam(self.multicam_object(m)?),
                    K::MakeSyncedClip(m) => K::MakeSyncedClip(self.synced_clip_command(m)?),
                    // A lane's trim past a cut only some of its tracks have: the stretch cut
                    // out of them all (super_tracks_glue.rs).
                    K::Trim(t) => match self.lane_trim(&t)? {
                        Some(cut) => {
                            lane_by = Some(t.by);
                            K::Cut(cut)
                        }
                        None => K::Trim(t),
                    },
                    k => k,
                };
                if let K::EditSource(e) = &mut kind {
                    self.check_source_tracks(&e.edit_json)?;
                    if let Some(json) = self.with_title(&e.edit_json) {
                        e.edit_json = json;
                    }
                    if let Some(json) = self.with_picture_grid(&e.edit_json) {
                        e.edit_json = json;
                    }
                    if let Some(json) = self.with_angle(&e.edit_json) {
                        e.edit_json = json;
                    }
                }
                let opened = if let K::OpenProject(o) = &kind { Some(PathBuf::from(&o.path)) } else { None };
                let closing = matches!(kind, K::CloseProject(_));
                // Another project opened over the one open is its close: what was opened for
                // it is let go of first (opened again, the same one keeps its frames).
                let replacing = opened.as_ref().is_some_and(|new| self.editing.path().is_some_and(|old| old != new.as_path()));
                // A project open is written to (its locks, its saves): never in a
                // read-only location.
                if let Some(at) = &opened {
                    writable(at)?;
                }
                // Muting or soloing a track: what plays it is made again at once.
                let monitoring = match &kind {
                    K::SetView(v) if v.key == playback::MUTED || v.key == playback::SOLOED || v.key == playback::AUTOMATION => Some(v.target),
                    _ => None,
                };
                let (abort, commit) = (matches!(kind, K::Abort(_)), matches!(kind, K::Commit(_)));
                let reopen = matches!(&kind, K::Abort(a) if a.reopen);
                let was_preview = self.editing.in_preview();
                let t_open = Instant::now();
                if replacing {
                    self.let_go_of_project()?;
                }
                let mut created = if let K::OpenProject(o) = &kind {
                    self.open_locked(o.clone())?
                } else {
                    let media = &mut self.media;
                    self.editing.command(kind, &mut |p, applied, held| within_media(media, p, applied, held))?
                };
                // A lane's trim made as a cut answers as a trim does: how far it went.
                if let Some(by) = lane_by
                    && let Ok(mut said) = serde_json::from_str::<serde_json::Value>(&created.1)
                {
                    said["by"] = by.into();
                    created.1 = said.to_string();
                }
                // The project's caption styles, for drawing its captions (caption_draw).
                if opened.is_some() {
                    crate::caption_draw::set_styles(self.caption_styles());
                    // Its transcripts looked at before the open is answered, so that whoever
                    // opened it sees at once in Status how many are still to read.
                    self.words_looked = None;
                    self.follow_word_index();
                }
                // Either monitor may be playing what was edited (an edit from the source
                // into the sequence the record monitor has parked).
                self.follow_edit(was_preview, abort, commit, reopen);
                if self.parked.session.is_some() {
                    let other = self.other();
                    self.on_monitor(other, |c| c.follow_edit(was_preview, abort, commit, reopen));
                    if self.parked.session.is_none() {
                        // Its sequence went (deleted, or its making undone): the stream,
                        // which carries the active monitor, says this one is empty.
                        self.stream.transport(v1::Transport { monitor: other as i32, ..Default::default() });
                    }
                }
                self.grid_after_edit();
                if let Some(seq) = monitoring {
                    if self.session.as_ref().is_some_and(|s| s.sequence == Some(seq))
                        && let Err(e) = self.follow_timeline()
                    {
                        eprintln!("muting or soloing: {e:#}");
                    }
                    if self.parked.session.as_ref().is_some_and(|s| s.sequence == Some(seq)) {
                        self.on_monitor(self.other(), |c| {
                            if let Err(e) = c.follow_timeline() {
                                eprintln!("muting or soloing: {e:#}");
                            }
                        });
                    }
                }
                if self.title_edit.is_some() || self.transform_edit.is_some() {
                    self.send_overlays();
                }
                if opened.is_some() && t_open.elapsed().as_secs_f64() > 1.0 {
                    eprintln!("opening, to after following its edits: {:.2} s", t_open.elapsed().as_secs_f64());
                }
                if closing {
                    self.let_go_of_project()?;
                }
                if let Some(p) = opened {
                    let t = Instant::now();
                    self.note_recent(&p, None);
                    let t_recent = t.elapsed().as_secs_f64();
                    // Media moved to another library while this project wasn't found.
                    match self.follow_moved() {
                        Err(e) if e.is::<crate::editing::NeedsAllBins>() => self.wait_for_bins(None, "Relinking moved media"),
                        Err(e) => eprintln!("relinking moved media: {e:#}"),
                        Ok(()) => {}
                    }
                    if t.elapsed().as_secs_f64() > 1.0 {
                        eprintln!("opened {}: noted as recent {t_recent:.2} s, media moved looked for {:.2} s", p.display(), t.elapsed().as_secs_f64() - t_recent);
                    }
                }
                return Ok(created);
            }
            K::OpenSession(o) => {
                self.set_gang(false)?;
                self.open_session(o)?
            }
            K::SetGang(g) => self.set_gang(g.on)?,
            K::CloseSession(_) => {
                self.set_gang(false)?;
                if self.session.take().is_some() {
                    self.maker.watch(None);
                    self.renderer.watch(None);
                    self.render.send(RenderMsg::CloseSession)?;
                }
            }
            K::SetPreference(p) => {
                if p.key == WAVE_ZOOM && !p.remove {
                    let z: f64 = serde_json::from_str(&p.value_json).ok().and_then(|v: serde_json::Value| v.as_f64()).unwrap_or(0.0);
                    ensure!((1.0..=16.0).contains(&z), tx!("{setting} is a number from 1 to 16, not {value}", setting = WAVE_ZOOM, value = p.value_json));
                }
                if p.key == CACHE_GB && !p.remove {
                    let g: f64 = serde_json::from_str(&p.value_json).ok().and_then(|v: serde_json::Value| v.as_f64()).unwrap_or(0.0);
                    ensure!((1.0..=4096.0).contains(&g), tx!("{setting} is a number of GB from 1 to 4096, not {value}", setting = CACHE_GB, value = p.value_json));
                }
                if p.key == crate::buses::OUTPUT {
                    let name: String = if p.remove { String::new() } else { serde_json::from_str(&p.value_json).map_err(|_| anyhow!(tx!("{output} is \"stereo\", \"5.1\" or \"7.1\"", output = crate::buses::OUTPUT)))? };
                    crate::buses::set_output(&name)?;
                }
                let value_json = self.preferences.set(&p.key, &p.value_json, p.remove)?;
                if p.key == text::LANGUAGE {
                    follow_language(&self.preferences);
                }
                if p.key == crate::faces::WORKERS {
                    self.follow_faces_workers();
                }
                if p.key == crate::buses::OUTPUT {
                    // What plays is opened again on the device with that many channels.
                    self.replay_all();
                }
                if p.key == CACHE_GB {
                    self.follow_cache_size();
                }
                if p.key == crate::lghelper::ON {
                    crate::lghelper::set_on(self.preference_bool(crate::lghelper::ON));
                }
                let zoom = p.key == WAVE_ZOOM;
                let viewing = p.key == crate::colour::VIEWING_LUT_OFF;
                self.stream.preference(v1::PreferenceUpdate { key: p.key, value_json, removed: p.remove });
                if viewing {
                    crate::colour::set_viewing_off(self.preference_bool(crate::colour::VIEWING_LUT_OFF));
                    self.replay_all();
                }
                if zoom {
                    self.follow_waves(v1::MonitorRole::Record);
                    self.follow_waves(v1::MonitorRole::Source);
                }
            }
            K::SetMonitor(m) => {
                let to = self.role(m.monitor);
                if to != self.active {
                    // Only one plays at a time: the one left stops where it is. Ganged,
                    // both play on, the one made active heard.
                    if let Some(s) = &mut self.session {
                        if self.gang.is_some() {
                            s.transport.audio().set_silent(true);
                        } else if matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0) {
                            // Come to rest before it is said, so the frame said is the
                            // one it stops on: the playhead runs on while the sound fades
                            // out (some 36 ms), and no later event will say where it ends.
                            let id = s.transport.pause()?;
                            s.transport.wait_applied(id, Duration::from_millis(200));
                            let (until, mut last) = (Instant::now() + Duration::from_millis(150), s.transport.position());
                            while Instant::now() < until {
                                std::thread::sleep(Duration::from_millis(5));
                                let now = s.transport.position();
                                if now == last {
                                    break;
                                }
                                last = now;
                            }
                        }
                    }
                    // Said before the swap: the transport events say only the active
                    // monitor's, so the one left would never be heard to stop, and a
                    // timeline following it moved its playhead on by itself.
                    if !self.stream.is_empty() {
                        let tr = self.transport_state();
                        self.stream.transport(tr);
                    }
                    self.swap_monitors(true);
                    if self.gang.is_some()
                        && let Some(s) = &mut self.session
                    {
                        s.transport.audio().set_silent(false);
                    }
                }
            }
            K::Play(_) => {
                self.session()?.transport.play()?;
            }
            K::Pause(_) => {
                self.session()?.transport.pause()?;
            }
            K::SetRate(r) => {
                ensure!(r.den > 0, tx!("rate denominator must be positive"));
                let s = self.session()?;
                if r.num == 0 {
                    s.transport.pause()?;
                } else {
                    s.transport.play_speed(i32::try_from(r.num)?, u32::try_from(r.den)?)?;
                }
            }
            K::Shuttle(sh) => {
                let s = self.session()?;
                match sh.direction.signum() {
                    1 => s.transport.shuttle_forward()?,
                    -1 => s.transport.shuttle_back()?,
                    _ => s.transport.pause()?,
                };
            }
            K::Seek(sk) => {
                let t: Time = sk.to.ok_or_else(|| anyhow!(tx!("seek needs a time")))?.try_into().map_err(|e: &str| anyhow!(e))?;
                let s = self.session()?;
                let f = s.rate.time_to_frame(t);
                s.transport.seek(f)?;
            }
            K::SeekFrame(sf) => {
                let past = self.preference_bool(PAST_END);
                let t = &mut self.session()?.transport;
                t.past_end = past;
                t.seek(sf.frame)?;
            }
            K::PlayLoop(l) if l.once => {
                self.session()?.transport.play_once(l.from, l.to)?;
            }
            K::PlayLoop(l) => {
                self.session()?.transport.play_loop(l.from, l.to, l.keep_place)?;
            }
            K::Step(st) => {
                let shown = self.status.lock().unwrap().shown_frame;
                let past = self.preference_bool(PAST_END);
                let t = &mut self.session()?.transport;
                t.past_end = past;
                t.step_to(t.step_from(shown) + st.frames)?;
            }
            K::ScrubTo(sc) => {
                let past = self.preference_bool(PAST_END);
                let t = &mut self.session()?.transport;
                t.past_end = past;
                t.step_to(sc.frame)?;
            }
            K::SetProxy(p) => {
                if let Some(m) = &p.mode {
                    self.media.choice.set(ProxyChoice::parse_mode(m)?);
                    if p.save_as_default {
                        self.settings.proxy_mode = m.clone();
                        self.settings.save_defaults().context(tx!("saving the proxy mode"))?;
                    }
                }
                if let Some(on) = p.show_originals {
                    self.media.choice.set_show_originals(on);
                }
                if p.toggle_originals {
                    self.media.choice.set_show_originals(!self.media.choice.show_originals());
                }
                if let Some(c) = p.copy_mb_s {
                    ensure!(c >= 0.0, tx!("a copy speed is a positive number of MB/s, or 0 to forget it"));
                    self.settings.copy_mb_s = (c > 0.0).then_some(c);
                    self.settings.save().context(tx!("saving the copy speed"))?;
                    self.budget.key = None;
                }
                if let Some(ms) = p.rest_ms {
                    self.media.choice.set_rest((ms >= 0).then(|| Duration::from_millis(ms as u64)));
                }
                if let (Some(w), Some(h)) = (p.shown_width, p.shown_height) {
                    self.render.send(RenderMsg::ShownAt((w > 0 && h > 0).then_some((w, h))))?;
                }
            }
            K::MakeWaveforms(m) => {
                if m.cancel {
                    return Ok((0, serde_json::json!({"cancelled": crate::waveforms::cancel()}).to_string()));
                }
                let mut keys = m.media.clone();
                if m.project {
                    ensure!(self.editing.path().is_some(), tx!("no project is open: name the media to make waveforms of"));
                    keys.extend(self.project_media_where(|s| s.audio_tracks > 0)?);
                }
                let mut jobs = Vec::new();
                // Each library's peaks folder listed once (a file each looked for on a NAS is
                // a round trip each: 18,000 of them in a feature's project).
                let mut cats: std::collections::HashMap<String, (PathBuf, Catalog, std::collections::HashSet<String>)> = std::collections::HashMap::new();
                for key in &keys {
                    let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("{key}: not a media key")))?;
                    let id: i64 = id.parse().with_context(|| tx!("{key}: not a media key"))?;
                    if !cats.contains_key(lib) {
                        let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib)? } else { PathBuf::from(lib) };
                        let cat = Catalog::open_existing(&dir).with_context(|| tx!("{key}: its library"))?;
                        let made = std::fs::read_dir(dir.join("peaks")).map(|d| d.filter_map(|e| e.ok().map(|e| e.file_name().to_string_lossy().into_owned())).collect()).unwrap_or_default();
                        cats.insert(lib.to_owned(), (dir, cat, made));
                    }
                    let (dir, cat, made) = &cats[lib];
                    if made.contains(&format!("{id}.peaks")) {
                        continue;  // made already
                    }
                    let out = ingest::peaks::path(dir, id);
                    let Ok(found) = cat.indexed(id) else { continue };
                    jobs.push((format!("{}#{id}", cat.id()?), found.path, out));
                }
                let n = crate::waveforms::add(jobs);
                return Ok((0, serde_json::json!({"queued": n}).to_string()));
            }
            K::MakeProxies(m) => {
                let forced = match self.media.choice.get() {
                    ProxyMode::Fixed(spec) => Some(spec),
                    _ => None,
                };
                let specs: Vec<Spec> = if m.specs.is_empty() { vec![forced.unwrap_or_default()] } else { m.specs.iter().map(|s| s.parse()).collect::<Result<_>>()? };
                let mut jobs = Vec::new();
                let mut keys = m.media.clone();
                if m.sequence != 0 || m.bin != 0 {
                    keys.extend(self.editing.picture_media(m.sequence, m.bin)?);
                }
                if m.project {
                    ensure!(self.editing.path().is_some(), tx!("no project is open: name the media to make proxies of"));
                    keys.extend(self.project_media_where(|s| s.width > 0 && !s.still)?);
                }
                for key in &keys {
                    if m.missing {
                        // Only what isn't made whole (and can be made) of each kind.
                        let Ok(clip) = self.media.clip(key) else { continue };
                        let want: Vec<Spec> = specs.iter().copied().filter(|&s| clip.can_have(s) && !clip.proxies().iter().any(|p| p.spec == Some(s) && p.is_complete())).collect();
                        if want.is_empty() {
                            continue;
                        }
                        let (library, media) = playback::locate_key(key)?;
                        jobs.push(Job { library: library.display().to_string(), media, specs: want });
                        continue;
                    }
                    // A still has none: its one frame is quick to read.
                    if self.media.clip(key).with_context(|| tx!("proxies of {key}"))?.is_still() {
                        continue;
                    }
                    let (library, media) = playback::locate_key(key)?;
                    jobs.push(Job { library: library.display().to_string(), media, specs: specs.clone() });
                }
                if m.advised {
                    let (layers, ..) = self.advice()?;
                    for (key, _, a) in layers {
                        if let Some(spec) = a.make {
                            let (library, media) = playback::locate_key(&key)?;
                            jobs.push(Job { library: library.display().to_string(), media, specs: vec![spec] });
                        }
                    }
                }
                self.maker.add(jobs);
            }
            K::CancelProxies(c) => self.maker.cancel(&c.media),
            K::Ingest(i) if i.waiting => return self.ingest_waiting(&i),
            K::Ingest(i) if !i.retry.is_empty() => return self.ingest_retry(&i),
            K::Ingest(i) => {
                // Where the time goes, said when it is long: each step looks at folders and
                // catalogs that may be on a shared drive.
                let asked = Instant::now();
                // Files on a drive that has stopped answering (unplugged, not yet given up
                // on by the system: that took seven minutes once) are refused at once,
                // never looked at on this thread.
                if let Some(p) = i.paths.iter().find(|p| !platform::fs::answers_soon(Path::new(p))) {
                    bail!(tx!("{p}: its drive is not answering (unplugged, or busy): try again when it is back"));
                }
                // A library named by id is where it was found; a folder is made if missing.
                let dir = if i.library.is_empty() {
                    self.project_library(&i.location, 0)?
                } else if crate::libraries::is_id(&i.library) {
                    crate::libraries::dir(&i.library)?
                } else {
                    PathBuf::from(&i.library)
                };
                // On shared storage a part takes media only from the machine writing it: aimed
                // at another's, ingest goes into this machine's own part of that library.
                let named = asked.elapsed();
                let dir = if ingest::catalog::written_elsewhere(&dir).is_some() {
                    let library = crate::libraries::library_of(&dir.to_string_lossy())?;
                    self.own_part(&library, &self.library_name(&library), 0)?
                } else {
                    dir
                };
                let found = asked.elapsed();
                // (A library already there is the engine's own, wherever it lies.)
                if !dir.join("catalog.db").exists() {
                    writable(&dir)?;
                }
                ingest::locations::given(&i.paths.iter().map(PathBuf::from).collect::<Vec<_>>());
                let whole = crate::libraries::library_of(&dir.to_string_lossy()).ok();
                if let Some(l) = &whole {
                    crate::media_moves::check_free(l)?;
                }
                // A new library may be where another was: its jobs' keys are made afresh.
                self.ingested_keys.retain(|(lib, _), _| Path::new(lib) != dir);
                // The library's other parts (another machine's, say): a file in one already is
                // the media there, unless ingested again.
                let others: Vec<PathBuf> = whole
                    .as_ref()
                    .map(|l| crate::libraries::parts_of(l).into_iter().filter(|p| p.online && p.dir != dir).map(|p| p.dir).collect())
                    .unwrap_or_default();
                let parted = asked.elapsed();
                // What the library has already: ingested again, used, or asked about first.
                let again = match i.there.as_str() {
                    "" => i.again,
                    "again" => true,
                    "use" => false,
                    "ask" => {
                        let there = if i.again { Vec::new() } else { self.ingester.there(&dir, &i.paths, &others)? };
                        if !there.is_empty() {
                            return Ok((0, serde_json::json!({"ask": "there", "there": there}).to_string()));
                        }
                        i.again
                    }
                    other => bail!(tx!("there is \"ask\", \"use\" or \"again\", not {other:?}")),
                };
                if i.resume {
                    self.ingester.pause(false);
                }
                let jobs = self.ingester.add(&dir, &i.paths, again, &others, i.copy)?;
                let queued = asked.elapsed();
                if queued > Duration::from_millis(250) {
                    eprintln!(
                        "slow ingest ask: {} files took {:.2} s (finding the library {:.2}, {:.2} of it telling whose part it is; its parts {:.2}, queueing them {:.2})",
                        i.paths.len(),
                        queued.as_secs_f64(),
                        found.as_secs_f64(),
                        (found - named).as_secs_f64(),
                        (parted - found).as_secs_f64(),
                        (queued - parted).as_secs_f64()
                    );
                }
                // A location that makes a proxy kind of what comes in: made once each is in.
                if let Some(spec) = self.ingest_proxy_for(&dir) {
                    self.proxy_ingested.extend(jobs.iter().filter(|j| j.state != "rejected" && j.state != "failed").map(|j| (j.library.clone(), j.job, spec)));
                }
                ensure!(i.bin.is_empty() || i.bin_id == 0, tx!("a bin by its name or by its id, not both"));
                if i.bin_id != 0 {
                    ensure!(self.editing.uid().is_some(), tx!("a bin needs a project open"));
                    self.bin_must_be(i.bin_id)?;
                }
                if !i.bin.is_empty() || i.bin_id != 0 {
                    let props = match i.clip_props_json.trim() {
                        "" => serde_json::Map::new(),
                        text => match serde_json::from_str(text) {
                            Ok(serde_json::Value::Object(m)) => m,
                            _ => bail!(tx!("clip_props_json is a JSON object, not {text:?}")),
                        },
                    };
                    let project = self.editing.uid();
                    ensure!(project.is_some(), tx!("a bin needs a project open"));
                    self.into_bins.extend(jobs.iter().filter(|j| j.state != "rejected" && j.state != "failed").map(|j| IntoBin {
                        render: None,
                        bin: i.bin.clone(),
                        bin_id: Some(i.bin_id).filter(|b| *b != 0),
                        project: project.clone(),
                        ingest: Some((j.library.clone(), j.job)),
                        props: props.clone(),
                        name: None,
                        sub: None,
                        shot: None,
                        made: None,
                    }));
                }
                if i.transcribe.unwrap_or_else(|| self.preference_on(INGEST_TRANSCRIBE)) {
                    self.transcribe_ingested.extend(jobs.iter().filter(|j| j.state != "rejected" && j.state != "failed").map(|j| (j.library.clone(), j.job)));
                }
                // Asked for by name, tools missing is an error; by the preference, it is left.
                let faces = match i.faces {
                    Some(true) => {
                        crate::faces::worker_command()?;
                        true
                    }
                    Some(false) => false,
                    None => self.preference_on(crate::faces::ON_INGEST) && crate::faces::worker_command().is_ok(),
                };
                if faces {
                    self.faces_ingested.extend(jobs.iter().filter(|j| j.state != "rejected" && j.state != "failed").map(|j| (j.library.clone(), j.job)));
                }
                // A library first filled with a project open is that project's (ingested for).
                if let (Some(path), Some(uid)) = (self.editing.path().map(Path::to_path_buf), self.editing.uid()) {
                    let cat = Catalog::open(&dir)?;
                    cat.keep_info("project_id", &uid)?;
                    cat.keep_info("project_name", &path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default())?;
                }
                let library_id = crate::libraries::id_at(&dir)?;
                // The project keeps its library by the library's id, whichever part this is.
                let whole = crate::libraries::library_of(&library_id)?;
                self.about_due.insert(whole.clone());
                if i.library.is_empty() {
                    if self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).as_deref() != Some(&whole) {
                        self.editing.set_view_value(PROJECT_VIEW, PROJECT_LIBRARY, serde_json::json!(whole))?;
                    }
                    if let Some(uid) = self.editing.uid() {
                        Catalog::open(&dir)?.put_info(OWN_OF, &uid)?;
                    }
                }
                let json: Vec<serde_json::Value> = jobs
                    .iter()
                    .map(|j| {
                        let key = if j.media > 0 { crate::libraries::key_at(&j.library, j.media) } else { String::new() };
                        serde_json::json!({"library": j.library, "library_id": library_id, "job": j.job, "source": j.source, "state": j.state, "note": j.note, "seconds": j.seconds, "media": j.media, "key": key})
                    })
                    .collect();
                return Ok((0, serde_json::Value::Array(json).to_string()));
            }
            K::Transcribe(t) => {
                // No media named: every file with sound of the open project (as GetProjectMedia
                // lists them) that has no transcript yet (those that have one are left out of the answer).
                let not_done = t.media.is_empty();
                let media = if not_done {
                    ensure!(self.editing.path().is_some(), tx!("no project is open: name the media to transcribe"));
                    ensure!(!t.again && !t.speakers, tx!("name the media to transcribe again or find speakers in"));
                    self.project_not_transcribed()?
                } else {
                    t.media.clone()
                };
                let jobs = self.transcribe(&media, t.again, t.speakers)?;
                let json: Vec<serde_json::Value> = jobs
                    .iter()
                    .filter(|j| !(not_done && j.note == "transcribed already"))
                    .map(|j| serde_json::json!({"key": j.key, "state": j.state, "note": j.note}))
                    .collect();
                return Ok((0, serde_json::Value::Array(json).to_string()));
            }
            K::EditList(el) => {
                self.read_edit_list_sources()?;
                let added = self.change_edit_list(el)?;
                let mut st = self.edit_list_state()?;
                st["added"] = serde_json::json!(added);
                return Ok((0, st.to_string()));
            }
            K::MakeSequenceFromEditList(m) => {
                let name = m.name.trim();
                ensure!(!name.is_empty(), tx!("the new sequence needs a name"));
                self.command(v1::Command { kind: Some(K::Begin(v1::BeginTransaction { label: tx!("Make sequence {name}").shown(), preview: false })), ..Default::default() })?;
                self.read_edit_list_sources()?;
                match self.sequence_from_edit_list(name, m.bin) {
                    Ok(seq) => {
                        self.command(v1::Command { kind: Some(K::Commit(v1::CommitTransaction {})), ..Default::default() })?;
                        return Ok((seq, serde_json::json!({"sequence": seq}).to_string()));
                    }
                    Err(e) => {
                        self.command(v1::Command { kind: Some(K::Abort(v1::AbortTransaction { reopen: false })), ..Default::default() })?;
                        return Err(e);
                    }
                }
            }
            K::DeleteTranscript(d) => {
                let busy: Vec<String> = self.transcriber.jobs().into_iter().filter(|j| j.state == "queued" || j.state == "running").map(|j| j.key).collect();
                let mut files = Vec::new();
                for key in &d.media {
                    let (out, key) = self.transcript_path(key)?;
                    ensure!(!busy.contains(&key), tx!("{key} is being transcribed: cancel it first"));
                    files.push(out);
                }
                let mut n = 0;
                for f in files {
                    if f.exists() {
                        std::fs::remove_file(&f).with_context(|| format!("{}", f.display()))?;
                        n += 1;
                    }
                }
                return Ok((0, serde_json::json!({"deleted": n}).to_string()));
            }
            K::CancelTranscribe(c) => {
                let n = self.transcriber.cancel(&c.media);
                return Ok((0, serde_json::json!({"cancelled": n}).to_string()));
            }
            K::EditByMarks(e) => return self.edit_by_marks(&e),
            K::RemoveByMarks(r) => return self.remove_by_marks(&r),
            K::RemovePauses(r) => return self.remove_pauses(&r),
            K::LoadScript(_) => bail!(tx!("a script is loaded on its own, not within a transaction or another command")),
            K::AddSceneTakes(a) => return self.add_scene_takes(&a),
            K::RemoveSceneTakes(r) => return self.remove_scene_takes(&r),
            K::LineUpTakes(l) => return self.line_up_takes(&l),
            K::CancelLineUp(c) => return self.cancel_line_up(&c),
            K::SetPassNote(n) => return self.set_pass_note(&n),
            K::AddSelection(a) => return self.add_selection(&a),
            K::ChangeSelection(c) => return self.change_selection(&c),
            K::SpliceSelections(s) => return self.splice_selections(&s),
            K::ShowTakePlace(s) => return self.show_take_place(&s),
            K::FixWords(_) | K::MarkSuspectWords(_) | K::SetWordSpeaker(_) | K::RenameSpeaker(_) | K::UndoWordFix(_) | K::NameSpeakersFromScript(_) => {
                bail!(tx!("a transcript fix is no part of a transaction or of another command: the fixes have an undo of their own"))
            }
            K::Storyboard(s) => return self.storyboard(&s),
            K::MatchSequence(m) => return self.match_sequence(&m),
            K::NewSequence(n) => return self.new_sequence(&n),
            K::TransitionAtCut(t) => return self.transition_at_cut(&t),
            K::AddSpeedKey(k) => return self.add_speed_key(&k),
            K::FreezeFrame(f) => return self.freeze_frame(&f),
            K::SetKey(k) => return self.set_key(&k),
            K::MoveKeys(m) => return self.move_keys(&m),
            K::DeleteKeys(d) => return self.delete_keys(&d),
            K::SetKeyInterp(s) => return self.set_key_interp(&s),
            K::SetKeyHandle(h) => return self.set_key_handle(&h),
            K::ReduceKeys(r) => return self.reduce_keys(&r),
            K::RecordAutomation(r) => return self.record_automation(&r),
            K::FindFaces(f) => {
                crate::faces::worker_command()?;
                let libraries = if f.media.is_empty() && f.libraries.is_empty() {
                    ensure!(self.editing.path().is_some(), tx!("no project is open: name the media or the libraries"));
                    self.project_libraries()
                } else {
                    f.libraries.clone()
                };
                match f.workers {
                    Some(n) => self.faces.set_workers(n as usize),
                    None => self.follow_faces_workers(),
                }
                let queued = self.faces.add(&f.media, &libraries, f.again);
                return Ok((0, serde_json::json!({"queued": queued, "libraries": libraries}).to_string()));
            }
            K::CancelFaces(c) => {
                let n = self.faces.cancel(&c.media);
                return Ok((0, serde_json::json!({"cancelled": n}).to_string()));
            }
            K::SetCharacter(c) => return self.set_character(&c),
            K::FixShot(f) => return self.fix_shot(&f),
            K::KeepShotsAsBin(k) => return self.keep_shots_as_bin(&k),
            K::PutInBin(p) => return self.put_in_bin(&p),
            K::MakeSubclip(m) => return self.make_subclip(&m),
            K::SetProperties(x) => return self.set_properties(&x),
            K::MoveBins(x) => return self.move_bins(&x),
            K::Attach(x) => return self.attach(&x),
            K::SetSyncPoint(x) => return self.set_sync_point(&x),
            K::SyncByHand(x) => return self.sync_by_hand(&x),
            K::TakeOutOfBin(t) => return self.take_out_of_bin(&t),
            K::DeleteFromBin(d) => return self.delete_from_bin(&d),
            K::PasteSettings(x) => return self.paste_settings(&x),
            K::DeliveryMatte(x) => return self.delivery_matte(&x),
            K::AddKey(x) => return self.add_key(&x),
            K::SetDespill(x) => return self.set_despill(&x),
            K::NewTitle(x) => return self.new_title(&x),
            K::CheckFiles(x) => return self.check_files(&x),
            K::ChangeParticles(x) => return self.change_particles(&x),
            K::GatherMedia(_) => bail!(tx!("not inside a transaction: each of a gather's relinks is an undo step of its own")),
            K::NameScene(n) => return self.name_scene(&n),
            K::JoinScenes(j) => return self.join_scenes(&j),
            K::SplitScene(x) => return self.split_scene(&x),
            K::KeepSceneShots(k) => return self.keep_scene_shots(&k),
            K::MoveScene(m) => return self.move_scene(&m),
            K::RunSoundsOver(o) => return self.run_sounds_over(&o),
            K::MakeSuperTrack(m) => return self.make_super_track(&m),
            K::DissolveSuperTrack(d) => return self.dissolve_super_track(&d),
            K::NameSuperTrack(n) => return self.name_super_track(&n),
            K::CollapseSuperTrack(c) => return self.collapse_super_track(&c),
            K::SetTrackSelector(s) => return self.set_track_selector(&s),
            K::SetTrackColor(s) => return self.set_track_color(&s),
            K::MakePersonPicture(_) | K::NameVoice(_) | K::CutReadings(_) | K::TryReading(_) | K::RefreshGenerateModels(_) => bail!(tx!("not inside a transaction: it is answered once its thread has read what it needs")),
            K::LayOutShots(l) => return self.lay_out_shots(&l),
            K::SyncPairs(x) => return self.sync_pairs(&x),
            K::ApplySyncReport(x) => return self.apply_sync_report(&x),
            K::SyncAndGroup(_) => bail!(tx!("not inside a transaction: it is answered once its thread has placed the clips")),
            K::MatchFrame(x) => return self.match_frame(&x),
            K::ReverseMatchFrame(_) => return self.reverse_match_frame(),
            K::PinToPlane(x) => return self.pin_to_plane(&x),
            K::MakeMulticam(x) => return self.make_multicam(&x),
            K::SetPerson(p) => {
                let mut people = self.editing.view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY).unwrap_or_else(crate::faces::no_people);
                ensure!(crate::faces::rename(&mut people, p.id, &p.name), tx!("the project has no person {id}", id = p.id));
                self.editing.set_view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY, people)?;
            }
            K::MergePeople(m) => {
                ensure!(m.keep != m.gone, tx!("a person is already themselves"));
                let mut people = self.editing.view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY).unwrap_or_else(crate::faces::no_people);
                let has = |id: i64| people.get("people").and_then(|p| p.as_array()).is_some_and(|ps| ps.iter().any(|p| p.get("id").and_then(|i| i.as_i64()) == Some(id)));
                ensure!(has(m.keep), tx!("the project has no person {keep}", keep = m.keep));
                ensure!(has(m.gone), tx!("the project has no person {gone}", gone = m.gone));
                let media = crate::faces::merge_into(&mut people, m.keep, m.gone);
                self.editing.set_view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY, people)?;
                self.faces.rewrite(&media, m.gone, m.keep);
            }
            K::ClearIngested(c) => {
                let only: Vec<(String, i64)> = c.jobs.iter().map(|j| (j.library.clone(), j.job)).collect();
                self.ingester.clear_finished(&only);
                if only.is_empty() {
                    self.transcriber.clear_finished();
                    self.ingested_keys.clear();
                }
            }
            K::PauseIngest(p) => self.ingester.pause(p.paused),
            K::FastTrackIngest(f) => {
                self.fast_track.set(f.on);
                eprintln!("fast-track ingest {}", if f.on { "on" } else { "off: back to normal" });
            }
            K::RelinkMedia(r) => return self.relink_media(&r),
            K::CancelIngest(c) => {
                let dir = match c.library.as_str() {
                    "" => None,
                    l if crate::libraries::is_id(l) => Some(crate::libraries::dir(l)?),
                    l => Some(PathBuf::from(l)),
                };
                let mut n = 0;
                if c.of.is_empty() {
                    n = self.ingester.cancel(dir.as_deref(), &c.jobs)?;
                } else {
                    ensure!(c.library.is_empty() && c.jobs.is_empty(), tx!("of names the jobs with their libraries: library and jobs are not read with it"));
                    let libraries: std::collections::BTreeSet<&str> = c.of.iter().map(|j| j.library.as_str()).collect();
                    for library in libraries {
                        let jobs: Vec<i64> = c.of.iter().filter(|j| j.library == library).map(|j| j.job).collect();
                        n += self.ingester.cancel(Some(Path::new(library)), &jobs)?;
                    }
                }
                return Ok((0, serde_json::json!({"cancelled": n}).to_string()));
            }
            K::SetSoundJoins(j) => {
                if let Some(ms) = j.fade_ms {
                    ensure!((0.0..=100.0).contains(&ms), tx!("a join fade is 0 to 100 ms, not {ms}"));
                    self.settings.join_fade_ms = ms;
                    self.media.join_fade = fade_samples(ms);
                    // The playing sequence's sound is rebuilt with the new fades.
                    self.follow_timeline()?;
                }
                if j.save_as_default {
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::SaveProject(_) => self.editing.save()?,
            K::SaveProjectAs(s) => {
                let to = new_project_path(&s.path)?;
                self.editing.copy_to(&to)?;
                self.open_project(&to)?;
            }
            K::RestoreBackup(r) => {
                let (from, to) = (project_path(&r.from)?, new_project_path(&r.to)?);
                project::restore_backup(&from, &to).map_err(|e| crate::editing::Refused(e.to_string()))?;
                if r.open {
                    self.open_project(&to)?;
                }
            }
            K::CopyProject(c) => {
                let (from, to) = (project_path(&c.from)?, new_project_path(&c.to)?);
                if self.editing.path() == Some(from.as_path()) {
                    self.editing.copy_to(&to)?;
                } else {
                    project::copy_file(&from, &to)?;
                }
            }
            K::RenameProject(r) => {
                let (from, to) = (project_path(&r.from)?, new_project_path(&r.to)?);
                ensure!(from.is_file(), tx!("no project at {from}", from = from.display()));
                held_elsewhere(&from)?;
                ensure!(!to.exists(), tx!("{to} already exists", to = to.display()));
                // Every refusal before the project is closed: one after would leave it closed.
                ensure!(!project::store::folder(&to).exists(), tx!("{to} already exists", to = project::store::folder(&to).display()));
                let open = self.editing.path() == Some(from.as_path());
                if open {
                    self.close_project()?;
                }
                let moved = std::fs::rename(&from, &to).map_err(|e| {
                    if e.kind() == std::io::ErrorKind::CrossesDevices { anyhow!(tx!("{to} is on another drive: copy the project there, then move this one to the Trash", to = to.display())) } else { anyhow!(tx!("renaming {from}: {e}", from = from.display())) }
                });
                // Its folder of bins and sequences goes with it, or neither moves.
                let (bins, bins_to) = (project::store::folder(&from), project::store::folder(&to));
                let moved = moved.and_then(|()| {
                    if !bins.exists() {
                        return Ok(());
                    }
                    std::fs::rename(&bins, &bins_to).map_err(|e| {
                        let _ = std::fs::rename(&to, &from);
                        anyhow!(tx!("renaming {bins}: {e}", bins = bins.display()))
                    })
                });
                // Its log, if a crash left one (a closed project has none): what it holds
                // is the project's, and a new file of the old name would be read with it.
                if moved.is_ok() {
                    for ext in ["-wal", "-shm"] {
                        let _ = std::fs::rename(format!("{}{ext}", from.display()), format!("{}{ext}", to.display()));
                    }
                }
                if open {
                    self.open_project(if moved.is_ok() { &to } else { &from })?;
                }
                moved?;
                self.note_recent(&to, Some(&from));
            }
            K::TrashProject(t) => return self.trash_project(&t),
            K::TrashMedia(t) => return self.trash_media(&t),
            K::RemoveLibrary(r) => return self.remove_library(&r),
            K::AdoptLibrary(a) => {
                ensure!(self.editing.read_only().is_none(), "{}", self.editing.read_only().unwrap_or_default());
                return self.adopt_library(&a);
            }
            K::SetUserName(u) => {
                crate::machine::set_user(&u.name)?;
                self.editing.renamed_user();
            }
            K::SetBinView(v) => self.editing.set_bin_view(&v)?,
            K::HideFromOthers(h) => self.editing.hide_from_others(&h)?,
            K::FreeProjectLock(f) => {
                let path = if f.path.is_empty() { self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open: name one")))?.to_path_buf() } else { project_path(&f.path)? };
                let engines: Vec<(String, u32)> = if f.machine_id.is_empty() {
                    crate::locks::all(&path)
                        .into_iter()
                        .filter_map(|(_, _, st)| match st {
                            crate::locks::State::Held { holder, stale: true } => Some((holder.machine_id, holder.pid)),
                            _ => None,
                        })
                        .collect()
                } else {
                    vec![(f.machine_id.clone(), f.pid)]
                };
                let mut freed = 0;
                for (m, pid) in engines {
                    freed += crate::locks::free_engine(&path, &m, pid)?;
                }
                // A lock beside the file from before bins had locks.
                if f.machine_id.is_empty() && crate::locks::file(&path).exists() && crate::locks::free(&crate::locks::file(&path)).is_ok() {
                    freed += 1;
                }
                if self.editing.path() == Some(path.as_path()) {
                    self.look_at_locks(&path, true);
                }
                return Ok((freed as u64, String::new()));
            }
            K::Hold(h) => {
                let u = self.editing.unit_of(h.id).ok_or_else(|| anyhow!(tx!("{id} is not a bin or sequence of the open project: hold the bin it is in", id = h.id)))?;
                let name = self.editing.unit_name(u);
                match crate::locks::hold(&self.editing.holding, u, h.take_over) {
                    Ok(over) => {
                        if let Some(o) = over {
                            eprintln!("took {name} over from {}", o.said());
                        }
                        self.lock.idle = false;
                    }
                    Err(e) if e.downcast_ref::<crate::editing::Refused>().is_some() => return Err(crate::editing::Refused(format!("{name} is {e}")).into()),
                    Err(e) => return Err(e),
                }
                if let Some(path) = self.editing.path().map(Path::to_path_buf) {
                    self.look_at_locks(&path, true);
                }
            }
            K::LetGo(l) => {
                if let Some(u) = self.editing.unit_of(l.id) {
                    self.editing.written();
                    crate::locks::let_go(&self.editing.holding, u);
                }
                if let Some(path) = self.editing.path().map(Path::to_path_buf) {
                    crate::locks::forget_ask(&path, l.id);
                    self.look_at_locks(&path, true);
                }
            }
            K::AskFor(a) => {
                let path = self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open")))?.to_path_buf();
                let u = self.editing.unit_of(a.id).ok_or_else(|| anyhow!(tx!("{id} is not a bin or sequence of the open project", id = a.id)))?;
                ensure!(self.lock.holds.iter().any(|h| h.id == a.id && !h.ours), tx!("nobody else holds {name}", name = self.editing.unit_name(u)));
                crate::locks::ask(&path, a.id)?;
                self.look_at_locks(&path, true);
            }
            K::AnswerAsk(a) => {
                let path = self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open")))?.to_path_buf();
                let f = crate::locks::ask_of(&path, a.id, &a.machine_id, a.pid);
                let mut ask: crate::locks::Asking = serde_json::from_str(&std::fs::read_to_string(&f).map_err(|_| anyhow!(tx!("nobody is asking for that now")))?)?;
                if a.give {
                    if let Some(u) = self.editing.unit_of(a.id) {
                        self.editing.written();
                        crate::locks::let_go(&self.editing.holding, u);
                    }
                    ask.answer = "given".into();
                } else {
                    ask.answer = "kept".into();
                }
                crate::locks::write_ask(&f, &ask)?;
                self.look_at_locks(&path, true);
            }
            K::SetIdleRelease(r) => {
                ensure!((1..=1440).contains(&r.minutes), tx!("idle release is 1 to 1440 minutes"));
                let me = crate::machine::this();
                let value = timeline::Value::Map(
                    [
                        ("on".to_string(), timeline::Value::Bool(r.on)),
                        ("minutes".to_string(), timeline::Value::Int(r.minutes as i64)),
                        ("by".to_string(), timeline::Value::Text(me.user)),
                        ("at".to_string(), timeline::Value::Int(unix_now())),
                    ]
                    .into_iter()
                    .collect(),
                );
                let kind = K::ApplyChanges(v1::ApplyChanges { label: text::tr(tx_later!("idle release")), changes_json: serde_json::to_string(&[timeline::Change::SetProp { target: 1, key: IDLE_RELEASE.into(), value: Some(value) }])? });
                let media = &mut self.media;
                self.editing.command(kind, &mut |p, applied, held| within_media(media, p, applied, held))?;
            }
            K::SetSlateFrom(r) => return self.set_slate_from(&r),
            K::SetSlates(r) => {
                let style = r.style.trim();
                let value = if style.is_empty() {
                    None
                } else {
                    let set = serde_json::json!({"style": style, "pattern": if style == "pattern" { r.pattern.trim() } else { "" }});
                    crate::slates::parse(Some(&set), "us")?; // refused here, saying why
                    Some(serde_json::from_value::<timeline::Value>(set)?)
                };
                let kind = K::ApplyChanges(v1::ApplyChanges { label: text::tr(tx_later!("slates")), changes_json: serde_json::to_string(&[timeline::Change::SetProp { target: 1, key: crate::slates::PROP.into(), value }])? });
                let media = &mut self.media;
                self.editing.command(kind, &mut |p, applied, held| within_media(media, p, applied, held))?;
                self.sync_slates();
                return Ok((0, serde_json::json!({"style": style, "pattern": if style == "pattern" { r.pattern.trim() } else { "" }}).to_string()));
            }
            K::RemovePerson(r) => {
                let path = if r.path.is_empty() { self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open: name one")))?.to_path_buf() } else { project_path(&r.path)? };
                for (u, f, st) in crate::locks::all(&path) {
                    let holder = match st {
                        crate::locks::State::Held { holder, .. } => holder,
                        crate::locks::State::Ours => match crate::locks::read(&f) {
                            Some(h) => h,
                            None => continue,
                        },
                        crate::locks::State::Free => continue,
                    };
                    if u.is_none() && holder.machine_id == r.machine_id && holder.user == r.user {
                        return Err(crate::editing::Refused(format!("{} has it open now", holder.said())).into());
                    }
                }
                ensure!(project::forget_person(&path, &r.machine_id, &r.user)?, tx!("{user} on {machine} is not one of its people", user = r.user, machine = r.machine_id));
            }
            K::DeleteLibrary(d) => return self.delete_library(&d),
            K::RenameLibraryFolders(r) => return self.rename_library_folders(&r),
            K::MoveMedia(m) => return self.move_media(&m),
            K::TakeInMedia(t) => return self.take_in_media(&t),
            K::SetDriveAccess(x) => crate::media_moves::set_access(&x.drives, x.clear)?,
            K::MoveLibraryPart(x) if !x.parts.is_empty() => return self.move_library_parts(&x),
            K::MoveLibraryPart(x) => return self.move_library_part(&x),
            K::GetMoves(_) => return Ok((0, serde_json::json!({"moves": crate::media_moves::moves_json(), "left": crate::media_moves::left_behind(), "home": self.media_home_json()}).to_string())),
            K::StopMove(x) => crate::media_moves::stop(x.job)?,
            K::KeepFootage(x) => return self.keep_footage(&x),
            K::MakeLibrary(x) => return self.make_library(&x),
            K::SetLibraryProjects(x) => return self.set_library_projects(&x),
            K::SetProjectOwner(x) => return self.set_project_owner(&x),
            K::DeleteLeftBehind(x) => return self.delete_left_behind(&x),
            K::CopyProjectOut(x) => return self.copy_project_out(&x),
            K::GetProjectCopies(_) => return Ok((0, serde_json::json!({"copies": crate::project_copies::copies_json()}).to_string())),
            K::StopProjectCopy(x) => crate::project_copies::stop(x.job)?,
            K::SetVersionUp(x) => {
                let originals: Vec<String> = if x.on { self.editing.sequence_ids().iter().map(|i| i.to_string()).collect() } else { Vec::new() };
                self.editing.set_setting(VERSION_UP, Some(serde_json::json!({"on": x.on, "originals": originals})))?;
            }
            K::GetVersionUp(_) => return Ok((0, serde_json::json!({"version_up": self.editing.setting(VERSION_UP), "copied": self.editing.setting(COPIED)}).to_string())),
            K::ReadProjectBack(x) => {
                ensure!(self.editing.uid().is_some(), tx!("bringing a project back needs its project at home open"));
                crate::project_back::start(Path::new(&x.path))?;
            }
            K::GetProjectBack(_) => return self.project_back(None, false, false),
            K::BringProjectBack(x) => return self.bring_project_back(&x),
            K::IngestIntoBin(x) => {
                let project = self.editing.uid();
                ensure!(project.is_some(), tx!("a bin needs a project open"));
                ensure!(self.ingester.jobs().iter().any(|j| j.library == x.library && j.job == x.job), tx!("no ingest {job} in {library}", job = x.job, library = x.library));
                ensure!(self.editing.model()?.object(x.bin).is_ok_and(|o| o.kind == "editbrain.bin"), tx!("{bin} is not a bin", bin = x.bin));
                // Once only: asked twice (a client leaving, then back before the file is in), one clip.
                if !self.into_bins.iter().any(|b| b.ingest.as_ref() == Some(&(x.library.clone(), x.job)) && b.bin_id == Some(x.bin)) {
                    self.into_bins.push(IntoBin { render: None, bin: String::new(), bin_id: Some(x.bin), project, ingest: Some((x.library.clone(), x.job)), props: Default::default(), name: Some(x.name.clone()).filter(|n| !n.is_empty()), sub: None, shot: None, made: None });
                }
                return Ok((0, String::new()));
            }
            K::StopEngine(_) => return self.stop_engine(),
            K::SetTransition(t) => return self.set_transition(&t),
            K::SetTitle(t) => return self.set_title(&t),
            K::SetClipColour(c) if !c.also.is_empty() => return self.set_clip_colours(&c),
            K::SetClipColour(c) if !c.lut_file.is_empty() => return self.set_clips_lut_file(&c),
            K::SetClipColour(c) => return self.set_clip_colour(&c),
            K::SetColorManagement(c) => return self.set_color_management(&c),
            K::SetLutPurpose(l) => return self.set_lut_purpose(&l),
            K::SetViewingLut(l) => return self.set_viewing_lut(&l),
            K::SetClipAlpha(c) => return self.set_clip_alpha(&c),
            K::SetChannels(c) => return self.set_channels(&c),
            K::ImportLut(l) => return self.import_lut(&l),
            K::SetCorrection(c) => return self.set_correction(&c),
            K::SetCorrectionSolo(c) => return self.set_correction_solo(&c),
            K::SetSpeakerTest(x) => {
                let s = self.session()?;
                let audio = s.transport.audio();
                let layout = audio::graph::Layout::ALL.into_iter().find(|l| l.channels() == audio.channels()).unwrap_or(audio::graph::Layout::Stereo);
                let which = if x.channel.is_empty() { None } else { Some(layout.roles().iter().position(|r| *r == x.channel).ok_or_else(|| anyhow!(tx!("the {name} output has no channel {channel:?}: {channels}", name = layout.name(), channel = x.channel, channels = layout.roles().join(", "))))?) };
                ensure!(audio.set_speaker_test(which), tx!("the output has no channel {channel:?}", channel = x.channel));
                return Ok((0, serde_json::json!({"channel": x.channel, "output": layout.name(), "channels": layout.roles()}).to_string()));
            }
            K::ScanOfx(x) => {
                if x.set_folders {
                    ofx::catalogue::set_folders(&x.folders)?;
                }
                let started = crate::ofx_glue::start_scan(x.all);
                return Ok((0, serde_json::json!({ "started": started }).to_string()));
            }
            K::SetOfx(x) => return self.set_ofx(&x),
            K::SendShot(x) => return self.send_shot(&x),
            K::TakeShot(x) => return self.take_shot(&x),
            K::SetShotVersion(x) => return self.set_shot_version(&x),
            K::WriteShotScript(x) => return self.write_shot_script(&x),
            K::KeepShotScript(x) => return self.keep_shot_script(&x),
            K::AddInsert(x) => return self.add_insert(&x),
            K::RemoveInsert(x) => return self.remove_insert(&x),
            K::MoveInsert(x) => return self.move_insert(&x),
            K::SetInsert(x) => return self.set_insert(&x),
            K::AddBus(x) => return self.add_bus(&x),
            K::RemoveBus(x) => return self.remove_bus(&x),
            K::SetBus(x) => return self.set_bus(&x),
            K::SetRoute(x) => return self.set_route(&x),
            K::SetFader(x) => return self.set_fader(&x),
            K::SetPanner(x) => return self.set_panner(&x),
            K::StoreChainSnapshot(x) => return self.store_chain_snapshot(&x),
            K::RecallChainSnapshot(x) => return self.recall_chain_snapshot(&x),
            K::LearnNoise(x) => return self.learn_noise(&x),
            K::SetChainPreset(x) => return self.set_chain_preset(&x),
            K::ApplyChainPreset(x) => return self.apply_chain_preset(&x),
            K::MakeCaptions(x) => return self.make_captions(&x),
            K::AddCaption(x) => return self.add_caption(&x),
            K::SetCaption(x) => return self.set_caption(&x),
            K::SplitCaption(x) => return self.split_caption(&x),
            K::JoinCaptions(x) => return self.join_captions(&x),
            K::SetCaptionStyle(x) => return self.set_caption_style(&x),
            K::ImportCaptions(x) => return self.import_captions(&x),
            K::ExportCaptions(x) => return self.export_captions(&x),
            K::ConformCaptions(x) => return self.conform_captions(&x),
            K::SetMatteStack(x) => return self.set_matte_stack(&x),
            K::AddMatteSource(x) => return self.add_matte_source(&x),
            K::RemoveMatteSource(x) => return self.remove_matte_source(&x),
            K::MoveMatteSource(x) => return self.move_matte_source(&x),
            K::SetMatteSource(x) => return self.set_matte_source(&x),
            K::SetMatteView(x) => return self.set_matte_view(&x),
            K::BeginMaskEdit(x) => return self.begin_mask_edit(&x),
            K::UpdateMaskEdit(x) => return self.update_mask_edit(&x),
            K::CommitMaskEdit(x) => return self.commit_mask_edit(&x),
            K::CancelMaskEdit(_) => return self.cancel_mask_edit(),
            K::SetMaskEditing(x) => return self.set_mask_editing(&x),
            K::SetCompositing(c) => return self.set_compositing(&c),
            K::SetScopes(s) => return self.set_scopes(&s),
            K::SetMonitorGuides(g) => self.set_guides(&g)?,
            K::SetMonitorWaveform(w) => self.set_waveform(&w)?,
            K::SetTitleEditing(t) => self.set_title_editing(&t)?,
            K::SetMonitorMarks(m) => self.set_monitor_marks(&m)?,
            K::SetAiPolicy(x) => {
                let r = self.editing.set_ai_policy(&x)?;
                // Automatic masks play only where it allows the model: built again.
                if let Err(e) = self.follow_timeline() {
                    eprintln!("after the AI policy: {e:#}");
                }
                return Ok(r);
            }
            K::StartPass(x) => return self.start_pass(&x),
            K::SegmentAt(x) => return self.segment_at(&x),
            K::FreezeMatteSource(x) => return self.freeze_matte_source(&x),
            K::PickKeyColour(x) => return self.pick_key_colour(&x),
            K::SetReferenceFrame(x) => return self.set_reference_frame(&x),
            K::BeginStroke(x) => return self.begin_stroke(&x),
            K::UpdateStroke(x) => return self.update_stroke(&x),
            K::CommitStroke(_) => return self.commit_stroke(),
            K::CancelStroke(_) => return self.cancel_stroke(),
            K::SetStroke(x) => return self.set_stroke(&x),
            K::RemoveStroke(x) => return self.remove_stroke(&x),
            K::MoveStroke(x) => return self.move_stroke(&x),
            K::SetPaint(x) => return self.set_paint(&x),
            K::SetStrokeGroup(x) => return self.set_stroke_group(&x),
            K::SetStabilize(x) => return self.set_stabilize(&x),
            K::ScanPlugins(x) => return self.scan_plugins(&x),
            K::SetPluginFolders(x) => return self.set_plugin_folders(&x),
            K::ReloadInsert(x) => return self.reload_insert(&x),
            K::SetInsertState(x) => return self.set_insert_state(&x),
            K::OpenPluginEditor(x) => return self.open_plugin_editor(&x),
            K::ClosePluginEditor(x) => return self.close_plugin_editor(&x),
            K::RemoveStrokeGroup(x) => return self.remove_stroke_group(&x),
            K::StopPass(x) => return self.stop_pass(x.id),
            K::SetTransformEditing(t) => self.set_transform_editing(&t)?,
            K::Render(r) => {
                // A sub-master is a working file of the cut, not a delivery: not asked about.
                if r.sub_master.is_none()
                    && let Some(ask) = self.ask_unagreed(r.sequence, &r.unagreed_voices, "Render")?
                {
                    return Ok((0, ask.to_string()));
                }
                let id = self.queue_render(&r)?;
                return Ok((id, String::new()));
            }
            K::FixLine(x) => return self.fix_line(&x),
            K::JoinTakes(x) => return self.join_takes(&x),
            K::PutTakeIn(x) => return self.put_take_in(&x),
            K::MakeVoiceOver(x) => return self.make_voice_over(&x),
            K::PutVoiceOverIn(x) => return self.put_voice_over_in(&x),
            K::SayAgain(x) => return self.say_again(&x),
            K::CheckVoice(x) => return self.check_voice(&x),
            K::KeepVoice(x) => return self.keep_voice(&x),
            K::DesignVoice(x) => return self.design_voice(&x),
            K::SetVoiceConsent(x) => return self.set_voice_consent(&x),
            K::RemoveVoice(x) => return self.remove_voice(&x),
            K::CancelDialogue(x) => return self.cancel_dialogue(&x),
            K::Generate(x) => return self.generate(&x),
            K::CancelGenerate(x) => return self.cancel_generate(&x),
            K::MakeTitle(_) | K::KeepTitle(_) | K::SyncTitleFiles(_) | K::ImportTitleFile(_) | K::RemoveTitleFile(_) => bail!(tx!("not inside a transaction: it is answered once its thread has read or written the title's file")),
            K::CutTitleIn(x) => return self.cut_title_in(&x),
            K::SaveTitlePreset(x) => return self.save_title_preset(&x),
            K::RemoveTitlePreset(x) => return self.remove_title_preset(&x),
            K::RenderRoll(x) => return self.render_roll(&x),
            K::CancelRenderRoll(x) => return self.cancel_render_roll(&x),
            K::MakeParticles(x) => return self.make_particles(&x),
            K::SetParticlesLook(x) => return self.set_particles_look(&x),
            K::ExportSettings(_) | K::ImportSettings(_) => bail!(tx!("not inside a transaction: it is answered once its thread has read or written the file")),
            K::SetParticlesSprite(_) => bail!(tx!("not inside a transaction: it is answered once its thread has made the sprite's pictures")),
            K::ListenParticles(x) => return self.listen_particles(&x),
            K::BakeParticles(x) => return self.bake_particles(&x),
            K::CancelParticlesJob(x) => return self.cancel_particles_job(&x),
            K::SaveParticlesLook(x) => return self.save_particles_look(&x),
            K::RemoveParticlesLook(x) => return self.remove_particles_look(&x),
            K::WriteSyntheticSpeech(x) => return self.write_synthetic_speech(&x),
            K::ExportFrames(x) => {
                let id = self.export_frames(&x)?;
                return Ok((id, String::new()));
            }
            K::ExportInterchange(x) => {
                if let Some(ask) = self.ask_unagreed(x.sequence, &x.unagreed_voices, "Send it")? {
                    return Ok((0, ask.to_string()));
                }
                return Ok((0, self.export_interchange(&x)?.to_string()));
            }
            K::RenderTimeline(x) => return Ok((0, self.render_timeline(&x)?.to_string())),
            K::BeginLivePass(x) => return Ok((0, self.begin_live_pass(&x)?.to_string())),
            K::RecordSwitch(x) => return Ok((0, self.record_switch(&x)?.to_string())),
            K::EndLivePass(x) => {
                let (id, v) = self.end_live_pass(&x)?;
                return Ok((id, v.to_string()));
            }
            K::StepAngle(x) => return Ok((0, self.step_angle(&x)?.to_string())),
            K::OpenMulticamGrid(x) => return self.open_multicam_grid(&x),
            K::SolveSync(x) => {
                let p = self.editing.model()?.clone();
                let options: serde_json::Value = if x.options_json.trim().is_empty() { serde_json::json!({}) } else { serde_json::from_str(&x.options_json).context(tx!("options_json must be JSON"))? };
                let (changes, reply) = crate::sync_solve::solve(&p, &mut self.media, &x.clips, &options)?;
                if !changes.is_empty() {
                    let label = crate::editing::step_name(&x.label, tx_later!("solve sync"));
                    self.command_kind(0, 0, K::ApplyChanges(v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? }))?;
                }
                return Ok((0, reply.to_string()));
            }
            K::BuildGroups(x) => {
                let mut p = self.editing.model()?.clone();
                let ids: Vec<u64> = if x.clips.is_empty() { crate::sync_solve::placed(&p) } else { x.clips.clone() };
                let lengths = crate::sync_solve::lengths(&p, &mut self.media, &ids);
                let name = if x.name.is_empty() { "Event".to_string() } else { x.name.clone() };
                let (groups, changes) = crate::sync_solve::build_groups(&mut p, &lengths, &name, if x.max_gap > 0.0 { x.max_gap } else { 300.0 })?;
                let label = crate::editing::step_name(&x.label, tx_later!("build groups"));
                self.command_kind(0, 0, K::ApplyChanges(v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? }))?;
                return Ok((0, serde_json::json!({"groups": groups}).to_string()));
            }
            K::DeleteRenders(x) => return Ok((0, self.delete_renders(&x)?.to_string())),
            K::GetRenderBar(x) => return Ok((0, self.render_bar(&x)?.to_string())),
            K::RenderItems(x) => return Ok((0, self.render_items(&x)?.to_string())),
            K::DeleteUnusedRenders(x) => return Ok((0, self.delete_unused_renders(&x)?.to_string())),
            K::GetRenderCache(_) => return Ok((0, self.render_cache_info()?.to_string())),
            K::MeasureMachine(x) => return Ok((0, self.measure_machine(&x)?.to_string())),
            K::GetAnalytics(_) => return Ok((0, self.get_analytics()?.to_string())),
            K::BeginDrag(x) => return Ok((0, self.begin_drag(&x)?.to_string())),
            K::UpdateDrag(x) => return Ok((0, self.update_drag(&x)?.to_string())),
            K::CommitDrag(x) => return Ok((0, self.commit_drag(&x)?.to_string())),
            K::CancelDrag(_) => return Ok((0, self.cancel_drag()?.to_string())),
            K::IntoSync(x) => return Ok((0, self.into_sync(&x)?.to_string())),
            K::ImportInterchange(x) => {
                let (seq, got) = self.import_interchange(&x)?;
                return Ok((seq, got.to_string()));
            }
            K::CancelRender(c) => self.renderer.cancel(c.job)?,
            K::ClearRendered(_) => self.renderer.clear_finished(),
            K::SetOutput(o) => {
                if let Some(f) = &o.folder {
                    if f.is_empty() {
                        self.settings.output_folder = None;
                    } else {
                        let at = Path::new(f);
                        ensure!(at.is_absolute() && at.is_dir(), tx!("output folder: {f} is not a folder"));
                        writable(at)?;
                        self.settings.output_folder = Some(at.into());
                    }
                }
                if let Some(t) = o.takeover {
                    self.settings.render_takeover = t;
                    self.renderer.set_takeover(t);
                }
                self.settings.save().context(tx!("saving engine settings"))?;
            }
            K::SetRenderPreset(p) => crate::output::set_preset(&p.name, &p.json, p.remove)?,
            K::SetProjectFolder(f) => {
                ensure!(ingest::locations::valid_name(&f.name), tx!("a project folder's name is letters, digits, '-', '_' and '.': not {name:?}", name = f.name));
                if f.path.is_empty() {
                    ensure!(self.settings.project_folders.remove(&f.name).is_some(), tx!("no project folder {name:?}", name = f.name));
                } else {
                    let at = Path::new(&f.path);
                    ensure!(at.is_absolute() && at.is_dir(), tx!("project folder {name}: {path} is not a folder", name = f.name, path = f.path));
                    // Never a project's own Bins folder, nor a folder inside one: a
                    // project made there would lie among another project's files.
                    if let Some((bins, project)) = bins_folder_holding(at) {
                        return Err(crate::editing::Refused(format!(
                            "{} is the bins folder of {}: choose the folder that project is in, or another",
                            bins.display(),
                            project.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default()
                        ))
                        .into());
                    }
                    writable(at)?;
                    self.settings.project_folders.insert(f.name.clone(), at.into());
                }
                self.settings.save().context(tx!("saving engine settings"))?;
            }
            K::SetMachineName(m) => crate::machine::set_name(m.name.trim())?,
            K::SetStorage(t) => {
                let mut rows = Vec::new();
                for d in &t.destinations {
                    ensure!(self.settings.media_locations.at.contains_key(&d.location), tx!("no media location {location:?}", location = d.location));
                    ensure!(d.keep_free_gb >= 0.0 && d.keep_free_gb.is_finite(), tx!("keep free is gigabytes, 0 or more: not {gb}", gb = d.keep_free_gb));
                    ensure!(!rows.iter().any(|(n, _)| n == &d.location), tx!("{location} is in the table twice", location = d.location));
                    rows.push((d.location.clone(), d.keep_free_gb));
                }
                self.settings.storage = rows;
                ingest::worker::set_keep_free(self.settings.storage().into_iter().map(|(_, p, gb)| (p, gb)).collect());
                self.settings.save().context(tx!("saving engine settings"))?;
            }
            K::SetLocationProxy(l) => {
                ensure!(self.settings.media_locations.at.contains_key(&l.location), tx!("no media location {location:?}", location = l.location));
                if let Some(m) = &l.mode {
                    if m.is_empty() {
                        self.settings.location_proxy.remove(&l.location);
                    } else {
                        ProxyChoice::parse_mode(m)?;
                        self.settings.location_proxy.insert(l.location.clone(), m.clone());
                    }
                }
                if let Some(k) = &l.ingest {
                    if k.is_empty() {
                        self.settings.location_ingest_proxy.remove(&l.location);
                    } else {
                        k.parse::<Spec>()?;
                        self.settings.location_ingest_proxy.insert(l.location.clone(), k.clone());
                    }
                }
                self.settings.save().context(tx!("saving engine settings"))?;
                self.location_modes();
            }
            K::IndexWords(w) => {
                let docs = self.transcript_paths(&w.media);
                let keys: Vec<String> = docs.iter().map(|(k, _)| k.clone()).collect();
                if let Some(ix) = &self.word_index {
                    ix.refresh(docs);
                    ix.flush(Duration::from_secs(3));
                }
                // Said to have changed: the scenes with a take of them looked at again.
                self.line_up_media_changed(&keys);
            }
            K::MeasureLocation(m) => {
                let at = self.settings.media_locations.at.get(&m.location).cloned().with_context(|| tx!("no media location {location:?}", location = m.location))?;
                if m.mb_s > 0.0 {
                    self.read_speeds.drop_measure(&m.location);
                    self.settings.location_read_mb_s.insert(m.location.clone(), m.mb_s);
                    self.settings.save().context(tx!("saving engine settings"))?;
                    self.budget.key = None;
                } else {
                    let file = if m.file.is_empty() { crate::read_speed::a_file_in(&at).with_context(|| tx!("nothing in {at} big enough to measure by", at = at.display()))? } else { PathBuf::from(&m.file) };
                    ensure!(file.starts_with(&at), tx!("{file} is not in media location {location}", file = file.display(), location = m.location));
                    self.read_speeds.measure(&m.location, file);
                }
            }
            K::SetMediaLocation(l) => {
                ensure!(ingest::locations::valid_name(&l.name), tx!("a media location's name is letters, digits, '-', '_' and '.': not {name:?}", name = l.name));
                if l.path.is_empty() {
                    let at = self.settings.media_locations.at.get(&l.name).cloned();
                    ensure!(self.settings.media_locations.remove(&l.name), tx!("no media location {name:?}", name = l.name));
                    // The libraries remembered there are looked for again, in the locations left.
                    if let Some(at) = at {
                        crate::libraries::forget_under(&at);
                    }
                } else {
                    let at = Path::new(&l.path);
                    ensure!(at.is_absolute() && at.is_dir(), tx!("media location {name}: {path} is not a folder", name = l.name, path = l.path));
                    let known = self.settings.media_locations.at.contains_key(&l.name);
                    let was = self.settings.media_locations.read_only.contains(&l.name);
                    self.settings.media_locations.put(&l.name, at.into());
                    let holds = || crate::libraries::all().iter().any(|(_, dir, _)| platform::paths::starts_with(dir, at));
                    // Not said: as it was; a new one on a share with no library in it is
                    // media something else keeps.
                    // (A new location's own libraries are not known yet: it is looked through, once.)
                    let read_only = l.read_only.unwrap_or_else(|| if known { was } else { shared::is_shared(at) && !holds() && !crate::libraries::any_in(at) });
                    if read_only {
                        // Nothing of the engine's own may already be kept there.
                        ensure!(l.read_only.is_none() && !known || !holds(), tx!("{path} holds a library: a read-only location is for media kept by something else", path = l.path));
                        self.settings.media_locations.read_only.insert(l.name.clone());
                    } else {
                        self.settings.media_locations.read_only.remove(&l.name);
                    }
                }
                ingest::locations::set(self.settings.media_locations.clone());
                // The locations set by hand: what the read-only ones hold is read afresh.
                ingest::locations::forget_held();
                self.location_modes();
                ingest::worker::set_keep_free(self.settings.storage().into_iter().map(|(_, p, gb)| (p, gb)).collect());
                ingest::catalog::forget_not_found();
                self.settings.save().context(tx!("saving engine settings"))?;
            }
            K::SetSyncRules(r) => {
                self.settings.sync_rules = r.enabled;
                self.editing.rules = r.enabled;
                if r.save_as_default {
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::SetShuttle(sh) => {
                if sh.set_caps {
                    self.settings.shuttle_caps = sh.caps.iter().map(|c| (c.min_height, c.pictures_per_second)).collect();
                }
                if let Some(p) = sh.proxies {
                    self.settings.shuttle_proxies = p;
                    self.media.choice.set_shuttle_proxies(p);
                }
                self.apply_shuttle_cap();
                if sh.save_as_default {
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::SetProxyMaking(m) => self.maker.configure(m.pause_while_playing, m.threads.map(|t| t as usize)),
            K::SetWorkingSpace(w) => {
                let space = match v1::WorkingSpace::try_from(w.space).unwrap_or(v1::WorkingSpace::Unspecified) {
                    v1::WorkingSpace::Half => WorkingSpace::Half,
                    v1::WorkingSpace::Full => WorkingSpace::Full,
                    v1::WorkingSpace::Unspecified => self.settings.working_space,
                };
                self.space = space;
                self.render.send(RenderMsg::WorkingSpace(space))?;
                if w.save_as_default {
                    self.settings.working_space = space;
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::SetPlacement(p) => {
                let s = self.session()?;
                let i = p.layer as usize;
                ensure!(i < s.layers.len(), tx!("no layer {i}"));
                ensure!(s.sequence.is_none(), tx!("a sequence's layers are placed by their track's editbrain.fit property"));
                s.layers[i].fit = fit_from(p.fit);
                self.render.send(RenderMsg::Placement(i, fit_from(p.fit)))?;
            }
            K::SetViewer(v) if self.role(v.monitor) != self.active => {
                let role = self.role(v.monitor);
                return self.on_monitor(role, |c| c.command(v1::Command { kind: Some(K::SetViewer(v1::SetViewer { monitor: role as i32, ..v })), ..Default::default() }));
            }
            // macOS: one process can't present into another's window, and the engine's own
            // window isn't built there; a client shows a monitor through a viewer of its own
            // (docs/shared-display.md, macOS).
            #[cfg(target_os = "macos")]
            K::SetViewer(v) if v.window != 0 || v.open => {
                bail!(tx!("on macOS the engine doesn't show a monitor in a window given by id, nor in a window of its own: a client shows it through a viewer (editbrain.qt.Monitor)"))
            }
            K::SetViewer(v) if v.window != 0 => {
                let window = v.window;
                // The engine's own window goes; only its surface, not the client's.
                if let Some(viewer) = &self.viewer {
                    let mine = crate::shared_out::OWN_WINDOW.load(std::sync::atomic::Ordering::SeqCst);
                    if mine != 0 {
                        eprintln!("{} the engine's own window {mine:#x} closes: a client gave its window {window:#x} to show in", compositor::gpu::clock());
                    }
                    viewer.send(ViewerEvent::Close)?;
                }
                if crate::shared_out::shared_display() {
                    let slot = (self.active == v1::MonitorRole::Source) as usize;
                    // One viewer a monitor: the last goes first (its GL surface with it).
                    drop(self.window_viewers[slot].take());
                    let socket = crate::shared_out::SOCKET.get().ok_or_else(|| anyhow!(tx!("the engine has no viewer socket")))?;
                    let role = if slot == 1 { crate::shared_out::Role::Source } else { crate::shared_out::Role::Record };
                    let xid = u32::try_from(window).map_err(|_| anyhow!(tx!("window {window:#x} is not an X11 window id")))?;
                    // How it ended, unless let go: one that never drew (no GL for that
                    // window, a window id that is no window) hands the window to the
                    // engine to present into itself, which says if it can't
                    // (window_lost); a window destroyed under it is said gone.
                    let (render, status) = (self.render.clone(), self.status.clone());
                    let on_end = Box::new(move |end: crate::shared_out::End| {
                        if end.never_drew() {
                            eprintln!("{} window {window:#x}: no viewer for it ({:?}); the engine presents into it itself", compositor::gpu::clock(), end.failed);
                            let (tx, _) = channel();
                            let _ = render.send(RenderMsg::ClientWindow { window, stays: false, reply: tx });
                        } else if end.destroyed {
                            status.lock().unwrap().window_lost = Some(format!("window {window:#x}: it is gone (destroyed)"));
                        } else if let Some(why) = end.failed {
                            status.lock().unwrap().window_lost = Some(format!("window {window:#x}: {why}"));
                        }
                    });
                    self.window_viewers[slot] = Some(crate::shared_out::Viewer::open(socket, role, xid, Some(on_end))?);
                    return Ok((0, String::new()));
                }
                // Not waited for: making a surface on the window takes the render thread
                // 15 to 280 ms (far longer while the driver gives up on a lost device),
                // and every command would wait behind it. The render thread takes its
                // messages in order, so whatever comes after is done after; a window it
                // cannot present into is reported on the stream (viewer.window_lost).
                let (tx, _) = channel();
                self.render.send(RenderMsg::ClientWindow { window, stays: false, reply: tx })?;
            }
            K::SetViewer(v) => {
                if v.open {
                    let viewer = self.viewer.as_ref().ok_or_else(|| anyhow!(tx!("the engine is running headless; start it without --headless for a viewer")))?;
                    ensure!(self.active == v1::MonitorRole::Record, tx!("the engine's own window shows the record monitor; give the source monitor a window of the client's"));
                    viewer.send(ViewerEvent::Open { width: v.width, height: v.height, full_screen: v.full_screen, screen: v.screen })?;
                } else {
                    // The engine's own window is the record monitor's.
                    if let Some(viewer) = &self.viewer
                        && self.active == v1::MonitorRole::Record
                    {
                        let mine = crate::shared_out::OWN_WINDOW.load(std::sync::atomic::Ordering::SeqCst);
                        if mine != 0 {
                            eprintln!("{} the engine's own window {mine:#x} closes: asked to (SetViewer, open false)", compositor::gpu::clock());
                        }
                        viewer.send(ViewerEvent::Close)?;
                    }
                    // A window drawn by a viewer of the engine's: its thread and GL surface
                    // gone before the answer, so the client may destroy the window then.
                    drop(self.window_viewers[(self.active == v1::MonitorRole::Source) as usize].take());
                    let (tx, rx) = channel();
                    self.render.send(RenderMsg::ClientWindow { window: 0, stays: v.window_stays, reply: tx })?;
                    // A window that stays needs no wait: the render thread takes its
                    // messages in order, so one giving a window after this comes after.
                    if !v.window_stays {
                        self.render_answer(rx)?;
                    }
                }
            }
            K::SetDisplayLatency(d) => {
                if let Some(s) = &self.session {
                    s.transport.set_display_latency(d.samples);
                }
                self.settings.display_latency = Some(d.samples);
                if d.save_as_default {
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::SetSyncOffset(o) => {
                let max = audio::engine::MAX_OUTPUT_DELAY as i64;
                ensure!(o.samples.abs() <= max, tx!("sync offset {samples} is more than {max} samples either way", samples = o.samples));
                if let Some(s) = &mut self.session {
                    s.transport.set_sync_offset(o.samples)?;
                }
                self.settings.sync_offset = o.samples;
                if o.save_as_default {
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::KeyInput(k) => {
                let hold = self.held.entry(self.client).or_default();
                let run = if k.pressed {
                    let action = action_from(k.action).ok_or_else(|| anyhow!(tx!("KeyInput needs a transport action")))?;
                    crate::keymap::press_command(hold.press(action, k.key, k.repeat))
                } else {
                    hold.release(&k.key).then_some(K::Shuttle(v1::Shuttle { direction: 0 }))
                };
                if let Some(kind) = run {
                    return self.command(v1::Command { id: c.id, transaction: c.transaction, kind: Some(kind) });
                }
            }
            K::SetKeyBindings(b) => {
                let mut map = if b.reset_to_defaults {
                    KeyMap::default()
                } else if b.replace_all {
                    KeyMap(Default::default())
                } else {
                    self.settings.keys.clone()
                };
                for kb in &b.bindings {
                    let key = keymap::canonical(&kb.key)?;
                    match action_from(kb.action) {
                        Some(a) => map.0.insert(key, a),
                        None => map.0.remove(&key),
                    };
                }
                *self.keys.write().unwrap() = map.clone();
                self.settings.keys = map;
                if b.save_as_default {
                    self.settings.save_defaults().context(tx!("saving engine settings"))?;
                }
            }
            K::EvictCaches(_) => self.session()?.transport.evict_caches(),
            K::SetMix(m) => {
                let s = self.session()?;
                let n = s.transport.audio().n_tracks();
                ensure!((m.track as usize) < n, tx!("no audio track {track}", track = m.track));
                ensure!(s.transport.audio().channels() == 2, tx!("SetMix is a stereo output's: on a surround output a track is placed by its surround panner"));
                s.transport.audio().set_mix(m.track as usize, m.gain, m.pan);
            }
            K::ResetStats(_) => {
                if let Some(s) = &self.session {
                    s.transport.reset_pacer_stats();
                }
                self.render.send(RenderMsg::ResetStats)?;
                self.scopes.1.lock().unwrap().max_us = 0;
            }
        }
        Ok((0, String::new()))
    }

    /// Playback following an edit just made. Inside a transaction it waits for the
    /// commit or abort, so a sync model's steps never show half done. A preview's steps
    /// play as they come; once committed it is what is already playing. An edit to some
    /// other sequence leaves playback alone.
    fn follow_edit(&mut self, was_preview: bool, abort: bool, commit: bool, reopen: bool) {
        let playing = self.session.as_ref().and_then(|s| s.sequence);
        let now = self.editing.working();
        // A clip showing whose own Transform changed (its own, or for a subclip its
        // clip's): shown at once, in a drag's preview as when it is committed or undone.
        let mut shown_again = false;
        if let Some((clip, was)) = self.session.as_ref().and_then(|s| Some((s.clip?, s.clip_source)))
            && playing.is_none()
        {
            let is = self.editing.playing().ok().and_then(|p| crate::compositing::clip_source(p, clip));
            if is != was {
                self.session.as_mut().expect("session").clip_source = is;
                shown_again = true;
                if let Err(e) = self.follow_timeline() {
                    eprintln!("showing the clip's own Transform: {e:#}");
                }
            }
        }
        if reopen {
            // Played as it was until the next edit, which differs from it.
        } else if self.editing.in_preview() || (was_preview && abort) {
            // Only when something changed: opening a preview changes nothing.
            if playing.is_some()
                && now != self.followed
                && let Err(e) = self.follow_timeline()
            {
                eprintln!("playing the preview: {e:#}");
            }
            self.followed = now;
        } else if was_preview && commit {
            self.followed = now;
        } else if !self.editing.in_transaction() {
            if let Some(seq) = playing
                && self.editing.touches(self.followed.0, seq)
                && let Err(e) = self.follow_timeline()
            {
                eprintln!("playing the edited sequence: {e:#}");
            }
            // A clip playing whose own levels changed (the Audio Mixer's source side):
            // heard at once, swapped in where it plays.
            if let Some(clip) = self.session.as_ref().and_then(|s| s.clip)
                && playing.is_none()
                && !shown_again
                && self.editing.sets_prop_of(self.followed.0, clip)
                && let Err(e) = self.follow_timeline()
            {
                eprintln!("playing the changed clip: {e:#}");
            }
            self.followed = now;
        }
    }

    fn open_session(&mut self, o: v1::OpenSession) -> Result<()> {
        // The sequence (or clip) read if it isn't yet: a client that hadn't read the whole
        // project first got "no object".
        let t0 = Instant::now();
        for id in [o.sequence, o.clip].into_iter().filter(|i| *i != 0) {
            self.editing.ensure_named(&id.to_string(), false)?;
        }
        let read = t0.elapsed().as_secs_f64();
        self.followed = self.editing.working();
        // A group's own grid in the source monitor goes when something else is loaded
        // there (the same group loaded again keeps it).
        if self.active == v1::MonitorRole::Source && self.grid.as_ref().is_some_and(|g| g.clip.is_some_and(|c| c != o.clip)) {
            self.grid = None;
        }
        let decode = decode_config(o.decode.unwrap_or_default());
        let canvas = if o.width > 0 && o.height > 0 { (o.width, o.height) } else { (1920, 1080) };
        if o.sequence != 0 {
            let program = self.sequence_program(o.sequence, canvas, decode)?;
            let built = t0.elapsed().as_secs_f64();
            let at = frame_at(program.rate, o.start_at);
            let r = self.start(program, at);
            let all = t0.elapsed().as_secs_f64();
            if all > 0.3 {
                eprintln!("opening sequence {} took {all:.2} s: read {read:.2}, built {:.2}, started {:.2}", o.sequence, built - read, all - built);
            }
            return r;
        }
        if o.clip != 0 {
            // A clip shot upright (a phone's) plays on an upright canvas of its own shape,
            // the monitor letterboxing it, rather than squeezed small into 16x9.
            let canvas = if o.width > 0 && o.height > 0 { canvas } else { self.upright_canvas(o.clip).unwrap_or(canvas) };
            let program = self.clip_program(o.clip, canvas, decode)?;
            // Its timecode by its first picture track (else its first track), as multicam
            // syncs by; none if its media has none.
            // A multicam's is its default angle's clip's, and it opens where that clip
            // starts in the group's time (filler before it) unless asked to open elsewhere.
            let model = self.editing.model()?;
            let (of, lead) = if model.is_multicam(o.clip) {
                let (of, offset) = default_angle_clip(model, o.clip)?;
                (of, (-offset).max(0))
            } else {
                (o.clip, 0)
            };
            let tracks = model.clip_tracks(of)?;
            let start = tracks.iter().find(|t| t.name.starts_with('V')).or(tracks.first()).and_then(|t| Some(self.media.start(&t.media).ok()? + t.offset - lead));
            let at = frame_at(program.rate, if o.start_at == 0 && lead > 0 { lead + timeline::time::frame_flicks(program.rate.num, program.rate.den).unwrap_or(0) - 1 } else { o.start_at });
            self.start(program, at)?;
            let s = self.session.as_mut().expect("session");
            s.clip = Some(o.clip);
            s.timecode_start = start.unwrap_or(0);
            s.clip_source = self.editing.playing().ok().and_then(|p| crate::compositing::clip_source(p, o.clip));
            return Ok(());
        }
        ensure!(o.rate_den > 0 && o.rate_num > 0, tx!("rate must be positive"));
        let rate = Rate { num: o.rate_num, den: o.rate_den };
        ensure!(o.width > 0 && o.height > 0, tx!("canvas size must not be zero"));
        let mut catalogs: HashMap<String, Catalog> = HashMap::new();
        let mut layers = Vec::new();
        let mut specs = Vec::new();
        let mut meta = Vec::new();
        for (i, l) in o.layers.iter().enumerate() {
            let dir = crate::libraries::dir(&l.library)?;
            if !catalogs.contains_key(&l.library) {
                catalogs.insert(l.library.clone(), Catalog::open(&dir).with_context(|| tx!("library {library}", library = l.library))?);
            }
            // Unique per layer, so two layers never share a cache key by accident; clips of
            // a sequence count up from 1, so these count down: the original -(i + 1), its
            // proxies from -(1000 (i + 1) + 1) down.
            let mut k = -1;
            let clip = playback::open_with_proxies(&catalogs[&l.library], &dir, l.media_id, &self.media.choice, &self.media.registry, || {
                k += 1;
                if k == 0 { -(i as i64) - 1 } else { -1000 * (i as i64 + 1) - k }
            })?;
            let ix = catalogs[&l.library].indexed(l.media_id)?;
            ensure!(clip.rate.reduced() == rate.reduced(), tx!("layer {i} is {num}/{den} fps, the session is {session_num}/{session_den}", num = clip.rate.num, den = clip.rate.den, session_num = rate.num, session_den = rate.den));
            let fit = fit_from(l.fit);
            specs.push(LayerSpec::plain(clip.descriptor, fit));
            meta.push(LayerMeta { media_id: l.media_id, path: ix.path.clone(), fit, track: 0 });
            layers.push(Layer::clip(clip, l.at_frame));
        }
        let mut files: HashMap<String, Arc<AudioFile>> = HashMap::new();
        let mut tracks = Vec::new();
        for a in &o.audio {
            if !files.contains_key(&a.path) {
                files.insert(a.path.clone(), Arc::new(AudioFile::open(std::path::Path::new(&a.path))?));
            }
            let f = files[&a.path].clone();
            ensure!((a.track as usize) < f.tracks.len(), tx!("{path} has no audio track {track}", path = a.path, track = a.track));
            tracks.push(TrackSource::file(f, a.track as usize, a.at_sample));
        }
        let mix = o.audio.iter().map(|a| (if a.gain == 0.0 { 1.0 } else { a.gain }, a.pan)).collect();
        self.start(Program {
            rate,
            canvas: (o.width, o.height),
            asked: (o.width, o.height),
            layers,
            specs,
            meta,
            tracks,
            mix,
            decode,
            sequence: None,
            shape: Vec::new(),
            problems: Vec::new(),
            lanes: Vec::new(),
            length: None,
            flow: Vec::new(),
            meters: None,
            view_lut: 0,
            monitor_lut: None,
            color: timeline::format::COLORS[0],
        }, frame_at(rate, o.start_at))
    }

    /// Refuse a source edit that asks for tracks its clip does not have.
    /// AddClip as the object it makes: each file's picture and sound channels become
    /// the clip's tracks, numbered on across the files.
    fn clip_object(&mut self, c: v1::AddClip) -> Result<v1::AddObject> {
        ensure!(!c.media.is_empty(), tx!("AddClip needs at least one media file"));
        let (mut video, mut audio) = (0, 0);
        let mut tracks = Vec::new();
        let mut still = false;
        for key in &c.media {
            let key = &crate::libraries::canonical_or_given(key.clone());
            // Its library and its file waited for: one just moved, on a busy machine, is
            // found a moment after a search that is not waited for gives up, and the clip
            // was refused.
            let wait = std::time::Duration::from_secs(1);
            let (opened, sound, channels) = crate::libraries::patiently_for(wait, || ingest::locations::waited_for(wait, || (self.media.clip(key), self.media.audio(key).map(|a| a.tracks.len()).unwrap_or(0), self.media.channels(key))));
            still |= opened.as_ref().is_ok_and(|c| c.is_still());
            let picture = opened.is_ok();
            ensure!(picture || sound > 0, tx!("{key} has no picture or sound the engine can play"));
            if picture {
                video += 1;
                tracks.push(timeline::ClipTrack { name: format!("V{video}"), media: key.clone(), ..Default::default() });
            }
            for ch in 0..sound {
                audio += 1;
                let c = channels.get(ch).cloned().unwrap_or_default();
                tracks.push(timeline::ClipTrack { name: format!("A{audio}"), media: key.clone(), channel: ch as u32, role: c.role, label: c.name, ..Default::default() });
            }
        }
        let mut props: serde_json::Map<String, serde_json::Value> =
            if c.props_json.trim().is_empty() { Default::default() } else { serde_json::from_str(&c.props_json).context(tx!("props_json must be a JSON object"))? };
        props.insert("editbrain.name".into(), c.name.clone().into());
        props.insert(timeline::clip::TRACKS.into(), serde_json::to_value(&tracks)?);
        // A still is as long as the preference says when it comes in, in whole frames of
        // its file's rate; trimmed in a sequence, as long as it is cut in.
        if still && !props.contains_key(timeline::clip::LENGTH) {
            let seconds = self.preferences.get(STILL_LENGTH).get(STILL_LENGTH).and_then(|v| v.trim().parse::<f64>().ok()).filter(|s| *s > 0.0).unwrap_or(STILL_SECONDS as f64);
            let (n, d) = ingest::plan::STILL_RATE;
            let frame = timeline::time::frame_flicks(n, d).unwrap_or(1);
            let frames = (seconds * timeline::time::FLICKS_PER_SECOND as f64 / frame as f64).round().max(1.0) as i64;
            props.insert(timeline::clip::LENGTH.into(), (frames * frame).into());
        }
        Ok(v1::AddObject { kind: timeline::clip::CLIP.into(), props_json: serde_json::Value::Object(props).to_string(), label: if c.label.is_empty() { tx!("new clip {name}", name = c.name).shown() } else { c.label } })
    }

    /// TitlerQuery: a Titler document (given, or a title clip's) drawn, laid out or
    /// checked, or the fonts titles can use.
    fn titler_query(&mut self, q: &v1::TitlerQuery) -> Result<v1::TitlerReply> {
        if q.op == "fonts" {
            return Ok(v1::TitlerReply { json: serde_json::to_string(&titler::fonts::families())?, ..Default::default() });
        }
        if let Some(json) = self.titler_doc_op(q)? {
            return Ok(v1::TitlerReply { json, ..Default::default() });
        }
        if q.op == "particles" {
            // A particle document's frame (given, or a particle clip's with its tracked
            // emitter's samples put in), premultiplied RGBA.
            let doc: serde_json::Value = if !q.doc_json.trim().is_empty() {
                serde_json::from_str(&q.doc_json).context(tx!("doc_json must be JSON"))?
            } else {
                let p = self.editing.model()?;
                let mut d = p.object(q.clip)?.props.get(particles::PROP).and_then(|v| serde_json::to_value(v).ok()).ok_or_else(|| anyhow!(tx!("clip {clip} has no particles", clip = q.clip)))?;
                let track = d.pointer("/emitter/track").and_then(serde_json::Value::as_u64).unwrap_or(0);
                if track != 0 {
                    d["emitter"]["samples"] = p.annotations.get(&track).and_then(|a| a.props.get(timeline::tracks::SAMPLES)).and_then(|v| serde_json::to_value(v).ok()).unwrap_or(serde_json::json!([]));
                }
                d
            };
            let (w, h) = (q.width.max(1).min(8192), q.height.max(1).min(8192));
            let f = particles::render(&doc, q.frame, if q.fps > 0.0 { q.fps } else { 24.0 }, w, h);
            return Ok(v1::TitlerReply { json: String::new(), rgba: f.rgba, width: f.width, height: f.height });
        }
        let json = if !q.doc_json.trim().is_empty() {
            q.doc_json.clone()
        } else {
            let p = self.editing.model()?;
            let v = p.object(q.clip)?.props.get(titler::PROP).cloned().ok_or_else(|| anyhow!(tx!("clip {clip} has no title document", clip = q.clip)))?;
            serde_json::to_string(&v)?
        };
        let doc = match titler::TitleDoc::from_json(&json) {
            Ok(d) => d,
            Err(e) if q.op == "check" => return Ok(v1::TitlerReply { json: serde_json::json!({"ok": false, "error": e}).to_string(), ..Default::default() }),
            Err(e) => bail!("{e}"),
        };
        let (w, h) = (q.width.max(1).min(8192), q.height.max(1).min(8192));
        Ok(match q.op.as_str() {
            "render" => {
                let (f, notdef) = titler::render(&doc, q.frame, w, h);
                v1::TitlerReply { json: serde_json::json!({"notdef": notdef}).to_string(), rgba: f.rgba, width: f.width, height: f.height }
            }
            "layout" => v1::TitlerReply { json: serde_json::to_string(&titler::layout_at(&doc, q.frame, w, h))?, width: w, height: h, ..Default::default() },
            "at" => v1::TitlerReply { json: titler::keys::at(&doc, q.frame).to_json(), ..Default::default() },
            "units" => v1::TitlerReply { json: titler::units(&doc, q.frame).to_string(), ..Default::default() },
            "scroll" => {
                let plans: Vec<serde_json::Value> = titler::scroll::plans(&doc, w, h)
                    .into_iter()
                    .map(|(id, p)| serde_json::json!({"id": id, "px_per_frame": p.step, "frames": p.frames, "snapped": p.snapped, "subpixel": p.subpixel, "roll": p.roll}))
                    .collect();
                v1::TitlerReply { json: serde_json::Value::Array(plans).to_string(), width: w, height: h, ..Default::default() }
            }
            "set_anchor" => {
                let mut doc = doc;
                let anchor: titler::doc::Anchor = serde_json::from_str(&q.anchor_json).context(tx!("anchor_json: a name (\"top_left\") or [x, y]"))?;
                titler::set_anchor(&mut doc, &q.layer, anchor).map_err(|e| anyhow!(e))?;
                v1::TitlerReply { json: doc.to_json(), ..Default::default() }
            }
            "check" => {
                let (_, notdef) = titler::render(&doc, 0, 192, 108);
                v1::TitlerReply { json: serde_json::json!({"ok": true, "notdef": notdef}).to_string(), ..Default::default() }
            }
            op => bail!(tx!("TitlerQuery: no op {op:?} (render, layout, at, units, scroll, check, set_anchor, fonts, fill, scripts, hold or script_examples)")),
        })
    }

    /// A sound track's waveform: a sequence's audio track, or a clip's sound track.
    fn waveform(&mut self, w: &v1::GetWaveform) -> Result<v1::Waveform> {
        use timeline::time::FLICKS_PER_SAMPLE;
        let t0 = Instant::now();
        ensure!(w.width <= 1 << 16, tx!("a waveform is at most 65536 columns wide, not {width}", width = w.width));
        let p = self.editing.model()?;
        let (from, to) = (w.from as f64 / FLICKS_PER_SAMPLE as f64, w.to as f64 / FLICKS_PER_SAMPLE as f64);
        if w.track != 0 {
            // At each item's level as the mixer plays it (its own, its track's and its
            // channel role's gain): each of the track's lanes drawn at its gain, and
            // each piece at its level keys' gain there (its own and its track's).
            let t = p.track(w.track)?;
            ensure!(t.kind == timeline::TrackKind::Audio, tx!("track {track} is not a sound track", track = w.track));
            let frame = p.track_sequence(t.id).and_then(|s| p.sequence(s)).ok().map(|s| s.frame());
            let mut wave = crate::waveform::Wave { min: vec![0.0; w.width as usize], max: vec![0.0; w.width as usize], pending: Vec::new() };
            let t_model = t0.elapsed();
            // The track's lanes are kept between answers, till the project (or the
            // asker's preview) changes: working them out is every piece on the track
            // laid out again, 2 to 7 ms on a feature's dialogue track, for each tile of
            // waveform drawn.
            let key = (self.editing.working(), self.editing.sees_preview(), self.media.join_fade as u64, frame.unwrap_or(0));
            let lanes = match self.wave_lanes.get(&w.track) {
                Some((k, lanes)) if *k == key => lanes.clone(),
                _ => {
                    // Sound files still being opened aside (a reel's hundreds, a
                    // machine's first time with them on shared storage) are not waited
                    // for: their pieces are silent in this answer, which says so
                    // (`pending`, as for peaks being made: asked for again), and the
                    // lanes are not kept. Waited for, a track's first waveform held the
                    // engine five seconds.
                    let opening = self.media.opening_left();
                    self.media.leave_opening = true;
                    let lanes = std::sync::Arc::new(playback::wave_lanes(p, t, frame, &mut self.media));
                    self.media.leave_opening = false;
                    if opening > 0 {
                        wave.pending.push(format!("{opening} sound files still being opened"));
                    } else {
                        if self.wave_lanes.len() >= 64 {
                            self.wave_lanes.clear();
                        }
                        self.wave_lanes.insert(w.track, (key, lanes.clone()));
                    }
                    lanes
                }
            };
            let t_lanes = t0.elapsed();
            let (mut t_wave, mut t_merge) = (Duration::ZERO, Duration::ZERO);
            for (src, gain, _, _) in lanes.iter() {
                let t1 = Instant::now();
                let lane = crate::waveform::wave(src, &mut self.media, from, to, w.width as usize, w.exact)?;
                t_wave += t1.elapsed();
                let t2 = Instant::now();
                wave.merge(lane, &vec![*gain; w.width as usize]);
                t_merge += t2.elapsed();
            }
            let all = t0.elapsed();
            // A track's waveform answers in a third of a millisecond; one that took three
            // times that says where the time went (the processor at its slow clock makes every part four times as long).
            if !w.exact && all > Duration::from_micros(900) {
                eprintln!(
                    "slow waveform of track {}: {} us (the model {}, its lanes {}, the peaks {}, merging {}; {} columns)",
                    w.track,
                    all.as_micros(),
                    t_model.as_micros(),
                    (t_lanes - t_model).as_micros(),
                    t_wave.as_micros(),
                    t_merge.as_micros(),
                    w.width
                );
            }
            return Ok(v1::Waveform { min: wave.min, max: wave.max, pending: wave.pending, micros: all.as_micros() as u64 });
        }
        // A multicam's: the clip its sound comes from (its sound angle, else the angle it
        // shows), at that clip's own time.
        let (of, from, to) = if p.is_multicam(w.clip) {
            let (c, offset) = sound_angle_clip(p, w.clip, w.from)?;
            let shift = offset as f64 / FLICKS_PER_SAMPLE as f64;
            (c, from + shift, to + shift)
        } else {
            (w.clip, from, to)
        };
        // A clip's: at its clip gain.
        let gain = playback::clip_gain(self.editing.model()?, of);
        let t_model = t0.elapsed();
        let src = self.clip_track_source(of, &w.clip_track)?;
        let t_src = t0.elapsed();
        let wave = crate::waveform::wave(&src, &mut self.media, from, to, w.width as usize, w.exact)?;
        let t_wave = t0.elapsed();
        let at = |v: Vec<f32>| v.into_iter().map(|x| x * gain).collect();
        let (min, max) = (at(wave.min), at(wave.max));
        let all = t0.elapsed();
        // As for a track's: a slow answer says where its time went.
        if !w.exact && all > Duration::from_micros(900) {
            eprintln!(
                "slow waveform of clip {}: {} us (the model {}, its sound's files {}, the peaks or samples {}, its gain {}; {} columns of {:.0} samples)",
                w.clip,
                all.as_micros(),
                t_model.as_micros(),
                (t_src - t_model).as_micros(),
                (t_wave - t_src).as_micros(),
                (all - t_wave).as_micros(),
                w.width,
                (to - from) / w.width.max(1) as f64
            );
        }
        Ok(v1::Waveform { min, max, pending: wave.pending, micros: all.as_micros() as u64 })
    }

    /// AddMulticam lined up: each angle's `mark` made its clip's event time at its time 0
    /// (by start timecode or by marks), and how it was lined up in its props; Editing
    /// makes the devices, sync entries and group from it (Project::add_multicam_clips).
    fn multicam_object(&mut self, m: v1::AddMulticam) -> Result<v1::AddMulticam> {
        ensure!(!m.angles.is_empty(), tx!("AddMulticam needs at least one angle"));
        ensure!(!(m.line_up && m.sync() == v1::MulticamSync::Sound), tx!("not inside a transaction: lined up by the engine, it is answered once its thread has matched the angles' sound"));
        let sync = m.sync();
        let mut points = Vec::new();
        let mut names: Vec<String> = Vec::new();
        for (i, a) in m.angles.iter().enumerate() {
            let tracks = self.editing.model()?.clip_tracks(a.clip).with_context(|| tx!("angle {index}", index = i + 1))?;
            ensure!(!tracks.is_empty(), tx!("clip {clip} has no tracks", clip = a.clip));
            let name = if a.name.is_empty() { angle_letter(i) } else { a.name.clone() };
            ensure!(!names.contains(&name), tx!("two angles are called {name}"));
            names.push(name);
            let marks = || self.editing.marks(a.clip);
            let clip_name = || self.editing.model().ok().and_then(|p| p.object(a.clip).ok()).and_then(|o| match o.props.get("editbrain.name") {
                Some(timeline::Value::Text(t)) => Some(t.clone()),
                _ => None,
            });
            let named = |what: &str| format!("clip {}{} has no {what}", a.clip, clip_name().map(|n| format!(" ({n})")).unwrap_or_default());
            points.push(if sync == v1::MulticamSync::Marks || sync == v1::MulticamSync::Sound {
                a.mark
            } else if sync == v1::MulticamSync::InPoints {
                marks()?.0.ok_or_else(|| anyhow!(named("in point")))?
            } else if sync == v1::MulticamSync::OutPoints {
                marks()?.1.ok_or_else(|| anyhow!(named("out point")))?
            } else {
                // Where the timecode's midnight falls in the clip's time, by its first
                // picture track (else its first track).
                let t = tracks.iter().find(|t| t.name.starts_with('V')).unwrap_or(&tracks[0]);
                -(self.media.start(&t.media).with_context(|| tx!("clip {clip}'s {name}", clip = a.clip, name = t.name))? + t.offset)
            });
        }
        // Each angle's event time at its clip time 0: the shared moment (a mark, or the
        // timecode's midnight) is event time 0, so its clip time there is minus that.
        let mut m = m;
        for ((a, name), p) in m.angles.iter_mut().zip(names).zip(points) {
            a.name = name;
            a.mark = -p;
        }
        let method = match sync {
            v1::MulticamSync::Timecode => "timecode",
            v1::MulticamSync::Sound => "audio",
            _ => "marks",
        };
        let mut props: serde_json::Map<String, serde_json::Value> =
            if m.props_json.trim().is_empty() { Default::default() } else { serde_json::from_str(&m.props_json).context(tx!("props_json must be a JSON object"))? };
        props.insert(LINED_UP_BY.into(), method.into());
        m.props_json = serde_json::Value::Object(props).to_string();
        Ok(m)
    }

    fn check_source_tracks(&mut self, edit_json: &str) -> Result<()> {
        // A malformed edit is refused with its own reason when it is applied.
        let Ok(w) = serde_json::from_str::<timeline::SourceEdit>(edit_json) else { return Ok(()) };
        if w.clip.is_some() || w.from_sequence.is_some() {
            return Ok(()); // the clip's or sequence's tracks are checked as the edit is made
        }
        for t in &w.tracks {
            if t.starts_with('V') {
                self.media.clip(&w.media).with_context(|| tx!("{t} of {media}", media = w.media))?;
            } else if let Some(n) = t.strip_prefix('A').and_then(|n| n.parse::<usize>().ok()) {
                let have = self.media.audio(&w.media).with_context(|| tx!("{t} of {media}", media = w.media))?.tracks.len();
                ensure!(n >= 1 && n <= have, if have == 1 { tx!("{media} has {have} audio track, so no {t}", media = w.media) } else { tx!("{media} has {have} audio tracks, so no {t}", media = w.media) });
            }
        }
        Ok(())
    }

    /// A source edit of picture whose rate is not the sequence's, with that picture's
    /// frame grid filled in, so it goes in on a frame of its own; None to leave it.
    /// A source edit from a title clip with the clip's title as its items' own, so each
    /// use keeps the title it was cut in with.
    fn with_title(&mut self, edit_json: &str) -> Option<String> {
        let mut w = serde_json::from_str::<timeline::SourceEdit>(edit_json).ok()?;
        let model = self.editing.model().ok()?;
        let clip = w.clip.filter(|&c| model.is_title(c))?;
        if w.props.contains_key(timeline::clip::TITLE) {
            return None;
        }
        let spec = playback::title_spec(model, &timeline::Item { id: 0, start: 0, dur: 0, source: timeline::Source::Clip { clip, track: "V1".into() }, source_in: 0, slip: 0, props: Default::default() });
        w.props.insert(timeline::clip::TITLE.into(), serde_json::from_value(spec).ok()?);
        serde_json::to_string(&w).ok()
    }

    /// A source edit from a multicam with the angle the group plays now (its default,
    /// which the source monitor shows) as its items' own, its sound pieces with the
    /// group's sound angle where one is set: each piece keeps the angle it was cut in
    /// with when the source monitor is turned to another.
    fn with_angle(&mut self, edit_json: &str) -> Option<String> {
        let mut w = serde_json::from_str::<timeline::SourceEdit>(edit_json).ok()?;
        let model = self.editing.model().ok()?;
        let mc = w.clip.filter(|&c| model.is_multicam(c))?;
        if w.props.contains_key(timeline::multicam::ANGLE) {
            return None;
        }
        let angles = model.angles(mc).ok()?;
        let wanted = match model.object(mc).ok()?.props.get(timeline::multicam::DEFAULT_ANGLE) {
            Some(timeline::Value::Text(t)) => Some(t.clone()),
            _ => None,
        };
        let name = angles.iter().find(|a| Some(&a.name) == wanted.as_ref()).or_else(|| angles.first())?.name.clone();
        // Its sound from another angle, if the group is set so (the source monitor's Sound list).
        if let Some(sound) = model.sound_angle(mc).filter(|s| *s != name) {
            w.sound_props.insert(timeline::multicam::ANGLE.into(), timeline::Value::Text(sound));
        }
        w.props.insert(timeline::multicam::ANGLE.into(), timeline::Value::Text(name));
        serde_json::to_string(&w).ok()
    }

    fn with_picture_grid(&mut self, edit_json: &str) -> Option<String> {
        let mut w = serde_json::from_str::<timeline::SourceEdit>(edit_json).ok()?;
        let grid = self.picture_grid(&w);
        if grid == w.picture_grid {
            return None;
        }
        w.picture_grid = grid;
        serde_json::to_string(&w).ok()
    }

    fn picture_grid(&mut self, w: &timeline::SourceEdit) -> Option<(i64, i64)> {
        let name = w.tracks.iter().find(|t| t.starts_with('V'))?;
        let model = self.editing.model().ok()?;
        let rate = model.sequence(w.sequence).ok()?.rate;
        let (key, offset) = match w.clip {
            Some(clip) => model.clip_tracks(clip).ok()?.into_iter().find(|t| &t.name == name).map(|t| (t.media, t.offset))?,
            None => (w.media.clone(), 0),
        };
        let clip = self.media.clip(&key).ok()?;
        if clip.is_still() || clip.rate.reduced() == (Rate { num: rate.0, den: rate.1 }).reduced() {
            return None;
        }
        Some((timeline::time::frame_flicks(clip.rate.num, clip.rate.den)?, offset))
    }

    /// What sequence `id` of the open project plays.
    fn sequence_program(&mut self, id: u64, canvas: (u32, u32), decode: PoolConfig) -> Result<Program> {
        let silent = self.editing.silent_tracks(id);
        let off = self.editing.automation_off(id);
        let t0 = Instant::now();
        // The sequence opens at once: its sound files are waited for a quarter second,
        // and what is not open by then is silent until it is (follow_sound_files makes
        // the program again as they come in).
        let keys = playback::audio_keys(self.editing.playing()?, id);
        let first = !keys.iter().any(|k| self.media.is_opening(k)); // made again while they come: no wait
        self.media.warm_audio(&keys, Some(if first { playback::WARM_AUDIO_WAIT } else { Duration::ZERO }));
        let warmed = t0.elapsed().as_secs_f64();
        self.media.leave_opening = true;
        self.media.hold_opening.store(true, std::sync::atomic::Ordering::Relaxed);
        let prog = if off.is_empty() {
            program(self.editing.playing()?, id, &mut self.media, canvas, decode, true, &silent)
        } else {
            let p = playback::without_track_keys(self.editing.playing()?, &off);
            program(&p, id, &mut self.media, canvas, decode, true, &silent)
        };
        self.media.leave_opening = false;
        self.media.hold_opening.store(false, std::sync::atomic::Ordering::Relaxed);
        let mut prog = prog?;
        let made = t0.elapsed().as_secs_f64();
        self.lay_renders(id, &mut prog);
        self.making.built = Some(renders_glue::Built { sequence: id, working: self.editing.working(), asked: canvas, silent: silent.clone(), off: off.clone() });
        let laid = t0.elapsed().as_secs_f64();
        self.show_matte(&mut prog);
        if t0.elapsed().as_secs_f64() > 0.3 {
            let (pic, n) = playback::opening_picture_took();
            eprintln!(
                "building sequence {id}: sound files {warmed:.2} ({} still opening), program {:.2} (opening {n} picture files: index {:.2}, proxy list {:.2}, original {:.2}, proxy pieces {:.2}), renders {:.2}, matte {:.2}",
                self.media.opening_left(),
                made - warmed,
                pic[0],
                pic[1],
                pic[2],
                pic[3],
                laid - made,
                t0.elapsed().as_secs_f64() - laid
            );
        }
        Ok(prog)
    }

    /// Open the project at `path` as OpenProject does (the monitors follow).
    fn open_project(&mut self, path: &Path) -> Result<()> {
        let kind = command::Kind::OpenProject(v1::OpenProject { path: path.display().to_string(), take_over: false });
        self.command(v1::Command { kind: Some(kind), ..Default::default() })?;
        Ok(())
    }

    /// The project closed (CloseProject, or another opened over it): neither monitor
    /// plays what was its any more (a clip, as a sequence already isn't), and everything
    /// opened for it is let go of (its media, their peaks and sidecars, its libraries'
    /// catalogs, its renders, the automatic mask's quick-look worker and its model), so its
    /// library and media folders can be moved (Windows refuses while a file in them is
    /// open). Work already handed to a thread keeps what it has till it ends: a render
    /// queued, a proxy being made (the library's), a matte being frozen.
    fn let_go_of_project(&mut self) -> Result<()> {
        self.close_monitors()?;
        // The render bar's views of its sequences hold their clips.
        self.making.playing = None;
        self.making.named = None;
        self.making.built = None;
        // Each sound track's lanes kept for its waveform hold its files.
        self.wave_lanes.clear();
        for c in self.budget.floored.drain(..) {
            c.set_floor(None);
        }
        self.render_clips.clear();
        self.media.forget_all();
        crate::flow::let_go();
        crate::automask::let_go();
        // The automatic mask's quick-look worker and its model: started again when next asked.
        self.segmenting.stop_worker();
        Ok(())
    }

    fn close_project(&mut self) -> Result<()> {
        self.command(v1::Command { kind: Some(command::Kind::CloseProject(v1::CloseProject {})), ..Default::default() })?;
        Ok(())
    }

    /// OpenProject: opened, this engine saying it has it open, and the user added to its
    /// people. Anyone may open a project; each bin and sequence has its own lock.
    fn open_locked(&mut self, o: v1::OpenProject) -> Result<(u64, String)> {
        let path = PathBuf::from(&o.path);
        ensure!(!o.path.is_empty(), tx!("OpenProject needs a path"));
        if let Some(of) = project::backup_of(&path) {
            return Err(crate::editing::Refused(format!("{} is the copy of {of} kept from before it was split into bins: open it as a project of its own (RestoreBackup)", path.display())).into());
        }
        let touched = self.lock.touched;
        self.lock = LockWatch { touched, ..Default::default() };
        let new = !path.exists();
        let media = &mut self.media;
        let t0 = Instant::now();
        let created = self.editing.command(command::Kind::OpenProject(o), &mut |p, applied, held| within_media(media, p, applied, held))?;
        // Whoever makes a project owns it (docs/media-tool.md, Deleting).
        if new && self.editing.read_only().is_none() {
            let me = crate::machine::this();
            let owner = serde_json::json!({"name": me.user, "by": me.user, "at": crate::about::date(unix_now())});
            if let Err(e) = self.editing.set_setting(PROJECT_OWNER, Some(owner)) {
                eprintln!("naming {}'s owner: {e:#}", path.display());
            }
        }
        let t_read = t0.elapsed().as_secs_f64();
        // A library in a folder beside the project is the one used, over one remembered
        // elsewhere: what was opened from there is let go of and opened again here.
        for id in crate::libraries::adopt_beside(&path, &self.project_libraries()) {
            eprintln!("opening {}: library {id} used from beside it", path.display());
        }
        if let Err(e) = crate::locks::take(&crate::locks::here(&path), false) {
            eprintln!("saying {} is open here: {e:#}", path.display());
        }
        // A lock from the project's last engine, from before bins had locks: gone.
        if crate::locks::read(&crate::locks::file(&path)).is_some_and(|h| !h.ours()) && matches!(crate::locks::state(&crate::locks::file(&path)), crate::locks::State::Free) {
            let _ = std::fs::remove_file(crate::locks::file(&path));
        }
        let me = crate::machine::this();
        if let Err(e) = project::meet(&path, &me.id, &me.name, &me.user, unix_now()) {
            eprintln!("noting {} in {}'s people: {e:#}", me.user, path.display());
        }
        let t_meet = t0.elapsed().as_secs_f64();
        self.look_at_locks(&path, true);
        let t_locks = t0.elapsed().as_secs_f64();
        self.note_waiting();
        let t_all = t0.elapsed().as_secs_f64();
        // Said from 150 ms: lazy_bins' open (45-50 ms) took 361 once in a full suite and
        // nothing said why.
        if t_all > 0.15 {
            eprintln!("opening {}: read {t_read:.2} s, locks and people {:.2}, others' locks {:.2}, waiting jobs {:.2}", path.display(), t_meet - t_read, t_locks - t_meet, t_all - t_locks);
        }
        Ok(created)
    }

    /// Jobs left in this machine's parts of the open project's library by an ingest that
    /// stopped part way, listed as waiting (not started) for the user to carry on or not.
    fn note_waiting(&self) {
        let Some(library) = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)) else { return };
        for part in crate::libraries::parts_of(&library) {
            if !part.online || ingest::catalog::written_elsewhere(&part.dir).is_some() {
                continue;
            }
            match self.ingester.waiting(&part.dir) {
                Ok(n) if n > 0 => eprintln!("{}: {n} files left waiting to ingest from before; not started until asked", part.dir.display()),
                Ok(_) => {}
                Err(e) => eprintln!("{}: the jobs left from before couldn't be read: {e:#}", part.dir.display()),
            }
        }
    }

    /// Said when one ask had many bins and sequences read (20 or more): each is read
    /// from the project's folder, held until not needed for a minute, and letting a
    /// hundred go holds the engine half a second (asks for the whole
    /// project, made every minute or two, were behind the engine's short stalls).
    fn say_read_many(&self, had: usize, name: &str) {
        let now = self.editing.loaded().len();
        if now >= had + 20 {
            eprintln!("read {} bins and sequences for {} ({now} held)", now - had, if name.is_empty() { "?" } else { name });
        }
    }

    fn follow_lock(&mut self) {
        let Some(path) = self.editing.path().map(Path::to_path_buf) else {
            self.lock.scan = None;
            self.lock.looks = None;
            return;
        };
        let t0 = Instant::now();
        let mut laps: Vec<(&str, f64)> = Vec::new();
        let lap = |what: &'static str, laps: &mut Vec<(&'static str, f64)>| laps.push((what, t0.elapsed().as_secs_f64()));
        // Its heartbeats are written on a thread of their own, while this loop turns.
        self.lock.beater.get_or_insert_with(|| crate::locks::Beater::start(self.editing.holding.clone())).turned();
        // Never while the picture moves: what is read back waits till it stops.
        let moving = self.session.as_ref().is_some_and(|s| matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0));
        // The files are looked at on a thread of their own: only what a look found is
        // followed here.
        if self.lock.looks.as_ref().is_none_or(|l| l.path() != path)
            && let Some(looker) = self.editing.looker()
        {
            self.lock.looks = Some(crate::locks::Looks::start(looker, READ_ONLY_LOOK));
        }
        if let Some(l) = &self.lock.looks {
            l.rest(moving);
        }
        if moving {
            return;
        }
        // A look is followed as soon as it is there; the rest every half second.
        let look = self.lock.looks.as_ref().and_then(|l| l.take());
        let lately = self.lock.looked.is_some_and(|t| t.elapsed() < READ_ONLY_LOOK);
        if look.is_none() && lately {
            return;
        }
        let followed = match look {
            Some(Ok(look)) => self.editing.follow_with(look),
            Some(Err(e)) => Err(e.context(tx!("looking at its files"))),
            None => Ok(false),
        };
        match followed {
            Ok(false) => {}
            Ok(true) => {
                // Played as written: each monitor showing a sequence follows it.
                self.followed = self.editing.working();
                for (seq, active) in [(self.session.as_ref().and_then(|s| s.sequence), true), (self.parked.session.as_ref().and_then(|s| s.sequence), false)] {
                    if seq.is_none() {
                        continue;
                    }
                    let r = if active { self.follow_timeline() } else { self.on_monitor(self.other(), |c| c.follow_timeline()) };
                    if let Err(e) = r {
                        eprintln!("playing {} as written: {e:#}", path.display());
                    }
                }
            }
            Err(e) => eprintln!("reading {} again: {e:#}", path.display()),
        }
        lap("read again", &mut laps);
        if lately {
            return;
        }
        self.lock.looked = Some(Instant::now());
        self.look_at_locks(&path, false);
        lap("locks", &mut laps);
        // Bins and sequences not needed for a minute, out of memory (read again as they
        // are needed): never what either monitor shows.
        let minute = crate::locks::minute();
        // Not while bins are read for whole-project work: it needs every one.
        if self.bins.is_none() && self.lock.let_go.is_none_or(|t| t.elapsed() >= minute / 6) {
            self.lock.let_go = Some(Instant::now());
            let mut keep: Vec<timeline::units::Unit> =
                [self.session.as_ref().and_then(|s| s.sequence), self.parked.session.as_ref().and_then(|s| s.sequence)].into_iter().flatten().map(timeline::units::Unit::Sequence).collect();
            // And the bin of a clip either one plays.
            for clip in [self.session.as_ref().and_then(|s| s.clip), self.parked.session.as_ref().and_then(|s| s.clip)].into_iter().flatten() {
                keep.extend(self.editing.home_of(clip));
            }
            // A few at a time, the next few a second on: on a feature a pass of four is a
            // few hundredths of a second at most (a reel of 1,500 items is the most of it),
            // where a whole project's bins going at once (after a relink read them all)
            // held the engine for seconds.
            const AT_ONCE: usize = 4;
            let n = self.editing.let_go_idle(minute, &keep, AT_ONCE);
            if n == AT_ONCE {
                self.lock.let_go = Instant::now().checked_sub((minute / 6).saturating_sub(Duration::from_secs(1)));
            }
            if n > 0 {
                eprintln!("let go of {n} bin{} and sequence{} not needed for a minute; {} read", if n == 1 { "" } else { "s" }, if n == 1 { "" } else { "s" }, self.editing.loaded().len());
            }
        }
        lap("let go", &mut laps);
        // Said when over a second, or EDITBRAIN_FOLLOW_LOG_S (measuring the pass).
        if t0.elapsed().as_secs_f64() > std::env::var("EDITBRAIN_FOLLOW_LOG_S").ok().and_then(|v| v.parse().ok()).unwrap_or(1.0) {
            let mut was = 0.0;
            let parts: Vec<String> = laps.iter().map(|(w, t)| { let d = t - was; was = *t; format!("{w} {d:.2}") }).collect();
            eprintln!("following {}: {}", path.display(), parts.join(", "));
        }
    }
    /// The local cache kept to its size (a preference, 20 GB to start).
    fn follow_cache_size(&self) {
        let gb = self.preferences.get(CACHE_GB).get(CACHE_GB).and_then(|v| v.trim().parse::<f64>().ok()).filter(|g| *g >= 1.0).unwrap_or(CACHE_GB_DEFAULT);
        shared::set_limit((gb * (1u64 << 30) as f64) as u64);
        shared::keep_trimmed();
    }

    /// Who holds what in the open project, who is working in it, and the asks; what was
    /// held here and is gone (a bin deleted) let go of; idle release; asks given.
    /// `now`: read the lock folder here and now (after a command that took or let go of
    /// something: Status says so at once); else the scanner thread's latest reading, unless
    /// it began before the last reading made here now.
    fn look_at_locks(&mut self, path: &Path, now: bool) {
        use timeline::units::Unit;
        if self.lock.scan.as_ref().is_none_or(|s| s.path() != path) {
            self.lock.scan = Some(crate::locks::Scanner::start(path));
            self.lock.read_now = None;
        }
        let scan = if now {
            let got = crate::locks::scan(path);
            self.lock.read_now = got.at;
            got
        } else {
            let Some(got) = self.lock.scan.as_ref().and_then(|s| s.latest()) else { return };
            if self.lock.read_now.is_some_and(|t| got.at.is_none_or(|a| a < t)) {
                return;
            }
            got
        };
        // Read in place: the whole project was cloned here every half second for this.
        let Ok((on, minutes, _, _)) = self.editing.model().map(idle_release) else { return };
        let holding = self.editing.holding.clone();
        // Held here, no longer in the project: let go.
        let gone: Vec<Unit> = holding.lock().unwrap().units.iter().copied().filter(|u| *u == Unit::Project || !self.editing.has_unit(*u)).collect();
        for u in gone {
            self.editing.written();
            crate::locks::let_go(&holding, u);
        }
        // Idle release.
        let idle_for = self.lock.touched.map_or(Duration::ZERO, |t| t.elapsed());
        if on && idle_for >= crate::locks::minute() * minutes && !holding.lock().unwrap().units.is_empty() {
            self.editing.written();
            let n = crate::locks::let_go_all(&holding);
            eprintln!("idle {} minutes: let go of {n} bins and sequences", minutes);
            self.lock.idle = true;
        }
        // Asks: for what is held here, and this engine's own.
        let held: std::collections::BTreeSet<Unit> = holding.lock().unwrap().units.clone();
        let mut asks = Vec::new();
        let mut seen = HashMap::new();
        for (mut a, f) in scan.asks {
            let Some(u) = self.editing.unit_of(a.id) else {
                continue;
            };
            let mine = a.asker.ours();
            if mine {
                // Given (or let go of): taken at once, once.
                if (a.answer.is_empty() || a.answer == "given") && !held.contains(&u) && crate::locks::hold(&holding, u, false).is_ok() {
                    a.answer = "taken".into();
                    let _ = crate::locks::write_ask(&f, &a);
                }
            } else if held.contains(&u) && a.answer.is_empty() {
                let first = *self.lock.asked.get(&f).unwrap_or(&Instant::now());
                seen.insert(f.clone(), first);
                if first.elapsed() >= crate::locks::minute() * ASK_WAIT_MINUTES && idle_for >= crate::locks::minute() * IDLE_ASKED_MINUTES {
                    self.editing.written();
                    crate::locks::let_go(&holding, u);
                    a.answer = "given".into();
                    let _ = crate::locks::write_ask(&f, &a);
                    eprintln!("no answer, and idle: {} given to {}", self.editing.unit_name(u), a.asker.user);
                }
            } else if !(mine || a.answer.is_empty()) {
                continue;
            }
            if mine || a.answer.is_empty() {
                asks.push(v1::Ask {
                    id: a.id,
                    name: self.editing.unit_name(u),
                    machine: a.asker.machine.clone(),
                    user: a.asker.user.clone(),
                    machine_id: a.asker.machine_id.clone(),
                    pid: a.asker.pid,
                    at: a.asker.since,
                    mine,
                    answer: if a.answer == "taken" { "given".into() } else { a.answer.clone() },
                });
            }
        }
        self.lock.asked = seen;
        self.lock.asks = asks;
        // Who holds what, and who is working.
        let (mut holds, mut working) = (Vec::new(), Vec::new());
        for (u, _, st, own) in scan.all {
            let (holder, stale, ours) = match st {
                crate::locks::State::Held { holder, stale } => (holder, stale, false),
                crate::locks::State::Ours => (own.unwrap_or_else(self_holder), false, true),
                crate::locks::State::Free => continue,
            };
            match u {
                Some(u) => {
                    let exists = match u {
                        Unit::Bin(_) | Unit::Sequence(_) => self.editing.has_unit(u),
                        Unit::Project => false,
                    };
                    if !exists {
                        continue;
                    }
                    let (id, kind) = match u {
                        Unit::Bin(id) => (id, "bin"),
                        Unit::Sequence(id) => (id, "sequence"),
                        Unit::Project => continue,
                    };
                    holds.push(v1::Held {
                        id,
                        kind: kind.into(),
                        name: self.editing.unit_name(u),
                        machine: holder.machine,
                        user: holder.user,
                        since: holder.since,
                        stale,
                        ours,
                        machine_id: holder.machine_id,
                        pid: holder.pid,
                    });
                }
                None => working.push(v1::Working { machine: holder.machine, user: holder.user, machine_id: holder.machine_id, pid: holder.pid, since: holder.since, stale, me: ours }),
            }
        }
        working.sort_by_key(|w| !w.me);
        self.lock.holds = holds;
        self.lock.working = working;
    }

    /// The open project's lock, as Status says it: always this engine's own now that
    /// each bin and sequence has its own (Status.holds).
    fn project_lock(&self) -> Option<v1::ProjectLock> {
        self.editing.path()?;
        let me = crate::machine::this();
        Some(v1::ProjectLock { machine: me.name, user: me.user, ..Default::default() })
    }

    /// GetPeople: who has worked on the project at `path` (empty: the open one), who is
    /// working in it now, and what each holds.
    fn people(&self, path: &str) -> Result<serde_json::Value> {
        use timeline::units::Unit;
        let path = if path.is_empty() { self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open: name one")))?.to_path_buf() } else { project_path(path)? };
        let me = crate::machine::this();
        let open_here = self.editing.path() == Some(path.as_path());
        let model = if open_here { self.editing.model().ok() } else { None };
        let locks = crate::locks::all(&path);
        let holder_of = |st: &crate::locks::State, f: &Path| match st {
            crate::locks::State::Held { holder, stale } => Some((holder.clone(), *stale, false)),
            crate::locks::State::Ours => crate::locks::read(f).map(|h| (h, false, true)),
            crate::locks::State::Free => None,
        };
        let working: Vec<serde_json::Value> = locks
            .iter()
            .filter(|(u, _, _)| u.is_none())
            .filter_map(|(_, f, st)| holder_of(st, f))
            .map(|(h, stale, ours)| {
                let holds: Vec<serde_json::Value> = locks
                    .iter()
                    .filter_map(|(u, f, st)| Some((u.as_ref()?, holder_of(st, f)?)))
                    .filter(|(_, (o, _, _))| o.machine_id == h.machine_id && o.pid == h.pid)
                    .map(|(u, _)| {
                        let (kind, id) = match u {
                            Unit::Bin(id) => ("bin", *id),
                            Unit::Sequence(id) => ("sequence", *id),
                            Unit::Project => ("project", 0),
                        };
                        serde_json::json!({"kind": kind, "id": id, "name": model.map(|p| crate::locks::name_of(p, *u))})
                    })
                    .collect();
                serde_json::json!({"machine_id": h.machine_id, "machine": h.machine, "user": h.user, "pid": h.pid, "since": h.since, "stale": stale, "me": ours, "holds": holds})
            })
            .collect();
        let people: Vec<serde_json::Value> = project::people(&path)?
            .into_iter()
            .map(|p| {
                let holding = working.iter().any(|w| w["machine_id"] == p.machine_id.as_str() && w["user"] == p.user.as_str());
                serde_json::json!({"machine_id": p.machine_id, "machine": p.machine, "user": p.user, "first": p.first, "last": p.last,
                                   "holding": holding, "me": p.machine_id == me.id && p.user == me.user})
            })
            .collect();
        // The first other engine working in it, as the Projects and libraries window says "has it open".
        let lock = working.iter().find(|w| w["me"] != true).map(|w| serde_json::json!({"machine": w["machine"], "user": w["user"], "since": w["since"], "stale": w["stale"], "ours": false}));
        // Its owner (who may delete its media, docs/media-tool.md): {"name", "by", "at"}, or null.
        let owner = if open_here { self.editing.setting(PROJECT_OWNER).cloned() } else { project::read_setting(&path, PROJECT_OWNER).ok().flatten() };
        Ok(serde_json::json!({"people": people, "working": working, "lock": lock, "owner": owner, "you": me.user}))
    }

    /// `path` to the top of the recent projects (`was` taken off: it was renamed).
    fn note_recent(&mut self, path: &Path, was: Option<&Path>) {
        let r = &mut self.settings.recent_projects;
        r.retain(|p| p != path && Some(p.as_path()) != was);
        r.insert(0, path.to_path_buf());
        r.truncate(crate::settings::RECENT);
        if let Err(e) = self.settings.save() {
            eprintln!("engine settings: {e}");
        }
    }

    /// Where renders go when no path is given: the output folder set, else ~/Videos
    /// (~/Movies on macOS), or home if there is none.
    fn output_folder(&self) -> PathBuf {
        self.settings.output_folder.clone().unwrap_or_else(|| {
            let home = platform::paths::home();
            let videos = home.join(if cfg!(target_os = "macos") { "Movies" } else { "Videos" });
            if videos.is_dir() { videos } else { home }
        })
    }

    /// A sequence built for output, and the canvas it is composited at: the sequence's
    /// frame, else its first picture's (titles are drawn for it).
    fn built_for_output(&mut self, p: &timeline::Project, seq: &timeline::Sequence, silent: &std::collections::BTreeSet<u64>, sound: audio::graph::Layout) -> Result<(playback::Built, (u32, u32))> {
        let mut b = playback::build_for(p, seq, seq.format().size.unwrap_or(DEFAULT_CANVAS), &mut self.media, silent, sound)?;
        if seq.format().size.is_none()
            && let Some(first) = b.info.iter().find(|l| !matches!(l.spec.placement, Placement::At(..))).map(|l| (l.spec.descriptor.width, l.spec.descriptor.height))
            && first != DEFAULT_CANVAS
        {
            b = playback::build_for(p, seq, first, &mut self.media, silent, sound)?;
        }
        let canvas = seq.format().size.or_else(|| b.info.iter().find(|l| !matches!(l.spec.placement, Placement::At(..))).map(|l| (l.spec.descriptor.width, l.spec.descriptor.height))).unwrap_or(DEFAULT_CANVAS);
        Ok((b, canvas))
    }

    /// ExportFrames: frames of a sequence or a clip saved as pictures, a job in the
    /// render queue.
    fn export_frames(&mut self, x: &v1::ExportFrames) -> Result<u64> {
        ensure!((x.sequence != 0) != (x.clip != 0), tx!("ExportFrames needs a sequence or a clip, one of them"));
        // The file's extension, FFmpeg's encoder for it, and its conversion.
        let (ext, codec, args): (&str, &str, &[&str]) = match x.format.as_str() {
            "" | "png" => ("png", "png", &["-pix_fmt", "rgb24"]),
            "tiff" | "tif" => ("tif", "tiff", &["-pix_fmt", "rgb48le", "-compression_algo", "deflate"]),
            "jpeg" | "jpg" => ("jpg", "mjpeg", &["-pix_fmt", "yuvj444p", "-q:v", "2"]),
            f => bail!(tx!("frames are saved as png, tiff or jpeg, not {f:?}")),
        };
        ensure!((x.width == 0) == (x.height == 0), tx!("a size is a width and a height, or neither"));
        // The sequence, or the clip as a sequence of its own (as the source monitor plays it).
        let (p, seq_id, name, start, target) = if x.sequence != 0 {
            self.editing.ensure_named(&x.sequence.to_string(), false)?;
            let p = self.editing.playing()?.clone();
            let name = p.sequence(x.sequence)?.name.clone();
            (p, x.sequence, name, 0, x.sequence)
        } else {
            let (p, seq) = self.clip_sequence(x.clip)?;
            let name = p.object(x.clip)?.props.get("editbrain.name").and_then(|v| if let timeline::Value::Text(t) = v { Some(t.clone()) } else { None }).unwrap_or_else(|| "clip".into());
            let start = self.clips_info(&[x.clip]).ok().and_then(|v| v.first().and_then(|c| c["start"].as_i64())).unwrap_or(0);
            (p, seq, name, start, x.clip)
        };
        let seq = p.sequence(seq_id)?;
        let rate = media::time::Rate { num: seq.rate.0, den: seq.rate.1 };
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).ok_or_else(|| anyhow!(tx!("rate {num}/{den} is not a whole number of flicks", num = seq.rate.0, den = seq.rate.1)))?;
        let length = seq.tracks.iter().flat_map(|t| &t.items).map(|i| i.start + i.dur).max().map_or(0, |end| end.div_euclid(frame));
        let mut frames: Vec<i64> = x.frames.clone();
        if x.markers {
            let shown = if x.sequence != 0 { p.sequence_markers(x.sequence)? } else { p.markers_of_clip(x.clip)? };
            frames.extend(shown.iter().map(|m| m.at.div_euclid(frame)));
        }
        if x.marks {
            let (i, o) = self.editing.marks(target)?;
            frames.extend(i.map(|i| i.div_euclid(frame)));
            // The out mark is the frame after the last marked one.
            frames.extend(o.map(|o| (o + frame - 1).div_euclid(frame) - 1));
        }
        frames.sort_unstable();
        frames.dedup();
        ensure!(!frames.is_empty(), tx!("no frames to save: give frames, or ask for markers or marks it has"));
        if let Some(&bad) = frames.iter().find(|&&n| n < 0 || n >= length) {
            bail!(tx!("frame {bad} is not in {name} (frames 0 to {length})", length = length - 1));
        }
        let folder = if x.folder.is_empty() { self.output_folder() } else { PathBuf::from(&x.folder) };
        ensure!(folder.is_absolute() && folder.is_dir(), tx!("frames are saved in a folder that is there, whole: not {folder:?}", folder = folder.display()));
        writable(&folder)?;
        let base = ingest::names::file_stem(if x.name.is_empty() { &name } else { &x.name }, "frame");
        let taken = self.renderer.taken();
        let start_frame = start.div_euclid(frame);
        let mut paths: Vec<PathBuf> = Vec::new();
        for &n in &frames {
            let tc = media::time::timecode(start_frame + n, rate, false).replace([':', ';'], "-");
            let free = |q: &PathBuf| !q.exists() && !taken.contains(q) && !paths.contains(q);
            let first = folder.join(format!("{base} {tc}.{ext}"));
            let path = if free(&first) { first } else { (2..).map(|k| folder.join(format!("{base} {tc} {k}.{ext}"))).find(free).expect("a free name") };
            paths.push(path);
        }
        // Every track as cut, but a caption track muted (hidden on the monitor, as the frame is shown).
        let hidden: std::collections::BTreeSet<u64> = self.editing.silent_tracks(seq.id).into_iter().filter(|t| seq.tracks.iter().any(|k| k.id == *t && k.kind == timeline::TrackKind::Caption)).collect();
        let (b, canvas) = self.built_for_output(&p, seq, &hidden, audio::graph::Layout::Stereo)?;
        let size = if x.width != 0 { (x.width, x.height) } else { canvas };
        ensure!((2..=16384).contains(&size.0) && (2..=16384).contains(&size.1) && size.0 % 2 == 0 && size.1 % 2 == 0, tx!("a frame is even, 2 to 16384 pixels a side: not {width}x{height}", width = size.0, height = size.1));
        let picture = crate::output::Picture {
            layers: b.layers,
            specs: b.info.iter().map(|l| l.spec).collect(),
            canvas,
            size,
            reframe: compositor::Reframe::Fit,
            rate,
            from: 0,
            to: length,
            aspect: seq.format().aspect,
            alpha: false, working: crate::colour::working(&p, seq),
        };
        let label = format!("{} frame{}", frames.len(), if frames.len() == 1 { "" } else { "s" });
        let preset = crate::output::Preset {
            name: format!("{} {label}", ext.to_uppercase()),
            builtin: true,
            ext: ext.into(),
            format: "image2".into(),
            video: Some(crate::output::VideoSpec { codec: codec.into(), pix_fmt: "gbrp10le".into(), args: args.iter().map(|s| s.to_string()).collect(), ..Default::default() }),
            audio: crate::output::AudioSpec { codec: "none".into(), ..Default::default() },
            size: None,
            limits: Default::default(),
            note: String::new(),
        };
        let work = crate::output::Work {
            tracks: Vec::new(),
            gains: Vec::new(),
            from: 0,
            to: 0,
            picture: Some(picture),
            preset,
            path: paths[0].clone(),
            stills: frames.into_iter().zip(paths).collect(),
        };
        Ok(self.renderer.add(&name, work, String::new()))
    }

    /// Render: the sequence's sound and picture as they are now, its range and file,
    /// queued.
    fn queue_render(&mut self, r: &v1::Render) -> Result<u64> {
        ensure!(r.sequence != 0, tx!("Render needs a sequence"));
        // A sequence let go of (not used for a while, or not yet read since the project
        // opened) read back in first, as a query naming it would be.
        self.editing.ensure_named(&r.sequence.to_string(), false)?;
        // A sub-master made again is made of its item's own stretch and tracks.
        let mut asked = r.clone();
        let sub = self.sub_master_asked(&mut asked)?;
        let r = &asked;
        // An ACES project's sub-master holds what the project works on, so it plays
        // through the same output transform as what it was made of.
        let aces = crate::colour::aces(self.editing.playing()?);
        let mut preset = match (&sub, aces) {
            (Some(_), true) => crate::output::working_preset(false),
            (Some(_), false) => crate::output::timeline_preset(),
            (None, _) => crate::output::preset(&r.preset)?,
        };
        let as_worked = preset.video.as_ref().is_some_and(|v| v.color == crate::output::WORKING);
        ensure!(!as_worked || aces, tx!("{name} writes ACEScct with no output transform: the project is not in ACES (Settings ▸ Project ▸ Color management)", name = preset.name));
        let reframe = compositor::Reframe::parse(&r.reframe, r.offset)?;
        ensure!((r.width == 0) == (r.height == 0), tx!("a render's size is a width and a height, or neither"));
        let p = self.editing.playing()?;
        let seq = p.sequence(r.sequence)?;
        let name = seq.name.clone();
        let rate = media::time::Rate { num: seq.rate.0, den: seq.rate.1 };
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).ok_or_else(|| anyhow!(tx!("sequence rate {num}/{den} is not a whole number of flicks", num = seq.rate.0, den = seq.rate.1)))?;
        let length = seq.tracks.iter().flat_map(|t| &t.items).map(|i| i.start + i.dur).max().map_or(0, |end| (end + frame - 1).div_euclid(frame));
        let (from, to) = match (r.from, r.to) {
            (0, 0) => match self.editing.marks(r.sequence)? {
                (Some(i), Some(o)) => (i.div_euclid(frame), (o + frame - 1).div_euclid(frame)),
                _ => (0, length),
            },
            (f, t) => (f, t),
        };
        ensure!(from >= 0 && to > from, tx!("nothing to render: frames {from} to {to}"));
        let mut silent = if r.as_heard { self.editing.silent_tracks(r.sequence) } else { Default::default() };
        let off = if r.as_heard { self.editing.automation_off(r.sequence) } else { Default::default() };
        let p = &if off.is_empty() { p.clone() } else { playback::without_track_keys(&p, &off) };
        let seq = p.sequence(r.sequence)?;
        // Caption tracks: left out of the picture unless the one burned in.
        let (how, which) = r.captions.split_once(':').map_or(("", 0), |(h, t)| (h, t.trim().parse::<u64>().unwrap_or(0)));
        ensure!(matches!(how, "" | "burn" | "embed") && (how.is_empty() || seq.tracks.iter().any(|t| t.id == which && t.kind == timeline::TrackKind::Caption)),
                tx!("captions is \"burn:<caption track id>\" or \"embed:<caption track id>\", not {captions:?}", captions = r.captions));
        for t in seq.tracks.iter().filter(|t| t.kind == timeline::TrackKind::Caption && !(how == "burn" && t.id == which)) {
            silent.insert(t.id);
        }
        for id in &r.only_tracks {
            ensure!(seq.tracks.iter().any(|t| t.id == *id), tx!("{id} is not a track of {name}", name = seq.name));
        }
        if !r.only_tracks.is_empty() {
            silent.extend(seq.tracks.iter().filter(|t| !r.only_tracks.contains(&t.id)).map(|t| t.id));
        }
        // A sub-master: what it is made of named now, as it is rendered; with sound when
        // a sound track is taken; made in this machine's cache, then copied into the library.
        let sub = match sub {
            Some((given, in_cut, again)) => {
                let taken: Vec<u64> = seq.tracks.iter().filter(|t| !silent.contains(&t.id)).map(|t| t.id).collect();
                ensure!(seq.tracks.iter().any(|t| t.kind == timeline::TrackKind::Video && taken.contains(&t.id)), tx!("a sub-master takes at least one picture track"));
                if seq.tracks.iter().any(|t| t.kind == timeline::TrackKind::Audio && taken.contains(&t.id)) {
                    preset = if aces { crate::output::working_preset(true) } else { crate::output::preset("DNxHR HQX")? };
                }
                let name = if given.trim().is_empty() { format!("{name} sub-master") } else { given.trim().to_owned() };
                if let Some(why) = ingest::names::check(&name) {
                    bail!("{why}");
                }
                let job = SubMasterJob { sequence: r.sequence, from: from * frame, to: to * frame, made_of: made_of(seq, &taken, from * frame, to * frame, aces), tracks: taken, in_cut, again };
                Some((name, job))
            }
            None => None,
        };
        // The sound in the preset's layout: stereo, or the mix's channels for a surround file.
        let sound = preset.audio.mix_layout()?;
        let (b, canvas) = self.built_for_output(p, seq, &silent, sound)?;
        ensure!(sound == audio::graph::Layout::Stereo || b.tracks.len() == sound.channels(), tx!("the {name} mix has {tracks} channels, not {channels}", name = sound.name(), tracks = b.tracks.len(), channels = sound.channels()));
        let path = if let Some((name, _)) = &sub {
            let dir = shared::cache_root().join("sub-masters");
            std::fs::create_dir_all(&dir).with_context(|| tx!("making {dir}", dir = dir.display()))?;
            let stem = ingest::names::file_stem(name, "sub-master");
            let taken = self.renderer.taken();
            (1..).map(|n| dir.join(if n == 1 { format!("{stem}.mov") } else { format!("{stem} {n}.mov") })).find(|f| !f.exists() && !taken.contains(f)).expect("a free name")
        } else if r.path.is_empty() {
            crate::output::file_for(&self.output_folder(), &name, &preset, &self.renderer.taken())
        } else {
            let at = PathBuf::from(&r.path);
            ensure!(at.is_absolute() && at.parent().is_some_and(Path::is_dir), tx!("a render path is whole, in a folder that is there: not {path:?}", path = r.path));
            writable(&at)?;
            if let Some(why) = ingest::names::check(&at.file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default()) {
                bail!("{why}");
            }
            at
        };
        if how == "embed" {
            // Beside the file, of its name: timed from the render's first frame.
            let frame = timeline::time::frame_flicks(rate.num, rate.den).unwrap_or(0);
            let x = v1::ExportCaptions { track: which, path: path.with_extension("scc").display().to_string(), format: "scc".into(), offset: -from * frame, strip_styling: false, speakers: false };
            self.export_captions(&x)?;
        }
        let seconds = (to - from) as f64 * rate.den as f64 / rate.num as f64;
        let note = crate::output::limits_note(&preset, seconds, rate.num as f64 / rate.den as f64);
        let picture = match preset.video {
            None => None,
            Some(_) => {
                let format = seq.format();
                let size = if r.width != 0 { (r.width, r.height) } else { preset.size.unwrap_or(canvas) };
                ensure!(
                    (2..=16384).contains(&size.0) && (2..=16384).contains(&size.1) && size.0 % 2 == 0 && size.1 % 2 == 0,
                    tx!("a render's frame is even, 2 to 16384 pixels a side: not {width}x{height}", width = size.0, height = size.1));
                Some(crate::output::Picture {
                    layers: b.layers,
                    specs: b.info.iter().map(|l| l.spec).collect(),
                    canvas,
                    size,
                    reframe,
                    rate,
                    from,
                    to,
                    aspect: format.aspect,
                    alpha: false,
                    // The canvas as it is for a preset with no transform.
                    working: if as_worked { Default::default() } else { crate::colour::working(p, seq) },
                })
            }
        };
        let work = crate::output::Work {
            tracks: b.tracks,
            gains: b.mix.iter().map(|&(_, g, pan)| audio::engine::pan_gains(g, pan)).collect(),
            from: rate.frame_to_sample(from),
            to: rate.frame_to_sample(to),
            picture,
            preset,
            path,
            stills: Vec::new(),
        };
        let job = self.renderer.add(&name, work, note);
        if let Some((name, sm)) = sub {
            let mut props = serde_json::Map::from_iter([(RENDERED.to_owned(), serde_json::Value::Bool(true)), (SUB_MASTER.to_owned(), serde_json::Value::Bool(true))]);
            if as_worked {
                props.insert(timeline::clip::INPUT_COLOUR.to_owned(), color::ColorSpace::AcesCct.id().into());
            }
            self.into_bins.push(IntoBin { render: Some(job), bin: SUB_MASTERS.into(), bin_id: None, project: self.editing.uid(), ingest: None, props, name: Some(name), sub: Some(sm), shot: None, made: None });
        } else if !r.bin.is_empty() {
            let props = serde_json::Map::from_iter([(RENDERED.to_owned(), serde_json::Value::Bool(true))]);
            self.into_bins.push(IntoBin { render: Some(job), bin: r.bin.clone(), bin_id: None, project: self.editing.uid(), ingest: None, props, name: None, sub: None, shot: None, made: None });
        }
        Ok(job)
    }

    /// Render.sub_master as asked: (its name, whether it is cut in, the item it is made
    /// again for). Made again, `r` takes that item's own stretch and tracks.
    fn sub_master_asked(&mut self, r: &mut v1::Render) -> Result<Option<(String, bool, u64)>> {
        let Some(sm) = r.sub_master.clone() else { return Ok(None) };
        if sm.again == 0 {
            return Ok(Some((sm.name, sm.in_cut, 0)));
        }
        let row = self.sub_masters(r.sequence)?.as_array().and_then(|rows| rows.iter().find(|x| x["item"].as_u64() == Some(sm.again)).cloned()).ok_or_else(|| anyhow!(tx!("{again} is not a sub-master in that sequence", again = sm.again)))?;
        let seq = self.editing.playing()?.sequence(r.sequence)?.clone();
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).ok_or_else(|| anyhow!(tx!("sequence rate {num}/{den} is not a whole number of flicks", num = seq.rate.0, den = seq.rate.1)))?;
        r.from = row["from"].as_i64().unwrap_or(0).div_euclid(frame);
        r.to = row["to"].as_i64().unwrap_or(0).div_euclid(frame);
        // Its tracks that are still there.
        r.only_tracks = row["tracks"].as_array().into_iter().flatten().filter_map(|t| t.as_u64()).filter(|id| seq.tracks.iter().any(|t| t.id == *id)).collect();
        let name = if sm.name.trim().is_empty() { row["name"].as_str().unwrap_or_default().to_owned() } else { sm.name };
        Ok(Some((name, true, sm.again)))
    }

    /// GetSubMasters: the sub-masters cut into a sequence, and whether each is out of date.
    fn sub_masters(&mut self, sequence: u64) -> Result<serde_json::Value> {
        self.editing.ensure_named(&sequence.to_string(), false)?;
        let p = self.editing.model()?;
        let seq = p.sequence(sequence)?;
        let mut rows = Vec::new();
        for t in &seq.tracks {
            for i in &t.items {
                let Some(v) = i.props.get(SUB_MASTER).and_then(|v| serde_json::to_value(v).ok()).filter(|v| v.is_object()) else { continue };
                let (from, to) = (v["from"].as_i64().unwrap_or(0), v["to"].as_i64().unwrap_or(0));
                let tracks: Vec<u64> = v["tracks"].as_array().into_iter().flatten().filter_map(|t| t.as_u64()).collect();
                let now = made_of(seq, &tracks, from, to, crate::colour::aces(&p));
                rows.push(serde_json::json!({"item": i.id, "track": t.id, "name": v["name"], "from": from, "to": to, "tracks": tracks, "out_of_date": v["made_of"].as_str() != Some(&now)}));
            }
        }
        Ok(serde_json::Value::Array(rows))
    }

    /// A sub-master's clip cut in over the stretch it was made of: on a new picture track
    /// above, or (made again) on its item's track, in its place. Inside the transaction
    /// that put its clip in the bin.
    fn place_sub_master(&mut self, sm: &SubMasterJob, clip: u64, name: &str) -> Result<()> {
        use command::Kind as K;
        let run = |s: &mut Self, kind| s.command(v1::Command { id: 0, transaction: 0, kind: Some(kind) }).map(|r| r.0);
        let track = if sm.again != 0 {
            let p = self.editing.model()?;
            p.sequence(sm.sequence)?.tracks.iter().find(|t| t.items.iter().any(|i| i.id == sm.again)).map(|t| t.id).ok_or_else(|| anyhow!(tx!("the sub-master it was made again for is gone from the cut")))?
        } else {
            run(self, K::AddTrack(v1::AddTrack { sequence: sm.sequence, kind: v1::TrackKind::Video as i32, name: String::new(), number: 0, close_gaps: false, ..Default::default() }))?
        };
        let what = serde_json::json!({"name": name, "from": sm.from, "to": sm.to, "tracks": sm.tracks, "made_of": sm.made_of});
        let edit = serde_json::json!({"kind": "overwrite", "sequence": sm.sequence, "clip": clip, "tracks": ["V1"], "source_in": 0, "dur": sm.to - sm.from, "at": sm.from,
                                      "patch": {"V1": track}, "precision": null, "props": {SUB_MASTER: what}, "unpatched": "leave_out"});
        run(self, K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: None }))?;
        Ok(())
    }

    /// A preference set true (as JSON text), else false.
    fn preference_bool(&self, key: &str) -> bool {
        self.preferences.get(key).get(key).is_some_and(|v| v.trim() == "true")
    }

    /// A preference that is on until it is set to anything but true.
    fn preference_on(&self, key: &str) -> bool {
        self.preferences.get(key).get(key).is_none_or(|v| v.trim() == "true")
    }

    /// The transcriber's tools folder, wherever one is said to be: the preference, else
    /// $EDITBRAIN_TOOLS, else one installed in editbrain's data folder, else `tools` in
    /// the media location named test-media.
    fn transcriber_folder(&self) -> Option<PathBuf> {
        let set = self.preferences.get(TRANSCRIBE_TOOLS).get(TRANSCRIBE_TOOLS).and_then(|v| serde_json::from_str::<String>(v).ok()).filter(|v| !v.is_empty());
        set.or_else(|| std::env::var("EDITBRAIN_TOOLS").ok().filter(|v| !v.is_empty()))
            .map(PathBuf::from)
            .or_else(|| transcriber_installed().then(transcriber_install_folder))
            .or_else(|| self.settings.media_locations.at.get("test-media").map(|p| p.join("tools")))
    }

    /// GetTranscriber's answer.
    fn transcriber_json(&self) -> serde_json::Value {
        let relative = platform::paths::venv_python(Path::new("venv"));
        let (folder, why) = match self.transcriber_folder() {
            None => (None, "no tools folder is set".to_string()),
            Some(f) if !platform::paths::venv_python(&f.join("venv")).exists() => (None, format!("the tools folder {} has no transcriber in it ({})", f.display(), relative.display())),
            Some(f) => (Some(f.display().to_string()), String::new()),
        };
        serde_json::json!({"folder": folder, "why": why, "install_folder": transcriber_install_folder().display().to_string(), "installed": transcriber_installed()})
    }

    /// Where python/transcribe.py and the tools venv it runs in are: (python, script).
    fn transcribe_tools(&self) -> Result<(PathBuf, PathBuf)> {
        let tools = self.transcriber_folder().ok_or_else(|| anyhow!(tx!("no tools folder: set Settings ▸ Media ▸ Transcription tools")))?;
        let python = platform::paths::venv_python(&tools.join("venv"));
        ensure!(python.exists(), tx!("no transcriber in the tools folder {tools}: {missing} is missing", tools = tools.display(), missing = platform::paths::venv_python(Path::new("venv")).display()));
        // The script beside the engine: <repo>/target/<profile>/editbrain-engine.
        let exe = std::env::current_exe()?;
        let script = exe.ancestors().map(|a| a.join("python/transcribe.py")).find(|p| p.exists()).ok_or_else(|| anyhow!(tx!("python/transcribe.py not found beside the engine")))?;
        Ok((python, script))
    }

    /// The language the transcriber is told (Settings ▸ Media and ingest ▸ Transcription
    /// language): None for whisper to guess.
    fn transcribe_language(&self) -> Option<String> {
        let set = self.preferences.get(TRANSCRIBE_LANGUAGE).get(TRANSCRIBE_LANGUAGE).and_then(|v| serde_json::from_str::<String>(v).ok());
        match set.as_deref().map(str::trim) {
            None | Some("") => Some("en".into()),
            Some("auto") => None,
            Some(code) => Some(code.to_string()),
        }
    }

    /// A media key's transcript, if it has one.
    fn find_transcript(&self) -> impl Fn(&str) -> Option<std::sync::Arc<crate::edit_list::Transcript>> + '_ {
        move |key| {
            self.transcript_path(key)
                .ok()
                .filter(|(p, k)| crate::libraries::source_hash(k).is_none_or(|h| crate::transcribing::belongs(p, &h)))
                .and_then(|(p, _)| crate::edit_list::load(&p))
        }
    }

    /// The frames kept before and after words marked (transcript.pad_in, pad_out).
    fn word_pads(&self) -> (i64, i64) {
        let get = |k: &str, d: i64| self.preferences.get(k).get(k).and_then(|v| v.trim().parse::<f64>().ok()).map_or(d, |v| (v.round() as i64).max(0));
        (get(crate::edit_list::PAD_IN, crate::edit_list::PADS.0), get(crate::edit_list::PAD_OUT, crate::edit_list::PADS.1))
    }

    /// The rate a clip or sequence plays at: a sequence's, a clip's picture's.
    fn source_rate(&mut self, of: crate::edit_list::Of) -> Result<[i64; 2]> {
        use crate::edit_list::Of;
        Ok(match of {
            Of::Sequence(s) => {
                let r = self.editing.model()?.sequence(s)?.rate;
                [r.0, r.1]
            }
            Of::Clip(c) => {
                let info = self.clips_info(&[c])?;
                let r = &info[0]["rate"];
                [r[0].as_i64().unwrap_or(24000), r[1].as_i64().unwrap_or(1001)]
            }
        })
    }

    /// GetWords.
    fn words(&mut self, q: &v1::GetWords) -> Result<serde_json::Value> {
        use crate::edit_list::{self as el, Of};
        let of = match (q.clip, q.sequence) {
            (0, 0) => bail!(tx!("GetWords takes a clip or a sequence")),
            (_, 0) => Of::Clip(q.clip),
            _ => Of::Sequence(q.sequence),
        };
        let rate = self.source_rate(of)?;
        let pads = self.word_pads();
        let find = self.find_transcript();
        let within = match (q.within_from, q.within_to) {
            (Some(a), Some(b)) => Some((a, b)),
            _ => None,
        };
        let (track, rows, trs) = el::words(self.editing.model()?, &find, of, within)?;
        let mut v = serde_json::json!({"track": track.unwrap_or(0), "rate": rate, "words": el::rows_json(&trs, &rows)});
        if let (Some(a), Some(b)) = (q.first, q.last) {
            ensure!(a >= 0 && b >= a && (b as usize) < rows.len(), tx!("words {a} to {b}: it has {count} words", count = rows.len()));
            let frame = timeline::time::frame_flicks(rate[0], rate[1]).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate[0], den = rate[1])))?;
            let (i, o) = el::bounds(&trs, &rows, a as usize, b as usize, frame, pads);
            v["in"] = i.into();
            v["out"] = o.into();
        }
        Ok(v)
    }

    fn project_key(&self) -> String {
        self.editing.path().map(|p| p.display().to_string()).unwrap_or_default()
    }

    /// The open project's edit list.
    fn edit_list_rows(&self) -> Result<Vec<crate::edit_list::Entry>> {
        let id = self.editing.model()?.id;
        match self.editing.view_value(id, crate::edit_list::KEY) {
            Some(v) if !v.is_null() => serde_json::from_value(v).context(tx!("the project's edit list")),
            _ => Ok(Vec::new()),
        }
    }

    /// The clips and sequences the edit list's rows are of, read if they aren't yet: the
    /// rows are kept beside the project and name them by id, so nothing else has read
    /// them in a project just opened (the list then had no speakers, and a sequence made
    /// from it said "no object").
    fn read_edit_list_sources(&mut self) -> Result<()> {
        let ids: Vec<String> = self.edit_list_rows()?.iter().filter_map(|r| r.of().ok()).map(|of| of.id().to_string()).collect();
        if !ids.is_empty() {
            self.editing.ensure_named(&ids.join(" "), false)?;
        }
        Ok(())
    }

    /// GetEditList.
    fn edit_list_state(&self) -> Result<serde_json::Value> {
        use crate::edit_list as el;
        let rows = self.edit_list_rows()?;
        let (undo, redo) = self.edit_list_undo.get(&self.project_key()).map_or((None, None), |(past, future)| (past.last().map(|x| x.0.clone()), future.last().map(|x| x.0.clone())));
        // Who says each row's words, from the transcripts as they are now (renamed
        // speakers and all), each source's words read once.
        let find = self.find_transcript();
        let mut words_of: HashMap<el::Of, Option<(Vec<el::Row>, el::Transcripts)>> = HashMap::new();
        let mut json = Vec::new();
        for r in &rows {
            let mut v = serde_json::to_value(r)?;
            let speakers = match r.of() {
                Ok(of) => {
                    let got = words_of.entry(of).or_insert_with(|| self.editing.model().ok().and_then(|p| el::words(p, &find, of, None).ok()).map(|(_, rows, trs)| (rows, trs)));
                    got.as_ref().map(|(all, trs)| el::speakers_of(trs, &el::within(all, r.mark_in, r.mark_out))).unwrap_or_default()
                }
                Err(_) => Vec::new(),
            };
            v["speakers"] = serde_json::json!(speakers);
            json.push(v);
        }
        Ok(serde_json::json!({"rows": json, "undo": undo, "redo": redo}))
    }

    fn keep_edit_list(&mut self, rows: &[crate::edit_list::Entry]) -> Result<()> {
        let id = self.editing.model()?.id;
        self.editing.set_view_value(id, crate::edit_list::KEY, serde_json::to_value(rows)?)
    }

    /// An EditList change, kept as a step of the list's own undo; the rows added.
    fn change_edit_list(&mut self, el: v1::EditList) -> Result<Vec<String>> {
        use crate::edit_list::{self as el_, Entry};
        use v1::edit_list::Op;
        let key = self.project_key();
        let op = el.op.ok_or_else(|| anyhow!(tx!("EditList needs a change")))?;
        let before = self.edit_list_rows()?;
        let mut rows = before.clone();
        let mut added = Vec::new();
        let place = |at: i32, len: usize| if at < 0 { len } else { (at as usize).min(len) };
        let plural = |n: usize, what: &str| format!("{n} {what}{}", if n == 1 { "" } else { "s" });
        let label = match op {
            Op::Undo(_) | Op::Redo(_) => {
                let undo = matches!(op, Op::Undo(_));
                // The list kept first: the step moves over only once it is.
                let (past, future) = self.edit_list_undo.entry(key.clone()).or_default();
                let then = if undo { past.last() } else { future.last() }.map(|s| s.1.clone());
                let then = then.ok_or_else(|| anyhow!("{}", if undo { "no edit list change to undo" } else { "no edit list change to redo" }))?;
                let then: Vec<Entry> = serde_json::from_value(then)?;
                let was = serde_json::to_value(&before)?;
                self.keep_edit_list(&then)?;
                let (past, future) = self.edit_list_undo.entry(key).or_default();
                let (from, to) = if undo { (past, future) } else { (future, past) };
                if let Some((label, _)) = from.pop() {
                    to.push((label, was));
                }
                return Ok(added);
            }
            Op::Add(a) => {
                let row = self.edit_list_entry(&a)?;
                added.push(row.id.clone());
                rows.insert(place(a.at, rows.len()), row);
                "Add to edit list".to_string()
            }
            Op::Remove(r) => {
                ensure!(!r.ids.is_empty() && r.ids.iter().all(|id| rows.iter().any(|x| &x.id == id)), tx!("no such rows in the edit list: {ids:?}", ids = r.ids));
                rows.retain(|x| !r.ids.contains(&x.id));
                format!("Remove {}", plural(r.ids.len(), "event"))
            }
            Op::Move(m) => {
                ensure!(!m.ids.is_empty() && m.ids.iter().all(|id| rows.iter().any(|x| &x.id == id)), tx!("no such rows in the edit list: {ids:?}", ids = m.ids));
                let (_, mut rest): (Vec<Entry>, Vec<Entry>) = rows.clone().into_iter().partition(|x| m.ids.contains(&x.id));
                let moving: Vec<Entry> = m.ids.iter().filter_map(|id| rows.iter().find(|x| &x.id == id).cloned()).collect();
                let at = place(m.to, rest.len());
                rest.splice(at..at, moving);
                rows = rest;
                "Reorder the edit list".to_string()
            }
            Op::Insert(i) => {
                let new: Vec<Entry> = serde_json::from_str(&i.rows_json).context(tx!("rows_json: rows as GetEditList gives them"))?;
                ensure!(!new.is_empty(), tx!("no rows to put in"));
                let new: Vec<Entry> = new.into_iter().map(|x| Entry { id: el_::new_id(), ..x }).collect();
                added.extend(new.iter().map(|x| x.id.clone()));
                let at = place(i.at, rows.len());
                let n = new.len();
                rows.splice(at..at, new);
                format!("Paste {}", plural(n, "event"))
            }
            Op::CutWords(c) => {
                let k = rows.iter().position(|x| x.id == c.id).ok_or_else(|| anyhow!(tx!("no row {id} in the edit list", id = c.id)))?;
                let row = rows[k].clone();
                let pads = self.word_pads();
                let find = self.find_transcript();
                let (_, all, trs) = el_::words(self.editing.model()?, &find, row.of()?, None)?;
                let found = el_::within(&all, row.mark_in, row.mark_out);
                ensure!(!c.words.is_empty() && c.words.iter().all(|&n| n >= 0 && (n as usize) < found.len()), tx!("words {words:?}: the row has {count} words", words = c.words, count = found.len()));
                let cut: Vec<usize> = c.words.iter().map(|&n| n as usize).collect();
                ensure!(cut.iter().collect::<std::collections::BTreeSet<_>>().len() < found.len(), tx!("that is every word of it: remove the row"));
                let parts = el_::cut_words(&trs, &found, &row, &cut, pads)?;
                added.extend(parts.iter().skip(1).map(|x| x.id.clone()));
                rows.splice(k..=k, parts);
                format!("Cut {} from an event", plural(cut.len(), "word"))
            }
            Op::Tracks(t) => {
                let row = rows.iter_mut().find(|x| x.id == t.id).ok_or_else(|| anyhow!(tx!("no row {id} in the edit list", id = t.id)))?;
                row.tracks = (!t.tracks.is_empty()).then(|| t.tracks.clone());
                "Edit list tracks".to_string()
            }
            Op::Clear(_) => {
                rows.clear();
                "Clear the edit list".to_string()
            }
        };
        self.keep_edit_list(&rows)?;
        let (past, future) = self.edit_list_undo.entry(key).or_default();
        past.push((label, serde_json::to_value(&before)?));
        future.clear();
        Ok(added)
    }

    /// A row of the edit list, as EditListAdd asks.
    fn edit_list_entry(&mut self, a: &v1::EditListAdd) -> Result<crate::edit_list::Entry> {
        use crate::edit_list::{self as el, Of};
        let of = match (a.clip, a.sequence) {
            (0, 0) => bail!(tx!("a row is of a clip or a sequence")),
            (_, 0) => Of::Clip(a.clip),
            _ => Of::Sequence(a.sequence),
        };
        let rate = self.source_rate(of)?;
        let frame = timeline::time::frame_flicks(rate[0], rate[1]).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate[0], den = rate[1])))?;
        let pads = self.word_pads();
        let find = self.find_transcript();
        let (_, all, trs) = el::words(self.editing.model()?, &find, of, None)?;
        let (i, o, text) = match (a.first, a.last) {
            (Some(f), Some(l)) => {
                ensure!(f >= 0 && l >= f && (l as usize) < all.len(), tx!("words {f} to {l}: it has {count} words", count = all.len()));
                let (i, o) = el::bounds(&trs, &all, f as usize, l as usize, frame, pads);
                (i, o, el::text(&trs, &all, f as usize, l as usize))
            }
            (None, None) => {
                let (i, o) = match (a.mark_in, a.mark_out) {
                    (Some(i), Some(o)) => (i, o),
                    _ => {
                        let (i, o) = self.editing.marks(of.id())?;
                        (i.ok_or_else(|| anyhow!(tx!("no words chosen, and no mark in")))?, o.ok_or_else(|| anyhow!(tx!("no words chosen, and no mark out")))?)
                    }
                };
                ensure!(o > i, tx!("the out is before the in"));
                let found = el::within(&all, i, o);
                let text = if found.is_empty() { String::new() } else { el::text(&trs, &found, 0, found.len() - 1) };
                (i, o, text)
            }
            _ => bail!(tx!("give both first and last, or neither")),
        };
        Ok(el::Entry { id: el::new_id(), source: of.json(), mark_in: i, mark_out: o, rate, text, tracks: (!a.tracks.is_empty()).then(|| a.tracks.clone()) })
    }

    /// The edits of MakeSequenceFromEditList, inside its transaction: the sequence.
    fn sequence_from_edit_list(&mut self, name: &str, bin: u64) -> Result<u64> {
        use command::Kind as K;
        let rows = self.edit_list_rows()?;
        ensure!(!rows.is_empty(), tx!("the edit list is empty: add lines to it first"));
        let p = self.editing.model()?;
        let mut plan = Vec::new();
        for r in &rows {
            let tracks = match &r.tracks {
                Some(t) if !t.is_empty() => t.clone(),
                _ => crate::edit_list::source_tracks(p, r.of()?)?,
            };
            plan.push((r.clone(), tracks));
        }
        let number = |t: &str| t.get(1..).and_then(|n| n.parse::<u32>().ok()).unwrap_or(0);
        let mut names: Vec<String> = plan.iter().flat_map(|(_, t)| t.iter().cloned()).collect::<std::collections::BTreeSet<_>>().into_iter().collect();
        names.sort_by_key(|t| (!t.starts_with('V'), number(t)));
        let run = |c: &mut Self, k: K| c.command(v1::Command { kind: Some(k), ..Default::default() });
        let rate = rows[0].rate;
        let (seq, _) = run(self, K::AddSequence(v1::AddSequence { name: name.into(), rate_num: rate[0], rate_den: rate[1], format: None }))?;
        for t in &names {
            let kind = if t.starts_with('V') { v1::TrackKind::Video } else { v1::TrackKind::Audio };
            run(self, K::AddTrack(v1::AddTrack { sequence: seq, kind: kind as i32, name: t.clone(), number: number(t), close_gaps: false, ..Default::default() }))?;
        }
        let mut at = 0i64;
        for (r, tracks) in plan {
            let f = r.frame()?;
            let dur = (r.mark_out - r.mark_in) / f * f;
            if dur <= 0 || tracks.is_empty() {
                continue;
            }
            let mut edit = serde_json::json!({"kind": "overwrite", "sequence": seq, "tracks": tracks, "source_in": r.mark_in, "dur": dur, "at": at,
                                              "patch": {}, "precision": "coarse", "props": {}, "unpatched": "leave_out"});
            match r.of()? {
                crate::edit_list::Of::Clip(c) => edit["clip"] = c.into(),
                crate::edit_list::Of::Sequence(s) => {
                    edit["media"] = "".into();
                    edit["from_sequence"] = s.into();
                }
            }
            run(self, K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: None }))?;
            at += dur;
        }
        if bin != 0 {
            let contents = self.editing.model()?.object(bin)?.props.get("editbrain.contents").map(serde_json::to_value).transpose()?;
            let mut list: Vec<serde_json::Value> = contents.and_then(|v| v.as_array().cloned()).unwrap_or_default();
            list.push(seq.into());
            run(self, K::SetProperty(v1::SetProperty { target: bin, key: "editbrain.contents".into(), value_json: serde_json::Value::Array(list).to_string(), remove: false }))?;
        }
        Ok(seq)
    }

    /// Where media key `key`'s transcript is, and the key by its library's id.
    /// The transcript files of media `keys`, as (key as kept, file), each library's folder
    /// and id found once: transcript_path finds them for each key, which for a library on
    /// shared storage is a round trip or two a key. A feature project's 23,298
    /// files in one library on a NAS took the word index's look (every 5 minutes, on the
    /// engine's thread) 5 s, the interface stopped all that while. Keys not of a library,
    /// or of one not found, are left out, as transcript_path's errors were.
    fn transcript_paths<'a>(&self, keys: impl IntoIterator<Item = &'a String>) -> Vec<(String, PathBuf)> {
        let mut libs: HashMap<&str, Option<(PathBuf, String)>> = HashMap::new();
        let mut out = Vec::new();
        for key in keys {
            let Some((lib, id)) = key.rsplit_once('#') else { continue };
            let Ok(id) = id.parse::<i64>() else { continue };
            let found = libs.entry(lib).or_insert_with(|| {
                let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib).ok()? } else { PathBuf::from(lib) };
                let lib_id = crate::libraries::id_in(&dir).ok()?;
                Some((dir.join("transcripts"), lib_id))
            });
            if let Some((dir, lib_id)) = found {
                out.push((format!("{lib_id}#{id}"), dir.join(format!("{id}.json"))));
            }
        }
        out
    }

    fn transcript_path(&self, key: &str) -> Result<(PathBuf, String)> {
        let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("{key}: not a media key")))?;
        let id: i64 = id.parse().with_context(|| tx!("{key}: not a media key"))?;
        let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib)? } else { PathBuf::from(lib) };
        let lib_id = crate::libraries::id_in(&dir)?;
        Ok((dir.join("transcripts").join(format!("{id}.json")), format!("{lib_id}#{id}")))
    }

    /// Queue `media` (keys) to be transcribed; one with a transcript already only if
    /// `again`. The jobs, those skipped "done" as they are.
    /// Transcribe: media queued (with `speakers`, those transcribed already only to find
    /// who speaks), the jobs.
    fn transcribe(&mut self, media: &[String], again: bool, speakers: bool) -> Result<Vec<crate::transcribing::JobView>> {
        let (python, script) = self.transcribe_tools()?;
        let language = self.transcribe_language();
        let mut work = Vec::new();
        let mut kept = Vec::new();
        for key in media {
            let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("{key}: not a media key")))?;
            let id: i64 = id.parse().with_context(|| tx!("{key}: not a media key"))?;
            let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib)? } else { PathBuf::from(lib) };
            let cat = Catalog::open_existing(&dir)?;
            let file = cat.indexed(id).with_context(|| tx!("{key}: not in its library"))?.path;
            let out = dir.join("transcripts").join(format!("{id}.json"));
            let key = format!("{}#{id}", cat.id()?);
            let source_hash = cat.source_hash(id)?;
            // One there made from another file (moved in by hand) is as good as none.
            let mut speakers_only = false;
            if out.exists() && !again && crate::transcribing::belongs(&out, &source_hash) {
                if speakers {
                    speakers_only = true;
                } else {
                    let s = crate::transcribing::summary(&out, &source_hash);
                    kept.push(crate::transcribing::JobView {
                        key,
                        state: "done".into(),
                        note: "transcribed already".into(),
                        progress: 1.0,
                        words: s.map_or(0, |s| s.words),
                        speakers: s.map_or(0, |s| s.speakers),
                        ..Default::default()
                    });
                    continue;
                }
            }
            work.push(crate::transcribing::Work { key, source_hash, media: file, out, python: python.clone(), script: script.clone(), speakers_only, language: language.clone() });
        }
        let mut jobs = self.transcriber.add(work);
        jobs.extend(kept);
        Ok(jobs)
    }

    /// The modes of media locations that play by their own (SetLocationProxy), handed to
    /// every clip's choice.
    fn location_modes(&self) {
        let modes: Vec<(PathBuf, ProxyMode)> = self
            .settings
            .location_proxy
            .iter()
            .filter_map(|(name, m)| Some((self.settings.media_locations.at.get(name)?.clone(), ProxyChoice::parse_mode(m).ok()?)))
            .collect();
        self.media.choice.set_locations(modes);
    }

    /// The proxy kind made at ingest into library `dir`, by its media location's setting.
    fn ingest_proxy_for(&self, dir: &Path) -> Option<Spec> {
        self.settings
            .location_ingest_proxy
            .iter()
            .filter_map(|(name, k)| Some((self.settings.media_locations.at.get(name)?, k)))
            .filter(|(at, _)| platform::paths::starts_with(&dir, at))
            .max_by_key(|(at, _)| at.as_os_str().len())
            .and_then(|(_, k)| k.parse().ok())
    }

    /// The word index kept up to date: the open project's transcripts as it opens and every
    /// few minutes (only changed files are read), and each transcription as it finishes.
    fn follow_word_index(&mut self) {
        if self.word_index.is_none() {
            return;
        }
        self.word_index.as_ref().unwrap().set_moving(self.picture_moving());
        let open = self.editing.path().is_some();
        if open && self.words_looked.is_none_or(|t| t.elapsed() > WORDS_EVERY) {
            let first = self.words_looked.is_none();
            self.words_looked = Some(Instant::now());
            let keys = self.editing.media_keys();
            let docs = self.transcript_paths(&keys);
            // What each transcript says, for listing media, read as the project opens too.
            if first {
                let dirs: std::collections::BTreeSet<PathBuf> = docs.iter().filter_map(|(_, p)| p.parent().map(Path::to_path_buf)).collect();
                crate::transcribing::warm(dirs.into_iter().collect());
            }
            self.word_index.as_ref().unwrap().refresh(docs);
        }
        if !open {
            self.words_looked = None;
        }
        let done: Vec<String> = self.transcriber.jobs().into_iter().filter(|j| j.state == "done" && !self.words_transcribed.contains(&j.key)).map(|j| j.key).collect();
        if !done.is_empty() {
            let docs = self.transcript_paths(&done);
            self.words_transcribed.extend(done);
            // A take just transcribed is lined up without waiting for the index.
            let keys: Vec<String> = docs.iter().map(|(k, _)| k.clone()).collect();
            self.line_up_media_changed(&keys);
            self.word_index.as_ref().unwrap().refresh(docs);
        }
    }

    /// SearchWords: the index's runs, in the open project's clips that play them.
    fn search_words(&mut self, q: &v1::SearchWords) -> Result<serde_json::Value> {
        use crate::edit_list::{self as el, Of};
        // A transcription that has just ended is given to the index first, so it counts
        // as pending here and is never missed between its end and the loop's next turn.
        self.follow_word_index();
        let ix = self.word_index.as_ref().context(tx!("this machine has no word index (the engine log says why)"))?;
        let limit = if q.limit == 0 { 100 } else { q.limit as usize };
        let (indexed, pending) = ix.counts();
        // More than asked for: some may be in media no clip of this project plays, or
        // (asked for one speaker's) said by someone else.
        let speaker = q.speaker.trim();
        // In the open project's media alone: the index is this machine's, of every
        // project's transcripts.
        let mine = self.editing.media_keys();
        let found = ix.search_in(&q.text, limit * if speaker.is_empty() { 4 } else { 20 } + 1, Some(&mine))?;
        let keys: Vec<String> = found.iter().map(|h| h.key.clone()).collect::<std::collections::BTreeSet<_>>().into_iter().collect();
        let clips = self.editing.clips_with_media(&keys)?;
        let pads = self.word_pads();
        let mut hits = Vec::new();
        let mut more = false;
        let mut words_of: HashMap<u64, (Vec<el::Row>, el::Transcripts, [i64; 2])> = HashMap::new();
        'all: for h in &found {
            for (clip, name) in clips.get(&h.key).into_iter().flatten() {
                if hits.len() >= limit {
                    more = true;
                    break 'all;
                }
                if !words_of.contains_key(clip) {
                    let rate = self.source_rate(Of::Clip(*clip))?;
                    let find = self.find_transcript();
                    let (_, rows, trs) = el::words(self.editing.model()?, &find, Of::Clip(*clip), None)?;
                    words_of.insert(*clip, (rows, trs, rate));
                }
                let (rows, trs, rate) = &words_of[clip];
                let at = |i: usize| rows.iter().position(|r| r.media == h.key && r.index == i);
                let (Some(a), Some(b)) = (at(h.first), at(h.last)) else { continue };
                if !speaker.is_empty() && !el::all_said_by(trs, &rows[a..=b], speaker) {
                    continue;
                }
                // The words said: one taken out is left out of what's shown.
                let text = |r: std::ops::Range<usize>| {
                    rows[r].iter().map(|r| &trs[&r.media].words[r.index]).filter(|w| w.said).map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ")
                };
                let frame = timeline::time::frame_flicks(rate[0], rate[1]).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate[0], den = rate[1])))?;
                let (i, o) = el::bounds(trs, rows, a, b, frame, pads);
                hits.push(serde_json::json!({
                    "clip": clip, "name": name, "media": h.key, "first": a, "last": b,
                    "text": text(a..b + 1), "before": text(a.saturating_sub(6)..a), "after": text(b + 1..(b + 7).min(rows.len())),
                    "in": i, "out": o, "rate": rate,
                    "speaker": el::speakers_of(trs, &rows[a..=b]).into_iter().next().unwrap_or_default(),
                }));
            }
        }
        Ok(serde_json::json!({"hits": hits, "more": more, "indexed": indexed, "pending": pending}))
    }

    /// Read speeds measured: kept, and auto's budget decided again with them.
    fn follow_read_speeds(&mut self) {
        let got = self.read_speeds.take();
        if got.is_empty() {
            return;
        }
        for (loc, r) in got {
            match r {
                Ok(mb_s) => {
                    self.settings.location_read_mb_s.insert(loc, mb_s.round().max(1.0));
                }
                Err(e) => eprintln!("measuring media location {loc}: {e}"),
            }
        }
        if let Err(e) = self.settings.save() {
            eprintln!("saving read speeds: {e:#}");
        }
        self.budget.key = None;
    }

    /// What rendering `sequence` between `from` and `to` (flicks; both 0 the whole)
    /// reads from each media location, and how long at its speed.
    fn render_reads(&mut self, q: &v1::GetRenderReads) -> Result<v1::RenderReads> {
        let spans = self.editing.picture_spans(q.sequence, q.from, q.to)?;
        let mut by: std::collections::BTreeMap<String, f64> = Default::default();
        for (key, flicks) in &spans {
            let Ok(c) = self.media.clip(key) else { continue };
            let frames = *flicks as f64 / timeline::time::FLICKS_PER_SECOND as f64 * c.rate.num as f64 / c.rate.den as f64;
            let loc = crate::read_speed::location_of(&self.settings.media_locations.at, &c.path).unwrap_or("").to_owned();
            *by.entry(loc).or_default() += frames * c.file_bytes_per_frame();
        }
        let mut reads: Vec<v1::LocationRead> = by
            .into_iter()
            .map(|(location, bytes)| {
                let mb_s = self.settings.location_read_mb_s.get(&location).copied().unwrap_or(0.0);
                let seconds = if mb_s > 0.0 { bytes / 1e6 / mb_s } else { 0.0 };
                v1::LocationRead { location, bytes: bytes as u64, mb_s, seconds }
            })
            .collect();
        reads.sort_by(|a, b| b.seconds.total_cmp(&a.seconds));
        let seconds = self.editing.span_seconds(q.sequence, q.from, q.to)?;
        Ok(v1::RenderReads { reads, seconds })
    }

    /// Ingest jobs whose location makes proxies of them: each queued as it is done.
    fn follow_proxy_ingested(&mut self) {
        if self.proxy_ingested.is_empty() {
            return;
        }
        let jobs = self.ingester.jobs();
        let mut ready = Vec::new();
        self.proxy_ingested.retain(|(lib, job, spec)| match jobs.iter().find(|j| &j.library == lib && j.job == *job) {
            Some(j) if j.state == "done" && j.media > 0 => {
                ready.push(Job { library: j.library.clone(), media: j.media, specs: vec![*spec] });
                false
            }
            Some(j) => j.state == "queued" || j.state == "running",
            None => false,
        });
        // A still has no proxies: its one frame is quick to read.
        let keys: Vec<String> = ready.iter().map(|j| crate::libraries::key_at(&j.library, j.media)).collect();
        let found = self.media.summaries(&keys.iter().map(String::as_str).collect::<Vec<_>>());
        ready.retain(|j| !found.get(&crate::libraries::key_at(&j.library, j.media)).and_then(|r| r.as_ref().ok()).is_some_and(|(s, _)| s.still));
        if !ready.is_empty() {
            self.maker.add(ready);
        }
    }

    /// The libraries the open project uses: those its media is in, and its own.
    /// The keys of every file with sound in the open project's libraries.
    /// The open project's files, as GetProjectMedia lists them (every file of its own
    /// library, and the files it uses of others), those `want` says yes to; by id key.
    fn project_media_where(&self, want: impl Fn(&ingest::catalog::Summary) -> bool) -> Result<Vec<String>> {
        let own = self.own_library();
        let used = self.editing.media_keys();
        let mut keys = Vec::new();
        for lib in self.project_libraries() {
            let dir = if crate::libraries::is_id(&lib) { crate::libraries::dir(&lib)? } else { PathBuf::from(&lib) };
            let Ok(cat) = Catalog::open(&dir) else { continue };  // a library not there now: its files wait
            let id = cat.id()?;
            let whole = own.as_deref() == Some(id.as_str());
            let ids: Vec<i64> = cat.media_ids()?.into_iter().filter(|m| whole || used.contains(&format!("{lib}#{m}")) || used.contains(&format!("{id}#{m}"))).collect();
            for (m, s) in cat.summaries(&ids)? {
                if s.is_ok_and(|(s, _)| want(&s)) {
                    keys.push(format!("{id}#{m}"));
                }
            }
        }
        keys.sort();
        keys.dedup();
        Ok(keys)
    }

    /// The open project's files with sound and no transcript, as GetProjectMedia counts
    /// them: each library listed once with its kept transcript summaries, never each file's
    /// transcript read (18,841 of them on a NAS took minutes, the interface waiting).
    fn project_not_transcribed(&self) -> Result<Vec<String>> {
        let own = self.own_library();
        let used = self.editing.media_keys();
        let mut keys = Vec::new();
        for lib in self.project_libraries() {
            let Ok(listed) = list_media(&v1::ListMedia { library: lib.clone(), ids: vec![], as_kept: true }) else { continue };  // not there now
            for m in listed.media {
                let (id, n) = m.key.rsplit_once('#').unwrap_or((m.key.as_str(), ""));
                let whole = own.as_deref() == Some(id);
                if m.audio_tracks > 0 && !m.transcribed && (whole || used.contains(&m.key) || used.contains(&format!("{lib}#{n}"))) {
                    keys.push(m.key.clone());
                }
            }
        }
        keys.sort();
        keys.dedup();
        Ok(keys)
    }

    fn project_libraries(&self) -> Vec<String> {
        let mut libs: std::collections::BTreeSet<String> = self.editing.media_keys().iter().filter_map(|k| k.rsplit_once('#').map(|(l, _)| l.to_string())).collect();
        libs.extend(self.own_library());
        libs.into_iter().collect()
    }

    /// How many files are read for faces at once, as the preference says.
    fn follow_faces_workers(&self) {
        let n = self.preferences.get(crate::faces::WORKERS).get(crate::faces::WORKERS).and_then(|v| serde_json::from_str::<f64>(v).ok()).filter(|n| *n >= 1.0);
        self.faces.set_workers(n.map_or_else(crate::faces::default_workers, |n| n as usize));
    }

    /// Finding faces, each turn of the loop: the finder told whether the picture moves;
    /// each ingest asked for faces queued as it is done; the project's people handed to
    /// the people thread when it asks, and kept when it hands them back unchanged
    /// meanwhile; a project just opened gone through for faces found while it was closed;
    /// what is still to read kept for the next start, and taken up at this one.
    fn follow_faces(&mut self, moving: bool) {
        self.faces.set_moving(moving);
        if !self.faces_ingested.is_empty() {
            let jobs = self.ingester.jobs();
            let mut ready = Vec::new();
            self.faces_ingested.retain(|(lib, job)| match jobs.iter().find(|j| &j.library == lib && j.job == *job) {
                Some(j) if j.state == "done" && j.media > 0 => {
                    ready.push(crate::libraries::key_at(&j.library, j.media));
                    false
                }
                Some(j) => j.state == "queued" || j.state == "running",
                None => false,
            });
            if !ready.is_empty() {
                self.follow_faces_workers();
                self.faces.add(&ready, &[], false);
            }
        }
        if self.faces.asks() {
            let people = self.editing.view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY).unwrap_or_else(crate::faces::no_people);
            self.faces.give(crate::faces::Snapshot { project: self.editing.path().map(Path::to_path_buf), hash: crate::faces::hash_of(&people), people });
        }
        if let Some(out) = self.faces.outcome() {
            let now = self.editing.view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY).unwrap_or_else(crate::faces::no_people);
            let same = self.editing.path() == Some(out.project.as_path()) && crate::faces::hash_of(&now) == out.hash;
            let kept = same
                && match self.editing.set_view_value(crate::faces::PEOPLE_TARGET, crate::faces::PEOPLE_KEY, out.people) {
                    Ok(()) => true,
                    Err(e) => {
                        eprintln!("keeping the project's people: {e:#}");
                        false
                    }
                };
            self.faces.verdict(kept);
        }
        for line in self.faces.take_said() {
            eprintln!("{line}");
        }
        let open = self.editing.path().map(Path::to_path_buf);
        if open != self.faces_project {
            self.faces_project = open.clone();
            if open.is_some() {
                self.faces.opened(self.project_libraries());
            }
        }
        if !crate::faces::carries_on() {
            return;
        }
        if !self.faces_resumed {
            self.faces_resumed = true;
            let left: Vec<String> = self.preferences.get(crate::faces::WAITING).get(crate::faces::WAITING).and_then(|v| serde_json::from_str(v).ok()).unwrap_or_default();
            if !left.is_empty() && crate::faces::worker_command().is_ok() {
                eprintln!("carrying on finding faces: {} file{} left from before", left.len(), if left.len() == 1 { "" } else { "s" });
                self.follow_faces_workers();
                self.faces.add(&left, &[], false);
            }
        }
        if let Some(left) = self.faces.take_waiting() {
            let kept = if left.is_empty() { self.preferences.set(crate::faces::WAITING, "", true) } else { self.preferences.set(crate::faces::WAITING, &serde_json::json!(left).to_string(), false) };
            if let Err(e) = kept {
                eprintln!("keeping the files still to read for faces: {e:#}");
            }
        }
    }

    /// Ingest jobs asked to be transcribed once in: each queued as it is done.
    fn follow_transcribe_ingested(&mut self) {
        if self.transcribe_ingested.is_empty() {
            return;
        }
        let jobs = self.ingester.jobs();
        let mut ready = Vec::new();
        self.transcribe_ingested.retain(|(lib, job)| match jobs.iter().find(|j| &j.library == lib && j.job == *job) {
            // Cut at once: its sound is in, while its copy is made.
            Some(j) if (j.state == "done" || j.served) && j.media > 0 => {
                ready.push(crate::libraries::key_at(&j.library, j.media));
                false
            }
            Some(j) => j.state == "queued" || j.state == "running",
            None => false,
        });
        // Only what has sound to hear (never a still).
        let found = self.media.summaries(&ready.iter().map(String::as_str).collect::<Vec<_>>());
        ready.retain(|k| !found.get(k).and_then(|r| r.as_ref().ok()).is_some_and(|(s, _)| s.audio_tracks == 0));
        if !ready.is_empty()
            && let Err(e) = self.transcribe(&ready, false, false)
        {
            eprintln!("transcribing what was ingested: {e:#}");
        }
    }

    /// Ingest jobs into the open project's library that found their part's drive full:
    /// each put into the next part with room (made if need be), as ingest would have
    /// put it, and followed there by what waits on it. One with nowhere to go stays full.
    fn follow_full(&mut self) {
        if !self.ingester.any_in(&["full"]) {
            return;
        }
        let full: Vec<_> = self.ingester.jobs().into_iter().filter(|j| j.state == "full").collect();
        let Some(mine) = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)) else { return };
        for j in full {
            if crate::libraries::library_of(&j.library).ok().as_deref() != Some(mine.as_str()) {
                continue;
            }
            let moved = (|| -> Result<(String, i64)> {
                let dir = self.project_library("", j.need)?;
                let (path, uid) = (self.editing.path().map(Path::to_path_buf), self.editing.uid());
                let jobs = self.ingester.add(&dir, std::slice::from_ref(&j.source), false, &[], false)?;
                if let (Some(path), Some(uid)) = (path, uid) {
                    let cat = Catalog::open(&dir)?;
                    cat.put_info(OWN_OF, &uid)?;
                    cat.keep_info("project_id", &uid)?;
                    cat.keep_info("project_name", &path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default())?;
                }
                let n = jobs.first().ok_or_else(|| anyhow!(tx!("nothing queued")))?;
                Ok((n.library.clone(), n.job))
            })();
            match moved {
                Ok(to) => {
                    for t in self.transcribe_ingested.iter_mut().chain(self.faces_ingested.iter_mut()).filter(|t| t.0 == j.library && t.1 == j.job) {
                        *t = to.clone();
                    }
                    self.ingester.moved(&j.library, j.job, to);
                }
                // Nowhere with room: it stays full, saying why.
                Err(e) => self.ingester.note(&j.library, j.job, &format!("{}; {e}", j.note)),
            }
        }
    }

    /// Each library due its ABOUT files whose ingest is done: every part's written.
    ///
    /// Naming the projects that use a library lists every project found, which reads
    /// their files (seconds, on a shared drive). So it is done on a thread of its own, one
    /// at a time, and only once ingest has had nothing to do for a few seconds: files
    /// sent a batch at a time (an Avid conversion's, a hundred at once) leave the queue
    /// empty between batches, and writing after each held the engine as long as the
    /// batch took.
    fn follow_about(&mut self) {
        use std::sync::atomic::Ordering;
        if self.about_due.is_empty() {
            return;
        }
        if self.ingester.any_in(&["queued", "running", "full"]) {
            self.about_quiet = None;
            return;
        }
        if self.about_quiet.get_or_insert_with(Instant::now).elapsed() < ABOUT_QUIET || self.about_writing.swap(true, Ordering::SeqCst) {
            return;
        }
        self.about_quiet = None;
        let libraries = std::mem::take(&mut self.about_due);
        let ask = self.projects_ask();
        let own = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned));
        let writing = self.about_writing.clone();
        let work = move || {
            for library in &libraries {
                let parts = crate::libraries::parts_of(library);
                if let Err(e) = write_about(&ask, own.as_deref(), library, &parts) {
                    eprintln!("writing {} of library {library}: {e:#}", crate::about::FILE);
                }
            }
            writing.store(false, Ordering::SeqCst);
        };
        if let Err(e) = std::thread::Builder::new().name("about".into()).spawn(work) {
            eprintln!("writing libraries' {}: {e}", crate::about::FILE);
            self.about_writing.store(false, Ordering::SeqCst);
        }
    }

    /// Media replaced by ingesting again: what was opened of it is let go, and what
    /// either monitor plays made again from the new file, where it was.
    fn follow_replaced(&mut self) {
        let replaced = self.ingester.take_replaced();
        if replaced.is_empty() {
            return;
        }
        let keys: Vec<String> = replaced.iter().map(|(lib, m)| crate::libraries::key_at(lib, *m)).collect();
        for k in &keys {
            self.media.forget(k);
            self.thumbs.forget(k);
        }
        self.wave_lanes.clear(); // laid out from the files as they were
        // Clients told: the pictures and waveforms they keep of it are of the old file.
        self.stream.media(v1::MediaReplaced { media: keys.clone() });
        if let Err(e) = self.replay_media(&keys) {
            eprintln!("playing media ingested again: {e:#}");
        }
        let other = self.other();
        if let Err(e) = self.on_monitor(other, |c| c.replay_media(&keys)) {
            eprintln!("playing media ingested again: {e:#}");
        }
    }

    /// Sound files opened aside taken in (MediaCache::warm_audio), and the sequences
    /// playing made again with them: twice a second while they come, and when the last
    /// has. A sequence opened over shared storage shows at once and its sound fills in.
    fn follow_sound_files(&mut self) {
        let (came, left) = self.media.take_opened();
        self.sound_came += came;
        if self.sound_came == 0 || (left > 0 && self.sound_made.is_some_and(|t| t.elapsed() < Duration::from_millis(500))) {
            return;
        }
        self.sound_came = 0;
        self.sound_made = Some(Instant::now());
        let other = self.other();
        let again = |c: &mut Controller| if c.session.as_ref().is_some_and(|s| s.sequence.is_some()) { c.follow_timeline() } else { Ok(()) };
        for r in [again(self), self.on_monitor(other, again)] {
            if let Err(e) = r {
                eprintln!("sound files opened, playing again: {e:#}");
            }
        }
    }

    /// Play again what this monitor plays, if it uses any of `keys`: a sequence swapped
    /// in where it is, a clip opened again at its frame.
    fn replay_media(&mut self, keys: &[String]) -> Result<()> {
        let Some(s) = &self.session else { return Ok(()) };
        if s.sequence.is_some() {
            return self.follow_timeline();
        }
        let Some(clip) = s.clip else { return Ok(()) };
        let tracks = self.editing.model()?.clip_tracks(clip)?;
        if !tracks.iter().any(|t| keys.contains(&t.media)) {
            return Ok(());
        }
        self.replay_clip(clip)
    }

    /// Finished renders asked into a bin (Render.bin): each file is ingested into the
    /// project's own library, then its clip put in the bin, as one undo step. What stops
    /// one is said in its job's note.
    fn follow_into_bins(&mut self) {
        if self.into_bins.is_empty() {
            return;
        }
        let (renders, ingests) = (self.renderer.jobs(), self.ingester.jobs());
        let waiting: Vec<u64> = self.into_bins.iter().filter_map(|b| b.bin_id).collect();
        self.overflow_bins.retain(|bin, _| waiting.contains(bin));
        for mut b in std::mem::take(&mut self.into_bins) {
            match self.bin_step(&mut b, &renders, &ingests) {
                Ok(true) => self.into_bins.push(b),
                Ok(false) => {
                    // A dialogue job whose file didn't go in hears of it from its ingest.
                    // A file cut at once: its bin said on while its copy is made; one that
                    // failed, until it is forgotten.
                    if let (Some((library, job)), Some(bin)) = (&b.ingest, b.bin_id)
                        && b.project == self.editing.uid()
                        && ingests.iter().any(|j| &j.library == library && j.job == *job && shown_after(j))
                    {
                        self.shown_bins.insert((library.clone(), *job), bin);
                    }
                }
                Err(e) => {
                    let said = format!("not put in {}: {e:#}", if b.bin.is_empty() { "its bin" } else { &b.bin });
                    if let Some(token) = b.made {
                        self.dialogue.brought.insert(token, Err(format!("{e:#}")));
                    }
                    match (b.render, &b.ingest) {
                        (Some(job), _) => self.renderer.add_note(job, &said),
                        (None, Some((library, job))) => self.ingester.add_note(library, *job, &said),
                        (None, None) => eprintln!("{said}"),
                    }
                }
            }
        }
    }

    /// One step of putting a render or an ingested file in its bin: whether there is
    /// more to do.
    fn bin_step(&mut self, b: &mut IntoBin, renders: &[crate::output::JobView], ingests: &[crate::ingesting::JobView]) -> Result<bool> {
        use command::Kind as K;
        let render = match b.render {
            Some(job) => {
                let Some(r) = renders.iter().find(|r| r.id == job) else { return Ok(false) };
                match r.state {
                    "done" => {}
                    "failed" | "cancelled" => return Ok(false),
                    _ => return Ok(true),
                }
                Some(r)
            }
            None => None,
        };
        ensure!(self.editing.uid() == b.project, tx!("another project is open"));
        let Some((library, job)) = b.ingest.clone() else {
            let Some(r) = render else { return Ok(false) };
            // Again: a file of this name left in the library by an earlier render, since
            // gone from the disk, is this render now.
            let ingest = v1::Ingest { library: String::new(), paths: vec![r.path.display().to_string()], location: String::new(), again: true, transcribe: Some(false), faces: Some(false), bin: String::new(), clip_props_json: String::new(), copy: b.sub.is_some(), ..Default::default() };
            let (_, json) = self.command(v1::Command { id: 0, transaction: 0, kind: Some(K::Ingest(ingest)) })?;
            let jobs: serde_json::Value = serde_json::from_str(&json)?;
            b.ingest = Some((jobs[0]["library"].as_str().unwrap_or_default().to_owned(), jobs[0]["job"].as_i64().unwrap_or(0)));
            return Ok(true);
        };
        let i = ingests.iter().find(|i| i.library == library && i.job == job).ok_or_else(|| anyhow!(tx!("its ingest was cleared")))?;
        if let Some(to) = &i.moved_to {
            b.ingest = Some(to.clone());
            return Ok(true);
        }
        match i.state.as_str() {
            // Cut at once: in now, while its copy is made.
            _ if i.served && i.media > 0 => {}
            "queued" | "running" | "full" => return Ok(true),
            "done" if i.media > 0 => {}
            // A file ingested as it is that didn't go in says so itself.
            _ if render.is_none() => return Ok(false),
            s => bail!(if i.note.is_empty() { tx!("its ingest {s}") } else { tx!("its ingest {s}: {note}", note = i.note) }),
        }
        // The user's own transaction or preview is theirs alone: this waits for it.
        if self.editing.in_transaction() || self.editing.in_preview() {
            return Ok(true);
        }
        let file = render.map(|r| r.path.clone()).unwrap_or_else(|| PathBuf::from(&i.source));
        let name = b.name.clone().unwrap_or_else(|| file.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default());
        let key = crate::libraries::key_at(&library, i.media);
        let run = |s: &mut Self, kind| s.command(v1::Command { id: 0, transaction: 0, kind: Some(kind) }).map(|r| r.0);
        // A bin given by its id is named for what is said of it.
        let bin_name = match b.bin_id {
            Some(id) => self.editing.model()?.object(id).ok().and_then(|o| match o.props.get("editbrain.name") {
                Some(timeline::Value::Text(t)) => Some(t.clone()),
                _ => None,
            }).unwrap_or_else(|| "its bin".into()),
            None => b.bin.clone(),
        };
        // A bin someone else holds: the clip goes into a new bin of this engine's own, the
        // same one for the rest of that ingest.
        let mut said_first = String::new();
        let (bin_id, bin_name) = match b.bin_id.and_then(|id| self.lock.holds.iter().find(|h| h.id == id && !h.ours).cloned().map(|h| (id, h))) {
            Some((id, h)) => {
                let kept = self.overflow_bins.get(&id).copied().filter(|o| self.editing.model().is_ok_and(|m| m.object(*o).is_ok_and(|x| x.kind == "editbrain.bin")));
                let over = match kept {
                    Some(o) => o,
                    None => {
                        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
                        let clock = platform::time::local(now).map(|t| format!("{:02}:{:02}", t.hour, t.minute)).unwrap_or_default();
                        let props = serde_json::json!({"editbrain.name": format!("{bin_name} ingest {clock}"), "editbrain.contents": []}).to_string();
                        let o = run(self, K::AddObject(v1::AddObject { kind: "editbrain.bin".into(), props_json: props, label: text::tr(tx_later!("new bin")) }))?;
                        let _ = run(self, K::Hold(v1::Hold { id: o, take_over: false }));
                        self.overflow_bins.insert(id, o);
                        o
                    }
                };
                let name = match self.editing.model()?.object(over)?.props.get("editbrain.name") {
                    Some(timeline::Value::Text(t)) => t.clone(),
                    _ => "a new bin".into(),
                };
                said_first = format!("{bin_name} is open by {} on {}: ", h.user, h.machine);
                (Some(over), format!("{name}, a new bin of yours"))
            }
            None => (b.bin_id, bin_name),
        };
        let label = match &b.sub {
            _ if b.shot.is_some() => format!("shot result {name}"),
            Some(_) => format!("sub-master {name}"),
            None => format!("{} into {}", if render.is_some() { "render" } else { "ingest" }, bin_name),
        };
        let called = name.clone();
        run(self, K::Begin(v1::BeginTransaction { label, preview: false }))?;
        let made = (|| -> Result<u64> {
            let props = serde_json::Value::Object(b.props.clone()).to_string();
            let clip = run(self, K::AddClip(v1::AddClip { name, media: vec![key], props_json: props, label: String::new() }))?;
            let objects: Vec<serde_json::Value> = serde_json::from_str(&self.editing.objects(&["editbrain.bin".into()], &[])?.json)?;
            let found = match bin_id {
                Some(id) => Some(objects.iter().find(|o| o["id"].as_u64() == Some(id)).ok_or_else(|| anyhow!(tx!("its bin is gone")))?),
                None => objects
                    .iter()
                    .filter(|o| o["props"]["editbrain.name"].as_str() == Some(&b.bin))
                    .min_by_key(|o| (o["props"].get("editbrain.parent").is_some_and(|p| !p.is_null()), o["id"].as_u64())),
            };
            let (bin, mut contents) = match found {
                // The bin's contents read from the bin itself, by its id (read first if it isn't):
                // a listing by kind can answer for a bin not read yet with a list that isn't
                // current, and writing that back with the new clip dropped what it lacked (a
                // generated shot vanished from Generated when the next one came in).
                Some(o) => {
                    let id = o["id"].as_u64().unwrap_or(0);
                    let fresh: Vec<serde_json::Value> = serde_json::from_str(&self.editing.objects(&[], &[id])?.json)?;
                    let list = fresh.first().unwrap_or(o)["props"]["editbrain.contents"].as_array().cloned().unwrap_or_default();
                    (id, list)
                }
                None => {
                    let props = serde_json::json!({"editbrain.name": b.bin}).to_string();
                    (run(self, K::AddObject(v1::AddObject { kind: "editbrain.bin".into(), props_json: props, label: String::new() }))?, Vec::new())
                }
            };
            contents.push(clip.into());
            let set = v1::SetProperty { target: bin, key: "editbrain.contents".into(), value_json: serde_json::Value::Array(contents).to_string(), remove: false };
            run(self, K::SetProperty(set))?;
            if let Some(sm) = b.sub.as_ref().filter(|sm| sm.in_cut || sm.again != 0) {
                self.place_sub_master(sm, clip, &called)?;
            }
            if let Some(job) = &b.shot {
                self.place_shot(job, clip, bin)?;
            }
            Ok(clip)
        })();
        match made {
            Ok(clip) => {
                run(self, K::Commit(v1::CommitTransaction {}))?;
                if let Some(token) = b.made {
                    self.dialogue.brought.insert(token, Ok(clip));
                }
                // A sub-master's file was copied into the library: the one made here goes.
                if b.sub.is_some() {
                    let _ = std::fs::remove_file(&file);
                }
                let said = format!("{said_first}in {bin_name}");
                match b.render {
                    Some(job) => self.renderer.add_note(job, &said),
                    None => self.ingester.add_note(&library, job, &said),
                }
                Ok(false)
            }
            Err(e) => {
                let _ = run(self, K::Abort(v1::AbortTransaction::default()));
                Err(e)
            }
        }
    }

    /// A monitor's guides, as kept on this machine.
    fn guides(&self, role: v1::MonitorRole) -> Guides {
        let v: serde_json::Value = self.settings.guides.get(role_name(role)).and_then(|j| serde_json::from_str(j).ok()).unwrap_or_default();
        let text = |k: &str| v[k].as_str().unwrap_or("").to_string();
        Guides { safe: Safe::parse(&text("safe")).unwrap_or_default(), centre: v["centre"].as_bool().unwrap_or(false), aspect: text("aspect"), mask: Mask::parse(&text("mask")).unwrap_or_default() }
    }

    fn set_guides(&mut self, g: &v1::SetMonitorGuides) -> Result<()> {
        let role = self.role(g.monitor);
        let safe = Safe::parse(&g.safe).ok_or_else(|| anyhow!(tx!("safe is \"\", \"93/90\" or \"90/80\", not {safe:?}", safe = g.safe)))?;
        let mask = Mask::parse(&g.mask).ok_or_else(|| anyhow!(tx!("mask is \"\", \"dim\" or \"solid\", not {mask:?}", mask = g.mask)))?;
        ensure!(g.aspect.is_empty() || ASPECTS.iter().any(|(n, _)| *n == g.aspect), tx!("aspect is one of {aspects}, or none", aspects = ASPECTS.map(|(n, _)| n).join(", ")));
        let guides = Guides { safe, centre: g.centre, aspect: g.aspect.clone(), mask };
        let name = role_name(role).to_string();
        if guides.is_empty() {
            self.settings.guides.remove(&name);
        } else {
            self.settings.guides.insert(name, guides_json(&guides).to_string());
        }
        if let Err(e) = self.settings.save() {
            eprintln!("engine settings: {e}");
        }
        self.send_overlay(role);
        Ok(())
    }

    /// WAVE_ZOOM's value, 1 when unset.
    fn wave_zoom(&self) -> f32 {
        self.preferences.get(WAVE_ZOOM).get(WAVE_ZOOM).and_then(|v| v.parse::<f32>().ok()).filter(|z| (1.0..=16.0).contains(z)).unwrap_or(1.0)
    }

    /// A monitor's waveform, as kept on this machine.
    fn wave_setting(&self, role: v1::MonitorRole) -> WaveSetting {
        let v: serde_json::Value = self.settings.waveforms.get(role_name(role)).and_then(|j| serde_json::from_str(j).ok()).unwrap_or_default();
        let d = WaveSetting::default();
        WaveSetting { on: v["on"].as_bool().unwrap_or(d.on), seconds: v["seconds"].as_f64().unwrap_or(d.seconds), height: v["height"].as_f64().unwrap_or(d.height) }
    }

    fn set_waveform(&mut self, w: &v1::SetMonitorWaveform) -> Result<()> {
        let role = self.role(w.monitor);
        ensure!(w.seconds == 0.0 || (0.5..=600.0).contains(&w.seconds), tx!("seconds is 0.5 to 600 (0 keeps it), not {seconds}", seconds = w.seconds));
        ensure!(w.height == 0.0 || (0.1..=0.6).contains(&w.height), tx!("height is 0.1 to 0.6 (0 keeps it), not {height}", height = w.height));
        let was = self.wave_setting(role);
        let now = WaveSetting { on: w.on, seconds: if w.seconds == 0.0 { was.seconds } else { w.seconds }, height: if w.height == 0.0 { was.height } else { w.height } };
        let name = role_name(role).to_string();
        if now == WaveSetting::default() {
            self.settings.waveforms.remove(&name);
        } else {
            self.settings.waveforms.insert(name, now.json().to_string());
        }
        if let Err(e) = self.settings.save() {
            eprintln!("engine settings: {e}");
        }
        self.follow_waves(role);
        Ok(())
    }

    /// Monitor `role`'s waveform to its render thread, if what it has no longer serves:
    /// another clip or setting, its playhead near the edge of the frames sent (each time
    /// 2 widths either side of it), or peaks that were being made a while ago. Off, or
    /// with no clip, it is taken away.
    fn follow_waves(&mut self, role: v1::MonitorRole) {
        let setting = self.wave_setting(role);
        let s = if role == self.active { self.session.as_ref() } else { self.parked.session.as_ref() };
        let shown = s.and_then(|s| Some((s.clip?, s.rate, s.transport.frame(), s.transport.end()?)));
        let sent = &self.waves_sent[role_index(role)];
        let Some((clip, rate, frame, end)) = shown.filter(|_| setting.on) else {
            if sent.is_some() {
                self.waves_sent[role_index(role)] = None;
                let to = if role == self.active { &self.render } else { &self.parked.render };
                let _ = to.send(RenderMsg::Waves(None));
            }
            return;
        };
        // A multicam's is its sound's clip's, at that clip's time.
        let flicks = timeline::time::frame_flicks(rate.num, rate.den).unwrap_or(1).max(1);
        let of = match self.editing.model() {
            Ok(p) if p.is_multicam(clip) => sound_angle_clip(p, clip, frame * flicks).unwrap_or((clip, 0)),
            _ => (clip, 0),
        };
        let scale = (self.editing.model().map(|p| playback::clip_gain(p, of.0)).unwrap_or(1.0), self.wave_zoom());
        let span = setting.seconds * rate.num as f64 / rate.den as f64;
        // What was sent still serves while the playhead is a width inside it at each end
        // (or that end is the clip's): past it by any distance, it is made again (a fast
        // shuttle or a jump leaves the frames sent behind altogether).
        let inside = |w: &WavesSent| (w.first == 0.0 || frame as f64 >= w.first + span) && (w.last == end as f64 || frame as f64 <= w.last - span);
        if let Some(w) = sent
            && w.clip == clip
            && w.of == of
            && w.setting == setting
            && w.scale == scale
            && w.end == end
            && inside(w)
            && w.pending.is_none_or(|t| t.elapsed() < WAVES_PENDING_EVERY)
        {
            return;
        }
        let per = span / Waves::COLUMNS;
        let first = ((frame as f64 - 2.5 * span).max(0.0) / per).floor() * per;
        let last = (frame as f64 + 2.5 * span).min(end as f64);
        let columns = ((last - first) / per).ceil().max(0.0) as usize;
        let shift = of.1 as f64 / flicks as f64; // frames from the group's time to its sound's clip's
        let (waves, pending) = match self.clip_waves(of.0, rate, first + shift, per, columns) {
            Ok((lanes, pending)) => {
                let lanes = lanes.into_iter().map(|(a, b)| (a.into_iter().map(|v| v * scale.1).collect(), b.into_iter().map(|v| v * scale.1).collect())).collect();
                (Waves { lanes, first, per, end, span, height: setting.height as f32 }, pending)
            }
            Err(e) => {
                eprintln!("waveform for clip {clip}: {e:#}");
                (Waves::default(), false)
            }
        };
        let last = waves.last().min(end as f64);
        self.waves_sent[role_index(role)] = Some(WavesSent { clip, of, setting, scale, first, last, end, pending: pending.then(Instant::now) });
        let to = if role == self.active { &self.render } else { &self.parked.render };
        let _ = to.send(RenderMsg::Waves(Some(waves)));
    }

    /// Clip `clip`'s sound tracks, each as `columns` columns of `per` frames (at `rate`)
    /// from frame `first`, and whether some peaks are still being made.
    fn clip_waves(&mut self, clip: u64, rate: Rate, first: f64, per: f64, columns: usize) -> Result<(Vec<(Vec<f32>, Vec<f32>)>, bool)> {
        use timeline::time::FLICKS_PER_SAMPLE;
        let flicks = timeline::time::frame_flicks(rate.num, rate.den).ok_or_else(|| anyhow!(tx!("no frame length at {num}/{den}", num = rate.num, den = rate.den)))? as f64;
        let samples = |f: f64| f * flicks / FLICKS_PER_SAMPLE as f64;
        let names: Vec<String> = self.editing.model()?.clip_tracks(clip)?.into_iter().map(|t| t.name).filter(|n| n.starts_with('A')).collect();
        let gain = crate::playback::clip_gain(self.editing.model()?, clip);
        let mut lanes = Vec::new();
        let mut pending = false;
        for name in names {
            let src = self.clip_track_source(clip, &name)?;
            let w = crate::waveform::wave(&src, &mut self.media, samples(first), samples(first + per * columns as f64), columns, false)?;
            pending |= !w.pending.is_empty();
            lanes.push((w.min.iter().map(|v| v * gain).collect(), w.max.iter().map(|v| v * gain).collect()));
        }
        Ok((lanes, pending))
    }

    /// A clip's sound track as the file it plays, its time 0 at the clip's.
    fn clip_track_source(&mut self, clip: u64, track: &str) -> Result<audio::source::TrackSource> {
        use timeline::time::FLICKS_PER_SAMPLE;
        let (key, channel, offset) = self
            .editing
            .model()?
            .resolve(&timeline::Source::Clip { clip, track: track.to_string() })?
            .ok_or_else(|| anyhow!(tx!("clip {clip} {track} plays no file")))?;
        let file = self.media.audio(&key)?;
        ensure!((channel as usize) < file.tracks.len(), tx!("{key} has no sound track {channel}", channel = channel + 1));
        // The clip's time 0 is `offset` into the file.
        Ok(audio::source::TrackSource::file(file, channel as usize, -offset.div_euclid(FLICKS_PER_SAMPLE)))
    }

    fn set_title_editing(&mut self, t: &v1::SetTitleEditing) -> Result<()> {
        let role = self.role(t.monitor);
        let before = self.title_edit.as_ref().map(|e| e.monitor);
        if t.target == 0 {
            self.title_edit = None;
        } else {
            let (title, _) = title_of(self.editing.playing()?, t.target)?;
            let n = title.text.chars().count() as i32;
            ensure!(t.cursor >= -1 && t.cursor <= n && t.selection_from >= -1 && t.selection_from <= n, tx!("the cursor and selection are -1 or 0 to {n}, the text's length"));
            self.title_edit = Some(TitleEdit { monitor: role, target: t.target, cursor: t.cursor, selection_from: t.selection_from });
        }
        if let Some(b) = before.filter(|&b| b != role) {
            self.send_overlay(b);
        }
        self.send_overlay(role);
        Ok(())
    }

    /// SetMonitorMarks: the shell's own marks over a monitor's picture, replacing its last.
    fn set_monitor_marks(&mut self, m: &v1::SetMonitorMarks) -> Result<()> {
        let role = self.role(m.monitor);
        let marks = if m.marks_json.trim().is_empty() { Vec::new() } else { shell_marks(&serde_json::from_str(&m.marks_json)?)? };
        self.shell_marks.retain(|(r, _)| *r != role);
        if !marks.is_empty() {
            self.shell_marks.push((role, marks));
        }
        self.send_overlay(role);
        Ok(())
    }

    fn set_transform_editing(&mut self, t: &v1::SetTransformEditing) -> Result<()> {
        let role = self.role(t.monitor);
        let before = self.transform_edit.map(|e| e.0);
        if t.target == 0 {
            self.transform_edit = None;
        } else {
            let (track, _) = self.editing.playing()?.item(t.target).map_err(|_| anyhow!(tx!("{target} is not an item", target = t.target)))?;
            ensure!(track.kind == timeline::TrackKind::Video, tx!("item {target} is on a sound track: it has no picture", target = t.target));
            self.transform_edit = Some((role, t.target));
        }
        if let Some(b) = before.filter(|&b| b != role) {
            self.send_overlay(b);
        }
        self.send_overlay(role);
        Ok(())
    }

    /// Where a picture item plays on `canvas`: placed, before its Transform (None if it
    /// doesn't play).
    fn item_placed(&mut self, item: u64, canvas: (u32, u32)) -> Option<[f32; 4]> {
        let p = self.editing.playing().ok()?;
        let (t, _) = p.item(item).ok()?;
        let track = t.id;
        let seq = p.sequence(p.track_sequence(track).ok()?).ok()?;
        crate::playback::placed(p, seq, track, item, canvas, &mut self.media)
    }

    /// Item `item`'s clip's own Transform as it goes under the item's on a `canvas`: None
    /// if its clip has none.
    pub(super) fn clip_under(&mut self, item: u64, canvas: (u32, u32)) -> Option<crate::playback::Under> {
        let p = self.editing.playing().ok()?;
        let (t, _) = p.item(item).ok()?;
        let track = t.id;
        let seq = p.sequence(p.track_sequence(track).ok()?).ok()?;
        crate::playback::placed_under(p, seq, track, item, canvas, &mut self.media)
    }

    /// Clip `clip`'s own frame, pixels: its first picture track's. Refused for a clip
    /// with no picture, and for one drawn (a title, a color), which has no frame of its own.
    fn clip_frame_size(&mut self, clip: u64) -> Result<(u32, u32)> {
        let p = self.editing.playing()?;
        ensure!(!p.is_multicam(clip), tx!("clip {clip} is a group: give each angle's clip its own Transform"));
        let tracks = p.clip_tracks(clip)?;
        let t = tracks.iter().find(|t| t.name.starts_with('V')).ok_or_else(|| anyhow!(tx!("clip {clip} has no picture to transform")))?;
        ensure!(!timeline::clip::is_generated_media(&t.media), tx!("clip {clip} is drawn, not media: it has no Transform of its own (set it on the item in a sequence)"));
        let c = self.media.clip(&t.media)?;
        Ok((c.descriptor.width, c.descriptor.height))
    }

    /// GetCompositing for a clip: its own Transform, in its own frame.
    fn clip_compositing(&mut self, clip: u64) -> Result<serde_json::Value> {
        let size = self.clip_frame_size(clip)?;
        let p = self.editing.playing()?;
        let t = crate::compositing::source_of(&p.object(clip)?.props).unwrap_or_default();
        let rect = [0.0, 0.0, size.0 as f32, size.1 as f32];
        Ok(serde_json::json!({"target": clip, "kind": "clip", "compositing": crate::compositing::source_json(&t), "set": !t.is_identity(), "canvas": [size.0, size.1],
            "placed": rect, "corners": t.corners(rect), "anchor_at": t.anchor_at(rect)}))
    }

    /// Whether `id` is a clip (read first if its bin isn't yet).
    pub(super) fn is_clip(&mut self, id: u64) -> bool {
        let known = |c: &Self| c.editing.playing().is_ok_and(|p| p.object(id).is_ok_and(|o| o.kind == timeline::clip::CLIP));
        if known(self) {
            return true;
        }
        let other = self.editing.playing().is_ok_and(|p| p.sequence(id).is_ok() || p.track(id).is_ok() || p.item(id).is_ok());
        !other && self.editing.ensure_named(&id.to_string(), false).is_ok() && known(self)
    }

    /// The sequence frames item `item` plays over, start to end.
    fn item_frames(&self, item: u64) -> Option<(i64, i64)> {
        let p = self.editing.playing().ok()?;
        let (t, it) = p.item(item).ok()?;
        let seq = p.sequence(p.track_sequence(t.id).ok()?).ok()?;
        let f = timeline::time::frame_flicks(seq.rate.0, seq.rate.1)?;
        Some((it.start / f, (it.start + it.dur) / f))
    }

    /// Every monitor's marks to its window.
    fn send_overlays(&mut self) {
        for role in [v1::MonitorRole::Source, v1::MonitorRole::Record] {
            self.send_overlay(role);
        }
    }

    /// Monitor `role`'s marks to its window: its guides, and a title's handles and text
    /// cursor if one is being edited there.
    fn send_overlay(&mut self, role: v1::MonitorRole) {
        let canvas = if role == self.active { self.session.as_ref() } else { self.parked.session.as_ref() }.map(|s| s.canvas);
        let mut marks = Vec::new();
        if let Some(canvas) = canvas {
            marks = self.guides(role).marks(canvas);
            if let Some(e) = self.title_edit.clone().filter(|e| e.monitor == role) {
                match self.editing.playing().map_err(|e| anyhow!("{e:#}")).and_then(|p| title_of(p, e.target)) {
                    Ok((title, _)) => match title::layout(&title, canvas) {
                        Ok(l) => marks.extend(title_marks(&l, e.cursor, e.selection_from)),
                        Err(err) => eprintln!("title {}: {err}", e.target),
                    },
                    // Gone (undone, deleted): editing it ends.
                    Err(_) => self.title_edit = None,
                }
            }
        }
        if let (Some(canvas), Some((_, item))) = (canvas, self.transform_edit.filter(|e| e.0 == role)) {
            let c = self.editing.playing().ok().and_then(|p| p.item(item).ok()).map(|(_, it)| crate::compositing::ItemComposite::of(&it.props));
            match (c, self.item_placed(item, canvas)) {
                (Some(c), Some(rect)) => {
                    // Only over its own picture: the playhead on the item.
                    let span = self.item_frames(item);
                    // Round the picture as it plays (its clip's own Transform under its
                    // own), the anchor its own.
                    let shown = self.clip_under(item, canvas).map_or(c.transform, |u| u.over(c.transform));
                    marks.extend(transform_marks(&shown, c.transform.anchor_at(rect), rect).into_iter().map(|m| match span {
                        Some((a, b)) => m.during(a, b),
                        None => m,
                    }));
                }
                // Gone (undone, deleted): showing it ends.
                (None, _) => self.transform_edit = None,
                // Not playing here (off, offline): nothing to show.
                (Some(_), None) => {}
            }
        }
        if canvas.is_some() {
            marks.extend(self.mask_marks(role));
        }
        if role == v1::MonitorRole::Source {
            marks.extend(self.grid_marks());
        }
        if canvas.is_some() {
            marks.extend(self.shell_marks.iter().filter(|(r, _)| *r == role).flat_map(|(_, m)| m.iter().cloned()));
        }
        let to = if role == self.active { &self.render } else { &self.parked.render };
        let _ = to.send(RenderMsg::Overlay(marks));
    }

    /// SetTitle: the changes put over each target's title, as one step.
    fn set_title(&mut self, t: &v1::SetTitle) -> Result<(u64, String)> {
        ensure!(!t.targets.is_empty(), tx!("SetTitle needs a title clip or item"));
        ensure!(!self.session.as_ref().is_some_and(|s| matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0)), tx!("Stop to edit the title"));
        let changes: serde_json::Value = serde_json::from_str(&t.changes_json).context(tx!("changes_json must be JSON"))?;
        ensure!(changes.is_object(), tx!("changes_json must be an object of the title's fields"));
        let p = self.editing.playing()?;
        let mut sets = Vec::new();
        for &id in &t.targets {
            let (title, _) = title_of(p, id)?;
            let new = title.changed(&changes).map_err(|e| anyhow!("{e}"))?;
            let value: timeline::Value = serde_json::from_value(new.to_json())?;
            sets.push(timeline::Change::SetProp { target: id, key: timeline::clip::TITLE.into(), value: Some(value) });
        }
        let label = crate::editing::step_name(&t.label, tx_later!("title"));
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, self.title_info(t.targets[0], (0, 0))?.to_string()))
    }

    /// The media key of clip `clip`'s picture.
    fn picture_key(&self, clip: u64) -> Result<String> {
        let p = self.editing.playing()?;
        ensure!(p.object(clip).is_ok_and(|o| o.kind == timeline::clip::CLIP), tx!("{clip} is not a clip"));
        ensure!(!p.is_title(clip), tx!("a title is drawn in Rec. 709: it has no color to set"));
        let tracks = p.clip_tracks(clip)?;
        let key = match p.subclip(clip)? {
            Some((of, ..)) => p.clip_tracks(of)?.into_iter().find(|t| t.name.starts_with('V')).map(|t| t.media),
            None => tracks.into_iter().find(|t| t.name.starts_with('V')).map(|t| t.media),
        };
        key.ok_or_else(|| anyhow!(tx!("clip {clip} has no picture")))
    }

    /// GetClipColour's answer.
    fn clip_colour(&mut self, clip: u64) -> Result<serde_json::Value> {
        use crate::colour::Input;
        let key = self.picture_key(clip)?;
        let input = crate::colour::of_clip(self.editing.playing()?, clip);
        let (lib, detected, camera) = self.media.detected_colour(&key)?;
        let luts = crate::colour::library_luts(&lib);
        let purposes = lut_purposes(std::slice::from_ref(&lib), &luts);
        let plays = if input == Input::Auto { Input::Space(detected) } else { input.clone() };
        let spaces: Vec<_> = color::ColorSpace::ALL.iter().map(|c| serde_json::json!({"id": c.id(), "label": c.label(), "log": c.is_log(), "hdr": c.is_hdr()})).collect();
        Ok(serde_json::json!({"clip": clip, "input": input.text(), "detected": detected.id(), "plays": plays.text(), "camera": camera, "luts": luts, "lut_purposes": purposes, "spaces": spaces}))
    }

    /// SetClipColour: each clip's input color, as one step.
    /// RelinkMedia: the open project's clip tracks and items on one media moved to
    /// another, as one undo step.
    fn relink_media(&mut self, r: &v1::RelinkMedia) -> Result<(u64, String)> {
        ensure!(r.from != r.to, tx!("RelinkMedia: from and to are the same media"));
        let (lib, id) = playback::split_key(&r.to)?;
        let cat = Catalog::open(&crate::libraries::dir(lib)?)?;
        ensure!(cat.media_ids()?.contains(&id), tx!("no media {to} in its library", to = r.to));
        // Every bin and sequence read first, as Move to library does: one not read yet
        // (lazy bins) was passed over, and Gather said it had relinked what it hadn't.
        self.editing.load_all()?;
        let (changes, clips, items) = relink_changes(self.editing.model()?, &r.from, &r.to)?;
        if !changes.is_empty() {
            let label = crate::editing::step_name(&r.label, tx_later!("Relink media"));
            let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? };
            self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        }
        Ok((0, serde_json::json!({"clips": clips, "items": items}).to_string()))
    }

    /// GetColorManagement's answer.
    fn color_management(&mut self) -> Result<serde_json::Value> {
        let aces = crate::colour::aces(self.editing.model()?);
        // The viewing LUT: the project's choice, this machine's on or off, the LUTs in the
        // project's own library to choose from, and why it is not shown if it cannot be.
        let p = self.editing.model()?;
        let libs = crate::colour::project_libraries();
        let mut luts: Vec<String> = libs.iter().flat_map(|l| crate::colour::library_luts(l)).collect();
        luts.sort();
        luts.dedup();
        let name = crate::colour::viewing_lut(p);
        let problem = crate::colour::monitor_lut(p, crate::colour::Working { aces, ..Default::default() }).1;
        Ok(serde_json::json!({
            "mode": if aces { "aces" } else { "off" },
            "modes": [{"id": "off", "label": "Off"}, {"id": "aces", "label": "ACES"}],
            "working": if aces { "acescct" } else { "" },
            "viewing_lut": {"name": name, "on": !crate::colour::viewing_off(), "luts": luts, "lut_purposes": lut_purposes(&libs, &luts), "problem": problem},
        }))
    }

    /// SetViewingLut: the open project's viewing LUT, as one step.
    fn set_viewing_lut(&mut self, l: &v1::SetViewingLut) -> Result<(u64, String)> {
        let p = self.editing.model()?;
        let value = if l.name.is_empty() {
            None
        } else {
            ensure!(!l.name.contains('/') && !l.name.contains('\\'), tx!("a viewing LUT is named by its file in the project's library's {luts} folder", luts = crate::colour::LUTS));
            let path = crate::colour::project_lut(&l.name).ok_or_else(|| anyhow!(tx!("no LUT {name:?} in the project's library: copy it in with ImportLut (no clip)", name = l.name)))?;
            crate::colour::look_cube(&path)?;
            ensure!(crate::colour::aces(p) || !crate::colour::Purpose::of(&path).takes_aces(), tx!("viewing LUT {name} was made for ACEScct: the project is not in ACES", name = l.name));
            Some(timeline::Value::Text(l.name.clone()))
        };
        if crate::colour::viewing_lut(p).map(timeline::Value::Text) != value {
            let label = if value.is_some() { "viewing LUT" } else { "no viewing LUT" };
            let apply = v1::ApplyChanges { label: label.into(), changes_json: serde_json::to_string(&[timeline::Change::SetProp { target: 1, key: crate::colour::VIEWING_LUT.into(), value }])? };
            self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        }
        Ok((0, self.color_management()?.to_string()))
    }

    /// SetColorManagement: the open project's color management, as one step.
    fn set_color_management(&mut self, c: &v1::SetColorManagement) -> Result<(u64, String)> {
        let value = match c.mode.as_str() {
            "off" => None,
            "aces" => Some(timeline::Value::Text("aces".into())),
            other => bail!(tx!("color management is \"off\" or \"aces\", not {other:?}")),
        };
        if crate::colour::aces(self.editing.model()?) != value.is_some() {
            let label = if value.is_some() { "color management ACES" } else { "color management off" };
            let apply = v1::ApplyChanges { label: label.into(), changes_json: serde_json::to_string(&[timeline::Change::SetProp { target: 1, key: crate::colour::MANAGEMENT.into(), value }])? };
            self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        }
        Ok((0, self.color_management()?.to_string()))
    }

    fn set_clip_colour(&mut self, c: &v1::SetClipColour) -> Result<(u64, String)> {
        use crate::colour::Input;
        ensure!(!c.clips.is_empty(), tx!("SetClipColour needs clips"));
        let input = Input::parse(&c.input)?;
        // What the LUT named gives, kept with it in each clip's library.
        if let (Input::Lut(name), false) = (&input, c.gives.is_empty()) {
            for &clip in &c.clips {
                let takes = self.lut_takes(clip)?;
                self.set_lut_purpose(&v1::SetLutPurpose { clip, name: name.clone(), takes, gives: c.gives.clone() })?;
            }
        }
        let mut sets = Vec::new();
        for &clip in &c.clips {
            let key = self.picture_key(clip)?;
            if let Input::Lut(name) = &input {
                let (lib, ..) = self.media.detected_colour(&key)?;
                let path = lib.join(crate::colour::LUTS).join(name);
                ensure!(path.is_file(), tx!("no LUT {name:?} in {lib}: copy it in with ImportLut", lib = lib.display()));
                crate::colour::file_cube(&path, Default::default())?;
            }
            let value = (input != Input::Auto).then(|| timeline::Value::Text(input.text()));
            sets.push(timeline::Change::SetProp { target: clip, key: timeline::clip::INPUT_COLOUR.into(), value });
        }
        let label = crate::editing::step_name(&c.label, tx_later!("color"));
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, self.clip_colour(c.clips[0])?.to_string()))
    }

    /// SetClipAlpha: how clips' alpha elements are read, as one step.
    fn set_clip_alpha(&mut self, c: &v1::SetClipAlpha) -> Result<(u64, String)> {
        use crate::alpha::Read;
        ensure!(!c.clips.is_empty(), tx!("SetClipAlpha needs clips"));
        let read = (!c.read.is_empty()).then(|| Read::parse(&c.read)).transpose()?;
        let invert = match c.invert.as_str() {
            "" => None,
            "on" => Some(true),
            "off" => Some(false),
            s => bail!(tx!("invert is \"on\" or \"off\": not {s:?}")),
        };
        ensure!(read.is_some() || invert.is_some(), tx!("SetClipAlpha needs read or invert"));
        let mut sets = Vec::new();
        for &clip in &c.clips {
            ensure!(!self.editing.playing()?.is_generated(clip), tx!("clip {clip} is drawn by the engine: its transparency is its own"));
            let key = self.picture_key(clip)?;
            ensure!(self.media.clip(&key)?.descriptor.format.has_alpha_plane(), tx!("clip {clip} has no alpha element: its picture is solid"));
            if let Some(r) = read {
                let value = (r != Read::Straight).then(|| timeline::Value::Text(r.name().into()));
                sets.push(timeline::Change::SetProp { target: clip, key: timeline::clip::ALPHA.into(), value });
            }
            if let Some(i) = invert {
                sets.push(timeline::Change::SetProp { target: clip, key: timeline::clip::ALPHA_INVERT.into(), value: i.then_some(timeline::Value::Bool(true)) });
            }
        }
        let label = crate::editing::step_name(&c.label, tx_later!("alpha"));
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        let (r, i) = crate::alpha::of_clip(self.editing.model()?, c.clips[0]);
        Ok((0, serde_json::json!({"alpha": true, "alpha_read": r.name(), "alpha_invert": i}).to_string()))
    }

    /// SetChannels: sound channels' roles by hand, on clips or items, as one step.
    fn set_channels(&mut self, c: &v1::SetChannels) -> Result<(u64, String)> {
        use crate::playback::{MONO, ROLE, layout_roles};
        ensure!(!c.targets.is_empty(), tx!("SetChannels needs clips or sound items"));
        let roles = match c.layout.as_str() {
            "auto" => None,
            l => Some(layout_roles(l).ok_or_else(|| anyhow!(tx!("no channel layout {l:?}: mono, stereo, 5.1 or auto")))?),
        };
        let role_at = |k: usize| roles.map(|r| r[k % r.len()].to_string());
        let p = self.editing.model()?.clone();
        let clips = c.targets.iter().filter(|&&t| p.objects.contains_key(&t)).count();
        ensure!(clips == 0 || clips == c.targets.len(), tx!("SetChannels takes clips or sequence items, not both"));
        let mut sets = Vec::new();
        let mut reply = Vec::new();
        if clips > 0 {
            for &clip in &c.targets {
                ensure!(!p.is_multicam(clip), tx!("clip {clip} is a multicam clip: set its angles' clips"));
                // A subclip's channels are its clip's.
                let mut root = clip;
                while let Some((of, ..)) = p.subclip(root)? {
                    root = of;
                }
                let mut tracks = p.clip_tracks(root)?;
                let mut k = 0;
                for t in tracks.iter_mut().filter(|t| t.name.starts_with('A')) {
                    t.role = match role_at(k) {
                        Some(r) => Some(r),
                        None => self.media.channels(&t.media).get(t.channel as usize).and_then(|ch| ch.role.clone()),
                    };
                    k += 1;
                }
                ensure!(k > 0, tx!("clip {clip} has no sound"));
                let named: Vec<_> = tracks.iter().filter(|t| t.name.starts_with('A')).map(|t| t.role.clone().filter(|r| r != MONO)).collect();
                reply.push(serde_json::json!({"id": clip, "roles": named}));
                sets.push(timeline::Change::SetProp { target: root, key: timeline::clip::TRACKS.into(), value: Some(timeline::clip::tracks_value(&tracks)) });
            }
        } else {
            // The sound items in order of their tracks, top first, then their starts.
            let mut found = Vec::new();
            for seq in p.sequences.values() {
                let sound: Vec<_> = seq.tracks.iter().filter(|t| t.kind == timeline::TrackKind::Audio).collect();
                for (n, t) in sound.iter().enumerate() {
                    for i in t.items.iter().filter(|i| c.targets.contains(&i.id)) {
                        found.push((seq.id, n, i.start, i.id));
                    }
                }
            }
            for &t in &c.targets {
                ensure!(found.iter().any(|f| f.3 == t) || p.item(t).is_ok(), tx!("{t} is not a clip or an item"));
            }
            ensure!(!found.is_empty(), tx!("SetChannels: none of these is a sound item"));
            found.sort();
            for (k, &(.., id)) in found.iter().enumerate() {
                let role = role_at(k);
                let value = role.clone().map(timeline::Value::Text);
                sets.push(timeline::Change::SetProp { target: id, key: ROLE.into(), value });
                reply.push(serde_json::json!({"id": id, "role": role.filter(|r| r != MONO)}));
            }
        }
        let label = crate::editing::step_name(&c.label, tx_later!("channels"));
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, serde_json::Value::Array(reply).to_string()))
    }

    /// The libraries of the media a picture item or track plays (none for titles), and
    /// whether it is a track.
    ///
    /// An adjustment layer has no media: its look is in the project's own library.
    fn correction_libraries(&mut self, target: u64) -> Result<(Vec<PathBuf>, bool)> {
        let p = self.editing.playing()?;
        let (items, track): (Vec<&timeline::Item>, bool) = match (p.item(target), p.track(target)) {
            (Ok((t, item)), _) => {
                ensure!(t.kind == timeline::TrackKind::Video, tx!("item {target} is on a sound track: only picture is corrected"));
                (vec![item], false)
            }
            (_, Ok(t)) => {
                ensure!(t.kind == timeline::TrackKind::Video, tx!("track {target} is a sound track: only picture is corrected"));
                (t.items.iter().collect(), true)
            }
            _ => bail!(tx!("{target} is not an item or a track")),
        };
        let clips: Vec<u64> = items.iter().filter_map(|i| match &i.source {
            timeline::Source::Clip { clip, .. } => Some(*clip),
            _ => None,
        }).collect();
        if !clips.is_empty() && clips.iter().all(|c| p.is_adjustment(*c)) {
            return Ok((crate::colour::project_libraries(), track));
        }
        let mut libs = Vec::new();
        for clip in clips {
            let Ok(key) = self.picture_key(clip) else { continue };
            if let Ok((lib, ..)) = self.media.detected_colour(&key) {
                if !libs.contains(&lib) {
                    libs.push(lib);
                }
            }
        }
        Ok((libs, track))
    }

    /// GetCorrection's answer.
    fn correction(&mut self, target: u64) -> Result<serde_json::Value> {
        use crate::correction::Correction;
        let (libs, is_track) = self.correction_libraries(target)?;
        let p = self.editing.playing()?;
        let mut luts: Vec<String> = libs.iter().flat_map(|l| crate::colour::library_luts(l)).collect();
        luts.sort();
        luts.dedup();
        let purposes = lut_purposes(&libs, &luts);
        let aces = crate::colour::aces(p);
        if is_track {
            let c = Correction::of(&p.track(target)?.props);
            return Ok(serde_json::json!({"target": target, "kind": "track", "correction": c.to_json(), "set": !c.is_default(), "solo": crate::correction::solo_json(target), "luts": luts, "lut_purposes": purposes, "aces": aces}));
        }
        let (t, item) = p.item(target)?;
        let c = Correction::of(&item.props);
        let tc = Correction::of(&t.props);
        Ok(serde_json::json!({"target": target, "kind": "item", "correction": c.to_json(), "set": !c.is_default(), "solo": crate::correction::solo_json(target), "track": t.id, "track_set": !tc.is_default(), "luts": luts, "lut_purposes": purposes, "aces": aces}))
    }

    /// The record monitor's parked frame with `target`'s correction not applied, and the
    /// canvas's size (None: no sequence there, or it is playing): what GetCorrection's
    /// histogram and pick read.
    fn correction_came(&mut self, target: u64, is_track: bool) -> Result<Option<(Vec<[f32; 4]>, (u32, u32))>> {
        let record = v1::MonitorRole::Record;
        let track = if is_track { target } else { self.editing.playing()?.item(target)?.0.id };
        self.on_monitor(record, |c| {
            let Some(s) = c.session.as_ref().filter(|s| s.sequence.is_some()) else { return Ok(None) };
            if matches!(s.transport.motion(), Motion::Playing { .. }) {
                return Ok(None);
            }
            // The layers of its track: parked, those showing are the item's own.
            let which: Vec<(usize, usize)> = s.shape.iter().enumerate().filter(|(_, l)| l.track == track).map(|(i, _)| (i, is_track as usize)).collect();
            let canvas = s.canvas;
            let (tx, rx) = channel();
            c.render.send(RenderMsg::ReadCame { which, reply: tx })?;
            Ok(Some((rx.recv_timeout(Duration::from_secs(5))??, canvas)))
        })
    }

    /// GetOfx of an item: its OpenFX effects, and whether playback shows them.
    fn get_ofx(&mut self, item: u64) -> Result<serde_json::Value> {
        let (effects, from, to) = {
            let p = self.editing.playing()?;
            let (t, it) = p.item(item)?;
            ensure!(t.kind == timeline::TrackKind::Video, tx!("item {item} is sound: OpenFX effects are for pictures"));
            (crate::ofx_glue::described(&it.props), it.start, it.start + it.dur)
        };
        let shown = self.ofx_shown(item);
        Ok(serde_json::json!({"item": item, "effects": effects, "rendered": shown, "from": from, "to": to}))
    }

    /// SetOfx: an item's OpenFX effects, as one step.
    fn set_ofx(&mut self, x: &v1::SetOfx) -> Result<(u64, String)> {
        let list: serde_json::Value = if x.effects_json.trim().is_empty() { serde_json::json!([]) } else { serde_json::from_str(&x.effects_json).context("effects_json")? };  // not text
        {
            let p = self.editing.playing()?;
            let (t, it) = p.item(x.item)?;
            ensure!(t.kind == timeline::TrackKind::Video, tx!("item {item} is sound: OpenFX effects are for pictures", item = x.item));
            ensure!(!matches!(&it.source, timeline::Source::Clip { clip, .. } if p.is_adjustment(*clip)), tx!("an adjustment layer has no picture of its own for an OpenFX effect to work on"));
        }
        let effects = crate::ofx_glue::checked(&list)?;
        let label = crate::editing::step_name(&x.label, tx_later!("OpenFX effects"));
        let sets = vec![timeline::Change::SetProp { target: x.item, key: crate::ofx_glue::OFX.into(), value: crate::ofx_glue::to_value(&effects) }];
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, self.get_ofx(x.item)?.to_string()))
    }

    /// SetCorrectionSolo: what the monitors show of a correction, in place of the picture.
    fn set_correction_solo(&mut self, c: &v1::SetCorrectionSolo) -> Result<(u64, String)> {
        use media::curves::Solo;
        let which = match c.part.as_str() {
            "" => Solo::None,
            "shadows" => Solo::Shadows,
            "midtones" => Solo::Midtones,
            "highlights" => Solo::Highlights,
            "secondary" => {
                ensure!((1..=media::curves::SECONDARIES as u32).contains(&c.secondary), tx!("secondary {secondary} is not one of 1 to {secondaries}", secondary = c.secondary, secondaries = media::curves::SECONDARIES));
                Solo::Secondary(c.secondary as usize - 1)
            }
            other => bail!(tx!("no part {other:?} to solo: shadows, midtones, highlights, secondary, or empty for none")),
        };
        if which == Solo::None && c.target == 0 {
            crate::correction::set_solo(0, Solo::None);
        } else {
            // An item or a track with a picture, as for its correction.
            self.correction_libraries(c.target)?;
            crate::correction::set_solo(c.target, which);
        }
        self.replay_all();
        if c.target == 0 {
            return Ok((0, String::new()));
        }
        Ok((0, self.correction(c.target)?.to_string()))
    }

    /// SetCorrection: each target's correction, as one step.
    fn set_correction(&mut self, c: &v1::SetCorrection) -> Result<(u64, String)> {
        use crate::correction::Correction;
        ensure!(!c.targets.is_empty(), tx!("SetCorrection needs items or tracks"));
        let json: serde_json::Value = if c.correction_json.trim().is_empty() { serde_json::json!({}) } else { serde_json::from_str(&c.correction_json).context("correction_json")? };  // not text
        let mut sets = Vec::new();
        for &target in &c.targets {
            let (libs, is_track) = self.correction_libraries(target)?;
            let p = self.editing.playing()?;
            let props = if is_track { &p.track(target)?.props } else { &p.item(target)?.1.props };
            let from = if c.replace { Correction::default() } else { Correction::of(props) };
            let to = from.merged(&json)?;
            // A window is one of the item's own matte sources: a track's correction has none.
            if to.inside != 0 {
                ensure!(!is_track, tx!("a track's correction has no window: inside is for an item's, one of its matte sources"));
                let (st, _) = self.stack_of(target)?;
                ensure!(st.get(to.inside).is_some_and(|s| s.kind.on_picture()), tx!("item {target} has no shape or automatic mask {inside} to keep its correction inside", inside = to.inside));
            }
            if let (Some(name), false) = (&to.look, is_track) {
                let aces = crate::colour::aces(p);
                let at = |lib: &PathBuf| lib.join(crate::colour::LUTS).join(name);
                if matches!(&p.item(target)?.1.source, timeline::Source::Clip { clip, .. } if p.is_adjustment(*clip)) {
                    // The project's own, in whichever part of its library has it.
                    let path = libs.iter().map(at).find(|f| f.is_file()).ok_or_else(|| anyhow!(tx!("no LUT {name:?} in the project's library: copy it in with ImportLut (no clip)")))?;
                    crate::colour::look_id(&path, aces)?;
                } else {
                    ensure!(!libs.is_empty(), tx!("item {target} has no library to keep look {name:?} in (a title?)"));
                    for lib in &libs {
                        let path = at(lib);
                        ensure!(path.is_file(), tx!("no LUT {name:?} in {lib}: copy it in with ImportLut", lib = lib.display()));
                        crate::colour::look_id(&path, aces)?;
                    }
                }
            }
            sets.push(timeline::Change::SetProp { target, key: timeline::clip::CORRECTION.into(), value: to.to_value() });
        }
        let label = crate::editing::step_name(&c.label, tx_later!("correction"));
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, self.correction(c.targets[0])?.to_string()))
    }

    /// GetCompositing's answer.
    fn compositing(&mut self, target: u64) -> Result<serde_json::Value> {
        use crate::compositing::{ItemComposite, linear};
        if self.is_clip(target) {
            return self.clip_compositing(target);
        }
        let p = self.editing.playing()?;
        if let Ok(seq) = p.sequence(target) {
            return Ok(serde_json::json!({"target": target, "kind": "sequence", "linear": linear(&seq.props)}));
        }
        if let Ok(t) = p.track(target) {
            ensure!(t.kind == timeline::TrackKind::Video, tx!("track {target} is a sound track: only picture is composited"));
            return Ok(serde_json::json!({"target": target, "kind": "track", "matte_shown": crate::compositing::matte_shown(&t.props)}));
        }
        let (t, item) = p.item(target).map_err(|_| anyhow!(tx!("{target} is not an item, a track, a sequence or a clip")))?;
        ensure!(t.kind == timeline::TrackKind::Video, tx!("item {target} is on a sound track: only picture is composited"));
        let seq = p.track_sequence(t.id)?;
        let seq = p.sequence(seq)?;
        let c = ItemComposite::of(&item.props);
        let seq_id = seq.id;
        let lin = linear(&seq.props);
        let playing = self.session.as_ref().filter(|s| s.sequence == Some(seq_id)).map(|s| s.canvas);
        let canvas = playing.or(seq.format().size).unwrap_or(DEFAULT_CANVAS);
        let mut out = serde_json::json!({"target": target, "kind": "item", "track": t.id, "compositing": c.to_json(), "set": !c.is_default(), "canvas": [canvas.0, canvas.1], "linear": lin});
        if let Some(rect) = self.item_placed(target, canvas) {
            out["placed"] = serde_json::json!(rect);
            // Where it plays: its clip's own Transform under its own. The anchor is its
            // own, which it scales and turns about.
            let shown = self.clip_under(target, canvas).map_or(c.transform, |u| u.over(c.transform));
            out["corners"] = serde_json::json!(shown.corners(rect));
            out["anchor_at"] = serde_json::json!(c.transform.anchor_at(rect));
        }
        Ok(out)
    }

    /// SetCompositing: each target's Transform and compositing (a sequence's blending),
    /// as one step.
    fn set_compositing(&mut self, c: &v1::SetCompositing) -> Result<(u64, String)> {
        use crate::compositing::{BLEND_LINEAR, ItemComposite};
        ensure!(!c.targets.is_empty(), tx!("SetCompositing needs items, picture tracks or sequences"));
        let json: serde_json::Value = if c.compositing_json.trim().is_empty() { serde_json::json!({}) } else { serde_json::from_str(&c.compositing_json).context("compositing_json")? };  // not text
        let clips: Vec<u64> = c.targets.iter().copied().filter(|&t| self.is_clip(t)).collect();
        for &clip in &clips {
            self.clip_frame_size(clip)?;
        }
        ensure!(clips.is_empty() || c.key_at.is_none(), tx!("a clip's own Transform has no keyframes"));
        let p = self.editing.playing()?;
        let mut sets = Vec::new();
        for &target in &c.targets {
            if clips.contains(&target) {
                // A clip's own: its picture moved everywhere it is used, under its items'.
                let from = if c.replace { media::composite::Transform::default() } else { crate::compositing::source_of(&p.object(target)?.props).unwrap_or_default() };
                let to = crate::compositing::source_merged(from, &json)?;
                sets.push(timeline::Change::SetProp { target, key: timeline::clip::SOURCE_TRANSFORM.into(), value: crate::compositing::source_value(&to) });
                continue;
            }
            if p.sequence(target).is_ok() {
                let Some(m) = json.as_object() else { bail!(tx!("a sequence's compositing is a JSON object")) };
                ensure!(m.keys().all(|k| k == "linear"), tx!("a sequence takes only \"linear\" (its items take the rest)"));
                let linear = match m.get("linear") {
                    Some(v) => v.as_bool().ok_or_else(|| anyhow!(tx!("linear is true or false")))?,
                    None if c.replace => false,
                    None => continue,
                };
                sets.push(timeline::Change::SetProp { target, key: BLEND_LINEAR.into(), value: linear.then_some(timeline::Value::Bool(true)) });
                continue;
            }
            if let Ok(t) = p.track(target) {
                ensure!(t.kind == timeline::TrackKind::Video, tx!("track {target} is a sound track: only picture is composited"));
                let Some(m) = json.as_object() else { bail!(tx!("a track's compositing is a JSON object")) };
                ensure!(m.keys().all(|k| k == "matte_shown"), tx!("a track takes only \"matte_shown\" (its items take the rest)"));
                let shown = match m.get("matte_shown") {
                    Some(v) => v.as_bool().ok_or_else(|| anyhow!(tx!("matte_shown is true or false")))?,
                    None if c.replace => false,
                    None => continue,
                };
                sets.push(timeline::Change::SetProp { target, key: crate::compositing::MATTE_SHOWN.into(), value: shown.then_some(timeline::Value::Bool(true)) });
                continue;
            }
            let (t, item) = p.item(target).map_err(|_| anyhow!(tx!("{target} is not an item, a track or a sequence")))?;
            ensure!(t.kind == timeline::TrackKind::Video, tx!("item {target} is on a sound track: only picture is composited"));
            let from = if c.replace { ItemComposite::default() } else { ItemComposite::of(&item.props) };
            let to = from.merged(&json)?;
            if to.matte_track != 0 {
                let m = to.matte_track;
                let seq = p.track_sequence(t.id)?;
                let mt = p.track(m).map_err(|_| anyhow!(tx!("matte_track {m} is not a track")))?;
                ensure!(mt.kind == timeline::TrackKind::Video && p.track_sequence(m)? == seq, tx!("matte_track {m} is not a picture track of item {target}'s sequence"));
                ensure!(m != t.id, tx!("item {target}'s matte can't be its own track"));
            }
            sets.push(timeline::Change::SetProp { target, key: timeline::clip::COMPOSITE.into(), value: to.to_value() });
        }
        let label = crate::editing::step_name(&c.label, if clips.len() == c.targets.len() { tx_later!("Source transform") } else { tx_later!("Transform") });
        let apply = |c: &mut Self| -> Result<()> {
            if !sets.is_empty() {
                let apply = v1::ApplyChanges { label: label.clone(), changes_json: serde_json::to_string(&sets)? };
                c.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
            }
            Ok(())
        };
        // The settings named that have keyframes: keyed at `key_at` too, the one undo step.
        let keyed = c.key_at.map(|at| (at, self.keyed_among(&c.targets, &json, at))).filter(|k| !k.1.is_empty());
        match keyed {
            Some((at, names)) => self.one_step(&label, |me| {
                apply(me)?;
                me.key_changed(&names, at, &label)
            })?,
            None => apply(self)?,
        }
        Ok((0, self.compositing(c.targets[0])?.to_string()))
    }

    /// SetScopes: the scopes thread presents into these windows, the record monitor's
    /// render thread sampling for it while there are any.
    fn set_scopes(&mut self, s: &v1::SetScopes) -> Result<(u64, String)> {
        use crate::scope::{Kind, ScopeMsg};
        let windows = s.windows.iter().map(|w| Ok((w.window, Kind::parse(&w.kind)?))).collect::<Result<Vec<_>>>()?;
        ensure!(windows.iter().all(|w| w.0 != 0), tx!("a scope's window id is 0"));
        let working = match s.values.as_str() {
            "" | "shown" => false,
            "working" => true,
            v => bail!(tx!("scopes measure \"shown\" or \"working\" values, not {v:?}")),
        };
        let any = !windows.is_empty();
        let (reply, answer) = std::sync::mpsc::channel();
        self.scopes.0.send(ScopeMsg::Windows { windows, reply }).map_err(|_| anyhow!("the scopes thread has stopped"))?;  // not text
        let r = answer.recv_timeout(Duration::from_secs(10)).map_err(|_| anyhow!("the scopes thread did not answer"))?;  // not text
        let sink = any.then(|| (self.scopes.0.clone(), working));
        self.on_monitor(v1::MonitorRole::Record, |c| c.render.send(RenderMsg::Scopes(sink)))?;
        r?;
        Ok((0, String::new()))
    }

    /// ImportLut: a LUT file copied into the library of a clip's picture.
    fn import_lut(&mut self, l: &v1::ImportLut) -> Result<(u64, String)> {
        let purpose = crate::colour::Purpose::new(&l.takes, &l.gives)?;
        let lib = if l.clip == 0 {
            // The project's own library, this machine's part of it (made if it has none).
            let size = std::fs::metadata(&l.path).map_or(0, |m| m.len());
            let lib = self.project_library("", size)?;
            crate::colour::forget_project_libraries();
            lib
        } else {
            let key = self.picture_key(l.clip)?;
            self.media.detected_colour(&key)?.0
        };
        let name = crate::colour::import(&lib, Path::new(&l.path))?;
        if purpose != Default::default() {
            purpose.keep(&lib.join(crate::colour::LUTS).join(&name))?;
            self.replay_all();
        }
        if l.viewing {
            ensure!(l.clip == 0, tx!("a viewing LUT is the project's: no clip"));
            self.set_viewing_lut(&v1::SetViewingLut { name: name.clone() })?;
        }
        Ok((0, serde_json::json!({"name": name}).to_string()))
    }

    /// SetLutPurpose: what a LUT file is for, kept beside it; what plays follows.
    fn set_lut_purpose(&mut self, l: &v1::SetLutPurpose) -> Result<(u64, String)> {
        let purpose = crate::colour::Purpose::new(&l.takes, &l.gives)?;
        ensure!(!l.name.is_empty() && !l.name.contains('/') && !l.name.contains('\\'), tx!("a LUT is named by its file in the library's {luts} folder", luts = crate::colour::LUTS));
        let libs = if l.clip == 0 {
            crate::colour::project_libraries()
        } else {
            let key = self.picture_key(l.clip)?;
            vec![self.media.detected_colour(&key)?.0]
        };
        let path = libs.iter().map(|lib| lib.join(crate::colour::LUTS).join(&l.name)).find(|f| f.is_file()).ok_or_else(|| anyhow!(if l.clip == 0 { tx!("no LUT {name:?} in the project's library", name = l.name) } else { tx!("no LUT {name:?} in clip {clip}'s library", name = l.name, clip = l.clip) }))?;
        purpose.keep(&path)?;
        self.replay_all();
        Ok((0, serde_json::json!({"name": l.name, "takes": purpose.takes, "gives": purpose.gives}).to_string()))
    }

    /// What plays on both monitors built again: something outside the project that
    /// its pictures are made with has changed (what a LUT is for).
    fn replay_all(&mut self) {
        let other = self.other();
        for r in [self.replay(), self.on_monitor(other, |c| c.replay())] {
            if let Err(e) = r {
                eprintln!("playing again: {e:#}");
            }
        }
    }

    fn replay(&mut self) -> Result<()> {
        let Some(s) = &self.session else { return Ok(()) };
        if s.sequence.is_some() {
            return self.follow_timeline();
        }
        match s.clip {
            Some(clip) => self.replay_clip(clip),
            None => Ok(()),
        }
    }

    /// GetTitle's answer: the title of a title clip or item, laid out on a canvas of
    /// `canvas` pixels (0: the item's sequence's frame, else 1920x1080).
    fn title_info(&mut self, target: u64, canvas: (u32, u32)) -> Result<serde_json::Value> {
        let p = self.editing.playing()?;
        let (title, (clip, item)) = title_of(p, target)?;
        let canvas = if canvas.0 > 0 && canvas.1 > 0 {
            canvas
        } else {
            let seq = (item != 0).then(|| p.track_sequence(p.item(item).ok()?.0.id).ok()).flatten();
            seq.and_then(|s| p.sequence(s).ok()?.format().size).unwrap_or(DEFAULT_CANVAS)
        };
        let l = title::layout(&title, canvas).map_err(|e| anyhow!("{e}"))?;
        Ok(serde_json::json!({
            "title": title.to_json(),
            "canvas": [canvas.0, canvas.1],
            "layout": {"block": l.block, "box": l.backing, "anchor": l.anchor, "carets": l.carets, "lines": l.lines, "family": l.family},
            "clip": clip,
            "item": item,
        }))
    }

    /// SetTransition: one on the cut nearest `at` on each track, or none, as one step.
    fn set_transition(&mut self, t: &v1::SetTransition) -> Result<(u64, String)> {
        use timeline::transition::{Align, Curve, Kind, Spec, TRANSITION, TRANSITION_OUT};
        ensure!(!t.tracks.is_empty(), tx!("SetTransition needs tracks"));
        let curve = if t.curve.is_empty() { Curve::EqualPower } else { Curve::parse(&t.curve).ok_or_else(|| anyhow!(tx!("no curve {curve:?}: equal_power or linear", curve = t.curve)))? };
        let kind = if t.kind.is_empty() { Kind::Dissolve } else { Kind::parse(&t.kind).ok_or_else(|| anyhow!(tx!("no transition kind {kind:?}", kind = t.kind)))? };
        let align = if t.align.is_empty() { Align::Centre } else { Align::parse(&t.align).ok_or_else(|| anyhow!(tx!("no alignment {align:?}: centre, start or end", align = t.align)))? };
        ensure!(t.remove || t.frames > 0, tx!("a transition needs a length in frames"));
        let p = self.editing.playing()?;
        let mut sequence = None;
        let mut changes = Vec::new();
        let mut cuts = Vec::new();
        for &id in &t.tracks {
            let track = p.track(id)?;
            let sound = track.kind == timeline::TrackKind::Audio;
            ensure!(t.remove || !sound || kind == Kind::Dissolve, tx!("{name}: a sound track takes dissolves, not {kind}", name = track.name, kind = kind.name().replace('_', " ")));
            let seq = p.track_sequence(id)?;
            ensure!(*sequence.get_or_insert(seq) == seq, tx!("the tracks must be on one sequence"));
            // The edit nearest `at`: a cut (an item starting where the one before it ends),
            // or an item's start or end with nothing against it. Each as (where, the item
            // holding it, its property, the item it comes from, alignment): one at an edge
            // plays inside its item, so its alignment is that edge's.
            let items = &track.items;
            let mut edits = Vec::new();
            for (i, item) in items.iter().enumerate() {
                match i.checked_sub(1).map(|b| &items[b]).filter(|b| b.end() == item.start) {
                    Some(b) => edits.push((item.start, item.id, TRANSITION, b.id, align)),
                    None => edits.push((item.start, item.id, TRANSITION, 0, Align::Start)),
                }
                if items.get(i + 1).is_none_or(|n| n.start != item.end()) {
                    edits.push((item.end(), item.id, TRANSITION_OUT, 0, Align::End));
                }
            }
            let &(_, to, key, from, align) = edits.iter().min_by_key(|e| (e.0 - t.at).abs()).ok_or_else(|| anyhow!(tx!("{name} has nothing on it", name = track.name)))?;
            // A curve is a sound dissolve's: picture keeps none.
            let curve = if sound { curve } else { Curve::EqualPower };
            let value = (!t.remove).then(|| Spec { kind, frames: t.frames, align, from, curve }.to_value());
            changes.push(timeline::Change::SetProp { target: to, key: key.into(), value });
            cuts.push((to, if from != 0 { "" } else if key == TRANSITION { "start" } else { "end" }));
        }
        let label = if !t.label.is_empty() { t.label.clone() } else if t.remove { text::tr(tx_later!("remove transition")) } else { tx!("{kind} transition", kind = kind.name().replace('_', " ")).shown() };
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        let items: Vec<u64> = cuts.iter().map(|c| c.0).collect();
        let rows = if t.remove { Vec::new() } else { self.transitions(sequence.expect("a track"), Some(&items), false)?.0 };
        // Only the edits set: an item may have another at its other edge.
        let rows = rows.into_iter().filter(|r| cuts.iter().any(|c| r["item"] == c.0 && r["edge"] == c.1)).collect();
        Ok((0, serde_json::Value::Array(rows).to_string()))
    }

    /// GetTransitions' rows for a sequence (only those at the cuts before `items`).
    /// GetSteps' answer: this person's steps, each with what it wrote by name and who
    /// else holds any of it now.
    fn steps(&mut self, limit: usize, sequence: u64) -> Result<serde_json::Value> {
        use timeline::units::Unit;
        let (head, steps) = self.editing.steps(if limit == 0 { 200 } else { limit })?;
        let held: HashMap<u64, String> = self.lock.holds.iter().filter(|h| !h.ours).map(|h| (h.id, h.user.clone())).collect();
        let rows: Vec<serde_json::Value> = steps
            .iter()
            .filter(|s| sequence == 0 || s.units.contains(&Unit::Sequence(sequence)))
            .map(|s| {
                let touched: Vec<serde_json::Value> = s
                    .units
                    .iter()
                    .map(|u| match u {
                        Unit::Project => serde_json::json!({"id": 0, "kind": "project", "name": ""}),
                        Unit::Bin(id) => serde_json::json!({"id": id, "kind": "bin", "name": self.editing.unit_name(*u)}),
                        Unit::Sequence(id) => serde_json::json!({"id": id, "kind": "sequence", "name": self.editing.unit_name(*u)}),
                    })
                    .collect();
                let held_by = s.units.iter().find_map(|u| match u {
                    Unit::Bin(id) | Unit::Sequence(id) => held.get(id).cloned(),
                    Unit::Project => None,
                });
                serde_json::json!({"n": s.n, "label": s.label, "at": s.at, "made": s.made, "touched": touched, "held_by": held_by.unwrap_or_default()})
            })
            .collect();
        Ok(serde_json::json!({"head": head, "steps": rows}))
    }

    /// GetMarkers' answer for a sequence or a clip.
    fn markers(&mut self, sequence: u64, clip: u64) -> Result<serde_json::Value> {
        let p = self.editing.playing()?;
        Ok(match (sequence, clip) {
            (0, 0) => bail!(tx!("GetMarkers needs a sequence or a clip")),
            (0, c) => serde_json::json!({ "markers": p.markers_of_clip(c)?, "pair": null }),
            (s, _) => serde_json::json!({ "markers": p.sequence_markers(s)?, "pair": p.relative_sync(s) }),
        })
    }

    /// GetTransitions' rows for a sequence (only those at the cuts before `items`), and
    /// how many sound files were still being opened aside. `so_far`: those are not
    /// waited for, the transitions against them left out (a reel's first opening over
    /// shared storage held the engine nine seconds here, the shell with it).
    fn transitions(&mut self, sequence: u64, items: Option<&[u64]>, so_far: bool) -> Result<(Vec<serde_json::Value>, usize)> {
        ensure!(sequence != 0, tx!("GetTransitions needs a sequence"));
        let opening = if so_far { self.media.opening_left() } else { 0 };
        let p = self.editing.playing()?;
        let seq = p.sequence(sequence)?;
        self.media.leave_opening = so_far;
        let playing = playback::playing_transitions(p, seq, seq.format().size.unwrap_or(DEFAULT_CANVAS), &mut self.media);
        self.media.leave_opening = false;
        let rows = playing
            .into_iter()
            .filter(|t| items.is_none_or(|i| i.contains(&t.item)))
            .map(|t| {
                let edge = match t.edge {
                    None => "",
                    Some(playback::Edge::Start) => "start",
                    Some(playback::Edge::End) => "end",
                };
                serde_json::json!({"track": t.track, "item": t.item, "from": t.asked.from, "cut": t.cut, "edge": edge, "kind": t.asked.kind.name(),
                                   "align": t.asked.align.name(), "curve": t.asked.curve.name(), "frames": t.asked.frames, "before": t.before, "after": t.after,
                                   "shortened": t.before + t.after < t.asked.frames})
            })
            .collect();
        Ok((rows, opening))
    }

    /// StopEngine: unfinished work canceled, the project closed, then the process exits
    /// once the reply has had time to go.
    fn stop_engine(&mut self) -> Result<(u64, String)> {
        crate::server::stop_listening();
        crate::shared_out::stop_listening();
        self.editing.written();
        crate::locks::leave(&self.editing.holding);
        let ingest = self.ingester.cancel(None, &[]).unwrap_or(0);
        self.maker.cancel(&[]);
        let renders = self.renderer.jobs().into_iter().filter(|j| self.renderer.cancel(j.id).is_ok()).count();
        self.editing.close_for_good();
        // The monitors let go first, as when the engine ends of itself.
        self.session = None;
        self.parked.session = None;
        let _ = self.render.send(RenderMsg::Stop);
        let _ = self.parked.render.send(RenderMsg::Stop);
        // The window loop is not told to quit: main returning would end the process
        // the ordinary way, through the GPU driver's exit handlers, which took seconds.
        eprintln!("editbrain engine: stopping (asked to); canceled {ingest} ingest, {renders} renders");
        let monitors = [self.status.clone(), self.parked.status.clone()];
        std::thread::spawn(move || {
            // The reply has 300 ms to go; the monitors as long as 3 s to finish their
            // drawing and let their windows go, so the driver has nothing to clear up.
            let t0 = std::time::Instant::now();
            std::thread::sleep(std::time::Duration::from_millis(300));
            while !monitors.iter().all(|m| m.lock().unwrap().stopped) && t0.elapsed() < std::time::Duration::from_secs(3) {
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
            // As main does when the engine ends of itself: each shared catalog written here
            // published, so the other machines see what was ingested last.
            ingest::catalog::publish_all();
            // Ended as the kernel ends a killed process: the project is closed and saved
            // already, and the GPU driver's own exit handlers were once seen to hang
            // with a monitor's queue still busy.
            platform::process::exit_now(0)
        });
        Ok((0, serde_json::json!({"cancelled": {"ingest": ingest, "renders": renders}}).to_string()))
    }

    /// RemoveLibrary: an empty library's folder into the Trash, forgotten.
    fn remove_library(&mut self, r: &v1::RemoveLibrary) -> Result<(u64, String)> {
        let id = crate::libraries::id(&r.library)?;
        let dir = crate::libraries::dir(&id)?;
        let g = crate::libraries::glance(&dir).ok_or_else(|| anyhow!(tx!("no library in {dir}", dir = dir.display())))?;
        ensure!(g.files == 0, if g.files == 1 { tx!("it still holds {files} file: move them to the Trash first", files = g.files) } else { tx!("it still holds {files} files: move them to the Trash first", files = g.files) });
        let busy = self.ingester.jobs().into_iter().any(|j| (j.state == "queued" || j.state == "running") && crate::libraries::id(&j.library).ok().as_deref() == Some(id.as_str()));
        ensure!(!busy, tx!("files are being ingested into it"));
        let to = crate::trash::put(&dir)?;
        crate::libraries::forget(&id);
        Ok((0, serde_json::json!({"trashed": to.display().to_string()}).to_string()))
    }

    /// A library's parts (from any part's id or folder), every one of them there; and the
    /// projects listed that use it, as GetLibraries with uses says them.
    fn library_and_users(&self, library: &str) -> Result<(String, Vec<crate::libraries::Part>, Vec<serde_json::Value>)> {
        let whole = crate::libraries::library_of(library)?;
        let parts = crate::libraries::parts_of(&whole);
        ensure!(!parts.is_empty(), tx!("no library {library:?}"));
        if let Some(away) = parts.iter().find(|p| !p.online) {
            bail!(tx!("its part {dir} is not there now: connect its drive first", dir = away.dir.display()));
        }
        let projects = self.projects()?;
        let ids: std::collections::BTreeSet<&str> = parts.iter().map(|p| p.id.as_str()).collect();
        let users = libraries_info(Some(&projects))
            .as_array()
            .into_iter()
            .flatten()
            .filter(|row| row["id"].as_str().is_some_and(|i| ids.contains(i)))
            .flat_map(|row| row["used_by"].as_array().cloned().unwrap_or_default())
            .collect();
        Ok((whole, parts, users))
    }

    /// AdoptLibrary: a library (all its parts) the open project's own from now on.
    fn adopt_library(&mut self, a: &v1::AdoptLibrary) -> Result<(u64, String)> {
        let (path, uid) = (self.editing.path().map(Path::to_path_buf), self.editing.uid());
        let (Some(path), Some(uid)) = (path, uid) else { bail!(tx!("no project is open: open the project to give it this library")) };
        let (whole, parts, users) = self.library_and_users(&a.library)?;
        let open = path.display().to_string();
        // Refused only while it is another project's own, as GetProjectsAndLibraries says
        // it (of the libraries made for a project, the one it ingests into): one made for a
        // project but not its own is free to adopt.
        if users.iter().any(|u| u["own"] == true && u["path"].as_str() != Some(open.as_str())) {
            let listed = self.projects()?;
            let said = project_media::projects_and_libraries(&listed, &libraries_info(Some(&listed)), self.own_library().as_deref());
            if let Some(other) = said["projects"].as_array().into_iter().flatten().find(|p| p["path"].as_str() != Some(open.as_str()) && p["library"]["id"].as_str() == Some(whole.as_str())) {
                bail!(match other["name"].as_str() { Some(project) => tx!("it is {project}'s own library: open that project to use it, or move that project to the Trash first"), None => tx!("it is another project's own library: open that project to use it, or move that project to the Trash first") });
            }
        }
        let name = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        for p in &parts {
            let cat = Catalog::open(&p.dir)?;
            cat.put_info("project_id", &uid)?;
            cat.put_info("project_name", &name)?;
            cat.put_info(OWN_OF, &uid)?;
        }
        let was = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).filter(|w| *w != whole);
        self.editing.set_view_value(PROJECT_VIEW, PROJECT_LIBRARY, serde_json::json!(whole))?;
        self.about_due.insert(whole.clone());
        if let Some(w) = &was {
            self.about_due.insert(w.clone());
        }
        Ok((0, serde_json::json!({"library": whole, "was": was}).to_string()))
    }

    /// MoveMedia: media into another library, every project using it relinked.
    fn move_media(&mut self, m: &v1::MoveMedia) -> Result<(u64, String)> {
        use serde_json::{Value, json};
        ensure!(!m.keys.is_empty(), tx!("MoveMedia needs media keys"));
        let mut refused: Vec<String> = Vec::new();
        // Where they go: this machine's own part of the library.
        let whole = if m.library.is_empty() {
            self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).ok_or_else(|| anyhow!(tx!("the open project has no library yet: name one")))?
        } else {
            crate::libraries::library_of(&m.library)?
        };
        if let Err(e) = crate::media_moves::check_free(&whole) {
            refused.push(format!("{e:#}"));
        }
        if let Some(p) = crate::libraries::parts_of(&whole).into_iter().find(|p| p.online)
            && let Err(e) = crate::media_moves::may_write(&p.dir)
        {
            refused.push(format!("{e:#}"));
        }
        let mut from = Vec::new();
        for key in &m.keys {
            let (dir, id) = playback::locate_key(key)?;
            if let Err(e) = crate::media_moves::may_write(&dir) {
                refused.push(format!("{e:#}"));
            }
            if let Ok(l) = crate::libraries::library_of(&dir.to_string_lossy())
                && let Err(e) = crate::media_moves::check_free(&l)
            {
                refused.push(format!("{e:#}"));
            }
            let name = Catalog::open(&dir)?.file(id).with_context(|| tx!("no media {key}"))?.path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            if crate::libraries::library_of(&dir.to_string_lossy()).ok().as_deref() == Some(whole.as_str()) {
                refused.push(format!("{name} is in that library already"));
            }
            if let Some(w) = ingest::catalog::written_elsewhere(&dir) {
                refused.push(format!("{name} is in a part {w} writes: move it there"));
            }
            from.push((key.clone(), dir, id, name));
        }
        let busy: Vec<String> = self.transcriber.jobs().into_iter().filter(|j| j.state == "queued" || j.state == "running").map(|j| j.key).collect();
        let ingesting: Vec<(String, i64)> = self.ingester.jobs().into_iter().filter(|j| j.state == "queued" || j.state == "running").map(|j| (j.library, j.media)).collect();
        for (key, dir, id, name) in &from {
            let canon = crate::libraries::canonical_or_given(key.clone());
            if busy.contains(&canon) {
                refused.push(format!("{name} is being transcribed"));
            }
            if ingesting.iter().any(|(l, mid)| Path::new(l) == dir && mid == id) {
                refused.push(format!("{name} is being ingested"));
            }
        }
        let (mut projects, held) = self.projects_using(&from.iter().map(|f| crate::libraries::canonical_or_given(f.0.clone())).collect::<Vec<_>>())?;
        refused.extend(held);
        let open = self.editing.path().map(Path::to_path_buf);
        if m.dry_run || !refused.is_empty() {
            let moved: Vec<Value> = from.iter().map(|f| json!({"from": f.0, "to": ""})).collect();
            let out = json!({"moved": moved, "projects": projects.values().collect::<Vec<_>>(), "refused": refused});
            if m.dry_run {
                return Ok((0, out.to_string()));
            }
            return Err(crate::editing::Refused(refused.join("; ")).into());
        }
        // Every bin read before anything moves (it waits for them, read in the background).
        self.editing.need_all_bins()?;
        let need: u64 = from.iter().filter_map(|(_, dir, id, _)| Catalog::open(dir).ok()?.file(*id).ok()).filter_map(|f| std::fs::metadata(&f.path).ok()).map(|m| m.len()).sum();
        let to_dir = if open.is_some() && self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).as_deref() == Some(whole.as_str()) {
            self.project_library("", need)?
        } else {
            self.own_part(&whole, &self.library_name(&whole), need)?
        };
        let to_cat = Catalog::open(&to_dir)?;
        let to_id = to_cat.id()?;
        let mut moved = Vec::new();
        for (key, dir, id, _) in &from {
            let src = Catalog::open(dir)?;
            let new = to_cat.take_media(&src, *id)?;
            moved.push((crate::libraries::canonical_or_given(key.clone()), format!("{to_id}#{new}"), dir.clone(), *id));
        }
        let pairs: Vec<(String, String)> = moved.iter().map(|(f, t, ..)| (f.clone(), t.clone())).collect();
        self.editing.load_all()?;
        self.relink_everywhere(&pairs, &mut projects, if moved.len() == 1 { "Move a file to another library" } else { "Move files to another library" })?;
        self.leave_behind(&moved)?;
        self.about_due.insert(whole);
        let moved: Vec<Value> = moved.iter().map(|(f, t, ..)| json!({"from": f, "to": t})).collect();
        Ok((0, json!({"moved": moved, "projects": projects.values().collect::<Vec<_>>(), "refused": []}).to_string()))
    }

    /// Media moved to another library, out of the one it was in: each `(from key, to
    /// key, from's folder, from's id)` forgotten there with what was made from it, its
    /// file gone from that library's folder, and a note left of where it went.
    fn leave_behind(&mut self, moved: &[(String, String, PathBuf, i64)]) -> Result<()> {
        for (from_key, to_key, dir, id) in moved {
            let src = Catalog::open(dir)?;
            let f = src.file(*id)?;
            src.keep_forward(*id, to_key)?;
            src.forget_media(*id)?;
            let _ = std::fs::remove_file(dir.join("transcripts").join(format!("{id}.json")));
            if f.path.starts_with(dir) {
                let _ = std::fs::remove_file(&f.path);
                if let Some(a) = &f.alpha {
                    let _ = std::fs::remove_file(a);
                }
            }
            self.media.forget(from_key);
            self.thumbs.forget(from_key);
        }
        Ok(())
    }

    /// TakeInMedia: files put in a library's folder by hand, listed or taken in.
    /// A TakeInMedia dry run begun: the library found here, its folders looked through
    /// on a thread (finish_strays answers).
    fn start_strays(&mut self, t: &v1::TakeInMedia, id: u64, client: u64, reply: Option<Sender<v1::ServerMessage>>) {
        let library = if t.library.is_empty() {
            self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).ok_or_else(|| anyhow!(tx!("the open project has no library yet: name one")))
        } else {
            Ok(t.library.clone())
        };
        let library = match library {
            Ok(l) => l,
            Err(e) => return self.answer(reply, client, id, "TakeInMedia", Err(e)),
        };
        let (tx, rx) = std::sync::mpsc::channel();
        let (paths, asked) = (t.paths.clone(), t.library.clone());
        let started = std::thread::Builder::new().name("library strays".into()).spawn(move || {
            let found = (|| {
                let whole = crate::libraries::library_of(&library)?;
                let parts = crate::libraries::parts_of(&whole);
                ensure!(!parts.is_empty(), tx!("no library {asked:?}"));
                stray_files(&parts, &paths)
            })();
            let _ = tx.send(found);
        });
        match started {
            Ok(_) => self.stray_asks.push(StrayAsk { rx, id, client, reply }),
            Err(e) => self.answer(reply, client, id, "TakeInMedia", Err(e.into())),
        }
    }

    /// Dry runs whose folders have been looked through: what uses the media that moved
    /// asked here, and each answered.
    fn finish_strays(&mut self) {
        let mut k = 0;
        while k < self.stray_asks.len() {
            let got = match self.stray_asks[k].rx.try_recv() {
                Ok(r) => r,
                Err(std::sync::mpsc::TryRecvError::Empty) => {
                    k += 1;
                    continue;
                }
                Err(std::sync::mpsc::TryRecvError::Disconnected) => Err(anyhow!(tx!("the library's folders were not looked through"))),
            };
            let a = self.stray_asks.remove(k);
            let out = got.and_then(|files| self.dry_take_in(files));
            self.answer(a.reply, a.client, a.id, "TakeInMedia", out);
        }
    }

    /// A TakeInMedia dry run's answer from the files found: which projects use what moved,
    /// and what one open elsewhere refuses.
    fn dry_take_in(&mut self, mut files: Vec<(PathBuf, PathBuf, serde_json::Value)>) -> Result<(u64, String)> {
        use serde_json::{Value, json};
        let moved_keys: Vec<String> = files.iter().filter(|f| f.2["moved"] == true).filter_map(|f| f.2["from"].as_str().map(str::to_owned)).collect();
        let (projects, held) = if moved_keys.is_empty() { Default::default() } else { self.projects_using(&moved_keys)? };
        if !held.is_empty() {
            for f in files.iter_mut().filter(|f| f.2["moved"] == true && f.2["refused"].is_null()) {
                f.2["refused"] = json!(held.join("; "));
            }
        }
        let rows: Vec<&Value> = files.iter().map(|f| &f.2).collect();
        Ok((0, json!({"files": rows, "projects": projects.values().collect::<Vec<_>>()}).to_string()))
    }

    fn take_in_media(&mut self, t: &v1::TakeInMedia) -> Result<(u64, String)> {
        use serde_json::{Value, json};
        let whole = if t.library.is_empty() {
            self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).ok_or_else(|| anyhow!(tx!("the open project has no library yet: name one")))?
        } else {
            crate::libraries::library_of(&t.library)?
        };
        let parts = crate::libraries::parts_of(&whole);
        ensure!(!parts.is_empty(), tx!("no library {library:?}", library = t.library));
        if !t.dry_run {
            crate::media_moves::check_free(&whole)?;
            for p in parts.iter().filter(|p| p.online) {
                crate::media_moves::may_write(&p.dir)?;
            }
        }
        let mut files = stray_files(&parts, &t.paths)?;
        let moved_keys: Vec<String> = files.iter().filter(|f| f.2["moved"] == true).filter_map(|f| f.2["from"].as_str().map(str::to_owned)).collect();
        let (mut projects, held) = if moved_keys.is_empty() { Default::default() } else { self.projects_using(&moved_keys)? };
        if !held.is_empty() {
            for f in files.iter_mut().filter(|f| f.2["moved"] == true && f.2["refused"].is_null()) {
                f.2["refused"] = json!(held.join("; "));
            }
        }
        if t.dry_run {
            let rows: Vec<&Value> = files.iter().map(|f| &f.2).collect();
            return Ok((0, json!({"files": rows, "projects": projects.values().collect::<Vec<_>>()}).to_string()));
        }
        if files.iter().any(|f| f.2["moved"] == true && f.2["refused"].is_null()) {
            self.editing.need_all_bins()?;
        }
        let mut moved = Vec::new();
        let mut strays: std::collections::BTreeMap<PathBuf, Vec<PathBuf>> = std::collections::BTreeMap::new();
        for (dir, path, row) in files.iter_mut().filter(|f| f.2["refused"].is_null()) {
            if let Some(from) = row["from"].as_str().filter(|k| !k.is_empty()).map(str::to_owned) {
                let (odir, oid) = playback::locate_key(&from)?;
                let cat = Catalog::open(dir)?;
                let new = cat.take_media_at(&Catalog::open(&odir)?, oid, Some(path))?;
                let to = format!("{}#{new}", cat.id()?);
                row["to"] = json!(to);
                if row["moved"] == true {
                    moved.push((crate::libraries::canonical_or_given(from), to, odir, oid));
                }
            } else {
                strays.entry(dir.clone()).or_default().push(path.clone());
            }
        }
        // Those from nowhere else ingested where they are, each part's in one go (one
        // file at a time held the engine while 97 were taken in on the NAS).
        for (dir, paths) in strays {
            let jobs = self.ingester.add_strays(&dir, &paths)?;
            for (_, path, row) in files.iter_mut().filter(|f| f.0 == dir && f.2["refused"].is_null()) {
                let real = platform::paths::canonical(&path).unwrap_or_else(|_| path.clone());
                if let Some(j) = jobs.iter().find(|j| Path::new(&j.source) == real || Path::new(&j.source) == path.as_path()) {
                    row["job"] = json!(j.job);
                }
            }
        }
        if !moved.is_empty() {
            let pairs: Vec<(String, String)> = moved.iter().map(|(f, t, ..)| (f.clone(), t.clone())).collect();
            self.editing.load_all()?;
            self.relink_everywhere(&pairs, &mut projects, "Take in media moved here by hand")?;
            self.leave_behind(&moved)?;
        }
        self.about_due.insert(whole);
        let rows: Vec<&Value> = files.iter().map(|f| &f.2).collect();
        Ok((0, json!({"files": rows, "projects": projects.values().collect::<Vec<_>>()}).to_string()))
    }

    /// Every project found (GetProjects) using any of media `keys`, by path ({"name",
    /// "path", "open", "clips": 0, "items": 0}), and why each open elsewhere refuses.
    fn projects_using(&self, keys: &[String]) -> Result<(std::collections::BTreeMap<String, serde_json::Value>, Vec<String>)> {
        use serde_json::json;
        let open = self.editing.path().map(Path::to_path_buf);
        let uses = self.media_use(keys)?;
        let mut projects = std::collections::BTreeMap::new();
        for rows in uses.as_object().into_iter().flat_map(|o| o.values()) {
            for u in rows.as_array().into_iter().flatten() {
                let Some(path) = u["path"].as_str() else { continue };
                projects.entry(path.to_string()).or_insert_with(|| json!({"name": u["name"], "path": path, "open": open.as_deref() == Some(Path::new(path)), "clips": 0, "items": 0}));
            }
        }
        let mut refused = Vec::new();
        for (path, p) in &projects {
            if p["open"] == true {
                continue;
            }
            if let Some(h) = crate::locks::all(Path::new(path)).into_iter().find_map(|(_, _, st)| match st {
                crate::locks::State::Held { holder, .. } => Some(holder),
                _ => None,
            }) {
                refused.push(format!("{} is open on {}: move it once it's closed there", p["name"].as_str().unwrap_or(path), h.said()));
            }
        }
        // A project whose list of media can't be read may use these too, and would be
        // left playing media that has gone.
        refused.extend(projects_unread(&self.projects()?, None));
        Ok((projects, refused))
    }

    /// Every project in `projects` (from projects_using) made to play each `(from, to)`
    /// media key pair's `to`: the open one as one undo step labeled `label`, the rest in
    /// their files, each held while it changes. Counts what changed into `projects`.
    fn relink_everywhere(&mut self, pairs: &[(String, String)], projects: &mut std::collections::BTreeMap<String, serde_json::Value>, label: &str) -> Result<()> {
        self.relink_everywhere_with(pairs, projects, label, &relink_changes)
    }

    /// As relink_everywhere, each project's changes for a pair made by `make`.
    #[allow(clippy::type_complexity)]
    fn relink_everywhere_with(
        &mut self,
        pairs: &[(String, String)],
        projects: &mut std::collections::BTreeMap<String, serde_json::Value>,
        label: &str,
        make: &dyn Fn(&timeline::Project, &str, &str) -> Result<(Vec<timeline::Change>, usize, usize)>,
    ) -> Result<()> {
        use serde_json::json;
        let count = |p: &mut serde_json::Value, clips: usize, items: usize| {
            p["clips"] = json!(p["clips"].as_u64().unwrap_or(0) + clips as u64);
            p["items"] = json!(p["items"].as_u64().unwrap_or(0) + items as u64);
        };
        if let Some(open) = self.editing.path().map(|o| o.to_string_lossy().into_owned()) {
            let mut changes = Vec::new();
            for (from, to) in pairs {
                let (c, clips, items) = make(self.editing.model()?, from, to)?;
                if let Some(p) = projects.get_mut(&open) {
                    count(p, clips, items);
                }
                changes.extend(c);
            }
            if !changes.is_empty() {
                let apply = v1::ApplyChanges { label: label.into(), changes_json: serde_json::to_string(&changes)? };
                self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
            }
        }
        for (path, p) in projects.iter_mut() {
            if p["open"] == true {
                continue;
            }
            // Held while it is changed, so nobody opens it half relinked.
            let lock = crate::locks::file(Path::new(path));
            crate::locks::take(&lock, false).with_context(|| tx!("{path} was opened meanwhile"))?;
            let _held = scopeguard(|| crate::locks::release(&lock));
            let mut doc = project::Document::open(Path::new(path)).with_context(|| tx!("opening {path} to relink it"))?;
            let mut changes = Vec::new();
            for (from, to) in pairs {
                let (c, clips, items) = make(doc.project(), from, to)?;
                count(p, clips, items);
                changes.extend(c);
            }
            if !changes.is_empty() {
                doc.apply(label, &changes)?;
                doc.save()?;
            }
        }
        Ok(())
    }

    // The media tool's moves, keeping and deleting (docs/media-tool.md; media_moves).

    /// MoveLibraryPart: a part to another drive, in the background.
    fn move_library_part(&mut self, m: &v1::MoveLibraryPart) -> Result<(u64, String)> {
        use serde_json::json;
        let id = crate::libraries::id(&m.part)?;
        let from = crate::libraries::dir(&id)?;
        let whole = crate::libraries::library_of(&id)?;
        let root = ingest::locations::get().get(&m.location).cloned().ok_or_else(|| anyhow!(tx!("no media location {location:?} on this machine", location = m.location)))?;
        let files = crate::media_moves::files_of(&from)?;
        let bytes: u64 = files.iter().map(|f| f.1).sum();
        let to = crate::media_moves::destination(&from, &root);
        let free = crate::storage::free_bytes(&root).unwrap_or(0);
        let mut refused = Vec::new();
        let mut why = |r: Result<()>| {
            if let Err(e) = r {
                refused.push(format!("{e:#}"));
            }
        };
        why(crate::media_moves::may_write(&from));
        why(crate::media_moves::may_write(&root));
        why(crate::media_moves::check_free(&whole));
        if platform::paths::starts_with(&from, &root) && from.parent() == Some(root.as_path()) {
            refused.push(format!("it is on {} already", m.location));
        }
        if let Some(w) = ingest::catalog::written_elsewhere(&from) {
            refused.push(format!("{w} writes this part: move it there, or with its say"));
        }
        if crate::media_moves::moving(&id) {
            refused.push("it is being moved now".into());
        }
        if self.ingester.jobs().into_iter().any(|j| (j.state == "queued" || j.state == "running") && Path::new(&j.library) == from) {
            refused.push("files are being ingested into it: move it once that's done".into());
        }
        // What a journal there has checked already needn't fit again.
        let need = bytes.saturating_sub(if to.exists() { crate::media_moves::files_of(&to)?.iter().map(|f| f.1).sum() } else { 0 });
        if need > free {
            refused.push(format!("{} has {} free, {} needed", m.location, crate::media_moves::size_text(free), crate::media_moves::size_text(need)));
        }
        let seconds = need as f64 / 150e6; // a guess: 150 MB/s, a NAS over 10GbE reading and writing at once
        let out = |job: u64, refused: &[String]| {
            json!({"job": job, "from": from.display().to_string(), "to": to.display().to_string(), "files": files.len(), "bytes": bytes, "free": free, "seconds": seconds.round(), "refused": refused}).to_string()
        };
        if m.dry_run {
            return Ok((0, out(0, &refused)));
        }
        if !refused.is_empty() {
            return Err(crate::editing::Refused(refused.join("; ")).into());
        }
        let hold = crate::media_moves::MediaHold::take(&whole, "moved")?;
        let job = crate::media_moves::start(&id, &whole, &from, &to, hold)?;
        Ok((0, out(job, &[])))
    }

    /// GetProjectBack and BringProjectBack: what the travel copy read would bring into
    /// the open project, or (`bring`) bringing it.
    fn project_back(&mut self, path: Option<&Path>, bring: bool, renders: bool) -> Result<(u64, String)> {
        use serde_json::json;
        let Some(r) = crate::project_back::of(path) else {
            ensure!(!bring, tx!("read it first (ReadProjectBack)"));
            return Ok((0, json!({"state": "none"}).to_string()));
        };
        let (path, state, note, uid, away, parts, left) = {
            let g = r.lock().unwrap();
            (g.path.clone(), g.state.clone(), g.note.clone(), g.uid.clone(), g.away.clone(), g.parts.clone(), g.left.clone())
        };
        let mut out = json!({"path": path.display().to_string(), "state": state, "note": note});
        let Some(away) = away else {
            ensure!(!bring, tx!("{path} is not read yet", path = path.display()));
            return Ok((0, out.to_string()));
        };
        if self.editing.uid().as_deref() != Some(uid.as_str()) {
            let said = format!("{} is not a copy of the open project", path.display());
            ensure!(!bring, "{said}");
            out["state"] = json!("failed");
            out["note"] = json!(said);
            return Ok((0, out.to_string()));
        }
        let from = path.parent().and_then(|p| p.file_name()).map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        let mark = timeline::Value::Map(
            [("at".to_string(), timeline::Value::Text(crate::about::date(crate::media_moves::chrono_now()))), ("from".to_string(), timeline::Value::Text(from))].into_iter().collect(),
        );
        // Renders made away by a project with no library of its own are beside the travel
        // project: those the folder beside this one lacks.
        let beside = match (self.own_library(), self.editing.path().and_then(|p| Some((p.parent()?.to_path_buf(), p.file_stem()?.to_string_lossy().into_owned())))) {
            (None, Some((home, stem))) if path.parent().is_some_and(|p| p != home) => {
                let folder = format!("{} Renders", ingest::names::file_stem(&stem, "project"));
                crate::project_copies::plan_renders_home(&path.parent().unwrap_or(Path::new("")).join(&folder), &home.join(&folder)).ok().flatten().map(|p| (stem, p))
            }
            _ => None,
        };
        if bring {
            // With nothing to bring, only the renders come.
            let mut report = self.editing.bring_back(&away, mark.clone(), false)?;
            if report["nothing"].as_bool() != Some(true) {
                report = self.editing.bring_back(&away, mark, true)?;
            }
            if renders && let Some((name, plan)) = beside {
                report["renders_job"] = json!(crate::project_copies::start_renders_home(&name, plan)?);
            }
            crate::project_back::done();
            return Ok((0, report.to_string()));
        }
        let report = self.editing.bring_back(&away, mark, false)?;
        out["report"] = report;
        if let Some((_, plan)) = &beside {
            out["renders_beside"] = json!({"folder": plan.from.display().to_string(), "to": plan.to.display().to_string(), "files": plan.files.len(), "bytes": plan.rendered});
        }
        // The parts made away: those its new clips play from, and those the library has
        // now on the copy's drive that it did not have as the copy left (renders made
        // away are in one, with or without media).
        let mut parts = parts;
        if let (Some(left), Some(library)) = (&left, self.own_library()) {
            let drive = ingest::locations::mount_of(&path).map(|m| m.0);
            for p in crate::libraries::parts_of(&library) {
                // One made away by opening the project there, with nothing in it, is not said.
                let holds = || ingest::catalog::read_kept(&p.dir).is_ok_and(|k| !k.is_empty()) || crate::media_moves::files_of(&p.dir.join(crate::renders::RENDERS)).is_ok_and(|f| !f.is_empty());
                if p.online && !left.contains(&p.id) && !parts.contains(&p.id) && !crate::libraries::is_copy(&p.dir) && ingest::locations::mount_of(&p.dir).map(|m| m.0) == drive && holds() {
                    parts.push(p.id);
                }
            }
        }
        out["media"] = parts
            .iter()
            .map(|p| {
                let dir = crate::libraries::dir(p).ok();
                let files = dir.as_ref().and_then(|d| ingest::catalog::read_kept(d).ok()).map_or(0, |k| k.len());
                let renders: u64 = dir.as_ref().and_then(|d| crate::media_moves::files_of(&d.join(crate::renders::RENDERS)).ok()).map_or(0, |f| f.iter().map(|f| f.1).sum());
                json!({"part": p, "folder": dir.map(|d| d.display().to_string()), "files": files, "renders": renders})
            })
            .collect();
        Ok((0, out.to_string()))
    }

    /// CopyProjectOut: the open project to another drive, with its media or without.
    fn copy_project_out(&mut self, m: &v1::CopyProjectOut) -> Result<(u64, String)> {
        use serde_json::json;
        let path = self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open")))?.to_path_buf();
        let to = PathBuf::from(&m.to);
        ensure!(to.is_absolute() && to.is_dir(), tx!("{to} is not a folder here", to = to.display()));
        let to = platform::paths::canonical(&to).unwrap_or(to);
        let project_to = to.join(path.file_name().ok_or_else(|| anyhow!(tx!("the open project has no file name")))?);
        let name = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        let mut refused = Vec::new();
        if path.parent() == Some(to.as_path()) {
            refused.push("that is the folder the project is in".to_string());
        }
        if let Err(e) = crate::media_moves::may_write(&to) {
            refused.push(format!("{e:#}"));
        }
        if crate::project_copies::copying_to(&to) {
            refused.push("it is being copied there now".into());
        }
        // Every part of every library its media is in.
        let mut plans = Vec::new();
        let mut reading = false;
        if m.media {
            let keys = self.editing.summary_with(true).and_then(|s| s["media"].as_object().map(|o| o.keys().cloned().collect::<Vec<_>>())).unwrap_or_default();
            let mut libraries = std::collections::BTreeSet::new();
            for k in &keys {
                if let Some((lib, _)) = k.rsplit_once('#')
                    && !lib.starts_with("editbrain:")
                    && let Ok(whole) = crate::libraries::id(lib).and_then(|id| crate::libraries::library_of(&id))
                {
                    libraries.insert(whole);
                }
            }
            if let Some(own) = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned))
                && let Ok(whole) = crate::libraries::library_of(&own)
            {
                libraries.insert(whole);
            }
            // A travel copy takes the timeline renders only if asked; the project moving
            // takes everything.
            let renders = m.renders || !m.travel;
            // Only what is used: every sequence's cuts say what that is.
            let model = if m.used {
                match self.editing.load_all() {
                    Ok(_) => Some(used_by_media(self.editing.model()?)),
                    // A dry run doesn't wait: it says the bins are being read (and has
                    // them read), to be asked again.
                    Err(e) if m.dry_run && e.is::<crate::editing::NeedsAllBins>() => {
                        self.wait_for_bins(None, "Finding what the sequences use");
                        reading = true;
                        None
                    }
                    Err(e) => return Err(e),
                }
            } else {
                None
            };
            let mut taken = std::collections::BTreeMap::new();
            if reading {
                refused.push("its bins are still being read, to see what its sequences use".into());
                libraries.clear();
            }
            for whole in &libraries {
                for part in crate::libraries::parts_of(whole) {
                    if !part.online {
                        refused.push(format!("a part of its media is not connected ({})", part.dir.display()));
                        continue;
                    }
                    if platform::paths::starts_with(&to, &part.dir) {
                        refused.push(format!("{} is inside one of its libraries", to.display()));
                    }
                    // A part in that folder already. One made away (a copy brought up to
                    // date) is where it goes; a copy of a part, standing in while its home
                    // is away, can't be copied from itself.
                    if platform::paths::starts_with(&part.dir, &to) {
                        if crate::libraries::is_copy(&part.dir) {
                            refused.push(format!("its media is being used from {}, in that folder: connect the drive its library is at home on", part.dir.display()));
                        }
                        continue;
                    }
                    let into = crate::project_copies::part_folder(&part.dir, &to, &mut taken);
                    if into.join("catalog.db").exists() && ingest::catalog::read_id(&into).as_deref() != Some(part.id.as_str()) {
                        refused.push(format!("{} holds another library", into.display()));
                    }
                    plans.push(match &model {
                        Some(used) => {
                            let dir = part.dir.to_string_lossy().into_owned();
                            let none = Vec::new();
                            // A key names its part by id, or by its folder in a project from before parts had ids.
                            let by = |media: i64| used.get(&format!("{}#{media}", part.id)).or_else(|| used.get(&crate::libraries::key_at(&dir, media))).unwrap_or(&none).clone();
                            crate::project_copies::plan_part_used(&part.id, &part.dir, &into, m.handles as i64, renders, &by)?
                        }
                        None => crate::project_copies::plan_part(&part.id, &part.dir, &into, renders)?,
                    });
                }
            }
        }
        // A project with no library of its own keeps its renders beside its file: they
        // go beside the copy's, when renders go.
        let mut left_beside = 0u64;
        if m.media
            && !reading
            && let Some(dir) = path.parent()
        {
            let folder = format!("{} Renders", ingest::names::file_stem(&name, "project"));
            let take = m.renders || !m.travel;
            if let Some(p) = crate::project_copies::plan_renders_beside(&dir.join(&folder), &to.join(&folder), take)? {
                if take {
                    plans.push(p);
                } else {
                    left_beside = p.rendered;
                }
            }
        }
        // A copy begun there before carries on. A travel copy of this project there, made
        // before, is brought up to date: its project replaced with this one as it is now
        // (the one there to the trash), its media kept and only what is new or changed
        // copied; refused while it holds work not brought back. Any other project there
        // is in the way.
        let begun = plans.iter().any(|p| crate::project_copies::begun(&p.to));
        let mut update: Option<serde_json::Value> = None;
        if project_to.exists() && !(m.media && begun) {
            let before = project::bring_back::read_copied(&project_to).ok().filter(|(uid, c)| {
                m.travel && self.editing.uid().as_deref() == Some(uid.as_str()) && c.as_ref().is_some_and(|c| c["travel"].as_bool() == Some(true)) && project::bring_back::as_copied(&project_to).is_file()
            });
            match before {
                None => refused.push(format!("{} already exists", project_to.display())),
                Some((_, copied)) => {
                    let copied = copied.unwrap_or_default();
                    if let Err(e) = held_elsewhere(&project_to) {
                        refused.push(format!("{e:#}"));
                    }
                    // What was done in it since it left: read as Bring project back reads
                    // it (a dry run uses a read there is; the copy itself reads it afresh).
                    let mut read = crate::project_back::of(Some(&project_to)).filter(|_| m.dry_run);
                    if read.is_none() {
                        crate::project_back::start(&project_to)?;
                        read = crate::project_back::of(Some(&project_to));
                    }
                    let read = read.ok_or_else(|| anyhow!(tx!("{path} could not be read", path = project_to.display())))?;
                    let t0 = Instant::now();
                    while !m.dry_run && read.lock().unwrap().state == "reading" && t0.elapsed() < Duration::from_secs(600) {
                        std::thread::sleep(Duration::from_millis(20));
                    }
                    let (state, note, away) = {
                        let g = read.lock().unwrap();
                        (g.state.clone(), g.note.clone(), g.away.clone())
                    };
                    match (state.as_str(), away) {
                        ("reading", _) => {
                            reading = true;
                            refused.push("the travel copy there is still being read, to see that nothing made in it would be lost".into());
                        }
                        ("read", Some(away)) => {
                            let r = self.editing.bring_back(&away, timeline::Value::Null, false)?;
                            if r["nothing"].as_bool() != Some(true) {
                                let n = |k: &str| r[k].as_array().map_or(0, |a| a.len()) as u64;
                                let said: Vec<String> = [(n("versions"), "sequence changed", "sequences changed"), (n("sequences"), "sequence made", "sequences made"), (n("bins"), "bin made", "bins made"),
                                                         (r["clips"].as_u64().unwrap_or(0), "clip made", "clips made"), (r["changed"].as_u64().unwrap_or(0), "clip or bin changed", "clips and bins changed")]
                                    .iter().filter(|x| x.0 > 0).map(|x| format!("{} {}", x.0, if x.0 == 1 { x.1 } else { x.2 })).collect();
                                refused.push(format!("the travel copy there has work that was not brought back ({}): bring it back first (Bring project back…)", if said.is_empty() { "changes made away".to_string() } else { said.join(", ") }));
                            }
                        }
                        _ => refused.push(format!("the travel copy there can't be read ({note}), so what was made in it can't be told")),
                    }
                    update = Some(json!({"at": copied["at"], "by": copied["by"], "trip": copied["trip"].as_u64().unwrap_or(0) + 1}));
                }
            }
        }
        let bytes: u64 = plans.iter().map(crate::project_copies::PartPlan::bytes).sum();
        // What is there already, checked, is kept as it is.
        let (there_files, there) = if project_to.exists() { plans.iter().map(crate::project_copies::there).fold((0usize, 0u64), |a, t| (a.0 + t.0, a.1 + t.1)) } else { (0, 0) };
        let free = crate::storage::free_bytes(&to).unwrap_or(0);
        if bytes.saturating_sub(there) > free {
            refused.push(format!("{} has {} free, {} needed", to.display(), crate::media_moves::size_text(free), crate::media_moves::size_text(bytes.saturating_sub(there))));
        }
        let missing: usize = plans.iter().map(|p| p.missing.len()).sum();
        let out = |job: u64, refused: &[String]| {
            json!({"job": job, "project": project_to.display().to_string(),
                   "parts": plans.iter().map(|p| json!({"id": p.id, "from": p.from.display().to_string(), "to": p.to.display().to_string(), "files": p.count(), "bytes": p.bytes(),
                                                        "outside": p.outside.len() + p.missing.len(), "missing": p.missing.len(), "pieces": p.pieces.len(), "left_out": p.left_out})).collect::<Vec<_>>(),
                   "pieces": plans.iter().map(|p| p.pieces.len()).sum::<usize>(), "left_out": plans.iter().map(|p| p.left_out).sum::<usize>(),
                   "renders": plans.iter().map(|p| p.rendered).sum::<u64>() + left_beside,
                   "files": plans.iter().map(crate::project_copies::PartPlan::count).sum::<usize>(), "bytes": bytes, "there_files": there_files, "there_bytes": there, "update": update,
                   "free": free, "missing": missing, "refused": refused, "reading": reading,
                   "sample": plans.iter().find_map(crate::project_copies::PartPlan::biggest).map(|f| f.display().to_string())})
            .to_string()
        };
        if m.dry_run {
            return Ok((0, out(0, &refused)));
        }
        if !refused.is_empty() {
            return Err(crate::editing::Refused(refused.join("; ")).into());
        }
        let mut trip = 0u64;
        // Where what was put in the Trash went (said in the reply, as a project's trash says it).
        let mut trashed: Vec<String> = Vec::new();
        if let Some(u) = &update {
            // The project there, and how it left, to the trash: this one takes its place.
            let kept = project::bring_back::as_copied(&project_to);
            for at in [&project_to, &kept] {
                let mut all = vec![at.clone()];
                all.extend(["-wal", "-shm"].map(|ext| PathBuf::from(format!("{}{ext}", at.display()))));
                all.push(project::store::folder(at));
                for p in all.into_iter().filter(|p| p.exists()) {
                    let to = crate::trash::put(&p).with_context(|| tx!("putting {path} in the trash", path = p.display()))?;
                    trashed.push(to.display().to_string());
                }
            }
            let _ = std::fs::remove_file(crate::locks::file(&project_to));
            crate::project_back::done();
            trip = u["trip"].as_u64().unwrap_or(0);
        }
        if !project_to.exists() {
            self.editing.copy_to(&project_to)?;
            // A travel copy versions up its sequences as they are first changed away.
            let mut d = project::Document::open(&project_to)?;
            let me = crate::machine::this();
            // The parts its library has as it leaves: one it has when it is back and not
            // now was made away (ingested into, or rendered into), to be brought home.
            let left_parts: Vec<String> = self.own_library().map(|l| crate::libraries::parts_of(&l).into_iter().filter(|p| !platform::paths::starts_with(&p.dir, &to)).map(|p| p.id).collect()).unwrap_or_default();
            d.set_setting(COPIED, Some(json!({"from": path.display().to_string(), "by": format!("{} ({})", me.name, me.user), "at": crate::about::date(crate::media_moves::chrono_now()), "travel": m.travel, "media": m.media, "used": m.used, "handles": m.handles, "parts": left_parts, "trip": trip})))?;
            if m.travel {
                let originals: Vec<String> = d.sequence_units().into_iter().filter_map(|u| match u {
                    timeline::units::Unit::Sequence(id) => Some(id.to_string()),
                    _ => None,
                }).collect();
                d.set_setting(VERSION_UP, Some(json!({"on": true, "originals": originals})))?;
            }
            d.save()?;
            if m.travel {
                // The project as it left, beside the copy: what is brought back later is
                // what differs from this (project::bring_back).
                let kept = project::bring_back::as_copied(&project_to);
                if !kept.exists() {
                    std::fs::create_dir_all(kept.parent().unwrap_or(&to)).with_context(|| tx!("making {kept}", kept = kept.display()))?;
                    d.copy_to(&kept)?;
                }
            }
        }
        let mut v: serde_json::Value = serde_json::from_str(&out(0, &[]))?;
        v["trashed"] = json!(trashed);
        if plans.is_empty() {
            return Ok((0, v.to_string()));
        }
        let job = crate::project_copies::start(&name, &to, m.travel, plans)?;
        v["job"] = json!(job);
        Ok((0, v.to_string()))
    }

    /// Part moves done: what this engine had of the part forgotten, so it is found where it went.
    fn follow_moves(&mut self) {
        for (part, from, library) in crate::media_moves::take_finished() {
            self.media.forget_part(&part, &from);
            self.about_due.insert(library);
        }
        // A part now found elsewhere (its copy while the home is away, the home back):
        // what is open from where it was is let go of, to be opened where it is.
        for (part, was) in crate::libraries::take_moved() {
            if self.media.has_open_from(&was) {
                self.media.forget_part(&part, &was);
            }
        }
    }

    /// Who may delete library `whole`'s media: its owner, the owner of a project it
    /// belongs to, or anyone with one of those projects' passwords. Ok with a note (said
    /// in a dry run), or refused saying who may.
    fn may_delete(&self, whole: &str, password: &str) -> Result<String> {
        let me = crate::machine::this().user;
        let parts = crate::libraries::parts_of(whole);
        let info = parts.iter().find(|p| p.online).and_then(|p| crate::libraries::glance(&p.dir)).map(|g| g.info).unwrap_or_default();
        let mut owners: Vec<String> = info.get("owner").cloned().into_iter().collect();
        // The projects it belongs to: the one made for, and those a stock library is associated with.
        let mut paths: Vec<PathBuf> = Vec::new();
        if let Some(pid) = info.get("project_id") {
            let listed = self.projects()?;
            for p in listed["projects"].as_array().into_iter().flatten() {
                if p["summary"]["id"].as_str() == Some(pid.as_str())
                    && let Some(path) = p["path"].as_str()
                {
                    paths.push(path.into());
                }
            }
        }
        if let Some(list) = info.get("projects").and_then(|t| serde_json::from_str::<Vec<String>>(t).ok()) {
            paths.extend(list.into_iter().map(PathBuf::from));
        }
        let mut locked = false;
        for path in &paths {
            let (owner, policy) = if self.editing.path() == Some(path.as_path()) {
                (self.editing.setting(PROJECT_OWNER).cloned(), self.editing.setting(crate::ai_policy::POLICY).cloned().unwrap_or_default())
            } else {
                // One moved away or deleted since is passed over.
                if !path.is_file() {
                    continue;
                }
                // Read, not opened: opening takes the project as a writer would. One there
                // that can't be read may be locked by its production: refused, not passed.
                let read = |key: &str| project::read_setting(path, key).with_context(|| tx!("{path} couldn't be read to see who may delete its media", path = path.display()));
                (read(PROJECT_OWNER)?, read(crate::ai_policy::POLICY)?.filter(serde_json::Value::is_object).unwrap_or_else(|| serde_json::json!({})))
            };
            if let Some(o) = owner.as_ref().and_then(|o| o["name"].as_str()) {
                owners.push(o.to_string());
            }
            if crate::ai_policy::locked(&policy) {
                locked = true;
                if crate::ai_policy::opens(&policy, password) {
                    return Ok("the production's password given".into());
                }
            }
        }
        owners.sort();
        owners.dedup();
        if owners.iter().any(|o| o == &me) {
            return Ok(if locked { format!("you ({me}) own it") } else { format!("you ({me}) own it; no production password is set, so its owner's name alone protects it") });
        }
        if owners.is_empty() && !locked {
            return Ok("no owner is named for it and no production password is set: anyone may delete it".into());
        }
        let who = if owners.is_empty() { String::new() } else { format!("{} (its owner{})", owners.join(" or "), if owners.len() > 1 { "s" } else { "" }) };
        let pw = if locked { "the production's password" } else { "" };
        Err(crate::editing::Refused(format!("only {}{}{} may delete it", who, if !who.is_empty() && !pw.is_empty() { " or someone with " } else { "" }, pw)).into())
    }

    /// DeleteLeftBehind: the folder a part move left, into the Trash.
    fn delete_left_behind(&mut self, d: &v1::DeleteLeftBehind) -> Result<(u64, String)> {
        use serde_json::json;
        let path = PathBuf::from(&d.path);
        crate::media_moves::may_write(&path)?;
        let (note, files, bytes) = crate::media_moves::check_left(&path)?;
        let part = note["part"].as_str().unwrap_or_default();
        let whole = crate::libraries::library_of(part).unwrap_or_else(|_| part.to_string());
        crate::media_moves::check_free(&whole)?;
        let allowed = self.may_delete(&whole, &d.password)?;
        let mut out = json!({"path": d.path, "files": files, "bytes": bytes, "trashed": "", "commands": [], "note": allowed, "refused": []});
        if d.dry_run {
            return Ok((0, out.to_string()));
        }
        match crate::trash::put(&path) {
            Ok(to) => out["trashed"] = json!(to.display().to_string()),
            Err(e) => {
                out["commands"] = json!([format!("rm -r \"{}\"", path.display())]);
                out["note"] = json!(format!("its drive has no Trash ({e:#}): run the command to delete it"));
            }
        }
        Ok((0, out.to_string()))
    }

    /// MakeLibrary: a stock library, belonging to no project.
    fn make_library(&mut self, m: &v1::MakeLibrary) -> Result<(u64, String)> {
        let name = m.name.trim();
        ensure!(!name.is_empty(), tx!("a library needs a name"));
        let root = ingest::locations::get().get(&m.location).cloned().ok_or_else(|| anyhow!(tx!("no media location {location:?} on this machine", location = m.location)))?;
        crate::media_moves::may_write(&root)?;
        let me = crate::machine::this();
        let id = ingest::catalog::new_id()?;
        let dir = fresh_folder(&root, format!("{}_{}_{}", ingest::names::file_stem(name, "library"), &id[..6], me.name));
        let cat = Catalog::make_part(&dir, &id, &id, &me.name, 1)?;
        cat.keep_info("machine_id", &me.id)?;
        cat.put_info("stock", "1")?;
        cat.put_info("name", name)?;
        cat.put_info("owner", &me.user)?;
        let projects: Vec<String> = m.projects.iter().map(|p| project_path(p).map(|p| p.display().to_string())).collect::<Result<_>>()?;
        cat.put_info("projects", &serde_json::to_string(&projects)?)?;
        let id = crate::libraries::id_at(&dir)?;
        Ok((0, serde_json::json!({"library": id, "path": dir.display().to_string()}).to_string()))
    }

    /// SetLibraryProjects: the projects a stock library is associated with.
    fn set_library_projects(&mut self, s: &v1::SetLibraryProjects) -> Result<(u64, String)> {
        let whole = crate::libraries::library_of(&s.library)?;
        let parts = crate::libraries::parts_of(&whole);
        let first = parts.iter().find(|p| p.online).ok_or_else(|| anyhow!(tx!("no part of it is there now")))?;
        ensure!(crate::libraries::glance(&first.dir).is_some_and(|g| g.info.get("stock").map(String::as_str) == Some("1")), tx!("only a stock library is associated with projects: this one is a project's own"));
        let projects: Vec<String> = s.projects.iter().map(|p| project_path(p).map(|p| p.display().to_string())).collect::<Result<_>>()?;
        for p in parts.iter().filter(|p| p.online && ingest::catalog::written_elsewhere(&p.dir).is_none()) {
            crate::media_moves::may_write(&p.dir)?;
            Catalog::open(&p.dir)?.put_info("projects", &serde_json::to_string(&projects)?)?;
        }
        Ok((0, serde_json::json!({"library": whole, "projects": projects}).to_string()))
    }

    /// SetProjectOwner: a project handed to another owner.
    fn set_project_owner(&mut self, s: &v1::SetProjectOwner) -> Result<(u64, String)> {
        let owner = s.owner.trim();
        ensure!(!owner.is_empty() && owner.chars().count() <= 64 && !owner.chars().any(char::is_control), tx!("an owner is a person's name, a line of up to 64 letters"));
        let me = crate::machine::this().user;
        let path = if s.path.is_empty() { self.editing.path().map(Path::to_path_buf).ok_or_else(|| anyhow!(tx!("no project is open")))? } else { project_path(&s.path)? };
        let value = serde_json::json!({"name": owner, "by": me, "at": crate::about::date(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64))});
        let check = |now: Option<&serde_json::Value>, policy: &serde_json::Value| -> Result<()> {
            let Some(o) = now.and_then(|o| o["name"].as_str()) else { return Ok(()) };
            if o == me || crate::ai_policy::opens(policy, &s.password) {
                return Ok(());
            }
            Err(crate::editing::Refused(format!("only {o}, its owner, or someone with the production's password may hand it on")).into())
        };
        if self.editing.path() == Some(path.as_path()) {
            check(self.editing.setting(PROJECT_OWNER), &self.editing.setting(crate::ai_policy::POLICY).cloned().unwrap_or_default())?;
            self.editing.set_setting(PROJECT_OWNER, Some(value.clone()))?;
        } else {
            let lock = crate::locks::file(&path);
            crate::locks::take(&lock, false).with_context(|| tx!("{path} is open elsewhere", path = path.display()))?;
            let _held = scopeguard(|| crate::locks::release(&lock));
            let mut doc = project::Document::open(&path)?;
            check(doc.setting(PROJECT_OWNER), &crate::ai_policy::read(&doc))?;
            doc.set_setting(PROJECT_OWNER, Some(value.clone()))?;
            doc.save()?;
        }
        Ok((0, value.to_string()))
    }

    /// KeepFootage: footage kept from a library that's going.
    fn keep_footage(&mut self, k: &v1::KeepFootage) -> Result<(u64, String)> {
        use serde_json::json;
        ensure!(!k.keys.is_empty(), tx!("KeepFootage needs media keys"));
        ensure!(!k.library.is_empty(), tx!("KeepFootage needs the library it's kept in"));
        if k.whole {
            let (_, r) = self.move_media(&v1::MoveMedia { keys: k.keys.clone(), library: k.library.clone(), dry_run: k.dry_run })?;
            let mut v: serde_json::Value = serde_json::from_str(&r)?;
            let kept: Vec<serde_json::Value> = v["moved"].as_array().into_iter().flatten().map(|m| json!({"from": m["from"], "to": m["to"], "job": null, "start": 0, "end": null, "whole": true})).collect();
            v["kept"] = json!(kept);
            return Ok((0, v.to_string()));
        }
        let whole = crate::libraries::library_of(&k.library)?;
        crate::media_moves::check_free(&whole)?;
        let keys: Vec<String> = k.keys.iter().map(|x| crate::libraries::canonical_or_given(x.clone())).collect();
        let (projects, held) = self.projects_using(&keys)?;
        let mut refused = held;
        // Each project's model, to find what each key's cuts use.
        let mut models: Vec<timeline::Project> = Vec::new();
        if self.editing.path().is_some() {
            self.editing.load_all()?;
            models.push(self.editing.model()?.clone());
        }
        for (path, p) in &projects {
            if p["open"] != true
                && let Ok(d) = project::Document::open(Path::new(path))
            {
                models.push(d.project().clone());
            }
        }
        let mut kept = Vec::new();
        let mut plans = Vec::new();
        for key in &keys {
            let (dir, id) = playback::locate_key(key)?;
            crate::media_moves::may_read(&dir)?;
            let cat = Catalog::open(&dir)?;
            let file = cat.file(id)?;
            let sum = cat.summary(id)?;
            let rate = sum.rate;
            let length = if sum.frames > 0 { sum.frames } else { (sum.samples.as_ref().and_then(|s| s.iter().max().copied()).unwrap_or(0) as f64 / 48_000.0 * rate.0 as f64 / rate.1 as f64).ceil() as i64 };
            let mut span: Option<(i64, i64)> = None;
            let mut add = |a: i64, b: i64| span = Some(span.map_or((a, b), |(x, y)| (x.min(a), y.max(b))));
            for model in &models {
                for (s, e) in used_spans(model, key) {
                    add(flicks_frame(s, rate, false), flicks_frame(e, rate, true));
                }
            }
            for r in k.ranges.iter().filter(|r| crate::libraries::canonical_or_given(r.key.clone()) == *key) {
                add(r.start, r.end);
            }
            let name = file.path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            let Some((a, b)) = span else {
                refused.push(format!("{name}: nothing uses it and no range was kept: keep it whole, or mark a range"));
                continue;
            };
            let (a, b) = ((a - k.handles as i64).max(0), (b + k.handles as i64).min(length.max(b)));
            if sum.frames > 0 && !intra_only(&file.path) {
                refused.push(format!("{name} is long-GOP: a piece of it would be re-encoded (not built yet): keep it whole"));
            }
            kept.push(json!({"from": key, "to": "", "job": null, "start": a, "end": b, "whole": false}));
            plans.push((key.clone(), dir, id, file, sum, rate, a, b));
        }
        let out = |kept: &[serde_json::Value], refused: &[String]| json!({"kept": kept, "projects": projects.values().collect::<Vec<_>>(), "refused": refused}).to_string();
        if k.dry_run {
            return Ok((0, out(&kept, &refused)));
        }
        if !refused.is_empty() {
            return Err(crate::editing::Refused(refused.join("; ")).into());
        }
        for (i, (key, dir, id, file, sum, rate, a, b)) in plans.into_iter().enumerate() {
            let need = std::fs::metadata(&file.path).map_or(0, |m| m.len()) * (b - a).max(1) as u64 / sum.frames.max(b).max(1) as u64;
            let to_dir = self.own_part(&whole, &self.library_name(&whole), need)?;
            crate::media_moves::may_write(&to_dir)?;
            let stem = file.path.file_stem().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "clip".into());
            let ext = file.path.extension().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "mov".into());
            let out_file = fresh_file(&to_dir.join("media"), &format!("{stem}_{a}-{b}"), &ext);
            cut_piece(&file.path, &out_file, &sum, rate, a, b)?;
            let jobs = self.ingester.add_strays(&to_dir, std::slice::from_ref(&out_file))?;
            let job = jobs.first().ok_or_else(|| anyhow!(tx!("{file} wasn't taken in", file = out_file.display())))?;
            kept[i]["job"] = json!(job.job);
            let (start, end) = (frame_flicks(a, rate), frame_flicks(b, rate));
            self.kept_pending.push(KeptPiece { library: job.library.clone(), job: job.job, from: key, from_dir: dir, from_id: id, start, end, start_secs: a as f64 * rate.1 as f64 / rate.0 as f64 });
            kept_write(&self.kept_pending);
        }
        Ok((0, out(&kept, &[])))
    }

    /// Kept pieces taken in: every cut within each relinked to it, its transcript cut to match.
    fn follow_kept(&mut self) {
        if self.kept_pending.is_empty() {
            return;
        }
        let jobs = self.ingester.jobs();
        let mut ready = Vec::new();
        // One from an earlier run isn't among the ingester's jobs: its catalog says how it
        // stands, asked now and then.
        let look = self.kept_looked.is_none_or(|t| t.elapsed() >= Duration::from_secs(5));
        if look {
            self.kept_looked = Some(Instant::now());
        }
        let before = self.kept_pending.len();
        self.kept_pending.retain(|p| match jobs.iter().find(|j| j.library == p.library && j.job == p.job) {
            Some(j) if j.state == "done" && j.media > 0 => {
                ready.push((p.clone(), crate::libraries::key_at(&j.library, j.media), j.media));
                false
            }
            Some(j) if j.state == "queued" || j.state == "running" => true,
            Some(j) => {
                eprintln!("keeping a piece of {}: its ingest {} ({})", p.from, j.state, j.note);
                false
            }
            None if !look => true,
            None => match Catalog::open(Path::new(&p.library)).and_then(|c| c.jobs()) {
                Ok(rows) => match rows.iter().find(|r| r.id == p.job) {
                    Some(r) if r.state == "done" && r.media.is_some_and(|m| m > 0) => {
                        ready.push((p.clone(), crate::libraries::key_at(&p.library, r.media.unwrap_or(0)), r.media.unwrap_or(0)));
                        false
                    }
                    Some(r) if r.state == "queued" || r.state == "running" => true,
                    _ => false,
                },
                // Its drive away, say: asked again later.
                Err(_) => true,
            },
        });
        if self.kept_pending.len() != before {
            kept_write(&self.kept_pending);
        }
        for (p, to, media) in ready {
            if let Err(e) = (|| -> Result<()> {
                let (mut projects, held) = self.projects_using(std::slice::from_ref(&p.from))?;
                if !held.is_empty() {
                    eprintln!("keeping a piece of {}: not relinked where {}", p.from, held.join("; "));
                    projects.retain(|_, v| v["open"] == true);
                }
                self.editing.load_all()?;
                let (s, e) = (p.start, p.end);
                self.relink_everywhere_with(&[(p.from.clone(), to.clone())], &mut projects, "Keep footage", &|m, f, t| relink_range_changes(m, f, t, s, e))?;
                // Its transcript, cut to match.
                let src = p.from_dir.join("transcripts").join(format!("{}.json", p.from_id));
                let to_dir = PathBuf::from(&p.library);
                if let Ok(text) = std::fs::read_to_string(&src)
                    && let Ok(mut v) = serde_json::from_str::<serde_json::Value>(&text)
                {
                    let (a, b) = (p.start_secs, p.start_secs + (p.end - p.start) as f64 / 705_600_000.0);
                    if let Some(ws) = v["words"].as_array_mut() {
                        ws.retain(|w| w["start"].as_f64().is_some_and(|t| t >= a && t < b));
                        for w in ws.iter_mut() {
                            for f in ["start", "end"] {
                                if let Some(t) = w[f].as_f64() {
                                    w[f] = serde_json::json!(((t - a) * 1000.0).round() / 1000.0);
                                }
                            }
                        }
                    }
                    if let Ok(h) = Catalog::open(&to_dir).and_then(|c| c.source_hash(media)) {
                        v["source_hash"] = serde_json::json!(h);
                    }
                    let out = to_dir.join("transcripts").join(format!("{media}.json"));
                    std::fs::create_dir_all(out.parent().unwrap())?;
                    std::fs::write(&out, serde_json::to_string(&v)?)?;
                }
                Ok(())
            })() {
                eprintln!("keeping a piece of {}: {e:#}", p.from);
            }
        }
    }

    /// The open project's media keys whose media was moved to another library (MoveMedia)
    /// while it wasn't found: relinked to where each went, as one undo step.
    fn follow_moved(&mut self) -> Result<()> {
        if self.editing.read_only().is_some() {
            return Ok(());
        }
        // By the index: nothing is read unless something moved. Each library's catalog
        // opened once and its media listed once, every key looked up in that (a catalog
        // opened and listed for each key took 26 s of opening a feature reel's 7,106
        // files from the NAS).
        let keys = self.editing.media_keys();
        let mut by_dir: std::collections::BTreeMap<PathBuf, Vec<(String, i64)>> = Default::default();
        for key in keys {
            if let Ok((dir, id)) = playback::locate_key(&key) {
                by_dir.entry(dir).or_default().push((key, id));
            }
        }
        let mut moved: Vec<(String, String)> = Vec::new();
        for (dir, keys) in by_dir {
            let Ok(cat) = Catalog::open(&dir) else { continue };
            let have: std::collections::HashSet<i64> = cat.media_ids().map(|ids| ids.into_iter().collect()).unwrap_or_default();
            for (key, id) in keys {
                if !have.contains(&id)
                    && let Ok(Some(to)) = cat.forward(id)
                {
                    moved.push((key, to));
                }
            }
        }
        if moved.is_empty() {
            return Ok(());
        }
        self.editing.load_all()?;
        let mut changes = Vec::new();
        for (key, to) in moved {
            changes.extend(relink_changes(self.editing.model()?, &key, &to)?.0);
        }
        if !changes.is_empty() {
            let apply = v1::ApplyChanges { label: text::tr(tx_later!("Relink media moved to another library")), changes_json: serde_json::to_string(&changes)? };
            self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        }
        Ok(())
    }

    /// RenameLibraryFolders: a library's part folders named as parts are named now.
    fn rename_library_folders(&mut self, r: &v1::RenameLibraryFolders) -> Result<(u64, String)> {
        let whole = crate::libraries::patiently(|| crate::libraries::library_of(&r.library))?;
        let parts = crate::libraries::parts_of(&whole);
        ensure!(!parts.is_empty(), tx!("no library {library:?}", library = r.library));
        if !r.dry_run {
            crate::media_moves::check_free(&whole)?;
            for p in parts.iter().filter(|p| p.online) {
                crate::media_moves::may_write(&p.dir)?;
            }
            ensure!(!matches!(self.session.as_ref().map(|s| s.transport.motion()), Some(Motion::Playing { .. })), tx!("stop first: folders aren't renamed while anything plays"));
            let busy = self.ingester.jobs().into_iter().any(|j| (j.state == "queued" || j.state == "running") && parts.iter().any(|p| Path::new(&j.library) == p.dir));
            ensure!(!busy, tx!("files are being ingested into it: rename its folders once that's done"));
        }
        // The project it was made for, else what its folders are called.
        let first = parts.iter().find(|p| p.online && p.id == whole).or_else(|| parts.iter().find(|p| p.online));
        let project = first
            .and_then(|p| crate::libraries::glance(&p.dir).and_then(|g| g.info.get("project_name").cloned()))
            .filter(|n| !n.trim().is_empty())
            .map(|n| ingest::names::file_stem(&n, "project"))
            .unwrap_or_else(|| self.library_name(&whole));
        let me = crate::machine::this().name.clone();
        let short = &whole[..6.min(whole.len())];
        let mut rows = Vec::new();
        for p in &parts {
            let from = p.dir.display().to_string();
            let machine = p.machine.clone().unwrap_or_else(|| me.clone());
            let name = if p.number <= 1 { format!("{project}_{short}_{machine}") } else { format!("{project}_{short}_{machine}_part{}", p.number) };
            let row = |to: &str, state: &str, note: String| serde_json::json!({"from": from, "to": to, "state": state, "note": note});
            if !p.online {
                rows.push(row("", "offline", "not there now: renamed when it's next seen".into()));
                continue;
            }
            if p.dir.file_name().map(|n| n.to_string_lossy() == name.as_str()).unwrap_or(false) {
                rows.push(row(&from, "same", String::new()));
                continue;
            }
            if let Some(m) = ingest::catalog::written_elsewhere(&p.dir) {
                rows.push(row("", "later", format!("written by {m}: renamed there")));
                continue;
            }
            let Some(parent) = p.dir.parent() else { continue };
            let to = fresh_folder(parent, name);
            let to_s = to.display().to_string();
            if r.dry_run {
                rows.push(row(&to_s, "renamed", String::new()));
                continue;
            }
            ingest::catalog::letting_go(&p.dir)?;
            std::fs::rename(&p.dir, &to).with_context(|| tx!("renaming {from} to {to_s}"))?;
            crate::libraries::moved(&p.id, &to);
            self.media.forget_part(&p.id, &p.dir);
            rows.push(row(&to_s, "renamed", String::new()));
        }
        if !r.dry_run {
            self.about_due.insert(whole);
        }
        Ok((0, serde_json::json!({"parts": rows}).to_string()))
    }

    /// DeleteLibrary: a library no project uses, every part's folder into the Trash.
    fn delete_library(&mut self, d: &v1::DeleteLibrary) -> Result<(u64, String)> {
        let (whole, parts, users) = self.library_and_users(&d.library)?;
        // Only a library no project uses, as GetProjectsAndLibraries lists them: no project
        // plays a file of it, and it is no project's own.
        let listed = self.projects()?;
        let said = project_media::projects_and_libraries(&listed, &libraries_info(Some(&listed)), self.own_library().as_deref());
        if !said["unused"].as_array().into_iter().flatten().any(|u| u["id"].as_str() == Some(whole.as_str())) {
            let mut names: Vec<&str> = users.iter().filter(|u| u["media"].as_u64().unwrap_or(0) > 0).filter_map(|u| u["name"].as_str()).collect();
            names.dedup();
            if names.is_empty() {
                let owner = said["projects"].as_array().into_iter().flatten().find(|p| p["library"]["id"].as_str() == Some(whole.as_str()));
                let name = owner.and_then(|p| p["name"].as_str()).unwrap_or("a project");
                return Err(crate::editing::Refused(format!("it is {name}'s own library")).into());
            }
            return Err(crate::editing::Refused(format!("{} use{} it", names.join(", "), if names.len() == 1 { "s" } else { "" })).into());
        }
        if let Some(why) = projects_unread(&self.projects()?, None) {
            return Err(crate::editing::Refused(why).into());
        }
        let busy = self.ingester.jobs().into_iter().any(|j| {
            (j.state == "queued" || j.state == "running" || j.state == "full") && crate::libraries::library_of(&j.library).ok().as_deref() == Some(whole.as_str())
        });
        ensure!(!busy, tx!("files are being ingested into it"));
        crate::media_moves::check_free(&whole)?;
        for p in &parts {
            crate::media_moves::may_write(&p.dir)?;
        }
        let allowed = self.may_delete(&whole, &d.password)?;
        let (mut rows, mut in_place) = (Vec::new(), 0);
        for p in &parts {
            let g = crate::libraries::glance(&p.dir).ok_or_else(|| anyhow!(tx!("no library in {dir}", dir = p.dir.display())))?;
            let files = ingest::catalog::glance(&p.dir).map(|g| g.files).unwrap_or_default();
            let inside: Vec<&PathBuf> = files.iter().filter(|f| f.starts_with(&p.dir)).collect();
            in_place += files.len() - inside.len();
            let bytes: u64 = inside.iter().map(|f| std::fs::metadata(f).map_or(0, |m| m.len())).sum();
            rows.push(serde_json::json!({"path": p.dir.display().to_string(), "files": inside.len(), "bytes": bytes, "id": g.id}));
        }
        let mut trashed = Vec::new();
        if !d.dry_run {
            for p in &parts {
                trashed.push(crate::trash::put(&p.dir)?.display().to_string());
                crate::libraries::forget(&p.id);
            }
            self.about_due.remove(&whole);
        }
        Ok((0, serde_json::json!({"parts": rows, "in_place": in_place, "trashed": trashed, "note": allowed}).to_string()))
    }

    /// TrashMedia: the copies ingest made into the Trash, all or none.
    fn trash_media(&mut self, t: &v1::TrashMedia) -> Result<(u64, String)> {
        use serde_json::{Value, json};
        ensure!(!t.keys.is_empty(), tx!("TrashMedia needs media keys"));
        let uses = self.media_use(&t.keys)?;
        // A project whose list of media can't be read may cut any of it.
        let unsure = projects_unread(&self.projects()?, None);
        // Said by its clips' names (the open project's, as they are now, else the name a
        // clip of it takes), never the library's numbered file.
        let clip_names: std::collections::BTreeMap<String, Vec<String>> = match self.editing.model() {
            Ok(m) => {
                let used = m.media_use();
                t.keys
                    .iter()
                    .filter_map(|k| {
                        let canon = crate::libraries::canonical_or_given(k.clone());
                        let u = used.get(k).or_else(|| used.get(&canon))?;
                        let mut names: Vec<String> = u.clips.iter().map(|&c| m.name_of(c)).collect();
                        names.sort();
                        names.dedup();
                        Some((k.clone(), names))
                    })
                    .collect()
            }
            Err(_) => Default::default(),
        };
        let (mut rows, mut why_not) = (Vec::new(), Vec::new());
        for key in &t.keys {
            let (lib, id) = playback::locate_key(key)?;
            let f = Catalog::open(&lib)?.file(id).with_context(|| tx!("no media {key}"))?;
            let clip = ingest::catalog::clip_name(&f.path, &f.source);
            let name = match clip_names.get(key).map(Vec::as_slice) {
                Some([one]) => one.clone(),
                Some(many) if !many.is_empty() && many.len() <= 3 => many.join(", "),
                Some(many) if !many.is_empty() => format!("{} and {} more clips", many[..2].join(", "), many.len() - 2),
                _ => clip.clone(),
            };
            let file = f.path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| key.clone());
            let used = uses.get(key).and_then(Value::as_array).cloned().unwrap_or_default();
            let with = |field: &str| -> Vec<Value> {
                used.iter()
                    .filter(|u| u[field].as_array().is_some_and(|v| !v.is_empty()))
                    .map(|u| json!({"name": u["name"], "path": u["path"], field: u[field], "sequence_bins": u["sequence_bins"]}))
                    .collect()
            };
            let (cut, binned) = (with("sequences"), with("bins"));
            let refused = if f.in_place {
                Some(format!("{name} ({file}) is an original, used where it is: delete it in the file manager if you mean to"))
            } else if !cut.is_empty() {
                Some(format!("{name} is cut into {}", cut_where(&cut)))
            } else if !binned.is_empty() && !t.bins_ok {
                Some(format!("{name} is in {}: its clips would go offline", bins_where(&binned)))
            } else {
                unsure.clone()
            };
            if let Some(r) = &refused
                && !why_not.contains(r)
            {
                why_not.push(r.clone());
            }
            // Its alpha element goes with it.
            let bytes = std::fs::metadata(&f.path).map(|m| m.len()).unwrap_or(0) + f.alpha.as_ref().and_then(|a| std::fs::metadata(a).ok()).map_or(0, |m| m.len());
            rows.push(json!({"key": key, "name": name, "path": f.path, "alpha": f.alpha, "bytes": bytes, "in_place": f.in_place, "source": f.source,
                             "sequences": cut, "bins": binned, "refused": refused, "trashed": null}));
        }
        if t.dry_run {
            return Ok((0, Value::Array(rows).to_string()));
        }
        if !why_not.is_empty() {
            return Err(crate::editing::Refused(why_not.join("; ")).into());
        }
        for (key, row) in t.keys.iter().zip(&mut rows) {
            let (lib, id) = playback::locate_key(key)?;
            let cat = Catalog::open(&lib)?;
            let f = cat.file(id)?;
            let to = if f.path.exists() { Some(crate::trash::put(&f.path)?) } else { None };
            if let Some(a) = f.alpha.filter(|a| a.exists()) {
                crate::trash::put(&a)?;
            }
            cat.forget_media(id)?;
            row["trashed"] = json!(to);
        }
        self.ingested_keys.clear();
        Ok((0, Value::Array(rows).to_string()))
    }

    /// TrashProject: the project file into the Trash, and with_media the copies ingest
    /// made of what it uses, as TrashProject describes.
    fn trash_project(&mut self, t: &v1::TrashProject) -> Result<(u64, String)> {
        use serde_json::{Value, json};
        let at = project_path(&t.path)?;
        ensure!(self.editing.path() != Some(at.as_path()), tx!("{at} is open: close it first", at = at.display()));
        ensure!(at.is_file(), tx!("no project at {at}", at = at.display()));
        held_elsewhere(&at)?;
        let summary = project::read_summary(&at).with_context(|| tx!("{at} is not a project", at = at.display()))?;
        let name = at.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        // Beside the file: its log, and its folder of bins, sequences and histories.
        let sides = |at: &Path| {
            let mut v: Vec<PathBuf> = ["-wal", "-shm"].map(|ext| PathBuf::from(format!("{}{ext}", at.display()))).into_iter().collect();
            v.push(project::store::folder(at));
            v.into_iter().filter(|p| p.exists()).collect::<Vec<_>>()
        };
        if !t.with_media {
            ensure!(!t.dry_run, tx!("a dry run is for with_media"));
            let mut trashed = vec![crate::trash::put(&at)?];
            for side in sides(&at) {
                trashed.push(crate::trash::put(&side)?);
            }
            let _ = std::fs::remove_file(crate::locks::file(&at));
            self.forget_recent(&at)?;
            return Ok((0, json!({"path": at, "trashed": trashed}).to_string()));
        }
        let s = summary.ok_or_else(|| anyhow!(tx!("{at} has no list of its media yet: open and close it first", at = at.display())))?;
        let keys: Vec<String> = s["media"].as_object().map(|m| m.keys().cloned().collect()).unwrap_or_default();
        let rendered: Vec<String> = s["rendered"].as_array().map(|v| v.iter().filter_map(|k| k.as_str().map(str::to_owned)).collect()).unwrap_or_default();
        let uses = if keys.is_empty() { serde_json::Map::new() } else { self.media_use(&keys)?.as_object().cloned().unwrap_or_default() };
        // Another project whose list of media can't be read may share any of it.
        if !keys.is_empty()
            && let Some(why) = projects_unread(&self.projects()?, Some(&at))
        {
            return Err(crate::editing::Refused(why).into());
        }
        let mut files = Vec::new();
        let mut bytes = 0;
        for key in &keys {
            let others: Vec<Value> = uses
                .get(key)
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
                .filter(|u| u["path"].as_str().is_none_or(|p| Path::new(p) != at))  // as paths: a separator either way is the same file on Windows
                .map(|u| json!({"name": u["name"], "path": u["path"], "sequences": u["sequences"], "bins": u["bins"]}))
                .collect();
            let is_render = rendered.contains(key);
            let found = playback::locate_key(key).and_then(|(lib, id)| Catalog::open(&lib)?.file(id));
            let Ok(f) = found else {
                files.push(json!({"key": key, "path": null, "bytes": 0, "in_place": false, "source": null, "rendered": is_render, "others": others, "action": "missing"}));
                continue;
            };
            let size = std::fs::metadata(&f.path).map(|m| m.len()).ok();
            let action = if size.is_none() {
                "missing"
            } else if !others.is_empty() && !t.shared.contains(key) {
                "keep shared"
            } else if is_render && !t.trash_renders {
                if f.in_place { "keep render" } else { "trash" }
            } else if f.in_place && !is_render {
                "keep original"
            } else {
                "trash"
            };
            let mut size = size.unwrap_or(0) + f.alpha.as_ref().and_then(|a| std::fs::metadata(a).ok()).map_or(0, |m| m.len());
            // A render's copy goes; its own file (the copy's source) with trash_renders.
            if action == "trash" && is_render && t.trash_renders && !f.in_place {
                size += std::fs::metadata(&f.source).map(|m| m.len()).unwrap_or(0);
            }
            if action == "trash" {
                bytes += size;
            }
            files.push(json!({"key": key, "path": f.path, "bytes": size, "in_place": f.in_place, "source": f.source, "rendered": is_render, "others": others, "action": action}));
        }
        let mut plan = json!({"path": at, "name": name, "sequences": s["sequences"], "clips": s["clips"], "bins": s["bins"], "files": files, "bytes": bytes});
        if t.dry_run {
            return Ok((0, plan.to_string()));
        }
        ensure!(t.name == name, tx!("type the project's name, {name:?}, to delete it with its media"));
        let mut moved = Vec::new();
        let put = |p: &Path, moved: &mut Vec<Value>| -> Result<()> {
            let to = crate::trash::put(p)?;
            moved.push(json!({"was": p, "now": to}));
            Ok(())
        };
        for f in plan["files"].as_array().cloned().unwrap_or_default() {
            if f["action"] != "trash" {
                continue;
            }
            let key = f["key"].as_str().unwrap_or_default();
            let (lib, id) = playback::locate_key(key)?;
            let cat = Catalog::open(&lib)?;
            let file = cat.file(id)?;
            put(&file.path, &mut moved)?;
            if let Some(a) = file.alpha.as_ref().filter(|a| a.exists()) {
                put(a, &mut moved)?;
            }
            if f["rendered"] == true && t.trash_renders && !file.in_place && file.source.is_file() {
                put(&file.source, &mut moved)?;
            }
            cat.forget_media(id)?;
        }
        self.ingested_keys.clear();
        // The project file last, then the manifest of all of it, beside it so on its drive.
        put(&at, &mut moved)?;
        for side in sides(&at) {
            put(&side, &mut moved)?;
        }
        let manifest = at.with_file_name(format!("{name} deleted.manifest.json"));
        std::fs::write(&manifest, serde_json::to_string_pretty(&json!({"project": at, "moved": moved}))?)?;
        plan["manifest"] = json!(crate::trash::put(&manifest)?);
        self.forget_recent(&at)?;
        Ok((0, plan.to_string()))
    }

    fn forget_recent(&mut self, at: &Path) -> Result<()> {
        self.settings.recent_projects.retain(|p| p != at);
        self.settings.save().context(tx!("saving engine settings"))
    }

    /// The open project's library part to ingest into on this machine, as its folder (see
    /// own_part). A project with no library yet makes its first part, named
    /// `<project>_<library id, first 6>_<machine>`, in media location `location` if named,
    /// else on the first destination with room.
    fn project_library(&self, location: &str, need: u64) -> Result<PathBuf> {
        let path = self.editing.path().ok_or_else(|| anyhow!(tx!("no project is open: name a library to ingest into")))?.to_path_buf();
        let me = crate::machine::this().name.clone();
        let dests = self.settings.storage();
        ensure!(!dests.is_empty(), tx!("there is no media location to keep this project's media in: add one first"));
        let project = ingest::names::file_stem(&path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "project");
        let library = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).filter(|id| crate::libraries::dir(id).is_ok());
        // None in this person's view (another person, or this one on another machine): the
        // library made for this project, if one is known here, so its media goes into a
        // part of that library and not a library of its own (a second machine made a new library; docs/shared-projects.md says
        // the project keeps one).
        let library = library.or_else(|| self.editing.uid().and_then(|uid| project_library_known(&uid)));
        let Some(library) = library else {
            let root = if location.is_empty() {
                dests.iter().find(|(_, p, k)| crate::storage::has_room(p, *k, need)).map(|d| d.1.clone()).ok_or_else(|| no_room(&dests, "this project's library"))?
            } else {
                self.settings.media_locations.at.get(location).ok_or_else(|| anyhow!(tx!("no media location {location:?}")))?.clone()
            };
            let id = ingest::catalog::new_id()?;
            let dir = fresh_folder(&root, format!("{project}_{}_{me}", &id[..6]));
            Catalog::make_part(&dir, &id, &id, &me, 1)?.keep_info("machine_id", &crate::machine::this().id)?;
            return Ok(dir);
        };
        self.own_part(&library, &project, need)
    }

    /// This machine's part of `library` to ingest into, as its folder: its latest part while
    /// that drive has room for `need` more bytes (keeping free what the storage table
    /// says), else a new part on the next destination with room (beside the library's
    /// first part when there is no storage table). Parts are named
    /// `<name>_<library id, first 6>_<machine>`, then `_part2` and on. A part another
    /// machine writes is never this one's, however its catalog came to be; nor is a copy
    /// of a part (a travel copy: its home has the same media ids), so what is ingested
    /// away goes into a part of its own and comes home as one.
    fn own_part(&self, library: &str, name: &str, need: u64) -> Result<PathBuf> {
        self.own_part_among(crate::libraries::parts_of(library), library, name, need)
    }

    /// `own_part` of a library whose parts the caller has found already (finding them
    /// goes through every media location, a twentieth of a second over a network).
    pub(super) fn own_part_among(&self, parts: Vec<crate::libraries::Part>, library: &str, name: &str, need: u64) -> Result<PathBuf> {
        use crate::libraries::Part;
        let me = crate::machine::this().name.clone();
        let away = self.editing.setting(COPIED).is_some_and(|c| c["travel"].as_bool() == Some(true));
        let mut dests = self.settings.storage();
        if dests.is_empty()
            && let Some(first) = parts.iter().find(|p| p.online).and_then(|p| p.dir.parent())
        {
            dests.push(("beside".into(), first.to_path_buf(), crate::settings::DEFAULT_KEEP_GB));
        }
        let keep_at = |dir: &Path| dests.iter().find(|(_, p, _)| platform::paths::starts_with(dir, p)).map_or(crate::settings::DEFAULT_KEEP_GB, |d| d.2);
        // This machine's parts (a library from before parts is anyone's), the latest last.
        let mut mine: Vec<Part> = parts
            .into_iter()
            .filter(|p| p.online && p.machine.as_deref().is_none_or(|m| m == me) && ingest::catalog::written_elsewhere(&p.dir).is_none() && !crate::libraries::is_copy(&p.dir))
            // A part made away belongs to the travel copy it was made beside: with that
            // drive connected at home, what the home project ingests stays at home.
            .filter(|p| away || ingest::catalog::read_info(&p.dir, MADE_AWAY).is_none())
            .collect();
        mine.sort_by_key(|p| p.number);
        if let Some(cur) = mine.last()
            && crate::storage::has_room(&cur.dir, keep_at(&cur.dir), need)
        {
            return Ok(cur.dir.clone());
        }
        // A new part: on the next destination after the latest part's with room.
        let after = mine.last().and_then(|cur| dests.iter().position(|(_, p, _)| platform::paths::starts_with(&cur.dir, p))).map_or(0, |i| i + 1);
        let n = mine.last().map_or(1, |p| p.number + 1);
        let root = dests
            .iter()
            .skip(after)
            .chain(dests.iter().take(after))
            .find(|(_, p, k)| mine.last().is_none_or(|cur| !platform::paths::starts_with(&cur.dir, p)) && crate::storage::has_room(p, *k, need))
            .map(|d| d.1.clone())
            .ok_or_else(|| no_room(&dests, "more of this library's media"))?;
        let short = &library[..6.min(library.len())];
        let dir = fresh_folder(&root, if n == 1 { format!("{name}_{short}_{me}") } else { format!("{name}_{short}_{me}_part{n}") });
        let made = Catalog::make_part(&dir, &ingest::catalog::new_id()?, library, &me, n)?;
        made.keep_info("machine_id", &crate::machine::this().id)?;
        if away {
            made.keep_info(MADE_AWAY, "1")?;
        }
        Ok(dir)
    }

    /// The name a library's parts start with, from the folder of its first part
    /// (`MyFilm_59a60d_edit1_part2` is MyFilm's): the open project's name when the
    /// library is its own.
    fn library_name(&self, library: &str) -> String {
        if self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).as_deref() == Some(library)
            && let Some(path) = self.editing.path()
        {
            return ingest::names::file_stem(&path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "project");
        }
        let short = &library[..6.min(library.len())];
        let first = crate::libraries::parts_of(library).into_iter().map(|p| p.dir.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()).next().unwrap_or_default();
        match first.find(&format!("_{short}_")) {
            Some(at) if at > 0 => first[..at].to_string(),
            _ => ingest::names::file_stem(&first, "library"),
        }
    }

    /// What GetProjectMedia needs of the engine, taken on its thread; with `others`, what
    /// listing the projects needs, the listing made where the answer is.
    fn project_media_ask(&self, others: bool) -> project_media::Ask {
        project_media::Ask {
            own: self.own_library(),
            summary: self.editing.summary_with(true),
            projects: others.then(|| self.projects_ask()),
        }
    }

    /// GetMediaUse: each key's projects, from every project's summary (the open one's as
    /// it is now).
    fn media_use(&self, keys: &[String]) -> Result<serde_json::Value> {
        let listed = self.projects()?;
        let open = listed["open"].as_str().map(str::to_owned);
        let mut out = serde_json::Map::new();
        // Keys compared with their library by id, and answered as they were asked.
        let mut known = HashMap::new();
        let asked: HashMap<String, &String> = keys.iter().map(|k| (key_by_id(&mut known, k), k)).collect();
        for p in listed["projects"].as_array().into_iter().flatten() {
            let Some(media) = p["summary"]["media"].as_object() else { continue };
            for (k, u) in media {
                let k = if keys.is_empty() {
                    k
                } else {
                    match asked.get(&key_by_id(&mut known, k)) {
                        Some(a) => *a,
                        None => continue,
                    }
                };
                // Where each of its sequences is, so what names one can say where to find it.
                let seq_bins: serde_json::Map<String, serde_json::Value> = u["sequences"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|n| n.as_str())
                    .map(|n| (n.to_string(), p["summary"]["sequence_bins"].get(n).cloned().unwrap_or_else(|| serde_json::json!([]))))
                    .collect();
                let row = serde_json::json!({"path": p["path"], "name": p["name"], "open": open.as_deref() == p["path"].as_str(),
                                             "sequences": u["sequences"], "bins": u["bins"], "sequence_bins": seq_bins});
                out.entry(k.clone()).or_insert_with(|| serde_json::json!([])).as_array_mut().expect("a list").push(row);
            }
        }
        Ok(serde_json::Value::Object(out))
    }

    /// GetProjects: the projects in the project folders and the recent ones.
    fn projects(&self) -> Result<serde_json::Value> {
        list_projects(&self.projects_ask())
    }

    /// What listing the projects needs of the engine, taken on its thread (all in
    /// memory), so the listing itself can be made on another (`list_projects`).
    fn projects_ask(&self) -> ProjectsAsk {
        self.projects_ask_with(true)
    }

    /// `projects_ask`, the open project's summary with or without its "media".
    fn projects_ask_with(&self, media: bool) -> ProjectsAsk {
        let open = self.editing.path().map(Path::to_path_buf);
        ProjectsAsk {
            folders: self.settings.project_folders.clone(),
            recent: self.settings.recent_projects.clone(),
            open_summary: self.editing.summary_with(media),
            open_owner: if open.is_some() { self.editing.setting(PROJECT_OWNER).and_then(|o| o["name"].as_str().map(str::to_owned)) } else { None },
            open,
        }
    }

    /// What a bin shows of each clip (GetClips): its tracks, length, rate, start, frame
    /// size and whether its media is there, from the catalogs; only sound-only media is
    /// opened, for its length. A clip that cannot be measured says why.
    fn clips_info(&mut self, ids: &[u64]) -> Result<Vec<serde_json::Value>> {
        use timeline::time::FLICKS_PER_SAMPLE;
        // A multicam asked for is told as its default angle's clip is (its rate and size;
        // its tracks are every angle's), "multicam" true, its length to that clip's end in the group's time: what
        // the source monitor plays of it (clip_sequence).
        if !ids.is_empty() {
            let groups: Vec<Option<(u64, i64)>> = {
                let p = self.editing.model()?; // looked at where it is: no copy made (one is made below for every ask)
                ids.iter().map(|&id| if p.is_multicam(id) { default_angle_clip(p, id).ok() } else { None }).collect()
            };
            if groups.iter().any(Option::is_some) {
                let inner: Vec<u64> = ids.iter().zip(&groups).map(|(&id, g)| g.map_or(id, |(of, _)| of)).collect();
                let mut rows = self.clips_info(&inner)?;
                for ((row, &id), g) in rows.iter_mut().zip(ids).zip(&groups) {
                    if let (Some((_, offset)), Some(o)) = (g, row.as_object_mut()) {
                        o.insert("id".into(), id.into());
                        o.insert("multicam".into(), true.into());
                        // Every track any of its angles has: all of them can be cut in.
                        if let Some(names) = self.editing.model().ok().and_then(|p| p.track_names(id).ok()) {
                            o.insert("tracks".into(), names.into());
                        }
                        if let Some(len) = o.get("length").and_then(|l| l.as_i64()) {
                            o.insert("length".into(), (len + (-offset).max(0)).into());
                        }
                    }
                }
                return Ok(rows);
            }
        }
        let t0 = Instant::now();
        let (mut t_audio, mut n_audio, mut t_colour) = (0.0f64, 0usize, 0.0f64);
        let mut measured: std::collections::BTreeMap<String, Vec<i64>> = Default::default();
        // Every clip: from the index rows of the bins not read, none read for it (a bin
        // is read only when it is opened); else those asked for, any a
        // bin not read keeps from its row too.
        let p = if ids.is_empty() {
            let mut p = self.editing.model()?.clone();
            for o in self.editing.every_object(&|o| o.kind == timeline::clip::CLIP)? {
                p.objects.entry(o.id).or_insert(o);
            }
            std::borrow::Cow::Owned(p)
        } else {
            self.editing.model_with(ids)?
        };
        let t_load = t0.elapsed().as_secs_f64();
        let ids: Vec<u64> = if ids.is_empty() { p.objects.values().filter(|o| o.kind == timeline::clip::CLIP).map(|o| o.id).collect() } else { ids.to_vec() };
        let tracks: Vec<_> = ids.iter().map(|&id| p.clip_tracks(id)).collect();
        let keys: Vec<&str> = tracks.iter().flatten().flatten().map(|t| t.media.as_str()).filter(|&m| !timeline::clip::is_generated_media(m)).collect();
        let media = self.media.summaries(&keys);
        let t_summaries = t0.elapsed().as_secs_f64() - t_load;
        let mut out = Vec::with_capacity(ids.len());
        for (id, tracks) in ids.into_iter().zip(tracks) {
            let r = (|| -> Result<serde_json::Value> {
                let tracks = tracks?;
                if let Some((rate, length)) = title_measure(&p, id) {
                    let roles: Vec<Option<String>> = tracks.iter().filter(|t| t.name.starts_with('A')).map(crate::playback::track_role).collect();
                    let frame = timeline::time::frame_flicks(rate.0, rate.1).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate.0, den = rate.1)))?;
                    let length = p.clip_limit(id)?.map_or(length, |d| length.min(d));
                    return Ok(serde_json::json!({
                        "id": id, "tracks": tracks.iter().map(|t| t.name.clone()).collect::<Vec<_>>(), "length": length / frame * frame,
                        "rate": [rate.0, rate.1], "start": 0, "timecode": "", "width": 0, "height": 0, "reel": null, "created": "", "online": true, "title": p.is_title(id),
                        "roles": roles, "channels": crate::playback::channels_label(&roles), "generated": generated_kind(&p, id),
                    }));
                }
                let mut summaries = std::collections::HashMap::new();
                for t in &tracks {
                    summaries.insert(t.media.as_str(), media[&t.media].as_ref().map_err(|e| anyhow!("{e}"))?);
                }
                let online = summaries.values().all(|(s, _)| s.online);
                let pic = tracks.iter().find(|t| t.name.starts_with('V'));
                let (rate, size, timecode, reel, created) = match pic {
                    Some(t) => {
                        let s = &summaries[t.media.as_str()].0;
                        (s.rate, (s.width, s.height), s.timecode.clone(), s.reel.clone(), s.created.clone())
                    }
                    None => ((24000, 1001), (0, 0), String::new(), None, String::new()),
                };
                let frame = timeline::time::frame_flicks(rate.0, rate.1).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate.0, den = rate.1)))?;
                let mut len = 0i64;
                for t in &tracks {
                    let s = &summaries[t.media.as_str()].0;
                    let l = if t.name.starts_with('V') && s.still {
                        still_length(&p, id)
                    } else if t.name.starts_with('V') || s.frames > 0 {
                        s.frames * frame
                    } else if let Some(n) = s.samples.as_ref().and_then(|n| n.get(t.channel as usize)) {
                        // Measured before and kept in the catalog: the file isn't opened.
                        n * FLICKS_PER_SAMPLE
                    } else if s.online {
                        let ta = Instant::now();
                        let f = self.media.audio(&t.media);
                        t_audio += ta.elapsed().as_secs_f64();
                        n_audio += 1;
                        let f = f?;
                        measured.entry(t.media.clone()).or_insert_with(|| f.tracks.iter().map(|c| c.samples as i64).collect());
                        f.tracks.get(t.channel as usize).map_or(0, |c| c.samples as i64 * FLICKS_PER_SAMPLE)
                    } else {
                        0
                    };
                    len = len.max(l - t.offset);
                }
                if let Some(d) = p.clip_limit(id)? {
                    len = len.min(d);
                }
                let start = pic.or(tracks.first()).map_or(0, |t| summaries[t.media.as_str()].1 + t.offset);
                // Its picture's input color as set, and what it is converted from.
                let input = crate::colour::of_clip(&p, id);
                let aces = crate::colour::aces(&p);
                let tc = Instant::now();
                // What its file says (its camera's log, else its tags), and the camera.
                let said = pic.and_then(|t| self.media.detected_colour(&t.media).ok());
                let plays = match (&said, &input) {
                    (Some((_, d, _)), crate::colour::Input::Auto) => Some(crate::colour::Input::Space(*d)),
                    (_, i) if pic.is_some() => Some(i.clone()),
                    _ => None,
                };
                let camera = said.as_ref().map(|(_, _, c)| [c.make.as_deref(), c.model.as_deref()].into_iter().flatten().collect::<Vec<_>>().join(" ")).unwrap_or_default();
                // In an ACES project a camera LUT's picture comes in as a screen's: what
                // the LUT clipped is gone.
                let lut_clips = match (&said, &input) {
                    (Some((lib, ..)), crate::colour::Input::Lut(name)) => aces && !crate::colour::Purpose::of(&lib.join(crate::colour::LUTS).join(name)).gives_aces(),
                    _ => false,
                };
                t_colour += tc.elapsed().as_secs_f64();
                let roles: Vec<Option<String>> = tracks.iter().filter(|t| t.name.starts_with('A')).map(crate::playback::track_role).collect();
                let (alpha_read, alpha_invert) = crate::alpha::of_clip(&p, id);
                Ok(serde_json::json!({
                    "alpha": pic.is_some_and(|t| summaries[t.media.as_str()].0.alpha),
                    "alpha_read": alpha_read.name(),
                    "alpha_invert": alpha_invert,
                    "channels": crate::playback::channels_label(&roles),
                    "roles": roles,
                    "colour": input.text(),
                    "colour_plays": plays.as_ref().map(|i| i.text()).unwrap_or_default(),
                    "colour_label": plays.as_ref().map(|i| i.label()).unwrap_or_default(),
                    "colour_detected": said.as_ref().map(|(_, d, _)| d.id()).unwrap_or_default(),
                    "colour_note": if lut_clips { "Taken as a Rec. 709 picture in this ACES project: highlights its LUT clipped are gone. Automatic, or its camera's color space, keeps them." } else { "" },
                    "camera": camera,
                    "id": id,
                    "tracks": tracks.iter().map(|t| t.name.clone()).collect::<Vec<_>>(),
                    "length": len / frame * frame,
                    "rate": [rate.0, rate.1],
                    "start": start,
                    "timecode": timecode,
                    "width": size.0,
                    "height": size.1,
                    "reel": reel,
                    "created": created,
                    "online": online,
                }))
            })();
            out.push(r.unwrap_or_else(|e| serde_json::json!({"id": id, "error": format!("{e:#}")})));
        }
        // Each sound file's length kept in its catalog, so it is never opened for it again.
        self.media.record_samples(&measured);
        if t0.elapsed().as_secs_f64() > 1.0 {
            eprintln!("clips ({}): {:.2} s: bins read {t_load:.2}, catalogs {t_summaries:.2}, sound files opened for their length {t_audio:.2} ({n_audio}), color {t_colour:.2}", out.len(), t0.elapsed().as_secs_f64());
        }
        Ok(out)
    }

    /// GetThumbnails: each clip's frame from its first picture track's media, made or
    /// queued (crate::thumbs).
    fn thumbnails(&mut self, q: &v1::GetThumbnails) -> Result<v1::Thumbnails> {
        let t0 = std::time::Instant::now();
        let width = if q.width == 0 { 160 } else { q.width.min(crate::thumbs::MAX_WIDTH) };
        let p = self.editing.model_with(&q.clips)?; // clips of bins not read: from their rows
        // A sequence's is the frame its topmost picture plays at its bin frame's time
        // (else its first picture): that clip's, at that point in it.
        let asked: Vec<(u64, Option<i64>)> = q
            .clips
            .iter()
            .enumerate()
            .map(|(i, &id)| {
                let at = q.at.get(i).copied().or_else(|| self.editing.view_value(id, "editbrain.thumbnail").and_then(|v| v.as_i64()));
                if p.sequence(id).is_ok() {
                    match sequence_poster(&p, id, at, 0) {
                        Some((clip, at)) => (clip, Some(at)),
                        None => (id, at),
                    }
                } else if p.is_multicam(id) {
                    // A multicam's is its default angle's clip's, at that point in the group.
                    match default_angle_clip(&p, id) {
                        Ok((clip, offset)) => (clip, Some((at.unwrap_or(0) + offset).max(0))),
                        Err(_) => (id, at),
                    }
                } else {
                    (id, at)
                }
            })
            .collect();
        let t_model = t0.elapsed();
        let pics: Vec<_> = asked.iter().map(|&(id, _)| p.clip_tracks(id).map(|t| t.into_iter().find(|t| t.name.starts_with('V')))).collect();
        let keys: Vec<&str> = pics.iter().flatten().flatten().map(|t| t.media.as_str()).filter(|&m| !timeline::clip::is_generated_media(m)).collect();
        let media = self.media.summaries(&keys);
        let t_media = t0.elapsed();
        let hashes = crate::libraries::source_hashes(&keys);
        let (mut t_disk, mut t_open, mut t_get) = (t0.elapsed() - t_media, Duration::ZERO, Duration::ZERO);
        let mut out = Vec::with_capacity(q.clips.len());
        for ((&asked_id, &(id, at)), pic) in q.clips.iter().zip(&asked).zip(pics) {
            let at = at.unwrap_or(0).max(0);
            let mut t = v1::Thumbnail { clip: asked_id, at, ..Default::default() };
            if p.sequence(id).is_ok() {
                t.error = "no picture".into();
                out.push(t);
                continue;
            }
            if p.is_title(id) {
                match title_thumbnail(&p, id, width) {
                    Ok((w, h, rgb)) => (t.width, t.height, t.rgb) = (w, h, rgb),
                    Err(e) => t.error = e,
                }
                out.push(t);
                continue;
            }
            let r = (|| -> Result<Option<Arc<crate::thumbs::Thumb>>> {
                let pic = pic?.ok_or_else(|| anyhow!(tx!("no picture")))?;
                let (s, _) = media[&pic.media].as_ref().map_err(|e| anyhow!("{e}"))?;
                if !s.online {
                    return Err(anyhow!(tx!("its media is offline")));
                }
                let frame = timeline::time::frame_flicks(s.rate.0, s.rate.1).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = s.rate.0, den = s.rate.1)))?;
                // A still has the one frame.
                let n = if s.still { 0 } else { (at + pic.offset) / frame };
                let (lib, mid) = playback::split_key(&pic.media)?;
                // Kept in the media's folder of thumbnails, once it is sure to be this file's.
                let tq = std::time::Instant::now();
                let disk = crate::libraries::dir(lib).ok().zip(hashes.get(pic.media.as_str()).cloned()).map(|(d, hash)| crate::thumbs::Disk {
                    dir: d.join("thumbs").join(mid.to_string()),
                    hash,
                    file: format!("{n}-{width}.rgb"),
                });
                t_disk += tq.elapsed();
                let tq = std::time::Instant::now();
                let open: crate::thumbs::Opener = match self.media.open_clip(&pic.media) {
                    Some(c) => Box::new(move || Ok(c)),
                    None => self.media.opener(&pic.media),
                };
                t_open += tq.elapsed();
                let tq = std::time::Instant::now();
                let got = self.thumbs.get(&(pic.media.clone(), n, width), open, disk);
                t_get += tq.elapsed();
                match got {
                    Some(r) => r.map(Some).map_err(|e| anyhow!(e)),
                    None => Ok(None),
                }
            })();
            match r {
                Ok(Some(th)) => (t.width, t.height, t.rgb) = (th.width, th.height, th.rgb.clone()),
                Ok(None) => t.pending = true,
                Err(e) => t.error = format!("{e:#}"),
            }
            out.push(t);
        }
        // Said when slow, with where the time went: the bin's frame view waits for it.
        if t0.elapsed() > Duration::from_millis(8) {
            let ms = |d: Duration| d.as_secs_f64() * 1e3;
            eprintln!(
                "slow thumbnails ask: {} clips took {:.1} ms ({:.1} the model, {:.1} the media, {:.1} their folders, {:.1} opening, {:.1} the cache)",
                q.clips.len(),
                ms(t0.elapsed()),
                ms(t_model),
                ms(t_media - t_model),
                ms(t_disk),
                ms(t_open),
                ms(t_get)
            );
        }
        Ok(v1::Thumbnails { thumbnails: out })
    }

    /// A clip as the source monitor plays it: a sequence of its own, in a copy of the
    /// project, with all of the clip's tracks from its first frame for as long as the
    /// longest of them runs.
    /// The canvas for a clip whose picture is taller than it is wide: 1920 high, as wide
    /// as its shape says (even). None for any other clip, which plays on the usual 16x9.
    /// MakeSyncedClip with its offset from the marks (by_marks) and the picture's start
    /// timecode as its place on the clock, filled in.
    fn synced_clip_command(&mut self, mut m: v1::MakeSyncedClip) -> Result<v1::MakeSyncedClip> {
        if m.by_marks {
            let (pi, _) = self.editing.marks(m.picture)?;
            let (si, _) = self.editing.marks(m.sound)?;
            let (Some(pi), Some(si)) = (pi, si) else { bail!(tx!("mark the sync point with a mark in on both clips first")) };
            m.offset = si - pi;
            m.by_marks = false;
        }
        if m.event_at == 0 {
            let p = self.editing.model()?;
            let key = p.clip_tracks(m.picture)?.into_iter().find(|t| t.name.starts_with('V')).map(|t| (t.media, t.offset));
            if let Some((key, off)) = key {
                m.event_at = self.media.start(&key).map(|s| s + off).unwrap_or(0);
            }
        }
        Ok(m)
    }

    fn upright_canvas(&mut self, clip: u64) -> Option<(u32, u32)> {
        let tracks = self.editing.model().ok()?.clip_tracks(clip).ok()?;
        let t = tracks.iter().find(|t| t.name.starts_with('V'))?;
        let c = self.media.clip(&t.media).ok()?;
        let (w, h) = (c.descriptor.width, c.descriptor.height);
        (h > w && w > 0).then(|| ((((1920.0 * w as f64 / h as f64) / 2.0).round() as u32 * 2).max(2), 1920))
    }

    fn clip_program(&mut self, clip: u64, canvas: (u32, u32), decode: PoolConfig) -> Result<Program> {
        let (p, seq) = self.clip_sequence(clip)?;
        // A group whose own grid is open in the source monitor plays as its tiles.
        if let Some(grid) = self.clip_grid_program(&p, seq, clip, decode)? {
            return Ok(grid);
        }
        program(&p, seq, &mut self.media, canvas, decode, false, &Default::default())
    }

    /// A copy of the project with clip `clip` as a sequence of its own (its id): all of
    /// its tracks from its first frame for as long as the longest of them runs.
    fn clip_sequence(&mut self, clip: u64) -> Result<(timeline::Project, u64)> {
        use timeline::time::FLICKS_PER_SAMPLE;
        let mut p = self.editing.playing()?.clone();
        // A multicam (a group) plays as its default angle does: that angle's clip is what
        // is measured, the group what is cut in, from where that clip starts in the
        // group's time (clip time = group time + offset) for as long as it runs. Loaded
        // in the source monitor it is marked and cut from like any clip, the pieces cut
        // in playing the group, their angle switched afterwards.
        let group = if p.is_multicam(clip) {
            let (of, offset) = default_angle_clip(&p, clip)?;
            Some((clip, of, offset))
        } else {
            None
        };
        let shown = clip;
        let clip = group.map_or(clip, |(_, of, _)| of);
        let tracks = p.clip_tracks(clip)?;
        ensure!(!tracks.is_empty(), tx!("clip {clip} has no tracks"));
        let video = |t: &timeline::ClipTrack| t.name.starts_with('V');
        let title = title_measure(&p, clip);
        let rate = match (tracks.iter().find(|t| video(t)), title) {
            (_, Some((rate, _))) => rate,
            (Some(t), None) => {
                let c = self.media.clip(&t.media)?;
                (c.rate.num, c.rate.den)
            }
            (None, None) => (24000, 1001),
        };
        let frame = timeline::time::frame_flicks(rate.0, rate.1).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate.0, den = rate.1)))?;
        let mut len = 0;
        for t in &tracks {
            let l = if let (true, Some((_, length))) = (timeline::clip::is_generated_media(&t.media), title) {
                length
            } else if video(t) {
                let c = self.media.clip(&t.media)?;
                if c.is_still() { still_length(&p, clip) } else { c.frames() * frame }
            } else {
                let f = self.media.audio(&t.media)?;
                f.tracks.get(t.channel as usize).map_or(0, |c| c.samples as i64 * FLICKS_PER_SAMPLE)
            };
            len = len.max(l - t.offset);
        }
        if let Some(d) = p.clip_limit(clip)? {
            len = len.min(d);
        }
        // In a group's time, its angle's clip starts where the clip's time is 0 (never
        // before the group's own start).
        let from = group.map_or(0, |(_, _, offset)| ((-offset).max(0) + frame - 1) / frame * frame);
        let len = match group {
            Some((_, _, offset)) => len - (from + offset),
            None => len,
        };
        let dur = len / frame * frame;
        ensure!(dur > 0, tx!("clip {clip} is shorter than a frame"));
        let (seq, _) = p.add_sequence("source monitor", rate)?;
        for t in &tracks {
            p.add_track(seq, if video(t) { timeline::TrackKind::Video } else { timeline::TrackKind::Audio }, &t.name)?;
        }
        p.edit_source(&timeline::SourceEdit {
            kind: timeline::EditKind::Overwrite,
            sequence: seq,
            media: String::new(),
            clip: Some(shown),
            tracks: tracks.iter().map(|t| t.name.clone()).collect(),
            source_in: from,
            dur,
            // In the group's own time (filler before its angle starts), so a mark in the
            // source monitor is the group time an edit cuts from.
            at: from,
            patch: Default::default(),
            precision: None,
            props: Default::default(),
            sound_props: Default::default(),
            unpatched: None,
            picture_grid: None,
            from_sequence: None,
        })?;
        Ok((p, seq))
    }

    /// A session for `p`, held at frame `at` (clamped to it) once that frame is up.
    fn start(&mut self, mut p: Program, at: i64) -> Result<()> {
        let rate = p.rate;
        // A sequence's rate is one of SUPPORTED; a clip played alone may be at a high rate
        // (slow motion kept frame for frame).
        ensure!(rate.is_clip_rate(), tx!("{num}/{den} is not a supported frame rate", num = rate.num, den = rate.den));
        // Close the old session first: it holds the audio device.
        if self.session.take().is_some() {
            self.render.send(RenderMsg::CloseSession)?;
        }
        ensure!(p.tracks.len() <= audio::engine::MAX_TRACKS, tx!("at most {most} sound lanes (a sound track is one to three)", most = audio::engine::MAX_TRACKS));
        if p.sequence.is_some() {
            // Spare lanes, so a level, a pan or a new track played while playing is
            // swapped in rather than a new session.
            let to = (p.tracks.len() + SPARE_LANES).min(audio::engine::MAX_TRACKS);
            pad_lanes(&mut p, to);
        }
        // One urgent worker per layer, so a jump decodes every layer at once even while
        // the prefetch workers are busy.
        let decode = PoolConfig { urgent_workers: p.layers.len().max(2), ..p.decode };
        let hz = self.status.lock().unwrap().display_hz.max(1.0);
        let latency = self.settings.display_latency.unwrap_or((SAMPLE_RATE as f64 / hz).round() as i64);
        let cfg = TransportConfig {
            rate,
            audio: EngineConfig { channels: crate::buses::output().channels() as u16, ..EngineConfig::default() },
            pool: decode,
            pacer: PacerConfig { display_hz: hz, display_latency: latency, ..Default::default() },
            log_presents: false,
            audio_sets_end: p.sequence.is_some(),
            pacer_thread: false,
        };
        let mut transport = Transport::open(p.layers, p.tracks, cfg)?;
        transport.set_length(p.length);
        transport.set_sync_offset(self.settings.sync_offset)?;
        Self::send_mix(transport.audio(), &p.mix);
        let pacer = transport.take_pacer().expect("pacer");
        self.render.send(RenderMsg::WorkingSpace(self.space))?;
        let tallest = p.specs.iter().map(|s| s.descriptor.height).max().unwrap_or(0);
        self.render.send(RenderMsg::Session { pacer, specs: p.specs, canvas: p.canvas })?;
        self.render.send(RenderMsg::ViewLut(p.view_lut, p.monitor_lut))?;
        let id = transport.seek(at)?;
        transport.wait_applied(id, Duration::from_secs(2));
        self.maker.watch(Some(transport.watch()));
        self.renderer.watch(Some(transport.watch()));
        static SESSIONS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        self.session = Some(Session {
            serial: SESSIONS.fetch_add(1, std::sync::atomic::Ordering::Relaxed),
            color: p.color,
            tallest,
            shuttle_step: 1,
            transport,
            rate,
            canvas: p.canvas,
            asked: p.asked,
            layers: p.meta,
            decode: p.decode,
            sequence: p.sequence,
            clip: None,
            clip_source: None,
            timecode_start: 0,
            shape: p.shape,
            problems: p.problems,
            lanes: p.lanes,
            meters: p.meters.map(|m| (m, i64::MIN)),
        });
        self.apply_shuttle_cap();
        self.send_overlay(self.active);
        Ok(())
    }

    /// Set the session's shuttle step from the caps that apply to its tallest layer.
    fn apply_shuttle_cap(&mut self) {
        let Some(s) = &mut self.session else { return };
        let fps = s.rate.num as f64 / s.rate.den as f64;
        let cap = self.settings.shuttle_caps.iter().filter(|&(&h, _)| h <= s.tallest).map(|(_, &f)| f).min();
        s.shuttle_step = cap.map_or(1, |c| (fps / c.max(1) as f64).ceil() as i64).max(1);
        s.transport.set_shuttle_cap(s.shuttle_step);
    }

    /// Both monitors' sessions closed (the project closed), as CloseSession closes the active
    /// one's; the stream says the other is empty, as when an edit takes its sequence away.
    fn close_monitors(&mut self) -> Result<()> {
        self.set_gang(false)?;
        if self.session.take().is_some() {
            self.maker.watch(None);
            self.renderer.watch(None);
            self.render.send(RenderMsg::CloseSession)?;
        }
        if self.parked.session.take().is_some() {
            self.parked.render.send(RenderMsg::CloseSession)?;
            self.stream.transport(v1::Transport { monitor: self.other() as i32, ..Default::default() });
        }
        Ok(())
    }

    /// After an edit, play the edited sequence, swapped in where it is playing. One that
    /// changes its size, rate or number of sound tracks restarts the session at the same
    /// frame, doing the same thing.
    fn follow_timeline(&mut self) -> Result<()> {
        let Some(s) = &self.session else { return Ok(()) };
        let (canvas, decode) = (s.asked, s.decode);
        let (seq, clip) = (s.sequence, s.clip);
        let p = match (seq, clip) {
            (Some(seq), _) => self.sequence_program(seq, canvas, decode),
            (None, Some(clip)) => Ok(self.clip_program(clip, canvas, decode)?), // refused: it plays on as it was
            (None, None) => return Ok(()),
        };
        let mut p = match p {
            Ok(p) => p,
            Err(_) => {
                // The sequence is gone (undone, or the project closed): stop playing it.
                self.session = None;
                self.maker.watch(None);
                self.renderer.watch(None);
                self.render.send(RenderMsg::CloseSession)?;
                return Ok(());
            }
        };
        let s = self.session.as_mut().expect("session");
        // A new size, rate or sound track is a new session; other layers (a transition
        // laid in, a clip of a new shape) are swapped in where it is playing.
        let same = p.canvas == s.canvas && p.rate == s.rate && p.tracks.len() <= s.transport.audio().n_tracks() && s.transport.audio().channels() == crate::buses::output().channels();
        if same {
            pad_lanes(&mut p, s.transport.audio().n_tracks());
            // The sequence's color may be what changed.
            self.render.send(RenderMsg::ViewLut(p.view_lut, p.monitor_lut))?;
            let layers_same = p.shape.len() == s.shape.len()
                && p.shape.iter().zip(&s.shape).all(|(a, b)| a.track == b.track && a.spec.descriptor == b.spec.descriptor && a.spec.lut == b.spec.lut && (a.spec.group, a.spec.matte) == (b.spec.group, b.spec.matte));
            if !layers_same {
                // Before the program: the render thread takes its messages before the
                // next refresh, and a picture of more layers than it has shows them later.
                self.render.send(RenderMsg::Layers(p.specs.clone()))?;
                s.tallest = p.specs.iter().map(|s| s.descriptor.height).max().unwrap_or(0);
            } else {
                for (i, (a, b)) in p.shape.iter().zip(&s.shape).enumerate() {
                    if a.spec.placement != b.spec.placement {
                        self.render.send(RenderMsg::Placement(i, a.spec.placement))?;
                    }
                    if (a.spec.grades, a.spec.isolate, a.spec.finer, a.spec.curves) != (b.spec.grades, b.spec.isolate, b.spec.finer, b.spec.curves) {
                        self.render.send(RenderMsg::Grades(i, a.spec.grades, a.spec.isolate, a.spec.finer, a.spec.curves))?;
                    }
                    if a.spec.show != b.spec.show {
                        self.render.send(RenderMsg::Show(i, a.spec.show))?;
                    }
                    if (a.spec.transform, a.spec.comp, a.spec.frame, a.spec.linear, a.spec.effects, a.spec.mask) != (b.spec.transform, b.spec.comp, b.spec.frame, b.spec.linear, b.spec.effects, b.spec.mask) {
                        self.render.send(RenderMsg::Composite(i, a.spec))?;
                    }
                }
            }
            s.transport.set_length(p.length);
            s.transport.set_program(p.layers, p.tracks)?;
            Self::send_mix(s.transport.audio(), &p.mix);
            s.layers = p.meta;
            s.color = p.color;
            s.shape = p.shape;
            s.problems = p.problems;
            s.lanes = p.lanes;
            s.meters = p.meters.map(|m| (m, s.meters.as_ref().map_or(i64::MIN, |x| x.1)));
            if !layers_same {
                self.apply_shuttle_cap();
            }
            return Ok(());
        }
        // By the clock, not the picture on screen: a session restarted moments ago may
        // not have shown its frame yet.
        let frame = s.transport.playhead_frame();
        let (motion, looping) = (s.transport.motion(), s.transport.looping());
        let until = s.transport.until();
        let (timecode_start, clip_source) = (s.timecode_start, s.clip_source);
        self.start(p, frame)?;
        if let (None, Some(clip)) = (seq, clip) {
            // Still that clip's session: a new one forgot whose it was (a group turned
            // to an angle with another number of sound tracks left the source monitor
            // holding nothing to cut from).
            let s = self.session.as_mut().expect("session");
            s.clip = Some(clip);
            s.timecode_start = timecode_start;
            s.clip_source = clip_source;
        }
        let t = &mut self.session.as_mut().expect("session").transport;
        match (looping, motion) {
            (Some((from, to)), _) => {
                t.play_loop(from, to, true)?;
            }
            (None, Motion::Playing { num, den }) => {
                t.play_speed(num, den)?;
                t.set_until(until);
            }
            _ => {}
        }
        Ok(())
    }

    /// What plays' lanes as the audio engine mixes them: a stereo output's each by its
    /// gain and pan; a surround output's (the mix graph's channels, in order) each to its
    /// own channel of the device.
    fn send_mix(audio: &audio::engine::AudioEngine, mix: &[(f32, f32)]) {
        for (i, &(gain, pan)) in mix.iter().enumerate() {
            if audio.channels() == 2 {
                audio.set_mix(i, gain, pan);
            } else {
                audio.set_route(i, gain, i);
            }
        }
    }

    /// GetMeters: the active monitor's levels since the last call, and the mix's loudness.
    fn meters(&mut self) -> v1::Meters {
        let mut out = v1::Meters { momentary: f64::NEG_INFINITY, short_term: f64::NEG_INFINITY, integrated: f64::NEG_INFINITY, true_peak: f64::NEG_INFINITY, ..Default::default() };
        let Some(s) = self.session.as_mut() else {
            self.loudness.reset();
            return out;
        };
        let audio = s.transport.audio();
        let (lanes, master) = audio.take_peaks();
        // Lanes of one track are one meter; spare lanes (track 0, no items) none.
        for ((track, items), peak) in s.lanes.iter().zip(lanes) {
            if *track == 0 && items.is_empty() && s.sequence.is_some() {
                continue;
            }
            match out.tracks.iter_mut().find(|m| m.track == *track) {
                Some(m) => m.peak = m.peak.max(peak),
                None => out.tracks.push(v1::TrackMeter { track: *track, peak }),
            }
        }
        // Through buses, the tracks' and buses' levels come from the graph's log, at the
        // timeline samples played since the last GetMeters.
        if let Some((log, last)) = s.meters.as_mut() {
            let now = audio.clock().rendered_position();
            let from = if *last == i64::MIN { now - 4800 } else { *last };
            *last = now;
            for (who, peak) in log.peaks(from, now) {
                if let Some(t) = who.strip_prefix("track:").and_then(|t| t.parse::<u64>().ok()) {
                    match out.tracks.iter_mut().find(|m| m.track == t) {
                        Some(m) => m.peak = m.peak.max(peak),
                        None => out.tracks.push(v1::TrackMeter { track: t, peak }),
                    }
                } else if let Some(b) = who.strip_prefix("bus:") {
                    out.buses.push(v1::BusMeter { bus: b.to_string(), peak });
                }
            }
        }
        (out.master_left, out.master_right) = (master[0], master[1]);
        out.channels = audio.take_wide_peaks();
        self.tap.clear();
        audio.drain_tap(&mut self.tap);
        if self.tap.is_empty() {
            self.loudness.reset();
            return out;
        }
        self.loudness.process_interleaved(&self.tap);
        out.sounding = true;
        out.momentary = self.loudness.momentary();
        out.short_term = self.loudness.short_term();
        out.integrated = self.loudness.integrated();
        out.true_peak = self.loudness.true_peak_dbtp();
        out
    }

    /// A query answered on a thread of its own (characters_glue.rs): what it needs of
    /// the project taken now, on the engine's thread, and the work that reads the
    /// libraries, for that thread.
    fn aside(&mut self, kind: query::Kind) -> Result<characters_glue::Aside> {
        use query::Kind as Q;
        // (A transcript is its library's: asked for with or without a project open.)
        if let Q::Transcript(q) = kind {
            return Ok(Box::new(move || {
                let all: Vec<serde_json::Value> = q.media.iter().enumerate().map(|(k, m)| crate::edit_list::kept(m, q.stamps.get(k).map_or("", String::as_str), q.levels)).collect();
                Ok(query_reply::Kind::Transcripts(v1::Transcripts { json: serde_json::Value::Array(all).to_string() }))
            }));
        }
        self.editing.ensure_named(&format!("{kind:?}"), false)?;
        Ok(match kind {
            Q::InView(q) => {
                let job = self.in_view_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::InView(v1::InView { json: job()?.to_string() })))
            }
            Q::PersonPicture(q) => {
                let job = self.person_picture_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::PersonPicture(job()?)))
            }
            Q::TakeShots(q) => {
                let job = self.take_shots_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::TakeShots(v1::TakeShots { json: job()?.to_string() })))
            }
            Q::FindShots(q) => {
                let job = self.find_shots_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::FindShots(v1::FoundShots { json: job()?.to_string() })))
            }
            Q::FindFootage(q) => {
                let job = self.find_footage_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::FindFootage(v1::FoundFootage { json: job()?.to_string() })))
            }
            Q::ClipCharacters(q) => {
                let job = self.clip_characters_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::ClipCharacters(v1::ClipCharacters { json: job()?.to_string() })))
            }
            Q::OnScreen(q) => {
                let job = self.on_screen_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::OnScreen(v1::OnScreen { json: job()?.to_string() })))
            }
            Q::ScreenTime(q) => {
                let job = self.screen_time_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::ScreenTime(v1::ScreenTime { json: job()?.to_string() })))
            }
            Q::FindReadings(q) => {
                let job = self.find_readings_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::FindReadings(v1::Readings { json: job()?.to_string() })))
            }
            Q::ScriptSaid(q) => {
                let job = self.script_said_job(&q)?;
                Box::new(move || Ok(query_reply::Kind::ScriptSaid(v1::ScriptSaid { json: job()?.to_string() })))
            }
            Q::DialogueLine(q) => {
                let job = self.dialogue_line_job(&q)?;
                Box::new(move || Ok(dialogue_glue::line_reply(job()?)))
            }
            Q::Voices(_) => {
                let job = self.voices_job()?;
                Box::new(move || Ok(dialogue_glue::voices_reply(job()?)))
            }
            Q::QuoteVoice(q) => {
                let job = self.quote_voice_job(&q)?;
                Box::new(move || Ok(dialogue_glue::quote_reply(job()?)))
            }
            Q::Generators(q) => {
                let job = self.generators_job(&q)?;
                Box::new(move || Ok(generate_glue::generators_reply(job()?)))
            }
            Q::QuoteGenerate(q) => {
                let job = self.quote_generate_job(&q)?;
                Box::new(move || Ok(generate_glue::quote_reply(job()?)))
            }
            Q::GeneratePlan(q) => {
                let job = self.generate_plan_job(&q)?;
                Box::new(move || Ok(generate_glue::plan_reply(job()?)))
            }
            Q::Generated(q) => {
                let job = self.generated_job(&q)?;
                Box::new(move || Ok(generate_glue::generated_reply(job()?)))
            }
            Q::TitleFiles(q) => {
                let job = self.title_files_job(&q)?;
                Box::new(move || Ok(titles_glue::files_reply(job()?)))
            }
            Q::RunTitleScripts(q) => {
                let job = self.run_title_scripts_job(&q)?;
                Box::new(move || Ok(titles_glue::scripts_reply(job()?)))
            }
            Q::Credits(q) => Box::new(titles_glue::credits_job(&q)),
            _ => bail!("not a query answered on a thread of its own"),  // not text
        })
    }

    fn query(&mut self, q: v1::Query) -> Result<query_reply::Kind> {
        use query::Kind as Q;
        let kind = q.kind.ok_or_else(|| anyhow!("query has no kind"))?;  // not text
        self.sync_slates();
        // What it names, read first (not for the frequent ones that name nothing).
        // Asking about clips by id: those a bin not read keeps are answered from its index
        // row, not read (a bin opened shows its clips kept in other bins).
        if matches!(kind, Q::Objects(_) | Q::Clips(_) | Q::Thumbnails(_)) {
            self.editing.ensure_to_look(&format!("{kind:?}"), !matches!(kind, Q::Objects(_)))?;
        } else if !matches!(kind, Q::Ping(_) | Q::Status(_) | Q::Preferences(_) | Q::Project(_)) {
            self.editing.ensure_named(&format!("{kind:?}"), false)?;
        }
        Ok(match kind {
            Q::Ping(_) => query_reply::Kind::Pong(v1::Pong { engine_time_us: self.started.elapsed().as_micros() as u64, client: self.client }),
            Q::Status(_) => query_reply::Kind::Status(self.status()),
            Q::Project(q) => query_reply::Kind::Project(self.editing.project(&q)?),
            Q::Changes(c) => query_reply::Kind::Changes(self.editing.changes(c.since)?),
            Q::Objects(o) => query_reply::Kind::Objects(self.editing.objects(&o.kinds, &o.ids)?),
            Q::View(v) => query_reply::Kind::View(self.editing.view(v.target)?),
            Q::File(f) => query_reply::Kind::File(self.editing.file(f.id)?),
            Q::Slips(s) => query_reply::Kind::Slips(self.editing.slips(s.sequence)?),
            Q::Waveform(w) => query_reply::Kind::Waveform(self.waveform(&w)?),
            Q::Preferences(p) => query_reply::Kind::Preferences(v1::Preferences { values: self.preferences.get(&p.prefix) }),
            Q::Patch(q) => query_reply::Kind::Patch(self.editing.patch(q)?),
            Q::Clips(q) => query_reply::Kind::Clips(v1::ClipList { json: serde_json::to_string(&self.clips_info(&q.ids)?)? }),
            Q::Projects(q) if q.recent_only => query_reply::Kind::Projects(v1::ProjectList { json: recent_projects(&self.projects_ask_with(false)).to_string() }),
            Q::Projects(q) => query_reply::Kind::Projects(v1::ProjectList { json: list_projects_as(&self.projects_ask_with(q.media), q.media)?.to_string() }),
            Q::People(q) => query_reply::Kind::People(v1::PeopleList { json: self.people(&q.path)?.to_string() }),
            Q::BinView(_) => query_reply::Kind::BinView(v1::BinView { json: self.editing.bin_view()?.to_string() }),
            Q::RenderReads(q) => query_reply::Kind::RenderReads(self.render_reads(&q)?),
            Q::SearchWords(q) => query_reply::Kind::FoundWords(v1::FoundWords { json: self.search_words(&q)?.to_string() }),
            Q::IngestCheck(q) => {
                let p = self.editing.model()?.clone();
                query_reply::Kind::SyncReport(v1::SyncReport { json: crate::sync_report::check(&p, &mut self.media, &q.clips)?.to_string() })
            }
            Q::Takes(q) => query_reply::Kind::Takes(v1::Takes { json: self.takes(&q)?.to_string() }),
            Q::MulticamGrid(q) => query_reply::Kind::MulticamGrid(v1::MulticamGrid { json: self.multicam_grid_query(&q)?.to_string() }),
            Q::PlanIngest(q) => {
                let mut plan = plan_ingest(&q.paths)?;
                // What this machine measured it does with the batch's commonest picture.
                let said = self.analytics().and_then(|r| {
                    let k = plan["kinds"].get(0)?;
                    let what = k["what"].as_str()?;
                    let rate = k["rate"][0].as_f64()? / k["rate"][1].as_f64().filter(|d| *d > 0.0)?;
                    crate::analytics::advice(r, decode::PictureCodec::of_profile(what).name(), k["width"].as_u64()? as u32, k["height"].as_u64()? as u32, rate)
                });
                plan["advice"] = said.map_or(serde_json::Value::Null, serde_json::Value::from);
                query_reply::Kind::PlanIngest(v1::IngestPlan { json: plan.to_string() })
            }
            Q::Outside(q) => query_reply::Kind::Outside(v1::Outside { json: outside_json(&q.library)? }),
            Q::Track(q) => query_reply::Kind::Track(self.track_query(&q)?),
            Q::Inserts(q) => query_reply::Kind::Inserts(v1::Inserts { json: self.get_inserts(q.target, &q.bus)?.to_string() }),
            Q::Buses(q) => query_reply::Kind::Buses(v1::Buses { json: self.get_buses(q.sequence)?.to_string() }),
            Q::EqResponse(q) => query_reply::Kind::EqResponse(v1::EqResponse { json: self.get_eq_response(&q)?.to_string() }),
            Q::Captions(q) => query_reply::Kind::Captions(v1::Captions { json: self.get_captions(q.track)?.to_string() }),
            Q::Matte(q) => query_reply::Kind::Matte(v1::Matte { json: self.get_matte(q.item)?.to_string() }),
            Q::Paint(q) => query_reply::Kind::Paint(v1::Paint { json: self.get_paint(&q)?.to_string() }),
            Q::Stabilize(q) => query_reply::Kind::Stabilize(v1::Stabilize { json: self.get_stabilize(&q)?.to_string() }),
            Q::Shots(x) => query_reply::Kind::Shots(v1::Shots { json: self.get_shots(x.sequence)?.to_string() }),
            Q::Faces(_) => query_reply::Kind::Faces(v1::Faces { json: self.faces.jobs().to_string() }),
            Q::NearestCut(q) => query_reply::Kind::NearestCut(v1::NearestCut { json: self.nearest_cut_json(&q)?.to_string() }),
            Q::TransitionDefaults(q) => {
                ensure!(q.rate_num > 0 && q.rate_den > 0, tx!("GetTransitionDefaults needs a rate"));
                let mut d = self.transition_defaults((q.rate_num, q.rate_den));
                let counted: Result<Vec<i64>> = q.lengths.iter().map(|l| Ok(marks_edit::length_frames(&serde_json::from_str(l).with_context(|| tx!("a length is JSON, not {l:?}"))?, (q.rate_num, q.rate_den)))).collect();
                d["frames"] = counted?.into();
                query_reply::Kind::TransitionDefaults(v1::TransitionDefaults { json: d.to_string() })
            }
            Q::NewSequenceName(_) => query_reply::Kind::NewSequenceName(v1::NewSequenceName { name: self.new_sequence_name()?, format_json: self.new_sequence_format() }),
            Q::KeyValues(q) => query_reply::Kind::KeyValues(v1::KeyValues { json: self.key_values_json(&q)?.to_string() }),
            Q::Automation(_) => query_reply::Kind::Automation(v1::Automation { json: self.automation_json().to_string() }),
            Q::Ofx(x) => query_reply::Kind::Ofx(v1::OfxInfo { json: if x.item == 0 { crate::ofx_glue::get_plugins(x.brief) } else { self.get_ofx(x.item)? }.to_string() }),
            Q::Plugins(x) => query_reply::Kind::Plugins(v1::Plugins { json: crate::plugin_glue::get_plugins(x.brief).to_string() }),
            Q::InsertState(q) => query_reply::Kind::InsertState(v1::InsertState { json: self.get_insert_state(&q)?.to_string() }),
            Q::CaptionStyles(_) => query_reply::Kind::CaptionStyles(v1::CaptionStyles { json: serde_json::Value::Array(self.caption_styles()).to_string() }),
            Q::Spectrum(q) => query_reply::Kind::Spectrum(v1::Spectrum { json: self.get_spectrum(&q)?.to_string() }),
            Q::ChainPresets(_) => query_reply::Kind::ChainPresets(v1::ChainPresets { json: crate::inserts::presets().to_string() }),
            Q::EffectKinds(_) => query_reply::Kind::EffectKinds(v1::EffectKinds { json: crate::inserts::kinds_json().to_string() }),
            Q::Latency(q) => query_reply::Kind::Latency(v1::Latency { json: self.get_latency(q.sequence)?.to_string() }),
            Q::SyncMap(q) => query_reply::Kind::SyncMap(v1::SyncMap { json: crate::sync_map::get(self.editing.model()?, &q.clips, q.sources).to_string() }),
            Q::Libraries(q) => {
                let projects = if q.uses { Some(self.projects()?) } else { None };
                query_reply::Kind::Libraries(v1::LibraryList { json: libraries_info(projects.as_ref()).to_string() })
            }
            Q::MediaUse(q) => query_reply::Kind::MediaUse(v1::MediaUse { json: self.media_use(&q.keys)?.to_string() }),
            Q::ProjectsAndLibraries(_) => {
                let p = self.projects()?;
                query_reply::Kind::ProjectsAndLibraries(v1::ProjectsAndLibraries { json: project_media::projects_and_libraries(&p, &libraries_info(Some(&p)), self.own_library().as_deref()).to_string() })
            }
            Q::ProjectMedia(q) => query_reply::Kind::ProjectMedia(project_media::answer(&self.project_media_ask(q.others))?),
            Q::RenderPresets(_) => query_reply::Kind::RenderPresets(v1::RenderPresets { json: serde_json::to_string(&crate::output::presets())? }),
            Q::SequencePresets(_) => query_reply::Kind::SequencePresets(v1::SequencePresets { json: serde_json::to_string(timeline::format::PRESETS)? }),
            Q::Title(q) => {
                let info = self.title_info(q.target, (q.width, q.height))?;
                let mut reply = v1::TitleInfo { json: info.to_string(), ..Default::default() };
                if q.picture {
                    let (t, _) = title_of(self.editing.playing()?, q.target)?;
                    let canvas = (info["canvas"][0].as_u64().unwrap_or(0) as u32, info["canvas"][1].as_u64().unwrap_or(0) as u32);
                    let d = title::draw(&t, canvas).map_err(|e| anyhow!("{e}"))?;
                    (reply.rgba, reply.x, reply.y, reply.width, reply.height) = (d.rgba, d.x, d.y, d.width, d.height);
                }
                query_reply::Kind::Title(reply)
            }
            Q::ClipColour(q) => query_reply::Kind::ClipColour(v1::ClipColour { json: self.clip_colour(q.clip)?.to_string() }),
            Q::Meters(_) => query_reply::Kind::Meters(self.meters()),
            Q::Correction(q) => {
                let mut j = self.correction(q.target)?;
                if q.histogram || !q.pick.is_empty() {
                    ensure!(matches!(q.pick.len(), 0 | 2 | 4), tx!("pick is a point [x, y] or a box [left, top, right, bottom] in canvas pixels"));
                    let came = self.correction_came(q.target, j["kind"] == "track")?;
                    if q.histogram {
                        j["histogram"] = came.as_ref().map_or(serde_json::Value::Null, |(px, _)| {
                            let mut bins = vec![0u32; 256];
                            for p in px {
                                bins[(media::curves::split([p[0], p[1], p[2]]).0.clamp(0.0, 1.0) * 255.0).round() as usize] += 1;
                            }
                            serde_json::json!(bins)
                        });
                        // The same frame channel by channel: what the red, green and blue curves read.
                        j["histogram_channels"] = came.as_ref().map_or(serde_json::Value::Null, |(px, _)| {
                            let mut bins = vec![vec![0u32; 256]; 3];
                            for p in px {
                                for c in 0..3 {
                                    bins[c][(p[c].clamp(0.0, 1.0) * 255.0).round() as usize] += 1;
                                }
                            }
                            serde_json::json!(bins)
                        });
                    }
                    if !q.pick.is_empty() {
                        let (px, (w, h)) = came.ok_or_else(|| anyhow!(tx!("park the record monitor on the picture to pick a color from it")))?;
                        let b = if q.pick.len() == 2 { [q.pick[0] - 2.0, q.pick[1] - 2.0, q.pick[0] + 3.0, q.pick[1] + 3.0] } else { [q.pick[0].min(q.pick[2]), q.pick[1].min(q.pick[3]), q.pick[0].max(q.pick[2]), q.pick[1].max(q.pick[3])] };
                        let (x0, y0) = ((b[0].floor().max(0.0) as u32).min(w - 1), (b[1].floor().max(0.0) as u32).min(h - 1));
                        let (x1, y1) = ((b[2].ceil().max(0.0) as u32).clamp(x0 + 1, w), (b[3].ceil().max(0.0) as u32).clamp(y0 + 1, h));
                        let mut sum = [0.0f64; 3];
                        for y in y0..y1 {
                            for x in x0..x1 {
                                let p = px[(y * w + x) as usize];
                                for c in 0..3 {
                                    sum[c] += p[c] as f64;
                                }
                            }
                        }
                        let n = ((x1 - x0) * (y1 - y0)) as f64;
                        let color = sum.map(|v| (v / n) as f32);
                        let pick = media::curves::Qualifier::about(color);
                        j["picked"] = serde_json::json!({"color": color, "secondary": crate::correction::qualifier_json(&pick)});
                    }
                }
                query_reply::Kind::Correction(v1::CorrectionInfo { json: j.to_string() })
            }
            Q::Compositing(q) => query_reply::Kind::Compositing(v1::CompositingInfo { json: self.compositing(q.target)?.to_string() }),
            Q::Fonts(_) => query_reply::Kind::Fonts(v1::Fonts { families: title::fonts::families(), default_family: title::fonts::drawn_default() }),
            Q::Titler(q) => query_reply::Kind::Titler(self.titler_query(&q)?),
            Q::SubMasters(q) => query_reply::Kind::SubMasters(v1::SubMasters { json: self.sub_masters(q.sequence)?.to_string() }),
            Q::ColorManagement(_) => query_reply::Kind::ColorManagement(v1::ColorManagement { json: self.color_management()?.to_string() }),
            Q::Steps(q) => query_reply::Kind::Steps(v1::Steps { json: self.steps(q.limit as usize, q.sequence)?.to_string() }),
            Q::DialogueJobs(q) => query_reply::Kind::DialogueJobs(v1::DialogueJobs { json: self.dialogue.jobs(q.job)?.to_string() }),
            Q::VoiceOverSentence(q) => query_reply::Kind::VoiceOverSentence(v1::VoiceOverSentence { json: self.voice_over_sentence(&q)?.to_string() }),
            Q::ScriptParts(q) => query_reply::Kind::ScriptParts(v1::ScriptParts { json: dialogue_glue::script_parts(&q.script).to_string() }),
            Q::SyntheticSpeech(q) => query_reply::Kind::SyntheticSpeech(v1::SyntheticSpeech { json: self.synthetic_speech(q.sequence)?.to_string() }),
            Q::Markers(q) => query_reply::Kind::Markers(v1::Markers { json: self.markers(q.sequence, q.clip)?.to_string() }),
            Q::Words(q) => query_reply::Kind::Words(v1::Words { json: self.words(&q)?.to_string() }),
            Q::WordFixes(_) => query_reply::Kind::WordFixes(v1::WordFixes { json: self.word_fixes_json().to_string() }),
            Q::Pauses(q) => query_reply::Kind::Pauses(v1::Pauses { json: self.pauses(&q)?.to_string() }),
            Q::Characters(q) => query_reply::Kind::Characters(v1::Characters { json: self.characters_json(&q)?.to_string() }),
            Q::Transcript(_) | Q::InView(_) | Q::PersonPicture(_) | Q::TakeShots(_) | Q::FindShots(_) | Q::ClipCharacters(_) | Q::OnScreen(_) | Q::ScreenTime(_) | Q::FindReadings(_) | Q::ScriptSaid(_) | Q::DialogueLine(_) | Q::Voices(_) | Q::QuoteVoice(_) | Q::Generators(_) | Q::QuoteGenerate(_) | Q::GeneratePlan(_) | Q::Generated(_) | Q::TitleFiles(_) | Q::RunTitleScripts(_) | Q::Credits(_) | Q::FindFootage(_) => {
                bail!("answered on a thread of its own")  // not text
            }
            Q::TitlePresets(q) => query_reply::Kind::TitlePresets(v1::TitlePresets { json: self.title_presets(&q)?.to_string() }),
            Q::RollJobs(q) => query_reply::Kind::RollJobs(v1::RollJobs { json: self.rolls.jobs_json(q.job)?.to_string() }),
            Q::ParticlesLooks(q) => query_reply::Kind::ParticlesLooks(v1::ParticlesLooks { json: self.particles_looks(&q)?.to_string() }),
            Q::SettingsTable(_) => query_reply::Kind::SettingsTable(v1::SettingsTable { json: self.settings_table().to_string() }),
            Q::Folders(_) => query_reply::Kind::Folders(v1::Folders { json: folders_json().to_string() }),
            Q::ParticlesHere(q) => query_reply::Kind::ParticlesHere(v1::ParticlesHere { json: self.particles_here(&q)?.to_string() }),
            Q::FollowOn(q) => query_reply::Kind::FollowOn(v1::FollowOn { json: self.follow_on(&q)?.to_string() }),
            Q::Gather(_) => query_reply::Kind::Gather(v1::Gather { json: self.gather_json().to_string() }),
            Q::FileCheck(q) => query_reply::Kind::FileCheck(v1::FileCheck { json: self.file_check_json(&q.library).to_string() }),
            Q::Transcriber(_) => query_reply::Kind::Transcriber(v1::Transcriber { json: self.transcriber_json().to_string() }),
            Q::LongGopHelper(_) => query_reply::Kind::LongGopHelper(v1::LongGopHelper { json: crate::lghelper::state(crate::lghelper::on()).to_string() }),
            Q::ItemSettings(q) => query_reply::Kind::ItemSettings(v1::ItemSettings { json: self.item_settings(q.item)?.to_string() }),
            Q::ParticlesJobs(q) => query_reply::Kind::ParticlesJobs(v1::ParticlesJobs { json: self.particle_jobs.jobs_json(q.job)?.to_string() }),
            Q::GenerateJobs(q) => query_reply::Kind::GenerateJobs(v1::GenerateJobs { json: self.generation.jobs_json(q.job, &self.preference_json(crate::generate::TOOK).unwrap_or_default())?.to_string() }),
            Q::Scenes(q) => query_reply::Kind::Scenes(v1::Scenes { json: self.scenes_json(&q)?.to_string() }),
            Q::SuperTracks(q) => query_reply::Kind::SuperTracks(v1::SuperTracks { json: self.super_tracks_json(&q)?.to_string() }),
            Q::ItemTimes(q) => query_reply::Kind::ItemTimes(v1::ItemTimes { json: self.item_times_json(&q)?.to_string() }),
            Q::Shot(q) => query_reply::Kind::Shot(v1::Shot { json: self.shot_json(&q)?.to_string() }),
            Q::Playing(q) => query_reply::Kind::Playing(v1::Playing { json: self.playing_json(&q)?.to_string() }),
            Q::Script(q) => query_reply::Kind::Script(v1::ScriptInfo { json: self.script_json(&q)?.to_string() }),
            Q::SceneTakes(q) => query_reply::Kind::SceneTakes(v1::SceneTakes { json: self.scene_takes_json(&q)?.to_string() }),
            Q::SlateDifferences(q) => query_reply::Kind::SlateDifferences(v1::SlateDifferences { json: self.slate_differences_json(&q)?.to_string() }),
            Q::Selections(q) => query_reply::Kind::Selections(v1::Selections { json: self.selections_json(&q)?.to_string() }),
            Q::SuggestTakes(q) => query_reply::Kind::SuggestTakes(v1::SuggestedTakes { json: self.suggest_takes(&q)?.to_string() }),
            Q::EditList(_) => {
                self.read_edit_list_sources()?;
                query_reply::Kind::EditList(v1::EditListState { json: self.edit_list_state()?.to_string() })
            }
            Q::Storage(_) => query_reply::Kind::Storage(v1::StorageInfo {
                json: serde_json::Value::Array(
                    self.settings
                        .storage()
                        .into_iter()
                        .map(|(n, p, k)| {
                            serde_json::json!({"location": n, "path": p.display().to_string(), "keep_free_gb": k,
                                               "free_bytes": crate::storage::free_bytes(&p).unwrap_or(0), "total_bytes": crate::storage::total_bytes(&p).unwrap_or(0),
                                               "room": crate::storage::has_room(&p, k, 0)})
                        })
                        .collect(),
                )
                .to_string(),
            }),
            Q::FileName(f) => query_reply::Kind::FileName(v1::FileName { refused: ingest::names::check(&f.name).unwrap_or_default(), made: ingest::names::file_name(&f.name, "") }),
            Q::Compare(q) => {
                let p = self.editing.playing()?;
                let c = if q.base.is_empty() { p.compare(&q.a, &q.b)? } else { p.compare_three(&q.base, &q.a, &q.b)? };
                query_reply::Kind::Comparison(v1::Comparison { json: serde_json::to_string(&c)? })
            }
            Q::Transitions(q) => {
                let (rows, opening) = self.transitions(q.sequence, None, q.so_far)?;
                query_reply::Kind::Transitions(v1::Transitions { json: serde_json::Value::Array(rows).to_string(), opening: opening as u32 })
            }
            Q::Thumbnails(q) => query_reply::Kind::Thumbnails(self.thumbnails(&q)?),
            Q::Timeline(t) => query_reply::Kind::Timeline(self.editing.timeline(t.sequence, t.from, t.to, &t.annotation_kinds, &t.tracks, t.preview)?),
            Q::KeyBindings(_) => query_reply::Kind::KeyBindings(v1::KeyBindings {
                bindings: self
                    .settings
                    .keys
                    .0
                    .iter()
                    .map(|(k, &a)| v1::KeyBinding { key: k.clone(), action: action_to(a) as i32 })
                    .collect(),
            }),
            Q::ReadPixels(r) if r.matte_item != 0 => {
                // Originals asked for: the matte made from them, as the picture's read is,
                // not from the proxy auto holds the layer on (half-lb keyed and scaled up
                // put the matte's edge half a pixel off).
                if r.originals {
                    let w = self.wait_for_originals();
                    if w.is_err() {
                        self.media.choice.force_originals(false);
                    }
                    w?;
                }
                let px = self.read_matte_pixels(r.matte_item, [r.x, r.y, r.width, r.height]);
                // Held on originals until read.
                self.media.choice.force_originals(false);
                let px = px?;
                let mut bytes = Vec::with_capacity(px.len() * 16);
                for p in px {
                    for c in p {
                        bytes.extend_from_slice(&c.to_le_bytes());
                    }
                }
                query_reply::Kind::Pixels(v1::Pixels { width: r.width, height: r.height, rgba_f32: bytes })
            }
            Q::ReadPixels(r) => {
                if r.originals {
                    let w = self.wait_for_originals();
                    if w.is_err() {
                        self.media.choice.force_originals(false);
                    }
                    w?;
                }
                let (tx, rx) = channel();
                let sent = self.render.send(RenderMsg::ReadPixels { rect: [r.x, r.y, r.width, r.height], reply: tx });
                let px = sent.map_err(anyhow::Error::from).and_then(|_| Ok(rx.recv_timeout(Duration::from_secs(5))??));
                // Held on originals until read.
                self.media.choice.force_originals(false);
                let px = px?;
                let mut bytes = Vec::with_capacity(px.len() * 16);
                for p in px {
                    for c in p {
                        bytes.extend_from_slice(&c.to_le_bytes());
                    }
                }
                query_reply::Kind::Pixels(v1::Pixels { width: r.width, height: r.height, rgba_f32: bytes })
            }
            Q::ProxyAdvice(_) => {
                let (layers, before, after) = self.advice()?;
                let workers = self.session.as_ref().map_or(0, |s| s.decode.workers as u32);
                let name = |s: Option<Spec>| s.map(|s| s.to_string()).unwrap_or_default();
                query_reply::Kind::ProxyAdvice(v1::ProxyAdvice {
                    layers: layers
                        .into_iter()
                        .map(|(key, l, a)| v1::LayerAdvice {
                            media: key,
                            width: l.original.0,
                            height: l.original.1,
                            screen_width: l.screen.0,
                            screen_height: l.screen.1,
                            fill_width: l.fill.0,
                            fill_height: l.fill.1,
                            decode_ms: l.cost_us / 1000.0,
                            make: name(a.make),
                            plays: name(a.plays),
                            reason: a.reason,
                        })
                        .collect(),
                    load_originals: before,
                    load_advised: after,
                    workers,
                    budget: DECODE_BUDGET,
                })
            }
            Q::ListMedia(l) => query_reply::Kind::Media(list_media(&l)?),
        })
    }

    /// For a read that keeps or measures the picture (a clean plate, the eyedropper):
    /// parked, every layer's original shown and waited for as wait_for_originals does,
    /// true (the caller lets go with force_originals(false)); its error lets go itself.
    /// Moving, or no session, nothing waited for and false: what is shown is read, as a
    /// click while playing always was.
    fn hold_originals_if_parked(&mut self) -> Result<bool> {
        let moving = match self.session.as_ref() {
            Some(s) => s.transport.watch().moving.load(std::sync::atomic::Ordering::Relaxed),
            None => return Ok(false),
        };
        if moving {
            return Ok(false);
        }
        let w = self.wait_for_originals();
        if w.is_err() {
            self.media.choice.force_originals(false);
        }
        w?;
        Ok(true)
    }

    /// Parked, show every layer's original and wait until they are all on screen. They
    /// stay forced until the caller lets go.
    fn wait_for_originals(&mut self) -> Result<()> {
        let s = self.session.as_ref().context(tx!("no session open"))?;
        ensure!(!s.transport.watch().moving.load(std::sync::atomic::Ordering::Relaxed), tx!("originals are read only when parked"));
        self.media.choice.force_originals(true);
        // Each layer's original and its frame where it is parked. A layer showing nothing
        // is done only if it has nothing there: just after a session opens, or a seek,
        // nothing is on the textures yet.
        let wanted = s.transport.pieces_at(s.transport.playhead_frame());
        let t0 = Instant::now();
        let done = loop {
            let r = self.status.lock().unwrap().clone();
            let all = r.layers.len() == wanted.len()
                && r.layers.iter().zip(&wanted).all(|((_, shown), want)| match (shown, want) {
                    (_, None) => true,
                    (None, Some(_)) => false,
                    (Some((clip, n)), Some((orig, c))) => {
                        (*clip == orig.id && *n == *c) || orig.is_offline() || self.media.registry.info(*clip).is_some_and(|i| i.offline)
                    }
                });
            if all || t0.elapsed() > Duration::from_secs(5) {
                break all;
            }
            std::thread::sleep(Duration::from_millis(2));
        };
        ensure!(done, tx!("the originals did not reach the screen within 5 s"));
        Ok(())
    }

    fn maker_status(&self) -> v1::ProxyMakerStatus {
        let m = self.maker.status();
        let job = |j: &Job| format!("{} {}", j.key(), j.specs.iter().map(|s| s.to_string()).collect::<Vec<_>>().join(" + "));
        v1::ProxyMakerStatus {
            queued: m.queued.iter().map(job).collect(),
            making: m.making.as_ref().map(|(j, _)| j.key()).unwrap_or_default(),
            making_frame: m.making.as_ref().map_or(0, |(_, f)| *f),
            paused: m.paused,
            chunks_made: m.chunks_made,
            frames_made: m.frames_made,
            batch_done: m.batch_done,
            batch_total: m.batch_total,
            speed: m.speed,
            errors: m.errors,
            pause_while_playing: m.pause_while_playing,
            threads: m.threads as u32,
        }
    }

    /// Take the speed of copying frames to the GPU from the upload threads while
    /// playing. It falls quickly and rises slowly: a copy is slowest when the CPU is
    /// busiest, and that is what the budget must allow for.
    fn measure_copy(&mut self, moving: bool) {
        let st = self.status.lock().unwrap().stager;
        let (bytes, us) = (st.staged_bytes, st.stage_us);
        let (b0, u0) = self.budget.copied;
        // The totals start again when the stats are reset.
        let (db, du) = if bytes < b0 || us < u0 { (bytes, us) } else { (bytes - b0, us - u0) };
        if !moving {
            self.budget.copied = (bytes, us);
            return;
        }
        if db < COPY_SAMPLE_BYTES || du == 0 {
            return;
        }
        self.budget.copied = (bytes, us);
        let sample = db as f64 / du as f64;
        let was = self.settings.copy_mb_s;
        let now = match was {
            None => sample,
            Some(c) if sample < c => 0.5 * c + 0.5 * sample,
            Some(c) => 0.95 * c + 0.05 * sample,
        };
        self.settings.copy_mb_s = Some(now);
        if was.is_none_or(|c| (now - c).abs() > c * 0.05) {
            let _ = self.settings.save();
        }
    }

    /// Take up the open project's proxy mode when it changes (opening or closing a
    /// project, or an edit of its PROXY_MODE): the project's, else the machine's default.
    /// SetProxy changes the mode in between.
    fn follow_project_mode(&mut self) {
        let want = self.editing.model().ok().and_then(|p| match p.props.get(PROXY_MODE) {
            Some(timeline::Value::Text(t)) => Some(t.clone()),
            _ => None,
        });
        if want == self.budget.project_mode {
            return;
        }
        let name = want.clone().unwrap_or_else(|| self.settings.proxy_mode.clone());
        match ProxyChoice::parse_mode(&name) {
            Ok(m) => self.media.choice.set(m),
            Err(e) => eprintln!("{PROXY_MODE} {name:?}: {e:#}"),
        }
        self.budget.project_mode = want;
    }

    /// One thread's time to decode a frame of `clip` (an original or a proxy), measured
    /// on this machine the first time its kind is seen. None if not known and it cannot
    /// be measured now (while the picture moves, so as not to slow playback).
    fn decode_cost(&mut self, clip: &Clip, moving: bool) -> Result<Option<f64>> {
        // A title, color or still is drawn, not decoded.
        if clip.is_drawn() {
            return Ok(Some(0.0));
        }
        let d = clip.descriptor;
        let kind = match clip.spec {
            Some(spec) => format!("{}x{} {:?} {spec}", d.width, d.height, d.format),
            None => format!("{}x{} {:?}", d.width, d.height, d.format),
        };
        if let Some(&us) = self.settings.decode_us.get(&kind) {
            return Ok(Some(us));
        }
        // An original that is away is not decoded: it costs nothing, and is no reason
        // to put the whole decision off (it was, ten times a second, for as long as a
        // reel with one clip offline was open).
        if clip.is_offline() {
            return Ok(Some(0.0));
        }
        if moving || clip.made_chunks() == 0 {
            if !moving && self.budget.unmeasured.insert(kind.clone(), Instant::now()).is_none() {
                eprintln!("proxy budget: decoding {kind} not measured: none of it is made yet");
            }
            return Ok(None);
        }
        if self.budget.unmeasured.get(&kind).is_some_and(|t| t.elapsed() < MEASURE_AGAIN) {
            return Ok(None);
        }
        let workers = self.session.as_ref().map_or_else(|| std::thread::available_parallelism().map_or(6, |n| n.get()).min(MAX_DECODE_WORKERS), |s| s.decode.workers);
        let us = match proxies::measure_decode(clip, workers) {
            Ok(us) => us,
            Err(e) => {
                if self.budget.unmeasured.insert(kind.clone(), Instant::now()).is_none() {
                    eprintln!("proxy budget: decoding {kind} not measured (tried again each minute): {e:#}");
                }
                return Ok(None);
            }
        };
        self.budget.unmeasured.remove(&kind);
        self.settings.decode_us.insert(kind, us);
        self.settings.save().context(tx!("saving measured decode speeds"))?;
        Ok(Some(us))
    }

    /// Auto's budget: when anything it depends on changed (the layers, their size on
    /// screen, the mode, proxies made), work out again which clips must play from
    /// proxies so the timeline's heaviest moment fits this machine, and queue the
    /// proxies it lacks for making.
    fn follow_budget(&mut self, moving: bool) -> Result<()> {
        use std::hash::{Hash, Hasher};
        let Some(s) = self.session.as_ref() else {
            self.budget.floored.drain(..).for_each(|c| c.set_floor(None));
            return Ok(());
        };
        let mode = self.media.choice.get();
        let screen = s.transport.screen().read().unwrap().clone();
        let clips = s.transport.clips();
        let mut h = std::collections::hash_map::DefaultHasher::new();
        (s.serial, s.transport.generation(), &screen, s.canvas, format!("{mode:?}")).hash(&mut h);
        for (k, v) in &self.settings.location_read_mb_s {
            (k, v.to_bits()).hash(&mut h);
        }
        for c in &clips {
            c.id.hash(&mut h);
            for p in c.proxies() {
                (p.spec, p.made_chunks()).hash(&mut h);
            }
        }
        let key = h.finish();
        if self.budget.key == Some(key) {
            return Ok(());
        }
        if self.budget.put_off.is_some_and(|(k, m, t)| k == key && m == moving && t.elapsed() < BUDGET_PUT_OFF) {
            return Ok(());
        }
        self.budget.put_off = None;
        for c in self.budget.floored.drain(..) {
            c.set_floor(None);
        }
        self.budget.before = [0.0; 3];
        self.budget.after = [0.0; 3];
        self.budget.needed.clear();
        if mode != ProxyMode::Auto {
            self.budget.key = Some(key);
            return Ok(());
        }
        let r = self.status.lock().unwrap().clone();
        let (canvas, workers, rate) = (s.canvas, s.decode.workers, s.rate);
        let moments = s.transport.moments();
        let b = proxies::Budget {
            workers,
            frame_us: 1e6 * rate.den as f64 / rate.num as f64,
            decode: DECODE_BUDGET,
            copy_bytes_per_us: self.settings.copy_mb_s.unwrap_or(COPY_MB_S),
            copy_layer: COPY_LAYER_BUDGET,
            copy_total: COPY_TOTAL_BUDGET,
        };
        let mut floors: HashMap<i64, (Arc<Clip>, Spec)> = HashMap::new();
        let mut make: Vec<(String, Spec)> = Vec::new();
        // Media locations, with their speeds here: one not measured yet is, once parked.
        let locs: Vec<(String, PathBuf)> = self.settings.media_locations.at.iter().map(|(n, p)| (n.clone(), p.clone())).collect();
        let speeds: Vec<Option<f64>> = locs.iter().map(|(n, _)| self.settings.location_read_mb_s.get(n).copied()).collect();
        if !moving {
            for c in &clips {
                // The deepest location holding it, as the read rule below has it.
                if let Some(i) = crate::read_speed::location_of(&self.settings.media_locations.at, &c.path).and_then(|n| locs.iter().position(|(m, _)| m == n))
                    && speeds[i].is_none()
                    && self.budget.measured.insert(locs[i].0.clone())
                {
                    self.read_speeds.measure(&locs[i].0, c.path.clone());
                }
            }
        }
        for m in &moments {
            let mut shown = Vec::new();
            let mut of = Vec::new();
            for (i, c) in m.iter().enumerate() {
                let Some(c) = c else { continue };
                // Without a decode cost the moment cannot be judged yet: decide again
                // once parked.
                let Some(cost_us) = self.decode_cost(c, moving)? else {
                    self.budget.put_off = Some((key, moving, Instant::now()));
                    return Ok(());
                };
                let d = c.descriptor;
                let sc = screen.get(i).copied().unwrap_or((d.width, d.height));
                let rect = r.layers.get(i).map_or([0.0; 4], |l| l.0);
                let fill = fill_size(canvas, sc, rect, (d.width, d.height));
                let mut made = Vec::new();
                for p in c.proxies().into_iter().filter(|p| p.made_chunks() > 0) {
                    let Some(spec) = p.spec else { continue };
                    let Some(cost_us) = self.decode_cost(&p, moving)? else {
                        self.budget.put_off = Some((key, moving, Instant::now()));
                        return Ok(());
                    };
                    made.push(proxies::Made { spec, size: (p.descriptor.width, p.descriptor.height), bytes: p.descriptor.bytes(), cost_us });
                }
                shown.push(proxies::Shown { original: (d.width, d.height), bytes: d.bytes(), cost_us, screen: sc, fill, made });
                of.push(c.clone());
            }
            let mut n = proxies::needs(&shown, &b);
            // What the locations can read: a layer still on its original whose location
            // reads too slowly for all of them moves to a proxy.
            let reads: Vec<proxies::Read> = of
                .iter()
                .zip(&shown)
                .zip(&n.floor)
                .map(|((c, l), f)| {
                    let covered = l.screen.0 > 0 && l.screen.1 > 0 && l.made.iter().any(|m| m.size.0 as f64 >= l.screen.0 as f64 * 0.98 && m.size.1 as f64 >= l.screen.1 as f64 * 0.98);
                    proxies::Read {
                        location: crate::read_speed::location_of(&self.settings.media_locations.at, &c.path).and_then(|n| locs.iter().position(|(m, _)| m == n)),
                        file_bytes: c.file_bytes_per_frame(),
                        on_original: f.is_none() && !covered,
                        made: l.made.iter().map(|m| (m.spec, m.size.0 as u64 * m.size.1 as u64)).collect(),
                    }
                })
                .collect();
            let (rf, rm) = proxies::read_needs(&reads, &speeds, b.frame_us);
            for (i, f) in rf.into_iter().enumerate() {
                if f.is_some() {
                    n.floor[i] = f;
                }
            }
            for (i, k) in rm.into_iter().enumerate() {
                if k.is_some() && n.make[i].is_none() {
                    n.make[i] = k;
                }
            }
            for k in 0..3 {
                self.budget.before[k] = self.budget.before[k].max(n.before[k]);
                self.budget.after[k] = self.budget.after[k].max(n.after[k]);
            }
            for (c, f) in of.iter().zip(&n.floor) {
                if let Some(f) = *f {
                    let e = floors.entry(c.id).or_insert_with(|| (c.clone(), f));
                    if f.size.divisor() > e.1.size.divisor() {
                        e.1 = f;
                    }
                }
            }
            for (c, k) in of.iter().zip(&n.make) {
                if let Some(k) = *k
                    && !make.contains(&(c.key.clone(), k))
                {
                    make.push((c.key.clone(), k));
                }
            }
        }
        for (c, f) in floors.into_values() {
            c.set_floor(Some(f));
            self.budget.floored.push(c);
        }
        self.budget.needed = make.iter().map(|(k, spec)| format!("{k} {spec}")).collect();
        let jobs: Vec<Job> = make
            .into_iter()
            .filter(|m| self.budget.asked.insert(m.clone()))
            .filter_map(|(key, spec)| playback::locate_key(&key).ok().map(|(library, media)| Job { library: library.display().to_string(), media, specs: vec![spec] }))
            .collect();
        if !jobs.is_empty() {
            self.maker.add(jobs);
        }
        self.budget.key = Some(key);
        Ok(())
    }

    /// Proxy advice for the session's layers at the playhead: per layer its media key,
    /// what the advice saw, and what it says; then the decode load with originals and
    /// with the advice followed. Measures decode speed for kinds of clip not seen before.
    fn advice(&mut self) -> Result<(Vec<(String, LayerLoad, proxies::LayerAdvice)>, f64, f64)> {
        let r = self.status.lock().unwrap().clone();
        let s = self.session.as_ref().context(tx!("no session open"))?;
        let frame = s.transport.shown_frame();
        let screen = s.transport.screen().read().unwrap().clone();
        let pieces = s.transport.pieces_at(frame);
        let (canvas, workers, frame_us) = (s.canvas, s.decode.workers, 1e6 * s.rate.den as f64 / s.rate.num as f64);
        let mut found = Vec::new();
        let mut measured = false;
        for (i, piece) in pieces.iter().enumerate() {
            let Some((clip, _)) = piece else { continue };
            let d = clip.descriptor;
            let kind = format!("{}x{} {:?}", d.width, d.height, d.format);
            let cost = match self.settings.decode_us.get(&kind) {
                Some(&us) => us,
                None if clip.is_offline() => continue,
                None => {
                    let us = proxies::measure_decode(clip, workers)?;
                    self.settings.decode_us.insert(kind, us);
                    measured = true;
                    us
                }
            };
            let sc = screen.get(i).copied().unwrap_or((d.width, d.height));
            let rect = r.layers.get(i).map_or([0.0; 4], |l| l.0);
            let fill = fill_size(canvas, sc, rect, (d.width, d.height));
            let made = clip.proxies().iter().filter(|p| p.is_complete()).filter_map(|p| p.spec).collect();
            found.push((clip.key.clone(), LayerLoad { original: (d.width, d.height), screen: sc, fill, cost_us: cost, made }));
        }
        if measured {
            self.settings.save().context(tx!("saving measured decode speeds"))?;
        }
        let loads: Vec<LayerLoad> = found.iter().map(|f| f.1.clone()).collect();
        let (advice, before, after) = proxies::advise(&loads, workers, frame_us, DECODE_BUDGET);
        Ok((found.into_iter().zip(advice).map(|((k, l), a)| (k, l, a)).collect(), before, after))
    }

    /// The active monitor's window, from its render thread's status.
    fn viewer_status(&self, r: &RenderStatus) -> v1::ViewerStatus {
        let info = self.viewer.as_ref().map(|v| v.info()).unwrap_or_default();
        let own = r.viewer.is_some() && r.client_window == 0;
        v1::ViewerStatus {
            open: r.viewer.is_some(),
            width: r.viewer.map_or(0, |v| v.0),
            height: r.viewer.map_or(0, |v| v.1),
            window: r.client_window as u64,
            full_screen: own && info.full_screen,
            screen: if own { info.screen } else { String::new() },
            window_lost: r.window_lost.clone().unwrap_or_default(),
            screens: info.screens.into_iter().map(|(name, width, height, refresh_hz)| v1::Screen { name, width, height, refresh_hz }).collect(),
            display_hz: r.display_hz,
            shared: r.shared,
            shared_sync: r.shared_sync,
            viewer_socket: crate::shared_out::SOCKET.get().cloned().unwrap_or_default(),
        }
    }

    /// The active monitor (`active`) or, swapped in, the parked one, as status shows it.
    fn monitor_state(&self, active: bool) -> v1::MonitorState {
        let r = self.status.lock().unwrap().clone();
        let s = self.session.as_ref();
        v1::MonitorState {
            monitor: self.active as i32,
            active,
            session_open: s.is_some(),
            sequence: s.and_then(|s| s.sequence).unwrap_or(0),
            clip: s.and_then(|s| s.clip).unwrap_or(0),
            end_frame: s.and_then(|s| s.transport.end()).unwrap_or(0),
            timecode_start: s.map_or(0, |s| s.timecode_start),
            rate_num: s.map_or(0, |s| s.rate.num),
            rate_den: s.map_or(0, |s| s.rate.den),
            frame: s.map_or(0, |s| s.transport.frame()),
            playing: s.is_some_and(|s| matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0) && s.transport.limit() == Limit::None),
            viewer: Some(self.viewer_status(&r)),
            guides_json: guides_json(&self.guides(self.active)).to_string(),
            waveform_json: self.wave_setting(self.active).json().to_string(),
            title_editing: self.title_edit.as_ref().filter(|t| t.monitor == self.active).map_or(0, |t| t.target),
            canvas_width: s.map_or(0, |s| s.canvas.0),
            canvas_height: s.map_or(0, |s| s.canvas.1),
            ganged: self.gang.is_some(),
        }
    }

    fn parked_state(&mut self) -> v1::MonitorState {
        self.on_monitor(self.other(), |c| c.monitor_state(false))
    }

    fn status(&mut self) -> v1::Status {
        let r = self.status.lock().unwrap().clone();
        let mut st = v1::Status {
            working_space: space_to(r.working_space.unwrap_or(self.space)),
            commands: self.commands,
            preview: self.editing.preview_state(),
            render: Some(v1::RenderStats {
                frames: r.frames,
                composites: r.compositor.composites,
                uploads: r.compositor.uploads,
                upload_bytes: r.compositor.upload_bytes,
                max_upload_us: r.compositor.max_upload_us,
                max_composite_us: r.compositor.max_composite_us,
                missed_vsyncs: r.missed_vsyncs,
                late_hand_backs: r.late_hand_backs,
                max_interval_us: r.max_interval_us,
                display_hz: r.display_hz,
                gpu: r.gpu.clone(),
                viewer_stalls: r.viewer_stalls,
                direct_uploads: r.compositor.direct_uploads,
                staged: r.stager.staged,
                max_stage_us: r.stager.max_stage_us,
                upload_waits: r.upload_waits,
                device_resets: r.device_resets,
                #[cfg(unix)]
                max_gpu_us: crate::shared_out::max_gpu_us(),
                #[cfg(not(unix))]
                max_gpu_us: 0,
            }),
            viewer: Some(self.viewer_status(&r)),
            monitor: self.active as i32,
            monitors: {
                let mut both = vec![self.monitor_state(true), self.parked_state()];
                both.sort_by_key(|m| m.monitor);
                both
            },
            proxy_maker: Some(self.maker_status()),
            ingest_paused: self.ingester.paused(),
            ingest_fast_track: self.fast_track.on(),
            ingest: {
                // A library's id is found once for all its jobs' keys: finding it reads
                // the library's catalog, and a batch of a hundred files just in, each
                // asking, held the engine seconds on a NAS.
                let mut ids: HashMap<String, Option<String>> = HashMap::new();
                // The bin each job's clip is on its way into (IntoBin by its id), the open
                // project's only: a bin's id means nothing in another; and the bin of each
                // file cut at once while its copy is made.
                let open = self.editing.uid();
                let jobs = self.ingester.jobs();
                self.shown_bins.retain(|(l, n), _| jobs.iter().any(|j| &j.library == l && j.job == *n && shown_after(j)));
                let mut bins: HashMap<(&str, i64), u64> = self
                    .into_bins
                    .iter()
                    .filter(|b| b.project == open)
                    .filter_map(|b| Some(((b.ingest.as_ref()?.0.as_str(), b.ingest.as_ref()?.1), b.bin_id?)))
                    .collect();
                bins.extend(self.shown_bins.iter().map(|((l, n), b)| ((l.as_str(), *n), *b)));
                let keys = &mut self.ingested_keys;
                jobs
                .into_iter()
                .map(|j| v1::IngestJob {
                    bin: bins.get(&(j.library.as_str(), j.job)).copied().unwrap_or(0),
                    key: if j.media > 0 {
                        keys.entry((j.library.clone(), j.media))
                            .or_insert_with(|| match ids.entry(j.library.clone()).or_insert_with(|| crate::libraries::id(&j.library).ok()) {
                                Some(id) => format!("{id}#{}", j.media),
                                None => format!("{}#{}", j.library, j.media),
                            })
                            .clone()
                    } else {
                        String::new()
                    },
                    library: j.library,
                    job: j.job,
                    source: j.source,
                    state: j.state,
                    note: j.note,
                    seconds: j.seconds,
                    media: j.media,
                    progress: j.progress,
                    seconds_left: j.seconds_left,
                    moved_library: j.moved_to.as_ref().map(|m| m.0.clone()).unwrap_or_default(),
                    moved_job: j.moved_to.as_ref().map_or(0, |m| m.1),
                    served: j.served,
                })
                .collect()
            },
            open_proxy_pieces: cache::clip::open_pieces() as u32,
            line_up: self.line_up_progress(),
            looking: self.looking(),
            dialogue: self.dialogue.progress(),
            generating: self.generation.progress(),
            rolls: self.rolls.progress(),
            particles: self.particle_jobs.progress(),
            file_check: self.file_check_progress(),
            faces: Some({
                let p = self.faces.progress();
                v1::FacesProgress { queued: p.queued, running: p.running, done: p.done, failed: p.failed, skipped: p.skipped, waiting: p.waiting, seconds_left: p.seconds_left, workers: p.workers, listing: p.listing }
            }),
            transcribing: self
                .transcriber
                .jobs()
                .into_iter()
                .map(|j| v1::TranscribeJob {
                    key: j.key,
                    state: j.state,
                    note: j.note,
                    progress: j.progress,
                    seconds_left: j.seconds_left,
                    words: j.words,
                    seconds: j.seconds,
                    speakers_only: j.speakers_only,
                    speakers: j.speakers as i32,
                    stage: j.stage,
                })
                .collect(),
            peaks_making: self.media.peaks_making() as u32,
            join_fade_ms: self.settings.join_fade_ms,
            sync_rules: self.settings.sync_rules,
            media_locations: self.settings.media_locations.at.iter().map(|(n, p)| (n.clone(), p.display().to_string())).collect(),
            unknown_locations: ingest::locations::unknown(),
            linked_locations: self.settings.media_locations.linked.iter().filter(|n| self.settings.media_locations.at.contains_key(*n)).cloned().collect(),
            read_only_locations: self.settings.media_locations.read_only.iter().filter(|n| self.settings.media_locations.at.contains_key(*n)).cloned().collect(),
            // The mode and its rest with no session too: the monitors' proxy buttons and
            // Settings show it before anything is loaded.
            proxy: match self.media.choice.get() {
                ProxyMode::Off => "off".into(),
                ProxyMode::Auto => "auto".into(),
                ProxyMode::Proxies => "proxies".into(),
                ProxyMode::Fixed(s) => s.to_string(),
            },
            proxy_rest_ms: self.media.choice.rest().map_or(-1, |d| d.as_millis() as i32),
            location_proxy: self.settings.location_proxy.clone().into_iter().collect(),
            location_ingest_proxy: self.settings.location_ingest_proxy.clone().into_iter().collect(),
            location_read_mb_s: self.settings.location_read_mb_s.clone().into_iter().collect(),
            location_measuring: self.read_speeds.measuring(),
            words_indexed: self.word_index.as_ref().map_or(0, |w| w.counts().0),
            words_pending: self.word_index.as_ref().map_or(0, |w| w.counts().1),
            summaries_reading: crate::transcribing::summaries_reading(),
            bin_reading: self.bins.as_ref().map(|j| v1::BinReading {
                what: j.what.clone(),
                done: j.received.min(j.total) as u32,
                total: j.total as u32,
                paused: j.paused,
            }),
            relinked: {
                self.relinked.extend(ingest::catalog::take_relinks().into_iter().map(|r| format!("{}#{} {} -> {}", ingest::catalog::read_id(Path::new(&r.library)).unwrap_or(r.library), r.media, r.was, r.now.display())));
                self.relinked.clone()
            },
            renders: self
                .renderer
                .jobs()
                .into_iter()
                .map(|j| v1::RenderJob {
                    timeline: j.preset == crate::output::TIMELINE_PRESET,
                    background: j.background,
                    id: j.id,
                    sequence: j.sequence,
                    preset: j.preset,
                    path: j.path.display().to_string(),
                    state: j.state.into(),
                    done: j.done,
                    seconds: j.seconds,
                    seconds_left: j.seconds_left,
                    note: j.note,
                })
                .collect(),
            output_folder: self.output_folder().display().to_string(),
            output_folder_set: self.settings.output_folder.is_some(),
            render_takeover: self.settings.render_takeover,
            renders_version: self.making.version,
            analytics: self.analytics_status(),
            passes: self.passes.views(),
            waveforms: {
                let (left, made, held, problem) = crate::waveforms::status();
                Some(v1::Waveforms { left: left as u32, made: made as u32, held, problem: problem.unwrap_or_default() })
            },
            optical_flow: {
                let (left, made, held, problem) = crate::flow::status();
                Some(v1::OpticalFlow { left: left as u32, made: made as u32, held, problem: problem.unwrap_or_default() })
            },
            ai_policy_json: if self.editing.path().is_some() { self.editing.ai_policy().to_string() } else { String::new() },
            renders_ask: self.making.ask.as_ref().map(|(b, lines, _)| format!("{:.1} GB|{}", *b as f64 / 1e9, lines.join("\n"))).unwrap_or_default(),
            plugins_stopped: plugins::all_stopped().into_iter().map(|(slot, kind, why)| format!("{slot}|{kind}|{why}")).collect(),
            plugins_editing: plugins::editors(),
            scopes: Some({
                let s = self.scopes.1.lock().unwrap();
                v1::ScopesState {
                    windows: s.windows.iter().map(|&(window, k)| v1::ScopeWindow { window, kind: k.name().into() }).collect(),
                    frames: s.frames,
                    max_us: s.max_us,
                    window_lost: s.window_lost.clone().unwrap_or_default(),
                }
            }),
            machine: crate::machine::this().name.clone(),
            user: crate::machine::this().user.clone(),
            project_lock: self.project_lock(),
            holds: if self.editing.path().is_some() { self.lock.holds.clone() } else { Vec::new() },
            working: if self.editing.path().is_some() { self.lock.working.clone() } else { Vec::new() },
            asks: if self.editing.path().is_some() { self.lock.asks.clone() } else { Vec::new() },
            idle_release: self.editing.model().ok().map(|p| {
                let (on, minutes, by, at) = idle_release(p);
                v1::IdleRelease { on, minutes, by, at }
            }),
            idle: self.lock.idle,
            storage: self.settings.storage.iter().map(|(n, gb)| v1::StorageDestination { location: n.clone(), keep_free_gb: *gb }).collect(),
            // Settings, said whether or not a session is open (settings exported with none
            // open hold them as they are).
            shuttle_caps: self.settings.shuttle_caps.iter().map(|(&h, &f)| v1::ShuttleCap { min_height: h, pictures_per_second: f }).collect(),
            shuttle_proxies: self.settings.shuttle_proxies,
            ..Default::default()
        };
        let Some(s) = &mut self.session else { return st };
        st.session_open = true;
        st.color = s.color.to_string();
        st.rate_num = s.rate.num;
        st.rate_den = s.rate.den;
        st.width = s.canvas.0;
        st.height = s.canvas.1;
        st.position = s.transport.position();
        st.frame = s.transport.frame();
        if let Some((from, to)) = s.transport.looping() {
            st.r#loop = Some(v1::LoopState { on: true, from, to });
        }
        let limit = s.transport.limit();
        // Playback that ran into a bound has stopped there.
        (st.motion_num, st.motion_den) = match s.transport.motion() {
            Motion::Playing { num, den } if limit == Limit::None => (num, den),
            _ => (0, 1),
        };
        st.limit = match limit {
            Limit::None => v1::TimelineLimit::None,
            Limit::Start => v1::TimelineLimit::Start,
            Limit::End => v1::TimelineLimit::End,
        } as i32;
        st.end_frame = s.transport.end().unwrap_or(0);
        st.display_latency = s.transport.display_latency();
        st.sync_offset = s.transport.sync_offset();
        st.sequence = s.sequence.unwrap_or(0);
        st.shuttle_step = s.shuttle_step;
        st.show_originals = self.media.choice.show_originals();
        let bg = &self.budget;
        st.proxy_budget = Some(v1::ProxyBudget {
            decode_originals: bg.before[0],
            copy_layer_originals: bg.before[1],
            copy_total_originals: bg.before[2],
            decode: bg.after[0],
            copy_layer: bg.after[1],
            copy_total: bg.after[2],
            budget_decode: DECODE_BUDGET,
            budget_copy_layer: COPY_LAYER_BUDGET,
            budget_copy_total: COPY_TOTAL_BUDGET,
            copy_mb_s: self.settings.copy_mb_s.unwrap_or(COPY_MB_S),
            needed: bg.needed.clone(),
        });
        let screen = s.transport.screen().read().unwrap().clone();
        let at = s.transport.pieces_at(r.shown_frame);
        st.problems = s.problems.iter().map(|(item, reason)| v1::PlaybackProblem { item: *item, reason: reason.clone() }).collect();
        // What each item is heard at: its lanes' gains times the level its pieces carry
        // (a lane is one per pan, each piece with its own level), summed over its lanes (a
        // piece off the track's pans plays hard left and hard right), the items heard
        // alike on a track as one entry.
        let mut mix: Vec<v1::MixLane> = Vec::new();
        let mut heard: Vec<(u64, u64, f32, f32)> = Vec::new();
        for (i, (track, items)) in s.lanes.iter().enumerate() {
            let (left, right) = s.transport.audio().mix(i);
            if items.is_empty() {
                if *track != 0 || s.sequence.is_none() {
                    mix.push(v1::MixLane { track: *track, items: Vec::new(), left, right });
                }
                continue;
            }
            for &(item, level) in items {
                match heard.iter_mut().find(|h| h.0 == *track && h.1 == item) {
                    Some(h) => {
                        h.2 += left * level;
                        h.3 += right * level;
                    }
                    None => heard.push((*track, item, left * level, right * level)),
                }
            }
        }
        for (track, item, left, right) in heard {
            match mix.iter_mut().find(|m| m.track == track && !m.items.is_empty() && m.left == left && m.right == right) {
                Some(m) => m.items.push(item),
                None => mix.push(v1::MixLane { track, items: vec![item], left, right }),
            }
        }
        st.mix = mix;
        let parked = !matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0);
        let not_made: Vec<Option<(Spec, String)>> = at
            .iter()
            .map(|p| p.as_ref().and_then(|(c, n)| Some((c.not_made(*n, parked)?, c.path.file_name().map(|f| f.to_string_lossy().into_owned()).unwrap_or_default()))))
            .collect();
        let media = &self.media;
        st.layers = s
            .layers
            .iter()
            .enumerate()
            .map(|(i, l)| {
                let (rect, shown) = r.layers.get(i).copied().unwrap_or(([0.0; 4], None));
                let info = shown.and_then(|x| media.registry.info(x.0));
                v1::LayerStatus {
                    media_id: l.media_id,
                    path: l.path.display().to_string(),
                    fit: fit_to(l.fit),
                    x: rect[0],
                    y: rect[1],
                    width: rect[2],
                    height: rect[3],
                    shown_frame: shown.map_or(-1, |x| x.1),
                    track: l.track,
                    media: info.as_ref().map(|i| i.key.clone()).unwrap_or_default(),
                    proxy: info.as_ref().and_then(|i| i.spec).map(|s| s.to_string()).unwrap_or_default(),
                    offline: info.as_ref().is_some_and(|i| i.offline),
                    screen_width: screen.get(i).map_or(0, |s| s.0),
                    screen_height: screen.get(i).map_or(0, |s| s.1),
                    proxy_floor: at.get(i).cloned().flatten().and_then(|(c, _)| c.floor()).map(|f| f.to_string()).unwrap_or_default(),
                    proxy_not_made: not_made.get(i).cloned().flatten().map(|(s, _)| s.to_string()).unwrap_or_default(),
                    not_made_file: not_made.get(i).cloned().flatten().map(|(_, f)| f).unwrap_or_default(),
                }
            })
            .collect();
        let p = s.transport.pacer_stats();
        st.pacer = Some(v1::PacerStats {
            ticks: p.ticks,
            late_ticks: p.late_ticks,
            stale_ticks: p.stale_ticks,
            max_drift: p.max_drift,
            max_tick_us: p.max_tick_us,
            settles: p.settles,
            max_settle_us: p.max_settle_us,
            shown_frame: r.shown_frame,
            frames_shown: r.frames_shown,
            max_land_us: p.max_land_us,
            settle_late_ticks: p.settle_late_ticks,
            max_reverse_wait_us: p.max_reverse_wait_us,
        });
        let a = s.transport.audio().stats();
        st.audio = Some(v1::AudioStats {
            xruns: a.xruns,
            starved_frames: a.starved_frames,
            callback_overruns: a.callback_overruns,
            timestamp_jumps: a.timestamp_jumps,
            max_callback_us: a.max_callback_us,
            device: s.transport.audio().device_name.clone(),
            realtime_overruns: audio::engine::realtime_overruns(),
            realtime: s.transport.audio().realtime_status().unwrap_or_default(),
            output: audio::graph::Layout::ALL.into_iter().find(|l| l.channels() == s.transport.audio().channels()).map_or("stereo", |l| l.name()).to_string(),
            output_problem: crate::buses::output_problem(),
        });
        st.decode = Some(v1::DecodeStats {
            frames_decoded: s.transport.pool().frames_decoded(),
            cache_bytes: s.transport.pool().cache_bytes(),
            workers: s.decode.workers as u32,
            slice_threads: s.decode.slice_threads as u32,
            urgent_threads: s.decode.urgent_threads as u32,
            max_urgent_us: s.transport.pool().urgent_stats().0,
            max_urgent_decode_us: s.transport.pool().urgent_stats().1,
            max_urgent_read_us: s.transport.pool().urgent_stats().2,
            warming: s.transport.pool().warming(),
        });
        st
    }
}

/// The clip and the time in it that a sequence shows at `at` (flicks into it; None: its
/// first picture): the topmost picture item playing there, through nested sequences.
fn sequence_poster(p: &timeline::Project, seq: u64, at: Option<i64>, depth: u32) -> Option<(u64, i64)> {
    let s = p.sequence(seq).ok()?;
    if depth > 8 {
        return None;
    }
    let mut pics: Vec<&timeline::Track> = s.tracks.iter().filter(|t| t.kind == timeline::TrackKind::Video).collect();
    pics.sort_by_key(|t| std::cmp::Reverse(t.number));
    let at = at.or_else(|| pics.iter().filter_map(|t| t.items.first().map(|i| i.start)).min())?;
    pics.iter().find_map(|t| {
        let it = t.item_at(at)?;
        let inside = it.source_at(at);
        match &it.source {
            timeline::Source::Clip { clip, .. } => Some((*clip, inside)),
            timeline::Source::Sequence { sequence } => sequence_poster(p, *sequence, Some(inside), depth + 1),
            timeline::Source::Media { .. } | timeline::Source::Caption { .. } => None,
        }
    })
}

/// The frame of `rate` that time `t` (flicks) falls in.
fn frame_at(rate: Rate, t: i64) -> i64 {
    (t as i128 * rate.num as i128).div_euclid(timeline::time::FLICKS_PER_SECOND as i128 * rate.den as i128) as i64
}

/// A folder of its own under `root` named `name` (`-2`, `-3` added while one is there):
/// one already there, another library's or not one, is left alone.
fn fresh_folder(root: &Path, name: String) -> PathBuf {
    let mut dir = root.join(&name);
    let mut n = 2;
    while dir.exists() {
        dir = root.join(format!("{name}-{n}"));
        n += 1;
    }
    dir
}

/// No storage destination has room for `what`: each one's free and kept space said.
fn no_room(dests: &[(String, PathBuf, f64)], what: &str) -> anyhow::Error {
    let free: Vec<String> = dests.iter().map(|(n, p, k)| format!("{n} {:.0} GB free, {k:.0} kept", crate::storage::free_bytes(p).unwrap_or(0) as f64 / crate::storage::GB)).collect();
    anyhow!(tx!("no storage destination has room for {what}: {free}", free = free.join("; ")))
}

/// What moves project `p` from media `from` to `to`: every clip track playing `from`
/// plays `to` (so every item cut from those clips does), and every item placed straight
/// from `from` plays `to`, the same channels and times. The changes, and how many clips
/// and items they change.
fn relink_changes(p: &timeline::Project, from: &str, to: &str) -> Result<(Vec<timeline::Change>, usize, usize)> {
    use timeline::clip::{CLIP, TRACKS};
    let mut changes = Vec::new();
    let mut clips = 0;
    for o in p.objects.values().filter(|o| o.kind == CLIP) {
        let Some(v) = o.props.get(TRACKS) else { continue };
        let mut tracks: Vec<timeline::clip::ClipTrack> = serde_json::from_value(serde_json::to_value(v)?)?;
        if !tracks.iter().any(|t| t.media == from) {
            continue;
        }
        for t in tracks.iter_mut().filter(|t| t.media == from) {
            t.media = to.to_string();
        }
        changes.push(timeline::Change::SetProp { target: o.id, key: TRACKS.into(), value: Some(timeline::clip::tracks_value(&tracks)) });
        clips += 1;
    }
    let mut items = 0;
    for s in p.sequences.values() {
        for t in &s.tracks {
            for it in &t.items {
                if let timeline::Source::Media { media, channel } = &it.source
                    && media == from
                {
                    let mut new = it.clone();
                    new.source = timeline::Source::Media { media: to.to_string(), channel: *channel };
                    changes.push(timeline::Change::RemoveItem { track: t.id, item: it.clone() });
                    changes.push(timeline::Change::AddItem { track: t.id, item: new });
                    items += 1;
                }
            }
        }
    }
    Ok((changes, clips, items))
}

/// The project setting naming a project's owner ({"name", "by", "at"}): who deletes its
/// library's media (docs/media-tool.md, Deleting).
const PROJECT_OWNER: &str = "owner";

/// A piece of a clip being taken in (KeepFootage): once in, the cuts within it relinked.
#[derive(Clone, serde::Serialize, serde::Deserialize)]
struct KeptPiece {
    /// The ingest job (its library folder and id).
    library: String,
    job: i64,
    /// The clip it was cut from, its folder and id there.
    from: String,
    from_dir: PathBuf,
    from_id: i64,
    /// Where the piece is in that clip, flicks; and its start in seconds.
    start: i64,
    end: i64,
    start_secs: f64,
}

/// Where the pieces being kept are noted while their ingests run, beside the settings: an
/// engine stopped before they are in relinks them when it next runs (kept only in memory,
/// the pieces were taken in and nothing ever cut to them).
fn kept_file() -> PathBuf {
    crate::settings::path().with_file_name("kept-pieces.json")
}

fn kept_read() -> Vec<KeptPiece> {
    std::fs::read_to_string(kept_file()).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default()
}

fn kept_write(pieces: &[KeptPiece]) {
    let r = if pieces.is_empty() {
        match std::fs::remove_file(kept_file()) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e),
            _ => Ok(()),
        }
    } else {
        serde_json::to_vec(pieces).map_err(std::io::Error::other).and_then(|t| shared::write_whole(&kept_file(), &t))
    };
    if let Err(e) = r {
        eprintln!("noting the pieces being kept in {}: {e}", kept_file().display());
    }
}

const FLICKS: i64 = timeline::time::FLICKS_PER_SECOND;

/// The start of frame `n` at `rate`, flicks.
fn frame_flicks(n: i64, rate: (i64, i64)) -> i64 {
    (n as i128 * FLICKS as i128 * rate.1 as i128 / rate.0 as i128) as i64
}

/// The frame `f` flicks falls in (`ceil`: the frame from which it is past).
pub(crate) fn flicks_frame(f: i64, rate: (i64, i64), ceil: bool) -> i64 {
    let (a, b) = (f as i128 * rate.0 as i128, FLICKS as i128 * rate.1 as i128);
    (if ceil { (a + b - 1).div_euclid(b) } else { a.div_euclid(b) }) as i64
}

/// The clip a subclip is (followed to the end), or `clip` itself.
fn root_clip(p: &timeline::Project, mut clip: timeline::Id) -> timeline::Id {
    for _ in 0..8 {
        match p.subclip(clip) {
            Ok(Some((of, _, _))) => clip = of,
            _ => break,
        }
    }
    clip
}

/// What the cuts of `p` use of media `key`: each item's stretch of the file, flicks.
pub(crate) fn used_spans(p: &timeline::Project, key: &str) -> Vec<(i64, i64)> {
    let mut out = Vec::new();
    for s in p.sequences.values() {
        for t in &s.tracks {
            for it in &t.items {
                if let Ok(Some((media, _, off))) = p.resolve(&it.source)
                    && media == key
                {
                    let (a, b) = (it.source_in + off, it.source_at(it.end()) + off);
                    out.push((a.min(b), a.max(b)));
                }
            }
        }
    }
    out
}

/// The files put by hand in the folders of `parts` (a library's), each with where it came
/// from if another library this machine can read knows it: (its part's folder, the file,
/// its row for TakeInMedia's answer). Only `paths`, if any are named. Reads the folders
/// and the catalogs: on a thread of its own when only asked about (a dry run).
fn stray_files(parts: &[crate::libraries::Part], paths: &[String]) -> Result<Vec<(PathBuf, PathBuf, serde_json::Value)>> {
    use serde_json::{Value, json};
    // Every other library this machine can read, to find where each came from.
    let others: Vec<PathBuf> = crate::libraries::all().into_iter().map(|(_, p, _)| p).filter(|p| p.join("catalog.db").exists() && !parts.iter().any(|q| &q.dir == p)).collect();
    let mut files: Vec<(PathBuf, PathBuf, Value)> = Vec::new();
    for part in parts.iter().filter(|p| p.online) {
        // Only a part that is there: opening a catalog makes one, and a library removed
        // while it was being looked through (on a thread, for a dry run) came back empty.
        if !part.dir.join("catalog.db").is_file() {
            continue;
        }
        let cat = Catalog::open(&part.dir)?;
        let elsewhere = ingest::catalog::written_elsewhere(&part.dir);
        for path in cat.strays()? {
            if !paths.is_empty() && !paths.iter().any(|p| Path::new(p) == path) {
                continue;
            }
            let bytes = std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0);
            let mut row = json!({"path": path.display().to_string(), "bytes": bytes, "from": "", "from_library": "", "moved": false, "to": "", "job": null,
                                 "refused": elsewhere.as_ref().map(|w| format!("this part is written on {w}: take it in there"))});
            // Each looked in read only: nothing is written to another library to ask it.
            for o in &others {
                if let Some((library, id, here)) = ingest::catalog::same_media_in(o, &path) {
                    // A catalog that never had an id (older than ids) is given one, as
                    // before: the one case a library is written to here.
                    let library = match library {
                        Some(l) => l,
                        None => Catalog::open(o)?.id()?,
                    };
                    row["from"] = json!(format!("{library}#{id}"));
                    row["from_library"] = json!(o.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default());
                    row["moved"] = json!(!here);
                    break;
                }
            }
            files.push((part.dir.clone(), path, row));
        }
    }
    Ok(files)
}

/// GetOutside's answer for `library`: the files it uses outside its parts' folders, by folder.
fn outside_json(library: &str) -> Result<String> {
    let whole = crate::libraries::library_of(library)?;
    let by = crate::libraries::outside(&crate::libraries::parts_of(&whole));
    let locations = ingest::locations::get();
    let places: Vec<serde_json::Value> = by
        .iter()
        .map(|(folder, files)| {
            let location = crate::read_speed::location_of(&locations, folder).map(str::to_string);
            serde_json::json!({"folder": folder.display().to_string(), "files": files.len(), "location": location})
        })
        .collect();
    let paths: Vec<String> = by.values().flatten().map(|f| f.display().to_string()).collect();
    Ok(serde_json::json!({"files": paths.len(), "places": places, "paths": paths}).to_string())
}

/// What every sequence of `p` plays of each media, by its key: the spans, in its flicks.
/// One pass over the cuts (a feature has a hundred thousand, and tens of thousands of
/// media: asked a media at a time it took minutes).
fn used_by_media(p: &timeline::Project) -> HashMap<String, Vec<(i64, i64)>> {
    let mut out: HashMap<String, Vec<(i64, i64)>> = HashMap::new();
    for s in p.sequences.values() {
        for t in &s.tracks {
            for it in &t.items {
                if let Ok(Some((media, _, off))) = p.resolve(&it.source) {
                    let (a, b) = (it.source_in + off, it.source_at(it.end()) + off);
                    out.entry(media).or_default().push((a.min(b), a.max(b)));
                }
            }
        }
    }
    out
}

/// Changes relinking `p`'s use of media `from` to `to`, a piece of it from `s` to `e`
/// (flicks of `from`): items playing it directly within the piece, and clips all of
/// whose cuts are within it, keeping each frame. Anything reaching beyond it stays.
fn relink_range_changes(p: &timeline::Project, from: &str, to: &str, s: i64, e: i64) -> Result<(Vec<timeline::Change>, usize, usize)> {
    use timeline::clip::{CLIP, TRACKS};
    let mut changes = Vec::new();
    // Each clip's cuts: within the piece or not.
    let mut fits: HashMap<timeline::Id, bool> = HashMap::new();
    let mut items = 0;
    for sq in p.sequences.values() {
        for t in &sq.tracks {
            for it in &t.items {
                let Ok(Some((media, _, off))) = p.resolve(&it.source) else { continue };
                if media != from {
                    continue;
                }
                let (a, b) = (it.source_in + off, it.source_at(it.end()) + off);
                let inside = a.min(b) >= s && a.max(b) <= e;
                match &it.source {
                    timeline::Source::Clip { clip, .. } => {
                        let f = fits.entry(root_clip(p, *clip)).or_insert(true);
                        *f &= inside;
                    }
                    timeline::Source::Media { channel, .. } if inside => {
                        let mut new = it.clone();
                        new.source = timeline::Source::Media { media: to.to_string(), channel: *channel };
                        new.source_in -= s;
                        changes.push(timeline::Change::RemoveItem { track: t.id, item: it.clone() });
                        changes.push(timeline::Change::AddItem { track: t.id, item: new });
                        items += 1;
                    }
                    _ => {}
                }
            }
        }
    }
    let mut clips = 0;
    for o in p.objects.values().filter(|o| o.kind == CLIP && fits.get(&o.id) == Some(&true)) {
        let Some(v) = o.props.get(TRACKS) else { continue };
        let mut tracks: Vec<timeline::clip::ClipTrack> = serde_json::from_value(serde_json::to_value(v)?)?;
        for t in tracks.iter_mut().filter(|t| t.media == from) {
            t.media = to.to_string();
            t.offset -= s;
        }
        changes.push(timeline::Change::SetProp { target: o.id, key: TRACKS.into(), value: Some(timeline::clip::tracks_value(&tracks)) });
        clips += 1;
    }
    Ok((changes, clips, items))
}

/// What FFmpeg calls each stream of `path`: ("video" or "audio", codec).
pub(crate) fn streams_of(path: &Path) -> Vec<(String, String)> {
    let out = std::process::Command::new("ffprobe")
        .args(["-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "csv=p=0"])
        .arg(path)
        .output();
    let Ok(out) = out else { return Vec::new() };
    String::from_utf8_lossy(&out.stdout)
        .lines()
        .filter_map(|l| {
            let (name, kind) = l.split_once(',')?;
            Some((kind.trim().to_string(), name.trim().to_string()))
        })
        .collect()
}

/// Every picture in `path` stands alone (cut at any frame without re-encoding).
pub(crate) fn intra_only(path: &Path) -> bool {
    const INTRA: [&str; 14] = ["dnxhd", "prores", "mjpeg", "ffv1", "v210", "rawvideo", "png", "tiff", "dpx", "cfhd", "r210", "v410", "jpeg2000", "qtrle"];
    streams_of(path).iter().filter(|(k, _)| k == "video").all(|(_, c)| INTRA.contains(&c.as_str()))
}

/// Frames `a` to `b` of `src` (a clip at `sum`'s rate) written to `dst`: picture copied as
/// it is, sound decoded and written again in its own codec (to the sample), its timecode
/// moved on to the piece's first frame.
fn cut_piece(src: &Path, dst: &Path, sum: &ingest::catalog::Summary, rate: (i64, i64), a: i64, b: i64) -> Result<()> {
    let streams = streams_of(src);
    let secs = |n: i64| format!("{:.6}", n as f64 * rate.1 as f64 / rate.0 as f64);
    let mut cmd = std::process::Command::new("ffmpeg");
    cmd.args(["-nostdin", "-v", "error", "-y", "-ss", &secs(a), "-i"]).arg(src);
    cmd.args(["-map", "0:v?", "-map", "0:a?", "-c:v", "copy"]);
    let audio = streams.iter().find(|(k, _)| k == "audio").map(|(_, c)| c.clone());
    if let Some(c) = &audio {
        cmd.args(["-c:a", if c.starts_with("pcm_") { c.as_str() } else { "copy" }]);
    }
    if sum.frames > 0 && streams.iter().any(|(k, _)| k == "video") {
        cmd.args(["-frames:v", &(b - a).to_string()]);
    }
    cmd.args(["-t", &secs(b - a)]);
    let r = media::time::Rate { num: rate.0, den: rate.1 };
    let drop = sum.timecode.contains(';');
    if let Some(f) = media::time::timecode_frames(&sum.timecode, r) {
        cmd.args(["-timecode", &media::time::timecode(f + a, r, drop)]);
    }
    if let Some(reel) = &sum.reel {
        cmd.args(["-metadata", &format!("reel_name={reel}")]);
    }
    cmd.arg(dst);
    let out = cmd.output().context(tx!("starting ffmpeg"))?;
    if !out.status.success() {
        let _ = std::fs::remove_file(dst);
        bail!(tx!("cutting {file}: {stderr}", file = src.display(), stderr = String::from_utf8_lossy(&out.stderr).trim()));
    }
    Ok(())
}

/// A file name in `dir` from `stem` and `ext` that isn't taken.
fn fresh_file(dir: &Path, stem: &str, ext: &str) -> PathBuf {
    let stem = ingest::names::file_stem(stem, "clip");
    let mut p = dir.join(format!("{stem}.{ext}"));
    let mut n = 2;
    while p.exists() {
        p = dir.join(format!("{stem}_{n}.{ext}"));
        n += 1;
    }
    p
}

/// Runs `f` when dropped.
/// GetFolders' answer: this machine's folders for editbrain's things, as crates/platform's
/// paths has them, and the Trash files on the home folder's drive go to (null on Windows
/// and macOS, where the system's own takes them).
fn folders_json() -> serde_json::Value {
    let shown = |p: PathBuf| p.display().to_string();
    #[cfg(any(windows, target_os = "macos"))]
    let trash: Option<String> = None;
    #[cfg(not(any(windows, target_os = "macos")))]
    let trash = crate::trash::home_trash().ok().map(shown);
    serde_json::json!({
        "config": shown(platform::paths::config_home()),
        "data": shown(platform::paths::data_home()),
        "cache": shown(platform::paths::cache_home()),
        "trash": trash,
    })
}

fn scopeguard(f: impl FnOnce()) -> impl Drop {
    struct Guard<F: FnOnce()>(Option<F>);
    impl<F: FnOnce()> Drop for Guard<F> {
        fn drop(&mut self) {
            if let Some(f) = self.0.take() {
                f();
            }
        }
    }
    Guard(Some(f))
}

/// How long one step of the engine's loop may hold it before it is logged as slow: an
/// answer the shell waits for comes no sooner.
const SLOW_STEP: Duration = Duration::from_millis(250);

/// Times the steps of one tick, logging any past SLOW_STEP by name.
struct Clock(Instant);

impl Clock {
    fn new() -> Clock {
        Clock(Instant::now())
    }

    fn lap(&mut self, step: &str) {
        let took = self.0.elapsed();
        if took >= SLOW_STEP {
            eprintln!("slow: {step} held the engine {:.2} s", took.as_secs_f64());
        }
        self.0 = Instant::now();
    }
}

/// SetMonitorMarks' JSON as marks (see the message): still only, each in its frames if given.
fn shell_marks(v: &serde_json::Value) -> Result<Vec<compositor::overlay::Mark>> {
    use compositor::overlay::Mark;
    let pt = |p: &serde_json::Value| -> Result<[f32; 2]> {
        let a = p.as_array().filter(|a| a.len() == 2).ok_or_else(|| anyhow!(tx!("a point is [x, y]")))?;
        Ok([a[0].as_f64().unwrap_or(0.0) as f32, a[1].as_f64().unwrap_or(0.0) as f32])
    };
    let mut out = Vec::new();
    for m in v.as_array().ok_or_else(|| anyhow!(tx!("marks are a list")))? {
        let c = m.get("colour").and_then(serde_json::Value::as_array).map(|a| a.iter().map(|x| x.as_f64().unwrap_or(1.0) as f32).collect::<Vec<_>>()).unwrap_or_default();
        let colour = if c.len() == 4 { [c[0], c[1], c[2], c[3]] } else { [1.0, 1.0, 1.0, 1.0] };
        let mark = if let Some(l) = m.get("line").and_then(serde_json::Value::as_array).filter(|l| l.len() == 2) {
            Mark::line(pt(&l[0])?, pt(&l[1])?, m.get("width").and_then(serde_json::Value::as_f64).unwrap_or(1.0) as f32, colour)
        } else if let Some(at) = m.get("square") {
            Mark::square(pt(at)?, m.get("size").and_then(serde_json::Value::as_f64).unwrap_or(8.0) as f32, colour)
        } else if let Some(f) = m.get("fill").and_then(serde_json::Value::as_array) {
            Mark::fill(f.iter().map(&pt).collect::<Result<Vec<_>>>()?, colour)
        } else {
            bail!(tx!("a mark is a line, a square or a fill"));
        };
        let mark = mark.still();
        out.push(match m.get("frames").and_then(serde_json::Value::as_array).filter(|f| f.len() == 2) {
            Some(f) => mark.during(f[0].as_i64().unwrap_or(0), f[1].as_i64().unwrap_or(0)),
            None => mark,
        });
    }
    Ok(out)
}

/// The engine's own words follow the preference "language" (docs/text.md): read as the
/// engine starts and whenever it is set. A catalog that can't be read leaves English.
fn follow_language(preferences: &Preferences) {
    let code = preferences.get(text::LANGUAGE).get(text::LANGUAGE).and_then(|v| serde_json::from_str::<String>(v).ok()).unwrap_or_default();
    if let Some(why) = text::set_language(&code, None) {
        eprintln!("language: {why}");
    }
}

/// An error as a reply carries it: in English, as a script reads it, and in the
/// engine's language, as a person does.
pub(crate) fn both(e: &anyhow::Error) -> (String, String) {
    (format!("{e:#}"), text::shown(e))
}
