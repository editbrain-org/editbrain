#!/usr/bin/env bash
# Sources for M7 step 6b (sound-only media), in <dir>/src. One recording of noise (never
# periodic, so sound can only line up at the right sample) gives:
#   cam.mov      a camera file: angle 2's picture, starting 01:00:01:00 at 23.976, with
#                the noise from sample 72,037 on as its sound
#   recorder.wav a sound recorder's two-channel broadcast WAV of the same noise from its
#                start (channel 2 a second noise), so it starts 1.5 s and 37 samples
#                before the camera, its time reference saying so, with iXML giving the
#                recorder's timecode rate
#   hires.wav    one channel of noise at 96 kHz with no time reference
#   phone.mp3    MP3 at 44.1 kHz
#   inspec.mov   sound only, already mono 24-bit 48 kHz tracks in QuickTime
# The check ingests them into a fresh library each run.
# Usage: scripts/m7_sound_media.sh <m5 dir> <dir>
set -euo pipefail
m5=${1:?usage: m7_sound_media.sh <m5 dir> <dir>}
dir=${2:?usage: m7_sound_media.sh <m5 dir> <dir>}
src="$dir/src"
mkdir -p "$src"
ff() { ffmpeg -hide_banner -loglevel error -y "$@"; }
lead=72037                     # samples the recorder starts before the camera
frames=2877                    # angle 2's length: 120 s at 23.976
cam_samples=$((frames * 2002)) # 2002 samples a frame at 23.976
noise="$dir/noise.wav"
if [ ! -f "$noise" ]; then
  ff -f lavfi -i "anoisesrc=color=pink:seed=6:sample_rate=48000:amplitude=0.4" \
     -f lavfi -i "anoisesrc=color=brown:seed=7:sample_rate=48000:amplitude=0.4" \
     -filter_complex "[0][1]join=inputs=2:channel_layout=stereo" -t 130 -c:a pcm_s24le "$noise"
fi
if [ ! -f "$src/cam.mov" ]; then
  ff -i "$m5/src/angle_2.mov" -i "$noise" -map 0:v \
     -filter_complex "[1:a]pan=mono|c0=c0,atrim=start_sample=$lead:end_sample=$((lead + cam_samples)),asetpts=N/SR/TB[a]" -map "[a]" \
     -c:v copy -c:a pcm_s24le -timecode 01:00:01:00 "$src/cam.part.mov"
  mv "$src/cam.part.mov" "$src/cam.mov"
fi
if [ ! -f "$src/recorder.wav" ]; then
  # 01:00:01:00 at 23.976 is 86,424 frames, 173,020,848 samples after midnight.
  ff -i "$noise" -t 125 -c:a pcm_s24le -write_bext 1 -metadata time_reference=$((173020848 - lead)) \
     -metadata originator="test recorder" "$src/recorder.part.wav"
  python3 - "$src/recorder.part.wav" <<'PY'
import struct, sys
p = sys.argv[1]
xml = b"<BWFXML><IXML_VERSION>1.5</IXML_VERSION><SPEED><TIMECODE_RATE>24000/1001</TIMECODE_RATE><TIMECODE_FLAG>NDF</TIMECODE_FLAG></SPEED></BWFXML>"
if len(xml) % 2:
    xml += b" "
d = bytearray(open(p, "rb").read())
d += b"iXML" + struct.pack("<I", len(xml)) + xml
d[4:8] = struct.pack("<I", len(d) - 8)
open(p, "wb").write(d)
PY
  mv "$src/recorder.part.wav" "$src/recorder.wav"
fi
[ -f "$src/hires.wav" ] || ff -i "$noise" -t 20 -af "pan=mono|c0=c0,aresample=96000" -c:a pcm_s24le "$src/hires.wav"
[ -f "$src/phone.mp3" ] || ff -i "$noise" -t 20 -ar 44100 -c:a libmp3lame -b:a 192k "$src/phone.mp3"
[ -f "$src/inspec.mov" ] || ff -i "$noise" -t 20 -filter_complex "[0:a]channelsplit=channel_layout=stereo[l][r]" -map "[l]" -map "[r]" -c:a pcm_s24le -f mov "$src/inspec.mov"
ls -la "$src"
