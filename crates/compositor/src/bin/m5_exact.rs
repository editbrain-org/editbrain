//! Is each working space exact for each source bit depth? Synthetic frames covering
//! every code value go through the GPU at 1:1 and are compared, pixel by pixel, with a
//! double-precision reference. "Exact" means every output is within half a source code
//! value of the reference, so the source code can be recovered from the working space.

use std::sync::Arc;

use anyhow::Result;
use compositor::layer::{is_gbr, normalization, ycbcr_matrix};
use compositor::{Compositor, Gpu, LayerSpec, Placement, WorkingSpace};
use media::frame::{ColorInfo, FrameDescriptor, PixelFormat};

const W: u32 = 1024;
const H: u32 = 64;

/// A frame whose planes walk through the codes in different orders.
fn synth(format: PixelFormat) -> (FrameDescriptor, Vec<u16>) {
    let bits = format.bit_depth() as u32;
    let max = (1u32 << bits) - 1;
    let full = is_gbr(format);
    let (lo, hi, clo, chi) = if full { (0, max, 0, max) } else {
        let k = 1 << (bits - 8);
        (16 * k, 235 * k, 16 * k, 240 * k)
    };
    let mut data = Vec::new();
    for (p, &(dx, dy)) in format.planes().iter().enumerate() {
        let (w, h) = (W / dx, H / dy);
        let (a, b) = if p == 0 { (lo, hi) } else { (clo, chi) };
        let span = b - a + 1;
        for y in 0..h {
            for x in 0..w {
                let i = y * w + x;
                let v = a + (i * [1, 7, 13][p] + y * 31 * p as u32) % span;
                data.push(v as u16);
            }
        }
    }
    let color = ColorInfo { primaries: 1, transfer: 1, matrix: if full { 0 } else { 1 }, full_range: full };
    (FrameDescriptor { width: W, height: H, format, color }, data)
}

fn bytes(format: PixelFormat, data: &[u16]) -> Vec<u8> {
    if format.sample_bytes() == 1 { data.iter().map(|&v| v as u8).collect() } else { data.iter().flat_map(|v| v.to_le_bytes()).collect() }
}

/// Reference R'G'B' for pixel (x, y), mirroring the shader's sampling: chroma co-sited
/// with even luma samples, odd positions halfway between neighbors.
fn reference(desc: &FrameDescriptor, data: &[u16], x: u32, y: u32) -> [f64; 3] {
    let f = desc.format;
    let planes = f.planes();
    let mut offsets = vec![0usize];
    for &(dx, dy) in planes {
        offsets.push(offsets.last().unwrap() + ((W / dx) * (H / dy)) as usize);
    }
    let get = |p: usize, x: u32, y: u32| -> f64 {
        let (dx, dy) = planes[p];
        let w = W / dx;
        let fx = x as f64 / dx as f64;
        let fy = y as f64 / dy as f64;
        let x0 = fx.floor() as u32;
        let y0 = fy.floor() as u32;
        let x1 = (x0 + 1).min(w - 1);
        let y1 = (y0 + 1).min(H / dy - 1);
        let at = |x: u32, y: u32| data[offsets[p] + (y * w + x) as usize] as f64;
        let (tx, ty) = (fx - x0 as f64, fy - y0 as f64);
        let top = at(x0, y0) * (1.0 - tx) + at(x1, y0) * tx;
        let bottom = at(x0, y1) * (1.0 - tx) + at(x1, y1) * tx;
        top * (1.0 - ty) + bottom * ty
    };
    let bits = f.bit_depth() as u32;
    let (yo, ys, co, cs) = normalization(bits, desc.color.full_range);
    if is_gbr(f) {
        let n = |v: f64| (v - yo) / ys;
        return [n(get(2, x, y)), n(get(0, x, y)), n(get(1, x, y))];
    }
    let v = [(get(0, x, y) - yo) / ys, (get(1, x, y) - co) / cs, (get(2, x, y) - co) / cs];
    ycbcr_matrix(0.2126, 0.0722).map(|r| r[0] * v[0] + r[1] * v[1] + r[2] * v[2])
}

fn main() -> Result<()> {
    let gpu = Arc::new(Gpu::new()?);
    println!("GPU: {}", gpu.name());
    let formats = [PixelFormat::Yuv422p8, PixelFormat::Yuv422p10, PixelFormat::Yuv422p12, PixelFormat::Yuv444p10, PixelFormat::Yuv444p12, PixelFormat::Gbrp10, PixelFormat::Gbrp12];
    println!("{:<10} {:>6} {:>22} {:>22}", "format", "bits", "half: max error, exact", "full: max error, exact");
    let mut surprises = Vec::new();
    for f in formats {
        let (desc, data) = synth(f);
        let raw = bytes(f, &data);
        let bits = f.bit_depth() as u32;
        // One source code value, in normalized units: the luma step (or the full-range step).
        let (_, ys, _, _) = normalization(bits, desc.color.full_range);
        let mut row = format!("{:<10} {:>6}", format!("{f:?}"), bits);
        for space in [WorkingSpace::Half, WorkingSpace::Full] {
            let mut c = Compositor::new(gpu.clone(), (W, H), space)?;
            c.set_layers(&[LayerSpec::plain(desc, Placement::OneToOne)])?;
            c.upload(0, (1, 0), &desc, &raw)?;
            c.composite();
            let px = c.read_pixels(0, 0, W, H)?;
            let mut worst = 0f64;
            for y in 0..H {
                for x in 0..W {
                    let r = reference(&desc, &data, x, y);
                    let g = px[(y * W + x) as usize];
                    for k in 0..3 {
                        worst = worst.max((g[k] as f64 - r[k]).abs() * ys);
                    }
                }
            }
            let exact = worst < 0.5;
            row += &format!(" {:>16.4} {:>5}", worst, if exact { "yes" } else { "no" });
            let expected = space == WorkingSpace::Full || bits <= 10;
            if exact != expected {
                surprises.push(format!("{f:?} in {}: max error {worst:.4} code values", space.name()));
            }
        }
        println!("{row}");
    }
    if surprises.is_empty() {
        println!("as the plan says: half is exact up to 10 bits, full is exact for all");
        Ok(())
    } else {
        for s in &surprises {
            println!("UNEXPECTED: {s}");
        }
        std::process::exit(1);
    }
}
