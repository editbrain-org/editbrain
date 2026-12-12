//! An item's matte (docs/compositing-audio-spec.md, "Mattes: the shared pipeline"): what
//! of its picture is kept, as a stack of up to MAX_SOURCES sources combined in order into
//! one value a pixel, 0 (nothing kept) to 1 (all). Each source is a shape on the picture
//! (moving with it, after its Transform) or a track matte (another track's picture, read
//! on the canvas); each has a combine mode, an invert, a feather and an opacity. The
//! contract between playback, which reads the stack off the item, and the compositor,
//! whose layer shader does on the GPU what `MatteStack::cover` does here (the reference its
//! checks compare against).
//!
//! The stack starts with everything kept (1); each source's value `s` (its shape's
//! coverage feathered over `feather` sequence pixels, or its track's reading; 1 - s if
//! inverted) combines with what the stack has so far, `m`: intersect m·s, union
//! m + s - m·s, subtract m·(1 - s), replace s; and the source's `opacity` takes the stack
//! that much of the way to the combined value. The one rectangle or ellipse mask an item
//! had before (media::effects::Mask) is a stack of one source, intersecting.
//!
//! Shapes (step 5, masking) are rectangles and ellipses, turned by a rotation, a
//! rectangle's corners rounded, and drawn shapes: a closed bezier spline of up to
//! MAX_POINTS points, or a polygon (its points joined straight). A shape's edge fades from
//! all kept `inner` pixels inside it to nothing `outer` pixels outside (a spline's points
//! each widen or narrow that by their own feather offset); where the two come to less than
//! a pixel they are widened to one, the edge's anti-aliasing.
//!
//! A drawn shape's points are kept once, in a registry (`shapes`), the source holding its
//! id, so a source stays a small `Copy` value playback and the compositor pass around: the
//! same points give the same id. A drawn shape is flattened to an outline (each bezier
//! segment cut into straight pieces no more than OUTLINE_TOLERANCE pixels off it, at the
//! size it is drawn) and its value at a point is whether the outline winds round it
//! (non-zero) and how far it is from its nearest piece: the same sums on the GPU (the
//! compositor's shape passes) and here.
//!
//! Pictures of a matte (step 6, automatic masking): an automatic mask (`Auto`, a model's
//! matte of an object a frame) and a rendered matte (`Media`, a frozen one) are a gray
//! picture a frame over the item's picture, kept in a registry (`images`) as a recipe the
//! source holds the id of: the frames it is made from (its own and, steadied, its
//! neighbors' with their weights) and its refinement (grown or shrunk, softened, its
//! gamma), made into its picture only when first asked for. The compositor draws it into
//! the same texture its drawn shapes are drawn into, so the layer shader reads it there as
//! it reads them. With no picture at a frame (none made there yet) such a source takes no
//! part in the stack.
//!
//! Keys and paint are the sources later steps add (keying, painting); the stack has room
//! for them.

use crate::effects::{Mask, MaskShape, MatteMode};
use std::sync::Arc;

/// The most sources a stack has.
pub const MAX_SOURCES: usize = 8;

/// The most points a drawn shape has.
pub const MAX_POINTS: usize = 256;

/// How far a drawn shape's outline may stray from its curve, in pixels.
pub const OUTLINE_TOLERANCE: f32 = 0.25;

/// The most straight pieces one bezier segment is cut into.
pub const MAX_PIECES: usize = 64;

/// How a source's value meets the stack's so far.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Combine {
    /// Kept where both keep (multiplied).
    #[default]
    Intersect,
    /// Kept where either keeps.
    Union,
    /// What the stack keeps, but where the source keeps.
    Subtract,
    /// The source's value in place of the stack's.
    Replace,
}

impl Combine {
    pub const ALL: [Combine; 4] = [Combine::Intersect, Combine::Union, Combine::Subtract, Combine::Replace];

    pub fn name(self) -> &'static str {
        match self {
            Combine::Intersect => "intersect",
            Combine::Union => "union",
            Combine::Subtract => "subtract",
            Combine::Replace => "replace",
        }
    }

    pub fn parse(s: &str) -> Option<Combine> {
        Combine::ALL.into_iter().find(|c| c.name().eq_ignore_ascii_case(s))
    }

    /// The shader's code, 0 to 3.
    pub fn code(self) -> u32 {
        self as u32
    }

    /// `m` (the stack so far) met by `s` (the source's value).
    pub fn of(self, m: f32, s: f32) -> f32 {
        match self {
            Combine::Intersect => m * s,
            Combine::Union => m + s - m * s,
            Combine::Subtract => m * (1.0 - s),
            Combine::Replace => s,
        }
    }
}

/// What a source is.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum SourceKind {
    /// A rectangle on the picture, `centre` and `size` its.
    Rectangle,
    /// An ellipse on the picture.
    Ellipse,
    /// A track matte: the picture of `track` (a picture track of the item's sequence,
    /// drawn alone over transparent), read as `mode` says. One a stack.
    Track { track: u64, mode: MatteMode },
    /// A closed bezier spline, its points the source's `shape`.
    Spline,
    /// A polygon: the points of `shape` joined straight, their handles not used.
    Polygon,
    /// An automatic mask: a model's matte of an object, a gray picture a frame (`shape`
    /// its recipe in `images`, 0 where none is made).
    Auto,
    /// A rendered matte: a gray picture a frame from a file (a frozen automatic mask).
    Media,
    /// A key pulled from the item's own picture (crate::key; its settings the source's
    /// `key`): drawn by the compositor into its layer from the picture after its
    /// correction and effects.
    Key,
    /// The item's painted matte (crate::paint's matte strokes, the stack's `paint`).
    Paint,
}

impl SourceKind {
    pub fn name(&self) -> &'static str {
        match self {
            SourceKind::Rectangle => "rectangle",
            SourceKind::Ellipse => "ellipse",
            SourceKind::Track { .. } => "track",
            SourceKind::Spline => "spline",
            SourceKind::Polygon => "polygon",
            SourceKind::Auto => "auto",
            SourceKind::Media => "media",
            SourceKind::Key => "key",
            SourceKind::Paint => "paint",
        }
    }

    /// The shader's code: 1 rectangle, 2 ellipse, 3 track, 4 read from its layer of the
    /// shape texture (a drawn shape, or a picture of a matte).
    pub fn code(&self) -> u32 {
        match self {
            SourceKind::Rectangle => 1,
            SourceKind::Ellipse => 2,
            SourceKind::Track { .. } => 3,
            SourceKind::Spline | SourceKind::Polygon | SourceKind::Auto | SourceKind::Media | SourceKind::Key | SourceKind::Paint => 4,
        }
    }

    /// A shape on the picture (not a track matte, a matte picture or a key).
    pub fn is_shape(&self) -> bool {
        !matches!(self, SourceKind::Track { .. } | SourceKind::Key | SourceKind::Paint) && !self.is_image()
    }

    /// On the picture, moving with it: a shape or a matte picture (what a correction can
    /// be kept inside; a key is pulled from the corrected picture, so it can't be).
    pub fn on_picture(&self) -> bool {
        !matches!(self, SourceKind::Track { .. } | SourceKind::Key | SourceKind::Paint)
    }

    /// Made by the compositor from the picture (a key, the painted matte).
    pub fn is_pulled(&self) -> bool {
        matches!(self, SourceKind::Key | SourceKind::Paint)
    }

    /// A shape drawn by its points (spline or polygon).
    pub fn is_drawn(&self) -> bool {
        matches!(self, SourceKind::Spline | SourceKind::Polygon)
    }

    /// A picture of a matte a frame (automatic or rendered).
    pub fn is_image(&self) -> bool {
        matches!(self, SourceKind::Auto | SourceKind::Media)
    }

    /// Drawn into a layer of the shape texture first (a drawn shape, a picture, a key).
    pub fn is_layered(&self) -> bool {
        self.is_drawn() || self.is_image() || self.is_pulled()
    }
}

