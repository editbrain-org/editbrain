#!/usr/bin/env bash
# The face worker's venv and models (face recognition at ingest): scripts/faces_setup.sh [folder]
# About 80 MB: OpenCV (headless) and numpy, and two small models from the OpenCV model
# zoo: YuNet finds faces (0.2 MB), SFace tells whose they are (37 MB). Nothing runs
# anywhere but here.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
. "$REPO/scripts/folders.sh"
DIR=${1:-${EDITBRAIN_FACES:-$(data_home)/editbrain/faces}}
command -v uv >/dev/null || { echo "uv is needed (https://docs.astral.sh/uv/)"; exit 1; }
mkdir -p "$DIR/models"
cd "$DIR"
[ -x venv/bin/python ] || uv venv -q --python 3.12 venv
uv pip install -q --python venv/bin/python -r "$REPO/scripts/requirements-faces.txt"
ZOO=https://github.com/opencv/opencv_zoo/raw/main/models
# Whether the "sha256  file" lines read are right, quietly (macOS's sha256sum has no
# --status: its shasum has it).
sums_ok() {
    if [ "$(uname)" = Darwin ]; then shasum -a 256 -c -s; else sha256sum -c --status; fi
}
fetch() {  # name url sha256
    if [ ! -s "models/$1" ] || ! echo "$3  models/$1" | sums_ok; then
        curl -fsSL -o "models/$1.part" "$2"
        echo "$3  models/$1.part" | sums_ok || { echo "models/$1: not the file expected"; rm -f "models/$1.part"; exit 1; }
        mv "models/$1.part" "models/$1"
    fi
}
fetch face_detection_yunet_2023mar.onnx "$ZOO/face_detection_yunet/face_detection_yunet_2023mar.onnx" "${YUNET_SHA:-8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4}"
fetch face_recognition_sface_2021dec.onnx "$ZOO/face_recognition_sface/face_recognition_sface_2021dec.onnx" "${SFACE_SHA:-0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79}"
venv/bin/python -c "import cv2; d=cv2.FaceDetectorYN.create('models/face_detection_yunet_2023mar.onnx','',(320,320)); r=cv2.FaceRecognizerSF.create('models/face_recognition_sface_2021dec.onnx',''); print('face worker ready in $DIR (OpenCV', cv2.__version__ + ')')"
