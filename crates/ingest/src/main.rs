use std::path::{Path, PathBuf};

use anyhow::Result;
use clap::{Parser, Subcommand};
use ingest::catalog::Catalog;
use ingest::proxy::{self, Spec};

/// Ingest camera files into an editbrain media library.
#[derive(Parser)]
#[command(name = "editbrain-ingest")]
struct Cli {
    /// Library folder: holds catalog.db and media/.
    #[arg(long, env = "EDITBRAIN_LIBRARY")]
    library: PathBuf,
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Queue files, or every file under a folder.
    Add { paths: Vec<PathBuf> },
    /// Process the queue until it's empty. Safe to interrupt and run again.
    Run {
        #[arg(long, default_value_t = 2)]
        workers: usize,
    },
    /// List every job and its result.
    Status,
    /// Run the validation gate on one file without cataloging it.
    Validate { file: PathBuf },
    /// Make waveform peaks for the clips given (every clip if none) that have none of
    /// their file as it is now.
    Peaks { ids: Vec<i64> },
    /// Make, list and remove proxies: smaller copies of clips, kept with them.
    #[command(subcommand)]
    Proxy(ProxyCmd),
}

#[derive(Subcommand)]
enum ProxyCmd {
    /// Make the missing chunks of each spec for the clips given (every clip if none).
    Make {
        ids: Vec<i64>,
        /// size[-profile]: full, half, quarter, eighth; lb, sq, hq, hqx, 444 (default lb).
        /// Several are made in one pass. Default: half.
        #[arg(long = "spec")]
        specs: Vec<Spec>,
        /// Only the chunks covering parent frames [from, to).
        #[arg(long, default_value_t = 0)]
        from: i64,
        #[arg(long)]
        to: Option<i64>,
        #[arg(long, default_value_t = 4)]
        threads: usize,
    },
    /// What proxies each clip has (every clip if none given).
    List { ids: Vec<i64> },
    /// Remove a clip's proxies, of one spec or all of them.
    Remove {
        ids: Vec<i64>,
        #[arg(long)]
        spec: Option<Spec>,
    },
    /// Look at each clip's file as it is now; remove the proxies of any whose content changed.
    Check { ids: Vec<i64> },
}

fn peaks_cmd(library: &Path, ids: Vec<i64>) -> Result<()> {
    let cat = Catalog::open(library)?;
    for id in ids_or_all(&cat, ids)? {
        let path = cat.indexed(id)?.path;
        let t0 = std::time::Instant::now();
        let (p, made) = ingest::peaks::ensure(library, id, &path)?;
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        match p {
            None => println!("{id:5}  {name}: no sound"),
            Some(p) if made => println!("{id:5}  {name}: {} tracks made in {:.1}s", p.tracks(), t0.elapsed().as_secs_f64()),
            Some(p) => println!("{id:5}  {name}: {} tracks, up to date", p.tracks()),
        }
    }
    Ok(())
}

fn ids_or_all(cat: &Catalog, ids: Vec<i64>) -> Result<Vec<i64>> {
    if ids.is_empty() { cat.media_ids() } else { Ok(ids) }
}

