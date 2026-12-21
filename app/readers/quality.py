"""Scan / photo quality: sharpness, page perspective, 90/180 orientation, skew -> corrected image."""
from __future__ import annotations

import cv2
import numpy as np

BLUR_MIN = 25.0   # variance of Laplacian on a 1200 px wide grayscale; below this the page is unreadable


def _small_bin(gray, width=900):
    s = width / gray.shape[1]
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    _, bw = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return bw


def sharpness(gray) -> float:
    s = 1200 / gray.shape[1]
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def _profile_score(bw, angle):
    h, w = bw.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    r = cv2.warpAffine(bw, M, (w, h), flags=cv2.INTER_NEAREST)
    prof = r.sum(axis=1).astype(np.float64)
    return float(np.var(np.diff(prof)))


def skew_angle(gray) -> float:
    bw = _small_bin(gray)
    best = max(np.arange(-7, 7.01, 0.5), key=lambda a: _profile_score(bw, a))
    fine = max(np.arange(best - 0.5, best + 0.51, 0.1), key=lambda a: _profile_score(bw, a))
    return float(round(fine, 2))


def is_sideways(gray) -> bool:
    """Text runs horizontally: dilating strokes sideways merges characters into far fewer blobs than dilating vertically.
    Ruling lines are removed first. Dev+demo measurement: upright pages ratio <= 0.60, pages turned 90 deg >= 2.47."""
    s = 1000 / max(gray.shape)
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    bw = ((cv2.subtract(cv2.medianBlur(g, 31), g) > 40) * 255).astype(np.uint8)
    rules = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (40, 1))) | \
        cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 40)))
    bw = cv2.subtract(bw, rules)
    nh = cv2.connectedComponents(cv2.dilate(bw, np.ones((1, 9), np.uint8)))[0]
    nv = cv2.connectedComponents(cv2.dilate(bw, np.ones((9, 1), np.uint8)))[0]
    return nh / max(nv, 1) > 1.2


def page_quad(img) -> np.ndarray | None:
    """Largest bright quadrilateral (paper on a darker background) for phone photos."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    s = 800 / gray.shape[1]
    g = cv2.GaussianBlur(cv2.resize(gray, None, fx=s, fy=s), (5, 5), 0)
    _, th = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea)
    area = cv2.contourArea(c) / (g.shape[0] * g.shape[1])
    if area < 0.35 or area > 0.97:
        return None
    approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
    if len(approx) != 4:
        return None
    return (approx.reshape(4, 2) / s).astype(np.float32)


def warp_quad(img, quad):
    pts = quad[np.argsort(quad.sum(axis=1))]
    tl, br = pts[0], pts[-1]
    rest = pts[1:3]
    tr, bl = (rest[0], rest[1]) if rest[0][0] > rest[1][0] else (rest[1], rest[0])
    w = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    M = cv2.getPerspectiveTransform(np.float32([tl, tr, br, bl]), np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    return cv2.warpPerspective(img, M, (w, h), borderValue=(255, 255, 255))


def rotate(img, angle):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(img, M, (nw, nh), borderValue=(255, 255, 255))


def upside_down(img, ocr_conf) -> bool:
    """Compare OCR confidence on a top band in both orientations (ocr_conf: img -> mean confidence)."""
    h = img.shape[0]
    band = img[: int(h * 0.35)]
    flipped = cv2.rotate(img, cv2.ROTATE_180)[: int(h * 0.35)]
    return ocr_conf(flipped) > ocr_conf(band) + 0.05


def prepare(img: np.ndarray, ocr_conf=None) -> tuple[np.ndarray, dict]:
    info = dict(kind="scan", rotation=0, skew=0.0, perspective=False)
    quad = page_quad(img)
    if quad is not None:
        img = warp_quad(img, quad)
        info["perspective"] = True
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if is_sideways(gray):
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        info["rotation"] = 90
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ang = skew_angle(gray)
    if abs(ang) >= 0.2:
        img = rotate(img, ang)
        info["skew"] = ang
    if ocr_conf is not None and upside_down(img, ocr_conf):
        img = cv2.rotate(img, cv2.ROTATE_180)
        info["rotation"] = (info["rotation"] + 180) % 360
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    info["blur"] = round(sharpness(gray), 1)
    info["usable"] = info["blur"] >= BLUR_MIN
    # gentle enhancement: normalise contrast, keep colour for the vision model
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(lab[:, :, 0])
    img = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    return img, info


def is_blank(img: np.ndarray) -> bool:
    """Blank = almost no dark strokes relative to the local background (robust to paper texture, shadows and faint print).
    Dev+test measurement: blank pages ink 0.0 / 0 components; every text page >= 0.015 ink and >= 400 components."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    s = 1000 / gray.shape[1]
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    diff = cv2.subtract(cv2.medianBlur(g, 31), g)
    strokes = ((diff > 40) * 255).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(strokes)
    comps = int(((st[1:, 4] >= 6) & (st[1:, 4] < 2000)).sum())
    return (strokes > 0).mean() < 0.002 and comps < 40
