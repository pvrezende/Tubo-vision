from __future__ import annotations

import cv2
import numpy as np
from .config import ROIConfig


def clamp_roi(frame: np.ndarray, roi: ROIConfig) -> tuple[int, int, int, int]:
    h, w = frame.shape[:2]
    x1 = max(0, min(w - 1, roi.x1))
    y1 = max(0, min(h - 1, roi.y1))
    x2 = max(x1 + 1, min(w, roi.x2))
    y2 = max(y1 + 1, min(h, roi.y2))
    return x1, y1, x2, y2


def crop_roi(frame: np.ndarray, roi: ROIConfig) -> np.ndarray:
    if not roi.enabled:
        return frame.copy()
    x1, y1, x2, y2 = clamp_roi(frame, roi)
    return frame[y1:y2, x1:x2].copy()


def draw_roi(frame: np.ndarray, roi: ROIConfig) -> np.ndarray:
    if roi.enabled:
        x1, y1, x2, y2 = clamp_roi(frame, roi)
        out = np.zeros_like(frame)
        out[y1:y2, x1:x2] = frame[y1:y2, x1:x2]
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 255, 255), 2)
    else:
        out = frame.copy()
    return out
