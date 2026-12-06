#!/usr/bin/env bash
# FFmpeg 9.0.2 for building editbrain on macOS (Apple silicon): the version the Linux and
# Windows releases carry, built from FFmpeg's own release tarball, its signature checked
# against FFmpeg's release key, as shared libraries, into a folder of its own.
#
#   packaging/macos/ffmpeg.sh <work folder> <install folder>
#
# Then build with that folder as FFMPEG_DIR (crates/decode and crates/lghelper link it from
# there, as on Windows) and its bin/ first on the PATH, where the engine and the tests find
# ffmpeg and ffprobe by name:
#
#   FFMPEG_DIR=<install folder> PATH=<install folder>/bin:$PATH cargo build --release
#
# The options are those of the releases' build (BtbN's gpl-shared) that macOS has, with
# VideoToolbox and AudioToolbox added. Left out: what is Linux's or Windows' (VA-API, DRM,
# XCB and Xlib, PulseAudio, CUDA and NVENC, AMF, oneVPL, OpenCL, Schannel), Vulkan and
# libplacebo (no Vulkan on macOS), chromaprint (Homebrew's builds against its own FFmpeg),
# AviSynth, VapourSynth and LV2, and the libraries Homebrew doesn't have (davs2, xavs2,
# liboapv, lcevc_dec). Its codec libraries are Homebrew's (the list below), so the result
# needs them installed where it runs.
set -euo pipefail

WORK=${1:?the work folder}
PREFIX=${2:?the install folder}
VERSION=9.0.2
SHA256=8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e
# FFmpeg's release signing key.
KEY=FCF986EA15E6E293A5644F10B4322F04D67658D8

eval "$(/opt/homebrew/bin/brew shellenv)"
brew install gnupg nasm pkg-config x264 x265 dav1d libvpx aom svt-av1 rav1e opus lame libvorbis \
    theora webp openjpeg libass freetype fontconfig harfbuzz fribidi zimg libsoxr libxml2 openssl@3 \
    srt rubberband libbluray snappy xvid opencore-amr openh264 libvidstab jpeg-xl little-cms2 libssh \
    zeromq two-lame kvazaar libopenmpt frei0r game-music-emu librist vvenc librsvg libdvdread \
    libdvdnav aribb24 libaribcaption uavs3d openal-soft sdl2 libvmaf gmp xz

mkdir -p "$WORK"
cd "$WORK"
for f in "ffmpeg-$VERSION.tar.xz" "ffmpeg-$VERSION.tar.xz.asc"; do
    [ -f "$f" ] || curl -sSfLO "https://ffmpeg.org/releases/$f"
done
echo "$SHA256  ffmpeg-$VERSION.tar.xz" | shasum -a 256 -c -
export GNUPGHOME="$WORK/gnupg"
mkdir -p -m 700 "$GNUPGHOME"
curl -sSfL https://ffmpeg.org/ffmpeg-devel.asc | gpg -q --import
gpg --status-fd 1 --verify "ffmpeg-$VERSION.tar.xz.asc" "ffmpeg-$VERSION.tar.xz" 2>/dev/null | grep -q "VALIDSIG $KEY" \
    || { echo "ffmpeg-$VERSION.tar.xz is not signed by FFmpeg's release key"; exit 1; }

rm -rf "ffmpeg-$VERSION"
tar -xJf "ffmpeg-$VERSION.tar.xz"
cd "ffmpeg-$VERSION"
B=/opt/homebrew/opt
export PKG_CONFIG_PATH="$B/openssl@3/lib/pkgconfig:$B/openal-soft/lib/pkgconfig:$B/libxml2/lib/pkgconfig:${PKG_CONFIG_PATH:-}"
./configure --prefix="$PREFIX" \
    --enable-gpl --enable-version3 --disable-debug --enable-shared --disable-static \
    --cc=clang \
    --extra-cflags="-I/opt/homebrew/include" --extra-ldflags="-L/opt/homebrew/lib" \
    --enable-iconv --enable-zlib --enable-libxml2 --enable-libsoxr --enable-openssl --enable-libvmaf \
    --enable-fontconfig --enable-libharfbuzz --enable-libfreetype --enable-libfribidi --enable-lcms2 \
    --enable-libdav1d --enable-libvorbis --enable-librav1e --enable-librsvg --enable-gmp --enable-lzma \
    --enable-libaom --enable-libdvdread --enable-libdvdnav --disable-libfdk-aac \
    --enable-frei0r --enable-libgme --enable-libkvazaar --enable-libaribb24 --enable-libaribcaption \
    --enable-libass --enable-libbluray --enable-libjxl --enable-libmp3lame --enable-libopus \
    --enable-librist --enable-libssh --enable-libtheora --enable-libvpx --enable-libwebp --enable-libzmq \
    --enable-openal --enable-libopencore-amrnb --enable-libopencore-amrwb --enable-libopenh264 \
    --enable-libopenjpeg --enable-libopenmpt --enable-librubberband --enable-sdl2 --enable-libsnappy \
    --enable-libsrt --enable-libsvtav1 --enable-libtwolame --enable-libuavs3d --enable-libvidstab \
    --enable-libvvenc --disable-whisper --enable-libx264 --enable-libx265 --enable-libxvid \
    --enable-libzimg --disable-libzvbi \
    --enable-videotoolbox --enable-audiotoolbox \
    > "$WORK/configure.log" 2>&1 || { tail -20 "$WORK/configure.log"; exit 1; }
make -j"$(sysctl -n hw.ncpu)" > "$WORK/make.log" 2>&1 || { tail -30 "$WORK/make.log"; exit 1; }
make install > "$WORK/install.log" 2>&1
"$PREFIX/bin/ffmpeg" -hide_banner -version | head -1
