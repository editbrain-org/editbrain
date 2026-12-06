//! The Titler's phase 4: rolls and crawls (docs/titler-spec.md §6).

use titler::doc::{Layer, TitleDoc};
use titler::scroll;

fn only_built_in() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn credits(lines: usize, speed: &str, direction: &str) -> TitleDoc {
    let kids: Vec<String> = (0..lines)
        .map(|k| format!(r##"{{"type": "text", "id": "l{k}", "content": "Name number {k}", "style": {{"size": 0.05}}, "fill": "#ffffff", "transform": {{"position": [0, {}]}}}}"##, -(k as f64) * 0.08))
        .collect();
    TitleDoc::from_json(&format!(r#"{{"layers": [{{"type": "scroll", "id": "roll", "direction": "{direction}", "speed": {speed}, "children": [{}]}}]}}"#, kids.join(","))).unwrap()
}

fn top_row(f: &titler::Frame) -> Option<usize> {
    (0..f.height as usize).find(|&y| (0..f.width as usize).any(|x| f.rgba[(y * f.width as usize + x) * 4 + 3] > 128))
}

fn left_col(f: &titler::Frame) -> Option<usize> {
    (0..f.width as usize).find(|&x| (0..f.height as usize).any(|y| f.rgba[(y * f.width as usize + x) * 4 + 3] > 128))
}

#[test]
fn a_roll_steps_the_same_whole_pixels_every_frame() {
    only_built_in();
    let doc = credits(6, r#"{"mode": "rate", "px_per_frame": 3}"#, "up");
    let p = &scroll::plans(&doc, 960, 540)[0].1;
    assert!(p.step == 3.0 && !p.snapped && p.roll);
    let (f0, _) = titler::render(&doc, 0, 960, 540);
    assert!(f0.rgba.chunks(4).all(|p| p[3] == 0), "frame 0: still below the frame, not a pixel of it showing");
    let mut tops = Vec::new();
    for f in 40..60 {
        let (fr, _) = titler::render(&doc, f, 960, 540);
        tops.push(top_row(&fr).unwrap());
    }
    let steps: Vec<i64> = tops.windows(2).map(|w| w[0] as i64 - w[1] as i64).collect();
    assert!(steps.iter().all(|&d| d == 3), "up exactly 3 pixels every frame ({steps:?})");
    let (last, _) = titler::render(&doc, p.frames, 960, 540);
    assert!(last.rgba.chunks(4).all(|p| p[3] == 0), "all gone by its last frame ({} frames)", p.frames);
}

#[test]
fn fitted_to_a_length_and_said_when_rounded() {
    only_built_in();
    let doc = credits(6, r#"{"mode": "duration", "frames": 100}"#, "up");
    let p = &scroll::plans(&doc, 960, 540)[0].1;
    assert!(p.step.fract() == 0.0 && p.snapped && (p.frames - 100).abs() <= 5, "a whole step, close to 100 frames, said rounded ({} px, {} frames)", p.step, p.frames);
    let fine = credits(6, r#"{"mode": "rate", "lines_per_sec": 2.5, "fps": 24}"#, "up");
    let q = &scroll::plans(&fine, 960, 540)[0].1;
    assert!(q.step >= 1.0 && q.step.fract() == 0.0, "lines a second, rounded to whole pixels ({})", q.step);
}

#[test]
fn a_crawl_goes_left() {
    only_built_in();
    let doc = TitleDoc::from_json(r##"{"layers": [{"type": "scroll", "id": "c", "direction": "left", "speed": {"mode": "rate", "px_per_frame": 4},
        "children": [{"type": "text", "id": "t", "content": "BREAKING: the crawl crawls", "style": {"size": 0.06}, "fill": "#ffffff", "transform": {"anchor": "left", "position": [0, -0.4]}}]}]}"##).unwrap();
    let a = left_col(&titler::render(&doc, 60, 960, 540).0).unwrap();
    let b = left_col(&titler::render(&doc, 61, 960, 540).0).unwrap();
    assert_eq!(a as i64 - b as i64, 4, "4 pixels left a frame");
    assert!(matches!(doc.layers[0], Layer::Scroll(_)) && scroll::has_scroll(&doc));
}

#[test]
fn subpixel_moves_smoothly() {
    only_built_in();
    let doc = credits(3, r#"{"mode": "rate", "px_per_frame": 0.5, "subpixel": true}"#, "up");
    let p = &scroll::plans(&doc, 960, 540)[0].1;
    assert!(p.subpixel && p.step == 0.5 && !p.snapped);
    // The ink's weighted middle moves half a pixel a frame, not a pixel every other.
    let centre = |f: &titler::Frame| {
        let (mut s, mut n) = (0.0, 0.0);
        for y in 0..f.height as usize {
            for x in 0..f.width as usize {
                let a = f.rgba[(y * f.width as usize + x) * 4 + 3] as f64;
                s += a * y as f64;
                n += a;
            }
        }
        s / n
    };
    let cs: Vec<f64> = (600..606).map(|fr| centre(&titler::render(&doc, fr, 960, 540).0)).collect();
    let steps: Vec<f64> = cs.windows(2).map(|w| w[0] - w[1]).collect();
    assert!(steps.iter().all(|d| (d - 0.5).abs() < 0.08), "half a pixel each frame ({steps:?})");
}

#[test]
#[ignore] // timing: cargo test --release -p titler --test scroll -- --ignored
fn a_long_roll_draws_only_what_shows() {
    only_built_in();
    let doc = credits(400, r#"{"mode": "rate", "px_per_frame": 4}"#, "up");
    let _ = titler::render(&doc, 300, 3840, 2160);
    let t0 = std::time::Instant::now();
    for f in 301..306 {
        let _ = titler::render(&doc, f, 3840, 2160);
    }
    let ms = t0.elapsed().as_secs_f64() * 200.0;
    println!("a 400-line roll at UHD: {ms:.1} ms a frame");
    assert!(ms < 60.0);
}
