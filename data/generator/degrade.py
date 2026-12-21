"""Print/scan/photo degradation (Augraphy + OpenCV) and LOCALISED damage on a field's region.

Every function is deterministic given the seed (random + numpy are reseeded per call).
"""
from __future__ import annotations

import random

import cv2
import fitz
import numpy as np


def seed_all(s: int):
    random.seed(s)
    np.random.seed(s % (2**32 - 1))


def pdf_to_images(pdf: bytes, dpi: int) -> list[np.ndarray]:
    doc = fitz.open(stream=pdf, filetype="pdf")
    out = []
    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
        out.append(cv2.cvtColor(img[:, :, :3], cv2.COLOR_RGB2BGR))
    return out


def locate(pdf: bytes, text: str, dpi: int, page: int = -1) -> tuple[int, int, int, int] | None:
    """Pixel box of the last occurrence of `text` (totals are near the bottom) on the given page."""
    doc = fitz.open(stream=pdf, filetype="pdf")
    pg = doc[page]
    hits = pg.search_for(text)
    if not hits:
        return None
    r = hits[-1]
    k = dpi / 72.0
    return int(r.x0 * k), int(r.y0 * k), int(r.x1 * k), int(r.y1 * k)


# ---------------------------------------------------------------- augraphy pipelines
def _aug(kind: str):
    from augraphy import (AugraphyPipeline, BadPhotoCopy, Brightness, DirtyDrum, Gamma, InkBleed, LowInkRandomLines, NoiseTexturize,
                          SubtleNoise)
    if kind == "scan":
        ink = [InkBleed(intensity_range=(0.1, 0.25), kernel_size=(3, 3), p=0.6)]
        paper = [NoiseTexturize(sigma_range=(2, 4), turbulence_range=(2, 4), p=0.7)]
        post = [SubtleNoise(subtle_range=6, p=0.8), Brightness(brightness_range=(0.95, 1.05), p=0.6)]
    elif kind == "lowres":
        ink = [InkBleed(intensity_range=(0.2, 0.4), kernel_size=(3, 3), p=0.8), LowInkRandomLines(count_range=(3, 8), p=0.5)]
        paper = [NoiseTexturize(sigma_range=(3, 6), turbulence_range=(2, 5), p=0.8)]
        post = [DirtyDrum(line_width_range=(1, 2), p=0.3), SubtleNoise(subtle_range=10, p=0.9)]
    elif kind == "fade":
        ink = [LowInkRandomLines(count_range=(10, 25), use_consistent_lines=False, p=1.0)]
        paper = []
        post = [Gamma(gamma_range=(1.6, 2.0), p=1.0), SubtleNoise(subtle_range=6, p=0.7)]
    else:  # photocopy-ish
        ink = [InkBleed(intensity_range=(0.2, 0.4), p=0.7)]
        paper = []
        post = [BadPhotoCopy(noise_intensity=(0.1, 0.2), p=0.8)]
    return AugraphyPipeline(ink_phase=ink, paper_phase=paper, post_phase=post)


def augment(img: np.ndarray, kind: str, seed: int) -> np.ndarray:
    seed_all(seed)
    try:
        out = _aug(kind)(img)
        if out.ndim == 2:
            out = cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)
        return out[:, :, :3].copy()
    except Exception:
        return img


def rotate(img, angle: float, border=(250, 250, 250)):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, M, (w, h), borderValue=border)


def rot90(img, k: int):
    for _ in range(k % 4):
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    return img


def photo(img: np.ndarray, seed: int) -> np.ndarray:
    """Phone photo: perspective, table background, shadow, uneven light, slight blur."""
    r = random.Random(seed)
    h, w = img.shape[:2]
    pad = int(0.08 * w)
    bg = np.full((h + 2 * pad, w + 2 * pad, 3), (r.randint(60, 110), r.randint(70, 120), r.randint(80, 130)), np.uint8)
    bg[pad:pad + h, pad:pad + w] = img
    H2, W2 = bg.shape[:2]
    j = lambda m: r.uniform(0, m)  # noqa: E731
    src = np.float32([[pad, pad], [pad + w, pad], [pad + w, pad + h], [pad, pad + h]])
    dst = np.float32([[pad + j(0.05 * w), pad + j(0.03 * h)], [pad + w - j(0.05 * w), pad + j(0.04 * h)],
                      [pad + w - j(0.02 * w), pad + h - j(0.02 * h)], [pad + j(0.03 * w), pad + h - j(0.03 * h)]])
    M = cv2.getPerspectiveTransform(src, dst)
    out = cv2.warpPerspective(bg, M, (W2, H2), borderValue=(80, 90, 100))
    # uneven light + soft shadow
    yy, xx = np.mgrid[0:H2, 0:W2].astype(np.float32)
    cx, cy = r.uniform(0.2, 0.8) * W2, r.uniform(0.2, 0.8) * H2
    light = 1.05 - 0.35 * np.sqrt(((xx - cx) / W2) ** 2 + ((yy - cy) / H2) ** 2)
    shadow = np.where(xx > r.uniform(0.55, 0.8) * W2, r.uniform(0.7, 0.85), 1.0).astype(np.float32)
    shadow = cv2.GaussianBlur(shadow, (0, 0), 25)
    out = (out.astype(np.float32) * (light * shadow)[:, :, None]).clip(0, 255).astype(np.uint8)
    out = cv2.GaussianBlur(out, (3, 3), 0.8)
    return out


def jpeg(img, q: int) -> np.ndarray:
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


# ---------------------------------------------------------------- localised damage
def _pad(box, img, p=6):
    x0, y0, x1, y1 = box
    h, w = img.shape[:2]
    return max(0, x0 - p), max(0, y0 - p), min(w, x1 + p), min(h, y1 + p)


def blur_region(img, box, strength=21):
    x0, y0, x1, y1 = _pad(box, img, 10)
    k = strength | 1
    img[y0:y1, x0:x1] = cv2.GaussianBlur(img[y0:y1, x0:x1], (k, k), 0)
    return img


def stain_region(img, box, seed: int, opaque=0.85):
    r = random.Random(seed)
    x0, y0, x1, y1 = _pad(box, img, 14)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    ov = img.copy()
    ax = max((x1 - x0) // 2 + 8, 20)
    ay = max((y1 - y0) // 2 + 12, 18)
    cv2.ellipse(ov, (cx, cy), (ax, ay), r.uniform(0, 30), 0, 360, (60, 100, 150), -1)
    img = cv2.addWeighted(ov, opaque, img, 1 - opaque, 0)
    cv2.ellipse(img, (cx, cy), (ax + 3, ay + 3), 0, 0, 360, (40, 70, 110), 2)
    return img


def fade_region(img, box, amount=0.85):
    x0, y0, x1, y1 = _pad(box, img, 8)
    reg = img[y0:y1, x0:x1].astype(np.float32)
    img[y0:y1, x0:x1] = (255 - (255 - reg) * (1 - amount)).clip(0, 255).astype(np.uint8)
    return img


def crop_right(img, frac=0.10):
    w = img.shape[1]
    return img[:, : int(w * (1 - frac))].copy()


def blank_page_like(img):
    out = np.full_like(img, 248)
    return augment(out, "scan", 5)
