//! The formula kind of particle (docs/tracking-particles-spec.md).

use particles::{alive, look, render, LOOKS};
use serde_json::json;

fn lit(f: &particles::Frame) -> usize {
    f.rgba.chunks(4).filter(|p| p[0].max(p[1]).max(p[2]) > 8 || p[3] > 8).count()
}

#[test]
fn any_frame_drawn_directly_and_the_same_every_time() {
    let doc = look("snow").unwrap();
    let a = render(&doc, 120, 24.0, 480, 270);
    for f in 0..120 {
        let _ = render(&doc, f, 24.0, 480, 270);
    }
    assert_eq!(render(&doc, 120, 24.0, 480, 270), a, "frame 120 the same drawn straight or after the frames before");
    assert!(lit(&a) > 200, "snow on the frame ({})", lit(&a));
}

#[test]
fn every_look_draws() {
    for name in LOOKS {
        let doc = look(name).unwrap();
        let f = render(&doc, if name == "muzzle_flash" { 1 } else { 12 }, 24.0, 480, 270);
        assert!(lit(&f) > 20, "{name}: {} pixels lit", lit(&f));
    }
}

#[test]
fn rain_and_snow_fall_sparks_drop_embers_rise() {
    let mean_vy = |name: &str| {
        let ps = alive(&look(name).unwrap(), 48, 24.0, 16.0 / 9.0);
        ps.iter().map(|p| p.vy).sum::<f64>() / ps.len() as f64
    };
    assert!(mean_vy("rain") > 1.0 && mean_vy("snow") > 0.0, "down");
    assert!(mean_vy("embers") < 0.0, "up");
    // Sparks thrown up and out fall back: the older the lower.
    let doc = look("sparks").unwrap();
    let ps = alive(&doc, 48, 24.0, 16.0 / 9.0);
    assert!(ps.iter().any(|p| p.vy > 0.2), "some falling");
}

#[test]
fn a_tracked_emitter_follows_its_track() {
    let mut doc = look("sparks").unwrap();
    // The point moves from x 0.2 at file frame 100 to 0.8 at 148; the clip's frame p is
    // the file's 100 + p.
    doc["emitter"] = json!({"kind": "track", "samples": [[100, 0.2, 0.5, 1.0], [148, 0.8, 0.5, 1.0]], "map": [100, 1]});
    doc["speed"] = json!([0.0, 0.0]);
    doc["gravity"] = json!(0.0);
    doc["drag"] = json!(0.0);
    let newest = |p: i64| {
        let ps = alive(&doc, p, 24.0, 16.0 / 9.0);
        ps.iter().map(|q| q.x).fold(f64::MIN, f64::max)
    };
    assert!((newest(24) - 0.5).abs() < 0.03, "half way along: {}", newest(24));
    assert!((newest(46) - 0.775).abs() < 0.03, "near the end: {}", newest(46));
    doc["emitter"]["samples"] = json!([[300, 0.2, 0.5, 1.0]]);
    assert!(alive(&doc, 24, 24.0, 16.0 / 9.0).is_empty(), "nothing where the track says nothing");
}

#[test]
fn a_burst_on_its_frame_only() {
    let mut doc = look("muzzle_flash").unwrap();
    doc["bursts"] = json!([[30, 100]]);
    assert!(alive(&doc, 29, 24.0, 1.78).is_empty());
    assert!(alive(&doc, 30, 24.0, 1.78).len() > 50);
    assert!(alive(&doc, 40, 24.0, 1.78).is_empty(), "gone a few frames later");
}

#[test]
fn another_seed_another_throw() {
    let a = look("snow").unwrap();
    let mut b = a.clone();
    b["seed"] = json!(2);
    assert_ne!(render(&a, 50, 24.0, 320, 180), render(&b, 50, 24.0, 320, 180));
}

#[test]
#[ignore] // timing: cargo test --release -p particles -- --ignored --nocapture
fn fast_enough() {
    for name in LOOKS {
        let doc = look(name).unwrap();
        let t0 = std::time::Instant::now();
        for f in 0..10 {
            let _ = render(&doc, 100 + f, 24.0, 1920, 1080);
        }
        println!("{name}: {:.1} ms a 1080p frame", t0.elapsed().as_secs_f64() * 100.0);
    }
}

fn beating(look_name: &str) -> serde_json::Value {
    // A beat every 12 frames: level, bass, mids, highs, beat, 16 bands.
    let rows: Vec<serde_json::Value> = (0..96)
        .map(|f| {
            let on = f % 12 < 2;
            let b = if f % 12 == 0 { 1.0 } else if on { 0.9 } else { 0.0 };
            let v = if on { 1.0 } else { 0.05 };
            let mut r = vec![v, v, 0.3, 0.6, b];
            r.extend((0..16).map(|k| if on { 1.0 - k as f64 / 16.0 } else { 0.05 }));
            json!(r)
        })
        .collect();
    let mut d = look(look_name).unwrap();
    d["sound"] = json!({"frames": rows});
    d
}

#[test]
fn the_music_looks_follow_the_beat() {
    for name in ["burst", "ring", "flow", "drift"] {
        let d = beating(name);
        let on = lit(&render(&d, 24, 24.0, 320, 180));
        let off = lit(&render(&d, 30, 24.0, 320, 180));
        assert!(on > 20, "{name} draws on the beat ({on})");
        assert_eq!(render(&d, 24, 24.0, 320, 180), render(&d, 24, 24.0, 320, 180), "{name} the same every time");
        if name == "burst" || name == "ring" {
            assert!(on != off, "{name} changes with the beat ({on} on, {off} off)");
        }
    }
}

