//! The simulated kind of particle (docs/tracking-particles-spec.md, step 6): for what a
//! formula can't do, state carried from frame to frame: particles bouncing off a floor
//! and the frame's sides, pushing each other apart, pulled to (or pushed from) a point,
//! with forces that change as they go (performed: the document's keys, read at each
//! step). One step a frame, the frame's own time, never the clock: the same document
//! gives the same particles every time, on any machine (in double precision on the CPU,
//! where a GPU's floating point would differ from card to card and break that).
//!
//! Scrubbing: the state is kept every CHECKPOINT frames (by the document's hash), so a
//! frame is reached from the nearest checkpoint before it, not from the start.
//!
//! A simulated document has `sim`: {"floor": 0.9 (a fraction of the height; absent, none),
//! "bounce": 0.5, "friction": 0.2, "walls": true, "repel": {"radius": 0.015, "strength":
//! 0.5}, "attract": {"x": 0.5, "y": 0.5, "strength": 0.3}} beside the usual settings
//! (emitter, amount, life, speed, direction, spread, gravity, wind, drag, size, colors).

use std::collections::{BTreeMap, HashMap};
use std::sync::{Mutex, OnceLock};

use serde_json::Value;

use crate::{Particle, keyed, rnd};

pub const CHECKPOINT: i64 = 12;
const KEPT: usize = 24; // documents' checkpoints kept

#[derive(Clone, Debug, PartialEq)]
struct P {
    id: u64,
    x: f64,
    y: f64,
    vx: f64,
    vy: f64,
    age: f64,
    life: f64,
    size: f64,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct State {
    frame: i64,
    born: f64,
    ps: Vec<P>,
}

type Kept = HashMap<u64, BTreeMap<i64, State>>;
static CHECKPOINTS: OnceLock<Mutex<(Kept, Vec<u64>)>> = OnceLock::new();

fn hash(doc: &Value) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut h = std::collections::hash_map::DefaultHasher::new();
    doc.to_string().hash(&mut h);
    h.finish()
}

fn num(v: &Value, k: &str, d: f64) -> f64 {
    v.get(k).and_then(Value::as_f64).unwrap_or(d)
}

fn range(v: &Value, k: &str, d: (f64, f64)) -> (f64, f64) {
    match v.get(k) {
        Some(Value::Array(a)) if a.len() >= 2 => (a[0].as_f64().unwrap_or(d.0), a[1].as_f64().unwrap_or(d.1)),
        Some(x) if x.is_number() => (x.as_f64().unwrap_or(d.0), x.as_f64().unwrap_or(d.0)),
        _ => d,
    }
}