fn proxy_cmd(library: &Path, cmd: ProxyCmd) -> Result<()> {
    let cat = Catalog::open(library)?;
    cat.ensure_proxies()?;
    match cmd {
        ProxyCmd::Make { ids, specs, from, to, threads } => {
            let specs = if specs.is_empty() { vec![Spec::default()] } else { specs };
            for id in ids_or_all(&cat, ids)? {
                cat.check_parent(library, id)?;
                let ix = cat.indexed(id)?;
                let total = ix.offsets.len() as i64;
                let fps = ix.rate.0 as f64 / ix.rate.1 as f64;
                let (mut frames, mut secs) = (0, 0.0);
                for start in proxy::chunk_starts(from.max(0), to.unwrap_or(total).min(total)) {
                    if let Some(m) = proxy::make_chunk(&cat, library, id, start, &specs, threads, None)? {
                        frames += m.frames;
                        secs += m.seconds;
                    }
                }
                let name = ix.path.file_name().unwrap_or_default().to_string_lossy().into_owned();
                if frames > 0 {
                    println!("{id:>5}  {name}: {frames} frames of {} in {secs:.1} s, {:.2}x real time", specs.iter().map(|s| s.to_string()).collect::<Vec<_>>().join(" + "), frames as f64 / fps / secs);
                } else {
                    println!("{id:>5}  {name}: nothing to make");
                }
            }
        }
        ProxyCmd::List { ids } => {
            for id in ids_or_all(&cat, ids)? {
                let total = cat.indexed(id)?.offsets.len() as i64;
                let mut by: std::collections::BTreeMap<Spec, (i64, u64)> = Default::default();
                for c in cat.chunks(id)? {
                    let e = by.entry(c.spec).or_default();
                    e.0 += c.frames;
                    e.1 += c.bytes;
                }
                let line: Vec<String> = by.iter().map(|(s, (f, b))| format!("{s} {:.0}% ({} MB)", 100.0 * *f as f64 / total as f64, b / 1_000_000)).collect();
                println!("{id:>5}  {}", if line.is_empty() { "none".into() } else { line.join(", ") });
            }
        }
        ProxyCmd::Remove { ids, spec } => {
            for id in ids_or_all(&cat, ids)? {
                println!("{id:>5}  removed {} chunks", cat.remove_proxies(library, id, spec)?);
            }
        }
        ProxyCmd::Check { ids } => {
            for id in ids_or_all(&cat, ids)? {
                match cat.check_parent(library, id) {
                    Ok(0) => println!("{id:>5}  unchanged"),
                    Ok(n) => println!("{id:>5}  changed: removed {n} stale chunks"),
                    Err(e) => println!("{id:>5}  {e:#}"),
                }
            }
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    // Before anything else: this program started as a helper's first stage becomes it (its
    // FFmpeg and raw tools are helpers), and the thread they are started from is made here.
    platform::process::helper_stage();
    let done = run();
    // A part on shared storage is worked on here: put back what changed before going.
    ingest::catalog::publish_all();
    done
}

fn run() -> Result<()> {
    let cli = Cli::parse();
    std::fs::create_dir_all(&cli.library)?;
    let library = platform::paths::canonical(&cli.library)?;
    match cli.cmd {
        Cmd::Add { paths } => {
            let cat = Catalog::open(&library)?;
            let mut files = Vec::new();
            for p in paths {
                ingest::worker::collect(&platform::paths::canonical(&p)?, &library, &mut files)?;
            }
            let added = files.iter().map(|f| cat.enqueue(f)).filter(|r| matches!(r, Ok(true))).count();
            println!("queued {added} new file(s), {} already in the catalog", files.len() - added);
        }
        Cmd::Run { workers } => ingest::worker::run(&library, workers.max(1))?,
        Cmd::Status => {
            for j in Catalog::open(&library)?.jobs()? {
                let name = Path::new(&j.source).file_name().unwrap_or_default().to_string_lossy().into_owned();
                let secs = j.seconds.map(|s| format!("{s:.1}s")).unwrap_or_default();
                println!("{:>5}  {:<9} {secs:>7}  {name}  {}", j.id, j.state, j.note.unwrap_or_default());
            }
        }
        Cmd::Peaks { ids } => peaks_cmd(&library, ids)?,
        Cmd::Proxy(p) => proxy_cmd(&library, p)?,
        Cmd::Validate { file } => {
            if ingest::probe::probe(&file)?.video.is_none() {
                let v = ingest::validate::validate_sound(&file)?;
                println!("valid: sound only, {} samples, {} audio tracks", v.samples, v.probe.audio.len());
                return Ok(());
            }
            let v = ingest::validate::validate(&file, None)?;
            println!("valid: {} frames at {}/{} fps, {} audio tracks", v.index.offsets.len(), v.rate.num, v.rate.den, v.probe.audio.len());
        }
    }
    Ok(())
}
