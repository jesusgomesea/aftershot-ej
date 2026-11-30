"""Per-photo analysis: sharpness, exposure, contrast, faces, eyes and a perceptual hash.

Runs inside worker processes, so everything here must be picklable and import-light.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

import cv2
import numpy as np
from PIL import Image, ImageOps

ANALYSIS_SIZE = 1600   # long side used for measurements
THUMB_SIZE = 420       # long side of cached thumbnails
EYE_MIN_FACE_PX = 56   # faces smaller than this are too small to judge eyes

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}

_detector = None


def resource_path(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    if hasattr(sys, "_MEIPASS"):
        base = os.path.join(base, "pickshot")
    return os.path.join(base, *parts)


def _get_detector():
    global _detector
    if _detector is None:
        model = resource_path("models", "face_detection_yunet_2023mar.onnx")
        _detector = cv2.FaceDetectorYN.create(model, "", (320, 320), 0.75, 0.3, 50)
    return _detector


def load_image(path: str, max_side: int) -> Image.Image:
    im = Image.open(path)
    im.draft("RGB", (max_side, max_side))  # fast JPEG DCT downscale
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
    return im


def capture_time(path: str) -> float | None:
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(0x8769)
            raw = sub.get(36867) or exif.get(306)
            if not raw:
                return None
            ts = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S").timestamp()
            frac = str(sub.get(37521) or "").strip()
            if frac.isdigit():
                ts += float("0." + frac)
            return ts
    except Exception:
        return None


def _dhash(gray: np.ndarray) -> int:
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA).astype(np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def _lap_var(region: np.ndarray) -> float:
    if region.size < 16:
        return 0.0
    return float(cv2.Laplacian(region, cv2.CV_32F).var())


def _eye_contrast(gray: np.ndarray, cx: float, cy: float, half: int) -> float:
    h, w = gray.shape
    x0, x1 = max(0, int(cx - half)), min(w, int(cx + half))
    y0, y1 = max(0, int(cy - half * 0.7)), min(h, int(cy + half * 0.7))
    patch = gray[y0:y1, x0:x1]
    if patch.size < 16:
        return 0.0
    p5, p95 = np.percentile(patch, (5, 95))
    return float(p95 - p5)


def analyze(path: str, thumb_path: str) -> dict:
    """Measure one photo. Returns a JSON-serialisable dict."""
    st = os.stat(path)
    im = load_image(path, ANALYSIS_SIZE)
    W, H = im.size

    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    th = im.copy()
    th.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
    th.save(thumb_path, "JPEG", quality=85)

    rgb = np.asarray(im)
    bgr = np.ascontiguousarray(rgb[..., ::-1])
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # Sharpness: whole frame and the sharpest zones (the subject is usually the in-focus part)
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    n = 6
    tiles = []
    for i in range(n):
        for j in range(n):
            t = lap[i * H // n:(i + 1) * H // n, j * W // n:(j + 1) * W // n]
            tiles.append(float(t.var()))
    tiles.sort(reverse=True)
    sharp_peak = float(np.mean(tiles[:3]))
    sharp_global = float(np.median(tiles))

    # Exposure / tone
    g = gray.astype(np.float32) / 255.0
    mean = float(g.mean())
    clip_hi = float((gray >= 250).mean())
    clip_lo = float((gray <= 5).mean())
    p1, p99 = np.percentile(g, (1, 99))
    contrast = float(g.std())
    a = rgb.astype(np.float32) / 255.0
    rg = a[..., 0] - a[..., 1]
    yb = 0.5 * (a[..., 0] + a[..., 1]) - a[..., 2]
    colorful = float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean()))

    # Faces (YuNet): x, y, w, h, right eye, left eye, nose, mouth corners, score
    faces_out = []
    det = _get_detector()
    det.setInputSize((W, H))
    _, faces = det.detect(bgr)
    if faces is not None:
        for f in faces:
            x, y, w, h = (float(v) for v in f[:4])
            if w < 18:
                continue
            x0, y0 = max(0, int(x)), max(0, int(y))
            box = gray[y0:int(y + h), x0:int(x + w)]
            face_sharp = _lap_var(box)
            eyes = None
            if w >= EYE_MIN_FACE_PX and box.size:
                fp5, fp95 = np.percentile(box, (5, 95))
                face_range = max(1.0, float(fp95 - fp5))
                half = max(4, int(w * 0.11))
                e1 = _eye_contrast(gray, f[4], f[5], half)
                e2 = _eye_contrast(gray, f[6], f[7], half)
                eyes = round(((e1 + e2) / 2) / face_range, 3)
            faces_out.append({
                "box": [round(x / W, 4), round(y / H, 4), round(w / W, 4), round(h / H, 4)],
                "px": round(w, 1),
                "conf": round(float(f[14]), 3),
                "sharp": round(face_sharp, 2),
                "eyes": eyes,
            })
    faces_out.sort(key=lambda d: d["px"], reverse=True)

    return {
        "file": os.path.basename(path),
        "mtime": st.st_mtime,
        "size": st.st_size,
        "time": capture_time(path),
        "w": W, "h": H,
        "sharp_peak": round(sharp_peak, 2),
        "sharp_global": round(sharp_global, 2),
        "mean": round(mean, 4),
        "clip_hi": round(clip_hi, 5),
        "clip_lo": round(clip_lo, 5),
        "range": round(float(p99 - p1), 4),
        "contrast": round(contrast, 4),
        "colorful": round(colorful, 4),
        "faces": faces_out,
        "dhash": _dhash(gray),
    }


def analyze_safe(args: tuple[str, str]) -> dict:
    path, thumb = args
    try:
        return analyze(path, thumb)
    except Exception as e:  # corrupt file etc.
        return {"file": os.path.basename(path), "error": f"{type(e).__name__}: {e}"}
