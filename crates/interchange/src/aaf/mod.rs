//! AAF (Advanced Authoring Format): what Pro Tools, Media Composer and Resolve read and
//! write for a cut with its sound. A binary file (a Microsoft compound file) of objects:
//! `store` reads and writes them, `ids` names the ones editbrain uses, `write` makes a
//! Timeline into one and `read` brings one in.
//!
//! Every AAF carries a description of its own object model, the MetaDictionary: the same
//! in every file editbrain writes, made once from pyaaf2's (metadict.bin, see
//! scripts/gen_aaf_metadict.py).

pub mod ids;
pub mod read;
pub mod store;
pub mod write;

pub use read::read;
pub use write::{Options, SoundMedia, SoundSource, write};

#[cfg(test)]
mod tests {
    use std::path::{Path, PathBuf};

    use serde_json::json;

    use super::*;
    use crate::{FLICKS, Kind, Timeline};

    /// A tone a clip at a time: clip n's samples are n/10 (its handles too), so where each
    /// sample came from shows.
    struct Tones {
        reads: usize,
    }

    impl SoundSource for Tones {
        fn read(&mut self, track: usize, clip: usize, _first: i64, out: &mut [f32]) -> anyhow::Result<bool> {
            self.reads += 1;
            out.fill((track * 10 + clip + 1) as f32 / 100.0);
            Ok(true)
        }
        fn room(&mut self, _track: usize, _clip: usize) -> Option<(i64, i64)> {
            Some((48_000 * 60, 48_000 * 60))
        }
    }

    fn sample() -> Timeline {
        let mut tl = crate::otio::tests_sample();
        // Levels as the engine gives them.
        tl.tracks[1].clips[0].metadata["mix"] = json!({"gain": 0.5, "pan": [[0, -1.0], [FLICKS, 1.0]]});
        tl
    }

