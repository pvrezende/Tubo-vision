from __future__ import annotations

"""
Filtro robusto de segmentação do capilar para ambiente industrial bem iluminado.

Objetivo:
- reduzir reflexo e ruído do fundo azul;
- manter o capilar metálico/cobre;
- evitar que brilho isolado vire peça;
- estabilizar a máscara usada pelo ROI e pela inspeção.

Este arquivo não decide OK/NG. Ele só entrega uma máscara mais limpa.
"""

from typing import Any

import cv2
import numpy as np

from .binarization import binarize, largest_contour_mask


def to_bgr(image: np.ndarray) -> np.ndarray:
    if image is None or getattr(image, "size", 0) == 0:
        return np.zeros((1, 1, 3), dtype=np.uint8)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image


def _safe_uint8_mask(mask_bool: np.ndarray) -> np.ndarray:
    return (mask_bool.astype("uint8") * 255)


def _blue_background_mask(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    # Fundo da esteira normalmente fica entre azul/ciano. Em ambiente bem
    # iluminado, a saturação pode cair, então usamos uma faixa mais ampla.
    blue_hue = (h >= 78) & (h <= 132)
    blue_sat = s >= 28
    blue_val = v >= 25
    return blue_hue & blue_sat & blue_val


def _metal_candidate_mask(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    b, g, r = cv2.split(bgr)

    r16 = r.astype("int16")
    g16 = g.astype("int16")
    b16 = b.astype("int16")

    blue_background = _blue_background_mask(h, s, v)

    # Cobre/bronze: o canal R tende a superar o B.
    copper = (
        (h >= 2) & (h <= 38)
        & (s >= 22)
        & (v >= 48)
        & (r16 >= b16 + 8)
    )

    # Metal claro/prateado: baixa saturação, canais próximos, mas fora do azul.
    # Para evitar aceitar reflexo grande do fundo, exigimos brilho mínimo e
    # diferença controlada entre canais.
    channel_spread = np.maximum.reduce([r16, g16, b16]) - np.minimum.reduce([r16, g16, b16])
    silver = (
        (s <= 88)
        & (v >= 72)
        & (channel_spread <= 82)
        & (~blue_background)
    )

    # Borda metálica: usamos gradiente como apoio, mas não deixamos borda azul
    # sozinha virar peça.
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray_blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray_blur, 45, 130)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1) > 0

    # Reflexo especular no fundo pode ter V alto; por isso borda só entra quando
    # não é fundo azul e tem característica de metal/cobre/silver ao redor.
    edge_support = cv2.dilate(_safe_uint8_mask(copper | silver), np.ones((5, 5), np.uint8), iterations=1) > 0
    metallic_edges = edges & edge_support & (~blue_background)

    return _safe_uint8_mask((copper | silver | metallic_edges) & (~blue_background))


def _remove_noise_components(mask: np.ndarray, min_area: int, max_fill_ratio: float = 0.92) -> np.ndarray:
    cnts, _ = cv2.findContours((mask > 0).astype("uint8") * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cleaned = np.zeros_like(mask)

    for contour in cnts:
        area = float(cv2.contourArea(contour))
        if area < float(min_area):
            continue

        x, y, w, h = cv2.boundingRect(contour)
        if w < 4 or h < 4:
            continue

        bbox_area = max(1, w * h)
        fill = area / float(bbox_area)

        # Manchas/reflexos grandes do fundo tendem a ser blocos muito preenchidos.
        # O capilar é fino/anelado, então normalmente não preenche tudo.
        if fill > max_fill_ratio and min(w, h) > 14:
            continue

        cv2.drawContours(cleaned, [contour], -1, 255, thickness=-1)

    return cleaned


def clean_capillary_mask(mask: np.ndarray, *, mode: str = "inspection") -> np.ndarray:
    if mask is None or getattr(mask, "size", 0) == 0:
        return np.zeros((1, 1), dtype=np.uint8)

    mask = (mask > 0).astype("uint8") * 255
    min_area = max(18, int(mask.size * 0.000055))

    # Primeiro remove pontinhos isolados.
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)

    if mode == "presence":
        # Para ROI visual, fecha pequenas quebras da haste, sem criar delay.
        kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close, iterations=1)
    else:
        # Para inspeção, menos agressivo para não alterar medidas reais.
        kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close, iterations=1)

    mask = _remove_noise_components(mask, min_area=min_area)

    return mask


def robust_capillary_mask(
    image: np.ndarray,
    binarization_cfg: Any | None = None,
    *,
    mode: str = "inspection",
) -> np.ndarray:
    """
    Segmenta o capilar com proteção contra reflexo/ruído.

    mode:
    - "inspection": preserva melhor as medidas da peça.
    - "presence": mais estável para o ROI visual.
    """
    if image is None or getattr(image, "size", 0) == 0:
        return np.zeros((1, 1), dtype=np.uint8)

    bgr = to_bgr(image)

    # Reduz ruído fino sem borrar demais a borda do capilar.
    bgr_work = cv2.bilateralFilter(bgr, d=5, sigmaColor=40, sigmaSpace=40)

    mask = _metal_candidate_mask(bgr_work)
    mask = clean_capillary_mask(mask, mode=mode)

    # Fallback apenas se a segmentação robusta não encontrou nada.
    if int((mask > 0).sum()) == 0 and binarization_cfg is not None:
        fallback = largest_contour_mask(binarize(image, binarization_cfg))
        return clean_capillary_mask(fallback, mode=mode)

    return mask
