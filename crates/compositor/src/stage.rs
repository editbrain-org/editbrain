//! Staging buffers, so the render thread never copies frame data.
//!
//! An upload thread copies decoded frames that are about to be shown into GPU-visible
//! buffers ahead of time (`Stager::stage`). When a frame comes due the render thread
//! only records a buffer-to-texture copy, which the GPU's copy engine does
//! (`Compositor::upload_staged`). Each layer has a few slots; a slot cycles
//!
//!   Free (mapped) -> Filling -> Ready (unmapped, holds a frame) -> InFlight -> Free
//!
//! where InFlight waits for the GPU to finish copying and the buffer to map again.

use std::sync::{Arc, Mutex};

use anyhow::{Result, ensure};
use media::frame::FrameDescriptor;

use crate::Gpu;

/// wgpu needs buffer rows for texture copies aligned to this many bytes.
const ROW_ALIGN: u32 = wgpu::COPY_BYTES_PER_ROW_ALIGNMENT;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum SlotState {
    Free,
    Filling,
    Ready,
    InFlight,
}

struct Slot {
    buffer: wgpu::Buffer,
    state: SlotState,
    key: Option<(i64, i64)>,
    /// The shape of the frame it holds, and so its planes' places in the buffer: a
    /// layer's frames may be its original's or a proxy's.
    desc: Option<FrameDescriptor>,
    planes: Vec<PlaneLayout>,
}

/// One plane's place in a staging buffer.
#[derive(Clone, Copy, Debug)]
pub struct PlaneLayout {
    pub offset: u64,
    pub bytes_per_row: u32,
    pub width: u32,
    pub height: u32,
    /// Unpadded bytes per row in the decoded frame.
    pub src_row: usize,
    pub src_offset: usize,
}

pub fn plane_layouts(desc: &FrameDescriptor) -> (Vec<PlaneLayout>, u64) {
    let bps = desc.format.texel_bytes();
    let mut offset = 0u64;
    let mut src_offset = 0usize;
    let mut out = Vec::new();
    for &(dx, dy) in desc.format.planes() {
        let (w, h) = (desc.width.div_ceil(dx), desc.height.div_ceil(dy));
        let src_row = (w * bps) as usize;
        let bytes_per_row = (w * bps).div_ceil(ROW_ALIGN) * ROW_ALIGN;
        out.push(PlaneLayout { offset, bytes_per_row, width: w, height: h, src_row, src_offset });
        offset += bytes_per_row as u64 * h as u64;
        src_offset += src_row * h as usize;
    }
    (out, offset)
}

struct LayerSlots {
    /// The frame last copied to the layer's textures: needs no staging again.
    on_gpu: Option<(i64, i64)>,
    slots: Vec<Slot>,
}

fn staging_buffer(gpu: &Gpu, size: u64) -> wgpu::Buffer {
    gpu.device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("staging"),
        size,
        usage: wgpu::BufferUsages::MAP_WRITE | wgpu::BufferUsages::COPY_SRC,
        mapped_at_creation: true,
    })
}

/// Frames smaller than this (HD half and UHD quarter proxies) copy faster per byte than
/// the originals the copy speed is used to price, so they are left out of it.
pub const COPY_SPEED_MIN_BYTES: usize = 2 << 20;

#[derive(Clone, Copy, Debug, Default)]
pub struct StagerStats {
    pub staged: u64,
    pub max_stage_us: u64,
    /// Bytes copied into staging buffers, and the time it took, for the copy speed: of
    /// frames of COPY_SPEED_MIN_BYTES or more only.
    pub staged_bytes: u64,
    pub stage_us: u64,
    /// Ready frames dropped because the playhead moved on before they were shown.
    pub evicted: u64,
}

pub struct Stager {
    gpu: Arc<Gpu>,
    inner: Arc<Mutex<Inner>>,
}

struct Inner {
    layers: Vec<LayerSlots>,
    stats: StagerStats,
}

