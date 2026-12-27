//! Timeline renders: stretches of a sequence's picture flattened into media, played in
//! place of what they cover, so what can't play live (many layers, heavy effects) plays.
//!
//! A stack render is everything a stretch of the sequence shows, composited as Output
//! composites it, written as DNxHR HQX 10-bit (Rec. 709, the canvas's size) in the
//! render cache: `<library part>/renders/<ab>/<hash>.mov`, the project's library's parts
//! on this machine and others all looked in. Stretches are cut at every edit point (any
//! picture item's start or end, any transition's), so each holds one arrangement of
//! layers, and each is named by a hash of everything that makes its pixels, counted
//! from its own first frame: the canvas and rate, each layer's spec (its LUTs by what
//! they are, not their numbers this run) and, frame by frame where it changes, which
//! frame of which file each layer shows and how it is drawn (transitions, keyframes). So
//! an edit makes a stretch's name new (its render stale, never shown), undo makes the old
//! name again (the render plays again without rendering), and a ripple moves stretches
//! without changing them (still rendered where they now are). Sound is never rendered.

use text::tx;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{Context, Result};
use cache::clip::Clip;
use compositor::{LayerSpec, Placement};
use transport::Layer;

/// The render cache's folder in a library part.
pub const RENDERS: &str = "renders";
/// The renders' layer, as status names it (LayerStatus path, track 0).
pub const LAYER: &str = "timeline renders";
/// A layer of item renders, as status names it (its track the item's).
pub const ITEM_LAYER: &str = "item renders";
/// What a stack render's name starts with, its kind and the hash's version: a change to
/// what is hashed changes it, so old renders are never taken for new ones.
const STACK: &str = "stack1";

/// A stretch of a sequence: frames [from, to) and its name.
#[derive(Clone, Debug, PartialEq)]
pub struct Stretch {
    pub from: i64,
    pub to: i64,
    pub hash: String,
}

/// Frames where what a layer shows changes: each piece's ends, each transition's.
pub fn cuts(layers: &[Layer]) -> Vec<i64> {
    let mut out = Vec::new();
    for l in layers {
        for p in &l.pieces {
            out.push(p.at);
            out.push(p.at + p.len);
            if let Some(r) = p.ramp {
                out.push(r.first);
                out.push(r.first + r.len);
            }
        }
    }
    out.sort_unstable();
    out.dedup();
    out
}

/// The stretches of frames [from, to): cut at `cuts`, those with nothing shown left out.
pub fn stretches(layers: &[Layer], cuts: &[i64], from: i64, to: i64) -> Vec<(i64, i64)> {
    let mut edges: Vec<i64> = cuts.iter().copied().filter(|&c| c > from && c < to).collect();
    edges.insert(0, from);
    edges.push(to);
    edges
        .windows(2)
        .map(|w| (w[0], w[1]))
        .filter(|&(a, b)| b > a && layers.iter().any(|l| l.pieces.iter().any(|p| p.at < b && p.at + p.len > a)))
        .collect()
}

/// What a clip is, lasting past this run: media by what the catalog says it is (its
/// source's hash and how it was made), a file not cataloged by its path, size and time
/// changed; a picture the engine drew (a title, a color) by its frame's contents.
fn clip_ident(clip: &Clip, frame: i64, drawn: &mut HashMap<usize, String>) -> String {
    if let Some(id) = clip.drawn_ident(frame) {
        return id;
    }
    if let Some(data) = clip.still_data(frame) {
        let at = Arc::as_ptr(&data) as usize;
        return drawn.entry(at).or_insert_with(|| blake3::hash(&data[..]).to_hex().to_string()).clone();
    }
    // Media by what it is, so a render is the same render wherever the library is (a
    // copy on another drive, a piece of the clip standing for it).
    if !clip.ident.is_empty() {
        return format!("media|{}", clip.ident);
    }
    let m = std::fs::metadata(&clip.path).ok();
    format!("{}|{}|{:?}", clip.path.display(), m.as_ref().map_or(0, |m| m.len()), m.and_then(|m| m.modified().ok()))
}

