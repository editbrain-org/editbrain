#!/usr/bin/env bash
# Automatic masking's venv and models: scripts/segment_setup.sh [folder]
# About 3 GB (PyTorch with CUDA, shared by uv with the learned tracker's and the
# transcription tools') and SAM 2.1's small (184 MB) and base-plus (324 MB) weights (Meta,
# Apache-2.0). Nothing runs anywhere but here. sam2 is installed from Meta's repository at
# a fixed commit, without its optional CUDA extension (only a post-processing step that
# fills small holes uses it; the masks are the same without).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_SEGMENT:-$(data_home)/editbrain/segment}}
SAM2=${SAM2_COMMIT:-2b90b9f5ceec907a1c18123530e92e794ad901a4}  # the commit of main the setup is pinned to
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR/models"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-segment.txt"
SAM2_BUILD_CUDA=0 uv pip install -q --python venv/bin/python --no-deps "SAM-2 @ git+https://github.com/facebookresearch/sam2.git@$SAM2"
BASE=https://dl.fbaipublicfiles.com/segment_anything_2/092824
# Their sha256.
for pair in "sam2.1_hiera_small.pt ${SAM2_SMALL_SHA:-6d1aa6f30de5c92224f8172114de081d104bbd23dd9dc5c58996f0cad5dc4d38}" "sam2.1_hiera_base_plus.pt ${SAM2_BASE_PLUS_SHA:-a2345aede8715ab1d5d31b4a509fb160c5a4af1970f199d9054ccfb746c004c5}"; do
    set -- $pair
    if [ ! -s "models/$1" ]; then
        curl -fsSL -o "models/$1.part" "$BASE/$1"
        mv "models/$1.part" "models/$1"
    fi
    echo "$2  models/$1" | sha256sum -c --status || { echo "models/$1: not the file expected"; rm -f "models/$1"; exit 1; }
done
venv/bin/python -c "
import torch
from sam2.build_sam import build_sam2_video_predictor
p = build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_s.yaml', 'models/sam2.1_hiera_small.pt', device='cuda' if torch.cuda.is_available() else 'cpu')
print('automatic masking ready in $DIR (SAM 2.1 small and base plus, torch', torch.__version__ + ',', 'CUDA)' if torch.cuda.is_available() else 'CPU only)')"
