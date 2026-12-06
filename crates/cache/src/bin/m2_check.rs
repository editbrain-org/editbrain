//! M2 acceptance check: five streams play at full rate from cold cache with no dropped
//! frames, and a random frame arrives within one frame interval.

use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Result, ensure};
use cache::clip::Clip;
use cache::pool::{DecodePool, PoolConfig, Priority};
use clap::Parser;
use ingest::catalog::Catalog;
use media::frame::ColorInfo;

#[derive(Parser)]
struct Args {
    /// Library holding the test clips (scripts/m2_media.sh makes one).
    #[arg(long)]
    library: std::path::PathBuf,
    #[arg(long, default_value_t = 5)]
    streams: usize,
    #[arg(long, default_value_t = 6)]
    workers: usize,
    #[arg(long, default_value_t = 1)]
    slice_threads: usize,
    /// Frames requested ahead of the playhead on each stream.
    #[arg(long, default_value_t = 12)]
    window: i64,
    /// Time between pressing play and the first frame being due.
    #[arg(long, default_value_t = 250)]
    preroll_ms: u64,
    #[arg(long, default_value_t = 2048)]
    cache_mb: u64,
    #[arg(long, default_value_t = 200)]
    random_trials: usize,
}

/// Frame `n` decoded by the ffmpeg command line, as packed planar bytes.
fn ffmpeg_frame(c: &Clip, n: i64) -> Result<Vec<u8>> {
    // Seek to half a frame before n, so frame n is the first one kept.
    let t = (n as f64 - 0.5).max(0.0) * c.rate.den as f64 / c.rate.num as f64;
    let pix_fmt = match c.descriptor.format {
        media::frame::PixelFormat::Yuv422p8 => "yuv422p",
        media::frame::PixelFormat::Yuv422p10 => "yuv422p10le",
        media::frame::PixelFormat::Yuv444p10 => "yuv444p10le",
        f => anyhow::bail!("no reference check for {f:?}"),
    };
    let out = std::process::Command::new("ffmpeg")
        .args(["-v", "error", "-ss", &format!("{t:.6}"), "-i"])
        .arg(&c.path)
        .args(["-map", "0:v:0", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", pix_fmt, "-"])
        .output()?;
    ensure!(out.status.success(), "ffmpeg: {}", String::from_utf8_lossy(&out.stderr));
    Ok(out.stdout)
}

fn main() -> Result<()> {
    let a = Args::parse();
    let cat = Catalog::open(&a.library)?;
    let ids = cat.media_ids()?;
    ensure!(ids.len() >= a.streams, "library has {} files, need {}", ids.len(), a.streams);
    let clips: Vec<Arc<Clip>> = ids[..a.streams]
        .iter()
        .map(|&id| Ok(Arc::new(Clip::open(&cat.indexed(id)?, ColorInfo::REC709)?)))
        .collect::<Result<_>>()?;
    let rate = clips[0].rate;
    ensure!(clips.iter().all(|c| c.rate == rate), "test clips must share a frame rate");
    let frames = clips.iter().map(|c| c.frames()).min().unwrap();
    let interval = Duration::from_secs_f64(rate.den as f64 / rate.num as f64);
    println!(
        "{} streams of {}x{} {:?} at {}/{} fps, {frames} frames each; {} workers x {} slice threads",
        clips.len(),
        clips[0].descriptor.width,
        clips[0].descriptor.height,
        clips[0].descriptor.format,
        rate.num,
        rate.den,
        a.workers,
        a.slice_threads
    );

    let pool = DecodePool::new(PoolConfig {
        workers: a.workers,
        slice_threads: a.slice_threads,
        urgent_threads: a.slice_threads,
        urgent_workers: 0,
        cache_bytes: a.cache_mb << 20,
    });

    // Playback from cold cache.
    clips.iter().for_each(|c| c.evict_page_cache());
    let mut dropped = 0u64;
    let mut worst_late = Duration::ZERO;
    let start = Instant::now() + Duration::from_millis(a.preroll_ms);
    for k in 0..frames {
        for ahead in k..(k + a.window).min(frames) {
            for c in &clips {
                pool.request(c, ahead, Priority::Ahead);
            }
        }
        let due = start + interval.mul_f64(k as f64);
        if let Some(wait) = due.checked_duration_since(Instant::now()) {
            std::thread::sleep(wait);
        }
        for c in &clips {
            if pool.poll(c.id, k).is_none() {
                dropped += 1;
                let t = Instant::now();
                let _ = pool.get(c, k);
                worst_late = worst_late.max(t.elapsed());
            }
        }
    }
    let played = start.elapsed();
    let shown = frames as u64 * clips.len() as u64;
    let fps = pool.frames_decoded() as f64 / played.as_secs_f64();
    println!(
        "playback: {shown} frames in {:.1} s, {dropped} dropped{}; {fps:.0} frames decoded per second",
        played.as_secs_f64(),
        if dropped > 0 { format!(" (worst {:.1} ms late)", worst_late.as_secs_f64() * 1e3) } else { String::new() }
    );

    // Random access, each frame read from the drive.
    let mut seed = 0x2545_f491_4f6c_dd1du64;
    let mut next = move || {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        seed
    };
    let mut lat = Vec::with_capacity(a.random_trials);
    for _ in 0..a.random_trials {
        let c = &clips[(next() % clips.len() as u64) as usize];
        let n = (next() % frames as u64) as i64;
        pool.cancel_ahead();
        if pool.poll(c.id, n).is_some() {
            continue;
        }
        c.evict_page_cache();
        let t = Instant::now();
        pool.get(c, n).map_err(anyhow::Error::msg)?;
        lat.push(t.elapsed());
    }
    lat.sort();
    let ms = |d: Duration| d.as_secs_f64() * 1e3;
    let over = lat.iter().filter(|&&d| d > interval).count();
    println!(
        "random access ({} cold frames): median {:.1} ms, p99 {:.1} ms, max {:.1} ms; {over} over {:.1} ms",
        lat.len(),
        ms(lat[lat.len() / 2]),
        ms(lat[lat.len() * 99 / 100]),
        ms(*lat.last().unwrap()),
        ms(interval)
    );

    // A frame needed while it decodes as prefetch (one slice thread, below normal
    // priority) is decoded urgently as well, on every thread, and comes sooner than the
    // prefetch alone would have given it.
    let race = DecodePool::new(PoolConfig { workers: 1, slice_threads: 1, urgent_threads: 0, urgent_workers: 1, cache_bytes: 256 << 20 });
    let c = &clips[0];
    race.get(c, 0).map_err(anyhow::Error::msg)?; // decoders made, of both kinds
    race.request(c, 1, Priority::Ahead);
    race.wait_ready(c, 1, Duration::from_secs(5)).ok_or_else(|| anyhow::anyhow!("prefetch never came"))?;
    let (mut alone, mut raced, mut differ) = (Vec::new(), Vec::new(), 0);
    for k in 0..10i64 {
        let n = 2 + 2 * k;
        let t = Instant::now();
        race.request(c, n, Priority::Ahead);
        race.wait_ready(c, n, Duration::from_secs(5)).ok_or_else(|| anyhow::anyhow!("prefetch never came"))?;
        alone.push(t.elapsed());
        let m = n + 1;
        race.request(c, m, Priority::Ahead);
        let t = Instant::now();
        while !race.describe(c.id, m).starts_with("decoding as prefetch") && t.elapsed() < Duration::from_secs(1) {
            std::thread::yield_now();
        }
        let t = Instant::now();
        let f = race.get(c, m).map_err(anyhow::Error::msg)?;
        raced.push(t.elapsed());
        if f.data != pool.get(c, m).map_err(anyhow::Error::msg)?.data {
            differ += 1;
        }
    }
    alone.sort();
    raced.sort();
    let faster = ms(raced[5]) < ms(alone[5]) * 0.7;
    println!(
        "needed while decoding as prefetch: median {:.1} ms to come, {:.1} ms for prefetch alone{}; {differ} differ",
        ms(raced[5]),
        ms(alone[5]),
        if faster { "" } else { " (no sooner)" }
    );

    // Pixels match FFmpeg's own decode of the same frames, byte for byte.
    let mut mismatched = 0;
    for c in &clips {
        for n in [0, frames / 2, frames - 1] {
            let ours = pool.get(c, n).map_err(anyhow::Error::msg)?;
            let theirs = ffmpeg_frame(c, n)?;
            if ours.data != theirs {
                mismatched += 1;
                println!("frame {n} of {} differs from FFmpeg's decode", c.path.display());
            }
        }
    }
    println!("pixels: {} frames checked against FFmpeg, {mismatched} differ", clips.len() * 3);

    let pass = dropped == 0 && over == 0 && mismatched == 0 && faster && differ == 0;
    println!("{}", if pass { "M2 check: PASS" } else { "M2 check: FAIL" });
    std::process::exit(if pass { 0 } else { 1 });
}
