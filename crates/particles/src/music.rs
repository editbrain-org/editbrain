//! Particles moved by sound (docs/tracking-particles-spec.md, step 4): the document's
//! `sound` ({"frames": [[level, bass, mids, highs, beat, b0..b15], ...]}, a row for each
//! of the clip's frames, worked out from the samples by the engine's particle_sound) read at
//! the frame drawn, so a render matches the monitor.
//!
//! Any look can follow it (`react`: {"level": k} its opacity with the loudness, {"bass":
//! k} its size with the bass, {"beats": n} n particles thrown on each beat); the music
//! looks (`music`) are drawn from it outright: "burst" (thrown out from the middle on
//! each beat, bass setting how far, highs how many), "ring" (the spectrum round a
//! circle, each band pushing its particles out as it gets louder), "flow" (glowing
//! ribbons swaying with the mids and swelling with the level), "drift" (a deep field
//! flying past, the level its speed, the bass pulsing its size).

use serde_json::Value;

use crate::{Particle, rnd};

/// The sound's row for clip frame `p`, or None (silence) outside it.
pub fn at(doc: &Value, p: i64) -> Option<Vec<f64>> {
    let rows = doc.pointer("/sound/frames")?.as_array()?;
    let r = rows.get(usize::try_from(p).ok()?)?.as_array()?;
    Some(r.iter().map(|v| v.as_f64().unwrap_or(0.0)).collect())
}

fn val(row: &Option<Vec<f64>>, i: usize) -> f64 {
    row.as_ref().and_then(|r| r.get(i).copied()).unwrap_or(0.0)
}

/// The frames before `p` (back to `back`) with a beat starting on them.
pub fn beats(doc: &Value, p: i64, back: i64) -> Vec<i64> {
    ((p - back).max(0)..=p).filter(|&f| at(doc, f).is_some_and(|r| r.get(4).copied().unwrap_or(0.0) >= 0.999)).collect()
}

fn hue(h: f64) -> [f64; 3] {
    let h = h.rem_euclid(360.0) / 60.0;
    let x = 1.0 - (h % 2.0 - 1.0).abs();
    let (r, g, b) = match h as i32 {
        0 => (1.0, x, 0.0),
        1 => (x, 1.0, 0.0),
        2 => (0.0, 1.0, x),
        3 => (0.0, x, 1.0),
        4 => (x, 0.0, 1.0),
        _ => (1.0, 0.0, x),
    };
    [0.35 + 0.65 * r, 0.35 + 0.65 * g, 0.35 + 0.65 * b]
}

fn dot(x: f64, y: f64, size: f64, rgb: [f64; 3], alpha: f64) -> Particle {
    Particle { x, y, vx: 0.0, vy: 0.0, size, rgb, alpha: alpha.clamp(0.0, 1.0), id: 0, age: 0.0 }
}

