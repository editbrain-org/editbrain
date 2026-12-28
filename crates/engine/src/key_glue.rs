//! Keying's commands (docs/compositing-audio-spec.md, step 7; media::key): PickKeyColour
//! (the eyedropper: the average of a box of the item's picture as its keys pull from it,
//! after its correction and effects and before a despill) and SetReferenceFrame (a
//! difference key's clean plate: the item's picture as the monitor shows it now, before
//! the key, kept as a 16-bit PNG in the mattes folder of the library holding its media,
//! `plates/`, beside automatic masks' mattes). Parked, both read the original, waited for
//! whatever proxy auto holds the layer on (hold_originals_if_parked); playing, what is
//! shown. A chroma key added brings a despill of its
//! screen's channel (despill_for). Playback loads each difference key's plate (plates_for).

use text::{tx, tx_later};
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, anyhow, bail, ensure};
use media::effects::{Effect, EffectKind};
use media::key::{Key, Keyer, plates};
use media::matte::{MatteSource, MatteStack, SourceKind};
use serde_json::json;

use super::{Controller, v1};

/// The despill a chroma key of `key` brings: its color's strongest channel held down.
pub fn despill_for(key: &Key) -> Effect {
    let c = key.colour;
    let ch = if c[1] >= c[0] && c[1] >= c[2] { 1.0 } else if c[2] >= c[0] { 2.0 } else { 0.0 };
    Effect { p: [ch, 1.0, 0.0, 0.0], ..Effect::new(EffectKind::Despill) }
}

/// The plates folder of the mattes folder `root`.
fn plates_dir(root: &Path) -> PathBuf {
    root.join("plates")
}

/// A plate kept as a 16-bit RGBA PNG (premultiplied, 0 to 1).
fn write_plate(path: &Path, w: u32, h: u32, px: &[[f32; 4]]) -> Result<()> {
    if let Some(d) = path.parent() {
        std::fs::create_dir_all(d).with_context(|| tx!("making {folder}", folder = d.display()))?;
    }
    let part = path.with_extension("part.png");
    {
        let f = std::fs::File::create(&part).with_context(|| tx!("writing {part}", part = part.display()))?;
        let mut e = png::Encoder::new(std::io::BufWriter::new(f), w, h);
        e.set_color(png::ColorType::Rgba);
        e.set_depth(png::BitDepth::Sixteen);
        let mut wr = e.write_header()?;
        let data: Vec<u8> = px.iter().flat_map(|p| p.iter().flat_map(|v| ((v.clamp(0.0, 1.0) * 65535.0).round() as u16).to_be_bytes())).collect();
        wr.write_image_data(&data)?;
    }
    std::fs::rename(&part, path)?;
    Ok(())
}

/// A plate read back.
fn read_plate(path: &Path) -> Option<plates::Plate> {
    let f = std::fs::File::open(path).ok()?;
    let d = png::Decoder::new(std::io::BufReader::new(f));
    let mut r = d.read_info().ok()?;
    let mut buf = vec![0u8; r.output_buffer_size()];
    let info = r.next_frame(&mut buf).ok()?;
    if info.bit_depth != png::BitDepth::Sixteen || info.color_type != png::ColorType::Rgba {
        return None;
    }
    let (w, h) = (info.width as usize, info.height as usize);
    let v = |i: usize| u16::from_be_bytes([buf[2 * i], buf[2 * i + 1]]) as f32 / 65535.0;
    Some(plates::Plate { w, h, px: (0..w * h).map(|k| [v(4 * k), v(4 * k + 1), v(4 * k + 2), v(4 * k + 3)]).collect() })
}

/// Each difference key of `stack` given its plate (loaded once), as kept beside the stack
/// (`entries`) in the mattes folder `root`.
pub fn plates_for(stack: &mut MatteStack, entries: &crate::automask::Entries, root: Option<&Path>) {
    let ids: Vec<u32> = stack.sources().filter(|s| s.kind == SourceKind::Key && s.key.keyer == Keyer::Difference).map(|s| s.id).collect();
    for id in ids {
        let Some(e) = entries.get(&id).filter(|e| !e.file.is_empty()) else { continue };
        let Some(root) = root else { continue };
        let path = plates_dir(root).join(&e.file);
        let key = path.display().to_string();
        let pid = plates::id_of(&key);
        if plates::get(pid).is_none() {
            let Some(p) = read_plate(&path) else { continue };
            plates::put(&key, p);
        }
        if let Some(s) = stack.get_mut(id) {
            s.key.plate = pid;
        }
    }
}

