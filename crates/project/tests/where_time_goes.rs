use std::time::Instant;
use timeline::time::frame_flicks;
use timeline::{Place, Project, Source, TrackKind};

#[test]
#[ignore]
fn memory_only() {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("cut", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let f = frame_flicks(24000, 1001).unwrap();
    let clip = |name: String, dur| Place { source: Source::Media { media: name, channel: 0 }, source_in: 0, dur, slip: 0, props: Default::default() };
    let t0 = Instant::now();
    let mut json = std::time::Duration::ZERO;
    for i in 0..10_000i64 {
        let at = (i * 7 % 500) * f;
        let a = match i % 4 {
            0 | 1 => p.insert(v1, at, clip(format!("m{i}"), (1 + i % 5) * f)).unwrap().1,
            2 => p.overwrite(v1, at, clip(format!("m{i}"), 3 * f)).unwrap().1,
            _ => p.cut(v1, at, at + f).unwrap(),
        };
        let t1 = Instant::now();
        let _ = serde_json::to_string(&a.changes).unwrap();
        let _ = serde_json::to_string(&a.undo).unwrap();
        json += t1.elapsed();
    }
    eprintln!("memory only: {:.0} us an edit, of which json {:.0} us", t0.elapsed().as_secs_f64() * 100.0, json.as_secs_f64() * 100.0);
}
