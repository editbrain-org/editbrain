//! Particles (docs/tracking-particles-spec.md, "two kinds of particle": the formula
//! kind). Each particle is born at a set moment, worked out from the document's seed,
//! and where it is, how big and what color, is a formula of its age: thrown from its
//! emitter at a speed in a direction, pulled by gravity and wind, slowed by drag,
//! wandering with turbulence. So any frame is drawn directly: scrubbing, playing and
//! rendering show the same picture, and nothing needs simulating from the start.
//!
//! A document (JSON, kept on a particle clip as "editbrain.particles"):
//!
//! ```json
//! {"look": "snow", "seed": 1, "rate": 120, "life": [4, 6], "prewarm": 5,
//!  "emitter": {"kind": "above", "x": 0.5, "y": 0.5, "x2": 0.6, "y2": 0.5, "width": 1.2,
//!              "track": 0, "samples": [[frame, x, y, conf]...], "map": [a, k], "offset": [0, 0]},
//!  "speed": [0.05, 0.1], "direction": 270, "spread": 20, "gravity": 0.02, "wind": 0.01,
//!  "drag": 0, "turbulence": [0.01, 0.5], "size": [0.004, 0.008], "grow": [1, 1],
//!  "colour": ["#ffffff", "#ffffff"], "opacity": 0.9, "fade": [0.1, 0.3],
//!  "shape": "dot", "streak": 0.03, "blend": "add", "bursts": [[frame, count]...]}
//! ```
//!
//! Places are fractions of the frame from its top left (x right, y down), as tracks are;
//! sizes and speeds are in frame heights (a second for speeds, a second squared for
//! gravity); directions in degrees, 0 to the right, 90 up. Ranges `[lo, hi]` give each
//! particle its own value between them. Emitters: "frame" (anywhere on it), "above" (a
//! line just above it, `width` frames wide: rain, snow), "below", "point" (x, y), "line"
//! (x, y to x2, y2), "track" (a tracked point: its samples, the track's file frame for
//! the particle clip's frame `p` being `a + k * p`, the particle born where it was then,
//! plus `offset`). `bursts` throw `count` particles at once on a frame (a muzzle flash).

use serde_json::Value;

pub mod music;
pub mod sim;
pub mod sprites;

/// A frame drawn: premultiplied R, G, B, A, 8 bits each, rows top to bottom.
#[derive(Clone, Debug, PartialEq)]
pub struct Frame {
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
}

/// Particles alive at once, at most.
pub const MAX_ALIVE: usize = 40_000;

fn num(v: &Value, k: &str, d: f64) -> f64 {
    v.get(k).and_then(Value::as_f64).unwrap_or(d)
}

/// A `[lo, hi]` range (or one number).
fn range(v: &Value, k: &str, d: (f64, f64)) -> (f64, f64) {
    match v.get(k) {
        Some(Value::Array(a)) if a.len() >= 2 => (a[0].as_f64().unwrap_or(d.0), a[1].as_f64().unwrap_or(d.1)),
        Some(x) if x.is_number() => {
            let n = x.as_f64().unwrap_or(d.0);
            (n, n)
        }
        _ => d,
    }
}

/// A color "#rrggbb" as linear-ish 0..1 floats (straight).
pub(crate) fn colour(s: &str) -> [f64; 3] {
    let h = s.trim_start_matches('#');
    let b = |i: usize| u8::from_str_radix(h.get(i..i + 2).unwrap_or("ff"), 16).unwrap_or(255) as f64 / 255.0;
    if h.len() >= 6 { [b(0), b(2), b(4)] } else { [1.0; 3] }
}

/// A number from 0 to 1, the same every time for (seed, particle, what).
pub(crate) fn rnd(seed: u64, i: u64, what: u64) -> f64 {
    let mut x = seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) ^ i.wrapping_mul(0xC2B2_AE3D_27D4_EB4F) ^ what.wrapping_mul(0x1656_67B1_9E37_79F9);
    x ^= x >> 33;
    x = x.wrapping_mul(0xFF51_AFD7_ED55_8CCD);
    x ^= x >> 33;
    x = x.wrapping_mul(0xC4CE_B9FE_1A85_EC53);
    x ^= x >> 33;
    (x >> 11) as f64 / (1u64 << 53) as f64
}

