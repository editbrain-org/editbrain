#!/usr/bin/env bash
# Sources for M7 step 6c (channel roles), in <dir>/src: every channel a different
# sound, so which track holds which channel can be told apart.
#   music.wav     stereo, 48 kHz 24-bit (FL FR)
#   mix51.wav     5.1(side), 48 kHz 24-bit (FL FR FC LFE SL SR)
#   phone.mp4     picture (23.976, as the check's sequence) with stereo AAC sound
#   dialogue.wav  one mono channel
#   recorder.wav  a production recorder's two tracks with an iXML track list naming
#                 them "Boom" and "Lav 1", in a file whose channel mask says stereo
# The check ingests them into a fresh library each run.
# Usage: scripts/m7_roles_media.sh <dir>
set -euo pipefail
dir=${1:?usage: m7_roles_media.sh <dir>}
src="$dir/src"
mkdir -p "$src"
ff() { ffmpeg -hide_banner -loglevel error -y "$@"; }
tone() { echo "sine=frequency=$1:sample_rate=48000,volume=0.5"; }
[ -f "$src/music.wav" ] || ff -f lavfi -i "$(tone 220)" -f lavfi -i "$(tone 330)" -t 30 \
  -filter_complex "[0][1]join=inputs=2:channel_layout=stereo" -c:a pcm_s24le "$src/music.wav"
if [ ! -f "$src/mix51.wav" ]; then
  in=(); for f in 250 350 450 60 550 650; do in+=(-f lavfi -i "$(tone $f)"); done
  ff "${in[@]}" -t 30 -filter_complex "join=inputs=6:channel_layout=5.1(side)" -c:a pcm_s24le "$src/mix51.wav"
fi
[ -f "$src/phone.mp4" ] || ff -f lavfi -i "testsrc2=size=1920x1080:rate=24000/1001" -f lavfi -i "$(tone 500)" -f lavfi -i "$(tone 700)" -t 10 \
  -filter_complex "[1][2]join=inputs=2:channel_layout=stereo[a]" -map 0:v -map "[a]" -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac "$src/phone.mp4"
[ -f "$src/dialogue.wav" ] || ff -f lavfi -i "anoisesrc=color=pink:seed=3:sample_rate=48000:amplitude=0.3" -t 30 -c:a pcm_s24le "$src/dialogue.wav"
if [ ! -f "$src/recorder.wav" ]; then
  ff -f lavfi -i "anoisesrc=color=pink:seed=4:sample_rate=48000:amplitude=0.3" -f lavfi -i "anoisesrc=color=brown:seed=5:sample_rate=48000:amplitude=0.3" -t 30 \
    -filter_complex "[0][1]join=inputs=2:channel_layout=stereo" -c:a pcm_s24le -write_bext 1 -metadata time_reference=172800000 "$src/recorder.part.wav"
  python3 - "$src/recorder.part.wav" <<'PY'
import struct, sys
p = sys.argv[1]
xml = (b"<BWFXML><IXML_VERSION>1.5</IXML_VERSION><SPEED><TIMECODE_RATE>24000/1001</TIMECODE_RATE><TIMECODE_FLAG>NDF</TIMECODE_FLAG></SPEED>"
       b"<TRACK_LIST><TRACK_COUNT>2</TRACK_COUNT><TRACK><CHANNEL_INDEX>1</CHANNEL_INDEX><INTERLEAVE_INDEX>1</INTERLEAVE_INDEX><NAME>Boom</NAME></TRACK>"
       b"<TRACK><CHANNEL_INDEX>2</CHANNEL_INDEX><INTERLEAVE_INDEX>2</INTERLEAVE_INDEX><NAME>Lav 1</NAME></TRACK></TRACK_LIST></BWFXML>")
if len(xml) % 2:
    xml += b" "
d = bytearray(open(p, "rb").read())
d += b"iXML" + struct.pack("<I", len(xml)) + xml
d[4:8] = struct.pack("<I", len(d) - 8)
open(p, "wb").write(d)
PY
  mv "$src/recorder.part.wav" "$src/recorder.wav"
fi
for f in "$src"/*; do printf '%-14s %s\n' "$(basename "$f")" "$(ffprobe -v error -select_streams a -show_entries stream=channel_layout -of csv=p=0 "$f" | tr '\n' ' ')"; done
