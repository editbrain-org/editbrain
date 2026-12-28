"""Optical flow for speed changes (docs/speed-spec.md, step 5): the frames a retimed item
shows, made from its clip by following the motion between the two frames either side of
each moment, written as a picture file the item plays in place of its clip. Run in its own
venv (scripts/flow_setup.sh: PyTorch with CUDA), by the engine or by hand:

    flow_worker.py < job.json

    job: {"path": the clip's file, "at": [x, ...] each output frame's place in the clip
          (in its frames; 10.5 is halfway between frames 10 and 11), "out": the file to
          write (.mov, DNxHR HQX 10-bit), "rate": [num, den] its frames a second,
          "method": "rife" (the default) or "film" (large motion)}
    out (a line of JSON each): {"total": n}, {"done": k} as frames are written,
          {"finished": path}; {"error": why} if it can't go on.

The places must not go backwards: the engine asks for a backwards item's frames forwards
and plays the file backwards. A place on a frame of the clip's own is that frame as it is.

RIFE 4.25: the network below is Practical-RIFE's IFNet (train_log/IFNet_HDv3.py at
version 4.25, and model/warplayer.py's warp), written out again here for inference alone so
no downloaded code is run; its weights load as tensors only (torch.load, weights_only).

    Practical-RIFE: MIT License, Copyright (c) 2021 hzwer.
    Permission is hereby granted, free of charge, to any person obtaining a copy of this
    software and associated documentation files (the "Software"), to deal in the Software
    without restriction, including without limitation the rights to use, copy, modify,
    merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
    permit persons to whom the Software is furnished to do so, subject to the following
    conditions: The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS",
    WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED.

FILM (large motion): Google's FILM as TorchScript (dajes/frame-interpolation-pytorch,
Apache-2.0, after google-research/frame-interpolation), run as compiled."""

import json
import math
import os
import subprocess
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)
from editbrain import text as TX  # noqa: E402  (the standard library only)


def say(**kw):
    sys.stdout.write(json.dumps(kw) + "\n")
    sys.stdout.flush()


def home():
    return os.environ.get("EDITBRAIN_FLOW") or os.path.join(runtime.data_home(), "editbrain", "flow")


