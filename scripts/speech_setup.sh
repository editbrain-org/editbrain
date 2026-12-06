#!/usr/bin/env bash
# The speech worker's venv (dialogue synthesis): scripts/speech_setup.sh [folder]
# Python 3.12, about 6 GB with the CUDA libraries (an NVIDIA driver 570 or newer for the GPU);
# the voice model (about 2 GB) downloads into the data folder's editbrain/models on first use
# (~/.local/share on Linux, ~/Library/Application Support on macOS: scripts/folders.sh).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_SPEECH:-$(data_home)/editbrain/speech}}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-speech.txt" --override "$REPO/scripts/overrides-speech.txt"
venv/bin/python -c "import chatterbox, torch; print('speech worker ready in $DIR', '(GPU)' if torch.cuda.is_available() else '(no GPU: slow)')"
