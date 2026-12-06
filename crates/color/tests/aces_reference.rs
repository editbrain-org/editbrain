//! The crate's ACES held to OpenColorIO's (its ACES 1.3 studio configuration): the
//! numbers in aces_reference.csv are made by python/aces_reference.py.

use color::aces::{self, Output};
use color::{ColorSpace, Range};

#[test]
fn as_opencolorio_gives() {
    let text = include_str!("aces_reference.csv");
    let mut worst: std::collections::BTreeMap<String, (f32, String)> = Default::default();
    for line in text.lines() {
        let mut p = line.split(',');
        let what = p.next().unwrap().to_string();
        let n: Vec<f32> = p.map(|x| x.parse().unwrap()).collect();
        let (v, want) = ([n[0], n[1], n[2]], [n[3], n[4], n[5]]);
        let (from, to) = what.split_once('>').unwrap();
        let got = match (from, to) {
            ("acescct", "rec709") => aces::cct_to_output(v, Output::Rec709),
            ("acescct", "srgb") => aces::cct_to_output(v, Output::Srgb),
            ("acescct", "pq1000") => aces::cct_to_output(v, Output::Pq1000),
            ("acescct", "hlg1000") => aces::cct_to_output(v, Output::Hlg1000),
            (space, "acescct") => aces::space_to_cct(ColorSpace::parse(space).unwrap(), Range::Full)(v),
            _ => panic!("{what}"),
        };
        // Colors no display or camera holds (a component far below black or above
        // white once converted) are left out: there the two differ by what each clips.
        if want.iter().any(|x| !(0.0..=1.0).contains(x)) {
            continue;
        }
        let e = (0..3).map(|k| (got[k] - want[k]).abs()).fold(0.0, f32::max);
        let w = worst.entry(what).or_insert((0.0, String::new()));
        if e > w.0 {
            *w = (e, format!("{v:?} gives {got:?}, OpenColorIO {want:?}"));
        }
    }
    let mut bad = Vec::new();
    for (what, (e, at)) in &worst {
        println!("{what}: worst {e:.5} ({at})");
        // What was made for a display, taken backward: the CTL's inverse (and
        // OpenColorIO's) does not quite give back the saturated colors it is given;
        // ours is aimed until it does (the crate's own tests hold it to that), so the
        // two differ there.
        let most = if matches!(what.as_str(), "rec709>acescct" | "rec2100-pq>acescct") { 0.02 } else { 0.002 };
        if *e > most {
            bad.push(format!("{what}: {e:.5} at {at}"));
        }
    }
    assert!(bad.is_empty(), "{}", bad.join("\n"));
}
