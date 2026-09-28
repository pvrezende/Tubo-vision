from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np
from .config import AlignmentConfig
from .binarization import to_gray


@dataclass
class AlignmentResult:
    success: bool
    warped: np.ndarray
    match_count: int
    inlier_count: int
    inlier_ratio: float
    homography: np.ndarray | None
    debug_message: str


def align_feature_based(reference: np.ndarray, current: np.ndarray, cfg: AlignmentConfig) -> AlignmentResult:
    ref_gray = to_gray(reference)
    cur_gray = to_gray(current)

    orb = cv2.ORB_create(nfeatures=int(cfg.orb_nfeatures))
    kp1, des1 = orb.detectAndCompute(ref_gray, None)
    kp2, des2 = orb.detectAndCompute(cur_gray, None)

    if des1 is None or des2 is None or len(kp1) < 4 or len(kp2) < 4:
        return AlignmentResult(False, current.copy(), 0, 0, 0.0, None, "Sem features suficientes")

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    knn = matcher.knnMatch(des1, des2, k=2)

    good_matches = []
    ratio = float(cfg.good_match_ratio)
    for pair in knn:
        if len(pair) != 2:
            continue
        m, n = pair
        if m.distance < ratio * n.distance:
            good_matches.append(m)

    if len(good_matches) < int(cfg.min_matches):
        return AlignmentResult(False, current.copy(), len(good_matches), 0, 0.0, None, "Matches insuficientes")

    src_pts = np.float32([kp2[m.trainIdx].pt for m in good_matches]).reshape(-1, 1, 2)
    dst_pts = np.float32([kp1[m.queryIdx].pt for m in good_matches]).reshape(-1, 1, 2)

    H, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, float(cfg.ransac_reproj_threshold))
    if H is None or mask is None:
        return AlignmentResult(False, current.copy(), len(good_matches), 0, 0.0, None, "Homografia não encontrada")

    inliers = int(mask.ravel().sum())
    inlier_ratio = inliers / max(1, len(good_matches))
    if inliers < int(cfg.min_inliers):
        return AlignmentResult(False, current.copy(), len(good_matches), inliers, inlier_ratio, H, "Inliers insuficientes")

    h, w = ref_gray.shape[:2]
    warped = cv2.warpPerspective(current, H, (w, h))
    return AlignmentResult(True, warped, len(good_matches), inliers, inlier_ratio, H, "OK")