/// A layer's spec as hashed: its LUTs by what they are (this run's numbers for them are
/// not), the rest as it is.
fn spec_text(s: &LayerSpec) -> String {
    let mut s = *s;
    let luts = [crate::colour::lut_name(s.lut), crate::colour::lut_name(s.grades[0].look), crate::colour::lut_name(s.grades[1].look)];
    // Its curves by their points' values, and nothing soloed: a solo is a way of
    // looking, which no render has.
    let curves = s.curves.map(|id| compositor::curve_tables::get(id).map(|t| {
        let mut h = blake3::Hasher::new();
        for v in t.rows.as_flattened() {
            h.update(&v.to_le_bytes());
        }
        h.finalize().to_hex().to_string()
    }));
    s.lut = 0;
    s.grades[0].look = 0;
    s.grades[1].look = 0;
    s.curves = [0; 2];
    for f in &mut s.finer {
        f.solo = media::curves::Solo::None;
    }
    // Its OpenFX effects by what they are: each plugin, its version and its settings.
    let after = crate::ofx_glue::text(s.after);
    s.after = 0;
    format!("{s:?}|{luts:?}|{curves:?}|{after}")
}

/// The name of stretch [a, b) of `layers`: the hash of all that makes its pixels,
/// counted from its own first frame (see the module).
pub fn hash(layers: &[Layer], specs: &[LayerSpec], canvas: (u32, u32), rate: media::time::Rate, a: i64, b: i64, drawn: &mut HashMap<usize, String>) -> String {
    hash_in(layers, canvas, rate, a, b, drawn, &Naming::of(layers, specs))
}

/// What naming a stretch needs of its layers that is the same for every stretch of them,
/// worked out once by a caller naming many: each layer's look said as text, and whether
/// its pieces run in order and never overlap (so those over a stretch are found by
/// halving). Naming each stretch said every layer's look again and looked at every piece
/// of every layer: a second for a five-layer reel's twenty thousand stretches.
pub struct Naming {
    looks: Vec<String>,
    ordered: Vec<bool>,
}

impl Naming {
    pub fn of(layers: &[Layer], specs: &[LayerSpec]) -> Naming {
        Naming {
            looks: (0..layers.len()).map(|i| specs.get(i).map(spec_text).unwrap_or_default()).collect(),
            ordered: layers.iter().map(|l| l.pieces.windows(2).all(|w| w[0].at + w[0].len <= w[1].at)).collect(),
        }
    }
}

/// `hash`, with the layers' `Naming` worked out once.
pub fn hash_in(layers: &[Layer], canvas: (u32, u32), rate: media::time::Rate, a: i64, b: i64, drawn: &mut HashMap<usize, String>, naming: &Naming) -> String {
    let mut h = blake3::Hasher::new();
    fn put(h: &mut blake3::Hasher, s: &str) {
        h.update(s.as_bytes());
        h.update(b"\n");
    }
    put(&mut h, &format!("{STACK}|{canvas:?}|{}/{}|{}", rate.num, rate.den, b - a));
    // Layers counted among those showing here, bottom up: a track added, or a clip with a
    // look of its own (a layer of its own) elsewhere in the sequence, leaves it the same.
    let mut shown = 0;
    for (i, l) in layers.iter().enumerate() {
        let pieces: Vec<_> = if naming.ordered.get(i).copied().unwrap_or(false) {
            let first = l.pieces.partition_point(|p| p.at + p.len <= a);
            l.pieces[first..].iter().take_while(|p| p.at < b).collect()
        } else {
            l.pieces.iter().filter(|p| p.at < b && p.at + p.len > a).collect()
        };
        if pieces.is_empty() {
            continue;
        }
        // The same bytes as one line of text, without making the line: the look is long.
        h.update(format!("layer {shown} ").as_bytes());
        h.update(naming.looks.get(i).map(String::as_str).unwrap_or_default().as_bytes());
        h.update(b"\n");
        shown += 1;
        for p in pieces {
            let (from, to) = (p.at.max(a), (p.at + p.len).min(b));
            // Which frames: the clip, its frame at the start and how they advance.
            let first = p.clip_frame(from);
            let step = if p.clip.is_still() { 0 } else { p.clip_frame(from + 1) - first };
            // A speed change's rate named only where there is one, so renders made before
            // speed changes keep their names.
            let timed = p.timed.as_ref().map(|t| (t.start + t.offset((from - p.at) * t.frame), t.frame, t.clip_frame));
            let speed = p
                .timed
                .as_ref()
                .filter(|t| t.rate != (1, 1) || t.ramp.is_some())
                .map(|t| format!(" speed {}/{}{}", t.rate.0, t.rate.1, t.ramp.as_ref().map(|r| format!(" ramp {:x}", r.id())).unwrap_or_default()))
                .unwrap_or_default();
            put(&mut h, &format!("piece {} {} {} {step} {timed:?} {}{speed}", from - a, to - from, first, clip_ident(&p.clip, first, drawn)));
            // A drawn picture changing frame by frame (an animated title): each frame's.
            if p.clip.is_drawn() && !p.clip.is_still() {
                for n in from..to {
                    put(&mut h, &clip_ident(&p.clip, p.clip_frame(n), drawn));
                }
            }
            // How it is drawn, frame by frame where that changes (a transition, keys).
            if p.ramp.is_some() || p.keyed.is_some() {
                for n in from..to {
                    put(&mut h, &format!("{:?}", l.look_at(n)));
                }
            }
        }
    }
    h.finalize().to_hex().to_string()
}

