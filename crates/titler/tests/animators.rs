//! The Titler's phase 3: range animators (docs/titler-spec.md §5.2).

use titler::animators::amount;
use titler::doc::TitleDoc;

fn only_built_in() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn alpha(f: &titler::Frame) -> u64 {
    f.rgba.chunks(4).map(|p| p[3] as u64).sum()
}

fn doc(animators: &str) -> TitleDoc {
    TitleDoc::from_json(&format!(
        r##"{{"layers": [{{"type": "text", "id": "t", "content": "ABCD EFGH", "style": {{"size": 0.1}}, "fill": "#ffffff", "animators": [{animators}]}}]}}"##
    ))
    .unwrap()
}

#[test]
fn amounts_by_shape() {
    assert_eq!(amount(0, 4, 0.0, 0.5, "square"), 1.0);
    assert_eq!(amount(2, 4, 0.0, 0.5, "square"), 0.0);
    assert!((amount(1, 4, 0.0, 0.375, "square") - 0.5).abs() < 1e-9, "half a unit inside: half");
    assert!(amount(0, 4, 0.0, 1.0, "ramp_up") < amount(3, 4, 0.0, 1.0, "ramp_up"), "ramp up rises");
    assert!(amount(0, 4, 0.0, 1.0, "ramp_down") > amount(3, 4, 0.0, 1.0, "ramp_down"), "ramp down falls");
    assert!(amount(1, 4, 0.0, 1.0, "triangle") > amount(0, 4, 0.0, 1.0, "triangle"), "a triangle peaks in the middle");
    assert_eq!(amount(0, 4, 0.5, 1.0, "smooth"), 0.0, "outside the range: none");
}

#[test]
fn a_typewriter_reveals_character_by_character() {
    only_built_in();
    // Characters at opacity 0 from start (keyed 0 -> 1) to the end: a reveal left to right.
    let d = doc(r#"{"selector": {"unit": "chars", "start": 0, "end": 1}, "properties": {"opacity": 0},
                    "keyframes": {"selector.start": [{"t": 0, "v": 0}, {"t": 20, "v": 1}]}}"#);
    let a0 = alpha(&titler::render(&d, 0, 960, 540).0);
    let a10 = alpha(&titler::render(&d, 10, 960, 540).0);
    let a20 = alpha(&titler::render(&d, 20, 960, 540).0);
    assert_eq!(a0, 0, "frame 0: nothing shown");
    assert!(a10 > 0 && a10 < a20, "frame 10: some shown ({a10} of {a20})");
    // At frame 10 the left half is shown, the right not.
    let (f, _) = titler::render(&d, 10, 960, 540);
    let col = |x0: usize, x1: usize| -> u64 { (0..540).map(|y| (x0..x1).map(|x| f.rgba[(y * 960 + x) * 4 + 3] as u64).sum::<u64>()).sum() };
    assert!(col(0, 480) > 0 && col(480, 960) == 0, "the left half first");
    assert!(titler::keys::animated(&d) && titler::keys::last_key(&d) == 20, "its keys make the title animated, to frame 20");
}

#[test]
fn words_rise_and_colours_change() {
    only_built_in();
    let still = doc("");
    let rise = doc(r##"{"selector": {"unit": "words", "start": 0, "end": 0.5}, "properties": {"position": [0, 0.2], "fill": "#ff0000"}}"##);
    let b0 = titler::layout(&still, 960, 540);
    let (fs, _) = titler::render(&still, 0, 960, 540);
    let (fr, _) = titler::render(&rise, 0, 960, 540);
    assert!(fs != fr, "the animator changes the picture");
    // The first word is higher and red; the second where it was and white.
    let red_top = fr.rgba.chunks(4).enumerate().filter(|(_, p)| p[3] == 255 && p[0] == 255 && p[1] < 40).map(|(i, _)| i / 4 / 960).min();
    let white = fr.rgba.chunks(4).filter(|p| p[3] == 255 && p[1] == 255).count();
    assert!(red_top.is_some() && (red_top.unwrap() as f64) < b0[0].ink[1] - 50.0 && white > 0, "word one risen and red, word two white where it was");
}

#[test]
fn randomized_is_the_same_every_time_and_stacks() {
    only_built_in();
    let r = r#"{"selector": {"unit": "chars", "start": 0, "end": 0.5, "randomize": true, "seed": 3}, "properties": {"opacity": 0}}"#;
    let d = doc(r);
    let (a, _) = titler::render(&d, 0, 960, 540);
    let (b, _) = titler::render(&d, 0, 960, 540);
    assert!(a == b, "a seed draws the same every time");
    let plain = doc(r#"{"selector": {"unit": "chars", "start": 0, "end": 0.5}, "properties": {"opacity": 0}}"#);
    assert!(a != titler::render(&plain, 0, 960, 540).0, "randomized hides other characters than in order");
    let half = r#"{"selector": {"unit": "chars", "start": 0, "end": 1}, "properties": {"opacity": 0.5}}"#;
    let full = alpha(&titler::render(&doc(""), 0, 960, 540).0) as f64;
    let once = alpha(&titler::render(&doc(half), 0, 960, 540).0) as f64;
    let twice = alpha(&titler::render(&doc(&format!("{half}, {half}")), 0, 960, 540).0) as f64;
    assert!((once / full - 0.5).abs() < 0.02 && (twice / full - 0.25).abs() < 0.02, "two stack: half, then a quarter ({:.3}, {:.3})", once / full, twice / full);
}
