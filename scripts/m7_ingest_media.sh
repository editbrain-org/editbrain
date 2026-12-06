#!/usr/bin/env bash
# Sources for M7 step 6 (ingest and waveforms through the API), in <dir>/src: two clips
# already in the house format (cut from the M5 media without re-encoding, one with the
# sync clip's claps), one that needs transcoding (H.264 with AAC sound), and a file that
# is not media. The check ingests them into a fresh library each run.
# Usage: scripts/m7_ingest_media.sh <m5 dir> <dir>
set -euo pipefail
m5=${1:?usage: m7_ingest_media.sh <m5 dir> <dir>}
dir=${2:?usage: m7_ingest_media.sh <m5 dir> <dir>}
mkdir -p "$dir/src"
cut() { # source name seconds
  [ -f "$dir/src/$2.mov" ] && return
  ffmpeg -hide_banner -loglevel error -y -i "$m5/src/$1.mov" -map 0:v -map 0:a -c copy -t "$3" "$dir/src/$2.part.mov"
  mv "$dir/src/$2.part.mov" "$dir/src/$2.mov"
}
cut sync claps 60
cut hd10_1 tone 30
if [ ! -f "$dir/src/phone.mp4" ]; then
  ffmpeg -hide_banner -loglevel error -y -f lavfi -i "testsrc2=size=1920x1080:rate=30000/1001" \
    -f lavfi -i "sine=frequency=440:sample_rate=48000,volume=0.5" -t 10 \
    -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac "$dir/src/phone.part.mp4"
  mv "$dir/src/phone.part.mp4" "$dir/src/phone.mp4"
fi
echo "not media" > "$dir/src/notes.txt"
ls -la "$dir/src"