/// Canvas point `q` as shares of the picture placed at `rect` and moved by `t` (its
/// Transform's inverse, from where three points go: it is affine).
pub(crate) fn to_share(rect: [f32; 4], t: &media::composite::Transform, q: [f32; 2]) -> Option<[f32; 2]> {
    let o = t.forward(rect, [rect[0], rect[1]]);
    let a = t.forward(rect, [rect[0] + rect[2], rect[1]]);
    let b = t.forward(rect, [rect[0], rect[1] + rect[3]]);
    let (ax, ay, bx, by) = (a[0] - o[0], a[1] - o[1], b[0] - o[0], b[1] - o[1]);
    let det = ax * by - ay * bx;
    if det.abs() < 1e-9 {
        return None;
    }
    let (dx, dy) = (q[0] - o[0], q[1] - o[1]);
    Some([(dx * by - dy * bx) / det, (ax * dy - ay * dx) / det])
}

impl Controller {
    /// Item `item`'s layer on the active monitor, and its key source `source` (0: any
    /// source; the item must have a key, so its picture before the key is kept).
    fn key_layer(&self, item: u64, source: u32) -> Result<(usize, Option<MatteSource>)> {
        let (st, _) = self.stack_of(item)?;
        ensure!(st.sources().any(|s| s.kind == SourceKind::Key), tx!("item {item} has no key: add one first (AddMatteSource with kind key)"));
        let s = if source == 0 {
            None
        } else {
            let s = *st.get(source).ok_or_else(|| anyhow!(tx!("item {item} has no matte source {source}")))?;
            ensure!(s.kind == SourceKind::Key, tx!("matte source {source} is a {name}, not a key", name = s.kind.name()));
            Some(s)
        };
        let p = self.editing.playing()?;
        let (t, _) = p.item(item)?;
        let sess = self.session.as_ref().ok_or_else(|| anyhow!(tx!("nothing is playing on the monitor")))?;
        let layer = sess.shape.iter().position(|l| l.track == t.id).ok_or_else(|| anyhow!(tx!("item {item}'s track isn't playing on the monitor")))?;
        Ok((layer, s))
    }

    /// PickKeyColour.
    pub(super) fn pick_key_colour(&mut self, x: &v1::PickKeyColour) -> Result<(u64, String)> {
        let role = self.role(x.monitor);
        ensure!(role == self.active, tx!("the eyedropper reads the active monitor: make it active first"));
        let (layer, s) = self.key_layer(x.item, x.source)?;
        let (rect, transform, _, _) = self.mask_frame(x.item, role, x.source)?;
        // A box (x0, y0)-(x1, y1) on the canvas; a point: 5 by 5 of the picture's pixels.
        let a = to_share(rect, &transform, [x.x0, x.y0]).ok_or_else(|| anyhow!(tx!("the picture is folded flat")))?;
        let uv = if x.x1 > x.x0 && x.y1 > x.y0 {
            let b = to_share(rect, &transform, [x.x1, x.y1]).ok_or_else(|| anyhow!(tx!("the picture is folded flat")))?;
            [a[0].min(b[0]), a[1].min(b[1]), a[0].max(b[0]), a[1].max(b[1])]
        } else {
            let (hx, hy) = (2.5 / rect[2].max(1.0), 2.5 / rect[3].max(1.0));
            [a[0] - hx, a[1] - hy, a[0] + hx, a[1] + hy]
        };
        ensure!(uv[2] > 0.0 && uv[3] > 0.0 && uv[0] < 1.0 && uv[1] < 1.0, tx!("that isn't on the item's picture"));
        // Parked, the color of the original, not of a proxy auto holds the layer on (an
        // 8-bit LB one is off by a step or so); playing, what is shown, as always.
        let held = self.hold_originals_if_parked()?;
        let got = (|| -> Result<_> {
            self.follow_timeline()?;
            let (tx, rx) = std::sync::mpsc::channel();
            self.render.send(crate::render::RenderMsg::PickColour { layer, uv, reply: tx })?;
            Ok(rx.recv_timeout(std::time::Duration::from_secs(5))??)
        })();
        if held {
            self.media.choice.force_originals(false);
        }
        let got = got?.ok_or_else(|| anyhow!(tx!("the item's picture isn't drawn yet: try again")))?;
        ensure!(got[3] > 1e-4, tx!("the picture is transparent there"));
        let c = [got[0] / got[3], got[1] / got[3], got[2] / got[3]].map(|v| (v.clamp(0.0, 1.0) * 100000.0).round() / 100000.0);
        if let Some(s) = s {
            ensure!(s.key.keyer == Keyer::Chroma, tx!("matte source {id} is a {name} key: only a chroma key has a color", id = s.id, name = s.key.keyer.name()));
            let fields = json!({"colour": c}).to_string();
            let label = crate::editing::step_name(&x.label, tx_later!("Pick the key color"));
            self.set_matte_source(&v1::SetMatteSource { item: x.item, id: s.id, fields_json: fields, label })?;
        }
        Ok((0, json!({"colour": c, "alpha": got[3], "box": uv}).to_string()))
    }

