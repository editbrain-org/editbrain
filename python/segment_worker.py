"""Automatic masking's worker (docs/compositing-audio-spec.md, step 6): Meta's SAM 2.1
(Apache-2.0, in its own venv: scripts/segment_setup.sh) making a matte of an object from
the editor's clicks and following it through the shot. The engine runs it two ways.

As a pass ("segment", as pass_worker.py's and tapir_worker.py's are run):

    in:  {"kind": "segment", "path", "from", "to", "params": {"seed" the frame to go
          from (a frame with clicks), "prompts": [{"frame", "clicks": [[x, y, 1 in or 0
          out], ...]}, ...] (x, y shares of the picture; the file's frames), "out" the
          folder its mattes go in, "model" "small" | "base_plus", "memory_gb" (under 6:
          the frames and the model's memory kept in the machine's memory, not the card's)}}
    out: {"total": n}; for each frame, once its matte is written as out/<frame>.png (gray,
         the picture's size): {"frame": f, "s": [share of the picture kept]};
         {"done": true}; {"error"} if it can't go on.

It goes from the seed forward to b, then from the seed back to a (either may be the seed
itself), every frame with clicks it reads telling the model too.

As a server ({"serve": true} its first line), for SegmentAt's quick look at one frame:

    in:  {"op": "at", "path", "frame", "clicks", "out" (the file to write), "model",
          "memory_gb"} a line each; {"op": "quit"}
    out: {"at": frame, "out": file, "s": [share kept]} or {"at": frame, "error"}

The same frame asked again (other clicks) is answered from what the model saw of it last.
"""

import json
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)
from editbrain import text as TX  # noqa: E402  (the standard library only)

os.environ.setdefault("TQDM_DISABLE", "1")  # the model's progress bars: not on our stderr


def say(**kw):
    sys.stdout.write(json.dumps(kw) + "\n")
    sys.stdout.flush()


MODELS = {
    "small": ("configs/sam2.1/sam2.1_hiera_s.yaml", "sam2.1_hiera_small.pt"),
    "base_plus": ("configs/sam2.1/sam2.1_hiera_b+.yaml", "sam2.1_hiera_base_plus.pt"),
}


def home():
    return os.environ.get("EDITBRAIN_SEGMENT") or os.path.join(runtime.data_home(), "editbrain", "segment")