/// Whether stretch [a, b) is one picture as it is: one layer showing, no transition,
/// keyframes or effects on it (a render would only copy it).
pub fn plain(layers: &[Layer], specs: &[LayerSpec], a: i64, b: i64) -> bool {
    let mut showing = layers.iter().enumerate().filter(|(_, l)| l.pieces.iter().any(|p| p.at < b && p.at + p.len > a));
    let Some((i, l)) = showing.next() else { return true };
    if showing.next().is_some() {
        return false;
    }
    let s = specs.get(i);
    let simple = s.is_some_and(|s| s.effects == Default::default() && s.mask == Default::default() && s.matte.is_none() && !s.adjust && s.grades == <[media::correct::Grade; 2]>::default() && s.finer == <[media::curves::Finer; 2]>::default() && s.curves == [0; 2] && s.after == 0);
    // Effects that take what lies under the clip are made only in the whole picture.
    simple && !crate::ofx_glue::takes_under(s.map_or(0, |s| s.after)) && l.pieces.iter().filter(|p| p.at < b && p.at + p.len > a).all(|p| p.ramp.is_none() && p.keyed.is_none())
}

/// Where a render named `hash` is kept in render folder `dir`.
pub fn path_in(dir: &Path, hash: &str) -> PathBuf {
    dir.join(&hash[..2]).join(format!("{hash}.mov"))
}

/// The renders there are, by name, from the render folders of the project's library:
/// read once and kept up to date as renders are made and deleted, so playback never
/// waits on a folder (one on shared storage can be slow).
#[derive(Default)]
pub struct Cache {
    /// The folders looked in; the first is where new renders go.
    pub dirs: Vec<PathBuf>,
    pub have: HashMap<String, PathBuf>,
}

impl Cache {
    /// The renders in `dirs` (missing folders are empty).
    pub fn read(dirs: Vec<PathBuf>) -> Cache {
        let mut have = HashMap::new();
        for d in &dirs {
            let Ok(subs) = std::fs::read_dir(d) else { continue };
            for s in subs.flatten() {
                let Ok(files) = std::fs::read_dir(s.path()) else { continue };
                for f in files.flatten() {
                    let p = f.path();
                    if p.extension().is_some_and(|e| e == "mov")
                        && let Some(stem) = p.file_stem().and_then(|s| s.to_str())
                        && !stem.ends_with(".alpha")
                    {
                        have.entry(stem.to_string()).or_insert(p);
                    }
                }
            }
        }
        Cache { dirs, have }
    }

