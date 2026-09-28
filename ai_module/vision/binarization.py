from __future__ import annotations

import cv2
import numpy as np
from .config import BinarizationConfig


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def binarize(image: np.ndarray, cfg: BinarizationConfig) -> np.ndarray:
    gray = to_gray(image)
    blur_ksize = max(1, int(cfg.blur_ksize))
    if blur_ksize % 2 == 0:
        blur_ksize += 1
    gray = cv2.GaussianBlur(gray, (blur_ksize, blur_ksize), 0)

    method = cfg.method.lower().strip()
    if method == "adaptive":
        block = max(3, int(cfg.adaptive_block_size))
        if block % 2 == 0:
            block += 1
        binary = cv2.adaptiveThreshold(
            gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block,
            int(cfg.adaptive_c),
        )
    elif method == "fixed":
        _, binary = cv2.threshold(gray, int(cfg.threshold), 255, cv2.THRESH_BINARY)
    else:
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    if cfg.invert:
        binary = cv2.bitwise_not(binary)

    kernel = np.ones((3, 3), np.uint8)
    if cfg.morph_open_iter > 0:
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel, iterations=int(cfg.morph_open_iter))
    if cfg.morph_close_iter > 0:
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=int(cfg.morph_close_iter))

    return binary


def largest_contour_mask(binary: np.ndarray) -> np.ndarray:
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return np.zeros_like(binary)
    largest = max(contours, key=cv2.contourArea)
    mask = np.zeros_like(binary)
    cv2.drawContours(mask, [largest], -1, 255, thickness=-1)
    return mask
