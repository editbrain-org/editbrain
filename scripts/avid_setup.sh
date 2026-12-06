#!/usr/bin/env bash
# The Avid project converter's venv: scripts/avid_setup.sh [folder]
# About 60 MB: pyavb (Avid bins), pyaaf2 (MXF headers), mypy (its strict type check), and
# what the engine's Python API needs. Run as:
#     <data folder>/editbrain/avid/venv/bin/python -m editbrain_avid survey <project folder>
#     (the data folder: ~/.local/share on Linux, ~/Library/Application Support on macOS; scripts/folders.sh)
# from python/ (docs/avid-conversion.md).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_AVID:-$(data_home)/editbrain/avid}}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-avid.txt"
venv/bin/python -c "import avb, aaf2, mypy; print('Avid converter ready in $DIR')"
