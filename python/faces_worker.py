"""The face worker: finds the faces in a picture file and tells whose they are, on this
machine. Run in its own venv (scripts/faces_setup.sh): OpenCV's YuNet finds faces,
SFace turns each into 128 numbers that are close for the same person.

    faces_worker.py FILE --out FILE.json [--fps 2] [--width 640] [--models DIR]

It reads `fps` frames a second, each seeked to on its own (the takes are often
all-intra, DNxHD or ProRes, so a few frames a second read a fraction of the file rather
than all of it over the network), made `width` wide, and writes:

    {"version", "fps", "width", "height" (as scanned), "duration" (s), "frames" (read),
     "faces": [[t (s), x, y, w, h (0..1 of the picture), score, embedding index]],
     "embeddings": base64 of float16 [n, 128] (unit length), "crops": {embedding index:
     base64 JPEG, 96 px} for a few of its clearest faces, each unlike the others,
     "seconds" (it took),
     "read_s", "find_s" (of that: reading frames, finding and describing faces)}

Progress on stderr: "progress k n" as frames are read. Exit 0 with the file written."""

import argparse
import base64
import json
import os
import sys
import time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)

MIN_SCORE = 0.82  # YuNet's confidence that it is a face
MIN_SIDE = 28  # pixels, at the scanned width: smaller faces are too small to tell apart


def models_dir(given):
    if given:
        return given
    base = os.environ.get("EDITBRAIN_FACES") or os.path.join(runtime.data_home(), "editbrain", "faces")
    return os.path.join(base, "models")


def scan(path, fps=2.0, width=640, models=None, progress=None):
    import cv2
    import numpy as np
    m = models_dir(models)
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError(f"can't read {path}")
    rate = cap.get(cv2.CAP_PROP_FPS) or 24.0
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    src_w, src_h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    duration = count / rate if rate else 0.0
    w = min(width, src_w) if src_w else width
    h = int(round(src_h * w / src_w / 2)) * 2 if src_w else width * 9 // 16
    det = cv2.FaceDetectorYN.create(os.path.join(m, "face_detection_yunet_2023mar.onnx"), "", (w, h), MIN_SCORE, 0.3, 50)
    rec = cv2.FaceRecognizerSF.create(os.path.join(m, "face_recognition_sface_2021dec.onnx"), "")
    step = max(1, int(round(rate / fps)))
    wanted = list(range(0, count, step))
    faces, embs = [], []
    t0 = time.perf_counter()
    read_s = find_s = 0.0
    pos = -1
    for k, fno in enumerate(wanted):
        a = time.perf_counter()
        if fno != pos + 1:
            cap.set(cv2.CAP_PROP_POS_FRAMES, fno)
        ok, frame = cap.read()
        pos = fno
        b = time.perf_counter()
        read_s += b - a
        if not ok:
            continue
        small = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
        _, found = det.detect(small)
        if found is not None:
            for f in found:
                x, y, fw, fh, score = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])
                if min(fw, fh) < MIN_SIDE:
                    continue
                crop = rec.alignCrop(small, f)
                e = rec.feature(crop).flatten().astype("float32")
                n = float(np.linalg.norm(e)) or 1.0
                embs.append((e / n).astype("float16"))
                faces.append([round(fno / rate, 3), round(x / w, 4), round(y / h, 4), round(fw / w, 4), round(fh / h, 4), round(score, 3), len(embs) - 1])
        find_s += time.perf_counter() - b
        if progress and (k % 10 == 0 or k == len(wanted) - 1):
            progress(k + 1, len(wanted))
    cap.release()
    arr = np.stack(embs) if embs else np.zeros((0, 128), dtype="float16")
    crops = pick_crops(path, faces, arr, rate, w, h)
    return {"version": 1, "fps": rate / step, "width": w, "height": h, "duration": round(duration, 3), "frames": len(wanted),
            "faces": faces, "embeddings": base64.b64encode(arr.tobytes()).decode(), "crops": crops, "seconds": round(time.perf_counter() - t0, 3),
            "read_s": round(read_s, 3), "find_s": round(find_s, 3)}


CROPS = 12  # pictures kept a take: the clearest face of each person seen in it, those seen most first (the People list)
CROP_SIDE = 96


def pick_crops(path, faces, arr, rate, w, h):
    """A few faces as small JPEGs: {embedding index: base64}, the clearest first, each unlike
    those already kept (another person, or the same one far from the others)."""
    import cv2
    import numpy as np
    if not faces:
        return {}
    # The take's faces grouped as people are (alike faces together), the clearest face of
    # each group kept, the groups seen most first: every person in the take has a picture.
    groups = []  # [centroid, count, best face]
    for f in faces:
        e = arr[f[6]].astype("float32")
        sims = [float(np.dot(e, g[0])) for g in groups]
        j = int(np.argmax(sims)) if sims else -1
        clear = f[5] * f[3] * f[4]
        if j >= 0 and sims[j] >= 0.40:
            g = groups[j]
            c = g[0] * g[1] + e
            g[0], g[1] = c / (np.linalg.norm(c) or 1.0), g[1] + 1
            if clear > g[2][5] * g[2][3] * g[2][4]:
                g[2] = f
        else:
            groups.append([e, 1, f])
    kept = [g[2] for g in sorted(groups, key=lambda g: -g[1])[:CROPS]]
    out = {}
    cap = cv2.VideoCapture(path)
    for f in kept:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(f[0] * rate)))
        ok, frame = cap.read()
        if not ok:
            continue
        fh, fw = frame.shape[:2]
        cx, cy = (f[1] + f[3] / 2) * fw, (f[2] + f[4] / 2) * fh
        side = max(f[3] * fw, f[4] * fh) * 1.3
        x0, y0 = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
        x1, y1 = int(min(fw, cx + side / 2)), int(min(fh, cy + side / 2))
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        crop = cv2.resize(frame[y0:y1, x0:x1], (CROP_SIDE, CROP_SIDE), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if ok:
            out[str(f[6])] = base64.b64encode(jpg.tobytes()).decode()
    cap.release()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--models")
    a = ap.parse_args()

    def progress(k, n):
        print(f"progress {k} {n}", file=sys.stderr, flush=True)
    got = scan(a.file, a.fps, a.width, a.models, progress)
    tmp = a.out + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(got, f)
    os.replace(tmp, a.out)
    print(json.dumps({k: got[k] for k in ("frames", "duration", "seconds", "read_s", "find_s")} | {"faces": len(got["faces"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