fn between(r: (f64, f64), t: f64) -> f64 {
    r.0 + (r.1 - r.0) * t
}

/// A performed control's value at clip frame `f` (a fraction between too): its keys
/// (`keys.<name>`: [{"t": frame, "v": value}...], made by performing, step 5), in a line
/// between them, the first before and the last after; None if it has none.
pub fn keyed(doc: &Value, name: &str, f: f64) -> Option<f64> {
    let ks = doc.get("keys")?.get(name)?.as_array()?;
    let pts: Vec<(f64, f64)> = ks.iter().filter_map(|k| Some((k.get("t")?.as_f64()?, k.get("v")?.as_f64()?))).collect();
    let (first, last) = (pts.first()?, pts.last()?);
    if f <= first.0 {
        return Some(first.1);
    }
    if f >= last.0 {
        return Some(last.1);
    }
    let i = pts.partition_point(|p| p.0 <= f);
    let (a, b) = (pts[i - 1], pts[i]);
    Some(a.1 + (b.1 - a.1) * (f - a.0) / (b.0 - a.0))
}

/// A tracked emitter's place at a file frame (a fraction between them too), or None.
fn track_at(samples: &[Vec<f64>], f: f64) -> Option<(f64, f64)> {
    let i = samples.partition_point(|s| s[0] < f);
    if let Some(s) = samples.get(i)
        && s[0] == f
    {
        return Some((s[1], s[2]));
    }
    let (a, b) = (samples.get(i.checked_sub(1)?)?, samples.get(i)?);
    let t = (f - a[0]) / (b[0] - a[0]);
    Some((a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))
}

/// One particle as it is at a moment: where (frame fractions), its velocity (frame
/// heights a second, y down), size (frame heights), color and opacity.
#[derive(Clone, Debug, PartialEq)]
pub struct Particle {
    pub x: f64,
    pub y: f64,
    pub vx: f64,
    pub vy: f64,
    pub size: f64,
    pub rgb: [f64; 3],
    pub alpha: f64,
    /// Which particle (its own number, for a sprite's turn and clip frame) and its age.
    pub id: u64,
    pub age: f64,
}