    /// A render made: there now.
    pub fn add(&mut self, hash: &str, path: PathBuf) {
        self.have.insert(hash.to_string(), path);
    }

    pub fn get(&self, hash: &str) -> Option<&PathBuf> {
        self.have.get(hash)
    }

    /// Where a new render named `hash` goes, its folder made.
    pub fn new_path(&self, hash: &str) -> Result<PathBuf> {
        let dir = self.dirs.first().context(tx!("no render cache: the project has no library to keep renders in"))?;
        let p = path_in(dir, hash);
        if let Some(parent) = p.parent() {
            std::fs::create_dir_all(parent).with_context(|| tx!("making {parent}", parent = parent.display()))?;
        }
        Ok(p)
    }

    /// Delete the renders named `hashes`; how many bytes went.
    pub fn delete(&mut self, hashes: &HashSet<String>) -> u64 {
        let mut freed = 0;
        for h in hashes {
            if let Some(p) = self.have.remove(h) {
                for f in [p.clone(), p.with_extension("alpha.mov")] {
                    freed += std::fs::metadata(&f).map_or(0, |m| m.len());
                    let _ = std::fs::remove_file(&f);
                }
            }
        }
        freed
    }
}

/// Opens a render file as a clip: a Rec. 709 DNxHR picture of the canvas's size.
pub fn open(path: &Path, id: i64, rate: media::time::Rate, (width, height): (u32, u32)) -> Result<Clip> {
    let ix = ingest::mov::video_index(path).with_context(|| tx!("render {path}", path = path.display()))?;
    let indexed = ingest::catalog::Indexed {
        codec: decode::PictureCodec::Dnx, // a render's own files are DNx
        id,
        path: path.to_path_buf(),
        width,
        height,
        pix_fmt: "yuv422p10le".into(),
        rate: (rate.num, rate.den),
        color: (1, 1, 1),
        camera: Default::default(),
        offsets: ix.offsets,
        sizes: ix.sizes,
        alpha: None,
        still: false,
        piece: None,
        ident: String::new(),
    };
    let mut clip = Clip::open(&indexed, media::frame::ColorInfo::REC709)?;
    clip.key = format!("render:{}", path.file_stem().and_then(|s| s.to_str()).unwrap_or_default());
    Ok(clip)
}

/// Lays renders over `layers`: each rendered stretch [from, to) taken out of every layer
/// (nothing there is decoded) and played from its render on a layer of its own above.
pub fn apply(layers: &mut Vec<Layer>, specs: &mut Vec<LayerSpec>, rendered: &[(i64, i64, Arc<Clip>)]) -> usize {
    if rendered.is_empty() {
        return 0;
    }
    for l in layers.iter_mut() {
        let mut out = Vec::with_capacity(l.pieces.len());
        for p in l.pieces.drain(..) {
            let mut rest = vec![p];
            for &(a, b, _) in rendered {
                rest = rest
                    .into_iter()
                    .flat_map(|q| {
                        let (s, e) = (q.at, q.at + q.len);
                        if b <= s || a >= e {
                            return vec![q];
                        }
                        let mut keep = Vec::new();
                        if a > s {
                            let mut left = q.clone();
                            left.len = a - s;
                            keep.push(left);
                        }
                        if b < e {
                            keep.push(q.starting_later(b - s));
                        }
                        keep
                    })
                    .collect();
            }
            out.extend(rest);
        }
        l.pieces = out;
    }
    let mut top = Layer::default();
    let mut sorted: Vec<&(i64, i64, Arc<Clip>)> = rendered.iter().collect();
    sorted.sort_by_key(|r| r.0);
    for (a, b, clip) in sorted {
        top.pieces.push(transport::pacer::Piece { at: *a, len: b - a, clip: clip.clone(), source_in: 0, timed: None, ramp: None, keyed: None });
    }
    let desc = top.pieces[0].clip.descriptor;
    layers.push(top);
    specs.push(LayerSpec::plain(desc, Placement::Fit));
    rendered.len()
}

