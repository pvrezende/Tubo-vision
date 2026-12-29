"""Captura comum a todos os modelos, com orientação pela geometria disponível."""
import cv2
import numpy as np


def capture_angle(contour, fallback, model):
    # O 2517 usa o eixo já validado para a verificação de ponta torta.
    if str(model).strip() == "2517":
        return fallback
    return coil_angle(contour, fallback)


def edge_quality(roi, mask):
    """Nitidez junto à borda da peça, sem pontuar a textura da esteira."""
    if mask is None or mask.shape[:2] != roi.shape[:2]:
        return None
    x, y, w, h = cv2.boundingRect(mask)
    if min(w, h) < 8:
        return None
    region = np.s_[max(0, y-4):y+h+4, max(0, x-4):x+w+4]
    binary = (mask[region] > 0).astype(np.uint8)
    band = cv2.morphologyEx(binary, cv2.MORPH_GRADIENT, np.ones((7, 7), np.uint8))
    gray = cv2.cvtColor(roi[region], cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Laplacian(gray, cv2.CV_32F)
    return cv2.mean(np.abs(edges), mask=band)[0]


def coil_angle(contour, fallback):
    """Orienta pela abertura entre pontas quando há uma concavidade dominante."""
    poly = cv2.approxPolyDP(contour, 1.5, True)
    if len(poly) < 5:
        return fallback
    try:
        defects = cv2.convexityDefects(poly, cv2.convexHull(poly, returnPoints=False))
    except cv2.error:
        return fallback
    if defects is None:
        return fallback
    gaps = sorted(defects[:, 0], key=lambda d: d[3], reverse=True)
    start, end, _, depth = gaps[0]
    size = min(cv2.boundingRect(poly)[2:])
    if depth / 256 < size * 0.16 or (len(gaps) > 1 and gaps[1][3] > depth * 0.75):
        return fallback
    a, b = poly[start, 0], poly[end, 0]
    if np.linalg.norm(a-b) < 0.45 * size:
        return fallback
    # Eixo do corpo até o meio das pontas. Não estica nem corrige a abertura.
    x, y, w, h = cv2.boundingRect(poly)
    body = np.zeros((h+2, w+2), np.uint8)
    cv2.drawContours(body, [contour], -1, 1, -1, offset=(1-x, 1-y))
    _, radius, _, center = cv2.minMaxLoc(cv2.distanceTransform(body, cv2.DIST_L2, 5))
    dx, dy = (a+b) / 2 - (np.array(center) + [x-1, y-1])
    if radius < size * 0.25 or np.hypot(dx, dy) < radius * 0.8:
        return fallback
    return float(np.degrees(np.arctan2(dy, dx)))
