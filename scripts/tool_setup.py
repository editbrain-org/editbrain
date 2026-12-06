"""The tools' environments, made on either system: what scripts/<tool>_setup.sh does on Linux,
in Python, so Windows builds the same environments (docs/windows.md, Parity 6).

    python scripts/tool_setup.py <tool> [folder]      # avid, faces, flow, segment, solve, speech, tracker, voicedesign
    python scripts/tool_setup.py --list

Each: a Python 3.12 environment made by uv in <folder>\\venv (Windows: venv\\Scripts\\python.exe),
the same requirements file as the shell script installs, the same packages pinned to the same
commits, the same model files fetched and checked by the same SHA-256, and the same check that
it imports. <folder> is the tool's environment variable (EDITBRAIN_FACES, ...), else
editbrain\\<tool> in the data folder (%LOCALAPPDATA% on Windows, ~/Library/Application Support on macOS, ~/.local/share on Linux: editbrain.runtime.data_home), as
the engine and the shell look for it. Steps done already are skipped, as the scripts skip them.

uv is needed (https://docs.astral.sh/uv/): `uv` on the PATH, else `python -m uv`.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "python", "editbrain_api"))
from editbrain import runtime  # noqa: E402
WINDOWS = os.name == "nt"
ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models"
SAM2_BASE = "https://dl.fbaipublicfiles.com/segment_anything_2/092824"


def env(name, default):
    return os.environ.get(name) or default


# Each tool as its shell script has it: its folder's variable, its requirements, packages from
# a repository at a fixed commit (with any variable set while they build), its model files
# (folder, name, url, sha256), and the check that it imports (run in the tool's folder).
TOOLS = {
    "avid": dict(var="EDITBRAIN_AVID", req="requirements-avid.txt", size="about 60 MB",
                 check="import avb, aaf2, mypy; print('Avid converter ready in', __import__('os').getcwd())"),
    "faces": dict(var="EDITBRAIN_FACES", req="requirements-faces.txt", size="about 80 MB", dirs=["models"],
                  models=[("models", "face_detection_yunet_2023mar.onnx", f"{ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                           env("YUNET_SHA", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4")),
                          ("models", "face_recognition_sface_2021dec.onnx", f"{ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                           env("SFACE_SHA", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"))],
                  check=("import cv2; d=cv2.FaceDetectorYN.create('models/face_detection_yunet_2023mar.onnx','',(320,320));"
                         " r=cv2.FaceRecognizerSF.create('models/face_recognition_sface_2021dec.onnx','');"
                         " print('face worker ready (OpenCV', cv2.__version__ + ')')")),
    "flow": dict(var="EDITBRAIN_FLOW", req="requirements-flow.txt", size="about 3 GB", dirs=["models/rife425", "models/film"],
                 models=[("models/rife425", "RIFE_v4.25.zip", "https://huggingface.co/Bash2X/RIFE-Models/resolve/main/RIFE_v4.25.zip",
                          "e63d481b7ae5d4a4e6ad7ac5b410ff78f3bf7be3b51b2e38ca8152747abde5b4"),
                         ("models/film", "film_net_fp16.pt", "https://github.com/dajes/frame-interpolation-pytorch/releases/download/v1.0.2/film_net_fp16.pt",
                          "5d48a9c8f1032f046d7dfcbed40299d51e615b4bd8bbfbb36a83c9a49c76aca9")],
                 unzip=("models/rife425/RIFE_v4.25.zip", "train_log/flownet.pkl", "models/rife425/flownet.pkl"),
                 check=("import torch; print('optical flow ready (RIFE 4.25, FILM; torch', torch.__version__ + ',',"
                        " 'CUDA)' if torch.cuda.is_available() else 'CPU only: slow)')")),
    "segment": dict(var="EDITBRAIN_SEGMENT", req="requirements-segment.txt", size="about 3.5 GB", dirs=["models"],
                    git=[(f"SAM-2 @ git+https://github.com/facebookresearch/sam2.git@{env('SAM2_COMMIT', '2b90b9f5ceec907a1c18123530e92e794ad901a4')}",
                          {"SAM2_BUILD_CUDA": "0"})],
                    models=[("models", "sam2.1_hiera_small.pt", f"{SAM2_BASE}/sam2.1_hiera_small.pt",
                             env("SAM2_SMALL_SHA", "6d1aa6f30de5c92224f8172114de081d104bbd23dd9dc5c58996f0cad5dc4d38")),
                            ("models", "sam2.1_hiera_base_plus.pt", f"{SAM2_BASE}/sam2.1_hiera_base_plus.pt",
                             env("SAM2_BASE_PLUS_SHA", "a2345aede8715ab1d5d31b4a509fb160c5a4af1970f199d9054ccfb746c004c5"))],
                    check=("import torch\nfrom sam2.build_sam import build_sam2_video_predictor\n"
                           "p = build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_s.yaml', 'models/sam2.1_hiera_small.pt',"
                           " device='cuda' if torch.cuda.is_available() else 'cpu')\n"
                           "print('automatic masking ready (SAM 2.1 small and base plus, torch', torch.__version__ + ',',"
                           " 'CUDA)' if torch.cuda.is_available() else 'CPU only)')")),
    "solve": dict(var="EDITBRAIN_SOLVE", req="requirements-solve.txt", size="about 150 MB",
                  check="import pycolmap, cv2; print('3D solve ready (COLMAP', pycolmap.__version__, '· OpenCV', cv2.__version__ + ')')"),
    "speech": dict(var="EDITBRAIN_SPEECH", req="requirements-speech.txt", override="overrides-speech.txt", size="about 6 GB, and a 2 GB voice model on first use",
                   check="import chatterbox, torch; print('speech worker ready', '(GPU)' if torch.cuda.is_available() else '(no GPU: slow)')"),
    "tracker": dict(var="EDITBRAIN_TRACKER", req="requirements-tracker.txt", size="about 3.2 GB", dirs=["models"],
                    git=[(f"tapnet @ git+https://github.com/google-deepmind/tapnet.git@{env('TAPNET_COMMIT', 'ceedd60bb9f6c9f7c74796e4445aff6c6ddf7c9b')}", {})],
                    models=[("models", "bootstapir_checkpoint_v2.pt", "https://storage.googleapis.com/dm-tapnet/bootstap/bootstapir_checkpoint_v2.pt",
                             env("TAPIR_SHA", "8493c7a69e02c85b9382fbb3c7b8b539b36bc08ede744b9e99feb739a0129f4b"))],
                    check=("import torch\nfrom tapnet.torch import tapir_model\nm = tapir_model.TAPIR(pyramid_level=1)\n"
                           "m.load_state_dict(torch.load('models/bootstapir_checkpoint_v2.pt', map_location='cpu'))\n"
                           "print('learned tracker ready (BootsTAPIR, torch', torch.__version__ + ',',"
                           " 'CUDA)' if torch.cuda.is_available() else 'CPU only)')")),
    "voicedesign": dict(var="EDITBRAIN_VOICEDESIGN", req="requirements-voicedesign.txt", size="about 6 GB, and a 4 GB model on first use",
                        check="import qwen_tts, torch; print('Design a voice ready', '(GPU)' if torch.cuda.is_available() else '(no GPU: slow)')"),
}


def data_home():
    return runtime.data_home()


def venv_python(venv):
    return os.path.join(venv, "Scripts", "python.exe") if WINDOWS else os.path.join(venv, "bin", "python")


def uv():
    """uv's command: on the PATH, else run by this Python as a module."""
    if shutil.which("uv"):
        return ["uv"]
    if subprocess.run([sys.executable, "-m", "uv", "--version"], capture_output=True).returncode == 0:
        return [sys.executable, "-m", "uv"]
    sys.exit("uv is needed (https://docs.astral.sh/uv/)")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(folder, name, url, want):
    """models/<name>, fetched unless there with the hash expected, and checked by it."""
    path = os.path.join(folder, name)
    if os.path.exists(path) and os.path.getsize(path) > 0 and sha256(path) == want:
        return
    part = path + ".part"
    print(f"fetching {name}", flush=True)
    with urllib.request.urlopen(url) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    if sha256(part) != want:
        os.remove(part)
        sys.exit(f"{name}: not the file expected")
    os.replace(part, path)


