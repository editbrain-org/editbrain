//! A feature-sized project, made here (docs/large-projects.md): thousands of clips
//! in hundreds of bins, scene bins listing the dailies' clips, reels of a thousand items.
//! What an editor does with it is timed against a limit, and the rule is checked:
//! a bin is read only when it is opened; opening the project reads its file,
//! opening a reel reads that reel, and asking about every clip reads no bin.

use std::path::PathBuf;
use std::time::{Duration, Instant};

use project::Document;
use timeline::clip::{ClipTrack, TRACKS, tracks_value};
use timeline::time::frame_flicks;
use timeline::units::Unit;
use timeline::{Change, Id, Object, Place, Project, Source, TrackKind, Value};

const DAILIES: usize = 150; // bins of a day's clips
const PER_DAY: usize = 25; // 3,750 clips
const SCENES: usize = 40; // bins listing clips kept in the dailies
const PER_SCENE: usize = 60;
const REELS: usize = 6;
const ITEMS: usize = 1000; // a reel's items
const GROUPS: usize = 1500; // multicamera groups, four angles each
const SUBCLIPS: usize = 2000;

struct Tmp(PathBuf);
impl Tmp {
    fn new(name: &str) -> Tmp {
        let t = Tmp(std::env::temp_dir().join(format!("editbrain-test-{}-{name}.ebproj", std::process::id())));
        t.clean();
        t
    }
    fn clean(&self) {
        for ext in ["", "-wal", "-shm"] {
            let _ = std::fs::remove_file(format!("{}{ext}", self.0.display()));
        }
        let _ = std::fs::remove_dir_all(project::store::folder(&self.0));
    }
}
impl Drop for Tmp {
    fn drop(&mut self) {
        self.clean();
    }
}

/// A limit, ten times as long in a debug build (the suite's is a release build).
fn limit(secs: f64) -> Duration {
    Duration::from_secs_f64(if cfg!(debug_assertions) { secs * 10.0 } else { secs })
}

fn timed<T>(what: &str, most: f64, f: impl FnOnce() -> T) -> T {
    let t0 = Instant::now();
    let out = f();
    let took = t0.elapsed();
    eprintln!("feature-sized: {what}: {:.3} s (at most {most} s)", took.as_secs_f64());
    assert!(took <= limit(most), "{what} took {:.2} s, over its {most} s", took.as_secs_f64());
    out
}

fn object(p: &mut Project, kind: &str, props: Vec<(&str, Value)>) -> (Id, Change) {
    let id = p.alloc();
    (id, Change::AddObject(Object { id, kind: kind.into(), props: props.into_iter().map(|(k, v)| (k.to_string(), v)).collect() }))
}

fn list(ids: &[Id]) -> Value {
    Value::List(ids.iter().map(|&i| Value::Int(i as i64)).collect())
}

struct Made {
    dailies: Vec<Id>,
    scenes: Vec<Id>,
    reels: Vec<Id>,
    clips: Vec<Id>,
}