impl Stager {
    /// `slots` staging buffers per layer, each big enough for one of its frames (a slot
    /// grows if a bigger one comes, a proxy bigger than its original).
    pub fn new(gpu: Arc<Gpu>, descs: &[FrameDescriptor], slots: usize) -> Stager {
        let layers = descs
            .iter()
            .map(|d| {
                let size = plane_layouts(d).1;
                let slots = (0..slots.max(1))
                    .map(|_| Slot { buffer: staging_buffer(&gpu, size), state: SlotState::Free, key: None, desc: None, planes: Vec::new() })
                    .collect();
                LayerSlots { on_gpu: None, slots }
            })
            .collect();
        Stager { gpu, inner: Arc::new(Mutex::new(Inner { layers, stats: StagerStats::default() })) }
    }

    pub fn layer_count(&self) -> usize {
        self.inner.lock().unwrap().layers.len()
    }

    /// Whether layer `i` has `key` staged or being staged.
    pub fn has(&self, i: usize, key: (i64, i64)) -> bool {
        let g = self.inner.lock().unwrap();
        g.layers.get(i).is_some_and(|l| l.on_gpu == Some(key) || l.slots.iter().any(|s| s.key == Some(key) && matches!(s.state, SlotState::Filling | SlotState::Ready)))
    }

    /// What layer `i`'s slots hold, frame numbers and states, for an upload wait's report.
    pub fn slots_of(&self, i: usize) -> String {
        let g = self.inner.lock().unwrap();
        let Some(l) = g.layers.get(i) else { return String::new() };
        let slots: Vec<String> = l.slots.iter().map(|s| format!("{}{:?}", s.key.map(|k| k.1.to_string()).unwrap_or_else(|| "-".into()), s.state)).collect();
        format!("[{}] on the GPU {:?}", slots.join(" "), l.on_gpu.map(|k| k.1))
    }

    /// Say what layer `i`'s textures now hold when it got there some other way (copied
    /// directly, or cleared to None), so `has` never claims a frame that is gone.
    pub fn on_gpu(&self, i: usize, key: Option<(i64, i64)>) {
        if let Some(l) = self.inner.lock().unwrap().layers.get_mut(i) {
            l.on_gpu = key;
        }
    }

    /// The shape of layer `i`'s staged `key`, if it is ready.
    pub fn ready_desc(&self, i: usize, key: (i64, i64)) -> Option<FrameDescriptor> {
        let g = self.inner.lock().unwrap();
        g.layers.get(i)?.slots.iter().find(|s| s.key == Some(key) && s.state == SlotState::Ready)?.desc
    }

    /// Whether layer `i` has `key` staged and ready to copy to the GPU.
    pub fn is_ready(&self, i: usize, key: (i64, i64)) -> bool {
        let g = self.inner.lock().unwrap();
        g.layers.get(i).is_some_and(|l| l.slots.iter().any(|s| s.key == Some(key) && s.state == SlotState::Ready))
    }

    /// Whether layer `i`'s textures hold `key` or it is staged ready: showing it costs
    /// the render thread no copy of frame data.
    pub fn is_ready_or_shown(&self, i: usize, key: (i64, i64)) -> bool {
        let g = self.inner.lock().unwrap();
        g.layers.get(i).is_some_and(|l| l.on_gpu == Some(key) || l.slots.iter().any(|s| s.key == Some(key) && s.state == SlotState::Ready))
    }