/// One frame's step: particles born (the amount, performed or not), forces applied
/// (as performed at this frame), moved, bounced, pushed apart, aged; the dead let go.
fn step(doc: &Value, s: &mut State, fps: f64, aspect: f64) {
    let dt = 1.0 / fps;
    let f = s.frame as f64;
    let seed = doc.get("seed").and_then(Value::as_u64).unwrap_or(1);
    let sim = doc.get("sim").cloned().unwrap_or(Value::Null);
    let k = |name: &str, plain: f64| keyed(doc, name, f).unwrap_or(plain);
    let mid = |r: (f64, f64)| (r.0 + r.1) / 2.0;
    let rate = k("rate", num(doc, "rate", 60.0)).max(0.0);
    let life = range(doc, "life", (2.0, 3.0));
    let speed = range(doc, "speed", (0.1, 0.2));
    let sp_mid = k("speed", mid(speed));
    let dir = k("direction", num(doc, "direction", 90.0));
    let spread = k("spread", num(doc, "spread", 30.0));
    let gravity = k("gravity", num(doc, "gravity", 0.0));
    let wind = k("wind", num(doc, "wind", 0.0));
    let drag = num(doc, "drag", 0.0).max(0.0);
    let size = range(doc, "size", (0.004, 0.006));
    let em = doc.get("emitter").cloned().unwrap_or(Value::Null);
    let ekind = em.get("kind").and_then(Value::as_str).unwrap_or("point");
    // Born this frame: the amount summed reaching the next whole particles.
    let before = s.born;
    s.born += rate * dt;
    for n in before.ceil() as u64..s.born.ceil() as u64 {
        let (u, v) = (rnd(seed, n, 1), rnd(seed, n, 2));
        let (ex, ey) = match ekind {
            "frame" => (u, v),
            "above" => (0.5 + (u - 0.5) * num(&em, "width", 1.2), -0.02),
            "below" => (0.5 + (u - 0.5) * num(&em, "width", 1.2), 1.02),
            "line" => {
                let (x, y, x2, y2) = (num(&em, "x", 0.4), num(&em, "y", 0.5), num(&em, "x2", 0.6), num(&em, "y2", 0.5));
                (x + (x2 - x) * u, y + (y2 - y) * u)
            }
            _ => (k("emitter.x", num(&em, "x", 0.5)), k("emitter.y", num(&em, "y", 0.5))),
        };
        let sp = sp_mid * (speed.0 + (speed.1 - speed.0) * rnd(seed, n, 4)) / mid(speed).max(1e-9);
        let a = (dir + (rnd(seed, n, 5) - 0.5) * spread).to_radians();
        s.ps.push(P {
            id: n, x: ex, y: ey, vx: sp * a.cos() / aspect, vy: -sp * a.sin(), age: 0.0,
            life: life.0 + (life.1 - life.0) * rnd(seed, n, 3), size: size.0 + (size.1 - size.0) * rnd(seed, n, 7),
        });
    }
    // Forces: gravity and wind, drag, a point pulling (or pushing).
    let att = sim.get("attract");
    for p in s.ps.iter_mut() {
        p.vy += gravity * dt;
        p.vx += wind * dt / aspect;
        if drag > 0.0 {
            let d = (-drag * dt).exp();
            p.vx *= d;
            p.vy *= d;
        }
        if let Some(a) = att {
            let (ax, ay, st) = (num(a, "x", 0.5), num(a, "y", 0.5), num(a, "strength", 0.3));
            let (dx, dy) = ((ax - p.x) * aspect, ay - p.y);
            let d2 = dx * dx + dy * dy + 0.002;
            p.vx += st * dx / d2.sqrt() / d2.max(0.01) * dt * 0.05 / aspect;
            p.vy += st * dy / d2.sqrt() / d2.max(0.01) * dt * 0.05;
        }
    }
    // Pushing each other apart: neighbors found in a grid of cells a radius wide.
    if let Some(r) = sim.get("repel") {
        let (rad, st) = (num(r, "radius", 0.015).max(1e-4), num(r, "strength", 0.5));
        let mut grid: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
        for (i, p) in s.ps.iter().enumerate() {
            grid.entry(((p.x * aspect / rad).floor() as i64, (p.y / rad).floor() as i64)).or_default().push(i);
        }
        let mut push = vec![(0.0, 0.0); s.ps.len()];
        for (i, p) in s.ps.iter().enumerate() {
            let (cx, cy) = ((p.x * aspect / rad).floor() as i64, (p.y / rad).floor() as i64);
            for gx in cx - 1..=cx + 1 {
                for gy in cy - 1..=cy + 1 {
                    for &j in grid.get(&(gx, gy)).map(Vec::as_slice).unwrap_or(&[]) {
                        if j == i {
                            continue;
                        }
                        let q = &s.ps[j];
                        let (dx, dy) = ((p.x - q.x) * aspect, p.y - q.y);
                        let d = (dx * dx + dy * dy).sqrt();
                        if d < rad && d > 1e-9 {
                            let k = st * (1.0 - d / rad) / d;
                            push[i].0 += dx * k / aspect;
                            push[i].1 += dy * k;
                        }
                    }
                }
            }
        }
        for (p, (px, py)) in s.ps.iter_mut().zip(push) {
            p.vx += px * dt;
            p.vy += py * dt;
        }
    }
    // Moved, then kept off the floor and inside the sides.
    let floor = sim.get("floor").and_then(Value::as_f64);
    let (bounce, friction) = (num(&sim, "bounce", 0.5), num(&sim, "friction", 0.2));
    let walls = sim.get("walls").and_then(Value::as_bool).unwrap_or(false);
    for p in s.ps.iter_mut() {
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        if let Some(fl) = floor
            && p.y > fl
        {
            p.y = fl - (p.y - fl) * bounce;
            p.vy = -p.vy.abs() * bounce;
            p.vx *= 1.0 - friction;
        }
        if walls && (p.x < 0.0 || p.x > 1.0) {
            p.x = p.x.clamp(0.0, 1.0);
            p.vx = -p.vx * bounce;
        }
        p.age += dt;
    }
    s.ps.retain(|p| p.age <= p.life);
    s.frame += 1;
}