def setup(name, folder):
    t = TOOLS[name]
    folder = os.path.abspath(folder or os.environ.get(t["var"]) or os.path.join(data_home(), "editbrain", name))
    for d in [""] + t.get("dirs", []):
        os.makedirs(os.path.join(folder, d), exist_ok=True)
    os.chdir(folder)
    u = uv()
    py = venv_python("venv")
    if not os.path.exists(py):
        subprocess.run(u + ["venv", "-q", "--python", "3.12", "venv"], check=True)
    req = os.path.join(REPO, "scripts", t["req"])
    torch = runtime.cuda_torch(req)  # Windows: CUDA's torch first, as Linux's PyPI gives
    if torch:
        subprocess.run(u + ["pip", "install", "-q", "--python", py] + torch, check=True)
    over = ["--override", os.path.join(REPO, "scripts", t["override"])] if "override" in t else []
    subprocess.run(u + ["pip", "install", "-q", "--python", py, "-r", req] + over, check=True)
    for spec, extra in t.get("git", []):
        subprocess.run(u + ["pip", "install", "-q", "--python", py, "--no-deps", spec], check=True, env=dict(os.environ, **extra))
    for sub, file, url, want in t.get("models", []):
        fetch(sub, file, url, want)
    if "unzip" in t:
        zf, member, out = t["unzip"]
        if not (os.path.exists(out) and os.path.getsize(out) > 0):
            with zipfile.ZipFile(zf) as z, open(out, "wb") as f:
                f.write(z.read(member))
    subprocess.run([py, "-c", t["check"]], check=True)
    print(f"{name}: ready in {folder}")


def main():
    ap = argparse.ArgumentParser(description="Make a tool's environment, as scripts/<tool>_setup.sh does on Linux.")
    ap.add_argument("tool", nargs="?", choices=sorted(TOOLS))
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--list", action="store_true", help="the tools, and what each takes")
    a = ap.parse_args()
    if a.list or not a.tool:
        for n, t in sorted(TOOLS.items()):
            print(f"{n:10} {t['size']:45} ${t['var']}")
        return
    setup(a.tool, a.folder)


if __name__ == "__main__":
    main()
