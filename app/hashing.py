"""File and perceptual page hashes (duplicate layers 1 and 2)."""
from __future__ import annotations

import cv2
import fitz
import imagehash
import numpy as np
from PIL import Image


def first_page_image(data: bytes, is_pdf: bool, dpi: int = 100) -> np.ndarray:
    if is_pdf:
        doc = fitz.open(stream=data, filetype="pdf")
        pix = doc[0].get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w).copy()
    arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    return arr


def phash_gray(gray: np.ndarray) -> str:
    """pHash of a page after trimming margins and binarising, so re-scans of the same page collide."""
    g = gray
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (850, int(850 * g.shape[0] / g.shape[1])))
    _, bw = cv2.threshold(cv2.GaussianBlur(g, (3, 3), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ys, xs = np.where(bw < 128)
    if len(xs) > 50:
        bw = bw[max(ys.min() - 5, 0): ys.max() + 5, max(xs.min() - 5, 0): xs.max() + 5]
    # thicken strokes so JPEG noise / blur don't move the hash much
    bw = cv2.erode(bw, np.ones((3, 3), np.uint8), iterations=2)
    return str(imagehash.phash(Image.fromarray(bw), hash_size=8))


def phash_distance(a: str, b: str) -> int:
    if not a or not b:
        return 64
    return imagehash.hex_to_hash(a) - imagehash.hex_to_hash(b)
