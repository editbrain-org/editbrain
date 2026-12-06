//! Decode cost per frame: each file in a library, at several slice-thread counts, warm
//! (packet already in RAM) and cold (page cache dropped first).

use std::time::Instant;

use anyhow::Result;
use cache::clip::Clip;
use clap::Parser;
use decode::DnxhrDecoder;
use ingest::catalog::Catalog;
use media::codec::{Decoder, Packet, ResolutionLevel};
use media::frame::ColorInfo;

#[derive(Parser)]
struct Args {
    #[arg(long)]
    library: std::path::PathBuf,
    #[arg(long, default_value = "1,2,4,8")]
    threads: String,
    #[arg(long, default_value_t = 24)]
    frames: i64,
}

fn main() -> Result<()> {
    let a = Args::parse();
    let cat = Catalog::open(&a.library)?;
    for id in cat.media_ids()? {
        let ix = cat.indexed(id)?;
        let clip = Clip::open(&ix, ColorInfo::from_codes(ix.color))?;
        let name = ix.path.file_name().unwrap().to_string_lossy().to_string();
        let mut packet = Vec::new();
        let mut data = vec![0u8; clip.descriptor.bytes() as usize];
        // Cold read of one packet.
        clip.evict_page_cache();
        let t = Instant::now();
        clip.read(clip.frames() / 3, &mut packet)?;
        let cold_read = t.elapsed().as_secs_f64() * 1e3;
        let mut line = format!("{name:12} {}x{} {:>5.2} MB/frame, cold read {cold_read:5.2} ms;", clip.descriptor.width, clip.descriptor.height, packet.len() as f64 / 1e6);
        for th in a.threads.split(',').map(|s| s.parse::<usize>().unwrap()) {
            let mut dec = DnxhrDecoder::new(clip.descriptor, th)?;
            let mut worst: f64 = 0.0;
            let mut sum = 0.0;
            for k in 0..a.frames {
                let n = (k * 97) % clip.frames();
                clip.read(n, &mut packet)?;
                let t = Instant::now();
                dec.decode(Packet { frame: n, data: &packet }, ResolutionLevel::FULL, &mut data)?;
                let ms = t.elapsed().as_secs_f64() * 1e3;
                if k > 0 {
                    worst = worst.max(ms);
                    sum += ms;
                }
            }
            line += &format!("  {th}t {:5.1}/{:5.1} ms", sum / (a.frames - 1) as f64, worst);
        }
        println!("{line}");
    }
    Ok(())
}
