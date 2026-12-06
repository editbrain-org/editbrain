//! Cost of creating a decoder and of its first decode, by thread count.
use std::time::Instant;

use cache::clip::Clip;
use decode::DnxhrDecoder;
use ingest::catalog::Catalog;
use media::codec::{Decoder, Packet, ResolutionLevel};
use media::frame::ColorInfo;

fn main() -> anyhow::Result<()> {
    let lib = std::env::args().nth(1).expect("library");
    let cat = Catalog::open(std::path::Path::new(&lib))?;
    for id in cat.media_ids()?.into_iter().take(1).chain(cat.media_ids()?.into_iter().last()) {
        let ix = cat.indexed(id)?;
        let clip = Clip::open(&ix, ColorInfo::from_codes(ix.color))?;
        let mut packet = Vec::new();
        clip.read(100, &mut packet)?;
        let mut data = vec![0u8; clip.descriptor.bytes() as usize];
        for th in [1usize, 2, 4, 8] {
            let t = Instant::now();
            let mut d = DnxhrDecoder::new(clip.descriptor, th)?;
            let made = t.elapsed();
            let t = Instant::now();
            d.decode(Packet { frame: 100, data: &packet }, ResolutionLevel::FULL, &mut data)?;
            let first = t.elapsed();
            let t = Instant::now();
            d.decode(Packet { frame: 100, data: &packet }, ResolutionLevel::FULL, &mut data)?;
            let second = t.elapsed();
            println!("{} {th} threads: create {:.2} ms, first decode {:.1} ms, second {:.1} ms", ix.path.file_name().unwrap().to_string_lossy(), made.as_secs_f64() * 1e3, first.as_secs_f64() * 1e3, second.as_secs_f64() * 1e3);
        }
    }
    Ok(())
}
