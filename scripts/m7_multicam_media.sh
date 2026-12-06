#!/usr/bin/env bash
# Test angles for M7 step 5 (multicam): the first two minutes of four M5 HD clips, copied
# without re-encoding, with start timecodes 0, 24, 48 and 100 frames apart. Each burns
# in its own file frame number, so at any multicam time every angle shows a different
# number, and which one is showing, and whether it is in sync, can be read off the canvas.
# Ingested into the M5 library.
# Usage: scripts/m7_multicam_media.sh <dir>   (dir as for m5_media.sh)
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: m7_multicam_media.sh <dir>}
i=1
for tc in 01:00:00:00 01:00:01:00 01:00:02:00 01:00:04:04; do
  out="$dir/src/angle_$i.mov"
  if [ ! -f "$out" ]; then
    ffmpeg -hide_banner -loglevel error -y -i "$dir/src/hd8_$i.mov" -map 0:v -map 0:a -c copy -t 120 -timecode "$tc" "$out.part.mov"
    mv "$out.part.mov" "$out"
    echo "made $out ($tc)"
  fi
  i=$((i + 1))
done
cargo build --release -q -p ingest
ingest=(target/release/editbrain-ingest --library "$dir/lib")
for i in 1 2 3 4; do "${ingest[@]}" add "$dir/src/angle_$i.mov"; done
"${ingest[@]}" run --workers 2
"${ingest[@]}" status | grep angle_
