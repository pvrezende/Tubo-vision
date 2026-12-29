from __future__ import annotations

"""
Métricas e processamento visual do capilar.

Este arquivo concentra as funções de visão que antes ficavam misturadas dentro
 do Inspector. A ideia é deixar inspection.py responsável pela decisão da
inspeção, enquanto este módulo fica responsável por segmentação, normalização,
medidas reais, skeleton/comprimento do fio e comparação de máscaras.
"""

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from .binarization import binarize, largest_contour_mask
from .segmentation_filter import robust_capillary_mask


@dataclass(frozen=True)
class WireMetrics:
    wire_length: float = 0.0
    endpoint_count: float = 0.0


@dataclass(frozen=True)
class OpeningMetrics:
    """Medidas da abertura entre as duas hastes do capilar.

    A peça pode manter área/perímetro externos parecidos e ainda assim ficar
    excessivamente fechada. Essa métrica mede o maior vão interno no lado aberto
    depois de alinhar a peça pelo eixo principal.
    """

    gap_px: float = 0.0
    gap_ratio: float = 0.0
    side: str = ""
    valid_columns: int = 0

    def to_dict(self) -> dict[str, float | int | str]:
        return {
            "gap_px": float(self.gap_px),
            "gap_ratio": float(self.gap_ratio),
            "side": str(self.side),
            "valid_columns": int(self.valid_columns),
        }


@dataclass(frozen=True)
class RawMaskMetrics:
    area: float = 0.0
    w: int = 0
    h: int = 0
    aspect: float = 0.0
    extent: float = 0.0
    perimeter: float = 0.0
    long_side: float = 0.0
    short_side: float = 0.0
    rect_long: float = 0.0
    rect_short: float = 0.0
    wire_length: float = 0.0
    endpoint_count: float = 0.0

    def to_dict(self) -> dict[str, float | int]:
        return {
            "area": float(self.area),
            "w": int(self.w),
            "h": int(self.h),
            "aspect": float(self.aspect),
            "extent": float(self.extent),
            "perimeter": float(self.perimeter),
            "long_side": float(self.long_side),
            "short_side": float(self.short_side),
            "rect_long": float(self.rect_long),
            "rect_short": float(self.rect_short),
            "wire_length": float(self.wire_length),
            "endpoint_count": float(self.endpoint_count),
        }


def to_bgr(image: np.ndarray) -> np.ndarray:
    if image is None or getattr(image, "size", 0) == 0:
        return np.zeros((1, 1, 3), dtype=np.uint8)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image


def capillary_mask(image: np.ndarray, binarization_cfg: Any | None = None) -> np.ndarray:
    """
    Segmenta o capilar metálico/cobre sobre a esteira azul.

    Versão robusta para fábrica bem iluminada:
    usa vision/segmentation_filter.py para reduzir reflexo, ruído e pontos
    isolados do fundo azul antes de calcular métricas/inspeção.
    """
    return robust_capillary_mask(image, binarization_cfg, mode="inspection")

