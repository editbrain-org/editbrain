use timeline::clip::{CLIP, SUBCLIP_OF, TRACKS, tracks_value};
use timeline::media_use::{BIN, CONTENTS};
use timeline::multicam::{ANGLES, MULTICAM, angles_value};
use timeline::time::frame_flicks;
use timeline::{Angle, ClipTrack, Place, Project, Source, TrackKind, Value};

#[test]
fn media_is_cut_in_through_clips_subclips_and_multicams_or_only_in_bins() {
    let f = frame_flicks(24000, 1001).unwrap();
    let mut p = Project::new();
    let clip = |p: &mut Project, media: &str| {
        let tracks = vec![ClipTrack { name: "V1".into(), media: media.into(), channel: 0, offset: 0, ..Default::default() }];
        p.add_object(CLIP, [(TRACKS.to_string(), tracks_value(&tracks))].into()).unwrap().0
    };
    let (a, b, c, d) = (clip(&mut p, "lib#1"), clip(&mut p, "lib#2"), clip(&mut p, "lib#3"), clip(&mut p, "lib#4"));
    let (sub, _) = p
        .add_object(CLIP, [(SUBCLIP_OF.to_string(), Value::Int(c as i64)), ("editbrain.range".to_string(), Value::List(vec![Value::Int(0), Value::Int(10 * f)]))].into())
        .unwrap();
    let angles = vec![Angle { name: "A".into(), clip: a, offset: 0, device: None }, Angle { name: "B".into(), clip: b, offset: 0, device: None }];
    let (mc, _) = p.add_object(MULTICAM, [(ANGLES.to_string(), angles_value(&angles))].into()).unwrap();
    let (bin, _) = p.add_object(BIN, [(CONTENTS.to_string(), Value::List(vec![Value::Int(d as i64), Value::Int(sub as i64)]))].into()).unwrap();
    let (seq, _) = p.add_sequence("s", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let place = |source| Place { source, source_in: 0, dur: 5 * f, slip: 0, props: Default::default() };
    p.overwrite(v1, 0, place(Source::Clip { clip: mc, track: "V1".into() })).unwrap();
    p.overwrite(v1, 5 * f, place(Source::Clip { clip: sub, track: "V1".into() })).unwrap();
    p.overwrite(v1, 10 * f, place(Source::Media { media: "lib#9".into(), channel: 0 })).unwrap();
    let u = p.media_use();
    // Both angles of the multicam, the subclip's clip's file, and a file placed directly.
    for k in ["lib#1", "lib#2", "lib#3", "lib#9"] {
        assert_eq!(u[k].sequences.iter().copied().collect::<Vec<_>>(), vec![seq], "{k}");
    }
    assert!(u["lib#3"].bins.contains(&bin) && u["lib#3"].clips.contains(&sub) && u["lib#3"].clips.contains(&c));
    // In a bin only.
    assert!(u["lib#4"].sequences.is_empty() && u["lib#4"].bins.contains(&bin));
}
