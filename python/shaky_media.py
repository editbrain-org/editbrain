"""Stabilization's test clip (docs/compositing-audio-spec.md, step 9): a camera that pans
slowly to the right and shakes, over a still textured scene, its path known exactly.

    <faces venv>/python python/shaky_media.py <out.mov>

96 frames at 24 fps, 1920 by 1080, ProRes 422 HQ. The scene is a 2600 by 1600 picture
made from a fixed seed (blurred noise at several scales, and blocks), and frame N is the
part of it a camera at path(N) sees: its center at the scene's center plus (x, y), turned
by `deg` degrees clockwise. motion(N) is how the picture moves from frame 0 to frame N (a
point of frame 0's picture at q is at motion(N) @ [q, 1] on frame N, pixels): what a
stabilize pass should find. The pan (2 pixels a frame) is the move to keep; the rest is
the shake to take out."""

import math
import subprocess
import sys

W, H, N, FPS = 1920, 1080, 96, 24
SW, SH = 2600, 1600


def pan(n):
    """The camera's intended move at frame n: (x, y, deg)."""
    return 2.0 * n, 0.0, 0.0


def path(n):
    """Where the camera is at frame n: its pan and its shake, (x, y, deg)."""
    px, py, pd = pan(n)
    x = px + 6.0 * math.sin(n * 1.3) + 4.0 * math.sin(n * 2.9 + 1.0)
    y = py + 5.0 * math.sin(n * 1.7 + 0.5) + 3.0 * math.sin(n * 3.7)
    deg = pd + 0.6 * math.sin(n * 0.9) + 0.3 * math.sin(n * 2.3 + 0.4)
    return x, y, deg


def camera(x, y, deg):
    """Frame pixel -> scene pixel, 3x3 (numpy), for a camera at (x, y, deg)."""
    import numpy as np
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    # Scene point = scene center + (x, y) + R(deg) (p - frame center).
    R = np.array([[c, -s], [s, c]])
    t = np.array([SW / 2 + x, SH / 2 + y]) - R @ np.array([W / 2, H / 2])
    m = np.eye(3)
    m[:2, :2], m[:2, 2] = R, t
    return m


def motion(n, way=path):
    """Frame 0's picture -> frame n's (pixels, 3x3): camera(n)^-1 camera(0)."""
    import numpy as np
    return np.linalg.inv(camera(*way(n))) @ camera(*way(0))


def scene():
    import cv2
    import numpy as np
    rng = np.random.default_rng(7)
    img = np.zeros((SH, SW), np.float32)
    for scale, amp in ((3, 0.25), (9, 0.3), (27, 0.3), (81, 0.25)):
        noise = rng.random((SH // scale + 2, SW // scale + 2)).astype(np.float32)
        img += amp * cv2.resize(noise, (SW, SH), interpolation=cv2.INTER_CUBIC)
    for _ in range(140):
        x, y = int(rng.integers(0, SW - 120)), int(rng.integers(0, SH - 120))
        w, h = int(rng.integers(20, 120)), int(rng.integers(20, 120))
        img[y:y + h, x:x + w] = img[y:y + h, x:x + w] * 0.4 + float(rng.random()) * 0.6
    img = cv2.GaussianBlur(img, (0, 0), 1.0)
    img = (img - img.min()) / (img.max() - img.min())
    tint = np.stack([img * 0.9 + 0.05, img * 0.8 + 0.1, img * 0.7 + 0.15], axis=-1)
    return (tint * 255).astype(np.float32)


def main(out):
    import cv2
    import numpy as np
    sc = scene()
    ff = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           # BT.709: FFmpeg turns RGB into Y'CbCr by BT.601 unless told, and the engine reads it as 709 (red came back 255,25,0).
                           "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                           "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", out], stdin=subprocess.PIPE)
    for n in range(N):
        m = camera(*path(n))
        frame = cv2.warpAffine(sc, m[:2], (W, H), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)
        ff.stdin.write(np.clip(frame + 0.5, 0, 255).astype(np.uint8).tobytes())
    ff.stdin.close()
    if ff.wait() != 0:
        sys.exit("ffmpeg failed")


if __name__ == "__main__":
    main(sys.argv[1])
