//! The Titler's phase 5 (docs/titler-spec.md §12): gradients over each letter, word or
//! line; text on a path.

use titler::doc::TitleDoc;

fn only_built_in() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn gradient_doc(per: &str, content: &str) -> TitleDoc {
    let per = if per.is_empty() { String::new() } else { format!(r#", "per": "{per}""#) };
    TitleDoc::from_json(&format!(
        r##"{{"layers": [{{"type": "text", "id": "t", "content": "{content}", "style": {{"font_family": "Inter", "font_weight": 900, "size": 0.3}},
            "fill": {{"type": "linear", "from": [0, 0.5], "to": [1, 0.5], "stops": [{{"at": 0, "color": "#ff0000"}}, {{"at": 1, "color": "#0000ff"}}]{per}}}}}]}}"##
    ))
    .unwrap()
}

/// The mean red and blue of the inked pixels in columns x0..x1.
fn red_blue(f: &titler::Frame, x0: u32, x1: u32) -> (f64, f64) {
    let (mut r, mut b, mut n) = (0.0f64, 0.0f64, 0.0f64);
    for y in 0..f.height {
        for x in x0..x1 {
            let i = ((y * f.width + x) * 4) as usize;
            if f.rgba[i + 3] > 200 {
                r += f.rgba[i] as f64;
                b += f.rgba[i + 2] as f64;
                n += 1.0;
            }
        }
    }
    (r / n.max(1.0), b / n.max(1.0))
}

/// Each glyph's box in pixels, left to right.
fn glyph_boxes(d: &TitleDoc) -> Vec<[f64; 4]> {
    let mut u = titler::render::bounds(d, 1920, 1080)[0].3.iter().map(|u| u.3).filter(|b| b[2] > b[0]).collect::<Vec<_>>();
    u.sort_by(|a, b| a[0].partial_cmp(&b[0]).unwrap());
    u
}

#[test]
fn a_gradient_across_the_whole_text() {
    only_built_in();
    let d = gradient_doc("", "HHHH");
    let (f, _) = titler::render(&d, 0, 1920, 1080);
    let g = glyph_boxes(&d);
    let first = red_blue(&f, g[0][0] as u32, g[0][2] as u32);
    let last = red_blue(&f, g[3][0] as u32, g[3][2] as u32);
    assert!(first.0 > first.1 && last.1 > last.0, "red at the start, blue at the end: {first:?} {last:?}");
}

#[test]
fn a_gradient_over_each_letter() {
    only_built_in();
    let d = gradient_doc("glyph", "HHHH");
    let (f, _) = titler::render(&d, 0, 1920, 1080);
    let g = glyph_boxes(&d);
    for b in &g {
        let w = (b[2] - b[0]) / 4.0;
        let left = red_blue(&f, b[0] as u32, (b[0] + w) as u32);
        let right = red_blue(&f, (b[2] - w) as u32, b[2] as u32);
        assert!(left.0 > left.1 + 60.0 && right.1 > right.0 + 60.0, "each letter red to blue: {left:?} {right:?}");
    }
    // The same on each: the first and last letters look alike.
    let (a, z) = (red_blue(&f, g[0][0] as u32, g[0][2] as u32), red_blue(&f, g[3][0] as u32, g[3][2] as u32));
    assert!((a.0 - z.0).abs() < 8.0 && (a.1 - z.1).abs() < 8.0, "{a:?} {z:?}");
}

#[test]
fn a_gradient_over_each_word() {
    only_built_in();
    let d = gradient_doc("word", "HH HH");
    let (f, _) = titler::render(&d, 0, 1920, 1080);
    let g = glyph_boxes(&d);
    // Each word's first letter red, its second blue.
    for w in [0, 2] {
        let (a, b) = (red_blue(&f, g[w][0] as u32, g[w][2] as u32), red_blue(&f, g[w + 1][0] as u32, g[w + 1][2] as u32));
        assert!(a.0 > a.1 && b.1 > b.0, "word {w}: {a:?} then {b:?}");
    }
}

#[test]
fn per_letter_with_an_animator_too() {
    only_built_in();
    let mut d = gradient_doc("glyph", "HHHH");
    if let titler::doc::Layer::Text(t) = &mut d.layers[0] {
        t.animators = serde_json::from_str(r#"[{"name": "rise", "selector": {"unit": "chars", "start": 0, "end": 1}, "properties": {"position": [0, 0.05]}}]"#).unwrap();
    }
    let (f, _) = titler::render(&d, 0, 1920, 1080);
    let g = glyph_boxes(&d);
    let b = g[1];
    let w = (b[2] - b[0]) / 4.0;
    let (left, right) = (red_blue(&f, b[0] as u32, (b[0] + w) as u32), red_blue(&f, (b[2] - w) as u32, b[2] as u32));
    assert!(left.0 > left.1 && right.1 > right.0, "moved letters keep their own gradient: {left:?} {right:?}");
}

fn on_path(d: &str, extra: &str, content: &str) -> TitleDoc {
    TitleDoc::from_json(&format!(
        r##"{{"layers": [{{"type": "text", "id": "t", "content": "{content}", "style": {{"font_family": "Inter", "size": 0.08}}, "fill": "#ffffff",
            "on_path": {{"d": "{d}"{extra}}}}}]}}"##
    ))
    .unwrap()
}

