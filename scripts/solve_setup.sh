#!/usr/bin/env bash
# The 3D camera solve's venv: scripts/solve_setup.sh [folder]
# About 150 MB: COLMAP's Python bindings (pycolmap, with GLOMAP's global mapper), OpenCV
# (headless) and numpy. Nothing runs anywhere but here.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_SOLVE:-$(data_home)/editbrain/solve}}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-solve.txt"
venv/bin/python -c "import pycolmap, cv2; print('3D solve ready in $DIR (COLMAP', pycolmap.__version__, '· OpenCV', cv2.__version__ + ')')"