/// The particles alive at `frame` (the clip's frame, at `fps`), for a frame `aspect`
/// wide (width over height).
pub fn alive(doc: &Value, frame: i64, fps: f64, aspect: f64) -> Vec<Particle> {
    let seed = doc.get("seed").and_then(Value::as_u64).unwrap_or(1);
    let rate = num(doc, "rate", 60.0).max(0.0);
    let life = range(doc, "life", (2.0, 3.0));
    let life_max = life.0.max(life.1).max(1e-3);
    let prewarm = num(doc, "prewarm", 0.0).max(0.0);
    let t = frame as f64 / fps + prewarm;
    let em = doc.get("emitter").cloned().unwrap_or(Value::Null);
    let kind = em.get("kind").and_then(Value::as_str).unwrap_or("point").to_string();
    let samples: Vec<Vec<f64>> = em.get("samples").and_then(Value::as_array).map(|a| a.iter().filter_map(|s| s.as_array().map(|n| n.iter().filter_map(Value::as_f64).collect::<Vec<_>>())).filter(|s| s.len() >= 3).collect()).unwrap_or_default();
    let map = em.get("map").and_then(Value::as_array).map(|a| (a.first().and_then(Value::as_f64).unwrap_or(0.0), a.get(1).and_then(Value::as_f64).unwrap_or(1.0))).unwrap_or((0.0, 1.0));
    let off = em.get("offset").and_then(Value::as_array).map(|a| (a.first().and_then(Value::as_f64).unwrap_or(0.0), a.get(1).and_then(Value::as_f64).unwrap_or(0.0))).unwrap_or((0.0, 0.0));
    let speed = range(doc, "speed", (0.1, 0.2));
    let dir = num(doc, "direction", 90.0);
    let spread = num(doc, "spread", 30.0);
    let gravity = num(doc, "gravity", 0.0);
    let wind = num(doc, "wind", 0.0);
    let drag = num(doc, "drag", 0.0).max(0.0);
    let turb = range(doc, "turbulence", (0.0, 0.5));
    let size = range(doc, "size", (0.004, 0.006));
    let grow = range(doc, "grow", (1.0, 1.0));
    let cols = doc.get("colour").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_str).map(colour).collect::<Vec<_>>()).unwrap_or_default();
    let (c0, c1) = (cols.first().copied().unwrap_or([1.0; 3]), cols.get(1).or(cols.first()).copied().unwrap_or([1.0; 3]));
    // Following a sound (music.rs): opacity with the loudness and size with the bass, now.
    let react = doc.get("react").cloned().unwrap_or(Value::Null);
    let row = music::at(doc, frame);
    let level = row.as_ref().and_then(|r| r.first().copied()).unwrap_or(0.0);
    let bass_now = row.as_ref().and_then(|r| r.get(1).copied()).unwrap_or(0.0);
    let kl = num(&react, "level", 0.0).clamp(0.0, 1.0);
    let opacity = num(doc, "opacity", 1.0) * ((1.0 - kl) + kl * (level * 1.5).min(1.5));
    let size_k = 1.0 + num(&react, "bass", 0.0).max(0.0) * bass_now;
    let fade = range(doc, "fade", (0.1, 0.3));
    // Where particle i is born, and when.
    let emit = |i: u64, born: f64| -> Option<(f64, f64)> {
        let (u, v) = (rnd(seed, i, 1), rnd(seed, i, 2));
        let w = num(&em, "width", 1.2);
        Some(match kind.as_str() {
            "frame" => (u, v),
            "above" => (0.5 + (u - 0.5) * w, -0.02),
            "below" => (0.5 + (u - 0.5) * w, 1.02),
            "line" => {
                let (x, y, x2, y2) = (num(&em, "x", 0.4), num(&em, "y", 0.5), num(&em, "x2", 0.6), num(&em, "y2", 0.5));
                (x + (x2 - x) * u, y + (y2 - y) * u)
            }
            "track" => {
                let f = map.0 + map.1 * (born - prewarm) * fps;
                let (x, y) = track_at(&samples, f)?;
                (x + off.0, y + off.1)
            }
            _ => (num(&em, "x", 0.5), num(&em, "y", 0.5)),
        })
    };
    let mut out = Vec::new();
    // A performed control, at the moment a particle is born (its keys, else as set).
    let at_birth = |name: &str, born: f64, plain: f64| keyed(doc, name, (born - prewarm) * fps).unwrap_or(plain);
    let performed = doc.get("keys").and_then(Value::as_object).is_some_and(|m| !m.is_empty());
    let mut add = |i: u64, born: f64| {
        let age = t - born;
        let lf = between(life, rnd(seed, i, 3));
        if age < 0.0 || age > lf || out.len() >= MAX_ALIVE {
            return;
        }
        let Some((mut ex, mut ey)) = emit(i, born) else { return };
        let (mut speed, mut dir, mut spread, mut gravity, mut wind) = (speed, dir, spread, gravity, wind);
        let mut size = size;
        if performed {
            // What was performed: these as they were when the particle was born.
            let mid = |r: (f64, f64)| (r.0 + r.1) / 2.0;
            let scale = |r: (f64, f64), to: f64| { let m = mid(r).max(1e-9); (r.0 * to / m, r.1 * to / m) };
            speed = scale(speed, at_birth("speed", born, mid(speed)));
            size = scale(size, at_birth("size", born, mid(size)));
            dir = at_birth("direction", born, dir);
            spread = at_birth("spread", born, spread);
            gravity = at_birth("gravity", born, gravity);
            wind = at_birth("wind", born, wind);
            if matches!(kind.as_str(), "point" | "line") {
                ex = at_birth("emitter.x", born, ex);
                ey = at_birth("emitter.y", born, ey);
            }
        }
        let sp = between(speed, rnd(seed, i, 4));
        let a = (dir + (rnd(seed, i, 5) - 0.5) * spread).to_radians();
        let (v0x, v0y) = (sp * a.cos(), -sp * a.sin()); // frame heights a second, y down
        // Slowed by drag: traveled v/drag * (1 - e^-drag t), its speed v e^-drag t.
        let (k, kv) = if drag > 0.0 { ((1.0 - (-drag * age).exp()) / drag, (-drag * age).exp()) } else { (age, 1.0) };
        let mut dx = v0x * k + wind * age;
        let mut dy = v0y * k + 0.5 * gravity * age * age;
        let (amp, freq) = (turb.0, turb.1.max(0.0));
        if amp > 0.0 {
            let ph = rnd(seed, i, 6) * std::f64::consts::TAU;
            dx += amp * (age * freq * std::f64::consts::TAU + ph).sin();
            dy += amp * 0.5 * (age * freq * 1.7 * std::f64::consts::TAU + ph * 1.3).cos();
        }
        let life_t = age / lf;
        let fade_in = if fade.0 > 0.0 { (life_t / fade.0).min(1.0) } else { 1.0 };
        let fade_out = if fade.1 > 0.0 { ((1.0 - life_t) / fade.1).min(1.0) } else { 1.0 };
        let sz = between(size, rnd(seed, i, 7)) * between(grow, life_t) * size_k;
        let rgb = [0, 1, 2].map(|j| c0[j] + (c1[j] - c0[j]) * life_t);
        out.push(Particle {
            x: ex + dx / aspect,
            y: ey + dy,
            vx: (v0x * kv + wind) / aspect,
            vy: v0y * kv + gravity * age,
            size: sz,
            rgb,
            alpha: (opacity * fade_in * fade_out).clamp(0.0, 1.0),
            id: i,
            age,
        });
    };
    // A performed amount: particle i born when the amount summed so far reaches i
    // (worked out frame by frame from the start: no state carried).
    if doc.pointer("/keys/rate").is_some() {
        let mut n = 0.0f64;
        let end = (t * fps).ceil() as i64;
        let start = ((t - life_max) * fps).floor() as i64;
        for f in 0..=end {
            let r = keyed(doc, "rate", f as f64 - prewarm * fps).unwrap_or(rate).max(0.0) / fps;
            let (lo, hi) = (n, n + r);
            if f >= start {
                for i in lo.ceil() as u64..hi.ceil() as u64 {
                    let born = (f as f64 + (i as f64 - lo) / r.max(1e-9)) / fps;
                    add(i, born);
                }
            }
            n = hi;
        }
    } else if rate > 0.0 {
    // The steady stream: particle i born at i / rate.
        let first = ((t - life_max) * rate).floor().max(0.0) as u64;
        let last = (t * rate).floor().max(0.0) as u64;
        for i in first..=last {
            let born = i as f64 / rate + rnd(seed, i, 8) / rate;
            add(i, born);
        }
    }
    // Thrown on the sound's beats: `react.beats` at once on each.
    let per_beat = num(&react, "beats", 0.0).max(0.0) as u64;
    if per_beat > 0 {
        for b in music::beats(doc, frame, (life_max * fps).ceil() as i64) {
            let born = b as f64 / fps + prewarm;
            for j in 0..per_beat.min(2000) {
                add((1u64 << 41) + (b as u64) * 4096 + j, born);
            }
        }
    }
    // Bursts: `count` at once on a frame.
    if let Some(bs) = doc.get("bursts").and_then(Value::as_array) {
        for (bi, b) in bs.iter().enumerate() {
            let (Some(f), Some(n)) = (b.get(0).and_then(Value::as_f64), b.get(1).and_then(Value::as_u64)) else { continue };
            let born = f / fps + prewarm;
            for j in 0..n.min(5000) {
                add((1u64 << 40) + (bi as u64) * 10_000 + j, born);
            }
        }
    }
    out
}