/// One point of a drawn shape.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct ShapePoint {
    /// Where it is from the shape's center, as shares of the picture's width and height
    /// (before the source's size and rotation).
    pub at: [f32; 2],
    /// Its handles, from `at`, in the same shares: the one the curve comes in by, the one
    /// it leaves by.
    pub h_in: [f32; 2],
    pub h_out: [f32; 2],
    /// Pixels more (or fewer) of feather at this point, inner and outer each taking half.
    pub feather: f32,
    /// Its handles kept in line (smooth) or each its own (a corner).
    pub smooth: bool,
}

/// A drawn shape's points, in order round it (closed).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Shape {
    pub points: Vec<ShapePoint>,
}

impl Shape {
    /// Its id: the same points, the same id (never 0).
    pub fn id(&self) -> u64 {
        use std::hash::{Hash, Hasher};
        let mut h = std::collections::hash_map::DefaultHasher::new();
        for p in &self.points {
            for x in [p.at[0], p.at[1], p.h_in[0], p.h_in[1], p.h_out[0], p.h_out[1], p.feather] {
                x.to_bits().hash(&mut h);
            }
            p.smooth.hash(&mut h);
        }
        h.finish().max(1)
    }
}

/// The registry of drawn shapes' points, by id.
pub mod shapes {
    use super::Shape;
    use std::collections::HashMap;
    use std::sync::{Arc, Mutex, OnceLock};

    /// How many it keeps: past this the half least lately used go (a keyframed shape puts
    /// one a frame; the shape it is keyed from is used every frame, so stays).
    pub const KEPT: usize = 4096;

    struct Registry {
        by_id: HashMap<u64, (Arc<Shape>, u64)>,
        clock: u64,
    }

    fn registry() -> &'static Mutex<Registry> {
        static R: OnceLock<Mutex<Registry>> = OnceLock::new();
        R.get_or_init(|| Mutex::new(Registry { by_id: HashMap::new(), clock: 0 }))
    }

    /// `shape` kept; its id.
    pub fn put(shape: Shape) -> u64 {
        let id = shape.id();
        let mut r = registry().lock().unwrap_or_else(|e| e.into_inner());
        r.clock += 1;
        let now = r.clock;
        match r.by_id.get_mut(&id) {
            Some(e) => e.1 = now,
            None => {
                r.by_id.insert(id, (Arc::new(shape), now));
            }
        }
        if r.by_id.len() > KEPT {
            let mut uses: Vec<u64> = r.by_id.values().map(|e| e.1).collect();
            uses.sort_unstable();
            let cut = uses[uses.len() / 2];
            r.by_id.retain(|_, e| e.1 > cut);
        }
        id
    }

    /// The shape with id `id`, if it is kept.
    pub fn get(id: u64) -> Option<Arc<Shape>> {
        let mut r = registry().lock().unwrap_or_else(|e| e.into_inner());
        r.clock += 1;
        let now = r.clock;
        r.by_id.get_mut(&id).map(|e| {
            e.1 = now;
            e.0.clone()
        })
    }
}

/// The registry of matte pictures (automatic masks, rendered mattes), by id: each a
/// recipe, made into its picture when first asked for and kept a while.
pub mod images {
    use std::collections::HashMap;
    use std::hash::{Hash, Hasher};
    use std::sync::{Arc, Mutex, OnceLock};

    /// A gray picture, 0 (nothing kept) to 255 (all), a byte a pixel, rows top down.
    #[derive(Clone, Debug, Default, PartialEq)]
    pub struct Grey {
        pub width: u32,
        pub height: u32,
        pub data: Vec<u8>,
    }

    impl Grey {
        /// Its value at `uv` (shares of its width and height, 0 to 1 across it), read
        /// between its pixels' centers (bilinear, its edges held), 0 to 1.
        pub fn at(&self, uv: [f32; 2]) -> f32 {
            let (w, h) = (self.width as i64, self.height as i64);
            if w == 0 || h == 0 || self.data.len() < (w * h) as usize {
                return 0.0;
            }
            let x = uv[0] * w as f32 - 0.5;
            let y = uv[1] * h as f32 - 0.5;
            let (x0, y0) = (x.floor(), y.floor());
            let (fx, fy) = (x - x0, y - y0);
            let px = |xi: i64, yi: i64| self.data[(yi.clamp(0, h - 1) * w + xi.clamp(0, w - 1)) as usize] as f32 / 255.0;
            let (xi, yi) = (x0 as i64, y0 as i64);
            let top = px(xi, yi) * (1.0 - fx) + px(xi + 1, yi) * fx;
            let bottom = px(xi, yi + 1) * (1.0 - fx) + px(xi + 1, yi + 1) * fx;
            top * (1.0 - fy) + bottom * fy
        }
    }

    /// How a frame's picture is read (from its file).
    pub type Load = Arc<dyn Fn() -> Option<Grey> + Send + Sync>;

    /// One frame a picture is made from: `key` names what `load` reads (the same key, the
    /// same picture), `weight` its share.
    #[derive(Clone)]
    pub struct Frame {
        pub key: u64,
        pub load: Load,
        pub weight: f32,
    }

    /// A matte picture's recipe: its frames, blended by weight (one, or a frame and its
    /// neighbors, steadied), then grown (or, below 0, shrunk) by `grow` pixels, softened
    /// by `soften` pixels (a gaussian's sigma) and given `gamma` (above 1, its grays
    /// lifted), each in the picture's own pixels.
    #[derive(Clone)]
    pub struct Recipe {
        pub frames: Vec<Frame>,
        pub grow: f32,
        pub soften: f32,
        pub gamma: f32,
    }

    impl Recipe {
        /// Its id: the same frames and refinement, the same id (never 0).
        pub fn id(&self) -> u64 {
            let mut h = std::collections::hash_map::DefaultHasher::new();
            for f in &self.frames {
                f.key.hash(&mut h);
                f.weight.to_bits().hash(&mut h);
            }
            for x in [self.grow, self.soften, self.gamma] {
                x.to_bits().hash(&mut h);
            }
            h.finish().max(1)
        }
    }

    /// Recipes kept; pictures read from files kept; pictures made kept.
    pub const RECIPES: usize = 4096;
    pub const READ: usize = 48;
    pub const MADE: usize = 48;

    struct Registry {
        recipes: HashMap<u64, (Recipe, u64)>,
        read: HashMap<u64, (Arc<Grey>, u64)>,
        made: HashMap<u64, (Arc<Grey>, u64)>,
        /// Pictures being made by `ahead`'s threads: `get` waits for one rather than make
        /// it twice.
        making: std::collections::HashSet<u64>,
        clock: u64,
    }

    /// Told when a picture `ahead` was making is made.
    static MADE_ONE: std::sync::Condvar = std::sync::Condvar::new();

    /// Threads making pictures ahead of their frames.
    pub const AHEAD_THREADS: usize = 4;

    /// A picture's making time (its frames read, blended and refined), microseconds a
    /// megapixel, as measured here (a running average; f64 bits, 0 until one is made).
    /// Before any: about 11,000, a refined one's on an 80-thread machine (90 ms at UHD).
    static MAKE_US_MPX: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    const MAKE_US_MPX_FIRST: f64 = 11_000.0;

    /// About how long a picture of `pixels` takes to make, microseconds.
    pub fn make_cost_us(pixels: f64) -> f64 {
        let m = f64::from_bits(MAKE_US_MPX.load(std::sync::atomic::Ordering::Relaxed));
        (if m > 0.0 { m } else { MAKE_US_MPX_FIRST }) * pixels / 1e6
    }



    /// Pictures `ids` made in the background, those not made or being made already, so a
    /// frame's is ready when it is due: playback asks for the next frames' as it shows
    /// one. A refined picture (grown, softened, steadied) takes tens of milliseconds at
    /// UHD, too long to make while the frame waits.
    pub fn ahead(ids: &[u64]) {
        static WORK: OnceLock<Mutex<std::sync::mpsc::Sender<u64>>> = OnceLock::new();
        let tx = WORK.get_or_init(|| {
            let (tx, rx) = std::sync::mpsc::channel::<u64>();
            let rx = Arc::new(Mutex::new(rx));
            for i in 0..AHEAD_THREADS {
                let rx = rx.clone();
                let _ = std::thread::Builder::new().name(format!("matte-ahead-{i}")).spawn(move || {
                    loop {
                        let Ok(id) = rx.lock().unwrap_or_else(|e| e.into_inner()).recv() else { return };
                        make(id);
                        lock().making.remove(&id);
                        MADE_ONE.notify_all();
                    }
                });
            }
            Mutex::new(tx)
        });
        let todo: Vec<u64> = {
            let mut r = lock();
            let mut todo = Vec::new();
            for &id in ids {
                if id != 0 && !r.made.contains_key(&id) && r.recipes.contains_key(&id) && r.making.insert(id) {
                    todo.push(id);
                }
            }
            todo
        };
        if todo.is_empty() {
            return;
        }
        let tx = tx.lock().unwrap_or_else(|e| e.into_inner());
        for id in todo {
            if tx.send(id).is_err() {
                lock().making.remove(&id);
            }
        }
    }