#[test]
fn any_look_thrown_on_beats_and_pulsing() {
    let mut d = beating("snow");
    d["rate"] = json!(0);
    d["react"] = json!({"beats": 50});
    assert!(alive(&d, 24, 24.0, 1.78).len() >= 50, "particles on the beat");
    assert!(alive(&d, 23, 24.0, 1.78).len() < alive(&d, 24, 24.0, 1.78).len(), "more once the beat lands");
    let mut s = beating("snow");
    s["react"] = json!({"level": 1.0});
    let loud: f64 = alive(&s, 24, 24.0, 1.78).iter().map(|p| p.alpha).sum();
    let quiet: f64 = alive(&s, 30, 24.0, 1.78).iter().map(|p| p.alpha).sum();
    assert!(loud > quiet * 2.0, "brighter when loud ({loud:.1} vs {quiet:.1})");
}

#[test]
fn performed_controls_shape_what_is_born_after() {
    // Sparks from a point: the amount performed down to nothing at frame 24.
    let mut d = look("sparks").unwrap();
    d["keys"] = json!({"rate": [{"t": 0, "v": 300}, {"t": 23, "v": 300}, {"t": 24, "v": 0}]});
    assert!(!alive(&d, 20, 24.0, 1.78).is_empty());
    assert!(alive(&d, 60, 24.0, 1.78).is_empty(), "none born after the amount went to nothing: all gone a second later");
    assert_eq!(alive(&d, 30, 24.0, 1.78), alive(&d, 30, 24.0, 1.78), "the same every time");
    // The direction performed from right (0) to left (180) at frame 12: those born after head left.
    let mut d = look("sparks").unwrap();
    d["gravity"] = json!(0.0);
    d["spread"] = json!(0.0);
    d["keys"] = json!({"direction": [{"t": 0, "v": 0}, {"t": 11, "v": 0}, {"t": 12, "v": 180}]});
    let ps = alive(&d, 30, 24.0, 1.78);
    let left = ps.iter().filter(|p| p.vx < 0.0).count();
    let right = ps.iter().filter(|p| p.vx > 0.0).count();
    assert!(left > right, "most alive at frame 30 were born after the turn ({left} left, {right} right)");
    // A point performed across the frame: the newest particles where it is now.
    let mut d = look("sparks").unwrap();
    d["speed"] = json!([0.0, 0.0]);
    d["gravity"] = json!(0.0);
    d["drag"] = json!(0.0);
    d["keys"] = json!({"emitter.x": [{"t": 0, "v": 0.1}, {"t": 48, "v": 0.9}]});
    let xs: Vec<f64> = alive(&d, 48, 24.0, 1.78).iter().map(|p| p.x).collect();
    assert!(xs.iter().cloned().fold(f64::MIN, f64::max) > 0.85, "the newest at the end of its move");
}

#[test]
fn sprites_draw_built_in_pictures_and_files() {
    for kind in particles::sprites::BUILT_IN {
        let mut d = look("snow").unwrap();
        d["sprite"] = json!({"kind": kind, "spin": [30, 90]});
        d["size"] = json!([0.03, 0.05]);
        let f = render(&d, 60, 24.0, 480, 270);
        assert!(lit(&f) > 200, "{kind}: {} pixels", lit(&f));
        assert_ne!(f, render(&look("snow").unwrap(), 60, 24.0, 480, 270), "{kind}: not the dots");
    }
    // A PNG of our own: a red square, untinted.
    let dir = std::env::temp_dir().join(format!("sprite-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("red.png");
    {
        let file = std::fs::File::create(&path).unwrap();
        let mut enc = png::Encoder::new(std::io::BufWriter::new(file), 8, 8);
        enc.set_color(png::ColorType::Rgba);
        enc.set_depth(png::BitDepth::Eight);
        let mut wr = enc.write_header().unwrap();
        wr.write_image_data(&[255u8, 0, 0, 255].repeat(64)).unwrap();
    }
    let mut d = look("dust").unwrap();
    d["sprite"] = json!({"kind": "file", "src": path.to_str().unwrap(), "tint": false});
    d["size"] = json!([0.05, 0.05]);
    d["blend"] = json!("over");
    let f = render(&d, 60, 24.0, 480, 270);
    let reds = f.rgba.chunks(4).filter(|p| p[0] > 100 && p[1] < 20 && p[2] < 20).count();
    assert!(reds > 100, "the file's red squares ({reds})");
    // A clip's frames: two pictures, alternating per particle as it ages.
    let blue = dir.join("blue.png");
    {
        let file = std::fs::File::create(&blue).unwrap();
        let mut enc = png::Encoder::new(std::io::BufWriter::new(file), 8, 8);
        enc.set_color(png::ColorType::Rgba);
        enc.set_depth(png::BitDepth::Eight);
        enc.write_header().unwrap().write_image_data(&[0u8, 0, 255, 255].repeat(64)).unwrap();
    }
    d["sprite"] = json!({"kind": "file", "frames": [path.to_str().unwrap(), blue.to_str().unwrap()], "fps": 12, "tint": false});
    let f = render(&d, 60, 24.0, 480, 270);
    let blues = f.rgba.chunks(4).filter(|p| p[2] > 100 && p[0] < 20).count();
    let reds = f.rgba.chunks(4).filter(|p| p[0] > 100 && p[2] < 20).count();
    assert!(blues > 50 && reds > 50, "both of the clip's frames ({reds} red, {blues} blue)");
}
