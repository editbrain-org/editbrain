use std::path::{Path, PathBuf};

fn main() {
    let includes = match ffmpeg_dir() {
        Some(dir) => from_dir(&dir),
        None => from_pkg_config(),
    };
    let mut build = cc::Build::new();
    build.file("shim/eb_decode.c").warnings(true).opt_level(2);
    for path in &includes {
        build.include(path);
    }
    build.compile("eb_decode");
    println!("cargo:rerun-if-changed=shim/eb_decode.c");
    println!("cargo:rerun-if-env-changed=FFMPEG_DIR");
}

fn from_pkg_config() -> Vec<PathBuf> {
    let avcodec = pkg_config::Config::new()
        .atleast_version("60")
        .probe("libavcodec")
        .expect("libavcodec development files: sudo apt install libavcodec-dev libavutil-dev (on Windows, FFMPEG_DIR: see docs/windows.md)");
    let avutil = pkg_config::probe_library("libavutil").expect("libavutil development files");
    avcodec.include_paths.into_iter().chain(avutil.include_paths).collect()
}

/// An FFmpeg build laid out as include/, lib/ and bin/ (FFmpeg's own shared builds for
/// Windows): $FFMPEG_DIR, else on Windows the one winget installs (Gyan.FFmpeg.Shared).
fn ffmpeg_dir() -> Option<PathBuf> {
    if let Some(dir) = std::env::var_os("FFMPEG_DIR") {
        return Some(dir.into());
    }
    if std::env::var("CARGO_CFG_WINDOWS").is_err() {
        return None;
    }
    let packages = PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join("Microsoft/WinGet/Packages");
    let package = std::fs::read_dir(packages).ok()?.flatten().map(|e| e.path()).find(|p| {
        p.file_name().is_some_and(|n| n.to_string_lossy().starts_with("Gyan.FFmpeg.Shared"))
    })?;
    std::fs::read_dir(package).ok()?.flatten().map(|e| e.path()).find(|p| p.join("include/libavcodec").is_dir())
}

/// Links avcodec and avutil from `dir`, and puts their DLLs (and those they need) beside
/// the programs, where Windows looks for them first, with ffmpeg and ffprobe, which the
/// engine runs by name (found there first too).
fn from_dir(dir: &Path) -> Vec<PathBuf> {
    println!("cargo:rustc-link-search=native={}", dir.join("lib").display());
    println!("cargo:rustc-link-lib=dylib=avcodec");
    println!("cargo:rustc-link-lib=dylib=avutil");
    // OUT_DIR is target/<profile>/build/decode-<hash>/out.
    let out = PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    if let (Some(profile), Ok(bins)) = (out.ancestors().nth(3), std::fs::read_dir(dir.join("bin"))) {
        let wanted = |p: &PathBuf| {
            p.extension().is_some_and(|x| x == "dll") || ["ffmpeg.exe", "ffprobe.exe"].iter().any(|n| p.file_name().is_some_and(|f| f == *n))
        };
        for dll in bins.flatten().map(|e| e.path()).filter(wanted) {
            let to = profile.join(dll.file_name().unwrap());
            if !to.exists() {
                let _ = std::fs::copy(&dll, &to);
            }
            let _ = std::fs::copy(&dll, profile.join("deps").join(dll.file_name().unwrap()));
        }
    }
    // macOS: where this FFmpeg is, said beside the programs (ffmpeg-dir), so the launcher
    // and the check runner put its bin first on the PATH: the engine runs ffmpeg and ffprobe
    // by name, and macOS does not look in a program's own folder first as Windows does.
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos")
        && let Some(profile) = out.ancestors().find(|p| p.file_name().is_some_and(|n| n == "build")).and_then(|p| p.parent())
    {
        let _ = std::fs::write(profile.join("ffmpeg-dir"), format!("{}\n", dir.display()));
    }
    vec![dir.join("include")]
}