/// The project, made as one step: each clip a picture and four sound tracks.
fn make(d: &mut Document) -> Made {
    let mut p = Project::new();
    let mut changes = Vec::new();
    let mut clips = Vec::new();
    let mut dailies = Vec::new();
    for day in 0..DAILIES {
        let mut held = Vec::new();
        for n in 0..PER_DAY {
            let k = day * PER_DAY + n;
            let mut tracks = vec![ClipTrack { name: "V1".into(), media: format!("lib#{}", k * 2), channel: 0, offset: 0, role: None, label: None }];
            for a in 0..4 {
                tracks.push(ClipTrack { name: format!("A{}", a + 1), media: format!("lib#{}", k * 2 + 1), channel: a, offset: 0, role: None, label: None });
            }
            let (id, c) = object(&mut p, timeline::clip::CLIP, vec![("editbrain.name", Value::from(format!("{day:03}_{n:02}").as_str())), (TRACKS, tracks_value(&tracks))]);
            changes.push(c);
            held.push(id);
        }
        clips.extend(&held);
        let (b, c) = object(&mut p, "editbrain.bin", vec![("editbrain.name", Value::from(format!("DAY{day:03}").as_str())), ("editbrain.contents", list(&held))]);
        changes.push(c);
        dailies.push(b);
    }
    // Scene bins, made after the dailies (so each clip is kept in its day's bin), listing
    // clips from across the days.
    let mut scenes = Vec::new();
    for s in 0..SCENES {
        let held: Vec<Id> = (0..PER_SCENE).map(|n| clips[(s * 97 + n * 61) % clips.len()]).collect();
        let (b, c) = object(&mut p, "editbrain.bin", vec![("editbrain.name", Value::from(format!("Sc {s}").as_str())), ("editbrain.contents", list(&held))]);
        changes.push(c);
        scenes.push(b);
    }
    // Groups (a converted show has one for every multicamera take) and subclips, in bins
    // of fifty: what is asked of every clip before it leaves memory.
    for g in 0..GROUPS / 50 {
        let mut held = Vec::new();
        for n in 0..50 {
            let k = g * 50 + n;
            let angles: Vec<timeline::multicam::Angle> =
                (0..4).map(|a| timeline::multicam::Angle { name: format!("{}", (b'A' + a as u8) as char), clip: clips[(k * 4 + a) % clips.len()], offset: 0, device: None }).collect();
            let (id, c) = object(&mut p, timeline::multicam::MULTICAM, vec![("editbrain.name", Value::from(format!("G{k:04}").as_str())), (timeline::multicam::ANGLES, timeline::multicam::angles_value(&angles))]);
            changes.push(c);
            held.push(id);
        }
        let (_, c) = object(&mut p, "editbrain.bin", vec![("editbrain.name", Value::from(format!("Groups {g:02}").as_str())), ("editbrain.contents", list(&held))]);
        changes.push(c);
    }
    for b in 0..SUBCLIPS / 50 {
        let mut held = Vec::new();
        for n in 0..50 {
            let k = b * 50 + n;
            let (id, c) = object(&mut p, timeline::clip::CLIP, vec![("editbrain.name", Value::from(format!("S{k:04}").as_str())), (timeline::clip::SUBCLIP_OF, Value::Int(clips[(k * 3) % clips.len()] as i64))]);
            changes.push(c);
            held.push(id);
        }
        let (_, c) = object(&mut p, "editbrain.bin", vec![("editbrain.name", Value::from(format!("Selects {b:02}").as_str())), ("editbrain.contents", list(&held))]);
        changes.push(c);
    }
    for c in &changes {
        p.apply_changes(std::slice::from_ref(c)).unwrap();
    }
    // Reels of a thousand items, each a clip's picture.
    let f = frame_flicks(24000, 1001).unwrap();
    let mut reels = Vec::new();
    for r in 0..REELS {
        let (seq, a) = p.add_sequence(&format!("Reel {}", r + 1), (24000, 1001)).unwrap();
        changes.extend(a.changes);
        let (v1, a) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
        changes.extend(a.changes);
        for i in 0..ITEMS {
            let clip = clips[(r * ITEMS + i * 7) % clips.len()];
            let (_, a) = p.overwrite(v1, (i as i64) * 24 * f, Place { source: Source::Clip { clip, track: "V1".into() }, source_in: 0, dur: 24 * f, slip: 0, props: Default::default() }).unwrap();
            changes.extend(a.changes);
        }
        reels.push(seq);
    }
    let (_, c) = object(&mut p, "editbrain.bin", vec![("editbrain.name", Value::from("Reels")), ("editbrain.contents", list(&reels))]);
    changes.push(c);
    d.apply("make a feature", &changes).unwrap();
    Made { dailies, scenes, reels, clips }
}

