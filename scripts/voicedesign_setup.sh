#!/usr/bin/env bash
# Design a voice's venv: scripts/voicedesign_setup.sh [folder]
# Python 3.12 (an NVIDIA driver 570 or newer for the GPU); the model (about 4 GB) downloads into
# the data folder's editbrain/models on first use (~/.local/share on Linux, ~/Library/Application
# Support on macOS: scripts/folders.sh).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_VOICEDESIGN:-$(data_home)/editbrain/voicedesign}}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-voicedesign.txt"
venv/bin/python -c "import qwen_tts, torch; print('Design a voice ready in $DIR', '(GPU)' if torch.cuda.is_available() else '(no GPU: slow)')"