class Frames:
    """The file's frames lo to hi as the model reads them (resized to its square, the
    image net's mean taken off), read on as asked and kept small (bytes) once read."""

    def __init__(self, path, lo, hi, side, device):
        import cv2
        import torch
        self.cv2, self.torch = cv2, torch
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise RuntimeError(f"couldn't open {path}")
        self.lo, self.hi, self.side, self.device = lo, hi, side, device
        self.kept = {}
        self.next = None
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.mean = torch.tensor([0.485, 0.456, 0.406])[:, None, None]
        self.std = torch.tensor([0.229, 0.224, 0.225])[:, None, None]

    def __len__(self):
        return self.hi - self.lo + 1

    def read(self, f):
        if f in self.kept:
            return self.kept[f]
        if self.next != f:
            self.cap.set(self.cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = self.cap.read()
        if not ok:
            raise RuntimeError(TX.tr("couldn't read frame {frame}", frame=f))
        self.next = f + 1
        small = self.cv2.resize(self.cv2.cvtColor(img, self.cv2.COLOR_BGR2RGB), (self.side, self.side), interpolation=self.cv2.INTER_AREA)
        self.kept[f] = small
        return small

    def __getitem__(self, i):
        t = self.torch.from_numpy(self.read(self.lo + i)).permute(2, 0, 1).float() / 255.0
        return (t - self.mean) / self.std


def predictor(model, device):
    from sam2.build_sam import build_sam2_video_predictor
    cfg, weights = MODELS.get(model, MODELS["small"])
    path = os.path.join(home(), "models", weights)
    if not os.path.exists(path):
        raise RuntimeError(TX.tr("the {model} model isn't installed: run scripts/segment_setup.sh", model=model))
    return build_sam2_video_predictor(cfg, path, device=device)


def state_of(pred, frames, offload):
    """An inference state over `frames` (SAM2VideoPredictor.init_state, with our frames)."""
    import sam2.sam2_video_predictor as V
    keep = V.load_video_frames
    V.load_video_frames = lambda **kw: (frames, frames.height, frames.width)
    try:
        return pred.init_state(video_path="", offload_video_to_cpu=True, offload_state_to_cpu=offload)
    finally:
        V.load_video_frames = keep


def matte(logits):
    """The model's scores for a frame as a gray picture (the picture's size): 0 to 255,
    the edge a pixel or so soft where the scores cross."""
    import numpy as np
    import torch
    s = logits[0, 0].float()
    v = torch.clamp(s * 0.5 + 0.5, 0.0, 1.0)  # a score of -1 to 1 the edge's width
    return (v * 255.0 + 0.5).to(torch.uint8).cpu().numpy().astype(np.uint8)


def write(cv2, path, grey):
    tmp = path + ".part.png"
    if not cv2.imwrite(tmp, grey):
        raise RuntimeError(f"couldn't write {path}")
    os.replace(tmp, path)


def device_of():
    import torch
    if torch.cuda.is_available():
        # The same picture and clicks give the same matte each time: left to choose, cuDNN
        # picks its convolution by the memory free at the time.
        torch.backends.cudnn.benchmark = False
        torch.backends.cudnn.deterministic = True
        return torch.device("cuda")
    return torch.device("cpu")


def autocast(dev, p):
    """Half floats on the card unless "full" is asked for (EDITBRAIN_SEGMENT_FULL=1)."""
    import contextlib
    import torch
    if dev.type != "cuda" or p.get("full") or os.environ.get("EDITBRAIN_SEGMENT_FULL") == "1":
        return contextlib.nullcontext()
    return torch.autocast("cuda", dtype=torch.float16)


def clicks_of(c, frames):
    import numpy as np
    pts = np.array([[float(x) * frames.width, float(y) * frames.height] for x, y, *_ in c], dtype=np.float32)
    labels = np.array([int(k[2]) if len(k) > 2 else 1 for k in c], dtype=np.int32)
    return pts, labels


def run_pass(job):
    import cv2
    import torch
    p = job.get("params") or {}
    a, b = int(job["from"]), int(job["to"])
    lo, hi = min(a, b), max(a, b)
    seed = int(p.get("seed", a))
    seed = min(max(seed, lo), hi)
    out = p["out"]
    os.makedirs(out, exist_ok=True)
    dev = device_of()
    torch.set_grad_enabled(False)
    pred = predictor(p.get("model", "small"), dev)
    with autocast(dev, p):
        go(pred, job, p, lo, hi, seed, out, dev)


def go(pred, job, p, lo, hi, seed, out, dev):
    import cv2
    wa, wb = (int(x) for x in (p.get("write") or [lo, hi]))
    wa, wb = max(lo, min(wa, seed)), min(hi, max(wb, seed))
    frames = Frames(job["path"], lo, hi, pred.image_size, dev)
    state = state_of(pred, frames, float(p.get("memory_gb", 4)) < 6)
    prompts = [q for q in p.get("prompts") or [] if lo <= int(q["frame"]) <= hi and q.get("clicks")]
    if not any(int(q["frame"]) == seed for q in prompts):
        say(error=TX.tr("frame {frame} has no clicks to go from", frame=seed))
        return
    for q in prompts:
        pts, labels = clicks_of(q["clicks"], frames)
        pred.add_new_points_or_box(state, frame_idx=int(q["frame"]) - lo, obj_id=1, points=pts, labels=labels)
    say(total=wb - wa + 1)
    said = set()
    area = frames.width * frames.height
    for reverse, n in ((False, wb - seed), (True, seed - wa)):
        if n == 0 and (reverse or seed in said):
            continue
        for idx, _, logits in pred.propagate_in_video(state, start_frame_idx=seed - lo, max_frame_num_to_track=n, reverse=reverse):
            f = lo + idx
            if f in said:
                continue
            grey = matte(logits)
            write(cv2, os.path.join(out, f"{f}.png"), grey)
            said.add(f)
            say(frame=f, s=[round(float((grey > 127).sum()) / area, 5)])
            # Frames behind it aren't needed again going this way.
            for k in [k for k in frames.kept if (k < f - 16 if not reverse else k > f + 16) and k != seed]:
                del frames.kept[k]
    say(done=True)


def serve():
    import cv2
    import torch
    torch.set_grad_enabled(False)
    dev = device_of()
    preds = {}
    last = None  # (path, frame, model, state, frames)
    for line in sys.stdin:
        try:
            q = json.loads(line)
        except ValueError:
            continue
        if q.get("op") == "quit":
            return
        if q.get("op") != "at":
            continue
        f = int(q.get("frame", 0))
        try:
            model = q.get("model", "small")
            if model not in preds:
                preds.clear()
                last = None
                preds[model] = predictor(model, dev)
            pred = preds[model]
            if last and last[:3] == (q["path"], f, model):
                state, frames = last[3], last[4]
                pred.reset_state(state)
            else:
                frames = Frames(q["path"], f, f, pred.image_size, dev)
                state = state_of(pred, frames, float(q.get("memory_gb", 4)) < 6)
                last = (q["path"], f, model, state, frames)
            clicks = q.get("clicks") or []
            if not clicks:
                raise RuntimeError(TX.tr("no clicks"))
            pts, labels = clicks_of(clicks, frames)
            with autocast(dev, q):
                _, _, logits = pred.add_new_points_or_box(state, frame_idx=0, obj_id=1, points=pts, labels=labels)
            grey = matte(logits)
            os.makedirs(os.path.dirname(q["out"]), exist_ok=True)
            write(cv2, q["out"], grey)
            say(at=f, out=q["out"], s=[round(float((grey > 127).sum()) / (frames.width * frames.height), 5)])
        except Exception as e:  # noqa: BLE001
            say(at=f, error=f"{type(e).__name__}: {e}")


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    first = json.loads(sys.stdin.readline())
    if first.get("serve"):
        serve()
    else:
        run_pass(first)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        say(error=f"{type(e).__name__}: {e}")