    /// SetReferenceFrame.
    pub(super) fn set_reference_frame(&mut self, x: &v1::SetReferenceFrame) -> Result<(u64, String)> {
        let role = self.role(x.monitor);
        ensure!(role == self.active, tx!("the clean plate is taken from the active monitor: make it active first"));
        let (layer, s) = self.key_layer(x.item, x.source)?;
        let Some(s) = s else { bail!(tx!("SetReferenceFrame names the difference key (source)")) };
        ensure!(s.key.keyer == Keyer::Difference, tx!("matte source {id} is a {name} key: only a difference key has a clean plate", id = s.id, name = s.key.keyer.name()));
        let (_, _, at, _) = self.mask_frame(x.item, role, x.source)?;
        let p = self.editing.playing()?;
        let it = p.item(x.item)?.1.clone();
        let frame = crate::playback::item_file_frame(p, &it, at, &mut self.media).unwrap_or(-1);
        let key = crate::playback::item_media_key(self.editing.playing()?, &it).ok_or_else(|| anyhow!(tx!("item {item} plays no media file", item = x.item)))?;
        let root = crate::automask::root_of_key(&key).ok_or_else(|| anyhow!(tx!("the library of item {item}'s media isn't here: its clean plate is kept in it", item = x.item)))?;
        // Parked, the plate kept is the original's, at its size, not a proxy's that auto
        // holds the layer on (a half one kept at 960x540 and keyed against at 1920x1080);
        // playing, what is shown, as always.
        let held = self.hold_originals_if_parked()?;
        let got = (|| -> Result<_> {
            self.follow_timeline()?;
            let (tx, rx) = std::sync::mpsc::channel();
            self.render.send(crate::render::RenderMsg::KeyPicture { layer, reply: tx })?;
            Ok(rx.recv_timeout(std::time::Duration::from_secs(10))??)
        })();
        if held {
            self.media.choice.force_originals(false);
        }
        let (w, h, px) = got?.ok_or_else(|| anyhow!(tx!("the item's picture isn't drawn yet: try again")))?;
        let sum: u64 = px.iter().take(4096).map(|p| (p[0] * 1e4) as u64 + (p[1] * 1e4) as u64 + (p[2] * 1e4) as u64).sum();
        let name = format!("{}.png", blake3::hash(format!("plate1|{key}|{frame}|{w}x{h}|{sum}|{}", px.len()).as_bytes()).to_hex().get(..24).unwrap_or_default());
        write_plate(&plates_dir(&root).join(&name), w, h, &px)?;
        let mut pics = crate::automask::of(&self.editing.playing()?.item(x.item)?.1.props);
        pics.insert(s.id, crate::automask::Entry { file: name, first: frame, frames: 1, width: w, height: h, ..crate::automask::Entry::default() });
        let (st, _) = self.stack_of(x.item)?;
        let list: Vec<MatteSource> = st.sources().map(|o| if o.id == s.id { MatteSource { key: Key { plate_frame: frame, ..o.key }, ..*o } } else { *o }).collect();
        let st = MatteStack::from_slice(&list);
        self.keep_stack_with(x.item, &st, &crate::editing::step_name(&x.label, tx_later!("Clean plate")), Some(pics))?;
        Ok((0, json!({"frame": frame, "size": [w, h]}).to_string()))
    }
}
