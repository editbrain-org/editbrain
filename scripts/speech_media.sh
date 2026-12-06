#!/usr/bin/env bash
# A speech test clip: a known script read by a synthetic voice (piper), so a transcript
# can be checked against what was said. The picture shows the frame number. DNxHR HQ
# 1920x1080 23.976 fps, 24-bit PCM, ingested into the library, and the script saved
# beside it as speech.txt.
# Usage: scripts/speech_media.sh <dir>   (dir as for m5_media.sh)
# Needs the tools venv: EDITBRAIN_TOOLS (default tools/ in the engine's test-media location)
# with piper-tts and faster-whisper installed and the en_US-lessac-medium voice in it,
# and for python/transcribe.py also torch and torchaudio (CUDA wheels) and the
# nvidia-cublas-cu12 and nvidia-cudnn-cu12 wheels. Then transcribe it:
#   $EDITBRAIN_TOOLS/venv/bin/python python/transcribe.py <dir>/src/speech.mov <dir>/lib/transcripts/<id>.json
set -euo pipefail
cd "$(dirname "$0")/.."
dir=${1:?usage: speech_media.sh <dir>}
tools=${EDITBRAIN_TOOLS:-$(PYTHONPATH=python/editbrain_api .venv/bin/python -c 'from editbrain.client import test_media; print(test_media("tools"))')}
mkdir -p "$dir/src"
rate=24000/1001
out="$dir/src/speech.mov"
font=$(fc-match -f '%{file}' "DejaVu Sans:bold")

cat > "$dir/src/speech.txt" <<'TEXT'
This is a test of cutting by text.
The quick brown fox jumps over the lazy dog.
Nobody should hear this sentence in the final cut.
Every word has a time, so every word can be cut.
A cut by text is still a cut on the timeline.
Sync locks keep the other tracks in step.
That is the end of the test.
TEXT

if [ ! -f "$out" ]; then
  tmp=$(mktemp -d)
  "$tools/venv/bin/piper" -m "$tools/en_US-lessac-medium.onnx" --sentence-silence 0.7 -f "$tmp/voice.wav" < "$dir/src/speech.txt"
  secs=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$tmp/voice.wav")
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "color=c=0x203040:s=1920x1080:r=$rate" -i "$tmp/voice.wav" \
    -filter_complex "[0:v]drawtext=fontfile=$font:text='%{frame_num}':fontsize=160:fontcolor=yellow:borderw=6:bordercolor=black:x=(w-tw)/2:y=h*0.72,format=yuv422p[v];
      [1:a]aresample=48000,apad[a]" \
    -map "[v]" -map "[a]" -t "$(awk "BEGIN{print $secs + 1}")" -c:v dnxhd -profile:v dnxhr_hq -c:a pcm_s24le \
    -timecode 01:00:00:00 "$out"
  rm -r "$tmp"
  echo "made $out"
fi

cargo build --release -q -p ingest
target/release/editbrain-ingest --library "$dir/lib" add "$out"
target/release/editbrain-ingest --library "$dir/lib" run --workers 2
target/release/editbrain-ingest --library "$dir/lib" status | tail -3