    /// Copy a decoded frame into a free slot of layer `i`. Ready frames not in `keep`
    /// are released to make room. Returns false if no slot was free yet.
    pub fn stage(&self, i: usize, key: (i64, i64), desc: &FrameDescriptor, data: &[u8], keep: &[(i64, i64)]) -> Result<bool> {
        let t0 = std::time::Instant::now();
        let mut release = None;
        let picked = {
            let mut g = self.inner.lock().unwrap();
            let inner = &mut *g;
            let Some(l) = inner.layers.get_mut(i) else { return Ok(false) };
            if l.slots.iter().any(|s| s.key == Some(key) && matches!(s.state, SlotState::Filling | SlotState::Ready)) {
                return Ok(true);
            }
            match l.slots.iter().position(|s| s.state == SlotState::Free) {
                Some(f) => {
                    let s = &mut l.slots[f];
                    let (planes, size) = plane_layouts(desc);
                    if s.buffer.size() < size {
                        s.buffer = staging_buffer(&self.gpu, size);
                    }
                    s.state = SlotState::Filling;
                    s.key = Some(key);
                    s.desc = Some(*desc);
                    s.planes = planes.clone();
                    Some((s.buffer.clone(), planes))
                }
                None => {
                    // Release a ready frame nobody wants any more, else the one wanted
                    // last, if after this one: free once remapped. Frames decoded out of
                    // order can fill every slot with later ones, and the soonest would
                    // wait for the GPU to give back the one shown last (seen in reversals).
                    let wanted = |k: Option<(i64, i64)>| k.and_then(|k| keep.iter().position(|&x| x == k)).unwrap_or(usize::MAX);
                    let mine = wanted(Some(key));
                    let pick = l
                        .slots
                        .iter()
                        .enumerate()
                        .filter(|(_, s)| s.state == SlotState::Ready && wanted(s.key) > mine)
                        .max_by_key(|(_, s)| wanted(s.key))
                        .map(|(n, _)| n);
                    if let Some(s) = pick.map(|n| &mut l.slots[n]) {
                        s.state = SlotState::InFlight;
                        s.key = None;
                        inner.stats.evicted += 1;
                        release = Some(s.buffer.clone());
                    }
                    None
                }
            }
        };
        // Map callbacks take the lock, so never ask for one while holding it.
        if let Some(b) = release {
            remap(&self.inner, i, &b);
        }
        let Some((buffer, planes)) = picked else { return Ok(false) };
        {
            let mut view = buffer.slice(..).get_mapped_range_mut().map_err(|e| anyhow::anyhow!("staging buffer not mapped: {e:?}"))?;
            for p in &planes {
                ensure!(p.src_offset + p.src_row * p.height as usize <= data.len(), "frame data is too short for its planes");
                if p.bytes_per_row as usize == p.src_row {
                    let n = p.src_row * p.height as usize;
                    view.slice(p.offset as usize..p.offset as usize + n).copy_from_slice(&data[p.src_offset..p.src_offset + n]);
                } else {
                    for y in 0..p.height as usize {
                        let d = p.offset as usize + y * p.bytes_per_row as usize;
                        let s = p.src_offset + y * p.src_row;
                        view.slice(d..d + p.src_row).copy_from_slice(&data[s..s + p.src_row]);
                    }
                }
            }
        }
        buffer.unmap();
        let mut g = self.inner.lock().unwrap();
        if let Some(s) = g.layers.get_mut(i).and_then(|l| l.slots.iter_mut().find(|s| s.key == Some(key) && s.state == SlotState::Filling)) {
            s.state = SlotState::Ready;
        }
        let us = t0.elapsed().as_micros() as u64;
        g.stats.staged += 1;
        g.stats.max_stage_us = g.stats.max_stage_us.max(us);
        if data.len() >= COPY_SPEED_MIN_BYTES {
            g.stats.staged_bytes += data.len() as u64;
            g.stats.stage_us += us;
        }
        Ok(true)
    }