    fn registry() -> &'static Mutex<Registry> {
        static R: OnceLock<Mutex<Registry>> = OnceLock::new();
        R.get_or_init(|| Mutex::new(Registry { recipes: HashMap::new(), read: HashMap::new(), made: HashMap::new(), making: Default::default(), clock: 0 }))
    }

    fn lock() -> std::sync::MutexGuard<'static, Registry> {
        registry().lock().unwrap_or_else(|e| e.into_inner())
    }

    /// The half least lately used of `m` let go of, past `most`.
    fn trim<T>(m: &mut HashMap<u64, (T, u64)>, most: usize) {
        if m.len() > most {
            let mut uses: Vec<u64> = m.values().map(|e| e.1).collect();
            uses.sort_unstable();
            let cut = uses[uses.len() / 2];
            m.retain(|_, e| e.1 > cut);
        }
    }

    /// `recipe` kept; its id.
    pub fn put(recipe: Recipe) -> u64 {
        let id = recipe.id();
        let mut r = lock();
        r.clock += 1;
        let now = r.clock;
        match r.recipes.get_mut(&id) {
            Some(e) => e.1 = now,
            None => {
                r.recipes.insert(id, (recipe, now));
            }
        }
        trim(&mut r.recipes, RECIPES);
        id
    }

    /// Whether a recipe with id `id` is kept.
    pub fn has(id: u64) -> bool {
        lock().recipes.contains_key(&id)
    }

    /// The picture of recipe `id` (made now if it isn't kept), None if the recipe isn't
    /// kept or none of its frames could be read.
    pub fn get(id: u64) -> Option<Arc<Grey>> {
        {
            // One `ahead` is making: waited for, not made twice.
            let mut r = lock();
            while r.making.contains(&id) {
                r = MADE_ONE.wait(r).unwrap_or_else(|e| e.into_inner());
            }
        }
        make(id)
    }

    /// The picture of recipe `id`, kept or made now.
    fn make(id: u64) -> Option<Arc<Grey>> {
        let recipe = {
            let mut r = lock();
            r.clock += 1;
            let now = r.clock;
            if let Some(e) = r.made.get_mut(&id) {
                e.1 = now;
                return Some(e.0.clone());
            }
            let e = r.recipes.get_mut(&id)?;
            e.1 = now;
            e.0.clone()
        };
        let t = std::time::Instant::now();
        let mut frames = Vec::with_capacity(recipe.frames.len());
        for f in &recipe.frames {
            let kept = {
                let mut r = lock();
                r.clock += 1;
                let now = r.clock;
                r.read.get_mut(&f.key).map(|e| {
                    e.1 = now;
                    e.0.clone()
                })
            };
            let pic = match kept {
                Some(p) => p,
                None => {
                    let Some(p) = (f.load)() else { continue };
                    let p = Arc::new(p);
                    let mut r = lock();
                    r.clock += 1;
                    let now = r.clock;
                    r.read.insert(f.key, (p.clone(), now));
                    trim(&mut r.read, READ);
                    p
                }
            };
            frames.push((pic, f.weight));
        }
        if frames.is_empty() {
            return None;
        }
        let made = Arc::new(refine(&frames, recipe.grow, recipe.soften, recipe.gamma));
        if made.width > 0 {
            let mpx = made.width as f64 * made.height as f64 / 1e6;
            let us = t.elapsed().as_secs_f64() * 1e6 / mpx;
            let was = f64::from_bits(MAKE_US_MPX.load(std::sync::atomic::Ordering::Relaxed));
            let now = if was > 0.0 { was + (us - was) * 0.1 } else { us };
            MAKE_US_MPX.store(now.to_bits(), std::sync::atomic::Ordering::Relaxed);
        }
        let mut r = lock();
        r.clock += 1;
        let now = r.clock;
        r.made.insert(id, (made.clone(), now));
        trim(&mut r.made, MADE);
        Some(made)
    }

    /// `frames` blended by their weights (those the first's size), grown by `grow`
    /// pixels (a square's reach; fractions blended), softened by `soften` (three box
    /// blurs, near a gaussian of that sigma) and given `gamma`.
    pub fn refine(frames: &[(Arc<Grey>, f32)], grow: f32, soften: f32, gamma: f32) -> Grey {
        let first = &frames[0].0;
        let (w, h) = (first.width as usize, first.height as usize);
        let n = w * h;
        if frames.len() == 1 && grow == 0.0 && soften <= 0.0 && (gamma - 1.0).abs() < 1e-6 {
            return (**first).clone();
        }
        let mut v = take(n);
        v.fill(0.0);
        let mut total = 0.0;
        for (p, wt) in frames {
            if p.width as usize != w || p.height as usize != h || p.data.len() < n || *wt <= 0.0 {
                continue;
            }
            total += wt;
            for (o, b) in v.iter_mut().zip(&p.data) {
                *o += *b as f32 * wt;
            }
        }
        let k = if total > 0.0 { 1.0 / (255.0 * total) } else { 0.0 };
        v.iter_mut().for_each(|x| *x *= k);
        let v = refine_values(v, w, h, grow, soften, gamma);
        let data = v.iter().map(|x| (x.clamp(0.0, 1.0) * 255.0).round() as u8).collect();
        give(v);
        Grey { width: w as u32, height: h as u32, data }
    }

    /// A matte's values (`w` by `h`, 0 to 1) grown by `grow` pixels (shrunk below 0: the
    /// most, or least, of the square that far round; a fraction blends the two whole
    /// reaches either side), softened by `soften` (three box blurs of the reach a gaussian
    /// of that sigma has) and given `gamma` (v^(1/gamma)), each in order. The compositor's
    /// key passes do the same sums.
    pub fn refine_values(mut v: Vec<f32>, w: usize, h: usize, grow: f32, soften: f32, gamma: f32) -> Vec<f32> {
        let curve = (gamma - 1.0).abs() > 1e-6;
        let g = if gamma > 0.0 { 1.0 / gamma } else { 1.0 };
        if (grow == 0.0 && soften <= 0.0) || w == 0 || h == 0 {
            if curve {
                v.iter_mut().for_each(|x| *x = x.clamp(0.0, 1.0).powf(g));
            }
            return v;
        }
        // Every step is a sum along rows and down columns, so they are grouped: the grow
        // across; turned; the grow down, then the soften's three boxes down; turned back;
        // the three boxes across and the gamma. A box down and a box across commute, and
        // both come after the whole grow. Two turns in all, each row through all its steps
        // while in cache, rows shared among threads: a grown, softened UHD matte took 230
        // ms a frame on one thread reading columns at a stride, too slow to play.
        let b = if soften > 0.0 { soften_reach(soften) } else { 0 };
        let r = grow.abs();
        let (lo, hi) = (r.floor() as usize, r.ceil() as usize);
        let t = r - lo as f32;
        let most = grow > 0.0;
        let boxes = |row: &mut [f32], tmp: &mut [f32]| {
            if b > 0 {
                for _ in 0..3 {
                    box_line(row, tmp, b);
                    row.copy_from_slice(tmp);
                }
            }
        };
        let across_only = grow == 0.0;
        // Across: the grow's two reaches (one when whole), or, with no grow, the boxes.
        let n = v.len();
        let mut a = take(n);
        let mut a2 = if !across_only && hi != lo { take(n) } else { Vec::new() };
        if across_only {
            rows(&v, &mut a, w, &|src, out| {
                out.copy_from_slice(src);
                let mut tmp = vec![0.0f32; src.len()];
                boxes(out, &mut tmp);
            });
        } else {
            rows(&v, &mut a, w, &|src, out| extreme_line(src, out, lo, most));
            if hi != lo {
                rows(&v, &mut a2, w, &|src, out| extreme_line(src, out, hi, most));
            }
        }
        give(v);
        // Down: the grow's reaches blended, then the boxes.
        let mut ta = take(n);
        transpose_into(&a, w, h, &mut ta);
        let mut ta2 = Vec::new();
        if !a2.is_empty() {
            ta2 = take(n);
            transpose_into(&a2, w, h, &mut ta2);
        }
        give(a);
        give(a2);
        let mut d = take(n);
        let band = h; // a turned row is a column: h long
        rows_with(&ta, &ta2, &mut d, band, &|col, col2, out| {
            let mut tmp = vec![0.0f32; col.len()];
            if across_only {
                out.copy_from_slice(col);
            } else {
                extreme_line(col, out, lo, most);
                if !col2.is_empty() {
                    extreme_line(col2, &mut tmp, hi, most);
                    for (o, y) in out.iter_mut().zip(&tmp) {
                        *o += (y - *o) * t;
                    }
                }
            }
            boxes(out, &mut tmp);
        });
        give(ta);
        give(ta2);
        let mut out = take(n);
        if !across_only || curve {
            let mut src = take(n);
            transpose_into(&d, h, w, &mut src);
            give(d);
            // Across again: the boxes (a grow's come after it), then the gamma.
            rows(&src, &mut out, w, &|src, o| {
                o.copy_from_slice(src);
                if !across_only {
                    let mut tmp = vec![0.0f32; src.len()];
                    boxes(o, &mut tmp);
                }
                if curve {
                    o.iter_mut().for_each(|x| *x = x.clamp(0.0, 1.0).powf(g));
                }
            });
            give(src);
        } else {
            transpose_into(&d, h, w, &mut out);
            give(d);
        }
        out
    }

    /// Working pictures kept from one matte to the next: a fresh one is faulted in page
    /// by page, and threads doing that at once wait on each other in the kernel.
    static SPARE: Mutex<Vec<Vec<f32>>> = Mutex::new(Vec::new());

    /// A working picture of `n` values (what they hold is not cleared: each is written).
    fn take(n: usize) -> Vec<f32> {
        let mut s = SPARE.lock().unwrap_or_else(|e| e.into_inner());
        let mut v = s.iter().position(|v| v.capacity() >= n).map(|i| s.swap_remove(i)).unwrap_or_default();
        drop(s);
        v.resize(n, 0.0);
        v.truncate(n);
        v
    }

    /// A working picture given back, for the next (a few kept).
    fn give(v: Vec<f32>) {
        if v.capacity() == 0 {
            return;
        }
        let mut s = SPARE.lock().unwrap_or_else(|e| e.into_inner());
        if s.len() < 6 {
            s.push(v);
        }
    }

    /// The reach of each of the three box blurs that soften by `sigma` pixels: boxes of
    /// width b have a variance of 3 (b² - 1) / 12 = sigma².
    pub fn soften_reach(sigma: f32) -> usize {
        let b = (4.0 * sigma * sigma + 1.0).sqrt();
        ((b - 1.0) / 2.0).round().max(1.0) as usize
    }

    /// Each value of a line the most (or least) of those `r` either side, within it. van
    /// Herk / Gil-Werman: blocks of 2r + 1, a running extreme from each end, on the line
    /// padded r either side with values that never win, so every window is whole (cut
    /// short at an edge, a window reaches the rest of its block, and a grow spreads up to 2r
    /// near the left and top edges).
    fn extreme_line(src: &[f32], out: &mut [f32], r: usize, most: bool) {
        if r == 0 {
            out.copy_from_slice(src);
            return;
        }
        let pick = |a: f32, b: f32| if most { a.max(b) } else { a.min(b) };
        let none = if most { f32::MIN } else { f32::MAX };
        let n = src.len();
        let k = 2 * r + 1;
        let m = n + 2 * r;
        let p = |i: usize| if i < r || i >= r + n { none } else { src[i - r] };
        let mut g = vec![0.0f32; m];
        let mut hh = vec![0.0f32; m];
        for s in (0..m).step_by(k) {
            let e = (s + k).min(m);
            g[s] = p(s);
            for i in s + 1..e {
                g[i] = pick(g[i - 1], p(i));
            }
            hh[e - 1] = p(e - 1);
            for i in (s..e - 1).rev() {
                hh[i] = pick(hh[i + 1], p(i));
            }
        }
        // Value i's window is padded [i, i + 2r].
        for (i, o) in out.iter_mut().enumerate() {
            *o = pick(hh[i], g[i + 2 * r]);
        }
    }

    /// A box of reach `r` along a line, its ends held.
    fn box_line(src: &[f32], out: &mut [f32], r: usize) {
        let n = src.len() as i64;
        let at = |i: i64| src[i.clamp(0, n - 1) as usize];
        let ri = r as i64;
        let mut sum: f32 = (-ri..=ri).map(at).sum();
        let k = 1.0 / (2 * r + 1) as f32;
        for i in 0..n {
            out[i as usize] = sum * k;
            sum += at(i + ri + 1) - at(i - ri);
        }
    }

    /// Threads for a matte's passes: enough to share a picture, never the whole machine.
    fn threads() -> usize {
        std::thread::available_parallelism().map_or(4, |n| n.get()).clamp(1, 16)
    }

    /// `line` along each row (`w` long) of `src` into `out`, rows in bands over threads.
    fn rows(src: &[f32], out: &mut [f32], w: usize, line: &(dyn Fn(&[f32], &mut [f32]) + Sync)) {
        rows_with(src, &[], out, w, &|a, _, o| line(a, o));
    }

    /// As `rows`, with a second picture's row beside each (empty if `src2` is).
    fn rows_with(src: &[f32], src2: &[f32], out: &mut [f32], w: usize, line: &(dyn Fn(&[f32], &[f32], &mut [f32]) + Sync)) {
        let h = src.len() / w.max(1);
        if w == 0 || h == 0 {
            return;
        }
        let band = h.div_ceil(threads()).max(16);
        std::thread::scope(|sc| {
            for (i, o) in out.chunks_mut(band * w).enumerate() {
                let at = i * band * w;
                let s = &src[at..at + o.len()];
                let s2 = if src2.is_empty() { &[][..] } else { &src2[at..at + o.len()] };
                sc.spawn(move || {
                    for (k, or) in o.chunks_mut(w).enumerate() {
                        let a = &s[k * w..(k + 1) * w];
                        let b = if s2.is_empty() { &[][..] } else { &s2[k * w..(k + 1) * w] };
                        line(a, b, or);
                    }
                });
            }
        });
    }

    /// `v` (`w` by `h`, rows of `w`) turned into `out`: `h` by `w`. In tiles, bands of the
    /// result over threads.
    fn transpose_into(v: &[f32], w: usize, h: usize, out: &mut [f32]) {
        const T: usize = 32;
        if w == 0 || h == 0 {
            return;
        }
        // The result has w rows of h; each thread fills a band of its rows (source columns).
        let band = w.div_ceil(threads()).max(T);
        std::thread::scope(|sc| {
            for (i, o) in out.chunks_mut(band * h).enumerate() {
                sc.spawn(move || {
                    let x0 = i * band;
                    let xs = o.len() / h;
                    for ty in (0..h).step_by(T) {
                        for tx in (0..xs).step_by(T) {
                            for x in tx..(tx + T).min(xs) {
                                for y in ty..(ty + T).min(h) {
                                    o[x * h + y] = v[y * w + x0 + x];
                                }
                            }
                        }
                    }
                });
            }
        });
    }
}

