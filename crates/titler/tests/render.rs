//! The Titler's phase 1 (docs/titler-spec.md §11), with the built-in fonts only, so it
//! reads the same on any machine.

use titler::doc::{Anchor, Layer, TitleDoc};

fn only_built_in() {
    // Before the font database is first made: these tests use the built-in faces only.
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn lower_third() -> TitleDoc {
    TitleDoc::from_json(
        r##"{
        "name": "Lower third",
        "layers": [
          {"type": "shape", "id": "bar", "shape": "rounded_rect", "geometry": {"size": [0.9, 0.16], "radius": 0.02},
           "transform": {"position": [-0.35, -0.32]}, "fill": "#2E6FD9cc"},
          {"type": "text", "id": "name", "content": "Jane Doe", "style": {"font_family": "Inter", "font_weight": 700, "size": 0.07},
           "transform": {"anchor": "baseline_left", "position": [-0.76, -0.31]}, "fill": "#ffffff",
           "shadow": {"offset": [0.004, -0.004], "blur": 0.006, "opacity": 0.6}},
          {"type": "text", "id": "role", "content": "Director of Photography", "style": {"size": 0.035},
           "transform": {"anchor": "top_left", "position": [-0.76, -0.33]},
           "fill": {"type": "linear", "from": [0, 0], "to": [1, 0], "stops": [{"at": 0, "color": "#ffffff"}, {"at": 1, "color": "#9fc3ff"}]},
           "stroke": {"paint": "#000000", "width": 0.002, "align": "outside"}}
        ]}"##,
    )
    .unwrap()
}

fn coverage(f: &titler::Frame) -> f64 {
    f.rgba.chunks(4).map(|p| p[3] as f64).sum::<f64>() / 255.0
}

#[test]
fn draws_premultiplied_and_the_same_every_time() {
    only_built_in();
    let doc = lower_third();
    let (a, notdef) = titler::render(&doc, 0, 1920, 1080);
    let (b, _) = titler::render(&doc, 0, 1920, 1080);
    assert_eq!(notdef, 0);
    assert_eq!(a.rgba.len(), 1920 * 1080 * 4);
    assert!(a == b, "the same document and frame draw the same bytes");
    assert!(coverage(&a) > 1000.0, "something is drawn ({})", coverage(&a));
    assert!(a.rgba.chunks(4).all(|p| p[0] <= p[3] && p[1] <= p[3] && p[2] <= p[3]), "premultiplied: no channel over its alpha");
}

#[test]
fn the_same_at_any_size() {
    only_built_in();
    let doc = lower_third();
    let (small, _) = titler::render(&doc, 0, 960, 540);
    let (big, _) = titler::render(&doc, 0, 1920, 1080);
    // The big one boxed down by two: within anti-aliasing of the small one.
    let mut worst = 0f64;
    let mut total = 0f64;
    for y in 0..540usize {
        for x in 0..960usize {
            for c in 0..4 {
                let s = small.rgba[(y * 960 + x) * 4 + c] as f64;
                let mut b = 0.0;
                for dy in 0..2 {
                    for dx in 0..2 {
                        b += big.rgba[((y * 2 + dy) * 1920 + x * 2 + dx) * 4 + c] as f64;
                    }
                }
                let d = (s - b / 4.0).abs();
                worst = worst.max(d);
                total += d;
            }
        }
    }
    let mean = total / (960.0 * 540.0 * 4.0);
    assert!(mean < 1.0, "on average under one level apart ({mean:.3})");
    let (cs, cb) = (coverage(&small) * 4.0, coverage(&big));
    assert!((cs - cb).abs() / cb < 0.02, "the same ink at both sizes ({cs:.0} against {cb:.0})");
    let _ = worst;
}

#[test]
fn an_anchor_moved_never_moves_the_text() {
    only_built_in();
    let mut doc = lower_third();
    if let Some(Layer::Text(t)) = doc.layer_mut("name") {
        t.transform.rotation = 12.0;
        t.transform.scale = [1.3, 0.9];
    }
    let (before, _) = titler::render(&doc, 0, 1920, 1080);
    for a in ["center", "top_right", "bottom_left", "baseline_center"] {
        titler::set_anchor(&mut doc, "name", Anchor::Named(a.into())).unwrap();
        let (after, _) = titler::render(&doc, 0, 1920, 1080);
        let worst = before.rgba.iter().zip(&after.rgba).map(|(x, y)| (*x as i32 - *y as i32).abs()).max().unwrap();
        assert!(worst <= 2, "anchor {a}: the pixels stay put (off by at most {worst})");
    }
}

