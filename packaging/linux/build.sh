#!/usr/bin/env bash
# Run in the build container by scripts/make_release.py: the release's programs built
# against the FFmpeg it carries. /src is the source (read only), /target cargo's build
# folder, /cache the release cache (Rust and cargo's downloads live there between
# builds), /ffmpeg the FFmpeg build (include/, lib/). RUST is the toolchain's version.
set -euo pipefail
export HOME=/cache/home RUSTUP_HOME=/cache/rustup CARGO_HOME=/cache/cargo
mkdir -p "$HOME"
if [ ! -x "$CARGO_HOME/bin/rustup" ]; then
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path --profile minimal --default-toolchain none
fi
export PATH=$CARGO_HOME/bin:$PATH
rustup toolchain install "$RUST" --profile minimal >/dev/null
export CARGO_TARGET_DIR=/target FFMPEG_DIR=/ffmpeg LD_LIBRARY_PATH=/ffmpeg/lib
# The programs look for their libraries in the release's lib folder, beside bin: as an
# RPATH (the older tag), which also finds what those libraries need in turn (FFmpeg's
# ask for one another, and a RUNPATH is not used for that).
export RUSTFLAGS='-C link-arg=-Wl,--disable-new-dtags,-rpath,$ORIGIN/../lib'
cd /src
cargo +"$RUST" build --release --locked --bin editbrain-engine --bin editbrain-ingest --bin editbrain-ofxhost --bin editbrain-plughost --bin editbrain-lghelper
cargo +"$RUST" build --release --locked -p viewer
# The libraries the plugin host needs that a machine may not have (LV2's).
rm -rf /target/release/carried /target/release/carried-qt
mkdir -p /target/release/carried /target/release/carried-qt
ldd /target/release/editbrain-plughost | awk '$3 ~ /lib(lilv|serd|sord|sratom|zix)/ {print $3}' | xargs -r cp -Lt /target/release/carried
# And those Qt's X11 plugin needs that a desktop without Qt programs may not have. Not
# libxkbcommon-x11: it has to be the one that came with the machine's libxkbcommon (an
# older one beside a newer libxkbcommon crashes Qt as it starts), and desktops have it.
for lib in xcb-cursor xcb-icccm xcb-image xcb-keysyms xcb-render-util xcb-util xcb-xkb xcb-shape xcb-xinerama; do
    cp -L /usr/lib/x86_64-linux-gnu/lib$lib.so.[0-9] /target/release/carried-qt/
done
# Each carried library's license: its Debian package's copyright file.
rm -rf /target/release/carried-licenses
mkdir -p /target/release/carried-licenses
for f in /target/release/carried/* /target/release/carried-qt/*; do
    name=$(basename "$f")
    pkg=$(dpkg -S "/usr/lib/x86_64-linux-gnu/$name" 2>/dev/null || dpkg -S "/lib/x86_64-linux-gnu/$name")
    pkg=${pkg%%:*}
    cp "/usr/share/doc/$pkg/copyright" "/target/release/carried-licenses/$pkg.txt"
done