/// The document drawn at `frame` (the clip's own, at `fps`), `width` x `height`.
pub fn render(doc: &Value, frame: i64, fps: f64, width: u32, height: u32) -> Frame {
    let (w, h) = (width.max(1) as usize, height.max(1) as usize);
    let mut acc = vec![0f32; w * h * 4];
    let aspect = w as f64 / h as f64;
    let shape = doc.get("shape").and_then(Value::as_str).unwrap_or("dot");
    let streak = num(doc, "streak", 0.04);
    let add = doc.get("blend").and_then(Value::as_str) != Some("over");
    let ps = match doc.get("music").and_then(Value::as_str) {
        Some(kind) => music::look(doc, kind, frame, fps, aspect),
        None if doc.get("sim").is_some() => sim::alive(doc, frame, fps, aspect),
        None => alive(doc, frame, fps, aspect),
    };
    let sprite = doc.get("sprite").filter(|s| s.is_object());
    let seed = doc.get("seed").and_then(Value::as_u64).unwrap_or(1);
    for p in ps {
        if let Some(sp) = sprite {
            draw_sprite(&mut acc, w, h, &p, sp, seed, add);
            continue;
        }
        let r = (p.size * h as f64 / 2.0).max(0.6);
        let (cx, cy) = (p.x * w as f64, p.y * h as f64);
        // A streak: discs along where it came from in the last moment.
        let (n, sx, sy) = if shape == "streak" {
            let (lx, ly) = (p.vx * streak * w as f64, p.vy * streak * h as f64);
            let len = lx.hypot(ly);
            (((len / r).ceil() as usize).clamp(1, 64), lx, ly)
        } else {
            (1, 0.0, 0.0)
        };
        for k in 0..n {
            let f = if n == 1 { 0.0 } else { k as f64 / (n - 1) as f64 };
            let (px, py) = (cx - sx * f, cy - sy * f);
            let a = p.alpha * if n == 1 { 1.0 } else { 1.0 - 0.8 * f } / if n > 1 { (n as f64).sqrt() } else { 1.0 };
            splat(&mut acc, w, h, px, py, r, p.rgb, a, add);
        }
    }
    let rgba = acc.iter().map(|v| (v.clamp(0.0, 1.0) * 255.0 + 0.5) as u8).collect();
    Frame { width: w as u32, height: h as u32, rgba }
}

