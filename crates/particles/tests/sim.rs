//! The simulated kind (docs/tracking-particles-spec.md, step 6).

use particles::{render, sim};
use serde_json::{json, Value};

fn falling(extra: Value) -> Value {
    let mut d = json!({"seed": 3, "rate": 200, "life": [6.0, 6.0], "emitter": {"kind": "point", "x": 0.5, "y": 0.2},
        "speed": [0.2, 0.4], "direction": 90, "spread": 120, "gravity": 1.5, "size": [0.006, 0.006], "colour": ["#ffffff", "#ffffff"], "opacity": 1.0,
        "fade": [0.0, 0.0], "blend": "over", "sim": {"floor": 0.8, "bounce": 0.4, "friction": 0.3}});
    if let (Some(o), Some(e)) = (d.as_object_mut(), extra.as_object()) {
        for (k, v) in e {
            o.insert(k.clone(), v.clone());
        }
    }
    d
}

#[test]
fn they_land_on_the_floor_and_stay_above_it() {
    let d = falling(json!({}));
    let ps = sim::alive(&d, 96, 24.0, 16.0 / 9.0);
    assert!(ps.len() > 100);
    assert!(ps.iter().all(|p| p.y <= 0.8 + 1e-9), "none below the floor");
    assert!(ps.iter().filter(|p| (p.y - 0.8).abs() < 0.02).count() > 40, "many lying on it");
}

#[test]
fn any_frame_the_same_reached_from_a_checkpoint_or_the_start() {
    let d = falling(json!({"seed": 9}));
    let straight = render(&d, 100, 24.0, 320, 180);
    let mut d2 = d.clone();
    d2["seed"] = json!(9); // the same document: its checkpoints used now
    for f in [30, 60, 99] {
        let _ = render(&d2, f, 24.0, 320, 180);
    }
    assert!(sim::checkpoints(&d, 24.0, 320.0 / 180.0) >= 8, "checkpoints kept on the way");
    assert_eq!(render(&d2, 100, 24.0, 320, 180), straight, "frame 100 the same from a checkpoint");
    let t0 = std::time::Instant::now();
    let _ = render(&d2, 101, 24.0, 320, 180);
    assert!(t0.elapsed().as_millis() < 200, "a frame after a checkpoint is quick");
}

#[test]
fn pushing_apart_spreads_them_out() {
    let packed = falling(json!({"gravity": 0.0, "speed": [0.0, 0.01], "sim": {}}));
    let apart = falling(json!({"gravity": 0.0, "speed": [0.0, 0.01], "sim": {"repel": {"radius": 0.05, "strength": 2.0}}}));
    let spread = |d: &Value| {
        let ps = sim::alive(d, 48, 24.0, 1.0);
        let (mx, my) = (ps.iter().map(|p| p.x).sum::<f64>() / ps.len() as f64, ps.iter().map(|p| p.y).sum::<f64>() / ps.len() as f64);
        ps.iter().map(|p| (p.x - mx).hypot(p.y - my)).sum::<f64>() / ps.len() as f64
    };
    assert!(spread(&apart) > spread(&packed) * 2.0, "{} vs {}", spread(&apart), spread(&packed));
}

#[test]
fn a_point_pulls_them_in() {
    let free = falling(json!({"gravity": 0.0, "emitter": {"kind": "frame"}, "speed": [0.0, 0.0], "sim": {}}));
    let pulled = falling(json!({"gravity": 0.0, "emitter": {"kind": "frame"}, "speed": [0.0, 0.0], "sim": {"attract": {"x": 0.5, "y": 0.5, "strength": 3.0}}}));
    let dist = |d: &Value| {
        let ps = sim::alive(d, 60, 24.0, 1.0);
        ps.iter().map(|p| (p.x - 0.5).hypot(p.y - 0.5)).sum::<f64>() / ps.len() as f64
    };
    assert!(dist(&pulled) < dist(&free) * 0.8, "{} vs {}", dist(&pulled), dist(&free));
}

#[test]
fn gravity_performed_mid_way_changes_what_follows() {
    let plain = falling(json!({"sim": {}}));
    let mut flipped = plain.clone();
    flipped["keys"] = json!({"gravity": [{"t": 0, "v": 1.5}, {"t": 23, "v": 1.5}, {"t": 24, "v": -1.5}]});
    let my = |d: &Value, f: i64| {
        let ps = sim::alive(d, f, 24.0, 1.0);
        ps.iter().map(|p| p.y).sum::<f64>() / ps.len() as f64
    };
    assert!((my(&plain, 20) - my(&flipped, 20)).abs() < 1e-12, "the same before the change");
    assert!(my(&flipped, 60) < my(&plain, 60) - 0.1, "rising after it ({} vs {})", my(&flipped, 60), my(&plain, 60));
}

#[test]
#[ignore] // timing: cargo test --release -p particles --test sim -- --ignored --nocapture
fn fast_enough() {
    let d = falling(json!({"rate": 800, "sim": {"floor": 0.8, "repel": {"radius": 0.01, "strength": 0.5}}}));
    let t0 = std::time::Instant::now();
    let _ = sim::alive(&d, 240, 24.0, 16.0 / 9.0);
    println!("ten seconds simulated, {} particles at the end: {:.0} ms", sim::alive(&d, 240, 24.0, 16.0 / 9.0).len(), t0.elapsed().as_secs_f64() * 1000.0);
    let t1 = std::time::Instant::now();
    for f in 241..251 {
        let _ = render(&d, f, 24.0, 1920, 1080);
    }
    println!("then a 1080p frame each: {:.1} ms", t1.elapsed().as_secs_f64() * 100.0);
}