/// A music look's particles at clip frame `p`.
pub fn look(doc: &Value, kind: &str, p: i64, fps: f64, aspect: f64) -> Vec<Particle> {
    let seed = doc.get("seed").and_then(Value::as_u64).unwrap_or(1);
    let row = at(doc, p);
    let (level, bass, mids) = (val(&row, 0), val(&row, 1), val(&row, 2));
    let t = p as f64 / fps;
    let mut out = Vec::new();
    match kind {
        "burst" => {
            let warm = [[1.0, 0.83, 0.54], [1.0, 0.6, 0.35], [1.0, 0.44, 0.57], [1.0, 0.91, 0.77], [1.0, 0.69, 0.36]];
            for b in beats(doc, p, (1.2 * fps) as i64) {
                let r = at(doc, b);
                let n = 30 + (150.0 * val(&r, 3)) as u64;
                let reach = 0.15 + 0.6 * val(&r, 1);
                let age = (p - b) as f64 / fps;
                let fade = 1.0 - age / 1.2;
                for j in 0..n {
                    let i = (b as u64) << 16 | j;
                    let a = rnd(seed, i, 1) * std::f64::consts::TAU;
                    let d = reach * (0.3 + 0.7 * rnd(seed, i, 2)) * (1.0 - (-1.5 * age).exp()) / 1.5 * 2.0;
                    let size = 0.002 + 0.005 * (1.0 - d.min(1.0)) * rnd(seed, i, 3);
                    out.push(dot(0.5 + a.cos() * d / aspect, 0.5 + a.sin() * d, size, warm[(j % 5) as usize], fade));
                }
            }
            out.push(dot(0.5, 0.5, 0.03 + 0.06 * level, [1.0, 0.96, 0.88], 0.3 + 0.6 * level));
        }
        "ring" => {
            let bands = 64;
            for k in 0..bands {
                let f = k as f64 / bands as f64;
                // The sixteen bands round the circle, between them in a line.
                let x = f * 15.0;
                let (lo, hi) = (x.floor() as usize, (x.floor() as usize + 1).min(15));
                let v = val(&row, 5 + lo) * (1.0 - x.fract()) + val(&row, 5 + hi) * x.fract();
                let a = (-90.0 + f * 360.0).to_radians();
                let rgb = hue(190.0 + 120.0 * (f * std::f64::consts::PI).sin().abs());
                for s in 0..4 {
                    let d = 0.2 + (0.04 + 0.16 * v) * (s + 1) as f64 / 4.0;
                    out.push(dot(0.5 + a.cos() * d / aspect, 0.5 + a.sin() * d, 0.006 - 0.001 * s as f64, rgb, 1.0 - 0.2 * s as f64));
                }
            }
        }
        "flow" => {
            let cols = [[0.49, 0.94, 0.9], [0.62, 0.72, 1.0], [0.88, 0.65, 1.0], [1.0, 0.7, 0.85]];
            for (k, c) in cols.iter().enumerate() {
                let ph = k as f64 * 1.7;
                let amp = 0.08 + 0.15 * mids;
                let thick = 0.004 + 0.012 * level;
                let steps = 220;
                for s in 0..=steps {
                    let x = s as f64 / steps as f64;
                    let y = 0.5 + (k as f64 - 1.5) * 0.05 + amp * (std::f64::consts::TAU * (x * 1.3 + t * 0.15) + ph).sin();
                    out.push(dot(x, y, thick * 3.0, *c, 0.12));
                    out.push(dot(x, y, thick, *c, 0.7));
                }
            }
            for b in beats(doc, p, (1.0 * fps) as i64) {
                let age = (p - b) as f64 / fps;
                for j in 0..40u64 {
                    let i = (b as u64) << 16 | j;
                    let x = rnd(seed, i, 1);
                    let y = 0.5 + 0.15 * (std::f64::consts::TAU * (x * 1.3 + b as f64 / fps * 0.15)).sin() - 0.12 * age * rnd(seed, i, 2);
                    out.push(dot(x, y, 0.004, cols[(j % 4) as usize], 1.0 - age));
                }
            }
        }
        _ => {
            // Drift: how far it has flown is the loudness summed up to here, so any frame
            // is drawn from the frames before it (no state carried).
            let mut travel = 0.0;
            for f in 0..=p.max(0) {
                travel += (0.25 + val(&at(doc, f), 0)) / fps;
            }
            let pulse = 1.0 + 1.5 * bass;
            for i in 0..420u64 {
                let a = rnd(seed, i, 1) * std::f64::consts::TAU;
                let r0 = 0.05 + rnd(seed, i, 2);
                let z = (rnd(seed, i, 3) - travel * 0.12).rem_euclid(1.0);
                let d = r0 * 0.12 / (z + 0.05);
                if d > 1.2 {
                    continue;
                }
                let size = (0.0008 / (z + 0.1)) * pulse;
                let rgb = if i % 7 == 0 { [1.0, 0.89, 0.66] } else { [0.72, 0.78, 1.0] };
                let alpha = (1.0 - z) * (z * 8.0).min(1.0);
                out.push(dot(0.5 + a.cos() * d / aspect, 0.5 + a.sin() * d, size, rgb, alpha));
            }
        }
    }
    out
}