/// A particle drawn as its sprite (sprites.rs): its picture turned and sized, tinted by
/// its color if asked, at its opacity.
fn draw_sprite(acc: &mut [f32], w: usize, h: usize, p: &Particle, sp: &Value, seed: u64, add: bool) {
    let kind = sp.get("kind").and_then(Value::as_str).unwrap_or("puff");
    let key = match kind {
        "file" => match sp.get("frames").and_then(Value::as_array).filter(|f| !f.is_empty()) {
            // A clip's frames, played from the particle's own start.
            Some(fr) => {
                let fps = sp.get("fps").and_then(Value::as_f64).unwrap_or(24.0);
                let start = (rnd(seed, p.id, 11) * fr.len() as f64) as usize;
                let i = (start + (p.age * fps) as usize) % fr.len();
                fr[i].as_str().unwrap_or_default().to_string()
            }
            None => sp.get("src").and_then(Value::as_str).unwrap_or_default().to_string(),
        },
        k => format!("built:{k}"),
    };
    let Some(tex) = sprites::get(&key) else { return };
    let tint = sp.get("tint").and_then(Value::as_bool).unwrap_or(true);
    let spin = range(sp, "spin", (0.0, 0.0));
    let turn = (rnd(seed, p.id, 12) * 360.0 + between(spin, rnd(seed, p.id, 13)) * p.age).to_radians();
    let side = (p.size * h as f64 * 2.0).max(1.5);
    let (cx, cy) = (p.x * w as f64, p.y * h as f64);
    let reach = side * 0.75;
    let (x0, x1) = ((cx - reach).floor().max(0.0) as usize, ((cx + reach).ceil() as usize + 1).min(w));
    let (y0, y1) = ((cy - reach).floor().max(0.0) as usize, ((cy + reach).ceil() as usize + 1).min(h));
    let (c, s) = (turn.cos(), turn.sin());
    let aspect = tex.w as f64 / tex.h.max(1) as f64;
    for y in y0..y1 {
        for x in x0..x1 {
            let (dx, dy) = (x as f64 + 0.5 - cx, y as f64 + 0.5 - cy);
            let (u, v) = ((c * dx + s * dy) / (side * aspect.max(1.0)) + 0.5, (-s * dx + c * dy) / (side / aspect.min(1.0)) + 0.5);
            if !(0.0..1.0).contains(&u) || !(0.0..1.0).contains(&v) {
                continue;
            }
            let t = tex.at(u, v);
            let a = t[3] * p.alpha as f32;
            if a <= 0.0 {
                continue;
            }
            let rgb = [0, 1, 2].map(|k| if tint { t[k] * p.rgb[k] as f32 } else { t[k] });
            let i = (y * w + x) * 4;
            if add {
                for k in 0..3 {
                    acc[i + k] += rgb[k] * a;
                }
                acc[i + 3] = (acc[i + 3] + a).min(1.0);
            } else {
                for k in 0..3 {
                    acc[i + k] = rgb[k] * a + acc[i + k] * (1.0 - a);
                }
                acc[i + 3] = a + acc[i + 3] * (1.0 - a);
            }
        }
    }
}

