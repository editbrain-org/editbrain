#!/usr/bin/env bash
# A 60-minute QuickTime file with 24 mono 24-bit PCM tracks for the M3 check (or as
# many tracks as asked: 48 for the M7 proxies-by-need run).
# Track 1 is a ramp that encodes the sample index, so the check can prove the
# mixer and the clock agree to the sample; the rest are sines and noise.
# Usage: scripts/m3_media.sh <out.mov> [seconds] [tracks]   (defaults 3600, 24)
set -euo pipefail
out=${1:?usage: m3_media.sh <out.mov> [seconds] [tracks]}
secs=${2:-3600}
tracks=${3:-24}
args=(-hide_banner -loglevel error -y)
# Sample n -> (n mod 2^23) - 2^22 as a 24-bit integer; aevalsrc output is scaled by 2^23.
args+=(-f lavfi -i "aevalsrc=(mod(n\,8388608)-4194304)/8388608:s=48000:c=mono")
for i in $(seq 2 "$tracks"); do
  if (( i % 4 == 0 )); then
    args+=(-f lavfi -i "anoisesrc=color=pink:amplitude=0.1:seed=$i:r=48000")
  else
    args+=(-f lavfi -i "sine=frequency=$((55 * i)):sample_rate=48000")
  fi
done
maps=()
for i in $(seq 0 $((tracks - 1))); do maps+=(-map "$i:a"); done
ffmpeg "${args[@]}" -t "$secs" "${maps[@]}" -c:a pcm_s24le -timecode 01:00:00:00 -f mov "$out"
ffprobe -v error -show_entries format=duration:stream=codec_name,channels -of csv=p=0 "$out" | sort | uniq -c
