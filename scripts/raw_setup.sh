#!/usr/bin/env bash
# Camera raw at ingest: where the makers' own tools are on this machine, written to
# tools.json for ingest (crates/ingest/src/raw.rs). editbrain ships none of them: each is
# free from its maker, under the maker's terms, and you install it yourself.
#
#   scripts/raw_setup.sh [--braw DIR] [--redline DIR] [--arri DIR] [--ffmpeg FILE] [--to FOLDER]
#
#   Blackmagic RAW  the Blackmagic RAW SDK (DIR: its BlackmagicRAWSDK folder; found by
#                   itself where Blackmagic's installer puts it). A small helper,
#                   scripts/raw/braw_develop.cpp, is built against it here: g++ is needed.
#   RED R3D         REDline (DIR: the folder holding bin/REDline, or REDline on the PATH).
#   ARRIRAW         the ARRI Reference Tool, command line (DIR: the folder holding
#                   bin/art-cmd, or art-cmd on the PATH).
#   ProRes RAW      an FFmpeg that decodes it: 8 or newer (FILE: its ffmpeg program; the
#                   one on the PATH is taken if it is new enough). editbrain develops
#                   what it decodes.
#
# Run again after installing another; what was found before is kept. Nothing is fetched.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${EDITBRAIN_RAW:-$(data_home)/editbrain/raw}
BRAW= REDLINE= ARRI= FFMPEG=
while [ $# -gt 0 ]; do
    case "$1" in
        --braw) BRAW=$2; shift 2 ;;
        --redline) REDLINE=$2; shift 2 ;;
        --arri) ARRI=$2; shift 2 ;;
        --ffmpeg) FFMPEG=$2; shift 2 ;;
        --to) DIR=$2; shift 2 ;;
        *) echo "unknown: $1"; exit 1 ;;
    esac
done
mkdir -p "$DIR"
found=()

# Blackmagic RAW: headers and the library, then the helper built against them.
for d in "$BRAW" /usr/lib64/blackmagic/BlackmagicRAWSDK /usr/lib/blackmagic/BlackmagicRAWSDK /opt/blackmagic/BlackmagicRAWSDK; do
    [ -n "$d" ] && [ -f "$d/Linux/Include/BlackmagicRawAPI.h" ] && [ -f "$d/Linux/Libraries/libBlackmagicRawAPI.so" ] && { BRAW=$d; break; }
done
if [ -n "$BRAW" ] && [ -f "$BRAW/Linux/Include/BlackmagicRawAPI.h" ]; then
    command -v g++ >/dev/null || { echo "Blackmagic RAW: g++ is needed to build the helper"; exit 1; }
    g++ -O2 -std=c++17 -I"$BRAW/Linux/Include" -o "$DIR/braw-develop" "$REPO/scripts/raw/braw_develop.cpp" "$BRAW/Linux/Include/BlackmagicRawAPIDispatch.cpp" -ldl -lpthread
    found+=("braw_develop=$DIR/braw-develop" "braw_sdk=$BRAW/Linux/Libraries")
    echo "Blackmagic RAW: helper built against $BRAW"
else
    echo "Blackmagic RAW: no SDK found (blackmagicdesign.com/developer, Blackmagic RAW SDK; then --braw DIR)"
fi

# REDline: on the PATH, or in the folder given.
exe=
if [ -n "$REDLINE" ]; then
    for c in "$REDLINE/bin/REDline" "$REDLINE/REDline" "$REDLINE"; do [ -f "$c" ] && [ -x "$c" ] && { exe=$c; break; }; done
else
    exe=$(command -v REDline || true)
fi
if [ -n "$exe" ]; then
    exe=$(realpath "$exe")
    found+=("redline=$exe")
    libs=$(dirname "$(dirname "$exe")")/libs
    [ -d "$libs" ] && found+=("redline_libs=$libs")
    echo "RED R3D: REDline at $exe"
else
    echo "RED R3D: no REDline found (red.com/download, REDline for Linux; then --redline DIR)"
fi

# The ARRI Reference Tool.
exe=
if [ -n "$ARRI" ]; then
    for c in "$ARRI/bin/art-cmd" "$ARRI/art-cmd" "$ARRI"; do [ -f "$c" ] && [ -x "$c" ] && { exe=$c; break; }; done
else
    exe=$(command -v art-cmd || true)
fi
if [ -n "$exe" ]; then
    exe=$(realpath "$exe")
    found+=("art_cmd=$exe")
    libs=$(dirname "$(dirname "$exe")")/lib
    [ -d "$libs" ] && found+=("art_libs=$libs")
    echo "ARRIRAW: art-cmd at $exe"
else
    echo "ARRIRAW: no art-cmd found (arri.com, ARRI Reference Tool CMD; then --arri DIR)"
fi

# An FFmpeg with the ProRes RAW decoder.
exe=
for c in "$FFMPEG" "$FFMPEG/bin/ffmpeg" "$(command -v ffmpeg || true)"; do
    [ -n "$c" ] && [ -f "$c" ] && [ -x "$c" ] && case "$("$c" -hide_banner -decoders 2>/dev/null)" in *" prores_raw "*) exe=$c; break ;; esac
done
if [ -n "$exe" ]; then
    exe=$(realpath "$exe")
    found+=("ffmpeg_raw=$exe")
    echo "ProRes RAW: FFmpeg at $exe"
else
    echo "ProRes RAW: no FFmpeg that decodes it found (FFmpeg 8 or newer, ffmpeg.org; then --ffmpeg FILE)"
fi

python3 - "$DIR/tools.json" "${found[@]}" <<'PY'
import json, os, sys
path, pairs = sys.argv[1], sys.argv[2:]
try:
    tools = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    tools = {}
tools.update(p.split("=", 1) for p in pairs)
tools = {k: v for k, v in tools.items() if os.path.exists(v)}
json.dump(tools, open(path, "w", encoding="utf-8"), indent=1)
print(f"{path}: {', '.join(sorted(tools)) or 'nothing yet'}")
PY