    fn dir(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("editbrain-aaf-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    fn stem(s: &str) -> String {
        s.chars().map(|c| if c.is_alphanumeric() || c == ' ' || c == '-' { c } else { '_' }).collect::<String>().trim().to_string()
    }

    fn check(tl: &Timeline, got: &Timeline) {
        assert_eq!(got.name, tl.name);
        assert_eq!(got.rate, tl.rate);
        assert_eq!(got.start, tl.start);
        assert_eq!(got.markers, tl.markers);
        assert_eq!(got.tracks.len(), tl.tracks.len());
        for (a, b) in got.tracks.iter().zip(&tl.tracks) {
            assert_eq!(a.name, b.name);
            assert_eq!(a.clips.len(), b.clips.len(), "{}", b.name);
            for (x, y) in a.clips.iter().zip(&b.clips) {
                assert_eq!((x.start, x.dur, x.source_in, &x.transition, &x.transition_out), (y.start, y.dur, y.source_in, &y.transition, &y.transition_out), "{}", y.name);
                assert_eq!(x.media.track, y.media.track);
                assert_eq!(x.metadata["editbrain"], y.metadata["editbrain"]);
            }
        }
    }

    fn write_to(tl: &Timeline, path: &Path, sound: SoundMedia, tones: Option<&mut Tones>) -> (crate::Report, Vec<PathBuf>) {
        let opts = Options { sound, handles: 2 * FLICKS, file_stem: &stem };
        write(tl, path, &opts, tones.map(|t| t as &mut dyn SoundSource)).unwrap()
    }

    #[test]
    fn levels_cut_to_the_segment() {
        use super::write::tests_window as window;
        // Points either side of the segment give its ends' values; flat runs fold.
        let pts = [(-2.0, 1.0), (0.0, 1.0), (0.25, 1.0), (0.5, 0.5), (1.0, 0.5), (3.0, 0.5)];
        assert_eq!(window(&pts), vec![(0.0, 1.0), (0.25, 1.0), (0.5, 0.5), (1.0, 0.5)]);
        let ramp = [(-1.0, 0.0), (2.0, 3.0)];
        assert_eq!(window(&ramp), vec![(0.0, 1.0), (1.0, 2.0)]);
    }

    /// Read as another system's file would be (editbrain's notes not read): the cut, and
    /// the sound's level and pan from the Audio Gain and Audio Pan effects.
    #[test]
    fn read_without_notes() {
        let d = dir("foreign");
        let mut tl = sample();
        tl.tracks[1].clips[0].metadata["mix"] = json!({"gain": 0.5, "pan": [[0, -1.0], [FLICKS, 1.0]]});
        let path = d.join("cut.aaf");
        write_to(&tl, &path, SoundMedia::Embed, Some(&mut Tones { reads: 0 }));
        let (got, _) = read::read_with(&path, false).unwrap();
        let a = &got.tracks[1].clips[0];
        assert_eq!((a.start, a.dur, a.source_in), (tl.tracks[1].clips[0].start, tl.tracks[1].clips[0].dur, tl.tracks[1].clips[0].source_in));
        let props = &a.metadata["editbrain"]["props"];
        assert!((props["editbrain.gain"].as_f64().unwrap() - 0.5).abs() < 1e-6, "{props}");
        let pan = props["editbrain.keys"]["pan"].as_array().unwrap();
        // Left, right a second in, held right to its end.
        assert_eq!(pan.len(), 3, "{props}");
        assert!((pan[0]["v"].as_f64().unwrap() + 1.0).abs() < 1e-6 && (pan[1]["v"].as_f64().unwrap() - 1.0).abs() < 1e-6, "{props}");
        // A second in, its time from the clip's start (the engine moves it to the clip's).
        let f = tl.rate.frame();
        assert!((pan[1]["at"].as_i64().unwrap() - FLICKS).abs() <= f, "{props}");
        assert_eq!(a.metadata["editbrain"]["keys_relative"], true);
        assert_eq!(got.tracks[0].clips[1].transition.as_ref().map(|t| (t.before, t.after)), Some((6 * f, 6 * f)));
        let _ = std::fs::remove_dir_all(d);
    }

    #[test]
    fn linked_round_trips() {
        let d = dir("linked");
        let tl = sample();
        let path = d.join("cut.aaf");
        let (report, files) = write_to(&tl, &path, SoundMedia::Link, None);
        assert!(files.is_empty());
        let (got, back) = read(&path).unwrap();
        check(&tl, &got);
        // Its picture by path, the tape by reel.
        assert_eq!(got.tracks[0].clips[0].media.path.as_deref(), Some("/media/a.mov"));
        assert_eq!(got.tracks[0].clips[1].media.path.as_deref(), Some("/media/B 2#.mov"));
        assert_eq!(got.tracks[0].clips[0].media.reel.as_deref(), Some("A"));
        assert!(back.is_empty(), "{back:?}");
        assert!(report.notes.iter().any(|n| n.what.starts_with("Picture referred to")), "{report:?}");
        let _ = std::fs::remove_dir_all(d);
    }

    #[test]
    fn embedded_sound_round_trips() {
        let d = dir("embed");
        let tl = sample();
        let path = d.join("cut.aaf");
        let mut tones = Tones { reads: 0 };
        let (report, files) = write_to(&tl, &path, SoundMedia::Embed, Some(&mut tones));
        assert!(files.is_empty());
        assert!(tones.reads > 0);
        assert!(report.notes.iter().any(|n| n.what.starts_with("Sound carried inside")), "{report:?}");
        // The temporary folder is gone.
        assert_eq!(std::fs::read_dir(&d).unwrap().count(), 1);
        let (got, _) = read(&path).unwrap();
        check(&tl, &got);
        let _ = std::fs::remove_dir_all(d);
    }

    #[test]
    fn sound_beside_as_wavs() {
        let d = dir("beside");
        let tl = sample();
        let path = d.join("cut.aaf");
        let wavs = d.join("cut sound");
        let mut tones = Tones { reads: 0 };
        let (_, files) = write_to(&tl, &path, SoundMedia::Beside(wavs.clone()), Some(&mut tones));
        let sound_clips = tl.tracks.iter().filter(|t| t.kind == Kind::Audio).map(|t| t.clips.len()).sum::<usize>();
        assert_eq!(files.len(), sound_clips);
        for f in &files {
            assert!(f.starts_with(&wavs));
            let b = std::fs::read(f).unwrap();
            assert_eq!(&b[..4], b"RIFF");
            assert_eq!(&b[12..16], b"bext");
            // 48 kHz mono 24-bit, with the 2-second handle after (the media starts too
            // near for the whole one before).
            assert!(b.len() > 48_000 * 3 * 2, "{}", f.display());
        }
        let (got, _) = read(&path).unwrap();
        check(&tl, &got);
        let _ = std::fs::remove_dir_all(d);
    }

    /// With AAF_SAMPLE_OUT set (a folder), the samples written there for other readers
    /// (pyaaf2, OpenTimelineIO); with AAF_SAMPLE_IN, a file read and printed.
    #[test]
    fn sample_files() {
        if let Ok(out) = std::env::var("AAF_SAMPLE_OUT") {
            let out = PathBuf::from(out);
            let tl = sample();
            write_to(&tl, &out.join("linked.aaf"), SoundMedia::Link, None);
            write_to(&tl, &out.join("embedded.aaf"), SoundMedia::Embed, Some(&mut Tones { reads: 0 }));
            write_to(&tl, &out.join("beside.aaf"), SoundMedia::Beside(out.join("beside sound")), Some(&mut Tones { reads: 0 }));
        }
        if let Ok(inp) = std::env::var("AAF_SAMPLE_IN") {
            let (tl, report) = read(Path::new(&inp)).unwrap();
            println!("READ {} rate {:?} start {}", tl.name, tl.rate, tl.start);
            for t in &tl.tracks {
                for c in &t.clips {
                    let f = |x: i64| tl.rate.frames(x);
                    println!(
                        "CLIP\t{}\t{}\t{}\t{}\t{}\t{:?}\t{:?}\t{:?}\t{:?}\t{:?}\t{:?}\t{}",
                        t.name, c.name, f(c.start), f(c.dur), f(c.source_in), c.media.path, c.media.reel, c.media.track, c.transition.as_ref().map(|x| (f(x.before), f(x.after))), c.transition_out.as_ref().map(|x| (f(x.before), f(x.after))), c.speed, c.metadata
                    );
                }
            }
            for m in &tl.markers {
                println!("MARKER\t{}\t{}\t{}", tl.rate.frames(m.at), m.name, m.colour);
            }
            println!("REPORT {report:?}");
        }
    }
}