/// The state at clip frame `frame`: from the nearest checkpoint before it (else the
/// start), checkpoints kept on the way.
fn state_at(doc: &Value, frame: i64, fps: f64, aspect: f64) -> State {
    let key = hash(doc) ^ (fps.to_bits()) ^ aspect.to_bits().rotate_left(17);
    let kept = CHECKPOINTS.get_or_init(|| Mutex::new((HashMap::new(), Vec::new())));
    let mut s = {
        let k = kept.lock().unwrap();
        k.0.get(&key).and_then(|m| m.range(..=frame).next_back().map(|(_, s)| s.clone())).unwrap_or_default()
    };
    let mut fresh = Vec::new();
    while s.frame < frame {
        step(doc, &mut s, fps, aspect);
        if s.frame % CHECKPOINT == 0 {
            fresh.push(s.clone());
        }
    }
    if !fresh.is_empty() {
        let mut k = kept.lock().unwrap();
        if !k.0.contains_key(&key) {
            k.1.push(key);
            if k.1.len() > KEPT {
                let gone = k.1.remove(0);
                k.0.remove(&gone);
            }
        }
        let m = k.0.entry(key).or_default();
        for c in fresh {
            m.insert(c.frame, c);
        }
    }
    s
}

/// How many checkpoints are kept for a document (for the tests and the panel).
pub fn checkpoints(doc: &Value, fps: f64, aspect: f64) -> usize {
    let key = hash(doc) ^ (fps.to_bits()) ^ aspect.to_bits().rotate_left(17);
    CHECKPOINTS.get().and_then(|k| k.lock().ok().map(|k| k.0.get(&key).map(BTreeMap::len).unwrap_or(0))).unwrap_or(0)
}

/// The simulated particles at clip frame `frame`, as the drawing takes them.
pub fn alive(doc: &Value, frame: i64, fps: f64, aspect: f64) -> Vec<Particle> {
    let s = state_at(doc, frame.max(0), fps, aspect);
    let cols = doc.get("colour").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(crate::colour).collect::<Vec<_>>()).unwrap_or_default();
    let (c0, c1) = (cols.first().copied().unwrap_or([1.0; 3]), cols.get(1).or(cols.first()).copied().unwrap_or([1.0; 3]));
    let opacity = num(doc, "opacity", 1.0);
    let fade = range(doc, "fade", (0.1, 0.3));
    s.ps.iter()
        .map(|p| {
            let t = p.age / p.life.max(1e-6);
            let fi = if fade.0 > 0.0 { (t / fade.0).min(1.0) } else { 1.0 };
            let fo = if fade.1 > 0.0 { ((1.0 - t) / fade.1).min(1.0) } else { 1.0 };
            Particle { x: p.x, y: p.y, vx: p.vx, vy: p.vy, size: p.size, rgb: [0, 1, 2].map(|j| c0[j] + (c1[j] - c0[j]) * t), alpha: (opacity * fi * fo).clamp(0.0, 1.0), id: p.id, age: p.age }
        })
        .collect()
}