fn units(d: &TitleDoc) -> Vec<[f64; 4]> {
    titler::render::bounds(d, 1920, 1080)[0].3.iter().map(|u| u.3).filter(|b| b[2] > b[0]).collect()
}

fn mid(b: [f64; 4]) -> (f64, f64) {
    ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
}

#[test]
fn on_a_straight_path_as_it_was() {
    only_built_in();
    let straight = TitleDoc::from_json(r##"{"layers": [{"type": "text", "id": "t", "content": "Along", "style": {"font_family": "Inter", "size": 0.08}, "fill": "#ffffff"}]}"##).unwrap();
    let a = units(&straight);
    let b = units(&on_path("M -0.6 0 L 0.6 0", "", "Along"));
    for (x, y) in a.iter().zip(&b) {
        for k in 0..4 {
            assert!((x[k] - y[k]).abs() < 1.5, "the same letters in the same places: {x:?} {y:?}");
        }
    }
}

#[test]
fn letters_follow_an_arch_turned_to_it() {
    only_built_in();
    // Half a circle over the middle, radius 0.3: the letters rise to its top and fall.
    let d = on_path("M -0.3 0 C -0.3 0.4 0.3 0.4 0.3 0", "", "ARCHED LETTERS");
    let u = units(&d);
    let ys: Vec<f64> = u.iter().map(|b| mid(*b).1).collect();
    let top = ys.iter().cloned().fold(f64::MAX, f64::min); // pixels: smaller is higher
    let (first, last) = (ys[0], ys[ys.len() - 1]);
    let middle = ys[ys.len() / 2];
    assert!(middle <= top + 6.0 && first > middle + 40.0 && last > middle + 40.0, "high in the middle, low at the ends: {ys:?}");
    // Turned: an end letter's box is about as tall as it is wide (an upright H is taller).
    let f = u[0];
    assert!((f[3] - f[1]) / (f[2] - f[0]) < 1.6, "turned to the curve: {f:?}");
}

/// The text layer laid out (its own units, before its anchor places it).
fn laid(d: &TitleDoc) -> titler::layout::Laid {
    match &d.layers[0] {
        titler::doc::Layer::Text(t) => titler::layout::lay_out(t),
        _ => unreachable!(),
    }
}

fn inked(l: &titler::layout::Laid) -> Vec<&titler::layout::Glyph> {
    l.glyphs.iter().filter(|g| g.ink[2] > g.ink[0]).collect()
}

#[test]
fn round_a_circle() {
    only_built_in();
    // A circle of radius 0.25 drawn clockwise from its left (over the top first): the
    // letters stand on it, outside.
    let c = "M -0.25 0 C -0.25 0.138 -0.138 0.25 0 0.25 C 0.138 0.25 0.25 0.138 0.25 0 C 0.25 -0.138 0.138 -0.25 0 -0.25 C -0.138 -0.25 -0.25 -0.138 -0.25 0 Z";
    let l = laid(&on_path(c, r#", "at": 0.25"#, "ROUND AND ROUND WE GO"));
    for g in inked(&l) {
        let (x, y) = ((g.ink[0] + g.ink[2]) / 2.0, (g.ink[1] + g.ink[3]) / 2.0);
        let r = (x * x + y * y).sqrt();
        assert!(r > 0.25 && r < 0.25 + 0.08, "standing on the circle, outside: {r}");
    }
    // Centered at a quarter of the way round: the top.
    let g = inked(&l);
    let m = g[g.len() / 2];
    assert!((m.ink[1] + m.ink[3]) / 2.0 > 0.2, "the middle letter at the top");
}

#[test]
fn flipped_to_the_other_side() {
    only_built_in();
    let arch = "M -0.3 0 C -0.3 0.4 0.3 0.4 0.3 0";
    let over = laid(&on_path(arch, "", "FLIP"));
    let under = laid(&on_path(arch, r#", "flip": true"#, "FLIP"));
    // How upright the middle letters stand (1 upright, -1 upside down).
    let upright = |l: &titler::layout::Laid| {
        let g = inked(l);
        (g[1].angle.cos() + g[2].angle.cos()) / 2.0
    };
    // Over the arch they stand on it; flipped, they hang under it, upside down.
    assert!(upright(&over) > 0.9 && upright(&under) < -0.9, "{} {}", upright(&over), upright(&under));
    let (f, _) = titler::render(&on_path(arch, r#", "flip": true"#, "FLIP"), 0, 1920, 1080);
    assert!(f.rgba.chunks(4).any(|c| c[3] > 0), "drawn");
}

#[test]
fn where_along_it() {
    only_built_in();
    let arch = "M -0.3 0 C -0.3 0.4 0.3 0.4 0.3 0";
    // Set early on the arch the letters lean back (rising); late, forward (falling).
    let early = laid(&on_path(arch, r#", "at": 0.2"#, "Go"));
    let late = laid(&on_path(arch, r#", "at": 0.8"#, "Go"));
    assert!(inked(&early)[0].angle > 0.4 && inked(&late)[0].angle < -0.4, "{} {}", inked(&early)[0].angle, inked(&late)[0].angle);
}
