#!/usr/bin/env bash
# Optical flow for speed changes (python/flow_worker.py): its venv and its two models,
# scripts/flow_setup.sh [folder]. PyTorch with CUDA (about 3 GB, shared by uv with the
# learned tracker's and the transcriber's), RIFE 4.25's weights (Practical-RIFE, MIT; 25 MB,
# only flownet.pkl kept: the network's code is our own, in the worker) and FILM as
# TorchScript (dajes/frame-interpolation-pytorch v1.0.2, Apache-2.0; 69 MB, half precision).
# Nothing runs anywhere but here.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_FLOW:-$(data_home)/editbrain/flow}}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR/models/rife425" "$DIR/models/film"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-flow.txt"
fetch() {  # url file sha256
    if [ ! -s "$2" ] || ! echo "$3  $2" | sha256sum -c --status; then
        curl -fsSL -o "$2.part" "$1"
        echo "$3  $2.part" | sha256sum -c --status || { echo "$2: not the file expected"; rm -f "$2.part"; exit 1; }
        mv "$2.part" "$2"
    fi
}
# RIFE 4.25: its author gives it on Google Drive only (refused to scripts); this mirror's
# file checked by its hash.
fetch "https://huggingface.co/Bash2X/RIFE-Models/resolve/main/RIFE_v4.25.zip" models/rife425/RIFE_v4.25.zip e63d481b7ae5d4a4e6ad7ac5b410ff78f3bf7be3b51b2e38ca8152747abde5b4
if [ ! -s models/rife425/flownet.pkl ]; then
    venv/bin/python -I -c "import zipfile; open('models/rife425/flownet.pkl', 'wb').write(zipfile.ZipFile('models/rife425/RIFE_v4.25.zip').read('train_log/flownet.pkl'))"
fi
fetch "https://github.com/dajes/frame-interpolation-pytorch/releases/download/v1.0.2/film_net_fp16.pt" models/film/film_net_fp16.pt 5d48a9c8f1032f046d7dfcbed40299d51e615b4bd8bbfbb36a83c9a49c76aca9
venv/bin/python -c "
import torch
print('optical flow ready in $DIR (RIFE 4.25, FILM; torch', torch.__version__ + ',', 'CUDA)' if torch.cuda.is_available() else 'CPU only: slow)')"