    /// Record copies of layer `i`'s staged `key` into `planes` and mark the slot in
    /// flight. Returns false if the frame isn't staged.
    pub fn copy_into(&self, enc: &mut wgpu::CommandEncoder, i: usize, key: (i64, i64), planes: &[wgpu::Texture]) -> Option<wgpu::Buffer> {
        let mut g = self.inner.lock().unwrap();
        let l = g.layers.get_mut(i)?;
        let s = l.slots.iter_mut().find(|s| s.key == Some(key) && s.state == SlotState::Ready)?;
        let layouts = s.planes.clone();
        for (tex, p) in planes.iter().zip(&layouts) {
            enc.copy_buffer_to_texture(
                wgpu::TexelCopyBufferInfo {
                    buffer: &s.buffer,
                    layout: wgpu::TexelCopyBufferLayout { offset: p.offset, bytes_per_row: Some(p.bytes_per_row), rows_per_image: Some(p.height) },
                },
                wgpu::TexelCopyTextureInfo { texture: tex, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
                wgpu::Extent3d { width: p.width, height: p.height, depth_or_array_layers: 1 },
            );
        }
        s.state = SlotState::InFlight;
        s.key = None;
        let b = s.buffer.clone();
        l.on_gpu = Some(key);
        Some(b)
    }

    /// After the copy recorded by `copy_into` is submitted: map the buffer again, and
    /// free the slot when that completes.
    pub fn release(&self, i: usize, buffer: &wgpu::Buffer) {
        remap(&self.inner, i, buffer);
    }

    /// `poll`, when layer `i` has a buffer it is waiting to get back; nothing otherwise.
    /// A poll takes the device's locks, which the render thread's submit and its asking
    /// for a buffer back wait for: eight upload threads polling each millisecond, one of
    /// them now and then taken off its CPU with a lock held, kept the render thread
    /// milliseconds at a time, and a refresh was missed.
    pub fn poll_for(&self, i: usize) {
        let waiting = self.inner.lock().unwrap().layers.get(i).is_some_and(|l| l.slots.iter().any(|s| s.state == SlotState::InFlight));
        if waiting {
            self.poll();
        }
    }

    /// Let wgpu run finished map callbacks. Call regularly from the upload thread.
    pub fn poll(&self) {
        // wgpu panics on polling a lost device, and the poll that finds the loss panics
        // too (the device was lost under it); the maps on it are gone with it either way.
        if !self.gpu.lost() {
            let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.gpu.device.poll(wgpu::PollType::Poll)));
        }
    }

    pub fn stats(&self) -> StagerStats {
        self.inner.lock().unwrap().stats
    }

    pub fn reset_stats(&self) {
        self.inner.lock().unwrap().stats = StagerStats::default();
    }
}

fn remap(inner: &Arc<Mutex<Inner>>, layer: usize, buffer: &wgpu::Buffer) {
    let inner = inner.clone();
    let b = buffer.clone();
    buffer.slice(..).map_async(wgpu::MapMode::Write, move |r| {
        if r.is_ok() {
            let mut g = inner.lock().unwrap();
            if let Some(s) = g.layers.get_mut(layer).and_then(|l| l.slots.iter_mut().find(|s| s.buffer == b)) {
                s.state = SlotState::Free;
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use media::frame::{ColorInfo, PixelFormat};

    /// Every slot full of later frames (decoded out of order), and one in flight: the
    /// soonest frame still gets a slot in a pass or two, the latest-wanted one giving
    /// way, rather than waiting for the GPU to give back the one in flight.
    #[test]
    fn the_soonest_frame_takes_the_slot_of_the_one_wanted_last() {
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: 64, height: 16, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let data = vec![100u8; 64 * 16 * 2];
        let st = Stager::new(gpu, &[desc], 4);
        let keep: Vec<(i64, i64)> = (1..=4).map(|n| (1, n)).collect();
        for n in 2..=4 {
            assert!(st.stage(0, (1, n), &desc, &data, &keep).unwrap(), "frame {n} staged");
        }
        // The fourth slot holds the frame shown last, in flight.
        assert!(st.stage(0, (1, 0), &desc, &data, &[(1, 0)]).unwrap());
        {
            let mut g = st.inner.lock().unwrap();
            let s = g.layers[0].slots.iter_mut().find(|s| s.key == Some((1, 0))).unwrap();
            s.state = SlotState::InFlight;
            s.key = None;
        }
        let mut got = false;
        for _ in 0..50 {
            if st.stage(0, (1, 1), &desc, &data, &keep).unwrap() {
                got = true;
                break;
            }
            st.poll();
            std::thread::sleep(std::time::Duration::from_millis(1));
        }
        assert!(got && st.is_ready(0, (1, 1)), "the soonest frame was staged");
        assert!(!st.is_ready(0, (1, 4)) && st.is_ready(0, (1, 2)) && st.is_ready(0, (1, 3)), "the one wanted last gave way, the others kept");
    }
}