/// A drawn shape flattened: its outline's corners in pixels, round it in order (closed),
/// and each corner's inner and outer feather.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Outline {
    pub points: Vec<[f32; 2]>,
    pub feathers: Vec<[f32; 2]>,
}

impl Outline {
    /// Its value at pixel point `p`: all kept well inside it, nothing well outside, its
    /// edge fading over each piece's feathers (as the compositor's shape passes draw it).
    pub fn value(&self, p: [f32; 2]) -> f32 {
        let n = self.points.len();
        if n < 3 {
            return 0.0;
        }
        let mut winding = 0i32;
        let mut out_cov = 0.0f32; // the most an outside piece covers
        let mut in_gap = 0.0f32; // the most an inside piece takes away
        for k in 0..n {
            let a = self.points[k];
            let b = self.points[(k + 1) % n];
            // Non-zero winding, by crossings of the ray to the right.
            if a[1] <= p[1] {
                if b[1] > p[1] && cross(a, b, p) > 0.0 {
                    winding += 1;
                }
            } else if b[1] <= p[1] && cross(a, b, p) < 0.0 {
                winding -= 1;
            }
            let (d, t) = segment_distance(a, b, p);
            let fa = self.feathers[k];
            let fb = self.feathers[(k + 1) % n];
            let i = fa[0] + (fb[0] - fa[0]) * t;
            let o = fa[1] + (fb[1] - fa[1]) * t;
            out_cov = out_cov.max(((o - d) / (i + o)).clamp(0.0, 1.0));
            in_gap = in_gap.max(1.0 - ((o + d) / (i + o)).clamp(0.0, 1.0));
        }
        if winding != 0 { 1.0 - in_gap } else { out_cov }
    }
}

