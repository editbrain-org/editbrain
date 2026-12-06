//! The shim over FFmpeg's libavformat, libavcodec and libswscale (shim/lg_decode.c), built
//! and linked as the engine's decoder is (crates/decode/build.rs): from $FFMPEG_DIR, else on
//! Windows the build winget installs, else pkg-config.

use std::path::{Path, PathBuf};

const LIBS: [&str; 4] = ["avformat", "avcodec", "swscale", "avutil"];

fn main() {
    let includes = match ffmpeg_dir() {
        Some(dir) => from_dir(&dir),
        None => from_pkg_config(),
    };
    let mut build = cc::Build::new();
    build.file("shim/lg_decode.c").warnings(true).opt_level(2);
    for path in &includes {
        build.include(path);
    }
    build.compile("lg_decode");
    println!("cargo:rerun-if-changed=shim/lg_decode.c");
    println!("cargo:rerun-if-env-changed=FFMPEG_DIR");
}

fn from_pkg_config() -> Vec<PathBuf> {
    let mut includes = Vec::new();
    for lib in LIBS {
        let found = pkg_config::probe_library(&format!("lib{lib}")).unwrap_or_else(|e| panic!("lib{lib} development files ({e}): sudo apt install libavformat-dev libavcodec-dev libswscale-dev libavutil-dev (on Windows, FFMPEG_DIR: see docs/windows.md)"));
        includes.extend(found.include_paths);
    }
    includes
}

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

/// Links the libraries from `dir`; the decode crate puts their DLLs beside the programs.
fn from_dir(dir: &Path) -> Vec<PathBuf> {
    println!("cargo:rustc-link-search=native={}", dir.join("lib").display());
    for lib in LIBS {
        println!("cargo:rustc-link-lib=dylib={lib}");
    }
    vec![dir.join("include")]
}