// ---------------------------------------------------------------------------------
// Item renders (step 3): one item's picture with its effects, transform, correction,
// mask and keyframes, drawn alone on a transparent canvas and kept with its alpha
// (DNxHR HQX premultiplied, an FFV1 16-bit gray alpha element beside it, as footage
// with its own alpha is kept). Kept in chunks along the clip's own frames (CHUNK of them
// on a fixed grid), each named by the item's settings and its frames, so a trim or a
// move keeps them. Its blend mode and track matte stay live: it lands as the item did.

/// Frames of a clip in an item render's chunk, on a grid from its first frame.
pub const CHUNK: i64 = 96;
/// What an item render's name starts with (its kind and the hash's version).
const ITEM: &str = "item1";

/// Whether piece `p` of a layer of `spec` can be rendered as an item: a clip at the
/// sequence's rate (not timed), not a drawn or still picture, its layer neither an
/// adjustment layer nor a track matte's picture, its OpenFX effects taking no second
/// picture (that is what lies under it, which an item render has not).
pub fn item_renderable(p: &transport::pacer::Piece, spec: &LayerSpec) -> bool {
    p.timed.is_none() && !p.clip.is_still() && !p.clip.is_drawn() && !spec.adjust && spec.group == 0 && !p.clip.key.starts_with("render:") && !crate::ofx_glue::takes_under(spec.after)
}

/// The spec an item render is made with: its layer's, landing Normal on nothing (its
/// opacity kept, its blend mode and matte left to playback).
pub fn render_spec(s: &LayerSpec) -> LayerSpec {
    let mut r = *s;
    r.comp.blend = media::composite::BlendMode::Normal;
    r.matte = None;
    r.group = 0;
    r
}

/// The spec an item render plays with: placed whole, premultiplied, landing by the
/// item's blend mode, in its matte.
pub fn play_spec(desc: media::frame::FrameDescriptor, s: &LayerSpec) -> LayerSpec {
    let mut r = LayerSpec::plain(desc, Placement::Fit);
    r.comp = media::composite::Compositing { opacity: 1.0, blend: s.comp.blend, alpha: media::composite::AlphaMode::Use };
    r.linear = s.linear;
    r.matte = s.matte;
    r.group = s.group;
    r.premultiplied = true;
    r
}

/// The chunks of piece `p`'s clip it plays: k from its first frame's to its last's.
pub fn chunks_of(p: &transport::pacer::Piece) -> std::ops::RangeInclusive<i64> {
    let first = p.source_in.max(0);
    let last = (p.source_in + p.len - 1).min(p.clip.frames() - 1).max(first);
    first.div_euclid(CHUNK)..=last.div_euclid(CHUNK)
}

/// Piece `p` laid over chunk `k` of its clip: where it would be for those frames.
pub fn chunk_piece(p: &transport::pacer::Piece, k: i64) -> transport::pacer::Piece {
    let from = k * CHUNK;
    let len = CHUNK.min(p.clip.frames() - from);
    let mut q = p.starting_later(from - p.source_in);
    q.len = len;
    q.ramp = None;
    q
}

/// The name of chunk `k` of piece `p` (in a layer of `spec`).
pub fn chunk_hash(p: &transport::pacer::Piece, spec: &LayerSpec, canvas: (u32, u32), rate: media::time::Rate, k: i64, drawn: &mut HashMap<usize, String>) -> String {
    chunk_hash_of(p, &chunk_look(spec), canvas, rate, k, drawn)
}

/// A layer's look as its item renders' names say it: the same for every piece and chunk
/// of the layer, so said once by a caller naming many.
pub fn chunk_look(spec: &LayerSpec) -> String {
    spec_text(&render_spec(spec))
}

/// `chunk_hash`, with the layer's look (`chunk_look`) said once: saying it again for
/// every piece was most of what laying item renders into a long sequence took.
pub fn chunk_hash_of(p: &transport::pacer::Piece, look: &str, canvas: (u32, u32), rate: media::time::Rate, k: i64, drawn: &mut HashMap<usize, String>) -> String {
    let mut h = blake3::Hasher::new();
    let q = chunk_piece(p, k);
    let head = format!("{ITEM}|{canvas:?}|{}/{}|{look}|{k}|{}|{}", rate.num, rate.den, q.len, clip_ident(&p.clip, k * CHUNK, drawn));
    h.update(head.as_bytes());
    if let Some(f) = &q.keyed {
        for n in q.at..q.at + q.len {
            h.update(format!("{:?}\n", f(n)).as_bytes());
        }
    }
    h.finalize().to_hex().to_string()
}