def extract_main_object(mask: np.ndarray, padding: int = 6) -> np.ndarray | None:
    if mask is None or getattr(mask, "size", 0) == 0:
        return None

    cnts, _ = cv2.findContours((mask > 0).astype("uint8") * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None

    contour = max(cnts, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(contour)
    x1 = max(0, x - int(padding))
    y1 = max(0, y - int(padding))
    x2 = min(mask.shape[1], x + w + int(padding))
    y2 = min(mask.shape[0], y + h + int(padding))
    return mask[y1:y2, x1:x2].copy()


def rotate_to_canonical(mask: np.ndarray) -> np.ndarray:
    """Alinha o maior objeto pelo retângulo mínimo para reduzir efeito da rotação."""
    obj = extract_main_object(mask)
    if obj is None or obj.size == 0:
        return np.zeros((1, 1), dtype=np.uint8)

    cnts, _ = cv2.findContours((obj > 0).astype("uint8") * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return obj

    contour = max(cnts, key=cv2.contourArea)
    rect = cv2.minAreaRect(contour)
    angle = float(rect[-1])
    w_rect, h_rect = rect[1]

    if w_rect < h_rect:
        angle += 90.0

    h, w = obj.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)

    cos = abs(matrix[0, 0])
    sin = abs(matrix[0, 1])
    new_w = int((h * sin) + (w * cos))
    new_h = int((h * cos) + (w * sin))
    matrix[0, 2] += (new_w / 2.0) - center[0]
    matrix[1, 2] += (new_h / 2.0) - center[1]

    rotated = cv2.warpAffine(obj, matrix, (new_w, new_h), flags=cv2.INTER_NEAREST, borderValue=0)

    rotated_obj = extract_main_object(rotated)
    if rotated_obj is not None and getattr(rotated_obj, "size", 0) > 0:
        return rotated_obj

    return rotated


def normalize_mask_canvas(mask: np.ndarray, canvas_size: int = 192) -> np.ndarray:
    """Normaliza a máscara em um canvas quadrado sem depender da posição na ROI."""
    obj = rotate_to_canonical(mask)
    if obj is None or obj.size == 0:
        return np.zeros((canvas_size, canvas_size), dtype=np.uint8)

    obj = (obj > 0).astype("uint8") * 255
    h, w = obj.shape[:2]
    if h <= 0 or w <= 0:
        return np.zeros((canvas_size, canvas_size), dtype=np.uint8)

    max_side = max(h, w)
    scale = (canvas_size - 18) / max(1.0, float(max_side))
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    resized = cv2.resize(obj, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

    canvas = np.zeros((canvas_size, canvas_size), dtype=np.uint8)
    x = (canvas_size - new_w) // 2
    y = (canvas_size - new_h) // 2
    canvas[y:y + new_h, x:x + new_w] = resized
    return canvas


def normalized_variants(norm: np.ndarray, canvas_size: int = 192) -> list[tuple[str, np.ndarray]]:
    """Cria variações 0/90/180/270 e espelhadas para tolerar posição/rotação."""
    if norm is None or getattr(norm, "size", 0) == 0:
        z = np.zeros((canvas_size, canvas_size), dtype=np.uint8)
        return [("base", z)]

    base = (norm > 0).astype("uint8") * 255
    variants: list[tuple[str, np.ndarray]] = []
    seen: set[bytes] = set()

    rotations = [
        ("r0", base),
        ("r90", cv2.rotate(base, cv2.ROTATE_90_CLOCKWISE)),
        ("r180", cv2.rotate(base, cv2.ROTATE_180)),
        ("r270", cv2.rotate(base, cv2.ROTATE_90_COUNTERCLOCKWISE)),
    ]

    for name, img in rotations:
        for suffix, candidate in (
            ("", img),
            ("_fh", cv2.flip(img, 1)),
            ("_fv", cv2.flip(img, 0)),
        ):
            key = candidate.tobytes()
            if key in seen:
                continue
            seen.add(key)
            variants.append((name + suffix, candidate))

    return variants


def skeletonize_mask(mask: np.ndarray) -> np.ndarray:
    """Skeletonização leve para medir o comprimento real aproximado do capilar."""
    if mask is None or getattr(mask, "size", 0) == 0:
        return np.zeros((1, 1), dtype=np.uint8)

    img = (mask > 0).astype("uint8") * 255
    skel = np.zeros_like(img)
    element = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))

    for _ in range(260):
        eroded = cv2.erode(img, element)
        temp = cv2.dilate(eroded, element)
        temp = cv2.subtract(img, temp)
        skel = cv2.bitwise_or(skel, temp)
        img = eroded
        if cv2.countNonZero(img) == 0:
            break

    return skel


def wire_length_metrics(mask: np.ndarray) -> dict[str, float]:
    """Mede comprimento do caminho do capilar e quantidade de pontas/endpoints."""
    if mask is None or getattr(mask, "size", 0) == 0:
        return WireMetrics(). __dict__.copy()

    obj = extract_main_object((mask > 0).astype("uint8") * 255)
    if obj is None or obj.size == 0:
        return WireMetrics(). __dict__.copy()

    h, w = obj.shape[:2]
    if h <= 0 or w <= 0:
        return WireMetrics(). __dict__.copy()

    max_dim = max(h, w)
    scale = 1.0
    work = obj
    if max_dim > 240:
        scale = 240.0 / float(max_dim)
        work = cv2.resize(
            obj,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_NEAREST,
        )

    skel = skeletonize_mask(work)
    length = float(cv2.countNonZero(skel)) / max(scale, 1e-6)

    binary = (skel > 0).astype(np.uint8)
    if cv2.countNonZero(binary) == 0:
        return WireMetrics(). __dict__.copy()

    kernel = np.ones((3, 3), dtype=np.uint8)
    neighbors = cv2.filter2D(binary, -1, kernel, borderType=cv2.BORDER_CONSTANT)
    endpoints = int(((binary == 1) & (neighbors == 2)).sum())

    return WireMetrics(wire_length=float(length), endpoint_count=float(endpoints)).__dict__.copy()


def skeleton_metrics(mask: np.ndarray) -> dict[str, float | int]:
    wire = wire_length_metrics(mask)
    return {
        "length": float(wire.get("wire_length", 0.0)),
        "endpoints": int(wire.get("endpoint_count", 0.0)),
    }



def opening_gap_metrics(mask: np.ndarray) -> dict[str, float | int | str]:
    """Mede a abertura interna do capilar de forma tolerante à rotação.

    Fluxo:
    1. usa todos os pixels relevantes da máscara metálica;
    2. alinha o objeto pelo retângulo mínimo;
    3. analisa os dois lados do eixo longo;
    4. escolhe o lado com maior vão entre as duas hastes;
    5. retorna o vão em pixels e normalizado pela altura rotacionada.

    A função não decide aprovação; apenas fornece uma medida física estável.
    """
    try:
        if mask is None or getattr(mask, "size", 0) == 0:
            return OpeningMetrics().to_dict()

        binary = (mask > 0).astype(np.uint8) * 255
        # Remove pontos muito pequenos sem unir artificialmente as duas hastes.
        binary = cv2.morphologyEx(
            binary,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
            iterations=1,
        )

        ys, xs = np.where(binary > 0)
        if len(xs) < 40 or len(ys) < 40:
            return OpeningMetrics().to_dict()

        points = np.column_stack((xs, ys)).astype(np.float32)
        rect = cv2.minAreaRect(points)
        angle = float(rect[-1])
        rect_w, rect_h = rect[1]
        if rect_w < rect_h:
            angle += 90.0

        h, w = binary.shape[:2]
        center = (w / 2.0, h / 2.0)
        matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
        cos = abs(matrix[0, 0])
        sin = abs(matrix[0, 1])
        new_w = max(1, int((h * sin) + (w * cos)))
        new_h = max(1, int((h * cos) + (w * sin)))
        matrix[0, 2] += (new_w / 2.0) - center[0]
        matrix[1, 2] += (new_h / 2.0) - center[1]

        rotated = cv2.warpAffine(
            binary,
            matrix,
            (new_w, new_h),
            flags=cv2.INTER_NEAREST,
            borderValue=0,
        )

        ys, xs = np.where(rotated > 0)
        if len(xs) < 40:
            return OpeningMetrics().to_dict()

        x0, x1 = int(xs.min()), int(xs.max()) + 1
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        obj = rotated[y0:y1, x0:x1]
        obj_h, obj_w = obj.shape[:2]
        if obj_h < 8 or obj_w < 12:
            return OpeningMetrics().to_dict()

        side_width = max(6, int(round(obj_w * 0.38)))
        side_ranges = {
            "left": (0, min(obj_w, side_width)),
            "right": (max(0, obj_w - side_width), obj_w),
        }

        def _measure_side(xa: int, xb: int) -> tuple[float, int]:
            gaps: list[float] = []
            for x in range(xa, xb):
                yy = np.flatnonzero(obj[:, x] > 0)
                if yy.size < 4:
                    continue

                # Maior região vazia entre pixels metálicos na mesma coluna.
                diffs = np.diff(yy)
                if diffs.size == 0:
                    continue
                gap = float(diffs.max() - 1)
                if gap < max(3.0, obj_h * 0.08):
                    continue
                gaps.append(gap)

            if not gaps:
                return 0.0, 0

            arr = np.asarray(gaps, dtype=np.float32)
            # Usa a mediana da metade superior para ignorar colunas da curva fechada.
            arr = np.sort(arr)
            upper = arr[len(arr) // 2 :]
            return float(np.median(upper)), int(len(arr))

        best_side = ""
        best_gap = 0.0
        best_columns = 0
        for side, (xa, xb) in side_ranges.items():
            gap, valid_columns = _measure_side(xa, xb)
            if gap > best_gap:
                best_side = side
                best_gap = gap
                best_columns = valid_columns

        if best_columns < 3 or best_gap <= 0:
            return OpeningMetrics().to_dict()

        return OpeningMetrics(
            gap_px=float(best_gap),
            gap_ratio=float(best_gap / max(1.0, float(obj_h))),
            side=best_side,
            valid_columns=best_columns,
        ).to_dict()
    except Exception:
        return OpeningMetrics().to_dict()


def raw_mask_metrics(mask: np.ndarray) -> dict[str, float | int]:
    """Mede tamanho real antes da normalização para travar peça menor/maior."""
    cnts, _ = cv2.findContours((mask > 0).astype("uint8") * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return RawMaskMetrics().to_dict()

    contour = max(cnts, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(contour)
    area = float((mask > 0).sum())
    bbox_area = max(1, w * h)

    rect = cv2.minAreaRect(contour)
    rect_w, rect_h = rect[1]
    wire = wire_length_metrics(mask)

    return RawMaskMetrics(
        area=area,
        w=int(w),
        h=int(h),
        aspect=float(w / max(1, h)),
        extent=float(area / bbox_area),
        perimeter=float(cv2.arcLength(contour, True)),
        long_side=float(max(w, h)),
        short_side=float(min(w, h)),
        rect_long=float(max(rect_w, rect_h)),
        rect_short=float(min(rect_w, rect_h)),
        wire_length=float(wire.get("wire_length", 0.0)),
        endpoint_count=float(wire.get("endpoint_count", 0.0)),
    ).to_dict()


def median(values: list[float]) -> float:
    clean = [float(v) for v in values if v is not None and float(v) > 0]
    if not clean:
        return 0.0
    return float(np.median(np.array(clean, dtype=np.float32)))


def _relative_mad(values: list[float]) -> float:
    """Dispersão relativa robusta (MAD/mediana) para tolerância automática."""
    clean = np.array([float(v) for v in values if v is not None and float(v) > 0], dtype=np.float32)
    if clean.size < 2:
        return 0.0
    med = float(np.median(clean))
    if med <= 0:
        return 0.0
    mad = float(np.median(np.abs(clean - med)))
    return float(max(0.0, mad / med))


def build_model_measurement_stats(items: list[dict]) -> dict[str, float | int]:
    """Cria estatísticas genéricas do próprio modelo.

    Nenhum código de modelo é tratado aqui. Modelos atuais e futuros recebem
    automaticamente medianas e dispersões calculadas a partir das referências.
    """
    raws = [item.get("features", {}).get("raw", {}) for item in items]
    openings = [item.get("features", {}).get("opening", {}) for item in items]
    rect_short_values = [r.get("rect_short", 0.0) for r in raws]
    opening_gap_values = [o.get("gap_px", 0.0) for o in openings]
    opening_ratio_values = [o.get("gap_ratio", 0.0) for o in openings]
    return {
        "area_median": median([r.get("area", 0.0) for r in raws]),
        "perimeter_median": median([r.get("perimeter", 0.0) for r in raws]),
        "long_side_median": median([r.get("long_side", 0.0) for r in raws]),
        "short_side_median": median([r.get("short_side", 0.0) for r in raws]),
        "rect_long_median": median([r.get("rect_long", 0.0) for r in raws]),
        "rect_short_median": median(rect_short_values),
        "wire_length_median": median([r.get("wire_length", 0.0) for r in raws]),
        "endpoint_count_median": median([r.get("endpoint_count", 0.0) for r in raws]),
        "opening_gap_median": median(opening_gap_values),
        "opening_ratio_median": median(opening_ratio_values),
        "rect_short_mad_ratio": _relative_mad(rect_short_values),
        "opening_gap_mad_ratio": _relative_mad(opening_gap_values),
        "opening_ratio_mad_ratio": _relative_mad(opening_ratio_values),
        "ref_count": len(raws),
    }


def build_fast_features(
    mask: np.ndarray,
    canvas_size: int = 192,
    opening_mask: np.ndarray | None = None,
) -> dict[str, Any]:
    raw = raw_mask_metrics(mask)
    opening = opening_gap_metrics(opening_mask if opening_mask is not None else mask)
    norm = normalize_mask_canvas(mask, canvas_size=canvas_size)
    norm_area = float((norm > 0).sum())
    variants = normalized_variants(norm, canvas_size=canvas_size)
    return {
        "raw": raw,
        "opening": opening,
        "norm": norm,
        "norm_variants": variants,
        "norm_area": norm_area,
    }


def binary_iou(a: np.ndarray, b: np.ndarray) -> float:
    aa = a > 0
    bb = b > 0
    inter = float(np.logical_and(aa, bb).sum())
    union = float(np.logical_or(aa, bb).sum())
    return inter / union if union > 0 else 0.0


def area_diff_ratio(a: np.ndarray, b: np.ndarray) -> float:
    area_a = float((a > 0).sum())
    area_b = float((b > 0).sum())
    return abs(area_a - area_b) / max(1.0, area_a)


def hu_distance(a: np.ndarray, b: np.ndarray, *, stabilize_noise=True) -> float:
    if not np.any(a) or not np.any(b):
        return 1.0
    def _hu(mask: np.ndarray) -> np.ndarray:
        moments = cv2.moments((mask > 0).astype("uint8") * 255)
        return cv2.HuMoments(moments).flatten()

    ha = _hu(a)
    hb = _hu(b)
    eps = 1e-12
    delta = -np.sign(ha) * np.log10(np.abs(ha) + eps) + np.sign(hb) * np.log10(np.abs(hb) + eps)
    if stabilize_noise:
        # Perto de zero, uma troca de sinal não deve gerar um salto de 24.
        # Mantém o cálculo original para componentes acima do piso numérico.
        tiny = np.maximum(np.abs(ha), np.abs(hb)) <= eps
        delta[tiny] = (np.sign(ha[tiny]) * np.log10(1 + np.abs(ha[tiny]) / eps)
                       - np.sign(hb[tiny]) * np.log10(1 + np.abs(hb[tiny]) / eps))
    return float(np.linalg.norm(delta) / 10.0)


def best_normalized_match(ref_features: dict, candidate_features: dict, *, stabilize_noise=True) -> dict[str, Any]:
    """Retorna a melhor comparação entre orientações normalizadas."""
    ref_variants = ref_features.get("norm_variants") or [("ref", ref_features.get("norm"))]
    cur_variants = candidate_features.get("norm_variants") or [("cur", candidate_features.get("norm"))]

    best: dict[str, Any] = {
        "score": -1.0,
        "iou": 0.0,
        "area_diff": 1.0,
        "hu": 999.0,
        "ref_name": "ref",
        "cur_name": "cur",
        "ref_bin": ref_features.get("norm"),
        "cur_bin": candidate_features.get("norm"),
    }

    for ref_name, ref_bin in ref_variants:
        if ref_bin is None:
            continue
        for cur_name, cur_bin in cur_variants:
            if cur_bin is None:
                continue
            iou = binary_iou(ref_bin, cur_bin)
            area_diff = area_diff_ratio(ref_bin, cur_bin)
            hu = hu_distance(ref_bin, cur_bin, stabilize_noise=stabilize_noise)
            score = (
                (iou * 0.50)
                + (max(0.0, 1.0 - min(hu, 1.0)) * 0.35)
                + (max(0.0, 1.0 - min(area_diff, 1.0)) * 0.15)
            )
            if score > best["score"]:
                best = {
                    "score": float(score),
                    "iou": float(iou),
                    "area_diff": float(area_diff),
                    "hu": float(hu),
                    "ref_name": ref_name,
                    "cur_name": cur_name,
                    "ref_bin": ref_bin,
                    "cur_bin": cur_bin,
                }

    return best


def relative_diff(reference_value: float, current_value: float) -> float:
    return abs(float(reference_value) - float(current_value)) / max(1.0, abs(float(reference_value)))