#[test]
fn a_feature_sized_project_reads_only_what_is_opened() {
    let tmp = Tmp::new("feature");
    let made = {
        let mut d = Document::open(&tmp.0).unwrap();
        let t0 = Instant::now();
        let made = make(&mut d);
        d.flush().unwrap();
        eprintln!("feature-sized: made {} clips in {} bins, {REELS} reels of {ITEMS} in {:.1} s", made.clips.len(), DAILIES + SCENES + 1, t0.elapsed().as_secs_f64());
        made
    };
    // Opened: its file, no bin, no reel.
    let mut d = timed("opening the project", 1.0, || Document::open(&tmp.0).unwrap());
    assert!(d.loaded().is_empty(), "nothing read at opening: {:?}", d.loaded());
    assert!(d.unanswered().is_empty(), "every bin answered from its row");
    // Every clip (a listing, the Pages script, a title's free name): no bin read.
    let every = timed("every clip", 0.5, || d.every_object(&|o| o.kind == timeline::clip::CLIP).unwrap());
    assert_eq!(every.len(), made.clips.len() + SUBCLIPS, "the clips and their subclips");
    assert!(d.loaded().is_empty(), "no bin read for every clip: {:?}", d.loaded());
    timed("every clip again", 0.5, || d.every_object(&|o| o.kind == timeline::clip::CLIP).unwrap());
    // A scene bin opened: it alone is read, its clips (kept in the dailies) from their rows.
    let scene = made.scenes[3];
    let contents = d.unread_contents(scene).unwrap().to_vec();
    let mut ask = vec![scene];
    ask.extend(&contents);
    timed("opening a scene bin", 0.2, || d.ensure_to_look(&ask, false).unwrap());
    assert_eq!(d.loaded(), vec![Unit::Bin(scene)], "only the scene bin read");
    let shown = d.objects_from_rows(&contents);
    assert_eq!(shown.len(), contents.iter().collect::<std::collections::BTreeSet<_>>().len(), "each of its clips shown, from its day's row");
    assert!(d.loaded().len() == 1);
    // A reel opened: it alone, playing from its own copies of its clips.
    let reel = made.reels[2];
    timed("opening a reel", 1.0, || d.ensure(&[reel], false).unwrap());
    assert_eq!(d.loaded(), vec![Unit::Bin(scene), Unit::Sequence(reel)], "the reel and no bin of its clips");
    // A clip changed: its own bin read for it, no other.
    let day = made.dailies[made.clips.iter().position(|&c| c == contents[0]).unwrap() / PER_DAY];
    d.ensure(&[contents[0]], true).unwrap();
    assert!(d.loaded().contains(&Unit::Bin(day)) && d.loaded().len() == 3, "its day's bin and no other: {:?}", d.loaded());
    d.edit("rename", |p| p.apply_changes(&[Change::SetProp { target: contents[0], key: "editbrain.name".into(), value: Some(Value::from("renamed")) }])).unwrap();
    // Let go of, and asked about again: the change is in the rows, nothing read.
    timed("letting go of what was read", 0.5, || d.let_go_idle(Duration::ZERO, &[]).unwrap());
    assert!(d.loaded().is_empty());
    let every = timed("every clip after a change", 0.5, || d.every_object(&|o| o.kind == timeline::clip::CLIP).unwrap());
    assert_eq!(every.iter().find(|o| o.id == contents[0]).and_then(|o| o.props.get("editbrain.name")), Some(&Value::from("renamed")));
    assert!(d.loaded().is_empty(), "{:?}", d.loaded());
    // Many bins read and let go of at once (a whole-project job, a relink).
    timed("reading every bin and reel", 4.0, || d.load_all(&mut || {}).unwrap());
    timed("letting go of every bin and reel", 1.0, || d.let_go_idle(Duration::ZERO, &[]).unwrap());
    assert!(d.loaded().is_empty());
    // A few let go of while the rest stay read: bins not needed for a while go a few at
    // a time, with a whole project's work still in memory.
    d.load_all(&mut || {}).unwrap();
    let all = d.loaded();
    for (what, n) in [("eight bins", 8usize), ("two bins", 2), ("one bin", 1)] {
        let read = d.loaded();
        let bins: Vec<Unit> = read.iter().copied().filter(|u| matches!(u, Unit::Bin(_))).take(n).collect();
        let keep: Vec<Unit> = read.iter().copied().filter(|u| !bins.contains(u)).collect();
        let went = timed(&format!("letting go of {what} with {} others read", keep.len()), 0.1, || d.let_go_idle(Duration::ZERO, &keep).unwrap());
        assert_eq!(went, n);
    }
    // And as the engine does it: sixteen at most each time, however many could go.
    let before = d.loaded().len();
    let went = timed("letting go of sixteen of all that could go", 0.1, || d.let_go_some(Duration::ZERO, &[], 16).unwrap());
    assert!(went == 16 && d.loaded().len() == before - 16, "sixteen went of {before} ({went})");
    let reels: Vec<Unit> = d.loaded().into_iter().filter(|u| matches!(u, Unit::Sequence(_))).take(1).collect();
    let keep: Vec<Unit> = d.loaded().into_iter().filter(|u| !reels.contains(u)).collect();
    timed("letting go of one reel with the rest read", 0.1, || d.let_go_idle(Duration::ZERO, &keep).unwrap());
    assert!(all.len() > 190);
}

/// A real project's file (EDITBRAIN_REAL_PROJECT, a copy): everything read, then let go of
/// sixteen at a time, each pass timed. Not run unless asked for.
#[test]
#[ignore]
fn a_real_project_lets_go() {
    let Some(path) = std::env::var_os("EDITBRAIN_REAL_PROJECT") else { return };
    let mut d = Document::open(std::path::Path::new(&path)).unwrap();
    let t = Instant::now();
    d.load_all(&mut || {}).unwrap();
    eprintln!("real: read {} in {:.2} s", d.loaded().len(), t.elapsed().as_secs_f64());
    let mut worst = 0.0f64;
    while !d.loaded().is_empty() {
        let t = Instant::now();
        let n = d.let_go_some(Duration::ZERO, &[], 16).unwrap();
        let took = t.elapsed().as_secs_f64();
        worst = worst.max(took);
        eprintln!("real: {n} let go of in {took:.3} s; {} left", d.loaded().len());
        if n == 0 {
            break;
        }
    }
    eprintln!("real: the longest pass {worst:.3} s");
}
