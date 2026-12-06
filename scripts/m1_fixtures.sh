#!/usr/bin/env bash
# Build the M1 test folder: mixed camera-style files that exercise every ingest path.
# Usage: scripts/m1_fixtures.sh <dir>
set -euo pipefail
out=${1:?usage: m1_fixtures.sh <dir>}
mkdir -p "$out"
ff() { ffmpeg -hide_banner -loglevel error -y "$@"; }
src() { echo "testsrc2=size=$1:rate=$2,noise=alls=12:allf=t"; }
tone() { echo "sine=frequency=$1:sample_rate=48000"; }

# Long-GOP H.264 8-bit 1080p23.976, stereo AAC, timecode and reel name.
ff -f lavfi -i "$(src 1920x1080 24000/1001)" -f lavfi -i "$(tone 440)" -t 8 \
  -map 0:v -map 1:a -ac 2 -c:v libx264 -preset veryfast -g 48 -pix_fmt yuv420p \
  -c:a aac -timecode 01:00:00:00 -metadata:s:v reel_name=A001 "$out/a001_h264_1080p2398.mov"

# Long-GOP HEVC 10-bit UHD 25 fps, 4-channel PCM.
ff -f lavfi -i "$(src 3840x2160 25)" -f lavfi -i "$(tone 220)" -t 4 \
  -map 0:v -map 1:a -ac 4 -c:v libx265 -preset ultrafast -x265-params log-level=error \
  -pix_fmt yuv420p10le -c:a pcm_s16le -tag:v hvc1 "$out/b002_hevc10_uhd25.mov"

# 1080i59.94 H.264, top field first, drop-frame timecode.
ff -f lavfi -i "$(src 1920x1080 30000/1001)" -f lavfi -i "$(tone 660)" -t 5 \
  -map 0:v -map 1:a -c:v libx264 -preset veryfast -flags +ildct+ilme -x264opts tff=1 \
  -field_order tt -pix_fmt yuv420p -c:a aac -timecode "10:00:00;00" "$out/c003_h264_1080i.mov"

# Phone-style variable frame rate around 30 fps, 720x1280 portrait, MP4.
ff -f lavfi -i "$(src 720x1280 30)" -f lavfi -i "$(tone 880)" -t 6 \
  -map 0:v -map 1:a -vf "settb=1/90000,setpts='N/(30*TB)+if(eq(mod(N,5),0),0.012/TB,0)'" -fps_mode vfr -enc_time_base 1/90000 -video_track_timescale 90000 \
  -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac "$out/d004_phone_vfr.mp4"

# Already-approved: DNxHR HQ 1080p23.976 MOV with two mono 24-bit PCM tracks.
ff -f lavfi -i "$(src 1920x1080 24000/1001)" -f lavfi -i "$(tone 300)" -f lavfi -i "$(tone 500)" -t 4 \
  -map 0:v -map 1:a -map 2:a -c:v dnxhd -profile:v dnxhr_hq -pix_fmt yuv422p \
  -c:a pcm_s24le -timecode 02:00:00:00 "$out/e005_dnxhr_ready.mov"

# 12-bit HEVC: FFmpeg can't write 12-bit DNxHR, so this must be rendered to 10-bit first.
ff -f lavfi -i "$(src 1920x1080 24)" -t 2 -c:v libx265 -preset ultrafast \
  -x265-params log-level=error -pix_fmt yuv422p12le "$out/f006_hevc12.mov"

# Not media.
echo "camera notes" > "$out/notes.txt"
ls -la "$out"
