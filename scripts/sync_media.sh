#!/usr/bin/env bash
# A sync test clip, like a 2-pop every second: on every 24th frame the whole picture
# flashes white and a 1 kHz beep sounds for exactly that frame. Between flashes a bar
# sweeps left to right and crosses the red center line on the flash frame, so a beep
# heard early or late shows as the bar short of or past the line. The frame number is
# printed large. DNxHR HQ 1920x1080 23.976 fps, 24-bit PCM, ingested into the library.
# Usage: scripts/sync_media.sh <dir> [seconds]   (default 300; dir as for m5_media.sh)
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: sync_media.sh <dir> [seconds]}
secs=${2:-300}
mkdir -p "$dir/src"
rate=24000/1001
out="$dir/src/sync.mov"
font=$(fc-match -f '%{file}' "DejaVu Sans:bold")

if [ ! -f "$out" ]; then
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "color=c=0x202020:s=1920x1080:r=$rate" \
    -f lavfi -i "color=c=white:s=40x1080:r=$rate" \
    -f lavfi -i "aevalsrc='0.5*sin(2*PI*1000*t)*lt(mod(t*24000/1001\,24)\,1)':s=48000" \
    -filter_complex "[0:v][1:v]overlay=x='W/2-20+(mod(n+12\,24)-12)/24*W':y=0:shortest=1,
      drawbox=x=iw/2-3:y=0:w=6:h=ih:color=red:t=fill,
      drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(mod(n\,24)\,0)',
      drawtext=fontfile=$font:text='%{frame_num}':fontsize=160:fontcolor=yellow:borderw=6:bordercolor=black:x=(w-tw)/2:y=h*0.72,
      format=yuv422p[v]" \
    -map "[v]" -map 2:a -t "$secs" -c:v dnxhd -profile:v dnxhr_hq -c:a pcm_s24le \
    -timecode 01:00:00:00 "$out"
  echo "made $out"
fi

cargo build --release -q -p ingest
target/release/editbrain-ingest --library "$dir/lib" add "$out"
target/release/editbrain-ingest --library "$dir/lib" run --workers 2
target/release/editbrain-ingest --library "$dir/lib" status | tail -3