/// A soft disc of radius `r` pixels at (cx, cy), premultiplied: added (glowing light,
/// the discs adding up where they cross; playback lays the clip on with the Add blend) or
/// laid over.
#[allow(clippy::too_many_arguments)]
fn splat(acc: &mut [f32], w: usize, h: usize, cx: f64, cy: f64, r: f64, rgb: [f64; 3], alpha: f64, add: bool) {
    let (x0, x1) = ((cx - r).floor().max(0.0) as usize, ((cx + r).ceil() as usize + 1).min(w));
    let (y0, y1) = ((cy - r).floor().max(0.0) as usize, ((cy + r).ceil() as usize + 1).min(h));
    if x0 >= x1 || y0 >= y1 {
        return;
    }
    for y in y0..y1 {
        for x in x0..x1 {
            let d = ((x as f64 + 0.5 - cx).hypot(y as f64 + 0.5 - cy)) / r;
            if d >= 1.0 {
                continue;
            }
            // Full in the middle, soft at the edge: a spark a pixel or two across still bright.
            let k = (1.0 - d * d) * (1.0 - d * d);
            let a = (alpha * k) as f32;
            let i = (y * w + x) * 4;
            if add {
                for c in 0..3 {
                    acc[i + c] += rgb[c] as f32 * a;
                }
                acc[i + 3] = (acc[i + 3] + a).min(1.0);
            } else {
                for c in 0..3 {
                    acc[i + c] = rgb[c] as f32 * a + acc[i + c] * (1.0 - a);
                }
                acc[i + 3] = a + acc[i + 3] * (1.0 - a);
            }
        }
    }
}

/// The looks (docs/tracking-particles-spec.md, Effects): each a document to start from.
pub fn look(name: &str) -> Option<Value> {
    // The looks' starting documents (crates/particles/looks.json).
    static LOOKS_JSON: &str = include_str!("../looks.json");
    let all: Value = serde_json::from_str(LOOKS_JSON).ok()?;
    all.get(name).cloned()
}

/// The clip property a particle clip keeps its document in.
pub const PROP: &str = "editbrain.particles";

pub const LOOKS: [&str; 11] = ["rain", "snow", "sparks", "embers", "lights", "dust", "muzzle_flash", "burst", "ring", "flow", "drift"];
