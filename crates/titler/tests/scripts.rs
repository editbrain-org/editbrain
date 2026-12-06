//! The Titler's scripted effects (docs/titler-spec.md §5.3): values a script worked out
//! ahead of time, read by the engine.

use titler::doc::TitleDoc;

fn only_built_in() {
    unsafe { std::env::set_var("EDITBRAIN_TITLER_NO_SYSTEM_FONTS", "1") };
}

fn alpha(f: &titler::Frame) -> u64 {
    f.rgba.chunks(4).map(|p| p[3] as u64).sum()
}

#[test]
fn a_text_scripts_values_per_unit_per_frame() {
    only_built_in();
    // Two words: frame 0 both hidden, frame 1 the first shown, frame 2 both.
    let d = TitleDoc::from_json(r##"{"layers": [{"type": "text", "id": "t", "content": "AB CD", "style": {"size": 0.1}, "fill": "#ffffff",
        "animators": [{"name": "Script", "unit": "words", "script": {"code": "..."},
                       "baked": {"unit": "words", "from": 0, "values": {"opacity": [[0, 0], [1, 0], [null, null]]}}}]}]}"##).unwrap();
    let full = alpha(&titler::render(&TitleDoc::from_json(r##"{"layers": [{"type": "text", "id": "t", "content": "AB CD", "style": {"size": 0.1}, "fill": "#ffffff"}]}"##).unwrap(), 0, 960, 540).0);
    let a: Vec<u64> = (0..4).map(|f| alpha(&titler::render(&d, f, 960, 540).0)).collect();
    assert!(a[0] == 0 && a[1] > 0 && a[1] < full && a[2] == full && a[3] == full, "hidden, half, all, held after its last frame ({a:?} of {full})");
    assert!(titler::keys::animated(&d) && titler::keys::last_key(&d) == 2);
    let u = titler::units(&d, 0);
    assert_eq!(u["t"]["words"].as_array().unwrap().len(), 2);
    assert_eq!(u["t"]["words"][1]["text"], "CD");
    assert_eq!(u["t"]["chars"].as_array().unwrap().len(), 5, "a space is a character too, as in the range animators");
}

#[test]
fn a_title_scripts_values_per_layer_per_frame() {
    only_built_in();
    let d = TitleDoc::from_json(r##"{"layers": [{"type": "text", "id": "t", "content": "Moves", "style": {"size": 0.1}, "fill": "#ffffff"}],
        "script": {"code": "...", "baked": {"from": 0, "layers": {"t": {"transform.position": [[0, 0], [0, 0.3]], "transform.opacity": [1, null]}}}}}"##).unwrap();
    let at0 = titler::keys::at(&d, 0).to_json();
    let at1 = titler::keys::at(&d, 1).to_json();
    assert!(at0.contains("\"opacity\":1") || at0.contains("\"opacity\":1.0"));
    assert!(at1.contains("0.3"), "frame 1: moved up ({at1})");
    let b0 = titler::layout_at(&d, 0, 960, 540)[0].ink;
    let b1 = titler::layout_at(&d, 1, 960, 540)[0].ink;
    assert!(b1[1] < b0[1] - 100.0, "drawn higher ({b0:?} -> {b1:?})");
    assert_eq!(titler::keys::last_key(&d), 1);
    assert!(d.to_json().contains("\"script\""), "the script kept with the title");
}
