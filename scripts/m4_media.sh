#!/usr/bin/env bash
# Beep-and-flash sync clips for the M4 check, ingested into a library.
# Every frame whose number is a multiple of the timecode base (24, 30, 60) is white,
# and the mono audio track carries a 1 kHz tone for exactly the samples of those
# frames, computed from the same rational frame-to-sample rule the engine uses
# (sample n is in frame floor(n * num / (48000 * den))). Everything else is black
# and silent, with the frame number burned in for watching by eye.
# Usage: scripts/m4_media.sh <dir> [rate ...]   rates: 23.976 29.97 59.94 (default all)
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: m4_media.sh <dir> [rate ...]}
shift || true
rates=("$@")
[ ${#rates[@]} -eq 0 ] && rates=(23.976 29.97 59.94)
mkdir -p "$dir/src"
for rate in "${rates[@]}"; do
  case $rate in
    23.976) num=24000; den=1001; base=24; secs=${M4_SECS_23976:-3600} ;;
    29.97)  num=30000; den=1001; base=30; secs=${M4_SECS_2997:-600} ;;
    59.94)  num=60000; den=1001; base=60; secs=${M4_SECS_5994:-600} ;;
    *) echo "unknown rate $rate" >&2; exit 2 ;;
  esac
  out="$dir/src/sync_$rate.mov"
  [ -f "$out" ] && continue
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "color=c=black:s=1920x1080:r=$num/$den,drawbox=w=iw:h=ih:c=white:t=fill:enable='eq(mod(n,$base),0)',drawtext=text='%{n}':fontsize=160:fontcolor=0x808080:x=120:y=120" \
    -f lavfi -i "aevalsrc=0.5*sin(2*PI*1000*t)*eq(mod(floor(n*$num/(48000*$den))\,$base)\,0):s=48000:c=mono" \
    -t "$secs" -map 0:v -map 1:a -c:v dnxhd -profile:v dnxhr_hq -pix_fmt yuv422p -c:a pcm_s24le \
    -timecode 01:00:00:00 "$out"
  echo "made $out"
done
cargo build --release -q -p ingest
target/release/editbrain-ingest --library "$dir/lib" add "$dir"/src/sync_*.mov
target/release/editbrain-ingest --library "$dir/lib" run --workers 2
target/release/editbrain-ingest --library "$dir/lib" status