def rife_model(torch, dev):
    nn, F = torch.nn, torch.nn.functional
    grids = {}

    def warp(x, flow):
        k = (str(flow.device), tuple(flow.size()))
        if k not in grids:
            h = torch.linspace(-1.0, 1.0, flow.shape[3], device=flow.device).view(1, 1, 1, flow.shape[3]).expand(flow.shape[0], -1, flow.shape[2], -1)
            v = torch.linspace(-1.0, 1.0, flow.shape[2], device=flow.device).view(1, 1, flow.shape[2], 1).expand(flow.shape[0], -1, -1, flow.shape[3])
            grids[k] = torch.cat([h, v], 1).to(flow.dtype)
        flow = torch.cat([flow[:, 0:1] / ((x.shape[3] - 1.0) / 2.0), flow[:, 1:2] / ((x.shape[2] - 1.0) / 2.0)], 1)
        g = (grids[k] + flow).permute(0, 2, 3, 1)
        return F.grid_sample(input=x, grid=g, mode="bilinear", padding_mode="border", align_corners=True)

    def conv(i, o, k=3, s=1, p=1, d=1):
        return nn.Sequential(nn.Conv2d(i, o, k, s, p, dilation=d, bias=True), nn.LeakyReLU(0.2, True))

    class Head(nn.Module):
        def __init__(self):
            super().__init__()
            self.cnn0 = nn.Conv2d(3, 16, 3, 2, 1)
            self.cnn1 = nn.Conv2d(16, 16, 3, 1, 1)
            self.cnn2 = nn.Conv2d(16, 16, 3, 1, 1)
            self.cnn3 = nn.ConvTranspose2d(16, 4, 4, 2, 1)
            self.relu = nn.LeakyReLU(0.2, True)

        def forward(self, x):
            x = self.relu(self.cnn0(x))
            x = self.relu(self.cnn1(x))
            x = self.relu(self.cnn2(x))
            return self.cnn3(x)

    class ResConv(nn.Module):
        def __init__(self, c):
            super().__init__()
            self.conv = nn.Conv2d(c, c, 3, 1, 1, dilation=1, groups=1)
            self.beta = nn.Parameter(torch.ones((1, c, 1, 1)), requires_grad=True)
            self.relu = nn.LeakyReLU(0.2, True)

        def forward(self, x):
            return self.relu(self.conv(x) * self.beta + x)

    class IFBlock(nn.Module):
        def __init__(self, i, c=64):
            super().__init__()
            self.conv0 = nn.Sequential(conv(i, c // 2, 3, 2, 1), conv(c // 2, c, 3, 2, 1))
            self.convblock = nn.Sequential(*[ResConv(c) for _ in range(8)])
            self.lastconv = nn.Sequential(nn.ConvTranspose2d(c, 4 * 13, 4, 2, 1), nn.PixelShuffle(2))

        def forward(self, x, flow=None, scale=1):
            x = F.interpolate(x, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
            if flow is not None:
                flow = F.interpolate(flow, scale_factor=1.0 / scale, mode="bilinear", align_corners=False) * 1.0 / scale
                x = torch.cat((x, flow), 1)
            feat = self.convblock(self.conv0(x))
            tmp = F.interpolate(self.lastconv(feat), scale_factor=scale, mode="bilinear", align_corners=False)
            return tmp[:, :4] * scale, tmp[:, 4:5], tmp[:, 5:]

    class IFNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.block0 = IFBlock(7 + 8, c=192)
            self.block1 = IFBlock(8 + 4 + 8 + 8, c=128)
            self.block2 = IFBlock(8 + 4 + 8 + 8, c=96)
            self.block3 = IFBlock(8 + 4 + 8 + 8, c=64)
            self.block4 = IFBlock(8 + 4 + 8 + 8, c=32)
            self.encode = Head()

        def forward(self, img0, img1, timestep, scale_list):
            timestep = (img0[:, :1].clone() * 0 + 1) * timestep
            f0, f1 = self.encode(img0), self.encode(img1)
            w0, w1, flow, mask, feat = img0, img1, None, None, None
            for i, block in enumerate([self.block0, self.block1, self.block2, self.block3, self.block4]):
                if flow is None:
                    flow, mask, feat = block(torch.cat((img0, img1, f0, f1, timestep), 1), None, scale=scale_list[i])
                else:
                    fd, m0, feat = block(torch.cat((w0, w1, warp(f0, flow[:, :2]), warp(f1, flow[:, 2:4]), timestep, mask, feat), 1), flow, scale=scale_list[i])
                    mask, flow = m0, flow + fd
                w0, w1 = warp(img0, flow[:, :2]), warp(img1, flow[:, 2:4])
            mask = torch.sigmoid(mask)
            return w0 * mask + w1 * (1 - mask)

    net = IFNet()
    state = torch.load(os.path.join(home(), "models", "rife425", "flownet.pkl"), map_location="cpu", weights_only=True)
    state = {k.replace("module.", ""): v for k, v in state.items()}
    net.load_state_dict(state, strict=False)
    net = net.to(dev).eval()
    if dev.type == "cuda":
        net = net.half()
    return net


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    job = json.loads(sys.stdin.readline())
    import numpy as np
    import torch
    torch.set_grad_enabled(False)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    half = dev.type == "cuda"
    at = [float(x) for x in job["at"]]
    if any(b < a for a, b in zip(at, at[1:])):
        say(error="the places go backwards: read forwards and written the other way round by the caller")  # not text: the caller's fault, not a person's
        return
    method = job.get("method", "rife")
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", job["path"]],
                           capture_output=True, text=True)
    w, h = (int(v) for v in probe.stdout.strip().splitlines()[0].split(",")[:2])
    lo, hi = int(math.floor(at[0])), int(math.floor(at[-1])) + 1
    say(total=len(at))
    if method == "film":
        model = torch.jit.load(os.path.join(home(), "models", "film", "film_net_fp16.pt"), map_location="cpu").eval().to(dev)
        model = model.half() if half else model.float()
    else:
        model = rife_model(torch, dev)
    # The clip read from frame lo on, 16 bits a channel, as it is stored (its own matrix).
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-i", job["path"], "-vf", f"select='gte(n\\,{lo})'", "-fps_mode", "passthrough",
                           "-frames:v", str(hi - lo + 1), "-f", "rawvideo", "-pix_fmt", "rgb48le", "-"], stdout=subprocess.PIPE)
    num, den = job["rate"]
    wr = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-s", f"{w}x{h}", "-r", f"{num}/{den}", "-i", "-",
                           # BT.709: FFmpeg turns RGB into Y'CbCr by BT.601 unless told, and the engine reads it as 709 (red came back 255,25,0).
                           "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "dnxhd", "-profile:v", "dnxhr_hqx", "-pix_fmt", "yuv422p10le", "-colorspace", "bt709", "-color_primaries", "bt709",
                           "-color_trc", "bt709", job["out"] + ".part.mov"], stdin=subprocess.PIPE)
    size = w * h * 3 * 2
    frames = {}  # clip frame -> its picture (uint16 h x w x 3)
    next_read = lo
    # The pictures padded for the networks: RIFE a multiple of 128 at scale 1 (64 for FILM).
    m = 64 if method == "film" else 128
    ph, pw = (h + m - 1) // m * m, (w + m - 1) // m * m
    scale = 1.0 if w * h <= 2560 * 1440 else 0.5

    def tensor(img):
        t = torch.from_numpy(img.astype(np.float32) / 65535.0).permute(2, 0, 1)[None].to(dev)
        t = t.half() if half else t
        return torch.nn.functional.pad(t, (0, pw - w, 0, ph - h))

    def frame(n):
        nonlocal next_read
        while next_read <= n:
            raw = rd.stdout.read(size)
            if len(raw) < size:
                return frames.get(min(next_read - 1, n))  # past the clip's end: its last
            frames[next_read] = np.frombuffer(raw, np.uint16).reshape(h, w, 3)
            next_read += 1
        return frames.get(n)

    for k, x in enumerate(at):
        f = int(math.floor(x))
        t = x - f
        a = frame(f)
        if a is None:
            say(error=TX.tr("the clip has no frame {frame}", frame=f))
            return
        if t < 1e-4:
            out = a
        else:
            b = frame(f + 1)
            b = a if b is None else b
            i0, i1 = tensor(a), tensor(b)
            if method == "film":
                y = model(i0, i1, i0.new_full((1, 1), t))
            else:
                y = model(i0, i1, t, [16 / scale, 8 / scale, 4 / scale, 2 / scale, 1 / scale])
            out = (y[0, :, :h, :w].float().clamp(0, 1).permute(1, 2, 0).cpu().numpy() * 65535.0 + 0.5).astype(np.uint16)
        wr.stdin.write(np.ascontiguousarray(out).tobytes())
        for old in [n for n in frames if n < f]:
            del frames[old]
        if k % 8 == 0:
            say(done=k + 1)
    wr.stdin.close()
    wr.wait()
    rd.kill()
    if wr.returncode != 0:
        say(error=TX.tr("writing the picture file failed"))
        return
    os.replace(job["out"] + ".part.mov", job["out"])
    say(finished=job["out"])


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        say(error=f"{type(e).__name__}: {e}")
