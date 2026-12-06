#!/usr/bin/env bash
# The learned point tracker's venv and model: scripts/tracker_setup.sh [folder]
# About 3 GB (PyTorch with CUDA, as the transcription tools have; uv shares the files)
# and BootsTAPIR's weights (DeepMind, Apache-2.0, 219 MB). Nothing runs anywhere but here.
# tapnet is installed from DeepMind's repository at a fixed commit, without its JAX
# training dependencies: only its PyTorch model is used.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_TRACKER:-$(data_home)/editbrain/tracker}}
TAPNET=${TAPNET_COMMIT:-ceedd60bb9f6c9f7c74796e4445aff6c6ddf7c9b}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR/models"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-tracker.txt"
uv pip install -q --python venv/bin/python --no-deps "tapnet @ git+https://github.com/google-deepmind/tapnet.git@$TAPNET"
CKPT=bootstapir_checkpoint_v2.pt
if [ ! -s "models/$CKPT" ]; then
    curl -fsSL -o "models/$CKPT.part" "https://storage.googleapis.com/dm-tapnet/bootstap/$CKPT"
    mv "models/$CKPT.part" "models/$CKPT"
fi
SHA=${TAPIR_SHA:-8493c7a69e02c85b9382fbb3c7b8b539b36bc08ede744b9e99feb739a0129f4b}  # the checkpoint's sha256
echo "$SHA  models/$CKPT" | sha256sum -c --status || { echo "models/$CKPT: not the file expected"; rm -f "models/$CKPT"; exit 1; }
venv/bin/python -c "
import torch
from tapnet.torch import tapir_model
m = tapir_model.TAPIR(pyramid_level=1)
m.load_state_dict(torch.load('models/$CKPT', map_location='cpu'))
print('learned tracker ready in $DIR (BootsTAPIR, torch', torch.__version__ + ',', 'CUDA)' if torch.cuda.is_available() else 'CPU only)')"