fn shaped(text: &str, family: &str) -> titler::layout::Laid {
    only_built_in();
    let doc = TitleDoc::from_json(&format!(r#"{{"layers": [{{"type": "text", "id": "t", "content": {}, "style": {{"font_family": "{family}"}}}}]}}"#, serde_json::to_string(text).unwrap())).unwrap();
    match &doc.layers[0] {
        Layer::Text(t) => titler::layout::lay_out(t),
        _ => unreachable!(),
    }
}

#[test]
fn shapes_every_script_with_no_notdef() {
    for (name, text) in [
        ("Latin", "Kitchen, night — café"),
        ("combining", "cafe\u{301} nai\u{308}ve"),
        ("Arabic", "مرحبا بالعالم"),
        ("Hebrew", "שלום עולם"),
        ("Devanagari", "नमस्ते दुनिया"),
        ("mixed", "Scene 36: שלום, Jane"),
    ] {
        let l = shaped(text, "Inter");
        assert_eq!(l.notdef, 0, "{name}: every character drawn ({text})");
        assert!(!l.glyphs.is_empty(), "{name}: glyphs");
    }
    // Arabic joins: shaped into fewer glyphs (or other forms) than the letters alone, and
    // laid right to left (the first character furthest right).
    let ar = shaped("مرحبا", "Inter");
    let first = ar.glyphs.iter().find(|g| g.char_index == 0).unwrap();
    assert!(ar.glyphs.iter().all(|g| g.x <= first.x + 1e-9), "Arabic right to left: its first letter furthest right");
    let he = shaped("שלום", "Inter");
    let f0 = he.glyphs.iter().find(|g| g.char_index == 0).unwrap();
    assert!(he.glyphs.iter().all(|g| g.x <= f0.x + 1e-9), "Hebrew right to left");
    // A combining accent sits on its letter: no advance of its own past it.
    let comb = shaped("e\u{301}", "Inter");
    assert!(comb.glyphs.len() <= 2 && (comb.ink[2] - comb.ink[0]) < 0.06, "e and its accent one character wide");
}

#[test]
fn wraps_in_a_box_and_justifies() {
    only_built_in();
    let text = "Gregory smokes meditatively, holed up in the narrow corridor, sound check reverberating from inside the rock club.";
    let doc = TitleDoc::from_json(&format!(r#"{{"layers": [{{"type": "text", "id": "t", "content": "{text}", "style": {{"size": 0.04}}, "paragraph": {{"align": "justify", "box": 0.8}}}}]}}"#)).unwrap();
    let Layer::Text(t) = &doc.layers[0] else { unreachable!() };
    let l = titler::layout::lay_out(t);
    assert!(l.lines.len() >= 3, "wrapped into lines ({})", l.lines.len());
    for (y, x0, x1) in &l.lines[..l.lines.len() - 1] {
        assert!((x0 + 0.4).abs() < 1e-6 && (x1 - 0.4).abs() < 0.01, "a justified line fills the box ({x0:.3}..{x1:.3} at {y:.3})");
    }
    let lines: std::collections::BTreeSet<usize> = l.glyphs.iter().map(|g| g.line_index).collect();
    assert_eq!(lines.len(), l.lines.len(), "each glyph knows its line");
    assert_eq!(l.glyphs.iter().map(|g| g.word_index).max().unwrap(), 16, "and its word (17 words, the last 16)");
}

#[test]
fn says_where_things_are() {
    only_built_in();
    let doc = lower_third();
    let b = titler::layout(&doc, 1920, 1080);
    let name = b.iter().find(|l| l.id == "name").unwrap();
    assert!(name.ink[0] > 0.0 && name.ink[2] < 960.0 && name.ink[1] > 540.0, "the name in the bottom left ({:?})", name.ink);
    assert_eq!(name.units.len(), "Jane Doe".chars().count(), "a unit for each character");
    let a = titler::layout(&doc, 3840, 2160);
    let n2 = a.iter().find(|l| l.id == "name").unwrap();
    assert!((n2.ink[0] / 2.0 - name.ink[0]).abs() < 1.0, "the same place at twice the size");
}

#[test]
fn cached_frames_come_back_at_once() {
    only_built_in();
    let doc = lower_third();
    let t0 = std::time::Instant::now();
    let a = titler::render_cached(&doc, 0, 1920, 1080);
    let first = t0.elapsed();
    let t1 = std::time::Instant::now();
    let b = titler::render_cached(&doc, 0, 1920, 1080);
    let again = t1.elapsed();
    assert!(std::sync::Arc::ptr_eq(&a, &b), "the same frame kept");
    assert!(again.as_micros() < 1000 && again < first, "from the cache at once ({again:?} against {first:?})");
}

#[test]
#[ignore] // timing: cargo test --release -p titler -- --ignored
fn fast_enough() {
    only_built_in();
    let doc = lower_third();
    let _ = titler::render(&doc, 0, 1920, 1080);
    let t0 = std::time::Instant::now();
    for _ in 0..10 {
        let _ = titler::render(&doc, 0, 1920, 1080);
    }
    let ms = t0.elapsed().as_secs_f64() * 100.0;
    println!("a lower third at 1080p: {ms:.2} ms a frame");
    assert!(ms < 40.0);
}

#[test]
fn the_six_built_in_families_draw_without_the_machines_fonts() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
    let fams: Vec<String> = titler::fonts::families().into_iter().map(|(f, _)| f).collect();
    for fam in ["Inter", "Source Serif 4", "Barlow Condensed", "JetBrains Mono", "Caveat", "Anton"] {
        assert!(fams.iter().any(|f| f == fam), "{fam} built in ({fams:?})");
        let d = titler::doc::TitleDoc::from_json(&format!(r##"{{"layers": [{{"type": "text", "id": "t", "content": "Hamburgefonstiv 0123", "style": {{"font_family": "{fam}", "size": 0.1}}, "fill": "#ffffff"}}]}}"##)).unwrap();
        let (f, notdef) = titler::render(&d, 0, 960, 540);
        assert!(notdef == 0 && f.rgba.chunks(4).any(|p| p[3] > 0), "{fam} draws, no missing characters");
    }
}

#[test]
#[ignore] // timing: cargo test --release -p titler --test render -- --ignored --nocapture
fn timing_breakdown() {
    only_built_in();
    let doc = lower_third();
    let time = |d: &TitleDoc, w: u32, h: u32, frames: std::ops::Range<i64>| {
        let _ = titler::render(d, frames.start, w, h);
        let n = frames.clone().count() as f64;
        let t0 = std::time::Instant::now();
        for f in frames {
            let _ = titler::render(d, f, w, h);
        }
        t0.elapsed().as_secs_f64() * 1000.0 / n
    };
    println!("TIMING lower third 1080p: {:.2} ms", time(&doc, 1920, 1080, 0..10));
    println!("TIMING an empty frame: {:.2} ms", time(&TitleDoc::default(), 1920, 1080, 0..10));
    for (i, l) in doc.layers.iter().enumerate() {
        let one = TitleDoc { layers: vec![l.clone()], ..TitleDoc::default() };
        println!("TIMING layer {i} alone: {:.2} ms", time(&one, 1920, 1080, 0..10));
    }
    let mut no_shadow = doc.clone();
    for l in no_shadow.layers.iter_mut() {
        if let Layer::Text(t) = l {
            t.shadow = None;
            t.stroke = None;
        }
    }
    println!("TIMING without shadow and outline: {:.2} ms", time(&no_shadow, 1920, 1080, 0..10));
    let t0 = std::time::Instant::now();
    for _ in 0..10 {
        for l in &doc.layers {
            if let Layer::Text(t) = l {
                let _ = titler::layout::lay_out(t);
            }
        }
    }
    println!("TIMING layout alone: {:.2} ms", t0.elapsed().as_secs_f64() * 100.0);
    let text: String = "The quick brown fox jumps over the lazy dog. ".repeat(5).chars().take(200).collect();
    let anim = TitleDoc::from_json(&format!(
        r##"{{"layers": [{{"type": "text", "id": "t", "content": "{text}", "style": {{"size": 0.04}}, "paragraph": {{"box": 1.6}}, "fill": "#ffffff",
          "animators": [
            {{"name": "rise", "selector": {{"unit": "chars", "start": 0, "end": 0.3}}, "properties": {{"position": [0, -0.05], "opacity": 0}},
              "keyframes": {{"selector.offset": [{{"t": 0, "v": -0.3}}, {{"t": 48, "v": 1.0}}]}}}},
            {{"name": "turn", "selector": {{"unit": "words", "start": 0, "end": 0.5}}, "properties": {{"rotation": 20, "scale": [1.2, 1.2]}},
              "keyframes": {{"selector.offset": [{{"t": 0, "v": 0}}, {{"t": 48, "v": 1.0}}]}}}}]}}]}}"##
    ))
    .unwrap();
    println!("TIMING animated, 200 characters, 2 animators, 1080p: {:.2} ms", time(&anim, 1920, 1080, 1..21));
    println!("TIMING animated, 200 characters, 2 animators, UHD: {:.2} ms", time(&anim, 3840, 2160, 1..11));
}