fn cross(a: [f32; 2], b: [f32; 2], p: [f32; 2]) -> f32 {
    (b[0] - a[0]) * (p[1] - a[1]) - (p[0] - a[0]) * (b[1] - a[1])
}

/// The distance from `p` to segment a-b, and how far along it the nearest point is.
pub fn segment_distance(a: [f32; 2], b: [f32; 2], p: [f32; 2]) -> (f32, f32) {
    let ab = [b[0] - a[0], b[1] - a[1]];
    let ap = [p[0] - a[0], p[1] - a[1]];
    let len2 = ab[0] * ab[0] + ab[1] * ab[1];
    let t = if len2 > 0.0 { ((ap[0] * ab[0] + ap[1] * ab[1]) / len2).clamp(0.0, 1.0) } else { 0.0 };
    let q = [ap[0] - ab[0] * t, ap[1] - ab[1] * t];
    ((q[0] * q[0] + q[1] * q[1]).sqrt(), t)
}

/// Inner and outer feather widened to a pixel between them when they come to less.
pub fn widened(inner: f32, outer: f32) -> [f32; 2] {
    let (i, o) = (inner.max(0.0), outer.max(0.0));
    let short = (1.0 - (i + o)).max(0.0) / 2.0;
    [i + short, o + short]
}

/// One source of a stack.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct MatteSource {
    /// Its id in the stack (its keyframes are "matte.<id>.<field>"): 1 and up.
    pub id: u32,
    pub kind: SourceKind,
    /// A shape's center, as shares of the picture's width and height (0.5, 0.5 the middle).
    pub centre: [f32; 2],
    /// A rectangle's or ellipse's width and height, as shares of the picture's; a drawn
    /// shape's scale across and down (1, 1 its points as they are).
    pub size: [f32; 2],
    /// A shape turned clockwise about its center, in degrees.
    pub rotation: f32,
    /// A rectangle's corners rounded, their radius in sequence pixels.
    pub roundness: f32,
    pub combine: Combine,
    pub invert: bool,
    /// How far a shape's edge fades inside it and outside it, in sequence pixels (a
    /// track's: 0, its picture's own).
    pub inner: f32,
    pub outer: f32,
    /// How much of the way it takes the stack, 0 to 1.
    pub opacity: f32,
    /// A drawn shape's points (`shapes`), 0 for none.
    pub shape: u64,
    /// A shape following a tracker's track (an annotation's id on the item's clip: a point
    /// moves it, a plane corner-pins it), 0 for none; and the file frame where it sits as
    /// drawn (below 0: the track's first). Worked out by the engine before playing.
    pub follows: u64,
    pub follow_frame: f32,
    /// A key's settings (crate::key).
    pub key: crate::key::Key,
}

impl Default for MatteSource {
    fn default() -> MatteSource {
        MatteSource {
            id: 1,
            kind: SourceKind::Ellipse,
            centre: [0.5, 0.5],
            size: [0.5, 0.5],
            rotation: 0.0,
            roundness: 0.0,
            combine: Combine::Intersect,
            invert: false,
            inner: 10.0,
            outer: 10.0,
            opacity: 1.0,
            shape: 0,
            follows: 0,
            follow_frame: -1.0,
            key: crate::key::Key::default(),
        }
    }
}

impl MatteSource {
    /// Its feather as a whole (inner and outer).
    pub fn feather(&self) -> f32 {
        self.inner + self.outer
    }

    /// Its feather set to `f` in all, half inside and half outside.
    pub fn with_feather(self, f: f32) -> MatteSource {
        MatteSource { inner: f / 2.0, outer: f / 2.0, ..self }
    }

    /// A point `v` in its shape's shares (from its center, before its size and rotation)
    /// on the picture placed at `origin`, `size` pixels: in pixels.
    pub fn place(&self, v: [f32; 2], origin: [f32; 2], size: [f32; 2]) -> [f32; 2] {
        let w = [v[0] * self.size[0] * size[0], v[1] * self.size[1] * size[1]];
        let (sn, cs) = self.rotation.to_radians().sin_cos();
        [origin[0] + self.centre[0] * size[0] + cs * w[0] - sn * w[1], origin[1] + self.centre[1] * size[1] + sn * w[0] + cs * w[1]]
    }

    /// A drawn shape's outline on the picture placed at `origin`, `size` pixels (None for
    /// another kind, or a shape not kept).
    pub fn outline(&self, origin: [f32; 2], size: [f32; 2]) -> Option<Outline> {
        if !self.kind.is_drawn() {
            return None;
        }
        let shape = shapes::get(self.shape)?;
        Some(outline_of(self, &shape, origin, size))
    }

    /// Its value at a point `p` pixels from the placed picture's top left (the picture
    /// `size` pixels), `track` what its track matte reads there (for a track source).
    pub fn value(&self, p: [f32; 2], size: [f32; 2], track: f32) -> f32 {
        let outline = self.outline([0.0, 0.0], size);
        self.value_with(p, size, track, outline.as_ref())
    }

    /// As `value`, a drawn shape's outline given (made once for many points).
    pub fn value_with(&self, p: [f32; 2], size: [f32; 2], track: f32, outline: Option<&Outline>) -> f32 {
        let v = match self.kind {
            SourceKind::Track { .. } => track.clamp(0.0, 1.0),
            SourceKind::Spline | SourceKind::Polygon => outline.map_or(0.0, |o| o.value(p)),
            SourceKind::Auto | SourceKind::Media => images::get(self.shape).map_or(1.0, |g| g.at([p[0] / size[0], p[1] / size[1]])),
            // A key and the painted matte need theirs (MatteStack::prepared_keyed).
            SourceKind::Key | SourceKind::Paint => 1.0,
            _ => {
                let c = [self.centre[0] * size[0], self.centre[1] * size[1]];
                let h = [(self.size[0] * size[0] / 2.0).max(1e-3), (self.size[1] * size[1] / 2.0).max(1e-3)];
                let d0 = [p[0] - c[0], p[1] - c[1]];
                // Turned back by its rotation: its own axes.
                let (sn, cs) = self.rotation.to_radians().sin_cos();
                let d = [cs * d0[0] + sn * d0[1], -sn * d0[0] + cs * d0[1]];
                let dist = if self.kind == SourceKind::Rectangle {
                    let r = self.roundness.clamp(0.0, h[0].min(h[1]));
                    let q = [d[0].abs() - h[0] + r, d[1].abs() - h[1] + r];
                    (q[0].max(0.0).powi(2) + q[1].max(0.0).powi(2)).sqrt() + q[0].max(q[1]).min(0.0) - r
                } else {
                    // The distance along the ray from the center, scaled to pixels: exact on
                    // the axes, near enough round it for a feathered edge.
                    let k = ((d[0] / h[0]).powi(2) + (d[1] / h[1]).powi(2)).sqrt();
                    if k <= 0.0 { -h[0].min(h[1]) } else { (k - 1.0) * (d[0].powi(2) + d[1].powi(2)).sqrt() / k }
                };
                let [i, o] = widened(self.inner, self.outer);
                ((o - dist) / (i + o)).clamp(0.0, 1.0)
            }
        };
        if self.invert { 1.0 - v } else { v }
    }
}

