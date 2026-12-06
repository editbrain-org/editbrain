#!/usr/bin/env bash
# Test layers for the M5 engine acceptance test, ingested into one library.
#   hd8_1..5   DNxHR HQ  1920x1080 8-bit 4:2:2   (the five-layer run)
#   hd10_1..2  DNxHR HQX 1920x1080 10-bit 4:2:2  (the mixed run, with hd8_1..2)
#   uhd10      DNxHR HQX 3840x2160 10-bit 4:2:2  (the mixed run)
# All 23.976 fps. Each frame carries its frame number as a 16-bit binary code in the
# top-left corner: cell k (width/60 pixels square, left to right) is white when bit k
# is set. The checker reads it back from the composited canvas.
# The 24 audio tracks come from scripts/m3_media.sh.
# Usage: scripts/m5_media.sh <dir> [seconds]   (default 300)
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: m5_media.sh <dir> [seconds]}
secs=${2:-300}
mkdir -p "$dir/src"
rate=24000/1001

make() { # name width height pix_fmt profile hue
  local out="$dir/src/$1.mov" w=$2 h=$3 c=$(($2 / 60))
  [ -f "$out" ] && return
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=${w}x${h}:rate=$rate,hue=h=$6,noise=alls=20:allf=t" \
    -f lavfi -i "color=black:s=$((c * 16))x$c:r=$rate,format=gray,geq=lum='if(mod(floor(N/pow(2\,floor(X/$c)))\,2)\,235\,16)'" \
    -f lavfi -i "sine=frequency=$((100 + $6)):sample_rate=48000" \
    -filter_complex "[0:v][1:v]overlay=0:0:shortest=1,format=$4[v]" \
    -map "[v]" -map 2:a -t "$secs" -c:v dnxhd -profile:v "$5" -c:a pcm_s24le \
    -timecode 01:00:00:00 "$out"
  echo "made $out"
}

for i in 1 2 3 4 5; do make "hd8_$i" 1920 1080 yuv422p dnxhr_hq $((i * 70)) & done
wait
for i in 1 2; do make "hd10_$i" 1920 1080 yuv422p10le dnxhr_hqx $((i * 70 + 35)) & done
make uhd10 3840 2160 yuv422p10le dnxhr_hqx 200 &
wait

cargo build --release -q -p ingest
target/release/editbrain-ingest --library "$dir/lib" add "$dir/src"
target/release/editbrain-ingest --library "$dir/lib" run --workers 2
target/release/editbrain-ingest --library "$dir/lib" status