/// Item renders laid in: each piece whose every chunk is rendered plays from them, on a
/// layer of its own just above its own (so it stays where it was among the others).
/// The places of the layers laid in, and of the layer each came from (as it was).
pub fn apply_items(layers: &mut Vec<Layer>, specs: &mut Vec<LayerSpec>, canvas: (u32, u32), rate: media::time::Rate, chunks: &mut dyn FnMut(&str) -> Option<Arc<Clip>>) -> Vec<(usize, usize)> {
    let mut drawn = HashMap::new();
    let mut out = Vec::new();
    let mut i = 0;
    let mut from = 0;
    while i < layers.len() {
        let spec = specs[i];
        let look = chunk_look(&spec);
        let mut kept = Vec::new();
        let mut made = Vec::new();
        for p in std::mem::take(&mut layers[i].pieces) {
            if !item_renderable(&p, &spec) {
                kept.push(p);
                continue;
            }
            let mut got = Some(Vec::new());
            for k in chunks_of(&p) {
                match chunks(&chunk_hash_of(&p, &look, canvas, rate, k, &mut drawn)) {
                    Some(c) => got.as_mut().expect("got").push((k, c)),
                    None => {
                        got = None;
                        break;
                    }
                }
            }
            let Some(got) = got else {
                kept.push(p);
                continue;
            };
            for (k, clip) in got {
                let from = (k * CHUNK).max(p.source_in);
                let to = ((k + 1) * CHUNK).min(p.source_in + p.len);
                if to <= from {
                    continue;
                }
                made.push(transport::pacer::Piece { at: p.at + (from - p.source_in), len: to - from, clip, source_in: from - k * CHUNK, timed: None, ramp: p.ramp, keyed: None });
            }
        }
        layers[i].pieces = kept;
        if made.is_empty() {
            i += 1;
            from += 1;
            continue;
        }
        made.sort_by_key(|p| p.at);
        let desc = made[0].clip.descriptor;
        layers.insert(i + 1, Layer { pieces: made });
        specs.insert(i + 1, play_spec(desc, &spec));
        out.push((i + 1, from));
        i += 2;
        from += 1;
    }
    out
}

/// Opens an item render as a clip: its DNxHR picture (premultiplied) and its alpha
/// element beside it.
pub fn open_item(path: &Path, id: i64, rate: media::time::Rate, (width, height): (u32, u32)) -> Result<Clip> {
    let ix = ingest::mov::video_index(path).with_context(|| tx!("render {path}", path = path.display()))?;
    let apath = path.with_extension("alpha.mov");
    let ax = ingest::mov::video_index(&apath).with_context(|| tx!("render {apath}", apath = apath.display()))?;
    let extradata = ingest::mov::video_extradata(&apath).unwrap_or_default();
    let indexed = ingest::catalog::Indexed {
        codec: decode::PictureCodec::Dnx, // a render's own files are DNx
        id,
        path: path.to_path_buf(),
        width,
        height,
        pix_fmt: "yuv422p10le".into(),
        rate: (rate.num, rate.den),
        color: (1, 1, 1),
        camera: Default::default(),
        offsets: ix.offsets,
        sizes: ix.sizes,
        alpha: Some(ingest::catalog::AlphaIndex { path: apath, pix_fmt: "gray16le".into(), offsets: ax.offsets, sizes: ax.sizes, extradata }),
        still: false,
        piece: None,
        ident: String::new(),
    };
    let mut clip = Clip::open(&indexed, media::frame::ColorInfo::REC709)?;
    clip.key = format!("render:{}", path.file_stem().and_then(|s| s.to_str()).unwrap_or_default());
    Ok(clip)
}
