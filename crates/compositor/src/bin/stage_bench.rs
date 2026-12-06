//! How fast frame data can be copied into a mapped staging buffer, against plain RAM.
use std::time::Instant;

use compositor::Gpu;

fn main() -> anyhow::Result<()> {
    let gpu = Gpu::new()?;
    let size = 3840 * 2160 * 4; // one UHD 10-bit 4:2:2 frame
    let src: Vec<u8> = (0..size).map(|i| (i * 7) as u8).collect();
    let mut ram = vec![0u8; size];
    for _ in 0..3 {
        let t = Instant::now();
        ram.copy_from_slice(&src);
        println!("RAM to RAM: {:.1} ms ({:.1} GB/s)", t.elapsed().as_secs_f64() * 1e3, size as f64 / t.elapsed().as_secs_f64() / 1e9);
    }
    let buf = gpu.device.create_buffer(&wgpu::BufferDescriptor {
        label: None,
        size: size as u64,
        usage: wgpu::BufferUsages::MAP_WRITE | wgpu::BufferUsages::COPY_SRC,
        mapped_at_creation: true,
    });
    for round in 0..4 {
        {
            let mut v = buf.slice(..).get_mapped_range_mut().unwrap();
            let t = Instant::now();
            v.copy_from_slice(&src);
            println!("RAM to staging (round {round}): {:.1} ms ({:.1} GB/s)", t.elapsed().as_secs_f64() * 1e3, size as f64 / t.elapsed().as_secs_f64() / 1e9);
        }
        buf.unmap();
        buf.slice(..).map_async(wgpu::MapMode::Write, |_| {});
        gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None })?;
    }
    Ok(())
}
