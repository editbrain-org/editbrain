#!/usr/bin/env bash
# All the test media the check suite needs, made in one go, so a new machine (or a lost
# drive) is one command from running scripts/all_checks.sh. Everything is synthetic
# (FFmpeg's test sources), made by the scripts/*_media.sh scripts in the order they
# depend on each other; what is there already is kept, so it can be run again after a
# stop, or to add a part.
#
#     scripts/test_media.sh <folder> [part ...]
#
# The folder is the engine's "test-media" location (scripts/all_checks.sh sets it from
# $EDITBRAIN_TEST_MEDIA, else ~/editbrain-test). Without parts named, every part the
# suite needs is made:
#   m3        m3/hour24.mov: an hour of 24 sound tracks (12.5 GB)
#   m5        m5/lib: the five-layer and mixed runs' clips, five minutes each (the library
#             every shell check cuts from), with the multicam angles and the sync clip
#   m7        m7i, m7s and m7r: ingest, sound-only and channel-role sources
#   proxies   m5/lib's seven more UHD layers, the 48-track sound file and the proxies
#             (m7_proxies, the largest timeline; hours, at the lowest priority)
#   speech    m5/lib's spoken clip and its transcript, for cutting by text: only with the
#             tools venv (piper and whisper; see scripts/speech_media.sh), else skipped
#   greenscreen  greenscreen/disc.mov: a disc of known alpha moving over a green field
#             (automatic masking's and keying's checks), and greenscreen/shaky.mov: a
#             camera panning and shaking over a still scene, its path known
#             (stabilization's check; needs the faces venv's OpenCV, else skipped)
# Named only when asked, for the engine's own acceptance checks by hand (README):
#   m1 m2 m4  (m4 is 130 GB)
set -euo pipefail
cd "$(dirname "$0")/.."
T=${1:?usage: test_media.sh <folder> [part ...]}
shift
parts=${*:-"m3 m5 m7 proxies speech greenscreen"}
mkdir -p "$T"
T=$(cd "$T" && pwd)
for t in ffmpeg ffprobe sqlite3; do command -v $t >/dev/null || { echo "test_media: $t is needed" >&2; exit 1; }; done
# The libraries keep their files by the "test-media" location, so the ingest tool here
# reads the checks' settings (as all_checks.sh does), with this folder as that location:
# the user's own settings need not name it (a new machine's don't).
. scripts/folders.sh  # (the checkout's folder, since the cd above)
if [ "$(uname)" = Darwin ]; then
  # The Mac runner's (windows_checks.py): its settings and cache under one folder.
  export EDITBRAIN_CONFIG=${EDITBRAIN_CONFIG:-$HOME/Library/Application Support/editbrain-checks/config}
  export EDITBRAIN_CACHE=${EDITBRAIN_CACHE:-$HOME/Library/Application Support/editbrain-checks/cache}
else
  export EDITBRAIN_CONFIG=${EDITBRAIN_CONFIG:-$HOME/.local/share/editbrain-checks}
  export EDITBRAIN_CACHE=${EDITBRAIN_CACHE:-$(cache_home)/editbrain-checks}
fi
mkdir -p "$EDITBRAIN_CONFIG"
conf="$EDITBRAIN_CONFIG/engine.conf"
if [ ! -f "$conf" ]; then
  # As all_checks.sh makes it: the machine's measured speeds from the user's settings.
  { echo "# editbrain engine defaults (the checks')"
    grep -E "^(working_space|measured_on|copy_mb_s|decode_busy_us) " "$(config_home)/editbrain/engine.conf" 2>/dev/null
    echo "location test-media = $T"; } > "$conf"
elif ! grep -q "^location test-media = " "$conf"; then
  echo "location test-media = $T" >> "$conf"
elif ! grep -qx "location test-media = $T" "$conf"; then
  echo "test_media: $conf names another test-media folder: $(grep '^location test-media = ' "$conf")" >&2; exit 1
fi
cargo build --release -q -p ingest
part() { echo; echo "== $1 ($(date +%H:%M))"; }
for p in $parts; do
  case $p in
    m3) part m3; mkdir -p "$T/m3"
        [ -f "$T/m3/hour24.mov" ] && echo "m3/hour24.mov is there" || scripts/m3_media.sh "$T/m3/hour24.mov" ;;
    m5) part m5; scripts/m5_media.sh "$T/m5"
        scripts/m7_multicam_media.sh "$T/m5"
        scripts/sync_media.sh "$T/m5" ;;
    m7) part m7; scripts/m7_ingest_media.sh "$T/m5" "$T/m7i"
        scripts/m7_sound_media.sh "$T/m5" "$T/m7s"
        scripts/m7_roles_media.sh "$T/m7r" ;;
    proxies) part proxies; scripts/m7_proxy_media.sh "$T/m5" ;;
    greenscreen) part greenscreen; scripts/greenscreen_media.sh "$T/greenscreen"
        faces=${EDITBRAIN_FACES:-$(data_home)/editbrain/faces}
        if [ -f "$T/greenscreen/shaky.mov" ]; then echo "$T/greenscreen/shaky.mov is there"
        elif [ -x "$faces/venv/bin/python" ]; then
          "$faces/venv/bin/python" python/shaky_media.py "$T/greenscreen/shaky.mov.part.mov" && mv "$T/greenscreen/shaky.mov.part.mov" "$T/greenscreen/shaky.mov" && echo "made $T/greenscreen/shaky.mov"
        else echo "shaky.mov skipped: no faces venv (scripts/faces_setup.sh)"; fi ;;
    speech) part speech
        tools=${EDITBRAIN_TOOLS:-$T/tools}
        if [ -x "$tools/venv/bin/piper" ]; then
          EDITBRAIN_TOOLS=$tools scripts/speech_media.sh "$T/m5"
          id=$(sqlite3 "file:$T/m5/lib/catalog.db?mode=ro" "select media_id from jobs where source like '%/speech.mov'")
          mkdir -p "$T/m5/lib/transcripts"
          [ -f "$T/m5/lib/transcripts/$id.json" ] && echo "speech.mov is transcribed" || \
            "$tools/venv/bin/python" python/transcribe.py "$T/m5/src/speech.mov" "$T/m5/lib/transcripts/$id.json"
        else
          echo "no tools venv at $tools/venv (piper, whisper): speech skipped; the transcript checks need it"
        fi ;;
    m1) part m1; scripts/m1_fixtures.sh "$T/m1" ;;
    m2) part m2; scripts/m2_media.sh "$T/m2" ;;
    m4) part m4; scripts/m4_media.sh "$T/m4" ;;
    *) echo "test_media: no part $p (m3 m5 m7 proxies speech m1 m2 m4)" >&2; exit 2 ;;
  esac
done
echo; echo "== test media in $T: done ($(date +%H:%M)); du: $(du -sh "$T" | cut -f1)"