/// Source `s`'s drawn shape `shape` flattened on the picture placed at `origin`, `size`
/// pixels.
pub fn outline_of(s: &MatteSource, shape: &Shape, origin: [f32; 2], size: [f32; 2]) -> Outline {
    let pts = &shape.points;
    let n = pts.len().min(MAX_POINTS);
    let mut out = Outline::default();
    if n == 0 {
        return out;
    }
    let polygon = s.kind == SourceKind::Polygon;
    let feathers = |f: f32| widened(s.inner + f / 2.0, s.outer + f / 2.0);
    for k in 0..n {
        let a = pts[k];
        let b = pts[(k + 1) % n];
        let p0 = s.place(a.at, origin, size);
        let p3 = s.place(b.at, origin, size);
        let (p1, p2) = if polygon {
            (p0, p3)
        } else {
            (s.place([a.at[0] + a.h_out[0], a.at[1] + a.h_out[1]], origin, size), s.place([b.at[0] + b.h_in[0], b.at[1] + b.h_in[1]], origin, size))
        };
        // Cut so no piece strays more than the tolerance: a cubic's bend is at most
        // 6 max|p0 - 2p1 + p2|, |p1 - 2p2 + p3|, and n even steps stray at most bend / 8n².
        let bend = |a: [f32; 2], b: [f32; 2], c: [f32; 2]| ((a[0] - 2.0 * b[0] + c[0]).powi(2) + (a[1] - 2.0 * b[1] + c[1]).powi(2)).sqrt();
        let m = 6.0 * bend(p0, p1, p2).max(bend(p1, p2, p3));
        let pieces = ((m / (8.0 * OUTLINE_TOLERANCE)).sqrt().ceil() as usize).clamp(1, MAX_PIECES);
        for j in 0..pieces {
            let t = j as f32 / pieces as f32;
            let u = 1.0 - t;
            let w = [u * u * u, 3.0 * u * u * t, 3.0 * u * t * t, t * t * t];
            out.points.push([w[0] * p0[0] + w[1] * p1[0] + w[2] * p2[0] + w[3] * p3[0], w[0] * p0[1] + w[1] * p1[1] + w[2] * p2[1] + w[3] * p3[1]]);
            out.feathers.push(feathers(a.feather + (b.feather - a.feather) * t));
        }
    }
    out
}

/// An item's matte sources, in order.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct MatteStack {
    list: [Option<MatteSource>; MAX_SOURCES],
    n: u8,
    /// The strokes painted on the item at this frame (crate::paint::sets; 0 none): its
    /// color strokes change the picture, its matte strokes are the Paint source's.
    pub paint: u64,
}

impl MatteStack {
    /// A stack of `sources` (at most MAX_SOURCES: the rest left out).
    pub fn from_slice(sources: &[MatteSource]) -> MatteStack {
        let mut s = MatteStack::default();
        for (i, x) in sources.iter().take(MAX_SOURCES).enumerate() {
            s.list[i] = Some(*x);
        }
        s.n = sources.len().min(MAX_SOURCES) as u8;
        s
    }

    /// The one mask an item had before, as a stack (none: empty).
    pub fn from_mask(m: &Mask) -> MatteStack {
        let kind = match m.shape {
            MaskShape::None => return MatteStack::default(),
            MaskShape::Rectangle => SourceKind::Rectangle,
            MaskShape::Ellipse => SourceKind::Ellipse,
        };
        MatteStack::from_slice(&[MatteSource { id: 1, kind, centre: m.centre, size: m.size, invert: m.invert, ..MatteSource::default() }.with_feather(m.feather)])
    }

    pub fn sources(&self) -> impl Iterator<Item = &MatteSource> {
        self.list[..self.n as usize].iter().flatten()
    }

    pub fn len(&self) -> usize {
        self.n as usize
    }

    pub fn is_empty(&self) -> bool {
        self.n == 0
    }

    /// Its track source's track and mode, if it has one.
    pub fn track(&self) -> Option<(u64, MatteMode)> {
        self.sources().find_map(|s| match s.kind {
            SourceKind::Track { track, mode } => Some((track, mode)),
            _ => None,
        })
    }

    /// Whether it has a drawn shape or a matte picture (which the compositor draws into
    /// a texture first).
    pub fn has_layers(&self) -> bool {
        self.sources().any(|s| s.kind.is_layered())
    }

    /// The source with id `id`, to change.
    pub fn get_mut(&mut self, id: u32) -> Option<&mut MatteSource> {
        self.list[..self.n as usize].iter_mut().flatten().find(|s| s.id == id)
    }

    /// The source with id `id`.
    pub fn get(&self, id: u32) -> Option<&MatteSource> {
        self.sources().find(|s| s.id == id)
    }

    /// How much of the picture it keeps at a point `p` pixels from the placed picture's
    /// top left, the picture `size` pixels; `track` what its track matte reads at that
    /// pixel (1 where it has none).
    pub fn cover(&self, p: [f32; 2], size: [f32; 2], track: f32) -> f32 {
        self.prepared(size).cover(p, track)
    }

    /// Ready to give its cover at many points of a picture `size` pixels (its drawn shapes
    /// flattened once).
    pub fn prepared(&self, size: [f32; 2]) -> Prepared {
        self.prepared_keyed(size, &[])
    }

    /// As `prepared`, with its keys' mattes as pulled (crate::key::Key::pull), by source
    /// id; a key without one takes no part.
    pub fn prepared_keyed(&self, size: [f32; 2], pulled: &[(u32, Arc<Pulled>)]) -> Prepared {
        Prepared {
            stack: *self,
            size,
            outlines: self.sources().map(|s| s.outline([0.0, 0.0], size).map(Arc::new)).collect(),
            images: self.sources().map(|s| if s.kind.is_image() { images::get(s.shape) } else { None }).collect(),
            keys: self.sources().map(|s| if s.kind.is_pulled() { pulled.iter().find(|p| p.0 == s.id).map(|p| p.1.clone()) } else { None }).collect(),
        }
    }
}

/// A key's matte as pulled: `w` by `h` values, 0 to 1, over the item's picture.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Pulled {
    pub w: usize,
    pub h: usize,
    pub v: Vec<f32>,
}

impl Pulled {
    /// Its value at `uv` (shares of it), read between its pixels' centers, edges held.
    pub fn at(&self, uv: [f32; 2]) -> f32 {
        let (w, h) = (self.w as i64, self.h as i64);
        if w == 0 || h == 0 || self.v.len() < (w * h) as usize {
            return 0.0;
        }
        let x = uv[0] * w as f32 - 0.5;
        let y = uv[1] * h as f32 - 0.5;
        let (x0, y0) = (x.floor(), y.floor());
        let (fx, fy) = (x - x0, y - y0);
        let px = |xi: i64, yi: i64| self.v[(yi.clamp(0, h - 1) * w + xi.clamp(0, w - 1)) as usize];
        let (xi, yi) = (x0 as i64, y0 as i64);
        let top = px(xi, yi) * (1.0 - fx) + px(xi + 1, yi) * fx;
        let bottom = px(xi, yi + 1) * (1.0 - fx) + px(xi + 1, yi + 1) * fx;
        top * (1.0 - fy) + bottom * fy
    }
}

/// A stack with its drawn shapes flattened and its matte pictures made, for a picture of
/// one size.
pub struct Prepared {
    stack: MatteStack,
    size: [f32; 2],
    outlines: Vec<Option<Arc<Outline>>>,
    images: Vec<Option<Arc<images::Grey>>>,
    keys: Vec<Option<Arc<Pulled>>>,
}

