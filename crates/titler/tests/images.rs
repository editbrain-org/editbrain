//! Pictures in titles (docs/titler-spec.md §3.3, §6: logos in credits): PNG, JPEG and
//! SVG drawn where their layer puts them, sharp at any size, in rolls too.

use titler::doc::TitleDoc;

fn only_built_in() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn dir() -> std::path::PathBuf {
    let d = std::env::temp_dir().join(format!("titler-images-{}", std::process::id()));
    std::fs::create_dir_all(&d).unwrap();
    d
}

/// A 200 x 100 red PNG with a transparent left half.
fn png(path: &std::path::Path) {
    let mut pm = tiny_skia::Pixmap::new(200, 100).unwrap();
    let mut paint = tiny_skia::Paint::default();
    paint.set_color_rgba8(255, 0, 0, 255);
    pm.fill_rect(tiny_skia::Rect::from_xywh(100.0, 0.0, 100.0, 100.0).unwrap(), &paint, tiny_skia::Transform::identity(), None);
    pm.save_png(path).unwrap();
}

const SVG: &str = r##"<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100"><circle cx="50" cy="50" r="50" fill="#00ff00"/></svg>"##;

fn doc(src: &str, height: f64, x: f64) -> TitleDoc {
    // The path as a JSON string: a Windows path's backslashes would be read as escapes.
    let src = serde_json::to_string(src).unwrap();
    TitleDoc::from_json(&format!(r#"{{"layers": [{{"type": "image", "id": "logo", "src": {src}, "height": {height}, "transform": {{"position": [{x}, 0]}}}}]}}"#)).unwrap()
}

fn px(f: &titler::Frame, x: u32, y: u32) -> [u8; 4] {
    let i = ((y * f.width + x) * 4) as usize;
    [f.rgba[i], f.rgba[i + 1], f.rgba[i + 2], f.rgba[i + 3]]
}

#[test]
fn a_png_is_drawn_where_its_layer_puts_it() {
    only_built_in();
    let p = dir().join("half.png");
    png(&p);
    // Half the frame high (540 px of 1080), so 1080 x 540, centered.
    let d = doc(p.to_str().unwrap(), 0.5, 0.0);
    let (f, _) = titler::render(&d, 0, 1920, 1080);
    assert_eq!(px(&f, 960 + 270, 540), [255, 0, 0, 255], "its right half red");
    assert_eq!(px(&f, 960 - 270, 540)[3], 0, "its left half clear");
    assert_eq!(px(&f, 960 + 270, 540 - 300)[3], 0, "nothing above it");
    let b = titler::render::bounds(&d, 1920, 1080);
    let [x0, y0, x1, y1] = b[0].1;
    assert!((x0 - 420.0).abs() < 1.0 && (x1 - 1500.0).abs() < 1.0 && (y0 - 270.0).abs() < 1.0 && (y1 - 810.0).abs() < 1.0, "its handles' box {:?}", b[0].1);
}

#[test]
fn its_own_size_when_none_is_given() {
    only_built_in();
    let p = dir().join("own.png");
    png(&p);
    let b = titler::render::bounds(&doc(p.to_str().unwrap(), 0.0, 0.0), 1920, 1080);
    let [x0, y0, x1, y1] = b[0].1;
    assert!(((x1 - x0) - 200.0).abs() < 1.0 && ((y1 - y0) - 100.0).abs() < 1.0, "200 x 100 pixels on a 1080 frame: {:?}", b[0].1);
}

#[test]
fn a_jpeg_too() {
    only_built_in();
    let j = dir().join("blue.jpg");
    // A tiny baseline JPEG, made by FFmpeg if it's here (else this test says nothing).
    let ok = std::process::Command::new("ffmpeg")
        .args(["-v", "quiet", "-y", "-f", "lavfi", "-i", "color=c=blue:s=64x32", "-frames:v", "1", j.to_str().unwrap()])
        .status()
        .is_ok_and(|s| s.success());
    if !ok {
        return;
    }
    let (f, _) = titler::render(&doc(j.to_str().unwrap(), 0.2, 0.0), 0, 1920, 1080);
    let c = px(&f, 960, 540);
    assert!(c[2] > 200 && c[0] < 40 && c[3] == 255, "blue in the middle: {c:?}");
}

#[test]
fn an_svg_is_sharp_at_any_size() {
    only_built_in();
    let p = dir().join("dot.svg");
    std::fs::write(&p, SVG).unwrap();
    let d = doc(p.to_str().unwrap(), 0.5, 0.0);
    let (hd, _) = titler::render(&d, 0, 1920, 1080);
    let (uhd, _) = titler::render(&d, 0, 3840, 2160);
    assert_eq!(px(&hd, 960, 540), [0, 255, 0, 255]);
    // Drawn at the size it shows: its edge one pixel wide at UHD too (not a 1080 picture
    // stretched, whose edge would be two).
    let soft = |f: &titler::Frame, y: u32| (0..f.width).filter(|&x| (1..255).contains(&px(f, x, y)[3])).count();
    let (a, b) = (soft(&hd, 540), soft(&uhd, 1080));
    assert!(b <= a + 2, "edge pixels across the middle: {a} at HD, {b} at UHD");
}

#[test]
fn a_logo_rolls_with_the_credits() {
    only_built_in();
    let p = dir().join("roll.svg");
    std::fs::write(&p, SVG).unwrap();
    let d = TitleDoc::from_json(&format!(
        r##"{{"layers": [{{"type": "scroll", "id": "roll", "direction": "up", "speed": {{"mode": "rate", "px_per_frame": 4}}, "children": [
            {{"type": "text", "id": "t", "content": "Directed by", "style": {{"size": 0.05}}, "fill": "#ffffff", "transform": {{"position": [0, 0]}}}},
            {{"type": "image", "id": "logo", "src": {}, "height": 0.2, "transform": {{"position": [0, -0.3]}}}}]}}]}}"##,
        serde_json::to_string(p.to_str().unwrap()).unwrap()
    ))
    .unwrap();
    let plans = titler::scroll::plans(&d, 1920, 1080);
    let frames = plans[0].1.frames;
    // Somewhere along, the logo's green shows; at the start nothing does.
    let green = |f: &titler::Frame| f.rgba.chunks(4).filter(|c| c[1] > 200 && c[0] < 50 && c[3] > 200).count();
    assert_eq!(green(&titler::render(&d, 0, 1920, 1080).0), 0);
    assert!((0..frames).step_by(20).any(|k| green(&titler::render(&d, k, 1920, 1080).0) > 1000), "the logo rolls through");
}

#[test]
fn a_picture_changed_is_drawn_again() {
    only_built_in();
    let p = dir().join("changes.svg");
    std::fs::write(&p, SVG).unwrap();
    let d = doc(p.to_str().unwrap(), 0.5, 0.0);
    let before = titler::doc_hash(&d);
    std::thread::sleep(std::time::Duration::from_millis(20));
    std::fs::write(&p, SVG.replace("#00ff00", "#0000ff")).unwrap();
    assert_ne!(titler::doc_hash(&d), before, "the cache knows the file changed");
    assert_eq!(px(&titler::render_cached(&d, 0, 1920, 1080), 960, 540), [0, 0, 255, 255]);
}

#[test]
fn a_missing_picture_draws_nothing_and_breaks_nothing() {
    only_built_in();
    let (f, _) = titler::render(&doc("/nowhere/logo.png", 0.5, 0.0), 0, 1920, 1080);
    assert!(f.rgba.chunks(4).all(|c| c[3] == 0));
}
