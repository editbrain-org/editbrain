#!/usr/bin/env bash
# Five distinct 60-second DNxHR HQ 1080p23.976 clips for the M2 check, ingested into
# a library. Usage: scripts/m2_media.sh <dir> (makes <dir>/src and <dir>/lib)
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: m2_media.sh <dir>}
mkdir -p "$dir/src"
for i in 1 2 3 4 5; do
  out="$dir/src/m2_layer$i.mov"
  [ -f "$out" ] && continue
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=1920x1080:rate=24000/1001,hue=h=$((i * 70)),noise=alls=20:allf=t" \
    -f lavfi -i "sine=frequency=$((200 * i)):sample_rate=48000" -t 60 \
    -map 0:v -map 1:a -c:v dnxhd -profile:v dnxhr_hq -pix_fmt yuv422p -c:a pcm_s24le \
    -timecode 01:00:00:00 "$out"
done
cargo build --release -q -p ingest
target/release/editbrain-ingest --library "$dir/lib" add "$dir/src"
target/release/editbrain-ingest --library "$dir/lib" run --workers 2
