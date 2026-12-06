//! The Titler's phase 2: keyframes (docs/titler-spec.md §3.4).

use serde_json::json;
use titler::doc::TitleDoc;
use titler::keys;

fn only_built_in() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn fade_slide() -> TitleDoc {
    TitleDoc::from_json(
        r##"{"layers": [{"type": "text", "id": "t", "content": "Jane Doe", "style": {"size": 0.08},
            "transform": {"position": [0, 0]}, "fill": "#ffffff",
            "keyframes": {
              "transform.opacity": [{"t": 0, "v": 0}, {"t": 12, "v": 1}],
              "transform.position": [{"t": 0, "v": [-0.5, 0], "ease": "ease_out"}, {"t": 24, "v": [0, 0]}],
              "fill": [{"t": 0, "v": "#ff0000"}, {"t": 24, "v": "#0000ff"}]
            }}]}"##,
    )
    .unwrap()
}

#[test]
fn values_between_keys() {
    let k = vec![json!({"t": 0, "v": 0.0}), json!({"t": 10, "v": 1.0})];
    assert_eq!(keys::value_at(&k, -5.0).unwrap(), json!(0.0), "before the first: the first");
    assert_eq!(keys::value_at(&k, 20.0).unwrap(), json!(1.0), "after the last: the last");
    assert!((keys::value_at(&k, 5.0).unwrap().as_f64().unwrap() - 0.5).abs() < 1e-9, "linear: half way");
    let hold = vec![json!({"t": 0, "v": 0.0, "ease": "hold"}), json!({"t": 10, "v": 1.0})];
    assert_eq!(keys::value_at(&hold, 9.9).unwrap().as_f64().unwrap(), 0.0, "hold: stays till the next");
    let ein = vec![json!({"t": 0, "v": 0.0, "ease": "ease_in"}), json!({"t": 10, "v": 1.0})];
    let eout = vec![json!({"t": 0, "v": 0.0, "ease": "ease_out"}), json!({"t": 10, "v": 1.0})];
    let (i, o) = (keys::value_at(&ein, 5.0).unwrap().as_f64().unwrap(), keys::value_at(&eout, 5.0).unwrap().as_f64().unwrap());
    assert!(i < 0.4 && o > 0.6, "ease in slow to start ({i:.3}), ease out quick ({o:.3})");
    let bez = vec![json!({"t": 0, "v": 0.0, "ease": "cubic_bezier", "bez": [0.2, 0, 0, 1]}), json!({"t": 10, "v": 1.0})];
    let b = keys::value_at(&bez, 5.0).unwrap().as_f64().unwrap();
    assert!(b > 0.7, "a cubic Bézier as CSS draws it ({b:.3})");
    let spring = vec![json!({"t": 0, "v": 0.0, "ease": "spring"}), json!({"t": 10, "v": 1.0})];
    let peak = (1..10).map(|f| keys::value_at(&spring, f as f64).unwrap().as_f64().unwrap()).fold(0.0, f64::max);
    assert!(peak > 1.0, "a spring overshoots ({peak:.3})");
    assert!((keys::value_at(&spring, 10.0).unwrap().as_f64().unwrap() - 1.0).abs() < 1e-9, "and settles on the next key");
}

#[test]
fn colours_mix_in_linear_light() {
    let mid = keys::mix(&json!("#000000"), &json!("#ffffff"), 0.5);
    let r = mid[0].as_f64().unwrap();
    assert!((r - 0.7354).abs() < 0.01, "half way from black to white in linear light is 0.735 in sRGB, not 0.5 ({r:.4})");
    let list = keys::mix(&json!([0.0, 1.0]), &json!([1.0, 3.0]), 0.25);
    assert_eq!(list, json!([0.25, 1.5]), "lists part by part");
}

#[test]
fn a_title_moves_frame_by_frame() {
    only_built_in();
    let doc = fade_slide();
    assert!(keys::animated(&doc) && keys::last_key(&doc) == 24);
    let (f0, _) = titler::render(&doc, 0, 960, 540);
    assert!(f0.rgba.chunks(4).all(|p| p[3] == 0), "frame 0: opacity 0, nothing drawn");
    let (f12, _) = titler::render(&doc, 12, 960, 540);
    let (f24, _) = titler::render(&doc, 24, 960, 540);
    assert!(f12 != f24 && f12.rgba.chunks(4).any(|p| p[3] > 200), "frame 12 drawn, and unlike frame 24");
    let x12 = titler::layout_at(&doc, 12, 960, 540)[0].ink[0];
    let x24 = titler::layout_at(&doc, 24, 960, 540)[0].ink[0];
    assert!(x12 < x24, "it slides right ({x12:.1} then {x24:.1})");
    let red_blue = |f: &titler::Frame| {
        let p = f.rgba.chunks(4).filter(|p| p[3] == 255).map(|p| (p[0] as i32, p[2] as i32)).fold((0, 0), |a, b| (a.0 + b.0, a.1 + b.1));
        p
    };
    let (r12, b12) = red_blue(&f12);
    let (r24, b24) = red_blue(&f24);
    assert!(r24 < r12 && b24 > b12, "its color goes from red to blue");
    let (again, _) = titler::render(&doc, 12, 960, 540);
    assert!(again == f12, "the same frame draws the same bytes");
    let (late, _) = titler::render(&doc, 400, 960, 540);
    assert!(late == f24, "past its last key it holds");
}

#[test]
fn a_group_and_its_children_move() {
    only_built_in();
    let doc = TitleDoc::from_json(
        r##"{"layers": [{"type": "group", "id": "g", "transform": {"position": [0, 0]},
            "keyframes": {"transform.position": [{"t": 0, "v": [0, -0.3]}, {"t": 10, "v": [0, 0.3]}]},
            "children": [{"type": "shape", "id": "s", "shape": "rect", "geometry": {"size": [0.2, 0.1]}, "fill": "#ffffff",
                          "keyframes": {"geometry.size": [{"t": 0, "v": [0.2, 0.1]}, {"t": 10, "v": [0.6, 0.1]}]}}]}]}"##,
    )
    .unwrap();
    let a = titler::layout_at(&doc, 0, 960, 540);
    let b = titler::layout_at(&doc, 10, 960, 540);
    let (wa, wb) = (a[0].ink[2] - a[0].ink[0], b[0].ink[2] - b[0].ink[0]);
    assert!(b[0].ink[1] < a[0].ink[1] && wb > wa * 2.5, "the group rises, the shape inside widens ({wa:.0} -> {wb:.0})");
}
