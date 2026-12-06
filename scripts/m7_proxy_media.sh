#!/usr/bin/env bash
# Test media for M7 step 4, proxies by need: the largest timeline, 8 UHD layers and 48
# sound tracks. Adds uhd10_2..8 (DNxHR HQX 3840x2160 10-bit, made as m5_media.sh makes
# uhd10, each its own hue) to the M5 library, a 48-track sound file beside them, and
# half and quarter proxies of every UHD clip, half of every HD one. Everything runs at
# the lowest CPU and disk priority, so the machine stays usable; it takes hours.
# Usage: scripts/m7_proxy_media.sh <dir> [seconds]   (dir as for m5_media.sh; default 300)
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: m7_proxy_media.sh <dir> [seconds]}
secs=${2:-300}
low=(nice -n 19 ionice -c 3)
mkdir -p "$dir/src"
rate=24000/1001
make() { # name hue
  local out="$dir/src/$1.mov" w=3840 h=2160 c=64
  [ -f "$out" ] && return
  "${low[@]}" ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=${w}x${h}:rate=$rate,hue=h=$2,noise=alls=20:allf=t" \
    -f lavfi -i "color=black:s=$((c * 16))x$c:r=$rate,format=gray,geq=lum='if(mod(floor(N/pow(2\,floor(X/$c)))\,2)\,235\,16)'" \
    -f lavfi -i "sine=frequency=$((100 + $2)):sample_rate=48000" \
    -filter_complex "[0:v][1:v]overlay=0:0:shortest=1,format=yuv422p10le[v]" \
    -map "[v]" -map 2:a -t "$secs" -c:v dnxhd -profile:v dnxhr_hqx -c:a pcm_s24le \
    -timecode 01:00:00:00 "$out.part.mov"
  mv "$out.part.mov" "$out"
  echo "made $out"
}
# One at a time: each encode already uses every core.
i=2
for hue in 20 65 110 155 245 290 335; do make "uhd10_$i" "$hue"; i=$((i + 1)); done
[ -f "$dir/sound48.mov" ] || "${low[@]}" scripts/m3_media.sh "$dir/sound48.mov" "$secs" 48
cargo build --release -q -p ingest
ingest=(target/release/editbrain-ingest --library "$dir/lib")
"${ingest[@]}" add "$dir/src"
"${low[@]}" "${ingest[@]}" run --workers 2
"${ingest[@]}" status
# A clip's media id (not its job number: a rejected file takes a job but no media id).
id() { sqlite3 "file:$dir/lib/catalog.db?mode=ro" "select media_id from jobs where source like '%/$1.mov'"; }
uhd=$(id uhd10); for i in 2 3 4 5 6 7 8; do uhd="$uhd $(id uhd10_$i)"; done
hd=""; for n in sync hd8_1 hd8_2 hd8_3 hd8_4 hd8_5 hd10_1 hd10_2; do hd="$hd $(id $n)"; done
"${low[@]}" "${ingest[@]}" proxy make $uhd --spec half --spec quarter --threads 8
"${low[@]}" "${ingest[@]}" proxy make $hd --spec half --threads 8
"${ingest[@]}" proxy list $uhd $hd
