use timeline::format::FormatChange;
use timeline::time::frame_flicks;
use timeline::{Place, Project, Source, TrackKind};

#[test]
fn a_sequence_keeps_its_format_and_its_rate_changes_only_while_empty() {
    let mut p = Project::new();
    let vertical = FormatChange { size: Some((1080, 1920)), ..Default::default() };
    let (seq, applied) = p.add_sequence_as("reel", (24000, 1001), &vertical).unwrap();
    let f = p.sequence(seq).unwrap().format();
    assert_eq!((f.size, f.rate, f.aspect, f.fit.as_str()), (Some((1080, 1920)), (24000, 1001), (1, 1), "fit"));
    // Made as one step: undone whole.
    let mut back = p.clone();
    back.apply_changes(&applied.undo).unwrap();
    assert!(back.sequence(seq).is_err());
    // Rate, while empty; aspect and fit any time.
    p.set_format(seq, &FormatChange { rate: Some((25, 1)), aspect: Some((4, 3)), fit: Some("fill".into()), ..Default::default() }).unwrap();
    let f = p.sequence(seq).unwrap().format();
    assert_eq!((f.rate, f.aspect, f.fit.as_str()), ((25, 1), (4, 3), "fill"));
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let frame = frame_flicks(25, 1).unwrap();
    p.overwrite(v1, 0, Place { source: Source::Media { media: "lib#1".into(), channel: 0 }, source_in: 0, dur: 10 * frame, slip: 0, props: Default::default() }).unwrap();
    assert!(p.set_format(seq, &FormatChange { rate: Some((30, 1)), ..Default::default() }).is_err());
    assert!(p.set_format(seq, &FormatChange { size: Some((1920, 1080)), ..Default::default() }).is_ok());
    assert!(p.set_format(seq, &FormatChange { size: Some((1919, 1080)), ..Default::default() }).is_err());
    assert!(p.set_format(seq, &FormatChange { fit: Some("stretch".into()), ..Default::default() }).is_err());
}