impl Prepared {
    /// MatteStack::cover at `p`.
    pub fn cover(&self, p: [f32; 2], track: f32) -> f32 {
        let mut m = 1.0f32;
        for (((s, o), g), k) in self.stack.sources().zip(&self.outlines).zip(&self.images).zip(&self.keys) {
            if s.kind.is_pulled() {
                let Some(k) = k else { continue };
                let v = k.at([p[0] / self.size[0], p[1] / self.size[1]]);
                let v = if s.invert { 1.0 - v } else { v };
                let to = s.combine.of(m, v);
                m += (to - m) * s.opacity.clamp(0.0, 1.0);
                continue;
            }
            if s.kind.is_image() {
                // No picture made there: it takes no part.
                let Some(g) = g else { continue };
                let v = g.at([p[0] / self.size[0], p[1] / self.size[1]]);
                let v = if s.invert { 1.0 - v } else { v };
                let to = s.combine.of(m, v);
                m += (to - m) * s.opacity.clamp(0.0, 1.0);
                continue;
            }
            let v = s.value_with(p, self.size, track, o.as_deref());
            let to = s.combine.of(m, v);
            m += (to - m) * s.opacity.clamp(0.0, 1.0);
        }
        m.clamp(0.0, 1.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Grow, shrink and soften against the plain sums (each pixel's square, each box
    /// read in place), at odd sizes so bands and tiles end part way.
    #[test]
    fn refinement_matches_plain_sums() {
        let (w, h) = (97usize, 61usize);
        let mut seed = 7u64;
        let v: Vec<f32> = (0..w * h)
            .map(|_| {
                seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
                (seed >> 40) as f32 / (1u64 << 24) as f32
            })
            .collect();
        let at = |v: &[f32], x: i64, y: i64| v[(y.clamp(0, h as i64 - 1) as usize) * w + x.clamp(0, w as i64 - 1) as usize];
        // The most (or least) of the square r round, inside the picture.
        let square = |v: &[f32], r: i64, most: bool| -> Vec<f32> {
            let mut out = vec![0.0; w * h];
            for y in 0..h as i64 {
                for x in 0..w as i64 {
                    let mut m = if most { f32::MIN } else { f32::MAX };
                    for yy in (y - r).max(0)..=(y + r).min(h as i64 - 1) {
                        for xx in (x - r).max(0)..=(x + r).min(w as i64 - 1) {
                            let p = v[yy as usize * w + xx as usize];
                            m = if most { m.max(p) } else { m.min(p) };
                        }
                    }
                    out[y as usize * w + x as usize] = m;
                }
            }
            out
        };
        // A box of reach r across then down, edges held.
        let boxes = |v: &[f32], r: i64| -> Vec<f32> {
            let k = 1.0 / (2 * r + 1) as f32;
            let mut a = vec![0.0; w * h];
            for y in 0..h as i64 {
                for x in 0..w as i64 {
                    a[y as usize * w + x as usize] = (-r..=r).map(|d| at(v, x + d, y)).sum::<f32>() * k;
                }
            }
            let mut b = vec![0.0; w * h];
            for y in 0..h as i64 {
                for x in 0..w as i64 {
                    b[y as usize * w + x as usize] = (-r..=r).map(|d| at(&a, x, y + d)).sum::<f32>() * k;
                }
            }
            b
        };
        let close = |a: &[f32], b: &[f32], what: &str| {
            let worst = a.iter().zip(b).map(|(x, y)| (x - y).abs()).fold(0.0f32, f32::max);
            assert!(worst < 1e-4, "{what}: off by {worst}");
        };
        close(&images::refine_values(v.clone(), w, h, 3.0, 0.0, 1.0), &square(&v, 3, true), "grow 3");
        close(&images::refine_values(v.clone(), w, h, -5.0, 0.0, 1.0), &square(&v, 5, false), "shrink 5");
        let r = images::soften_reach(4.0) as i64;
        let want = boxes(&boxes(&boxes(&v, r), r), r);
        close(&images::refine_values(v.clone(), w, h, 0.0, 4.0, 1.0), &want, "soften 4");
    }

    /// Played at 23.976 with each frame's UHD matte grown and softened, the pictures made
    /// ahead (as playback asks: ten frames on) are ready when due: from a parked frame, no
    /// frame waits more than a few ms for its matte. Timed in release builds only (and named
    /// for being quick: a slow machine's run skips it).
    #[test]
    fn mattes_made_ahead_are_quick_enough_at_uhd() {
        if cfg!(debug_assertions) {
            return;
        }
        // Fewer than 10 threads make fewer UHD mattes a second than 24 frames ask (about
        // 8 on 8 threads): no machine like that plays them in real time, so none is asked to.
        let threads = std::thread::available_parallelism().map_or(1, |n| n.get());
        if threads < 10 {
            eprintln!("not timed: {threads} threads make fewer UHD mattes a second than play asks");
            return;
        }
        let (w, h) = (3840u32, 2160u32);
        let ids: Vec<u64> = (0..90u64)
            .map(|i| {
                let load: images::Load = Arc::new(move || {
                    let mut data = vec![0u8; (w * h) as usize];
                    let edge = (w / 3 + (i as u32 * 7) % (w / 3)) as usize;
                    for row in data.chunks_mut(w as usize) {
                        row[..edge].fill(255);
                    }
                    Some(images::Grey { width: w, height: h, data })
                });
                images::put(images::Recipe { frames: vec![images::Frame { key: 0xA11CE000 + i, load, weight: 1.0 }], grow: 2.5, soften: 10.0, gamma: 1.0 })
            })
            .collect();
        // Parked on the first frame a moment first, as a play starts: showing it asked for
        // the next ten.
        assert!(images::get(ids[0]).is_some());
        images::ahead(&ids[1..11]);
        std::thread::sleep(std::time::Duration::from_millis(500));
        let frame = std::time::Duration::from_secs_f64(1001.0 / 24000.0);
        let start = std::time::Instant::now();
        let mut waits = Vec::new();
        for (n, id) in ids.iter().enumerate() {
            let due = start + frame * n as u32;
            images::ahead(&ids[n + 1..(n + 11).min(ids.len())]);
            if let Some(d) = due.checked_duration_since(std::time::Instant::now()) {
                std::thread::sleep(d);
            }
            let t = std::time::Instant::now();
            assert!(images::get(*id).is_some());
            waits.push(t.elapsed().as_secs_f64() * 1e3);
        }
        let worst = waits.iter().cloned().fold(0.0, f64::max);
        eprintln!("waits for a due frame's matte: at most {worst:.1} ms");
        assert!(worst < 8.0, "{worst:.1} ms: {waits:?}");
    }

    /// A softened, grown UHD matte is made quickly enough for `ahead`'s threads to keep
    /// up at 24 frames a second (4 threads: 160 ms each; 230 ms+ on one thread,
    /// about 65 to 95 on four). Timed in release builds only.
    #[test]
    fn a_uhd_refinement_is_quick() {
        if cfg!(debug_assertions) {
            return;
        }
        let (w, h) = (3840usize, 2160usize);
        let v: Vec<f32> = (0..w * h).map(|i| ((i % w) > w / 2) as u8 as f32).collect();
        let pic = std::sync::Arc::new(images::Grey { width: w as u32, height: h as u32, data: v.iter().map(|x| (x * 255.0) as u8).collect() });
        let _ = images::refine(&[(pic.clone(), 1.0)], 2.5, 10.0, 1.0); // buffers made once
        for (g, so) in [(2.5, 0.0), (0.0, 10.0)] {
            let t = std::time::Instant::now();
            let _ = images::refine(&[(pic.clone(), 1.0)], g, so, 1.0);
            eprintln!("  grow {g} soften {so}: {:.1} ms", t.elapsed().as_secs_f64() * 1e3);
        }
        let t = std::time::Instant::now();
        let _ = images::refine(&[(pic, 1.0)], 2.5, 10.0, 1.0);
        let ms = t.elapsed().as_secs_f64() * 1e3;
        eprintln!("UHD grow 2.5 + soften 10: {ms:.1} ms");
        // The limit is for a machine of 16 threads or more, as the tests run on it: all at
        // once, so with fewer threads this one shares them with more of the others, and
        // gets as much longer, up to twice.
        let threads = std::thread::available_parallelism().map_or(1, |n| n.get());
        let limit = 160.0 * (16.0 / threads as f64).clamp(1.0, 2.0);
        assert!(ms < limit, "{ms:.1} ms (at most {limit:.0} on {threads} threads)");
    }

    #[test]
    fn one_source_is_the_old_mask() {
        let m = Mask { shape: MaskShape::Ellipse, centre: [0.4, 0.55], size: [0.6, 0.5], feather: 12.0, invert: true };
        let s = MatteStack::from_mask(&m);
        for (x, y) in [(10.0, 10.0), (50.0, 40.0), (70.0, 52.0), (99.0, 20.0)] {
            assert!((s.cover([x, y], [128.0, 96.0], 1.0) - m.cover([x, y], [128.0, 96.0])).abs() < 1e-6);
        }
        assert!(MatteStack::from_mask(&Mask::default()).is_empty());
    }

    #[test]
    fn sources_combine_in_order() {
        let rect = MatteSource { id: 1, kind: SourceKind::Rectangle, centre: [0.5, 0.5], size: [0.5, 0.5], ..MatteSource::default() }.with_feather(1.0);
        let hole = MatteSource { id: 2, kind: SourceKind::Ellipse, centre: [0.5, 0.5], size: [0.2, 0.2], combine: Combine::Subtract, ..MatteSource::default() }.with_feather(1.0);
        let size = [100.0, 100.0];
        let s = MatteStack::from_slice(&[rect, hole]);
        assert_eq!(s.cover([30.0, 50.0], size, 1.0), 1.0, "in the rectangle, out of the hole");
        assert_eq!(s.cover([50.0, 50.0], size, 1.0), 0.0, "in the hole");
        assert_eq!(s.cover([5.0, 5.0], size, 1.0), 0.0, "outside the rectangle");
        let half = MatteStack::from_slice(&[rect, MatteSource { opacity: 0.5, ..hole }]);
        assert!((half.cover([50.0, 50.0], size, 1.0) - 0.5).abs() < 1e-6, "a half-opaque subtract takes half");
        let union = MatteStack::from_slice(&[MatteSource { combine: Combine::Replace, ..rect }, MatteSource { id: 2, combine: Combine::Union, centre: [0.1, 0.1], size: [0.1, 0.1], ..rect }]);
        assert_eq!(union.cover([10.0, 10.0], size, 1.0), 1.0);
        let track = MatteStack::from_slice(&[MatteSource { id: 3, kind: SourceKind::Track { track: 9, mode: MatteMode::Luma }, ..MatteSource::default() }.with_feather(0.0), rect]);
        assert!((track.cover([50.0, 50.0], size, 0.25) - 0.25).abs() < 1e-6);
        assert_eq!(track.track(), Some((9, MatteMode::Luma)));
    }

    fn square(kind: SourceKind, h: f32) -> MatteSource {
        let p = |x: f32, y: f32| ShapePoint { at: [x, y], ..ShapePoint::default() };
        let shape = shapes::put(Shape { points: vec![p(-h, -h), p(h, -h), p(h, h), p(-h, h)] });
        MatteSource { kind, size: [1.0, 1.0], shape, ..MatteSource::default() }.with_feather(1.0)
    }

    #[test]
    fn a_polygon_is_its_rectangle() {
        // A square polygon of half side 0.25 and the rectangle of size 0.5: the same matte.
        let size = [100.0, 80.0];
        let poly = square(SourceKind::Polygon, 0.25);
        let rect = MatteSource { kind: SourceKind::Rectangle, size: [0.5, 0.5], ..MatteSource::default() }.with_feather(1.0);
        for (x, y) in [(50.0, 40.0), (25.0, 40.0), (24.6, 30.0), (75.3, 40.0), (10.0, 10.0), (60.0, 20.2)] {
            let (a, b) = (poly.value([x, y], size, 1.0), rect.value([x, y], size, 1.0));
            assert!((a - b).abs() < 1e-4, "at {x},{y}: polygon {a}, rectangle {b}");
        }
        // Turned 90 degrees on a square picture it is the same again; 45, a diamond.
        let sq = [100.0, 100.0];
        let turned = MatteSource { rotation: 90.0, ..poly };
        assert!((turned.value([30.0, 50.0], sq, 1.0) - poly.value([30.0, 50.0], sq, 1.0)).abs() < 1e-4);
        let diamond = MatteSource { rotation: 45.0, ..poly };
        assert_eq!(diamond.value([50.0, 80.0], sq, 1.0), 1.0, "a diamond's point reaches 50 + 25√2");
        assert_eq!(diamond.value([26.0, 26.0], sq, 1.0), 0.0, "and its corner is cut away");
    }

    #[test]
    fn a_spline_follows_its_curve() {
        // A circle of four points with handles 0.5523 of the radius: within the tolerance
        // of the ellipse of the same size (the ellipse's own distance is exact on the axes).
        let r = 0.3;
        let k = 0.5523 * r;
        let p = |x: f32, y: f32, hx: f32, hy: f32| ShapePoint { at: [x, y], h_in: [-hx, -hy], h_out: [hx, hy], smooth: true, feather: 0.0 };
        let shape = shapes::put(Shape { points: vec![p(r, 0.0, 0.0, k), p(0.0, r, -k, 0.0), p(-r, 0.0, 0.0, -k), p(0.0, -r, k, 0.0)] });
        let spline = MatteSource { kind: SourceKind::Spline, size: [1.0, 1.0], shape, ..MatteSource::default() }.with_feather(8.0);
        let disc = MatteSource { kind: SourceKind::Ellipse, size: [0.6, 0.6], ..MatteSource::default() }.with_feather(8.0);
        let size = [200.0, 200.0];
        for (x, y) in [(100.0, 100.0), (160.0, 100.0), (163.0, 100.0), (100.0, 37.0), (40.0, 100.0), (100.0, 166.0)] {
            let (a, b) = (spline.value([x, y], size, 1.0), disc.value([x, y], size, 1.0));
            assert!((a - b).abs() < 0.02, "at {x},{y}: spline {a}, ellipse {b}");
        }
        let o = spline.outline([0.0, 0.0], size).unwrap();
        assert!(o.points.len() > 16 && o.points.len() <= 4 * MAX_PIECES, "{} pieces", o.points.len());
        // A point's own feather widens its edge there and nowhere else.
        let mut wide = shapes::get(shape).unwrap().as_ref().clone();
        wide.points[0].feather = 30.0;
        let wide = MatteSource { shape: shapes::put(wide), ..spline };
        assert!(wide.value([170.0, 100.0], size, 1.0) > 0.1 && spline.value([170.0, 100.0], size, 1.0) == 0.0, "wider at the point with feather");
        assert!((wide.value([100.0, 30.0], size, 1.0) - spline.value([100.0, 30.0], size, 1.0)).abs() < 1e-6, "the same across from it");
        // Inner and outer apart: all kept up to the edge, fading outside only.
        let outside = MatteSource { inner: 0.0, outer: 10.0, ..spline };
        assert!(outside.value([159.0, 100.0], size, 1.0) > 0.99 && outside.value([165.0, 100.0], size, 1.0) > 0.4);
    }

    #[test]
    fn shapes_are_kept_by_their_points() {
        let a = square(SourceKind::Polygon, 0.2).shape;
        let b = square(SourceKind::Polygon, 0.2).shape;
        assert_eq!(a, b, "the same points, the same id");
        assert_ne!(a, square(SourceKind::Polygon, 0.21).shape);
        assert!(shapes::get(a).is_some());
    }

    #[test]
    fn rounded_and_turned_rectangles() {
        let size = [100.0, 100.0];
        let r = MatteSource { kind: SourceKind::Rectangle, size: [0.6, 0.6], ..MatteSource::default() }.with_feather(1.0);
        let round = MatteSource { roundness: 15.0, ..r };
        assert_eq!(r.value([21.0, 21.0], size, 1.0), 1.0);
        assert_eq!(round.value([21.0, 21.0], size, 1.0), 0.0, "the corner rounded off");
        assert_eq!(round.value([50.0, 21.0], size, 1.0), 1.0, "the sides as they were");
        let turned = MatteSource { rotation: 30.0, size: [0.8, 0.2], ..r };
        // Along its turned axis, 35 pixels out from the center, it keeps.
        let (sn, cs) = 30f32.to_radians().sin_cos();
        assert_eq!(turned.value([50.0 + 35.0 * cs, 50.0 + 35.0 * sn], size, 1.0), 1.0);
        assert_eq!(turned.value([85.0, 50.0], size, 1.0), 0.0);
    }
}
